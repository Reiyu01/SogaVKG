"""Planning, verification and synthesis steps around the AI query agent.

The planner runs before Schema retrieval. It turns the user's wording into
concept-level retrieval queries, concrete values to look up in the project
vocabulary, and a small dependency graph of self-contained sub-questions. The
verifier runs after execution and decides whether to answer, re-plan, or state
honestly what cannot be answered. Every model step degrades to the previous
single-agent behaviour when it fails, so a planner outage never blocks a query.

Prompt text lives in ``app/prompts/query/``; this module only builds inputs,
validates outputs and enforces limits.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.prompts import RenderedPrompt, render_prompt

logger = logging.getLogger(__name__)

MAX_CATALOG_ENTITIES = 150
MAX_CATALOG_DESCRIPTION_CHARS = 160
MAX_TABLE_GUESSES = 6
MAX_GUESS_KEYWORDS = 4
MAX_VALUE_TERMS = 5
MAX_CANDIDATE_ENTITIES = 8
MAX_VALUE_CHARS = 120
MAX_SUB_QUESTION_CHARS = 600
SUB_QUESTION_ID = re.compile(r"^[A-Za-z0-9_-]{1,16}$")

# Signals the executor reports for each sub-question. The verifier prompt
# documents the same names.
SIGNAL_ERROR = "error"
SIGNAL_NO_DATA = "no_data_queried"
SIGNAL_ALL_FAILED = "all_tools_failed"
SIGNAL_EMPTY = "empty_results"
SIGNAL_UNMAPPED = "unmapped_field"
REPLANNABLE_SIGNALS = {SIGNAL_ERROR, SIGNAL_NO_DATA, SIGNAL_ALL_FAILED, SIGNAL_EMPTY}


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("Ignoring invalid %s=%r; using %s", name, raw, default)
        return default
    return max(minimum, min(maximum, value))


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Ignoring invalid %s=%r; using %s", name, raw, default)
        return default
    return max(minimum, min(maximum, value))


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "off", "no", "disabled"}


@dataclass(frozen=True)
class QueryPipelineSettings:
    """Operator-tunable limits for the planned query pipeline.

    Environment variables:
      AI_QUERY_PLANNER                  on/off (default on)
      AI_QUERY_VERIFIER                 auto/always/off (default auto: only for
                                        multi-step plans or when a step looks wrong)
      AI_QUERY_MAX_REPLANS              0-3 (default 1)
      AI_QUERY_MAX_SUB_QUESTIONS        1-6 (default 4)
      AI_QUERY_MAX_PARALLEL             1-6 (default 3) sub-questions at once
      AI_QUERY_TIME_BUDGET_SECONDS      soft budget; no new step starts after it (default 180)
      AI_QUERY_PLANNER_TIMEOUT_SECONDS  per planner/verifier model call (default 30)
      MY_PLANNER_MODEL_NAME / MY_PLANNER_BASE_URL / MY_PLANNER_API_KEY
                                        optional smaller model for planning and
                                        verification; defaults to the main model
    """

    planner_enabled: bool = True
    verifier_mode: Literal["auto", "always", "off"] = "auto"
    max_replans: int = 1
    max_sub_questions: int = 4
    max_parallel: int = 3
    time_budget_seconds: float = 180.0
    planner_timeout_seconds: float = 30.0
    planner_model: str | None = None
    planner_base_url: str | None = None
    planner_api_key: str | None = None

    @classmethod
    def from_env(cls) -> "QueryPipelineSettings":
        verifier = os.getenv("AI_QUERY_VERIFIER", "auto").strip().lower() or "auto"
        if verifier not in {"auto", "always", "off"}:
            logger.warning("Ignoring invalid AI_QUERY_VERIFIER=%r; using auto", verifier)
            verifier = "auto"
        return cls(
            planner_enabled=_env_flag("AI_QUERY_PLANNER", True),
            verifier_mode=verifier,  # type: ignore[arg-type]
            max_replans=_env_int("AI_QUERY_MAX_REPLANS", 1, 0, 3),
            max_sub_questions=_env_int("AI_QUERY_MAX_SUB_QUESTIONS", 4, 1, 6),
            max_parallel=_env_int("AI_QUERY_MAX_PARALLEL", 3, 1, 6),
            time_budget_seconds=_env_float("AI_QUERY_TIME_BUDGET_SECONDS", 180.0, 10.0, 1800.0),
            planner_timeout_seconds=_env_float("AI_QUERY_PLANNER_TIMEOUT_SECONDS", 30.0, 2.0, 300.0),
            planner_model=os.getenv("MY_PLANNER_MODEL_NAME", "").strip() or None,
            planner_base_url=os.getenv("MY_PLANNER_BASE_URL", "").strip() or None,
            planner_api_key=os.getenv("MY_PLANNER_API_KEY", "").strip() or None,
        )

    @classmethod
    def disabled(cls) -> "QueryPipelineSettings":
        return cls(planner_enabled=False)


# ---------------------------------------------------------------------------
# Plan structure
# ---------------------------------------------------------------------------


class _PlannedSubQuestion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=32)
    question: str = Field(min_length=1, max_length=2000)
    depends_on: list[str] = Field(default_factory=list)


class _PlannedTableGuess(BaseModel):
    model_config = ConfigDict(extra="ignore")
    table: str = Field(min_length=1, max_length=200)
    why: str = ""
    keywords: list[Any] = Field(default_factory=list)


class _PlannerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subject: str = ""
    intent: str = ""
    complexity: Literal["simple", "compound"] = "simple"
    table_guesses: list[_PlannedTableGuess] = Field(default_factory=list)
    value_terms: list[str] = Field(default_factory=list)
    candidate_entities: list[str] = Field(default_factory=list)
    sub_questions: list[_PlannedSubQuestion] = Field(default_factory=list)


class _VerifierOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: Literal["complete", "needs_replan", "unanswerable"]
    unanswered: list[str] = Field(default_factory=list)
    reason: str = ""
    feedback: str = ""


@dataclass
class SubQuestion:
    id: str
    question: str
    depends_on: list[str] = field(default_factory=list)
    # pending, running, answered, failed, skipped, superseded
    status: str = "pending"
    answer: str = ""
    signals: list[str] = field(default_factory=list)
    error: str | None = None
    attempt: int = 0

    def public(self, include_answer: bool = False) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": self.id, "question": self.question, "depends_on": list(self.depends_on),
            "status": self.status, "attempt": self.attempt,
        }
        if self.signals:
            item["signals"] = list(self.signals)
        if self.error:
            item["error"] = self.error
        if include_answer and self.answer:
            item["answer"] = self.answer
        return item


@dataclass
class TableGuess:
    """A planner guess at the kind of table that holds the answer (資料表推測)."""

    table: str
    why: str = ""
    keywords: list[str] = field(default_factory=list)
    # Entities semantic retrieval matched to this guess, best first.
    matched_entities: list[str] = field(default_factory=list)

    @property
    def query(self) -> str:
        return " ".join([self.table, *self.keywords])

    def public(self) -> dict[str, Any]:
        return {"table": self.table, "why": self.why, "keywords": list(self.keywords),
                "matched_entities": list(self.matched_entities)}


@dataclass
class TableCheck:
    """Whether a candidate table (候選表) really holds a value from the question (確認表)."""

    entity: str
    label: str
    confirmed: bool = False
    via: str | None = None  # vocabulary or source_search
    property: str | None = None
    term: str | None = None
    matched_value: Any = None
    checked: bool = False
    error: str | None = None

    def public(self) -> dict[str, Any]:
        item: dict[str, Any] = {"entity": self.entity, "label": self.label, "confirmed": self.confirmed, "checked": self.checked}
        for key in ("via", "property", "term", "error"):
            if getattr(self, key):
                item[key] = getattr(self, key)
        if self.matched_value is not None:
            item["matched_value"] = str(self.matched_value)[:200]
        return item


@dataclass
class QueryPlan:
    intent: str
    complexity: Literal["simple", "compound"]
    table_guesses: list[TableGuess]
    value_terms: list[str]
    candidate_entities: list[str]
    sub_questions: list[SubQuestion]
    subject: str = ""
    attempt: int = 0
    degraded_reason: str | None = None
    table_checks: list[TableCheck] = field(default_factory=list)

    @property
    def confirmed_tables(self) -> list[str]:
        return [item.entity for item in self.table_checks if item.confirmed]

    @property
    def retrieval_queries(self) -> list[str]:
        return [guess.query for guess in self.table_guesses]

    def levels(self) -> list[list[SubQuestion]]:
        """Group sub-questions into waves; each wave depends only on earlier waves."""
        return dependency_levels(self.sub_questions)

    def public(self) -> dict[str, Any]:
        return {
            "subject": self.subject, "intent": self.intent, "complexity": self.complexity,
            "table_guesses": [item.public() for item in self.table_guesses],
            "value_terms": list(self.value_terms),
            "candidate_entities": list(self.candidate_entities),
            "candidate_tables": [item.public() for item in self.table_checks],
            "confirmed_tables": self.confirmed_tables,
            "sub_questions": [item.public() for item in self.sub_questions],
            "attempt": self.attempt,
            **({"degraded_reason": self.degraded_reason} if self.degraded_reason else {}),
        }


class PlanError(ValueError):
    """The model output could not be used as a plan."""


def dependency_levels(items: list[SubQuestion]) -> list[list[SubQuestion]]:
    by_id = {item.id: item for item in items}
    remaining = {item.id: {dep for dep in item.depends_on if dep in by_id} for item in items}
    levels: list[list[SubQuestion]] = []
    done: set[str] = set()
    while remaining:
        ready = [item_id for item_id, deps in remaining.items() if deps <= done]
        if not ready:
            raise PlanError("Sub-question dependencies form a cycle")
        # Keep the planner's order inside a wave for stable, readable output.
        wave = [item for item in items if item.id in ready]
        levels.append(wave)
        for item in wave:
            done.add(item.id)
            remaining.pop(item.id)
    return levels


def _clean_strings(values: list[Any], limit: int, max_chars: int) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        text = " ".join(value.split())[:max_chars]
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return cleaned


def extract_json_object(text: str) -> dict[str, Any]:
    """Read the first JSON object from model text, ignoring <think> blocks and fences."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL)
    start = text.find("{")
    if start < 0:
        raise PlanError("Model output contains no JSON object")
    try:
        value, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as error:
        raise PlanError(f"Model output is not valid JSON: {error.msg}") from error
    if not isinstance(value, dict):
        raise PlanError("Model output must be a JSON object")
    return value


