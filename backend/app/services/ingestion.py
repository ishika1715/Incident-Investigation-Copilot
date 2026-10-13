"""Evidence import: decode -> parse -> validate/normalise every record -> de-duplicate -> persist.

Imports are atomic: if any record is invalid nothing is stored and every problem is reported.
"""

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ImportValidationError, InvalidRequestError, RecordError, UnsupportedMediaTypeError
from app.models import EventLevel, EvidenceEvent, EvidenceImport, EvidenceSourceType, ImportFormat, Incident
from app.services.catalog import get_or_create_services
from app.services.normalization import (
    compute_fingerprint,
    normalize_event_type,
    normalize_service_name,
    normalize_severity,
    parse_timestamp,
    resolve_timezone,
)

CONTENT_TYPES: dict[str, ImportFormat] = {
    "application/json": ImportFormat.JSON,
    "text/csv": ImportFormat.CSV,
    "application/csv": ImportFormat.CSV,
}
EXTENSIONS: dict[str, ImportFormat] = {".json": ImportFormat.JSON, ".csv": ImportFormat.CSV}

REQUIRED_FIELDS = ("timestamp", "event_type", "severity", "message")
OPTIONAL_FIELDS = ("service", "correlation_id", "event_id", "attributes")
KNOWN_FIELDS = frozenset(REQUIRED_FIELDS + OPTIONAL_FIELDS)
MAX_MESSAGE_LENGTH = 10_000
MAX_REPORTED_DUPLICATES = 100
_SQL_IN_CHUNK = 500


@dataclass(frozen=True)
class NormalizedRecord:
    record: int
    occurred_at: datetime
    original_timestamp: str
    service: str | None
    source_type: EvidenceSourceType
    original_event_type: str
    level: EventLevel
    original_severity: str
    message: str
    correlation_id: str | None
    external_id: str | None
    attributes: dict[str, Any] | None
    fingerprint: str


@dataclass
class DuplicateRecord:
    record: int
    reason: str  # "duplicate_in_file" | "already_imported"
    duplicate_of_record: int | None = None
    duplicate_of_event_id: int | None = None


@dataclass
class ImportOutcome:
    evidence_import: EvidenceImport
    duplicates: list[DuplicateRecord] = field(default_factory=list)
    out_of_order_records: int = 0
    earliest_event_at: datetime | None = None
    latest_event_at: datetime | None = None
    identical_file_previously_imported: bool = False


# --- request-level helpers ---------------------------------------------------


def detect_format(content_type: str | None) -> ImportFormat:
    media_type = (content_type or "").split(";", 1)[0].strip().lower()
    if media_type not in CONTENT_TYPES:
        raise UnsupportedMediaTypeError(
            f"unsupported Content-Type '{media_type or 'missing'}'; use application/json or text/csv"
        )
    return CONTENT_TYPES[media_type]


def format_from_filename(filename: str) -> ImportFormat:
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix not in EXTENSIONS:
        raise ImportValidationError(f"unsupported file extension '{suffix}'; use .json or .csv")
    return EXTENSIONS[suffix]


def sanitize_filename(raw: str | None, file_format: ImportFormat) -> str:
    """Keep only a safe base name for provenance; never store client-side directory paths."""
    name = PureWindowsPath(PurePosixPath(raw or "").name).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:255]
    return name or f"upload.{file_format.value}"


def parse_timezone_hint(name: str | None) -> tzinfo | None:
    if name is None:
        return None
    try:
        return resolve_timezone(name)
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from None


# --- parsing -----------------------------------------------------------------


def _file_error(message: str) -> ImportValidationError:
    return ImportValidationError(message, [RecordError(message=message)])


def decode_text(data: bytes) -> str:
    if not data.strip():
        raise _file_error("file is empty")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _file_error("file is not valid UTF-8 text") from None
    if not text.strip():
        raise _file_error("file is empty")
    return text


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not allowed in JSON evidence")


