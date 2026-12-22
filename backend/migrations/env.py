from alembic import context

from app.config import database_url, make_engine
from app.models import Base


def migrate(**kwargs):
    context.configure(target_metadata=Base.metadata, **kwargs)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    migrate(url=database_url(), literal_binds=True)
else:
    engine = make_engine()
    try:
        with engine.connect() as connection:
            migrate(connection=connection)
    finally:
        engine.dispose()
