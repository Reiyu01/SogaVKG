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

ADAPTIVE_STEP_TOOL = {
    "type": "function",
    "function": {
        "name": "propose_next_query_step",
        "description": "Propose exactly one bounded next query step. Use operation=count for one total across matching records; use operation=group_count after a records step when the user asks how many related records each prior record has; use operation=records when actual records or fields are needed. Aggregate steps are terminal. Never write SQL. Filter fields must be semantic Mapping property names. Operators: =, !=, IN, LIKE, >, >=, <, <=. Use only Mapping relation IDs for handoffs.",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "entity": {"type": "string"},
                "operation": {"type": "string", "enum": ["records", "count", "group_count"], "description": "Use count for one total; use group_count with input handoff to count related target records separately for each prior record. Both are exact terminal operations."},
                "fields": {"type": "array", "items": {"type": "string"}},
                "filters": {
                    "type": "array",
                    "description": "Every filter field must be an exact property name from the selected Entity in the schema, not a physical source-column name.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "field": {"type": "string", "description": "Exact Mapping property name for this Entity."},
                            "operator": {"type": "string", "enum": ["=", "!=", "IN", "LIKE", ">", ">=", "<", "<="]},
                            "value": {},
                        },
                        "required": ["field", "operator", "value"],
                    },
                },
                "input": {"type": "object", "properties": {"from_step": {"type": "string"}, "relation_id": {"type": "string"}}, "required": ["from_step", "relation_id"]},
            },
            "required": ["id", "entity", "operation"],
        },
    },
}
ADAPTIVE_FINISH_TOOL = {"type": "function", "function": {"name": "finish_adaptive_query", "description": "Finish when the last executor result answers the user.", "parameters": {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}}}
MAX_ADAPTIVE_STEPS = 5
MAX_ADAPTIVE_TURNS = MAX_ADAPTIVE_STEPS * 2 + 2
MAX_CONSECUTIVE_REJECTIONS = 2
MAX_EMPTY_ROUTE_REPLANS = 2


