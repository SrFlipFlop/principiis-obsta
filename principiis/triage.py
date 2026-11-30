"""Render unresolved evaluator checks from bound source and frozen requests."""
import json
from pathlib import Path
import re

from . import operator
from .evaluator_lookup import evaluator_directory
from .jsonio import digest

REGISTRATION = re.compile(r"""\b(?:run|check)\(\s*['"]([a-z0-9-]+)['"]\s*,""")
ASSERTION_LITERAL = re.compile(r"""\bassert\.[a-zA-Z]+\(.*(?:,|\()\s*(['"])([^'"\n]+)\1\s*\)""")


def collect(store, steps, directory):
    binding = store.binding

    def source(name):
        path = directory / name
        if name not in binding['files'] or path.resolve() != path or digest(path) != binding['files'][name]:
            raise ValueError('bound triage source changed: ' + name)
        return path.read_text()

    declarations = binding['declaration']['steps']
    contracts = {step: json.loads(source(declarations[step]['contract'])) for step in store.step_ids if step in declarations}
    first_request = {}
    for task in store.sequence['steps']:
        for check in contracts.get(task['id'], {}):
            first_request.setdefault(check, task['request'])
    rows, requests = [], {}
    for assessment in store.assessments:
        step = assessment['checkpoint']
        if step not in steps:
            continue
        name = str(Path(declarations[step]['contract']).parent / 'oracle/check.cjs')
        text = source(name) if name in binding['files'] else ''
        registrations = list(REGISTRATION.finditer(text))
        definitions = {match[1]: (text.count('\n', 0, match.start()) + 1,
                                   text[match.start():registrations[index + 1].start()
                                        if index + 1 < len(registrations) else len(text)])
                       for index, match in enumerate(registrations)}
        reported = {check['id']: check for check in assessment.get('checks', [])}
        for check, kind in contracts[step].items():
            evidence = reported.get(check, {})
            result = evidence.get('status')
            if result == 'pass':
                continue
            if result not in ('fail', 'unassessable'):
                result = 'evaluator_error' if assessment['outcome'] == 'evaluator_error' else 'unassessable'
            line, definition = definitions.get(check, (None, ''))
            request = first_request[check]
            requests[request] = (store.root / request).read_text().strip()
            rows.append(dict(step=step, attempt=assessment['attempt'], check=check, kind=kind,
                             outcome=result, assertion=assertion_message(evidence, definition, result),
                             source=f'{name}:{line}' if line else 'unavailable',
                             request=request, classification='unclear'))
    return rows, requests


def assertion_message(evidence, definition, outcome):
    # Node assertions and browser errors can include candidate responses. Emit
    # authored literals only, even when the recorded error contains more text.
    literals = list(dict.fromkeys(match[2] for match in ASSERTION_LITERAL.finditer(definition)))
    detail = evidence.get('detail')
    if isinstance(detail, str):
        matched = [literal for literal in literals if literal in detail]
        if matched:
            return ' / '.join(matched)
    if outcome == 'fail' and literals:
        return 'Evaluator assertions: ' + ' / '.join(literals)
    if outcome == 'evaluator_error':
        return 'Evaluator did not produce a check result'
    if outcome == 'unassessable':
        return 'Check could not be assessed'
    return 'See bound check definition for the assertion'


def table(rows, requests):
    columns = ('step', 'attempt', 'check', 'kind', 'outcome', 'assertion', 'source', 'request', 'classification')

    def render(values):
        return '| ' + ' | '.join(str(value).replace('|', '\\|').replace('\n', ' ') for value in values) + ' |'

    lines = [render(columns), render(['---'] * len(columns))]
    lines.extend(render(row[column] for column in columns) for row in rows)
    lines.extend(['', 'Classification choices are candidate-fault, evaluator-assumption, and unclear.'])
    for name, request in requests.items():
        lines.extend(['', f'### {name}', '', request])
    return '\n'.join(lines)


def main(args):
    store = operator.open_run(args)
    if not store.binding:
        raise ValueError('triage requires a bound evaluator')
    steps = [operator.selected_step(store, args.step)] if args.step else store.step_ids
    directory = evaluator_directory(store.root, store.binding)
    rows, requests = collect(store, steps, directory)
    print(table(rows, requests) if rows else 'No failed checks in the selected assessments.')
