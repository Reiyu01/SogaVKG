import unittest

from app.services.entity_alignment import preview_mapping_relation


class FakeAdapter:
    def __init__(self, rows):
        self.rows = rows

    def fetch_rows(self, _table, **_kwargs):
        return self.rows


class RelationRulePreviewTests(unittest.TestCase):
    def test_many_source_rows_to_one_target_is_publishable(self):
        preview = preview_mapping_relation(
            {"ingestion": {"table": "tickets"}},
            {"ingestion": {"table": "assets"}},
            FakeAdapter([{"asset_code": "A-1"}, {"asset_code": "A-1"}, {"asset_code": "A-2"}]),
            FakeAdapter([{"asset_code": "A-1"}, {"asset_code": "A-2"}]),
            "asset_code", "asset_code",
        )
        self.assertTrue(preview["publishable"])
        self.assertEqual(preview["matched_source_row_count"], 3)
        self.assertEqual(preview["match_rate"], 1)

    def test_duplicate_target_keys_are_valid_one_to_many_relations(self):
        preview = preview_mapping_relation(
            {"ingestion": {"table": "tickets"}},
            {"ingestion": {"table": "assets"}},
            FakeAdapter([{"asset_code": "A-1"}]),
            FakeAdapter([{"asset_code": "A-1"}, {"asset_code": "A-1"}]),
            "asset_code", "asset_code",
        )
        self.assertTrue(preview["publishable"])
        self.assertEqual(preview["cardinality"], "one_to_many")
        self.assertEqual(preview["blocking_errors"], [])
