from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import JSONResponse
import base64
import hashlib
import re
import sqlite3
from asyncio import to_thread
from pydantic import BaseModel, Field, field_validator
from pathlib import Path
import shutil
import os
import time
import uuid
import json
import logging
from copy import copy
from types import SimpleNamespace
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import unquote

from app.core.config import (
    SQLITE_DB_PATH,
    MAPPING_DIR,
    PROJECT_MAPPING_ROOT,
    PROJECT_IMPORT_ROOT,
    PLATFORM_STATE_DATABASE_URL,
    DATA_DIR,
)

from app.prompts import render_prompt
from app.semantic.mapper import SemanticMapper

from app.services.ingestion_job import (
    create_job,
    get_job,
)
from typing import Annotated, Any, Literal
from app.semantic.model_revision import model_fingerprint, model_fingerprint_from_mappings
from app.services.mapping_service import (
    MappingService, load_mapping_file, mapping_catalog, mapping_manifest, mapping_write_lock,
    validate_entity_name,
)
from app.services.mapping_yaml import (
    INTERNAL_METADATA, KNOWN_KEYS, MAX_YAML_CHARS, MappingYamlError, clean_mapping,
    column_problems, dump_mappings, mapping_changes, model_errors, parse_mappings, related_entities, shape_errors, source_name_hints,
)
from app.services.project_graph_schema import project_graph_groups, project_graph_schema
from app.services.data_quality import preview_mappings_by_source
from app.services.source_resolution import entity_source_resolver, mapping_table, resolve_entity_source_adapters
from app.services.runtime_credentials import (
    forget_source_password, source_config_with_runtime_password,
    store_source_credential, redact_legacy_source_secrets, source_has_stored_credential,
    ensure_credential_encryption_available,
)
from app.services.entity_alignment import preview_entity_alignment
from app.adapters.source_adapter import create_source_adapter
from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_template_catalog import list_mapping_templates
from app.services.sample_project import SAMPLE_DATABASE, SAMPLE_DESCRIPTION, SAMPLE_MAPPINGS, SAMPLE_NAME
from app.services.mapping_relations import (
    mapping_relations, migrate_legacy_relations, represented_legacy_relation_ids,
)
from app.services.schema_navigation import SchemaNavigationService
from app.services.project_vocabulary import ProjectVocabularyService
from app.services.relation_backfill import find_published_relation_candidates, plan_published_relations
from app.services.data_preflight import (
    profile_table, preview_transformations, propose_import_plan, propose_import_batch_plans,
    relation_candidates, relation_candidates_for_batch, relation_schema_query, select_relation_tables,
    basic_import_mapping, propose_automatic_relations, verify_automatic_relations,
    DEFAULT_RELATION_TABLE_LIMIT, MAX_RELATION_SAMPLE_ROWS,
)
from app.services.uploaded_table_adapter import UploadedTableAdapter, upload_directory
from app.services.upload_header_repair import repair_upload_headers
from app.services.managed_tables import managed_table_store, prepared_dataset_schema
from app.services.prepared_dataset import create_prepared_dataset, prepared_dataset_directory
from app.services.source_diagnostics import inspect_source_schema, source_error_http_exception
from app.api.auth import authenticate_project_api_key, current_user

router = APIRouter(
    prefix="/builder",
    tags=["Knowledge Builder"],
)
external_router = APIRouter(prefix="/api/v1", tags=["External API"])
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_AUTO_BUILD_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_UPLOAD_BASE64_CHARS = ((MAX_UPLOAD_BYTES + 2) // 3) * 4 + 16
MAX_AUTO_BUILD_UPLOAD_BASE64_CHARS = ((MAX_AUTO_BUILD_UPLOAD_BYTES + 2) // 3) * 4 + 16

mapping_service = MappingService(
    MAPPING_DIR
)
state_repository = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
logger = logging.getLogger(__name__)
# ======================================================
# Request Models
# ======================================================

class SourceSchemaRequest(BaseModel):
    source_type: str = "sqlite"
    path: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    project_id: str | None = None

class BuildRequest(BaseModel):
    reset: bool = True
    mode: str = "full"
    source_path: str | None = None
    source_id: str | None = None
    project_id: str | None = None
    validation_scope: str = "project"
    entity_names: list[str] = Field(default_factory=list, max_length=200)

class SourceProfileRequest(BaseModel):
    source_id: str | None = None
    project_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    source_type: str = "sqlite"
    config: dict[str, Any]

class OpenApiPreviewRequest(BaseModel):
    spec_text: str = Field(min_length=1, max_length=1_000_000)
    project_id: str | None = None

class ProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    import_legacy_mappings: bool = False

class MappingYamlRequest(BaseModel):
    yaml_text: str = Field(min_length=1, max_length=MAX_YAML_CHARS)
    # "project": the text is the whole model, so missing concepts are removed.
    # "entities": add or update only the concepts in the text.
    scope: Literal["project", "entities"] = "entities"
    # Source ids found in the text (or "" when missing) -> sources of this project.
    source_map: dict[str, str] = Field(default_factory=dict, max_length=200)
    base_revision: str = Field(min_length=1, max_length=200)

class MappingRequest(BaseModel):
    project_id: str
    entity: str
    label: str | None = None
    description: str | None = Field(default=None, max_length=1200)
    source: dict[str, Any]
    ingestion: dict[str, Any]
    properties: dict[str, Any]
    display_property: str | None = None
    relations: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("entity")
    @classmethod
    def _safe_entity(cls, value: str) -> str:
        return validate_entity_name(value)

class MappingReplaceRequest(BaseModel):
    project_id: str
    mappings: list[MappingRequest] = Field(min_length=1)
    replace_source_id: str | None = None

class SchemaDescriptionRequest(BaseModel):
    entity: str = Field(min_length=1, max_length=160)
    label: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1200)
    properties: dict[str, Any] = Field(default_factory=dict, max_length=100)
    relations: dict[str, Any] = Field(default_factory=dict, max_length=50)

class EntityAlignmentRequest(BaseModel):
    project_id: str
    source_entity: str
    target_entity: str
    source_column: str
    target_column: str
    label: str = "同一概念"
    relation_type: str = "CONCEPT_EQUIVALENT_TO"
    normalization_rule: str = "exact"

class DataPreflightRequest(BaseModel):
    source_id: str
    table: str = Field(min_length=1, max_length=200)
    include_samples: bool = False

class DataPreflightBatchItem(BaseModel):
    kind: str = Field(pattern="^(source|upload)$")
    source_id: str | None = None
    upload_id: str | None = None
    table: str = Field(min_length=1, max_length=200)

class RelationDiscoveryOptions(BaseModel):
    relation_table_limit: int = Field(default=DEFAULT_RELATION_TABLE_LIMIT, ge=1, le=30)
    additional_relation_entities: list[str] = Field(default_factory=list, max_length=30)

class DataPreflightBatchRequest(RelationDiscoveryOptions):
    tables: list[DataPreflightBatchItem] = Field(min_length=1, max_length=20)
    include_samples: bool = False

class AutoBuildSourceRequest(BaseModel):
    ref: str = Field(min_length=1, max_length=80)
    source_id: str | None = None
    name: str | None = Field(default=None, max_length=120)
    source_type: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    tables: list[str] = Field(min_length=1, max_length=20)
    filename: str | None = Field(default=None, max_length=255)
    file_base64: str | None = Field(default=None, max_length=MAX_UPLOAD_BASE64_CHARS)

class GraphGroupRequest(BaseModel):
    kind: Literal["drive", "sheets"]
    key: str = Field(min_length=1, max_length=255)
    label: str = Field(min_length=1, max_length=255)


class AutoBuildRequest(RelationDiscoveryOptions):
    sources: list[AutoBuildSourceRequest] = Field(min_length=1, max_length=20)
    build_mode: Literal["full", "auto_relations"] = "full"
    include_samples: bool = False
    confirmed_relation_ids: list[str] = Field(default_factory=list, max_length=100)
    # Optional per-table override keyed by the stable table ref returned by preflight.
    # Omitted means use the AI recommendations; an explicit empty list disables indexing.
    vocabulary_fields: dict[str, list[str]] = Field(default_factory=dict)
    graph_group: GraphGroupRequest | None = None
    # "repair" renames blank/duplicate upload headers instead of rejecting the table.
    header_policy: Literal["reject", "repair"] = "reject"
    # "skip" leaves out tables that cannot be read or keyed and publishes the rest.
    on_table_error: Literal["fail", "skip"] = "fail"


AUTO_BUILD_HASH_DEFAULTS = {"graph_group": None, "header_policy": "reject", "on_table_error": "fail"}


class RelationBackfillRequest(BaseModel):
    after: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=8, ge=1, le=20)

class DataPreviewRequest(DataPreflightRequest):
    transformations: list[dict[str, Any]] = Field(default_factory=list)
    generate_platform_id: bool = False

class UploadedPreflightRequest(BaseModel):
    table: str = Field(min_length=1, max_length=200)
    include_samples: bool = False

class UploadedPreviewRequest(UploadedPreflightRequest):
    transformations: list[dict[str, Any]] = Field(default_factory=list)
    generate_platform_id: bool = False

class UploadedPrimaryKeyCheckRequest(BaseModel):
    table: str = Field(min_length=1, max_length=200)
    column: str | None = None
    columns: list[str] = Field(default_factory=list)
    transformations: list[dict[str, Any]] = Field(default_factory=list)

class RegisterUploadedSourceRequest(UploadedPreviewRequest):
    entity_name: str = Field(min_length=1, max_length=120)
    key_strategy: str = "snapshot"
    identity_columns: list[str] = Field(default_factory=list)
    confirmed_relation_ids: list[str] = Field(default_factory=list, max_length=30)

class ConfirmSourcePreflightRequest(BaseModel):
    source_id: str
    table: str = Field(min_length=1, max_length=200)
    transformations: list[dict[str, Any]] = Field(default_factory=list)
    entity_name: str = Field(min_length=1, max_length=120)
    key_strategy: str = "snapshot"
    identity_columns: list[str] = Field(default_factory=list)
    confirmed_relation_ids: list[str] = Field(default_factory=list, max_length=30)

class PrimaryKeyCheckRequest(BaseModel):
    source_id: str | None = None
    table: str = Field(min_length=1, max_length=200)
    column: str | None = None
    columns: list[str] = Field(default_factory=list)
    transformations: list[dict[str, Any]] = Field(default_factory=list)

# ======================================================
# Helpers
# ======================================================

def project_mapping_dir(project_id: str) -> Path:
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return PROJECT_MAPPING_ROOT / project_id / "mappings"


def get_mapper(project_id: str | None = None) -> SemanticMapper:
    """
    每次重新建立 mapper。

    原因：
    SemanticMapper 只會在 __init__ 時讀取 YAML。
    未來 Builder 修改 YAML 後，
    如果繼續使用舊 mapper，
    就不會看到新的 mapping。
    """
    mapping_dir = project_mapping_dir(project_id) if project_id else MAPPING_DIR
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


def schedule_schema_navigation_refresh(project_id: str, background_tasks: BackgroundTasks | None, *, mapper: SemanticMapper | None = None) -> dict[str, Any]:
    """Schedule an incremental Schema embedding refresh after Mapping changes."""
    if not os.getenv("MY_EMBEDDING_BASE_URL") or not os.getenv("MY_EMBEDDING_MODEL"):
        return {"status": "lexical_fallback", "indexed": 0, "reason": "embedding_not_configured"}
    if background_tasks is None:
        return {"status": "pending", "indexed": 0, "reason": "query_time_sync"}

    mapper = mapper if mapper is not None else get_mapper(project_id)
    navigation = SchemaNavigationService(
        state_repository,
        project_id,
        mapper,
        mapping_relations(mapper),
        state_repository.list_entity_alignments(project_id),
    )
    background_tasks.add_task(navigation.refresh)
    return {"status": "scheduled", "indexed": 0}


def schedule_project_vocabulary_refresh(
    project_id: str, background_tasks: BackgroundTasks | None, entity_names: list[str] | None = None,
    *, mapper: SemanticMapper | None = None,
) -> dict[str, Any]:
    """Refresh the selected project term table after a Mapping is published."""
    mapper = mapper if mapper is not None else get_mapper(project_id)
    selected = set(entity_names) if entity_names else set(mapper.mappings)
    selected &= set(mapper.mappings)
    if background_tasks is None:
        return {"status": "pending", "indexed": 0, "reason": "background_tasks_unavailable"}
    index_entities = {
        entity for entity in selected
        if any(isinstance(definition, dict) and definition.get("vocabulary_index")
               for definition in (mapper.mappings[entity].get("properties") or {}).values())
    }
    adapters = {}
    refresh_mappings = {entity: dict(mapping) for entity, mapping in mapper.mappings.items()}
    if index_entities:
        try:
            sources = [source for source in state_repository.list_sources(project_id) if source.get("active")]
            adapters = resolve_entity_source_adapters(mapper, sources, entities=index_entities)
            # Older project Mappings may rely on table-based source resolution
            # and have no explicit source_id. Resolve provenance the same way
            # so their terms can be indexed with an accurate source reference.
            for entity in index_entities:
                mapping = refresh_mappings[entity]
                ingestion = dict(mapping.get("ingestion") or {})
                if ingestion.get("source_id"):
                    continue
                table = ingestion.get("source_table") or (mapping.get("source") or {}).get("table")
                declared_type = ingestion.get("source_type")
                for source in sources:
                    if declared_type and source.get("source_type") != declared_type:
                        continue
                    try:
                        candidate = create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
                        if table and table in candidate.table_columns(table):
                            ingestion["source_id"] = source["id"]
                            mapping["ingestion"] = ingestion
                            break
                    except Exception:
                        continue
        except Exception as error:
            logger.exception("Could not resolve vocabulary sources for project %s", project_id)
            return {"status": "failed", "indexed": 0, "reason": type(error).__name__}
    service = ProjectVocabularyService(state_repository, project_id)
    background_tasks.add_task(service.refresh, refresh_mappings, adapters, selected)
    return {"status": "scheduled", "entity_count": len(selected), "embedding_configured": bool(os.getenv("MY_EMBEDDING_BASE_URL") and os.getenv("MY_EMBEDDING_MODEL"))}


def validate_saved_transformations(value: Any) -> dict[str, list[dict[str, str]]]:
    if not isinstance(value, dict):
        raise ValueError("transformations must be an object keyed by table name")
    validated: dict[str, list[dict[str, str]]] = {}
    for table, rules in value.items():
        if not isinstance(table, str) or not isinstance(rules, list):
            raise ValueError("Each transformation table must map to a list of operations")
        validated_rules = []
        for rule in rules:
            if not isinstance(rule, dict) or not isinstance(rule.get("column"), str) or rule.get("operation") not in {"trim_whitespace", "blank_to_null"}:
                raise ValueError("Only trim_whitespace and blank_to_null operations on named columns are supported")
            validated_rules.append({"column": rule["column"], "operation": rule["operation"]})
        validated[table] = validated_rules
    return validated


def _project_mapping_context(project_id: str, mapper: SemanticMapper | None = None) -> list[dict[str, Any]]:
    mappings = mapper.mappings.values() if mapper is not None else get_mapping_service(project_id).list_mappings()
    sources = {item["id"]: item for item in state_repository.list_sources(project_id)}
    return [{"entity": item.get("entity"), "label": item.get("label"),
             "description": item.get("description"),
             "source_id": item.get("ingestion", {}).get("source_id"),
             "source_name": sources.get(item.get("ingestion", {}).get("source_id"), {}).get("name"),
             "table": item.get("ingestion", {}).get("source_table") or item.get("source", {}).get("table"),
             "primary_key": item.get("ingestion", {}).get("primary_key"),
             "fields": sorted({value.get("column", name) for name, value in item.get("properties", {}).items()
                               if isinstance(value, dict) and isinstance(value.get("column", name), str)}),
             "property_mappings": [{"property": name, "source_column": value.get("column", name),
                                    "label": value.get("label"), "type": value.get("type"),
                                    "searchable": value.get("searchable", True)}
                                   for name, value in item.get("properties", {}).items() if isinstance(value, dict)],
             "relations": [{"name": name, "target_entity": relation.get("target", {}).get("entity"),
                            "foreign_key": relation.get("ingestion", {}).get("foreign_key"),
                            "target_key": relation.get("ingestion", {}).get("target_key")}
                           for name, relation in item.get("relations", {}).items()]}
            for item in mappings]


def get_mapping_service(project_id: str) -> MappingService:
    return MappingService(project_mapping_dir(project_id))


def remove_project_entities(project_id: str, entities: set[str]) -> int:
    """Remove entity mappings and metadata that can no longer resolve to them."""
    if not entities:
        return 0
    service = get_mapping_service(project_id)
    with mapping_write_lock(service.mapping_dir):
        remaining = []
        for mapping in service.list_mappings():
            if mapping.get("entity") in entities:
                continue
            mapping = dict(mapping)
            mapping["relations"] = {
                name: relation for name, relation in mapping.get("relations", {}).items()
                if relation.get("target", {}).get("entity") not in entities
            }
            remaining.append(mapping)
        service.replace_all(remaining)
        state_repository.delete_stale_schema_vectors(project_id, [item.get("entity") for item in remaining if item.get("entity")])
        state_repository.delete_project_vocabulary_entities(project_id, [item.get("entity") for item in remaining if item.get("entity")])
        for rule in state_repository.list_relation_rules(project_id):
            if rule.get("source_entity") in entities or rule.get("target_entity") in entities:
                state_repository.delete_relation_rule(project_id, rule["id"])
        for alignment in state_repository.list_entity_alignments(project_id):
            if alignment.get("source_entity") in entities or alignment.get("target_entity") in entities:
                state_repository.delete_entity_alignment(project_id, alignment["id"])
    return len(entities)


def remove_prepared_dataset_storage(project_id: str, dataset_id: str) -> None:
    """Delete a prepared dataset's files and, on PostgreSQL, its schema."""
    import shutil
    shutil.rmtree(prepared_dataset_directory(PROJECT_IMPORT_ROOT, project_id, dataset_id), ignore_errors=True)
    if (store := managed_table_store()) is not None:
        store.drop_schema(prepared_dataset_schema(dataset_id))


def resolve_sqlite_path(
    requested_path: str | None,
) -> Path:

    if requested_path:
        db_path = Path(requested_path)

        if not db_path.is_absolute():
            db_path = Path.cwd() / db_path
    else:
        if SQLITE_DB_PATH is None:
            raise HTTPException(
                status_code=400,
                detail="SQLite path is required. Provide it in the request or SQLITE_DB_PATH.",
            )
        db_path = SQLITE_DB_PATH

    db_path = db_path.resolve()

    allowed_roots = [
        Path(item.strip()).expanduser().resolve()
        for item in os.getenv("SOGAVKG_SQLITE_ALLOWED_ROOTS", "").split(",")
        if item.strip()
    ]
    if allowed_roots and not any(db_path.is_relative_to(root) for root in allowed_roots):
        raise HTTPException(status_code=403, detail="SQLite files must be inside an administrator-approved data directory.")

    if not db_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="SQLite database file was not found or is not a regular file.",
        )

    return db_path


def sources_for_request(request: BuildRequest, fallback_path: Path | None = None) -> list[dict[str, Any]]:
    sources = state_repository.list_sources(request.project_id)
    if request.source_id:
        if not any(source["id"] == request.source_id and source["active"] for source in sources):
            raise HTTPException(status_code=400, detail="Selected source profile is unavailable or disabled")
        return sources
    if fallback_path is None:
        fallback_path = resolve_sqlite_path(request.source_path)
    return [{"id": "__build_source__", "active": True, "source_type": "sqlite", "config": {"path": str(fallback_path)}}] + sources


# ======================================================
# Health
# ======================================================

@router.get("/health")
def builder_health():
    return {
        "status": "ok",
        "service": "knowledge-builder",
    }


# ======================================================
# Source Schema Discovery
# ======================================================

@router.post("/source/schema")
def get_source_schema(request: SourceSchemaRequest):
    try:
        config = dict(request.config)
        if request.source_type == "google_sheets":
            # The data-import page verifies a new source before saving it. Its
            # uploaded Service Account JSON is therefore still in the request
            # as `service_account_json`, while the adapter accepts the parsed
            # in-memory form `service_account_info` (or a credential_ref).
            # Normalize it here without persisting or logging the secret.
            service_account_json = config.pop("service_account_json", None)
            if service_account_json:
                try:
                    service_account_info = (
                        json.loads(service_account_json)
                        if isinstance(service_account_json, str)
                        else service_account_json
                    )
                except (TypeError, json.JSONDecodeError) as error:
                    raise ValueError("Service Account JSON 格式無效，請重新上傳憑證檔。") from error
                if (
                    not isinstance(service_account_info, dict)
                    or service_account_info.get("type") != "service_account"
                    or not service_account_info.get("client_email")
                    or not service_account_info.get("private_key")
                ):
                    raise ValueError("請提供完整的 Google Service Account JSON 憑證檔。")
                config["service_account_info"] = service_account_info
        if request.source_type == "sqlite":
            config["path"] = str(resolve_sqlite_path(request.path or config.get("path")))
    except Exception as error:
        raise source_error_http_exception(request.source_type, error, prefix="來源設定錯誤") from error
    return inspect_source_schema(request.source_type, config)


