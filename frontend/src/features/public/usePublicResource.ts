import { useEffect, useState } from "react";
import { API_URL } from "../../lib/api";

type Entry = { controller: AbortController; subscribers: number; result: Promise<unknown> };
const inFlight = new Map<string, Entry>();

class PublicRequestError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(status === 404 ? "This page is no longer available." : "We couldn’t load this information. Please try again.");
    this.status = status;
  }
}

function startRequest(path: string) {
  const existing = inFlight.get(path);
  if (existing) return existing;
  const controller = new AbortController();
  const result = fetch(API_URL + "/public/" + path, {
    signal: controller.signal,
    credentials: "omit",
    cache: "no-store",
  }).then(response => {
    if (!response.ok) throw new PublicRequestError(response.status);
    return response.json();
  }).finally(() => {
    if (inFlight.get(path)?.controller === controller) inFlight.delete(path);
  });
  const entry = { controller, subscribers: 0, result };
  inFlight.set(path, entry);
  return entry;
}

type Result<T> = { path: string; data?: T; error?: string; missing?: boolean };
const directoryCache = new Map<string, { data: unknown; expires: number }>();

export function usePublicResource<T>(path: string, reusePublicDirectory = false) {
  const [result, setResult] = useState<Result<T> | undefined>(() => {
    const cached = reusePublicDirectory ? directoryCache.get(path) : undefined;
    return cached && cached.expires > Date.now() ? { path, data: cached.data as T } : undefined;
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const cached = reusePublicDirectory ? directoryCache.get(path) : undefined;
    if (cached && cached.expires > Date.now()) return;
    const entry = startRequest(path);
    let active = true;
    entry.subscribers += 1;
    void entry.result.then(data => {
      if (active) {
        if (reusePublicDirectory) directoryCache.set(path, { data, expires: Date.now() + 60_000 });
        setResult({ path, data: data as T });
      }
    }).catch(error => {
      if (active) setResult({
        path,
        error: error instanceof PublicRequestError ? error.message : "Connection interrupted. Please try again.",
        missing: error instanceof PublicRequestError && error.status === 404,
      });
    });
    return () => {
      active = false;
      entry.subscribers -= 1;
      // A same-tick remount can reuse this public request.
      queueMicrotask(() => {
        if (entry.subscribers === 0 && inFlight.get(path) === entry) {
          inFlight.delete(path);
          entry.controller.abort();
        }
      });
    };
  }, [path, attempt, reusePublicDirectory]);

  return {
    ...(result?.path === path ? result : {}),
    loading: result?.path !== path,
    retry: () => {
      if (reusePublicDirectory) directoryCache.delete(path);
      setResult(undefined);
      setAttempt(previous => previous + 1);
    },
  };
}
