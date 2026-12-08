"""Materialize a confirmed import as a project-owned table (SQLite file or PostgreSQL schema)."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.adapters.source_adapter import quote_identifier
from app.services.uploaded_table_adapter import upload_directory


def _canonical(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return str(value).strip()


def _prefix(entity: str) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "_", entity.strip()).strip("_").lower()
    return value or "record"


def _sqlite_value(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, (str, int, float, bytes)):
        return value
    return str(value)


def _field_type(values: list[Any]) -> str:
    non_null = [value for value in values if value is not None]
    if non_null and all(isinstance(value, bool) or isinstance(value, int) for value in non_null):
        return "INTEGER"
    if non_null and all(isinstance(value, (bool, int, float)) for value in non_null):
        return "REAL"
    return "TEXT"


def apply_transformations(rows: list[dict[str, Any]], transformations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for source in rows:
        row = dict(source)
        for item in transformations:
            column, operation = item["column"], item["operation"]
            if column not in row:
                raise ValueError(f"Unknown source column: {column!r}")
            value = row[column]
            if operation == "trim_whitespace" and isinstance(value, str):
                row[column] = value.strip()
            elif operation == "blank_to_null" and isinstance(value, str) and not value.strip():
                row[column] = None
        result.append(row)
    return result


def validate_identity(rows: list[dict[str, Any]], identity_columns: list[str]) -> None:
    if not identity_columns:
        raise ValueError("請選擇至少一個穩定識別欄位，或選擇固定快照模式")
    seen: set[tuple[str, ...]] = set()
    for index, row in enumerate(rows, start=1):
        values = tuple(_canonical(row.get(column)) for column in identity_columns)
        if any(not value for value in values):
            raise ValueError(f"識別欄位在第 {index} 筆資料有空值")
        if values in seen:
            raise ValueError(f"識別欄位在第 {index} 筆資料重複；請改選欄位或使用固定快照")
        seen.add(values)


def create_prepared_dataset(
    root: Path,
    project_id: str,
    dataset_id: str,
    *,
    entity: str,
    table: str,
    rows: list[dict[str, Any]],
    source: dict[str, Any],
    transformations: list[dict[str, Any]],
    key_strategy: str,
    identity_columns: list[str] | None = None,
    source_columns: list[str] | None = None,
    generated_key: str = "platform_id",
    store: Any = None,
) -> dict[str, Any]:
    """Write the dataset as one table: a SQLite file, or a PostgreSQL schema when ``store`` is given."""
    if key_strategy not in {"source", "composite", "snapshot"}:
        raise ValueError("Unsupported primary-key strategy")
    identity_columns = identity_columns or []
    transformed = apply_transformations(rows, transformations)
    if key_strategy in {"source", "composite"}:
        validate_identity(transformed, identity_columns)
    columns = list(source_columns) if source_columns is not None else list(dict.fromkeys(column for row in transformed for column in row))
    if generated_key in columns:
        raise ValueError(f"The source already contains reserved column {generated_key!r}")
    prefix = _prefix(entity)
    scope = source.get("source_id") or source.get("name") or source.get("upload_id") or table
    ids = []
    for index, row in enumerate(transformed):
        if key_strategy in {"source", "composite"}:
            identity = json.dumps([_canonical(row.get(column)) for column in identity_columns], ensure_ascii=False, separators=(",", ":"))
            value = uuid.uuid5(uuid.NAMESPACE_URL, f"sogavkg:{project_id}:{scope}:{table}:{entity}:{identity}").hex
        else:
            value = uuid.uuid4().hex
        ids.append(f"{prefix}_{value}")
    if len(set(ids)) != len(ids):
        raise ValueError("Generated platform ID collision; please retry")

    directory = upload_directory(root, project_id, dataset_id).parent / "prepared_datasets" / dataset_id
    directory.mkdir(parents=True, exist_ok=False)
    storage: dict[str, Any]
    column_types = [(column, _field_type([row.get(column) for row in transformed])) for column in columns]
    values = ([platform_id, *[_sqlite_value(row.get(column)) for column in columns]] for platform_id, row in zip(ids, transformed))
    if store is not None:
        from app.services.managed_tables import prepared_dataset_schema
        schema = prepared_dataset_schema(dataset_id)
        try:
            store.create_table(schema=schema, project_id=project_id, kind="prepared_dataset", owner_id=dataset_id,
                               table=table, columns=[(generated_key, "TEXT"), *column_types],
                               primary_key=generated_key, rows=values)
        except Exception:
            directory.rmdir()
            raise
        storage = {"storage": "postgresql", "schema": schema}
    else:
        db_path = directory / "dataset.sqlite"
        with sqlite3.connect(db_path) as connection:
            definitions = [f"{quote_identifier(generated_key)} TEXT PRIMARY KEY"]
            definitions.extend(f"{quote_identifier(column)} {kind}" for column, kind in column_types)
            connection.execute(f"CREATE TABLE {quote_identifier(table)} ({', '.join(definitions)})")
            insert_columns = [generated_key, *columns]
            placeholders = ", ".join("?" for _ in insert_columns)
            sql = f"INSERT INTO {quote_identifier(table)} ({', '.join(quote_identifier(column) for column in insert_columns)}) VALUES ({placeholders})"
            connection.executemany(sql, values)
        storage = {"storage": "sqlite", "database": db_path.name}

    mode = "manual_sync" if key_strategy in {"source", "composite"} else "snapshot"
    metadata = {
        "id": dataset_id, "project_id": project_id, "entity": entity, "table": table,
        "source": source, "row_count": len(transformed), "columns": [generated_key, *columns],
        "primary_key": generated_key, "key_strategy": key_strategy,
        "identity_columns": identity_columns, "transformations": transformations,
        "sync_policy": mode, "created_at": datetime.now(timezone.utc).isoformat(),
        **storage, "platform_id_samples": ids[:5],
    }
    (directory / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, default=str), encoding="utf-8")
    return metadata


def prepared_dataset_directory(root: Path, project_id: str, dataset_id: str) -> Path:
    safe = upload_directory(root, project_id, dataset_id)
    return safe.parent / "prepared_datasets" / safe.name

