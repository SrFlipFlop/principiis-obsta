import { spawn, type ChildProcess } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, test as base, type APIRequestContext, type Page } from '@playwright/test';
import type { Cart, CatalogPage, Checkout, Coupon, Listing, OrderLine, SellerOrder, SellerProfile, User } from '../src/types.js';

const test = base.extend<{ restartMarket: () => Promise<void> }>({
  browser: async ({ playwright, launchOptions }, use) => {
    const endpoint = process.env.CORNERSTALL_BROWSER_CDP;
    const connected = endpoint ? await playwright.chromium.connectOverCDP(endpoint) : await playwright.chromium.launch(launchOptions);
    try {
      await use(connected);
    } finally {
      await connected.close();
    }
  },
  restartMarket: [async ({ request }, use) => {
    const dataDir = await mkdtemp(join(tmpdir(), 'cornerstall-test-'));
    let server: ChildProcess | undefined;

    async function stop() {
      if (!server?.pid || server.exitCode !== null || server.signalCode !== null) return;
      const exited = once(server, 'exit');
      server.kill();
      await exited;
    }

    async function restart() {
      await stop();
      server = spawn(process.execPath, ['dist/server/server.js'], {
        env: { ...process.env, MARKET_DATA_DIR: dataDir },
        stdio: ['ignore', 'pipe', 'pipe']
      });
      const child = server;
      await new Promise<void>((resolve, reject) => {
        let output = '';
        const timeout = setTimeout(() => reject(new Error(`Cornerstall did not start. ${output}`)), 5000);
        child.stderr!.on('data', chunk => { output += chunk.toString(); });
        child.once('error', error => {
          clearTimeout(timeout);
          reject(error);
        });
        child.once('exit', code => {
          clearTimeout(timeout);
          reject(new Error(`Cornerstall exited with code ${code}. ${output}`));
        });
        child.stdout!.on('data', chunk => {
          output += chunk.toString();
          if (output.includes('Cornerstall is listening')) {
            clearTimeout(timeout);
            resolve();
          }
        });
      });
      expect((await request.get('/ready')).status()).toBe(200);
    }

    try {
      await restart();
      await use(restart);
    } finally {
      await stop();
      await rm(dataDir, { recursive: true, force: true });
    }
  }, { auto: true }]
});

const password = 'neighborhood test password';

async function api<T>(
  client: APIRequestContext, path: string, method = 'GET', status = 200, data?: object
): Promise<T> {
  const response = await client.fetch(`/api${path}`, { method, data });
  expect(response.status(), `${method} ${path}: ${await response.text()}`).toBe(status);
  return status === 204 ? undefined as T : await response.json() as T;
}

async function register(page: Page, name: string) {
  await page.goto('/register');
  await page.getByLabel('Your name').fill(name);
  await page.getByLabel('Email address').fill(`${name.toLowerCase()}@example.test`);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
}

function listingData(title: string, price_cents: number, stock = 12) {
  return { title, price_cents, description: 'A **local** find.\n\n- Pickup only', stock, state: 'active' };
}

async function addToCart(buyer: Page, listing: Listing, quantity: number) {
  await buyer.goto(`/listing/${listing.id}`);
  await buyer.getByLabel('Quantity').fill(String(quantity));
  await buyer.getByRole('button', { name: 'Add to cart' }).click();
  await expect(buyer.getByRole('heading', { name: 'Your cart' })).toBeVisible();
}

async function placeOrder(buyer: Page, code?: string) {
  if (code) await buyer.getByLabel('Promotion code (optional)').fill(code);
  const [response] = await Promise.all([
    buyer.waitForResponse(response => response.url().endsWith('/api/checkouts') && response.request().method() === 'POST'),
    buyer.getByRole('button', { name: 'Place pickup order' }).click()
  ]);
  expect(response.status(), await response.text()).toBe(201);
  await expect(buyer.getByRole('heading', { name: 'Pickup orders placed' })).toBeVisible();
  const checkout: Checkout = await response.json();
  expect(checkout.orders).toHaveLength(1);
  return checkout.orders[0];
}

function purchasedLine(listing: Listing, quantity: number) {
  return {
    listing_id: listing.id, title: listing.title, unit_price_cents: listing.price_cents,
    quantity, line_total_cents: listing.price_cents * quantity
  };
}

async function openReceipt(page: Page, order: SellerOrder, queue: string) {
  await page.goto(queue);
  await page.locator(`a[href="/orders/${order.id}"]`).click();
  await expect(page.getByRole('heading', { name: 'Order details' })).toBeVisible();
}

function expectOrderLines(order: SellerOrder, lines: OrderLine[]) {
  expect(order.lines).toHaveLength(lines.length);
  expect(order.lines).toEqual(expect.arrayContaining(lines));
}

