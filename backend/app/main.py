import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .accounts import configure
from .ask import PlanCache
from .ask import router as questions
from .benchmark import router as benchmark
from .calculate import router as calculations
from .config import make_engine
from .documents import router, upload_error
from .pipeline import UploadError
from .research import router as research
from .security import Guard
from .startup_seed import start_if_enabled
from .statements import router as statements
from .storage import StorageError, storage_backend


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        storage_backend()  # Fail startup on invalid configuration.
        app.state.engine = make_engine()
        app.state.seed_worker = start_if_enabled()
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="FinProof", lifespan=lifespan)
    configure(app)
    app.add_middleware(Guard)
    origins = os.getenv(
        "ALLOWED_ORIGINS",
        os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"),
    )
    allowed = [s.strip() for s in origins.split(",") if s.strip()]
    if "*" in allowed:
        raise ValueError("Specify explicit CORS origins")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "X-Session-Id", "Authorization"],
    )
    app.add_exception_handler(UploadError, upload_error)
    app.include_router(router)
    app.include_router(calculations)
    app.state.plan_cache = PlanCache()
    app.include_router(questions)
    app.include_router(statements)
    app.include_router(research)
    app.include_router(benchmark)

    @app.exception_handler(StorageError)
    async def unavailable(request: Request, exc: StorageError):
        return upload_error(
            request,
            UploadError(
                503, "storage_unavailable", "PDF storage is unavailable. Retry later."
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        if (
            request.url.path.startswith("/documents")
            or request.url.path in {"/calculate", "/calculate/batch", "/ask"}
            or request.url.path.startswith("/facts/")
        ):
            field = exc.errors()[0]["loc"][-1]
            return upload_error(
                request,
                UploadError(
                    422, "invalid_request", f"Check the required format for {field}."
                ),
            )
        return await request_validation_exception_handler(request, exc)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/health/ready", responses={503: {"description": "Database unavailable"}})
    def ready():
        try:
            with app.state.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except (SQLAlchemyError, RuntimeError, OSError):
            raise UploadError(
                503, "database_unavailable", "Database unavailable. Retry later."
            ) from None
        return {"status": "ok"}

    return app
