import importlib.util
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.core import database
from app.repositories.platform_state import PlatformStateRepository

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrate_platform_state_to_postgres.py"
spec = importlib.util.spec_from_file_location("migrate_platform_state_to_postgres", SCRIPT)
migrate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migrate)


@unittest.skipUnless(os.getenv("SOGAVKG_TEST_DATABASE_URL"), "needs SOGAVKG_TEST_DATABASE_URL (PostgreSQL)")
class MigratePlatformStateTests(unittest.TestCase):
    def seed(self, directory: Path) -> Path:
        path = directory / "platform_state.db"
        # The repository is constructed on the raw SQLite URL so it bypasses the
        # PostgreSQL test mapping and really writes a SQLite file.
        repository = PlatformStateRepository(database.sqlite_url(path))
        repository.create_user({"id": "u1", "email": "Ada@example.com", "display_name": "艾達", "password_hash": "h", "created_at": "2026-01-01"})
        repository.create_project({"id": "p1", "name": "專案 100%", "owner_user_id": "u1"})
        repository.save_source({"id": "s1", "project_id": "p1", "name": "S", "source_type": "sqlite", "config": {"path": "/x.db"}})
        repository.create_mapping_version("p1", [{"entity": "Asset"}])
        repository.create_mapping_version("p1", [{"entity": "Asset"}, {"entity": "Ticket"}])
        return path

    def test_copies_every_row_and_the_application_reads_it_back(self):
        with tempfile.TemporaryDirectory() as directory:
            source = self.seed(Path(directory))
            target = database.normalize_database_url(Path(directory) / "target")
            self.assertEqual(migrate.main(["--sqlite", str(source), "--target", target]), 0)
            migrated = PlatformStateRepository(target)
            self.assertEqual(migrated.get_project("p1")["name"], "專案 100%")
            self.assertEqual(migrated.get_user_by_email("ada@EXAMPLE.com")["id"], "u1")
            self.assertEqual(migrated.get_mapping_version("p1", 2)["mappings"], [{"entity": "Asset"}, {"entity": "Ticket"}])
            self.assertEqual(migrated.create_mapping_version("p1", [{"entity": "Asset"}])["version"], 3)
            # A second run refuses to write into a database that already has data.
            self.assertEqual(migrate.main(["--sqlite", str(source), "--target", target]), 1)

    def test_preflight_blocks_rows_postgresql_would_reject(self):
        with tempfile.TemporaryDirectory() as directory:
            source = self.seed(Path(directory))
            with sqlite3.connect(source) as connection:
                connection.execute("UPDATE source_profiles SET active='yes' WHERE id='s1'")
            target = database.normalize_database_url(Path(directory) / "target")
            self.assertEqual(migrate.main(["--sqlite", str(source), "--target", target, "--check"]), 2)
            self.assertEqual(migrate.main(["--sqlite", str(source), "--target", target]), 2)
            self.assertIsNone(PlatformStateRepository(target).get_project("p1"))


@unittest.skipUnless(os.getenv("SOGAVKG_TEST_DATABASE_URL"), "needs SOGAVKG_TEST_DATABASE_URL (PostgreSQL)")
class MigratePlatformDataTablesTests(unittest.TestCase):
    def test_prepared_datasets_and_document_records_move_to_postgresql(self):
        import uuid
        from unittest.mock import patch

        from app.adapters.source_adapter import create_source_adapter
        from app.services.prepared_dataset import create_prepared_dataset

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            import_root, data_dir = root / "imports", root / "data"
            source_db = root / "platform_state.db"
            sqlite_repository = PlatformStateRepository(database.sqlite_url(source_db))
            project_id, dataset_id = str(uuid.uuid4()), str(uuid.uuid4())
            sqlite_repository.create_project({"id": project_id, "name": "Demo"})
            create_prepared_dataset(import_root, project_id, dataset_id, entity="Asset", table="assets",
                                    rows=[{"code": "A-1", "qty": 3}, {"code": "A-2", "qty": None}], source={"name": "a.xlsx"},
                                    transformations=[], key_strategy="source", identity_columns=["code"])
            sqlite_repository.save_source({"id": "prepared-1", "project_id": project_id, "name": "P", "source_type": "prepared_dataset",
                                           "config": {"project_id": project_id, "dataset_id": dataset_id}})
            pipeline_db = data_dir / "document_pipelines" / project_id / "pipe-1.sqlite3"
            pipeline_db.parent.mkdir(parents=True)
            with sqlite3.connect(pipeline_db) as connection:
                connection.execute('CREATE TABLE "document_records" (id INTEGER PRIMARY KEY, document_name TEXT, chunk_index INTEGER, source_excerpt TEXT, linked_target_key, alignment_status TEXT, "title" TEXT)')
                connection.execute("INSERT INTO document_records (document_name, chunk_index, linked_target_key, title) VALUES ('a.pdf', 0, 42, '標題')")
            sqlite_repository.save_source({"id": "document-pipe-1", "project_id": project_id, "name": "D", "source_type": "sqlite",
                                           "config": {"path": str(pipeline_db)}})
            sqlite_repository.save_source({"id": "own", "project_id": project_id, "name": "Own", "source_type": "sqlite",
                                           "config": {"path": str(root / "customer.db")}})

            target = database.normalize_database_url(root / "target")
            self.assertEqual(migrate.main(["--sqlite", str(source_db), "--target", target,
                                           "--import-root", str(import_root), "--data-dir", str(data_dir)]), 0)
            migrated = PlatformStateRepository(target)
            with patch("app.core.config.PROJECT_IMPORT_ROOT", import_root):
                dataset = create_source_adapter("prepared_dataset", migrated.get_source("prepared-1")["config"])
                self.assertEqual(sorted(row["code"] for row in dataset.read_rows("assets")), ["A-1", "A-2"])
                self.assertEqual(dataset.path.split(":")[0], "postgresql")
                documents = create_source_adapter("sqlite", migrated.get_source("document-pipe-1")["config"])
                self.assertEqual(documents.read_rows("document_records")[0]["title"], "標題")
                self.assertEqual(migrated.get_source("own")["config"], {"path": str(root / "customer.db")})
                # New records continue numbering after the copied ones.
                documents.store.create_table(schema=documents.schema, project_id=project_id, kind="document_pipeline", owner_id="pipe-1",
                                             table="document_records", columns=[("id", "INTEGER"), ("title", "TEXT")],
                                             primary_key="id", identity_column="id", rows=[["second"]], if_not_exists=True)
                self.assertEqual(sorted(row["id"] for row in documents.read_rows("document_records")), [1, 2])

                # Switching back to SQLite still opens the original files.
                PlatformStateRepository(database.sqlite_url(source_db))
                fallback = create_source_adapter("prepared_dataset", {"project_id": project_id, "dataset_id": dataset_id})
                self.assertEqual(len(fallback.read_rows("assets")), 2)

            # A second data-only run has nothing left to copy.
            self.assertEqual(migrate.main(["--target", target, "--data-only", "--import-root", str(import_root), "--data-dir", str(data_dir)]), 0)


class MigrationScriptImportTests(unittest.TestCase):
    def test_script_imports_cleanly_in_a_fresh_process(self):
        # The test process has already imported most of app, which hid a circular
        # import the script hit when run on its own.
        import subprocess
        import sys

        result = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, cwd=SCRIPT.parents[1])
        self.assertEqual(result.returncode, 0, result.stderr)
