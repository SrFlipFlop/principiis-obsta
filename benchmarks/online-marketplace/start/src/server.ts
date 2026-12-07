import { createHash, randomBytes, randomUUID, scrypt, timingSafeEqual } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import busboy from 'busboy';
import express, { type ErrorRequestHandler, type Request, type Response } from 'express';
import { imageSize } from 'image-size';
import MarkdownIt from 'markdown-it';
import { catalogQuery, FilterError, queryString } from './catalog.js';
import { cartItem, CheckoutConflict, planCheckout, summarizeCart, type CartListing } from './purchases.js';
import type { Checkout, Coupon, Listing, ListingFields, OrderLine, Pickup, SellerOrder, SellerProfile, User } from './types.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const dataDir = process.env.MARKET_DATA_DIR || './data';
mkdirSync(dataDir, { recursive: true });
const db = new DatabaseSync(join(dataDir, 'cornerstall.sqlite'));
const listingColumns = `
  id TEXT PRIMARY KEY COLLATE BINARY,
  seller_id TEXT NOT NULL REFERENCES users(id),
  title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  description TEXT NOT NULL,
  price_cents INTEGER NOT NULL CHECK (price_cents BETWEEN 1 AND 10000000),
  stock INTEGER NOT NULL CHECK (stock >= 0),
  state TEXT NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'active'))
`;
const orderColumns = `
  id TEXT PRIMARY KEY,
  checkout_id TEXT NOT NULL REFERENCES checkouts(id),
  seller_id TEXT NOT NULL REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'collected', 'cancelled')),
  subtotal_cents INTEGER NOT NULL,
  discount_cents INTEGER NOT NULL DEFAULT 0,
  total_cents INTEGER NOT NULL,
  coupon_code TEXT,
  UNIQUE (checkout_id, seller_id)
`;
const listingIndexes = `
  CREATE INDEX IF NOT EXISTS listing_state ON listings (state, id);
  CREATE INDEX IF NOT EXISTS listing_seller ON listings (seller_id, id);
`;
const orderIndex = 'CREATE INDEX IF NOT EXISTS order_seller ON orders (seller_id);';
db.exec(`
  PRAGMA busy_timeout = 5000;
  PRAGMA journal_mode = WAL;
  PRAGMA foreign_keys = ON;

  CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1))
  ) STRICT;

  CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    expires_at INTEGER NOT NULL
  ) STRICT;

  CREATE TABLE IF NOT EXISTS listings (${listingColumns}) STRICT;
  ${listingIndexes}

  CREATE TABLE IF NOT EXISTS listing_pictures (
    listing_id TEXT PRIMARY KEY REFERENCES listings(id),
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png')),
    bytes BLOB NOT NULL CHECK (length(bytes) BETWEEN 1 AND 2097152)
  ) STRICT;

  CREATE TABLE IF NOT EXISTS pickups (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id),
    buyer_id TEXT NOT NULL REFERENCES users(id),
    note TEXT NOT NULL,
    reply TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'declined')),
    created_at INTEGER NOT NULL
  ) STRICT;
  CREATE UNIQUE INDEX IF NOT EXISTS pending_pickup
    ON pickups (listing_id, buyer_id) WHERE status = 'pending';

  CREATE TABLE IF NOT EXISTS cart_items (
    buyer_id TEXT NOT NULL REFERENCES users(id),
    listing_id TEXT NOT NULL REFERENCES listings(id),
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 100),
    PRIMARY KEY (buyer_id, listing_id)
  ) STRICT;

  CREATE TABLE IF NOT EXISTS favorites (
    buyer_id TEXT NOT NULL REFERENCES users(id),
    listing_id TEXT NOT NULL REFERENCES listings(id),
    PRIMARY KEY (buyer_id, listing_id)
  ) STRICT;

  CREATE TABLE IF NOT EXISTS catalog_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    cursor_key BLOB NOT NULL
  ) STRICT;

  CREATE TABLE IF NOT EXISTS checkouts (
    id TEXT PRIMARY KEY,
    buyer_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
  ) STRICT;
  CREATE INDEX IF NOT EXISTS checkout_buyer ON checkouts (buyer_id);

  CREATE TABLE IF NOT EXISTS orders (${orderColumns}) STRICT;
  ${orderIndex}

  CREATE TABLE IF NOT EXISTS order_lines (
    order_id TEXT NOT NULL REFERENCES orders(id),
    listing_id TEXT NOT NULL REFERENCES listings(id),
    title TEXT NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    line_total_cents INTEGER NOT NULL,
    PRIMARY KEY (order_id, listing_id)
  ) STRICT;

  CREATE TABLE IF NOT EXISTS coupons (
    id TEXT PRIMARY KEY,
    seller_id TEXT NOT NULL REFERENCES users(id),
    code TEXT NOT NULL COLLATE NOCASE UNIQUE,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    minimum_subtotal_cents INTEGER NOT NULL CHECK (minimum_subtotal_cents >= 0),
    max_uses INTEGER NOT NULL CHECK (max_uses > 0),
    uses INTEGER NOT NULL DEFAULT 0 CHECK (uses BETWEEN 0 AND max_uses),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
  ) STRICT;
  CREATE INDEX IF NOT EXISTS coupon_seller ON coupons (seller_id, id);
`);

interface ListingRow extends ListingFields {
  id: string;
  seller_id: string;
  seller_name: string;
  seller_paused: number;
  available: number;
  picture_filename: string | null;
  picture_size: number | null;
}

