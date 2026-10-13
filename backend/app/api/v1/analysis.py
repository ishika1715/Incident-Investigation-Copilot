from typing import Annotated

from fastapi import APIRouter, Path, Response, status
from fastapi.responses import PlainTextResponse

from app.api.v1.deps import DbSession
from app.schemas import (
    AnalysisResponse,
    AnalysisRunRead,
    HypothesisDetail,
    InvestigationReportRead,
    InvestigationReportSummary,
)
from app.services import analysis as analysis_service
from app.services import incidents as incident_service

router = APIRouter(prefix="/incidents/{incident_id}", tags=["investigation"])

IncidentId = Annotated[int, Path(ge=1)]


@router.post(
    "/analysis",
    response_model=AnalysisResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Run the deterministic investigation engine",
    description=(
        "Correlates the incident's evidence, generates and scores hypotheses, links evidence and "
        "writes a new draft report version. Returns 200 with `reused: true` (and no new report) "
        "when the evidence and engine version are unchanged since a previous run."
    ),
    responses={200: {"model": AnalysisResponse, "description": "Unchanged evidence: stored run returned"}},
)
def run_analysis(incident_id: IncidentId, db: DbSession, response: Response) -> AnalysisResponse:
    incident = incident_service.get_incident(db, incident_id)
    record = analysis_service.run_analysis(db, incident)
    db.commit()
    if record.reused:
        response.status_code = status.HTTP_200_OK
    return AnalysisResponse(
        **AnalysisRunRead.model_validate(record.run).model_dump(),
        reused=record.reused,
        report_version=record.report.version if record.report else None,
    )


@router.get("/analysis", response_model=AnalysisRunRead, summary="Latest analysis run")
def get_latest_analysis(incident_id: IncidentId, db: DbSession) -> AnalysisRunRead:
    incident_service.get_incident(db, incident_id)
    return AnalysisRunRead.model_validate(analysis_service.latest_run(db, incident_id))


@router.get("/hypotheses", response_model=list[HypothesisDetail], summary="Current hypotheses, ranked")
def list_hypotheses(incident_id: IncidentId, db: DbSession) -> list[HypothesisDetail]:
    incident_service.get_incident(db, incident_id)
    return [HypothesisDetail.model_validate(h) for h in analysis_service.list_hypotheses(db, incident_id)]


@router.get("/reports", response_model=list[InvestigationReportSummary], summary="Report versions")
def list_reports(incident_id: IncidentId, db: DbSession) -> list[InvestigationReportSummary]:
    incident_service.get_incident(db, incident_id)
    return [InvestigationReportSummary.model_validate(r) for r in analysis_service.list_reports(db, incident_id)]


@router.get("/reports/{version}", response_model=InvestigationReportRead, summary="One report version")
def get_report(incident_id: IncidentId, version: Annotated[int, Path(ge=1)], db: DbSession) -> InvestigationReportRead:
    incident_service.get_incident(db, incident_id)
    return InvestigationReportRead.model_validate(analysis_service.get_report(db, incident_id, version))


@router.get(
    "/reports/{version}/markdown",
    response_class=PlainTextResponse,
    summary="One report version as Markdown",
    responses={200: {"content": {"text/markdown": {}}}},
)
def get_report_markdown(incident_id: IncidentId, version: Annotated[int, Path(ge=1)], db: DbSession) -> PlainTextResponse:
    incident_service.get_incident(db, incident_id)
    report = analysis_service.get_report(db, incident_id, version)
    return PlainTextResponse(report.content_markdown, media_type="text/markdown; charset=utf-8")
