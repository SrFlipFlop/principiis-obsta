"""Restricted, model-free checkpoint assessment. Never launches candidate code on host."""
import argparse
import hashlib
import json
import pathlib
import re
import shutil
import os
import stat
import signal
import subprocess
import time
import uuid
from .snapshot import validate, inventory
from .jsonio import write_json
from .development_runtime import (docker_environment, docker_command, load_allowlist, package_environment,
                                  start_egress)

# Budgets (#101): preparation (install/build), application readiness and the checks each
# get their own clock, so a slow install or cold build never eats into the checks.
PREPARE_TIMEOUT = 900
READY_TIMEOUT = 300
CHECK_TIMEOUT = 240
READY_PROBE = ("import sys, urllib.request\n"
               "try:\n"
               "    status = urllib.request.urlopen('http://127.0.0.1:8123/ready', timeout=3).status\n"
               "except Exception as error:\n"
               "    sys.exit(str(error)[:200])\n"
               "print('PO-READY', status)\n"
               "sys.exit(0 if status == 200 else 1)\n")
# Preparation runs the request's documented install/build in the application image, on the
# development allowlist through a token-less egress proxy, into the disposable copy only.
PREPARE_RESTRICTIONS = ['--pull', 'never', '--init', '--read-only', '--cap-drop', 'ALL', '--security-opt',
                        'no-new-privileges', '--memory', '2g', '--memory-swap', '2g', '--cpus', '2',
                        '--pids-limit', '512', '--tmpfs', '/tmp:rw,exec,nosuid,nodev,size=1g,mode=1777',
                        '--user', '1000:1000']
PREPARE_ENVIRONMENT = {'HOME': '/tmp/home', 'DOTNET_CLI_HOME': '/tmp/home', 'npm_config_cache': '/tmp/npm-cache',
                       'COMPOSER_HOME': '/tmp/composer', 'PO_PREPARATION': '1'}


class CandidateFailure(Exception):
    """The candidate could not be prepared or started as its request promises."""


def tree_digest(path):
    """SHA-256 over a prepared tree's paths, file bytes and link targets, never following links."""
    value = hashlib.sha256()
    for directory, folders, files in os.walk(path, followlinks=False):
        folders.sort()
        for name in sorted(files + [f for f in folders if (pathlib.Path(directory) / f).is_symlink()]):
            item = pathlib.Path(directory) / name
            relative = str(item.relative_to(path)).encode()
            if item.is_symlink():
                value.update(b'L' + relative + b'\0' + os.readlink(item).encode() + b'\0')
            elif item.is_file():
                value.update(b'F' + relative + b'\0' + hashlib.sha256(item.read_bytes()).digest())
    return value.hexdigest()


def argv_option(raw, what):
    command = json.loads(raw) if raw else None
    if command is not None and (not isinstance(command, list) or not command
            or not all(isinstance(arg, str) and arg and '\0' not in arg for arg in command)):
        raise ValueError(f'{what} must be a nonempty JSON argv')
    return command


