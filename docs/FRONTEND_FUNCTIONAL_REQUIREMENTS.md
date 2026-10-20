# SogaVKG 前端功能需求書

> 本文件整理目前前端呈現的功能與互動，作為需求盤點與驗收基準。內容以 `frontend/src` 現況為主；「限制／待補」不是已完成的保證。

## 1. 系統目的與使用角色

系統讓使用者在專案範圍內連接多個資料來源，以 Mapping YAML 將來源表格定義成語意 Entity、欄位與關係，再用圖譜探索或自然語言 AI 查詢。前端主要面向建立／維護資料模型及查詢資料的研究者或管理者。

## 2. 導覽與頁面路由

| 畫面 | Route | 功能 |
|---|---|---|
| 專案列表 | `/projects` | 建立專案、列出並進入專案。 |
| 使用教學 | `/guide` | 顯示設定步驟及可帶入 AI 檢索頁的範例問題。 |
| 專案概覽 | `/projects/:projectId` | 顯示來源、Entity、Relation、圖譜節點／關係、Mapping 版本與發布紀錄。 |
| Mapping 版本 | `/projects/:projectId/mappings` | 查看發布版本快照，將指定版本還原成草稿。 |
| 資料來源 | `/projects/:projectId/sources` | 查看來源、啟用／停用、刪除設定；目前 UI 編輯只支援 SQLite。 |
| Identity Mappings | `/projects/:projectId/identity-mappings` | 跨 Entity 設定概念等價欄位、預覽一對一鍵值、管理對應與查看異動紀錄。 |
| 資料模型 | `/projects/:projectId/build` | 逐步設定來源、選表、Entity／欄位／Mapping relation、驗證、預覽與發布。 |
| 知識圖譜 | `/projects/:projectId/graph` | 互動式資料圖譜、實例列表、節點展開與資料編輯。 |
| AI 檢索 | `/projects/:projectId/ask` | 自然語言查詢、顯示結果表格與自適應查詢過程。 |

`/ask` 與 `/build` 會導回專案列表，避免沒有 project ID 時操作。專案工作區上方有專案內導覽；左側全域導覽只有「專案列表」與「使用教學」。

## 3. 功能需求與驗收條件

### 3.1 專案列表與建立

- 使用者可輸入專案名稱建立專案，可選擇匯入既有示範 Mapping。
- 列表卡片顯示專案名稱與描述，並可進入專案工作區。
- 無專案時顯示空狀態提示；建立中需停用重複提交並呈現錯誤。
- 專案資料、Mapping、來源及查詢需綁定所選 `projectId`。
- 目前沒有編輯或刪除專案功能。

### 3.2 資料模型 Builder

Builder 為六步流程：選擇資料來源、選擇要使用的資料、命名資料類型與欄位、確認資料關係、檢查模型、發布並探索。

- 支援選取已儲存來源或設定臨時連線；可由來源 schema 讀取表格／欄位供映射。
- 支援依欄位建立 Entity、選擇主鍵、映射語意屬性及套用 Mapping 範本。
- Mapping relation 在「確認資料關係」設定，指定目標 Entity、來源 FK、目標 key 與顯示屬性；資料模型 YAML 是 AI handoff 與圖譜關係的共用定義。
- 使用者可在步驟間返回修改；Builder 草稿依專案保存在 session storage，重新載入後可恢復。使用者可主動清除草稿。
- 驗證需呈現 errors 與 warnings；有 errors 時不應允許發布。預覽顯示來源資料／品質摘要。
- 發布成功後顯示版本與狀態，並提供前往圖譜探索的路徑。
- 支援 PostgreSQL、SQLite、Google Sheets 來源的建立設定（依 Adapter／環境能力）；憑證不可在 UI 或 API 回應中明文回顯。

### 3.3 資料來源管理

- 列出當前專案所有來源，顯示來源類型、啟用狀態及可辨識設定摘要。
- 可啟用／停用來源；停用來源不可被查詢／圖譜解析使用。
- 刪除需二次確認，並明確告知只刪除平台 Profile，不刪原始資料庫。
- 目前編輯 Modal 僅有 SQLite path；PostgreSQL 與 Google Sheets Profile 若需編輯，需回 Builder 重新設定或擴充此頁。

### 3.4 Mapping 版本

- 版本列表需顯示版本號及建立時間。
- 選取版本可檢視 Mapping JSON 快照。
- 還原需二次確認，並說明會覆蓋目前草稿但不會自動發布。
- 無版本時顯示首次發布提示。

### 3.5 Identity Mapping

- 僅在至少兩個 Entity 已建立後提供新增表單。
- 選擇來源 Entity／欄位與目標 Entity／欄位，選擇正規化方式（exact、trim、trim_casefold）與顯示名稱。
- 使用者可預覽匹配數、未匹配、空值及重複鍵樣本；重複非空鍵不符合一對一規則時不得儲存。
- 可查看既有設定、移除設定及查看建立／更新／刪除事件。
- Identity Mapping 是概念層關聯，不代表逐筆資料邊或資料複製。

### 3.6 知識圖譜

