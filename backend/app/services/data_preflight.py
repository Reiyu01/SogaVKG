"""Read-only data profiling and suggestion helpers for the import preflight."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from typing import Any

from openai import OpenAI

MAX_PROFILE_ROWS = 10
MAX_RELATION_SAMPLE_ROWS = 20
PREVIEW_ROWS = 20


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _normalized(value: Any) -> str | None:
    if _empty(value):
        return None
    return str(value).strip().casefold()


def _sample_type(values: list[Any]) -> str:
    present = [value for value in values if not _empty(value)]
    if not present:
        return "unknown"
    if all(isinstance(value, bool) for value in present):
        return "boolean"
    if all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in present):
        return "number"
    return "string"


def profile_table(adapter, table: str) -> dict[str, Any]:
    if getattr(adapter, "source_type", "") == "google_sheets":
        column_order = getattr(adapter, "table_column_order", None)
        headers = column_order(table) if column_order else sorted(adapter.table_columns(table))
        if not headers:
            raise ValueError(f"Table {table!r} does not have readable columns")
        rows = adapter.query_rows(table, columns=set(headers), limit=MAX_PROFILE_ROWS)
        columns = [{"name": name, "type": "unknown", "nullable": True, "primary_key": False} for name in headers]
        total_rows = None
        schema_source_type = "google_sheets"
    else:
        schema = adapter.inspect_schema()
        table_schema = next((item for item in schema.get("tables", []) if item.get("name") == table), None)
        if table_schema is None:
            raise ValueError(f"Table {table!r} does not exist in this source")
        total_rows = int(table_schema.get("row_count") or 0)
        columns = table_schema.get("columns", [])
        rows = adapter.query_rows(table, columns={item["name"] for item in columns}, limit=max(1, min(total_rows, MAX_PROFILE_ROWS))) if total_rows else []
        schema_source_type = schema.get("source_type")
    sampled = total_rows is None or total_rows > len(rows)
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
            "type": column.get("type") if column.get("type") != "unknown" else _sample_type(values),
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
    declared_keys = [column["name"] for column in columns if column.get("primary_key")]
    usable_key = None
    key_reason = "資料表沒有宣告可用的單欄主鍵。"
    if len(declared_keys) == 1:
        candidate = declared_keys[0]
        try:
            duplicates = adapter.duplicate_keys(table, candidate)
        except Exception:
            duplicates = {"duplicate_key_count": 1}
        candidate_profile = next(item for item in column_profiles if item["name"] == candidate)
        if not duplicates.get("duplicate_key_count") and not candidate_profile["empty_count"]:
            usable_key = candidate
            key_reason = f"來源已將「{candidate}」設為主鍵；未發現重複值，樣本也沒有空值，建議沿用。"
        else:
            key_reason = f"來源宣告的主鍵「{candidate}」有重複值或樣本空值，需先檢查來源資料。"
    elif len(declared_keys) > 1:
        key_reason = f"來源宣告了複合主鍵（{', '.join(declared_keys)}）；目前 Mapping 使用單一識別欄位，建議新增專屬 ID。"
    if usable_key is None and not declared_keys and getattr(adapter, "source_type", "") in {"google_sheets", "uploaded_file", "prepared_dataset"}:
        # Spreadsheets and uploaded files have no database PK metadata. Recognize
        # an existing stable ID column only when its values are unique across
        # the complete table, rather than trusting a small sample.
        id_like = [column["name"] for column in columns if re.search(r"(^id$|(?:^|[_\s-])id$|uuid|record[_\s-]?id)", column["name"], re.IGNORECASE)]
        for candidate in id_like:
            try:
                values = adapter.values(table, candidate)
                duplicates = adapter.duplicate_keys(table, candidate)
            except Exception:
                continue
            complete_count = total_rows or duplicates.get("total_rows")
            if complete_count and len(values) == complete_count and not duplicates.get("missing_key_rows") and not duplicates.get("duplicate_key_count"):
                usable_key = candidate
                total_rows = complete_count
                key_reason = f"「{candidate}」在完整資料表中每列都有不同值，建議沿用並在 Mapping 設為主鍵。"
                break
    primary_key_assessment = {
        "status": "usable" if usable_key else "needs_new_key",
        "column": usable_key,
        "declared_columns": declared_keys,
        "reason": key_reason,
        "check_scope": "full" if usable_key and not declared_keys else "schema_and_sample",
    }
    sampled = total_rows is None or total_rows > len(rows)
    return {
        "table": table,
        "source_type": schema_source_type,
        "total_rows": total_rows,
        "sampled_rows": len(rows),
        "sampled": sampled,
        "columns": column_profiles,
        "candidate_primary_keys": candidate_keys,
        "primary_key_assessment": primary_key_assessment,
        "preview_rows": rows[:PREVIEW_ROWS],
        "_sample_rows": rows,
    }


def relation_candidates(selected_source_id: str, selected_table: str, selected_adapter, project_sources: list[dict[str, Any]], adapter_factory) -> list[dict[str, Any]]:
    selected_schema = selected_adapter.inspect_schema()
    selected_table_schema = next(item for item in selected_schema["tables"] if item["name"] == selected_table)
    selected_row_count = int(selected_table_schema.get("row_count") or 0)
    selected_rows = selected_adapter.fetch_rows(selected_table, limit=min(selected_row_count, MAX_RELATION_SAMPLE_ROWS)) if selected_row_count else []
    selected_columns = [column["name"] for column in selected_table_schema.get("columns", [])]
    source_counts_by_column = {
        column: Counter(value for row in selected_rows if (value := _normalized(row.get(column))) is not None)
        for column in selected_columns
    }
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
                target_rows = adapter.fetch_rows(table, limit=min(row_count, MAX_RELATION_SAMPLE_ROWS)) if row_count else []
            except Exception:
                continue
            target_counts_by_column = {
                column["name"]: Counter(value for row in target_rows if (value := _normalized(row.get(column["name"]))) is not None)
                for column in target.get("columns", [])
            }
            for source_column in selected_columns:
                source_counts = source_counts_by_column[source_column]
                source_values = set(source_counts)
                if not source_values:
                    continue
                for target_column_def in target.get("columns", []):
                    target_column = target_column_def["name"]
                    target_counts = target_counts_by_column[target_column]
                    target_values = set(target_counts)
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
                    source_duplicate_keys = sum(count > 1 for count in source_counts.values())
                    target_duplicate_keys = sum(count > 1 for count in target_counts.values())
                    target_non_empty_rows = sum(target_counts.values())
                    target_duplicate_ratio = (target_non_empty_rows - len(target_values)) / target_non_empty_rows if target_non_empty_rows else 0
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
                        "target_column_is_primary_key": bool(target_column_def.get("primary_key")),
                        "matched_distinct_values": len(overlap),
                        "source_coverage": round(source_coverage, 3),
                        "target_coverage": round(target_coverage, 3),
                        "source_duplicate_key_count": source_duplicate_keys,
                        "target_duplicate_key_count": target_duplicate_keys,
                        "target_duplicate_ratio": round(target_duplicate_ratio, 3),
                        "source_sample_rows": len(selected_rows),
                        "target_sample_rows": len(target_rows),
                        "source_total_rows": selected_row_count,
                        "target_total_rows": row_count,
                        "analysis_scope": "full" if len(selected_rows) == selected_row_count and len(target_rows) == row_count else "sample",
                        "sample_matches": sorted(overlap)[:5],
                    })
    candidates.sort(key=lambda item: (max(item["source_coverage"], item["target_coverage"]), item["matched_distinct_values"], item["source_column"] == item["target_column"]), reverse=True)
    return candidates[:30]


def relation_candidates_for_batch(profiles: list[dict[str, Any]], targets: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Compare explicitly selected tables with one another and mapped targets."""
    results: dict[str, list[dict[str, Any]]] = {item["ref"]: [] for item in profiles}
    for source in profiles:
        source_columns = [item["name"] for item in source["columns"]]
        source_counts = {
            name: Counter(value for row in source["_sample_rows"] if (value := _normalized(row.get(name))) is not None)
            for name in source_columns
        }
        for target in targets:
            if (source["source_id"], source["table"]) == (target["source_id"], target["table"]):
                continue
            target_counts = {
                name: Counter(value for row in target["rows"] if (value := _normalized(row.get(name))) is not None)
                for name in target["columns"]
            }
            for source_column in source_columns:
                left = source_counts[source_column]
                if not left:
                    continue
                for target_column in target["columns"]:
                    right = target_counts[target_column]
                    overlap = set(left) & set(right)
                    if not overlap:
                        continue
                    left_coverage = len(overlap) / len(left)
                    right_coverage = len(overlap) / len(right)
                    same_name = re.sub(r"[^a-z0-9]", "", source_column.casefold()) == re.sub(r"[^a-z0-9]", "", target_column.casefold())
                    if max(left_coverage, right_coverage) < 0.2 and not same_name:
                        continue
                    stable = f"{source['source_id']}:{source['table']}:{source_column}:{target['source_id']}:{target['table']}:{target_column}"
                    candidate_id = hashlib.sha256(stable.encode()).hexdigest()[:16]
                    results[source["ref"]].append({
                        "candidate_id": candidate_id, "source_entity_hint": source["table"],
                        "source_column": source_column, "target_source_id": target["source_id"],
                        "target_source_name": target.get("source_name"), "target_table": target["table"],
                        "target_column": target_column, "target_column_is_primary_key": target_column == target.get("primary_key"),
                        "target_entity": target.get("entity"), "target_entity_label": target.get("label"),
                        "target_mapping_exists": bool(target.get("entity")), "matched_distinct_values": len(overlap),
                        "source_coverage": round(left_coverage, 3), "target_coverage": round(right_coverage, 3),
                        "source_duplicate_key_count": sum(count > 1 for count in left.values()),
                        "target_duplicate_key_count": sum(count > 1 for count in right.values()),
                        "source_sample_rows": len(source["_sample_rows"]), "target_sample_rows": len(target["rows"]),
                        "source_total_rows": source.get("total_rows"), "target_total_rows": target.get("total_rows"),
                        "analysis_scope": "sample", "sample_matches": sorted(overlap)[:5],
                    })
        results[source["ref"]].sort(
            key=lambda item: (max(item["source_coverage"], item["target_coverage"]), item["matched_distinct_values"], item["target_column_is_primary_key"]),
            reverse=True,
        )
        results[source["ref"]] = results[source["ref"]][:30]
    return results


