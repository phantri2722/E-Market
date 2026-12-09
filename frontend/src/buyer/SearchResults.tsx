import { getTotalPages, PageTitle, ProductGridSkeleton } from "./catalogDisplay";
import { useEffect, useState, type FormEvent } from "react";
import { CatalogRequestError, fetchCategories, type Category, type ProductPage } from "../api/catalog";
import { fetchSearch, searchFilters, searchUrl, type SearchFilters } from "../api/search";
import type { AccountState } from "./BuyerAccount";
import { ProductCard } from "./ProductCard";
import { navigate } from "../navigation";

const PAGE_SIZE = 24;

function FilterForm({ query, filters, categories }: { query: string; filters: SearchFilters; categories: Category[] }) {
  const [category, setCategory] = useState(filters.category ?? "");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const params = new URLSearchParams();
    new FormData(event.currentTarget).forEach((value, key) => params.set(key, String(value)));
    navigate(searchUrl(query, searchFilters(params)));
  }

  return (
    <form className="search-filters" onSubmit={submit}>
      <label>Category
        <select name="category" value={category} onChange={(event) => setCategory(event.currentTarget.value)}>
          <option value="">All categories</option>
          {filters.category && !categories.some((category) => category.slug === filters.category) && (
            <option value={filters.category}>{filters.category}</option>
          )}
          {categories.map((category) => <option key={category.slug} value={category.slug}>{category.name}</option>)}
        </select>
      </label>
      <label>Min price (VND)
        <input name="min_price_vnd" defaultValue={filters.min_price_vnd} inputMode="numeric" pattern="[0-9]{1,19}" />
      </label>
      <label>Max price (VND)
        <input name="max_price_vnd" defaultValue={filters.max_price_vnd} inputMode="numeric" pattern="[0-9]{1,19}" />
      </label>
      <label>Brand
        <input name="brand" defaultValue={filters.brand} maxLength={100} />
      </label>
      <label>Minimum rating
        <select name="min_rating" defaultValue={filters.min_rating ?? ""}>
          <option value="">Any</option>
          {["4", "3", "2", "1"].map((stars) => <option key={stars} value={stars}>{stars}★ & up</option>)}
        </select>
      </label>
      <label>Seller province code
        <input name="province_code" defaultValue={filters.province_code} maxLength={16} />
      </label>
      <div className="search-filter-actions">
        <button type="submit">Apply filters</button>
        <a href={searchUrl(query)}>Clear filters</a>
      </div>
    </form>
  );
}

export function SearchResults({ query, filters, offset, account }: { query: string; filters: SearchFilters; offset: number; account: AccountState }) {
  const [categories, setCategories] = useState<Category[]>([]);
  const [page, setPage] = useState<ProductPage>();
  const [error, setError] = useState<string>();
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (!query) return;
    const controller = new AbortController();
    const signal = controller.signal;

    fetchCategories(signal).then(({ items }) => {
      if (!signal.aborted) setCategories(items);
    }, () => {});
    fetchSearch(query, filters, offset, signal).then(
      (result) => { if (!signal.aborted) setPage(result); },
      (failure: unknown) => {
        if (signal.aborted) return;
        const status = failure instanceof CatalogRequestError ? failure.status : undefined;
        setError(status === 404 ? "Category not found." : status === 422
          ? "Check your search terms and filters." : "Search is temporarily unavailable.");
      },
    );
    return () => controller.abort();
  }, [query, filters, offset, retry]);

  if (!query) return <PageTitle icon="search" title="Enter a product to search for" />;

  return (
    <section>
      <PageTitle icon="search" eyebrow="Search results" title={`“${query}”`} subtitle="Ranked by keyword relevance and meaning. Narrow the list with the filters below." />
      <FilterForm query={query} filters={filters} categories={categories} />
      {error ? (
        <div className="notice" role="alert">
          <p>{error}</p>
          <button type="button" onClick={() => { setError(undefined); setRetry(retry + 1); }}>Try again</button>
        </div>
      ) : !page ? <ProductGridSkeleton label="Searching products…" /> : (
        <>
          {page.items.length ? (
            <div className="product-grid">
              {page.items.map((product) => <ProductCard key={product.id} product={product} account={account} showCartAction />)}
            </div>
          ) : <p className="notice">No matching products.</p>}
          {(offset > 0 || page.next_offset !== null) && (
            <nav className="pagination" aria-label="Search pages">
              {offset > 0
                ? <a className="pagination-prev" href={searchUrl(query, filters, Math.max(0, offset - PAGE_SIZE))}>← Previous</a>
                : <span className="pagination-disabled pagination-prev">Previous</span>}
              <span className="pagination-current">Page {Math.floor(offset / PAGE_SIZE) + 1} of {getTotalPages(page.total_count, PAGE_SIZE) ?? "?"}</span>
              {page.next_offset !== null
                ? <a className="pagination-next" href={searchUrl(query, filters, page.next_offset)}>Next →</a>
                : <span className="pagination-disabled pagination-next">Next</span>}
            </nav>
          )}
        </>
      )}
    </section>
  );
}
