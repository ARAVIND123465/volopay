"""
app/models.py – ORM models for ChaseMyPay.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


# ─────────────────────────────────────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[Optional[str]] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    invoices: Mapped[List["Invoice"]] = relationship(back_populates="owner", cascade="all, delete-orphan")


# ─────────────────────────────────────────────────────────────────────────────
class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # Public shareable token (no login required)
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True, default=_uuid)

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    owner: Mapped["User"] = relationship(back_populates="invoices")

    # Client info
    client_name: Mapped[str] = mapped_column(String(255), nullable=False)
    client_email: Mapped[str] = mapped_column(String(255), nullable=False)

    # Status: draft | sent | viewed | paid | overdue
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")

    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    items: Mapped[List["InvoiceItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceItem.id"
    )

    reminders: Mapped[List["Reminder"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="Reminder.days_offset.desc()"
    )

    # ── computed helpers ──────────────────────────────────────────────────────
    @property
    def total(self) -> float:
        return sum(item.quantity * item.unit_price for item in self.items)

    @property
    def is_overdue(self) -> bool:
        if self.status == "overdue":
            return True
        if self.due_date and self.status not in ("paid", "draft"):
            return self.due_date < date.today()
        return False


# ─────────────────────────────────────────────────────────────────────────────
class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), nullable=False)
    invoice: Mapped["Invoice"] = relationship(back_populates="items")

    description: Mapped[str] = mapped_column(String(512), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


# ─────────────────────────────────────────────────────────────────────────────
class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), nullable=False)
    invoice: Mapped["Invoice"] = relationship(back_populates="reminders")

    # Positive = N days before due, 0 = on due date, negative = N days after due (overdue)
    days_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
