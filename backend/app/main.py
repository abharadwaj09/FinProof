from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from .config import make_engine


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.engine = make_engine()
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="FinProof", lifespan=lifespan)

    @app.get("/health")
    def health():
        with app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app
