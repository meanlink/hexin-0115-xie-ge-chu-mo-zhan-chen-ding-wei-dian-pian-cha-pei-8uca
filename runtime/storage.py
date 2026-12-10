"""Open the small SQLite store and apply local migrations atomically."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading

from runtime.errors import BusinessError

BASE = Path(__file__).resolve().parents[1]
DOMAIN = BASE / "domain"
# 进程内缓存：同一进程重复打开同一数据库时，迁移清单只扫描一次。
_MIGRATION_CACHE = {}
# 线程内只读连接：在线查配是高频读路径，避免每请求都开关连接并提交写事务。
_READ_LOCAL = threading.local()


def location():
    return Path(os.environ.get("SERVICE_DATABASE", "./data/service.sqlite3"))


def migration_files():
    cached = _MIGRATION_CACHE.get(DOMAIN)
    if cached is None:
        cached = sorted((DOMAIN / "migrations").glob("*.sql"))
        _MIGRATION_CACHE[DOMAIN] = cached
    return cached


def statements(path):
    buffer = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        buffer.append(line)
        value = "".join(buffer)
        if sqlite3.complete_statement(value):
            yield value.strip()
            buffer.clear()
    if any(line.strip() and not line.lstrip().startswith("--") for line in buffer):
        raise RuntimeError(f"Incomplete SQL in {path.name}")


def initialize(conn):
    schema = DOMAIN / "schema.sql"
    migrations = migration_files()
    known = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='service_metadata'"
    ).fetchone()
    # 已初始化过的库只需确认迁移没有新增，避免每次连接都重放全部 DDL。
    if known:
        applied = {
            row[0] for row in conn.execute("SELECT name FROM service_metadata")
        }
        pending = [
            path for path in migrations
            if f"schema:{path.name}" not in applied
        ]
        if not pending:
            return
    else:
        pending = migrations
    conn.execute("BEGIN IMMEDIATE")
    try:
        for sql in statements(BASE / "runtime" / "schema.sql"):
            conn.execute(sql)
        for key, path in [("schema:domain", schema), *((f"schema:{p.name}", p) for p in pending)]:
            if not path.is_file() or conn.execute(
                "SELECT 1 FROM service_metadata WHERE name=?", (key,),
            ).fetchone():
                continue
            for sql in statements(path):
                conn.execute(sql)
            conn.execute("INSERT INTO service_metadata VALUES (?, 'applied')", (key,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def connect(path=None):
    path = Path(path) if path is not None else location()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=8)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        initialize(conn)
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def transaction(path=None, *, write=True):
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        # 只读事务提交只释放读快照，不产生 fsync。
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        raise BusinessError("This record conflicts with persistent constraints", code="constraint") from error
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def read_connection(path=None):
    """返回线程内复用的只读连接；WAL 下总能读到最近一次提交。

    连接本身复用，避免每请求开关连接；每次请求另开一个只读事务，
    提交时仅释放读快照而不产生 fsync，保证下一次读取能看到最新写入。
    """
    target = str(Path(path) if path is not None else location())
    holder = getattr(_READ_LOCAL, "pool", None)
    if holder is None:
        holder = {}
        _READ_LOCAL.pool = holder
    conn = holder.get(target)
    if conn is None:
        conn = connect(target)
        conn.execute("PRAGMA query_only=ON")
        holder[target] = conn
    return conn


@contextmanager
def read_transaction(path=None):
    conn = read_connection(path)
    try:
        conn.execute("BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
