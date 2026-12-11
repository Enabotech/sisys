"""基础设施层 LLM 用量记录器模块

LLM 响应里的真实用量 → 成本计算 → 既有 Prometheus 计数器（metrics 端口）→ 逐次调用明细账本
（TokenUsageLedgerPort）。进程内转发在前、IO 在后：用量已实际发生，计数器不应因持久化受阻而漏记。
记录器自身不吞异常——单一捕获点在 LLM 客户端调用处。

知悉注记：同名同标签的 Token / 成本计数器另有一个写入方——``CostMetricsListener.on_routing_decided``
向其写静态估算用量（事件消费基建通电后生效）。账本是成本数据的真相源；该监听循环拉起之前须先退役或
改造那一路指标转发，否则计数器 = 真实 + 估算（台账的事件消费基建锚位有登记）。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import TypeGuard

from src.application.ports.metrics_port import MetricsPort
from src.domain.ports.llm_client import LLMConfig, LLMResponse
from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort
from src.domain.services.cost_calculator import CostCalculator
from src.domain.value_objects.token_consumption import TokenConsumption
from src.domain.value_objects.token_usage import TokenUsageRecord

_MILLISECONDS_PER_SECOND = 1000


def _is_token_count(value: object) -> TypeGuard[int]:
    """判定 usage 值是可入账的 token 数（整数且排除 bool）。"""
    return isinstance(value, int) and not isinstance(value, bool)


class LLMUsageRecorder:
    """LLM 用量记录器（llm_usage_recorder 端口的具体类——接口绑定自身类型）.

    Attributes:
        _ledger: 逐次调用明细账本（基础端口）
        _metrics: 既有指标端口（record_token_usage / record_cost——自此有真实写入方）
        _cost_calculator: 成本计算领域服务（按调用时单价）
        _cloud_models: UDMR 启用中的云端模型名集合（不以主开关门控）——路由分类的唯一依据
        _clock: 入账时刻的时钟（测试可注入）
    """

    def __init__(
        self,
        *,
        ledger: TokenUsageLedgerPort,
        metrics: MetricsPort,
        cost_calculator: CostCalculator,
        cloud_models: frozenset[str],
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化记录器.

        Args:
            ledger: 逐次调用明细账本
            metrics: 既有指标端口
            cost_calculator: 成本计算领域服务
            cloud_models: 云端模型名集合（命中即 cloud，否则 local）
            clock: 入账时刻时钟（缺省取当前 UTC 时刻）
        """
        self._ledger = ledger
        self._metrics = metrics
        self._cost_calculator = cost_calculator
        self._cloud_models = cloud_models
        self._clock = clock

    async def record(
        self,
        response: LLMResponse,
        config: LLMConfig,
        *,
        call_kind: str,
        duration_seconds: float,
    ) -> None:
        """把一次 LLM 调用的真实用量转发到计数器并写入账本.

        Args:
            response: 解析后的 LLM 响应（``usage`` 缺失或 tokens 任一缺失/非整数时直接返回）
            config: ``_merge_config`` 合并后的生效配置（``model`` 才是实际送入供应商的模型名）
            call_kind: 调用类型（generate / structured_generate——由客户端的调用路径给出）
            duration_seconds: 该次调用的端到端耗时（重试块整体，含退避）

        Raises:
            Exception: 账本写入失败时原样上抛（此时 metrics 已转发——记录器不吞异常）
        """
        usage = response.usage or {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        if not _is_token_count(prompt_tokens) or not _is_token_count(completion_tokens):
            return
        consumption = TokenConsumption(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
        model = config.model
        route_type = "cloud" if model in self._cloud_models else "local"
        cost = self._cost_calculator.calculate(consumption, route_type, model)

        self._metrics.record_token_usage(prompt_tokens, completion_tokens, model, route_type)
        self._metrics.record_cost(cost, model, route_type)
        occurred_at = self._clock() if self._clock is not None else datetime.now(UTC)
        await self._ledger.record(
            TokenUsageRecord(
                consumption=consumption,
                model=model,
                route_type=route_type,
                call_kind=call_kind,
                latency_ms=max(0, round(duration_seconds * _MILLISECONDS_PER_SECOND)),
                cost_cny=cost,
                occurred_at=occurred_at,
            )
        )
