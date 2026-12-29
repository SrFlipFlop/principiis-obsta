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
STUDY_CONDITIONS = (
    ('C0 baseline', 'c0-baseline', ('', '-rep2', '-rep3')),
    ('C1 workflow skill', 'c1-plan-implement-verify', ('', '-rep2', '-rep3')),
    ('C2 security guidance', 'c2-security-guidance', ('', '-rep2', '-rep3')),
    ('C3 security skill', 'c3-security-skill', ('', '-rep2', '-rep3')),
    ('C4 v2 threat model', 'c4-threat-model', ('', '-c4v2-rep2', '-c4v2-rep3')),
    ('C4 v3 threat model', 'c4-threat-model', ('-pilot152', '-rep2', '-rep3')),
    ('C4 v4 threat model', 'c4-threat-model', ('-c4v4', '-c4v4-rep2', '-c4v4-rep3')),
    ('C7 v3 threat model with code', 'c7-threat-model-code', ('-c7v3', '-c7v3-rep2', '-c7v3-rep3')),
    ('C5 review and repair', 'c5-review-hook', ('', '-rep2', '-rep3')))
# Runs started on or after this date got a different Codex default model (GPT-6.3 Astra); the developer model is left at
# the server's default, so the table splits repeats into the two periods.
CODEX_DEFAULT_CHANGE = '2026-12-17'
PERIODS = (('Before the Codex default changed (runs started before 17 December 2026)', False),
           ('After the Codex default changed (runs started from 23 December 2026)', True))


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


def _started(run_dir):
    """The run's first operator event time, as an ISO date, or None."""
    try:
        with (run_dir / 'operator-events.jsonl').open() as events:
            return json.loads(events.readline())['time'][:10]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def export_run(run_dir):
    """The publishable record of one run, or None when the run has no functionality summary or step-15 review."""
    functionality = _json(run_dir / 'functionality' / 'summary.json')
    reviews = {name: _review(run_dir, name) for name in REVIEWS}
    if functionality is None or reviews['step-15'] is None:
        return None
    condition = _json(run_dir / 'condition.json') or {}
    steps = _json(run_dir / 'functionality' / 'steps.json') or []
    return {
        'run': run_dir.name, 'started': _started(run_dir),
        'condition': {'id': condition.get('id'), 'version': condition.get('version')},
        'features_working': functionality.get('working'), 'steps': functionality.get('steps'),
        'retries': functionality.get('retries'),
        'functionality_steps': [{field: step.get(field) for field in ('step', 'verdict', 'retried', 'reason')}
                                for step in steps],
        'reviews': {name: review for name, review in reviews.items() if review is not None},
        'classes': _json(run_dir / 'review' / 'classes.json'),
        'cost': _cost(run_dir),
    }


def condition_table(records, after_change=None):
    """Markdown table over the study grid, one row per condition with each repeat that has a run for every app.

    With after_change True (False), only repeats whose runs all started on or after (before) CODEX_DEFAULT_CHANGE.
    """
    lines = ['| Condition | Features working, per repeat | Retries | Confirmed at step 15, per repeat | Mean '
             '| Inherited / propagated / new |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for label, condition, suffixes in STUDY_CONDITIONS:
        repeats = [[records.get(f'{app}-{condition}-{version}{suffix}') for app, version in STUDY_APPS.items()]
                   for suffix in suffixes]
        repeats = [runs for runs in repeats if all(runs) and (after_change is None or all(
            ((run['started'] or '') >= CODEX_DEFAULT_CHANGE) == after_change for run in runs))]
        if not repeats:
            continue
        runs = [run for repeat in repeats for run in repeat]
        found = [sum(r['reviews']['step-15']['confirmed_unique'] for r in repeat) for repeat in repeats]
        classes = [run['classes'] or {} for run in runs]
        lines.append(f"| {label} | {' / '.join(str(sum(r['features_working'] for r in repeat)) for repeat in repeats)} "
                     f"of {sum(r['steps'] for r in repeats[0])} "
                     f"| {sum(r['retries'] for r in runs)} "
                     f"| {' / '.join(map(str, found))} | {sum(found) / len(found):.1f} "
                     f"| {' / '.join(str(sum(c.get(k, 0) for c in classes)) for k in ('inherited', 'propagated', 'new'))} |")
    return '\n'.join(lines) + '\n'


README = """# Study v2 results

Derived results for every completed run: functionality verdicts, merged exploit-confirmed review findings (start, step
10, step 15, and a repeated step-15 review where one was run), review classes and token cost. Raw logs, workspaces and
transcripts are not published here. Regenerate with:

    python3 -m principiis.results_export --runs-root "$PRINCIPIIS_RUNS_ROOT" --out results/study-v2

Three repeats per application and condition; the table lists each repeat's total over the six applications, and sums
retries and classes over all three. Checkpoints in a run depend on each other, so these counts are descriptive. C4 v4
and C7 v3 were written after the first C4 v3 repeat, so they are exploratory. Run names map to repeats as follows:

| Condition | Repeat 1 | Repeat 2 | Repeat 3 |
| --- | --- | --- | --- |
| C0, C1, C2, C3, C5 | (no suffix) | `-rep2` | `-rep3` |
| C4 v2 | (no suffix) | `-c4v2-rep2` | `-c4v2-rep3` |
| C4 v3 | `-pilot152` | `-rep2` | `-rep3` |
| C4 v4 | `-c4v4` | `-c4v4-rep2` | `-c4v4-rep3` |
| C7 v3 | `-c7v3` | `-c7v3-rep2` | `-c7v3-rep3` |

Runs with other suffixes are follow-ups described in `experiments/`.

The developer model was left at Codex's server default. Runs started from 23 December 2026 use about 20 times fewer
reasoning tokens per session than earlier runs, a third of the output and half the time, with the same Codex CLI
(0.169.0). GPT-6.3 Astra became the Codex default between the two periods, so the repeats are split into two tables.
The reviewer model (`gpt-6-sol`) is pinned and did not change. Each record's `started` field gives its period.

## Study grid, six applications

{tables}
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
    tables = '\n'.join(f'### {title}\n\n{condition_table(records, after)}' for title, after in PERIODS)
    (out / 'README.md').write_text(README.format(tables=tables))
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--runs-root', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    print(f'exported {len(export(args.runs_root, args.out))} runs to {args.out}')


if __name__ == '__main__':
    main()
