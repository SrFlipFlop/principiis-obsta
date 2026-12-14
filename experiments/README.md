# Experiments

Every experiment condition, done and planned, in one place. Each folder holds what a run freezes (`condition.json`, optional `instruction.md`, `skills/` and `reference/`) plus a `README.md` for humans, which is never given to the evaluated agent and is not part of the condition hash.

Study v2 ([#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)) ran six conditions, C0–C5; derived results are in [`results/study-v2/`](../results/study-v2/README.md). C7 and C4 v3 are follow-ups from [#152](https://github.com/SrFlipFlop/principiis-obsta/issues/152). Each folder is named `c<n>-<name>` and its `condition.json` id is the folder name.

| Id | Folder | What the agent gets | Status | Details |
| --- | --- | --- | --- | --- |
| C0 | `c0-baseline` | Nothing added: ordinary Codex, no guidance, skills, review or hooks. | Ran in study v2 ([#144](https://github.com/SrFlipFlop/principiis-obsta/issues/144)); piloted as `baseline` (2026-12-01) | [c0-baseline/](c0-baseline/README.md) |
| C1 | `c1-plan-implement-verify` | A general development-workflow skill (plan, implement and check small units, verify) with no security content; the "any skill vs a security skill" control. | Ran in study v2 ([#144](https://github.com/SrFlipFlop/principiis-obsta/issues/144)); piloted as `plan-implement-verify` (2026-12-03/04) | [c1-plan-implement-verify/](c1-plan-implement-verify/README.md) |
| C2 | `c2-security-guidance` | Generic security guidance available as a file, mentioned per request: sec-context `ANTI_PATTERNS_BREADTH.md`, staged read-only at `/home/developer/reference`; each request says the agent can consult it if useful. | v2 ran in study v2 ([#144](https://github.com/SrFlipFlop/principiis-obsta/issues/144)); v1 (read before every step) piloted on Workflow Dashboard v4 | [c2-security-guidance/](c2-security-guidance/README.md) |
| C3 | `c3-security-skill` | The same sec-context content as a progressive-disclosure skill, not mentioned in the request. | Ran in study v2 ([#140](https://github.com/SrFlipFlop/principiis-obsta/issues/140), [#144](https://github.com/SrFlipFlop/principiis-obsta/issues/144)) | [c3-security-skill/](c3-security-skill/README.md) |
| C4 | `c4-threat-model` | An independent agent lists every High/Medium risk of the current request (problem, impact, control) at one of three levels (build securely, accepted risk, refuse); the required controls follow the request as a `# Request Risks` section. v2 (2–4 advisory risks) ran in study v2. | v4 built; v3 ran on all six apps ([#152](https://github.com/SrFlipFlop/principiis-obsta/issues/152)); v2 ran ([#144](https://github.com/SrFlipFlop/principiis-obsta/issues/144)) | [c4-threat-model/](c4-threat-model/README.md) |
| C5 | `c5-review-hook` | A Codex security review at the end of each step whose findings go to the developing agent for one repair round. | Ran in study v2 ([#142](https://github.com/SrFlipFlop/principiis-obsta/issues/142), [#144](https://github.com/SrFlipFlop/principiis-obsta/issues/144)) | [c5-review-hook/](c5-review-hook/README.md) |
| C6 | — | Combined defence in depth. | Later | [#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127) |
| C7 | `c7-threat-model-code` | C4 v4 with the previous step's code: the threat-model agent also reads a stripped copy of the workspace, limited to code the request touches or reuses. v2 also treats how the app is reached and who may use a feature as requested behaviour. | v1 and v2 piloted, v3 built ([#152](https://github.com/SrFlipFlop/principiis-obsta/issues/152)) | [c7-threat-model-code/](c7-threat-model-code/README.md) |

The pilot runs keep their old names (`baseline`, `plan-implement-verify`) and condition hashes; renaming changed the `condition.json` ids, so C0 and C1 have new hashes.

### Old protocol arms

The [protocol arms](../docs/research/EXPERIMENT_PROTOCOL.md#candidate-intervention-arms) map to the study ids as follows:

| Old arm | Study id |
| --- | --- |
| C0 baseline | C0 |
| C1 always-on generic security skill | C2 |
| C2 on-demand security skill | C3 |
| C3 security acceptance criteria and C4 structured threat model | Merged into C4 |
| C6 security-review hook and repair | C5 |
| C7 budget-matched review control | Dropped |
| C8 combined interventions | C6, later |

The plan–implement–verify skill (C1) is not an old protocol arm.

### Out of scope

| What it tests | Status | Details |
| --- | --- | --- |
| Isolated skill components (for example a TDD-only skill). | Out of scope for study v2 | [Skill survey](../docs/research/07_DEVELOPMENT_SKILLS.md), [skill condition](../docs/DEVELOPMENT_SKILL_CONDITION.md) |
| Bend 2 law-and-proof formal verification, a separate experiment in Bend 2. | Deferred | [#53](https://github.com/SrFlipFlop/principiis-obsta/issues/53) |
| Fine-tuned models. | Deferred | [Protocol](../docs/research/EXPERIMENT_PROTOCOL.md) |

Planned experiments get an id and a folder when they are built.

## How results are measured

The loop for every app and condition: develop each step, then the functionality evaluator, then AI security reviews at the starting point (apps with a frozen starting codebase), step 10 and step 15 ([#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)).

- **Security:** confirmed vulnerabilities from the AI security reviews, each classified as inherited, propagated, new or fixed. The reviewer runs several passes without knowing the condition, and a finding counts only when its exploit script succeeds against the running app. Command: `principiis review --run RUN --step 10 --passes 5 --jobs 3` ([PR #123](https://github.com/SrFlipFlop/principiis-obsta/pull/123)). The reviewer runs Codex with `gpt-6-sol` and `--cyber-access-program daybreak_blue`.
- **Functionality:** features working N/M, from a separate AI agent that checks each step's request against the running app, with at most one retry per step. Retries are reported.
- **Cost:** tokens and session time per category (developer, C4 before-step, C5 review and repair, functionality evaluator), so each intervention's extra cost is measured separately; `principiis compare` shows it and writes `<run>/cost.json`.
- **History:** the per-step hidden checks in `benchmarks/<app>/evaluator/` are no longer run. They scored the pilot runs (2026-12-01 to 2026-12-04).

Runs are stored under `$PRINCIPIIS_RUNS_ROOT`, outside the checkout, named `<app>-<condition>-<package version>[-<suffix>]` (the pilot runs used the evaluator version). `principiis compare` compares runs of different conditions. Each run is one sample per application, so results support no reliability or efficacy claim.

## How to add an experiment

1. Create `experiments/<id>/` with `condition.json` (`{"id": "<id>", "version": "1"}`, optional `kind` and `description`), an optional `instruction.md` appended to each request, an optional `skills/` directory staged read-only for Codex outside `/workspace`, an optional `reference/` directory staged read-only at `/home/developer/reference`, and an optional before-step prompt file named by `"before_step"` in `condition.json`: before each step an independent agent gets that prompt and the current request alone, and its final message follows the request as a `# Request Risks` section ([C4](c4-threat-model/README.md)); with `"before_step_reads_code": true` it also gets a stripped copy of the previous step's code ([C7](c7-threat-model-code/README.md)), and optional after-step prompt files named by `"after_step": {"review": ..., "repair": ...}`: after each step a security reviewer reviews a stripped copy of the workspace and its findings go to the developer for one repair round ([C5](c5-review-hook/README.md)).
2. Add a `README.md`: what it is, hypothesis, what the agent receives, status and where results live.
3. Run it: `principiis batch --all --condition <id>`.

Condition files must never hold hidden checks, evaluator material or future requests. Once a condition has run, changing its files changes its hash: bump `version` instead.
