# SogaVKG 規格與程式碼審查

基準為 commit `8d2dc7c` 的 [系統架構](../../../README.md) 及其 33 個本機連結，並沿端點、服務、adapter、SQLite、前端與批次工具的呼叫關係檢查實作。以實際行為、可見結果和可恢復性評估嚴重度。

## 優先順序

共 50 項，含 7 項阻擋級、41 項主要問題與 2 項較小的契約落差。

1. **先封住專案及欄位邊界。** 專案授權和業務資源應共用同一個已核准的識別，圖譜回應應遵守 Mapping 欄位範圍，Mapping 檔案應固定於專案目錄。對應 A01、A03、A05。
2. **阻止重複或未經確認的副作用。** 生效 Mapping 需要明確的發布版本。文件發布及自動化需要可辨認的作業身分，且未命中的分支不得執行外部動作。每次執行還應驗證流程版本與授權身分。對應 P01、P02、W01、W08。
3. **修正會產生錯誤結果的常用路徑。** 優先處理資源套用、圖譜及 HTTP JSON 分頁、AI 完成狀態和數值聚合。對應 P03、Q01–Q06。

## 異常與缺陷清單

「本機重現」指以暫存 SQLite、合成檔案或替身服務確認行為。「靜態確認」指可由目前呼叫鏈、控制流程或儲存邊界確定，未觸發部署環境。「條件風險」指影響取決於資料規模、故障時點、部署拓樸或使用者操作。Blocker 為應先排除的權限、資料一致性或外部副作用問題。Major 為功能錯誤、可用性或合約落差。

### 存取控制與資料邊界

