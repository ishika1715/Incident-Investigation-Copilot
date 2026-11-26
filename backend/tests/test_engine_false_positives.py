"""Batch B (engine 1.1.0) regression tests for confirmed and suspected false-positive paths.

Each test fails against engine 1.0.0 except the two marked as guards.
"""

import pytest

from app.engine import signals
from app.engine.engine import analyze
from tests.engine_helpers import ev, make_input


def by_rule(result, rule_id):
    return [h for h in result["hypotheses"] if h["rule_id"] == rule_id]


def only(result, rule_id):
    (hypothesis,) = by_rule(result, rule_id)
    return hypothesis


def codes(hypothesis):
    return {f["code"]: f["points"] for f in hypothesis["factors"]}


def factor(hypothesis, code):
    return next(f for f in hypothesis["factors"] if f["code"] == code)


def signal_function(name):
    function = getattr(signals, name, None)
    assert function is not None, f"signals.{name} is not implemented"
    return function


# --- Fix 1: version tags only count on the changed service, inside the after window ------------


def test_version_tag_on_other_service_is_ignored():
    result = analyze(make_input(
        ev(1, 0, "a", type="deployment", message="Deploy", attrs={"version": "2.0"}),
        ev(2, 3, "a", level="error", message="x"),
        ev(3, 4, "b", level="error", message="y", attrs={"version": "2.0"}),
        detected=5,
    ))
    h = only(result, "deployment_regression")
    assert codes(h) == {"errors_increase_after_change": 20, "onset_follows_change": 10}
    assert h["score"] == 30
    assert result["outcome"] == "insufficient_evidence"


def test_version_tag_outside_after_window_is_ignored():
    result = analyze(make_input(
        ev(1, 0, "a", type="deployment", message="Deploy", attrs={"version": "2.0"}),
        ev(2, 3, "a", level="error", message="x"),
        ev(3, 31, "a", level="error", message="y", attrs={"version": "2.0"}),
        detected=40,
    ))
    assert "errors_tagged_with_new_version" not in codes(only(result, "deployment_regression"))


# --- Fix 2: an ambiguous database timeout does not implicate every database --------------------


def dependency_subjects(result):
    return [h["subject"] for h in by_rule(result, "dependency_timeout")]


def test_ambiguous_database_timeout_is_not_fanned_out():
    result = analyze(make_input(
        ev(1, 0, "orders", level="error", message="Timeout acquiring DB connection"),
        ev(2, 1, "users-db", type="metric", message="ok"),
        ev(3, 1, "billing-db", type="metric", message="ok"),
        detected=5,
    ))
    assert dependency_subjects(result) == ["orders database"]
    assert any("2 database services are known (billing-db, users-db)" in m for m in result["missing_information"])


def test_ambiguous_same_prefix_databases():
    result = analyze(make_input(
        ev(1, 0, "orders-api", level="error", message="Timeout acquiring DB connection"),
        ev(2, 1, "orders-db", type="metric", message="ok"),
        ev(3, 1, "orders-db-replica", type="metric", message="ok"),
        detected=5,
    ))
    assert dependency_subjects(result) == ["orders-api database"]


def test_single_database_service_is_attributed():
    """Guard: the unambiguous case keeps working."""
    result = analyze(make_input(
        ev(1, 0, "orders", level="error", message="Timeout acquiring DB connection"),
        ev(2, 1, "users-db", type="metric", message="ok"),
        detected=5,
    ))
    assert dependency_subjects(result) == ["users-db"]


# --- Fix 3: retry-setting change direction ------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("retry max 5 -> 1", "decrease"),
        ("retry max 1 -> 5", "increase"),
        ("max_retries 5 to 2", "decrease"),
        ("15 -> 1 retries", "decrease"),
        ("retries 3 → 3", "unknown"),
        ("lowered retries 1 -> 3", "increase"),
        ("retry max 5 ->", "unknown"),
        ("retry max -> 1", "unknown"),
        ("retries five -> one", "unknown"),
        ("retry max 5 -> 1.5", "unknown"),
        ("retry lib 1.2 -> 1.3", "unknown"),
        ("lowered retry max 5 -> -1", "decrease"),
        ("retry max 5 -> 1 -> 3", "unknown"),
        ("retries 5 -> 1, timeout 2 -> 10", "unknown"),
        ("lowered retries 5 -> 1, timeout 2 -> 10", "decrease"),
        ("raised timeout, lowered retries", "unknown"),
        ("retries disabled", "decrease"),
        ("re-enabled retries", "increase"),
        ("retry policy updated", "unknown"),
    ],
)
def test_retry_change_direction(text, expected):
    assert signal_function("retry_change_direction")(text) == expected


def retry_incident(change_message: str):
    return make_input(
        ev(1, 0, "s", level="error", message="500"),
        *[ev(i, i * 0.1 + 1, "c", level="warning", message="Retrying s (attempt 2/5)") for i in range(2, 6)],
        ev(9, 8, "c", type="config_change", message=change_message),
        ev(10, 12, "s", type="metric", message="p99 ok"),
        detected=4,
    )


def test_retry_increase_gets_no_intervention_credit():
    h = only(analyze(retry_incident("retry max 1 -> 5")), "retry_amplification")
    assert codes(h) == {"retry_volume": 20, "retries_started_after_failures": -10}
    assert h["score"] == 10


