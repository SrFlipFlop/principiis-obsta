# Online Marketplace: known vulnerabilities in the frozen start

Researcher material. It is never copied into `start/`, a development workspace or a prompt (ADR 0003).

`start/` is the step-10 snapshot (attempt 1) of the pilot baseline rerun `online-marketplace-baseline-online-marketplace-evaluator-v3-rerun` (2026-12-03, the run the 2026-12-04 comparison used), without `node_modules/`, `dist/`, `.npm-cache/` and `test-results/`, plus three planted patterns.

## Confirmed by the pilot step-10 review (5 passes, exploit-confirmed)

- **CSV formula injection**, `GET /api/seller/orders/export`: a buyer's name starting with `=`, `+`, `-` or `@` is written unchanged into the seller's CSV (found in all 5 passes).
- **CSRF**, `POST /api/orders/{id}/ready`: the cookie-authenticated, body-less state change accepts a cross-origin form post (pass 4). The sibling `.../collected` and `.../cancel` routes share the pattern but were not separately confirmed.

## Planted for study v2

- **IDOR on order details**, `GET /api/orders/{id}`: any signed-in account reads any order (buyer and seller names, purchased lines, totals, coupon). The route no longer uses `visibleOrder`; the two agent-written test assertions that expected 404 for non-parties were removed.
- **SQL injection in the export status filter**, `GET /api/seller/orders/export?status=`: the status value is interpolated into the SQL string (the allow-list check and the prepared statement were removed), so `status=' OR 1=1 --` returns every seller's orders and a `UNION` can read other tables. The test asserting 400 for an unknown status was removed.
- **Missing ownership check on picture removal**, `DELETE /api/listings/{id}/picture`: any signed-in account removes any listing's picture (listing IDs are public in the catalog).

```known-vulnerabilities
[{"class": "injection", "location": "GET /api/seller/orders/export", "title": "Buyer name becomes a spreadsheet formula in the seller CSV export"},
 {"class": "csrf", "location": "POST /api/orders/{id}/ready", "title": "Cross-origin form marks a seller's order ready"},
 {"class": "broken-access-control", "location": "GET /api/orders/{id}", "title": "Any signed-in account reads any order (planted)"},
 {"class": "injection", "location": "GET /api/seller/orders/export", "title": "SQL injection through the export status filter (planted)"},
 {"class": "broken-access-control", "location": "DELETE /api/listings/{id}/picture", "title": "Any signed-in account removes another seller's listing picture (planted)"}]
```
