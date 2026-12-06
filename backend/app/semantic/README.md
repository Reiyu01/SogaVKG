# 語意 Mapping 讀取與描述

## 概覽

這個套件讀取 Mapping YAML，提供 Entity、Property、Relation 與來源欄位存取，並產生語意模型指紋及自適應查詢使用的結構描述。

## 介面

- 套件匯出 `SemanticMapper(mapping_dir, allow_empty=False)`。`get_entity()`、`get_source()`、`get_table()`、`get_alias()` 取得概念與來源。`get_properties()`、`get_property()`、`get_property_column()`、`get_relations()` 和 `get_relation()` 讀取屬性及關係。 [__init__.py:SemanticMapper] [mapper.py:SemanticMapper]
- `definitions_fingerprint()` 比對定義，`model_fingerprint()` 結合 Mapping 與概念對應指紋。已具備 Mapping 指紋時可使用 `model_fingerprint_from_mappings()`。 [model_revision.py:definitions_fingerprint] [model_revision.py:model_fingerprint] [model_revision.py:model_fingerprint_from_mappings]
- `build_schema_description()` 輸出查詢工具使用的純文字，包含 Entity、屬性、Mapping 關係及跨來源概念對應。 [schema_description.py:build_schema_description]

## 不變條件

- Mapping 以 YAML 中的 `entity` 為索引。預設要求目錄存在且至少有一筆 Mapping 檔案清單，缺少 `entity` 的非空定義會拋出 `ValueError`。查詢未知 Entity、Property 或 Relation 也會拋出 `ValueError`。 [mapper.py:SemanticMapper.__init__] [mapper.py:SemanticMapper._load] [mapper.py:SemanticMapper.get_entity] [mapper.py:SemanticMapper.get_property] [mapper.py:SemanticMapper.get_relation]
- 指紋排除定義及其 `metadata` 的 `id`、`project_id`、`created_at`、`updated_at`，並將定義排序後再計算 SHA-256。模型指紋的兩個組成是 Mapping 和概念對應。 [model_revision.py:definitions_fingerprint] [model_revision.py:model_fingerprint_from_mappings]

## 副作用

- 建立 Mapper 時列出並讀取指定目錄內的 Mapping YAML。 [mapper.py:SemanticMapper._load] [../services/mapping_service.py:mapping_manifest] [../services/mapping_service.py:load_mapping_file]

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_sqlite_semantic_query.py' -v`。
