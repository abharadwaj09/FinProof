"""Opt-in, process-local evaluation accounting. Never stores request content."""

from collections import deque
from contextlib import contextmanager
from threading import Lock
from time import monotonic, sleep


class ProviderUsage:
    def __init__(self, max_calls: int, min_interval_seconds: float):
        self.max_calls = max_calls
        self.min_interval_seconds = min_interval_seconds
        self.last_attempt = None
        self.fatal_status = None
        self.token_window = deque()
        self.reserved_tokens = 0
        self.lock = Lock()
        self.counts = {
            "attempts": 0,
            "http_success": 0,
            "http_errors": 0,
            "rate_limited": 0,
            "network_errors": 0,
            "content_responses": 0,
            "missing_token_usage": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "budget_rejections": 0,
            "fatal_rejections": 0,
            "oversize_rejections": 0,
            "reserved_input_bytes": 0,
        }

    def attempt(self, input_bytes=0, reserved_tokens=None):
        with self.lock:
            if self.fatal_status is not None:
                self.counts["fatal_rejections"] += 1
                raise ValueError("evaluation_provider_access_blocked")
            # At <=10 attempts/minute, cap each serialized payload at 20 KB,
            # reserving headroom below the 250k input-token/minute quota.
            # This is a conservative request-size guard, not provider tokenization.
            if input_bytes > 20_000:
                self.counts["oversize_rejections"] += 1
                raise ValueError("evaluation_input_budget_exhausted")
            if self.counts["attempts"] >= self.max_calls:
                self.counts["budget_rejections"] += 1
                raise ValueError("evaluation_api_budget_exhausted")
            if reserved_tokens is not None:
                # Conservative Groq envelope: 6k estimated combined TPM and
                # 90k per arm, leaving headroom below 8k TPM and 200k TPD.
                if (
                    reserved_tokens > 6000
                    or self.reserved_tokens + reserved_tokens > 90_000
                ):
                    self.counts["oversize_rejections"] += 1
                    raise ValueError("evaluation_groq_token_budget_exhausted")
                while True:
                    now = monotonic()
                    while self.token_window and now - self.token_window[0][0] >= 61:
                        self.token_window.popleft()
                    if sum(n for _, n in self.token_window) + reserved_tokens <= 6000:
                        break
                    sleep(max(0.01, 61 - (now - self.token_window[0][0])))
            if self.last_attempt is not None:
                delay = self.min_interval_seconds - (monotonic() - self.last_attempt)
                if delay > 0:
                    sleep(delay)
            self.last_attempt = monotonic()
            self.counts["attempts"] += 1
            self.counts["reserved_input_bytes"] += input_bytes
            if reserved_tokens is not None:
                self.reserved_tokens += reserved_tokens
                self.token_window.append((self.last_attempt, reserved_tokens))

    def response(self, status):
        with self.lock:
            self.counts["http_success" if 200 <= status < 300 else "http_errors"] += 1
            if status in (401, 403):
                self.fatal_status = status
            if status == 429:
                self.counts["rate_limited"] += 1

    def network_error(self):
        with self.lock:
            self.counts["network_errors"] += 1

    def content(self, usage, provider):
        usage = usage if isinstance(usage, dict) else {}
        keys = (
            ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")
            if provider == "gemini"
            else ("prompt_tokens", "completion_tokens", None)
        )
        with self.lock:
            self.counts["content_responses"] += 1
            if any(type(usage.get(k)) is not int or usage[k] < 0 for k in keys[:2]):
                self.counts["missing_token_usage"] += 1
            for name, key in zip(
                ("input_tokens", "output_tokens", "thinking_tokens"), keys
            ):
                value = usage.get(key)
                if type(value) is int and value >= 0:
                    self.counts[name] += value

    def snapshot(self):
        with self.lock:
            return {
                "max_calls": self.max_calls,
                "fatal_http_status": self.fatal_status,
                "reserved_combined_tokens": self.reserved_tokens,
                **self.counts,
            }


_active: ProviderUsage | None = None
_capture_lock = Lock()


def active_usage():
    return _active


@contextmanager
def capture_provider_usage(max_calls: int, min_interval_seconds: float = 6.1):
    """Capture across FastAPI worker threads in an isolated evaluation process."""
    global _active
    if type(max_calls) is not int or max_calls < 0:
        raise ValueError("Invalid API call budget")
    if not 6.1 <= min_interval_seconds <= 60:
        raise ValueError(
            "Evaluation requires at least 6.1 seconds between API attempts"
        )
    with _capture_lock:
        if _active is not None:
            raise RuntimeError("Concurrent provider evaluation is not supported")
        _active = ProviderUsage(max_calls, min_interval_seconds)
    try:
        yield _active
    finally:
        with _capture_lock:
            _active = None
