"""Dispatch a domain command and persist its typed outcome and audit event."""
from hashlib import sha256
from importlib import import_module
import json
import sqlite3

from runtime import auth, storage
from runtime.errors import BusinessError


def operations():
    return import_module("domain.commands").OPERATIONS


def canonical(value):
    def convert(item):
        if isinstance(item, sqlite3.Row):
            return dict(item)
        raise TypeError(f"Non-JSON result {type(item).__name__}")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=convert, allow_nan=False)


def invoke(command, body, role, path=None, request_key=None):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    if role not in auth.ROLES:
        raise BusinessError("Unknown service role", 403)
    domain = import_module("domain.commands")
    record = domain.OPERATIONS.get(command)
    if record is None:
        raise BusinessError("Unknown command", 404)
    handler, roles = record
    if role not in roles:
        raise BusinessError("Role cannot perform this command", 403, code="forbidden")
    checksum = sha256(canonical(body).encode()).hexdigest()
    if request_key is not None and (not request_key.isascii() or not 1 <= len(request_key) <= 96):
        raise BusinessError("Invalid idempotency key", 400)
    # 只读命令按当前策略即时重算，不参与请求键重放。
    if command in domain.READ_ONLY:
        # 高频在线查配走线程内复用连接上的只读事务，避免写事务提交、连接开关
        # 与多余的 JSON 往返；HTTP 层在发送时再做一次序列化。
        with storage.read_transaction(path) as conn:
            return handler(conn, body, role)
    with storage.transaction(path) as conn:
        if request_key:
            old = conn.execute(
                "SELECT request_digest,result FROM service_replies WHERE operation=? AND role=? AND request_key=?",
                (command, role, request_key),
            ).fetchone()
            if old:
                if old["request_digest"] != checksum:
                    raise BusinessError("Idempotency key was used with a different body")
                return json.loads(old["result"])
        outcome = json.loads(canonical(handler(conn, body, role)))
        conn.execute("INSERT INTO service_events(operation,role) VALUES(?,?)", (command, role))
        if request_key:
            conn.execute(
                "INSERT INTO service_replies VALUES(?,?,?,?,?)",
                (command, role, request_key, checksum, canonical(outcome)),
            )
        return outcome


def list_for(role):
    return sorted(name for name, (_, roles) in operations().items() if role in roles)
