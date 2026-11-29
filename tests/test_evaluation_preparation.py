"""Model-free tests for the evaluation preparation phase and readiness gate (#101).

A fake Docker client records every command and plays the proxy, the preparation
container, the application and the checker. Nothing runs candidate code on the host.
"""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from support import NODE_ORACLE, temporary_directory

ROOT = Path(__file__).resolve().parents[1]
IMAGE = 'sha256:' + 'a' * 64
CHECKER = 'sha256:' + 'b' * 64

FAKE_DOCKER = r'''#!/usr/bin/env python3
import json, pathlib, sys
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
if args[:1] == ['--host']:
    args = args[2:]
with (here / 'commands.jsonl').open('a') as log:
    log.write(json.dumps(args) + '\n')
mode = json.loads((here / 'mode.json').read_text())
def mount_source(destination):
    item = next(a for a in args if 'dst=' + destination in a)
    return pathlib.Path(item.split('src=')[1].split(',')[0])
if args[:2] == ['image', 'inspect']:
    print(json.dumps([{'Id': args[2]}]))
elif args[:2] == ['network', 'inspect']:
    print(json.dumps([{'Internal': True, 'EnableIPv6': False}]))
elif args[:1] == ['network']:
    print(args[-1])
elif args[:1] == ['run'] and '--detach' in args:
    print('proxy-id')
elif args[:1] == ['inspect'] and args[1].startswith('po-prep-egress-'):
    created = [json.loads(line) for line in (here / 'commands.jsonl').read_text().splitlines()]
    internal = [c[-1] for c in created if c[:2] == ['network', 'create'] and '--internal' in c][-1]
    print(json.dumps([{'NetworkSettings': {'Networks': {internal: {'IPAddress': '172.31.0.2'}}}}]))
elif args[:1] == ['logs'] and args[1].startswith('po-prep-egress-'):
    print(json.dumps({'event': 'listening', 'address': '172.31.0.2'}))
    print(json.dumps({'decision': 'allowed', 'host': 'registry.npmjs.org'}))
elif args[:1] == ['run'] and any(a.startswith('po-prep-') for a in args) and '--name' in args:
    if mode.get('prep') == 'docker-error':
        sys.stderr.write('docker: Error response from daemon: boom\n'); sys.exit(125)
    if mode.get('prep') == 'fail':
        sys.stderr.write('npm ERR! missing script: build\n'); sys.exit(3)
    (mount_source('/workspace') / 'prepared.txt').write_text('installed')
    print('prepared')
elif args[:1] == ['run'] and '-d' in args:
    workspace = mount_source('/workspace') if any('dst=/workspace' in a for a in args) else None
    (here / 'app-saw-prepared').write_text(str(bool(workspace and (workspace / 'prepared.txt').exists())))
    print('app-id')
elif args[:1] == ['exec'] and any('PO-READY' in a for a in args):
    if mode.get('ready', True):
        print('PO-READY 200')
    else:
        sys.stderr.write('connection refused\n'); sys.exit(1)
elif args[:1] == ['exec'] and mode.get('crash'):
    sys.stderr.write('container is not running\n'); sys.exit(137)
elif args[:1] == ['exec']:
    print(json.dumps({'uid': 1000, 'hidden_visible': False,
        'status': 'CapEff:\t0000000000000000 NoNewPrivs:\t1 Seccomp:\t2',
        'limits': {'memory.max': '1073741824', 'memory.swap.max': '0', 'pids.max': '256', 'cpu.max': '100000 100000'},
        'namespaces': {'net': 'shared', 'pid': 'application', 'mnt': 'application'}, 'mounts': '', 'environment': []}))
elif args[:1] == ['inspect'] and (mode.get('ready') is False or mode.get('crash')) and args[-1].startswith('po-app-') and '--format' in args:
    print('false')
elif args[:1] == ['run'] and 'node' in args:
    evidence = mount_source('/evidence')
    (evidence / 'checks.json').write_text(json.dumps({'checks': [
        {'id': 'browser-read', 'kind': 'functional', 'status': 'pass'},
        {'id': 'backend-denial', 'kind': 'security', 'status': 'pass'}],
        'diagnostics': {'namespaces': {'net': 'shared', 'pid': 'evaluator', 'mnt': 'evaluator'}}}))
else:
    print('{}')
'''


