# ChaseMyPay

A lightweight freelancer invoicing web app built with **Python**, **FastAPI**, **Jinja2**, and **SQLite** — plus a streamable HTTP **MCP server** (via the official Python MCP SDK `FastMCP`) and automated email payment reminders (via SMTP or Resend).

> **No AI libraries or AI API keys** are used anywhere in this codebase.

---

## Features

- **Public Invoice Page (`/i/{token}`)**: Shareable, print-friendly invoice link requiring no login. Opening an invoice in `sent` status automatically marks it as `viewed`.
- **Authenticated Dashboard (`/dashboard`)**: Cookie-session login with status tabs (`all`, `draft`, `sent`, `viewed`, `paid`, `overdue`), quick actions (Send, Mark Paid, Delete, View Public Link), and a **Send reminders now** button.
- **Create & Edit Invoices (`/invoices/new`, `/invoices/{id}/edit`)**: Edit client name/email, currency, due date, status, notes, dynamic line items with live totals, and view scheduled reminders.
- **MCP Server (`/mcp`)**: Protected by `MCP_SECRET_TOKEN` (`Authorization: Bearer <token>`), exposing **5 tools** over streamable HTTP:
  - `create_invoice(client_name, client_email, items, due_date, currency)`
  - `update_invoice(id, fields)`
  - `list_invoices(status)`
  - `mark_paid(id)`
  - `schedule_reminders(id, days_before_or_after_due)`
- **Daily Email Reminders**: Background APScheduler job running daily at `09:00 UTC` for unpaid invoices that are due, overdue, or match a scheduled reminder offset (via **SMTP** or **Resend**).

---

## Local Setup & Run

1. **Create a virtual environment & install dependencies**
   ```bash
   cd chasemypay
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and set strong values for `SECRET_KEY` and `MCP_SECRET_TOKEN`.
   To enable reminder emails, configure **either**:
   - **SMTP**: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`
   - **Resend**: `RESEND_API_KEY`, `RESEND_FROM`

3. **Seed the database** (creates tables, a test user, and 5 sample invoices)
   ```bash
   python -m app.seed
   ```
   Default test user credentials (override via `ADMIN_EMAIL` / `ADMIN_PASSWORD`):
   - **Email:** `admin@example.com`
   - **Password:** `changeme123`

4. **Start the development server**
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
   - Dashboard / Login: `http://localhost:8000`
   - Public invoice link: `http://localhost:8000/i/<token>` (check the 🔗 View link on the dashboard)
   - MCP streamable HTTP endpoint: `http://localhost:8000/mcp`

5. **Run the test suite**
   ```bash
   python -m unittest discover -s tests -v
   ```

---

## Deploy on Render

1. Push this repository to GitHub/GitLab.
2. In the [Render Dashboard](https://dashboard.render.com/), click **New +** -> **Web Service** and connect your repository.
3. Set the **Root Directory** (if inside a monorepo, e.g. `chasemypay`) and configure:
   - **Runtime**: `Python 3`
   - **Build Command**:
     ```bash
     pip install -r requirements.txt
     ```
   - **Start Command**:
     ```bash
     python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port $PORT
     ```
4. **(Recommended for SQLite persistence)** Add a **Persistent Disk** in Render:
   - **Mount Path**: `/var/data`
   - Set env var: `DATABASE_URL=sqlite+aiosqlite:////var/data/chasemypay.db`
5. Add **Environment Variables** in Render:
   - `SECRET_KEY`: random 32+ char secret
   - `MCP_SECRET_TOKEN`: secret token for MCP clients
   - `PUBLIC_BASE_URL`: `https://<your-service>.onrender.com`
   - `ADMIN_EMAIL` & `ADMIN_PASSWORD`: your login credentials
   - Either **Resend** (`RESEND_API_KEY`, `RESEND_FROM`) or **SMTP** (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`)
6. Click **Create Web Service**. Once live, sign in at `https://<your-service>.onrender.com/login`.

---

## Add ChaseMyPay MCP to Claude as a Custom Connector

Once your app is reachable over HTTPS (e.g. `https://<your-service>.onrender.com/mcp`, or a local tunnel like `ngrok http 8000` -> `https://<id>.ngrok-free.app/mcp`):

### Option A: Claude Web / Desktop Custom Connector UI
1. Open Claude and go to **Settings** -> **Connectors** (or **Integrations** -> **Add custom connector**).
2. Enter:
   - **Name**: `ChaseMyPay`
   - **Remote MCP Server URL**: `https://<your-service>.onrender.com/mcp`
3. Under **Authentication / Advanced Headers**, configure bearer token auth:
   - Header: `Authorization: Bearer <your-MCP_SECRET_TOKEN>`
   - *(If your client uses an API key field, `X-API-Key: <your-MCP_SECRET_TOKEN>` is also accepted.)*
4. Save and enable the connector. Claude will discover the 5 ChaseMyPay tools:
   - `create_invoice`
   - `update_invoice`
   - `list_invoices`
   - `mark_paid`
   - `schedule_reminders`

### Option B: Claude Code / JSON MCP Config
```json
{
  "mcpServers": {
    "chasemypay": {
      "type": "http",
      "url": "https://<your-service>.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <your-MCP_SECRET_TOKEN>"
      }
    }
  }
}
```

### Quick `curl` check against `/mcp`
```bash
# Without token -> 401 Unauthorized
curl -i -X POST https://<your-service>.onrender.com/mcp

# With token -> 200 OK (JSON-RPC initialize)
curl -i -X POST https://<your-service>.onrender.com/mcp \
  -H "Authorization: Bearer <your-MCP_SECRET_TOKEN>" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"curl","version":"1.0"}}}'
```
