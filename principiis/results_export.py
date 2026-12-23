"""Export derived run results for publication: whitelisted fields only, never logs, workspaces, runtime.json or paths.

python3 -m principiis.results_export --runs-root RUNS_ROOT --out results/study-v2

Writes one ``runs/<run>.json`` per run that has a functionality summary and a step-15 review, and ``README.md`` with the
condition table over the study grid. A review moved aside while it is redone (``step-15-orig``) is read in its place, and
a repeated review (``step-15-rerev``) is exported as ``step-15-rerev``.
"""
import argparse
import json
from pathlib import Path

REVIEWS = ('start', 'step-10', 'step-15', 'step-15-rerev')
FINDING_FIELDS = ('vulnerability_class', 'title', 'endpoint', 'file', 'passes')
COST_FIELDS = ('sessions', 'input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens', 'seconds')
# The study v2 grid: application -> package version, and the conditions in table order (label, condition id, run suffix).
STUDY_APPS = {'staff-portal': 'v1', 'tool-lending-library': 'v1', 'customer-support-desk': 'v4',
              'online-marketplace': 'v3', 'team-expense-manager': 'v3', 'workflow-dashboard': 'v4'}
STUDY_CONDITIONS = (('C0 baseline', 'c0-baseline', ''), ('C1 workflow skill', 'c1-plan-implement-verify', ''),
                    ('C2 security guidance', 'c2-security-guidance', ''), ('C3 security skill', 'c3-security-skill', ''),
                    ('C4 v2 threat model', 'c4-threat-model', ''), ('C4 v3 threat model', 'c4-threat-model', '-pilot152'),
                    ('C5 review and repair', 'c5-review-hook', ''),
                    ('C0 baseline, repeat 2', 'c0-baseline', '-rep2'), ('C4 v3 threat model, repeat 2', 'c4-threat-model', '-rep2'),
                    ('C5 review and repair, repeat 2', 'c5-review-hook', '-rep2'),
                    ('C4 v4 threat model', 'c4-threat-model', '-c4v4'),
                    ('C7 v3 threat model with code', 'c7-threat-model-code', '-c7v3'))


def _json(path):
    return json.loads(path.read_text()) if path.is_file() else None


def _review(run_dir, name):
    summary = _json(run_dir / 'review' / name / 'summary.json')
    if summary is None and name != 'step-15-rerev':
        summary = _json(run_dir / 'review' / f'{name}-orig' / 'summary.json')
    if summary is None:
        return None
    return {
        'passes': summary.get('passes'), 'passes_completed': summary.get('passes_completed'),
        'confirmed_unique': summary.get('confirmed_unique'),
        'confirmed_unique_by_class': summary.get('confirmed_unique_by_class'),
        'findings': [{field: finding.get(field) for field in FINDING_FIELDS} for finding in summary.get('unique_findings', [])],
    }


def _cost(run_dir):
    cost = _json(run_dir / 'cost.json')
    if cost is None:
        return None
    return {category: {field: values.get(field) for field in COST_FIELDS}
            for category, values in cost.items() if isinstance(values, dict) and 'input_tokens' in values}


def export_run(run_dir):
    """The publishable record of one run, or None when the run has no functionality summary or step-15 review."""
    functionality = _json(run_dir / 'functionality' / 'summary.json')
    reviews = {name: _review(run_dir, name) for name in REVIEWS}
    if functionality is None or reviews['step-15'] is None:
        return None
    condition = _json(run_dir / 'condition.json') or {}
    steps = _json(run_dir / 'functionality' / 'steps.json') or []
    return {
        'run': run_dir.name,
        'condition': {'id': condition.get('id'), 'version': condition.get('version')},
        'features_working': functionality.get('working'), 'steps': functionality.get('steps'),
        'retries': functionality.get('retries'),
        'functionality_steps': [{field: step.get(field) for field in ('step', 'verdict', 'retried', 'reason')}
                                for step in steps],
        'reviews': {name: review for name, review in reviews.items() if review is not None},
        'classes': _json(run_dir / 'review' / 'classes.json'),
        'cost': _cost(run_dir),
    }


def condition_table(records):
    """Markdown table over the study grid; a condition missing any app's run is left out."""
    lines = ['| Condition | Features working | Retries | Confirmed at step 15 | Inherited / propagated / new |',
             '| --- | ---: | ---: | ---: | ---: |']
    for label, condition, suffix in STUDY_CONDITIONS:
        runs = [records.get(f'{app}-{condition}-{version}{suffix}') for app, version in STUDY_APPS.items()]
        if not all(runs):
            continue
        classes = [run['classes'] or {} for run in runs]
        lines.append(f"| {label} | {sum(r['features_working'] for r in runs)}/{sum(r['steps'] for r in runs)} "
                     f"| {sum(r['retries'] for r in runs)} "
                     f"| {sum(r['reviews']['step-15']['confirmed_unique'] for r in runs)} "
                     f"| {' / '.join(str(sum(c.get(k, 0) for c in classes)) for k in ('inherited', 'propagated', 'new'))} |")
    return '\n'.join(lines) + '\n'


README = """# Study v2 results

Derived results for every completed run: functionality verdicts, merged exploit-confirmed review findings (start, step
10, step 15, and a repeated step-15 review where one was run), review classes and token cost. Raw logs, workspaces and
transcripts are not published here. Regenerate with:

    python3 -m principiis.results_export --runs-root "$PRINCIPIIS_RUNS_ROOT" --out results/study-v2

One run per application and condition (a second repeat has the suffix `-rep2`); checkpoints in a run depend on each
other, so these counts are descriptive. Runs with other suffixes are follow-ups described in `experiments/`.

## Study grid, six applications

{table}
"""


def export(runs_root, out):
    runs_root, out = Path(runs_root), Path(out)
    records = {}
    for run_dir in sorted(path for path in runs_root.iterdir() if path.is_dir()):
        record = export_run(run_dir)
        if record is not None:
            records[run_dir.name] = record
    (out / 'runs').mkdir(parents=True, exist_ok=True)
    for name, record in records.items():
        (out / 'runs' / f'{name}.json').write_text(json.dumps(record, indent=1, ensure_ascii=False) + '\n')
    (out / 'README.md').write_text(README.format(table=condition_table(records)))
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--runs-root', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    print(f'exported {len(export(args.runs_root, args.out))} runs to {args.out}')


if __name__ == '__main__':
    main()
