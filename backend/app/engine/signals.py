"""Event classification by documented keyword patterns (see docs/investigation-engine.md).

All matching is case-insensitive and deterministic. Patterns are intentionally conservative:
an event that matches nothing simply contributes no signal.
"""

import re

from app.engine.model import EventFact

LEVELS = ("debug", "info", "warning", "error", "critical")
PROBLEM_SOURCE_TYPES = frozenset({"log", "metric", "alert", "other"})
CHANGE_SOURCE_TYPES = frozenset({"deployment", "config_change"})

TIMEOUT_RE = re.compile(
    r"\btime[\s-]?out\b|\btimed[\s-]out\b|\bdeadline exceeded\b|\bpool exhausted\b|connection acquisition took",
    re.IGNORECASE,
)
DATABASE_RE = re.compile(
    r"\b(?:db|database|sql|postgres(?:ql)?|mysql|connection pool)\b|\bpool exhausted\b", re.IGNORECASE
)
DATABASE_SERVICE_RE = re.compile(r"(?:^|[-.])(?:db|database|postgres|mysql|sql)(?:[-.]|$)")
RETRY_RE = re.compile(r"\bretr(?:y|ies|ying|ied)\b|\bbackoff\b|\battempt \d+\s*/\s*\d+", re.IGNORECASE)
RETRY_SETTING_RE = re.compile(r"retr(?:y|ies)", re.IGNORECASE)
ROLLBACK_RE = re.compile(r"\broll(?:ed)?[\s-]?back\b|\brevert(?:ed|ing)?\b", re.IGNORECASE)
RECOVERY_RE = re.compile(r"\b(?:resolved|recovered|restored|healthy|normal|baseline)\b", re.IGNORECASE)
HEALTHY_RE = re.compile(r"\b(?:healthy|normal)\b", re.IGNORECASE)
LOAD_RE = re.compile(r"\b(?:request rate|requests per second|rps|qps|traffic)\b", re.IGNORECASE)
CIRCUIT_OPEN_RE = re.compile(r"circuit[\s-]breaker\s+(?:is\s+)?open", re.IGNORECASE)


def level_rank(level: str) -> int:
    return LEVELS.index(level)


def at_least(event: EventFact, level: str) -> bool:
    return level_rank(event.level) >= level_rank(level)


def is_change(event: EventFact) -> bool:
    return event.source_type in CHANGE_SOURCE_TYPES


def is_rollback(event: EventFact) -> bool:
    """A change that undoes an earlier change (remediation, never a cause candidate)."""
    if not is_change(event):
        return False
    original = (event.original_event_type or "").strip().lower()
    return original == "rollback" or bool(ROLLBACK_RE.search(event.message))


def is_problem(event: EventFact) -> bool:
    """Warning-or-higher system telemetry. User tickets and changes are excluded."""
    return event.source_type in PROBLEM_SOURCE_TYPES and at_least(event, "warning")


def is_error(event: EventFact) -> bool:
    return event.source_type in PROBLEM_SOURCE_TYPES and at_least(event, "error")


def is_timeout(event: EventFact) -> bool:
    return is_problem(event) and bool(TIMEOUT_RE.search(event.message))


def is_database_related(event: EventFact) -> bool:
    return bool(DATABASE_RE.search(event.message))


def is_database_service(name: str) -> bool:
    return bool(DATABASE_SERVICE_RE.search(name))


def is_retry(event: EventFact) -> bool:
    return event.source_type in PROBLEM_SOURCE_TYPES and bool(RETRY_RE.search(event.message))


def changes_retry_settings(event: EventFact) -> bool:
    return is_change(event) and bool(RETRY_SETTING_RE.search(event.message))


def is_recovery(event: EventFact) -> bool:
    """Info-level metric, or info-level log/alert saying resolved/recovered/normal."""
    if event.source_type not in PROBLEM_SOURCE_TYPES or at_least(event, "warning"):
        return False
    return event.source_type == "metric" or bool(RECOVERY_RE.search(event.message))


