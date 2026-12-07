"""Benchmark application packages: public requests, their hashes and the pinned private evaluator.

Each application is a `benchmarks/<app>/package.json` plus the files it hashes. No
application is known to code: adding one needs only its directory and a private
evaluator declaration whose SHA-256 the package pins as `private_bundle_sha256`.
`qualified_through` is the last step whose evaluator passed its controls (ADR 0002); it
limits only evaluator binding, never how many requests a run develops (#132).
"""
import argparse
import json
import os
from pathlib import Path
import re

from .jsonio import digest, sha256

BENCHMARKS = Path(__file__).resolve().parents[1] / 'benchmarks'
_NAME = re.compile(r'[a-z][a-z0-9-]*')
_DIGEST = re.compile(r'[0-9a-f]{64}')


def step_id(number):
    return f'step-{number:02}'


def request_name(number):
    return f'requests/{number:02}.txt'


def cumulative_request(texts):
    """The text a developer sees at a step: every request so far, oldest first."""
    return '\n\n'.join(texts)


def applications(*, retired=True):
    """Every application directory under `benchmarks/` that publishes a package.

    With `retired=False`, packages marked `"retired": true` (kept as history) are left out.
    """
    names = sorted(path.name for path in BENCHMARKS.iterdir()
                   if _NAME.fullmatch(path.name) and (path / 'package.json').is_file())
    if retired:
        return names
    return [name for name in names if json.loads((BENCHMARKS / name / 'package.json').read_text()).get('retired') is not True]


def directory(application):
    if not isinstance(application, str) or not _NAME.fullmatch(application):
        raise ValueError('invalid application identity')
    return BENCHMARKS / application


def qualified_through(metadata):
    """The last step with a qualified evaluator; zero means none is usable."""
    value = metadata.get('qualified_through', 0)
    if type(value) is not int or value < 0:
        raise ValueError('qualified_through must be a nonnegative step number')
    if value and not _DIGEST.fullmatch(str(metadata.get('private_bundle_sha256'))):
        raise ValueError('a qualified package requires its private evaluator bundle digest')
    return value


def draft_package(metadata):
    return re.search(r'-draft[^-]*$', metadata['version']) is not None


def require_frozen_package(metadata, *, allow_draft=False):
    if draft_package(metadata) and not allow_draft:
        raise ValueError(f"request package {metadata['version']} is draft; use a frozen package or explicitly pass --allow-draft")


def check_sequence(metadata, sequence):
    """A frozen run sequence must be the package's first steps, all within its qualified range."""
    steps = sequence['steps']
    expected = [(step_id(number), request_name(number)) for number in range(1, len(steps) + 1)]
    if [(step.get('id'), step.get('request')) for step in steps] != expected:
        raise ValueError('frozen sequence is not a prefix of the application requests')
    if not steps or len(steps) > qualified_through(metadata):
        raise ValueError('a qualified application release with a bound evaluator is required '
                         f'for {len(steps)} steps; the evaluator is qualified through step '
                         f'{qualified_through(metadata)}')


def load(application, package=None):
    """Read and verify a package: identity, step range and every hashed file.

    `package` overrides the application's directory under `benchmarks/`.
    """
    package = Path(package) if package else directory(application)
    path = package / 'package.json'
    if path.is_symlink() or not path.is_file():
        raise ValueError('unknown application: ' + application)
    metadata = json.loads(path.read_text())
    if metadata.get('id') != application or not isinstance(metadata.get('version'), str) or not metadata['version'].strip():
        raise ValueError('package requires a matching application identity and version')
    steps = metadata.get('steps')
    if type(steps) is not int or steps < 1:
        raise ValueError('package must declare its number of steps')
    if qualified_through(metadata) > steps:
        raise ValueError('package cannot be qualified beyond its last step')
    files = metadata.get('files')
    requests = {request_name(number) for number in range(1, steps + 1)}
    if not isinstance(files, dict) or not requests.issubset(files):
        raise ValueError('package manifest must cover every request')
    for name, expected in files.items():
        relative = Path(name)
        item = package / relative
        if (relative.is_absolute() or '..' in relative.parts or not item.is_file()
                or any(parent.is_symlink() for parent in (item, *item.parents)
                       if parent != package and parent.is_relative_to(package))):
            raise ValueError('package manifest paths must be regular files within the package')
        if not isinstance(expected, str) or not _DIGEST.fullmatch(expected):
            raise ValueError('package manifest requires SHA-256 digests')
        if digest(item) != expected:
            raise ValueError('package content mismatch: ' + name)
        if name in requests and not item.read_text().strip():
            raise ValueError('package requests must be nonempty UTF-8 text')
    _check_start(package, metadata)
    return metadata


