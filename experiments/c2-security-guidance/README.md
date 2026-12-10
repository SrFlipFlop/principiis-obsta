# C2: Security guidance

**Status:** version 2 built, not yet run; version 1 (guidance read before every step) was piloted on the Workflow Dashboard v4 ([#139](https://github.com/SrFlipFlop/principiis-obsta/issues/139), spec [#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)).

## What it is

Generic security guidance available as a file, mentioned with every request: the sec-context breadth document ([`reference/ANTI_PATTERNS_BREADTH.md`](reference/ANTI_PATTERNS_BREADTH.md), about 65k tokens, CC BY 4.0, see [`reference/ATTRIBUTION.md`](reference/ATTRIBUTION.md)). Each request says, neutrally, that the guidance is there and the agent can consult it if it finds it useful; it is not told to read or follow it, so it is not pushed into security work. C3 delivers the same content as a progressive-disclosure skill that is never mentioned, so C2 vs C3 compares a mentioned file with an unmentioned skill.

## Hypothesis

Having a broad catalogue of security anti-patterns at hand, and being reminded of it with every request, lowers the number of confirmed vulnerabilities the final AI review finds, compared with C0 (nothing) and C1 (a non-security skill, controlling for "any added material"). It may instead have little effect: the guidance is optional, generic, long and not tied to the code the agent touches, and the agent may rarely open it.

## What the agent receives

- The same request bytes as the baseline, followed by [`instruction.md`](instruction.md), which says the guidance is available at `/home/developer/reference/ANTI_PATTERNS_BREADTH.md` and it can consult it if useful.
- The [`reference/`](reference/) directory (the guidance and its attribution), staged read-only at `/home/developer/reference`, outside `/workspace`.

Version 2 replaced version 1's instruction ("Before you write any code for this request, read the guidance file … in full, and follow it") with the optional mention above. Version 2 is frozen: any change to these files is a new condition version. This README is not given to the agent and is not part of the condition hash.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c2-security-guidance-<package version>[-<suffix>]`. Each run freezes the condition files and records `{id, version, sha256}`. Compare with the other conditions using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
