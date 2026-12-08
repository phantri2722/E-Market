import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { getBuyerProfile, type BuyerProfile } from "./api/accounts";
import { searchFilters } from "./api/search";
import { BuyerAccount, type AccountState } from "./buyer/BuyerAccount";
import { BuyerCart } from "./buyer/BuyerCart";
import { BuyerCheckout } from "./buyer/BuyerCheckout";
import { BuyerOrders } from "./buyer/BuyerOrders";
import { PopularPage } from "./buyer/PopularPage";
import { ProductDetail } from "./buyer/ProductDetail";
import { RecommendedPage } from "./buyer/RecommendedPage";
import { SearchBar } from "./buyer/SearchBar";
import { SearchResults } from "./buyer/SearchResults";
import { Storefront } from "./buyer/Storefront";
import { AssistantPage } from "./buyer/AssistantPage";
import { AdminConsole, type AdminPage } from "./admin/AdminConsole";
import { SellerCenter, type SellerView } from "./seller/SellerCenter";
import { Icon, type IconName } from "./icons";
import "./storefront.css";

const root = document.getElementById("root");

if (!root) {
  throw new Error("The application root is missing.");
}

const path = window.location.pathname;
const product = path.match(/^\/products\/([1-9][0-9]{0,18})\/?$/);
const receipt = path.match(/^\/checkout\/([1-9][0-9]{0,18})\/?$/);
const order = path.match(/^\/orders\/([1-9][0-9]{0,18})\/?$/);
const params = new URLSearchParams(window.location.search);
const offset = Number(params.get("offset") ?? 0);
const query = params.get("q")?.trim() ?? "";
const filters = searchFilters(params);
const pageOffset = Number.isSafeInteger(offset) && offset >= 0 ? offset : 0;

const sellerOrder = path.match(/^\/seller\/orders\/([1-9][0-9]{0,18})\/?$/);
const sellerProduct = path.match(/^\/seller\/products\/([1-9][0-9]{0,18}|new)\/?$/);
const sellerView: SellerView | undefined = path === "/seller" || path === "/seller/" ? { page: "orders" }
  : sellerOrder ? { page: "orders", orderId: sellerOrder[1] }
    : path === "/seller/products" || path === "/seller/products/" ? { page: "products" }
      : sellerProduct ? { page: "products", productId: sellerProduct[1] } : undefined;
const adminMatch = path.match(/^\/admin(?:\/(categories|users|shops|reports))?\/?$/);
const adminPage: AdminPage | undefined = adminMatch ? (adminMatch[1] as AdminPage | undefined) ?? "status" : undefined;

const homeFor = (buyer: BuyerProfile) => buyer.role === "seller" ? "/seller" : buyer.role === "admin" ? "/admin" : "/account";

const accountPage = path === "/register" || path === "/sign-in" || path === "/account" ? path : undefined;

