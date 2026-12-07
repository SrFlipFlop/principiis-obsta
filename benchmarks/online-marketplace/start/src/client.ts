import type { Cart, CatalogPage, Checkout, Coupon, Listing, ListingFields, Pickup, SellerOrder, SellerProfile, User } from './types.js';

const main = document.querySelector<HTMLElement>('#main')!;
const header = document.querySelector<HTMLElement>('#header')!;
const footer = document.querySelector<HTMLElement>('#footer')!;
const money = new Intl.NumberFormat('en-IE', { style: 'currency', currency: 'EUR' });
let user: User | null = null;
let renderVersion = 0;
let flash = '';
const catalogFilters = { q: '', seller_id: '', in_stock: '' };
let favoriteIds = new Set<string>();

const icons = {
  shop: '<path d="M3 9l2.5-5h13L21 9v2a3 3 0 0 1-4.5 2.6A3 3 0 0 1 12 13a3 3 0 0 1-4.5.6A3 3 0 0 1 3 11V9Zm2 5v6h14v-6m-9 6v-5h4v5M3 9h18"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4 4"/>',
  pin: '<path d="M20 10c0 5-8 10-8 10s-8-5-8-10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
  back: '<path d="M19 12H5m6-6-6 6 6 6"/>',
  bag: '<path d="M5 8h14l2 13H3L5 8Zm4 2V6a3 3 0 0 1 6 0v4"/>',
  box: '<path d="m12 3 9 5v8l-9 5-9-5V8l9-5Zm0 9 9-4m-9 4L3 8m9 4v9M7.5 5.5l9 5"/>',
  message: '<path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H5l1.5-3A7.5 7.5 0 1 1 20 11.5Z"/><path d="M9 11.5h7"/>',
  heart: '<path d="M20.8 8.5c0 4.1-8.8 9.5-8.8 9.5S3.2 12.6 3.2 8.5a4.6 4.6 0 0 1 8.8-2 4.6 4.6 0 0 1 8.8 2Z"/>',
  check: '<path d="m5 12 4 4L19 6"/>'
};

function icon(name: keyof typeof icons): string {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[character]!);
}

