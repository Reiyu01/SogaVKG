"""Persistent metadata for the platform itself, not for ingested data."""

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Iterator
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from app.semantic.model_revision import model_fingerprint


MAPPING_CHECKPOINT_INTERVAL = 32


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

    @staticmethod
    def _sync_legacy_automation_notifications(connection, notification_id: str | None = None):
        condition = "id=?" if notification_id is not None else "1=1"
        params = (notification_id,) if notification_id is not None else ()
        connection.execute("""INSERT INTO notifications
            (id, project_id, source_module, event_type, flow_id, run_id, dedupe_key, title, message,
             source_entity, source_record_id, link, severity, legacy_status, created_at)
            SELECT id, project_id, 'automation', 'flow_reminder', flow_id, run_id, dedupe_key, title, message,
                   source_entity, source_record_id, '/automation?project_id=' || project_id,
                   'info', status, created_at FROM automation_notifications WHERE """ + condition +
                   " ON CONFLICT DO NOTHING", params)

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
                CREATE TABLE IF NOT EXISTS source_credentials (
                    source_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    credential_type TEXT NOT NULL,
                    encrypted_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (source_id, credential_type)
                );
                CREATE TABLE IF NOT EXISTS user_source_profiles (
                    id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_user_source_profiles_owner ON user_source_profiles(owner_user_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS user_source_credentials (
                    source_id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL,
                    credential_type TEXT NOT NULL,
                    encrypted_value TEXT NOT NULL,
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
                CREATE TABLE IF NOT EXISTS auto_build_attempts (
                    project_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    response_json TEXT,
                    http_status INTEGER,
                    PRIMARY KEY (project_id, attempt_id)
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
                CREATE INDEX IF NOT EXISTS idx_user_sessions_expires_at
                    ON user_sessions(expires_at);
                CREATE TABLE IF NOT EXISTS project_members (
                    project_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'member',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS teams (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT,
                    owner_user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS team_members (
                    team_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'member',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(team_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS team_invitations (
                    id TEXT PRIMARY KEY,
                    team_id TEXT NOT NULL,
                    email TEXT NOT NULL COLLATE NOCASE,
                    role TEXT NOT NULL DEFAULT 'member',
                    token_hash TEXT NOT NULL UNIQUE,
                    invited_by_user_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    accepted_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_team_invitations_pending
                    ON team_invitations(team_id, email, status);
                CREATE TABLE IF NOT EXISTS project_team_shares (
                    project_id TEXT NOT NULL,
                    team_id TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'viewer',
                    created_by_user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, team_id)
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
                CREATE TABLE IF NOT EXISTS schema_vectors (
                    project_id TEXT NOT NULL,
                    entity TEXT NOT NULL,
                    model TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    document TEXT NOT NULL,
                    vector_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, entity)
                );
                CREATE INDEX IF NOT EXISTS idx_schema_vectors_project_model
                    ON schema_vectors(project_id, model);
                CREATE TABLE IF NOT EXISTS project_vocabulary_terms (
                    project_id TEXT NOT NULL,
                    term_id TEXT NOT NULL,
                    entity TEXT NOT NULL,
                    entity_label TEXT NOT NULL,
                    property TEXT NOT NULL,
                    property_label TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    source_table TEXT NOT NULL,
                    source_column TEXT NOT NULL,
                    value TEXT NOT NULL,
                    normalized_value TEXT NOT NULL,
                    occurrences INTEGER NOT NULL DEFAULT 1,
                    embedding_model TEXT,
                    fingerprint TEXT NOT NULL,
                    vector_json TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, term_id),
                    UNIQUE(project_id, source_id, entity, property, value)
                );
                CREATE INDEX IF NOT EXISTS idx_project_vocabulary_lookup
                    ON project_vocabulary_terms(project_id, normalized_value);
                CREATE INDEX IF NOT EXISTS idx_project_vocabulary_entity
                    ON project_vocabulary_terms(project_id, entity, property);
                CREATE TABLE IF NOT EXISTS reusable_resources (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT,
                    owner_user_id TEXT NOT NULL,
                    visibility_scope TEXT NOT NULL CHECK(visibility_scope IN ('private','project','organization')),
                    visibility_project_id TEXT,
                    source_project_id TEXT,
                    package_json TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_reusable_resources_scope ON reusable_resources(visibility_scope, visibility_project_id, updated_at DESC);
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
                CREATE TABLE IF NOT EXISTS automation_flows (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    definition_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_flow_runs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    flow_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    trigger_type TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_notifications (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    flow_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    dedupe_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    source_entity TEXT,
                    source_record_id TEXT,
                    status TEXT NOT NULL DEFAULT 'unread',
                    created_at TEXT NOT NULL,
                    UNIQUE(project_id, dedupe_key)
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    source_module TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    flow_id TEXT,
                    run_id TEXT,
                    dedupe_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    source_entity TEXT,
                    source_record_id TEXT,
                    link TEXT,
                    severity TEXT NOT NULL DEFAULT 'info',
                    legacy_status TEXT NOT NULL DEFAULT 'unread',
                    created_at TEXT NOT NULL,
                    UNIQUE(project_id, source_module, dedupe_key)
                );
                CREATE INDEX IF NOT EXISTS idx_notifications_project_created ON notifications(project_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS notification_reads (
                    notification_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    read_at TEXT NOT NULL,
                    PRIMARY KEY(notification_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS automation_google_connections (
                    project_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    account_email TEXT,
                    scopes_json TEXT NOT NULL,
                    refresh_token_encrypted TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS automation_oauth_states (
                    state_hash TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_approvals (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    flow_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    reviewed_by TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_webhook_secrets (
                    flow_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    token_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_change_snapshots (
                    project_id TEXT NOT NULL,
                    flow_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, flow_id, node_id, record_id)
                );
                CREATE TABLE IF NOT EXISTS automation_change_checkpoints (
                    project_id TEXT NOT NULL,
                    flow_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    initialized_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, flow_id, node_id)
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
            self._add_column_if_missing(connection, "mapping_versions", "is_delta", "INTEGER NOT NULL DEFAULT 0")
            self._add_column_if_missing(connection, "mapping_versions", "model_fingerprint", "TEXT")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_source_profiles_project_updated ON source_profiles (project_id, updated_at DESC, id)")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_ingestion_jobs_project_started ON ingestion_jobs (project_id, started_at DESC)")
            self._add_column_if_missing(connection, "project_vocabulary_terms", "property_label", "TEXT NOT NULL DEFAULT ''")
            self._add_column_if_missing(connection, "entity_alignments", "normalization_rule", "TEXT NOT NULL DEFAULT 'exact'")
            self._add_column_if_missing(connection, "projects", "owner_user_id", "TEXT")
            self._add_column_if_missing(connection, "automation_flows", "enabled", "INTEGER NOT NULL DEFAULT 0")
            self._add_column_if_missing(connection, "automation_flows", "owner_user_id", "TEXT")
            self._add_column_if_missing(connection, "automation_flows", "next_run_at", "TEXT")
            self._add_column_if_missing(connection, "automation_flow_runs", "actor_user_id", "TEXT")
            self._sync_legacy_automation_notifications(connection)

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
            connection.execute("DELETE FROM user_sessions WHERE expires_at <= ?", (created_at,))
            connection.execute("INSERT INTO user_sessions VALUES (?,?,?,?)", (token_hash, user_id, expires_at, created_at))

    def get_session_user(self, token_hash: str, now: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT users.* FROM user_sessions JOIN users ON users.id=user_sessions.user_id WHERE token_hash=? AND expires_at>? AND users.active=1", (token_hash, now)).fetchone()
        return dict(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM user_sessions WHERE token_hash=?", (token_hash,))

    @staticmethod
    def _role_rank(role: str | None) -> int:
        # Legacy `member` rows historically had full project access; preserve that
        # behavior as editor during the role-based authorization rollout.
        return {"viewer": 1, "member": 2, "editor": 2, "manager": 3, "owner": 4}.get(role or "", 0)

    def project_role(self, project_id: str, user_id: str) -> str | None:
        with self._connection() as connection:
            project = connection.execute("SELECT owner_user_id FROM projects WHERE id=?", (project_id,)).fetchone()
            if not project:
                return None
            if project["owner_user_id"] == user_id:
                return "owner"
            roles = [row[0] for row in connection.execute(
                "SELECT role FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id)
            ).fetchall()]
            roles.extend(row[0] for row in connection.execute(
                """SELECT s.role FROM project_team_shares s
                   JOIN team_members tm ON tm.team_id=s.team_id
                   WHERE s.project_id=? AND tm.user_id=?""", (project_id, user_id)
            ).fetchall())
        role = max(roles, key=self._role_rank, default=None)
        return "editor" if role == "member" else role

    def project_access(self, project_id: str, user_id: str) -> bool:
        return self.project_role(project_id, user_id) is not None

    def project_role_allows(self, project_id: str, user_id: str, minimum_role: str) -> bool:
        role = self.project_role(project_id, user_id)
        return self._role_rank(role) >= self._role_rank(minimum_role)

    def save_reusable_resource(self, resource: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        resource_id = resource.get("id") or str(uuid.uuid4())
        with self._connection() as connection:
            existing = connection.execute("SELECT owner_user_id, version FROM reusable_resources WHERE id=?", (resource_id,)).fetchone()
            if existing and existing["owner_user_id"] != resource["owner_user_id"]:
                raise PermissionError("Only the resource owner can update it")
            version = (existing["version"] + 1) if existing else 1
            if existing:
                connection.execute("UPDATE reusable_resources SET name=?,description=?,visibility_scope=?,visibility_project_id=?,source_project_id=?,package_json=?,version=?,updated_at=? WHERE id=?",
                    (resource["name"], resource.get("description"), resource["visibility_scope"], resource.get("visibility_project_id"), resource.get("source_project_id"), _json_dumps(resource["package"]), version, now, resource_id))
            else:
                connection.execute("INSERT INTO reusable_resources (id,name,description,owner_user_id,visibility_scope,visibility_project_id,source_project_id,package_json,version,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (resource_id, resource["name"], resource.get("description"), resource["owner_user_id"], resource["visibility_scope"], resource.get("visibility_project_id"), resource.get("source_project_id"), _json_dumps(resource["package"]), version, now, now))
        return self.get_reusable_resource(resource_id)  # type: ignore[return-value]

    def get_reusable_resource(self, resource_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM reusable_resources WHERE id=?", (resource_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["package"] = json.loads(item.pop("package_json"))
        return item

    def delete_reusable_resource(self, resource_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM reusable_resources WHERE id=?", (resource_id,))
        return cursor.rowcount > 0

    def list_reusable_resources(self, user_id: str, *, is_admin: bool = False, accessible_project_ids: list[str] | None = None) -> list[dict[str, Any]]:
        with self._connection() as connection:
            if is_admin:
                rows = connection.execute("SELECT * FROM reusable_resources ORDER BY updated_at DESC").fetchall()
            else:
                clauses = ["owner_user_id = ?", "visibility_scope = 'organization'"]
                params: list[Any] = [user_id]
                project_ids = list(dict.fromkeys(accessible_project_ids or []))
                if project_ids:
                    clauses.append("(visibility_scope = 'project' AND visibility_project_id IN (" + ",".join("?" for _ in project_ids) + "))")
                    params.extend(project_ids)
                rows = connection.execute("SELECT * FROM reusable_resources WHERE " + " OR ".join(clauses) + " ORDER BY updated_at DESC", params).fetchall()
        visible = []
        for row in rows:
            item = dict(row)
            item["package"] = json.loads(item.pop("package_json"))
            visible.append(item)
        return visible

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

    def list_api_keys(self, project_id: str, user_id: str | None = None) -> list[dict[str, Any]]:
        where = "k.project_id=?"
        params: list[Any] = [project_id]
        if user_id is not None:
            where += " AND k.user_id=?"
            params.append(user_id)
        with self._connection() as connection:
            rows = connection.execute(f"""SELECT k.id,k.token_prefix,k.user_id,k.project_id,k.name,k.scopes_json,
                    k.created_at,k.expires_at,k.revoked_at,k.last_used_at,u.email AS created_by_email
                    FROM api_keys k LEFT JOIN users u ON u.id=k.user_id
                    WHERE {where}
                    ORDER BY k.created_at DESC""", params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item.pop("user_id", None)
            item["scopes"] = json.loads(item.pop("scopes_json"))
            result.append(item)
        return result

    def revoke_api_key(self, key_id: str, project_id: str, user_id: str | None, revoked_at: str) -> bool:
        where = "id=? AND project_id=? AND revoked_at IS NULL"
        params: list[Any] = [revoked_at, key_id, project_id]
        if user_id is not None:
            where += " AND user_id=?"
            params.append(user_id)
        with self._connection() as connection:
            cursor = connection.execute(f"UPDATE api_keys SET revoked_at=? WHERE {where}", params)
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

    def remove_project_member(self, project_id: str, user_id: str) -> bool:
        with self._connection() as connection:
            return connection.execute(
                """DELETE FROM project_members WHERE project_id=? AND user_id=? AND role!='owner'
                   AND user_id != (SELECT owner_user_id FROM projects WHERE id=?)""", (project_id, user_id, project_id)
            ).rowcount > 0

    def list_project_shares(self, project_id: str) -> dict[str, list[dict[str, Any]]]:
        with self._connection() as connection:
            users = connection.execute(
                """SELECT m.user_id, u.email, u.display_name, m.role, m.created_at
                   FROM project_members m JOIN users u ON u.id=m.user_id
                   WHERE m.project_id=? AND m.role!='owner' ORDER BY u.email COLLATE NOCASE""", (project_id,)
            ).fetchall()
            teams = connection.execute(
                """SELECT s.team_id, t.name, s.role, s.created_at, s.created_by_user_id
                   FROM project_team_shares s JOIN teams t ON t.id=s.team_id
                   WHERE s.project_id=? ORDER BY t.name COLLATE NOCASE""", (project_id,)
            ).fetchall()
        return {"users": [dict(row) for row in users], "teams": [dict(row) for row in teams]}

    def share_project_with_team(self, project_id: str, team_id: str, role: str, actor_user_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO project_team_shares(project_id,team_id,role,created_by_user_id,created_at)
                   VALUES (?,?,?,?,?) ON CONFLICT(project_id,team_id) DO UPDATE SET
                   role=excluded.role, created_by_user_id=excluded.created_by_user_id, created_at=excluded.created_at""",
                (project_id, team_id, role, actor_user_id, now),
            )

    def unshare_project_from_team(self, project_id: str, team_id: str) -> bool:
        with self._connection() as connection:
            return connection.execute("DELETE FROM project_team_shares WHERE project_id=? AND team_id=?", (project_id, team_id)).rowcount > 0

    def set_project_member_role(self, project_id: str, user_id: str, role: str) -> bool:
        with self._connection() as connection:
            return connection.execute("UPDATE project_members SET role=? WHERE project_id=? AND user_id=? AND role!='owner'", (role, project_id, user_id)).rowcount > 0

    def create_team(self, team: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("INSERT INTO teams(id,name,description,owner_user_id,created_at,updated_at) VALUES (?,?,?,?,?,?)", (team["id"], team["name"], team.get("description"), team["owner_user_id"], now, now))
            connection.execute("INSERT INTO team_members(team_id,user_id,role,created_at) VALUES (?,?,?,?)", (team["id"], team["owner_user_id"], "owner", now))
        return self.get_team(team["id"], team["owner_user_id"])

    def get_team(self, team_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                """SELECT t.*, tm.role AS member_role,
                   (SELECT COUNT(*) FROM team_members members WHERE members.team_id=t.id) AS member_count
                   FROM teams t JOIN team_members tm ON tm.team_id=t.id
                   WHERE t.id=? AND (? IS NULL OR tm.user_id=?)""", (team_id, user_id, user_id)
            ).fetchone()
        return dict(row) if row else None

    def list_user_teams(self, user_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT t.*, tm.role AS member_role,
                   (SELECT COUNT(*) FROM team_members members WHERE members.team_id=t.id) AS member_count
                   FROM teams t JOIN team_members tm ON tm.team_id=t.id
                   WHERE tm.user_id=? ORDER BY t.name COLLATE NOCASE""", (user_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_team_members(self, team_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT tm.user_id, u.email, u.display_name, tm.role, tm.created_at
                   FROM team_members tm JOIN users u ON u.id=tm.user_id
                   WHERE tm.team_id=? ORDER BY CASE tm.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, u.email COLLATE NOCASE""", (team_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def update_team(self, team_id: str, name: str, description: str | None) -> bool:
        with self._connection() as connection:
            return connection.execute("UPDATE teams SET name=?,description=?,updated_at=? WHERE id=?", (name, description, datetime.now(timezone.utc).isoformat(), team_id)).rowcount > 0

    def delete_team_member(self, team_id: str, user_id: str) -> bool:
        with self._connection() as connection:
            row = connection.execute("SELECT role FROM team_members WHERE team_id=? AND user_id=?", (team_id, user_id)).fetchone()
            if not row or row["role"] == "owner":
                return False
            return connection.execute("DELETE FROM team_members WHERE team_id=? AND user_id=?", (team_id, user_id)).rowcount > 0

    def set_team_member_role(self, team_id: str, user_id: str, role: str) -> bool:
        with self._connection() as connection:
            return connection.execute("UPDATE team_members SET role=? WHERE team_id=? AND user_id=? AND role!='owner'", (role, team_id, user_id)).rowcount > 0

    def delete_team(self, team_id: str) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            exists = connection.execute("SELECT 1 FROM teams WHERE id=?", (team_id,)).fetchone()
            if not exists:
                return False
            connection.execute("DELETE FROM project_team_shares WHERE team_id=?", (team_id,))
            connection.execute("DELETE FROM team_invitations WHERE team_id=?", (team_id,))
            connection.execute("DELETE FROM team_members WHERE team_id=?", (team_id,))
            connection.execute("DELETE FROM teams WHERE id=?", (team_id,))
        return True

    def create_team_invitation(self, invite: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute("UPDATE team_invitations SET status='revoked' WHERE team_id=? AND email=? COLLATE NOCASE AND status='pending'", (invite["team_id"], invite["email"]))
            connection.execute(
                """INSERT INTO team_invitations(id,team_id,email,role,token_hash,invited_by_user_id,status,created_at,expires_at)
                   VALUES (?,?,?,?,?,?,'pending',?,?)""",
                (invite["id"], invite["team_id"], invite["email"], invite.get("role", "member"), invite["token_hash"], invite["invited_by_user_id"], invite["created_at"], invite["expires_at"]),
            )

    def count_team_invitations_created_by(self, user_id: str, since: str) -> int:
        with self._connection() as connection:
            return int(connection.execute(
                "SELECT COUNT(*) FROM team_invitations WHERE invited_by_user_id=? AND created_at>=?", (user_id, since)
            ).fetchone()[0])

    def list_team_invitations(self, team_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT id,team_id,email,role,invited_by_user_id,status,created_at,expires_at,accepted_at
                   FROM team_invitations WHERE team_id=? AND status='pending' ORDER BY created_at DESC""", (team_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def get_team_invitation(self, token_hash: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM team_invitations WHERE token_hash=?", (token_hash,)).fetchone()
        return dict(row) if row else None

    def accept_team_invitation(self, invitation_id: str, user_id: str, accepted_at: str) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            invite = connection.execute("SELECT * FROM team_invitations WHERE id=?", (invitation_id,)).fetchone()
            if not invite or invite["status"] != "pending" or invite["expires_at"] <= accepted_at:
                return False
            connection.execute("INSERT INTO team_members(team_id,user_id,role,created_at) VALUES (?,?,?,?) ON CONFLICT(team_id,user_id) DO NOTHING", (invite["team_id"], user_id, invite["role"], accepted_at))
            connection.execute("UPDATE team_invitations SET status='accepted',accepted_at=? WHERE id=?", (accepted_at, invitation_id))
        return True

    def revoke_team_invitation(self, team_id: str, invitation_id: str) -> bool:
        with self._connection() as connection:
            return connection.execute("UPDATE team_invitations SET status='revoked' WHERE id=? AND team_id=? AND status='pending'", (invitation_id, team_id)).rowcount > 0

    def list_user_projects(self, user_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT p.*, m.role AS direct_role, s.role AS team_role, t.id AS access_team_id,
                          t.name AS access_team_name, p.owner_user_id AS project_owner_user_id
                   FROM projects p
                   LEFT JOIN project_members m ON m.project_id=p.id AND m.user_id=?
                   LEFT JOIN project_team_shares s ON s.project_id=p.id
                   LEFT JOIN team_members tm ON tm.team_id=s.team_id AND tm.user_id=?
                   LEFT JOIN teams t ON t.id=s.team_id
                   WHERE p.owner_user_id=? OR m.user_id=? OR tm.user_id=?
                   ORDER BY p.updated_at DESC""", (user_id, user_id, user_id, user_id, user_id)
            ).fetchall()
        projects: dict[str, dict[str, Any]] = {}
        for row in rows:
            item = dict(row)
            current = projects.get(item["id"])
            roles = [role for role in (item.get("direct_role"), item.get("team_role")) if role]
            role = "owner" if item["project_owner_user_id"] == user_id else max(roles, key=self._role_rank, default="")
            if current is None:
                current = {key: value for key, value in item.items() if key not in {"direct_role", "team_role", "access_team_id", "access_team_name", "project_owner_user_id"}}
                current.update({"access_role": "editor" if role == "member" else role, "access_teams": []})
                current["project_scope"] = "personal" if item["project_owner_user_id"] == user_id else "team"
                projects[item["id"]] = current
            elif self._role_rank(role) > self._role_rank(current["access_role"]):
                current["access_role"] = "editor" if role == "member" else role
            if item.get("team_role") and item.get("access_team_id") and item.get("access_team_name"):
                current["access_teams"].append({"id": item["access_team_id"], "name": item["access_team_name"]})
        for project in projects.values():
            project["access_teams"] = list({team["id"]: team for team in project["access_teams"]}.values())
        return list(projects.values())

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

    def list_schema_vectors(self, project_id: str, include_vectors: bool = True, decode_vectors: bool = True) -> list[dict[str, Any]]:
        """Return persisted project schema vectors; vectors never contain source records."""
        with self._connection() as connection:
            vector_column = ", vector_json" if include_vectors else ", length(vector_json) AS vector_size"
            rows = connection.execute(
                "SELECT project_id, entity, model, fingerprint, updated_at" + vector_column + " "
                "FROM schema_vectors WHERE project_id=?",
                (project_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            if include_vectors and decode_vectors:
                try:
                    item["vector"] = json.loads(item.pop("vector_json"))
                except (TypeError, ValueError):
                    item["vector"] = []
                    item.pop("vector_json", None)
            result.append(item)
        return result

    def iter_schema_vectors(self, project_id: str) -> Iterator[dict[str, Any]]:
        """Stream compact vector rows to avoid materializing JSON vectors as Python floats."""
        with self._connection() as connection:
            cursor = connection.execute(
                "SELECT entity, model, vector_json FROM schema_vectors WHERE project_id=?",
                (project_id,),
            )
            for row in cursor:
                yield dict(row)

    def upsert_schema_vector(self, item: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO schema_vectors(project_id,entity,model,fingerprint,document,vector_json,updated_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(project_id,entity) DO UPDATE SET "
                "model=excluded.model,fingerprint=excluded.fingerprint,document=excluded.document, "
                "vector_json=excluded.vector_json,updated_at=excluded.updated_at",
                (item["project_id"], item["entity"], item["model"], item["fingerprint"], item["document"],
                 json.dumps(item["vector"], separators=(",", ":")), item["updated_at"]),
            )

    def delete_stale_schema_vectors(self, project_id: str, entities: list[str]) -> None:
        with self._connection() as connection:
            if not entities:
                connection.execute("DELETE FROM schema_vectors WHERE project_id=?", (project_id,))
                return
            active = set(entities)
            rows = connection.execute("SELECT entity FROM schema_vectors WHERE project_id=?", (project_id,)).fetchall()
            stale = [(project_id, row["entity"]) for row in rows if row["entity"] not in active]
            if stale:
                connection.executemany("DELETE FROM schema_vectors WHERE project_id=? AND entity=?", stale)

    def replace_project_vocabulary_entity(self, project_id: str, entity: str, terms: list[dict[str, Any]]) -> None:
        """Atomically replace one Entity's derived vocabulary terms."""
        with self._connection() as connection:
            connection.execute("DELETE FROM project_vocabulary_terms WHERE project_id=? AND entity=?", (project_id, entity))
            if terms:
                connection.executemany(
                    "INSERT INTO project_vocabulary_terms "
                    "(project_id,term_id,entity,entity_label,property,property_label,source_id,source_name,source_table,source_column,"
                    "value,normalized_value,occurrences,embedding_model,fingerprint,vector_json,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(
                        project_id, item["term_id"], entity, item["entity_label"], item["property"], item["property_label"], item["source_id"],
                        item["source_name"], item["source_table"], item["source_column"], item["value"],
                        item["normalized_value"], item["occurrences"], item.get("embedding_model"), item["fingerprint"],
                        json.dumps(item["vector"], separators=(",", ":")) if item.get("vector") is not None else None,
                        item["updated_at"],
                    ) for item in terms],
                )

    def list_project_vocabulary(
        self, project_id: str, *, limit: int = 50, offset: int = 0, keyword: str | None = None,
    ) -> dict[str, Any]:
        if not 1 <= limit <= 200 or not 0 <= offset <= 1_000_000:
            raise ValueError("詞彙表分頁範圍無效")
        clauses = ["project_id=?"]
        params: list[Any] = [project_id]
        if keyword and keyword.strip():
            clauses.append("(value LIKE ? ESCAPE '\\' OR entity_label LIKE ? ESCAPE '\\' OR property LIKE ? ESCAPE '\\')")
            escaped = keyword.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            params.extend([f"%{escaped}%"] * 3)
        where = " AND ".join(clauses)
        with self._connection() as connection:
            total = int(connection.execute(f"SELECT COUNT(*) FROM project_vocabulary_terms WHERE {where}", params).fetchone()[0])
            rows = connection.execute(
                "SELECT term_id,entity,entity_label,property,property_label,source_id,source_name,source_table,source_column,"
                "value,occurrences,updated_at FROM project_vocabulary_terms WHERE " + where +
                " ORDER BY value COLLATE NOCASE, entity COLLATE NOCASE, property COLLATE NOCASE LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return {"items": [dict(row) for row in rows], "count": total, "limit": limit, "offset": offset,
                "next_offset": offset + len(rows), "has_more": offset + len(rows) < total}

    def iter_project_vocabulary_terms(self, project_id: str) -> Iterator[dict[str, Any]]:
        """Stream project terms, including lexical-only entries, without loading them all."""
        with self._connection() as connection:
            cursor = connection.execute(
                "SELECT term_id,entity,entity_label,property,property_label,source_id,source_name,source_table,source_column,"
                "value,occurrences,embedding_model,fingerprint,vector_json FROM project_vocabulary_terms "
                "WHERE project_id=?",
                (project_id,),
            )
            for row in cursor:
                yield dict(row)

    def list_project_vocabulary_entity_vectors(self, project_id: str, entity: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT term_id,fingerprint,embedding_model,vector_json FROM project_vocabulary_terms "
                "WHERE project_id=? AND entity=? AND vector_json IS NOT NULL",
                (project_id, entity),
            ).fetchall()
        return [dict(row) for row in rows]

    def project_vocabulary_summary(self, project_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS term_count, COUNT(DISTINCT entity) AS entity_count, MAX(updated_at) AS updated_at "
                "FROM project_vocabulary_terms WHERE project_id=?", (project_id,),
            ).fetchone()
            entities = connection.execute(
                "SELECT DISTINCT entity,entity_label FROM project_vocabulary_terms WHERE project_id=? ORDER BY entity_label",
                (project_id,),
            ).fetchall()
        return {"term_count": int(row["term_count"]), "entity_count": int(row["entity_count"]), "updated_at": row["updated_at"],
                "entities": [dict(item) for item in entities]}

    def delete_project_vocabulary_entities(self, project_id: str, entities: list[str]) -> None:
        with self._connection() as connection:
            if not entities:
                connection.execute("DELETE FROM project_vocabulary_terms WHERE project_id=?", (project_id,))
            else:
                placeholders = ",".join("?" for _ in entities)
                connection.execute(
                    f"DELETE FROM project_vocabulary_terms WHERE project_id=? AND entity NOT IN ({placeholders})",
                    [project_id, *entities],
                )

    def can_delete_project(self, project_id: str, user_id: str) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                """SELECT 1 FROM projects p LEFT JOIN project_members m
                   ON m.project_id=p.id AND m.user_id=?
                   WHERE p.id=? AND (p.owner_user_id=? OR m.role='owner')""",
                (user_id, project_id, user_id),
            ).fetchone()
        return row is not None

    def delete_project(self, project_id: str) -> bool:
        """Delete platform metadata for a project in one transaction.

        User-owned connections and reusable resources shared beyond this project
        intentionally remain untouched.
        """
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            exists = connection.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone()
            if not exists:
                return False

            notification_ids = [row[0] for row in connection.execute(
                "SELECT id FROM notifications WHERE project_id=?", (project_id,)
            ).fetchall()]
            if notification_ids:
                connection.executemany(
                    "DELETE FROM notification_reads WHERE notification_id=?",
                    [(notification_id,) for notification_id in notification_ids],
                )

            connection.execute(
                "DELETE FROM api_key_rate_limits WHERE api_key_id IN (SELECT id FROM api_keys WHERE project_id=?)",
                (project_id,),
            )
            # Remove project-only resources. Shared/private resources are kept as
            # independent packages and lose only their provenance pointer.
            connection.execute(
                "DELETE FROM reusable_resources WHERE visibility_scope='project' AND visibility_project_id=?",
                (project_id,),
            )
            connection.execute(
                "UPDATE reusable_resources SET source_project_id=NULL WHERE source_project_id=?",
                (project_id,),
            )

            tables = [row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()]
            for table in tables:
                if table in {"projects", "reusable_resources", "notification_reads", "api_key_rate_limits"}:
                    continue
                columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()}
                if "project_id" in columns:
                    connection.execute(f'DELETE FROM "{table}" WHERE project_id=?', (project_id,))
            connection.execute("DELETE FROM projects WHERE id=?", (project_id,))
        return True

    def claim_auto_build_attempt(self, project_id: str, attempt_id: str, request_hash: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO auto_build_attempts (project_id, attempt_id, request_hash) VALUES (?, ?, ?) "
                "ON CONFLICT(project_id, attempt_id) DO NOTHING", (project_id, attempt_id, request_hash),
            )
            return cursor.rowcount == 1

    def get_auto_build_attempt(self, project_id: str, attempt_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT request_hash, http_status, response_json FROM auto_build_attempts WHERE project_id=? AND attempt_id=?",
                (project_id, attempt_id),
            ).fetchone()
        if row is None:
            return None
        return {"request_hash": row["request_hash"], "http_status": row["http_status"],
                "response": json.loads(row["response_json"]) if row["response_json"] else None}

    def finish_auto_build_attempt(self, project_id: str, attempt_id: str, http_status: int, response: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE auto_build_attempts SET http_status=?, response_json=? WHERE project_id=? AND attempt_id=?",
                (http_status, _json_dumps(response), project_id, attempt_id),
            )

    @staticmethod
    def _restore_mappings(connection, project_id: str, version: int) -> list[dict[str, Any]]:
        checkpoint = connection.execute(
            "SELECT version, mappings_json FROM mapping_versions "
            "WHERE project_id=? AND version<=? AND is_delta=0 ORDER BY version DESC LIMIT 1",
            (project_id, version),
        ).fetchone()
        mappings = {item["entity"]: item for item in json.loads(checkpoint["mappings_json"])}
        rows = connection.execute(
            "SELECT mappings_json FROM mapping_versions "
            "WHERE project_id=? AND version>? AND version<=? ORDER BY version",
            (project_id, checkpoint["version"], version),
        )
        for row in rows:
            delta = json.loads(row["mappings_json"])
            for entity in delta["removed"]:
                mappings.pop(entity, None)
            mappings.update((item["entity"], item) for item in delta["upserts"])
            if "order" in delta:
                mappings = {entity: mappings[entity] for entity in delta["order"]}
        return list(mappings.values())

    def _mapping_version_payload(self, connection, project_id: str, version: int, mappings: list[dict[str, Any]]) -> tuple[str, bool]:
        if (version - 1) % MAPPING_CHECKPOINT_INTERVAL == 0:
            return _json_dumps(mappings), False
        previous = {item["entity"]: item for item in self._restore_mappings(connection, project_id, version - 1)}
        current = {item["entity"]: item for item in mappings}
        delta = {
            "upserts": [item for entity, item in current.items() if previous.get(entity) != item],
            "removed": [entity for entity in previous if entity not in current],
        }
        natural_order = [entity for entity in previous if entity in current]
        natural_order.extend(entity for entity in current if entity not in previous)
        if natural_order != list(current):
            delta["order"] = list(current)
        return _json_dumps(delta), True

    def create_mapping_version(self, project_id: str, mappings: list[dict[str, Any]], entity_alignments: list[dict[str, Any]] | None = None, relation_rules: list[dict[str, Any]] | None = None, *, auto_build_receipt: tuple[str, dict[str, Any]] | None = None, expected_version: int | None = None) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        next_version = "SELECT COALESCE(MAX(version), 0) + 1 FROM mapping_versions WHERE project_id = ?"
        alignments_json = _json_dumps(entity_alignments or [])
        rules_json = _json_dumps(relation_rules or [])
        fingerprint = model_fingerprint(mappings, entity_alignments or [])
        with self._connection() as connection:
            prepared_version = connection.execute(next_version, (project_id,)).fetchone()[0]
            if expected_version is not None and prepared_version != expected_version + 1:
                raise ValueError("Mapping version changed during publication")
            # Diff and encode before reserving SQLite's writer lock.
            mappings_json, is_delta = self._mapping_version_payload(connection, project_id, prepared_version, mappings)
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute(next_version, (project_id,)).fetchone()[0]
            if expected_version is not None and version != expected_version + 1:
                raise ValueError("Mapping version changed during publication")
            if version != prepared_version:
                mappings_json, is_delta = self._mapping_version_payload(connection, project_id, version, mappings)
            version_id = f"{project_id}:v{version}"
            result = {"id": version_id, "version": version, "created_at": now}
            connection.execute(
                "INSERT INTO mapping_versions (id, project_id, version, mappings_json, entity_alignments_json, "
                "relation_rules_json, created_at, is_delta, model_fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (version_id, project_id, version, mappings_json, alignments_json, rules_json, now, is_delta, fingerprint),
            )
            if auto_build_receipt:
                attempt_id, receipt = auto_build_receipt
                cursor = connection.execute(
                    "UPDATE auto_build_attempts SET http_status=200, response_json=? "
                    "WHERE project_id=? AND attempt_id=? AND http_status IS NULL",
                    (_json_dumps({**receipt, "mapping_version": result}), project_id, attempt_id),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError("Auto-build attempt no longer owns publication")
        return result

    def latest_mapping_version(self, project_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT id, version, created_at FROM mapping_versions WHERE project_id = ? ORDER BY version DESC LIMIT 1", (project_id,)).fetchone()
        return dict(row) if row else None

    def list_mapping_versions(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT id, version, created_at FROM mapping_versions WHERE project_id = ? ORDER BY version DESC", (project_id,)).fetchall()
        return [dict(row) for row in rows]

    def mapping_version_fingerprint(self, project_id: str, version: int) -> str | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT model_fingerprint FROM mapping_versions WHERE project_id=? AND version=?",
                (project_id, version),
            ).fetchone()
        return row["model_fingerprint"] if row else None

    def get_mapping_version(self, project_id: str, version: int) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM mapping_versions WHERE project_id = ? AND version = ?", (project_id, version)).fetchone()
            if not row:
                return None
            mappings = self._restore_mappings(connection, project_id, version) if row["is_delta"] else json.loads(row["mappings_json"])
        return {"id": row["id"], "version": row["version"], "created_at": row["created_at"], "mappings": mappings, "entity_alignments": json.loads(row["entity_alignments_json"] or "[]"), "relation_rules": json.loads(row["relation_rules_json"] or "[]")}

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

    def save_automation_flow(self, flow: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            existing = connection.execute("SELECT created_at FROM automation_flows WHERE id = ? AND project_id = ?", (flow["id"], flow["project_id"])).fetchone()
            created_at = existing["created_at"] if existing else now
            connection.execute(
                """INSERT INTO automation_flows (id, project_id, name, definition_json, created_at, updated_at, owner_user_id)
                VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET
                name=excluded.name, definition_json=excluded.definition_json, updated_at=excluded.updated_at,
                owner_user_id=COALESCE(automation_flows.owner_user_id, excluded.owner_user_id)
                WHERE automation_flows.project_id = excluded.project_id""",
                (flow["id"], flow["project_id"], flow["name"], _json_dumps(flow["definition"]), created_at, now, flow.get("owner_user_id")),
            )
        return self.get_automation_flow(flow["project_id"], flow["id"])

    def get_automation_flow(self, project_id: str, flow_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM automation_flows WHERE project_id = ? AND id = ?", (project_id, flow_id)).fetchone()
        return {**dict(row), "definition": json.loads(row["definition_json"])} if row else None

    def list_automation_flows(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM automation_flows WHERE project_id = ? ORDER BY updated_at DESC", (project_id,)).fetchall()
        return [{**dict(row), "definition": json.loads(row["definition_json"])} for row in rows]

    def set_automation_flow_enabled(self, project_id: str, flow_id: str, enabled: bool) -> dict[str, Any] | None:
        with self._connection() as connection:
            now = datetime.now(timezone.utc).isoformat()
            connection.execute("UPDATE automation_flows SET enabled = ?, next_run_at = ?, updated_at = ? WHERE project_id = ? AND id = ?", (int(enabled), now if enabled else None, now, project_id, flow_id))
        return self.get_automation_flow(project_id, flow_id)

    def list_enabled_automation_flows(self) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM automation_flows WHERE enabled = 1 ORDER BY updated_at").fetchall()
        return [{**dict(row), "definition": json.loads(row["definition_json"])} for row in rows]

    def create_automation_flow_run(self, run: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute("INSERT INTO automation_flow_runs (id,project_id,flow_id,status,trigger_type,input_json,output_json,error,created_at,updated_at,actor_user_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                run["id"], run["project_id"], run["flow_id"], run["status"], run.get("trigger_type", "manual"),
                _json_dumps(run.get("input", {})), _json_dumps(run.get("output", {})), run.get("error"), now, now, run.get("actor_user_id"),
            ))
        return self.get_automation_flow_run(run["project_id"], run["id"])

    def update_automation_flow_run(self, project_id: str, run_id: str, *, status: str, output: dict[str, Any], error: str | None = None) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.execute("UPDATE automation_flow_runs SET status = ?, output_json = ?, error = ?, updated_at = ? WHERE project_id = ? AND id = ?", (status, _json_dumps(output), error, datetime.now(timezone.utc).isoformat(), project_id, run_id))
        return self.get_automation_flow_run(project_id, run_id)

    def get_automation_flow_run(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM automation_flow_runs WHERE project_id = ? AND id = ?", (project_id, run_id)).fetchone()
        if not row:
            return None
        return {**dict(row), "input": json.loads(row["input_json"]), "output": json.loads(row["output_json"])}

    def list_automation_flow_runs(self, project_id: str, flow_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM automation_flow_runs WHERE project_id = ? AND flow_id = ? ORDER BY created_at DESC LIMIT ?", (project_id, flow_id, min(100, max(1, limit)))).fetchall()
        return [{**dict(row), "input": json.loads(row["input_json"]), "output": json.loads(row["output_json"])} for row in rows]

    def create_automation_notification(self, item: dict[str, Any]) -> dict[str, Any] | None:
        with self._connection() as connection:
            try:
                connection.execute("INSERT INTO automation_notifications VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                    item["id"], item["project_id"], item["flow_id"], item["run_id"], item["dedupe_key"], item["title"],
                    item["message"], item.get("source_entity"), str(item["source_record_id"]) if item.get("source_record_id") is not None else None,
                    item.get("status", "unread"), datetime.now(timezone.utc).isoformat(),
                ))
            except sqlite3.IntegrityError:
                return None
            self._sync_legacy_automation_notifications(connection, item["id"])
        return item

    def create_notification(self, item: dict[str, Any]) -> dict[str, Any] | None:
        dedupe_key = item.get("dedupe_key") or item["id"]
        try:
            with self._connection() as connection:
                connection.execute("""INSERT INTO notifications
                    (id, project_id, source_module, event_type, flow_id, run_id, dedupe_key, title, message,
                     source_entity, source_record_id, link, severity, legacy_status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unread', ?)""", (
                    item["id"], item.get("project_id"), item.get("source_module", "platform"), item.get("event_type", "update"),
                    item.get("flow_id"), item.get("run_id"), dedupe_key, item["title"], item["message"],
                    item.get("source_entity"), str(item["source_record_id"]) if item.get("source_record_id") is not None else None,
                    item.get("link"), item.get("severity", "info"), item.get("created_at") or datetime.now(timezone.utc).isoformat(),
                ))
        except sqlite3.IntegrityError:
            return None
        return {**item, "dedupe_key": dedupe_key, "status": "unread"}

    def list_notifications(self, user_id: str, project_ids: list[str] | None, *, project_id: str | None = None, source_module: str | None = None, unread_only: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        clauses, params = [], [user_id]
        if project_ids is not None:
            if project_ids:
                clauses.append("(n.project_id IS NULL OR n.project_id IN (" + ",".join("?" for _ in project_ids) + "))")
                params.extend(project_ids)
            else:
                clauses.append("n.project_id IS NULL")
        if project_id:
            clauses.append("n.project_id = ?"); params.append(project_id)
        if source_module:
            clauses.append("n.source_module = ?"); params.append(source_module)
        if unread_only:
            clauses.append("nr.read_at IS NULL AND n.legacy_status != 'read'")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(min(500, max(1, limit)))
        sql = """SELECT n.*, p.name AS project_name,
                    CASE WHEN nr.read_at IS NOT NULL OR n.legacy_status = 'read' THEN 'read' ELSE 'unread' END AS status
                 FROM notifications n
                 LEFT JOIN projects p ON p.id = n.project_id
                 LEFT JOIN notification_reads nr ON nr.notification_id = n.id AND nr.user_id = ?""" + where + " ORDER BY n.created_at DESC LIMIT ?"
        with self._connection() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def count_unread_notifications(self, user_id: str, project_ids: list[str] | None, *, project_id: str | None = None, source_module: str | None = None) -> int:
        clauses = ["nr.read_at IS NULL", "n.legacy_status != 'read'"]
        params: list[Any] = [user_id]
        if project_ids is not None:
            if project_ids:
                clauses.append("(n.project_id IS NULL OR n.project_id IN (" + ",".join("?" for _ in project_ids) + "))")
                params.extend(project_ids)
            else:
                clauses.append("n.project_id IS NULL")
        if project_id:
            clauses.append("n.project_id = ?"); params.append(project_id)
        if source_module:
            clauses.append("n.source_module = ?"); params.append(source_module)
        with self._connection() as connection:
            row = connection.execute("SELECT COUNT(*) FROM notifications n LEFT JOIN notification_reads nr ON nr.notification_id=n.id AND nr.user_id=? WHERE " + " AND ".join(clauses), params).fetchone()
        return int(row[0])

    def get_notification(self, notification_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
        return dict(row) if row else None

    def mark_notification_read(self, notification_id: str, user_id: str) -> bool:
        with self._connection() as connection:
            exists = connection.execute("SELECT 1 FROM notifications WHERE id = ?", (notification_id,)).fetchone()
            if not exists: return False
            connection.execute("INSERT OR IGNORE INTO notification_reads (notification_id, user_id, read_at) VALUES (?, ?, ?)", (notification_id, user_id, datetime.now(timezone.utc).isoformat()))
        return True

    def mark_all_notifications_read(self, user_id: str, project_ids: list[str] | None, *, project_id: str | None = None, source_module: str | None = None) -> int:
        clauses, params = ["nr.notification_id IS NULL", "n.legacy_status != 'read'"], []
        if project_ids is not None:
            if project_ids:
                clauses.append("(n.project_id IS NULL OR n.project_id IN (" + ",".join("?" for _ in project_ids) + "))"); params.extend(project_ids)
            else: clauses.append("n.project_id IS NULL")
        if project_id: clauses.append("n.project_id = ?"); params.append(project_id)
        if source_module: clauses.append("n.source_module = ?"); params.append(source_module)
        with self._connection() as connection:
            rows = connection.execute("SELECT n.id FROM notifications n LEFT JOIN notification_reads nr ON nr.notification_id=n.id AND nr.user_id=? WHERE " + " AND ".join(clauses), [user_id, *params]).fetchall()
            now = datetime.now(timezone.utc).isoformat()
            connection.executemany("INSERT OR IGNORE INTO notification_reads (notification_id,user_id,read_at) VALUES (?,?,?)", [(row["id"], user_id, now) for row in rows])
        return len(rows)

    def list_automation_notifications(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM automation_notifications WHERE project_id = ? ORDER BY created_at DESC LIMIT ?", (project_id, min(500, max(1, limit)))).fetchall()
        return [dict(row) for row in rows]

    def mark_automation_notification_read(self, project_id: str, notification_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("UPDATE automation_notifications SET status = 'read' WHERE project_id = ? AND id = ?", (project_id, notification_id))
        return cursor.rowcount > 0

    def save_google_oauth_state(self, state_hash: str, project_id: str, user_id: str, scopes: list[str], expires_at: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM automation_oauth_states WHERE expires_at <= ?", (datetime.now(timezone.utc).isoformat(),))
            connection.execute("INSERT INTO automation_oauth_states VALUES (?, ?, ?, ?, ?, ?)", (state_hash, project_id, user_id, _json_dumps(scopes), expires_at, datetime.now(timezone.utc).isoformat()))

    def consume_google_oauth_state(self, state_hash: str) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM automation_oauth_states WHERE state_hash = ? AND expires_at > ?", (state_hash, now)).fetchone()
            connection.execute("DELETE FROM automation_oauth_states WHERE state_hash = ?", (state_hash,))
        return {**dict(row), "scopes": json.loads(row["scopes_json"])} if row else None

    def get_google_oauth_state(self, state_hash: str) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM automation_oauth_states WHERE state_hash = ? AND expires_at > ?", (state_hash, now)).fetchone()
        return {**dict(row), "scopes": json.loads(row["scopes_json"])} if row else None

    def save_google_connection(self, connection_info: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            existing = connection.execute("SELECT created_at FROM automation_google_connections WHERE project_id = ? AND user_id = ?", (connection_info["project_id"], connection_info["user_id"])).fetchone()
            created_at = existing["created_at"] if existing else now
            connection.execute("""INSERT INTO automation_google_connections
                (project_id,user_id,account_email,scopes_json,refresh_token_encrypted,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?) ON CONFLICT(project_id,user_id) DO UPDATE SET
                account_email=excluded.account_email, scopes_json=excluded.scopes_json,
                refresh_token_encrypted=excluded.refresh_token_encrypted, updated_at=excluded.updated_at""",
                (connection_info["project_id"], connection_info["user_id"], connection_info.get("account_email"), _json_dumps(connection_info["scopes"]), connection_info["refresh_token_encrypted"], created_at, now))
        return self.get_google_connection(connection_info["project_id"], connection_info["user_id"])

    def get_google_connection(self, project_id: str, user_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM automation_google_connections WHERE project_id = ? AND user_id = ?", (project_id, user_id)).fetchone()
        return {**dict(row), "scopes": json.loads(row["scopes_json"])} if row else None

    def delete_google_connection(self, project_id: str, user_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM automation_google_connections WHERE project_id = ? AND user_id = ?", (project_id, user_id))
        return cursor.rowcount > 0

    def claim_due_automation_flows(self, now: datetime | None = None) -> list[dict[str, Any]]:
        now = now or datetime.now(timezone.utc)
        now_text = now.isoformat()
        claimed = []
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute("SELECT * FROM automation_flows WHERE enabled = 1 ORDER BY updated_at").fetchall()
            for row in rows:
                definition = json.loads(row["definition_json"])
                timed = [node for node in definition.get("nodes", []) if node.get("data", {}).get("nodeType") in {"schedule_trigger", "data_change_trigger"}]
                if not timed:
                    continue
                intervals = [max(1, min(10080, int(node.get("data", {}).get("config", {}).get("interval_minutes", 60)))) for node in timed]
                due_at = row["next_run_at"]
                if due_at and due_at > now_text:
                    continue
                next_run = (now + timedelta(minutes=min(intervals))).isoformat()
                connection.execute("UPDATE automation_flows SET next_run_at = ? WHERE id = ? AND project_id = ? AND enabled = 1", (next_run, row["id"], row["project_id"]))
                claimed.append({**dict(row), "definition": definition, "next_run_at": next_run})
        return claimed

    def set_automation_webhook(self, project_id: str, flow_id: str, token_hash: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute("INSERT INTO automation_webhook_secrets VALUES (?, ?, ?, ?) ON CONFLICT(flow_id) DO UPDATE SET project_id=excluded.project_id, token_hash=excluded.token_hash, created_at=excluded.created_at", (flow_id, project_id, token_hash, now))

    def get_automation_webhook(self, flow_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM automation_webhook_secrets WHERE flow_id = ?", (flow_id,)).fetchone()
        return dict(row) if row else None

    def create_automation_approval(self, approval: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute("INSERT INTO automation_approvals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (approval["id"], approval["project_id"], approval["flow_id"], approval["run_id"], approval["node_id"], "pending", _json_dumps(approval["payload"]), None, now, now))
        return self.get_automation_approval(approval["project_id"], approval["id"])

    def get_automation_approval(self, project_id: str, approval_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM automation_approvals WHERE project_id = ? AND id = ?", (project_id, approval_id)).fetchone()
        return {**dict(row), "payload": json.loads(row["payload_json"])} if row else None

    def list_automation_approvals(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM automation_approvals WHERE project_id = ? ORDER BY created_at DESC LIMIT ?", (project_id, min(200, max(1, limit)))).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload_json"])} for row in rows]

    def decide_automation_approval(self, project_id: str, approval_id: str, status: str, user_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            cursor = connection.execute("UPDATE automation_approvals SET status = ?, reviewed_by = ?, updated_at = ? WHERE project_id = ? AND id = ? AND status = 'pending'", (status, user_id, datetime.now(timezone.utc).isoformat(), project_id, approval_id))
        result = self.get_automation_approval(project_id, approval_id)
        if result:
            result["_accepted"] = cursor.rowcount == 1
        return result

    def replace_automation_snapshot(self, project_id: str, flow_id: str, node_id: str, rows: dict[str, str]) -> dict[str, str]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            current = {row["record_id"]: row["content_hash"] for row in connection.execute("SELECT record_id, content_hash FROM automation_change_snapshots WHERE project_id = ? AND flow_id = ? AND node_id = ?", (project_id, flow_id, node_id)).fetchall()}
            changes = {}
            for record_id, content_hash in rows.items():
                previous_hash = current.get(record_id)
                if previous_hash != content_hash:
                    event = f"{flow_id}:{node_id}:{record_id}:{previous_hash or '__new__'}:{content_hash}:{now}"
                    changes[record_id] = hashlib.sha256(event.encode()).hexdigest()
            for record_id in current.keys() - rows.keys():
                event = f"{flow_id}:{node_id}:{record_id}:{current[record_id]}:__deleted__:{now}"
                changes[record_id] = hashlib.sha256(event.encode()).hexdigest()
            initialized = connection.execute("SELECT 1 FROM automation_change_checkpoints WHERE project_id = ? AND flow_id = ? AND node_id = ?", (project_id, flow_id, node_id)).fetchone() is not None
            connection.execute("DELETE FROM automation_change_snapshots WHERE project_id = ? AND flow_id = ? AND node_id = ?", (project_id, flow_id, node_id))
            connection.executemany("INSERT INTO automation_change_snapshots VALUES (?, ?, ?, ?, ?, ?)", [(project_id, flow_id, node_id, record_id, content_hash, now) for record_id, content_hash in rows.items()])
            connection.execute("INSERT OR IGNORE INTO automation_change_checkpoints VALUES (?, ?, ?, ?)", (project_id, flow_id, node_id, now))
        return changes if initialized else {}

    @staticmethod
    def _record_entity_alignment_audit(connection, alignment: dict[str, Any], action: str) -> None:
        connection.execute("INSERT INTO entity_alignment_audit_events VALUES (?, ?, ?, ?, ?, ?)", (str(uuid.uuid4()), alignment["project_id"], alignment["id"], action, _json_dumps(alignment), datetime.now(timezone.utc).isoformat()))

    def latest_job(self, project_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM ingestion_jobs WHERE project_id = ? ORDER BY started_at DESC LIMIT 1", (project_id,)).fetchone()
        return self._job_from_row(row) if row else None

    def list_jobs(self, project_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM ingestion_jobs WHERE project_id = ? ORDER BY started_at DESC LIMIT ?", (project_id, limit)).fetchall()
        return [self._job_from_row(row) for row in rows]

    def count_sources_by_project(self) -> dict[str, int]:
        with self._connection() as connection:
            rows = connection.execute("SELECT project_id, COUNT(*) FROM source_profiles WHERE project_id IS NOT NULL GROUP BY project_id").fetchall()
        return {row[0]: row[1] for row in rows}

    def latest_activity_by_project(self) -> dict[str, str]:
        """Newest change per project across sources, relation rules and published versions (ISO timestamps)."""
        query = """
            SELECT project_id, MAX(ts) FROM (
                SELECT project_id, updated_at AS ts FROM source_profiles WHERE project_id IS NOT NULL
                UNION ALL SELECT project_id, updated_at FROM relation_rules
                UNION ALL SELECT project_id, created_at FROM mapping_versions
            ) GROUP BY project_id
        """
        with self._connection() as connection:
            rows = connection.execute(query).fetchall()
        return {row[0]: row[1] for row in rows if row[1]}

    def count_sources(self, project_id: str) -> int:
        with self._connection() as connection:
            return connection.execute("SELECT COUNT(*) FROM source_profiles WHERE project_id=?", (project_id,)).fetchone()[0]

    def list_source_page(self, project_id: str, *, limit: int, offset: int,
                         keyword: str = "", active_only: bool = False) -> tuple[list[dict[str, Any]], int]:
        conditions = ["project_id=?"]
        params = [project_id]
        if keyword:
            escaped = keyword.replace("!", "!!").replace("%", "!%").replace("_", "!_")
            conditions.append("LOWER(name) LIKE LOWER(?) ESCAPE '!'")
            params.append(f"%{escaped}%")
        if active_only:
            conditions.append("active=1")
        where = " AND ".join(conditions)
        with self._connection() as connection:
            total = connection.execute("SELECT COUNT(*) FROM source_profiles WHERE " + where, params).fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM source_profiles WHERE " + where + " ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return [self._source_from_row(row) for row in rows], total

    def list_sources(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._connection() as connection:
            if project_id:
                rows = connection.execute("SELECT * FROM source_profiles WHERE project_id = ? ORDER BY updated_at DESC", (project_id,)).fetchall()
            else:
                rows = connection.execute("SELECT * FROM source_profiles ORDER BY updated_at DESC").fetchall()
        return [self._source_from_row(row) for row in rows]

    def list_graph_sources(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, name, updated_at, active FROM source_profiles WHERE project_id=? ORDER BY id",
                (project_id,),
            )
            return [dict(row) for row in rows]

    def source_names(self, project_id: str, source_ids: set[str]) -> dict[str, str]:
        if not source_ids:
            return {}
        # The paginated caller passes at most its page size of source IDs.
        placeholders = ",".join("?" for _ in source_ids)
        with self._connection() as connection:
            rows = connection.execute(
                f"SELECT id, name FROM source_profiles WHERE project_id=? AND id IN ({placeholders})",
                (project_id, *source_ids),
            )
            return {row["id"]: row["name"] for row in rows}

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

    def list_user_sources(self, owner_user_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM user_source_profiles WHERE owner_user_id=? ORDER BY updated_at DESC", (owner_user_id,)).fetchall()
        return [self._user_source_from_row(row) for row in rows]

    def get_user_source(self, source_id: str, owner_user_id: str | None = None) -> dict[str, Any] | None:
        with self._connection() as connection:
            if owner_user_id:
                row = connection.execute("SELECT * FROM user_source_profiles WHERE id=? AND owner_user_id=?", (source_id, owner_user_id)).fetchone()
            else:
                row = connection.execute("SELECT * FROM user_source_profiles WHERE id=?", (source_id,)).fetchone()
        return self._user_source_from_row(row) if row else None

    def save_user_source(self, source: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        source_id = source.get("id") or str(uuid.uuid4())
        with self._connection() as connection:
            existing = connection.execute("SELECT owner_user_id FROM user_source_profiles WHERE id=?", (source_id,)).fetchone()
            if existing and existing["owner_user_id"] != source["owner_user_id"]:
                raise PermissionError("Only the source owner can update it")
            connection.execute("INSERT INTO user_source_profiles (id,owner_user_id,name,source_type,config_json,active,created_at,updated_at) VALUES (?,?,?,?,?,1,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,source_type=excluded.source_type,config_json=excluded.config_json,updated_at=excluded.updated_at",
                (source_id, source["owner_user_id"], source["name"], source["source_type"], _json_dumps(source["config"]), now, now))
        return self.get_user_source(source_id, source["owner_user_id"])  # type: ignore[return-value]

    def save_user_source_credential(self, source_id: str, owner_user_id: str, credential_type: str, encrypted_value: str) -> None:
        with self._connection() as connection:
            connection.execute("INSERT INTO user_source_credentials (source_id,owner_user_id,credential_type,encrypted_value,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET owner_user_id=excluded.owner_user_id,credential_type=excluded.credential_type,encrypted_value=excluded.encrypted_value,updated_at=excluded.updated_at",
                (source_id, owner_user_id, credential_type, encrypted_value, datetime.now(timezone.utc).isoformat()))

    def get_user_source_credential(self, source_id: str, owner_user_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM user_source_credentials WHERE source_id=? AND owner_user_id=?", (source_id, owner_user_id)).fetchone()
        return dict(row) if row else None

    def delete_user_source_credential(self, source_id: str, owner_user_id: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM user_source_credentials WHERE source_id=? AND owner_user_id=?", (source_id, owner_user_id))

    def delete_user_source(self, source_id: str, owner_user_id: str) -> bool:
        with self._connection() as connection:
            connection.execute("DELETE FROM user_source_credentials WHERE source_id=? AND owner_user_id=?", (source_id, owner_user_id))
            cursor = connection.execute("DELETE FROM user_source_profiles WHERE id=? AND owner_user_id=?", (source_id, owner_user_id))
        return cursor.rowcount > 0

    @staticmethod
    def _user_source_from_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["config"] = json.loads(item.pop("config_json"))
        item["active"] = bool(item["active"])
        return item

    def save_source_credential(self, source_id: str, project_id: str, credential_type: str, encrypted_value: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO source_credentials (source_id, project_id, credential_type, encrypted_value, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(source_id, credential_type) DO UPDATE SET
                    project_id = excluded.project_id, encrypted_value = excluded.encrypted_value, updated_at = excluded.updated_at""",
                (source_id, project_id, credential_type, encrypted_value, now),
            )

    def update_source_config(self, source_id: str, config: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE source_profiles SET config_json = ?, updated_at = ? WHERE id = ?",
                (_json_dumps(config), datetime.now(timezone.utc).isoformat(), source_id),
            )

    def get_source_credential(self, source_id: str, project_id: str, credential_type: str) -> str | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT encrypted_value FROM source_credentials WHERE source_id = ? AND project_id = ? AND credential_type = ?",
                (source_id, project_id, credential_type),
            ).fetchone()
        return row["encrypted_value"] if row else None

    def has_source_credential(self, source_id: str, project_id: str, credential_type: str | None = None) -> bool:
        with self._connection() as connection:
            if credential_type:
                row = connection.execute("SELECT 1 FROM source_credentials WHERE source_id = ? AND project_id = ? AND credential_type = ?", (source_id, project_id, credential_type)).fetchone()
            else:
                row = connection.execute("SELECT 1 FROM source_credentials WHERE source_id = ? AND project_id = ? LIMIT 1", (source_id, project_id)).fetchone()
        return row is not None

    def delete_source_credential(self, source_id: str, credential_type: str | None = None) -> None:
        with self._connection() as connection:
            if credential_type:
                connection.execute("DELETE FROM source_credentials WHERE source_id = ? AND credential_type = ?", (source_id, credential_type))
            else:
                connection.execute("DELETE FROM source_credentials WHERE source_id = ?", (source_id,))

    def delete_source(self, source_id: str) -> bool:
        with self._connection() as connection:
            connection.execute("DELETE FROM source_credentials WHERE source_id = ?", (source_id,))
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
        return self._job_from_row(row) if row else None

    @staticmethod
    def _job_from_row(row):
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
