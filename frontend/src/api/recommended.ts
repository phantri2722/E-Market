import { requestForBuyer } from "./accounts";
import type { ProductPage } from "./catalog";

type RecommendedProducts = ProductPage & { mode: "personalized" | "catalog" };

function recommendedQuery(offset: number, maxPrice: string) {
  const params = new URLSearchParams();
  if (maxPrice !== "") params.set("max_price_vnd", maxPrice);
  if (offset > 0) params.set("offset", String(offset));
  return params.size ? `?${params}` : "";
}

export function recommendedUrl(offset: number, maxPrice: string) {
  return `/recommended${recommendedQuery(offset, maxPrice)}`;
}

export function fetchRecommendedProducts(buyerId: string, offset: number, maxPrice: string) {
  return requestForBuyer<RecommendedProducts>(buyerId, `/recommended${recommendedQuery(offset, maxPrice)}`);
}
