import { useEffect, useState } from "react";
import { fetchPopularProducts, PopularRequestError, type PopularProducts } from "../api/popular";
import { PageTitle, ProductGridSkeleton } from "./catalogDisplay";
import { ProductCard } from "./ProductCard";

export function PopularPage({ cursor }: { cursor: string | null }) {
  const [page, setPage] = useState<PopularProducts>();
  const [error, setError] = useState<"expired" | "failed">();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void fetchPopularProducts(cursor, controller.signal).then(
      (result) => { if (!controller.signal.aborted) setPage(result); },
      (failure: unknown) => {
        if (controller.signal.aborted) return;
        setError(failure instanceof PopularRequestError && failure.status === 409 ? "expired" : "failed");
      },
    );
    return () => controller.abort();
  }, [cursor, attempt]);

  return (
    <>
      <PageTitle icon="flame" eyebrow="Trending now" title="Popular" subtitle="What shoppers are viewing, adding to cart, and buying across E-Market." />
      {error === "expired" && <div className="notice" role="alert">
        <p>This ranking has expired.</p><a href="/popular">Back to newest ranking</a>
      </div>}
      {error === "failed" && <div className="notice" role="alert">
        <p>Could not load Popular.</p>
        <button type="button" onClick={() => { setError(undefined); setAttempt(attempt + 1); }}>Try again</button>
        {cursor !== null && <> <a href="/popular">Back to newest ranking</a></>}
      </div>}
      {!error && !page && <ProductGridSkeleton />}
      {page && (page.items.length > 0 ? (
        <div className="product-grid">{page.items.map((product) => <ProductCard key={product.id} product={product} />)}</div>
      ) : cursor === null ? <p>No products are currently available.</p> : <p>No more available products in this ranking.</p>)}
      {page && (cursor !== null || page.next_cursor) && (
        <nav className="pagination" aria-label="Popular pages">
          {cursor !== null && <a href="/popular">Back to newest ranking</a>}
          {page.next_cursor && <a href={`/popular?${new URLSearchParams({ cursor: page.next_cursor })}`}>Next page</a>}
        </nav>
      )}
    </>
  );
}
