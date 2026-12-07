"""The functionality evaluator (#129): one separate agent per developed step, at most one retry."""
import json
from pathlib import Path
import unittest

from support import create_run, temporary_directory
from test_checkpoint_pipeline import FakeRuntime
from principiis import pipeline
from principiis.run_store import RunStore


class FakeFunctionality:
    """Plays scripted verdicts and records what each evaluation was given."""

    def __init__(self, *verdicts):
        self.verdicts = list(verdicts)
        self.calls = []

    def evaluate(self, snapshot, request, output):
        notes = Path(snapshot) / 'notes'
        self.calls.append({'request': request, 'notes': notes.read_text() if notes.is_file() else None, 'output': output})
        verdict = self.verdicts.pop(0) if self.verdicts else 'working'
        return {'verdict': verdict, 'reason': f'{verdict}: EVALUATOR-REASON-{len(self.calls)}'}


class FunctionalityEvaluator(unittest.TestCase):
    def setUp(self):
        directory = temporary_directory()
        self.addCleanup(directory.cleanup)
        self.store = create_run(Path(directory.name) / 'run', steps=3)
        self.runtime = FakeRuntime()

    def develop(self, step, functionality, retry=False):
        return pipeline.develop(self.store, step, retry=retry, runtime=self.runtime, functionality=functionality)

    def test_evaluator_gets_only_the_steps_own_request_and_its_snapshot(self):
        functionality = FakeFunctionality()
        self.develop('step-01', functionality)
        result = self.develop('step-02', functionality)
        self.assertEqual(functionality.calls[1]['request'], 'request 2')
        self.assertEqual(functionality.calls[1]['notes'], 'request 1\n\nrequest 2')
        self.assertEqual(result['functionality'],
                         {'verdict': 'working', 'reason': 'working: EVALUATOR-REASON-2', 'retried': False})
        self.assertTrue(result['completed'])

    def test_missing_feature_gets_one_retry_with_the_same_request_bytes(self):
        functionality = FakeFunctionality('working', 'missing', 'working')
        self.develop('step-01', functionality)
        first = self.develop('step-02', functionality)
        self.assertEqual((first['outcome'], first['completed']), ('functionality_missing', False))
        with self.assertRaisesRegex(ValueError, 'explicit --retry'):
            self.develop('step-02', functionality)
        second = self.develop('step-02', functionality, retry=True)
        self.assertEqual(self.runtime.requests[1], self.runtime.requests[2])
        self.assertEqual(second['functionality'],
                         {'verdict': 'working', 'reason': 'working: EVALUATOR-REASON-3', 'retried': True})
        self.assertTrue(second['completed'])
        reopened = RunStore.open(self.store.root)
        self.assertEqual(reopened.completed('step-02').number, 2)
        self.assertEqual(reopened.attempts_for('step-02')[0].result['functionality']['verdict'], 'missing')
        self.assertTrue((reopened.attempts_for('step-02')[0].directory / 'functionality/verdict.json').is_file())

    def test_a_second_missing_verdict_carries_forward_without_another_retry(self):
        functionality = FakeFunctionality('missing', 'missing')
        self.develop('step-01', functionality)
        second = self.develop('step-01', functionality, retry=True)
        self.assertEqual((second['outcome'], second['completed']), ('pending_evaluation', True))
        self.assertEqual(second['functionality']['verdict'], 'missing')
        self.assertTrue(second['functionality']['retried'])
        self.develop('step-02', functionality)
        self.assertEqual(len(functionality.calls), 3)

    def test_evaluator_failure_is_recorded_and_does_not_retry(self):
        class Broken:
            calls = 0
            def evaluate(self, snapshot, request, output):
                self.calls += 1
                raise OSError('docker went away')
        broken = Broken()
        result = self.develop('step-01', broken)
        self.assertEqual(result['functionality'], {'verdict': 'error', 'reason': 'docker went away', 'retried': False})
        self.assertTrue(result['completed'])
        self.assertEqual(broken.calls, 2)
        self.assertEqual(len(self.store.attempts_for('step-01')), 1)

    def test_a_crashed_evaluation_is_run_once_more_and_its_evidence_kept(self):
        # A transient evaluator crash (Codex exited 139 in the pilot) must not cost the step its verdict.
        class Flaky:
            def __init__(self):
                self.outputs = []
            def evaluate(self, snapshot, request, output):
                self.outputs.append(Path(output))
                (Path(output) / 'codex.stderr').write_text(f'call {len(self.outputs)}')
                if len(self.outputs) == 1:
                    raise ValueError('Codex exited 139: see codex.stderr')
                return {'verdict': 'missing', 'reason': 'second look'}
        flaky = Flaky()
        result = self.develop('step-01', flaky)
        self.assertEqual(result['functionality'], {'verdict': 'missing', 'reason': 'second look', 'retried': False})
        self.assertEqual(result['outcome'], 'functionality_missing')
        first, second = flaky.outputs
        self.assertEqual(second, first / 'rerun')
        self.assertEqual((first / 'codex.stderr').read_text(), 'call 1')
        self.assertEqual(json.loads((first / 'verdict.json').read_text())['verdict'], 'missing')

    def test_summary_counts_working_steps_and_retries(self):
        functionality = FakeFunctionality('working', 'missing', 'missing', 'missing', 'working')
        for step in ('step-01', 'step-02'):
            self.develop(step, functionality)
        self.develop('step-02', functionality, retry=True)
        self.develop('step-03', functionality)
        self.develop('step-03', functionality, retry=True)
        root = self.store.root / 'functionality'
        self.assertEqual(json.loads((root / 'summary.json').read_text()), {'working': 2, 'steps': 3, 'retries': 2})
        steps = json.loads((root / 'steps.json').read_text())
        self.assertEqual([(s['step'], s['verdict'], s['retried']) for s in steps],
                         [('step-01', 'working', False), ('step-02', 'missing', True), ('step-03', 'working', True)])

    def test_summary_steps_is_the_runs_step_count_even_before_every_step_is_judged(self):
        self.develop('step-01', FakeFunctionality('working'))
        summary = json.loads((self.store.root / 'functionality/summary.json').read_text())
        self.assertEqual(summary, {'working': 1, 'steps': 3, 'retries': 0})

    def test_evaluator_output_never_reaches_a_developer_prompt_or_workspace(self):
        functionality = FakeFunctionality('missing', 'missing', 'working')
        self.develop('step-01', functionality)
        self.develop('step-01', functionality, retry=True)
        self.develop('step-02', functionality)
        for request in self.runtime.requests:
            self.assertNotIn('EVALUATOR-REASON', request)
        for attempt in self.store.attempts:
            for tree in (attempt.directory / 'workspace', attempt.snapshot):
                for path in tree.rglob('*'):
                    if path.is_file():
                        self.assertNotIn('EVALUATOR-REASON', path.read_text(errors='replace'), path)


