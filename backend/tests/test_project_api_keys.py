import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from app.api import auth
from app.repositories.platform_state import PlatformStateRepository


class ProjectAPIKeyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = PlatformStateRepository(Path(self.temp.name) / "state.db")
        self.user = self.state.create_user({
            "id": "user-1", "email": "member@example.test", "display_name": "Member",
            "password_hash": "unused", "role": "user", "created_at": datetime.now(timezone.utc).isoformat(),
        })
        self.state.create_project({"id": "project-1", "name": "Project", "owner_user_id": self.user["id"]})
        self.state.create_project({"id": "project-2", "name": "Other project"})
        patcher = patch.object(auth, "state", self.state)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def request(token=""):
        headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
        return Request({"type": "http", "method": "POST", "path": "/", "headers": headers, "query_string": b"", "server": ("test", 80), "client": ("test", 1), "scheme": "http", "root_path": ""})

    def create_key(self):
        with patch.object(auth, "current_user", return_value=self.user):
            result = auth.create_project_api_key("project-1", auth.APIKeyRequest(name="Demo integration"), self.request())
        return result["api_key"], result["key"]

    def test_key_is_project_scoped_and_revocable(self):
        token, key = self.create_key()

        self.assertEqual(auth.authenticate_project_api_key(self.request(token), "project-1", "query:ai")["id"], "user-1")
        with self.assertRaises(HTTPException) as denied:
            auth.authenticate_project_api_key(self.request(token), "project-2", "query:ai")
        self.assertEqual(denied.exception.status_code, 403)

        with patch.object(auth, "current_user", return_value=self.user):
            auth.revoke_project_api_key("project-1", key["id"], self.request())
        with self.assertRaises(HTTPException) as revoked:
            auth.authenticate_project_api_key(self.request(token), "project-1", "query:ai")
        self.assertEqual(revoked.exception.status_code, 401)

    def test_key_is_denied_after_user_is_disabled(self):
        token, _ = self.create_key()
        self.state.update_user("user-1", active=False)
        with self.assertRaises(HTTPException) as disabled:
            auth.authenticate_project_api_key(self.request(token), "project-1", "query:ai")
        self.assertEqual(disabled.exception.status_code, 401)

    def test_key_is_denied_after_membership_is_removed(self):
        self.state.create_project({"id": "member-project", "name": "Member project", "owner_user_id": "someone-else"})
        self.state.add_project_member("member-project", "user-1")
        with patch.object(auth, "current_user", return_value=self.user):
            created = auth.create_project_api_key("member-project", auth.APIKeyRequest(name="Member key"), self.request())
        with self.state._connection() as connection:
            connection.execute("DELETE FROM project_members WHERE project_id=? AND user_id=?", ("member-project", "user-1"))

        with self.assertRaises(HTTPException) as denied:
            auth.authenticate_project_api_key(self.request(created["api_key"]), "member-project", "query:ai")
        self.assertEqual(denied.exception.status_code, 403)

    def test_api_key_is_stored_only_as_a_hash(self):
        token, key = self.create_key()
        stored = self.state.get_api_key_by_hash(auth.api_key_digest(token))
        self.assertEqual(stored["id"], key["id"])
        self.assertNotIn("token", stored)
        self.assertNotEqual(stored["token_hash"], token)

    def test_middleware_only_bypasses_cookie_auth_for_external_query_route(self):
        async def passed(_request):
            return PlainTextResponse("passed")

        route = Request({"type": "http", "method": "POST", "path": "/api/v1/projects/project-1/query", "headers": [], "query_string": b"", "server": ("test", 80), "client": ("test", 1), "scheme": "http", "root_path": ""})
        response = asyncio.run(auth.auth_scope_middleware(route, passed))
        self.assertEqual(response.body, b"passed")

        other_api_path = Request({"type": "http", "method": "POST", "path": "/api/v1/unprotected", "headers": [], "query_string": b"", "server": ("test", 80), "client": ("test", 1), "scheme": "http", "root_path": ""})
        denied = asyncio.run(auth.auth_scope_middleware(other_api_path, passed))
        self.assertEqual(denied.status_code, 401)

    def test_project_context_preserves_viewer_permissions(self):
        self.state.add_project_member("project-2", self.user["id"], "viewer")
        self.state.create_session(auth._token_hash("probe-session"), self.user["id"],
                                  "2099-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00")

        async def passed(request):
            return PlainTextResponse(request.state.project_role)

        def get(path):
            request = Request({
                "type": "http", "method": "GET", "path": path, "query_string": b"",
                "headers": [(b"cookie", f"{auth.COOKIE_NAME}=probe-session".encode())],
            })
            async def run_lookup(function, *args):
                return function(*args)
            with patch.object(auth, "to_thread", side_effect=run_lookup):
                return asyncio.run(auth.auth_scope_middleware(request, passed))

        self.assertEqual(get("/builder/projects/project-2/context").body, b"viewer")
        self.assertEqual(get("/builder/projects/project-2/source-usage").status_code, 403)

    def test_external_api_key_is_rate_limited(self):
        token, _ = self.create_key()
        for _ in range(30):
            auth.authenticate_project_api_key(self.request(token), "project-1", "query:ai")
        with self.assertRaises(HTTPException) as limited:
            auth.authenticate_project_api_key(self.request(token), "project-1", "query:ai")
        self.assertEqual(limited.exception.status_code, 429)
        self.assertIn("Retry-After", limited.exception.headers)


if __name__ == "__main__":
    unittest.main()