def parse_json_records(text: str, max_records: int) -> list[Any]:
    try:
        document = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise _file_error(f"malformed JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from None
    except ValueError as exc:
        raise _file_error(f"malformed JSON: {exc}") from None
    if isinstance(document, dict) and isinstance(document.get("events"), list):
        records = document["events"]
    elif isinstance(document, list):
        records = document
    else:
        raise _file_error('JSON must be an array of event objects or an object with an "events" array')
    if not records:
        raise _file_error("file contains no events")
    if len(records) > max_records:
        raise _file_error(f"file has {len(records)} records; the limit is {max_records}")
    return records


def parse_csv_records(text: str, max_records: int) -> list[Any]:
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader, None)
        if header is None:
            raise _file_error("file is empty")
        columns = [name.strip().lower() for name in header]
        if any(not name for name in columns):
            raise _file_error("CSV header contains an empty column name")
        duplicated = sorted({name for name in columns if columns.count(name) > 1})
        if duplicated:
            raise _file_error(f"CSV header repeats column(s): {', '.join(duplicated)}")
        missing = [name for name in REQUIRED_FIELDS if name not in columns]
        if missing:
            raise _file_error(f"CSV header is missing required column(s): {', '.join(missing)}")

        records: list[Any] = []
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue  # blank line
            if len(records) >= max_records:
                raise _file_error(f"file has more than {max_records} records")
            if len(row) != len(columns):
                records.append(
                    RecordError(
                        record=len(records) + 1,
                        message=f"row has {len(row)} fields but the header has {len(columns)} "
                        f"(CSV line {reader.line_num})",
                    )
                )
                continue
            # Original header spelling is kept for extra columns that become attributes.
            records.append({original.strip(): cell for original, cell in zip(header, row, strict=True)})
    except csv.Error as exc:
        raise _file_error(f"malformed CSV at line {reader.line_num}: {exc}") from None
    if not records:
        raise _file_error("file contains no events")
    return records


# --- record validation -------------------------------------------------------


def _optional_text(value: Any, name: str, max_length: int, errors: list[str]) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        errors.append(f"{name}: must be a string")
        return None
    value = value.strip()
    if len(value) > max_length:
        errors.append(f"{name}: must be at most {max_length} characters")
        return None
    return value or None


def normalize_record(
    raw: Any, record: int, file_format: ImportFormat, default_tz: tzinfo | None
) -> NormalizedRecord | list[RecordError]:
    if isinstance(raw, RecordError):
        return [raw]
    if not isinstance(raw, dict):
        return [RecordError(record=record, message="record must be an object")]

    fields: dict[str, Any] = {}
    extras: dict[str, Any] = {}
    errors: list[RecordError] = []

    def fail(name: str | None, message: str) -> None:
        errors.append(RecordError(record=record, field=name, message=message))

    for key, value in raw.items():
        if not isinstance(key, str):
            continue
        canonical = key.strip().lower()
        if file_format is ImportFormat.CSV and isinstance(value, str) and not value.strip():
            value = None  # empty CSV cell == absent
        if canonical in KNOWN_FIELDS:
            if canonical in fields:
                fail(canonical, "field is given more than once")
            fields[canonical] = value
        elif value is not None:
            extras[key.strip()] = value

    for name in REQUIRED_FIELDS:
        value = fields.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            fail(name, "field is required")
    if errors:
        return errors

    raw_ts = fields["timestamp"]
    try:
        occurred_at = parse_timestamp(raw_ts, default_tz)
    except ValueError as exc:
        fail("timestamp", str(exc))
        occurred_at = None

    normalized: dict[str, Any] = {}
    for name, normalizer in (("severity", normalize_severity), ("event_type", normalize_event_type)):
        value = fields[name]
        if not isinstance(value, str):
            fail(name, "must be a string")
        elif len(value.strip()) > (32 if name == "severity" else 64):
            fail(name, "value is too long")
        else:
            try:
                normalized[name] = normalizer(value)
            except ValueError as exc:
                fail(name, str(exc))

    message = fields["message"]
    if not isinstance(message, str):
        fail("message", "must be a string")
    elif len(message.strip()) > MAX_MESSAGE_LENGTH:
        fail("message", f"must be at most {MAX_MESSAGE_LENGTH} characters")
    else:
        message = message.strip()

    text_errors: list[str] = []
    service_raw = _optional_text(fields.get("service"), "service", 200, text_errors)
    correlation_id = _optional_text(fields.get("correlation_id"), "correlation_id", 128, text_errors)
    external_id = _optional_text(fields.get("event_id"), "event_id", 255, text_errors)
    for text_error in text_errors:
        name, _, reason = text_error.partition(": ")
        fail(name, reason)

    service = None
    if service_raw is not None:
        try:
            service = normalize_service_name(service_raw)
        except ValueError as exc:
            fail("service", str(exc))

    attributes = fields.get("attributes")
    if isinstance(attributes, str) and file_format is ImportFormat.CSV:
        try:
            attributes = json.loads(attributes)
        except json.JSONDecodeError:
            fail("attributes", "must be a JSON object")
            attributes = None
    if attributes is not None and not isinstance(attributes, dict):
        fail("attributes", "must be an object")
        attributes = None
    if attributes is not None or extras:
        merged = dict(attributes or {})
        for key in sorted(extras.keys() & merged.keys()):
            fail(key, "appears both as a column/field and inside attributes")
        merged.update(extras)
        attributes = merged or None

    if errors:
        return errors

    return NormalizedRecord(
        record=record,
        occurred_at=occurred_at,
        original_timestamp=str(raw_ts).strip()[:64],
        service=service,
        source_type=normalized["event_type"],
        original_event_type=fields["event_type"].strip(),
        level=normalized["severity"],
        original_severity=fields["severity"].strip(),
        message=message,
        correlation_id=correlation_id,
        external_id=external_id,
        attributes=attributes,
        fingerprint=compute_fingerprint(
            external_id=external_id,
            occurred_at=occurred_at,
            service=service,
            source_type=normalized["event_type"],
            level=normalized["severity"],
            message=message,
            correlation_id=correlation_id,
        ),
    )


