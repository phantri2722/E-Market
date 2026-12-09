import { useEffect, useState } from "react";
import {
  CATALOG_PAGE_SIZE, CATALOG_SORT_LABELS, CatalogRequestError, catalogSort, fetchCategories, fetchProducts,
  type CatalogSort, type Category,
} from "../api/catalog";
import { StorefrontSymbol } from "../icons";
import { navigate } from "../navigation";
import type { AccountState } from "./BuyerAccount";
import { ProductGridSkeleton, catalogUrl, getTotalPages } from "./catalogDisplay";
import { ProductCard } from "./ProductCard";

const CATEGORY_SHORTCUTS = new Map([
  ["sach-va-van-phong-pham", "menu_book"],
  ["dien-tu", "bolt"],
  ["thoi-trang", "sell"],
  ["nha-cua-va-doi-song", "chair"],
]);

const HERO_FEATURES = [
  ["search", "Smart search", "Keywords and meaning, in one ranking"],
  ["storefront", "Many shops, one cart", "A single checkout split per shop"],
  ["star", "Verified reviews", "Only from delivered orders"],
  ["verified_user", "Safe retries", "Never charged twice for one order"],
];

function Hero() {
  return (
    <section className="home-hero" aria-labelledby="hero-title">
      <div className="home-hero-copy">
        <span className="home-hero-badge"><StorefrontSymbol name="auto_awesome" size={15} /> New: AI shopping assistant</span>
        <h1 id="hero-title">Everything you need, from shops you trust.</h1>
        <p>Search across every shop at once, get picks tuned to your taste, and check out from several shops in one payment.</p>
        <div className="home-hero-actions">
          <a className="button-primary" href="/assistant"><StorefrontSymbol name="auto_awesome" /> Ask the assistant</a>
          <a className="button-ghost" href="/popular"><StorefrontSymbol name="local_fire_department" /> See what's trending</a>
        </div>
      </div>
      <div className="home-features">
        {HERO_FEATURES.map(([icon, title, description]) => (
          <article key={icon}>
            <span className="home-feature-icon"><StorefrontSymbol name={icon} /></span>
            <div><h2>{title}</h2><p>{description}</p></div>
          </article>
        ))}
      </div>
    </section>
  );
}

function CategoryChips({ categories, selected, sort }: { categories: Category[]; selected: string | null; sort: CatalogSort }) {
  return (
    <nav className="home-category-chips" aria-label="Category shortcuts">
      <a href={catalogUrl(null, 0, sort)} aria-current={selected === null ? "page" : undefined}>
        <StorefrontSymbol name="grid_view" /> All
      </a>
      {categories.map(({ slug, name }) => (
        <a key={slug} href={catalogUrl(slug, 0, sort)} aria-current={slug === selected ? "page" : undefined}>
          <StorefrontSymbol name={CATEGORY_SHORTCUTS.get(slug) ?? "sell"} /> {name}
        </a>
      ))}
    </nav>
  );
}

