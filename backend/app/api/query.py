from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from langgraph.errors import GraphRecursionError
from openai import APITimeoutError
from pydantic import BaseModel, Field
import logging
import os
import sqlite3
from contextlib import contextmanager
from time import monotonic
from typing import Any
import json
import yaml

from app.core.config import (
    MAPPING_DIR,
    PROJECT_MAPPING_ROOT,
    PLATFORM_STATE_DATABASE_URL,
)


from app.semantic.mapper import SemanticMapper
from app.services.nl_query_graph import NLQueryGraph
from app.services.graph_projection import GraphProjectionService
from app.services.project_graph_schema import project_graph_groups, project_graph_schema
from app.services.sqlite_semantic_query import SQLiteSemanticQueryService
from app.services.schema_navigation import SchemaNavigationService
from app.services.project_vocabulary import ProjectVocabularyService
from app.services.source_resolution import entity_source_resolver, resolve_entity_source_adapters
from app.services.mapping_relations import mapping_relations, migrate_legacy_relations, represented_legacy_relation_ids
from app.services.mapping_service import MappingService
from app.services.source_diagnostics import source_error_http_exception
from app.repositories.platform_state import PlatformStateRepository
from app.api.auth import authenticate_project_api_key


router = APIRouter(
    prefix="/query",
    tags=["Semantic Query"],
)
external_router = APIRouter(prefix="/api/v1", tags=["External API"])


state_repository = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
logger = logging.getLogger(__name__)
projection_logger = logging.getLogger("uvicorn.error.graph_projection")


# ======================================================
# Semantic Mapping
# ======================================================

def get_mapper(project_id: str | None = None) -> SemanticMapper:
    """Load mappings at request time so saved Builder changes take effect."""
    mapping_dir = PROJECT_MAPPING_ROOT / project_id / "mappings" if project_id else MAPPING_DIR
    mapper = SemanticMapper(mapping_dir, allow_empty=bool(project_id))
    if project_id:
        legacy = state_repository.list_relation_rules(project_id)
        changed = migrate_legacy_relations(mapper, legacy)
        if changed:
            writer = MappingService(mapping_dir)
            for mapping in changed:
                writer.save_mapping(mapping)
        for relation_id in represented_legacy_relation_ids(mapper, legacy):
            state_repository.delete_relation_rule(project_id, relation_id)
    return mapper


def _entity_source_type(project_id: str, entity: str) -> str | None:
    mapper = get_mapper(project_id)
    mapping = mapper.mappings.get(entity)
    source_id = (mapping or {}).get("ingestion", {}).get("source_id")
    source = state_repository.get_source(source_id) if source_id else None
    return source.get("source_type") if source and source.get("project_id") == project_id else None


@contextmanager
def _projection_stage(trace: dict | None, name: str):
    if trace is None:
        yield
        return
    trace["stage"] = name
    started = monotonic()
    try:
        yield
    finally:
        trace["durations"][name] = round((monotonic() - started) * 1000)


def get_projection_service(project_id: str, entities: set[str] | None = None, *, trace: dict | None = None) -> GraphProjectionService:
    """Resolve the project's active source adapters for read-only projection."""
    with _projection_stage(trace, "sources"):
        if state_repository.get_project(project_id) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        sources = [source for source in state_repository.list_sources(project_id) if source["active"]]
        if not sources:
            raise HTTPException(
                status_code=400,
                detail="Add and enable a supported source before exploring this project's graph.",
            )
    with _projection_stage(trace, "mappings"):
        mapper = get_mapper(project_id)
    try:
        with _projection_stage(trace, "adapter"):
            adapters = resolve_entity_source_adapters(mapper, sources, entities=entities)
            return GraphProjectionService(mapper, adapters, state_repository.list_entity_alignments(project_id))
    except HTTPException:
        raise
    except Exception as error:
        source_id = next((mapper.get_entity(entity).get("ingestion", {}).get("source_id") for entity in (entities or set(mapper.mappings)) if entity in mapper.mappings), None)
        source = next((item for item in sources if item["id"] == source_id), None)
        source_type = source["source_type"] if source else (sources[0]["source_type"] if sources else None)
        raise source_error_http_exception(source_type, error, prefix="載入圖譜來源失敗") from error


