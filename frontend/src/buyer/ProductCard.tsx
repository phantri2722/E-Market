import type { Product } from "../api/catalog";
import { Icon, StorefrontSymbol } from "../icons";
import type { AccountState } from "./BuyerAccount";
import { CartAction } from "./CartAction";
import { CatalogImage, StockStatus, formatPrice } from "./catalogDisplay";

export function ProductCard({
  product,
  account,
  showCartAction = false,
  catalog = false,
}: {
  product: Product;
  account?: AccountState;
  showCartAction?: boolean;
  catalog?: boolean;
}) {
  const Heading = catalog ? "h3" : "h2";
  return (
    <article className={showCartAction ? "product-card product-card--action" : "product-card"}>
      <a className="product-link" href={`/products/${product.id}`}>
        <div className={"product-media" + (!product.in_stock ? " product-media--unavailable" : "")}>
          <CatalogImage src={product.primary_image_url} alt="" />
          {!catalog && !product.in_stock && <span className="media-badge">Sold out</span>}
          <span className="media-cta" aria-hidden="true">View details <Icon name="arrow" size={14} /></span>
        </div>
        <div className="product-summary">
          {!catalog && product.brand && <p className="product-brand">{product.brand}</p>}
          <Heading>{product.name}</Heading>
          {catalog && product.rating_count !== undefined && (
            <p className="product-card-rating">
              <StorefrontSymbol name="star" size={16} className={product.rating_average ? "rating-star" : undefined} />
              {product.rating_average
                ? <><strong>{Number(product.rating_average).toFixed(1)}</strong> <span>({product.rating_count})</span></>
                : "No reviews yet"}
            </p>
          )}
          <p className="product-shop">
            {catalog ? (
              <span className="product-shop-name"><StorefrontSymbol name="storefront" size={15} /> {product.shop.name}</span>
            ) : <><Icon name="store" size={14} /> {product.shop.name}</>}
            <span className="product-province">{!catalog && <Icon name="pin" size={12} />}{product.shop.province_code}</span>
          </p>
          <div className="product-bottom">
            <p className="price">{formatPrice(product.unit_price_vnd)}</p>
            <StockStatus available={product.in_stock} />
          </div>
        </div>
      </a>
      {showCartAction && account && (account.status !== "signed_in" || account.buyer.role === "buyer") && (
        <footer className="product-card-actions">
          {account.status === "signed_in" && account.buyer.role === "buyer" ? (
            <CartAction buyerId={account.buyer.id} productId={product.id} inStock={product.in_stock} compact />
          ) : account.status === "guest" ? (
            product.in_stock
              ? <a className="product-card-add" href="/sign-in" aria-label="Sign in to add to cart">
                <StorefrontSymbol name="add_shopping_cart" /> {catalog ? "Add to cart" : "Sign in to add"}
              </a>
              : <button className="product-card-add" type="button" disabled>Out of stock</button>
          ) : account.status === "loading" ? (
            <button className="product-card-add" type="button" disabled>Loading account…</button>
          ) : account.status === "error" ? (
            <p className="product-card-session-error" role="alert">Reload the page to check your session.</p>
          ) : null}
        </footer>
      )}
    </article>
  );
}
