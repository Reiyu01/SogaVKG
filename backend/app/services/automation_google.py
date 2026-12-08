"""Project-scoped Google OAuth and narrow Google API connectors."""

import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen

from cryptography.fernet import Fernet, InvalidToken

from app.repositories.platform_state import PlatformStateRepository
from app.core.config import PLATFORM_STATE_DATABASE_URL

state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)
GOOGLE_SCOPES = {
    "gmail": "https://www.googleapis.com/auth/gmail.send",
    "sheets": "https://www.googleapis.com/auth/spreadsheets.readonly",
    "calendar": "https://www.googleapis.com/auth/calendar.events",
}


def _fernet() -> Fernet:
    key = os.getenv("SOGAVKG_TOKEN_ENCRYPTION_KEY", "")
    if not key:
        raise RuntimeError("Set SOGAVKG_TOKEN_ENCRYPTION_KEY before connecting Google accounts")
    try:
        return Fernet(key.encode())
    except Exception as error:
        raise RuntimeError("SOGAVKG_TOKEN_ENCRYPTION_KEY must be a Fernet URL-safe base64 key") from error


def _oauth_config() -> tuple[str, str, str]:
    client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "")
    client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "")
    redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "")
    if not client_id or not client_secret or not redirect_uri:
        raise RuntimeError("Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET and GOOGLE_OAUTH_REDIRECT_URI")
    _fernet()
    return client_id, client_secret, redirect_uri


def authorization_url(project_id: str, user_id: str, connectors: list[str]) -> str:
    client_id, _, redirect_uri = _oauth_config()
    if not connectors or any(item not in GOOGLE_SCOPES for item in connectors):
        raise ValueError("Choose one or more supported Google connectors")
    scopes = ["openid", "email", *[GOOGLE_SCOPES[item] for item in dict.fromkeys(connectors)]]
    token = secrets.token_urlsafe(36)
    state.save_google_oauth_state(hashlib.sha256(token.encode()).hexdigest(), project_id, user_id, scopes, (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(scopes), "access_type": "offline", "prompt": "consent",
        "include_granted_scopes": "true", "state": token,
    })


def complete_authorization(project_id: str | None, user_id: str, code: str, state_token: str) -> dict:
    client_id, client_secret, redirect_uri = _oauth_config()
    oauth_state = state.consume_google_oauth_state(hashlib.sha256(state_token.encode()).hexdigest())
    if not oauth_state or (project_id and oauth_state["project_id"] != project_id) or oauth_state["user_id"] != user_id:
        raise ValueError("Google OAuth state is invalid, expired, or belongs to another user/project")
    project_id = oauth_state["project_id"]
    response = _post_form("https://oauth2.googleapis.com/token", {
        "code": code, "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code",
    })
    refresh_token = response.get("refresh_token")
    existing = state.get_google_connection(project_id, user_id)
    if not refresh_token and existing:
        refresh_token = _fernet().decrypt(existing["refresh_token_encrypted"].encode()).decode()
    if not refresh_token:
        raise ValueError("Google did not return a refresh token; remove the existing app authorization and reconnect")
    user_info = _get_json("https://openidconnect.googleapis.com/v1/userinfo", response["access_token"])
    merged_scopes = sorted(set(oauth_state["scopes"]) | set(existing.get("scopes", []) if existing else []))
    state.save_google_connection({
        "project_id": project_id, "user_id": user_id, "account_email": user_info.get("email"),
        "scopes": merged_scopes, "refresh_token_encrypted": _fernet().encrypt(refresh_token.encode()).decode(),
    })
    return {"project_id": project_id, "email": user_info.get("email"), "scopes": merged_scopes}


def pending_authorization(state_token: str) -> dict | None:
    return state.get_google_oauth_state(hashlib.sha256(state_token.encode()).hexdigest())


def connection_status(project_id: str, user_id: str) -> dict:
    connection = state.get_google_connection(project_id, user_id)
    if not connection:
        return {"connected": False, "email": None, "scopes": []}
    return {"connected": True, "email": connection.get("account_email"), "scopes": connection.get("scopes", [])}


