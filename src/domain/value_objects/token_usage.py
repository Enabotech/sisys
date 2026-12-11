"""领域层 Token 用量值对象模块

定义逐次 LLM 调用的用量明细与 SQL 聚合的桶、合计、汇总——标准库 frozen dataclass，
不变量违例抛 EntityValidationError（242）。tokens 三元组复用既有 TokenConsumption。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.token_consumption import TokenConsumption

#: 路由类型取值域
ROUTE_TYPES: tuple[str, ...] = ("local", "cloud")
#: 调用类型取值域
CALL_KINDS: tuple[str, ...] = ("generate", "structured_generate")
#: 汇总的成本列与逐桶之和的相等容差（求和以 Decimal 进行、最后一步转 float 一次）
_COST_SUM_TOLERANCE = 1e-9


def _require_tz_aware(value: datetime, field_name: str, entity: str) -> None:
    """校验时间戳带时区，违例抛 EntityValidationError."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise EntityValidationError(
            message=f"{field_name} 必须为带时区的 datetime（naive 时间在跨时区部署下窗口语义歧义）",
            context={"entity": entity, "field": field_name, field_name: str(value)},
        )


def _require_non_negative(value: float, field_name: str, entity: str) -> None:
    """校验数值非负，违例抛 EntityValidationError（NaN 与任一比较都为假，也要被拒）。"""
    if not (value >= 0):
        raise EntityValidationError(
            message=f"{field_name} must be non-negative: {value!r}",
            context={"entity": entity, "field": field_name},
        )


def _require_consistent_total(prompt_tokens: int, completion_tokens: int, total_tokens: int, entity: str) -> None:
    """校验三元组各列非负且 total_tokens == prompt_tokens + completion_tokens。"""
    for field_name, value in (
        ("prompt_tokens", prompt_tokens),
        ("completion_tokens", completion_tokens),
        ("total_tokens", total_tokens),
    ):
        _require_non_negative(value, field_name, entity)
    if total_tokens != prompt_tokens + completion_tokens:
        raise EntityValidationError(
            message=(
                f"total_tokens must equal prompt_tokens + completion_tokens: "
                f"{total_tokens} != {prompt_tokens} + {completion_tokens}"
            ),
            context={"entity": entity, "field": "total_tokens"},
        )


@dataclass(frozen=True)
class TokenUsageRecord:
    """逐次调用明细（一次 LLM 调用一行——账本的真相源）

    Attributes:
        consumption: Token 三元组（非负与合计不变量由 TokenConsumption 守护）
        model: 生效模型名（请求侧配置名——与价目表键同口径）
        route_type: 路由类型（local / cloud）
        call_kind: 调用类型（generate / structured_generate）
        latency_ms: 该次 LLM 调用的端到端耗时（毫秒，非负整数）
        cost_cny: 按调用时单价计算的成本（人民币元，非负——写入后不随价目变更改写）
        occurred_at: 入账时刻（带时区）
    """

    consumption: TokenConsumption
    model: str
    route_type: str
    call_kind: str
    latency_ms: int
    cost_cny: float
    occurred_at: datetime

    def __post_init__(self) -> None:
        """校验取值域、非负与带时区不变量，违例抛 EntityValidationError."""
        if not isinstance(self.model, str) or not self.model.strip():
            raise EntityValidationError(
                message="model must be a non-empty string",
                context={"entity": "TokenUsageRecord", "field": "model"},
            )
        if self.route_type not in ROUTE_TYPES:
            raise EntityValidationError(
                message=f"route_type must be one of {ROUTE_TYPES}: {self.route_type!r}",
                context={"entity": "TokenUsageRecord", "field": "route_type"},
            )
        if self.call_kind not in CALL_KINDS:
            raise EntityValidationError(
                message=f"call_kind must be one of {CALL_KINDS}: {self.call_kind!r}",
                context={"entity": "TokenUsageRecord", "field": "call_kind"},
            )
        if not isinstance(self.latency_ms, int) or isinstance(self.latency_ms, bool):
            raise EntityValidationError(
                message=f"latency_ms must be an int (bool excluded): {self.latency_ms!r}",
                context={"entity": "TokenUsageRecord", "field": "latency_ms"},
            )
        _require_non_negative(self.latency_ms, "latency_ms", "TokenUsageRecord")
        _require_non_negative(self.cost_cny, "cost_cny", "TokenUsageRecord")
        _require_tz_aware(self.occurred_at, "occurred_at", "TokenUsageRecord")