@router.post("/source/http-json/openapi-preview")
def preview_http_json_openapi(request: OpenApiPreviewRequest):
    from app.services.http_json_openapi import preview_openapi_spec
    try:
        return preview_openapi_spec(request.spec_text)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


# ======================================================
# Existing Semantic Mappings
# ======================================================

@router.get("/projects")
def list_projects(request: Request):
    user = getattr(request.state, "user", None)
    projects = state_repository.list_projects() if not user or user["role"] == "admin" else state_repository.list_user_projects(user["id"])
    source_counts = state_repository.count_sources_by_project()
    activity = state_repository.latest_activity_by_project()
    for project in projects:
        owned_by_user = bool(user and project.get("owner_user_id") == user["id"])
        project.setdefault("access_role", "owner" if owned_by_user else "manager" if user and user["role"] == "admin" else state_repository.project_role(project["id"], user["id"]) if user else None)
        project.setdefault("project_scope", "personal" if owned_by_user else "team")
        project.setdefault("access_teams", [])
        role = project.get("access_role")
        project["can_delete"] = bool(user and (user["role"] == "admin" or role == "owner"))
        project["can_manage_sharing"] = bool(user and (user["role"] == "admin" or role in {"manager", "owner"}))
        project["can_edit"] = bool(user and (user["role"] == "admin" or role in {"manager", "owner", "editor", "member"}))
        project.pop("owner_user_id", None)
        project["source_count"] = source_counts.get(project["id"], 0)
        project["entity_count"] = _project_entity_count(project["id"])
        project["last_activity_at"] = _latest_timestamp(project.get("updated_at"), activity.get(project["id"]), _mapping_files_modified_at(project["id"]))
    projects.sort(key=lambda item: item.get("last_activity_at") or "", reverse=True)
    return {"projects": projects}


def _mapping_files_modified_at(project_id: str) -> str | None:
    """Newest modification time of the project's mapping YAML files, so model edits count as activity."""
    try:
        newest = max((entry.stat().st_mtime for entry in os.scandir(PROJECT_MAPPING_ROOT / project_id / "mappings")
                      if entry.is_file() and entry.name.endswith((".yaml", ".yml"))), default=None)
    except OSError:
        return None
    return datetime.fromtimestamp(newest, timezone.utc).isoformat() if newest else None


def _latest_timestamp(*values: str | None) -> str | None:
    parsed = []
    for value in values:
        if not value:
            continue
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            continue
        parsed.append((moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc), value))
    return max(parsed)[1] if parsed else None


def _project_entity_count(project_id: str) -> int | None:
    """Count mapped data types from the cached YAML manifest; None when the mappings cannot be read."""
    try:
        entries, _ = mapping_catalog(mapping_manifest(PROJECT_MAPPING_ROOT / project_id / "mappings"))
    except (OSError, ValueError):
        return None
    return len(entries)

@router.post("/projects")
def create_project(request: ProjectRequest, http_request: Request):
    user = getattr(http_request.state, "user", None)
    project = state_repository.create_project({"id": str(uuid.uuid4()), "name": request.name, "description": request.description, "owner_user_id": user["id"] if user else None})
    if user:
        state_repository.add_project_member(project["id"], user["id"], "owner")
    if request.import_legacy_mappings:
        get_mapping_service(project["id"]).replace_all(mapping_service.list_mappings())
    return project


@router.post("/sample-projects")
def create_sample_project(http_request: Request, background_tasks: BackgroundTasks = None):
    """Create a ready-to-explore project from the bundled campus asset database and publish it."""
    if not SAMPLE_DATABASE.is_file():
        raise HTTPException(status_code=503, detail="找不到範例資料庫，請聯絡系統管理者。")
    user = getattr(http_request.state, "user", None)
    project_id = str(uuid.uuid4())
    project = state_repository.create_project({"id": project_id, "name": SAMPLE_NAME, "description": SAMPLE_DESCRIPTION, "owner_user_id": user["id"] if user else None})
    if user:
        state_repository.add_project_member(project_id, user["id"], "owner")
    try:
        # Each sample project reads its own copy, so edits never touch the bundled file.
        directory = PROJECT_IMPORT_ROOT / project_id / "sample"
        directory.mkdir(parents=True, exist_ok=True)
        database = directory / SAMPLE_DATABASE.name
        shutil.copyfile(SAMPLE_DATABASE, database)
        source_id = str(uuid.uuid4())
        state_repository.save_source({"id": source_id, "project_id": project_id, "name": "校園設備範例資料庫", "source_type": "sqlite", "config": {"path": str(database)}})
        service = get_mapping_service(project_id)
        for mapping in SAMPLE_MAPPINGS:
            item = json.loads(json.dumps(mapping))
            item["project_id"] = project_id
            item["ingestion"]["source_id"] = source_id
            service.save_mapping(item)
        _publish_build(BuildRequest(project_id=project_id, source_id=source_id), background_tasks)
    except Exception:
        logger.exception("Sample project setup failed")
        shutil.rmtree(PROJECT_IMPORT_ROOT / project_id, ignore_errors=True)
        shutil.rmtree(PROJECT_MAPPING_ROOT / project_id, ignore_errors=True)
        state_repository.delete_project(project_id)
        raise HTTPException(status_code=500, detail="建立範例專案時發生問題，請稍後再試。")
    return project


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, request: Request):
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="請先登入")
    project = state_repository.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="專案不存在")
    if user["role"] != "admin" and not state_repository.can_delete_project(project_id, user["id"]):
        raise HTTPException(status_code=403, detail="只有專案擁有者或管理者可以刪除專案")

    # Stage platform-managed files first so a database failure can restore them.
    # External source systems are never contacted by this operation.
    staged: list[tuple[Path, Path]] = []
    try:
        for root in (PROJECT_MAPPING_ROOT, PROJECT_IMPORT_ROOT, DATA_DIR / "document_pipelines"):
            root_path = root.resolve()
            target = (root_path / project_id).resolve()
            if target.parent != root_path:
                raise HTTPException(status_code=400, detail="專案儲存路徑無效，未執行刪除")
            if target.exists():
                quarantine = root_path / f".sogavkg-delete-{project_id}-{uuid.uuid4().hex}"
                os.replace(target, quarantine)
                staged.append((target, quarantine))
        if not state_repository.delete_project(project_id):
            raise HTTPException(status_code=404, detail="專案不存在")
    except Exception:
        for target, quarantine in reversed(staged):
            if quarantine.exists() and not target.exists():
                os.replace(quarantine, target)
        raise
    for _, quarantine in staged:
        shutil.rmtree(quarantine, ignore_errors=True)
    # Tables the platform wrote into PostgreSQL (prepared datasets, published
    # document records) are dropped only after the project rows are gone.
    if (store := managed_table_store()) is not None:
        store.drop_project(project_id)
    return {"status": "deleted", "project_id": project_id}


@router.get("/templates")
def mapping_templates():
    try:
        return {"templates": list_mapping_templates()}
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=500, detail=f"Could not load Mapping templates: {error}") from error

def _project_context(project_id: str, request: Request | None) -> dict[str, Any]:
    project = state_repository.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    user = getattr(request.state, "user", None) if request else None
    admin = bool(user and user.get("role") == "admin")
    role = None
    if user:
        if admin:
            role = "owner" if project.get("owner_user_id") == user["id"] else "manager"
        else:
            role = getattr(request.state, "project_role", None) or state_repository.project_role(project_id, user["id"])
    project["access_role"] = role
    project["can_manage_sharing"] = admin or role in {"manager", "owner"}
    project["can_edit"] = admin or role in {"member", "editor", "manager", "owner"}
    project.pop("owner_user_id", None)
    version = state_repository.latest_mapping_version(project_id)
    return {
        "project": project,
        "latest_mapping_version": {"version": version["version"], "created_at": version["created_at"]} if version else None,
    }


@router.get("/projects/{project_id}/context")
def project_context(project_id: str, request: Request):
    return _project_context(project_id, request)


@lru_cache(maxsize=32)
def _legacy_version_fingerprint(repository, project_id: str, version: int, created_at: str) -> str | None:
    snapshot = repository.get_mapping_version(project_id, version)
    return model_fingerprint(snapshot["mappings"], snapshot["entity_alignments"]) if snapshot else None


def _project_mapping_catalog(project_id: str):
    directory = project_mapping_dir(project_id)
    if state_repository.list_relation_rules(project_id):
        get_mapper(project_id)
    return mapping_catalog(mapping_manifest(directory))


@router.get("/projects/{project_id}/overview")
def project_overview(project_id: str, request: Request = None):
    context = _project_context(project_id, request)
    entries, fingerprint = _project_mapping_catalog(project_id)
    latest = context["latest_mapping_version"]
    draft_status = "no_draft" if not entries else "unpublished"
    if entries and latest:
        published = state_repository.mapping_version_fingerprint(project_id, latest["version"])
        if published is None:
            published = _legacy_version_fingerprint(state_repository, project_id, latest["version"], latest["created_at"])
        draft = model_fingerprint_from_mappings(fingerprint, state_repository.list_entity_alignments(project_id))
        if published == draft:
            draft_status = "published"
    jobs = state_repository.list_jobs(project_id) if context["project"]["can_edit"] else []
    return {
        **context, "source_count": state_repository.count_sources(project_id), "entity_count": len(entries),
        "relation_count": sum(entry.relation_count for entry in entries), "draft_status": draft_status,
        "latest_job": jobs[0] if jobs else None, "builds": jobs,
    }

# ======================================================
# Mapping YAML editor
# ======================================================

def _mapping_revision(project_id: str) -> str:
    _, fingerprint = _project_mapping_catalog(project_id)
    return model_fingerprint_from_mappings(fingerprint, state_repository.list_entity_alignments(project_id))


def _published_revision(project_id: str, latest: dict[str, Any] | None) -> str | None:
    if not latest:
        return None
    return (state_repository.mapping_version_fingerprint(project_id, latest["version"])
            or _legacy_version_fingerprint(state_repository, project_id, latest["version"], latest["created_at"]))


@router.get("/projects/{project_id}/mapping-yaml")
def get_mapping_yaml(project_id: str, entity: Annotated[str | None, Query(max_length=200)] = None):
    """Return the saved model as editable YAML, whole or for one concept."""
    revision = _mapping_revision(project_id)
    mappings = get_mapping_service(project_id).list_mappings()
    selected = [item for item in mappings if entity is None or item["entity"] == entity]
    if entity is not None and not selected:
        raise HTTPException(status_code=404, detail=f"找不到資料類型「{entity}」。")
    names = {source["id"]: source["name"] for source in state_repository.list_graph_sources(project_id)}
    return {
        "yaml": dump_mappings(selected, names), "revision": revision,
        "entities": [{"entity": item["entity"], "label": item.get("label") or item["entity"]} for item in mappings],
    }


def _yaml_column_reader(sources: list[dict[str, Any]], mappings: dict[str, dict[str, Any]]):
    """Read table columns, contacting an unreachable source only once."""
    by_id = {source["id"]: source for source in sources}
    resolve_legacy = entity_source_resolver(SimpleNamespace(get_entity=mappings.__getitem__), sources)
    adapters: dict[str, Any] = {}
    failures: dict[str, str] = {}

    def read(mapping: dict[str, Any]) -> set[str] | None:
        source_id = (mapping.get("ingestion") or {}).get("source_id")
        table = mapping_table(mapping)
        if not source_id:
            try:
                return resolve_legacy(mapping["entity"]).table_columns(table)
            except Exception as error:
                raise MappingYamlError(f"{mapping['entity']}：沒有指定來源，也找不到含有資料表「{table}」的來源。") from error
        source = by_id.get(source_id)
        if source is None:
            raise MappingYamlError(f"{mapping['entity']}：使用的資料來源已停用或移除。")
        if source_id in failures:
            raise MappingYamlError(failures[source_id])
        try:
            if source_id not in adapters:
                adapters[source_id] = create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
            columns = adapters[source_id].table_columns(table)
        except Exception as error:
            if source["source_type"] in {"uploaded_file", "prepared_dataset", "google_sheets", "http_json"} and isinstance(error, (KeyError, ValueError)):
                raise MappingYamlError(f"{mapping['entity']}：無法從來源「{source['name']}」讀取資料表「{table}」。") from error
            detail = source_error_http_exception(source["source_type"], error, prefix=f"無法讀取來源「{source['name']}」").detail
            failures[source_id] = " ".join(filter(None, (detail["message"], detail.get("action"))))
            raise MappingYamlError(failures[source_id]) from error
        # An API without records has no columns to compare with.
        return None if not columns and source["source_type"] == "http_json" else columns

    return read


