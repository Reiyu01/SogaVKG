# 頁面與專案工作區

## Overview

頁面元件負責專案與成員管理、模型與來源設定、圖譜與 AI 查詢的入口、資料導入、文件流程及自動化。全域頁面可由網址或目前選擇決定專案，專案子頁面使用路由中的 `projectId`。

## Interface

| 模組 | 入口與職責 |
| --- | --- |
| 帳號 | `LoginPage` 登入或註冊並承接邀請。`AdminPage` 管理帳號角色、啟用狀態、密碼及專案擁有者。 `[AccountPages.jsx:LoginPage]` `[AccountPages.jsx:AdminPage]` |
| 專案列表 | `ProjectsPage` 列出、建立與刪除專案，管理使用者及團隊分享。 `[ProjectsPage.jsx:ProjectsPage]` |
| 團隊 | `TeamsPage` 建立團隊、寄送或撤銷邀請、接受邀請，並管理成員及團隊。 `[TeamsPage.jsx:TeamsPage]` |
| 工作區 | `ProjectWorkspace` 在同一列提供專案切換、版本與標籤頁，以 `WorkspaceContext` 讓子頁使用精簡頁首，並提供子路由 Context，並在 `graph` 子路徑延遲掛載圖譜。`ProjectOverviewPage` 使用 Context 顯示專案統計、設定進度與近期版本。 `[ProjectWorkspace.jsx:ProjectWorkspace]` `[ProjectOverviewPage.jsx:ProjectOverviewPage]` |
| 路由包裝元件 | `ProjectAskPage` 將路由的 `projectId` 交給 `AskPage`。`ProjectBuildPage` 與 `ProjectGraphPage` 也匯出同型的包裝元件，目前路由分別透過 `ModelWorkspace` 與 `ProjectWorkspace` 掛載對應實作。 `[ProjectAskPage.jsx:ProjectAskPage]` `[ProjectBuildPage.jsx:ProjectBuildPage]` `[ProjectGraphPage.jsx:ProjectGraphPage]` `[../App.jsx:RoutedApp]` |
| 資料來源 | `SourcesPage` 列出來源及其 Mapping 綁定，提供變更設定、連線檢查、啟停與移除。 `[SourcesPage.jsx:SourcesPage]` |
| 模型工作區 | `ModelWorkspace` 依 `tab` 掛載資料類型、關係、概念對齊、檢查與發布、版本、YAML 或建置流程。`MappingYamlPage` 編輯整個專案或 `entity` 指定的資料類型，檢查來源與差異後一次儲存並發布。子分頁與「新增／連接資料」按鈕同列；`tab=configure` 進入專注模式，以「返回資料模型」連結與步驟條取代子分頁。`ModelRedirect` 將舊入口導至指定的模型標籤頁。 `[ModelWorkspace.jsx:ModelWorkspace]` `[ModelWorkspace.jsx:ModelRedirect]` |
| 建置流程 | `BuildPage({ projectId, initialSourceId })` 可從指定來源或瀏覽器草稿開始，讀取來源 Schema、套用範本、配置欄位及關係，並送出建置。`BuildPage` 保留所有狀態與處理函式；六個步驟的畫面位於 `build/BuildSteps.jsx`（`SourceStep`、`TableSelectionStep`、`EntityFieldsStep`、`RelationsStep`、`ReviewStep`、`PublishStep`），以 props 接收需要的狀態。純函式在 `build/buildModel.js`，共用小元件在 `build/BuildParts.jsx`。 `[BuildPage.jsx:BuildPage]` `[BuildPage.jsx:loadSchema]` `[BuildPage.jsx:applyMappingTemplate]` `[BuildPage.jsx:startBuild]` |
| 概念對齊 | `IdentityMappingsPage` 選擇兩個不同 Entity 及比對欄位，預覽一對一比對，儲存或移除對齊設定並顯示稽核事件。 `[IdentityMappingsPage.jsx:IdentityMappingsPage]` `[IdentityMappingsPage.jsx:previewAlignment]` |
| 版本 | `MappingVersionsPage` 載入特定快照，預覽與現行 Mapping 的差異，以及概念對齊的筆數變化，並提供還原。 `[MappingVersionsPage.jsx:MappingVersionsPage]` `[../modelInsights.js:modelDiff]` `[MappingVersionsPage.jsx:restore]` |
| 分頁與搜尋 | `ProjectListSearch({ list, label })` 與 `ProjectListPagination({ list })` 顯示 `useProjectList` 的搜尋及分頁介面。 `[ProjectListPagination.jsx:ProjectListSearch]` `[ProjectListPagination.jsx:ProjectListPagination]` `[../api.js:useProjectList]` |
| AI 查詢 | `AskPage({ projectId })` 接受 `question` 網址參數，讀取模型產生建議問題，處理 SSE 工具進度及查詢結果，並提供停止等待與清除對話。 `[AskPage.jsx:AskPage]` `[AskPage.jsx:submit]` `[AskPage.jsx:Answer]` |
| 資料導入 | `DataImportPage` 允許上傳資料或讀取既有來源，以專案或通用資源區作為匯入目標，執行批次預檢、確認主鍵及關係，並銜接建置或資源庫。 `[DataImportPage.jsx:DataImportPage]` `[DataImportPage.jsx:analyze]` `[DataImportPage.jsx:continueBatchToMapping]` `[DataImportPage.jsx:saveBatchToWorkspace]` |
| 資源庫 | `ResourceLibraryPage` 依來源專案、可見專案或通用資源為 Mapping 分組，每組依 Entity 去重並提供搜尋。 `[ResourceLibraryPage.jsx:ResourceLibraryPage]` |
| API 整合 | `ProjectApiKeysPage` 以 `project_id` 選擇可管理專案，建立或撤銷該專案的 API Key，並顯示查詢及自動建置 API 用法。 `[ProjectApiKeysPage.jsx:ProjectApiKeysPage]` `[ProjectApiKeysPage.jsx:createKey]` `[ProjectApiKeysPage.jsx:revoke]` |
| 文件流程 | `DocumentPipelinesPage` 編輯文件擷取流程，執行文件抽取、檢視執行紀錄、儲存人工決定並發布審核後的資料。 `[DocumentPipelinesPage.jsx:DocumentPipelinesPage]` `[DocumentPipelinesPage.jsx:PipelineRunHistory]` |
| 自動化 | `AutomationFlowsPage` 以 React Flow 管理節點及連線，驗證和儲存定義，並提供手動執行、啟停、審批、Google 授權及 Webhook 設定。 `[AutomationFlowsPage.jsx:AutomationFlowsPage]` `[AutomationFlowsPage.jsx:FlowNode]` |
| 通知 | `NotificationsPage` 依專案、功能及是否已讀篩選平台通知，可標示已讀並前往通知對應頁面。 `[NotificationsPage.jsx:NotificationsPage]` |
| 使用教學 | `UserGuidePage` 組織學習流程與站內文件入口。`DocumentationPage` 依 `docId` 對照固定文件清單，載入及渲染教學和章節目錄。 `[UserGuidePage.jsx:UserGuidePage]` `[DocumentationPage.jsx:DocumentationPage]` `[DocumentationPage.jsx:documents]` `[DocumentationPage.jsx:Markdown]` |

