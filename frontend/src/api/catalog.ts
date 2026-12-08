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
};

export type ProductDetail = Product & {
  category_name: string;
  description: string;
  image_urls: string[];
  rating_average: string | null;
  rating_count: number;
};

export type ProductPage = { items: Product[]; next_offset: number | null };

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

export function fetchProducts(category: string | null, offset: number, signal: AbortSignal) {
  const params = new URLSearchParams({ offset: String(offset) });
  if (category !== null) params.set("category", category);
  return getCatalogResponse<ProductPage>(`/api/v1/products?${params}`, signal);
}

export function fetchProduct(id: string, signal: AbortSignal) {
  return getCatalogResponse<ProductDetail>(`/api/v1/products/${encodeURIComponent(id)}`, signal);
}

export function fetchSimilarProducts(id: string, signal: AbortSignal) {
  return getCatalogResponse<{ items: Product[] }>(`/api/v1/products/${encodeURIComponent(id)}/similar`, signal);
}
