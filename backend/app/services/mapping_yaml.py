"""Read, check and compare the Mapping YAML that a person edits in the browser.

Everything here is side-effect free: the Builder API decides when to store the
result. Messages are shown to end users, so they are written in plain Chinese.
"""

import json
import re
from typing import Any, Callable

import yaml

from app.services.mapping_service import validate_entity_name
from app.services.source_resolution import mapping_table

MAX_YAML_CHARS = 2_000_000
# Platform bookkeeping that is neither useful to edit nor portable to another project.
INTERNAL_METADATA = ("created_at", "graph_folder")
KNOWN_KEYS = {"entity", "label", "description", "source", "ingestion", "properties", "display_property",
              "relations", "metadata", "project_id"}
SECTION_LABELS = {"label": "顯示名稱", "description": "語意描述", "display_property": "圖譜顯示欄位", "metadata": "其他設定"}
_SOURCE_COMMENT = re.compile(r"^# 來源 (\S+)：(.*)$", re.MULTILINE)


class MappingYamlError(ValueError):
    """The text cannot be read as Mapping definitions."""


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


class _Loader(yaml.SafeLoader):
    """Safe YAML without aliases, silent duplicate keys, or implicit dates."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            raise yaml.constructor.ConstructorError(None, None, "不支援 YAML 別名（*）", self.peek_event().start_mark)
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, str):
                raise yaml.constructor.ConstructorError(None, None, f"名稱「{key_node.value}」請加上引號", key_node.start_mark)
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"「{key}」重複出現", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


# Keep unquoted dates as text; JSON storage and comparisons expect strings.
_Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def portable_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
    result = {key: value for key, value in mapping.items() if key != "project_id"}
    metadata = result.get("metadata")
    if isinstance(metadata, dict):
        metadata = {key: value for key, value in metadata.items() if key not in INTERNAL_METADATA}
    if metadata:
        result["metadata"] = metadata
    else:
        result.pop("metadata", None)
    return result


def dump_mappings(mappings: list[dict[str, Any]], source_names: dict[str, str]) -> str:
    """One YAML document per concept, with the source names as comments."""
    used = list(dict.fromkeys(filter(None, ((item.get("ingestion") or {}).get("source_id") for item in mappings))))
    header = "".join(
        f"# 來源 {source_id}：{' '.join(str(source_names[source_id]).split())}\n"
        for source_id in used if source_id in source_names
    )
    documents = [yaml.dump(portable_mapping(item), Dumper=_Dumper, allow_unicode=True, sort_keys=False,
                           default_flow_style=False) for item in mappings]
    return header + "---\n".join(documents)


def source_name_hints(text: str) -> dict[str, str]:
    return {source_id: name.strip()[:120] for source_id, name in _SOURCE_COMMENT.findall(text)}


def parse_mappings(text: str) -> list[dict[str, Any]]:
    """Accept several documents, a list, or ``mappings: [...]``."""
    if len(text) > MAX_YAML_CHARS:
        raise MappingYamlError("YAML 內容太大，請分批匯入。")
    try:
        documents = [item for item in yaml.load_all(text, Loader=_Loader) if item is not None]
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        where = f"第 {mark.line + 1} 行：" if mark else ""
        raise MappingYamlError(f"{where}YAML 格式錯誤，{error.problem or '無法解析'}") from error
    except (yaml.YAMLError, ValueError, RecursionError) as error:
        raise MappingYamlError(f"YAML 格式錯誤：{error}") from error
    result: list[Any] = []
    for document in documents:
        if isinstance(document, dict) and "entity" not in document and isinstance(document.get("mappings"), list):
            result.extend(document["mappings"])
        elif isinstance(document, list):
            result.extend(document)
        else:
            result.append(document)
    if not result:
        raise MappingYamlError("沒有找到任何資料類型。")
    names: dict[str, str] = {}
    for position, item in enumerate(result, 1):
        if not isinstance(item, dict):
            raise MappingYamlError(f"第 {position} 份設定不是有效的資料類型，請確認有 entity、ingestion 和 properties。")
        try:
            entity = validate_entity_name(item.get("entity"))
        except ValueError as error:
            raise MappingYamlError(f"第 {position} 份設定的 entity 未填寫，或含有不能使用的字元。") from error
        # Definitions are stored as <entity>.yaml in lower case.
        if entity.lower() in names:
            raise MappingYamlError(f"資料類型「{entity}」重複出現（代號不分大小寫）。")
        names[entity.lower()] = entity
    try:
        json.dumps(result, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise MappingYamlError("YAML 含有不支援的值，請改用文字、數字、true 或 false。") from error
    return result


def shape_errors(mapping: dict[str, Any]) -> list[str]:
    """Check value types first, so later code can rely on the structure."""
    entity = mapping["entity"]
    errors = []
    for key in ("source", "ingestion", "properties", "relations", "metadata"):
        if mapping.get(key) is not None and not isinstance(mapping[key], dict):
            errors.append(f"{entity}：{key} 的格式不正確，下面應該是縮排的設定項目。")
    for key in ("label", "description", "display_property"):
        if mapping.get(key) is not None and not isinstance(mapping[key], str):
            errors.append(f"{entity}：{key} 必須是文字。")
    if errors:
        return errors
    if len(mapping.get("description") or "") > 1200:
        errors.append(f"{entity}：description 最多 1200 個字。")
    for key in ("source_id", "source_table", "primary_key", "source_type"):
        value = (mapping.get("ingestion") or {}).get(key)
        if value is not None and not isinstance(value, str):
            errors.append(f"{entity}：ingestion.{key} 必須是文字。")
    if (table := (mapping.get("source") or {}).get("table")) is not None and not isinstance(table, str):
        errors.append(f"{entity}：source.table 必須是文字。")
    for name, definition in (mapping.get("properties") or {}).items():
        if not isinstance(definition, dict) or not isinstance(definition.get("column"), str) or not definition["column"]:
            errors.append(f"{entity}：欄位「{name}」需要用 column 指定來源欄位。")
    for name, relation in (mapping.get("relations") or {}).items():
        parts = [relation.get(key) for key in ("target", "ingestion")] if isinstance(relation, dict) else [None]
        display = relation.get("display") if isinstance(relation, dict) else None
        if not all(isinstance(part, dict) for part in parts) or not isinstance(display or {}, dict):
            errors.append(f"{entity}：關係「{name}」需要 target 和 ingestion 設定。")
            continue
        values = [relation["target"].get("entity"), relation["ingestion"].get("foreign_key"),
                  relation["ingestion"].get("target_key"), (display or {}).get("property")]
        if any(value is not None and not isinstance(value, str) for value in values):
            errors.append(f"{entity}：關係「{name}」的資料類型和欄位名稱必須是文字。")
    return errors


def clean_mapping(mapping: dict[str, Any], project_id: str) -> dict[str, Any]:
    result = {**portable_mapping(mapping), "project_id": project_id}
    for key in ("source", "ingestion", "properties", "relations"):
        result[key] = result.get(key) or {}
    return result


def model_errors(mappings: dict[str, dict[str, Any]], entities: set[str]) -> list[str]:
    """Check keys, display fields and relation targets without reading a source."""
    errors = []
    for entity in sorted(entities):
        mapping = mappings[entity]
        ingestion, properties = mapping.get("ingestion") or {}, mapping.get("properties") or {}
        if not mapping_table(mapping):
            errors.append(f"{entity}：缺少 ingestion.source_table（來源資料表）。")
        if not ingestion.get("primary_key"):
            errors.append(f"{entity}：缺少 ingestion.primary_key（主鍵欄位）。")
        if not properties:
            errors.append(f"{entity}：properties 至少需要一個欄位。")
        display = mapping.get("display_property")
        if display and display not in properties:
            errors.append(f"{entity}：display_property「{display}」不在 properties 裡。")
        for name, relation in (mapping.get("relations") or {}).items():
            target = (relation.get("target") or {}).get("entity")
            if target not in mappings:
                errors.append(f"{entity}：關係「{name}」連到不存在的資料類型「{target or '未填寫'}」。")
                continue
            if not (relation.get("ingestion") or {}).get("foreign_key"):
                errors.append(f"{entity}：關係「{name}」缺少 foreign_key。")
            shown = (relation.get("display") or {}).get("property")
            if shown and shown not in (mappings[target].get("properties") or {}):
                errors.append(f"{entity}：關係「{name}」的顯示欄位「{shown}」不在「{target}」裡。")
    return errors


def related_entities(mappings: dict[str, dict[str, Any]], alignments: list[dict[str, Any]], changed: set[str]) -> set[str]:
    """The changed concepts plus their direct relation and alignment partners."""
    checked = set(changed)
    for entity, mapping in mappings.items():
        for relation in (mapping.get("relations") or {}).values():
            target = (relation.get("target") or {}).get("entity")
            if entity in changed or target in changed:
                checked.update({entity, target})
    for item in alignments:
        pair = {item["source_entity"], item["target_entity"]}
        if pair & changed:
            checked |= pair
    return checked & set(mappings)


def column_problems(mappings: dict[str, dict[str, Any]], alignments: list[dict[str, Any]], changed: set[str],
                    read_columns: Callable[[dict[str, Any]], set[str] | None]) -> tuple[list[str], list[str]]:
    """Compare the changed definitions with the real columns; returns (errors, warnings).

    ``read_columns`` returns None when the source cannot tell (an API without
    any record yet) and raises MappingYamlError when it cannot be read. A
    problem in an unchanged partner is only a warning: it existed before.
    """
    errors: list[str] = []
    warnings: list[str] = []
    columns: dict[str, set[str] | None] = {}
    for entity in sorted(related_entities(mappings, alignments, changed)):
        problem = None
        try:
            columns[entity] = read_columns(mappings[entity])
            if columns[entity] is not None and not columns[entity]:
                problem = f"{entity}：來源裡找不到資料表「{mapping_table(mappings[entity])}」。"
        except MappingYamlError as error:
            problem = str(error)
        if problem:
            columns[entity] = None
            found = errors if entity in changed else warnings
            if problem not in found:
                found.append(problem)

    def require(entity: str, column: str | None, what: str) -> None:
        available = columns.get(entity)
        if column and available is not None and column not in available:
            errors.append(f"{entity}：資料表「{mapping_table(mappings[entity])}」沒有欄位「{column}」（{what}）。")

    for entity in sorted(columns):
        mapping = mappings[entity]
        if entity in changed:
            require(entity, (mapping.get("ingestion") or {}).get("primary_key"), "主鍵")
            for name, definition in (mapping.get("properties") or {}).items():
                require(entity, definition.get("column"), f"欄位 {name}")
        for name, relation in (mapping.get("relations") or {}).items():
            target, keys = (relation.get("target") or {}).get("entity"), relation.get("ingestion") or {}
            if entity in changed:
                require(entity, keys.get("foreign_key"), f"關係 {name}")
            if entity in changed or target in changed:
                require(target, keys.get("target_key"), f"{entity} 的關係 {name}")
    for item in alignments:
        for entity, column in ((item["source_entity"], item["source_column"]), (item["target_entity"], item["target_column"])):
            if entity in changed:
                require(entity, column, "概念對齊")
    return errors, [item for item in warnings if item not in errors]


def mapping_changes(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]],
                    source_names: dict[str, str]) -> list[dict[str, Any]]:
    changes = []
    for entity in sorted(before.keys() | after.keys()):
        old, new = before.get(entity), after.get(entity)
        label = (new or old).get("label") or entity
        if old is None or new is None:
            changes.append({"entity": entity, "label": label, "change": "removed" if new is None else "added", "details": []})
            continue
        old, new = clean_mapping(old, ""), clean_mapping(new, "")
        if old == new:
            continue
        details = []
        old_source, new_source = (item["ingestion"].get("source_id") for item in (old, new))
        if old_source != new_source:
            details.append(f"來源：{source_names.get(old_source, old_source or '自動解析')} → {source_names.get(new_source, new_source or '自動解析')}")
        for key, name in (("source_table", "資料表"), ("primary_key", "主鍵")):
            if old["ingestion"].get(key) != new["ingestion"].get(key):
                details.append(f"{name}：{old['ingestion'].get(key) or '未設定'} → {new['ingestion'].get(key) or '未設定'}")
        for section, name in (("properties", "欄位"), ("relations", "關係")):
            for item in dict.fromkeys([*old[section], *new[section]]):
                if old[section].get(item) != new[section].get(item):
                    action = "新增" if item not in old[section] else "移除" if item not in new[section] else "修改"
                    details.append(f"{action}{name} {item}")
        details.extend(f"修改{name}" for key, name in SECTION_LABELS.items() if old.get(key) != new.get(key))
        changes.append({"entity": entity, "label": label, "change": "modified", "details": details or ["修改其他設定"]})
    return changes
