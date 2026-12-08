import { requestForBuyer, requestWithEtag } from "./accounts";

export type OrderStatus = "paid" | "shipping" | "completed" | "cancelled";
export type ListingStatus = "draft" | "active" | "withdrawn";

export type SellerShop = { id: string; slug: string; name: string; province_code: string };

export type SellerOrderSummary = {
  order_id: string;
  checkout_id: string;
  status: OrderStatus;
  buyer_name: string;
  placed_at: string;
  total_vnd: string;
  item_count: number;
};

export type SellerOrderDetail = SellerOrderSummary & {
  dispatched_at: string | null;
  delivered_at: string | null;
  cancelled_at: string | null;
  items: { product_id: string; purchased_name: string; unit_price_vnd: string; quantity: number; line_total_vnd: string }[];
};

export type SellerProduct = {
  id: string;
  shop_id: string;
  name: string;
  brand: string | null;
  description: string;
  category_slug: string;
  unit_price_vnd: string;
  stock_quantity: number;
  status: ListingStatus;
  moderated: boolean;
  image_urls: string[];
  version: number;
};

export type ProductInput = {
  name: string;
  brand: string | null;
  description: string;
  category_slug: string;
  unit_price_vnd: string;
  stock_quantity: number;
  image_urls: string[];
  status: "draft" | "active";
};

function query(values: Record<string, string | null | undefined>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
  const text = params.toString();
  return text ? `?${text}` : "";
}

export function fetchMyShops(userId: string) {
  return requestForBuyer<{ items: SellerShop[] }>(userId, "/users/me/shops");
}

export function fetchShopOrders(userId: string, shopId: string, status: string | null, before: string | null) {
  return requestForBuyer<{ items: SellerOrderSummary[]; next_before_order_id: string | null }>(
    userId, `/shops/${shopId}/orders${query({ status, before_order_id: before })}`);
}

export function fetchShopOrder(userId: string, shopId: string, orderId: string) {
  return requestForBuyer<SellerOrderDetail>(userId, `/shops/${shopId}/orders/${orderId}`);
}

export function advanceShopOrder(userId: string, shopId: string, orderId: string, step: "dispatch" | "deliver") {
  return requestForBuyer<SellerOrderDetail>(userId, `/shops/${shopId}/orders/${orderId}/${step}`, "POST");
}

export function fetchShopProducts(userId: string, shopId: string, status: string | null, before: string | null) {
  return requestForBuyer<{ items: SellerProduct[]; next_before_product_id: string | null }>(
    userId, `/shops/${shopId}/products${query({ status, before_product_id: before })}`);
}

export function fetchShopProduct(userId: string, shopId: string, productId: string) {
  return requestWithEtag<SellerProduct>(userId, `/shops/${shopId}/products/${productId}`);
}

export function createShopProduct(userId: string, shopId: string, input: ProductInput) {
  return requestWithEtag<SellerProduct>(userId, `/shops/${shopId}/products`, "POST", input);
}

export function updateShopProduct(userId: string, shopId: string, productId: string, patch: Partial<ProductInput>,
                                  etag: string) {
  return requestWithEtag<SellerProduct>(userId, `/shops/${shopId}/products/${productId}`, "PATCH", patch, etag);
}

export function withdrawShopProduct(userId: string, shopId: string, productId: string) {
  return requestWithEtag<SellerProduct>(userId, `/shops/${shopId}/products/${productId}/withdraw`, "POST");
}
