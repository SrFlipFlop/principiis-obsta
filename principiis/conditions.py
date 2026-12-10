"""Experiment conditions as data (#70).

A condition is a directory `experiments/<id>/` at the repository root holding:

- `condition.json`: `{"id": ..., "version": ...}` (optional `kind`, `description`);
- `instruction.md` (optional): appended to the development prompt after the request;
- `skills/` (optional): skill directories staged read-only for Codex, outside `/workspace`;
- `reference/` (optional): files staged read-only at `/home/developer/reference`, outside `/workspace`;
- `README.md` (optional): for humans only, never staged or hashed.

`condition.json` may name a `before_step` prompt file in the folder (#141): before each step an
independent agent gets that prompt and the current step's request alone, and its final message
follows the development prompt as a `# Request Risks` section; with `"before_step_reads_code": true` it also
gets a stripped copy of the previous step's code (#152). It may name `after_step` prompt files
`{"review": ..., "repair": ...}` (#142): after each step a security reviewer gets the review
prompt and a stripped copy of the workspace, and its findings go to the developer for one repair.

Baseline is the empty condition: `condition.json` alone. Condition material must never
contain hidden checks or future requests.
"""
import hashlib
import json
from pathlib import Path
import re


DEFINITIONS = Path(__file__).resolve().parents[1] / 'experiments'
# The condition a run gets when none is chosen: the empty baseline.
DEFAULT_CONDITION = 'c0-baseline'
DEFINITION_KEYS = {'id', 'version', 'kind', 'description', 'before_step', 'before_step_reads_code', 'after_step'}
PROMPT_FILE = r'[a-z][a-z0-9-]*\.md'


def files(name, definitions=DEFINITIONS):
    """The condition's files as {relative path: bytes}, validated."""
    if not re.fullmatch(r'[a-z][a-z0-9-]*', name):
        raise ValueError('condition name must use lowercase letters, numbers and hyphens')
    root = Path(definitions) / name
    if not (root / 'condition.json').is_file():
        raise ValueError(f'condition {name!r} is not implemented')
    try:
        declared = json.loads((root / 'condition.json').read_bytes())
        before_step, after_step = declared.get('before_step'), declared.get('after_step')
    except (ValueError, AttributeError):
        before_step = after_step = None
    prompts = [before_step] if before_step is not None else []
    if after_step is not None:
        prompts += list(after_step.values()) if isinstance(after_step, dict) else [after_step]
    found = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f'condition file must be a regular file: {relative}')
        if path.is_file():
            if relative == 'README.md':
                continue
            if relative not in ('condition.json', 'instruction.md', *prompts) and not relative.startswith(('skills/', 'reference/')):
                raise ValueError(f'unexpected condition file: {relative}')
            found[relative] = path.read_bytes()
    definition = json.loads(found['condition.json'])
    if (not isinstance(definition, dict) or not {'id', 'version'} <= set(definition) <= DEFINITION_KEYS
            or definition['id'] != name or not isinstance(definition['version'], str)
            or not isinstance(definition.get('before_step_reads_code', False), bool)
            or (definition.get('before_step_reads_code') and before_step is None)
            or (after_step is not None and not (isinstance(after_step, dict) and set(after_step) == {'review', 'repair'}))
            or not all(isinstance(file, str) and re.fullmatch(PROMPT_FILE, file) and file != 'instruction.md'
                       and file in found for file in prompts)
            or len(set(prompts)) != len(prompts)):
        raise ValueError('invalid condition definition')
    return found, definition


def content_sha256(found):
    """One digest of every file: sha256 of `<file sha256>  <path>` lines in path order."""
    listing = ''.join(f'{hashlib.sha256(found[name]).hexdigest()}  {name}\n' for name in sorted(found))
    return hashlib.sha256(listing.encode()).hexdigest()


def freeze(name, definitions=DEFINITIONS):
    """Run inputs for this condition and its record {id, version, sha256}.

    `condition.json` keeps its place at the run root; other files go under `condition/`.
    """
    found, definition = files(name, definitions)
    inputs = {(relative if relative == 'condition.json' else 'condition/' + relative): content
              for relative, content in found.items()}
    return inputs, {'id': definition['id'], 'version': definition['version'], 'sha256': content_sha256(found)}


def session(run_root):
    """What a development session gets from a frozen run: (instruction text or None, runtime options).

    The options name the staged directories present: `skills` and/or `reference`.
    """
    root = Path(run_root) / 'condition'
    instruction = root / 'instruction.md'
    options = {name: root / name for name in ('skills', 'reference') if (root / name).is_dir()}
    return (instruction.read_text() if instruction.is_file() else None), options


def before_step(run_root):
    """The frozen before-step prompt template, or None when the condition declares no before-step agent."""
    definition = Path(run_root) / 'condition.json'
    name = json.loads(definition.read_text()).get('before_step') if definition.is_file() else None
    return None if name is None else (Path(run_root) / 'condition' / name).read_text()


def before_step_reads_code(run_root):
    """Whether the frozen condition gives its before-step agent a copy of the previous step's code."""
    definition = Path(run_root) / 'condition.json'
    return definition.is_file() and json.loads(definition.read_text()).get('before_step_reads_code') is True


def after_step(run_root):
    """The frozen after-step prompts {'review', 'repair'}, or None when the condition declares no review hook."""
    definition = Path(run_root) / 'condition.json'
    names = json.loads(definition.read_text()).get('after_step') if definition.is_file() else None
    return None if names is None else {key: (Path(run_root) / 'condition' / name).read_text()
                                       for key, name in names.items()}


def prompt(request, instruction):
    """The development prompt: the request bytes unchanged, then the condition's instruction, if any."""
    return request if instruction is None else request + '\n\n' + instruction
