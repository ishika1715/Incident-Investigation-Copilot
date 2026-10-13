from pydantic import AwareDatetime, Field

from app.schemas.common import APIModel, ORMReadModel


class ServiceCreate(APIModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    owner_team: str | None = Field(default=None, max_length=100)
    tier: int = Field(default=3, ge=1, le=4)


class ServiceRead(ORMReadModel):
    id: int
    name: str
    description: str | None
    owner_team: str | None
    tier: int
    created_at: AwareDatetime
    updated_at: AwareDatetime
