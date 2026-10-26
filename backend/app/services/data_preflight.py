"""Read-only data profiling and suggestion helpers for the import preflight."""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

from openai import OpenAI

MAX_PROFILE_ROWS = 2_000
PREVIEW_ROWS = 20


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _normalized(value: Any) -> str | None:
    if _empty(value):
        return None
    return str(value).strip().casefold()


def profile_table(adapter, table: str) -> dict[str, Any]:
    schema = adapter.inspect_schema()
    table_schema = next((item for item in schema.get("tables", []) if item.get("name") == table), None)
    if table_schema is None:
        raise ValueError(f"Table {table!r} does not exist in this source")
    total_rows = int(table_schema.get("row_count") or 0)
    columns = table_schema.get("columns", [])
    rows = adapter.fetch_rows(table, limit=max(1, min(total_rows, MAX_PROFILE_ROWS))) if total_rows else []
    sampled = total_rows > len(rows)
    column_profiles = []
    candidate_keys = []
    for column in columns:
        name = column["name"]
        values = [row.get(name) for row in rows]
        present = [value for value in values if not _empty(value)]
        normalized = [_normalized(value) for value in present]
        distinct = set(normalized)
        empty_count = len(values) - len(present)
        is_candidate = bool(values) and empty_count == 0 and len(distinct) == len(values)
        item = {
            "name": name,
            "type": column.get("type") or "unknown",
            "nullable": column.get("nullable"),
            "source_primary_key": bool(column.get("primary_key")),
            "sample_count": len(values),
            "empty_count": empty_count,
            "distinct_non_empty_count": len(distinct),
            "unique_non_empty": bool(present) and len(distinct) == len(present),
            "candidate_primary_key": is_candidate,
            "primary_key_check_scope": "sample" if sampled else "full",
            "sample_values": [str(value)[:100] for value in present[:3]],
            "whitespace_values": sum(1 for value in present if isinstance(value, str) and value != value.strip()),
        }
        column_profiles.append(item)
        if item["candidate_primary_key"]:
            candidate_keys.append(name)
    return {
        "table": table,
        "source_type": schema.get("source_type"),
        "total_rows": total_rows,
        "sampled_rows": len(rows),
        "sampled": sampled,
        "columns": column_profiles,
        "candidate_primary_keys": candidate_keys,
        "preview_rows": rows[:PREVIEW_ROWS],
        "_sample_rows": rows,
    }


def relation_candidates(selected_source_id: str, selected_table: str, selected_adapter, project_sources: list[dict[str, Any]], adapter_factory) -> list[dict[str, Any]]:
    selected_schema = selected_adapter.inspect_schema()
    selected_rows = profile_table(selected_adapter, selected_table)["_sample_rows"]
    selected_columns = [column["name"] for column in next(item for item in selected_schema["tables"] if item["name"] == selected_table).get("columns", [])]
    candidates = []
    for source in project_sources:
        try:
            adapter = selected_adapter if source["id"] == selected_source_id else adapter_factory(source)
            schema = selected_schema if source["id"] == selected_source_id else adapter.inspect_schema()
        except Exception:
            continue
        for target in schema.get("tables", []):
            table = target.get("name")
            if source["id"] == selected_source_id and table == selected_table:
                continue
            if not table:
                continue
            try:
                row_count = int(target.get("row_count") or 0)
                target_rows = adapter.fetch_rows(table, limit=max(1, min(row_count, MAX_PROFILE_ROWS))) if row_count else []
            except Exception:
                continue
            for source_column in selected_columns:
                source_values = {_normalized(row.get(source_column)) for row in selected_rows}
                source_values.discard(None)
                if not source_values:
                    continue
                for target_column_def in target.get("columns", []):
                    target_column = target_column_def["name"]
                    target_values = {_normalized(row.get(target_column)) for row in target_rows}
                    target_values.discard(None)
                    if not target_values:
                        continue
                    overlap = source_values & target_values
                    if not overlap:
                        continue
                    source_coverage = len(overlap) / len(source_values)
                    target_coverage = len(overlap) / len(target_values)
                    same_name = re.sub(r"[^a-z0-9]", "", source_column.casefold()) == re.sub(r"[^a-z0-9]", "", target_column.casefold())
                    if max(source_coverage, target_coverage) < 0.2 and not same_name:
                        continue
                    raw_target_values = [row.get(target_column) for row in target_rows if _normalized(row.get(target_column)) in overlap]
                    target_duplicate_ratio = 1 - (len(overlap) / max(1, len(raw_target_values)))
                    stable = f"{selected_source_id}:{selected_table}:{source_column}:{source['id']}:{table}:{target_column}"
                    candidate_id = hashlib.sha256(stable.encode()).hexdigest()[:16]
                    candidates.append({
                        "candidate_id": candidate_id,
                        "source_entity_hint": selected_table,
                        "source_column": source_column,
                        "target_source_id": source["id"],
                        "target_source_name": source.get("name"),
                        "target_table": table,
                        "target_column": target_column,
                        "matched_distinct_values": len(overlap),
                        "source_coverage": round(source_coverage, 3),
                        "target_coverage": round(target_coverage, 3),
                        "target_duplicate_ratio": round(target_duplicate_ratio, 3),
                        "sample_matches": sorted(overlap)[:5],
                    })
    candidates.sort(key=lambda item: (max(item["source_coverage"], item["target_coverage"]), item["matched_distinct_values"], item["source_column"] == item["target_column"]), reverse=True)
    return candidates[:30]


