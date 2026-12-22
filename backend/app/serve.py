"""One worker behind Render. Only emit fixed operational messages."""

import logging
import os

import uvicorn

from .main import create_app


def main():
    # Driver exceptions and ASGI tracebacks can contain connection details.
    logging.disable(logging.CRITICAL)
    try:
        uvicorn.run(
            create_app(),
            host="0.0.0.0",
            port=int(os.getenv("PORT", "10000")),
            proxy_headers=False,
            access_log=False,
            log_config=None,
        )
    except (Exception, SystemExit):  # noqa: BLE001 - redact startup failures
        raise SystemExit(
            "API failed. Check backend configuration and service health."
        ) from None


if __name__ == "__main__":
    main()
