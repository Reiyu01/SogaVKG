# 自動化背景程序

## 概覽

自動化 worker 以獨立程序輪詢排程和資料變更流程，與 API 使用同一個平台資料庫設定（`SOGAVKG_DATABASE_URL`，未設定時為 `PLATFORM_STATE_DB_PATH` 的 SQLite 檔）。`__init__.py` 只有套件說明。 [automation_worker.py:state]

## 介面

- 在 `backend/` 執行 `python3 -m app.workers.automation_worker`。`main()` 會安裝 `SIGINT`、`SIGTERM` 處理常式，每輪向 SQLite 取得到期流程，並於一輪處理完後等待 5 秒。 [automation_worker.py:main] [../repositories/platform_state.py:PlatformStateRepository.claim_due_automation_flows]

## 不變條件

- 流程以擁有者身分執行，舊資料可使用專案擁有者。帳號無法使用時略過，非管理員若已失去專案存取權會停用流程。 [automation_worker.py:_run]
- 排程節點觸發執行，純資料變更流程在偵測到差異時執行。每個變更節點以至多 500 筆公開語意資料建立快照，僅對非底線開頭的欄位計算內容雜湊。首次快照只建立基準，後續差異可包含刪除紀錄。 [automation_worker.py:_run] [../repositories/platform_state.py:PlatformStateRepository.replace_automation_snapshot]
- 建立執行紀錄時狀態為 `running`，依執行結果更新為 `waiting_approval`、`completed` 或 `failed`。 [automation_worker.py:_run]

## 副作用

- 匯入時載入 `backend/.env` 並開啟平台狀態資料庫。輪詢會推進 `next_run_at`，執行時會儲存快照、流程狀態與結果，並呼叫流程執行器處理動作節點。 [automation_worker.py:state] [automation_worker.py:main] [automation_worker.py:_run] [../repositories/platform_state.py:PlatformStateRepository.claim_due_automation_flows] [../services/automation_executor.py:execute_flow]

## 結構與風險

- **排程認領與執行分開提交。** SQLite 先推進整批到期流程的 `next_run_at`，worker 再逐一執行。若程序在兩步之間中止，已認領的流程可能跳過當期執行。[認領](../repositories/platform_state.py#L1564)／[輪詢](./automation_worker.py#L91)
- **資料變更快照先於動作提交。** 快照保存後若流程失敗，下一輪以新快照為基準，可能略過原差異。比較範圍為當次讀取的最多 500 筆資料。[快照與執行](./automation_worker.py#L50)

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -v`。
