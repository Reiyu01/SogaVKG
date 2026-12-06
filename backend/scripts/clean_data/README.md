# UCL 財產與借用資料清洗

## 概覽

`clean_ucl_data.py` 將財產清單與借用單整合成供試算表檢查或舊版 SQLite 匯入使用的工作簿。 [clean_ucl_data.py:export_regularized] [../import_excel.py:import_assets] [../import_excel.py:import_borrow_records]

## 介面

- 從 `backend/` 執行 `python3 scripts/clean_data/clean_ucl_data.py 財產清單.xlsx 財產借用單.xlsx [輸出檔名或絕對路徑]`，將前兩個參數換成實際檔案路徑。目錄內附有 `財產清單.xlsx` 和 `財產借用單.xlsx`。 [clean_ucl_data.py:__main__]
- `load_assets()` 讀取 `A`、`B`、`學校財產` 三個分頁，`load_borrows()` 讀取 `表單回應 1`。`normalize_id_key()` 產生比對鍵，`match_borrows()` 將結果標為 `matched`、`pending_review` 或 `unlisted`。 [clean_ucl_data.py:load_assets] [clean_ucl_data.py:load_borrows] [clean_ucl_data.py:normalize_id_key] [clean_ucl_data.py:match_borrows]
- `export_regularized()` 產出 `摘要`、`資產清單_整合`、`借用紀錄_整合`、`待核對清單`、`未列管清單`。 [clean_ucl_data.py:export_regularized]

## 不變條件

- 比對鍵移除空白和連字號並轉成大寫，輸出保留原填借用編號。資產重複編號保留各列與警示。借用優先比對編號，帶逗號的編號可拆開比對。無可用編號時，再以去除首尾空白並轉成小寫後的品名比對。 [clean_ucl_data.py:normalize_id_key] [clean_ucl_data.py:load_assets] [clean_ucl_data.py:match_borrows] [clean_ucl_data.py:export_regularized]
- 空白歸還日期代表仍在借出。空白借用數量補 1，並設定數量推測旗標。 [clean_ucl_data.py:load_borrows]

## 副作用

- 命令建立 `backend/scripts/clean_data/data/raw/`，未指定輸出時寫入其中的 `cleaned_output.xlsx`。相對輸出檔名以該目錄為基準，絕對路徑直接作為輸出位置。輸出另經格式化並儲存，命令列顯示輸出路徑及配對狀態統計。 [clean_ucl_data.py:__main__] [clean_ucl_data.py:export_regularized] [clean_ucl_data.py:_apply_formatting]

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -v` 執行後端測試。
- 手動驗證腳本時，使用獨立的輸出路徑，確認摘要、資產和借用分頁可讀，並核對摘要中的配對狀態筆數。 [clean_ucl_data.py:export_regularized]
