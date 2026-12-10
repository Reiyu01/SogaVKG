# SogaVKG 後端

## 概覽

後端以 FastAPI 提供資料來源建置、語意查詢與圖譜投影，以及團隊、文件流程和自動化等功能。API 與自動化背景程序各自啟動，共用平台資料庫（`SOGAVKG_DATABASE_URL` 指定的 PostgreSQL，未設定時為 SQLite 檔），結構由 Alembic（`migrations/`）管理。 [app/main.py:app] [app/workers/automation_worker.py:main] [app/workers/automation_worker.py:state]

## 子目錄與邊界

- [後端應用程式](./app/README.md) 包含 API 入口、中介層、服務、儲存庫、資料來源 Adapter 與背景程序。
- [舊版資料匯入腳本](./scripts/README.md) 整理 UCL 財產與借用 Excel，建立並回填示範 SQLite 資料庫。
- [校園資產示範](./data/demo_campus_assets.md) 附 `demo_campus_assets.db` 的重建用 SQL。另有 `postgres_lab_demo.sql`，提供可用 `asset_code` 對應 `lab.db` 的 PostgreSQL 維修單。 [data/demo_campus_assets.sql:assets] [data/postgres_lab_demo.sql:maintenance_tickets]
- [製造業供應鏈示範](./data/manufacturing_demo/README.md) 附 ERP SQLite、MES PostgreSQL 及 Mapping 範本設定。 [data/manufacturing_demo/erp.sqlite.sql:ft_demo_materials] [data/manufacturing_demo/mes.postgresql.sql:ft_demo_work_orders] [data/mapping_templates/manufacturing_supply_chain.yaml:manufacturing_supply_chain]

## 執行

開發環境使用 Python 3.12。由 `backend/` 安裝 `requirements.txt`，依 [.env.example](./.env.example) 設定 `.env`，再用 `uvicorn app.main:app --reload --port 8000` 啟動 API。正式部署使用 `pip install --require-hashes -r requirements.lock.txt` 安裝鎖定的依賴。啟動細節見[儲存庫快速開始](../README.md#快速開始)。 [app/main.py:app]

排程與資料變更觸發由獨立程序處理。在 `backend/` 執行 `python3 -m app.workers.automation_worker`。 [app/workers/automation_worker.py:main]

## 設定

### 憑證加密

使用需儲存憑證的資料來源或 Google OAuth 前，從已安裝後端依賴的環境產生 Fernet 金鑰，再將輸出填入 `backend/.env` 的 `SOGAVKG_TOKEN_ENCRYPTION_KEY`。已儲存的憑證須用相同金鑰解密。 [app/services/runtime_credentials.py:_fernet] [app/services/runtime_credentials.py:_decrypt] [app/services/automation_google.py:_fernet]

```bash
python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

### 團隊邀請信

團隊邀請信需要 SMTP。缺少 `SOGAVKG_SMTP_HOST` 或 `SOGAVKG_SMTP_FROM` 時，邀請端點回應 503。將寄信憑證保存在伺服器的 `backend/.env`。以下為 465 埠的設定格式。使用 587 埠時，通常設定 `SOGAVKG_SMTP_SSL=false` 與 `SOGAVKG_SMTP_STARTTLS=true`。 [app/api/teams.py:_send_invitations] [app/api/teams.py:invite_team_members]

```dotenv
SOGAVKG_FRONTEND_URL=https://sogavkg.example.com
SOGAVKG_SMTP_HOST=smtp.example.com
SOGAVKG_SMTP_PORT=465
SOGAVKG_SMTP_SSL=true
SOGAVKG_SMTP_STARTTLS=false
SOGAVKG_SMTP_USERNAME=寄件帳號
SOGAVKG_SMTP_PASSWORD=郵件服務密碼或應用程式密碼
SOGAVKG_SMTP_FROM=SogaVKG <no-reply@example.com>
```

## 驗證

- 從 `backend/` 執行 `python -m pytest -q`（需 `pytest`、`httpx`）。設定 `SOGAVKG_TEST_DATABASE_URL=postgresql+psycopg://…/sogavkg_test` 可對 PostgreSQL 跑同一套測試。
- 平台資料庫從 SQLite 搬到 PostgreSQL 的步驟見[儲存庫 README](../README.md#從既有-sqlite-搬到-postgresql)；完整技術總覽見 [docs/TECHNICAL_OVERVIEW.md](../docs/TECHNICAL_OVERVIEW.md)。
