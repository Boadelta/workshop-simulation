"""Database connection (SQLAlchemy engine and sessions).

Configuration comes from the environment or a `.env` file in the project root:

    DATABASE_URL=postgresql+psycopg://workshop_user:PASSWORD@localhost:5432/workshop_simulation

(URL-encode special characters in the password.) Alternatively set DB_USER,
DB_PASSWORD, DB_NAME and optionally DB_HOST / DB_PORT. For migrations you can
set ALEMBIC_DATABASE_URL to an administrator login (see README).

SQLAlchemy is imported lazily, so this module can be imported without it.
"""
import os
from pathlib import Path
from urllib.parse import quote_plus

ROOT = Path(__file__).resolve().parents[1]
_engine = None
_sessionmaker = None


def _load_dotenv(path=ROOT / ".env"):
    """Tiny .env reader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


_load_dotenv()


def configured_url():
    """The database URL if one is configured, else None."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return url
    user, password, name = (os.environ.get(k) for k in ("DB_USER", "DB_PASSWORD", "DB_NAME"))
    if user and password and name:
        host, port = os.environ.get("DB_HOST", "localhost"), os.environ.get("DB_PORT", "5432")
        return f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{name}"
    return None


def database_url():
    url = configured_url()
    if not url:
        raise RuntimeError("No database configured. Set DATABASE_URL in the environment or in a .env file "
                           "(see .env.example).")
    return url


def make_engine(url=None, **kwargs):
    """Create an engine. SQLite connections get foreign keys switched on so that
    tests behave like PostgreSQL."""
    from sqlalchemy import create_engine, event
    url = url or database_url()
    engine = create_engine(url, pool_pre_ping=True, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _sqlite_foreign_keys(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
    return engine


def get_engine():
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def get_sessionmaker():
    global _sessionmaker
    if _sessionmaker is None:
        from sqlalchemy.orm import sessionmaker
        _sessionmaker = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _sessionmaker


def get_db():
    """FastAPI dependency: one session per request."""
    db = get_sessionmaker()()
    try:
        yield db
    finally:
        db.close()


def __getattr__(name):  # keeps `from database.connection import engine, SessionLocal` working
    if name == "engine":
        return get_engine()
    if name == "SessionLocal":
        return get_sessionmaker()
    raise AttributeError(name)
