import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi import HTTPException
from langgraph.errors import GraphRecursionError
from openai import APITimeoutError

from app.api import query
from app.services.nl_query_graph import AGENT_RECURSION_LIMIT, MODEL_TIMEOUT_SECONDS


class AiQueryLatencyTests(unittest.TestCase):
    def test_graph_prepares_once_and_probes_only_the_entity_the_tool_reads(self):
        mappings = {
            "Asset": {
                "ingestion": {"source_id": "available", "source_table": "assets", "primary_key": "id"},
                "properties": {"name": {"column": "name"}},
            },
            "Unrelated": {
                "ingestion": {"source_id": "unavailable", "source_table": "other"},
            },
        }
        mapper = SimpleNamespace(mappings=mappings, get_entity=mappings.__getitem__)
        sources = [
            {"id": "available", "name": "Assets", "active": True, "source_type": "sqlite", "config": {"id": "available"}},
            {"id": "unavailable", "name": "Other", "active": True, "source_type": "google_sheets", "config": {"id": "unavailable"}},
        ]
        adapter = Mock(table_columns=Mock(return_value={"id", "name"}))
        repository = Mock()
        repository.list_entity_alignments.return_value = []
        repository.list_sources.return_value = sources

        def create_adapter(_, config):
            if config["id"] != "available":
                self.fail("The query tried to open an unrelated source")
            return adapter

        with patch.dict(os.environ, {"MY_MODEL_NAME": "test", "MY_MODEL_BASE_URL": "http://model.invalid"}), \
             patch.object(query, "state_repository", repository), \
             patch.object(query, "get_mapper", return_value=mapper) as get_mapper, \
             patch.object(query, "mapping_relations", return_value=[]), \
             patch("app.services.source_resolution.create_source_adapter", side_effect=create_adapter) as factory, \
             patch("app.services.source_resolution.source_config_with_runtime_password", side_effect=lambda source: source["config"]), \
             patch("app.services.nl_query_graph.ChatOpenAI") as model:
            graph = query.get_nl_graph("project")
            factory.assert_not_called()
            get_mapper.assert_called_once_with("project")
            model.assert_called_once()
            self.assertEqual(model.call_args.kwargs["timeout"], MODEL_TIMEOUT_SECONDS)
            self.assertEqual(model.call_args.kwargs["max_retries"], 0)

            self.assertIs(graph.query_service.source_for_entity("Asset"), adapter)
            self.assertIs(graph.query_service.source_for_entity("Asset"), adapter)
            adapter.table_columns.assert_called_once_with("assets")
            factory.assert_called_once()

        graph.schema_navigation = Mock()
        graph.schema_navigation.search.return_value = {"schemas": [], "count": 0}
        agent = Mock()
        agent.stream.return_value = iter([])
        with patch.object(graph, "_make_agent", return_value=agent):
            events = graph.stream_events("Find assets")
            self.assertEqual(next(events)["tool"], "schema_navigation")
            graph.schema_navigation.search.assert_not_called()
            self.assertEqual(next(events)["type"], "tool_result")
            graph.schema_navigation.search.assert_called_once_with("Find assets")
            self.assertEqual(next(events)["type"], "complete")
            self.assertEqual(agent.stream.call_args.kwargs["config"]["recursion_limit"], AGENT_RECURSION_LIMIT)

    def test_provider_timeout_and_agent_step_limit_have_actionable_errors(self):
        for error, detail in (
            (APITimeoutError(httpx.Request("POST", "http://model.invalid")), "AI 模型回應逾時"),
            (GraphRecursionError("step limit"), "AI 已達查詢步驟上限"),
        ):
            with self.subTest(error=type(error).__name__), self.assertRaises(HTTPException) as raised:
                with query._ai_query_errors():
                    raise error
            self.assertEqual(raised.exception.status_code, 504)
            self.assertIn(detail, raised.exception.detail)
