"""Offline OpenAPI catalog parsing; external references are never fetched."""

from __future__ import annotations

from typing import Any

import yaml


def preview_openapi_spec(spec_text: str) -> dict[str, Any]:
    if not spec_text or len(spec_text.encode("utf-8")) > 1_000_000:
        raise ValueError("OpenAPI 規格必須小於 1 MB。")
    try:
        spec = yaml.safe_load(spec_text)
    except yaml.YAMLError as error:
        raise ValueError("OpenAPI 規格不是有效的 JSON 或 YAML。") from error
    if not isinstance(spec, dict) or not str(spec.get("openapi", "")).startswith(("3.0.", "3.1.")):
        raise ValueError("目前只支援 OpenAPI 3.0 與 3.1 規格。")
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        raise ValueError("OpenAPI 規格缺少 paths。")
    operations = []
    for path, path_item in paths.items():
        if not isinstance(path, str) or not isinstance(path_item, dict) or not path.startswith("/"):
            continue
        for method, operation in path_item.items():
            if method.lower() != "get" or not isinstance(operation, dict):
                continue
            parameters = []
            for parameter in [*(path_item.get("parameters") or []), *(operation.get("parameters") or [])]:
                if not isinstance(parameter, dict) or "$ref" in parameter:
                    continue
                if parameter.get("in") in {"query", "path"}:
                    parameters.append({"name": str(parameter.get("name") or ""), "in": parameter["in"], "required": bool(parameter.get("required"))})
            required_path_parameters = [item for item in parameters if item["in"] == "path" and item["required"]]
            operations.append({
                "path": path,
                "operation_id": str(operation.get("operationId") or ""),
                "summary": str(operation.get("summary") or operation.get("description") or path)[:300],
                "parameters": parameters,
                "can_list": not required_path_parameters,
                "path_parameters": [item for item in parameters if item["in"] == "path"],
                "query_parameters": [item for item in parameters if item["in"] == "query"],
            })
    if len(operations) > 500:
        operations = operations[:500]
    return {"title": str((spec.get("info") or {}).get("title") or "OpenAPI API")[:200], "operations": operations}
