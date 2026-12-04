/**
 * Read on every call so tests (and a rebuilt app) can switch modes. Default "/api": same origin as the UI,
 * forwarded by nginx (Docker) or the Next.js rewrite (dev), so the browser never needs CORS.
 */
export function apiBase(): string {
  return process.env.NEXT_PUBLIC_API_BASE || "/api";
}

/** NEXT_PUBLIC_API_MOCK=1 → answer from src/mocks (section 6.5) instead of the API. */
export function isMockMode(): boolean {
  return process.env.NEXT_PUBLIC_API_MOCK === "1";
}
