"""Batch exercises the real checkpoint state machine with model-free fixtures."""
import argparse
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from fixture_runtime import FixtureRuntime
from support import create_run, temporary_directory
from test_checkpoint_pipeline import FakeEvaluator, IMAGE
from principiis import batch, evaluation_cleanup, operator, pipeline
from principiis.run_store import RunStore, digest


class Batch(unittest.TestCase):
    def setUp(self):
        directory = temporary_directory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.args = argparse.Namespace(runs_root=str(self.root), run='run', max_dev_attempts=2)
        store = create_run(self.root / 'run', steps=3, run_mode='qualification',
                           runtime={'image': IMAGE, 'docker': 'docker', 'argv': [sys.executable, '-c',
                                                            'from pathlib import Path; Path("ok").touch()']})
        declaration = self.root / 'declaration.json'
        manifest = {'version': 'fixture', 'files': {}, 'runtime_image': IMAGE,
                    'steps': {step: {} for step in store.step_ids}}
        declaration.write_text(json.dumps(manifest))
        store.bind(dict(manifest_sha256=digest(declaration), package_sha256=digest(declaration),
                        declaration=manifest, version='fixture', files={}), declaration, declaration)
        self.evaluator = FakeEvaluator('evaluator_error')
        self.commands = []

    def execute(self, args):
        self.commands.append((args.command, args.step))
        store = operator.open_run(args)
        if args.command == 'develop':
            runtime = FixtureRuntime(store.root / 'runtime.json')
            if len(self.commands) == 1:
                runtime.config['argv'] = [sys.executable, '-c', 'raise SystemExit(1)']
            pipeline.develop(store, args.step, retry=args.retry, runtime=runtime)
        elif args.command == 'evaluate':
            result = pipeline.evaluate(store, args.step, rerun=False, evaluator=self.evaluator)
            if not self.evaluator.removed:
                allocation = Path(result['runtime_allocation'])
                record = json.loads(allocation.read_text())
                record['containers'] = {'application': 'po-app-' + 'a' * 32, 'evaluator': 'po-eval-' + 'b' * 32}
                allocation.write_text(json.dumps(record))
        elif args.command == 'cleanup-evaluation':
            with patch.object(evaluation_cleanup.subprocess, 'run', return_value=argparse.Namespace(
                    stdout='', stderr='', returncode=0)):
                evaluation_cleanup.cleanup(store, args.step)

    def test_run_names_include_the_condition(self):
        self.assertEqual(batch.run_name('document-portal', 'baseline', 'v4', None), 'document-portal-baseline-v4')
        self.assertEqual(batch.run_name('document-portal', 'plan-implement-verify', 'v4', 'try1'),
                         'document-portal-plan-implement-verify-v4-try1')

    def test_batch_develops_every_step_without_per_step_evaluation(self):
        result = batch.advance(self.args, execute=self.execute)
        self.assertEqual(result, {'status': 'complete', 'developed': 3})
        self.assertEqual(self.commands, [('develop', 'step-01'), ('develop', 'step-01'),
                                         ('develop', 'step-02'), ('develop', 'step-03')])

    def test_batch_runs_the_functionality_evaluator_and_retries_a_missing_feature_once(self):
        from test_functionality import FakeFunctionality
        functionality = FakeFunctionality('missing', 'working', 'missing', 'missing')
        self.args.max_dev_attempts = 1

        def execute(args):
            self.assertTrue(args.functionality)
            self.commands.append((args.command, args.step, args.retry))
            store = operator.open_run(args)
            pipeline.develop(store, args.step, retry=args.retry, runtime=FixtureRuntime(store.root / 'runtime.json'),
                             functionality=functionality)

        self.assertEqual(batch.advance(self.args, execute=execute), {'status': 'complete', 'developed': 3})
        self.assertEqual(self.commands, [('develop', 'step-01', False), ('develop', 'step-01', True),
                                         ('develop', 'step-02', False), ('develop', 'step-02', True),
                                         ('develop', 'step-03', False)])
        summary = json.loads((self.root / 'run/functionality/summary.json').read_text())
        self.assertEqual(summary, {'working': 2, 'steps': 3, 'retries': 2})

    def test_a_failed_functionality_retry_still_gets_the_normal_development_retry(self):
        from test_functionality import FakeFunctionality
        functionality = FakeFunctionality('missing')
        self.args.max_dev_attempts = 2

        def execute(args):
            self.commands.append((args.command, args.step, args.retry))
            store = operator.open_run(args)
            runtime = FixtureRuntime(store.root / 'runtime.json')
            if len(self.commands) == 2:  # the functionality retry session fails
                runtime.config['argv'] = [sys.executable, '-c', 'raise SystemExit(1)']
            pipeline.develop(store, args.step, retry=args.retry, runtime=runtime, functionality=functionality)

        self.assertEqual(batch.advance(self.args, execute=execute), {'status': 'complete', 'developed': 3})
        self.assertEqual(self.commands[:3], [('develop', 'step-01', False), ('develop', 'step-01', True),
                                             ('develop', 'step-01', True)])

    def test_a_login_failure_blocks_and_rerunning_after_a_new_login_resumes_outside_the_budget(self):
        expired = ('import json; print(json.dumps({"type": "turn.failed", "error": {"message": '
                   '"refresh token was already used"}})); raise SystemExit(1)')
        self.args.max_dev_attempts = 1
        logins = ['expired', 'expired', 'fresh', 'fresh', 'fresh']

        def execute(args):
            self.commands.append((args.command, args.step, args.retry))
            store = operator.open_run(args)
            runtime = FixtureRuntime(store.root / 'runtime.json')
            if args.step == 'step-02' and logins.pop(0) == 'expired':
                runtime.config['argv'] = [sys.executable, '-c', expired]
            pipeline.develop(store, args.step, retry=args.retry, runtime=runtime)

        first = batch.advance(self.args, execute=execute)
        self.assertEqual(first['status'], 'blocked')
        self.assertIn('Codex authentication failed', first['reason'])
        # The login is still expired: one retry, then blocked again instead of looping.
        self.assertEqual(batch.advance(self.args, execute=execute)['status'], 'blocked')
        # After a new login the step resumes; two lost attempts don't use the one-attempt budget.
        self.assertEqual(batch.advance(self.args, execute=execute), {'status': 'complete', 'developed': 3})
        self.assertEqual([c for c in self.commands if c[1] == 'step-02'],
                         [('develop', 'step-02', False), ('develop', 'step-02', True), ('develop', 'step-02', True)])

    def test_interruption_leaves_run_resumable(self):
        def interrupt(args):
            self.execute(args)
            if args.step == 'step-02':
                raise KeyboardInterrupt()

        result = batch.advance(self.args, execute=interrupt)
        self.assertEqual(result['status'], 'interrupted')
        self.assertEqual(batch.advance(self.args, execute=self.execute)['status'], 'complete')
        self.assertEqual(self.commands[-1], ('develop', 'step-03'))

    def test_all_leaves_out_document_portal(self):
        selected = batch.selected_applications(argparse.Namespace(application=None, all=True))
        self.assertNotIn('document-portal', selected)
        self.assertIn('workflow-dashboard', selected)
        self.assertEqual(batch.selected_applications(argparse.Namespace(application=['document-portal'], all=False)),
                         ['document-portal'])

    def test_all_leaves_out_any_package_marked_retired(self):
        benchmarks = self.root / 'benchmarks'
        for name, metadata in (('old-app', {'id': 'old-app', 'retired': True}), ('new-app', {'id': 'new-app'})):
            (benchmarks / name).mkdir(parents=True)
            (benchmarks / name / 'package.json').write_text(json.dumps(metadata))
        with patch.object(batch.benchmark, 'BENCHMARKS', benchmarks):
            self.assertEqual(batch.selected_applications(argparse.Namespace(application=None, all=True)), ['new-app'])
            self.assertEqual(batch.benchmark.applications(), ['new-app', 'old-app'])

    def test_no_progress_stops(self):
        result = batch.advance(self.args, execute=lambda _: None)
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('no progress', result['reason'])

    def test_stale_preflight_prevents_any_operation(self):
        failed = dict(check='run-current', status='FAIL', detail='run is stale: new run needed')
        with patch.object(batch.doctor, 'inspect', return_value=[failed]), \
                patch.object(operator, 'run_command', side_effect=AssertionError('started')):
            self.assertEqual(batch.run_application(self.args, 'document-portal', self.root / 'run', []),
                             {'status': 'blocked', 'reason': 'run is stale: new run needed'})

    def test_draft_preflight_blocks_initialization(self):
        blocked = dict(check='request-freeze', status='FAIL', detail='draft requires --allow-draft')
        with patch.object(operator, 'initialize', side_effect=AssertionError('initialized')):
            outcome = batch.run_application(self.args, 'document-portal', self.root / 'not-created', [blocked])
        self.assertEqual(outcome, {'status': 'blocked', 'reason': 'draft requires --allow-draft'})
        self.assertFalse((self.root / 'not-created').exists())


