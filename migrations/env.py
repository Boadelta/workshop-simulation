import os

from alembic import context
from sqlalchemy import create_engine, pool

from database.connection import database_url   # also loads .env
from database.models import Base

config = context.config
target_metadata = Base.metadata


def get_url():
    """ALEMBIC_DATABASE_URL (e.g. the postgres administrator) > alembic.ini > DATABASE_URL."""
    return os.environ.get("ALEMBIC_DATABASE_URL") or config.get_main_option("sqlalchemy.url") or database_url()


def run_migrations_offline():
    context.configure(url=get_url(), target_metadata=target_metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    engine = create_engine(get_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
