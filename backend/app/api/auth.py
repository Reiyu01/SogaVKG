"""Authentication endpoints and project-scope authorization middleware."""

from asyncio import to_thread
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

from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.repositories.platform_state import PlatformStateRepository

router = APIRouter(prefix="/auth", tags=["Authentication"])
state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
COOKIE_NAME = "sogavkg_session"
SESSION_DAYS = 14


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def api_key_digest(token: str) -> str:
    return _token_hash(token)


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
    invitation_token: str | None = Field(default=None, max_length=200)


class UserUpdate(BaseModel):
    active: bool | None = None
    role: str | None = None


class ProjectMemberRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    role: str = Field(default="member", pattern="^(owner|manager|member|editor|viewer)$")


class PasswordReset(BaseModel):
    password: str = Field(min_length=12, max_length=256)


class APIKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int = Field(default=90, ge=1, le=365)
    scopes: list[str] = Field(default_factory=lambda: ["query:ai"], min_length=1, max_length=2)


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
    email = request.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(400, "請輸入有效的電子郵件")
    invitation = None
    if request.invitation_token:
        invitation = state.get_team_invitation(_token_hash(request.invitation_token))
        if not invitation or invitation["status"] != "pending" or invitation["expires_at"] <= _now().isoformat():
            raise HTTPException(410, "團隊邀請不存在、已使用或已過期")
        if invitation["email"].lower() != email:
            raise HTTPException(403, "註冊電子郵件必須與收到邀請的地址相同")
    elif os.getenv("SOGAVKG_ALLOW_REGISTRATION", "false").lower() != "true":
        raise HTTPException(403, "目前未開放自行註冊；請使用團隊邀請連結建立帳號")
    user = state.create_user({"id": str(uuid.uuid4()), "email": email, "display_name": request.display_name.strip() or email.split("@", 1)[0], "password_hash": _password_hash(request.password), "role": "user", "created_at": _now().isoformat()})
    if user is None:
        raise HTTPException(409, "此電子郵件已註冊")
    if invitation and not state.accept_team_invitation(invitation["id"], user["id"], _now().isoformat()):
        raise HTTPException(410, "邀請已被使用或已過期，請請求新的邀請")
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


def _require_project_user(request: Request, project_id: str) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(401, "請先登入")
    if not state.get_project(project_id):
        raise HTTPException(404, "專案不存在")
    if user["role"] != "admin" and not state.project_role_allows(project_id, user["id"], "manager"):
        raise HTTPException(403, "只有專案管理者可以管理此專案的 API Key")
    return user


@router.post("/projects/{project_id}/api-keys")
def create_project_api_key(project_id: str, body: APIKeyRequest, request: Request):
    user = _require_project_user(request, project_id)
    supported_scopes = {"query:ai", "ingestion:write"}
    scopes = list(dict.fromkeys(body.scopes))
    if not scopes or set(scopes) - supported_scopes:
        raise HTTPException(400, "API Key 權限包含不支援的 scope")
    token = "svkg_" + secrets.token_urlsafe(32)
    now = _now()
    key = {
        "id": str(uuid.uuid4()), "token_hash": _token_hash(token), "token_prefix": token[:12],
        "user_id": user["id"], "project_id": project_id, "name": body.name.strip(),
        "scopes": scopes, "created_at": now.isoformat(),
        "expires_at": (now + timedelta(days=body.expires_in_days)).isoformat(),
    }
    if not key["name"]:
        raise HTTPException(400, "API Key 名稱不可空白")
    state.create_api_key(key)
    return {"api_key": token, "key": {key_name: key[key_name] for key_name in ("id", "token_prefix", "project_id", "name", "scopes", "created_at", "expires_at")}}


@router.get("/projects/{project_id}/api-keys")
def list_project_api_keys(project_id: str, request: Request):
    _require_project_user(request, project_id)
    return {"api_keys": state.list_api_keys(project_id)}


@router.delete("/projects/{project_id}/api-keys/{key_id}")
def revoke_project_api_key(project_id: str, key_id: str, request: Request):
    _require_project_user(request, project_id)
    if not state.revoke_api_key(key_id, project_id, None, _now().isoformat()):
        raise HTTPException(404, "API Key 不存在或已撤銷")
    return {"status": "revoked", "id": key_id}


