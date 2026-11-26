"""Batch C (engine 1.2.0) regression tests: outcome semantics, bounded onset, rate comparison.

Tests marked "guard" pass on engine 1.1.0 as well; all others fail on 1.1.0.
"""

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.engine.engine import analyze
from app.models import AnalysisOutcome, AnalysisRun, Incident, Severity
from tests.conftest import make_record, post_json
from tests.engine_helpers import T0, ev, make_input

ONE_SECOND = 1 / 60  # minutes


def by_rule(result, rule_id):
    return [h for h in result["hypotheses"] if h["rule_id"] == rule_id]


def only(result, rule_id):
    (hypothesis,) = by_rule(result, rule_id)
    return hypothesis


def codes(hypothesis):
    return {f["code"]: f["points"] for f in hypothesis["factors"]}


def errors(*minutes, service="api", start_id=1):
    return [ev(start_id + i, m, service, level="error", message="HTTP 500") for i, m in enumerate(minutes)]


# --- outcome semantics ----------------------------------------------------------------------


def test_plentiful_unmatched_errors_are_inconclusive():
    result = analyze(make_input(
        *[ev(i, i, "api", level="error", message="OutOfMemoryError") for i in range(1, 30)], detected=5, primary="api"
    ))
    assert result["outcome"] == "inconclusive"
    assert result["insufficient_evidence"] is None
    reasons = result["inconclusive"]["reasons"]
    assert "29 warning-or-higher events" in reasons[0] and "api" in reasons[0]
    assert result["inconclusive"]["problem_event_count"] == 29
    assert result["inconclusive"]["error_event_count"] == 29
    top = result["inconclusive"]["top_messages"][0]
    assert (top["service"], top["message"], top["count"]) == ("api", "OutOfMemoryError", 29)


def test_inconclusive_counts_exclude_tickets_and_change_records():
    result = analyze(make_input(
        ev(1, 0, "api", level="warning", message="slow response"),
        ev(2, 1, "api", level="warning", message="slow response"),
        ev(3, 2, "api", level="error", message="HTTP 500"),
        ev(4, 3, "api", type="ticket", level="critical", message="Outage reported"),
        ev(5, 4, "api", type="deployment", level="critical", message="Deploy v2"),
        ev(6, 5, "api", type="config_change", level="critical", message="Pool changed"),
        detected=10,
    ))
    details = result["inconclusive"]
    assert result["outcome"] == "inconclusive"
    assert details["problem_event_count"] == 3
    assert details["error_event_count"] == 1
    assert sum(group["count"] for group in details["top_messages"]) == 3


def test_weak_hypothesis_with_substantial_evidence_is_inconclusive():
    result = analyze(make_input(
        ev(1, 0, "s", level="error", message="500"),
        *[ev(i, i * 0.1 + 1, "c", level="warning", message="Retrying s (attempt 2/5)") for i in range(2, 6)],
        ev(9, 8, "c", type="config_change", message="retry max 1 -> 5"),
        ev(10, 12, "s", type="metric", message="p99 ok"),
        detected=4,
    ))
    assert result["outcome"] == "inconclusive"
    assert any("Retry amplification against s" in r and "10/100" in r for r in result["inconclusive"]["reasons"])


def test_two_problem_events_remain_insufficient():
    """Guard."""
    result = analyze(make_input(*errors(0, 1), detected=5))
    assert result["outcome"] == "insufficient_evidence"
    assert result.get("inconclusive") is None


def test_three_warnings_without_error_remain_insufficient():
    """Guard."""
    result = analyze(make_input(*[ev(i, i, "api", level="warning", message="slow response") for i in (1, 2, 3)], detected=5))
    assert result["outcome"] == "insufficient_evidence"


def test_exactly_three_problem_events_with_one_error_is_inconclusive():
    result = analyze(make_input(
        ev(1, 0, "api", level="warning", message="slow"),
        ev(2, 1, "api", level="warning", message="slow"),
        ev(3, 2, "api", level="error", message="HTTP 500"),
        detected=5,
    ))
    assert result["outcome"] == "inconclusive"


def test_problem_event_exactly_at_window_start_counts():
    # detected at +130 min -> window starts at +10 min (inclusive)
    result = analyze(make_input(*errors(10, 100, 101), detected=130))
    assert result["outcome"] == "inconclusive"


