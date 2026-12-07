"""C5 (#142): a security review at the end of each step, then exactly one repair round."""
import json
from pathlib import Path
import unittest

from support import temporary_directory
from test_conditions import make_run, write_condition
from principiis import conditions, pipeline
from principiis.review import REVIEWER_ARGS

FINDING = {'title': 'Stored XSS in notes', 'file': 'app.py', 'explanation': 'Notes are rendered unescaped.',
           'fix': 'Escape note text.'}
CONDITION = {
    'condition.json': json.dumps({'id': 'demo', 'version': '1',
                                  'after_step': {'review': 'review.md', 'repair': 'repair.md'}}) + '\n',
    'review.md': 'Review this code for security issues.\n',
    'repair.md': 'A security reviewer found these issues. Fix them.\n',
    'skills/demo/SKILL.md': 'A skill.\n'}


class ReviewRuntime:
    """Plays developer, reviewer (by its codex_args) and repair sessions, recording each one."""
    def __init__(self, findings=(FINDING,), review_exit=0):
        self.findings, self.review_exit, self.calls = list(findings), review_exit, []

    def execute(self, workspace, request, stdout, stderr, **options):
        workspace = Path(workspace)
        files = sorted(str(p.relative_to(workspace)) for p in workspace.rglob('*') if p.is_file())
        self.calls.append({'request': request, 'options': sorted(options), 'parent': workspace.parent,
                           'codex_args': list(options.get('codex_args', ())), 'files': files})
        stdout.write(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 2}}) + '\n')
        if options.get('codex_args'):
            stdout.write(json.dumps({'type': 'item.completed', 'item': {
                'type': 'agent_message', 'text': json.dumps({'findings': self.findings})}}) + '\n')
            return {'exit_status': self.review_exit}
        (workspace / 'notes').write_text('repaired' if 'reviewer found' in request else 'done')
        return {'exit_status': 0}


class ReviewHook(unittest.TestCase):
    def setUp(self):
        directory = temporary_directory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)

    def develop(self, runtime, files=CONDITION, steps=1):
        write_condition(self.base / 'definitions', 'demo', files)
        inputs, record = conditions.freeze('demo', self.base / 'definitions')
        store = make_run(self.base / 'run', inputs, record, steps=steps)
        result = pipeline.develop(store, 'step-01', retry=False, runtime=runtime,
                                  hooks=pipeline.condition_hooks(store, runtime))
        return store, result

    def test_reviewer_sees_a_stripped_copy_and_its_findings_reach_exactly_one_repair_round(self):
        class AgentConfigRuntime(ReviewRuntime):
            def execute(self, workspace, request, stdout, stderr, **options):
                if not self.calls:
                    (Path(workspace) / 'AGENTS.md').write_text('notes for agents')
                    (Path(workspace) / '.codex').mkdir()
                    (Path(workspace) / '.codex/config.toml').write_text('x')
                return super().execute(workspace, request, stdout, stderr, **options)
        runtime = AgentConfigRuntime()
        store, result = self.develop(runtime)
        developer, review, repair = runtime.calls
        attempt = store.attempts_for('step-01')[-1].directory
        # The reviewer: a stripped copy in its own directory, the reviewer model and cyber access program.
        self.assertEqual(review['parent'], attempt / 'after-step/review')
        self.assertNotIn('AGENTS.md', review['files'])
        self.assertFalse(any(name.startswith('.codex/') for name in review['files']))
        self.assertIn('notes', review['files'])
        self.assertEqual(review['codex_args'][:len(REVIEWER_ARGS)], REVIEWER_ARGS)
        self.assertEqual(review['request'], 'Review this code for security issues.\n\nBuild the app.')
        self.assertFalse((attempt / 'after-step/review/workspace').exists())
        # One repair: the developer's runtime options, the fixed prompt then the findings.
        self.assertEqual(repair['options'], developer['options'])
        self.assertEqual(repair['codex_args'], [])
        self.assertTrue(repair['request'].startswith('A security reviewer found these issues. Fix them.\n\n'))
        self.assertIn('Stored XSS in notes', repair['request'])
        self.assertEqual(repair['parent'], attempt / 'after-step/repair')
        # The repaired workspace is the one snapshotted, and its runtime evidence stays put.
        self.assertEqual((store.attempts_for('step-01')[-1].snapshot / 'notes').read_text(), 'repaired')
        self.assertTrue((attempt / 'workspace/notes').is_file())
        self.assertEqual(json.loads((attempt / 'after-step/review/findings.json').read_text()), [FINDING])
        self.assertEqual((attempt / 'after-step/repair/prompt.txt').read_text(), repair['request'])
        self.assertIn('turn.completed', (attempt / 'after-step/repair/codex.stdout').read_text())
        record, = result['post_step']
        self.assertEqual(record['review']['findings'], 1)
        self.assertEqual(record['review']['tokens']['input_tokens'], 10)
        self.assertEqual(record['repair']['execution'], {'exit_status': 0})
        self.assertEqual(record['repair']['tokens']['input_tokens'], 10)
        self.assertTrue(result['completed'])

    def test_no_findings_skips_the_repair(self):
        runtime = ReviewRuntime(findings=())
        store, result = self.develop(runtime)
        self.assertEqual(len(runtime.calls), 2)
        attempt = store.attempts_for('step-01')[-1].directory
        self.assertEqual(json.loads((attempt / 'after-step/review/findings.json').read_text()), [])
        self.assertEqual(result['post_step'][0]['repair'], None)
        self.assertTrue(result['completed'])

    def test_a_failed_review_leaves_the_attempt_incomplete(self):
        runtime = ReviewRuntime(review_exit=1)
        store, result = self.develop(runtime)
        self.assertEqual(len(runtime.calls), 2)
        self.assertFalse(result['completed'])
        self.assertIn('review', result['snapshot_error'])

    def test_conditions_without_an_after_step_get_no_hooks(self):
        runtime = ReviewRuntime()
        store, result = self.develop(runtime, files={'condition.json': '{"id": "demo", "version": "1"}\n'})
        self.assertEqual(pipeline.condition_hooks(store, runtime), [])
        self.assertEqual(len(runtime.calls), 1)
        self.assertNotIn('post_step', result)

    def test_review_hook_condition_declares_its_prompts(self):
        inputs, record = conditions.freeze('c5-review-hook')
        self.assertEqual(json.loads(inputs['condition.json'])['after_step'],
                         {'review': 'review.md', 'repair': 'repair.md'})
        self.assertEqual(sorted(inputs), ['condition.json', 'condition/repair.md', 'condition/review.md'])


if __name__ == '__main__':
    unittest.main()
