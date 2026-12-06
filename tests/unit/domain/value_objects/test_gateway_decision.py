"""Story 7-3 — 网关准入决策值对象 GatewayDecision 单元测试。

覆盖：字段保留、透传路由的主体为 None、豁免路由的限流结果为 None、不可变性、包级导出。
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.domain.value_objects.api_security_result import RateLimitResult
from src.domain.value_objects.gateway_decision import GatewayDecision
from src.domain.value_objects.token_payload import TokenPayload


def _make(
    *,
    rule_id: str = "default",
    principal: TokenPayload | None = None,
    rate: RateLimitResult | None = None,
) -> GatewayDecision:
    """构造 GatewayDecision."""
    return GatewayDecision(rule_id=rule_id, principal=principal, rate=rate)


def _principal() -> TokenPayload:
    """构造一个已认证主体."""
    return TokenPayload(
        user_id=uuid4(),
        username="alice",
        roles=("admin",),
        exp=datetime.now(UTC) + timedelta(minutes=5),
    )


def _rate() -> RateLimitResult:
    """构造一个放行的限流结果."""
    return RateLimitResult(allowed=True, remaining=3, limit=10, reset_at="2026-12-05T00:00:00Z", retry_after_seconds=0)


class TestGatewayDecisionConstruction:
    """验证 GatewayDecision 的字段保留."""

    def test_holds_rule_id_principal_and_rate(self) -> None:
        """已认证路由：三个字段按传入值保留（主体与限流结果为同一实例）."""
        principal, rate = _principal(), _rate()
        decision = _make(rule_id="admin-audit", principal=principal, rate=rate)
        assert decision.rule_id == "admin-audit"
        assert decision.principal is principal
        assert decision.rate is rate

    def test_passthrough_route_has_none_principal(self) -> None:
        """透传路由不要求认证：主体为 None，限流结果取匿名层."""
        rate = _rate()
        decision = _make(rule_id="auth-login", principal=None, rate=rate)
        assert decision.principal is None
        assert decision.rate is rate

    def test_exempt_route_has_none_rate(self) -> None:
        """豁免路由不计量：限流结果为 None（此时不下发 X-RateLimit-*）."""
        decision = _make(rule_id="health", principal=None, rate=None)
        assert decision.rate is None


class TestGatewayDecisionImmutability:
    """验证 GatewayDecision 不可变."""

    def test_frozen(self) -> None:
        """构造后任何字段都不可赋值."""
        decision = _make()
        with pytest.raises(FrozenInstanceError):
            setattr(decision, "rule_id", "other")

    def test_package_export(self) -> None:
        """包级导出照既有形态：显式导入并进 __all__."""
        import src.domain.value_objects as value_objects

        assert value_objects.GatewayDecision is GatewayDecision
        assert "GatewayDecision" in value_objects.__all__
