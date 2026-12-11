"""延迟值对象单元测试（Story 7-4）.

验证 LatencyWindow 与 LatencySnapshot 的不变量约束（违例抛 EntityValidationError 242）、
零样本空态形态与 frozen 不可变。

Run with:
    poetry run pytest tests/unit/domain/value_objects/test_latency.py -v
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.latency import LatencySnapshot, LatencyWindow

_WINDOW_SECONDS = 600
_MAX_SAMPLES = 2048
_OPERATION = "retrieval.layered"
# 带样本快照的四分位缺省值（均非 None）
_SAMPLED_PERCENTILES: dict[str, float | None] = {"p50_ms": 500.0, "p95_ms": 800.0, "p99_ms": 900.0, "max_ms": 950.0}
# 零样本空态的四分位（全 None）
_EMPTY_PERCENTILES: dict[str, float | None] = {"p50_ms": None, "p95_ms": None, "p99_ms": None, "max_ms": None}


def _snapshot(sample_count: int = 10, **percentiles: float | None) -> LatencySnapshot:
    """构造快照：缺省带 10 个样本与四分位，可按字段覆盖."""
    fields = {**_SAMPLED_PERCENTILES, **percentiles}
    return LatencySnapshot(operation=_OPERATION, sample_count=sample_count, window_seconds=_WINDOW_SECONDS, **fields)


class TestLatencyWindow:
    """LatencyWindow 构造与不变量."""

    def test_basic_creation(self) -> None:
        """窗口长度与样本上限原值保留."""
        window = LatencyWindow(window_seconds=_WINDOW_SECONDS, max_samples=_MAX_SAMPLES)
        assert window.window_seconds == _WINDOW_SECONDS
        assert window.max_samples == _MAX_SAMPLES

    @pytest.mark.parametrize("field_name", ["window_seconds", "max_samples"])
    @pytest.mark.parametrize("value", [0, -1])
    def test_non_positive_values_raise(self, field_name: str, value: int) -> None:
        """窗口长度与样本上限非正即抛 242（错误上下文带字段名）."""
        with pytest.raises(EntityValidationError, match=field_name) as exc_info:
            if field_name == "window_seconds":
                LatencyWindow(window_seconds=value, max_samples=_MAX_SAMPLES)
            else:
                LatencyWindow(window_seconds=_WINDOW_SECONDS, max_samples=value)
        assert exc_info.value.code == "EXCEPTION_242"

    @pytest.mark.parametrize("field_name", ["window_seconds", "max_samples"])
    def test_nan_is_rejected(self, field_name: str) -> None:
        """NaN 与任何比较都为假——守卫写成 not (x > 0) 才拒得掉（写成 x <= 0 会放过它）."""
        arguments: dict[str, Any] = {"window_seconds": _WINDOW_SECONDS, "max_samples": _MAX_SAMPLES}
        arguments[field_name] = float("nan")
        with pytest.raises(EntityValidationError, match=field_name) as exc_info:
            LatencyWindow(**arguments)
        assert exc_info.value.code == "EXCEPTION_242"

    def test_frozen_immutable(self) -> None:
        """frozen dataclass 不可变."""
        window = LatencyWindow(window_seconds=_WINDOW_SECONDS, max_samples=_MAX_SAMPLES)
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(window, "window_seconds", 1)


class TestLatencySnapshot:
    """LatencySnapshot 构造与不变量."""

    def test_snapshot_with_samples_keeps_percentiles(self) -> None:
        """带样本的快照四分位原值保留."""
        snapshot = _snapshot()
        assert snapshot.operation == _OPERATION
        assert snapshot.sample_count == 10
        assert snapshot.window_seconds == _WINDOW_SECONDS
        assert (snapshot.p50_ms, snapshot.p95_ms, snapshot.p99_ms, snapshot.max_ms) == (500.0, 800.0, 900.0, 950.0)

    def test_zero_samples_requires_all_none(self) -> None:
        """零样本且四分位全 None 是合法空态."""
        snapshot = _snapshot(0, **_EMPTY_PERCENTILES)
        assert snapshot.sample_count == 0
        assert (snapshot.p50_ms, snapshot.p95_ms, snapshot.p99_ms, snapshot.max_ms) == (None, None, None, None)

    def test_negative_sample_count_raises(self) -> None:
        """负样本数抛 242."""
        with pytest.raises(EntityValidationError, match="sample_count") as exc_info:
            _snapshot(-1)
        assert exc_info.value.code == "EXCEPTION_242"

    @pytest.mark.parametrize("field_name", ["p50_ms", "p95_ms", "p99_ms", "max_ms"])
    def test_zero_samples_with_any_percentile_raises(self, field_name: str) -> None:
        """零样本却带任一分位数即抛 242."""
        percentiles = {**_EMPTY_PERCENTILES, field_name: 1.0}
        with pytest.raises(EntityValidationError, match=field_name) as exc_info:
            _snapshot(0, **percentiles)
        assert exc_info.value.code == "EXCEPTION_242"

    @pytest.mark.parametrize("field_name", ["p50_ms", "p95_ms", "p99_ms", "max_ms"])
    def test_samples_with_missing_percentile_raises(self, field_name: str) -> None:
        """有样本却缺任一分位数即抛 242."""
        percentiles = {**_SAMPLED_PERCENTILES, field_name: None}
        with pytest.raises(EntityValidationError, match=field_name) as exc_info:
            _snapshot(10, **percentiles)
        assert exc_info.value.code == "EXCEPTION_242"

    def test_frozen_immutable(self) -> None:
        """frozen dataclass 不可变."""
        snapshot = _snapshot()
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(snapshot, "sample_count", 0)
