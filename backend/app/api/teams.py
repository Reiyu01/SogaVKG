"""Team membership and project sharing endpoints."""

import hashlib
import os
import re
import secrets
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from app.api.auth import current_user
from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.repositories.platform_state import PlatformStateRepository

router = APIRouter(tags=["Teams and Project Sharing"])
state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PROJECT_ROLES = {"manager", "editor", "viewer"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(401, "請先登入")
    return user


def _team(team_id: str, user: dict, *, manage: bool = False) -> dict:
    team = state.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "找不到團隊或你不是團隊成員")
    if manage and user.get("role") != "admin" and team["member_role"] not in {"owner", "admin"}:
        raise HTTPException(403, "只有團隊擁有者或管理者可以管理團隊成員")
    return team


def _project(project_id: str, user: dict, minimum_role: str = "viewer") -> dict:
    project = state.get_project(project_id)
    if not project:
        raise HTTPException(404, "找不到專案")
    if user.get("role") != "admin" and not state.project_role_allows(project_id, user["id"], minimum_role):
        raise HTTPException(403, "你沒有執行此操作的專案權限")
    return project


class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def validate_name(cls, name: str) -> str:
        normalized = name.strip()
        if not normalized or any(ord(char) < 32 for char in normalized):
            raise ValueError("團隊名稱不可空白或包含控制字元")
        return normalized


class TeamUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def validate_name(cls, name: str) -> str:
        normalized = name.strip()
        if not normalized or any(ord(char) < 32 for char in normalized):
            raise ValueError("團隊名稱不可空白或包含控制字元")
        return normalized


class InviteRequest(BaseModel):
    emails: list[str] = Field(min_length=1, max_length=50)

    @field_validator("emails")
    @classmethod
    def validate_emails(cls, emails: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(email.strip().lower() for email in emails))
        if any(len(email) > 254 or not EMAIL_PATTERN.fullmatch(email) for email in normalized):
            raise ValueError("請確認每個電子郵件地址格式正確")
        return normalized


class TeamRoleRequest(BaseModel):
    role: str = Field(pattern="^(admin|member)$")


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class MemberRoleRequest(BaseModel):
    role: str = Field(pattern="^(manager|editor|viewer)$")


class ProjectTeamShareRequest(BaseModel):
    team_id: str
    role: str = Field(default="viewer", pattern="^(manager|editor|viewer)$")


class ProjectShareRoleRequest(BaseModel):
    role: str = Field(pattern="^(manager|editor|viewer)$")


class ProjectUserShareRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    role: str = Field(default="viewer", pattern="^(manager|editor|viewer)$")

    @field_validator("email")
    @classmethod
    def validate_email(cls, email: str) -> str:
        normalized = email.strip().lower()
        if not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("請輸入有效的電子郵件地址")
        return normalized


class InvitationDeliveryError(Exception):
    def __init__(self, delivered_count: int):
        self.delivered_count = delivered_count


