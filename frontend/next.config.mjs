import { fileURLToPath } from "node:url";
const api = process.env.NEXT_PUBLIC_API_URL;
const localPreview = process.env.NODE_ENV === "development" && api === "/api";
if (
  process.env.NEXT_PUBLIC_MOCK === "1" &&
  api &&
  !["localhost", "127.0.0.1", "[::1]"].includes(new URL(api).hostname)
) {
  throw new Error(
    "Mock mode cannot be paired with a non-local API. Set NEXT_PUBLIC_MOCK=0.",
  );
}
export default {
  async rewrites() {
    return localPreview
      ? [{ source: "/api/:path*", destination: "http://127.0.0.1:8000/:path*" }]
      : [];
  },
  async headers() {
    const origin = localPreview
      ? "'self'"
      : new URL(api || "http://127.0.0.1:8000").origin;
    const issuer = process.env.NEXT_PUBLIC_OIDC_ISSUER;
    const dev = process.env.NODE_ENV === "development";
    const policy = [
      "default-src 'self'",
      "base-uri 'self'",
      "object-src 'none'",
      "frame-ancestors 'none'",
      "form-action 'self'",
      "img-src 'self' blob: data:",
      "worker-src 'self' blob:",
      "style-src 'self' 'unsafe-inline'",
      "script-src 'self' 'unsafe-inline'" + (dev ? " 'unsafe-eval'" : ""),
      "connect-src 'self' " +
        origin +
        (issuer ? " " + new URL(issuer).origin : "") +
        (dev ? " ws: wss:" : ""),
    ].join("; ");
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "Content-Security-Policy", value: policy },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
    ];
  },
  devIndicators: false,
  outputFileTracingRoot: fileURLToPath(new URL("..", import.meta.url)),
  outputFileTracingIncludes: {
    "/benchmark": [
      "../evaluation/p7b/*.json",
      "../evaluation/cells/*.json",
      "../docs/apple_benchmark.json",
    ],
  },
  turbopack: { root: fileURLToPath(new URL("..", import.meta.url)) },
};