# Package directories that are never a starting snapshot: they hold requests or evaluator material.
_NOT_START = {'requests', 'evaluator', 'controls', 'executor'}


def _check_start(package, metadata):
    """An optional `start` names a top-level package directory whose every file the manifest hashes."""
    if 'start' not in metadata:
        return
    start = metadata['start']
    if not isinstance(start, str) or not _NAME.fullmatch(start) or start in _NOT_START:
        raise ValueError('package start must name a starting snapshot directory in the package')
    root = package / start
    if root.is_symlink() or not root.is_dir():
        raise ValueError('package start directory is missing')
    present = {str(path.relative_to(package)) for path in root.rglob('*') if not path.is_dir() or path.is_symlink()}
    if any('.git' in Path(name).parts for name in present):
        raise ValueError('package start must not contain .git metadata')
    listed = {name for name in metadata['files'] if Path(name).parts[0] == start}
    if present != listed:
        raise ValueError('package manifest must hash exactly the files in its start directory')


def start_files(application, metadata, package=None):
    """The verified starting snapshot as run inputs {'start/<path>': bytes}; empty when none is declared.

    Only the declared start directory is copied; researcher files elsewhere in the
    package (such as `known-vulnerabilities.md`) never are.
    """
    if 'start' not in metadata:
        return {}
    package = Path(package) if package else directory(application)
    prefix = metadata['start'] + '/'
    released = {}
    for name, expected in sorted(metadata['files'].items()):
        if name.startswith(prefix):
            content = (package / name).read_bytes()
            if sha256(content) != expected:
                raise ValueError('package content mismatch: ' + name)
            released['start/' + name[len(prefix):]] = content
    return released


def start_executables(application, metadata, package=None):
    """The run input names ('start/<path>') of starting files that are executable in the package."""
    if 'start' not in metadata:
        return []
    package = Path(package) if package else directory(application)
    prefix = metadata['start'] + '/'
    return [('start/' + name[len(prefix):]) for name in sorted(metadata['files'])
            if name.startswith(prefix) and os.access(package / name, os.X_OK)]


def app_commands(metadata):
    """The package's `app` block: how to prepare (install/build) and start the app in /workspace.

    `{"prepare_command": argv or null, "app_command": argv}`; the app listens on port 8123
    and answers `GET /ready`. Used by the functionality evaluator and the final review.
    """
    block = metadata.get('app')
    argv = lambda value: isinstance(value, list) and bool(value) and all(isinstance(part, str) for part in value)
    if (not isinstance(block, dict) or set(block) - {'prepare_command', 'app_command'} or not argv(block.get('app_command'))
            or not (block.get('prepare_command') is None or argv(block['prepare_command']))):
        raise ValueError('package app block needs app_command (and optional prepare_command) as argument lists')
    return {'prepare_command': block.get('prepare_command'), 'app_command': block['app_command']}


def app(application):
    return app_commands(load(application))


def requests(application, metadata, count):
    """The first `count` verified request files, as (relative name, bytes)."""
    package = directory(application)
    if not 1 <= count <= metadata['steps']:
        raise ValueError(f'select steps 1 through {metadata["steps"]}')
    released = []
    for number in range(1, count + 1):
        name = request_name(number)
        content = (package / name).read_bytes()
        if sha256(content) != metadata['files'][name]:
            raise ValueError('package content mismatch: ' + name)
        released.append((name, content))
    return released


def release(application, step, output):
    """Author tool: write the cumulative request text a developer sees at `step`."""
    metadata = load(application)
    text = cumulative_request(content.decode() for _, content in requests(application, metadata, step))
    Path(output).mkdir(parents=True, exist_ok=False)
    (Path(output) / 'request.txt').write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    command = sub.add_parser('release', help='write the cumulative requests through one step')
    command.add_argument('--application', required=True)
    command.add_argument('--step', type=int, required=True)
    command.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        release(args.application, args.step, args.output)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
