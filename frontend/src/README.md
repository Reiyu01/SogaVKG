# 前端應用程式

## Overview

這層負責登入狀態、全站路由、HTTP 請求、共用畫面狀態與圖譜畫布。路由根據目前使用者與專案掛載工作區。頁面模組負責管理操作，圖譜按需讀取模型、實例與鄰接關係。

## Interface

| 模組 | 契約 |
| --- | --- |
| 啟動與路由 | `main.jsx` 透過 `createRoot` 在 React StrictMode 中掛載 `App` 並匯入 `index.css`。後者匯入 `workspace.css`。`App` 建立 `BrowserRouter`、`AuthProvider` 與頁面路由。 `[main.jsx:createRoot]` `[index.css:@import]` `[App.jsx:App]` |
| 樣式 | `index.css` 的單一 `:root` 定義色彩、圓角、陰影、字級與控制項高度等設計變數，檔尾的 Layout v2 區段定義專案頂列、精簡頁首、精靈專注模式、操作選單與圖譜工具列。`workspace.css` 保留各頁面版面。新樣式請使用變數，不要再寫死色碼。 `[index.css::root]` `[index.css:.project-header]` `[workspace.css:.workspace]` |
| 登入 | `AuthProvider` 提供 `user`、`loading`、`login(payload, registering)` 與 `logout()`。`useAuth()` 讀取 Context。 `[auth.jsx:AuthProvider]` `[auth.jsx:useAuth]` |
| URL 與 HTTP | `API_BASE_URL` 移除基底網址尾端的一個斜線。`apiUrl(path)` 接受帶前導斜線的 API 路徑。`authenticatedFetch` 提供原生 `Response`，`request` 解析 JSON 並透過 `formatApiError` 轉換錯誤。 `[config.js:API_BASE_URL]` `[config.js:apiUrl]` `[api.js:authenticatedFetch]` `[api.js:request]` `[api.js:formatApiError]` |
| 資源與分頁 | `useResource(path, { keepData, timeoutMs })` 回傳 `data`、`loading`、`error` 與 `reload`。`useProjectList` 額外提供搜尋與 offset 分頁，呼叫端提供已含查詢字串的路徑。 `[api.js:useResource]` `[api.js:useProjectList]` |
| 專案更新與編輯保護 | `invalidateProjectView(projectId, { clearDraft })` 清除圖譜快照，可選擇清除建置草稿，並送出 `project-updated`。`useUnsavedChanges(dirty)` 註冊離頁、連結點擊與專案切換的確認。 `[api.js:invalidateProjectView]` `[api.js:useUnsavedChanges]` |
| 導覽 | `Sidebar` 管理全站導覽、行動版選單、未讀通知及登出。管理員選項依 `user.role` 顯示。 `[Sidebar.jsx:Sidebar]` |
| 圖譜 | `LazyProjectedGraph({ projectId })` 透過 React Flow 呈現概念與實例，支援分批載入、搜尋、資料表、記錄編輯及 PNG 匯出。`GraphSourceLegend({ metadata })` 以來源名稱與顏色呈現分頁圖例。 `[LazyProjectedGraph.jsx:LazyProjectedGraph]` `[GraphSourceLegend.jsx:GraphSourceLegend]` |
| 模型摘要 | `suggestedQuestions(mappings)` 根據模型的欄位與關聯產生提問。`modelDiff(current, target)` 依 Entity 比較版本。 `[modelInsights.js:suggestedQuestions]` `[modelInsights.js:modelDiff]` |
| 共用狀態元件 | `PageHeader`、`Notice`、`Loading`、`Empty`、`Badge`、`MoreMenu` 與 `NotFoundPage` 提供頁首、錯誤或重試、載入、空內容、狀態標籤、次要／危險操作選單與 404 顯示。`PageHeader` 在 `WorkspaceContext` 為真（專案工作區內）時只顯示一列說明與操作按鈕，標題改為螢幕閱讀器專用。 `[ui.jsx:PageHeader]` `[ui.jsx:MoreMenu]` `[workspaceContext.js:WorkspaceContext]` `[ui.jsx:Notice]` `[ui.jsx:Loading]` `[ui.jsx:Empty]` `[ui.jsx:Badge]` `[ui.jsx:NotFoundPage]` |
| 回饋與搜尋 | `confirmDialog({ title, message, confirmLabel, danger })` 回傳 Promise，以系統樣式的確認對話框取代 `window.confirm`；`toast(message, tone)` 在右下角顯示會自動消失的提示。兩者由 `App` 掛載的 `FeedbackHost` 呈現。`ToastNotice` 在訊息變更時轉成 toast。`SearchField` 是全站共用的搜尋框，`ProjectListSearch` 以它在停止輸入 350ms 後送出伺服器搜尋。未儲存變更的離頁確認仍使用 `window.confirm`，因為連結攔截需要同步結果。 `[feedback.js:confirmDialog]` `[feedback.js:toast]` `[FeedbackHost.jsx:FeedbackHost]` `[ui.jsx:ToastNotice]` `[ui.jsx:SearchField]` `[pages/ProjectListPagination.jsx:ProjectListSearch]` |
| 字型 | `main.jsx` 匯入 `@fontsource-variable/noto-sans-tc`，依 unicode-range 分段載入，各平台顯示一致。 `[main.jsx:createRoot]` |

- [頁面與工作區](./pages/README.md)負責操作流程與後端資源。 `[App.jsx:RoutedApp]`
- [Markdown 元件](./ui/README.md)渲染 AI 查詢文字。 `[pages/AskPage.jsx:Answer]`

## Invariants

