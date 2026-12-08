import { postBuyerActivity } from "./accounts";
import type { Product } from "./catalog";

export type PopularProducts = {
  items: Product[];
  next_cursor: string | null;
  ranking_at: string | null;
};

export class PopularRequestError extends Error {
  constructor(readonly status: number) {
    super("Could not load Popular.");
  }
}

export async function fetchPopularProducts(cursor: string | null, signal: AbortSignal): Promise<PopularProducts> {
  const query = cursor === null ? "" : `?${new URLSearchParams({ cursor })}`;
  const response = await fetch(`/api/v1/popular${query}`, { signal });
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
