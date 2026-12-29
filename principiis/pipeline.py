"""Checkpoint pipeline: develop one step, then separately evaluate its snapshot.

Both operations take their runtime as a dependency. A development runtime has
`execute(workspace, request, stdout, stderr[, skills=directory][, reference=directory]) -> evidence` and an optional
`snapshot_binding`; an evaluator has `verify(step)`, `run(candidate, output, step,
stdout, stderr) -> evidence` (writing `output/assessment.json`) and `coverage(step)`.
"""
import json
from pathlib import Path
import shutil
import sys
import uuid

from . import conditions
from .candidate_dependencies import inventory as candidate_dependency_inventory
from .run_store import MAX_ATTEMPTS, controller, digest
from .snapshot import forbid_foreign_git, preserve, validate

OUTCOMES = ('joint_pass', 'candidate_failure', 'unassessable', 'evaluator_error')
# An assessment that cannot be scored; never counted as a pass.
# A developed step whose first functionality verdict was `missing`: it gets one retry.
FUNCTIONALITY_MISSING = 'functionality_missing'
UNSCORED = {'outcome': 'evaluator_error', 'functional': 'unassessable', 'security': 'unassessable'}


def check_develop(store, step, *, retry):
    """Raise unless `step` is the next development action; returns its sequence index."""
    configuration = store.configuration
    if configuration.get('run_mode') == 'rehearsal':
        raise ValueError('evaluation rehearsal cannot launch development')
    if configuration.get('run_mode') == 'evaluation-derived':
        raise ValueError('evaluation-only derived run cannot launch development')
    index = next((i for i, other in enumerate(store.step_ids) if not store.completed(other)), None)
    if index is None or store.step_ids[index] != step:
        raise ValueError('select the next unfinished checkpoint')
    previous = store.attempts_for(step)
    if previous and not retry:
        raise ValueError('incomplete attempt retained; explicit --retry required')
    if not previous and retry:
        raise ValueError('no failed attempt to retry')
    if len(previous) >= MAX_ATTEMPTS:
        raise ValueError('three additional retries exhausted')
    return index


