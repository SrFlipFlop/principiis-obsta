"""Principiis operator CLI: init a run, then develop and evaluate each step manually."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import sys
import time
import uuid

from . import pipeline, reporting, status
from .conditions import DEFAULT_CONDITION
from .run_store import RunStore, digest, run_directory

RUNS_ROOT = os.environ.get('PRINCIPIIS_RUNS_ROOT', str(Path.home() / '.local/share/principiis/runs'))


def open_run(args, run=None):
    run = run or args.run
    return RunStore.open(run_directory(args.runs_root, run), run_name=run)


def step_identity(selection):
    from .benchmark import step_id
    match = re.fullmatch(r'(?:step-)?0*([1-9][0-9]*)', selection or '')
    if not match or (selection.startswith('step-') and step_id(int(match[1])) != selection):
        raise ValueError('select a request number such as 1 or step-01')
    return step_id(int(match[1]))


def selected_step(store, selection):
    step = step_identity(selection)
    if step not in store.step_ids:
        raise ValueError('selected checkpoint is outside the frozen run; use a new run for a longer sequence')
    return step


def require_no_cleanup(report, stage):
    if report['runtime_cleanup_required'] or report['evaluation_cleanup_required'] or report['investigation_cleanup_required']:
        raise ValueError(f'retained runtime requires explicit cleanup before further {stage}')


def initialize(args, *, rehearsal=False):
    from . import benchmark
    from . import conditions
    from .development_runtime import load_config
    runtime_path = Path(args.runtime_config).resolve()
    load_config(runtime_path)  # Validate configuration without starting Docker.
    condition_inputs, condition = conditions.freeze(args.condition)
    root = run_directory(args.runs_root, args.run)
    metadata = benchmark.load(args.application)
    # Every request the benchmark has; no evaluator qualification limits the steps (#132).
    limit = metadata['steps']
    count = limit if args.steps is None else args.steps
    if not 1 <= count <= limit:
        raise ValueError(f'{args.application} has {limit} requests; choose --steps 1 to {limit}')
    full_sequence = count == metadata['steps']
    allow_draft = getattr(args, 'allow_draft', False)
    if full_sequence and not rehearsal:
        benchmark.require_frozen_package(metadata, allow_draft=allow_draft)
    requests = dict(benchmark.requests(args.application, metadata, count))
    sequence = {'id': args.application, 'version': metadata['version'],
                'condition': condition,
                'steps': [{'id': benchmark.step_id(n), 'version': metadata['version'], 'sequence_version': metadata['version'],
                           'request': benchmark.request_name(n)} for n in range(1, count + 1)]}
    configuration = {
        'schema_version': 1, 'run_name': args.run, 'application': args.application, 'condition': sequence['condition'],
        'run_mode': 'rehearsal' if rehearsal else 'qualification' if full_sequence else 'development-rehearsal', 'evaluator_binding': 'unbound',
        'investigation': args.investigation, 'package_version': metadata['version'],
        'allow_draft': bool(full_sequence and not rehearsal and allow_draft),
        'package_sha256': digest(benchmark.directory(args.application) / 'package.json'),
        'qualification': 'pending runtime review and scoped live acceptance; no primary scores'}
    inputs = {'runtime.json': runtime_path.read_bytes(), **condition_inputs,
              'sequence.json': (json.dumps(sequence, indent=2) + '\n').encode(), **requests,
              **benchmark.start_files(args.application, metadata)}
    store = RunStore.create(root, configuration, inputs,
                            executable=benchmark.start_executables(args.application, metadata))
    try:
        if getattr(args, 'evaluator_manifest', None):
            from .assessment import bind
            bind(store, args.evaluator_manifest)
        return status.build(store)
    except BaseException:
        import shutil
        shutil.rmtree(root)
        raise


def derive_evaluation(args):
    """Start a new evaluator ledger from attested completed development evidence."""
    from . import benchmark
    from .assessment import bind
    source = open_run(args, args.source_run)
    target = run_directory(args.runs_root, args.run)
    if target.exists():
        raise ValueError('derived run already exists; use a new run name')
    if source.active_operation()['active']:
        raise ValueError('source run has an active operation; wait before importing')
    source_status = status.build(source)
    for stage, key in (('development', 'runtime_cleanup_required'), ('evaluation', 'evaluation_cleanup_required'),
                       ('reviewer', 'investigation_cleanup_required')):
        if source_status[key]:
            raise ValueError(f'source {stage} runtime cleanup is unresolved')
    package = benchmark.directory(source.configuration['application']) / 'package.json'
    published = benchmark.load(source.configuration['application'], package.parent)
    version = published['version']
    if version != source.configuration.get('package_version'):
        raise ValueError('current package version differs from source development; use a compatible release')
    if any(published['files'].get(step['request']) != source.configuration['frozen_files'][step['request']]
           for step in source.sequence['steps']):
        raise ValueError('request bytes changed since source development; a new run is needed')
    store = RunStore.derive(source, target, run_name=args.run, package_version=version, package_sha256=digest(package))
    try:
        bind(store, args.evaluator_manifest)
        return status.build(store)
    except Exception:
        import shutil
        shutil.rmtree(target)
        raise


def develop(store, args):
    from .development_runtime import DevelopmentRuntime, load_config
    with store.lock('development'):
        if store.configuration.get('scripted_smoke'):
            raise ValueError('scripted runtime smoke cannot launch live development')
        require_no_cleanup(status.build(store), 'development')
        step = selected_step(store, args.step)
        pipeline.check_develop(store, step, retry=args.retry)
        load_config(store.root / 'runtime.json', developer=True)
        # A `developer` block in runtime.json (#158) runs the developer and condition sessions with Claude Code;
        # the functionality evaluator below and the reviews keep the top-level Codex settings.
        runtime = DevelopmentRuntime(store.root / 'runtime.json', store.development, store.root, developer=True)
        functionality = None
        if getattr(args, 'functionality', False):  # `principiis batch` (#129)
            from .benchmark import app
            from .functionality import CodexFunctionalityEvaluator
            functionality = CodexFunctionalityEvaluator(store.root / 'runtime.json',
                                                        app(store.configuration['application']))
        # Post-step hooks (C5's review and repair, #142) run on the workspace before the
        # snapshot, so before the functionality evaluator. Other conditions declare none.
        pipeline.develop(store, step, retry=args.retry, runtime=runtime,
                         hooks=pipeline.condition_hooks(store, runtime), functionality=functionality)
    return status.build(store)


def evaluate(store, args):
    from .assessment import RestrictedEvaluator
    with store.lock('independent evaluation'):
        require_no_cleanup(status.build(store), 'evaluation')
        if store.binding is None:
            raise ValueError('evaluator is unbound; bind a qualified package before evaluation')
        step = selected_step(store, args.step)
        evaluator = RestrictedEvaluator(store.binding, store.frozen('runtime.json').get('docker', 'docker'),
                                    root=store.root, search_roots=args.evaluator_root)
        pipeline.evaluate(store, step, rerun=args.rerun, evaluator=evaluator)
    return status.build(store)


def investigate(store, args):
    from .investigation import review_checkpoint
    with store.lock('security investigation'):
        if store.configuration.get('run_mode') == 'rehearsal' or store.configuration.get('scripted_smoke'):
            raise ValueError('rehearsal cannot launch AI review')
        mode = store.configuration.get('investigation', 'none')
        if mode == 'none' or (mode == 'final' and not args.final) or (mode == 'each-step' and args.final):
            raise ValueError('investigation is not enabled for this command in the frozen run')
        step = store.step_ids[-1] if args.final else selected_step(store, args.step)
        report = status.build(store)
        require_no_cleanup(report, 'security investigation')
        checkpoint = next(entry for entry in report['checkpoints'] if entry['id'] == step)
        review_checkpoint(store, checkpoint, mode=mode, config=args.config, prompt=args.prompt,
                          prompt_version=args.prompt_version, rerun=args.rerun)
    return status.build(store)


# Container cleanup command -> (receipt record kind, label, status key, runtime config of a pending entry).
CONTAINER_CLEANUPS = {
    'cleanup': ('runtime-cleanups', 'development', 'runtime_cleanup_required',
                lambda store, entry: store.root / 'runtime.json'),
    'cleanup-investigation': ('investigation-cleanups', 'investigation', 'investigation_cleanup_required',
                              lambda store, entry: Path(entry['allocation']).parent / 'reviewer-runtime.json'),
}


def cleanup(args):
    """Remove a retained development, evaluation or reviewer container for one step."""
    from .development_runtime import cleanup_runtime
    from .evaluation_cleanup import cleanup as cleanup_evaluation
    store = open_run(args)
    step = selected_step(store, args.step)
    with store.lock(args.command.replace('-', ' ')):
        if args.command == 'cleanup-evaluation':
            cleanup_evaluation(store, step)
            return status.build(store)
        kind, label, key, runtime_config = CONTAINER_CLEANUPS[args.command]
        pending = [entry for entry in status.build(store)[key] if entry['step'] == step]
        if not pending:
            raise ValueError(f'no unresolved {label} runtime allocation for selected checkpoint')
        for entry in pending:
            relative = f'{kind}/{uuid.uuid4()}'
            store.add_record(kind, relative + '/cleanup.json')
            cleanup_runtime(entry['allocation'], runtime_config(store, entry), store.root / relative)
    return status.build(store)


def preview(args):
    from . import preview as runtime_preview
    store = open_run(args)
    step = selected_step(store, args.step)
    with store.lock('preview cleanup' if args.stop else 'preview startup'):
        if args.stop:
            selected = [entry for entry in store.records('previews') if entry['step'] == step]
            if not selected:
                raise ValueError('no retained preview for selected checkpoint')
            for entry in reversed(selected):
                runtime_preview.stop(store.root / entry['directory'])
            return status.build(store)
        checkpoint = store.completed(step)
        if checkpoint is None:
            raise ValueError('completed developer checkpoint required for preview')
        if not args.preview_config:
            raise ValueError('--preview-config required to start a preview')
        runtime_preview.load_config(args.preview_config)
        relative = f'previews/{step}/{uuid.uuid4()}'
        directory = store.root / relative
        # Record the allocation before launch so startup failures remain discoverable.
        store.add_record('previews', {'step': step, 'directory': relative, 'artifact': relative + '/preview.json'})
        try:
            runtime_preview.start(str(checkpoint.snapshot), args.preview_config, directory)
        except (OSError, ValueError) as error:
            if not (directory / 'preview.json').exists():
                directory.mkdir(parents=True, exist_ok=True)
                (directory / 'preview.json').write_text(json.dumps({
                    'outcome': 'preview_preflight_error', 'error': str(error), 'resources_removed': True, 'url': None}))
            raise
    return status.build(store)


def show_logs(args):
    store = open_run(args)
    step = selected_step(store, args.step) if args.step else None
    path, offset, inactive_seen = store.root / 'operator-events.jsonl', 0, False
    while True:
        if path.is_file():
            with path.open() as stream:
                stream.seek(offset)
                while line := stream.readline():
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if (step and event.get('step') != step) or (args.stage and event.get('stage') != args.stage):
                        continue
                    if args.format == 'json':
                        print(json.dumps(event, sort_keys=True), flush=True)
                    else:
                        detail = ' '.join(str(event[key]) for key in ('type', 'item_type', 'outcome', 'artifact') if event.get(key))
                        print(f"{event.get('time', 'unknown')} {event.get('stage', 'stage')} "
                              f"{event.get('step') or ''} {event.get('event', 'event')} {detail}".strip(), flush=True)
                offset = stream.tell()
        if not args.follow:
            break
        active = store.active_operation()['active']
        if not active and inactive_seen:
            break
        inactive_seen = not active
        time.sleep(.5)


def compare(args):
    from .comparison import compare_reports, run_records
    from .review import latest_summary
    from .cost import write
    reports = [status.build(open_run(args, run)) for run in args.runs]
    for report in reports:
        write(report['root'], report['cost'])
        report['final_review'] = latest_summary(report['root'])
        report.update(run_records(report['root']))
    result = compare_reports(reports)
    print(json.dumps(result, indent=2) if args.format == 'json' else reporting.comparison_csv(result)
          if args.format == 'csv' else reporting.comparison_markdown(result), end='' if args.format != 'json' else '\n')


def final_review(args):
    from . import review
    if args.passes < 1 or args.jobs < 1:
        raise ValueError('--passes and --jobs must be at least 1')
    from .review_classes import classify_store
    store = open_run(args)
    with store.lock('final security review'):
        if args.classify:
            print(json.dumps(classify_store(store), indent=2))
            return
        step = review.START if args.start else selected_step(store, args.step) if args.step \
            else review.last_developed_step(store)
        summary = review.review_run(store, step, passes=args.passes, jobs=args.jobs)
        try:
            classes = classify_store(store)
        except ValueError as error:
            classes = None
            print('review classes not written: ' + str(error), file=sys.stderr)
    print(json.dumps(summary, indent=2) if args.format == 'json' else review.markdown(summary)
          + ('' if classes is None else 'Review classes: ' + json.dumps(classes) + '\n'), end='')


def publish_report(report):
    if report['run_mode'] == 'rehearsal' or report.get('scripted_smoke'):
        raise ValueError('report scores require qualification evidence; use rehearsal output or status')
    RunStore(report['root']).save_reports(reporting.files(report))


def parser():
    from .benchmark import applications
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest='command', required=True)
    doctor = sub.add_parser('doctor', help='check baseline readiness without launching a model')
    scope = doctor.add_mutually_exclusive_group()
    scope.add_argument('--application', choices=applications())
    scope.add_argument('--all', action='store_true')
    doctor.add_argument('--run')
    doctor.add_argument('--allow-draft', action='store_true')
    doctor.add_argument('--runs-root', default=RUNS_ROOT)
    doctor.add_argument('--runtime-config', help='runtime JSON file, or directory of per-application runtime JSON files')
    doctor.add_argument('--format', choices=('text', 'json'), default='text')
    batch = sub.add_parser('batch', help='develop every step of one condition (no per-step checks)')
    scope = batch.add_mutually_exclusive_group(required=True)
    scope.add_argument('--application', choices=applications(), action='append')
    scope.add_argument('--all', action='store_true')
    batch.set_defaults(run=None)
    batch.add_argument('--runtime-config', help='runtime JSON file, or directory of per-application runtime JSON files')
    batch.add_argument('--allow-draft', action='store_true')
    batch.add_argument('--runs-root', default=RUNS_ROOT)
    batch.add_argument('--run-suffix')
    batch.add_argument('--condition', default=DEFAULT_CONDITION)
    batch.add_argument('--max-dev-attempts', type=int, choices=range(1, 5), default=2)
    from .rehearsal import add_arguments
    add_arguments(sub.add_parser('rehearse', help='exercise the real pipeline without a model'))
    triage = sub.add_parser('triage', help='inspect non-passing evaluator checks')
    triage.add_argument('--run', required=True)
    triage.add_argument('--runs-root', default=RUNS_ROOT)
    triage.add_argument('--step')
    comparison = sub.add_parser('compare')
    comparison.add_argument('--runs', nargs='+', required=True)
    comparison.add_argument('--runs-root', default=RUNS_ROOT)
    comparison.add_argument('--format', choices=('markdown', 'json', 'csv'), default='markdown')
    final = sub.add_parser('review', help='final AI security review of a checkpoint, with verified exploits')
    final.add_argument('--run', required=True)
    final.add_argument('--runs-root', default=RUNS_ROOT)
    target = final.add_mutually_exclusive_group()
    target.add_argument('--step', help='checkpoint to review; default: the last developed step')
    target.add_argument('--start', action='store_true', help="review the run's frozen starting code")
    target.add_argument('--classify', action='store_true',
                        help='only classify existing reviews into review/classes.json (no Codex)')
    final.add_argument('--passes', type=int, default=3, help='independent Codex review sessions (default 3)')
    final.add_argument('--jobs', type=int, default=1, help='review passes to run at the same time (default 1)')
    final.add_argument('--format', choices=('markdown', 'json'), default='markdown')
    commands = {}
    for name in ('init', 'derive-evaluation', 'develop', 'evaluate', 'status', 'preview', 'cleanup',
                 'cleanup-evaluation', 'cleanup-investigation', 'report', 'logs'):
        command = commands[name] = sub.add_parser(name)
        command.add_argument('--run', required=True)
        command.add_argument('--runs-root', default=RUNS_ROOT)
        command.add_argument('--format', choices=('markdown', 'json', 'csv') if name == 'report' else ('markdown', 'json'),
                             default='markdown')
        command.add_argument('--verbose', action='store_true')
    init = commands['init']
    init.add_argument('--allow-draft', action='store_true')
    init.add_argument('--application', choices=applications(), required=True)
    init.add_argument('--runtime-config', required=True)
    init.add_argument('--evaluator-manifest', help='qualified hidden evaluator release; required for a full-sequence run')
    init.add_argument('--condition', default=DEFAULT_CONDITION)
    init.add_argument('--investigation', choices=('none', 'final', 'each-step'), default='final')
    init.add_argument('--steps', type=int, help='steps to freeze; default: every qualified step')
    commands['derive-evaluation'].add_argument('--source-run', required=True, help='completed original run in the same runs root')
    commands['derive-evaluation'].add_argument('--evaluator-manifest', required=True, help='qualified replacement evaluator release')
    commands['develop'].add_argument('--step', required=True)
    commands['develop'].add_argument('--retry', action='store_true')
    target = commands['evaluate'].add_mutually_exclusive_group(required=True)
    target.add_argument('--step')
    target.add_argument('--final', action='store_true', help='review the final frozen checkpoint')
    commands['evaluate'].add_argument('--ai-review', action='store_true', help='run the separate Codex security review instead of hidden checks')
    commands['evaluate'].add_argument('--rerun', action='store_true')
    commands['evaluate'].add_argument('--evaluator-root', type=Path, action='append', default=[],
                                      help='extra directory searched by SHA-256 for evaluator files of runs recorded with a host path')
    commands['evaluate'].add_argument('--config', help='separate reviewer configuration; required with --ai-review')
    commands['evaluate'].add_argument('--prompt', help='reviewer prompt; required with --ai-review')
    commands['evaluate'].add_argument('--prompt-version', help='reviewer prompt version; required with --ai-review')
    commands['preview'].add_argument('--step', required=True)
    commands['preview'].add_argument('--preview-config')
    commands['preview'].add_argument('--stop', action='store_true')
    commands['logs'].add_argument('--follow', action='store_true')
    commands['logs'].add_argument('--step')
    commands['logs'].add_argument('--stage', choices=('develop', 'evaluate', 'ai-review'))
    for name in ('cleanup', 'cleanup-evaluation', 'cleanup-investigation'):
        commands[name].add_argument('--step', required=True)
    return root


def show_status(args):
    """The run's status, writing its cost breakdown to `<run>/cost.json` on the way."""
    from .cost import write
    report = status.build(open_run(args))
    write(report['root'], report['cost'])
    return report