def _fallback_suggestions(profile: dict[str, Any], candidates: list[dict[str, Any]], note: str) -> dict[str, Any]:
    cleanup = []
    for column in profile["columns"]:
        if column["whitespace_values"]:
            cleanup.append({"operation": "trim_whitespace", "column": column["name"], "reason": f"抽樣發現 {column['whitespace_values']} 筆字串前後有空白。", "apply_by_default": True})
    entity_hint = "".join(part[:1].upper() + part[1:] for part in re.findall(r"[A-Za-z0-9]+", str(profile.get("table", "Record"))) or ["Record"])
    identity_prefix = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", entity_hint).casefold() if entity_hint != "Record" else "record"
    if identity_prefix.endswith("ies"):
        identity_prefix = identity_prefix[:-3] + "y"
    elif identity_prefix.endswith("s") and not identity_prefix.endswith(("ss", "us", "is")):
        identity_prefix = identity_prefix[:-1]
    assessment = profile.get("primary_key_assessment", {})
    generate_key = assessment.get("status") != "usable"
    suggested_key_name = f"{identity_prefix}_id"
    existing_columns = {item["name"] for item in profile["columns"]}
    while suggested_key_name in existing_columns:
        suggested_key_name = f"{suggested_key_name}_new"
    primary_key = {
        "action": "add_generated" if generate_key else "keep_existing",
        "column": None if generate_key else assessment.get("column"),
        "suggested_column_name": suggested_key_name if generate_key else None,
        "generate_platform_id": generate_key,
        "reason": ("目前沒有可沿用的單欄主鍵；建議新增專屬、穩定且唯一的識別欄位，為既有資料產生一次 UUID，後續更新保留原值。" if generate_key else assessment.get("reason", "沿用現有主鍵。")),
        "confidence": "high" if generate_key or assessment.get("declared_columns") or assessment.get("check_scope") == "full" else "medium",
    }
    relations = [{"candidate_id": item["candidate_id"], "reason": f"兩表的識別欄位有相同值，請確認是否為實際關係。"} for item in candidates if item["source_coverage"] >= 0.8][:5]
    instructions = ([{"step": "新增主鍵欄位", "action": f"在「{profile['table']}」最前面新增「{primary_key['suggested_column_name']}」欄，為每筆資料產生一個唯一 UUID；既有資料產生一次後要保存，後續更新不可重新產生。", "reason": primary_key["reason"]}] if generate_key else [])
    instructions.extend({"step": "欄位整理", "action": f"在來源表「{profile['table']}」的「{item['column']}」欄移除每格文字前後空白。", "reason": item["reason"]} for item in cleanup)
    for item in relations:
        candidate = next(candidate for candidate in candidates if candidate["candidate_id"] == item["candidate_id"])
        instructions.append({"step": "資料關係", "action": f"確認「{profile['table']}.{candidate['source_column']}」是否應連到「{candidate['target_table']}.{candidate['target_column']}」。", "reason": item["reason"]})
    return {
        "summary": ("目前沒有可沿用的主鍵，建議新增專屬識別欄位，再依預覽處理其他項目。" if generate_key else f"目前有可沿用的主鍵「{assessment.get('column')}」，不需要再新增主鍵欄位。"),
        "entity": {"name": entity_hint, "label": str(profile.get("table", entity_hint)), "reason": "依來源資料表名稱產生初步 Entity 名稱，請確認。"},
        "primary_key": primary_key,
        "cleanup_suggestions": cleanup,
        "relation_suggestions": relations,
        "user_instructions": instructions[:8],
        "model_note": note,
    }