class RequestError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function api<T>(url: string, method = 'GET', body?: object): Promise<T> {
  const multipart = body instanceof FormData;
  const response = await fetch(url, {
    method,
    headers: body && !multipart ? { 'Content-Type': 'application/json' } : undefined,
    body: multipart ? body : body ? JSON.stringify(body) : undefined
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new RequestError(response.status, data?.error || 'Something went wrong. Please try again.');
  }
  return response.status === 204 ? undefined as T : await response.json() as T;
}

function brand(): string {
  return `<a href="/" data-route class="brand"><img src="/favicon.svg" alt="" width="38" height="38"><span>Cornerstall<span class="brand-period">.</span></span></a>`;
}

function navigation(): void {
  const path = location.pathname;
  const active = (match: boolean) => match ? ' class="nav-active" aria-current="page"' : '';
  header.innerHTML = `<div class="container header-inner">
    ${brand()}
    <nav class="site-nav" aria-label="Main navigation">
      <a href="/" data-route${active(path === '/')}>Browse</a>
      ${user ? `<a href="/seller" data-route${active(path === '/seller' || path === '/seller/new' || path === '/seller/coupons' || path.startsWith('/seller/edit/'))}>My listings</a>
      <a href="/pickups" data-route${active(path === '/pickups')}>Messages</a>
      <a href="/orders" data-route${active(path === '/orders')}>Orders</a>
      <a href="/seller/orders" data-route${active(path === '/seller/orders')}>Pickup queue</a>
      <a href="/favorites" data-route${active(path === '/favorites')}>Favorites</a>
      <a href="/cart" data-route${active(path === '/cart')}>Cart</a>` : ''}
    </nav>
    <div class="header-actions">
      ${user ? `<button type="button" class="button button-quiet" data-logout>Sign out</button>`
        : `<a href="/login" data-route class="button button-quiet">Sign in</a>`}
      <a href="/seller/new" data-route class="button button-primary">${icon('plus')}<span>List an item</span></a>
    </div>
  </div>`;
  footer.innerHTML = `<div class="container footer-inner">
    ${brand()}
    <span>${icon('pin')} A marketplace for neighbors.</span>
  </div>`;
}

function updateTitle(title?: string): void {
  document.title = title ? `${title} — Cornerstall` : 'Cornerstall — Your neighborhood marketplace';
}

function render(content: string): void {
  const notice = flash;
  flash = '';
  main.innerHTML = `${notice ? `<div class="container notice-wrap"><p class="notice" role="status">${icon('check')} ${escapeHtml(notice)}</p></div>` : ''}${content}`;
}

function go(url: string, replace = false): void {
  if (replace) history.replaceState(null, '', url);
  else history.pushState(null, '', url);
  void route(true);
}

function safeReturn(): string {
  const target = new URLSearchParams(location.search).get('next');
  try {
    if (target?.startsWith('/') && !target.startsWith('//') && !target.includes('\\')
      && new URL(target, location.origin).origin === location.origin) return target;
  } catch {
    // Invalid return paths go to the catalog.
  }
  return '/';
}

function loginPath(next: string): string {
  return `/login?next=${encodeURIComponent(next)}`;
}

function emptyState(heading: string, description: string, action = '', symbol: keyof typeof icons = 'bag'): string {
  return `<div class="empty-state">
    <span class="empty-icon">${icon(symbol)}</span>
    <h3>${heading}</h3>
    <p>${description}</p>
    ${action}
  </div>`;
}

function stockLabel(stock: number): string {
  return stock ? `${stock.toLocaleString()} in stock` : 'Out of stock';
}

function pictureImage(listing: Listing, className: string, version = ''): string {
  if (!listing.picture) return '';
  return `<img class="${className}" src="${escapeHtml(listing.picture.url + version)}" alt="${escapeHtml(listing.title)}" loading="lazy">`;
}

function favoriteControl(listing: Listing): string {
  if (!user || listing.state !== 'active' || listing.seller_paused) return '';
  const saved = favoriteIds.has(listing.id);
  return `<div class="favorite-control">
    <button type="button" class="button button-outline" data-favorite="${escapeHtml(listing.id)}"
      aria-pressed="${saved}" aria-label="Favorite: ${escapeHtml(listing.title)}">${icon('heart')}
      <span>${saved ? 'Saved' : 'Save'}</span>
    </button>
    <p class="form-error" role="alert" hidden></p>
  </div>`;
}

function listingCard(listing: Listing, sellerView = false): string {
  const id = encodeURIComponent(listing.id);
  const description = document.createElement('template');
  description.innerHTML = listing.rendered_description_html.replace(/\n/g, ' ');
  return `<article class="listing-card">
    ${pictureImage(listing, 'card-picture')}
    <div class="listing-card-top">
      ${listing.picture ? '' : `<span class="card-icon">${icon('box')}</span>`}
      <span class="pill ${sellerView ? listing.state : listing.stock ? 'active' : 'draft'}">
        ${sellerView ? listing.state === 'active' ? 'Published' : 'Draft' : stockLabel(listing.stock)}
      </span>
    </div>
    <h3><a href="/listing/${id}" data-route>${escapeHtml(listing.title)}</a></h3>
    <p class="card-description">${escapeHtml(description.content.textContent ?? '')}</p>
    <div class="listing-card-bottom">
      <strong>${money.format(listing.price_cents / 100)}</strong>
      ${sellerView ? `<a href="/seller/edit/${id}" data-route class="text-link">Edit listing ${icon('arrow')}</a>`
        : `<span class="card-seller">${escapeHtml(listing.seller.name)}</span>`}
    </div>
    ${sellerView ? '' : favoriteControl(listing)}
  </article>`;
}

function catalog(sellers: Listing['seller'][]): void {
  if (!sellers.some(seller => seller.id === catalogFilters.seller_id)) catalogFilters.seller_id = '';
  updateTitle();
  render(`<div class="container catalog-page">
    <section class="hero" aria-labelledby="hero-title">
      <div class="hero-copy">
        <p class="hero-kicker">${icon('pin')} YOUR NEIGHBORHOOD MARKETPLACE</p>
        <h1 id="hero-title">Good things<br><em>live nearby.</em></h1>
        <p class="hero-description">Find something you love, pass along what you don't, and pick it up right in the neighborhood.</p>
        <div class="hero-actions">
          <a class="button button-primary" href="#catalog">Browse listings ${icon('arrow')}</a>
          <a class="button button-outline" href="/seller/new" data-route>List an item</a>
        </div>
      </div>
      <div class="hero-photo">
        <img src="/neighborhood.webp" alt="A wicker chair, books, and a potted fern on a sunny front stoop" width="1440" height="960" fetchpriority="high">
        <span class="photo-caption">${icon('pin')} Local pickup</span>
      </div>
    </section>
    <section class="catalog" id="catalog" aria-labelledby="catalog-title">
      <div class="catalog-heading">
        <div>
          <h2 id="catalog-title">Browse the market</h2>
          <p>See what neighbors are sharing around the corner.</p>
        </div>
      </div>
      <form class="catalog-tools" role="search">
        <label class="search">${icon('search')}<input type="search" name="q" placeholder="Search listings" aria-label="Search listings"></label>
        <select name="seller_id" aria-label="Seller"><option value="">All sellers</option>
          ${sellers.map(seller => `<option value="${escapeHtml(seller.id)}">${escapeHtml(seller.name)}</option>`).join('')}
        </select>
        <select name="in_stock" aria-label="Stock">
          <option value="">Any stock</option><option value="true">In stock</option><option value="false">Out of stock</option>
        </select>
      </form>
      <p class="result-count" id="result-count" role="status"></p>
      <div id="catalog-results"></div>
      <p class="form-error" id="catalog-error" role="alert" hidden></p>
      <button type="button" class="button button-outline" id="catalog-more" hidden>Load more listings</button>
    </section>
  </div>`);

  const form = main.querySelector<HTMLFormElement>('.catalog-tools')!;
  const fields = Object.keys(catalogFilters) as (keyof typeof catalogFilters)[];
  for (const field of fields) {
    (form.elements.namedItem(field) as HTMLInputElement | HTMLSelectElement).value = catalogFilters[field];
  }
  const search = form.querySelector('input')!;
  const results = main.querySelector<HTMLElement>('#catalog-results')!;
  const count = main.querySelector<HTMLElement>('#result-count')!;
  const error = main.querySelector<HTMLElement>('#catalog-error')!;
  const more = main.querySelector<HTMLButtonElement>('#catalog-more')!;
  let next: string | null = null;
  let shown = 0;
  let version = 0;
  let searchTimer: number | undefined;

  async function showResults(append = false): Promise<void> {
    const request = ++version;
    const params = new URLSearchParams({ page_size: '24' });
    for (const field of fields) if (catalogFilters[field]) params.set(field, catalogFilters[field]);
    if (append && next) params.set('cursor', next);
    if (!append) {
      count.textContent = 'Loading listings…';
      results.innerHTML = '';
      more.hidden = true;
      shown = 0;
    }
    more.disabled = true;
    error.hidden = true;
    try {
      const { items, next_cursor } = await api<CatalogPage>(`/api/listings?${params}`);
      if (request !== version || !form.isConnected) return;
      next = next_cursor;
      shown += items.length;
      count.textContent = `${shown} ${shown === 1 ? 'listing' : 'listings'}${next ? ' shown' : ''}`;
      const cards = items.map(listing => listingCard(listing)).join('');
      if (append) {
        results.querySelector('.listing-grid')?.insertAdjacentHTML('beforeend', cards);
      } else if (items.length) {
        results.innerHTML = `<div class="listing-grid">${cards}</div>`;
      } else if (fields.some(field => catalogFilters[field])) {
        results.innerHTML = emptyState('No matching listings', 'Try a different search or clear the filters.',
          '<button type="button" class="text-link" data-clear>Clear filters</button>', 'search');
      } else {
        results.innerHTML = emptyState('The market is quiet for now', 'Have something to pass along? Start with the first listing.',
          `<a href="/seller/new" data-route class="text-link">Create a listing ${icon('arrow')}</a>`);
      }
      more.hidden = next === null;
    } catch (problem) {
      if (request !== version || !form.isConnected) return;
      if (!append) count.textContent = '';
      error.textContent = problem instanceof Error ? problem.message : 'Could not load listings.';
      error.hidden = false;
    } finally {
      if (request === version) more.disabled = false;
    }
  }

  function applyFilters(delay = 0): void {
    const data = new FormData(form);
    for (const field of fields) catalogFilters[field] = String(data.get(field) ?? '');
    ++version;
    more.disabled = true;
    window.clearTimeout(searchTimer);
    if (delay) searchTimer = window.setTimeout(() => { if (form.isConnected) void showResults(); }, delay);
    else void showResults();
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    applyFilters();
  });
  search.addEventListener('input', () => applyFilters(180));
  form.querySelectorAll('select').forEach(select => select.addEventListener('change', () => applyFilters()));
  more.addEventListener('click', () => { void showResults(true); });
  results.addEventListener('click', event => {
    if (!(event.target as Element).closest('[data-clear]')) return;
    form.reset();
    applyFilters();
    search.focus();
  });
  void showResults();
}

