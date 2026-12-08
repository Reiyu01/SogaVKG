# 後端路徑設定

## 概覽

`config.py` 集中定義後端執行期間使用的檔案路徑。

## 介面

- `BACKEND_ROOT` 和 `PROJECT_ROOT` 由模組所在位置推算。`DATA_DIR` 讀取 `SOGAVKG_DATA_DIR`，預設為 `backend/data/`。 [config.py:BACKEND_ROOT] [config.py:PROJECT_ROOT] [config.py:DATA_DIR]
- `SQLITE_DB_PATH` 是舊版流程可選的來源資料庫路徑。`PLATFORM_STATE_DB_PATH` 是平台狀態資料庫路徑，預設為 `DATA_DIR/platform_state.db`。 [config.py:SQLITE_DB_PATH] [config.py:PLATFORM_STATE_DB_PATH]
- `PLATFORM_STATE_DATABASE_URL` 是實際使用的平台資料庫：`SOGAVKG_DATABASE_URL`（PostgreSQL），未設定時為 `PLATFORM_STATE_DB_PATH` 的 SQLite URL。 [config.py:PLATFORM_STATE_DATABASE_URL]
- `database.py` 提供共用 engine 與 `PlatformConnection`：程式以 `?` 參數撰寫 SQL，連到 PostgreSQL 時自動改寫參數、把 `LIKE` 改為 `ILIKE`，數值以未定型字面值傳送，比照 SQLite 依欄位型別比較。 [database.py:PlatformConnection] [database.py:to_postgres_sql]
- `migrations.py` 在每個行程第一次開啟平台資料庫時執行 Alembic 升級，以 PostgreSQL advisory lock 或 SQLite 旁的鎖檔避免多個行程同時升級。 [migrations.py:upgrade_platform_schema]
- `MAPPING_DIR` 指向儲存庫的 `semantic/mappings/`。`PROJECT_MAPPING_ROOT` 讀取 `SOGAVKG_PROJECT_MAPPING_DIR`，預設為 `semantic/projects/`。`PROJECT_IMPORT_ROOT` 讀取 `SOGAVKG_PROJECT_IMPORT_DIR`，預設為 `DATA_DIR/project_imports/`。 [config.py:MAPPING_DIR] [config.py:PROJECT_MAPPING_ROOT] [config.py:PROJECT_IMPORT_ROOT]

## 不變條件

- 環境變數於匯入模組時讀取。未設定 `SQLITE_DB_PATH` 時值為 `None`，如需來源資料庫，由呼叫端提供。 [config.py:DATA_DIR] [config.py:SQLITE_DB_PATH]
- 預檢上傳與專案 Mapping 使用不同的路徑。上傳資料需登記為備妥資料來源，再發布對應 Mapping 供查詢使用。 [config.py:PROJECT_IMPORT_ROOT] [config.py:PROJECT_MAPPING_ROOT] [../api/builder.py:register_uploaded_source] [../api/builder.py:_publish_build]

## 副作用

- None

## 驗證

- 從 `backend/` 執行 `python -m pytest`。設定 `SOGAVKG_TEST_DATABASE_URL=postgresql+psycopg://…/sogavkg_test` 時，全部平台資料庫測試改跑 PostgreSQL（每個測試資料庫對應一個獨立 schema）。
