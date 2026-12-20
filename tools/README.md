# 批次 Auto-build 工具

## Overview

兩支 Python 命令列工具透過專案的 Auto-build API 建立並發布 Mapping。Google Sheets 工具從清單選取線上試算表分頁，Drive 工具從資料夾下載 CSV 或 XLSX 後上傳快照。兩者以本機進度檔保存已知的來源 ID 和發布結果。使用前可參照 [Google Sheets 匯入操作手冊](./AUTO_BUILD_BULK_IMPORT.md)、[清單範本](./auto_build_manifest_template.csv)及 [Google Drive 建置操作手冊](./DRIVE_AUTO_BUILD.md)。

## Interface

- `python3 tools/bulk_auto_build.py <清單>` 接受 CSV、XLSX、XLSM，也可透過 `SOGAVKG_MANIFEST` 指定清單。`--resume <執行 ID>` 載入進度，可加 `--manifest <清單>` 重建待處理批次。`--batch-size` 預設 5，允許 1 至 20。`--timeout` 預設 600 秒，有效值至少 30 秒。可設定 `--credentials-dir`、`--include-samples` 和 `--auto-relations`。 [bulk_auto_build.py:main](./bulk_auto_build.py#L651) [bulk_auto_build.py:read_inventory](./bulk_auto_build.py#L62)
- `python3 tools/drive_auto_build.py` 掃描 `SOGAVKG_DRIVE_ROOT` 指定的資料夾。`--build <掃描 ID>` 選分類開始，`--resume <執行 ID>` 續跑。`--unattended` 自動選擇所有分類並啟用 `--auto-relations`。`--interactive` 可在續跑時恢復人工核對。`--resume <執行 ID> --relations-only` 只呼叫 SogaVKG 補上已發布資料表的關聯。 [drive_auto_build.py:configured_root](./drive_auto_build.py#L763) [drive_auto_build.py:main](./drive_auto_build.py#L815)
- 兩支工具共用 `SOGAVKG_BASE_URL`、`SOGAVKG_PROJECT_ID` 及專案 API Key 設定。`SOGAVKG_API_KEYS_JSON` 優先於 `SOGAVKG_API_KEY`。API 以 Bearer key 驗證 `ingestion:write`，入口為 `POST /api/v1/projects/{project_id}/auto-build`。Drive 另用 `GET /api/v1/projects/{project_id}/auto-build/attempts/{attempt_id}` 查詢批次結果，並用 `POST /api/v1/projects/{project_id}/auto-build/relations` 分頁補上關聯。 [bulk_auto_build.py:api_key_for](./bulk_auto_build.py#L171) [bulk_auto_build.py:api_base_url](./bulk_auto_build.py#L188) [builder.py:external_auto_build](../backend/app/api/builder.py#L1428) [builder.py:get_external_auto_build_attempt](../backend/app/api/builder.py#L1484) [builder.py:backfill_published_relations](../backend/app/api/builder.py#L1911)

## Invariants

- Google Sheets 依專案、主題和來源分組。`SOGAVKG_PROJECT_ID` 有值時覆寫清單專案，否則每列須提供 `project_id`。分頁留白代表該來源的全部分頁。批次按順序執行，每批最多 20 張工作表及 20 個來源。只在收到 `published` 後推進進度。 [bulk_auto_build.py:read_inventory](./bulk_auto_build.py#L62) [bulk_auto_build.py:expand_groups_with_tabs](./bulk_auto_build.py#L281) [bulk_auto_build.py:make_batches](./bulk_auto_build.py#L336) [bulk_auto_build.py:process_run](./bulk_auto_build.py#L459) [bulk_auto_build.py:new_run](./bulk_auto_build.py#L613)
- Drive 以第一層子資料夾分類，根目錄直屬檔案另成一類。同一分類的 CSV 與 XLSX 合併成批，每個 CSV 或工作表算一張表，每批預設最多 20 張表（`--batch-size`）與 50 MiB 原始檔案；XLSX 工作表數在下載後才確定，超出的檔案或工作表移到緊接的下一批。單檔最多 20 MiB。等待後端回應時在背景下載下一批。送出時要求後端修正空白或重複欄名（`header_policy: repair`）並略過無法處理的表（`on_table_error: skip`）；無人值守模式下被整批拒絕的批次會拆半重送，最後剩單一表仍失敗即略過。略過與欄名修正分別記錄在 `runs/<執行 ID>-skipped.csv` 與 `runs/<執行 ID>-header-repairs.csv`，`--retry-skipped` 會重新排入被略過的檔案或工作表。續跑沿用記錄中的專案及服務網址，只在檔案內容雜湊相同時沿用該來源 ID，並跳過已發布、已略過、已拆批及人工核對已發布的批次。 [drive_auto_build.py:scan_drive](./drive_auto_build.py#L147) [drive_auto_build.py:plan_batches](./drive_auto_build.py#L255) [drive_auto_build.py:Prefetcher](./drive_auto_build.py#L293) [drive_auto_build.py:assign_batch_tables](./drive_auto_build.py#L400) [drive_auto_build.py:prepare_batch_sources](./drive_auto_build.py#L449) [drive_auto_build.py:download_batch](./drive_auto_build.py#L502) [drive_auto_build.py:split_failed_batch](./drive_auto_build.py#L851) [drive_auto_build.py:write_reports](./drive_auto_build.py#L908) [drive_auto_build.py:iter_batches_to_run](./drive_auto_build.py#L978) [drive_auto_build.py:retry_skipped](./drive_auto_build.py#L1086) [drive_auto_build.py:main](./drive_auto_build.py#L1171)
- 樣本值預設不交給 AI。Sheets 建立新執行或以 `--manifest` 重建批次時，可透過 `--include-samples` 或清單的 `include_samples` 開啟。Drive 可在建置或續跑時加 `--include-samples`。一般建置若收到 `review_required`，該批次需要人工確認。兩個工具都以 `confirmed_relation_ids` 送出核准結果。`--auto-relations` 將候選交由後端驗證，Drive 在所有批次發布後再探索跨批關聯。 [bulk_auto_build.py:process_run](./bulk_auto_build.py#L492) [bulk_auto_build.py:new_run](./bulk_auto_build.py#L613) [bulk_auto_build.py:main](./bulk_auto_build.py#L675) [drive_auto_build.py:review_confirmations](./drive_auto_build.py#L534) [drive_auto_build.py:run_batches](./drive_auto_build.py#L752) [drive_auto_build.py:main](./drive_auto_build.py#L879) [builder.py:_external_auto_build](../backend/app/api/builder.py#L1497)

## Side Effects

- Sheets 探索分頁與 Drive 掃描及下載分別採用 `spreadsheets.readonly` 和 `drive.readonly`。建立全新 Sheets 來源會把 Service Account JSON 送給 SogaVKG，重用來源時傳 `source_id`。Drive 只在本機用 Service Account 登入 Google，建置時上傳檔案內容或重用來源 ID。API 可能先登錄來源，再回覆需調整資料或確認關係。 [bulk_auto_build.py:discover_spreadsheet](./bulk_auto_build.py#L252) [bulk_auto_build.py:api_source](./bulk_auto_build.py#L354) [drive_auto_build.py:open_drive](./drive_auto_build.py#L107) [drive_auto_build.py:prepare_sources](./drive_auto_build.py#L294) [drive_auto_build.py:prepare_workbook](./drive_auto_build.py#L360) [builder.py:_external_auto_build](../backend/app/api/builder.py#L1549)
- 本機狀態根目錄為 `tools/auto_build_state/`（已列入 `.gitignore`）。`tools/auto_build_state/` 尚不存在而舊位置 `~/.local/state/sogavkg-auto-build/`（或 `XDG_STATE_HOME` 底下）有紀錄時，第一次執行會整份複製過來，舊資料夾保留。Sheets 寫入 `runs/<執行 ID>.json`。Drive 將掃描 JSON 與 CSV 清單寫入 `drive/scans/`，將建置紀錄寫入 `drive/runs/`，將補關聯報告寫入 `drive/relations/<執行 ID>/`，並用 `drive/build.lock` 避免同一狀態目錄內的建置重疊執行。 [bulk_auto_build.py:state_root](./bulk_auto_build.py#L151) [bulk_auto_build.py:atomic_write_json](./bulk_auto_build.py#L156) [bulk_auto_build.py:save_state](./bulk_auto_build.py#L448) [drive_auto_build.py:RUN_ROOT](./drive_auto_build.py#L38) [drive_auto_build.py:build_lock](./drive_auto_build.py#L60) [drive_auto_build.py:write_inventory](./drive_auto_build.py#L192) [drive_auto_build.py:run_relation_backfill](./drive_auto_build.py#L642)

## 續跑限制

- Sheets 的一般 `--resume` 直接使用進度檔。指定 `--manifest` 時，程式保留已完成批次，並附加新清單排出的全部批次，沒有按已發布工作表去重。用修正版清單續跑時，清單應只列未完成的工作表。 [bulk_auto_build.py:main](./bulk_auto_build.py#L666)
- Sheets 的連線重試未附 `Idempotency-Key`，中斷後若缺少新來源 ID，後續 `--resume` 會停下等待核對。Drive 無人值守模式會在送出前保存批次 ID 與請求雜湊。查到後端結果時沿用回執，後端明確回報查無該批次時，只在請求雜湊相同時重送原批次。 [bulk_auto_build.py:request_auto_build](./bulk_auto_build.py#L195) [bulk_auto_build.py:process_run](./bulk_auto_build.py#L479) [drive_auto_build.py:execute_batch](./drive_auto_build.py#L600) [drive_auto_build.py:run_batches](./drive_auto_build.py#L705)

## Verification

從儲存庫根目錄檢查兩支 CLI 的參數。後端批次建置測試涵蓋多來源發布及並行編輯衝突；`test_auto_build_skip.py` 涵蓋欄名修正與略過，`test_drive_auto_build_cli.py` 以假 Drive 跑 CLI 的合批、拆批、略過與重試。

```bash
python3 tools/bulk_auto_build.py --help
python3 tools/drive_auto_build.py --help
cd backend
PYTHONPATH=. python3 -m unittest tests.test_batch_build tests.test_auto_build_skip tests.test_drive_auto_build_cli -v
```
