"""Project-scoped document processing workflows and reviewed extractions."""

import base64
import json
import os
import re
import sqlite3
import uuid
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

from fastapi import APIRouter, HTTPException
from openai import OpenAI
from pydantic import BaseModel, Field

from app.core.config import DATA_DIR, PROJECT_MAPPING_ROOT, PLATFORM_STATE_DATABASE_URL
from app.repositories.platform_state import PlatformStateRepository
from app.services.managed_tables import document_pipeline_schema, managed_table_store
from app.services.mapping_service import MappingService
from app.semantic.mapper import SemanticMapper
from app.services.runtime_credentials import source_config_with_runtime_password
from app.adapters.source_adapter import create_source_adapter
from app.services.source_resolution import mapping_table
from app.services.source_diagnostics import source_error_http_exception

router = APIRouter(prefix="/builder/projects/{project_id}/pipelines", tags=["Document Pipelines"])
state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_MODEL_CHUNKS = 100
FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


class PipelineRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    definition: dict


class PipelineUploadFile(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=((MAX_FILE_BYTES + 2) // 3) * 4 + 4)


class RunRequest(BaseModel):
    files: list[PipelineUploadFile] = Field(min_length=1, max_length=10)


class ReviewRequest(BaseModel):
    records: list[dict]


def _project(project_id: str):
    if state.get_project(project_id) is None:
        raise HTTPException(404, "Project not found")


def _pipeline(project_id: str, pipeline_id: str):
    result = state.get_document_pipeline(project_id, pipeline_id)
    if result is None:
        raise HTTPException(404, "Pipeline not found")
    return result


def _validate_definition(definition: dict):
    nodes = definition.get("nodes")
    edges = definition.get("edges")
    allowed = {"source", "parse", "chunk", "extract", "align", "review"}
    if not isinstance(nodes, list) or not 3 <= len(nodes) <= 12 or not isinstance(edges, list):
        raise HTTPException(400, "Pipeline needs 3–12 nodes and an edge list")
    ids = [node.get("id") for node in nodes if isinstance(node, dict)]
    if len(ids) != len(nodes) or len(set(ids)) != len(ids) or any(not isinstance(item, str) for item in ids):
        raise HTTPException(400, "Pipeline node IDs must be unique strings")
    if any(node.get("type") not in allowed for node in nodes):
        raise HTTPException(400, "Pipeline contains an unsupported node type")
    by_id = {node["id"]: node for node in nodes}
    node_types = [node["type"] for node in nodes]
    ordered_types = ["source", "parse", "chunk", "extract", "align", "review"]
    if len(nodes) != len(ordered_types) or sorted(node_types) != sorted(ordered_types):
        raise HTTPException(400, "Pipeline must contain one source, parse, chunk, extract, and review step")
    for edge in edges:
        if not isinstance(edge, dict) or edge.get("source") not in by_id or edge.get("target") not in by_id:
            raise HTTPException(400, "Pipeline edges must connect existing nodes")
    required_edges = {(next(node["id"] for node in nodes if node["type"] == left), next(node["id"] for node in nodes if node["type"] == right)) for left, right in zip(ordered_types, ordered_types[1:])}
    if {(edge.get("source"), edge.get("target")) for edge in edges} != required_edges:
        raise HTTPException(400, "The current workflow executes a single ordered path: source → parse → chunk → extract → align → review")
    extract = next(node for node in nodes if node["type"] == "extract")
    config = extract.get("data", {}).get("config", {})
    fields = config.get("fields", [])
    reserved_fields = {"id", "document_name", "source_excerpt", "chunk_index", "linked_target_key", "alignment_status", "alignment_target_value"}
    if not isinstance(fields, list) or not 1 <= len(fields) <= 20 or any(not isinstance(field, str) or not FIELD_NAME.fullmatch(field) or field in reserved_fields for field in fields) or len(set(fields)) != len(fields):
        raise HTTPException(400, "Extraction needs at least one field named with letters, digits, or underscores")
    entity = config.get("entity", "")
    if not isinstance(entity, str) or not FIELD_NAME.fullmatch(entity):
        raise HTTPException(400, "Entity name must use letters, digits, and underscores, starting with a letter")
    align = next(node for node in nodes if node["type"] == "align").get("data", {}).get("config", {})
    if align.get("enabled") and (align.get("source_field") not in fields or not align.get("target_entity") or not align.get("target_field")):
        raise HTTPException(400, "Concept alignment needs an extracted field, a target Entity, and a target field")
    if align.get("enabled") and (not FIELD_NAME.fullmatch(str(align.get("relation_name") or "related_to")) or align.get("normalization", "trim_casefold") not in {"exact", "trim", "trim_casefold"}):
        raise HTTPException(400, "Concept alignment relation name or text normalization is invalid")


def _extract_text(filename: str, content: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in {".txt", ".md", ".csv", ".html", ".htm"}:
        text = content.decode("utf-8-sig", errors="replace")
        if suffix in {".html", ".htm"}:
            text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()
    if suffix == ".docx":
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                xml = ElementTree.fromstring(archive.read("word/document.xml"))
            return "\n".join("".join(node.itertext()) for node in xml.iter() if node.tag.endswith("}p")).strip()
        except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as error:
            raise HTTPException(400, f"Could not parse DOCX file {filename}") from error
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(BytesIO(content))
            return "\n".join(page.extract_text() or "" for page in reader.pages).strip()
        except ImportError as error:
            raise HTTPException(501, "PDF support requires installing pypdf in backend/requirements.txt") from error
        except Exception as error:
            raise HTTPException(400, f"Could not parse PDF file {filename}") from error
    raise HTTPException(400, f"Unsupported file type: {suffix or 'unknown'}")


def _apply_alignment(project_id: str, records: list[dict], alignment: dict) -> dict:
    mapper = SemanticMapper(PROJECT_MAPPING_ROOT / project_id / "mappings", allow_empty=True)
    target_entity = alignment["target_entity"]
    if target_entity not in mapper.mappings:
        raise HTTPException(400, f"Target Entity {target_entity} no longer exists in the project model")
    target_mapping = mapper.get_entity(target_entity)
    target_field = alignment["target_field"]
    target_column = target_mapping.get("properties", {}).get(target_field, {}).get("column") or (target_mapping.get("ingestion", {}).get("primary_key") if target_field == target_mapping.get("ingestion", {}).get("primary_key") else None)
    if not target_column:
        raise HTTPException(400, f"Target field {target_entity}.{target_field} is not mapped to a source column")
    source_id = target_mapping.get("ingestion", {}).get("source_id")
    source = next((item for item in state.list_sources(project_id) if item["id"] == source_id and item["active"]), None)
    if source is None:
        raise HTTPException(400, f"Target Entity {target_entity} has no active source")
    try:
        adapter = create_source_adapter(source["source_type"], source_config_with_runtime_password(source))
        primary_key = target_mapping.get("ingestion", {}).get("primary_key")
        target_columns = {target_column} | ({primary_key} if primary_key else set())
        target_rows = adapter.fetch_rows(mapping_table(target_mapping), columns=target_columns, limit=5000)
        if len(target_rows) == 5000:
            raise HTTPException(413, f"Alignment target {target_entity} reached the 5,000 row matching limit; narrow the target data before aligning")
    except HTTPException:
        raise
    except Exception as error:
        raise source_error_http_exception(source["source_type"], error, prefix=f"讀取關聯目標「{target_entity}」失敗") from error
    normalization = alignment.get("normalization", "trim_casefold")
    if normalization == "trim_casefold":
        normalize = lambda value: str(value).strip().casefold() if value is not None else None
    elif normalization == "trim":
        normalize = lambda value: str(value).strip() if value is not None else None
    else:
        normalize = lambda value: value
    by_value = {}
    for item in target_rows:
        key = normalize(item.get(target_column))
        if key is not None:
            by_value.setdefault(key, []).append(item)
    matched = ambiguous = 0
    source_field = alignment["source_field"]
    for record in records:
        targets = by_value.get(normalize(record.get(source_field)), []) if record.get(source_field) is not None else []
        if len(targets) == 1:
            record["linked_target_key"] = targets[0].get(primary_key) if primary_key else targets[0].get(target_column)
            record["alignment_target_value"] = targets[0].get(target_column)
            record["alignment_status"] = "matched"
            matched += 1
        else:
            record["linked_target_key"] = None
            record["alignment_target_value"] = None
            record["alignment_status"] = "ambiguous" if targets else "unmatched"
            ambiguous += int(bool(targets))
    return {**alignment, "target_column": target_column, "target_key": primary_key or target_column, "relation_name": alignment.get("relation_name") or "related_to", "normalization": normalization, "matched": matched, "unmatched": len(records) - matched - ambiguous, "ambiguous": ambiguous}


def _run_extract(project_id: str, pipeline: dict, files: list[dict]) -> dict:
    nodes = pipeline["definition"]["nodes"]
    extract_node = next(node for node in nodes if node["type"] == "extract")
    chunk_node = next(node for node in nodes if node["type"] == "chunk")
    config = extract_node.get("data", {}).get("config", {})
    chunk_size = max(500, min(8000, int(chunk_node.get("data", {}).get("config", {}).get("chunk_size", 2400))))
    fields = config["fields"]
    model = os.environ.get("MY_MODEL_NAME")
    base_url = os.environ.get("MY_MODEL_BASE_URL")
    if not model or not base_url:
        raise HTTPException(503, "Configure MY_MODEL_NAME and MY_MODEL_BASE_URL before running document extraction")
    client = OpenAI(base_url=base_url, api_key=os.environ.get("MY_MODEL_API_KEY", "not-needed"))
    candidates = []
    file_results = []
    model_chunks = 0
    for file in files:
        filename = Path(str(file.get("name", "document"))).name[:200]
        try:
            content = base64.b64decode(file.get("content_base64", ""), validate=True)
        except (ValueError, TypeError) as error:
            raise HTTPException(400, f"Invalid file encoding for {filename}") from error
        if not content or len(content) > MAX_FILE_BYTES:
            raise HTTPException(413, f"File {filename} must be between 1 byte and 8 MB")
        text = _extract_text(filename, content)
        if not text:
            file_results.append({"name": filename, "chunks": 0, "records": 0, "warning": "No readable text was found"})
            continue
        if len(candidates) >= 500:
            file_results.append({"name": filename, "chunks": 0, "records": 0, "warning": "The 500 candidate record limit was reached"})
            continue
        chunks = [text[index:index + chunk_size] for index in range(0, min(len(text), 200_000), chunk_size)]
        model_chunks += len(chunks)
        if model_chunks > MAX_MODEL_CHUNKS:
            raise HTTPException(413, f"This run exceeds the {MAX_MODEL_CHUNKS} text-chunk extraction limit; reduce the files or increase chunk size")
        before = len(candidates)
        processed_chunks = 0
        for index, chunk in enumerate(chunks):
            if len(candidates) >= 500:
                break
            processed_chunks += 1
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": f"Extract only facts explicitly stated in the supplied source. Return a JSON object with an array property named records. Each record must contain only these fields: {json.dumps(fields)}. Do not infer missing values; use null. Include no prose."},
                    {"role": "user", "content": f"Document: {filename}\nChunk {index + 1}/{len(chunks)}\n\n{chunk}"},
                ], response_format={"type": "json_object"},
            )
            try:
                payload = json.loads(response.choices[0].message.content or "{}")
                if not isinstance(payload, dict):
                    raise ValueError("response must be an object")
                records = payload.get("records", [])
                if not isinstance(records, list):
                    raise ValueError("records must be an array")
            except (ValueError, TypeError, json.JSONDecodeError) as error:
                raise HTTPException(502, f"Extraction model returned invalid JSON for {filename}, chunk {index + 1}") from error
            for item in records[:100]:
                if isinstance(item, dict):
                    row = {field: item.get(field) for field in fields}
                    row.update({"document_name": filename, "chunk_index": index + 1, "source_excerpt": chunk[:1200], "approved": False})
                    candidates.append(row)
        file_results.append({"name": filename, "chunks": processed_chunks, "records": len(candidates) - before})
    output = {"records": candidates[:500], "files": file_results, "field_names": fields, "entity": config["entity"]}
    align_node = next(node for node in nodes if node["type"] == "align")
    align = align_node.get("data", {}).get("config", {})
    if align.get("enabled"):
        output["alignment"] = _apply_alignment(project_id, output["records"], {key: align.get(key) for key in ("target_entity", "target_field", "source_field", "relation_name", "normalization")})
    else:
        for record in output["records"]:
            record["linked_target_key"] = None
            record["alignment_target_value"] = None
            record["alignment_status"] = "not_configured"
    return output


@router.get("")
def list_pipelines(project_id: str):
    _project(project_id)
    return {"pipelines": state.list_document_pipelines(project_id)}


@router.post("")
def save_pipeline(project_id: str, request: PipelineRequest):
    _project(project_id)
    _validate_definition(request.definition)
    pipeline_id = request.definition.get("id") or str(uuid.uuid4())
    # The ID names the pipeline's SQLite records file, so keep it a plain token.
    if not isinstance(pipeline_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", pipeline_id):
        raise HTTPException(400, "Pipeline ID may contain only letters, digits, '-' and '_'")
    saved = state.save_document_pipeline({"id": pipeline_id, "project_id": project_id, "name": request.name.strip(), "definition": request.definition})
    if saved is None:
        raise HTTPException(409, "Pipeline ID is already used by another project")
    return saved


@router.get("/{pipeline_id}/runs")
def list_runs(project_id: str, pipeline_id: str):
    _pipeline(project_id, pipeline_id)
    runs = state.list_document_pipeline_runs(project_id, pipeline_id)
    return {"runs": [{"id": run["id"], "status": run["status"], "error": run["error"], "created_at": run["created_at"], "input": run["input"], "record_count": len(run["output"].get("records", [])), "published_entity": run["output"].get("published_entity")} for run in runs]}


@router.get("/{pipeline_id}/runs/{run_id}")
def get_run(project_id: str, pipeline_id: str, run_id: str):
    _pipeline(project_id, pipeline_id)
    run = state.get_document_pipeline_run(project_id, run_id)
    if run is None or run["pipeline_id"] != pipeline_id:
        raise HTTPException(404, "Pipeline run not found")
    return run


@router.post("/{pipeline_id}/run")
def run_pipeline(project_id: str, pipeline_id: str, request: RunRequest):
    pipeline = _pipeline(project_id, pipeline_id)
    _validate_definition(pipeline["definition"])
    encoded_size = sum(len(file.content_base64) for file in request.files)
    if encoded_size > 112 * 1024 * 1024:
        raise HTTPException(413, "Combined document upload exceeds the 80 MB total limit")
    run_id = str(uuid.uuid4())
    state.create_document_pipeline_run({"id": run_id, "project_id": project_id, "pipeline_id": pipeline_id, "status": "running", "input": {"files": [{"name": file.name} for file in request.files]}, "output": {"records": []}})
    try:
        output = _run_extract(project_id, pipeline, [item.model_dump() for item in request.files])
        return state.update_document_pipeline_run(project_id, run_id, status="awaiting_review", output=output)
    except HTTPException as error:
        state.update_document_pipeline_run(project_id, run_id, status="failed", output={"records": []}, error=str(error.detail))
        raise
    except Exception as error:
        state.update_document_pipeline_run(project_id, run_id, status="failed", output={"records": []}, error=str(error))
        raise HTTPException(502, f"Pipeline extraction failed: {error}") from error


@router.post("/{pipeline_id}/runs/{run_id}/review")
def review_run(project_id: str, pipeline_id: str, run_id: str, request: ReviewRequest):
    _pipeline(project_id, pipeline_id)
    run = state.get_document_pipeline_run(project_id, run_id)
    if run is None or run["pipeline_id"] != pipeline_id:
        raise HTTPException(404, "Pipeline run not found")
    if run["status"] not in {"awaiting_review", "reviewed"}:
        raise HTTPException(409, "This run is not available for review")
    allowed = set(run["output"].get("field_names", [])) | {"document_name", "chunk_index", "source_excerpt", "linked_target_key", "alignment_target_value", "alignment_status", "approved"}
    records = []
    for record in request.records[:500]:
        if not isinstance(record, dict) or not allowed >= set(record):
            raise HTTPException(400, "Review record contains an unsupported field")
        records.append({key: record.get(key) for key in allowed})
    output = {**run["output"], "records": records}
    if output.get("alignment"):
        output["alignment"] = _apply_alignment(project_id, records, output["alignment"])
    else:
        for record in records:
            record["linked_target_key"] = None
            record["alignment_target_value"] = None
            record["alignment_status"] = "not_configured"
    return state.update_document_pipeline_run(project_id, run_id, status="reviewed", output=output)


@router.post("/{pipeline_id}/runs/{run_id}/publish")
def publish_run(project_id: str, pipeline_id: str, run_id: str):
    pipeline = _pipeline(project_id, pipeline_id)
    run = state.get_document_pipeline_run(project_id, run_id)
    if run is None or run["pipeline_id"] != pipeline_id:
        raise HTTPException(404, "Pipeline run not found")
    approved = [item for item in run["output"].get("records", []) if item.get("approved")]
    if not approved or run["status"] != "reviewed":
        raise HTTPException(409, "Approve at least one reviewed record before publishing")
    entity = run["output"].get("entity", "")
    mappings = MappingService(PROJECT_MAPPING_ROOT / project_id / "mappings")
    generated_id = f"document-{pipeline_id}"
    existing = mappings.get_mapping(entity)
    existing_for_pipeline = next((item for item in mappings.list_mappings() if item.get("ingestion", {}).get("source_id") == generated_id), None)
    if existing and (existing_for_pipeline is None or existing["entity"] != existing_for_pipeline["entity"]):
        raise HTTPException(409, f"Entity {entity} already exists; choose a unique name in the pipeline")
    if existing_for_pipeline and existing_for_pipeline["entity"] != entity:
        raise HTTPException(409, "This pipeline already published a different Entity name; create a new pipeline to change it")
    fields = run["output"]["field_names"]
    if existing_for_pipeline:
        existing_fields = [name for name in existing_for_pipeline.get("properties", {}) if name not in {"document_name", "source_excerpt", "chunk_index", "linked_target_key", "alignment_status"}]
        if existing_fields != fields:
            raise HTTPException(409, "This pipeline has already published a different field set; keep the published fields or create a new pipeline")
        existing_relations = existing_for_pipeline.get("relations", {})
        alignment = run["output"].get("alignment")
        if bool(existing_relations) != bool(alignment):
            raise HTTPException(409, "This pipeline must keep its concept-alignment setting consistent with its first published run")
        if alignment:
            current = existing_relations.get(alignment["relation_name"])
            if not current or current.get("target", {}).get("entity") != alignment["target_entity"] or current.get("ingestion", {}).get("target_key") != alignment["target_key"]:
                raise HTTPException(409, "This pipeline has already published a different concept relation")
            saved_alignment = existing_for_pipeline.get("source", {}).get("alignment")
            expected_alignment = {key: alignment[key] for key in ("source_field", "target_entity", "target_field", "relation_name", "normalization")}
            if saved_alignment != expected_alignment:
                raise HTTPException(409, "This pipeline has already published a different concept-alignment definition")
    table = "document_records"
    columns = ["document_name", "chunk_index", "source_excerpt", "linked_target_key", "alignment_status", *fields]
    rows = [
        [item.get("document_name"), item.get("chunk_index"), item.get("source_excerpt"), item.get("linked_target_key"), item.get("alignment_status"), *(None if item.get(field) is None else json.dumps(item.get(field), ensure_ascii=False) if isinstance(item.get(field), (dict, list)) else str(item.get(field)) for field in fields)]
        for item in approved
    ]
    store = managed_table_store(state.database.url)
    if store is not None:
        # PostgreSQL platform: the records table lives in the platform database.
        schema = document_pipeline_schema(project_id, pipeline_id)
        store.create_table(
            schema=schema, project_id=project_id, kind="document_pipeline", owner_id=pipeline_id, table=table,
            columns=[("id", "INTEGER"), ("document_name", "TEXT"), ("chunk_index", "INTEGER"), ("source_excerpt", "TEXT"),
                     ("linked_target_key", "TEXT"), ("alignment_status", "TEXT"), *((name, "TEXT") for name in fields)],
            primary_key="id", identity_column="id", rows=rows, if_not_exists=True,
        )
        source_config = {"managed_schema": schema, "managed_table": table}
    else:
        database = DATA_DIR / "document_pipelines" / project_id / f"{pipeline_id}.sqlite3"
        database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as connection:
            connection.execute(f'CREATE TABLE IF NOT EXISTS "{table}" (id INTEGER PRIMARY KEY, document_name TEXT, chunk_index INTEGER, source_excerpt TEXT, linked_target_key, alignment_status TEXT, {", ".join(chr(34) + name + chr(34) + " TEXT" for name in fields)})')
            connection.executemany(f'INSERT INTO "{table}" ({", ".join(chr(34) + name + chr(34) for name in columns)}) VALUES ({", ".join("?" for _ in columns)})', rows)
        source_config = {"path": str(database)}
    source_name = f"文件抽取：{pipeline['name']}"
    state.save_source({"id": generated_id, "project_id": project_id, "name": source_name, "source_type": "sqlite", "config": source_config})
    properties = {field: {"column": field, "searchable": True} for field in fields}
    properties.update({"document_name": {"column": "document_name", "searchable": True}, "source_excerpt": {"column": "source_excerpt", "searchable": True}, "chunk_index": {"column": "chunk_index"}, "alignment_status": {"column": "alignment_status"}, "linked_target_key": {"column": "linked_target_key"}})
    relations = {}
    if run["output"].get("alignment"):
        alignment = run["output"]["alignment"]
        relation_name = alignment["relation_name"]
        if not FIELD_NAME.fullmatch(relation_name):
            raise HTTPException(400, "Alignment relation name must use letters, digits, and underscores")
        relations[relation_name] = {"label": f"關聯至 {alignment['target_entity']}", "target": {"entity": alignment["target_entity"]}, "ingestion": {"foreign_key": "linked_target_key", "target_key": alignment["target_key"]}, "display": {"property": alignment["target_field"]}}
    alignment = run["output"].get("alignment")
    source_metadata = {"type": "document_pipeline", "name": pipeline["name"], **({"alignment": {key: alignment[key] for key in ("source_field", "target_entity", "target_field", "relation_name", "normalization")}} if alignment else {})}
    mapping = {"entity": entity, "label": entity, "source": source_metadata, "ingestion": {"source_id": generated_id, "source_table": table, "primary_key": "id"}, "properties": properties, "relations": relations}
    if not existing_for_pipeline:
        mappings.save_mapping(mapping)
    state.update_document_pipeline_run(project_id, run_id, status="published", output={**run["output"], "published_entity": entity, "published_source": source_name, "published_records": len(approved)})
    return {"status": "published", "entity": entity, "source": source_name, "records": len(approved)}