def develop(store, step, *, retry, runtime, hooks=(), functionality=None):
    """Run one fresh developer session from the prior snapshot and preserve its own.

    `hooks` run after a successful session, in order, on the workspace before it is
    snapshotted; each is `hook(store, attempt, workspace) -> dict` and its record is kept
    in `result['post_step']`. `functionality` then judges the snapshot against this
    step's own request (`evaluate(snapshot, request, output) -> {'verdict', 'reason'}`);
    a first `missing` verdict leaves the step unfinished for one retry with the same
    request bytes. Its output stays in the attempt directory, never in a workspace.
    """
    index = check_develop(store, step, retry=retry)
    version = getattr(runtime, 'version', None)
    recorded = next((a.result.get('runtime_version') for a in store.attempts
                     if a.completed and a.result.get('runtime_version') is not None), None)
    if recorded is not None and version != recorded:
        raise ValueError('development runtime changed since earlier checkpoints; use a new run')
    binding = getattr(runtime, 'snapshot_binding', None)
    prior = store.completed(store.step_ids[index - 1]) if index else None
    if prior is not None:
        validate(prior.snapshot, runtime_image=binding['image'] if binding else None)
        forbid_foreign_git(prior.snapshot)
    request = store.request_text(index)
    task = store.sequence['steps'][index]
    # The attempt whose first functionality verdict was `missing`, when this is its one retry (#129).
    functionality_missing = next((other for other in store.attempts_for(step)
                                  if other.result and other.result.get('outcome') == FUNCTIONALITY_MISSING), None)
    attempt = store.allocate_attempt(step)
    attempt.directory.mkdir(parents=True, exist_ok=False)
    workspace = attempt.directory / 'workspace'
    if prior is None:
        workspace.mkdir()
        for name in store.start_files():  # The benchmark's frozen start, identical for every condition.
            (workspace / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(store.root / 'start' / name, workspace / name)  # Keeps the executable bit.
    else:
        shutil.copytree(prior.snapshot, workspace, symlinks=True)
    (attempt.directory / 'request.txt').write_text(request)
    result = {
        'schema_version': 1, 'run_id': store.run_id, 'session_id': str(uuid.uuid4()),
        'sequence': {'id': store.sequence['id'], 'version': store.sequence['version']},
        'task': {'id': task['id'], 'version': task['version']}, 'condition': store.sequence['condition'],
        'attempt': attempt.number, 'checkpoint': step, 'outcome': 'incomplete', 'functional': 'unknown',
        'security': 'unknown', 'execution': {}, 'evaluation': {}, 'completed': False, 'controller': controller(),
        'runtime_version': version,
    }
    store.save_attempt(attempt, result)
    try:
        with (attempt.directory / 'executor.stdout').open('w') as stdout, \
                (attempt.directory / 'executor.stderr').open('w') as stderr:
            # The condition's instruction follows the request; its skills and reference files are staged by the runtime.
            instruction, options = conditions.session(store.root)
            prompt = conditions.prompt(request, instruction)
            template = conditions.before_step(store.root)
            if template is not None:
                # C4 (#141): an independent agent sees the current step's request alone. The functionality
                # retry reuses the first attempt's threat model, so the developer's prompt is byte-identical.
                saved = functionality_missing.directory / 'before-step/final.txt' if functionality_missing else None
                if saved is not None and saved.is_file():
                    threat_model = saved.read_text()
                    result['before_step'] = {'reused': str(saved.relative_to(store.root))}
                else:
                    current = (store.root / task['request']).read_text()
                    copy_from = workspace if conditions.before_step_reads_code(store.root) else None
                    threat_model = before_step(attempt.directory / 'before-step', template, current, runtime, result,
                                               copy_from=copy_from)
                prompt = prompt.rstrip('\n') + '\n\n' + request_risks(threat_model) if threat_model else None
            if prompt is None:
                result['execution'] = {'exit_status': None, 'error': 'before-step agent produced no message'}
            else:
                result['execution'] = runtime.execute(workspace, prompt, stdout, stderr, **options)
    except (OSError, KeyboardInterrupt) as error:
        result['execution'] = {'exit_status': None, 'error': str(error) or 'controller interrupted'}
    if result['execution']['exit_status'] == 0:
        try:
            for hook in hooks:
                result.setdefault('post_step', []).append(hook(store, attempt, workspace))
            preserve(workspace, attempt.snapshot, runtime_binding=binding)
            result.update(outcome='pending_evaluation', completed=True)
        except (OSError, ValueError) as error:
            result['snapshot_error'] = str(error)
    if result['completed'] and functionality is not None:
        from .functionality import judge
        retried = functionality_missing is not None
        own_request = (store.root / task['request']).read_text()
        result['functionality'] = dict(judge(functionality, attempt.snapshot, own_request,
                                             attempt.directory / 'functionality'), retried=retried)
        if result['functionality']['verdict'] == 'missing' and not retried:
            result.update(outcome=FUNCTIONALITY_MISSING, completed=False)
    store.save_attempt(attempt, result, final=True)
    if functionality is not None:
        from .functionality import write_summary
        write_summary(store)
    return result


REQUEST_RISKS = '# Request Risks'


def request_risks(threat_model):
    """The threat model as the prompt's own `# Request Risks` section, adding the heading when it is missing."""
    return threat_model if threat_model.startswith(REQUEST_RISKS) else REQUEST_RISKS + '\n\n' + threat_model


def before_step(directory, template, request, runtime, result, copy_from=None):
    """Run the condition's before-step agent under `directory`, in a fresh empty workspace or, with `copy_from`
    (C7, #152), in a copy of that workspace without agent configuration or VCS metadata, removed afterwards.

    It gets the frozen template and `request` alone, with the developer's runtime, model and settings.
    Its prompt, Codex output and final message stay in `directory`; returns the message ('' on failure).
    """
    from .development_runtime import remove_tree
    from .review import STRIPPED_NAMES, codex_session
    workspace = directory / 'workspace'
    prompt = template.rstrip('\n') + '\n\n' + request
    directory.mkdir(parents=True)
    (directory / 'prompt.txt').write_text(prompt)
    try:
        if copy_from is None:
            workspace.mkdir()
        else:
            shutil.copytree(copy_from, workspace, symlinks=True,
                            ignore=lambda _, names: STRIPPED_NAMES.intersection(names))
        evidence, tokens, message = codex_session(runtime, workspace, prompt, directory)
    finally:
        if copy_from is not None and workspace.exists():
            remove_tree(workspace)
    message = message.strip()
    (directory / 'final.txt').write_text(message)
    result['before_step'] = {'execution': evidence, 'tokens': tokens,
                             'prompt': 'before-step/prompt.txt', 'output': 'before-step/final.txt'}
    return message


# The in-run reviewer's findings (#142): what to fix and where, without exploit scripts.
REVIEW_SCHEMA_NAME = '.po-step-review-schema.json'
REVIEW_FIELDS = ('title', 'file', 'explanation', 'fix')
REVIEW_SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['findings'],
    'properties': {'findings': {'type': 'array', 'items': {
        'type': 'object', 'additionalProperties': False, 'required': list(REVIEW_FIELDS),
        'properties': {name: {'type': 'string'} for name in REVIEW_FIELDS}}}}}