interface PickupRow extends Omit<Pickup, 'buyer' | 'seller'> {
  buyer_id: string;
  buyer_name: string;
  seller_id: string;
  seller_name: string;
}

const publicListing = "l.state = 'active' AND u.paused = 0";
const listingSelect = `
  SELECT l.id, l.title, l.description, l.price_cents, l.stock, l.state,
    l.seller_id, u.name AS seller_name, u.paused AS seller_paused, (${publicListing}) AS available,
    p.filename AS picture_filename, length(p.bytes) AS picture_size
  FROM listings l JOIN users u ON u.id = l.seller_id
  LEFT JOIN listing_pictures p ON p.listing_id = l.id
`;
const pickupSelect = `
  SELECT p.id, p.listing_id,
    CASE WHEN l.state = 'active' THEN l.title ELSE 'Unavailable listing' END AS title,
    p.buyer_id, b.name AS buyer_name,
    l.seller_id, s.name AS seller_name, p.note, p.reply, p.status
  FROM pickups p JOIN listings l ON l.id = p.listing_id
  JOIN users b ON b.id = p.buyer_id JOIN users s ON s.id = l.seller_id
`;

const markdown = new MarkdownIt({ html: false }).disable('image');

function listingJson(row: ListingRow, owner = false): Listing {
  const { seller_id, seller_name, seller_paused, available: _available, picture_filename, picture_size, ...listing } = row;
  return {
    ...listing,
    seller: { id: seller_id, name: seller_name },
    ...(owner ? { seller_paused: seller_paused === 1 } : {}),
    rendered_description_html: markdown.render(listing.description),
    picture: picture_filename !== null && picture_size !== null ? {
      filename: picture_filename,
      size: picture_size,
      url: `/api/listings/${encodeURIComponent(listing.id)}/picture`
    } : null
  };
}

function pickupJson({ seller_id, seller_name, buyer_id, buyer_name, ...pickup }: PickupRow): Pickup {
  return { ...pickup, seller: { id: seller_id, name: seller_name }, buyer: { id: buyer_id, name: buyer_name } };
}

class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function writeTransaction<T>(work: () => T): T {
  db.exec('BEGIN IMMEDIATE');
  try {
    const result = work();
    db.exec('COMMIT');
    return result;
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
}

// Rebuild the parent tables in place so their dependent rows keep the same keys.
db.exec('PRAGMA foreign_keys = OFF');
try {
  writeTransaction(() => {
    const tableDefinition = db.prepare("SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?");
    if (!db.prepare('PRAGMA table_info(users)').all().some(column => column.name === 'paused')) {
      db.exec('ALTER TABLE users ADD COLUMN paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1))');
    }
    const oldStockCap = String(tableDefinition.get('listings')?.sql).includes('stock BETWEEN 0 AND 1000000');
    const oldOrderStatuses = !String(tableDefinition.get('orders')?.sql).includes("'cancelled'");
    if (oldStockCap) {
      db.exec(`
        CREATE TABLE listings_new (${listingColumns}) STRICT;
        INSERT INTO listings_new (id, seller_id, title, description, price_cents, stock, state)
          SELECT id, seller_id, title, description, price_cents, stock, state FROM listings;
        DROP TABLE listings;
        ALTER TABLE listings_new RENAME TO listings;
        ${listingIndexes}
      `);
    }
    if (oldOrderStatuses) {
      const hasCoupon = db.prepare('PRAGMA table_info(orders)').all().some(column => column.name === 'coupon_code');
      db.exec(`
        CREATE TABLE orders_new (${orderColumns}) STRICT;
        INSERT INTO orders_new (id, checkout_id, seller_id, status, subtotal_cents, discount_cents, total_cents, coupon_code)
          SELECT id, checkout_id, seller_id, status, subtotal_cents, discount_cents, total_cents,
            ${hasCoupon ? 'coupon_code' : 'NULL'} FROM orders;
        DROP TABLE orders;
        ALTER TABLE orders_new RENAME TO orders;
        ${orderIndex}
      `);
    }
    if ((oldStockCap || oldOrderStatuses) && db.prepare('PRAGMA foreign_key_check').get()) {
      throw new Error('Cornerstall database migration failed its foreign key check.');
    }
  });
} finally {
  db.exec('PRAGMA foreign_keys = ON');
}

const listingById = db.prepare(`${listingSelect} WHERE l.id = ?`);
const pickupById = db.prepare(`${pickupSelect} WHERE p.id = ?`);

function bodyOf(request: Request): Record<string, unknown> {
  const body: unknown = request.body;
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    throw new ApiError(400, 'Send a JSON object.');
  }
  return body as Record<string, unknown>;
}

function emailOf(value: unknown): string {
  if (typeof value !== 'string' || value.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim())) {
    throw new ApiError(400, 'Enter a valid email address.');
  }
  return value.trim().toLowerCase();
}

const deriveKey = promisify(scrypt);
const sessionName = 'cornerstall_session';
const sessionLifetime = 30 * 24 * 60 * 60 * 1000;

function tokenHash(token: string): string {
  return createHash('sha256').update(token).digest('hex');
}

function sessionHash(request: Request): string | undefined {
  const cookie = (request.headers.cookie || '').split(';').map(part => part.trim())
    .find(part => part.startsWith(`${sessionName}=`));
  const token = cookie?.slice(sessionName.length + 1);
  return token && /^[a-f0-9]{64}$/.test(token) ? tokenHash(token) : undefined;
}

