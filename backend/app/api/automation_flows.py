"""Project-scoped visual automation flow definitions (safe draft MVP)."""

import hashlib
import json
import secrets
import uuid
import os
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.responses import RedirectResponse

from app.core.config import PLATFORM_STATE_DATABASE_URL, PROJECT_MAPPING_ROOT
from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_service import MappingService
from app.services.automation_executor import execute_flow
from app.services import automation_google
from app.api.auth import current_user

router = APIRouter(prefix="/builder/projects/{project_id}/automation-flows", tags=["Automation Flows"])
state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
google_callback_router = APIRouter(prefix="/integrations/google", tags=["Google Integrations"])
webhook_router = APIRouter(prefix="/automation/webhooks", tags=["Automation Webhooks"])
NODE_TYPES = {
    "manual_trigger", "schedule_trigger", "webhook_trigger", "data_change_trigger",
    "entity_query", "relation", "filter", "condition", "merge", "delay", "approval",
    "select_fields", "transform_field", "calculate_field", "aggregate", "sort_limit", "deduplicate", "batch", "validate_rows",
    "notification", "gmail_send", "google_sheets_read", "google_calendar_event", "webhook_action",
}


class FlowRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    definition: dict


class ExecuteRequest(BaseModel):
    input: dict = Field(default_factory=dict)


class FlowEnableRequest(BaseModel):
    enabled: bool


class ApprovalDecisionRequest(BaseModel):
    approved: bool


class GoogleAuthorizeRequest(BaseModel):
    connectors: list[str] = Field(min_length=1, max_length=3)


def _project(project_id: str):
    if state.get_project(project_id) is None:
        raise HTTPException(404, "Project not found")


def _node_type(node: dict) -> str | None:
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    return data.get("nodeType", node.get("type"))


def _node_config(node: dict) -> dict:
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    config = data.get("config")
    return config if isinstance(config, dict) else {}