# ======================================================
# Query Service
# ======================================================

def required_environment(*names: str) -> dict[str, str]:
    values = {name: os.getenv(name) for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise HTTPException(
            status_code=503,
            detail=f"Service is not configured; missing: {', '.join(missing)}",
        )
    return values  # type: ignore[return-value]


def get_nl_graph(project_id: str) -> NLQueryGraph:
    required_environment("MY_MODEL_BASE_URL", "MY_MODEL_NAME")
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    sources = [source for source in state_repository.list_sources(project_id) if source["active"]]
    if not sources:
        raise HTTPException(status_code=400, detail="請先為此專案新增並啟用資料來源。")
    mapper = get_mapper(project_id)
    relations = mapping_relations(mapper)
    alignments = state_repository.list_entity_alignments(project_id)
    return NLQueryGraph(
        mapper=mapper,
        query_service=SQLiteSemanticQueryService(mapper, {}, source_resolver=entity_source_resolver(mapper, sources)),
        project_id=project_id,
        schema_navigation=SchemaNavigationService(
            state_repository, project_id, mapper, relations, alignments,
        ),
        vocabulary_service=ProjectVocabularyService(state_repository, project_id),
        source_profiles=[{key: source.get(key) for key in ("id", "name", "source_type")} for source in sources],
    )


def _audit_query_plan(response: dict[str, Any]) -> dict[str, Any]:
    """Keep filter structure in durable audit history without storing values."""
    translated = response.get("translated_query")
    if not isinstance(translated, dict):
        return {}
    plan = json.loads(json.dumps(translated, ensure_ascii=False, default=str))
    planning = response.get("query_plan")
    if isinstance(planning, dict):
        # Record how the question was planned (shape, attempts, verdict and
        # prompt versions) without the question, sub-question text or values.
        verification = planning.get("verification") if isinstance(planning.get("verification"), dict) else {}
        plan["planning"] = {
            "fallback": bool(planning.get("fallback")),
            "complexity": planning.get("complexity"),
            "sub_questions": [
                {key: item.get(key) for key in ("id", "depends_on", "status", "attempt", "signals")}
                for item in planning.get("sub_questions") or [] if isinstance(item, dict)
            ],
            "table_guess_count": len(planning.get("table_guesses") or []),
            "candidate_tables": [item.get("entity") for item in planning.get("candidate_tables") or [] if isinstance(item, dict)],
            "confirmed_tables": list(planning.get("confirmed_tables") or []),
            "replans": planning.get("replans", 0),
            "verification": {key: verification.get(key) for key in ("status", "unanswered", "source")},
            "budget_exhausted": bool(planning.get("budget_exhausted")),
            "prompts": planning.get("prompts") or [],
        }
    for call in plan.get("tool_calls", []):
        if not isinstance(call, dict):
            continue
        for key in ("filters", "normalized_filters"):
            filters = call.get(key)
            if not isinstance(filters, list):
                continue
            for item in filters:
                if isinstance(item, dict) and "value" in item:
                    item["value"] = "[redacted]"
    return plan


def audit_query(project_id: str, query_kind: str, started: float, response: dict, plan: dict | None = None) -> None:
    result = response.get("result")
    if not isinstance(result, dict):
        result = {}
    lineage = result.get("lineage")
    if not isinstance(lineage, dict):
        lineage = {}
    latest_version = state_repository.latest_mapping_version(project_id)
    state_repository.record_query_audit_event({
        "project_id": project_id, "query_kind": query_kind,
        "mapping_version_id": latest_version["id"] if latest_version else None,
        "sources": lineage.get("entities", []),
        "plan": plan if plan is not None else _audit_query_plan(response),
        "result_count": result.get("count"),
        "duration_ms": round((monotonic() - started) * 1000),
        "error": response.get("error"),
    })


# ======================================================
# Natural Language Query
# ======================================================

class NLQueryRequest(BaseModel):
    question: str
    project_id: str
    expand_identity_mappings: bool = False
    conversation_history: list[dict[str, str]] = Field(default_factory=list, max_length=12)


class ExternalNLQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    expand_identity_mappings: bool = False


class GraphRecordUpdateRequest(BaseModel):
    source_id: Any
    changes: dict[str, Any]
    expected: dict[str, Any] = Field(default_factory=dict)


@contextmanager
def _ai_query_errors():
    try:
        yield
    except APITimeoutError as error:
        raise HTTPException(status_code=504, detail="AI 模型回應逾時，請稍後重試。") from error
    except GraphRecursionError as error:
        raise HTTPException(status_code=504, detail="AI 已達查詢步驟上限，請縮小問題範圍後重試。") from error


@router.post("/ask")
def ask(
    request: NLQueryRequest,
):
    started = monotonic()
    with _ai_query_errors():
        response = get_nl_graph(request.project_id).run(request.question, request.expand_identity_mappings, request.conversation_history)
    audit_query(request.project_id, "ai", started, response)
    return response


@router.post("/ask/stream")
def ask_stream(request: NLQueryRequest):
    started = monotonic()

    def events():
        yield 'data: {"type":"stage","stage":"prepare"}\n\n'
        try:
            with _ai_query_errors():
                graph = get_nl_graph(request.project_id)
                for event in graph.stream_events(request.question, request.conversation_history):
                    if event.get("type") == "complete":
                        audit_query(request.project_id, "ai", started, event["response"])
                    yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        except Exception as error:
            logger.exception("Streaming AI query failed for project %s", request.project_id)
            payload = {"type": "error", "message": str(error.detail) if isinstance(error, HTTPException) else str(error)}
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@external_router.post("/projects/{project_id}/query")
def external_ai_query(project_id: str, body: ExternalNLQueryRequest, request: Request):
    authenticate_project_api_key(request, project_id, "query:ai")
    started = monotonic()
    with _ai_query_errors():
        response = get_nl_graph(project_id).run(body.question, body.expand_identity_mappings)
    audit_query(project_id, "external_ai", started, response)
    return response



@router.get("/audit-events")
def query_audit_events(project_id: str):
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"events": state_repository.list_query_audit_events(project_id)}


