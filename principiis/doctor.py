"""Read-only operator checks for baseline runs."""
import json
import os
from pathlib import Path
import shlex
import subprocess

from . import benchmark, status
from .development_runtime import (DockerCLI, docker_run, host_settings, inspect_image,
                                  load_allowlist, local_path, read_config)
from .evaluator_lookup import matches
from .network_measurement import dedicated_login
from .run_store import REPOSITORY, RunStore, digest, run_directory


def runtime_path(args, application):
    selected = Path(args.runtime_config or f'~/.principiis-measure/runtime-{application}.json').expanduser()
    return selected / f'runtime-{application}.json' if selected.is_dir() else selected


def clean_checkout():
    result = subprocess.run(['git', '-C', str(REPOSITORY), 'status', '--porcelain',
                             '--untracked-files=all', '--', 'principiis', 'benchmarks', 'experiments'],
                            check=True, capture_output=True, text=True, timeout=10)
    if result.stdout:
        raise ValueError('principiis/, benchmarks/ or experiments/ has local changes')


def check_login(value):
    path = Path(local_path(value, 'auth_file'))
    dedicated_login(path)
    if path.stat().st_mode & 0o077 or not path.stat().st_mode & 0o400:
        raise ValueError('login permissions must permit owner read and deny group and other access')


def release(application):
    metadata = benchmark.load(application)
    parent = benchmark.directory(application) / 'evaluator'
    versions = sorted(path for path in parent.iterdir() if path.is_dir())
    if len(versions) != 1:
        raise ValueError('expected exactly one evaluator version directory')
    manifest = versions[0] / 'manifest.json'
    if digest(manifest) != metadata['private_bundle_sha256']:
        raise ValueError('evaluator manifest SHA-256 differs from the package pin')
    declaration = json.loads(manifest.read_text())
    if not matches(manifest.parent, manifest.name, metadata['private_bundle_sha256'], declaration['files']):
        raise ValueError('evaluator dependency SHA-256 differs from the manifest')
    return metadata, manifest, declaration


def qualification_evidence(metadata, manifest):
    """Reject absent or stale control evidence for the evaluator being released."""
    record_path = (manifest.parents[2] / 'controls' / manifest.parent.name /
                   'records' / 'qualification.json')
    try:
        record = json.loads(record_path.read_text())
    except FileNotFoundError as error:
        raise ValueError('qualification evidence is missing') from error
    if not isinstance(record, dict):
        raise ValueError('qualification evidence is invalid')
    pin = record.get('manifest_sha256', record.get('evaluator_manifest_sha256'))
    if pin != metadata['private_bundle_sha256']:
        raise ValueError('qualification evidence belongs to a different manifest')
    rehearsal = record.get('rehearsal') or record.get('full_rehearsal')
    if rehearsal is None and 'cells' in record and 'unexpected' in record:
        rehearsal = record
    if not isinstance(rehearsal, dict):
        raise ValueError('qualification evidence is incomplete')
    cells = rehearsal.get('cells')
    rows = rehearsal.get('rows')
    if not ((isinstance(cells, list) and bool(cells)) or
            (type(rows) is int and rows > 0)):
        raise ValueError('qualification evidence is incomplete')
    if 'unexpected' not in rehearsal and 'all_as_expected' not in rehearsal:
        raise ValueError('qualification evidence is incomplete')
    if (('unexpected' in rehearsal and
         (type(rehearsal['unexpected']) is not int or rehearsal['unexpected'] != 0)) or
            ('all_as_expected' in rehearsal and rehearsal['all_as_expected'] is not True)):
        raise ValueError('qualification rehearsal has unexpected outcomes')
    return record


def check_requests_current(store, metadata):
    """The run still develops the published package's requests; no evaluator is involved."""
    if (store.configuration.get('package_version') != metadata['version']
            or any(metadata['files'].get(step['request']) !=
                   store.configuration['frozen_files'][step['request']] for step in store.sequence['steps'])):
        raise ValueError('run is stale: new run needed')


def check_current(store, published):
    metadata, _, declaration = published
    bound = store.binding
    if (store.configuration.get('package_version') != metadata['version']
            or any(metadata['files'].get(step['request']) !=
                   store.configuration['frozen_files'][step['request']] for step in store.sequence['steps'])
            or not bound or bound['version'] != declaration['version']
            or bound['manifest_sha256'] != metadata['private_bundle_sha256']):
        raise ValueError('run is stale: new run needed')
    recorded = Path(bound['manifest'])
    if not recorded.is_absolute():
        manifest = store.root / recorded
        if not matches(manifest.parent, manifest.name, bound['manifest_sha256'], bound['files']):
            raise ValueError('run is stale: new run needed (retained evaluator changed)')


