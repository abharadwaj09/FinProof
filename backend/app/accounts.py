"""Optional external OIDC identity. Never trust browser-selected IDs in account mode."""

import hashlib
import os

import jwt
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse


class Accounts:
    def __init__(self, app, issuer, audience, keys):
        self.app = app
        self.issuer = issuer
        self.audience = audience
        self.keys = keys

    def identity(self, token):
        key = self.keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            issuer=self.issuer,
            audience=self.audience,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
        if not claims["sub"]:
            raise jwt.InvalidTokenError()
        return hashlib.sha256((self.issuer + "\0" + claims["sub"]).encode()).hexdigest()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in {"/health", "/health/ready"}:
            return await self.app(scope, receive, send)
        scheme, _, token = Headers(scope=scope).get("authorization", "").partition(" ")
        try:
            if scheme.lower() != "bearer" or not token or len(token) > 16384:
                raise jwt.InvalidTokenError()
            account = await run_in_threadpool(self.identity, token)
        except (jwt.PyJWTError, ValueError, TypeError, OSError):
            return await JSONResponse(
                {"code": "sign_in", "message": "Sign in again to access your library."},
                401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
        scope["account_mode"] = True
        headers = MutableHeaders(scope=scope)
        headers["x-session-id"] = "acct_" + account
        del headers["authorization"]
        await self.app(scope, receive, send)


def configure(app):
    issuer, audience, url = (
        os.getenv(key, "").strip()
        for key in ("OIDC_ISSUER", "OIDC_AUDIENCE", "OIDC_JWKS_URL")
    )
    if not any((issuer, audience, url)):
        return
    if (
        not issuer.startswith("https://")
        or not audience
        or not url.startswith("https://")
    ):
        raise ValueError("Complete the HTTPS OIDC configuration.")
    app.add_middleware(
        Accounts, issuer=issuer, audience=audience, keys=jwt.PyJWKClient(url, timeout=4)
    )
