import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.semantic.mapper import SemanticMapper
from app.services.semantic_query_planner import QueryPlanPolicy, SemanticQueryPlanner
from app.services.mapping_relations import mapping_relations
from app.services.source_resolution import resolve_entity_source_adapters
from app.services.adaptive_query_session import AdaptiveQuerySession
from unittest.mock import patch


class SemanticQueryPlannerTests(unittest.TestCase):
    @staticmethod
    def _validator():
        planner = SemanticQueryPlanner.__new__(SemanticQueryPlanner)
        planner.policy = QueryPlanPolicy()
        planner.mapping_relations = []
        planner.mapper = type("Mapper", (), {"get_entity": lambda _, entity: {"properties": {"asset_name": {"column": "name"}, "status": {"column": "status"}}}})()
        return planner

    def test_adaptive_handoff_keeps_unselected_keys_without_repeating_reads(self):
        with tempfile.TemporaryDirectory() as directory:
            root, mappings = Path(directory), Path(directory) / "mappings"
            mappings.mkdir(); assets_db, categories_db = root / "assets.db", root / "categories.db"
            (mappings / "asset.yaml").write_text("entity: Asset\ningestion: {source_table: assets, primary_key: id, source_id: assets}\nproperties: {name: {column: name}}\nrelations:\n  category:\n    ingestion: {foreign_key: category_id, target_key: id}\n    target: {entity: Category}\n", encoding="utf-8")
            (mappings / "category.yaml").write_text("entity: Category\ningestion: {source_table: categories, primary_key: name, source_id: categories}\nproperties: {name: {column: name}}\n", encoding="utf-8")
            with sqlite3.connect(assets_db) as connection:
                connection.executescript("CREATE TABLE assets (id INTEGER, name TEXT, category_id INTEGER); INSERT INTO assets VALUES (1, 'Camera one', 10), (2, 'Sensor one', 20);")
            with sqlite3.connect(categories_db) as connection:
                connection.executescript("CREATE TABLE categories (id INTEGER, name TEXT); INSERT INTO categories VALUES (10, 'Camera'), (20, 'Sensor');")
            mapper = SemanticMapper(mappings)
            sources = resolve_entity_source_adapters(mapper, [{"id": "assets", "active": True, "source_type": "sqlite", "config": {"path": str(assets_db)}}, {"id": "categories", "active": True, "source_type": "sqlite", "config": {"path": str(categories_db)}}])
            planner = SemanticQueryPlanner(mapper, sources, mapping_relations(mapper))
            steps = [
                {"id": "category", "entity": "Category", "fields": ["name"], "filters": [{"field": "name", "operator": "=", "value": "Camera"}]},
                {"id": "asset", "entity": "Asset", "fields": ["name"], "input": {"from_step": "category", "relation_id": "mapping:Asset:category"}},
            ]
            session = AdaptiveQuerySession(project_id="demo")
            with patch.object(sources["Category"], "fetch_rows", wraps=sources["Category"].fetch_rows) as reads:
                first = planner.execute_adaptive_step(session, steps[0])
                self.assertEqual(first["data"], [{"name": "Camera"}])
                result = planner.execute_adaptive_step(session, steps[1])
                self.assertEqual(reads.call_count, 1)
            self.assertEqual(result["data"], [{"name": "Camera one"}])
            self.assertEqual(result["lineage"]["planner"], "adaptive")

    def test_adaptive_handoff_can_expand_one_source_record_to_many_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            root, mappings = Path(directory), Path(directory) / "mappings"
            mappings.mkdir(); ucl_db, iai_db = root / "ucl.db", root / "iai.db"
            (mappings / "ucl.yaml").write_text("entity: UCL\ningestion: {source_table: ucl, primary_key: record_id, source_id: ucl}\nproperties: {record_id: {column: record_id}}\nrelations:\n  iai_items:\n    ingestion: {foreign_key: record_id, target_key: project_id}\n    target: {entity: IAI}\n", encoding="utf-8")
            (mappings / "iai.yaml").write_text("entity: IAI\ningestion: {source_table: iai, primary_key: item_name, source_id: iai}\nproperties: {item_name: {column: item_name}, project_id: {column: project_id}}\n", encoding="utf-8")
            with sqlite3.connect(ucl_db) as connection:
                connection.executescript("CREATE TABLE ucl (record_id INTEGER PRIMARY KEY); INSERT INTO ucl VALUES (184);")
            with sqlite3.connect(iai_db) as connection:
                connection.executescript("CREATE TABLE iai (item_name TEXT PRIMARY KEY, project_id INTEGER); INSERT INTO iai VALUES ('Dashboard', 184), ('Portal', 184);")
            mapper = SemanticMapper(mappings)
            sources = resolve_entity_source_adapters(mapper, [{"id": "ucl", "active": True, "source_type": "sqlite", "config": {"path": str(ucl_db)}}, {"id": "iai", "active": True, "source_type": "sqlite", "config": {"path": str(iai_db)}}])
            planner = SemanticQueryPlanner(mapper, sources, mapping_relations(mapper))
            session = AdaptiveQuerySession(project_id="demo")

            planner.execute_adaptive_step(session, {"id": "step1", "entity": "UCL", "fields": ["record_id"], "filters": [{"field": "record_id", "operator": "=", "value": 184}]})
            result = planner.execute_adaptive_step(session, {"id": "step2", "entity": "IAI", "fields": ["item_name"], "input": {"from_step": "step1", "relation_id": "mapping:UCL:iai_items"}})

            self.assertEqual({row["item_name"] for row in result["data"]}, {"Dashboard", "Portal"})

    def test_count_is_exact_without_fetching_or_loading_record_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root, mappings = Path(directory), Path(directory) / "mappings"
            mappings.mkdir()
            database = root / "assets.db"
            (mappings / "asset.yaml").write_text(
                "entity: Asset\ningestion: {source_table: assets, primary_key: id, source_id: assets}\n"
                "properties: {status: {column: status}}\n", encoding="utf-8")
            with sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE assets (id INTEGER, status TEXT)")
                connection.executemany("INSERT INTO assets VALUES (?, ?)", [(i, "active" if i % 2 else "closed") for i in range(1, 2202)])
                connection.execute("INSERT INTO assets VALUES ('', 'active')")
            mapper = SemanticMapper(mappings)
            sources = resolve_entity_source_adapters(mapper, [{"id": "assets", "active": True, "source_type": "sqlite", "config": {"path": str(database)}}])
            planner = SemanticQueryPlanner(mapper, sources, mapping_relations(mapper))
            session = AdaptiveQuerySession(project_id="demo")
            source = sources["Asset"]
            with patch.object(source, "read_rows", side_effect=AssertionError("count must not load source rows")), patch.object(source, "fetch_rows", side_effect=AssertionError("count must not fetch output rows")):
                result = planner.execute_adaptive_step(session, {
                    "id": "count", "entity": "Asset", "operation": "count", "fields": [],
                    "filters": [{"field": "status", "operator": "=", "value": "active"}],
                })
            self.assertEqual(result["count"], 1101)
            self.assertEqual(result["aggregation"], {"operation": "row_count", "value": 1101, "exact": True})
            self.assertEqual(result["data"], [])
            self.assertEqual(result["lineage"]["session"]["operation"], "count")

    def test_count_must_be_terminal_and_operation_must_be_a_string(self):
        planner = self._validator()
        with self.assertRaisesRegex(ValueError, "final plan step"):
            planner.validate({"steps": [
                {"id": "count", "entity": "Asset", "operation": "count"},
                {"id": "records", "entity": "Asset"},
            ]})
        with self.assertRaisesRegex(ValueError, "unsupported operation"):
            planner.validate({"steps": [{"id": "bad", "entity": "Asset", "operation": ["count"]}]})

    def test_group_count_returns_one_source_row_per_parent_including_zeroes(self):
        with tempfile.TemporaryDirectory() as directory:
            root, mappings = Path(directory), Path(directory) / "mappings"
            mappings.mkdir()
            assets_db, tickets_db = root / "assets.db", root / "tickets.db"
            (mappings / "assets.yaml").write_text(
                "entity: Assets\ningestion: {source_table: assets, primary_key: id, source_id: assets}\n"
                "properties: {asset_code: {column: asset_code}, name: {column: name}}\n", encoding="utf-8")
            (mappings / "tickets.yaml").write_text(
                "entity: MaintenanceTickets\ningestion: {source_table: tickets, primary_key: ticket_no, source_id: tickets}\n"
                "properties: {asset_code: {column: asset_code}, status: {column: status}}\n"
                "relations:\n  related_to:\n    ingestion: {foreign_key: asset_code, target_key: asset_code}\n    target: {entity: Assets}\n", encoding="utf-8")
            with sqlite3.connect(assets_db) as connection:
                connection.executescript("CREATE TABLE assets (id INTEGER PRIMARY KEY, asset_code TEXT, name TEXT); INSERT INTO assets VALUES (1, 'A-1', 'Sensor'), (2, 'A-2', 'Camera'), (3, 'A-3', 'Pump');")
            with sqlite3.connect(tickets_db) as connection:
                connection.executescript("CREATE TABLE tickets (ticket_no TEXT PRIMARY KEY, asset_code TEXT, status TEXT); INSERT INTO tickets VALUES ('T-1', 'A-1', 'open'), ('T-2', 'A-1', 'open'), ('T-3', 'A-1', 'closed'), ('T-4', 'A-2', 'closed');")
            mapper = SemanticMapper(mappings)
            sources = resolve_entity_source_adapters(mapper, [
                {"id": "assets", "active": True, "source_type": "sqlite", "config": {"path": str(assets_db)}},
                {"id": "tickets", "active": True, "source_type": "sqlite", "config": {"path": str(tickets_db)}},
            ])
            planner = SemanticQueryPlanner(mapper, sources, mapping_relations(mapper))
            session = AdaptiveQuerySession(project_id="demo")
            first = planner.execute_adaptive_step(session, {"id": "assets", "entity": "Assets", "operation": "records", "fields": ["asset_code", "name"]})
            self.assertEqual(first["count"], 3)
            with patch.object(sources["MaintenanceTickets"], "read_rows", side_effect=AssertionError("group count must use SQL pushdown")), patch.object(sources["MaintenanceTickets"], "fetch_rows", side_effect=AssertionError("group count must not load detail rows")):
                result = planner.execute_adaptive_step(session, {
                    "id": "counts", "entity": "MaintenanceTickets", "operation": "group_count",
                    "filters": [{"field": "status", "operator": "=", "value": "open"}],
                    "input": {"from_step": "assets", "relation_id": "mapping:MaintenanceTickets:related_to"},
                })
            self.assertEqual(result["data"], [
                {"asset_code": "A-1", "name": "Sensor", "related_count": 2},
                {"asset_code": "A-2", "name": "Camera", "related_count": 0},
                {"asset_code": "A-3", "name": "Pump", "related_count": 0},
            ])
            self.assertEqual(result["aggregation"]["total_related_count"], 2)
            self.assertEqual(result["lineage"]["session"]["operation"], "group_count")

    def test_rejects_handoff_not_defined_in_mapping(self):
        planner = SemanticQueryPlanner.__new__(SemanticQueryPlanner)
        planner.policy = QueryPlanPolicy()
        planner.mapping_relations = []
        planner.mapper = type("Mapper", (), {"get_entity": lambda _, entity: {"properties": {"name": {"column": "name"}}}})()
        with self.assertRaisesRegex(ValueError, "Mapping relation"):
            planner.validate({"steps": [{"id": "a", "entity": "Category"}, {"id": "b", "entity": "Asset", "input": {"from_step": "a", "relation_id": "missing"}}]})

    def test_rejects_self_referencing_handoff(self):
        planner = SemanticQueryPlanner.__new__(SemanticQueryPlanner)
        planner.policy = QueryPlanPolicy()
        planner.mapper = type("Mapper", (), {"get_entity": lambda _, entity: {"properties": {"name": {"column": "name"}}}})()
        with self.assertRaisesRegex(ValueError, "earlier step"):
            planner.validate({"steps": [{"id": "a", "entity": "Category"}, {"id": "b", "entity": "Asset", "input": {"from_step": "b", "relation_id": "relation"}}]})

    def test_filter_error_explains_semantic_property_names(self):
        planner = self._validator()
        with self.assertRaisesRegex(ValueError, "unknown property 'name'.*not database column names.*asset_name, status"):
            planner.validate({"steps": [{"id": "step1", "entity": "Asset", "filters": [{"field": "name", "operator": "=", "value": "Camera"}]}]})

    def test_filter_error_lists_supported_operators(self):
        planner = self._validator()
        with self.assertRaisesRegex(ValueError, "unsupported operator 'CONTAINS'.*allowed operators"):
            planner.validate({"steps": [{"id": "step1", "entity": "Asset", "filters": [{"field": "asset_name", "operator": "contains", "value": "Camera"}]}]})

    def test_filter_operator_is_normalized_case_insensitively(self):
        planner = self._validator()
        validated = planner.validate({"steps": [{"id": "step1", "entity": "Asset", "filters": [{"field": "asset_name", "operator": "like", "value": "Camera"}]}]})
        self.assertEqual(validated[0]["filters"][0]["operator"], "LIKE")

    def test_accepts_entity_heading_with_its_display_label(self):
        planner = SemanticQueryPlanner.__new__(SemanticQueryPlanner)
        planner.policy = QueryPlanPolicy()
        planner.mapping_relations = []
        mapping = {"label": "UCL入口指引", "properties": {"title": {"column": "title"}}}
        planner.mapper = type("Mapper", (), {
            "mappings": {"UCL入口指引": mapping},
            "get_entity": lambda _, entity: mapping if entity == "UCL入口指引" else None,
        })()

        validated = planner.validate({"steps": [{"id": "s1", "entity": "UCL入口指引（UCL入口指引）", "fields": ["title"]}]})

        self.assertEqual(validated[0]["entity"], "UCL入口指引")


if __name__ == "__main__":
    unittest.main()
