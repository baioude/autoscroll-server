"""支付宝当面付：precreate 下单与 RSA2 异步通知验签。

SDK：python-alipay-sdk
官方文档：
  当面付 precreate https://opendocs.alipay.com/open/01g6qm
  异步通知验签     https://opendocs.alipay.com/open/200/x1oxb6

按官方 SDK 文档核对：alipay.verify(data, signature) 中 data 为去掉 sign
字段后的参数字典，sign_type 保留在 data 中；验签失败返回 False。
如 SDK 版本函数签名不同，请按上述官方文档调整。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from flask import current_app, g

from utils import fen_to_yuan, yuan_to_fen


def _read_key_file(path: str) -> str:
    """读取应用私钥/支付宝公钥 PEM 文件内容。"""
    if not path:
        return ""
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise RuntimeError(f"支付宝密钥文件不存在：{file_path}")
    return file_path.read_text(encoding="utf-8").strip()


def get_alipay() -> Any:
    """构造并缓存支付宝 SDK 客户端，配置不全时抛 RuntimeError。

    沙箱联调必须置 ``ALIPAY_SANDBOX=1``（.env），否则 ``debug`` 仍为 False，
    请求会打到生产网关 https://openapi.alipay.com/gateway.do：即便填了沙箱
    APPID 与沙箱密钥，也会出现「沙箱单下不出来」或误连生产。上线必须改回 0。

    关于网关与官方新沙箱域名（按官方 SDK 文档核对，本机未安装 SDK 无法验证）：

    * 按 python-alipay-sdk 文档，``AliPay(..., debug=True)`` 使用其内置沙箱域名
      ``https://openapi.alipaydev.com/gateway.do``；支付宝官方当前公布的沙箱
      网关为 ``https://openapi-sandbox.dl.alipaydev.com/gateway.do``。两者是否
      等价、是否需要显式覆盖，**必须按实际安装的 SDK 版本核对**，不能凭猜测。
    * ``AliPay`` 构造函数是否支持「自定义网关」参数同样需按官方 SDK 文档核对。
      为避免传入不存在的参数导致初始化失败，本函数**不硬塞任何网关参数**：
      环境变量 ``ALIPAY_GATEWAY`` 仅作显式声明与后续核对用，不会自动传给 SDK。
      如确需覆盖，请先核对 SDK 源码/文档后自行调整，切勿编造构造参数。

    参考：
      python-alipay-sdk  https://github.com/fzlee/alipay
      当面付 precreate    https://opendocs.alipay.com/open/01g6qm
      异步通知验签        https://opendocs.alipay.com/open/200/x1oxb6
    """
    if "alipay_client" in g:
        return g.alipay_client

    try:
        from alipay import AliPay
    except ImportError as exc:  # pragma: no cover - 仅部署环境触发
        raise RuntimeError(
            "未安装 python-alipay-sdk，请执行 pip install -r requirements.txt"
        ) from exc

    config = current_app.config
    required = (
        "ALIPAY_APPID",
        "ALIPAY_PRIVATE_KEY_PATH",
        "ALIPAY_PUBLIC_KEY_PATH",
    )
    missing = [key for key in required if not config.get(key)]
    if missing:
        raise RuntimeError("支付宝配置不完整，缺少：" + ", ".join(missing))

    g.alipay_client = AliPay(
        appid=config["ALIPAY_APPID"],
        app_notify_url=config.get("ALIPAY_NOTIFY_URL", ""),
        app_private_key_string=_read_key_file(config["ALIPAY_PRIVATE_KEY_PATH"]),
        alipay_public_key_string=_read_key_file(config["ALIPAY_PUBLIC_KEY_PATH"]),
        sign_type="RSA2",
        # 沙箱开关：切勿写死 False。沙箱联调必须 ALIPAY_SANDBOX=1，详见本函数 docstring。
        debug=bool(config.get("ALIPAY_SANDBOX", False)),
    )
    return g.alipay_client


def create_precreate_order(order_no: str, amount_fen: int, subject: str) -> str:
    """创建当面付预下单订单，返回支付宝二维码链接。

    Args:
        order_no: 商户订单号。
        amount_fen: 订单金额（分）。
        subject: 订单标题。

    Returns:
        qr_code（支付宝二维码链接）。
    """
    order_string = get_alipay().api_alipay_trade_precreate(
        out_trade_no=order_no,
        total_amount=fen_to_yuan(amount_fen),
        subject=subject,
    )
    if isinstance(order_string, (bytes, bytearray)):
        order_string = order_string.decode("utf-8")
    try:
        payload = json.loads(order_string) if isinstance(order_string, str) else dict(order_string)
    except (ValueError, TypeError) as exc:
        raise RuntimeError(f"支付宝下单返回解析失败：{order_string}") from exc

    if payload.get("code") != "10000":
        raise RuntimeError(
            f"支付宝下单失败：code={payload.get('code')}, msg={payload.get('msg')}"
        )
    qr_code = payload.get("qr_code")
    if not qr_code:
        raise RuntimeError("支付宝下单未返回 qr_code")
    return str(qr_code)


def verify_callback(data: Dict[str, Any], signature: str) -> bool:
    """RSA2 验签；失败返回 False。

    按官方 SDK 文档核对：调用方需先从回调参数中移除 sign 字段。
    """
    if not data or not signature:
        return False
    try:
        payload = dict(data)
        payload.pop("sign", None)
        return bool(get_alipay().verify(payload, str(signature)))
    except Exception:  # noqa: BLE001 - 任何验签异常都不得发授权
        current_app.logger.exception("支付宝回调验签失败")
        return False


def extract_payment_info(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """从已验签的回调参数中提取订单与金额信息。"""
    trade_status = str(data.get("trade_status") or "")
    if trade_status not in {"TRADE_SUCCESS", "TRADE_FINISHED"}:
        return None

    order_no = str(data.get("out_trade_no") or "")
    if not order_no:
        return None
    trade_no = str(data.get("trade_no") or order_no)
    notify_time = str(data.get("notify_time") or "")
    event_id = f"ali-{trade_no}-{notify_time}" if notify_time else f"ali-{trade_no}"

    amount_fen = yuan_to_fen(data.get("total_amount"))
    if amount_fen is None:
        return None
    return {
        "event_id": event_id,
        "order_no": order_no,
        "amount_fen": amount_fen,
        "transaction_id": trade_no,
    }
