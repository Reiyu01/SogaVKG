from dotenv import load_dotenv
from pathlib import Path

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
from app.api.notifications import router as notifications_router
from app.api.resource_library import router as resource_library_router
app = FastAPI(
    title="Laboratory Data Platform",
    version="0.1.0",
)
app.middleware("http")(auth_scope_middleware)
import os

from fastapi.middleware.cors import CORSMiddleware


def configured_origins() -> list[str]:
    """Read allowed browser origins from environment instead of source code."""
    value = os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [origin.strip() for origin in value.split(",") if origin.strip()]


app.add_middleware(
    CORSMiddleware,
    allow_origins=configured_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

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

@app.on_event("startup")
def ensure_bootstrap_admin():
    bootstrap_admin()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "knowledge-graph-platform",
    }
