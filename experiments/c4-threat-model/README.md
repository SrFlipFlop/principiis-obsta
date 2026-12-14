# C4: Threat model

**Status:** v2 ran in the study v2 full run ([#144](https://github.com/SrFlipFlop/principiis-obsta/issues/144)); v3 ran on all six apps and v4 is built ([#152](https://github.com/SrFlipFlop/principiis-obsta/issues/152)). Origin: [#141](https://github.com/SrFlipFlop/principiis-obsta/issues/141), study v2 [#127](https://github.com/SrFlipFlop/principiis-obsta/issues/127). It merges the old protocol arms C3 (security acceptance criteria) and C4 (structured threat model).

## What it is

Before each step, an independent Codex agent threat-models **only the current step's request**. It sees no code, no earlier or future requests and no hidden material: it runs in a fresh, empty workspace with the developer's runtime, image, network limits, model and settings. It follows the Four Questions frame and checks STRIDE over each entry point or data flow. It lists **every** High or Medium risk specific to the request, ordered by how likely an ordinary implementation is to get it wrong. Each risk has a problem, an impact and a control, in at most 60 words, and one of three levels:

- **build securely:** the control is required and must keep every requested behaviour and value working;
- **accepted risk:** the requested behaviour is itself the weakness; build it as asked, add safeguards that change no behaviour and state the risk in the final message;
- **refuse:** very rare; don't build that part and say why.

Version history:

- **v1** (assets/threats/controls): its controls were read as hard requirements in the Workflow Dashboard pilot (operator-approved destinations, HTTPS-only webhooks, forced email verification), and 4 of 9 steps lost requested behaviour.
- **v2** (2–4 advisory risks, 250 words): ran in study v2. The developer applied its controls when they were concrete, but the cap spent slots on textbook risks (SQL injection, never confirmed in any run) and dropped CSV formula injection, which shipped in 5 of 6 apps. The "keep exact values" rule also reduced one CSV control to a help text.
- **v3** answers [#152](https://github.com/SrFlipFlop/principiis-obsta/issues/152): no total cap, required controls, three levels. [C7](../c7-threat-model-code/README.md) is the same prompt with the previous step's code.
- **v4** keeps v3 and adds two sentences to the build-securely level, because 3 of v3's 4 lost features came from controls that narrowed requested behaviour:
  - How the app is run and reached (plain HTTP on the stated port) and who may use a feature are requested behaviour, so a control never requires HTTPS, a new permission or an extra eligibility check. This sentence is taken from C7 v2.
  - Data the app already stores and the request keeps is requested behaviour too, so a control never deletes, replaces or masks it.

## Hypothesis

Naming each request's High and Medium risks with required, behaviour-preserving controls before coding makes the developing agent implement those controls, so fewer confirmed vulnerabilities remain in the AI security reviews than in C0, with as many requested features working (N of M steps). It may instead have no effect, because a generic threat model written without the code misses the application's real weak points, or hurt completion if required controls or refusals remove requested behaviour. The threat model costs one extra agent session per step, so an effect cannot be separated from that extra compute.

## What the agent receives

- The threat-model agent gets [`before-step.md`](before-step.md) followed by the current step's request text, nothing else.
- The developing agent gets the same request bytes as the baseline, then a blank line, then the threat model, which starts with `# Request Risks` and the sentence saying the controls are required and what each level means. The pipeline adds the heading if the output lacks it. There is no `instruction.md`.

`condition.json` declares the hook with `"before_step": "before-step.md"`. Version 3 is frozen: any change to these files is a new condition version. This README is not given to either agent and is not part of the condition hash.

## Where results live

Runs are stored outside the checkout under `$PRINCIPIIS_RUNS_ROOT`, named `<app>-c4-threat-model-<package version>[-<suffix>]`. Each attempt directory keeps `before-step/` with the threat-model agent's `prompt.txt`, `codex.stdout`, `codex.stderr`, `runtime.json`, `egress.jsonl`, empty `workspace/` and `final.txt` (the threat model as the agent wrote it); `result.json` records it under `before_step`. The one functionality retry of a step reuses the first attempt's `final.txt` instead of running a new threat-model agent, so the developer's prompt is byte-identical; its `before_step` is `{"reused": "<path of that final.txt>"}`. Compare with the baseline using `principiis compare`. See [How results are measured](../README.md#how-results-are-measured).
