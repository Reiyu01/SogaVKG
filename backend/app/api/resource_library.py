"""Permission-scoped reusable Mapping packages."""

from asyncio import to_thread
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.auth import current_user
from app.core.config import PLATFORM_STATE_DATABASE_URL, PROJECT_IMPORT_ROOT, PROJECT_MAPPING_ROOT
from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_service import MappingService
from app.services.uploaded_table_adapter import UploadedTableAdapter, upload_directory
from app.services.data_preflight import profile_table, preview_transformations, propose_import_batch_plans, relation_candidates_for_batch
from app.services.runtime_credentials import source_config_with_runtime_password, user_source_config_with_runtime_secret, store_user_source_credential, ensure_credential_encryption_available
from app.services.source_diagnostics import inspect_source_schema, source_error_http_exception
from app.adapters.source_adapter import create_source_adapter

router = APIRouter(prefix="/resource-library", tags=["Reusable resources"])
state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
WORKSPACE_STAGING_ROOT = PROJECT_IMPORT_ROOT / "_resource_staging"
RESOURCE_FILES_ROOT = PROJECT_IMPORT_ROOT / "_resource_files"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_UPLOAD_EXTENSIONS = {".csv", ".tsv", ".xlsx"}


class WorkspaceBatchRequest(BaseModel):
    tables: list[dict] = Field(min_length=1, max_length=20)
    include_samples: bool = False


class WorkspaceResourceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    visibility_scope: str = Field(pattern="^(private|organization)$")
    tables: list[dict] = Field(min_length=1, max_length=20)


class UserSourceRequest(BaseModel):
    source_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    source_type: str = Field(pattern="^(postgresql|google_sheets|http_json)$")
    config: dict


class SaveProjectPackage(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    visibility_scope: str = Field(pattern="^(private|project|organization)$")
    visibility_project_id: str | None = None


def _user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(401, "請先登入")
    return user


def _can_project(user: dict, project_id: str, minimum_role: str = "viewer") -> bool:
    return user.get("role") == "admin" or state.project_role_allows(project_id, user["id"], minimum_role)


def _safe_config(config: dict) -> dict:
    """Persist only connection descriptors; never copy credentials into a package."""
    forbidden = ("password", "secret", "token", "private_key", "service_account_json", "credential_ref", "credential")
    def clean(value):
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items() if not any(part in key.lower() for part in forbidden)}
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value
    return clean(config)


def _visible_resource(user: dict, resource_id: str) -> dict:
    accessible = [item["id"] for item in state.list_user_projects(user["id"])]
    for item in state.list_reusable_resources(user["id"], is_admin=user.get("role") == "admin", accessible_project_ids=accessible):
        if item["id"] == resource_id:
            return item
    raise HTTPException(404, "找不到可存取的通用資源")


def _public_resource(item: dict, user: dict) -> dict:
    result = {key: value for key, value in item.items() if key != "owner_user_id"}
    result["can_delete"] = item.get("owner_user_id") == user["id"] or user.get("role") == "admin"
    return result


def _workspace_import(user_id: str, upload_id: str):
    try:
        directory = upload_directory(WORKSPACE_STAGING_ROOT, user_id, upload_id)
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        adapter = UploadedTableAdapter.from_upload(directory, metadata["stored_name"], table_name=metadata.get("table_name"))
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
        raise source_error_http_exception("uploaded_file", error, prefix="讀取暫存檔失敗") from error
    return metadata, adapter, directory


def _public_user_source(source: dict) -> dict:
    result = {key: value for key, value in source.items() if key != "owner_user_id"}
    result["credential_configured"] = bool(state.get_user_source_credential(source["id"], source["owner_user_id"]))
    return result


@router.get("/sources")
def list_user_sources(request: Request):
    user = _user(request)
    return {"sources": [_public_user_source(source) for source in state.list_user_sources(user["id"])]}


