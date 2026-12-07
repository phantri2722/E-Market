import type { Product } from "../api/catalog";
import { CatalogImage, StockStatus, formatPrice } from "./catalogDisplay";

export function ProductCard({ product }: { product: Product }) {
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
