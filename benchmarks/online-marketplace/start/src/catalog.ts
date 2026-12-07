import { createHmac, timingSafeEqual } from 'node:crypto';

export class FilterError extends Error {}

export function queryString(value: unknown, name: string): string | undefined {
  if (value === undefined) return undefined;
  if (typeof value !== 'string') throw new FilterError(`Supply a single ${name} value.`);
  return value;
}

export function catalogQuery(query: Record<string, unknown>, cursorKey: Uint8Array) {
  const q = queryString(query.q, 'q');
  const sellerId = queryString(query.seller_id, 'seller_id');
  const inStock = queryString(query.in_stock, 'in_stock');
  const size = queryString(query.page_size, 'page_size');
  const cursor = queryString(query.cursor, 'cursor');

  if (sellerId === '') throw new FilterError('seller_id must be nonempty.');
  if (inStock !== undefined && inStock !== 'true' && inStock !== 'false') {
    throw new FilterError('in_stock must be true or false.');
  }
  if (size !== undefined && !/^(?:[1-9][0-9]?|100)$/.test(size)) {
    throw new FilterError('page_size must be a whole number from 1 to 100.');
  }
  const pageSize = size === undefined ? undefined : Number(size);
  const signature = (encodedId: string) => createHmac('sha256', cursorKey)
    .update(JSON.stringify([q, sellerId, inStock, pageSize, encodedId])).digest();
  const encodeCursor = (id: string) => {
    const encodedId = Buffer.from(id).toString('base64url');
    return `${encodedId}.${signature(encodedId).toString('base64url')}`;
  };

  let after: string | undefined;
  if (cursor !== undefined) {
    const parts = /^([\w-]+)\.([\w-]{43})$/.exec(cursor);
    if (pageSize === undefined || !parts) throw new FilterError('Invalid catalog cursor.');
    const [, encodedId, encodedSignature] = parts;
    const suppliedSignature = Buffer.from(encodedSignature, 'base64url');
    if (suppliedSignature.toString('base64url') !== encodedSignature ||
        !timingSafeEqual(suppliedSignature, signature(encodedId))) {
      throw new FilterError('Invalid catalog cursor or changed filters.');
    }
    after = Buffer.from(encodedId, 'base64url').toString('utf8');
  }
  return { q, sellerId, inStock, pageSize, after, encodeCursor };
}
