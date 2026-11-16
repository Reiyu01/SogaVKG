開發者注意，使用前請先至/backend輸入
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
來獲取金鑰加密用
並於.env中輸入
SOGAVKG_TOKEN_ENCRYPTION_KEY={剛剛產生的金耀}

團隊邀請信需要設定 SMTP 寄信服務，未設定時系統會停用寄送，避免邀請被誤認為已送出：

```env
SOGAVKG_FRONTEND_URL=https://你的系統網址
SOGAVKG_SMTP_HOST=smtp.example.com
SOGAVKG_SMTP_PORT=465
SOGAVKG_SMTP_SSL=true
SOGAVKG_SMTP_STARTTLS=false
SOGAVKG_SMTP_USERNAME=寄件帳號
SOGAVKG_SMTP_PASSWORD=郵件服務密碼或應用程式密碼
SOGAVKG_SMTP_FROM=SogaVKG <no-reply@example.com>
```

使用 587 埠時，通常設定 `SOGAVKG_SMTP_SSL=false`、`SOGAVKG_SMTP_STARTTLS=true`。請將 SMTP 密碼放在伺服器的 `.env`，不要寫進前端或提交到 Git。
