"""Persistent metadata for the platform itself, not for ingested data."""

import json
import sqlite3
import uuid
from decimal import Decimal
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _json_default(value: Any) -> str:
    """Preserve non-JSON database scalars safely in platform metadata."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, Path)):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _json_dumps(value: Any) -> str:
    return json.dumps(value, default=_json_default)


class PlatformStateRepository:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connection(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS source_profiles (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    active INTEGER NOT NULL DEFAULT 1,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ingestion_jobs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    status TEXT NOT NULL,
                    logs_json TEXT NOT NULL,
                    error TEXT,
                    source_id TEXT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT
                    , result_json TEXT
                    , mapping_version_id TEXT
                );
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT,
                    owner_user_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_members (
                    project_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'member',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS api_keys (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    token_prefix TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT,
                    last_used_at TEXT
                );
                CREATE TABLE IF NOT EXISTS api_key_rate_limits (
                    api_key_id TEXT NOT NULL,
                    minute_bucket INTEGER NOT NULL,
                    request_count INTEGER NOT NULL,
                    PRIMARY KEY(api_key_id, minute_bucket)
                );
                CREATE TABLE IF NOT EXISTS mapping_versions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    mappings_json TEXT NOT NULL,
                    entity_alignments_json TEXT NOT NULL DEFAULT '[]',
                    relation_rules_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    UNIQUE(project_id, version)
                );
                CREATE TABLE IF NOT EXISTS entity_alignments (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    source_entity TEXT NOT NULL,
                    target_entity TEXT NOT NULL,
                    source_column TEXT NOT NULL,
                    target_column TEXT NOT NULL,
                    relation_type TEXT NOT NULL,
                    label TEXT NOT NULL,
                    normalization_rule TEXT NOT NULL DEFAULT 'exact',
                    created_at TEXT NOT NULL,
                    UNIQUE(project_id, source_entity, target_entity)
                );
                CREATE TABLE IF NOT EXISTS entity_alignment_audit_events (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    alignment_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    alignment_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS relation_rules (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    source_entity TEXT NOT NULL,
                    relation_name TEXT NOT NULL,
                    target_entity TEXT NOT NULL,
                    source_column TEXT NOT NULL,
                    target_column TEXT NOT NULL,
                    display_property TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, source_entity, relation_name)
                );
                CREATE TABLE IF NOT EXISTS query_audit_events (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    query_kind TEXT NOT NULL,
                    mapping_version_id TEXT,
                    sources_json TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    result_count INTEGER,
                    duration_ms INTEGER NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS graph_edit_audit_events (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    entity TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    changed_fields_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS document_pipelines (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    definition_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS document_pipeline_runs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    pipeline_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._add_column_if_missing(connection, "source_profiles", "project_id", "TEXT")
            self._add_column_if_missing(connection, "source_profiles", "active", "INTEGER NOT NULL DEFAULT 1")
            self._add_column_if_missing(connection, "ingestion_jobs", "project_id", "TEXT")
            self._add_column_if_missing(connection, "ingestion_jobs", "result_json", "TEXT")
            self._add_column_if_missing(connection, "ingestion_jobs", "mapping_version_id", "TEXT")
            self._add_column_if_missing(connection, "mapping_versions", "entity_alignments_json", "TEXT NOT NULL DEFAULT '[]'")
            self._add_column_if_missing(connection, "mapping_versions", "relation_rules_json", "TEXT NOT NULL DEFAULT '[]'")
            self._add_column_if_missing(connection, "entity_alignments", "normalization_rule", "TEXT NOT NULL DEFAULT 'exact'")
            self._add_column_if_missing(connection, "projects", "owner_user_id", "TEXT")

    def create_user(self, user: dict[str, Any]) -> dict[str, Any] | None:
        with self._connection() as connection:
            try:
                connection.execute("INSERT INTO users (id,email,display_name,password_hash,role,active,created_at) VALUES (?,?,?,?,?,?,?)", (user["id"], user["email"], user["display_name"], user["password_hash"], user.get("role", "user"), 1, user["created_at"]))
            except sqlite3.IntegrityError:
                return None
        return self.get_user_by_id(user["id"])

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone()
        return dict(row) if row else None

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

    def list_users(self) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT id,email,display_name,role,active,created_at FROM users ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    def active_admin_count(self) -> int:
        with self._connection() as connection:
            return connection.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]

    def update_user(self, user_id: str, *, active: bool | None = None, role: str | None = None) -> dict[str, Any] | None:
        with self._connection() as connection:
            if active is not None:
                connection.execute("UPDATE users SET active=? WHERE id=?", (int(active), user_id))
                if not active:
                    connection.execute("DELETE FROM user_sessions WHERE user_id=?", (user_id,))
            if role is not None:
                connection.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
        return self.get_user_by_id(user_id)

    def reset_user_password(self, user_id: str, password_hash: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, user_id))
            connection.execute("DELETE FROM user_sessions WHERE user_id=?", (user_id,))
        return cursor.rowcount > 0

    def create_session(self, token_hash: str, user_id: str, expires_at: str, created_at: str) -> None:
        with self._connection() as connection:
            connection.execute("INSERT INTO user_sessions VALUES (?,?,?,?)", (token_hash, user_id, expires_at, created_at))

    def get_session_user(self, token_hash: str, now: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT users.* FROM user_sessions JOIN users ON users.id=user_sessions.user_id WHERE token_hash=? AND expires_at>? AND users.active=1", (token_hash, now)).fetchone()
        return dict(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM user_sessions WHERE token_hash=?", (token_hash,))

    def project_access(self, project_id: str, user_id: str) -> bool:
        with self._connection() as connection:
            row = connection.execute("SELECT 1 FROM projects LEFT JOIN project_members ON project_members.project_id=projects.id WHERE projects.id=? AND (projects.owner_user_id=? OR project_members.user_id=?)", (project_id, user_id, user_id)).fetchone()
        return row is not None

    def create_api_key(self, key: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO api_keys (id,token_hash,token_prefix,user_id,project_id,name,scopes_json,created_at,expires_at,revoked_at,last_used_at) VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
                (key["id"], key["token_hash"], key["token_prefix"], key["user_id"], key["project_id"], key["name"], json.dumps(key["scopes"]), key["created_at"], key["expires_at"], None),
            )

    def get_api_key_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM api_keys WHERE token_hash=?", (token_hash,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["scopes"] = json.loads(item.pop("scopes_json"))
        return item

    def list_api_keys(self, project_id: str, user_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT id,token_prefix,user_id,project_id,name,scopes_json,created_at,expires_at,revoked_at,last_used_at FROM api_keys WHERE project_id=? AND user_id=? ORDER BY created_at DESC", (project_id, user_id)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["scopes"] = json.loads(item.pop("scopes_json"))
            result.append(item)
        return result

    def revoke_api_key(self, key_id: str, project_id: str, user_id: str, revoked_at: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("UPDATE api_keys SET revoked_at=? WHERE id=? AND project_id=? AND user_id=? AND revoked_at IS NULL", (revoked_at, key_id, project_id, user_id))
        return cursor.rowcount > 0

    def touch_api_key(self, key_id: str, used_at: str) -> None:
        with self._connection() as connection:
            connection.execute("UPDATE api_keys SET last_used_at=? WHERE id=? AND revoked_at IS NULL", (used_at, key_id))

    def consume_api_key_request(self, key_id: str, minute_bucket: int, limit: int = 30) -> bool:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO api_key_rate_limits(api_key_id,minute_bucket,request_count) VALUES (?,?,1) "
                "ON CONFLICT(api_key_id,minute_bucket) DO UPDATE SET request_count=request_count+1",
                (key_id, minute_bucket),
            )
            row = connection.execute("SELECT request_count FROM api_key_rate_limits WHERE api_key_id=? AND minute_bucket=?", (key_id, minute_bucket)).fetchone()
            connection.execute("DELETE FROM api_key_rate_limits WHERE minute_bucket < ?", (minute_bucket - 120,))
        return bool(row and row["request_count"] <= limit)

    def add_project_member(self, project_id: str, user_id: str, role: str = "member") -> None:
        with self._connection() as connection:
            connection.execute("INSERT INTO project_members(project_id,user_id,role,created_at) VALUES (?,?,?,?) ON CONFLICT(project_id,user_id) DO UPDATE SET role=excluded.role", (project_id, user_id, role, datetime.now(timezone.utc).isoformat()))

    def list_user_projects(self, user_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT DISTINCT projects.* FROM projects LEFT JOIN project_members ON project_members.project_id=projects.id WHERE projects.owner_user_id=? OR project_members.user_id=? ORDER BY projects.updated_at DESC", (user_id, user_id)).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _add_column_if_missing(connection, table: str, column: str, definition: str):
        columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
        if column not in columns:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def create_project(self, project: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute("INSERT INTO projects (id,name,description,owner_user_id,created_at,updated_at) VALUES (?,?,?,?,?,?)", (project["id"], project["name"], project.get("description"), project.get("owner_user_id"), now, now))
        return self.get_project(project["id"])

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
        return [dict(row) for row in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row) if row else None

    def create_mapping_version(self, project_id: str, mappings: list[dict[str, Any]], entity_alignments: list[dict[str, Any]] | None = None, relation_rules: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            version = connection.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM mapping_versions WHERE project_id = ?", (project_id,)).fetchone()[0]
            version_id = f"{project_id}:v{version}"
            connection.execute("INSERT INTO mapping_versions (id, project_id, version, mappings_json, entity_alignments_json, relation_rules_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (version_id, project_id, version, _json_dumps(mappings), _json_dumps(entity_alignments or []), _json_dumps(relation_rules or []), now))
        return {"id": version_id, "version": version, "created_at": now}

    def latest_mapping_version(self, project_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT id, version, created_at FROM mapping_versions WHERE project_id = ? ORDER BY version DESC LIMIT 1", (project_id,)).fetchone()
        return dict(row) if row else None

    def list_mapping_versions(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT id, version, created_at FROM mapping_versions WHERE project_id = ? ORDER BY version DESC", (project_id,)).fetchall()
        return [dict(row) for row in rows]

    def get_mapping_version(self, project_id: str, version: int) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM mapping_versions WHERE project_id = ? AND version = ?", (project_id, version)).fetchone()
        if not row:
            return None
        return {"id": row["id"], "version": row["version"], "created_at": row["created_at"], "mappings": json.loads(row["mappings_json"]), "entity_alignments": json.loads(row["entity_alignments_json"] or "[]"), "relation_rules": json.loads(row["relation_rules_json"] or "[]")}

    def list_relation_rules(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM relation_rules WHERE project_id = ? ORDER BY source_entity, relation_name", (project_id,)).fetchall()
        return [dict(row) for row in rows]

    def save_relation_rule(self, rule: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO relation_rules (id, project_id, source_entity, relation_name, target_entity, source_column, target_column, display_property, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, source_entity, relation_name) DO UPDATE SET
                  target_entity=excluded.target_entity, source_column=excluded.source_column, target_column=excluded.target_column,
                  display_property=excluded.display_property, updated_at=excluded.updated_at""",
                (rule["id"], rule["project_id"], rule["source_entity"], rule["relation_name"], rule["target_entity"], rule["source_column"], rule["target_column"], rule.get("display_property"), now, now),
            )
            row = connection.execute("SELECT * FROM relation_rules WHERE project_id = ? AND source_entity = ? AND relation_name = ?", (rule["project_id"], rule["source_entity"], rule["relation_name"])).fetchone()
        return dict(row)

    def delete_relation_rule(self, project_id: str, rule_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM relation_rules WHERE project_id = ? AND id = ?", (project_id, rule_id))
        return cursor.rowcount > 0

    def list_entity_alignments(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM entity_alignments WHERE project_id = ? ORDER BY created_at", (project_id,)).fetchall()
        return [dict(row) for row in rows]

    def replace_entity_alignments(self, project_id: str, alignments: list[dict[str, Any]]) -> None:
        """Restore concept definitions together in one metadata transaction."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            existing = connection.execute("SELECT * FROM entity_alignments WHERE project_id = ?", (project_id,)).fetchall()
            connection.execute("DELETE FROM entity_alignments WHERE project_id = ?", (project_id,))
            for item in existing:
                self._record_entity_alignment_audit(connection, dict(item), "deleted")
            for item in alignments:
                saved = {
                    "id": str(uuid.uuid4()), "project_id": project_id,
                    "source_entity": item["source_entity"], "target_entity": item["target_entity"],
                    "source_column": item["source_column"], "target_column": item["target_column"],
                    "relation_type": item.get("relation_type", "CONCEPT_EQUIVALENT_TO"),
                    "label": item.get("label", "同一概念"), "normalization_rule": item.get("normalization_rule", "exact"),
                    "created_at": now,
                }
                connection.execute(
                    "INSERT INTO entity_alignments (id, project_id, source_entity, target_entity, source_column, target_column, relation_type, label, normalization_rule, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    tuple(saved.values()),
                )
                self._record_entity_alignment_audit(connection, saved, "created")

    def save_entity_alignment(self, alignment: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            existing = connection.execute("SELECT * FROM entity_alignments WHERE project_id = ? AND source_entity = ? AND target_entity = ?", (alignment["project_id"], alignment["source_entity"], alignment["target_entity"])).fetchone()
            connection.execute(
                """INSERT INTO entity_alignments
                (id, project_id, source_entity, target_entity, source_column, target_column, relation_type, label, normalization_rule, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, source_entity, target_entity) DO UPDATE SET
                    source_column = excluded.source_column, target_column = excluded.target_column,
                    relation_type = excluded.relation_type, label = excluded.label, normalization_rule = excluded.normalization_rule""",
                (alignment["id"], alignment["project_id"], alignment["source_entity"], alignment["target_entity"],
                 alignment["source_column"], alignment["target_column"], alignment.get("relation_type", "CONCEPT_EQUIVALENT_TO"),
                 alignment.get("label", "同一概念"), alignment.get("normalization_rule", "exact"), now),
            )
            row = connection.execute("SELECT * FROM entity_alignments WHERE project_id = ? AND source_entity = ? AND target_entity = ?", (alignment["project_id"], alignment["source_entity"], alignment["target_entity"])).fetchone()
            saved = dict(row)
            self._record_entity_alignment_audit(connection, saved, "updated" if existing else "created")
        return saved

    def delete_entity_alignment(self, project_id: str, alignment_id: str) -> bool:
        with self._connection() as connection:
            existing = connection.execute("SELECT * FROM entity_alignments WHERE project_id = ? AND id = ?", (project_id, alignment_id)).fetchone()
            cursor = connection.execute("DELETE FROM entity_alignments WHERE project_id = ? AND id = ?", (project_id, alignment_id))
            if existing:
                self._record_entity_alignment_audit(connection, dict(existing), "deleted")
        return cursor.rowcount > 0

    def list_entity_alignment_audit_events(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM entity_alignment_audit_events WHERE project_id = ? ORDER BY created_at DESC LIMIT ?", (project_id, limit)).fetchall()
        return [{**dict(row), "alignment": json.loads(row["alignment_json"])} for row in rows]

    def record_query_audit_event(self, event: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute("INSERT INTO query_audit_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                str(uuid.uuid4()), event["project_id"], event["query_kind"], event.get("mapping_version_id"),
                _json_dumps(event.get("sources", [])), _json_dumps(event.get("plan", {})), event.get("result_count"),
                event["duration_ms"], event.get("error"), datetime.now(timezone.utc).isoformat(),
            ))

    def list_query_audit_events(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM query_audit_events WHERE project_id = ? ORDER BY created_at DESC LIMIT ?", (project_id, limit)).fetchall()
        return [{**dict(row), "sources": json.loads(row["sources_json"]), "plan": json.loads(row["plan_json"])} for row in rows]

    def record_graph_edit_audit_event(self, project_id: str, entity: str, source_id: Any, changed_fields: list[str]) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO graph_edit_audit_events VALUES (?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), project_id, entity, str(source_id), _json_dumps(sorted(changed_fields)), datetime.now(timezone.utc).isoformat()),
            )

    def save_document_pipeline(self, pipeline: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            existing = connection.execute("SELECT created_at FROM document_pipelines WHERE id = ? AND project_id = ?", (pipeline["id"], pipeline["project_id"])).fetchone()
            created_at = existing["created_at"] if existing else now
            connection.execute(
                """INSERT INTO document_pipelines (id, project_id, name, definition_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET
                name=excluded.name, definition_json=excluded.definition_json, updated_at=excluded.updated_at
                WHERE document_pipelines.project_id = excluded.project_id""",
                (pipeline["id"], pipeline["project_id"], pipeline["name"], _json_dumps(pipeline["definition"]), created_at, now),
            )
        return self.get_document_pipeline(pipeline["project_id"], pipeline["id"])

    def get_document_pipeline(self, project_id: str, pipeline_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM document_pipelines WHERE project_id = ? AND id = ?", (project_id, pipeline_id)).fetchone()
        return {**dict(row), "definition": json.loads(row["definition_json"])} if row else None

    def list_document_pipelines(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM document_pipelines WHERE project_id = ? ORDER BY updated_at DESC", (project_id,)).fetchall()
        return [{**dict(row), "definition": json.loads(row["definition_json"])} for row in rows]

    def delete_document_pipeline(self, project_id: str, pipeline_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM document_pipelines WHERE project_id = ? AND id = ?", (project_id, pipeline_id))
        return cursor.rowcount > 0

    def create_document_pipeline_run(self, run: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO document_pipeline_runs (id, project_id, pipeline_id, status, input_json, output_json, error, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run["id"], run["project_id"], run["pipeline_id"], run["status"], _json_dumps(run.get("input", {})), _json_dumps(run.get("output", {})), run.get("error"), now, now),
            )
        return self.get_document_pipeline_run(run["project_id"], run["id"])

    def update_document_pipeline_run(self, project_id: str, run_id: str, *, status: str, output: dict[str, Any], error: str | None = None) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.execute("UPDATE document_pipeline_runs SET status = ?, output_json = ?, error = ?, updated_at = ? WHERE project_id = ? AND id = ?", (status, _json_dumps(output), error, datetime.now(timezone.utc).isoformat(), project_id, run_id))
        return self.get_document_pipeline_run(project_id, run_id)

    def get_document_pipeline_run(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM document_pipeline_runs WHERE project_id = ? AND id = ?", (project_id, run_id)).fetchone()
        if not row:
            return None
        return {**dict(row), "input": json.loads(row["input_json"]), "output": json.loads(row["output_json"])}

    def list_document_pipeline_runs(self, project_id: str, pipeline_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM document_pipeline_runs WHERE project_id = ? AND pipeline_id = ? ORDER BY created_at DESC LIMIT 50", (project_id, pipeline_id)).fetchall()
        return [{**dict(row), "input": json.loads(row["input_json"]), "output": json.loads(row["output_json"])} for row in rows]

    @staticmethod
    def _record_entity_alignment_audit(connection, alignment: dict[str, Any], action: str) -> None:
        connection.execute("INSERT INTO entity_alignment_audit_events VALUES (?, ?, ?, ?, ?, ?)", (str(uuid.uuid4()), alignment["project_id"], alignment["id"], action, _json_dumps(alignment), datetime.now(timezone.utc).isoformat()))

    def latest_job(self, project_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM ingestion_jobs WHERE project_id = ? ORDER BY started_at DESC LIMIT 1", (project_id,)).fetchone()
        return self.get_job(row["id"]) if row else None

    def list_jobs(self, project_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT id FROM ingestion_jobs WHERE project_id = ? ORDER BY started_at DESC LIMIT ?", (project_id, limit)).fetchall()
        return [self.get_job(row["id"]) for row in rows]

    def list_sources(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._connection() as connection:
            if project_id:
                rows = connection.execute("SELECT * FROM source_profiles WHERE project_id = ? ORDER BY updated_at DESC", (project_id,)).fetchall()
            else:
                rows = connection.execute("SELECT * FROM source_profiles ORDER BY updated_at DESC").fetchall()
        return [self._source_from_row(row) for row in rows]

    def get_source(self, source_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM source_profiles WHERE id = ?", (source_id,)
            ).fetchone()
        return self._source_from_row(row) if row else None

    def save_source(self, source: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO source_profiles (id, project_id, name, source_type, config_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    source_type = excluded.source_type,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (
                    source["id"], source.get("project_id"), source["name"], source["source_type"],
                    _json_dumps(source["config"]), now, now,
                ),
            )
        return self.get_source(source["id"])  # type: ignore[return-value]

    def delete_source(self, source_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM source_profiles WHERE id = ?", (source_id,))
        return cursor.rowcount > 0

    def set_source_active(self, source_id: str, active: bool) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.execute("UPDATE source_profiles SET active = ?, updated_at = ? WHERE id = ?", (int(active), datetime.now(timezone.utc).isoformat(), source_id))
        return self.get_source(source_id)

    def create_job(self, job: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO ingestion_jobs
                (id, project_id, status, logs_json, error, source_id, started_at, finished_at, result_json, mapping_version_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    job["id"], job.get("project_id"), job["status"], _json_dumps(job["logs"]), job["error"],
                    job.get("source_id"), job["started_at"], job["finished_at"], _json_dumps(job.get("result")), job.get("mapping_version_id"),
                ),
            )

    def update_job(self, job: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """UPDATE ingestion_jobs
                SET status = ?, logs_json = ?, error = ?, finished_at = ?, result_json = ?, mapping_version_id = ?
                WHERE id = ?""",
                (job["status"], _json_dumps(job["logs"]), job["error"], job["finished_at"], _json_dumps(job.get("result")), job.get("mapping_version_id"), job["id"]),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM ingestion_jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        return {
            "id": row["id"], "status": row["status"], "logs": json.loads(row["logs_json"]),
            "error": row["error"], "source_id": row["source_id"], "project_id": row["project_id"],
            "started_at": row["started_at"], "finished_at": row["finished_at"], "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "mapping_version_id": row["mapping_version_id"],
        }

    @staticmethod
    def _source_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"], "project_id": row["project_id"], "name": row["name"], "source_type": row["source_type"], "active": bool(row["active"]),
            "config": json.loads(row["config_json"]), "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