def test_outcome_counts_all_imported_problem_telemetry_outside_onset_window():
    result = analyze(make_input(*errors(10 - ONE_SECOND, 100, 101), detected=130))
    assert result["outcome"] == "inconclusive"
    assert result["inconclusive"]["problem_event_count"] == 3
    assert result["inconclusive"]["error_event_count"] == 3


def test_refuted_only_with_substantial_evidence_is_inconclusive():
    result = analyze(make_input(
        ev(1, -10, "api", level="error", message="HTTP 500"),
        ev(2, 0, "api", type="deployment", message="Deploy v2"),
        ev(3, 3, "api", level="error", message="HTTP 500"),
        ev(4, 4, "api", level="error", message="HTTP 500"),
        ev(5, 10, "api", type="deployment", original_type="rollback", message="Rollback v1"),
        ev(6, 15, "api", level="error", message="HTTP 500 still"),
        detected=8,
    ))
    assert only(result, "deployment_regression")["status"] == "refuted"
    assert result["outcome"] == "inconclusive"
    assert any("refuted" in r for r in result["inconclusive"]["reasons"])


def test_ranked_outcome_unchanged():
    """Guard."""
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
    assert result["outcome"] == "hypotheses_ranked"
    assert result.get("inconclusive") is None and result["insufficient_evidence"] is None


def test_inconclusive_summary_and_markdown_section():
    result = analyze(make_input(*[ev(i, i, "api", level="error", message="OutOfMemoryError") for i in range(1, 5)], detected=5))
    assert result["outcome"] == "inconclusive"
    assert result["summary"].startswith("INC-0001: inconclusive.")
    markdown = result["markdown"]
    assert "## Inconclusive" in markdown
    assert "OutOfMemoryError" in markdown.split("## Inconclusive", 1)[1]


def test_inconclusive_top_messages_mask_digits():
    result = analyze(make_input(
        ev(1, 0, "api", level="error", message="Timeout after 5000 ms"),
        ev(2, 1, "api", level="error", message="Timeout after 4000 ms"),
        ev(3, 2, "api", level="error", message="Disk full"),
        detected=5,
    ))
    assert result["outcome"] == "inconclusive"
    top = result["inconclusive"]["top_messages"]
    assert [(t["message"], t["count"], t["event_ids"]) for t in top] == [
        ("Timeout after 5000 ms", 2, [1, 2]),
        ("Disk full", 1, [3]),
    ]


def test_inconclusive_persisted_via_api(client, incident):
    records = [make_record(timestamp=f"2026-09-14T14:0{i}:00Z", message="OutOfMemoryError in worker") for i in (1, 2, 3)]
    assert post_json(client, incident["id"], records).status_code == 201
    response = client.post(f"/api/v1/incidents/{incident['id']}/analysis")
    assert response.status_code == 201
    body = response.json()
    assert body["outcome"] == "inconclusive"
    assert body["result"]["inconclusive"]["top_messages"][0]["count"] == 3
    assert client.get(f"/api/v1/incidents/{incident['id']}/analysis").json()["outcome"] == "inconclusive"
    report = client.get(f"/api/v1/incidents/{incident['id']}/reports/1").json()
    assert report["structured_content"]["outcome"] == "inconclusive"
    assert "## Inconclusive" in client.get(f"/api/v1/incidents/{incident['id']}/reports/1/markdown").text


def test_outcome_enum_and_constraint_accept_inconclusive(session):
    member = getattr(AnalysisOutcome, "INCONCLUSIVE", None)
    assert member is not None and member.value == "inconclusive"
    ddl = session.execute(text("SELECT sql FROM sqlite_master WHERE name = 'analysis_runs'")).scalar()
    assert "'inconclusive'" in ddl
    incident = Incident(reference="INC-1", title="t", severity=Severity.SEV3, detected_at=T0)
    session.add(incident)
    session.flush()
    session.add(AnalysisRun(
        incident_id=incident.id, engine_version="test", evidence_digest="a" * 64, event_count=0,
        outcome=member, result={}, result_digest="b" * 64,
    ))
    session.commit()
    assert session.scalars(select(AnalysisRun)).one().outcome is member
    with pytest.raises(IntegrityError, match="ck_analysis_runs_outcome"):
        session.execute(text("UPDATE analysis_runs SET outcome = 'bogus'"))
    session.rollback()


