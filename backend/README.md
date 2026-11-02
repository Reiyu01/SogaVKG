開發者注意，使用前請先至/backend輸入
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
來獲取金鑰加密用
並於.env中輸入
SOGAVKG_TOKEN_ENCRYPTION_KEY={剛剛產生的金耀}
