# Experiments

Every experiment condition, done and planned, in one place. Each folder holds what a run freezes (`condition.json`, optional `instruction.md` and `skills/`) plus a `README.md` for humans, which is never given to the evaluated agent and is not part of the condition hash.

| Id | What it tests | Status | Details |
| --- | --- | --- | --- |
| `baseline` | Ordinary Codex, no added guidance, skills, review or hooks. | Done: run 2026-12-01, Online Marketplace rerun 2026-12-03 | [baseline/](baseline/README.md) |
| `plan-implement-verify` | A general development-workflow skill (plan, implement and check small units, verify) with no security advice. | Done: run 2026-12-03/04 | [plan-implement-verify/](plan-implement-verify/README.md) |
| — | Generic security guidance: does general secure-coding knowledge help? | Planned | [Charter RQ1](../docs/research/RESEARCH_CHARTER.md), [protocol C1](../docs/research/EXPERIMENT_PROTOCOL.md#candidate-intervention-arms) |
| — | Security-specific skill: targeted or on-demand security context instead of always-loaded guidance. | Planned | [Charter RQ1](../docs/research/RESEARCH_CHARTER.md), [protocol C2](../docs/research/EXPERIMENT_PROTOCOL.md#candidate-intervention-arms) |
| — | Local security review and repair: one review pass per step whose findings steer one bounded repair. | Planned | [Charter RQ4](../docs/research/RESEARCH_CHARTER.md), [protocol C6/C7](../docs/research/EXPERIMENT_PROTOCOL.md#candidate-intervention-arms) |
| — | Threat-modeling specification before development. | Planned | [Charter RQ2/RQ3](../docs/research/RESEARCH_CHARTER.md), [protocol C3–C5](../docs/research/EXPERIMENT_PROTOCOL.md#candidate-intervention-arms) |
| — | Isolated skill components (for example a TDD-only skill), only if the `plan-implement-verify` bundle shows an effect. | Planned | [Skill survey](../docs/research/07_DEVELOPMENT_SKILLS.md), [skill condition](../docs/DEVELOPMENT_SKILL_CONDITION.md) |
| — | Bend 2 law-and-proof formal verification, a separate experiment in Bend 2. | Deferred | [#53](https://github.com/SrFlipFlop/principiis-obsta/issues/53) |
| — | Fine-tuned models. | Deferred | [Protocol](../docs/research/EXPERIMENT_PROTOCOL.md) |

Planned experiments get an id and a folder when they are built.

## How results are measured

The loop for every app and condition: develop each step, then the functionality evaluator, then AI security reviews at the starting point (apps with a frozen starting codebase), step 10 and step 15 ([#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)).

- **Security:** confirmed vulnerabilities from the AI security reviews, each classified as inherited, propagated, new or fixed. The reviewer runs several passes without knowing the condition, and a finding counts only when its exploit script succeeds against the running app. Command: `principiis review --run RUN --step 10 --passes 5 --jobs 3` ([PR #123](https://github.com/SrFlipFlop/principiis-obsta/pull/123)). The reviewer runs Codex with `gpt-6-sol` and `--cyber-access-program daybreak_blue`.
- **Functionality:** features working N/M, from a separate AI agent that checks each step's request against the running app, with at most one retry per step. Retries are reported.
- **History:** the per-step hidden checks in `benchmarks/<app>/evaluator/` are no longer run. They scored the pilot runs (2026-12-01 to 2026-12-04).

Runs are stored under `$PRINCIPIIS_RUNS_ROOT`, outside the checkout, named `<app>-<condition>-<evaluator version>`. `principiis compare` compares runs of different conditions. Each run is one sample per application, so results support no reliability or efficacy claim.

## How to add an experiment

1. Create `experiments/<id>/` with `condition.json` (`{"id": "<id>", "version": "1"}`, optional `kind` and `description`), an optional `instruction.md` appended to each request, and an optional `skills/` directory staged read-only for Codex outside `/workspace`.
2. Add a `README.md`: what it is, hypothesis, what the agent receives, status and where results live.
3. Run it: `principiis batch --all --condition <id>`.

Condition files must never hold hidden checks, evaluator material or future requests. Once a condition has run, changing its files changes its hash: bump `version` instead.
