import tempfile
import unittest
from pathlib import Path

from app.repositories.platform_state import PlatformStateRepository
from app.semantic.mapper import SemanticMapper
from app.semantic.schema_description import build_schema_description
from app.services.mapping_relations import mapping_relations


class EntityAlignmentTests(unittest.TestCase):
    def test_persists_concept_alignment_and_exposes_it_to_schema_description(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = PlatformStateRepository(root / "state.db")
            state.create_project({"id": "project-a", "name": "A"})
            alignment = state.save_entity_alignment({
                "id": "alignment-1", "project_id": "project-a",
                "source_entity": "GoogleSheetAsset", "target_entity": "Asset",
                "source_column": "asset_code", "target_column": "asset_code",
                "relation_type": "CONCEPT_EQUIVALENT_TO", "label": "同一概念",
            })
            self.assertEqual(state.list_entity_alignments("project-a"), [alignment])
            mappings = root / "mappings"; mappings.mkdir()
            (mappings / "asset.yaml").write_text("entity: Asset\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            (mappings / "google.yaml").write_text("entity: GoogleSheetAsset\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            description = build_schema_description(SemanticMapper(mappings), [alignment])
            self.assertIn("GoogleSheetAsset 與 Asset 是同一概念", description)
            self.assertIn("asset_code = asset_code", description)

    def test_exposes_mapping_relations_to_ai_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            mappings = Path(directory) / "mappings"; mappings.mkdir()
            (mappings / "asset.yaml").write_text("entity: Asset\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            (mappings / "ticket.yaml").write_text("entity: MaintenanceTicket\ningestion: {primary_key: id}\nproperties: {status: {column: status}}\nrelations:\n  maintenance_ticket:\n    ingestion: {foreign_key: asset_code, target_key: asset_code}\n    target: {entity: Asset}\n", encoding="utf-8")
            mapper = SemanticMapper(mappings)
            description = build_schema_description(mapper, mapping_relations=mapping_relations(mapper))
            self.assertIn("maintenance_ticket", description)
            self.assertIn("關聯到 Asset", description)

    def test_describes_cross_entity_handoff_direction_and_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            mappings = Path(directory) / "mappings"; mappings.mkdir()
            (mappings / "asset.yaml").write_text("entity: Assets\nproperties: {asset_code: {column: asset_code}}\n", encoding="utf-8")
            (mappings / "ticket.yaml").write_text("entity: MaintenanceTickets\nproperties: {asset_code: {column: asset_code}}\nrelations:\n  related_to:\n    ingestion: {foreign_key: asset_code, target_key: asset_code}\n    target: {entity: Assets}\n", encoding="utf-8")
            mapper = SemanticMapper(mappings)
            description = build_schema_description(mapper, mapping_relations=mapping_relations(mapper))
            # The ReAct agent may follow a relation in either direction.
            self.assertIn("relation_id=mapping:MaintenanceTickets:related_to: 可雙向 handoff", description)
            self.assertIn("Assets.asset_code 可連到 MaintenanceTickets.asset_code，反向亦可", description)


if __name__ == "__main__":
    unittest.main()
