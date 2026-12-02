"""订单创建、状态查询与支付回调处理（状态机 pending -> paid / closed）。"""

from __future__ import annotations

import json
from typing import Any, Dict, Tuple

from flask import current_app

from config import PLANS
from db import get_db, transaction
from services import alipay_pay, wechat_pay
from services.license_service import get_license, grant_license_in_tx
from utils import (
    CODE_ORDER_NOT_FOUND,
    CODE_PAY_NOT_DONE,
    ApiError,
    generate_order_no,
    normalize_device_id,
    now_ts,
    validate_channel,
    validate_plan,
)


def create_order(device_id: str, plan: str, channel: str) -> Dict[str, Any]:
    """创建支付订单并向支付渠道预下单。

    Args:
        device_id: 设备标识。
        plan: W / M / Y。
        channel: wechat / alipay。

    Returns:
        包含 order_no / amount_fen / pay_url / qr_code / expire_at 的字典。
    """
    normalized_device = normalize_device_id(device_id)
    plan_type = validate_plan(plan, PLANS)
    channel_name = validate_channel(channel)
    plan_info = PLANS[plan_type]

    timestamp = now_ts()
    ttl = int(current_app.config.get("ORDER_EXPIRE_SECONDS", 900))
    expire_at = timestamp + max(60, ttl)
    order_no = generate_order_no(timestamp)

    with transaction() as db:
        for _attempt in range(10):
            cursor = db.execute(
                """
                INSERT OR IGNORE INTO orders
                    (order_no, device_id, plan, amount_fen, channel, status,
                     wx_transaction_id, alipay_trade_no, paid_at, created_at,
                     expire_at, pay_link)
                VALUES (?, ?, ?, ?, ?, 'pending', NULL, NULL, NULL, ?, ?, NULL)
                """,
                (
                    order_no,
                    normalized_device,
                    plan_type,
                    plan_info["amount_fen"],
                    channel_name,
                    timestamp,
                    expire_at,
                ),
            )
            if cursor.rowcount == 1:
                break
            order_no = generate_order_no(timestamp)
        else:
            raise ApiError(2001, "订单号生成失败")

    subject = f"自动滑动助手{plan_info['name']}"
    try:
        if channel_name == "wechat":
            qr_code = wechat_pay.create_native_order(
                order_no, plan_info["amount_fen"], subject, expire_at
            )
        else:
            qr_code = alipay_pay.create_precreate_order(
                order_no, plan_info["amount_fen"], subject
            )
    except Exception as exc:  # noqa: BLE001 - 支付渠道异常统一转 2001
        current_app.logger.exception("支付渠道下单失败：%s", exc)
        get_db().execute(
            "UPDATE orders SET status = 'closed' WHERE order_no = ? AND status = 'pending'",
            (order_no,),
        )
        raise ApiError(2001, "支付下单失败，请稍后重试") from exc

    # 持久化支付链接，供 GET /api/order/qrcode 生成二维码图片使用
    get_db().execute(
        "UPDATE orders SET pay_link = ? WHERE order_no = ?", (qr_code, order_no)
    )

    return {
        "order_no": order_no,
        "amount_fen": plan_info["amount_fen"],
        "pay_url": qr_code,
        "qr_code": qr_code,
        "expire_at": expire_at,
    }


def get_order_status(device_id: str, order_no: str) -> Dict[str, Any]:
    """查询订单状态；订单不存在返回 1005，未支付返回 1006 由路由层判断。"""
    normalized_device = normalize_device_id(device_id)
    if not isinstance(order_no, str) or not order_no.strip():
        raise ApiError(1001, "order_no 参数错误")

    db = get_db()
    row = db.execute(
        """
        SELECT order_no, device_id, plan, amount_fen, channel, status,
               wx_transaction_id, alipay_trade_no, paid_at, created_at, expire_at
        FROM orders WHERE order_no = ? AND device_id = ?
        """,
        (order_no.strip(), normalized_device),
    ).fetchone()
    if row is None:
        raise ApiError(CODE_ORDER_NOT_FOUND, "订单不存在")

    status = str(row["status"])
    if status == "pending" and now_ts() > int(row["expire_at"]):
        db.execute(
            "UPDATE orders SET status = 'closed' WHERE order_no = ? AND status = 'pending'",
            (row["order_no"],),
        )
        status = "closed"

    return {
        "status": status,
        "license": get_license(normalized_device),
    }


