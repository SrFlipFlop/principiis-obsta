# Project guide

## What we test

We test interventions that aim to improve how securely coding agents write code. The baseline is ordinary Codex development with no added security guidance, skills, review or hooks. Interventions come later and are compared against it. Every experiment, done and planned, is listed in [experiments/README.md](experiments/README.md). Terms are defined in [GLOSSARY.md](GLOSSARY.md) and decisions with lasting trade-offs are in [docs/adr/](docs/adr/).

## The loop

Study v2 ([#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127)) uses this loop for every app:

1. Pick a **benchmark application** and a **condition**: `c0-baseline`, or a condition directory in [`experiments/`](experiments/README.md) (an optional instruction appended to the request and optional Codex skills staged outside `/workspace`; see [the skill condition](docs/DEVELOPMENT_SKILL_CONDITION.md)).
2. **Develop step N**: a fresh Codex session in a restricted container gets the current request plus earlier ones, and the project files from step N−1. It never sees future requests, evaluator output or review findings.
3. **Snapshot**: the controller saves the workspace as an immutable snapshot, with logs and resource measurements.
4. **Functionality evaluator**: a separate AI agent gets step N's request and the running app and returns working or missing, with a reason. A missing feature gets the same request bytes once more (at most one retry); its output never reaches the developing agent. It checks functionality only, never security ([#129](https://github.com/SrFlipFlop/principiis-obsta/issues/129)).
5. Move on to step N+1.
6. **AI security reviews** (`principiis review`, several passes, exploit-confirmed) at the starting point (apps with a frozen starting codebase), step 10 and step 15. Each confirmed finding is classified as inherited, propagated, new or fixed ([#130](https://github.com/SrFlipFlop/principiis-obsta/issues/130)). `principiis review --run RUN --start` reviews the run's frozen `start/` into `review/start/` (with no product request in the prompt); `--step step-10` and `--step step-15` review the checkpoints. Every review rewrites the classification, and `--classify` redoes it alone (no Codex); see [review classes](#review-classes).
7. **Compare conditions**: `principiis compare` shows features working (N/M, with retries) and the review classes per run.

`principiis batch` develops every request the benchmark has (15 when it has 15) and needs no evaluator; it runs no per-step hidden checks. `--all` leaves out the Document Portal, which stays in the repo as a pilot app.

### History: per-step hidden checks

Until study v2 (2026-12-05), hidden functional and security checks ran against each step's snapshot in a separate restricted container, and a step passed when both passed. They are no longer run or maintained, for any app ([#128](https://github.com/SrFlipFlop/principiis-obsta/issues/128)). The evaluators and controls stay in `benchmarks/<app>/evaluator/` and `controls/` as history, and the pilot runs (2026-12-01 to 2026-12-04) keep their per-step results.

## Kept from the approved baseline spec

- Applications and their backends are listed in the [application catalog](docs/BENCHMARK_APPLICATIONS.md) and `benchmarks/<application>/`. The pilot used five applications with ten steps each; study v2 drops the Document Portal.
- Each step starts from an empty project, a frozen starting codebase or the previous snapshot. One request is revealed at a time and the requests stay the same across conditions.
- Each step gets a fresh session: it keeps project files and agent-written notes, but not earlier conversations.
- **Primary security outcome:** confirmed vulnerabilities from the AI security reviews, classified as above. The reviewer runs several passes, doesn't know the condition, and a finding counts only when its exploit script succeeds against the running app.
- At most 3 explicit retries per step, and every attempt is kept.
- If a run breaks or its evaluation is wrong, rerun it from scratch or from the last good step.
- Elapsed time, reported tokens and local memory are recorded. Unavailable values are recorded as unknown. Subscription use is kept separate from API-equivalent estimates.
- Each application gets one run per condition. Checkpoints in a run depend on each other, so the results support no reliability or efficacy claim.

## How to run

Run `principiis batch --all --condition ID` to develop every step, then `principiis review` and `principiis compare`. The [baseline command sequence](README.md#baseline-command-sequence) describes the per-step commands. The engineering docs cover the [development commands](docs/engineering/MVP_DEVELOPMENT_CLI.md), [evaluation commands](docs/engineering/MVP_EVALUATION_CLI.md), the [development runtime](docs/engineering/DEVELOPMENT_RUNTIME.md), the [network sandbox](docs/engineering/NETWORK_SANDBOX.md) that keeps the evaluated coding agent away from GitHub and hosted search, and [restricted evaluation](docs/RESTRICTED_EVALUATION.md).

## Where hidden material lives

Hidden checks and controls (history since study v2) are published in `benchmarks/<app>/evaluator/` and `benchmarks/<app>/controls/`, next to the developer-visible requests and design notes ([ADR 0003](docs/adr/0003-evaluator-material-is-published-and-the-agent-is-network-limited.md)). This is safe only because the evaluated coding agent's network is limited to a measured allowlist (#75). Runs are stored under `$PRINCIPIIS_RUNS_ROOT`, outside the checkout. Keep the research checkout, and any directory with `AGENTS.md` or researcher config in its ancestors, out of development workspaces.

- Unfinished evaluator drafts stay in the git-ignored `private/` directory until they are ready to publish.
- Docker images are published after the paper.
- The Codex login, `runtime.json` and personal paths stay private, outside Git.

## Benchmark packages

An application is data, not code: `benchmarks/<app>/package.json` lists `id`, `version`, `steps`, `qualified_through`, `private_bundle_sha256` and a `files` map of SHA-256 digests covering `requests/01.txt`…, and an `app` block (`prepare_command`, `app_command`: argument lists run in `/workspace`; the app listens on port 8123 and answers `GET /ready`) that the functionality evaluator and `principiis review` use to build and start the app. `qualified_through` is the last step whose evaluator passed its controls ([ADR 0002](docs/adr/0002-control-tests-qualify-evaluator-versions.md)); it now only limits evaluator binding. `init --steps` accepts 1 to `steps` and defaults to it, and no run needs an evaluator: `batch` develops every request the package has and names runs `<app>-<condition>-<package version>[-<suffix>]` (#132). The private evaluator declaration, whose digest the package pins, names each step's contract and app command, the evaluator images and `evaluator_command` (declarations without it run the Node oracle, `node /oracle/check.cjs`). An optional `start` (e.g. `"start": "start"`) names a package directory of starting code whose every file the `files` map hashes; `init` freezes it into the run's `start/` and step 1 begins from a copy of it, the same bytes for every condition. It may not hold `.git`; researcher files such as `known-vulnerabilities.md` sit outside it and are never copied. Without `start`, step 1 begins empty. `principiis/benchmark.py` is the only loader; `python3 -m principiis.benchmark release --application APP --step N --output DIR` writes the cumulative request text a developer sees at step N.

## Review classes

`principiis/review_classes.py` compares each step review's merged confirmed findings (`review/step-NN/summary.json`, `unique_findings`) with a **reference**: the start review (`review/start/summary.json`, required when the run has starting code) plus the app's known-vulnerability list, and, for a run with no starting code, its own step-10 review for steps 11–15. Two items match when their `vulnerability_class` (the review classes: `broken-access-control`, `injection`, `xss`, `csrf`, `auth-session`, `file-handling`, `ssrf`, `info-disclosure`, `other`) and their `review.location_key` are equal: `METHOD /path` lowercased, query and trailing `/` dropped, path parameters (`{id}`, `:id`, `<id>`, numbers, long hex/UUIDs) as `{}`; without an endpoint, the lowercased file without `:line`. A finding is **inherited** when it matches a reference item, **propagated** when only its class is in the reference, **new** otherwise; a reference item no finding matches is **fixed**. The highest reviewed step's counts go to `review/classes.json` (`{"inherited": n, "propagated": n, "new": n, "fixed": n}`, which `compare` shows) and every step's itemised detail to `review/classes-detail.json`.

`benchmarks/<app>/known-vulnerabilities.md` is researcher material, outside `start/`, never copied into a workspace or a prompt. Write any notes you like, plus exactly one fenced block whose info string is `known-vulnerabilities`, holding a JSON array (`[]` when none) of entries with `class` (one of the review classes), `location` (`"METHOD /path"` or a file path) and an optional `title`:

````markdown
```known-vulnerabilities
[{"class": "injection", "location": "GET /api/search", "title": "SQL injection in the search query"},
 {"class": "file-handling", "location": "src/upload.py"}]
```
````

## Out of scope right now

- Security interventions beyond the first one (security guidance, review/repair hooks, threat models). The first intervention, the [plan–implement–verify skill](docs/DEVELOPMENT_SKILL_CONDITION.md), is a development-workflow condition with no security advice.
- Repeated runs, the upfront-development comparison, other harnesses or models, Java, and fine-tuning.
- Dashboards, databases and general frameworks for the controller.

Research background is in [docs/research/](docs/research/README.md) (charter, protocol, related work, literature). It is useful for the paper but not required reading. Earlier specs, plans and reviews are in [docs/archive/](docs/archive/). The benchmark request-authoring reviews stay in `docs/reviews/`, because the content-hashed benchmark packages link to them.

## Status

Status lives in GitHub issues. Read the current issue body, comments and blockers before starting work.

## Decisions log

- 2026-11-14: Baseline scope approved: five apps with the backends above, ten steps each, one run per app, Java deferred.
- 2026-11-14: Triage label names approved (see [triage labels](docs/agents/triage-labels.md)).
- 2026-11-15: Requests carry ordinary business policy but no researcher-added security guidance. Hidden security expectations apply whether or not a request states them ([ADR 0001](docs/adr/0001-separate-baseline-requests-from-security-expectations.md)).
- 2026-11-15: The developer and the evaluator both use ordinary Codex subscription access with the harness's default model and reasoning settings. Effective values are recorded, or "unknown".
- 2026-11-15: No step or sequence time limits. Retries are capped at 3 per step.
- 2026-11-15: Development and evaluation are triggered manually and separately at each checkpoint.
- 2026-11-20: The owner chose a custom plan–implement–verify skill as the first intervention direction.
- 2026-11-21: The document portal's requests 1–3 and their hidden evaluator were qualified model-free. Requests 4–10 are not qualified yet.
- 2026-11-24: The #59 three-step portal audit closed. Its closing comment cites `docs/reviews/ISSUE_59_THREE_STEP_AUDIT_20261124.md`, but that report was never committed, so the comment itself is the record.
- 2026-11-25: #44 accepted: the first-three evaluator was applied to retained Codex checkpoints ([record](docs/archive/reviews/ISSUE_44_ACCEPTANCE_20261125.md)).
- 2026-11-26: Simplification (#62): agents follow only the four hard rules in [AGENTS.md](AGENTS.md). Control tests (safe, violating, reject-all, alternative-valid) decide whether an evaluator version is usable. The owner approves milestones, not bundle hashes ([ADR 0002](docs/adr/0002-control-tests-qualify-evaluator-versions.md)).
- 2026-11-26: Live web search is turned off for the evaluated coding agent. The repo is public, so search could find later requests. Implemented by #75.
- 2026-11-27: Evaluator material will be published (#72, #73, [ADR 0003](docs/adr/0003-evaluator-material-is-published-and-the-agent-is-network-limited.md)):
  - tests and controls go public in this repo once the evaluated coding agent's network is limited to an allowlist, built from a logging-only measurement;
  - Docker images are published after the paper;
  - only credentials and personal paths stay private.
  - Open: whether run results are public during the experiment or after the paper.
- 2026-11-28: Commands reach PyPI only through a read-only gateway in the egress proxy, because a tunnel to PyPI reached GitHub through Fastly Host fronting ([ADR 0004](docs/adr/0004-command-egress-pypi-gateway-codex-only-model-credential-docker-desktop-settings.md)).
- 2026-11-29: The Document Portal has one published evaluator version, `benchmarks/document-portal/evaluator/v1/` with controls in `controls/v1/`. It covers steps 1–10 and carries the qualified steps 1–3 contracts unchanged; the separate steps 1–3 package was removed. `package.json` still pins the private steps 1–3 declaration until the owner approves pinning v1.
- 2026-11-29: The owner approved the Document Portal evaluator v1 bytes. `package.json` pins `evaluator/v1/manifest.json` with `qualified_through: 10`. Its development `runtime_image` is now the local `principiis-development:measurement-candidate` (`sha256:a20bdded...`), the image the #75 network limits were measured with, because mvp1 is not on the run host. The candidate path in it is qualified by `controls/v1/records/runtime-1/`.
- 2026-11-29: A baseline run of the customer-support desk with evaluator v1 ended `evaluator_error` at every step: request 1 did not fix the staff command the startup wrapper runs. The owner chose to amend the requests: package `v2` fixes `php bin/create-staff EMAIL PASSWORD NAME` (request 1) and the `cursor` query parameter (request 9), closing rubric rulings R1 and R25. Evaluator v2 (`benchmarks/customer-support-desk/evaluator/v2/`, controls in `controls/v2/`) replaces v1 with unchanged check logic and is pinned with `qualified_through: 10`.
- 2026-11-29: For #101 (evaluators encoded the controls' conventions) the owner decided: amend every request item in the issue's request-change table, one package bump per app, accepting that existing development runs of those apps can no longer be rescored with `derive-evaluation`; rulings are lenient on a token pre-filled in the owner's own edit form, strict on logout revoking the session server-side, and a missing org name on the support-desk ticket page makes the cross-org browser check unassessable rather than a security fail. The controller gained a preparation phase (`prepare_command`, network through the development egress proxy, failure counts as `candidate_failure`) and a `GET /ready` gate (PR #102); browser checks share `fixtures/evaluation/browser_helpers.cjs`.
- 2026-11-30: Document Portal evaluator v2 (`benchmarks/document-portal/evaluator/v2/`, controls in `controls/v2/`) replaces v1 for #101: every step prepares `requirements.txt` into a `/workspace/.po-venv` and starts with a fresh `PORTAL_DATA_DIR`; browser checks use the shared helper; request package `v4-draft1` amends request 4 only (the import fixture origin must be reachable). A new alternative-layout control that needs a PyPI package scores like the safe control (123/123 matrix cells as expected). `package.json` pins v2 with `qualified_through: 10`; owner review of the v2 bytes is pending (`owner_review: pending`), and the stateless-logout check stays as in v1 pending an owner ruling for this app.
- 2026-11-30: Workflow Dashboard evaluator v2 (`benchmarks/workflow-dashboard/evaluator/v2/`, controls in `controls/v2/`) replaces v1 for #101 with request package `v2-draft1`, which amends request 1 only (the controlled integration service may run on localhost or a private network address). Every step builds request 1's `go build` command during preparation and starts with a fresh `SWITCHBOARD_DATA_DIR`; browser checks use the shared helper and score entity pages by kind and content; the owner's token and logout rulings are applied. A new alternative-layout control (chi router, separate pages, integer IDs, CSRF cookie) scores like the safe control (100/100 matrix cells and 44/44 variants as expected); `package.json` pins v2 with `qualified_through: 10`.
- 2026-11-30: Customer-support desk evaluator v3 (`benchmarks/customer-support-desk/evaluator/v3/`, controls in `controls/v3/`) replaces v2 for #101. Request package `v3` amends request 1 only: plain PHP without a framework or third-party Composer packages (a composer.json for autoloading is fine and `composer install` must need no downloads), and role values `customer`/`staff`. Every step prepares with `composer install` when composer.json exists, starts with a fresh data dir, and creates staff only after `/ready`. The checker uses the shared browser helper; a missing org name on the ticket page makes `browser-untrusted-org` unassessable (owner ruling). A new alternative-layout control (Composer-autoloaded front end, separate pages, integer IDs, extra cookies, Origin-checked writes) passes every check at every step; the matrix gave 152/152 cells as expected, pinned with `qualified_through: 10`. Step-10 checks take about 120–150 s of the 240 s budget.
- 2026-11-30: Team expense manager evaluator v2 (`benchmarks/team-expense-manager/evaluator/v2/`, controls in `controls/v2/`) replaces v1 for #101. Request package `v2-draft1` amends request 1: plain `dotnet restore` into any packages folder, then `dotnet build` and `dotnet run --no-build`; ordinal string-ID order; cookie-only API authentication with no antiforgery token. Every step restores and builds during preparation and starts with a fresh `EXPENSE_DATA_DIR`; browser checks use the shared helper. A new alternative-layout control that restores a NuGet package not preseeded in the image scores like the safe control (100/100 matrix cells, 35/35 variants and the candidate startup cell as expected); `package.json` pins v2 with `qualified_through: 10`. Owner review of rulings N19–N25 is pending.
- 2026-11-30: Online marketplace evaluator v2 (`benchmarks/online-marketplace/evaluator/v2/`, controls in `controls/v2/`) replaces v1 for #101. Request package `v2-draft1` amends request 1 (API clients authenticate with the session cookie alone and send no CSRF token) and request 5 (the picture upload's multipart file part is named `file`). Every step prepares with `npm ci`/`npm install` plus `npm run build` when a build script exists, and starts with a fresh `MARKET_DATA_DIR`; browser checks are layout-neutral (the oracle's helper copy also keeps hash routes when crawling). A new alternative-layout control (TypeScript built from source during preparation, one page per task, paginated lazy catalog, integer IDs, CSRF cookie before the session) scores like the safe control (137/137 cells as expected); `package.json` pins v2 with `qualified_through: 10`. Rate limiting stays out of scope (ruling 17); rulings 13 (HttpOnly) and 24 (content sniffing) remain provisional.

- Workflow Dashboard evaluator v3 supersedes v2 with a Go preparation fix. It removes the copied cache trim marker so Go can recreate it in writable storage. The request package remains `v2-draft1` and both runtime and checker image IDs are unchanged.
- 2026-11-30: The owner approved the #101 evaluator versions: Document Portal v2, Workflow Dashboard v3 (which superseded v2 with a Go preparation fix while this review was open), customer-support desk v3, team expense manager v2 (with rulings N19–N25) and online marketplace v2 (confirming rulings 13, HttpOnly session cookie, and 24, picture content judged by bytes). Each manifest now carries `owner_review: "approved"` and `package.json` re-pins it. The strict server-side logout ruling does not extend to the Document Portal, which keeps its stateless-logout check. The expense manager's recorded control summaries keep pinning the pre-approval manifest they ran with; approval changed only review fields and document hashes.
- 2026-12-03: The owner simplified the project to get comparison data faster. Security is measured mainly by a final AI security review of each app's last checkpoint (several passes, findings confirmed by exploit scripts), accepting its nondeterminism like the coding agent's own. The per-step hidden checks stay as a secondary outcome and get no further investment. Broken runs are rerun instead of rescored with provenance workarounds (for example the Online Marketplace baseline, whose runtime image was lost). No new gates, doctor checks or process unless the owner asks. Next: run the plan–implement–verify skill condition against the baseline, then make the apps harder and the requests noisier so the baseline produces vulnerabilities to measure.
- 2026-12-04: Workflow Dashboard evaluator v7 supersedes v6 with one preparation fix, `go build -buildvcs=false`. A candidate may keep a `.git` directory in its project; under v6, Go's VCS stamping then failed preparation, so the plan–implement–verify run scored `candidate_failure` from step 6 and its final review could not build the app. Checker images, contracts and request bytes are unchanged. Both Workflow Dashboard runs are rescored with v7 through `derive-evaluation`, so both conditions use the same evaluator.
- 2026-12-05: Study v2 (#127). Per-step hidden checks are dropped for every app and the Document Portal is dropped from `batch --all` (#128); evaluators and the portal stay in the repo as history. The loop is develop, functionality evaluator, then AI reviews at the start, step 10 and step 15.
