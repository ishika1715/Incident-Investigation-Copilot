"""Domain enumerations shared by models and schemas."""

from enum import StrEnum


class Severity(StrEnum):
    SEV1 = "sev1"  # critical, customer-wide outage
    SEV2 = "sev2"  # major degradation
    SEV3 = "sev3"  # minor / partial impact
    SEV4 = "sev4"  # low, no customer impact


class IncidentStatus(StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"
    CLOSED = "closed"


class EvidenceSourceType(StrEnum):
    LOG = "log"
    METRIC = "metric"
    ALERT = "alert"
    DEPLOYMENT = "deployment"
    CONFIG_CHANGE = "config_change"
    TICKET = "ticket"
    OTHER = "other"


class EventLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class HypothesisStatus(StrEnum):
    PROPOSED = "proposed"
    SUPPORTED = "supported"
    REFUTED = "refuted"
    CONFIRMED = "confirmed"


class EvidenceRelation(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    NEUTRAL = "neutral"


class ReportStatus(StrEnum):
    DRAFT = "draft"
    FINAL = "final"


class ImportFormat(StrEnum):
    JSON = "json"
    CSV = "csv"


class AnalysisOutcome(StrEnum):
    HYPOTHESES_RANKED = "hypotheses_ranked"
    INCONCLUSIVE = "inconclusive"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
