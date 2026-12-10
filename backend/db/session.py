"""Database engine and session factory configuration for FastPath."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db.models import Base


def create_session_factory(db_url: str) -> tuple[Engine, sessionmaker[Session]]:
    """Create a SQLAlchemy engine, initialize tables, and return (engine, sessionmaker)."""
    url = make_url(db_url)
    if url.drivername.startswith("sqlite"):
        db_name = url.database
        is_memory = not db_name or db_name == ":memory:"
        if not is_memory and db_name is not None:
            Path(db_name).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        if is_memory:
            engine = create_engine(
                db_url,
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
        else:
            engine = create_engine(
                db_url,
                connect_args={"check_same_thread": False},
            )
    else:
        engine = create_engine(db_url)

    Base.metadata.create_all(engine)
    factory: sessionmaker[Session] = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
    return engine, factory
