import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import {
  advanceShopOrder, createShopProduct, fetchMyShops, fetchShopOrder, fetchShopOrders, fetchShopProduct,
  fetchShopProducts, updateShopProduct, withdrawShopProduct,
  type ProductInput, type SellerOrderDetail, type SellerOrderSummary, type SellerProduct, type SellerShop,
} from "../api/seller";
import type { AccountState } from "../buyer/BuyerAccount";
import { formatPrice } from "../buyer/catalogDisplay";
import { Icon } from "../icons";
import { navigate } from "../navigation";

export type SellerView =
  | { page: "orders"; orderId?: string }
  | { page: "products"; productId?: string };

const ORDER_LABELS = { paid: "Paid – ready to dispatch", shipping: "Shipping", completed: "Completed", cancelled: "Cancelled" };

function message(failure: unknown, fallback: string) {
  return failure instanceof AccountRequestError ? failure.message : fallback;
}

export function sellerUrl(shopId: string, path = "") {
  return `/seller${path}?shop=${shopId}`;
}

export function SellerCenter({ account, view, shopParam }: { account: AccountState; view: SellerView; shopParam: string | null }) {
  const [shops, setShops] = useState<SellerShop[]>();
  const [error, setError] = useState<string>();
  const userId = account.status === "signed_in" ? account.buyer.id : undefined;
  const isSeller = account.status === "signed_in" && account.buyer.role === "seller";

  useEffect(() => {
    if (!userId || !isSeller) return;
    let active = true;
    fetchMyShops(userId).then((result) => { if (active) setShops(result.items); },
      (failure: unknown) => { if (active) setError(message(failure, "Could not load your shops.")); });
    return () => { active = false; };
  }, [userId, isSeller]);

  if (account.status === "loading") return <p role="status">Loading your session…</p>;
  if (account.status !== "signed_in") return <p>Please <a href="/sign-in">sign in</a> with a seller account.</p>;
  if (!isSeller) return <p className="notice">The seller center is only for seller accounts.</p>;
  if (error) return <p className="notice" role="alert">{error}</p>;
  if (!shops) return <p role="status">Loading your shops…</p>;
  if (shops.length === 0) return <p className="notice">Your account is not a member of any shop yet. Ask an admin to add you.</p>;
  const shop = shops.find((item) => item.id === shopParam) ?? shops[0];

  return (
    <section className="console">
      <header className="console-header">
        <div className="console-title"><span className="page-title-icon"><Icon name="store" size={22} /></span>
          <div><p className="eyebrow">Seller center</p><h1>{shop.name}</h1></div></div>
        <label>Shop
          <select value={shop.id} onChange={(event) => navigate(sellerUrl(event.currentTarget.value,
            view.page === "products" ? "/products" : ""))}>
            {shops.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.province_code})</option>)}
          </select>
        </label>
      </header>
      <nav className="console-tabs" aria-label="Seller center">
        <a href={sellerUrl(shop.id)} aria-current={view.page === "orders" ? "page" : undefined}><Icon name="receipt" /> Orders</a>
        <a href={sellerUrl(shop.id, "/products")} aria-current={view.page === "products" ? "page" : undefined}><Icon name="box" /> Listings</a>
      </nav>
      {view.page === "orders"
        ? view.orderId ? <ShopOrder userId={account.buyer.id} shop={shop} orderId={view.orderId} />
          : <ShopOrders userId={account.buyer.id} shop={shop} />
        : view.productId ? <ProductEditor userId={account.buyer.id} shop={shop} productId={view.productId} />
          : <ShopProducts userId={account.buyer.id} shop={shop} />}
    </section>
  );
}

