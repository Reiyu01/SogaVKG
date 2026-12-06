# 結構化語意查詢模型

## 概覽

`semantic_query.py` 以 Pydantic 模型描述結構化語意查詢的輸入。

## 介面

- `SemanticQuery` 包含必填的 `entity`，以及 `fields`、`filters`、`order_by`、`limit`。`QueryFilter` 由 `field`、`operator`、`value` 組成，`OrderBy` 由 `field` 與 `direction` 組成。 [semantic_query.py:SemanticQuery] [semantic_query.py:QueryFilter] [semantic_query.py:OrderBy]

## 不變條件

- `fields` 與 `filters` 預設各自建立空清單。`order_by` 預設為 `None`，`limit` 預設為 20，允許 1 至 500。 [semantic_query.py:SemanticQuery]
- `operator` 預設為 `=`，允許 `=`、`!=`、`>`、`>=`、`<`、`<=`、`LIKE` 與 `IN`。排序方向只接受 `ASC` 或 `DESC`，預設 `ASC`。 [semantic_query.py:QueryFilter] [semantic_query.py:OrderBy]

## 副作用

- None

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_sqlite_semantic_query.py' -v`。