def _validate(project_id: str, definition: dict, *, allow_empty: bool = False, allow_incomplete: bool = False) -> list[str]:
    errors = []
    nodes, edges = definition.get("nodes"), definition.get("edges")
    if not isinstance(nodes, list) or len(nodes) > 40 or (not allow_empty and not nodes):
        return ["流程需包含 1–40 個節點"]
    if not isinstance(edges, list) or len(edges) > 80:
        return ["流程連線格式錯誤或超過 80 條"]
    ids = [node.get("id") for node in nodes if isinstance(node, dict)]
    if len(ids) != len(nodes):
        return ["每個節點都必須是有效節點物件"]
    if any(not isinstance(item, str) or not item for item in ids) or len(ids) != len(set(ids)):
        errors.append("每個節點都必須有唯一 ID")
    by_id = {node["id"]: node for node in nodes if isinstance(node, dict) and isinstance(node.get("id"), str)}
    mappings = {item.get("entity"): item for item in MappingService(PROJECT_MAPPING_ROOT / project_id / "mappings").list_mappings()}
    for node in nodes:
        data = node.get("data")
        if not isinstance(data, dict):
            errors.append("節點資料格式錯誤")
            continue
        config = data.get("config", {})
        if not isinstance(config, dict):
            errors.append(f"{data.get('label', '節點')} 設定格式錯誤")
            continue
        kind = data.get("nodeType", node.get("type"))
        if kind not in NODE_TYPES:
            errors.append(f"不支援的節點類型：{kind}")
            continue
        entity_id = config.get("entity_id") or config.get("entity")
        if kind in {"entity_query", "relation", "filter", "data_change_trigger"} and not entity_id and not allow_incomplete:
            errors.append(f"{data.get('label', kind)} 尚未指定 Mapping 資料類型")
        elif kind in {"entity_query", "relation", "filter", "data_change_trigger"} and entity_id and entity_id not in mappings:
            errors.append(f"{data.get('label', kind)} 指向不存在或不屬於此專案的圖譜資料類型")
        elif kind in {"relation", "filter"} and entity_id in mappings:
            mapping = mappings[entity_id]
            if kind == "relation":
                relation_id = config.get("relation_id")
                relation = mapping.get("relations", {}).get(relation_id) if relation_id else None
                if not relation:
                    if not allow_incomplete:
                        errors.append(f"{data.get('label', kind)} 必須選擇此資料類型上已設定的 Mapping Relation")
                else:
                    target_entity = relation.get("target", {}).get("entity")
                    if target_entity not in mappings and not allow_incomplete:
                        errors.append(f"{data.get('label', kind)} 的 Relation 目標尚未納入此專案圖譜")
                    elif config.get("target_entity_id") and config.get("target_entity_id") != target_entity:
                        errors.append(f"{data.get('label', kind)} 的目標資料類型與 Mapping Relation 不一致")
            if kind == "filter":
                property_id = config.get("property_id")
                properties = mapping.get("properties", {})
                primary_key = mapping.get("ingestion", {}).get("primary_key")
                if property_id and (property_id != primary_key and property_id not in properties and property_id not in {item.get("column") for item in properties.values() if isinstance(item, dict)}):
                    errors.append(f"{data.get('label', kind)} 欄位不在所選 Mapping 中")
                elif not property_id and not allow_incomplete:
                    errors.append(f"{data.get('label', kind)} 尚未選擇欄位")
        if kind == "condition":
            condition_entity = config.get("entity_id")
            condition_field = config.get("field")
            if condition_entity and condition_entity not in mappings:
                errors.append("條件節點的資料類型不屬於目前專案圖譜")
            elif condition_entity:
                condition_mapping = mappings[condition_entity]
                valid_fields = set(condition_mapping.get("properties", {})) | {condition_mapping.get("ingestion", {}).get("primary_key", "id")}
                if condition_field and condition_field not in valid_fields:
                    errors.append("條件節點欄位不在所選 Mapping 中")
            elif not allow_incomplete:
                errors.append("條件節點尚未選擇資料類型")
            if condition_entity and not condition_field and not allow_incomplete:
                errors.append("條件節點尚未選擇欄位")
        if kind == "gmail_send" and not allow_incomplete and not all(config.get(key) for key in ("to", "subject", "body")):
            errors.append("Gmail 節點需要收件人、主旨與郵件內容")
        if kind == "google_sheets_read" and not allow_incomplete and not all(config.get(key) for key in ("spreadsheet_id", "range")):
            errors.append("Google Sheets 節點需要試算表 ID 與工作表範圍")
        if kind == "google_calendar_event" and not allow_incomplete and not all(config.get(key) for key in ("summary", "start", "end")):
            errors.append("Google 日曆節點需要事件標題、開始時間與結束時間")
        if kind == "webhook_action" and not allow_incomplete and not config.get("url"):
            errors.append("Webhook 動作節點需要設定 HTTPS URL")
        if kind in {"schedule_trigger", "data_change_trigger"}:
            interval = config.get("interval_minutes", 60)
            if not allow_incomplete and (not isinstance(interval, int) or not 1 <= interval <= 10080):
                errors.append("排程間隔必須介於 1 至 10080 分鐘")
        if kind == "select_fields" and not allow_incomplete and not config.get("fields"):
            errors.append("選取欄位節點至少要指定一個欄位")
        if kind == "transform_field" and not allow_incomplete:
            if not config.get("field") or config.get("operation") not in {"trim", "lowercase", "uppercase", "to_text", "to_number", "empty_to_null"}:
                errors.append("欄位轉換節點需要欄位與支援的轉換方式")
        if kind == "calculate_field" and not allow_incomplete:
            if not config.get("field_a") or not config.get("output_field") or config.get("operation") not in {"add", "subtract", "multiply", "divide", "concat"}:
                errors.append("計算欄位節點需要來源欄位、輸出欄位及計算方式")
            elif config.get("operation") != "concat" and not config.get("field_b"):
                errors.append("數值計算需要兩個來源欄位")
        if kind == "aggregate" and not allow_incomplete:
            if config.get("operation") not in {"count", "sum", "average", "minimum", "maximum"}:
                errors.append("分組彙總節點需要有效的彙總方式")
            elif config.get("operation") != "count" and not config.get("field"):
                errors.append("此彙總方式需要指定數值欄位")
        if kind == "sort_limit" and not allow_incomplete:
            try: result_limit = int(config.get("limit", 20))
            except (TypeError, ValueError): result_limit = 0
            if not config.get("field") or not 1 <= result_limit <= 500:
                errors.append("排序節點需要排序欄位，筆數需介於 1 至 500")
        if kind == "batch" and not allow_incomplete:
            try: batch_size = int(config.get("batch_size", 50))
            except (TypeError, ValueError): batch_size = 0
            if not 1 <= batch_size <= 500:
                errors.append("批次大小需介於 1 至 500")
        if kind == "validate_rows" and not allow_incomplete and not config.get("required_fields"):
            errors.append("資料檢查節點至少要指定一個必填欄位")
    for edge in edges:
        if not isinstance(edge, dict) or edge.get("source") not in by_id or edge.get("target") not in by_id:
            errors.append("連線必須連接現有節點")
        elif _node_type(by_id[edge["source"]]) == "condition" and edge.get("sourceHandle") not in {"true", "false"}:
            errors.append("條件分流連線需從「符合」或「不符合」出口拉出")
    if not allow_incomplete:
        indegree = {node_id: 0 for node_id in by_id}
        for edge in edges:
            if edge.get("source") in by_id and edge.get("target") in by_id:
                indegree[edge["target"]] += 1
        ready = [node_id for node_id, degree in indegree.items() if degree == 0]
        visited = 0
        while ready:
            current = ready.pop()
            visited += 1
            for edge in edges:
                if edge.get("source") == current and edge.get("target") in indegree:
                    indegree[edge["target"]] -= 1
                    if indegree[edge["target"]] == 0:
                        ready.append(edge["target"])
        if visited != len(by_id):
            errors.append("Flow 連線不可形成循環")
    return errors


