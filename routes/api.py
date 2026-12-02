"""全部 API 路由与统一响应封装。

成功响应形如 {"code": 0, ...}，失败响应形如 {"code": 1001, "msg": "..."}。
支付回调由支付服务商发起，使用表单或 JSON，不走 Bearer Token 鉴权。
"""

from __future__ import annotations

import io
import secrets
from functools import wraps
from typing import Any, Callable, Dict

from flask import Blueprint, Response, current_app, g, jsonify, request

from config import PLANS
from services import (
    activation_service,
    alipay_pay,
    auth_service,
    license_service,
    order_service,
    wechat_pay,
)
from utils import CODE_PARAM, CODE_UNAUTHORIZED, ApiError, normalize_device_id

api = Blueprint("api", __name__)


def ok(**fields: Any) -> Response:
    """构造成功响应，code 固定放在最前面。"""
    payload: Dict[str, Any] = {"code": 0}
    payload.update(fields)
    return jsonify(payload)


def fail(code: int, msg: str = "") -> Response:
    """构造失败响应。"""
    return jsonify({"code": code, "msg": msg or ApiError(code).msg})


def _bearer_token() -> str:
    """从 Authorization 头中提取 Bearer Token。"""
    header = request.headers.get("Authorization", "")
    if header.startswith("Bearer "):
        return header[7:].strip()
    return ""


def require_token(view: Callable[..., Response]) -> Callable[..., Response]:
    """要求有效 Bearer Token，并把绑定的 device_id 写入 flask.g。"""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Response:
        token = _bearer_token()
        device_id = auth_service.validate_token(token) if token else ""
        if not device_id:
            raise ApiError(CODE_UNAUTHORIZED)
        g.auth_device_id = device_id
        return view(*args, **kwargs)

    return wrapper


def optional_token(view: Callable[..., Response]) -> Callable[..., Response]:
    """公开接口：无 Token 放行；携带无效 Token 时返回 1002。"""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Response:
        token = _bearer_token()
        if token:
            device_id = auth_service.validate_token(token)
            if not device_id:
                raise ApiError(CODE_UNAUTHORIZED)
            g.auth_device_id = device_id
        return view(*args, **kwargs)

    return wrapper


def require_admin(view: Callable[..., Response]) -> Callable[..., Response]:
    """管理接口鉴权，支持 Authorization: Bearer 或 X-Admin-Token。"""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Response:
        expected = current_app.config.get("ADMIN_TOKEN", "")
        supplied = request.headers.get("X-Admin-Token") or _bearer_token()
        if not expected or not supplied or not secrets.compare_digest(str(expected), str(supplied)):
            raise ApiError(CODE_UNAUTHORIZED)
        return view(*args, **kwargs)

    return wrapper


