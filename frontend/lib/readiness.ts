// Share probes across components. Retry only safe GET, never replay a mutation.

export interface FailoverOptions {
  primaryTimeoutMs?: number;
  fallbackTimeoutMs?: number;
  fallbackStartDelayMs?: number;
  singleBackendTimeoutMs?: number;
  probeRequestTimeoutMs?: number;
  retryDelayMs?: number;
  readyCacheMs?: number;
  recoveryCooldownMs?: number;
  wakeBannerDelayMs?: number;
  fetchImpl?: typeof fetch;
  now?: () => number;
}

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function normalizeBaseUrl(raw: string | undefined): string | undefined {
  const trimmed = raw?.trim();
  if (!trimmed) return undefined;
  try {
    const parsed = new URL(trimmed);
    if (parsed.username || parsed.password || parsed.search || parsed.hash) {
      return undefined;
    }
    const isLocal = LOCAL_HOSTS.has(parsed.hostname);
    if (parsed.protocol !== "https:" && !(parsed.protocol === "http:" && isLocal)) {
      return undefined;
    }
    return trimmed.replace(/\/$/, "");
  } catch {
    return undefined;
  }
}

export function parseFallbackUrl(
  raw: string | undefined,
  primary: string,
): string | undefined {
  const normalized = normalizeBaseUrl(raw);
  if (!normalized || normalized === primary.replace(/\/$/, "")) {
    return undefined;
  }
  return normalized;
}

export function isQualifyingOutageStatus(status: number): boolean {
  return status === 502 || status === 503 || status === 504;
}

