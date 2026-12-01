"""Discover links on published Mappings without relying on sample overlap."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict

from app.services.data_preflight import propose_automatic_relations, verify_automatic_relations

GENERIC_KEYS = {"id", "uuid", "no", "code", "key", "編號", "编号", "代碼", "代码", "序號", "序号", "識別碼"}
KEY_SUFFIX = r"(?:id|uuid|code|number|no|key|編號|编号|代碼|代码|編碼|编码|識別碼)$"
GENERATED_KEY = re.compile(r"platform[_ ]?id(?:[_ ]?\d+)?$", re.IGNORECASE)
MAX_CANDIDATES_PER_ENTITY = 30


def _key(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(value or "")).casefold())


def _table_stems(mapping):
    for value in (mapping.get("entity"), mapping.get("label"), mapping.get("table"), mapping.get("source_name")):
        if not value:
            continue
        name = str(value).split(" · ", 1)[0].rsplit("/", 1)[-1]
        name = re.sub(r"\.(?:csv|xlsx|tsv)$|__[a-f0-9]{12}$", "", name, flags=re.IGNORECASE)
        name = re.sub(r"^\d+[_ -]+", "", name)
        stem = re.sub(r"(?:名冊|清單|主檔|資料|master|list)$", "", _key(name))
        if not stem or stem in {"資料", "record", "records", "data", "table"}:
            continue
        yield stem
        if stem.isascii() and stem.endswith("s"):
            yield stem[:-1]


def _columns(mapping):
    aliases = defaultdict(set)
    for field in mapping["property_mappings"]:
        column = field["source_column"]
        if not column or GENERATED_KEY.fullmatch(column):
            continue
        for value in (column, field.get("property"), field.get("label")):
            if key := _key(value):
                aliases[column].add(key)
    primary = mapping.get("primary_key")
    if primary and not GENERATED_KEY.fullmatch(primary):
        aliases[primary].add(_key(primary))
    return aliases


def _qualified(aliases):
    hints = set()
    for alias in aliases - GENERIC_KEYS:
        suffix = re.search(KEY_SUFFIX, alias)
        if suffix and suffix.start() >= 2:
            hints.update({alias, "stem:" + alias[:suffix.start()]})
    return hints


def find_published_relation_candidates(mappings, selected):
    targets = defaultdict(dict)
    columns = {item["entity"]: _columns(item) for item in mappings}
    for mapping in mappings:
        entity = mapping["entity"]
        for column, aliases in columns[entity].items():
            hints = _qualified(aliases)
            if aliases & GENERIC_KEYS:
                hints.update("stem:" + stem for stem in _table_stems(mapping))
            for hint in hints:
                targets[hint][(entity, column)] = mapping

    candidates_by_ref = {}
    outcomes = []
    for mapping in selected:
        entity = mapping["entity"]
        existing_fks = {relation["foreign_key"] for relation in mapping["relations"]}
        candidates = candidates_by_ref[entity] = []
        for column, aliases in sorted(columns[entity].items()):
            if column in existing_fks:
                continue
            matches = {}
            for alias in _qualified(aliases):
                for (target_entity, target_column), target in targets.get(alias, {}).items():
                    if (mapping["source_id"], mapping["table"]) != (target["source_id"], target["table"]):
                        matches[(target_entity, target_column)] = target
            if len(candidates) + len(matches) > MAX_CANDIDATES_PER_ENTITY:
                outcomes.append({
                    "source_entity": entity, "source_column": column, "status": "skipped",
                    "reason": "此欄位的候選超出本次比對範圍，未建立關係",
                })
                continue
            for (target_entity, target_column), target in sorted(matches.items()):
                raw_id = f"{entity}\0{column}\0{target_entity}\0{target_column}"
                candidates.append({
                    "candidate_id": hashlib.sha256(raw_id.encode()).hexdigest()[:16],
                    "source_column": column, "target_entity": target_entity, "target_column": target_column,
                    "target_source_id": target["source_id"], "target_table": target["table"],
                    "target_entity_label": target.get("label"), "target_source_name": target.get("source_name"),
                    "target_column_is_primary_key": target_column == target.get("primary_key"),
                })
    return candidates_by_ref, outcomes


def plan_published_relations(mappings, selected, adapters_by_source, candidates_by_ref, outcomes):
    profiles = [{
        "ref": item["entity"], "entity": item["entity"], "table": item["table"],
        "source_id": item["source_id"], "source_name": item.get("source_name"),
        "columns": [{"name": column} for column in item["fields"]],
        "declared_foreign_keys": [],
    } for item in selected]
    # Check complete key sets before asking the model. A synthetic plan reuses
    # the key verifier without treating a metadata match as an AI decision.
    plans = {ref: {"relation_suggestions": [
        {"candidate_id": candidate["candidate_id"], "confidence": "high", "cardinality": "many_to_one"}
        for candidate in candidates
    ]} for ref, candidates in candidates_by_ref.items()}
    evidence = verify_automatic_relations(profiles, plans, candidates_by_ref, adapters_by_source, allow_business_keys=True)
    eligible_ids = {item["candidate_id"] for item in evidence if item["status"] == "verified"}
    verified = {
        ref: [{**candidate, "target_column_verified_unique": True, "analysis_scope": "full",
               "source_coverage": 1.0} for candidate in candidates if candidate["candidate_id"] in eligible_ids]
        for ref, candidates in candidates_by_ref.items()
    }
    model_plans = {ref: {"review_status": "ready", "relation_suggestions": []} for ref in verified}
    contextual_entities = set(verified) | {item["target_entity"] for items in verified.values() for item in items}
    analysis_status = propose_automatic_relations(
        profiles, model_plans, verified, False, [item for item in mappings if item["entity"] in contextual_entities],
    )
    accepted = {item["candidate_id"] for plan in model_plans.values() for item in plan["relation_suggestions"]
                if item["confidence"] == "high" and item["cardinality"] in {"many_to_one", "one_to_one"}}
    for item in evidence:
        if item["status"] == "verified" and item["candidate_id"] not in accepted:
            item.update(status="skipped", reason="AI 關聯服務不可用" if analysis_status == "unavailable" else "AI 未確認關聯語意")
    return evidence + outcomes, analysis_status
