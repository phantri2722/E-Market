import { useEffect, useRef, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { addBuyerCartItem, fetchBuyerCart, type Cart } from "../api/cart";
import { CatalogRequestError, fetchProduct, type ProductDetail as Product } from "../api/catalog";
import { recordProductView } from "../api/popular";
import type { AccountState } from "./BuyerAccount";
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
          {account.status === "signed_in" && <AddToCart key={`${account.buyer.id}:${id}`}
            buyerId={account.buyer.id} productId={id} inStock={product.in_stock} />}
          {account.status === "guest" && product.in_stock && <p><a href="/sign-in">Sign in</a> to add to your cart.</p>}
          {account.status === "error" && product.in_stock && <p role="alert">Reload the page to check your session.</p>}
          <dl className="product-facts">
            <div><dt>Shop</dt><dd>{product.shop.name}</dd></div>
            <div><dt>Seller province</dt><dd>{product.shop.province_code}</dd></div>
          </dl>
        </div>
      </article>
      {product.description && (
        <section className="description">
          <h2>Description</h2>
          <p>{product.description}</p>
        </section>
      )}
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
      <button type="button" disabled={!inStock || pending || reviewCart} onClick={() => void add()}>Add to cart</button>
      {feedback && <p role={feedback.error ? "alert" : "status"}>{feedback.message}</p>}
      {uncertain && <button type="button" disabled={pending} onClick={() => void checkCart()}>Check cart</button>}
      {feedback && <a href="/cart">View cart</a>}
    </div>
  );
}
