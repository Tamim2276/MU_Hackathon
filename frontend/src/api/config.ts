/** Read on every call so tests (and a rebuilt app) can switch modes. */
export function apiBase(): string {
  return process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8080";
}

/** NEXT_PUBLIC_API_MOCK=1 → answer from src/mocks (section 6.5) instead of the API. */
export function isMockMode(): boolean {
  return process.env.NEXT_PUBLIC_API_MOCK === "1";
}
