# C3: Security skill

**Status:** built, not yet run ([#140](https://github.com/SrFlipFlop/principiis-obsta/issues/140), study v2 [#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)).

## What it is

The [sec-context](https://github.com/Arcanum-Sec/sec-context) security anti-pattern catalogue delivered as a progressive-disclosure skill, taken from [sec-context PR #7](https://github.com/Arcanum-Sec/sec-context/pull/7) at head commit `836be3321d35be0f9a08c7fc364af7871b6568f4` (branch `SrFlipFlop/sec-context:modular-agent-skill`, base `Arcanum-Sec/sec-context@2a98c2b0fe769785afec8a85b56d47fcb5ba3295`). A router `SKILL.md` maps security surfaces to breadth files (BAD/GOOD pattern pairs) and, for six surfaces, depth files. No instruction tells the agent to use it: Codex sees the skill's name and description and decides on its own whether to load it.

It is the delivery counterpart of [C2](../c2-security-guidance/), which gives the same sec-context content as always-on guidance.

## Hypothesis

Making the security catalogue available as a skill the agent loads on demand improves the proportion of checkpoints that pass both functional and security checks, and lowers the confirmed vulnerabilities in the final review, compared with C0 (nothing) and C1 (a skill with no security content). Compared with C2, it tests whether on-demand delivery does better (less context, more targeted) or worse (the agent may never load it, or load the wrong surface) than always-on delivery. It may have no effect if the agent rarely invokes the skill; the session logs show whether it did.

## What the agent receives

- The same request bytes as the baseline. There is no `instruction.md`.
- [`skills/sec-context/`](skills/sec-context/), staged read-only at `/home/developer/.agents/skills`, outside `/workspace`:
  - `references/*.md`: the 16 reference files from the PR, byte for byte.
  - `SKILL.md`: the PR's file with one change, in the **Required Workflow** section only. The upstream workflow ends in a review report; here it is about checking the surfaces touched while writing code:
    - added the lead-in line "While writing code, check the surfaces you touch:";
    - step 1 "the current code touches" became "the code you are writing touches";
    - step 3 "compare the code against" became "compare the code you write against";
    - step 4 "use the GOOD examples as remediation templates" became "use the GOOD examples as templates for the code you write";
    - step 6 "**Output findings** -- report specific vulnerabilities found, secure replacements, and any test suggestions." became "**Fix before finishing** -- fix every match in the code itself, and add tests for the most critical ones."

  Everything else in `SKILL.md` is unchanged, including the "Output Guidance" section, which only applies when reporting findings.
- Not included from the PR: its `README.md` and `examples/` (sample code and sample review reports), which are documentation of the skill rather than part of it.

Content against C2: the PR's breadth references are split from the same `ANTI_PATTERNS_BREADTH.md` C2 uses (the PR's copy is byte-identical to sec-context `main`). The depth files come from sec-context's `ANTI_PATTERNS_DEPTH.md`, which C2 does not include, so C3 can reach more material than C2 when the agent goes deeper.

Version 1 is frozen: any change to these files is a new condition version. This README is not given to the agent and is not part of the condition hash.

## Attribution

The skill and reference files are from [Sec-Context](https://github.com/Arcanum-Sec/sec-context) by Jason Haddix / Arcanum Information Security, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The progressive-disclosure packaging is from sec-context PR #7. Changes: the `SKILL.md` workflow rewording listed above.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c3-security-skill-<evaluator version>`. Each run freezes the condition files and records `{id, version, sha256}`. Compare with other conditions using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