export function createFailoverController(options: FailoverOptions = {}) {
  const primaryTimeoutMs = options.primaryTimeoutMs ?? 20000;
  const fallbackTimeoutMs = options.fallbackTimeoutMs ?? 25000;
  const fallbackStartDelayMs = options.fallbackStartDelayMs ?? 5000;
  const singleBackendTimeoutMs = options.singleBackendTimeoutMs ?? 60000;
  const probeRequestTimeoutMs = options.probeRequestTimeoutMs ?? 8000;
  const retryDelayMs = options.retryDelayMs ?? 2000;
  const readyCacheMs = options.readyCacheMs ?? 600000;
  const recoveryCooldownMs = options.recoveryCooldownMs ?? 120000;
  const wakeBannerDelayMs = options.wakeBannerDelayMs ?? 1500;
  const fetchFn = () => options.fetchImpl ?? globalThis.fetch;
  const now = options.now ?? (() => Date.now());

  let pending: Promise<string> | undefined;
  let lastReady = 0;
  let active: string | undefined;
  let activeIsFallback = false;
  let lastFailoverAt = 0;
  let recoveryInFlight = false;
  let waking = false;
  let unavailable = false;
  const listeners = new Set<() => void>();

  function emit() {
    listeners.forEach((listener) => listener());
  }

  function display(value: boolean) {
    if (waking === value) return;
    waking = value;
    emit();
  }

  function sleep(ms: number) {
    return new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)));
  }

  function throwIfAborted(signal?: AbortSignal) {
    if (signal?.aborted) {
      throw signal.reason instanceof Error
        ? signal.reason
        : new DOMException("The operation was aborted.", "AbortError");
    }
  }

  async function waitWithAbort<T>(
    promise: Promise<T>,
    signal?: AbortSignal,
  ): Promise<T> {
    if (!signal) return promise;
    throwIfAborted(signal);
    return new Promise<T>((resolve, reject) => {
      const onAbort = () => {
        reject(
          signal.reason instanceof Error
            ? signal.reason
            : new DOMException("The operation was aborted.", "AbortError"),
        );
      };
      signal.addEventListener("abort", onAbort, { once: true });
      promise.then(
        (value) => {
          signal.removeEventListener("abort", onAbort);
          resolve(value);
        },
        (err) => {
          signal.removeEventListener("abort", onAbort);
          reject(err);
        },
      );
    });
  }

  async function probeOnce(base: string, timeoutMs: number): Promise<boolean> {
    const response = await fetchFn()(base + "/health/ready", {
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(Math.max(1, timeoutMs)),
    }).catch(() => null);
    if (!response?.ok) return false;
    const body = await response.json().catch(() => null);
    return body?.status === "ok";
  }

  async function waitForReady(
    base: string,
    maxWaitMs: number,
    shouldStop?: () => boolean,
  ): Promise<boolean> {
    const end = now() + maxWaitMs;
    while (now() < end && !shouldStop?.()) {
      const remaining = end - now();
      if (
        await probeOnce(base, Math.min(probeRequestTimeoutMs, remaining))
      ) {
        return true;
      }
      if (shouldStop?.() || now() >= end) return false;
      display(true);
      await sleep(Math.min(retryDelayMs, end - now()));
    }
    return false;
  }

  function schedulePrimaryRecovery(primary: string) {
    if (
      !activeIsFallback ||
      recoveryInFlight ||
      now() - lastFailoverAt < recoveryCooldownMs
    ) {
      return;
    }
    recoveryInFlight = true;
    void probeOnce(primary, probeRequestTimeoutMs)
      .then((ok) => {
        // Only return to primary if still on fallback and cooldown elapsed.
        if (ok && activeIsFallback) {
          active = primary;
          activeIsFallback = false;
          lastReady = now();
          emit();
        }
      })
      .finally(() => {
        recoveryInFlight = false;
      });
  }

  function selectActive(base: string, isFallback: boolean) {
    active = base;
    activeIsFallback = isFallback;
    lastReady = now();
    unavailable = false;
    if (isFallback) lastFailoverAt = lastReady;
    emit();
  }

  async function resolveWithFailover(
    primary: string,
    fallback: string | undefined,
    exclude?: string,
  ): Promise<string> {
    const timer = setTimeout(() => display(true), wakeBannerDelayMs);
    try {
      // Single-backend mode preserves the exact original 60s wait behavior.
      if (!fallback) {
        const ok = await waitForReady(primary, singleBackendTimeoutMs);
        if (ok) {
          selectActive(primary, false);
          return primary;
        }
        if (!lastReady) unavailable = true;
        throw Error(
          "The backend did not respond within a minute. Check your connection and retry.",
        );
      }

      // If caller explicitly excluded primary after a live GET failure, probe fallback first.
      if (exclude === primary) {
        const fbOk = await waitForReady(fallback, fallbackTimeoutMs);
        if (fbOk) {
          selectActive(fallback, true);
          return fallback;
        }
        const priOk = await waitForReady(primary, probeRequestTimeoutMs);
        if (priOk) {
          selectActive(primary, false);
          return primary;
        }
        unavailable = true;
        throw Error(
          "Both primary and backup backends are unavailable. Check your connection and retry.",
        );
      }

      // If caller explicitly excluded fallback, try primary recovery immediately.
      if (exclude === fallback) {
        const priOk = await waitForReady(primary, primaryTimeoutMs);
        if (priOk) {
          selectActive(primary, false);
          return primary;
        }
        unavailable = true;
        throw Error(
          "Both primary and backup backends are unavailable. Check your connection and retry.",
        );
      }

      // Normal path: prefer primary, probe fallback concurrently after delay or first failure.
      let settled = false;
      let fallbackPromise: Promise<boolean> | undefined;
      let delayTimer: ReturnType<typeof setTimeout> | undefined;

      const startFallback = () => {
        if (!fallbackPromise && !settled) {
          fallbackPromise = waitForReady(
            fallback,
            fallbackTimeoutMs,
            () => settled,
          );
        }
      };

      const primaryAttempt = (async () => {
        const end = now() + primaryTimeoutMs;
        while (now() < end && !settled) {
          const ok = await probeOnce(
            primary,
            Math.min(probeRequestTimeoutMs, end - now()),
          );
          if (ok) return true;
          startFallback();
          if (now() >= end || settled) return false;
          display(true);
          await sleep(Math.min(retryDelayMs, end - now()));
        }
        return false;
      })();

      delayTimer = setTimeout(startFallback, fallbackStartDelayMs);

      try {
        const primaryOk = await primaryAttempt;
        if (primaryOk) {
          settled = true;
          selectActive(primary, false);
          return primary;
        }
        startFallback();
        const fallbackOk = await (fallbackPromise as Promise<boolean>);
        if (fallbackOk) {
          settled = true;
          selectActive(fallback, true);
          return fallback;
        }
      } finally {
        settled = true;
        clearTimeout(delayTimer);
      }

      unavailable = true;
      throw Error(
        "Both primary and backup backends are unavailable. Check your connection and retry.",
      );
    } finally {
      clearTimeout(timer);
      display(false);
      pending = undefined;
    }
  }

  return {
    startupFailed: () => unavailable,
    // A background recheck must not hide an already usable workspace.
    isWaking: () => waking && !lastReady,
    activeBase: () => active,
    isFailoverActive: () => activeIsFallback,
    subscribeWake(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    invalidate(failedBase?: string) {
      if (!failedBase || failedBase === active) {
        lastReady = 0;
      }
    },
    ready(
      primaryRaw: string,
      fallbackRaw?: string,
      signal?: AbortSignal,
      exclude?: string,
    ): Promise<string> {
      const primary = primaryRaw.replace(/\/$/, "");
      const fallback = parseFallbackUrl(fallbackRaw, primary);
      if (
        !exclude &&
        active &&
        (active === primary || (fallback && active === fallback)) &&
        now() - lastReady < readyCacheMs
      ) {
        if (activeIsFallback && fallback) {
          schedulePrimaryRecovery(primary);
        }
        return Promise.resolve(active);
      }
      if (!pending) {
        pending = resolveWithFailover(primary, fallback, exclude);
      }
      return waitWithAbort(pending, signal);
    },
  };
}

const defaultController = createFailoverController();

export const startupFailed = () => defaultController.startupFailed();
export const isWaking = () => defaultController.isWaking();
export const isFailoverActive = () => defaultController.isFailoverActive();
export const activeBase = () => defaultController.activeBase();
export const subscribeWake = (listener: () => void) =>
  defaultController.subscribeWake(listener);
export const invalidateBackend = (base?: string) =>
  defaultController.invalidate(base);
export function ready(
  primary: string,
  fallback?: string,
  signal?: AbortSignal,
  exclude?: string,
): Promise<string> {
  return defaultController.ready(primary, fallback, signal, exclude);
}
