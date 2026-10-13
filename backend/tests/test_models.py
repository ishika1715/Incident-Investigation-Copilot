from datetime import UTC, datetime, timedelta, timezone
from itertools import count

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, StatementError

from app.models import (
    EventLevel,
    EvidenceEvent,
    EvidenceRelation,
    EvidenceSourceType,
    Hypothesis,
    HypothesisEvidence,
    HypothesisStatus,
    Incident,
    IncidentStatus,
    InvestigationReport,
    ReportStatus,
    Service,
    Severity,
)

T0 = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)
_fingerprints = count(1)


def fingerprint() -> str:
    """A unique, well-formed (64 hex chars) fingerprint for hand-built events."""
    return f"{next(_fingerprints):064x}"


def make_incident(session, reference="INC-0001", **overrides):
    values = dict(reference=reference, title="Checkout latency spike", severity=Severity.SEV2, detected_at=T0)
    values.update(overrides)
    incident = Incident(**values)
    session.add(incident)
    session.flush()
    return incident


def make_event(session, incident, **overrides):
    values = dict(
        incident=incident,
        source_type=EvidenceSourceType.LOG,
        level=EventLevel.ERROR,
        occurred_at=T0 + timedelta(minutes=1),
        message="upstream timeout after 30s",
        fingerprint=fingerprint(),
    )
    values.update(overrides)
    event = EvidenceEvent(**values)
    session.add(event)
    session.flush()
    return event


def assert_violates(session, constraint_fragment: str):
    with pytest.raises(IntegrityError) as excinfo:
        session.flush()
    session.rollback()
    assert constraint_fragment in str(excinfo.value.orig)


# --- defaults and timestamps -------------------------------------------------


def test_full_graph_round_trip_with_defaults(session):
    service = Service(name="payments-api", owner_team="payments", tier=1)
    incident = make_incident(session, primary_service=service)
    event = make_event(session, incident, service=service, attributes={"status": 504})
    hypothesis = Hypothesis(incident=incident, title="DB connection pool exhausted", confidence=0.6)
    session.add(hypothesis)
    hypothesis.evidence_links.append(
        HypothesisEvidence(evidence_event=event, relation=EvidenceRelation.SUPPORTS)
    )
    incident.reports.append(InvestigationReport(title="Draft RCA"))
    session.commit()
    session.expire_all()

    stored = session.scalars(select(Incident)).one()
    assert stored.status is IncidentStatus.OPEN
    assert stored.primary_service.name == "payments-api"
    assert stored.evidence_events[0].attributes == {"status": 504}
    assert stored.evidence_events[0].service_id == service.id
    link = stored.hypotheses[0].evidence_links[0]
    assert link.incident_id == incident.id
    assert link.weight == 1.0
    assert stored.hypotheses[0].status is HypothesisStatus.PROPOSED
    report = stored.reports[0]
    assert (report.version, report.status, report.content_markdown) == (1, ReportStatus.DRAFT, "")


def test_timestamps_are_set_and_returned_as_aware_utc(session):
    incident = make_incident(session)
    session.commit()
    session.expire_all()
    incident = session.get(Incident, incident.id)
    for value in (incident.created_at, incident.updated_at, incident.detected_at):
        assert value.tzinfo is UTC
    assert incident.detected_at == T0


def test_updated_at_changes_on_update(session):
    incident = make_incident(session)
    session.commit()
    before = incident.updated_at
    incident.status = IncidentStatus.INVESTIGATING
    session.commit()
    assert incident.updated_at > before
    assert incident.created_at <= before


def test_non_utc_offsets_are_normalised_to_utc(session):
    ist = timezone(timedelta(hours=5, minutes=30))
    incident = make_incident(session, detected_at=datetime(2026, 10, 1, 14, 30, tzinfo=ist))
    session.commit()
    session.expire_all()
    assert session.get(Incident, incident.id).detected_at == T0


def test_naive_datetimes_are_rejected(session):
    session.add(Incident(reference="INC-9", title="x", severity=Severity.SEV4, detected_at=datetime(2026, 1, 1)))
    with pytest.raises(StatementError, match="naive datetime"):
        session.flush()
    session.rollback()


# --- service ----------------------------------------------------------------


def test_service_name_is_unique(session):
    session.add_all([Service(name="auth"), Service(name="auth")])
    assert_violates(session, "UNIQUE constraint failed: services.name")


@pytest.mark.parametrize("tier", [0, 5])
def test_service_tier_range(session, tier):
    session.add(Service(name="auth", tier=tier))
    assert_violates(session, "ck_services_tier_range")


def test_service_name_not_blank(session):
    session.add(Service(name="   "))
    assert_violates(session, "ck_services_name_not_blank")


