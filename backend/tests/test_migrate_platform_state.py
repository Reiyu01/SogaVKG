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
