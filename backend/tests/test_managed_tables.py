import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from app.adapters.source_adapter import create_source_adapter
from app.core import database
from app.repositories.platform_state import PlatformStateRepository
from app.services.managed_tables import ManagedTableStore, document_pipeline_schema
from app.services.prepared_dataset import create_prepared_dataset

ROWS = [
    {"code": "A-1", "name": "Oscilloscope", "quantity": 2, "price": 1500.5},
    {"code": "A-2", "name": "oscilloscope probe", "quantity": 10, "price": 20.0},
    {"code": "A-3", "name": "Multimeter", "quantity": None, "price": 99.9},
]


def prepare(root: Path, project_id: str, store):
    dataset_id = str(uuid.uuid4())
    metadata = create_prepared_dataset(
        root, project_id, dataset_id, entity="Asset", table="assets", rows=ROWS,
        source={"name": "assets.xlsx"}, transformations=[], key_strategy="source",
        identity_columns=["code"], store=store,
    )
    with patch("app.core.config.PROJECT_IMPORT_ROOT", root):
        adapter = create_source_adapter("prepared_dataset", {"project_id": project_id, "dataset_id": dataset_id})
    return dataset_id, metadata, adapter


class PreparedDatasetContractMixin:
    """The same expectations hold whichever database stores the dataset."""

    store = None

    def check_contract(self, adapter):
        self.assertFalse(adapter.supports_updates)
        self.assertEqual(adapter.source_type, "prepared_dataset")
        schema = adapter.inspect_schema()
        self.assertEqual([table["name"] for table in schema["tables"]], ["assets"])
        self.assertEqual(schema["tables"][0]["row_count"], 3)
        self.assertEqual(adapter.table_columns("assets"), {"platform_id", "code", "name", "quantity", "price"})
        rows = sorted(adapter.read_rows("assets"), key=lambda row: row["code"])
        self.assertEqual([row["quantity"] for row in rows], [2, 10, None])
        self.assertEqual(rows[0]["price"], 1500.5)
        self.assertEqual(len(list(adapter.iter_rows("assets", batch_size=2))), 3)
        # Search ignores case, as SQLite LIKE does.
        self.assertEqual(len(adapter.search_rows("assets", {"name"}, "OSCILLO")), 2)
        # Keys arrive from other sources as text; non-numeric keys simply do not match.
        fetched = adapter.fetch_rows("assets", columns={"code"}, key_column="quantity", keys={"2", "10", "n/a"})
        self.assertEqual(sorted(row["code"] for row in fetched), ["A-1", "A-2"])
        self.assertEqual(adapter.count_rows("assets", primary_key="platform_id", key_column="quantity", keys={"10", "x"}), 1)
        self.assertEqual(adapter.count_rows("assets", primary_key="platform_id", filters=[{"column": "name", "operator": "LIKE", "value": "multi"}]), 1)
        self.assertEqual(adapter.find_rows("assets", "quantity", "not-a-number"), [])
        self.assertEqual(adapter.find_rows("assets", "code", "A-3")[0]["name"], "Multimeter")
        grouped = adapter.group_count_rows("assets", primary_key="platform_id", group_column="code", keys={"A-1", "A-2"})
        self.assertEqual(grouped, {"A-1": 1, "A-2": 1})
        values = adapter.group_value_counts("assets", primary_key="platform_id", group_column="quantity")
        self.assertEqual(sum(item["count"] for item in values), 3)
        page = adapter.query_rows("assets", columns={"code", "quantity"}, order_by=("code", "DESC"), limit=2)
        self.assertEqual([row["code"] for row in page], ["A-3", "A-2"])
        self.assertEqual(adapter.values("assets", "code"), {"A-1", "A-2", "A-3"})
        self.assertEqual(adapter.duplicate_keys("assets", "code")["duplicate_key_count"], 0)
        with self.assertRaises(NotImplementedError):
            adapter.update_row("assets", "platform_id", rows[0]["platform_id"], {"name": "x"})


