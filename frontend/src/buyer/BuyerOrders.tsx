import { useEffect, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { cancelBuyerOrder, fetchBuyerOrder, fetchBuyerOrders, type BuyerOrderDetail, type BuyerOrderPage,
  type BuyerOrderSummary } from "../api/orders";
import type { AccountState } from "./BuyerAccount";
import { OrderReviews } from "./OrderReviews";
import { PageTitle, formatPrice } from "./catalogDisplay";

const statuses: Record<BuyerOrderSummary["status"], string> = {
  paid: "Paid", shipping: "Shipped", completed: "Delivered", cancelled: "Cancelled",
};

export function BuyerOrders({ account, orderId, beforeOrderId }: {
  account: AccountState;
  orderId?: string;
  beforeOrderId: string | null;
}) {
  useEffect(() => {
    function revalidateRestoredPage(event: PageTransitionEvent) {
      if (event.persisted) window.location.reload();
    }
    window.addEventListener("pageshow", revalidateRestoredPage);
    return () => window.removeEventListener("pageshow", revalidateRestoredPage);
  }, []);

  return (
    <>
      <PageTitle icon="receipt" title={orderId ? `Order #${orderId}` : "My orders"} subtitle={orderId ? undefined : "Track every shop order from payment to delivery."} />
      {account.status === "loading" && <p role="status">Loading your session...</p>}
      {account.status === "guest" && <p><a href="/sign-in">Sign in</a> to view your orders.</p>}
      {account.status === "error" && <p role="alert">Could not load your session. Reload the page to try again.</p>}
      {account.status === "signed_in" && (orderId
        ? <OrderDetail key={`${account.buyer.id}:${orderId}`} buyerId={account.buyer.id} orderId={orderId} />
        : <OrderHistory key={account.buyer.id} buyerId={account.buyer.id} beforeOrderId={beforeOrderId} />)}
    </>
  );
}

function OrderHistory({ buyerId, beforeOrderId }: { buyerId: string; beforeOrderId: string | null }) {
  const [page, setPage] = useState<BuyerOrderPage>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    let active = true;
    void fetchBuyerOrders(buyerId, beforeOrderId).then(
      (result) => { if (active) setPage(result); },
      (failure: unknown) => { if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load your orders."); },
    );
    return () => { active = false; };
  }, [buyerId, beforeOrderId]);

  if (error) return <div className="notice" role="alert"><p>{error}</p>
    {beforeOrderId && <a href="/orders">Go to newest orders</a>}
    <button type="button" onClick={() => window.location.reload()}>Reload orders</button>
  </div>;
  if (!page) return <p role="status">Loading your orders...</p>;

  return (
    <>
      {page.items.length ? (
        <ul className="buyer-cart order-list">
          {page.items.map((order) => (
            <li className="cart-group order-list-row" key={order.order_id}>
              <div>
                <h2><a href={`/orders/${order.order_id}`}>Order #{order.order_id}</a></h2>
                <p>{order.shop.name} · <OrderDate value={order.placed_at} /></p>
              </div>
              <div>
                <p className="order-status"><span className={`badge badge-${order.status}`}>{statuses[order.status]}</span></p>
                <p>{formatPrice(order.allocation.amount_vnd)}{order.allocation.reversed_at && " · Reversed"}</p>
              </div>
            </li>
          ))}
        </ul>
      ) : beforeOrderId ? <p>No more orders.</p> : <p>You have no orders yet. <a href="/catalog">Browse products</a>.</p>}
      {(beforeOrderId || page.next_before_order_id) && (
        <nav className="pagination" aria-label="Order history pages">
          {beforeOrderId && <a href="/orders">Newest orders</a>}
          {page.next_before_order_id && <a href={`/orders?before_order_id=${page.next_before_order_id}`}>Older orders</a>}
        </nav>
      )}
    </>
  );
}

