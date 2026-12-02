"""Flask 应用入口与路由注册。

本地开发：python app.py
生产部署：gunicorn -w 2 -b 127.0.0.1:8000 app:app
本地 python app.py 仍为 127.0.0.1:5000；托管平台注入 PORT 时自动改为 0.0.0.0:$PORT。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from config import Config, PLANS
from db import close_db, init_db
from routes.api import api
from routes.download import download_bp
from utils import CODE_SERVER_ERROR, ApiError


def create_app(config_overrides: Optional[Dict[str, Any]] = None) -> Flask:
    """应用工厂，便于测试时注入内存数据库等配置。"""
    app = Flask(__name__)
    app.config.from_object(Config)
    app.config["PLANS"] = PLANS
    if config_overrides:
        app.config.update(config_overrides)

    logging.basicConfig(
        level=getattr(logging, str(app.config.get("LOG_LEVEL", "INFO")), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    # 先注册 teardown，确保 init_db 的连接在上下文退出时也能被关闭
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    app.register_blueprint(api, url_prefix="/api")
    # 下载页与 APK 托管：无 url_prefix，挂在 / 与 /download/ 下，不改变 /api/* 行为
    app.register_blueprint(download_bp)

    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError) -> Any:
        """业务异常统一转成 code/msg 响应，HTTP 状态保持 200。"""
        return jsonify({"code": error.code, "msg": error.msg}), 200

    @app.errorhandler(404)
    def handle_404(_error: HTTPException) -> Any:
        return jsonify({"code": CODE_SERVER_ERROR, "msg": "接口不存在"}), 200

    @app.errorhandler(405)
    def handle_405(_error: HTTPException) -> Any:
        return jsonify({"code": 1001, "msg": "请求方法错误"}), 200

    @app.errorhandler(Exception)
    def handle_unexpected(error: Exception) -> Any:
        """未捕获异常统一返回 2001，并写服务器日志。"""
        if isinstance(error, HTTPException):
            return jsonify({"code": 1001, "msg": "请求错误"}), 200
        app.logger.exception("未处理的服务端异常：%s", error)
        return jsonify({"code": CODE_SERVER_ERROR, "msg": "服务器错误"}), 200

    return app


app = create_app()


if __name__ == "__main__":
    import os
    port_env = os.environ.get("PORT", "").strip()
    port = int(port_env) if port_env.isdigit() else 5000
    host = "0.0.0.0" if port_env else "127.0.0.1"
    app.run(host=host, port=port, debug=False)
