from fastapi import APIRouter, Request

from .identity import require_admin
from .intel_service import service

router = APIRouter()


@router.get("/api/source-health")
def list_source_health(request: Request, offset: int = 0, limit: int = 20):
    return {"data": service.source_health_page(require_admin(request), offset, limit)}