function favoritesPage(listings: Listing[]): void {
  updateTitle('Favorites');
  render(`<section class="container inner-page">
    <div class="page-heading"><h1>Favorites</h1></div>
    ${listings.length ? `<div class="listing-grid">${listings.map(listing => listingCard(listing)).join('')}</div>`
      : emptyState('No favorites yet', 'Save listings to find them here again.',
        `<a href="/" data-route class="text-link">Browse listings ${icon('arrow')}</a>`, 'heart')}
  </section>`);
}

function formFeedback(): string {
  return '<p class="form-error" role="alert" hidden></p>';
}

function connectForm(form: HTMLFormElement, submit: (data: FormData) => Promise<void>): void {
  const error = form.querySelector<HTMLElement>('.form-error')!;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const buttons = Array.from(form.querySelectorAll<HTMLButtonElement>('button[type="submit"]'));
    if (buttons.some(button => button.disabled)) return;
    const data = new FormData(form, (event as SubmitEvent).submitter);
    buttons.forEach(button => { button.disabled = true; });
    error.hidden = true;
    try {
      await submit(data);
    } catch (problem) {
      error.textContent = problem instanceof Error ? problem.message : 'Something went wrong. Please try again.';
      error.hidden = false;
    } finally {
      buttons.forEach(button => { button.disabled = false; });
    }
  });
}

function accountPage(register: boolean): void {
  const next = safeReturn();
  const nextQuery = next === '/' ? '' : `?next=${encodeURIComponent(next)}`;
  const title = register ? 'Create your account' : 'Welcome back';
  updateTitle(register ? 'Create account' : 'Sign in');
  render(`<section class="container narrow">
    <a href="/" data-route class="back-link">${icon('back')} Browse the market</a>
    <div class="panel account-panel">
      <span class="empty-icon">${icon('shop')}</span>
      <h1>${title}</h1>
      <p class="muted">${register ? 'Join Cornerstall to list items and arrange pickups with neighbors.' : 'Sign in to manage listings and pickups.'}</p>
      <form class="stack" id="account-form">
        ${register ? '<label>Your name<input name="name" autocomplete="name" maxlength="200" required></label>' : ''}
        <label>Email address<input name="email" type="email" autocomplete="email" maxlength="254" required></label>
        <label>Password<input name="password" type="password" autocomplete="${register ? 'new-password' : 'current-password'}" maxlength="1024" required></label>
        ${formFeedback()}
        <button type="submit" class="button button-primary">${register ? 'Create account' : 'Sign in'} ${icon('arrow')}</button>
      </form>
      <p class="account-switch">${register ? 'Already have an account?' : 'New to Cornerstall?'}
        <a data-route class="text-link" href="/${register ? 'login' : 'register'}${nextQuery}">${register ? 'Sign in' : 'Create an account'}</a>
      </p>
    </div>
  </section>`);
  connectForm(main.querySelector<HTMLFormElement>('#account-form')!, async data => {
    const email = data.get('email');
    const password = data.get('password');
    if (register) await api('/api/users', 'POST', { email, password, name: data.get('name') });
    const session = await api<{ user: User }>('/api/session', 'POST', { email, password });
    user = session.user;
    if (register) flash = 'Your account is ready.';
    go(next, true);
  });
}

function sellerPage(listings: Listing[], profile: SellerProfile): void {
  updateTitle('My listings');
  render(`<section class="container inner-page">
    <div class="page-heading">
      <div><h1>My listings</h1><p class="muted">Create, edit, and publish the things you want to pass along.</p></div>
      <div class="form-actions">
        <a href="/seller/coupons" data-route class="button button-outline">Promotion codes</a>
        <a href="/seller/new" data-route class="button button-primary">${icon('plus')} New listing</a>
      </div>
    </div>
    <form id="stall-form" class="panel stall-panel" aria-labelledby="stall-status">
      <div>
        <h2 id="stall-status">${profile.paused ? 'Stall paused' : 'Stall open'}</h2>
        <p class="muted">${profile.paused
          ? 'Your published listings are hidden. Reopen your stall to make them visible again.'
          : 'Pause your stall to hide your published listings and stop new orders.'}</p>
        ${formFeedback()}
      </div>
      <button type="submit" class="button button-outline">${profile.paused ? 'Reopen stall' : 'Pause stall'}</button>
    </form>
    ${listings.length ? `<div class="listing-grid">${listings.map(listing => listingCard(listing, true)).join('')}</div>`
      : emptyState('You haven’t listed anything yet', 'Add an item to start selling in your neighborhood.',
        `<a href="/seller/new" data-route class="text-link">Create a listing ${icon('arrow')}</a>`)}
  </section>`);
  const form = main.querySelector<HTMLFormElement>('#stall-form')!;
  connectForm(form, async () => {
    await api('/api/seller/profile', 'PATCH', { paused: !profile.paused });
    if (!form.isConnected) return;
    await route(true);
    main.querySelector<HTMLButtonElement>('#stall-form button')?.focus();
  });
}

function centsFromInput(value: string): number {
  const match = /^([0-9]+)(?:\.([0-9]{1,2}))?$/.exec(value.trim());
  if (!match) throw new Error('Enter an amount in euros with up to two decimal places.');
  return Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'));
}

function enteredCoupon(data: FormData): string {
  const code = String(data.get('code'));
  if (code && /[^A-Za-z0-9-]/.test(code)) throw new Error('Use only ASCII letters, digits or hyphens in the code.');
  return code;
}

