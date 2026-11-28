"""
app/seed.py – creates tables and inserts a test user + sample invoices.
Run with:  python -m app.seed
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from sqlalchemy import select, text

from app.auth import hash_password
from app.config import ADMIN_EMAIL, ADMIN_PASSWORD
from app.database import AsyncSessionLocal, engine
from app.models import Base, Invoice, InvoiceItem, Reminder, User


async def seed() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        result = await conn.execute(text("PRAGMA table_info(invoices)"))
        columns = {row[1] for row in result.all()}
        if "last_reminded_at" not in columns:
            await conn.execute(
                text("ALTER TABLE invoices ADD COLUMN last_reminded_at DATETIME")
            )

    async with AsyncSessionLocal() as db:
        admin_email = ADMIN_EMAIL.strip().lower()
        # ── User ──────────────────────────────────────────────────────────────
        result = await db.execute(select(User).where(User.email == admin_email))
        user = result.scalar_one_or_none()
        if user is None:
            user = User(
                email=admin_email,
                hashed_password=hash_password(ADMIN_PASSWORD),
                full_name="Alex Freelancer",
            )
            db.add(user)
            await db.flush()
            print(f"[seed] Created user: {admin_email}")
        else:
            print(f"[seed] User already exists: {admin_email}")

        # ── Invoices ──────────────────────────────────────────────────────────
        result = await db.execute(select(Invoice).where(Invoice.owner_id == user.id))
        existing = result.scalars().all()
        if existing:
            print(f"[seed] {len(existing)} invoices already exist, skipping.")
            await db.commit()
            return

        today = date.today()

        def make_invoice(
            client_name: str,
            client_email: str,
            status: str,
            days: int,
            currency: str,
            items: list[tuple[str, float, float]],
            notes: str = "",
        ) -> Invoice:
            inv = Invoice(
                owner=user,
                client_name=client_name,
                client_email=client_email,
                status=status,
                currency=currency,
                due_date=today + timedelta(days=days),
                notes=notes,
            )
            inv.items = [
                InvoiceItem(description=d, quantity=q, unit_price=p) for d, q, p in items
            ]
            return inv

        invoices = [
            make_invoice(
                "Acme Corp",
                "billing@acme.com",
                "sent",
                14,
                "USD",
                [("Website redesign", 1, 2500.00), ("SEO audit", 1, 750.00)],
                "Net 14 days.",
            ),
            make_invoice(
                "Bright Ideas Ltd",
                "accounts@brightideas.io",
                "viewed",
                7,
                "USD",
                [("Logo design", 3, 400.00), ("Brand guidelines", 1, 600.00)],
            ),
            make_invoice(
                "Global Traders",
                "pay@globaltraders.com",
                "paid",
                -5,
                "EUR",
                [("Consulting (10 hrs)", 10, 150.00)],
            ),
            make_invoice(
                "Startup XYZ",
                "cfo@startupxyz.com",
                "overdue",
                -10,
                "USD",
                [("Mobile app development", 1, 8000.00), ("QA testing", 1, 1200.00)],
                "Late payment fee applies after 30 days.",
            ),
            make_invoice(
                "Local Bakery Co.",
                "owner@localbakery.com",
                "draft",
                30,
                "GBP",
                [("Social media management (monthly)", 1, 350.00)],
            ),
        ]

        # Add a reminder schedule to the overdue invoice
        overdue_inv = invoices[3]
        overdue_inv.reminders = [
            Reminder(days_offset=7, enabled=True),
            Reminder(days_offset=-1, enabled=True),
        ]

        for inv in invoices:
            db.add(inv)

        await db.commit()
        print(f"[seed] Created {len(invoices)} sample invoices.")


if __name__ == "__main__":
    asyncio.run(seed())
