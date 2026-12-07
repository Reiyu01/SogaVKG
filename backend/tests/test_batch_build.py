import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException
from app.api import builder
from app.api import query
from app.repositories.platform_state import PlatformStateRepository
from app.services import ingestion_job


class BatchBuildTests(unittest.TestCase):
    def test_auto_build_reuses_model_and_does_not_overwrite_a_concurrent_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = PlatformStateRepository(root / "state.db")
            state.create_project({"id": "p", "name": "Project"})
            path = root / "source.db"
            with sqlite3.connect(path) as database:
                database.executescript("""
                    CREATE TABLE assets (id INTEGER PRIMARY KEY, name TEXT);
                    INSERT INTO assets VALUES (1, 'Camera');
                    CREATE TABLE tickets (id INTEGER PRIMARY KEY, asset_id INTEGER REFERENCES assets(id));
                    INSERT INTO tickets VALUES (2, 1);
                """)
            state.save_source({"id": "shared", "project_id": "p", "name": "Source",
                               "source_type": "sqlite", "config": {"path": str(path)}})
            with (
                patch.object(builder, "state_repository", state),
                patch.object(builder, "PROJECT_MAPPING_ROOT", root),
                patch.object(query, "state_repository", state),
                patch.object(query, "PROJECT_MAPPING_ROOT", root),
                patch.object(ingestion_job, "repository", state),
                patch.object(builder, "get_mapper", wraps=builder.get_mapper) as load_mapper,
                patch.dict("os.environ", {"MY_EMBEDDING_BASE_URL": "", "MY_EMBEDDING_MODEL": ""}),
            ):
                def request(table):
                    return builder.AutoBuildRequest(
                        build_mode="auto_relations",
                        graph_group={"kind": "sheets", "key": "maintenance", "label": "維運"},
                        sources=[{"ref": "source", "source_id": "shared", "tables": [table]}],
                    )

                initial = builder._external_auto_build("p", request("assets"), BackgroundTasks())
                self.assertEqual(initial["status"], "published")
                self.assertEqual(load_mapper.call_count, 1)
                with patch.object(query, "get_mapper", side_effect=AssertionError("published graph should be warm")):
                    self.assertEqual(len(query.get_graph("p")["nodes"]), 1)
                groups = query.get_graph_groups("p", limit=30, offset=0, selected_group=None, model_revision=None)
                self.assertEqual([(group["label"], group["member_count"]) for group in groups["groups"]], [("維運", 1)])

                validate = builder._validate_mappings

                def edit_after_validation(project_id, build, mapper):
                    result = validate(project_id, build, mapper)
                    service = builder.get_mapping_service(project_id)
                    entity = initial["entities"][0]
                    service.save_mapping({**service.get_mapping(entity), "label": "Edited in Builder"})
                    return result

                with patch.object(builder, "_validate_mappings", side_effect=edit_after_validation):
                    with self.assertRaises(HTTPException) as conflict:
                        builder._external_auto_build("p", request("tickets"), BackgroundTasks())
                self.assertEqual(conflict.exception.status_code, 409)
                self.assertEqual(query.get_graph("p")["nodes"][0]["label"], "Edited in Builder")
                self.assertEqual(len(state.list_mapping_versions("p")), 1)

                second = builder._external_auto_build("p", request("tickets"), BackgroundTasks())
                self.assertEqual(second["status"], "published")
                graph = query.get_graph("p")
                self.assertEqual(len(graph["nodes"]), 2)
                self.assertEqual(len(graph["edges"]), 1)
                self.assertEqual(len(state.get_mapping_version("p", 2)["mappings"]), 2)
                with self.assertRaises(HTTPException) as changed:
                    query.get_graph_group_members(groups["groups"][0]["id"], "p", groups["model_revision"], limit=30, offset=0, entity=None)
                self.assertEqual(changed.exception.status_code, 409)

    def test_one_source_can_publish_multiple_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = PlatformStateRepository(root / 'state.db')
            state.create_project({'id': 'p', 'name': 'Project'})
            path = root / 'combined.db'
            with sqlite3.connect(path) as db:
                db.executescript('CREATE TABLE assets (id INTEGER PRIMARY KEY, name TEXT); CREATE TABLE tickets (id INTEGER PRIMARY KEY, asset_id INTEGER, summary TEXT); INSERT INTO assets VALUES (1, "Camera"); INSERT INTO tickets VALUES (10, 1, "Calibration");')
            state.save_source({'id': 'shared', 'project_id': 'p', 'name': 'Shared database', 'source_type': 'sqlite', 'config': {'path': str(path)}})
            mappings = [
                builder.MappingRequest(project_id='p', entity='Asset', source={}, ingestion={'source_id': 'shared', 'source_type': 'sqlite', 'source_table': 'assets', 'primary_key': 'id'}, properties={'name': {'column': 'name'}}),
                builder.MappingRequest(project_id='p', entity='Ticket', source={}, ingestion={'source_id': 'shared', 'source_type': 'sqlite', 'source_table': 'tickets', 'primary_key': 'id'}, properties={'summary': {'column': 'summary'}}, relations={'asset': {'target': {'entity': 'Asset'}, 'ingestion': {'foreign_key': 'asset_id', 'target_key': 'id'}}}),
            ]
            with patch.object(builder, 'state_repository', state), patch.object(builder, 'PROJECT_MAPPING_ROOT', root), patch.object(ingestion_job, 'repository', state):
                builder.replace_mappings(builder.MappingReplaceRequest(project_id='p', mappings=mappings))
                request = builder.BuildRequest(project_id='p', source_id='shared', validation_scope='affected', entity_names=['Ticket'])
                validation = builder.validate_mappings('p', request)
                self.assertTrue(validation['valid'], validation['errors'])
                self.assertEqual(set(validation['checked_entities']), {'Asset', 'Ticket'})
                preview = builder.build_preview('p', request)
                self.assertEqual({entity['entity'] for entity in preview['entities']}, {'Asset', 'Ticket'})
                self.assertEqual(builder.start_build(request)['status'], 'done')

    def test_two_sources_publish_and_ignore_unrelated_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = PlatformStateRepository(root / 'state.db')
            state.create_project({'id': 'p', 'name': 'Project'})
            for source_id in ('a', 'b'):
                path = root / f'{source_id}.db'
                with sqlite3.connect(path) as db:
                    db.execute('CREATE TABLE records (id INTEGER PRIMARY KEY, name TEXT, related_id INTEGER)')
                    db.execute('INSERT INTO records VALUES (1, ?, ?)', (source_id, 1 if source_id == 'a' else None))
                state.save_source({'id': source_id, 'project_id': 'p', 'name': source_id, 'source_type': 'sqlite', 'config': {'path': str(path)}})
            state.save_source({'id': 'unrelated', 'project_id': 'p', 'name': 'unrelated', 'source_type': 'sqlite', 'config': {'path': str(root / 'missing' / 'source.db')}})
            mappings = [builder.MappingRequest(project_id='p', entity=f'Record_{source_id}', source={}, ingestion={'source_id': source_id, 'source_type': 'sqlite', 'source_table': 'records', 'primary_key': 'id'}, properties={'name': {'column': 'name', 'type': 'string'}}, relations=({'related': {'target': {'entity': 'Record_b'}, 'ingestion': {'foreign_key': 'related_id', 'target_key': 'id'}}} if source_id == 'a' else {})) for source_id in ('a', 'b')]
            with patch.object(builder, 'state_repository', state), patch.object(builder, 'PROJECT_MAPPING_ROOT', root), patch.object(ingestion_job, 'repository', state):
                builder.replace_mappings(builder.MappingReplaceRequest(project_id='p', mappings=mappings))
                request = builder.BuildRequest(project_id='p', source_id='a', validation_scope='affected', entity_names=['Record_a'])
                validation = builder.validate_mappings('p', request)
                self.assertTrue(validation['valid'], validation['errors'])
                self.assertEqual(set(validation['checked_entities']), {'Record_a', 'Record_b'})
                preview = builder.build_preview('p', request)
                self.assertEqual({entity['entity'] for entity in preview['entities']}, {'Record_a', 'Record_b'})
                result = builder.start_build(request)
                self.assertEqual(result['status'], 'done')
                self.assertEqual(len(state.list_mapping_versions('p')), 1)


if __name__ == '__main__':
    unittest.main()