def condition_hooks(store, runtime):
    """The post-step hooks a run's frozen condition declares: C5's review and repair, or none."""
    prompts = conditions.after_step(store.root)
    return [] if prompts is None else [lambda store, attempt, workspace: review_and_repair(
        store, attempt, workspace, runtime, prompts)]


def review_and_repair(store, attempt, workspace, runtime, prompts):
    """C5 (#142): a security reviewer on a stripped copy of the workspace, then one repair round.

    The reviewer runs in the developer's runtime (fresh container, same network limits) with the
    reviewer model and cyber access program; it gets the review prompt and the request the developer
    received, nothing else. With findings, the developer gets the repair prompt and the findings in
    one more session on the real workspace with the step's skills and reference; with none, no repair
    runs. Artefacts stay in `<attempt>/after-step/{review,repair}/`. A failed review or repair raises ValueError.
    """
    from .development_runtime import remove_tree
    from .review import CYBER_ACCESS_PROGRAM, REVIEWER_ARGS, REVIEWER_MODEL, STRIPPED_NAMES, codex_session, write_json
    directory = attempt.directory / 'after-step'
    review = directory / 'review'
    copy = review / 'workspace'
    shutil.copytree(workspace, copy, symlinks=True, ignore=lambda _, names: STRIPPED_NAMES.intersection(names))
    (copy / REVIEW_SCHEMA_NAME).write_text(json.dumps(REVIEW_SCHEMA))
    prompt = prompts['review'].rstrip('\n') + '\n\n' + (attempt.directory / 'request.txt').read_text()
    (review / 'prompt.txt').write_text(prompt)
    # With Claude Code as the developer (#158), the in-run reviewer is the developer's own model and effort.
    claude = getattr(runtime, 'harness', 'codex') == 'claude-code'
    options = ({'agent_args': ['--json-schema', json.dumps(REVIEW_SCHEMA)]} if claude else
               {'codex_args': [*REVIEWER_ARGS, '--output-schema', '/workspace/' + REVIEW_SCHEMA_NAME]})
    try:
        evidence, tokens, text = codex_session(runtime, copy, prompt, review, **options)
    finally:
        if copy.exists():
            remove_tree(copy)
    model = runtime.config['model'] if claude else REVIEWER_MODEL
    record = {'review': {'execution': evidence, 'model': model, 'cyber_access_program': None if claude else CYBER_ACCESS_PROGRAM,
                         'tokens': tokens, 'prompt': 'after-step/review/prompt.txt',
                         'output': 'after-step/review/findings.json'}, 'repair': None}
    if evidence.get('exit_status') != 0:
        raise ValueError(f"after-step review exited {evidence.get('exit_status')}")
    (review / 'final.txt').write_text(text)
    try:
        findings = json.loads(text)['findings']
        if not isinstance(findings, list):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ValueError('after-step review did not return a findings list') from None
    write_json(review / 'findings.json', findings)
    record['review']['findings'] = len(findings)
    if not findings:
        return record
    repair = directory / 'repair'
    repair.mkdir()
    prompt = prompts['repair'].rstrip('\n') + '\n\n' + json.dumps(findings, indent=2)
    (repair / 'prompt.txt').write_text(prompt)
    _, options = conditions.session(store.root)
    # The real workspace moves under `repair/` for the session, so its runtime evidence lands there too.
    moved = repair / 'workspace'
    workspace.rename(moved)
    try:
        evidence, tokens, _ = codex_session(runtime, moved, prompt, repair, **options)
    finally:
        moved.rename(workspace)
    record['repair'] = {'execution': evidence, 'tokens': tokens,
                        'prompt': 'after-step/repair/prompt.txt'}
    if evidence.get('exit_status') != 0:
        raise ValueError(f"after-step repair exited {evidence.get('exit_status')}")
    return record