- 登入狀態確認完成前顯示載入狀態，無登入使用者時掛載登入頁。`FrontendErrorBoundary` 於路徑變更時重置失敗狀態。 `[App.jsx:RoutedApp]` `[App.jsx:FrontendErrorBoundary]`
- `request` 以可解析且非 `null` 的 JSON 為成功回應，串流使用 `authenticatedFetch` 直接處理 `Response`。`useResource` 以路徑與重載版本辨識資料，切換路徑或卸載時中止請求。 `[api.js:request]` `[api.js:authenticatedFetch]` `[api.js:useResource]` `[pages/AskPage.jsx:submit]`
- 圖譜只有在快照 `revision` 與 API 的 `model_revision` 一致且快照含節點時才還原。每次載入下一批時，會移除該 Entity 舊批次的實例及相關畫面連線，並以節點及邊 ID 去重。 `[LazyProjectedGraph.jsx:LazyProjectedGraph]` `[LazyProjectedGraph.jsx:expandNode]`
- 圖譜搜尋框同時找概念與實例：概念查 `/query/graph/concepts/search`（比對顯示名稱、資料類型代號、來源資料表與分組名稱，只讀伺服器上的分組索引），點結果只載入該概念並定位；選擇資料類型時只搜尋實例。 `[LazyProjectedGraph.jsx:searchGraph]` `[LazyProjectedGraph.jsx:openConceptResult]`
- 圖譜右鍵選單：概念節點可「快速編輯名稱與欄位」（只改顯示名稱、說明與欄位顯示名稱，送出 `PATCH /builder/projects/{id}/graph/concepts/{entity}/display`，附上開啟時的值 `expected` 以防覆寫他人修改）、查看對應設定、移入／移出資料夾；空白畫布可新增資料夾；資料夾節點可展開、重新命名、刪除。編輯者可把概念拖到資料夾上收納；資料夾歸屬寫入概念的 Mapping，立即生效且不增加版本號。檢視者只看到唯讀項目。 `[LazyProjectedGraph.jsx:GraphContextMenu]` `[LazyProjectedGraph.jsx:ConceptQuickEditPanel]` `[LazyProjectedGraph.jsx:FolderNameDialog]`
- 圖譜記錄編輯依 API 的 `editable_fields` 顯示可編輯欄位。儲存資料連同已變更欄位的預期原值 `expected` 傳送。 `[LazyProjectedGraph.jsx:InstancePanel]`
- `modelDiff` 依 `entity` 分組，比對時忽略最上層 `project_id` 並排序物件鍵，保留陣列順序與 `id` 欄位。 `[modelInsights.js:canonical]` `[modelInsights.js:modelDiff]`

## Side Effects

- 除元件狀態外，登入供應者讀取 `/auth/me`，並在登入、註冊或登出時送出對應 `POST`。共用 API 請求設定 `credentials: 'include'`。 `[auth.jsx:AuthProvider]` `[api.js:authenticatedFetch]`
- 側欄將展開偏好寫入 `localStorage`，以定時器及 `sogavkg-notifications-updated` 事件更新未讀數。`GraphSourceLegend` 使用 `ResizeObserver` 依寬度計算分頁。 `[Sidebar.jsx:Sidebar]` `[GraphSourceLegend.jsx:GraphSourceLegend]`
- 圖譜讀取 `/query/graph` 及其 Mapping、詞彙、實例、鄰居和搜尋端點。實例面板可送出 `PATCH`，概念面板可將 YAML 複製到剪貼簿，圖譜匯出透過 Canvas 下載 PNG。 `[LazyProjectedGraph.jsx:LazyProjectedGraph]` `[LazyProjectedGraph.jsx:expandNode]` `[LazyProjectedGraph.jsx:InstancePanel]` `[LazyProjectedGraph.jsx:ConceptMappingPanel]` `[LazyProjectedGraph.jsx:VocabularyPanel]` `[LazyProjectedGraph.jsx:downloadGraphPng]`
- 圖譜寫入 `sessionStorage` 的 `sogavkg:graph-view:<projectId>`，包含節點、連線、視窗、分頁及實例資料。模型或來源等更新可透過 `invalidateProjectView` 清除快照並通知工作區重載。 `[LazyProjectedGraph.jsx:stateKey]` `[LazyProjectedGraph.jsx:writeSnapshot]` `[api.js:invalidateProjectView]` `[pages/ProjectWorkspace.jsx:ProjectWorkspace]`

## 架構觀察

- **中等影響｜分頁內登入隔離。** 圖譜快照連同實例欄位保存在瀏覽器分頁，AI 查詢也保存問題與部分回覆資料。兩個儲存鍵皆只含專案 ID，登出僅清除 React 使用者狀態。若同一分頁接著由另一個能存取該專案的帳號登入，先前的對話仍可還原，圖譜在模型版本相同時也會還原先前載入的實例。 [圖譜快照](./LazyProjectedGraph.jsx#L77) · [圖譜還原](./LazyProjectedGraph.jsx#L287) · [查詢記憶](./pages/AskPage.jsx#L148) · [登出](./auth.jsx#L17)
- **中等影響｜離頁確認範圍。** 未儲存變更的保護掛在 `beforeunload`、專案切換事件及連結點擊上。瀏覽器上一頁與下一頁不經連結點擊，因此同一 SPA 內的歷史導覽可能略過確認並卸載編輯頁。 [確認事件](./api.js#L90) · [工作區掛載](./pages/ProjectWorkspace.jsx#L41)

## Verification

在 `frontend/` 執行 `npm run lint`、`npm run build` 與 `node --test tests/*.test.js`。
