"""Compare runs of different conditions on the same frozen requests.

Each report may carry two run records, both None when not yet produced:
- `functionality`, from `<run>/functionality/summary.json`: {'working': N, 'steps': M, 'retries': R},
  written by the functionality evaluator (#129);
- `review_classes`, from `<run>/review/classes.json`: {'inherited': n, 'propagated': n, 'new': n, 'fixed': n},
  written by the review classification (#130).
Each run row also carries `cost`, every session's tokens and time by category (`principiis.cost`).
"""
import json
from pathlib import Path

REVIEW_CLASSES = ('inherited', 'propagated', 'new', 'fixed')
RECORDS = {'functionality': 'functionality/summary.json', 'review_classes': 'review/classes.json'}


def run_records(root):
    """The run's functionality and review-class records, None where a record is absent."""
    return {key: json.loads((Path(root) / path).read_text()) if (Path(root) / path).is_file() else None
            for key, path in RECORDS.items()}


def compare_reports(reports):
    if len(reports) < 2:
        raise ValueError('compare requires at least two runs')
    if any(report.get('run_mode') == 'rehearsal' or report.get('scripted_smoke') for report in reports):
        raise ValueError('cannot compare rehearsal scores')
    reference = reports[0]
    required = (reference['application'], reference['package_sha256'],
                tuple(item['id'] for item in reference['checkpoints']))
    rows = []
    for report in reports:
        actual = (report.get('application'), report.get('package_sha256'),
                  tuple(item['id'] for item in report['checkpoints']))
        if report.get('run_mode') != 'qualification' or actual != required:
            raise ValueError('compared runs require the same frozen application and requests')
        functionality = report.get('functionality') or {}
        final_review = report.get('final_review') or {}
        rows.append({
            'run': report['run_name'], 'condition': report.get('condition'),
            'developed_steps': sum(bool(item.get('completed')) for item in report['checkpoints']),
            'features_working': functionality.get('working'),
            'features_steps': functionality.get('steps'),
            'functionality_retries': functionality.get('retries'),
            'review_classes': report.get('review_classes'),
            # The final AI security review (principiis review), when one was run.
            'final_review_confirmed': final_review.get('confirmed_unique'),
            'final_review_step': final_review.get('step'),
            'resource_totals': report['resources']['totals'],
            # Every session's tokens and time by category (principiis.cost), None when not computed.
            'cost': report.get('cost'),
        })
    return {'application': reference['application'], 'package_version': reference['package_version'],
            'package_sha256': required[1],
            'complete': all(run['developed_steps'] == len(required[2]) for run in rows),
            'runs': rows,
            'interpretation': 'One run per application and condition; these counts are descriptive, not independent samples.'}
