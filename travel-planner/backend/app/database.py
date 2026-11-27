"""Database connection (PostgreSQL in production, SQLite allowed for quick local tests)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def _driver_url(url: str) -> str:
    """Accept the usual postgresql:// form and use the psycopg2 driver we install."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix):]
    return url


def make_engine(url: str):
    url = _driver_url(url)
    if url.startswith("sqlite"):
        # In-memory SQLite needs one shared connection (used by tests).
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    return create_engine(url, pool_pre_ping=True)


def make_session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_tables(engine) -> None:
    from . import models  # noqa: F401  (registers the tables)

    Base.metadata.create_all(engine)
