"""
app/routers/invoices.py – CRUD routes for invoices (login required).
"""
from __future__ import annotations

import uuid
from datetime import date
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Invoice, InvoiceItem, User
from app.templating import templates

router = APIRouter(prefix="/invoices")

CURRENCY_CHOICES = ["USD", "EUR", "GBP", "INR", "AUD", "CAD", "JPY", "SGD"]
STATUS_CHOICES = ["draft", "sent", "viewed", "paid", "overdue"]


def _currencies_for(invoice: Invoice | None) -> list[str]:
    if invoice and invoice.currency and invoice.currency not in CURRENCY_CHOICES:
        return [invoice.currency, *CURRENCY_CHOICES]
    return CURRENCY_CHOICES


def _parse_items(form) -> list[InvoiceItem]:
    descriptions = form.getlist("item_description")
    quantities = form.getlist("item_quantity")
    prices = form.getlist("item_price")

    parsed: list[InvoiceItem] = []
    for desc, qty, price in zip(descriptions, quantities, prices):
        desc = desc.strip()
        if not desc:
            continue
        try:
            q = float(qty) if qty else 1.0
            p = float(price) if price else 0.0
        except ValueError:
            q, p = 1.0, 0.0
        parsed.append(InvoiceItem(description=desc, quantity=q, unit_price=p))
    return parsed


@router.get("/new", response_class=HTMLResponse)
async def new_invoice_page(
    request: Request,
    user: User = Depends(get_current_user),
):
    return templates.TemplateResponse(
        request,
        "invoice_form.html",
        {
            "user": user,
            "invoice": None,
            "currencies": CURRENCY_CHOICES,
            "statuses": STATUS_CHOICES,
            "error": None,
        },
    )


@router.post("/new", response_class=HTMLResponse)
async def create_invoice(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    form = await request.form()

    client_name = str(form.get("client_name", "")).strip()
    client_email = str(form.get("client_email", "")).strip()
    currency = str(form.get("currency", "USD")).strip().upper() or "USD"
    due_date_str = str(form.get("due_date", "")).strip()
    notes = str(form.get("notes", "")).strip()

    if not client_name or not client_email:
        return templates.TemplateResponse(
            request,
            "invoice_form.html",
            {
                "user": user,
                "invoice": None,
                "currencies": CURRENCY_CHOICES,
                "statuses": STATUS_CHOICES,
                "error": "Client name and email are required.",
            },
            status_code=400,
        )

    due_date = None
    if due_date_str:
        try:
            due_date = date.fromisoformat(due_date_str)
        except ValueError:
            return templates.TemplateResponse(
                request,
                "invoice_form.html",
                {
                    "user": user,
                    "invoice": None,
                    "currencies": CURRENCY_CHOICES,
                    "statuses": STATUS_CHOICES,
                    "error": "Invalid due date format.",
                },
                status_code=400,
            )

    invoice = Invoice(
        token=str(uuid.uuid4()),
        owner_id=user.id,
        client_name=client_name,
        client_email=client_email,
        currency=currency,
        due_date=due_date,
        notes=notes,
        status="draft",
    )
    invoice.items.extend(_parse_items(form))

    db.add(invoice)
    await db.commit()

    return RedirectResponse(
        url=f"/dashboard?notice={quote_plus(f'Created invoice #{invoice.id}.')}",
        status_code=302,
    )


@router.get("/{invoice_id}/edit", response_class=HTMLResponse)
async def edit_invoice_page(
    request: Request,
    invoice_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.owner_id == user.id)
        .options(selectinload(Invoice.items), selectinload(Invoice.reminders))
    )
    invoice = result.scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")

    return templates.TemplateResponse(
        request,
        "invoice_form.html",
        {
            "user": user,
            "invoice": invoice,
            "currencies": _currencies_for(invoice),
            "statuses": STATUS_CHOICES,
            "error": None,
        },
    )


@router.post("/{invoice_id}/edit", response_class=HTMLResponse)
async def update_invoice(
    request: Request,
    invoice_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.owner_id == user.id)
        .options(selectinload(Invoice.items), selectinload(Invoice.reminders))
    )
    invoice = result.scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")

    form = await request.form()

    client_name = str(form.get("client_name", "")).strip()
    client_email = str(form.get("client_email", "")).strip()
    currency = str(form.get("currency", invoice.currency)).strip().upper() or invoice.currency
    due_date_str = str(form.get("due_date", "")).strip()
    notes = str(form.get("notes", "")).strip()
    status_val = str(form.get("status", invoice.status)).strip()

    if not client_name or not client_email:
        return templates.TemplateResponse(
            request,
            "invoice_form.html",
            {
                "user": user,
                "invoice": invoice,
                "currencies": _currencies_for(invoice),
                "statuses": STATUS_CHOICES,
                "error": "Client name and email are required.",
            },
            status_code=400,
        )

    if due_date_str:
        try:
            invoice.due_date = date.fromisoformat(due_date_str)
        except ValueError:
            return templates.TemplateResponse(
                request,
                "invoice_form.html",
                {
                    "user": user,
                    "invoice": invoice,
                    "currencies": _currencies_for(invoice),
                    "statuses": STATUS_CHOICES,
                    "error": "Invalid due date format.",
                },
                status_code=400,
            )
    else:
        invoice.due_date = None

    invoice.client_name = client_name
    invoice.client_email = client_email
    invoice.currency = currency
    invoice.notes = notes
    if status_val in STATUS_CHOICES:
        invoice.status = status_val

    invoice.items.clear()
    invoice.items.extend(_parse_items(form))

    await db.commit()

    return RedirectResponse(
        url=f"/dashboard?notice={quote_plus(f'Updated invoice #{invoice.id}.')}",
        status_code=302,
    )


@router.post("/{invoice_id}/send")
async def send_invoice(
    invoice_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Invoice).where(Invoice.id == invoice_id, Invoice.owner_id == user.id)
    )
    invoice = result.scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404)

    if invoice.status == "draft":
        invoice.status = "sent"
        await db.commit()

    return RedirectResponse(
        url=f"/dashboard?notice={quote_plus(f'Invoice #{invoice.id} marked as sent.')}",
        status_code=302,
    )


@router.post("/{invoice_id}/mark-paid")
async def mark_paid(
    invoice_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Invoice).where(Invoice.id == invoice_id, Invoice.owner_id == user.id)
    )
    invoice = result.scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404)

    invoice.status = "paid"
    await db.commit()
    return RedirectResponse(
        url=f"/dashboard?notice={quote_plus(f'Invoice #{invoice.id} marked as paid.')}",
        status_code=302,
    )


@router.post("/{invoice_id}/delete")
async def delete_invoice(
    invoice_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Invoice).where(Invoice.id == invoice_id, Invoice.owner_id == user.id)
    )
    invoice = result.scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404)

    await db.delete(invoice)
    await db.commit()
    return RedirectResponse(
        url=f"/dashboard?notice={quote_plus(f'Deleted invoice #{invoice_id}.')}",
        status_code=302,
    )
