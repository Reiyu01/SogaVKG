import unittest
from unittest.mock import patch
from fastapi import HTTPException

from app.api import builder


class BatchSourceCredentialsTests(unittest.TestCase):
    def test_switching_existing_google_source_to_environment_reference_removes_saved_secret(self):
        source = {'id': 'original', 'project_id': 'project-a', 'source_type': 'google_sheets', 'config': {'spreadsheet_id': 'old-sheet'}}
        body = builder.SourceProfileRequest(project_id='project-a', name='Sheet', source_type='google_sheets', source_id='original', config={'spreadsheet_id': 'new-sheet', 'credential_ref': 'GOOGLE_SA_JSON'})
        with patch.object(builder.state_repository, 'get_project', return_value={'id': 'project-a'}), patch.object(builder.state_repository, 'get_source', return_value=source), patch.object(builder.state_repository, 'save_source', return_value=source), patch.object(builder.state_repository, 'delete_source_credential') as delete_credential, patch.object(builder, 'redact_legacy_source_secrets', return_value=source):
            builder.save_source(body)
        delete_credential.assert_called_once_with('original', 'google_service_account')

    def test_google_credential_can_only_be_reused_within_project(self):
        source = {'id': 'original', 'project_id': 'project-a', 'source_type': 'google_sheets', 'config': {}}
        body = builder.SourceProfileRequest(project_id='project-b', name='Other sheet', source_type='google_sheets', config={'spreadsheet_id': 'sheet-b', 'credential_source_id': 'original'})
        with patch.object(builder.state_repository, 'get_project', return_value={'id': 'project-b'}), patch.object(builder.state_repository, 'get_source', return_value=source):
            with self.assertRaises(HTTPException) as error:
                builder.save_source(body)
        self.assertEqual(error.exception.status_code, 400)

    def test_shared_google_secret_is_reencrypted_for_new_source(self):
        source = {'id': 'original', 'project_id': 'project-a', 'source_type': 'google_sheets', 'config': {}}
        account = {'type': 'service_account', 'client_email': 'example@example.invalid', 'private_key': 'test-key'}
        body = builder.SourceProfileRequest(project_id='project-a', name='Other sheet', source_type='google_sheets', config={'spreadsheet_id': 'sheet-b', 'credential_source_id': 'original'})
        def save(value):
            return value
        with patch.object(builder.state_repository, 'get_project', return_value={'id': 'project-a'}), patch.object(builder.state_repository, 'get_source', return_value=source), patch.object(builder.state_repository, 'save_source', side_effect=save), patch.object(builder, 'source_config_with_runtime_password', return_value={'service_account_info': account}), patch.object(builder, 'ensure_credential_encryption_available'), patch.object(builder, 'store_source_credential') as store, patch.object(builder, 'redact_legacy_source_secrets', side_effect=lambda value: value):
            result = builder.save_source(body)
        self.assertEqual(result['config'], {'spreadsheet_id': 'sheet-b'})
        self.assertNotEqual(result['id'], source['id'])
        self.assertEqual(store.call_args.args[0]['id'], result['id'])


if __name__ == '__main__':
    unittest.main()
