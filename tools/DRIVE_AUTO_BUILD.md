# 從 Google Drive 批次建置 CSV 與 XLSX

指定共用雲端硬碟或根資料夾，先看資料夾樹，再選擇要建置的分類。第一層子資料夾各是一個分類，裡面更深的子資料夾仍保留完整路徑。直接放在根目錄的 CSV 或 XLSX 另成一類。

## 設定一次

1. 啟用 Google Drive API。將目標資料夾分享給 Service Account 的 `client_email`；共用雲端硬碟也可以依組織設定加入該帳號。帳號需要能列出並下載這些檔案。
2. 把 Service Account JSON 放在 `tools/google_credentials/`。
3. 將 `tools/.env.example` 複製成 `tools/.env`，填入以下設定。API Key 要有該專案的 `ingestion:write` 權限。

```dotenv
SOGAVKG_DRIVE_ROOT=https://drive.google.com/drive/folders/你的資料夾ID
SOGAVKG_BASE_URL=http://127.0.0.1:8000
SOGAVKG_PROJECT_ID=你的專案ID
SOGAVKG_API_KEY=你的API金鑰
```

腳本從其他機器執行時，請把 `SOGAVKG_BASE_URL` 換成該機器可連到的服務網址。遠端傳輸建議使用 HTTPS。若尚未安裝套件，執行 `python -m pip install google-auth requests openpyxl`。

## ［1］先掃描

```bash
python tools/drive_auto_build.py
```

腳本列出資料夾樹與 CSV／XLSX 檔案數，另外產生一份可用 Excel 開啟的清單，包含檔案路徑、Drive ID、大小及修改時間。掃描階段只讀檔案清單，XLSX 的工作表要等建置才會列出。若先前用舊版掃描過，請重新掃描取得包含 XLSX 的清單。看到「無法完整列出」時，請確認權限後再掃一次。超過 20 MB、空檔及明確禁止下載的檔案 會列在清單上並略過；捷徑也會略過。

## ［2］選分類建置

```bash
python tools/drive_auto_build.py --build <掃描ID>
```

輸入分類編號。輸入 `3,1` 會先建第 3 類再建第 1 類，`all` 會選全部。可以先建共用主檔，再建各部門的明細。CSV 與 XLSX 會合併成批，每個 CSV 或 XLSX 工作表算一張表，每批預設最多 20 張表（可用 `--batch-size 1`～`20` 調整），同批原始檔案合計最多 50 MB。工作表超過一批的 XLSX 會拆成多批。所有檔案單檔上限都是 20 MB。等待後端處理目前這批時，腳本會在背景下載下一批。

每批完成後會印出耗時，例如「等待下載｜請求來回｜表格分析｜AI｜驗證｜發布｜概念圖」，並估算剩餘時間。若越後面越慢，請把這些數字提供給維護者。

### 欄名修正與略過

空白或重複欄名會自動修正，不會擋下整批：沒有欄名且整欄沒有資料的欄位會刪除；沒有欄名但有資料的欄位命名為 `欄位_3`（3 為第幾欄）；重複欄名依序改為 `姓名_2`、`姓名_3`。Drive 原檔不會被修改。修正明細寫在 `drive/runs/<執行ID>-header-repairs.csv`。

後端無法處理的檔案或工作表（空檔、損毀的 XLSX、無法解析或無法建立主鍵等）會略過並記錄在 `drive/runs/<執行ID>-skipped.csv`，同批其他表照常發布。無人值守模式下，若某批被整批拒絕，腳本會把該批拆成兩半重送，直到找出問題表並略過它。修正原檔後，用 `--resume <執行ID> --retry-skipped` 只重送被略過的檔案或工作表。後端仍依目標專案的 Mapping 尋找關聯候選。

腳本下載原檔再傳給 SogaVKG，Service Account 憑證留在執行腳本的電腦上。上傳的檔案是快照。要同意把少量樣本值交給 AI，可在 `--build` 或 `--resume` 時加上 `--include-samples`。續跑時只會影響未發布批次，之後的續跑會沿用設定。

