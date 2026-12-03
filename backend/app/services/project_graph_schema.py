from collections import OrderedDict
import hashlib
import json
from pathlib import Path
from threading import Lock

from app.services.mapping_service import mapping_manifest, mapping_write_lock


# Each process keeps recent project graphs. The file revisions also detect
# Mapping updates made by other workers and edits to an existing installation.
_graphs = OrderedDict()
_cache_lock = Lock()


def _graph_inputs(repository, project_id, directory):
    files = mapping_manifest(directory)
    sources = repository.list_graph_sources(project_id)
    alignments = repository.list_entity_alignments(project_id)
    legacy = repository.list_relation_rules(project_id)
    return files, sources, alignments, legacy


def project_graph_schema(repository, project_id: str, directory: Path, load_mapper):
    cache_key = repository.path, directory, project_id
    with _cache_lock:
        previous = _graphs.get(cache_key)
        if previous:
            _graphs.move_to_end(cache_key)

    def cache_inputs(inputs, source_ids, vocabulary_enabled):
        files, sources, alignments, legacy = inputs
        referenced_sources = [source for source in sources if source["id"] in source_ids]
        vocabulary = repository.project_vocabulary_summary(project_id) if vocabulary_enabled else {}
        return files, referenced_sources, alignments, legacy, vocabulary

    if previous:
        source_ids, vocabulary_enabled, stamp, graph = previous
        if cache_inputs(_graph_inputs(repository, project_id, directory), source_ids, vocabulary_enabled) == stamp:
            return graph

    if not directory.exists():
        return _build_graph(load_mapper(), {}, repository.list_entity_alignments(project_id), {})

    with mapping_write_lock(directory):
        inputs = _graph_inputs(repository, project_id, directory)
        with _cache_lock:
            previous = _graphs.get(cache_key)
        if previous:
            source_ids, vocabulary_enabled, stamp, graph = previous
            if cache_inputs(inputs, source_ids, vocabulary_enabled) == stamp:
                return graph
        mapper = load_mapper()
        # Loading an old project can migrate legacy relations into Mapping YAML.
        if inputs[3]:
            inputs = _graph_inputs(repository, project_id, directory)
        source_ids = {item.get("ingestion", {}).get("source_id") for item in mapper.mappings.values()}
        vocabulary_enabled = any(
            isinstance(definition, dict) and definition.get("vocabulary_index")
            for item in mapper.mappings.values() for definition in (item.get("properties") or {}).values()
        )
        stamp = cache_inputs(inputs, source_ids, vocabulary_enabled)
        _, sources, alignments, _, vocabulary = stamp
        graph = _build_graph(mapper, {source["id"]: source for source in sources}, alignments, vocabulary)
        with _cache_lock:
            _graphs[cache_key] = (source_ids, vocabulary_enabled, stamp, graph)
            _graphs.move_to_end(cache_key)
            if len(_graphs) > 16:
                _graphs.popitem(last=False)
        return graph


def _build_graph(mapper, sources, alignments, vocabulary_summary):
    source_ids = {mapping.get("ingestion", {}).get("source_id") for mapping in mapper.mappings.values()}
    nodes = []
    edges = []

    for entity, mapping in mapper.mappings.items():

        nodes.append(
            {
                "id": entity,
                "kind": "entity",
                "label": mapping.get(
                    "label",
                    entity,
                ),
                "source_profile_id": mapping.get("ingestion", {}).get("source_id"),
                "source_name": sources.get(mapping.get("ingestion", {}).get("source_id"), {}).get("name", "自動解析來源"),
                "created_at": (mapping.get("metadata") or {}).get("created_at"),
                "properties": list(
                    mapping.get(
                        "properties",
                        {},
                    ).keys()
                ),
                "searchable_properties": [
                    name
                    for name, definition in mapping.get("properties", {}).items()
                    if definition.get("searchable") or definition.get("fulltext")
                ],
            }
        )

        for rel_name, rel in mapping.get(
            "relations",
            {},
        ).items():

            edges.append(
                {
                    "source": entity,
                    "target": rel["target"]["entity"],
                    "label": rel.get(
                        "label",
                        rel_name,
                    ),
                }
            )
    for alignment in alignments:
        edges.append({
            "source": alignment["source_entity"],
            "target": alignment["target_entity"],
            "label": alignment["label"],
            "relationship_type": alignment["relation_type"],
            "identity_mapping": {
                "source_column": alignment["source_column"],
                "target_column": alignment["target_column"],
            },
        })
    vocabulary_entities = [
        (entity, mapping) for entity, mapping in mapper.mappings.items()
        if any(isinstance(definition, dict) and definition.get("vocabulary_index")
               for definition in (mapping.get("properties") or {}).values())
    ]
    if vocabulary_entities:
        vocabulary_node_id = "__project_vocabulary__"
        nodes.append({
            "id": vocabulary_node_id, "kind": "vocabulary", "label": "詞彙表",
            "source_name": "專案詞彙索引", "term_count": vocabulary_summary["term_count"],
            "created_at": vocabulary_summary.get("updated_at"),
            "properties": ["詞彙", "來源資料類型", "來源欄位", "出現次數"],
            "searchable_properties": ["詞彙"],
        })
        edges.extend({"source": vocabulary_node_id, "target": entity, "label": "收錄詞彙"}
                     for entity, _ in vocabulary_entities)
    return {
        "nodes": nodes,
        "edges": edges,
        "model_revision": hashlib.sha256(json.dumps(
            {"mappings": mapper.mappings, "alignments": alignments,
             "vocabulary": vocabulary_summary,
             "sources": sorted((item["id"], item["updated_at"]) for item in sources.values()
                               if item["id"] in source_ids)},
            sort_keys=True, default=str,
        ).encode()).hexdigest(),
    }