function couponsPage(coupons: Coupon[]): void {
  updateTitle('Promotion codes');
  render(`<section class="container inner-page">
    <a href="/seller" data-route class="back-link">${icon('back')} My listings</a>
    <div class="page-heading"><div><h1>Promotion codes</h1>
      <p class="muted">Give buyers a fixed discount on items from your stall.</p></div></div>
    <div class="cart-grid">
      <div class="cart-items">${coupons.length ? coupons.map(coupon => `
        <article class="panel coupon-card">
          <div class="pickup-top"><h2>${escapeHtml(coupon.code)}</h2>
            <span class="pill ${coupon.active ? 'active' : 'draft'}">${coupon.active ? 'Active' : 'Inactive'}</span></div>
          <dl class="coupon-facts">
            <dt>Discount</dt><dd>${money.format(coupon.amount_cents / 100)}</dd>
            <dt>Minimum subtotal</dt><dd>${money.format(coupon.minimum_subtotal_cents / 100)}</dd>
            <dt>Uses</dt><dd>${coupon.uses.toLocaleString()} of ${coupon.max_uses.toLocaleString()}</dd>
          </dl>
          <form class="stack" data-coupon="${encodeURIComponent(coupon.id)}" data-active="${coupon.active}">
            ${formFeedback()}
            <button type="submit" class="button button-outline">${coupon.active ? 'Deactivate' : 'Reactivate'}</button>
          </form>
        </article>`).join('') : emptyState('No promotion codes yet', 'Create a code to share with buyers.')}</div>
      <aside class="panel cart-summary">
        <h2>Create a code</h2>
        <form id="coupon-form" class="stack">
          <label>Code<input name="code" maxlength="40" placeholder="e.g. LOCAL5" autocapitalize="characters" spellcheck="false" required></label>
          <label>Discount (EUR)<input name="amount" type="number" min="0.01" step="0.01" required></label>
          <label>Minimum subtotal (EUR)<input name="minimum" type="number" min="0" step="0.01" value="0" required></label>
          <label>Maximum uses<input name="max_uses" type="number" min="1" step="1" required></label>
          ${formFeedback()}
          <button type="submit" class="button button-primary">${icon('plus')} Create code</button>
        </form>
      </aside>
    </div>
  </section>`);
  const form = main.querySelector<HTMLFormElement>('#coupon-form')!;
  connectForm(form, async data => {
    await api('/api/seller/coupons', 'POST', {
      code: enteredCoupon(data),
      amount_cents: centsFromInput(String(data.get('amount'))),
      minimum_subtotal_cents: centsFromInput(String(data.get('minimum'))),
      max_uses: Number(data.get('max_uses'))
    });
    if (!form.isConnected) return;
    flash = 'Promotion code created.';
    await route(true);
  });
  main.querySelectorAll<HTMLFormElement>('form[data-coupon]').forEach(toggle => {
    connectForm(toggle, async () => {
      const active = toggle.dataset.active === 'false';
      await api(`/api/seller/coupons/${toggle.dataset.coupon}`, 'PATCH', { active });
      if (!toggle.isConnected) return;
      flash = active ? 'Promotion code reactivated.' : 'Promotion code deactivated.';
      await route(true);
    });
  });
}

function pictureEditor(panel: HTMLElement, listing: Listing, message = '', version = ''): void {
  const url = `/api/listings/${encodeURIComponent(listing.id)}/picture`;
  panel.innerHTML = `
    <h2 id="picture-title" tabindex="-1">Listing picture</h2>
    ${listing.picture ? `<figure class="picture-preview">
      ${pictureImage(listing, 'editor-picture', version)}
      <figcaption>${escapeHtml(listing.picture.filename)}</figcaption>
    </figure>` : ''}
    ${message ? `<p class="notice" role="status">${icon('check')} ${message}</p>` : ''}
    <form class="stack">
      <label>${listing.picture ? 'Choose a replacement' : 'Choose a picture'}
        <input name="file" type="file" accept="image/jpeg,image/png,.jpg,.jpeg,.png" aria-describedby="picture-hint" required>
        <small id="picture-hint" class="field-hint">JPEG or PNG, up to 2 MiB.</small>
      </label>
      ${formFeedback()}
      <div class="form-actions">
        <button type="submit" class="button button-primary">${listing.picture ? 'Replace picture' : 'Upload picture'}</button>
        ${listing.picture ? '<button type="submit" class="button button-outline" name="action" value="remove" formnovalidate>Remove picture</button>' : ''}
      </div>
    </form>`;
  connectForm(panel.querySelector('form')!, async data => {
    if (data.get('action') === 'remove') {
      await api(url, 'DELETE');
      if (!panel.isConnected) return;
      pictureEditor(panel, { ...listing, picture: null }, 'Picture removed.');
    } else {
      const file = data.get('file');
      if (!(file instanceof File) || !file.size) throw new Error('Choose a nonempty JPEG or PNG picture.');
      if (file.size > 2 * 1024 * 1024) throw new Error('Pictures must be at most 2 MiB.');
      const updated = await api<Listing>(url, 'PUT', data);
      if (!panel.isConnected) return;
      pictureEditor(panel, updated, 'Picture saved.', `?v=${Date.now()}`);
    }
    panel.querySelector('h2')?.focus();
  });
}

