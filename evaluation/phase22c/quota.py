"""Centralized free-tier Gemini rate limiter, cache, and persistent daily quota ledger."""

from __future__ import annotations

import hashlib
import json
import os
import random
import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx

if os.name == "nt":
    import msvcrt
else:
    import fcntl

HARD_RPM = 15
HARD_TPM = 250_000
HARD_RPD = 500

SAFE_RPM = 8
SAFE_TPM = 150_000
SAFE_RPD = 350
MIN_INTERVAL_SECONDS = 8.0

DEFAULT_LEDGER_PATH = Path(__file__).resolve().parent / "quota_ledger.json"
DEFAULT_LOCK_PATH = Path(__file__).resolve().parent / "quota_ledger.lock"
DEFAULT_CACHE_PATH = Path(__file__).resolve().parent / "llm_cache.json"


class QuotaExceededError(RuntimeError):
    """Raised when the safe daily quota cap is reached."""


class ModelUnavailableError(RuntimeError):
    """Raised when a model returns HTTP 404 (non-retryable configuration error)."""


class QuotaManager:
    """Thread-safe shared rate limiter and persistent daily usage accounting."""

    def __init__(
        self,
        *,
        ledger_path: Path = DEFAULT_LEDGER_PATH,
        cache_path: Path = DEFAULT_CACHE_PATH,
        safe_rpm: int = SAFE_RPM,
        safe_tpm: int = SAFE_TPM,
        safe_rpd: int = SAFE_RPD,
        min_interval_s: float = MIN_INTERVAL_SECONDS,
        external_used_today: int = 0,
    ) -> None:
        self.ledger_path = ledger_path
        self.lock_path = ledger_path.with_suffix(".lock")
        self.cache_path = cache_path
        self.safe_rpm = safe_rpm
        self.safe_tpm = safe_tpm
        self.safe_rpd = safe_rpd
        self.min_interval_s = min_interval_s
        self.external_used_today = external_used_today

        self._lock = threading.Lock()
        self._last_start = 0.0
        self._req_times: deque[float] = deque()
        self._tok_events: deque[tuple[float, int]] = deque()
        self._unavailable_models: set[str] = set()

        self.run_attempts = 0
        self.run_succeeded = 0
        self.run_failed = 0
        self.run_retries = 0
        self.run_cache_hits = 0
        self.run_tokens_in = 0
        self.run_tokens_out = 0
        self.peak_rpm = 0
        self.peak_tpm = 0
        self.rate_limit_errors = 0

        self._ledger = self._load_json(self.ledger_path, {})
        self._cache = self._load_json(self.cache_path, {})

    @staticmethod
    def _load_json(path: Path, default: dict) -> dict:
        if not path.exists():
            return dict(default)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else dict(default)
        except (OSError, ValueError):
            return dict(default)

    def _save_json(self, path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))

    @contextmanager
    def _cross_process_lock(self):
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+b") as fh:
            if os.name == "nt":
                fh.seek(0)
                if fh.tell() == 0 and self.lock_path.stat().st_size == 0:
                    fh.write(b"\0")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def _today_key(self) -> str:
        return datetime.now(UTC).strftime("%Y-%m-%d")

    def _today_entry(self) -> dict:
        day = self._today_key()
        entry = self._ledger.setdefault(
            day,
            {
                "attempts": 0,
                "succeeded": 0,
                "failed": 0,
                "retries": 0,
                "tokens_in": 0,
                "tokens_out": 0,
            },
        )
        return entry

    def remaining_today(self) -> int:
        self._ledger = self._load_json(self.ledger_path, {})
        used = int(self._today_entry().get("attempts", 0)) + self.external_used_today
        return max(0, self.safe_rpd - used)

    @staticmethod
    def _estimate_tokens(body: dict) -> int:
        raw = json.dumps(body)
        return max(1, len(raw) // 4) + int(
            (body.get("generationConfig") or {}).get("maxOutputTokens", 256)
        )

    @staticmethod
    def _cache_key(model: str, body: dict) -> str:
        payload = json.dumps({"model": model, "body": body}, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _prune_windows(self, now: float) -> None:
        while self._req_times and now - self._req_times[0] >= 60.0:
            self._req_times.popleft()
        while self._tok_events and now - self._tok_events[0][0] >= 60.0:
            self._tok_events.popleft()

    def _wait_for_budget(self, est_tokens: int) -> None:
        while True:
            now = time.monotonic()
            self._prune_windows(now)
            interval_wait = self.min_interval_s - (now - self._last_start)
            rpm_wait = (
                60.0 - (now - self._req_times[0]) + 0.1
                if len(self._req_times) >= self.safe_rpm
                else 0.0
            )
            cur_tpm = sum(t for _, t in self._tok_events)
            tpm_wait = (
                60.0 - (now - self._tok_events[0][0]) + 0.1
                if self._tok_events and cur_tpm + est_tokens > self.safe_tpm
                else 0.0
            )
            wait = max(interval_wait, rpm_wait, tpm_wait)
            if wait <= 0:
                return
            time.sleep(wait)

    def _record_ledger_outcome(
        self, *, failed: int = 0, succeeded: int = 0, tin: int = 0, tout: int = 0
    ) -> None:
        with self._cross_process_lock():
            self._ledger = self._load_json(self.ledger_path, {})
            entry = self._today_entry()
            if failed:
                entry["failed"] = int(entry.get("failed", 0)) + failed
            if succeeded:
                entry["succeeded"] = int(entry.get("succeeded", 0)) + succeeded
            if tin:
                entry["tokens_in"] = int(entry.get("tokens_in", 0)) + tin
            if tout:
                entry["tokens_out"] = int(entry.get("tokens_out", 0)) + tout
            self._save_json(self.ledger_path, self._ledger)

    def gemini_generate(
        self,
        *,
        api_key: str,
        model: str,
        body: dict,
        timeout: float = 20.0,
        use_cache: bool = True,
    ) -> tuple[dict, bool]:
        """Execute a rate-limited Gemini generateContent request.

        Returns (response_json, from_cache).
        """
        ck = self._cache_key(model, body)
        with self._lock:
            if use_cache and ck in self._cache:
                self.run_cache_hits += 1
                return self._cache[ck], True
            if model in self._unavailable_models:
                raise ModelUnavailableError(f"Circuit open for {model} (prior 404)")
            if self.remaining_today() <= 0:
                raise QuotaExceededError(
                    f"Safe daily cap ({self.safe_rpd} RPD) reached."
                )

            est_tokens = self._estimate_tokens(body)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {"x-goog-api-key": api_key}

            last_exc: Exception | None = None
            for attempt in range(3):
                with self._cross_process_lock():
                    self._ledger = self._load_json(self.ledger_path, {})
                    if self.remaining_today() <= 0:
                        raise QuotaExceededError(
                            f"Safe daily cap ({self.safe_rpd} RPD) reached."
                        )
                    global_last = float(self._ledger.get("_last_start_epoch", 0.0))
                    since_global = time.time() - global_last
                    if since_global < self.min_interval_s:
                        time.sleep(self.min_interval_s - since_global)
                    self._wait_for_budget(est_tokens)
                    now = time.monotonic()
                    self._last_start = now
                    self._ledger["_last_start_epoch"] = time.time()
                    self._req_times.append(now)
                    self._tok_events.append((now, est_tokens))
                    self.peak_rpm = max(self.peak_rpm, len(self._req_times))
                    self.peak_tpm = max(
                        self.peak_tpm, sum(t for _, t in self._tok_events)
                    )

                    self.run_attempts += 1
                    entry = self._today_entry()
                    entry["attempts"] = int(entry.get("attempts", 0)) + 1
                    if attempt > 0:
                        self.run_retries += 1
                        entry["retries"] = int(entry.get("retries", 0)) + 1
                    self._save_json(self.ledger_path, self._ledger)

                try:
                    resp = httpx.post(url, headers=headers, json=body, timeout=timeout)
                except httpx.HTTPError as exc:
                    last_exc = exc
                    self.run_failed += 1
                    self._record_ledger_outcome(failed=1)
                    if attempt < 2:
                        time.sleep(min(15.0, (2.0**attempt) + random.uniform(0.2, 0.8)))
                        continue
                    raise

                if resp.status_code == 404:
                    self._unavailable_models.add(model)
                    self.run_failed += 1
                    self._record_ledger_outcome(failed=1)
                    raise ModelUnavailableError(f"HTTP 404 for {model}")

                if resp.status_code == 429:
                    self.rate_limit_errors += 1
                    self.run_failed += 1
                    self._record_ledger_outcome(failed=1)
                    if attempt < 2:
                        ra = resp.headers.get("Retry-After", "")
                        try:
                            delay = min(30.0, max(5.0, float(ra)))
                        except ValueError:
                            delay = min(
                                30.0, (5.0 * (2**attempt)) + random.uniform(0.5, 1.5)
                            )
                        time.sleep(delay)
                        continue
                    resp.raise_for_status()

                if resp.status_code >= 400:
                    self.run_failed += 1
                    self._record_ledger_outcome(failed=1)
                    resp.raise_for_status()

                data = resp.json()
                usage = data.get("usageMetadata") or {}
                tin = int(usage.get("promptTokenCount") or 0)
                tout = int(usage.get("candidatesTokenCount") or 0)
                actual_total = tin + tout
                # Reconcile estimate with actual usage
                if self._tok_events and actual_total > 0:
                    ts, _ = self._tok_events.pop()
                    self._tok_events.append((ts, actual_total))
                    self.peak_tpm = max(
                        self.peak_tpm, sum(t for _, t in self._tok_events)
                    )
                self.run_succeeded += 1
                self.run_tokens_in += tin
                self.run_tokens_out += tout
                self._record_ledger_outcome(succeeded=1, tin=tin, tout=tout)

                if use_cache:
                    self._cache[ck] = data
                    self._save_json(self.cache_path, self._cache)
                return data, False

            if last_exc:
                raise last_exc
            raise RuntimeError("Unexpected retry exit")

    def summary(self) -> dict:
        return {
            "attempts": self.run_attempts,
            "succeeded": self.run_succeeded,
            "failed": self.run_failed,
            "retries": self.run_retries,
            "cache_hits": self.run_cache_hits,
            "tokens_in": self.run_tokens_in,
            "tokens_out": self.run_tokens_out,
            "peak_rpm": self.peak_rpm,
            "peak_tpm": self.peak_tpm,
            "rate_limit_errors": self.rate_limit_errors,
            "remaining_safe_rpd_estimate": self.remaining_today(),
            "estimated_cost_usd": 0.0,
        }