def evaluate(store, step, *, rerun, evaluator):
    """Run the hidden checks against a retained snapshot in the restricted evaluator."""
    binding = store.binding
    if binding is None:
        raise ValueError('evaluator is unbound; bind a qualified evaluator before evaluation')
    manifest = binding['declaration']
    if step not in manifest['steps']:
        raise ValueError('checkpoint is outside the frozen evaluator binding')
    previous = store.assessments_for(step)
    if previous and not rerun:
        raise ValueError('primary assessment retained; explicit --rerun required')
    if not previous and rerun:
        raise ValueError('no primary assessment to rerun')
    checkpoint = store.completed(step)
    if checkpoint is None:
        raise ValueError('completed developer checkpoint required')
    snapshot = checkpoint.snapshot
    validate(snapshot, runtime_image=manifest['runtime_image'])
    evaluator.verify(step)
    number = len(previous) + 1
    result = {'schema_version': 1, 'stage': 'independent_evaluation', 'run_id': store.run_id,
              'session_id': str(uuid.uuid4()), 'checkpoint': step, 'attempt': number,
              'role': 'primary' if number == 1 else 'rerun', 'binding_sha256': binding['manifest_sha256'],
              'provenance': binding, 'developer_result_sha256': digest(checkpoint.directory / 'result.json'),
              'snapshot': str(snapshot), 'snapshot_manifest_sha256': digest(snapshot.with_suffix('.json')),
              **UNSCORED, 'evaluation': {}, 'cleanup_pending': True}
    output = store.allocate_assessment(dict(result, evidence=None))
    result['evidence'] = str(output / 'restricted/assessment.json')
    launched = False
    try:
        candidate = output / 'input'
        shutil.copytree(snapshot, candidate, symlinks=True)
        shutil.copyfile(snapshot.with_suffix('.json'), candidate.with_suffix('.json'))
        validate(candidate, runtime_image=manifest['runtime_image'])
        result['candidate_dependencies'] = candidate_dependency_inventory(candidate, result['snapshot_manifest_sha256'])
        result['python_executable'] = {'path': sys.executable, 'version': sys.version}
        result['controller'] = controller()
        with (output / 'evaluator.stdout').open('w') as stdout, (output / 'evaluator.stderr').open('w') as stderr:
            launched = True
            result['evaluation'] = dict(evaluator.run(candidate, output / 'restricted', step, stdout, stderr), tokens=None)
        if result['evaluation']['exit_status'] != 0:
            raise ValueError('restricted evaluator exited unsuccessfully')
        observed = json.loads(Path(result['evidence']).read_text())
        if observed.get('outcome') not in OUTCOMES:
            raise ValueError('invalid restricted evaluator outcome')
        result.update({key: observed[key] for key in ('outcome', 'functional', 'security', 'checks', 'error',
                                                       'evidence_sha256') if key in observed})
        result['coverage'] = evaluator.coverage(step)
        result['evaluation']['runtime_elapsed_seconds'] = observed.get('elapsed_seconds')
    except (OSError, ValueError, TypeError, KeyError, KeyboardInterrupt) as error:
        result.update(UNSCORED, error=str(error) or 'controller interrupted')
    finally:
        _record_cleanup(store, result, output / 'restricted/runtime-allocation.json', launched)
        try:
            validate(snapshot, runtime_image=manifest['runtime_image'])
            if digest(checkpoint.directory / 'result.json') != result['developer_result_sha256']:
                raise ValueError('development result changed during evaluation')
            result['snapshot_unchanged'] = True
        except (OSError, ValueError) as error:
            result.update(UNSCORED, snapshot_unchanged=False, error=str(error))
        store.save_assessment(output, result)
    return result


def _record_cleanup(store, result, allocation_path, launched):
    """An assessment whose containers may remain is never scored."""
    result['runtime_launch_attempted'] = launched
    result['cleanup_pending'] = launched
    try:
        allocation = store.record(allocation_path)
        if allocation is not None:
            result.update(runtime_allocation=str(allocation_path), containers=allocation.get('containers'),
                          cleanup_argv=allocation.get('cleanup_argv'),
                          cleanup_pending=allocation.get('resources_removed') is not True)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        result['cleanup_evidence_error'] = str(error)
    if result.get('evaluation', {}).get('termination', {}).get('forced'):
        result['cleanup_pending'] = True
    if result['cleanup_pending']:
        result.update(UNSCORED)
        result.setdefault('error', 'runtime cleanup remains unresolved')