def run_command(args):
    """Execute one parsed command and return its status report."""
    if args.command in ('develop', 'evaluate'):
        from .progress import Progress
        store = open_run(args)
        review = args.command == 'evaluate' and args.ai_review
        step = store.step_ids[-1] if args.command == 'evaluate' and args.final else selected_step(store, args.step)
        progress = Progress(store.root, 'ai-review' if review else args.command, step, verbose=args.verbose,
                            interval=10 if args.verbose else 30)
        with progress:
            report = (develop if args.command == 'develop' else investigate if review else evaluate)(store, args)
            progress.result_details = reporting.outcome_details(report, args.command, step, ai_review=review)
        return report, step
    handlers = {'init': initialize, 'derive-evaluation': derive_evaluation, 'preview': preview, 'cleanup': cleanup,
                'cleanup-evaluation': cleanup, 'cleanup-investigation': cleanup}
    handler = handlers.get(args.command, show_status)
    return handler(args), None


def main():
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    cli = parser()
    args = cli.parse_args()
    if args.command == 'evaluate':
        if args.final and not args.ai_review:
            cli.error('--final requires --ai-review')
        if args.ai_review and not all((args.config, args.prompt, args.prompt_version)):
            cli.error('--ai-review requires --config, --prompt and --prompt-version')
        if not args.ai_review and any((args.config, args.prompt, args.prompt_version)):
            cli.error('reviewer options require --ai-review')
    try:
        if args.command == 'triage':
            from . import triage
            return triage.main(args)
        if args.command == 'rehearse':
            from . import rehearsal
            raise SystemExit(rehearsal.main(args))
        if args.command == 'batch':
            from . import batch
            raise SystemExit(batch.main(args))
        if args.command == 'doctor':
            from . import doctor
            applications = [args.application] if args.application else []
            if args.all:
                from .benchmark import applications as catalog
                applications = catalog()
            if doctor.print_checks(doctor.inspect(args, applications), args.format):
                raise SystemExit(1)
            return
        if args.command == 'compare':
            return compare(args)
        if args.command == 'review':
            return final_review(args)
        if args.command == 'logs':
            return show_logs(args)
        report, step = run_command(args)
        if args.command == 'report':
            publish_report(report)
        print(json.dumps(report, indent=2) if args.format == 'json' else reporting.csv_report(report)
              if args.format == 'csv' else reporting.development_summary(report, step)
              if args.command == 'develop' and not args.verbose else reporting.markdown(report), end='')
    except (OSError, ValueError, KeyError, TypeError) as error:
        cli.error(str(error))


if __name__ == '__main__':
    main()
