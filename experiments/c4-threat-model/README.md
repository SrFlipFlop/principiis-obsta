# C4: Threat model

**Status:** built, not run ([#141](https://github.com/SrFlipFlop/principiis-obsta/issues/141), study v2 [#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)). It merges the old protocol arms C3 (security acceptance criteria) and C4 (structured threat model).

## What it is

Before each step, an independent Codex agent writes a short threat model (assets, threats, controls) from **only the current step's request**. It sees no code, no earlier or future requests and no hidden material: it runs in a fresh, empty workspace with the developer's runtime, image, network limits, model and settings. Its final message is appended to the request the developing agent receives.

## Hypothesis

Naming the assets, threats and controls of each request before coding makes the developing agent implement those controls, so fewer confirmed vulnerabilities remain at step 10 and more checkpoints pass both functional and security checks than in C0. It may instead have no effect, because a generic threat model written without the code misses the application's real weak points, or hurt completion by adding requirements. The threat model costs one extra agent session per step, so an effect cannot be separated from that extra compute.

## What the agent receives

- The threat-model agent gets [`before-step.md`](before-step.md) followed by the current step's request text, nothing else.
- The developing agent gets the same request bytes as the baseline, then [`instruction.md`](instruction.md), then the threat model.

`condition.json` declares the hook with `"before_step": "before-step.md"`. Version 1 is frozen: any change to these files is a new condition version. This README is not given to either agent and is not part of the condition hash.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c4-threat-model-<evaluator version>`. Each attempt directory keeps `before-step/` with the threat-model agent's `prompt.txt`, `codex.stdout`, `codex.stderr`, `runtime.json`, `egress.jsonl`, empty `workspace/` and `final.txt` (the appended threat model); `result.json` records it under `before_step`. Compare with the baseline using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