如果資料表的主鍵已整理好，可以加上 `--auto-relations`：

```bash
python tools/drive_auto_build.py --build <掃描ID> --auto-relations
```

這會跳過 AI 整理建議。系統建立基本 Mapping，AI 只判斷關聯；通過完整鍵值檢查的關聯會一起發布。CSV 或 XLSX 沒有可驗證的主鍵時，平台會把表保存成固定快照，替每筆資料產生 ID，原檔保持原樣。AI 關聯服務暫時不可用時，仍會發布基本 Mapping。

要一次建置所有分類且全程不等輸入，可以改用 `--unattended`。它會自動啟用 `--auto-relations`：

```bash
python tools/drive_auto_build.py --build <掃描ID> --unattended
```

## ［3］有問題再續跑

```bash
python tools/drive_auto_build.py --resume <執行ID>
```

續跑會沿用原模式。舊版建立的執行紀錄中尚未送出的批次，續跑時會依 `--batch-size`（預設 20）自動重新合併；已送出或待核對的批次不會變動。工具會先完成尚未執行的批次，再回頭處理先前失敗或待核對的批次；已發布的批次會跳過。若上一輪停在關係確認，可用 `--resume <執行ID> --auto-relations`，只切換尚未發布的批次。請先確認後端已更新至支援 `build_mode` 的版本。

```bash
python tools/drive_auto_build.py --resume <執行ID> --unattended
```

無人值守模式會向後端查詢有批次 ID 的請求結果。結果暫時查不到時先處理其他批次，下一次續跑再核對。舊腳本留下的來源不明批次沒有後端 ID，會保留在待核對清單；需要人工處理時可加 `--interactive`。

## ［4］補上跨批關聯

自動關聯模式會在資料表全部發布後，再比對一次專案中已發布的 Mapping。這一輪先用欄名線索找候選，再完整比對鍵值，因此不必在樣本中先看到共同值。目標欄位如果是已驗證的業務唯一鍵，就可用來建立關聯，即使圖譜用的是 `platform_id`。AI 無法確認語意、存在多個目標或鍵值未完整驗證時，會將候選略過並記錄理由。

舊任務已完成時，可直接補關聯：

```bash
python tools/drive_auto_build.py --resume <執行ID> --relations-only
```

這個指令只呼叫 SogaVKG API，不會連接 Drive 或重新上傳。若專案有草稿，先處理草稿再執行。報告存於工具狀態目錄的 `drive/relations/<執行ID>/`。

- **修正無法讀取的檔案**：修改同一份 Drive 原檔，再續跑。腳本會辨識內容變更，重新上傳尚未發布的批次需要的檔案。修改 XLSX 時請保留原工作表名稱和 Drive 檔案 ID。
- **關係待確認**：續跑會列出關係及理由。全部都成立時輸入 `yes`，有疑問就按 Enter 留待確認。其餘可處理的批次仍會繼續。
- **請求逾時或結果不明**：先到 SogaVKG 核對該批是否已發布。確認整批已發布才輸入 `published`；確認尚未發布才輸入 `retry`。
- **要建其他分類**：可重新掃描再選。相同服務網址、專案及 Drive 檔案 ID 若已出現在本機紀錄，腳本會列出對應執行 ID、已完成和待完成的檔案數，並為待完成的執行印出續跑指令。
- **舊來源已移除**：若後端明確回報 `AUTO_BUILD_SOURCE_NOT_FOUND`，腳本只清除回報的舊來源 ID，從 Drive 重新上傳並重試一次。其他 404 會顯示原因，請先確認專案與服務網址。

執行紀錄及掃描清單放在 `tools/auto_build_state/drive/`，不會加入版本控制。舊版放在 `~/.local/state/sogavkg-auto-build/` 的紀錄，會在第一次執行新版時自動複製過來，舊資料夾不會刪除。已發布的資料不會跟著 Drive 自動更新。這個工具也不會覆蓋既有 Mapping。
