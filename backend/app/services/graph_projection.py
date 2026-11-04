"""Build a bounded visual graph directly from mapped source adapters.

The projection is deliberately read-only: it does not copy customer data into a
second graph database.  Mapping remains the single definition of entities and
relationships used by both the graph view and future AI queries.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from decimal import Decimal, InvalidOperation

from app.adapters.source_adapter import SQLiteSourceAdapter, SourceAdapter
from app.semantic.mapper import SemanticMapper


class GraphProjectionService:
    def __init__(self, mapper: SemanticMapper, sources: SourceAdapter | dict[str, SourceAdapter] | Path | dict[str, Path], identity_mappings: list[dict[str, Any]] | None = None):
        self.mapper = mapper
        self.identity_mappings = identity_mappings or []
        # Path inputs are retained for callers of the original SQLite-only API.
        if isinstance(sources, Path):
            adapter = SQLiteSourceAdapter(sources)
            self.sources = {entity: adapter for entity in mapper.mappings}
        elif isinstance(sources, dict):
            path_adapters: dict[Path, SQLiteSourceAdapter] = {}
            self.sources = {
                entity: path_adapters.setdefault(source, SQLiteSourceAdapter(source)) if isinstance(source, Path) else source
                for entity, source in sources.items()
            }
        else:
            self.sources = {entity: sources for entity in mapper.mappings}

    def source_for_entity(self, entity: str) -> SourceAdapter:
        return self.sources[entity]

    def _relations(self, entity: str, mapping: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Return the canonical relations from Mapping YAML."""
        return dict(mapping.get("relations", {}))

    @staticmethod
    def _node_id(entity: str, source_id: Any) -> str:
        return f"{entity}:{source_id}"

    @staticmethod
    def _mapping_table(mapping: dict[str, Any]) -> str:
        return mapping.get("ingestion", {}).get("source_table") or mapping.get("source", {}).get("table")

    @staticmethod
    def _primary_key(mapping: dict[str, Any]) -> str:
        return mapping.get("ingestion", {}).get("primary_key", "id")

    @staticmethod
    def _display_property(mapping: dict[str, Any]) -> str | None:
        properties = mapping.get("properties", {})
        explicit = mapping.get("display_property")
        if explicit in properties:
            return explicit
        return next((name for name in ("name", "title", "label") if name in properties), None)

    @staticmethod
    def _label(entity: str, mapping: dict[str, Any], row: dict[str, Any]) -> str:
        property_name = GraphProjectionService._display_property(mapping)
        if property_name:
            column = mapping.get("properties", {}).get(property_name, {}).get("column")
            if column and row.get(column) not in (None, ""):
                return str(row[column])
        return str(row.get(GraphProjectionService._primary_key(mapping), entity))

    def _node_columns(self, entity: str, mapping: dict[str, Any]) -> set[str]:
        columns = {item.get("column") for item in mapping.get("properties", {}).values() if item.get("column")}
        columns.add(self._primary_key(mapping))
        for relation in self._relations(entity, mapping).values():
            foreign_key = relation.get("ingestion", {}).get("foreign_key")
            if foreign_key:
                columns.add(foreign_key)
        for source_entity, source_mapping in self.mapper.mappings.items():
            for relation in self._relations(source_entity, source_mapping).values():
                if relation.get("target", {}).get("entity") == entity:
                    target_key = relation.get("ingestion", {}).get("target_key")
                    if target_key:
                        columns.add(target_key)
        return columns

    def _rows(self, entity: str, adapter: SourceAdapter, mapping: dict[str, Any], limit: int) -> list[dict[str, Any]]:
        table = self._mapping_table(mapping)
        primary_key = self._primary_key(mapping)
        if not table:
            raise ValueError("Mapping does not define ingestion.source_table")
        rows = adapter.query_rows(table, columns=self._node_columns(entity, mapping), limit=limit)
        return [row for row in rows if row.get(primary_key) is not None]

    def _as_node(self, entity: str, mapping: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
        source_id = row[self._primary_key(mapping)]
        return {
            "id": self._node_id(entity, source_id), "entity": entity,
            "source_id": source_id, "label": self._label(entity, mapping, row), "properties": row,
            "editable_fields": sorted(self.editable_fields(entity)),
        }

    def editable_fields(self, entity: str) -> set[str]:
        """Mapped property columns that cannot alter identity or graph joins."""
        if not self.source_for_entity(entity).supports_updates:
            return set()
        mapping = self.mapper.get_entity(entity)
        protected = {self._primary_key(mapping)}
        for source_entity, source_mapping in self.mapper.mappings.items():
            for relation in self._relations(source_entity, source_mapping).values():
                ingestion = relation.get("ingestion", {})
                if source_entity == entity and ingestion.get("foreign_key"):
                    protected.add(ingestion["foreign_key"])
                target_entity = relation.get("target", {}).get("entity")
                if target_entity == entity and ingestion.get("target_key"):
                    protected.add(ingestion["target_key"])
        for alignment in self.identity_mappings:
            if alignment.get("source_entity") == entity:
                protected.add(alignment.get("source_column"))
            if alignment.get("target_entity") == entity:
                protected.add(alignment.get("target_column"))
        properties = mapping.get("properties", {})
        return {
            item.get("column") for item in properties.values()
            if item.get("column") and item.get("column") not in protected
        }

    def update_record(self, entity: str, source_id: Any, changes: dict[str, Any], expected: dict[str, Any] | None = None) -> dict[str, Any]:
        mapping = self.mapper.get_entity(entity)
        if not changes or not set(changes) <= self.editable_fields(entity):
            raise ValueError("Only mapped, non-key properties can be edited")
        table = self._mapping_table(mapping)
        primary_key = self._primary_key(mapping)
        return self.source_for_entity(entity).update_row(table, primary_key, source_id, changes, expected)

    def entity_nodes(self, entity: str, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """Load one bounded instance page for a selected Entity node."""
        if not 1 <= limit <= 50 or not 0 <= offset <= 50_000:
            raise ValueError("Graph instance pages require limit 1–50 and offset 0–50000")
        mapping = self.mapper.get_entity(entity)
        adapter = self.source_for_entity(entity)
        table = self._mapping_table(mapping)
        rows = adapter.query_rows(table, columns=self._node_columns(entity, mapping), limit=limit + 1, offset=offset)
        rows = [row for row in rows if row.get(self._primary_key(mapping)) is not None]
        has_more = len(rows) > limit
        page = rows[:limit]
        return {
            "nodes": [self._as_node(entity, mapping, row) for row in page],
            "edges": [],
            "pagination": {
                "offset": offset,
                "limit": limit,
                "returned": len(page),
                "next_offset": offset + len(page),
                "has_more": has_more,
            },
        }

    def search(self, keyword: str, entity: str | None = None, limit: int = 30) -> dict[str, Any]:
        """Find mapped instances outside the initially projected graph window."""
        keyword = keyword.strip()
        if len(keyword) < 2:
            raise ValueError("Search keyword must contain at least 2 characters")
        if not 1 <= limit <= 100:
            raise ValueError("Search limit must be between 1 and 100")
        entities = [entity] if entity else list(self.mapper.mappings)
        results = []
        per_entity = min(10, limit)
        for name in entities:
            mapping = self.mapper.get_entity(name)
            properties = mapping.get("properties", {})
            searchable = {
                definition.get("column") for definition in properties.values()
                if (definition.get("searchable") or definition.get("fulltext")) and definition.get("column")
            }
            if not searchable:
                continue
            rows = self.source_for_entity(name).search_rows(self._mapping_table(mapping), searchable, keyword, per_entity)
            for row in rows:
                if row.get(self._primary_key(mapping)) is not None:
                    results.append(self._as_node(name, mapping, row))
                    if len(results) >= limit:
                        return {"nodes": results, "count": len(results), "limit": limit}
        return {"nodes": results, "count": len(results), "limit": limit}

    def neighbors(self, entity: str, source_id: str, limit: int = 20) -> dict[str, Any]:
        """Expand both incoming and outgoing Mapping relations for a data node."""
        mapping = self.mapper.get_entity(entity)
        primary_key = self._primary_key(mapping)
        table = self._mapping_table(mapping)
        if not table:
            raise ValueError(f"{entity} has no source table")
        nodes: dict[str, dict[str, Any]] = {}
        edges: dict[str, dict[str, Any]] = {}
        rows = self.source_for_entity(entity).find_rows(table, primary_key, source_id, limit=1, columns=self._node_columns(entity, mapping))
        if not rows:
            raise ValueError(f"{entity} record {source_id!r} was not found")
        source = rows[0]
        source_node = self._node_id(entity, source[primary_key])

        lookups: dict[tuple[str, str], dict[str, Any]] = {}

        def collect_relation(row_entity: str, relation_name: str, relation: dict[str, Any], *, outgoing: bool) -> None:
            target_entity = relation.get("target", {}).get("entity")
            if target_entity not in self.mapper.mappings:
                return
            foreign_key = relation.get("ingestion", {}).get("foreign_key")
            if not foreign_key:
                return
            other_entity = target_entity if outgoing else row_entity
            other_mapping = self.mapper.get_entity(other_entity)
            target_mapping = self.mapper.get_entity(target_entity)
            target_key = relation.get("ingestion", {}).get("target_key") or self._primary_key(target_mapping)
            match_value = source.get(foreign_key) if outgoing else source.get(target_key)
            if match_value is None:
                return
            other_table = self._mapping_table(other_mapping)
            lookup_column = target_key if outgoing else foreign_key
            lookup = lookups.setdefault((other_entity, lookup_column), {"table": other_table, "keys": set(), "relations": []})
            lookup["keys"].add(match_value)
            lookup["relations"].append((row_entity, relation_name, relation, outgoing, match_value))

        for relation_name, relation in self._relations(entity, mapping).items():
            collect_relation(entity, relation_name, relation, outgoing=True)
        for upstream_entity, upstream_mapping in self.mapper.mappings.items():
            for relation_name, relation in self._relations(upstream_entity, upstream_mapping).items():
                if relation.get("target", {}).get("entity") == entity:
                    collect_relation(upstream_entity, relation_name, relation, outgoing=False)

        def same_key(left: Any, right: Any) -> bool:
            if left == right:
                return True
            if left is None or right is None:
                return False
            if str(left).strip() == str(right).strip():
                return True
            try:
                a, b = Decimal(str(left).strip()), Decimal(str(right).strip())
                return a.is_finite() and b.is_finite() and a == b
            except (InvalidOperation, ValueError):
                return False

        for (other_entity, lookup_column), lookup in lookups.items():
            other_mapping = self.mapper.get_entity(other_entity)
            columns = self._node_columns(other_entity, other_mapping) | {lookup_column}
            matched_rows = self.source_for_entity(other_entity).fetch_rows(
                lookup["table"], columns=columns, key_column=lookup_column,
                keys=lookup["keys"], limit=max(1, min(limit * len(lookup["keys"]), 5000)),
            )
            for row_entity, relation_name, relation, outgoing, match_value in lookup["relations"]:
                target_mapping = self.mapper.get_entity(relation.get("target", {}).get("entity"))
                relation_column = (
                    relation.get("ingestion", {}).get("target_key") or self._primary_key(target_mapping)
                    if outgoing else relation.get("ingestion", {}).get("foreign_key")
                )
                for matched in [row for row in matched_rows if same_key(row.get(relation_column), match_value)][:max(1, min(limit, 300))]:
                    other_node = self._as_node(other_entity, other_mapping, matched)
                    nodes[other_node["id"]] = other_node
                    if outgoing:
                        edge_source, edge_target = source_node, other_node["id"]
                    else:
                        edge_source = self._node_id(row_entity, matched[self._primary_key(self.mapper.get_entity(row_entity))])
                        edge_target = source_node
                    edge_id = f"{edge_source}:{relation_name}:{edge_target}"
                    edges[edge_id] = {"id": edge_id, "source": edge_source, "target": edge_target, "type": relation.get("label") or relation_name}
        return {"nodes": list(nodes.values()), "edges": list(edges.values())}

    def project(self, limit: int = 120) -> dict[str, Any]:
        limit = max(1, min(limit, 300))
        mappings = self.mapper.mappings
        if not mappings:
            return {"nodes": [], "edges": [], "count": {"nodes": 0, "edges": 0}}

        per_entity = max(1, limit // len(mappings))
        nodes: dict[str, dict[str, Any]] = {}
        edges: dict[str, dict[str, Any]] = {}

        rows_by_entity: dict[str, list[dict[str, Any]]] = {}
        for entity, mapping in mappings.items():
            rows = self._rows(entity, self.source_for_entity(entity), mapping, per_entity)
            rows_by_entity[entity] = rows
            primary_key = self._primary_key(mapping)
            for row in rows:
                source_id = row[primary_key]
                node_id = self._node_id(entity, source_id)
                nodes[node_id] = self._as_node(entity, mapping, row)

        for entity, mapping in mappings.items():
            source_key = self._primary_key(mapping)
            for relation_name, relation in self._relations(entity, mapping).items():
                target_entity = relation.get("target", {}).get("entity")
                if target_entity not in mappings:
                    continue
                foreign_key = relation.get("ingestion", {}).get("foreign_key")
                target_mapping = mappings[target_entity]
                target_key = relation.get("ingestion", {}).get("target_key") or self._primary_key(target_mapping)
                if not foreign_key:
                    continue
                target_rows: dict[Any, list[dict[str, Any]]] = {}
                for target_row in rows_by_entity.get(target_entity, []):
                    target_rows.setdefault(target_row.get(target_key), []).append(target_row)
                for row in rows_by_entity[entity]:
                    target_value = row.get(foreign_key)
                    matches = target_rows.get(target_value, [])
                    if target_value is None or not matches:
                        continue
                    source = self._node_id(entity, row[source_key])
                    for target_row in matches:
                        target = self._node_id(target_entity, target_row[self._primary_key(target_mapping)])
                        edge_id = f"{source}:{relation_name}:{target}"
                        edges[edge_id] = {
                            "id": edge_id,
                            "source": source,
                            "target": target,
                            "type": relation.get("label") or relation_name,
                        }

        return {
            "nodes": list(nodes.values()),
            "edges": list(edges.values()),
            "count": {"nodes": len(nodes), "edges": len(edges)},
        }

    def records(self, entity: str, limit: int = 50, keyword: str | None = None) -> dict[str, Any]:
        mapping = self.mapper.get_entity(entity)
        limit = max(1, min(limit, 100))
        table = self._mapping_table(mapping)
        if not table:
            raise ValueError(f"{entity} has no source table")
        properties = mapping.get("properties", {})
        searchable = [item.get("column") for item in properties.values() if item.get("searchable") or item.get("fulltext")]
        rows = self.source_for_entity(entity).read_rows(table)
        if keyword and not searchable:
            rows = []
        elif keyword:
            normalized = keyword.lower()
            rows = [row for row in rows if any(normalized in str(row.get(column, "")).lower() for column in searchable)]
        rows = rows[:limit]
        display_property = self._display_property(mapping)
        display_column = mapping.get("properties", {}).get(display_property, {}).get("column") if display_property else None
        return {"entity": entity, "primary_key": self._primary_key(mapping), "display_column": display_column,
                "editable_fields": sorted(self.editable_fields(entity)), "data": rows, "count": len(rows)}
