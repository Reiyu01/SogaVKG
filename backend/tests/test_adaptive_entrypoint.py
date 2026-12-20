import json
import os
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.services.nl_query_graph import NLQueryGraph

READ_ONLY_TOOLS = {"search_schema", "search_vocabulary", "search_records", "list_records", "count_records", "group_count_records"}


class ScriptedChatModel(BaseChatModel):
    """Replays fixed model turns and records what the agent showed the model."""

    script: list[AIMessage]
    calls: list[list[Any]] = []
    bound_tools: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        self.bound_tools = [tool.name for tool in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append(list(messages))
        return ChatResult(generations=[ChatGeneration(message=self.script[len(self.calls) - 1])])


def reply(text):
    return AIMessage(content=text)


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call-{name}-{len(json.dumps(args))}"}])


class FakeSource:
    def __init__(self, tables):
        self.tables = tables
        self.queries = []

    def _matches(self, row, filters):
        return all(row.get(item["column"]) == item["value"] for item in filters)

    def query_rows(self, table, *, columns, filters, limit, offset):
        self.queries.append((table, filters))
        rows = [row for row in self.tables[table] if self._matches(row, filters)]
        return [{column: row.get(column) for column in columns} for row in rows[offset:offset + limit]]

    def group_value_counts(self, table, *, primary_key, group_column, filters):
        counts = {}
        for row in self.tables[table]:
            if self._matches(row, filters):
                counts[row[group_column]] = counts.get(row[group_column], 0) + 1
        return [{"value": value, "count": count} for value, count in counts.items()]


MAPPINGS = {
    "Assets": {
        "ingestion": {"source_id": "db", "source_table": "assets", "primary_key": "id"},
        "properties": {"asset_code": {"column": "asset_code"}, "name": {"column": "name"}},
    },
    "MaintenanceTickets": {
        "ingestion": {"source_id": "db", "source_table": "tickets", "primary_key": "id"},
        "properties": {"asset_code": {"column": "asset_code"}, "detail": {"column": "detail"}, "status": {"column": "status"}},
    },
}

TABLES = {
    "assets": [{"id": 1, "asset_code": "CAM-001", "name": "ESP32-CAM"}],
    "tickets": [
        {"id": 10, "asset_code": "CAM-001", "detail": "Camera stream is intermittent", "status": "open"},
        {"id": 11, "asset_code": "CAM-001", "detail": "Lens replaced", "status": "closed"},
        {"id": 12, "asset_code": "CAM-002", "detail": "Power issue", "status": "open"},
    ],
}


class AdaptiveEntrypointTests(unittest.TestCase):
    def graph(self, script, schema_hits=()):
        model = ScriptedChatModel(script=script, calls=[], bound_tools=[])
        source = FakeSource(TABLES)
        mapper = SimpleNamespace(mappings=MAPPINGS, get_entity=MAPPINGS.__getitem__)
        query_service = Mock()
        query_service.source_for_entity.return_value = source
        navigation = Mock()
        navigation.search.return_value = {
            "count": len(schema_hits), "retrieval": "lexical",
            "schemas": [{"entity": entity, "schema": f"## Entity: {entity}"} for entity in schema_hits],
        }
        with patch.dict(os.environ, {"MY_MODEL_BASE_URL": "http://localhost:1", "MY_MODEL_NAME": "test", "AI_QUERY_PLANNER": "off"}), \
             patch("app.services.nl_query_graph.ChatOpenAI", return_value=model):
            graph = NLQueryGraph(mapper, query_service, project_id="test",
                                 source_profiles=[{"id": "db", "name": "Maintenance DB"}], schema_navigation=navigation)
        return graph, model, source

    def test_chat_needs_no_query_and_only_read_only_tools_are_exposed(self):
        graph, model, source = self.graph([reply("你好")])

        result = graph.run("你好")

        self.assertEqual(result["type"], "chat")
        self.assertEqual(result["reply"], "你好")
        self.assertEqual(source.queries, [])
        self.assertEqual(set(model.bound_tools), READ_ONLY_TOOLS)

    def test_invalid_tool_input_is_reported_and_the_model_recovers(self):
        graph, model, source = self.graph([
            call("search_records", entity="Assets", fields=["asset_code"], filters=[{"field": "name", "value": "ESP32-CAM"}]),
            call("search_records", entity="Assets", fields=["asset_code", "secret_column"], filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]),
            call("search_records", entity="Assets", fields=["asset_code"], filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]),
            reply("資產代碼是 CAM-001"),
        ], schema_hits=["Assets"])

        result = graph.run("ESP32-CAM 的資產代碼")

        self.assertTrue(result["success"])
        self.assertEqual(result["type"], "query")
        self.assertEqual(result["result"]["data"], [{"asset_code": "CAM-001"}])
        tool_calls = result["translated_query"]["tool_calls"]
        self.assertIn("工具輸入格式錯誤", tool_calls[0]["error"])
        self.assertEqual(tool_calls[1]["field_validation"]["invalid_fields"], ["secret_column"])
        self.assertNotIn("error", tool_calls[2])
        # Only the corrected call reached the source.
        self.assertEqual(len(source.queries), 1)
        # Each error was shown to the model before it retried.
        self.assertIn("工具輸入格式錯誤", str(model.calls[1][-1].content))
        self.assertIn("available_fields", str(model.calls[2][-1].content))

    def test_reply_without_tool_calls_does_not_return_a_null_query_result(self):
        graph, _, source = self.graph([reply("目前沒有需要查詢的資料")], schema_hits=["Assets"])

        result = graph.run("查資產")

        self.assertEqual(result["type"], "chat")
        self.assertNotIn("result", result)
        self.assertEqual(result["adaptive_summaries"][0]["operation"], "schema_search")
        self.assertEqual(source.queries, [])

    def test_zero_row_search_is_not_widened_and_keys_carry_to_the_next_entity(self):
        graph, model, source = self.graph([
            call("search_records", entity="MaintenanceTickets", fields=["detail"], filters=[{"field": "asset_code", "operator": "=", "value": "ESP32-CAM"}]),
            call("list_records", entity="MaintenanceTickets", fields=["detail"]),
            call("search_records", entity="Assets", fields=["asset_code"], filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]),
            call("search_records", entity="MaintenanceTickets", fields=["detail"], filters=[{"field": "asset_code", "operator": "=", "value": "CAM-001"}]),
            reply("ESP32-CAM 有兩筆工單"),
        ], schema_hits=["Assets", "MaintenanceTickets"])

        result = graph.run("ESP32-CAM 的 detail 是甚麼")

        self.assertTrue(result["success"])
        tool_calls = result["translated_query"]["tool_calls"]
        self.assertEqual(tool_calls[0]["result_count"], 0)
        self.assertIn("不可清除條件", tool_calls[1]["error"])
        self.assertEqual(result["result"]["data"], [{"detail": "Camera stream is intermittent"}, {"detail": "Lens replaced"}])
        self.assertEqual(result["result"]["lineage"]["entities"], ["MaintenanceTickets", "Assets"])
        # The blocked unfiltered listing never read the source.
        self.assertEqual([table for table, _ in source.queries], ["tickets", "assets", "tickets"])
        self.assertIn("CAM-001", str(model.calls[3][-1].content))

    def test_group_count_is_reported_separately_from_record_results(self):
        graph, _, _ = self.graph([
            call("search_records", entity="MaintenanceTickets", fields=["detail"], filters=[{"field": "asset_code", "operator": "=", "value": "CAM-001"}]),
            call("group_count_records", entity="MaintenanceTickets", group_by="status"),
            reply("CAM-001 有兩筆工單；全部工單中 open 2 筆、closed 1 筆"),
        ], schema_hits=["MaintenanceTickets"])

        result = graph.run("CAM-001 的工單，以及各狀態工單數")

        self.assertTrue(result["success"])
        self.assertEqual(result["result"]["count"], 2)
        self.assertEqual(result["result"]["operation"], "records")
        aggregation = result["verified_aggregations"][0]
        self.assertEqual(aggregation["aggregation"]["operation"], "group_count")
        self.assertEqual(aggregation["aggregation"]["total_record_count"], 3)
        self.assertEqual({item["value"]: item["count"] for item in aggregation["data"]}, {"open": 2, "closed": 1})


if __name__ == "__main__":
    unittest.main()
