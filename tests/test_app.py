"""
End-to-end tests for ChaseMyPay covering:
1. Public invoice page (/i/{token}) & sent -> viewed transition
2. Auth (login, logout, protected routes)
3. Dashboard filters & overdue auto-transition
4. Invoice CRUD & edit page
5. Protected MCP server (/mcp) over streamable HTTP with all 5 tools
6. Reminder scheduling, daily background logic & Send reminders now
7. No AI libraries or AI API keys check
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from starlette.testclient import TestClient

# Configure isolated temporary SQLite database before importing app modules
_TMP_DIR = tempfile.TemporaryDirectory()
_TEST_DB = Path(_TMP_DIR.name) / "test_chasemypay.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB}"
os.environ["SECRET_KEY"] = "test-secret-key-for-unit-tests"
os.environ["MCP_SECRET_TOKEN"] = "test-mcp-secret-token"
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "changeme123"
os.environ["SMTP_HOST"] = ""
os.environ["RESEND_API_KEY"] = ""

from app.database import AsyncSessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, Invoice, InvoiceItem, Reminder, User  # noqa: E402
from app.reminders import send_due_reminders  # noqa: E402
from app.seed import seed  # noqa: E402


async def _reset_and_seed() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    await seed()


class ChaseMyPayTests(unittest.TestCase):
    def setUp(self) -> None:
        asyncio.run(_reset_and_seed())

    def test_no_ai_libraries_or_keys(self) -> None:
        root = Path(__file__).resolve().parent.parent
        forbidden = (
            "openai",
            "anthropic",
            "langchain",
            "google-generativeai",
            "google.generativeai",
            "google-genai",
            "litellm",
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "GEMINI_API_KEY",
        )
        files_to_check = [root / "requirements.txt", root / ".env.example"] + list(
            (root / "app").rglob("*.py")
        )
        for fpath in files_to_check:
            text = fpath.read_text(encoding="utf-8")
            for term in forbidden:
                self.assertNotIn(
                    term.lower(),
                    text.lower(),
                    f"Forbidden AI reference '{term}' found in {fpath}",
                )

    def test_public_invoice_transitions_sent_to_viewed(self) -> None:
        async def _get_invoices():
            async with AsyncSessionLocal() as db:
                res = await db.execute(select(Invoice))
                return {inv.client_name: (inv.id, inv.token, inv.status) for inv in res.scalars().all()}

        by_client = asyncio.run(_get_invoices())
        _, sent_token, sent_status = by_client["Acme Corp"]
        _, paid_token, paid_status = by_client["Global Traders"]
        _, draft_token, draft_status = by_client["Local Bakery Co."]
        self.assertEqual(sent_status, "sent")
        self.assertEqual(paid_status, "paid")
        self.assertEqual(draft_status, "draft")

        with TestClient(app) as client:
            # 404 on unknown token
            r404 = client.get("/i/does-not-exist")
            self.assertEqual(r404.status_code, 404)

            # Opening "sent" invoice sets status -> "viewed"
            r_sent = client.get(f"/i/{sent_token}")
            self.assertEqual(r_sent.status_code, 200)
            self.assertIn("Acme Corp", r_sent.text)
            self.assertIn("badge-viewed", r_sent.text)

            # Opening "paid" or "draft" does not overwrite status
            r_paid = client.get(f"/i/{paid_token}")
            self.assertEqual(r_paid.status_code, 200)
            self.assertIn("badge-paid", r_paid.text)

            r_draft = client.get(f"/i/{draft_token}")
            self.assertEqual(r_draft.status_code, 200)
            self.assertIn("badge-draft", r_draft.text)

        after = asyncio.run(_get_invoices())
        self.assertEqual(after["Acme Corp"][2], "viewed")
        self.assertEqual(after["Global Traders"][2], "paid")
        self.assertEqual(after["Local Bakery Co."][2], "draft")

    def test_auth_dashboard_and_crud(self) -> None:
        with TestClient(app) as client:
            # Unauthenticated /dashboard redirects to /login
            r = client.get("/dashboard", follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertEqual(r.headers["location"], "/login")

            # Bad credentials fail with 401
            bad = client.post(
                "/login",
                data={"email": "admin@example.com", "password": "wrong"},
                follow_redirects=False,
            )
            self.assertEqual(bad.status_code, 401)

            # Valid credentials redirect to /dashboard and set cookie
            ok = client.post(
                "/login",
                data={"email": "admin@example.com", "password": "changeme123"},
                follow_redirects=False,
            )
            self.assertEqual(ok.status_code, 302)
            self.assertEqual(ok.headers["location"], "/dashboard")

            # Dashboard shows all 5 seeded invoices
            dash = client.get("/dashboard")
            self.assertEqual(dash.status_code, 200)
            for name in ("Acme Corp", "Bright Ideas Ltd", "Global Traders", "Startup XYZ", "Local Bakery Co."):
                self.assertIn(name, dash.text)

            # Filter by status=overdue
            dash_od = client.get("/dashboard?status=overdue")
            self.assertEqual(dash_od.status_code, 200)
            self.assertIn("Startup XYZ", dash_od.text)
            self.assertNotIn("Acme Corp", dash_od.text)

            # Create new invoice
            create_resp = client.post(
                "/invoices/new",
                data={
                    "client_name": "Delta Studio",
                    "client_email": "ap@deltastudio.test",
                    "currency": "CAD",
                    "due_date": (date.today() + timedelta(days=10)).isoformat(),
                    "notes": "Thank you!",
                    "item_description": ["API integration", "Testing"],
                    "item_quantity": ["2", "1"],
                    "item_price": ["500", "250"],
                },
                follow_redirects=False,
            )
            self.assertEqual(create_resp.status_code, 302)

            # Verify created in DB and edit it
            async def _get_delta():
                async with AsyncSessionLocal() as db:
                    res = await db.execute(select(Invoice).where(Invoice.client_name == "Delta Studio"))
                    return res.scalar_one()

            delta = asyncio.run(_get_delta())
            self.assertEqual(delta.currency, "CAD")
            self.assertEqual(delta.status, "draft")

            edit_page = client.get(f"/invoices/{delta.id}/edit")
            self.assertEqual(edit_page.status_code, 200)
            self.assertIn("Delta Studio", edit_page.text)

            # Update client, items, currency, and clear due_date
            upd = client.post(
                f"/invoices/{delta.id}/edit",
                data={
                    "client_name": "Delta Studio LLC",
                    "client_email": "finance@deltastudio.test",
                    "currency": "EUR",
                    "due_date": "",
                    "status": "draft",
                    "notes": "Updated notes",
                    "item_description": ["Full build"],
                    "item_quantity": ["1"],
                    "item_price": ["2000"],
                },
                follow_redirects=False,
            )
            self.assertEqual(upd.status_code, 302)

            # Send, mark paid, delete
            send_resp = client.post(f"/invoices/{delta.id}/send", follow_redirects=False)
            self.assertEqual(send_resp.status_code, 302)

            paid_resp = client.post(f"/invoices/{delta.id}/mark-paid", follow_redirects=False)
            self.assertEqual(paid_resp.status_code, 302)

            async def _check_delta_paid():
                async with AsyncSessionLocal() as db:
                    res = await db.execute(
                        select(Invoice)
                        .where(Invoice.id == delta.id)
                        .execution_options(populate_existing=True)
                    )
                    return res.scalar_one()

            updated_delta = asyncio.run(_check_delta_paid())
            self.assertEqual(updated_delta.client_name, "Delta Studio LLC")
            self.assertEqual(updated_delta.currency, "EUR")
            self.assertIsNone(updated_delta.due_date)
            self.assertEqual(updated_delta.status, "paid")

            del_resp = client.post(f"/invoices/{delta.id}/delete", follow_redirects=False)
            self.assertEqual(del_resp.status_code, 302)

            # Logout
            lo = client.get("/logout", follow_redirects=False)
            self.assertEqual(lo.status_code, 302)
            dash_after = client.get("/dashboard", follow_redirects=False)
            self.assertEqual(dash_after.status_code, 302)

            # Register a new user normally and access dashboard
            reg_page = client.get("/register")
            self.assertEqual(reg_page.status_code, 200)
            reg_resp = client.post(
                "/register",
                data={
                    "full_name": "New Freelancer",
                    "email": "newuser@example.com",
                    "password": "mypassword123",
                },
                follow_redirects=False,
            )
            self.assertEqual(reg_resp.status_code, 302)
            self.assertEqual(reg_resp.headers["location"], "/dashboard")
            self.assertEqual(client.get("/dashboard").status_code, 200)

    def test_mcp_auth_and_all_5_tools(self) -> None:
        # 1. Verify 401 when missing or wrong token
        with TestClient(app) as client:
            r_no_auth = client.post("/mcp", follow_redirects=False)
            self.assertEqual(r_no_auth.status_code, 401)

            r_bad_auth = client.post(
                "/mcp",
                headers={"Authorization": "Bearer wrong-token"},
                follow_redirects=False,
            )
            self.assertEqual(r_bad_auth.status_code, 401)

        # 2. Full MCP SDK streamable_http_client session over ASGITransport + app lifespan
        async def _run_mcp_flow() -> None:
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(
                    transport=transport,
                    base_url="http://testserver",
                    headers={"Authorization": "Bearer test-mcp-secret-token"},
                ) as http_client:
                    async with streamable_http_client(
                        "http://testserver/mcp",
                        http_client=http_client,
                    ) as (read_stream, write_stream, _):
                        async with ClientSession(read_stream, write_stream) as session:
                            await session.initialize()

                            tools_result = await session.list_tools()
                            tool_names = [t.name for t in tools_result.tools]
                            self.assertEqual(
                                set(tool_names),
                                {
                                    "create_invoice",
                                    "update_invoice",
                                    "list_invoices",
                                    "mark_paid",
                                    "schedule_reminders",
                                },
                            )
                            self.assertEqual(len(tool_names), 5)

                            # Tool 1: create_invoice
                            due_iso = (date.today() + timedelta(days=5)).isoformat()
                            res_create = await session.call_tool(
                                "create_invoice",
                                {
                                    "client_name": "MCP Client Inc",
                                    "client_email": "mcp@client.test",
                                    "items": [
                                        {"description": "Design", "quantity": 2, "unit_price": 300},
                                        {"description": "Setup", "quantity": 1, "unit_price": 150},
                                    ],
                                    "due_date": due_iso,
                                    "currency": "CHF",
                                },
                            )
                            created = json.loads(res_create.content[0].text)
                            self.assertEqual(created["total"], 750.0)
                            self.assertEqual(created["currency"], "CHF")
                            self.assertEqual(created["status"], "draft")
                            inv_id = created["id"]

                            # Tool 2: update_invoice
                            res_upd = await session.call_tool(
                                "update_invoice",
                                {
                                    "id": inv_id,
                                    "fields": {
                                        "status": "sent",
                                        "items": [{"description": "Retainer", "quantity": 1, "unit_price": 1000}],
                                    },
                                },
                            )
                            updated = json.loads(res_upd.content[0].text)
                            self.assertEqual(updated["status"], "sent")
                            self.assertEqual(updated["total"], 1000.0)

                            # Tool 3: list_invoices
                            res_list = await session.call_tool("list_invoices", {"status": "sent"})
                            sent_items = [json.loads(c.text) for c in res_list.content]
                            # FastMCP returns either list items as separate content blocks or JSON list
                            if len(sent_items) == 1 and isinstance(sent_items[0], list):
                                sent_list = sent_items[0]
                            else:
                                sent_list = sent_items
                            self.assertTrue(any(x["id"] == inv_id for x in sent_list))

                            # Tool 5: schedule_reminders
                            res_rem = await session.call_tool(
                                "schedule_reminders",
                                {"id": inv_id, "days_before_or_after_due": [3, 0, -5]},
                            )
                            rem_data = json.loads(res_rem.content[0].text)
                            self.assertEqual(
                                [r["days_offset"] for r in rem_data["reminders"]],
                                [3, 0, -5],
                            )

                            # Tool 4: mark_paid
                            res_paid = await session.call_tool("mark_paid", {"id": inv_id})
                            paid_data = json.loads(res_paid.content[0].text)
                            self.assertEqual(paid_data["status"], "paid")

        asyncio.run(_run_mcp_flow())

    def test_reminders_and_send_now_button(self) -> None:
        # Prepare a "sent" invoice due today + a past-due "draft" (should NOT trigger)
        async def _prepare():
            async with AsyncSessionLocal() as db:
                owner = (await db.execute(select(User).limit(1))).scalar_one()
                today = date.today()
                due_today = Invoice(
                    owner_id=owner.id,
                    client_name="Due Today Co",
                    client_email="due@today.test",
                    status="sent",
                    currency="USD",
                    due_date=today,
                    items=[InvoiceItem(description="Work", quantity=1, unit_price=500)],
                )
                past_draft = Invoice(
                    owner_id=owner.id,
                    client_name="Old Draft Co",
                    client_email="draft@old.test",
                    status="draft",
                    currency="USD",
                    due_date=today - timedelta(days=3),
                    items=[InvoiceItem(description="Draft item", quantity=1, unit_price=100)],
                )
                scheduled_future_due = Invoice(
                    owner_id=owner.id,
                    client_name="Scheduled Early Co",
                    client_email="early@sched.test",
                    status="viewed",
                    currency="USD",
                    due_date=today + timedelta(days=3),
                    items=[InvoiceItem(description="Retainer", quantity=1, unit_price=900)],
                    reminders=[Reminder(days_offset=3, enabled=True)],
                )
                db.add_all([due_today, past_draft, scheduled_future_due])
                await db.commit()

        asyncio.run(_prepare())

        sent_calls: list[tuple[str, str, str]] = []

        def _fake_send(to: str, subject: str, html_body: str) -> bool:
            sent_calls.append((to, subject, html_body))
            return True

        with patch("app.reminders.send_email", side_effect=_fake_send):
            res1 = asyncio.run(send_due_reminders(force=False))
            # Should send to: Startup XYZ (overdue), Due Today Co (due today), Scheduled Early Co (3 days before)
            # Should NOT send to: Acme Corp (due +14), Bright Ideas (+7), Global Traders (paid), Local Bakery (draft), Old Draft Co (draft)
            self.assertEqual(res1["sent"], 3)
            recipients = {c[0] for c in sent_calls}
            self.assertEqual(
                recipients,
                {"cfo@startupxyz.com", "due@today.test", "early@sched.test"},
            )

            # Second daily run with force=False on the same day should send 0 (no duplicate spam)
            sent_calls.clear()
            res2 = asyncio.run(send_due_reminders(force=False))
            self.assertEqual(res2["sent"], 0)

            # Clicking "Send reminders now" on dashboard (force=True) sends for due/overdue
            with TestClient(app) as client:
                client.post(
                    "/login",
                    data={"email": "admin@example.com", "password": "changeme123"},
                )
                r = client.post("/reminders/send-now", follow_redirects=False)
                self.assertEqual(r.status_code, 302)
                self.assertIn("Sent+2+reminder", r.headers["location"])


if __name__ == "__main__":
    unittest.main()
