import type { NextConfig } from "next";

/**
 * The browser calls the API on the same origin under /api (no CORS needed). In Docker, nginx routes /api
 * to the API instances; with `npm run dev`/`start` this rewrite forwards /api to API_PROXY_TARGET
 * (default: nginx on :8080; use http://localhost:8000 for `make api`).
 */
const API_PROXY_TARGET =
  process.env.API_PROXY_TARGET || "http://localhost:8080";

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${API_PROXY_TARGET}/:path*` },
    ];
  },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
