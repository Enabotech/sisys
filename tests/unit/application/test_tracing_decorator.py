"""@trace 装饰器单元测试（Story 5.7 — Task 2 TDD 循环 A）

覆盖装饰器五面：正常（span 自动创建 + 名正确）/ attributes 参数化写入 / 异常
（record_exception + status ERROR + re-raise 原异常——零吞异常）/ NoOp 降级
（全局未 set 零 span 主链等价——注入通道观察哨）/ functools.wraps 签名保真；
另锁定 SpanAttributeKeys/SpanNames 常量（键字符串单一真源——5.8/5.9 防拼写漂移）。

测试通道（SSOT）：装饰器走 OTel 全局 API——文件级 function-scope autouse
fixture 每用例「双复位 → 注入 provider 经 initialize 全局 set → teardown 双复位」
（R3-6：每用例自足对抗 xdist 分发不确定性，NoOp 用例无需尾序约束；全局未 set
前提用例[NoOp]同样前置双复位——前提测试条款 R3-2）。

Run with:
    poetry run pytest tests/unit/application/test_tracing_decorator.py -v
"""

from __future__ import annotations

from typing import Any, Generator

import pytest

from src.application.tracing import trace

_INSTRUMENTING_NAME = "sisys.agent"


@pytest.fixture(autouse=True)
def _tracing_global_channel() -> Generator[dict[str, Any], None, None]:
    """装饰器测试统一通道：注入 provider 经 initialize 全局 set（唯一通道）。

    每用例独立 provider/exporter（function-scope——NoOp 用例 reset 后不影响
    同 worker 后续用例）；teardown 双复位（复位义务正交条款）。
    """
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from src.infrastructure.config.phoenix import PhoenixConfig
    from src.infrastructure.monitoring.phoenix_tracer import PhoenixTracer

    PhoenixTracer.reset_for_testing()
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = PhoenixTracer(
        config=PhoenixConfig(enabled=True, endpoint="http://localhost:4317", project_name="sisys-agent", sampling_ratio=1.0),
        tracer_provider=provider,
    )
    assert tracer.initialize() is True
    channel = {"exporter": exporter, "provider": provider}
    yield channel
    PhoenixTracer.reset_for_testing()


