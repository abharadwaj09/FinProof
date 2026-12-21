import { fileURLToPath } from "node:url";
const api = process.env.NEXT_PUBLIC_API_URL;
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
  devIndicators: false,
  turbopack: { root: fileURLToPath(new URL("..", import.meta.url)) },
};
