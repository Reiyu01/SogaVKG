"""Project-scoped ReAct query agent backed by the platform SourceAdapters."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from time import perf_counter
from typing import Any, Literal

from langchain.agents import create_agent
from langchain_core.callbacks import BaseCallbackHandler
from langchain.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.prompts import render_prompt
from app.semantic.mapper import SemanticMapper
from app.services.sqlite_semantic_query import SemanticQueryService
from app.services.schema_navigation import SchemaNavigationService
from app.services.project_vocabulary import ProjectVocabularyService
from app.services.query_planning import QueryPipelineSettings

logger = logging.getLogger(__name__)

MAX_ROWS_PER_TOOL = 500
MODEL_TIMEOUT_SECONDS = 60.0
AGENT_RECURSION_LIMIT = 32
ALLOWED_OPERATORS = {"=", "!=", "IN", "LIKE", ">", ">=", "<", "<="}
FILTER_INTENT_TERMS = (
    "尚未", "未完成", "未結案", "未解決", "進行中", "待規劃", "已完成", "已結案", "逾期", "過期",
    "今年", "去年", "本月", "上月", "最近", "最早", "高於", "低於", "大於", "小於", "超過", "少於", "至少",
    "狀態為", "狀態是", "優先級為", "優先級是", "重要度為", "重要度是", "負責人為", "負責人是",
    "類別為", "類別是", "名稱包含", "編號為",
)
FILTER_FIELD_VALUE_PATTERN = re.compile(r"(?:狀態|優先級|重要度|負責人|類別|編號)\s*(?:為|是|等於|=|:)?\s*(?:\d|[A-Za-z][A-Za-z0-9_-]{1,})")
FilterOperator = Literal["=", "!=", "IN", "LIKE", ">", ">=", "<", "<="]


class RecordFilterInput(BaseModel):
    """One Mapping-property predicate; all predicates in a list are ANDed."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1, description="Mapping 中的語意欄位名稱，不是來源資料表欄名")
    operator: FilterOperator = Field(description="=、!=、IN、LIKE、>、>=、<、<=")
    value: Any = Field(description="比較值；IN 必須提供非空清單")

    @model_validator(mode="after")
    def validate_operator_value(self):
        if self.operator == "IN" and (not isinstance(self.value, list) or not self.value):
            raise ValueError("IN 的 value 必須是非空清單")
        if self.operator == "IN" and len(self.value) > 100:
            raise ValueError("IN 的 value 最多 100 項")
        return self


class SearchRecordsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity: str = Field(description="Mapping 中的 Entity 名稱")
    filters: list[RecordFilterInput] = Field(min_length=1, max_length=10, description="至少一項、最多 10 項條件；條件之間是 AND")
    fields: list[str] = Field(min_length=1, max_length=30, description="只填 Schema 中列出的 Mapping property 名稱；不可使用來源欄名或自行猜欄位")
    limit: int = Field(default=20, ge=1, le=MAX_ROWS_PER_TOOL)
    offset: int = Field(default=0, ge=0)


class ListRecordsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity: str = Field(description="Mapping 中的 Entity 名稱")
    fields: list[str] = Field(min_length=1, max_length=30, description="只填 Schema 中列出的 Mapping property 名稱；不可使用來源欄名或自行猜欄位")
    limit: int = Field(default=20, ge=1, le=20, description="列出資料每頁最多 20 筆")
    offset: int = Field(default=0, ge=0)


class CountRecordsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity: str = Field(description="Mapping 中的 Entity 名稱")
    filters: list[RecordFilterInput] = Field(default_factory=list, max_length=10, description="可省略；最多 10 項條件，多項條件之間是 AND")


class GroupCountRecordsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity: str = Field(description="Mapping 中的 Entity 名稱")
    group_by: str = Field(min_length=1, description="要分組統計的 Mapping property 名稱")
    filters: list[RecordFilterInput] = Field(default_factory=list, max_length=10, description="可省略；最多 10 項條件，多項條件之間是 AND")


class SearchSchemaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=2, max_length=2000, description="要尋找的概念、資料類型、欄位或關係")
    limit: int = Field(default=5, ge=1, le=10, description="最多回傳的相關資料類型數")


class SearchVocabularyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000, description="要對照專案詞彙表的名稱、品項或查詢用語")
    limit: int = Field(default=8, ge=1, le=20, description="最多回傳的詞彙候選數")


class MappedFieldValidationError(ValueError):
    """A query field is not an executable Mapping property for this Entity."""

    def __init__(self, details: dict[str, Any]):
        self.details = details
        super().__init__(details["message"])


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _sum_known(values) -> int | None:
    known = [int(value) for value in values if value is not None]
    return sum(known) if known else None