function OrderDetail({ buyerId, orderId }: { buyerId: string; orderId: string }) {
  const [order, setOrder] = useState<BuyerOrderDetail>();
  const [error, setError] = useState<string>();
  const [asking, setAsking] = useState(false);
  const [pending, setPending] = useState(true);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    let active = true;
    void fetchBuyerOrder(buyerId, orderId).then(
      (result) => { if (active) setOrder(result); },
      (failure: unknown) => { if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load your order."); },
    ).finally(() => { if (active) setPending(false); });
    return () => { active = false; };
  }, [buyerId, orderId]);

  async function refresh(conflict?: string) {
    setError(conflict);
    setAsking(false);
    setPending(true);
    try {
      setOrder(await fetchBuyerOrder(buyerId, orderId));
    } catch (failure) {
      setOrder(undefined);
      const detail = failure instanceof AccountRequestError ? failure.message : "Could not refresh your order.";
      setError(conflict ? `${conflict} ${detail}` : detail);
    } finally {
      setPending(false);
    }
  }

  async function cancelOrder() {
    if (pending || cancelling) return;
    setAsking(false);
    setError(undefined);
    setCancelling(true);
    try {
      setOrder(await cancelBuyerOrder(buyerId, orderId));
    } catch (failure) {
      if (failure instanceof AccountRequestError && failure.status < 500) {
        if (failure.status === 409) await refresh(failure.message);
        else {
          if (failure.status === 401 || failure.status === 404) setOrder(undefined);
          setError(failure.message);
        }
      } else {
        setError("Could not confirm the cancellation. Refresh the order or retry cancellation.");
      }
    } finally {
      setCancelling(false);
    }
  }

  const busy = pending || cancelling;
  return (
    <div className="buyer-cart" aria-busy={busy}>
      <div className="order-actions">
        <a href="/orders">Back to my orders</a>
        <button className="account-secondary" type="button" disabled={busy} onClick={() => void refresh()}>Refresh order</button>
      </div>
      {!order && pending && <p role="status">Loading your order...</p>}
      {cancelling && <p role="status">Cancelling your order...</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      {order && (
        <>
          <section className="cart-group order-detail">
            <h2>{order.shop.name}</h2>
            <p className="order-status" role="status"><span className={`badge badge-${order.status}`}>{statuses[order.status]}</span></p>
            <dl className="product-facts">
              <div><dt>Placed</dt><dd><OrderDate value={order.placed_at} /></dd></div>
              {order.dispatched_at && <div><dt>Dispatched</dt><dd><OrderDate value={order.dispatched_at} /></dd></div>}
              {order.delivered_at && <div><dt>Delivered</dt><dd><OrderDate value={order.delivered_at} /></dd></div>}
              {order.cancelled_at && <div><dt>Cancelled</dt><dd><OrderDate value={order.cancelled_at} /></dd></div>}
              <div><dt>Simulated payment</dt><dd>{formatPrice(order.allocation.amount_vnd)}</dd></div>
              {order.allocation.reversed_at && <div><dt>Payment reversed</dt><dd><OrderDate value={order.allocation.reversed_at} /></dd></div>}
            </dl>
            <ul className="checkout-items">
              {order.items.map((item) => <li key={item.product_id}>
                <strong>{item.purchased_name}</strong>
                <span>{item.quantity} × {formatPrice(item.unit_price_vnd)}</span>
                <span>{formatPrice(item.line_total_vnd)}</span>
              </li>)}
            </ul>
            <a href={`/checkout/${order.checkout_id}`}>Original checkout receipt</a>
          </section>
          {order.status === "paid" && !order.dispatched_at && (asking ? (
            <div className="notice">
              <p>Cancel this order from {order.shop.name}?</p>
              <div className="order-actions">
                <button type="button" disabled={busy} onClick={() => void cancelOrder()}>Confirm cancellation</button>
                <button type="button" onClick={() => setAsking(false)}>Keep order</button>
              </div>
            </div>
          ) : <button className="checkout-action" type="button" disabled={busy} onClick={() => setAsking(true)}>Cancel order</button>)}
          {order.status === "completed" && <OrderReviews buyerId={buyerId} order={order} />}
        </>
      )}
    </div>
  );
}

function OrderDate({ value }: { value: string }) {
  return <time dateTime={value}>{new Date(value).toLocaleString()}</time>;
}
