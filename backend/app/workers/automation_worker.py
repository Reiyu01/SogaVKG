"""Run this separately from Uvicorn: python -m app.workers.automation_worker."""

import hashlib
import json
import logging
import signal
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.repositories.platform_state import PlatformStateRepository
from app.services.automation_executor import _public_rows, execute_flow

logger = logging.getLogger(__name__)
state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
running = True


def _stop(*_):
    global running
    running = False


def _run(flow: dict) -> None:
    project_id, flow_id = flow["project_id"], flow["id"]
    project = state.get_project(project_id) or {}
    user_id = flow.get("owner_user_id") or project.get("owner_user_id")
    user = state.get_user_by_id(user_id) if user_id else None
    if not user or not user.get("active"):
        logger.warning("Skipping automation flow %s: owner account is unavailable", flow_id)
        return
    if user.get("role") != "admin" and not state.project_access(project_id, user_id):
        state.set_automation_flow_enabled(project_id, flow_id, False)
        logger.warning("Disabled automation flow %s because its owner no longer has project access", flow_id)
        return
    trigger_records = {}
    has_schedule = False
    has_data_changes = False
    run_id = None
    try:
        for node in flow["definition"].get("nodes", []):
            data = node.get("data", {})
            kind, config = data.get("nodeType"), data.get("config", {}) or {}
            if kind == "schedule_trigger":
                has_schedule = True
            elif kind == "data_change_trigger":
                entity_id = config.get("entity_id") or config.get("entity")
                if not entity_id:
                    continue
                records = _public_rows(project_id, entity_id, 500)
                snapshot = {
                    str(item["_record_id"]): hashlib.sha256(json.dumps({key: value for key, value in item.items() if not key.startswith("_")}, sort_keys=True, default=str).encode()).hexdigest()
                    for item in records
                }
                changed = state.replace_automation_snapshot(project_id, flow_id, node["id"], snapshot)
                delta = [{**item, "_change_token": changed[str(item["_record_id"])]}
                         for item in records if str(item["_record_id"]) in changed]
                current_ids = {str(item["_record_id"]) for item in records}
                delta.extend({"_entity_id": entity_id, "_record_id": record_id, "_change_type": "deleted", "_change_token": change_token}
                             for record_id, change_token in changed.items() if record_id not in current_ids)
                trigger_records[node["id"]] = delta
                has_data_changes = has_data_changes or bool(delta)
        if not has_schedule and not has_data_changes:
            return
        run_id = str(uuid.uuid4())
        state.create_automation_flow_run({
            "id": run_id, "project_id": project_id, "flow_id": flow_id, "status": "running",
            "trigger_type": "schedule" if has_schedule else "data_change",
            "input": {"trigger_records": {key: len(value) for key, value in trigger_records.items()}},
            "output": {"steps": []}, "actor_user_id": user_id,
        })
        result = execute_flow(project_id, flow, user_id=user_id, trigger_type="schedule" if has_schedule else "data_change", trigger_input={"run_id": run_id, "trigger_records": trigger_records})
        status = "waiting_approval" if result.get("awaiting_approval") else "completed"
        state.update_automation_flow_run(project_id, run_id, status=status, output=result)
        logger.info(
            "Automation flow %s %s; %s nodes, %s output records, %s notifications, %s duplicates skipped",
            flow_id, status, len(result.get("steps", [])), result.get("record_count", 0),
            result.get("notifications_created", 0), result.get("notifications_deduplicated", 0),
        )
    except Exception as error:
        if run_id:
            try:
                state.update_automation_flow_run(project_id, run_id, status="failed", output={"steps": []}, error=str(error)[:1000])
            except Exception as save_error:
                logger.exception("Could not save failed automation run %s: %s", run_id, save_error)
        logger.exception("Automation flow %s failed", flow_id)


def main() -> None:
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    logger.info("Automation worker started; polling every 5 seconds")
    while running:
        try:
            for flow in state.claim_due_automation_flows():
                _run(flow)
        except Exception as error:
            logger.exception("Automation worker loop failed")
        time.sleep(5)


if __name__ == "__main__":
    main()