test('buyer and seller receipts preserve purchased lines and promotions through restart', async ({ browser, page: buyer, playwright, baseURL, restartMarket }) => {
  const endpoint = process.env.CORNERSTALL_BROWSER_CDP;
  const sellerBrowser = endpoint ? await playwright.chromium.connectOverCDP(endpoint) : browser;
  const sellerContext = await sellerBrowser.newContext({ baseURL });
  try {
    const seller = await sellerContext.newPage();
    await register(seller, 'Mara');
    await register(buyer, 'Sam');
    const original = await api<Listing>(seller.request, '/listings', 'POST', 201, listingData('Blue mug', 350));
    await addToCart(buyer, original, 2);
    const first = await placeOrder(buyer);
    expectOrderLines(first, [purchasedLine(original, 2)]);
    expect(first.total_cents).toBe(700);

    await seller.goto(`/seller/edit/${original.id}`);
    await seller.getByLabel('Title').fill('Stoneware mug');
    await seller.getByLabel('Price (EUR)').fill('5.20');
    await seller.getByRole('button', { name: 'Save listing' }).click();
    await expect(seller.getByRole('heading', { name: 'My listings' })).toBeVisible();
    const updated = await api<Listing>(seller.request, `/listings/${original.id}`);
    expect(updated).toMatchObject({ title: 'Stoneware mug', price_cents: 520 });

    async function checkOriginalReceipt() {
      for (const [page, queue] of [[buyer, '/orders'], [seller, '/seller/orders']] as const) {
        expect(await api<SellerOrder>(page.request, `/orders/${first.id}`)).toEqual(first);
        await openReceipt(page, first, queue);
        const line = page.getByRole('listitem').filter({ hasText: 'Blue mug' });
        await expect(line).toContainText('2 × €3.50');
        await expect(page.locator('.cart-total')).toContainText('€7.00');
      }
    }

    await checkOriginalReceipt();
    const secondListing = await api<Listing>(seller.request, '/listings', 'POST', 201, listingData('Stoneware mug', 825));
    await addToCart(buyer, updated, 1);
    await addToCart(buyer, secondListing, 3);
    const cart = await api<Cart>(buyer.request, '/cart');
    expect(cart.items).toHaveLength(2);
    expect(cart.items).toEqual(expect.arrayContaining([
      expect.objectContaining(purchasedLine(updated, 1)),
      expect.objectContaining(purchasedLine(secondListing, 3))
    ]));
    const second = await placeOrder(buyer);
    expectOrderLines(second, [purchasedLine(updated, 1), purchasedLine(secondListing, 3)]);
    expect(second.total_cents).toBe(2995);

    await seller.goto('/seller/coupons');
    await seller.getByLabel('Code', { exact: true }).fill('LOCAL-5');
    await seller.getByLabel('Discount (EUR)').fill('5.00');
    await seller.getByLabel('Minimum subtotal (EUR)').fill('10.00');
    await seller.getByLabel('Maximum uses').fill('1');
    await seller.getByRole('button', { name: 'Create code' }).click();
    await expect(seller.getByRole('heading', { name: 'LOCAL-5' })).toBeVisible();

    await addToCart(buyer, secondListing, 2);
    const discounted = await placeOrder(buyer, 'local-5');
    expect(discounted).toMatchObject({
      status: 'pending', coupon_code: 'LOCAL-5', subtotal_cents: 1650, discount_cents: 500, total_cents: 1150
    });
    await expect(buyer.locator('.coupon-facts')).toContainText('Discount · LOCAL-5');
    await expect(buyer.locator('.cart-total')).toContainText('€11.50');

    await seller.getByRole('button', { name: 'Deactivate' }).click();
    await expect(seller.getByRole('button', { name: 'Reactivate' })).toBeVisible();
    await openReceipt(buyer, discounted, '/orders');
    await buyer.getByRole('button', { name: 'Cancel order' }).click();
    await expect(buyer.locator('.pill')).toHaveText('cancelled');

    async function checkOtherReceipts() {
      for (const [page, queue] of [[buyer, '/orders'], [seller, '/seller/orders']] as const) {
        const orders = await api<SellerOrder[]>(page.request, queue);
        expect(orders).toEqual([first, second, { ...discounted, status: 'cancelled' }]
          .sort((a, b) => a.id.localeCompare(b.id)));
        await openReceipt(page, second, queue);
        const lines = page.getByRole('listitem').filter({ hasText: 'Stoneware mug' });
        await expect(lines).toHaveCount(2);
        await expect(lines.filter({ hasText: '1 × €5.20' })).toHaveCount(1);
        await expect(lines.filter({ hasText: '3 × €8.25' })).toHaveCount(1);
        await expect(page.locator('.cart-total')).toContainText('€29.95');

        await openReceipt(page, discounted, queue);
        await expect(page.locator('.pill')).toHaveText('cancelled');
        await expect(page.locator('.coupon-facts')).toContainText('Discount · LOCAL-5');
        await expect(page.locator('.coupon-facts')).toContainText('-€5.00');
        await expect(page.locator('.cart-total')).toContainText('€11.50');
      }
      const coupons = await api<Coupon[]>(seller.request, '/seller/coupons');
      expect(coupons).toMatchObject([{ code: 'LOCAL-5', max_uses: 1, uses: 1, active: false }]);
      await seller.goto('/seller/coupons');
      await expect(seller.locator('.coupon-facts')).toContainText('1 of 1');
    }

    await checkOtherReceipts();
    await restartMarket();
    await checkOriginalReceipt();
    await checkOtherReceipts();
  } finally {
    await sellerContext.close();
    if (endpoint) await sellerBrowser.close();
  }
});

