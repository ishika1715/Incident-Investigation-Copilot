from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.models import Incident, Severity
from app.schemas import (
    EvidenceEventCreate,
    HypothesisCreate,
    HypothesisEvidenceCreate,
    IncidentCreate,
    IncidentRead,
    ServiceCreate,
)

T0 = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


def test_incident_create_trims_and_validates():
    incident = IncidentCreate(title="  Checkout down  ", severity="sev1", detected_at=T0)
    assert incident.title == "Checkout down"
    assert incident.severity is Severity.SEV1


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "", "severity": "sev1", "detected_at": T0},
        {"title": "t", "severity": "sev9", "detected_at": T0},
        {"title": "t", "severity": "sev1", "detected_at": datetime(2026, 10, 1)},  # naive
        {"title": "t", "severity": "sev1", "detected_at": T0, "resolved_at": T0 - timedelta(minutes=1)},
        {"title": "t", "severity": "sev1", "detected_at": T0, "reference": "INC-1"},  # server-assigned
    ],
)
def test_incident_create_rejects_invalid_payloads(payload):
    with pytest.raises(ValidationError):
        IncidentCreate(**payload)


def test_incident_read_from_orm_object():
    incident = Incident(
        id=1, reference="INC-0001", title="t", severity=Severity.SEV2, status="open",
        detected_at=T0, created_at=T0, updated_at=T0, evidence_count=0,
    )
    assert IncidentRead.model_validate(incident).reference == "INC-0001"


def test_other_create_schemas_enforce_ranges():
    with pytest.raises(ValidationError):
        ServiceCreate(name="api", tier=5)
    with pytest.raises(ValidationError):
        HypothesisCreate(title="h", confidence=1.5)
    with pytest.raises(ValidationError):
        HypothesisEvidenceCreate(evidence_event_id=1, relation="supports", weight=-1)
    with pytest.raises(ValidationError):
        EvidenceEventCreate(source_type="tweet", occurred_at=T0, message="m")
    assert EvidenceEventCreate(source_type="log", occurred_at=T0, message="m").level == "info"
