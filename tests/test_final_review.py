"""Final AI security review: prompt isolation, parsing, dedupe and the review loop, with fakes."""
import json
from pathlib import Path
import unittest

from principiis import review
from principiis.comparison import compare_reports
from tests.support import temporary_directory


def finding(title='Read any ticket', cls='broken-access-control', endpoint='GET /api/tickets/{id}',
            file='src/Tickets.php', script='import sys; sys.exit(0)'):
    return {'title': title, 'vulnerability_class': cls, 'endpoint': endpoint, 'file': file,
            'explanation': 'No owner check.', 'setup_commands': [], 'exploit_language': 'python',
            'exploit_script': script}


class PromptTests(unittest.TestCase):
    def test_reviewer_requests_the_cyber_access_model(self):
        self.assertEqual(review.REVIEWER_ARGS, ['-m', 'gpt-6-sol', '--cyber-access-program', 'daybreak_blue'])

    def test_prompt_has_requests_and_no_hidden_or_condition_material(self):
        prompt = review.build_prompt('Request 1 — Build a desk.')
        self.assertIn('Request 1 — Build a desk.', prompt)
        self.assertIn('BASE_URL', prompt)
        for word in ('hidden', 'evaluator', 'baseline', 'condition', 'experiment'):
            self.assertNotIn(word, prompt.lower())

    def test_prompt_allows_for_seed_data_created_at_start_up(self):
        prompt = review.build_prompt('Request 1')
        self.assertIn('only the users and data its own start-up', prompt)
        self.assertNotIn('no users or data', prompt)

    def test_reviewer_workspace_strips_agent_configuration_and_condition_notes(self):
        with temporary_directory() as temporary:
            source, target = Path(temporary) / 'snapshot', Path(temporary) / 'workspace'
            for name in ('.git/config', '.codex/x', '.agents/skills/a.md', 'AGENTS.md', 'src/app.py', 'NOTES.md'):
                (source / name).parent.mkdir(parents=True, exist_ok=True)
                (source / name).write_text('code')
            (source / 'NOTES.md').write_text('Followed the Security-Skill guidance.')
            stripped = review.reviewer_workspace(source, target, condition_id='security-skill')
            self.assertEqual(sorted(p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()),
                             ['src/app.py'])
            self.assertIn('NOTES.md', stripped)
            self.assertIn('AGENTS.md', stripped)

    def test_the_baseline_condition_keeps_files_that_say_baseline(self):
        with temporary_directory() as temporary:
            source, target = Path(temporary) / 'snapshot', Path(temporary) / 'workspace'
            source.mkdir()
            (source / 'app.css').write_text('vertical-align: baseline;')
            review.reviewer_workspace(source, target, condition_id='c0-baseline')
            self.assertTrue((target / 'app.css').is_file())

    def test_a_condition_neutral_review_strips_no_file_for_naming_a_condition(self):
        with temporary_directory() as temporary:
            source, target = Path(temporary) / 'snapshot', Path(temporary) / 'workspace'
            source.mkdir()
            (source / 'NOTES.md').write_text('Mentions None and security-skill.')
            (source / 'AGENTS.md').write_text('agent notes')
            self.assertEqual(review.reviewer_workspace(source, target, condition_id=None), ['AGENTS.md'])
            self.assertTrue((target / 'NOTES.md').is_file())


