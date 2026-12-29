"""The cost of every agent session in a run, by category, recomputed from what the run records.

Categories, each counted over every attempt (retries and failed attempts included):
- `developer`: the developer session (`<attempt>/executor.stdout`, time from `result['execution']`);
- `before_step`: C4's threat model (`<attempt>/before-step/`, time from `result['before_step']`);
- `after_step_review` and `after_step_repair`: C5's review and repair (`<attempt>/after-step/{review,repair}/`,
  time from `result['post_step']`);
- `functionality`: the functionality evaluator (`<attempt>/functionality/` and its crash rerun in
  `functionality/rerun/`, time from each `codex-evidence.json`).

A side session exists when its directory has `prompt.txt`, written before Codex starts. Tokens are the
recorded usage, else the usage in the session's Codex log. A session with no token record (or no
recorded time) is counted in `sessions_without_tokens` (`sessions_without_seconds`) and the known
sessions are still summed. Cached input is a subset of input; reasoning output a subset of output.
"""
import json
from pathlib import Path

from .jsonio import write_json
from .resource import CATEGORIES, token_usage

NAMES = ('developer', 'before_step', 'after_step_review', 'after_step_repair', 'functionality')


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _sessions(attempt):
    """(category, tokens or None, seconds or None) for every session an attempt ran."""
    directory, result = Path(attempt.directory), attempt.result or {}
    post = next((entry for entry in result.get('post_step') or [] if isinstance(entry, dict)), {})
    yield 'developer', token_usage(directory / 'executor.stdout'), (result.get('execution') or {}).get('elapsed_seconds')
    side = [('before_step', directory / 'before-step', result.get('before_step')),
            ('after_step_review', directory / 'after-step/review', post.get('review')),
            ('after_step_repair', directory / 'after-step/repair', post.get('repair'))]
    side += [('functionality', path, _read(path / 'codex-evidence.json'))
             for path in (directory / 'functionality', directory / 'functionality/rerun')]
    for name, path, record in side:
        if not (path / 'prompt.txt').is_file():
            continue
        record = record or {}
        tokens = record.get('tokens') or token_usage(path / 'codex.stdout')
        execution = record.get('execution') if 'execution' in record else record
        yield name, tokens, (execution or {}).get('elapsed_seconds')


def run_cost(store):
    """{category: {sessions, sessions_without_tokens, <token categories>, seconds, sessions_without_seconds}}."""
    totals = {name: {'sessions': 0, 'sessions_without_tokens': 0, **{key: 0 for key in CATEGORIES},
                     'seconds': 0, 'sessions_without_seconds': 0} for name in NAMES}
    for attempt in store.attempts:
        for name, tokens, seconds in _sessions(attempt):
            entry = totals[name]
            entry['sessions'] += 1
            # Claude Code reports no reasoning tokens apart (#158); the other categories still count.
            if tokens and all(isinstance(tokens.get(key), int) for key in CATEGORIES if key != 'reasoning_output_tokens'):
                for key in CATEGORIES:
                    entry[key] += tokens.get(key) or 0
            else:
                entry['sessions_without_tokens'] += 1
            if isinstance(seconds, (int, float)):
                entry['seconds'] += seconds
            else:
                entry['sessions_without_seconds'] += 1
    return totals


def write(root, breakdown):
    """Write `<run>/cost.json` and return the breakdown."""
    write_json(Path(root) / 'cost.json', breakdown)
    return breakdown
