import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_service import MappingService
from app.services.graph_projection import GraphProjectionService
from app.adapters.google_sheets_source_adapter import GoogleSheetsSourceAdapter
from app.adapters.source_adapter import SQLiteSourceAdapter

# Import routes without opening the user's platform database.
with patch("app.repositories.platform_state.PlatformStateRepository"):
    from app.api import builder


class WorkspaceAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = PlatformStateRepository(self.root / "state.db")
        self.state.create_project({"id": "p", "name": "Domain-independent project"})
        self.state.create_project({"id": "q", "name": "Other project"})
        for name, value in (("state_repository", self.state), ("PROJECT_MAPPING_ROOT", self.root)):
            patcher = patch.object(builder, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.db = self.root / "records.db"
        with sqlite3.connect(self.db) as connection:
            connection.executescript("CREATE TABLE records (id INTEGER PRIMARY KEY, title TEXT); INSERT INTO records VALUES (1, 'Example');")
        self.state.save_source({"id": "s", "project_id": "p", "name": "Local", "source_type": "sqlite", "config": {"path": str(self.db)}})
        self.mapping = {"entity": "Record", "source": {}, "ingestion": {"source_id": "s", "source_table": "records", "primary_key": "id"}, "properties": {"title": {"column": "title"}}, "relations": {}}
        MappingService(self.root / "p" / "mappings").save_mapping(self.mapping)

    def test_project_list_reports_source_and_entity_counts(self):
        projects = {item["id"]: item for item in builder.list_projects(SimpleNamespace(state=SimpleNamespace(user=None)))["projects"]}
        self.assertEqual((projects["p"]["source_count"], projects["p"]["entity_count"]), (1, 1))
        self.assertEqual((projects["q"]["source_count"], projects["q"]["entity_count"]), (0, 0))

    def test_project_list_reports_last_activity_from_sources_and_mappings(self):
        listed = builder.list_projects(SimpleNamespace(state=SimpleNamespace(user=None)))["projects"]
        projects = {item["id"]: item for item in listed}
        self.assertGreater(projects["p"]["last_activity_at"], projects["p"]["updated_at"])
        self.assertEqual(projects["q"]["last_activity_at"], projects["q"]["updated_at"])
        self.assertEqual(listed[0]["id"], "p")
        self.assertEqual(builder._latest_timestamp(None, "2026-01-02T00:00:00+00:00", "bad", "2026-01-01T00:00:00Z"), "2026-01-02T00:00:00+00:00")

    def test_sample_project_is_created_with_its_own_database_copy_and_published(self):
        user = {"id": "u1", "role": "user"}
        with patch.object(builder, "PROJECT_IMPORT_ROOT", self.root / "imports"):
            project = builder.create_sample_project(SimpleNamespace(state=SimpleNamespace(user=user)))
        sources = self.state.list_sources(project["id"])
        self.assertEqual(len(sources), 1)
        database = Path(sources[0]["config"]["path"])
        self.assertTrue(database.is_file())
        self.assertNotEqual(database.resolve(), builder.SAMPLE_DATABASE.resolve())
        self.assertTrue(database.is_relative_to(self.root / "imports" / project["id"]))
        self.assertEqual(builder.get_mappings(project["id"])["count"], len(builder.SAMPLE_MAPPINGS))
        self.assertEqual(len(self.state.list_mapping_versions(project["id"])), 1)
        self.assertEqual(self.state.project_role(project["id"], "u1"), "owner")

    def test_lightweight_project_context_and_paginated_lists(self):
        request = SimpleNamespace(state=SimpleNamespace(user={"id": "admin", "role": "admin"}))
        with patch.object(builder, "_project_mapping_catalog", side_effect=AssertionError("context must not read Mapping")):
            context = builder.project_context("p", request)
        self.assertTrue(context["project"]["can_edit"])
        self.state.save_source({"id": "extra", "project_id": "p", "name": "Backup_1", "source_type": "sqlite", "config": {}})
        self.assertEqual(builder.list_sources("p", limit=1)["total"], 2)
        self.assertEqual(builder.list_sources("p", limit=1, keyword="_")["sources"][0]["id"], "extra")
        self.assertEqual(builder.list_sources("q", limit=1)["total"], 0)
        self.assertEqual(builder.get_mappings("p", limit=1, keyword="records", source_names=True)["source_names"], {"s": "Local"})
        self.assertEqual(builder.get_mappings("p", limit=1, offset=1)["mappings"], [])
        self.assertEqual(builder.mapping_options("p")["mappings"][0]["ingestion"]["primary_key"], "id")
        self.assertEqual(builder.source_usage("p", ["s", "extra"])["bindings"],
                         {"s": [{"entity": "Record", "label": "Record"}], "extra": []})

    def test_overview_detects_draft_edits_without_restoring_new_versions(self):
        service = MappingService(self.root / "p" / "mappings")
        version = self.state.create_mapping_version("p", service.list_mappings())
        self.assertEqual(self.state.latest_mapping_version("p")["version"], version["version"])
        with patch.object(self.state, "get_mapping_version", side_effect=AssertionError("use the saved fingerprint")):
            self.assertEqual(builder.project_overview("p")["draft_status"], "published")
            service.save_mapping({**self.mapping, "display_property": "title"})
            self.assertEqual(builder.project_overview("p")["draft_status"], "unpublished")

    def test_postgres_update_keeps_type_and_never_persists_runtime_password(self):
        # PUT replaces the whole connection config (the edit form sends every
        # field); a password is encrypted separately and never kept in config.
        connection = {"host": "db", "database": "example", "username": "user"}
        self.state.save_source({"id": "pg", "project_id": "p", "name": "Remote", "source_type": "postgresql", "config": connection})
        with patch.object(builder, "ensure_credential_encryption_available"), patch.object(builder, "store_source_credential") as store:
            updated = builder.update_source("pg", builder.SourceProfileRequest(project_id="p", name="Renamed", source_type="postgresql", config={**connection, "port": 5433, "password": "ephemeral"}))
        self.assertEqual(updated["source_type"], "postgresql")
        self.assertEqual(updated["config"]["port"], 5433)
        self.assertNotIn("password", self.state.get_source("pg")["config"])
        self.assertEqual(store.call_args.args[1:], ("postgres_password", "ephemeral"))
        with patch.object(builder, "forget_source_password") as forget:
            referenced = builder.update_source("pg", builder.SourceProfileRequest(project_id="p", name="Referenced", source_type="postgresql", config={**connection, "credential_ref": "DATABASE_PASSWORD"}))
        forget.assert_called_once_with("pg")
        self.assertEqual(self.state.get_source("pg")["config"]["credential_ref"], "DATABASE_PASSWORD")
        self.assertNotIn("password", referenced["config"])
        with self.assertRaises(HTTPException) as error:
            builder.update_source("pg", builder.SourceProfileRequest(project_id="p", name="Wrong", source_type="sqlite", config={"path": str(self.db)}))
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(self.state.get_source("pg")["source_type"], "postgresql")

    def test_saved_schema_is_project_scoped(self):
        self.assertEqual(builder.inspect_saved_source("s", "p")["tables"][0]["name"], "records")
        with self.assertRaises(HTTPException) as error:
            builder.inspect_saved_source("s", "q")
        self.assertEqual(error.exception.status_code, 404)

    def test_deleting_source_removes_its_mappings_and_dangling_references(self):
        self.state.save_source({"id": "s2", "project_id": "p", "name": "Other", "source_type": "sqlite", "config": {"path": str(self.db)}})
        other = {"entity": "Other", "source": {}, "ingestion": {"source_id": "s2", "source_table": "records", "primary_key": "id"}, "properties": {"title": {"column": "title"}}, "relations": {"record": {"target": {"entity": "Record"}, "ingestion": {"foreign_key": "record_id"}}}}
        MappingService(self.root / "p" / "mappings").save_mapping(other)
        alignment = self.state.save_entity_alignment({"id": "alignment", "project_id": "p", "source_entity": "Record", "target_entity": "Other", "source_column": "id", "target_column": "id"})

        result = builder.delete_source("s")

        self.assertEqual(result["removed_entities"], 1)
        self.assertIsNone(self.state.get_source("s"))
        remaining = builder.get_mapping_service("p").list_mappings()
        self.assertEqual([item["entity"] for item in remaining], ["Other"])
        self.assertEqual(remaining[0]["relations"], {})
        self.assertEqual(self.state.list_entity_alignments("p"), [])

    def test_can_remove_an_orphaned_mapping_from_a_project(self):
        self.state.delete_source("s")

        result = builder.delete_mapping("Record", "p")

        self.assertEqual(result["entity"], "Record")
        self.assertEqual(builder.get_mapping_service("p").list_mappings(), [])

    def test_restore_includes_concept_alignments_and_preserves_other_project(self):
        alignment = {"source_entity": "Record", "target_entity": "Other", "source_column": "id", "target_column": "id"}
        saved = self.state.save_entity_alignment({"id": "p-alignment", "project_id": "p", **alignment})
        version = self.state.create_mapping_version("p", [self.mapping], [saved])
        self.state.delete_entity_alignment("p", saved["id"])
        self.state.save_entity_alignment({"id": "q-alignment", "project_id": "q", **alignment})
        builder.restore_mapping_version("p", version["version"])
        self.assertEqual(self.state.list_entity_alignments("p")[0]["target_entity"], "Other")
        self.assertEqual(self.state.list_entity_alignments("q")[0]["id"], "q-alignment")
        self.assertEqual(self.state.list_entity_alignment_audit_events("p")[0]["action"], "created")
        self.assertEqual(builder.project_overview("p")["draft_status"], "published")
        self.state.delete_entity_alignment("p", self.state.list_entity_alignments("p")[0]["id"])
        self.assertEqual(builder.project_overview("p")["draft_status"], "unpublished")

    def test_publish_revalidates_before_creating_a_version(self):
        self.mapping["properties"]["title"]["column"] = "missing"
        MappingService(self.root / "p" / "mappings").save_mapping(self.mapping)
        with self.assertRaises(HTTPException) as error:
            # Publishing changed entities re-reads the source columns; the
            # whole-project scope only checks Mapping structure.
            builder.start_build(builder.BuildRequest(project_id="p", source_id="s", validation_scope="affected", entity_names=["Record"]))
        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("column 'missing' does not exist", str(error.exception.detail))
        self.assertFalse(self.state.list_mapping_versions("p"))

    def test_validation_rejects_conflicting_project_ids(self):
        with self.assertRaises(HTTPException) as error:
            builder.validate_mappings("p", builder.BuildRequest(project_id="q", source_id="s"))
        self.assertEqual(error.exception.status_code, 400)

    def test_new_project_without_mapping_files_returns_an_empty_model(self):
        self.assertEqual(builder.get_mappings("q"), {"count": 0, "mappings": []})
        self.assertEqual(builder.project_overview("q")["draft_status"], "no_draft")

    def test_read_only_source_does_not_offer_editable_fields(self):
        projection = GraphProjectionService.__new__(GraphProjectionService)
        projection.sources = {"Item": GoogleSheetsSourceAdapter(
            {"spreadsheet_id": "unused"}, spreadsheet=object(),
        )}
        self.assertEqual(projection.editable_fields("Item"), set())

    def test_record_search_does_not_silently_ignore_keywords_without_flags(self):
        # Only fields marked searchable take part in keyword search; without any,
        # a keyword must not fall back to returning every row.
        projection = GraphProjectionService(builder.get_mapper("p"), SQLiteSourceAdapter(self.db))
        self.assertEqual(projection.records("Record")["count"], 1)
        self.assertEqual(projection.records("Record", keyword="EXAMPLE")["count"], 0)
        MappingService(self.root / "p" / "mappings").save_mapping({**self.mapping, "properties": {"title": {"column": "title", "searchable": True}}})
        projection = GraphProjectionService(builder.get_mapper("p"), SQLiteSourceAdapter(self.db))
        self.assertEqual(projection.records("Record", keyword="EXAMPLE")["count"], 1)
        self.assertEqual(projection.records("Record", keyword="not present")["count"], 0)

    def test_failed_alignment_restore_rolls_back_yaml(self):
        changed = {**self.mapping, "label": "Previous version"}
        version = self.state.create_mapping_version("p", [changed], [])
        with patch.object(self.state, "replace_entity_alignments", side_effect=RuntimeError("write failed")):
            with self.assertRaises(RuntimeError):
                builder.restore_mapping_version("p", version["version"])
        self.assertNotIn("label", MappingService(self.root / "p" / "mappings").get_mapping("Record"))


if __name__ == "__main__":
    unittest.main()
