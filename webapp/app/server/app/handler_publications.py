from fastapi import APIRouter, Request, Body
from .identity import require_admin, require_reader
from .intel_service import service, TABLE_FROZEN, eq

router = APIRouter()

@router.get('/api/publications')
def list_publications(request: Request, offset: int=0, limit: int=20):
    return {'data': service.records_page(require_reader(request), TABLE_FROZEN, offset, limit,
        conditions=[eq('record_type', 'manifest')],
        fields=['publication_id','publication_title','published_at','item_count','status'])}

@router.post('/api/publications')
def create_publications(request: Request, body: dict=Body(...)):
    return {'data': service.publish(require_admin(request), body)}

@router.post('/api/publications/withdraw')
def create_publications_withdraw(request: Request, body: dict=Body(...)):
    return {'data': service.withdraw(require_admin(request), body)}
