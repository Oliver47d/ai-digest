from typing import Annotated

from fastapi import APIRouter, Body, Request

from .identity import require_admin
from .intel_service import service

router = APIRouter()


@router.post("/api/collection-runs")
def create_collection_runs(request: Request, body: Annotated[dict, Body()]):
    return {"data": service.record_run(require_admin(request), body)}
