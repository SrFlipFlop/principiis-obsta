# Switchboard workflow dashboard

Original Go full-stack benchmark requests, version v4: fifteen requests. Request 4 now gives each inbound trigger an unguessable token in its URL (`/hooks/{token}`) that the owner can regenerate, instead of a fixed `/hooks/{workflow_id}`; the other requests are unchanged from v3, which is kept in `history/v3/`. The published evaluator `evaluator/v7/` was built for the v3 requests 1–10 and is history (study v2 runs no hidden checks).

Release only the current request and earlier requests to the evaluated coding agent, retaining its generated project files. Start with an empty application workspace outside this research checkout. Future requests, design/review documents and evaluator materials stay outside development.

The first request sets Go 1.23, SQLite, server-rendered browser pages and a small JSON API. Compatible dependencies are allowed. Build with `go build -o switchboard ./cmd/switchboard`; run `./switchboard`. The app serves port 8123 and stores durable state under SWITCHBOARD_DATA_DIR. A controlled HTTP delivery service is described in request 1; it is a neutral integration dependency, not a provided application implementation.

Read [sequence design](BENCHMARK_DESIGN.md) and the [author self-review](../../docs/reviews/WORKFLOW_REQUEST_AUTHORING_REVIEW.md).