def disconnect(project_id: str, user_id: str) -> bool:
    connection = state.get_google_connection(project_id, user_id)
    if connection:
        try:
            refresh_token = _fernet().decrypt(connection["refresh_token_encrypted"].encode()).decode()
            request = Request("https://oauth2.googleapis.com/revoke", data=urlencode({"token": refresh_token}).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
            with urlopen(request, timeout=10):
                pass
        except Exception:
            # Local credential deletion remains authoritative if Google's
            # revocation endpoint is temporarily unavailable.
            pass
    return state.delete_google_connection(project_id, user_id)


def access_token(project_id: str, user_id: str, required_scope: str) -> str:
    connection = state.get_google_connection(project_id, user_id)
    if not connection:
        raise RuntimeError("Connect a Google account in this project before running the Google API node")
    if required_scope not in connection["scopes"]:
        raise RuntimeError("The connected Google account lacks the scope needed by this node; reconnect and grant access")
    client_id, client_secret, _ = _oauth_config()
    refresh_token = _fernet().decrypt(connection["refresh_token_encrypted"].encode()).decode()
    response = _post_form("https://oauth2.googleapis.com/token", {
        "client_id": client_id, "client_secret": client_secret,
        "refresh_token": refresh_token, "grant_type": "refresh_token",
    })
    return response["access_token"]


def gmail_send(project_id: str, user_id: str, *, to: str, subject: str, body: str) -> dict:
    import base64
    from email.message import EmailMessage

    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject[:500]
    message.set_content(body[:10000])
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode().rstrip("=")
    token = access_token(project_id, user_id, GOOGLE_SCOPES["gmail"])
    return _post_json("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {"raw": raw}, token)


def sheets_read(project_id: str, user_id: str, spreadsheet_id: str, range_name: str) -> list[dict]:
    if not spreadsheet_id or len(spreadsheet_id) > 200 or not range_name or len(range_name) > 300:
        raise ValueError("Google Sheets node needs a valid spreadsheet ID and range")
    match = re.search(r"\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)$", range_name.upper())
    if not match:
        raise ValueError("Use a bounded Google Sheets range such as Sheet1!A1:F100")
    start_row, end_row = int(match.group(2)), int(match.group(4))
    def column_number(value: str) -> int:
        number = 0
        for character in value:
            number = number * 26 + ord(character) - 64
        return number
    if start_row < 1 or end_row < start_row or end_row > 5000 or column_number(match.group(3)) - column_number(match.group(1)) > 100:
        raise ValueError("Google Sheets range must stay within 5000 rows and 100 columns")
    token = access_token(project_id, user_id, GOOGLE_SCOPES["sheets"])
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{quote(spreadsheet_id, safe='')}/values/{quote(range_name, safe='!:$') }?majorDimension=ROWS"
    values = _get_json(url, token).get("values", [])
    if not values:
        return []
    headers = [str(item).strip() for item in values[0]]
    if not headers or any(not item for item in headers) or len(set(headers)) != len(headers):
        raise ValueError("Google Sheets header row must contain unique, non-empty names")
    return [dict(zip(headers, [*row, *([None] * max(0, len(headers) - len(row)))])) for row in values[1:MAX_ROWS + 1]]


def calendar_create_event(project_id: str, user_id: str, event: dict) -> dict:
    token = access_token(project_id, user_id, GOOGLE_SCOPES["calendar"])
    event = dict(event)
    calendar_id = quote(str(event.pop("calendar_id", None) or "primary"), safe="")
    return _post_json(f"https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events", event, token)


MAX_ROWS = 500


def _post_form(url: str, data: dict) -> dict:
    return _request_json(Request(url, data=urlencode(data).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST"))


def _post_json(url: str, data: dict, token: str) -> dict:
    return _request_json(Request(url, data=json.dumps(data).encode(), headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST"))


def _get_json(url: str, token: str) -> dict:
    return _request_json(Request(url, headers={"Authorization": f"Bearer {token}"}))


def _request_json(request: Request) -> dict:
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode())
    except Exception as error:
        detail = getattr(error, "read", lambda: b"")()
        try:
            message = json.loads(detail.decode()).get("error", {}).get("message", str(error)) if detail else str(error)
        except (ValueError, AttributeError):
            message = str(error)
        raise RuntimeError(f"Google API request failed: {message[:400]}") from error
