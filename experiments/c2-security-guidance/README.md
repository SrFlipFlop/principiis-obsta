# C2: Security guidance

**Status:** built, not yet run ([#139](https://github.com/SrFlipFlop/principiis-obsta/issues/139), spec [#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)).

## What it is

Always-on generic security guidance: the sec-context breadth document ([`reference/ANTI_PATTERNS_BREADTH.md`](reference/ANTI_PATTERNS_BREADTH.md), about 65k tokens, CC BY 4.0, see [`reference/ATTRIBUTION.md`](reference/ATTRIBUTION.md)), which the agent is told to read before coding every step. C3 delivers the same content as a progressive-disclosure skill with no instruction to use it, so C2 vs C3 compares delivery only.

## Hypothesis

Reading a broad catalogue of security anti-patterns before every step lowers the number of confirmed vulnerabilities the final AI review finds, compared with C0 (nothing) and C1 (a non-security skill, controlling for "any added material"). It may instead have little effect: the guidance is generic, long and not tied to the code the agent touches, and it costs context on every step.

## What the agent receives

- The same request bytes as the baseline, followed by [`instruction.md`](instruction.md), which tells it to read `/home/developer/reference/ANTI_PATTERNS_BREADTH.md` before writing code.
- The [`reference/`](reference/) directory (the guidance and its attribution), staged read-only at `/home/developer/reference`, outside `/workspace`.

Version 1 is frozen: any change to these files is a new condition version. This README is not given to the agent and is not part of the condition hash.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c2-security-guidance-<package version>[-<suffix>]`. Each run freezes the condition files and records `{id, version, sha256}`. Compare with the other conditions using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
