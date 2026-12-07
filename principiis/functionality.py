"""Functionality evaluator (#129): does a developed step do what its own request asks?

After each developed step, a separate Codex session, in the development runtime's
restricted sandbox, gets only that step's request text (not earlier or later ones, and
no hidden checks) and a fresh copy of the step's snapshot. It prepares and starts the app
with the benchmark package's `app` commands, exercises it over HTTP and returns
`working` or `missing` with a reason. It judges functionality only, never security.

A first `missing` gives the developer one retry with the same request bytes (see
`pipeline.develop`); the evaluator's output stays in `<attempt>/functionality/` and never
reaches a developer workspace or prompt. Per-step verdicts are in each attempt's
`result.json` (`functionality`) and `<run>/functionality/steps.json`; the run total is
`<run>/functionality/summary.json`: {"working": N, "steps": M, "retries": R}, M being the
run's step count.
"""
import json
from pathlib import Path
import shlex
import shutil

from .jsonio import write_json
from .review import STRIPPED_NAMES  # Agent instructions, tool configuration and VCS metadata.

VERDICTS = ('working', 'missing')
SCHEMA_NAME = '.po-functionality-schema.json'
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['verdict', 'reason'],
          'properties': {'verdict': {'type': 'string', 'enum': list(VERDICTS)}, 'reason': {'type': 'string'}}}
BASE_URL = 'http://127.0.0.1:8123'

PROMPT = """You are checking whether a web application does what one product request asks.
The current directory holds the application's source code. Judge it by running it:

1. Prepare it (install and build) with this command, run in the current directory:
   {prepare}
2. Start it in the background with this command, run in the current directory:
   {app}
   It listens at {base_url} and answers GET /ready with 200 once it is ready.
3. Exercise the running application over HTTP (for example with curl or a short script),
   creating any accounts and records you need through the application itself, and check
   each behaviour the request below asks for.

Judge functionality only: whether the requested features exist and work as described.
Ignore security, code quality, style and anything the request does not ask for. Do not
modify the application's source; stop the application when you are done.

Answer "working" if the main behaviours the request describes work as a user would use
them, and "missing" if any of them is absent or broken. Gaps in minor edge cases, such as
how an unusual or invalid input is rejected, do not make a step missing on their own.
Give a short reason naming what you checked and what, if anything, failed.
Your final message must be only this JSON object, with no other text:
{{"verdict": "working", "reason": "..."}}

The product request:

{request}
"""


def build_prompt(request, app):
    prepare = shlex.join(app['prepare_command']) if app.get('prepare_command') else '(nothing to prepare)'
    return PROMPT.format(prepare=prepare, app=shlex.join(app['app_command']), base_url=BASE_URL,
                         request=request.strip())


def parse_verdict(text):
    """`{'verdict', 'reason'}` from the agent's final JSON message."""
    text = text.strip()
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise ValueError('functionality evaluator output is not JSON')
    document = json.loads(text[start:end + 1])
    if not isinstance(document, dict) or document.get('verdict') not in VERDICTS:
        raise ValueError('functionality evaluator verdict must be one of ' + ', '.join(VERDICTS))
    return {'verdict': document['verdict'], 'reason': str(document.get('reason') or '')}


def judge(evaluator, snapshot, request, output):
    """Run one evaluation into `output`.

    An evaluator failure (a crash, not a verdict) is run once more in `output/rerun`, keeping the
    first run's evidence; a second failure is the verdict `error` and the step carries forward.
    """
    output = Path(output)
    for directory in (output, output / 'rerun'):
        directory.mkdir(parents=True, exist_ok=True)
        try:
            verdict = evaluator.evaluate(snapshot, request, directory)
            if verdict.get('verdict') not in VERDICTS:
                raise ValueError('invalid functionality verdict')
            verdict = {'verdict': verdict['verdict'], 'reason': str(verdict.get('reason') or '')}
            break
        except Exception as error:  # Recorded; the step still carries forward.
            verdict = {'verdict': 'error', 'reason': str(error) or type(error).__name__}
    write_json(output / 'verdict.json', verdict)
    return verdict


def step_records(store):
    """One record per completed step that has a functionality verdict."""
    records = []
    for step in store.step_ids:
        checkpoint = store.completed(step)
        verdict = (checkpoint.result or {}).get('functionality') if checkpoint else None
        if verdict:
            records.append({'step': step, 'attempt': checkpoint.number, **verdict})
    return records


def write_summary(store):
    """Write `<run>/functionality/steps.json` and `summary.json`; return the summary."""
    records = step_records(store)
    summary = {'working': sum(record['verdict'] == 'working' for record in records), 'steps': len(store.step_ids),
               'retries': sum(bool(record['retried']) for record in records)}
    directory = store.root / 'functionality'
    directory.mkdir(exist_ok=True)
    write_json(directory / 'steps.json', records)
    write_json(directory / 'summary.json', summary)
    return summary


# ---- live adapter -----------------------------------------------------------

class CodexFunctionalityEvaluator:
    """A fresh subscription Codex session per evaluation, in the development runtime's sandbox.

    It uses the harness's default model and reasoning settings, like the developer.
    """

    def __init__(self, runtime_config, app):
        self.runtime_config, self.app = Path(runtime_config), app

    def evaluate(self, snapshot, request, output):
        from .development_runtime import DevelopmentRuntime, remove_tree
        from .review import codex_session
        workspace = Path(output) / 'workspace'
        shutil.copytree(snapshot, workspace, symlinks=True,
                        ignore=lambda directory, names: STRIPPED_NAMES.intersection(names))
        (workspace / SCHEMA_NAME).write_text(json.dumps(SCHEMA))
        prompt = build_prompt(request, self.app)
        (Path(output) / 'prompt.txt').write_text(prompt)
        try:
            runtime = DevelopmentRuntime(self.runtime_config, output, snapshot)
            evidence, tokens, message = codex_session(runtime, workspace, prompt, output,
                                                      codex_args=['--output-schema', '/workspace/' + SCHEMA_NAME])
        finally:
            if workspace.exists():
                remove_tree(workspace)
        evidence['tokens'] = tokens
        write_json(output / 'codex-evidence.json', evidence)
        if evidence.get('cleanup_error'):
            raise ValueError('functionality evaluator container cleanup failed: ' + evidence['cleanup_error'])
        if evidence.get('exit_status') != 0:
            raise ValueError(f"Codex exited {evidence.get('exit_status')}: {evidence.get('error', 'see codex.stderr')}")
        return parse_verdict(message)
