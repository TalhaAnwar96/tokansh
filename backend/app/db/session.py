"""Engine and session factory for the TokANSH application database."""
import os

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_URL = "sqlite:///./data/tokansh.db"


def normalize_url(url: str) -> str:
    """Accept the postgres:// / postgresql:// URLs that hosts (Render, Neon, Cloud SQL) hand out
    and use the psycopg 3 driver. SQLite URLs are returned unchanged."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def database_url() -> str:
    return normalize_url(os.environ.get("DATABASE_URL", DEFAULT_URL))


def make_engine(url: str | None = None) -> sa.Engine:
    url = normalize_url(url or database_url())
    if url.startswith("postgresql"):
        # pre_ping survives the idle disconnects of free hosted databases
        return sa.create_engine(url, future=True, pool_pre_ping=True, pool_size=5, max_overflow=5)
    engine = sa.create_engine(url, future=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")  # SQLite ignores foreign keys unless asked
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()
    return engine


engine = None
SessionLocal = None


def init_engine(url: str | None = None) -> sa.Engine:
    global engine, SessionLocal
    engine = make_engine(url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    return engine


def get_session():
    """FastAPI dependency: one session per request, rolled back on error."""
    if SessionLocal is None:
        init_engine()
    session: Session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
