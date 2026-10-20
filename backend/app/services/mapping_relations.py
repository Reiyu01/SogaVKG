"""Canonical Mapping relation accessors and legacy configuration migration."""

from __future__ import annotations

from typing import Any

from app.semantic.mapper import SemanticMapper


def mapping_relations(mapper: SemanticMapper) -> list[dict[str, Any]]:
    """Expose Mapping relations in the bounded adaptive planner's normalized shape."""
    result = []
    for source_entity, mapping in mapper.mappings.items():
        for relation_name, relation in mapping.get("relations", {}).items():
            target_entity = relation.get("target", {}).get("entity")
            if not target_entity or target_entity not in mapper.mappings:
                continue
            ingestion = relation.get("ingestion", {})
            source_column = ingestion.get("foreign_key")
            target_mapping = mapper.get_entity(target_entity)
            target_column = ingestion.get("target_key") or target_mapping.get("ingestion", {}).get("primary_key", "id")
            if not source_column or not target_column:
                continue
            result.append({
                "id": f"mapping:{source_entity}:{relation_name}",
                "source_entity": source_entity,
                "relation_name": relation_name,
                "target_entity": target_entity,
                "source_column": source_column,
                "target_column": target_column,
                "display_property": relation.get("display", {}).get("property"),
                "definition_source": "mapping",
            })
    return result


def migrate_legacy_relations(mapper: SemanticMapper, legacy_rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fold legacy repository rules into Mapping YAML in memory, with YAML precedence.

    Callers persist only the mappings changed by this one-time, additive migration.
    Existing Mapping relationships are never overwritten by stale repository rules.
    """
    changed = []
    for rule in legacy_rules:
        source_entity = rule.get("source_entity")
        target_entity = rule.get("target_entity")
        if source_entity not in mapper.mappings or target_entity not in mapper.mappings:
            continue
        mapping = mapper.mappings[source_entity]
        relations = mapping.setdefault("relations", {})
        relation_name = rule.get("relation_name")
        if not relation_name or relation_name in relations:
            continue
        relations[relation_name] = {
            "label": relation_name,
            "ingestion": {"foreign_key": rule.get("source_column"), "target_key": rule.get("target_column")},
            "target": {"entity": target_entity},
            "display": {"property": rule.get("display_property")} if rule.get("display_property") else {},
        }
        changed.append(mapping)
    return changed


def represented_legacy_relation_ids(mapper: SemanticMapper, legacy_rules: list[dict[str, Any]]) -> list[str]:
    """Return legacy row IDs whose definitions now exist in canonical Mapping."""
    represented = []
    for rule in legacy_rules:
        source_entity = rule.get("source_entity")
        relation_name = rule.get("relation_name")
        if source_entity in mapper.mappings and relation_name in mapper.get_entity(source_entity).get("relations", {}):
            if rule.get("id"):
                represented.append(rule["id"])
    return represented
