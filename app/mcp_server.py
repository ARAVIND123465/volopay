"""
app/mcp_server.py – FastMCP streamable HTTP server with 5 tools, served at /mcp
and protected by MCP_SECRET_TOKEN.
"""
from __future__ import annotations

import hmac
import uuid
from datetime import date, timedelta
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from starlette.responses import JSONResponse

import app.config as config
from app.database import AsyncSessionLocal
from app.models import Invoice, InvoiceItem, Reminder, User

VALID_STATUSES = {"draft", "sent", "viewed", "paid", "overdue"}
UPDATABLE_SCALAR_FIELDS = {"client_name", "client_email", "currency", "notes", "status"}

mcp = FastMCP(
    name="ChaseMyPay",
    instructions=(
        "Manage freelance invoices in ChaseMyPay: create, update, list, "
        "mark paid, and schedule due/overdue email reminders."
    ),
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


async def _get_owner_id() -> int:
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User.id).order_by(User.id.asc()).limit(1))
        owner_id = result.scalar_one_or_none()
        if owner_id is None:
            raise ValueError("No user found in database. Run `python -m app.seed` first.")
        return owner_id


def _invoice_summary(inv: Invoice) -> dict[str, Any]:
    total = round(sum(i.quantity * i.unit_price for i in inv.items), 2)
    return {
        "id": inv.id,
        "token": inv.token,
        "public_url": f"{config.PUBLIC_BASE_URL}/i/{inv.token}",
        "client_name": inv.client_name,
        "client_email": inv.client_email,
        "status": inv.status,
        "currency": inv.currency,
        "due_date": inv.due_date.isoformat() if inv.due_date else None,
        "total": total,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Tool 1: create_invoice
# ─────────────────────────────────────────────────────────────────────────────
@mcp.tool()
async def create_invoice(
    client_name: str,
    client_email: str,
    items: list[dict[str, Any]],
    due_date: str,
    currency: str = "USD",
) -> dict[str, Any]:
    """Create a new invoice.

    Args:
        client_name: Name of the client.
        client_email: Client's email address.
        items: List of dicts with keys: description (str), quantity (float), unit_price (float).
        due_date: Due date in ISO format (YYYY-MM-DD), or empty string if none.
        currency: 3-letter currency code (default: USD).
    """
    owner_id = await _get_owner_id()
    parsed_due = date.fromisoformat(due_date) if due_date else None

    async with AsyncSessionLocal() as db:
        inv = Invoice(
            token=str(uuid.uuid4()),
            owner_id=owner_id,
            client_name=client_name.strip(),
            client_email=client_email.strip(),
            currency=currency.strip().upper() or "USD",
            due_date=parsed_due,
            status="draft",
        )
        for item in items:
            inv.items.append(
                InvoiceItem(
                    description=str(item["description"]).strip(),
                    quantity=float(item.get("quantity", 1)),
                    unit_price=float(item.get("unit_price", 0)),
                )
            )
        db.add(inv)
        await db.commit()
        return _invoice_summary(inv)


# ─────────────────────────────────────────────────────────────────────────────
# Tool 2: update_invoice
# ─────────────────────────────────────────────────────────────────────────────
@mcp.tool()
async def update_invoice(id: int, fields: dict[str, Any]) -> dict[str, Any]:
    """Update fields on an existing invoice.

    Args:
        id: Invoice ID.
        fields: Dict of fields to update. Supported keys: client_name, client_email,
                currency, due_date (YYYY-MM-DD or null), notes, status, items (list of dicts).
    """
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Invoice).where(Invoice.id == id).options(selectinload(Invoice.items))
        )
        inv = result.scalar_one_or_none()
        if inv is None:
            return {"error": f"Invoice {id} not found"}

        for key, val in fields.items():
            if key == "due_date":
                inv.due_date = date.fromisoformat(val) if val else None
            elif key == "items":
                inv.items.clear()
                for item in val:
                    inv.items.append(
                        InvoiceItem(
                            description=str(item["description"]).strip(),
                            quantity=float(item.get("quantity", 1)),
                            unit_price=float(item.get("unit_price", 0)),
                        )
                    )
            elif key in UPDATABLE_SCALAR_FIELDS:
                if key == "status":
                    if val not in VALID_STATUSES:
                        return {"error": f"Invalid status '{val}'. Must be one of {sorted(VALID_STATUSES)}."}
                elif key == "currency" and isinstance(val, str):
                    val = val.strip().upper()
                setattr(inv, key, val)

        await db.commit()
        return _invoice_summary(inv)


