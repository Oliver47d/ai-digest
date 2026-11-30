"""Portable application entry; no platform clients, timers or default identity."""

from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.routing import Mount

from .static import serve_frontend
from .mcp.server import create_mcp
from . import (
    handler_session,
    handler_library,
    handler_rankings,
    handler_candidates,
    handler_publications,
    handler_source_health,
    handler_collection_runs,
)

mcp, http = create_mcp()


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.exception_handler(HTTPException)
async def business_error(request: Request, error: HTTPException):
    return JSONResponse({"error": str(error.detail)}, status_code=error.status_code)


@app.get("/v1/ping")
def ping():
    return {"status": "ok"}


@app.get("/api/health")
def health():
    return {"data": {"status": "ok", "service": "ai-intel-studio", "version": "0.1.0"}}


for handler in (
    handler_session,
    handler_library,
    handler_rankings,
    handler_candidates,
    handler_publications,
    handler_source_health,
    handler_collection_runs,
):
    app.include_router(handler.router)
app.router.routes.append(Mount("/mcp", app=http))
app.add_api_route(
    "/{path:path}", serve_frontend, methods=["GET"], include_in_schema=False
)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "3000")))
