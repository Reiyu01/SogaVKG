# 本體資料自動化 Flow 設計

## 產品目標

讓使用者用節點設定「何時檢查哪些資料、符合什麼條件、要產生什麼提醒」。畫布沿用 n8n 易理解的連線方式；資料節點直接引用專案 Mapping 的 Entity、欄位與 Relation，不另建一套本體定義。

文件處理流程與本功能分開：文件流程負責解析文件、抽取候選資料及人工審核；自動化 Flow 負責監控已建置的結構化資料並執行提醒。

## 節點與連線

| 節點類型 | 設定 | 輸出 |
|---|---|---|
| 手動觸發 | 測試或立即執行 | 執行上下文 |
| 排程觸發 | 輪詢分鐘數 | 執行上下文；需啟動 Worker |
| 資料異動觸發 | Mapping Entity、輪詢分鐘數 | 新增／修改／刪除記錄；首次只建立快照 |
| 本體資料 | Mapping Entity、筆數上限 | 有型別的記錄集合 |
| 關係展開 | 起始 Entity、Mapping Relation | 關聯記錄集合，含來源記錄識別值 |
| 篩選／條件分流 | 欄位、運算子、比較值 | 篩選結果或 true／false 兩條分支 |
| 合併 | 多個上游資料集合 | 去重後的記錄集合 |
| 建立站內提醒 | 標題與內容範本 | 建立／略過的提醒結果 |
| Gmail 寄信 | 已連結 Google 帳號、收件人、主旨與內文 | Gmail message ID 與寄送狀態 |
| Google Sheets 讀取 | Spreadsheet ID、有限範圍 | 表頭對應的記錄集合 |
| Google Calendar 建立事件 | 行事曆、標題、時間 | 建立的事件 ID 與連結 |
| Webhook | Bearer Token 或允許網域的 HTTPS URL | 請求狀態 |
| 人工確認 | 確認說明 | 等待核准；核准後從此節點續跑，拒絕則停止 |
| 延遲 | 0–30 秒 | 延遲後的資料集合 |

條件節點的兩條分支只能接收符合條件的記錄集合；動作節點可引用上游記錄欄位。Google API 以明確用途的 Connector 節點提供；Webhook Action 必須使用管理者核准的公開 HTTPS 網域，不開放任意 HTTP Request 或使用者輸入程式碼。

## 範例：設備維護告警

```text
手動測試／每日排程
  → 設備
  → 沿「有維護工單」Relation 讀取工單
  → 條件：工單狀態 = 未結案 AND 優先級 = 高
      ├─ true  → 建立站內提醒（設備負責人、工單編號、設備名稱）
      └─ false → 結束
```

提醒去重鍵可用 `ticket_no` 加規則 ID，使每日執行不會對同一張未變更工單重複建立提醒。後續可選擇在工單狀態解除時將提醒標記為已解除。

## 執行規則

- LLM 可將自然語言需求轉成未啟用的 Flow 草稿；使用者確認 Entity、Relation、條件與動作後才能保存或啟用。
- Flow 執行器只執行驗證過的節點 JSON，不執行 LLM 產生的程式碼或 SQL。
- 保存前驗證專案 Mapping、搜尋欄位權限、Relation 方向、欄位型別、分支可達性、循環、節點數與筆數上限。
- 以拓樸排序執行 DAG；為每次執行保存 Flow 版本、觸發來源、每節點筆數／耗時／錯誤，以及產生或略過的提醒數。
- 每個資料節點有列數上限與 timeout；執行失敗需能從執行紀錄看出節點和原因。
- 排程工作由獨立 worker 執行並使用資料庫 lease／唯一執行鍵避免多個 API worker 重複執行。不要在 FastAPI request 或 startup 中啟動不受管理的無限排程迴圈。
- 初期先提供平台內站內提醒，再加入 Gmail 寄信 Connector。Gmail 必須使用 Google OAuth 使用者授權與最小 `gmail.send` scope；Google Sheets 的 Service Account JSON 不可直接當作 Gmail 使用者授權。
- OAuth Client ID／Secret 由部署環境管理；使用者的 refresh token 必須加密後保存，不得存入 Flow JSON、日誌或前端儲存空間。需提供授權、狀態檢查、解除連結與管理者撤銷。
- Gmail 節點目前沒有 dry-run。手動執行會實際寄信；啟用排程／資料異動 Flow 前也會提醒可能執行外部動作。Gmail、Calendar、Webhook 動作每次執行最多 20 筆，失敗不會自動重試。
- Google Chat、Webhook 與自動修改來源資料另行設計權限、秘密管理、重試與稽核。