@dataclass(frozen=True)
class TokenUsageBucket:
    """聚合查询的一个小时桶（小时 × 模型 × 路由类型）

    Attributes:
        hour_start: 小时起点（带时区）
        model: 生效模型名
        route_type: 路由类型
        calls: 调用次数
        prompt_tokens: 提示 Token 合计
        completion_tokens: 补全 Token 合计
        total_tokens: Token 合计（等于前两者之和）
        cost_cny: 成本合计（人民币元）
    """

    hour_start: datetime
    model: str
    route_type: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_cny: float

    def __post_init__(self) -> None:
        """校验计数非负、合计自洽与带时区不变量，违例抛 EntityValidationError."""
        _require_non_negative(self.calls, "calls", "TokenUsageBucket")
        _require_consistent_total(self.prompt_tokens, self.completion_tokens, self.total_tokens, "TokenUsageBucket")
        _require_non_negative(self.cost_cny, "cost_cny", "TokenUsageBucket")
        _require_tz_aware(self.hour_start, "hour_start", "TokenUsageBucket")


@dataclass(frozen=True)
class TokenUsageTotals:
    """一个窗口内的用量与成本合计

    Attributes:
        calls: 调用次数
        prompt_tokens: 提示 Token 合计
        completion_tokens: 补全 Token 合计
        total_tokens: Token 合计（等于前两者之和）
        cost_cny: 成本合计（人民币元）
    """

    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_cny: float

    def __post_init__(self) -> None:
        """校验计数非负与合计自洽，违例抛 EntityValidationError."""
        _require_non_negative(self.calls, "calls", "TokenUsageTotals")
        _require_consistent_total(self.prompt_tokens, self.completion_tokens, self.total_tokens, "TokenUsageTotals")
        _require_non_negative(self.cost_cny, "cost_cny", "TokenUsageTotals")


@dataclass(frozen=True)
class TokenUsageSummary:
    """一次聚合查询的结果（小时桶序列 + 全查询窗口的合计）

    ``totals`` 是全查询窗口的合计——月初第一天含上月经细，仪表盘的「本月」不得直取它。

    Attributes:
        buckets: 小时桶序列（按 hour_start 升序；无数据时为空元组）
        totals: 全查询窗口合计（等于 buckets 逐列之和）
    """

    buckets: tuple[TokenUsageBucket, ...]
    totals: TokenUsageTotals

    def __post_init__(self) -> None:
        """校验合计等于逐桶逐列之和，违例抛 EntityValidationError."""
        expected_calls = sum(bucket.calls for bucket in self.buckets)
        expected_cost = math.fsum(bucket.cost_cny for bucket in self.buckets)
        expected_prompt = sum(bucket.prompt_tokens for bucket in self.buckets)
        expected_completion = sum(bucket.completion_tokens for bucket in self.buckets)
        totals = self.totals
        mismatch = (
            totals.calls != expected_calls
            or totals.prompt_tokens != expected_prompt
            or totals.completion_tokens != expected_completion
            or totals.total_tokens != expected_prompt + expected_completion
            or not math.isclose(totals.cost_cny, expected_cost, abs_tol=_COST_SUM_TOLERANCE)
        )
        if mismatch:
            raise EntityValidationError(
                message="totals must equal the column sums of buckets",
                context={
                    "entity": "TokenUsageSummary",
                    "field": "totals",
                    "expected": (
                        f"calls={expected_calls}, prompt={expected_prompt}, "
                        f"completion={expected_completion}, cost={expected_cost}"
                    ),
                    "actual": (
                        f"calls={totals.calls}, prompt={totals.prompt_tokens}, "
                        f"completion={totals.completion_tokens}, cost={totals.cost_cny}"
                    ),
                },
            )