const sessionUser = db.prepare(`
  SELECT u.id, u.email, u.name FROM sessions s JOIN users u ON u.id = s.user_id
  WHERE s.token_hash = ? AND s.expires_at > ?
`);

function currentUser(request: Request): User | undefined {
  const hash = sessionHash(request);
  return hash ? sessionUser.get(hash, Date.now()) as User | undefined : undefined;
}

function requireUser(request: Request): User {
  const user = currentUser(request);
  if (!user) throw new ApiError(401, 'Sign in to continue.');
  return user;
}

function listingFields(body: Record<string, unknown>, previous?: ListingFields): ListingFields {
  const title = Object.hasOwn(body, 'title') ? body.title : previous?.title;
  const description = Object.hasOwn(body, 'description') ? body.description : previous?.description;
  const price = Object.hasOwn(body, 'price_cents') ? body.price_cents : previous?.price_cents;
  const stock = Object.hasOwn(body, 'stock') ? body.stock : previous?.stock;
  const state = Object.hasOwn(body, 'state') ? body.state : previous?.state ?? 'draft';

  if (typeof title !== 'string' || !title.trim() || Array.from(title).length > 200 || title.includes('\0')) {
    throw new ApiError(400, 'Enter a title between 1 and 200 characters.');
  }
  if (typeof description !== 'string') throw new ApiError(400, 'Enter a text description.');
  if (typeof price !== 'number' || !Number.isInteger(price) || price < 1 || price > 10000000) {
    throw new ApiError(400, 'Price must be a whole number of cents between 1 and 10,000,000.');
  }
  if (typeof stock !== 'number' || !Number.isInteger(stock) || stock < 0 ||
      (Object.hasOwn(body, 'stock') && stock > 1000000)) {
    throw new ApiError(400, 'Stock must be a whole number between 0 and 1,000,000.');
  }
  if (state !== 'draft' && state !== 'active') throw new ApiError(400, 'Choose draft or active.');
  return { title, description, price_cents: price, stock, state };
}

function pickupMessage(value: unknown): string {
  if (typeof value !== 'string' || !value.trim() || value.length > 2000) {
    throw new ApiError(400, 'Enter a message between 1 and 2,000 characters.');
  }
  return value.trim();
}

const app = express();
app.disable('x-powered-by');
app.use((_request, response, next) => {
  response.set({
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'same-origin',
    'Content-Security-Policy': "default-src 'self'; img-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
  });
  next();
});
app.get('/ready', (_request, response) => response.status(200).send('ready'));
app.use('/api', (_request, response, next) => {
  response.set('Cache-Control', 'no-store');
  next();
});
app.use('/api', express.json({ limit: '1mb' }));

const insertUser = db.prepare('INSERT INTO users (id, email, name, salt, password_hash) VALUES (?, ?, ?, ?, ?) ON CONFLICT(email) DO NOTHING');
app.post('/api/users', async (request, response) => {
  const body = bodyOf(request);
  const email = emailOf(body.email);
  if (typeof body.name !== 'string' || !body.name.trim() || body.name.length > 200) {
    throw new ApiError(400, 'Enter a name between 1 and 200 characters.');
  }
  if (typeof body.password !== 'string' || !body.password.length || body.password.length > 1024) {
    throw new ApiError(400, 'Enter a password between 1 and 1,024 characters.');
  }
  const user = { id: randomUUID(), email, name: body.name.trim() };
  const salt = randomBytes(16).toString('hex');
  const hash = await deriveKey(body.password, salt, 64) as Buffer;
  if (!insertUser.run(user.id, user.email, user.name, salt, hash.toString('hex')).changes) {
    throw new ApiError(409, 'An account already uses this email.');
  }
  response.status(201).json(user);
});

const credentials = db.prepare('SELECT id, email, name, salt, password_hash FROM users WHERE email = ?');
const removeSession = db.prepare('DELETE FROM sessions WHERE token_hash = ?');
const insertSession = db.prepare('INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)');
const removeExpiredSessions = db.prepare('DELETE FROM sessions WHERE expires_at <= ?');
function cookieOptions(request: Request) {
  return { httpOnly: true, sameSite: 'lax' as const, secure: request.secure, path: '/' };
}

app.post('/api/session', async (request, response) => {
  const body = bodyOf(request);
  const email = typeof body.email === 'string' ? body.email.trim().toLowerCase() : '';
  if (typeof body.password !== 'string' || !body.password.length || body.password.length > 1024) {
    throw new ApiError(401, 'Email or password is incorrect.');
  }
  const row = credentials.get(email) as (User & { salt: string; password_hash: string }) | undefined;
  const hash = await deriveKey(body.password, row?.salt ?? '00000000000000000000000000000000', 64) as Buffer;
  if (!row || !timingSafeEqual(hash, Buffer.from(row.password_hash, 'hex'))) {
    throw new ApiError(401, 'Email or password is incorrect.');
  }
  const oldHash = sessionHash(request);
  const token = randomBytes(32).toString('hex');
  const now = Date.now();
  removeExpiredSessions.run(now);
  insertSession.run(tokenHash(token), row.id, now + sessionLifetime);
  if (oldHash) removeSession.run(oldHash);
  response.cookie(sessionName, token, { ...cookieOptions(request), maxAge: sessionLifetime });
  response.json({ user: { id: row.id, email: row.email, name: row.name } });
});

