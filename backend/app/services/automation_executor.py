"""Bounded, declarative executor for project automation flows."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import operator
import os
import socket
import ssl
import time
import uuid
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from app.api.query import get_mapper, get_projection_service
from app.repositories.platform_state import PlatformStateRepository
from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.services import automation_google
from app.services.notification_service import publish_notification

state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
MAX_FLOW_ROWS = 500
MAX_SOURCE_READ = 5000
MAX_EXTERNAL_ACTIONS = 20


def _public_rows(project_id: str, entity_id: str, limit: int, filters: list[dict] | None = None) -> list[dict[str, Any]]:
    mapper = get_mapper(project_id)
    if entity_id not in mapper.mappings:
        raise ValueError(f"Unknown graph Entity: {entity_id}")
    mapping = mapper.get_entity(entity_id)
    table = mapping.get("ingestion", {}).get("source_table") or mapping.get("source", {}).get("table")
    primary_key = mapping.get("ingestion", {}).get("primary_key", "id")
    if not table:
        raise ValueError(f"{entity_id} has no mapped source table")
    columns = {primary_key}
    column_to_property = {}
    for prop_name, definition in mapping.get("properties", {}).items():
        column = definition.get("column", prop_name) if isinstance(definition, dict) else prop_name
        if column:
            columns.add(column)
            column_to_property[column] = prop_name
    source = get_projection_service(project_id).source_for_entity(entity_id)
    rows = source.fetch_rows(table, columns=columns, limit=min(MAX_SOURCE_READ, max(limit, 1)))
    result = []
    for row in rows:
        if row.get(primary_key) is None:
            continue
        record = {column_to_property.get(column, column): value for column, value in row.items()}
        record["_entity_id"] = entity_id
        record["_record_id"] = row[primary_key]
        if all(_matches(record.get(item["field"]), item.get("operator", "equals"), item.get("value")) for item in (filters or [])):
            result.append(record)
        if len(result) >= limit:
            break
    return result


def _matches(actual: Any, op: str, expected: Any) -> bool:
    if op in {"is_empty", "is empty"}:
        return actual in (None, "")
    if op in {"is_not_empty", "is not empty"}:
        return actual not in (None, "")
    if op in {"contains", "contains"}:
        return str(expected or "").casefold() in str(actual or "").casefold()
    funcs = {"equals": operator.eq, "=": operator.eq, "not_equals": operator.ne, "!=": operator.ne,
             "greater_than": operator.gt, ">": operator.gt, "less_than": operator.lt, "<": operator.lt,
             ">=": operator.ge, "< =": operator.le, "<=": operator.le}
    if op not in funcs:
        raise ValueError(f"Unsupported condition operator: {op}")
    try:
        if isinstance(actual, (int, float, Decimal)) and not isinstance(actual, bool):
            actual = Decimal(str(actual))
            expected = Decimal(str(expected))
        return funcs[op](actual, expected)
    except (TypeError, InvalidOperation, ValueError):
        return funcs[op](str(actual), str(expected))


def _matches_row(row: dict[str, Any], config: dict) -> bool:
    return _matches(row.get(config.get("property_id")), config.get("operator", "equals"), config.get("value"))


def _topological(nodes: list[dict], edges: list[dict]) -> list[dict]:
    by_id = {node["id"]: node for node in nodes}
    indegree = {node_id: 0 for node_id in by_id}
    for edge in edges:
        if edge.get("source") not in by_id or edge.get("target") not in by_id:
            raise ValueError("Flow contains a connection to a missing node")
        indegree[edge["target"]] += 1
    ready = [node["id"] for node in nodes if indegree[node["id"]] == 0]
    order = []
    while ready:
        node_id = ready.pop(0)
        order.append(by_id[node_id])
        for edge in edges:
            if edge["source"] == node_id:
                indegree[edge["target"]] -= 1
                if indegree[edge["target"]] == 0:
                    ready.append(edge["target"])
    if len(order) != len(nodes):
        raise ValueError("Flow connections must not contain a cycle")
    return order


def _format_template(template: str, record: dict[str, Any]) -> str:
    class Safe(dict):
        def __missing__(self, key):
            return ""
    return template.format_map(Safe({key: str(value) for key, value in record.items()}))[:4000]


def _calendar_datetime(value: str, timezone_name: str) -> str:
    if not value:
        raise ValueError("Google Calendar event needs start and end times")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
    return parsed.isoformat()


def _send_webhook(url: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    parsed = urlsplit(url)
    allowed_hosts = {host.strip().lower() for host in os.getenv("SOGAVKG_WEBHOOK_ALLOWED_HOSTS", "").split(",") if host.strip()}
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Webhook action requires an HTTPS URL on port 443 without embedded credentials")
    if parsed.hostname.lower() not in allowed_hosts:
        raise ValueError("Webhook host is not in SOGAVKG_WEBHOOK_ALLOWED_HOSTS")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)}
    except OSError as error:
        raise ValueError("Webhook host could not be resolved") from error
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Webhook host resolves to a non-public network address")

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *_args, **_kwargs):
            return None

    data = json.dumps({"records": [{key: value for key, value in row.items() if not key.startswith("_")} for row in records[:MAX_FLOW_ROWS]]}, default=str).encode()
    if len(data) > 1_000_000:
        raise ValueError("Webhook Action payload exceeds 1 MB")
    request = Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "SogaVKG-Automation/1.0"}, method="POST")
    opener = build_opener(NoRedirect, HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(request, timeout=10) as response:
            return {"status": response.status, "response": response.read(4096).decode(errors="replace")}
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise RuntimeError(f"Webhook request failed: {str(error)[:300]}") from error


def execute_flow(project_id: str, flow: dict, *, user_id: str, trigger_type: str = "manual", trigger_input: dict | None = None, resume_context: dict | None = None) -> dict[str, Any]:
    definition = flow.get("definition", {})
    nodes = definition.get("nodes", [])
    edges = definition.get("edges", [])
    order = _topological(nodes, edges)
    by_id = {node["id"]: node for node in nodes}
    outputs: dict[str, dict[str, Any]] = dict((resume_context or {}).get("outputs", {}))
    steps = list((resume_context or {}).get("steps", []))
    resume_after = (resume_context or {}).get("approval_node_id")
    resumed = not bool(resume_after)

    for node in order:
        if not resumed:
            if node["id"] == resume_after:
                outputs[node["id"]] = {"all": resume_context.get("records", [])}
                resumed = True
            continue
        kind = node.get("data", {}).get("nodeType", node.get("type"))
        config = node.get("data", {}).get("config", {}) or {}
        incoming = [edge for edge in edges if edge["target"] == node["id"]]
        input_rows = []
        for edge in incoming:
            parent = outputs.get(edge["source"], {})
            handle = edge.get("sourceHandle")
            input_rows.extend(parent.get(handle, parent.get("all", [])))
        if kind in {"manual_trigger", "schedule_trigger", "webhook_trigger", "data_change_trigger"}:
            input_data = trigger_input or {}
            per_trigger = input_data.get("trigger_records", {}).get(node["id"])
            result = (per_trigger if per_trigger is not None else input_data.get("records", [])) if not incoming else input_rows
            node_output = {"all": result}
        elif kind == "entity_query":
            entity = config.get("entity_id") or config.get("entity")
            node_output = {"all": _public_rows(project_id, entity, min(MAX_FLOW_ROWS, max(1, int(config.get("limit", 100)))))}
        elif kind == "filter":
            matched = [row for row in input_rows if _matches_row(row, config)]
            node_output = {"all": matched}
        elif kind == "select_fields":
            fields = config.get("fields", [])
            if isinstance(fields, str):
                fields = [item.strip() for item in fields.split(",") if item.strip()]
            node_output = {"all": [{**{key: value for key, value in row.items() if key.startswith("_")}, **{key: row[key] for key in fields if key in row}} for row in input_rows]}
        elif kind == "transform_field":
            field, output_field = config.get("field"), config.get("output_field") or config.get("field")
            operation_name = config.get("operation", "trim")
            transformed = []
            for row in input_rows:
                item = dict(row)
                value = item.get(field)
                if isinstance(value, str) and operation_name == "trim": value = value.strip()
                elif isinstance(value, str) and operation_name == "lowercase": value = value.lower()
                elif isinstance(value, str) and operation_name == "uppercase": value = value.upper()
                elif operation_name == "to_text" and value is not None: value = str(value)
                elif operation_name == "to_number":
                    try: value = float(str(value).replace(",", "")) if value not in (None, "") else None
                    except (TypeError, ValueError): value = None
                elif operation_name == "empty_to_null" and isinstance(value, str) and not value.strip(): value = None
                item[output_field] = value
                transformed.append(item)
            node_output = {"all": transformed}
        elif kind == "calculate_field":
            field_a, field_b = config.get("field_a"), config.get("field_b")
            output_field, operation_name = config.get("output_field", "calculated"), config.get("operation", "add")
            calculated = []
            for row in input_rows:
                item = dict(row)
                try:
                    if operation_name == "concat":
                        value = f"{row.get(field_a) or ''}{config.get('separator', '')}{row.get(field_b) or ''}"
                    else:
                        left, right = float(row[field_a]), float(row[field_b])
                        value = {"add": lambda: left + right, "subtract": lambda: left - right,
                                 "multiply": lambda: left * right, "divide": lambda: left / right if right else None}[operation_name]()
                except (KeyError, TypeError, ValueError, ZeroDivisionError): value = None
                item[output_field] = value
                calculated.append(item)
            node_output = {"all": calculated}
        elif kind == "aggregate":
            group_fields = config.get("group_by", [])
            if isinstance(group_fields, str): group_fields = [item.strip() for item in group_fields.split(",") if item.strip()]
            operation_name, value_field = config.get("operation", "count"), config.get("field", "")
            output_field = config.get("output_field") or ("count" if operation_name == "count" else f"{operation_name}_{value_field}")
            groups = {}
            for row in input_rows:
                key = tuple(row.get(field) for field in group_fields)
                groups.setdefault(key, []).append(row)
            aggregated = []
            for key, records in groups.items():
                values = [row.get(value_field) for row in records if row.get(value_field) is not None]
                try: numbers = [float(value) for value in values]
                except (TypeError, ValueError): numbers = []
                if operation_name == "count": value = len(records)
                elif operation_name == "sum": value = sum(numbers)
                elif operation_name == "average": value = sum(numbers) / len(numbers) if numbers else None
                elif operation_name == "minimum": value = min(numbers) if numbers else None
                else: value = max(numbers) if numbers else None
                aggregated.append({**dict(zip(group_fields, key)), output_field: value})
            node_output = {"all": aggregated, "group_count": len(aggregated)}
        elif kind == "sort_limit":
            field, direction = config.get("field"), config.get("direction", "ascending")
            def sort_key(row):
                value = row.get(field)
                if value is None: return (1, 0, "")
                try: return (0, 0, float(value))
                except (TypeError, ValueError): return (0, 1, str(value).casefold())
            has_values = [row for row in input_rows if row.get(field) is not None]
            empty_values = [row for row in input_rows if row.get(field) is None]
            sorted_rows = sorted(has_values, key=sort_key, reverse=direction == "descending") + empty_values
            limit = max(1, min(MAX_FLOW_ROWS, int(config.get("limit", 20))))
            node_output = {"all": sorted_rows[:limit]}
        elif kind == "deduplicate":
            keys = config.get("fields", [])
            if isinstance(keys, str): keys = [item.strip() for item in keys.split(",") if item.strip()]
            seen, unique = set(), []
            for row in input_rows:
                key = tuple(json.dumps(row.get(field), sort_keys=True, default=str) for field in keys) if keys else (json.dumps({k: v for k, v in row.items() if not k.startswith("_")}, sort_keys=True, default=str),)
                if key not in seen:
                    seen.add(key); unique.append(row)
            node_output = {"all": unique, "removed": len(input_rows) - len(unique)}
        elif kind == "batch":
            batch_size = max(1, min(MAX_FLOW_ROWS, int(config.get("batch_size", 50))))
            batches = [input_rows[index:index + batch_size] for index in range(0, len(input_rows), batch_size)]
            node_output = {"all": [row for batch in batches for row in batch], "batch_count": len(batches), "batch_size": batch_size}
        elif kind == "validate_rows":
            required = config.get("required_fields", [])
            if isinstance(required, str): required = [item.strip() for item in required.split(",") if item.strip()]
            valid, invalid = [], []
            for row in input_rows:
                missing = [field for field in required if row.get(field) in (None, "")]
                if missing: invalid.append({**row, "flow_errors": [f"缺少欄位：{field}" for field in missing]})
                else: valid.append(row)
            node_output = {"all": input_rows, "valid": valid, "invalid": invalid}
        elif kind == "condition":
            field = config.get("field") or config.get("property_id")
            yes = [row for row in input_rows if _matches(row.get(field), config.get("operator", "equals"), config.get("value"))]
            node_output = {"all": yes, "true": yes, "false": [row for row in input_rows if row not in yes]}
        elif kind == "merge":
            unique = {}
            for row in input_rows:
                key = (row.get("_entity_id"), str(row.get("_record_id")), json.dumps(row, sort_keys=True, default=str))
                unique[key] = row
            node_output = {"all": list(unique.values())[:MAX_FLOW_ROWS]}
        elif kind == "relation":
            source_entity = config.get("entity_id") or config.get("entity")
            relation_id = config.get("relation_id")
            projection = get_projection_service(project_id)
            mapping = get_mapper(project_id).get_entity(source_entity)
            primary_key = mapping.get("ingestion", {}).get("primary_key", "id")
            relation = mapping.get("relations", {}).get(relation_id, {})
            target_entity = relation.get("target", {}).get("entity")
            related = []
            for row in input_rows[:100]:
                source_id = row.get("_record_id", row.get(primary_key))
                if source_id is None:
                    continue
                found = projection.neighbors(source_entity, str(source_id), limit=20)
                for node_record in found["nodes"]:
                    if node_record.get("entity") == target_entity:
                        target_mapping = get_mapper(project_id).get_entity(target_entity)
                        target_props = target_mapping.get("properties", {})
                        mapped = {key: node_record.get("properties", {}).get(value.get("column", key)) for key, value in target_props.items()}
                        mapped.update({"_entity_id": target_entity, "_record_id": node_record.get("source_id")})
                        if row.get("_change_token"):
                            mapped["_change_token"] = row["_change_token"]
                        related.append(mapped)
                        if len(related) >= MAX_FLOW_ROWS:
                            break
            node_output = {"all": related[:MAX_FLOW_ROWS]}
        elif kind == "notification":
            created, deduplicated = 0, 0
            for index, row in enumerate(input_rows[:MAX_FLOW_ROWS]):
                entity, record_id = row.get("_entity_id"), row.get("_record_id")
                dedupe = f"{flow['id']}:{node['id']}:{entity or ''}:{record_id if record_id is not None else index}"
                if trigger_type == "data_change" and row.get("_change_token"):
                    dedupe += f":change:{row['_change_token']}"
                saved = publish_notification(
                    project_id=project_id, source_module="automation", event_type="flow_reminder",
                    flow_id=flow["id"], run_id=trigger_input.get("run_id") if trigger_input else "",
                    dedupe_key=dedupe, title=_format_template(config.get("subject", "Flow 提醒"), row),
                    message=_format_template(config.get("message", "符合 Flow 條件的資料"), row),
                    source_entity=entity, source_record_id=record_id,
                    link=f"/automation?project_id={project_id}",
                )
                created += int(saved is not None)
                deduplicated += int(saved is None)
            node_output = {"all": input_rows, "created": created, "deduplicated": deduplicated}
        elif kind == "gmail_send":
            sent = []
            recipients = input_rows[:MAX_FLOW_ROWS] or [{}]
            if len(recipients) > MAX_EXTERNAL_ACTIONS:
                raise ValueError(f"Gmail node is limited to {MAX_EXTERNAL_ACTIONS} emails per run")
            for row in recipients:
                result = automation_google.gmail_send(
                    project_id, user_id,
                    to=_format_template(config.get("to", ""), row),
                    subject=_format_template(config.get("subject", ""), row),
                    body=_format_template(config.get("body", ""), row),
                )
                sent.append({"message_id": result.get("id"), "thread_id": result.get("threadId"), "to": _format_template(config.get("to", ""), row)})
            node_output = {"all": input_rows, "sent": sent}
        elif kind == "google_sheets_read":
            rows = automation_google.sheets_read(project_id, user_id, config.get("spreadsheet_id", ""), config.get("range", ""))
            node_output = {"all": rows[:MAX_FLOW_ROWS]}
        elif kind == "google_calendar_event":
            items = input_rows[:MAX_FLOW_ROWS] or [{}]
            if len(items) > MAX_EXTERNAL_ACTIONS:
                raise ValueError(f"Google Calendar node is limited to {MAX_EXTERNAL_ACTIONS} events per run")
            events = []
            for row in items:
                timezone_name = config.get("timezone", "Asia/Taipei")
                event = {
                    "summary": _format_template(config.get("summary", ""), row),
                    "description": _format_template(config.get("description", ""), row),
                    "start": {"dateTime": _calendar_datetime(_format_template(config.get("start", ""), row), timezone_name), "timeZone": timezone_name},
                    "end": {"dateTime": _calendar_datetime(_format_template(config.get("end", ""), row), timezone_name), "timeZone": timezone_name},
                }
                events.append(automation_google.calendar_create_event(project_id, user_id, {**event, "calendar_id": config.get("calendar_id", "primary")}))
            node_output = {"all": input_rows, "events": [{"id": event.get("id"), "htmlLink": event.get("htmlLink")} for event in events]}
        elif kind == "webhook_action":
            response = _send_webhook(config.get("url", ""), input_rows)
            node_output = {"all": input_rows, "webhook": response}
        elif kind == "delay":
            seconds = max(0, min(30, int(config.get("seconds", 1))))
            time.sleep(seconds)
            node_output = {"all": input_rows, "waited_seconds": seconds}
        elif kind == "approval":
            approval_id = str(uuid.uuid4())
            steps.append({"node_id": node["id"], "type": kind, "status": "waiting_approval", "record_count": len(input_rows)})
            state.create_automation_approval({
                "id": approval_id, "project_id": project_id, "flow_id": flow["id"],
                "run_id": (trigger_input or {}).get("run_id", ""), "node_id": node["id"],
                "payload": {"approval_node_id": node["id"], "records": input_rows, "outputs": outputs, "steps": steps},
            })
            return {"awaiting_approval": True, "approval_id": approval_id, "steps": steps, "record_count": len(input_rows), "preview": [{key: value for key, value in row.items() if not key.startswith("_")} for row in input_rows[:20]]}
        elif kind in {"webhook_trigger", "schedule_trigger", "data_change_trigger"}:
            raise ValueError(f"{kind} 節點需要對應的 Connector 或背景 Worker，目前不能執行")
        else:
            raise ValueError(f"Unsupported Flow node: {kind}")
        outputs[node["id"]] = node_output
        summary = {"node_id": node["id"], "type": kind, "status": "completed", "record_count": len(node_output.get("all", []))}
        if "created" in node_output: summary["created"] = node_output["created"]
        if "deduplicated" in node_output: summary["deduplicated"] = node_output["deduplicated"]
        if "sent" in node_output:
            summary["sent"] = len(node_output["sent"])
            summary["action_results"] = [{"message_id": item.get("message_id")} for item in node_output["sent"][:5]]
        if "events" in node_output:
            summary["events"] = len(node_output["events"])
            summary["action_results"] = node_output["events"][:5]
        if "webhook" in node_output: summary["http_status"] = node_output["webhook"].get("status")
        if "waited_seconds" in node_output: summary["waited_seconds"] = node_output["waited_seconds"]
        for metric in ("group_count", "removed", "batch_count"):
            if metric in node_output: summary[metric] = node_output[metric]
        if "invalid" in node_output: summary["invalid_count"] = len(node_output["invalid"])
        steps.append(summary)

    terminal = [node for node in nodes if not any(edge["source"] == node["id"] for edge in edges)]
    final_rows = [row for node in terminal for row in outputs.get(node["id"], {}).get("all", [])]
    preview = [{key: value for key, value in row.items() if not key.startswith("_")} for row in final_rows[:50]]
    return {"steps": steps, "record_count": len(final_rows), "preview": preview,
            "notifications_created": sum(step.get("created", 0) for step in steps),
            "notifications_deduplicated": sum(step.get("deduplicated", 0) for step in steps)}
