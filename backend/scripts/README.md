# 舊版財產資料匯入腳本

## 概覽

這些獨立 CLI 將 UCL 財產資料整理成 Excel，再載入 `lab.db` 供示範流程讀取。請從 `backend/` 執行。 [init_database.py:DB_PATH] [import_excel.py:EXCEL_PATH] [import_excel.py:DB_PATH]

## 介面

- `python3 scripts/init_database.py` 呼叫 `init_database()`，為 `data/lab.db` 建立 `categories`、`locations`、`assets`、`borrow_records`。 [init_database.py:init_database]
- `python3 scripts/import_excel.py` 呼叫 `main()`，從 `backend/data/raw/輸出.xlsx` 讀取 `資產清單_整合` 和 `借用紀錄_整合`，回填資產、分類、地點及借用紀錄。`verify_database()` 列印匯入後的資料表和資料品質統計。 [import_excel.py:main] [import_excel.py:import_assets] [import_excel.py:import_borrow_records] [import_excel.py:verify_database]
- [財產與借用資料清洗](./clean_data/README.md) 產出匯入所需的工作表。清洗 CLI 預設輸出至 `scripts/clean_data/data/raw/cleaned_output.xlsx`，匯入腳本固定讀取 `backend/data/raw/輸出.xlsx`。 [clean_data/clean_ucl_data.py:__main__] [import_excel.py:EXCEL_PATH]

## 不變條件

- 匯入前需要先有來源工作簿與 SQLite 檔案。兩個匯入函式各自檢查必要欄位，缺少欄位時拋出 `ValueError`。類別及地點以名稱重用既有資料。 [import_excel.py:main] [import_excel.py:validate_required_columns] [import_excel.py:get_or_create_category] [import_excel.py:get_or_create_location]
- 無品名的資產列會略過。有品名的資產可以缺少編號。借用紀錄需要至少有品名、原填設備編號、借用人信箱或時間戳記其中一項。 [import_excel.py:import_assets] [import_excel.py:import_borrow_records]

## 副作用

- 初始化會建立相對於目前目錄的 `data/` 與 `lab.db`，以 `CREATE TABLE IF NOT EXISTS` 建立資料表。 [init_database.py:DB_PATH] [init_database.py:init_database]
- 匯入會啟用 SQLite 外鍵檢查，先清空四張匯入表，再重新填入資料並提交交易。提交前發生例外時回滾，驗證統計在提交後執行。 [import_excel.py:clear_imported_data] [import_excel.py:main]

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -v` 執行後端測試。
- 手動驗證請使用隔離的資料副本，以保留既有 `lab.db` 資料。核對匯入完成後的資料表筆數及借用配對狀態。 [import_excel.py:clear_imported_data] [import_excel.py:verify_database]
