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
            return NLQueryGraph(MagicMock(), SimpleNamespace(sources={}, relation_rules=[]), project_id="test")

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