def concept_catalog(mappings: dict[str, Any]) -> list[dict[str, str]]:
    catalog = []
    for entity, mapping in list(mappings.items())[:MAX_CATALOG_ENTITIES]:
        mapping = mapping if isinstance(mapping, dict) else {}
        catalog.append({
            "entity": str(entity),
            "label": str(mapping.get("label") or entity)[:120],
            "description": " ".join(str(mapping.get("description") or "").split())[:MAX_CATALOG_DESCRIPTION_CHARS],
        })
    return catalog


def normalize_plan(
    raw: dict[str, Any],
    *,
    question: str,
    catalog: list[dict[str, str]],
    max_sub_questions: int,
    attempt: int = 0,
    use_original_question: bool = True,
) -> QueryPlan:
    """Validate a planner response and bound every list it contains.

    A structurally broken sub-question graph degrades to a single step that
    keeps the planner's retrieval hints, rather than discarding the whole plan.
    """
    try:
        parsed = _PlannerOutput.model_validate(raw)
    except ValidationError as error:
        raise PlanError(f"Planner output does not match the plan schema: {error.error_count()} error(s)") from error

    by_entity = {item["entity"]: item["entity"] for item in catalog}
    by_label = {item["label"].casefold(): item["entity"] for item in catalog}
    candidates: list[str] = []
    for name in parsed.candidate_entities:
        if not isinstance(name, str):
            continue
        entity = by_entity.get(name.strip()) or by_label.get(name.strip().casefold())
        if entity and entity not in candidates:
            candidates.append(entity)
    guesses: list[TableGuess] = []
    for guess in parsed.table_guesses:
        table = " ".join(guess.table.split())[:120]
        if not table or any(item.table == table for item in guesses):
            continue
        guesses.append(TableGuess(
            table=table, why=" ".join(guess.why.split())[:300],
            keywords=_clean_strings(guess.keywords, MAX_GUESS_KEYWORDS, 40),
        ))
        if len(guesses) >= MAX_TABLE_GUESSES:
            break
    plan = QueryPlan(
        intent=" ".join(parsed.intent.split())[:400],
        subject=" ".join(parsed.subject.split())[:300],
        complexity=parsed.complexity,
        table_guesses=guesses,
        value_terms=_clean_strings(parsed.value_terms, MAX_VALUE_TERMS, MAX_VALUE_CHARS),
        candidate_entities=candidates[:MAX_CANDIDATE_ENTITIES],
        sub_questions=[],
        attempt=attempt,
    )
    prefix = f"r{attempt}-" if attempt else ""

    def single_step(reason: str | None) -> QueryPlan:
        text = question
        if not use_original_question and parsed.sub_questions:
            text = " ".join(parsed.sub_questions[0].question.split())[:MAX_SUB_QUESTION_CHARS] or question
        plan.complexity = "simple"
        plan.sub_questions = [SubQuestion(id=f"{prefix}q1", question=text, attempt=attempt)]
        plan.degraded_reason = reason
        return plan

    if parsed.complexity == "simple" or len(parsed.sub_questions) <= 1:
        return single_step(None)
    if len(parsed.sub_questions) > max_sub_questions:
        return single_step(f"規劃了 {len(parsed.sub_questions)} 個子問題，超過上限 {max_sub_questions}")

    sub_questions: list[SubQuestion] = []
    seen: set[str] = set()
    for item in parsed.sub_questions:
        raw_id = item.id.strip()
        text = " ".join(item.question.split())[:MAX_SUB_QUESTION_CHARS]
        if not SUB_QUESTION_ID.match(raw_id) or raw_id in seen or not text:
            return single_step("子問題編號或內容不正確")
        seen.add(raw_id)
        sub_questions.append(SubQuestion(id=raw_id, question=text, depends_on=list(dict.fromkeys(item.depends_on)), attempt=attempt))
    for item in sub_questions:
        if any(dep not in seen or dep == item.id for dep in item.depends_on):
            return single_step("子問題的相依關係引用了不存在的編號")
    try:
        dependency_levels(sub_questions)
    except PlanError:
        return single_step("子問題的相依關係形成循環")
    if prefix:
        for item in sub_questions:
            item.id = prefix + item.id
            item.depends_on = [prefix + dep for dep in item.depends_on]
    plan.sub_questions = sub_questions
    return plan