def _send_invitations(invites: list[dict], team_name: str, inviter: str) -> int:
    host = os.getenv("SOGAVKG_SMTP_HOST", "").strip()
    sender = os.getenv("SOGAVKG_SMTP_FROM", "").strip()
    if not host or not sender:
        raise HTTPException(503, "尚未設定邀請信寄送服務；請設定 SOGAVKG_SMTP_HOST 與 SOGAVKG_SMTP_FROM")
    try:
        port = int(os.getenv("SOGAVKG_SMTP_PORT", "465"))
    except ValueError as error:
        raise HTTPException(503, "SOGAVKG_SMTP_PORT 必須是有效的埠號") from error
    if not 1 <= port <= 65535:
        raise HTTPException(503, "SOGAVKG_SMTP_PORT 必須介於 1 到 65535")
    use_ssl = os.getenv("SOGAVKG_SMTP_SSL", "true" if port == 465 else "false").strip().lower() == "true"
    starttls = os.getenv("SOGAVKG_SMTP_STARTTLS", "true" if not use_ssl else "false").strip().lower() == "true"
    clean_team_name = re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", team_name).strip()
    public_url = os.getenv("SOGAVKG_FRONTEND_URL", "http://localhost:5173").rstrip("/")
    delivered_count = 0
    try:
        client = smtplib.SMTP_SSL(host, port, timeout=15) if use_ssl else smtplib.SMTP(host, port, timeout=15)
        with client:
            if starttls:
                client.starttls()
            username = os.getenv("SOGAVKG_SMTP_USERNAME", "")
            password = os.getenv("SOGAVKG_SMTP_PASSWORD", "")
            if username:
                client.login(username, password)
            for invite in invites:
                message = EmailMessage()
                message["Subject"] = f"邀請你加入團隊「{clean_team_name}」"
                message["From"] = sender
                message["To"] = invite["email"]
                invite_url = f"{public_url}/teams?invite_token={invite['token']}"
                message.set_content(
                    f"{inviter} 邀請你加入 SogaVKG 團隊「{clean_team_name}」。\n\n"
                    f"請在 7 天內登入或建立帳號，並接受邀請：\n{invite_url}\n\n"
                    "若你不認識邀請者，可以忽略這封信。"
                )
                refused = client.send_message(message)
                if refused:
                    raise smtplib.SMTPRecipientsRefused(refused)
                delivered_count += 1
    except (OSError, smtplib.SMTPException, ValueError) as error:
        raise InvitationDeliveryError(delivered_count) from error
    return delivered_count


@router.get("/teams")
def list_teams(request: Request):
    user = _user(request)
    return {"teams": state.list_user_teams(user["id"])}


@router.post("/teams")
def create_team(body: TeamCreate, request: Request):
    user = _user(request)
    team = state.create_team({"id": str(uuid.uuid4()), "name": body.name.strip(), "description": body.description.strip() if body.description else None, "owner_user_id": user["id"]})
    return {"team": team, "members": state.list_team_members(team["id"])}


@router.get("/teams/{team_id}")
def get_team(team_id: str, request: Request):
    user = _user(request)
    team = _team(team_id, user)
    return {"team": team, "members": state.list_team_members(team_id), "invitations": state.list_team_invitations(team_id) if team["member_role"] in {"owner", "admin"} or user.get("role") == "admin" else []}


@router.patch("/teams/{team_id}")
def update_team(team_id: str, body: TeamUpdate, request: Request):
    user = _user(request)
    _team(team_id, user, manage=True)
    state.update_team(team_id, body.name.strip(), body.description.strip() if body.description else None)
    return {"team": state.get_team(team_id, user["id"])}


@router.delete("/teams/{team_id}")
def delete_team(team_id: str, request: Request):
    user = _user(request)
    team = _team(team_id, user, manage=True)
    if team["member_role"] != "owner" and user.get("role") != "admin":
        raise HTTPException(403, "只有團隊擁有者可以刪除團隊")
    state.delete_team(team_id)
    return {"status": "deleted", "id": team_id}


@router.delete("/teams/{team_id}/members/{member_user_id}")
def remove_team_member(team_id: str, member_user_id: str, request: Request):
    user = _user(request)
    _team(team_id, user, manage=True)
    target = next((member for member in state.list_team_members(team_id) if member["user_id"] == member_user_id), None)
    if not target:
        raise HTTPException(404, "團隊成員不存在")
    if target["role"] == "owner":
        raise HTTPException(409, "團隊擁有者不能直接移除；請先轉移團隊擁有權")
    state.delete_team_member(team_id, member_user_id)
    return {"status": "removed", "user_id": member_user_id}


@router.patch("/teams/{team_id}/members/{member_user_id}")
def update_team_member_role(team_id: str, member_user_id: str, body: TeamRoleRequest, request: Request):
    user = _user(request)
    team = _team(team_id, user, manage=True)
    if team["member_role"] != "owner" and user.get("role") != "admin":
        raise HTTPException(403, "只有團隊擁有者可以調整管理者")
    if not state.set_team_member_role(team_id, member_user_id, body.role):
        raise HTTPException(404, "團隊成員不存在或為擁有者")
    return {"status": "updated", "user_id": member_user_id, "role": body.role}