def get_pay_link(device_id: str, order_no: str) -> Tuple[str, str]:
    """查询待支付订单的支付链接，供二维码接口使用。

    Args:
        device_id: 设备标识，必须与订单所属设备一致。
        order_no: 商户订单号。

    Returns:
        (channel, pay_link)，channel 为 wechat / alipay，pay_link 为下单时返回
        的 code_url 或支付宝二维码链接。

    Raises:
        ApiError: 1005 订单不存在；1006 订单已支付/过期/链接不可用。
    """
    normalized_device = normalize_device_id(device_id)
    if not isinstance(order_no, str) or not order_no.strip():
        raise ApiError(1001, "order_no 参数错误")

    db = get_db()
    row = db.execute(
        """
        SELECT order_no, channel, status, expire_at, pay_link
        FROM orders WHERE order_no = ? AND device_id = ?
        """,
        (order_no.strip(), normalized_device),
    ).fetchone()
    if row is None:
        raise ApiError(CODE_ORDER_NOT_FOUND, "订单不存在")

    status = str(row["status"])
    if status == "paid":
        raise ApiError(CODE_PAY_NOT_DONE, "订单已支付，请勿重复付款")
    if status == "closed":
        raise ApiError(CODE_PAY_NOT_DONE, "订单已关闭，请重新下单")
    if now_ts() > int(row["expire_at"]):
        db.execute(
            "UPDATE orders SET status = 'closed' WHERE order_no = ? AND status = 'pending'",
            (row["order_no"],),
        )
        raise ApiError(CODE_PAY_NOT_DONE, "订单已过期，请重新下单")

    pay_link = row["pay_link"]
    if not pay_link:
        raise ApiError(CODE_PAY_NOT_DONE, "支付链接不可用，请重新下单")
    return str(row["channel"]), str(pay_link)


def process_payment_callback(
    order_no: str,
    amount_fen: int,
    channel: str,
    transaction_id: str,
    event_id: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """幂等处理支付回调：去重 -> 核对金额 -> 标记 paid -> 发放授权。

    全流程在同一 SQLite 事务中完成；验签已在路由层完成，本函数不做网络调用。

    Returns:
        处理结果字典，ok 表示回调可返回成功应答，reason 用于日志。
    """
    if not order_no or not event_id:
        return {"ok": False, "reason": "invalid_callback", "license": None}
    try:
        paid_amount = int(amount_fen)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "invalid_amount", "license": None}

    timestamp = now_ts()
    with transaction() as db:
        cursor = db.execute(
            """
            INSERT OR IGNORE INTO webhook_events (event_id, channel, payload, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                event_id,
                channel,
                json.dumps(payload, ensure_ascii=False, default=str),
                timestamp,
            ),
        )
        if cursor.rowcount == 0:
            return {"ok": True, "reason": "duplicate", "license": None}

        order = db.execute(
            """
            SELECT order_no, device_id, plan, amount_fen, status
            FROM orders WHERE order_no = ?
            """,
            (order_no,),
        ).fetchone()
        if order is None:
            return {"ok": False, "reason": "order_not_found", "license": None}

        if int(order["amount_fen"]) != paid_amount:
            current_app.logger.error(
                "支付金额不符：order=%s, expected=%s, actual=%s",
                order_no,
                order["amount_fen"],
                paid_amount,
            )
            return {"ok": False, "reason": "amount_mismatch", "license": None}

        if order["status"] == "paid":
            return {"ok": True, "reason": "already_paid", "license": None}
        if order["status"] != "pending":
            return {"ok": False, "reason": "order_not_pending", "license": None}

        if channel == "wechat":
            db.execute(
                "UPDATE orders SET status = 'paid', wx_transaction_id = ?, paid_at = ? "
                "WHERE order_no = ?",
                (transaction_id or None, timestamp, order_no),
            )
        else:
            db.execute(
                "UPDATE orders SET status = 'paid', alipay_trade_no = ?, paid_at = ? "
                "WHERE order_no = ?",
                (transaction_id or None, timestamp, order_no),
            )

        plan_info = PLANS.get(str(order["plan"]))
        if plan_info is None:
            return {"ok": False, "reason": "invalid_plan", "license": None}

        license_view = grant_license_in_tx(
            db,
            str(order["device_id"]),
            str(order["plan"]),
            int(plan_info["days"]),
            channel,
            order_no,
        )
        return {"ok": True, "reason": "granted", "license": license_view}


def get_order_row(order_no: str) -> Any:
    """查询单条订单（管理接口内部使用）。"""
    return get_db().execute(
        "SELECT * FROM orders WHERE order_no = ?", (order_no,)
    ).fetchone()


def require_paid(order_no: str, device_id: str) -> None:
    """校验订单已支付且属于指定设备，否则抛 1006。"""
    row = get_db().execute(
        "SELECT status FROM orders WHERE order_no = ? AND device_id = ?",
        (order_no, device_id),
    ).fetchone()
    if row is None or row["status"] != "paid":
        raise ApiError(CODE_PAY_NOT_DONE, "支付未完成")


def list_orders(status: str = "", limit: int = 100) -> Any:
    """列出订单，供管理接口使用。"""
    limit = max(1, min(int(limit or 100), 500))
    db = get_db()
    if status:
        return db.execute(
            "SELECT * FROM orders WHERE status = ? ORDER BY created_at DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    return db.execute(
        "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
