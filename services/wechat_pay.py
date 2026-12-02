"""微信支付 V3：Native 扫码下单、回调验签与 AES-GCM 解密。

SDK：wechatpayv3（https://github.com/minibear2021/wechatpayv3）
官方文档：
  Native 下单 https://pay.weixin.qq.com/docs/merchant/apis/native-payment/direct/create.html
  支付回调   https://pay.weixin.qq.com/docs/merchant/apis/basic-payment/notifications/payment/notify.html
  签名验签   https://pay.weixin.qq.com/docs/merchant/development/interface-rules/signature-verification.html

说明：SDK 的 WeChatPay.callback(headers, body) 内部完成「平台证书验签 + AES-GCM
解密 resource」两步，验签失败会抛异常；本模块不允许异常穿透到授权发放流程。
如使用的 SDK 版本函数签名与此处不同，请按上述官方 SDK 文档核对后调整。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from flask import current_app, g
from werkzeug.datastructures import Headers

# 微信支付回调要求返回的固定报文
NOTIFY_SUCCESS: Dict[str, str] = {"code": "SUCCESS", "message": "成功"}
NOTIFY_FAIL: Dict[str, str] = {"code": "FAIL", "message": "失败"}


def _read_key_file(path: str) -> str:
    """读取私钥/证书 PEM 文件内容。"""
    if not path:
        return ""
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise RuntimeError(f"微信支付密钥文件不存在：{file_path}")
    return file_path.read_text(encoding="utf-8").strip()


def _load_platform_certs(path: str) -> Optional[Dict[str, str]]:
    """加载微信支付平台证书，返回 {证书序列号: PEM}。

    按官方 SDK 文档核对：wechatpayv3 支持传入 platform_certs 字典；
    未配置时 SDK 会自行下载并管理平台证书。
    """
    if not path:
        return None
    pem = _read_key_file(path)
    try:
        from cryptography import x509
    except ImportError:  # pragma: no cover - 依赖由 wechatpayv3 间接安装
        return None

    certs: Dict[str, str] = {}
    marker = "-----END CERTIFICATE-----"
    for part in pem.split(marker):
        block = part.strip()
        if "-----BEGIN CERTIFICATE-----" not in block:
            continue
        block += marker + "\n"
        try:
            certificate = x509.load_pem_x509_certificate(block.encode("utf-8"))
        except ValueError:
            continue
        serial = format(certificate.serial_number, "X")
        certs[serial] = block
    return certs or None


def get_wxpay() -> Any:
    """构造并缓存微信支付 SDK 客户端，配置不全时抛 RuntimeError。"""
    if "wxpay_client" in g:
        return g.wxpay_client

    try:
        from wechatpayv3 import WeChatPay, WeChatPayType
    except ImportError as exc:  # pragma: no cover - 仅部署环境触发
        raise RuntimeError("未安装 wechatpayv3，请执行 pip install -r requirements.txt") from exc

    config = current_app.config
    required = (
        "WECHAT_APPID",
        "WECHAT_MCHID",
        "WECHAT_API_V3_KEY",
        "WECHAT_CERT_SERIAL_NO",
        "WECHAT_PRIVATE_KEY_PATH",
    )
    missing = [key for key in required if not config.get(key)]
    if missing:
        raise RuntimeError("微信支付配置不完整，缺少：" + ", ".join(missing))

    kwargs: Dict[str, Any] = {
        "wechatpay_type": WeChatPayType.NATIVE,
        "mchid": config["WECHAT_MCHID"],
        "private_key": _read_key_file(config["WECHAT_PRIVATE_KEY_PATH"]),
        "cert_serial_no": config["WECHAT_CERT_SERIAL_NO"],
        "apiv3_key": config["WECHAT_API_V3_KEY"],
        "appid": config["WECHAT_APPID"],
        "notify_url": config.get("WECHAT_NOTIFY_URL", ""),
    }
    platform_certs = _load_platform_certs(config.get("WECHAT_PLATFORM_CERT_PATH", ""))
    if platform_certs:
        kwargs["platform_certs"] = platform_certs

    g.wxpay_client = WeChatPay(**kwargs)
    return g.wxpay_client


def create_native_order(order_no: str, amount_fen: int, subject: str,
                        expire_at: int) -> str:
    """创建 Native 扫码订单，返回微信支付二维码链接 code_url。

    Args:
        order_no: 商户订单号。
        amount_fen: 订单金额（分）。
        subject: 商品描述。
        expire_at: 订单过期时间戳，用于 time_expire 字段。

    Returns:
        code_url（weixin://wxpay/bizpayurl?pr=...），App 可据此生成二维码。
    """
    wxpay = get_wxpay()
    # time_expire 必须为北京时间 ISO8601 格式
    tz_cn = timezone(timedelta(hours=8))
    time_expire = datetime.fromtimestamp(expire_at, tz=tz_cn).strftime(
        "%Y-%m-%dT%H:%M:%S+08:00"
    )
    code, message = wxpay.pay(
        description=subject,
        out_trade_no=order_no,
        amount={"total": int(amount_fen)},
        time_expire=time_expire,
        # notify_url 已在客户端构造时设置，此处不再重复传入
    )
    if code not in (0, 200):
        raise RuntimeError(f"微信下单失败：code={code}, message={message}")

    payload: Any = message
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {"code_url": payload}
    if not isinstance(payload, dict):
        raise RuntimeError("微信下单返回格式异常")
    code_url = payload.get("code_url")
    if not code_url:
        raise RuntimeError("微信下单未返回 code_url")
    return str(code_url)


def _normalize_headers(headers: Any) -> Any:
    """仅对普通 dict 头做兼容转换，Flask/Werkzeug 头对象原样透传。

    HTTP 头大小写不敏感，SDK 内部按大小写不敏感方式读取 Wechatpay-Signature
    等签名头。Flask request.headers 是 EnvironHeaders（含 getlist），必须原样
    透传；普通 dict 大小写敏感，转成 werkzeug Headers 后才能得到同样的大小写
    不敏感行为。其它自定义映射对象不碰，避免误伤。
    """
    if isinstance(headers, Headers) or hasattr(headers, "getlist"):
        return headers
    if isinstance(headers, dict):
        return Headers(headers)
    return headers


def verify_and_decrypt(headers: Any, body: bytes) -> Optional[Dict[str, Any]]:
    """验证微信回调签名并解密 resource；失败返回 None。

    按官方 SDK 文档核对：WeChatPay.callback(headers, body) 成功时返回
    解密后的通知字典，包含 id / event_type / resource 等字段。官方示例为：
        result = wxpay.callback(request.headers, request.data)

    重要：Flask 的 request.headers 必须原样传入，绝不能先转成普通 dict。
    HTTP 头大小写不敏感，普通 dict 大小写敏感，转换后 SDK 可能读不到
    Wechatpay-Signature 等签名头，导致全部微信回调验签失败、用户付款后
    拿不到授权。普通 dict 入参由 _normalize_headers 做兼容转换。
    参考：https://github.com/minibear2021/wechatpayv3
    """
    try:
        result = get_wxpay().callback(_normalize_headers(headers), body)
    except Exception:  # noqa: BLE001 - 任何验签/解密异常都不得发授权
        current_app.logger.exception("微信支付回调验签或解密失败")
        return None
    return result if isinstance(result, dict) else None


def extract_payment_info(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """从解密后的回调报文中提取订单与金额信息。"""
    if result.get("event_type") != "TRANSACTION.SUCCESS":
        return None
    resource = result.get("resource")
    if not isinstance(resource, dict) or resource.get("trade_state") != "SUCCESS":
        return None
    amount = resource.get("amount")
    if not isinstance(amount, dict) or amount.get("total") is None:
        return None
    try:
        total = int(amount["total"])
    except (TypeError, ValueError):
        return None

    event_id = str(result.get("id") or "")
    order_no = str(resource.get("out_trade_no") or "")
    transaction_id = str(resource.get("transaction_id") or "")
    if not event_id:
        event_id = f"wx-{order_no}-{transaction_id}"
    if not order_no:
        return None
    return {
        "event_id": event_id,
        "order_no": order_no,
        "amount_fen": total,
        "transaction_id": transaction_id,
    }
