import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.services.nl_query_graph import NLQueryGraph


def response(name=None, arguments=None, content=None):
    calls = [SimpleNamespace(function=SimpleNamespace(name=name, arguments=arguments))] if name else []
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=calls, content=content))])


class AdaptiveEntrypointTests(unittest.TestCase):
    def graph(self, messages):
        with patch.dict(os.environ, {"MY_MODEL_BASE_URL": "http://localhost:1", "MY_MODEL_NAME": "test"}), patch("app.services.nl_query_graph.OpenAI") as client, patch("app.services.nl_query_graph.build_schema_description", return_value="Asset"):
            client.return_value.chat.completions.create.side_effect = messages
            return NLQueryGraph(MagicMock(), SimpleNamespace(sources={}), project_id="test")

    def test_chat_needs_no_query_and_only_adaptive_tools_are_exposed(self):
        graph = self.graph([response(content="你好")])
        with patch("app.services.nl_query_graph.SemanticQueryPlanner") as executor:
            result = graph.run("你好")
            executor.assert_not_called()
        self.assertEqual(result["type"], "chat")
        tools = graph.client.chat.completions.create.call_args.kwargs["tools"]
        self.assertEqual({tool["function"]["name"] for tool in tools}, {"propose_next_query_step", "finish_adaptive_query"})
        self.assertFalse(hasattr(graph, "run_legacy"))
        self.assertFalse(hasattr(graph, "graph"))

    def test_invalid_json_recovers_and_summary_does_not_expose_rows(self):
        graph = self.graph([
            response("propose_next_query_step", "invalid"),
            response("propose_next_query_step", json.dumps({"id": "a", "entity": "Asset"})),
            response("finish_adaptive_query", json.dumps({"answer": "找到一筆"})),
        ])
        with patch("app.services.nl_query_graph.SemanticQueryPlanner") as executor:
            executor.return_value.execute_adaptive_step.return_value = {"data": [{"name": "private-row-value"}], "count": 1}
            result = graph.run("查資產")
            self.assertEqual(executor.return_value.execute_adaptive_step.call_count, 1)
        self.assertTrue(result["success"])
        self.assertFalse(result["adaptive_summaries"][-1]["handoff"]["allowed"])
        prompt = graph.client.chat.completions.create.call_args.kwargs["messages"]
        self.assertNotIn("private-row-value", str(prompt))

    def test_finish_without_execution_does_not_return_null_query_result(self):
        graph = self.graph([response("finish_adaptive_query", '{"answer":"done"}') for _ in range(5)])
        self.assertFalse(graph.run("查資產")["success"])

    def test_zero_row_route_restarts_and_allows_asset_to_ticket_handoff(self):
        ticket_rule = {"id": "ticket-asset", "source_entity": "MaintenanceTickets", "target_entity": "Assets", "source_column": "asset_code", "target_column": "asset_code"}
        graph = self.graph([
            response("propose_next_query_step", json.dumps({"id": "step1", "entity": "MaintenanceTickets", "fields": ["detail"], "filters": [{"field": "asset_name", "operator": "=", "value": "ESP32-CAM"}]})),
            response("propose_next_query_step", json.dumps({"id": "asset", "entity": "Assets", "fields": ["asset_code"], "filters": [{"field": "name", "operator": "=", "value": "ESP32-CAM"}]})),
            response("propose_next_query_step", json.dumps({"id": "step1", "entity": "MaintenanceTickets", "fields": ["detail"], "input": {"from_step": "asset", "relation_id": "ticket-asset"}})),
            response("finish_adaptive_query", json.dumps({"answer": "找到工單"})),
        ])
        graph.mapping_relations = [ticket_rule]
        graph.mapper.get_entity.return_value = {"ingestion": {"source_id": "postgres"}}
        with patch("app.services.nl_query_graph.SemanticQueryPlanner") as executor:
            outputs = iter([
                {"data": [], "count": 0},
                {"data": [{"asset_code": "CAM-001"}], "count": 1},
                {"data": [{"detail": "Camera stream is intermittent"}], "count": 1},
            ])

            def execute(session, payload):
                session._plans.append({"id": payload["id"], "entity": payload["entity"]})
                return next(outputs)

            executor.return_value.execute_adaptive_step.side_effect = execute
            result = graph.run("ESP32-CAM 的 detail 是甚麼")

        self.assertTrue(result["success"])
        self.assertEqual([step["entity"] for step in result["translated_query"]["steps"]], ["Assets", "MaintenanceTickets"])
        self.assertEqual(result["result"]["data"], [{"detail": "Camera stream is intermittent"}])
        self.assertEqual(result["adaptive_summaries"][0]["route_status"], "zero_rows_replan")
        self.assertEqual(executor.return_value.execute_adaptive_step.call_count, 3)
        calls = executor.return_value.execute_adaptive_step.call_args_list
        self.assertEqual([call.args[1]["id"] for call in calls], ["step-1", "step-2", "step-3"])
        self.assertEqual(calls[2].args[1]["input"]["from_step"], "step-2")

    def test_group_count_is_terminal_and_reports_per_parent_statistics(self):
        relation = {"id": "mapping:A:bs", "source_entity": "A", "target_entity": "B", "source_column": "id", "target_column": "a_id"}
        graph = self.graph([
            response("propose_next_query_step", json.dumps({"id": "a", "entity": "A", "operation": "records", "fields": ["id", "name"]})),
            response("propose_next_query_step", json.dumps({"id": "b", "entity": "B", "operation": "group_count", "input": {"from_step": "step-1", "relation_id": "mapping:A:bs"}})),
        ])
        graph.mapping_relations = [relation]
        graph.mapper.get_entity.return_value = {"ingestion": {"source_id": "postgres"}}
        with patch("app.services.nl_query_graph.SemanticQueryPlanner") as executor:
            def execute(session, payload):
                session._plans.append({"id": payload["id"], "entity": payload["entity"]})
                if payload["entity"] == "A":
                    return {"data": [{"id": 1, "name": "Sensor"}], "count": 1}
                return {"data": [{"id": 1, "name": "Sensor", "related_count": 2}], "count": 1, "aggregation": {"operation": "group_count", "value": 1, "exact": True, "total_related_count": 2}}

            executor.return_value.execute_adaptive_step.side_effect = execute
            result = graph.run("A表每筆資料各有幾筆B明細")

        self.assertTrue(result["success"])
        self.assertEqual(executor.return_value.execute_adaptive_step.call_count, 2)
        self.assertEqual(result["result"]["data"][0]["related_count"], 2)
        self.assertIn("關聯筆數統計", result["reply"])
        self.assertFalse(result["adaptive_summaries"][-1]["handoff"]["allowed"])
