import type { NextConfig } from "next";

const api = process.env.API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  agentRules: false,
  turbopack: {
    rules: { "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" } },
  },
  // Next cuts a request it passes on at 10 MB. The backend takes 10 files of 20 MB.
  experimental: { proxyClientMaxBodySize: "210mb" },
  rewrites: async () => [{ source: "/api/:path*", destination: `${api}/:path*` }],
};

export default nextConfig;
