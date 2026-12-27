"""Local or Redis-backed rate limits. Uvicorn must leave the peer address untouched."""

import os
from collections import OrderedDict
from hashlib import sha256
from ipaddress import ip_address
from time import monotonic

from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import max_upload_bytes

# Per-client, per-minute POST limits. Batch calculations are more expensive and
# can contain up to 100 programs, so they receive a lower independent budget.
LIMITS = {
    "/research": 30,
    "/ask": 60,
    "/documents": 30,
    "/calculate": 60,
    "/calculate/batch": 12,
    "/benchmark/run": 10,
}


def client_address(request):
    if os.getenv("TRUST_PROXY", "").lower() == "true":
        # Only the last hop appended by our trusted ingress is authoritative.
        value = request.headers.getlist("x-forwarded-for")
        if value:
            try:
                return str(ip_address(value[-1].rsplit(",", 1)[-1].strip()))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"


class Guard:
    def __init__(self, app):
        self.app = app
        self.compressed = GZipMiddleware(app, minimum_size=2048, compresslevel=4)
        self.windows = OrderedDict()
        url = os.getenv("REDIS_URL")
        self.redis = (
            Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
            if url
            else None
        )

    def limited(self, key, limit):
        # Synchronous section on the one ASGI event loop, bounded memory.
        now = monotonic()
        start, count = self.windows.pop(key, (now, 0))
        if now - start >= 60:
            start, count = now, 0
        self.windows[key] = start, count + 1
        if len(self.windows) > 16384:
            self.windows.popitem(last=False)
        return count >= limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # Reserved IDs can only be issued downstream after token verification.
        if any(
            value.startswith(b"acct_")
            for name, value in scope["headers"]
            if name.lower() == b"x-session-id"
        ):
            return await JSONResponse(
                {"code": "invalid_session", "message": "Start a new browser session."},
                401,
            )(scope, receive, send)
        path = scope["path"].rstrip("/")
        if scope["method"] == "POST" and path in LIMITS:
            request = Request(scope)
            key = (path, client_address(request))
            if self.redis is None:
                limited = self.limited(key, LIMITS[path])
            else:
                bucket = "finproof:rate:" + sha256(repr(key).encode()).hexdigest()
                try:
                    async with self.redis.pipeline(transaction=True) as pipe:
                        count, _ = (
                            await pipe.incr(bucket)
                            .expire(bucket, 60, nx=True)
                            .execute()
                        )
                    limited = count > LIMITS[path]
                except (RedisError, OSError):
                    return await JSONResponse(
                        {
                            "code": "rate_unavailable",
                            "message": "Request checks unavailable. Retry later.",
                        },
                        503,
                    )(scope, receive, send)
            if limited:
                return await JSONResponse(
                    {
                        "code": "rate_limit",
                        "message": "Too many requests. Retry in one minute.",
                    },
                    429,
                    headers={"Retry-After": "60"},
                )(scope, receive, send)
            # Bound multipart overhead before spooling. The pipeline also counts
            # actual file bytes independently of Content-Length.
            if (
                path == "/documents"
                and int(request.headers.get("content-length", "0"))
                > max_upload_bytes() + 65536
            ):
                return await JSONResponse(
                    {"code": "too_large", "message": "Upload a smaller PDF."}, 413
                )(scope, receive, send)
        handler = (
            self.compressed
            if path.endswith("/facts") or path == "/calculate/batch"
            else self.app
        )
        await handler(scope, receive, send)
