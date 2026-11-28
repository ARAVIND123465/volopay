"""
app/routers/reminders_router.py – "Send reminders now" endpoint.
"""
from __future__ import annotations

from urllib.parse import quote_plus

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from app.dependencies import get_current_user
from app.models import User
from app.reminders import send_due_reminders

router = APIRouter(prefix="/reminders")


@router.post("/send-now")
async def send_reminders_now(user: User = Depends(get_current_user)):
    result = await send_due_reminders(force=True)
    attempted = int(result["attempted"])
    sent = int(result["sent"])
    configured = bool(result["email_configured"])

    if attempted == 0:
        msg = "No due or overdue unpaid invoices needed reminders."
        notice_type = "success"
    elif sent > 0:
        msg = f"Sent {sent} reminder email(s)."
        notice_type = "success"
    elif not configured:
        msg = (
            f"Found {attempted} due/overdue invoice(s), but no email provider "
            "(SMTP or Resend) is configured in environment variables."
        )
        notice_type = "warn"
    else:
        msg = f"Attempted {attempted} reminder(s), but sending failed. Check logs."
        notice_type = "error"

    return RedirectResponse(
        url=f"/dashboard?notice={quote_plus(msg)}&notice_type={notice_type}",
        status_code=302,
    )
