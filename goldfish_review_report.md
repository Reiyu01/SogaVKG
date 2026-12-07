# Goldfish Annotated Review Report

Status: resolved

**Target:** [綜合審查報告](./docs/reviews/sogavkg/consolidated_review_report.md#圖譜分組與按需展開方案)（全文授權範圍，擬改動限 Q16 與分組方案）

本次處理上一輪指定的圖譜首屏與分組展開。依據是綜合審查的 Q16、合成量測、現行 API 與使用者確認的三層操作。未重新派發 Goldfish，也未驗證其他 49 項缺陷的修正。

**處置結果**　已套用 Q16-A、Q16-B、Q16-D 的三項文件修改。Q16-C 經使用者確認，圖譜的上層分組沿用 Drive 資料夾分類與 Sheets 批次主題，確認內容已寫入目標文件。此輪沒有待處置的文件項目。匯入分類與 Mapping 的綁定列為實作工作。

## Prioritized Findings & AI Suggestions

### [Q16-A] [Q16 效能審查] — Severity: Major

- **Affected Scope**　[首屏行為與驗收](./docs/reviews/sogavkg/consolidated_review_report.md#L121-L135)
- **Discrepancy Description**　方案要求首屏只回傳分組摘要，但測量只看回傳內容時，即使服務先建完全部節點再裁切，仍可能通過。
- **Rationale**　現況遍歷 Mapping 建立整張概念圖，且暖快取路徑仍執行專案詞彙統計。這兩段成本在回應送出之前發生。[概念圖建構](./backend/app/services/project_graph_schema.py#L31) · [詞彙統計](./backend/app/repositories/platform_state.py#L986)
- **AI Suggestion**　PROPOSE FIX
- **Justification**　首屏計算、回應大小與可互動時間都需要驗收，才能避免只把延遲從瀏覽器轉移到後端。
- **Proposed Edit**　將第 134–135 行替換為以下文字。

  > 1. 首屏讀取只取上層分組 ID、名稱與直接成員數。該請求不建立全量概念節點或關係邊，也不執行全專案詞彙彙總。詞彙摘要獨立請求，失敗時分組仍可操作。
  > 2. 新增分組摘要與分組成員分頁，供圖譜工作區使用。既有全量圖介面保留原契約。以 4,000 個概念及固定的上層分組數檢查首屏回應與後端呼叫，確認沒有組裝全量圖。將詞彙從 1,000 增至 50 萬筆，確認首屏執行的 SQL 不包含全專案詞彙彙總。展開分組時只回傳所選分組的一頁。

### [Q16-B] [Q16 效能審查] — Severity: Major

- **Affected Scope**　[重新開啟、關係與搜尋](./docs/reviews/sogavkg/consolidated_review_report.md#L126-L130)
- **Discrepancy Description**　現稿說明按需回復與跨組顯示，但未說明收合或切換後如何處理尚未完成的請求，以及模型變更後如何處理先前快照。
- **Rationale**　現行圖譜會以模型修訂決定是否回復瀏覽器快照，並把快照中的全部實例及邊交給 React Flow。分組載入需要自己的回應生效條件，才能避免晚到的舊回應重新展開畫面。[快照還原](./frontend/src/LazyProjectedGraph.jsx#L274)
- **AI Suggestion**　PROPOSE FIX
- **Justification**　補上可觀察的互動契約，避免背景請求打亂使用者的收合或切換操作。
- **Proposed Edit**　將「重新開啟」列的「讀取範圍」改為「依當前模型修訂核對上次選取的分組。只按需讀取該組的第一頁。若該分組已不存在，回到上層分組視圖。」在「關係與搜尋」段後加上以下文字。

  > 每批分組資料以專案、分組與模型修訂識別。收合或切換專案後，該頁舊回應不可更新畫面。展開失敗在分組內提供重試，其他分組仍可操作。概念跨組移動後，依同一概念 ID 更新其路徑，跨組邊只在兩端可見時畫出。

### [Q16-C] [分組需求與現行資料邊界] — Severity: Major

- **Affected Scope**　[資料歸屬](./docs/reviews/sogavkg/consolidated_review_report.md#L128)
- **Discrepancy Description**　使用者確認已有分組概念。工作樹可驗證 Drive 以資料夾分類及 Sheets 依主題拆批，但缺少證據可判定使用者所指的分組就是這兩者，或它們已有可直接供圖譜讀取的成員歸屬。
- **Rationale**　概念圖目前輸出來源 ID 與名稱。從資料來源或匯入分類推導圖譜歸屬，可能與使用者既有分類不同。[概念圖輸出](./backend/app/services/project_graph_schema.py#L78) · [Drive 分類](./tools/DRIVE_AUTO_BUILD.md) · [Sheets 分組](./tools/README.md)
- **AI Suggestion**　ESCALATE
- **Justification**　請指出現有分組所在的頁面、欄位或資料檔，或確認首版想沿用 Drive 資料夾或 Sheets 主題。每個概念只屬於一個主要分組仍是暫定方案。
- **Proposed Edit**　待確認後再寫入分組的正式來源及搬移規則。

### [Q16-D] [文件格式] — Severity: Nit

- **Affected Scope**　[Q16 表格列](./docs/reviews/sogavkg/consolidated_review_report.md#L63-L64)
- **Discrepancy Description**　Q15 與 Q16 之間的空白行會中斷 Markdown 表格。
- **Rationale**　Q16 屬於同一問題表，應與前列連續呈現。
- **AI Suggestion**　PROPOSE FIX
- **Justification**　移除一行可恢復表格呈現，問題編號及嚴重度保持原樣。
- **Proposed Edit**　刪除 Q15 與 Q16 之間的空白行。
