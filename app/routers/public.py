"""
app/routers/public.py – unauthenticated routes:
  GET  /i/{token}   public invoice view  (sets status → "viewed" if "sent")
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models import Invoice
from app.templating import templates

router = APIRouter()


@router.get("/i/{token}", response_class=HTMLResponse)
async def public_invoice(
    request: Request,
    token: str,
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    result = await db.execute(
        select(Invoice)
        .where(Invoice.token == token)
        .options(selectinload(Invoice.items), selectinload(Invoice.owner))
    )
    invoice = result.scalar_one_or_none()

    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")

    # Mark as viewed if previously only "sent"
    if invoice.status == "sent":
        invoice.status = "viewed"
        await db.commit()

    return templates.TemplateResponse(
        request, "public_invoice.html",
        {"invoice": invoice},
    )