def _fallback_suggestions(profile: dict[str, Any], candidates: list[dict[str, Any]], note: str) -> dict[str, Any]:
    cleanup = []
    for column in profile["columns"]:
        if column["whitespace_values"]:
            cleanup.append({"operation": "trim_whitespace", "column": column["name"], "reason": f"抽樣發現 {column['whitespace_values']} 筆字串前後有空白。", "apply_by_default": False})
    entity_hint = "".join(part[:1].upper() + part[1:] for part in re.findall(r"[A-Za-z0-9]+", str(profile.get("table", "Record"))) or ["Record"])
    return {
        "summary": "已依資料品質統計產生初步建議。",
        "entity": {"name": entity_hint, "label": str(profile.get("table", entity_hint)), "reason": "依來源資料表名稱產生初步 Entity 名稱，請確認。"},
        "primary_key": {"column": profile["candidate_primary_keys"][0] if profile["candidate_primary_keys"] else None, "generate_platform_id": not bool(profile["candidate_primary_keys"]), "reason": "使用通過唯一性檢查的欄位。" if profile["candidate_primary_keys"] else "抽樣範圍內沒有可確認的非空唯一欄位；需評估平台識別碼及重新同步策略。", "confidence": "medium" if profile["candidate_primary_keys"] else "low"},
        "cleanup_suggestions": cleanup,
        "relation_suggestions": [{"candidate_id": item["candidate_id"], "reason": f"抽樣值有 {item['matched_distinct_values']} 個相同值，來源覆蓋率 {item['source_coverage']:.0%}。"} for item in candidates if item["source_coverage"] >= 0.8][:5],
        "model_note": note,
    }


