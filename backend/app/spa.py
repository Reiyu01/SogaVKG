"""Serve the built React frontend from the same origin as the API.

Production images copy ``frontend/dist`` next to the backend and set
``SOGAVKG_FRONTEND_DIST``. Some frontend routes share a path with API routes
(``/teams``, ``/notifications``), so the choice is made per request:

* a real file in ``dist`` (``/assets/*.js``, ``/favicon.svg``) is served as is;
* a browser page navigation (GET/HEAD asking for ``text/html``) gets
  ``index.html`` so React Router can render the page, even after a reload;
* everything else, including every ``fetch`` call, goes to the API.

OAuth callbacks and webhooks are browser navigations that must reach the API,
so their prefixes are never answered with ``index.html``.
"""
from pathlib import Path

from starlette.responses import FileResponse
from starlette.types import ASGIApp, Receive, Scope, Send

API_NAVIGATION_PREFIXES = ("/integrations/", "/automation/webhooks/", "/health", "/docs", "/redoc", "/openapi.json")


class SpaStaticMiddleware:
    def __init__(self, app: ASGIApp, dist_dir: Path) -> None:
        self.app = app
        self.dist_dir = dist_dir.resolve()
        self.index = self.dist_dir / "index.html"

    def _static_file(self, path: str) -> Path | None:
        relative = path.lstrip("/")
        if not relative:
            return None
        candidate = (self.dist_dir / relative).resolve()
        if candidate.is_file() and candidate.is_relative_to(self.dist_dir):
            return candidate
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        static = self._static_file(path)
        if static is not None:
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("/assets/") else {}
            await FileResponse(static, headers=headers)(scope, receive, send)
            return
        accept = dict(scope.get("headers") or []).get(b"accept", b"").decode("latin-1")
        if "text/html" in accept and not path.startswith(API_NAVIGATION_PREFIXES):
            await FileResponse(self.index, headers={"Cache-Control": "no-cache"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def frontend_dist_dir(value: str | None) -> Path | None:
    if not value:
        return None
    path = Path(value).expanduser()
    return path if (path / "index.html").is_file() else None
