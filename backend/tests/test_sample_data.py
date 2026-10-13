"""The shipped fictional datasets must stay importable and keep the properties the docs describe."""

import pytest
from sqlalchemy import select

from app.models import EvidenceEvent, Incident
from app.seed import SAMPLE_DATA_DIR, main, seed_scenarios


@pytest.fixture
def seeded(session, settings):
    results = {r.name: r for r in seed_scenarios(session, settings)}
    session.commit()
    return results


def incident_named(session, title_fragment):
    return session.scalars(select(Incident).where(Incident.title.contains(title_fragment))).one()


def test_all_scenarios_import(seeded):
    assert set(seeded) == {"payment_timeouts", "deployment_errors", "insufficient_evidence", "conflicting_signals"}
    assert (seeded["payment_timeouts"].imported, seeded["payment_timeouts"].duplicates) == (18, 1)
    assert (seeded["deployment_errors"].imported, seeded["deployment_errors"].duplicates) == (15, 0)
    assert (seeded["insufficient_evidence"].imported, seeded["insufficient_evidence"].duplicates) == (3, 0)
    assert (seeded["conflicting_signals"].imported, seeded["conflicting_signals"].duplicates) == (17, 0)


def test_payment_scenario_normalisation(session, seeded):
    incident = incident_named(session, "payments timing out")
    events = incident.evidence_events  # ordered by occurred_at
    assert [e.occurred_at for e in events] == sorted(e.occurred_at for e in events)
    by_external = {e.external_id: e for e in events if e.external_id}
    assert by_external["ALRT-90211"].message.endswith("for 2m")  # first delivery kept
    epoch_event = next(e for e in events if e.original_timestamp == "1789394580000")
    assert epoch_event.occurred_at.isoformat() == "2026-09-14T14:03:00+00:00"
    ist_event = next(e for e in events if e.original_timestamp == "2026-09-14T19:32:05+05:30")
    assert ist_event.occurred_at.isoformat() == "2026-09-14T14:02:05+00:00"
    correlated = {e.service.name for e in events if e.correlation_id == "pay-7f3a1"}
    assert correlated == {"payments-api", "checkout-web"}


def test_deployment_scenario_uses_timezone_hint(session, seeded):
    incident = incident_named(session, "orders-service release")
    first = incident.evidence_events[0]
    assert first.original_timestamp == "2026-10-03 15:50:00"
    assert first.occurred_at.isoformat() == "2026-10-03T10:20:00+00:00"
    assert first.attributes == {"version": "2.13.4", "error_rate_pct": "0.3", "region": "ap-south-1"}
    assert incident.imports[0].timezone_hint == "Asia/Kolkata"
    assert {e.original_event_type for e in incident.evidence_events if e.source_type == "deployment"} == {
        "deploy", "rollback"
    }


def test_insufficient_evidence_scenario_is_thin(session, seeded):
    incident = incident_named(session, "slow logins")
    events = incident.evidence_events
    assert len(events) == 3
    assert all(e.level in ("debug", "info") for e in events)
    assert not any(e.correlation_id for e in events)


def test_seed_cli_refuses_to_reseed_without_reset(settings, monkeypatch, capsys):
    monkeypatch.setattr("app.seed.get_settings", lambda: settings)
    assert main([]) == 0
    assert main([]) == 1
    assert "--reset" in capsys.readouterr().err
    assert main(["--reset"]) == 0


def test_sample_dir_has_readme():
    assert (SAMPLE_DATA_DIR / "README.md").exists()


def test_no_event_left_without_provenance(session, seeded):
    assert all(e.import_id and e.source_record for e in session.scalars(select(EvidenceEvent)))
