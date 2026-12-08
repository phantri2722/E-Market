import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import type { BuyerOrderDetail } from "../api/orders";
import { createReview, fetchOrderReviews, removeReview, updateReview, type BuyerReview } from "../api/reviews";
import { Stars } from "./ProductReviews";

export function OrderReviews({ buyerId, order }: { buyerId: string; order: BuyerOrderDetail }) {
  const [reviews, setReviews] = useState<BuyerReview[]>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    let active = true;
    fetchOrderReviews(buyerId, order.order_id).then(
      (result) => { if (active) setReviews(result.items); },
      () => { if (active) setError("Could not load your reviews."); },
    );
    return () => { active = false; };
  }, [buyerId, order.order_id]);

  function replace(review: BuyerReview) {
    setReviews((current) => [...(current ?? []).filter((item) => item.id !== review.id), review]);
  }

  if (error) return <p className="notice" role="alert">{error}</p>;
  if (!reviews) return <p role="status">Loading your reviews…</p>;
  return (
    <section className="cart-group order-reviews">
      <h2>Review your purchase</h2>
      {order.items.map((item) => {
        const review = reviews.find((entry) => entry.product_id === item.product_id);
        return <ReviewEditor key={item.product_id} buyerId={buyerId} orderId={order.order_id}
          productId={item.product_id} name={item.purchased_name} review={review} onSaved={replace} />;
      })}
    </section>
  );
}

function ReviewEditor({ buyerId, orderId, productId, name, review, onSaved }: {
  buyerId: string; orderId: string; productId: string; name: string; review?: BuyerReview;
  onSaved: (review: BuyerReview) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [rating, setRating] = useState(review?.rating ?? 5);
  const [body, setBody] = useState(review?.body ?? "");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<string>();

  async function save(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setMessage(undefined);
    try {
      const saved = review
        ? await updateReview(buyerId, review.id, { rating, body })
        : await createReview(buyerId, { order_id: orderId, product_id: productId, rating, body });
      onSaved(saved);
      setEditing(false);
      setMessage("Review saved.");
    } catch (failure) {
      setMessage(failure instanceof AccountRequestError ? failure.message : "Could not save the review.");
    } finally {
      setPending(false);
    }
  }

  async function remove() {
    if (!review) return;
    setPending(true);
    try {
      await removeReview(buyerId, review.id);
      onSaved({ ...review, status: "removed_by_author" });
      setMessage("Review removed.");
    } catch (failure) {
      setMessage(failure instanceof AccountRequestError ? failure.message : "Could not remove the review.");
    } finally {
      setPending(false);
    }
  }

  const removed = review && review.status !== "published";
  return (
    <div className="review-editor">
      <p><a href={`/products/${productId}`}><strong>{name}</strong></a></p>
      {message && <p role="status">{message}</p>}
      {removed ? (
        <p className="muted">{review.status === "removed_by_admin" ? "Removed by a moderator." : "You removed this review."}</p>
      ) : review && !editing ? (
        <>
          <p><Stars value={review.rating} /> {review.body}</p>
          <div className="order-actions">
            <button className="account-secondary" type="button" onClick={() => setEditing(true)}>Edit review</button>
            <button className="account-secondary" type="button" disabled={pending} onClick={() => void remove()}>Remove</button>
          </div>
        </>
      ) : (
        <form className="account-form" onSubmit={(event) => void save(event)}>
          <label>Rating
            <select value={rating} onChange={(event) => setRating(Number(event.currentTarget.value))}>
              {[5, 4, 3, 2, 1].map((value) => <option key={value} value={value}>{value} star{value > 1 ? "s" : ""}</option>)}
            </select>
          </label>
          <label>Your review (optional)
            <textarea value={body} maxLength={2000} rows={3} onChange={(event) => setBody(event.currentTarget.value)} />
          </label>
          <div className="order-actions">
            <button type="submit" disabled={pending}>{review ? "Save changes" : "Post review"}</button>
            {editing && <button className="account-secondary" type="button" onClick={() => setEditing(false)}>Cancel</button>}
          </div>
        </form>
      )}
    </div>
  );
}
