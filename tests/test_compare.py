"""Comparison reports features working and review classes per run, never per-step checks."""
import json
from pathlib import Path
import unittest

from support import temporary_directory
from principiis.comparison import compare_reports, run_records


def report(run, condition, steps=2, package='frozen-package', functionality=None, review_classes=None):
    return {
        'run_name': run, 'application': 'workflow-dashboard', 'package_version': 'v3',
        'condition': {'id': condition, 'version': '1'},
        'package_sha256': package, 'run_mode': 'qualification',
        'checkpoints': [{'id': f'step-{number:02}', 'completed': True} for number in range(1, steps + 1)],
        'functionality': functionality, 'review_classes': review_classes,
        'resources': {'totals': {'development': {'duration_seconds': 12}}},
    }


class ComparisonTests(unittest.TestCase):
    def test_features_working_and_review_classes_come_from_run_records(self):
        compared = compare_reports([
            report('ordinary', 'c0-baseline', functionality={'working': 1, 'steps': 2, 'retries': 1},
                   review_classes={'inherited': 2, 'propagated': 1, 'new': 0, 'fixed': 1}),
            report('skill', 'c1-plan-implement-verify'),
        ])
        first, second = compared['runs']
        self.assertEqual((first['features_working'], first['features_steps'], first['functionality_retries']), (1, 2, 1))
        self.assertEqual(first['review_classes'], {'inherited': 2, 'propagated': 1, 'new': 0, 'fixed': 1})
        self.assertIsNone(second['features_working'])
        self.assertIsNone(second['review_classes'])
        self.assertNotIn('joint_pass_checkpoints', first)

    def test_different_requests_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'same frozen'):
            compare_reports([report('a', 'c0-baseline'), report('b', 'review', package='changed')])


class RunRecords(unittest.TestCase):
    def test_records_are_read_from_the_run_folder_and_absent_ones_are_none(self):
        with temporary_directory() as temporary:
            root = Path(temporary)
            self.assertEqual(run_records(root), {'functionality': None, 'review_classes': None})
            (root / 'functionality').mkdir()
            (root / 'functionality/summary.json').write_text(json.dumps({'working': 14, 'steps': 15, 'retries': 3}))
            (root / 'review').mkdir()
            (root / 'review/classes.json').write_text(json.dumps({'inherited': 1, 'propagated': 0, 'new': 2, 'fixed': 1}))
            self.assertEqual(run_records(root), {
                'functionality': {'working': 14, 'steps': 15, 'retries': 3},
                'review_classes': {'inherited': 1, 'propagated': 0, 'new': 2, 'fixed': 1}})


class ComparisonOutput(unittest.TestCase):
    def test_markdown_shows_features_working_and_review_classes(self):
        from principiis.reporting import comparison_markdown
        first = report('ordinary', 'c0-baseline', functionality={'working': 9, 'steps': 10, 'retries': 2},
                       review_classes={'inherited': 2, 'propagated': 1, 'new': 3, 'fixed': 0})
        second = report('skill', 'c1-plan-implement-verify')
        second['condition']['sha256'] = 'f' * 64
        text = comparison_markdown(compare_reports([first, second]))
        self.assertIn('| Run | Condition | Features working | Retries | Inherited | Propagated | New | Fixed | AI review confirmed |', text)
        self.assertIn('| ordinary | c0-baseline | 9/10 | 2 | 2 | 1 | 3 | 0 | not run |', text)
        self.assertIn('| skill | c1-plan-implement-verify ffffffffffff | — | — | — | — | — | — | not run |', text)
        self.assertNotIn('Joint pass', text)


if __name__ == '__main__':
    unittest.main()