@router.post("/teams/{team_id}/invitations")
def invite_team_members(team_id: str, body: InviteRequest, request: Request):
    user = _user(request)
    team = _team(team_id, user, manage=True)
    # Fail before creating records if mail delivery is not configured.
    if not os.getenv("SOGAVKG_SMTP_HOST", "").strip() or not os.getenv("SOGAVKG_SMTP_FROM", "").strip():
        raise HTTPException(503, "尚未設定邀請信寄送服務；請設定 SOGAVKG_SMTP_HOST 與 SOGAVKG_SMTP_FROM")
    members = {member["email"].lower() for member in state.list_team_members(team_id)}
    created = []
    delivery_batch = []
    skipped = []
    now = _now()
    if state.count_team_invitations_created_by(user["id"], (now - timedelta(days=1)).isoformat()) + len(body.emails) > 100:
        raise HTTPException(429, "每個帳號每 24 小時最多建立 100 個團隊邀請")
    for email in body.emails:
        if email in members:
            skipped.append({"email": email, "reason": "already_member"})
            continue
        token = secrets.token_urlsafe(40)
        invitation_id = str(uuid.uuid4())
        state.create_team_invitation({
            "id": invitation_id, "team_id": team_id, "email": email, "role": "member",
            "token_hash": _digest(token), "invited_by_user_id": user["id"],
            "created_at": now.isoformat(), "expires_at": (now + timedelta(days=7)).isoformat(),
        })
        created.append({"id": invitation_id, "email": email, "status": "pending", "expires_at": (now + timedelta(days=7)).isoformat()})
        delivery_batch.append({"id": invitation_id, "email": email, "token": token})
    if delivery_batch:
        try:
            delivered_count = _send_invitations(delivery_batch, team["name"], user.get("display_name") or user["email"])
        except HTTPException:
            for invitation in delivery_batch:
                state.revoke_team_invitation(team_id, invitation["id"])
            raise
        except InvitationDeliveryError as error:
            for invitation in delivery_batch[error.delivered_count:]:
                state.revoke_team_invitation(team_id, invitation["id"])
            raise HTTPException(502, f"邀請信寄送中斷：已寄出 {error.delivered_count} 封，其餘邀請已取消；請檢查郵件設定後重試") from error
        for invitation in created:
            invitation["status"] = "sent"
    return {"invitations": created, "skipped": skipped}


@router.delete("/teams/{team_id}/invitations/{invitation_id}")
def revoke_invitation(team_id: str, invitation_id: str, request: Request):
    user = _user(request)
    _team(team_id, user, manage=True)
    if not state.revoke_team_invitation(team_id, invitation_id):
        raise HTTPException(404, "待接受的邀請不存在")
    return {"status": "revoked", "id": invitation_id}


@router.get("/teams/invitations/preview")
def preview_invitation(request: Request, token: str = Query(min_length=20, max_length=200)):
    user = _user(request)
    invite = state.get_team_invitation(_digest(token))
    now = _now()
    if not invite or invite["status"] != "pending" or invite["expires_at"] <= now.isoformat():
        raise HTTPException(410, "團隊邀請不存在、已使用或已過期")
    if invite["email"].lower() != user["email"].lower():
        raise HTTPException(403, "請使用收到邀請的電子郵件帳號登入")
    team = state.get_team(invite["team_id"])
    if not team:
        raise HTTPException(410, "此團隊已不存在")
    return {"email": invite["email"], "team": {"id": team["id"], "name": team["name"], "description": team.get("description")}, "expires_at": invite["expires_at"]}