function listingForm(listing?: Listing): void {
  const title = listing ? 'Edit listing' : 'Create a listing';
  updateTitle(title);
  render(`<section class="container narrow editor-page">
    <a href="/seller" data-route class="back-link">${icon('back')} My listings</a>
    <div class="panel">
      <h1>${title}</h1>
      <p class="muted">${listing ? 'Update your item details or change its visibility.' : 'Tell neighbors what you’re offering. You can save a draft or publish when it’s ready.'}</p>
      <form class="stack" id="listing-form">
        <label>Title<input name="title" value="${escapeHtml(listing?.title ?? '')}" placeholder="e.g. Oak bedside table" required></label>
        <label>Description<textarea name="description" rows="5" placeholder="Describe the item and its condition." aria-describedby="description-hint">
${escapeHtml(listing?.description ?? '')}</textarea>
          <small id="description-hint" class="field-hint">Markdown supports paragraphs, emphasis, lists and links.</small>
        </label>
        <div class="form-columns">
          <label>Price (EUR)<input name="price" type="number" inputmode="decimal" min="0.01" max="100000" step="0.01" placeholder="0.00" value="${listing ? (listing.price_cents / 100).toFixed(2) : ''}" required></label>
          <label>Stock<input name="stock" type="number" min="0" max="${Math.max(1000000, listing?.stock ?? 0)}" step="1" value="${listing?.stock ?? 1}" required></label>
        </div>
        <label>Visibility<select name="state">
          <option value="draft" ${listing?.state !== 'active' ? 'selected' : ''}>Draft</option>
          <option value="active" ${listing?.state === 'active' ? 'selected' : ''}>Published</option>
        </select></label>
        ${formFeedback()}
        <div class="form-actions"><button type="submit" class="button button-primary">Save listing ${icon('arrow')}</button>
          ${listing ? '' : '<button type="submit" class="button button-outline" name="action" value="picture">Save and add picture</button>'}
          <a href="/seller" data-route class="button button-outline">Cancel</a></div>
      </form>
    </div>
    ${listing ? '<section class="panel picture-panel" id="picture-panel" aria-labelledby="picture-title"></section>' : ''}
  </section>`);
  if (listing) pictureEditor(main.querySelector<HTMLElement>('#picture-panel')!, listing);
  const form = main.querySelector<HTMLFormElement>('#listing-form')!;
  const initialDescription = form.querySelector('textarea')!.value;
  const stockInput = form.querySelector<HTMLInputElement>('input[name="stock"]')!;
  stockInput.addEventListener('input', () => {
    stockInput.setCustomValidity(stockInput.valueAsNumber > 1000000 && stockInput.valueAsNumber !== listing?.stock
      ? 'Enter a stock value of 1,000,000 or less.' : '');
  });
  connectForm(form, async data => {
    const description = String(data.get('description'));
    const fields: ListingFields = {
      title: String(data.get('title')),
      description: listing && description === initialDescription ? listing.description : description,
      price_cents: centsFromInput(String(data.get('price'))),
      stock: Number(data.get('stock')),
      state: data.get('state') === 'active' ? 'active' : 'draft'
    };
    const saved = listing
      ? await api<Listing>(`/api/listings/${encodeURIComponent(listing.id)}`, 'PATCH',
          Object.fromEntries(Object.entries(fields).filter(([field, value]) => listing[field as keyof ListingFields] !== value)))
      : await api<Listing>('/api/listings', 'POST', fields);
    if (!form.isConnected) return;
    flash = saved.state === 'draft' ? 'Listing saved as a draft.'
      : saved.seller_paused ? 'Listing saved. It will be visible when you reopen your stall.'
      : 'Listing saved and published.';
    go(data.get('action') === 'picture' ? `/seller/edit/${encodeURIComponent(saved.id)}#picture-panel` : '/seller');
  });
}

function listingDetail(listing: Listing, cartQuantity?: number): void {
  updateTitle(listing.title);
  const own = user?.id === listing.seller.id;
  const dashboardListing = own && (listing.state === 'draft' || listing.seller_paused);
  const id = encodeURIComponent(listing.id);
  let action = '';
  if (own) {
    action = `<a href="/seller/edit/${id}" data-route class="button button-primary">Edit listing ${icon('arrow')}</a>`;
  } else if (user) {
    action = `<form id="add-to-cart" class="stack">
        <label>Quantity<input name="quantity" type="number" min="1" max="100" step="1" value="${cartQuantity ?? 1}" required></label>
        ${formFeedback()}
        <button type="submit" class="button button-primary">${icon('bag')} ${cartQuantity === undefined ? 'Add to cart' : 'Update cart'}</button>
      </form>`;
    if (listing.stock) action += `<details class="pickup-contact"><summary>Message the seller</summary>
      <form id="pickup-form" class="stack">
        <label>Message to ${escapeHtml(listing.seller.name)}<textarea name="note" rows="3" maxlength="2000" placeholder="Suggest a pickup day and time" required></textarea></label>
        ${formFeedback()}
        <button type="submit" class="button button-outline">${icon('message')} Request pickup</button>
      </form></details>`;
  } else {
    action = `<a href="${loginPath(location.pathname)}" data-route class="button button-primary">Sign in to add to cart ${icon('arrow')}</a>`;
  }
  render(`<section class="container inner-page detail-page">
    <a href="${dashboardListing ? '/seller' : '/'}" data-route class="back-link">${icon('back')} ${dashboardListing ? 'My listings' : 'Browse the market'}</a>
    <div class="detail-grid">
      <article class="panel detail-main">
        ${listing.picture ? pictureImage(listing, 'detail-picture') : `<span class="empty-icon">${icon('box')}</span>`}
        <h1>${escapeHtml(listing.title)}</h1>
        <p class="muted">Listed by ${escapeHtml(listing.seller.name)}</p>
        ${listing.rendered_description_html ? `<div class="detail-description">${listing.rendered_description_html}</div>` : ''}
      </article>
      <aside class="panel detail-side">
        ${listing.state === 'draft' ? '<span class="pill draft">Draft</span>' : ''}
        ${listing.seller_paused ? '<span class="pill draft">Stall paused</span>' : ''}
        <strong class="detail-price">${money.format(listing.price_cents / 100)}</strong>
        <span class="pill ${listing.stock ? 'active' : 'draft'}">${stockLabel(listing.stock)}</span>
        <div class="pickup-label">${icon('pin')} Local pickup</div>
        ${action}
        ${favoriteControl(listing)}
      </aside>
    </div>
  </section>`);
  const addForm = main.querySelector<HTMLFormElement>('#add-to-cart');
  if (addForm) connectForm(addForm, async data => {
    await api(`/api/cart/items/${id}`, 'PUT', { quantity: Number(data.get('quantity')) });
    flash = cartQuantity === undefined ? 'Item added to your cart.' : 'Cart quantity updated.';
    go('/cart');
  });
  const pickupForm = main.querySelector<HTMLFormElement>('#pickup-form');
  if (pickupForm) connectForm(pickupForm, async data => {
    await api(`/api/listings/${id}/pickups`, 'POST', { note: data.get('note') });
    flash = 'Pickup request sent.';
    go('/pickups');
  });
}

