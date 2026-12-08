"""Shared notification publishing entry point for platform features."""

import uuid
from typing import Any

from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.repositories.platform_state import PlatformStateRepository

state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)


def publish_notification(
    *, project_id: str | None, source_module: str, event_type: str, title: str, message: str,
    dedupe_key: str | None = None, link: str | None = None, severity: str = "info",
    source_entity: str | None = None, source_record_id: str | int | None = None,
    flow_id: str | None = None, run_id: str | None = None,
) -> dict[str, Any] | None:
    """Persist a notification event; each viewer has an independent read state."""
    return state.create_notification({
        "id": str(uuid.uuid4()), "project_id": project_id, "source_module": source_module,
        "event_type": event_type, "title": title, "message": message, "dedupe_key": dedupe_key,
        "link": link, "severity": severity, "source_entity": source_entity,
        "source_record_id": source_record_id, "flow_id": flow_id, "run_id": run_id,
    })
