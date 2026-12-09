import { useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { addBuyerCartItem, fetchBuyerCart, type Cart } from "../api/cart";
import { StorefrontSymbol } from "../icons";

export function CartAction({
  buyerId,
  productId,
  inStock,
  compact = false,
}: {
  buyerId: string;
  productId: string;
  inStock: boolean;
  compact?: boolean;
}) {
  const [pending, setPending] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [reviewCart, setReviewCart] = useState(false);
  const [feedback, setFeedback] = useState<{ message: string; error: boolean }>();

  function quantityIn(cart: Cart) {
    return cart.groups.flatMap((group) => group.items).find((item) => item.product_id === productId)?.quantity ?? 0;
  }

  async function checkCart(conflict?: string) {
    setPending(true);
    try {
      const cart = await fetchBuyerCart(buyerId);
      window.dispatchEvent(new CustomEvent<Cart>("emarket:cart-updated", { detail: cart }));
      const quantity = quantityIn(cart);
      setUncertain(false);
      const current = `Your cart currently has ${quantity} of this product.`;
      setFeedback({ message: conflict ? `${conflict} ${current}` : current, error: Boolean(conflict) });
    } catch {
      const message = "Could not check your cart. Try checking again before adding another.";
      setFeedback({ message: conflict ? `${conflict} ${message}` : message, error: true });
    } finally {
      setPending(false);
    }
  }

  async function add() {
    setPending(true);
    setFeedback(undefined);
    try {
      const cart = await addBuyerCartItem(buyerId, productId);
      window.dispatchEvent(new CustomEvent<Cart>("emarket:cart-updated", { detail: cart }));
      const quantity = quantityIn(cart);
      setFeedback({ message: `Added to cart. Quantity in cart: ${quantity}.`, error: false });
    } catch (failure) {
      if (failure instanceof AccountRequestError && failure.status === 409) {
        setReviewCart(true);
        setUncertain(true);
        await checkCart(failure.message);
      } else if (failure instanceof AccountRequestError && failure.status < 500) {
        setFeedback({ message: failure.message, error: true });
      } else {
        setReviewCart(true);
        setUncertain(true);
        await checkCart();
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <div className={compact ? "product-cart-action product-card-cart-action" : "product-cart-action"}>
      <button type="button" disabled={!inStock || pending || reviewCart} onClick={() => void add()}>
        {inStock ? <><StorefrontSymbol name="add_shopping_cart" /> Add to cart</> : "Out of stock"}
      </button>
      {feedback && <p role={feedback.error ? "alert" : "status"}>{feedback.message}</p>}
      {uncertain && <button type="button" disabled={pending} onClick={() => void checkCart()}>Check cart</button>}
      {feedback && <a href="/cart">View cart</a>}
    </div>
  );
}
