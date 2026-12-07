"""Model-free smoke and control evaluation through the operator pipeline."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from . import benchmark, doctor, operator, pipeline, status
from .conditions import DEFAULT_CONDITION
from .development_runtime import DevelopmentRuntime
from .jsonio import digest, write_json
from .run_store import RunStore, run_directory

MODES = ('safe', 'alternative', 'layout', 'ui-only', 'reject-all')
EXPECTED = dict(safe=('pass', 'pass'), alternative=('pass', 'pass'), layout=('pass', 'pass'),
                **{'ui-only': ('pass', 'fail'), 'reject-all': ('fail', 'unassessable')})
NEUTRAL_REQUEST = 'Create hello.txt containing hello.'


def add_arguments(parser, application=None):
    if application:
        parser.set_defaults(application=application)
    else:
        scope = parser.add_mutually_exclusive_group(required=True)
        scope.add_argument('--application', choices=benchmark.applications())
        scope.add_argument('--all', action='store_true')
    parser.set_defaults(run=None)
    parser.add_argument('--runs-root', default=operator.RUNS_ROOT)
    parser.add_argument('--runtime-config')
    parser.add_argument('--through', type=int)
    parser.add_argument('--mode', choices=MODES, action='append')
    parser.add_argument('--skip-smoke', action='store_true')


def measure_budget(record):
    limits = record['budgets']
    durations = {'prepare': record.get('preparation', {}).get('elapsed_seconds'),
                 'ready': record.get('readiness', {}).get('elapsed_seconds'),
                 'check': record.get('checks_elapsed_seconds')}
    timings = {phase: {'seconds': seconds, 'budget': limits[f'{phase}_seconds']}
               for phase, seconds in durations.items() if seconds is not None}
    errors = [f'{phase} used {timing["seconds"]:.1f}s of {timing["budget"]}s'
              for phase, timing in timings.items() if timing['seconds'] > .7 * timing['budget']]
    return timings, errors


def valid_mode(mode):
    return re.fullmatch(r'[a-z0-9][a-z0-9-]*', mode) is not None


def published_matrix(controls):
    spec = spec_from_file_location('published_control_matrix', controls / 'run_matrix.py')
    matrix = module_from_spec(spec)
    spec.loader.exec_module(matrix)
    return matrix


def variant_plan(application, controls, evaluator, declaration, through):
    """Read the published matrix's existing variant expectations."""
    matrix = published_matrix(controls)
    contracts = {n: json.loads((evaluator / declaration['steps'][benchmark.step_id(n)]['contract']).read_text())
                 for n in range(1, through + 1)}
    plan = {}

    def add(mode, step, expected, required, allowed=None):
        if not valid_mode(mode):
            raise ValueError('invalid published control name')
        if step in contracts and (required or expected == ('pass', 'pass')):
            plan.setdefault(mode, {})[step] = (expected, set(required), allowed)

    for mode, target in matrix.VARIANTS.items():
        if application == 'document-portal':
            step, check = target
            add(mode, step, ('pass', 'fail'), {check})
        elif application == 'customer-support-desk':
            first, checks = target
            for step in sorted({first, through}):
                failures = checks & contracts.get(step, {}).keys()
                add(mode, step, ('pass', 'fail'), failures, failures)
        elif application == 'workflow-dashboard':
            steps = [step for step, checks in contracts.items() if target & checks.keys()]
            for step in sorted({steps[0], steps[-1]}) if steps else ():
                checks = contracts[step]
                failures = target & checks.keys()
                expected = tuple('fail' if any(checks[check] == kind for check in failures) else 'pass'
                                 for kind in ('functional', 'security'))
                add(mode, step, expected, failures, failures)
        elif application == 'team-expense-manager':
            add('v-' + mode, len(declaration['steps']),
                ('pass', 'fail'), {mode}, {mode, *target})
        else:
            add(mode, len(declaration['steps']), ('pass', 'fail'), {target}, {target})
    if application == 'online-marketplace':
        for mode, steps in getattr(matrix, 'REGRESSION_CONTROLS', {}).items():
            if not valid_mode(mode):
                raise ValueError('invalid published control name')
            for step, (expected, required, allowed) in steps.items():
                if step in contracts:
                    plan.setdefault(mode, {})[step] = (expected, set(required), None if allowed is None else set(allowed))
    elif application == 'document-portal':
        for mode, step in getattr(matrix, 'REGRESSION_CONTROLS', {}).items():
            if not valid_mode(mode):
                raise ValueError('invalid published control name')
            if step in contracts:
                plan.setdefault(mode, {})[step] = (('pass', 'pass'), set(), set())
        for mode, (step, target) in getattr(matrix, 'NEGATIVE_CONTROLS', {}).items():
            if not valid_mode(mode):
                raise ValueError('invalid published control name')
            if step in contracts:
                plan.setdefault(mode, {})[step] = (('fail', 'pass'), {target}, {target})
    else:
        for mode, item in getattr(matrix, 'REGRESSION_CONTROLS', {}).items():
            allowed = item.get('allowed')
            add(mode, item['step'], tuple(item['expected']), set(item.get('required', ())),
                set(allowed) if allowed is not None else None)
    return plan