def propose_import_plan(profile: dict[str, Any], candidates: list[dict[str, Any]], include_samples: bool = True, project_mappings: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], bool]:
    base_url, model_name = os.getenv("MY_MODEL_BASE_URL"), os.getenv("MY_MODEL_NAME")
    if not base_url or not model_name:
        return _fallback_suggestions(profile, candidates, "模型尚未設定，使用規則式初步建議。"), False
    safe_profile = {key: profile[key] for key in ("table", "source_type", "total_rows", "sampled_rows", "sampled", "columns", "candidate_primary_keys", "primary_key_assessment") if key in profile}
    mapping_context = [{key: item.get(key) for key in ("entity", "label", "table", "primary_key")} for item in (project_mappings or [])]
    if not include_samples:
        safe_profile["columns"] = [{key: value for key, value in column.items() if key != "sample_values"} for column in safe_profile["columns"]]
        candidates = [{key: value for key, value in item.items() if key != "sample_matches"} for item in candidates]
    prompt = (
        "你是資料導入前的整理建議助手。先理解目前資料表，再提出必要建議；只可根據資料摘要和候選關係，不得編造欄位、改資料或把低匹配率說成確定關係。"
        "主鍵判斷優先依 PROFILE.primary_key_assessment：status=usable 時必須沿用指定 column，明確說明不用新增主鍵，generate_platform_id=false，suggested_column_name=null；不得再加第二個主鍵。status=needs_new_key 時才建議新增專屬穩定 ID 欄，值用 UUID 並保存，不用列號。candidate_primary_keys 只是抽樣線索，不能單憑抽樣宣稱全表唯一。若資料不足以確認，說明限制，不要假裝已驗證。"
        "建議按必要性排序：先處理會阻礙匯入或識別資料的問題，再處理有證據的欄位清理，最後列出待人工確認的關係。沒有問題就回覆目前無需修改，不要為了提供建議而創造變更。"
        "參考 PROJECT_MAPPINGS 中既有 Entity 命名及主鍵慣例，提出新的 Entity 名稱與標籤；不可重用既有 Entity 名稱，除非語意確實相同。Entity 名稱只能使用英文字母、數字與底線，且以英文字母開頭。"
        "JSON 必須包含 entity:{name,label,reason}，Entity 名稱應參照 PROJECT_MAPPINGS 中的 fields、primary_key 與命名方式。"
        "只輸出 JSON 物件，格式為 {summary:string, primary_key:{action:keep_existing|add_generated|review, column:string|null, suggested_column_name:string|null, generate_platform_id:boolean, reason:string, confidence:high|medium|low}, cleanup_suggestions:[...], relation_suggestions:[...], user_instructions:[...]}."
        "保留主鍵時 column 必須填現有欄名，generate_platform_id=false；新增時 column=null、suggested_column_name 有值、generate_platform_id=true。關係只能引用 candidate_id。不要建議刪列或自行填補外鍵值。只有確有必要時才列 user_instructions；理由需引用提供的現況或統計。"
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
        key = suggestions.get("primary_key")
        if not isinstance(key, dict):
            key = {}
            suggestions["primary_key"] = key
        fallback_primary_key = _fallback_suggestions(profile, candidates, "")["primary_key"]
        # Key decisions are based on measured source facts, not free-form model
        # output. This prevents the model from suggesting a duplicate key.
        key.update(fallback_primary_key)
        valid_candidates = {item["candidate_id"] for item in candidates}
        suggestions["relation_suggestions"] = [item for item in suggestions.get("relation_suggestions", []) if item.get("candidate_id") in valid_candidates]
        valid_columns = {item["name"] for item in profile["columns"]}
        operations = {"trim_whitespace", "blank_to_null"}
        suggestions["cleanup_suggestions"] = [{**item, "apply_by_default": True} for item in suggestions.get("cleanup_suggestions", []) if item.get("column") in valid_columns and item.get("operation") in operations]
        instructions = suggestions.get("user_instructions")
        if not isinstance(instructions, list):
            instructions = []
        normalized_instructions = [
            {"step": str(item.get("step") or "建議")[:80], "action": str(item.get("action") or "")[:500], "reason": str(item.get("reason") or "")[:500]}
            for item in instructions if isinstance(item, dict) and item.get("action")
            and not re.search(r"主鍵|primary.?key", str(item.get("step", "")) + str(item.get("action", "")), re.IGNORECASE)
        ][:7]
        def instruction_order(item: dict[str, str]) -> tuple[int, int]:
            text = f"{item['step']} {item['action']}".casefold()
            if re.search(r"外鍵|關係|relation|foreign.?key", text):
                return (2, 0)
            if re.search(r"空值|格式|欄位整理|清理|trim|null", text):
                return (0, 0)
            return (1, 0)
        normalized_instructions.sort(key=instruction_order)
        if key["generate_platform_id"]:
            key_instruction = {
                "step": "新增主鍵欄位",
                "action": f"在「{profile['table']}」最前面新增「{key['suggested_column_name']}」欄，為每筆資料產生一個唯一 UUID；既有資料產生一次後要保存，後續更新不可重新產生。",
                "reason": key["reason"],
            }
            normalized_instructions = [key_instruction, *normalized_instructions]
        suggestions["user_instructions"] = normalized_instructions[:8]
        fallback = _fallback_suggestions(profile, candidates, "")
        if key["action"] == "keep_existing":
            key_name = key["column"]
            suggestions["summary"] = f"現有主鍵「{key_name}」可沿用，不需要新增第二個主鍵欄位。"
        else:
            suggestions["summary"] = str(suggestions.get("summary") or fallback["summary"])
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


def propose_import_batch_plans(profiles: list[dict[str, Any]], candidates_by_ref: dict[str, list[dict[str, Any]]], include_samples: bool = True, project_mappings: list[dict[str, Any]] | None = None) -> tuple[dict[str, dict[str, Any]], bool]:
    """Ask once about the selected batch so the model can reason across tables."""
    base_url, model_name = os.getenv("MY_MODEL_BASE_URL"), os.getenv("MY_MODEL_NAME")
    if not base_url or not model_name:
        return {item["ref"]: _fallback_suggestions(item, candidates_by_ref.get(item["ref"], []), "模型尚未設定，使用規則式初步建議。") for item in profiles}, False

    safe_profiles = []
    for profile in profiles:
        safe = {key: profile[key] for key in ("ref", "table", "source_type", "total_rows", "sampled_rows", "sampled", "columns", "candidate_primary_keys", "primary_key_assessment") if key in profile}
        if not include_samples:
            safe["columns"] = [{key: value for key, value in column.items() if key != "sample_values"} for column in safe.get("columns", [])]
        safe_profiles.append(safe)
    safe_candidates = {ref: values if include_samples else [{key: value for key, value in item.items() if key != "sample_matches"} for item in values] for ref, values in candidates_by_ref.items()}
    mapping_context = [{key: item.get(key) for key in ("entity", "label", "table", "primary_key", "fields", "relations")} for item in (project_mappings or [])]
    prompt = (
        "你是資料導入前的整理建議助手。一次分析 SELECTED_TABLES 中所有已選表格，跨表比較欄位與候選值，並參照 PROJECT_MAPPINGS 中的既有 Entity、欄位、主鍵和關係。"
        "只提出有資料依據的建議；關聯必須引用對應表格的 relation_candidates.candidate_id。樣本重疊只是線索，需說明匹配率及限制，不可當成確定關係。不得建議刪列或自行填外鍵。"
        "每張表的主鍵判斷必須服從 primary_key_assessment：usable 時沿用指定欄位且不可新增第二個主鍵；needs_new_key 時建議新增專屬、穩定、唯一的 ID 欄並為既有列產生一次 UUID。沒有必要修改時明確回覆不需要修改。"
        "JSON 格式：{tables:[{ref:string, summary:string, entity:{name,label,reason}, primary_key:{action, column, suggested_column_name, generate_platform_id, reason, confidence}, cleanup_suggestions:[{column,operation,reason}], relation_suggestions:[{candidate_id,reason}], user_instructions:[{step,action,reason}]}]}. "
        "只能輸出 JSON。每個 ref 必須與輸入完全相同；欄位不得跨表引用。Entity 名稱以英文字母開頭，只用英文字母、數字與底線。"
        + ("欄位 sample_values 是使用者同意提供的少量樣本。" if include_samples else "使用者未同意提供樣本值，禁止推測實際值，只能依欄名和統計分析。")
        + "\nSELECTED_TABLES=" + json.dumps(safe_profiles, ensure_ascii=False, default=str)
        + "\nRELATION_CANDIDATES=" + json.dumps(safe_candidates, ensure_ascii=False, default=str)
        + "\nPROJECT_MAPPINGS=" + json.dumps(mapping_context, ensure_ascii=False, default=str)
    )
    try:
        client = OpenAI(base_url=base_url, api_key=os.getenv("MY_MODEL_API_KEY", "not-needed"))
        response = client.chat.completions.create(model=model_name, messages=[{"role": "user", "content": prompt}])
        raw = response.choices[0].message.content or "{}"
        start, end = raw.find("{"), raw.rfind("}")
        decoded = json.loads(raw[start:end + 1])
        suggestions_by_ref = {item.get("ref"): item.get("suggestions", item) for item in decoded.get("tables", []) if isinstance(item, dict)}
        results: dict[str, dict[str, Any]] = {}
        for profile in profiles:
            ref = profile["ref"]
            candidates = candidates_by_ref.get(ref, [])
            suggestion = suggestions_by_ref.get(ref)
            if not isinstance(suggestion, dict):
                results[ref] = _fallback_suggestions(profile, candidates, "AI 未回傳此表格的有效建議，已使用規則式分析。")
                continue
            results[ref] = _normalize_batch_suggestion(profile, candidates, suggestion)
        return results, True
    except Exception as error:
        return {item["ref"]: _fallback_suggestions(item, candidates_by_ref.get(item["ref"], []), f"AI 建議服務暫時無法使用，已回退規則式建議：{error}") for item in profiles}, False


def _normalize_batch_suggestion(profile: dict[str, Any], candidates: list[dict[str, Any]], suggestions: dict[str, Any]) -> dict[str, Any]:
    fallback = _fallback_suggestions(profile, candidates, "")
    key = suggestions.get("primary_key")
    if not isinstance(key, dict):
        key = {}
    key.update(fallback["primary_key"])
    valid_candidates = {item["candidate_id"] for item in candidates}
    relations = suggestions.get("relation_suggestions")
    suggestions["relation_suggestions"] = [item for item in relations if isinstance(item, dict) and item.get("candidate_id") in valid_candidates] if isinstance(relations, list) else []
    valid_columns = {item["name"] for item in profile["columns"]}
    cleanup = suggestions.get("cleanup_suggestions")
    suggestions["cleanup_suggestions"] = [{**item, "apply_by_default": True} for item in cleanup if isinstance(item, dict) and item.get("column") in valid_columns and item.get("operation") in {"trim_whitespace", "blank_to_null"}] if isinstance(cleanup, list) else []
    instructions = suggestions.get("user_instructions")
    instructions = instructions if isinstance(instructions, list) else []
    normalized = [{"step": str(item.get("step") or "建議")[:80], "action": str(item.get("action") or "")[:500], "reason": str(item.get("reason") or "")[:500]} for item in instructions if isinstance(item, dict) and item.get("action") and not re.search(r"主鍵|primary.?key", str(item.get("step", "")) + str(item.get("action", "")), re.IGNORECASE)][:7]
    if key["generate_platform_id"]:
        normalized.insert(0, {"step": "新增主鍵欄位", "action": f"在「{profile['table']}」最前面新增「{key['suggested_column_name']}」欄，為每筆資料產生一個唯一 UUID；既有資料產生一次後要保存，後續更新不可重新產生。", "reason": key["reason"]})
    suggestions["user_instructions"] = normalized[:8]
    if key["action"] == "keep_existing":
        suggestions["summary"] = f"現有主鍵「{key['column']}」可沿用，不需要新增第二個主鍵欄位。"
    else:
        suggestions["summary"] = str(suggestions.get("summary") or fallback["summary"])
    entity = suggestions.get("entity") if isinstance(suggestions.get("entity"), dict) else {}
    name = re.sub(r"[^A-Za-z0-9_]", "", str(entity.get("name", "")))
    if not name or not name[0].isalpha():
        name = fallback["entity"]["name"]
    suggestions["entity"] = {"name": name, "label": str(entity.get("label") or profile["table"] or name), "reason": str(entity.get("reason") or "參照所選資料表與專案既有 Mapping 提出。")}
    suggestions["primary_key"] = key
    return suggestions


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
