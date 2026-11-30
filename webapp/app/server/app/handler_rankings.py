from fastapi import APIRouter, Request
from .identity import require_reader
from .intel_service import service

router = APIRouter()

@router.get('/api/rankings')
def list_rankings(request: Request):
    return {'data': service.rankings(require_reader(request))}
