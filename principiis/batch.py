"""Develop every step of a run: develop, functionality evaluator, at most one retry of a
missing feature, next step (#129). Per-step hidden checks no longer run (#128); the AI
reviews follow development."""
import argparse
from datetime import datetime, timezone
import signal

from . import benchmark, doctor, operator, pipeline, status
from .conditions import DEFAULT_CONDITION
from .jsonio import write_json
from .run_store import RunStore, run_directory

CLEANUP_ACTIONS = ('cleanup', 'cleanup-evaluation')


def selected_applications(args):
    if args.application:
        return list(dict.fromkeys(args.application))
    return benchmark.applications(retired=False)  # A retired package stays as history, out of `--all`.


def batch_action(report):
    """The controller's next action, with per-step evaluation and reviews replaced by development."""
    action = report['next_action']
    if action['action'] in (*CLEANUP_ACTIONS, 'wait'):
        return action
    return status.development_action(report['checkpoints'])


def run_name(application, condition, version, suffix):
    return f'{application}-{condition}-{version}' + ('-' + suffix if suffix else '')


def step_args(args, action, step):
    return argparse.Namespace(**{**vars(args), 'command': 'develop' if action == 'retry' else action,
                                 'step': step, 'retry': action == 'retry', 'rerun': False,
                                 'ai_review': False, 'final': False, 'evaluator_root': [], 'verbose': False,
                                 'functionality': True})


def advance(args, *, execute=None, interrupted=lambda: False):
    execute = execute or operator.run_command

    def load():
        return status.build(operator.open_run(args))

    def signature(report):
        action = batch_action(report)
        return (action['action'], action['step'],
                tuple((item['attempts'], item['completed']) for item in report['checkpoints']),
                tuple(entry['allocation'] for entry in report['runtime_cleanup_required']),
                tuple(entry['checkpoint'] for entry in report['evaluation_cleanup_required']))

    previous = None
    try:
        # Steps that already failed on the login when this batch started: the owner has refreshed it since.
        login_refreshed = {c['id'] for c in load()['checkpoints'] if c['failure_reason'] == 'codex_authentication'}
        while True:
            report = load()
            if interrupted():
                raise KeyboardInterrupt
            next_action = batch_action(report)
            action, step = next_action['action'], next_action['step']
            current = signature(report)
            if current == previous:
                return {'status': 'blocked', 'reason': f'no progress at {action} {step}'}
            previous = current
            if action == 'development-complete':
                return {'status': 'complete', 'developed': sum(c['completed'] for c in report['checkpoints'])}
            if action == 'retry':
                checkpoint = next(c for c in report['checkpoints'] if c['id'] == step)
                # The functionality retry (#129) is part of the loop, not a failed development attempt.
                functionality_retry = checkpoint['status'] == pipeline.FUNCTIONALITY_MISSING
                # The budget counts development attempts only: a failed functionality retry still gets a normal retry.
                # Neither does an attempt lost to an expired login. A login failure blocks the batch; once the owner
                # refreshes the login, rerunning batch retries that step once, so a still-broken login can't loop.
                authentication = checkpoint['failure_reason'] == 'codex_authentication'
                development_attempts = (checkpoint['attempts'] - checkpoint['functionality_retries']
                                        - checkpoint.get('authentication_failures', 0))
                if authentication and step not in login_refreshed:
                    return {'status': 'blocked', 'reason': f'{step}: {next_action["explanation"]}'}
                if authentication:
                    login_refreshed.discard(step)
                elif not functionality_retry and development_attempts >= args.max_dev_attempts:
                    return {'status': 'blocked', 'reason': f'{step}: batch development attempt limit reached'}
            if action not in ('develop', 'retry', *CLEANUP_ACTIONS):
                return {'status': 'blocked', 'reason': f'{action}: {next_action["explanation"]}'}
            execute(step_args(args, action, step))
    except KeyboardInterrupt:
        reason = 'interrupted; rerun batch to resume'
        try:
            action = batch_action(load())
            if action['action'] in CLEANUP_ACTIONS:
                execute(step_args(args, action['action'], action['step']))
        except (OSError, ValueError, KeyboardInterrupt) as error:
            reason += f'; cleanup pending ({error})'
        return {'status': 'interrupted', 'reason': reason}


def run_application(args, application, root, preflight, *, interrupted=lambda: False):
    args = argparse.Namespace(**{'condition': DEFAULT_CONDITION, **vars(args), 'run': root.name})
    if root.exists():
        store = RunStore.open(root, run_name=root.name)
        if (store.configuration['run_mode'] == 'rehearsal' or store.configuration.get('scripted_smoke')
                or store.configuration['application'] != application
                or store.configuration['condition']['id'] != args.condition):
            return {'status': 'blocked', 'reason': 'batch requires a development run for the selected application and condition'}
        checks = doctor.inspect(args, [application], run=store)
    else:
        checks = preflight
    failed = [check['detail'] for check in checks
              if check['status'] != 'PASS' and check['check'] != 'run-cleanup']
    if failed:
        return {'status': 'blocked', 'reason': '; '.join(failed)}
    if not root.exists():
        operator.initialize(argparse.Namespace(**{**vars(args), 'application': application,
                            'runtime_config': doctor.runtime_path(args, application), 'condition': args.condition,
                            'steps': None, 'investigation': 'none', 'evaluator_manifest': None}))
    return advance(args, interrupted=interrupted)


def main(args):
    interrupted = False

    def stop(signum, frame):
        nonlocal interrupted
        if not interrupted:
            interrupted = True
            raise KeyboardInterrupt

    old_handlers = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    applications = selected_applications(args)
    document = {'started_at': datetime.now(timezone.utc).isoformat(), 'applications': []}
    try:
        preflight = doctor.inspect(args, applications)
        doctor.print_checks(preflight, 'text')
        for application in applications:
            name = None
            try:
                package = benchmark.load(application)
                name = run_name(application, getattr(args, 'condition', DEFAULT_CONDITION), package['version'], args.run_suffix)
                root = run_directory(args.runs_root, name)
                selected = [check for check in preflight if check['application'] in (None, application)]
                result = run_application(args, application, root, selected, interrupted=lambda: interrupted)
            except (OSError, ValueError, KeyError, TypeError) as error:
                result = {'status': 'blocked', 'reason': str(error)}
            document['applications'].append(dict(result, application=application, run=name))
            if interrupted or result['status'] == 'interrupted':
                break
    except KeyboardInterrupt:
        interrupted = True
    finally:
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
    document['interrupted'] = interrupted
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    report = run_directory(args.runs_root, f'batch-{timestamp}.json')
    report.parent.mkdir(parents=True, exist_ok=True)
    write_json(report, document)
    for row in document['applications']:
        print(f"{row['application']} {row['status']} {row.get('reason', str(row.get('developed')) + ' steps developed')}")
    print(f'Batch report {report}')
    return 130 if interrupted else int(any(row['status'] != 'complete' for row in document['applications']))