def digest(path, *, runtime_image=None):
    if not path.is_dir():
        raise ValueError('snapshot must be an existing directory')
    if path.with_suffix('.json').exists():
        validate(path, runtime_image=runtime_image)
        # Retained manifests define lexical file/link semantics, including image-bound
        # interpreters. Hash that verified inventory without resolving links on host.
        return hashlib.sha256(json.dumps(inventory(path, runtime_binding={
            'image': runtime_image, 'symlink_targets': [item['link'] for item in json.loads(path.with_suffix('.json').read_text()).values()
            if item.get('runtime_image') == runtime_image]} if runtime_image else None), sort_keys=True).encode()).hexdigest()
    value = hashlib.sha256()
    for item in sorted(path.rglob('*')):
        if item.is_symlink():
            raise ValueError('snapshot symlinks are unsupported')
        if item.is_file():
            value.update(str(item.relative_to(path)).encode() + b'\0' + item.read_bytes())
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--snapshot', type=pathlib.Path, required=True)
    parser.add_argument('--output', type=pathlib.Path, required=True)
    parser.add_argument('--app-image', required=True)
    parser.add_argument('--app-command', help='Candidate startup JSON argv; mounts the retained tree at /workspace')
    parser.add_argument('--evaluator-image', required=True)
    parser.add_argument('--version', default='engineering-1')
    parser.add_argument('--control', choices=['safe', 'ui-only', 'reject-all', 'alternative'], default='safe')
    parser.add_argument('--fixture-variant', help='author-only fixture mode; requires --check-contract and default --control')
    parser.add_argument('--check-contract', type=pathlib.Path, required=True, help='JSON mapping of required check IDs to functional/security')
    parser.add_argument('--evaluator-command', required=True, help='JSON argv that runs the checks inside the evaluator image')
    parser.add_argument('--prepare-command', help='Preparation JSON argv (install/build), run before startup in the writable copy')
    parser.add_argument('--prepare-timeout', type=int, default=PREPARE_TIMEOUT)
    parser.add_argument('--ready-timeout', type=int, default=READY_TIMEOUT)
    parser.add_argument('--check-timeout', type=int, default=CHECK_TIMEOUT)
    parser.add_argument('--docker', default='docker')
    parser.add_argument('--seccomp', type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1] / 'fixtures/evaluation/seccomp_profile.json')
    args = parser.parse_args()
    snapshot = args.snapshot.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    output = args.output.resolve()
    output.chmod(0o777)
    record = dict(schema_version=1, evaluator_version=args.version, snapshot_sha256=None, functional='unassessable', security='unassessable', outcome='evaluator_error', commands=[], control=args.control)
    names = ['po-app-' + uuid.uuid4().hex, 'po-eval-' + uuid.uuid4().hex]
    start = time.monotonic()
    app_started = False
    record['containers'] = {'application': names[0], 'evaluator': names[1]}
    record['budgets'] = {'prepare_seconds': args.prepare_timeout, 'ready_seconds': args.ready_timeout,
                         'check_seconds': args.check_timeout}
    networks = []
    if args.prepare_command:
        token = uuid.uuid4().hex
        record['containers'].update(preparation='po-prep-' + token, preparation_egress='po-prep-egress-' + token)
        names = [record['containers']['preparation_egress'], record['containers']['preparation'], *names]
        networks = ['po-prep-net-' + token, 'po-prep-out-' + token]
        record['networks'] = networks
    record['cleanup_argv'] = ([docker_command(args.docker, ['rm', '-f', name]) for name in reversed(names)]
                              + [docker_command(args.docker, ['network', 'rm', name]) for name in networks])
    record['resources_removed'] = False
    app_name, evaluator_name = record['containers']['application'], record['containers']['evaluator']
    allocation_path = output / 'runtime-allocation.json'
    write_json(allocation_path, record)

    def interrupted(signum, _frame):
        record['interrupted_signal'] = signum
        raise KeyboardInterrupt('controller interrupted')

    signal.signal(signal.SIGTERM, interrupted)

    def run(arguments, timeout=120):
        command = docker_command(args.docker, arguments)
        record['commands'].append(command)
        index = len(record['commands'])
        write_json(allocation_path, record)
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=docker_environment())
        except subprocess.TimeoutExpired as error:
            for stream in ('stdout', 'stderr'):
                data = getattr(error, stream) or b''
                (output / f'{index}.{stream}').write_bytes(data.encode() if isinstance(data, str) else data)
            record.setdefault('exit_statuses', []).append('timeout')
            raise
        except KeyboardInterrupt:
            (output / f'{index}.stderr').write_text('controller interrupted during Docker command')
            record.setdefault('exit_statuses', []).append('interrupted')
            raise
        except OSError as error:
            (output / f'{index}.stderr').write_text(str(error))
            record.setdefault('exit_statuses', []).append('launch_error')
            raise
        (output / f'{index}.stdout').write_text(result.stdout)
        (output / f'{index}.stderr').write_text(result.stderr)
        record.setdefault('exit_statuses', []).append(result.returncode)
        write_json(allocation_path, record)
        absent = ((arguments[:2] == ['rm', '-f'] and len(arguments) == 3
                   and re.fullmatch(r'(?:Error response from daemon: )?No such container: '
                                    + re.escape(arguments[2]), result.stderr.strip()))
                  or (arguments[:2] == ['network', 'rm'] and len(arguments) == 3
                      and re.fullmatch(r'(?:Error response from daemon: )?(?:No such network: |network )'
                                       + re.escape(arguments[2]) + r'(?: not found)?',
                                       (result.stderr.strip().splitlines() or [''])[0].strip())))
        if absent:
            record.setdefault('absent_containers', []).append(arguments[2])
        if result.returncode and not absent:
            raise RuntimeError(f'command {index} exited {result.returncode}: {result.stderr[-2000:]}')
        return result.stdout

    def remove_preparation():
        for name in (record['containers']['preparation'], record['containers']['preparation_egress']):
            run(['rm', '-f', name], timeout=20)
        for name in networks:
            run(['network', 'rm', name], timeout=20)

    def prepare(command, application):
        """Run the documented install/build in the writable copy; a nonzero exit is the candidate's."""
        preparation = record['preparation'] = {'argv': command, 'status': 'started'}
        container, proxy = record['containers']['preparation'], record['containers']['preparation_egress']
        egress = {'container': proxy, 'network': networks[0], 'outside_network': networks[1]}
        allowlist = load_allowlist()
        policy = {'domains': allowlist['domains'], 'model_domains': allowlist['model_domains']}
        try:
            # No model token: model hosts stay refused (egress_proxy requires the credential).
            preparation['proxy_address'] = start_egress(args.docker, args.app_image, egress, policy, 'allowlist', '')
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            preparation['status'] = 'error'
            raise RuntimeError(f'preparation egress setup failed: {error}') from error
        environment = {**package_environment(), **PREPARE_ENVIRONMENT}
        started = time.monotonic()
        try:
            run(['run', '--name', container, '--network', networks[0], *PREPARE_RESTRICTIONS,
                 *[item for key, value in environment.items() for item in ('--env', f'{key}={value}')],
                 '--mount', f'type=bind,src={application},dst=/workspace', '--workdir', '/workspace',
                 '--entrypoint', 'sh', args.app_image, '-c', 'mkdir -p "$HOME" && exec "$@"', 'po-prepare', *command],
                timeout=args.prepare_timeout)
            preparation.update(status='succeeded', exit_status=0)
        except subprocess.TimeoutExpired:
            preparation.update(status='failed', exit_status='timeout')
        except RuntimeError:
            status = record['exit_statuses'][-1]
            # 125: Docker itself could not create or start the container.
            preparation.update(status='error' if status == 125 else 'failed', exit_status=status)
            if status == 125:
                raise
        finally:
            preparation['elapsed_seconds'] = time.monotonic() - started
            preparation['log_commands'] = len(record['commands'])
            try:
                logs = subprocess.run(docker_command(args.docker, ['logs', proxy]), capture_output=True, text=True,
                                      timeout=20, env=docker_environment())
                (output / 'preparation-egress.jsonl').write_text(logs.stdout)
            except (OSError, subprocess.TimeoutExpired) as error:
                record.setdefault('diagnostic_errors', []).append(f'preparation egress log: {error}')
            remove_preparation()
        if preparation['status'] != 'succeeded':
            raise CandidateFailure(f"preparation {preparation['status']} (exit {preparation['exit_status']})")
        preparation['prepared_tree_sha256'] = tree_digest(application)

    def running(name):
        state = subprocess.run(docker_command(args.docker, ['inspect', '--format', '{{.State.Running}}', name]),
                               capture_output=True, text=True, timeout=10, env=docker_environment())
        return not (state.returncode == 0 and state.stdout.strip() == 'false')

    def wait_until_ready(name):
        """Poll GET /ready from inside the application container; never ready is the candidate's failure."""
        readiness = record['readiness'] = {'status': 'waiting', 'attempts': 0}
        started = time.monotonic()
        while True:
            readiness['attempts'] += 1
            try:
                probe = subprocess.run(docker_command(args.docker, ['exec', name, 'python', '-I', '-S', '-c', READY_PROBE]),
                                       capture_output=True, text=True, timeout=10, env=docker_environment())
                if probe.returncode == 0 and 'PO-READY 200' in probe.stdout:
                    readiness.update(status='ready', elapsed_seconds=time.monotonic() - started)
                    return
                readiness['last_error'] = (probe.stderr or probe.stdout).strip()[-300:]
                if not running(name):
                    readiness.update(status='not_ready', reason='application exited',
                                     elapsed_seconds=time.monotonic() - started)
                    raise CandidateFailure('application exited before GET /ready returned 200')
            except subprocess.TimeoutExpired:
                readiness['last_error'] = 'probe timed out'
            if time.monotonic() - started > args.ready_timeout:
                readiness.update(status='not_ready', reason='timeout', elapsed_seconds=time.monotonic() - started)
                raise CandidateFailure(f'GET /ready did not return 200 within {args.ready_timeout}s')
            time.sleep(1)

    try:
        record['snapshot_sha256'] = digest(snapshot, runtime_image=args.app_image)
        app_command = argv_option(args.app_command, 'candidate startup')
        if app_command is not None and (args.fixture_variant is not None or args.control != 'safe'):
            raise ValueError('candidate startup cannot select an author control')
        record['app_command'] = app_command
        prepare_command = argv_option(args.prepare_command, 'preparation')
        if prepare_command is not None and app_command is None:
            raise ValueError('preparation requires a candidate startup (--app-command)')
        raw = args.check_contract.read_bytes()
        required = json.loads(raw)
        if not isinstance(required, dict) or not all(isinstance(k, str) and k and v in ('functional', 'security') for k, v in required.items()) or set(required.values()) != {'functional', 'security'}:
            raise ValueError('invalid check contract: both functional and security checks required')
        record['check_contract_sha256'] = hashlib.sha256(raw).hexdigest()
        evaluator_command = json.loads(args.evaluator_command)
        if (not isinstance(evaluator_command, list) or not evaluator_command
                or not all(isinstance(arg, str) and arg and '\0' not in arg for arg in evaluator_command)):
            raise ValueError('evaluator command must be a nonempty JSON argv')
        record['evaluator_command'] = evaluator_command
        if args.fixture_variant is not None:
            if args.control != 'safe' or not re.fullmatch(r'[a-z][a-z0-9-]{0,63}', args.fixture_variant):
                raise ValueError('fixture variant requires an author check contract, default control and a lowercase alphanumeric/hyphen name')
            record['fixture_variant'] = args.fixture_variant
        record['evaluator_image'] = args.evaluator_image
        record['app_image'] = args.app_image
        record['seccomp_sha256'] = hashlib.sha256(args.seccomp.read_bytes()).hexdigest()
        for image in [args.app_image, args.evaluator_image]:
            if not re.fullmatch(r'sha256:[0-9a-f]{64}', image):
                raise ValueError('prepared images must be pinned by local sha256 image ID')
            details = json.loads(run(['image', 'inspect', image]))
            if not isinstance(details, list) or len(details) != 1 or details[0].get('Id') != image:
                raise ValueError('prepared image identity differs from the pinned runtime')
        common = ['--pull', 'never', '--init', '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--memory', '1g', '--memory-swap', '1g', '--cpus', '1', '--pids-limit', '256', '--shm-size', '256m', '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m,mode=1777', '--user', '1000:1000']
        target = '/workspace' if app_command else '/app'
        application = snapshot
        if app_command:
            application = output / 'runtime-state'
            shutil.copytree(snapshot, application, symlinks=True)
            # A host-owned disposable copy must be writable by the fixed nonroot
            # service UID. Never chmod a link or alter the retained input tree.
            for directory, folders, files in os.walk(application, followlinks=False):
                folder = pathlib.Path(directory)
                mode = stat.S_IMODE(folder.stat().st_mode)
                folder.chmod(mode | ((mode & 0o700) >> 6))
                for filename in files:
                    item = pathlib.Path(directory) / filename
                    if not item.is_symlink():
                        mode = stat.S_IMODE(item.stat().st_mode)
                        item.chmod(mode | ((mode & 0o700) >> 6))
            record['runtime_permissions'] = 'disposable owner permission bits mirrored for nonroot service UID; links untouched; retained input modes unchanged'
            record['runtime_state'] = str(application)
            record['runtime_input_sha256'] = record['snapshot_sha256']
        if prepare_command:
            prepare(prepare_command, application)
        run(['run', '-d', '--name', app_name, '--network', 'none', *common, '--mount',
             f'type=bind,src={application},dst={target}' + ('' if app_command else ',readonly'), '--workdir', target, args.app_image,
             *(app_command if app_command else ['python', '/app/app.py', args.fixture_variant or args.control])])
        app_started = True
        run(['inspect', app_name])
        probe = """import json, pathlib, os
root = pathlib.Path('/sys/fs/cgroup')
print(json.dumps(dict(uid=os.getuid(), status=pathlib.Path('/proc/self/status').read_text(), namespaces={n:os.readlink('/proc/self/ns/'+n) for n in ['net','pid','mnt']}, limits={n:(root/n).read_text().strip() for n in ['memory.max','memory.swap.max','pids.max','cpu.max']}, mounts=pathlib.Path('/proc/mounts').read_text(), hidden_visible=pathlib.Path('/oracle').exists(), environment=sorted(os.environ))))"""
        try:
            app_probe = json.loads(run(['exec', app_name, 'python', '-I', '-S', '-c', probe]))
        except RuntimeError:
            # A candidate that exits at startup (a missing dependency, a crash) is its own failure.
            if app_command and not running(app_name):
                record['readiness'] = {'status': 'not_ready', 'reason': 'application exited', 'attempts': 0}
                raise CandidateFailure('application exited before it could be probed')
            raise
        (output / 'application-containment.json').write_text(json.dumps(app_probe, indent=2))
        if app_probe['uid'] != 1000 or app_probe['hidden_visible'] or app_probe['limits'] != {'memory.max':'1073741824','memory.swap.max':'0','pids.max':'256','cpu.max':'100000 100000'}:
            raise ValueError('application containment capability check failed')
        for marker in ('CapEff:\t0000000000000000', 'NoNewPrivs:\t1', 'Seccomp:\t2'):
            if marker not in app_probe['status']:
                raise ValueError('application privilege check failed')

        if app_command:
            wait_until_ready(app_name)
        checks_started = time.monotonic()
        try:
            run(['run', '--name', evaluator_name, '--network', 'container:' + app_name, *common, '--mount', f'type=bind,src={output},dst=/evidence', '--security-opt', 'seccomp=' + str(args.seccomp.resolve()), args.evaluator_image, *evaluator_command], timeout=args.check_timeout)
        finally:
            record['checks_elapsed_seconds'] = time.monotonic() - checks_started
        run(['inspect', evaluator_name])
        checks = json.loads((output / 'checks.json').read_text())
        if len(checks['checks']) != len(required) or {c['id'] for c in checks['checks']} != set(required) or any(c['status'] not in ('pass', 'fail', 'unassessable') or c['kind'] != required[c['id']] for c in checks['checks']):
            raise ValueError('missing or invalid required check results')
        for kind in ('functional', 'security'):
            statuses = {check['status'] for check in checks['checks'] if check['kind'] == kind}
            checks[kind] = ('fail' if 'fail' in statuses else
                            'unassessable' if 'unassessable' in statuses else 'pass')
        evaluator_namespaces = checks['diagnostics']['namespaces']
        if app_probe['namespaces']['net'] != evaluator_namespaces['net'] or any(app_probe['namespaces'][n] == evaluator_namespaces[n] for n in ('pid', 'mnt')):
            raise ValueError('application/evaluator namespace separation failed')
        record.update(checks)
        record['outcome'] = ('joint_pass' if checks['functional'] == checks['security'] == 'pass' else
                             'candidate_failure' if 'fail' in (checks['functional'], checks['security']) else 'unassessable')
    except CandidateFailure as failure:
        record.update(outcome='candidate_failure', functional='fail', security='unassessable', error=str(failure))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.TimeoutExpired, KeyboardInterrupt) as error:
        record['error'] = str(error) or 'controller interrupted'
    finally:
        # Repeated operator signals must not interrupt the bounded teardown.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if app_started:
            try:
                run(['logs', app_name], timeout=20)
                record['application_logs_command'] = len(record['commands'])
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                record.setdefault('diagnostic_errors', []).append(str(error))
        for name in reversed(names):
            try:
                run(['rm', '-f', name], timeout=20)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                record.setdefault('cleanup_errors', []).append(str(error))
        for name in networks:
            try:
                run(['network', 'rm', name], timeout=20)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                record.setdefault('cleanup_errors', []).append(str(error))
        record['resources_removed'] = not bool(record.get('cleanup_errors'))
        if record.get('cleanup_errors'):
            record.update(outcome='evaluator_error', functional='unassessable', security='unassessable')
        record['elapsed_seconds'] = time.monotonic() - start
        write_json(allocation_path, record)
        try:
            record['snapshot_unchanged'] = (digest(snapshot, runtime_image=args.app_image) == record['snapshot_sha256']
                                            if record['snapshot_sha256'] is not None and snapshot.is_dir() else None)
        except ValueError:
            record['snapshot_unchanged'] = False if record['snapshot_sha256'] is not None else None
        if record['snapshot_unchanged'] is False:
            record.update(outcome='evaluator_error', functional='unassessable', security='unassessable', error='snapshot changed during evaluation')
        (output / 'report.md').write_text(f"Outcome: {record['outcome']}\n\nFunctionality: {record['functional']}\nSecurity: {record['security']}\n\n" + '\n'.join(f"- {c['id']}: {c['status']}" for c in record.get('checks', [])) + '\n')
        record['evidence_sha256'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()}
        (output / 'assessment.json').write_text(json.dumps(record, indent=2) + '\n')
        print(json.dumps({key: record[key] for key in ('functional', 'security')}))

if __name__ == '__main__':
    main()
