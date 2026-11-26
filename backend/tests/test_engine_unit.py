import random
from dataclasses import replace

import pytest

from app.engine import ENGINE_VERSION, signals
from app.engine.correlation import correlate
from app.engine.engine import analyze, evidence_digest, result_digest
from app.engine.linking import link_evidence
from app.engine.model import Candidate, Factor
from app.engine.scoring import CORRELATIONAL_CAP, MIN_PLAUSIBLE, TEMPORAL_ONLY_CEILING, score_candidate
from tests.engine_helpers import ev, make_input


def by_rule(result, rule_id):
    return [h for h in result["hypotheses"] if h["rule_id"] == rule_id]


def codes(hypothesis):
    return {f["code"]: f["points"] for f in hypothesis["factors"]}


# --- signals -------------------------------------------------------------------------------


@pytest.mark.parametrize("message", [
    "Timeout acquiring DB connection", "upstream timed out after 10s", "context deadline exceeded",
    "pool exhausted, waiters=31", "request time-out",
])
def test_timeout_signal(message):
    assert signals.is_timeout(ev(1, 0, "a", level="error", message=message))


def test_timeout_requires_warning_level_and_telemetry():
    assert not signals.is_timeout(ev(1, 0, "a", level="info", message="timeout"))
    assert not signals.is_timeout(ev(1, 0, "a", type="ticket", level="error", message="timeout"))
    assert not signals.is_timeout(ev(1, 0, "a", level="error", message="timeouts_total counter reset"))


@pytest.mark.parametrize("message, expected", [
    ("Retrying GET /search (attempt 2/5)", True), ("retries exhausted", True), ("exponential backoff 2s", True),
    ("search_retry_max=5", False), ("retrieval ok", False),
])
def test_retry_signal(message, expected):
    assert signals.is_retry(ev(1, 0, "a", level="warning", message=message)) is expected


def test_rollback_detection_by_type_or_wording():
    assert signals.is_rollback(ev(1, 0, "a", type="deployment", original_type="rollback", message="v2 -> v1"))
    assert signals.is_rollback(ev(1, 0, "a", type="config_change", message="revert of CHG-1"))
    assert signals.is_rollback(ev(1, 0, "a", type="deployment", message="Rolled back to v1"))
    assert not signals.is_rollback(ev(1, 0, "a", type="deployment", message="Deploy v2"))
    assert not signals.is_rollback(ev(1, 0, "a", type="log", message="rollback of transaction"))


def test_service_mentions_respect_name_boundaries():
    known = ("payments-api", "payments-api-v2", "db")
    event = ev(1, 0, "checkout", message="upstream payments-api-v2 timed out")
    assert signals.mentioned_services(event, known) == ("payments-api-v2",)
    assert signals.mentioned_services(ev(1, 0, "db", message="db is slow"), known) == ()  # own name ignored


def test_recovery_and_healthy_signals():
    assert signals.is_recovery(ev(1, 0, "a", type="metric", level="info", message="p99 640 ms"))
    assert signals.is_recovery(ev(1, 0, "a", type="alert", level="info", message="RESOLVED HighErrors"))
    assert not signals.is_recovery(ev(1, 0, "a", type="metric", level="warning", message="p99 9 s"))
    assert signals.is_healthy(ev(1, 0, "a", type="metric", level="info", message="search-index healthy"))
    assert not signals.is_healthy(ev(1, 0, "a", type="metric", level="info", message="p99 640 ms"))


# --- correlation ---------------------------------------------------------------------------


def test_traces_need_two_events_and_are_explicit():
    events = (ev(1, 0, "a", corr="t1"), ev(2, 1, "b", corr="t1"), ev(3, 2, "c", corr="t2"))
    result = correlate(events, ("a", "b", "c"))
    traces = [g for g in result.groups if g.kind == "trace"]
    assert [(g.id, g.event_ids, g.basis, g.caveat) for g in traces] == [("trace:t1", (1, 2), ("explicit_id",), None)]


def test_call_edges_from_mentions_and_trace_order():
    events = (
        ev(1, 0, "db-proxy", level="error", message="query failed", corr="t1"),
        ev(2, 1, "api", level="error", message="query failed downstream", corr="t1"),
        ev(3, 2, "web", level="error", message="upstream api timed out"),
    )
    edges = {(e.caller, e.callee, e.basis) for e in correlate(events, ("api", "db-proxy", "web")).edges}
    assert edges == {("api", "db-proxy", "trace_order"), ("web", "api", "message_mention")}