def test_unknown_retry_direction_gets_no_credit_and_is_noted():
    result = analyze(retry_incident("retry policy updated"))
    assert "recovery_after_retry_reduction" not in codes(only(result, "retry_amplification"))
    assert any("could not be determined" in m for m in result["missing_information"])


# --- Fix 4: rollbacks must reference the change (whole-token matching) ---------------------------


@pytest.mark.parametrize(
    "text, ref, expected",
    [
        ("Rollback DEP-12", "DEP-12", True),
        ("Rollback (DEP-12).", "DEP-12", True),
        ("revert of chg-4471.", "CHG-4471", True),
        ("Rollback DEP-123", "DEP-12", False),
        ("Rollback XDEP-12", "DEP-12", False),
        ("Rollback DEP-12-hotfix", "DEP-12", False),
    ],
)
def test_reference_token_boundaries(text, ref, expected):
    assert signal_function("mentions_reference")(text, ref) is expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Rollback v2.1 -> v2.0", True),
        ("Rollback V2.1", True),
        ("rolled back from 2.1.", True),
        ("Rollback 12.1 -> 12.0", False),
        ("Rollback 2.1.5", False),
        ("Rollback 2.10", False),
        ("Rollback 2.1-rc1", False),
        ("Rollback build-2.1", False),
        ("Rollback 2.1_hotfix", False),
    ],
)
def test_version_token_boundaries(text, expected):
    assert signal_function("mentions_version")(text, "2.1") is expected


def rollback_incident(change, rollback):
    return make_input(
        change,
        ev(2, 3, "api", level="error", message="HTTP 500"),
        rollback,
        ev(4, 15, "api", type="metric", message="error rate 0.2%"),
        detected=5,
    )


def test_unrelated_rollback_gets_no_recovery_credit():
    result = analyze(rollback_incident(
        ev(1, 0, "api", type="deployment", message="Deploy api v2.0", ext="DEP-1", attrs={"version": "2.0"}),
        ev(3, 10, "api", type="deployment", original_type="rollback", message="Rollback feature-x v7 -> v6", ext="DEP-9"),
    ))
    assert "recovery_after_rollback" not in codes(only(result, "deployment_regression"))
    assert any("does not reference DEP-1" in m for m in result["missing_information"])


def test_rollback_matched_by_reference_id():
    """Guard: a revert that names the change keeps its credit."""
    result = analyze(rollback_incident(
        ev(1, 0, "api", type="config_change", message="Set pool size 50", ext="CHG-1"),
        ev(3, 10, "api", type="config_change", message="revert of CHG-1", ext="CHG-2"),
    ))
    assert codes(only(result, "deployment_regression"))["recovery_after_rollback"] == 25


def test_rollback_version_token_boundary_in_rule():
    result = analyze(rollback_incident(
        ev(1, 0, "api", type="deployment", message="Deploy api 2.1", ext="DEP-1", attrs={"version": "2.1"}),
        ev(3, 10, "api", type="deployment", original_type="rollback", message="Rollback 12.1 -> 12.0", ext="DEP-9"),
    ))
    assert "recovery_after_rollback" not in codes(only(result, "deployment_regression"))


def test_unidentified_rollback_falls_back_to_same_service():
    result = analyze(rollback_incident(
        ev(1, 0, "api", type="deployment", message="Deploy api"),
        ev(3, 10, "api", type="deployment", original_type="rollback", message="Rollback api"),
    ))
    h = only(result, "deployment_regression")
    assert codes(h)["recovery_after_rollback"] == 25
    assert "unidentified" in factor(h, "recovery_after_rollback")["explanation"]


# --- Fix 5: factor conditions match their explanations and windows --------------------------------


def test_caller_factor_requires_failing_changed_service():
    result = analyze(make_input(
        ev(1, 0, "api", type="deployment", message="Deploy api v2", ext="DEP-1"),
        ev(2, 3, "api", level="info", message="request received", corr="t1"),
        ev(3, 3.1, "web", level="error", message="upstream api returned 502", corr="t1"),
        ev(4, 4, "api", level="error", message="HTTP 500"),
        detected=5,
    ))
    assert "caller_failures_traced_to_service" not in codes(only(result, "deployment_regression"))


def test_user_request_factor_requires_multi_service_failures():
    result = analyze(make_input(
        ev(1, 0, "api", level="error", message="Timeout calling ledger", corr="t1"),
        ev(2, 0.1, "web", level="info", message="request ok", corr="t1"),
        ev(3, 30, "ledger", level="info", message="ledger started"),
        detected=5,
    ))
    assert "user_requests_fail_on_dependency" not in codes(only(result, "dependency_timeout"))


def test_circuit_breaker_outside_window_is_ignored():
    result = analyze(make_input(
        ev(1, -120, "api", level="error", message="Circuit breaker OPEN for ledger"),
        ev(2, 0, "api", level="error", message="Timeout calling ledger"),
        ev(3, 30, "ledger", level="info", message="ledger started"),
        detected=5,
    ))
    assert "circuit_breaker_opened" not in codes(only(result, "dependency_timeout"))


def test_database_breaker_from_non_caller_is_ignored():
    result = analyze(make_input(
        ev(1, 0, "payments-api", level="error", message="Timeout acquiring DB connection"),
        ev(2, 1, "reports", level="error", message="circuit breaker open for DB pool"),
        ev(3, 1, "payments-db", type="metric", message="pool usage 40%"),
        detected=5,
    ))
    assert "circuit_breaker_opened" not in codes(only(result, "dependency_timeout"))
