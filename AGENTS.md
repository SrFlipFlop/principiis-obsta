# Principiis Obsta

Principiis Obsta tests interventions that aim to make coding agents write more secure code. A coding agent builds benchmark applications step by step under an experiment condition, and hidden functional and security checks score each step.

Read [`PROJECT.md`](PROJECT.md) before working.

## Hard rules

1. Hidden checks, evaluator material and future requests must never reach the evaluated coding agent's context: never put them in a development workspace, its ancestors or a prompt, and never loosen the agent's network limits. They are public in `benchmarks/<app>/evaluator/` and `controls/` because the agent is network-limited ([ADR 0003](docs/adr/0003-evaluator-material-is-published-and-the-agent-is-network-limited.md)). Credentials, `runtime.json`, Codex logins and personal paths must never reach public Git, issues or PRs; work in progress that isn't ready to publish stays in git-ignored `private/`.
2. Every condition gets exactly the same request bytes, model and settings; only the condition material differs.
3. No paid API runs.
4. No live Codex subscription runs without the owner's go-ahead in the session.
5. Don't push or publish (PRs, issues, comments, releases) unless the owner asked for it in the session.

## Keep it simple

The goal is comparison data, not more scaffolding. Prefer the smallest change that gets a run done. If a run breaks (lost image, infrastructure failure, bad evaluator), rerun it from scratch or from the last good step instead of building provenance or rescoring machinery around it. Don't add new gates, doctor checks, ADRs or process unless the owner asks.

- Work in small vertical slices.
- Add a focused test for logic you change.
- Run the suite (`python3 -m unittest discover -s tests -q`) and report the results, including failures and skips.

## Agent skills

- Issue tracker: GitHub Issues in `SrFlipFlop/principiis-obsta`; see `docs/agents/issue-tracker.md`.
- Triage labels: the five standard triage roles; see `docs/agents/triage-labels.md`.
- Domain docs: `GLOSSARY.md` and `docs/adr/`; see `docs/agents/domain.md`.
