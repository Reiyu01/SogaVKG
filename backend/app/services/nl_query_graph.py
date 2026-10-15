"""Adaptive AI retrieval and ordinary chat; no legacy planning entry points."""

import json
import os
from typing import Any

from openai import OpenAI
from app.semantic.mapper import SemanticMapper
from app.semantic.schema_description import build_schema_description
from app.services.sqlite_semantic_query import SemanticQueryService
from app.services.semantic_query_planner import SemanticQueryPlanner
from app.services.adaptive_query_session import AdaptiveQuerySession

ADAPTIVE_STEP_TOOL = {"type": "function", "function": {"name": "propose_next_query_step", "description": "Propose exactly one bounded next query step. Never write SQL. Use an input handoff only with a published relation_rule_id.", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "entity": {"type": "string"}, "fields": {"type": "array", "items": {"type": "string"}}, "filters": {"type": "array", "items": {"type": "object"}}, "input": {"type": "object"}}, "required": ["id", "entity"]}}}
ADAPTIVE_FINISH_TOOL = {"type": "function", "function": {"name": "finish_adaptive_query", "description": "Finish when the last executor result answers the user.", "parameters": {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}}}


class NLQueryGraph:
    """Let the LLM choose each next step while the executor owns handoff values."""

    def __init__(self, mapper: SemanticMapper, query_service: SemanticQueryService, project_id: str | None = None, entity_alignments: list[dict] | None = None, relation_rules: list[dict] | None = None, source_profiles: list[dict] | None = None):
        self.mapper = mapper
        self.query_service = query_service
        self.project_id = project_id
        self.entity_alignments = entity_alignments or []
        self.source_profiles = {source["id"]: source for source in (source_profiles or [])}

        self.client = OpenAI(
            base_url=os.environ["MY_MODEL_BASE_URL"],
            api_key=os.environ.get("MY_MODEL_API_KEY", "not-needed"),
        )
        self.model_name = os.environ["MY_MODEL_NAME"]

        self.schema_text = build_schema_description(mapper, entity_alignments, relation_rules)

    def run(self, question: str, expand_identity_mappings: bool = False) -> dict:
        return self._run_adaptive(question)

    def _run_adaptive(self, question: str) -> dict:
        """The only data-query path: LLM proposes one step, executor returns a safe summary."""
        steps: list[dict[str, Any]] = []
        session = AdaptiveQuerySession(project_id=self.project_id or "default")
        last_result: dict[str, Any] | None = None
        summaries: list[dict[str, Any]] = []
        for _ in range(5):
            prompt = (
                "You are an asset assistant. Reply normally to non-data chat. For data, call propose_next_query_step once. "
                "Use only this schema:\n" + self.schema_text + "\n"
                "Previous executor summaries (do not assume raw keys):\n" + json.dumps(summaries, ensure_ascii=False) + "\n"
                "Question: " + question
            )
            response = self.client.chat.completions.create(model=self.model_name, messages=[{"role": "system", "content": prompt}], tools=[ADAPTIVE_STEP_TOOL, ADAPTIVE_FINISH_TOOL], tool_choice="auto")
            message = response.choices[0].message
            if not message.tool_calls:
                return {"success": True, "type": "chat", "reply": message.content or "（沒有回覆內容）"} if not steps else {"success": True, "type": "query", "reply": message.content or "查詢完成。", "result": last_result, "translated_query": {"steps": steps}, "adaptive_summaries": summaries}
            call = message.tool_calls[0]
            try:
                payload = json.loads(call.function.arguments)
                if not isinstance(payload, dict):
                    raise ValueError("Tool arguments must be an object")
            except (ValueError, TypeError):
                summaries.append({"rejected": "Tool arguments must be a valid JSON object"})
                continue
            if call.function.name == "finish_adaptive_query":
                if last_result is None or not isinstance(payload.get("answer"), str):
                    summaries.append({"rejected": "Finish requires an executed query and an answer"})
                    continue
                return {"success": True, "type": "query", "reply": payload["answer"], "result": last_result, "translated_query": {"steps": steps}, "adaptive_summaries": summaries}
            if call.function.name != "propose_next_query_step":
                summaries.append({"rejected": "Unknown tool; propose one adaptive step or finish"})
                continue
            steps.append(payload)
            try:
                last_result = SemanticQueryPlanner(self.mapper, self.query_service.sources, self.query_service.relation_rules).execute_adaptive_step(session, payload)
            except ValueError as error:
                steps.pop(); summaries.append({"rejected": str(error)}); continue
            next_rules = [rule["id"] for rule in self.query_service.relation_rules if rule["target_entity"] == payload["entity"]]
            mapping = self.mapper.get_entity(payload["entity"])
            source_id = mapping.get("ingestion", {}).get("source_id")
            source = self.source_profiles.get(source_id, {})
            summaries.append({"step_id": payload["id"], "entity": payload["entity"], "source": source.get("name") or source.get("source_type") or source_id or "未標示來源", "result_count": last_result["count"], "handoff": {"allowed": bool(next_rules), "next_rules": next_rules}})
            if last_result["count"] == 0:
                return {"success": True, "type": "query", "reply": "查無符合資料。", "result": last_result, "translated_query": {"steps": steps}, "adaptive_summaries": summaries}
        return {"success": False, "type": "query", "error": "Adaptive query reached the maximum of 5 steps", "translated_query": {"steps": steps}, "adaptive_summaries": summaries}