## 建議開發階段

1. **Flow 編輯器與執行器**：已提供 Mapping 參照、分流、驗證、手動執行及節點摘要。
2. **持久執行與站內提醒**：已保存執行紀錄、提醒、去重鍵、已讀狀態與資料來源識別。
3. **排程與異動監控**：已提供獨立 worker、排程輪詢、資料變更快照、停用與多 worker 原子 claim；尚未提供失敗重試、lease 超時回收或 Flow 版本回溯。
4. **Google API Connector**：已加入 Gmail 寄信、Sheets 讀取與 Calendar 建立事件，需 Google OAuth，refresh token 以 Fernet 加密。
5. **其他動作**：已支援帶 Bearer Token 的 Webhook Trigger、僅限允許網域的 HTTPS Webhook Action，以及人工核准／續跑。

## 目前實作狀態

- 已有左側全域 Flow 入口，使用者選擇可存取的專案後進入滿版編輯器；新 Flow 使用空白畫布，可右鍵新增節點、透過分類節點庫搜尋或拖放。
- 節點分類包含觸發條件、圖譜資料、流程控制、Google API 與動作；節點引用 Mapping Entity key、Relation key 與 Property，畫面顯示 label。
- Flow DAG 儲存在平台狀態資料庫；後端核對所選 Entity、Relation 及部分欄位是否屬於目前專案的 Mapping。儲存、驗證、執行與啟用都需要目前登入者具備專案存取權。
- 手動執行會實際讀取資料並執行已設定動作；Gmail、Calendar、Webhook 不是預覽模式。每個資料節點輸出最多 500 筆，來源讀取最多 5000 筆。
- 節點有 Mapping／Relation／欄位檢查、條件分流出口與循環檢查。Flow 定義目前只有單一可編輯版本，尚無版本回復。
- Schedule 與 Data Change 需另啟動 worker：在 `backend/` 使用 `venv/bin/python -m app.workers.automation_worker`。資料異動監控每次最多觀察 500 筆；第一次執行只建立快照基準，後續偵測新增、修改與刪除。
- Google OAuth 需在 `.env` 設定 `GOOGLE_OAUTH_CLIENT_ID`、`GOOGLE_OAUTH_CLIENT_SECRET`、固定 callback URI `GOOGLE_OAUTH_REDIRECT_URI` 和 `SOGAVKG_TOKEN_ENCRYPTION_KEY`。Google OAuth Client 需加入與環境相符的 callback URL；不可在正式環境使用 localhost。
- Webhook Action 只接受 HTTPS 443、公開 IP，且 hostname 必須列在 `SOGAVKG_WEBHOOK_ALLOWED_HOSTS`；不接受 redirect。
- 執行失敗會保留錯誤與節點摘要，但目前沒有自動重試。Gmail 等外部動作尚未提供執行前 dry-run，按「執行」或啟用排程代表同意執行這些動作。

## 儲存概念

- Flow 定義以 JSON DAG 儲存，節點以穩定 ID 連接；`entity`、`relation_id`、`property` 皆引用 Mapping 名稱，不保存來源密碼。執行紀錄保存節點摘要與最多 50 筆輸出預覽，不是版本化快照。
- 站內提醒保存顯示內容與來源 Entity／記錄 ID，避免只保存一段不可追溯的 AI 文字。
- Flow 移除不應刪除來源資料或 Mapping；刪除提醒需遵守專案權限與資料保留政策。
