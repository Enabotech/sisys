"""Token 用量值对象单元测试（Story 7-4）.

验证 TokenUsageRecord / TokenUsageBucket / TokenUsageTotals / TokenUsageSummary 的不变量（违例抛 242）、
TokenUsageQuery 的时间范围守卫（start > end 抛 242、start == end 合法空窗）与 frozen 不可变。
负 tokens 的非负与合计不变量由既有 TokenConsumption 守护（经其传导）。

Run with:
    poetry run pytest tests/unit/domain/value_objects/test_token_usage.py -v
"""

from __future__ import annotations

import dataclasses
import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.domain.exceptions import EntityValidationError
from src.domain.ports.token_usage_ledger import TokenUsageQuery
from src.domain.value_objects.token_consumption import TokenConsumption
from src.domain.value_objects.token_usage import (
    CALL_KINDS,
    ROUTE_TYPES,
    TokenUsageBucket,
    TokenUsageRecord,
    TokenUsageSummary,
    TokenUsageTotals,
)

_HOUR = datetime(2026, 12, 10, 9, tzinfo=UTC)
_MODEL = "qwen2.5:7b"


def _record(**overrides: Any) -> TokenUsageRecord:
    """构造一条合法的逐次调用明细（缺省本地路由、generate），可按字段覆盖."""
    fields: dict[str, Any] = {
        "consumption": TokenConsumption(prompt_tokens=100, completion_tokens=50),
        "model": _MODEL,
        "route_type": "local",
        "call_kind": "generate",
        "latency_ms": 1200,
        "cost_cny": 0.25,
        "occurred_at": _HOUR,
    }
    fields.update(overrides)
    return TokenUsageRecord(**fields)


def _bucket(hour_start: datetime = _HOUR, **overrides: Any) -> TokenUsageBucket:
    """构造一个合法的小时桶（缺省合计自洽），可按字段覆盖."""
    fields: dict[str, Any] = {
        "hour_start": hour_start,
        "model": _MODEL,
        "route_type": "cloud",
        "calls": 2,
        "prompt_tokens": 200,
        "completion_tokens": 100,
        "total_tokens": 300,
        "cost_cny": 0.5,
    }
    fields.update(overrides)
    return TokenUsageBucket(**fields)


def _totals(**overrides: Any) -> TokenUsageTotals:
    """构造一组合法合计（缺省合计自洽），可按字段覆盖."""
    fields: dict[str, Any] = {
        "calls": 2,
        "prompt_tokens": 200,
        "completion_tokens": 100,
        "total_tokens": 300,
        "cost_cny": 0.5,
    }
    fields.update(overrides)
    return TokenUsageTotals(**fields)


class TestUsageValueDomains:
    """路由类型与调用类型的取值域常量."""

    def test_route_types(self) -> None:
        """路由类型取值域恰为 local / cloud."""
        assert ROUTE_TYPES == ("local", "cloud")

    def test_call_kinds(self) -> None:
        """调用类型取值域恰为 generate / structured_generate."""
        assert CALL_KINDS == ("generate", "structured_generate")


