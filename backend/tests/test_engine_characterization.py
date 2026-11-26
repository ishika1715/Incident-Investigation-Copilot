"""Characterization tests: pin the engine's CURRENT behaviour at edges the original tests did not cover.

These record behaviour as it is (engine 1.2.0); they do not claim it is correct. In particular,
test_event_refs_truncated_at_20 documents a known limitation scheduled for review.
"""

from itertools import chain

import pytest
from sqlalchemy import select

from app.engine.engine import analyze
from app.models import AnalysisRun, Hypothesis
from app.seed import seed_scenarios
from tests.engine_helpers import ev, make_input
from tests.update_snapshots import compute_scenario_results

ONE_SECOND = 1 / 60  # in minutes, the unit used by tests.engine_helpers


@pytest.fixture(scope="module")
def scenario_results() -> dict[str, dict]:
    return compute_scenario_results()


def by_rule(result, rule_id):
    return [h for h in result["hypotheses"] if h["rule_id"] == rule_id]


def codes(hypothesis):
    return {f["code"]: f["points"] for f in hypothesis["factors"]}


def only(result, rule_id):
    (hypothesis,) = by_rule(result, rule_id)
    return hypothesis


# --- uncovered scoring factors -------------------------------------------------------------


def test_multiple_callers_affected():
    result = analyze(make_input(
        ev(1, 0, "api", level="error", message="Timeout calling ledger"),
        ev(2, 1, "web", level="error", message="Timeout calling ledger"),
        ev(3, 30, "ledger", level="info", message="ledger started"),  # makes ledger a known service, outside the window
        detected=5,
    ))
    h = only(result, "dependency_timeout")
    assert h["subject"] == "ledger"
    assert codes(h) == {"timeouts_name_dependency": 20, "multiple_callers_affected": 10}
    assert h["title"] == "Dependency timeouts: ledger slow or unavailable to api, web"


def test_circuit_breaker_inside_window():
    result = analyze(make_input(
        ev(1, 0, "api", level="error", message="Timeout calling ledger"),
        ev(2, 1, "api", level="error", message="Circuit breaker OPEN for ledger"),
        ev(3, 30, "ledger", level="info", message="ledger started"),
        detected=5,
    ))
    h = only(result, "dependency_timeout")
    assert codes(h)["circuit_breaker_opened"] == 10
    breaker = next(f for f in h["factors"] if f["code"] == "circuit_breaker_opened")
    assert breaker["event_ids"] == [2]


def test_retry_storm():
    retries = [ev(10 + i, 1 + i * 0.5, "bff", level="warning", message="Retrying search (attempt 2/5)") for i in range(10)]
    result = analyze(make_input(ev(1, 0, "search", level="error", message="HTTP 500"), *retries, detected=5))
    h = only(result, "retry_amplification")
    assert h["subject"] == "search"
    assert codes(h)["retry_volume"] == 20
    assert codes(h)["retry_storm"] == 10
    assert "Up to 10 retries" in next(f for f in h["factors"] if f["code"] == "retry_volume")["explanation"]


def test_virtual_database_target():
    result = analyze(make_input(ev(1, 0, "orders", level="error", message="Timeout acquiring DB connection"), detected=5))
    h = only(result, "dependency_timeout")
    assert h["subject"] == "orders database"
    assert h["title"].startswith("Database timeouts: orders database")
    assert (
        "No metrics or logs from orders database itself, so its health during the incident is unknown."
        in result["missing_information"]
    )


def test_change_without_service_is_ignored():
    result = analyze(make_input(
        ev(1, 0, None, type="deployment", message="Deploy v2"),
        ev(2, 3, "api", level="error", message="HTTP 500"),
        detected=5,
    ))
    assert by_rule(result, "deployment_regression") == []
    assert not [g for g in result["correlations"] if g["kind"] == "change_window"]


# --- window boundaries ---------------------------------------------------------------------


@pytest.mark.parametrize("minutes, expected", [(15, True), (15 + ONE_SECOND, False)], ids=["15m", "15m+1s"])
def test_onset_window_boundary(minutes, expected):
    result = analyze(make_input(
        ev(1, 0, "api", type="deployment", message="Deploy v2"),
        ev(2, minutes, "api", level="error", message="HTTP 500"),
        detected=20,
    ))
    assert ("onset_follows_change" in codes(only(result, "deployment_regression"))) is expected


@pytest.mark.parametrize("minutes, counted", [(30, True), (30 + ONE_SECOND, False)], ids=["30m", "30m+1s"])
def test_after_window_boundary(minutes, counted):
    result = analyze(make_input(
        ev(1, 0, "api", type="deployment", message="Deploy v2"),
        ev(2, minutes, "api", level="error", message="HTTP 500"),
        detected=40,
    ))
    factor_codes = codes(only(result, "deployment_regression"))
    assert ("errors_increase_after_change" in factor_codes) is counted
    assert ("no_errors_on_changed_service" in factor_codes) is (not counted)


# --- evidence references and linking -------------------------------------------------------


def test_event_refs_truncated_at_20():
    """Current behaviour (known limitation): the explanation counts all events, references stop at 20."""
    timeouts = [ev(i, i * 0.1, "api", level="error", message="Timeout calling ledger") for i in range(1, 46)]
    result = analyze(make_input(*timeouts, ev(100, 60, "ledger", level="info", message="ledger started"), detected=10))
    factor = next(f for f in only(result, "dependency_timeout")["factors"] if f["code"] == "timeouts_name_dependency")
    assert factor["explanation"].startswith("45 timeout events")
    assert factor["event_ids"] == list(range(1, 21))
    assert "event_count" not in factor and "refs_truncated" not in factor


def test_links_equal_union_of_factor_events(scenario_results):
    checked = 0
    for name, result in scenario_results.items():
        for h in result["hypotheses"]:
            linked = {link["event_id"] for link in h["evidence_links"]}
            referenced = set(chain.from_iterable(f["event_ids"] for f in h["factors"]))
            assert linked == referenced, f"{name}: {h['key']}"
            assert set(h["supporting_event_ids"]) | set(h["contradicting_event_ids"]) <= linked
            checked += 1
    assert checked == 7  # 3 conflicting + 1 deployment + 0 insufficient + 3 payment


def test_persisted_links_match_result(session, settings):
    seed_scenarios(session, settings)  # analyse=True: stores runs, hypotheses and links in the test database
    session.commit()
    runs = session.scalars(select(AnalysisRun).order_by(AnalysisRun.id)).all()
    assert len(runs) == 4
    for run in runs:
        stored = {
            h.rank: h for h in session.scalars(select(Hypothesis).where(Hypothesis.analysis_run_id == run.id))
        }
        assert sorted(stored) == [h["rank"] for h in run.result["hypotheses"]]
        for h in run.result["hypotheses"]:
            db_links = {
                (link.evidence_event_id, link.relation.value, link.weight, link.rationale)
                for link in stored[h["rank"]].evidence_links
            }
            result_links = {(l["event_id"], l["relation"], l["weight"], l["rationale"]) for l in h["evidence_links"]}
            assert db_links == result_links, h["key"]


def test_markdown_factor_rows(scenario_results):
    for name, result in scenario_results.items():
        lines = result["markdown"].splitlines()
        for h in result["hypotheses"]:
            start = lines.index(f"### {h['rank']}. {h['title']}")
            rows = []
            for line in lines[start + 1 :]:
                if line.startswith(("### ", "## ")):
                    break
                if line.startswith("| ") and not line.startswith("| Factor "):
                    rows.append(line.split("|")[1].strip())
            assert rows == [f["code"] for f in h["factors"]], f"{name}: {h['key']}"