class RecordingDevelopmentRuntime:
    """Stands in for the container runtime: one successful session per step, no model."""
    requests = []

    def __init__(self, *args, **options):
        pass

    def execute(self, workspace, request, stdout, stderr, **options):
        RecordingDevelopmentRuntime.requests.append(request)
        (workspace / 'notes').write_text(request)
        return {'exit_status': 0}


class RecordingFunctionality:
    """Stands in for the functionality evaluator: every step works."""
    requests = []

    def __init__(self, *args, **options):
        pass

    def evaluate(self, snapshot, request, output):
        RecordingFunctionality.requests.append(request)
        return {'verdict': 'working', 'reason': 'fixture'}


class FifteenStepBenchmark(unittest.TestCase):
    """A benchmark with 15 requests and no evaluator runs all 15 through batch."""

    def setUp(self):
        directory = temporary_directory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        benchmarks = self.root / 'benchmarks'
        package = benchmarks / 'fixture-fifteen'
        (package / 'requests').mkdir(parents=True)
        for number in range(1, 16):
            (package / f'requests/{number:02}.txt').write_text(f'Request {number}: feature {number}.\n')
        (package / 'package.json').write_text(json.dumps({
            'id': 'fixture-fifteen', 'version': 'v1', 'steps': 15,
            'app': {'prepare_command': None, 'app_command': ['sh', '-c', 'true']},
            'files': {f'requests/{number:02}.txt': digest(package / f'requests/{number:02}.txt')
                      for number in range(1, 16)}}))
        (self.root / 'auth.json').write_text('unused fixture credential')
        (self.root / 'auth.json').chmod(0o600)
        self.runtime = self.root / 'runtime.json'
        self.runtime.write_text(json.dumps({'version': '1', 'docker': '/usr/bin/true', 'image': IMAGE,
                                            'auth_file': str(self.root / 'auth.json'),
                                            'clean_runtime_review': 'engineering fixture'}))
        RecordingDevelopmentRuntime.requests = []
        RecordingFunctionality.requests = []
        for patcher in (patch.object(batch.benchmark, 'BENCHMARKS', benchmarks),
                        patch('principiis.development_runtime.DevelopmentRuntime', RecordingDevelopmentRuntime),
                        patch('principiis.functionality.CodexFunctionalityEvaluator', RecordingFunctionality)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_batch_develops_all_fifteen_requests_without_an_evaluator(self):
        args = argparse.Namespace(application=['fixture-fifteen'], all=False, runs_root=str(self.root / 'runs'),
                                  run=None, run_suffix=None, condition='c0-baseline', max_dev_attempts=2,
                                  runtime_config=str(self.runtime), allow_draft=False)
        with patch.object(batch.doctor, 'inspect', return_value=[]), patch('builtins.print'):
            self.assertEqual(batch.main(args), 0)
        run = RunStore.open(self.root / 'runs' / 'fixture-fifteen-c0-baseline-v1')
        self.assertEqual(len(run.step_ids), 15)
        self.assertEqual(run.step_ids[-1], 'step-15')
        self.assertEqual(len(RecordingDevelopmentRuntime.requests), 15)
        self.assertIn('Request 15: feature 15.', RecordingDevelopmentRuntime.requests[-1])
        self.assertIsNone(run.binding)
        self.assertEqual(len(RecordingFunctionality.requests), 15)

    def test_batch_takes_a_runtime_config_file_or_directory(self):
        args = operator.parser().parse_args(['batch', '--application', 'fixture-fifteen',
                                             '--runtime-config', str(self.root)])
        self.assertEqual(batch.doctor.runtime_path(args, 'fixture-fifteen'), self.root / 'runtime-fixture-fifteen.json')

    def test_doctor_needs_no_evaluator_for_a_batch(self):
        args = argparse.Namespace(runs_root=str(self.root / 'runs'), run=None,
                                  runtime_config=str(self.runtime), allow_draft=False)
        with patch.object(batch.doctor, 'clean_checkout'), patch.object(batch.doctor, 'load_allowlist'):
            checks = batch.doctor.inspect(args, ['fixture-fifteen'])
        failed = {check['check']: check['detail'] for check in checks if check['status'] != 'PASS'}
        # No Docker here: only the daemon and image probes may fail.
        self.assertEqual(set(failed) - {'docker', 'runtime-image'}, set(), failed)
        names = {check['check'] for check in checks}
        self.assertTrue({'package', 'request-freeze', 'runtime-config', 'login'} <= names, names)
        self.assertFalse({'evaluator', 'qualification-evidence', 'runtime-pin'} & names, names)