function cartPage({ items, subtotal_cents }: Cart): void {
  updateTitle('Your cart');
  render(`<section class="container inner-page">
    <a href="/" data-route class="back-link">${icon('back')} Browse the market</a>
    <div class="page-heading"><div><h1>Your cart</h1><p class="muted">Prices and stock are checked when you place your order.</p></div></div>
    ${items.length ? `<div class="cart-grid">
      <div class="cart-items">${items.map(item => {
        const id = encodeURIComponent(item.listing_id);
        const short = item.stock < item.quantity;
        const hasPrice = item.unit_price_cents > 0;
        return `<article class="panel cart-item">
          <div class="cart-item-heading">
            <div>
              <h2>${item.available ? `<a href="/listing/${id}" data-route>${escapeHtml(item.title)}</a>` : escapeHtml(item.title)}</h2>
              ${hasPrice ? `<p class="muted">${money.format(item.unit_price_cents / 100)} per item · ${stockLabel(item.stock)}</p>` : ''}
            </div>
            ${hasPrice ? `<p><span class="muted">Line total</span> <strong>${money.format(item.line_total_cents / 100)}</strong></p>` : ''}
          </div>
          <form class="stack" data-cart-item="${id}">
            <div class="cart-item-controls">
              <label>Quantity<input name="quantity" type="number" min="1" max="100" step="1" value="${item.quantity}" required ${item.available ? '' : 'disabled'}></label>
              ${item.available ? '<button type="submit" class="button button-outline" name="action" value="save">Update</button>' : ''}
              <button type="submit" class="button button-quiet" name="action" value="remove" formnovalidate>Remove</button>
            </div>
            ${!item.available ? `<p class="muted">${hasPrice ? 'This seller’s stall is paused. Remove this item or wait for the stall to reopen.' : 'Remove this listing to check out.'}</p>`
              : short ? '<p class="muted">Reduce the quantity or remove this item to check out.</p>' : ''}
            ${formFeedback()}
          </form>
        </article>`;
      }).join('')}</div>
      <aside class="panel cart-summary">
        <h2>Order summary</h2>
        <p class="cart-total"><span>Subtotal</span><strong>${money.format(subtotal_cents / 100)}</strong></p>
        <p class="muted">You’ll pay each seller at pickup.</p>
        <form id="checkout-form" class="stack">
          <label>Promotion code (optional)<input name="code" maxlength="40" autocapitalize="characters" spellcheck="false"></label>
          ${formFeedback()}
          <button type="submit" class="button button-primary">Place pickup order ${icon('arrow')}</button>
        </form>
      </aside>
    </div>` : emptyState('Your cart is empty', 'Add something from the market to get started.',
      `<a href="/" data-route class="text-link">Browse listings ${icon('arrow')}</a>`)}
  </section>`);

  main.querySelectorAll<HTMLFormElement>('[data-cart-item]').forEach(form => {
    connectForm(form, async data => {
      const url = `/api/cart/items/${form.dataset.cartItem}`;
      if (data.get('action') === 'remove') {
        await api(url, 'DELETE');
        flash = 'Item removed.';
      } else {
        await api(url, 'PUT', { quantity: Number(data.get('quantity')) });
        flash = 'Quantity updated.';
      }
      if (location.pathname === '/cart') await route(true);
    });
  });
  const checkoutForm = main.querySelector<HTMLFormElement>('#checkout-form');
  if (checkoutForm) connectForm(checkoutForm, async data => {
    const code = enteredCoupon(data);
    const checkout = await api<Checkout>('/api/checkouts', 'POST', code ? { coupon_code: code } : {});
    if (!checkoutForm.isConnected) return;
    flash = checkout.orders.length === 1 ? 'Your pickup order was placed.' : 'Your pickup orders were placed.';
    go(`/orders?checkout=${encodeURIComponent(checkout.id)}`);
  });
}

function orderStatus(order: SellerOrder): string {
  const classes = { pending: 'draft', ready: 'active', collected: 'collected', cancelled: 'cancelled' };
  return `<span class="pill ${classes[order.status]}">${order.status}</span>`;
}

function orderDate(order: SellerOrder): string {
  const date = new Date(order.created_at).toLocaleDateString('en-IE', { dateStyle: 'medium' });
  return `<time datetime="${escapeHtml(order.created_at)}">${date}</time>`;
}

function orderParty(order: SellerOrder, sellerView: boolean): string {
  return sellerView ? `Buyer: ${escapeHtml(order.buyer.name)}` : `Seller: ${escapeHtml(order.seller.name)}`;
}

function orderTotal(order: SellerOrder, sellerView: boolean): string {
  const label = order.status === 'pending' || order.status === 'ready'
    ? (sellerView ? 'Collect at pickup' : 'Pay at pickup') : 'Order total';
  return `${order.coupon_code ? `<dl class="coupon-facts">
      <dt>Subtotal</dt><dd>${money.format(order.subtotal_cents / 100)}</dd>
      <dt>Discount · ${escapeHtml(order.coupon_code)}</dt><dd>${money.format(-order.discount_cents / 100)}</dd>
    </dl>` : ''}
    <p class="cart-total"><span>${label}</span><strong>${money.format(order.total_cents / 100)}</strong></p>`;
}

function orderActions(order: SellerOrder, sellerView: boolean): string {
  const canCancel = order.status === 'pending';
  const canFulfill = sellerView && (canCancel || order.status === 'ready');
  if (!canCancel && !canFulfill) return '';
  const target = canCancel ? 'ready' : 'collected';
  return `<form class="stack order-action" data-order="${encodeURIComponent(order.id)}">
    ${formFeedback()}
    <div class="form-actions">
      ${canFulfill ? `<button type="submit" name="action" value="${target}" class="button button-primary">Mark ${target}</button>` : ''}
      ${canCancel ? '<button type="submit" name="action" value="cancel" class="button button-outline">Cancel order</button>' : ''}
    </div>
  </form>`;
}

function connectOrderActions(): void {
  const notices = { pending: '', ready: 'Order marked ready for pickup.', collected: 'Order marked collected.', cancelled: 'Order cancelled.' };
  main.querySelectorAll<HTMLFormElement>('form[data-order]').forEach(form => {
    connectForm(form, async data => {
      const action = data.get('action');
      if (typeof action !== 'string') return;
      const order = await api<SellerOrder>(`/api/orders/${form.dataset.order}/${action}`, 'POST', {});
      if (!form.isConnected) return;
      flash = notices[order.status];
      await route(true);
    });
  });
}

