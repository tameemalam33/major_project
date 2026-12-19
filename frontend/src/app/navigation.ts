import { useSyncExternalStore, type MouseEvent } from "react";
import { readRoute } from "./routes";

const navigationEvent = "mediqo:navigate";
const currentPath = () => window.location.pathname + window.location.search + window.location.hash;

function subscribe(notify: () => void) {
  window.addEventListener("popstate", notify);
  window.addEventListener("hashchange", notify);
  window.addEventListener(navigationEvent, notify);
  return () => {
    window.removeEventListener("popstate", notify);
    window.removeEventListener("hashchange", notify);
    window.removeEventListener(navigationEvent, notify);
  };
}

export function useRoute() {
  return readRoute(useLocation());
}

export function useLocation() {
  return useSyncExternalStore(subscribe, currentPath);
}

export function navigate(path: string, replace = false) {
  if (path === currentPath()) {
    if (path.includes("#")) document.getElementById(path.split("#")[1])?.scrollIntoView();
    return;
  }
  if (replace) window.history.replaceState(null, "", path);
  else window.history.pushState(null, "", path);
  window.dispatchEvent(new Event(navigationEvent));
  if (!path.includes("#")) window.scrollTo({ top: 0, behavior: "instant" });
}

export function followLink(event: MouseEvent<HTMLAnchorElement>, onNavigate?: () => void) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey ||
      event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  onNavigate?.();
  navigate(event.currentTarget.pathname + event.currentTarget.search + event.currentTarget.hash);
}
