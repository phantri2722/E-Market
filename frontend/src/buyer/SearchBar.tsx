import { StorefrontSymbol } from "../icons";
import { useEffect, useId, useState, type FormEvent, type KeyboardEvent } from "react";
import type { Product } from "../api/catalog";
import { fetchPopularProducts } from "../api/popular";
import { captureSearchSubmission, fetchSearchHint, fetchSearchPreviews, searchUrl, type SearchFilters } from "../api/search";
import { catalogUrl } from "./catalogDisplay";
import { navigate } from "../navigation";

type Suggestions = Awaited<ReturnType<typeof fetchSearchPreviews>>;
type PreviewResult = { query: string; category: string | undefined; suggestions: Suggestions };
const TRENDING_LIMIT = 6;

export function SearchBar({ query, filters, buyerId }: { query: string; filters: SearchFilters; buyerId?: string }) {
  const listId = useId();
  const [input, setInput] = useState(query);
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<PreviewResult>();
  const [trendingProducts, setTrendingProducts] = useState<Product[]>([]);
  const [hint, setHint] = useState<{ buyerId: string; category: string | null }>();
  const [active, setActive] = useState(-1);
  const trimmed = input.trim();
  const category = filters.category;
  const empty = input === "";
  const showTrending = open && empty;
  const hintCategory = empty && hint?.buyerId === buyerId ? hint?.category : null;

  useEffect(() => {
    setInput(query);
    setOpen(false);
    setPreview(undefined);
    setActive(-1);
  }, [query]);

  useEffect(() => {
    if (!empty || buyerId === undefined) return;
    let active = true;
    void fetchSearchHint(buyerId).then(
      ({ category }) => { if (active) setHint({ buyerId, category }); },
      () => { if (active) setHint(undefined); },
    );
    return () => { active = false; };
  }, [buyerId, empty]);

  useEffect(() => {
    if (!showTrending) return;
    const controller = new AbortController();
    fetchPopularProducts(null, controller.signal, TRENDING_LIMIT).then(
      ({ items }) => { if (!controller.signal.aborted) setTrendingProducts(items); },
      () => { if (!controller.signal.aborted) setTrendingProducts([]); },
    );
    return () => controller.abort();
  }, [showTrending]);

  useEffect(() => {
    if (!open || !trimmed || Array.from(trimmed).length > 200) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      fetchSearchPreviews(trimmed, category, controller.signal).then(
        (suggestions) => {
          if (!controller.signal.aborted) setPreview({ query: trimmed, category, suggestions });
        },
        () => { if (!controller.signal.aborted) setPreview(undefined); },
      );
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [open, trimmed, category]);

  const suggestions = preview?.query === trimmed && preview.category === category ? preview.suggestions : undefined;
  const productGroup = showTrending ? "Trending" : "Products";
  const products = (showTrending ? trendingProducts : suggestions?.products ?? []).map((product) => ({
    href: `/products/${product.id}`, label: product.name,
  }));
  const categories = suggestions?.categories.map((match) => ({
    href: catalogUrl(match.slug), label: match.name,
  })) ?? [];
  const options = [...products, ...categories];
  const expanded = open && options.length > 0;
  const selected = expanded ? options[active] : undefined;

  function closePreviews() {
    setOpen(false);
    setPreview(undefined);
    setTrendingProducts([]);
    setActive(-1);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!trimmed) return;
    if (Array.from(trimmed).length > 200) {
      const field = event.currentTarget.elements.namedItem("q");
      if (field instanceof HTMLInputElement) {
        field.setCustomValidity("Enter up to 200 characters.");
        field.reportValidity();
      }
      return;
    }
    void captureSearchSubmission(trimmed, buyerId).catch(() => {});
    navigate(searchUrl(trimmed, filters));
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Escape" && open) {
      event.preventDefault();
      closePreviews();
    } else if (event.key === "Enter" && selected) {
      event.preventDefault();
      navigate(selected.href);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (!expanded) {
        setOpen(true);
        return;
      }
      event.preventDefault();
      const next = event.key === "ArrowDown"
        ? (active + 1) % options.length
        : active <= 0 ? options.length - 1 : active - 1;
      setActive(next);
      document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: "nearest" });
    }
  }

  function renderOptions(items: typeof options, start: number) {
    return items.map(({ href, label }, index) => (
      <a
        key={href}
        id={`${listId}-${start + index}`}
        href={href}
        role="option"
        aria-selected={active === start + index}
        tabIndex={-1}
        onMouseDown={(event) => event.preventDefault()}
      >
        {label}
      </a>
    ));
  }

  return (
    <form
      className="search-bar"
      role="search"
      onSubmit={submit}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) closePreviews();
      }}
    >
      <StorefrontSymbol name="search" size={20} className="search-leading" />
      <input
        type="search"
        name="q"
        role="combobox"
        aria-label="Search products"
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={selected ? `${listId}-${active}` : undefined}
        placeholder={hintCategory ? `Search for ${hintCategory}` : "Search products"}
        autoComplete="off"
        value={input}
        onFocus={() => setOpen(true)}
        onClick={() => { if (!input) setOpen(true); }}
        onChange={(event) => {
          event.currentTarget.setCustomValidity("");
          const value = event.currentTarget.value;
          setInput(value);
          setOpen(true);
          if (input === "" && value !== "") {
            setHint(undefined);
            setTrendingProducts([]);
            setActive(-1);
          }
          if (value.trim() !== trimmed) {
            setPreview(undefined);
            setActive(-1);
          }
        }}
        onKeyDown={handleKey}
      />
      <button type="submit">Search</button>
      <div id={listId} className="search-previews" role="listbox" aria-label="Search suggestions" hidden={!expanded}>
        {products.length > 0 && (
          <div role="group" aria-label={productGroup}>
            <span aria-hidden="true">{productGroup}</span>
            {renderOptions(products, 0)}
          </div>
        )}
        {categories.length > 0 && (
          <div role="group" aria-label="Categories">
            <span aria-hidden="true">Categories</span>
            {renderOptions(categories, products.length)}
          </div>
        )}
      </div>
    </form>
  );
}