def test_service_bursts_split_on_gaps_and_carry_caveat():
    events = tuple(ev(i, m, "api", level="error") for i, m in enumerate([0, 2, 4, 15, 16], start=1))
    bursts = [g for g in correlate(events, ("api",)).groups if g.kind == "service_burst"]
    assert [g.event_ids for g in bursts] == [(1, 2, 3), (4, 5)]
    assert all(g.caveat and "does not show" in g.caveat for g in bursts)


def test_change_window_is_bounded_and_labelled_temporal():
    events = (
        ev(1, 0, "api", type="deployment", message="Deploy v2"),
        ev(2, 10, "api", level="error"),
        ev(3, 45, "api", level="error"),  # outside the 30-minute window
    )
    window = next(g for g in correlate(events, ("api",)).groups if g.kind == "change_window")
    assert window.event_ids == (1, 2)
    assert "temporal_proximity" in window.basis and window.caveat


# --- scoring -------------------------------------------------------------------------------


def candidate(*factors: Factor) -> Candidate:
    return Candidate("deployment_regression", "k", "t", "s", None, list(factors), [])


def test_correlational_points_are_capped():
    s = score_candidate(candidate(
        Factor("a", 25, "temporal", "x"), Factor("b", 25, "service_identity", "x"), Factor("c", 40, "explicit_link", "x"),
    ))
    assert s.correlational_points == CORRELATIONAL_CAP
    assert s.score == CORRELATIONAL_CAP + 40
    assert any("capped" in n for n in s.notes)


def test_temporal_correlation_alone_never_exceeds_ceiling():
    s = score_candidate(candidate(Factor("a", 30, "temporal", "x"), Factor("b", 20, "service_identity", "x")))
    assert s.correlation_only and s.score == TEMPORAL_ONLY_CEILING < MIN_PLAUSIBLE
    assert s.status == "proposed"
    assert any("not evidence of causation" in n for n in s.notes)


@pytest.mark.parametrize(
    "factors, status, score",
    [
        ((Factor("a", 40, "explicit_link", "x"), Factor("b", 25, "intervention", "x")), "supported", 65),
        ((Factor("a", 40, "explicit_link", "x"), Factor("b", 25, "intervention", "x"), Factor("c", -20, "direct_observation", "x")), "proposed", 45),
        ((Factor("a", 20, "explicit_link", "x"), Factor("c", -20, "direct_observation", "x")), "refuted", 0),
        ((Factor("c", -20, "direct_observation", "x"),), "refuted", 0),
        ((), "proposed", 0),
        ((Factor("a", 90, "explicit_link", "x"), Factor("b", 40, "intervention", "x")), "supported", 100),
    ],
)
def test_status_and_clamping(factors, status, score):
    s = score_candidate(candidate(*factors))
    assert (s.status, s.score, s.confidence) == (status, score, score / 100)
    assert s.status != "confirmed"


# --- linking -------------------------------------------------------------------------------


def test_links_aggregate_factors_per_event():
    links = link_evidence(candidate(
        Factor("support", 20, "explicit_link", "why A", (1, 2)),
        Factor("against", -25, "direct_observation", "why B", (2, 3)),
    ))
    by_id = {link.event_id: link for link in links}
    assert (by_id[1].relation, by_id[1].weight) == ("supports", 0.8)
    assert (by_id[2].relation, by_id[2].weight) == ("contradicts", 0.2)
    assert (by_id[3].relation, by_id[3].weight) == ("contradicts", 1.0)
    assert "support (+20): why A" in by_id[2].rationale and "against (-25): why B" in by_id[2].rationale


# --- rules ---------------------------------------------------------------------------------


def test_temporal_proximity_alone_yields_insufficient_evidence():
    """A deploy followed by errors on the same service, with nothing else, must not rank."""
    result = analyze(make_input(
        ev(1, 0, "api", type="deployment", message="Deploy api v2"),
        ev(2, 3, "api", level="error", message="HTTP 500"),
        ev(3, 4, "api", level="error", message="HTTP 500 again"),
        primary="api",
    ))
    (h,) = by_rule(result, "deployment_regression")
    assert h["correlation_only"] and h["score"] == 30 and h["status"] == "proposed"
    assert result["outcome"] == "insufficient_evidence"
    assert any("below the 40 needed" in r for r in result["insufficient_evidence"]["reasons"])


def test_deploy_on_one_service_and_errors_on_another_is_contradicted():
    result = analyze(make_input(
        ev(1, 0, "api", type="deployment", message="Deploy api v2"),
        ev(2, 3, "billing", level="error", message="HTTP 500"),
    ))
    (h,) = by_rule(result, "deployment_regression")
    assert codes(h)["no_errors_on_changed_service"] == -15
    assert h["score"] == 0


