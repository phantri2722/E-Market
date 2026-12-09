export type Category = {
  slug: string;
  name: string;
  parent_slug: string | null;
};

export type Product = {
  id: string;
  name: string;
  brand: string | null;
  category_slug: string;
  shop: { name: string; province_code: string };
  unit_price_vnd: string;
  in_stock: boolean;
  primary_image_url: string | null;
  rating_average?: string | null;
  rating_count?: number;
};

export type ProductDetail = Product & {
  category_name: string;
  description: string;
  image_urls: string[];
  rating_average: string | null;
  rating_count: number;
};

export type ProductPage = { items: Product[]; next_offset: number | null; total_count: number };
export const CATALOG_PAGE_SIZE = 6;
export const CATALOG_SORT_LABELS = {
  featured: "Featured",
  popular: "Most popular",
  rating: "Highest rated",
  "price-low": "Price: Low to high",
};
export type CatalogSort = keyof typeof CATALOG_SORT_LABELS;

export function catalogSort(value: string | null): CatalogSort {
  return value !== null && Object.hasOwn(CATALOG_SORT_LABELS, value) ? value as CatalogSort : "featured";
}

export class CatalogRequestError extends Error {
  constructor(readonly status: number) {
    super(`Catalog request returned HTTP ${status}`);
  }
}

export async function getCatalogResponse<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok) {
    throw new CatalogRequestError(response.status);
  }
  return response.json();
}

export function fetchCategories(signal: AbortSignal) {
  return getCatalogResponse<{ items: Category[] }>("/api/v1/categories", signal);
}

export function fetchProducts(category: string | null, offset: number, sort: CatalogSort, signal: AbortSignal) {
  const params = new URLSearchParams({ offset: String(offset), limit: String(CATALOG_PAGE_SIZE) });
  if (category !== null) params.set("category", category);
  if (sort !== "featured") params.set("sort", sort);
  return getCatalogResponse<ProductPage>(`/api/v1/products?${params}`, signal);
}

export function fetchProduct(id: string, signal: AbortSignal) {
  return getCatalogResponse<ProductDetail>(`/api/v1/products/${encodeURIComponent(id)}`, signal);
}

export function fetchSimilarProducts(id: string, signal: AbortSignal) {
  return getCatalogResponse<{ items: Product[] }>(`/api/v1/products/${encodeURIComponent(id)}/similar`, signal);
}
