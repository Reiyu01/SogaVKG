import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException

from app.repositories.platform_state import PlatformStateRepository
from app.services.mapping_service import MappingService
from app.services.mapping_yaml import MappingYamlError, parse_mappings

with patch("app.repositories.platform_state.PlatformStateRepository"):
    from app.api import builder


def mapping(entity, table, source_id="old", **extra):
    return {"entity": entity, "label": entity, "source": {}, "properties": {"name": {"column": "name", "type": "string"}},
            "ingestion": {"source_id": source_id, "source_type": "sqlite", "source_table": table, "primary_key": "id"},
            "relations": {}, **extra}


class MappingYamlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = PlatformStateRepository(self.root / "state.db")
        for name, value in (("state_repository", self.state), ("PROJECT_MAPPING_ROOT", self.root)):
            patcher = patch.object(builder, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for project, source, name in (("p", "old", "舊資料庫"), ("q", "new", "新資料庫")):
            self.state.create_project({"id": project, "name": project})
            path = self.root / f"{source}.db"
            with sqlite3.connect(path) as connection:
                connection.executescript(
                    "CREATE TABLE labs (id INTEGER PRIMARY KEY, name TEXT);"
                    "CREATE TABLE tools (id INTEGER PRIMARY KEY, name TEXT, lab_id INTEGER);")
            self.state.save_source({"id": source, "project_id": project, "name": name, "source_type": "sqlite", "config": {"path": str(path)}})
        relation = {"lab": {"label": "位於", "target": {"entity": "Lab"}, "ingestion": {"foreign_key": "lab_id", "target_key": "id"}, "display": {}}}
        MappingService(self.root / "p" / "mappings").replace_all([
            {**mapping("Lab", "labs"), "project_id": "p"}, {**mapping("Tool", "tools", relations=relation), "project_id": "p"}])

    def body(self, project, text, scope="project", source_map=None):
        return builder.MappingYamlRequest(yaml_text=text, scope=scope, source_map=source_map or {},
                                          base_revision=builder.get_mapping_yaml(project)["revision"])

    def check(self, *args, **kwargs):
        return builder.check_mapping_yaml(args[0], self.body(*args, **kwargs))

    def save(self, *args, **kwargs):
        return builder.save_mapping_yaml(args[0], self.body(*args, **kwargs), BackgroundTasks())

    def text(self, project="p", entity=None):
        return builder.get_mapping_yaml(project, entity)["yaml"]

    def test_model_moves_to_a_new_project_after_matching_the_source(self):
        text = self.text()
        self.assertNotIn("project_id", text)
        report = self.check("q", text)
        self.assertEqual(report["status"], "sources_required")
        self.assertEqual(report["sources_required"], [{"source_id": "old", "name": "舊資料庫", "tables": ["labs", "tools"], "selected": None}])
        self.assertEqual([item["id"] for item in report["sources"]], ["new"])
        with self.assertRaises(HTTPException):
            self.save("q", text)
        self.assertEqual(self.check("q", text, source_map={"old": "someone-elses"})["status"], "sources_required")
        self.assertEqual(self.check("q", text, source_map={"old": "new"})["status"], "ready")
        saved = self.save("q", text, source_map={"old": "new"})
        self.assertEqual((saved["status"], saved["mapping_version"]["version"], saved["backup_version"]), ("published", 1, None))
        stored = MappingService(self.root / "q" / "mappings").list_mappings()
        self.assertEqual({(item["project_id"], item["ingestion"]["source_id"]) for item in stored}, {("q", "new")})
        self.assertEqual(self.check("q", self.text("q"))["status"], "unchanged")

    def test_missing_tables_and_columns_block_saving(self):
        with sqlite3.connect(self.root / "new.db") as connection:
            connection.executescript("DROP TABLE labs; ALTER TABLE tools RENAME COLUMN name TO title;")
        report = self.check("q", self.text(), source_map={"old": "new"})
        self.assertEqual(report["status"], "invalid")
        self.assertEqual(report["errors"], ["Lab：來源裡找不到資料表「labs」。", "Tool：資料表「tools」沒有欄位「name」（欄位 name）。"])

    def test_saving_keeps_the_unpublished_model_as_a_version(self):
        saved = self.save("p", self.text("p", "Lab").replace("label: Lab", "label: 實驗室"), scope="entities")
        self.assertEqual((saved["backup_version"]["version"], saved["mapping_version"]["version"]), (1, 2))
        self.assertEqual(saved["changes"], [{"entity": "Lab", "label": "實驗室", "change": "modified", "details": ["修改顯示名稱"]}])
        self.assertEqual({item["entity"]: item["label"] for item in self.state.get_mapping_version("p", 1)["mappings"]}, {"Lab": "Lab", "Tool": "Tool"})
        self.assertEqual({item["entity"]: item["label"] for item in self.state.get_mapping_version("p", 2)["mappings"]}, {"Lab": "實驗室", "Tool": "Tool"})
        # The published model is already a version, so no extra copy is needed.
        self.assertIsNone(self.save("p", self.text("p", "Lab").replace("實驗室", "研究室"), scope="entities")["backup_version"])

    def test_removing_a_concept_requires_removing_its_relations(self):
        self.state.save_entity_alignment({"id": "a", "project_id": "p", "source_entity": "Tool", "target_entity": "Lab",
                                          "source_column": "name", "target_column": "name"})
        report = self.check("p", self.text("p", "Tool"))
        self.assertEqual(report["errors"], ["Tool：關係「lab」連到不存在的資料類型「Lab」。"])
        saved = self.save("p", self.text("p", "Lab"))
        self.assertEqual([item["change"] for item in saved["changes"]], ["removed"])
        self.assertEqual(self.state.list_entity_alignments("p"), [])
        self.assertEqual(len(self.state.get_mapping_version("p", 1)["entity_alignments"]), 1)

    def test_concurrent_change_is_rejected(self):
        body = self.body("p", self.text().replace("label: Lab", "label: A"))
        self.save("p", self.text().replace("label: Lab", "label: B"))
        with self.assertRaises(HTTPException) as raised:
            builder.save_mapping_yaml("p", body, BackgroundTasks())
        self.assertEqual(raised.exception.status_code, 409)

    def test_failed_publication_restores_the_previous_model(self):
        before = MappingService(self.root / "p" / "mappings").list_mappings()
        body = self.body("p", self.text().replace("label: Lab", "label: A"))
        with patch.object(builder, "get_mapper", side_effect=RuntimeError("disk")), self.assertRaises(RuntimeError):
            builder.save_mapping_yaml("p", body, BackgroundTasks())
        self.assertEqual(MappingService(self.root / "p" / "mappings").list_mappings(), before)

    def test_folder_is_kept_and_description_can_be_removed(self):
        service = MappingService(self.root / "p" / "mappings")
        service.save_mapping({**service.get_mapping("Lab"), "description": "說明", "metadata": {"graph_folder": "f"}})
        text = self.text("p", "Lab")
        self.assertNotIn("graph_folder", text)
        self.save("p", text.replace("description: 說明\n", ""), scope="entities")
        stored = service.get_mapping("Lab")
        self.assertEqual((stored["description"], stored["metadata"]["graph_folder"]), ("", "f"))

    def test_unreachable_unchanged_partner_is_only_a_warning(self):
        self.state.save_source({"id": "gone", "project_id": "p", "name": "舊主機", "source_type": "sqlite", "config": {"path": str(self.root / "missing.db")}})
        service = MappingService(self.root / "p" / "mappings")
        lab = service.get_mapping("Lab")
        service.save_mapping({**lab, "ingestion": {**lab["ingestion"], "source_id": "gone"}})
        report = self.check("p", self.text("p", "Tool").replace("label: Tool", "label: 工具"), scope="entities")
        self.assertEqual((report["status"], len(report["warnings"])), ("ready", 1))

    def test_unreadable_text_reports_the_problem(self):
        for text, expected in (
            ("entity: A\nlabel: [", "第 "), ("entity: A\nentity: B", "第 2 行"), ("entity: &x A\nlabel: *x", "別名"),
            ("- entity: A\n- entity: a", "重複"), ("entity: ../x", "不能使用的字元"), ("# 只有註解", "沒有找到"), ("just text", "第 1 份"),
            ("entity: !!python/object/apply:os.system [ls]", "格式錯誤"),
        ):
            with self.subTest(text), self.assertRaisesRegex(MappingYamlError, expected):
                parse_mappings(text)
        self.assertEqual(self.check("p", "entity: A\nproperties: [x]")["errors"], ["A：properties 的格式不正確，下面應該是縮排的設定項目。"])
        self.assertEqual(parse_mappings("mappings:\n- entity: A\n  since: 2026-01-02")[0]["since"], "2026-01-02")


if __name__ == "__main__":
    unittest.main()
