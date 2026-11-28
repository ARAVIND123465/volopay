"""
app/reminders.py – daily background job + on-demand "send reminders now".
"""
from __future__ import annotations

import asyncio
import html
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.config import PUBLIC_BASE_URL
from app.database import AsyncSessionLocal
from app.email_service import is_email_configured, send_email
from app.models import Invoice

logger = logging.getLogger(__name__)


async def send_due_reminders(force: bool = False) -> dict[str, int | bool]:
    """
    Check all unpaid invoices and send reminder emails for:
      - scheduled reminders whose target date <= today (and not yet sent), OR
      - unpaid invoices (sent/viewed/overdue) that are due today or overdue.

    When `force=False` (daily cron), avoids sending more than once per day per
    unscheduled due/overdue invoice. When `force=True` ("Send reminders now"
    button), sends immediately for all due/overdue unpaid invoices.
    """
    today = date.today()
    attempted = 0
    sent_count = 0

    async with AsyncSessionLocal() as db:
        # 1) Mark sent/viewed invoices past due as overdue
        overdue_q = select(Invoice).where(
            Invoice.due_date < today,
            Invoice.status.in_(["sent", "viewed"]),
        )
        result = await db.execute(overdue_q)
        for inv in result.scalars().all():
            inv.status = "overdue"
        await db.commit()

        # 2) Fetch unpaid invoices (with items, reminders, owner eager-loaded)
        q = (
            select(Invoice)
            .where(Invoice.status.in_(["sent", "viewed", "overdue"]))
            .options(
                selectinload(Invoice.items),
                selectinload(Invoice.reminders),
                selectinload(Invoice.owner),
            )
        )
        result = await db.execute(q)
        invoices = result.scalars().all()

        for inv in invoices:
            should_remind = False
            triggered_reminders = []

            # Check explicit scheduled reminders
            if inv.due_date:
                for reminder in inv.reminders:
                    if not reminder.enabled:
                        continue
                    # Positive = days before due, negative = days after due
                    target_date = inv.due_date - timedelta(days=reminder.days_offset)
                    if target_date <= today and reminder.sent_at is None:
                        should_remind = True
                        triggered_reminders.append(reminder)

            # Also remind for unpaid invoices that are due today or overdue
            is_due_or_overdue = (
                inv.status == "overdue"
                or (inv.due_date is not None and inv.due_date <= today)
            )
            if is_due_or_overdue and not should_remind:
                already_reminded_today = (
                    inv.last_reminded_at is not None
                    and inv.last_reminded_at.date() == today
                )
                if force or not already_reminded_today:
                    should_remind = True

            if should_remind:
                attempted += 1
                subject = _build_subject(inv)
                body = _build_body(inv)
                ok = await asyncio.to_thread(send_email, inv.client_email, subject, body)
                if ok:
                    sent_count += 1
                    now = datetime.now(timezone.utc).replace(tzinfo=None)
                    inv.last_reminded_at = now
                    for rem in triggered_reminders:
                        rem.sent_at = now
                    logger.info(
                        "[reminders] Sent reminder for invoice #%d to %s",
                        inv.id,
                        inv.client_email,
                    )

        await db.commit()

    logger.info("[reminders] Done. Attempted=%d, Sent=%d", attempted, sent_count)
    return {
        "attempted": attempted,
        "sent": sent_count,
        "email_configured": is_email_configured(),
    }


def _build_subject(inv: Invoice) -> str:
    owner_name = inv.owner.full_name or inv.owner.email
    if inv.status == "overdue" or (inv.due_date and inv.due_date < date.today()):
        return f"Overdue: Invoice #{inv.id} from {owner_name}"
    if inv.due_date == date.today():
        return f"Due Today: Invoice #{inv.id} from {owner_name}"
    return f"Reminder: Invoice #{inv.id} from {owner_name}"


def _build_body(inv: Invoice) -> str:
    total = sum(i.quantity * i.unit_price for i in inv.items) if inv.items else 0.0
    owner_name = html.escape(inv.owner.full_name or inv.owner.email)
    client_name = html.escape(inv.client_name)
    currency = html.escape(inv.currency)
    invoice_url = f"{PUBLIC_BASE_URL}/i/{inv.token}"

    if inv.status == "overdue" or (inv.due_date and inv.due_date < date.today()):
        status_msg = "is <strong>overdue</strong>"
    elif inv.due_date == date.today():
        status_msg = "is <strong>due today</strong>"
    else:
        status_msg = "is due soon"

    due_str = inv.due_date.strftime("%B %d, %Y") if inv.due_date else "N/A"

    return f"""
    <div style="font-family:sans-serif;max-width:600px;margin:0 auto;color:#1e293b;">
        <h2 style="color:#6366f1;">ChaseMyPay</h2>
        <p>Hi {client_name},</p>
        <p>This is a friendly reminder that invoice <strong>#{inv.id}</strong>
           from <strong>{owner_name}</strong> {status_msg}.</p>
        <table style="width:100%;border-collapse:collapse;margin:1rem 0;">
            <tr>
                <td style="padding:.5rem;border:1px solid #e2e8f0;"><strong>Amount</strong></td>
                <td style="padding:.5rem;border:1px solid #e2e8f0;">{currency} {total:.2f}</td>
            </tr>
            <tr>
                <td style="padding:.5rem;border:1px solid #e2e8f0;"><strong>Due Date</strong></td>
                <td style="padding:.5rem;border:1px solid #e2e8f0;">{due_str}</td>
            </tr>
        </table>
        <p style="margin:1.25rem 0;">
            <a href="{invoice_url}"
               style="background:#6366f1;color:#fff;padding:.65rem 1.2rem;border-radius:6px;text-decoration:none;font-weight:600;">
               View Invoice Online
            </a>
        </p>
        <p>Please arrange payment at your earliest convenience.</p>
        <p>Thank you,<br>{owner_name}</p>
    </div>
    """
