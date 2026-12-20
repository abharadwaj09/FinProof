from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from .config import make_engine
from .documents import router, upload_error
from .pipeline import UploadError


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.engine = make_engine()
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="FinProof", lifespan=lifespan)
    app.add_exception_handler(UploadError, upload_error)
    app.include_router(router)

    @app.get("/health")
    def health():
        with app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app
