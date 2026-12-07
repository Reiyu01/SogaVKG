import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException
from openpyxl import Workbook, load_workbook

from app.api import builder
from app.api import query
from app.core import config
from app.repositories.platform_state import PlatformStateRepository
from app.services import ingestion_job
from app.services.upload_header_repair import plan_header_repair, repair_upload_headers


def csv_source(ref, text, filename=None):
    return {"ref": ref, "source_type": "uploaded_file", "name": ref, "filename": filename or f"{ref}.csv",
            "file_base64": base64.b64encode(text.encode("utf-8")).decode("ascii"), "tables": [ref]}


class HeaderRepairPlanTests(unittest.TestCase):
    def test_names_blank_columns_renames_duplicates_and_drops_empty_blank_columns(self):
        kept, names, changes = plan_header_repair(
            ["id", "名稱", "", "名稱", " 名稱 ", "", "NAME", "name"],
            [True, True, True, True, True, False, True, True],
        )
        self.assertEqual(kept, [0, 1, 2, 3, 4, 6, 7])
        self.assertEqual(names, ["id", "名稱", "欄位_3", "名稱_2", "名稱_3", "NAME", "name_2"])
        self.assertIn({"position": 6, "original": "", "action": "dropped_empty_column"}, changes)

    def test_generated_names_do_not_collide_with_existing_headers(self):
        _, names, _ = plan_header_repair(["欄位_2", "", "a", "a", "a_2"], [True, True, True, True, True])
        self.assertEqual(len({name.casefold() for name in names}), len(names))
        self.assertEqual(names[1], "欄位_2_2")
        self.assertEqual(names[3], "a_3")

    def test_repairs_xlsx_sheet_in_place(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "book.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Assets"
            sheet.append(["id", "name", None, "name", None])
            sheet.append([1, "Camera", "x", "dup", None])
            clean = workbook.create_sheet("Clean")
            clean.append(["id", "label"])
            clean.append([1, "ok"])
            workbook.save(path)

            repaired = repair_upload_headers(path)

            self.assertEqual([item["table"] for item in repaired], ["Assets"])
            result = load_workbook(path, read_only=True)
            self.assertEqual(next(result["Assets"].iter_rows(min_row=1, max_row=1, values_only=True)),
                             ("id", "name", "欄位_3", "name_2"))
            self.assertEqual(next(result["Clean"].iter_rows(min_row=1, max_row=1, values_only=True)), ("id", "label"))
            result.close()


PROJECT = "00000000-0000-4000-8000-000000000001"


class AutoBuildSkipTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.state = PlatformStateRepository(root / "state.db")
        self.state.create_project({"id": PROJECT, "name": "Project"})
        imports = root / "imports"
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
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.directory.cleanup()

    def build(self, sources, **options):
        body = builder.AutoBuildRequest(build_mode="auto_relations", sources=sources, **options)
        return builder._external_auto_build(PROJECT, body, BackgroundTasks())

    def test_repaired_headers_publish_with_generated_column_names(self):
        result = self.build([csv_source("assets", "id,name,,name,\n1,Camera,blue,duplicate,\n2,Lens,red,other,\n")],
                            header_policy="repair", on_table_error="skip")

        self.assertEqual(result["status"], "published", result)
        self.assertEqual(result["skipped_tables"], [])
        repairs = result["sources"][0]["header_repairs"][0]
        self.assertEqual(repairs["table"], "assets")
        self.assertEqual([change["action"] for change in repairs["changes"]],
                         ["named_blank_header", "renamed_duplicate_header", "dropped_empty_column"])
        mapping = builder.get_mapping_service(PROJECT).get_mapping(result["entities"][0])
        columns = {definition["column"] for definition in mapping["properties"].values()}
        self.assertTrue({"欄位_3", "name_2"} <= columns, columns)
        for step in ("uploads", "profile", "preflight", "validation", "publish", "total"):
            self.assertIn(step, result["timings"])

    def test_skip_mode_publishes_good_tables_and_reports_bad_ones(self):
        broken = {"ref": "broken", "source_type": "uploaded_file", "name": "broken", "filename": "broken.xlsx",
                  "file_base64": base64.b64encode(b"not a workbook").decode("ascii"), "tables": ["Sheet1"]}
        result = self.build([csv_source("assets", "id,name\n1,Camera\n"), broken], on_table_error="skip")

        self.assertEqual(result["status"], "published", result)
        self.assertEqual(len(result["entities"]), 1)
        self.assertEqual([(item["ref"], item["tables"]) for item in result["skipped_tables"]], [("broken", ["Sheet1"])])
        self.assertEqual(len(self.state.list_sources(PROJECT)), 1)

    def test_reject_mode_fails_before_registering_any_source(self):
        with self.assertRaises(HTTPException) as error:
            self.build([csv_source("assets", "id,name\n1,Camera\n"), csv_source("bad", "id,,id\n1,2,3\n")])

        self.assertEqual(error.exception.detail["code"], "SOURCE_HEADERS_INVALID")
        self.assertEqual(self.state.list_sources(PROJECT), [])

    def test_all_tables_failing_returns_skipped_status(self):
        result = self.build([csv_source("bad", "id,,id\n1,2,3\n")], on_table_error="skip")

        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["skipped_tables"][0]["code"], "SOURCE_HEADERS_INVALID")
        self.assertEqual(self.state.list_sources(PROJECT), [])

    def test_default_options_keep_previous_idempotency_hash(self):
        body = builder.AutoBuildRequest(sources=[{"ref": "s", "source_id": "x", "tables": ["t"]}])
        excluded = {name for name, default in builder.AUTO_BUILD_HASH_DEFAULTS.items() if getattr(body, name) == default}
        payload = body.model_dump_json(exclude=excluded)
        self.assertNotIn("header_policy", payload)
        self.assertNotIn("on_table_error", payload)
        self.assertNotIn("graph_group", payload)


if __name__ == "__main__":
    unittest.main()
