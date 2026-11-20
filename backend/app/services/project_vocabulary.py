"""Project-scoped vocabulary extraction and semantic lookup.

Vocabulary rows preserve the exact value and its Mapping provenance. Similar
spellings are deliberately kept as separate rows; embeddings only rank search
candidates and never merge terms or source records.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import logging
import os
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from openai import OpenAI

from app.repositories.platform_state import PlatformStateRepository
from app.services.schema_navigation import _cosine, _tokens

logger = logging.getLogger(__name__)
EMBEDDING_BATCH_SIZE = 64
DEFAULT_TERM_RESULTS = 8
MAX_TERM_RESULTS = 20


def _normalized(value: str) -> str:
    """Normalize for lookup only; never use this key to merge stored values."""
    return unicodedata.normalize("NFKC", value).strip().casefold()


class ProjectVocabularyService:
    def __init__(self, repository: PlatformStateRepository, project_id: str):
        self.repository = repository
        self.project_id = project_id

    @staticmethod
    def _embedding_settings() -> tuple[str, str, str] | None:
        base_url = os.getenv("MY_EMBEDDING_BASE_URL", "").strip()
        model = os.getenv("MY_EMBEDDING_MODEL", "").strip()
        if not base_url or not model:
            return None
        return base_url, model, os.getenv("MY_EMBEDDING_API_KEY", "not-needed")

    @staticmethod
    def _client(settings: tuple[str, str, str]) -> OpenAI:
        return OpenAI(base_url=settings[0], api_key=settings[2], timeout=20.0, max_retries=1)

    def refresh(
        self,
        mappings: dict[str, dict[str, Any]],
        sources: dict[str, Any],
        selected_entities: set[str] | None = None,
    ) -> dict[str, Any]:
        """Rebuild selected Entity terms using only explicitly indexed properties."""
        selected = selected_entities or set(mappings)
        # This repository method receives the Entities to preserve; it removes
        # orphaned entries but keeps untouched Entity indexes during a partial
        # Mapping save. Selected Entities are replaced below one by one.
        self.repository.delete_project_vocabulary_entities(self.project_id, sorted(mappings))
        settings = self._embedding_settings()
        model = settings[1] if settings else None
        indexed_fields = 0
        term_count = 0
        failures: list[str] = []

        for entity in sorted(selected & set(mappings)):
            mapping = mappings[entity]
            ingestion = mapping.get("ingestion") or {}
            source_id = str(ingestion.get("source_id") or "")
            table = str(ingestion.get("source_table") or (mapping.get("source") or {}).get("table") or "")
            adapter = sources.get(entity)
            if not source_id or not table or adapter is None:
                self.repository.replace_project_vocabulary_entity(self.project_id, entity, [])
                continue

            source = self.repository.get_source(source_id)
            source_name = str((source or {}).get("name") or source_id)
            indexed_terms: list[dict[str, Any]] = []
            existing = {
                item["fingerprint"]: item.get("vector_json")
                for item in self.repository.list_project_vocabulary_entity_vectors(self.project_id, entity)
                if item.get("embedding_model") == model and item.get("vector_json")
            } if model else {}
            entity_failed = False
            for property_name, definition in (mapping.get("properties") or {}).items():
                if not isinstance(definition, dict) or not definition.get("vocabulary_index"):
                    continue
                source_column = definition.get("column")
                if not source_column:
                    continue
                try:
                    column_reader = getattr(adapter, "column_values", None)
                    if callable(column_reader):
                        raw_values = column_reader(table, source_column)
                    else:
                        row_reader = getattr(adapter, "iter_rows", None)
                        if callable(row_reader):
                            raw_values = (row.get(source_column) for row in row_reader(table, columns={source_column}))
                        else:
                            raw_values = (row.get(source_column) for row in adapter.read_rows(table))
                    counts = Counter(str(value) for value in raw_values if value is not None and str(value).strip())
                    if not counts:
                        continue
                    indexed_fields += 1
                    property_label = str(definition.get("label") or property_name)
                    entity_label = str(mapping.get("label") or entity)
                    for value, occurrences in counts.items():
                        term_id = hashlib.sha256(
                            f"{self.project_id}\0{source_id}\0{entity}\0{property_name}\0{value}".encode("utf-8")
                        ).hexdigest()[:32]
                        document = f"資料類型：{entity_label}\n欄位：{property_label}\n詞彙：{value}"
                        fingerprint = hashlib.sha256(f"{model or 'lexical'}\0{document}".encode("utf-8")).hexdigest()
                        vector = None
                        cached = existing.get(fingerprint)
                        if cached:
                            try:
                                vector = json.loads(cached)
                            except (TypeError, ValueError):
                                vector = None
                        indexed_terms.append({
                            "term_id": term_id,
                            "entity_label": entity_label,
                            "property": str(property_name),
                            "property_label": property_label,
                            "source_id": source_id,
                            "source_name": source_name,
                            "source_table": table,
                            "source_column": str(source_column),
                            "value": value,
                            "normalized_value": _normalized(value),
                            "occurrences": int(occurrences),
                            "embedding_model": model if vector is not None else None,
                            "fingerprint": fingerprint,
                            "vector": vector,
                            "document": document,
                            "updated_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                        })
                except Exception as error:
                    logger.exception("Vocabulary extraction failed project=%s entity=%s property=%s", self.project_id, entity, property_name)
                    failures.append(f"{entity}.{property_name}: {type(error).__name__}")
                    entity_failed = True

            # A transient source failure must not replace a previously usable
            # index with an incomplete or empty snapshot. The next refresh can
            # retry from the source while queries keep using the last good data.
            if entity_failed:
                continue

            pending = [item for item in indexed_terms if item.get("vector") is None]
            if settings and pending:
                try:
                    client = self._client(settings)
                    for start in range(0, len(pending), EMBEDDING_BATCH_SIZE):
                        batch = pending[start:start + EMBEDDING_BATCH_SIZE]
                        response = client.embeddings.create(model=model, input=[item["document"] for item in batch])
                        ordered = sorted(response.data, key=lambda item: item.index)
                        if len(ordered) != len(batch):
                            raise RuntimeError("Embedding service returned an incomplete vocabulary batch")
                        for row, result in zip(batch, ordered):
                            row["vector"] = [float(value) for value in result.embedding]
                            row["embedding_model"] = model
                except Exception as error:
                    logger.exception("Vocabulary embedding failed project=%s entity=%s", self.project_id, entity)
                    failures.append(f"{entity}: embedding service unavailable ({type(error).__name__})")
                    for item in pending:
                        item["vector"] = None
                        item["embedding_model"] = None

            # The DB stores the exact observed value and provenance. Embeddings
            # are an optional internal column on the same vocabulary record.
            self.repository.replace_project_vocabulary_entity(self.project_id, entity, indexed_terms)
            term_count += len(indexed_terms)

        status = "ready" if not failures else "partial"
        if not settings and not failures:
            status = "lexical_fallback"
        return {"status": status, "indexed_entities": len(selected & set(mappings)),
                "indexed_fields": indexed_fields, "term_count": term_count, "vector_model": model,
                "errors": failures[:20]}

    def search(self, query: str, limit: int = DEFAULT_TERM_RESULTS) -> dict[str, Any]:
        limit = max(1, min(int(limit), MAX_TERM_RESULTS))
        query = query.strip()[:2000]
        if not query:
            return {"terms": [], "count": 0, "retrieval": "lexical"}
        query_tokens = _tokens(query)
        query_normalized = _normalized(query)
        settings = self._embedding_settings()
        query_vector: list[float] | None = None
        if settings:
            try:
                response = self._client(settings).embeddings.create(model=settings[1], input=[query])
                query_vector = [float(value) for value in response.data[0].embedding]
            except Exception:
                logger.exception("Vocabulary vector search failed project=%s; using lexical ranking", self.project_id)

        ranked: list[tuple[float, int, dict[str, Any]]] = []
        sequence = 0
        vector_matches = 0
        for row in self.repository.iter_project_vocabulary_terms(self.project_id):
            sequence += 1
            value = str(row.get("value") or "")
            normalized = _normalized(value)
            term_tokens = _tokens(f"{row.get('entity_label', '')} {row.get('property_label', '')} {value}")
            overlap = len(query_tokens & term_tokens) / max(len(query_tokens), 1)
            exact = 1.0 if normalized and normalized == query_normalized else 0.0
            contains = 0.7 if normalized and (normalized in query_normalized or query_normalized in normalized) else 0.0
            semantic = 0.0
            if query_vector is not None and row.get("embedding_model") == settings[1] and row.get("vector_json"):
                try:
                    semantic = _cosine(json.loads(row.get("vector_json") or "[]"), query_vector)
                    vector_matches += 1
                except (TypeError, ValueError):
                    semantic = 0.0
            score = semantic * 0.8 + overlap * 0.2 + max(exact * 1.5, contains)
            if score <= 0:
                continue
            candidate = (score, sequence, {
                "term_id": row["term_id"], "value": value, "entity": row["entity"],
                "entity_label": row["entity_label"], "property": row["property"],
                "property_label": row["property_label"], "source_id": row["source_id"],
                "source_name": row["source_name"], "source_table": row["source_table"],
                "source_column": row["source_column"], "occurrences": row["occurrences"],
                "score": round(score, 4),
            })
            if len(ranked) < limit:
                heapq.heappush(ranked, candidate)
            elif candidate[:2] > ranked[0][:2]:
                heapq.heapreplace(ranked, candidate)
        ranked.sort(key=lambda item: (-item[0], str(item[2]["entity"]).casefold(), str(item[2]["value"]).casefold()))
        items = [item[2] for item in ranked]
        return {"terms": items, "count": len(items), "retrieval": "vector" if vector_matches else "lexical"}
