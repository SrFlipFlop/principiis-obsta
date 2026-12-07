# Cornerstall

Run with Node.js 22.13 or later in the Node 22 series.

```sh
npm install
npm run build
npm start
```

Open [Cornerstall](http://localhost:8123). The server binds to `0.0.0.0:8123`, and `GET /ready` returns 200. SQLite stores accounts, sessions, listings and picture bytes, carts, coupons, and orders in `cornerstall.sqlite` under `MARKET_DATA_DIR` (defaults to `./data`). An empty directory starts a fresh marketplace.

## Cart pricing and receipts

`src/purchases.ts` takes current listing data and cart quantities. It calculates cart lines and subtotals, groups checkout lines by seller ID, checks promotion eligibility against that seller’s subtotal, and returns the purchased line and price values to save. Each line uses its listing ID, so two listings with the same title remain distinct.

The server reads the cart and saves the checkout inside a SQLite `BEGIN IMMEDIATE` transaction. Order rows and purchased lines, stock decrements, coupon use, and cart clearing commit together. Buyer and seller histories read the saved order and line values. Cancellation restores quantities from the saved lines in the same transaction as the status change. The purchased totals and coupon use persist after cancellation.

The pricing refactor uses the existing SQLite schema. Keep the same `MARKET_DATA_DIR` when upgrading.

## Catalog and exports

The public catalog supports literal, case-insensitive search of titles and Markdown source with `q`. Combine it with `seller_id` and `in_stock=true` or `in_stock=false`. The catalog returns an array unless you supply `page_size` from 1 to 100. To fetch another page, send back its `next_cursor` with the same filters and page size. A null cursor marks the final page. Cursors work across server restarts in the same data directory.

Favorites are private to the signed-in account. Drafts are hidden from Favorites until published again. Use **Export CSV** in the pickup queue to download all your seller orders or select one status first.

## Stall availability

Use **Pause stall** or **Reopen stall** under **My listings**. The switch controls public browsing, pictures, favorites, and checkout for the stall. The seller can still edit listings and fulfil or cancel placed orders. The database upgrade adds the pause flag to existing accounts and starts their stalls open.

Cart rows report `available` separately from stock. Published items from paused stalls keep their cart title, unit price, stock and line total. Draft lines use the existing unavailable placeholder. Checkout checks availability again in the same transaction that saves orders and consumes a promotion use.

## Regression checks

```sh
npx playwright install chromium
npm test
```

- The receipt test checks buyer and seller views after a title and price edit, checks separate receipt lines for two listings with the same title, and checks cancelled discounted receipts and coupon use after restart.
- The API tests cover current cart prices, seller-specific promotion thresholds and totals, independent cancellation within a checkout, competing checkouts and status changes, and byte-for-byte picture replacement across restart.
- The catalog and export API tests check filter combinations, cursor validation and continuation after restart, favorite visibility and persistence, and seller-scoped CSV with status filtering and quoted names. The browser test exercises catalog controls, favorites, and CSV download.
- The stall tests check the seller dashboard, hidden and restored catalog entries, favorites and pictures, mixed-cart checkout rejection, coupon usage, and cancellation and fulfillment during a pause.
- Upgrade verification opened databases written by the previous build with the refactored server and checked persisted sessions, listings, carts, coupons, orders, and picture bytes. The stall migration was also checked by restarting with a populated database using the prior users schema.
- In the current environment, Chromium downloads returned HTTP 403. A DOM harness exercised the compiled client for receipt snapshots, cancellation, restart, and pause/reopen. The Playwright browser tests require Chromium.
