import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "./api";
import { sessionSnapshot } from "./session";

export function responseError(body: { error?: unknown; fields?: unknown } | null, fallback: string) {
  const detail = body?.fields;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const message = Object.values(detail).flat().find(value => typeof value === "string");
    if (typeof message === "string") return message;
  }
  return typeof body?.error === "string" ? body.error : fallback;
}

export class ProtectedRequestError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function protectedRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = sessionSnapshot();
  const response = await apiFetch(path, options);
  const body = await response.json().catch(() => null);
  options.signal?.throwIfAborted();
  if (!token || token !== sessionSnapshot()) throw new Error("Your session changed. Sign in again.");
  if (!response.ok || body === null) {
    throw new ProtectedRequestError(responseError(body, "The service did not respond. Please try again."), response.status);
  }
  return body as T;
}

export function useProtectedResource<T>(path: string) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ path: string; revision: number; data?: T; error?: string }>();
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void protectedRequest<T>(path, { signal }).then(data => {
      if (!signal.aborted) setResult({ path, revision, data });
    }).catch(error => {
      if (!signal.aborted) setResult({
        path, revision, error: error instanceof Error ? error.message : "Please try again.",
      });
    });
    return () => controller.abort();
  }, [path, revision]);
  const current = result?.path === path && result.revision === revision ? result : undefined;
  return { data: current?.data, error: current?.error, loading: !current, reload: () => setRevision(value => value + 1) };
}

export function useActionSignal() {
  const controller = useRef<AbortController>(null);
  useEffect(() => {
    const current = new AbortController();
    controller.current = current;
    return () => current.abort();
  }, []);
  return useCallback(() => controller.current?.signal, []);
}
