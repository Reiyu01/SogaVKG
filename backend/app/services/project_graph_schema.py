from collections import OrderedDict
import hashlib
import json
from pathlib import Path
from threading import Lock

from app.services.mapping_service import mapping_manifest, mapping_write_lock


# Each process keeps recent project graphs. The file revisions also detect
# Mapping updates made by other workers and edits to an existing installation.
_graphs = OrderedDict()
_group_indexes = OrderedDict()
_cache_lock = Lock()


def _graph_inputs(repository, project_id, directory):
    files = mapping_manifest(directory)
    sources = repository.list_graph_sources(project_id)
    alignments = repository.list_entity_alignments(project_id)
    legacy = repository.list_relation_rules(project_id)
    return files, sources, alignments, legacy


def _group_inputs(repository, project_id, directory):
    # Folders are part of the group index revision: creating or renaming a
    # folder must invalidate pages loaded under the old layout. Membership is
    # in the Mapping files, which the manifest already covers.
    folders = repository.list_graph_folders(project_id)
    return (*_graph_inputs(repository, project_id, directory), folders)


def _entity_node(entity, mapping, sources):
    source_id = (mapping.get("ingestion") or {}).get("source_id")
    properties = mapping.get("properties") or {}
    return {
        "id": entity,
        "kind": "entity",
        "label": mapping.get("label", entity),
        "source_profile_id": source_id,
        "source_name": sources.get(source_id, {}).get("name", "自動解析來源"),
        "created_at": (mapping.get("metadata") or {}).get("created_at"),
        "properties": list(properties),
        "searchable_properties": [
            name for name, definition in properties.items()
            if isinstance(definition, dict) and (definition.get("searchable") or definition.get("fulltext"))
        ],
    }


def entity_folder(mapping):
    """Return ``(folder_id, label)`` from a Mapping's ``metadata.graph_folder``, or None."""
    metadata = mapping.get("metadata")
    folder = metadata.get("graph_folder") if isinstance(metadata, dict) else None
    if isinstance(folder, dict) and isinstance(folder.get("id"), str) and folder["id"].strip():
        return folder["id"].strip(), str(folder.get("label") or "資料夾").strip() or "資料夾"
    return None


def _entity_group(mapping):
    metadata = mapping.get("metadata")
    group = metadata.get("graph_group") if isinstance(metadata, dict) else None
    if isinstance(group, dict):
        kind, key, label = (group.get(field) for field in ("kind", "key", "label"))
        if kind in ("drive", "sheets") and isinstance(key, str) and key.strip() and isinstance(label, str) and label.strip():
            group_id = hashlib.sha256(f"{kind}:{key.strip()}".encode()).hexdigest()
            return group_id, label.strip(), kind
    return "ungrouped", "未分組", None


