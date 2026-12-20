"""Project-scoped semantic navigation over Mapping schemas.

Only canonical Mapping metadata is embedded and persisted. Source rows and
credentials are never passed to the embedding service or written here.
"""

from __future__ import annotations

import hashlib
from array import array
import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from typing import Any, Sequence

from openai import OpenAI

from app.repositories.platform_state import PlatformStateRepository
from app.semantic.mapper import SemanticMapper

logger = logging.getLogger(__name__)
MAX_EMBEDDING_BATCH = 64
DEFAULT_SCHEMA_RESULTS = 6
MAX_SCHEMA_RESULTS = 10
# Reciprocal-rank-fusion constant used when several queries rank the same schemas.
RRF_K = 60


def _schema_document(entity: str, mapping: dict[str, Any], relations: list[dict[str, Any]], alignments: list[dict[str, Any]], include_created_at: bool = True) -> str:
    label = str(mapping.get("label") or entity)
    description = str(mapping.get("description") or "").strip()
    lines = [f"資料類型：{entity}", f"顯示名稱：{label}"]
    if description:
        lines.append(f"語意描述：{description}")
    metadata = mapping.get("metadata")
    created_at = metadata.get("created_at") if isinstance(metadata, dict) else None
    if include_created_at and created_at:
        lines.append(f"概念 Mapping 建立時間：{created_at}")
    properties = mapping.get("properties") or {}
    lines.append("欄位：")
    for name, definition in properties.items():
        definition = definition if isinstance(definition, dict) else {}
        label = definition.get("label") or name
        value_type = definition.get("type") or "string"
        lines.append(f"- {name}（{label}，{value_type}；來源欄位 {definition.get('column') or '未設定'}）")
    outgoing = mapping.get("relations") or {}
    if outgoing:
        lines.append("Mapping 關係：")
        for name, relation in outgoing.items():
            relation = relation if isinstance(relation, dict) else {}
            target_value = relation.get("target")
            target = target_value.get("entity", "") if isinstance(target_value, dict) else ""
            ingestion = relation.get("ingestion")
            ingestion = ingestion if isinstance(ingestion, dict) else {}
            lines.append(
                f"- {name}（{relation.get('label') or name}）→ {target}；"
                f"{ingestion.get('foreign_key', '')} = {ingestion.get('target_key', '')}"
            )
    for relation in relations:
        source_entity = relation.get("source_entity")
        target_entity = relation.get("target_entity")
        if entity not in {source_entity, target_entity}:
            continue
        lines.append(
            f"跨資料類型關係：{source_entity}.{relation.get('source_column')} "
            f"↔ {target_entity}.{relation.get('target_column')}"
        )
    for alignment in alignments:
        if entity in {alignment.get("source_entity"), alignment.get("target_entity")}:
            lines.append(
                f"概念對齊：{alignment.get('source_entity')}.{alignment.get('source_column')} "
                f"↔ {alignment.get('target_entity')}.{alignment.get('target_column')} "
                f"（{alignment.get('label') or '同一概念的來源對應'}）"
            )
    return "\n".join(lines)


def _tokens(value: str) -> set[str]:
    tokens: set[str] = set()
    for part in re.findall(r"[\w\u3400-\u9fff]+", value):
        part = part.casefold()
        if len(part) > 1:
            tokens.add(part)
        # Chinese text has no whitespace token boundaries. Character
        # n-grams keep lexical fallback useful for longer natural questions.
        if re.search(r"[\u3400-\u9fff]", part):
            for width in (2, 3, 4):
                tokens.update(part[index:index + width] for index in range(max(0, len(part) - width + 1)))
    return tokens


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


