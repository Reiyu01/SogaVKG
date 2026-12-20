from dotenv import load_dotenv
from pathlib import Path
import os

# Resolve credentials relative to the backend itself, rather than the shell's
# current directory.  This keeps source credential references working whether
# uvicorn is launched from `backend/` or from the repository root.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from fastapi import FastAPI
from app.api.builder import router as builder_router, external_router as external_builder_router
from app.api.query import router as query_router, external_router as external_api_router
from app.api.pipelines import router as pipelines_router
from app.api.automation_flows import router as automation_flows_router, google_callback_router, webhook_router
from app.api.auth import router as auth_router, auth_scope_middleware, bootstrap_admin
from app.api.teams import router as teams_router
from app.api.notifications import router as notifications_router
from app.api.resource_library import router as resource_library_router
from fastapi.middleware.cors import CORSMiddleware
from app.middleware import RequestBodyLimitMiddleware
from app.spa import SpaStaticMiddleware, frontend_dist_dir

PRODUCTION_MODE = os.getenv("SOGAVKG_ENV", "development").strip().lower() == "production"
app = FastAPI(
    title="Laboratory Data Platform",
    version=os.getenv("SOGAVKG_VERSION", "0.1.0"),
    docs_url=None if PRODUCTION_MODE else "/docs",
    redoc_url=None if PRODUCTION_MODE else "/redoc",
    openapi_url=None if PRODUCTION_MODE else "/openapi.json",
)
app.middleware("http")(auth_scope_middleware)


def configured_max_request_bytes() -> int:
    default = 120 * 1024 * 1024
    try:
        return max(1 * 1024 * 1024, min(int(os.getenv("SOGAVKG_MAX_REQUEST_BODY_BYTES", str(default))), 512 * 1024 * 1024))
    except ValueError:
        return default


def configured_origins() -> list[str]:
    """Read allowed browser origins from environment instead of source code."""
    value = os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [origin.strip() for origin in value.split(",") if origin.strip()]


def validate_production_config() -> None:
    if not PRODUCTION_MODE:
        return
    problems = []
    if os.getenv("SOGAVKG_COOKIE_SECURE", "false").strip().lower() != "true":
        problems.append("SOGAVKG_COOKIE_SECURE=true is required behind HTTPS")
    if not os.getenv("SOGAVKG_TOKEN_ENCRYPTION_KEY", "").strip():
        problems.append("SOGAVKG_TOKEN_ENCRYPTION_KEY is required")
    if len(os.getenv("SOGAVKG_ADMIN_PASSWORD", "")) < 12 or not os.getenv("SOGAVKG_ADMIN_EMAIL", "").strip():
        problems.append("SOGAVKG_ADMIN_EMAIL and a 12+ character SOGAVKG_ADMIN_PASSWORD are required")
    if not os.getenv("SOGAVKG_SQLITE_ALLOWED_ROOTS", "").strip():
        problems.append("SOGAVKG_SQLITE_ALLOWED_ROOTS must restrict SQLite files to approved data directories")
    origins = configured_origins()
    if not origins or any(not origin.startswith("https://") or "localhost" in origin or "127.0.0.1" in origin for origin in origins):
        problems.append("CORS_ALLOW_ORIGINS must contain only deployed HTTPS origins")
    key = os.getenv("SOGAVKG_TOKEN_ENCRYPTION_KEY", "").strip()
    if key:
        try:
            from cryptography.fernet import Fernet
            Fernet(key.encode("ascii"))
        except (ImportError, ValueError, UnicodeEncodeError):
            problems.append("SOGAVKG_TOKEN_ENCRYPTION_KEY must be a valid Fernet key")
    if problems:
        raise RuntimeError("Invalid production configuration: " + "; ".join(problems))


app.add_middleware(RequestBodyLimitMiddleware, max_bytes=configured_max_request_bytes())
app.add_middleware(
    CORSMiddleware,
    allow_origins=configured_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

# Production images serve the built frontend from this same origin.
_frontend_dist = frontend_dist_dir(os.getenv("SOGAVKG_FRONTEND_DIST"))
if _frontend_dist is not None:
    app.add_middleware(SpaStaticMiddleware, dist_dir=_frontend_dist)

app.include_router(query_router)
app.include_router(external_api_router)
app.include_router(external_builder_router)
app.include_router(builder_router)
app.include_router(pipelines_router)
app.include_router(automation_flows_router)
app.include_router(google_callback_router)
app.include_router(webhook_router)
app.include_router(notifications_router)
app.include_router(resource_library_router)
app.include_router(auth_router)
app.include_router(teams_router)

@app.on_event("startup")
def ensure_bootstrap_admin():
    validate_production_config()
    bootstrap_admin()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "knowledge-graph-platform",
    }