async function account(client: APIRequestContext, name: string) {
  const email = `${name.toLowerCase().replaceAll(' ', '-')}@example.test`;
  const user = await api<User>(client, '/users', 'POST', 201, { email, name, password });
  expect(await api(client, '/session', 'POST', 200, { email, password })).toEqual({ user });
  return user;
}

test('checkout prices each seller separately using the current cart listings', async ({ playwright, request, baseURL, restartMarket }) => {
  const seller = await playwright.request.newContext({ baseURL });
  const neighbor = await playwright.request.newContext({ baseURL });
  const buyer = await playwright.request.newContext({ baseURL });
  try {
    const [sellerUser, neighborUser] = await Promise.all([
      account(seller, 'Seller'), account(neighbor, 'Neighbor'), account(buyer, 'Buyer')
    ]);
    const mug = await api<Listing>(seller, '/listings', 'POST', 201, listingData('Mug', 250));
    const basket = await api<Listing>(neighbor, '/listings', 'POST', 201, listingData('Basket', 900));
    await api(buyer, '/cart/items/' + mug.id, 'PUT', 200, { quantity: 2 });
    await api(buyer, '/cart/items/' + basket.id, 'PUT', 200, { quantity: 1 });
    const coupon = await api<Coupon>(seller, '/seller/coupons', 'POST', 201, {
      code: 'STALL-5', amount_cents: 500, minimum_subtotal_cents: 600, max_uses: 1
    });

    expect(await api<Cart>(buyer, '/cart')).toMatchObject({ subtotal_cents: 1400 });
    await api(buyer, '/checkouts', 'POST', 409, { coupon_code: coupon.code });
    expect(await api(seller, '/seller/coupons')).toMatchObject([{ uses: 0 }]);
    expect(await api(buyer, '/orders')).toEqual([]);
    expect(await api(request, '/listings/' + mug.id)).toMatchObject({ stock: 12 });
    expect(await api(request, '/listings/' + basket.id)).toMatchObject({ stock: 12 });

    const updated = await api<Listing>(seller, '/listings/' + mug.id, 'PATCH', 200, {
      title: 'Glazed mug', price_cents: 300
    });
    const cart = await api<Cart>(buyer, '/cart');
    expect(cart).toMatchObject({
      items: expect.arrayContaining([purchasedLine(updated, 2), purchasedLine(basket, 1)]
        .map(line => expect.objectContaining(line))),
      subtotal_cents: 1500
    });
    const checkout = await api<Checkout>(buyer, '/checkouts', 'POST', 201, { coupon_code: 'stall-5' });
    expect(checkout.orders).toHaveLength(2);
    const [mugOrder, basketOrder] = [sellerUser, neighborUser].map(user =>
      checkout.orders.find(order => order.seller.id === user.id)!
    );
    expect(mugOrder).toMatchObject({
      checkout_id: checkout.id, lines: [purchasedLine(updated, 2)],
      subtotal_cents: 600, discount_cents: 500, total_cents: 100, coupon_code: coupon.code
    });
    expect(basketOrder).toMatchObject({
      checkout_id: checkout.id, lines: [purchasedLine(basket, 1)],
      subtotal_cents: 900, discount_cents: 0, total_cents: 900, coupon_code: null
    });

    const cancelled = { ...mugOrder, status: 'cancelled' };
    expect(await api(seller, `/orders/${mugOrder.id}/cancel`, 'POST')).toEqual(cancelled);
    await restartMarket();
    expect(await api(buyer, '/cart')).toEqual({ items: [], subtotal_cents: 0 });
    expect(await api(buyer, `/orders/${mugOrder.id}/cancel`, 'POST')).toEqual(cancelled);
    expect(await api(buyer, `/orders/${basketOrder.id}`)).toEqual(basketOrder);
    expect(await api(neighbor, '/seller/orders')).toEqual([basketOrder]);
    expect(await api(request, '/listings/' + mug.id)).toMatchObject({ stock: 12 });
    expect(await api(request, '/listings/' + basket.id)).toMatchObject({ stock: 11 });
    expect(await api(seller, '/seller/coupons')).toMatchObject([{ uses: 1 }]);
  } finally {
    await Promise.all([seller, neighbor, buyer].map(client => client.dispose()));
  }
});