def test_deleting_service_detaches_incidents_and_events(session):
    service = Service(name="search")
    incident = make_incident(session, primary_service=service)
    make_event(session, incident, service=service)
    session.commit()
    session.execute(text("DELETE FROM services"))
    session.commit()
    session.expire_all()
    incident = session.get(Incident, incident.id)
    assert incident.primary_service_id is None
    assert incident.evidence_events[0].service_id is None


# --- incident ---------------------------------------------------------------


def test_incident_reference_is_unique(session):
    make_incident(session)
    session.add(Incident(reference="INC-0001", title="other", severity=Severity.SEV3, detected_at=T0))
    assert_violates(session, "UNIQUE constraint failed: incidents.reference")


@pytest.mark.parametrize("field", ["resolved_at", "mitigated_at"])
def test_incident_cannot_end_before_it_was_detected(session, field):
    session.add(
        Incident(
            reference="INC-1", title="t", severity=Severity.SEV1, detected_at=T0,
            **{field: T0 - timedelta(seconds=1)},
        )
    )
    assert_violates(session, f"ck_incidents_{field.split('_')[0]}_after_detected")


def test_incident_required_fields(session):
    session.add(Incident(reference="INC-1", title="t", detected_at=T0))  # no severity
    assert_violates(session, "NOT NULL constraint failed: incidents.severity")


def test_incident_unknown_primary_service_is_rejected(session):
    session.add(Incident(reference="INC-1", title="t", severity=Severity.SEV3, detected_at=T0, primary_service_id=999))
    assert_violates(session, "FOREIGN KEY constraint failed")


def test_invalid_enum_value_is_rejected_by_database(session):
    with pytest.raises(IntegrityError, match="ck_incidents_severity"):
        session.execute(
            text(
                "INSERT INTO incidents (reference, title, severity, status, detected_at, created_at, updated_at) "
                "VALUES ('INC-1', 't', 'sev9', 'open', '2026-10-01', '2026-10-01', '2026-10-01')"
            )
        )
    session.rollback()


def test_invalid_enum_value_is_rejected_by_orm(session):
    session.add(Incident(reference="INC-1", title="t", severity="sev9", detected_at=T0))
    with pytest.raises(StatementError):
        session.flush()
    session.rollback()


def test_deleting_incident_cascades_in_database(session):
    incident = make_incident(session)
    event = make_event(session, incident)
    hypothesis = Hypothesis(incident=incident, title="h")
    session.add(hypothesis)
    hypothesis.evidence_links.append(HypothesisEvidence(evidence_event=event, relation=EvidenceRelation.SUPPORTS))
    incident.reports.append(InvestigationReport(title="r"))
    session.commit()

    # Raw SQL proves ON DELETE CASCADE is enforced by SQLite, not only by the ORM.
    session.execute(text("DELETE FROM incidents"))
    session.commit()
    for model in (EvidenceEvent, Hypothesis, HypothesisEvidence, InvestigationReport):
        assert session.scalars(select(model)).all() == []


def test_deleting_incident_via_orm_cascades(session):
    incident = make_incident(session)
    make_event(session, incident)
    session.commit()
    session.delete(incident)
    session.commit()
    assert session.scalars(select(EvidenceEvent)).all() == []


# --- evidence ---------------------------------------------------------------


def test_evidence_requires_existing_incident(session):
    session.add(
        EvidenceEvent(
            incident_id=12345, source_type=EvidenceSourceType.ALERT, occurred_at=T0, message="alert fired",
            fingerprint=fingerprint(),
        )
    )
    assert_violates(session, "FOREIGN KEY constraint failed")


def test_evidence_message_not_blank(session):
    incident = make_incident(session)
    session.add(
        EvidenceEvent(
            incident=incident, source_type=EvidenceSourceType.LOG, occurred_at=T0, message=" ",
            fingerprint=fingerprint(),
        )
    )
    assert_violates(session, "ck_evidence_events_message_not_blank")


def test_evidence_fingerprint_is_unique_per_incident(session):
    incident = make_incident(session)
    make_event(session, incident, fingerprint="a" * 64)
    session.add(
        EvidenceEvent(
            incident=incident, source_type=EvidenceSourceType.LOG, occurred_at=T0, message="dup",
            fingerprint="a" * 64,
        )
    )
    assert_violates(session, "UNIQUE constraint failed: evidence_events.incident_id, evidence_events.fingerprint")


def test_same_fingerprint_allowed_in_different_incidents(session):
    first = make_incident(session)
    second = make_incident(session, reference="INC-0002")
    make_event(session, first, fingerprint="b" * 64)
    make_event(session, second, fingerprint="b" * 64)
    assert len(first.evidence_events) == len(second.evidence_events) == 1


