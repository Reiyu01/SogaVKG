import hashlib
import json


def definitions_fingerprint(items) -> str:
    """Compare semantic definitions independently of their row IDs and order."""
    ignored = {"id", "project_id", "created_at", "updated_at"}
    definitions = []
    for item in items:
        definition = {key: value for key, value in item.items() if key not in ignored}
        if isinstance(definition.get("metadata"), dict):
            metadata = {key: value for key, value in definition.pop("metadata").items() if key not in ignored}
            if metadata:
                definition["metadata"] = metadata
        definitions.append(json.dumps(definition, sort_keys=True, default=str))
    digest = hashlib.sha256()
    for definition in sorted(definitions):
        digest.update(definition.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def model_fingerprint(mappings, alignments) -> str:
    return model_fingerprint_from_mappings(definitions_fingerprint(mappings), alignments)


def model_fingerprint_from_mappings(mapping_fingerprint: str, alignments) -> str:
    return mapping_fingerprint + ":" + definitions_fingerprint(alignments)
