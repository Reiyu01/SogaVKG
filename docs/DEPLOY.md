# 部署上線（Render + GitHub 自動部署）

SogaVKG 打包成一個 Docker 映像：前端（React）先建置成靜態檔，再由後端（FastAPI）在同一個網址提供，所以只需要部署一個服務。

## 一次性設定（約 10 分鐘）

1. 到 <https://render.com> 用 GitHub 帳號登入，授權 Render 讀取 `Reiyu01/SogaVKG`。
2. Dashboard 右上角 **New → Blueprint**，選這個 repo，Render 會讀取根目錄的 `render.yaml`。
3. Render 會要求填入以下幾個值（只填一次，之後存在 Render 上，不會進 git）：

   | 變數 | 說明 |
   | --- | --- |
   | `SOGAVKG_ADMIN_EMAIL` | 管理者登入 email |
   | `SOGAVKG_ADMIN_PASSWORD` | 管理者密碼，至少 12 字元 |
   | `SOGAVKG_TOKEN_ENCRYPTION_KEY` | 在自己電腦執行 `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` 產生，**請另外備份**，換掉會讓已儲存的來源密碼失效 |
   | `MY_MODEL_BASE_URL` / `MY_MODEL_NAME` / `MY_MODEL_API_KEY` | AI 查詢用的 OpenAI 相容模型；不用 AI 可留空 |

4. 按 **Apply**。第一次建置約 3–5 分鐘，完成後網址是 `https://sogavkg.onrender.com`（名稱被占用時 Render 會加後綴，以 Dashboard 顯示為準）。

## 之後怎麼更新

把程式 push（或 PR merge）到 `main` 即可。`render.yaml` 設定 `autoDeployTrigger: checksPass`：GitHub Actions 的 CI 全部通過後，Render 才會自動重新部署；CI 失敗就不會上線壞掉的版本。

## 資料存在哪裡

- 平台資料庫（SQLite）、上傳檔案、專案對應檔都存在 Render 的永久磁碟 `/var/lib/sogavkg`，重新部署不會遺失。
- 永久磁碟需要付費方案（Starter），以 Render 價格頁為準。免費方案沒有磁碟，每次重新部署資料會清空，不適合正式使用。
- 使用者變多時，可改用 PostgreSQL：在 Render 建一個 Postgres，把連線字串填到 `SOGAVKG_DATABASE_URL`（格式 `postgresql+psycopg://...`），並用 `backend/scripts/migrate_platform_state_to_postgres.py` 搬資料。

## 自訂網域（選用）

Render 服務頁 **Settings → Custom Domains** 加入網域並照指示設定 DNS。加好之後，到 **Environment** 加上 `SOGAVKG_PUBLIC_URL=https://你的網域`，讓登入 cookie、邀請信連結與 Google 授權回呼都使用新網域。

## 其他設定

- 網址相關的設定（`CORS_ALLOW_ORIGINS`、`SOGAVKG_FRONTEND_URL`、`SOGAVKG_API_BASE_URL`、`GOOGLE_OAUTH_REDIRECT_URI`）留空時，`deploy/start.sh` 會自動帶入 Render 的公開網址。
- Google 整合、寄信（SMTP）、Webhook 等選用功能，照 `backend/.env.example` 的變數名稱加到 Render 的 **Environment** 即可。

## 不用 Render 時

`Dockerfile` 在任何支援 Docker 的平台（Zeabur、Railway、Fly.io、自己的 VM）都能用：

```bash
docker build -t sogavkg .
docker run -p 8000:8000 -v sogavkg-data:/var/lib/sogavkg \
  -e SOGAVKG_ENV=production -e SOGAVKG_COOKIE_SECURE=true \
  -e SOGAVKG_PUBLIC_URL=https://你的網域 \
  -e SOGAVKG_DATA_DIR=/var/lib/sogavkg/data \
  -e SOGAVKG_PROJECT_MAPPING_DIR=/var/lib/sogavkg/projects \
  -e SOGAVKG_SQLITE_ALLOWED_ROOTS=/var/lib/sogavkg,/app/backend/data \
  -e SOGAVKG_ADMIN_EMAIL=... -e SOGAVKG_ADMIN_PASSWORD=... \
  -e SOGAVKG_TOKEN_ENCRYPTION_KEY=... sogavkg
```

正式環境要放在 HTTPS 後面（登入 cookie 設為 Secure）。
