import { useEffect, useState } from "react";
import { CatalogRequestError, fetchCategories, fetchProducts, type Category, type Product } from "../api/catalog";
import { CatalogImage, StockStatus, catalogUrl, formatPrice } from "./catalogDisplay";

const PAGE_SIZE = 24;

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

function ProductCard({ product }: { product: Product }) {
  return (
    <article className="product-card">
      <a className="product-link" href={`/products/${product.id}`}>
        <div className="product-media">
          <CatalogImage src={product.primary_image_url} alt="" />
        </div>
        <div className="product-summary">
          <h2>{product.name}</h2>
          <p className="muted">{product.shop.name}</p>
          <p className="price">{formatPrice(product.unit_price_vnd)}</p>
          <StockStatus available={product.in_stock} />
        </div>
      </a>
    </article>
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
        <h1 id="catalog-heading">{heading}</h1>
        {error ? (
          <div className="notice" role="alert">
            <p>{error}</p>
            <button onClick={() => { setError(undefined); setRetry(retry + 1); }}>Try again</button>
          </div>
        ) : !page ? <p role="status">Loading products…</p> : (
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
  );
}
