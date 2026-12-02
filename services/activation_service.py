"""激活码批量生成与兑换服务。

新版激活码必须存在于 activation_codes 表中才可兑换，服务端记录是唯一权威。
"""

from __future__ import annotations

from typing import Any, Dict, List

from config import PLANS
from db import get_db, transaction
from services.license_service import grant_license_in_tx
from utils import (
    CODE_CODE_INVALID,
    CODE_CODE_USED,
    CODE_PARAM,
    ApiError,
    build_activation_code,
    normalize_device_id,
    now_ts,
    validate_plan,
)


def generate_codes(plan_type: str, count: int, batch: str = "") -> List[str]:
    """批量生成激活码并写入数据库。

    Args:
        plan_type: W/M/Y。
        count: 生成数量，范围 1-10000。
        batch: 批次备注，便于后续管理。

    Returns:
        本次生成的激活码明文列表。
    """
    normalized_type = validate_plan(plan_type, PLANS)
    try:
        quantity = int(count)
    except (TypeError, ValueError):
        raise ApiError(CODE_PARAM, "count 必须是整数")
    if not (1 <= quantity <= 10000):
        raise ApiError(CODE_PARAM, "count 必须在 1 到 10000 之间")
    if not isinstance(batch, str) or len(batch) > 64:
        raise ApiError(CODE_PARAM, "batch 参数错误")

    plan = PLANS[normalized_type]
    timestamp = now_ts()
    result: List[str] = []
    with transaction() as db:
        for _ in range(quantity):
            code = build_activation_code(normalized_type, timestamp)
            # 极低概率碰撞时重新生成，最多尝试 20 次
            for _attempt in range(20):
                cursor = db.execute(
                    """
                    INSERT OR IGNORE INTO activation_codes
                        (code, type, days, batch, used_by, used_at, created_at)
                    VALUES (?, ?, ?, ?, NULL, NULL, ?)
                    """,
                    (code, normalized_type, plan["days"], batch, timestamp),
                )
                if cursor.rowcount == 1:
                    break
                code = build_activation_code(normalized_type, timestamp)
            else:
                raise ApiError(2001, "激活码生成失败，请重试")
            result.append(code)
    return result


def redeem_code(device_id: str, code: str) -> Dict[str, Any]:
    """兑换激活码，成功后叠加授权。

    Args:
        device_id: 目标设备。
        code: 激活码明文。

    Returns:
        最新 license 视图。

    Raises:
        ApiError: 1003 激活码无效 / 1004 激活码已使用。
    """
    normalized_device = normalize_device_id(device_id)
    if not isinstance(code, str) or not code.strip():
        raise ApiError(CODE_PARAM, "code 参数错误")
    normalized_code = code.strip().upper()

    with transaction() as db:
        row = db.execute(
            "SELECT code, type, days, used_by FROM activation_codes WHERE code = ?",
            (normalized_code,),
        ).fetchone()
        if row is None:
            raise ApiError(CODE_CODE_INVALID, "激活码无效")
        if row["used_by"] is not None:
            raise ApiError(CODE_CODE_USED, "激活码已使用")

        updated = db.execute(
            """
            UPDATE activation_codes
            SET used_by = ?, used_at = ?
            WHERE code = ? AND used_by IS NULL
            """,
            (normalized_device, now_ts(), normalized_code),
        )
        if updated.rowcount != 1:
            raise ApiError(CODE_CODE_USED, "激活码已使用")

        return grant_license_in_tx(
            db,
            normalized_device,
            str(row["type"]),
            int(row["days"]),
            "activation",
            "",
        )


def get_code_stats() -> Dict[str, int]:
    """统计激活码使用情况，供管理接口使用。"""
    db = get_db()
    row = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN used_by IS NOT NULL THEN 1 ELSE 0 END) AS used
        FROM activation_codes
        """
    ).fetchone()
    return {"total": int(row["total"] or 0), "used": int(row["used"] or 0)}
