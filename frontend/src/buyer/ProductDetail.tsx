import { useEffect, useRef, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { addBuyerCartItem, fetchBuyerCart, type Cart } from "../api/cart";
import { CatalogRequestError, fetchProduct, type ProductDetail as Product } from "../api/catalog";
import { recordProductView } from "../api/popular";
import type { AccountState } from "./BuyerAccount";
import { Icon } from "../icons";
import { ProductReviews, Stars } from "./ProductReviews";
import { SimilarProducts } from "./SimilarProducts";
import { CatalogImage, StockStatus, catalogUrl, formatPrice } from "./catalogDisplay";

export function ProductDetail({ id, account }: { id: string; account: AccountState }) {
  const [product, setProduct] = useState<Product>();
  const [error, setError] = useState<string>();
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState(0);
  const recorded = useRef<string | undefined>(undefined);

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

  useEffect(() => {
    if (product?.id !== id || recorded.current === id || (account.status !== "guest" && account.status !== "signed_in")) return;
    recorded.current = id;
    void recordProductView(id, account.status === "signed_in" ? account.buyer.id : undefined).catch(() => {});
  }, [account, id, product]);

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
        ) : <div className="detail-skeleton" aria-busy="true"><p className="visually-hidden" role="status">Loading product…</p><div className="skeleton skeleton-media" /><div><div className="skeleton skeleton-line" /><div className="skeleton skeleton-line short" /><div className="skeleton skeleton-line price" /></div></div>}
      </>
    );
  }

  const image = product.image_urls[selected] ?? product.primary_image_url;
  return (
    <>
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <a href={catalogUrl()}>Home</a>
        <a href={catalogUrl(product.category_slug)}>{product.category_name}</a>
        <span aria-current="page">{product.name}</span>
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
          <div className="detail-tags">
            <a className="pill" href={catalogUrl(product.category_slug)}><Icon name="tag" size={14} /> {product.category_name}</a>
            {product.brand && <span className="pill pill-soft">{product.brand}</span>}
          </div>
          <h1>{product.name}</h1>
          {product.rating_average ? (
            <a className="rating-link" href="#reviews-heading"><Stars value={Number(product.rating_average)} />
              <strong>{product.rating_average}</strong>
              <span>({product.rating_count} review{product.rating_count === 1 ? "" : "s"})</span></a>
          ) : <p className="muted">No reviews yet</p>}
          <div className="price-panel">
            <p className="price detail-price">{formatPrice(product.unit_price_vnd)}</p>
            <StockStatus available={product.in_stock} />
          </div>
          {account.status === "signed_in" && account.buyer.role === "buyer" && <AddToCart key={`${account.buyer.id}:${id}`}
            buyerId={account.buyer.id} productId={id} inStock={product.in_stock} />}
          {account.status === "guest" && product.in_stock && <p><a href="/sign-in">Sign in</a> to add to your cart.</p>}
          {account.status === "error" && product.in_stock && <p role="alert">Reload the page to check your session.</p>}
          <div className="seller-card">
            <span className="seller-avatar"><Icon name="store" size={20} /></span>
            <div><strong>{product.shop.name}</strong><small><Icon name="pin" size={12} /> Ships from province {product.shop.province_code}</small></div>
          </div>
          <ul className="trust-list">
            <li><Icon name="shield" size={16} /> Prices and stock rechecked at checkout</li>
            <li><Icon name="truck" size={16} /> Track each shop order from dispatch to delivery</li>
            <li><Icon name="receipt" size={16} /> Cancel free of charge before the shop dispatches</li>
          </ul>
        </div>
      </article>
      {product.description && (
        <section className="description">
          <h2 className="section-title">Description</h2>
          <p>{product.description}</p>
        </section>
      )}
      <ProductReviews key={`reviews-${product.id}`} productId={product.id} account={account} />
      <SimilarProducts key={product.id} productId={product.id} />
    </>
  );
}

function AddToCart({ buyerId, productId, inStock }: { buyerId: string; productId: string; inStock: boolean }) {
  const [pending, setPending] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [reviewCart, setReviewCart] = useState(false);
  const [feedback, setFeedback] = useState<{ message: string; error: boolean }>();

  function quantityIn(cart: Cart) {
    return cart.groups.flatMap((group) => group.items).find((item) => item.product_id === productId)?.quantity ?? 0;
  }

  async function checkCart(conflict?: string) {
    setPending(true);
    try {
      const quantity = quantityIn(await fetchBuyerCart(buyerId));
      setUncertain(false);
      const current = `Your cart currently has ${quantity} of this product.`;
      setFeedback({ message: conflict ? `${conflict} ${current}` : current, error: Boolean(conflict) });
    } catch {
      const message = "Could not check your cart. Try checking again before adding another.";
      setFeedback({ message: conflict ? `${conflict} ${message}` : message, error: true });
    } finally {
      setPending(false);
    }
  }

  async function add() {
    setPending(true);
    setFeedback(undefined);
    try {
      const quantity = quantityIn(await addBuyerCartItem(buyerId, productId));
      setFeedback({ message: `Added to cart. Quantity in cart: ${quantity}.`, error: false });
    } catch (failure) {
      if (failure instanceof AccountRequestError && failure.status === 409) {
        setReviewCart(true);
        setUncertain(true);
        await checkCart(failure.message);
      } else if (failure instanceof AccountRequestError && failure.status < 500) {
        setFeedback({ message: failure.message, error: true });
      } else {
        setReviewCart(true);
        setUncertain(true);
        await checkCart();
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="product-cart-action">
      <button type="button" disabled={!inStock || pending || reviewCart} onClick={() => void add()}><Icon name="cart" size={18} /> Add to cart</button>
      {feedback && <p role={feedback.error ? "alert" : "status"}>{feedback.message}</p>}
      {uncertain && <button type="button" disabled={pending} onClick={() => void checkCart()}>Check cart</button>}
      {feedback && <a href="/cart">View cart</a>}
    </div>
  );
}
