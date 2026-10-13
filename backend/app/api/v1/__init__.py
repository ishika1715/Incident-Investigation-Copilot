from fastapi import APIRouter

from app.api.v1 import analysis, events, health, incidents, services

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(incidents.router)
api_router.include_router(analysis.router)
api_router.include_router(events.router)
api_router.include_router(services.router)