@router.get("")
def list_flows(project_id: str):
    _project(project_id)
    return {"flows": state.list_automation_flows(project_id)}


@router.post("")
def save_flow(project_id: str, request: FlowRequest, http_request: Request):
    _project(project_id)
    errors = _validate(project_id, request.definition, allow_empty=True, allow_incomplete=True)
    if errors:
        raise HTTPException(400, {"message": "Flow 驗證失敗", "errors": errors})
    flow_id = request.definition.get("id") or str(uuid.uuid4())
    user = getattr(http_request.state, "user", None)
    saved = state.save_automation_flow({"id": flow_id, "project_id": project_id, "name": request.name.strip(), "definition": {**request.definition, "id": flow_id}, "owner_user_id": user["id"] if user else None})
    if saved is None:
        raise HTTPException(409, "Flow ID is already used by another project")
    return saved


@router.post("/validate")
def validate_flow(project_id: str, request: FlowRequest):
    _project(project_id)
    errors = _validate(project_id, request.definition)
    return {"valid": not errors, "errors": errors, "summary": {"nodes": len(request.definition.get("nodes", [])), "connections": len(request.definition.get("edges", [])), "execution": "ready" if not errors else "needs_changes"}}


@router.post("/{flow_id}/run")
def run_flow(project_id: str, flow_id: str, request: ExecuteRequest, http_request: Request):
    _project(project_id)
    flow = state.get_automation_flow(project_id, flow_id)
    if flow is None:
        raise HTTPException(404, "Flow not found")
    errors = _validate(project_id, flow["definition"])
    if errors:
        raise HTTPException(400, {"message": "Flow 驗證失敗", "errors": errors})
    run_id = str(uuid.uuid4())
    user = getattr(http_request.state, "user", None)
    state.create_automation_flow_run({"id": run_id, "project_id": project_id, "flow_id": flow_id, "status": "running", "trigger_type": "manual", "input": request.input, "output": {"steps": []}, "actor_user_id": user["id"] if user else None})
    try:
        if not user:
            raise RuntimeError("Authentication context is missing")
        result = execute_flow(project_id, flow, user_id=user["id"], trigger_type="manual", trigger_input={**request.input, "run_id": run_id})
        saved = state.update_automation_flow_run(project_id, run_id, status="waiting_approval" if result.get("awaiting_approval") else "completed", output=result)
        return saved
    except Exception as error:
        saved = state.update_automation_flow_run(project_id, run_id, status="failed", output={"steps": []}, error=str(error))
        raise HTTPException(400, {"message": str(error), "run": saved}) from error


@router.post("/{flow_id}/enabled")
def set_flow_enabled(project_id: str, flow_id: str, body: FlowEnableRequest):
    _project(project_id)
    flow = state.get_automation_flow(project_id, flow_id)
    if flow is None:
        raise HTTPException(404, "Flow not found")
    if body.enabled:
        errors = _validate(project_id, flow["definition"])
        if errors:
            raise HTTPException(400, {"message": "Flow 驗證失敗", "errors": errors})
        trigger_types = {_node_type(node) for node in flow["definition"].get("nodes", []) if isinstance(node, dict)}
        if not trigger_types.intersection({"schedule_trigger", "webhook_trigger", "data_change_trigger"}):
            raise HTTPException(400, "此 Flow 沒有排程、Webhook 或資料異動觸發節點，無法啟用")
        timed = [node for node in flow["definition"].get("nodes", []) if isinstance(node, dict) and _node_type(node) in {"schedule_trigger", "data_change_trigger"}]
        intervals = {max(1, min(10080, int(_node_config(node).get("interval_minutes", 60)))) for node in timed}
        if len(intervals) > 1:
            raise HTTPException(400, "同一 Flow 的排程與資料異動觸發請設定相同輪詢分鐘數")
    return state.set_automation_flow_enabled(project_id, flow_id, body.enabled)