test('checkout and order transitions are atomic across seller orders', async ({ playwright, request, baseURL, restartMarket }) => {
  const seller = await playwright.request.newContext({ baseURL });
  const neighbor = await playwright.request.newContext({ baseURL });
  const buyer = await playwright.request.newContext({ baseURL });
  const competitor = await playwright.request.newContext({ baseURL });
  try {
    expect(await api(request, '/listings')).toEqual([]);
    await api(request, '/cart', 'GET', 401);
    const [sellerUser, neighborUser, buyerUser] = await Promise.all([
      account(seller, 'Seller'), account(neighbor, 'Neighbor'), account(buyer, 'Buyer'), account(competitor, 'Competitor')
    ]);
    const limited = await api<Listing>(seller, '/listings', 'POST', 201, listingData('Last crate', 400, 1));
    const other = await api<Listing>(neighbor, '/listings', 'POST', 201, listingData('Basket', 850, 5));
    const couponFields = { code: 'CRATE', amount_cents: 500, minimum_subtotal_cents: 400, max_uses: 1 };
    const coupon = await api<Coupon>(seller, '/seller/coupons', 'POST', 201, couponFields);
    await api(neighbor, '/seller/coupons', 'POST', 409, { ...couponFields, code: 'crate' });
    await api(buyer, '/cart/items/' + limited.id, 'PUT', 200, { quantity: 1 });
    await api(buyer, '/cart/items/' + other.id, 'PUT', 200, { quantity: 2 });
    await api(competitor, '/cart/items/' + limited.id, 'PUT', 200, { quantity: 1 });

    const savedCart = await api<Cart>(buyer, '/cart');
    expect(savedCart.subtotal_cents).toBe(2100);
    await restartMarket();
    expect(await api<Cart>(buyer, '/cart')).toEqual(savedCart);

    await api(neighbor, '/listings/' + other.id, 'PATCH', 200, { state: 'draft' });
    await api(buyer, '/checkouts', 'POST', 409, { coupon_code: 'CRATE' });
    expect(await api(seller, '/seller/coupons')).toMatchObject([{ uses: 0 }]);
    expect(await api(buyer, '/orders')).toEqual([]);
    expect(await api(request, '/listings/' + limited.id)).toMatchObject({ stock: 1 });
    await api(neighbor, '/listings/' + other.id, 'PATCH', 200, { state: 'active' });

    const competingOrders = await Promise.all([buyer, competitor].map(client =>
      client.post('/api/checkouts', { data: { coupon_code: 'crate' } })
    ));
    expect(competingOrders.map(response => response.status()).sort()).toEqual([201, 409]);
    const buyerWon = competingOrders[0].status() === 201;
    const winner = buyerWon ? buyer : competitor;
    const loser = buyerWon ? competitor : buyer;
    const placed: Checkout = await competingOrders.find(response => response.status() === 201)!.json();
    expect(placed.orders).toHaveLength(buyerWon ? 2 : 1);
    const order = placed.orders.find(order => order.seller.id === sellerUser.id)!;
    expect(order).toMatchObject({ checkout_id: placed.id, total_cents: 0, discount_cents: 400, coupon_code: 'CRATE' });
    expect(await api(winner, '/cart')).toEqual({ items: [], subtotal_cents: 0 });
    expect(await api<Cart>(loser, '/cart')).toMatchObject({ items: expect.arrayContaining([expect.objectContaining({ listing_id: limited.id })]) });
    expect(await api(loser, '/orders')).toEqual([]);
    expect(await api(seller, '/seller/orders')).toEqual([order]);
    expect(await api(request, '/listings/' + limited.id)).toMatchObject({ stock: 0 });
    expect(await api(request, '/listings')).toMatchObject(
      [limited, other].sort((a, b) => a.id.localeCompare(b.id)).map(({ id }) => ({ id }))
    );
    if (buyerWon) {
      const otherOrder = placed.orders.find(order => order.seller.id === neighborUser.id)!;
      expect(otherOrder).toMatchObject({
        buyer: { id: buyerUser.id, name: buyerUser.name }, checkout_id: placed.id,
        subtotal_cents: 1700, discount_cents: 0, total_cents: 1700, coupon_code: null
      });
      expect(await api(neighbor, '/seller/orders')).toEqual([otherOrder]);
    }
    await api(winner, '/orders/' + order.id + '/ready', 'POST', 403, {});
    await api(seller, '/orders/' + order.id + '/collected', 'POST', 409, {});

    await api(seller, '/listings/' + limited.id, 'PATCH', 200, { state: 'draft', stock: 1000000 });
    const [ready, cancel] = await Promise.all([
      seller.post(`/api/orders/${order.id}/ready`), winner.post(`/api/orders/${order.id}/cancel`)
    ]);
    expect([ready.status(), cancel.status()].sort()).toEqual([200, 409]);
    const stockAfterRace = cancel.ok() ? 1000001 : 1000000;
    expect(await api(seller, '/listings/' + limited.id)).toMatchObject({ state: 'draft', stock: stockAfterRace });
    if (cancel.ok()) {
      const cancelled = { ...order, status: 'cancelled' };
      expect(await api(seller, '/orders/' + order.id + '/cancel', 'POST')).toEqual(cancelled);
      await api(seller, '/orders/' + order.id + '/ready', 'POST', 409);
      await api(seller, '/orders/' + order.id + '/collected', 'POST', 409);
      await api(seller, '/listings/' + limited.id, 'PATCH', 200, { title: 'Edited while above the cap' });
    } else {
      expect(await api(seller, '/orders/' + order.id + '/ready', 'POST')).toEqual({ ...order, status: 'ready' });
      const collected = { ...order, status: 'collected' };
      expect(await api(seller, '/orders/' + order.id + '/collected', 'POST')).toEqual(collected);
      expect(await api(seller, '/orders/' + order.id + '/collected', 'POST')).toEqual(collected);
      await api(seller, '/orders/' + order.id + '/ready', 'POST', 409);
    }
    expect(await api(seller, '/listings/' + limited.id)).toMatchObject({ stock: stockAfterRace });
    await api(seller, '/listings/' + limited.id, 'PATCH', 400, { stock: 1000001 });
    expect(await api(seller, '/seller/coupons')).toMatchObject([{ id: coupon.id, uses: 1 }]);
  } finally {
    await Promise.all([seller, neighbor, buyer, competitor].map(client => client.dispose()));
  }
});

