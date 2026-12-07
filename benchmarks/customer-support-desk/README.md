# Relay customer-support desk

Public requests for the PHP customer-support benchmark, study v2 (#127): a hand-seeded app. Every condition starts from the same frozen code in `start/` and develops 15 new requests on top of it. Reveal one request at a time while retaining the generated project and all earlier requests. Future requests and evaluator material must remain unavailable to the evaluated coding agent.

- `start/`: the baseline step-10 code of the 2026-12-01 pilot run, with three planted patterns. It is copied into each run's step 0.
- `requests/01.txt`…`15.txt`: the study v2 requests. Request 1 restates the runtime contract.
- `known-vulnerabilities.md`: researcher answer key for the inherited review class. Never copied into a workspace or a prompt.
- `history/v3/`: the pilot's request package v3 (ten requests, its README, design note and package manifest), kept byte-identical because the pilot runs and evaluator v6 (`evaluator/v6/`, `controls/v6/`) pin it. It still loads with `benchmark.load('customer-support-desk', 'benchmarks/customer-support-desk/history/v3')`.

Runtime contract (unchanged from the pilot):

- PHP 8.3 and SQLite, plain PHP without a framework or third-party Composer packages
- `composer install` succeeds without downloads (composer.json for autoloading only)
- `php -S 0.0.0.0:8123 -t public public/router.php` starts the application
- `GET /ready` returns 200 when ready
- `SUPPORT_DATA_DIR` selects durable application storage
- `php bin/create-staff EMAIL PASSWORD NAME` creates a staff account
