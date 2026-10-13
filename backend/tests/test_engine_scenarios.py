"""Integration tests: every fictional sample scenario through the real database and API."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.engine as engine_pkg
from app.main import create_app
from app.models import Hypothesis, HypothesisStatus, Incident
from app.seed import seed_scenarios
from tests.conftest import make_record, post_json


@pytest.fixture
def seeded_client(settings):
    """App with all sample scenarios imported (not yet analysed)."""
    app = create_app(settings)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_scenarios(session, settings, analyze=False)
            session.commit()
            ids = {i.title: i.id for i in session.scalars(select(Incident))}
        client.ids = {
            "payment": ids["Checkout payments timing out"],
            "deployment": ids["Order placement errors after orders-service release"],
            "insufficient": ids["Intermittent slow logins reported by some users"],
            "conflicting": ids["Search requests slow and failing"],
        }
        yield client


def analyse(client, incident_id):
    response = client.post(f"/api/v1/incidents/{incident_id}/analysis")
    assert response.status_code in (200, 201), response.text
    return response.json()


def factor_codes(hypothesis):
    return {f["code"]: f["points"] for f in hypothesis["factors"]}


# --- per-scenario expectations ---------------------------------------------------------------


def test_payment_timeouts_scenario(seeded_client):
    body = analyse(seeded_client, seeded_client.ids["payment"])
    result = body["result"]
    assert body["outcome"] == "hypotheses_ranked"
    top, second, third = result["hypotheses"]
    assert (top["rule_id"], top["subject"], top["score"], top["status"]) == ("dependency_timeout", "payments-db", 75, "supported")
    assert (second["rule_id"], second["subject"], second["score"], second["status"]) == ("deployment_regression", "payments-api", 70, "supported")
    assert "CHG-4471" in second["title"]
    assert factor_codes(second)["recovery_after_rollback"] == 25  # revert CHG-4472 then recovery
    # payments-api is a propagator, not the origin:
    assert (third["subject"], third["status"]) == ("payments-api", "proposed")
    assert factor_codes(third)["dependency_is_itself_waiting"] == -20
    # The DB hypothesis and the config change share evidence: likely cause + mechanism.
    assert second["key"] in top["related_hypotheses"]
    assert "both remain open" in result["summary"]


def test_deployment_errors_scenario(seeded_client):
    result = analyse(seeded_client, seeded_client.ids["deployment"])["result"]
    (top,) = result["hypotheses"]
    assert top["title"] == "Regression introduced by deployment DEP-1182, DEP-1183 on orders-service"
    assert (top["score"], top["status"], top["contradiction_points"]) == (90, "supported", 0)
    assert factor_codes(top)["errors_tagged_with_new_version"] == 20
    # inventory-service was healthy and is not implicated anywhere.
    assert all(h["subject"] != "inventory-service" for h in result["hypotheses"])


def test_insufficient_evidence_scenario(seeded_client):
    body = analyse(seeded_client, seeded_client.ids["insufficient"])
    result = body["result"]
    assert body["outcome"] == "insufficient_evidence"
    assert result["hypotheses"] == []
    reasons = result["insufficient_evidence"]["reasons"]
    assert any("warning-or-higher" in r for r in reasons)
    assert any("auth-service" in r for r in reasons)
    assert result["summary"].startswith("INC-") and "insufficient evidence" in result["summary"]
    assert any("Ask reporters" in c for c in result["suggested_checks"])
    assert any("user reports refer to" in m for m in result["missing_information"])
    hypotheses = seeded_client.get(f"/api/v1/incidents/{seeded_client.ids['insufficient']}/hypotheses").json()
    assert hypotheses == []


def test_conflicting_signals_scenario(seeded_client):
    result = analyse(seeded_client, seeded_client.ids["conflicting"])["result"]
    ranked = [(h["rule_id"], h["subject"], h["score"], h["status"]) for h in result["hypotheses"]]
    assert ranked == [
        ("retry_amplification", "search-api", 80, "supported"),
        ("dependency_timeout", "search-index", 20, "proposed"),
        ("deployment_regression", "search-api", 10, "proposed"),
    ]
    retry, dependency, deploy = result["hypotheses"]
    assert factor_codes(retry)["retries_started_after_failures"] == -10
    assert factor_codes(dependency)["dependency_reports_healthy"] == -25
    assert factor_codes(deploy)["errors_before_change"] == -20
    assert factor_codes(deploy)["errors_persist_after_rollback"] == -25
    assert "onset_follows_change" not in factor_codes(deploy)  # errors began before the deploy
    assert deploy["contradicting_event_ids"]
    # The healthy search-index metric is stored as contradicting evidence with an explanation.
    stored = seeded_client.get(f"/api/v1/incidents/{seeded_client.ids['conflicting']}/hypotheses").json()
    dep_links = {l["relation"] for l in stored[1]["evidence_links"]}
    assert dep_links == {"supports", "contradicts"}
    assert all(l["rationale"] for l in stored[1]["evidence_links"])


# --- persistence, reuse and determinism --------------------------------------------------------


def test_analysis_persists_hypotheses_links_and_report(seeded_client):
    incident_id = seeded_client.ids["deployment"]
    body = analyse(seeded_client, incident_id)
    assert body["reused"] is False and body["report_version"] == 1
    assert len(body["evidence_digest"]) == len(body["result_digest"]) == 64

    (hypothesis,) = seeded_client.get(f"/api/v1/incidents/{incident_id}/hypotheses").json()
    assert (hypothesis["rank"], hypothesis["rule_id"], hypothesis["score"]) == (1, "deployment_regression", 90)
    assert hypothesis["confidence"] == 0.9 and hypothesis["status"] == "supported"
    assert hypothesis["analysis_run_id"] == body["id"]
    assert hypothesis["score_breakdown"]["factors"][0]["code"] == "errors_increase_after_change"
    assert all(l["relation"] == "supports" and 0 < l["weight"] <= 1 for l in hypothesis["evidence_links"])

    reports = seeded_client.get(f"/api/v1/incidents/{incident_id}/reports").json()
    assert [(r["version"], r["status"], r["analysis_run_id"]) for r in reports] == [(1, "draft", body["id"])]
    report = seeded_client.get(f"/api/v1/incidents/{incident_id}/reports/1").json()
    assert report["root_cause"] is None  # never auto-confirmed
    assert report["structured_content"]["hypotheses"][0]["title"] == hypothesis["title"]
    md = seeded_client.get(f"/api/v1/incidents/{incident_id}/reports/1/markdown")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert md.text.startswith("# Investigation report: INC-")
    assert "DEP-1183" in md.text and "## Timeline" in md.text

    latest = seeded_client.get(f"/api/v1/incidents/{incident_id}/analysis").json()
    assert latest["id"] == body["id"] and latest["result"] == body["result"]


def test_unchanged_evidence_reuses_run(seeded_client):
    incident_id = seeded_client.ids["payment"]
    first = seeded_client.post(f"/api/v1/incidents/{incident_id}/analysis")
    second = seeded_client.post(f"/api/v1/incidents/{incident_id}/analysis")
    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json()["reused"] is True
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["result_digest"] == first.json()["result_digest"]
    assert len(seeded_client.get(f"/api/v1/incidents/{incident_id}/reports").json()) == 1


def test_new_evidence_creates_new_run_report_and_replaces_engine_hypotheses(seeded_client):
    incident_id = seeded_client.ids["insufficient"]
    first = analyse(seeded_client, incident_id)
    assert first["outcome"] == "insufficient_evidence"
    new_evidence = [
        make_record(timestamp="2026-10-07T08:14:00Z", service="auth-service", severity="error",
                    message="Timeout calling auth-db after 3000 ms", correlation_id="login-1"),
        make_record(timestamp="2026-10-07T08:14:01Z", service="web-login", severity="error",
                    message="upstream auth-service timed out", correlation_id="login-1"),
        make_record(timestamp="2026-10-07T08:15:00Z", service="auth-service", severity="error",
                    message="Timeout calling auth-db after 3000 ms"),
        make_record(timestamp="2026-10-07T08:16:00Z", service="auth-service", severity="error",
                    message="Timeout calling auth-db after 3000 ms"),
        make_record(timestamp="2026-10-07T08:16:00Z", service="auth-db", event_type="metric", severity="warning",
                    message="auth-db connections 100% (max 100)"),
    ]
    assert post_json(seeded_client, incident_id, new_evidence).status_code == 201
    second = analyse(seeded_client, incident_id)
    assert second["reused"] is False and second["id"] != first["id"]
    assert second["evidence_digest"] != first["evidence_digest"]
    assert second["outcome"] == "hypotheses_ranked" and second["report_version"] == 2
    assert second["result"]["hypotheses"][0]["subject"] == "auth-db"
    versions = [r["version"] for r in seeded_client.get(f"/api/v1/incidents/{incident_id}/reports").json()]
    assert versions == [1, 2]
    stored = seeded_client.get(f"/api/v1/incidents/{incident_id}/hypotheses").json()
    assert {h["analysis_run_id"] for h in stored} == {second["id"]}


def test_engine_version_change_triggers_new_run(seeded_client, monkeypatch):
    incident_id = seeded_client.ids["deployment"]
    first = analyse(seeded_client, incident_id)
    monkeypatch.setattr(engine_pkg, "ENGINE_VERSION", "9.9.9-test")
    second = seeded_client.post(f"/api/v1/incidents/{incident_id}/analysis")
    assert second.status_code == 201
    assert second.json()["engine_version"] == "9.9.9-test" and second.json()["id"] != first["id"]


def test_manual_hypotheses_survive_reanalysis(seeded_client):
    incident_id = seeded_client.ids["deployment"]
    analyse(seeded_client, incident_id)
    with seeded_client.app.state.session_factory() as session:
        session.add(Hypothesis(incident_id=incident_id, title="Engineer's theory: bad promo data", status=HypothesisStatus.PROPOSED))
        session.commit()
    post_json(seeded_client, incident_id, [make_record(timestamp="2026-10-03T10:59:00Z", service="orders-service", severity="info", message="all good")])
    analyse(seeded_client, incident_id)
    titles = [h["title"] for h in seeded_client.get(f"/api/v1/incidents/{incident_id}/hypotheses").json()]
    assert titles[-1] == "Engineer's theory: bad promo data"  # unranked hypotheses sort last
    assert sum(1 for t in titles if t.startswith("Regression introduced")) == 1


def test_results_are_identical_across_fresh_databases(tmp_path, settings):
    digests = []
    for n in range(2):
        app = create_app(settings.model_copy(update={"database_url": f"sqlite:///{tmp_path / f'db{n}.sqlite'}"}))
        with TestClient(app) as client:
            with app.state.session_factory() as session:
                seeded = seed_scenarios(session, settings)
                session.commit()
            runs = [client.get(f"/api/v1/incidents/{i}/analysis").json() for i in range(1, len(seeded) + 1)]
            digests.append([(r["evidence_digest"], r["result_digest"]) for r in runs])
    assert digests[0] == digests[1]


def test_investigation_endpoints_404(seeded_client):
    for path in ("analysis", "hypotheses", "reports", "reports/1", "reports/1/markdown"):
        assert seeded_client.get(f"/api/v1/incidents/999/{path}").status_code == 404, path
    assert seeded_client.post("/api/v1/incidents/999/analysis").status_code == 404
    incident_id = seeded_client.ids["payment"]
    response = seeded_client.get(f"/api/v1/incidents/{incident_id}/analysis")
    assert response.status_code == 404 and "no analysis has been run" in response.json()["detail"]
    assert seeded_client.get(f"/api/v1/incidents/{incident_id}/reports/1").status_code == 404
    assert seeded_client.get(f"/api/v1/incidents/{incident_id}/reports/0").status_code == 422


def test_analysis_of_incident_without_evidence(client, incident):
    body = analyse(client, incident["id"])
    assert body["outcome"] == "insufficient_evidence" and body["event_count"] == 0
    assert body["result"]["insufficient_evidence"]["reasons"][0] == "No evidence has been imported for this incident."