def _json_body() -> Dict[str, Any]:
    """读取并校验 JSON 请求体。"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(CODE_PARAM, "请求体必须是 JSON 对象")
    return data


def _bound_device(data: Dict[str, Any]) -> str:
    """校验请求体 device_id 与 Token 绑定设备一致。"""
    device_id = normalize_device_id(data.get("device_id"))
    if device_id != g.auth_device_id:
        raise ApiError(CODE_UNAUTHORIZED, "token 与 device_id 不匹配")
    return device_id


def _plain(text: str) -> Response:
    """支付宝回调要求的纯文本应答。"""
    return Response(text, status=200, mimetype="text/plain")


# ---------------------------------------------------------------------------
# 认证
# ---------------------------------------------------------------------------
@api.post("/auth/register")
def auth_register() -> Response:
    """注册设备并签发 Token。"""
    data = _json_body()
    device_id = normalize_device_id(data.get("device_id"))
    token = auth_service.register_device(
        device_id, data.get("platform", "android"), data.get("app_version", "")
    )
    return ok(token=token, device_id=device_id)


@api.post("/auth/login")
def auth_login() -> Response:
    """设备登录，返回新 Token 与当前授权。"""
    data = _json_body()
    device_id = normalize_device_id(data.get("device_id"))
    token = auth_service.login_device(device_id)
    return ok(token=token, license=license_service.get_license(device_id))


# ---------------------------------------------------------------------------
# 授权与激活码
# ---------------------------------------------------------------------------
@api.post("/license/verify")
@require_token
def license_verify() -> Response:
    """查询授权，返回的 server_time 为 App 判断到期的唯一依据。"""
    device_id = _bound_device(_json_body())
    return ok(license=license_service.get_license(device_id))


@api.post("/activation/redeem")
@require_token
def activation_redeem() -> Response:
    """兑换激活码并叠加授权。"""
    data = _json_body()
    device_id = _bound_device(data)
    code = data.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ApiError(CODE_PARAM, "code 参数错误")
    return ok(license=activation_service.redeem_code(device_id, code))


# ---------------------------------------------------------------------------
# 订单
# ---------------------------------------------------------------------------
@api.post("/order/create")
@require_token
def order_create() -> Response:
    """创建支付订单。"""
    data = _json_body()
    device_id = _bound_device(data)
    result = order_service.create_order(
        device_id, data.get("plan"), data.get("channel")
    )
    return ok(**result)


@api.get("/order/status")
@require_token
def order_status() -> Response:
    """查询订单状态与当前授权。"""
    query_device = request.args.get("device_id", "")
    device_id = normalize_device_id(query_device)
    if device_id != g.auth_device_id:
        raise ApiError(CODE_UNAUTHORIZED, "token 与 device_id 不匹配")
    order_no = request.args.get("order_no", "")
    result = order_service.get_order_status(device_id, order_no)
    return ok(**result)


@api.get("/order/qrcode")
@require_token
def order_qrcode() -> Response:
    """生成待支付订单的二维码 PNG 图片。

    成功时直接返回 image/png 二进制；订单异常时由全局错误处理器返回 JSON
    （code 1005 / 1006 / 2001），App 按 Content-Type 区分即可。
    """
    query_device = request.args.get("device_id", "")
    device_id = normalize_device_id(query_device)
    if device_id != g.auth_device_id:
        raise ApiError(CODE_UNAUTHORIZED, "token 与 device_id 不匹配")
    order_no = request.args.get("order_no", "")
    channel, pay_link = order_service.get_pay_link(device_id, order_no)

    # 延迟导入：未安装 qrcode[pil] 时只影响本接口，不影响其它业务接口
    try:
        import qrcode
    except ImportError as exc:  # pragma: no cover - 部署环境缺依赖时触发
        current_app.logger.exception("二维码依赖未安装，请执行 pip install 'qrcode[pil]'")
        raise ApiError(2001, "二维码依赖未安装") from exc

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(pay_link)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    current_app.logger.info("订单 %s（%s）二维码图片已生成", order_no, channel)
    return Response(
        buffer.getvalue(),
        mimetype="image/png",
        headers={"Cache-Control": "no-store"},
    )


# ---------------------------------------------------------------------------
# 支付回调
# ---------------------------------------------------------------------------
@api.post("/pay/wechat/notify")
def wechat_notify() -> Response:
    """微信支付 V3 回调：SDK 验签 + AES-GCM 解密后再处理订单。"""
    # request.headers 必须原样传给 SDK，不要预先转成 dict（会破坏大小写不敏感语义）
    result = wechat_pay.verify_and_decrypt(request.headers, request.get_data())
    if result is None:
        current_app.logger.warning("微信支付回调验签失败，拒绝发放授权")
        return jsonify(wechat_pay.NOTIFY_FAIL)

    info = wechat_pay.extract_payment_info(result)
    if info is None:
        # 非交易成功事件（如退款通知）按规范确认接收，不作授权处理
        return jsonify(wechat_pay.NOTIFY_SUCCESS)

    outcome = order_service.process_payment_callback(
        order_no=info["order_no"],
        amount_fen=info["amount_fen"],
        channel="wechat",
        transaction_id=info["transaction_id"],
        event_id=info["event_id"],
        payload=result,
    )
    if not outcome["ok"]:
        current_app.logger.warning("微信支付回调处理失败：%s", outcome["reason"])
        return jsonify(wechat_pay.NOTIFY_FAIL)
    return jsonify(wechat_pay.NOTIFY_SUCCESS)


@api.post("/pay/alipay/notify")
def alipay_notify() -> Response:
    """支付宝异步通知：RSA2 验签后再处理订单。"""
    data = request.form.to_dict()
    if not data:
        body = request.get_json(silent=True)
        data = dict(body) if isinstance(body, dict) else {}
    signature = str(data.pop("sign", "") or "")

    if not alipay_pay.verify_callback(data, signature):
        current_app.logger.warning("支付宝回调验签失败，拒绝发放授权")
        return _plain("failure")

    info = alipay_pay.extract_payment_info(data)
    if info is None:
        return _plain("success")

    outcome = order_service.process_payment_callback(
        order_no=info["order_no"],
        amount_fen=info["amount_fen"],
        channel="alipay",
        transaction_id=info["transaction_id"],
        event_id=info["event_id"],
        payload=data,
    )
    if not outcome["ok"]:
        current_app.logger.warning("支付宝回调处理失败：%s", outcome["reason"])
        return _plain("failure")
    return _plain("success")


# ---------------------------------------------------------------------------
# 公开信息
# ---------------------------------------------------------------------------
@api.get("/plans")
@optional_token
def plans() -> Response:
    """返回服务端权威档位配置。"""
    return ok(plans=[PLANS[key] for key in ("W", "M", "Y")])


@api.get("/health")
def health() -> Response:
    """部署健康检查，无需鉴权。"""
    return ok(status="ok")


# ---------------------------------------------------------------------------
# 管理接口（仅 ADMIN_TOKEN）
# ---------------------------------------------------------------------------
@api.post("/admin/codes/generate")
@require_admin
def admin_generate_codes() -> Response:
    """批量生成激活码。请求：{"type":"M","count":100,"batch":"..."}。"""
    data = _json_body()
    codes = activation_service.generate_codes(
        data.get("type"), data.get("count", 1), data.get("batch", "")
    )
    return ok(count=len(codes), codes=codes, batch=str(data.get("batch", "")))


@api.get("/admin/orders")
@require_admin
def admin_orders() -> Response:
    """查询订单列表，支持 status 与 limit 查询参数。"""
    raw_limit = request.args.get("limit", "100")
    try:
        limit = int(raw_limit)
    except ValueError:
        raise ApiError(CODE_PARAM, "limit 参数错误")
    status = request.args.get("status", "")
    rows = order_service.list_orders(status, limit)
    orders = [dict(row) for row in rows]
    return ok(count=len(orders), orders=orders)