def inspect(args, applications, *, run=None, rehearsal=False):
    checks = []

    def check(name, remediation, probe, *, application=None):
        entry = {'check': name, 'application': application, 'status': 'PASS'}
        checks.append(entry)
        try:
            return probe()
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            entry.update(status='FAIL', detail=' '.join(str(error).splitlines()), remediation=remediation)
            return None

    def runs_root():
        directory = run_directory(args.runs_root, args.run or 'doctor-probe')
        parent = next(path for path in (directory.parent, *directory.parent.parents) if path.exists())
        if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
            raise ValueError('runs root is not writable')
        return directory

    name = args.run
    root = check('runs-root', 'export PRINCIPIIS_RUNS_ROOT=/path/to/isolated/runs',
                 runs_root)
    check('checkout', 'git status --short -- principiis benchmarks experiments', clean_checkout)
    check('egress', 'git diff HEAD -- fixtures/development/network_allowlist.json', load_allowlist)

    if name and run is None and root:
        run = check('run', 'principiis status --run "$RUN"', lambda: RunStore.open(root, run_name=name))
    if not applications:
        applications = [run.configuration['application']] if run else benchmark.applications()
    if run:
        report = check('run-status', 'principiis status --run "$RUN"', lambda: status.build(run))
        if report and report['active_operation']['active']:
            check('run-lock', 'principiis status --run "$RUN"', lambda: fail('run has an active operation'))
        if report and report['next_action']['action'].startswith('cleanup'):
            action = report['next_action']
            check('run-cleanup', f"principiis {action['action']} --run {shlex.quote(name)} --step {action['step']}",
                  lambda: fail('run has unresolved cleanup'))

    for application in applications:
        def app_check(name, remediation, probe):
            return check(name, remediation, probe, application=application)

        # Batch develops every request with no evaluator (#132); only `rehearse` still needs one.
        published = (app_check('evaluator', 'git status --short -- benchmarks/' + application,
                               lambda: release(application)) if rehearsal else None)
        metadata = None if rehearsal else app_check('package', 'git status --short -- benchmarks/' + application,
                                                    lambda: benchmark.load(application))
        if metadata:
            allow_draft = getattr(args, 'allow_draft', False)
            def frozen_requests():
                benchmark.require_frozen_package(metadata, allow_draft=allow_draft)
                if (allow_draft and benchmark.draft_package(metadata) and run
                        and run.configuration['application'] == application
                        and run.configuration['run_mode'] == 'qualification'
                        and not run.configuration.get('allow_draft')):
                    raise ValueError('run is stale: new run needed to record --allow-draft')

            app_check('request-freeze', f'principiis doctor --application {application} --allow-draft',
                      frozen_requests)
        path = runtime_path(args, application)
        if run and application == run.configuration['application']:
            if metadata:
                app_check('run-current', f'principiis doctor --application {application}',
                          lambda: check_requests_current(run, metadata))
            if published:
                app_check('run-current', f'principiis doctor --application {application}',
                          lambda: check_current(run, published))
            path = run.root / 'runtime.json'
        config = app_check('runtime-config', f'${{EDITOR:-vi}} {shlex.quote(str(path))}', lambda: read_config(path))
        if config is None:
            continue
        app_check('login', 'chmod 600 "$DEDICATED_CODEX_AUTH_FILE"', lambda: check_login(config['auth_file']))
        if published and config['image'] != published[2]['runtime_image']:
            app_check('runtime-pin', f'${{EDITOR:-vi}} {shlex.quote(str(path))}',
                      lambda: fail('configured image differs from the pinned runtime image'))

        def daemon():
            settings = host_settings(config)
            docker = DockerCLI(local_path(config['docker'], 'docker', executable=True), settings['docker_socket'])
            docker_run(docker, ['version', '--format', '{{.Server.Version}}'])
            return docker

        docker = app_check('docker', 'docker info', daemon)
        if docker:
            app_check('runtime-image', 'docker load -i "$PINNED_RUNTIME_IMAGE_TAR"',
                      lambda: inspect_image(docker, config['image']))
            if published:
                for image in sorted(set(published[2]['evaluator_images'].values())):
                    app_check(f'checker-image {image}', 'docker load -i "$PINNED_CHECKER_IMAGE_TAR"',
                              lambda: docker_run(docker, ['image', 'inspect', image], timeout=5))
    return checks


def fail(message):
    raise ValueError(message)


def print_checks(checks, output_format):
    if output_format == 'json':
        print(json.dumps(checks, indent=2))
    else:
        for check in checks:
            scope = f"{check['application']} " if check['application'] else ''
            detail = f" | {check['detail']} | {check['remediation']}" if check['status'] != 'PASS' else ''
            print(f"{check['status']} {scope}{check['check']}{detail}")
    return any(check['status'] != 'PASS' for check in checks)
