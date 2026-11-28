"""
app/routers/dashboard.py – authenticated dashboard listing all invoices.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Invoice, User
from app.templating import templates

router = APIRouter()


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    status_filter: str = Query("all", alias="status"),
    notice: str | None = Query(None),
    notice_type: str = Query("success"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Update sent/viewed invoices whose due_date has passed to overdue
    today = date.today()
    overdue_q = select(Invoice).where(
        Invoice.owner_id == user.id,
        Invoice.due_date < today,
        Invoice.status.in_(["sent", "viewed"]),
    )
    result = await db.execute(overdue_q)
    for inv in result.scalars().all():
        inv.status = "overdue"
    await db.commit()

    # Build main query
    q = (
        select(Invoice)
        .where(Invoice.owner_id == user.id)
        .options(selectinload(Invoice.items), selectinload(Invoice.reminders))
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
    )
    if status_filter != "all":
        q = q.where(Invoice.status == status_filter)

    result = await db.execute(q)
    invoices = result.scalars().all()

    # Counts for filter tabs
    count_q = (
        select(Invoice.status, func.count())
        .where(Invoice.owner_id == user.id)
        .group_by(Invoice.status)
    )
    result = await db.execute(count_q)
    counts = dict(result.all())
    counts["all"] = sum(counts.values())

    safe_notice_type = notice_type if notice_type in ("success", "error", "warn") else "success"

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "user": user,
            "invoices": invoices,
            "status_filter": status_filter,
            "counts": counts,
            "notice": notice,
            "notice_type": safe_notice_type,
        },
    )
