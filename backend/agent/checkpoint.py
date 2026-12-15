from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import pymysql
from langgraph.checkpoint.memory import InMemorySaver


@dataclass
class CheckpointerHandle:
    saver: Any
    kind: str
    _close: Any = None

    def close(self) -> None:
        if self._close is not None:
            try:
                self._close()
            finally:
                self._close = None


def _parse_mysql_url(database_url: str) -> dict[str, Any]:
    parsed = urlparse(database_url)
    query = parse_qs(parsed.query)
    charset = (query.get("charset") or ["utf8mb4"])[0] or "utf8mb4"
    return {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 3306,
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "database": parsed.path.lstrip("/") or None,
        "charset": charset,
    }


def create_checkpointer(database_url: str) -> CheckpointerHandle:
    """Create the official LangGraph checkpointer for the backend database.

    MySQL uses the official `langgraph-checkpoint-mysql` PyMySQLSaver after calling
    `.setup()` (idempotent, same database/schema, separate checkpoint tables).
    SQLite/in-memory is only used by pure unit tests; InMemorySaver is never used
    for the MySQL integration path.
    """
    parsed = urlparse(database_url)
    scheme = (parsed.scheme or "").lower()
    if scheme.startswith("mysql"):
        from langgraph.checkpoint.mysql.pymysql import PyMySQLSaver

        params = _parse_mysql_url(database_url)
        connection = pymysql.connect(
            host=params["host"],
            port=params["port"],
            user=params["user"],
            password=params["password"],
            database=params["database"],
            charset=params["charset"],
            autocommit=True,
        )
        saver = PyMySQLSaver(connection)
        # Official saver setup creates checkpoint_migrations/checkpoints/blobs/writes.
        saver.setup()

        def _close() -> None:
            try:
                connection.close()
            except Exception:
                pass

        return CheckpointerHandle(saver=saver, kind="mysql", _close=_close)

    return CheckpointerHandle(saver=InMemorySaver(), kind="memory")
