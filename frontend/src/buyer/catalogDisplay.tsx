import { useState } from "react";
import type { CatalogSort } from "../api/catalog";
import { Icon, type IconName } from "../icons";

const priceFormat = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "VND",
  currencyDisplay: "code",
  maximumFractionDigits: 0,
});

export function formatPrice(value: string) {
  return priceFormat.format(BigInt(value));
}

export function getTotalPages(totalCount: unknown, pageSize: number): number | undefined {
  if (typeof totalCount !== "number" || !Number.isFinite(totalCount) || totalCount < 0) return undefined;
  return Math.ceil(totalCount / pageSize);
}

export function catalogUrl(category: string | null = null, offset = 0, sort: CatalogSort = "featured") {
  const params = new URLSearchParams();
  if (category !== null) params.set("category", category);
  if (offset > 0) params.set("offset", String(offset));
  if (sort !== "featured") params.set("sort", sort);
  const query = params.toString();
  return query ? `/catalog?${query}` : "/catalog";
}

export function CatalogImage({
  src,
  alt,
  eager = false,
}: {
  src: string | null;
  alt: string;
  eager?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  return src && !failed ? (
    <img src={src} alt={alt} loading={eager ? "eager" : "lazy"} decoding="async" onError={() => setFailed(true)} />
  ) : (
    <span className="image-fallback">Image unavailable</span>
  );
}

export function StockStatus({ available }: { available: boolean }) {
  return (
    <span className={available ? "stock in-stock" : "stock out-of-stock"}>
      {available ? "In stock" : "Out of stock"}
    </span>
  );
}

export function ProductGridSkeleton({ count = 8, label = "Loading products…" }: { count?: number; label?: string }) {
  return (
    <div className="product-grid" aria-busy="true">
      <p className="visually-hidden" role="status">{label}</p>
      {Array.from({ length: count }, (_, index) => (
        <div className="product-card skeleton-card" key={index} aria-hidden="true">
          <div className="skeleton skeleton-media" />
          <div className="product-summary">
            <div className="skeleton skeleton-line" />
            <div className="skeleton skeleton-line short" />
            <div className="skeleton skeleton-line price" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function PageTitle({ icon, title, subtitle, eyebrow }: {
  icon: IconName; title: string; subtitle?: string; eyebrow?: string;
}) {
  return (
    <header className="page-title">
      <span className="page-title-icon"><Icon name={icon} size={22} /></span>
      <div>
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {subtitle && <p className="page-subtitle">{subtitle}</p>}
      </div>
    </header>
  );
}