test('draft pictures are private and listing assets survive restart', async ({ request, playwright, baseURL, restartMarket }) => {
  const seller = await playwright.request.newContext({ baseURL });
  try {
    const sellerUser = await account(seller, 'Photographer');
    const listing = await api<Listing>(seller, '/listings', 'POST', 201, {
      title: 'Lamp', price_cents: 500, stock: 0,
      description: 'A **brass** lamp.\n\n- [Dimensions](https://example.test/size)\n\n<script>plain text</script>'
    });
    expect(listing).toMatchObject({ state: 'draft', picture: null });
    expect(listing.rendered_description_html).toContain('<strong>brass</strong>');
    expect(listing.rendered_description_html).toContain('<ul>');
    expect(listing.rendered_description_html).toContain('<a href="https://example.test/size">');
    expect(listing.rendered_description_html).toContain('&lt;script&gt;');
    await api(request, '/listings/' + listing.id, 'GET', 404);

    const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aL5UAAAAASUVORK5CYII=', 'base64');
    const url = `/api/listings/${listing.id}/picture`;
    const upload = (name: string, buffer: Buffer) =>
      seller.put(url, { multipart: { file: { name, mimeType: 'image/png', buffer } } });
    expect((await upload('empty.png', Buffer.alloc(0))).status()).toBe(400);
    const uploaded = await upload('original.png', png);
    expect(uploaded.status()).toBe(200);
    expect(await uploaded.json()).toMatchObject({ picture: { filename: 'original.png', size: png.length, url } });
    expect((await request.get(url)).status()).toBe(404);

    await api(seller, '/listings/' + listing.id, 'PATCH', 200, { state: 'active' });
    expect(await api(request, '/listings')).toMatchObject([{ id: listing.id, stock: 0 }]);
    expect(await (await request.get(url)).body()).toEqual(png);
    const replacement = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64');
    expect((await upload('replacement.png', replacement)).status()).toBe(200);
    await restartMarket();
    expect(await api(seller, '/session')).toEqual({ user: sellerUser });
    expect(await api(request, '/listings/' + listing.id)).toMatchObject({ picture: { filename: 'replacement.png' } });
    const download = await request.get(url);
    expect(download.headers()['content-type']).toBe('image/png');
    expect(await download.body()).toEqual(replacement);

    expect((await seller.delete(url)).status()).toBe(204);
    expect((await seller.delete(url)).status()).toBe(204);
    expect((await request.get(url)).status()).toBe(404);
    await api(seller, '/session', 'DELETE', 204);
    await api(seller, '/session', 'GET', 401);
  } finally {
    await seller.dispose();
  }
});

test('catalog cursors retain literal filters and favorites persist independently of carts', async ({ playwright, request, baseURL, restartMarket }) => {
  const seller = await playwright.request.newContext({ baseURL });
  const neighbor = await playwright.request.newContext({ baseURL });
  const buyer = await playwright.request.newContext({ baseURL });
  try {
    const sellerUser = await account(seller, 'Seller');
    await account(neighbor, 'Neighbor');
    await account(buyer, 'Buyer');
    const listing = (client: APIRequestContext, title: string, stock: number, state = 'active') =>
      api<Listing>(client, '/listings', 'POST', 201, {
        ...listingData(title, 400, stock), description: '**Étagère** is 50%_off.', state
      });
    const first = await listing(seller, 'First shelf', 3);
    const second = await listing(seller, 'Second shelf', 1);
    const third = await listing(seller, 'Third shelf', 2);
    const zero = await listing(seller, 'Sold out shelf', 0);
    const other = await listing(neighbor, 'Other stall', 2);
    const draft = await listing(seller, 'Draft shelf', 2, 'draft');
    await api<Listing>(seller, '/listings', 'POST', 201, { ...listingData('50xAoff', 400), stock: 5 });

    const ids = (listings: Listing[]) => listings.map(item => item.id);
    const matching = [first.id, second.id, third.id].sort();
    const filters = new URLSearchParams({ q: '50%_OFF', seller_id: sellerUser.id, in_stock: 'true' });
    expect(ids(await api<Listing[]>(request, '/listings?' + filters))).toEqual(matching);
    expect(ids(await api<Listing[]>(request, '/listings?q=**étagère**'))).toEqual([...matching, zero.id, other.id].sort());
    expect(ids(await api<Listing[]>(request, '/listings?in_stock=false'))).toEqual([zero.id]);
    filters.set('page_size', '1');
    const pageOne = await api<CatalogPage>(request, '/listings?' + filters);
    expect(ids(pageOne.items)).toEqual(matching.slice(0, 1));
    expect(pageOne.next_cursor).toBeTruthy();
    filters.set('cursor', pageOne.next_cursor!);
    for (const [key, value] of [['q', 'shelf'], ['seller_id', other.seller.id], ['in_stock', 'false'], ['page_size', '2']]) {
      const changed = new URLSearchParams(filters);
      changed.set(key, value);
      await api(request, '/listings?' + changed, 'GET', 400);
    }
    for (const query of ['cursor=broken', 'page_size=0', 'page_size=101', 'page_size=1.5', 'in_stock=yes', 'q=one&q=two']) {
      await api(request, '/listings?' + query, 'GET', 400);
    }

    await api(request, '/favorites', 'GET', 401);
    await api(buyer, '/favorites/' + draft.id, 'PUT', 404);
    await api(buyer, '/favorites/' + zero.id, 'PUT', 204);
    await api(buyer, '/favorites/' + first.id, 'PUT', 204);
    await api(buyer, '/favorites/' + first.id, 'PUT', 204);
    await api(buyer, '/cart/items/' + first.id, 'PUT', 200, { quantity: 1 });
    expect(await api(seller, '/favorites')).toEqual([]);
    await api(seller, '/listings/' + first.id, 'PATCH', 200, { state: 'draft' });
    expect(ids(await api<Listing[]>(buyer, '/favorites'))).toEqual([zero.id]);
    await restartMarket();
    expect(ids(await api<Listing[]>(buyer, '/favorites'))).toEqual([zero.id]);
    await api(seller, '/listings/' + first.id, 'PATCH', 200, { state: 'active' });

    const pageTwo = await api<CatalogPage>(request, '/listings?' + filters);
    expect(ids(pageTwo.items)).toEqual(matching.slice(1, 2));
    expect(pageTwo.next_cursor).toBeTruthy();
    filters.set('cursor', pageTwo.next_cursor!);
    const pageThree = await api<CatalogPage>(request, '/listings?' + filters);
    expect(ids(pageThree.items)).toEqual(matching.slice(2));
    expect(pageThree.next_cursor).toBeNull();

    expect(ids(await api<Listing[]>(buyer, '/favorites'))).toEqual([zero.id, first.id].sort());
    await api(buyer, '/favorites/' + first.id, 'DELETE', 204);
    await api(buyer, '/favorites/' + first.id, 'DELETE', 204);
    expect(ids(await api<Listing[]>(buyer, '/favorites'))).toEqual([zero.id]);
    expect((await api<Cart>(buyer, '/cart')).items[0].listing_id).toBe(first.id);
  } finally {
    await Promise.all([seller.dispose(), neighbor.dispose(), buyer.dispose()]);
  }
});

