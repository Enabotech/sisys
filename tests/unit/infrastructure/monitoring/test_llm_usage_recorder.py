"""LLM 用量记录器单元测试（Story 7-4）.

验证 LLMUsageRecorder 把 LLM 响应里的真实用量转发到既有 metrics 计数器并写入逐次调用明细账本：
- ``usage`` 缺失或 tokens 任一缺失/非整数 → 不入账、不告警（解析器已滤除 None 值——缺失形态是键不存在）
- 路由分类按生效模型名是否命中云端模型名集合（不以 UDMR 主开关门控）；生效模型名取 ``config.model``
- 成本等于 CostCalculator 对同参的返回值；调用类型与耗时原样进入 TokenUsageRecord
- 调用序列 ``record_token_usage`` → ``record_cost`` → 账本；账本抛错时异常上抛且 metrics 已转发

基础端口以 AsyncMock/MagicMock（spec=Protocol）替身；CostCalculator 是领域纯函数——用真实实例。

Run with:
    poetry run pytest tests/unit/infrastructure/monitoring/test_llm_usage_recorder.py -v
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call

import pytest

from src.application.ports.metrics_port import MetricsPort
from src.domain.exceptions import EntityValidationError
from src.domain.ports.llm_client import LLMConfig, LLMResponse
from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort
from src.domain.services.cost_calculator import CostCalculator
from src.domain.value_objects.token_consumption import TokenConsumption
from src.infrastructure.monitoring.llm_usage_recorder import LLMUsageRecorder

_CLOUD_MODEL = "qwen-max"
_LOCAL_MODEL = "qwen2.5:7b"
_NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)


def _calculator() -> CostCalculator:
    """带缺省单价的真实成本计算器（领域纯函数——测试用真实实例）。"""
    return CostCalculator.for_pricing()


def _config(model: str = _CLOUD_MODEL) -> LLMConfig:
    """生效配置（请求侧模型名）."""
    return LLMConfig(
        api_type="openai",
        model=model,
        endpoint="https://example.invalid/v1",
        api_key="k",
        temperature=0.7,
        max_tokens=64,
        timeout=30.0,
    )


def _response(usage: dict[str, Any] | None, model: str | None = None) -> LLMResponse:
    """解析后的 LLM 响应（``model`` 是供应商回显名——记录器不得以它判定与定价）."""
    return LLMResponse(content="ok", finish_reason="stop", usage=usage, model=model or "snapshot-2026-12-01")


def _recorder(
    *,
    ledger: AsyncMock | None = None,
    metrics: MagicMock | None = None,
    cost_calculator: CostCalculator | None = None,
    cloud_models: frozenset[str] = frozenset({_CLOUD_MODEL}),
) -> tuple[LLMUsageRecorder, AsyncMock, MagicMock]:
    """构造记录器与两支替身（成本计算用真实领域服务）。"""
    ledger_mock = ledger or AsyncMock(spec=TokenUsageLedgerPort)
    metrics_mock = metrics or MagicMock(spec=MetricsPort)
    recorder = LLMUsageRecorder(
        ledger=ledger_mock,
        metrics=metrics_mock,
        cost_calculator=cost_calculator or _calculator(),
        cloud_models=cloud_models,
        clock=lambda: _NOW,
    )
    return recorder, ledger_mock, metrics_mock


class TestUsageExtraction:
    """用量缺失或畸形的防御。"""

    @pytest.mark.parametrize(
        "usage",
        [
            None,
            {},
            {"prompt_tokens": 10},
            {"completion_tokens": 5},
            {"prompt_tokens": None, "completion_tokens": 5},
            {"prompt_tokens": 1.5, "completion_tokens": 5},
            {"prompt_tokens": True, "completion_tokens": 5},
        ],
        ids=["none", "empty", "no-completion", "no-prompt", "null-prompt", "float-prompt", "bool-prompt"],
    )
    async def test_malformed_usage_records_nothing(self, usage: dict[str, Any] | None) -> None:
        """usage 缺失或任一 token 缺失/非整数（bool 排除）：账本与 metrics 零调用、不抛异常."""
        recorder, ledger, metrics = _recorder()

        await recorder.record(_response(usage), _config(), call_kind="generate", duration_seconds=0.5)

        ledger.record.assert_not_called()
        metrics.record_token_usage.assert_not_called()
        metrics.record_cost.assert_not_called()

    async def test_extra_usage_keys_are_ignored(self) -> None:
        """usage 里的 total_tokens 等附加键不参与入账（合计由前两者重算）."""
        recorder, ledger, _ = _recorder()

        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 999}),
            _config(),
            call_kind="generate",
            duration_seconds=0.5,
        )

        record = ledger.record.call_args.args[0]
        assert record.consumption.total_tokens == 15


class TestRouteClassification:
    """路由类型按生效模型名是否命中云端集合判定。"""

    async def test_model_in_cloud_set_is_cloud(self) -> None:
        """命中云端集合 → cloud."""
        recorder, ledger, metrics = _recorder()
        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}),
            _config(_CLOUD_MODEL),
            call_kind="generate",
            duration_seconds=0.5,
        )
        assert ledger.record.call_args.args[0].route_type == "cloud"
        assert metrics.record_token_usage.call_args.args[3] == "cloud"

    async def test_model_outside_cloud_set_is_local(self) -> None:
        """未命中云端集合 → local."""
        recorder, ledger, metrics = _recorder()
        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}),
            _config(_LOCAL_MODEL),
            call_kind="generate",
            duration_seconds=0.5,
        )
        assert ledger.record.call_args.args[0].route_type == "local"
        assert metrics.record_token_usage.call_args.args[3] == "local"

    async def test_effective_model_comes_from_config_not_response_echo(self) -> None:
        """生效模型名取 config.model：响应回显带日期的快照名时仍按 config.model 判定与定价."""
        calculator = _calculator()
        recorder, ledger, metrics = _recorder(cost_calculator=calculator)
        response = _response({"prompt_tokens": 1000, "completion_tokens": 1000}, model="qwen-max-2026-12-01")

        await recorder.record(response, _config(_CLOUD_MODEL), call_kind="generate", duration_seconds=0.5)

        record = ledger.record.call_args.args[0]
        assert record.model == _CLOUD_MODEL
        assert metrics.record_token_usage.call_args.args[2] == _CLOUD_MODEL
        assert record.cost_cny == calculator.calculate(TokenConsumption(1000, 1000), "cloud", _CLOUD_MODEL)


class TestCostAndRecordShape:
    """成本计算与明细形态。"""

    @pytest.mark.parametrize(("route_type", "model"), [("cloud", _CLOUD_MODEL), ("local", _LOCAL_MODEL)])
    async def test_cost_equals_cost_calculator_for_same_arguments(self, route_type: str, model: str) -> None:
        """成本 = CostCalculator.calculate(TokenConsumption(prompt, completion), route_type, model)."""
        calculator = _calculator()
        recorder, ledger, metrics = _recorder(cost_calculator=calculator)
        await recorder.record(
            _response({"prompt_tokens": 300, "completion_tokens": 120}),
            _config(model),
            call_kind="generate",
            duration_seconds=1.0,
        )
        expected = calculator.calculate(TokenConsumption(300, 120), route_type, model)
        assert ledger.record.call_args.args[0].cost_cny == expected
        assert metrics.record_cost.call_args.args == (expected, model, route_type)

    @pytest.mark.parametrize("call_kind", ["generate", "structured_generate"])
    async def test_call_kind_and_latency_are_passed_through(self, call_kind: str) -> None:
        """调用类型原样进入明细；耗时（秒）转毫秒取整."""
        recorder, ledger, _ = _recorder()
        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}), _config(), call_kind=call_kind, duration_seconds=1.2346
        )
        record = ledger.record.call_args.args[0]
        assert record.call_kind == call_kind
        assert record.latency_ms == 1235
        assert record.occurred_at == _NOW

    async def test_negative_duration_is_clamped_to_zero(self) -> None:
        """负耗时钳位为 0（时钟回拨形态不得让入账抛 242）。"""
        recorder, ledger, _ = _recorder()
        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}), _config(), call_kind="generate", duration_seconds=-0.01
        )
        assert ledger.record.call_args.args[0].latency_ms == 0

    async def test_unknown_model_falls_back_to_route_default_price(self) -> None:
        """未知模型（不在价目表）：CostCalculator 回退路由缺省价，不抛异常."""
        recorder, ledger, _ = _recorder()
        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}),
            _config("totally-unknown-model"),
            call_kind="generate",
            duration_seconds=0.5,
        )
        assert ledger.record.call_args.args[0].cost_cny >= 0

    async def test_invalid_call_kind_is_rejected_by_the_record_value_object(self) -> None:
        """非法调用类型由 TokenUsageRecord 的取值域守卫拒绝（242）——在 metrics 转发之后、入账之前."""
        recorder, ledger, metrics = _recorder()
        with pytest.raises(EntityValidationError, match="call_kind"):
            await recorder.record(
                _response({"prompt_tokens": 10, "completion_tokens": 5}), _config(), call_kind="embed", duration_seconds=0.5
            )
        ledger.record.assert_not_called()
        metrics.record_token_usage.assert_called_once()


class TestForwardingOrderAndFailure:
    """调用序列与失败语义。"""

    async def test_metrics_is_forwarded_before_the_ledger(self) -> None:
        """序列：record_token_usage → record_cost → 账本 record（进程内转发在前、IO 在后）."""
        order: list[str] = []
        ledger = AsyncMock(spec=TokenUsageLedgerPort)
        metrics = MagicMock(spec=MetricsPort)

        async def _ledger_record(record: Any) -> None:
            order.append("ledger")

        metrics.record_token_usage.side_effect = lambda *args: order.append("token_usage")
        metrics.record_cost.side_effect = lambda *args: order.append("cost")
        ledger.record.side_effect = _ledger_record
        recorder = LLMUsageRecorder(
            ledger=ledger, metrics=metrics, cost_calculator=_calculator(), cloud_models=frozenset({_CLOUD_MODEL})
        )

        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}), _config(), call_kind="generate", duration_seconds=0.5
        )

        assert order == ["token_usage", "cost", "ledger"]

    async def test_ledger_failure_propagates_after_metrics_was_forwarded(self) -> None:
        """账本抛错：异常原样上抛（记录器不吞），且 metrics 已转发（用量已实际发生，计数器不漏记）."""
        ledger = AsyncMock(spec=TokenUsageLedgerPort)
        ledger.record.side_effect = RuntimeError("ledger down")
        recorder, _, metrics = _recorder(ledger=ledger)

        with pytest.raises(RuntimeError, match="ledger down"):
            await recorder.record(
                _response({"prompt_tokens": 10, "completion_tokens": 5}), _config(), call_kind="generate", duration_seconds=0.5
            )

        metrics.record_token_usage.assert_called_once()
        metrics.record_cost.assert_called_once()

    def test_dependencies_are_keyword_only(self) -> None:
        """构造签名 keyword-only：位置传参被拒."""
        positional_arguments: list[Any] = [
            AsyncMock(spec=TokenUsageLedgerPort),
            MagicMock(spec=MetricsPort),
            _calculator(),
            frozenset(),
        ]
        constructor: Any = LLMUsageRecorder
        with pytest.raises(TypeError):
            constructor(*positional_arguments)

    async def test_default_clock_stamps_the_current_utc_moment(self) -> None:
        """未注入时钟：入账时刻取当前 UTC 时刻（带时区、与本机时钟相差数秒以内）."""
        ledger = AsyncMock(spec=TokenUsageLedgerPort)
        recorder = LLMUsageRecorder(
            ledger=ledger,
            metrics=MagicMock(spec=MetricsPort),
            cost_calculator=_calculator(),
            cloud_models=frozenset({_CLOUD_MODEL}),
        )
        before = datetime.now(UTC)

        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}), _config(), call_kind="generate", duration_seconds=0.0
        )

        occurred_at = ledger.record.call_args.args[0].occurred_at
        assert occurred_at.tzinfo is not None
        assert before <= occurred_at <= datetime.now(UTC)


class TestMetricsCallArguments:
    """metrics 两个计数器的实参形态（既有调用方全位置传参）。"""

    async def test_counter_arguments(self) -> None:
        """record_token_usage(prompt, completion, model, route_type) 与 record_cost(cost, model, route_type)."""
        recorder, _, metrics = _recorder()
        await recorder.record(
            _response({"prompt_tokens": 10, "completion_tokens": 5}), _config(), call_kind="generate", duration_seconds=0.5
        )
        assert metrics.record_token_usage.call_args == call(10, 5, _CLOUD_MODEL, "cloud")
        assert metrics.record_cost.call_args.args[1:] == (_CLOUD_MODEL, "cloud")


class TestRecorderFactory:
    """工厂：云端模型名集合取自 UDMR 配置的 cloud_configs（不以主开关门控）。"""

    def test_cloud_models_come_from_cloud_configs_regardless_of_master_switch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """UDMR_ENABLED=false 时工厂仍从 cloud_configs 提取集合；停用项在解析时已被滤除."""
        from src.infrastructure.config.token_usage import build_llm_usage_recorder

        for index in range(10):
            for suffix in (
                "MODEL",
                "ENABLED",
                "ENDPOINT",
                "API_KEY",
                "API_TYPE",
                "MAX_TOKENS",
                "TEMPERATURE",
                "PRICE_INPUT",
                "PRICE_OUTPUT",
            ):
                monkeypatch.delenv(f"UDMR_CLOUD_{index}_{suffix}", raising=False)
        monkeypatch.setenv("UDMR_ENABLED", "false")
        monkeypatch.setenv("UDMR_CLOUD_0_MODEL", "cloud-a")
        monkeypatch.setenv("UDMR_CLOUD_1_MODEL", "cloud-b")
        monkeypatch.setenv("UDMR_CLOUD_1_ENABLED", "false")
        ports: dict[str, Any] = {
            "token_usage_ledger": AsyncMock(spec=TokenUsageLedgerPort),
            "metrics": MagicMock(spec=MetricsPort),
            "cost_calculator": _calculator(),
        }
        resolver = MagicMock()
        resolver.resolve.side_effect = ports.__getitem__

        recorder = build_llm_usage_recorder(resolver)

        assert recorder._cloud_models == frozenset({"cloud-a"})
        assert recorder._ledger is ports["token_usage_ledger"]
        assert recorder._metrics is ports["metrics"]
        assert recorder._cost_calculator is ports["cost_calculator"]
