"""接口层请求级认证上下文（Story 7-3 — 认证结果复用）

网关在 call_next 之前把认证结果按令牌发布到请求级 ContextVar，路由级共享认证依赖按同一令牌复用——
每请求认证恰一次。上下文随请求任务派生、在网关 finally 中还原；令牌一致性比较保证只有同一令牌才复用。
"""

from __future__ import annotations

from contextvars import ContextVar

from src.domain.value_objects.token_payload import TokenPayload

_published: ContextVar[tuple[str, TokenPayload] | None] = ContextVar("sisys_published_auth_result", default=None)


def publish_auth_result(token: str, payload: TokenPayload) -> None:
    """按令牌发布认证结果（再次发布覆盖上一次）.

    Args:
        token: 已校验的令牌串
        payload: 认证服务返回的主体
    """
    _published.set((token, payload))


def get_published_auth_result(token: str) -> TokenPayload | None:
    """按令牌取已发布的认证结果；未发布或令牌不一致返回 None.

    Args:
        token: 路由级提取到的令牌串

    Returns:
        已发布的主体（同一对象）或 None
    """
    published = _published.get()
    if published is None or published[0] != token:
        return None
    return published[1]


def reset_auth_context() -> None:
    """还原认证上下文（请求结束时调用，防跨请求泄漏）."""
    _published.set(None)
