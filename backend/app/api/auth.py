"""Authentication endpoints and project-scope authorization middleware."""

import hashlib
import hmac
import os
import re
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from app.core.config import PLATFORM_STATE_DB_PATH
from app.repositories.platform_state import PlatformStateRepository

router = APIRouter(prefix="/auth", tags=["Authentication"])
state = PlatformStateRepository(PLATFORM_STATE_DB_PATH)
COOKIE_NAME = "sogavkg_session"
SESSION_DAYS = 14


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256${salt.hex()}${digest.hex()}"


def _verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, salt, expected = encoded.split("$", 2)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = _password_hash(password, bytes.fromhex(salt)).split("$")[-1]
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def public_user(user: dict) -> dict:
    return {key: user[key] for key in ("id", "email", "display_name", "role", "active", "created_at")}


def bootstrap_admin() -> None:
    email = os.getenv("SOGAVKG_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("SOGAVKG_ADMIN_PASSWORD", "")
    if not email or not password:
        return
    if len(password) < 12:
        raise RuntimeError("SOGAVKG_ADMIN_PASSWORD must contain at least 12 characters")
    existing = state.get_user_by_email(email)
    if existing:
        if existing["role"] != "admin" or not existing["active"]:
            state.update_user(existing["id"], role="admin", active=True)
        return
    state.create_user({"id": str(uuid.uuid4()), "email": email, "display_name": os.getenv("SOGAVKG_ADMIN_NAME", "管理者"), "password_hash": _password_hash(password), "role": "admin", "created_at": _now().isoformat()})


def current_user(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE_NAME)
    return state.get_session_user(_token_hash(token), _now().isoformat()) if token else None


class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=256)
    display_name: str = Field(default="", max_length=100)


class UserUpdate(BaseModel):
    active: bool | None = None
    role: str | None = None


class ProjectMemberRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    role: str = Field(default="member", pattern="^(owner|member|editor)$")


class PasswordReset(BaseModel):
    password: str = Field(min_length=12, max_length=256)


def _issue_session(user: dict) -> JSONResponse:
    token = secrets.token_urlsafe(48)
    now = _now()
    state.create_session(_token_hash(token), user["id"], (now + timedelta(days=SESSION_DAYS)).isoformat(), now.isoformat())
    response = JSONResponse({"user": public_user(user)})
    response.set_cookie(COOKIE_NAME, token, httponly=True, secure=os.getenv("SOGAVKG_COOKIE_SECURE", "false").lower() == "true", samesite="lax", max_age=SESSION_DAYS * 86400, path="/")
    return response


@router.get("/me")
def me(request: Request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, "請先登入")
    return {"user": public_user(user)}


@router.post("/register")
def register(request: Credentials):
    if os.getenv("SOGAVKG_ALLOW_REGISTRATION", "false").lower() != "true":
        raise HTTPException(403, "目前未開放自行註冊，請聯絡管理者")
    email = request.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(400, "請輸入有效的電子郵件")
    user = state.create_user({"id": str(uuid.uuid4()), "email": email, "display_name": request.display_name.strip() or email.split("@", 1)[0], "password_hash": _password_hash(request.password), "role": "user", "created_at": _now().isoformat()})
    if user is None:
        raise HTTPException(409, "此電子郵件已註冊")
    return _issue_session(user)


@router.post("/login")
def login(request: Credentials):
    user = state.get_user_by_email(request.email.strip())
    if not user or not user["active"] or not _verify_password(request.password, user["password_hash"]):
        raise HTTPException(401, "電子郵件或密碼錯誤")
    return _issue_session(user)


@router.post("/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        state.delete_session(_token_hash(token))
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.get("/admin/users")
def users(request: Request):
    user = current_user(request)
    if not user or user["role"] != "admin":
        raise HTTPException(403, "需要管理者權限")
    return {"users": state.list_users()}


@router.patch("/admin/users/{user_id}")
def update_user(user_id: str, body: UserUpdate, request: Request):
    actor = current_user(request)
    if not actor or actor["role"] != "admin":
        raise HTTPException(403, "需要管理者權限")
    target = state.get_user_by_id(user_id)
    if not target:
        raise HTTPException(404, "使用者不存在")
    if user_id == actor["id"] and body.active is False:
        raise HTTPException(400, "不能停用目前登入的管理者")
    if body.role not in (None, "admin", "user"):
        raise HTTPException(400, "角色只能是 admin 或 user")
    removes_admin = target["role"] == "admin" and target["active"] and (body.active is False or body.role == "user")
    if removes_admin and state.active_admin_count() <= 1:
        raise HTTPException(400, "系統至少要保留一位啟用中的管理者")
    updated = state.update_user(user_id, active=body.active, role=body.role)
    return {"user": public_user(updated)}


@router.post("/admin/projects/{project_id}/members")
def assign_project_member(project_id: str, body: ProjectMemberRequest, request: Request):
    actor = current_user(request)
    if not actor or actor["role"] != "admin":
        raise HTTPException(403, "需要管理者權限")
    target = state.get_user_by_email(body.email.strip())
    if not target:
        raise HTTPException(404, "找不到此電子郵件的使用者")
    if not state.get_project(project_id):
        raise HTTPException(404, "專案不存在")
    state.add_project_member(project_id, target["id"], body.role)
    return {"status": "assigned", "project_id": project_id, "user": public_user(target), "role": body.role}


@router.put("/admin/users/{user_id}/password")
def reset_password(user_id: str, body: PasswordReset, request: Request):
    actor = current_user(request)
    if not actor or actor["role"] != "admin":
        raise HTTPException(403, "需要管理者權限")
    if not state.reset_user_password(user_id, _password_hash(body.password)):
        raise HTTPException(404, "使用者不存在")
    return {"status": "password_reset", "sessions_revoked": True}


async def auth_scope_middleware(request: Request, call_next):
    path = request.url.path
    if request.method == "OPTIONS" or path in {"/health", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"} or path.startswith("/auth/"):
        return await call_next(request)
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "請先登入"}, status_code=401)
    if user["role"] == "admin":
        request.state.user = user
        return await call_next(request)
    project_match = re.match(r"^/builder/projects/([^/]+)(?:/|$)", path)
    project_id = (project_match.group(1) if project_match else None) or request.query_params.get("project_id")
    if path == "/builder/projects" and request.method == "GET":
        request.state.user = user
        return await call_next(request)
    if path == "/builder/projects" and request.method == "POST":
        request.state.user = user
        return await call_next(request)
    if not project_id and request.method in {"POST", "PUT", "PATCH"}:
        raw_body = await request.body()
        try:
            body = json.loads(raw_body or b"{}")
            project_id = body.get("project_id") if isinstance(body, dict) else None
        except (ValueError, TypeError):
            project_id = None
        async def receive():
            return {"type": "http.request", "body": raw_body, "more_body": False}
        request._receive = receive
    source_match = re.search(r"/sources/([^/]+)", path)
    if not project_id and source_match:
        source = state.get_source(source_match.group(1))
        project_id = source.get("project_id") if source else None
    if project_id:
        if not state.project_access(project_id, user["id"]):
            return JSONResponse({"detail": "無權存取此專案"}, status_code=403)
    elif path not in {"/builder/templates", "/builder/health"}:
        return JSONResponse({"detail": "此操作需要指定可存取的專案；舊版全域操作僅限管理者"}, status_code=403)
    request.state.user = user
    return await call_next(request)
