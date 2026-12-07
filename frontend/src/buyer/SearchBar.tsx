import type { FormEvent } from "react";
import { searchUrl, type SearchFilters } from "../api/search";

export function SearchBar({ query, filters }: { query: string; filters: SearchFilters }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem("q");
    if (!(input instanceof HTMLInputElement)) return;
    const value = input.value.trim();
    if (Array.from(value).length > 200) {
      input.setCustomValidity("Enter up to 200 characters.");
      input.reportValidity();
      return;
    }
    if (value) window.location.assign(searchUrl(value, filters));
  }

  return (
    <form className="search-bar" role="search" onSubmit={submit}>
      <input
        type="search"
        name="q"
        aria-label="Search products"
        placeholder="Search products"
        defaultValue={query}
        onInput={(event) => event.currentTarget.setCustomValidity("")}
      />
      <button type="submit">Search</button>
    </form>
  );
}
