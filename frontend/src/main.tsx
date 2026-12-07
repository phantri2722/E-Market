import { createRoot } from "react-dom/client";
import { searchFilters } from "./api/search";
import { ProductDetail } from "./buyer/ProductDetail";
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
const params = new URLSearchParams(window.location.search);
const offset = Number(params.get("offset") ?? 0);
const query = params.get("q")?.trim() ?? "";
const filters = searchFilters(params);
const pageOffset = Number.isSafeInteger(offset) && offset >= 0 ? offset : 0;

createRoot(root).render(
  <>
    <header className="site-header">
      <div className="shell">
        <a className="site-name" href="/catalog">E-Market</a>
        <SearchBar query={query} filters={filters} />
      </div>
    </header>
    <main className="shell storefront">
      {product ? <ProductDetail id={product[1]} /> : path === "/search" ? (
        <SearchResults query={query} filters={filters} offset={pageOffset} />
      ) : path === "/" || path === "/catalog" ? (
        <Storefront
          category={params.get("category")}
          offset={pageOffset}
        />
      ) : (
        <>
          <h1>Page not found</h1>
          <a href="/catalog">All products</a>
        </>
      )}
    </main>
  </>,
);
