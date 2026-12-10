import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { AccountRequestError } from "../api/accounts";
import {
  addMember, createCategory, createShop, createStaff, fetchCategories, fetchMembers, fetchProductReports,
  fetchReviewReports, fetchShops, fetchSystemStatus, fetchUsers, liftModeration, removeMember,
  resolveProductReport, resolveReviewReport, updateCategory,
  type AdminCategory, type AdminShop, type AdminUser, type ProductReport, type ReviewReport, type ShopMembership,
  type SystemStatus,
} from "../api/admin";
import type { AccountState } from "../buyer/BuyerAccount";
import { formatPrice } from "../buyer/catalogDisplay";
import { Icon, type IconName } from "../icons";

export type AdminPage = "status" | "categories" | "users" | "shops" | "reports";

const PAGES: [AdminPage, string, IconName][] = [
  ["status", "System status", "chart"], ["categories", "Categories", "grid"], ["users", "Users", "users"],
  ["shops", "Shops", "store"], ["reports", "Reports", "flag"],
];

function failureText(failure: unknown, fallback: string) {
  return failure instanceof AccountRequestError ? failure.message : fallback;
}

/** Loads data for a panel and exposes a reload function after mutations. */
function useLoader<T>(load: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let active = true;
    load().then((result) => { if (active) { setData(result); setError(undefined); } },
      (failure: unknown) => { if (active) setError(failureText(failure, "Could not load the data.")); });
    return () => { active = false; };
  }, [...deps, version]); // eslint-disable-line react-hooks/exhaustive-deps
  return { data, error, reload: () => setVersion((value) => value + 1) };
}

function useAction() {
  const [feedback, setFeedback] = useState<{ text: string; error: boolean }>();
  const [pending, setPending] = useState(false);
  async function run(action: () => Promise<unknown>, success: string, after?: () => void) {
    setPending(true);
    setFeedback(undefined);
    try {
      await action();
      setFeedback({ text: success, error: false });
      after?.();
      return true;
    } catch (failure) {
      setFeedback({ text: failureText(failure, "The action failed."), error: true });
      return false;
    } finally {
      setPending(false);
    }
  }
  const banner: ReactNode = feedback && <p className={feedback.error ? "notice" : undefined}
    role={feedback.error ? "alert" : "status"}>{feedback.text}</p>;
  return { run, pending, banner };
}

export function AdminConsole({ account, page }: { account: AccountState; page: AdminPage }) {
  if (account.status === "loading") return <p role="status">Loading your session…</p>;
  if (account.status !== "signed_in") return <p>Please <a href="/sign-in">sign in</a> with an admin account.</p>;
  if (account.buyer.role !== "admin") return <p className="notice">The admin console is only for admin accounts.</p>;
  const userId = account.buyer.id;
  return (
    <section className="console">
      <header className="console-header"><div className="console-title"><span className="page-title-icon"><Icon name="shield" size={22} /></span>
        <div><p className="eyebrow">Marketplace operations</p><h1>Admin console</h1></div></div></header>
      <nav className="console-tabs" aria-label="Admin console">
        {PAGES.map(([key, label, icon]) => (
          <a key={key} href={key === "status" ? "/admin" : `/admin/${key}`} aria-current={page === key ? "page" : undefined}><Icon name={icon} /> {label}</a>
        ))}
      </nav>
      {page === "status" ? <StatusPanel userId={userId} />
        : page === "categories" ? <CategoriesPanel userId={userId} />
          : page === "users" ? <UsersPanel userId={userId} />
            : page === "shops" ? <ShopsPanel userId={userId} />
              : <ReportsPanel userId={userId} />}
    </section>
  );
}

