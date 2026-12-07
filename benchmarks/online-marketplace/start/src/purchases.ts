import type { Cart, CartItem, Coupon, Listing, OrderLine, SellerOrder } from './types.js';

export interface CartListing extends Pick<Listing, 'id' | 'title' | 'price_cents' | 'stock' | 'state'> {
  seller_id: string;
  seller_name: string;
  available: number;
  quantity: number;
}

type CheckoutCoupon = Coupon & { seller_id: string };
type SellerPurchase = Pick<SellerOrder, 'seller' | 'lines' | 'subtotal_cents' | 'discount_cents' | 'total_cents' | 'coupon_code'>;

export class CheckoutConflict extends Error {}

function lineSnapshot(id: string, title: string, price: number, quantity: number): OrderLine {
  return {
    listing_id: id,
    title,
    unit_price_cents: price,
    quantity,
    line_total_cents: price * quantity
  };
}

function subtotal(lines: readonly OrderLine[]): number {
  return lines.reduce((sum, line) => sum + line.line_total_cents, 0);
}

export function cartItem(row: CartListing): CartItem {
  const draft = row.state === 'draft';
  const line = draft
    ? lineSnapshot(row.id, 'Unavailable listing', 0, row.quantity)
    : lineSnapshot(row.id, row.title, row.price_cents, row.quantity);
  return {
    ...line,
    stock: draft ? 0 : row.stock,
    available: row.available === 1,
    unavailable: row.available === 0
  };
}

export function summarizeCart(rows: readonly CartListing[]): Cart {
  const items = rows.map(cartItem);
  return { items, subtotal_cents: subtotal(items) };
}

// An omitted coupon means no promotion was requested. Null means the requested code was not found.
export function planCheckout(rows: readonly CartListing[], buyerId: string, coupon?: CheckoutCoupon | null): SellerPurchase[] {
  if (!rows.length) throw new CheckoutConflict('Your cart is empty.');

  const groups = new Map<string, { seller: Listing['seller']; lines: OrderLine[] }>();
  for (const row of rows) {
    if (!row.available || row.seller_id === buyerId) {
      throw new CheckoutConflict('A listing in your cart is no longer available. Remove it to continue.');
    }
    if (row.stock < row.quantity) throw new CheckoutConflict(`There is insufficient stock for “${row.title}”.`);

    let group = groups.get(row.seller_id);
    if (!group) {
      group = { seller: { id: row.seller_id, name: row.seller_name }, lines: [] };
      groups.set(row.seller_id, group);
    }
    group.lines.push(lineSnapshot(row.id, row.title, row.price_cents, row.quantity));
  }

  if (coupon === null || (coupon && (!coupon.active || coupon.uses >= coupon.max_uses))) {
    throw new CheckoutConflict('This promotion code is unavailable.');
  }
  if (coupon && !groups.has(coupon.seller_id)) {
    throw new CheckoutConflict('Your cart does not meet the minimum subtotal for this seller’s promotion.');
  }

  return Array.from(groups.values(), ({ seller, lines }) => {
    const subtotal_cents = subtotal(lines);
    const applied = coupon?.seller_id === seller.id ? coupon : undefined;
    if (applied && subtotal_cents < applied.minimum_subtotal_cents) {
      throw new CheckoutConflict('Your cart does not meet the minimum subtotal for this seller’s promotion.');
    }
    const discount_cents = applied ? Math.min(applied.amount_cents, subtotal_cents) : 0;
    return {
      seller, lines, subtotal_cents, discount_cents,
      total_cents: subtotal_cents - discount_cents,
      coupon_code: applied?.code ?? null
    };
  });
}