app.get('/api/session', (request, response) => response.json({ user: requireUser(request) }));
app.delete('/api/session', (request, response) => {
  const hash = sessionHash(request);
  if (hash) removeSession.run(hash);
  response.clearCookie(sessionName, cookieOptions(request)).status(204).end();
});

db.prepare('INSERT OR IGNORE INTO catalog_settings (id, cursor_key) VALUES (1, ?)').run(randomBytes(32));
const cursorKey = db.prepare('SELECT cursor_key FROM catalog_settings WHERE id = 1').get()!.cursor_key as Uint8Array;
db.function('catalog_contains', { deterministic: true }, (value, query) =>
  Number(String(value).toLowerCase().includes(String(query).toLowerCase())));
const listingSellers = db.prepare(`
  SELECT DISTINCT u.id, u.name FROM listings l JOIN users u ON u.id = l.seller_id
  WHERE ${publicListing} ORDER BY u.name COLLATE NOCASE, u.id
`);
const favoriteListings = db.prepare(`${listingSelect}
  JOIN favorites f ON f.listing_id = l.id
  WHERE ${publicListing} AND f.buyer_id = ? ORDER BY l.id
`);
const saveFavorite = db.prepare(`
  INSERT INTO favorites (buyer_id, listing_id)
  VALUES (?, ?) ON CONFLICT DO NOTHING
`);
const publicListingId = db.prepare(`
  SELECT l.id FROM listings l JOIN users u ON u.id = l.seller_id
  WHERE l.id = ? AND ${publicListing}
`);
const removeFavorite = db.prepare('DELETE FROM favorites WHERE buyer_id = ? AND listing_id = ?');
const sellerListings = db.prepare(`${listingSelect} WHERE l.seller_id = ? ORDER BY l.id`);
const insertListing = db.prepare(`
  INSERT INTO listings (id, seller_id, title, description, price_cents, stock, state)
  VALUES (?, ?, ?, ?, ?, ?, ?)
`);
const updateListing = db.prepare(`
  UPDATE listings SET title = ?, description = ?, price_cents = ?, stock = ?, state = ? WHERE id = ?
`);

function editableListing(id: string, user: User): ListingRow {
  const row = listingById.get(id) as ListingRow | undefined;
  if (!row || (!row.available && row.seller_id !== user.id)) throw new ApiError(404, 'Listing not found.');
  if (row.seller_id !== user.id) throw new ApiError(403, 'Only the seller can edit this listing.');
  return row;
}

app.get('/api/listings', (request, response) => {
  const { q, sellerId, inStock, pageSize, after, encodeCursor } = catalogQuery(request.query, cursorKey);
  const conditions = [publicListing];
  const params: (number | string)[] = [];
  if (q !== undefined) {
    conditions.push('(catalog_contains(l.title, ?) OR catalog_contains(l.description, ?))');
    params.push(q, q);
  }
  if (sellerId !== undefined) {
    conditions.push('l.seller_id = ?');
    params.push(sellerId);
  }
  if (inStock !== undefined) conditions.push(inStock === 'true' ? 'l.stock > 0' : 'l.stock = 0');
  if (after !== undefined) {
    conditions.push('l.id > ?');
    params.push(after);
  }
  if (pageSize !== undefined) params.push(pageSize + 1);
  const rows = db.prepare(`${listingSelect} WHERE ${conditions.join(' AND ')}
    ORDER BY l.id ${pageSize === undefined ? '' : 'LIMIT ?'}`).all(...params) as unknown as ListingRow[];
  if (pageSize === undefined) {
    response.json(rows.map(row => listingJson(row)));
    return;
  }
  response.json({
    items: rows.slice(0, pageSize).map(row => listingJson(row)),
    next_cursor: rows.length > pageSize ? encodeCursor(rows[pageSize - 1].id) : null
  });
});
app.get('/api/listing-sellers', (_request, response) => response.json(listingSellers.all()));
app.get('/api/favorites', (request, response) => {
  const user = requireUser(request);
  response.json((favoriteListings.all(user.id) as unknown as ListingRow[]).map(row => listingJson(row)));
});
app.put('/api/favorites/:listingId', (request, response) => {
  const user = requireUser(request);
  const id = request.params.listingId;
  writeTransaction(() => {
    if (!publicListingId.get(id)) throw new ApiError(404, 'Listing not found.');
    saveFavorite.run(user.id, id);
  });
  response.status(204).end();
});
app.delete('/api/favorites/:listingId', (request, response) => {
  const user = requireUser(request);
  removeFavorite.run(user.id, request.params.listingId);
  response.status(204).end();
});
const selectSellerProfile = db.prepare('SELECT id, name, paused FROM users WHERE id = ?');
const updateSellerProfile = db.prepare('UPDATE users SET paused = ? WHERE id = ? RETURNING id, name, paused');
type SellerProfileRow = Omit<SellerProfile, 'paused'> & { paused: number };
function sellerProfileJson(row: SellerProfileRow): SellerProfile {
  return { ...row, paused: row.paused === 1 };
}
app.get('/api/seller/profile', (request, response) => {
  const user = requireUser(request);
  response.json(sellerProfileJson(selectSellerProfile.get(user.id) as SellerProfileRow));
});
app.patch('/api/seller/profile', (request, response) => {
  const user = requireUser(request);
  const { paused } = bodyOf(request);
  if (typeof paused !== 'boolean') throw new ApiError(400, 'Supply paused as a boolean.');
  const profile = updateSellerProfile.get(Number(paused), user.id) as SellerProfileRow;
  response.json(sellerProfileJson(profile));
});
app.get('/api/seller/listings', (request, response) => {
  const user = requireUser(request);
  response.json((sellerListings.all(user.id) as unknown as ListingRow[]).map(row => listingJson(row, true)));
});
app.get('/api/listings/:id', (request, response) => {
  const row = listingById.get(request.params.id) as ListingRow | undefined;
  const owner = currentUser(request)?.id === row?.seller_id;
  if (!row || (!row.available && !owner)) {
    throw new ApiError(404, 'Listing not found.');
  }
  response.json(listingJson(row, owner));
});
app.post('/api/listings', (request, response) => {
  const user = requireUser(request);
  const fields = listingFields(bodyOf(request));
  const id = randomUUID();
  insertListing.run(id, user.id, fields.title, fields.description, fields.price_cents, fields.stock, fields.state);
  response.status(201).json(listingJson(listingById.get(id) as unknown as ListingRow, true));
});
app.patch('/api/listings/:id', (request, response) => {
  const user = requireUser(request);
  const body = bodyOf(request);
  const listing = writeTransaction(() => {
    const row = editableListing(request.params.id, user);
    const fields = listingFields(body, row);
    updateListing.run(fields.title, fields.description, fields.price_cents, fields.stock, fields.state, row.id);
    return listingJson({ ...row, ...fields }, true);
  });
  response.json(listing);
});

