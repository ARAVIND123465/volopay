"""
app/main.py – ChaseMyPay FastAPI application entry point.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Route

from app.database import engine
from app.mcp_server import mcp, mcp_asgi_app
from app.models import Base
from app.routers import auth, dashboard, invoices, public
from app.routers.reminders_router import router as reminders_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Background scheduler ─────────────────────────────────────────────────────
async def _daily_reminder_job():
    from app.reminders import send_due_reminders

    await send_due_reminders(force=False)


async def _ensure_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Lightweight SQLite column migration for existing DB files
        result = await conn.execute(text("PRAGMA table_info(invoices)"))
        columns = {row[1] for row in result.all()}
        if "last_reminded_at" not in columns:
            await conn.execute(
                text("ALTER TABLE invoices ADD COLUMN last_reminded_at DATETIME")
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _ensure_schema()

    from app.seed import seed

    await seed()

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        _daily_reminder_job,
        "cron",
        hour=9,
        minute=0,
        id="daily_reminders",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("[scheduler] Daily reminder job scheduled at 09:00 UTC")

    mcp_asgi_app.reset()
    async with mcp.session_manager.run():
        try:
            yield
        finally:
            scheduler.shutdown(wait=False)


app = FastAPI(title="ChaseMyPay", version="0.1.0", lifespan=lifespan)

# ── Static files ──────────────────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory="app/static"), name="static")


# ── Handle 303 redirects from auth dependency ────────────────────────────────
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 303 and "Location" in (exc.headers or {}):
        return RedirectResponse(url=exc.headers["Location"], status_code=302)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(public.router)
app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(invoices.router)
app.include_router(reminders_router)

# ── MCP streamable HTTP endpoint at /mcp (protected by MCP_SECRET_TOKEN) ─────
app.router.routes.append(
    Route("/mcp", endpoint=mcp_asgi_app, methods=["GET", "POST", "DELETE"])
)
app.router.routes.append(
    Route("/mcp/", endpoint=mcp_asgi_app, methods=["GET", "POST", "DELETE"])
)


# ── Root redirect ─────────────────────────────────────────────────────────────
@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/dashboard", status_code=302)
