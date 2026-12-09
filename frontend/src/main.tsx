import { Fragment, useEffect, useLayoutEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { getBuyerProfile, type BuyerProfile } from "./api/accounts";
import { searchFilters } from "./api/search";
import { AdminConsole, type AdminPage } from "./admin/AdminConsole";
import { BuyerAccount, type AccountState } from "./buyer/BuyerAccount";
import { BuyerCart } from "./buyer/BuyerCart";
import { BuyerCheckout } from "./buyer/BuyerCheckout";
import { BuyerOrders } from "./buyer/BuyerOrders";
import { PopularPage } from "./buyer/PopularPage";
import { ProductDetail } from "./buyer/ProductDetail";
import { RecommendedPage } from "./buyer/RecommendedPage";
import { SearchResults } from "./buyer/SearchResults";
import { Storefront } from "./buyer/Storefront";
import { AssistantPage } from "./buyer/AssistantPage";
import { SellerCenter, type SellerView } from "./seller/SellerCenter";
import { SiteFooter, SiteHeader } from "./SiteChrome";
import { handleInternalLink, navigate } from "./navigation";
import "./storefront.css";
import "./homepage.css";

const root = document.getElementById("root");

if (!root) {
  throw new Error("The application root is missing.");
}

const homeFor = (buyer: BuyerProfile) => buyer.role === "seller" ? "/seller" : buyer.role === "admin" ? "/admin" : "/account";

function App({ root }: { root: HTMLElement }) {
  const [location, setLocation] = useState(() => `${window.location.pathname}${window.location.search}${window.location.hash}`);
  const [account, setAccount] = useState<AccountState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const updateLocation = () => setLocation(`${window.location.pathname}${window.location.search}${window.location.hash}`);
    root.addEventListener("click", handleInternalLink);
    window.addEventListener("popstate", updateLocation);
    return () => {
      root.removeEventListener("click", handleInternalLink);
      window.removeEventListener("popstate", updateLocation);
    };
  }, [root]);

  useLayoutEffect(() => {
    if (!window.location.hash) window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  }, [location]);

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

  const url = new URL(location, window.location.origin);
  const path = url.pathname;
  const params = new URLSearchParams(url.search);
  const product = path.match(/^\/products\/([1-9][0-9]{0,18})\/?$/);
  const receipt = path.match(/^\/checkout\/([1-9][0-9]{0,18})\/?$/);
  const order = path.match(/^\/orders\/([1-9][0-9]{0,18})\/?$/);
  const requestedOffset = Number(params.get("offset") ?? 0);
  const pageOffset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 ? requestedOffset : 0;
  const query = params.get("q")?.trim() ?? "";
  const filters = searchFilters(params);
  const catalogPage = path === "/" || path === "/catalog";
  const sellerOrder = path.match(/^\/seller\/orders\/([1-9][0-9]{0,18})\/?$/);
  const sellerProduct = path.match(/^\/seller\/products\/([1-9][0-9]{0,18}|new)\/?$/);
  const sellerView: SellerView | undefined = path === "/seller" || path === "/seller/" ? { page: "orders" }
    : sellerOrder ? { page: "orders", orderId: sellerOrder[1] }
      : path === "/seller/products" || path === "/seller/products/" ? { page: "products" }
        : sellerProduct ? { page: "products", productId: sellerProduct[1] } : undefined;
  const adminMatch = path.match(/^\/admin(?:\/(categories|users|shops|reports))?\/?$/);
  const adminPage: AdminPage | undefined = adminMatch ? (adminMatch[1] as AdminPage | undefined) ?? "status" : undefined;
  const accountPage = path === "/register" || path === "/sign-in" || path === "/account" ? path : undefined;

  function showAccount(buyer: BuyerProfile) {
    setAccount({ status: "signed_in", buyer });
    if (path === "/register" || path === "/sign-in") navigate(homeFor(buyer), { replace: true });
  }

  return (
    <>
      <SiteHeader path={path} account={account} query={query} filters={filters} />
      <main className={`shell storefront${catalogPage ? " storefront--home" : ""}`}>
        <Fragment key={location}>
        {accountPage ? (
          <BuyerAccount page={accountPage} account={account} onBuyer={showAccount}
            onLogout={() => { setAccount({ status: "guest" }); navigate("/sign-in", { replace: true }); }}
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
          <AssistantPage account={account} />
        ) : path === "/search" ? (
          <SearchResults query={query} filters={filters} offset={pageOffset} account={account} />
        ) : path === "/popular" || path === "/popular/" ? (
          <PopularPage cursor={params.get("cursor")} account={account} />
        ) : path === "/recommended" || path === "/recommended/" ? (
          <RecommendedPage account={account} offset={pageOffset} maxPrice={params.get("max_price_vnd") ?? ""} />
        ) : catalogPage ? (
          <Storefront category={params.get("category")} offset={pageOffset} account={account} />
        ) : (
          <>
            <h1>Page not found</h1>
            <a href="/catalog">All products</a>
          </>
        )}
        </Fragment>
      </main>
      <SiteFooter />
    </>
  );
}

createRoot(root).render(<App root={root} />);
