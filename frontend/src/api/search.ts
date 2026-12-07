import { getCatalogResponse, type ProductPage } from "./catalog";

export const SEARCH_FILTERS = ["category", "min_price_vnd", "max_price_vnd", "brand", "province_code"] as const;
export type SearchFilter = (typeof SEARCH_FILTERS)[number];
export type SearchFilters = Partial<Record<SearchFilter, string>>;

export function searchFilters(params: URLSearchParams): SearchFilters {
  const filters: SearchFilters = {};
  for (const key of SEARCH_FILTERS) {
    const raw = params.get(key);
    const value = key === "province_code" ? raw : raw?.trim();
    if (value) filters[key] = value;
  }
  return filters;
}

function searchQuery(query: string, filters: SearchFilters, offset: number) {
  const params = new URLSearchParams({ q: query.trim() });
  for (const key of SEARCH_FILTERS) {
    if (filters[key]) params.set(key, filters[key]);
  }
  if (offset > 0) params.set("offset", String(offset));
  return params.toString();
}

export function searchUrl(query: string, filters: SearchFilters = {}, offset = 0) {
  return `/search?${searchQuery(query, filters, offset)}`;
}

export function fetchSearch(query: string, filters: SearchFilters, offset: number, signal: AbortSignal) {
  return getCatalogResponse<ProductPage>(`/api/search?${searchQuery(query, filters, offset)}`, signal);
}
