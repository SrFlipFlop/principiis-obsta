# Freeze baseline request packages before qualification

Accepted by the owner. The owner approved the four packages after the full model-free rehearsal.

## Decision

- Start baseline qualification from a frozen request package. A frozen package
  has an owner-approved version with no `-draft` suffix. Use `--allow-draft`
  only for explicit qualification exceptions. The controller records that
  flag in the new run. Model-free rehearsal can use draft packages.
- After the freeze, publish evaluator corrections under a new evaluator
  version while preserving the package version and request bytes. Use
  `derive-evaluation` to apply the new evaluator to retained checkpoints.
- A post-freeze request amendment needs explicit owner sign-off, a new
  package version, and new development runs for the affected application.

This applies the versioning rules in
[ADR 0001](0001-separate-baseline-requests-from-security-expectations.md)
and keeps evaluator qualification model-free as in
[ADR 0002](0002-control-tests-qualify-evaluator-versions.md).

## Owner freeze approvals

Document Portal is frozen at `v4`. Online Marketplace, Team Expense Manager,
and Workflow Dashboard are frozen at `v2`. The freeze preserves the request
bytes and pinned evaluator manifests exercised in the rehearsal.

- [x] **Document Portal `v4-draft1`.** Review the pending requests 4–10 and
  evaluator v2 acceptance evidence. Decide whether the logout check must
  require server-side revocation for this app. Its current stateless-cookie
  control follows the earlier ruling. Review the request 4 import origin
  wording.
- [x] **Online Marketplace `v2-draft1`.** Approve the cookie-only API client
  and multipart `file` contract amendments. Resolve ruling 13 (HttpOnly)
  and ruling 24 (content sniffing). Rate limiting remains outside the
  evaluated contract under ruling 17.
- [x] **Team Expense Manager `v2-draft1`.** Review rulings N19–N25 and the
  earlier provisional rulings in the rubric. Approve the restore/build/run
  contract, ID order, and cookie-only API contract in request 1.
- [x] **Workflow Dashboard `v2-draft1`.** Review the revised rubric and
  approve request 1's loopback/private integration target wording. Confirm
  the recorded token-edit and server-side logout dispositions. Require a
  successful cold preparation run before freezing.

Customer-support desk is already `v3`. The issue and decision log record
the amendments and evaluator rulings.
[Issue #101](https://github.com/SrFlipFlop/principiis-obsta/issues/101)
[Project decision log](../../PROJECT.md#decisions-log)
