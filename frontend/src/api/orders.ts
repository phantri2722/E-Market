import { requestForBuyer } from "./accounts";

export type BuyerOrderSummary = {
  order_id: string;
  checkout_id: string;
  shop: { id: string; name: string; province_code: string };
  status: "paid" | "shipping" | "completed" | "cancelled";
  placed_at: string;
  allocation: { amount_vnd: string; reversed_at: string | null };
};

export type BuyerOrderDetail = BuyerOrderSummary & {
  dispatched_at: string | null;
  delivered_at: string | null;
  cancelled_at: string | null;
  items: {
    product_id: string;
    purchased_name: string;
    unit_price_vnd: string;
    quantity: number;
    line_total_vnd: string;
  }[];
};

export type BuyerOrderPage = { items: BuyerOrderSummary[]; next_before_order_id: string | null };

export function fetchBuyerOrders(buyerId: string, beforeOrderId: string | null) {
  const query = beforeOrderId === null ? "" : `?${new URLSearchParams({ before_order_id: beforeOrderId })}`;
  return requestForBuyer<BuyerOrderPage>(buyerId, `/orders${query}`);
}

export function fetchBuyerOrder(buyerId: string, orderId: string) {
  return requestForBuyer<BuyerOrderDetail>(buyerId, `/orders/${orderId}`);
}

export function cancelBuyerOrder(buyerId: string, orderId: string) {
  return requestForBuyer<BuyerOrderDetail>(buyerId, `/orders/${orderId}/cancel`, "POST");
}