- 顯示專案資料投影，可切換網路、樹狀、放射狀排版及實例列表模式。
- Entity 節點可展開一批實例；資料節點可沿 Mapping relation 展開鄰居。
- 點選 Entity 可讀取實例列表並以關鍵字搜尋；列表列可選取資料實例。
- 點選資料節點或列表列開啟側欄，顯示映射資料欄位；允許編輯欄位可修改並寫回該 Entity 的來源資料庫。
- 主鍵、Mapping relation join key、Identity Mapping join key不可編輯；更新使用 expected value 做衝突檢查並需回報錯誤。
- 切換專案內其他分頁後再返回圖譜，應恢復節點擴展狀態與 viewport（session storage）。離開圖譜頁應卸載畫布，避免背景互動元件造成切頁卡頓。
- 大型資料集需以 API limit 控制初次投影與展開筆數；錯誤需在圖譜畫布明確顯示。

### 3.7 AI 檢索

- 使用者在指定專案內輸入自然語言問題；教學頁可把示範問題帶入指定專案的查詢頁。
- AI 以自適應步驟查詢：每步提出一個 Entity／欄位／過濾條件，Executor 驗證並執行；要跨來源時只能沿 Mapping relation handoff。
- 結果區顯示表格／筆數、自然語言回答、每一步 Entity／來源／筆數、可用下一段 Mapping 關係與查詢細節 JSON。
- 若部分步驟失敗，保留最後成功結果並顯示簡短診斷及可操作建議；重複錯誤訊息應合併，避免 UI 重複洗版。
- 一般聊天可直接回答，不應強制執行資料查詢。
- 查詢不得向瀏覽器暴露 handoff 原始鍵值以外的非必要資料；UI 可呈現欄位結果但應遵循來源權限／資料治理政策。

## 4. 共通 UI 狀態與可用性要求

- 載入、空資料、成功、驗證失敗、網路錯誤及服務未設定狀態均需有明確顯示。
- 會寫入資料的操作（發布、編輯來源、刪除來源、還原版本、修改圖譜資料）需顯示處理中狀態並避免重複提交。
- API 錯誤若包含 `detail`，應轉成使用者可理解的訊息；不應只顯示無上下文的 HTTP code。
- 使用者在多專案間操作時，所有頁面請求必須包含 URL 中的專案 ID，避免未選專案或串錯專案資料。
- 長表格／JSON／節點側欄需可捲動；布局應支援不同視窗寬度，且不能以滾輪事件作為路由切換必要條件。
- 鍵盤操作、表單 label、焦點狀態與錯誤可讀性應符合基本無障礙要求（目前需另行完整驗收）。

## 5. 主要前後端串接對照

| 前端功能 | 主要 API |
|---|---|
| 專案列表／建立 | `GET, POST /builder/projects` |
| 專案概覽 | `GET /builder/projects/{id}/overview`, `GET /query/graph/projection` |
| Builder 來源與 schema | `GET, POST /builder/sources`, `POST /builder/source/schema` |
| Mapping 編輯／驗證／預覽／發布 | `GET, PUT /builder/mappings`, `POST /builder/projects/{id}/validate-mappings`, `/build-preview`, `POST /builder/build` |
| 來源管理 | `GET, PUT, DELETE /builder/sources...`, `POST /builder/sources/{id}/active` |
| Mapping 版本 | `GET /builder/projects/{id}/mapping-versions...`, `POST .../restore` |
| Identity Mapping | `/builder/entity-alignments...` |
| 圖譜 | `/query/graph...` |
| AI 檢索與歷史 | `POST /query/ask`, `GET /query/audit-events` |
| 使用教學範例 | `GET /builder/projects`, 導航至 `/projects/{id}/ask?question=...` |

## 6. 已知落差／建議後續處理

1. **來源編輯能力不對稱**：Builder API 建立支援 PostgreSQL／Google Sheets，Sources 頁編輯目前只有 SQLite。建議依來源類型提供對應編輯表單或明確標成唯讀。
2. **錯誤與載入狀態一致性**：部分頁面 fetch 未檢查 `response.ok` 或沒有 loading/error UI，需逐頁補齊。
3. **專案生命週期不足**：目前沒有修改名稱／描述、封存／刪除與刪除影響預覽。
4. **路由與資料存取安全**：目前 API 無認證授權；上線前須定義身份、專案權限及來源連線權限。
5. **規格自動化**：建議後續為 FastAPI 補齊 request／response models 與 OpenAPI examples，並以 OpenAPI 產生／驗證本文件，避免文件與程式漂移。
6. **圖譜編輯透明度**：應在 UI 顯示正在修改的來源、欄位及衝突處理；多來源寫入需明確提示資料會回寫原始系統。

## 7. 非功能需求（建議驗收基線）

- 查詢／圖譜展開應受 limit、timeout、步數與筆數上限約束。
- 來源憑證應以環境變數／安全憑證機制管理，不得寫入前端 bundle、日誌或明文設定回應。
- 對資料來源的寫入要可追溯；Mapping／Identity Mapping／圖譜資料更新需要保留適當稽核資訊。
- 主要流程需有自動化測試：專案建立、Mapping 驗證發布、跨來源 handoff、圖譜展開與樂觀鎖衝突、表單錯誤狀態。
