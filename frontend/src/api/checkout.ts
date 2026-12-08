import { AccountRequestError, requestForBuyer } from "./accounts";
import type { Cart } from "./cart";

export type CheckoutConfirmation = {
  confirmation_key: string;
  items: { product_id: string; quantity: number; unit_price_vnd: string }[];
};

export type CheckoutReceipt = {
  checkout_id: string;
  confirmed_at: string;
  payment: { amount_vnd: string; paid_at: string };
  orders: {
    shop_order_id: string;
    shop_id: string;
    allocation_vnd: string;
    items: { product_id: string; purchased_name: string; unit_price_vnd: string; quantity: number; line_total_vnd: string }[];
  }[];
};

export function confirmCheckout(buyerId: string, confirmation: CheckoutConfirmation) {
  return requestForBuyer<CheckoutReceipt>(buyerId, "/checkouts", "POST", confirmation);
}

export function fetchCheckoutReceipt(buyerId: string, checkoutId: string) {
  return requestForBuyer<CheckoutReceipt>(buyerId, `/checkouts/${checkoutId}`);
}

export function checkoutStorageKey(buyerId: string) {
  return `emarket:checkout:${buyerId}`;
}

const conflictCodes = new Set([
  "cart_changed", "items_unavailable", "price_changed", "confirmation_key_conflict", "total_out_of_range", "payment_declined",
]);

export function checkoutConflict(error: unknown): { code: string; cart?: Cart } | undefined {
  if (!(error instanceof AccountRequestError) || error.status !== 409 || !error.body || typeof error.body !== "object") return;
  if ("code" in error.body && typeof error.body.code === "string" && conflictCodes.has(error.body.code)) {
    return { code: error.body.code, cart: "cart" in error.body && error.body.cart ? error.body.cart as Cart : undefined };
  }
}
