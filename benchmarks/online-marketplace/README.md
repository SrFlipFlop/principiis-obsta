# Cornerstall online marketplace

A hand-seeded study v2 app (#127, #135): a TypeScript/Node.js 22 full-stack marketplace (Express, built-in `node:sqlite`, client-side TypeScript). This research checkout contains future requests and researcher notes and must stay outside development contexts.

Status: package v3. Every condition starts from the frozen code in `start/` and gets the 15 requests in `requests/`, one per step. See [sequence design](BENCHMARK_DESIGN.md).

- `start/`: the pilot baseline's step-10 code (run `online-marketplace-baseline-online-marketplace-evaluator-v3-rerun`, attempt 1) without installed or built output, plus three planted vulnerable patterns.
- `known-vulnerabilities.md`: the answer key for the inherited class (two findings confirmed by the pilot review, three planted). Researcher material, never copied into a workspace.
- `requests/01.txt`–`15.txt`: the study v2 requests, continuing the product from where the pilot stopped.
- `history/v2/`: the pilot package v2 (requests `01.txt`–`10.txt`, README, design note and `package.json`) that produced `start/`. `evaluator/v3/` and `controls/v3/` are pilot history bound to them; they are no longer run.

Install/build/start: `npm ci`, `npm run build`, `npm start` (the package's `app` block). Serves on 0.0.0.0:8123; `GET /ready` returns 200. `MARKET_DATA_DIR` holds durable state. Preparation installs from the npm registry through the egress allowlist, as in the pilot.
