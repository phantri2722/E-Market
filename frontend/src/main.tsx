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
    if (path === "/register" || path === "/sign-in") window.location.replace("/account");
  }

  return (
    <>
      <header className="site-header">
        <div className="shell">
          <a className="site-name" href="/catalog">E-Market</a>
          <SearchBar query={query} filters={filters} buyerId={account.status === "signed_in" ? account.buyer.id : undefined} />
          <nav className="account-nav" aria-label="Buyer">
            <a href="/popular">Popular</a>
            <a href="/cart">Cart</a>
            {account.status === "signed_in"
              ? <><a href="/recommended">Recommended</a><a href="/orders">My orders</a><a href="/account">My account</a></>
              : account.status !== "loading" && <a href="/sign-in">Sign in</a>}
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
    </>
  );
}

createRoot(root).render(<App />);
