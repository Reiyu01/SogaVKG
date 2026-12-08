"""Registry of PostgreSQL schemas that hold platform-managed data tables.

Prepared datasets and published document-pipeline records are written into
their own schema when the platform database is PostgreSQL. This table records
which project owns each schema so deleting a project or a source can drop it.
On SQLite the table exists but stays empty.

Revision ID: 0002_managed_table_schemas
Revises: 0001_baseline
"""

from alembic import op
import sqlalchemy as sa


revision = "0002_managed_table_schemas"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "managed_table_schemas",
        sa.Column("schema_name", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index("idx_managed_table_schemas_project", "managed_table_schemas", ["project_id"])


def downgrade() -> None:
    op.drop_index("idx_managed_table_schemas_project", table_name="managed_table_schemas")
    op.drop_table("managed_table_schemas")