class SqlitePreparedDatasetTests(PreparedDatasetContractMixin, unittest.TestCase):
    def test_dataset_is_a_sqlite_file_without_a_store(self):
        with tempfile.TemporaryDirectory() as directory:
            root, project_id = Path(directory), str(uuid.uuid4())
            dataset_id, metadata, adapter = prepare(root, project_id, None)
            self.assertEqual(metadata["storage"], "sqlite")
            self.assertTrue((root / project_id / "prepared_datasets" / dataset_id / "dataset.sqlite").is_file())
            self.check_contract(adapter)


@unittest.skipUnless(os.getenv("SOGAVKG_TEST_DATABASE_URL"), "needs SOGAVKG_TEST_DATABASE_URL (PostgreSQL)")
class PostgresManagedTableTests(PreparedDatasetContractMixin, unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.repository = PlatformStateRepository(self.root / "platform.db")
        self.store = ManagedTableStore(self.repository.database.url)

    def tearDown(self):
        self.directory.cleanup()

    def test_prepared_dataset_lives_in_its_own_schema_and_honours_the_contract(self):
        project_id = str(uuid.uuid4())
        dataset_id, metadata, adapter = prepare(self.root, project_id, self.store)
        self.assertEqual(metadata["storage"], "postgresql")
        dataset_directory = self.root / project_id / "prepared_datasets" / dataset_id
        self.assertFalse((dataset_directory / "dataset.sqlite").exists())
        self.assertEqual(json.loads((dataset_directory / "metadata.json").read_text())["schema"], metadata["schema"])
        self.check_contract(adapter)
        # Platform tables never show through a dataset's schema.
        self.assertNotIn("users", {table["name"] for table in adapter.inspect_schema()["tables"]})

    def test_deleting_the_project_drops_its_schemas(self):
        project_id = str(uuid.uuid4())
        _, metadata, adapter = prepare(self.root, project_id, self.store)
        other_project = str(uuid.uuid4())
        _, _, other = prepare(self.root, other_project, self.store)
        self.assertEqual(self.store.drop_project(project_id), 1)
        with self.store.database.connect() as connection:
            remaining = connection.execute("SELECT schema_name FROM pg_namespace JOIN information_schema.schemata s ON s.schema_name = nspname WHERE nspname = ?", (metadata["schema"],)).fetchall()
        self.assertEqual(remaining, [])
        self.assertEqual(len(other.read_rows("assets")), 3)

    def test_document_records_table_supports_edits_and_republishing(self):
        project_id = str(uuid.uuid4())
        schema = document_pipeline_schema(project_id, "pipeline-1")
        columns = [("id", "INTEGER"), ("document_name", "TEXT"), ("chunk_index", "INTEGER"), ("linked_target_key", "TEXT"), ("title", "TEXT")]
        for batch in ([["a.pdf", 0, 7, "第一段"]], [["b.pdf", 1, None, "第二段"]]):
            self.store.create_table(schema=schema, project_id=project_id, kind="document_pipeline", owner_id="pipeline-1",
                                    table="document_records", columns=columns, primary_key="id", identity_column="id",
                                    rows=batch, if_not_exists=True)
        with patch.object(database, "_active_platform_url", self.repository.database.url):
            adapter = create_source_adapter("sqlite", {"managed_schema": schema, "managed_table": "document_records"})
        self.assertTrue(adapter.supports_updates)
        rows = sorted(adapter.read_rows("document_records"), key=lambda row: row["id"])
        self.assertEqual([row["id"] for row in rows], [1, 2])
        self.assertEqual(rows[0]["linked_target_key"], "7")
        updated = adapter.update_row("document_records", "id", 2, {"title": "修正"}, expected={"linked_target_key": None})
        self.assertEqual(updated["title"], "修正")
        with self.assertRaises(LookupError):
            adapter.update_row("document_records", "id", 2, {"title": "again"}, expected={"title": "第二段"})
