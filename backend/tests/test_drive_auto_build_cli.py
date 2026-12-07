"""Run tools/drive_auto_build.py batches against the in-process Auto-build service with a fake Drive."""

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException
from openpyxl import Workbook

from app.api import builder
from app.api import query
from app.core import config
from app.repositories.platform_state import PlatformStateRepository
from app.services import ingestion_job

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import drive_auto_build as drive  # noqa: E402

PROJECT = "00000000-0000-4000-8000-000000000002"


def workbook_bytes(sheets):
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class DriveAutoBuildCliTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.state = PlatformStateRepository(root / "state.db")
        self.state.create_project({"id": PROJECT, "name": "Project"})
        imports = root / "imports"
        self.run_root = root / "drive-state"
        self.files = {}
        self.poison = set()
        self.requests = []
        self.patches = [
            patch.object(builder, "state_repository", self.state),
            patch.object(builder, "PROJECT_MAPPING_ROOT", root),
            patch.object(builder, "PROJECT_IMPORT_ROOT", imports),
            patch.object(config, "PROJECT_IMPORT_ROOT", imports),
            patch.object(query, "state_repository", self.state),
            patch.object(query, "PROJECT_MAPPING_ROOT", root),
            patch.object(ingestion_job, "repository", self.state),
            patch.dict("os.environ", {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": "",
                                      "MY_MODEL_BASE_URL": "", "MY_MODEL_NAME": ""}),
            patch.object(drive, "RUN_ROOT", self.run_root),
            patch.object(drive, "download_file", self.download),
            patch.object(drive, "submit", self.submit),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.directory.cleanup()

    def download(self, session, item, max_size):
        content = self.files[item["id"]]
        if not content:
            raise ValueError("檔案為空。")
        return bytearray(content)

    def submit(self, project_id, base_url, key, data, attempt_id=None):
        body = builder.AutoBuildRequest.model_validate_json(data)
        self.requests.append(body)
        if any(source.filename and any(name in source.filename for name in self.poison) for source in body.sources):
            return 400, {"detail": {"code": "TEST_REJECTED", "message": "測試用的無法處理檔案"}}
        try:
            result = builder._external_auto_build(project_id, body, BackgroundTasks(), attempt_id=None)
        except HTTPException as error:
            return error.status_code, {"detail": error.detail}
        return 200, json.loads(json.dumps(result, ensure_ascii=False, default=str))

    def add(self, name, content, category="cat"):
        file_id = f"id{len(self.files):04d}"
        self.files[file_id] = content
        return {"id": file_id, "path": ["部門", name], "category_id": category, "size": len(content),
                "modified_time": None, "problem": ""}

    def run_build(self, items, batch_size):
        scan = {"folders": [{"id": "root", "path": [], "category_id": "root"},
                            {"id": "cat", "path": ["部門"], "category_id": "cat"}], "files": items}
        state = {"id": "abcdef123456", "project_id": PROJECT, "base_url": "http://test", "include_samples": False,
                 "unattended": True, "build_mode": "auto_relations", "batch_size": batch_size,
                 "batches": drive.plan_batches(scan, ["cat"], batch_size)}
        path = self.run_root / "runs" / "abcdef123456.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with patch.object(drive, "run_relation_backfill", return_value=0):
            code = drive.run_batches(state, path, object(), "key")
        return code, state

    def test_mixed_files_pack_split_repair_and_skip(self):
        items = [
            self.add("a.csv", b"id,name\n1,Camera\n2,Lens\n"),
            self.add("headers.csv", "id,名稱,,名稱\n1,甲,x,乙\n".encode("utf-8")),
            self.add("empty.csv", b""),
            self.add("book.xlsx", workbook_bytes({f"S{index}": [["id", "v"], [index, "x"]] for index in range(3)})),
            self.add("big.xlsx", workbook_bytes({f"T{index}": [["id", "v"], [index, "y"]] for index in range(7)})),
            self.add("broken.xlsx", b"not a workbook"),
            self.add("poison.csv", b"id,name\n1,Bad\n"),
            self.add("z.csv", b"id,name\n1,Last\n"),
        ]
        self.poison.add("poison")

        code, state = self.run_build(items, batch_size=5)

        self.assertEqual(code, 0)
        statuses = [batch["status"] for batch in state["batches"]]
        self.assertTrue(all(status in drive.DONE_STATUSES for status in statuses), statuses)
        self.assertTrue(all(len(request.sources) <= 20 for request in self.requests))
        self.assertTrue(all(sum(len(source.tables) for source in request.sources) <= 5 for request in self.requests))
        published = [entity for batch in state["batches"] if batch["status"] == "published" for entity in batch["entities"]]
        # a, headers, z, 3 sheets of book and 7 sheets of big.
        self.assertEqual(len(published), 13, statuses)
        skipped = {(entry["path"], entry["code"]) for entry in drive.skipped_rows(state)}
        self.assertEqual({path for path, _ in skipped}, {"部門/empty.csv", "部門/broken.xlsx", "部門/poison.csv"})
        report = self.run_root / "runs" / "abcdef123456-skipped.csv"
        with report.open(encoding="utf-8-sig") as handle:
            self.assertEqual(len(list(csv.reader(handle))), 4)
        repairs = self.run_root / "runs" / "abcdef123456-header-repairs.csv"
        self.assertIn("欄位_3", repairs.read_text(encoding="utf-8-sig"))

    def test_retry_skipped_requeues_only_skipped_files(self):
        items = [self.add("a.csv", b"id,name\n1,Camera\n"), self.add("poison.csv", b"id,name\n1,Bad\n")]
        self.poison.add("poison")
        _, state = self.run_build(items, batch_size=5)
        self.assertEqual([entry["path"] for entry in drive.skipped_rows(state)], ["部門/poison.csv"])

        self.poison.clear()
        drive.retry_skipped(state)
        path = self.run_root / "runs" / "abcdef123456.json"
        with patch.object(drive, "run_relation_backfill", return_value=0):
            self.assertEqual(drive.run_batches(state, path, object(), "key"), 0)
        self.assertEqual(drive.skipped_rows(state), [])
        retried = state["batches"][-1]
        self.assertEqual(retried["status"], "published")
        self.assertEqual([item["path"][-1] for item in retried["files"]], ["poison.csv"])

    def test_repacks_never_sent_batches_from_older_runs(self):
        items = [self.add(f"f{index}.csv", b"id\n1\n") for index in range(7)]
        book = self.add("old.xlsx", workbook_bytes({"A": [["id"], [1]]}))
        sent = {"files": [items[0]], "status": "published", "source_state": {"drive-x": {}}}
        state = {"batch_size": 20, "batches": [
            sent,
            {"files": items[1:6], "status": "pending"},
            {"files": [book], "status": "pending", "workbook": True},
            {"files": items[6:], "status": "pending", "attempt_id": "a" * 32},
        ]}
        drive.repack_pending(state)
        self.assertIs(state["batches"][0], sent)
        self.assertEqual([len(batch["files"]) for batch in state["batches"]], [1, 6, 1])
        self.assertEqual(state["batches"][2]["attempt_id"], "a" * 32)

    def test_upgrades_old_single_workbook_batches(self):
        item = self.add("old.xlsx", workbook_bytes({"A": [["id"], [1]], "B": [["id"], [2]]}))
        batch = {"files": [item], "status": "pending", "workbook": True, "worksheets": ["B"]}
        drive.upgrade_batch(batch)
        self.assertEqual(batch["worksheets_by_file"], {item["id"]: ["B"]})
        self.assertTrue(batch["planned"])
        self.assertNotIn("workbook", batch)


if __name__ == "__main__":
    unittest.main()