function CategoryLinks({ roots, categories, selected, totalCount, sort }: {
  roots: Category[];
  categories: Category[];
  selected: string | null;
  totalCount: number | undefined;
  sort: CatalogSort;
}) {
  const byParent = new Map<string, Category[]>();
  for (const category of categories) {
    if (category.parent_slug === null) continue;
    const siblings = byParent.get(category.parent_slug) ?? [];
    siblings.push(category);
    byParent.set(category.parent_slug, siblings);
  }

  function renderBranch(items: Category[]) {
    return (
      <ul>
        {items.map(({ slug, name }) => {
          const children = byParent.get(slug);
          return (
            <li key={slug}>
              <a href={catalogUrl(slug, 0, sort)} aria-current={slug === selected ? "page" : undefined}>{name}</a>
              {children && renderBranch(children)}
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <nav className="home-category-nav" aria-label="Category tree">
      <a className="home-category-all" href={catalogUrl(null, 0, sort)} aria-current={selected === null ? "page" : undefined}>
        All products
        {totalCount !== undefined && <span>{totalCount}</span>}
      </a>
      {renderBranch(roots)}
    </nav>
  );
}

function CatalogPagination({ previous, next, current, total }: {
  previous: string | undefined;
  next: string | undefined;
  current: number;
  total: number | undefined;
}) {
  const previousLabel = <><StorefrontSymbol name="chevron_left" /> Previous</>;
  const nextLabel = <>Next <StorefrontSymbol name="chevron_right" /></>;
  return (
    <nav className="home-pagination" aria-label="Catalog pages">
      {previous ? <a href={previous}>{previousLabel}</a> : <button type="button" disabled>{previousLabel}</button>}
      <span>Page {current}{total ? ` of ${total}` : ""}</span>
      {next ? <a href={next}>{nextLabel}</a> : <button type="button" disabled>{nextLabel}</button>}
    </nav>
  );
}

export function Storefront({ category, offset, account }: { category: string | null; offset: number; account: AccountState }) {
  const heroVisible = category === null && offset === 0;
  const sort = catalogSort(new URLSearchParams(window.location.search).get("sort"));
  const [categories, setCategories] = useState<Category[]>([]);
  const [categoriesUnavailable, setCategoriesUnavailable] = useState(false);
  const [page, setPage] = useState<Awaited<ReturnType<typeof fetchProducts>>>();
  const [error, setError] = useState<string>();
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    fetchCategories(signal).then(
      ({ items }) => {
        if (signal.aborted) return;
        setCategories(items);
        setCategoriesUnavailable(false);
      },
      () => { if (!signal.aborted) setCategoriesUnavailable(true); },
    );

    fetchProducts(category, offset, sort, signal).then(
      (result) => { if (!signal.aborted) setPage(result); },
      (failure: unknown) => {
        if (signal.aborted) return;
        setError(failure instanceof CatalogRequestError && failure.status === 404
          ? "Category not found."
          : "We couldn’t load the catalog.");
      },
    );
    return () => controller.abort();
  }, [category, offset, sort, retry]);

  const rootOrder = [...CATEGORY_SHORTCUTS.keys()];
  const categoryOrder = (slug: string) => {
    const index = rootOrder.indexOf(slug);
    return index === -1 ? rootOrder.length : index;
  };
  const roots = categories.filter(({ parent_slug }) => parent_slug === null)
    .sort((left, right) => categoryOrder(left.slug) - categoryOrder(right.slug));
  const heading = category === null ? "Browse all products" : categories.find(({ slug }) => slug === category)?.name ?? "Products";
  const totalCount = page && Number.isSafeInteger(page.total_count) && page.total_count >= 0 ? page.total_count : undefined;
  const currentPage = Math.floor(offset / CATALOG_PAGE_SIZE) + 1;
  const totalPages = getTotalPages(totalCount, CATALOG_PAGE_SIZE);

  function retryCatalog() {
    setError(undefined);
    setRetry((value) => value + 1);
  }

  return (
    <div className="buyer-home">
      {heroVisible && <Hero />}
      <CategoryChips categories={roots} selected={category} sort={sort} />
      <section className="home-catalog" aria-labelledby="catalog-heading">
        <aside className="home-category-panel" aria-label="Product categories">
          <h2>Categories</h2>
          <CategoryLinks roots={roots} categories={categories} selected={category} sort={sort}
            totalCount={category === null ? totalCount : undefined} />
          {categoriesUnavailable && !error && (
            <div className="notice" role="status">
              <p>Categories are temporarily unavailable.</p>
              <button type="button" onClick={retryCatalog}>Retry categories</button>
            </div>
          )}
        </aside>
        <div className="home-catalog-content">
          <div className="home-catalog-heading">
            <div>
              {heroVisible ? <h2 id="catalog-heading">{heading}</h2> : <h1 id="catalog-heading">{heading}</h1>}
              {page && <p>Showing {page.items.length}{totalCount === undefined ? "" : ` of ${totalCount}`} products · Page {currentPage}</p>}
            </div>
            <label className="home-catalog-sort">
              <span>Sort by</span>
              <select value={sort} onChange={(event) => navigate(catalogUrl(category, 0, catalogSort(event.currentTarget.value)))}>
                {Object.entries(CATALOG_SORT_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          </div>
          {error ? (
            <div className="notice" role="alert">
              <p>{error}</p>
              <button type="button" onClick={retryCatalog}>Try again</button>
            </div>
          ) : !page ? <ProductGridSkeleton count={CATALOG_PAGE_SIZE} /> : (
            <>
              {page.items.length > 0 ? (
                <div className="product-grid">
                  {page.items.map((product) => <ProductCard key={product.id} product={product} account={account} showCartAction catalog />)}
                </div>
              ) : <p className="notice">No products on this page.</p>}
              {(page.items.length > 0 || offset > 0) && (
                <CatalogPagination
                  previous={offset > 0 ? catalogUrl(category, Math.max(0, offset - CATALOG_PAGE_SIZE), sort) : undefined}
                  next={page.next_offset !== null ? catalogUrl(category, page.next_offset, sort) : undefined}
                  current={currentPage}
                  total={totalPages}
                />
              )}
            </>
          )}
        </div>
      </section>
    </div>
  );
}
