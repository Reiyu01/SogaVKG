"""User-scoped notification center across projects and platform features."""

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.auth import current_user
from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.repositories.platform_state import PlatformStateRepository

router = APIRouter(prefix="/notifications", tags=["Notifications"])
state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)


def _context(request: Request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, "請先登入")
    project_ids = None if user.get("role") == "admin" else [item["id"] for item in state.list_user_projects(user["id"])]
    return user, project_ids


def _can_access_project(project_id: str | None, project_ids: list[str] | None) -> bool:
    return project_id is None or project_ids is None or project_id in project_ids


@router.get("")
def list_notifications(
    request: Request,
    project_id: str | None = None,
    source_module: str | None = None,
    unread_only: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
):
    user, project_ids = _context(request)
    if project_id and not _can_access_project(project_id, project_ids):
        raise HTTPException(403, "沒有此專案的通知存取權")
    notifications = state.list_notifications(user["id"], project_ids, project_id=project_id, source_module=source_module, unread_only=unread_only, limit=limit)
    unread_count = state.count_unread_notifications(user["id"], project_ids, project_id=project_id, source_module=source_module)
    return {"notifications": notifications, "unread_count": unread_count}


@router.post("/{notification_id}/read")
def mark_notification_read(notification_id: str, request: Request):
    user, project_ids = _context(request)
    notification = state.get_notification(notification_id)
    if not notification:
        raise HTTPException(404, "Notification not found")
    if not _can_access_project(notification.get("project_id"), project_ids):
        raise HTTPException(403, "沒有此專案的通知存取權")
    state.mark_notification_read(notification_id, user["id"])
    return {"status": "read", "id": notification_id}


@router.post("/read-all")
def mark_all_notifications_read(request: Request, project_id: str | None = None, source_module: str | None = None):
    user, project_ids = _context(request)
    if project_id and not _can_access_project(project_id, project_ids):
        raise HTTPException(403, "沒有此專案的通知存取權")
    count = state.mark_all_notifications_read(user["id"], project_ids, project_id=project_id, source_module=source_module)
    return {"status": "read", "updated": count}