| 編號 | 嚴重度與證據 | 發現 | 修正驗收 |
| --- | --- | --- | --- |
| A01 | **Blocker · 靜態確認** | Middleware 授權所用的專案，可能和端點從 request model 或來源記錄解析的實際專案分離。查詢、Mapping 儲存及來源管理採不一致的識別來源。受保護資源必須綁定到實際操作參數，否則專案隔離無法由目前 middleware 保證。[Middleware](../../../backend/app/api/auth.py#L309)／[AI 路由](../../../backend/app/api/query.py#L210)／[Mapping 儲存](../../../backend/app/api/builder.py#L2482)／[來源管理](../../../backend/app/api/builder.py#L2336) | 以路由依賴或服務層對實際資源 ID 授權，拒絕矛盾的專案資訊。新增跨角色、跨端點的隔離驗證。 |
| A02 | **Major · 靜態確認** | 建置工作狀態由 job ID 直接查找，handler 沒有用該工作的 project_id 檢查授權。相同的資源擁有權缺口亦需涵蓋工作狀態和稽核資訊。[工作查詢](../../../backend/app/api/builder.py#L2775)／[角色檢查](../../../backend/app/api/auth.py#L328) | 讀取工作前核對它所屬專案及存取者角色。 |
| A03 | **Blocker · 靜態確認** | 規格說 Mapping 決定圖譜公開欄位，圖譜列表卻回傳整筆來源列，搜尋可把整列當作節點 properties，圖譜更新也使用 SELECT * 或 RETURNING *。UI 列表直接呈現這些欄位。一般專案存取者可能看到未納入 Mapping 的欄位。[圖譜列表](../../../backend/app/services/graph_projection.py#L323)／[搜尋](../../../backend/app/services/graph_projection.py#L168)／[更新回應](../../../backend/app/api/query.py#L356)／[UI 列表](../../../frontend/src/LazyProjectedGraph.jsx#L513) | 使用共用的對外欄位白名單，將執行用欄位與公開欄位分開。讀取、搜尋和更新回應都要驗證未映射欄位不外流。 |
| A04 | **Major · 靜態確認** | 圖譜快照、Builder 草稿與 AI 歷史以專案 ID 為主要分區。登出只清除登入狀態，圖譜卸載還可能排程寫回快照。同一分頁下一位可進入相同專案的人仍可能看見前一位保存的列資料、草稿或問答。後續追問還可能將舊內容帶回伺服器。[圖譜快照](../../../frontend/src/LazyProjectedGraph.jsx#L310)／[AI 歷史](../../../frontend/src/pages/AskPage.jsx#L148)／[登出](../../../frontend/src/auth.jsx#L17) | 以帳號與專案隔離本機狀態，切換工作階段時失效，阻止延後的寫入恢復舊資料。 |
| A05 | **Blocker · 靜態確認** | Mapping 檔案路徑直接從外部可傳入的 Entity 名稱組成，儲存層缺少解析後的專案目錄範圍檢查。這使設定、鎖定與實際檔案寫入的隔離邊界可能不一致。[單筆儲存入口](../../../backend/app/api/builder.py#L2810)／[檔案命名與寫入](../../../backend/app/services/mapping_service.py#L151) | 於儲存層驗證 Entity 為有界識別碼，核對解析後路徑位於該專案的 Mapping 目錄，並把規則用於每個寫入入口。 |

### Mapping、資料來源與發布

| 編號 | 嚴重度與證據 | 發現 | 修正驗收 |
| --- | --- | --- | --- |
| P01 | **Blocker · 靜態確認** | 草稿、還原與實際查詢共用 YAML，前端在驗證及最後確認前預先儲存。最後提交亦未帶預覽綁定的版本，另一位編輯者在預覽後的修改可能被一併發布。[建置 UI](../../../frontend/src/pages/BuildPage.jsx#L918)／[版本還原](../../../backend/app/api/builder.py#L840)／[發布起點](../../../backend/app/api/builder.py#L2675)／[Query Mapper](../../../backend/app/api/query.py#L51) | 明確分離可編輯與生效版本，提交須比對所審閱的修訂，取消及失敗須保留上一個生效版本。 |
| P02 | **Blocker · 本機重現** | 文件發布在寫列以前只讀取 reviewed 狀態，真正標記 published 在其他寫入完成之後。以同步點使兩個正常發布請求同時取得已審閱 run，兩者都回 published，同一筆核准列出現兩次。若程序在寫列後中止，也有相同重試風險。並行的審閱還可能在發布完成後把 run 改回 reviewed。[狀態檢查](../../../backend/app/api/pipelines.py#L337)／[落地及完成](../../../backend/app/api/pipelines.py#L374) | 同一 run 只能認領一次，審閱與發布適用原子狀態轉移，任一步驟故障後重跑不得增加重複列。 |
| P03 | **Major · 本機重現** | 資源套用把 project_id 存在來源 Profile，卻漏寫到 adapter 讀取的 config。以正常合成 CSV 套用得到 applied，實際解析該來源拋出 KeyError，導致圖譜無法讀取新 Entity。[資源來源](../../../backend/app/api/resource_library.py#L627)／[來源 factory](../../../backend/app/adapters/source_adapter.py#L532) | 從資源庫套用產生的檔案來源應能立即透過標準 adapter 開啟，並處理已保存的舊資料。 |
| P04 | **Major · 靜態確認** | 資源套用先複製檔案並建立來源，再檢查全部來源與 Mapping 衝突。其 Mapping 讀取、合併、寫回也沒有共用一次鎖定。被拒絕的套用可留下來源，陳舊的整批寫回可覆蓋或刪除其他使用者剛加的 Mapping。[檔案寫入與預檢](../../../backend/app/api/resource_library.py#L617)／[讀取及提交](../../../backend/app/api/resource_library.py#L648)／[覆蓋範圍](../../../backend/app/services/mapping_service.py#L225) | 在變更前完成預檢，提交時鎖住讀取至寫回或比較版本。錯誤結果需保證平台狀態或提供可追蹤補償。 |
| P05 | **Major · 本機重現** | Entity 比對使用原字串，Mapping 檔名卻使用小寫。以兩個僅大小寫不同的 Entity 做正常批次儲存，只留下後者，前一筆定義遭覆寫。[Builder 衝突判斷](../../../backend/app/api/builder.py#L2490)／[Mapping 檔名](../../../backend/app/services/mapping_service.py#L255) | 在所有 Mapping 寫入入口使用同一個唯一鍵規則，拒絕衝突並保留既有檔案。 |
| P06 | **Major · 測試套件與靜態確認** | 預設 project 驗證在檢查來源欄位之前就返回，Builder 仍可建立發布版本。affected 檢查來源欄位，也不重掃全表鍵。既有測試預期發布應拒絕無效來源欄位，本次仍失敗。[驗證提前返回](../../../backend/app/api/builder.py#L748)／[發布](../../../backend/app/api/builder.py#L2681)／[測試](../../../backend/tests/test_workspace_api.py#L121) | 在文件和 UI 說明兩種 scope 的保障，對可生效版本強制驗證來源可讀、鍵欄位與 Mapping 參照。 |
| P07 | **Major · 靜態確認** | Query 初始化在一次請求中多次讀取 live YAML。稽核到查詢結束才取最新發布版本，可能把未發布草稿或舊結果歸到別的版本。併發下也可能混用不同版本的 schema 與來源集合。[查詢初始化](../../../backend/app/api/query.py#L88)／[AI 建立](../../../backend/app/api/query.py#L129)／[稽核](../../../backend/app/api/query.py#L169) | 整次請求固定同一模型修訂與來源集合，稽核記錄實際使用的修訂。 |
| P08 | **Major · 條件風險** | 資源套用寫出的 upload metadata 不包含 Builder 刪除保護用的來源 ID，套用後的原檔刪除可能繞過 Mapping 參照檢查。Prepared dataset 打包保留舊專案與資料集 ID，套用卻只會複製 uploaded_file 或比對設定完全一致的專案來源。[資源打包](../../../backend/app/api/resource_library.py#L528)／[套用](../../../backend/app/api/resource_library.py#L627)／[刪除](../../../backend/app/api/builder.py#L2230) | 刪除以實際來源關聯查詢，並使資源套用有明確的來源重綁與不支援類型結果。 |
| P09 | **Major · 靜態確認** | 文件抽取只處理每份最多 200,000 個字元，run 最多回傳 500 候選列。部分截斷會在檔案結果缺少截斷狀態，最末 chunk 的計數也可能比實際可審閱數多。容量限制前的模型呼叫已經消耗用量。[截斷界線](../../../backend/app/api/pipelines.py#L198)／[候選輸出](../../../backend/app/api/pipelines.py#L239) | 在審閱及發布前顯示截斷原因與遺漏範圍，輸入、候選數與計費預算可預判。 |
| P10 | **Major · 靜態確認** | 手動 Builder 發布可能先建立或啟用來源，之後才比對 Mapping 版本並回 409。發布版本也先於建置工作紀錄提交。後段故障時版本可能已存在，前端接到失敗後重試可能另建版本。[來源變更與比較](../../../backend/app/api/builder.py#L2684)／[版本與工作保存](../../../backend/app/api/builder.py#L2712) | 共用可查詢的提交事務或收據。錯誤、衝突與重試須有可辨識的終態，重送不因後段失敗再產生版本。 |
| P11 | **Major · 條件風險** | 還原會寫回版本內的 Mapping 與對齊，來源及其檔案有獨立生命週期。被刪除來源的舊版可回傳 restored_to_draft，但現有查詢可能因此讀到失效來源。[還原](../../../backend/app/api/builder.py#L840)／[刪除來源](../../../backend/app/api/builder.py#L2336)／[來源解析](../../../backend/app/services/source_resolution.py#L37) | 還原前驗證來源依賴並提示重綁。失效的還原不得覆蓋可使用的生效版本。 |
| P12 | **Major · 本機重現** | A → B → C 的模型只驗證 A 時，affected scope 準備 A 和 B，但品質預覽會檢查 B 的每一個外部關係。正常鏈式 Mapping 在預覽遇到缺少的 C adapter，拋出 KeyError。[受影響範圍](../../../backend/app/api/builder.py#L664)／[品質預覽](../../../backend/app/services/data_quality.py#L16) | 將品質預覽的顯示範圍和解析依賴分開，或明確限制要遍歷的關係。驗證三節點鏈、循環與無關來源中斷。 |

### 查詢、投影與 Adapter

| 編號 | 嚴重度與證據 | 發現 | 修正驗收 |
| --- | --- | --- | --- |
| Q01 | **Major · 本機重現** | 圖譜先用 offset/limit 取來源列，再去除空鍵，最後用剩餘列計算 has_more 和 next_offset。合成資料中第一頁聲稱已結束，手動讀下一頁發現重複及未顯示的節點。[分頁邏輯](../../../backend/app/services/graph_projection.py#L135) | 以有效列在來源端分頁或依掃描列數推進游標。確定排序及空鍵策略。 |
| Q02 | **Major · 本機重現** | HTTP JSON 的 page 模式以請求 limit 和外部 page_size 的較小值計算頁碼和跳過筆數，但向外部仍傳原本 page_size。同一測試要求 offset 60、limit 20，結果讀到 150–169。[HTTP JSON 分頁](../../../backend/app/adapters/http_json_source_adapter.py#L334) | 頁碼及頁內位移一律用送往來源的 page_size，測試跨頁、尾頁與各種 mode。 |
| Q03 | **Major · 本機重現** | 正常 HTTP JSON lookup descriptor 在驗證中先引用 re，函式內後面的條件式 import 使 re 被視為尚未賦值的區域變數。建立 lookup 直接出現 UnboundLocalError。[lookup 驗證](../../../backend/app/adapters/http_json_source_adapter.py#L122)／[區域 import](../../../backend/app/adapters/http_json_source_adapter.py#L158) | 驗證各驗證模式下都能儲存及重新載入有效 lookup 設定。 |
| Q04 | **Major · 本機重現** | 對上傳 XLSX，數值條件可以列出符合列，但相同條件的 count_rows 會拒絕範圍運算子，group count 又有不同運算子支援。Sheets 的 count_rows 另有 handoff 時漏投影 key_column 的靜態缺口。[上傳計數](../../../backend/app/services/uploaded_table_adapter.py#L326)／[Sheets 計數](../../../backend/app/adapters/google_sheets_source_adapter.py#L418) | 共用或明列 operator/NULL 語意與 adapter capabilities。對同條件驗證列表、計數及分組一致。 |
| Q05 | **Major · 本機重現及靜態確認** | 修剪空白後顯示的欄位，寫回時把清理後的 expected 當作原值而產生假衝突。PostgreSQL 寫回另只取 RETURNING * 的第一列，缺少 SQLite 的「更新必須剛好一列」檢查。來源鍵不再唯一時可能改到多列。[轉換 adapter](../../../backend/app/adapters/source_adapter.py#L512)／[SQLite 衝突判斷](../../../backend/app/adapters/source_adapter.py#L317)／[PostgreSQL 寫回](../../../backend/app/adapters/postgres_source_adapter.py#L239) | 採原值或版本 token 做樂觀鎖。任何 adapter 更新不是剛好一列時回滾並明確回報。 |
| Q06 | **Major · 本機重現** | 所有資料工具失敗時，NL 回應仍可能是 success=true、result=null 與「查詢完成」。用戶端收到 complete 會保存該輪。若先成功後失敗，回應還可能帶前一次結果，使部分查詢誤成完整。[結果組裝](../../../backend/app/services/nl_query_graph.py#L606)／[前端完成事件](../../../frontend/src/pages/AskPage.jsx#L134) | API 契約區分成功、空結果、部分結果、工具失敗與取消，保留可呈現的錯誤原因。 |
| Q07 | **Major · 條件風險** | 同步與 SSE 設極高的遞迴限制，並未使用獨立 planner 的整次查詢限制。UI 取消只中止等待，後端沒有明示把取消或總預算傳到同步 adapter 與模型工具。[執行預算](../../../backend/app/services/nl_query_graph.py#L643)／[SSE](../../../backend/app/api/query.py#L221)／[前端取消](../../../frontend/src/pages/AskPage.jsx#L155) | 預算覆蓋總時長、工具步數、資料量，並定義取消後何時停止占用來源。 |
| Q08 | **Major · 靜態確認** | expand_identity_mappings 在同步 AI 入口是無作用參數，串流沒有轉交。另有明確欄位搜尋設定，但 AI 工具的白名單只要求欄位有 Mapping，圖譜搜尋使用另一套判定，因此各入口對相同模型的查詢行為不同。[AI 參數](../../../backend/app/services/nl_query_graph.py#L702)／[工具欄位白名單](../../../backend/app/services/nl_query_graph.py#L197)／[圖譜搜尋](../../../backend/app/services/graph_projection.py#L158) | 現行規格說明旗標與欄位權限。對不支援的功能明示，或接至真正執行路徑。 |
| Q09 | **Major · 條件風險** | AI 與資料寫回建立全專案 adapter 集，其他 Entity 的來源故障也會阻止目前操作。展開單一 Entity 已能用較窄的來源集合。讀取流程還可能在 Mapper 初始化時修改舊關係與 YAML，讓表面唯讀的操作依賴寫權及遷移成功。[全專案解析](../../../backend/app/api/query.py#L129)／[來源子集](../../../backend/app/api/query.py#L376)／[讀取中遷移](../../../backend/app/api/query.py#L51) | 只解析實際使用的來源，遷移使用可追蹤的明確入口。 |
| Q10 | **Major · 本機重現** | 快取開啟只核對 upload_info 與來源修訂，未確認列資料可用。暫存快取的列資料表損壞後，新的 adapter 仍標記 hit，直到第一個分頁才出錯，且未回退原檔。[快取驗證](../../../backend/app/services/upload_snapshot.py#L45)／[列讀取](../../../backend/app/services/upload_snapshot.py#L115) | 讀取失敗能使快取失效並在鎖內重建，原檔仍可用時保留回退能力。 |
| Q11 | **Major · 本機重現** | 從未預載語意模組的新 Python 程序直接匯入上傳 adapter 時，快取服務透過 Mapping 鎖導入 MappingService，MappingService 進入 semantic 套件初始化時又回到未初始化完的 MappingService，匯入失敗。正常 API 載入順序會避開。[上傳 adapter](../../../backend/app/services/uploaded_table_adapter.py#L14)／[快取鎖依賴](../../../backend/app/services/upload_snapshot.py#L11)／[MappingService 依賴](../../../backend/app/services/mapping_service.py#L12)／[語意套件初始化](../../../backend/app/semantic/__init__.py#L2) | 將檔案鎖放在獨立於 Mapping、semantic 的邊界，驗證各公開 module 在乾淨程序可直接匯入。 |
| Q12 | **Major · 條件風險** | 列表的回傳上限只限制 UI 顯示，服務先讀取完整來源表再切片。關鍵字搜尋也在記憶體處理，來源增大時單次點擊可造成大量讀取、延遲或 adapter 達到操作上限。[列表資料](../../../backend/app/services/graph_projection.py#L323) | 對 SQL 等可推送的來源實施分頁與欄位投影。其他來源需明確告知掃描與截斷行為。 |
| Q13 | **Major · 條件風險** | 多個 Mapping 版本的背景詞彙更新可能同時執行。較舊的工作按舊 Mapping 清理 Entity，並可在較新的工作完成後重新覆蓋某個 Entity 的詞彙。更新沒有比較實際發布修訂。[排程](../../../backend/app/api/builder.py#L289)／[索引清理](../../../backend/app/services/project_vocabulary.py#L53)／[索引提交](../../../backend/app/services/project_vocabulary.py#L174) | 索引提交帶模型修訂並驗證仍有效。刪除、舊工作完成順序與失敗重試不可讓已移除資料重新出現。 |
| Q14 | **Major · 靜態確認** | 詞彙索引獨立讀取啟用欄位中的不同原始值，寫入平台 SQLite，啟用 embedding 時亦將詞彙送至提供者。預檢的 include_samples 只控制預檢樣本，無法控制這個資料流。根規格缺少外送與保留範圍。[來源取值](../../../backend/app/services/project_vocabulary.py#L90)／[外送與保存](../../../backend/app/services/project_vocabulary.py#L154) | 設定介面及規格明確說明索引範圍、模型提供者、保存期限和停用清理，區分詞彙索引與預檢樣本。 |
| Q15 | **Major · 靜態確認** | 停用來源只改 active，詞彙檢索仍讀取已存的專案詞彙。原始常用值可能在來源停用後繼續出現在圖譜詞彙表與 AI 查詢。[來源停用](../../../backend/app/api/builder.py#L2357)／[詞彙查詢路由](../../../backend/app/api/query.py#L273)／[索引查詢](../../../backend/app/services/project_vocabulary.py#L186) | 詞彙讀取核對有效來源與目前 Mapping，停用及移除需有明確的失效和清理行為。 |
| Q16 | **Major · 本機量測及靜態確認** | 大型專案的圖譜首次開啟沒有首屏資料上限。後端組合並回傳全部概念節點、Mapping 關係及對齊邊。概念圖快取命中仍須掃描 Mapping 檔案清單，開啟詞彙索引時還會重算整個專案的詞彙統計。前端若有同修訂的快照，會同步解析並還原全部已儲存的實例與邊，然後交給 React Flow。[概念圖快取](../../../backend/app/services/project_graph_schema.py#L16)／[詞彙統計](../../../backend/app/repositories/platform_state.py#L986)／[前端還原](../../../frontend/src/LazyProjectedGraph.jsx#L274) | 首屏以有限的概念摘要先達到可互動。將全量詞彙統計移出讀取路徑，按需載入概念與實例，只恢復有上限的展開狀態。後端與瀏覽器分開量測。 |

### 自動化、外部輸出與批次重試

| 編號 | 嚴重度與證據 | 發現 | 修正驗收 |
| --- | --- | --- | --- |
| W01 | **Blocker · 本機重現** | 未命中的條件分支仍會排到動作節點。Gmail 和 Calendar 把空輸入換成空白資料列，Webhook 和 approval 也會被執行。用替身 Gmail 驗證沒有一筆列通過條件時仍呼叫一次寄送。[拓樸執行](../../../backend/app/services/automation_executor.py#L170)／[條件輸出](../../../backend/app/services/automation_executor.py#L290)／[動作](../../../backend/app/services/automation_executor.py#L344) | 明確區分未觸發、已觸發但零列、以及刻意執行一次。未觸發分支禁止產生外部動作或 approval。 |
| W02 | **Major · 靜態確認** | 已啟用流程可保存未完成定義，排程認領在同一交易嘗試解析所有啟用流程的間隔。單一壞值可中斷整輪交易，因此影響其他專案。排程先推進全批 next_run_at 才逐件執行，程序中止會漏跑，並行 worker 也可能在下一週期重疊執行同一 flow。[保存驗證](../../../backend/app/api/automation_flows.py#L208)／[批次認領](../../../backend/app/repositories/platform_state.py#L1564)／[Worker](../../../backend/app/workers/automation_worker.py#L91) | 啟用版本需完整驗證，損壞流程要獨立隔離。每次應執行的排程有可恢復記錄及互斥語意。 |
| W03 | **Major · 靜態確認** | 資料變更快照限前 500 筆，移出該視窗的既有鍵可能被當成刪除。快照在實際執行前已更新，後段失敗時下一輪可能略過原差異。[差異偵測](../../../backend/app/workers/automation_worker.py#L50)／[快照提交](../../../backend/app/repositories/platform_state.py#L1619) | 驗證缺少的鍵確實刪除，或用完整、穩定的讀取範圍。差異應在執行成功或進入可續跑狀態後才前進。 |
| W04 | **Major · 靜態確認** | 核准決定先更新，之後以最新的 Flow 定義續跑。定義在等待期間被改寫時，續跑可能執行不同動作。原核准節點被移除時，執行器可能略過所有節點後回完成。程序在兩段之間中止會留下已核准但未續跑的工作。[核准處理](../../../backend/app/api/automation_flows.py#L374)／[續跑](../../../backend/app/services/automation_executor.py#L165) | 核准須綁定原定義版本及確切動作。同步保存決定與可重新接續的工作紀錄。 |
| W05 | **Major · 條件風險** | Gmail、Calendar、Webhook 等動作可能已成功後才出錯。手動、排程、Webhook 入口通常只在結尾更新 run，失敗輸出可能清空 steps。再執行會重新產生 run，外部服務有可能收到重複動作。[外部執行](../../../backend/app/services/automation_executor.py#L344)／[手動執行](../../../backend/app/api/automation_flows.py#L238)／[Webhook](../../../backend/app/api/automation_flows.py#L317) | 分別持久化每個外部動作的意圖、結果與不確定狀態。能安全重試才自動重送。 |
| W06 | **Major · 靜態確認** | Sheets CLI 在某些錯誤後自動重送 POST，無 idempotency key，成功回應遺失可能重複建立來源或發布。Drive 的同鍵方案只在部分模式使用，後端預先認領的嘗試若中止，亦會一直回 in_progress。[Sheets 重試](../../../tools/bulk_auto_build.py#L195)／[Drive](../../../tools/drive_auto_build.py#L608)／[後端收據](../../../backend/app/api/builder.py#L1434) | 所有可重送發布路徑使用穩定操作 ID，未完成收據有可辨識的擁有者、接手條件與恢復路徑。 |
| W07 | **Major · 條件風險** | 入口 Webhook 在 async handler 讀完資料後直接執行同步 Flow，包括等待節點與外部 I/O。請求占住事件迴圈時，同程序的其他路由也可能延遲。[Webhook handler](../../../backend/app/api/automation_flows.py#L287)／[執行呼叫](../../../backend/app/api/automation_flows.py#L324)／[等待節點](../../../backend/app/services/automation_executor.py#L379) | Request loop 只負責接收、授權及排程，動作有可觀測的執行上限。 |
| W08 | **Blocker · 靜態確認** | 排程與入口 Webhook 在執行時檢查擁有者仍啟用且能存取專案，核准續跑卻直接使用原 run 的 actor。等待期間的帳號停用或專案撤權，沒有同等的續跑檢查。多人可編輯流程定義，但執行仍可能使用既有擁有者的 Google 授權，規格需釐清何時要由授權持有人確認變更。[Worker 驗證](../../../backend/app/workers/automation_worker.py#L29)／[Webhook 驗證](../../../backend/app/api/automation_flows.py#L311)／[核准續跑](../../../backend/app/api/automation_flows.py#L391)／[定義更新](../../../backend/app/repositories/platform_state.py#L1353)／[OAuth 身分](../../../backend/app/services/automation_google.py#L110) | 續跑前驗證實際執行身分及權限，以可觀測狀態處理已撤權的工作，並以授權持有人核准的有效版本限制外部動作。 |

### 文件、前端狀態與驗證缺口

| 編號 | 嚴重度與證據 | 發現 | 修正驗收 |
| --- | --- | --- | --- |
| D01 | **Major · 靜態確認** | 根規格以角色控制描述專案隔離，尚無「授權對象、業務資源和路由解析須一致」的可驗證合約。既有 API 文件最後仍稱外部 API 只有 AI scope。同份既有 API 文件另聲稱 AI 有整次步驟預算，並把管理者的 Key 查閱與撤銷限制在自己建立者。現行實作按專案授權，未套用建立者條件。[系統規格](../../../README.md#global-invariants)／[既有 API 說明](../../../docs/API_SPEC.md#實作注意事項與目前落差)／[現行 API 契約](../../../backend/app/api/README.md#invariants) | 指定 API 合約的權威來源，明列 route、principal、scope、專案與資源歸屬，加入可自動比對的測試。 |
| D02 | **Major · 靜態確認** | API Key 畫面可以在建立請求未結束時切換專案。先前專案回應可能在切換後覆蓋目前畫面的 key／密鑰顯示只有一次，管線可能因此使用錯誤專案的 Key。[API Key 畫面](../../../frontend/src/pages/ProjectApiKeysPage.jsx#L26) | 關聯回應與發起時的專案，正式切換後不能覆蓋畫面狀態。 |
| D03 | **Major · 靜態確認** | 草稿保護只監聽 beforeunload、點擊連結與自訂專案切換事件，無法完整阻擋 SPA 瀏覽器上一頁／下一頁或程式導覽，未儲存資料可能在切換時丟失。[導航保護](../../../frontend/src/api.js#L90) | 讓路由歷史與程序導航走相同的 dirty 狀態確認路徑。 |
| D04 | **Major · 測試套件確認** | 107 項後端測試有 5 項失敗、7 項錯誤。部分為舊 Adaptive 測試 mock 不存在的 OpenAI 介面，另有 API Key 成員權限、PostgreSQL 來源更新、關係描述、Sheets 欄位型別、發布驗證及搜尋行為落差。測試失敗說明現有驗證基線需處理，各項錯誤未必都是產品缺陷。[AI 測試](../../../backend/tests/test_adaptive_entrypoint.py#L17)／[工作區測試](../../../backend/tests/test_workspace_api.py)／[Sheets 測試](../../../backend/tests/test_google_sheets_source_adapter.py) | 先把測試預期與產品契約對齊，再用 Python 3.12 與鎖定依賴建立全綠基線，補上發布、恢復、角色與 adapter 等案例。 |
| D05 | **Major · 靜態確認** | 建置狀態輪詢遇到一次讀取錯誤就停，先前 POST 的 done 或暫用 pending 仍留在畫面。前端可能同時呈現失敗和完成、漏掉導覽與儲存資源，而後端版本已提交。[前端輪詢](../../../frontend/src/pages/BuildPage.jsx#L746)／[同步發布](../../../backend/app/api/builder.py#L2658) | 區分發布結果與狀態查詢暫失，提供重讀同一工作並維持可恢復的 UI 狀態。 |
| D06 | **Nit · 靜態確認** | 圖譜讀取失敗會與模型空白狀態共存／列表重載只清空資料與載入旗標，成功後仍可能留著上次的全域錯誤。使用者難以判斷沒有資料或服務中斷。[圖譜錯誤](../../../frontend/src/LazyProjectedGraph.jsx#L281)／[列表重載](../../../frontend/src/LazyProjectedGraph.jsx#L321)／[呈現](../../../frontend/src/LazyProjectedGraph.jsx#L503) | 讓錯誤、空結果、讀取中和成功各有明確狀態，成功重試清除對應錯誤。 |
| D07 | **Nit · 靜態確認** | 整合文件的鄰居展開數量、LangGraph 的正式環境依賴與規格描述不一致。實際路由預設 300，且鎖定依賴仍包含 LangGraph。[鄰居規格](../../../docs/API_SPEC.md#query-與圖譜)／[實作](../../../backend/app/api/query.py#L417)／[封存說明](../../../legacy/README.md#舊程式封存)／[鎖定依賴](../../../backend/requirements.lock.txt#L587) | 在文中區分架構移除的舊功能與傳遞依賴，核對 API 預設值與實際上限。 |
| D08 | **Major · 文件缺口** | 根規格缺乏文件 run 狀態轉移，以及刪除、還原等操作的資料邊界。文件發布另行建立生效 YAML，還原 Builder 快照可能把已發布文件從活躍模型移除，文件列和 run 仍保留。[文件發布](../../../backend/app/api/pipelines.py#L337)／[版本還原](../../../backend/app/api/builder.py#L840)／[刪除專案](../../../backend/app/api/builder.py#L548) | 明列狀態轉移、提交點、刪除保留規則及跨流程還原語意，並建立變更相容性測試。 |
| D09 | **Major · 靜態確認** | 快速開始範例搭配預設 localhost 前端與 127.0.0.1 API。直接跨站使用時，SameSite=Lax 的工作階段 Cookie 無法支持一般跨站 fetch。開發代理可維持同源，分開埠直連則需要一致的主機名稱與相符的 CORS。[啟動指示](../../../README.md#快速開始)／[Cookie](../../../backend/app/api/auth.py#L106)／[Vite 代理](../../../frontend/vite.config.js#L7) | 開發文件給出可行的同源代理、同站直連和正式部署組合，分別驗證登入後的受保護請求。 |

## 驗證結果

- 後端以現有 Python 3.10 venv、隔離的暫存資料與停用 .env 載入執行 107 項測試。5 項失敗、7 項錯誤，重現前次文件中記載的同一組問題。新增的上傳列快取測試通過。Python 3.12 與鎖定依賴的組合仍待驗證。
- 前端 Node 單元測試通過。涵蓋模型摘要測試，沒有瀏覽器工作流覆蓋。
- 本機額外確認 13 個案例。其中包括正常匯入與發布、快取損壞、冷啟動匯入、替身 HTTP 分頁、替身自動化寄送及 AI 回應組裝。權限與檔案邊界項目採靜態審查。正式部署及實際 Google、PostgreSQL、SMTP、外部 HTTP 和模型服務未連線。
- 審查是以高風險路徑與已知測試為主。其他資料量、程序終止時間點或組態組合仍可能有未觀察到的缺陷。

### 大型專案開啟與圖譜首屏量測

在暫存 SQLite 與合成 Mapping 上直接執行概念圖服務。第一組固定一個 Entity，只增加詞彙索引大小。第二組停用詞彙索引，增加 Mapping 數量。暖快取為五次呼叫中位數，每次都確認回傳同一快取物件。

| 測試範圍 | 規模 | 首次建圖 | 暖快取 |
| --- | --- | ---: | ---: |
| 詞彙索引 | 1,000 詞 | — | 6.2 ms |
| 詞彙索引 | 100,000 詞 | — | 177.1 ms |
| 詞彙索引 | 500,000 詞 | — | 990.9 ms |
| 專案模型 | 100 個 Mapping | 38.5 ms | 6.1 ms |
| 專案模型 | 1,000 個 Mapping | 396.1 ms | 42.1 ms |
| 專案模型 | 4,000 個 Mapping | 1,749.3 ms | 179.4 ms |

- SQLite 的 `EXPLAIN QUERY PLAN` 顯示已使用 `project_id` 索引，仍需遍歷該專案的詞彙以計數和取最新時間，並為去重、排序建暫存 B-tree。即使概念圖只有 Entity 與詞彙表兩個節點，暖快取讀取也會隨詞彙增加而變慢。優先在索引寫入時更新摘要與修訂，或把摘要移到按需請求。[查詢](../../../backend/app/repositories/platform_state.py#L986)／[圖譜快取](../../../backend/app/services/project_graph_schema.py#L31)
- 概覽 API 也會列舉整份 Mapping 目錄，再取得 catalog 與指紋。圖譜路由則在每次讀取檢查目錄 manifest，並回傳完整概念圖。4,000 個簡單 Mapping 的回傳物件在本機序列化約 798 kB，尚未包含瀏覽器渲染。應分別量測概覽 API、圖譜 API 與首屏可互動時間。[專案概覽](../../../backend/app/api/builder.py#L624)／[Mapping 檔案檢查](../../../backend/app/services/mapping_service.py#L15)／[前端首屏](../../../frontend/src/LazyProjectedGraph.jsx#L274)
- 此路徑平常不讀外部來源的原始列。原始列數會透過詞彙索引大小、已展開實例快照，或點開列表與實例後的額外讀取影響體感。以上量測只涵蓋本機後端函式，尚無實際專案的 HTTP 或瀏覽器效能記錄。[首屏 API](../../../backend/app/api/query.py#L264)／[實例列表](../../../backend/app/services/graph_projection.py#L323)

### 圖譜分組與按需展開方案

首屏顯示專案的上層分組。點擊分組才分頁載入旗下的概念節點，點擊概念才沿用現有方式載入實例。例如「維運」展開成「設備、工單、維修紀錄」，再點「工單」才讀工單資料列。

| 操作 | 畫面 | 讀取範圍 |
| --- | --- | --- |
| 開啟圖譜 | 上層分組名稱、各組概念數，以及「未分組」入口 | 分組摘要。分組數很大時也分頁。詞彙數另行載入 |
| 展開分組 | 旗下第一頁概念節點，帶有載入更多、收合與重試 | 該分組的一頁概念和當前可畫出的關係 |
| 展開概念 | 該概念的一頁實例 | 沿用實例分頁。點擊實例才查詢鄰居 |
| 重新開啟 | 恢復視角與上次選取的分組 | 依當前模型修訂核對上次選取的分組。只按需讀取該組的第一頁。若該分組已不存在，回到上層分組視圖 |

**資料歸屬。** 上層分組沿用兩種已確認的匯入分類。Drive 以選定根目錄下的第一層資料夾分類，根目錄直屬檔案另成一類。Sheets 以批次清單中的主題分組。圖譜分組使用專案內的穩定 ID，分組改名或概念搬組時，概念 ID、Mapping 與跨組關係仍有效。第一版規格假設每個概念有一個主要顯示分組。未帶分類的 Mapping 納入「未分組」。現行概念圖回應帶有來源資訊，實作時需將匯入分類綁定到對應 Mapping，供圖譜查詢成員。[Drive 分類](../../../tools/DRIVE_AUTO_BUILD.md)／[Sheets 分組](../../../tools/README.md)／[概念圖欄位](../../../backend/app/services/project_graph_schema.py#L78)

**關係與搜尋。** 分組表示瀏覽歸屬。跨組的語意關係在兩端概念都載入後顯示，避免展開一組就把其他組整批拉進來。全專案搜尋回傳結果的分組路徑，選取結果後只展開需要的分組與概念。搜尋原始列的成本另外量測。

每批分組資料以專案、分組與模型修訂識別。收合或切換專案後，該頁舊回應不可更新畫面。展開失敗在分組內提供重試，其他分組仍可操作。概念跨組移動後，依同一概念 ID 更新其路徑。

**實作順序與驗收。**

1. 首屏讀取只取上層分組 ID、名稱與直接成員數。該請求不建立全量概念節點或關係邊，也不執行全專案詞彙彙總。詞彙摘要獨立請求，失敗時分組仍可操作。
2. 新增分組摘要與分組成員分頁，供圖譜工作區使用。既有全量圖介面保留原契約。以 4,000 個概念及固定的上層分組數檢查首屏回應與後端呼叫，確認沒有組裝全量圖。將詞彙從 1,000 增至 50 萬筆，確認首屏執行的 SQL 不包含全專案詞彙彙總。展開分組時只回傳所選分組的一頁。
3. 過濾可見邊並更新搜尋跳轉與快照。測試重新整理、快速切換、展開失敗後重試、概念跨組移動，以及未分組的舊資料。以實際大型專案分別記錄 API 延遲、回應大小及瀏覽器首次可操作時間。

## 審查紀錄與對照

| 來源 | 對應至綜合發現 |
| --- | --- |
| [初步架構審查](./zoom_out_report.md) | Z01 → A03／Z02 → P03/P08／Z03 → P04／Z04 → P08／Z05 → P02／Z06 → P01/P07／Z07 → P05／Z08 → Q01／C01/C05 → W02／C02 → W01／C03 → W05／C04 → W04／C06 → W03／C07 → W06 |
| [規格理解](./comprehension_report.md) | 發布時序 → P01／啟動先備條件與適用版本 → 文件補充／Identity Mapping 和結構化查詢 → Q08/文件補充 |
| [規格批判](./critic_report.md) | DC01–DC09 → A01/A03/P06/P12/Q01/Q02/P07/D04/D08／ST01–ST07 → P02/P10/D08/P06/D08/D01/D07／SY01–SY09 → Q06/D05/D06/P01/A04/D01/W06/D09/規格補充 |
| [第二次架構審查](./intermediate_zoom_out_report.md) | IZ01 → W04/W08／IZ02 → Q14/Q15／IZ03 → Q05／IZ04 → Q08 |

### 規格補充

- 快速開始應在啟動前明列初始管理員設定並使用 Python 3.12。持久化路徑表需區分預設值、以資料目錄衍生的路徑，以及顯式覆寫。 [啟動文件](../../../README.md#快速開始) · [資料路徑](../../../backend/app/core/config.py)
- 應寫明 Identity Mapping 的一對一鍵檢查、概念圖與資料列連結，以及目前 AI 查詢支援的邊界。根說明提到結構化查詢時，應指向可用介面。 [對齊預覽](../../../backend/app/api/builder.py#L2529) · [查詢路由](../../../backend/app/api/query.py)
- 即時投影的決策依據、可接受新鮮度、來源降級與容量預算應可追溯。歷史決策缺少依據的部分應標示。 [系統架構](../../../README.md#system-overview) · [歷史實作](../../../legacy/README.md)

EGM 規格審查採第 5–8 階段。原規格沒有獨立實作計畫，因此第 9 階段的實作計畫就緒審查不適用，程式碼審查及測試結果列於本報告。
