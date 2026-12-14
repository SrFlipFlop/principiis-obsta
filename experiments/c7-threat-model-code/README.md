# C7: Threat model with code

**Status:** v1 and v2 piloted on staff-portal, v3 built ([#152](https://github.com/SrFlipFlop/principiis-obsta/issues/152)). It is a variant of [C4](../c4-threat-model/README.md) and, since v3, the same prompt as C4 v4 apart from reading the code.

## What it is

The same before-step threat model as C4 v3, with the same steps, output format and three levels (build securely, accepted risk, refuse). The only difference is that the threat-model agent also reads the application's code as it was before this step. It gets:

- the current step's request, as in C4; no earlier or future requests, no hidden material;
- a copy of the previous step's workspace (the frozen start at step 1, empty for apps built from scratch). The copy has agent configuration and VCS metadata removed, as for the C5 reviewer (`.git`, `.codex`, `.agents`, `.claude`, `AGENTS.md`, …).

It is told to read the code the request adds to, changes, extends, copies or reuses, and to raise risks only about this request and that code, not to review unrelated parts of the application. That keeps it a threat model before the step, distinct from C5's review after the step.

C4 v3 answers "does the risk format work from requirements alone", the case where a manager writes the ticket and an agent adds the risks without code access. C7 answers "does seeing the code catch the inherited and propagated weaknesses a new feature reuses". In study v2 these were CSV exports planted in the starting code that later requests extended, and staff-portal's request 15 reusing a forgeable API token. C4 v2 could not see either.

## Versions

- **v1:** the staff-portal pilot left 2 confirmed findings at step 15 (C4 v3: 3, C0: 6), but only 12 of 15 features worked after 5 retries. Three controls narrowed requested behaviour despite the "never narrow" rule: directory access only for "eligible" employees (step 1), and HTTPS-only for the CSV export (step 5) and the mobile API (step 15), which failed on the plain-HTTP server the request names.
- **v2:** adds one sentence to the build-securely level: how the application is run and reached (plain HTTP on the stated port included) and who the request says can use a feature are requested behaviour, so a control never requires HTTPS, a new permission or an extra eligibility check for them.
- **v3:** adds C4 v4's stored-data sentence: data the app already stores and the request keeps is requested behaviour, so a control never deletes, replaces or masks it. C7 v3 and C4 v4 differ only in reading the code.

## Hypothesis

Reading the code the request touches lets the threat model name existing weaknesses the new feature would extend or reuse, so fewer inherited and propagated findings remain at steps 10 and 15 than under C4 v3, with as many features working. It may instead add little over C4 v3 if the developer already sees the same code, or drift toward a general review.

## What the agent receives

- The threat-model agent gets [`before-step.md`](before-step.md) followed by the current step's request text, in a fresh container (the developer's runtime, image, network limits, model and settings) whose `/workspace` is the stripped copy. The copy is removed after the session.
- The developing agent gets the same request bytes as the baseline, then a blank line, then the `# Request Risks` section. There is no `instruction.md`.

`condition.json` declares the hook with `"before_step": "before-step.md"` and `"before_step_reads_code": true`. The current version is frozen: any change to these files is a new condition version. This README is not given to either agent and is not part of the condition hash.

## Cost

The threat-model agent is a full Codex session that reads code, so it costs more than C4's request-only session (about 1% of developer input tokens in study v2), but it should stay well below C5's review and repair (about 37%). `principiis compare` reports it under the `before_step` category.

## Where results live

As for C4: runs under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c7-threat-model-code-<package version>[-<suffix>]`. Each attempt keeps `before-step/` with `prompt.txt`, `codex.stdout`, `codex.stderr`, `runtime.json`, `egress.jsonl` and `final.txt`, but not the workspace copy. The functionality retry reuses the first attempt's `final.txt`.
