"""设备注册、登录与 Token 校验服务。

Token 由 secrets 生成，服务端只保存 SHA-256 哈希；Token 与 device_id 绑定。
"""

from __future__ import annotations

import sqlite3
from typing import Optional

from db import get_db
from utils import (
    CODE_PARAM,
    CODE_UNAUTHORIZED,
    ApiError,
    hash_token,
    new_token,
    normalize_device_id,
    now_ts,
)

MAX_DEVICE_ID_LENGTH = 128


def _validate_platform(platform: object) -> str:
    """校验平台字段，空值默认 android。"""
    if platform is None or platform == "":
        return "android"
    if not isinstance(platform, str) or len(platform) > 32:
        raise ApiError(CODE_PARAM, "platform 参数错误")
    return platform.strip().lower()


def _validate_app_version(app_version: object) -> str:
    """校验 App 版本号，允许为空字符串。"""
    if app_version is None:
        return ""
    if not isinstance(app_version, str) or len(app_version) > 32:
        raise ApiError(CODE_PARAM, "app_version 参数错误")
    return app_version.strip()


def register_device(device_id: str, platform: object = "android",
                    app_version: object = "") -> str:
    """注册设备并签发 Token；同一 device_id 重复注册会轮换 Token。

    Args:
        device_id: 客户端设备唯一标识。
        platform: 平台名称，默认 android。
        app_version: 客户端版本号，仅作记录。

    Returns:
        新签发的 Token 明文（仅此一次返回）。
    """
    normalized = normalize_device_id(device_id)
    if len(normalized) > MAX_DEVICE_ID_LENGTH:
        raise ApiError(CODE_PARAM, "device_id 过长")
    _validate_platform(platform)
    _validate_app_version(app_version)

    token = new_token()
    timestamp = now_ts()
    db = get_db()
    db.execute(
        """
        INSERT INTO devices (device_id, token_hash, created_at, last_login)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(device_id) DO UPDATE SET
            token_hash = excluded.token_hash,
            last_login = excluded.last_login
        """,
        (normalized, hash_token(token), timestamp, timestamp),
    )
    return token


def login_device(device_id: str) -> str:
    """设备登录并轮换 Token；未注册设备返回 1002。

    Args:
        device_id: 客户端设备唯一标识。

    Returns:
        新 Token 明文，客户端必须用登录响应中的 Token 覆盖本地旧 Token。
    """
    normalized = normalize_device_id(device_id)
    db = get_db()
    row = db.execute(
        "SELECT device_id FROM devices WHERE device_id = ?", (normalized,)
    ).fetchone()
    if row is None:
        raise ApiError(CODE_UNAUTHORIZED, "设备未注册")

    token = new_token()
    db.execute(
        "UPDATE devices SET token_hash = ?, last_login = ? WHERE device_id = ?",
        (hash_token(token), now_ts(), normalized),
    )
    return token


def validate_token(token: str) -> Optional[str]:
    """校验 Token 并返回绑定的 device_id；无效返回 None。"""
    if not isinstance(token, str) or not token:
        return None
    db = get_db()
    row = db.execute(
        "SELECT device_id FROM devices WHERE token_hash = ?", (hash_token(token),)
    ).fetchone()
    return None if row is None else str(row["device_id"])


def get_device_row(device_id: str) -> Optional[sqlite3.Row]:
    """查询设备记录，供管理接口使用。"""
    return get_db().execute(
        "SELECT device_id, created_at, last_login FROM devices WHERE device_id = ?",
        (device_id,),
    ).fetchone()
