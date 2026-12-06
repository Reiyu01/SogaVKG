# 後端路徑設定

## 概覽

`config.py` 集中定義後端執行期間使用的檔案路徑。

## 介面

- `BACKEND_ROOT` 和 `PROJECT_ROOT` 由模組所在位置推算。`DATA_DIR` 讀取 `SOGAVKG_DATA_DIR`，預設為 `backend/data/`。 [config.py:BACKEND_ROOT] [config.py:PROJECT_ROOT] [config.py:DATA_DIR]
- `SQLITE_DB_PATH` 是舊版流程可選的來源資料庫路徑。`PLATFORM_STATE_DB_PATH` 是平台狀態資料庫路徑，預設為 `DATA_DIR/platform_state.db`。 [config.py:SQLITE_DB_PATH] [config.py:PLATFORM_STATE_DB_PATH]
- `MAPPING_DIR` 指向儲存庫的 `semantic/mappings/`。`PROJECT_MAPPING_ROOT` 讀取 `SOGAVKG_PROJECT_MAPPING_DIR`，預設為 `semantic/projects/`。`PROJECT_IMPORT_ROOT` 讀取 `SOGAVKG_PROJECT_IMPORT_DIR`，預設為 `DATA_DIR/project_imports/`。 [config.py:MAPPING_DIR] [config.py:PROJECT_MAPPING_ROOT] [config.py:PROJECT_IMPORT_ROOT]

## 不變條件

- 環境變數於匯入模組時讀取。未設定 `SQLITE_DB_PATH` 時值為 `None`，如需來源資料庫，由呼叫端提供。 [config.py:DATA_DIR] [config.py:SQLITE_DB_PATH]
- 預檢上傳與專案 Mapping 使用不同的路徑。上傳資料需登記為備妥資料來源，再發布對應 Mapping 供查詢使用。 [config.py:PROJECT_IMPORT_ROOT] [config.py:PROJECT_MAPPING_ROOT] [../api/builder.py:register_uploaded_source] [../api/builder.py:_publish_build]

## 副作用

- None

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -v`。
