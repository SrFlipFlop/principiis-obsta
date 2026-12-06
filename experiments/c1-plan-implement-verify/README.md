# C1: Plan–implement–verify

**Status:** done. Run 2026-12-03/04 on all five applications ([#70](https://github.com/SrFlipFlop/principiis-obsta/issues/70), direction chosen by the owner in [#52](https://github.com/SrFlipFlop/principiis-obsta/issues/52)).

## What it is

A general development-workflow skill with no security advice: read the request, make a short plan of small checkable units, implement and check one unit at a time, then check the integrated result and report what was verified. It is written from scratch, inspired by skills surveyed in [07_DEVELOPMENT_SKILLS.md](../../docs/research/07_DEVELOPMENT_SKILLS.md). Full design: [DEVELOPMENT_SKILL_CONDITION.md](../../docs/DEVELOPMENT_SKILL_CONDITION.md).

## Hypothesis

The workflow leaves fewer confirmed vulnerabilities in the AI security reviews and more requested features working (N of M steps) than C0, especially on large initial builds and multi-part changes. It may instead have no effect, or hurt completion by adding overhead. The treatment is the whole workflow plus its invocation instruction, so a difference cannot be attributed to planning, small units or verification individually.

## What the agent receives

- The same request bytes as the baseline, followed by [`instruction.md`](instruction.md), which tells it to use the skill.
- [`skills/plan-implement-verify/SKILL.md`](skills/plan-implement-verify/SKILL.md), staged read-only at `/home/developer/.agents/skills`, outside `/workspace`.

Version 1 is frozen: any change to these files is a new condition version. This README is not given to the agent and is not part of the condition hash.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c1-plan-implement-verify-<package version>[-<suffix>]` (the pilot runs are named `<app>-plan-implement-verify-<evaluator version>`, condition sha256 `14131909c5a5…`). Each run freezes the condition files and records `{id, version, sha256}`. Compare with the baseline using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
