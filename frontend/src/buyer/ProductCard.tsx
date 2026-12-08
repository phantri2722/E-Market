import type { Product } from "../api/catalog";
import { Icon } from "../icons";
import { CatalogImage, StockStatus, formatPrice } from "./catalogDisplay";

export function ProductCard({ product }: { product: Product }) {
  return (
    <article className="product-card">
      <a className="product-link" href={`/products/${product.id}`}>
        <div className="product-media">
          <CatalogImage src={product.primary_image_url} alt="" />
          {!product.in_stock && <span className="media-badge">Sold out</span>}
          <span className="media-cta" aria-hidden="true">View details <Icon name="arrow" size={14} /></span>
        </div>
        <div className="product-summary">
          {product.brand && <p className="product-brand">{product.brand}</p>}
          <h2>{product.name}</h2>
          <p className="product-shop"><Icon name="store" size={14} /> {product.shop.name}
            <span className="product-province"><Icon name="pin" size={12} />{product.shop.province_code}</span></p>
          <div className="product-bottom">
            <p className="price">{formatPrice(product.unit_price_vnd)}</p>
            <StockStatus available={product.in_stock} />
          </div>
        </div>
      </a>
    </article>
  );
}
