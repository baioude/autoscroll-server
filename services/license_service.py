"""授权查询、发放与有效期叠加服务。

叠加规则：new_expire = max(now, 当前有效到期时间) + days * 86400。
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from db import get_db, transaction
from utils import now_ts


def get_latest_license_row(device_id: str) -> Optional[sqlite3.Row]:
    """取该设备到期时间最晚的一条授权记录。"""
    return get_db().execute(
        """
        SELECT id, device_id, type, expire_at, source, order_no, created_at
        FROM licenses
        WHERE device_id = ?
        ORDER BY expire_at DESC, id DESC
        LIMIT 1
        """,
        (device_id,),
    ).fetchone()


def build_license_view(row: Optional[sqlite3.Row]) -> Dict[str, Any]:
    """把授权记录转换为 App 端契约要求的 license 结构。"""
    timestamp = now_ts()
    if row is None:
        return {
            "valid": False,
            "type": None,
            "expire_at": 0,
            "server_time": timestamp,
        }
    expire_at = int(row["expire_at"])
    return {
        "valid": expire_at > timestamp,
        "type": str(row["type"]),
        "expire_at": expire_at,
        "server_time": timestamp,
    }


def get_license(device_id: str) -> Dict[str, Any]:
    """查询设备当前授权状态。"""
    return build_license_view(get_latest_license_row(device_id))


def grant_license_in_tx(db: sqlite3.Connection, device_id: str, plan_type: str,
                        days: int, source: str, order_no: str = "") -> Dict[str, Any]:
    """在已有事务内发放授权，不自行开启事务。

    Args:
        db: 调用方事务中的连接。
        device_id: 目标设备。
        plan_type: W/M/Y。
        days: 授权天数。
        source: 来源，如 activation / wechat / alipay。
        order_no: 关联订单号，激活码发放时可为空字符串。

    Returns:
        发放后的最新 license 视图。
    """
    timestamp = now_ts()
    row = db.execute(
        """
        SELECT expire_at FROM licenses
        WHERE device_id = ?
        ORDER BY expire_at DESC, id DESC
        LIMIT 1
        """,
        (device_id,),
    ).fetchone()
    base = timestamp
    if row is not None:
        base = max(base, int(row["expire_at"]))
    expire_at = base + int(days) * 86400

    db.execute(
        """
        INSERT INTO licenses (device_id, type, expire_at, source, order_no, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (device_id, plan_type, expire_at, source, order_no or None, timestamp),
    )
    return {
        "valid": True,
        "type": plan_type,
        "expire_at": expire_at,
        "server_time": timestamp,
    }


def grant_license(device_id: str, plan_type: str, days: int, source: str,
                  order_no: str = "") -> Dict[str, Any]:
    """独立事务发放授权（用于激活码兑换等场景）。"""
    with transaction() as db:
        return grant_license_in_tx(db, device_id, plan_type, days, source, order_no)
