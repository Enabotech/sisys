"""Story 7-3 — API 安全结果值对象单元测试（特征化锁定）。

RateLimitResult 与 InjectionDetectionResult 是既有值对象，网关服务与令牌桶限流器复用它们；
本文件锁定字段名、缺省值与不可变性，保证 Story 7-3 的消费方不被静默改动波及。
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from src.domain.value_objects.api_security_result import InjectionDetectionResult, RateLimitResult


class TestRateLimitResult:
    """验证 RateLimitResult 的字段与缺省值."""

    def test_defaults(self) -> None:
        """缺省：放行、余量 0、上限 100、重置时刻为空串、重试等待 0 秒."""
        result = RateLimitResult()
        assert result.allowed is True
        assert result.remaining == 0
        assert result.limit == 100
        assert result.reset_at == ""
        assert result.retry_after_seconds == 0

    def test_fields_keep_values(self) -> None:
        """五个字段按传入值保留."""
        result = RateLimitResult(
            allowed=False,
            remaining=0,
            limit=200,
            reset_at="2026-12-05T00:01:00Z",
            retry_after_seconds=7,
        )
        assert result.allowed is False
        assert result.remaining == 0
        assert result.limit == 200
        assert result.reset_at == "2026-12-05T00:01:00Z"
        assert result.retry_after_seconds == 7

    def test_frozen(self) -> None:
        """不可变."""
        result = RateLimitResult()
        with pytest.raises(FrozenInstanceError):
            setattr(result, "allowed", False)


class TestInjectionDetectionResult:
    """验证 InjectionDetectionResult 的字段与缺省值."""

    def test_defaults(self) -> None:
        """缺省：未检出、类型与特征标识为空、severity 取 medium（既有缺省不动）、输入与清洗结果为空串."""
        result = InjectionDetectionResult()
        assert result.detected is False
        assert result.injection_type == ""
        assert result.rule == ""
        assert result.severity == "medium"
        assert result.sanitized_input == ""
        assert result.original_input == ""

    def test_detected_keeps_values(self) -> None:
        """检出时按传入值保留（severity 由检测器显式取 high）."""
        result = InjectionDetectionResult(
            detected=True,
            injection_type="sql",
            rule="sql/tautology",
            severity="high",
            sanitized_input="",
            original_input="' OR 1=1",
        )
        assert result.detected is True
        assert result.injection_type == "sql"
        assert result.rule == "sql/tautology"
        assert result.severity == "high"
        assert result.sanitized_input == ""
        assert result.original_input == "' OR 1=1"

    def test_frozen(self) -> None:
        """不可变."""
        result = InjectionDetectionResult()
        with pytest.raises(FrozenInstanceError):
            setattr(result, "detected", True)


class TestPackageExports:
    """验证包级导出照既有形态."""

    def test_result_value_objects_exported(self) -> None:
        """两个结果值对象显式导入并进 __all__."""
        import src.domain.value_objects as value_objects

        assert value_objects.RateLimitResult is RateLimitResult
        assert value_objects.InjectionDetectionResult is InjectionDetectionResult
        assert "RateLimitResult" in value_objects.__all__
        assert "InjectionDetectionResult" in value_objects.__all__
