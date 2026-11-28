"""
app/routers/auth.py – login / registration / logout routes.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import COOKIE_NAME, hash_password, make_session_token, verify_password
from app.config import ADMIN_EMAIL, ADMIN_PASSWORD
from app.database import get_db
from app.models import User
from app.templating import templates

router = APIRouter()


def _is_default_demo() -> bool:
    return ADMIN_EMAIL == "admin@example.com" and ADMIN_PASSWORD == "changeme123"


def _set_auth_cookie(response: RedirectResponse, user_id: int) -> RedirectResponse:
    response.set_cookie(
        COOKIE_NAME,
        make_session_token(user_id),
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 24 * 7,
    )
    return response


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(
        request,
        "login.html",
        {"error": None, "email": "", "show_demo": _is_default_demo()},
    )


@router.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    form = await request.form()
    email = str(form.get("email", "")).strip().lower()
    password = str(form.get("password", ""))

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(password, user.hashed_password):
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "error": "Invalid email or password.",
                "email": email,
                "show_demo": _is_default_demo(),
            },
            status_code=401,
        )

    response = RedirectResponse(url="/dashboard", status_code=302)
    return _set_auth_cookie(response, user.id)


@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse(
        request,
        "register.html",
        {"error": None, "full_name": "", "email": ""},
    )


@router.post("/register", response_class=HTMLResponse)
async def register_submit(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    form = await request.form()
    full_name = str(form.get("full_name", "")).strip()
    email = str(form.get("email", "")).strip().lower()
    password = str(form.get("password", ""))

    if not email or not password:
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "error": "Email and password are required.",
                "full_name": full_name,
                "email": email,
            },
            status_code=400,
        )

    if len(password) < 6:
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "error": "Password must be at least 6 characters.",
                "full_name": full_name,
                "email": email,
            },
            status_code=400,
        )

    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "error": "An account with that email already exists. Please log in.",
                "full_name": full_name,
                "email": email,
            },
            status_code=400,
        )

    user = User(
        email=email,
        hashed_password=hash_password(password),
        full_name=full_name or None,
    )
    db.add(user)
    await db.commit()

    response = RedirectResponse(url="/dashboard", status_code=302)
    return _set_auth_cookie(response, user.id)


@router.get("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=302)
    response.delete_cookie(COOKIE_NAME)
    return response
