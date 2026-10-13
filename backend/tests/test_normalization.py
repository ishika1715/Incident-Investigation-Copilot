from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.models import EventLevel, EvidenceSourceType
from app.services.normalization import (
    SEVERITY_ALIASES,
    compute_fingerprint,
    levels_at_or_above,
    normalize_event_type,
    normalize_service_name,
    normalize_severity,
    parse_timestamp,
    resolve_timezone,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("ERROR", EventLevel.ERROR),
        (" err ", EventLevel.ERROR),
        ("WARN", EventLevel.WARNING),
        ("Sev1", EventLevel.CRITICAL),
        ("P2", EventLevel.ERROR),
        ("fatal", EventLevel.CRITICAL),
        ("notice", EventLevel.INFO),
        ("ok", EventLevel.INFO),
        ("trace", EventLevel.DEBUG),
    ],
)
def test_severity_aliases(raw, expected):
    assert normalize_severity(raw) is expected


def test_every_canonical_severity_maps_to_itself():
    for level in EventLevel:
        assert SEVERITY_ALIASES[level.value] is level


@pytest.mark.parametrize("raw", ["", "urgent", "5", "errorr"])
def test_unknown_severity_rejected(raw):
    with pytest.raises(ValueError, match="unknown severity"):
        normalize_severity(raw)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Deploy", EvidenceSourceType.DEPLOYMENT),
        ("rollback", EvidenceSourceType.DEPLOYMENT),
        ("config-change", EvidenceSourceType.CONFIG_CHANGE),
        ("Feature Flag", EvidenceSourceType.CONFIG_CHANGE),
        ("support_ticket", EvidenceSourceType.TICKET),
        ("alarm", EvidenceSourceType.ALERT),
        ("metrics", EvidenceSourceType.METRIC),
        ("other", EvidenceSourceType.OTHER),
    ],
)
def test_event_type_aliases(raw, expected):
    assert normalize_event_type(raw) is expected


def test_unknown_event_type_rejected():
    with pytest.raises(ValueError, match="unknown event type 'tweet'"):
        normalize_event_type("tweet")


@pytest.mark.parametrize(
    "raw, expected",
    [(" Payments_API ", "payments-api"), ("checkout web", "checkout-web"), ("db.primary-1", "db.primary-1")],
)
def test_service_names_normalised(raw, expected):
    assert normalize_service_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "-leading", "pay$ments", "x" * 101])
def test_invalid_service_names_rejected(raw):
    with pytest.raises(ValueError, match="invalid service name"):
        normalize_service_name(raw)


EXPECTED = datetime(2026, 9, 14, 14, 2, 5, tzinfo=UTC)


@pytest.mark.parametrize(
    "raw",
    [
        "2026-09-14T14:02:05Z",
        "2026-09-14T14:02:05+00:00",
        "2026-09-14 19:32:05+05:30",
        "2026-09-14T10:02:05-04:00",
        1789394525,
        1789394525000,
        "1789394525",
        1789394525.0,
    ],
)
def test_timestamps_normalised_to_utc(raw):
    value = parse_timestamp(raw)
    assert value == EXPECTED
    assert value.tzinfo is UTC


def test_naive_timestamp_uses_timezone_hint():
    assert parse_timestamp("2026-09-14 19:32:05", ZoneInfo("Asia/Kolkata")) == EXPECTED


@pytest.mark.parametrize(
    "raw, message",
    [
        ("yesterday", "must include a time"),
        ("2026-09-14", "must include a time"),
        ("2026-13-45T25:00:00Z", "not valid ISO 8601"),
        ("2026-09-14T14:02:05", "no UTC offset"),
        ("1999-12-31T23:59:59Z", "outside the supported range"),
        ("2100-01-01T00:00:00Z", "outside the supported range"),
        (0, "outside the supported range"),
        (10**20, "outside the supported range"),
        (float("nan"), "finite"),
        (True, "ISO 8601 string or a Unix epoch"),
        (None, "ISO 8601 string or a Unix epoch"),
        ({"t": 1}, "ISO 8601 string or a Unix epoch"),
        ("2026-09-14T14:02:05." + "1" * 60 + "Z", "longer than 64"),
    ],
)
def test_invalid_timestamps_rejected(raw, message):
    with pytest.raises(ValueError, match=message):
        parse_timestamp(raw)


def test_resolve_timezone():
    assert str(resolve_timezone("Asia/Kolkata")) == "Asia/Kolkata"
    for bad in ("Mars/Olympus", "../../etc/passwd", ""):
        with pytest.raises(ValueError, match="unknown timezone"):
            resolve_timezone(bad)


def test_levels_at_or_above():
    assert levels_at_or_above(EventLevel.ERROR) == [EventLevel.ERROR, EventLevel.CRITICAL]
    assert len(levels_at_or_above(EventLevel.DEBUG)) == 5


def _fp(**overrides):
    values = dict(
        external_id=None,
        occurred_at=EXPECTED,
        service="payments-api",
        source_type=EvidenceSourceType.LOG,
        level=EventLevel.ERROR,
        message="Timeout acquiring DB connection",
        correlation_id="pay-1",
    )
    values.update(overrides)
    return compute_fingerprint(**values)


def test_fingerprint_is_deterministic_and_whitespace_insensitive():
    assert _fp() == _fp()
    assert _fp() == _fp(message="  Timeout   acquiring DB\nconnection ")
    assert len(_fp()) == 64


def test_fingerprint_changes_with_content():
    base = _fp()
    assert base != _fp(service="checkout-web")
    assert base != _fp(level=EventLevel.WARNING)
    assert base != _fp(correlation_id=None)
    assert base != _fp(occurred_at=datetime(2026, 9, 14, 14, 2, 6, tzinfo=UTC))


def test_fingerprint_uses_only_external_id_when_present():
    assert _fp(external_id="ALRT-1") == _fp(external_id="ALRT-1", message="different text", service=None)
    assert _fp(external_id="ALRT-1") != _fp(external_id="ALRT-2")
