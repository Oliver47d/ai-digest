from fastapi import APIRouter, Request
from .identity import require_reader
from .intel_service import service

router = APIRouter()

@router.get('/api/library')
def list_library(
    request: Request, range: str = '3d', slice: str = 'all', query: str = '',
    offset: int = 0, limit: int = 20, view: str = 'editorial',
):
    principal = require_reader(request)
    return {'data': service.library(principal, range, slice, query, offset, limit, view)}

@router.get('/api/library/{item_id}')
def get_library(item_id: str, request: Request, revision: str=''):
    return {'data': service.detail(require_reader(request), item_id, revision)}