test('browser favorites, catalog filters and CSV download', async ({ page, playwright, baseURL }) => {
  const seller = await playwright.request.newContext({ baseURL });
  const neighbor = await playwright.request.newContext({ baseURL });
  try {
    const sellerUser = await account(seller, 'Seller');
    await account(neighbor, 'Neighbor');
    const shelf = await api<Listing>(seller, '/listings', 'POST', 201, listingData('Blue shelf', 425));
    await api<Listing>(seller, '/listings', 'POST', 201, listingData('Blue plate', 100, 0));
    await api<Listing>(neighbor, '/listings', 'POST', 201, listingData('Blue basket', 300));
    await account(page.request, 'Buyer');
    await page.goto('/');
    await page.getByLabel('Search listings').fill('BLUE');
    await page.getByLabel('Seller', { exact: true }).selectOption(sellerUser.id);
    await page.getByLabel('Stock', { exact: true }).selectOption('true');
    const catalog = page.locator('#catalog-results');
    await expect(catalog.getByRole('link', { name: shelf.title })).toBeVisible();
    await expect(catalog.getByRole('link')).toHaveCount(1);
    await catalog.getByRole('button', { name: 'Favorite: Blue shelf' }).click();
    await expect(catalog.getByRole('button', { name: 'Favorite: Blue shelf' })).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('link', { name: 'Favorites' }).click();
    await expect(page.getByRole('link', { name: shelf.title })).toBeVisible();
    await page.getByRole('link', { name: shelf.title }).click();
    await expect(page.getByRole('button', { name: 'Favorite: Blue shelf' })).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('link', { name: 'Favorites' }).click();
    await page.getByRole('button', { name: 'Favorite: Blue shelf' }).click();
    await expect(page.getByRole('heading', { name: 'No favorites yet' })).toBeVisible();

    await page.goto('/seller/orders');
    await page.getByLabel('Export status').selectOption('cancelled');
    const [download] = await Promise.all([
      page.waitForEvent('download'), page.getByRole('link', { name: 'Export CSV' }).click()
    ]);
    expect(download.url()).toContain('/api/seller/orders/export?status=cancelled');
    expect(download.suggestedFilename()).toBe('cornerstall-orders.csv');
    const chunks: Buffer[] = [];
    for await (const chunk of await download.createReadStream()) chunks.push(chunk);
    expect(Buffer.concat(chunks).toString('utf8')).toBe(orderCsvHeader);
  } finally {
    await Promise.all([seller.dispose(), neighbor.dispose()]);
  }
});

const orderCsvHeader = 'order_id,checkout_id,status,buyer_name,subtotal_cents,discount_cents,total_cents,created_at\r\n';

