from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fixture.canonical import now_iso
from fixture.models import AuditLock, Base, ChaosState

_SQLITE_WRITE_LOCK = threading.RLock()


def create_db_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    kwargs: dict[str, object] = {"pool_pre_ping": True}
    if url.get_backend_name() == "sqlite":
        if url.database and url.database != ":memory:":
            Path(url.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if url.database == ":memory:" or not url.database:
            kwargs["poolclass"] = StaticPool
        engine = create_engine(database_url, **kwargs)

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: object, _record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    kwargs["pool_recycle"] = 1800
    if url.get_backend_name() == "mysql":
        kwargs["connect_args"] = {"connect_timeout": 10}
    return create_engine(database_url, **kwargs)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@contextmanager
def write_guard(engine: Engine) -> Iterator[None]:
    """Serialize SQLite writers in-process; MySQL relies on DB locks/unique constraints."""
    if engine.dialect.name == "sqlite":
        with _SQLITE_WRITE_LOCK:
            yield
    else:
        yield


def init_database(engine: Engine) -> None:
    """Create tables (idempotent) and ensure runtime rows used for locks/chaos exist."""
    Base.metadata.create_all(engine)
    ensure_runtime_rows(engine)


def ensure_runtime_rows(engine: Engine) -> None:
    from sqlalchemy.exc import IntegrityError

    with write_guard(engine), Session(engine) as session:
        if session.get(AuditLock, 1) is None:
            session.add(AuditLock(id=1, updated_at=now_iso()))
        if session.get(ChaosState, 1) is None:
            session.add(ChaosState(id=1, scenarios_json="[]", updated_at=now_iso()))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
