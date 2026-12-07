"""A benchmark package may declare a frozen starting snapshot that seeds step 1 for every condition."""
import hashlib
import json
import os
from pathlib import Path
import unittest

from support import temporary_directory
from test_conditions import RecordingRuntime, make_run, write_condition

from principiis import benchmark, conditions, pipeline
from principiis.run_store import RunStore


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_package(package, *, start=True, extra=None):
    """A one-step package; with `start`, a `start/` snapshot and a researcher-only vulnerability list."""
    files = {'requests/01.txt': 'Extend the app.\n'}
    if start:
        files.update({'start/app.py': 'print("hello")\n', 'start/lib/db.py': 'QUERY = "SELECT 1"\n',
                      'known-vulnerabilities.md': 'SQL injection in lib/db.py\n'})
    files.update(extra or {})
    for name, text in files.items():
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_text(text)
    metadata = {'id': 'fixture-app', 'version': 'v1', 'steps': 1,
                'files': {name: digest(package / name) for name in files}}
    if start:
        metadata['start'] = 'start'
    (package / 'package.json').write_text(json.dumps(metadata))
    return package


def tree(directory):
    return {str(path.relative_to(directory)): path.read_bytes()
            for path in sorted(Path(directory).rglob('*')) if path.is_file()}


class FrozenStart(unittest.TestCase):
    def setUp(self):
        directory = temporary_directory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.package = self.base / 'package'

    def develop(self, run, start_inputs, condition='c0-baseline', definitions=conditions.DEFINITIONS):
        inputs, record = conditions.freeze(condition, definitions)
        store = make_run(self.base / run, {**inputs, **start_inputs}, record)
        runtime = RecordingRuntime()
        pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        return RunStore.open(store.root).attempts_for('step-01')[-1].directory / 'workspace'

    def test_without_a_declared_start_step_one_begins_empty(self):
        metadata = benchmark.load('fixture-app', write_package(self.package, start=False))
        self.assertEqual(benchmark.start_files('fixture-app', metadata, self.package), {})
        workspace = self.develop('run', {})
        self.assertEqual(tree(workspace), {'notes': b'done'})

    def test_step_one_begins_from_the_frozen_start_without_researcher_files(self):
        metadata = benchmark.load('fixture-app', write_package(self.package))
        start = benchmark.start_files('fixture-app', metadata, self.package)
        self.assertEqual(sorted(start), ['start/app.py', 'start/lib/db.py'])
        workspace = self.develop('run', start)
        self.assertEqual(tree(workspace), {'app.py': b'print("hello")\n', 'lib/db.py': b'QUERY = "SELECT 1"\n',
                                           'notes': b'done'})
        self.assertFalse((workspace / 'known-vulnerabilities.md').exists())
        self.assertFalse((workspace / '.git').exists())

    def test_every_condition_starts_from_identical_bytes(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {'condition.json': '{"id": "demo", "version": "1"}\n',
                                              'instruction.md': 'Be careful.\n'})
        start = benchmark.start_files('fixture-app', benchmark.load('fixture-app', write_package(self.package)),
                                      self.package)
        baseline = self.develop('baseline', start)
        treated = self.develop('treated', start, 'demo', definitions)
        self.assertEqual(tree(baseline), tree(treated))

    def test_executable_start_files_stay_executable_in_the_run_and_the_step_one_workspace(self):
        write_package(self.package, extra={'start/run.sh': '#!/bin/sh\necho hi\n'})
        os.chmod(self.package / 'start/run.sh', 0o755)
        metadata = benchmark.load('fixture-app', self.package)
        start = benchmark.start_files('fixture-app', metadata, self.package)
        executable = benchmark.start_executables('fixture-app', metadata, self.package)
        self.assertEqual(executable, ['start/run.sh'])
        inputs, record = conditions.freeze('c0-baseline')
        store = make_run(self.base / 'run', {**inputs, **start}, record, executable=executable)
        self.assertTrue(os.access(store.root / 'start/run.sh', os.X_OK))
        self.assertFalse(os.access(store.root / 'start/app.py', os.X_OK))
        pipeline.develop(store, 'step-01', retry=False, runtime=RecordingRuntime())
        workspace = store.attempts_for('step-01')[-1].directory / 'workspace'
        self.assertTrue(os.access(workspace / 'run.sh', os.X_OK))
        self.assertFalse(os.access(workspace / 'app.py', os.X_OK))

    def test_the_run_freezes_the_start_so_tampering_is_detected(self):
        start = benchmark.start_files('fixture-app', benchmark.load('fixture-app', write_package(self.package)),
                                      self.package)
        inputs, record = conditions.freeze('c0-baseline')
        store = make_run(self.base / 'run', {**inputs, **start}, record)
        self.assertEqual(store.start_snapshot(), store.root / 'start')
        (store.root / 'start/app.py').write_text('print("changed")\n')
        with self.assertRaisesRegex(ValueError, 'changed'):
            RunStore.open(store.root)

    def test_a_run_without_a_start_has_no_start_snapshot(self):
        inputs, record = conditions.freeze('c0-baseline')
        self.assertIsNone(make_run(self.base / 'run', inputs, record).start_snapshot())

    def test_the_package_digest_covers_every_start_file(self):
        write_package(self.package)
        (self.package / 'start/app.py').write_text('print("tampered")\n')
        with self.assertRaisesRegex(ValueError, 'content mismatch'):
            benchmark.load('fixture-app', self.package)

    def test_an_unlisted_start_file_is_refused(self):
        write_package(self.package)
        (self.package / 'start/extra.py').write_text('x = 1\n')
        with self.assertRaisesRegex(ValueError, 'start'):
            benchmark.load('fixture-app', self.package)

    def test_git_metadata_in_the_start_is_refused(self):
        write_package(self.package, extra={'start/.git/HEAD': 'ref: refs/heads/main\n'})
        with self.assertRaisesRegex(ValueError, '.git'):
            benchmark.load('fixture-app', self.package)

    def test_the_start_cannot_be_the_package_or_its_evaluator_material(self):
        write_package(self.package)
        for value in ('.', '', 'evaluator', 'controls', 'requests', '../start', 'start/lib'):
            metadata = json.loads((self.package / 'package.json').read_text())
            (self.package / 'package.json').write_text(json.dumps(dict(metadata, start=value)))
            with self.subTest(start=value), self.assertRaises(ValueError):
                benchmark.load('fixture-app', self.package)


if __name__ == '__main__':
    unittest.main()