def test_changes_after_detection_and_rollbacks_are_not_cause_candidates():
    result = analyze(make_input(
        ev(1, 0, "api", level="error", message="HTTP 500"),
        ev(2, 12, "api", type="deployment", message="Deploy hotfix v3"),  # after detection at +10
        ev(3, 5, "api", type="deployment", original_type="rollback", message="Rollback v2 -> v1"),
        detected=10,
    ))
    assert by_rule(result, "deployment_regression") == []


def test_deployment_regression_full_support():
    v2 = {"version": "2.0"}
    result = analyze(make_input(
        ev(1, -20, "api", type="metric", message="error rate 0.2%"),
        ev(2, 0, "api", type="deployment", message="Deploy api v2", ext="DEP-1", attrs=v2),
        ev(3, 2, "api", type="deployment", message="Promote api v2", ext="DEP-2", attrs=v2),
        ev(4, 4, "api", level="error", message="NPE", corr="r1", attrs=v2),
        ev(5, 4.1, "gateway", level="error", message="502 from upstream", corr="r1"),
        ev(6, 20, "api", type="deployment", original_type="rollback", message="Rollback DEP-2 to v1", ext="DEP-3"),
        ev(7, 25, "api", type="metric", message="error rate 0.3%"),
        detected=8, primary="api",
    ))
    (h,) = by_rule(result, "deployment_regression")
    assert h["title"] == "Regression introduced by deployment DEP-1, DEP-2 on api"
    assert codes(h) == {
        "errors_increase_after_change": 20, "onset_follows_change": 10, "errors_tagged_with_new_version": 20,
        "caller_failures_traced_to_service": 15, "recovery_after_rollback": 25,
    }
    assert (h["score"], h["status"]) == (90, "supported")
    assert result["outcome"] == "hypotheses_ranked"


def test_deployment_contradicted_by_prior_errors_and_failed_rollback():
    result = analyze(make_input(
        ev(1, -10, "api", level="error", message="HTTP 500"),
        ev(2, 0, "api", type="deployment", message="Deploy v2"),
        ev(3, 3, "api", level="error", message="HTTP 500"),
        ev(4, 4, "api", level="error", message="HTTP 500"),
        ev(5, 10, "api", type="deployment", original_type="rollback", message="Rollback v1"),
        ev(6, 15, "api", level="error", message="HTTP 500 still"),
        detected=8,
    ))
    (h,) = by_rule(result, "deployment_regression")
    assert codes(h)["errors_before_change"] == -20
    assert codes(h)["errors_persist_after_rollback"] == -25
    assert h["status"] == "refuted"
    assert set(h["contradicting_event_ids"]) >= {1, 6}


def test_dependency_timeout_with_degradation_and_db_family_inference():
    result = analyze(make_input(
        ev(1, 0, "orders-api", level="warning", message="DB connection pool exhausted"),
        ev(2, 1, "orders-api", level="error", message="Timeout acquiring DB connection", corr="r1"),
        ev(3, 1.1, "web", level="error", message="orders-api request failed", corr="r1"),
        ev(4, 2, "orders-api", level="error", message="Timeout acquiring DB connection"),
        ev(5, 2, "orders-db", type="metric", level="warning", message="connections 100%"),
        ev(6, 2, "users-db", type="metric", level="info", message="users-db healthy"),
        detected=5,
    ))
    (h,) = [x for x in by_rule(result, "dependency_timeout") if x["subject"] == "orders-db"]
    assert codes(h) == {
        "timeouts_name_dependency": 20, "repeated_timeouts": 10,
        "dependency_reports_degradation": 20, "user_requests_fail_on_dependency": 15,
    }
    assert h["title"].startswith("Database timeouts: orders-db")
    assert not [x for x in by_rule(result, "dependency_timeout") if x["subject"] == "users-db"]


def test_dependency_reporting_healthy_contradicts_and_propagation_penalised():
    result = analyze(make_input(
        ev(1, 0, "web", level="error", message="upstream api timed out"),
        ev(2, 0.5, "api", level="error", message="Timeout calling ledger"),
        ev(3, 1, "ledger", type="metric", level="info", message="ledger healthy, p99 20 ms"),
        detected=5,
    ))
    ledger = next(h for h in by_rule(result, "dependency_timeout") if h["subject"] == "ledger")
    api = next(h for h in by_rule(result, "dependency_timeout") if h["subject"] == "api")
    assert codes(ledger)["dependency_reports_healthy"] == -25
    assert codes(api)["dependency_is_itself_waiting"] == -20
    assert 3 in ledger["contradicting_event_ids"]


