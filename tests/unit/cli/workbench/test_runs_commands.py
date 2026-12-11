"""Unit tests for workbench runs commands"""
import unittest
from unittest.mock import Mock, patch
from click.testing import CliRunner
from click import Group

from dnastack.cli.commands.workbench.runs.commands import init_runs_commands
import json

from requests import Response

from dnastack.client.workbench.ewes.models import (
    ExtendedRunListOptions, BatchRunRequest, BatchRunResponse, 
    MinimalExtendedRun, OrchestrationRunsResponse, EngineParamPreset
)
from dnastack.cli.helpers.exporter import normalize
from dnastack.http.session import ClientError, ServerError
from dnastack.client.workbench.common.models import State
from dnastack.client.workbench.storage.models import StorageAccount


class TestRunsListCommand(unittest.TestCase):
    """Unit tests for runs list command with new filtering options"""
    
    def setUp(self):
        self.runner = CliRunner()
        self.mock_ewes_client = Mock()
        
        # Mock runs data
        self.mock_runs = [
            {
                "run_id": "run-1", 
                "state": "COMPLETE",
                "samples": [{"id": "sample-1", "storage_account_id": "storage-1"}]
            },
            {
                "run_id": "run-2", 
                "state": "RUNNING",
                "samples": [{"id": "sample-2", "storage_account_id": "storage-2"}]
            }
        ]
        self.mock_ewes_client.list_runs.return_value = self.mock_runs
        
        # Create command group
        self.group = Group()
        init_runs_commands(self.group)

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_list_runs_with_sample_filter(self, mock_get_client):
        """Test runs list with sample ID filter"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group, 
            ['list', '--sample', 'sample-1', '--sample', 'sample-2']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Verify sample filters were passed correctly
        call_args = self.mock_ewes_client.list_runs.call_args[0][0]
        self.assertIsInstance(call_args, ExtendedRunListOptions)
        self.assertEqual(call_args.sample_ids, ['sample-1', 'sample-2'])

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_list_runs_with_storage_account_filter(self, mock_get_client):
        """Test runs list with storage account filter"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group, 
            ['list', '--storage-account', 'storage-123']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Verify storage account filter was passed correctly
        call_args = self.mock_ewes_client.list_runs.call_args[0][0]
        self.assertEqual(call_args.storage_account_id, 'storage-123')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_list_runs_with_combined_filters(self, mock_get_client):
        """Test runs list with both sample and storage account filters"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group, 
            ['list', 
             '--sample', 'sample-1', 
             '--sample', 'sample-2',
             '--storage-account', 'storage-123',
             '--state', 'COMPLETE']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Verify all filters were passed correctly
        call_args = self.mock_ewes_client.list_runs.call_args[0][0]
        self.assertEqual(call_args.sample_ids, ['sample-1', 'sample-2'])
        self.assertEqual(call_args.storage_account_id, 'storage-123')
        self.assertEqual(call_args.state, [State.COMPLETE])


class TestRunsSubmitCommand(unittest.TestCase):
    """Unit tests for runs submit command with new sample options"""
    
    def setUp(self):
        self.runner = CliRunner()
        self.mock_ewes_client = Mock()
        self.test_workflow_url = "workflow-id/version-1.0"
        self.test_engine_id = "test-engine-id"
        
        # Mock the submit_batch response
        self.mock_batch_response = BatchRunResponse(runs=[
            MinimalExtendedRun(run_id="run-1", state="QUEUED"),
        ])
        self.mock_ewes_client.submit_batch.return_value = self.mock_batch_response
        
        # Mock the list_engines response for default engine
        mock_engine = Mock()
        mock_engine.default = True
        mock_engine.id = self.test_engine_id
        self.mock_ewes_client.list_engines.return_value = [mock_engine]
        self.mock_ewes_client.namespace = 'test-ns'

        # Storage account lookup used when --sample is given without --storage-account
        storage_client_patcher = patch('dnastack.cli.commands.workbench.utils.get_storage_client')
        self.mock_get_storage_client = storage_client_patcher.start()
        self.addCleanup(storage_client_patcher.stop)
        self.mock_storage_client = self.mock_get_storage_client.return_value
        self.mock_storage_client.list_storage_accounts.side_effect = \
            lambda *args, **kwargs: iter([StorageAccount(id='sa-default')])
        
        # Create command group
        self.group = Group()
        init_runs_commands(self.group)

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_new_sample_flag(self, mock_get_client):
        """Test runs submit with new --sample flag (preferred over --samples)"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, 
             '--sample', 'sample-1', 
             '--sample', 'sample-2']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Verify submit_batch was called
        self.mock_ewes_client.submit_batch.assert_called_once()
        
        # Get the actual BatchRunRequest that was submitted
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        
        # Verify the batch request structure
        self.assertIsInstance(batch_request, BatchRunRequest)
        self.assertEqual(batch_request.workflow_url, self.test_workflow_url)
        self.assertEqual(len(batch_request.samples), 2)
        
        # Verify the samples
        self.assertEqual(batch_request.samples[0].id, 'sample-1')
        self.assertEqual(batch_request.samples[1].id, 'sample-2')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_sample_and_storage_account(self, mock_get_client):
        """Test runs submit with --sample and --storage-account flags"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, 
             '--sample', 'sample-1', 
             '--sample', 'sample-2',
             '--storage-account', 'storage-123']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Get the actual BatchRunRequest that was submitted
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        
        # Verify the samples have the storage account ID
        self.assertEqual(len(batch_request.samples), 2)
        self.assertEqual(batch_request.samples[0].id, 'sample-1')
        self.assertEqual(batch_request.samples[0].storage_account_id, 'storage-123')
        self.assertEqual(batch_request.samples[1].id, 'sample-2')
        self.assertEqual(batch_request.samples[1].storage_account_id, 'storage-123')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_deprecated_samples_flag(self, mock_get_client):
        """Test runs submit with deprecated --samples flag (backward compatibility)"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, 
             '--samples', 'sample-1,sample-2,sample-3']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Get the actual BatchRunRequest that was submitted
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        
        # Verify the samples were parsed from the comma-separated list
        self.assertEqual(len(batch_request.samples), 3)
        self.assertEqual(batch_request.samples[0].id, 'sample-1')
        self.assertEqual(batch_request.samples[1].id, 'sample-2')
        self.assertEqual(batch_request.samples[2].id, 'sample-3')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_both_sample_flags_prefer_new(self, mock_get_client):
        """Test that new --sample flag takes precedence over deprecated --samples"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, 
             '--sample', 'sample-new-1',
             '--sample', 'sample-new-2', 
             '--samples', 'sample-old-1,sample-old-2']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Get the actual BatchRunRequest that was submitted
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        
        # Verify the new --sample flags were used, not the deprecated --samples
        self.assertEqual(len(batch_request.samples), 2)
        self.assertEqual(batch_request.samples[0].id, 'sample-new-1')
        self.assertEqual(batch_request.samples[1].id, 'sample-new-2')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_dry_run_and_samples(self, mock_get_client):
        """Test runs submit with dry run and samples"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, 
             '--sample', 'sample-1',
             '--storage-account', 'storage-123',
             '--dry-run']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Verify submit_batch was NOT called for dry run
        self.mock_ewes_client.submit_batch.assert_not_called()
        
        # Verify the dry run output contains the expected structure
        import json
        output = json.loads(result.output)
        self.assertEqual(output["workflow_url"], self.test_workflow_url)
        self.assertEqual(len(output["samples"]), 1)
        self.assertEqual(output["samples"][0]["id"], "sample-1")
        self.assertEqual(output["samples"][0]["storage_account_id"], "storage-123")

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_engine_params_keep_inline_json_whole_and_override_presets(self, mock_get_client):
        mock_get_client.return_value = self.mock_ewes_client
        self.mock_ewes_client.get_engine_param_preset.return_value = EngineParamPreset(
            id='my-preset', name='my', preset_values={'cpu': 4, 'disk': 10}, engine_id=self.test_engine_id)

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, '--dry-run',
             '--engine-params', 'my-preset,{"cpu": 8, "memory": "8G"}']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(result.output)['default_workflow_engine_parameters'],
                         {'cpu': 8, 'disk': 10, 'memory': '8G'})

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_invalid_engine_params_are_a_usage_error_before_any_call(self, mock_get_client):
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, '--sample', 'sample-1', '--engine-params', '{"cpu": 4, "x": 1']
        )

        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn('--engine-params', result.output)
        mock_get_client.assert_not_called()
        self.mock_storage_client.list_storage_accounts.assert_not_called()

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_without_samples(self, mock_get_client):
        """Test runs submit without any samples (should work)"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, 
             '--workflow-params', 'test.param=value']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Get the actual BatchRunRequest that was submitted
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        
        # Verify no samples were added
        self.assertIsNone(batch_request.samples)

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_storage_account_without_samples(self, mock_get_client):
        """Test that storage account flag without samples still works"""
        mock_get_client.return_value = self.mock_ewes_client
        
        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url,
             '--storage-account', 'storage-123']
        )
        
        self.assertEqual(result.exit_code, 0)
        
        # Get the actual BatchRunRequest that was submitted
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        
        # Verify no samples were added when no sample IDs provided
        self.assertIsNone(batch_request.samples)
        self.mock_get_storage_client.assert_not_called()

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_sample_without_storage_account_uses_only_storage_account(self, mock_get_client):
        """Test that --sample without --storage-account defaults to the namespace's only storage account"""
        mock_get_client.return_value = self.mock_ewes_client

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url,
             '--sample', 'sample-1',
             '--sample', 'sample-2']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.mock_get_storage_client.assert_called_once_with(context_name=None, namespace='test-ns')
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        self.assertEqual([s.storage_account_id for s in batch_request.samples], ['sa-default', 'sa-default'])

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_deprecated_samples_flag_without_storage_account_uses_only_storage_account(self, mock_get_client):
        """Test that the deprecated --samples flag also defaults to the namespace's only storage account"""
        mock_get_client.return_value = self.mock_ewes_client

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, '--samples', 'sample-1,sample-2']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        self.assertEqual([s.storage_account_id for s in batch_request.samples], ['sa-default', 'sa-default'])

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_dry_run_shows_resolved_storage_account(self, mock_get_client):
        """Test that --dry-run output includes the storage account chosen by default"""
        mock_get_client.return_value = self.mock_ewes_client

        result = CliRunner(mix_stderr=False).invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, '--sample', 'sample-1', '--dry-run']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn('sa-default', result.stderr)
        import json
        output = json.loads(result.stdout)
        self.assertEqual(output["samples"][0]["storage_account_id"], "sa-default")

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_sample_and_explicit_storage_account_skips_lookup(self, mock_get_client):
        """Test that an explicit --storage-account is used without listing storage accounts"""
        mock_get_client.return_value = self.mock_ewes_client

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, '--sample', 'sample-1', '--storage-account', 'sa-explicit']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.mock_get_storage_client.assert_not_called()

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_sample_fails_when_namespace_has_multiple_storage_accounts(self, mock_get_client):
        """Test that --sample without --storage-account fails when the storage account is ambiguous"""
        mock_get_client.return_value = self.mock_ewes_client
        self.mock_storage_client.list_storage_accounts.side_effect = \
            lambda *args, **kwargs: iter([StorageAccount(id='sa-1'), StorageAccount(id='sa-2')])

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, '--sample', 'sample-1']
        )

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('--storage-account', result.output)
        self.assertIn('dnastack workbench storage list', result.output)
        self.mock_ewes_client.submit_batch.assert_not_called()

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_with_sample_fails_when_namespace_has_no_storage_accounts(self, mock_get_client):
        """Test that --sample without --storage-account fails when the namespace has no storage accounts"""
        mock_get_client.return_value = self.mock_ewes_client
        self.mock_storage_client.list_storage_accounts.side_effect = lambda *args, **kwargs: iter([])

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url, '--sample', 'sample-1']
        )

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('No storage accounts', result.output)
        self.mock_ewes_client.submit_batch.assert_not_called()

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_run_request_sample_without_storage_account_uses_only_storage_account(self, mock_get_client):
        """Test that samples in --run-request JSON without a storage account default to the only storage account"""
        mock_get_client.return_value = self.mock_ewes_client

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url,
             '--run-request', '{"samples": [{"id": "sample-1"}]}']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        self.assertEqual(batch_request.run_requests[0].samples[0].storage_account_id, 'sa-default')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_run_request_sample_with_storage_account_is_kept_without_lookup(self, mock_get_client):
        """Test that a storage account given in --run-request JSON is kept and no lookup is made"""
        mock_get_client.return_value = self.mock_ewes_client

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url,
             '--run-request', '{"samples": [{"id": "sample-1", "storage_account_id": "sa-json"}]}',
             '--storage-account', 'sa-flag']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.mock_get_storage_client.assert_not_called()
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        self.assertEqual(batch_request.run_requests[0].samples[0].storage_account_id, 'sa-json')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_run_request_sample_without_storage_account_uses_storage_account_flag(self, mock_get_client):
        """Test that --storage-account fills in samples in --run-request JSON that have no storage account"""
        mock_get_client.return_value = self.mock_ewes_client

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url,
             '--run-request', '{"samples": [{"id": "sample-1"}]}',
             '--storage-account', 'sa-flag']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.mock_get_storage_client.assert_not_called()
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        self.assertEqual(batch_request.run_requests[0].samples[0].storage_account_id, 'sa-flag')

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_looks_up_storage_account_once_for_sample_flag_and_run_requests(self, mock_get_client):
        """Test that the storage account lookup runs once when --sample and --run-request samples both need it"""
        mock_get_client.return_value = self.mock_ewes_client

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url,
             '--sample', 'sample-1',
             '--run-request', '{"samples": [{"id": "sample-2"}]}',
             '--run-request', '{"samples": [{"id": "sample-3"}]}']
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.mock_storage_client.list_storage_accounts.assert_called_once()
        batch_request = self.mock_ewes_client.submit_batch.call_args[0][0]
        self.assertEqual(batch_request.samples[0].storage_account_id, 'sa-default')
        self.assertEqual([r.samples[0].storage_account_id for r in batch_request.run_requests],
                         ['sa-default', 'sa-default'])

    @patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client')
    def test_submit_run_request_sample_fails_when_namespace_has_multiple_storage_accounts(self, mock_get_client):
        """Test that a --run-request sample without a storage account fails when the storage account is ambiguous"""
        mock_get_client.return_value = self.mock_ewes_client
        self.mock_storage_client.list_storage_accounts.side_effect = \
            lambda *args, **kwargs: iter([StorageAccount(id='sa-1'), StorageAccount(id='sa-2')])

        result = self.runner.invoke(
            self.group,
            ['submit', '--url', self.test_workflow_url,
             '--run-request', '{"samples": [{"id": "sample-1"}]}']
        )

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('--storage-account', result.output)
        self.mock_ewes_client.submit_batch.assert_not_called()


