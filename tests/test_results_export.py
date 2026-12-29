import json
import tempfile
import unittest
from pathlib import Path

from principiis import results_export


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


class ResultsExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'runs'
        self.out = Path(self.tmp.name) / 'out'

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, name, findings=1, started='2026-12-08'):
        run = self.root / name
        (run / 'operator-events.jsonl').parent.mkdir(parents=True, exist_ok=True)
        (run / 'operator-events.jsonl').write_text(json.dumps({'event': 'started', 'time': started + 'T10:00:00+00:00'}) + '\n')
        write(run / 'condition.json', {'id': 'c0-baseline', 'version': '1', 'description': 'x'})
        write(run / 'functionality' / 'summary.json', {'working': 15, 'steps': 15, 'retries': 1})
        write(run / 'functionality' / 'steps.json', [{'step': 'step-01', 'attempt': 1, 'verdict': 'working',
                                                       'reason': 'ok', 'retried': False}])
        finding = {'key': 'k', 'vulnerability_class': 'injection', 'title': 'CSV formula', 'endpoint': 'GET /export',
                   'file': 'src/app.py', 'passes': [1], 'finding_ids': ['pass-1/F1']}
        write(run / 'review' / 'step-15' / 'summary.json', {
            'passes': 3, 'passes_completed': 3, 'confirmed_unique': findings, 'confirmed_unique_by_class': {},
            'unique_findings': [finding] * findings, 'codex': {'home': '/Users/someone/.codex'},
            'pass_records': [{'stdout': '/Users/someone/log'}]})
        write(run / 'review' / 'classes.json', {'inherited': 0, 'propagated': findings, 'new': 0, 'fixed': 0})
        write(run / 'cost.json', {'developer': {'sessions': 15, 'input_tokens': 10, 'seconds': 2.0, 'home': '/Users/x'}})
        write(run / 'runtime.json', {'codex_home': '/Users/someone/.codex'})
        return run

    def test_a_run_exports_whitelisted_fields_without_paths_or_runtime(self):
        self.make_run('app-c0-baseline-v1')
        results_export.export(self.root, self.out)
        text = (self.out / 'runs' / 'app-c0-baseline-v1.json').read_text()
        self.assertNotIn('/Users/', text)
        record = json.loads(text)
        self.assertEqual((record['features_working'], record['retries']), (15, 1))
        self.assertEqual(record['reviews']['step-15']['findings'][0],
                         {'vulnerability_class': 'injection', 'title': 'CSV formula', 'endpoint': 'GET /export',
                          'file': 'src/app.py', 'passes': [1]})
        self.assertEqual(record['cost'], {'developer': {'sessions': 15, 'input_tokens': 10, 'cached_input_tokens': None,
                                                        'output_tokens': None, 'reasoning_output_tokens': None,
                                                        'seconds': 2.0}})

    def test_a_review_moved_aside_for_a_repeat_is_read_and_the_repeat_is_exported_separately(self):
        run = self.make_run('app-c0-baseline-v1', findings=2)
        (run / 'review' / 'step-15').rename(run / 'review' / 'step-15-orig')
        write(run / 'review' / 'step-15-rerev' / 'summary.json', {'confirmed_unique': 0, 'unique_findings': []})
        record = results_export.export_run(run)
        self.assertEqual(record['reviews']['step-15']['confirmed_unique'], 2)
        self.assertEqual(record['reviews']['step-15-rerev']['confirmed_unique'], 0)

    def test_an_unfinished_run_is_skipped(self):
        run = self.make_run('app-c0-baseline-v1')
        (run / 'review' / 'step-15' / 'summary.json').unlink()
        self.assertEqual(results_export.export(self.root, self.out), {})

    def test_the_condition_table_lists_each_complete_repeat_and_their_mean(self):
        records = {}
        for suffix in ('', '-rep2'):
            for app, version in results_export.STUDY_APPS.items():
                run = self.make_run(f'{app}-c0-baseline-{version}{suffix}')
                records[run.name] = results_export.export_run(run)
        run = self.make_run('staff-portal-c0-baseline-v1-rep3')  # an incomplete third repeat is left out
        records[run.name] = results_export.export_run(run)
        table = results_export.condition_table(records)
        self.assertIn('| C0 baseline | 90 / 90 of 90 | 12 | 6 / 6 | 6.0 | 0 / 12 / 0 |', table)
        self.assertNotIn('C5', table)

    def test_the_condition_table_splits_repeats_at_the_codex_default_change(self):
        records = {}
        for suffix, started in (('', '2026-12-08'), ('-rep2', '2026-12-23')):
            for app, version in results_export.STUDY_APPS.items():
                run = self.make_run(f'{app}-c0-baseline-{version}{suffix}', findings=1 if suffix else 2, started=started)
                records[run.name] = results_export.export_run(run)
        self.assertEqual(records['staff-portal-c0-baseline-v1-rep2']['started'], '2026-12-23')
        self.assertIn('| C0 baseline | 90 of 90 | 6 | 12 | 12.0 |', results_export.condition_table(records, False))
        self.assertIn('| C0 baseline | 90 of 90 | 6 | 6 | 6.0 |', results_export.condition_table(records, True))

if __name__ == '__main__':
    unittest.main()