@router.post("/teams/invitations/accept")
def accept_invitation(body: AcceptInvitationRequest, request: Request):
    user = _user(request)
    invite = state.get_team_invitation(_digest(body.token))
    now = _now()
    if not invite or invite["status"] != "pending" or invite["expires_at"] <= now.isoformat():
        raise HTTPException(410, "邀請不存在、已使用或已過期")
    if invite["email"].lower() != user["email"].lower():
        raise HTTPException(403, "請使用收到邀請的電子郵件帳號登入")
    if not state.accept_team_invitation(invite["id"], user["id"], now.isoformat()):
        raise HTTPException(410, "邀請已使用或已過期")
    return {"status": "accepted", "team": state.get_team(invite["team_id"], user["id"])}


@router.get("/collaboration/projects/{project_id}/shares")
def list_project_shares(project_id: str, request: Request):
    user = _user(request)
    _project(project_id, user, "manager")
    return {"shares": state.list_project_shares(project_id), "teams": state.list_user_teams(user["id"])}


@router.post("/collaboration/projects/{project_id}/teams")
def share_project_team(project_id: str, body: ProjectTeamShareRequest, request: Request):
    user = _user(request)
    _project(project_id, user, "manager")
    if not state.get_team(body.team_id, user["id"]):
        raise HTTPException(404, "找不到團隊或你不是團隊成員")
    if not state.get_team(body.team_id):
        raise HTTPException(404, "團隊不存在")
    state.share_project_with_team(project_id, body.team_id, body.role, user["id"])
    return {"status": "shared", "project_id": project_id, "team_id": body.team_id, "role": body.role}


@router.delete("/collaboration/projects/{project_id}/teams/{team_id}")
def unshare_project_team(project_id: str, team_id: str, request: Request):
    user = _user(request)
    _project(project_id, user, "manager")
    if not state.unshare_project_from_team(project_id, team_id):
        raise HTTPException(404, "此團隊尚未取得專案分享")
    return {"status": "unshared", "project_id": project_id, "team_id": team_id}


@router.patch("/collaboration/projects/{project_id}/teams/{team_id}")
def update_project_team_role(project_id: str, team_id: str, body: ProjectShareRoleRequest, request: Request):
    user = _user(request)
    _project(project_id, user, "manager")
    shared_teams = state.list_project_shares(project_id)["teams"]
    if not any(item["team_id"] == team_id for item in shared_teams):
        raise HTTPException(404, "此團隊尚未取得專案分享")
    state.share_project_with_team(project_id, team_id, body.role, user["id"])
    return {"status": "updated", "project_id": project_id, "team_id": team_id, "role": body.role}


@router.post("/collaboration/projects/{project_id}/users")
def share_project_user(project_id: str, body: ProjectUserShareRequest, request: Request):
    user = _user(request)
    project = _project(project_id, user, "manager")
    target = state.get_user_by_email(body.email)
    if not target or not target.get("active"):
        raise HTTPException(404, "找不到啟用中的使用者；請先邀請對方加入團隊")
    if target["id"] == user["id"]:
        raise HTTPException(400, "你已經是此專案的成員")
    if target["id"] == project.get("owner_user_id"):
        raise HTTPException(400, "專案擁有者已自動具備完整權限")
    state.add_project_member(project_id, target["id"], body.role)
    return {"status": "shared", "project_id": project_id, "user": {"id": target["id"], "email": target["email"], "display_name": target["display_name"]}, "role": body.role}


@router.patch("/collaboration/projects/{project_id}/users/{member_user_id}")
def update_project_user_role(project_id: str, member_user_id: str, body: MemberRoleRequest, request: Request):
    user = _user(request)
    _project(project_id, user, "manager")
    if body.role not in PROJECT_ROLES or not state.set_project_member_role(project_id, member_user_id, body.role):
        raise HTTPException(404, "可調整的專案成員不存在")
    return {"status": "updated", "user_id": member_user_id, "role": body.role}


@router.delete("/collaboration/projects/{project_id}/users/{member_user_id}")
def unshare_project_user(project_id: str, member_user_id: str, request: Request):
    user = _user(request)
    _project(project_id, user, "manager")
    if not state.remove_project_member(project_id, member_user_id):
        raise HTTPException(404, "專案成員不存在或為擁有者")
    return {"status": "unshared", "user_id": member_user_id}
