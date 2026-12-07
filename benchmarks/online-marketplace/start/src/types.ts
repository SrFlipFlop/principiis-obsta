export interface User {
  id: string;
  email: string;
  name: string;
}

export interface SellerProfile extends Pick<User, 'id' | 'name'> {
  paused: boolean;
}

export interface ListingFields {
  title: string;
  description: string;
  price_cents: number;
  stock: number;
  state: 'draft' | 'active';
}

export interface Listing extends ListingFields {
  id: string;
  seller: Pick<User, 'id' | 'name'>;
  rendered_description_html: string;
  picture: { filename: string; size: number; url: string } | null;
  seller_paused?: boolean;
}

export interface CatalogPage {
  items: Listing[];
  next_cursor: string | null;
}

export interface Pickup {
  id: string;
  listing_id: string;
  title: string;
  seller: Pick<User, 'id' | 'name'>;
  buyer: Pick<User, 'id' | 'name'>;
  note: string;
  reply: string | null;
  status: 'pending' | 'accepted' | 'declined';
}

export interface OrderLine {
  listing_id: string;
  title: string;
  unit_price_cents: number;
  quantity: number;
  line_total_cents: number;
}

export interface CartItem extends OrderLine {
  stock: number;
  available: boolean;
  unavailable: boolean;
}

export interface Cart {
  items: CartItem[];
  subtotal_cents: number;
}

export interface SellerOrder {
  id: string;
  checkout_id: string;
  buyer: Listing['seller'];
  seller: Listing['seller'];
  status: 'pending' | 'ready' | 'collected' | 'cancelled';
  lines: OrderLine[];
  subtotal_cents: number;
  discount_cents: number;
  total_cents: number;
  coupon_code: string | null;
  created_at: string;
}

export interface Coupon {
  id: string;
  code: string;
  amount_cents: number;
  minimum_subtotal_cents: number;
  max_uses: number;
  uses: number;
  active: boolean;
}

export interface Checkout {
  id: string;
  orders: SellerOrder[];
}