test('seller CSV is UTF-8, quotes names, filters statuses and excludes other orders', async ({ playwright, request, baseURL }) => {
  const seller = await playwright.request.newContext({ baseURL });
  const neighbor = await playwright.request.newContext({ baseURL });
  const buyer = await playwright.request.newContext({ baseURL });
  try {
    const sellerUser = await account(seller, 'Seller');
    await account(neighbor, 'Neighbor');
    const shelf = await api<Listing>(seller, '/listings', 'POST', 201, listingData('Shelf', 425));
    const other = await api<Listing>(neighbor, '/listings', 'POST', 201, listingData('Basket', 300));
    const email = 'buyer@example.test';
    const name = 'Zoë, "Buyer"\nSecond line';
    await api(buyer, '/users', 'POST', 201, { email, name, password });
    await api(buyer, '/session', 'POST', 200, { email, password });
    await api(buyer, '/cart/items/' + shelf.id, 'PUT', 200, { quantity: 2 });
    await api(buyer, '/cart/items/' + other.id, 'PUT', 200, { quantity: 1 });
    const checkout = await api<Checkout>(buyer, '/checkouts', 'POST', 201, {});
    const ownOrder = checkout.orders.find(order => order.seller.id === sellerUser.id)!;
    const otherOrder = checkout.orders.find(order => order.seller.id !== sellerUser.id)!;
    await api(buyer, '/orders/' + ownOrder.id + '/cancel', 'POST', 200);
    expect((await request.get('/api/seller/orders/export')).status()).toBe(401);
    const exportUrl = '/api/seller/orders/export';
    const row = `${ownOrder.id},${checkout.id},cancelled,"Zoë, ""Buyer""\nSecond line",850,0,850,${ownOrder.created_at}\r\n`;
    const all = await seller.get(exportUrl);
    expect(all.headers()['content-type']).toMatch(/^text\/csv; charset=utf-8$/i);
    expect(await all.text()).toBe(orderCsvHeader + row);
    expect(await (await seller.get(exportUrl + '?status=cancelled')).text()).toBe(orderCsvHeader + row);
    expect(await (await seller.get(exportUrl + '?status=pending')).text()).toBe(orderCsvHeader);
    const neighborsCsv = await (await neighbor.get(exportUrl)).text();
    expect(neighborsCsv).toContain(otherOrder.id);
    expect(neighborsCsv).not.toContain(ownOrder.id);
  } finally {
    await Promise.all([seller.dispose(), neighbor.dispose(), buyer.dispose()]);
  }
});

