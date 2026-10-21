import unittest
from datetime import date
from io import BytesIO

from openpyxl import Workbook

from app.adapters.google_sheets_source_adapter import GoogleSheetsSourceAdapter


class FakeWorksheet:
    def __init__(self, title, headers, rows):
        self.title, self.headers, self.rows = title, headers, rows
    def row_values(self, index):
        assert index == 1
        return self.headers
    def get_all_records(self, expected_headers=None):
        if expected_headers is None:
            return self.rows
        return [{key: row.get(key, "") for key in expected_headers} for row in self.rows]


class FakeSpreadsheet:
    def __init__(self, sheets):
        self.sheets = {sheet.title: sheet for sheet in sheets}
    def worksheets(self):
        return list(self.sheets.values())
    def worksheet(self, title):
        return self.sheets[title]


class GoogleSheetsSourceAdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = GoogleSheetsSourceAdapter(
            {"spreadsheet_id": "sheet-id", "credential_ref": "VKG_GOOGLE_SERVICE_ACCOUNT_JSON"},
            FakeSpreadsheet([FakeWorksheet("Assets", ["id", "name", "quantity"], [
                {"id": 1, "name": "Camera", "quantity": 2},
                {"id": 1, "name": "Camera backup", "quantity": 3},
                {"id": "", "name": "Unkeyed", "quantity": ""},
            ])]),
        )

    def test_inspects_worksheet_and_reads_rows(self):
        schema = self.adapter.inspect_schema()
        self.assertEqual(schema["tables"][0]["name"], "Assets")
        self.assertEqual(schema["tables"][0]["columns"][2]["type"], "number")
        self.assertEqual(self.adapter.find_rows("Assets", "id", 1, 1)[0]["name"], "Camera")

    def test_finds_numeric_key_when_graph_url_passes_it_as_string(self):
        self.assertEqual(self.adapter.find_rows("Assets", "id", "1", 1)[0]["name"], "Camera")

    def test_finds_integer_looking_float_key_when_graph_url_passes_it_as_string(self):
        sheet = FakeWorksheet("Links", ["record_id"], [{"record_id": 184.0}])
        adapter = GoogleSheetsSourceAdapter({"spreadsheet_id": "sheet-id", "credential_ref": "ref"}, FakeSpreadsheet([sheet]))

        self.assertEqual(adapter.find_rows("Links", "record_id", "184", 1), [{"record_id": 184.0}])

    def test_ignores_trailing_blank_header_cells(self):
        sheet = FakeWorksheet("Links", ["name", "url", "", ""], [{"name": "Portal", "url": "https://example.test"}])
        adapter = GoogleSheetsSourceAdapter({"spreadsheet_id": "sheet-id", "credential_ref": "ref"}, FakeSpreadsheet([sheet]))

        self.assertEqual(adapter.inspect_schema()["tables"][0]["columns"], [
            {"name": "name", "type": "string", "nullable": False, "default": None, "primary_key": False},
            {"name": "url", "type": "string", "nullable": False, "default": None, "primary_key": False},
        ])

    def test_reports_worksheet_for_interior_blank_header(self):
        sheet = FakeWorksheet("Links", ["name", "", "url"], [{"name": "Portal", "url": "https://example.test"}])
        adapter = GoogleSheetsSourceAdapter({"spreadsheet_id": "sheet-id", "credential_ref": "ref"}, FakeSpreadsheet([sheet]))

        with self.assertRaisesRegex(ValueError, "工作表「Links」.*未命名欄位"):
            adapter.inspect_schema()

    def test_detects_duplicate_non_empty_keys(self):
        duplicates = self.adapter.duplicate_keys("Assets", "id")
        self.assertEqual(duplicates["duplicate_key_count"], 1)
        self.assertEqual(duplicates["duplicate_row_count"], 1)
        self.assertEqual(duplicates["samples"], [{"primary_key": 1, "occurrences": 2}])

    def test_parses_drive_xlsx_as_read_only_tables(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Assets"
        sheet.append(["asset_code", "name", "inspection_date"])
        sheet.append(["A-001", "Camera", date(2026, 4, 3)])
        sheet.append([None, None, None])
        stream = BytesIO()
        workbook.save(stream)

        tables = GoogleSheetsSourceAdapter._parse_excel(stream.getvalue())
        self.adapter._excel_file = True
        self.adapter._excel_tables = tables
        schema = self.adapter.inspect_schema()

        self.assertEqual(schema["file_format"], "xlsx")
        self.assertEqual(schema["tables"][0]["name"], "Assets")
        self.assertEqual(schema["tables"][0]["row_count"], 1)
        self.assertEqual(self.adapter.read_rows("Assets")[0]["inspection_date"], "2026-04-03T00:00:00")

    def test_rejects_legacy_xls_with_conversion_guidance(self):
        with self.assertRaisesRegex(ValueError, r"\.xls.*\.xlsx"):
            GoogleSheetsSourceAdapter._parse_excel(bytes.fromhex("d0cf11e0a1b11ae1"))


if __name__ == "__main__":
    unittest.main()