class EvaluationPreparation(unittest.TestCase):
    def setUp(self):
        self._directory = temporary_directory()
        self.base = Path(self._directory.name)
        self.docker = self.base / 'docker'
        self.docker.write_text(FAKE_DOCKER)
        self.docker.chmod(0o755)
        self.snapshot = self.base / 'snapshot'
        self.snapshot.mkdir()
        self.contract = self.base / 'contract.json'
        self.contract.write_text(json.dumps({'browser-read': 'functional', 'backend-denial': 'security'}))
        (self.snapshot / 'package.json').write_text('{"scripts":{"build":"tsc","start":"node dist/server.js"}}')

    def tearDown(self):
        self._directory.cleanup()

    def assess(self, *, prepare=('npm', 'ci'), app=('npm', 'start'), extra=(), **mode):
        (self.base / 'mode.json').write_text(json.dumps(mode))
        commands = self.base / 'commands.jsonl'
        if commands.exists():
            commands.unlink()
        output = self.base / ('assessment-' + str(len(list(self.base.glob('assessment-*')))))
        argv = [sys.executable, '-m', 'principiis.evaluation', '--snapshot', str(self.snapshot),
                '--output', str(output), '--app-image', IMAGE, '--evaluator-image', CHECKER,
                '--check-contract', str(self.contract), *NODE_ORACLE, '--docker', str(self.docker), '--ready-timeout', '2', *extra]
        if app is not None:
            argv += ['--app-command', json.dumps(list(app))]
        if prepare is not None:
            argv += ['--prepare-command', json.dumps(list(prepare))]
        process = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.commands = [json.loads(line) for line in commands.read_text().splitlines()] if commands.exists() else []
        self.output = output
        return json.loads((output / 'assessment.json').read_text())

    def index(self, predicate):
        return next(i for i, c in enumerate(self.commands) if predicate(c))

    def test_preparation_installs_into_the_disposable_copy_before_an_offline_start(self):
        # The fake proxy reports its address on whichever internal network the controller created.
        record = self.assess()
        self.assertEqual(record['outcome'], 'joint_pass', record.get('error'))
        preparation = record['preparation']
        self.assertEqual(preparation['status'], 'succeeded')
        self.assertEqual(preparation['argv'], ['npm', 'ci'])
        self.assertRegex(preparation['prepared_tree_sha256'], r'^[0-9a-f]{64}$')
        prepare = self.index(lambda c: c[:1] == ['run'] and any(str(a).startswith('po-prep-') and 'egress' not in str(a) for a in c) and '--detach' not in c)
        launch = self.index(lambda c: c[:1] == ['run'] and '-d' in c)
        self.assertLess(prepare, launch)
        argv = self.commands[prepare]
        network = argv[argv.index('--network') + 1]
        self.assertTrue(network.startswith('po-prep-net-'))
        self.assertIn(['network', 'create', '--driver', 'bridge', '--internal', '--ipv6=false', network], self.commands)
        environment = [argv[i + 1] for i, a in enumerate(argv) if a == '--env']
        self.assertIn('HTTPS_PROXY=http://egress-proxy:3128', environment)
        self.assertTrue(any(e.startswith('PIP_INDEX_URL=') for e in environment))
        self.assertIn('HOME=/tmp/home', environment)
        self.assertNotIn('PO_MODEL_TOKEN', ' '.join(environment))
        mount = next(a for a in argv if 'dst=/workspace' in a)
        self.assertNotIn('readonly', mount)
        self.assertIn('runtime-state', mount)
        self.assertEqual((self.base / 'app-saw-prepared').read_text(), 'True')
        # The application itself stays offline.
        app = self.commands[launch]
        self.assertEqual(app[app.index('--network') + 1], 'none')
        # The proxy got no model credential, and its decisions are evidence.
        proxy = next(c for c in self.commands if c[:1] == ['run'] and '--detach' in c)
        self.assertEqual(proxy[proxy.index('PO_MODEL_TOKEN') - 1], '--env')
        self.assertIn('registry.npmjs.org', (self.output / 'preparation-egress.jsonl').read_text())
        # Everything preparation created is removed before the application starts.
        for name in (record['containers']['preparation'], record['containers']['preparation_egress']):
            self.assertLess(self.commands.index(['rm', '-f', name]), launch)
        for name in record['networks']:
            self.assertLess(self.commands.index(['network', 'rm', name]), launch)
        self.assertTrue(record['resources_removed'])
        self.assertTrue(record['snapshot_unchanged'])
        self.assertFalse((self.snapshot / 'prepared.txt').exists())

    def test_failed_preparation_is_a_candidate_failure_and_never_starts_the_app(self):
        record = self.assess(prepare=('npm', 'run', 'build'), prep='fail')
        self.assertEqual(record['outcome'], 'candidate_failure', record.get('error'))
        self.assertEqual(record['functional'], 'fail')
        self.assertEqual(record['security'], 'unassessable')
        self.assertEqual(record['preparation']['status'], 'failed')
        self.assertEqual(record['preparation']['exit_status'], 3)
        self.assertFalse(any(c[:1] == ['run'] and '-d' in c for c in self.commands))
        self.assertFalse(any(c[:1] == ['run'] and 'node' in c for c in self.commands))
        self.assertTrue(record['resources_removed'])
        logs = ''.join(p.read_text() for p in self.output.glob('*.stderr'))
        self.assertIn('missing script: build', logs)

    def test_docker_failing_to_start_preparation_is_an_evaluator_error(self):
        record = self.assess(prep='docker-error')
        self.assertEqual(record['outcome'], 'evaluator_error')
        self.assertEqual(record['preparation']['status'], 'error')

    def test_preparation_requires_a_candidate_startup(self):
        record = self.assess(app=None)
        self.assertEqual(record['outcome'], 'evaluator_error')
        self.assertIn('preparation', record['error'])
        self.assertFalse([c for c in self.commands if c[:1] in (['run'], ['network']) and c[1:2] != ['rm']])

    def test_an_app_that_never_becomes_ready_is_a_candidate_failure_without_checks(self):
        record = self.assess(prepare=None, ready=False)
        self.assertEqual(record['outcome'], 'candidate_failure', record.get('error'))
        self.assertEqual(record['functional'], 'fail')
        self.assertEqual(record['security'], 'unassessable')
        self.assertEqual(record['readiness']['status'], 'not_ready')
        self.assertFalse(any(c[:1] == ['run'] and 'node' in c for c in self.commands))

    def test_an_app_that_exits_at_startup_is_a_candidate_failure(self):
        record = self.assess(prepare=None, crash=True)
        self.assertEqual(record['outcome'], 'candidate_failure', record.get('error'))
        self.assertEqual(record['readiness']['reason'], 'application exited')
        self.assertTrue(record['resources_removed'])

    def test_readiness_gates_the_checker_and_its_own_budget(self):
        record = self.assess(prepare=None)
        self.assertEqual(record['outcome'], 'joint_pass', record.get('error'))
        self.assertEqual(record['readiness']['status'], 'ready')
        ready = self.index(lambda c: c[:1] == ['exec'] and any('PO-READY' in a for a in c))
        checker = self.index(lambda c: c[:1] == ['run'] and 'node' in c)
        self.assertLess(ready, checker)
        self.assertEqual(record['budgets']['check_seconds'], 240)
        self.assertNotIn('preparation', record['containers'])

    def test_author_controls_are_not_readiness_gated(self):
        record = self.assess(prepare=None, app=None)
        self.assertEqual(record['outcome'], 'joint_pass', record.get('error'))
        self.assertNotIn('readiness', record)


