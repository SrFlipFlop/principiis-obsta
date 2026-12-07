"""Every session's cost, split by category, recomputed from what a run already records."""
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest

from support import temporary_directory
from principiis import cost


def usage(input_tokens, cached, output, reasoning=0):
    return {'input_tokens': input_tokens, 'cached_input_tokens': cached, 'output_tokens': output,
            'reasoning_output_tokens': reasoning, 'total_tokens': input_tokens + output}


def codex_log(path, *usages):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps({'type': 'turn.completed', 'usage': value}) + '\n' for value in usages))


def session_directory(directory, tokens=None, seconds=None, evidence=False):
    """A side session's directory: prompt.txt is written before Codex starts; codex-evidence.json when recorded."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'prompt.txt').write_text('prompt')
    if tokens is not None:
        codex_log(directory / 'codex.stdout', tokens)
    if evidence:
        (directory / 'codex-evidence.json').write_text(json.dumps({'elapsed_seconds': seconds, 'tokens': tokens}))


def run_with_every_session(root):
    """Step 1: developer, C4 threat model, C5 review and repair, and a functionality evaluation that
    crashed once and was rerun. Step 2: an interrupted attempt with no token record or result."""
    first = root / 'development/steps/step-01'
    codex_log(first / 'executor.stdout', usage(1000, 400, 50, 10), usage(500, 100, 25, 5))
    session_directory(first / 'before-step', usage(100, 0, 10))
    session_directory(first / 'after-step/review', usage(200, 50, 20))
    session_directory(first / 'after-step/repair', usage(300, 60, 30))
    session_directory(first / 'functionality')  # The crashed first evaluation left no token record.
    session_directory(first / 'functionality/rerun', usage(400, 70, 40), seconds=60.0, evidence=True)
    result = {'execution': {'elapsed_seconds': 100.0},
              'before_step': {'execution': {'elapsed_seconds': 20.0}, 'tokens': usage(100, 0, 10)},
              'post_step': [{'review': {'execution': {'elapsed_seconds': 30.0}, 'tokens': usage(200, 50, 20)},
                             'repair': {'execution': {'elapsed_seconds': 40.0}, 'tokens': usage(300, 60, 30)}}]}
    second = root / 'development/steps/step-02'
    second.mkdir(parents=True)
    (second / 'executor.stdout').write_text('')
    return SimpleNamespace(attempts=[SimpleNamespace(directory=first, result=result),
                                     SimpleNamespace(directory=second, result=None)])


class RunCostTests(unittest.TestCase):
    def test_every_session_is_counted_in_its_category_and_missing_records_do_not_hide_the_known_sum(self):
        with temporary_directory() as temporary:
            breakdown = cost.run_cost(run_with_every_session(Path(temporary)))
        self.assertEqual(list(breakdown), ['developer', 'before_step', 'after_step_review', 'after_step_repair',
                                           'functionality'])
        self.assertEqual(breakdown['developer'], {
            'sessions': 2, 'sessions_without_tokens': 1, 'input_tokens': 1500, 'cached_input_tokens': 500,
            'output_tokens': 75, 'reasoning_output_tokens': 15, 'seconds': 100.0, 'sessions_without_seconds': 1})
        self.assertEqual(breakdown['before_step'], {
            'sessions': 1, 'sessions_without_tokens': 0, 'input_tokens': 100, 'cached_input_tokens': 0,
            'output_tokens': 10, 'reasoning_output_tokens': 0, 'seconds': 20.0, 'sessions_without_seconds': 0})
        self.assertEqual((breakdown['after_step_review']['input_tokens'], breakdown['after_step_review']['seconds']),
                         (200, 30.0))
        self.assertEqual((breakdown['after_step_repair']['output_tokens'], breakdown['after_step_repair']['seconds']),
                         (30, 40.0))
        self.assertEqual(breakdown['functionality'], {
            'sessions': 2, 'sessions_without_tokens': 1, 'input_tokens': 400, 'cached_input_tokens': 70,
            'output_tokens': 40, 'reasoning_output_tokens': 0, 'seconds': 60.0, 'sessions_without_seconds': 1})

    def test_a_reused_threat_model_and_a_run_without_side_sessions_cost_nothing_extra(self):
        with temporary_directory() as temporary:
            directory = Path(temporary) / 'development/steps/step-01'
            codex_log(directory / 'executor.stdout', usage(10, 0, 1))
            store = SimpleNamespace(attempts=[SimpleNamespace(
                directory=directory, result={'execution': {'elapsed_seconds': 5.0},
                                             'before_step': {'reused': 'development/steps/step-01/before-step/final.txt'}})])
            breakdown = cost.run_cost(store)
        self.assertEqual(breakdown['before_step']['sessions'], 0)
        self.assertEqual(breakdown['before_step']['seconds'], 0)
        self.assertEqual(breakdown['developer']['input_tokens'], 10)


ROOT = Path(__file__).resolve().parents[1]


class CostCommandTests(unittest.TestCase):
    def test_status_and_compare_write_cost_json_into_existing_runs(self):
        with temporary_directory() as base:
            runtime = Path(base) / 'runtime.json'
            runtime.write_text(json.dumps({'version': '1', 'docker': '/usr/bin/true', 'image': 'sha256:' + 'a' * 64,
                                           'auth_file': str(runtime), 'clean_runtime_review': 'fixture'}))
            runs = Path(base) / 'runs'
            def cli(*args):
                done = subprocess.run([sys.executable, '-m', 'principiis', *args, '--runs-root', str(runs)],
                                      cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout
            for name in ('a', 'b'):
                cli('init', '--run', name, '--application', 'workflow-dashboard', '--runtime-config', str(runtime))
            self.assertIn('## Cost by session', cli('status', '--run', 'b'))
            self.assertEqual(json.loads((runs / 'b/cost.json').read_text())['developer']['sessions'], 0)
            compared = json.loads(cli('compare', '--runs', 'a', 'b', '--format', 'json'))
            self.assertEqual(compared['runs'][1]['cost'], json.loads((runs / 'b/cost.json').read_text()))
            self.assertTrue((runs / 'a/cost.json').is_file())


if __name__ == '__main__':
    unittest.main()
