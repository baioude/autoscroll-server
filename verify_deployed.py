"""部署后一键验证授权服务（只用标准库，无需安装依赖）。

用法：
    python verify_deployed.py https://autoscroll-license.onrender.com

依次验证 App 直连、Bearer 鉴权、档位、注册/授权回环、下载页与内置安装包，
正好覆盖之前「免费分享链接」时代三个绕不过去的问题。
本机自测也可传 http://127.0.0.1:端口。
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.error
import urllib.request as u

EXPECT_SHA = "d177c5942478b5f113355a8d09a424a382a0c448606888fab7b9f509cae5a039"
EXPECT_SIZE = 880799
DEVICE = "verify-deployed-2026"


def call(base: str, method: str, path: str, body=None, token: str = "", timeout: int = 60):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    req = u.Request(base + path, data=data, headers=headers, method=method)
    try:
        with u.urlopen(req, timeout=timeout) as f:
            return f.status, f.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:  # noqa: BLE001
        return "ERR", repr(e).encode()


def main() -> int:
    if len(sys.argv) != 2:
        print("用法: python verify_deployed.py https://你的服务.onrender.com")
        return 2
    base = sys.argv[1].strip().rstrip("/")
    if not (base.startswith("https://") or base.startswith("http://")):
        print("地址必须以 https:// 开头（本机自测可用 http://）")
        return 2

    results = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append(ok)
        print(("PASS  " if ok else "FAIL  ") + name + ((" | " + detail) if detail else ""))

    # Render 免费层会休眠，首次访问可能冷启动 30-60 秒，先预热
    health_ok = False
    last = ("", b"")
    for attempt in range(3):
        last = call(base, "GET", "/api/health")
        if last[0] == 200 and b'"code":0' in last[1]:
            health_ok = True
            break
        print("  health 第 %d 次未就绪（免费层冷启动可能要 30-60 秒），3 秒后重试..." % (attempt + 1))
        time.sleep(3)
    check("1 /api/health 健康检查", health_ok,
          last[1].decode("utf-8", "ignore")[:80] if health_ok else str(last[0]))
    if not health_ok:
        print("\n服务未就绪，后续检查跳过。")
        return 1

    s, b = call(base, "GET", "/api/plans")
    try:
        plans = json.loads(b).get("plans", [])
        ok = s == 200 and len(plans) == 3 and [p["amount_fen"] for p in plans] == [50, 150, 1000]
    except Exception:  # noqa: BLE001
        ok = False
    check("2 /api/plans 不带 token 返回三档", ok, b.decode("utf-8", "ignore")[:100])

    s, b = call(base, "POST", "/api/auth/register",
                {"device_id": DEVICE, "platform": "android", "app_version": "1.3.0"})
    try:
        token = json.loads(b).get("token", "")
    except Exception:  # noqa: BLE001
        token = ""
    check("3 /api/auth/register 注册设备", bool(token),
          "token 已签发" if token else b.decode("utf-8", "ignore")[:100])

    s, b = call(base, "POST", "/api/license/verify", {"device_id": DEVICE}, token=token)
    try:
        ok = s == 200 and json.loads(b).get("code") == 0
    except Exception:  # noqa: BLE001
        ok = False
    check("4 Authorization: Bearer 鉴权链路", ok,
          "关键项：App 能直连且请求头不被平台覆盖" if ok else b.decode("utf-8", "ignore")[:120])

    s, b = call(base, "GET", "/")
    txt = b.decode("utf-8", "ignore")
    check("5 下载页返回 v1.3.0 页面",
          s == 200 and "1.3.0" in txt and "const CONFIG" in txt, "%d bytes" % len(b))

    s, b = call(base, "GET", "/download/version.json")
    try:
        v = json.loads(b)
        ok = (v.get("available") is True
              and v.get("apk_url") == "/download/app.apk"
              and v.get("version") == "1.3.0")
    except Exception:  # noqa: BLE001
        ok = False
    check("6 version.json 指向同源安装包", ok, b.decode("utf-8", "ignore")[:120])

    s, b = call(base, "GET", "/download/app.apk")
    sha = hashlib.sha256(b).hexdigest()
    check("7 内置 APK 可下载且校验值一致",
          s == 200 and len(b) == EXPECT_SIZE and sha == EXPECT_SHA,
          "%d bytes / %s..." % (len(b), sha[:16]))

    s, b = call(base, "GET", "/api/admin/orders")
    check("8 管理接口未泄露（无 token 应 1002）", b'"code":1002' in b,
          b.decode("utf-8", "ignore")[:80])

    passed = sum(1 for x in results if x)
    print("\n结果：%d/%d PASS" % (passed, len(results)))
    if passed == len(results):
        print("全部通过。把域名发我，我来改 ServerConfig.API_BASE_URL 并重新打包发 v1.3.1。")
        return 0
    print("有失败项，把上面的输出发我，我来定位。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
