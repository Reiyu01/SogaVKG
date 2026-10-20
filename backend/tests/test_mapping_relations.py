import tempfile
import unittest
from pathlib import Path

from app.semantic.mapper import SemanticMapper
from app.services.mapping_relations import mapping_relations, migrate_legacy_relations, represented_legacy_relation_ids


class MappingRelationsTests(unittest.TestCase):
    def test_derives_adaptive_handoff_metadata_from_mapping_yaml(self):
        with tempfile.TemporaryDirectory() as directory:
            mappings = Path(directory)
            (mappings / "assets.yaml").write_text("entity: Assets\ningestion: {primary_key: id}\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            (mappings / "tickets.yaml").write_text("entity: MaintenanceTickets\ningestion: {primary_key: ticket_no}\nproperties: {asset_code: {column: asset_code}}\nrelations:\n  related_to:\n    ingestion: {foreign_key: asset_code, target_key: asset_code}\n    target: {entity: Assets}\n", encoding="utf-8")
            mapper = SemanticMapper(mappings)

            self.assertEqual(mapping_relations(mapper), [{
                "id": "mapping:MaintenanceTickets:related_to",
                "source_entity": "MaintenanceTickets", "relation_name": "related_to",
                "target_entity": "Assets", "source_column": "asset_code",
                "target_column": "asset_code", "display_property": None,
                "definition_source": "mapping",
            }])

    def test_migrates_legacy_rule_only_when_mapping_has_no_relation(self):
        with tempfile.TemporaryDirectory() as directory:
            mappings = Path(directory)
            (mappings / "assets.yaml").write_text("entity: Assets\ningestion: {primary_key: id}\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            (mappings / "tickets.yaml").write_text("entity: MaintenanceTickets\ningestion: {primary_key: ticket_no}\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            mapper = SemanticMapper(mappings)
            legacy = [{"source_entity": "MaintenanceTickets", "relation_name": "related_to", "target_entity": "Assets", "source_column": "asset_code", "target_column": "asset_code", "display_property": "name"}]
            changed = migrate_legacy_relations(mapper, legacy)
            self.assertEqual(len(changed), 1)
            self.assertEqual(mapping_relations(mapper)[0]["id"], "mapping:MaintenanceTickets:related_to")
            self.assertEqual(mapper.get_entity("MaintenanceTickets")["relations"]["related_to"]["display"]["property"], "name")

    def test_mapping_definition_wins_over_stale_legacy_rule(self):
        with tempfile.TemporaryDirectory() as directory:
            mappings = Path(directory)
            (mappings / "assets.yaml").write_text("entity: Assets\ningestion: {primary_key: id}\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            (mappings / "tickets.yaml").write_text("entity: MaintenanceTickets\ningestion: {primary_key: ticket_no}\nproperties: {asset_code: {column: asset_code}}\nrelations:\n  related_to:\n    ingestion: {foreign_key: mapped_code, target_key: asset_code}\n    target: {entity: Assets}\n", encoding="utf-8")
            mapper = SemanticMapper(mappings)
            self.assertEqual(migrate_legacy_relations(mapper, [{"source_entity": "MaintenanceTickets", "relation_name": "related_to", "target_entity": "Assets", "source_column": "stale_code", "target_column": "wrong_key"}]), [])
            self.assertEqual(mapping_relations(mapper)[0]["source_column"], "mapped_code")

    def test_legacy_row_is_consumed_only_after_mapping_has_relation(self):
        with tempfile.TemporaryDirectory() as directory:
            mappings = Path(directory)
            (mappings / "assets.yaml").write_text("entity: Assets\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            (mappings / "tickets.yaml").write_text("entity: MaintenanceTickets\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            mapper = SemanticMapper(mappings)
            legacy = [{"id": "legacy-1", "source_entity": "MaintenanceTickets", "relation_name": "related_to", "target_entity": "Assets", "source_column": "asset_code", "target_column": "asset_code"}]
            self.assertEqual(represented_legacy_relation_ids(mapper, legacy), [])
            migrate_legacy_relations(mapper, legacy)
            self.assertEqual(represented_legacy_relation_ids(mapper, legacy), ["legacy-1"])


if __name__ == "__main__":
    unittest.main()