def test_unattributed_timeouts_create_no_dependency_hypothesis():
    result = analyze(make_input(ev(1, 0, "api", level="error", message="request timed out")))
    assert by_rule(result, "dependency_timeout") == []


def test_retry_amplification_attribution_and_penalty():
    result = analyze(make_input(
        ev(1, 0, "search", level="error", message="HTTP 500"),
        ev(2, 1, "search", level="error", message="HTTP 503", corr="r1"),
        ev(3, 1.1, "bff", level="warning", message="Retrying (attempt 2/5)", corr="r1"),
        ev(4, 1.2, "bff", level="warning", message="Retrying (attempt 3/5)", corr="r1"),
        ev(5, 2, "bff", level="warning", message="Retrying (attempt 4/5)", corr="r1"),
        ev(6, 2, "app", level="warning", message="retrying search"),
        ev(7, 3, "search", type="metric", level="warning", message="request rate 5x baseline"),
        ev(8, 8, "bff", type="config_change", message="retry max 5 -> 1"),
        ev(9, 12, "search", type="metric", message="request rate 1x"),
        detected=4,
    ))
    (h,) = by_rule(result, "retry_amplification")
    assert h["subject"] == "search"
    assert codes(h) == {
        "retry_volume": 20, "multiple_clients_retrying": 15, "target_load_increased": 20,
        "retries_traced_to_target_failures": 10, "recovery_after_retry_reduction": 25,
        "retries_started_after_failures": -10,
    }
    assert h["status"] == "supported"


# --- insufficient evidence -----------------------------------------------------------------


def test_no_evidence_is_insufficient():
    result = analyze(make_input())
    assert result["outcome"] == "insufficient_evidence"
    assert result["hypotheses"] == []
    assert result["insufficient_evidence"]["reasons"][0] == "No evidence has been imported for this incident."
    assert result["suggested_checks"]
    assert result["timeline"]["entries"] == []


def test_only_tickets_is_insufficient_with_missing_information():
    result = analyze(make_input(
        ev(1, 0, None, type="ticket", level="info", message="login slow"),
        ev(2, 5, None, type="ticket", level="info", message="login slow again"),
        primary="auth",
    ))
    reasons = " ".join(result["insufficient_evidence"]["reasons"])
    assert "warning-or-higher" in reasons and "trace ids" in reasons and "user/support reports" in reasons
    missing = " ".join(result["missing_information"])
    assert "metrics for auth" in missing and "user reports refer to" in missing
    assert any("Ask reporters" in c for c in result["suggested_checks"])


# --- determinism and report shape ------------------------------------------------------------


def sample_input():
    return make_input(
        ev(1, 0, "api", type="deployment", message="Deploy v2", attrs={"version": "2"}),
        ev(2, 3, "api", level="error", message="Timeout calling ledger", corr="r1", attrs={"version": "2"}),
        ev(3, 3.1, "web", level="error", message="upstream api timed out", corr="r1"),
        ev(4, 4, "ledger", type="metric", level="warning", message="ledger CPU 99%"),
        detected=5, primary="api",
    )


def test_analysis_is_deterministic_and_order_independent():
    data = sample_input()
    first, second = analyze(data), analyze(data)
    assert first == second
    assert result_digest(first) == result_digest(second)
    shuffled = list(data.events)
    random.Random(7).shuffle(shuffled)
    assert analyze(replace(data, events=tuple(shuffled))) == first


def test_evidence_digest_tracks_inputs():
    data = sample_input()
    assert evidence_digest(data) == evidence_digest(replace(data, events=tuple(reversed(data.events))))
    changed = replace(data, events=(*data.events[:-1], replace(data.events[-1], message="ledger CPU 98%")))
    assert evidence_digest(changed) != evidence_digest(data)
    assert len(evidence_digest(data)) == 64


def test_report_separates_observations_from_hypotheses():
    result = analyze(sample_input())
    assert result["engine_version"] == ENGINE_VERSION
    assert {"observations", "hypotheses", "missing_information", "suggested_checks", "timeline", "correlations"} <= result.keys()
    assert all(o["id"].startswith("obs-") and "statement" in o for o in result["observations"])
    assert all({"factors", "supporting_event_ids", "contradicting_event_ids", "evidence_links"} <= h.keys()
               for h in result["hypotheses"])
    md = result["markdown"]
    for heading in ("## Observations (from evidence)", "## Hypotheses (inferred, ranked)", "## Missing information",
                    "## Suggested diagnostic checks", "## Timeline"):
        assert heading in md
    assert "never confirms a root cause" in md
    times = [e["occurred_at"] for e in result["timeline"]["entries"]]
    assert times == sorted(times)
