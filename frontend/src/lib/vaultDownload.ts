import { API_URL } from "./api";
import { sessionSnapshot } from "./session";

export async function downloadVaultDocument(path: string, token: string, signal?: AbortSignal) {
  if (token !== sessionSnapshot()) throw new Error("Your session changed. Sign in again.");
  const response = await fetch(API_URL + path, {
    signal,
    headers: { Authorization: "Bearer " + token },
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.error || "Could not download the document.");
  }
  const disposition = response.headers.get("Content-Disposition") || "";
  const encoded = /filename\*=utf-8''([^;]+)/i.exec(disposition)?.[1];
  const plain = /filename="([^"]+)"/i.exec(disposition)?.[1];
  let filename = plain || "medical-document";
  if (encoded) {
    try {
      filename = decodeURIComponent(encoded);
    } catch {
      // Retain the fallback for an invalid filename header.
    }
  }
  const blob = await response.blob();
  signal?.throwIfAborted();
  if (token !== sessionSnapshot()) throw new Error("Your session changed. Sign in again.");
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename.replace(/[\\/\x00-\x1f\x7f]/g, "_");
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
