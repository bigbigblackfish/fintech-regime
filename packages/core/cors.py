"""CORS 白名单配置 —— 4 个 FastAPI 服务共用。

为什么需要：
    dev 模式下前端已通过 vite 代理走同源请求，本身不触发 CORS。
    但独立部署（前端单独托管、后端直接暴露）时浏览器会发起跨源请求，
    没有 CORS 头就会失败。此处作为纵深防御兜底。

安全取向：
    默认 **不允许带 Cookie/凭据**（allow_credentials=False），
    因为本平台的接口是只读查询 + 审计写入，不需要基于 Cookie 的会话。
    白名单默认只放行本地开发地址，生产通过 CORS_ORIGINS 显式指定，
    而不是图省事写 "*"——否则等于对任意站点开放内部 API。
"""
from __future__ import annotations

import os

from fastapi.middleware.cors import CORSMiddleware

# 本地开发地址；生产用 CORS_ORIGINS=逗号分隔覆盖
_DEFAULT_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


def allowed_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return list(_DEFAULT_ORIGINS)
    return [o.strip() for o in raw.split(",") if o.strip()]


def install_cors(app, *, allow_credentials: bool = False) -> None:
    """给 FastAPI app 挂上 CORS 中间件。幂等，可重复调用。"""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(),
        allow_credentials=allow_credentials,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Role", "X-Request-Id"],
        max_age=600,
    )