class NLQueryGraph:
    """Let the LLM choose each next step while the executor owns handoff values."""

    def __init__(self, mapper: SemanticMapper, query_service: SemanticQueryService, project_id: str | None = None, entity_alignments: list[dict] | None = None, mapping_relations: list[dict] | None = None, source_profiles: list[dict] | None = None):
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

        self.mapping_relations = mapping_relations or []
        self.schema_text = build_schema_description(mapper, entity_alignments, self.mapping_relations)

    def run(self, question: str, expand_identity_mappings: bool = False) -> dict:
        return self._run_adaptive(question)

    def _run_adaptive(self, question: str) -> dict:
        """The only data-query path: LLM proposes one step, executor returns a safe summary."""
        steps: list[dict[str, Any]] = []
        session = AdaptiveQuerySession(project_id=self.project_id or "default")
        last_result: dict[str, Any] | None = None
        summaries: list[dict[str, Any]] = []
        consecutive_rejections = 0
        executed_steps = 0
        empty_route_replans = 0
        attempted_steps: set[str] = set()

        def partial_failure(reason: str) -> dict[str, Any]:
            return {
                "success": False,
                "type": "query",
                "error": f"自適應查詢停止：{reason}",
                "result": last_result,
                "translated_query": {"steps": steps},
                "adaptive_summaries": summaries,
            }

        for _ in range(MAX_ADAPTIVE_TURNS):
            step_budget_reached = executed_steps >= MAX_ADAPTIVE_STEPS
            prompt = "".join([
                "You are an assistant that answers questions using the mapped data. Reply normally to non-data chat. ",
                "For a data question, propose exactly one bounded query step at a time. After each result, decide whether another relation handoff is required. The executor assigns step IDs; the id you provide is ignored. ",
                "When a question names an object from one Entity but asks for records in a related Entity, first query the Entity that owns that name/identifier, then use its Mapping relation handoff to query the requested records. The schema lists the exact direction and keys for every handoff. ",
                "For questions asking one overall total/how many records, propose operation=count with the relevant Entity and filters; do not fetch every row just to count. For questions asking how many related B records each A record has, first query A with operation=records, then query B with operation=group_count and input handoff to A; the executor groups by the Mapping relation key, returns one A row with related_count per matched A, and includes zero for A rows without related B. A group_count is exact and terminal. For requests to list or describe records, use operation=records. ",
                "A zero-row result is not conclusive if another plausible Entity or Mapping relation route can answer the question. In that case propose a different starting route (no input on its first step); never repeat an already attempted identical step. ",
                "For filters, use the exact property names under the chosen Entity in the schema, not physical database column names. Use only operators =, !=, IN, LIKE, >, >=, <, <=. If a filter is rejected, read the executor's specific reason and correct that field or operator on the next attempt. ",
                "When the last result is enough, call finish_adaptive_query immediately. Do not keep querying after the question is answered. ",
                f"You may execute at most {MAX_ADAPTIVE_STEPS} query steps. ",
                "The step budget is exhausted, so finish now and do not propose another query step. " if step_budget_reached else "",
                "Use only this schema. For handoffs, use relation_id values derived from Mapping relations, and copy from_step exactly from the previous executor summary's step_id.\n", self.schema_text, "\n",
                "Previous executor summaries and route attempts (do not assume raw keys):\n", json.dumps(summaries, ensure_ascii=False), "\n",
                "Question: ", question,
            ])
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
                reason = "模型工具參數不是有效的 JSON 物件"
                summaries.append({"rejected": reason})
                consecutive_rejections += 1
                if consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
                    return partial_failure(reason)
                continue
            if call.function.name == "finish_adaptive_query":
                if last_result is None or not isinstance(payload.get("answer"), str):
                    reason = "完成回答需要先有成功的查詢結果及文字答案"
                    summaries.append({"rejected": reason})
                    consecutive_rejections += 1
                    if consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
                        return partial_failure(reason)
                    continue
                return {"success": True, "type": "query", "reply": payload["answer"], "result": last_result, "translated_query": {"steps": steps}, "adaptive_summaries": summaries}
            if call.function.name != "propose_next_query_step":
                reason = "模型呼叫了不支援的工具；請提出一個查詢步驟或完成回答"
                summaries.append({"rejected": reason})
                consecutive_rejections += 1
                if consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
                    return partial_failure(reason)
                continue
            if step_budget_reached:
                reason = f"已達 {MAX_ADAPTIVE_STEPS} 步查詢上限，不能再提出新步驟"
                summaries.append({"rejected": reason})
                consecutive_rejections += 1
                if consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
                    return partial_failure(reason)
                continue
            # The model is not a reliable owner of step identity: it commonly
            # repeats `step1` on every tool call. IDs are server-owned so that
            # later handoffs always reference an unambiguous executed step.
            payload["id"] = f"step-{executed_steps + 1}"
            input_spec = payload.get("input")
            if isinstance(input_spec, dict) and (
                not isinstance(input_spec.get("from_step"), str)
                or input_spec.get("from_step") not in {item["id"] for item in session._plans}
            ):
                relation = next((item for item in self.mapping_relations if item["id"] == input_spec.get("relation_id")), None)
                candidates = [item for item in session._plans if relation and item["entity"] in {relation["source_entity"], relation["target_entity"]} and item["entity"] != payload.get("entity")]
                if candidates:
                    # Bind a stale/model-invented alias only when the Mapping
                    # relation identifies the prior entity; use its latest
                    # successful result so executor-held keys stay private.
                    input_spec["from_step"] = candidates[-1]["id"]
            fingerprint_payload = {key: value for key, value in payload.items() if key != "id"}
            if isinstance(fingerprint_payload.get("input"), dict):
                fingerprint_payload["input"] = {key: value for key, value in fingerprint_payload["input"].items() if key != "from_step"}
            fingerprint = json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True, default=str)
            if fingerprint in attempted_steps:
                reason = "此查詢步驟已嘗試過；請改用不同 Entity 或不同的有效關聯路徑"
                summaries.append({"rejected": reason})
                consecutive_rejections += 1
                if consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
                    return partial_failure(reason)
                continue
            steps.append(payload)
            try:
                last_result = SemanticQueryPlanner(self.mapper, self.query_service.sources, self.mapping_relations).execute_adaptive_step(session, payload)
            except ValueError as error:
                steps.pop()
                reason = str(error)
                if summaries and summaries[-1].get("rejected") == reason:
                    summaries[-1]["attempts"] = summaries[-1].get("attempts", 1) + 1
                else:
                    summaries.append({"rejected": reason})
                consecutive_rejections += 1
                if consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
                    return partial_failure(reason)
                continue
            next_relations = [relation["id"] for relation in self.mapping_relations if payload["entity"] in {relation["source_entity"], relation["target_entity"]}]
            mapping = self.mapper.get_entity(payload["entity"])
            source_id = mapping.get("ingestion", {}).get("source_id")
            source = self.source_profiles.get(source_id, {})
            aggregation = last_result.get("aggregation")
            summaries.append({"step_id": payload["id"], "entity": payload["entity"], "source": source.get("name") or source.get("source_type") or source_id or "未標示來源", "operation": aggregation.get("operation", "records") if aggregation else "records", "result_count": last_result["count"], "exact": aggregation.get("exact") if aggregation else None, "handoff": {"allowed": bool(next_relations) and not aggregation, "next_relations": next_relations if not aggregation else []}})
            consecutive_rejections = 0
            attempted_steps.add(fingerprint)
            executed_steps += 1
            if last_result["count"] == 0 and not aggregation:
                if empty_route_replans < MAX_EMPTY_ROUTE_REPLANS and executed_steps < MAX_ADAPTIVE_STEPS:
                    empty_route_replans += 1
                    summaries[-1]["route_status"] = "zero_rows_replan"
                    summaries[-1]["note"] = "此路徑沒有結果；將嘗試不同起點或關聯路徑。"
                    # An alternate route starts a fresh server-side handoff chain.
                    session = AdaptiveQuerySession(project_id=self.project_id or "default")
                    steps.clear()
                    last_result = None
                    continue
                return {"success": True, "type": "query", "reply": "已嘗試可用的替代查詢路徑，仍查無符合資料。", "result": last_result, "translated_query": {"steps": steps}, "adaptive_summaries": summaries}
            if aggregation:
                if aggregation["operation"] == "row_count":
                    reply = f"共有 {aggregation['value']} 筆符合的資料。"
                else:
                    reply = f"已完成關聯筆數統計，共 {aggregation['value']} 筆來源資料；結果表列出每筆資料的關聯數。"
                return {"success": True, "type": "query", "reply": reply, "result": last_result, "translated_query": {"steps": steps}, "adaptive_summaries": summaries}
            if not next_relations:
                return {
                    "success": True,
                    "type": "query",
                    "reply": f"共有 {last_result['aggregation']['value']} 筆符合的資料。" if aggregation else f"查詢完成，找到 {last_result['count']} 筆結果。",
                    "notice": "此資料類型沒有可用的後續 Mapping 關係，因此已停止擴展並保留目前結果。",
                    "result": last_result,
                    "translated_query": {"steps": steps},
                    "adaptive_summaries": summaries,
                }
        return partial_failure(f"互動次數已達上限（已執行 {len(steps)}/{MAX_ADAPTIVE_STEPS} 步）；已保留最後一步結果。")
