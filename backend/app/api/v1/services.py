from fastapi import APIRouter
from sqlalchemy import select

from app.api.v1.deps import DbSession
from app.models import Service
from app.schemas import ServiceRead

router = APIRouter(prefix="/services", tags=["services"])


@router.get("", response_model=list[ServiceRead])
def list_services(db: DbSession) -> list[Service]:
    return list(db.scalars(select(Service).order_by(Service.name)))