## Invariants

- 以專案 ID 作為專案內容的 React key，切換專案時重新掛載子頁。讀取 `can_edit` 決定是否顯示編輯標籤。模型標籤透過 `tab` 查詢參數切換。 `[ProjectWorkspace.jsx:ProjectWorkspace]` `[ModelWorkspace.jsx:ModelWorkspace]`
- AI 查詢每次接受一個進行中的請求，使用專案的最近六輪建立對話上下文。以 `complete` SSE 事件中的 `response` 作為本輪結果，最多保留十二輪完成的對話。 `[AskPage.jsx:turnsToHistory]` `[AskPage.jsx:readTurns]` `[AskPage.jsx:submit]`
- 資料導入先取得同意才發動有樣本的批次分析。專案批次送入建置前，各結果需通過主鍵驗證。重新預檢會清除從舊結果確認的關係。批次草稿以 `sourceId::sourceTable` 為選取鍵，與建置中的 Mapping 鍵一致。 `[DataImportPage.jsx:analyze]` `[DataImportPage.jsx:verifyUpdatedSource]` `[DataImportPage.jsx:continueBatchToMapping]` `[BuildPage.jsx:mappingKey]` `[BuildPage.jsx:restoredSelectionKeys]`
- 建置送出前檢查已選資料表、唯一 Entity 代號及關係必要欄位。範本按資料表名及欄位候選匹配，重新讀取已儲存來源時會比對來源 ID 和資料表來帶入既有語意。 `[BuildPage.jsx:startBuild]` `[BuildPage.jsx:applyEntityTemplate]` `[BuildPage.jsx:applyMappingTemplate]` `[BuildPage.jsx:loadSchema]`
- 模型的發布標籤需要啟用來源，且發布按鈕等待驗證通過。受影響範圍依本頁追蹤的 Entity 異動決定。 `[ModelWorkspace.jsx:buildRequest]` `[ModelWorkspace.jsx:ModelWorkspace]`
- 文件流程執行需有已儲存的流程及選取的文件，每份文件上限為 8 MiB，會先產生候選記錄供審核。自動化執行使用已儲存的 Flow，包含 Google Gmail、日曆或 Webhook 外部動作時，手動執行或啟用前會要求確認。 `[DocumentPipelinesPage.jsx:runPipeline]` `[DocumentPipelinesPage.jsx:saveReview]` `[AutomationFlowsPage.jsx:runFlow]` `[AutomationFlowsPage.jsx:toggleFlowEnabled]`

## Side Effects

