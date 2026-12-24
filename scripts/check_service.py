"""Bounded probes. Concurrent tests are restricted to the local development API."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from urllib.parse import urlsplit

import httpx


def check(url, count, workers):
    parsed = urlsplit(url)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        (not local and (count != 1 or workers != 1 or parsed.scheme != "https"))
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise SystemExit("Use a plain HTTPS service origin. Load tests are local only.")
    success = True
    with (
        httpx.Client(base_url=url, timeout=65, trust_env=False) as client,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):

        def probe(path):
            start = perf_counter()
            try:
                res = client.get(path)
                ok = res.status_code == 200 and res.json() == {"status": "ok"}
            except (httpx.HTTPError, ValueError):
                ok = False
            return ok, (perf_counter() - start) * 1000

        for route in ("/health", "/health/ready"):
            readings = list(pool.map(probe, [route] * count))
            hits = sum(ok for ok, _ in readings)
            success &= hits == count
            p95 = sorted(ms for _, ms in readings)[(95 * count - 1) // 100]
            print(route, f"{hits}/{count} OK, p95 {p95:.1f} ms")
    return success


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if not (1 <= args.count <= 500 and 1 <= args.workers <= 16):
        parser.error("Use 1–500 requests per endpoint and 1–16 workers.")
    raise SystemExit(0 if check(args.url, args.count, args.workers) else 1)
