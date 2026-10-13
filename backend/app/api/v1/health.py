from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response, status

from app import __version__
from app.database import check_database
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
def health(request: Request, response: Response) -> HealthResponse:
    """Liveness plus a database round-trip. Returns 503 when the database is unreachable."""
    settings = request.app.state.settings
    database_ok = check_database(request.app.state.engine)
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if database_ok else "degraded",
        app_name=settings.app_name,
        version=__version__,
        environment=settings.environment,
        database="ok" if database_ok else "unavailable",
        timestamp=datetime.now(UTC),
    )
