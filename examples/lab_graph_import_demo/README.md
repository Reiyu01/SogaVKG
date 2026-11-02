# 實驗室圖譜資料導入 Demo

這組合成資料用來展示「批次匯入 → AI 整理建議 → Mapping → 新資料表連回既有圖譜」。資料列互相對應，但不含真實個資。

## 檔案

- [Assets.csv](Assets.csv)：5 項設備。`asset_id` 是穩定唯一主鍵。
- [MaintenanceTickets.csv](MaintenanceTickets.csv)：7 張工單。`ticket_id` 是主鍵；`asset_id` 指向設備。
- [CalibrationRecords.csv](CalibrationRecords.csv)：5 筆校正紀錄。`calibration_id` 是主鍵；`asset_id` 指向既有設備表。

## 網頁測試：第一次批次建置

1. 在專案的「資料導入」選擇上傳檔案，一次選取 `Assets.csv` 和 `MaintenanceTickets.csv` 並上傳。
2. 將 `Assets` 加入本次資料清單，再選 `MaintenanceTickets` 加入；兩張表要同時留在清單中。
3. 勾選同意送樣本給 AI，開始分析。
4. 檢視 AI 的主鍵判斷、欄位 Mapping 和關係建議。預期會沿用 `asset_id`、`ticket_id`，不會再建議第二個主鍵。
5. 關係候選預期包含 `MaintenanceTickets.asset_id → Assets.asset_id`。檢查目標是唯一鍵後勾選，點「批次帶入 Mapping」。
6. 在建置頁檢查兩個 Entity 的 Mapping 和關係，再執行「驗證並發布」。

### 預期結果

- 建立 `Assets` 與 `MaintenanceTickets` 兩個 Entity。
- `Assets` 實例可顯示 `name`；欄位 Mapping 會把來源欄對應到語意屬性。
- `MaintenanceTickets.asset_id` 能連到 `Assets.asset_id`；同一資產可被多張工單引用，這是正常的一對多。
- 驗證成功後，在圖譜展開設備實例可看到對應工單關係。

AI 產生的說明文字會依模型略有差異；欄位和值匹配的資料證據是固定的。若 AI 沒推薦該關係，仍可在 Mapping 關係設定中明確選取這兩個欄位。

## 網頁測試：新增表連到既有圖譜

1. 第一次建置完成後，回到同一專案的「資料導入」。
2. 上傳並選擇 `CalibrationRecords.csv`，只把 `CalibrationRecords` 加入本次分析。
3. 開始 AI 分析。系統會比對新表與專案既有 Mapping，不需要把舊的 `Assets.csv` 再匯入批次。
4. 預期關係候選包含 `CalibrationRecords.asset_id → Assets.asset_id`；候選目標應顯示既有 Entity `Assets`，並標示已存在 Mapping。
5. 勾選該候選後按「前往 Mapping 建置」。新表的欄位建議和關係會帶入 Mapping 草稿；檢查後驗證並發布。
6. 回圖譜查看 `Assets` 實例，確認新增校正紀錄透過 `asset_id` 關聯。

若 AI 也列出方向相反或目標欄非唯一鍵的候選，不要確認它；請選擇「子表外鍵 → 父表唯一鍵」的方向。

## 外部 API 測試

先在左側「API 整合」為該專案建立 `ingestion:write` Key，並在執行環境設定：

```bash
export SOGAVKG_BASE_URL="https://你的 SogaVKG 網址"
export SOGAVKG_PROJECT_ID="你的 Project ID"
export SOGAVKG_API_KEY="建立的 API Key"
```

執行下方腳本：

```bash
python3 examples/lab_graph_import_demo/run_auto_build_demo.py
```

腳本會先送出設備與工單兩表。若 AI 推薦推測關係，會逐條詢問是否確認；確認後以回傳的來源 ID 重試，通過時發布 Mapping。接著送入校正紀錄表，檢查 AI 是否把新表與專案既有 `Assets` Mapping 連起來，再確認關係完成第二次發布。

API 行為預期：

- 若缺少穩定主鍵，回 `changes_required`，不發布；本範例的三個 ID 欄都可沿用。
- 若找到推測關係，先回 `review_required`；將確認的 `candidate_id` 帶入第二次請求後才會發布。這是避免只憑樣本重疊就自動建立錯誤關係的保護。
- 資料庫明確宣告的外鍵可自動加入 Mapping；CSV 沒有資料庫外鍵宣告，所以需要確認 AI 建議的候選。
- 第二次發布後，`CalibrationRecords` 應成為新 Entity，並連到既有的 `Assets` Entity；`Assets` 原有 Mapping 會保留。

若回 `ai_unavailable`，請先確認後端模型設定。若回 `changes_required`，檢查來源表頭和主鍵分析結果。若回 `review_required`，確認正確的 `asset_id` 關係後再重試。
