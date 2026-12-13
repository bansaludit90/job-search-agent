"""Entry point: `python -m app.main` (from backend/). Serves the API and the built
dashboard on http://127.0.0.1:8765 only."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import scheduler
from .config import settings
from .db import init_engine, session_scope
from .redact import install_log_filter

log = logging.getLogger("jobagent")
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(start_scheduler: bool = True, db_url: str | None = None) -> FastAPI:
    install_log_filter()
    init_engine(db_url)
    with session_scope() as s:
        from sqlalchemy import func, select
        from .models import Company, Preferences
        from .sources.companies import seed
        if not s.scalar(select(func.count()).select_from(Company)):
            seed(s)
        if not s.execute(select(Preferences)).scalars().first():
            s.add(Preferences())
    app = FastAPI(title="Job Search Agent", docs_url=None, redoc_url=None, openapi_url=None)
    allowed_hosts = {f"127.0.0.1:{settings.port}", f"localhost:{settings.port}", "testserver"}
    allowed_origins = {f"http://127.0.0.1:{settings.port}", f"http://localhost:{settings.port}",
                       "http://127.0.0.1:5173", "http://localhost:5173"}

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Blocks DNS rebinding and other websites calling the local API.
        if request.headers.get("host") not in allowed_hosts and not request.headers.get("host", "").startswith(("127.0.0.1:", "localhost:")):
            return JSONResponse({"detail": "forbidden host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin not in allowed_origins:
            return JSONResponse({"detail": "forbidden origin"}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith("/api/") \
                and request.headers.get("x-jobagent") != "1":
            return JSONResponse({"detail": "missing client header"}, status_code=403)
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    from .api.routes import r
    app.include_router(r)

    if FRONTEND.exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            return FileResponse(FRONTEND / "index.html")

    if start_scheduler:
        with session_scope() as s:
            from sqlalchemy import select
            from .models import Preferences
            p = s.execute(select(Preferences)).scalars().first()
            hour = p.discovery_hour if p else settings.discovery_hour
        scheduler.start(hour)
        scheduler.catch_up_on_start()
    return app


def run():
    import uvicorn
    settings.ensure_dirs()
    uvicorn.run(create_app(), host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    run()