# ─────────────────────────────────────────────────────────────────────────────
# Tool 3: list_invoices
# ─────────────────────────────────────────────────────────────────────────────
@mcp.tool()
async def list_invoices(status: str | None = None) -> list[dict[str, Any]]:
    """List invoices, optionally filtered by status.

    Args:
        status: Optional filter (draft, sent, viewed, paid, overdue). None returns all.
    """
    async with AsyncSessionLocal() as db:
        q = (
            select(Invoice)
            .options(selectinload(Invoice.items))
            .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        )
        if status and status != "all":
            q = q.where(Invoice.status == status)
        result = await db.execute(q)
        invoices = result.scalars().all()
        return [_invoice_summary(inv) for inv in invoices]


# ─────────────────────────────────────────────────────────────────────────────
# Tool 4: mark_paid
# ─────────────────────────────────────────────────────────────────────────────
@mcp.tool()
async def mark_paid(id: int) -> dict[str, Any]:
    """Mark an invoice as paid.

    Args:
        id: Invoice ID.
    """
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Invoice).where(Invoice.id == id))
        inv = result.scalar_one_or_none()
        if inv is None:
            return {"error": f"Invoice {id} not found"}

        inv.status = "paid"
        await db.commit()
        return {"id": inv.id, "status": "paid"}


# ─────────────────────────────────────────────────────────────────────────────
# Tool 5: schedule_reminders
# ─────────────────────────────────────────────────────────────────────────────
@mcp.tool()
async def schedule_reminders(id: int, days_before_or_after_due: list[int] | int) -> dict[str, Any]:
    """Schedule email reminders for an invoice relative to its due date.

    Args:
        id: Invoice ID.
        days_before_or_after_due: Day offset or list of day offsets relative to due date.
            Positive = days before due (e.g. 7), 0 = on due date, negative = days after due (e.g. -3).
    """
    offsets = (
        [int(days_before_or_after_due)]
        if isinstance(days_before_or_after_due, int)
        else [int(x) for x in days_before_or_after_due]
    )

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Invoice).where(Invoice.id == id).options(selectinload(Invoice.reminders))
        )
        inv = result.scalar_one_or_none()
        if inv is None:
            return {"error": f"Invoice {id} not found"}

        inv.reminders.clear()
        for offset in offsets:
            inv.reminders.append(Reminder(days_offset=offset, enabled=True))

        await db.commit()
        return {
            "id": inv.id,
            "due_date": inv.due_date.isoformat() if inv.due_date else None,
            "reminders": [
                {
                    "days_offset": r.days_offset,
                    "scheduled_date": (
                        (inv.due_date - timedelta(days=r.days_offset)).isoformat()
                        if inv.due_date
                        else None
                    ),
                }
                for r in inv.reminders
            ],
        }


# ─────────────────────────────────────────────────────────────────────────────
# Protected ASGI wrapper for /mcp
# ─────────────────────────────────────────────────────────────────────────────
def _extract_bearer_token(headers: dict[bytes, bytes]) -> str:
    auth = headers.get(b"authorization", b"").decode("utf-8", errors="ignore").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    api_key = headers.get(b"x-api-key", b"").decode("utf-8", errors="ignore").strip()
    if api_key:
        return api_key
    return ""


class ProtectedMCPApp:
    """ASGI wrapper enforcing bearer-token auth and normalizing /mcp/ -> /mcp."""

    def __init__(self) -> None:
        self.inner_app = mcp.streamable_http_app()

    def reset(self) -> None:
        mcp._session_manager = None
        self.inner_app = mcp.streamable_http_app()

    async def __call__(self, scope, receive, send) -> None:
        expected = config.MCP_SECRET_TOKEN
        headers = dict(scope.get("headers", []))
        provided = _extract_bearer_token(headers)

        if not expected or not provided or not hmac.compare_digest(provided, expected):
            response = JSONResponse(
                {"error": "Unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        if scope.get("path") == "/mcp/":
            scope = dict(scope, path="/mcp")

        await self.inner_app(scope, receive, send)


mcp_asgi_app = ProtectedMCPApp()