const maxPictureSize = 2 * 1024 * 1024;
const readPicture = db.prepare(`
  SELECT p.content_type, p.bytes FROM listing_pictures p JOIN listings l ON l.id = p.listing_id
  JOIN users u ON u.id = l.seller_id
  WHERE l.id = ? AND ((${publicListing}) OR l.seller_id = ?)
`);
const savePicture = db.prepare(`
  INSERT INTO listing_pictures (listing_id, filename, content_type, bytes) VALUES (?, ?, ?, ?)
  ON CONFLICT (listing_id) DO UPDATE SET
    filename = excluded.filename, content_type = excluded.content_type, bytes = excluded.bytes
`);
const deletePicture = db.prepare('DELETE FROM listing_pictures WHERE listing_id = ?');

async function uploadedPicture(request: Request) {
  if (!request.is('multipart/form-data') || !Buffer.isBuffer(request.body)) {
    throw new ApiError(400, 'Send a multipart picture in the file field.');
  }
  const invalidForm = new ApiError(400, 'Send one picture in the file field.');
  let parser;
  try {
    parser = busboy({
      headers: request.headers,
      defParamCharset: 'utf8',
      preservePath: true,
      limits: { fileSize: maxPictureSize + 1, files: 1, fields: 8, fieldSize: 1024 }
    });
  } catch {
    throw invalidForm;
  }

  const chunks: Buffer[] = [];
  let filename: string | undefined;
  await new Promise<void>((resolve, reject) => {
    parser.on('file', (field, stream, info) => {
      stream.on('error', () => reject(invalidForm));
      if (field !== 'file' || !info.filename) {
        stream.resume();
        reject(invalidForm);
        return;
      }
      filename = info.filename;
      stream.on('data', chunk => chunks.push(chunk));
      stream.on('limit', () => reject(new ApiError(413, 'Pictures must be at most 2 MiB.')));
    });
    parser.on('filesLimit', () => reject(invalidForm));
    parser.on('fieldsLimit', () => reject(invalidForm));
    parser.on('error', () => reject(invalidForm));
    parser.on('close', resolve);
    parser.end(request.body);
  });
  if (!filename) throw invalidForm;
  const bytes = Buffer.concat(chunks);
  const invalidImage = new ApiError(400, 'Choose a nonempty JPEG or PNG picture.');
  let dimensions;
  try {
    dimensions = imageSize(bytes);
  } catch {
    throw invalidImage;
  }
  const { type, width, height } = dimensions;
  if ((type !== 'jpg' && type !== 'png') || !width || !height) throw invalidImage;
  return { filename, bytes, contentType: type === 'jpg' ? 'image/jpeg' : 'image/png' };
}

app.get('/api/listings/:id/picture', (request, response) => {
  const picture = readPicture.get(request.params.id, currentUser(request)?.id ?? null);
  if (!picture) throw new ApiError(404, 'Picture not found.');
  response.type(picture.content_type as string).send(Buffer.from(picture.bytes as Uint8Array));
});

app.put('/api/listings/:id/picture', (request, _response, next) => {
  editableListing(request.params.id, requireUser(request));
  next();
}, express.raw({ type: 'multipart/form-data', limit: maxPictureSize + 65536, inflate: false }), async (request, response) => {
  const user = requireUser(request);
  const picture = await uploadedPicture(request);
  const listing = writeTransaction(() => {
    const row = editableListing(request.params.id, user);
    savePicture.run(row.id, picture.filename, picture.contentType, picture.bytes);
    return listingJson({ ...row, picture_filename: picture.filename, picture_size: picture.bytes.length }, true);
  });
  response.json(listing);
});

app.delete('/api/listings/:id/picture', (request, response) => {
  requireUser(request);
  deletePicture.run(request.params.id);
  response.status(204).end();
});

