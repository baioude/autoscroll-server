"""通用工具：时间、随机码、哈希、错误封装与金额换算。"""

from __future__ import annotations

import hashlib
import secrets
import string
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional

# 统一错误码
CODE_OK = 0
CODE_PARAM = 1001
CODE_UNAUTHORIZED = 1002
CODE_CODE_INVALID = 1003
CODE_CODE_USED = 1004
CODE_ORDER_NOT_FOUND = 1005
CODE_PAY_NOT_DONE = 1006
CODE_SERVER_ERROR = 2001

ERROR_MESSAGES: Dict[int, str] = {
    CODE_PARAM: "参数错误",
    CODE_UNAUTHORIZED: "未授权或token失效",
    CODE_CODE_INVALID: "激活码无效",
    CODE_CODE_USED: "激活码已使用",
    CODE_ORDER_NOT_FOUND: "订单不存在",
    CODE_PAY_NOT_DONE: "支付未完成",
    CODE_SERVER_ERROR: "服务器错误",
}


class ApiError(Exception):
    """业务异常，由 app.py 的统一错误处理器转换为 JSON 响应。"""

    def __init__(self, code: int, msg: str = "") -> None:
        self.code = int(code)
        self.msg = msg or ERROR_MESSAGES.get(self.code, "请求失败")
        super().__init__(self.msg)


def now_ts() -> int:
    """返回当前 Unix 秒级时间戳，服务端时间为授权唯一权威。"""
    return int(time.time())


def new_token() -> str:
    """生成不可预测的 API Token（URL 安全字符串）。"""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """对 Token 做 SHA-256，数据库只保存哈希值。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_code_suffix(length: int = 6) -> str:
    """生成大写字母+数字组成的随机后缀。"""
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def build_activation_code(plan_type: str, created_at: Optional[int] = None,
                          suffix: Optional[str] = None) -> str:
    """生成激活码，格式 AS-<W|M|Y>-<YYYYMMDD>-<6位大写>。

    示例：AS-M-20261231-A7K2Q9
    """
    stamp = datetime.fromtimestamp(created_at if created_at is not None else now_ts())
    date_part = stamp.strftime("%Y%m%d")
    tail = suffix if suffix is not None else generate_code_suffix(6)
    return f"AS-{plan_type}-{date_part}-{tail}"


def generate_order_no(created_at: Optional[int] = None) -> str:
    """生成订单号：AS + 14 位时间 + 8 位随机串。"""
    stamp = datetime.fromtimestamp(created_at if created_at is not None else now_ts())
    time_part = stamp.strftime("%Y%m%d%H%M%S")
    return f"AS{time_part}{generate_code_suffix(8)}"


def normalize_device_id(value: Any) -> str:
    """校验并规范化 device_id，非法时抛出 1001。"""
    if not isinstance(value, str):
        raise ApiError(CODE_PARAM, "device_id 必须为字符串")
    device_id = value.strip()
    if not (1 <= len(device_id) <= 128):
        raise ApiError(CODE_PARAM, "device_id 长度必须在 1 到 128 之间")
    return device_id


def validate_plan(value: Any, plans: Dict[str, Dict[str, Any]]) -> str:
    """校验档位，合法返回 W/M/Y，否则抛出 1001。"""
    if not isinstance(value, str) or value not in plans:
        raise ApiError(CODE_PARAM, "plan 必须是 W、M 或 Y")
    return value


def validate_channel(value: Any) -> str:
    """校验支付渠道，合法返回 wechat/alipay，否则抛出 1001。"""
    if not isinstance(value, str) or value not in {"wechat", "alipay"}:
        raise ApiError(CODE_PARAM, "channel 必须是 wechat 或 alipay")
    return value


def fen_to_yuan(fen: int) -> str:
    """分转元字符串，避免浮点数精度问题（例如 50 分 -> '0.50'）。"""
    amount = (Decimal(int(fen)) / Decimal(100)).quantize(Decimal("0.01"))
    return format(amount, "f")


def yuan_to_fen(value: Any) -> Optional[int]:
    """支付回调中的元字符串转分；无法解析时返回 None。"""
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if amount < 0:
        return None
    return int((amount * 100).quantize(Decimal("1")))