# --- bounded onset --------------------------------------------------------------------------


def test_stray_old_warning_does_not_move_onset():
    result = analyze(make_input(
        ev(1, -180, "api", level="warning", message="slow response"),
        ev(2, 0, "api", type="deployment", message="Deploy v2"),
        ev(3, 3, "api", level="error", message="HTTP 500"),
        detected=10,
    ))
    assert "onset_follows_change" in codes(only(result, "deployment_regression"))
    assert result["incident"]["onset_at"] == "2026-09-14T14:03:00Z"


def onset_boundary_input(warning_minute):
    # detected at +130 -> window starts at +10 (inclusive)
    return make_input(
        ev(1, warning_minute, "api", level="warning", message="slow response"),
        ev(2, 12, "api", type="deployment", message="Deploy v2"),
        ev(3, 14, "api", level="error", message="HTTP 500"),
        detected=130,
    )


def test_onset_window_start_is_inclusive():
    """Guard: a warning exactly at detection - 2h still sets onset."""
    result = analyze(onset_boundary_input(10))
    assert result["incident"]["onset_at"] == "2026-09-14T14:10:00Z"
    assert "onset_follows_change" not in codes(only(result, "deployment_regression"))


def test_onset_window_excludes_one_second_earlier():
    result = analyze(onset_boundary_input(10 - ONE_SECOND))
    assert result["incident"]["onset_at"] == "2026-09-14T14:14:00Z"
    assert "onset_follows_change" in codes(only(result, "deployment_regression"))


def test_stray_old_warning_does_not_trigger_retry_penalty():
    result = analyze(make_input(
        ev(1, -180, "api", level="warning", message="slow response"),
        *[ev(i, 1 + i * 0.1, "bff", level="warning", message="Retrying api (attempt 2/5)") for i in (2, 3, 4)],
        ev(5, 2, "api", level="error", message="HTTP 500"),
        detected=5,
    ))
    assert "retries_started_after_failures" not in codes(only(result, "retry_amplification"))


def old_problems_only():
    return make_input(
        ev(1, -200, "api", level="error", message="HTTP 500"),
        ev(2, -190, "api", level="error", message="HTTP 500"),
        ev(3, 0, "api", type="metric", message="error rate 0.1%"),
        detected=10,
    )


def test_no_problem_events_in_window_gives_no_onset():
    result = analyze(old_problems_only())
    assert result["incident"]["onset_at"] is None
    assert "No warning-or-higher telemetry within 2 hours before detection." in result["missing_information"]
    assert result["outcome"] == "insufficient_evidence"


def test_out_of_window_problem_events_do_not_trigger_onset_deployment_factor():
    result = analyze(make_input(
        ev(1, -200, "api", level="error", message="HTTP 500"),
        ev(2, -190, "api", level="error", message="HTTP 500"),
        ev(3, -10, "api", type="deployment", message="Deploy v2"),
        ev(4, 0, "api", type="metric", message="error rate 0.1%"),
        detected=10,
    ))
    assert result["incident"]["onset_at"] is None
    assert "onset_follows_change" not in codes(only(result, "deployment_regression"))


def test_generic_baseline_falls_back_to_detection_when_onset_is_absent():
    result = analyze(old_problems_only())
    assert result["incident"]["onset_at"] is None
    assert "A baseline: metrics or logs from before the incident began." not in result["missing_information"]


def test_old_problem_events_reported_as_observation():
    result = analyze(old_problems_only())
    excluded = [o for o in result["observations"] if o["kind"] == "excluded_from_onset"]
    assert len(excluded) == 1
    assert excluded[0]["event_ids"] == [1, 2]
    assert excluded[0]["statement"].startswith("2 warning-or-higher events before 2026-09-14T12:10:00Z")


def test_onset_window_start_exposed():
    result = analyze(make_input(*errors(0, 1), detected=10))
    assert result["incident"].get("onset_window_start") == "2026-09-14T12:10:00Z"


