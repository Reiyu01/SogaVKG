"""Callers can only reach the project they are a member of."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from app.api import auth
from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_service import MappingService

with patch("app.repositories.platform_state.PlatformStateRepository"):
    from app.api import builder, pipelines


MAPPING = {
    "entity": "Asset", "source": {"table": "assets"},
    "ingestion": {"source_table": "assets", "primary_key": "id"},
    "properties": {"name": {"column": "name"}}, "relations": {},
}


class MiddlewareSourceScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = PlatformStateRepository(Path(self.temp.name) / "state.db")
        now = datetime.now(timezone.utc).isoformat()
        self.user = self.state.create_user({"id": "mallory", "email": "m@example.test", "display_name": "M", "password_hash": "x", "role": "user", "created_at": now})
        self.state.create_project({"id": "own", "name": "Own"})
        self.state.create_project({"id": "victim", "name": "Victim"})
        self.state.add_project_member("own", "mallory", "owner")
        self.state.save_source({"id": "own-src", "project_id": "own", "name": "Own", "source_type": "sqlite", "config": {"path": "/tmp/own.db"}})
        self.state.save_source({"id": "victim-src", "project_id": "victim", "name": "Victim", "source_type": "sqlite", "config": {"path": "/tmp/v.db"}})
        for patcher in (patch.object(auth, "state", self.state), patch.object(auth, "current_user", return_value=self.user)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, method, path, **query):
        scope = {
            "type": "http", "method": method, "path": path, "headers": [(b"cookie", f"{auth.COOKIE_NAME}=t".encode())],
            "query_string": urlencode(query).encode(), "server": ("test", 80), "client": ("test", 1), "scheme": "http", "root_path": "",
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def call_next(_request):
            return PlainTextResponse("reached")

        return asyncio.run(auth.auth_scope_middleware(Request(scope, receive), call_next)).status_code

    def test_source_routes_are_authorized_against_the_source_project(self):
        self.assertEqual(self.call("DELETE", "/builder/sources/own-src"), 200)
        self.assertEqual(self.call("POST", "/builder/sources/own-src/active", active="false"), 200)
        self.assertEqual(self.call("DELETE", "/builder/sources/victim-src"), 403)
        # Naming a project the caller belongs to must not unlock another project's source.
        self.assertEqual(self.call("DELETE", "/builder/sources/victim-src", project_id="own"), 404)
        self.assertEqual(self.call("POST", "/builder/sources/victim-src/active", active="false", project_id="own"), 404)
        self.assertEqual(self.call("POST", "/builder/sources/victim-src/schema", project_id="own"), 404)


class EntityNameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "victim" / "mappings").mkdir(parents=True)
        self.service = MappingService(self.root / "own" / "mappings")

    def test_entity_names_cannot_leave_the_project_mapping_directory(self):
        for entity in ("../../victim/mappings/pwn", "..\\pwn", "a/b", ".hidden", "", " Asset"):
            with self.subTest(entity=entity), self.assertRaises(ValueError):
                self.service.save_mapping({**MAPPING, "entity": entity})
        with self.assertRaises(ValueError):
            self.service.replace_all([MAPPING, {**MAPPING, "entity": "../x"}])
        self.assertEqual(list(self.root.rglob("*.yaml")), [])
        self.assertIsNone(self.service.get_mapping("../../victim/mappings/pwn"))
        self.assertFalse(self.service.delete_mapping("../x"))

    def test_ordinary_entity_names_still_work(self):
        for entity in ("Asset", "設備_v2", "Lab Equipment"):
            self.service.save_mapping({**MAPPING, "entity": entity})
            self.assertEqual(self.service.get_mapping(entity)["entity"], entity)

    def test_mapping_request_rejects_unsafe_entity(self):
        with self.assertRaises(ValidationError):
            builder.MappingRequest(project_id="own", **{**MAPPING, "entity": "../../victim/mappings/pwn"})


class BuildJobScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = PlatformStateRepository(Path(self.temp.name) / "state.db")
        self.state.create_project({"id": "own", "name": "Own"})
        self.state.create_project({"id": "victim", "name": "Victim"})
        self.state.create_job({"id": "job-v", "project_id": "victim", "status": "done", "logs": ["secret"], "error": None, "source_id": None, "started_at": "2026-01-01T00:00:00+00:00", "finished_at": None})
        from app.services import ingestion_job
        patcher = patch.object(ingestion_job, "repository", self.state)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_job_status_is_limited_to_the_named_project(self):
        self.assertEqual(builder.get_build_status("job-v", project_id="victim")["id"], "job-v")
        with self.assertRaises(HTTPException) as denied:
            builder.get_build_status("job-v", project_id="own")
        self.assertEqual(denied.exception.status_code, 404)


class PipelineIdTests(unittest.TestCase):
    def test_pipeline_id_must_be_a_plain_token(self):
        with patch.object(pipelines, "_project"), patch.object(pipelines, "_validate_definition"), patch.object(pipelines, "state") as state:
            with self.assertRaises(HTTPException) as rejected:
                pipelines.save_pipeline("own", pipelines.PipelineRequest(name="p", definition={"id": "../../escape"}))
            self.assertEqual(rejected.exception.status_code, 400)
            state.save_document_pipeline.assert_not_called()
            pipelines.save_pipeline("own", pipelines.PipelineRequest(name="p", definition={"id": "3f2b6a1e-1c2d-4e5f-8a9b-0c1d2e3f4a5b"}))
            state.save_document_pipeline.assert_called_once()


if __name__ == "__main__":
    unittest.main()