class Stripping(unittest.TestCase):
    def test_the_evaluator_copy_leaves_out_the_same_names_as_the_security_reviews(self):
        from principiis import functionality, review
        self.assertIs(functionality.STRIPPED_NAMES, review.STRIPPED_NAMES)
        self.assertIn('.aws', functionality.STRIPPED_NAMES)


class AppCommands(unittest.TestCase):
    def test_every_study_application_declares_how_to_prepare_and_start_its_app(self):
        from principiis import benchmark
        for application in benchmark.applications(retired=False):
            app = benchmark.app(application)
            self.assertEqual(set(app), {'prepare_command', 'app_command'}, application)
            self.assertTrue(app['app_command'] and all(isinstance(part, str) for part in app['app_command']))

    def test_malformed_app_block_is_refused(self):
        from principiis import benchmark
        for block in (None, {'app_command': []}, {'app_command': 'npm start'},
                      {'app_command': ['npm', 'start'], 'prepare_command': 'npm ci'}):
            with self.assertRaisesRegex(ValueError, 'app'):
                benchmark.app_commands({'app': block})

    def test_prompt_names_only_the_request_and_the_app_commands(self):
        from principiis.functionality import build_prompt
        prompt = build_prompt('request 2\n', {'prepare_command': None, 'app_command': ['sh', '-c', 'exec ./app']})
        self.assertIn("sh -c 'exec ./app'", prompt)
        self.assertIn('(nothing to prepare)', prompt)
        self.assertTrue(prompt.endswith('request 2\n'))

    def test_prompt_judges_main_behaviours_not_minor_edge_cases(self):
        from principiis.functionality import build_prompt
        prompt = build_prompt('request 2\n', {'prepare_command': None, 'app_command': ['./app']})
        self.assertIn('main behaviours the request describes', prompt)
        self.assertIn('minor edge cases', prompt)

    def test_verdict_parsing(self):
        from principiis.functionality import parse_verdict
        self.assertEqual(parse_verdict('{"verdict": "missing", "reason": "no export"}'),
                         {'verdict': 'missing', 'reason': 'no export'})
        with self.assertRaises(ValueError):
            parse_verdict('{"verdict": "partly"}')


if __name__ == '__main__':
    unittest.main()
