# 資料來源 Adapter

## 概覽

Builder、圖譜投影與語意查詢透過 `SourceAdapter` 使用資料來源。各實作提供一致的表、欄、列介面，並依來源能力選擇查詢下推、分頁或記憶體篩選。 [source_adapter.py:SourceAdapter] [source_adapter.py:create_source_adapter]

## 介面

| 模組 | 介面 |
| --- | --- |
| `source_adapter.py` | `SourceAdapter` 提供 `inspect_schema()`、`table_columns()`、`read_rows()`、`iter_rows()`、`values()`、`find_rows()`、`duplicate_keys()`，以及 `fetch_rows()`、`query_rows()`、搜尋、計數、分組和選用的 `update_row()`。`create_source_adapter()` 受理 `sqlite`、`postgresql`、`google_sheets`、`http_json`、`uploaded_file`、`prepared_dataset`。 [source_adapter.py:SourceAdapter] [source_adapter.py:create_source_adapter] |
| `source_adapter.py` | `SQLiteSourceAdapter` 探勘來源表、主鍵、外鍵和樣本，支援分批讀取和更新。`PreparedDatasetAdapter` 提供已備妥資料集的 SQLite 讀取。`TransformingSourceAdapter` 套用來源欄位清理規則。 [source_adapter.py:SQLiteSourceAdapter] [source_adapter.py:PreparedDatasetAdapter] [source_adapter.py:TransformingSourceAdapter] |
| `postgres_source_adapter.py` | `PostgreSQLSourceAdapter` 探勘 `public` schema 的資料表與鍵資訊，提供游標分批讀取、來源端查詢、分組及列更新。`count_table_rows()` 可另行取得完整表筆數。 [postgres_source_adapter.py:PostgreSQLSourceAdapter] [postgres_source_adapter.py:PostgreSQLSourceAdapter.count_table_rows] |
| `google_sheets_source_adapter.py` | `GoogleSheetsSourceAdapter` 將工作表視為資料表，讀取欄首、樣本、查詢欄位範圍及單欄值。`table_column_order()` 保留原始欄序，`last_query_metrics` 記錄最近操作的列數、讀取量或快取命中。 [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter.table_column_order] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter.column_values] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter.query_rows] |
| `http_json_source_adapter.py` | `validate_http_json_config()` 正規化來源及虛擬資料表描述。`HttpJsonSourceAdapter` 讀取資源、從樣本推導欄位並執行篩選、排序、分頁及查找，`HttpJsonHTTPStatusError` 表示上游 HTTP 狀態錯誤。 [http_json_source_adapter.py:validate_http_json_config] [http_json_source_adapter.py:HttpJsonSourceAdapter] [http_json_source_adapter.py:HttpJsonHTTPStatusError] |
| `sqlalchemy_core.py` | `sqlite_engine()`、`postgres_engine()` 提供共享 Engine，`resolve_postgres_host()` 驗證資料庫位址。`query_rows()`、`count_rows()`、`group_value_counts()` 以反射的資料表執行查詢或彙總。 [sqlalchemy_core.py:sqlite_engine] [sqlalchemy_core.py:postgres_engine] [sqlalchemy_core.py:resolve_postgres_host] [sqlalchemy_core.py:query_rows] [sqlalchemy_core.py:count_rows] [sqlalchemy_core.py:group_value_counts] |

## 不變條件

- 共用的聯邦查詢擷取介面預設上限為 500 筆，接受 1 至 5,000 筆。SQLite、PostgreSQL 與 HTTP JSON 的分批讀取接受 1 至 10,000 的批次大小。SQL 查詢依實際存在的欄位建立投影及條件。 [source_adapter.py:SourceAdapter.fetch_rows] [source_adapter.py:SQLiteSourceAdapter.iter_rows] [postgres_source_adapter.py:PostgreSQLSourceAdapter.iter_rows] [http_json_source_adapter.py:HttpJsonSourceAdapter.iter_rows] [sqlalchemy_core.py:query_rows]
- SQLite 和 PostgreSQL 的 `update_row()` 支援 `expected` 舊值條件，查無符合資料時拋出 `LookupError`。Google Sheets、HTTP JSON 與備妥資料集採唯讀介面。 [source_adapter.py:SQLiteSourceAdapter.update_row] [postgres_source_adapter.py:PostgreSQLSourceAdapter.update_row] [source_adapter.py:SourceAdapter.update_row] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter] [http_json_source_adapter.py:HttpJsonSourceAdapter] [source_adapter.py:PreparedDatasetAdapter.update_row]
- 欄位清理支援 `trim_whitespace` 與 `blank_to_null`。受轉換影響的篩選與排序會先套用清理規則再評估。Factory 讀取專案上傳或備妥資料集時會核對中繼資料中的專案歸屬。 [source_adapter.py:TransformingSourceAdapter._transform] [source_adapter.py:TransformingSourceAdapter.query_rows] [source_adapter.py:create_source_adapter]
- Google Sheets 的第一列用作欄名，欄名須完整且唯一，可省略尾端空白欄。HTTP JSON 資源限定設定主機的公開 HTTPS，分頁與資料讀取具備頁數、筆數、容量及時間限制。PostgreSQL 非公用位址依部署設定的 CIDR 清單核准。 [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter._load_headers] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter._parse_excel] [http_json_source_adapter.py:HttpJsonSourceAdapter._get_json] [http_json_source_adapter.py:HttpJsonSourceAdapter._iter_records] [sqlalchemy_core.py:resolve_postgres_host]

## 副作用

- SQLite 讀寫本機來源檔案。PostgreSQL 建立資料庫連線。Google Sheets 讀取 Sheets API，Drive 中的 Excel 檔案會透過 Drive API 下載並以 `openpyxl` 解析。HTTP JSON 向設定主機發出 GET。 [source_adapter.py:SQLiteSourceAdapter._connection] [postgres_source_adapter.py:PostgreSQLSourceAdapter._connection] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter._open_spreadsheet] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter._download_excel] [http_json_source_adapter.py:HttpJsonSourceAdapter._get_json]
- SQLAlchemy 在每個程序內保留有容量上限的 Engine cache，移除項目時呼叫 `dispose()`。Google Sheets 依試算表及憑證維護短期欄首或資料快照。 [sqlalchemy_core.py:_cached_engine] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter._cache_key] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter._store_snapshot] [google_sheets_source_adapter.py:GoogleSheetsSourceAdapter._read_projected_rows]

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*source_adapter*.py' -v`。