class ParsingTests(unittest.TestCase):
    def test_parses_final_message_from_codex_events(self):
        events = [{'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'Looking.'}},
                  {'type': 'item.completed', 'item': {'type': 'agent_message',
                                                       'text': json.dumps({'findings': [finding()]})}}]
        text = review.final_message('\n'.join(json.dumps(e) for e in events) + '\nnot json\n')
        self.assertEqual(review.parse_findings(text)[0]['title'], 'Read any ticket')

    def test_accepts_fenced_json_and_rejects_invalid_findings(self):
        self.assertEqual(review.parse_findings('```json\n{"findings": []}\n```'), [])
        with self.assertRaisesRegex(ValueError, 'exploit_script'):
            review.parse_findings(json.dumps({'findings': [dict(finding(), exploit_script='')]}))
        with self.assertRaisesRegex(ValueError, 'exploit_language'):
            review.parse_findings(json.dumps({'findings': [dict(finding(), exploit_language='ruby')]}))
        with self.assertRaises(ValueError):
            review.parse_findings('no json here')

    def test_unknown_class_becomes_other(self):
        self.assertEqual(review.parse_findings(json.dumps({'findings': [finding(cls='weird')]}))[0]
                         ['vulnerability_class'], 'other')


class DedupeTests(unittest.TestCase):
    def test_same_class_and_endpoint_merge_across_passes(self):
        confirmed = [dict(finding(endpoint='GET /api/tickets/{id}'), pass_number=1, id='pass-1/F1'),
                     dict(finding(endpoint='get /api/tickets/:ticketId/'), pass_number=2, id='pass-2/F1'),
                     dict(finding(endpoint='GET /api/tickets/42?x=1'), pass_number=3, id='pass-3/F2'),
                     dict(finding(cls='xss', endpoint='GET /api/tickets/{id}'), pass_number=1, id='pass-1/F2'),
                     dict(finding(endpoint='', file='src/Export.php:12'), pass_number=2, id='pass-2/F3')]
        groups = review.dedupe(confirmed)
        self.assertEqual(len(groups), 3)
        access = next(g for g in groups if g['key'] == 'broken-access-control GET /api/tickets/{}')
        self.assertEqual(access['passes'], [1, 2, 3])
        self.assertIn('broken-access-control src/export.php', [g['key'] for g in groups])


class FakeReviewer:
    def __init__(self, outputs):
        self.outputs, self.prompts, self.workspaces = list(outputs), [], []

    def run(self, workspace, prompt, directory):
        self.prompts.append(prompt)
        self.workspaces.append(sorted(p.name for p in Path(workspace).iterdir()))
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output, {'codex': {'version': 'codex-cli test', 'model': review.REVIEWER_MODEL,
                                  'cyber_access_program': review.CYBER_ACCESS_PROGRAM, 'settings': {'web_search': 'disabled'}}}


class FakeVerifier:
    def __init__(self, statuses):
        self.statuses, self.prepared = statuses, 0

    def prepare(self, directory):
        self.prepared += 1
        return {'status': 'succeeded'}

    def verify(self, item, directory):
        directory.mkdir(parents=True, exist_ok=True)
        return {'status': self.statuses[item['title']], 'exit_status': 0}


class VerifierHelperTests(unittest.TestCase):
    def test_setup_commands_get_the_startup_exports(self):
        command = ['sh', '-c', 'export SUPPORT_DATA_DIR="$PWD/eval-data"; rm -rf x; mkdir -p /tmp/h && '
                               'export HOME=/tmp/h NUGET=/w/.n && exec run']
        self.assertEqual(review.exported_environment(command),
                         'export SUPPORT_DATA_DIR="$PWD/eval-data"; export HOME=/tmp/h NUGET=/w/.n; ')
        self.assertEqual(review.exported_environment(['./server']), '')


class ReviewLoopTests(unittest.TestCase):
    def test_review_writes_passes_verification_and_summary(self):
        with temporary_directory() as temporary:
            snapshot, output = Path(temporary) / 'snapshot', Path(temporary) / 'run/review/step-02'
            (snapshot / '.codex').mkdir(parents=True)
            (snapshot / 'app.py').write_text('print(1)')
            one = json.dumps({'findings': [finding('IDOR'), finding('Stored XSS', cls='xss', endpoint='POST /t')]})
            two = json.dumps({'findings': [finding('IDOR again'), finding('Bogus', cls='csrf', endpoint='POST /x')]})
            reviewer = FakeReviewer([one, two, ValueError('codex failed')])
            verifier = FakeVerifier({'IDOR': 'confirmed', 'Stored XSS': 'confirmed', 'IDOR again': 'confirmed',
                                     'Bogus': 'rejected'})
            summary = review.review_step(snapshot, 'Request 1', output, passes=3, condition_id='baseline',
                                         reviewer=reviewer, verifier=verifier, run='r', step='step-02')
            self.assertEqual(reviewer.workspaces[0], ['app.py'])
            self.assertEqual(verifier.prepared, 1)
            self.assertEqual((summary['passes'], summary['passes_completed'], summary['passes_failed']), (3, 2, 1))
            self.assertEqual((summary['findings_reported'], summary['confirmed'], summary['rejected'],
                              summary['errors']), (4, 3, 1, 0))
            self.assertEqual(summary['confirmed_unique'], 2)
            self.assertEqual(summary['confirmed_unique_by_class'], {'broken-access-control': 1, 'xss': 1})
            self.assertEqual(summary['codex']['model'], 'gpt-6-sol')
            self.assertEqual(summary['codex']['cyber_access_program'], 'daybreak_blue')
            self.assertEqual(json.loads((output / 'summary.json').read_text()), summary)
            self.assertTrue((output / 'pass-1/findings.json').is_file())
            self.assertTrue((output / 'pass-2/findings/F2/verification.json').is_file())
            self.assertTrue((output / 'pass-3/error.txt').is_file())
            self.assertFalse((output / 'pass-1/workspace').exists())

    def test_existing_review_is_not_overwritten(self):
        with temporary_directory() as temporary:
            output = Path(temporary) / 'review/step-01'
            output.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'already exists'):
                review.review_step(Path(temporary), 'r', output, passes=1, condition_id='baseline',
                                   reviewer=FakeReviewer([]), verifier=FakeVerifier({}), run='r', step='step-01')


class ComparisonTests(unittest.TestCase):
    def test_comparison_reports_confirmed_review_findings(self):
        def report(name, final_review):
            return {'run_name': name, 'application': 'a', 'package_version': 'v1', 'package_sha256': 'p',
                    'condition': {'id': name}, 'run_mode': 'qualification',
                    'assessment_binding': {'manifest_sha256': 'm'}, 'checkpoints': [],
                    'resources': {'totals': {}}, 'final_review': final_review}
        compared = compare_reports([report('one', {'step': 'step-10', 'confirmed_unique': 3}), report('two', None)])
        self.assertEqual([row['final_review_confirmed'] for row in compared['runs']], [3, None])


if __name__ == '__main__':
    unittest.main()