def is_healthy(event: EventFact) -> bool:
    return (
        event.source_type in PROBLEM_SOURCE_TYPES
        and not at_least(event, "warning")
        and bool(HEALTHY_RE.search(event.message))
    )


def is_degradation(event: EventFact) -> bool:
    """A warning-or-higher metric or alert about the service itself."""
    return event.source_type in {"metric", "alert"} and at_least(event, "warning")


def is_load_increase(event: EventFact) -> bool:
    return is_problem(event) and bool(LOAD_RE.search(event.message))


def is_circuit_open(event: EventFact) -> bool:
    return bool(CIRCUIT_OPEN_RE.search(event.message))


def _service_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9-]){re.escape(name)}(?![a-z0-9-])", re.IGNORECASE)


def mentioned_services(event: EventFact, known: tuple[str, ...]) -> tuple[str, ...]:
    """Known service names (other than the event's own) that appear in its message."""
    return tuple(
        name for name in known if name != event.service and _service_pattern(name).search(event.message)
    )


# A comparison "A -> B" between standalone integers. Wrapped in a lookahead so overlapping
# comparisons in a chain ("5 -> 1 -> 3") are all found. Integers touching letters, digits,
# "_", "-" or "." on the left (and "-"/letters/digits/"_" or ".<digit>" on the right) are not
# standalone, which rejects versions (1.2 -> 1.3), decimals (1.5) and negatives (-1).
_COMPARISON_RE = re.compile(
    r"(?=(?<![\w.\-])(\d+)\s*(?:->|→|=>|\bto\b)\s*(\d+)(?![\w\-]|\.\d))", re.IGNORECASE
)
_DECREASE_WORDS_RE = re.compile(r"\b(?:lower(?:ed)?|reduced?|decreased?|limit(?:ed)?|disabled?)\b", re.IGNORECASE)
_INCREASE_WORDS_RE = re.compile(r"\b(?:raised?|increased?|enabled?)\b", re.IGNORECASE)


def retry_change_direction(text: str) -> str:
    """``"decrease"``, ``"increase"`` or ``"unknown"`` for a retry-setting change message.

    1. Exactly one valid numeric comparison decides (equal values -> unknown).
    2. Otherwise (no comparison, or an ambiguous chain/multiple comparisons) wording decides:
       only decrease words -> decrease, only increase words -> increase, both or neither -> unknown.
    Negation ("not reduced") is not understood.
    """
    comparisons = [(int(m.group(1)), int(m.group(2))) for m in _COMPARISON_RE.finditer(text)]
    if len(comparisons) == 1:
        before, after = comparisons[0]
        if after < before:
            return "decrease"
        if after > before:
            return "increase"
        return "unknown"
    decrease = bool(_DECREASE_WORDS_RE.search(text))
    increase = bool(_INCREASE_WORDS_RE.search(text))
    if decrease and not increase:
        return "decrease"
    if increase and not decrease:
        return "increase"
    return "unknown"


def mentions_reference(text: str, reference: str) -> bool:
    """Whole-token, case-insensitive match of an id such as ``CHG-4471`` (not ``CHG-44712`` or ``XCHG-4471``)."""
    if not reference:
        return False
    pattern = rf"(?<![A-Za-z0-9_\-]){re.escape(reference)}(?![A-Za-z0-9_\-])"
    return bool(re.search(pattern, text, re.IGNORECASE))


def mentions_version(text: str, version: str) -> bool:
    """Whole-token match of a version, optional ``v`` prefix (``v2.1`` yes; ``12.1``, ``2.1.5``, ``2.1-rc1`` no)."""
    if not version:
        return False
    pattern = rf"(?<![A-Za-z0-9_.\-])v?{re.escape(version)}(?![A-Za-z0-9_\-]|\.\d)"
    return bool(re.search(pattern, text, re.IGNORECASE))
