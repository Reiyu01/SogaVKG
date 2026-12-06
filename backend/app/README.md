# 後端應用程式

## 概覽

`main.py` 是 FastAPI 入口。HTTP 請求經中介層與 API 路由進入服務，服務透過儲存庫和資料來源 Adapter 操作平台狀態及來源資料。 [main.py:app] [middleware.py:RequestBodyLimitMiddleware]

## 介面

- `app.main:app` 掛載登入、團隊、建置、查詢、通知、資源庫、文件流程和自動化路由，含 OAuth callback、Webhook 及外部 API。`GET /health` 回傳服務識別和 `status: ok`。 [main.py:app] [main.py:health]
- `RequestBodyLimitMiddleware` 檢查 `Content-Length` 和實際接收的本文大小。`configured_origins()` 讀取 `CORS_ALLOW_ORIGINS`，拆解逗號分隔的瀏覽器來源。 [middleware.py:RequestBodyLimitMiddleware] [main.py:configured_origins]
- [API 路由](./api/README.md) 處理 HTTP、請求驗證與存取權限。
- [服務](./services/README.md) 提供匯入、建置、語意查詢、圖譜、自動化與通知邏輯。
- [來源 Adapter](./adapters/README.md) 提供各來源共用的表格與資料列操作。
- [執行設定](./core/README.md) 定義資料和 Mapping 路徑。
- [儲存庫](./repositories/README.md) 管理 SQLite 平台中繼資料。
- [查詢模型](./schemas/README.md) 定義結構化語意查詢的 Pydantic 契約。
- [語意 Mapping](./semantic/README.md) 載入 Mapping 並產生模型描述與指紋。
- [自動化 worker](./workers/README.md) 以獨立程序執行排程和變更觸發流程。

## 不變條件

- 正式模式停用 OpenAPI 與互動式文件。啟動時先檢查 HTTPS Cookie、CORS、管理者憑證、Fernet 金鑰和 SQLite 來源路徑設定，通過後才執行管理者初始化。 [main.py:PRODUCTION_MODE] [main.py:app] [main.py:validate_production_config] [main.py:ensure_bootstrap_admin]
- 本文上限預設為 120 MiB，可設定為 1 至 512 MiB，無法解析的設定回到預設值。HTTP 本文長度欄位無法解析或超出上限時會回應 413，實際分段本文亦受同一上限限制。 [main.py:configured_max_request_bytes] [middleware.py:RequestBodyLimitMiddleware.__call__] [middleware.py:RequestBodyLimitMiddleware._send_413]

## 副作用

- API 入口在載入其他應用模組前，以 `backend/.env` 補上環境設定。啟動時可建立管理者，或將既有帳號啟用並升為管理者。 [main.py:app] [main.py:ensure_bootstrap_admin] [api/auth.py:bootstrap_admin]

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -v`。
