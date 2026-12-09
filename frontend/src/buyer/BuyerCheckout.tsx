import { useEffect, useRef, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { canCheckout, fetchBuyerCart, type Cart } from "../api/cart";
import { checkoutConflict, checkoutStorageKey, confirmCheckout, fetchCheckoutReceipt, type CheckoutConfirmation,
  type CheckoutReceipt as Receipt } from "../api/checkout";
import type { AccountState } from "./BuyerAccount";
import { PageTitle, formatPrice } from "./catalogDisplay";
import { navigate } from "../navigation";

export function BuyerCheckout({ account, checkoutId }: { account: AccountState; checkoutId?: string }) {
  return (
    <>
      <PageTitle icon={checkoutId ? "check" : "shield"} title={checkoutId ? "Checkout receipt" : "Review your checkout"} subtitle={checkoutId ? undefined : "One simulated payment, split into one order per shop."} />
      {account.status === "loading" && <p role="status">Loading your session...</p>}
      {account.status === "guest" && <p><a href="/sign-in">Sign in</a> to continue.</p>}
      {account.status === "error" && <p role="alert">Your session could not load. Reload the page to try again.</p>}
      {account.status === "signed_in" && (checkoutId
        ? <CheckoutReceipt key={`${account.buyer.id}:${checkoutId}`} buyerId={account.buyer.id} checkoutId={checkoutId} />
        : <CheckoutReview key={account.buyer.id} buyerId={account.buyer.id} />)}
    </>
  );
}

type PendingConfirmation = { body: CheckoutConfirmation; blocked?: true };

function CheckoutReview({ buyerId }: { buyerId: string }) {
  const storageKey = checkoutStorageKey(buyerId);
  const [cart, setCart] = useState<Cart>();
  const [pending, setPending] = useState<PendingConfirmation>();
  const [oldPrices, setOldPrices] = useState<CheckoutConfirmation["items"]>([]);
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const stored = sessionStorage.getItem(storageKey);
        if (stored) {
          setPending(JSON.parse(stored) as PendingConfirmation);
        } else {
          const current = await fetchBuyerCart(buyerId);
          if (active) setCart(current);
        }
      } catch (failure) {
        if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load checkout. Reload the page to try again.");
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => { active = false; };
  }, [buyerId, storageKey]);

  async function submit(body: CheckoutConfirmation) {
    if (inFlight.current) return;
    inFlight.current = true;
    setSubmitting(true);
    setError(undefined);
    try {
      const receipt = await confirmCheckout(buyerId, body);
      sessionStorage.removeItem(storageKey);
      navigate(`/checkout/${receipt.checkout_id}`, { replace: true });
    } catch (failure) {
      const conflict = checkoutConflict(failure);
      if (conflict?.code === "confirmation_key_conflict") {
        const blocked: PendingConfirmation = { body, blocked: true };
        setPending(blocked);
        try {
          sessionStorage.setItem(storageKey, JSON.stringify(blocked));
        } catch {
          // The original request can still be recovered after a reload.
        }
      } else if (conflict) {
        try {
          sessionStorage.removeItem(storageKey);
          setPending(undefined);
          setOldPrices(conflict.code === "price_changed" ? body.items : []);
          setCart(conflict.cart);
          if (!conflict.cart) setCart(await fetchBuyerCart(buyerId));
        } catch {
          setError("Reload checkout to review your cart.");
          return;
        }
      }
      setError(failure instanceof AccountRequestError ? failure.message : "Could not confirm the outcome. Retry this same confirmation.");
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  function confirm() {
    if (!cart || !canCheckout(cart) || pending || inFlight.current) return;
    try {
      const body = {
        confirmation_key: crypto.randomUUID(),
        items: cart.groups.flatMap(({ items }) => items.map(({ product_id, quantity, unit_price_vnd }) => ({
          product_id, quantity, unit_price_vnd,
        }))),
      };
      const next = { body };
      sessionStorage.setItem(storageKey, JSON.stringify(next));
      setPending(next);
      void submit(body);
    } catch {
      setError("Could not save your confirmation. Reload the page before trying again.");
    }
  }

  return (
    <div className="buyer-cart" aria-busy={loading || submitting}>
      <a href="/cart">Back to cart</a>
      {loading && <p role="status">Loading your cart...</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      {submitting && <p role="status">Confirming your purchase...</p>}
      {pending?.blocked && <p>This confirmation key belongs to a different purchase. Keep this confirmation for review.</p>}
      {pending && !pending.blocked && !submitting && (
        <div className="notice">
          <p>You have a saved confirmation. Retry it to recover the purchase outcome.</p>
          <button type="button" onClick={() => void submit(pending.body)}>Retry confirmation</button>
        </div>
      )}
      {!pending && cart && (cart.groups.length ? (
        <>
          <p>Payment is simulated.</p>
          {cart.groups.map(({ shop, items, subtotal_vnd }) => (
            <section className="cart-group" key={shop.id}>
              <h2>{shop.name}</h2>
              <ul className="checkout-items">
                {items.map((item) => {
                  const previous = oldPrices.find((line) => line.product_id === item.product_id)?.unit_price_vnd;
                  return <li key={item.product_id}>
                    <strong>{item.name}</strong>
                    <span>{item.quantity} × {formatPrice(item.unit_price_vnd)}</span>
                    {previous && previous !== item.unit_price_vnd && <span>Previous unit price {formatPrice(previous)}</span>}
                    {item.availability !== "available" && <span className="stock out-of-stock">
                      {item.availability === "unavailable" ? "Product unavailable" : `Only ${item.available_quantity} in stock`}
                    </span>}
                  </li>;
                })}
              </ul>
              <p className="cart-subtotal">Shop subtotal <strong>{formatPrice(subtotal_vnd)}</strong></p>
            </section>
          ))}
          <p className="cart-subtotal">Checkout total <strong>{formatPrice(cart.subtotal_vnd)}</strong></p>
          {canCheckout(cart) ? <button className="checkout-action" onClick={confirm}>Confirm and pay</button>
            : <p>Update the unavailable items in your cart to continue.</p>}
        </>
      ) : <p>Your cart is empty. <a href="/catalog">Browse products</a>.</p>)}
    </div>
  );
}

function CheckoutReceipt({ buyerId, checkoutId }: { buyerId: string; checkoutId: string }) {
  const [receipt, setReceipt] = useState<Receipt>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    let active = true;
    void fetchCheckoutReceipt(buyerId, checkoutId).then(
      (result) => { if (active) setReceipt(result); },
      (failure: unknown) => { if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load your receipt."); },
    );
    return () => { active = false; };
  }, [buyerId, checkoutId]);

  if (error) return <p role="alert">{error} <a href={`/checkout/${checkoutId}`}>Reload receipt</a></p>;
  if (!receipt) return <p role="status">Loading your receipt...</p>;
  return (
    <div className="buyer-cart">
      <p>Checkout #{receipt.checkout_id} · {new Date(receipt.payment.paid_at).toLocaleString()}</p>
      <p>Simulated payment <strong>{formatPrice(receipt.payment.amount_vnd)}</strong></p>
      {receipt.orders.map((order) => (
        <section className="cart-group" key={order.shop_order_id}>
          <h2><a href={`/orders/${order.shop_order_id}`}>Order #{order.shop_order_id}</a></h2>
          <p>Shop #{order.shop_id}</p>
          <ul className="checkout-items">
            {order.items.map((item) => <li key={item.product_id}>
              <strong>{item.purchased_name}</strong>
              <span>{item.quantity} × {formatPrice(item.unit_price_vnd)}</span>
              <span>{formatPrice(item.line_total_vnd)}</span>
            </li>)}
          </ul>
          <p className="cart-subtotal">Shop payment <strong>{formatPrice(order.allocation_vnd)}</strong></p>
        </section>
      ))}
      <a href="/catalog">Continue shopping</a>
    </div>
  );
}
