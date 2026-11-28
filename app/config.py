"""
app/config.py – centralised settings loaded from environment / .env.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root (two levels up from this file)
_env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_env_path)


def _get(key: str, default: str = "") -> str:
    val = os.environ.get(key, "")
    return val if val != "" else default


# ── Core ─────────────────────────────────────────────────────────────────────
SECRET_KEY: str = _get("SECRET_KEY", "dev-secret-key-change-me")
DATABASE_URL: str = _get("DATABASE_URL", "sqlite+aiosqlite:///./chasemypay.db")

_default_base_url = (
    _get("RENDER_EXTERNAL_URL")
    or (f"https://{_get('RAILWAY_PUBLIC_DOMAIN')}" if _get("RAILWAY_PUBLIC_DOMAIN") else "")
    or "http://localhost:8000"
)
PUBLIC_BASE_URL: str = _get("PUBLIC_BASE_URL", _default_base_url).rstrip("/")

# ── MCP ──────────────────────────────────────────────────────────────────────
MCP_SECRET_TOKEN: str = _get("MCP_SECRET_TOKEN", "dev-mcp-token")

# ── Email ─────────────────────────────────────────────────────────────────────
SMTP_HOST: str = _get("SMTP_HOST", "")
SMTP_PORT: int = int(_get("SMTP_PORT", "587"))
SMTP_USER: str = _get("SMTP_USER", "")
SMTP_PASS: str = _get("SMTP_PASS", "")
SMTP_FROM: str = _get("SMTP_FROM", "")

RESEND_API_KEY: str = _get("RESEND_API_KEY", "")
RESEND_FROM: str = _get("RESEND_FROM", "")

# ── Seed ──────────────────────────────────────────────────────────────────────
ADMIN_EMAIL: str = _get("ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD: str = _get("ADMIN_PASSWORD", "changeme123")