function App() {
  const [account, setAccount] = useState<AccountState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    void getBuyerProfile().then(
      (buyer) => {
        if (active) setAccount(buyer ? { status: "signed_in", buyer } : { status: "guest" });
      },
      () => { if (active) setAccount({ status: "error" }); },
    );
    return () => { active = false; };
  }, [attempt]);

  function showAccount(buyer: BuyerProfile) {
    setAccount({ status: "signed_in", buyer });
    if (path === "/register" || path === "/sign-in") window.location.replace(homeFor(buyer));
  }

  return (
    <>
      <header className="site-header">
        <div className="shell header-row">
          <a className="site-name" href="/catalog" aria-label="E-Market home">
            <span className="logo-mark"><Icon name="logo" size={20} /></span>
            <span>E<span className="logo-accent">-</span>Market</span>
          </a>
          <SearchBar query={query} filters={filters} buyerId={account.status === "signed_in" ? account.buyer.id : undefined} />
          <nav className="account-nav" aria-label="Main">
            <NavLink href="/popular" icon="flame" label="Popular" />
            <NavLink href="/assistant" icon="sparkle" label="Assistant" />
            {account.status === "signed_in" && account.buyer.role === "seller" ? (
              <><NavLink href="/seller" icon="store" label="Seller center" /><NavLink href="/account" icon="user" label={firstName(account.buyer.full_name)} /></>
            ) : account.status === "signed_in" && account.buyer.role === "admin" ? (
              <><NavLink href="/admin" icon="shield" label="Admin" /><NavLink href="/account" icon="user" label={firstName(account.buyer.full_name)} /></>
            ) : account.status === "signed_in" ? (
              <><NavLink href="/recommended" icon="heart" label="For you" /><NavLink href="/orders" icon="receipt" label="Orders" />
                <NavLink href="/cart" icon="cart" label="Cart" /><NavLink href="/account" icon="user" label={firstName(account.buyer.full_name)} /></>
            ) : <><NavLink href="/cart" icon="cart" label="Cart" />
              {account.status !== "loading" && <a className="nav-cta" href="/sign-in">Sign in</a>}</>}
          </nav>
        </div>
      </header>
      <main className="shell storefront">
        {accountPage ? (
          <BuyerAccount page={accountPage} account={account} onBuyer={showAccount}
            onLogout={() => { setAccount({ status: "guest" }); window.location.replace("/sign-in"); }}
            retry={() => { setAccount({ status: "loading" }); setAttempt((value) => value + 1); }} />
        ) : product ? <ProductDetail id={product[1]} account={account} /> : path === "/cart" || path === "/cart/" ? (
          <BuyerCart account={account} />
        ) : receipt || path === "/checkout" || path === "/checkout/" ? (
          <BuyerCheckout account={account} checkoutId={receipt?.[1]} />
        ) : order || path === "/orders" || path === "/orders/" ? (
          <BuyerOrders account={account} orderId={order?.[1]} beforeOrderId={params.get("before_order_id")} />
        ) : sellerView ? (
          <SellerCenter account={account} view={sellerView} shopParam={params.get("shop")} />
        ) : adminPage ? (
          <AdminConsole account={account} page={adminPage} />
        ) : path === "/assistant" || path === "/assistant/" ? (
          <AssistantPage />
        ) : path === "/search" ? (
          <SearchResults query={query} filters={filters} offset={pageOffset} />
        ) : path === "/popular" || path === "/popular/" ? (
          <PopularPage cursor={params.get("cursor")} />
        ) : path === "/recommended" || path === "/recommended/" ? (
          <RecommendedPage account={account} offset={pageOffset} maxPrice={params.get("max_price_vnd") ?? ""} />
        ) : path === "/" || path === "/catalog" ? (
          <Storefront category={params.get("category")} offset={pageOffset} />
        ) : (
          <>
            <h1>Page not found</h1>
            <a href="/catalog">All products</a>
          </>
        )}
      </main>
      <footer className="site-footer">
        <div className="shell footer-grid">
          <div>
            <a className="site-name" href="/catalog"><span className="logo-mark"><Icon name="logo" size={20} /></span><span>E-Market</span></a>
            <p>A multi-shop marketplace with hybrid search, personal recommendations, and a shopping assistant.</p>
          </div>
          <div><h2>Shop</h2><a href="/catalog">All products</a><a href="/popular">Popular</a><a href="/assistant">Shopping assistant</a></div>
          <div><h2>Account</h2><a href="/orders">My orders</a><a href="/cart">Cart</a><a href="/account">My account</a></div>
          <div><h2>Business</h2><a href="/seller">Seller center</a><a href="/admin">Admin console</a><a href="/api/v1/health">API status</a></div>
        </div>
        <div className="shell footer-bottom">© 2026 E-Market · Group 9 · INT3505E_2. Payments are simulated.</div>
      </footer>
    </>
  );
}

function firstName(name: string) {
  return name.trim().split(/\s+/)[0] || "Account";
}

function NavLink({ href, icon, label }: { href: string; icon: IconName; label: string }) {
  const current = path === href || path.startsWith(`${href}/`);
  return (
    <a href={href} className="nav-link" aria-current={current ? "page" : undefined}>
      <Icon name={icon} /><span>{label}</span>
    </a>
  );
}

createRoot(root).render(<App />);