@router.post("/{flow_id}/webhook-token")
def create_webhook_token(project_id: str, flow_id: str):
    _project(project_id)
    flow = state.get_automation_flow(project_id, flow_id)
    if flow is None or not flow.get("enabled"):
        raise HTTPException(409, "請先儲存並啟用此 Flow")
    if not any(isinstance(node, dict) and _node_type(node) == "webhook_trigger" for node in flow["definition"].get("nodes", [])):
        raise HTTPException(400, "此 Flow 沒有 Webhook 觸發節點")
    token = secrets.token_urlsafe(48)
    state.set_automation_webhook(project_id, flow_id, hashlib.sha256(token.encode()).hexdigest())
    api_base = os.getenv("SOGAVKG_API_BASE_URL", "http://localhost:8000").rstrip("/")
    return {"url": f"{api_base}/automation/webhooks/{flow_id}", "token": token, "header": "Authorization: Bearer <token>"}


@webhook_router.post("/{flow_id}")
async def receive_webhook(flow_id: str, request: Request):
    hook = state.get_automation_webhook(flow_id)
    flow = state.get_automation_flow(hook["project_id"], flow_id) if hook else None
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    provided_hash = hashlib.sha256(token.encode()).hexdigest() if scheme.lower() == "bearer" and token else ""
    if not hook or not secrets.compare_digest(provided_hash, hook["token_hash"]) or not flow or not flow.get("enabled"):
        raise HTTPException(404, "Webhook not found")
    content_length = int(request.headers.get("content-length", "0") or 0)
    if content_length > 1_000_000:
        raise HTTPException(413, "Webhook payload exceeds 1 MB")
    if "application/json" not in request.headers.get("content-type", "").lower():
        raise HTTPException(415, "Webhook requires application/json")
    raw_body = bytearray()
    async for chunk in request.stream():
        raw_body.extend(chunk)
        if len(raw_body) > 1_000_000:
            raise HTTPException(413, "Webhook payload exceeds 1 MB")
    try:
        body = json.loads(raw_body or b"{}")
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(400, "Webhook body must be valid JSON") from error
    if not isinstance(body, dict):
        raise HTTPException(400, "Webhook body must be a JSON object")
    user_id = flow.get("owner_user_id") or (state.get_project(flow["project_id"]) or {}).get("owner_user_id")
    user = state.get_user_by_id(user_id) if user_id else None
    if not user or not user.get("active"):
        raise HTTPException(409, "Flow owner account is unavailable")
    if user.get("role") != "admin" and not state.project_access(flow["project_id"], user_id):
        raise HTTPException(403, "Flow owner no longer has access to this project")
    run_id = str(uuid.uuid4())
    payload = body.get("records", [body])
    if not isinstance(payload, list):
        payload = []
    payload = payload[:100]
    state.create_automation_flow_run({"id": run_id, "project_id": flow["project_id"], "flow_id": flow_id, "status": "running", "trigger_type": "webhook", "input": {"keys": list(body)[:30], "record_count": len(payload)}, "output": {"steps": []}, "actor_user_id": user_id})
    try:
        result = execute_flow(flow["project_id"], flow, user_id=user_id, trigger_type="webhook", trigger_input={"run_id": run_id, "records": payload})
        status = "waiting_approval" if result.get("awaiting_approval") else "completed"
        return state.update_automation_flow_run(flow["project_id"], run_id, status=status, output=result)
    except Exception as error:
        state.update_automation_flow_run(flow["project_id"], run_id, status="failed", output={"steps": []}, error=str(error))
        raise HTTPException(400, str(error)) from error


@router.get("/{flow_id}/runs")
def flow_runs(project_id: str, flow_id: str):
    _project(project_id)
    if state.get_automation_flow(project_id, flow_id) is None:
        raise HTTPException(404, "Flow not found")
    return {"runs": state.list_automation_flow_runs(project_id, flow_id)}