class TestTokenUsageRecord:
    """逐次调用明细."""

    def test_valid_record_keeps_fields(self) -> None:
        """合法明细逐字段保留，tokens 三元组取自 TokenConsumption."""
        record = _record()
        assert record.model == _MODEL
        assert (record.route_type, record.call_kind) == ("local", "generate")
        assert record.latency_ms == 1200 and record.cost_cny == 0.25
        assert record.occurred_at == _HOUR
        assert record.consumption.total_tokens == 150

    def test_negative_tokens_raise_via_consumption(self) -> None:
        """负 tokens 经既有 TokenConsumption 的非负守卫抛 242（不重复定义三元组）."""
        with pytest.raises(EntityValidationError, match="prompt_tokens") as exc_info:
            _record(consumption=TokenConsumption(prompt_tokens=-1, completion_tokens=10))
        assert exc_info.value.code == "EXCEPTION_242"

    @pytest.mark.parametrize("model", ["", "   "])
    def test_blank_model_raises(self, model: str) -> None:
        """空模型名抛 242."""
        with pytest.raises(EntityValidationError, match="model") as exc_info:
            _record(model=model)
        assert exc_info.value.code == "EXCEPTION_242"

    def test_invalid_route_type_raises(self) -> None:
        """路由类型不在取值域抛 242."""
        with pytest.raises(EntityValidationError, match="route_type"):
            _record(route_type="edge")

    def test_invalid_call_kind_raises(self) -> None:
        """调用类型不在取值域抛 242."""
        with pytest.raises(EntityValidationError, match="call_kind"):
            _record(call_kind="embed")

    @pytest.mark.parametrize("latency_ms", [-1, 1.5, True])
    def test_invalid_latency_raises(self, latency_ms: Any) -> None:
        """耗时为负、非整数或布尔即抛 242."""
        with pytest.raises(EntityValidationError, match="latency_ms"):
            _record(latency_ms=latency_ms)

    @pytest.mark.parametrize("cost_cny", [-0.01, float("nan")])
    def test_invalid_cost_raises(self, cost_cny: float) -> None:
        """成本为负或 NaN 抛 242."""
        with pytest.raises(EntityValidationError, match="cost_cny"):
            _record(cost_cny=cost_cny)

    def test_naive_occurred_at_raises(self) -> None:
        """入账时刻无时区抛 242."""
        with pytest.raises(EntityValidationError, match="occurred_at"):
            _record(occurred_at=datetime(2026, 12, 10, 9))

    def test_zero_cost_is_valid(self) -> None:
        """零成本（未知模型的零价）是合法值."""
        assert _record(cost_cny=0.0).cost_cny == 0.0

    def test_frozen_immutable(self) -> None:
        """frozen dataclass 不可变."""
        record = _record()
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, "model", "other")


class TestTokenUsageBucket:
    """小时 × 模型 × 路由类型的聚合桶."""

    def test_valid_bucket_keeps_fields(self) -> None:
        """合法桶逐字段保留."""
        bucket = _bucket()
        assert (bucket.calls, bucket.total_tokens, bucket.cost_cny) == (2, 300, 0.5)
        assert bucket.hour_start == _HOUR

    @pytest.mark.parametrize("field_name", ["calls", "prompt_tokens", "completion_tokens", "total_tokens"])
    def test_negative_count_raises(self, field_name: str) -> None:
        """任一计数为负抛 242."""
        overrides: dict[str, Any] = {field_name: -1}
        with pytest.raises(EntityValidationError, match=field_name):
            _bucket(**overrides)

    def test_total_mismatch_raises(self) -> None:
        """total_tokens 不等于 prompt + completion 抛 242."""
        with pytest.raises(EntityValidationError, match="total_tokens"):
            _bucket(total_tokens=301)

    def test_negative_cost_raises(self) -> None:
        """负成本抛 242."""
        with pytest.raises(EntityValidationError, match="cost_cny"):
            _bucket(cost_cny=-0.5)

    def test_naive_hour_start_raises(self) -> None:
        """小时起点无时区抛 242."""
        with pytest.raises(EntityValidationError, match="hour_start"):
            _bucket(hour_start=datetime(2026, 12, 10, 9))


class TestTokenUsageTotals:
    """窗口合计."""

    def test_zero_totals_is_the_empty_state(self) -> None:
        """全零合计是合法空态."""
        totals = _totals(calls=0, prompt_tokens=0, completion_tokens=0, total_tokens=0, cost_cny=0.0)
        assert totals.calls == 0 and totals.total_tokens == 0

    def test_total_mismatch_raises(self) -> None:
        """合计的 total_tokens 不自洽抛 242."""
        with pytest.raises(EntityValidationError, match="total_tokens"):
            _totals(total_tokens=299)

    def test_negative_calls_raises(self) -> None:
        """负调用次数抛 242."""
        with pytest.raises(EntityValidationError, match="calls"):
            _totals(calls=-1)


