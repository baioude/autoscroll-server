"""下载页与 APK 托管蓝图（增量新增，不影响既有 ``/api/*`` 契约）。

设计要点：

* 所有路径都基于 ``__file__`` 用 :mod:`os.path` 计算，不写死绝对路径，Windows / Linux 通用。
* 蓝图不声明 ``static_folder``，因此不会与 ``Flask(__name__)`` 自带的 ``/static`` 路由冲突。
* 只暴露固定路由，不开放目录列表，不把任何用户输入拼进文件路径；APK 文件名是常量。
* ``/download/version.json`` 在文件缺失/损坏时返回 **200 + available=false**，绝不返回 404，
  避免被 ``app.py`` 的全局 JSON 404 handler 吞掉（该 handler 会返回 ``{"code":..., "msg":"接口不存在"}``）。
* ``/download/app.apk`` 文件缺失时返回中文 HTML 提示页（200），不抛 500、不回退全局 JSON 404。
"""

from __future__ import annotations

import json
import os
from html import escape
from typing import Any, Dict

from flask import Blueprint, Response, jsonify, send_from_directory

# 无 url_prefix 注册，路由直接挂在根路径；不指定 static_folder，避免 /static 冲突
download_bp = Blueprint("download", __name__)

_ROUTES_DIR = os.path.dirname(os.path.abspath(__file__))
_SERVER_DIR = os.path.dirname(_ROUTES_DIR)
WEB_DIR = os.path.normpath(os.path.join(_SERVER_DIR, "web"))
APK_DIR = os.path.join(WEB_DIR, "apk")

INDEX_FILE = os.path.join(WEB_DIR, "index.html")
VERSION_FILE = os.path.join(APK_DIR, "version.json")
APK_FILE = os.path.join(APK_DIR, "app.apk")

APK_DOWNLOAD_NAME = "autoscroll-v1.2.0.apk"
APK_MIMETYPE = "application/vnd.android.package-archive"

# version.json 的默认响应：字段固定、available=false，前端据此判定「安装包暂未上传」
_EMPTY_VERSION: Dict[str, Any] = {
    "available": False,
    "apk_url": "",
    "version": "",
    "updated_at": "",
    "sha256": "",
    "size": "",
}


def _hint_page(title: str, message: str) -> Response:
    """返回中文 HTML 提示页（HTTP 200），刻意避开全局 JSON 404 处理器。

    Args:
        title: 页面标题（会做 HTML 转义）。
        message: 面向用户的中文说明（会做 HTML 转义）。

    Returns:
        ``text/html; charset=utf-8`` 的 Flask 响应，状态码 200。
    """
    safe_title = escape(title)
    safe_message = escape(message)
    html = (
        "<!doctype html>\n"
        '<html lang="zh-CN">\n'
        '<head><meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>" + safe_title + "</title>\n"
        "<style>"
        "body{margin:0;padding:32px 18px;background:#f5f6f8;color:#1c2024;"
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC',"
        "'Microsoft YaHei',sans-serif;line-height:1.7}"
        "main{max-width:560px;margin:0 auto;background:#fff;border:1px solid #e2e6eb;"
        "border-radius:14px;padding:24px}"
        "h1{font-size:1.3rem;margin:0 0 12px}p{margin:0 0 12px;color:#5b6470}"
        "a{color:#1a73e8}code{background:#eef1f5;padding:2px 6px;border-radius:4px}"
        "@media (prefers-color-scheme:dark){body{background:#12151a;color:#eef1f5}"
        "main{background:#1b2027;border-color:#303945}p{color:#a4aebb}"
        "a{color:#5b9dff}code{background:#161c24}}"
        "</style></head>\n"
        "<body><main>\n"
        "<h1>" + safe_title + "</h1>\n"
        "<p>" + safe_message + "</p>\n"
        '<p>返回 <a href="/download/">下载页</a>；管理员请阅读 '
        "<code>autoscroll-android/docs/DISTRIBUTION.md</code>。</p>\n"
        "</main></body></html>\n"
    )
    return Response(html, status=200, content_type="text/html; charset=utf-8")


def _serve_index() -> Response:
    """返回单文件下载页；文件缺失时返回中文提示页而不是 500/JSON 404。"""
    if not os.path.isfile(INDEX_FILE):
        return _hint_page("下载页缺失", "服务端缺少 web/index.html，请联系管理员重新部署服务端。")
    return send_from_directory(WEB_DIR, "index.html")


def _load_version() -> Dict[str, Any]:
    """读取 ``web/apk/version.json``，任何异常都退化成 ``available=false`` 的默认结构。

    Returns:
        字段固定的字典；``available`` 由 ``apk_url`` 是否非空与文件内声明共同决定。
    """
    if not os.path.isfile(VERSION_FILE):
        return dict(_EMPTY_VERSION)
    try:
        with open(VERSION_FILE, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return dict(_EMPTY_VERSION)
    if not isinstance(raw, dict):
        return dict(_EMPTY_VERSION)

    payload: Dict[str, Any] = dict(_EMPTY_VERSION)
    for key in list(payload.keys()):
        value = raw.get(key)
        if isinstance(value, str):
            payload[key] = value.strip()

    declared = raw.get("available", True)
    if isinstance(declared, str):
        declared = declared.strip().lower() not in ("false", "0", "no", "")
    payload["available"] = bool(payload["apk_url"]) and bool(declared)
    return payload


@download_bp.route("/", methods=["GET"])
def index() -> Response:
    """``GET /``：下载页（与 ``/download/`` 内容一致）。"""
    return _serve_index()


@download_bp.route("/download/", methods=["GET"])
def download_index() -> Response:
    """``GET /download/``：下载页，便于只暴露一个下载入口。"""
    return _serve_index()


@download_bp.route("/download/version.json", methods=["GET"])
def version_json() -> Response:
    """``GET /download/version.json``：始终 200，未上传时返回 available=false。"""
    response = jsonify(_load_version())
    response.headers["Cache-Control"] = "no-store"
    return response


@download_bp.route("/download/app.apk", methods=["GET"])
def download_apk() -> Response:
    """``GET /download/app.apk``：以固定文件名下载 APK；文件缺失时给中文提示页。"""
    if not os.path.isfile(APK_FILE):
        return _hint_page(
            "安装包暂未上传",
            "安装包暂未上传：服务器上还没有 web/apk/app.apk。"
            "管理员请按 docs/DISTRIBUTION.md 上传 APK 后再让用户下载。",
        )
    # send_from_directory 自带路径穿越防护；文件名是常量，不接收用户输入
    return send_from_directory(
        APK_DIR,
        "app.apk",
        mimetype=APK_MIMETYPE,
        as_attachment=True,
        download_name=APK_DOWNLOAD_NAME,
    )
