"""Short-lived, server-side state for adaptive federated query execution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from time import monotonic
from typing import Any


@dataclass
class AdaptiveQuerySession:
    project_id: str
    ttl_seconds: float = 60.0
    max_steps: int = 5
    max_rows: int = 5_000
    max_keys: int = 1_000
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: float = field(default_factory=monotonic)
    steps: list[dict[str, Any]] = field(default_factory=list)
    _plans: list[dict[str, Any]] = field(default_factory=list, repr=False)
    _outputs: dict[str, list[dict[str, Any]]] = field(default_factory=dict, repr=False)

    def ensure_active(self) -> None:
        if monotonic() - self.created_at > self.ttl_seconds:
            raise ValueError("Adaptive query session expired")

    def store_step(self, step: dict[str, Any], rows: list[dict[str, Any]]) -> None:
        self.ensure_active()
        if len(self.steps) >= self.max_steps:
            raise ValueError("Adaptive query session exceeded its step budget")
        if sum(len(value) for value in self._outputs.values()) + len(rows) > self.max_rows:
            raise ValueError("Adaptive query session exceeded its row budget")
        self.steps.append({"id": step["id"], "entity": step["entity"], "row_count": len(rows), "operation": step.get("operation", "records")})
        self._plans.append(step)
        self._outputs[step["id"]] = rows

    def store_aggregate_step(self, step: dict[str, Any], count: int) -> None:
        """Store only the aggregate summary; raw rows stay inside the source."""
        self.ensure_active()
        if len(self.steps) >= self.max_steps:
            raise ValueError("Adaptive query session exceeded its step budget")
        self.steps.append({"id": step["id"], "entity": step["entity"], "row_count": count, "operation": step["operation"]})
        self._plans.append(step)
        self._outputs[step["id"]] = []

    def handoff_keys(self, step_id: str, column: str) -> set[Any]:
        self.ensure_active()
        keys = {row.get(column) for row in self._outputs.get(step_id, []) if row.get(column) is not None}
        if len(keys) > self.max_keys:
            raise ValueError("Adaptive query session exceeded its key budget")
        return keys

    def summary(self, step_id: str, entity: str, next_relation_ids: list[str]) -> dict[str, Any]:
        step = next((item for item in self.steps if item["id"] == step_id), None)
        return {"session_id": self.id, "step_id": step_id, "entity": entity, "result_count": step["row_count"] if step else 0, "operation": step.get("operation", "records") if step else "records", "next_relation_ids": next_relation_ids}
