"""Story 7-3 — 请求级认证上下文单元测试。

网关在 call_next 之前把认证结果按令牌发布到请求级 ContextVar，路由级共享认证依赖按同一令牌复用——
每请求认证恰一次。覆盖：发布后按同一令牌取回同一对象；令牌不一致取不回；未发布取不回；还原后取不回。
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.domain.value_objects.token_payload import TokenPayload


def _context() -> Any:
    """取认证上下文模块（红阶段尚不存在——import 写在调用点）."""
    from src.interfaces.api import auth_context

    return auth_context


def _payload() -> TokenPayload:
    """构造已认证主体."""
    return TokenPayload(user_id=uuid.uuid4(), username="alice", roles=("user",), exp=datetime.now(UTC) + timedelta(hours=1))


@pytest.fixture(autouse=True)
def _reset_context() -> Generator[None, None, None]:
    """每个用例前后都还原认证上下文，防跨用例泄漏."""
    _context().reset_auth_context()
    yield
    _context().reset_auth_context()


class TestAuthContext:
    """发布 / 复用 / 还原三个函数的行为契约."""

    def test_published_result_is_returned_for_same_token(self) -> None:
        """发布后按同一令牌取回同一对象（同一性）."""
        auth_context = _context()
        payload = _payload()
        auth_context.publish_auth_result("tok-1", payload)
        assert auth_context.get_published_auth_result("tok-1") is payload

    def test_different_token_does_not_get_result(self) -> None:
        """令牌不一致取不回."""
        auth_context = _context()
        auth_context.publish_auth_result("tok-1", _payload())
        assert auth_context.get_published_auth_result("tok-2") is None

    def test_nothing_published_returns_none(self) -> None:
        """未发布取不回."""
        assert _context().get_published_auth_result("tok-1") is None

    def test_reset_clears_published_result(self) -> None:
        """还原后取不回."""
        auth_context = _context()
        auth_context.publish_auth_result("tok-1", _payload())
        auth_context.reset_auth_context()
        assert auth_context.get_published_auth_result("tok-1") is None

    def test_republish_replaces_previous_result(self) -> None:
        """再次发布覆盖上一次的结果（以最新令牌为准）."""
        auth_context = _context()
        first, second = _payload(), _payload()
        auth_context.publish_auth_result("tok-1", first)
        auth_context.publish_auth_result("tok-2", second)
        assert auth_context.get_published_auth_result("tok-1") is None
        assert auth_context.get_published_auth_result("tok-2") is second