class TestRunsOrchestrateCommand(unittest.TestCase):
    """Unit tests for runs orchestrate command"""

    def setUp(self):
        self.runner = CliRunner()
        self.mock_ewes_client = Mock()
        self.mock_ewes_client.namespace = 'test-ns'
        self.mock_ewes_client.orchestrate.return_value = OrchestrationRunsResponse(
            orchestration_runs=[{'samples': [{'id': 's1', 'storage_account_id': 'sa-1'}],
                                 'runs': [{'workflow_id': 'wf-1', 'reused': False}]}],
            grouping=[{'workflow_id': 'wf-1', 'workflow_version_id': 'v1', 'rule': 'family', 'excluded': []}])
        engine = Mock(default=True, id='engine-1')
        self.mock_ewes_client.list_engines.return_value = [engine]
        self.mock_ewes_client.list_engine_param_presets.return_value = [
            EngineParamPreset(id='p1', name='other', default=False, preset_values={'other': 1}, engine_id='engine-1'),
            EngineParamPreset(id='p2', name='default', default=True, preset_values={'cpu': 4}, engine_id='engine-1'),
        ]
        self.base_args = ['orchestrate', '--workflow', 'wf-1', '--version', 'v1', '--storage-account', 'sa-1']

        patcher = patch('dnastack.cli.commands.workbench.runs.commands.get_ewes_client',
                        return_value=self.mock_ewes_client)
        patcher.start()
        self.addCleanup(patcher.stop)

        storage_patcher = patch('dnastack.cli.commands.workbench.utils.get_storage_client')
        self.mock_storage_client = storage_patcher.start().return_value
        self.addCleanup(storage_patcher.stop)

        self.group = Group()
        init_runs_commands(self.group)

    def _invoke(self, *extra):
        return self.runner.invoke(self.group, [*self.base_args, *extra])

    def _invoke_without_storage_account(self, *extra):
        return self.runner.invoke(self.group, ['orchestrate', '--workflow', 'wf-1', '--version', 'v1', *extra])

    @staticmethod
    def _http_error(error_class, status, msg):
        response = Response()
        response.status_code = status
        response._content = json.dumps({'msg': msg}).encode()
        return error_class(response)

    def _sent(self) -> dict:
        request = self.mock_ewes_client.orchestrate.call_args[0][0]
        return request.model_dump(exclude_unset=True)

    def test_request_has_no_ingest_variants_and_no_sample_groups(self):
        for extra in ([], ['--preview']):
            with self.subTest(extra=extra):
                result = self._invoke('--sample', 's1', '--sample', 's2', *extra)

                self.assertEqual(result.exit_code, 0, result.output)
                sent = self._sent()
                self.assertNotIn('sample_groups', sent)
                self.assertNotIn('ingest_variants', sent['request_templates'][0])
                self.assertEqual(sent['dry_run'], bool(extra))

    def test_dry_run_is_not_an_option(self):
        result = self._invoke('--sample', 's1', '--dry-run')

        self.assertNotEqual(result.exit_code, 0)
        self.mock_ewes_client.orchestrate.assert_not_called()

    def test_help_of_submit_and_orchestrate_points_to_the_other(self):
        submit_help = self.runner.invoke(self.group, ['submit', '--help']).output
        orchestrate_help = self.runner.invoke(self.group, ['orchestrate', '--help']).output

        self.assertIn('runs orchestrate', submit_help)
        self.assertIn('runs submit', orchestrate_help)
        self.assertIn('--preview', orchestrate_help)

    def test_no_ingest_variants_sends_false(self):
        result = self._invoke('--sample', 's1', '--no-ingest-variants')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIs(self._sent()['request_templates'][0]['ingest_variants'], False)

    def test_storage_account_lands_on_every_sample(self):
        result = self._invoke('--sample', 's1', '--sample', 's2')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self._sent()['samples'],
                         [{'id': 's1', 'storage_account_id': 'sa-1'}, {'id': 's2', 'storage_account_id': 'sa-1'}])

    def test_workflow_and_default_engine_are_sent(self):
        result = self._invoke('--sample', 's1')

        self.assertEqual(result.exit_code, 0, result.output)
        sent = self._sent()
        template = sent['request_templates'][0]
        self.assertEqual((template['workflow_id'], template['workflow_version_id'], template['workflow_url']),
                         ('wf-1', 'v1', 'wf-1/v1'))
        self.assertEqual((sent['engine_id'], template['engine_id']), ('engine-1', 'engine-1'))

    def test_without_engine_params_sends_engine_id_and_default_preset_values(self):
        result = self._invoke('--sample', 's1')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self._sent()['request_templates'][0]['default_workflow_engine_parameters'],
                         {'engine_id': 'engine-1', 'cpu': 4})

    def test_engine_params_flag_sends_the_given_values(self):
        result = self._invoke('--sample', 's1', '--engine-params', '{"memory": "8G"}')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self._sent()['request_templates'][0]['default_workflow_engine_parameters'],
                         {'memory': '8G'})
        self.mock_ewes_client.list_engine_param_presets.assert_not_called()

    def test_without_default_preset_sends_the_engine_id_only(self):
        self.mock_ewes_client.list_engine_param_presets.return_value = []

        result = self._invoke('--sample', 's1')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self._sent()['request_templates'][0]['default_workflow_engine_parameters'],
                         {'engine_id': 'engine-1'})

    def test_prints_the_server_response_as_json(self):
        result = self._invoke('--sample', 's1')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(result.output), normalize(self.mock_ewes_client.orchestrate.return_value))

    def test_without_sample_fails_and_calls_nothing(self):
        result = self._invoke()

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('--sample', result.output)
        self.mock_ewes_client.orchestrate.assert_not_called()

    def test_server_refusals_print_the_message_and_exit_non_zero(self):
        refusals = [
            (ClientError, 422, "Grouping rule 'by-family' of wf-1 v1 timed out after 5 seconds"),
            (ServerError, 503, 'Could not read the selected samples. No runs were created. Try again.'),
        ]
        for error_class, status, msg in refusals:
            with self.subTest(status=status):
                self.mock_ewes_client.orchestrate.side_effect = self._http_error(error_class, status, msg)

                result = self._invoke('--sample', 's1')

                self.assertNotEqual(result.exit_code, 0)
                self.assertIn(msg, result.output)

    def test_engine_params_preset_id_is_merged_into_the_request(self):
        self.mock_ewes_client.get_engine_param_preset.return_value = EngineParamPreset(
            id='my-preset', name='my', preset_values={'cpu': 8}, engine_id='engine-1')

        result = self._invoke('--sample', 's1', '--engine-params', 'my-preset,memory=8G')

        self.assertEqual(result.exit_code, 0, result.output)
        self.mock_ewes_client.get_engine_param_preset.assert_called_once_with('engine-1', 'my-preset')
        self.assertEqual(self._sent()['request_templates'][0]['default_workflow_engine_parameters'],
                         {'memory': '8G', 'cpu': 8})

    def test_inline_json_engine_params_with_several_keys_are_kept_whole(self):
        self.mock_ewes_client.get_engine_param_preset.return_value = EngineParamPreset(
            id='my-preset', name='my', preset_values={'disk': 10}, engine_id='engine-1')
        cases = {'{"cpu": 4, "memory": "8G"}': {'cpu': 4, 'memory': '8G'},
                 'my-preset,{"cpu": 4, "memory": "8G"},zone=a': {'disk': 10, 'cpu': 4, 'memory': '8G', 'zone': 'a'}}
        for engine_params, expected in cases.items():
            with self.subTest(engine_params=engine_params):
                result = self._invoke('--sample', 's1', '--engine-params', engine_params)

                self.assertEqual(result.exit_code, 0, result.output)
                self.assertEqual(self._sent()['request_templates'][0]['default_workflow_engine_parameters'], expected)

    def test_explicit_engine_params_override_preset_values(self):
        self.mock_ewes_client.get_engine_param_preset.return_value = EngineParamPreset(
            id='my-preset', name='my', preset_values={'cpu': 4, 'memory': '8G'}, engine_id='engine-1')

        result = self._invoke('--sample', 's1', '--engine-params', 'my-preset,cpu=16')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self._sent()['request_templates'][0]['default_workflow_engine_parameters'],
                         {'cpu': '16', 'memory': '8G'})

    def test_invalid_engine_params_are_a_usage_error_before_any_call(self):
        for engine_params in ('-', '{"cpu": 4, "memory": "8G"', '@missing-file.json'):
            with self.subTest(engine_params=engine_params):
                result = self._invoke_without_storage_account('--sample', 's1', '--engine-params', engine_params)

                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn('--engine-params', result.output)
                self.mock_storage_client.list_storage_accounts.assert_not_called()
                self.mock_ewes_client.list_engines.assert_not_called()
                self.mock_ewes_client.get_engine_param_preset.assert_not_called()
                self.mock_ewes_client.orchestrate.assert_not_called()

    def test_tags_that_are_not_a_json_object_are_a_usage_error_before_any_call(self):
        for tags in ('null', '[1, 2]', '123', '{not json'):
            with self.subTest(tags=tags):
                result = self._invoke('--sample', 's1', '--tags', tags)

                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn('--tags', result.output)
                self.mock_ewes_client.list_engines.assert_not_called()
                self.mock_storage_client.list_storage_accounts.assert_not_called()
                self.mock_ewes_client.orchestrate.assert_not_called()

    def test_missing_engine_param_preset_fails_and_calls_nothing(self):
        self.mock_ewes_client.get_engine_param_preset.side_effect = self._http_error(ClientError, 404, 'no such preset')

        result = self._invoke('--sample', 's1', '--engine-params', 'my-preset')

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('UnableToFindParameterError: Unable to find engine parameter preset with id my-preset',
                      result.output)
        self.mock_ewes_client.orchestrate.assert_not_called()

    def test_other_preset_lookup_errors_are_not_reported_as_a_missing_preset(self):
        for error in (self._http_error(ClientError, 403, 'forbidden'),
                      self._http_error(ServerError, 503, 'unavailable'),
                      ConnectionError('connection reset')):
            with self.subTest(error=error):
                self.mock_ewes_client.get_engine_param_preset.side_effect = error

                result = self._invoke('--sample', 's1', '--engine-params', 'my-preset')

                self.assertNotEqual(result.exit_code, 0)
                self.assertNotIn('Unable to find engine parameter preset', result.output)
                self.assertIn(type(error).__name__, result.output)
                self.mock_ewes_client.orchestrate.assert_not_called()

    def test_engine_flag_is_sent_without_looking_up_the_default_engine(self):
        result = self._invoke('--sample', 's1', '--engine', 'engine-2')

        self.assertEqual(result.exit_code, 0, result.output)
        sent = self._sent()
        self.assertEqual((sent['engine_id'], sent['request_templates'][0]['engine_id']), ('engine-2', 'engine-2'))
        self.mock_ewes_client.list_engines.assert_not_called()
        self.mock_ewes_client.list_engine_param_presets.assert_called_once()
        self.assertEqual(self.mock_ewes_client.list_engine_param_presets.call_args[0][0], 'engine-2')

    def test_no_default_engine_fails_and_calls_nothing(self):
        self.mock_ewes_client.list_engines.return_value = [Mock(default=False, id='engine-1')]

        result = self._invoke('--sample', 's1')

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('No default engine found', result.output)
        self.mock_ewes_client.orchestrate.assert_not_called()

    def test_tags_are_sent_exactly(self):
        result = self._invoke('--sample', 's1', '--tags', '{"project": "p1", "empty": null, "n": 3}')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self._sent()['tags'], {'project': 'p1', 'empty': None, 'n': 3})

    def test_without_tags_none_are_sent(self):
        result = self._invoke('--sample', 's1')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn('tags', self._sent())

    def test_the_only_storage_account_is_used_when_none_is_given(self):
        self.mock_storage_client.list_storage_accounts.side_effect = \
            lambda *a, **k: iter([StorageAccount(id='sa-only')])

        result = self._invoke_without_storage_account('--sample', 's1')

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self._sent()['samples'], [{'id': 's1', 'storage_account_id': 'sa-only'}])

    def test_zero_or_several_storage_accounts_fail_and_call_nothing(self):
        cases = {'No storage accounts found': [],
                 '--storage-account': [StorageAccount(id='sa-1'), StorageAccount(id='sa-2')]}
        for expected, accounts in cases.items():
            with self.subTest(expected=expected):
                self.mock_storage_client.list_storage_accounts.side_effect = \
                    lambda *a, accounts=accounts, **k: iter(accounts)

                result = self._invoke_without_storage_account('--sample', 's1')

                self.assertNotEqual(result.exit_code, 0)
                self.assertIn(expected, result.output)
                self.mock_ewes_client.orchestrate.assert_not_called()


if __name__ == '__main__':
    unittest.main()