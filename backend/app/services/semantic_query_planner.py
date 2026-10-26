"""Validated, bounded execution of LLM-proposed adaptive query steps.

Plans name Mapping entities and properties only.  Raw tables, SQL, and arbitrary
join columns are deliberately absent from the public plan format.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.adapters.source_adapter import SourceAdapter
from app.semantic.mapper import SemanticMapper
from app.services.adaptive_query_session import AdaptiveQuerySession


@dataclass(frozen=True)
class QueryPlanPolicy:
    max_steps: int = 5
    max_rows_per_step: int = 1_000
    max_total_rows: int = 5_000
    max_duration_seconds: float = 15.0


class SemanticQueryPlanner:
    """Validates and executes a small, Mapping-constrained adaptive step history."""

    def __init__(self, mapper: SemanticMapper, sources: dict[str, SourceAdapter], mapping_relations: list[dict[str, Any]], policy: QueryPlanPolicy | None = None):
        self.mapper, self.sources, self.mapping_relations = mapper, sources, mapping_relations
        self.policy = policy or QueryPlanPolicy()

    @staticmethod
    def _table(mapping: dict[str, Any]) -> str:
        return mapping.get("ingestion", {}).get("source_table") or mapping.get("source", {}).get("table")

    @staticmethod
    def _matches(value: Any, operator: str, expected: Any) -> bool:
        if operator == "=": return value == expected
        if operator == "!=": return value != expected
        if operator == "IN": return isinstance(expected, list) and value in expected
        if operator == "LIKE": return str(expected).replace("%", "").lower() in str(value or "").lower()
        if value is None: return False
        return {">": value > expected, ">=": value >= expected, "<": value < expected, "<=": value <= expected}[operator]

    def _canonical_entity(self, entity: Any) -> Any:
        """Accept the exact decorated entity heading shown in the LLM schema."""
        mappings = getattr(self.mapper, "mappings", {})
        if not isinstance(entity, str) or entity in mappings:
            return entity
        for name, mapping in mappings.items():
            label = mapping.get("label", name)
            if entity in {f"{name}（{label}）", f"{name} ({label})"}:
                return name
        return entity

    def validate(self, plan: dict[str, Any]) -> list[dict[str, Any]]:
        steps = plan.get("steps")
        if not isinstance(steps, list) or not steps or len(steps) > self.policy.max_steps:
            raise ValueError(f"Plan must contain between 1 and {self.policy.max_steps} steps")
        ids: set[str] = set()
        validated = []
        for index, step in enumerate(steps):
            step_id, entity = step.get("id"), self._canonical_entity(step.get("entity"))
            if not isinstance(step_id, str) or not step_id or step_id in ids:
                raise ValueError("Every plan step needs a unique id")
            mapping = self.mapper.get_entity(entity)
            operation = step.get("operation", "records")
            if not isinstance(operation, str) or operation not in {"records", "count", "group_count"}:
                raise ValueError(f"Plan step {step_id} uses unsupported operation {operation!r}; use records, count, or group_count")
            if index and validated[-1]["operation"] in {"count", "group_count"}:
                raise ValueError("An aggregate operation must be the final plan step")
            if operation in {"count", "group_count"} and index != len(steps) - 1:
                raise ValueError("An aggregate operation must be the final plan step")
            fields = step.get("fields") or list(mapping.get("properties", {}))
            if not isinstance(fields, list) or not set(fields) <= set(mapping.get("properties", {})):
                raise ValueError(f"Plan step {step_id} projects an unknown Mapping property")
            filters = step.get("filters", [])
            if not isinstance(filters, list):
                raise ValueError(f"Plan step {step_id} filters must be a list")
            property_names = set(mapping.get("properties", {}))
            allowed_operators = {"=", "!=", "IN", "LIKE", ">", ">=", "<", "<="}
            normalized_filters = []
            for filter_index, item in enumerate(filters, start=1):
                if not isinstance(item, dict):
                    raise ValueError(f"Plan step {step_id} filter {filter_index} must be an object with field, operator, and value")
                field = item.get("field")
                if not isinstance(field, str) or field not in property_names:
                    allowed = ", ".join(sorted(property_names)) or "(none)"
                    raise ValueError(f"Plan step {step_id} filter {filter_index} uses unknown property {field!r}; use Mapping property names (not database column names). Allowed properties: {allowed}")
                operator = item.get("operator", "=")
                if isinstance(operator, str):
                    operator = operator.upper()
                if not isinstance(operator, str) or operator not in allowed_operators:
                    allowed = ", ".join(sorted(allowed_operators))
                    raise ValueError(f"Plan step {step_id} filter {filter_index} uses unsupported operator {operator!r}; allowed operators: {allowed}")
                normalized_filters.append({**item, "operator": operator})
            filters = normalized_filters
            limit = step.get("limit", self.policy.max_rows_per_step)
            if operation == "records" and (not isinstance(limit, int) or not 0 < limit <= self.policy.max_rows_per_step):
                raise ValueError(f"Plan step {step_id} has an invalid limit")
            input_spec = step.get("input")
            rule = None
            if operation == "group_count" and not input_spec:
                raise ValueError("A group_count operation requires a Mapping relation handoff")
            if index == 0 and input_spec:
                raise ValueError("The first plan step cannot have an input handoff")
            if index and not input_spec:
                raise ValueError("Every later plan step requires a Mapping relation handoff")
            if input_spec:
                from_step = input_spec.get("from_step")
                relation_id = input_spec.get("relation_id")
                if from_step not in ids:
                    raise ValueError("Plan inputs must refer to an earlier step")
                rule = next((candidate for candidate in self.mapping_relations if candidate["id"] == relation_id), None)
                if not rule:
                    raise ValueError("Plan input must use a Mapping relation for its destination entity")
                previous = next(candidate for candidate in validated if candidate["id"] == from_step)
                if operation == "group_count" and previous["operation"] != "records":
                    raise ValueError("A group_count operation must hand off from a records step")
                if rule["source_entity"] == entity and rule["target_entity"] == previous["entity"]:
                    pass
                elif rule["target_entity"] == entity and rule["source_entity"] == previous["entity"]:
                    # Allow reverse traversal so one result can hand off to
                    # every related record sharing the opposite-side key.
                    rule = {**rule, "source_column": rule["target_column"], "target_column": rule["source_column"]}
                else:
                    raise ValueError("Relation rule does not connect the handoff entities")
            ids.add(step_id)
            validated.append({"id": step_id, "entity": entity, "operation": operation, "fields": fields, "filters": filters, "limit": limit, "input": input_spec, "rule": rule})
        return validated

    def execute_adaptive_step(self, session: AdaptiveQuerySession, proposed: dict[str, Any]) -> dict[str, Any]:
        """Execute only ``proposed``; earlier handoffs remain server-side in session."""
        session.ensure_active()
        step = self.validate({"steps": [*session._plans, proposed]})[-1]
        mapping = self.mapper.get_entity(step["entity"])
        columns_by_field = {name: item["column"] for name, item in mapping.get("properties", {}).items()}
        columns = {columns_by_field[field] for field in step["fields"]}
        columns.update(columns_by_field[item["field"]] for item in step["filters"])
        key_column = keys = None
        if step["rule"]:
            rule = step["rule"]
            key_column = rule["source_column"]; columns.add(key_column)
            keys = session.handoff_keys(step["input"]["from_step"], rule["target_column"])
        primary = mapping.get("ingestion", {}).get("primary_key", "id")
        if step["operation"] == "group_count":
            rule = step["rule"]
            previous_step = next(item for item in session._plans if item["id"] == step["input"]["from_step"])
            previous_mapping = self.mapper.get_entity(previous_step["entity"])
            previous_columns = {name: prop["column"] for name, prop in previous_mapping.get("properties", {}).items()}
            previous_rows = session._outputs.get(previous_step["id"], [])
            counts = self.sources[step["entity"]].group_count_rows(
                self._table(mapping), primary_key=primary, group_column=rule["source_column"],
                keys=keys or set(),
                filters=[{**item, "column": columns_by_field[item["field"]]} for item in step["filters"]],
            )
            data = []
            for row in previous_rows:
                output = {field: row.get(previous_columns[field]) for field in previous_step["fields"]}
                output["related_count"] = counts.get(row.get(rule["target_column"]), 0)
                data.append(output)
            session.store_aggregate_step(step, len(data))
            return {
                "data": data, "count": len(data),
                "aggregation": {"operation": "group_count", "value": len(data), "exact": True, "total_related_count": sum(counts.values())},
                "lineage": {"planner": "adaptive", "session": session.summary(step["id"], step["entity"], [])},
            }
        if step["operation"] == "count":
            count_filters = [{**item, "column": columns_by_field[item["field"]]} for item in step["filters"]]
            count = self.sources[step["entity"]].count_rows(
                self._table(mapping), primary_key=primary, filters=count_filters,
                key_column=key_column, keys=keys,
            )
            session.store_aggregate_step(step, count)
            next_relations = [relation["id"] for relation in self.mapping_relations if step["entity"] in {relation["source_entity"], relation["target_entity"]}]
            return {
                "data": [], "count": count,
                "aggregation": {"operation": "row_count", "value": count, "exact": True},
                "lineage": {"planner": "adaptive", "session": session.summary(step["id"], step["entity"], next_relations)},
            }
        # Preserve approved handoff keys even when omitted from displayed fields.
        for relation in self.mapping_relations:
            if relation["source_entity"] == step["entity"]:
                columns.add(relation["source_column"])
            if relation["target_entity"] == step["entity"]:
                columns.add(relation["target_column"])
        columns.add(primary)
        rows = self.sources[step["entity"]].fetch_rows(self._table(mapping), columns=columns, key_column=key_column, keys=keys, limit=step["limit"])
        rows = [row for row in rows if all(self._matches(row.get(columns_by_field[item["field"]]), item.get("operator", "="), item.get("value")) for item in step["filters"])]
        session.store_step(step, rows)
        data = [{field: row.get(columns_by_field[field]) for field in step["fields"]} for row in rows]
        next_relations = [relation["id"] for relation in self.mapping_relations if step["entity"] in {relation["source_entity"], relation["target_entity"]}]
        return {"data": data, "count": len(data), "lineage": {"planner": "adaptive", "session": session.summary(step["id"], step["entity"], next_relations)}}
