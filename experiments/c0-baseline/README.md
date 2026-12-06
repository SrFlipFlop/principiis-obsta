# C0: Baseline

**Status:** done. Run 2026-12-01 on all five applications; the Online Marketplace was rerun 2026-12-03 after its runtime image was lost.

## What it is

Ordinary Codex development with no added security guidance, skills, review or hooks. Every other experiment is compared against it.

## Hypothesis

None. The baseline is the comparator, not an intervention.

## What the agent receives

The benchmark request for each step (with earlier requests) and the project files from the previous step, nothing else. The condition is `condition.json` alone, so the prompt is the request bytes unchanged and no skills are staged.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c0-baseline-<package version>[-<suffix>]` (the pilot runs are named `<app>-baseline-<evaluator version>`). Each run freezes `condition.json` and records the condition's `{id, version, sha256}`. Compare with another condition using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
