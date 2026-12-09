import { useEffect, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { fetchRecommendedProducts, recommendedUrl } from "../api/recommended";
import type { AccountState } from "./BuyerAccount";
import { getTotalPages, PageTitle, ProductGridSkeleton } from "./catalogDisplay";
import { ProductCard } from "./ProductCard";
import { navigate } from "../navigation";

export function RecommendedPage({ account, offset, maxPrice }: { account: AccountState; offset: number; maxPrice: string }) {
  useEffect(() => {
    function revalidateRestoredPage(event: PageTransitionEvent) {
      if (event.persisted) window.location.reload();
    }
    window.addEventListener("pageshow", revalidateRestoredPage);
    return () => window.removeEventListener("pageshow", revalidateRestoredPage);
  }, []);

  return <>
    <PageTitle icon="heart" eyebrow="Picked for you" title="Recommended" subtitle="Products ranked by similarity to what you browse, search, and buy." />
    {account.status === "loading" && <p role="status">Loading your session...</p>}
    {account.status === "guest" && <p><a href="/sign-in">Sign in</a> for recommendations, or <a href="/popular">browse Popular</a>.</p>}
    {account.status === "error" && <p role="alert">Could not load your session. <a href="/recommended">Try again</a>.</p>}
    {account.status === "signed_in" && <BuyerRecommendations key={account.buyer.id} buyerId={account.buyer.id}
      account={account} offset={offset} maxPrice={maxPrice} />}
  </>;
}

function BuyerRecommendations({ buyerId, account, offset, maxPrice }: { buyerId: string; account: AccountState; offset: number; maxPrice: string }) {
  const [page, setPage] = useState<Awaited<ReturnType<typeof fetchRecommendedProducts>>>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    let active = true;
    void fetchRecommendedProducts(buyerId, offset, maxPrice).then(
      (result) => { if (active) setPage(result); },
      (failure: unknown) => {
        if (!active) return;
        setError(failure instanceof AccountRequestError && (failure.status === 401 || failure.status === 422)
          ? failure.status === 401 ? "Sign in again to see recommendations." : "Enter a valid maximum price."
          : "Recommendations are temporarily unavailable.");
      },
    );
    return () => { active = false; };
  }, [buyerId, offset, maxPrice]);

  return <>
    <form className="search-filters" action="/recommended" method="get" onSubmit={(event) => {
      event.preventDefault();
      const value = String(new FormData(event.currentTarget).get("max_price_vnd") ?? "").trim();
      navigate(recommendedUrl(0, value));
    }}>
      <label>Maximum price per item (VND)
        <input name="max_price_vnd" inputMode="numeric" pattern="0|[1-9][0-9]{0,18}" defaultValue={maxPrice} />
      </label>
      <div className="search-filter-actions"><button type="submit">Apply</button>
        {maxPrice && <a href="/recommended">Clear</a>}
      </div>
    </form>
    {error && <div className="notice" role="alert"><p>{error}</p>
      <a href={recommendedUrl(offset, maxPrice)}>Try again</a> · <a href="/popular">Browse Popular</a>
    </div>}
    {!page && !error && <ProductGridSkeleton />}
    {page?.mode === "catalog" && <>
      <h2>Browse products</h2>
      <p>View or add products to your cart to see recommendations based on your activity.</p>
    </>}
    {page && (page.items.length > 0 ? <div className="product-grid">
      {page.items.map((product) => <ProductCard key={product.id} product={product} account={account} showCartAction />)}
    </div> : <p>No eligible products found.</p>)}
    {page && (offset > 0 || page.next_offset !== null) && <nav className="pagination" aria-label="Recommended pages">
      {offset > 0
        ? <a className="pagination-prev" href={recommendedUrl(Math.max(0, offset - 24), maxPrice)}>Previous page</a>
        : <span className="pagination-disabled pagination-prev">Previous page</span>}
      <span className="pagination-current">Page {Math.floor(offset / 24) + 1} of {getTotalPages(page.total_count, 24) ?? "?"}</span>
      {page.next_offset !== null
        ? <a className="pagination-next" href={recommendedUrl(page.next_offset, maxPrice)}>Next page</a>
        : <span className="pagination-disabled pagination-next">Next page</span>}
    </nav>}
  </>;
}