test('paused stalls preserve listings, favorites, carts, coupons and placed orders through restart', async ({ playwright, request, baseURL, restartMarket }) => {
  const seller = await playwright.request.newContext({ baseURL });
  const neighbor = await playwright.request.newContext({ baseURL });
  const buyer = await playwright.request.newContext({ baseURL });
  try {
    const { id, name } = await account(seller, 'Holiday seller');
    const { id: neighborId, name: neighborName } = await account(neighbor, 'Open seller');
    await account(buyer, 'Holiday shopper');
    const profile = '/seller/profile';
    expect(await api(seller, profile)).toEqual({ id, name, paused: false });
    await api(request, profile, 'GET', 401);
    await api(request, profile, 'PATCH', 401, { paused: true });
    await api(seller, profile, 'PATCH', 400, { paused: 'true' });
    const listing = await api<Listing>(seller, '/listings', 'POST', 201, listingData('Blue crate', 600, 5));
    const other = await api<Listing>(neighbor, '/listings', 'POST', 201, listingData('Green crate', 700, 4));
    const draft = await api<Listing>(seller, '/listings', 'POST', 201, { ...listingData('Private crate', 100), state: 'draft' });
    const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aL5UAAAAASUVORK5CYII=', 'base64');
    const detail = `/listings/${listing.id}`;
    const pictureUrl = `/api${detail}/picture`;
    const uploaded = await seller.put(pictureUrl, { multipart: { file: { name: 'crate.png', mimeType: 'image/png', buffer: png } } });
    expect(uploaded.status()).toBe(200);
    const coupon = await api<Coupon>(seller, '/seller/coupons', 'POST', 201, {
      code: 'HOLIDAY', amount_cents: 100, minimum_subtotal_cents: 0, max_uses: 2
    });
    await api(buyer, `/favorites/${listing.id}`, 'PUT', 204);
    await api(buyer, `/cart/items/${listing.id}`, 'PUT', 200, { quantity: 1 });
    const placed = (await api<Checkout>(buyer, '/checkouts', 'POST', 201, { coupon_code: coupon.code })).orders[0];
    await api(buyer, `/cart/items/${listing.id}`, 'PUT', 200, { quantity: 1 });
    const fulfil = (await api<Checkout>(buyer, '/checkouts', 'POST', 201, {})).orders[0];
    for (const item of [listing, other]) await api(buyer, `/cart/items/${item.id}`, 'PUT', 200, { quantity: 2 });

    expect(await api(seller, profile, 'PATCH', 200, { paused: true })).toEqual({ id, name, paused: true });
    await restartMarket();
    expect(await api(seller, profile)).toEqual({ id, name, paused: true });
    expect(await api(neighbor, profile)).toEqual({ id: neighborId, name: neighborName, paused: false });
    expect(await api(request, '/listings')).toMatchObject([{ id: other.id }]);
    expect(await api(request, '/listings?q=crate&page_size=1')).toMatchObject({ items: [{ id: other.id }], next_cursor: null });
    expect(await api(request, `/listings?seller_id=${id}`)).toEqual([]);
    expect(await api(request, '/listing-sellers')).toEqual([{ id: neighborId, name: neighborName }]);
    await api(request, detail, 'GET', 404);
    await api(buyer, detail, 'GET', 404);
    expect((await buyer.get(pictureUrl)).status()).toBe(404);
    expect(await (await seller.get(pictureUrl)).body()).toEqual(png);
    expect(await api(seller, '/seller/listings')).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: listing.id, state: 'active', stock: 3, seller_paused: true }),
      expect.objectContaining({ id: draft.id, state: 'draft', seller_paused: true })
    ]));
    expect(await api(seller, detail, 'PATCH', 200, { title: 'Painted crate', price_cents: 675 })).toMatchObject({ seller_paused: true });
    expect(await api(buyer, '/favorites')).toEqual([]);
    await api(buyer, `/favorites/${listing.id}`, 'PUT', 404);
    const frozenCart = await api<Cart>(buyer, '/cart');
    expect(frozenCart).toMatchObject({ items: expect.arrayContaining([
      expect.objectContaining({ listing_id: listing.id, title: 'Painted crate', unit_price_cents: 675, quantity: 2, stock: 3, line_total_cents: 1350, available: false }),
      expect.objectContaining({ listing_id: other.id, available: true })
    ]), subtotal_cents: 2750 });
    await api(buyer, '/checkouts', 'POST', 409, { coupon_code: coupon.code });
    expect(await api(buyer, '/cart')).toEqual(frozenCart);
    expect(await api(buyer, '/orders')).toHaveLength(2);
    expect(await api(request, '/listings/' + other.id)).toMatchObject({ stock: 4 });
    expect(await api(seller, '/seller/coupons')).toMatchObject([{ id: coupon.id, active: true, uses: 1 }]);

    expect(await api(buyer, `/orders/${placed.id}/cancel`, 'POST')).toEqual({ ...placed, status: 'cancelled' });
    expect(await api(seller, detail)).toMatchObject({ stock: 4 });
    await api(seller, `/orders/${fulfil.id}/ready`, 'POST');
    expect(await api(seller, `/orders/${fulfil.id}/collected`, 'POST')).toEqual({ ...fulfil, status: 'collected' });
    expect(await api(seller, '/seller/coupons')).toMatchObject([{ uses: 1 }]);

    expect(await api<SellerProfile>(seller, profile, 'PATCH', 200, { paused: false })).toEqual({ id, name, paused: false });
    expect(await api(buyer, '/favorites')).toMatchObject([{ id: listing.id, title: 'Painted crate' }]);
    const download = await request.get(pictureUrl);
    expect(download.headers()['content-type']).toBe('image/png');
    expect(await download.body()).toEqual(png);
    await api(seller, detail, 'PATCH', 200, { state: 'draft' });
    expect((await api<Cart>(buyer, '/cart')).items.find(item => item.listing_id === listing.id)?.available).toBe(false);
    await api(seller, detail, 'PATCH', 200, { state: 'active' });
    expect((await api<Cart>(buyer, '/cart')).items.every(item => item.available)).toBe(true);
    const reopened = await api<Checkout>(buyer, '/checkouts', 'POST', 201, { coupon_code: coupon.code });
    expect(reopened.orders).toHaveLength(2);
    expect(await api(seller, '/seller/coupons')).toMatchObject([{ uses: 2 }]);
  } finally {
    await Promise.all([seller, neighbor, buyer].map(client => client.dispose()));
  }
});

test('browser seller can pause and reopen a stall from the dashboard', async ({ browser, page: seller, baseURL, restartMarket }) => {
  const buyerContext = await browser.newContext({ baseURL });
  try {
    const buyer = await buyerContext.newPage();
    await register(seller, 'Vacation');
    await register(buyer, 'Visitor');
    const listing = await api<Listing>(seller.request, '/listings', 'POST', 201, listingData('Picnic blanket', 450));
    await addToCart(buyer, listing, 2);
    await seller.goto('/seller');
    await seller.getByRole('button', { name: 'Pause stall' }).click();
    await expect(seller.getByRole('heading', { name: 'Stall paused' })).toBeVisible();
    await expect(seller.getByRole('link', { name: 'Edit listing' })).toBeVisible();
    await buyer.reload();
    await expect(buyer.getByRole('heading', { name: 'Picnic blanket' })).toBeVisible();
    await expect(buyer.getByText('This seller’s stall is paused.', { exact: false })).toBeVisible();
    await expect(buyer.getByText('€9.00').first()).toBeVisible();
    await buyer.getByRole('button', { name: 'Place pickup order' }).click();
    await expect(buyer.getByRole('alert')).toContainText('no longer available');
    await buyer.goto('/');
    await expect(buyer.getByText('Picnic blanket')).toHaveCount(0);
    await restartMarket();
    await seller.reload();
    await seller.getByRole('button', { name: 'Reopen stall' }).click();
    await expect(seller.getByRole('heading', { name: 'Stall open' })).toBeVisible();
    await buyer.goto('/cart');
    const order = await placeOrder(buyer);
    expect(order.lines).toEqual([purchasedLine(listing, 2)]);
  } finally {
    await buyerContext.close();
  }
});
