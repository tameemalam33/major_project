let current: string | null = null;

export function setSessionSnapshot(token: string | null) {
  current = token;
}

export function sessionSnapshot() {
  return current;
}

export async function requireAccessToken() {
  if (!current) throw new Error("Your session has expired. Please sign in again.");
  return current;
}
