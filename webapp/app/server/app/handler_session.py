from fastapi import APIRouter, Request
from .identity import require_reader
from .intel_service import service

router = APIRouter()

@router.get('/api/session')
def list_session(request: Request):
    principal = require_reader(request)
    return {'data': {'username': principal.username, 'role': principal.role,
                     'storage_ready': service.storage_ready()}}
