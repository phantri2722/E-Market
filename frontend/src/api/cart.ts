import { requestForBuyer } from "./accounts";

export type CartLine = {
  product_id: string;
  name: string;
  primary_image_url: string | null;
  quantity: number;
  available_quantity: number;
  availability: "available" | "insufficient_stock" | "unavailable";
  unit_price_vnd: string;
  line_total_vnd: string;
};

export type Cart = {
  groups: {
    shop: { id: string; name: string; province_code: string };
    items: CartLine[];
    subtotal_vnd: string;
  }[];
  subtotal_vnd: string;
};

export function canCheckout(cart: Cart) {
  return cart.groups.length > 0 && cart.groups.every(({ items }) => items.every((item) => item.availability === "available"));
}

export function fetchBuyerCart(buyerId: string) {
  return requestForBuyer<Cart>(buyerId, "/cart");
}

export function addBuyerCartItem(buyerId: string, productId: string) {
  return requestForBuyer<Cart>(buyerId, "/cart/items", "POST", { product_id: productId, quantity: 1 });
}

export function updateBuyerCartItem(buyerId: string, productId: string, quantity: number) {
  return requestForBuyer<Cart>(buyerId, `/cart/items/${productId}`, "PATCH", { quantity });
}

export function removeBuyerCartItem(buyerId: string, productId: string) {
  return requestForBuyer<Cart>(buyerId, `/cart/items/${productId}`, "DELETE");
}
