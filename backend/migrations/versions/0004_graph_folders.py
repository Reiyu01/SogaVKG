"""Graph folders and concept display edit audit.

People can group concept nodes on the knowledge graph into their own folders,
much like database schemas. A folder can be empty, so folders live in their own
table instead of the Mapping YAML; ``graph_folder_members`` records which folder
holds each concept. A concept without a row stays in the group derived from its
Mapping (``metadata.graph_group``).

``concept_display_audit_events`` records quick edits of a concept's display
name, description and field display names made from the graph.

Revision ID: 0004_graph_folders
Revises: 0003_query_audit_index
"""

from alembic import op
import sqlalchemy as sa


revision = "0004_graph_folders"
down_revision = "0003_query_audit_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "graph_folders",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("idx_graph_folders_project", "graph_folders", ["project_id"])
    op.create_table(
        "graph_folder_members",
        sa.Column("project_id", sa.Text(), primary_key=True),
        sa.Column("entity", sa.Text(), primary_key=True),
        sa.Column("folder_id", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("idx_graph_folder_members_folder", "graph_folder_members", ["folder_id"])
    op.create_table(
        "concept_display_audit_events",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text()),
        sa.Column("changes_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index("idx_concept_display_audit_project_created", "concept_display_audit_events", ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index("idx_concept_display_audit_project_created", table_name="concept_display_audit_events")
    op.drop_table("concept_display_audit_events")
    op.drop_index("idx_graph_folder_members_folder", table_name="graph_folder_members")
    op.drop_table("graph_folder_members")
    op.drop_index("idx_graph_folders_project", table_name="graph_folders")
    op.drop_table("graph_folders")