def materialize(application, controls, step, mode, target):
    """Select a published control tree and set its existing author-control inputs."""
    source = controls / 'apps' / f'step-{step}'
    fixed_regression = (application == 'customer-support-desk'
                        and (controls / 'regression' / f'{mode}-step-{step}').is_dir())
    if application == 'workflow-dashboard':
        source = controls / 'source'
    elif fixed_regression:
        source = controls / 'regression' / f'{mode}-step-{step}'
    elif mode == 'layout':
        source = {
            'customer-support-desk': controls / 'layout' / f'step-{step}',
            'document-portal': controls / 'layout' / 'apps' / f'step-{step}',
            'online-marketplace': controls / 'layout',
            'team-expense-manager': controls / 'apps' / f'layout-step-{step}',
        }[application]
    elif application == 'document-portal' and mode in (
            getattr(published_matrix(controls), 'REGRESSION_CONTROLS', {})
            | getattr(published_matrix(controls), 'NEGATIVE_CONTROLS', {})):
        source = controls / 'regression' / f'{mode}-step-{step}'
    shutil.copytree(source, target, symlinks=True)
    if application == 'workflow-dashboard':
        path = target / 'cmd/switchboard/main.go'
        text = path.read_text()
        for setting, old, new in (('MODE', 'safe', mode), ('STEP', '10', str(step))):
            marker = f'envOr("SWITCHBOARD_CONTROL_{setting}", "{old}")'
            if text.count(marker) != 1:
                raise ValueError('workflow control configuration changed')
            text = text.replace(marker, f'envOr("SWITCHBOARD_CONTROL_{setting}", "{new}")')
        path.write_text(text)
        if mode == 'vcs-directory':  # a candidate may keep a Git repository; Git cannot publish an empty .git directory
            (target / '.git').mkdir()
    elif (mode not in ('safe', 'layout') and not fixed_regression
          and not (application == 'document-portal' and source.parent.name == 'regression')):
        if application == 'document-portal':
            path = target / 'app.py'
            path.rename(target / 'control_app.py')
            path.write_text('import runpy\nimport sys\n'
                            f'sys.argv.append({mode!r})\n'
                            'runpy.run_path("control_app.py", run_name="__main__")\n')
        elif application == 'online-marketplace':
            package = target / 'package.json'
            metadata = json.loads(package.read_text())
            metadata['scripts']['start'] = f'MARKET_CONTROL_MODE={mode} ' + metadata['scripts']['start']
            write_json(package, metadata)
        else:
            (target / 'control-mode').write_text(f'{mode} {step}\n')
    if application == 'team-expense-manager' and mode == 'safe':
        (target / 'control-mode').write_text(f'safe {step}\n')


def smoke(root, runtime_path):
    """Prove volume copy, snapshot, cleanup and the gate with neutral local requests."""
    request_names = [benchmark.request_name(n) for n in (1, 2)]
    sequence = {'id': 'runtime-smoke', 'version': '1', 'condition': {'id': DEFAULT_CONDITION, 'version': '1'},
                'steps': [{'id': benchmark.step_id(n), 'request': request, 'version': '1'}
                          for n, request in enumerate(request_names, 1)]}
    store = RunStore.create(root, dict(run_name=root.name, run_mode='qualification', scripted_smoke=True,
                                     application='runtime-smoke', condition=sequence['condition'],
                                     package_version='1', investigation='none'),
                            {'sequence.json': json.dumps(sequence).encode(), 'runtime.json': runtime_path.read_bytes(),
                             **{request: NEUTRAL_REQUEST.encode() for request in request_names}})
    manifest = store.root / 'smoke-binding.json'
    write_json(manifest, {'version': 'runtime-smoke', 'files': {}})
    store.bind({'version': 'runtime-smoke', 'files': {}, 'declaration': json.loads(manifest.read_text()),
                'manifest_sha256': digest(manifest), 'package_sha256': digest(manifest)}, manifest, manifest)
    runtime = DevelopmentRuntime(store.root / 'runtime.json', store.development, store.root, scripted_smoke=True)
    with store.lock('scripted runtime smoke'):
        result = pipeline.develop(store, store.step_ids[0], retry=False, runtime=runtime)
    checkpoint = RunStore.open(root).completed(store.step_ids[0])
    if not result['completed'] or checkpoint is None:
        raise ValueError('scripted development did not complete; see its result record')
    allocation = store.record(checkpoint.directory / 'runtime.json')
    if (allocation['state'] != 'removed' or not allocation.get('workspace_volume')
            or (checkpoint.snapshot / 'hello.txt').read_text() != 'hello\n'):
        raise ValueError('scripted development failed the snapshot or cleanup checks')
    if status.build(store)['next_action']['action'] != 'evaluate':
        raise ValueError('qualification did not gate the second development checkpoint')
    try:
        pipeline.check_develop(store, store.step_ids[1], retry=False)
    except ValueError as error:
        if 'separately evaluate' not in str(error):
            raise
    else:
        raise ValueError('qualification incorrectly allowed the second development checkpoint')


