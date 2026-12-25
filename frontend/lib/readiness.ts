// Share probes across components. Retry only GET, never replay an upload or ask.
let pending: Promise<void> | undefined;
let lastReady = 0;
let waking = false;
let unavailable = false;
export const startupFailed = () => unavailable;
const listeners = new Set<() => void>();
export function subscribeWake(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
// A background recheck must not hide an already usable workspace.
export const isWaking = () => waking && !lastReady;
function display(value: boolean) {
  waking = value;
  listeners.forEach((listener) => listener());
}
async function probe(base: string) {
  const end = Date.now() + 60000;
  const timer = setTimeout(() => display(true), 1500);
  try {
    while (Date.now() < end) {
      const response = await fetch(base + "/health/ready", {
        cache: "no-store",
        redirect: "error",
        signal: AbortSignal.timeout(
          Math.max(1, Math.min(8000, end - Date.now())),
        ),
      }).catch(() => null);
      if (
        response?.ok &&
        (await response.json().catch(() => null))?.status === "ok"
      ) {
        unavailable = false;
        lastReady = Date.now();
        return;
      }
      display(true);
      await new Promise((resolve) =>
        setTimeout(resolve, Math.min(2000, end - Date.now())),
      );
    }
    if (!lastReady) unavailable = true;
    throw Error(
      "The backend did not respond within a minute. Check your connection and retry.",
    );
  } finally {
    clearTimeout(timer);
    display(false);
    pending = undefined;
  }
}
export function ready(base: string) {
  if (Date.now() - lastReady < 600000) return;
  return (pending ??= probe(base));
}
