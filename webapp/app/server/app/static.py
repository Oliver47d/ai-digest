from urllib.parse import unquote

from fastapi import Request
from starlette.responses import FileResponse, JSONResponse

from .assets import asset_directory


async def serve_frontend(request: Request):
    route = request.url.path
    if any(route == prefix or route.startswith(prefix + "/") for prefix in ("/api", "/openapi", "/mcp")):
        return JSONResponse({"error": "Not found"}, status_code=404)
    root = asset_directory("FRONTEND_STATIC_DIR", "frontend", "frontend")
    if not (root / "index.html").is_file():
        return JSONResponse({"error": "Frontend assets are not built."}, status_code=503)
    requested = (root / unquote(route).lstrip("/")).resolve()
    if not requested.is_relative_to(root):
        return JSONResponse({"error": "Invalid path"}, status_code=400)
    return FileResponse(requested if requested.is_file() else root / "index.html")