class SchemaNavigationService:
    """Keep an incremental schema-vector index and retrieve project schemas."""

    def __init__(
        self,
        repository: PlatformStateRepository,
        project_id: str,
        mapper: SemanticMapper,
        relations: list[dict[str, Any]] | None = None,
        alignments: list[dict[str, Any]] | None = None,
    ):
        self.repository = repository
        self.project_id = project_id
        self.mapper = mapper
        self.relations = relations or []
        self.alignments = alignments or []

    @staticmethod
    def _embedding_settings() -> tuple[str, str, str] | None:
        base_url = os.getenv("MY_EMBEDDING_BASE_URL", "").strip()
        model = os.getenv("MY_EMBEDDING_MODEL", "").strip()
        if not base_url or not model:
            return None
        return base_url, model, os.getenv("MY_EMBEDDING_API_KEY", "not-needed")

    def _client(self, settings: tuple[str, str, str]) -> OpenAI:
        return OpenAI(base_url=settings[0], api_key=settings[2], timeout=20.0, max_retries=1)

    def _documents(self) -> dict[str, str]:
        return {
            entity: _schema_document(entity, mapping, self.relations, self.alignments)
            for entity, mapping in self.mapper.mappings.items()
        }

    def _embedding_documents(self) -> dict[str, str]:
        return {
            entity: _schema_document(entity, mapping, self.relations, self.alignments, include_created_at=False)
            for entity, mapping in self.mapper.mappings.items()
        }

    def _sync_index(self, settings: tuple[str, str, str]) -> dict[str, Sequence[float]]:
        base_url, model, _ = settings
        documents = self._embedding_documents()
        rows = self.repository.list_schema_vectors(self.project_id, include_vectors=False)
        cached = {item["entity"]: item for item in rows}
        current_entities = list(documents)
        self.repository.delete_stale_schema_vectors(self.project_id, current_entities)

        pending: list[tuple[str, str, str]] = []
        for entity, document in documents.items():
            fingerprint = hashlib.sha256(f"{model}\0{document}".encode("utf-8")).hexdigest()
            existing = cached.get(entity)
            if not existing or existing.get("model") != model or existing.get("fingerprint") != fingerprint or existing.get("vector_size", 0) < 4:
                pending.append((entity, document, fingerprint))

        client = self._client(settings)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for start in range(0, len(pending), MAX_EMBEDDING_BATCH):
            batch = pending[start:start + MAX_EMBEDDING_BATCH]
            response = client.embeddings.create(model=model, input=[document for _, document, _ in batch])
            ordered = sorted(response.data, key=lambda item: item.index)
            if len(ordered) != len(batch):
                raise RuntimeError("Embedding service returned an incomplete vector batch")
            for (entity, document, fingerprint), item in zip(batch, ordered):
                self.repository.upsert_schema_vector({
                    "project_id": self.project_id,
                    "entity": entity,
                    "model": model,
                    "fingerprint": fingerprint,
                    "document": document,
                    "vector": [float(value) for value in item.embedding],
                    "updated_at": now,
                })
        indexed_vectors: dict[str, array] = {}
        for item in self.repository.iter_schema_vectors(self.project_id):
            if item.get("model") != model or item.get("entity") not in documents:
                continue
            try:
                values = json.loads(item.get("vector_json", "[]"))
                indexed_vectors[item["entity"]] = array("f", (float(value) for value in values))
            except (TypeError, ValueError):
                continue
        return indexed_vectors

    def refresh(self) -> dict[str, Any]:
        """Synchronize current published Mapping documents when embeddings are configured."""
        settings = self._embedding_settings()
        if not settings:
            return {"status": "lexical_fallback", "indexed": 0, "reason": "embedding_not_configured"}
        try:
            before = {item["entity"]: (item.get("model"), item.get("fingerprint")) for item in self.repository.list_schema_vectors(self.project_id, include_vectors=False)}
            documents = self._embedding_documents()
            vectors = self._sync_index(settings)
            changed = sum(
                before.get(entity) != (settings[1], hashlib.sha256(f"{settings[1]}\0{document}".encode("utf-8")).hexdigest())
                for entity, document in documents.items()
            )
            return {"status": "ready", "indexed": len(vectors), "updated": changed}
        except Exception:
            logger.exception("Unable to refresh Schema index for project %s", self.project_id)
            return {"status": "pending", "indexed": 0, "reason": "embedding_service_unavailable"}

    def _rank(self, query: str, vectors: dict[str, Sequence[float]] | None = None) -> list[tuple[str, float]]:
        documents = self._documents()
        query_tokens = _tokens(query)
        ranked: list[tuple[str, float]] = []
        for entity, mapping in self.mapper.mappings.items():
            document = documents[entity]
            label = str(mapping.get("label") or entity)
            document_tokens = _tokens(document)
            overlap = len(query_tokens & document_tokens) / max(len(query_tokens), 1)
            exact = 1.0 if entity.casefold() in query.casefold() or label.casefold() in query.casefold() else 0.0
            semantic = _cosine(vectors.get(entity, []), vectors.get("__query__", [])) if vectors else 0.0
            # Exact names and labels remain strong anchors, including when an
            # embedding model does not understand a domain-specific acronym.
            score = semantic * 0.8 + overlap * 0.2 + exact * 1.25
            if score > 0:
                ranked.append((entity, score))
        ranked.sort(key=lambda item: (-item[1], item[0].casefold()))
        return ranked

    def search(self, query: str, limit: int = DEFAULT_SCHEMA_RESULTS) -> dict[str, Any]:
        limit = max(1, min(int(limit), MAX_SCHEMA_RESULTS))
        rankings, retrieval = self.rank_batch([query])
        ranked = rankings[0]
        selected = [entity for entity, _ in ranked[:limit]]
        return self._search_result(query, selected, retrieval)

    def search_many(
        self,
        queries: list[str],
        limit: int = DEFAULT_SCHEMA_RESULTS,
        pinned: Sequence[str] = (),
        label: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve schemas for several phrasings of one question with one index sync.

        The first query is normally the user's own question, so the result can
        never be worse than ranking that question alone. Rankings are merged with
        reciprocal-rank fusion, which favours entities that several phrasings
        agree on without letting one query's raw scores dominate. ``pinned``
        entities (for example a planner's validated candidates) are kept first.
        """
        limit = max(1, min(int(limit), MAX_SCHEMA_RESULTS))
        queries = [query for query in dict.fromkeys(item.strip() for item in queries if item and item.strip())]
        selected = [entity for entity in dict.fromkeys(pinned) if entity in self.mapper.mappings][:limit]
        retrieval = "pinned"
        per_query: list[list[str]] = []
        if queries:
            rankings, retrieval = self.rank_batch(queries)
            per_query = [[entity for entity, _ in ranking[:3]] for ranking in rankings]
            fused: dict[str, float] = {}
            for ranking in rankings:
                for position, (entity, _) in enumerate(ranking):
                    fused[entity] = fused.get(entity, 0.0) + 1.0 / (RRF_K + position + 1)
            for entity, _ in sorted(fused.items(), key=lambda item: (-item[1], item[0].casefold())):
                if len(selected) >= limit:
                    break
                if entity not in selected:
                    selected.append(entity)
        ranked = list(selected)
        result = self._search_result(label or (queries[0] if queries else ""), selected, retrieval)
        result["queries"] = queries
        # Top entities per query (for example per table guess) and the fused
        # selection before related neighbours were added.
        result["per_query"] = per_query
        result["ranked"] = ranked
        return result

    def rank_batch(self, queries: list[str]) -> tuple[list[list[tuple[str, float]]], str]:
        """Rank project schemas for several metadata queries using one index sync."""
        if not queries:
            return [], "lexical_fallback"
        settings = self._embedding_settings()
        if settings and self.mapper.mappings:
            try:
                indexed = self._sync_index(settings)
                if indexed:
                    response = self._client(settings).embeddings.create(
                        model=settings[1], input=[query[:8000] for query in queries],
                    )
                    ordered = sorted(response.data, key=lambda item: item.index)
                    if [item.index for item in ordered] != list(range(len(queries))):
                        raise ValueError("Embedding service returned incomplete query vectors")
                    rankings = [
                        self._rank(query, {**indexed, "__query__": array("f", item.embedding)})
                        for query, item in zip(queries, ordered)
                    ]
                    return rankings, "vector"
            except Exception:
                logger.exception("Schema embedding retrieval failed for project %s; using lexical ranking", self.project_id)
        return [self._rank(query) for query in queries], "lexical_fallback"

    def _search_result(self, query: str, selected: list[str], retrieval: str) -> dict[str, Any]:
        # Include direct Mapping neighbours so the model can plan the next
        # record query without pulling every project's schema into context.
        for entity in list(selected):
            mapping = self.mapper.mappings.get(entity, {})
            for relation in (mapping.get("relations") or {}).values():
                relation = relation if isinstance(relation, dict) else {}
                target_value = relation.get("target")
                target = target_value.get("entity") if isinstance(target_value, dict) else None
                if target in self.mapper.mappings and target not in selected and len(selected) < MAX_SCHEMA_RESULTS:
                    selected.append(target)
            for relation in self.relations:
                if relation.get("source_entity") == entity:
                    neighbour = relation.get("target_entity")
                elif relation.get("target_entity") == entity:
                    neighbour = relation.get("source_entity")
                else:
                    neighbour = None
                if neighbour in self.mapper.mappings and neighbour not in selected and len(selected) < MAX_SCHEMA_RESULTS:
                    selected.append(neighbour)
            for alignment in self.alignments:
                if alignment.get("source_entity") == entity:
                    neighbour = alignment.get("target_entity")
                elif alignment.get("target_entity") == entity:
                    neighbour = alignment.get("source_entity")
                else:
                    neighbour = None
                if neighbour in self.mapper.mappings and neighbour not in selected and len(selected) < MAX_SCHEMA_RESULTS:
                    selected.append(neighbour)
        documents = self._documents()
        schemas = [{"entity": entity, "schema": documents[entity]} for entity in selected]
        return {
            "project_id": self.project_id,
            "query": query,
            "retrieval": retrieval,
            "count": len(schemas),
            "schemas": schemas,
        }