# ======================================================
# Semantic Graph Schema
# ======================================================

@router.get("/graph")
def get_graph(project_id: str):

    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    mapping_dir = PROJECT_MAPPING_ROOT / project_id / "mappings"
    return project_graph_schema(state_repository, project_id, mapping_dir, lambda: get_mapper(project_id))


def _graph_groups(project_id: str):
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    directory = PROJECT_MAPPING_ROOT / project_id / "mappings"
    return project_graph_groups(state_repository, project_id, directory, lambda: get_mapper(project_id))


@router.get("/graph/groups")
def get_graph_groups(
    project_id: str,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    selected_group: str | None = Query(default=None, max_length=64),
    model_revision: str | None = Query(default=None, max_length=64),
):
    index = _graph_groups(project_id)
    if model_revision is not None and index.revision != model_revision:
        raise HTTPException(409, "專案模型已變更，請重新載入圖譜。")
    return index.summary(offset, limit, selected_group)


@router.get("/graph/groups/{group_id}")
def get_graph_group_members(
    group_id: str,
    project_id: str,
    model_revision: str,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    entity: str | None = Query(default=None, max_length=200),
):
    index = _graph_groups(project_id)
    if index.revision != model_revision:
        raise HTTPException(409, "專案模型已變更，請重新載入圖譜。")
    if group_id not in index.groups or (entity is not None and index.entity_groups.get(entity) != group_id):
        raise HTTPException(404, "找不到分組或概念。")
    return index.page(group_id, offset, limit, entity)


@router.get("/graph/concepts/search")
def search_graph_concepts(
    project_id: str,
    keyword: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=50),
):
    """Find concept nodes that are not loaded on the graph yet, with the group that holds each one."""
    index = _graph_groups(project_id)
    return {"concepts": index.search_concepts(keyword, limit), "model_revision": index.revision}


