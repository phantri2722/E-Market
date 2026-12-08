import { useEffect, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { canCheckout, fetchBuyerCart, removeBuyerCartItem, updateBuyerCartItem, type Cart, type CartLine } from "../api/cart";
import { checkoutStorageKey } from "../api/checkout";
import type { AccountState } from "./BuyerAccount";
import { CatalogImage, PageTitle, formatPrice } from "./catalogDisplay";

export function BuyerCart({ account }: { account: AccountState }) {
  return (
    <>
      <PageTitle icon="cart" title="Your cart" subtitle="Items are grouped by shop. Prices and stock are checked again at checkout." />
      {account.status === "loading" && <p role="status">Loading your cart...</p>}
      {account.status === "guest" && <p><a href="/sign-in">Sign in</a> to view your cart.</p>}
      {account.status === "error" && <p role="alert">Your session could not load. <a href="/cart">Reload cart</a>.</p>}
      {account.status === "signed_in" && <SignedInCart key={account.buyer.id} buyerId={account.buyer.id} />}
    </>
  );
}

function SignedInCart({ buyerId }: { buyerId: string }) {
  const [cart, setCart] = useState<Cart>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(true);
  const [savedCheckout] = useState(() => {
    try {
      return sessionStorage.getItem(checkoutStorageKey(buyerId)) !== null;
    } catch {
      return false;
    }
  });

  async function load() {
    setPending(true);
    setError(undefined);
    try {
      setCart(await fetchBuyerCart(buyerId));
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not load your cart.");
    } finally {
      setPending(false);
    }
  }

  useEffect(() => { void load(); }, [buyerId]);

  async function change(operation: () => Promise<Cart>) {
    setPending(true);
    setError(undefined);
    try {
      setCart(await operation());
    } catch (failure) {
      const message = failure instanceof AccountRequestError ? failure.message : "Could not update your cart.";
      try {
        setCart(await fetchBuyerCart(buyerId));
        setError(message);
      } catch {
        setCart(undefined);
        setError(`${message} Reload your cart to see the current items.`);
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="buyer-cart" aria-busy={pending}>
      {error && <div className="notice" role="alert"><p>{error}</p><button onClick={() => void load()}>Reload cart</button></div>}
      {!cart && pending && <p role="status">Loading your cart...</p>}
      {cart?.groups.length === 0 && <p>Your cart is empty. <a href="/catalog">Browse products</a>.</p>}
      {cart?.groups.map(({ shop, items, subtotal_vnd }) => (
        <section className="cart-group" key={shop.id}>
          <h2>{shop.name}</h2>
          <p className="muted">{shop.province_code}</p>
          <ul className="cart-lines">
            {items.map((item) => (
              <CartItem key={`${item.product_id}:${item.quantity}`} item={item} pending={pending}
                update={(quantity) => change(() => updateBuyerCartItem(buyerId, item.product_id, quantity))}
                remove={() => change(() => removeBuyerCartItem(buyerId, item.product_id))} />
            ))}
          </ul>
          <p className="cart-subtotal">Shop subtotal <strong>{formatPrice(subtotal_vnd)}</strong></p>
        </section>
      ))}
      {cart && cart.groups.length > 0 && (
        <p className="cart-subtotal">Cart subtotal <strong>{formatPrice(cart.subtotal_vnd)}</strong></p>
      )}
      {(savedCheckout || (cart && !pending && canCheckout(cart))) && (
        <a className="checkout-action" href="/checkout">{savedCheckout ? "Resume checkout" : "Checkout"}</a>
      )}
    </div>
  );
}

function CartItem({ item, pending, update, remove }: {
  item: CartLine;
  pending: boolean;
  update: (quantity: number) => Promise<void>;
  remove: () => Promise<void>;
}) {
  const [quantity, setQuantity] = useState(String(item.quantity));
  const amount = Number(quantity);
  const canEdit = item.availability !== "unavailable" && item.available_quantity > 0;
  const canUpdate = canEdit && Number.isInteger(amount) && amount > 0 && amount <= item.available_quantity
    && amount !== item.quantity;
  return (
    <li className="cart-line">
      <div className="product-media cart-image"><CatalogImage key={item.primary_image_url} src={item.primary_image_url} alt="" /></div>
      <div>
        <a href={`/products/${item.product_id}`}>{item.name}</a>
        <p>{formatPrice(item.unit_price_vnd)} each</p>
        {item.availability === "unavailable" && <p className="stock out-of-stock">Product unavailable</p>}
        {item.availability === "insufficient_stock" && <p className="stock out-of-stock">Only {item.available_quantity} in stock</p>}
      </div>
      <form className="cart-controls" onSubmit={(event) => {
        event.preventDefault();
        if (canUpdate && !pending) void update(amount);
      }}>
        <label>Quantity <input required type="number" min={1} max={canEdit ? item.available_quantity : undefined}
          value={quantity} disabled={!canEdit || pending} onChange={(event) => setQuantity(event.target.value)} /></label>
        <button type="submit" disabled={!canUpdate || pending}>Update</button>
        <button type="button" disabled={pending} onClick={() => void remove()}>Remove</button>
      </form>
      <strong>{formatPrice(item.line_total_vnd)}</strong>
    </li>
  );
}
