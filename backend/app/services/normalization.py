"""Deterministic normalisation rules for imported evidence. Documented in docs/ingestion.md."""

import hashlib
import math
import re
from datetime import UTC, datetime, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models.enums import EventLevel, EvidenceSourceType

LEVEL_ORDER: tuple[EventLevel, ...] = (
    EventLevel.DEBUG,
    EventLevel.INFO,
    EventLevel.WARNING,
    EventLevel.ERROR,
    EventLevel.CRITICAL,
)

SEVERITY_ALIASES: dict[str, EventLevel] = {
    **dict.fromkeys(["debug", "trace", "verbose"], EventLevel.DEBUG),
    **dict.fromkeys(
        ["info", "information", "informational", "notice", "ok", "low", "sev4", "p4"], EventLevel.INFO
    ),
    **dict.fromkeys(["warning", "warn", "medium", "sev3", "p3"], EventLevel.WARNING),
    **dict.fromkeys(["error", "err", "severe", "high", "sev2", "p2"], EventLevel.ERROR),
    **dict.fromkeys(
        ["critical", "crit", "fatal", "panic", "emergency", "emerg", "alert", "sev1", "p1"],
        EventLevel.CRITICAL,
    ),
}

EVENT_TYPE_ALIASES: dict[str, EvidenceSourceType] = {
    **dict.fromkeys(["log", "logs", "log_line", "app_log", "application_log"], EvidenceSourceType.LOG),
    **dict.fromkeys(["metric", "metrics", "measurement", "metric_breach"], EvidenceSourceType.METRIC),
    **dict.fromkeys(["alert", "alarm", "page", "monitor", "alert_fired"], EvidenceSourceType.ALERT),
    **dict.fromkeys(
        ["deployment", "deploy", "release", "rollout", "rollback"], EvidenceSourceType.DEPLOYMENT
    ),
    **dict.fromkeys(
        ["config_change", "config", "configuration", "configuration_change", "feature_flag", "flag_change"],
        EvidenceSourceType.CONFIG_CHANGE,
    ),
    **dict.fromkeys(
        ["ticket", "support_ticket", "customer_report", "user_report"], EvidenceSourceType.TICKET
    ),
    **dict.fromkeys(["other", "note"], EvidenceSourceType.OTHER),
}

MIN_TIMESTAMP = datetime(2000, 1, 1, tzinfo=UTC)
MAX_TIMESTAMP = datetime(2100, 1, 1, tzinfo=UTC)
EPOCH_MILLIS_THRESHOLD = 100_000_000_000  # numbers at or above this are milliseconds
_EPOCH_RE = re.compile(r"^\d+(\.\d+)?$")
_SERVICE_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,99}$")


def _show(value: object, limit: int = 40) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _alias_key(value: str) -> str:
    return re.sub(r"[\s.\-]+", "_", value.strip().lower())


def normalize_severity(raw: str) -> EventLevel:
    level = SEVERITY_ALIASES.get(_alias_key(raw))
    if level is None:
        raise ValueError(
            f"unknown severity '{_show(raw)}'; use debug, info, warning, error, critical "
            "or an alias listed in docs/ingestion.md"
        )
    return level


def normalize_event_type(raw: str) -> EvidenceSourceType:
    source_type = EVENT_TYPE_ALIASES.get(_alias_key(raw))
    if source_type is None:
        allowed = ", ".join(t.value for t in EvidenceSourceType)
        raise ValueError(
            f"unknown event type '{_show(raw)}'; use {allowed} or an alias listed in docs/ingestion.md"
        )
    return source_type


def normalize_service_name(raw: str) -> str:
    """Lower-case, trim, and join words with hyphens: ``" Payments_API "`` -> ``"payments-api"``."""
    name = re.sub(r"[\s_]+", "-", raw.strip().lower())
    if not _SERVICE_RE.match(name):
        raise ValueError(
            f"invalid service name '{_show(raw)}'; use letters, digits, '.', '-' (max 100 characters)"
        )
    return name


def levels_at_or_above(minimum: EventLevel) -> list[EventLevel]:
    return list(LEVEL_ORDER[LEVEL_ORDER.index(minimum) :])


def resolve_timezone(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown timezone '{_show(name)}'; use an IANA name such as 'Asia/Kolkata' or 'UTC'") from None


def _from_epoch(value: float) -> datetime:
    if not math.isfinite(value):
        raise ValueError("timestamp must be a finite number")
    seconds = value / 1000 if abs(value) >= EPOCH_MILLIS_THRESHOLD else value
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except (OverflowError, OSError, ValueError):
        raise ValueError("timestamp is outside the supported range (2000-01-01 to 2099-12-31 UTC)") from None


def parse_timestamp(raw: object, default_tz: tzinfo | None = None) -> datetime:
    """Parse an ISO 8601 string or Unix epoch (seconds, or milliseconds when >= 1e11) into aware UTC.

    Values without an offset are interpreted in ``default_tz`` and rejected if none is given.
    """
    if isinstance(raw, bool):
        raise ValueError("timestamp must be an ISO 8601 string or a Unix epoch number")
    if isinstance(raw, int | float):
        value = _from_epoch(float(raw))
    elif isinstance(raw, str):
        text = raw.strip()
        if len(text) > 64:
            raise ValueError("timestamp is longer than 64 characters")
        if _EPOCH_RE.match(text):
            value = _from_epoch(float(text))
        else:
            if not re.search(r"\d[Tt ]\d", text):
                raise ValueError(f"timestamp '{_show(text)}' must include a time, e.g. 2026-09-14T14:02:05Z")
            try:
                value = datetime.fromisoformat(text)
            except ValueError:
                raise ValueError(f"timestamp '{_show(text)}' is not valid ISO 8601") from None
            if value.tzinfo is None:
                if default_tz is None:
                    raise ValueError(
                        f"timestamp '{_show(text)}' has no UTC offset; add one (e.g. 'Z' or '+05:30') "
                        "or pass the timezone query parameter"
                    )
                value = value.replace(tzinfo=default_tz)
    else:
        raise ValueError("timestamp must be an ISO 8601 string or a Unix epoch number")

    value = value.astimezone(UTC)
    if not MIN_TIMESTAMP <= value < MAX_TIMESTAMP:
        raise ValueError("timestamp is outside the supported range (2000-01-01 to 2099-12-31 UTC)")
    return value


def compute_fingerprint(
    *,
    external_id: str | None,
    occurred_at: datetime,
    service: str | None,
    source_type: EvidenceSourceType,
    level: EventLevel,
    message: str,
    correlation_id: str | None,
) -> str:
    """Identity used by the duplicate-ingestion policy.

    With an ``event_id`` the source system's id alone decides identity (first write wins).
    Without one, identity is the normalised content; ``attributes`` are deliberately excluded.
    """
    if external_id:
        parts = ["external_id", external_id]
    else:
        parts = [
            "content",
            occurred_at.astimezone(UTC).isoformat(),
            service or "",
            source_type.value,
            level.value,
            " ".join(message.split()),
            correlation_id or "",
        ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