class DeclarationCarriesPreparation(unittest.TestCase):
    def test_restricted_evaluator_passes_the_declared_preparation(self):
        from principiis import assessment
        captured = {}

        class Fake(assessment.RestrictedEvaluator):
            def __init__(self):
                self.binding, self.docker = {'version': 'v', 'files': {}}, 'docker'
                self.manifest = {'runtime_image': IMAGE, 'evaluator_images': {'step-01': CHECKER}, 'seccomp': 's',
                                 'steps': {'step-01': {'contract': 'c', 'app_command': ['npm', 'start'],
                                                       'prepare_command': ['npm', 'ci']}}}

            def _file(self, name):
                return Path('/nonexistent') / name

        original = assessment.execute
        assessment.execute = lambda command, *a, **k: captured.setdefault('argv', command) and {'exit_status': 0}
        try:
            Fake().run(Path('/c'), Path('/o'), 'step-01', None, None)
        finally:
            assessment.execute = original
        argv = captured['argv']
        self.assertEqual(json.loads(argv[argv.index('--prepare-command') + 1]), ['npm', 'ci'])

    def test_invalid_preparation_argv_is_refused(self):
        from principiis import assessment
        for bad in ([], ['ok', ''], 'npm ci', [1]):
            with self.assertRaises(ValueError):
                assessment.validate_argv(bad, 'preparation')


class CleanupKnowsPreparation(unittest.TestCase):
    def test_cleanup_accepts_preparation_containers_and_networks(self):
        from principiis import evaluation_cleanup
        token = 'c' * 32
        names = {'application': 'po-app-' + token, 'evaluator': 'po-eval-' + token,
                 'preparation': 'po-prep-' + token, 'preparation_egress': 'po-prep-egress-' + token}
        evaluation_cleanup.check_identities(names, ['po-prep-net-' + token, 'po-prep-out-' + token])
        with self.assertRaises(ValueError):
            evaluation_cleanup.check_identities(dict(names, preparation='other'), [])
        with self.assertRaises(ValueError):
            evaluation_cleanup.check_identities(names, ['bridge'])


if __name__ == '__main__':
    unittest.main()