- 帳號、專案與團隊介面呼叫 `/auth`、`/builder/projects`、`/teams` 和 `/collaboration` 更新狀態。API 整合頁建立與撤銷專案 API Key，新 Key 可複製至剪貼簿。 `[AccountPages.jsx:submit]` `[AccountPages.jsx:AdminPage]` `[ProjectsPage.jsx:ProjectsPage]` `[TeamsPage.jsx:TeamsPage]` `[ProjectApiKeysPage.jsx:createKey]` `[ProjectApiKeysPage.jsx:copyKey]`
- 來源、模型及對齊操作會寫入對應 `/builder` 端點。部分操作呼叫共用失效函式清理快照並通知專案工作區。建置先儲存 Mapping，再驗證及預覽，確認後請求建置並輪詢作業。成功後可把專案模型保存至資源庫。 `[SourcesPage.jsx:mutate]` `[ModelWorkspace.jsx:saveMapping]` `[IdentityMappingsPage.jsx:save]` `[MappingVersionsPage.jsx:restore]` `[BuildPage.jsx:startBuild]` `[BuildPage.jsx:BuildPage]` `[BuildPage.jsx:savePublishedResource]`
- 資料導入向專案或資源庫送出檔案、來源設定與預檢請求。前往建置會寫入 `sessionStorage` 草稿，前往資源庫會送出建立資源的請求。建置續存草稿時只擷取指定設定欄位，不儲存表單的資料庫密碼、服務帳戶 JSON 或 API 憑證欄位。 `[DataImportPage.jsx:uploadFile]` `[DataImportPage.jsx:saveImportSource]` `[DataImportPage.jsx:continueBatchToMapping]` `[DataImportPage.jsx:saveBatchToWorkspace]` `[BuildPage.jsx:BuildPage]`
- AI 查詢透過 `POST /query/ask/stream` 傳送問題、專案 ID 及上下文，並將精簡後的結果寫入專案的分頁儲存空間。`AbortController` 可結束瀏覽器等待。 `[AskPage.jsx:submit]` `[AskPage.jsx:compactResponse]` `[AskPage.jsx:memoryKey]`
- 文件流程向後端傳送 Base64 文件內容與審核記錄，發布後送出 `project-updated`。自動化可觸發後端執行與審批、導向 Google OAuth、取得 Webhook 設定，並通知側欄刷新通知。 `[DocumentPipelinesPage.jsx:runPipeline]` `[DocumentPipelinesPage.jsx:publish]` `[AutomationFlowsPage.jsx:runFlow]` `[AutomationFlowsPage.jsx:decideApproval]` `[AutomationFlowsPage.jsx:connectGoogle]` `[AutomationFlowsPage.jsx:revealWebhookToken]`
- 通知頁送出單筆或批次標示已讀，並送出 `sogavkg-notifications-updated`。教學頁以 `fetch` 讀取站內 Markdown。 `[NotificationsPage.jsx:readAndOpen]` `[NotificationsPage.jsx:markAllRead]` `[DocumentationPage.jsx:DocumentationPage]`

## 架構觀察

### 資料模型發布

- **高影響｜建置確認前已修改現行 Mapping。** 建置畫面先以 `PUT /builder/mappings` 寫入現行模型，再驗證、預覽及詢問是否繼續。後端已寫入 Mapping 並排程 Schema 索引更新。若驗證或預覽失敗，或使用者在確認時取消，現行模型仍保留變更，圖譜快照的清除則要等到建置請求成功。 [送出 Mapping](./BuildPage.jsx#L918) · [驗證與預覽](./BuildPage.jsx#L928) · [建置確認](./BuildPage.jsx#L947) · [清除快照](./BuildPage.jsx#L981) · [後端寫入](../../../backend/app/api/builder.py#L2482)
- **低影響｜建置註解與 API 合併行為不同。** 建置註解提到會以選取的資料表取代舊草稿。請求只傳 `project_id` 與 `mappings`，而後端僅在提供 `replace_source_id` 時清除該來源的既有項目，因此取消選取的舊 Mapping 仍可能保留。 [建置註解](./BuildPage.jsx#L881) · [請求內容](./BuildPage.jsx#L918) · [後端合併](../../../backend/app/api/builder.py#L2499)

### 專案選擇與非同步結果

- **中等影響｜API Key 的畫面狀態可跨專案切換。** 建立請求進行中仍可切換專案。切換時雖會清除畫面上的 Key，上一個專案較晚完成的回應仍會寫入同一個 `revealedKey` 狀態，可能讓操作者把只顯示一次的 Key 配到錯誤的專案整合。 [建立請求與回應](./ProjectApiKeysPage.jsx#L28) · [專案切換](./ProjectApiKeysPage.jsx#L64)

## Verification

在 `frontend/` 執行 `npm run lint`、`npm run build` 與 `node --test tests/*.test.js`。單元測試涵蓋模型建議問題與版本差異。