@router.get("/graph/vocabulary")
def get_project_vocabulary(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    keyword: str | None = Query(default=None, max_length=200),
):
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return state_repository.list_project_vocabulary(project_id, limit=limit, offset=offset, keyword=keyword)


@router.get("/graph/concepts/{entity}/mapping")
def get_graph_concept_mapping(project_id: str, entity: str):
    """Return one concept's saved Mapping and readable YAML for its graph details panel."""
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    mapper = get_mapper(project_id)
    mapping = mapper.mappings.get(entity)
    if mapping is None:
        raise HTTPException(status_code=404, detail=f"Unknown mapped Entity: {entity}")
    read_settings = None
    source_id = (mapping.get("ingestion") or {}).get("source_id")
    source = state_repository.get_source(source_id) if source_id else None
    if source and source.get("source_type") == "http_json":
        from app.adapters.http_json_source_adapter import HttpJsonSourceAdapter, validate_http_json_config
        config = validate_http_json_config(source.get("config") or {})
        table = (mapping.get("ingestion") or {}).get("source_table")
        resource = next((item for item in config["resources"] if item["name"] == table), None)
        if resource:
            pagination = HttpJsonSourceAdapter._effective_pagination(resource)
            primary_key = (mapping.get("ingestion") or {}).get("primary_key")
            query_parameters = {item["name"] for item in resource.get("api_parameters", []) if item.get("in") == "query"}
            read_settings = {
                "endpoint": resource["path"],
                "records_path": resource["records_path"],
                "pagination_mode": pagination["type"],
                "batch_size": pagination["page_size"],
                "max_pages": pagination["max_pages"],
                "direct_lookup": bool(resource.get("lookup") or primary_key in resource.get("filter_params", {}) or primary_key in query_parameters),
            }
    return {
        "entity": entity,
        "label": mapping.get("label", entity),
        "created_at": (mapping.get("metadata") or {}).get("created_at"),
        "mapping": mapping,
        "read_settings": read_settings,
        "yaml": yaml.safe_dump(mapping, allow_unicode=True, sort_keys=False, default_flow_style=False),
    }


@router.get("/graph/projection")
def get_graph_projection(project_id: str, limit: int = 120):
    """Return a bounded data graph projected from the source using its Mapping."""
    try:
        return get_projection_service(project_id).project(limit)
    except HTTPException:
        raise
    except Exception as error:
        raise source_error_http_exception(None, error, prefix="載入圖譜資料失敗") from error


@router.get("/graph/projection/records")
def get_projection_records(project_id: str, entity: str, limit: int = 50, keyword: str | None = None):
    try:
        return get_projection_service(project_id).records(entity, limit, keyword)
    except HTTPException:
        raise
    except Exception as error:
        raise source_error_http_exception(_entity_source_type(project_id, entity), error, prefix=f"讀取「{entity}」資料失敗") from error


@router.get("/graph/projection/search")
def search_projection_nodes(project_id: str, keyword: str, entity: str | None = None, limit: int = 30, include_group: bool = False):
    try:
        result = get_projection_service(project_id).search(keyword, entity, limit)
        if include_group:
            index = _graph_groups(project_id)
            result["model_revision"] = index.revision
            for node in result["nodes"]:
                node["group"] = index.groups.get(index.entity_groups.get(node["entity"]))
        return result
    except HTTPException:
        raise
    except Exception as error:
        raise source_error_http_exception(_entity_source_type(project_id, entity), error, prefix="搜尋圖譜實例失敗") from error