def validate_records(
    raw_records: list[Any], file_format: ImportFormat, default_tz: tzinfo | None
) -> list[NormalizedRecord]:
    valid: list[NormalizedRecord] = []
    errors: list[RecordError] = []
    for position, raw in enumerate(raw_records, start=1):
        result = normalize_record(raw, position, file_format, default_tz)
        if isinstance(result, list):
            errors.extend(result)
        else:
            valid.append(result)
    if errors:
        failed = len({e.record for e in errors})
        raise ImportValidationError(
            f"{failed} of {len(raw_records)} records failed validation; nothing was imported", errors
        )
    return valid


# --- persistence -------------------------------------------------------------


def _existing_fingerprints(session: Session, incident_id: int, fingerprints: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for start in range(0, len(fingerprints), _SQL_IN_CHUNK):
        chunk = fingerprints[start : start + _SQL_IN_CHUNK]
        rows = session.execute(
            select(EvidenceEvent.fingerprint, EvidenceEvent.id).where(
                EvidenceEvent.incident_id == incident_id, EvidenceEvent.fingerprint.in_(chunk)
            )
        )
        found.update({fp: event_id for fp, event_id in rows})
    return found


def import_evidence(
    session: Session,
    incident: Incident,
    data: bytes,
    file_format: ImportFormat,
    *,
    filename: str | None = None,
    timezone_name: str | None = None,
    max_records: int,
) -> ImportOutcome:
    default_tz = parse_timezone_hint(timezone_name)
    text = decode_text(data)
    parse = parse_json_records if file_format is ImportFormat.JSON else parse_csv_records
    records = validate_records(parse(text, max_records), file_format, default_tz)

    content_sha256 = hashlib.sha256(data).hexdigest()
    previously_imported = (
        session.scalar(
            select(EvidenceImport.id).where(
                EvidenceImport.incident_id == incident.id,
                EvidenceImport.content_sha256 == content_sha256,
            )
        )
        is not None
    )

    existing = _existing_fingerprints(session, incident.id, sorted({r.fingerprint for r in records}))
    first_seen: dict[str, int] = {}
    accepted: list[NormalizedRecord] = []
    duplicates: list[DuplicateRecord] = []
    for rec in records:
        if rec.fingerprint in existing:
            duplicates.append(
                DuplicateRecord(rec.record, "already_imported", duplicate_of_event_id=existing[rec.fingerprint])
            )
        elif rec.fingerprint in first_seen:
            duplicates.append(
                DuplicateRecord(rec.record, "duplicate_in_file", duplicate_of_record=first_seen[rec.fingerprint])
            )
        else:
            first_seen[rec.fingerprint] = rec.record
            accepted.append(rec)

    out_of_order = 0
    latest_so_far: datetime | None = None
    for rec in records:
        if latest_so_far is not None and rec.occurred_at < latest_so_far:
            out_of_order += 1
        latest_so_far = rec.occurred_at if latest_so_far is None else max(latest_so_far, rec.occurred_at)

    services = get_or_create_services(session, {r.service for r in accepted if r.service})
    evidence_import = EvidenceImport(
        incident_id=incident.id,
        filename=sanitize_filename(filename, file_format),
        file_format=file_format,
        content_sha256=content_sha256,
        size_bytes=len(data),
        timezone_hint=timezone_name,
        total_records=len(records),
        imported_count=len(accepted),
        duplicate_count=len(duplicates),
    )
    session.add(evidence_import)
    session.flush()
    session.add_all(
        EvidenceEvent(
            incident_id=incident.id,
            service=services[rec.service] if rec.service else None,
            source_type=rec.source_type,
            level=rec.level,
            occurred_at=rec.occurred_at,
            message=rec.message,
            correlation_id=rec.correlation_id,
            external_id=rec.external_id,
            attributes=rec.attributes,
            fingerprint=rec.fingerprint,
            import_id=evidence_import.id,
            source_record=rec.record,
            original_timestamp=rec.original_timestamp,
            original_severity=rec.original_severity,
            original_event_type=rec.original_event_type,
        )
        for rec in accepted
    )
    session.flush()

    timestamps = [r.occurred_at for r in records]
    return ImportOutcome(
        evidence_import=evidence_import,
        duplicates=duplicates,
        out_of_order_records=out_of_order,
        earliest_event_at=min(timestamps),
        latest_event_at=max(timestamps),
        identical_file_previously_imported=previously_imported,
    )
