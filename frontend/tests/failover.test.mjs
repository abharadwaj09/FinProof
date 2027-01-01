import assert from "node:assert/strict";
import test from "node:test";
import {
  createFailoverController,
  isQualifyingOutageStatus,
  parseFallbackUrl,
} from "../lib/readiness.ts";

const PRIMARY = "https://primary.example";
const FALLBACK = "https://fallback.example";

function okReady() {
  return new Response(JSON.stringify({ status: "ok" }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function failStatus(status) {
  return new Response(JSON.stringify({ status: "error" }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

test("parseFallbackUrl rejects invalid, insecure remote, credentialed, query, fragment, and duplicate URLs", () => {
  assert.equal(parseFallbackUrl(undefined, PRIMARY), undefined);
  assert.equal(parseFallbackUrl("", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("not-a-url", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("ftp://fallback.example", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("http://fallback.example", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("https://user:pass@fallback.example", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("https://fallback.example?token=1", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("https://fallback.example#frag", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("http://127.0.0.1:8001/", PRIMARY), "http://127.0.0.1:8001");
  assert.equal(parseFallbackUrl("http://localhost:8001", PRIMARY), "http://localhost:8001");
  assert.equal(parseFallbackUrl(PRIMARY + "/", PRIMARY), undefined);
  assert.equal(parseFallbackUrl("https://fallback.example/", PRIMARY), FALLBACK);
});

test("isQualifyingOutageStatus distinguishes 502/503/504 from 401/403/429/400", () => {
  for (const s of [502, 503, 504]) {
    assert.equal(isQualifyingOutageStatus(s), true, `expected ${s} to qualify`);
  }
  for (const s of [200, 400, 401, 403, 404, 422, 429]) {
    assert.equal(isQualifyingOutageStatus(s), false, `expected ${s} not to qualify`);
  }
});

test("1. Render healthy uses primary without touching fallback", async () => {
  const calls = [];
  const ctrl = createFailoverController({
    fetchImpl: async (url) => {
      calls.push(String(url));
      return okReady();
    },
  });
  const chosen = await ctrl.ready(PRIMARY, FALLBACK);
  assert.equal(chosen, PRIMARY);
  assert.equal(ctrl.isFailoverActive(), false);
  assert.deepEqual(calls, [`${PRIMARY}/health/ready`]);
});

test("2. Primary cold-starting recovers on primary", async () => {
  let primaryHits = 0;
  const ctrl = createFailoverController({
    primaryTimeoutMs: 500,
    fallbackTimeoutMs: 500,
    fallbackStartDelayMs: 400,
    retryDelayMs: 10,
    fetchImpl: async (url) => {
      if (String(url).startsWith(PRIMARY)) {
        primaryHits += 1;
        return primaryHits >= 2 ? okReady() : failStatus(503);
      }
      return failStatus(503);
    },
  });
  const chosen = await ctrl.ready(PRIMARY, FALLBACK);
  assert.equal(chosen, PRIMARY);
  assert.equal(ctrl.isFailoverActive(), false);
  assert.ok(primaryHits >= 2);
});

test("3. Primary unavailable switches automatically to ready fallback", async () => {
  const ctrl = createFailoverController({
    primaryTimeoutMs: 120,
    fallbackTimeoutMs: 300,
    fallbackStartDelayMs: 20,
    retryDelayMs: 10,
    fetchImpl: async (url) => {
      if (String(url).startsWith(PRIMARY)) throw new TypeError("network down");
      if (String(url).startsWith(FALLBACK)) return okReady();
      return failStatus(404);
    },
  });
  const chosen = await ctrl.ready(PRIMARY, FALLBACK);
  assert.equal(chosen, FALLBACK);
  assert.equal(ctrl.isFailoverActive(), true);
});

test("4. Fallback unavailable leaves primary functional", async () => {
  const ctrl = createFailoverController({
    primaryTimeoutMs: 200,
    fallbackTimeoutMs: 200,
    retryDelayMs: 10,
    fetchImpl: async (url) => {
      if (String(url).startsWith(PRIMARY)) return okReady();
      throw new TypeError("azure down");
    },
  });
  const chosen = await ctrl.ready(PRIMARY, FALLBACK);
  assert.equal(chosen, PRIMARY);
  assert.equal(ctrl.isFailoverActive(), false);
});

test("5. Both backends unavailable throws clear actionable error", async () => {
  const ctrl = createFailoverController({
    primaryTimeoutMs: 80,
    fallbackTimeoutMs: 80,
    fallbackStartDelayMs: 10,
    retryDelayMs: 10,
    fetchImpl: async () => {
      throw new TypeError("offline");
    },
  });
  await assert.rejects(
    () => ctrl.ready(PRIMARY, FALLBACK),
    /Both primary and backup backends are unavailable/,
  );
  assert.equal(ctrl.startupFailed(), true);
});

test("6. Controlled recovery returns to primary only after cooldown", async () => {
  let clock = 1000;
  let primaryHealthy = false;
  const ctrl = createFailoverController({
    primaryTimeoutMs: 60,
    fallbackTimeoutMs: 150,
    fallbackStartDelayMs: 10,
    retryDelayMs: 5,
    recoveryCooldownMs: 5000,
    readyCacheMs: 60000,
    now: () => clock,
    fetchImpl: async (url) => {
      clock += 20;
      if (String(url).startsWith(PRIMARY)) {
        return primaryHealthy ? okReady() : failStatus(503);
      }
      return okReady();
    },
  });
  assert.equal(await ctrl.ready(PRIMARY, FALLBACK), FALLBACK);
  assert.equal(ctrl.isFailoverActive(), true);

  // Before cooldown expires: stays on fallback even if primary is back.
  primaryHealthy = true;
  clock += 1000;
  assert.equal(await ctrl.ready(PRIMARY, FALLBACK), FALLBACK);
  assert.equal(ctrl.isFailoverActive(), true);

  // After cooldown expires: triggers background recovery without failing active call.
  clock += 6000;
  assert.equal(await ctrl.ready(PRIMARY, FALLBACK), FALLBACK);
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(ctrl.isFailoverActive(), false);
  assert.equal(await ctrl.ready(PRIMARY, FALLBACK), PRIMARY);
});

test("7. No fallback configured preserves single-backend mode", async () => {
  const ctrl = createFailoverController({
    singleBackendTimeoutMs: 60,
    retryDelayMs: 10,
    fetchImpl: async () => failStatus(503),
  });
  await assert.rejects(
    () => ctrl.ready(PRIMARY),
    /did not respond within a minute/,
  );
});

test("8. Simultaneous requests share one in-flight probe promise", async () => {
  let probeCount = 0;
  const ctrl = createFailoverController({
    fetchImpl: async () => {
      probeCount += 1;
      await new Promise((r) => setTimeout(r, 30));
      return okReady();
    },
  });
  const results = await Promise.all([
    ctrl.ready(PRIMARY, FALLBACK),
    ctrl.ready(PRIMARY, FALLBACK),
    ctrl.ready(PRIMARY, FALLBACK),
  ]);
  assert.deepEqual(results, [PRIMARY, PRIMARY, PRIMARY]);
  assert.equal(probeCount, 1);
});

test("9. Invalidated stale cache re-probes and fails over with exclude", async () => {
  const ctrl = createFailoverController({
    primaryTimeoutMs: 80,
    fallbackTimeoutMs: 200,
    retryDelayMs: 10,
    fetchImpl: async (url) => {
      if (String(url).startsWith(PRIMARY)) return failStatus(503);
      return okReady();
    },
  });
  // First seed healthy primary with separate mock? Test invalidate + exclude directly.
  const chosen = await ctrl.ready(PRIMARY, FALLBACK, undefined, PRIMARY);
  assert.equal(chosen, FALLBACK);
  ctrl.invalidate(FALLBACK);
  assert.equal(await ctrl.ready(PRIMARY, FALLBACK), FALLBACK);
});

test("10. Caller AbortSignal cancels wait cleanly", async () => {
  const ac = new AbortController();
  const ctrl = createFailoverController({
    primaryTimeoutMs: 500,
    fallbackTimeoutMs: 500,
    fetchImpl: async () => {
      await new Promise((r) => setTimeout(r, 200));
      return okReady();
    },
  });
  setTimeout(() => ac.abort(new Error("cancelled")), 20);
  await assert.rejects(() => ctrl.ready(PRIMARY, FALLBACK, ac.signal), /cancelled/);
});
