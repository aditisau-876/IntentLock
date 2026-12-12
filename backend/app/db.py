"""Database engine, session factory and declarative base."""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

DATABASE_URL = settings.database_url
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is required. Configure Supabase PostgreSQL in backend/.env.")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
_is_sqlite = DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if _is_sqlite else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args, future=True, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - driver hook
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Bootstrap application tables and protect Supabase tables with RLS.

    This is intended for a fresh database. Existing production schema changes
    should be applied through reviewed migrations, not destructive auto-sync.
    """
    from . import models  # noqa: F401  (register mappers)

    Base.metadata.create_all(bind=engine, checkfirst=True)
    if engine.dialect.name == "postgresql":
        # IntentLock data is accessed through FastAPI only. Enable RLS on every
        # application table so Supabase anon/authenticated REST roles cannot
        # bypass the API's per-user ownership checks. The backend connects as
        # the database owner, which retains its administrative access.
        with engine.begin() as connection:
            for table in Base.metadata.sorted_tables:
                quoted = engine.dialect.identifier_preparer.quote(table.name)
                connection.execute(text(f"ALTER TABLE public.{quoted} ENABLE ROW LEVEL SECURITY"))
