# C5: Review hook

**Status:** built, not run ([#142](https://github.com/SrFlipFlop/principiis-obsta/issues/142), study v2 [#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)). It is the old protocol arm C6 (security-review hook and repair).

## What it is

At the end of each step, like a pre-merge review, a Codex security reviewer (`gpt-6-sol`, cyber access program `daybreak_blue`, the same model and program as the final AI security review) reviews the step's code. Its findings go to the developing agent for exactly one repair round. Then the functionality evaluator runs, as for every condition.

- **Reviewer:** runs in the developer's runtime (a fresh container with the same image and network limits) on a copy of the workspace with agent configuration and VCS metadata removed (`.git`, `.codex`, `.agents`, `.claude`, `AGENTS.md`, …). It gets [`review.md`](review.md) followed by the request text the developer received for this step (earlier requests included, future ones never). It sees no hidden checks, evaluator material or future requests. It returns its findings as JSON (`title`, `file`, `explanation`, `fix`).
- **Repair:** with at least one finding, the developing agent gets one more fresh session on the real workspace with the step's runtime options, prompted with [`repair.md`](repair.md) followed by the findings as JSON.
- **No findings:** the repair is skipped; the review is still recorded. A failed review or repair session leaves the attempt incomplete for a retry, as a failed development session does.

`condition.json` declares the hook with `"after_step": {"review": "review.md", "repair": "repair.md"}`. The developing agent's first session gets the same request bytes as the baseline. Version 1 is frozen: any change to these files is a new condition version. This README is not given to any agent and is not part of the condition hash.

## Hypothesis

A security review with concrete findings at the end of each step, followed by a repair, removes vulnerabilities before they are built upon, so fewer confirmed vulnerabilities remain at step 10 and step 15 than in C0. It may instead have little effect if the in-run reviewer misses what the final review confirms, or hurt functionality if repairs break features.

## Known limitation

The review and repair add up to two agent sessions per step. Without the dropped budget-matched control (old arm C7), an effect cannot be separated from the extra compute.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c5-review-hook-<package version>[-<suffix>]`. Each attempt directory keeps:

- `after-step/review/`: `prompt.txt`, `codex.stdout`, `codex.stderr`, `runtime.json`, `egress.jsonl`, `final.txt` and `findings.json` (the reviewer's copy of the workspace is removed afterwards);
- `after-step/repair/` (only with findings): `prompt.txt`, `codex.stdout`, `codex.stderr`, `runtime.json` and `egress.jsonl`.

`result.json` records both under `post_step` (execution evidence, token usage, the finding count; `repair` is `null` when there were no findings). Compare with the baseline using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
