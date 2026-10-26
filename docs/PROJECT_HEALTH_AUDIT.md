# 知識圖譜系統檢視紀錄

檢視範圍：目前 AI 查詢、Mapping、資料圖譜、資料導入與前端程式。這是程式碼層級檢視，未連線到部署中的資料庫或正式服務。

## 已修正

### 圖譜列表搜尋忽略 `searchable`

`graph_projection.records()` 在 Mapping 沒有勾選任何搜尋欄位時，原本會退回搜尋所有欄位。這與實例搜尋使用 `searchable`／`fulltext` 欄位的規則不一致，也違反「未允許搜尋就不參與文字搜尋」的設定。現在文字搜尋只使用明確勾選的欄位；未設定時回傳空結果。未帶關鍵字的列表仍可正常瀏覽。

## 待處理功能

### 整理資料集的同步與版本切換

資料導入確認會新增獨立整理資料集。穩定識別欄位可重現相同 `platform_id`，但目前沒有 upsert、刪除列對帳或將新版本設為目前版本的流程。固定快照也不會跨版本配對。詳見 [資料導入教學](../frontend/public/docs/DATA_IMPORT_TUTORIAL.md) 與 [TODO](../TODO.md)。

### Identity Mapping 查詢擴展未接到自適應流程

`/query/ask` 與外部 API request model 接受 `expand_identity_mappings`，但 `NLQueryGraph.run()` 目前沒有使用該參數。Identity Mapping 的資料仍可在圖譜中呈現，AI 查詢不會因此自動擴展到另一個同概念 Entity。這是現有功能缺口，不是 UI 顯示問題。

### 大型資料表的列表讀取缺少分頁與來源端過濾

`GraphProjectionService.records()` 對列表先呼叫 `read_rows()` 讀取整張表，再於 Python 過濾與截斷；共用 `SourceAdapter.search_rows()` 也使用相同的全量讀取方式。資料量大時可能增加回應時間與記憶體用量。建議加入來源端 keyword/filter、limit、cursor 或 offset 能力，再讓 SQLite／PostgreSQL 使用 SQL 下推。

### 關係候選尚未直接轉成已驗證 Mapping

資料導入頁顯示欄位匹配統計，但候選仍需在建置頁人工建立關係。複合鍵、重複目標鍵、未匹配列與平台生成 ID 之間尚無完整 crosswalk／關係轉換流程。現階段不應把候選匹配當成已建立關係。

### `searchable` 尚未套用到 AI 查詢的過濾白名單

圖譜實例搜尋與實例列表目前已共用 Mapping 的 `searchable`／`fulltext` 欄位限制；本次也修正了列表搜尋在沒有勾選欄位時退回搜尋全部欄位的問題。不過 `SemanticQueryPlanner.validate()` 仍允許 AI 對任何 Mapping property 提出 filter，未檢查 `searchable: false`。此外，建置新 Mapping 時尚未預設所有欄位 `searchable: true`。這項工作仍在 TODO，需同時調整舊 Mapping 的預設、建置時保存值與 AI filter 驗證，否則直接啟用白名單會令既有專案的查詢突然失效。

## 舊程式碼與相容性

### 舊圖譜元件

舊版 `ProjectedGraph.jsx` 已移至 `legacy/frontend/src/ProjectedGraph.jsx.txt` 並在封存索引記錄用途。現行專案圖譜使用 `frontend/src/LazyProjectedGraph.jsx`。舊元件對應的 `/query/graph/projection` API 仍保留；移除前需確認沒有外部 API 使用者依賴此端點。

### 舊單步語意查詢服務方法

`backend/app/services/sqlite_semantic_query.py` 保留 `SemanticQueryService.execute()` 與 `execute_with_identity_mappings()`。目前自然語言查詢入口只走自適應步驟執行；上述方法仍被多個單元測試使用，也保留給內部相容呼叫。它們不是目前 LLM 的靜態計畫入口。若要移除，需先決定是否同步淘汰相應測試與內部 API。

### Mapping Relation Rule 遷移程式

`mapping_relations.py` 仍保留舊資料列遷移，Builder 與 Query 載入 Mapping 時會將舊規則轉進 Mapping YAML，並清理已被 YAML 表示的舊規則。這是向下相容的資料遷移，不是目前新增關係的第二套編輯介面。

## 靜態檢查結果

- `npm run build` 成功。
- `npm run lint` 成功，但仍有 React lint warnings，集中在 effect 中同步更新 state、`auth.jsx` 的 component/non-component 混合匯出，以及一般聊天頁在非安全連線下產生訊息 ID 的 fallback。未使用參數已清理。這些警告沒有令建置失敗；應逐頁確認後再整理，避免為消除警告改變路由與草稿恢復行為。
- 本次修改涉及的 Python 檔案通過 `py_compile`。
- 尚未執行整合測試，也未以大型資料集做效能測量。
