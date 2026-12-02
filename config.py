"""服务端配置模块。

所有敏感信息（商户号、密钥、证书、Admin Token）均从环境变量或项目根目录的
.env 文件读取，代码中不包含任何真实凭据。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv
except ImportError:  # 未安装 python-dotenv 时退化为纯环境变量读取
    def load_dotenv(*_args: Any, **_kwargs: Any) -> bool:
        """为空实现，保证无依赖环境下模块仍可导入。"""
        return False

load_dotenv(str(BASE_DIR / ".env"), override=False)


def _env(key: str, default: str = "") -> str:
    """读取字符串型环境变量。"""
    value = os.environ.get(key)
    return default if value is None else value


def _env_int(key: str, default: int) -> int:
    """读取整型环境变量，非法值回退到默认值。"""
    raw = os.environ.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_bool(key: str, default: bool = False) -> bool:
    """读取布尔型环境变量，支持 1/true/yes/on。"""
    raw = os.environ.get(key, "").strip().lower()
    if raw == "":
        return default
    return raw in {"1", "true", "yes", "on"}


# 收费档位：服务端唯一权威定义，接口 /api/plans 直接返回该结构
PLANS: Dict[str, Dict[str, Any]] = {
    "W": {"type": "W", "days": 7, "amount_fen": 50, "name": "周卡"},
    "M": {"type": "M", "days": 30, "amount_fen": 150, "name": "月卡"},
    "Y": {"type": "Y", "days": 365, "amount_fen": 1000, "name": "年卡"},
}


class Config:
    """生产环境基础配置。"""

    TESTING = False
    DEBUG = False

    SECRET_KEY = _env("SECRET_KEY", "dev-only-change-me")
    DATABASE = _env("DATABASE") or str(BASE_DIR / "data" / "autoscroll.db")
    ADMIN_TOKEN = _env("ADMIN_TOKEN")
    ORDER_EXPIRE_SECONDS = _env_int("ORDER_EXPIRE_SECONDS", 900)
    LOG_LEVEL = _env("LOG_LEVEL", "INFO")

    # 微信支付 V3
    WECHAT_APPID = _env("WECHAT_APPID")
    WECHAT_MCHID = _env("WECHAT_MCHID")
    WECHAT_API_V3_KEY = _env("WECHAT_API_V3_KEY")
    WECHAT_CERT_SERIAL_NO = _env("WECHAT_CERT_SERIAL_NO")
    WECHAT_PRIVATE_KEY_PATH = _env("WECHAT_PRIVATE_KEY_PATH")
    WECHAT_PLATFORM_CERT_PATH = _env("WECHAT_PLATFORM_CERT_PATH")
    WECHAT_NOTIFY_URL = _env("WECHAT_NOTIFY_URL")

    # 支付宝当面付
    ALIPAY_APPID = _env("ALIPAY_APPID")
    ALIPAY_PRIVATE_KEY_PATH = _env("ALIPAY_PRIVATE_KEY_PATH")
    ALIPAY_PUBLIC_KEY_PATH = _env("ALIPAY_PUBLIC_KEY_PATH")
    ALIPAY_NOTIFY_URL = _env("ALIPAY_NOTIFY_URL")
    # 沙箱联调开关：置 1 时 get_alipay() 把 debug=True 传给 python-alipay-sdk，
    # 请求走 SDK 内置沙箱网关；不置 1 时即便填了沙箱 APPID/密钥也会打到生产网关。
    # 上线必须改回 0。
    ALIPAY_SANDBOX = _env_bool("ALIPAY_SANDBOX", False)
    # 可选：显式声明目标网关地址。SDK 构造函数是否支持自定义网关参数需按官方
    # SDK 文档核对，当前 get_alipay() 不会把它硬塞给构造函数（避免编造参数）。
    ALIPAY_GATEWAY = _env("ALIPAY_GATEWAY")


class TestConfig(Config):
    """单元测试配置：内存数据库、固定 Admin Token。"""

    TESTING = True
    DEBUG = False
    DATABASE = ":memory:"
    ADMIN_TOKEN = "test-admin-token"
    ORDER_EXPIRE_SECONDS = 900