class TestTraceDecorator:
    """@trace 装饰器五面（正常/属性/异常/NoOp/签名）。"""

    def test_decorated_async_span_created_with_name(self, _tracing_global_channel: dict[str, Any]) -> None:
        """正常面：被装饰 async 函数执行 → span 自动创建且名正确（epics 钦定名）。"""

        @trace("agent_execution")
        async def _sample(value: int) -> int:
            return value * 2

        import asyncio

        assert asyncio.new_event_loop().run_until_complete(_sample(21)) == 42
        spans = _tracing_global_channel["exporter"].get_finished_spans()
        assert [s.name for s in spans] == ["agent_execution"]

    def test_decorator_attributes_written(self, _tracing_global_channel: dict[str, Any]) -> None:
        """属性面：attributes 参数进入时批量写入。"""

        @trace("agent.plan", attributes={"phase.depth": 1, "phase.reentry": True})
        async def _sample() -> str:
            return "ok"

        import asyncio

        asyncio.new_event_loop().run_until_complete(_sample())
        span = _tracing_global_channel["exporter"].get_finished_spans()[0]
        assert span.attributes["phase.depth"] == 1
        assert span.attributes["phase.reentry"] is True

    def test_exception_recorded_status_error_and_reraise(self, _tracing_global_channel: dict[str, Any]) -> None:
        """异常面：record_exception + status ERROR + 原异常对象透传（零吞异常——装饰器不改异常语义）。

        R1-F4 后 record/status 由 OTel use_span __exit__ 框架兜底（装饰器无显式
        调用——双事件消除），exception 事件恰 1 是双事件消除的验证锚。
        """
        from opentelemetry.trace import StatusCode

        from src.domain.exceptions.agent_exceptions import AgentWorkflowError

        boom = AgentWorkflowError(agent_id="a1", phase="verify", reason="注入异常")

        @trace("agent.verify")
        async def _sample() -> None:
            raise boom

        import asyncio

        loop = asyncio.new_event_loop()
        with pytest.raises(AgentWorkflowError) as excinfo:
            loop.run_until_complete(_sample())
        loop.close()

        assert excinfo.value is boom, "应透传同一异常对象（零吞异常）"
        span = _tracing_global_channel["exporter"].get_finished_spans()[0]
        assert span.status.status_code == StatusCode.ERROR
        exception_events = [e for e in span.events if e.name == "exception"]
        assert len(exception_events) == 1, "exception 事件应恰 1（框架 __exit__ 兜底——R1-F4 双事件消除）"

    def test_cancelled_error_passes_through_with_unset_status(self, _tracing_global_channel: dict[str, Any]) -> None:
        """CancelledError 面（R1-F4 现状锁定）：BaseException 原样透传 + span 已 end 但 UNSET 零事件。

        OTel use_span 有意只处理 Exception 子类不处理 BaseException（#4484——
        取消≠错误）；装饰器无 except 分支不拦截——本用例锁定该设计语义，防止
        未来「顺手加 BaseException 记录」引入与框架语义的静默分叉。
        """
        import asyncio

        from opentelemetry.trace import StatusCode

        @trace("agent.execute")
        async def _sample() -> None:
            raise asyncio.CancelledError()

        loop = asyncio.new_event_loop()
        with pytest.raises(asyncio.CancelledError):
            loop.run_until_complete(_sample())
        loop.close()

        span = _tracing_global_channel["exporter"].get_finished_spans()[0]
        assert span.status.status_code == StatusCode.UNSET, "CancelledError 应 UNSET（OTel #4484——取消≠错误）"
        assert not [e for e in span.events if e.name == "exception"], "CancelledError 不记 exception 事件（框架有意设计）"

    def test_noop_zero_span_when_global_unset(self) -> None:
        """NoOp 面：全局未 set（proxy 态前提）零 span 且主链行为等价（观察哨恒零——无旁路泄漏）。

        R1-F3：补跑后 proxy 判据——封堵「装饰器实现内自动 initialize 自建
        provider」的错误实现漏网（跑后全局仍应 proxy）。
        """
        import asyncio

        import opentelemetry.trace as otel_trace
        from opentelemetry.trace import ProxyTracerProvider

        from src.infrastructure.monitoring.phoenix_tracer import PhoenixTracer

        PhoenixTracer.reset_for_testing()  # 前提测试条款：NoOp 断言「未 set」前置双复位
        assert isinstance(otel_trace.get_tracer_provider(), ProxyTracerProvider), "NoOp 前提：全局应 proxy 态"

        sentinel_provider, sentinel_exporter = _make_sentinel()  # 注入通道待命不 initialize（读法丙）

        @trace("agent_execution")
        async def _sample(value: int) -> int:
            return value + 1

        loop = asyncio.new_event_loop()
        assert loop.run_until_complete(_sample(41)) == 42  # NoOp 下主链行为等价
        loop.close()

        assert len(sentinel_exporter.get_finished_spans()) == 0, "观察哨应零 span（无旁路泄漏）"
        assert isinstance(otel_trace.get_tracer_provider(), ProxyTracerProvider), (
            "跑后全局仍应 proxy 态（R1-F3——封堵装饰器自动 initialize 错误实现）"
        )

    def test_wraps_signature_preserved(self) -> None:
        """签名面：functools.wraps 保 __name__/__doc__/__wrapped__（mypy 泛型签名不窄化前提）。"""

        @trace("agent.reflect")
        async def _documented_method(arg_a: str, arg_b: int = 3) -> str:
            """docstring 锚."""
            return arg_a * arg_b

        assert _documented_method.__name__ == "_documented_method"
        assert _documented_method.__doc__ == "docstring 锚."
        assert hasattr(_documented_method, "__wrapped__")