@router.get("/notifications")
def flow_notifications(project_id: str, request: Request):
    _project(project_id)
    user = current_user(request)
    if not user:
        raise HTTPException(401, "請先登入")
    if user["role"] != "admin" and not state.project_access(project_id, user["id"]):
        raise HTTPException(403, "沒有此專案的通知存取權")
    notifications = state.list_notifications(user["id"], [project_id], project_id=project_id)
    return {"notifications": notifications, "unread_count": state.count_unread_notifications(user["id"], [project_id], project_id=project_id)}


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(project_id: str, notification_id: str, request: Request):
    _project(project_id)
    user = current_user(request)
    if not user:
        raise HTTPException(401, "請先登入")
    if user["role"] != "admin" and not state.project_access(project_id, user["id"]):
        raise HTTPException(403, "沒有此專案的通知存取權")
    notification = state.get_notification(notification_id)
    if not notification or notification.get("project_id") != project_id:
        raise HTTPException(404, "Notification not found")
    state.mark_notification_read(notification_id, user["id"])
    return {"status": "read", "id": notification_id}


@router.get("/approvals")
def list_approvals(project_id: str):
    _project(project_id)
    return {"approvals": state.list_automation_approvals(project_id)}


@router.post("/approvals/{approval_id}/decision")
def decide_approval(project_id: str, approval_id: str, body: ApprovalDecisionRequest, request: Request):
    _project(project_id)
    current = state.get_automation_approval(project_id, approval_id)
    if not current or current["status"] != "pending":
        raise HTTPException(404, "Pending approval not found")
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "請先登入")
    decision = "approved" if body.approved else "rejected"
    approval = state.decide_automation_approval(project_id, approval_id, decision, user["id"])
    if not approval or not approval.pop("_accepted", False):
        raise HTTPException(409, "此核准已由其他使用者處理")
    run = state.get_automation_flow_run(project_id, current["run_id"])
    if not body.approved:
        output = {"steps": current["payload"].get("steps", []), "approval_id": approval_id, "decision": "rejected"}
        state.update_automation_flow_run(project_id, current["run_id"], status="rejected", output=output)
        return {"approval": approval, "run": state.get_automation_flow_run(project_id, current["run_id"])}
    flow = state.get_automation_flow(project_id, current["flow_id"])
    if not flow or not run:
        raise HTTPException(404, "Flow run no longer exists")
    actor_id = run.get("actor_user_id") or user["id"]
    try:
        result = execute_flow(project_id, flow, user_id=actor_id, trigger_type=run["trigger_type"], trigger_input={"run_id": run["id"]}, resume_context=current["payload"])
        status = "waiting_approval" if result.get("awaiting_approval") else "completed"
        updated_run = state.update_automation_flow_run(project_id, run["id"], status=status, output=result)
        return {"approval": approval, "run": updated_run}
    except Exception as error:
        updated_run = state.update_automation_flow_run(project_id, run["id"], status="failed", output={"steps": current["payload"].get("steps", [])}, error=str(error))
        raise HTTPException(400, {"message": str(error), "run": updated_run}) from error


@router.get("/google/connection")
def google_connection_status(project_id: str, request: Request):
    _project(project_id)
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "請先登入")
    return automation_google.connection_status(project_id, user["id"])


@router.post("/google/authorize")
def google_authorize(project_id: str, body: GoogleAuthorizeRequest, request: Request):
    _project(project_id)
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "請先登入")
    try:
        return {"authorization_url": automation_google.authorization_url(project_id, user["id"], body.connectors)}
    except (ValueError, RuntimeError) as error:
        raise HTTPException(503, str(error)) from error


@google_callback_router.get("/callback")
def google_oauth_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    user = current_user(request)
    frontend = os.getenv("SOGAVKG_FRONTEND_URL", "http://localhost:5173").rstrip("/")
    params = {}
    if error:
        params["google"] = "denied"
    elif not user or not code or not state:
        params["google"] = "failed"
    else:
        try:
            pending = automation_google.pending_authorization(state)
            if not pending or pending["user_id"] != user["id"]:
                raise ValueError("OAuth state does not match the signed-in user")
            if user["role"] != "admin" and not PlatformStateRepository(PLATFORM_STATE_DATABASE_URL).project_access(pending["project_id"], user["id"]):
                raise ValueError("User no longer has access to the target project")
            completed = automation_google.complete_authorization(None, user["id"], code, state)
            params["project_id"] = completed["project_id"]
            params["google"] = "connected"
        except Exception:
            params["google"] = "failed"
    return RedirectResponse(f"{frontend}/automation?{urlencode(params)}", status_code=303)


@router.delete("/google/connection")
def google_disconnect(project_id: str, request: Request):
    _project(project_id)
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "請先登入")
    removed = automation_google.disconnect(project_id, user["id"])
    return {"disconnected": removed}
