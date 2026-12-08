import { requestForBuyer } from "./accounts";
import { getCatalogResponse } from "./catalog";

export type RatingSummary = { average: string | null; count: number; distribution: Record<string, number> };
export type PublicReview = {
  id: string; rating: number; body: string; author_name: string; created_at: string; edited: boolean;
};
export type ReviewPage = { summary: RatingSummary; items: PublicReview[]; next_before_review_id: string | null };
export type BuyerReview = {
  id: string; order_id: string; product_id: string; rating: number; body: string;
  status: "published" | "removed_by_author" | "removed_by_admin"; created_at: string; updated_at: string;
};

export function fetchProductReviews(productId: string, before: string | null, signal: AbortSignal) {
  const params = new URLSearchParams({ limit: "5" });
  if (before) params.set("before_review_id", before);
  return getCatalogResponse<ReviewPage>(`/api/v1/products/${productId}/reviews?${params}`, signal);
}

export const fetchOrderReviews = (userId: string, orderId: string) =>
  requestForBuyer<{ items: BuyerReview[] }>(userId, `/orders/${orderId}/reviews`);
export const createReview = (userId: string, body: { order_id: string; product_id: string; rating: number; body: string }) =>
  requestForBuyer<BuyerReview>(userId, "/reviews", "POST", body);
export const updateReview = (userId: string, reviewId: string, body: { rating?: number; body?: string }) =>
  requestForBuyer<BuyerReview>(userId, `/reviews/${reviewId}`, "PATCH", body);
export const removeReview = (userId: string, reviewId: string) =>
  requestForBuyer<void>(userId, `/reviews/${reviewId}`, "DELETE");
export const reportReview = (userId: string, reviewId: string, reason: string) =>
  requestForBuyer<{ id: string }>(userId, `/reviews/${reviewId}/reports`, "POST", { reason });
export const reportProduct = (userId: string, productId: string, reason: string, details: string) =>
  requestForBuyer<{ id: string }>(userId, `/products/${productId}/reports`, "POST", { reason, details });
