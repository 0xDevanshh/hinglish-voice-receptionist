import type { NextConfig } from "next";

const backendUrl = process.env.BACKEND_URL || "http://localhost:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // Stop `next dev` from generating AGENTS.md. Project rules live in CLAUDE.md.
  agentRules: false,
  experimental: {
    agentUpgrade: false,
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // The browser only talks to this website, so the login cookie belongs to it, even when
  // the backend runs on another domain.
  rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/:path*` }];
  },
  // The old address of the staff login. Next.js keeps the query.
  redirects() {
    return [{ source: "/staff/login", destination: "/staff", permanent: false }];
  },
  headers() {
    return [
      {
        source: "/:path*",
        headers: [
          // Other websites must not show these pages in a frame.
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
