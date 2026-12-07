import { useState } from "react";

const priceFormat = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "VND",
  currencyDisplay: "code",
  maximumFractionDigits: 0,
});

export function formatPrice(value: string) {
  return priceFormat.format(BigInt(value));
}

export function catalogUrl(category: string | null = null, offset = 0) {
  const params = new URLSearchParams();
  if (category !== null) params.set("category", category);
  if (offset > 0) params.set("offset", String(offset));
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
