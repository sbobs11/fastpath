"""Database engine and session factory configuration for FastPath."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db.models import Base


def normalize_database_url(db_url: str) -> str:
    """Normalize Supabase/PostgreSQL URLs to use SQLAlchemy's psycopg v3 driver."""
    if db_url.startswith("postgres://"):
        return "postgresql+psycopg://" + db_url[len("postgres://") :]
    if db_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + db_url[len("postgresql://") :]
    return db_url


def create_session_factory(db_url: str) -> tuple[Engine, sessionmaker[Session]]:
    """Create a SQLAlchemy engine, initialize tables, and return (engine, sessionmaker)."""
    normalized_url = normalize_database_url(db_url)
    url = make_url(normalized_url)
    if url.drivername.startswith("sqlite"):
        db_name = url.database
        is_memory = not db_name or db_name == ":memory:"
        if not is_memory and db_name is not None:
            Path(db_name).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        if is_memory:
            engine = create_engine(
                normalized_url,
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
        else:
            engine = create_engine(
                normalized_url,
                connect_args={"check_same_thread": False},
            )
    else:
        engine = create_engine(normalized_url, pool_pre_ping=True)

    Base.metadata.create_all(engine)
    factory: sessionmaker[Session] = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
    return engine, factory
