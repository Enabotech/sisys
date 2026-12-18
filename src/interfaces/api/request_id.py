"""接口层请求追踪 ID 清洗模块（Story 7-6 — W-09 / OD-9）。

``X-Request-ID`` 的清洗规则为唯一真源，供三处入口共用：``ExceptionContextMiddleware.dispatch``（非法值回退生成 UUID）、
``ApiGatewayMiddleware.dispatch`` 与 ``exception_handlers._extract_request_id``（非法值回退 ``unknown``）——
保证响应头与响应体 ``request_id`` 恒一致，且非法值（空白 / 非 ASCII / 控制字符 / 超长）不会被原样回传给客户端。

Author: SISYS Team
"""

from __future__ import annotations

import re
from typing import Any

#: RFC 9110 §5.5 字段值合法形态：可见 ASCII（不含空格）1..128 字符
_REQUEST_ID_PATTERN = re.compile(r"[\x21-\x7e]{1,128}")


def sanitize_request_id(raw: Any) -> str | None:
    """按 RFC 9110 可见 ASCII 白名单校验请求追踪 ID（禁 ``strip()`` 吞控制符后放行）.

    Args:
        raw: 原始值——请求头字符串，或 ``request.state.request_id`` 上的任意标量（非 ``None`` 先 ``str()``）

    Returns:
        合法时返回原字符串；``None`` 或非法形态返回 ``None``（回退值由调用方决定）
    """
    if raw is None:
        return None
    text = raw if isinstance(raw, str) else str(raw)
    return text if _REQUEST_ID_PATTERN.fullmatch(text) else None


__all__ = ["sanitize_request_id"]