def _message_text(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    return str(content or "")


_METADATA_STEPS = {
    "vocabulary_prefetch": ("詞彙索引", "vocabulary_search"),
    "table_check": ("確認資料表", "table_check"),
}


def _metadata_step_label(item: dict[str, Any]) -> str:
    return _METADATA_STEPS.get(item.get("tool"), ("Schema 導航",))[0]


def _metadata_step_operation(item: dict[str, Any]) -> str:
    return _METADATA_STEPS.get(item.get("tool"), ("", "schema_search"))[1]


class _ModelCallTimer(BaseCallbackHandler):
    """Record how long each model call took and how many tokens it used."""

    def __init__(self, stage: str | None = None):
        self.stage = stage
        self.calls: list[dict[str, Any]] = []
        self._started: dict[Any, float] = {}

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        self._started[run_id] = perf_counter()

    def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        self._started[run_id] = perf_counter()

    def _finish(self, run_id, response=None, error: str | None = None) -> None:
        started = self._started.pop(run_id, None)
        if started is None:
            return
        usage: dict[str, Any] = {}
        if response is not None:
            generation = next((item for batch in response.generations for item in batch), None)
            usage = getattr(getattr(generation, "message", None), "usage_metadata", None) or {}
            if not usage:
                token_usage = (response.llm_output or {}).get("token_usage") or {}
                usage = {"input_tokens": token_usage.get("prompt_tokens"), "output_tokens": token_usage.get("completion_tokens")}
        self.calls.append({
            "duration_ms": round((perf_counter() - started) * 1000),
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            **({"stage": self.stage} if self.stage else {}),
            **({"error": error} if error else {}),
        })

    def on_llm_end(self, response, *, run_id, **kwargs):
        self._finish(run_id, response)

    def on_llm_error(self, error, *, run_id, **kwargs):
        self._finish(run_id, error=type(error).__name__)


class _AnswerTextFilter:
    """Pass model text through, minus any <think>...</think> reasoning block."""

    def __init__(self):
        self.in_think = False

    def feed(self, text: str) -> str:
        visible = []
        while text:
            if self.in_think:
                end = text.find("</think>")
                if end < 0:
                    return "".join(visible)
                text = text[end + len("</think>"):]
                self.in_think = False
            else:
                start = text.find("<think>")
                if start < 0:
                    visible.append(text)
                    break
                visible.append(text[:start])
                text = text[start + len("<think>"):]
                self.in_think = True
        return "".join(visible)


class NLQueryGraph:
    """A generic ReAct loop: the model observes actual tool rows and chooses what to do next."""

    def __init__(
        self,
        mapper: SemanticMapper,
        query_service: SemanticQueryService,
        project_id: str | None = None,
        source_profiles: list[dict] | None = None,
        schema_navigation: SchemaNavigationService | None = None,
        vocabulary_service: ProjectVocabularyService | None = None,
    ):
        self.mapper = mapper
        self.query_service = query_service
        self.project_id = project_id
        self.source_profiles = {source["id"]: source for source in (source_profiles or [])}
        self.schema_navigation = schema_navigation
        self.vocabulary_service = vocabulary_service
        self.model = ChatOpenAI(
            model=os.environ["MY_MODEL_NAME"],
            base_url=os.environ["MY_MODEL_BASE_URL"],
            api_key=os.environ.get("MY_MODEL_API_KEY", "not-needed"),
            timeout=MODEL_TIMEOUT_SECONDS,
            max_retries=0,
            # Ask the server to report token usage for streamed answers too.
            stream_usage=True,
        )
        self.settings = QueryPipelineSettings.from_env()
        self._planner_model: Any = None
        self._source_lock = threading.RLock()

    def _pipeline_settings(self) -> QueryPipelineSettings:
        # Graphs built without __init__ (some tests) keep the single-agent path.
        return getattr(self, "settings", None) or QueryPipelineSettings.disabled()

    def planning_model(self) -> Any:
        """Model for planning and verification: a configured smaller model, else the main one.

        It is created on first use with the planner timeout, so a planner that
        hangs falls back quickly instead of holding the request for the full
        answer timeout.
        """
        if self._planner_model is None:
            settings = self._pipeline_settings()
            self._planner_model = ChatOpenAI(
                model=settings.planner_model or os.environ["MY_MODEL_NAME"],
                base_url=settings.planner_base_url or os.environ["MY_MODEL_BASE_URL"],
                api_key=settings.planner_api_key or os.environ.get("MY_MODEL_API_KEY", "not-needed"),
                timeout=settings.planner_timeout_seconds,
                max_retries=0,
                temperature=0,
                stream_usage=True,
            )
        return self._planner_model

    def _make_agent(
        self,
        trace: list[dict[str, Any]],
        results: list[dict[str, Any]],
        question: str = "",
        schema_context: str = "",
        schema_trace: list[dict[str, Any]] | None = None,
        planning_context: str = "",
    ):
        mapper = self.mapper
        # Sub-questions can run in parallel threads. Source adapters report
        # per-call metrics through shared attributes, so each source read (and
        # the lazy adapter lookup) is serialised; model calls still overlap.
        source_lock = getattr(self, "_source_lock", None) or threading.RLock()
        service = self.query_service
        source_profiles = self.source_profiles
        schema_trace = schema_trace if schema_trace is not None else []
        question_lower = question.casefold()
        filtered_question = (
            any(term.casefold() in question_lower for term in FILTER_INTENT_TERMS)
            or bool(FILTER_FIELD_VALUE_PATTERN.search(question))
        )

        def filtered_question_list_error() -> str | None:
            if not filtered_question:
                return None
            return ("此問題包含狀態、時間或比較條件，不能用未篩選的 list_records 作答。"
                    "請以 search_records 套用條件；若狀態用語和來源值不同，先用 group_count_records 查出實際狀態值。")

        def failed_search_list_error() -> str | None:
            prior_empty_search = any(
                item.get("tool") == "search_records" and item.get("result_count") == 0 and not item.get("error")
                for item in trace
            )
            if prior_empty_search:
                return ("先前的條件搜尋沒有結果，不可清除條件後改列未篩選資料。"
                        "請檢查 Entity、欄位和值；若需確認狀態欄位的實際值，使用 group_count_records。")
            return None

        def entity_mapping(entity: str) -> tuple[dict[str, Any], str, Any, dict[str, Any]]:
            if entity not in mapper.mappings:
                raise ValueError(f"Unknown semantic entity: {entity}")
            mapping = mapper.get_entity(entity)
            table = mapping.get("ingestion", {}).get("source_table") or mapping.get("source", {}).get("table")
            if not table:
                raise ValueError(f"{entity} has no mapped source table")
            source = service.source_for_entity(entity)
            source_id = mapping.get("ingestion", {}).get("source_id")
            source_name = source_profiles.get(source_id, {}).get("name") or source_profiles.get(source_id, {}).get("source_type") or source_id or "未標示來源"
            return mapping, table, source, {"id": source_id, "name": source_name}

        def reset_source_metrics(source: Any) -> None:
            metrics_owner = getattr(source, "adapter", source)
            if hasattr(metrics_owner, "last_query_metrics"):
                metrics_owner.last_query_metrics = None

        def available_fields(properties: dict[str, Any]) -> list[dict[str, str]]:
            fields = []
            for name, definition in properties.items():
                if not isinstance(definition, dict) or not definition.get("column"):
                    continue
                fields.append({
                    "property": str(name),
                    "label": str(definition.get("label") or name),
                    "source_column": str(definition["column"]),
                })
            return fields

        def validate_mapped_fields(
            entity: str,
            properties: dict[str, Any],
            selected_fields: list[str] | None = None,
            filters: list[dict[str, Any]] | None = None,
            group_by: str | None = None,
        ) -> None:
            available = available_fields(properties)
            available_names = {item["property"] for item in available}
            requested_fields = selected_fields or []
            requested_filter_fields = [item.get("field") for item in filters or [] if isinstance(item, dict)]
            requested_group_fields = [group_by] if group_by else []
            all_requested = [*requested_fields, *requested_filter_fields, *requested_group_fields]
            invalid_fields = list(dict.fromkeys(
                str(name) for name in all_requested if not isinstance(name, str) or name not in available_names
            ))
            if not invalid_fields:
                return

            properties_without_source = [
                str(name) for name, definition in properties.items()
                if isinstance(definition, dict) and not definition.get("column")
            ]
            invalid_filter_fields = list(dict.fromkeys(
                str(name) for name in requested_filter_fields
                if not isinstance(name, str) or name not in available_names
            ))
            details = {
                "code": "MAPPED_FIELD_INVALID",
                "entity": entity,
                "invalid_fields": invalid_fields,
                "invalid_filter_fields": invalid_filter_fields,
                "unmapped_properties": properties_without_source,
                "available_fields": available,
                "message": f"{entity} 的查詢欄位不在可執行的 Mapping 欄位清單中。",
                "instruction": "重試時只能使用 available_fields 中的 property 名稱；不可使用 source_column 或自行猜欄位。若需要的資料不在清單中，請說明 Mapping 尚未包含該欄位。",
            }
            raise MappedFieldValidationError(details)

        def error_payload(error: Exception, entity: str) -> dict[str, Any]:
            payload: dict[str, Any] = {"error": str(error), "entity": entity}
            if isinstance(error, MappedFieldValidationError):
                payload["field_validation"] = error.details
            return payload

        def normalize_filters(filters: list[dict[str, Any]] | None, properties: dict[str, Any], entity: str) -> list[dict[str, Any]]:
            validate_mapped_fields(entity, properties, filters=filters)
            normalized = []
            for item in filters or []:
                if not isinstance(item, dict):
                    raise ValueError("每個 filter 都必須包含 field、operator 和 value")
                field = item.get("field")
                operator = str(item.get("operator", "")).upper()
                if operator not in ALLOWED_OPERATORS:
                    raise ValueError(f"不支援的條件運算子：{operator}")
                value = item.get("value")
                if operator == "IN" and (not isinstance(value, list) or not value):
                    raise ValueError("IN 條件需要非空清單")
                definition = properties[field]
                column = definition.get("column") if isinstance(definition, dict) else None
                if not column:
                    raise ValueError(f"{field} 尚未映射到來源欄位")
                normalized.append({"field": field, "column": column, "operator": operator, "value": value})
            return normalized

        def filter_dicts(filters: list[RecordFilterInput] | None) -> list[dict[str, Any]]:
            return [item.model_dump() if isinstance(item, RecordFilterInput) else item for item in (filters or [])]

        def read_records(
            tool_name: str,
            entity: str,
            filters: list[dict[str, Any]],
            fields: list[str],
            limit: int,
            offset: int,
            operation: str,
            require_filters: bool,
        ) -> str:
            tool_started = perf_counter()
            entry: dict[str, Any] = {
                "tool": tool_name, "entity": entity, "filters": filters,
                "fields": fields, "limit": limit, "offset": offset,
            }
            source_query_started = False
            try:
                if require_filters and not filters:
                    raise ValueError("條件搜尋至少需要一項 filter；若使用者明確要求列出資料，請使用 list_records")
                with source_lock:
                    mapping, table, source, source_info = entity_mapping(entity)
                properties = mapping.get("properties", {})
                selected = fields
                validate_mapped_fields(entity, properties, selected_fields=selected, filters=filters)
                if not isinstance(selected, list) or not selected:
                    raise ValueError("fields 必須是此 Entity 已映射的非空欄位清單")
                if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_ROWS_PER_TOOL:
                    raise ValueError(f"limit 必須介於 1 到 {MAX_ROWS_PER_TOOL}")
                if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
                    raise ValueError("offset 必須是非負整數")
                normalized = normalize_filters(filters, properties, entity)
                entry["normalized_filters"] = [
                    {"field": item["field"], "operator": item["operator"], "value": item["value"]}
                    for item in normalized
                ]
                column_by_property = {name: item.get("column") for name, item in properties.items() if isinstance(item, dict) and item.get("column")}
                columns = {column_by_property[name] for name in selected}
                columns.update(item["column"] for item in normalized)
                primary_key = mapping.get("ingestion", {}).get("primary_key", "id")
                columns.add(primary_key)
                with source_lock:
                    reset_source_metrics(source)
                    source_query_started = True
                    # Fetch one probe row beyond the requested page so the model
                    # and UI can distinguish a complete result from a partial page.
                    rows = source.query_rows(
                        table,
                        columns=columns,
                        filters=normalized,
                        limit=limit + 1,
                        offset=offset,
                    )
                    source_read = getattr(source, "last_query_metrics", None)
                    source_read = dict(source_read) if source_read else None
                has_more = len(rows) > limit
                rows = rows[:limit]
                if source_read:
                    entry["source_read"] = dict(source_read)
                    entry["source_read"]["rows_returned"] = len(rows)
                    entry["source_read"]["has_more"] = has_more
                data = [{field: row.get(column_by_property[field]) for field in selected} for row in rows]
                result = {"entity": entity, "source": source_info["name"], "data": data, "count": len(data), "returned_count": len(data), "offset": offset, "limit": limit, "has_more": has_more, "complete": offset == 0 and not has_more, "operation": operation}
                entry.update({"source": source_info["name"], "result_count": len(data), "has_more": has_more, "complete": offset == 0 and not has_more, "operation": operation})
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                results.append(result)
                trace.append(entry)
                return _json(result)
            except Exception as error:
                source = locals().get("source")
                metrics = getattr(source, "last_query_metrics", None) if source_query_started and source is not None else None
                if metrics:
                    entry["source_read"] = dict(metrics)
                entry["error"] = str(error)
                if isinstance(error, MappedFieldValidationError):
                    entry["field_validation"] = error.details
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                trace.append(entry)
                return _json(error_payload(error, entity))

        @tool(args_schema=SearchSchemaInput)
        def search_schema(query: str, limit: int = 5) -> str:
            """Find the project's relevant Entity, mapped properties, and relations; use this when the current schema context is insufficient."""
            tool_started = perf_counter()
            entry = {"tool": "search_schema", "query": query, "limit": limit}
            if not self.schema_navigation:
                result = {"error": "Schema navigation is unavailable for this project."}
                entry["error"] = result["error"]
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                schema_trace.append(entry)
                return _json(result)
            try:
                result = self.schema_navigation.search(query, limit)
                entry.update({"result_count": result["count"], "retrieval": result["retrieval"], "entities": [item["entity"] for item in result["schemas"]]})
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                schema_trace.append(entry)
                return _json(result)
            except Exception as error:
                logger.exception("Schema search failed for project %s", self.project_id)
                entry["error"] = "Schema search failed; use the schemas already provided in context."
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                schema_trace.append(entry)
                return _json({"error": entry["error"]})

        @tool(args_schema=SearchVocabularyInput)
        def search_vocabulary(query: str, limit: int = 8) -> str:
            """Find observed value spellings and provenance; use as candidates, then search live source records."""
            tool_started = perf_counter()
            entry = {"tool": "search_vocabulary", "entity": "詞彙表", "operation": "vocabulary_search", "limit": limit}
            if not self.vocabulary_service:
                entry.update({"error": "Project vocabulary is not available.", "duration_ms": round((perf_counter() - tool_started) * 1000)})
                trace.append(entry)
                return _json({"error": entry["error"]})
            try:
                result = self.vocabulary_service.search(query, limit)
                entry.update({"result_count": result["count"], "retrieval": result["retrieval"],
                              "duration_ms": round((perf_counter() - tool_started) * 1000)})
                trace.append(entry)
                return _json(result)
            except Exception:
                logger.exception("Vocabulary search failed for project %s", self.project_id)
                entry.update({"error": "Vocabulary search failed; use mapped fields and live source queries.",
                              "duration_ms": round((perf_counter() - tool_started) * 1000)})
                trace.append(entry)
                return _json({"error": entry["error"]})

        @tool(args_schema=SearchRecordsInput)
        def search_records(
            entity: str,
            filters: list[RecordFilterInput],
            fields: list[str],
            limit: int = 20,
            offset: int = 0,
        ) -> str:
            """Search mapped records with at least one filter. fields and filter.field must be exact Mapping property names from the Entity Schema; on a field error, use field_validation.available_fields to correct the call."""
            return read_records("search_records", entity, filter_dicts(filters), fields, limit, offset, "records", True)

        @tool(args_schema=ListRecordsInput)
        def list_records(entity: str, fields: list[str], limit: int = 20, offset: int = 0) -> str:
            """Browse one page of unfiltered records only when the user explicitly asks to browse all records. fields must be exact Mapping property names from the Entity Schema; max 20 per page."""
            blocked = filtered_question_list_error() or failed_search_list_error()
            if blocked:
                trace.append({"tool": "list_records", "entity": entity, "operation": "policy", "error": blocked})
                return _json({"error": blocked, "entity": entity, "tool": "list_records"})
            return read_records("list_records", entity, [], fields, limit, offset, "list", False)

        @tool(args_schema=CountRecordsInput)
        def count_records(entity: str, filters: list[RecordFilterInput] | None = None) -> str:
            """Return an exact count of mapped records matching filters, without fetching every row."""
            tool_started = perf_counter()
            filters = filter_dicts(filters)
            entry: dict[str, Any] = {"tool": "count_records", "entity": entity, "filters": filters}
            source_query_started = False
            try:
                if filtered_question and not filters:
                    raise ValueError("此問題包含篩選條件，count_records 不可省略 filters；請先確認實際欄位值，再用相同條件計數。")
                with source_lock:
                    mapping, table, source, source_info = entity_mapping(entity)
                properties = mapping.get("properties", {})
                primary_key = mapping.get("ingestion", {}).get("primary_key", "id")
                normalized = normalize_filters(filters, properties, entity)
                entry["normalized_filters"] = [
                    {"field": item["field"], "operator": item["operator"], "value": item["value"]}
                    for item in normalized
                ]
                with source_lock:
                    reset_source_metrics(source)
                    source_query_started = True
                    count = source.count_rows(
                        table,
                        primary_key=primary_key,
                        filters=[{key: item[key] for key in ("column", "operator", "value")} for item in normalized],
                    )
                    source_read = getattr(source, "last_query_metrics", None)
                    source_read = dict(source_read) if source_read else None
                if source_read:
                    entry["source_read"] = dict(source_read)
                result = {
                    "entity": entity,
                    "source": source_info["name"],
                    "data": [],
                    "count": count,
                    "aggregation": {"operation": "row_count", "value": count, "exact": True},
                }
                entry.update({"source": source_info["name"], "result_count": count, "operation": "count"})
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                results.append(result)
                trace.append(entry)
                return _json(result)
            except Exception as error:
                source = locals().get("source")
                metrics = getattr(source, "last_query_metrics", None) if source_query_started and source is not None else None
                if metrics:
                    entry["source_read"] = dict(metrics)
                entry["error"] = str(error)
                if isinstance(error, MappedFieldValidationError):
                    entry["field_validation"] = error.details
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                trace.append(entry)
                return _json(error_payload(error, entity))

        @tool(args_schema=GroupCountRecordsInput)
        def group_count_records(entity: str, group_by: str, filters: list[RecordFilterInput] | None = None) -> str:
            """Return exact record counts grouped by one mapped property; never count records mentally."""
            tool_started = perf_counter()
            filters = filter_dicts(filters)
            entry: dict[str, Any] = {"tool": "group_count_records", "entity": entity, "group_by": group_by, "filters": filters}
            source_query_started = False
            try:
                with source_lock:
                    mapping, table, source, source_info = entity_mapping(entity)
                properties = mapping.get("properties", {})
                validate_mapped_fields(entity, properties, filters=filters, group_by=group_by)
                definition = properties.get(group_by)
                primary_key = mapping.get("ingestion", {}).get("primary_key", "id")
                normalized = normalize_filters(filters, properties, entity)
                entry["normalized_filters"] = [
                    {"field": item["field"], "operator": item["operator"], "value": item["value"]}
                    for item in normalized
                ]
                with source_lock:
                    reset_source_metrics(source)
                    source_query_started = True
                    groups = source.group_value_counts(
                        table, primary_key=primary_key, group_column=definition["column"], filters=normalized,
                    )
                    source_read = getattr(source, "last_query_metrics", None)
                    source_read = dict(source_read) if source_read else None
                if source_read:
                    entry["source_read"] = dict(source_read)
                total = sum(int(item["count"]) for item in groups)
                result = {
                    "entity": entity, "source": source_info["name"], "data": groups, "count": total,
                    "aggregation": {"operation": "group_count", "group_by": group_by, "value": len(groups),
                                    "exact": True, "total_record_count": total},
                }
                entry.update({"source": source_info["name"], "result_count": total, "group_count": len(groups), "operation": "group_count"})
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                results.append(result)
                trace.append(entry)
                return _json(result)
            except Exception as error:
                source = locals().get("source")
                metrics = getattr(source, "last_query_metrics", None) if source_query_started and source is not None else None
                if metrics:
                    entry["source_read"] = dict(metrics)
                entry["error"] = str(error)
                if isinstance(error, MappedFieldValidationError):
                    entry["field_validation"] = error.details
                entry["duration_ms"] = round((perf_counter() - tool_started) * 1000)
                trace.append(entry)
                return _json(error_payload(error, entity))

        def validation_error_handler(tool_name: str):
            def handle(error: Any) -> str:
                details = "; ".join(
                    f"{'.'.join(str(part) for part in item.get('loc', []))}: {item.get('msg', '格式錯誤')}"
                    for item in error.errors(include_input=False)
                )
                message = f"工具輸入格式錯誤：{details or '欄位不符合工具 schema'}。請修正格式並保留原搜尋條件。"
                trace.append({"tool": tool_name, "operation": "validation", "error": message})
                return _json({"error": message, "tool": tool_name})
            return handle

        for records_tool in (search_schema, search_records, list_records, count_records, group_count_records):
            records_tool.handle_validation_error = validation_error_handler(records_tool.name)

        prompt = render_prompt(
            "query/agent_system",
            planning_context=planning_context,
            schema_context=schema_context or "目前沒有命中 Schema；請先使用 search_schema 查找，再決定是否查資料。",
        ).text
        return create_agent(model=self.model, tools=[search_schema, search_vocabulary, search_records, list_records, count_records, group_count_records], system_prompt=prompt)

    @staticmethod
    def _messages(question: str, history: list[dict[str, str]] | None) -> list[dict[str, str]]:
        messages = []
        total_chars = 0
        for item in (history or [])[-12:]:
            role = item.get("role")
            content = item.get("content")
            if role not in {"user", "assistant"} or not isinstance(content, str):
                continue
            content = content[:6000]
            if total_chars + len(content) > 24000:
                break
            messages.append({"role": role, "content": content})
            total_chars += len(content)
        messages.append({"role": "user", "content": question})
        return messages

    @staticmethod
    def _response(
        trace: list[dict[str, Any]],
        results: list[dict[str, Any]],
        reply: str,
        schema_trace: list[dict[str, Any]] | None = None,
        performance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        schema_trace = schema_trace or []
        reply = _AnswerTextFilter().feed(reply or "").strip() if reply else reply
        source_reads = [item.get("source_read") for item in trace if isinstance(item.get("source_read"), dict)]
        model_calls = list((performance or {}).get("model_calls") or [])
        query_performance = {
            "total_ms": (performance or {}).get("total_ms"),
            "initial_schema_ms": next((item.get("duration_ms") for item in schema_trace if item.get("tool") == "schema_navigation"), 0),
            "schema_search_ms": sum(int(item.get("duration_ms", 0) or 0) for item in schema_trace),
            "agent_runtime_ms": (performance or {}).get("agent_runtime_ms"),
            "model_calls": len(model_calls),
            "model_ms": sum(int(item.get("duration_ms", 0) or 0) for item in model_calls),
            "model_input_tokens": _sum_known(item.get("input_tokens") for item in model_calls),
            "model_output_tokens": _sum_known(item.get("output_tokens") for item in model_calls),
            "model_call_details": model_calls,
            "tool_calls": len(trace),
            "tool_execution_ms": sum(int(item.get("duration_ms", 0) or 0) for item in trace),
            "source_read_ms": sum(int(item.get("duration_ms", 0) or 0) for item in source_reads),
            "source_rows_scanned": sum(int(item.get("rows_scanned", 0) or 0) for item in source_reads),
            "source_cells_read": sum(int(item.get("cells_read", 0) or 0) for item in source_reads),
        }
        logger.info(
            "AI query total_ms=%s model_calls=%d model_ms=%d tool_calls=%d tool_ms=%d input_tokens=%s output_tokens=%s per_call=%s",
            query_performance["total_ms"], query_performance["model_calls"], query_performance["model_ms"],
            query_performance["tool_calls"], query_performance["tool_execution_ms"],
            query_performance["model_input_tokens"], query_performance["model_output_tokens"],
            [item.get("duration_ms") for item in model_calls],
        )
        if not trace:
            if schema_trace:
                response = {
                    "success": True, "type": "chat", "reply": reply or "（沒有回覆內容）",
                    "translated_query": {"tool_calls": [{key: value for key, value in item.items() if key != "query"} for item in schema_trace]},
                    "adaptive_summaries": [
                        {"step_id": f"schema-{index}", "tool": item.get("tool"), "entity": _metadata_step_label(item),
                         "source": "、".join(item.get("entities", [])) or "Schema index", "operation": _metadata_step_operation(item),
                         "result_count": item.get("result_count", 0), "duration_ms": item.get("duration_ms"), "error": item.get("error")}
                        for index, item in enumerate(schema_trace, start=1)
                    ],
                }
                response["query_performance"] = query_performance
                return response
            return {"success": True, "type": "chat", "reply": reply or "（沒有回覆內容）", "query_performance": query_performance}
        grouped = [item for item in results if (item.get("aggregation") or {}).get("operation") == "group_count"]
        # Keep the latest record/count result as the primary table. Grouped
        # statistics are returned separately so a distribution request does
        # not replace the records the user asked to inspect.
        primary_results = [item for item in results if (item.get("aggregation") or {}).get("operation") != "group_count"]
        latest = (primary_results[-1] if primary_results else results[-1]) if results else None
        if latest is not None:
            latest = {**latest, "lineage": {"entities": list(dict.fromkeys(item["entity"] for item in trace if item.get("entity"))), "planner": "react"}}
        response = {
            "success": True,
            "type": "query",
            "reply": reply or "查詢完成。",
            "result": latest,
            "translated_query": {"tool_calls": [{key: value for key, value in item.items() if key in {
                "tool", "entity", "filters", "normalized_filters", "fields", "limit", "offset",
                "operation", "source", "result_count", "source_read", "has_more", "complete", "error", "field_validation", "duration_ms", "retrieval",
                "subquestion_id",
            }} for item in trace] + [{key: value for key, value in item.items() if key in {"tool", "limit", "result_count", "retrieval", "entities", "error", "duration_ms", "subquestion_id"}} for item in schema_trace]},
            "adaptive_summaries": [
                {"step_id": f"schema-{index}", "tool": item.get("tool"), "entity": _metadata_step_label(item),
                 "source": "、".join(item.get("entities", [])) or "Schema index", "operation": _metadata_step_operation(item),
                 "result_count": item.get("result_count", 0), "duration_ms": item.get("duration_ms"), "error": item.get("error")}
                for index, item in enumerate(schema_trace, start=1)
            ] + [
                {"step_id": f"tool-{index}", **item, "handoff": {"allowed": True, "next_relations": []}}
                for index, item in enumerate(trace, start=1)
            ],
        }
        if grouped:
            response["verified_aggregations"] = [
                {**item, "lineage": {"entities": [item["entity"]], "planner": "react"}}
                for item in grouped
            ]
        if schema_trace:
            response["schema_searches"] = schema_trace
        response["query_performance"] = query_performance
        return response

    def _agent_events(
        self,
        agent: Any,
        messages: list[Any],
        timer: "_ModelCallTimer",
        trace: list[dict[str, Any]],
        schema_trace: list[dict[str, Any]],
        *,
        emit_answer: bool = True,
        subquestion_id: str | None = None,
    ):
        """Stream one agent run as safe UI events; the generator returns the final reply text.

        Model chain-of-thought is never forwarded. With ``emit_answer`` off (an
        intermediate sub-question) answer text is collected but not streamed.
        """
        latest_reply = ""
        reported_entries: set[int] = set()
        answer_filter = _AnswerTextFilter()
        streamed_answer = False
        tag = {"subquestion_id": subquestion_id} if subquestion_id else {}
        for mode, update in agent.stream(
            {"messages": messages},
            config={"recursion_limit": AGENT_RECURSION_LIMIT, "callbacks": [timer]},
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                # Model text as it is generated. Text from a turn that ends in a
                # tool call is cleared again below, so only the answer remains.
                if not emit_answer:
                    continue
                chunk = update[0] if isinstance(update, tuple) else update
                if getattr(chunk, "type", "") in {"AIMessageChunk", "ai"} and not getattr(chunk, "tool_call_chunks", None):
                    text = answer_filter.feed(_message_text(chunk))
                    if text:
                        streamed_answer = True
                        yield {"type": "answer_delta", "text": text}
                continue
            if not isinstance(update, dict):
                continue
            for node_update in update.values():
                if not isinstance(node_update, dict):
                    continue
                for message in node_update.get("messages", []):
                    calls = getattr(message, "tool_calls", []) or []
                    if getattr(message, "type", "") == "ai":
                        # One model turn finished; the next turn starts with fresh text.
                        answer_filter = _AnswerTextFilter()
                        if calls and streamed_answer:
                            streamed_answer = False
                            yield {"type": "answer_reset"}
                    for call in calls:
                        args = call.get("args", {})
                        yield {"type": "tool_call", "call_id": call.get("id"), "tool": call.get("name"), "entity": args.get("entity"), "query": args.get("query"), **tag}
                    if getattr(message, "type", "") == "tool":
                        try:
                            observed = json.loads(_message_text(message))
                        except (TypeError, ValueError):
                            observed = {}
                        event_trace = schema_trace if getattr(message, "name", None) == "search_schema" else trace
                        matching = next((item for item in reversed(event_trace) if item.get("tool") == getattr(message, "name", None) and (item.get("entity") == observed.get("entity") or getattr(message, "name", None) == "search_schema") and id(item) not in reported_entries), {})
                        if matching:
                            reported_entries.add(id(matching))
                        yield {
                            "type": "tool_result",
                            "call_id": getattr(message, "tool_call_id", None),
                            "tool": getattr(message, "name", None),
                            "entity": observed.get("entity"),
                            "source": observed.get("source") or matching.get("source") or "、".join(matching.get("entities", [])) or None,
                            "count": observed.get("count", matching.get("result_count")),
                            "has_more": observed.get("has_more", matching.get("has_more")),
                            "complete": observed.get("complete", matching.get("complete")),
                            "entities": matching.get("entities"),
                            "error": observed.get("error") or matching.get("error"),
                            **tag,
                        }
                    elif getattr(message, "type", "") == "ai" and not calls:
                        latest_reply = _message_text(message)
        return latest_reply

    def stream_events(self, question: str, history: list[dict[str, str]] | None = None):
        """Yield safe tool activity and a final response, never model chain-of-thought."""
        if self._pipeline_settings().planner_enabled:
            from app.services.query_pipeline import PlannedQueryRun

            yield from PlannedQueryRun(self, question, history).events()
            return
        yield from self._single_agent_events(question, history)

    def _single_agent_events(self, question: str, history: list[dict[str, str]] | None = None, *, query_started: float | None = None, extra_model_calls: list[dict[str, Any]] | None = None):
        """The original single-agent flow: retrieve schemas for the question, then let one agent answer."""
        query_started = query_started if query_started is not None else perf_counter()
        trace: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        schema_trace: list[dict[str, Any]] = []
        yield {"type": "tool_call", "tool": "schema_navigation", "query": question}
        schema_started = perf_counter()
        initial_schema = self.schema_navigation.search(self._navigation_query(question, history)) if self.schema_navigation else {"schemas": []}
        initial_schema_ms = round((perf_counter() - schema_started) * 1000)
        schema_context = "\n\n".join(item["schema"] for item in initial_schema.get("schemas", []))
        schema_trace.append({"tool": "schema_navigation", "query": question, "result_count": initial_schema.get("count", 0),
                             "retrieval": initial_schema.get("retrieval"), "entities": [item["entity"] for item in initial_schema.get("schemas", [])],
                             "duration_ms": initial_schema_ms})
        yield {"type": "tool_result", "tool": "schema_navigation", "source": "、".join(item["entity"] for item in initial_schema.get("schemas", [])) or "Schema index", "count": initial_schema.get("count", 0)}
        agent = self._make_agent(trace, results, question, schema_context, schema_trace)
        timer = _ModelCallTimer()
        agent_started = perf_counter()
        latest_reply = yield from self._agent_events(agent, self._messages(question, history), timer, trace, schema_trace)
        agent_runtime_ms = round((perf_counter() - agent_started) * 1000)
        response = self._response(
            trace, results, latest_reply, schema_trace,
            {"total_ms": round((perf_counter() - query_started) * 1000), "agent_runtime_ms": agent_runtime_ms,
             "model_calls": [*(extra_model_calls or []), *timer.calls]},
        )
        yield {"type": "complete", "response": response}

    def run(self, question: str, expand_identity_mappings: bool = False, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
        """Run a query to completion with the same pipeline, limits and errors as streaming queries."""
        for event in self.stream_events(question, history):
            if event.get("type") == "complete":
                return event["response"]
        raise RuntimeError("AI query finished without a response")

    @staticmethod
    def _navigation_query(question: str, history: list[dict[str, str]] | None) -> str:
        """Use the current question plus small recent conversational context for pronouns."""
        context = []
        for item in (history or [])[-4:]:
            if item.get("role") == "user" and isinstance(item.get("content"), str):
                context.append(item["content"][:1000])
        return "\n".join([*context, question])[-5000:]