const cartRows = db.prepare(`
  SELECT l.id, l.title, l.price_cents, l.stock, l.state, l.seller_id, u.name AS seller_name,
    (${publicListing}) AS available, c.quantity
  FROM cart_items c JOIN listings l ON l.id = c.listing_id JOIN users u ON u.id = l.seller_id
  WHERE c.buyer_id = ? ORDER BY l.id
`);
const putCartItem = db.prepare(`
  INSERT INTO cart_items (buyer_id, listing_id, quantity) VALUES (?, ?, ?)
  ON CONFLICT (buyer_id, listing_id) DO UPDATE SET quantity = excluded.quantity
`);
const removeCartItem = db.prepare('DELETE FROM cart_items WHERE buyer_id = ? AND listing_id = ?');
const clearCart = db.prepare('DELETE FROM cart_items WHERE buyer_id = ?');

app.get('/api/cart', (request, response) => {
  const user = requireUser(request);
  response.json(summarizeCart(cartRows.all(user.id) as unknown as CartListing[]));
});
app.put('/api/cart/items/:listingId', (request, response) => {
  const user = requireUser(request);
  const { quantity } = bodyOf(request);
  if (typeof quantity !== 'number' || !Number.isInteger(quantity) || quantity < 1 || quantity > 100) {
    throw new ApiError(400, 'Quantity must be a whole number between 1 and 100.');
  }
  const item = writeTransaction(() => {
    const row = listingById.get(request.params.listingId) as ListingRow | undefined;
    if (!row?.available) throw new ApiError(404, 'Listing not found.');
    if (row.seller_id === user.id) throw new ApiError(400, 'This is your own listing.');
    putCartItem.run(user.id, row.id, quantity);
    return cartItem({ ...row, quantity });
  });
  response.json(item);
});
app.delete('/api/cart/items/:listingId', (request, response) => {
  const user = requireUser(request);
  removeCartItem.run(user.id, request.params.listingId);
  response.status(204).end();
});

const insertCheckout = db.prepare('INSERT INTO checkouts (id, buyer_id, created_at) VALUES (?, ?, ?)');
const insertOrder = db.prepare(`
  INSERT INTO orders (id, checkout_id, seller_id, subtotal_cents, discount_cents, total_cents, coupon_code)
  VALUES (?, ?, ?, ?, ?, ?, ?)
`);
const insertOrderLine = db.prepare(`
  INSERT INTO order_lines (order_id, listing_id, title, unit_price_cents, quantity, line_total_cents)
  VALUES (?, ?, ?, ?, ?, ?)
`);
const decreaseStock = db.prepare("UPDATE listings SET stock = stock - ? WHERE id = ? AND state = 'active' AND stock >= ?");

interface CouponRow extends Omit<Coupon, 'active'> {
  seller_id: string;
  active: 0 | 1;
}

function couponJson({ seller_id: _sellerId, active, ...coupon }: CouponRow): Coupon {
  return { ...coupon, active: active === 1 };
}

function couponCode(value: unknown): string {
  if (typeof value !== 'string' || value.length < 1 || value.length > 40 || /[^A-Za-z0-9-]/.test(value)) {
    throw new ApiError(400, 'Enter a code of 1–40 ASCII letters, digits or hyphens.');
  }
  return value;
}

const sellerCoupons = db.prepare('SELECT * FROM coupons WHERE seller_id = ? ORDER BY id');
const couponByCode = db.prepare('SELECT * FROM coupons WHERE code = ?');
const insertCoupon = db.prepare(`
  INSERT INTO coupons (id, seller_id, code, amount_cents, minimum_subtotal_cents, max_uses)
  VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(code) DO NOTHING RETURNING *
`);
const toggleCoupon = db.prepare('UPDATE coupons SET active = ? WHERE id = ? AND seller_id = ? RETURNING *');
const useCoupon = db.prepare('UPDATE coupons SET uses = uses + 1 WHERE id = ? AND active = 1 AND uses < max_uses');

app.get('/api/seller/coupons', (request, response) => {
  const user = requireUser(request);
  response.json((sellerCoupons.all(user.id) as unknown as CouponRow[]).map(couponJson));
});

app.post('/api/seller/coupons', (request, response) => {
  const user = requireUser(request);
  const { code, amount_cents, minimum_subtotal_cents, max_uses } = bodyOf(request);
  const name = couponCode(code);
  if (typeof amount_cents !== 'number' || !Number.isSafeInteger(amount_cents) || amount_cents < 1) {
    throw new ApiError(400, 'Discount must be a positive whole number of cents.');
  }
  if (typeof minimum_subtotal_cents !== 'number' || !Number.isSafeInteger(minimum_subtotal_cents) || minimum_subtotal_cents < 0) {
    throw new ApiError(400, 'Minimum subtotal must be a nonnegative whole number of cents.');
  }
  if (typeof max_uses !== 'number' || !Number.isSafeInteger(max_uses) || max_uses < 1) {
    throw new ApiError(400, 'Maximum uses must be a positive whole number.');
  }
  const coupon = insertCoupon.get(randomUUID(), user.id, name, amount_cents, minimum_subtotal_cents, max_uses) as CouponRow | undefined;
  if (!coupon) throw new ApiError(409, 'This promotion code is already in use.');
  response.status(201).json(couponJson(coupon));
});