class TestSpanConstants:
    """SpanAttributeKeys/SpanNames 常量锁定（键字符串单一真源——AC-3.2 元断言）。"""

    def test_eval_drift_four_keys_literal(self) -> None:
        """四键逐字断言（epics 三键 + confidence_accuracy 键形增设）。"""
        from src.application.ports.agent_tracing import SpanAttributeKeys

        assert SpanAttributeKeys.EVAL_HALLUCINATION_SCORE == "eval.hallucination_score"
        assert SpanAttributeKeys.EVAL_CONTEXT_RELEVANCE == "eval.context_relevance"
        assert SpanAttributeKeys.EVAL_CONFIDENCE_ACCURACY == "eval.confidence_accuracy"
        assert SpanAttributeKeys.DRIFT_DETECTED == "drift.detected"

    def test_mvp_ten_keys_literal(self) -> None:
        """MVP 十项键常量逐字（数据源钉死见 AC-3）。"""
        from src.application.ports.agent_tracing import SpanAttributeKeys

        expected = {
            "AGENT_ID": "agent.id",
            "AGENT_NAME": "agent.name",
            "AGENT_ROLE": "agent.role",
            "AGENT_STARTUP_CONTEXT_TOKENS": "agent.startup_context_tokens",
            "AGENT_ACTIVE_SKILL_COUNT": "agent.active_skill_count",
            "WORKFLOW_STATUS": "workflow.status",
            "WORKFLOW_RETRY_COUNT": "workflow.retry_count",
            "WORKFLOW_EXECUTED_PHASES": "workflow.executed_phases",
            "EVAL_CONFIDENCE": "eval.confidence",
            "EVIDENCE_INPUT_HASH": "evidence.input_hash",
        }
        for attr, literal in expected.items():
            assert getattr(SpanAttributeKeys, attr) == literal

    def test_epics_three_keys_subset_meta(self) -> None:
        """子集式元断言（R1-4）：epics L1726-1728 三键 ⊆ 注册表且逐字相等。"""
        from src.application.ports.agent_tracing import SpanAttributeKeys

        epics_keys = {"eval.hallucination_score", "eval.context_relevance", "drift.detected"}
        registered = {
            value for name, value in vars(SpanAttributeKeys).items() if not name.startswith("_") and isinstance(value, str)
        }
        assert epics_keys <= registered

    def test_span_names_constants(self) -> None:
        """SpanNames 常量：agent_execution 根（epics 钦定）+ agent. 前缀（对齐 executed_phases 枚举）。"""
        from src.application.ports.agent_tracing import SpanNames

        assert SpanNames.AGENT_EXECUTION == "agent_execution"
        assert SpanNames.PHASE_PREFIX == "agent."

    def test_health_dashboard_span_names_literal(self) -> None:
        """Story 7-4：仪表盘根 span、探测子 span 与分段子 span 前缀的字面值（AC-6 元断言）."""
        from src.application.ports.agent_tracing import SpanNames

        assert SpanNames.HEALTH_DASHBOARD == "health_dashboard"
        assert SpanNames.HEALTH_PROBE == "health.probe"
        assert SpanNames.HEALTH_SECTION_PREFIX == "health.section."

    def test_health_dashboard_twenty_attribute_keys_literal(self) -> None:
        """Story 7-4：仪表盘 20 个 span 属性键逐字锁定（键字符串单一真源——防拼写漂移）."""
        from src.application.ports.agent_tracing import SpanAttributeKeys

        expected = {
            "HEALTH_STATUS": "health.status",
            "HEALTH_BUILD_DEGRADED": "health.build_degraded",
            "HEALTH_FAILED_COMPONENTS": "health.failed_components",
            "AGENTS_ACTIVE": "agents.active",
            "AGENTS_FAILED": "agents.failed",
            "RETRIEVAL_HYBRID_P95_MS": "retrieval.hybrid.p95_ms",
            "RETRIEVAL_LAYERED_P95_MS": "retrieval.layered.p95_ms",
            "TOKEN_TODAY_TOTAL_TOKENS": "token.today.total_tokens",
            "TOKEN_MONTH_TOTAL_TOKENS": "token.month.total_tokens",
            "TOKEN_MONTH_COST_CNY": "token.month.cost_cny",
            "CACHE_HIT_RATE": "cache.hit_rate",
            "EVENTS_OUTBOX_PENDING": "events.outbox_pending",
            "EVENTS_OUTBOX_OLDEST_PENDING_AGE_SECONDS": "events.outbox_oldest_pending_age_seconds",
            "EVENTS_DEAD_LETTERS_PENDING": "events.dead_letters_pending",
            "EVENTS_EXCEPTION_TOTAL": "events.exception_total",
            "HEALTH_COMPONENT": "health.component",
            "HEALTH_COMPONENT_STATUS": "health.component_status",
            "HEALTH_LATENCY_MS": "health.latency_ms",
            "HEALTH_SECTION_AVAILABLE": "health.section.available",
            "HEALTH_SECTION_DEGRADED": "health.section.degraded",
        }
        assert len(expected) == 20
        for attr, literal in expected.items():
            assert getattr(SpanAttributeKeys, attr) == literal, attr


def _make_sentinel() -> tuple[Any, Any]:
    """注入通道观察哨材料（不 set 全局——守护「不经全局的旁路泄漏」）。"""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
