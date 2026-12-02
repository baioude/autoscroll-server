"""SQLite 数据库建表与连接管理。

连接按 Flask 应用上下文缓存（flask.g），请求结束自动关闭；
事务统一通过 transaction() 获取，保证回调处理与授权发放的原子性。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id   TEXT PRIMARY KEY,
    token_hash  TEXT,
    created_at  INTEGER NOT NULL,
    last_login  INTEGER
);

CREATE TABLE IF NOT EXISTS licenses (
    id          INTEGER PRIMARY KEY,
    device_id   TEXT NOT NULL,
    type        TEXT NOT NULL,
    expire_at   INTEGER NOT NULL,
    source      TEXT NOT NULL,
    order_no    TEXT,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS activation_codes (
    code        TEXT PRIMARY KEY,
    type        TEXT NOT NULL,
    days        INTEGER NOT NULL,
    batch       TEXT,
    used_by     TEXT,
    used_at     INTEGER,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_no            TEXT PRIMARY KEY,
    device_id           TEXT NOT NULL,
    plan                TEXT NOT NULL,
    amount_fen          INTEGER NOT NULL,
    channel             TEXT NOT NULL,
    status              TEXT NOT NULL,
    wx_transaction_id   TEXT,
    alipay_trade_no     TEXT,
    paid_at             INTEGER,
    created_at          INTEGER NOT NULL,
    expire_at           INTEGER NOT NULL,
    pay_link            TEXT
);

CREATE TABLE IF NOT EXISTS webhook_events (
    event_id    TEXT PRIMARY KEY,
    channel     TEXT NOT NULL,
    payload     TEXT,
    created_at  INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_licenses_device_expire
    ON licenses(device_id, expire_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_device
    ON orders(device_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activation_codes_batch
    ON activation_codes(batch);
"""


def _connect(db_path: str) -> sqlite3.Connection:
    """创建一条 SQLite 连接并初始化 PRAGMA。"""
    if db_path != ":memory:":
        parent = Path(db_path).expanduser().resolve().parent
        parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    if db_path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_db() -> sqlite3.Connection:
    """获取当前应用上下文中的数据库连接。"""
    if "db" not in g:
        g.db = _connect(str(current_app.config["DATABASE"]))
    return g.db


def close_db(_error: BaseException | None = None) -> None:
    """请求结束时关闭数据库连接。"""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    """幂等建表，并对已有数据库做增量列迁移。"""
    db = get_db()
    db.executescript(SCHEMA)
    # 老版本 orders 表没有 pay_link，启动时按需补列，避免部署后升级失败
    columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)").fetchall()}
    if "pay_link" not in columns:
        db.execute("ALTER TABLE orders ADD COLUMN pay_link TEXT")


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """开启 IMMEDIATE 事务，避免并发兑换/回调时的竞态。

    注意：SQLite 不支持嵌套事务，调用方不要在 transaction() 内再次调用本函数。
    """
    db = get_db()
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        db.execute("ROLLBACK")
        raise
    else:
        db.execute("COMMIT")
