"""SISYS 接口层请求上下文注入中间件模块

为每个请求注入唯一追踪 ID，便于日志和异常追踪。``X-Request-ID`` 经共享清洗（Story 7-6 W-09 / OD-9）：
合法值原样回显；非法值（空白 / 非 ASCII / 控制字符 / 超长）回退生成 UUID，保证响应头与响应体 ``request_id`` 一致。
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from src.interfaces.api.request_id import sanitize_request_id


class ExceptionContextMiddleware(BaseHTTPMiddleware):
    """为每个请求注入唯一追踪 ID."""

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = sanitize_request_id(request.headers.get("X-Request-ID")) or str(uuid.uuid4())
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
