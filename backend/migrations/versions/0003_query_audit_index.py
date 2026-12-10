"""Index query audit events by project and time.

Every AI query writes one ``query_audit_events`` row and the audit page reads a
project's newest rows. Without an index that read sorts the whole table, which
keeps growing.

Revision ID: 0003_query_audit_index
Revises: 0002_managed_table_schemas
"""

from alembic import op


revision = "0003_query_audit_index"
down_revision = "0002_managed_table_schemas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "idx_query_audit_events_project_created",
        "query_audit_events",
        ["project_id", "created_at"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("idx_query_audit_events_project_created", table_name="query_audit_events", if_exists=True)
