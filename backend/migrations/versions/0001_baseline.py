"""Baseline platform schema (the SQLite schema as of December 2026).

This revision creates every platform table on an empty database, and brings
an existing SQLite ``platform_state.db`` created by the earlier
``CREATE TABLE IF NOT EXISTS`` / ``ALTER TABLE ADD COLUMN`` start-up code to
the same shape, so both start from one history.

The table definitions below are a frozen copy. Later schema changes belong in
new revisions, never here.

Revision ID: 0001_baseline
Revises:
"""

from alembic import op
from sqlalchemy.schema import CreateIndex
from sqlalchemy import BigInteger, Column, Index, Integer, MetaData, Table, Text, UniqueConstraint, func, inspect, text


revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

# Platform flags and counters are stored as integers. PostgreSQL uses BIGINT so
# values copied from SQLite (64-bit) always fit.
BigInt = BigInteger().with_variant(Integer(), "sqlite")

metadata = MetaData()

source_profiles = Table("source_profiles", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text),
    Column('active', BigInt, nullable=False, server_default=text('1')),
    Column('name', Text, nullable=False),
    Column('source_type', Text, nullable=False),
    Column('config_json', Text, nullable=False),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
source_credentials = Table("source_credentials", metadata,
    Column('source_id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('credential_type', Text, primary_key=True),
    Column('encrypted_value', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
user_source_profiles = Table("user_source_profiles", metadata,
    Column('id', Text, primary_key=True),
    Column('owner_user_id', Text, nullable=False),
    Column('name', Text, nullable=False),
    Column('source_type', Text, nullable=False),
    Column('config_json', Text, nullable=False),
    Column('active', BigInt, nullable=False, server_default=text('1')),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
user_source_credentials = Table("user_source_credentials", metadata,
    Column('source_id', Text, primary_key=True),
    Column('owner_user_id', Text, nullable=False),
    Column('credential_type', Text, nullable=False),
    Column('encrypted_value', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
ingestion_jobs = Table("ingestion_jobs", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text),
    Column('status', Text, nullable=False),
    Column('logs_json', Text, nullable=False),
    Column('error', Text),
    Column('source_id', Text),
    Column('started_at', Text, nullable=False),
    Column('finished_at', Text),
    Column('result_json', Text),
    Column('mapping_version_id', Text),
)
auto_build_attempts = Table("auto_build_attempts", metadata,
    Column('project_id', Text, primary_key=True),
    Column('attempt_id', Text, primary_key=True),
    Column('request_hash', Text, nullable=False),
    Column('response_json', Text),
    Column('http_status', BigInt),
)
projects = Table("projects", metadata,
    Column('id', Text, primary_key=True),
    Column('name', Text, nullable=False),
    Column('description', Text),
    Column('owner_user_id', Text),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
users = Table("users", metadata,
    Column('id', Text, primary_key=True),
    Column('email', Text, nullable=False),
    Column('display_name', Text, nullable=False),
    Column('password_hash', Text, nullable=False),
    Column('role', Text, nullable=False, server_default=text("'user'")),
    Column('active', BigInt, nullable=False, server_default=text('1')),
    Column('created_at', Text, nullable=False),
)
user_sessions = Table("user_sessions", metadata,
    Column('token_hash', Text, primary_key=True),
    Column('user_id', Text, nullable=False),
    Column('expires_at', Text, nullable=False),
    Column('created_at', Text, nullable=False),
)
project_members = Table("project_members", metadata,
    Column('project_id', Text, primary_key=True),
    Column('user_id', Text, primary_key=True),
    Column('role', Text, nullable=False, server_default=text("'member'")),
    Column('created_at', Text, nullable=False),
)
teams = Table("teams", metadata,
    Column('id', Text, primary_key=True),
    Column('name', Text, nullable=False),
    Column('description', Text),
    Column('owner_user_id', Text, nullable=False),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
team_members = Table("team_members", metadata,
    Column('team_id', Text, primary_key=True),
    Column('user_id', Text, primary_key=True),
    Column('role', Text, nullable=False, server_default=text("'member'")),
    Column('created_at', Text, nullable=False),
)
team_invitations = Table("team_invitations", metadata,
    Column('id', Text, primary_key=True),
    Column('team_id', Text, nullable=False),
    Column('email', Text, nullable=False),
    Column('role', Text, nullable=False, server_default=text("'member'")),
    Column('token_hash', Text, nullable=False),
    Column('invited_by_user_id', Text, nullable=False),
    Column('status', Text, nullable=False, server_default=text("'pending'")),
    Column('created_at', Text, nullable=False),
    Column('expires_at', Text, nullable=False),
    Column('accepted_at', Text),
    UniqueConstraint('token_hash'),
)
project_team_shares = Table("project_team_shares", metadata,
    Column('project_id', Text, primary_key=True),
    Column('team_id', Text, primary_key=True),
    Column('role', Text, nullable=False, server_default=text("'viewer'")),
    Column('created_by_user_id', Text, nullable=False),
    Column('created_at', Text, nullable=False),
)
api_keys = Table("api_keys", metadata,
    Column('id', Text, primary_key=True),
    Column('token_hash', Text, nullable=False),
    Column('token_prefix', Text, nullable=False),
    Column('user_id', Text, nullable=False),
    Column('project_id', Text, nullable=False),
    Column('name', Text, nullable=False),
    Column('scopes_json', Text, nullable=False),
    Column('created_at', Text, nullable=False),
    Column('expires_at', Text, nullable=False),
    Column('revoked_at', Text),
    Column('last_used_at', Text),
    UniqueConstraint('token_hash'),
)
api_key_rate_limits = Table("api_key_rate_limits", metadata,
    Column('api_key_id', Text, primary_key=True),
    Column('minute_bucket', BigInt, primary_key=True),
    Column('request_count', BigInt, nullable=False),
)
mapping_versions = Table("mapping_versions", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('version', BigInt, nullable=False),
    Column('mappings_json', Text, nullable=False),
    Column('entity_alignments_json', Text, nullable=False, server_default=text("'[]'")),
    Column('relation_rules_json', Text, nullable=False, server_default=text("'[]'")),
    Column('created_at', Text, nullable=False),
    Column('is_delta', BigInt, nullable=False, server_default=text('0')),
    Column('model_fingerprint', Text),
    UniqueConstraint('project_id', 'version'),
)
schema_vectors = Table("schema_vectors", metadata,
    Column('project_id', Text, primary_key=True),
    Column('entity', Text, primary_key=True),
    Column('model', Text, nullable=False),
    Column('fingerprint', Text, nullable=False),
    Column('document', Text, nullable=False),
    Column('vector_json', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
project_vocabulary_terms = Table("project_vocabulary_terms", metadata,
    Column('project_id', Text, primary_key=True),
    Column('term_id', Text, primary_key=True),
    Column('entity', Text, nullable=False),
    Column('entity_label', Text, nullable=False),
    Column('property', Text, nullable=False),
    Column('property_label', Text, nullable=False),
    Column('source_id', Text, nullable=False),
    Column('source_name', Text, nullable=False),
    Column('source_table', Text, nullable=False),
    Column('source_column', Text, nullable=False),
    Column('value', Text, nullable=False),
    Column('normalized_value', Text, nullable=False),
    Column('occurrences', BigInt, nullable=False, server_default=text('1')),
    Column('embedding_model', Text),
    Column('fingerprint', Text, nullable=False),
    Column('vector_json', Text),
    Column('updated_at', Text, nullable=False),
    UniqueConstraint('project_id', 'source_id', 'entity', 'property', 'value'),
)
reusable_resources = Table("reusable_resources", metadata,
    Column('id', Text, primary_key=True),
    Column('name', Text, nullable=False),
    Column('description', Text),
    Column('owner_user_id', Text, nullable=False),
    Column('visibility_scope', Text, nullable=False),
    Column('visibility_project_id', Text),
    Column('source_project_id', Text),
    Column('package_json', Text, nullable=False),
    Column('version', BigInt, nullable=False, server_default=text('1')),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
entity_alignments = Table("entity_alignments", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('source_entity', Text, nullable=False),
    Column('target_entity', Text, nullable=False),
    Column('source_column', Text, nullable=False),
    Column('target_column', Text, nullable=False),
    Column('relation_type', Text, nullable=False),
    Column('label', Text, nullable=False),
    Column('normalization_rule', Text, nullable=False, server_default=text("'exact'")),
    Column('created_at', Text, nullable=False),
    UniqueConstraint('project_id', 'source_entity', 'target_entity'),
)
entity_alignment_audit_events = Table("entity_alignment_audit_events", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('alignment_id', Text, nullable=False),
    Column('action', Text, nullable=False),
    Column('alignment_json', Text, nullable=False),
    Column('created_at', Text, nullable=False),
)
relation_rules = Table("relation_rules", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('source_entity', Text, nullable=False),
    Column('relation_name', Text, nullable=False),
    Column('target_entity', Text, nullable=False),
    Column('source_column', Text, nullable=False),
    Column('target_column', Text, nullable=False),
    Column('display_property', Text),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
    UniqueConstraint('project_id', 'source_entity', 'relation_name'),
)
query_audit_events = Table("query_audit_events", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('query_kind', Text, nullable=False),
    Column('mapping_version_id', Text),
    Column('sources_json', Text, nullable=False),
    Column('plan_json', Text, nullable=False),
    Column('result_count', BigInt),
    Column('duration_ms', BigInt, nullable=False),
    Column('error', Text),
    Column('created_at', Text, nullable=False),
)
graph_edit_audit_events = Table("graph_edit_audit_events", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('entity', Text, nullable=False),
    Column('source_id', Text, nullable=False),
    Column('changed_fields_json', Text, nullable=False),
    Column('created_at', Text, nullable=False),
)
document_pipelines = Table("document_pipelines", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('name', Text, nullable=False),
    Column('definition_json', Text, nullable=False),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
document_pipeline_runs = Table("document_pipeline_runs", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('pipeline_id', Text, nullable=False),
    Column('status', Text, nullable=False),
    Column('input_json', Text, nullable=False),
    Column('output_json', Text, nullable=False),
    Column('error', Text),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
automation_flows = Table("automation_flows", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('name', Text, nullable=False),
    Column('definition_json', Text, nullable=False),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
    Column('enabled', BigInt, nullable=False, server_default=text('0')),
    Column('owner_user_id', Text),
    Column('next_run_at', Text),
)
automation_flow_runs = Table("automation_flow_runs", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('flow_id', Text, nullable=False),
    Column('status', Text, nullable=False),
    Column('trigger_type', Text, nullable=False),
    Column('input_json', Text, nullable=False),
    Column('output_json', Text, nullable=False),
    Column('error', Text),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
    Column('actor_user_id', Text),
)
automation_notifications = Table("automation_notifications", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('flow_id', Text, nullable=False),
    Column('run_id', Text, nullable=False),
    Column('dedupe_key', Text, nullable=False),
    Column('title', Text, nullable=False),
    Column('message', Text, nullable=False),
    Column('source_entity', Text),
    Column('source_record_id', Text),
    Column('status', Text, nullable=False, server_default=text("'unread'")),
    Column('created_at', Text, nullable=False),
    UniqueConstraint('project_id', 'dedupe_key'),
)
notifications = Table("notifications", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text),
    Column('source_module', Text, nullable=False),
    Column('event_type', Text, nullable=False),
    Column('flow_id', Text),
    Column('run_id', Text),
    Column('dedupe_key', Text, nullable=False),
    Column('title', Text, nullable=False),
    Column('message', Text, nullable=False),
    Column('source_entity', Text),
    Column('source_record_id', Text),
    Column('link', Text),
    Column('severity', Text, nullable=False, server_default=text("'info'")),
    Column('legacy_status', Text, nullable=False, server_default=text("'unread'")),
    Column('created_at', Text, nullable=False),
    UniqueConstraint('project_id', 'source_module', 'dedupe_key'),
)
notification_reads = Table("notification_reads", metadata,
    Column('notification_id', Text, primary_key=True),
    Column('user_id', Text, primary_key=True),
    Column('read_at', Text, nullable=False),
)
automation_google_connections = Table("automation_google_connections", metadata,
    Column('project_id', Text, primary_key=True),
    Column('user_id', Text, primary_key=True),
    Column('account_email', Text),
    Column('scopes_json', Text, nullable=False),
    Column('refresh_token_encrypted', Text, nullable=False),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
automation_oauth_states = Table("automation_oauth_states", metadata,
    Column('state_hash', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('user_id', Text, nullable=False),
    Column('scopes_json', Text, nullable=False),
    Column('expires_at', Text, nullable=False),
    Column('created_at', Text, nullable=False),
)
automation_approvals = Table("automation_approvals", metadata,
    Column('id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('flow_id', Text, nullable=False),
    Column('run_id', Text, nullable=False),
    Column('node_id', Text, nullable=False),
    Column('status', Text, nullable=False),
    Column('payload_json', Text, nullable=False),
    Column('reviewed_by', Text),
    Column('created_at', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
automation_webhook_secrets = Table("automation_webhook_secrets", metadata,
    Column('flow_id', Text, primary_key=True),
    Column('project_id', Text, nullable=False),
    Column('token_hash', Text, nullable=False),
    Column('created_at', Text, nullable=False),
)
automation_change_snapshots = Table("automation_change_snapshots", metadata,
    Column('project_id', Text, primary_key=True),
    Column('flow_id', Text, primary_key=True),
    Column('node_id', Text, primary_key=True),
    Column('record_id', Text, primary_key=True),
    Column('content_hash', Text, nullable=False),
    Column('updated_at', Text, nullable=False),
)
automation_change_checkpoints = Table("automation_change_checkpoints", metadata,
    Column('project_id', Text, primary_key=True),
    Column('flow_id', Text, primary_key=True),
    Column('node_id', Text, primary_key=True),
    Column('initialized_at', Text, nullable=False),
)


# SQLite declared ``email TEXT NOT NULL UNIQUE COLLATE NOCASE``. A unique
# index on lower(email) keeps sign-in e-mail addresses case-insensitive on
# both databases.
Index("uq_users_email_lower", func.lower(users.c.email), unique=True)
Index("idx_user_source_profiles_owner", user_source_profiles.c.owner_user_id, user_source_profiles.c.updated_at.desc())
Index("idx_user_sessions_expires_at", user_sessions.c.expires_at)
Index("idx_team_invitations_pending", team_invitations.c.team_id, team_invitations.c.email, team_invitations.c.status)
Index("idx_schema_vectors_project_model", schema_vectors.c.project_id, schema_vectors.c.model)
Index("idx_project_vocabulary_lookup", project_vocabulary_terms.c.project_id, project_vocabulary_terms.c.normalized_value)
Index("idx_project_vocabulary_entity", project_vocabulary_terms.c.project_id, project_vocabulary_terms.c.entity, project_vocabulary_terms.c.property)
Index("idx_reusable_resources_scope", reusable_resources.c.visibility_scope, reusable_resources.c.visibility_project_id, reusable_resources.c.updated_at.desc())
Index("idx_notifications_project_created", notifications.c.project_id, notifications.c.created_at.desc())
Index("idx_source_profiles_project_updated", source_profiles.c.project_id, source_profiles.c.updated_at.desc(), source_profiles.c.id)
Index("idx_ingestion_jobs_project_started", ingestion_jobs.c.project_id, ingestion_jobs.c.started_at.desc())


def upgrade() -> None:
    bind = op.get_bind()
    metadata.create_all(bind, checkfirst=True)

    # Databases created by the earlier start-up code may predate some columns
    # or indexes; add what is missing so every database ends up identical.
    inspector = inspect(bind)
    for table in metadata.sorted_tables:
        existing_columns = {column["name"] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name not in existing_columns:
                op.add_column(table.name, column._copy())
        for index in table.indexes:
            op.execute(CreateIndex(index, if_not_exists=True))


def downgrade() -> None:
    metadata.drop_all(op.get_bind())
