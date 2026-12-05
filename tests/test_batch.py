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
