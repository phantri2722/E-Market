import { useEffect, useState } from "react";
import { CatalogRequestError, fetchProduct, type ProductDetail as Product } from "../api/catalog";
import { CatalogImage, StockStatus, catalogUrl, formatPrice } from "./catalogDisplay";

export function ProductDetail({ id }: { id: string }) {
  const [product, setProduct] = useState<Product>();
  const [error, setError] = useState<string>();
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetchProduct(id, controller.signal).then(
      (result) => {
        if (!controller.signal.aborted) setProduct(result);
      },
      (failure: unknown) => {
        if (controller.signal.aborted) return;
        setError(
          failure instanceof CatalogRequestError && (failure.status === 404 || failure.status === 422)
            ? "Product not found."
            : "We couldn’t load this product.",
        );
      },
    );
    return () => controller.abort();
  }, [id, retry]);

  if (!product) {
    return (
      <>
        <a className="back-link" href={catalogUrl()}>← All products</a>
        <h1>Product details</h1>
        {error ? (
          <div className="notice" role="alert">
            <p>{error}</p>
            {error !== "Product not found." && (
              <button onClick={() => { setError(undefined); setRetry(retry + 1); }}>Try again</button>
            )}
          </div>
        ) : <p role="status">Loading product…</p>}
      </>
    );
  }

  const image = product.image_urls[selected] ?? product.primary_image_url;
  return (
    <>
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <a href={catalogUrl()}>All products</a>
        <a href={catalogUrl(product.category_slug)}>{product.category_name}</a>
      </nav>
      <article className="product-detail">
        <div>
          <div className="product-media detail-media">
            <CatalogImage key={image} src={image} alt={product.name} eager />
          </div>
          {product.image_urls.length > 1 && (
            <div className="thumbnails" aria-label="Product photos">
              {product.image_urls.map((url, index) => (
                <button
                  key={index}
                  type="button"
                  onClick={() => setSelected(index)}
                  aria-label={`View photo ${index + 1}`}
                  aria-pressed={selected === index}
                >
                  <CatalogImage src={url} alt="" />
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="product-info">
          {product.brand && <p className="muted">{product.brand}</p>}
          <h1>{product.name}</h1>
          <p className="price detail-price">{formatPrice(product.unit_price_vnd)}</p>
          <StockStatus available={product.in_stock} />
          <dl className="product-facts">
            <div><dt>Shop</dt><dd>{product.shop.name}</dd></div>
            <div><dt>Seller province</dt><dd>{product.shop.province_code}</dd></div>
          </dl>
          {product.description && (
            <section className="description">
              <h2>Description</h2>
              <p>{product.description}</p>
            </section>
          )}
        </div>
      </article>
    </>
  );
}
