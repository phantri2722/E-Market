export type NavigationOptions = { replace?: boolean };

export function navigate(to: string, { replace = false }: NavigationOptions = {}) {
  const destination = new URL(to, window.location.href);
  if (destination.origin !== window.location.origin) {
    if (replace) window.location.replace(destination.href);
    else window.location.assign(destination.href);
    return;
  }

  const relativeUrl = `${destination.pathname}${destination.search}${destination.hash}`;
  if (relativeUrl === `${window.location.pathname}${window.location.search}${window.location.hash}`) return;
  if (replace) window.history.replaceState(null, "", relativeUrl);
  else window.history.pushState(null, "", relativeUrl);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function handleInternalLink(event: MouseEvent) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const target = event.target;
  if (!(target instanceof Element)) return;
  const anchor = target.closest("a[href]");
  if (!(anchor instanceof HTMLAnchorElement) || anchor.target || anchor.hasAttribute("download")) return;

  const destination = new URL(anchor.href, window.location.href);
  if (destination.origin !== window.location.origin || destination.pathname.startsWith("/api/")) return;
  if (destination.pathname === window.location.pathname && destination.search === window.location.search && destination.hash) return;

  event.preventDefault();
  navigate(destination.href);
}
