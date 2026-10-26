import sqlite3
import tempfile
import unittest
import json
import uuid
import os
from pathlib import Path
from unittest.mock import patch

from app.adapters.source_adapter import SQLiteSourceAdapter, TransformingSourceAdapter, create_source_adapter
from app.services.data_preflight import profile_table, preview_transformations, relation_candidates, propose_import_plan
from app.services.uploaded_table_adapter import UploadedTableAdapter


class DataPreflightTests(unittest.TestCase):
    def test_sensitive_samples_are_omitted_from_llm_prompt_by_default_option(self):
        class FakeClient:
            prompt = ""
            class Chat:
                class Completions:
                    @staticmethod
                    def create(**kwargs):
                        FakeClient.prompt = kwargs["messages"][0]["content"]
                        class Response:
                            class Choice:
                                message = type("Message", (), {"content": '{"summary":"ok","primary_key":{"column":"id","generate_platform_id":false},"cleanup_suggestions":[],"relation_suggestions":[]}'})()
                            choices = [Choice()]
                        return Response()
                completions = Completions()
            chat = Chat()

        profile = {"table": "users", "source_type": "csv", "total_rows": 1, "sampled_rows": 1, "sampled": False,
                   "candidate_primary_keys": ["id"], "columns": [{"name": "email", "sample_values": ["secret@example.test"]}]}
        with patch.dict(os.environ, {"MY_MODEL_BASE_URL": "http://model.test/v1", "MY_MODEL_NAME": "demo"}), patch("app.services.data_preflight.OpenAI", return_value=FakeClient()):
            propose_import_plan(profile, [{"candidate_id": "abc", "sample_matches": ["secret@example.test"]}], include_samples=False)
        self.assertNotIn("secret@example.test", FakeClient.prompt)
        self.assertIn("未同意傳送樣本值", FakeClient.prompt)

    def test_uploaded_csv_is_read_only_and_reports_header_issues(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "equipment.csv"
            path.write_text("asset_code,name,note\nA-1,Sensor,  note  \nA-2,Camera,ok\n", encoding="utf-8")
            adapter = UploadedTableAdapter(path)
            profile = profile_table(adapter, "equipment")

            self.assertEqual(profile["total_rows"], 2)
            self.assertEqual(profile["candidate_primary_keys"], ["asset_code", "name", "note"])
            preview = preview_transformations(profile["_sample_rows"], [{"operation": "trim_whitespace", "column": "note"}], False)
            self.assertEqual(preview[0]["note"], "note")
            self.assertEqual(adapter.read_rows("equipment")[0]["note"], "  note  ")

            path.write_text("id,name,name\n1,A,B\n", encoding="utf-8")
            duplicate_adapter = UploadedTableAdapter(path)
            issues = duplicate_adapter.inspect_schema()["tables"][0]["header_issues"]
            self.assertEqual(issues["duplicate_headers"], ["name"])

    def test_registered_upload_adapter_applies_saved_transforms_without_changing_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project_id, upload_id = str(uuid.uuid4()), str(uuid.uuid4())
            upload_dir = root / project_id / upload_id
            (upload_dir / "original").mkdir(parents=True)
            (upload_dir / "original" / "source.csv").write_text("id,name\n1, Sensor \n", encoding="utf-8")
            (upload_dir / "metadata.json").write_text(json.dumps({"project_id": project_id, "stored_name": "source.csv"}), encoding="utf-8")
            with patch("app.core.config.PROJECT_IMPORT_ROOT", root):
                adapter = create_source_adapter("uploaded_file", {
                    "project_id": project_id, "upload_id": upload_id,
                    "transformations": {"source": [{"operation": "trim_whitespace", "column": "name"}]},
                })
            self.assertEqual(adapter.read_rows("source")[0]["name"], "Sensor")
            self.assertEqual((upload_dir / "original" / "source.csv").read_text(encoding="utf-8").splitlines()[1], "1, Sensor ")

    def test_external_source_transform_wrapper_is_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "source.db"
            with sqlite3.connect(database) as connection:
                connection.executescript("CREATE TABLE assets (id INTEGER, name TEXT); INSERT INTO assets VALUES (1, ' Sensor ');")
            adapter = TransformingSourceAdapter(SQLiteSourceAdapter(database), {
                "assets": [{"operation": "trim_whitespace", "column": "name"}],
            })
            self.assertEqual(adapter.read_rows("assets")[0]["name"], "Sensor")
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT name FROM assets").fetchone()[0], " Sensor ")

    def test_profiles_candidate_key_and_creates_read_only_cleanup_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "assets.db"
            with sqlite3.connect(database) as connection:
                connection.executescript("CREATE TABLE assets (id INTEGER, name TEXT, note TEXT); INSERT INTO assets VALUES (1, ' Sensor ', '  '), (2, 'Camera', 'ok');")
            adapter = SQLiteSourceAdapter(database)
            profile = profile_table(adapter, "assets")

            self.assertEqual(profile["candidate_primary_keys"], ["id", "name"])
            self.assertEqual(profile["columns"][1]["whitespace_values"], 1)
            transformed = preview_transformations(profile["_sample_rows"], [
                {"operation": "trim_whitespace", "column": "name"},
                {"operation": "blank_to_null", "column": "note"},
            ], generate_platform_id=True)
            self.assertEqual(transformed[0]["name"], "Sensor")
            self.assertIsNone(transformed[0]["note"])
            self.assertEqual(transformed[0]["_preview_platform_id"], "PREVIEW-000001")
            self.assertEqual(adapter.read_rows("assets")[0]["name"], " Sensor ")

    def test_finds_cross_source_exact_value_relation_candidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            assets_db, tickets_db = root / "assets.db", root / "tickets.db"
            with sqlite3.connect(assets_db) as connection:
                connection.executescript("CREATE TABLE assets (asset_code TEXT, name TEXT); INSERT INTO assets VALUES ('A-1', 'Sensor'), ('A-2', 'Camera');")
            with sqlite3.connect(tickets_db) as connection:
                connection.executescript("CREATE TABLE tickets (ticket_no TEXT, asset_code TEXT); INSERT INTO tickets VALUES ('T-1', 'A-1'), ('T-2', 'A-1'), ('T-3', 'A-2');")
            assets_adapter, tickets_adapter = SQLiteSourceAdapter(assets_db), SQLiteSourceAdapter(tickets_db)
            sources = [{"id": "assets", "name": "Assets"}, {"id": "tickets", "name": "Tickets"}]
            candidates = relation_candidates(
                "assets", "assets", assets_adapter, sources,
                lambda source: tickets_adapter if source["id"] == "tickets" else assets_adapter,
            )
            relation = next(item for item in candidates if item["target_table"] == "tickets" and item["source_column"] == "asset_code" and item["target_column"] == "asset_code")

            self.assertEqual(relation["matched_distinct_values"], 2)
            self.assertEqual(relation["source_coverage"], 1.0)
            self.assertGreater(relation["target_duplicate_ratio"], 0)


if __name__ == "__main__":
    unittest.main()
