"""Plain data types shared by the engine modules."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

# How a scoring factor knows what it claims. Correlational bases only show co-occurrence;
# corroborating bases tie the effect to the cause through ids, the subject's own telemetry,
# or the result of an intervention.
Basis = Literal["temporal", "service_identity", "explicit_link", "direct_observation", "intervention"]
CORRELATIONAL_BASES: frozenset[str] = frozenset({"temporal", "service_identity"})


@dataclass(frozen=True)
class EventFact:
    id: int
    occurred_at: datetime
    source_type: str
    level: str
    message: str
    service: str | None = None
    correlation_id: str | None = None
    external_id: str | None = None
    original_event_type: str | None = None
    attributes: dict[str, Any] | None = field(default=None, hash=False, compare=True)


@dataclass(frozen=True)
class IncidentFact:
    id: int
    reference: str
    title: str
    severity: str
    detected_at: datetime
    primary_service: str | None = None


@dataclass(frozen=True)
class EngineInput:
    incident: IncidentFact
    events: tuple[EventFact, ...]


@dataclass(frozen=True)
class Factor:
    """One transparent scoring step: positive points support, negative points contradict."""

    code: str
    points: int
    basis: Basis
    explanation: str
    event_ids: tuple[int, ...] = ()

    @property
    def relation(self) -> str:
        return "supports" if self.points > 0 else "contradicts"


@dataclass
class Candidate:
    rule_id: str
    key: str  # stable identity used for tie-breaking, e.g. "dependency_timeout:payments-db"
    title: str
    statement: str
    subject: str | None
    factors: list[Factor]
    checks: list[str]
    missing: list[str] = field(default_factory=list)


def iso(value: datetime) -> str:
    """UTC ISO 8601 with a ``Z`` suffix: the only datetime format in engine output."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