class ProjectGraphGroups:
    def __init__(self, mappings, sources, alignments, revision, folders=()):
        self.mappings = mappings
        self.sources = {source["id"]: source for source in sources}
        self.revision = revision
        self.groups = {}
        self.members = {}
        self.entity_groups = {}
        self.alignments = {}
        self.vocabulary_enabled = False
        group_dates = {}
        for folder in folders:
            # Folders show even when empty, so people can create one first and fill it later.
            self.groups[folder["id"]] = {"id": folder["id"], "label": folder["name"], "kind": "folder"}
            self.members[folder["id"]] = []
        for entity in sorted(mappings, key=str.casefold):
            mapping = mappings[entity]
            folder = entity_folder(mapping)
            if folder:
                folder_id, label = folder
                if folder_id not in self.groups:
                    # A Mapping can name a folder this database does not list
                    # (for example after importing another project's YAML).
                    self.groups[folder_id] = {"id": folder_id, "label": label, "kind": "folder"}
                    self.members[folder_id] = []
                self.members[folder_id].append(entity)
                self.entity_groups[entity] = folder_id
            else:
                group_id, label, kind = _entity_group(mapping)
                self.members.setdefault(group_id, []).append(entity)
                self.entity_groups[entity] = group_id
                metadata = mapping.get("metadata") or {}
                created = str(metadata.get("created_at") or "") if isinstance(metadata, dict) else ""
                if group_id not in group_dates or created > group_dates[group_id]:
                    group_dates[group_id] = created
                    self.groups[group_id] = {"id": group_id, "label": label, "kind": kind}
            self.vocabulary_enabled |= any(
                isinstance(definition, dict) and bool(definition.get("vocabulary_index"))
                for definition in (mapping.get("properties") or {}).values()
            )
        for group_id, summary in self.groups.items():
            summary["member_count"] = len(self.members[group_id])
        # People's folders first, then groups derived from sources, "未分組" last.
        self.ordered_groups = sorted(self.groups.values(), key=lambda group: (
            group["kind"] != "folder", group["id"] == "ungrouped", group["label"].casefold(), group["id"],
        ))
        for alignment in alignments:
            self.alignments.setdefault(alignment["source_entity"], []).append(alignment)

    def summary(self, offset, limit, selected_group=None):
        return {
            "groups": self.ordered_groups[offset:offset + limit],
            "selected_group": self.groups.get(selected_group),
            "model_revision": self.revision,
            "vocabulary_enabled": self.vocabulary_enabled,
            "has_more": offset + limit < len(self.groups),
        }

    def search_concepts(self, keyword, limit):
        """Find concepts by display name, Entity name, source table or group name.

        Reads only the in-memory index, never a data source, so it stays fast
        for projects with hundreds of tables.
        """
        needle = " ".join(str(keyword).split()).casefold()
        if not needle:
            return []
        ranked = []
        for entity, mapping in self.mappings.items():
            ingestion = mapping.get("ingestion") or {}
            label = str(mapping.get("label") or entity)
            table = str(ingestion.get("source_table") or (mapping.get("source") or {}).get("table") or "")
            group = self.groups[self.entity_groups[entity]]
            names = [label.casefold(), entity.casefold()]
            if needle in names:
                rank = 0
            elif any(name.startswith(needle) for name in names):
                rank = 1
            elif any(needle in name for name in names):
                rank = 2
            elif needle in table.casefold():
                rank = 3
            elif needle in str(group["label"]).casefold():
                rank = 4
            else:
                continue
            ranked.append((rank, label.casefold(), entity, table, group))
        ranked.sort(key=lambda item: item[:3])
        results = []
        for _, _, entity, table, group in ranked[:limit]:
            node = _entity_node(entity, self.mappings[entity], self.sources)
            results.append({"entity": entity, "label": node["label"], "source_name": node["source_name"],
                            "source_table": table, "group": group})
        return results

    def page(self, group_id, offset, limit, entity=None):
        members = self.members[group_id]
        names = [entity] if entity is not None else members[offset:offset + limit]
        nodes, edges = [], []
        for name in names:
            mapping = self.mappings[name]
            nodes.append(_entity_node(name, mapping, self.sources))
            for relation_name, relation in (mapping.get("relations") or {}).items():
                target = (relation.get("target") or {}).get("entity")
                if target in self.mappings:
                    edges.append({"id": ["relation", name, relation_name], "source": name, "target": target,
                                  "label": relation.get("label", relation_name)})
            for alignment in self.alignments.get(name, []):
                if alignment["target_entity"] in self.mappings:
                    edges.append({"id": ["alignment", alignment["id"]], "source": name, "target": alignment["target_entity"],
                                  "label": alignment["label"], "identity_mapping": True})
        return {"nodes": nodes, "edges": edges, "group": self.groups[group_id], "model_revision": self.revision,
                "next_offset": offset + len(names), "has_more": entity is None and offset + len(names) < len(members)}


def project_graph_groups(repository, project_id, directory, load_mapper):
    key = repository.path, directory, project_id
    inputs = _group_inputs(repository, project_id, directory)
    with _cache_lock:
        previous = _group_indexes.get(key)
        if previous and previous[0] == inputs:
            _group_indexes.move_to_end(key)
            return previous[1]
    with mapping_write_lock(directory):
        inputs = _group_inputs(repository, project_id, directory)
        with _cache_lock:
            previous = _group_indexes.get(key)
            if previous and previous[0] == inputs:
                return previous[1]
        mapper = load_mapper()
        if inputs[3]:
            inputs = _group_inputs(repository, project_id, directory)
        revision = hashlib.sha256(json.dumps(inputs, default=str, sort_keys=True).encode()).hexdigest()
        index = ProjectGraphGroups(mapper.mappings, inputs[1], inputs[2], revision, inputs[4])
        with _cache_lock:
            _group_indexes[key] = (inputs, index)
            _group_indexes.move_to_end(key)
            if len(_group_indexes) > 16:
                _group_indexes.popitem(last=False)
        return index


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

        nodes.append(_entity_node(entity, mapping, sources))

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