def propose_import_plan(profile: dict[str, Any], candidates: list[dict[str, Any]], include_samples: bool = True, project_mappings: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], bool]:
    base_url, model_name = os.getenv("MY_MODEL_BASE_URL"), os.getenv("MY_MODEL_NAME")
    if not base_url or not model_name:
        return _fallback_suggestions(profile, candidates, "模型尚未設定，使用規則式初步建議。"), False
    safe_profile = {key: profile[key] for key in ("table", "source_type", "total_rows", "sampled_rows", "sampled", "columns", "candidate_primary_keys")}
    mapping_context = [{key: item.get(key) for key in ("entity", "label", "table", "primary_key")} for item in (project_mappings or [])]
    if not include_samples:
        safe_profile["columns"] = [{key: value for key, value in column.items() if key != "sample_values"} for column in safe_profile["columns"]]
        candidates = [{key: value for key, value in item.items() if key != "sample_matches"} for item in candidates]
    prompt = (
        "你是資料導入前的整理建議助手。只可根據提供的資料品質摘要和候選關係提出建議，不得改資料、編造欄位或把低匹配率說成確定關係。"
        "參考 PROJECT_MAPPINGS 中既有 Entity 命名及主鍵慣例，提出新的 Entity 名稱與標籤；不可重用既有 Entity 名稱，除非語意確實相同。Entity 名稱只能使用英文字母、數字與底線，且以英文字母開頭。"
        "JSON 必須包含 entity:{name,label,reason}，Entity 名稱應參照 PROJECT_MAPPINGS 中的 fields、primary_key 與命名方式。"
        "只輸出 JSON 物件，格式為 {summary:string, primary_key:{column:string|null, generate_platform_id:boolean, reason:string, confidence:'high'|'medium'|'low'}, cleanup_suggestions:[{operation:'trim_whitespace'|'blank_to_null',column:string,reason:string,apply_by_default:boolean}], relation_suggestions:[{candidate_id:string,reason:string}]}."
        "Primary key column 只能選 candidate_primary_keys 中的值；若沒有可用欄位，才可建議 generate_platform_id。關係只能引用 candidate_id。不要建議刪列或自行填補外鍵值。"
        + ("欄位 sample_values 是使用者選取資料的少量樣本，僅供分析。" if include_samples else "使用者未同意傳送樣本值；只能使用欄位名稱、統計摘要與匹配統計，不得猜測實際資料值。") + "\nPROFILE="
        + json.dumps(safe_profile, ensure_ascii=False, default=str)
        + "\nRELATION_CANDIDATES=" + json.dumps(candidates, ensure_ascii=False, default=str)
        + "\nPROJECT_MAPPINGS=" + json.dumps(mapping_context, ensure_ascii=False, default=str)
    )
    try:
        client = OpenAI(base_url=base_url, api_key=os.getenv("MY_MODEL_API_KEY", "not-needed"))
        response = client.chat.completions.create(model=model_name, messages=[{"role": "user", "content": prompt}])
        raw = response.choices[0].message.content or "{}"
        start, end = raw.find("{"), raw.rfind("}")
        suggestions = json.loads(raw[start:end + 1])
        key = suggestions.get("primary_key", {})
        if key.get("column") not in profile["candidate_primary_keys"]:
            key["column"] = None
        valid_candidates = {item["candidate_id"] for item in candidates}
        suggestions["relation_suggestions"] = [item for item in suggestions.get("relation_suggestions", []) if item.get("candidate_id") in valid_candidates]
        valid_columns = {item["name"] for item in profile["columns"]}
        operations = {"trim_whitespace", "blank_to_null"}
        suggestions["cleanup_suggestions"] = [item for item in suggestions.get("cleanup_suggestions", []) if item.get("column") in valid_columns and item.get("operation") in operations]
        suggestions["primary_key"].setdefault("generate_platform_id", not bool(suggestions["primary_key"].get("column")))
        suggestions.setdefault("summary", "AI 已依資料摘要提出建議。")
        entity = suggestions.get("entity") if isinstance(suggestions.get("entity"), dict) else {}
        entity_name = re.sub(r"[^A-Za-z0-9_]", "", str(entity.get("name", "")))
        if not entity_name or not entity_name[0].isalpha():
            entity_name = _fallback_suggestions(profile, candidates, "")["entity"]["name"]
        suggestions["entity"] = {"name": entity_name, "label": str(entity.get("label") or profile.get("table") or entity_name),
                                  "reason": str(entity.get("reason") or "參照專案既有 Mapping 慣例提出。")}
        return suggestions, True
    except Exception as error:
        fallback = _fallback_suggestions(profile, candidates, f"AI 建議服務暫時無法使用，已回退規則式建議：{error}")
        return fallback, False


def preview_transformations(rows: list[dict[str, Any]], transformations: list[dict[str, Any]], generate_platform_id: bool) -> list[dict[str, Any]]:
    result = []
    for index, source_row in enumerate(rows[:PREVIEW_ROWS], start=1):
        row = dict(source_row)
        for transformation in transformations:
            column, operation = transformation.get("column"), transformation.get("operation")
            if column not in row:
                raise ValueError(f"Preview transformation references unknown column {column!r}")
            value = row[column]
            if operation == "trim_whitespace" and isinstance(value, str):
                row[column] = value.strip()
            elif operation == "blank_to_null" and isinstance(value, str) and not value.strip():
                row[column] = None
            elif operation not in {"trim_whitespace", "blank_to_null"}:
                raise ValueError(f"Unsupported preview transformation {operation!r}")
        if generate_platform_id:
            row["_preview_platform_id"] = f"PREVIEW-{index:06d}"
        result.append(row)
    return result
