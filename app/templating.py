"""
app/templating.py – Shared Jinja2Templates instance for all routers.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory="app/templates")

# Global callable so {{ now().year }} always returns the current UTC year
templates.env.globals["now"] = lambda: datetime.now(timezone.utc)