function StatusPanel({ userId }: { userId: string }) {
  const { data, error, reload } = useLoader<SystemStatus>(() => fetchSystemStatus(userId), [userId]);
  if (error) return <p className="notice" role="alert">{error}</p>;
  if (!data) return <p role="status">Loading status…</p>;
  const age = data.outbox.oldest_pending_age_seconds;
  return (
    <>
      <div className="stat-tiles">
        <div className="tile-good"><Icon name="check" /><span>Database</span><strong>{data.database.toUpperCase()}</strong></div>
        <div className={data.outbox.pending > 0 ? "tile-warn" : "tile-good"}><Icon name="send" /><span>Outbox pending</span><strong>{data.outbox.pending}</strong></div>
        <div><Icon name="bolt" /><span>Oldest pending</span><strong>{age === null ? "–" : `${Math.round(age)} s`}</strong></div>
        <div className={data.outbox.retried_pending > 0 ? "tile-warn" : undefined}><Icon name="chart" /><span>Retried events</span><strong>{data.outbox.retried_pending}</strong></div>
        <div className={data.open_review_reports > 0 ? "tile-alert" : undefined}><Icon name="star" /><span>Open review reports</span><strong><a href="/admin/reports">{data.open_review_reports}</a></strong></div>
        <div className={data.open_product_reports > 0 ? "tile-alert" : undefined}><Icon name="flag" /><span>Open listing reports</span><strong><a href="/admin/reports">{data.open_product_reports}</a></strong></div>
        {data.dependencies.map((dependency) => (
          <div key={dependency.name} className={dependency.status === "ok" ? "tile-good" : dependency.status === "down" ? "tile-alert" : "tile-warn"}
            title={dependency.detail}><Icon name={dependency.status === "ok" ? "check" : "bolt"} /><span>{dependency.name}</span>
            <strong>{dependency.status.toUpperCase()}</strong></div>
        ))}
        {data.circuits.map((circuit) => (
          <div key={circuit.name} className={circuit.state === "closed" ? "tile-good" : "tile-alert"}
            title={`${circuit.rejected_calls} calls rejected, opened ${circuit.opened_count} times`}>
            <Icon name="shield" /><span>Circuit {circuit.name}</span><strong>{circuit.state.replace("_", "-")}</strong></div>
        ))}
      </div>
      <h2>Alerts</h2>
      {data.alerts.length === 0 ? <p className="notice-success" role="status">No alerts. Every check passed.</p> : (
        <ul className="alert-list">
          {data.alerts.map((alert) => (
            <li key={`${alert.code}-${alert.message}`} className={`alert-${alert.severity}`}>
              <span className="badge">{alert.severity}</span> <code>{alert.code}</code> {alert.message}</li>
          ))}
        </ul>
      )}
      {data.queues.length > 0 && <>
        <h2>Event queues</h2>
        <table className="console-table">
          <thead><tr><th>Queue</th><th>Messages</th><th>Kind</th></tr></thead>
          <tbody>
            {data.queues.map((queue) => (
              <tr key={queue.name} className={queue.dead_letter && queue.messages > 0 ? "row-alert" : undefined}>
                <td><code>{queue.name}</code></td><td>{queue.messages}</td><td>{queue.dead_letter ? "dead letter" : "work"}</td></tr>
            ))}
          </tbody>
        </table>
      </>}
      <h2>Route metrics (this API process)</h2>
      <button className="account-secondary" type="button" onClick={reload}>Refresh</button>
      <table className="console-table">
        <thead><tr><th>Route</th><th>Requests</th><th>4xx</th><th>5xx</th><th>Mean ms</th><th>p95 ≤ ms</th></tr></thead>
        <tbody>
          {data.routes.map((route) => (
            <tr key={route.route}><td><code>{route.route}</code></td><td>{route.requests}</td><td>{route.client_errors}</td>
              <td>{route.server_errors}</td><td>{route.mean_ms?.toFixed(1) ?? "–"}</td><td>{route.p95_upper_bound_ms ?? "–"}</td></tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function CategoriesPanel({ userId }: { userId: string }) {
  const { data, error, reload } = useLoader(() => fetchCategories(userId), [userId]);
  const { run, pending, banner } = useAction();
  const [editing, setEditing] = useState<string>();
  if (error) return <p className="notice" role="alert">{error}</p>;
  if (!data) return <p role="status">Loading categories…</p>;
  const categories = data.items;
  const byId = new Map(categories.map((category) => [category.id, category]));
  const depth = (category: AdminCategory): number => category.parent_id ? 1 + depth(byId.get(category.parent_id)!) : 0;
  const pathOf = (category: AdminCategory): string =>
    category.parent_id ? `${pathOf(byId.get(category.parent_id)!)} › ${category.name}` : category.name;
  const ordered = [...categories].sort((a, b) => pathOf(a).localeCompare(pathOf(b)));
  const parentOptions = ordered.map((category) => <option key={category.id} value={category.id}>{pathOf(category)}</option>);

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    void run(() => createCategory(userId, {
      name: String(values.get("name")), slug: String(values.get("slug")), parent_id: String(values.get("parent_id")) || null,
    }), "Category created.", () => { form.reset(); reload(); });
  }

  function save(event: FormEvent<HTMLFormElement>, category: AdminCategory) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const name = String(values.get("name")).trim();
    const parent = String(values.get("parent_id")) || null;
    const patch: { name?: string; parent_id?: string | null } = {};
    if (name !== category.name) patch.name = name;
    if (parent !== category.parent_id) patch.parent_id = parent;
    if (Object.keys(patch).length === 0) { setEditing(undefined); return; }
    void run(() => updateCategory(userId, category.id, patch), "Category updated.", () => { setEditing(undefined); reload(); });
  }

  return (
    <>
      {banner}
      <form className="inline-form" onSubmit={create}>
        <label>Name<input name="name" required maxLength={100} /></label>
        <label>Slug<input name="slug" required pattern="[a-z0-9]+(-[a-z0-9]+)*" maxLength={100} /></label>
        <label>Parent<select name="parent_id" defaultValue=""><option value="">(top level)</option>{parentOptions}</select></label>
        <button type="submit" disabled={pending}>Add category</button>
      </form>
      <table className="console-table">
        <thead><tr><th>Category</th><th>Slug</th><th>Listings</th><th /></tr></thead>
        <tbody>
          {ordered.map((category) => (
            <tr key={category.id}>
              {editing === category.id ? (
                <td colSpan={4}>
                  <form className="inline-form" onSubmit={(event) => save(event, category)}>
                    <label>Name<input name="name" required maxLength={100} defaultValue={category.name} /></label>
                    <label>Parent<select name="parent_id" defaultValue={category.parent_id ?? ""}>
                      <option value="">(top level)</option>{parentOptions}</select></label>
                    <button type="submit" disabled={pending}>Save</button>
                    <button className="account-secondary" type="button" onClick={() => setEditing(undefined)}>Cancel</button>
                  </form>
                </td>
              ) : (
                <>
                  <td style={{ paddingLeft: `${0.5 + depth(category) * 1.2}rem` }}>{category.name}</td>
                  <td><code>{category.slug}</code></td>
                  <td>{category.product_count}</td>
                  <td><button className="link-button" type="button" onClick={() => setEditing(category.id)}>Rename / move</button></td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function UsersPanel({ userId }: { userId: string }) {
  const [role, setRole] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const { data, error, reload } = useLoader(() => fetchUsers(userId, role || null, cursor), [userId, role, cursor]);
  const { run, pending, banner } = useAction();

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    void run(() => createStaff(userId, {
      email: String(values.get("email")), full_name: String(values.get("full_name")),
      role: values.get("role") === "admin" ? "admin" : "seller", password: String(values.get("password")),
    }), "Staff account created. Share the initial password through a separate channel.", () => { form.reset(); reload(); });
  }

  return (
    <>
      {banner}
      <form className="inline-form" onSubmit={create} autoComplete="off">
        <label>Email<input name="email" type="email" required /></label>
        <label>Full name<input name="full_name" required maxLength={100} /></label>
        <label>Role<select name="role"><option value="seller">Seller</option><option value="admin">Admin</option></select></label>
        <label>Initial password<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
        <button type="submit" disabled={pending}>Create staff account</button>
      </form>
      <label className="console-filter">Role
        <select value={role} onChange={(event) => { setCursor(null); setRole(event.currentTarget.value); }}>
          <option value="">All</option><option value="buyer">Buyers</option><option value="seller">Sellers</option><option value="admin">Admins</option>
        </select>
      </label>
      {error && <p className="notice" role="alert">{error}</p>}
      {!data ? <p role="status">Loading users…</p> : (
        <table className="console-table">
          <thead><tr><th>ID</th><th>Name</th><th>Email</th><th>Role</th></tr></thead>
          <tbody>{data.items.map((user: AdminUser) => (
            <tr key={user.id}><td>{user.id}</td><td>{user.full_name}</td><td>{user.email}</td><td><span className={`badge badge-role-${user.role}`}>{user.role}</span></td></tr>
          ))}</tbody>
        </table>
      )}
      <nav className="pagination" aria-label="User pages">
        {cursor && <button className="account-secondary" type="button" onClick={() => setCursor(null)}>Newest</button>}
        {data?.next_before_user_id && <button className="account-secondary" type="button"
          onClick={() => setCursor(data.next_before_user_id)}>Older users</button>}
      </nav>
    </>
  );
}

function ShopsPanel({ userId }: { userId: string }) {
  const { data, error, reload } = useLoader(() => fetchShops(userId), [userId]);
  const { run, pending, banner } = useAction();
  const [selected, setSelected] = useState<AdminShop>();

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    void run(() => createShop(userId, {
      slug: String(values.get("slug")), name: String(values.get("name")), province_code: String(values.get("province_code")),
    }), "Shop created.", () => { form.reset(); reload(); });
  }

  if (error) return <p className="notice" role="alert">{error}</p>;
  if (!data) return <p role="status">Loading shops…</p>;
  return (
    <>
      {banner}
      <form className="inline-form" onSubmit={create}>
        <label>Name<input name="name" required maxLength={100} /></label>
        <label>Slug<input name="slug" required pattern="[a-z0-9]+(-[a-z0-9]+)*" maxLength={100} /></label>
        <label>Province code<input name="province_code" required pattern="[A-Z0-9\-]+" maxLength={16} placeholder="VN-HN" /></label>
        <button type="submit" disabled={pending}>Add shop</button>
      </form>
      <table className="console-table">
        <thead><tr><th>Shop</th><th>Slug</th><th>Province</th><th>Members</th><th>Listings</th><th /></tr></thead>
        <tbody>{data.items.map((shop) => (
          <tr key={shop.id}><td>{shop.name}</td><td><code>{shop.slug}</code></td><td>{shop.province_code}</td>
            <td>{shop.member_count}</td><td>{shop.product_count}</td>
            <td><button className="link-button" type="button" onClick={() => setSelected(shop)}>Members</button></td></tr>
        ))}</tbody>
      </table>
      {selected && <Members key={selected.id} userId={userId} shop={selected} onChange={reload} />}
    </>
  );
}

function Members({ userId, shop, onChange }: { userId: string; shop: AdminShop; onChange: () => void }) {
  const { data, error, reload } = useLoader(() => fetchMembers(userId, shop.id), [userId, shop.id]);
  const { run, pending, banner } = useAction();
  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const memberId = String(new FormData(form).get("user_id")).trim();
    void run(() => addMember(userId, shop.id, memberId), "Seller added to the shop.", () => { form.reset(); reload(); onChange(); });
  }
  return (
    <section className="cart-group">
      <h2>Members of {shop.name}</h2>
      {banner}
      {error && <p className="notice" role="alert">{error}</p>}
      <ul className="review-list">
        {data?.items.map((member: ShopMembership) => (
          <li key={member.user_id}>{member.full_name} · {member.email} (#{member.user_id}){" "}
            <button className="link-button" type="button" disabled={pending} onClick={() => void run(
              () => removeMember(userId, shop.id, member.user_id), "Member removed.", () => { reload(); onChange(); })}>Remove</button>
          </li>
        ))}
      </ul>
      <form className="inline-form" onSubmit={add}>
        <label>Seller user ID<input name="user_id" required inputMode="numeric" pattern="[1-9][0-9]{0,18}" /></label>
        <button type="submit" disabled={pending}>Add member</button>
      </form>
    </section>
  );
}

function ReportsPanel({ userId }: { userId: string }) {
  const [status, setStatus] = useState("open");
  const reviews = useLoader(() => fetchReviewReports(userId, status), [userId, status]);
  const products = useLoader(() => fetchProductReports(userId, status === "removed" ? "withdrawn" : status), [userId, status]);
  const { run, pending, banner } = useAction();
  const reload = () => { reviews.reload(); products.reload(); };

  return (
    <>
      {banner}
      <label className="console-filter">Status
        <select value={status} onChange={(event) => setStatus(event.currentTarget.value)}>
          <option value="open">Open</option><option value="retained">Retained</option><option value="removed">Removed / withdrawn</option>
        </select>
      </label>
      <h2>Review reports</h2>
      {reviews.error && <p className="notice" role="alert">{reviews.error}</p>}
      {reviews.data?.items.length === 0 && <p className="muted">No review reports.</p>}
      <ul className="review-list">
        {reviews.data?.items.map((report: ReviewReport) => (
          <li key={report.id}>
            <p><strong>{report.reason}</strong> on a {report.review.rating}★ review of{" "}
              <a href={`/products/${report.review.product_id}`}>{report.review.product_name}</a>
              <span className="muted"> · {new Date(report.created_at).toLocaleString()}</span></p>
            <blockquote>{report.review.body || <em>(no text)</em>}</blockquote>
            {report.details && <p className="muted">Reporter: {report.details}</p>}
            {report.status === "open" ? (
              <div className="order-actions">
                <button className="account-secondary" type="button" disabled={pending}
                  onClick={() => void run(() => resolveReviewReport(userId, report.id, "retain"), "Review kept.", reload)}>Keep review</button>
                <button className="checkout-action" type="button" disabled={pending}
                  onClick={() => void run(() => resolveReviewReport(userId, report.id, "remove"), "Review removed.", reload)}>Remove review</button>
              </div>
            ) : <p><span className={`badge badge-${report.status}`}>{report.status}</span></p>}
          </li>
        ))}
      </ul>
      <h2>Listing reports</h2>
      {products.error && <p className="notice" role="alert">{products.error}</p>}
      {products.data?.items.length === 0 && <p className="muted">No listing reports.</p>}
      <ul className="review-list">
        {products.data?.items.map((report: ProductReport) => (
          <li key={report.id}>
            <p><strong>{report.reason}</strong>: <a href={`/products/${report.product.id}`}>{report.product.name}</a>
              {" "}({report.product.shop_name}, {formatPrice(report.product.unit_price_vnd)}, {report.product.status})</p>
            {report.details && <p className="muted">Reporter: {report.details}</p>}
            {report.status === "open" ? (
              <div className="order-actions">
                <button className="account-secondary" type="button" disabled={pending}
                  onClick={() => void run(() => resolveProductReport(userId, report.id, "retain"), "Listing kept.", reload)}>Keep listing</button>
                <button className="checkout-action" type="button" disabled={pending}
                  onClick={() => void run(() => resolveProductReport(userId, report.id, "withdraw"), "Listing withdrawn.", reload)}>Withdraw listing</button>
              </div>
            ) : (
              <div className="order-actions"><span className={`badge badge-${report.status}`}>{report.status}</span>
                {report.status === "withdrawn" && <button className="link-button" type="button" disabled={pending}
                  onClick={() => void run(() => liftModeration(userId, report.product.id),
                    "Moderation lifted; the seller can republish the listing.", reload)}>Lift moderation</button>}
              </div>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