function ShopOrders({ userId, shop }: { userId: string; shop: SellerShop }) {
  const [status, setStatus] = useState("paid");
  const [cursor, setCursor] = useState<string | null>(null);
  const [page, setPage] = useState<{ items: SellerOrderSummary[]; next_before_order_id: string | null }>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    let active = true;
    setPage(undefined);
    fetchShopOrders(userId, shop.id, status || null, cursor).then((result) => { if (active) setPage(result); },
      (failure: unknown) => { if (active) setError(message(failure, "Could not load orders.")); });
    return () => { active = false; };
  }, [userId, shop.id, status, cursor]);

  return (
    <>
      <label className="console-filter">Status
        <select value={status} onChange={(event) => { setCursor(null); setStatus(event.currentTarget.value); }}>
          <option value="">All</option>
          {Object.entries(ORDER_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      {error && <p className="notice" role="alert">{error}</p>}
      {!page ? <p role="status">Loading orders…</p> : page.items.length === 0 ? <p className="muted">No orders here.</p> : (
        <table className="console-table">
          <thead><tr><th>Order</th><th>Buyer</th><th>Placed</th><th>Items</th><th>Total</th><th>Status</th></tr></thead>
          <tbody>
            {page.items.map((order) => (
              <tr key={order.order_id}>
                <td><a href={sellerUrl(shop.id, `/orders/${order.order_id}`)}>#{order.order_id}</a></td>
                <td>{order.buyer_name}</td>
                <td>{new Date(order.placed_at).toLocaleString()}</td>
                <td>{order.item_count}</td>
                <td>{formatPrice(order.total_vnd)}</td>
                <td><span className={`badge badge-${order.status}`}>{ORDER_LABELS[order.status]}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <nav className="pagination" aria-label="Order pages">
        {cursor && <button className="account-secondary" type="button" onClick={() => setCursor(null)}>Newest</button>}
        {page?.next_before_order_id && (
          <button className="account-secondary" type="button" onClick={() => setCursor(page.next_before_order_id)}>Older orders</button>
        )}
      </nav>
    </>
  );
}

function ShopOrder({ userId, shop, orderId }: { userId: string; shop: SellerShop; orderId: string }) {
  const [order, setOrder] = useState<SellerOrderDetail>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);

  useEffect(() => {
    fetchShopOrder(userId, shop.id, orderId).then(setOrder, (failure: unknown) => setError(message(failure, "Could not load the order.")));
  }, [userId, shop.id, orderId]);

  async function advance(step: "dispatch" | "deliver") {
    setPending(true);
    setError(undefined);
    try {
      setOrder(await advanceShopOrder(userId, shop.id, orderId, step));
    } catch (failure) {
      setError(message(failure, "Could not update the order."));
      fetchShopOrder(userId, shop.id, orderId).then(setOrder, () => {});
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="buyer-cart">
      <a href={sellerUrl(shop.id)}>← All orders</a>
      {error && <p className="notice" role="alert">{error}</p>}
      {!order ? !error && <p role="status">Loading order…</p> : (
        <section className="cart-group order-detail">
          <h2>Order #{order.order_id}</h2>
          <p className="order-status" role="status"><span className={`badge badge-${order.status}`}>{ORDER_LABELS[order.status]}</span></p>
          <ol className="order-timeline" aria-label="Fulfillment progress">
            <li className="done"><Icon name="check" size={14} /> Paid</li>
            <li className={order.dispatched_at ? "done" : order.status === "cancelled" ? "skipped" : undefined}><Icon name="truck" size={14} /> Dispatched</li>
            <li className={order.delivered_at ? "done" : undefined}><Icon name="box" size={14} /> Delivered</li>
          </ol>
          <dl className="product-facts">
            <div><dt>Buyer</dt><dd>{order.buyer_name}</dd></div>
            <div><dt>Placed</dt><dd>{new Date(order.placed_at).toLocaleString()}</dd></div>
            {order.dispatched_at && <div><dt>Dispatched</dt><dd>{new Date(order.dispatched_at).toLocaleString()}</dd></div>}
            {order.delivered_at && <div><dt>Delivered</dt><dd>{new Date(order.delivered_at).toLocaleString()}</dd></div>}
            {order.cancelled_at && <div><dt>Cancelled</dt><dd>{new Date(order.cancelled_at).toLocaleString()}</dd></div>}
            <div><dt>Total</dt><dd>{formatPrice(order.total_vnd)}</dd></div>
          </dl>
          <ul className="checkout-items">
            {order.items.map((item) => <li key={item.product_id}>
              <strong>{item.purchased_name}</strong>
              <span>{item.quantity} × {formatPrice(item.unit_price_vnd)}</span>
              <span>{formatPrice(item.line_total_vnd)}</span>
            </li>)}
          </ul>
          <div className="order-actions">
            {order.status === "paid" && <button className="checkout-action" type="button" disabled={pending}
              onClick={() => void advance("dispatch")}>Mark as dispatched</button>}
            {order.status === "shipping" && <button className="checkout-action" type="button" disabled={pending}
              onClick={() => void advance("deliver")}>Mark as delivered</button>}
          </div>
        </section>
      )}
    </div>
  );
}

function ShopProducts({ userId, shop }: { userId: string; shop: SellerShop }) {
  const [status, setStatus] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const [page, setPage] = useState<{ items: SellerProduct[]; next_before_product_id: string | null }>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    let active = true;
    setPage(undefined);
    fetchShopProducts(userId, shop.id, status || null, cursor).then((result) => { if (active) setPage(result); },
      (failure: unknown) => { if (active) setError(message(failure, "Could not load listings.")); });
    return () => { active = false; };
  }, [userId, shop.id, status, cursor]);

  return (
    <>
      <div className="order-actions">
        <a className="checkout-action" href={sellerUrl(shop.id, "/products/new")}><Icon name="plus" /> New listing</a>
        <label className="console-filter">Status
          <select value={status} onChange={(event) => { setCursor(null); setStatus(event.currentTarget.value); }}>
            <option value="">All</option><option value="active">Active</option>
            <option value="draft">Draft</option><option value="withdrawn">Withdrawn</option>
          </select>
        </label>
      </div>
      {error && <p className="notice" role="alert">{error}</p>}
      {!page ? <p role="status">Loading listings…</p> : page.items.length === 0 ? <p className="muted">No listings here.</p> : (
        <table className="console-table">
          <thead><tr><th>Listing</th><th>Category</th><th>Price</th><th>Stock</th><th>Status</th></tr></thead>
          <tbody>
            {page.items.map((product) => (
              <tr key={product.id}>
                <td><a href={sellerUrl(shop.id, `/products/${product.id}`)}>{product.name}</a></td>
                <td>{product.category_slug}</td>
                <td>{formatPrice(product.unit_price_vnd)}</td>
                <td>{product.stock_quantity}</td>
                <td><span className={`badge badge-${product.status}`}>{product.status}</span>{product.moderated && <span className="badge badge-cancelled">moderated</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <nav className="pagination" aria-label="Listing pages">
        {cursor && <button className="account-secondary" type="button" onClick={() => setCursor(null)}>Newest</button>}
        {page?.next_before_product_id && (
          <button className="account-secondary" type="button" onClick={() => setCursor(page.next_before_product_id)}>Older listings</button>
        )}
      </nav>
    </>
  );
}

function readForm(form: HTMLFormElement): ProductInput {
  const data = new FormData(form);
  const text = (name: string) => String(data.get(name) ?? "").trim();
  return {
    name: text("name"),
    brand: text("brand") || null,
    description: text("description"),
    category_slug: text("category_slug"),
    unit_price_vnd: text("unit_price_vnd"),
    stock_quantity: Number(text("stock_quantity")),
    image_urls: text("image_urls").split(/\s+/).filter(Boolean),
    status: text("status") === "draft" ? "draft" : "active",
  };
}

function ProductEditor({ userId, shop, productId }: { userId: string; shop: SellerShop; productId: string }) {
  const creating = productId === "new";
  const [product, setProduct] = useState<SellerProduct>();
  const [etag, setEtag] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();
  const [pending, setPending] = useState(false);

  async function load() {
    try {
      const result = await fetchShopProduct(userId, shop.id, productId);
      setProduct(result.data);
      setEtag(result.etag);
    } catch (failure) {
      setError(message(failure, "Could not load the listing."));
    }
  }

  useEffect(() => { if (!creating) void load(); }, [userId, shop.id, productId]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = readForm(event.currentTarget);
    setPending(true);
    setError(undefined);
    setNotice(undefined);
    try {
      if (creating) {
        const created = await createShopProduct(userId, shop.id, input);
        navigate(sellerUrl(shop.id, `/products/${created.data.id}`));
        return;
      }
      if (!product || !etag) return;
      const patch: Partial<ProductInput> = {};
      for (const key of Object.keys(input) as (keyof ProductInput)[]) {
        if (JSON.stringify(input[key]) !== JSON.stringify(product[key])) Object.assign(patch, { [key]: input[key] });
      }
      if (Object.keys(patch).length === 0) { setNotice("Nothing changed."); return; }
      const updated = await updateShopProduct(userId, shop.id, productId, patch, etag);
      setProduct(updated.data);
      setEtag(updated.etag);
      setNotice("Listing saved.");
    } catch (failure) {
      if (failure instanceof AccountRequestError && failure.status === 412) {
        setError("Someone else changed this listing while you were editing. The latest version is loaded below; re-apply your edits.");
        await load();
      } else {
        setError(message(failure, "Could not save the listing."));
      }
    } finally {
      setPending(false);
    }
  }

  async function withdraw() {
    setPending(true);
    try {
      const result = await withdrawShopProduct(userId, shop.id, productId);
      setProduct(result.data);
      setEtag(result.etag);
      setNotice("The listing was withdrawn and no longer appears in the storefront.");
    } catch (failure) {
      setError(message(failure, "Could not withdraw the listing."));
    } finally {
      setPending(false);
    }
  }

  if (!creating && !product) return error ? <p className="notice" role="alert">{error}</p> : <p role="status">Loading listing…</p>;
  const locked = product?.moderated ?? false;
  return (
    <div className="account-card console-form">
      <a href={sellerUrl(shop.id, "/products")}>← All listings</a>
      <h2>{creating ? "New listing" : product!.name}</h2>
      {product && <p className="muted">Status: {product.status} · version {product.version}
        {product.status === "active" && <> · <a href={`/products/${product.id}`}>View in storefront</a></>}</p>}
      {locked && <p className="notice">An admin withdrew this listing after a report. It cannot be edited until moderation is lifted.</p>}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <form key={product?.version ?? "new"} className="account-form" onSubmit={(event) => void save(event)}>
        <label>Name<input name="name" required maxLength={200} defaultValue={product?.name} disabled={locked} /></label>
        <label>Brand<input name="brand" maxLength={100} defaultValue={product?.brand ?? ""} disabled={locked} /></label>
        <label>Category slug<input name="category_slug" required pattern="[a-z0-9]+(-[a-z0-9]+)*"
          defaultValue={product?.category_slug} disabled={locked} /></label>
        <label>Price (VND)<input name="unit_price_vnd" required inputMode="numeric" pattern="[1-9][0-9]{0,18}"
          defaultValue={product?.unit_price_vnd} disabled={locked} /></label>
        <label>Stock<input name="stock_quantity" required type="number" min={0} defaultValue={product?.stock_quantity ?? 1}
          disabled={locked} /></label>
        <label>Image URLs (one per line, up to 8)<textarea name="image_urls" required rows={3}
          defaultValue={product?.image_urls.join("\n")} disabled={locked} /></label>
        <label>Description<textarea name="description" rows={5} maxLength={5000} defaultValue={product?.description}
          disabled={locked} /></label>
        <label>Publish as
          <select name="status" defaultValue={product?.status === "draft" ? "draft" : "active"} disabled={locked}>
            <option value="active">Active (visible to buyers)</option><option value="draft">Draft (hidden)</option>
          </select>
        </label>
        <div className="order-actions">
          <button type="submit" disabled={pending || locked}>{creating ? "Create listing" : "Save changes"}</button>
          {product && product.status !== "withdrawn" && (
            <button className="account-secondary" type="button" disabled={pending} onClick={() => void withdraw()}>Withdraw listing</button>
          )}
        </div>
      </form>
    </div>
  );
}