function ordersPage(orders: SellerOrder[], sellerView = false): void {
  const checkout = sellerView ? null : new URLSearchParams(location.search).get('checkout');
  const statusOrder = { pending: 0, ready: 1, collected: 2, cancelled: 3 };
  const visible = sellerView
    ? [...orders].sort((a, b) => statusOrder[a.status] - statusOrder[b.status])
    : checkout ? orders.filter(order => order.checkout_id === checkout) : orders;
  const title = sellerView ? 'Pickup queue' : checkout ? 'Pickup orders placed' : 'My orders';
  updateTitle(title);
  render(`<section class="container inner-page">
    ${checkout ? `<a href="/orders" data-route class="back-link">${icon('back')} All orders</a>` : ''}
    <div class="page-heading"><h1>${title}</h1>
      ${sellerView ? `<div class="export-controls">
        <select id="export-status" aria-label="Export status">
          <option value="">All statuses</option>
          <option value="pending">Pending</option><option value="ready">Ready</option>
          <option value="collected">Collected</option><option value="cancelled">Cancelled</option>
        </select>
        <a id="export-orders" href="/api/seller/orders/export" class="button button-outline" download>Export CSV</a>
      </div>` : ''}
    </div>
    <div class="pickup-list">
      ${visible.length ? visible.map(order => {
        const [first, ...others] = order.lines;
        const title = first ? escapeHtml(first.title) : 'Pickup order';
        const more = others.length ? ` <span class="order-more">+ ${others.length} more</span>` : '';
        return `<article class="panel order-card">
          <div class="pickup-top"><h2>${title}${more}</h2>${orderStatus(order)}</div>
          <p class="muted">${orderParty(order, sellerView)} · ${orderDate(order)}</p>
          ${orderTotal(order, sellerView)}
          <div class="order-controls">
            <a href="/orders/${encodeURIComponent(order.id)}" data-route class="text-link">View order ${icon('arrow')}</a>
            ${orderActions(order, sellerView)}
          </div>
        </article>`;
      }).join('') : sellerView
        ? emptyState('No orders to fulfill', 'Orders for your listings will appear here.',
            `<a href="/seller" data-route class="text-link">My listings ${icon('arrow')}</a>`)
        : emptyState('No pickup orders', 'Your purchases will appear here.',
            `<a href="/" data-route class="text-link">Browse listings ${icon('arrow')}</a>`)}
    </div>
  </section>`);
  const exportStatus = main.querySelector<HTMLSelectElement>('#export-status');
  const exportLink = main.querySelector<HTMLAnchorElement>('#export-orders');
  if (exportStatus && exportLink) {
    exportStatus.addEventListener('change', () => {
      exportLink.href = '/api/seller/orders/export' + (exportStatus.value
        ? `?status=${encodeURIComponent(exportStatus.value)}` : '');
    });
  }
  connectOrderActions();
}

function orderDetail(order: SellerOrder): void {
  const sellerView = user?.id === order.seller.id;
  updateTitle('Order details');
  render(`<section class="container narrow">
    <a href="${sellerView ? '/seller/orders' : '/orders'}" data-route class="back-link">${icon('back')} ${sellerView ? 'Pickup queue' : 'My orders'}</a>
    <article class="panel">
      <div class="pickup-top"><h1>Order details</h1>${orderStatus(order)}</div>
      <p class="muted">${orderParty(order, sellerView)} · ${orderDate(order)}</p>
      <ul class="order-lines">${order.lines.map(line => `<li>
        <div><strong>${escapeHtml(line.title)}</strong><p class="muted">${line.quantity} × ${money.format(line.unit_price_cents / 100)}</p></div>
        <strong>${money.format(line.line_total_cents / 100)}</strong>
      </li>`).join('')}</ul>
      ${orderTotal(order, sellerView)}
      ${orderActions(order, sellerView)}
    </article>
  </section>`);
  connectOrderActions();
}

function pickupPage(pickups: Pickup[]): void {
  updateTitle('Pickups');
  render(`<section class="container inner-page">
    <div class="page-heading"><div><h1>Pickups</h1><p class="muted">Arrange pickup times with neighbors and see their replies.</p></div></div>
    <div class="pickup-list">
      ${pickups.length ? pickups.map(pickup => {
        const incoming = user?.id === pickup.seller.id;
        const canRespond = incoming && pickup.status === 'pending';
        return `<article class="panel pickup-card">
          <div class="pickup-top"><h2>${escapeHtml(pickup.title)}</h2><span class="pill ${pickup.status === 'accepted' ? 'active' : 'draft'}">${pickup.status}</span></div>
          <p class="muted">${incoming ? 'From ' + escapeHtml(pickup.buyer.name) : 'To ' + escapeHtml(pickup.seller.name)}</p>
          <p class="pickup-note">${escapeHtml(pickup.note)}</p>
          ${pickup.reply !== null ? `<p class="pickup-note"><strong>Seller reply</strong><br>${escapeHtml(pickup.reply)}</p>` : ''}
          ${canRespond ? `<form class="stack" data-pickup="${encodeURIComponent(pickup.id)}">
            <label>Reply<textarea name="reply" rows="3" maxlength="2000" placeholder="Share a pickup time and meeting spot, or explain why you need to decline." required></textarea></label>
            ${formFeedback()}
            <div class="form-actions"><button type="submit" name="status" value="accepted" class="button button-primary">Accept</button>
              <button type="submit" name="status" value="declined" class="button button-outline">Decline</button></div>
          </form>` : ''}
        </article>`;
      }).join('') : emptyState('No pickup requests', 'Requests you send or receive will appear here.',
        `<a href="/" data-route class="text-link">Browse listings ${icon('arrow')}</a>`, 'message')}
    </div>
  </section>`);
  main.querySelectorAll<HTMLFormElement>('form[data-pickup]').forEach(form => {
    connectForm(form, async data => {
      await api(`/api/pickups/${form.dataset.pickup}`, 'PATCH', { reply: data.get('reply'), status: data.get('status') });
      flash = 'Pickup reply sent.';
      await route();
    });
  });
}

