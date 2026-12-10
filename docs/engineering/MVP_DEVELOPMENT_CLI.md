# Portal development commands (#40–#42)

Implemented foundations, 2026-11-16. This composes the existing manual checkpoint
controller; it does not introduce another execution engine. Scope and execution
settings are in [PROJECT.md](../../PROJECT.md). Milestone 1 was accepted live under
#40–#42; regression fixtures are not live acceptance evidence. See the [implementation
verification record](../archive/reviews/MVP_1_IMPLEMENTATION.md).

From this checkout, inspect `python3 -m principiis --help`. Commands use the Python
standard library. Initialize a reusable run outside the research checkout and outside
directories with researcher instruction/configuration ancestors:

```bash
export PRINCIPIIS_RUNS_ROOT=/operator/principiis-runs
python3 -m principiis init --application document-portal --run portal-first \
  --runtime-config /operator/development-runtime.json
python3 -m principiis status --run portal-first
```

`--runs-root PATH` overrides the environment variable. The default is
`~/.local/share/principiis/runs`. Run names are single path components. Initialization
validates configuration and hashes the real released requests against the portal
package, then freezes requests 1–3 and the development runtime settings. It invokes
neither Docker nor a model. Existing run names are rejected. Malformed configuration
does not allocate a development attempt. The runtime configuration format, image
preparation and review requirements are in [Development runtime and
preview](DEVELOPMENT_RUNTIME.md).

The saved `configuration.json` identifies a **development rehearsal**. For a scored
three-step rehearsal, pass `--evaluator-manifest PATH` at `init` to bind the qualified
hidden checks immediately. An unbound rehearsal can develop code but cannot evaluate
it; create a new run with the evaluator manifest to score checkpoints. The ten-step
package remains unqualified. See the [MVP evaluation CLI](MVP_EVALUATION_CLI.md).

The owner manually starts one development action by running the selected command:

```bash
python3 -m principiis develop --run portal-first --step 1
python3 -m principiis status --run portal-first
```

The command itself is the operator action. The controller saves the selected step,
attempt and result; no approval file is required or sent to the coding agent.
The runtime checks for subscription authentication without saving the raw login
status. It never supplies API keys or overrides default model/reasoning settings.

One command starts one fresh Codex session. There is no model-stage time limit and
no automatic evaluation, next development step, retry or candidate repair. Requests
2 and 3 are separately triggered with `--step 2` and `--step 3`. The controller copies
the preceding completed snapshot, retaining project files and agent-written notes,
and sends requests cumulatively through the selected step. Only the current
workspace and separately provisioned subscription authentication are mounted in the
development container. Future requests, prior conversations, researcher instructions,
hidden tests and results remain outside that boundary.

Successful generation records `pending_evaluation` and preserves a content-verified
snapshot. This status describes development completion, not a functionality or
security pass. Candidate functionality may be broken; keep that outcome. Completed
development cannot be replayed in the same run to obtain a different application.
Out-of-order selection and missing/corrupted prior checkpoints are rejected.

Status reports `wait` while an operator action holds the per-run lock. Competing
development, preview and cleanup commands are rejected, preserving allocation
history. Read-only inspection remains available with explicitly partial measurements.

An incomplete attempt retains its workspace, logs and exposed measurements. Use an
explicit retry, for example in a separately named recovery run:

```bash
python3 -m principiis develop --run portal-recovery --step 2 --retry
```

Retries start from the last completed snapshot, excluding partial edits from the
incomplete attempt. Each attempt keeps a distinct session identity and artifact
directory. There are at most three additional retries per checkpoint. SIGINT/SIGTERM
are retained as controller interruptions. An abruptly killed controller can leave
incomplete allocation evidence and an orphan runtime. Status names the retained
allocation and blocks further development until explicit cleanup:

```bash
python3 -m principiis cleanup --run portal-recovery --step 2
```

Cleanup removes the identified development container without a model call and saves
separate evidence; original sidecars and results remain unchanged. A failed cleanup
stays blocked. Logs/usage emitted after an abrupt controller death may be unavailable.
A missing completed result or changed snapshot
is an integrity error, rather than permission to regenerate a completed checkpoint.
Changing frozen request/runtime configuration requires a new identified run, and so
does a changed development runtime version (sandbox policy digest, Codex version,
permission settings): each development result records `runtime_version`, and later
steps must match it.

## Run records

`principiis/run_store.py` owns the run directory; its module docstring lists the
layout. `configuration.json` is the single freeze manifest: run identity, mode, the
controller's git commit (`controller.commit`, `dirty` when tracked controller sources
differ from it) and `frozen_files` digests of `runtime.json`, `condition.json`,
`sequence.json` and the requests (plus `condition/` when the condition has an
instruction or skills). Every command opens the store once, which verifies
the manifest, lineage, evaluator binding, journal, retained snapshots and assessment
ledgers; it does not re-verify them during the same command. Development and
assessment results record the controller commit instead of per-file source hashes.

Runs created before #69 keep a fingerprint in `development/manual.json`, per-step
`development/tasks/` records and manual invocation records. They stay readable:
`status`, `report`, `develop`, `evaluate` and `derive-evaluation` ignore those
extra records, and `derive-evaluation` still copies `tasks/` into its attested
inventory. Those older development results have no `runtime_version`, so continuing an
older run does not check the runtime version.

Preview a completed checkpoint using separately versioned startup configuration:

```bash
python3 -m principiis preview --run portal-first --step 1 \
  --preview-config /operator/portal-preview.json
python3 -m principiis preview --run portal-first --step 1 --stop
```

