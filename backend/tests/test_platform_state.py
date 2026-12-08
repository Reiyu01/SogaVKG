import tempfile
import unittest
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from app.repositories.platform_state import PlatformStateRepository


class PlatformStateRepositoryTests(unittest.TestCase):
    @pytest.mark.sqlite_only
    def test_notification_reads_do_not_compete_for_the_write_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.db"
            repository = PlatformStateRepository(path)
            repository.create_project({"id": "project", "name": "Demo"})
            repository.create_automation_notification({
                "id": "legacy", "project_id": "project", "flow_id": "flow", "run_id": "run",
                "dedupe_key": "dedupe", "title": "Notice", "message": "Created by the legacy writer",
            })
            with sqlite3.connect(path) as writer:
                writer.execute("BEGIN IMMEDIATE")
                notifications = repository.list_notifications("reader", ["project"])
                self.assertEqual([notice["id"] for notice in notifications], ["legacy"])
                self.assertEqual(repository.count_unread_notifications("reader", ["project"]), 1)

    def test_source_profiles_and_jobs_survive_repository_recreation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.db"
            repository = PlatformStateRepository(path)
            repository.save_source({
                "id": "source-1",
                "name": "Example source",
                "source_type": "sqlite",
                "config": {"path": "/data/example.db"},
            })
            repository.create_job({
                "id": "job-1", "status": "pending", "logs": [], "error": None,
                "source_id": "source-1", "started_at": "2026-01-01T00:00:00+00:00",
                "finished_at": None,
            })

            reopened = PlatformStateRepository(path)

            self.assertEqual(reopened.get_source("source-1")["config"]["path"], "/data/example.db")
            self.assertEqual(reopened.get_job("job-1")["source_id"], "source-1")

    def test_job_persists_mapping_version_used_for_a_build(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            repository.create_project({"id": "project-1", "name": "Demo"})
            version = repository.create_mapping_version("project-1", [{"entity": "Asset"}])
            repository.create_job({
                "id": "job-1", "project_id": "project-1", "status": "done", "logs": [], "error": None,
                "source_id": "source-1", "started_at": "2026-01-01T00:00:00+00:00", "finished_at": None,
                "mapping_version_id": version["id"],
            })
            self.assertEqual(repository.get_job("job-1")["mapping_version_id"], "project-1:v1")

    def test_identity_alignment_audit_and_mapping_version_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            repository.create_project({"id": "project-1", "name": "Demo"})
            alignment = repository.save_entity_alignment({"id": "alignment-1", "project_id": "project-1", "source_entity": "Asset", "target_entity": "SheetAsset", "source_column": "code", "target_column": "code"})
            version = repository.create_mapping_version("project-1", [{"entity": "Asset"}], [alignment])
            repository.delete_entity_alignment("project-1", "alignment-1")
            snapshot = repository.get_mapping_version("project-1", version["version"])
            self.assertEqual(snapshot["entity_alignments"], [alignment])
            self.assertEqual([event["action"] for event in repository.list_entity_alignment_audit_events("project-1")], ["deleted", "created"])

    @pytest.mark.sqlite_only
    def test_mapping_versions_restore_deltas_and_previous_checkpoints(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.db"
            repository = PlatformStateRepository(path)
            original = [{"entity": "Asset", "description": "unchanged"}, {"entity": "Old"}]
            repository.create_mapping_version("project", original)
            mapping = [{"entity": "New"}, original[0]]
            repository.create_mapping_version("project", mapping, expected_version=1)
            for number in range(3, 35):
                updated = [{"entity": "New", "label": str(number)}, original[0]]
                repository.create_mapping_version("project", updated)

            with sqlite3.connect(path) as connection:
                delta, is_delta = connection.execute(
                    "SELECT mappings_json, is_delta FROM mapping_versions WHERE version=2",
                ).fetchone()
                self.assertEqual(is_delta, 1)
                self.assertEqual(json.loads(delta), {
                    "upserts": [{"entity": "New"}], "removed": ["Old"], "order": ["New", "Asset"],
                })
                self.assertEqual(connection.execute(
                    "SELECT is_delta FROM mapping_versions WHERE version=33",
                ).fetchone()[0], 0)
            self.assertEqual(repository.get_mapping_version("project", 1)["mappings"], original)
            self.assertEqual(repository.get_mapping_version("project", 2)["mappings"], mapping)
            self.assertEqual(repository.get_mapping_version("project", 34)["mappings"], updated)
            with self.assertRaisesRegex(ValueError, "changed during publication"):
                repository.create_mapping_version("project", [], expected_version=33)

    def test_query_audit_preserves_plan_and_not_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            repository.create_project({"id": "project-1", "name": "Demo"})
            repository.record_query_audit_event({"project_id": "project-1", "query_kind": "semantic", "sources": ["Asset", "Category"], "plan": {"entity": "Asset"}, "result_count": 1, "duration_ms": 12})
            event = repository.list_query_audit_events("project-1")[0]
            self.assertEqual(event["plan"], {"entity": "Asset"})
            self.assertEqual(event["sources"], ["Asset", "Category"])

    def test_legacy_relation_rules_are_not_copied_into_new_mapping_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            repository.create_project({"id": "project-1", "name": "Demo"})
            rule = repository.save_relation_rule({
                "id": "rule-1", "project_id": "project-1", "source_entity": "Asset",
                "relation_name": "category", "target_entity": "Category",
                "source_column": "category_id", "target_column": "id", "display_property": "name",
            })
            version = repository.create_mapping_version("project-1", [{"entity": "Asset"}])
            self.assertEqual(repository.list_relation_rules("project-1"), [rule])
            self.assertEqual(repository.get_mapping_version("project-1", version["version"])["relation_rules"], [])

    def test_job_result_serializes_postgres_decimal_values(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = PlatformStateRepository(Path(directory) / "platform.db")
            repository.create_job({
                "id": "job-decimal", "status": "done", "logs": [], "error": None,
                "started_at": "2026-01-01T00:00:00+00:00", "finished_at": "2026-01-01T00:01:00+00:00",
                "result": {"sample": {"amount": Decimal("12.50")}},
            })
            self.assertEqual(repository.get_job("job-decimal")["result"]["sample"]["amount"], "12.50")


if __name__ == "__main__":
    unittest.main()