@router.patch("/graph/projection/records/{entity}")
def update_projection_record(entity: str, request: GraphRecordUpdateRequest, project_id: str):
    if not request.changes or set(request.expected) != set(request.changes):
        raise HTTPException(status_code=400, detail="Provide editable changes and matching expected values for conflict detection")
    try:
        projection = get_projection_service(project_id)
        row = projection.update_record(entity, request.source_id, request.changes, request.expected)
        logger.info("Graph record updated project=%s entity=%s source_id=%s fields=%s", project_id, entity, request.source_id, sorted(request.changes))
        try:
            state_repository.record_graph_edit_audit_event(project_id, entity, request.source_id, sorted(request.changes))
        except Exception:
            logger.exception("Could not persist graph edit audit event project=%s entity=%s", project_id, entity)
        mapping = projection.mapper.get_entity(entity)
        return {"entity": entity, "primary_key": projection._primary_key(mapping), "label": projection._label(entity, mapping, row), "data": row}
    except HTTPException:
        raise
    except Exception as error:
        raise source_error_http_exception(_entity_source_type(project_id, entity), error, prefix="更新圖譜資料失敗") from error


@router.get("/graph/projection/entity")
def get_projection_entity(
    project_id: str,
    entity: str,
    limit: int = Query(default=50, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=50_000),
):
    started = monotonic()
    trace = {"stage": "sources", "durations": {}}
    adapter = None
    result = None
    failure = None
    try:
        service = get_projection_service(project_id, {entity}, trace=trace)
        adapter = service.sources.get(entity)
        with _projection_stage(trace, "rows"):
            result = service.entity_nodes(entity, limit, offset)
        return result
    except HTTPException as error:
        failure = error
        raise
    except Exception as error:
        failure = source_error_http_exception(getattr(adapter, "source_type", None), error, prefix=f"展開「{entity}」失敗")
        raise failure from error
    finally:
        detail = failure.detail if failure and isinstance(failure.detail, dict) else {}
        cause = failure.__cause__ if failure else None
        exception_types = []
        while cause is not None and len(exception_types) < 4:
            exception_types.append(type(cause).__name__)
            cause = cause.__cause__
        log = projection_logger.warning if failure else projection_logger.info
        log(
            "Graph entity expansion project=%r entity=%r offset=%s limit=%s status=%s error_id=%s "
            "source_type=%s snapshot=%s stage=%s phase_ms=%s total_ms=%s returned=%s exceptions=%s",
            project_id, entity, offset, limit, failure.status_code if failure else 200, detail.get("error_id", "-"),
            getattr(adapter, "source_type", "-"), getattr(adapter, "snapshot_status", "-"), trace["stage"],
            trace["durations"], round((monotonic() - started) * 1000),
            len(result["nodes"]) if result is not None else 0, exception_types,
        )


@router.get("/graph/projection/neighbors")
def get_projection_neighbors(project_id: str, entity: str, source_id: str, limit: int = 300):
    try:
        mapper = get_mapper(project_id)
        mapping = mapper.mappings.get(entity)
        if mapping is None:
            raise HTTPException(status_code=404, detail=f"Unknown mapped Entity: {entity}")
        has_outgoing_relation = any(
            relation.get("target", {}).get("entity") in mapper.mappings
            and relation.get("ingestion", {}).get("foreign_key")
            for relation in mapping.get("relations", {}).values()
        )
        has_incoming_relation = any(
            relation.get("target", {}).get("entity") == entity
            and relation.get("ingestion", {}).get("foreign_key")
            for source_mapping in mapper.mappings.values()
            for relation in source_mapping.get("relations", {}).values()
        )
        # There is nothing to expand for a standalone Entity. Avoid re-reading
        # its source just to discover that the Mapping has no relationships.
        if not has_outgoing_relation and not has_incoming_relation:
            return {"nodes": [], "edges": []}
        related_entities = {entity}
        for relation in mapper.get_entity(entity).get("relations", {}).values():
            target = relation.get("target", {}).get("entity")
            if target in mapper.mappings:
                related_entities.add(target)
        for source_entity, source_mapping in mapper.mappings.items():
            if any(relation.get("target", {}).get("entity") == entity for relation in source_mapping.get("relations", {}).values()):
                related_entities.add(source_entity)
        return get_projection_service(project_id, related_entities).neighbors(entity, source_id, limit)
    except HTTPException:
        raise
    except Exception as error:
        raise source_error_http_exception(_entity_source_type(project_id, entity), error, prefix=f"展開「{entity}」節點失敗") from error