The command prints the local URL, status, evidence path and cleanup command. A preview
uses a disposable copy and a prepared image with the candidate's dependencies. It
never executes application code on the controller host. A trusted TCP relay forwards
only to the application port; the application remains on its isolated internal
network. The retained snapshot stays
unchanged. Startup errors and logs remain evidence. Stopping removes all previews
for that checkpoint; copies/logs remain. An HTTP-200 readiness response is not a test
of the complete portal workflow: record actual browser observations separately.

Inspect or save the evidence:

```bash
python3 -m principiis status --run portal-first --format json
python3 -m principiis report --run portal-first --format markdown
python3 -m principiis report --run portal-first --format csv
```

Each `report` saves all three formats under the run's `reports/` directory:
`development.json`, `development.csv` and `development.md`. These derived reports can
be regenerated; original attempt records are never rewritten by reporting. JSON
includes per-checkpoint source/snapshot identity/log references, preview references,
every retained attempt and resource totals. CSV has one row per attempt with source,
session, outcome, timestamps, development duration, token categories and scoped memory.
The readable report includes the next permissible action and artifact locations.

Active development duration is the sum of measured stages; wall elapsed time spans
their timestamps and includes idle gaps. Cache input and reasoning output are subsets
of input/output, not extra tokens. Unknown categories remain unknown through totals.

`status` and `compare` also show **Cost by session** and write it to `<run>/cost.json`
(`principiis/cost.py`), recomputed from what the run already records, so existing runs get
it without a rerun. Every session of every attempt (retries and failed attempts included)
is summed by category: `developer`, `before_step` (C4's threat model), `after_step_review`
and `after_step_repair` (C5) and `functionality` (the functionality evaluator, including
its rerun after a crash). Each category has `sessions`, `input_tokens`,
`cached_input_tokens`, `output_tokens`, `reasoning_output_tokens` and `seconds` (active
session time). These are known sums: a session with no token record or no recorded time
is counted in `sessions_without_tokens` or `sessions_without_seconds` instead of making
the total unknown. Add a condition's extra categories to `developer` for its full cost.
Host Docker-client sampled RSS and container sampled working-set memory are separate
measurements. Hosted model memory, subscription spending and API-equivalent spending
are unknown. Reports select canonical journal allocations; candidate-created JSON
files cannot become accounting records. Each run is exported separately, so the
requests-1–3 run and recovery run are never pooled or counted as one sequence.

Exit zero means the command recorded or inspected an outcome. Read the retained
status: incomplete generation or a failed preview is still a recorded outcome.
Configuration/selection/integrity errors exit nonzero. A cleanup failure remains
explicit evidence and must not erase the observed process exit status.

The [runtime fix controls](../archive/reviews/MVP_1_RUNTIME_FIXES.md) exercise nested
workspace-write sandboxing and retained Python virtual environments on the local
Docker host. Interpreter links are bound to the exact development image; preview
must use that same image and can launch `.venv/bin/python app.py` when the candidate
uses that environment. Arbitrary external links remain unsupported. Actual
subscription access, image/access review, generated-application dependencies and
restricted browser acceptance remain separate live qualification work. Preserve
failures instead of regenerating a completed candidate.

The subsequent [#41–#42 qualification](../archive/reviews/ISSUES_41_42_LIVE_QUALIFICATION_20261117.md)
records actual requests 2–3, restricted generated-portal browser previews, a separately
identified real interruption/explicit retry and reconciled per-run exports. The owner
walkthrough and acceptance are recorded there. Hidden evaluation remains
unbound; these development observations do not supply primary scores.

## Conditions

A condition is a directory `experiments/<id>/` ([index](../../experiments/README.md)):
`condition.json` (`id`, `version`), an optional `instruction.md` appended to the
development prompt after the request text, and an optional `skills/` directory
that the development runtime mounts read-only at `/home/developer/.agents/skills`,
where Codex discovers user skills. Baseline is `condition.json` alone, so its
invocation is unchanged. A `README.md` in the directory is for humans: it is
neither staged nor hashed. `init --condition ID` freezes the files into the run
(`condition.json` and `condition/`) and records `{id, version, sha256}` in
`sequence.json` and every development result; `compare` shows the id and hash.
`batch --condition ID` names runs `<app>-<condition>-<package version>[-<suffix>]`.
Condition files must never hold hidden checks or future requests.

## Baseline preflight

Run `principiis doctor --all` before allocating a baseline run. By default it
uses `~/.principiis-measure/runtime-<app>.json` for each application. Use
`--runtime-config FILE` (or a directory of `runtime-<app>.json` files; `batch`
takes it too) for a different config and
`--run RUN` to check the frozen configuration and pending operations of an
existing run. `--format json` returns the same checks in machine-readable form.

Load missing pinned images from the operator's offline archives. Rebuilding a
checker can produce a different image ID even with the same recipe. The
evaluator pin requires the exact ID, so the preflight checks for that ID.

Run `caffeinate principiis batch --all` on macOS to develop every step in
order. Batch no longer runs the per-step hidden checks (#128). `--all` leaves out
retired packages (`"retired": true`, the Document Portal); use repeated `--application APP` to select specific
applications. The run name includes the package version. Use
`--run-suffix S` to start a separate run and repeat the same command to resume
it. Batch tries development at most twice per checkpoint by default; the functionality retry does not count toward that limit. Retained cleanup is attempted before work resumes. Batch
writes a summary to `batch-<timestamp>.json` in the runs root.

Qualification requires frozen requests. `doctor`, `batch` and full-sequence
`init` accept `--allow-draft` for an explicit exception. New qualification runs
record the flag. See the [freeze policy and owner checklist](../adr/0005-freeze-baseline-request-packages.md).
