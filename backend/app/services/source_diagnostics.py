"""Provider-neutral, safe diagnostics for source connection and schema errors.

New source adapters can either raise ``SourceAccessError`` with a stable code,
or register a classifier with ``register_source_error_classifier``.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass
from typing import Callable

from fastapi import HTTPException

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SourceDiagnostic:
    code: str
    message: str
    action: str
    retryable: bool = False
    http_status: int = 400

    def as_detail(self) -> dict:
        return asdict(self)


class SourceAccessError(Exception):
    """Adapter-raised error already classified into a safe user message."""

    def __init__(self, diagnostic: SourceDiagnostic):
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


ErrorClassifier = Callable[[Exception], SourceDiagnostic | None]
_CLASSIFIERS: dict[str, ErrorClassifier] = {}


def register_source_error_classifier(source_type: str, classifier: ErrorClassifier) -> None:
    """Register a provider-specific classifier when adding a new Adapter."""
    _CLASSIFIERS[source_type] = classifier


def _http_status(error: Exception) -> int | None:
    response = getattr(error, "response", None)
    for value in (getattr(response, "status_code", None), getattr(error, "status_code", None), getattr(error, "code", None)):
        try:
            status = int(value)
        except (TypeError, ValueError):
            continue
        if 100 <= status <= 599:
            return status
    return None


def _message(error: Exception) -> str:
    return str(error).casefold()


def _credential_setup(error: Exception) -> SourceDiagnostic | None:
    message = _message(error)
    if "sogavkg_token_encryption_key" in message and ("設定" in message or "set " in message or "must be" in message):
        return SourceDiagnostic("CREDENTIAL_ENCRYPTION_KEY_MISSING", "伺服器尚未設定憑證加密金鑰。", "請管理者在後端設定 SOGAVKG_TOKEN_ENCRYPTION_KEY 並重啟服務。", http_status=503)
    if "無法解密" in message or "cannot decrypt" in message or "invalidtoken" in message:
        return SourceDiagnostic("CREDENTIAL_DECRYPTION_FAILED", "已保存的來源憑證無法解密。", "請確認伺服器仍使用保存憑證時的同一把加密金鑰；若金鑰已遺失，請重新設定來源憑證。", http_status=503)
    if "沒有已保存的連線憑證" in message or "no saved password" in message or "no saved credential" in message:
        return SourceDiagnostic("SOURCE_CREDENTIAL_MISSING", "此資料來源尚未保存連線憑證。", "請在來源設定中輸入密碼或上傳憑證後，再重新檢查。")
    if "service account json 尚未設定" in message or "未能從已保存憑證讀取" in message:
        return SourceDiagnostic("SOURCE_CREDENTIAL_MISSING", "此 Google 試算表來源沒有可讀取的 Service Account 憑證。", "請重新上傳 Service Account JSON 並儲存來源；若使用共用憑證，請確認所選來源已保存憑證。")
    if "credential_ref" in message and ("環境變數未設定" in message or "environment variable is not set" in message):
        return SourceDiagnostic("SOURCE_CREDENTIAL_REFERENCE_INVALID", "Google 憑證參照指向的後端環境變數不存在或未設定。", "請確認 credential_ref 填的是後端環境變數名稱，且後端已載入該變數。")
    if "credential_ref" in message and "does not contain valid json" in message:
        return SourceDiagnostic("SOURCE_CREDENTIAL_REFERENCE_INVALID", "credential_ref 指向的環境變數內容不是有效的 Service Account JSON。", "請確認環境變數值是完整的 Service Account JSON；若直接上傳 JSON，請清空 credential_ref。")
    if "credential_ref" in message and ("environment" in message or "環境變數" in message):
        return SourceDiagnostic("SOURCE_CREDENTIAL_REFERENCE_INVALID", "來源憑證參照未解析到有效的後端環境變數。", "請確認 credential_ref 是後端環境變數名稱，且該變數已設定。")
    return None


def _postgresql(error: Exception) -> SourceDiagnostic | None:
    sqlstate = getattr(error, "sqlstate", None)
    message = _message(error)
    if sqlstate == "28P01" or "password authentication failed" in message:
        return SourceDiagnostic("SOURCE_AUTH_FAILED", "PostgreSQL 拒絕此帳號的密碼。", "請確認資料庫帳號與密碼；若使用 Docker，既有資料目錄不會因修改 POSTGRES_PASSWORD 而更新密碼。")
    if sqlstate == "3D000" or "database" in message and "does not exist" in message:
        return SourceDiagnostic("SOURCE_DATABASE_NOT_FOUND", "找不到指定的 PostgreSQL 資料庫。", "請確認 Database 名稱，並確認該資料庫已建立。")
    if sqlstate == "42501" or "permission denied" in message or "insufficient privilege" in message:
        return SourceDiagnostic("SOURCE_PERMISSION_DENIED", "資料庫帳號已連線，但沒有讀取所需資料表或 Schema 的權限。", "請授予此帳號讀取目標 Schema、資料表結構及資料的權限。")
    if sqlstate == "42P01" or "relation" in message and "does not exist" in message:
        return SourceDiagnostic("SOURCE_TABLE_NOT_FOUND", "PostgreSQL 找不到指定資料表。", "請確認資料表名稱、Schema，以及 Mapping 指向的資料表是否正確。")
    if sqlstate == "3F000" or "schema" in message and "does not exist" in message:
        return SourceDiagnostic("SOURCE_SCHEMA_NOT_FOUND", "PostgreSQL 找不到指定 Schema。", "請確認資料表所在 Schema，並確認來源設定使用正確的 Schema。")
    if "no pg_hba.conf entry" in message:
        return SourceDiagnostic("SOURCE_HOST_NOT_ALLOWED", "PostgreSQL 未允許此應用伺服器的主機連線。", "請在 PostgreSQL 主機設定允許應用伺服器 IP 的 pg_hba.conf 規則，並確認防火牆放行連接埠。")
    if "could not translate host name" in message or "name or service not known" in message or "temporary failure in name resolution" in message:
        return SourceDiagnostic("SOURCE_HOST_NOT_FOUND", "無法解析 PostgreSQL 主機名稱。", "請確認 Host 拼寫正確；Docker 網路中的服務名稱只能在相同 Docker 網路內使用。")
    if "connection refused" in message or "network is unreachable" in message or "no route to host" in message:
        return SourceDiagnostic("SOURCE_CONNECTION_REFUSED", "PostgreSQL 主機拒絕連線。", "請確認 PostgreSQL 正在執行、連接埠正確，且服務有監聽外部連線。", retryable=True, http_status=502)
    if "timed out" in message or "timeout" in message:
        return SourceDiagnostic("SOURCE_CONNECTION_TIMEOUT", "連線 PostgreSQL 逾時。", "請確認網路路由、防火牆及 PostgreSQL 主機狀態後重試。", retryable=True, http_status=504)
    if "ssl" in message and any(word in message for word in ("certificate", "verify", "handshake")):
        return SourceDiagnostic("SOURCE_TLS_FAILED", "PostgreSQL TLS 憑證驗證失敗。", "請確認資料庫 TLS 憑證與伺服器 SSL 設定。")
    if isinstance(sqlstate, str) and sqlstate.startswith("08"):
        return SourceDiagnostic("SOURCE_CONNECTION_FAILED", "無法建立 PostgreSQL 連線。", "請確認 Host、Port、網路、防火牆及資料庫服務狀態。", retryable=True, http_status=502)
    return None


def _google_sheets(error: Exception) -> SourceDiagnostic | None:
    status = _http_status(error)
    message = _message(error)
    if status == 429 or "quota exceeded" in message or "read requests per minute" in message or "resource_exhausted" in message:
        return SourceDiagnostic("SOURCE_RATE_LIMITED", "Google 暫時限制了試算表讀取頻率。", "請稍候再試；避免短時間重複讀取或同時驗證多個工作表。", retryable=True, http_status=429)
    if status == 401 or "invalid_grant" in message or "unauthorized" in message or "invalid credentials" in message:
        return SourceDiagnostic("SOURCE_AUTH_FAILED", "Google Service Account 憑證無效或已失效。", "請確認上傳的是有效的 Service Account JSON，並重新保存憑證。")
    if status == 404 or "spreadsheetnotfound" in message or "file not found" in message:
        return SourceDiagnostic("SOURCE_NOT_FOUND", "Google Drive 找不到這份試算表。", "請確認試算表 ID 正確，且檔案已分享給 Service Account 的 client_email。")
    if status == 403 or "permission" in message or "not have permission" in message or "access denied" in message:
        return SourceDiagnostic("SOURCE_PERMISSION_DENIED", "Service Account 沒有讀取此 Google 試算表的權限。", "請將檔案分享給憑證中的 client_email，並確認 Google Sheets API 與 Drive API 已啟用。")
    if "must not be an office file" in message or "not supported for this document" in message:
        return SourceDiagnostic("SOURCE_FORMAT_UNSUPPORTED", "Google Drive 不支援以此方式讀取 Office 檔案。", "請將檔案轉成 Google 試算表，或改用資料導入上傳 Excel 檔。")
    return None


def _sqlite(error: Exception) -> SourceDiagnostic | None:
    message = _message(error)
    if "unable to open database file" in message or "no such file or directory" in message:
        return SourceDiagnostic("SOURCE_FILE_NOT_FOUND", "找不到 SQLite 資料庫檔案，或後端無法讀取該路徑。", "請確認檔案存在於後端主機，並檢查路徑與檔案讀取權限。")
    if "no such table" in message:
        return SourceDiagnostic("SOURCE_TABLE_NOT_FOUND", "SQLite 資料庫中找不到指定資料表。", "請確認資料表名稱及目前選取的資料庫檔案。")
    if "database is locked" in message:
        return SourceDiagnostic("SOURCE_TEMPORARILY_BUSY", "SQLite 資料庫目前正在處理其他寫入。", "稍候片刻後重試。", retryable=True, http_status=503)
    if "malformed" in message or "not a database" in message:
        return SourceDiagnostic("SOURCE_FILE_INVALID", "SQLite 檔案格式錯誤或檔案已損毀。", "請確認選取的是有效的 SQLite 資料庫檔案。")
    return None


def _uploaded_file(error: Exception) -> SourceDiagnostic | None:
    if isinstance(error, FileNotFoundError):
        return SourceDiagnostic("SOURCE_FILE_NOT_FOUND", "找不到已上傳的檔案。", "請重新上傳檔案後再試。")
    upload_error_code = getattr(error, "upload_error_code", None)
    sheet_name = getattr(error, "sheet_name", None)
    sheet_label = f"工作表「{sheet_name}」" if sheet_name else "指定的工作表"
    if upload_error_code == "unsupported_format":
        return SourceDiagnostic("SOURCE_FILE_UNSUPPORTED_FORMAT", "不支援此上傳檔案格式。", "請使用 CSV、TSV 或 XLSX 檔案；舊版 XLS 請先另存為 XLSX。")
    if upload_error_code == "unsupported_encoding":
        return SourceDiagnostic("SOURCE_FILE_ENCODING_UNSUPPORTED", "無法判讀 CSV／TSV 的文字編碼。", "請將檔案另存為 UTF-8 CSV；也支援 Big5／CP950，以及含 BOM 的 UTF-16。")
    if upload_error_code == "malformed_rows":
        return SourceDiagnostic("SOURCE_FILE_ROWS_INVALID", "CSV／TSV 的部分資料列格式不一致或引號未配對。", "請確認每列欄數一致，文字中的逗號或換行有正確使用雙引號，再重新匯出。")
    if upload_error_code == "empty_file":
        return SourceDiagnostic("SOURCE_FILE_EMPTY", "檔案沒有可讀取的欄名或資料列。", "請確認檔案至少包含一列欄名及資料。")
    if upload_error_code == "missing_header":
        return SourceDiagnostic("SOURCE_FILE_HEADER_MISSING", "找不到可讀取的欄名列。", "請確認第一個非空白資料列是欄名，且檔案不是只有標題或說明文字。")
    if upload_error_code == "invalid_workbook":
        return SourceDiagnostic("SOURCE_FILE_WORKBOOK_INVALID", "XLSX 活頁簿無法開啟，或檔案已損毀／加密。", "請確認檔案確實是有效的 .xlsx，並取消密碼保護後重新上傳。")
    if upload_error_code == "no_worksheets":
        return SourceDiagnostic("SOURCE_FILE_NO_WORKSHEETS", "XLSX 活頁簿中沒有可讀取的工作表。", "請確認活頁簿至少有一個工作表，且其中包含表格資料。")
    if upload_error_code == "worksheet_not_found":
        return SourceDiagnostic("SOURCE_FILE_WORKSHEET_NOT_FOUND", f"找不到{sheet_label}。", "請重新載入檔案中的工作表清單，並選擇仍存在的工作表。")
    if upload_error_code == "worksheet_unreadable":
        return SourceDiagnostic("SOURCE_FILE_WORKSHEET_INVALID", f"{sheet_label}無法解析。", "請檢查工作表是否損毀、含不支援的儲存格內容，或欄名上方有合併標題列。")
    if upload_error_code:
        return SourceDiagnostic("SOURCE_FILE_INVALID", "上傳檔案無法解析。", "請確認檔案是有效的 CSV、TSV 或 XLSX；若仍失敗，請提供錯誤參考編號給管理者查詢解析階段。")
    message = _message(error)
    if any(word in message for word in ("duplicate", "空白", "header", "欄名")):
        return SourceDiagnostic("SOURCE_FILE_HEADER_INVALID", "檔案的欄名列有空白或重複欄名。", "請確認第一列是欄名，欄名不可空白或重複；若 XLSX 前方有標題列，請先移除或將欄名移到第一列。")
    if any(word in message for word in ("unsupported file", "could not parse", "worksheet", "encoding")):
        return SourceDiagnostic("SOURCE_FILE_INVALID", "上傳檔案無法解析。", "請確認檔案是有效的 CSV、TSV 或 XLSX；若仍失敗，請提供錯誤參考編號給管理者查詢解析階段。")
    return None


def _http_json(error: Exception) -> SourceDiagnostic | None:
    status = _http_status(error)
    message = _message(error)
    if status and 300 <= status < 400:
        return SourceDiagnostic("HTTP_JSON_REDIRECT_BLOCKED", "HTTP JSON API 要求轉址，但平台不會跟隨 API 轉址。", "請將 Base URL 或資源路徑改為最終 HTTPS 端點。")
    if status == 401:
        return SourceDiagnostic("HTTP_JSON_AUTH_FAILED", "HTTP JSON API 拒絕此憑證。", "請確認 Token、API Key 或 Basic 帳密，並確認憑證仍有效。", http_status=401)
    if status == 403:
        return SourceDiagnostic("HTTP_JSON_PERMISSION_DENIED", "HTTP JSON API 憑證沒有讀取此資源的權限。", "請授予憑證讀取目標 API 資源的權限。", http_status=403)
    if status == 404:
        return SourceDiagnostic("HTTP_JSON_ENDPOINT_NOT_FOUND", "HTTP JSON API 找不到設定的端點。", "請確認 Base URL、資源路徑及 API 版本。", http_status=404)
    if status and 400 <= status < 500 and status not in {401, 403, 404, 429}:
        return SourceDiagnostic("HTTP_JSON_REQUEST_REJECTED", "HTTP JSON API 拒絕此請求或查詢參數。", "請確認端點要求的固定查詢參數、欄位對應與分頁參數。", http_status=400)
    if status == 429:
        return SourceDiagnostic("HTTP_JSON_RATE_LIMITED", "HTTP JSON API 暫時限制請求頻率。", "請稍候重試，並確認來源 API 的配額與速率限制。", retryable=True, http_status=429)
    if status and status >= 500:
        return SourceDiagnostic("HTTP_JSON_UPSTREAM_FAILED", "HTTP JSON API 暫時無法處理請求。", "請確認來源服務狀態後重試。", retryable=True, http_status=502)
    if "timed out" in message or "timeout" in message:
        return SourceDiagnostic("HTTP_JSON_TIMEOUT", "HTTP JSON API 回應逾時。", "請確認 API 主機狀態與網路連線後重試。", retryable=True, http_status=504)
    if "content-type" in message or "json" in message and "decode" in message or type(error).__name__ == "JSONDecodeError":
        return SourceDiagnostic("HTTP_JSON_INVALID_RESPONSE", "HTTP JSON API 回傳內容不是有效 JSON。", "請確認端點回傳 application/json，且 records_path 指向資料列陣列。")
    if "公開 HTTPS 主機" in str(error) or "metadata" in message or "private network" in message:
        return SourceDiagnostic("HTTP_JSON_TARGET_BLOCKED", "HTTP JSON API 目標不在允許的公開 HTTPS 網路範圍。", "請確認 Base URL 使用公開網域，且未指向本機、私有網路或雲端 metadata 位址。")
    if "records_path" in message or "json 陣列" in message:
        return SourceDiagnostic("HTTP_JSON_RECORD_PATH_INVALID", "API 回應中的資料列路徑設定不正確。", "請調整 records_path，讓它指向 JSON 陣列；根陣列請留白。")
    if "name or service not known" in message or "getaddrinfo failed" in message or "nodename nor servname" in message:
        return SourceDiagnostic("HTTP_JSON_HOST_NOT_FOUND", "無法解析 HTTP JSON API 主機名稱。", "請確認 Base URL 網域拼寫正確，且後端主機可連線至該網域。")
    if "connection refused" in message or "network is unreachable" in message or "connecterror" in message:
        return SourceDiagnostic("HTTP_JSON_CONNECTION_FAILED", "無法連線至 HTTP JSON API。", "請確認 API 主機可由 SogaVKG 後端連線，且 HTTPS 服務正常。", retryable=True, http_status=502)
    if "ssl" in message or "tls" in message or "certificate verify failed" in message:
        return SourceDiagnostic("HTTP_JSON_TLS_FAILED", "HTTP JSON API 的 TLS 憑證驗證失敗。", "請確認 API 網域與 TLS 憑證有效；平台不會停用憑證驗證。")
    return None


register_source_error_classifier("postgresql", _postgresql)
register_source_error_classifier("google_sheets", _google_sheets)
register_source_error_classifier("sqlite", _sqlite)
register_source_error_classifier("uploaded_file", _uploaded_file)
register_source_error_classifier("prepared_dataset", _uploaded_file)
register_source_error_classifier("http_json", _http_json)


def diagnose_source_error(source_type: str | None, error: Exception) -> SourceDiagnostic:
    if isinstance(error, SourceAccessError):
        return error.diagnostic
    for classifier in (_credential_setup, _CLASSIFIERS.get(source_type or "")):
        if classifier:
            diagnostic = classifier(error)
            if diagnostic:
                return diagnostic
    if isinstance(error, TimeoutError):
        return SourceDiagnostic("SOURCE_CONNECTION_TIMEOUT", "連線逾時。", "請確認來源服務與網路狀態後重試。", retryable=True, http_status=504)
    if isinstance(error, PermissionError):
        return SourceDiagnostic("SOURCE_PERMISSION_DENIED", "目前帳號沒有讀取來源的權限。", "請確認來源帳號的讀取權限。")
    message = _message(error)
    if any(term in message for term in ("source profile is unavailable", "unavailable source profile", "source is unavailable", "source profile not found", "來源已移除", "來源設定不存在")):
        return SourceDiagnostic("SOURCE_PROFILE_UNAVAILABLE", "Mapping 指向的資料來源已不存在或已停用。", "請在專案中重新選取有效資料來源，或更新該 Entity 的 Mapping。", http_status=409)
    if isinstance(error, (FileNotFoundError, OSError)) and source_type in {"sqlite", "uploaded_file", "prepared_dataset"}:
        return SourceDiagnostic("SOURCE_FILE_NOT_FOUND", "找不到來源檔案，或後端無法讀取該路徑。", "請確認檔案存在於後端主機，並檢查路徑與讀取權限。")
    if isinstance(error, (ValueError, KeyError)):
        return SourceDiagnostic("SOURCE_CONFIGURATION_INVALID", "資料來源設定不完整或格式不正確。", "請檢查來源類型要求的欄位、連線資訊與憑證格式。")
    return SourceDiagnostic("SOURCE_ACCESS_FAILED", "無法讀取資料來源。", "請檢查連線設定與來源服務狀態；若問題持續，請提供後端錯誤代碼給管理者。", retryable=True, http_status=502)


def source_error_http_exception(source_type: str | None, error: Exception, *, prefix: str | None = None) -> HTTPException:
    diagnostic = diagnose_source_error(source_type, error)
    detail = diagnostic.as_detail()
    error_id = uuid.uuid4().hex[:12]
    detail["error_id"] = error_id
    if prefix:
        detail["message"] = f"{prefix}：{detail['message']}"
    upload_error_code = getattr(error, "upload_error_code", "-")
    logger.warning(
        "Source operation failed id=%s source_type=%s code=%s exception=%s parser_reason=%s",
        error_id,
        source_type or "unknown",
        diagnostic.code,
        type(error).__name__,
        upload_error_code,
    )
    return HTTPException(status_code=diagnostic.http_status, detail=detail)


def inspect_source_schema(source_type: str, config: dict):
    """Shared schema-inspection boundary used by all source connection flows."""
    from app.adapters.source_adapter import create_source_adapter

    try:
        return create_source_adapter(source_type, config).inspect_schema()
    except Exception as error:
        raise source_error_http_exception(source_type, error, prefix="讀取 Schema 失敗") from error
