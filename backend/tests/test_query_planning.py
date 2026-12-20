import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.api.query import _audit_query_plan
from app.prompts import PROMPT_DIR_ENV, PromptTemplateError, list_prompts, load_prompt, render_prompt
from app.services.nl_query_graph import NLQueryGraph
from app.services.query_planning import (
    PlanError,
    QueryPipelineSettings,
    SubQuestion,
    dependency_levels,
    extract_json_object,
    normalize_plan,
    rule_verification,
)
from app.services.schema_navigation import SchemaNavigationService

CATALOG = [
    {"entity": "Assets", "label": "設備", "description": "設備清單"},
    {"entity": "Loans", "label": "借用紀錄", "description": "設備借用與保管地點"},
]


class PromptRegistryTests(unittest.TestCase):
    def test_every_bundled_prompt_loads_and_declares_its_variables(self):
        names = {template.id for template in list_prompts()}
        self.assertTrue({
            "query.agent_system", "query.planner", "query.subquestion", "query.verifier", "query.synthesizer",
            "builder.schema_description", "builder.import_plan", "builder.relation_semantics",
            "pipelines.document_extraction",
        } <= names)

    def test_rendering_requires_exactly_the_declared_variables(self):
        with self.assertRaises(PromptTemplateError):
            render_prompt("builder/schema_description", target_entity="{}")
        with self.assertRaises(PromptTemplateError):
            render_prompt("builder/schema_description", target_entity="{}", project_schema="[]", extra="x")
        rendered = render_prompt("builder/schema_description", target_entity='{"entity": "Assets"}', project_schema="[]")
        self.assertIn('TARGET_ENTITY={"entity": "Assets"}', rendered.text)
        self.assertEqual(rendered.audit()["id"], "builder.schema_description")
        self.assertNotIn("text", rendered.audit())

    def test_agent_prompt_keeps_the_original_rules_and_schema_section(self):
        text = render_prompt("query/agent_system", planning_context="", schema_context="## Entity: Assets").text
        self.assertTrue(text.startswith("你是資料查詢助理。"))
        self.assertTrue(text.endswith("## 本次問題的相關 Schema\n## Entity: Assets"))

    def test_invalid_names_are_rejected(self):
        for name in ("../secrets", "query/../../x", "Query/Planner"):
            with self.assertRaises(PromptTemplateError):
                load_prompt(name)

    def test_deployment_override_replaces_a_template_with_the_same_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "builder"
            target.mkdir()
            (target / "schema_description.md").write_text(
                "---\nid: builder.schema_description\nversion: 9-custom\nvariables: [target_entity, project_schema]\n---\n"
                "CUSTOM {{ target_entity }} {{ project_schema }}\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {PROMPT_DIR_ENV: directory}):
                rendered = render_prompt("builder/schema_description", target_entity="A", project_schema="B")
            self.assertEqual(rendered.text, "CUSTOM A B")
            self.assertEqual(rendered.audit()["version"], "9-custom")
            self.assertTrue(rendered.audit()["overridden"])

            (target / "schema_description.md").write_text(
                "---\nid: builder.schema_description\nversion: 2\nvariables: [target_entity]\n---\n{{ target_entity }}\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {PROMPT_DIR_ENV: directory}), self.assertRaises(PromptTemplateError):
                load_prompt("builder/schema_description")

    def test_placeholders_must_match_declared_variables(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "builder"
            target.mkdir()
            (target / "schema_description.md").write_text(
                "---\nid: x\nversion: 1\nvariables: [target_entity, project_schema]\n---\n{{ target_entity }} {{ typo }}\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {PROMPT_DIR_ENV: directory}), self.assertRaises(PromptTemplateError):
                load_prompt("builder/schema_description")


class PlanNormalizationTests(unittest.TestCase):
    def plan(self, **raw):
        return normalize_plan(raw, question="原問題", catalog=CATALOG, max_sub_questions=3)

    def test_simple_plan_answers_the_original_question_and_keeps_only_known_entities(self):
        plan = self.plan(intent="查設備", complexity="simple", subject="ESP8266：開發板",
                         table_guesses=[{"table": "設備清單", "why": "列管設備", "keywords": ["設備", "數量", "設備", 3]},
                                        {"table": "設備清單", "why": "重複"}, {"table": "  ", "why": "空白"},
                                        {"table": "感測器列表", "keywords": []}],
                         value_terms=["ESP8266全功能測試版"], candidate_entities=["Assets", "借用紀錄", "Invented"],
                         sub_questions=[{"id": "q1", "question": "改寫過的問題"}])
        self.assertEqual(plan.complexity, "simple")
        self.assertEqual([item.question for item in plan.sub_questions], ["原問題"])
        self.assertEqual([guess.table for guess in plan.table_guesses], ["設備清單", "感測器列表"])
        self.assertEqual(plan.retrieval_queries, ["設備清單 設備 數量", "感測器列表"])
        self.assertEqual(plan.subject, "ESP8266：開發板")
        self.assertEqual(plan.candidate_entities, ["Assets", "Loans"])

    def test_compound_plan_orders_waves_by_dependency(self):
        plan = self.plan(complexity="compound", sub_questions=[
            {"id": "q1", "question": "找設備"},
            {"id": "q2", "question": "數量", "depends_on": ["q1"]},
            {"id": "q3", "question": "地點", "depends_on": ["q1"]},
        ])
        self.assertEqual([[item.id for item in level] for level in plan.levels()], [["q1"], ["q2", "q3"]])

    def test_broken_dependency_graphs_degrade_to_one_step_with_hints(self):
        cyclic = self.plan(complexity="compound", table_guesses=[{"table": "設備"}], sub_questions=[
            {"id": "q1", "question": "a", "depends_on": ["q2"]}, {"id": "q2", "question": "b", "depends_on": ["q1"]},
        ])
        self.assertEqual(cyclic.complexity, "simple")
        self.assertIn("循環", cyclic.degraded_reason)
        self.assertEqual(cyclic.retrieval_queries, ["設備"])
        dangling = self.plan(complexity="compound", sub_questions=[
            {"id": "q1", "question": "a"}, {"id": "q2", "question": "b", "depends_on": ["q9"]},
        ])
        self.assertIn("不存在", dangling.degraded_reason)
        too_many = self.plan(complexity="compound", sub_questions=[{"id": f"q{i}", "question": "x"} for i in range(5)])
        self.assertIn("上限", too_many.degraded_reason)

    def test_replans_namespace_their_ids(self):
        plan = normalize_plan({"complexity": "compound", "sub_questions": [
            {"id": "q1", "question": "a"}, {"id": "q2", "question": "b", "depends_on": ["q1"]},
        ]}, question="原問題", catalog=CATALOG, max_sub_questions=3, attempt=1, use_original_question=False)
        self.assertEqual([(item.id, item.depends_on) for item in plan.sub_questions], [("r1-q1", []), ("r1-q2", ["r1-q1"])])

    def test_invalid_output_is_rejected(self):
        with self.assertRaises(PlanError):
            extract_json_object("沒有 JSON")
        with self.assertRaises(PlanError):
            normalize_plan({"complexity": "maybe"}, question="q", catalog=CATALOG, max_sub_questions=3)
        self.assertEqual(extract_json_object('<think>{"x": 0}</think>```json\n{"a": 1}\n```'), {"a": 1})

    def test_cycles_are_detected(self):
        with self.assertRaises(PlanError):
            dependency_levels([SubQuestion("a", "x", ["b"]), SubQuestion("b", "y", ["a"])])

    def test_rule_verification(self):
        ok = SubQuestion("q1", "x", status="answered")
        empty = SubQuestion("q2", "y", status="answered", signals=["empty_results"])
        self.assertEqual(rule_verification([ok], 1).status, "complete")
        self.assertEqual(rule_verification([ok, empty], 1).status, "needs_replan")
        self.assertEqual(rule_verification([ok, empty], 0).status, "unanswerable")
        unmapped = SubQuestion("q3", "z", status="answered", signals=["all_tools_failed", "unmapped_field"])
        self.assertEqual(rule_verification([unmapped], 1).status, "needs_replan")

    def test_settings_are_bounded(self):
        with patch.dict(os.environ, {"AI_QUERY_MAX_REPLANS": "99", "AI_QUERY_MAX_PARALLEL": "0",
                                     "AI_QUERY_VERIFIER": "bogus", "AI_QUERY_PLANNER": "off"}):
            settings = QueryPipelineSettings.from_env()
        self.assertEqual((settings.max_replans, settings.max_parallel, settings.verifier_mode, settings.planner_enabled),
                         (3, 1, "auto", False))


class SchemaSearchManyTests(unittest.TestCase):
    def test_pinned_entities_come_first_and_rankings_are_fused(self):
        mappings = {
            "Assets": {"label": "設備", "description": "設備品項與庫存數量", "properties": {"name": {"column": "name"}}},
            "Loans": {"label": "借用紀錄", "description": "設備借用地點與保管單位", "properties": {"place": {"column": "place"}}},
            "Invoices": {"label": "發票", "description": "採購發票", "properties": {"amount": {"column": "amount"}}},
        }
        service = SchemaNavigationService(Mock(), "p", SimpleNamespace(mappings=mappings))
        with patch.dict(os.environ, {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}):
            only_question = service.search_many(["ESP8266全功能測試版 還有幾個 哪裡能借到"], limit=2)
            planned = service.search_many(["ESP8266全功能測試版 還有幾個 哪裡能借到", "設備 庫存 數量", "借用 地點 保管單位"],
                                          limit=3, pinned=["Invoices"], label="原問題")
        # The raw question shares no wording with any concept: nothing is found.
        self.assertEqual(only_question["schemas"], [])
        entities = [item["entity"] for item in planned["schemas"]]
        self.assertEqual(entities[0], "Invoices")
        self.assertEqual(set(entities[1:]), {"Assets", "Loans"})
        self.assertEqual(planned["query"], "原問題")
        self.assertEqual(planned["retrieval"], "lexical_fallback")


# ---------------------------------------------------------------------------
# End-to-end pipeline with a scripted model
# ---------------------------------------------------------------------------

MAPPINGS = {
    "Assets": {
        "label": "設備",
        "ingestion": {"source_id": "db", "source_table": "assets", "primary_key": "id"},
        "properties": {"asset_code": {"column": "asset_code"}, "name": {"column": "name"}},
    },
    "MaintenanceTickets": {
        "label": "維修工單",
        "ingestion": {"source_id": "db", "source_table": "tickets", "primary_key": "id"},
        "properties": {"asset_code": {"column": "asset_code"}, "detail": {"column": "detail"}, "status": {"column": "status"}},
    },
}
TABLES = {
    "assets": [{"id": 1, "asset_code": "CAM-001", "name": "ESP32-CAM"}],
    "tickets": [
        {"id": 10, "asset_code": "CAM-001", "detail": "Camera stream is intermittent", "status": "open"},
        {"id": 12, "asset_code": "CAM-002", "detail": "Power issue", "status": "open"},
    ],
}


class FakeSource:
    def __init__(self):
        self.queries = []

    def query_rows(self, table, *, columns, filters, limit, offset):
        self.queries.append((table, [(item["column"], item["value"]) for item in filters]))
        def matches(row, item):
            if item["operator"] == "LIKE":
                return str(item["value"]).casefold() in str(row.get(item["column"]) or "").casefold()
            return row.get(item["column"]) == item["value"]
        rows = [row for row in TABLES[table] if all(matches(row, item) for item in filters)]
        return [{column: row.get(column) for column in columns} for row in rows[offset:offset + limit]]


class RoutingChatModel(BaseChatModel):
    """Answers by role: planner/verifier/synthesizer by system prompt, agents by sub-question."""

    routes: dict[str, Any]
    seen: list[tuple[str, list[Any]]] = []

    @property
    def _llm_type(self) -> str:
        return "routing"

    def bind_tools(self, tools, **kwargs):
        return self

    def _role(self, messages):
        system = next((str(item.content) for item in messages if isinstance(item, SystemMessage)), "")
        if "查詢規劃器" in system:
            return "planner"
        if "結果檢查器" in system:
            return "verifier"
        if "回答整理者" in system:
            return "synthesizer"
        human = next((str(item.content) for item in messages if isinstance(item, HumanMessage)), "")
        for key in self.routes:
            if key.startswith("agent:") and key[6:] in human:
                return key
        return "agent"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        role = self._role(messages)
        self.seen.append((role, list(messages)))
        script = self.routes[role]
        turns = sum(1 for item in messages if isinstance(item, ToolMessage))
        if role in {"planner", "verifier"}:
            index = sum(1 for seen_role, _ in self.seen if seen_role == role) - 1
            message = script[min(index, len(script) - 1)]
        elif isinstance(script, list):
            message = script[min(turns, len(script) - 1)]
        else:
            message = script
        if isinstance(message, (dict, str)) and not isinstance(message, AIMessage):
            message = AIMessage(content=message if isinstance(message, str) else json.dumps(message, ensure_ascii=False))
        return ChatResult(generations=[ChatGeneration(message=message)])


def call(name, call_id, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


class PlannedPipelineTests(unittest.TestCase):
    def build(self, routes, *, env=None, vocabulary=None):
        model = RoutingChatModel(routes=routes, seen=[])
        source = FakeSource()
        mapper = SimpleNamespace(mappings=MAPPINGS, get_entity=MAPPINGS.__getitem__)
        query_service = Mock()
        query_service.source_for_entity.return_value = source
        navigation = Mock()
        def search_many(queries, limit=6, pinned=(), label=None):
            # Each query matches the entities whose label it mentions.
            per_query = [[entity for entity, mapping in MAPPINGS.items() if mapping["label"] in query] for query in queries]
            ranked = list(dict.fromkeys([*pinned, *[entity for hits in per_query for entity in hits]])) or ["Assets", "MaintenanceTickets"]
            return {"count": len(ranked), "retrieval": "lexical", "query": label, "ranked": ranked, "per_query": per_query,
                    "schemas": [{"entity": entity, "schema": f"## Entity: {entity}"} for entity in ranked]}
        navigation.search_many.side_effect = search_many
        settings = {"MY_MODEL_BASE_URL": "http://localhost:1", "MY_MODEL_NAME": "test", "AI_QUERY_PLANNER": "on",
                    "AI_QUERY_MAX_PARALLEL": "1", **(env or {})}
        with patch.dict(os.environ, settings), patch("app.services.nl_query_graph.ChatOpenAI", return_value=model):
            graph = NLQueryGraph(mapper, query_service, project_id="test", source_profiles=[{"id": "db", "name": "Maintenance DB"}],
                                 schema_navigation=navigation, vocabulary_service=vocabulary)
            graph.planning_model()
        return graph, model, source, navigation

    def test_simple_plan_uses_vocabulary_hits_for_retrieval_and_answers_directly(self):
        vocabulary = Mock()
        vocabulary.search.return_value = {"retrieval": "lexical", "count": 1, "terms": [{
            "value": "ESP32-CAM", "entity": "Assets", "property": "name", "entity_label": "設備", "property_label": "名稱",
            "source_name": "Maintenance DB", "occurrences": 1, "score": 1.5,
        }]}
        graph, model, source, navigation = self.build({
            "planner": [{"intent": "查設備代碼", "complexity": "simple", "table_guesses": [{"table": "設備", "keywords": ["代碼"]}],
                         "value_terms": ["ESP32 CAM"], "candidate_entities": [], "sub_questions": []}],
            "agent": [call("search_records", "c1", entity="Assets", fields=["asset_code"],
                           filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]),
                      AIMessage(content="資產代碼是 CAM-001")],
        }, vocabulary=vocabulary)

        events = list(graph.stream_events("ESP32 CAM 的資產代碼"))

        kinds = [event["type"] for event in events]
        self.assertEqual(kinds[:2], ["stage", "plan"])
        # A clean single-step answer is not sent to the model-based checker.
        self.assertEqual([event["source"] for event in events if event["type"] == "verification"], ["skipped"])
        navigation.search_many.assert_called_once()
        self.assertEqual(navigation.search_many.call_args.kwargs["pinned"], ["Assets"])
        self.assertEqual(navigation.search_many.call_args.args[0][1:], ["設備 代碼"])
        check = next(event for event in events if event["type"] == "table_check")
        self.assertEqual(check["confirmed_tables"], ["Assets"])
        self.assertEqual(check["candidate_tables"][0]["via"], "vocabulary")
        agent_system = next(str(messages[0].content) for role, messages in model.seen if role == "agent")
        self.assertIn("實際寫法「ESP32-CAM」，位於 Assets.name", agent_system)
        self.assertIn("## 確認表", agent_system)
        self.assertIn("Assets（設備）：name 欄位找到「ESP32-CAM」", agent_system)
        response = events[-1]["response"]
        self.assertEqual(response["reply"], "資產代碼是 CAM-001")
        self.assertEqual(response["result"]["data"], [{"asset_code": "CAM-001"}])
        self.assertEqual(response["query_plan"]["complexity"], "simple")
        self.assertEqual({item["id"] for item in response["query_plan"]["prompts"]}, {"query.planner", "query.agent_system"})
        self.assertEqual([call["stage"] for call in response["query_performance"]["model_call_details"]], ["planner", "agent", "agent"])
        self.assertIn("詞彙索引", [step["entity"] for step in response["adaptive_summaries"]])
        audit = _audit_query_plan(response)
        self.assertEqual(audit["planning"]["complexity"], "simple")
        self.assertNotIn("ESP32", json.dumps(audit["planning"], ensure_ascii=False))

    def test_dependent_sub_question_receives_earlier_results_and_answer_is_synthesized(self):
        graph, model, source, _ = self.build({
            "planner": [{"intent": "查設備工單", "complexity": "compound", "table_guesses": [{"table": "設備"}, {"table": "維修工單"}],
                         "value_terms": [], "candidate_entities": ["Assets"], "sub_questions": [
                             {"id": "q1", "question": "找出名稱為 ESP32-CAM 的設備代碼", "depends_on": []},
                             {"id": "q2", "question": "ESP32-CAM 的維修工單內容", "depends_on": ["q1"]}]}],
            "agent:（q1）": [call("search_records", "a1", entity="Assets", fields=["asset_code"],
                                 filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]),
                            AIMessage(content="代碼是 CAM-001")],
            "agent:（q2）": [call("search_records", "b1", entity="MaintenanceTickets", fields=["detail"],
                                 filters=[{"field": "asset_code", "operator": "=", "value": "CAM-001"}]),
                            AIMessage(content="工單：Camera stream is intermittent")],
            "verifier": [{"status": "complete", "unanswered": [], "reason": "都有資料", "feedback": ""}],
            "synthesizer": AIMessage(content="ESP32-CAM（CAM-001）有一張工單：Camera stream is intermittent。"),
        })

        events = list(graph.stream_events("ESP32-CAM 有哪些維修工單"))

        q2_prompt = next(messages for role, messages in model.seen if role == "agent:（q2）")
        q2_user = next(str(item.content) for item in q2_prompt if isinstance(item, HumanMessage))
        self.assertIn("前面子問題的結果", q2_user)
        self.assertIn("CAM-001", q2_user)
        self.assertIn("你現在只負責子問題 q2", str(q2_prompt[0].content))
        kinds = [event["type"] for event in events]
        self.assertLess(kinds.index("subquestion_complete"), kinds.index("verification"))
        self.assertIn({"type": "stage", "stage": "synthesizing"}, events)
        deltas = "".join(event["text"] for event in events if event["type"] == "answer_delta")
        self.assertEqual(deltas, "ESP32-CAM（CAM-001）有一張工單：Camera stream is intermittent。")
        response = events[-1]["response"]
        self.assertEqual(response["reply"], deltas)
        self.assertEqual([item["subquestion_id"] for item in response["translated_query"]["tool_calls"] if item.get("tool") == "search_records"], ["q1", "q2"])
        self.assertEqual([item["status"] for item in response["query_plan"]["sub_questions"]], ["answered", "answered"])
        self.assertEqual(response["query_plan"]["verification"]["status"], "complete")
        self.assertEqual(source.queries, [("assets", [("name", "ESP32-CAM")]), ("tickets", [("asset_code", "CAM-001")])])

    def test_empty_result_triggers_verification_and_one_replan(self):
        graph, model, source, _ = self.build({
            "planner": [
                {"intent": "查設備代碼", "complexity": "simple", "table_guesses": [{"table": "設備"}], "value_terms": [], "sub_questions": []},
                {"intent": "改用正確寫法", "complexity": "simple", "table_guesses": [{"table": "設備"}], "value_terms": [],
                 "sub_questions": [{"id": "q1", "question": "名稱為 ESP32-CAM 的設備代碼"}]},
            ],
            "agent": [call("search_records", "c1", entity="Assets", fields=["asset_code"],
                           filters=[{"field": "name", "operator": "=", "value": "ESP32 CAM"}]),
                      AIMessage(content="查無資料")],
            "agent:（r1-q1）": [call("search_records", "c2", entity="Assets", fields=["asset_code"],
                                    filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]),
                               AIMessage(content="代碼是 CAM-001")],
            "verifier": [{"status": "needs_replan", "unanswered": ["q1"], "reason": "名稱寫法可能不同", "feedback": "改用 ESP32-CAM"}],
            "synthesizer": AIMessage(content="ESP32-CAM 的資產代碼是 CAM-001。"),
        })

        events = list(graph.stream_events("ESP32 CAM 的代碼"))

        kinds = [event["type"] for event in events]
        self.assertIn("replan", kinds)
        # The first (direct) answer was streamed, then withdrawn before the final one.
        self.assertLess(kinds.index("answer_delta"), kinds.index("answer_reset"))
        self.assertEqual(kinds.index("answer_reset"), kinds.index("replan") - 1)
        replanner_input = json.loads(next(str(messages[-1].content) for role, messages in model.seen[1:] if role == "planner"))
        self.assertEqual(replanner_input["previous_attempt"]["verifier"]["unanswered"], ["q1"])
        response = events[-1]["response"]
        plan = response["query_plan"]
        self.assertEqual(plan["replans"], 1)
        self.assertEqual([(item["id"], item["status"]) for item in plan["sub_questions"]], [("q1", "superseded"), ("r1-q1", "answered")])
        self.assertEqual(response["reply"], "ESP32-CAM 的資產代碼是 CAM-001。")
        self.assertEqual(len(source.queries), 2)

    def test_planner_failure_falls_back_to_the_single_agent_flow(self):
        graph, _, _, navigation = self.build({
            "planner": ["這不是 JSON"],
            "agent": AIMessage(content="你好"),
        })
        navigation.search.return_value = {"count": 0, "retrieval": "lexical", "schemas": []}

        response = graph.run("你好")

        self.assertEqual(response["reply"], "你好")
        self.assertTrue(response["query_plan"]["fallback"])
        navigation.search.assert_called_once()
        navigation.search_many.assert_not_called()

    def test_independent_sub_questions_run_in_parallel_and_merge_in_plan_order(self):
        started = threading.Barrier(2, timeout=5)

        class Barrier(RoutingChatModel):
            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                role = self._role(messages)
                if role.startswith("agent:") and not any(isinstance(item, ToolMessage) for item in messages):
                    started.wait()  # both agents must be in flight at the same time
                return super()._generate(messages, stop, run_manager, **kwargs)

        routes = {
            "planner": [{"intent": "兩件事", "complexity": "compound", "table_guesses": [{"table": "設備"}, {"table": "工單"}], "value_terms": [],
                         "sub_questions": [{"id": "q1", "question": "設備清單"}, {"id": "q2", "question": "工單清單"}]}],
            "agent:（q1）": [call("search_records", "a1", entity="Assets", fields=["asset_code"],
                                 filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]), AIMessage(content="一台")],
            "agent:（q2）": [call("search_records", "b1", entity="MaintenanceTickets", fields=["detail"],
                                 filters=[{"field": "status", "operator": "=", "value": "open"}]), AIMessage(content="兩張")],
            "verifier": [{"status": "complete", "unanswered": [], "reason": "ok", "feedback": ""}],
            "synthesizer": AIMessage(content="一台設備、兩張工單。"),
        }
        model = Barrier(routes=routes, seen=[])
        graph, _, _, _ = self.build(routes, env={"AI_QUERY_MAX_PARALLEL": "2"})
        graph.model = model
        graph._planner_model = model

        response = graph.run("設備和工單")

        self.assertEqual([item["subquestion_id"] for item in response["translated_query"]["tool_calls"] if item.get("tool") == "search_records"], ["q1", "q2"])
        self.assertEqual(response["reply"], "一台設備、兩張工單。")

    def test_a_failing_sub_question_is_reported_and_the_rest_is_answered(self):
        class Failing(RoutingChatModel):
            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                if self._role(messages) == "agent:（q2）":
                    raise ConnectionError("model offline")
                return super()._generate(messages, stop, run_manager, **kwargs)

        routes = {
            "planner": [{"intent": "兩件事", "complexity": "compound", "table_guesses": [{"table": "設備"}], "value_terms": [],
                         "sub_questions": [{"id": "q1", "question": "設備清單"}, {"id": "q2", "question": "工單清單"}]}],
            "agent:（q1）": [call("search_records", "a1", entity="Assets", fields=["asset_code"],
                                 filters=[{"field": "name", "operator": "=", "value": "ESP32-CAM"}]), AIMessage(content="一台")],
            "agent:（q2）": AIMessage(content="unused"),
            "verifier": ["broken"],
            "synthesizer": AIMessage(content="一台設備；工單目前查不到。"),
        }
        model = Failing(routes=routes, seen=[])
        graph, _, _, _ = self.build(routes, env={"AI_QUERY_MAX_REPLANS": "0"})
        graph.model = model
        graph._planner_model = model

        response = graph.run("設備和工單")

        statuses = {item["id"]: item["status"] for item in response["query_plan"]["sub_questions"]}
        self.assertEqual(statuses, {"q1": "answered", "q2": "failed"})
        # The verifier output was unusable, so the rule-based verdict applied.
        self.assertEqual(response["query_plan"]["verification"]["source"], "rules")
        self.assertEqual(response["query_plan"]["verification"]["status"], "unanswerable")
        self.assertIn("notice", response)

    def test_tables_are_confirmed_by_searching_their_name_column(self):
        graph, model, source, _ = self.build({
            "planner": [{"subject": "ESP32-CAM：攝影模組", "intent": "查工單", "complexity": "simple",
                         "table_guesses": [{"table": "維修工單", "keywords": ["維修"]}, {"table": "設備", "keywords": ["模組"]}],
                         "value_terms": ["ESP32-CAM"]}],
            "agent": AIMessage(content="有一台"),
        })
        with patch.dict(MAPPINGS["Assets"], {"display_property": "name"}), \
             patch.dict(MAPPINGS["MaintenanceTickets"], {"display_property": "detail"}):
            events = list(graph.stream_events("ESP32-CAM 在哪"))

        check = next(event for event in events if event["type"] == "table_check")
        by_entity = {item["entity"]: item for item in check["candidate_tables"]}
        self.assertTrue(by_entity["Assets"]["confirmed"])
        self.assertEqual((by_entity["Assets"]["via"], by_entity["Assets"]["matched_value"]), ("source_search", "ESP32-CAM"))
        self.assertFalse(by_entity["MaintenanceTickets"]["confirmed"])
        self.assertTrue(by_entity["MaintenanceTickets"]["checked"])
        self.assertIn(("assets", [("name", "ESP32-CAM")]), source.queries)
        plan = events[-1]["response"]["query_plan"]
        self.assertEqual(plan["confirmed_tables"], ["Assets"])
        self.assertEqual([guess["matched_entities"] for guess in plan["table_guesses"]], [["MaintenanceTickets"], ["Assets"]])
        agent_system = next(str(messages[0].content) for role, messages in model.seen if role == "agent")
        # The confirmed table's schema comes first.
        self.assertLess(agent_system.index("## Entity: Assets"), agent_system.index("## Entity: MaintenanceTickets"))

    def test_no_confirmed_table_re_guesses_tables_before_querying(self):
        graph, model, source, _ = self.build({
            "planner": [
                {"subject": "CAM-001", "intent": "查工單", "complexity": "simple",
                 "table_guesses": [{"table": "設備"}], "value_terms": ["Camera stream"]},
                {"subject": "CAM-001", "intent": "查工單", "complexity": "simple",
                 "table_guesses": [{"table": "維修工單"}], "value_terms": ["Camera stream"]},
            ],
            "agent": AIMessage(content="找到一張工單"),
        })
        with patch.dict(MAPPINGS["Assets"], {"display_property": "name"}), \
             patch.dict(MAPPINGS["MaintenanceTickets"], {"display_property": "detail"}):
            events = list(graph.stream_events("Camera stream 的工單"))

        replan = next(event for event in events if event["type"] == "replan")
        self.assertEqual(replan["kind"], "tables")
        retry_input = json.loads(next(str(messages[-1].content) for role, messages in model.seen[1:] if role == "planner"))
        self.assertEqual([item["entity"] for item in retry_input["previous_attempt"]["candidate_tables"]], ["Assets"])
        # The agent ran once, after the second guess confirmed a table.
        self.assertEqual(sum(1 for role, _ in model.seen if role == "agent"), 1)
        response = events[-1]["response"]
        self.assertEqual(response["reply"], "找到一張工單")
        self.assertEqual(response["query_plan"]["confirmed_tables"], ["MaintenanceTickets"])
        self.assertEqual(response["query_plan"]["replans"], 1)
        self.assertEqual(_audit_query_plan(response)["planning"]["confirmed_tables"], ["MaintenanceTickets"])


if __name__ == "__main__":
    unittest.main()
