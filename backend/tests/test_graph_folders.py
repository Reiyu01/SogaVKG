import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException

from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_service import MappingService

# Import routes without opening the user's platform database.
with patch("app.repositories.platform_state.PlatformStateRepository"):
    from app.api import builder


def _request(user_id="u1"):
    return SimpleNamespace(state=SimpleNamespace(user={"id": user_id, "role": "user"}))


class GraphFolderAndDisplayEditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = PlatformStateRepository(self.root / "state.db")
        self.state.create_project({"id": "p", "name": "Project"})
        self.state.create_project({"id": "q", "name": "Other"})
        for name, value in (("state_repository", self.state), ("PROJECT_MAPPING_ROOT", self.root)):
            patcher = patch.object(builder, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.service = MappingService(self.root / "p" / "mappings")
        self.asset = {
            "entity": "Asset", "label": "設備", "source": {},
            "ingestion": {"source_id": "s", "source_table": "assets", "primary_key": "id"},
            "properties": {"id": {"column": "asset_id"}, "name": {"column": "asset_name", "label": "名稱"}},
            "relations": {"room": {"label": "位於", "target": {"entity": "Room"}}},
            "metadata": {"graph_group": {"kind": "sheets", "key": "campus", "label": "Campus"}},
        }
        self.room = {"entity": "Room", "label": "教室", "source": {}, "ingestion": {"source_table": "rooms", "primary_key": "id"},
                     "properties": {"id": {"column": "room_id"}}, "relations": {}}
        self.service.save_mapping(self.asset)
        self.service.save_mapping(self.room)

    def _display(self, **changes):
        current = builder._display_snapshot(self.service.get_mapping("Asset"))
        body = {"project_id": "p", "label": current["label"], "description": current["description"],
                "properties": {}, "expected": current, **changes}
        return builder.update_concept_display("p", "Asset", builder.ConceptDisplayUpdate(**body), _request(), BackgroundTasks())

    def test_display_edit_changes_labels_only_and_updates_published_version_in_place(self):
        self.state.create_mapping_version("p", self.service.list_mappings())
        result = self._display(label="資產", description="學校的設備", properties={"id": "設備編號", "name": ""})
        saved = self.service.get_mapping("Asset")
        self.assertEqual(saved["label"], "資產")
        self.assertEqual(saved["description"], "學校的設備")
        self.assertEqual(saved["properties"], {"id": {"column": "asset_id", "label": "設備編號"}, "name": {"column": "asset_name"}})
        # Identity, source mapping and relations are unchanged.
        self.assertEqual(saved["entity"], "Asset")
        self.assertEqual(saved["ingestion"], self.asset["ingestion"])
        self.assertEqual(saved["relations"], self.asset["relations"])
        self.assertEqual(saved["metadata"]["graph_group"], self.asset["metadata"]["graph_group"])
        self.assertEqual(result["published_version"]["version"], 1)
        self.assertFalse(result["draft_pending"])
        self.assertEqual(len(self.state.list_mapping_versions("p")), 1)
        self.assertEqual(builder.project_overview("p")["draft_status"], "published")
        published = {item["entity"]: item for item in self.state.get_mapping_version("p", 1)["mappings"]}
        self.assertEqual(published["Asset"]["label"], "資產")
        events = self.state.list_concept_display_audit_events("p")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["user_id"], "u1")
        self.assertEqual(events[0]["changes"]["label"], {"before": "設備", "after": "資產"})
        self.assertEqual(events[0]["changes"]["properties"]["name"], {"before": "名稱", "after": ""})

    def test_display_edit_joins_pending_draft_without_publishing_it(self):
        self.state.create_mapping_version("p", self.service.list_mappings())
        self.service.save_mapping({**self.room, "display_property": "id"})
        result = self._display(label="資產")
        self.assertIsNone(result["published_version"])
        self.assertTrue(result["draft_pending"])
        self.assertEqual(len(self.state.list_mapping_versions("p")), 1)

    def test_display_edit_refuses_stale_form_and_unknown_fields(self):
        stale = builder._display_snapshot(self.service.get_mapping("Asset"))
        self._display(label="資產")
        with self.assertRaises(HTTPException) as conflict:
            builder.update_concept_display("p", "Asset", builder.ConceptDisplayUpdate(
                project_id="p", label="別的名字", expected=stale), _request(), BackgroundTasks())
        self.assertEqual(conflict.exception.status_code, 409)
        with self.assertRaises(HTTPException) as unknown:
            self._display(properties={"missing": "x"})
        self.assertEqual(unknown.exception.status_code, 400)
        with self.assertRaises(HTTPException) as blank:
            self._display(label="   ")
        self.assertEqual(blank.exception.status_code, 400)
        self.assertEqual(self.service.get_mapping("Asset")["label"], "資產")

    def test_folders_hold_concepts_and_change_the_group_revision(self):
        before = builder._graph_group_index("p")
        created = builder.create_graph_folder("p", builder.GraphFolderRequest(project_id="p", name="  核心   資料 "))
        folder = created["group"]
        self.assertEqual((folder["label"], folder["kind"], folder["member_count"]), ("核心 資料", "folder", 0))
        self.assertNotEqual(created["model_revision"], before.revision)
        # An empty folder is listed first.
        summary = builder._graph_group_index("p").summary(0, 30)
        self.assertEqual(summary["groups"][0]["id"], folder["id"])

        self.state.create_mapping_version("p", self.service.list_mappings())
        moved = builder.move_concept_to_folder("p", "Asset", builder.GraphFolderMemberRequest(project_id="p", folder_id=folder["id"]))
        # The folder is written into the Mapping and the published version, without a new version number.
        self.assertEqual(self.service.get_mapping("Asset")["metadata"]["graph_folder"], {"id": folder["id"], "label": "核心 資料"})
        self.assertEqual(moved["published_version"]["version"], 1)
        self.assertEqual(len(self.state.list_mapping_versions("p")), 1)
        self.assertEqual(builder.project_overview("p")["draft_status"], "published")
        # A Builder save that does not mention the folder keeps it.
        self.service.save_mapping({**self.asset}, preserve_graph_group=True)
        self.assertEqual(self.service.get_mapping("Asset")["metadata"]["graph_folder"]["id"], folder["id"])
        self.assertEqual(moved["group"]["id"], folder["id"])
        self.assertEqual(moved["group"]["member_count"], 1)
        self.assertEqual(moved["previous_group"]["label"], "Campus")
        index = builder._graph_group_index("p")
        self.assertEqual(index.page(folder["id"], 0, 30)["nodes"][0]["id"], "Asset")
        self.assertNotIn(moved["previous_group"]["id"], index.groups)

        renamed = builder.rename_graph_folder("p", folder["id"], builder.GraphFolderRequest(project_id="p", name="主檔"))
        self.assertEqual(renamed["group"]["label"], "主檔")
        self.assertEqual(self.service.get_mapping("Asset")["metadata"]["graph_folder"]["label"], "主檔")
        with self.assertRaises(HTTPException) as duplicate:
            builder.create_graph_folder("p", builder.GraphFolderRequest(project_id="p", name="主檔"))
        self.assertEqual(duplicate.exception.status_code, 409)

        back = builder.move_concept_to_folder("p", "Asset", builder.GraphFolderMemberRequest(project_id="p", folder_id=None))
        self.assertEqual(back["group"]["label"], "Campus")
        builder.move_concept_to_folder("p", "Asset", builder.GraphFolderMemberRequest(project_id="p", folder_id=folder["id"]))
        builder.delete_graph_folder("p", folder["id"])
        self.assertNotIn("graph_folder", self.service.get_mapping("Asset")["metadata"])
        self.assertEqual(self.state.list_graph_folders("p"), [])
        self.assertEqual(len(self.state.list_mapping_versions("p")), 1)
        self.assertEqual(builder.project_overview("p")["draft_status"], "published")
        self.assertEqual(builder._graph_group_index("p").groups[back["group"]["id"]]["label"], "Campus")
        self.assertEqual(self.service.get_mapping("Asset")["metadata"]["graph_group"], self.asset["metadata"]["graph_group"])

    def test_folders_stay_inside_their_project(self):
        other = builder.create_graph_folder("q", builder.GraphFolderRequest(project_id="q", name="Other"))["group"]
        with self.assertRaises(HTTPException) as missing:
            builder.move_concept_to_folder("p", "Asset", builder.GraphFolderMemberRequest(project_id="p", folder_id=other["id"]))
        self.assertEqual(missing.exception.status_code, 404)
        for call in (lambda: builder.rename_graph_folder("p", other["id"], builder.GraphFolderRequest(project_id="p", name="x")),
                     lambda: builder.delete_graph_folder("p", other["id"]),
                     lambda: builder.move_concept_to_folder("p", "Nope", builder.GraphFolderMemberRequest(project_id="p"))):
            with self.assertRaises(HTTPException) as refused:
                call()
            self.assertEqual(refused.exception.status_code, 404)
        self.assertEqual(len(self.state.list_graph_folders("q")), 1)

    def test_moves_join_a_pending_draft_and_project_delete_clears_folders(self):
        self.state.create_mapping_version("p", self.service.list_mappings())
        self.service.save_mapping({**self.room, "display_property": "id"})
        folder = builder.create_graph_folder("p", builder.GraphFolderRequest(project_id="p", name="F"))["group"]
        moved = builder.move_concept_to_folder("p", "Room", builder.GraphFolderMemberRequest(project_id="p", folder_id=folder["id"]))
        self.assertIsNone(moved["published_version"])
        self.assertNotIn("graph_folder", (self.state.get_mapping_version("p", 1)["mappings"][1].get("metadata") or {}))
        self.state.delete_project("p")
        self.assertEqual(self.state.list_graph_folders("p"), [])


if __name__ == "__main__":
    unittest.main()
