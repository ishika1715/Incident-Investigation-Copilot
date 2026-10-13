"""Builders for synthetic engine inputs (unit tests run without a database)."""

from datetime import UTC, datetime, timedelta

from app.engine.model import EngineInput, EventFact, IncidentFact

T0 = datetime(2026, 9, 14, 14, 0, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def ev(event_id: int, minutes: float, service: str | None = None, *, type: str = "log", level: str = "info",
       message: str = "message", corr: str | None = None, ext: str | None = None,
       original_type: str | None = None, attrs: dict | None = None) -> EventFact:
    return EventFact(
        id=event_id, occurred_at=at(minutes), source_type=type, level=level, message=message, service=service,
        correlation_id=corr, external_id=ext, original_event_type=original_type or type, attributes=attrs,
    )


def make_input(*events: EventFact, detected: float = 10, primary: str | None = None) -> EngineInput:
    return EngineInput(
        incident=IncidentFact(
            id=1, reference="INC-0001", title="Test incident", severity="sev2",
            detected_at=at(detected), primary_service=primary,
        ),
        events=tuple(events),
    )
