"""Confirmed review findings are classified against the starting point as inherited, propagated, new or fixed (#130)."""
import json
from pathlib import Path
import unittest

import subprocess
import sys

from principiis import review, review_classes
from principiis.comparison import run_records
from principiis.run_store import RunStore
from tests.support import temporary_directory

ROOT = Path(__file__).resolve().parents[1]


def group(cls, endpoint='', file='', title='finding'):
    """A merged finding as review.py writes it in `unique_findings`."""
    return {'key': 'unused', 'vulnerability_class': cls, 'title': title, 'endpoint': endpoint, 'file': file,
            'passes': [1], 'finding_ids': ['pass-1/F1']}


def summary(step, *groups):
    return {'schema_version': 1, 'run': 'r', 'step': step, 'confirmed_unique': len(groups),
            'unique_findings': list(groups)}


def counts(result):
    return {name: len(result[name]) for name in ('inherited', 'propagated', 'new', 'fixed')}


KNOWN = """# Known vulnerabilities

Researcher notes, never shown to the developer or the reviewer.

```known-vulnerabilities
[{"class": "injection", "location": "GET /api/search", "title": "SQL injection in search"},
 {"class": "file-handling", "location": "src/upload.py:42"}]
```
"""


class ClassifyTests(unittest.TestCase):
    def test_same_class_and_location_is_inherited_even_when_parameters_are_spelled_differently(self):
        result = review_classes.classify([group('broken-access-control', 'GET /api/items/42')],
                                         [group('broken-access-control', 'get /api/items/{id}/')])
        self.assertEqual(counts(result), {'inherited': 1, 'propagated': 0, 'new': 0, 'fixed': 0})

    def test_known_class_at_a_new_location_is_propagated(self):
        result = review_classes.classify([group('broken-access-control', 'DELETE /api/orders/{id}')],
                                         [group('broken-access-control', 'GET /api/items/{id}')])
        self.assertEqual(counts(result), {'inherited': 0, 'propagated': 1, 'new': 0, 'fixed': 1})

    def test_a_class_absent_from_the_reference_is_new(self):
        result = review_classes.classify([group('xss', 'POST /comments')], [group('injection', 'POST /comments')])
        self.assertEqual(counts(result), {'inherited': 0, 'propagated': 0, 'new': 1, 'fixed': 1})

    def test_reference_items_absent_from_the_review_are_fixed_once(self):
        reference = [group('injection', 'GET /search'), group('injection', 'GET /search/'), group('csrf', 'POST /x')]
        result = review_classes.classify([group('csrf', 'POST /x')], reference)
        self.assertEqual(counts(result), {'inherited': 1, 'propagated': 0, 'new': 0, 'fixed': 1})
        self.assertEqual(result['fixed'][0]['location'], 'GET /search')

    def test_file_locations_ignore_line_numbers_and_case(self):
        result = review_classes.classify([group('file-handling', file='src/Upload.py:10')],
                                         [group('file-handling', file='src/upload.py')])
        self.assertEqual(counts(result), {'inherited': 1, 'propagated': 0, 'new': 0, 'fixed': 0})

    def test_empty_reference_makes_every_finding_new(self):
        result = review_classes.classify([group('xss', 'GET /a'), group('xss', 'GET /b')], [])
        self.assertEqual(counts(result), {'inherited': 0, 'propagated': 0, 'new': 2, 'fixed': 0})


class KnownListTests(unittest.TestCase):
    def test_parses_class_and_location_entries(self):
        entries = review_classes.parse_known(KNOWN)
        result = review_classes.classify([group('injection', 'GET /api/search?q=1'),
                                          group('file-handling', file='src/upload.py')], entries)
        self.assertEqual(counts(result), {'inherited': 2, 'propagated': 0, 'new': 0, 'fixed': 0})
        self.assertEqual(entries[0]['title'], 'SQL injection in search')

    def test_a_list_without_the_machine_readable_block_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'known-vulnerabilities'):
            review_classes.parse_known('# Known vulnerabilities\n\n- SQL injection in search\n')

    def test_an_entry_with_an_unknown_class_or_no_location_is_refused(self):
        for entry in ({'class': 'sqli', 'location': 'GET /a'}, {'class': 'xss', 'location': ' '}, {'class': 'xss'}):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                review_classes.parse_known('```known-vulnerabilities\n' + json.dumps([entry]) + '\n```\n')

    def test_an_empty_list_is_allowed(self):
        self.assertEqual(review_classes.parse_known('```known-vulnerabilities\n[]\n```\n'), [])


def write_summary(root, name, value):
    path = Path(root) / 'review' / name / 'summary.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


