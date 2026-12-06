"""Story 7-3 — 令牌桶策略值对象 TokenBucketPolicy 单元测试。

覆盖：合法构造、分数速率、补充速率或容量非正即抛 EntityValidationError、不可变性、包级导出。
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.rate_limit_policy import TokenBucketPolicy


def _make(*, refill_tokens_per_second: float = 10.0, capacity: int = 200) -> TokenBucketPolicy:
    """以合法缺省构造 TokenBucketPolicy."""
    return TokenBucketPolicy(refill_tokens_per_second=refill_tokens_per_second, capacity=capacity)


class TestTokenBucketPolicyConstruction:
    """验证 TokenBucketPolicy 的构造与校验."""

    def test_legal_construction_keeps_fields(self) -> None:
        """正速率与正容量原样保留."""
        policy = _make(refill_tokens_per_second=5.5, capacity=77)
        assert policy.refill_tokens_per_second == 5.5
        assert policy.capacity == 77

    def test_accepts_fractional_rate(self) -> None:
        """每分钟 1 个令牌的分数速率（1/60）是合法输入."""
        policy = _make(refill_tokens_per_second=1 / 60, capacity=1)
        assert policy.refill_tokens_per_second == pytest.approx(1 / 60)

    @pytest.mark.parametrize("rate", [0, 0.0, -1, -0.5, float("nan")])
    def test_non_positive_refill_rate_raises(self, rate: float) -> None:
        """补充速率为零、负数或 NaN 即抛 EntityValidationError，上下文指明字段."""
        with pytest.raises(EntityValidationError) as exc_info:
            _make(refill_tokens_per_second=rate)
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context == {"entity": "TokenBucketPolicy", "field": "refill_tokens_per_second"}

    @pytest.mark.parametrize("capacity", [0, -1, -100])
    def test_non_positive_capacity_raises(self, capacity: int) -> None:
        """容量为零或负数即抛 EntityValidationError，上下文指明字段."""
        with pytest.raises(EntityValidationError) as exc_info:
            _make(capacity=capacity)
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context == {"entity": "TokenBucketPolicy", "field": "capacity"}

    def test_both_invalid_reports_rate_first(self) -> None:
        """两项都非法时先报补充速率."""
        with pytest.raises(EntityValidationError) as exc_info:
            _make(refill_tokens_per_second=0, capacity=0)
        assert exc_info.value.context["field"] == "refill_tokens_per_second"


class TestTokenBucketPolicyImmutability:
    """验证 TokenBucketPolicy 不可变."""

    def test_frozen(self) -> None:
        """构造后任何字段都不可赋值."""
        policy = _make()
        with pytest.raises(FrozenInstanceError):
            setattr(policy, "capacity", 1)

    def test_package_export(self) -> None:
        """包级导出照既有形态：显式导入并进 __all__."""
        import src.domain.value_objects as value_objects

        assert value_objects.TokenBucketPolicy is TokenBucketPolicy
        assert "TokenBucketPolicy" in value_objects.__all__
