import { fileURLToPath } from "node:url";
const api = process.env.NEXT_PUBLIC_API_URL;
const fallbackApi = process.env.NEXT_PUBLIC_FALLBACK_API_URL?.trim() || "";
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
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
function safeOrigin(value) {
  if (!value) return null;
  try {
    const parsed = new URL(value);
    if (parsed.username || parsed.password || parsed.search || parsed.hash) {
      return null;
    }
    const isLocal = LOCAL_HOSTS.has(parsed.hostname);
    if (parsed.protocol !== "https:" && !(parsed.protocol === "http:" && isLocal)) {
      return null;
    }
    return parsed.origin;
  } catch {
    return null;
  }
}
export default {
  async rewrites() {
    return localPreview
      ? [{ source: "/api/:path*", destination: "http://127.0.0.1:8000/:path*" }]
      : [];
  },
  async headers() {
    const primaryOrigin = localPreview
      ? "'self'"
      : new URL(api || "http://127.0.0.1:8000").origin;
    const fallbackOrigin = localPreview ? null : safeOrigin(fallbackApi);
    const connectOrigins = [...new Set([primaryOrigin, fallbackOrigin].filter(Boolean))].join(" ");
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
        connectOrigins +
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
      "../evaluation/finqa-test/summary.json",
      "../evaluation/phase22c/results_config_A.json",
      "../evaluation/phase22c/results_config_A_p22l_final.json",
      "../evaluation/phase22e_sanity/results_deterministic.json",
      "../evaluation/phase22g/results_deterministic.json",
      "../evaluation/phase22g/results_deterministic_p22l_final.json",
      "../evaluation/phase22g/results_adversarial_p22l_final.json",
      "../evaluation/phase22j/results_fresh_phase22l_post_tuning.json",
      "../evaluation/phase22k/results_final_phase22k.json",
      "../evaluation/phase22k/results_final_post_tuning_phase22l.json",
      "../evaluation/phase22l/results_final_phase22h.json",
      "../evaluation/phase22l/results_final_phase22l.json",
      "../docs/apple_benchmark.json",
    ],
  },
  turbopack: { root: fileURLToPath(new URL("..", import.meta.url)) },
};
