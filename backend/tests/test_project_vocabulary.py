import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.adapters.source_adapter import SQLiteSourceAdapter
from app.repositories.platform_state import PlatformStateRepository
from app.services.project_vocabulary import ProjectVocabularyService


class ProjectVocabularyTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.project_id = "project-vocabulary"
        self.source_id = "source-assets"
        self.database = root / "source.db"
        with sqlite3.connect(self.database) as connection:
            connection.executescript(
                "CREATE TABLE assets (id INTEGER, name TEXT, category TEXT);"
                "INSERT INTO assets VALUES "
                "(1, 'ESP32-CAM', 'Sensor'), "
                "(2, 'ESP-32', 'Sensor'), "
                "(3, 'ESP32-CAM', 'Sensor'), "
                "(4, NULL, 'Camera');"
            )
        self.repository = PlatformStateRepository(root / "platform.db")
        self.repository.create_project({"id": self.project_id, "name": "Vocabulary test"})
        self.repository.save_source({
            "id": self.source_id,
            "project_id": self.project_id,
            "name": "Asset database",
            "source_type": "sqlite",
            "config": {"path": str(self.database)},
        })
        self.mapping = {
            "Assets": {
                "entity": "Assets",
                "label": "實驗室資產",
                "ingestion": {
                    "source_id": self.source_id,
                    "source_type": "sqlite",
                    "source_table": "assets",
                },
                "properties": {
                    "name": {"column": "name", "label": "名稱", "searchable": False, "vocabulary_index": True},
                    "category": {"column": "category", "label": "類別", "vocabulary_index": True},
                    "id": {"column": "id", "label": "編號", "vocabulary_index": False},
                },
            },
        }
        self.adapter = SQLiteSourceAdapter(self.database)
        self.service = ProjectVocabularyService(self.repository, self.project_id)

    def tearDown(self):
        self.tempdir.cleanup()

    def test_refresh_keeps_raw_variants_provenance_and_occurrence_counts(self):
        with patch.dict(os.environ, {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}):
            result = self.service.refresh(self.mapping, {"Assets": self.adapter})

        self.assertEqual(result["status"], "lexical_fallback")
        terms = list(self.repository.iter_project_vocabulary_terms(self.project_id))
        by_value = {item["value"]: item for item in terms}
        self.assertEqual(set(by_value), {"ESP32-CAM", "ESP-32", "Sensor", "Camera"})
        self.assertEqual(by_value["ESP32-CAM"]["occurrences"], 2)
        self.assertEqual(by_value["ESP-32"]["occurrences"], 1)
        self.assertEqual(by_value["ESP32-CAM"]["source_id"], self.source_id)
        self.assertEqual(by_value["ESP32-CAM"]["source_table"], "assets")
        self.assertEqual(by_value["ESP32-CAM"]["source_column"], "name")
        self.assertEqual(by_value["ESP32-CAM"]["property_label"], "名稱")
        self.assertIsNone(by_value["ESP32-CAM"]["vector_json"])
        self.assertNotIn("1", by_value)

    def test_lexical_search_returns_observed_terms_and_provenance(self):
        with patch.dict(os.environ, {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}):
            self.service.refresh(self.mapping, {"Assets": self.adapter})
            result = self.service.search("ESP32-CAM")

        self.assertEqual(result["retrieval"], "lexical")
        self.assertIn("ESP32-CAM", [item["value"] for item in result["terms"]])
        term = next(item for item in result["terms"] if item["value"] == "ESP32-CAM")
        self.assertEqual(term["entity"], "Assets")
        self.assertEqual(term["source_column"], "name")

    def test_embedding_vectors_are_persisted_and_reused_for_unchanged_terms(self):
        calls = []

        class FakeEmbeddings:
            @staticmethod
            def create(*, model, input):
                calls.append((model, list(input)))
                data = [
                    type("Embedding", (), {"index": index, "embedding": [1.0, float(index + 1), 0.5]})()
                    for index, _ in enumerate(input)
                ]
                return type("Response", (), {"data": data})()

        fake_client = type("FakeClient", (), {"embeddings": FakeEmbeddings()})()
        settings = {
            "MY_EMBEDDING_BASE_URL": "https://embedding.example/v1",
            "MY_EMBEDDING_MODEL": "demo-embedding",
            "MY_EMBEDDING_API_KEY": "test-key",
        }
        with patch.dict(os.environ, settings), patch("app.services.project_vocabulary.OpenAI", return_value=fake_client):
            first = self.service.refresh(self.mapping, {"Assets": self.adapter})
            first_embedding_call_count = len(calls)
            refreshed = self.service.refresh(self.mapping, {"Assets": self.adapter})
            query_result = self.service.search("ESP32-CAM")

        self.assertEqual(first["status"], "ready")
        self.assertGreater(first_embedding_call_count, 0)
        self.assertEqual(len(calls), first_embedding_call_count + 1)  # only the query needs a fresh vector
        self.assertEqual(refreshed["term_count"], first["term_count"])
        terms = list(self.repository.iter_project_vocabulary_terms(self.project_id))
        embedded = [item for item in terms if item["vector_json"]]
        self.assertTrue(embedded)
        self.assertEqual({item["embedding_model"] for item in embedded}, {"demo-embedding"})
        self.assertIsInstance(json.loads(embedded[0]["vector_json"]), list)
        self.assertEqual(query_result["retrieval"], "vector")

    def test_refresh_replaces_old_values_and_keeps_searchable_independent(self):
        with patch.dict(os.environ, {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}):
            self.service.refresh(self.mapping, {"Assets": self.adapter})
            with sqlite3.connect(self.database) as connection:
                connection.execute("INSERT INTO assets VALUES (5, 'New camera', 'Camera')")
            self.service.refresh(self.mapping, {"Assets": self.adapter}, {"Assets"})

        terms = list(self.repository.iter_project_vocabulary_terms(self.project_id))
        values = {item["value"] for item in terms}
        self.assertIn("New camera", values)
        self.assertEqual(sum(item["value"] == "Camera" for item in terms), 1)
        self.assertFalse(any(item["value"] == "1" for item in terms))

    def test_refreshing_one_entity_preserves_other_entities_vocabulary(self):
        mappings = {
            **self.mapping,
            "OtherAssets": {
                **self.mapping["Assets"],
                "entity": "OtherAssets",
                "label": "另一種資產",
                "properties": {
                    "name": {"column": "name", "label": "名稱", "vocabulary_index": True},
                },
            },
        }
        sources = {"Assets": self.adapter, "OtherAssets": self.adapter}
        with patch.dict(os.environ, {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}):
            self.service.refresh(mappings, sources)
            self.service.refresh(mappings, sources, {"Assets"})

        terms = list(self.repository.iter_project_vocabulary_terms(self.project_id))
        self.assertIn("OtherAssets", {item["entity"] for item in terms})
        self.assertIn("Assets", {item["entity"] for item in terms})

    def test_source_read_failure_keeps_last_successful_entity_index(self):
        with patch.dict(os.environ, {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}):
            self.service.refresh(self.mapping, {"Assets": self.adapter})
            before = {(item["term_id"], item["value"]) for item in self.repository.iter_project_vocabulary_terms(self.project_id)}

            class UnavailableAdapter:
                @staticmethod
                def iter_rows(table, *, columns):
                    raise ConnectionError("source temporarily unavailable")

            result = self.service.refresh(self.mapping, {"Assets": UnavailableAdapter()}, {"Assets"})

        after = {(item["term_id"], item["value"]) for item in self.repository.iter_project_vocabulary_terms(self.project_id)}
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["errors"])
        self.assertEqual(after, before)

    def test_vocabulary_listing_paginates_and_filters_without_exposing_vectors(self):
        with patch.dict(os.environ, {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}):
            self.service.refresh(self.mapping, {"Assets": self.adapter})

        first_page = self.repository.list_project_vocabulary(self.project_id, limit=2)
        filtered = self.repository.list_project_vocabulary(self.project_id, limit=10, keyword="ESP32")
        self.assertEqual(len(first_page["items"]), 2)
        self.assertTrue(first_page["has_more"])
        self.assertEqual(filtered["count"], 1)
        self.assertNotIn("vector_json", first_page["items"][0])


if __name__ == "__main__":
    unittest.main()