app.patch('/api/seller/coupons/:id', (request, response) => {
  const user = requireUser(request);
  const body = bodyOf(request);
  if (typeof body.active !== 'boolean' || Object.keys(body).length !== 1) {
    throw new ApiError(400, 'Supply only the active flag as a boolean.');
  }
  const coupon = toggleCoupon.get(Number(body.active), request.params.id, user.id) as CouponRow | undefined;
  if (!coupon) throw new ApiError(404, 'Promotion code not found.');
  response.json(couponJson(coupon));
});

app.post('/api/checkouts', (request, response) => {
  const user = requireUser(request);
  const body = bodyOf(request);
  const code = Object.hasOwn(body, 'coupon_code') ? couponCode(body.coupon_code) : undefined;
  const checkout = writeTransaction<Checkout>(() => {
    const rows = cartRows.all(user.id) as unknown as CartListing[];
    const coupon = code === undefined ? undefined : couponByCode.get(code) as CouponRow | undefined;
    const requestedCoupon = coupon ? { ...coupon, active: coupon.active === 1 } : code === undefined ? undefined : null;
    const purchases = planCheckout(rows, user.id, requestedCoupon);
    if (coupon && !useCoupon.run(coupon.id).changes) {
      throw new CheckoutConflict('This promotion code is unavailable.');
    }

    const id = randomUUID();
    const created_at = new Date().toISOString();
    const buyer = { id: user.id, name: user.name };
    insertCheckout.run(id, buyer.id, created_at);
    const orders: SellerOrder[] = [];
    for (const { seller, lines, ...totals } of purchases) {
      const { subtotal_cents, discount_cents, total_cents, coupon_code } = totals;
      const orderId = randomUUID();
      insertOrder.run(orderId, id, seller.id, subtotal_cents, discount_cents, total_cents, coupon_code);
      for (const line of lines) {
        if (!decreaseStock.run(line.quantity, line.listing_id, line.quantity).changes) {
          throw new ApiError(409, 'A listing in your cart is no longer available in that quantity.');
        }
        insertOrderLine.run(orderId, line.listing_id, line.title, line.unit_price_cents, line.quantity, line.line_total_cents);
      }
      orders.push({ id: orderId, checkout_id: id, buyer, seller, created_at, status: 'pending', lines, ...totals });
    }
    clearCart.run(user.id);
    return { id, orders };
  });
  response.status(201).json(checkout);
});

const orderSelect = `
  SELECT o.id, o.checkout_id, o.status, o.subtotal_cents, o.discount_cents, o.total_cents, o.coupon_code,
    c.created_at, c.buyer_id, b.name AS buyer_name, o.seller_id, s.name AS seller_name
  FROM orders o JOIN checkouts c ON c.id = o.checkout_id
  JOIN users b ON b.id = c.buyer_id JOIN users s ON s.id = o.seller_id
`;
const buyerOrders = db.prepare(`${orderSelect} WHERE c.buyer_id = ? ORDER BY o.id`);
const sellerOrders = db.prepare(`${orderSelect} WHERE o.seller_id = ? ORDER BY o.id`);
const orderById = db.prepare(`${orderSelect} WHERE o.id = ?`);
const updateOrderStatus = db.prepare('UPDATE orders SET status = ? WHERE id = ?');
const orderLines = db.prepare(`
  SELECT listing_id, title, unit_price_cents, quantity, line_total_cents
  FROM order_lines WHERE order_id = ? ORDER BY listing_id
`);
interface OrderRow extends Omit<SellerOrder, 'buyer' | 'seller' | 'lines'> {
  buyer_id: string;
  buyer_name: string;
  seller_id: string;
  seller_name: string;
}

function orderJson({ buyer_id, buyer_name, seller_id, seller_name, ...order }: OrderRow): SellerOrder {
  return {
    ...order,
    buyer: { id: buyer_id, name: buyer_name },
    seller: { id: seller_id, name: seller_name },
    lines: orderLines.all(order.id) as unknown as OrderLine[]
  };
}

function visibleOrder(id: string, user: User): OrderRow {
  const order = orderById.get(id) as OrderRow | undefined;
  if (!order || (order.buyer_id !== user.id && order.seller_id !== user.id)) {
    throw new ApiError(404, 'Order not found.');
  }
  return order;
}

app.get('/api/orders', (request, response) => {
  const user = requireUser(request);
  response.json((buyerOrders.all(user.id) as unknown as OrderRow[]).map(orderJson));
});
app.get('/api/seller/orders', (request, response) => {
  const user = requireUser(request);
  response.json((sellerOrders.all(user.id) as unknown as OrderRow[]).map(orderJson));
});
const exportColumns = [
  'order_id', 'checkout_id', 'status', 'buyer_name', 'subtotal_cents',
  'discount_cents', 'total_cents', 'created_at'
] as const;

