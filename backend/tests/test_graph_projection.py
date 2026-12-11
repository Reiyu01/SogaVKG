import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import Workbook

from app.semantic.mapper import SemanticMapper
from app.services.graph_projection import GraphProjectionService
from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_service import MappingService
from app.services.project_graph_schema import project_graph_groups, project_graph_schema
from app.services.uploaded_table_adapter import UploadedTableAdapter


class GraphProjectionTests(unittest.TestCase):
    def test_group_summary_does_not_build_concept_graph_or_query_vocabulary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = PlatformStateRepository(root / "state.db")
            mappings = {
                f"Asset{index:04}": {
                    "properties": {"name": {"column": "name", "vocabulary_index": True}},
                    "metadata": {"graph_group": {"kind": "drive", "key": "assets", "label": "Assets"}},
                }
                for index in range(4_000)
            }
            mappings["Legacy"] = {}
            mappings["Asset3999"]["relations"] = {"linked": {"target": {"entity": "Legacy"}}}
            mapper = SimpleNamespace(mappings=mappings)
            with (
                patch.object(repository, "project_vocabulary_summary", side_effect=AssertionError("vocabulary queried")),
                patch("app.services.project_graph_schema._entity_node", side_effect=AssertionError("concept node built")),
            ):
                index = project_graph_groups(repository, "p", root / "mappings", lambda: mapper)
                summary = index.summary(0, 1)
                self.assertEqual(summary["groups"][0]["member_count"], 4_000)
                self.assertTrue(summary["has_more"])
                self.assertTrue(summary["vocabulary_enabled"])
                self.assertNotIn("nodes", summary)
                self.assertEqual(index.summary(1, 1)["groups"][0]["id"], "ungrouped")
                self.assertIs(project_graph_groups(repository, "p", root / "mappings", lambda: mapper), index)

            group = summary["groups"][0]["id"]
            page = index.page(group, 3998, 30)
            self.assertEqual([node["id"] for node in page["nodes"]], ["Asset3998", "Asset3999"])
            self.assertFalse(page["has_more"])
            self.assertEqual(page["edges"][0]["target"], "Legacy")
            self.assertEqual(index.page(group, 0, 30, "Asset3999")["nodes"][0]["id"], "Asset3999")

    def test_moving_a_concept_updates_group_revision_and_keeps_its_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = PlatformStateRepository(root / "state.db")
            service = MappingService(root / "mappings")
            mapping = {"entity": "Asset", "metadata": {"graph_group": {"kind": "sheets", "key": "alpha", "label": "Alpha"}}}
            service.save_mapping(mapping)

            def index():
                return project_graph_groups(repository, "p", service.mapping_dir, lambda: SemanticMapper(service.mapping_dir))

            original = index()
            service.replace_all([{"entity": "Asset", "label": "Equipment"}], preserve_graph_group=True)
            self.assertEqual(index().entity_groups, original.entity_groups)
            service.save_mapping({**mapping, "metadata": {"graph_group": {"kind": "sheets", "key": "beta", "label": "Beta"}}})
            moved = index()
            self.assertNotEqual(moved.revision, original.revision)
            self.assertNotEqual(moved.entity_groups["Asset"], original.entity_groups["Asset"])
            self.assertEqual(moved.page(moved.entity_groups["Asset"], 0, 30)["nodes"][0]["id"], "Asset")
    def test_project_upload_snapshot_reuses_workbook_across_sheet_reads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "original"
            original.mkdir()
            filename = "source.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Packets"
            worksheet.append(["id", "note", "recorded"])
            worksheet.append([1, " first ", datetime(2026, 2, 1)])
            worksheet.append([2, " second ", datetime(2026, 2, 2)])
            workbook.save(original / filename)
            workbook.close()

            uploaded = UploadedTableAdapter.from_upload(root, filename)
            self.assertEqual(uploaded.snapshot_status, "built")
            original_rows = uploaded.read_rows("Packets")
            transforms = {"Packets": [{"column": "note", "operation": "trim_whitespace"}]}
            with patch.object(UploadedTableAdapter, "_load", side_effect=AssertionError("snapshot should avoid parsing")):
                cached = UploadedTableAdapter.from_upload(root, filename, table_name="Packets")
                self.assertEqual(cached.snapshot_status, "hit")
                self.assertEqual(cached.inspect_schema()["tables"][0]["row_count"], 2)
                self.assertEqual(cached.read_rows("Packets"), original_rows)
                cleaned = UploadedTableAdapter.from_upload(root, filename, transforms, "Packets")
                columns = {"id", "note", "recorded"}
                self.assertEqual(cleaned.query_rows("Packets", columns=columns, offset=1, limit=1),
                                 [{**original_rows[1], "note": "second"}])
                self.assertEqual(cleaned.tables, {})

    def test_uploaded_workbook_supports_graph_pages_and_record_lookup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Packets"
            worksheet.append(["packet_id", "label", "unmapped"])
            for index in range(1, 5):
                worksheet.append([index, f"Packet {index}", "hidden"])
            path = root / "packets.xlsx"
            workbook.save(path)
            workbook.close()
            service = MappingService(root / "mappings")
            service.save_mapping({
                "entity": "Packet", "ingestion": {"source_table": "Packets", "primary_key": "packet_id"},
                "properties": {"label": {"column": "label"}},
            })
            adapter = UploadedTableAdapter(path, table_name="Packets")
            projection = GraphProjectionService(SemanticMapper(service.mapping_dir), adapter)

            first = projection.entity_nodes("Packet", limit=2)
            second = projection.entity_nodes("Packet", limit=2, offset=first["pagination"]["next_offset"])
            self.assertEqual([node["source_id"] for node in first["nodes"]], [1, 2])
            self.assertEqual([node["source_id"] for node in second["nodes"]], [3, 4])
            self.assertTrue(first["pagination"]["has_more"])
            self.assertFalse(second["pagination"]["has_more"])
            self.assertEqual(set(second["nodes"][0]["properties"]), {"packet_id", "label"})
            self.assertEqual(second["nodes"][0]["editable_fields"], [])
            self.assertEqual(adapter.find_rows("Packets", "packet_id", "3", columns={"label"}), [{"label": "Packet 3"}])
            self.assertEqual(adapter.query_rows(
                "Packets", columns={"packet_id"}, filters=[{"column": "packet_id", "operator": ">", "value": 1}],
                order_by=("packet_id", "DESC"), limit=1, offset=1,
            ), [{"packet_id": 3}])

    def test_graph_reuses_schema_and_refreshes_on_source_or_mapping_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = PlatformStateRepository(root / "state.db")
            source = {"id": "used", "project_id": "p", "source_type": "sqlite", "config": {"path": "db"}, "name": "Original"}
            repository.save_source(source)
            service = MappingService(root / "mappings")
            mapping = {"entity": "Asset", "label": "Asset", "ingestion": {"source_id": "used"}}
            service.save_mapping(mapping)
            loads = []

            def load():
                loads.append(True)
                return SemanticMapper(service.mapping_dir, allow_empty=True)

            def graph():
                return project_graph_schema(repository, "p", service.mapping_dir, load)

            original = graph()
            repository.save_source({**source, "id": "unused"})
            self.assertIs(graph(), original)
            self.assertEqual(len(loads), 1)
            repository.save_source({**source, "name": "Renamed"})
            self.assertEqual(graph()["nodes"][0]["source_name"], "Renamed")
            service.save_mapping({**mapping, "label": "New label"})
            self.assertEqual(graph()["nodes"][0]["label"], "New label")
            service.delete_mapping("Asset")
            self.assertEqual(graph()["nodes"], [])

    def test_search_finds_searchable_instances_not_in_initial_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); database = root / "source.db"; mappings = root / "mappings"; mappings.mkdir()
            (mappings / "asset.yaml").write_text("entity: Asset\ningestion: {source_table: assets, primary_key: id}\nproperties: {name: {column: name, searchable: true}}\n", encoding="utf-8")
            with sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE assets (id INTEGER PRIMARY KEY, name TEXT)")
                connection.executemany("INSERT INTO assets VALUES (?, ?)", [(index, f"Asset {index}") for index in range(1, 31)])
                connection.execute("UPDATE assets SET name = 'ESP32-CAM' WHERE id = 30")
            projection = GraphProjectionService(SemanticMapper(mappings), database)

            result = projection.search("ESP32")

            self.assertEqual(result["count"], 1)
            self.assertEqual(result["nodes"][0]["id"], "Asset:30")

    def test_projects_relation_defined_in_mapping_yaml(self):
        with tempfile.TemporaryDirectory() as directory:
            root, mappings = Path(directory), Path(directory) / "mappings"
            mappings.mkdir(); assets_db, tickets_db = root / "assets.db", root / "tickets.db"
            (mappings / "asset.yaml").write_text("entity: Asset\ningestion: {source_table: assets, primary_key: id}\nproperties: {asset_code: {column: asset_code}, name: {column: name}}\n", encoding="utf-8")
            (mappings / "ticket.yaml").write_text("entity: Ticket\ningestion: {source_table: tickets, primary_key: ticket_no}\nproperties: {asset_code: {column: asset_code}, status: {column: status}}\nrelations:\n  asset:\n    ingestion: {foreign_key: asset_code, target_key: asset_code}\n    target: {entity: Asset}\n", encoding="utf-8")
            with sqlite3.connect(assets_db) as connection:
                connection.executescript("CREATE TABLE assets (id INTEGER, asset_code TEXT, name TEXT); INSERT INTO assets VALUES (1, 'PCB-001', 'ESP32-CAM');")
            with sqlite3.connect(tickets_db) as connection:
                connection.executescript("CREATE TABLE tickets (ticket_no TEXT, asset_code TEXT, status TEXT); INSERT INTO tickets VALUES ('MT-1', 'PCB-001', 'open');")
            projection = GraphProjectionService(SemanticMapper(mappings), {"Asset": assets_db, "Ticket": tickets_db}).project()
            self.assertEqual(projection["count"], {"nodes": 2, "edges": 1})
            self.assertEqual(projection["edges"][0]["source"], "Ticket:MT-1")
            self.assertEqual(projection["edges"][0]["target"], "Asset:1")

    def test_projects_mapped_rows_and_foreign_key_relations_without_neo4j(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "source.db"
            mappings = root / "mappings"
            mappings.mkdir()
            (mappings / "categories.yaml").write_text("""entity: Category\ningestion:\n  source_table: categories\n  primary_key: id\nproperties:\n  name:\n    column: name\n""", encoding="utf-8")
            (mappings / "assets.yaml").write_text("""entity: Asset\ningestion:\n  source_table: assets\n  primary_key: id\nproperties:\n  name:\n    column: name\nrelations:\n  belongs_to:\n    label: belongs to\n    ingestion:\n      foreign_key: category_id\n      target_key: id\n    target:\n      entity: Category\n""", encoding="utf-8")
            with sqlite3.connect(database) as connection:
                connection.executescript("""CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT);\nCREATE TABLE assets (id INTEGER PRIMARY KEY, name TEXT, category_id INTEGER);\nINSERT INTO categories VALUES (1, 'Camera');\nINSERT INTO assets VALUES (7, 'ESP32-CAM', 1);""")

            projection = GraphProjectionService(SemanticMapper(mappings), database).project()

            self.assertEqual(projection["count"], {"nodes": 2, "edges": 1})
            self.assertEqual(projection["edges"][0]["source"], "Asset:7")
            self.assertEqual(projection["edges"][0]["target"], "Category:1")

    def test_projects_all_instances_for_a_repeated_target_relation_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root, mappings = Path(directory), Path(directory) / "mappings"
            mappings.mkdir()
            database = root / "source.db"
            (mappings / "ucl.yaml").write_text("""entity: UCL\ningestion: {source_table: ucl, primary_key: record_id}\nproperties: {record_id: {column: record_id}}\nrelations:\n  iai_items:\n    ingestion: {foreign_key: record_id, target_key: project_id}\n    target: {entity: IAI}\n""", encoding="utf-8")
            (mappings / "iai.yaml").write_text("""entity: IAI\ningestion: {source_table: iai, primary_key: item_name}\nproperties: {item_name: {column: item_name}, project_id: {column: project_id}}\n""", encoding="utf-8")
            with sqlite3.connect(database) as connection:
                connection.executescript("""CREATE TABLE ucl (record_id INTEGER PRIMARY KEY);\nCREATE TABLE iai (item_name TEXT PRIMARY KEY, project_id INTEGER);\nINSERT INTO ucl VALUES (184);\nINSERT INTO iai VALUES ('Dashboard', 184), ('Portal', 184);""")

            projection = GraphProjectionService(SemanticMapper(mappings), database).project()

            self.assertEqual(projection["count"], {"nodes": 3, "edges": 2})
            self.assertEqual({edge["target"] for edge in projection["edges"]}, {"IAI:Dashboard", "IAI:Portal"})
    def test_expands_incoming_and_outgoing_mapped_relations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); database = root / "source.db"; mappings = root / "mappings"; mappings.mkdir()
            (mappings / "ucl.yaml").write_text("entity: UCL\ningestion: {source_table: ucl, primary_key: record_id}\nproperties: {name: {column: name}}\nrelations:\n  iai_items:\n    ingestion: {foreign_key: record_id, target_key: project_id}\n    target: {entity: IAI}\n", encoding="utf-8")
            (mappings / "iai.yaml").write_text("entity: IAI\ningestion: {source_table: iai, primary_key: id}\nproperties: {name: {column: name}, project_id: {column: project_id}}\n", encoding="utf-8")
            with sqlite3.connect(database) as connection:
                connection.executescript("CREATE TABLE ucl (record_id INTEGER PRIMARY KEY, name TEXT); CREATE TABLE iai (id INTEGER PRIMARY KEY, name TEXT, project_id INTEGER); INSERT INTO ucl VALUES (184, 'UCL record'); INSERT INTO iai VALUES (1, 'Dashboard', 184), (2, 'Portal', 184);")
            projection = GraphProjectionService(SemanticMapper(mappings), database)

            result = projection.neighbors("UCL", "184")

            self.assertEqual({node["id"] for node in result["nodes"]}, {"IAI:1", "IAI:2"})
            self.assertEqual({(edge["source"], edge["target"]) for edge in result["edges"]}, {("UCL:184", "IAI:1"), ("UCL:184", "IAI:2")})


    def test_concept_search_finds_unloaded_concepts_by_name_table_and_group(self):
        mappings = {
            f"Table{index:03}": {"label": f"表{index:03}", "ingestion": {"source_table": f"raw_{index:03}"},
                                 "metadata": {"graph_group": {"kind": "sheets", "key": "bulk", "label": "Bulk"}}}
            for index in range(150)
        }
        mappings["Asset"] = {"label": "設備", "ingestion": {"source_table": "campus_assets"},
                             "metadata": {"graph_folder": {"id": "f1", "label": "設備管理"}}}
        mappings["AssetLoan"] = {"label": "設備借用", "ingestion": {"source_table": "loans"}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = PlatformStateRepository(root / "state.db")
            index = project_graph_groups(repository, "p", root / "mappings", lambda: SimpleNamespace(mappings=mappings))
            # Exact name first, then names that start with the keyword.
            self.assertEqual([item["entity"] for item in index.search_concepts("設備", 10)], ["Asset", "AssetLoan"])
            found = index.search_concepts("raw_149", 10)
            self.assertEqual(found[0]["entity"], "Table149")
            self.assertEqual(found[0]["group"]["label"], "Bulk")
            self.assertEqual(found[0]["source_table"], "raw_149")
            self.assertEqual(index.search_concepts("設備管理", 10)[0]["group"]["kind"], "folder")
            self.assertEqual(len(index.search_concepts("table", 20)), 20)
            self.assertEqual(index.search_concepts("   ", 10), [])
            # The group page can load exactly the concept that was found.
            self.assertEqual(index.page(found[0]["group"]["id"], 0, 30, "Table149")["nodes"][0]["id"], "Table149")

if __name__ == "__main__":
    unittest.main()
