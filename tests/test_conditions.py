"""Experiment conditions are data: an optional instruction and optional staged skills (#70)."""
import io
import json
from pathlib import Path
import unittest

from support import temporary_directory
from principiis import conditions, pipeline
from principiis.run_store import RunStore


class RecordingRuntime:
    """Captures what a development session receives; writes nothing but a note."""
    def __init__(self):
        self.calls = []

    def execute(self, workspace, request, stdout, stderr, **options):
        skills = options.get('skills')
        staged = ({str(p.relative_to(skills)): p.read_text() for p in sorted(Path(skills).rglob('*')) if p.is_file()}
                  if skills else None)
        self.calls.append({'request': request, 'options': sorted(options), 'skills': staged})
        (Path(workspace) / 'notes').write_text('done')
        return {'exit_status': 0}


def write_condition(root, name, files):
    for relative, text in files.items():
        path = root / name / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def make_run(root, inputs, condition):
    sequence = {'id': 'fixture-app', 'version': '1', 'condition': condition,
                'steps': [{'id': 'step-01', 'version': '1', 'sequence_version': '1', 'request': 'requests/01.txt'}]}
    return RunStore.create(root, {'run_name': root.name, 'run_mode': 'development-rehearsal', 'condition': condition},
                           {'sequence.json': json.dumps(sequence).encode(), 'runtime.json': b'{}',
                            'requests/01.txt': b'Build the app.', **inputs})


class Conditions(unittest.TestCase):
    def setUp(self):
        directory = temporary_directory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)

    def test_baseline_is_the_empty_condition(self):
        inputs, record = conditions.freeze('baseline')
        self.assertEqual(list(inputs), ['condition.json'])
        self.assertEqual((record['id'], record['version']), ('baseline', '1'))
        self.assertRegex(record['sha256'], r'^[0-9a-f]{64}$')

    def test_a_test_condition_delivers_its_instruction_and_staged_skill_to_the_runtime(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1"}\n',
            'instruction.md': 'Use the demo skill.\n',
            'skills/demo/SKILL.md': '---\nname: demo\ndescription: Demo.\n---\nSteps.\n'})
        inputs, record = conditions.freeze('demo', definitions)
        store = make_run(self.base / 'run', inputs, record)
        runtime = RecordingRuntime()
        result = pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        self.assertEqual(runtime.calls, [{'request': 'Build the app.\n\nUse the demo skill.\n', 'options': ['skills'],
                                          'skills': {'demo/SKILL.md': '---\nname: demo\ndescription: Demo.\n---\nSteps.\n'}}])
        self.assertEqual(result['condition'], record)
        attempt = RunStore.open(store.root).attempts_for('step-01')[-1].directory
        self.assertEqual((attempt / 'request.txt').read_text(), 'Build the app.')

    def test_baseline_session_gets_the_request_alone_and_no_staged_files(self):
        inputs, record = conditions.freeze('baseline')
        store = make_run(self.base / 'run', inputs, record)
        runtime = RecordingRuntime()
        result = pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        self.assertEqual(runtime.calls, [{'request': 'Build the app.', 'options': [], 'skills': None}])
        self.assertEqual(result['condition']['sha256'], record['sha256'])

    def test_condition_hash_covers_every_file(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {'condition.json': '{"id": "demo", "version": "1"}\n',
                                              'instruction.md': 'one\n'})
        first = conditions.freeze('demo', definitions)[1]['sha256']
        (definitions / 'demo/instruction.md').write_text('two\n')
        self.assertNotEqual(conditions.freeze('demo', definitions)[1]['sha256'], first)

    def test_readme_is_for_humans_and_neither_staged_nor_hashed(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {'condition.json': '{"id": "demo", "version": "1"}\n',
                                              'instruction.md': 'one\n'})
        before = conditions.freeze('demo', definitions)
        (definitions / 'demo/README.md').write_text('# Demo\nHypothesis and status.\n')
        self.assertEqual(conditions.freeze('demo', definitions), before)

    def test_experiments_live_in_the_top_level_folder_with_their_recorded_hashes(self):
        self.assertEqual(conditions.DEFINITIONS, Path(__file__).resolve().parents[1] / 'experiments')
        for name in ('baseline', 'plan-implement-verify'):
            self.assertTrue((conditions.DEFINITIONS / name / 'README.md').is_file())
        # Hashes recorded by the 2026-12 runs; condition bytes must not change.
        self.assertEqual(conditions.freeze('plan-implement-verify')[1]['sha256'],
                         '14131909c5a576c05e6f1fb36514df7e341b67c9d24901bc57d97da973c99ec8')
        self.assertEqual(conditions.freeze('baseline')[1]['sha256'],
                         '809af31d45966b2cf4221c07ebbc8c668c1872914ab646dbc787de1f81aece93')

    def test_unexpected_files_and_mismatched_ids_are_refused(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {'condition.json': '{"id": "demo", "version": "1"}\n',
                                              'checks.cjs': 'hidden'})
        with self.assertRaisesRegex(ValueError, 'unexpected condition file'):
            conditions.freeze('demo', definitions)
        write_condition(definitions, 'other', {'condition.json': '{"id": "demo", "version": "1"}\n'})
        with self.assertRaisesRegex(ValueError, 'invalid condition definition'):
            conditions.freeze('other', definitions)
        with self.assertRaisesRegex(ValueError, 'not implemented'):
            conditions.freeze('missing', definitions)

    def test_plan_implement_verify_stages_one_skill_and_its_invocation(self):
        inputs, record = conditions.freeze('plan-implement-verify')
        self.assertEqual(sorted(inputs), ['condition.json', 'condition/instruction.md',
                                          'condition/skills/plan-implement-verify/SKILL.md'])
        skill = inputs['condition/skills/plan-implement-verify/SKILL.md'].decode()
        self.assertTrue(skill.startswith('---\nname: plan-implement-verify\ndescription: '))
        self.assertIn('plan-implement-verify', inputs['condition/instruction.md'].decode())
        # The treatment is a development workflow: no security advice, no benchmark material.
        for text in (skill.lower(), inputs['condition/instruction.md'].decode().lower()):
            for word in ('security', 'secure', 'vulnerab', 'evaluator', 'hidden', 'benchmark'):
                self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
