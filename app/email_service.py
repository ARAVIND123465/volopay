"""
app/email_service.py – send emails via SMTP or Resend, depending on env vars.
"""
from __future__ import annotations

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.config import (
    RESEND_API_KEY,
    RESEND_FROM,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASS,
    SMTP_PORT,
    SMTP_USER,
)

logger = logging.getLogger(__name__)


def is_email_configured() -> bool:
    """Return True if either Resend or SMTP is configured via environment variables."""
    return bool(RESEND_API_KEY or SMTP_HOST)


def send_email(to: str, subject: str, html_body: str) -> bool:
    """Send an email via Resend or SMTP. Returns True on success."""
    if RESEND_API_KEY:
        return _send_via_resend(to, subject, html_body)
    if SMTP_HOST:
        return _send_via_smtp(to, subject, html_body)

    logger.warning("[email] No email provider configured. Skipping email to %s", to)
    return False


def _send_via_smtp(to: str, subject: str, html_body: str) -> bool:
    sender = SMTP_FROM or SMTP_USER or "noreply@chasemypay.local"
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = to
        msg.attach(MIMEText(html_body, "html"))

        if SMTP_PORT == 465:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT) as server:
                if SMTP_USER and SMTP_PASS:
                    server.login(SMTP_USER, SMTP_PASS)
                server.sendmail(sender, [to], msg.as_string())
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
                server.ehlo()
                if server.has_extn("starttls"):
                    server.starttls()
                    server.ehlo()
                if SMTP_USER and SMTP_PASS:
                    server.login(SMTP_USER, SMTP_PASS)
                server.sendmail(sender, [to], msg.as_string())

        logger.info("[email/smtp] Sent to %s: %s", to, subject)
        return True
    except Exception:
        logger.exception("[email/smtp] Failed to send to %s", to)
        return False


def _send_via_resend(to: str, subject: str, html_body: str) -> bool:
    sender = RESEND_FROM or "ChaseMyPay <onboarding@resend.dev>"
    try:
        import resend
        resend.api_key = RESEND_API_KEY

        resend.Emails.send({
            "from": sender,
            "to": [to],
            "subject": subject,
            "html": html_body,
        })
        logger.info("[email/resend] Sent to %s: %s", to, subject)
        return True
    except Exception:
        logger.exception("[email/resend] Failed to send to %s", to)
        return False