def test_fingerprint_must_be_sha256_length(session):
    incident = make_incident(session)
    session.add(
        EvidenceEvent(
            incident=incident, source_type=EvidenceSourceType.LOG, occurred_at=T0, message="m", fingerprint="short"
        )
    )
    assert_violates(session, "ck_evidence_events_fingerprint_sha256")


# --- hypothesis and links ---------------------------------------------------


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_hypothesis_confidence_range(session, confidence):
    incident = make_incident(session)
    session.add(Hypothesis(incident=incident, title="h", confidence=confidence))
    assert_violates(session, "ck_hypotheses_confidence_range")


def test_hypothesis_title_unique_per_incident(session):
    first = make_incident(session)
    second = make_incident(session, reference="INC-0002")
    session.add_all([Hypothesis(incident=first, title="DNS"), Hypothesis(incident=second, title="DNS")])
    session.flush()  # same title on different incidents is fine
    session.add(Hypothesis(incident=first, title="DNS"))
    assert_violates(session, "UNIQUE constraint failed: hypotheses.incident_id, hypotheses.title")


def test_link_is_unique_per_hypothesis_and_event(session):
    incident = make_incident(session)
    event = make_event(session, incident)
    hypothesis = Hypothesis(incident=incident, title="h")
    session.add(hypothesis)
    session.flush()
    for _ in range(2):
        session.add(
            HypothesisEvidence(
                incident_id=incident.id, hypothesis_id=hypothesis.id,
                evidence_event_id=event.id, relation=EvidenceRelation.SUPPORTS,
            )
        )
    assert_violates(session, "UNIQUE constraint failed: hypothesis_evidence.hypothesis_id")


def test_link_cannot_cross_incidents(session):
    incident_a = make_incident(session)
    incident_b = make_incident(session, reference="INC-0002")
    event_b = make_event(session, incident_b)
    hypothesis_a = Hypothesis(incident=incident_a, title="h")
    session.add(hypothesis_a)
    session.flush()
    session.add(
        HypothesisEvidence(
            incident_id=incident_a.id, hypothesis_id=hypothesis_a.id,
            evidence_event_id=event_b.id, relation=EvidenceRelation.SUPPORTS,
        )
    )
    assert_violates(session, "FOREIGN KEY constraint failed")


@pytest.mark.parametrize("weight", [-0.5, 1.5])
def test_link_weight_range(session, weight):
    incident = make_incident(session)
    event = make_event(session, incident)
    hypothesis = Hypothesis(incident=incident, title="h")
    session.add(hypothesis)
    hypothesis.evidence_links.append(
        HypothesisEvidence(evidence_event=event, relation=EvidenceRelation.CONTRADICTS, weight=weight)
    )
    assert_violates(session, "ck_hypothesis_evidence_weight_range")


def test_deleting_evidence_removes_its_links_only(session):
    incident = make_incident(session)
    event = make_event(session, incident)
    hypothesis = Hypothesis(incident=incident, title="h")
    session.add(hypothesis)
    hypothesis.evidence_links.append(HypothesisEvidence(evidence_event=event, relation=EvidenceRelation.NEUTRAL))
    session.commit()
    session.execute(text("DELETE FROM evidence_events"))
    session.commit()
    assert session.scalars(select(HypothesisEvidence)).all() == []
    assert session.scalars(select(Hypothesis)).one().title == "h"


# --- reports ----------------------------------------------------------------


def test_report_version_unique_per_incident(session):
    incident = make_incident(session)
    session.add_all([InvestigationReport(incident=incident, title="v1"), InvestigationReport(incident=incident, title="v1 again")])
    assert_violates(session, "UNIQUE constraint failed: investigation_reports.incident_id")


def test_report_version_must_be_positive(session):
    incident = make_incident(session)
    session.add(InvestigationReport(incident=incident, title="r", version=0))
    assert_violates(session, "ck_investigation_reports_version_positive")


@pytest.mark.parametrize(
    "status, finalized_at, ok",
    [
        (ReportStatus.DRAFT, None, True),
        (ReportStatus.FINAL, T0, True),
        (ReportStatus.FINAL, None, False),
        (ReportStatus.DRAFT, T0, False),
    ],
)
def test_report_finalized_at_matches_status(session, status, finalized_at, ok):
    incident = make_incident(session)
    session.add(InvestigationReport(incident=incident, title="r", status=status, finalized_at=finalized_at))
    if ok:
        session.flush()
    else:
        assert_violates(session, "ck_investigation_reports_finalized_at_matches_status")
