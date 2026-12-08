import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import { fetchProductReviews, reportProduct, reportReview, type ReviewPage } from "../api/reviews";
import type { AccountState } from "./BuyerAccount";

export function Stars({ value }: { value: number }) {
  const rounded = Math.round(value);
  return <span className="stars" aria-label={`${value} out of 5 stars`}>{"★".repeat(rounded)}{"☆".repeat(5 - rounded)}</span>;
}

export function ProductReviews({ productId, account }: { productId: string; account: AccountState }) {
  const [page, setPage] = useState<ReviewPage>();
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const [feedback, setFeedback] = useState<string>();
  const buyerId = account.status === "signed_in" && account.buyer.role === "buyer" ? account.buyer.id : undefined;

  useEffect(() => {
    const controller = new AbortController();
    fetchProductReviews(productId, cursor, controller.signal).then(
      (result) => setPage((previous) => cursor && previous
        ? { ...result, items: [...previous.items, ...result.items] } : result),
      () => { if (!controller.signal.aborted) setError("Reviews are temporarily unavailable."); },
    );
    return () => controller.abort();
  }, [productId, cursor]);

  async function flag(reviewId: string) {
    if (!buyerId) return;
    try {
      await reportReview(buyerId, reviewId, "offensive");
      setFeedback("Thanks, the review was reported to the moderators.");
    } catch (failure) {
      setFeedback(failure instanceof AccountRequestError ? failure.message : "Could not report the review.");
    }
  }

  if (error) return <section className="reviews"><h2>Reviews</h2><p className="muted">{error}</p></section>;
  if (!page) return <section className="reviews"><h2>Reviews</h2><p role="status">Loading reviews…</p></section>;
  const { summary } = page;
  return (
    <section className="reviews" aria-labelledby="reviews-heading">
      <h2 id="reviews-heading" className="section-title">Customer reviews</h2>
      {summary.average ? (
        <div className="rating-summary">
          <div className="rating-score"><strong>{summary.average}</strong><Stars value={Number(summary.average)} /><span className="muted">{summary.count} review{summary.count === 1 ? "" : "s"}</span></div>
          <ul>
            {["5", "4", "3", "2", "1"].map((stars) => (
              <li key={stars}><span>{stars}★</span>
                <meter min={0} max={summary.count} value={summary.distribution[stars] ?? 0} />
                <span>{summary.distribution[stars] ?? 0}</span></li>
            ))}
          </ul>
        </div>
      ) : <p className="muted">No reviews yet. Buyers can review a product after the order is completed.</p>}
      {feedback && <p role="status">{feedback}</p>}
      <ul className="review-list">
        {page.items.map((review) => (
          <li key={review.id}>
            <p className="review-head"><span className="review-avatar" aria-hidden="true">{review.author_name.charAt(0)}</span><strong>{review.author_name}</strong> <Stars value={review.rating} />{" "}
              <time className="muted" dateTime={review.created_at}>{new Date(review.created_at).toLocaleDateString()}</time>
              {review.edited && <span className="muted"> · edited</span>}</p>
            {review.body && <p>{review.body}</p>}
            {buyerId && <button className="link-button" type="button" onClick={() => void flag(review.id)}>Report</button>}
          </li>
        ))}
      </ul>
      {page.next_before_review_id && (
        <button className="account-secondary" type="button" onClick={() => setCursor(page.next_before_review_id)}>More reviews</button>
      )}
      {buyerId && <ReportListing buyerId={buyerId} productId={productId} />}
    </section>
  );
}

function ReportListing({ buyerId, productId }: { buyerId: string; productId: string }) {
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState<string>();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await reportProduct(buyerId, productId, String(form.get("reason")), String(form.get("details") ?? ""));
      setMessage("Thanks, an admin will review this listing.");
      setOpen(false);
    } catch (failure) {
      setMessage(failure instanceof AccountRequestError ? failure.message : "Could not send the report.");
    }
  }
  return (
    <div className="report-listing">
      {message && <p role="status">{message}</p>}
      {open ? (
        <form className="account-form" onSubmit={(event) => void submit(event)}>
          <label>Reason
            <select name="reason" defaultValue="misleading">
              <option value="counterfeit">Counterfeit</option>
              <option value="prohibited">Prohibited item</option>
              <option value="misleading">Misleading listing</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label>Details (optional)<textarea name="details" maxLength={500} rows={3} /></label>
          <div className="order-actions"><button type="submit">Send report</button>
            <button className="account-secondary" type="button" onClick={() => setOpen(false)}>Cancel</button></div>
        </form>
      ) : <button className="link-button" type="button" onClick={() => setOpen(true)}>Report this listing</button>}
    </div>
  );
}