@router.post("/sources")
def save_user_source(body: UserSourceRequest, request: Request):
    user = _user(request)
    existing = state.get_user_source(body.source_id, user["id"]) if body.source_id else None
    if body.source_id and not existing:
        raise HTTPException(404, "找不到此使用者的資料來源")
    if existing and existing["source_type"] != body.source_type:
        raise HTTPException(400, "不能變更已保存來源的類型，請新增一個連線")
    secret = None
    if body.source_type == "postgresql":
        required = ("host", "database", "username")
        if any(not str(body.config.get(key) or "").strip() for key in required):
            raise HTTPException(400, "PostgreSQL 需要 Host、Database 和 Username")
        secret = str(body.config.get("password") or "")
        if not secret and not existing:
            raise HTTPException(400, "請輸入 PostgreSQL 密碼")
        config = {"host": str(body.config["host"]).strip(), "port": int(body.config.get("port") or 5432), "database": str(body.config["database"]).strip(), "username": str(body.config["username"]).strip()}
        if not (1 <= config["port"] <= 65535):
            raise HTTPException(400, "PostgreSQL Port 必須介於 1 到 65535")
        credential_type = "postgres_password"
    elif body.source_type == "google_sheets":
        spreadsheet_id = str(body.config.get("spreadsheet_id") or "").strip()
        if not spreadsheet_id:
            raise HTTPException(400, "Google Sheets 需要試算表 ID")
        secret = body.config.get("service_account_json")
        if isinstance(secret, dict):
            secret = json.dumps(secret, ensure_ascii=False)
        if not secret and not existing:
            raise HTTPException(400, "請上傳 Service Account JSON 憑證")
        if secret:
            try:
                parsed = json.loads(secret)
            except (TypeError, json.JSONDecodeError) as error:
                raise HTTPException(400, "Service Account 憑證必須是有效 JSON") from error
            if not isinstance(parsed, dict) or parsed.get("type") != "service_account" or not parsed.get("client_email") or not parsed.get("private_key"):
                raise HTTPException(400, "請提供完整的 Service Account JSON 憑證")
            secret = json.dumps(parsed, ensure_ascii=False)
        config = {"spreadsheet_id": spreadsheet_id}
        credential_type = "google_service_account"
    else:
        from app.adapters.http_json_source_adapter import validate_http_json_config
        try:
            config = validate_http_json_config(body.config)
        except (TypeError, ValueError) as error:
            raise HTTPException(400, str(error)) from error
        secret_value = body.config.get("api_credential")
        if secret_value is not None and not isinstance(secret_value, dict):
            raise HTTPException(400, "HTTP JSON API 憑證格式必須是 JSON 物件")
        auth_type = config["auth_type"]
        if auth_type == "none" and secret_value is not None:
            raise HTTPException(400, "驗證方式為無驗證時，不應提供 API 憑證")
        if auth_type == "bearer" and secret_value and not str(secret_value.get("token") or "").strip():
            raise HTTPException(400, "請輸入 Bearer Token")
        if auth_type == "api_key" and secret_value and not str(secret_value.get("api_key") or "").strip():
            raise HTTPException(400, "請輸入 API Key")
        if auth_type == "basic" and secret_value and (not str(secret_value.get("username") or "").strip() or not str(secret_value.get("password") or "").strip()):
            raise HTTPException(400, "請輸入 Basic 帳號與密碼")
        has_old_credential = bool(existing and state.get_user_source_credential(existing["id"], user["id"]))
        auth_changed = bool(existing and existing.get("config", {}).get("auth_type", "none") != auth_type)
        if auth_type != "none" and not secret_value and (not has_old_credential or auth_changed):
            raise HTTPException(400, "請輸入此 HTTP JSON API 所需的憑證")
        secret = json.dumps(secret_value, ensure_ascii=False) if secret_value else None
        credential_type = "http_api_credential"
    if secret:
        try:
            ensure_credential_encryption_available()
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error
    source_id = body.source_id or str(uuid.uuid4())
    source = state.save_user_source({"id": source_id, "owner_user_id": user["id"], "name": body.name.strip(), "source_type": body.source_type, "config": config})
    if secret:
        try:
            store_user_source_credential(source, credential_type, secret)
        except (RuntimeError, ValueError) as error:
            raise HTTPException(503, str(error)) from error
    elif body.source_type == "http_json" and config.get("auth_type") == "none" and existing:
        state.delete_user_source_credential(source_id, user["id"])
    return _public_user_source(state.get_user_source(source_id, user["id"]) or source)


