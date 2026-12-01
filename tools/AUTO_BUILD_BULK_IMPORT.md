# 批次匯入 Google 試算表

工具讀取一份 Excel 清單，連到 Google 試算表，自動找出分頁，再分批呼叫 Auto-build。一般只需設定一次專案連線，清單每列放一份試算表即可。遇到需要修改資料或確認關係時，工具會指出哪張表需要處理，並提供續跑命令。

## 1. 準備 Excel 清單

複製 `tools/auto_build_manifest_template.csv`，用 Excel 開啟並另存為 `.xlsx`。每列填一份 Google 試算表。必要欄位只有：

| 欄位 | 填寫內容 |
|---|---|
| `spreadsheet_id` | Google 試算表 ID，也可直接貼上完整網址。 |

`worksheet_name` 留白時會自動處理該試算表的全部分頁；如果只想處理部分分頁，可在該列填分頁名稱。每一份試算表的所有分頁會自動合併成同一個來源，再依每批 5 張表送出。

其他欄位都可留白：

| 欄位 | 用途 |
|---|---|
| `source_name` | 選填來源顯示名稱。留白時使用 Google 試算表名稱。 |
| `credential_file` | 選填憑證 JSON 檔名。通常留白，工具會從資料夾尋找可讀取該試算表的憑證。 |
| `source_id` | 選填。已在 SogaVKG 建立的來源可填此 ID 重用；新來源留白。 |
| `enabled` | `yes` 納入處理，`no` 跳過；空白預設納入。 |
| `include_samples` | 預設 `no`。填 `yes` 才會把少量樣本提供給 AI 分析。 |

範本只有一列示意資料，請複製該列加入其他試算表。憑證 JSON 不要放進 Excel。

## 2. 放置 Google 憑證

建立資料夾 `tools/google_credentials/`，把 Service Account JSON 檔放進去。若使用另一個目錄，可在執行時用 `--credentials-dir` 指定。檔案應限制只有你能讀取，例如 Linux/macOS：

```bash
chmod 600 tools/google_credentials/*.json
```

工具會用憑證讀取每份試算表的分頁名稱，並嘗試使用有該試算表檢視權限的 JSON。若資料夾內有多組憑證，可以在 Excel 的 `credential_file` 欄指定檔名。

首次建立來源時，Service Account JSON 會透過 HTTPS 傳給 SogaVKG，由後端加密保存；不會寫進執行進度檔或終端機輸出。SogaVKG 之後依保存的來源憑證讀取試算表。請先把試算表分享給該 JSON 中的 `client_email`。

## 3. 設定 API 連線

複製 `tools/.env.example` 為 `tools/.env`，填入 SogaVKG 網址、**一個** Project ID 和該專案的 API Key。API Key 必須有 `ingestion:write` 權限：

```bash
cp tools/.env.example tools/.env
```

`tools/.env` 會由腳本讀取，且不應提交到 Git。清單所有試算表都會使用這個 Project ID，不用每列重複填。即使 CSV 原本有 `project_id` 欄，設定了 `SOGAVKG_PROJECT_ID` 後也會以 `.env` 為準。Google JSON 資料夾預設為 `tools/google_credentials`。

如果想連清單檔路徑也固定放在設定檔，可設定 `SOGAVKG_MANIFEST`。設定後初次執行只需 `python .\bulk_auto_build.py`；一般續跑只需輸入執行 ID。

也可以把以上設定放在專案根目錄或 `backend/.env`。不要把 `.env`、API Key 或憑證 JSON 提交到 Git。遠端服務建議使用 HTTPS；若使用 HTTP，API Key 與首次建立來源時傳送的 Google 憑證會以未加密方式傳輸。

## 4. 執行

在 SogaVKG 專案根目錄執行：

```bash
python tools/bulk_auto_build.py tools/我的資料清單.xlsx
```

若缺少相關套件：

```bash
python -m pip install openpyxl gspread google-auth
```

預設每批處理 5 張分頁並依序執行，以降低 Google Sheets 讀取額度壓力。可用 `--batch-size 10` 調整，API 上限為 20 張表。預設不把樣本內容送給 AI；若資料負責人同意提供少量樣本，再加 `--include-samples`。

## 5. 需要修改資料時

若 API 回傳 `changes_required`，工具會列出需要修改的分頁、主鍵建議及操作順序。修改原始試算表後，使用畫面顯示的續跑命令：

```bash
python tools/bulk_auto_build.py --resume 8d91c607a2be
```

這裡的編號是本次批次執行 ID，不是聊天對話 ID。續跑時只需照畫面指令輸入執行 ID。清單有修改時，腳本會自動重讀原本檔案；已完成的批次會保留，來源 ID 也會沿用。

如果連線錯誤發生在來源 ID 回傳前，先到專案的資料來源清單確認來源是否已建立。若有，將其 ID 填回原 Excel 的 `source_id` 欄，再用一般續跑命令即可。若清單檔案已搬家，可額外提供新檔案路徑。

## 6. 需要確認關係時

可以在初次執行或續跑加上 `--auto-relations`，略過 AI 整理建議。缺少可驗證主鍵的試算表會保存成固定快照並產生平台 ID。AI 仍會判斷候選關聯，系統會自動建立通過完整鍵值驗證的關聯，並在紀錄中列出建立與略過的結果。續跑會沿用這個模式。

```bash
python tools/bulk_auto_build.py --resume <執行ID> --auto-relations
```

以下手動確認流程適用於預設模式。

工具會顯示工作表、來源欄位、目標表與欄位、AI 提供的理由及候選 ID，逐項詢問是否確認。只確認業務上真的成立、目標欄位也唯一的關係。資料庫已宣告的外鍵會自動處理。

目前 Auto-build API 支援確認關係，尚未支援「拒絕某個候選，但仍發布同批 Mapping」。因此若不確定，選擇不確認，工具會暫停並保留進度；不要為了通過流程而確認不確定的關係。

## 7. 執行結果與保存位置

終端機會逐批顯示狀態，成功時列出每張分頁及建立的 Entity。每次執行的狀態、來源 ID、Mapping 版本與 Job ID 會保存在：

```text
~/.local/state/sogavkg-auto-build/runs/<執行 ID>.json
```

執行紀錄不含 API Key 或 Google 私鑰。Mapping 發布後，到專案的知識圖譜查看結果；工具不會修改 Google 試算表。
