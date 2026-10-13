"""Runs the investigation engine for an incident and persists its output.

* Unchanged evidence + same engine version -> the stored run is returned (``reused=True``).
* Otherwise a new AnalysisRun is stored, engine-generated hypotheses are replaced
  (hypotheses entered by people, i.e. ``rule_id IS NULL``, are left alone), and a new
  draft InvestigationReport version is created.
"""

from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

import app.engine as engine_pkg
from app.engine.engine import analyze, evidence_digest, result_digest
from app.engine.model import EngineInput, EventFact, IncidentFact
from app.errors import NotFoundError
from app.models import (
    AnalysisOutcome,
    AnalysisRun,
    EvidenceEvent,
    Hypothesis,
    HypothesisEvidence,
    HypothesisStatus,
    Incident,
    InvestigationReport,
)
from app.models.enums import EvidenceRelation

MAX_TITLE = 200


@dataclass
class AnalysisOutcomeRecord:
    run: AnalysisRun
    report: InvestigationReport | None
    reused: bool


def load_engine_input(session: Session, incident: Incident) -> EngineInput:
    events = session.scalars(
        select(EvidenceEvent)
        .where(EvidenceEvent.incident_id == incident.id)
        .options(selectinload(EvidenceEvent.service))
        .order_by(EvidenceEvent.occurred_at, EvidenceEvent.id)
    ).all()
    return EngineInput(
        incident=IncidentFact(
            id=incident.id,
            reference=incident.reference,
            title=incident.title,
            severity=incident.severity.value,
            detected_at=incident.detected_at,
            primary_service=incident.primary_service_name,
        ),
        events=tuple(
            EventFact(
                id=e.id,
                occurred_at=e.occurred_at,
                source_type=e.source_type.value,
                level=e.level.value,
                message=e.message,
                service=e.service_name,
                correlation_id=e.correlation_id,
                external_id=e.external_id,
                original_event_type=e.original_event_type,
                attributes=e.attributes,
            )
            for e in events
        ),
    )


def _unique_title(title: str, used: set[str]) -> str:
    title = title[:MAX_TITLE]
    candidate, n = title, 2
    while candidate in used:
        suffix = f" ({n})"
        candidate, n = title[: MAX_TITLE - len(suffix)] + suffix, n + 1
    used.add(candidate)
    return candidate


def _store_hypotheses(session: Session, incident: Incident, run: AnalysisRun, result: dict) -> None:
    session.execute(delete(Hypothesis).where(Hypothesis.incident_id == incident.id, Hypothesis.rule_id.is_not(None)))
    used = set(session.scalars(select(Hypothesis.title).where(Hypothesis.incident_id == incident.id)))
    for h in result["hypotheses"]:
        hypothesis = Hypothesis(
            incident_id=incident.id,
            analysis_run_id=run.id,
            rule_id=h["rule_id"],
            rank=h["rank"],
            score=h["score"],
            title=_unique_title(h["title"], used),
            description=h["statement"],
            status=HypothesisStatus(h["status"]),
            confidence=h["confidence"],
            score_breakdown={
                k: h[k]
                for k in (
                    "key", "score", "support_points", "contradiction_points", "correlational_points",
                    "corroborating_points", "correlation_only", "notes", "factors",
                )
            },
        )
        session.add(hypothesis)
        session.flush()
        session.add_all(
            HypothesisEvidence(
                incident_id=incident.id,
                hypothesis_id=hypothesis.id,
                evidence_event_id=link["event_id"],
                relation=EvidenceRelation(link["relation"]),
                weight=link["weight"],
                rationale=link["rationale"],
            )
            for link in h["evidence_links"]
        )


def run_analysis(session: Session, incident: Incident) -> AnalysisOutcomeRecord:
    version = engine_pkg.ENGINE_VERSION
    data = load_engine_input(session, incident)
    digest = evidence_digest(data)
    existing = session.scalar(
        select(AnalysisRun).where(
            AnalysisRun.incident_id == incident.id,
            AnalysisRun.engine_version == version,
            AnalysisRun.evidence_digest == digest,
        )
    )
    if existing:
        report = session.scalar(select(InvestigationReport).where(InvestigationReport.analysis_run_id == existing.id))
        return AnalysisOutcomeRecord(existing, report, reused=True)

    result = analyze(data)
    markdown = result.pop("markdown")
    run = AnalysisRun(
        incident_id=incident.id,
        engine_version=version,
        evidence_digest=digest,
        event_count=len(data.events),
        outcome=AnalysisOutcome(result["outcome"]),
        result=result,
        result_digest=result_digest(result),
    )
    session.add(run)
    session.flush()
    _store_hypotheses(session, incident, run, result)

    next_version = (session.scalar(
        select(func.max(InvestigationReport.version)).where(InvestigationReport.incident_id == incident.id)
    ) or 0) + 1
    report = InvestigationReport(
        incident_id=incident.id,
        version=next_version,
        title=f"{incident.reference} investigation report v{next_version}"[:MAX_TITLE],
        summary=result["summary"],
        root_cause=None,  # only a person may record a confirmed root cause
        content_markdown=markdown,
        structured_content=result,
        analysis_run_id=run.id,
    )
    session.add(report)
    session.flush()
    return AnalysisOutcomeRecord(run, report, reused=False)


def latest_run(session: Session, incident_id: int) -> AnalysisRun:
    run = session.scalar(
        select(AnalysisRun).where(AnalysisRun.incident_id == incident_id).order_by(AnalysisRun.id.desc()).limit(1)
    )
    if run is None:
        raise NotFoundError(f"no analysis has been run for incident {incident_id}")
    return run


def list_hypotheses(session: Session, incident_id: int) -> list[Hypothesis]:
    return list(session.scalars(
        select(Hypothesis)
        .where(Hypothesis.incident_id == incident_id)
        .options(selectinload(Hypothesis.evidence_links))
        .order_by(Hypothesis.rank.is_(None), Hypothesis.rank, Hypothesis.id)
    ))


def list_reports(session: Session, incident_id: int) -> list[InvestigationReport]:
    return list(session.scalars(
        select(InvestigationReport).where(InvestigationReport.incident_id == incident_id).order_by(InvestigationReport.version)
    ))


def get_report(session: Session, incident_id: int, version: int) -> InvestigationReport:
    report = session.scalar(
        select(InvestigationReport).where(
            InvestigationReport.incident_id == incident_id, InvestigationReport.version == version
        )
    )
    if report is None:
        raise NotFoundError(f"report version {version} not found for incident {incident_id}")
    return report