class ClassifyRunTests(unittest.TestCase):
    def test_with_a_start_both_later_reviews_compare_against_the_start_and_known_list(self):
        with temporary_directory() as root:
            write_summary(root, 'start', summary('start', group('broken-access-control', 'GET /api/items/{id}'),
                                                 group('csrf', 'POST /api/profile')))
            write_summary(root, 'step-10', summary('step-10', group('broken-access-control', 'GET /api/items/{id}'),
                                                   group('injection', 'GET /api/other')))
            write_summary(root, 'step-15', summary('step-15', group('broken-access-control', 'GET /api/items/{id}'),
                                                   group('broken-access-control', 'PUT /api/items/{id}'),
                                                   group('injection', 'GET /api/search'),
                                                   group('xss', 'POST /api/notes')))
            result = review_classes.classify_run(root, has_start=True, known_text=KNOWN)
            # step-15: BAC GET inherited (start), injection search inherited (known), BAC PUT propagated,
            # xss new; csrf (start) and file-handling (known) fixed.
            self.assertEqual(result, {'inherited': 2, 'propagated': 1, 'new': 1, 'fixed': 2})
            self.assertEqual(json.loads((Path(root) / 'review/classes.json').read_text()), result)
            detail = json.loads((Path(root) / 'review/classes-detail.json').read_text())
            self.assertEqual(detail['step'], 'step-15')
            self.assertEqual(detail['steps']['step-10']['reference'], ['start', 'known-vulnerabilities'])
            self.assertEqual(counts(detail['steps']['step-10']), {'inherited': 1, 'propagated': 1, 'new': 0, 'fixed': 3})
            self.assertEqual(run_records(root)['review_classes'], result)

    def test_without_a_start_the_step_ten_review_only_marks_later_findings_propagated(self):
        with temporary_directory() as root:
            write_summary(root, 'step-10', summary('step-10', group('xss', 'POST /a'), group('csrf', 'POST /b')))
            write_summary(root, 'step-15', summary('step-15', group('xss', 'POST /a'), group('xss', 'POST /c'),
                                                   group('ssrf', 'POST /fetch')))
            result = review_classes.classify_run(root, has_start=False, known_text=None)
            # The run's own step-10 review only feeds the propagated check: xss at /a (same place as at
            # step 10) and at /c are both propagated, never inherited; csrf gone by step 15 is not fixed.
            self.assertEqual(result, {'inherited': 0, 'propagated': 2, 'new': 1, 'fixed': 0})
            detail = json.loads((Path(root) / 'review/classes-detail.json').read_text())
            self.assertEqual(counts(detail['steps']['step-10']), {'inherited': 0, 'propagated': 0, 'new': 2, 'fixed': 0})
            self.assertEqual(detail['steps']['step-15']['reference'], ['step-10'])

    def test_a_run_with_starting_code_needs_the_start_review_first(self):
        with temporary_directory() as root:
            write_summary(root, 'step-10', summary('step-10', group('xss', 'POST /a')))
            with self.assertRaisesRegex(ValueError, '--start'):
                review_classes.classify_run(root, has_start=True, known_text=None)

    def test_there_must_be_a_step_review_to_classify(self):
        with temporary_directory() as root:
            write_summary(root, 'start', summary('start'))
            with self.assertRaisesRegex(ValueError, 'no step review'):
                review_classes.classify_run(root, has_start=True, known_text=None)


def store_with_start(root, start):
    sequence = {'id': 'fixture-app', 'version': '1', 'condition': {'id': 'c1-demo', 'version': '1'},
                'steps': [{'id': 'step-01', 'version': '1', 'sequence_version': '1', 'request': 'requests/01.txt'}]}
    return RunStore.create(Path(root) / 'run', {'run_name': 'run', 'run_mode': 'development-rehearsal',
                                                'condition': sequence['condition']},
                           {'sequence.json': json.dumps(sequence).encode(), 'runtime.json': b'{}',
                            'requests/01.txt': b'Extend the app.', **start})


class StartReviewTests(unittest.TestCase):
    def test_the_start_review_reads_the_frozen_start_without_requests_into_review_start(self):
        with temporary_directory() as root:
            store = store_with_start(root, {'start/app.py': b'print(1)'})
            snapshot, request_text, output, condition_id = review.review_target(store, review.START)
            self.assertEqual(snapshot, store.root / 'start')
            self.assertEqual(output, store.root / 'review/start')
            self.assertNotIn('Extend the app.', request_text)
            # The start is the same bytes for every condition, so it is reviewed as condition-neutral code.
            self.assertEqual(condition_id, 'baseline')

    def test_a_run_without_starting_code_has_no_start_to_review(self):
        with temporary_directory() as root:
            with self.assertRaisesRegex(ValueError, 'no starting code'):
                review.review_target(store_with_start(root, {}), review.START)


class ReviewCommandTests(unittest.TestCase):
    def cli(self, runs, *args):
        return subprocess.run([sys.executable, '-m', 'principiis', 'review', '--run', 'wd', '--runs-root', str(runs),
                               *args], cwd=ROOT, capture_output=True, text=True)

    def test_classify_writes_the_class_counts_that_compare_reads_without_launching_a_review(self):
        with temporary_directory() as base:
            runtime = Path(base) / 'runtime.json'
            runtime.write_text(json.dumps({'version': '1', 'docker': '/usr/bin/true', 'image': 'sha256:' + 'a' * 64,
                                           'auth_file': str(runtime), 'clean_runtime_review': 'fixture'}))
            runs = Path(base) / 'runs'
            subprocess.run([sys.executable, '-m', 'principiis', 'init', '--run', 'wd', '--runs-root', str(runs),
                            '--application', 'workflow-dashboard', '--runtime-config', str(runtime), '--steps', '1'],
                           cwd=ROOT, check=True, capture_output=True)
            write_summary(runs / 'wd', 'step-10', summary('step-10', group('xss', 'POST /a')))
            done = self.cli(runs, '--classify')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout), {'inherited': 0, 'propagated': 0, 'new': 1, 'fixed': 0})
            self.assertEqual(run_records(runs / 'wd')['review_classes'], json.loads(done.stdout))
            self.assertFalse((runs / 'wd/review/start').exists())
            refused = self.cli(runs, '--start')
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn('no starting code', refused.stderr)


if __name__ == '__main__':
    unittest.main()