def _check_mapping_yaml(project_id: str, body: MappingYamlRequest) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Check edited YAML without saving. Returns the report and the resulting model."""
    revision = _mapping_revision(project_id)
    if revision != body.base_revision:
        raise HTTPException(status_code=409, detail="資料模型在你編輯期間已被更新。請先複製你的內容，重新載入後再修改。")
    report: dict[str, Any] = {"status": "invalid", "errors": [], "warnings": [], "changes": [], "sources_required": [], "sources": []}
    current = {item["entity"]: item for item in get_mapping_service(project_id).list_mappings()}
    try:
        edited = parse_mappings(body.yaml_text)
    except MappingYamlError as error:
        report["errors"] = [str(error)]
        return report, current
    report["errors"] = [message for item in edited for message in shape_errors(item)]
    if report["errors"]:
        return report, current
    for item in edited:
        if unknown := sorted(set(item) - KNOWN_KEYS):
            report["warnings"].append(f"{item['entity']}：系統不使用「{'、'.join(unknown)}」，請確認是否拼錯。")
    incoming = {item["entity"]: clean_mapping(item, project_id) for item in edited}

    # Source ids are private to a project. Unknown ones must be matched by the person.
    sources = state_repository.list_sources(project_id)
    by_id = {source["id"]: source for source in sources}
    active = {source["id"]: source for source in sources if source["active"]}
    names = {source["id"]: source["name"] for source in sources}
    hints = source_name_hints(body.yaml_text)
    required: dict[str, dict[str, Any]] = {}
    for entity, mapping in incoming.items():
        ingestion = mapping["ingestion"]
        source_id = ingestion.get("source_id") or ""
        if source_id in by_id:
            continue
        if not source_id and entity in current and not (current[entity].get("ingestion") or {}).get("source_id"):
            continue  # Older models resolve their source by table name.
        target = active.get(body.source_map.get(source_id, ""))
        item = required.setdefault(source_id, {
            "source_id": source_id, "name": hints.get(source_id), "tables": [], "selected": target["id"] if target else None,
        })
        table = mapping_table(mapping)
        if table and table not in item["tables"]:
            item["tables"].append(table)
        if target:
            mapping["ingestion"] = {**ingestion, "source_id": target["id"], "source_type": target["source_type"]}
    report["sources_required"] = list(required.values())
    report["sources"] = [{key: source[key] for key in ("id", "name", "source_type")} for source in active.values()]
    if any(item["selected"] is None for item in required.values()):
        report["status"] = "sources_required"
        return report, current

    result = dict(incoming) if body.scope == "project" else {**current, **incoming}
    clashes = {}
    for entity in result:
        if (other := clashes.setdefault(entity.lower(), entity)) != entity:
            report["errors"].append(f"資料類型「{entity}」和現有的「{other}」只有大小寫不同，請使用其他代號。")
    # Folders and creation times are not part of the text; keep the stored ones.
    for entity in incoming.keys() & current.keys():
        kept = {key: value for key, value in (current[entity].get("metadata") or {}).items() if key in INTERNAL_METADATA}
        if kept:
            result[entity] = {**result[entity], "metadata": {**(result[entity].get("metadata") or {}), **kept}}
        if result[entity].get("description") is None and current[entity].get("description"):
            # A missing description means "keep" to the mapping writer; here it was deleted.
            result[entity]["description"] = ""
    report["changes"] = mapping_changes(current, result, names)
    removed = {item["entity"] for item in report["changes"] if item["change"] == "removed"}
    changed = {item["entity"] for item in report["changes"]} - removed
    alignments = state_repository.list_entity_alignments(project_id)
    kept_alignments = [item for item in alignments if not {item["source_entity"], item["target_entity"]} & removed]
    if dropped := len(alignments) - len(kept_alignments):
        report["warnings"].append(f"移除資料類型時，會一併移除 {dropped} 筆概念對齊。")

    checked = related_entities(result, kept_alignments, changed)
    pointing_at_removed = {
        entity for entity, mapping in result.items()
        if any((relation.get("target") or {}).get("entity") in removed for relation in (mapping.get("relations") or {}).values())
    }
    report["errors"].extend(model_errors(result, checked | pointing_at_removed))
    for entity in sorted(changed):
        source_id = result[entity]["ingestion"].get("source_id")
        if source_id and source_id not in active:
            report["errors"].append(f"{entity}：來源「{names[source_id]}」已停用，請先到「資料來源」啟用。")
    if not report["errors"]:
        errors, warnings = column_problems(result, kept_alignments, changed, _yaml_column_reader(list(active.values()), result))
        report["errors"].extend(errors)
        report["warnings"].extend(warnings)
    unpublished = _published_revision(project_id, state_repository.latest_mapping_version(project_id)) != revision
    if not report["errors"]:
        report["status"] = "ready" if report["changes"] or unpublished else "unchanged"
    return report, result


@router.post("/projects/{project_id}/mapping-yaml/check")
def check_mapping_yaml(project_id: str, body: MappingYamlRequest):
    return _check_mapping_yaml(project_id, body)[0]


@router.put("/projects/{project_id}/mapping-yaml")
def save_mapping_yaml(project_id: str, body: MappingYamlRequest, background_tasks: BackgroundTasks = None):
    """Save checked YAML and publish it in one step, keeping a restorable version of the previous model."""
    report, result = _check_mapping_yaml(project_id, body)
    if report["status"] != "ready":
        message = {"unchanged": "內容沒有變更。", "sources_required": "請先選擇對應的資料來源。"}.get(
            report["status"], "檢查未通過：" + "；".join(report["errors"][:5]))
        raise HTTPException(status_code=400, detail={**report, "message": message})
    removed = {item["entity"] for item in report["changes"] if item["change"] == "removed"}
    changed = [item["entity"] for item in report["changes"] if item["change"] != "removed"]
    service = get_mapping_service(project_id)
    with mapping_write_lock(service.mapping_dir):
        if _mapping_revision(project_id) != body.base_revision:
            raise HTTPException(status_code=409, detail="資料模型在檢查期間已被更新，請重新載入後再修改。")
        previous = service.list_mappings()
        alignments = state_repository.list_entity_alignments(project_id)
        latest = state_repository.latest_mapping_version(project_id)
        backup = None
        try:
            if previous and report["changes"] and _published_revision(project_id, latest) != body.base_revision:
                # The current draft was never published, so no version holds it yet.
                backup = latest = state_repository.create_mapping_version(
                    project_id, previous, alignments, [], expected_version=latest["version"] if latest else 0)
            service.replace_all(list(result.values()))
            mapper = get_mapper(project_id)
            kept = [item for item in alignments if not {item["source_entity"], item["target_entity"]} & removed]
            version = state_repository.create_mapping_version(
                project_id, list(mapper.mappings.values()), kept, [], expected_version=latest["version"] if latest else 0)
        except Exception as error:
            service.replace_all(previous)
            if isinstance(error, ValueError):
                raise HTTPException(status_code=409, detail="資料模型在儲存期間已被更新，請重新載入後再試。") from error
            raise
        for item in alignments:
            if item not in kept:
                state_repository.delete_entity_alignment(project_id, item["id"])
        if removed:
            state_repository.delete_stale_schema_vectors(project_id, list(mapper.mappings))
            state_repository.delete_project_vocabulary_entities(project_id, list(mapper.mappings))
        _refresh_graph_schema(project_id, mapper)
    source_id = next((item["ingestion"].get("source_id") for item in mapper.mappings.values() if item.get("ingestion")), None)
    published = _finish_published_build(
        BuildRequest(project_id=project_id, source_id=source_id).model_copy(update={"entity_names": changed}),
        background_tasks, mapper, version)
    return {**published, "status": "published", "backup_version": backup, "changes": report["changes"]}


@router.get("/projects/{project_id}/mapping-versions")
def mapping_versions(project_id: str):
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"versions": state_repository.list_mapping_versions(project_id)}

@router.get("/projects/{project_id}/mapping-versions/{version}")
def mapping_version(project_id: str, version: int):
    result = state_repository.get_mapping_version(project_id, version)
    if result is None:
        raise HTTPException(status_code=404, detail="Mapping version not found")
    return result

def _validation_entity_scope(project_id: str, mapper: SemanticMapper, request: BuildRequest) -> tuple[set[str], list[dict[str, Any]]]:
    all_entities = set(mapper.mappings)
    if request.validation_scope == "project":
        return all_entities, state_repository.list_entity_alignments(project_id)
    if request.validation_scope != "affected":
        raise HTTPException(status_code=400, detail="validation_scope must be 'project' or 'affected'")

    requested = set(request.entity_names)
    if not requested and request.source_id:
        requested = {
            entity for entity, mapping in mapper.mappings.items()
            if mapping.get("ingestion", {}).get("source_id") == request.source_id
        }
    unknown = requested - all_entities
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown mapped Entity: {', '.join(sorted(unknown))}")
    if not requested:
        raise HTTPException(status_code=400, detail="Affected validation requires entity_names or a source_id with saved mappings")

    # Include only direct, explicitly configured relation/alignment partners of
    # changed mappings. Unrelated project sources stay out of source resolution.
    checked = set(requested)
    for entity, mapping in mapper.mappings.items():
        for relation in mapping.get("relations", {}).values():
            target = relation.get("target", {}).get("entity")
            if entity in requested or target in requested:
                checked.add(entity)
                if target in all_entities:
                    checked.add(target)
    alignments = state_repository.list_entity_alignments(project_id)
    relevant_alignments = [item for item in alignments if item["source_entity"] in requested or item["target_entity"] in requested]
    for item in relevant_alignments:
        checked.update({item["source_entity"], item["target_entity"]} & all_entities)
    return checked, relevant_alignments


@router.post("/projects/{project_id}/validate-mappings")
def validate_mappings(project_id: str, request: BuildRequest):
    return _validate_mappings(project_id, request)


def _validate_mappings(project_id: str, request: BuildRequest, mapper: SemanticMapper | None = None):
    if request.project_id and request.project_id != project_id:
        raise HTTPException(status_code=400, detail="Body project_id must match the URL project")
    request = request.model_copy(update={"project_id": project_id})
    mapper = mapper if mapper is not None else get_mapper(project_id)
    checked_entities, alignments = _validation_entity_scope(project_id, mapper, request)
    errors: list[str] = []
    warnings: list[str] = []
    if not mapper.mappings:
        errors.append("At least one mapped entity is required")

    # Validate project Mapping structure before opening any source connection.
    for entity in sorted(checked_entities):
        mapping = mapper.get_entity(entity)
        ingestion = mapping.get("ingestion", {})
        table = ingestion.get("source_table") or mapping.get("source", {}).get("table")
        if not table:
            errors.append(f"{entity}: source_table is required")
        if not ingestion.get("primary_key"):
            errors.append(f"{entity}: primary_key is required")
        properties = mapping.get("properties", {})
        for name, definition in properties.items():
            if not isinstance(definition, dict) or not definition.get("column"):
                errors.append(f"{entity}.{name}: mapped source column is required")
        display_property = mapping.get("display_property")
        if display_property and display_property not in properties:
            errors.append(f"{entity}: display_property '{display_property}' is not mapped")
        for name, relation in mapping.get("relations", {}).items():
            target = relation.get("target", {}).get("entity")
            foreign_key = relation.get("ingestion", {}).get("foreign_key")
            target_key = relation.get("ingestion", {}).get("target_key")
            if target not in mapper.mappings:
                errors.append(f"{entity}.{name}: target entity '{target}' does not exist")
            if not foreign_key:
                errors.append(f"{entity}.{name}: foreign_key is required")
            if not target_key and target in mapper.mappings:
                target_key = mapper.get_entity(target).get("ingestion", {}).get("primary_key")
            if not target_key:
                errors.append(f"{entity}.{name}: target_key is required")
            display = relation.get("display", {}).get("property")
            if display and target in mapper.mappings and display not in mapper.get_entity(target).get("properties", {}):
                errors.append(f"{entity}.{name}: display property '{display}' is not mapped on {target}")

    if request.validation_scope == "project":
        for alignment in alignments:
            source_entity, target_entity = alignment["source_entity"], alignment["target_entity"]
            if source_entity not in mapper.mappings or target_entity not in mapper.mappings:
                errors.append(f"Concept alignment: {source_entity} ↔ {target_entity} references an unknown Entity")
        return {"valid": not errors, "errors": errors, "warnings": warnings,
                "checked_entities": sorted(checked_entities), "source_rows_scanned": False}

    try:
        source_adapters = resolve_entity_source_adapters(
            mapper, sources_for_request(request), entities=checked_entities,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    columns_by_entity: dict[str, set[str]] = {}
    for entity in sorted(checked_entities):
        mapping = mapper.get_entity(entity)
        table = mapping.get("ingestion", {}).get("source_table") or mapping.get("source", {}).get("table")
        if not table:
            continue
        try:
            columns = source_adapters[entity].table_columns(table)
            columns_by_entity[entity] = columns
        except Exception as error:
            errors.append(f"{entity}: source table '{table}' cannot be read: {error}")
            continue
        primary_key = mapping.get("ingestion", {}).get("primary_key", "id")
        if primary_key not in columns:
            errors.append(f"{entity}: primary_key '{primary_key}' does not exist in {table}")
        for name, definition in mapping.get("properties", {}).items():
            column = definition.get("column") if isinstance(definition, dict) else None
            if column not in columns:
                errors.append(f"{entity}.{name}: column '{column}' does not exist")
        for name, relation in mapping.get("relations", {}).items():
            target = relation.get("target", {}).get("entity")
            foreign_key = relation.get("ingestion", {}).get("foreign_key")
            if target not in mapper.mappings or target not in checked_entities:
                continue
            if foreign_key not in columns:
                errors.append(f"{entity}.{name}: foreign_key '{foreign_key}' does not exist")
            target_mapping = mapper.get_entity(target)
            target_table = target_mapping.get("ingestion", {}).get("source_table")
            target_key = relation.get("ingestion", {}).get("target_key") or target_mapping.get("ingestion", {}).get("primary_key", "id")
            target_columns = columns_by_entity.get(target)
            if target_columns is None and target_table:
                try:
                    target_columns = source_adapters[target].table_columns(target_table)
                    columns_by_entity[target] = target_columns
                except Exception as error:
                    errors.append(f"{entity}.{name}: cannot read target table {target_table!r}: {error}")
                    continue
            if target_columns is not None and target_key not in target_columns:
                errors.append(f"{entity}.{name}: target_key '{target_key}' does not exist in {target_table}")

    for alignment in alignments:
        source_entity, target_entity = alignment["source_entity"], alignment["target_entity"]
        if source_entity not in mapper.mappings or target_entity not in mapper.mappings:
            errors.append(f"Concept alignment: {source_entity} ↔ {target_entity} references an unknown Entity")
            continue
        for entity, column in ((source_entity, alignment["source_column"]), (target_entity, alignment["target_column"])):
            mapping = mapper.get_entity(entity)
            table = mapping.get("ingestion", {}).get("source_table")
            columns = columns_by_entity.get(entity)
            if columns is None and entity in source_adapters and table:
                try:
                    columns = source_adapters[entity].table_columns(table)
                    columns_by_entity[entity] = columns
                except Exception as error:
                    errors.append(f"Concept alignment {source_entity} ↔ {target_entity}: {error}")
                    continue
            if columns is not None and column not in columns:
                errors.append(f"Concept alignment {source_entity} ↔ {target_entity}: column '{column}' does not exist in {table}")

    warnings.append("本次只檢查 Mapping 設定與本次異動／直接關聯來源的欄位；全表主鍵唯一性及關聯值匹配未重新掃描。")
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "checked_entities": sorted(checked_entities), "source_rows_scanned": False}

@router.post("/projects/{project_id}/build-preview")
def build_preview(project_id: str, request: BuildRequest):
    if request.project_id and request.project_id != project_id:
        raise HTTPException(status_code=400, detail="Body project_id must match the URL project")
    request = request.model_copy(update={"project_id": project_id})
    mapper = get_mapper(project_id)
    entities, _ = _validation_entity_scope(project_id, mapper, request)
    try:
        source_adapters = resolve_entity_source_adapters(mapper, sources_for_request(request), entities=entities)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"entities": preview_mappings_by_source(mapper, source_adapters, entities=entities), "checked_entities": sorted(entities)}

@router.post("/projects/{project_id}/mapping-versions/{version}/restore")
def restore_mapping_version(project_id: str, version: int):
    snapshot = state_repository.get_mapping_version(project_id, version)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Mapping version not found")
    service = get_mapping_service(project_id)
    with mapping_write_lock(service.mapping_dir):
        previous = service.list_mappings()
        service.replace_all(snapshot["mappings"])
        try:
            state_repository.replace_entity_alignments(project_id, snapshot["entity_alignments"])
        except Exception:
            service.replace_all(previous)
            raise
    return {"status": "restored_to_draft", "project_id": project_id, "version": version, "mapping_count": len(snapshot["mappings"])}

@router.get("/sources")
def list_sources(
    project_id: str | None = None,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    keyword: Annotated[str, Query(max_length=200)] = "",
    active_only: bool = False,
):
    if limit is None:
        return {"sources": [redact_legacy_source_secrets(source) for source in state_repository.list_sources(project_id)]}
    if not project_id:
        raise HTTPException(status_code=400, detail="分頁查詢需要指定專案。")
    sources, total = state_repository.list_source_page(
        project_id, limit=limit, offset=offset, keyword=keyword.strip(), active_only=active_only,
    )
    return {"sources": [redact_legacy_source_secrets(source) for source in sources],
            "total": total, "limit": limit, "offset": offset}


@router.get("/projects/{project_id}/source-usage")
def source_usage(project_id: str, source_ids: Annotated[list[str], Query(min_length=1, max_length=100)]):
    entries, _ = _project_mapping_catalog(project_id)
    bindings = {source_id: [] for source_id in source_ids}
    for entry in entries:
        if entry.source_id in bindings:
            bindings[entry.source_id].append({"entity": entry.entity, "label": entry.label})
    return {"bindings": bindings}


@router.post("/sources")
def save_source(request: SourceProfileRequest):
    if request.project_id and state_repository.get_project(request.project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    existing = state_repository.get_source(request.source_id) if request.source_id else None
    if request.source_id and existing is None:
        raise HTTPException(status_code=404, detail="Source profile not found")
    if existing and existing.get("project_id") != request.project_id:
        raise HTTPException(status_code=400, detail="A source profile cannot be moved between projects")
    if existing and existing["source_type"] != request.source_type:
        raise HTTPException(status_code=400, detail="Create a new source profile to change its source type")
    secret_value = None
    secret_type = None
    if request.source_type == "sqlite" and existing and existing["config"].get("managed_schema"):
        # A platform-written table in PostgreSQL has no file path to edit.
        config = {key: value for key, value in existing["config"].items() if key in {"managed_schema", "managed_table"}}
    elif request.source_type == "sqlite":
        config = {"path": str(resolve_sqlite_path(request.config.get("path")))}
    elif request.source_type == "postgresql":
        required = {"host", "database", "username"}
        if missing := required - request.config.keys():
            raise HTTPException(status_code=400, detail=f"PostgreSQL config is missing: {', '.join(sorted(missing))}")
        secret_value = request.config.get("password") or None
        secret_type = "postgres_password"
        if not request.config.get("credential_ref") and not secret_value and not (existing and source_has_stored_credential(existing)):
            raise HTTPException(status_code=400, detail="請提供 PostgreSQL 密碼，或設定伺服器 credential_ref 環境變數名稱。")
        config = {key: request.config[key] for key in ("host", "port", "database", "username", "credential_ref") if key in request.config}
    elif request.source_type == "google_sheets":
        required = {"spreadsheet_id"}
        if missing := required - request.config.keys():
            raise HTTPException(status_code=400, detail=f"Google Sheets config is missing: {', '.join(sorted(missing))}")
        secret_value = request.config.get("service_account_json") or None
        secret_type = "google_service_account"
        credential_source_id = request.config.get("credential_source_id")
        if credential_source_id and not secret_value:
            credential_source = state_repository.get_source(credential_source_id)
            if not credential_source or credential_source.get("project_id") != request.project_id or credential_source.get("source_type") != "google_sheets":
                raise HTTPException(status_code=400, detail="找不到此專案可使用的 Google 試算表憑證來源。")
            try:
                credential_config = source_config_with_runtime_password(credential_source)
            except Exception as error:
                raise source_error_http_exception("google_sheets", error, prefix="讀取共用憑證失敗") from error
            if credential_config.get("service_account_info"):
                secret_value = json.dumps(credential_config["service_account_info"], ensure_ascii=False)
            elif credential_config.get("credential_ref"):
                request.config["credential_ref"] = credential_config["credential_ref"]
            else:
                raise HTTPException(status_code=400, detail="選取的資料來源沒有可共用的 Google 憑證。")
        if secret_value:
            try:
                parsed = json.loads(secret_value) if isinstance(secret_value, str) else secret_value
            except (TypeError, json.JSONDecodeError) as error:
                raise HTTPException(status_code=400, detail="Service Account 憑證必須是有效的 JSON。") from error
            if not isinstance(parsed, dict) or parsed.get("type") != "service_account" or not parsed.get("client_email") or not parsed.get("private_key"):
                raise HTTPException(status_code=400, detail="請提供完整的 Google Service Account JSON 憑證檔。")
            secret_value = json.dumps(parsed, ensure_ascii=False)
        if not request.config.get("credential_ref") and not secret_value and not (existing and source_has_stored_credential(existing)):
            raise HTTPException(status_code=400, detail="請上傳 Service Account JSON 憑證，或設定伺服器 credential_ref 環境變數名稱。")
        config = {"spreadsheet_id": request.config["spreadsheet_id"]}
        if request.config.get("credential_ref"):
            config["credential_ref"] = request.config["credential_ref"]
    elif request.source_type == "http_json":
        from app.adapters.http_json_source_adapter import validate_http_json_config
        try:
            config = validate_http_json_config(request.config)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        credential = request.config.get("api_credential")
        auth_type = config["auth_type"]
        secret_type = "http_api_credential"
        if auth_type == "none" and credential is not None:
            raise HTTPException(status_code=400, detail="驗證方式為無驗證時，不應提供 API 憑證。")
        if credential is not None:
            if not isinstance(credential, dict):
                raise HTTPException(status_code=400, detail="HTTP JSON API 憑證格式必須是 JSON 物件。")
            if auth_type == "bearer" and not str(credential.get("token") or "").strip():
                raise HTTPException(status_code=400, detail="請輸入 Bearer Token。")
            if auth_type == "api_key" and not str(credential.get("api_key") or "").strip():
                raise HTTPException(status_code=400, detail="請輸入 API Key。")
            if auth_type == "basic" and (not str(credential.get("username") or "").strip() or not str(credential.get("password") or "").strip()):
                raise HTTPException(status_code=400, detail="請輸入 Basic 帳號與密碼。")
            secret_value = json.dumps(credential, ensure_ascii=False)
        has_existing_credential = bool(existing and source_has_stored_credential(existing))
        auth_changed = bool(existing and existing.get("config", {}).get("auth_type", "none") != auth_type)
        if auth_type != "none" and not secret_value and (not has_existing_credential or auth_changed):
            raise HTTPException(status_code=400, detail="請輸入此 HTTP JSON API 所需的憑證。")
    elif request.source_type == "uploaded_file":
        upload_id = request.config.get("upload_id")
        if not upload_id or not request.project_id:
            raise HTTPException(status_code=400, detail="Uploaded file source requires project_id and upload_id")
        metadata, adapter = _uploaded_import(request.project_id, upload_id)
        table_names = {table["name"] for table in adapter.inspect_schema().get("tables", [])}
        table_name = request.config.get("table_name")
        if table_name and table_name not in table_names:
            raise HTTPException(status_code=400, detail=f"Uploaded file does not contain table {table_name!r}")
        config = {"project_id": request.project_id, "upload_id": upload_id, "table_name": table_name,
                  "upload_name": metadata.get("name")}
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported source type: {request.source_type}")
    if existing:
        for setting in ("transformations", "sync_policy"):
            if setting in request.config:
                config[setting] = request.config[setting]
            elif setting in existing["config"]:
                config[setting] = existing["config"][setting]
        if "transformations" in config:
            try:
                config["transformations"] = validate_saved_transformations(config["transformations"])
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        source_id = request.source_id
    else:
        source_id = str(uuid.uuid4())
    if secret_value:
        if not request.project_id:
            raise HTTPException(status_code=400, detail="儲存來源密碼或 Google 憑證時必須指定 project_id。")
        try:
            ensure_credential_encryption_available()
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
    source = state_repository.save_source({
        "id": source_id,
        "project_id": request.project_id,
        "name": request.name,
        "source_type": request.source_type,
        "config": config,
    })
    # A reference is an explicit switch of credential source. Remove an older
    # encrypted secret so it cannot silently take precedence over the selected
    # environment variable in the runtime adapter.
    if existing and not secret_value and config.get("credential_ref"):
        if request.source_type == "postgresql":
            forget_source_password(source_id)
        elif request.source_type == "google_sheets":
            state_repository.delete_source_credential(source_id, "google_service_account")
    if existing and request.source_type == "http_json" and config.get("auth_type") == "none" and not secret_value:
        state_repository.delete_source_credential(source_id, "http_api_credential")
    if secret_value and secret_type:
        try:
            store_source_credential(source, secret_type, secret_value if isinstance(secret_value, str) else json.dumps(secret_value, ensure_ascii=False))
        except (RuntimeError, ValueError) as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
    if request.source_type == "uploaded_file":
        metadata_path = upload_directory(PROJECT_IMPORT_ROOT, request.project_id, config["upload_id"]) / "metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        source_ids = set(metadata.get("source_ids", []))
        if metadata.get("source_id"):
            source_ids.add(metadata["source_id"])
        source_ids.add(source["id"])
        metadata["source_ids"] = sorted(source_ids)
        metadata.setdefault("source_id", source["id"])
        metadata["registered_at"] = datetime.now(timezone.utc).isoformat()
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    return redact_legacy_source_secrets(source)


@router.put("/sources/{source_id}")
def update_source(source_id: str, request: SourceProfileRequest):
    existing = state_repository.get_source(source_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Source profile not found")
    if request.project_id != existing["project_id"]:
        raise HTTPException(status_code=400, detail="A source profile cannot be moved between projects")
    if request.source_type != existing["source_type"]:
        raise HTTPException(status_code=400, detail="Create a new source profile to change its source type")
    return save_source(request.model_copy(update={"source_id": source_id}))


@router.post("/sources/{source_id}/schema")
def inspect_saved_source(source_id: str, project_id: str):
    source = state_repository.get_source(source_id)
    if not source or source.get("project_id") != project_id:
        raise HTTPException(status_code=404, detail="Source profile not found")
    try:
        config = source_config_with_runtime_password(source)
    except Exception as error:
        raise source_error_http_exception(source["source_type"], error, prefix="來源憑證錯誤") from error
    return inspect_source_schema(source["source_type"], config)


def _preflight_adapter(project_id: str, source_id: str):
    source = state_repository.get_source(source_id)
    if not source or source.get("project_id") != project_id:
        raise HTTPException(status_code=404, detail="Source profile not found in this project")
    if not source.get("active"):
        raise HTTPException(status_code=400, detail="Enable the source before running data preflight")
    try:
        adapter = create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
    except Exception as error:
        raise source_error_http_exception(source["source_type"], error, prefix="連線來源失敗") from error
    return source, adapter


def _relation_candidates_for_project(project_id: str, selected_source_id: str, table: str, adapter, *, uploaded: bool = False) -> list[dict[str, Any]]:
    if uploaded:
        imports = list_project_imports(project_id)["imports"]
        project_sources = [{"id": item["id"], "name": item.get("name"), "source_type": "uploaded_file", "prepared_sources": item.get("prepared_sources", {})} for item in imports]
        project_sources.extend({"id": item["id"], "name": item.get("name"), "source_type": item.get("source_type")} for item in state_repository.list_sources(project_id) if item.get("active") and item.get("source_type") != "uploaded_file")
    else:
        project_sources = [{"id": item["id"], "name": item.get("name"), "source_type": item.get("source_type")} for item in state_repository.list_sources(project_id) if item.get("active")]

    def adapter_factory(item):
        if item["id"] == selected_source_id and uploaded:
            return adapter
        if item["source_type"] == "uploaded_file":
            return _uploaded_import(project_id, item["id"])[1]
        source = state_repository.get_source(item["id"])
        if source is None or source.get("project_id") != project_id or not source.get("active"):
            raise ValueError("Related source is unavailable")
        try:
            return create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
        except Exception as error:
            raise source_error_http_exception(source["source_type"], error, prefix=f"連線關聯來源「{source.get('name', item['id'])}」失敗") from error

    candidates = relation_candidates(selected_source_id, table, adapter, project_sources, adapter_factory)
    mappings = get_mapping_service(project_id).list_mappings()
    for candidate in candidates:
        target_source_ids = {candidate["target_source_id"]}
        target_profile = next((item for item in project_sources if item["id"] == candidate["target_source_id"]), None)
        if target_profile and target_profile["source_type"] == "uploaded_file":
            prepared = target_profile.get("prepared_sources", {}).get(candidate["target_table"], [])
            target_source_ids.update(item.get("source_id") for item in prepared if item.get("source_id"))
        matches = [item for item in mappings
                   if (item.get("ingestion", {}).get("source_table") or item.get("source", {}).get("table")) == candidate["target_table"]
                   and (item.get("ingestion", {}).get("source_id") in target_source_ids or (not item.get("ingestion", {}).get("source_id") and len([mapping for mapping in mappings if (mapping.get("ingestion", {}).get("source_table") or mapping.get("source", {}).get("table")) == candidate["target_table"]]) == 1))]
        candidate["target_entity"] = matches[0].get("entity") if len(matches) == 1 else None
        candidate["target_entity_label"] = (matches[0].get("label") or matches[0].get("entity")) if len(matches) == 1 else None
        candidate["target_mapping_exists"] = len(matches) == 1
    return candidates


def _confirmed_relation_intents(project_id: str, selected_source_id: str, table: str, adapter, relation_ids: list[str], *, uploaded: bool = False) -> list[dict[str, Any]]:
    if not relation_ids:
        return []
    if len(relation_ids) != len(set(relation_ids)):
        raise ValueError("同一個關係候選不可重複確認")
    candidates = _relation_candidates_for_project(project_id, selected_source_id, table, adapter, uploaded=uploaded)
    by_id = {item["candidate_id"]: item for item in candidates}
    missing = set(relation_ids) - set(by_id)
    if missing:
        raise ValueError("部分關係候選已變更或無法再讀取；請重新檢查資料")
    intents = []
    for candidate_id in relation_ids:
        item = by_id[candidate_id]
        intents.append({
            "candidate_id": candidate_id,
            "source_table": table,
            "foreign_key": item["source_column"],
            "target_source_id": item["target_source_id"],
            "target_source_name": item.get("target_source_name"),
            "target_table": item["target_table"],
            "target_key": item["target_column"],
            "target_entity": item.get("target_entity"),
            "target_mapping_exists": item.get("target_mapping_exists", False),
            "target_column_is_primary_key": item.get("target_column_is_primary_key", False),
            "analysis_scope": item.get("analysis_scope", "sample"),
            "source_coverage": item["source_coverage"],
        })
    return intents


@router.post("/projects/{project_id}/data-preflight")
def data_import_preflight(project_id: str, body: DataPreflightRequest):
    """Profile a source table and request non-mutating AI/import suggestions."""
    source, adapter = _preflight_adapter(project_id, body.source_id)
    try:
        profile = profile_table(adapter, body.table)
    except Exception as error:
        raise source_error_http_exception(source["source_type"], error, prefix=f"讀取資料表「{body.table}」失敗") from error
    try:
        candidates = _relation_candidates_for_project(project_id, body.source_id, body.table, adapter)
        suggestions, model_used = propose_import_plan(profile, candidates, body.include_samples, _project_mapping_context(project_id), adapter=adapter)
        public_profile = {key: value for key, value in profile.items() if not key.startswith("_")}
        default_transforms = [
            {"operation": item["operation"], "column": item["column"]}
            for item in suggestions.get("cleanup_suggestions", []) if item.get("apply_by_default") is True
        ]
        preview = preview_transformations(profile["_sample_rows"], default_transforms, suggestions.get("primary_key", {}).get("generate_platform_id", False))
        return {
            "project_id": project_id, "source": {"id": source["id"], "name": source["name"], "source_type": source["source_type"]},
            "profile": public_profile, "relation_candidates": candidates, "suggestions": suggestions,
            "preview": {"read_only": True, "rows": preview, "original_rows": profile["preview_rows"], "transformations": default_transforms},
            "model_used": model_used,
            "notice": "這是唯讀預覽，尚未套用或寫回任何資料；預覽 ID 不會保存，也不保證重新同步時維持不變。",
        }
    except (KeyError, RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail={"code": "IMPORT_PREVIEW_FAILED", "message": "無法建立資料整理預覽。", "action": "請確認資料表欄位與 Mapping 設定後重試。", "retryable": False}) from error


@router.post("/projects/{project_id}/data-preflight/batch")
def data_import_batch_preflight(project_id: str, body: DataPreflightBatchRequest):
    """Analyze only explicitly selected tables and compare them with each other and existing Mappings."""
    return _data_import_batch_preflight(project_id, body)


def _data_import_batch_preflight(project_id: str, body: DataPreflightBatchRequest, *, auto_relations: bool = False,
                                 mapper: SemanticMapper | None = None, skipped: list[dict[str, Any]] | None = None,
                                 timings: dict[str, float] | None = None):
    """Profile the selected tables and propose Mappings.

    When ``skipped`` is a list, a table that cannot be read or snapshotted is appended
    there and left out instead of failing the whole batch. ``timings`` receives seconds per step.
    """
    timings = timings if timings is not None else {}
    step_started = time.perf_counter()
    seen: set[tuple[str, str, str]] = set()
    profiles: list[dict[str, Any]] = []
    result_sources: dict[str, dict[str, Any]] = {}
    adapters_by_source: dict[str, Any] = {}
    adapters_by_ref: dict[str, Any] = {}
    active_source_type = "unknown"
    try:
        for item in body.tables:
            original_identifier = item.upload_id if item.kind == "upload" else item.source_id
            try:
                identifier = item.upload_id if item.kind == "upload" else item.source_id
                if not identifier:
                    raise ValueError(f"{item.kind} 類型需要提供對應的來源 ID")
                unique_key = (item.kind, identifier, item.table)
                if unique_key in seen:
                    raise ValueError(f"重複選取資料表：{item.table}")
                seen.add(unique_key)
                if item.kind == "upload":
                    active_source_type = "uploaded_file"
                    metadata, adapter = _uploaded_import(project_id, identifier)
                    source_info = {"id": identifier, "name": metadata.get("name", identifier), "source_type": "uploaded_file"}
                else:
                    source_info = state_repository.get_source(identifier)
                    if not source_info or source_info.get("project_id") != project_id:
                        raise ValueError("資料來源不存在於所選專案")
                    if not source_info.get("active"):
                        raise ValueError(f"資料來源「{source_info.get('name', identifier)}」尚未啟用")
                    adapter = adapters_by_source.get(identifier)
                    if adapter is None:
                        active_source_type = source_info["source_type"]
                        try:
                            adapter = create_source_adapter(source_info["source_type"], source_config_with_runtime_password(source_info))
                        except Exception as error:
                            raise source_error_http_exception(active_source_type, error, prefix=f"連線資料來源「{source_info.get('name', identifier)}」失敗") from error
                if item.kind == "upload" and identifier in adapters_by_source:
                    adapter = adapters_by_source[identifier]
                active_source_type = source_info["source_type"]
                try:
                    profile = profile_table(adapter, item.table)
                except Exception as error:
                    raise source_error_http_exception(active_source_type, error, prefix=f"讀取資料表「{item.table}」失敗") from error
                ref = f"{item.kind}:{identifier}:{item.table}"
                if auto_relations:
                    plan = basic_import_mapping(profile, adapter)
                    if plan["review_status"] == "changes_required" and source_info["source_type"] in {
                        "sqlite", "postgresql", "google_sheets", "uploaded_file", "prepared_dataset",
                    }:
                        declared_foreign_keys = profile["declared_foreign_keys"]
                        try:
                            snapshot = _create_prepared_source(
                                project_id, item.table, adapter, plan["entity"]["name"], "snapshot", [], [],
                                {"kind": item.kind, "source_id": identifier, "source_type": source_info["source_type"],
                                 "name": source_info["name"]},
                                automatic_snapshot_columns=[column["name"] for column in profile["columns"]],
                            )
                            source_info = snapshot["source"]
                            adapter = create_source_adapter(source_info["source_type"], source_info["config"])
                            profile = profile_table(adapter, item.table)
                        except Exception as error:
                            raise source_error_http_exception(active_source_type, error, prefix=f"建立「{item.table}」的資料快照失敗") from error
                        profile["declared_foreign_keys"] = declared_foreign_keys
                        profile["snapshot_identity"] = {
                            "original_source_id": identifier, "source_id": source_info["id"],
                            "primary_key": snapshot["dataset"]["primary_key"], "sync_policy": "snapshot",
                        }
                        identifier = source_info["id"]
                profile.update({"ref": ref, "source_id": identifier, "source_name": source_info.get("name"), "kind": item.kind})
                profiles.append(profile)
                adapters_by_ref[ref] = adapter
                result_sources[ref] = {"kind": item.kind, "id": identifier, "name": source_info.get("name"), "source_type": source_info.get("source_type"), "table": item.table}
                adapters_by_source[identifier] = adapter
            except Exception as error:
                if skipped is None:
                    raise
                detail = error.detail if isinstance(error, HTTPException) else None
                message = (detail.get("message") or str(detail)) if isinstance(detail, dict) else str(detail if detail is not None else error)
                skipped.append({"source_id": original_identifier, "table": item.table,
                                "code": (detail.get("code") if isinstance(detail, dict) else None) or "AUTO_BUILD_TABLE_FAILED",
                                "message": message[:500]})
                continue
        timings["profile"] = round(time.perf_counter() - step_started, 3)
        if not profiles:
            return {"project_id": project_id, "results": [], "model_used": False, "relation_discovery": {},
                    "automatic_status": None, "relation_outcomes": []}

        basic_plans = {
            profile["ref"]: basic_import_mapping(profile, adapters_by_ref[profile["ref"]]) for profile in profiles
        } if auto_relations else {}
        keys_ready = all(plan["review_status"] != "changes_required" for plan in basic_plans.values())
        targets = [{
            "source_id": profile["source_id"], "source_name": profile["source_name"], "table": profile["table"],
            "columns": [item["name"] for item in profile["columns"]],
            "rows": profile["_sample_rows"], "total_rows": profile["total_rows"],
            "primary_key": profile.get("primary_key_assessment", {}).get("column"),
        } for profile in profiles]
        mappings = _project_mapping_context(project_id, mapper)
        all_sources = {item["id"]: item for item in state_repository.list_sources(project_id) if item.get("active")}
        imported_tables = {(profile["source_id"], profile["table"]) for profile in profiles}
        eligible = [
            mapping for mapping in mappings
            if mapping["source_id"] in all_sources and mapping["table"]
            and (mapping["source_id"], mapping["table"]) not in imported_tables
        ]
        requested_entities = set(body.additional_relation_entities)
        reserved_entities = {mapping["entity"] for mapping in mappings}
        if unknown := requested_entities - reserved_entities:
            raise HTTPException(status_code=400, detail={
                "code": "RELATION_ENTITY_UNKNOWN", "message": "指定的候選 Entity 不在這個專案。",
                "entities": sorted(unknown),
            })
        step_started = time.perf_counter()
        rankings, retrieval = ([[] for _ in profiles], "not_needed")
        if eligible and keys_ready:
            mapper = mapper if mapper is not None else get_mapper(project_id)
            navigation = SchemaNavigationService(state_repository, project_id, mapper, mapping_relations(mapper),
                                                 state_repository.list_entity_alignments(project_id))
            rankings, retrieval = navigation.rank_batch([relation_schema_query(profile) for profile in profiles])
        selections = {
            profile["ref"]: (
                select_relation_tables(profile, eligible, ranking, requested_entities, body.relation_table_limit)
                if keys_ready else {}
            )
            for profile, ranking in zip(profiles, rankings)
        }
        timings["relation_ranking"] = round(time.perf_counter() - step_started, 3)
        step_started = time.perf_counter()
        allowed_targets = {profile["ref"]: {} for profile in profiles}
        columns_by_table: dict[tuple[str, str], set[str]] = {}
        mappings_by_table: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for mapping in eligible:
            entity = mapping["entity"]
            table_key = (mapping["source_id"], mapping["table"])
            mappings_by_table.setdefault(table_key, []).append(mapping)
            for ref, selection in selections.items():
                if entity in selection:
                    allowed_targets[ref].setdefault(table_key, set()).update(selection[entity])
                    columns_by_table.setdefault(table_key, set()).update(selection[entity])

        failed_tables = set()
        for (source_id, table), columns in columns_by_table.items():
            source = all_sources[source_id]
            try:
                adapter = adapters_by_source.get(source_id)
                if adapter is None:
                    adapter = create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
                    adapters_by_source[source_id] = adapter
                available = columns & set(adapter.table_columns(table))
                if not available:
                    failed_tables.add((source_id, table))
                    continue
                read_sample = getattr(adapter, "query_rows", None) or adapter.fetch_rows
                rows = read_sample(table, columns=available, limit=MAX_RELATION_SAMPLE_ROWS)
            except Exception:
                logger.warning("Unable to sample relation table project=%s source=%s table=%s", project_id, source_id, table)
                failed_tables.add((source_id, table))
                continue
            table_mappings = mappings_by_table[(source_id, table)]
            mapping = table_mappings[0] if len(table_mappings) == 1 else {}
            targets.append({
                "source_id": source_id, "source_name": source.get("name"), "table": table,
                "columns": sorted(available), "rows": rows, "existing_mapping": True,
                "primary_key": mapping.get("primary_key"), "entity": mapping.get("entity"), "label": mapping.get("label"),
            })

        selected_entities = set().union(*(set(selection) for selection in selections.values()))
        candidates_by_ref = relation_candidates_for_batch(profiles, targets, allowed_targets)
        timings["relation_sampling"] = round(time.perf_counter() - step_started, 3)
        step_started = time.perf_counter()
        selected_mappings = [mapping for mapping in eligible if mapping["entity"] in selected_entities]
        automatic = None
        relation_outcomes = []
        if auto_relations:
            suggestions_by_ref = basic_plans
            automatic = propose_automatic_relations(
                profiles, suggestions_by_ref, candidates_by_ref, body.include_samples, selected_mappings,
            )
            model_used = automatic == "complete"
            timings["ai"] = round(time.perf_counter() - step_started, 3)
            step_started = time.perf_counter()
            if automatic != "unavailable" and keys_ready:
                relation_outcomes = verify_automatic_relations(
                    profiles, suggestions_by_ref, candidates_by_ref, adapters_by_source,
                )
            timings["relation_verification"] = round(time.perf_counter() - step_started, 3)
        else:
            suggestions_by_ref, model_used = propose_import_batch_plans(
                profiles, candidates_by_ref, body.include_samples, selected_mappings,
                adapters_by_ref=adapters_by_ref, reserved_entities=sorted(reserved_entities),
                relation_tables_by_ref={ref: sorted(selection) for ref, selection in selections.items()},
            )
            timings["ai"] = round(time.perf_counter() - step_started, 3)
        relation_discovery = {
            "retrieval": retrieval, "top_k": body.relation_table_limit,
            "existing_table_count": len(mappings_by_table),
            "candidate_table_count": len(columns_by_table),
            "sampled_table_count": len(columns_by_table) - len(failed_tables),
            "unavailable_tables": [
                {"source_id": source_id, "source_name": all_sources[source_id].get("name"), "table": table}
                for source_id, table in sorted(failed_tables)
            ],
            "unavailable_requested_entities": sorted(requested_entities - {mapping["entity"] for mapping in eligible}),
        }
        results = []
        for profile in profiles:
            ref = profile["ref"]
            suggestions = suggestions_by_ref[ref]
            transforms = [{"operation": item["operation"], "column": item["column"]} for item in suggestions.get("cleanup_suggestions", []) if item.get("apply_by_default") is True]
            public_profile = {key: value for key, value in profile.items() if not key.startswith("_") and key not in {"source_id", "source_name", "kind", "ref"}}
            preview_rows = preview_transformations(profile["_sample_rows"], transforms, suggestions.get("primary_key", {}).get("generate_platform_id", False))
            results.append({
                "ref": ref, "source": result_sources[ref], "profile": public_profile,
                "relation_candidates": candidates_by_ref[ref], "suggestions": suggestions,
                "relation_discovery": {
                    "candidate_tables": [{"source_id": source_id, "table": table, "sampled": (source_id, table) not in failed_tables}
                                         for source_id, table in sorted(allowed_targets[ref])],
                    "overlap_found": bool(candidates_by_ref[ref]),
                },
                "preview": {"read_only": True, "rows": preview_rows, "original_rows": profile["preview_rows"], "transformations": transforms},
            })
        return {"project_id": project_id, "results": results, "model_used": model_used, "relation_discovery": relation_discovery,
                "automatic_status": automatic, "relation_outcomes": relation_outcomes,
                "notice": "只分析本次選取的資料表與專案既有 Mapping 結構；這是唯讀預覽，不會修改來源資料。"}
    except HTTPException:
        raise
    except (KeyError, RuntimeError, ValueError, StopIteration) as error:
        raise HTTPException(status_code=400, detail={"code": "IMPORT_SELECTION_INVALID", "message": "無法準備這批資料表。", "action": "請確認來源、資料表名稱與目前使用者的專案權限。", "retryable": False}) from error


def _store_auto_build_upload(project_id: str, filename: str, content: bytes | bytearray, *,
                             repair_headers: bool = False) -> dict[str, Any]:
    safe_name = unquote(filename).replace("\\", "/").split("/")[-1].strip()
    suffix = Path(safe_name).suffix.lower()
    if not safe_name or suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(status_code=400, detail="上傳檔案只支援 CSV、TSV 或 XLSX")
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413 if content else 400, detail="檔案不可為空，且單一檔案上限為 20 MB")
    import_id = str(uuid.uuid4())
    directory = upload_directory(PROJECT_IMPORT_ROOT, project_id, import_id)
    source_dir = directory / "original"
    source_dir.mkdir(parents=True, exist_ok=False)
    stored_name = f"source{suffix}"
    path = source_dir / stored_name
    path.write_bytes(content)
    table_name = Path(safe_name).stem[:120] or "table"
    header_repairs = []
    if repair_headers:
        try:
            header_repairs = repair_upload_headers(path)
        except Exception:
            # Leave the stored copy untouched; the parser below reports the real problem.
            logger.warning("Header repair failed for an auto-build upload in project %s", project_id)
            path.write_bytes(content)
            header_repairs = []
        if header_repairs:
            (directory / f"header_repair_original{suffix}").write_bytes(content)
            if suffix != ".xlsx":
                header_repairs = [{**item, "table": table_name} for item in header_repairs]
    try:
        adapter = UploadedTableAdapter.from_upload(directory, stored_name, table_name=table_name if suffix != ".xlsx" else None)
        schema = adapter.inspect_schema()
    except (ValueError, OSError, sqlite3.Error) as error:
        shutil.rmtree(directory, ignore_errors=True)
        raise source_error_http_exception("uploaded_file", error, prefix="無法讀取上傳檔案") from error
    metadata = {"id": import_id, "project_id": project_id, "name": safe_name[:255], "stored_name": stored_name,
                "extension": suffix, "table_name": table_name if suffix != ".xlsx" else None,
                "size_bytes": len(content), "created_at": datetime.now(timezone.utc).isoformat(),
                "tables": [{"name": table["name"], "row_count": table["row_count"], "columns": [column["name"] for column in table["columns"]], "header_issues": table["header_issues"]} for table in schema["tables"]]}
    if header_repairs:
        metadata["header_repairs"] = header_repairs
    (directory / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    return metadata


def _auto_build_public_tables(plans: list[dict[str, Any]], include_samples: bool) -> list[dict[str, Any]]:
    if include_samples:
        return plans
    public = []
    for plan in plans:
        item = dict(plan)
        profile = dict(item.get("profile") or {})
        profile.pop("preview_rows", None)
        profile["columns"] = [{key: value for key, value in column.items() if key != "sample_values"}
                              for column in profile.get("columns", [])]
        item["profile"] = profile
        item["relation_candidates"] = [{key: value for key, value in candidate.items() if key != "sample_matches"}
                                        for candidate in item.get("relation_candidates", [])]
        item.pop("preview", None)
        public.append(item)
    return public


@external_router.post("/projects/{project_id}/auto-build")
def external_auto_build(project_id: str, body: AutoBuildRequest, request: Request, background_tasks: BackgroundTasks):
    """Review selected sources with the same preflight used by the UI, then publish safe Mappings."""
    authenticate_project_api_key(request, project_id, "ingestion:write")
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    attempt_id = request.headers.get("Idempotency-Key")
    if attempt_id is None:
        return _external_auto_build(project_id, body, background_tasks)
    if not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
        raise HTTPException(status_code=400, detail="Idempotency-Key must contain 32 lowercase hexadecimal characters")
    # Existing idempotency receipts were hashed before these optional fields were added.
    excluded = {name for name, default in AUTO_BUILD_HASH_DEFAULTS.items() if getattr(body, name) == default}
    hash_payload = body.model_dump_json(exclude=excluded or None)
    digest = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()
    if not state_repository.claim_auto_build_attempt(project_id, attempt_id, digest):
        attempt = state_repository.get_auto_build_attempt(project_id, attempt_id)
        if attempt is None:
            raise HTTPException(status_code=404, detail="Auto-build attempt not found")
        if attempt["request_hash"] != digest:
            raise HTTPException(status_code=409, detail="Idempotency-Key is already bound to a different request")
        return JSONResponse(attempt["response"] or {"status": "in_progress"},
                            status_code=attempt["http_status"] or 202)
    try:
        result = _external_auto_build(project_id, body, background_tasks, attempt_id=attempt_id)
    except Exception as error:
        recorded = state_repository.get_auto_build_attempt(project_id, attempt_id)
        if recorded and recorded["response"] and recorded["response"].get("status") == "published":
            logger.exception("Auto-build follow-up failed after publication for attempt %s", attempt_id)
            return recorded["response"]
        status = error.status_code if isinstance(error, HTTPException) else 500
        detail = error.detail if isinstance(error, HTTPException) and isinstance(error.detail, dict) else {}
        saved_detail = {"code": detail.get("code") or "AUTO_BUILD_FAILED", "error_id": detail.get("error_id")}
        if status == 404 and detail.get("code") == "AUTO_BUILD_SOURCE_NOT_FOUND":
            saved_detail.update(message=detail["message"], missing_sources=detail["missing_sources"])
        if status == 409 and detail.get("code") == "MAPPING_CHANGED_DURING_BUILD":
            saved_detail.update(message=detail["message"], retryable=True)
        state_repository.finish_auto_build_attempt(project_id, attempt_id, status, {
            "detail": saved_detail,
        })
        raise
    receipt = {key: value for key, value in result.items() if key not in {"tables", "required_changes", "relations_for_review"}}
    if "required_changes" in result:
        receipt["required_changes"] = [
            {
                "table": change["table"], "primary_key": {
                    key: value for key, value in change["primary_key"].items() if key in {"column", "suggested_column_name",
                                                                                         "action", "generate_platform_id"}
                },
            } for change in result["required_changes"]
        ]
    if "relations_for_review" in result:
        receipt["relations_for_review"] = [
            {key: item.get(key) for key in ("table", "candidate_id")} for item in result["relations_for_review"]
        ]
    state_repository.finish_auto_build_attempt(project_id, attempt_id, 200, receipt)
    return result


@external_router.get("/projects/{project_id}/auto-build/attempts/{attempt_id}")
def get_external_auto_build_attempt(project_id: str, attempt_id: str, request: Request):
    authenticate_project_api_key(request, project_id, "ingestion:write")
    if not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
        raise HTTPException(status_code=400, detail="Invalid auto-build attempt ID")
    attempt = state_repository.get_auto_build_attempt(project_id, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail={"code": "AUTO_BUILD_ATTEMPT_NOT_FOUND"})
    if attempt["response"] is None:
        return {"status": "in_progress"}
    return {"status": "finished", "http_status": attempt["http_status"], "response": attempt["response"]}


def _external_auto_build(project_id: str, body: AutoBuildRequest, background_tasks: BackgroundTasks, *, attempt_id: str | None = None):
    auto_relations = body.build_mode == "auto_relations"
    if auto_relations and body.confirmed_relation_ids:
        raise HTTPException(status_code=400, detail="auto_relations 模式由系統驗證關係，請省略 confirmed_relation_ids。")

    service = get_mapping_service(project_id)
    with mapping_write_lock(service.mapping_dir):
        base_mapper = get_mapper(project_id)
        base_manifest = mapping_manifest(service.mapping_dir)
        base_version = state_repository.latest_mapping_version(project_id)
        base_alignments = state_repository.list_entity_alignments(project_id)
    existing_mappings = list(base_mapper.mappings.values())
    if unknown := set(body.additional_relation_entities) - {mapping["entity"] for mapping in existing_mappings}:
        raise HTTPException(status_code=400, detail={
            "code": "RELATION_ENTITY_UNKNOWN", "message": "指定的候選 Entity 不在這個專案。",
            "entities": sorted(unknown),
        })

    skip_failed = body.on_table_error == "skip"
    repair_headers = body.header_policy == "repair"
    timings: dict[str, float] = {}
    started = time.perf_counter()
    table_items: list[DataPreflightBatchItem] = []
    source_results: list[dict[str, Any]] = []
    skipped_tables: list[dict[str, Any]] = []
    table_refs: dict[tuple[str, str], str] = {}
    seen_refs: set[str] = set()
    total_upload_bytes = 0
    selected_table_count = 0
    total_upload_encoded_chars = 0
    saved_sources = {}
    missing_sources = []
    for source_input in body.sources:
        if source_input.ref in seen_refs:
            raise HTTPException(status_code=400, detail=f"來源 ref 重複：{source_input.ref}")
        seen_refs.add(source_input.ref)
        if len(set(source_input.tables)) != len(source_input.tables):
            raise HTTPException(status_code=400, detail=f"來源「{source_input.ref}」有重複資料表")
        selected_table_count += len(source_input.tables)
        if selected_table_count > 20:
            raise HTTPException(status_code=400, detail="一次自動建置最多選取 20 張資料表")
        if source_input.source_id:
            source = state_repository.get_source(source_input.source_id)
            if not source:
                missing_sources.append({"ref": source_input.ref, "source_id": source_input.source_id})
                continue
            if source.get("project_id") != project_id:
                raise HTTPException(status_code=404, detail=f"來源「{source_input.ref}」不存在於此專案")
            if not source.get("active"):
                raise HTTPException(status_code=400, detail=f"來源「{source.get('name')}」尚未啟用")
            saved_sources[source_input.ref] = source
    if missing_sources:
        raise HTTPException(status_code=404, detail={
            "code": "AUTO_BUILD_SOURCE_NOT_FOUND",
            "message": "此批次部分已保存的來源不存在，請重新提供這些來源。",
            "missing_sources": missing_sources,
        })

    def skip(source_input, tables, error):
        detail = error.detail if isinstance(error, HTTPException) else None
        if isinstance(detail, dict):
            code, message = detail.get("code") or "AUTO_BUILD_TABLE_FAILED", detail.get("message") or str(detail)
        elif isinstance(error, HTTPException):
            code, message = "AUTO_BUILD_TABLE_FAILED", str(detail)
        else:
            logger.warning("Auto-build skipped source %s in project %s: %s", source_input.ref, project_id, type(error).__name__)
            code, message = "AUTO_BUILD_TABLE_FAILED", f"{type(error).__name__}: {error}"[:500]
        skipped_tables.append({"ref": source_input.ref, "filename": source_input.filename, "tables": list(tables),
                               "code": code, "message": str(message)[:500]})

    # Read and check every upload before registering any source, so a bad file
    # can no longer leave earlier files of the same batch registered without a Mapping.
    stored_uploads: list[tuple[Any, dict[str, Any], list[str]]] = []
    try:
        for source_input in body.sources:
            if source_input.source_id or source_input.source_type != "uploaded_file":
                continue
            metadata = None
            try:
                if not source_input.filename or not source_input.file_base64:
                    raise HTTPException(status_code=400, detail=f"上傳來源「{source_input.ref}」需要 filename 與 file_base64")
                if len(source_input.file_base64) > ((MAX_UPLOAD_BYTES + 2) // 3) * 4 + 16:
                    raise HTTPException(status_code=413, detail="上傳檔案單一檔案上限為 20 MB")
                if total_upload_encoded_chars + len(source_input.file_base64) > MAX_AUTO_BUILD_UPLOAD_BASE64_CHARS:
                    raise HTTPException(status_code=413, detail="單次自動建置的上傳檔案合計不可超過 50 MB")
                try:
                    file_content = base64.b64decode(source_input.file_base64, validate=True)
                except (ValueError, base64.binascii.Error) as error:
                    raise HTTPException(status_code=400, detail=f"來源「{source_input.ref}」的 file_base64 格式錯誤") from error
                if total_upload_bytes + len(file_content) > MAX_AUTO_BUILD_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="單次自動建置的上傳檔案合計不可超過 50 MB")
                metadata = _store_auto_build_upload(project_id, source_input.filename, file_content, repair_headers=repair_headers)
                total_upload_encoded_chars += len(source_input.file_base64)
                total_upload_bytes += len(file_content)
                table_names = {item["name"] for item in metadata["tables"]}
                missing_tables = set(source_input.tables) - table_names
                invalid_headers = [item["name"] for item in metadata["tables"] if item["name"] in source_input.tables and
                                   (item.get("header_issues", {}).get("blank_headers") or item.get("header_issues", {}).get("duplicate_headers"))]
                if not skip_failed:
                    if missing_tables:
                        raise HTTPException(status_code=400, detail=f"上傳檔案缺少資料表：{', '.join(sorted(missing_tables))}")
                    if invalid_headers:
                        raise HTTPException(status_code=400, detail={"code": "SOURCE_HEADERS_INVALID", "message": "上傳資料表有空白或重複欄名，無法安全建立 Mapping。", "tables": invalid_headers})
                if missing_tables:
                    skipped_tables.append({"ref": source_input.ref, "filename": source_input.filename,
                                           "tables": sorted(missing_tables), "code": "AUTO_BUILD_TABLE_NOT_FOUND",
                                           "message": "上傳檔案缺少這些資料表。"})
                if invalid_headers:
                    skipped_tables.append({"ref": source_input.ref, "filename": source_input.filename,
                                           "tables": invalid_headers, "code": "SOURCE_HEADERS_INVALID",
                                           "message": "上傳資料表有空白或重複欄名，無法安全建立 Mapping。"})
                usable = [table for table in source_input.tables if table not in missing_tables and table not in invalid_headers]
                if not usable:
                    shutil.rmtree(upload_directory(PROJECT_IMPORT_ROOT, project_id, metadata["id"]), ignore_errors=True)
                    continue
                stored_uploads.append((source_input, metadata, usable))
            except Exception as error:
                if metadata is not None:
                    shutil.rmtree(upload_directory(PROJECT_IMPORT_ROOT, project_id, metadata["id"]), ignore_errors=True)
                if not skip_failed:
                    raise
                skip(source_input, source_input.tables, error)
    except Exception:
        for _, metadata, _ in stored_uploads:
            shutil.rmtree(upload_directory(PROJECT_IMPORT_ROOT, project_id, metadata["id"]), ignore_errors=True)
        raise
    uploads_by_ref = {source_input.ref: (metadata, usable) for source_input, metadata, usable in stored_uploads}

    for source_input in body.sources:
        try:
            if source_input.source_id:
                source = saved_sources[source_input.ref]
                source_ids = {table: source["id"] for table in source_input.tables}
                source_results.append({"ref": source_input.ref, "source_id": source_input.source_id, "name": source.get("name"), "source_type": source.get("source_type"), "tables": source_input.tables})
            elif source_input.source_type == "uploaded_file":
                if source_input.ref not in uploads_by_ref:
                    continue
                metadata, usable = uploads_by_ref[source_input.ref]
                source_ids = {}
                registered_sources = []
                for table in usable:
                    registered = save_source(SourceProfileRequest(project_id=project_id,
                        name=f"{source_input.name or metadata['name']} · {table}", source_type="uploaded_file",
                        config={"upload_id": metadata["id"], "table_name": table}))
                    source_ids[table] = registered["id"]
                    registered_sources.append({"table": table, "source_id": registered["id"]})
                result = {"ref": source_input.ref, "upload_id": metadata["id"], "name": metadata["name"], "tables": registered_sources}
                if metadata.get("header_repairs"):
                    result["header_repairs"] = metadata["header_repairs"]
                source_results.append(result)
            else:
                if not source_input.source_type or not source_input.name:
                    raise HTTPException(status_code=400, detail=f"新來源「{source_input.ref}」需要 name 與 source_type")
                registered = save_source(SourceProfileRequest(project_id=project_id, name=source_input.name,
                    source_type=source_input.source_type, config=source_input.config))
                source_ids = {table: registered["id"] for table in source_input.tables}
                source_results.append({"ref": source_input.ref, "source_id": registered["id"], "name": registered["name"], "source_type": registered["source_type"], "tables": source_input.tables})
        except Exception as error:
            if not skip_failed:
                raise
            skip(source_input, source_input.tables, error)
            continue
        for table, source_id in source_ids.items():
            table_items.append(DataPreflightBatchItem(kind="source", source_id=source_id, table=table))
            table_refs[(source_id, table)] = source_input.ref
    timings["uploads"] = round(time.perf_counter() - started, 3)

    def skipped_response():
        return {"build_mode": body.build_mode, "status": "skipped", "project_id": project_id, "sources": source_results,
                "skipped_tables": skipped_tables, "entities": [], "timings": timings,
                "notice": "這批資料表都無法處理，已全部略過；沒有建立或發布 Mapping。"}

    if not table_items:
        return skipped_response()

    preflight_request = DataPreflightBatchRequest(
        tables=table_items, include_samples=body.include_samples, relation_table_limit=body.relation_table_limit,
        additional_relation_entities=body.additional_relation_entities,
    )
    preflight_skipped: list[dict[str, Any]] | None = [] if skip_failed else None
    preflight_started = time.perf_counter()
    preflight = _data_import_batch_preflight(project_id, preflight_request, auto_relations=auto_relations, mapper=base_mapper,
                                             skipped=preflight_skipped, timings=timings)
    timings["preflight"] = round(time.perf_counter() - preflight_started, 3)
    for item in preflight_skipped or []:
        skipped_tables.append({"ref": table_refs.get((item["source_id"], item["table"])), "tables": [item["table"]],
                               "code": item["code"], "message": item["message"]})
    if not preflight["results"]:
        return skipped_response()
    def ref_for_plan(item):
        table = item["profile"]["table"]
        snapshot = item["profile"].get("snapshot_identity") or {}
        return table_refs.get((item["source"]["id"], table)) or table_refs.get((snapshot.get("original_source_id"), table))

    discovery = {"build_mode": body.build_mode, "relation_discovery": preflight["relation_discovery"], "timings": timings}
    if skip_failed:
        discovery["skipped_tables"] = skipped_tables
    plans = preflight["results"]
    public_plans = _auto_build_public_tables(plans, body.include_samples)
    if not auto_relations and not preflight.get("model_used"):
        return {**discovery, "status": "ai_unavailable", "project_id": project_id, "sources": source_results, "tables": public_plans,
                "notice": "AI 建議服務目前不可用。為避免只依規則推測就自動發布 Mapping，這次沒有建立或發布 Mapping；請確認模型設定後重試。"}
    missing_keys = [
        item for item in plans if item["suggestions"]["primary_key"].get("generate_platform_id")
        or (auto_relations and item["suggestions"]["primary_key"]["action"] != "keep_existing")
    ]
    if missing_keys and skip_failed:
        missing_refs = {item["ref"] for item in missing_keys}
        for item in missing_keys:
            skipped_tables.append({"ref": ref_for_plan(item),
                                   "tables": [item["profile"]["table"]], "code": "PRIMARY_KEY_REQUIRED",
                                   "message": "找不到可確認的穩定主鍵，也無法建立固定快照。"})
        plans = [item for item in plans if item["ref"] not in missing_refs]
        public_plans = [item for item in public_plans if item["ref"] not in missing_refs]
        missing_keys = []
        if not plans:
            return skipped_response()
    if missing_keys:
        return {**discovery, "status": "changes_required", "project_id": project_id, "sources": source_results,
                "tables": public_plans, "required_changes": [{"table": item["profile"]["table"], "source": item["source"],
                    "primary_key": item["suggestions"]["primary_key"], "instructions": item["suggestions"].get("user_instructions", [])} for item in missing_keys],
                "notice": "來源資料缺少可確認的穩定主鍵。請依建議修改來源後，使用回傳的 source_id 或重新上傳檔案再呼叫。來源已安全登錄；Mapping 尚未發布。"}
    if auto_relations:
        discovery["relation_analysis_status"] = preflight["automatic_status"]
        discovery["snapshot_identities"] = [
            {"table": item["profile"]["table"], **item["profile"]["snapshot_identity"]}
            for item in plans if item["profile"].get("snapshot_identity")
        ]

    all_candidates = {candidate["candidate_id"] for item in plans for candidate in item.get("relation_candidates", [])}
    unknown_confirmations = set(body.confirmed_relation_ids) - all_candidates
    if unknown_confirmations:
        raise HTTPException(status_code=400, detail={"message": "confirmed_relation_ids 包含本次分析不存在的候選關係", "unknown_ids": sorted(unknown_confirmations)})
    confirmed_relation_ids = set(body.confirmed_relation_ids)
    if auto_relations:
        confirmed_relation_ids.update(
            outcome["candidate_id"] for outcome in preflight["relation_outcomes"] if outcome["status"] == "verified"
        )
    project_sources = {source["id"]: source for source in state_repository.list_sources(project_id) if source.get("active")}

    def database_reference(source_id):
        source = project_sources.get(source_id) or {}
        config = source.get("config") or {}
        if source.get("source_type") == "sqlite" and config.get("path"):
            return ("sqlite", config["path"])
        if source.get("source_type") == "postgresql" and config.get("host") and config.get("database"):
            return ("postgresql", config["host"].casefold(), str(config.get("port") or 5432), config["database"])
        return None

    def declared_target_source(source_id, target_source_id):
        database = database_reference(source_id)
        return source_id == target_source_id or (database is not None and database == database_reference(target_source_id))

    declared_relation_candidate_ids: set[str] = set()
    unconfirmed = []
    invalid_confirmations = []
    for item in plans:
        candidate_by_id = {candidate["candidate_id"]: candidate for candidate in item.get("relation_candidates", [])}
        declared_foreign_keys = item.get("profile", {}).get("declared_foreign_keys", [])
        for relation in item["suggestions"].get("relation_suggestions", []):
            candidate_id = relation.get("candidate_id")
            candidate = candidate_by_id.get(candidate_id, {})
            is_declared = any(
                declared_target_source(item["source"]["id"], candidate.get("target_source_id"))
                and foreign_key.get("column") == candidate.get("source_column")
                and foreign_key.get("target_table") == candidate.get("target_table")
                and foreign_key.get("target_column") == candidate.get("target_column")
                for foreign_key in declared_foreign_keys
            )
            if is_declared:
                # Database-declared FKs are authoritative and are added from
                # adapter schema below; they should not require an AI review.
                declared_relation_candidate_ids.add(candidate_id)
                continue
            if not candidate.get("target_column_is_primary_key"):
                # A non-unique target cannot become a safe Mapping relation.
                # Keep it as advisory data in the plan, but do not block an
                # otherwise valid build. Explicitly trying to confirm it is an
                # input error with a useful explanation.
                if candidate_id in confirmed_relation_ids:
                    invalid_confirmations.append({"table": item["profile"]["table"], **relation,
                        "reason": "目標欄位不是已確認的唯一鍵，不能建立 Mapping 關係。"})
                continue
            if candidate_id not in confirmed_relation_ids:
                unconfirmed.append({"table": item["profile"]["table"], **relation})
    if invalid_confirmations:
        raise HTTPException(status_code=400, detail={
            "message": "部分 confirmed_relation_ids 指向非唯一目標欄位，不能建立關係",
            "invalid_relations": invalid_confirmations,
        })
    if unconfirmed and not auto_relations:
        return {**discovery, "status": "review_required", "project_id": project_id, "sources": source_results, "tables": public_plans,
                "relations_for_review": unconfirmed,
                "notice": "AI 推測到可能且目標欄位為唯一鍵的跨表關係。請確認後，將選定的 candidate_id 放入 confirmed_relation_ids 再呼叫；資料庫已宣告的外鍵會自動建立，非唯一目標欄位的候選只供參考。尚未寫入 Mapping。"}

    entity_for_ref: dict[str, str] = {}
    used_entities = {item.get("entity") for item in existing_mappings}
    for item in plans:
        base = item["suggestions"]["entity"]["name"]
        entity = base
        if entity in used_entities:
            suffix = 2
            while f"{base}_{suffix}" in used_entities:
                suffix += 1
            entity = f"{base}_{suffix}"
        used_entities.add(entity)
        entity_for_ref[item["ref"]] = entity

    source_table_entity: dict[tuple[str, str], str] = {}
    for item in plans:
        source_table_entity[(item["source"]["id"], item["profile"]["table"])] = entity_for_ref[item["ref"]]
        snapshot = item["profile"].get("snapshot_identity")
        if snapshot:
            source_table_entity[(snapshot["original_source_id"], item["profile"]["table"])] = entity_for_ref[item["ref"]]
    for mapping in existing_mappings:
        ingestion = mapping.get("ingestion") or {}
        if ingestion.get("source_id") and ingestion.get("source_table"):
            source_table_entity[(ingestion["source_id"], ingestion["source_table"])] = mapping.get("entity")

    mapping_service_for_project = get_mapping_service(project_id)
    created_entities: list[str] = []
    pending_mappings: list[dict[str, Any]] = []
    schemas_by_source: dict[str, dict[str, Any]] = {}
    plan_refs = {item["ref"] for item in plans}
    linked_automatic_ids = set()
    unknown_vocabulary_refs = set(body.vocabulary_fields) - plan_refs
    if unknown_vocabulary_refs:
        raise HTTPException(status_code=400, detail={
            "message": "vocabulary_fields 包含本次分析不存在的資料表 ref",
            "unknown_refs": sorted(unknown_vocabulary_refs),
        })
    for item in plans:
        source = item["source"]
        suggestion = item["suggestions"]
        fields = suggestion.get("mapping", {}).get("field_mappings", [])
        requested_vocabulary = body.vocabulary_fields.get(item["ref"])
        available_vocabulary_columns = {field["source_column"] for field in fields}
        if requested_vocabulary is not None and set(requested_vocabulary) - available_vocabulary_columns:
            raise HTTPException(status_code=400, detail={
                "message": f"資料表 {item['profile']['table']} 的 vocabulary_fields 包含未映射欄位",
                "invalid_columns": sorted(set(requested_vocabulary) - available_vocabulary_columns),
            })
        for field in fields:
            field["vocabulary_index_enabled"] = (
                field["source_column"] in requested_vocabulary
                if requested_vocabulary is not None
                else bool(field.get("vocabulary_index_suggested", False))
            )
        properties = {field["name"]: {
            "column": field["source_column"], "type": field["type"], "label": field["label"],
            "searchable": field["searchable"],
            "vocabulary_index": field["vocabulary_index_enabled"],
        } for field in fields}
        relations: dict[str, Any] = {}
        source_profile = state_repository.get_source(source["id"])
        schema = {"tables": []}
        if source_profile["source_type"] in {"sqlite", "postgresql"}:
            schema = schemas_by_source.get(source["id"])
            if schema is None:
                adapter = create_source_adapter(source_profile["source_type"], source_config_with_runtime_password(source_profile))
                schema = adapter.inspect_schema()
                schemas_by_source[source["id"]] = schema
        table_schema = next((value for value in schema.get("tables", []) if value.get("name") == item["profile"]["table"]), {})
        snapshot = item["profile"].get("snapshot_identity")
        foreign_keys = item["profile"]["declared_foreign_keys"] if snapshot else table_schema.get("foreign_keys", [])
        declaring_source = snapshot["original_source_id"] if snapshot else source["id"]
        for foreign_key in foreign_keys:
            target_entity = source_table_entity.get((declaring_source, foreign_key.get("target_table")))
            if not target_entity:
                # A second profile can point to the same database. Resolve
                # its declared target by Mapping metadata, even for empty tables.
                matching_targets = {
                    mapping["entity"] for mapping in existing_mappings
                    if (ingestion := mapping.get("ingestion") or {}).get("source_table") == foreign_key.get("target_table")
                    and declared_target_source(declaring_source, ingestion.get("source_id"))
                    and ingestion.get("primary_key") == foreign_key.get("target_column")
                }
                if len(matching_targets) == 1:
                    target_entity = matching_targets.pop()
            if not target_entity or not foreign_key.get("column") or not foreign_key.get("target_column"):
                continue
            relation_name = f"{foreign_key['column']}_to_{target_entity}".replace(" ", "_")
            relations[relation_name] = {"label": foreign_key.get("target_table"), "relationship_type": f"RELATED_TO_{target_entity.upper()}",
                "ingestion": {"foreign_key": foreign_key["column"], "target_key": foreign_key["target_column"]},
                "target": {"entity": target_entity}, "display": {"property": ""}}
        for relation in suggestion.get("relation_suggestions", []):
            if relation.get("candidate_id") not in confirmed_relation_ids or relation.get("candidate_id") in declared_relation_candidate_ids:
                continue
            candidate = next((value for value in item.get("relation_candidates", []) if value["candidate_id"] == relation["candidate_id"]), None)
            if not candidate:
                continue
            target_entity = source_table_entity.get((candidate.get("target_source_id"), candidate.get("target_table"))) or candidate.get("target_entity")
            if not target_entity or not candidate.get("source_column") or not candidate.get("target_column"):
                continue
            relation_name = f"{candidate['source_column']}_to_{target_entity}".replace(" ", "_")
            relations[relation_name] = {"label": candidate.get("target_entity_label") or candidate["target_table"],
                "relationship_type": f"RELATED_TO_{target_entity.upper()}",
                "ingestion": {"foreign_key": candidate["source_column"], "target_key": candidate["target_column"]},
                "target": {"entity": target_entity}, "display": {"property": ""}}
            linked_automatic_ids.add(candidate["candidate_id"])
        mapping = {"entity": entity_for_ref[item["ref"]], "label": suggestion["entity"]["label"],
            "description": suggestion["entity"].get("description", ""),
            "source": {"node_label": entity_for_ref[item["ref"]]},
            "display_property": suggestion["mapping"].get("display_property"),
            "ingestion": {"source_type": source["source_type"], "source_id": source["id"], "source_table": item["profile"]["table"],
                "primary_key": suggestion["primary_key"]["column"]}, "properties": properties, "relations": relations}
        if body.graph_group is not None:
            mapping["metadata"] = {"graph_group": body.graph_group.model_dump()}
        pending_mappings.append(mapping)
        created_entities.append(mapping["entity"])

    # If an already mapped child table declares an FK to a newly selected
    # parent table, add that side of the relation as part of the same publish.
    pending_by_entity = {item["entity"]: item for item in pending_mappings}
    updated_existing: dict[str, dict[str, Any]] = {}
    new_entities = set(entity_for_ref.values())
    new_source_ids = {item["source"]["id"] for item in plans}
    for existing in existing_mappings:
        existing_entity = existing.get("entity")
        ingestion = existing.get("ingestion") or {}
        source_id, table = ingestion.get("source_id"), ingestion.get("source_table")
        if source_id not in new_source_ids or not table or existing_entity in pending_by_entity:
            continue
        source_profile = state_repository.get_source(source_id)
        if not source_profile or source_profile.get("source_type") not in {"sqlite", "postgresql"}:
            continue
        schema = schemas_by_source.get(source_id)
        if schema is None:
            schema = create_source_adapter(source_profile["source_type"], source_config_with_runtime_password(source_profile)).inspect_schema()
            schemas_by_source[source_id] = schema
        table_schema = next((value for value in schema.get("tables", []) if value.get("name") == table), {})
        updated = dict(existing)
        relations = dict(existing.get("relations") or {})
        changed = False
        for foreign_key in table_schema.get("foreign_keys", []):
            target_entity = source_table_entity.get((source_id, foreign_key.get("target_table")))
            if target_entity not in new_entities or not foreign_key.get("column") or not foreign_key.get("target_column"):
                continue
            already_exists = any(
                relation.get("target", {}).get("entity") == target_entity and
                relation.get("ingestion", {}).get("foreign_key") == foreign_key["column"]
                for relation in relations.values()
            )
            if already_exists:
                continue
            relation_name = f"{foreign_key['column']}_to_{target_entity}".replace(" ", "_")
            relations[relation_name] = {"label": foreign_key.get("target_table"), "relationship_type": f"RELATED_TO_{target_entity.upper()}",
                "ingestion": {"foreign_key": foreign_key["column"], "target_key": foreign_key["target_column"]},
                "target": {"entity": target_entity}, "display": {"property": ""}}
            changed = True
        if changed:
            updated["relations"] = relations
            pending_mappings.append(updated)
            updated_existing[existing_entity] = existing

    if auto_relations:
        discovery["automatic_relations"] = [
            ({**outcome, "status": "created"} if outcome["candidate_id"] in linked_automatic_ids else
             {**outcome, "status": "skipped", "reason": "無法將候選對應到本次發布的 Mapping"}
             if outcome["status"] == "verified" else outcome)
            for outcome in preflight["relation_outcomes"]
        ]
    publication = {**discovery, "status": "published", "project_id": project_id,
                   "sources": source_results, "entities": created_entities}
    mapper = copy(base_mapper)
    mapper.mappings = {**base_mapper.mappings, **{item["entity"]: item for item in pending_mappings}}
    build = BuildRequest(project_id=project_id, source_id=plans[0]["source"]["id"],
                         validation_scope="affected", entity_names=[item["entity"] for item in pending_mappings])
    step_started = time.perf_counter()
    validation = _validate_mappings(project_id, build, mapper)
    timings["validation"] = round(time.perf_counter() - step_started, 3)
    if not validation["valid"]:
        raise HTTPException(status_code=400, detail={"message": "模型驗證失敗：" + "；".join(validation["errors"]), **validation})

    step_started = time.perf_counter()
    with mapping_write_lock(service.mapping_dir):
        if (mapping_manifest(service.mapping_dir) != base_manifest
                or state_repository.latest_mapping_version(project_id) != base_version
                or state_repository.list_entity_alignments(project_id) != base_alignments):
            raise HTTPException(status_code=409, detail={
                "code": "MAPPING_CHANGED_DURING_BUILD", "retryable": True,
                "message": "專案模型在建置期間有變更，請重新執行這批建置。",
            })
        saved_entities = []
        try:
            for mapping in pending_mappings:
                saved = {}
                mapping_service_for_project.save_mapping(mapping, saved=saved)
                mapper.mappings[saved["entity"]] = saved
                saved_entities.append(saved["entity"])
            version = _save_build_version(
                build, mapper, auto_build_receipt=(attempt_id, publication) if attempt_id else None,
                expected_version=base_version["version"] if base_version else 0,
            )
        except Exception:
            for entity in saved_entities:
                if entity in updated_existing:
                    mapping_service_for_project.save_mapping(updated_existing[entity])
                else:
                    mapping_service_for_project.delete_mapping(entity)
            raise
        timings["publish"] = round(time.perf_counter() - step_started, 3)
        step_started = time.perf_counter()
        _refresh_graph_schema(project_id, mapper)
        timings["graph_schema"] = round(time.perf_counter() - step_started, 3)
    step_started = time.perf_counter()
    result = _finish_published_build(build, background_tasks, mapper, version)
    timings["finalize"] = round(time.perf_counter() - step_started, 3)
    timings["total"] = round(time.perf_counter() - started, 3)
    schema_index = result.get("schema_index") or {}
    vocabulary_index = result.get("vocabulary_index") or {}
    notice = "資料來源已完成分析，Mapping 已驗證並發布；圖譜會依既有來源讀取流程呈現資料。"
    if schema_index.get("status") == "scheduled":
        notice += " Schema 向量索引已排程更新。"
    elif schema_index.get("status") == "lexical_fallback":
        notice += " Embedding 尚未設定，AI 查詢目前會使用關鍵字排序。"
    if vocabulary_index.get("status") == "scheduled":
        notice += " 詞彙表正在背景建立。"
    return {**publication, "mapping_version": result.get("mapping_version"),
            "job_id": result.get("job_id"), "schema_index": result.get("schema_index"),
            "vocabulary_index": vocabulary_index, "tables": public_plans,
            "notice": notice}


@external_router.post("/projects/{project_id}/auto-build/relations")
def backfill_published_relations(project_id: str, body: RelationBackfillRequest, request: Request,
                                 background_tasks: BackgroundTasks):
    authenticate_project_api_key(request, project_id, "ingestion:write")
    latest = state_repository.latest_mapping_version(project_id)
    if not latest:
        raise HTTPException(status_code=409, detail="專案還沒有已發布的 Mapping。")
    version = state_repository.get_mapping_version(project_id, latest["version"])
    if version is None:
        raise HTTPException(status_code=409, detail="找不到目前的 Mapping 發布版本。")
    service = get_mapping_service(project_id)
    originals = {item["entity"]: item for item in version["mappings"]}
    with mapping_write_lock(service.mapping_dir):
        alignments = state_repository.list_entity_alignments(project_id)
        base_mapper = get_mapper(project_id)
        base_manifest = mapping_manifest(service.mapping_dir)
        if (base_mapper.mappings != originals or alignments != version["entity_alignments"]
                or state_repository.latest_mapping_version(project_id) != latest):
            raise HTTPException(status_code=409, detail="專案有未發布的 Mapping 或關係變更，請先處理草稿。")

    supported = {"sqlite", "postgresql", "google_sheets", "uploaded_file", "prepared_dataset"}
    sources = {source["id"]: source for source in state_repository.list_sources(project_id)
               if source.get("active") and source["source_type"] in supported}
    mappings = [item for item in _project_mapping_context(project_id, base_mapper)
                if item["source_id"] in sources and item["table"]]
    for item in mappings:
        source = sources[item["source_id"]]
        if source["source_type"] == "prepared_dataset":
            try:
                path = prepared_dataset_directory(PROJECT_IMPORT_ROOT, project_id, source["config"]["dataset_id"])
                metadata = json.loads((path / "metadata.json").read_text(encoding="utf-8"))
                item["source_name"] = metadata.get("source", {}).get("name") or item["source_name"]
            except (OSError, KeyError, ValueError):
                pass
    remaining = sorted((item for item in mappings if body.after is None or item["entity"] > body.after),
                       key=lambda item: item["entity"])
    selected = remaining[:body.limit]
    next_after = selected[-1]["entity"] if len(remaining) > len(selected) else None
    candidates, skipped = find_published_relation_candidates(mappings, selected)

    @lru_cache(maxsize=4)
    def adapter_for(source_id):
        source = sources[source_id]
        return create_source_adapter(source["source_type"], source_config_with_runtime_password(source))

    outcomes, analysis_status = plan_published_relations(mappings, selected, adapter_for, candidates, skipped)
    response = {
        "status": "ai_unavailable" if analysis_status == "unavailable" else "completed",
        "project_id": project_id, "next_after": next_after, "analyzed_entities": [item["entity"] for item in selected],
        "automatic_relations": outcomes, "mapping_version": latest,
    }
    pending: dict[str, dict[str, Any]] = {}
    links = {
        (entity, relation.get("ingestion", {}).get("foreign_key"), relation.get("target", {}).get("entity"),
         relation.get("ingestion", {}).get("target_key") or originals.get(relation.get("target", {}).get("entity"), {}).get("ingestion", {}).get("primary_key"))
        for entity, mapping in originals.items() for relation in (mapping.get("relations") or {}).values()
    }
    labels = {item["entity"]: item.get("label") or item["entity"] for item in mappings}
    for outcome in outcomes:
        if outcome["status"] != "verified":
            continue
        signature = (outcome["source_entity"], outcome["source_column"], outcome["target_entity"], outcome["target_column"])
        entity, column, target, target_column = signature
        if signature in links or (target, target_column, entity, column) in links:
            outcome.update(status="skipped", reason="這兩個欄位已經存在關係")
            continue
        mapping = pending.setdefault(entity, {**originals[entity], "relations": dict(originals[entity].get("relations") or {})})
        name = f"{column}_to_{target}".replace(" ", "_")
        if name in mapping["relations"]:
            name += "_" + outcome["candidate_id"][:8]
        if name in mapping["relations"]:
            outcome.update(status="skipped", reason="關係名稱已存在")
            continue
        mapping["relations"][name] = {
            "label": labels[target], "relationship_type": f"RELATED_TO_{target.upper()}",
            "ingestion": {"foreign_key": column, "target_key": target_column},
            "target": {"entity": target}, "display": {"property": ""},
        }
        links.add(signature)
        outcome["status"] = "created"
    pending = {entity: item for entity, item in pending.items() if item != originals[entity]}
    if not pending:
        return response

    mapper = copy(base_mapper)
    mapper.mappings = {**originals, **pending}
    build = BuildRequest(
        project_id=project_id, source_id=next(iter(pending.values()))["ingestion"]["source_id"],
        validation_scope="affected", entity_names=list(pending),
    )
    validation = _validate_mappings(project_id, build, mapper)
    if not validation["valid"]:
        raise HTTPException(status_code=400, detail={"message": "關聯驗證失敗。", "errors": validation["errors"]})

    with mapping_write_lock(service.mapping_dir):
        if (mapping_manifest(service.mapping_dir) != base_manifest
                or state_repository.list_entity_alignments(project_id) != alignments
                or state_repository.latest_mapping_version(project_id) != latest):
            raise HTTPException(status_code=409, detail="分析期間 Mapping 有變更，請重新執行關聯探索。")
        changed = []
        try:
            for entity, item in pending.items():
                saved = {}
                service.save_mapping(item, saved=saved)
                mapper.mappings[entity] = saved
                changed.append(entity)
            response["mapping_version"] = _save_build_version(build, mapper, expected_version=latest["version"])
        except Exception:
            for entity in changed:
                service.save_mapping(originals[entity])
            raise
        _refresh_graph_schema(project_id, mapper)
    response["schema_index"] = schedule_schema_navigation_refresh(project_id, background_tasks, mapper=mapper)
    return response


@router.post("/projects/{project_id}/data-preflight/preview")
def data_import_preview(project_id: str, body: DataPreviewRequest):
    """Rebuild a bounded preview from explicitly selected safe transformations."""
    source, adapter = _preflight_adapter(project_id, body.source_id)
    try:
        profile = profile_table(adapter, body.table)
        columns = {item["name"] for item in profile["columns"]}
        for item in body.transformations:
            if item.get("column") not in columns:
                raise ValueError(f"Unknown source column: {item.get('column')!r}")
            if item.get("operation") not in {"trim_whitespace", "blank_to_null"}:
                raise ValueError(f"Unsupported transformation: {item.get('operation')!r}")
        return {
            "read_only": True,
            "total_rows": profile["total_rows"],
            "sampled_rows": profile["sampled_rows"],
            "sampled": profile["sampled"],
            "original_rows": profile["preview_rows"],
            "rows": preview_transformations(profile["_sample_rows"], body.transformations, body.generate_platform_id),
            "transformations": body.transformations,
            "notice": "唯讀預覽：沒有資料被儲存或寫回來源。預覽 ID 僅供畫面檢視。",
        }
    except (KeyError, RuntimeError, ValueError) as error:
        raise source_error_http_exception(source["source_type"], error, prefix="建立匯入預覽失敗") from error


@router.post("/projects/{project_id}/data-preflight/confirm")
def confirm_source_preflight(project_id: str, body: ConfirmSourcePreflightRequest):
    source, adapter = _preflight_adapter(project_id, body.source_id)
    try:
        info = {"kind": "source", "source_id": source["id"], "source_type": source["source_type"], "name": source["name"]}
        relation_intents = _confirmed_relation_intents(project_id, source["id"], body.table, adapter, body.confirmed_relation_ids)
        prepared = _create_prepared_source(project_id, body.table, adapter, body.entity_name, body.key_strategy,
                                           body.identity_columns, body.transformations, info, relation_intents)
        return {"status": "prepared", "source": prepared["source"], "dataset": prepared["dataset"],
                "table": body.table, "relation_intents": relation_intents,
                "notice": "已保存整理資料集與正式主鍵；原始資料來源未被修改。可前往建置頁建立 Mapping。"}
    except (KeyError, RuntimeError, ValueError) as error:
        raise source_error_http_exception(source["source_type"], error, prefix="建立整理資料集失敗") from error
    except Exception as error:
        raise source_error_http_exception(source["source_type"], error, prefix="建立整理資料集失敗") from error


def _create_prepared_source(project_id: str, table: str, adapter, entity: str, key_strategy: str,
                            identity_columns: list[str], transformations: list[dict[str, Any]], origin: dict[str, Any],
                            relation_intents: list[dict[str, Any]] | None = None, *,
                            automatic_snapshot_columns: list[str] | None = None) -> dict[str, Any]:
    entity = entity.strip()
    if not entity:
        raise ValueError("資料類型名稱不可空白")
    if key_strategy not in {"stable", "snapshot"}:
        raise ValueError("主鍵策略必須是穩定識別欄位或固定快照")
    strategy = ("source" if len(identity_columns) == 1 else "composite") if key_strategy == "stable" else "snapshot"
    if key_strategy == "stable" and not identity_columns:
        raise ValueError("請先選擇並完整驗證至少一個穩定識別欄位")
    if key_strategy == "snapshot":
        identity_columns = []
    allowed_columns = adapter.table_columns(table)
    if unknown := set(identity_columns) - allowed_columns:
        raise ValueError(f"識別欄位不存在：{', '.join(sorted(unknown))}")
    rules = validate_saved_transformations({table: transformations})[table]
    rows = adapter.read_rows(table)
    dataset_id = str(uuid.uuid4())
    generated_key = "platform_id"
    if automatic_snapshot_columns is not None:
        reserved = {column.casefold() for column in automatic_snapshot_columns}
        suffix = 2
        while generated_key in reserved:
            generated_key = f"platform_id_{suffix}"
            suffix += 1
    dataset = create_prepared_dataset(PROJECT_IMPORT_ROOT, project_id, dataset_id,
        entity=entity, table=table, rows=rows, source=origin, transformations=rules,
        key_strategy=strategy, identity_columns=identity_columns,
        source_columns=automatic_snapshot_columns, generated_key=generated_key,
        store=managed_table_store())
    source_id = str(uuid.uuid4())
    try:
        source = state_repository.save_source({
            "id": source_id, "project_id": project_id,
            "name": f"{entity} · {table} · 整理資料集 {dataset_id[:8]}",
            "source_type": "prepared_dataset",
            "config": {"project_id": project_id, "dataset_id": dataset_id, "relation_intents": relation_intents or []},
        })
    except Exception:
        import shutil
        remove_prepared_dataset_storage(project_id, dataset_id)
        raise
    return {"source": source, "dataset": dataset}


def _full_primary_key_check(adapter, table: str, identity_columns: list[str]) -> dict[str, Any]:
    available_columns = adapter.table_columns(table)
    selected = list(dict.fromkeys(identity_columns))
    if not selected:
        raise ValueError("Select at least one identity column")
    unknown = set(selected) - available_columns
    if unknown:
        raise ValueError(f"Unknown primary key candidate(s): {sorted(unknown)}")
    schema = adapter.inspect_schema()
    table_schema = next(item for item in schema.get("tables", []) if item.get("name") == table)
    total_rows = int(table_schema.get("row_count") or 0)
    if len(selected) == 1:
        valid_rows = adapter.count_rows(table, primary_key=selected[0])
        duplicates = adapter.duplicate_keys(table, selected[0])
        empty_rows = max(0, total_rows - valid_rows)
        duplicate_count = duplicates["duplicate_key_count"]
        duplicate_rows = duplicates["duplicate_row_count"]
        samples = duplicates["samples"]
    else:
        rows = adapter.read_rows(table)
        counts: dict[tuple[str, ...], int] = {}
        empty_rows = 0
        for row in rows:
            values = tuple(str(row.get(column)).strip() if row.get(column) is not None else "" for column in selected)
            if any(not value for value in values):
                empty_rows += 1
                continue
            counts[values] = counts.get(values, 0) + 1
        duplicates = [(key, count) for key, count in counts.items() if count > 1]
        duplicate_count = len(duplicates)
        duplicate_rows = sum(count - 1 for _, count in duplicates)
        samples = [{"primary_key": " | ".join(key), "occurrences": count} for key, count in duplicates[:20]]
    return {"table": table, "column": selected[0] if len(selected) == 1 else None, "columns": selected,
            "total_rows": total_rows, "empty_rows": empty_rows,
            "duplicate_key_count": duplicate_count, "duplicate_row_count": duplicate_rows,
            "duplicate_samples": samples, "checked_scope": "full",
            "valid_primary_key": empty_rows == 0 and duplicate_count == 0}


@router.post("/projects/{project_id}/data-preflight/key-check")
def full_source_primary_key_check(project_id: str, body: PrimaryKeyCheckRequest):
    if not body.source_id:
        raise HTTPException(status_code=400, detail="source_id is required")
    source, adapter = _preflight_adapter(project_id, body.source_id)
    try:
        config = source_config_with_runtime_password(source)
        transformations = dict(config.get("transformations", {}))
        existing_rules = list(transformations.get(body.table, []))
        existing_keys = {(item.get("column"), item.get("operation")) for item in existing_rules}
        existing_rules.extend(item for item in body.transformations if (item.get("column"), item.get("operation")) not in existing_keys)
        transformations[body.table] = validate_saved_transformations({body.table: existing_rules})[body.table]
        config["transformations"] = transformations
        adapter = create_source_adapter(source["source_type"], config)
        return _full_primary_key_check(adapter, body.table, body.columns or ([body.column] if body.column else []))
    except (KeyError, RuntimeError, ValueError, StopIteration) as error:
        raise source_error_http_exception(source["source_type"], error, prefix="檢查識別欄位失敗") from error
    except Exception as error:
        raise source_error_http_exception(source["source_type"], error, prefix="檢查識別欄位失敗") from error


ALLOWED_UPLOAD_EXTENSIONS = {".csv", ".tsv", ".xlsx"}


def _uploaded_import(project_id: str, upload_id: str) -> tuple[dict[str, Any], UploadedTableAdapter]:
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        directory = upload_directory(PROJECT_IMPORT_ROOT, project_id, upload_id)
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        adapter = UploadedTableAdapter.from_upload(directory, metadata["stored_name"], table_name=metadata.get("table_name"))
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
        raise source_error_http_exception("uploaded_file", error, prefix="讀取已上傳檔案失敗") from error
    return metadata, adapter


@router.post("/projects/{project_id}/imports")
async def upload_project_import(project_id: str, request: Request):
    """Store a tabular file in project staging; it is not yet a graph source."""
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    filename = unquote(request.headers.get("x-filename", "")).replace("\\", "/").split("/")[-1].strip()
    suffix = Path(filename).suffix.lower()
    if not filename or suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(status_code=400, detail="請上傳 CSV、TSV 或 XLSX 檔案")
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="單一檔案上限為 20 MB")
    chunks = bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="單一檔案上限為 20 MB")
    if not chunks:
        raise HTTPException(status_code=400, detail="上傳檔案是空的")
    return await to_thread(_store_auto_build_upload, project_id, request.headers["x-filename"], chunks)


@router.get("/projects/{project_id}/imports")
def list_project_imports(project_id: str):
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    project_dir = PROJECT_IMPORT_ROOT / project_id
    imports = []
    if project_dir.exists():
        for metadata_path in project_dir.glob("*/metadata.json"):
            try:
                imports.append(json.loads(metadata_path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
    imports.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return {"imports": imports}


@router.delete("/projects/{project_id}/imports/{upload_id}")
def delete_project_import(project_id: str, upload_id: str):
    metadata, _ = _uploaded_import(project_id, upload_id)
    source_ids = set(metadata.get("source_ids", []))
    if metadata.get("source_id"):
        source_ids.add(metadata["source_id"])
    for versions in metadata.get("prepared_sources", {}).values():
        source_ids.update(item.get("source_id") for item in versions if item.get("source_id"))
    mappings = get_mapping_service(project_id).list_mappings()
    if any(item.get("ingestion", {}).get("source_id") in source_ids for item in mappings):
        raise HTTPException(status_code=409, detail="此檔案來源正被 Mapping 使用；請先移除或改綁相關 Mapping，再刪除檔案。")
    for source_id in source_ids:
        source = state_repository.get_source(source_id)
        if source and source.get("source_type") == "prepared_dataset":
            import shutil
            remove_prepared_dataset_storage(project_id, source["config"]["dataset_id"])
            state_repository.delete_source(source_id)
        elif source and source.get("source_type") == "uploaded_file":
            state_repository.delete_source(source_id)
    import shutil
    shutil.rmtree(upload_directory(PROJECT_IMPORT_ROOT, project_id, upload_id))
    return {"status": "deleted", "id": upload_id, "removed_source_ids": sorted(source_ids)}


@router.post("/projects/{project_id}/imports/{upload_id}/preflight")
def uploaded_data_preflight(project_id: str, upload_id: str, body: UploadedPreflightRequest):
    metadata, adapter = _uploaded_import(project_id, upload_id)
    try:
        profile = profile_table(adapter, body.table)
        candidates = _relation_candidates_for_project(project_id, upload_id, body.table, adapter, uploaded=True)
        suggestions, model_used = propose_import_plan(profile, candidates, body.include_samples, _project_mapping_context(project_id), adapter=adapter)
        public_profile = {key: value for key, value in profile.items() if not key.startswith("_")}
        defaults = [{"operation": item["operation"], "column": item["column"]} for item in suggestions.get("cleanup_suggestions", []) if item.get("apply_by_default") is True]
        return {"project_id": project_id, "upload": {"id": metadata["id"], "name": metadata["name"]}, "profile": public_profile,
                "relation_candidates": candidates, "suggestions": suggestions,
                "preview": {"read_only": True, "rows": preview_transformations(profile["_sample_rows"], defaults, suggestions.get("primary_key", {}).get("generate_platform_id", False)),
                            "original_rows": profile["preview_rows"], "transformations": defaults}, "model_used": model_used,
                "notice": "上傳原始檔保存在專案暫存區；此分析不會建立正式來源或圖譜，也不會修改原始檔。"}
    except (KeyError, RuntimeError, ValueError, StopIteration) as error:
        raise HTTPException(status_code=400, detail=f"Could not prepare import preview: {error}") from error


@router.post("/projects/{project_id}/imports/{upload_id}/preview")
def uploaded_data_preview(project_id: str, upload_id: str, body: UploadedPreviewRequest):
    _, adapter = _uploaded_import(project_id, upload_id)
    try:
        profile = profile_table(adapter, body.table)
        columns = {item["name"] for item in profile["columns"]}
        for item in body.transformations:
            if item.get("column") not in columns:
                raise ValueError(f"Unknown source column: {item.get('column')!r}")
            if item.get("operation") not in {"trim_whitespace", "blank_to_null"}:
                raise ValueError(f"Unsupported transformation: {item.get('operation')!r}")
        return {"read_only": True, "total_rows": profile["total_rows"], "sampled_rows": profile["sampled_rows"],
                "sampled": profile["sampled"], "original_rows": profile["preview_rows"],
                "rows": preview_transformations(profile["_sample_rows"], body.transformations, body.generate_platform_id),
                "transformations": body.transformations, "notice": "唯讀預覽：原始上傳檔未被修改，預覽整理結果尚未保存。"}
    except (KeyError, RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=f"Could not prepare import preview: {error}") from error


@router.post("/projects/{project_id}/imports/{upload_id}/key-check")
def full_uploaded_primary_key_check(project_id: str, upload_id: str, body: UploadedPrimaryKeyCheckRequest):
    metadata, _ = _uploaded_import(project_id, upload_id)
    try:
        directory = upload_directory(PROJECT_IMPORT_ROOT, project_id, upload_id)
        adapter = UploadedTableAdapter.from_upload(directory, metadata["stored_name"],
                                                  {body.table: body.transformations}, metadata.get("table_name"))
        return _full_primary_key_check(adapter, body.table, body.columns or ([body.column] if body.column else []))
    except (KeyError, RuntimeError, ValueError, StopIteration) as error:
        raise HTTPException(status_code=400, detail=f"Could not verify primary key: {error}") from error


@router.post("/projects/{project_id}/imports/{upload_id}/register")
def register_uploaded_source(project_id: str, upload_id: str, body: RegisterUploadedSourceRequest):
    """Materialize a confirmed staged upload as an immutable prepared dataset."""
    metadata, adapter = _uploaded_import(project_id, upload_id)
    if body.generate_platform_id:
        # Legacy preview-only IDs are never accepted as the persistent strategy.
        if body.key_strategy != "snapshot":
            raise HTTPException(status_code=400, detail="預覽 ID 不會保存；請選擇穩定識別欄位或正式固定快照 ID。")
    try:
        origin = {"kind": "uploaded_file", "upload_id": upload_id, "name": metadata["name"], "revision": metadata.get("revision", 1)}
        relation_intents = _confirmed_relation_intents(project_id, upload_id, body.table, adapter, body.confirmed_relation_ids, uploaded=True)
        prepared = _create_prepared_source(project_id, body.table, adapter, body.entity_name, body.key_strategy,
                                           body.identity_columns, body.transformations, origin, relation_intents)
        prepared_sources = dict(metadata.get("prepared_sources", {}))
        versions = list(prepared_sources.get(body.table, []))
        versions.append({"source_id": prepared["source"]["id"], "dataset_id": prepared["dataset"]["id"],
                         "created_at": prepared["dataset"]["created_at"]})
        prepared_sources[body.table] = versions
        metadata["prepared_sources"] = prepared_sources
        metadata["registered_tables"] = sorted(prepared_sources)
        metadata["source_id"] = prepared["source"]["id"]
        metadata["registered_at"] = prepared["dataset"]["created_at"]
        metadata_path = upload_directory(PROJECT_IMPORT_ROOT, project_id, upload_id) / "metadata.json"
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
        return {"status": "prepared", "source": prepared["source"], "dataset": prepared["dataset"],
                "table": body.table, "relation_intents": relation_intents,
                "notice": "已保存整理資料集與正式主鍵。原始上傳檔保留不變；可前往建置頁選取整理資料集。"}
    except HTTPException:
        raise
    except (KeyError, RuntimeError, ValueError, OSError) as error:
        raise HTTPException(status_code=400, detail=f"Could not register uploaded source: {error}") from error


@router.delete("/sources/{source_id}")
def delete_source(source_id: str):
    source = state_repository.get_source(source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source profile not found")
    removed_entities = 0
    project_id = source.get("project_id")
    if project_id:
        bound = {
            mapping.get("entity")
            for mapping in get_mapping_service(project_id).list_mappings()
            if mapping.get("ingestion", {}).get("source_id") == source_id
        }
        removed_entities = remove_project_entities(project_id, bound)
    if source.get("source_type") == "prepared_dataset" and project_id:
        import shutil
        remove_prepared_dataset_storage(project_id, source["config"]["dataset_id"])
    if not state_repository.delete_source(source_id):
        raise HTTPException(status_code=404, detail="Source profile not found")
    forget_source_password(source_id)
    return {"status": "deleted", "id": source_id, "removed_entities": removed_entities}

@router.post("/sources/{source_id}/active")
def set_source_active(source_id: str, active: bool):
    source = state_repository.set_source_active(source_id, active)
    if source is None:
        raise HTTPException(status_code=404, detail="Source profile not found")
    return redact_legacy_source_secrets(source)

@router.get("/mappings")
def get_mappings(
    project_id: str,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    keyword: Annotated[str, Query(max_length=200)] = "",
    source_names: bool = False,
    has_relations: bool = False,
):
    if limit is None:
        mappings = list(get_mapper(project_id).mappings.values())
        total = len(mappings)
    else:
        entries, _ = _project_mapping_catalog(project_id)
        search = keyword.strip().casefold()
        if search:
            entries = tuple(entry for entry in entries if any(
                search in str(value).casefold() for value in (entry.entity, entry.label, entry.table)
            ))
        if has_relations:
            entries = tuple(entry for entry in entries if entry.relation_count)
        total = len(entries)
        mappings = []
        for entry in entries[offset:offset + limit]:
            try:
                mappings.append(load_mapping_file(entry.revision))
            except FileNotFoundError:
                continue
    names = {}
    if source_names:
        if limit is None:
            names = {source["id"]: source["name"] for source in state_repository.list_graph_sources(project_id)}
        else:
            ids = {mapping.get("ingestion", {}).get("source_id") for mapping in mappings} - {None}
            names = state_repository.source_names(project_id, ids)
    result = [{
        "entity": mapping["entity"], "label": mapping.get("label", mapping["entity"]),
        "description": mapping.get("description", ""), "source": mapping.get("source", {}),
        "ingestion": mapping.get("ingestion", {}), "properties": mapping.get("properties", {}),
        "display_property": mapping.get("display_property"), "metadata": mapping.get("metadata", {}),
        "relations": mapping.get("relations", {}),
    } for mapping in mappings]
    response = {"count": len(result), "mappings": result}
    if limit is not None:
        response.update(total=total, limit=limit, offset=offset)
    if source_names:
        response["source_names"] = names
    return response


@router.get("/projects/{project_id}/mapping-options")
def mapping_options(project_id: str):
    entries, _ = _project_mapping_catalog(project_id)
    names = {source["id"]: source["name"] for source in state_repository.list_graph_sources(project_id)}
    return {"mappings": [{
        "entity": entry.entity, "label": entry.label,
        "ingestion": {"source_id": entry.source_id, "primary_key": entry.primary_key},
    } for entry in entries], "source_names": names}


@router.post("/projects/{project_id}/schema-description")
def generate_schema_description(project_id: str, request: SchemaDescriptionRequest):
    """Generate editable, grounded Entity semantics for a Mapping."""
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    base_url, model = os.getenv("MY_MODEL_BASE_URL"), os.getenv("MY_MODEL_NAME")
    if not base_url or not model:
        raise HTTPException(status_code=503, detail="請先設定 MY_MODEL_BASE_URL 與 MY_MODEL_NAME")
    existing = get_mapping_service(project_id).list_mappings()
    project_context = [{
        "entity": str(item.get("entity") or "")[:160], "label": str(item.get("label") or "")[:200],
        "description": str(item.get("description") or "")[:500],
        "properties": {str(key)[:120]: str(value.get("label", key) if isinstance(value, dict) else key)[:160]
                       for key, value in list((item.get("properties") or {}).items())[:30]},
    } for item in existing if item.get("entity") != request.entity][:40]
    properties = {
        str(name)[:120]: {
            "label": str(value.get("label", name))[:160],
            "column": str(value.get("column", ""))[:160],
            "type": str(value.get("type", "string"))[:40],
        }
        for name, value in list(request.properties.items())[:100]
        if isinstance(value, dict)
    }
    relations = {
        str(name)[:120]: {
            "label": str(value.get("label", name))[:160],
            "target": str(((value.get("target") or {}).get("entity", "")) if isinstance(value.get("target"), dict) else "")[:160],
            "foreign_key": str(((value.get("ingestion") or {}).get("foreign_key", "")) if isinstance(value.get("ingestion"), dict) else "")[:160],
            "target_key": str(((value.get("ingestion") or {}).get("target_key", "")) if isinstance(value.get("ingestion"), dict) else "")[:160],
        }
        for name, value in list(request.relations.items())[:50]
        if isinstance(value, dict)
    }
    prompt = render_prompt(
        "builder/schema_description",
        target_entity=json.dumps({"entity": request.entity, "label": request.label, "current_description": request.description,
            "properties": properties, "relations": relations}, ensure_ascii=False, default=str),
        project_schema=json.dumps(project_context, ensure_ascii=False, default=str),
    ).text
    try:
        from openai import OpenAI
        client = OpenAI(base_url=base_url, api_key=os.getenv("MY_MODEL_API_KEY", "not-needed"), timeout=30.0, max_retries=1)
        response = client.chat.completions.create(model=model, messages=[{"role": "user", "content": prompt}], temperature=0.2)
        description = (response.choices[0].message.content or "").strip().strip('"')
        if not description or len(description) > 1200:
            raise ValueError("模型未回傳有效的語意描述")
        return {"entity": request.entity, "description": description}
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Unable to generate schema description for project %s entity %s", project_id, request.entity)
        raise HTTPException(status_code=502, detail="AI 暫時無法產生語意描述，請稍後重試或自行輸入。") from error

@router.put("/mappings")
def replace_mappings(request: MappingReplaceRequest, background_tasks: BackgroundTasks = None):
    if state_repository.get_project(request.project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if any(mapping.project_id != request.project_id for mapping in request.mappings):
        raise HTTPException(status_code=400, detail="Every mapping must belong to project_id")

    mappings = [mapping.model_dump() for mapping in request.mappings]
    service = get_mapping_service(request.project_id)
    with mapping_write_lock(service.mapping_dir):
        existing = {item["entity"]: item for item in service.list_mappings()}
        names = [item["entity"] for item in mappings]
        if len(names) != len(set(names)):
            raise HTTPException(status_code=400, detail="資料類型代號重複，請為每個資料表指定不同代號。")
        for item in mappings:
            old = existing.get(item["entity"])
            if old and (old.get("ingestion", {}).get("source_id"), old.get("ingestion", {}).get("source_table")) != (item.get("ingestion", {}).get("source_id"), item.get("ingestion", {}).get("source_table")):
                raise HTTPException(status_code=409, detail=f"資料類型代號「{item['entity']}」已用於其他來源或資料表，請使用其他代號。")
        if request.replace_source_id:
            # A Builder save replaces the selected entities for this source, while
            # retaining mappings owned by other source profiles in the project.
            existing = {
                entity: item for entity, item in existing.items()
                if item.get("ingestion", {}).get("source_id") != request.replace_source_id
            }
        existing.update({item["entity"]: item for item in mappings})
        service.replace_all(list(existing.values()), preserve_graph_group=True)
        state_repository.delete_stale_schema_vectors(request.project_id, list(existing))
    schema_index = schedule_schema_navigation_refresh(request.project_id, background_tasks)
    return {"status": "saved", "project_id": request.project_id, "count": len(mappings),
            "project_entity_count": len(existing), "schema_index": schema_index,
            "vocabulary_index": {"status": "deferred_until_publish"}}


@router.get("/entity-alignments")
def list_entity_alignments(project_id: str):
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"alignments": state_repository.list_entity_alignments(project_id)}


@router.get("/entity-alignments/audit-events")
def list_entity_alignment_audit_events(project_id: str):
    if state_repository.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"events": state_repository.list_entity_alignment_audit_events(project_id)}


def entity_alignment_preview(request: EntityAlignmentRequest) -> dict[str, Any]:
    if state_repository.get_project(request.project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if request.source_entity == request.target_entity:
        raise HTTPException(status_code=400, detail="Identity mapping must connect two different entity types")
    mapper = get_mapper(request.project_id)
    try:
        source_mapping = mapper.get_entity(request.source_entity)
        target_mapping = mapper.get_entity(request.target_entity)
        adapters = resolve_entity_source_adapters(mapper, state_repository.list_sources(request.project_id))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    source_columns = {item.get("column") for item in source_mapping.get("properties", {}).values()} | {source_mapping.get("ingestion", {}).get("primary_key", "id")}
    target_columns = {item.get("column") for item in target_mapping.get("properties", {}).values()} | {target_mapping.get("ingestion", {}).get("primary_key", "id")}
    if request.source_column not in source_columns or request.target_column not in target_columns:
        raise HTTPException(status_code=400, detail="Identity mapping fields must be mapped source columns")
    try:
        return preview_entity_alignment(source_mapping, target_mapping, adapters[request.source_entity], adapters[request.target_entity], request.source_column, request.target_column, request.normalization_rule)
    except Exception as error:
        raise HTTPException(status_code=400, detail=f"Could not preview Identity Mapping: {error}") from error


@router.post("/entity-alignments/preview")
def preview_entity_alignment_endpoint(request: EntityAlignmentRequest):
    return entity_alignment_preview(request)


@router.post("/entity-alignments")
def save_entity_alignment(request: EntityAlignmentRequest):
    preview = entity_alignment_preview(request)
    if not preview["one_to_one_valid"]:
        raise HTTPException(status_code=409, detail={"message": "Identity Mapping 未通過一對一驗證。", "preview": preview})
    return state_repository.save_entity_alignment({
        "id": str(uuid.uuid4()), "project_id": request.project_id,
        "source_entity": request.source_entity, "target_entity": request.target_entity,
        "source_column": request.source_column, "target_column": request.target_column,
        "label": request.label, "relation_type": request.relation_type,
        "normalization_rule": request.normalization_rule,
    })


@router.delete("/entity-alignments/{alignment_id}")
def delete_entity_alignment(alignment_id: str, project_id: str):
    if not state_repository.delete_entity_alignment(project_id, alignment_id):
        raise HTTPException(status_code=404, detail="Identity mapping not found")
    return {"status": "deleted", "id": alignment_id}


# ======================================================
# Graph Preview
# ======================================================

@router.get("/preview")
def preview_graph():

    mapper = get_mapper()

    nodes = []
    edges = []

    for entity, mapping in mapper.mappings.items():

        nodes.append(
            {
                "id": entity,
                "label": mapping.get(
                    "label",
                    entity,
                ),
                "node_label": mapping.get(
                    "source",
                    {},
                ).get(
                    "node_label",
                    entity,
                ),
                "properties": list(
                    mapping.get(
                        "properties",
                        {},
                    ).keys()
                ),
            }
        )

        for relation_name, relation in (
            mapping.get(
                "relations",
                {},
            ).items()
        ):

            target = (
                relation
                .get("target", {})
                .get("entity")
            )

            if not target:
                continue

            edges.append(
                {
                    "source": entity,
                    "target": target,
                    "name": relation_name,
                    "label": relation.get(
                        "label",
                        relation_name,
                    ),
                    "relationship_type": (
                        relation.get(
                            "relationship_type",
                            relation_name.upper(),
                        )
                    ),
                }
            )

    return {
        "nodes": nodes,
        "edges": edges,
    }


# ======================================================
# Build
# ======================================================

@router.post("/build")
def start_build(
    request: BuildRequest,
    background_tasks: BackgroundTasks = None,
):
    return _publish_build(request, background_tasks)


def _publish_build(request: BuildRequest, background_tasks: BackgroundTasks | None):
    """Publish a validated Mapping for direct, read-only graph projection.

    This endpoint deliberately replaces the former Neo4j ingestion job. Source
    rows remain in the configured source; the graph is projected from
    those rows whenever it is explored.
    """
    if not request.project_id:
        raise HTTPException(status_code=400, detail="project_id is required")
    directory = project_mapping_dir(request.project_id)
    with mapping_write_lock(directory):
        baseline = state_repository.latest_mapping_version(request.project_id)
        mapper = get_mapper(request.project_id)
        # Legacy migration can update Mapping files during this first load.
        manifest = mapping_manifest(directory)
    validation = _validate_mappings(request.project_id, request, mapper)
    if not validation["valid"]:
        raise HTTPException(status_code=400, detail={"message": "模型驗證失敗：" + "；".join(validation["errors"]), **validation})
    # A Mapping can be validated with an ad-hoc path in the builder. Persist that
    # path as a project source at publish time so the graph projection has an
    # explicit, enabled source to read afterwards.
    source_id = request.source_id
    if not source_id:
        db_path = resolve_sqlite_path(request.source_path)
        existing_source = next((
            source for source in state_repository.list_sources(request.project_id)
            if source["source_type"] == "sqlite" and source["config"].get("path") == str(db_path)
        ), None)
        if existing_source:
            source_id = existing_source["id"]
            if not existing_source["active"]:
                state_repository.set_source_active(source_id, True)
        else:
            source_id = str(uuid.uuid4())
            state_repository.save_source({
                "id": source_id,
                "project_id": request.project_id,
                "name": f"Published SQLite source ({db_path.name})",
                "source_type": "sqlite",
                "config": {"path": str(db_path)},
            })
    request = request.model_copy(update={"source_id": source_id})
    with mapping_write_lock(directory):
        if (mapping_manifest(directory) != manifest
                or state_repository.latest_mapping_version(request.project_id) != baseline):
            raise HTTPException(status_code=409, detail="專案模型在驗證期間有變更，請重新發布。")
        version = _save_build_version(request, mapper, expected_version=baseline["version"] if baseline else 0)
        _refresh_graph_schema(request.project_id, mapper)
    return _finish_published_build(request, background_tasks, mapper, version)


def _save_build_version(request: BuildRequest, mapper: SemanticMapper, *, expected_version: int,
                        auto_build_receipt: tuple[str, dict[str, Any]] | None = None):
    return state_repository.create_mapping_version(
        request.project_id, list(mapper.mappings.values()),
        state_repository.list_entity_alignments(request.project_id), [],
        auto_build_receipt=auto_build_receipt, expected_version=expected_version,
    )


def _refresh_graph_schema(project_id: str, mapper: SemanticMapper):
    try:
        project_graph_schema(state_repository, project_id, mapper.mapping_dir, lambda: mapper)
    except Exception:
        logger.exception("Unable to warm graph schema for project %s", project_id)


def _finish_published_build(request: BuildRequest, background_tasks: BackgroundTasks | None,
                            mapper: SemanticMapper, version: dict[str, Any]):
    source_id = request.source_id
    schema_index = schedule_schema_navigation_refresh(request.project_id, background_tasks, mapper=mapper)
    vocabulary_index = schedule_project_vocabulary_refresh(
        request.project_id, background_tasks, request.entity_names or None, mapper=mapper,
    )
    job = create_job(source_id=source_id, project_id=request.project_id)
    job.mapping_version_id = version["id"]
    job.status = "done"
    job.finished_at = datetime.now(timezone.utc).isoformat()
    job.result = {
        "mode": "projection", "mapping_version": version["version"], "data_quality": [],
        "data_quality_note": "發布只保存 Mapping 版本；來源資料品質檢查不在發布期間全表掃描。",
        "schema_index": schema_index, "vocabulary_index": vocabulary_index,
    }
    job.logs = [{
        "step": "publish_mapping",
        "message": "Mapping 已發布；發布不會重新讀取所有來源資料，知識圖譜依既有資料讀取流程運作。",
        "time": job.finished_at,
    }]
    if schema_index["status"] not in {"ready", "scheduled", "lexical_fallback"}:
        job.logs.append({
            "step": "schema_index",
            "message": "Schema 向量索引尚未更新；查詢時會使用既有索引或詞彙比對。",
            "time": job.finished_at,
        })
    state_repository.update_job(job.to_dict())

    return {
        "job_id": job.id,
        "status": job.status,
        "mapping_version": version,
        "schema_index": schema_index,
        "vocabulary_index": vocabulary_index,
    }


# ======================================================
# Build Status
# ======================================================

@router.get("/build/{job_id}")
def get_build_status(
    job_id: str,
    project_id: str | None = None,
):

    job = get_job(
        job_id
    )

    # Non-admin callers are authorized for the project_id they pass, so a job
    # from any other project must look the same as a missing one.
    if job is not None and project_id is not None and job.to_dict().get("project_id") != project_id:
        job = None

    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Build job not found",
        )

    return job.to_dict()

@router.get("/mapping/{entity}")
def get_mapping(
    entity: str,
    project_id: str,
):
    mapping = get_mapping_service(project_id).get_mapping(
        entity
    )

    if mapping is None:
        raise HTTPException(
            status_code=404,
            detail=f"Mapping not found: {entity}",
        )

    return mapping


@router.post("/mapping")
def save_mapping(
    request: MappingRequest,
    background_tasks: BackgroundTasks,
):
    try:
        mapping = request.model_dump()

        file_path = get_mapping_service(request.project_id).save_mapping(mapping, preserve_graph_group=True)
        schema_index = schedule_schema_navigation_refresh(request.project_id, background_tasks)
        vocabulary_index = schedule_project_vocabulary_refresh(request.project_id, background_tasks, [request.entity])

        return {
            "status": "saved",
            "entity": request.entity,
            "file": str(file_path),
            "schema_index": schema_index,
            "vocabulary_index": vocabulary_index,
        }

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e),
        )


@router.delete("/mapping/{entity}")
def delete_mapping(
    entity: str,
    project_id: str,
):
    service = get_mapping_service(project_id)
    if not any(item.get("entity") == entity for item in service.list_mappings()):
        raise HTTPException(
            status_code=404,
            detail=f"Mapping not found: {entity}",
        )
    remove_project_entities(project_id, {entity})
    return {
        "status": "deleted",
        "project_id": project_id,
        "entity": entity,
    }


# ======================================================
# Knowledge graph: quick concept edits and folders
# ======================================================

def _graph_group_index(project_id: str):
    return project_graph_groups(state_repository, project_id, project_mapping_dir(project_id), lambda: get_mapper(project_id))


def _draft_matches_published(project_id: str, latest: dict[str, Any] | None) -> bool:
    """True when the editable Mapping draft equals the latest published version."""
    if not latest:
        return False
    entries, fingerprint = _project_mapping_catalog(project_id)
    if not entries:
        return False
    published = state_repository.mapping_version_fingerprint(project_id, latest["version"])
    if published is None:
        published = _legacy_version_fingerprint(state_repository, project_id, latest["version"], latest["created_at"])
    return published == model_fingerprint_from_mappings(fingerprint, state_repository.list_entity_alignments(project_id))


def _save_presentation_change(project_id: str, service: MappingService, mappings: list[dict[str, Any]]):
    """Save Mapping changes that only affect how the model reads or is laid out.

    The caller holds the Mapping write lock. When the draft equalled the latest
    published version, that version is updated in place so the change applies
    at once without adding a version number. Otherwise the change joins the
    pending draft. Returns ``(published_version, draft_pending, mapper)``.
    """
    latest = state_repository.latest_mapping_version(project_id)
    was_published = _draft_matches_published(project_id, latest)
    for mapping in mappings:
        service.save_mapping(mapping, preserve_graph_group=True)
    mapper = get_mapper(project_id)
    if not was_published:
        return None, latest is not None, mapper
    amended = state_repository.amend_latest_mapping_version(
        project_id, latest["version"], list(mapper.mappings.values()), state_repository.list_entity_alignments(project_id),
    )
    return amended, amended is None, mapper


def _version_summary(version: dict[str, Any] | None) -> dict[str, Any] | None:
    return {"version": version["version"], "created_at": version["created_at"]} if version else None


def _request_user_id(request: Request | None) -> str | None:
    user = getattr(getattr(request, "state", None), "user", None)
    return user.get("id") if isinstance(user, dict) else None


def _display_snapshot(mapping: dict[str, Any]) -> dict[str, Any]:
    properties = mapping.get("properties") or {}
    return {
        "label": str(mapping.get("label") or mapping.get("entity") or ""),
        "description": str(mapping.get("description") or ""),
        "properties": {
            name: str(definition.get("label") or "") if isinstance(definition, dict) else ""
            for name, definition in properties.items()
        },
    }


class ConceptDisplayUpdate(BaseModel):
    project_id: str
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1200)
    # Field (property) name -> display name. An empty name shows the field name itself.
    properties: dict[str, Annotated[str, Field(max_length=200)]] = Field(default_factory=dict, max_length=500)
    # The values the form was opened with, to refuse overwriting someone else's edit.
    expected: dict[str, Any]


@router.patch("/projects/{project_id}/graph/concepts/{entity}/display")
def update_concept_display(project_id: str, entity: str, body: ConceptDisplayUpdate, request: Request,
                           background_tasks: BackgroundTasks):
    """Change only how a concept reads: its display name, description and field display names.

    The Entity name, source table, column mapping and relations stay untouched,
    so relations, Identity Mapping and stored versions keep resolving. The edit
    applies at once (see ``_save_presentation_change``) and is audited.
    """
    if body.project_id != project_id:
        raise HTTPException(status_code=400, detail="project_id 不一致")
    label = body.label.strip()
    if not label:
        raise HTTPException(status_code=400, detail="顯示名稱不可空白")
    description = body.description.strip()
    service = get_mapping_service(project_id)
    with mapping_write_lock(service.mapping_dir):
        mapping = service.get_mapping(entity)
        if not mapping or mapping.get("entity") != entity:
            raise HTTPException(status_code=404, detail=f"找不到概念：{entity}")
        before = _display_snapshot(mapping)
        expected = body.expected or {}
        if (str(expected.get("label") or "") != before["label"]
                or str(expected.get("description") or "") != before["description"]
                or any(str((expected.get("properties") or {}).get(name) or "") != before["properties"].get(name, "")
                       for name in body.properties)):
            raise HTTPException(status_code=409, detail="這個概念剛被其他人修改過，請關閉後重新開啟再編輯。")
        unknown = sorted(set(body.properties) - set(before["properties"]))
        if unknown:
            raise HTTPException(status_code=400, detail=f"找不到欄位：{', '.join(unknown)}")

        updated = dict(mapping)
        updated["label"] = label
        if description:
            updated["description"] = description
        elif "description" in updated:
            updated["description"] = ""
        properties = {name: dict(definition) if isinstance(definition, dict) else definition
                      for name, definition in (mapping.get("properties") or {}).items()}
        for name, display in body.properties.items():
            definition = properties[name]
            if not isinstance(definition, dict):
                continue
            display = display.strip()
            if display and display != name:
                definition["label"] = display
            else:
                definition.pop("label", None)
        updated["properties"] = properties
        after = _display_snapshot(updated)
        changes = {}
        if after["label"] != before["label"]:
            changes["label"] = {"before": before["label"], "after": after["label"]}
        if after["description"] != before["description"]:
            changes["description"] = {"before": before["description"], "after": after["description"]}
        property_changes = {
            name: {"before": before["properties"][name], "after": after["properties"][name]}
            for name in body.properties if after["properties"][name] != before["properties"][name]
        }
        if property_changes:
            changes["properties"] = property_changes

        published_version = None
        draft_pending = False
        if changes:
            published_version, draft_pending, mapper = _save_presentation_change(project_id, service, [updated])
            state_repository.record_concept_display_audit_event(
                project_id, entity, _request_user_id(request),
                {**changes, "published_version": published_version["version"] if published_version else None},
            )
            schedule_schema_navigation_refresh(project_id, background_tasks, mapper=mapper)
            schedule_project_vocabulary_refresh(project_id, background_tasks, [entity], mapper=mapper)
    index = _graph_group_index(project_id)
    return {
        "entity": entity, **after, "changed": sorted(changes),
        "published_version": _version_summary(published_version),
        "draft_pending": draft_pending, "model_revision": index.revision,
    }


@router.get("/projects/{project_id}/graph/concepts/display-audit-events")
def concept_display_audit_events(project_id: str, limit: int = Query(default=100, ge=1, le=500)):
    project_mapping_dir(project_id)
    return {"events": state_repository.list_concept_display_audit_events(project_id, limit)}


MAX_GRAPH_FOLDERS = 200


class GraphFolderRequest(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=80)


class GraphFolderMemberRequest(BaseModel):
    project_id: str
    folder_id: str | None = Field(default=None, max_length=64)


def _folder_name(project_id: str, name: str, folder_id: str | None = None) -> str:
    name = " ".join(name.split())
    if not name:
        raise HTTPException(status_code=400, detail="資料夾名稱不可空白")
    if any(folder["name"].casefold() == name.casefold() and folder["id"] != folder_id
           for folder in state_repository.list_graph_folders(project_id)):
        raise HTTPException(status_code=409, detail=f"已有名為「{name}」的資料夾")
    return name


def _folder_group(index, folder_id: str) -> dict[str, Any]:
    return {**index.groups[folder_id], "member_count": len(index.members[folder_id])}


@router.post("/projects/{project_id}/graph/folders")
def create_graph_folder(project_id: str, body: GraphFolderRequest):
    if body.project_id != project_id:
        raise HTTPException(status_code=400, detail="project_id 不一致")
    project_mapping_dir(project_id)
    if len(state_repository.list_graph_folders(project_id)) >= MAX_GRAPH_FOLDERS:
        raise HTTPException(status_code=400, detail=f"每個專案最多 {MAX_GRAPH_FOLDERS} 個資料夾")
    folder = state_repository.create_graph_folder(project_id, _folder_name(project_id, body.name))
    index = _graph_group_index(project_id)
    return {"group": _folder_group(index, folder["id"]), "model_revision": index.revision}


def _folder_members(service: MappingService, folder_id: str) -> list[dict[str, Any]]:
    return [mapping for mapping in service.list_mappings()
            if ((mapping.get("metadata") or {}).get("graph_folder") or {}).get("id") == folder_id]


def _with_folder(mapping: dict[str, Any], folder: dict[str, Any] | None) -> dict[str, Any]:
    metadata = dict(mapping.get("metadata") or {})
    metadata["graph_folder"] = {"id": folder["id"], "label": folder["name"]} if folder else None
    return {**mapping, "metadata": metadata}


@router.patch("/projects/{project_id}/graph/folders/{folder_id}")
def rename_graph_folder(project_id: str, folder_id: str, body: GraphFolderRequest, request: Request = None):
    if body.project_id != project_id:
        raise HTTPException(status_code=400, detail="project_id 不一致")
    service = get_mapping_service(project_id)
    with mapping_write_lock(service.mapping_dir):
        if state_repository.get_graph_folder(project_id, folder_id) is None:
            raise HTTPException(status_code=404, detail="找不到資料夾")
        folder = state_repository.rename_graph_folder(project_id, folder_id, _folder_name(project_id, body.name, folder_id))
        if folder is None:
            raise HTTPException(status_code=404, detail="找不到資料夾")
        members = _folder_members(service, folder_id)
        published_version = None
        if members:
            published_version, _, _ = _save_presentation_change(project_id, service, [_with_folder(item, folder) for item in members])
    index = _graph_group_index(project_id)
    return {"group": _folder_group(index, folder_id), "model_revision": index.revision,
            "published_version": _version_summary(published_version)}


@router.delete("/projects/{project_id}/graph/folders/{folder_id}")
def delete_graph_folder(project_id: str, folder_id: str, request: Request = None):
    """Delete a folder. Its concepts return to the groups their sources give them."""
    service = get_mapping_service(project_id)
    with mapping_write_lock(service.mapping_dir):
        if state_repository.get_graph_folder(project_id, folder_id) is None:
            raise HTTPException(status_code=404, detail="找不到資料夾")
        members = _folder_members(service, folder_id)
        if members:
            _save_presentation_change(project_id, service, [_with_folder(item, None) for item in members])
            user_id = _request_user_id(request)
            for item in members:
                state_repository.record_concept_display_audit_event(
                    project_id, item["entity"], user_id, {"folder": {"before": folder_id, "after": None}})
        state_repository.delete_graph_folder(project_id, folder_id)
    index = _graph_group_index(project_id)
    return {"status": "deleted", "model_revision": index.revision}


@router.put("/projects/{project_id}/graph/concepts/{entity}/folder")
def move_concept_to_folder(project_id: str, entity: str, body: GraphFolderMemberRequest, request: Request = None):
    """Put a concept in one of the project's graph folders, or take it out (``folder_id`` null).

    The folder is written to the concept's Mapping (``metadata.graph_folder``)
    and applies at once without a new version number.
    """
    if body.project_id != project_id:
        raise HTTPException(status_code=400, detail="project_id 不一致")
    before = _graph_group_index(project_id)
    service = get_mapping_service(project_id)
    published_version = None
    with mapping_write_lock(service.mapping_dir):
        mapping = service.get_mapping(entity)
        if not mapping or mapping.get("entity") != entity:
            raise HTTPException(status_code=404, detail=f"找不到概念：{entity}")
        folder = None
        if body.folder_id is not None:
            folder = state_repository.get_graph_folder(project_id, body.folder_id)
            if folder is None:
                raise HTTPException(status_code=404, detail="找不到資料夾")
        current = ((mapping.get("metadata") or {}).get("graph_folder") or {}).get("id")
        if current != (folder or {}).get("id"):
            published_version, _, _ = _save_presentation_change(project_id, service, [_with_folder(mapping, folder)])
            state_repository.record_concept_display_audit_event(
                project_id, entity, _request_user_id(request), {"folder": {"before": current, "after": (folder or {}).get("id")}})
    index = _graph_group_index(project_id)
    previous_id, group_id = before.entity_groups.get(entity), index.entity_groups[entity]
    previous = ({**index.groups[previous_id], "member_count": len(index.members[previous_id])} if previous_id in index.groups
                else {**before.groups[previous_id], "member_count": 0} if previous_id in before.groups else None)
    return {
        "entity": entity,
        "group": {**index.groups[group_id], "member_count": len(index.members[group_id])},
        "previous_group": previous,
        "model_revision": index.revision,
        "published_version": _version_summary(published_version),
    }
