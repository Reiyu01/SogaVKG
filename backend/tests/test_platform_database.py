import sqlite3
import unittest.mock
import tempfile
import unittest
from pathlib import Path

import pytest

from app.core.database import normalize_database_url, platform_database_url, sqlite_url, to_postgres_sql
from app.repositories.platform_state import PlatformStateRepository


class PostgresSqlTranslationTests(unittest.TestCase):
    def test_placeholders_become_psycopg_parameters(self):
        self.assertEqual(to_postgres_sql("SELECT * FROM users WHERE id=? AND role=?"), "SELECT * FROM users WHERE id=%s AND role=%s")

    def test_question_marks_and_percent_signs_inside_literals_are_preserved(self):
        self.assertEqual(
            to_postgres_sql("SELECT '/automation?project_id=' || project_id, '100%' FROM t WHERE a=?"),
            "SELECT '/automation?project_id=' || project_id, '100%%' FROM t WHERE a=%s",
        )

    def test_like_keeps_sqlite_case_insensitivity(self):
        self.assertEqual(
            to_postgres_sql("SELECT 1 FROM t WHERE LOWER(name) LIKE LOWER(?) ESCAPE '!' AND likes=1"),
            "SELECT 1 FROM t WHERE LOWER(name) ILIKE LOWER(%s) ESCAPE '!' AND likes=1",
        )

    def test_quoted_identifiers_are_left_alone(self):
        self.assertEqual(to_postgres_sql('DELETE FROM "odd?name" WHERE project_id=?'), 'DELETE FROM "odd?name" WHERE project_id=%s')


class DatabaseUrlTests(unittest.TestCase):
    def test_paths_and_plain_postgres_urls_are_normalized(self):
        self.assertEqual(sqlite_url(Path("/tmp/state.db")), "sqlite:////tmp/state.db")
        self.assertEqual(
            normalize_database_url("postgresql://user:secret@db:5432/sogavkg"),
            "postgresql+psycopg://user:secret@db:5432/sogavkg",
        )

    def test_unset_environment_keeps_the_sqlite_file(self):
        with unittest.mock.patch.dict("os.environ", {"SOGAVKG_DATABASE_URL": ""}):
            self.assertEqual(platform_database_url(Path("/data/platform_state.db")), "sqlite:////data/platform_state.db")


class PlatformRepositoryPortabilityTests(unittest.TestCase):
    def test_email_lookup_and_uniqueness_ignore_case(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            user = {"id": "u1", "email": "Ada@Example.com", "display_name": "Ada", "password_hash": "x", "created_at": "2026-01-01T00:00:00+00:00"}
            self.assertIsNotNone(repository.create_user(user))
            self.assertEqual(repository.get_user_by_email("ada@example.COM")["id"], "u1")
            self.assertIsNone(repository.create_user({**user, "id": "u2", "email": "ADA@example.com"}))
            # The failed insert must not poison later work on the same database.
            self.assertIsNotNone(repository.create_user({**user, "id": "u3", "email": "grace@example.com"}))

    def test_deleting_a_project_removes_rows_from_every_project_table(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            repository.create_project({"id": "p1", "name": "One"})
            repository.create_project({"id": "p2", "name": "Two"})
            for project_id in ("p1", "p2"):
                repository.save_source({"id": f"s-{project_id}", "project_id": project_id, "name": "S", "source_type": "sqlite", "config": {"path": "/x.db"}})
            repository.delete_project("p1")
            self.assertIsNone(repository.get_source("s-p1"))
            self.assertIsNotNone(repository.get_source("s-p2"))

    def test_project_activity_and_source_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            repository.create_project({"id": "p1", "name": "One"})
            repository.save_source({"id": "s1", "project_id": "p1", "name": "S", "source_type": "sqlite", "config": {"path": "/x.db"}})
            self.assertEqual(repository.count_sources_by_project(), {"p1": 1})
            self.assertIn("p1", repository.latest_activity_by_project())


@pytest.mark.sqlite_only
class LegacySqliteUpgradeTests(unittest.TestCase):
    """A platform_state.db made by the pre-Alembic start-up code upgrades in place."""

    def test_existing_database_gains_missing_columns_and_keeps_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.db"
            with sqlite3.connect(path) as connection:
                connection.executescript(
                    """
                    CREATE TABLE source_profiles (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, source_type TEXT NOT NULL,
                        config_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                    );
                    INSERT INTO source_profiles VALUES ('legacy', 'Old source', 'sqlite', '{"path": "/old.db"}', '2025-01-01', '2025-01-01');
                    CREATE TABLE users (
                        id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE, display_name TEXT NOT NULL,
                        password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user', active INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL
                    );
                    INSERT INTO users VALUES ('u1', 'Old@Example.com', 'Old', 'x', 'admin', 1, '2025-01-01');
                    """
                )
            repository = PlatformStateRepository(path)
            source = repository.get_source("legacy")
            self.assertEqual(source["config"]["path"], "/old.db")
            self.assertTrue(source["active"])
            self.assertEqual(repository.get_user_by_email("old@example.com")["id"], "u1")
            with sqlite3.connect(path) as connection:
                columns = [row[1] for row in connection.execute("PRAGMA table_info(source_profiles)")]
                self.assertIn("project_id", columns)
                self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0002_managed_table_schemas")
            # Opening again is a no-op.
            PlatformStateRepository(path)


if __name__ == "__main__":
    unittest.main()
