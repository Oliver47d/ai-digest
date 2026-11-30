from typing import Annotated

from fastapi import APIRouter, Body, Request

from .identity import require_admin
from .intel_service import service

router = APIRouter()


@router.get("/api/candidates")
def list_candidates(request: Request, offset: int = 0, limit: int = 20):
    return {"data": service.candidates_page(require_admin(request), offset, limit)}


@router.get("/api/candidates/{candidate_id}")
def get_candidates(candidate_id: str, request: Request):
    return {"data": service.candidate_detail(require_admin(request), candidate_id)}


@router.post("/api/candidates/import")
def create_candidates_import(request: Request, body: Annotated[dict, Body()]):
    return {"data": service.import_items(require_admin(request), body)}


@router.post("/api/candidates/review")
def create_candidates_review(request: Request, body: Annotated[dict, Body()]):
    return {"data": service.review(require_admin(request), body)}
