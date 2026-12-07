"""PostgreSQL connections and transactional helpers shared by API handlers."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, cast

from psycopg_pool import ConnectionPool
from psycopg.rows import dict_row, tuple_row

from .config import DB_CONFIG

_transaction: ContextVar[Any] = ContextVar("audio_transaction", default=None)


@contextmanager
def business_transaction():
    """将已有课程 API 的多次游标操作与幂等回执放入同一事务。"""
    shared = _transaction.get()
    if shared is not None:
        with shared.cursor(row_factory=dict_row) as cursor:
            yield cursor
        return
    with get_connection() as conn:
        token = _transaction.set(conn)
        try:
            with conn.cursor(row_factory=dict_row) as cursor:
                yield cursor
        finally:
            _transaction.reset(token)


# 听书业务的所有查询共用一个小连接池，避免每个 fetch 都重新建 TCP 连接。
# timeout 是等待可用连接的上限；数据库不可用时由 PoolTimeout 转成 503。
pool = ConnectionPool(
    kwargs=DB_CONFIG,
    min_size=2,
    max_size=12,
    timeout=10,
    open=True,
)


def get_connection():
    return pool.connection()


@contextmanager
def db_cursor(dict_cursor: bool = True) -> Iterator[tuple[Any, Any]]:
    shared = _transaction.get()
    if shared is not None:
        with shared.cursor(row_factory=dict_row if dict_cursor else tuple_row) as cursor:
            yield shared, cursor
        return
    # pool.connection() 在正常退出时 commit、异常时 rollback，并归还连接。
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row if dict_cursor else tuple_row) as cursor:
            yield conn, cursor


def fetch_one(sql: str, params: Any | None = None) -> dict[str, Any] | None:
    with db_cursor() as (_, cursor):
        cursor.execute(sql, params)
        return cast(dict[str, Any] | None, cursor.fetchone())


def fetch_all(sql: str, params: Any | None = None) -> list[dict[str, Any]]:
    with db_cursor() as (_, cursor):
        cursor.execute(sql, params)
        return cast(list[dict[str, Any]], list(cursor.fetchall()))


def execute(sql: str, params: Any | None = None) -> int:
    with db_cursor() as (_, cursor):
        cursor.execute(sql, params)
        return cursor.rowcount


def executemany(sql: str, params: Iterable[tuple[Any, ...]]) -> int:
    with db_cursor() as (_, cursor):
        cursor.executemany(sql, params)
        return cursor.rowcount