@router.post("/sources/{source_id}/schema")
def inspect_user_source(source_id: str, request: Request):
    user = _user(request)
    source = state.get_user_source(source_id, user["id"])
    if not source or not source.get("active"):
        raise HTTPException(404, "找不到可用的通用資料來源")
    try:
        config = user_source_config_with_runtime_secret(source)
    except Exception as error:
        raise source_error_http_exception(source["source_type"], error, prefix="來源憑證錯誤") from error
    return inspect_source_schema(source["source_type"], config)


@router.delete("/sources/{source_id}")
def delete_user_source(source_id: str, request: Request):
    user = _user(request)
    if not state.delete_user_source(source_id, user["id"]):
        raise HTTPException(404, "找不到此使用者的資料來源")
    return {"status": "deleted", "id": source_id}


@router.post("/imports")
async def upload_workspace_import(request: Request):
    user = _user(request)
    filename = unquote(request.headers.get("x-filename", "")).replace("\\", "/").split("/")[-1].strip()
    suffix = Path(filename).suffix.lower()
    if not filename or suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(400, "請上傳 CSV、TSV 或 XLSX 檔案")
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "單一檔案上限為 20 MB")
    chunks = bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "單一檔案上限為 20 MB")
    if not chunks:
        raise HTTPException(400, "上傳檔案是空的")
    upload_id = str(uuid.uuid4())
    directory = upload_directory(WORKSPACE_STAGING_ROOT, user["id"], upload_id)
    source_dir = directory / "original"
    source_dir.mkdir(parents=True, exist_ok=False)
    stored_name = f"source{suffix}"
    path = source_dir / stored_name
    path.write_bytes(chunks)
    try:
        table_name = Path(filename).stem[:120] or "table"
        adapter = await to_thread(UploadedTableAdapter.from_upload, directory, stored_name,
                                  table_name=table_name if suffix != ".xlsx" else None)
        schema = await to_thread(adapter.inspect_schema)
    except (ValueError, OSError) as error:
        shutil.rmtree(directory, ignore_errors=True)
        raise source_error_http_exception("uploaded_file", error, prefix="無法讀取上傳檔案") from error
    metadata = {"id": upload_id, "name": filename[:255], "stored_name": stored_name, "extension": suffix,
                "table_name": table_name if suffix != ".xlsx" else None,
                "size_bytes": len(chunks), "created_at": datetime.now(timezone.utc).isoformat(),
                "tables": [{"name": table["name"], "row_count": table["row_count"], "columns": [column["name"] for column in table["columns"]], "header_issues": table["header_issues"]} for table in schema["tables"]]}
    (directory / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    return metadata


@router.get("/imports")
def list_workspace_imports(request: Request):
    user = _user(request)
    root = WORKSPACE_STAGING_ROOT / user["id"]
    imports = []
    if root.exists():
        for path in root.glob("*/metadata.json"):
            try:
                imports.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
    imports.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return {"imports": imports}


@router.delete("/imports/{upload_id}")
def delete_workspace_import(upload_id: str, request: Request):
    user = _user(request)
    _, _, directory = _workspace_import(user["id"], upload_id)
    shutil.rmtree(directory)
    return {"status": "deleted", "id": upload_id}


@router.post("/data-preflight/batch")
def analyze_workspace_batch(body: WorkspaceBatchRequest, request: Request):
    user = _user(request)
    profiles, sources, adapters, adapters_by_ref = [], {}, {}, {}
    seen = set()
    active_source_type = "unknown"
    try:
        for item in body.tables:
            kind, table = item.get("kind", "upload"), item.get("table")
            identifier = item.get("upload_id") if kind == "upload" else item.get("source_id")
            project_id = item.get("project_id")
            if kind not in {"upload", "source"} or not isinstance(identifier, str) or not isinstance(table, str) or not table.strip():
                raise ValueError("每張表都需要有效來源與資料表")
            key = (kind, identifier, project_id, table)
            if key in seen:
                raise ValueError(f"重複選取資料表：{table}")
            seen.add(key)
            if kind == "upload":
                active_source_type = "uploaded_file"
                metadata, adapter, _ = _workspace_import(user["id"], identifier)
                source = {"id": identifier, "name": metadata["name"], "source_type": "uploaded_file", "config": {"table_name": table}}
            elif item.get("source_scope") == "user":
                source = state.get_user_source(identifier, user["id"])
                if not source or not source.get("active"):
                    raise HTTPException(404, "找不到目前使用者的連線")
                metadata = {"name": source["name"]}
                active_source_type = source["source_type"]
                try:
                    adapter = create_source_adapter(source["source_type"], user_source_config_with_runtime_secret(source))
                except Exception as error:
                    raise source_error_http_exception(active_source_type, error, prefix="連線來源失敗") from error
            else:
                source = state.get_source(identifier)
                if not project_id or not _can_project(user, project_id) or not source or source.get("project_id") != project_id or not source.get("active"):
                    raise HTTPException(404, "找不到目前使用者有權讀取的資料來源")
                metadata = {"name": source["name"]}
                active_source_type = source["source_type"]
                try:
                    adapter = create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
                except Exception as error:
                    raise source_error_http_exception(active_source_type, error, prefix="連線來源失敗") from error
            upload_id = identifier
            try:
                profile = profile_table(adapter, table)
            except Exception as error:
                raise source_error_http_exception(active_source_type, error, prefix=f"讀取資料表「{table}」失敗") from error
            source_scope = item.get("source_scope") or "project"
            ref = f"{kind}:{source_scope}:{project_id or user['id']}:{upload_id}:{table}"
            profile.update({"ref": ref, "source_id": upload_id, "source_name": metadata["name"], "kind": kind})
            profiles.append(profile)
            sources[ref] = {"kind": kind, "scope": source_scope, "id": upload_id, "project_id": project_id, "name": metadata["name"], "source_type": source["source_type"], "table": table, "config": _safe_config(source.get("config") or {})}
            adapters[(kind, project_id, upload_id)] = adapter
            adapters_by_ref[ref] = adapter
        targets = [{"source_id": item["source_id"], "source_name": item["source_name"], "table": item["table"], "columns": [column["name"] for column in item["columns"]], "rows": item["_sample_rows"], "total_rows": item.get("total_rows"), "primary_key": item.get("primary_key_assessment", {}).get("column")} for item in profiles]
        candidates = relation_candidates_for_batch(profiles, targets)
        suggestions, model_used = propose_import_batch_plans(profiles, candidates, body.include_samples, [], adapters_by_ref=adapters_by_ref)
        results = []
        for profile in profiles:
            ref = profile["ref"]
            recommendation = suggestions[ref]
            transforms = [{"operation": item["operation"], "column": item["column"]} for item in recommendation.get("cleanup_suggestions", []) if item.get("apply_by_default") is True]
            results.append({"ref": ref, "source": sources[ref], "profile": {key: value for key, value in profile.items() if not key.startswith("_") and key not in {"source_id", "source_name", "kind", "ref"}},
                "relation_candidates": candidates[ref], "suggestions": recommendation,
                "preview": {"read_only": True, "rows": preview_transformations(profile["_sample_rows"], transforms, recommendation.get("primary_key", {}).get("generate_platform_id", False)), "original_rows": profile["preview_rows"], "transformations": transforms}})
        return {"results": results, "model_used": model_used, "notice": "只分析本次選取的表格；預覽不會改動原始上傳檔。"}
    except HTTPException:
        raise
    except (KeyError, RuntimeError, ValueError, StopIteration) as error:
        raise source_error_http_exception(active_source_type, error, prefix="無法分析批次資料") from error
    except Exception as error:
        raise source_error_http_exception(active_source_type, error, prefix="無法讀取所選來源") from error


@router.post("/from-import-batch")
def save_workspace_batch(body: WorkspaceResourceRequest, request: Request):
    user = _user(request)
    resource_id = str(uuid.uuid4())
    resource_dir = RESOURCE_FILES_ROOT / resource_id / "files"
    resource_dir.mkdir(parents=True, exist_ok=False)
    source_refs, sources, mappings, copied, contexts = {}, [], [], {}, []
    try:
        for item in body.tables:
            kind, table = item.get("kind", "upload"), item.get("table")
            upload_id = item.get("upload_id") if kind == "upload" else item.get("source_id")
            project_id = item.get("project_id")
            entity = str(item.get("entity") or "").strip()
            primary_key = str(item.get("primary_key") or "").strip()
            if not entity or not primary_key:
                raise ValueError("每張資料表都需要資料類型名稱和主鍵欄位")
            if kind == "upload":
                metadata, adapter, directory = _workspace_import(user["id"], upload_id)
                source = {"name": metadata["name"], "source_type": "uploaded_file", "config": {"resource_file_key": None, "table_name": table}}
                identity = (kind, upload_id, table)
            elif item.get("source_scope") == "user":
                source = state.get_user_source(upload_id, user["id"])
                if not source or not source.get("active"):
                    raise HTTPException(404, "找不到目前使用者的連線")
                metadata = {"name": source["name"]}
                adapter = create_source_adapter(source["source_type"], user_source_config_with_runtime_secret(source))
                directory = None
                identity = ("user_source", upload_id)
            elif kind == "source":
                source = state.get_source(upload_id)
                if not project_id or not _can_project(user, project_id) or not source or source.get("project_id") != project_id or not source.get("active"):
                    raise HTTPException(404, "找不到目前使用者有權保存的資料來源")
                metadata = {"name": source["name"]}
                adapter = create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
                directory = None
                identity = (kind, project_id, upload_id)
                if source["source_type"] == "uploaded_file":
                    original_config = source.get("config") or {}
                    upload_id_for_source = original_config.get("upload_id")
                    upload_directory_path = upload_directory(PROJECT_IMPORT_ROOT, project_id, upload_id_for_source)
                    metadata = json.loads((upload_directory_path / "metadata.json").read_text(encoding="utf-8"))
                    directory = upload_directory_path
            else:
                raise ValueError("來源類型不支援")
            columns = adapter.table_columns(table)
            if primary_key not in columns:
                raise ValueError(f"{table} 的主鍵欄位「{primary_key}」目前不存在；請先在預覽步驟確認修改後的欄位")
            if identity not in source_refs:
                source_ref = f"source_{len(sources) + 1}"
                source_refs[identity] = source_ref
                if kind == "upload":
                    if upload_id not in copied:
                        file_key = f"file_{len(copied) + 1}{metadata['extension']}"
                        shutil.copy2(directory / "original" / metadata["stored_name"], resource_dir / file_key)
                        copied[upload_id] = file_key
                    source_config = {"resource_file_key": copied[upload_id], "table_name": table}
                elif source["source_type"] == "uploaded_file":
                    original_config = source.get("config") or {}
                    original_upload_id = original_config["upload_id"]
                    copy_key = f"{project_id}:{original_upload_id}"
                    if copy_key not in copied:
                        file_key = f"file_{len(copied) + 1}{metadata['extension']}"
                        shutil.copy2(directory / "original" / metadata["stored_name"], resource_dir / file_key)
                        copied[copy_key] = file_key
                    source_config = {"resource_file_key": copied[copy_key], "table_name": table}
                else:
                    source_config = _safe_config(source.get("config") or {})
                sources.append({"key": source_ref, "name": metadata["name"], "source_type": source["source_type"], "config": source_config})
            source_ref = source_refs[identity]
            contexts.append({"adapter": adapter, "columns": columns})
            raw_properties = item.get("properties")
            if isinstance(raw_properties, list):
                property_pairs = [(str(value), str(value)) for value in raw_properties]
            elif isinstance(raw_properties, dict):
                property_pairs = [(str(name), str(definition.get("column") if isinstance(definition, dict) else definition)) for name, definition in raw_properties.items()]
            else:
                property_pairs = [(column, column) for column in sorted(columns)]
            if not property_pairs or any(column not in columns for _, column in property_pairs):
                raise ValueError(f"{table} 的 Mapping 欄位包含不存在的來源欄位")
            property_definitions = {}
            if isinstance(raw_properties, dict):
                for name, definition in raw_properties.items():
                    if isinstance(definition, dict):
                        property_type = definition.get("type", "string")
                        if property_type not in {"string", "number", "boolean"}:
                            raise ValueError(f"{table}.{name} 的欄位型別不支援")
                    else:
                        property_type = "string"
                    property_definitions[str(name)] = property_type
            mappings.append({"entity": entity, "label": str(item.get("label") or entity), "description": str(item.get("description") or "")[:1200], "source": {"node_label": str(item.get("node_label") or entity)},
                "display_property": item.get("display_property"),
                "ingestion": {"source_type": source["source_type"], "source_table": table, "primary_key": primary_key, "source_ref": source_ref},
                "properties": {name: {"column": column, "type": property_definitions.get(name, "string")} for name, column in property_pairs}, "relations": {}})
        entity_names = {mapping["entity"] for mapping in mappings}
        if len(entity_names) != len(mappings):
            raise ValueError("批次內資料類型名稱不可重複")
        columns_by_entity = {mapping["entity"]: context["columns"] for mapping, context in zip(mappings, contexts)}
        for item, mapping, context in zip(body.tables, mappings, contexts):
            raw_relations = item.get("relations") or []
            for relation in raw_relations:
                name = str(relation.get("name") or "").strip()
                foreign_key = str(relation.get("foreign_key") or "").strip()
                target_entity = str(relation.get("target_entity") or "").strip()
                target_key = str(relation.get("target_key") or "").strip()
                if not name or foreign_key not in context["columns"] or target_entity not in entity_names or target_key not in columns_by_entity.get(target_entity, set()):
                    raise ValueError(f"{mapping['entity']} 的關係設定不完整或來源欄位不存在")
                mapping["relations"][name] = {"label": str(relation.get("label") or name), "relationship_type": str(relation.get("relationship_type") or name.upper()),
                    "ingestion": {"foreign_key": foreign_key, "target_key": target_key}, "target": {"entity": target_entity}, "display": {"property": relation.get("display_property") or ""}}
        package = {"format": "sogavkg-resource", "format_version": 1, "sources": sources, "mappings": mappings,
                   "files": list(copied.values()), "review_status": "draft"}
        saved = state.save_reusable_resource({"id": resource_id, "name": body.name.strip(), "description": body.description,
            "owner_user_id": user["id"], "visibility_scope": body.visibility_scope, "visibility_project_id": None,
            "source_project_id": None, "package": package})
        return _public_resource(saved, user)
    except PermissionError as error:
        shutil.rmtree(RESOURCE_FILES_ROOT / resource_id, ignore_errors=True)
        raise HTTPException(403, str(error)) from error
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        shutil.rmtree(RESOURCE_FILES_ROOT / resource_id, ignore_errors=True)
        raise HTTPException(400, f"無法保存通用資源：{error}") from error


@router.get("")
def list_resources(request: Request):
    user = _user(request)
    projects = [item["id"] for item in state.list_user_projects(user["id"])]
    resources = state.list_reusable_resources(user["id"], is_admin=user.get("role") == "admin", accessible_project_ids=projects)
    return {"resources": [_public_resource(item, user) for item in resources]}


@router.get("/catalog")
def list_resource_catalog(request: Request):
    """List reusable packages and live Mapping entities from accessible projects."""
    user = _user(request)
    projects = state.list_projects() if user.get("role") == "admin" else state.list_user_projects(user["id"])
    catalog = []
    for project in projects:
        mappings = MappingService(PROJECT_MAPPING_ROOT / project["id"] / "mappings").list_mappings()
        if mappings:
            catalog.append({"id": f"project:{project['id']}", "name": project["name"], "source_project_id": project["id"],
                "visibility_scope": "project", "can_delete": False, "package": {"mappings": mappings}})
    accessible_project_ids = [project["id"] for project in projects]
    resources = state.list_reusable_resources(user["id"], is_admin=user.get("role") == "admin", accessible_project_ids=accessible_project_ids)
    catalog.extend(_public_resource(item, user) for item in resources)
    return {"resources": catalog}


@router.post("/from-project")
def save_project_resource(body: SaveProjectPackage, request: Request):
    user = _user(request)
    project = state.get_project(body.project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    if not _can_project(user, body.project_id, "editor"):
        raise HTTPException(403, "需要專案編輯者權限才能保存專案資源")
    if body.visibility_scope == "project":
        scope_project = body.visibility_project_id or body.project_id
        if not state.get_project(scope_project):
            raise HTTPException(404, "可見範圍專案不存在")
        if not _can_project(user, scope_project, "manager"):
            raise HTTPException(403, "需要目標專案管理者權限才能將資源分享至該專案")
    else:
        scope_project = None

    sources = state.list_sources(body.project_id)
    mappings = MappingService(PROJECT_MAPPING_ROOT / body.project_id / "mappings").list_mappings()
    if not mappings:
        raise HTTPException(400, "專案尚無 Mapping 可保存")
    source_by_id = {item["id"]: item for item in sources}
    used_source_ids = {item.get("ingestion", {}).get("source_id") for item in mappings if item.get("ingestion", {}).get("source_id")}
    source_keys: dict[str, str] = {}
    resource_id = str(uuid.uuid4())
    package_sources, copied_files, copied_uploads = [], [], {}
    for source_id, source in source_by_id.items():
        if source_id not in used_source_ids:
            continue
        key = f"source_{len(source_keys) + 1}"
        source_keys[source_id] = key
        config = _safe_config(source.get("config") or {})
        if source["source_type"] == "uploaded_file":
            try:
                original_config = source.get("config") or {}
                upload_id = original_config["upload_id"]
                directory = upload_directory(PROJECT_IMPORT_ROOT, body.project_id, upload_id)
                metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
                if upload_id not in copied_uploads:
                    file_key = f"file_{len(copied_uploads) + 1}{metadata['extension']}"
                    destination = RESOURCE_FILES_ROOT / resource_id / "files"
                    destination.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(directory / "original" / metadata["stored_name"], destination / file_key)
                    copied_uploads[upload_id] = file_key
                    copied_files.append(file_key)
                config = {"resource_file_key": copied_uploads[upload_id], "table_name": original_config.get("table_name")}
            except (KeyError, OSError, ValueError, json.JSONDecodeError) as error:
                shutil.rmtree(RESOURCE_FILES_ROOT / resource_id, ignore_errors=True)
                raise HTTPException(400, f"無法將上傳來源保存至資源庫：{error}") from error
        package_sources.append({"key": key, "name": source["name"], "source_type": source["source_type"], "config": config})

    package_mappings = []
    for mapping in mappings:
        cloned = json.loads(json.dumps(mapping))
        source_id = (cloned.get("ingestion") or {}).get("source_id")
        if source_id:
            if source_id not in source_keys:
                continue
            cloned["ingestion"]["source_ref"] = source_keys[source_id]
            cloned["ingestion"].pop("source_id", None)
        cloned.pop("project_id", None)
        package_mappings.append(cloned)
    if not package_mappings:
        shutil.rmtree(RESOURCE_FILES_ROOT / resource_id, ignore_errors=True)
        raise HTTPException(400, "沒有可打包的 Mapping")
    package = {"format": "sogavkg-resource", "format_version": 1, "sources": package_sources, "mappings": package_mappings, "files": copied_files}
    try:
        saved = state.save_reusable_resource({
            "id": resource_id, "name": body.name.strip(), "description": body.description,
            "owner_user_id": user["id"], "visibility_scope": body.visibility_scope,
            "visibility_project_id": scope_project, "source_project_id": body.project_id,
            "package": package,
        })
    except PermissionError as error:
        shutil.rmtree(RESOURCE_FILES_ROOT / resource_id, ignore_errors=True)
        raise HTTPException(403, str(error)) from error
    return _public_resource(saved, user)


@router.delete("/{resource_id}")
def delete_resource(resource_id: str, request: Request):
    user = _user(request)
    resource = _visible_resource(user, resource_id)
    if resource["owner_user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(403, "只有資源擁有者或管理者可刪除")
    state.delete_reusable_resource(resource_id)
    shutil.rmtree(RESOURCE_FILES_ROOT / resource_id, ignore_errors=True)
    return {"status": "deleted", "id": resource_id}


@router.post("/{resource_id}/apply/{project_id}")
def apply_resource(resource_id: str, project_id: str, request: Request, replace_existing: bool = False):
    user = _user(request)
    resource = _visible_resource(user, resource_id)
    if not state.get_project(project_id):
        raise HTTPException(404, "Project not found")
    if not _can_project(user, project_id, "editor"):
        raise HTTPException(403, "需要專案編輯者權限才能套用資源")
    package = resource["package"]
    target_sources = state.list_sources(project_id)
    by_ref = {item["key"]: item for item in package.get("sources", [])}
    matches = {}
    unbound = []
    for ref, descriptor in by_ref.items():
        config = descriptor.get("config") or {}
        if descriptor.get("source_type") == "uploaded_file" and config.get("resource_file_key"):
            origin_key = f"{resource_id}:{ref}"
            existing_source = next((item for item in target_sources if item.get("config", {}).get("resource_origin_key") == origin_key), None)
            if existing_source:
                matches[ref] = existing_source["id"]
                continue
            try:
                file_path = RESOURCE_FILES_ROOT / resource_id / "files" / Path(config["resource_file_key"]).name
                if not file_path.is_file():
                    raise FileNotFoundError(file_path.name)
                upload_id = str(uuid.uuid4())
                directory = upload_directory(PROJECT_IMPORT_ROOT, project_id, upload_id)
                original = directory / "original"
                original.mkdir(parents=True, exist_ok=False)
                stored_name = f"source{file_path.suffix.lower()}"
                shutil.copy2(file_path, original / stored_name)
                table_name = str(config.get("table_name") or "")
                schema = UploadedTableAdapter.from_upload(directory, stored_name, table_name=table_name or None).inspect_schema()
                if table_name and not any(item["name"] == table_name for item in schema["tables"]):
                    raise ValueError(f"工作表 {table_name} 不存在")
                metadata = {"id": upload_id, "project_id": project_id, "name": descriptor.get("name") or "資源庫資料", "stored_name": stored_name,
                    "extension": file_path.suffix.lower(), "table_name": table_name or None, "size_bytes": file_path.stat().st_size,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "tables": [{"name": item["name"], "row_count": item["row_count"], "columns": [column["name"] for column in item["columns"]], "header_issues": item["header_issues"]} for item in schema["tables"]]}
                (directory / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
                source = state.save_source({"id": str(uuid.uuid4()), "project_id": project_id, "name": f"{metadata['name']} · {table_name or '資料表'}",
                    "source_type": "uploaded_file", "config": {"upload_id": upload_id, "table_name": table_name or None, "resource_origin_key": origin_key}})
                target_sources.append(source)
                matches[ref] = source["id"]
                continue
            except (OSError, ValueError, KeyError) as error:
                unbound.append({"source_ref": ref, "name": descriptor.get("name"), "source_type": descriptor.get("source_type"), "config": config, "error": str(error)})
                continue
        expected = (descriptor.get("source_type"), _safe_config(descriptor.get("config") or {}))
        match = next((item for item in target_sources if (item["source_type"], _safe_config(item.get("config") or {})) == expected), None)
        if match:
            matches[ref] = match["id"]
        else:
            unbound.append({"source_ref": ref, "name": descriptor.get("name"), "source_type": descriptor.get("source_type"), "config": descriptor.get("config")})
    if unbound:
        return {"status": "sources_required", "sources": unbound, "mappings": package.get("mappings", [])}
    existing = MappingService(PROJECT_MAPPING_ROOT / project_id / "mappings")
    current = {item["entity"]: item for item in existing.list_mappings()}
    imported = []
    conflicts = []
    for mapping in package.get("mappings", []):
        cloned = json.loads(json.dumps(mapping))
        cloned["project_id"] = project_id
        ingestion = cloned.setdefault("ingestion", {})
        source_ref = ingestion.pop("source_ref", None)
        if source_ref:
            if source_ref not in matches:
                raise HTTPException(400, f"資源 Mapping「{cloned.get('entity')}」參照了不存在的來源設定")
            ingestion["source_id"] = matches[source_ref]
        entity = cloned.get("entity")
        if entity in current:
            existing_definition = {key: value for key, value in current[entity].items() if key != "project_id"}
            imported_definition = {key: value for key, value in cloned.items() if key != "project_id"}
            if existing_definition != imported_definition:
                conflicts.append(entity)
        current[cloned["entity"]] = cloned
        imported.append(cloned["entity"])
    if conflicts and not replace_existing:
        return {"status": "mapping_conflicts", "project_id": project_id, "entities": imported, "conflicts": conflicts}
    existing.replace_all(list(current.values()))
    return {"status": "applied", "project_id": project_id, "entities": imported}
