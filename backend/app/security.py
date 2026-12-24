"""Single-process limits. Uvicorn must leave the peer address untouched."""

import os
from collections import OrderedDict
from ipaddress import ip_address
from time import monotonic

from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import max_upload_bytes

LIMITS = {"/research": 30, "/ask": 60, "/documents": 30, "/benchmark/run": 10}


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
        path = scope["path"].rstrip("/")
        if scope["method"] == "POST" and path in LIMITS:
            request = Request(scope)
            if self.limited((path, client_address(request)), LIMITS[path]):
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
