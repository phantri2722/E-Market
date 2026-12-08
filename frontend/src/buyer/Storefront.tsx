import { useEffect, useState } from "react";
import { CatalogRequestError, fetchCategories, fetchProducts, type Category } from "../api/catalog";
import { Icon, type IconName } from "../icons";
import { ProductGridSkeleton, catalogUrl } from "./catalogDisplay";
import { ProductCard } from "./ProductCard";

const PAGE_SIZE = 24;

const CATEGORY_ICONS: Record<string, IconName> = {
  "dien-tu": "bolt", "thoi-trang": "tag", "nha-cua-va-doi-song": "store", "sach-va-van-phong-pham": "receipt",
};

function Hero() {
  return (
    <section className="hero" aria-labelledby="hero-title">
      <div className="hero-copy">
        <p className="hero-badge"><Icon name="sparkle" size={16} /> New: AI shopping assistant</p>
        <h1 id="hero-title">Everything you need, <span className="gradient-text">from shops you trust.</span></h1>
        <p>Search across every shop at once, get picks tuned to your taste, and check out from several shops in one payment.</p>
        <div className="hero-actions">
          <a className="button-primary" href="/assistant"><Icon name="sparkle" /> Ask the assistant</a>
          <a className="button-ghost" href="/popular"><Icon name="flame" /> See what’s trending</a>
        </div>
      </div>
      <ul className="hero-features" aria-label="Why shop here">
        <li><span><Icon name="search" /></span><div><strong>Smart search</strong><small>Keywords and meaning, in one ranking</small></div></li>
        <li><span><Icon name="store" /></span><div><strong>Many shops, one cart</strong><small>A single checkout split per shop</small></div></li>
        <li><span><Icon name="star" /></span><div><strong>Verified reviews</strong><small>Only from delivered orders</small></div></li>
        <li><span><Icon name="shield" /></span><div><strong>Safe retries</strong><small>Never charged twice for one order</small></div></li>
      </ul>
    </section>
  );
}

function CategoryChips({ categories, selected }: { categories: Category[]; selected: string | null }) {
  const top = categories.filter((category) => category.parent_slug === null);
  if (top.length === 0) return null;
  return (
    <nav className="category-chips" aria-label="Top categories">
      <a href={catalogUrl()} aria-current={selected === null ? "page" : undefined}><Icon name="grid" /> All</a>
      {top.map((category) => (
        <a key={category.slug} href={catalogUrl(category.slug)} aria-current={category.slug === selected ? "page" : undefined}>
          <Icon name={CATEGORY_ICONS[category.slug] ?? "tag"} /> {category.name}
        </a>
      ))}
    </nav>
  );
}

function CategoryLinks({ categories, selected }: { categories: Category[]; selected: string | null }) {
  const byParent = new Map<string | null, Category[]>();
  for (const category of categories) {
    const siblings = byParent.get(category.parent_slug) ?? [];
    siblings.push(category);
    byParent.set(category.parent_slug, siblings);
  }

  function branch(parent: string | null) {
    const items = byParent.get(parent);
    if (!items?.length) return null;
    return (
      <ul>
        {items.map((category) => (
          <li key={category.slug}>
            <a
              href={catalogUrl(category.slug)}
              aria-current={category.slug === selected ? "page" : undefined}
            >
              {category.name}
            </a>
            {branch(category.slug)}
          </li>
        ))}
      </ul>
    );
  }

  return (
    <nav className="category-nav" aria-label="Product categories">
      <a href={catalogUrl()} aria-current={selected === null ? "page" : undefined}>All products</a>
      {branch(null)}
    </nav>
  );
}

export function Storefront({ category, offset }: { category: string | null; offset: number }) {
  const [categories, setCategories] = useState<Category[]>([]);
  const [categoriesUnavailable, setCategoriesUnavailable] = useState(false);
  const [page, setPage] = useState<Awaited<ReturnType<typeof fetchProducts>>>();
  const [error, setError] = useState<string>();
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    fetchCategories(signal).then(
      (result) => {
        if (signal.aborted) return;
        setCategories(result.items);
        setCategoriesUnavailable(false);
      },
      () => { if (!signal.aborted) setCategoriesUnavailable(true); },
    );
    fetchProducts(category, offset, signal).then(
      (result) => { if (!signal.aborted) setPage(result); },
      (failure: unknown) => {
        if (signal.aborted) return;
        setError(
          failure instanceof CatalogRequestError && failure.status === 404
            ? "Category not found."
            : "We couldn’t load the catalog.",
        );
      },
    );
    return () => controller.abort();
  }, [category, offset, retry]);

  const heading = categories.find((item) => item.slug === category)?.name ?? "Products";

  return (
    <>
    {category === null && offset === 0 && <Hero />}
    <CategoryChips categories={categories} selected={category} />
    <div className="catalog-layout">
      <details className="category-panel" open={window.matchMedia("(min-width: 761px)").matches}>
        <summary>Categories</summary>
        <CategoryLinks categories={categories} selected={category} />
        {categoriesUnavailable && !error && (
          <div className="notice" role="status">
            <p>Categories are temporarily unavailable.</p>
            <button onClick={() => setRetry(retry + 1)}>Retry categories</button>
          </div>
        )}
      </details>
      <section aria-labelledby="catalog-heading">
        <div className="section-head">
          {category === null && offset === 0
            ? <h2 id="catalog-heading" className="section-title">Browse all products</h2>
            : <h1 id="catalog-heading">{heading}</h1>}
          {page && <span className="muted">Page {Math.floor(offset / PAGE_SIZE) + 1}</span>}
        </div>
        {error ? (
          <div className="notice" role="alert">
            <p>{error}</p>
            <button onClick={() => { setError(undefined); setRetry(retry + 1); }}>Try again</button>
          </div>
        ) : !page ? <ProductGridSkeleton count={12} /> : (
          <>
            {page.items.length > 0 ? (
              <div className="product-grid">
                {page.items.map((product) => <ProductCard key={product.id} product={product} />)}
              </div>
            ) : <p className="notice">No products on this page.</p>}
            {(offset > 0 || page.next_offset !== null) && (
              <nav className="pagination" aria-label="Catalog pages">
                {offset > 0 && <a href={catalogUrl(category, Math.max(0, offset - PAGE_SIZE))}>← Previous</a>}
                {page.next_offset !== null && <a href={catalogUrl(category, page.next_offset)}>Next →</a>}
              </nav>
            )}
          </>
        )}
      </section>
    </div>
    </>
  );
}
