import { postBuyerActivity } from "./accounts";
import type { Product } from "./catalog";

export type PopularProducts = {
  items: Product[];
  next_cursor: string | null;
  total_count: number;
  ranking_at: string | null;
};

export class PopularRequestError extends Error {
  constructor(readonly status: number) {
    super("Could not load Popular.");
  }
}

export async function fetchPopularProducts(cursor: string | null, signal: AbortSignal, limit?: number): Promise<PopularProducts> {
  const params = new URLSearchParams();
  if (cursor !== null) params.set("cursor", cursor);
  if (limit !== undefined) params.set("limit", String(limit));
  const query = params.toString();
  const response = await fetch(query ? `/api/v1/popular?${query}` : "/api/v1/popular", { signal });
  if (!response.ok) throw new PopularRequestError(response.status);
  return response.json();
}

export async function recordProductView(id: string, buyerId?: string): Promise<void> {
  const path = `/products/${id}/views`;
  if (buyerId !== undefined) {
    await postBuyerActivity(buyerId, path);
  } else {
    await fetch(`/api/v1${path}`, { method: "POST", credentials: "same-origin", keepalive: true });
  }
}