# ---------------------------------------------------------------------------
# Model steps
# ---------------------------------------------------------------------------


def _model_text(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    return str(content or "")


def _today() -> str:
    return date.today().isoformat()


@dataclass
class StepOutcome:
    value: Any
    prompt: RenderedPrompt


def plan_question(
    model: Any,
    *,
    question: str,
    history_context: list[str],
    catalog: list[dict[str, str]],
    settings: QueryPipelineSettings,
    callbacks: list[Any],
    previous_attempt: dict[str, Any] | None = None,
    attempt: int = 0,
    use_original_question: bool | None = None,
) -> StepOutcome:
    prompt = render_prompt(
        "query/planner", today=_today(), max_sub_questions=settings.max_sub_questions,
        max_table_guesses=MAX_TABLE_GUESSES, max_value_terms=MAX_VALUE_TERMS,
    )
    payload: dict[str, Any] = {"question": question, "history": history_context, "concepts": catalog}
    if previous_attempt:
        payload["previous_attempt"] = previous_attempt
    response = model.invoke(
        [SystemMessage(content=prompt.text), HumanMessage(content=json.dumps(payload, ensure_ascii=False, default=str))],
        config={"callbacks": callbacks},
    )
    plan = normalize_plan(
        extract_json_object(_model_text(response)), question=question, catalog=catalog,
        max_sub_questions=settings.max_sub_questions, attempt=attempt,
        use_original_question=previous_attempt is None if use_original_question is None else use_original_question,
    )
    return StepOutcome(plan, prompt)


@dataclass
class Verification:
    status: Literal["complete", "needs_replan", "unanswerable"]
    unanswered: list[str] = field(default_factory=list)
    reason: str = ""
    feedback: str = ""
    source: Literal["llm", "rules", "skipped"] = "skipped"

    def public(self) -> dict[str, Any]:
        return {"status": self.status, "unanswered": list(self.unanswered), "reason": self.reason, "source": self.source}


def rule_verification(sub_questions: list[SubQuestion], replans_left: int) -> Verification:
    """Deterministic verdict from execution signals; used when the model step is off or fails."""
    flagged = [item for item in sub_questions if item.status in {"failed", "skipped"} or item.signals]
    if not flagged:
        return Verification("complete", source="rules", reason="所有子問題都有查詢結果。")
    unanswered = [item.id for item in flagged]
    replannable = [item for item in flagged if item.status != "skipped" and set(item.signals) & REPLANNABLE_SIGNALS]
    if replannable and replans_left > 0:
        return Verification("needs_replan", unanswered, "部分步驟沒有取得資料。", "換用其他概念或先查詞彙索引確認實際寫法。", "rules")
    return Verification("unanswerable", unanswered, "部分步驟沒有取得可用的資料。", source="rules")


def verify_results(
    model: Any,
    *,
    question: str,
    plan: QueryPlan,
    sub_questions: list[SubQuestion],
    tool_summary: dict[str, list[dict[str, Any]]],
    replans_left: int,
    callbacks: list[Any],
) -> StepOutcome:
    prompt = render_prompt("query/verifier", max_replans_left=replans_left)
    payload = {
        "question": question,
        "intent": plan.intent,
        "sub_questions": [{
            "id": item.id, "question": item.question, "status": item.status,
            "answer": item.answer[:1500], "signals": item.signals, "error": item.error,
        } for item in sub_questions],
        "tool_summary": tool_summary,
    }
    response = model.invoke(
        [SystemMessage(content=prompt.text), HumanMessage(content=json.dumps(payload, ensure_ascii=False, default=str))],
        config={"callbacks": callbacks},
    )
    try:
        parsed = _VerifierOutput.model_validate(extract_json_object(_model_text(response)))
    except ValidationError as error:
        raise PlanError("Verifier output does not match the expected schema") from error
    known = {item.id for item in sub_questions}
    unanswered = [item for item in dict.fromkeys(parsed.unanswered) if item in known]
    status = parsed.status
    if status == "needs_replan" and (replans_left <= 0 or not unanswered):
        status = "unanswerable" if unanswered else "complete"
    verdict = Verification(
        status=status, unanswered=unanswered if status != "complete" else [],
        reason=" ".join(parsed.reason.split())[:500], feedback=" ".join(parsed.feedback.split())[:800], source="llm",
    )
    return StepOutcome(verdict, prompt)


def synthesis_messages(question: str, plan: QueryPlan, sub_questions: list[SubQuestion], verification: Verification) -> tuple[list[Any], RenderedPrompt]:
    prompt = render_prompt("query/synthesizer", today=_today())
    payload = {
        "question": question,
        "intent": plan.intent,
        "sub_questions": [{
            "id": item.id, "question": item.question, "status": item.status,
            "answer": item.answer[:4000] if item.status == "answered" else "",
            **({"error": item.error} if item.error else {}),
        } for item in sub_questions],
        "verification": verification.public(),
    }
    messages = [SystemMessage(content=prompt.text), HumanMessage(content=json.dumps(payload, ensure_ascii=False, default=str))]
    return messages, prompt
