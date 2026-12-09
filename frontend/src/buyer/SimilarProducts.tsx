import { useEffect, useId, useState } from "react";
import { fetchSimilarProducts, type Product } from "../api/catalog";
import type { AccountState } from "./BuyerAccount";
import { ProductGridSkeleton } from "./catalogDisplay";
import { ProductCard } from "./ProductCard";

export function SimilarProducts({ productId, account }: { productId: string; account: AccountState }) {
  const titleId = useId();
  const [items, setItems] = useState<Product[]>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void fetchSimilarProducts(productId, controller.signal).then(
      (result) => { if (!controller.signal.aborted) setItems(result.items); },
      () => { if (!controller.signal.aborted) setFailed(true); },
    );
    return () => controller.abort();
  }, [productId, attempt]);

  if (items?.length === 0) return null;
  return (
    <section className="similar-products" aria-labelledby={titleId}>
      <h2 id={titleId} className="section-title">You may also like</h2>
      {failed ? <div className="notice" role="alert">
        <p>Could not load similar products.</p>
        <button type="button" onClick={() => { setFailed(false); setAttempt(attempt + 1); }}>Try again</button>
      </div> : items ? (
        <div className="product-grid">{items.map((product) => <ProductCard key={product.id} product={product} account={account} showCartAction />)}</div>
      ) : <ProductGridSkeleton count={5} label="Loading similar products…" />}
    </section>
  );
}
