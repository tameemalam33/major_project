import { requireAccessToken, sessionSnapshot } from "./session";

const rawBaseUrl = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";
export const API_BASE_URL = rawBaseUrl.replace(/\/+$/, "");
export const API_URL = API_BASE_URL + "/api";

/** Authenticated requests stay on Mediqo's API origin and bypass the browser cache. */
export async function apiFetch(endpoint: string, options: RequestInit = {}) {
  if (!endpoint.startsWith("/") || endpoint.startsWith("//")) throw new Error("Invalid API endpoint.");
  const token = await requireAccessToken();
  if (sessionSnapshot() !== token) throw new Error("Your session changed. Please try again.");
  options.signal?.throwIfAborted();
  const headers = new Headers(options.headers);
  headers.set("Authorization", "Bearer " + token);
  if (typeof options.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  return fetch(API_URL + endpoint, { ...options, headers, cache: "no-store" });
}
