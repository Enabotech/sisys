"""组件健康值对象单元测试（Story 7-4）.

验证 HealthStatus 三值枚举、ComponentSpec 的命名不变量、COMPONENTS 六组件清单（顺序、关键性与名唯一），
以及 ComponentProbeResult 的不变量（违例抛 EntityValidationError 242）。

Run with:
    poetry run pytest tests/unit/domain/value_objects/test_component_health.py -v
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.component_health import (
    COMPONENTS,
    ComponentProbeResult,
    ComponentSpec,
)
from src.domain.value_objects.health_status import HealthStatus

_EXPECTED_ORDER: tuple[str, ...] = ("postgresql", "redis", "qdrant", "minio", "neo4j", "rabbitmq")
_CRITICAL = frozenset({"postgresql", "redis", "rabbitmq"})


def _result(**overrides: Any) -> ComponentProbeResult:
    """构造一个健康的探测结果（缺省带耗时、无失败类别），可按字段覆盖."""
    fields: dict[str, Any] = {
        "name": "postgresql",
        "critical": True,
        "status": HealthStatus.HEALTHY,
        "latency_ms": 12.5,
        "detail": None,
    }
    fields.update(overrides)
    return ComponentProbeResult(**fields)


class TestHealthStatus:
    """健康状态枚举."""

    def test_exactly_three_values(self) -> None:
        """取值恰为 healthy / degraded / unhealthy（str 枚举——与响应 JSON 同形）."""
        assert [member.value for member in HealthStatus] == ["healthy", "degraded", "unhealthy"]
        assert HealthStatus.HEALTHY == "healthy"


class TestComponentSpec:
    """组件身份与关键性."""

    def test_valid_spec(self) -> None:
        """合法组件名与关键性原值保留."""
        spec = ComponentSpec(name="neo4j", critical=False)
        assert (spec.name, spec.critical) == ("neo4j", False)

    @pytest.mark.parametrize("name", ["", "PostgreSQL", "3db", "my-component", "a b"])
    def test_invalid_name_raises(self, name: str) -> None:
        """空名或非小写标识符抛 242."""
        with pytest.raises(EntityValidationError, match="name") as exc_info:
            ComponentSpec(name=name, critical=False)
        assert exc_info.value.code == "EXCEPTION_242"

    def test_frozen_immutable(self) -> None:
        """frozen dataclass 不可变."""
        spec = ComponentSpec(name="redis", critical=True)
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(spec, "critical", False)


class TestComponentsCatalog:
    """六组件清单（单一真源）."""

    def test_exactly_six_in_fixed_order(self) -> None:
        """恰六项、顺序固定、名唯一."""
        assert tuple(spec.name for spec in COMPONENTS) == _EXPECTED_ORDER
        assert len({spec.name for spec in COMPONENTS}) == 6

    def test_criticality(self) -> None:
        """PostgreSQL、Redis、RabbitMQ 为关键，其余三项非关键——恰三项关键."""
        assert {spec.name for spec in COMPONENTS if spec.critical} == _CRITICAL
        assert sum(1 for spec in COMPONENTS if spec.critical) == 3


class TestComponentProbeResult:
    """探测结果不变量."""

    def test_healthy_result_keeps_fields(self) -> None:
        """健康结果逐字段保留（耗时非负、无失败类别）。"""
        result = _result()
        assert (result.name, result.critical, result.status) == ("postgresql", True, HealthStatus.HEALTHY)
        assert result.latency_ms == 12.5 and result.detail is None

    def test_unhealthy_result_with_detail(self) -> None:
        """失败结果带失败类别名；超时形态的耗时为 None 是合法组合."""
        timed_out = _result(status=HealthStatus.UNHEALTHY, latency_ms=None, detail="timeout")
        refused = _result(status=HealthStatus.UNHEALTHY, latency_ms=3.0, detail="check_failed")
        assert timed_out.detail == "timeout" and refused.latency_ms == 3.0

    def test_negative_latency_raises(self) -> None:
        """负耗时抛 242（与状态无关）."""
        with pytest.raises(EntityValidationError, match="latency_ms") as exc_info:
            _result(latency_ms=-0.1, status=HealthStatus.UNHEALTHY, detail="check_failed")
        assert exc_info.value.code == "EXCEPTION_242"

    def test_nan_latency_raises(self) -> None:
        """NaN 耗时抛 242（not (x >= 0) 的写法拒得掉 NaN——NaN 与任何比较都为假）."""
        with pytest.raises(EntityValidationError, match="latency_ms") as exc_info:
            _result(latency_ms=float("nan"), status=HealthStatus.UNHEALTHY, detail="check_failed")
        assert exc_info.value.code == "EXCEPTION_242"

    def test_healthy_without_latency_raises(self) -> None:
        """healthy 必须带耗时（探测完成即有测得值）."""
        with pytest.raises(EntityValidationError, match="latency_ms"):
            _result(latency_ms=None)

    def test_healthy_with_detail_raises(self) -> None:
        """healthy 不得带失败类别名."""
        with pytest.raises(EntityValidationError, match="detail"):
            _result(detail="check_failed")

    def test_bare_string_status_raises(self) -> None:
        """status 必须是 HealthStatus 成员——裸字符串与枚举成员相等且同哈希，却被状态推导里的 is 比较放过."""
        assert "unhealthy" == HealthStatus.UNHEALTHY  # str, Enum 混入语义——放行即「不健康被判健康」
        with pytest.raises(EntityValidationError, match="status"):
            _result(status="unhealthy", latency_ms=1.0, detail="check_failed")

    def test_unhealthy_without_detail_raises(self) -> None:
        """unhealthy 必带失败类别名（AC-2：失败时 detail 为失败类别）."""
        with pytest.raises(EntityValidationError, match="detail"):
            _result(status=HealthStatus.UNHEALTHY, latency_ms=1.0, detail=None)

    def test_zero_latency_is_valid(self) -> None:
        """零耗时是合法值（非负）."""
        assert _result(latency_ms=0.0).latency_ms == 0.0

    def test_frozen_immutable(self) -> None:
        """frozen dataclass 不可变."""
        result = _result()
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(result, "status", HealthStatus.UNHEALTHY)