def authenticate_project_api_key(request: Request, project_id: str, scope: str) -> dict:
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.startswith("svkg_"):
        raise HTTPException(401, "需要有效的 Bearer API Key")
    key = state.get_api_key_by_hash(_token_hash(token))
    now = _now()
    if not key or key["revoked_at"] or key["expires_at"] <= now.isoformat():
        raise HTTPException(401, "API Key 無效、已撤銷或已過期")
    if key["project_id"] != project_id:
        raise HTTPException(403, "此 API Key 未授權存取指定專案")
    user = state.get_user_by_id(key["user_id"])
    if not user or not user["active"]:
        raise HTTPException(401, "API Key 所屬帳號已停用")
    if user["role"] != "admin" and not state.project_access(project_id, user["id"]):
        raise HTTPException(403, "API Key 所屬帳號已不再是此專案成員")
    if scope == "ingestion:write" and user["role"] != "admin" and not state.project_role_allows(project_id, user["id"], "editor"):
        raise HTTPException(403, "API Key 所屬帳號沒有編輯此專案的權限")
    if scope not in key["scopes"]:
        raise HTTPException(403, "API Key 缺少此操作所需權限")
    if not state.consume_api_key_request(key["id"], int(now.timestamp() // 60), limit=30):
        raise HTTPException(429, "API Key 已達每分鐘 30 次呼叫限制，請稍後重試", headers={"Retry-After": str(60 - int(now.timestamp()) % 60)})
    state.touch_api_key(key["id"], now.isoformat())
    return user


async def auth_scope_middleware(request: Request, call_next):
    path = request.url.path
    external_query_route = re.fullmatch(r"/api/v1/projects/[^/]+/query", path) is not None
    external_ingestion_route = (
        re.fullmatch(r"/api/v1/projects/[^/]+/auto-build", path) is not None
        or (request.method == "POST" and re.fullmatch(r"/api/v1/projects/[^/]+/auto-build/relations", path) is not None)
        or (request.method == "GET" and re.fullmatch(r"/api/v1/projects/[^/]+/auto-build/attempts/[^/]+", path) is not None)
    )
    if request.method == "OPTIONS" or path in {"/health", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc", "/integrations/google/callback"} or path.startswith("/automation/webhooks/") or path.startswith("/auth/") or path == "/teams" or path.startswith("/teams/") or path.startswith("/collaboration/") or path == "/notifications" or path.startswith("/notifications/") or external_query_route or external_ingestion_route:
        return await call_next(request)
    if not request.cookies.get(COOKIE_NAME):
        return JSONResponse({"detail": "請先登入"}, status_code=401)
    user = await to_thread(current_user, request)
    if not user:
        return JSONResponse({"detail": "請先登入"}, status_code=401)
    if user["role"] == "admin":
        request.state.user = user
        return await call_next(request)
    if path == "/resource-library" or path.startswith("/resource-library/"):
        # Resource endpoints apply their own owner, visibility-scope, and
        # referenced-project checks after authentication.
        request.state.user = user
        return await call_next(request)
    project_match = re.match(r"^/builder/projects/([^/]+)(?:/|$)", path)
    project_id = (project_match.group(1) if project_match else None) or request.query_params.get("project_id")
    if path == "/builder/projects" and request.method == "GET":
        request.state.user = user
        return await call_next(request)
    if path in {"/builder/projects", "/builder/sample-projects"} and request.method == "POST":
        request.state.user = user
        return await call_next(request)
    if not project_id and request.method in {"POST", "PUT", "PATCH"}:
        raw_body = await request.body()
        try:
            body = json.loads(raw_body or b"{}")
            project_id = body.get("project_id") if isinstance(body, dict) else None
        except (ValueError, TypeError):
            project_id = None
    source_match = re.match(r"^/builder/sources/([^/]+)", path)
    if source_match:
        # A saved source belongs to exactly one project. Authorize against that
        # project, never against a project_id the caller supplied alongside it,
        # so membership in one project cannot reach another project's source.
        source = await to_thread(state.get_source, source_match.group(1))
        source_project_id = source.get("project_id") if source else None
        if source_project_id:
            if project_id and project_id != source_project_id:
                return JSONResponse({"detail": "Source profile not found"}, status_code=404)
            project_id = source_project_id
    if project_id:
        project_role = await to_thread(state.project_role, project_id, user["id"])
        required_role = "viewer"
        if path == f"/builder/projects/{project_id}" and request.method == "DELETE":
            required_role = "owner"
        elif path in {f"/builder/projects/{project_id}/overview", f"/builder/projects/{project_id}/context"} and request.method == "GET":
            required_role = "viewer"
        elif path in {"/query/ask", "/query/ask/stream"} and request.method == "POST":
            required_role = "viewer"
        elif path.endswith("/audit-events"):
            required_role = "manager"
        elif project_role == "viewer" and not path.startswith("/query/"):
            return JSONResponse({"detail": "檢視者只能查看專案圖譜與使用 AI 查詢；此 API 需要編輯者權限"}, status_code=403)
        elif path.startswith("/builder/sources"):
            required_role = "editor"
        elif path.startswith("/auth/projects/") and path.endswith("/api-keys"):
            required_role = "manager"
        elif path.startswith("/builder/"):
            required_role = "editor"
        elif request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            required_role = "editor"
        if not project_role or state._role_rank(project_role) < state._role_rank(required_role):
            return JSONResponse({"detail": "無權存取此專案"}, status_code=403)
        request.state.project_role = project_role
    elif path not in {"/builder/templates", "/builder/health", "/builder/source/http-json/openapi-preview"}:
        return JSONResponse({"detail": "此操作需要指定可存取的專案；舊版全域操作僅限管理者"}, status_code=403)
    request.state.user = user
    return await call_next(request)