class TestTokenUsageSummary:
    """一次聚合查询的结果."""

    def test_totals_equal_column_sums(self) -> None:
        """合计等于逐桶逐列之和."""
        first = _bucket()
        second = _bucket(
            hour_start=_HOUR + timedelta(hours=1),
            calls=3,
            prompt_tokens=30,
            completion_tokens=20,
            total_tokens=50,
            cost_cny=0.25,
        )
        summary = TokenUsageSummary(
            buckets=(first, second),
            totals=_totals(calls=5, prompt_tokens=230, completion_tokens=120, total_tokens=350, cost_cny=0.75),
        )
        assert len(summary.buckets) == 2
        assert summary.totals.calls == 5 and summary.totals.total_tokens == 350

    def test_empty_buckets_require_zero_totals(self) -> None:
        """零桶时合计必须全零."""
        summary = TokenUsageSummary(
            buckets=(), totals=_totals(calls=0, prompt_tokens=0, completion_tokens=0, total_tokens=0, cost_cny=0.0)
        )
        assert summary.buckets == () and summary.totals.calls == 0

    @pytest.mark.parametrize(
        "overrides",
        [
            {"calls": 1},
            {"prompt_tokens": 100, "total_tokens": 200},
            {"completion_tokens": 50, "total_tokens": 250},
            {"prompt_tokens": 210, "total_tokens": 310},
            {"cost_cny": 0.125},
        ],
        ids=["calls", "prompt_tokens", "completion_tokens", "total_tokens", "cost_cny"],
    )
    def test_totals_mismatch_raises(self, overrides: dict[str, Any]) -> None:
        """合计自身自洽、但不等于逐桶之和 → 抛 242（任一列；桶为 calls=2 / 200 / 100 / 300 / 0.5）."""
        with pytest.raises(EntityValidationError, match="totals") as exc_info:
            TokenUsageSummary(buckets=(_bucket(),), totals=_totals(**overrides))
        assert exc_info.value.code == "EXCEPTION_242"

    def test_cost_tolerates_float_rounding_within_tolerance(self) -> None:
        """成本列的浮点尾差在 1e-9 内视为相等."""
        bucket = _bucket(cost_cny=0.1)
        summary = TokenUsageSummary(
            buckets=(bucket,),
            totals=_totals(calls=2, prompt_tokens=200, completion_tokens=100, total_tokens=300, cost_cny=0.1 + 5e-10),
        )
        assert math.isclose(summary.totals.cost_cny, 0.1, abs_tol=1e-9)

    def test_cost_mismatch_beyond_tolerance_raises(self) -> None:
        """成本列的容差只有 1e-9：合计比逐桶之多 1e-3 即视为不等 → 抛 242."""
        bucket = _bucket(cost_cny=0.1)
        with pytest.raises(EntityValidationError, match="totals") as exc_info:
            TokenUsageSummary(
                buckets=(bucket,),
                totals=_totals(calls=2, prompt_tokens=200, completion_tokens=100, total_tokens=300, cost_cny=0.1 + 1e-3),
            )
        assert exc_info.value.code == "EXCEPTION_242"


class TestTokenUsageQuery:
    """账本聚合的查询对象（多字段组合——Query Object 定义在端口文件）."""

    def test_valid_window(self) -> None:
        """合法窗口逐字段保留，过滤项缺省为 None."""
        end = _HOUR + timedelta(hours=2)
        query = TokenUsageQuery(start=_HOUR, end=end)
        assert (query.start, query.end) == (_HOUR, end)
        assert query.model is None and query.route_type is None

    def test_reversed_window_raises(self) -> None:
        """start > end 抛 242（反转窗口静默返回空会与「该窗确无用量」不可区分）."""
        end = _HOUR - timedelta(seconds=1)
        with pytest.raises(EntityValidationError, match="start") as exc_info:
            TokenUsageQuery(start=_HOUR, end=end)
        assert exc_info.value.code == "EXCEPTION_242"

    def test_equal_bounds_is_a_legal_empty_window(self) -> None:
        """start == end 是合法空窗（半开区间 [start, end)）."""
        query = TokenUsageQuery(start=_HOUR, end=_HOUR)
        assert query.start == query.end

    @pytest.mark.parametrize("field_name", ["start", "end"])
    def test_naive_bound_raises(self, field_name: str) -> None:
        """任一端点无时区抛 242；异常上下文以出问题的字段名为键、带该端点的取值."""
        bounds: dict[str, Any] = {
            "start": _HOUR,
            "end": _HOUR + timedelta(hours=1),
            field_name: datetime(2026, 12, 10, 9),
        }
        with pytest.raises(EntityValidationError, match=field_name) as exc_info:
            TokenUsageQuery(**bounds)
        assert exc_info.value.context == {field_name: "2026-12-10 09:00:00"}

    def test_frozen_immutable(self) -> None:
        """frozen dataclass 不可变."""
        query = TokenUsageQuery(start=_HOUR, end=_HOUR)
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(query, "model", "x")
