"""Source-neutral Mapping preview and data-quality summaries."""

from pathlib import Path
from typing import Any

from app.adapters.source_adapter import SQLiteSourceAdapter, SourceAdapter
from app.semantic.mapper import SemanticMapper


def preview_mappings_by_source(mapper: SemanticMapper, sources: dict[str, SourceAdapter] | dict[str, Path], entities: set[str] | None = None) -> list[dict[str, Any]]:
    """Preview mappings through adapters; Path values remain SQLite-compatible."""
    adapters: dict[str, SourceAdapter] = {
        entity: SQLiteSourceAdapter(value) if isinstance(value, Path) else value
        for entity, value in sources.items()
    }
    preview = []
    selected_mappings = mapper.mappings.items() if entities is None else ((name, mapper.get_entity(name)) for name in entities if name in mapper.mappings)
    for entity, mapping in selected_mappings:
        adapter = adapters[entity]
        ingestion = mapping.get("ingestion", {}); table = ingestion.get("source_table"); primary_key = ingestion.get("primary_key", "id")
        columns = adapter.table_columns(table)
        row_count = 0
        valid_count = 0
        missing_primary_key_samples = []
        relation_states = []
        for name, relation in mapping.get("relations", {}).items():
            foreign_key = relation.get("ingestion", {}).get("foreign_key"); target = relation.get("target", {}).get("entity")
            target_mapping = mapper.get_entity(target); target_table = target_mapping.get("ingestion", {}).get("source_table")
            target_key = relation.get("ingestion", {}).get("target_key") or target_mapping.get("ingestion", {}).get("primary_key", "id")
            target_ids = adapters[target].values(target_table, target_key)
            relation_states.append({"name": name, "foreign_key": foreign_key, "target_ids": target_ids, "candidates": 0, "matched": 0, "unmatched": 0, "unmatched_samples": []})

        row_iterator = getattr(adapter, "iter_rows", None)
        rows = row_iterator(table, columns=columns, batch_size=1_000) if row_iterator else iter(adapter.read_rows(table))
        for row in rows:
            row_count += 1
            if row.get(primary_key) is None:
                if len(missing_primary_key_samples) < 20:
                    missing_primary_key_samples.append(row)
            else:
                valid_count += 1
            for state in relation_states:
                foreign_value = row.get(state["foreign_key"])
                if foreign_value is None or row.get(primary_key) is None:
                    continue
                state["candidates"] += 1
                if foreign_value in state["target_ids"]:
                    state["matched"] += 1
                else:
                    state["unmatched"] += 1
                    if len(state["unmatched_samples"]) < 20:
                        state["unmatched_samples"].append({"foreign_key": foreign_value, "primary_key": row.get(primary_key)})

        relations = [{key: value for key, value in state.items() if key not in {"foreign_key", "target_ids"}} for state in relation_states]
        preview.append({"entity": entity, "source_table": table, "rows": row_count, "nodes": valid_count, "skipped_missing_primary_key": row_count - valid_count, "missing_primary_key_samples": missing_primary_key_samples, "duplicate_primary_keys": adapter.duplicate_keys(table, primary_key), "relations": relations})
    return preview


def preview_mappings(mapper: SemanticMapper, db_path: Path) -> list[dict[str, Any]]:
    return preview_mappings_by_source(mapper, {entity: db_path for entity in mapper.mappings})