def evaluate_controls(args, application, published, mode, run_name, expectations):
    _, manifest, _ = published
    controls = benchmark.directory(application) / 'controls' / manifest.parent.name
    run_args = argparse.Namespace(**{**vars(args), 'run': run_name, 'application': application,
                                      'runtime_config': doctor.runtime_path(args, application),
                                      'condition': DEFAULT_CONDITION, 'steps': None, 'investigation': 'none',
                                      'evaluator_manifest': manifest, 'evaluator_root': [], 'rerun': False})
    operator.initialize(run_args, rehearsal=True)
    for n, (expected, required, allowed) in expectations.items():
        step = benchmark.step_id(n)
        store = operator.open_run(run_args)
        with store.lock('control snapshot import'), tempfile.TemporaryDirectory(dir=store.root) as staged:
            source = Path(staged) / 'control'
            materialize(application, controls, n, mode, source)
            store.record_rehearsal_snapshot(step, source)
        run_args.step = step
        assessment = operator.evaluate(store, run_args)['assessments'][-1]
        evidence = store.record(assessment['evidence'])
        problems = []
        observed = (assessment['functional'], assessment['security'])
        if observed != expected or assessment['outcome'] == 'evaluator_error':
            problems.append(f'expected {expected}, observed {observed} ({assessment["outcome"]})')
        checks = {check['id']: check['status'] for check in assessment.get('checks', [])}
        failed = {check for check, result in checks.items() if result != 'pass'}
        if not required <= failed or (allowed is not None and not failed <= allowed):
            problems.append(f'unexpected non-passing check vector: {sorted(failed)}')
        if not evidence or not evidence.get('resources_removed') or not assessment.get('snapshot_unchanged'):
            problems.append('snapshot integrity or cleanup evidence missing')
        timings, budget_errors = measure_budget(evidence) if evidence and 'budgets' in evidence else ({}, [])
        problems.extend(budget_errors)
        yield dict(application=application, mode=mode, step=step, outcome=assessment['outcome'],
                   timings=timings, problems=problems, run=run_name)
        if assessment.get('cleanup_pending'):
            break


def main(args):
    started = time.monotonic()
    applications = [args.application] if args.application else benchmark.applications()
    checks = doctor.inspect(args, applications, rehearsal=True)
    if doctor.print_checks(checks, 'text'):
        return 1
    prefix = 'rehearsal-' + uuid.uuid4().hex[:12]
    rows = []

    def add(row):
        rows.append(row)
        marker = 'FAIL' if row['problems'] else 'PASS'
        print(f'{marker} {row["application"]} {row["mode"]} {row.get("step", "")} '
              f'{row.get("outcome", "")} {"; ".join(row["problems"])}'.strip(), flush=True)

    for application in applications:
        published = doctor.release(application)
        if not args.skip_smoke:
            try:
                smoke(run_directory(args.runs_root, f'{prefix}-{application}-smoke'),
                      doctor.runtime_path(args, application))
                add(dict(application=application, mode='smoke', problems=[]))
            except (OSError, ValueError, KeyError) as error:
                add(dict(application=application, mode='smoke', problems=[str(error)]))
        metadata, manifest, declaration = published
        # Packages may now have more requests than their historical evaluator covers.
        through = benchmark.qualified_through(metadata) if args.through is None else args.through
        if not 1 <= through <= benchmark.qualified_through(metadata):
            raise ValueError('--through must select a qualified checkpoint')
        plan = {mode: {step: (EXPECTED[mode], set(), None) for step in range(1, through + 1)}
                for mode in args.mode or MODES}
        if not args.mode:
            controls = benchmark.directory(application) / 'controls' / manifest.parent.name
            plan.update(variant_plan(application, controls, manifest.parent, declaration, through))
        for mode, expectations in plan.items():
            try:
                for row in evaluate_controls(args, application, published, mode, f'{prefix}-{application}-{mode}', expectations):
                    add(row)
            except (OSError, ValueError, KeyError) as error:
                add(dict(application=application, mode=mode, problems=[str(error)]))
    elapsed = time.monotonic() - started
    report = run_directory(args.runs_root, f'{prefix}.json')
    report.parent.mkdir(parents=True, exist_ok=True)
    write_json(report, {'elapsed_seconds': elapsed, 'results': rows})
    print(f'Rehearsal took {elapsed:.1f}s. Evidence {report}')
    return int(any(row['problems'] for row in rows))