async function route(focus = false): Promise<void> {
  const version = ++renderVersion;
  const path = location.pathname.replace(/\/+$/, '') || '/';
  navigation();
  main.innerHTML = '<p class="container loading" role="status">Loading…</p>';
  const protectedPage = path === '/seller' || path.startsWith('/seller/') || path.startsWith('/orders/')
    || ['/cart', '/orders', '/pickups', '/favorites'].includes(path);
  if (!user && protectedPage) {
    go(loginPath(location.pathname), true);
    return;
  }
  try {
    if (path === '/') {
      const [sellers, favorites] = await Promise.all([api<Listing['seller'][]>('/api/listing-sellers'),
        user ? api<Listing[]>('/api/favorites') : []]);
      if (version === renderVersion) {
        favoriteIds = new Set(favorites.map(listing => listing.id));
        catalog(sellers);
      }
    } else if (path === '/favorites') {
      const listings = await api<Listing[]>('/api/favorites');
      if (version === renderVersion) {
        favoriteIds = new Set(listings.map(listing => listing.id));
        favoritesPage(listings);
      }
    } else if (path === '/login' || path === '/register') {
      if (user && safeReturn() !== path) {
        go(safeReturn(), true);
        return;
      }
      accountPage(path === '/register');
    } else if (path === '/seller') {
      const [listings, profile] = await Promise.all([
        api<Listing[]>('/api/seller/listings'), api<SellerProfile>('/api/seller/profile')
      ]);
      if (version === renderVersion) sellerPage(listings, profile);
    } else if (path === '/seller/new') {
      listingForm();
    } else if (path === '/seller/coupons') {
      const coupons = await api<Coupon[]>('/api/seller/coupons');
      if (version === renderVersion) couponsPage(coupons);
    } else if (path.startsWith('/seller/edit/') || path.startsWith('/listing/')) {
      const id = encodeURIComponent(decodeURIComponent(path.split('/').at(-1)!));
      const listing = await api<Listing>(`/api/listings/${id}`);
      if (version !== renderVersion) return;
      if (path.startsWith('/seller/edit/')) {
        if (listing.seller.id !== user?.id) throw new RequestError(403, 'Only the seller can edit this listing.');
        listingForm(listing);
      } else {
        const [cart, favorites] = await Promise.all([
          user && user.id !== listing.seller.id ? api<Cart>('/api/cart') : undefined,
          user && listing.state === 'active' ? api<Listing[]>('/api/favorites') : []
        ]);
        if (version === renderVersion) {
          favoriteIds = new Set(favorites.map(item => item.id));
          listingDetail(listing, cart?.items.find(item => item.listing_id === listing.id)?.quantity);
        }
      }
    } else if (path === '/cart') {
      const cart = await api<Cart>('/api/cart');
      if (version === renderVersion) cartPage(cart);
    } else if (path === '/orders' || path === '/seller/orders') {
      const orders = await api<SellerOrder[]>(`/api${path}`);
      if (version === renderVersion) ordersPage(orders, path === '/seller/orders');
    } else if (path.startsWith('/orders/')) {
      const order = await api<SellerOrder>(`/api${path}`);
      if (version === renderVersion) orderDetail(order);
    } else if (path === '/pickups') {
      const pickups = await api<Pickup[]>('/api/pickups');
      if (version === renderVersion) pickupPage(pickups);
    } else {
      throw new RequestError(404, 'Page not found.');
    }
  } catch (problem) {
    if (version !== renderVersion) return;
    if (problem instanceof RequestError && problem.status === 401 && (protectedPage || user)) {
      user = null;
      if (protectedPage) go(loginPath(location.pathname), true);
      else await route(focus);
      return;
    }
    const message = problem instanceof RequestError ? problem.message : 'Please try again in a moment.';
    updateTitle('Page unavailable');
    render(`<section class="container inner-page">${emptyState('Page unavailable', escapeHtml(message),
      `<a href="/" data-route class="text-link">Back to the market ${icon('arrow')}</a>`)}</section>`);
  }
  if (version === renderVersion && focus) {
    window.scrollTo(0, 0);
    main.focus({ preventScroll: true });
  }
  if (version === renderVersion && location.hash === '#catalog') {
    document.getElementById('catalog')?.scrollIntoView();
  }
  if (version === renderVersion && location.hash === '#picture-panel') {
    document.getElementById('picture-title')?.focus();
  }
}

document.addEventListener('click', async event => {
  const element = event.target as Element;
  const favorite = element.closest<HTMLButtonElement>('[data-favorite]');
  if (favorite && !favorite.disabled) {
    const id = favorite.dataset.favorite!;
    const save = favorite.getAttribute('aria-pressed') !== 'true';
    const feedback = favorite.parentElement!.querySelector<HTMLElement>('.form-error')!;
    feedback.hidden = true;
    favorite.disabled = true;
    try {
      await api(`/api/favorites/${encodeURIComponent(id)}`, save ? 'PUT' : 'DELETE');
      if (!favorite.isConnected) return;
      if (save) favoriteIds.add(id);
      else favoriteIds.delete(id);
      if (location.pathname === '/favorites') {
        flash = 'Listing removed from favorites.';
        await route(true);
      } else {
        favorite.setAttribute('aria-pressed', String(save));
        favorite.querySelector('span')!.textContent = save ? 'Saved' : 'Save';
      }
    } catch (problem) {
      feedback.textContent = problem instanceof RequestError ? problem.message : 'Could not update favorites.';
      feedback.hidden = false;
    } finally {
      favorite.disabled = false;
    }
    return;
  }
  const link = element.closest<HTMLAnchorElement>('a[data-route]');
  if (link && event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
    event.preventDefault();
    go(link.pathname + link.search + link.hash);
  }
  const logout = element.closest<HTMLButtonElement>('[data-logout]');
  if (!logout || logout.disabled) return;
  logout.disabled = true;
  try {
    await api('/api/session', 'DELETE');
    user = null;
    flash = 'You’ve signed out.';
    go('/');
  } catch {
    logout.disabled = false;
    const feedback = document.createElement('p');
    feedback.className = 'container notice';
    feedback.setAttribute('role', 'alert');
    feedback.textContent = 'Could not sign out. Please try again.';
    main.prepend(feedback);
  }
});

window.addEventListener('popstate', () => { void route(); });

async function init(): Promise<void> {
  navigation();
  try {
    user = (await api<{ user: User }>('/api/session')).user;
  } catch {
    user = null;
  }
  await route();
}
void init();