def test_onset_detection_time_is_inclusive_and_future_events_are_excluded():
    result = analyze(make_input(
        ev(1, 10, "api", level="error", message="at detection"),
        ev(2, 10 + ONE_SECOND, "api", level="error", message="after detection"),
        detected=10,
    ))
    assert result["incident"]["onset_at"] == "2026-09-14T14:10:00Z"


# --- before/after error-rate comparison -----------------------------------------------------


def grouped_rollout(*extra):
    v2 = {"version": "2"}
    # three steps 25 min apart form one change group: after-window = (0, 50 + 30] = 80 min
    return make_input(
        ev(101, 0, "api", type="deployment", message="Deploy step 1", attrs=v2),
        ev(102, 25, "api", type="deployment", message="Deploy step 2", attrs=v2),
        ev(103, 50, "api", type="deployment", message="Deploy step 3", attrs=v2),
        *extra,
        detected=55,
    )


def test_error_rate_not_count_decides_increase():
    # before: 1 error / 30 min (0.033/min); after: 2 errors / 80 min (0.025/min)
    result = analyze(grouped_rollout(*errors(-10, 10, 70)))
    assert "errors_increase_after_change" not in codes(only(result, "deployment_regression"))


def test_rate_increase_over_long_rollout_is_detected():
    """Guard: 2 errors / 80 min vs 0 / 30 min is an increase."""
    result = analyze(grouped_rollout(*errors(10, 70)))
    hypothesis = only(result, "deployment_regression")
    assert "errors_increase_after_change" in codes(hypothesis)
    explanation = next(f["explanation"] for f in hypothesis["factors"] if f["code"] == "errors_increase_after_change")
    assert explanation == "2 error events on api over 80.00 min after the change (0.03/min) vs 0 over the 30.00 min before (0.00/min)."


def test_equal_rates_are_not_an_increase():
    """Guard: 1 / 30 min before vs 1 / 30 min after."""
    result = analyze(make_input(ev(100, 0, "api", type="deployment", message="Deploy v2"), *errors(-10, 10), detected=20))
    factor_codes = codes(only(result, "deployment_regression"))
    assert "errors_increase_after_change" not in factor_codes
    assert "no_errors_on_changed_service" not in factor_codes


def test_rate_explanation_states_windows_and_rates():
    result = analyze(make_input(ev(100, 0, "api", type="deployment", message="Deploy v2"), *errors(3, 4), detected=10))
    explanation = next(
        f["explanation"] for f in only(result, "deployment_regression")["factors"] if f["code"] == "errors_increase_after_change"
    )
    assert explanation == "2 error events on api over 30.00 min after the change (0.07/min) vs 0 over the 30.00 min before (0.00/min)."


def baseline_input(*extra):
    return make_input(ev(100, 0, "api", type="deployment", message="Deploy v2", ext="DEP-1"), *extra, *errors(3, 4), detected=10)


def test_missing_baseline_is_noted():
    result = analyze(baseline_input())
    h = only(result, "deployment_regression")
    assert (
        "No telemetry from api in the 30 minutes before DEP-1; the before/after comparison has no measured baseline."
        in result["missing_information"]
    )
    # C3-a: the note never changes points
    assert codes(h) == {"errors_increase_after_change": 20, "onset_follows_change": 10}
    assert h["score"] == 30


def test_baseline_present_has_no_note():
    """Guard."""
    result = analyze(baseline_input(ev(99, -20, "api", type="metric", message="error rate 0.1%")))
    assert not any("no measured baseline" in m for m in result["missing_information"])


@pytest.mark.parametrize("source_type", ["alert", "other"])
def test_low_severity_alert_and_other_telemetry_count_as_baseline(source_type):
    result = analyze(baseline_input(ev(99, -20, "api", type=source_type, level="info", message="routine sample")))
    assert not any("no measured baseline" in m for m in result["missing_information"])


@pytest.mark.parametrize("source_type", ["ticket", "deployment", "config_change"])
def test_ticket_and_change_records_do_not_count_as_baseline(source_type):
    result = analyze(baseline_input(ev(99, -20, "api", type=source_type, level="info", message="pre-change record")))
    assert any(
        "No telemetry from api in the 30 minutes before" in item and "no measured baseline" in item
        for item in result["missing_information"]
    )