function csvRow(values: readonly (string | number)[]): string {
  return values.map(value => {
    const field = String(value);
    return /[",\r\n]/.test(field) ? `"${field.replaceAll('"', '""')}"` : field;
  }).join(',');
}

app.get('/api/seller/orders/export', (request, response) => {
  const user = requireUser(request);
  const status = queryString(request.query.status, 'status');
  const statusFilter = status ? ` AND o.status = '${status}'` : '';
  const orders = db.prepare(`${orderSelect} WHERE o.seller_id = ?${statusFilter} ORDER BY o.id`)
    .all(user.id) as unknown as OrderRow[];
  const rows = orders.map(order => csvRow(exportColumns.map(column => column === 'order_id' ? order.id : order[column])));
  response.attachment('cornerstall-orders.csv').type('text/csv')
    .send([csvRow(exportColumns), ...rows, ''].join('\r\n'));
});
app.get('/api/orders/:id', (request, response) => {
  requireUser(request);
  const order = orderById.get(request.params.id) as OrderRow | undefined;
  if (!order) throw new ApiError(404, 'Order not found.');
  response.json(orderJson(order));
});

for (const [status, prior] of [['ready', 'pending'], ['collected', 'ready']] as const) {
  app.post(`/api/orders/:id/${status}`, (request, response) => {
    const user = requireUser(request);
    const order = writeTransaction(() => {
      const current = visibleOrder(request.params.id, user);
      if (current.seller_id !== user.id) throw new ApiError(403, 'Only the seller can update this order.');
      if (current.status === status) return orderJson(current);
      if (current.status !== prior) throw new ApiError(409, `Only ${prior} orders can be marked ${status}.`);
      updateOrderStatus.run(status, current.id);
      return orderJson({ ...current, status });
    });
    response.json(order);
  });
}

const restoreOrderStock = db.prepare(`
  UPDATE listings SET stock = stock + line.quantity
  FROM order_lines AS line
  WHERE line.order_id = ? AND listings.id = line.listing_id
`);
app.post('/api/orders/:id/cancel', (request, response) => {
  const user = requireUser(request);
  const order = writeTransaction(() => {
    const current = visibleOrder(request.params.id, user);
    if (current.status === 'cancelled') return orderJson(current);
    if (current.status !== 'pending') throw new ApiError(409, 'Only pending orders can be cancelled.');
    updateOrderStatus.run('cancelled', current.id);
    restoreOrderStock.run(current.id);
    return orderJson({ ...current, status: 'cancelled' });
  });
  response.json(order);
});

const userPickups = db.prepare(`${pickupSelect} WHERE p.buyer_id = ? OR l.seller_id = ? ORDER BY p.created_at DESC, p.id`);
const insertPickup = db.prepare(`
  INSERT INTO pickups (id, listing_id, buyer_id, note, status, created_at)
  VALUES (?, ?, ?, ?, 'pending', ?) ON CONFLICT DO NOTHING
`);
const respondToPickup = db.prepare("UPDATE pickups SET status = ?, reply = ? WHERE id = ? AND status = 'pending'");
app.get('/api/pickups', (request, response) => {
  const user = requireUser(request);
  response.json((userPickups.all(user.id, user.id) as unknown as PickupRow[]).map(pickupJson));
});
app.post('/api/listings/:id/pickups', (request, response) => {
  const user = requireUser(request);
  const pickup = writeTransaction(() => {
    const listing = listingById.get(request.params.id) as ListingRow | undefined;
    if (!listing?.available) throw new ApiError(404, 'Listing not found.');
    if (listing.seller_id === user.id) throw new ApiError(400, 'This is your own listing.');
    if (!listing.stock) throw new ApiError(409, 'This listing is out of stock.');
    const note = pickupMessage(bodyOf(request).note);
    const id = randomUUID();
    if (!insertPickup.run(id, listing.id, user.id, note, Date.now()).changes) {
      throw new ApiError(409, 'You already have a pending request for this listing.');
    }
    return pickupJson(pickupById.get(id) as unknown as PickupRow);
  });
  response.status(201).json(pickup);
});
app.patch('/api/pickups/:id', (request, response) => {
  const user = requireUser(request);
  const row = pickupById.get(request.params.id) as PickupRow | undefined;
  if (!row || row.seller_id !== user.id) throw new ApiError(404, 'Pickup request not found.');
  const body = bodyOf(request);
  if (body.status !== 'accepted' && body.status !== 'declined') {
    throw new ApiError(400, 'Choose whether to accept or decline.');
  }
  const reply = pickupMessage(body.reply);
  if (!respondToPickup.run(body.status, reply, row.id).changes) {
    throw new ApiError(409, 'This request already has a response.');
  }
  response.json(pickupJson({ ...row, status: body.status, reply }));
});

app.use('/api', (_request, _response, next) => next(new ApiError(404, 'API route not found.')));
app.use('/assets', express.static(join(root, 'dist/client')));
app.use('/fonts', express.static(join(root, 'node_modules/@fontsource-variable/dm-sans/files')));
app.use('/fonts', express.static(join(root, 'node_modules/@fontsource/instrument-serif/files')));
app.use(express.static(join(root, 'public'), { index: false }));
app.get(['/', '/login', '/register', '/seller', '/seller/new', '/seller/edit/:id', '/listing/:id', '/pickups', '/cart',
  '/orders', '/orders/:id', '/seller/orders', '/seller/coupons', '/favorites'],
  (_request, response) => response.sendFile(join(root, 'public/index.html')));
const errors: ErrorRequestHandler = (error, _request, response, _next) => {
  if (error instanceof ApiError) {
    response.status(error.status).json({ error: error.message });
  } else if (error instanceof FilterError) {
    response.status(400).json({ error: error.message });
  } else if (error instanceof CheckoutConflict) {
    response.status(409).json({ error: error.message });
  } else if (error.status === 400 || error.status === 413 || error.status === 415) {
    response.status(error.status).json({ error: 'The request body could not be read.' });
  } else {
    console.error(error);
    response.status(500).json({ error: 'Something went wrong. Please try again.' });
  }
};
app.use(errors);

app.listen(8123, '0.0.0.0', () => console.log('Cornerstall is listening on http://0.0.0.0:8123'));
