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
};

type ProductPage = { items: Product[]; next_offset: number | null };

export class CatalogRequestError extends Error {
  constructor(readonly status: number) {
    super(`Catalog request returned HTTP ${status}`);
  }
}

async function get<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok) {
    throw new CatalogRequestError(response.status);
  }
  return response.json();
}

export function fetchCategories(signal: AbortSignal) {
  return get<{ items: Category[] }>("/api/categories", signal);
}

export function fetchProducts(category: string | null, offset: number, signal: AbortSignal) {
  const params = new URLSearchParams({ offset: String(offset) });
  if (category !== null) params.set("category", category);
  return get<ProductPage>(`/api/products?${params}`, signal);
}

export function fetchProduct(id: string, signal: AbortSignal) {
  return get<ProductDetail>(`/api/products/${encodeURIComponent(id)}`, signal);
}
