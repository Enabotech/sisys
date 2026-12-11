"""健康度仪表盘读侧 DTO 族与端口契约单测（Story 7-4——Task 6A）

覆盖面：
- 各 DTO 的合法构造与字段往返
- 构造守卫（违例抛 ``EntityValidationError``，EXCEPTION_242）：计数非负、命中率闭区间、时间带时区、
  ``agent_id`` 非空、``max_sessions`` 为正整数、合计恒等式
- ``LatencyStat.within_target`` 与 ``p95_ms`` / 样本数的 None 关系（阈值取 ``MIN_SAMPLES_FOR_TARGET`` 常量——
  双向：左条件成立时必须为 None，不成立时必须为布尔）
- 段哨兵不变量：``available=False`` 必带 ``degraded=True``；``degraded=False`` 时 ``error_code`` 为 None；
  ``ComponentsSection`` 哨兵恒为可用且未降级
- 顶层守卫：``status == healthy`` 的快照不得带降级段，也不得 ``build_degraded=True``
- ``ExceptionCounts``：``total`` 等于 ``by_code`` 之和、``server_errors`` 不超过 ``total``
- ``HealthDashboardPort`` 是 ``runtime_checkable`` Protocol 且声明 ``build_dashboard``

Run with:
    poetry run pytest tests/unit/application/ports/test_health_dashboard.py -v
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.application.ports.health_dashboard import (
    MIN_SAMPLES_FOR_TARGET,
    AgentHealth,
    AgentsSection,
    CacheSection,
    ComponentsSection,
    EventsSection,
    ExceptionCounts,
    HealthDashboard,
    HealthDashboardPort,
    LatencySection,
    LatencyStat,
    ModelTokenUsage,
    OutboxBacklog,
    TokenTrendPoint,
    TokenUsageSection,
)
from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.component_health import ComponentProbeResult, ComponentSpec
from src.domain.value_objects.health_status import HealthStatus
from src.domain.value_objects.token_usage import TokenUsageTotals

_NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
_NAIVE = datetime(2026, 12, 10, 9, 30)
_SPEC = ComponentSpec(name="postgresql", critical=True)
_TARGET_MS = 800.0
_WINDOW_SECONDS = 600


def _expect_242(dto: Any, **fields: Any) -> EntityValidationError:
    """以给定字段构造 DTO，断言抛 242 并返回异常（断言失败时构造成功即红）."""
    with pytest.raises(EntityValidationError) as exc_info:
        dto(**fields)
    assert exc_info.value.code == "EXCEPTION_242"
    return exc_info.value


def _healthy_component(name: str = "postgresql") -> ComponentProbeResult:
    """健康组件探测结果."""
    return ComponentProbeResult(name=name, critical=True, status=HealthStatus.HEALTHY, latency_ms=1.5, detail=None)


def _latency_stat(**overrides: Any) -> dict[str, Any]:
    """LatencyStat 的合法字段样本（样本充足、p95 达标）."""
    fields: dict[str, Any] = {
        "operation": "retrieval.hybrid",
        "sample_count": 25,
        "p50_ms": 300.0,
        "p95_ms": 700.0,
        "p99_ms": 750.0,
        "max_ms": 780.0,
        "window_seconds": _WINDOW_SECONDS,
        "target_p95_ms": _TARGET_MS,
        "within_target": True,
    }
    fields.update(overrides)
    return fields


def _agent_health(**overrides: Any) -> dict[str, Any]:
    """AgentHealth 的合法字段样本."""
    fields: dict[str, Any] = {
        "agent_id": "11111111-1111-1111-1111-111111111111",
        "name": "ceo-agent",
        "role": "ceo",
        "status": "running",
        "health": HealthStatus.HEALTHY,
        "failure_reason": "",
        "updated_at": _NOW,
        "overall_score": 0.9,
        "hallucination_score": 0.1,
        "context_relevance": 0.8,
        "confidence_accuracy": 0.7,
    }
    fields.update(overrides)
    return fields


def _agents_section(**overrides: Any) -> dict[str, Any]:
    """AgentsSection 的合法字段样本."""
    fields: dict[str, Any] = {
        "items": (),
        "active_sessions": 0,
        "failed_count": 0,
        "max_sessions": 10,
        "available": True,
        "degraded": False,
        "error_code": None,
    }
    fields.update(overrides)
    return fields


def _components_section(**overrides: Any) -> dict[str, Any]:
    """ComponentsSection 的合法字段样本."""
    fields: dict[str, Any] = {
        "items": (_healthy_component(),),
        "available": True,
        "degraded": False,
        "error_code": None,
    }
    fields.update(overrides)
    return fields


def _latency_section(**overrides: Any) -> dict[str, Any]:
    """LatencySection 的合法字段样本."""
    fields: dict[str, Any] = {
        "items": (LatencyStat(**_latency_stat()),),
        "available": True,
        "degraded": False,
        "error_code": None,
    }
    fields.update(overrides)
    return fields


def _zero_totals() -> TokenUsageTotals:
    """零合计."""
    return TokenUsageTotals(calls=0, prompt_tokens=0, completion_tokens=0, total_tokens=0, cost_cny=0.0)


def _tokens_section(**overrides: Any) -> dict[str, Any]:
    """TokenUsageSection 的合法字段样本."""
    fields: dict[str, Any] = {
        "today": _zero_totals(),
        "month": _zero_totals(),
        "trend": (TokenTrendPoint(hour_start=_NOW, calls=0, total_tokens=0),),
        "by_model": (),
        "today_start": _NOW.replace(hour=0, minute=0),
        "month_start": _NOW.replace(day=1, hour=0, minute=0),
        "trend_start": _NOW - timedelta(hours=23),
        "available": True,
        "degraded": False,
        "error_code": None,
    }
    fields.update(overrides)
    return fields


def _cache_section(**overrides: Any) -> dict[str, Any]:
    """CacheSection 的合法字段样本."""
    fields: dict[str, Any] = {
        "hit_rate": 0.75,
        "hits": 3,
        "misses": 1,
        "estimated_tokens_saved": 900,
        "available": True,
        "degraded": False,
        "error_code": None,
    }
    fields.update(overrides)
    return fields


def _events_section(**overrides: Any) -> dict[str, Any]:
    """EventsSection 的合法字段样本（三子源齐全）."""
    fields: dict[str, Any] = {
        "outbox": OutboxBacklog(counts_by_status={"pending": 2}, oldest_pending_age_seconds=12.5),
        "dead_letters_pending": 0,
        "exceptions": ExceptionCounts(total=0, server_errors=0, by_code={}),
        "available": True,
        "degraded": False,
        "error_code": None,
    }
    fields.update(overrides)
    return fields


def _dashboard(**overrides: Any) -> dict[str, Any]:
    """HealthDashboard 的合法全健康样本."""
    fields: dict[str, Any] = {
        "generated_at": _NOW,
        "status": HealthStatus.HEALTHY,
        "build_degraded": False,
        "components": ComponentsSection(**_components_section()),
        "agents": AgentsSection(**_agents_section()),
        "latency": LatencySection(**_latency_section()),
        "tokens": TokenUsageSection(**_tokens_section()),
        "cache": CacheSection(**_cache_section()),
        "events": EventsSection(**_events_section()),
    }
    fields.update(overrides)
    return fields


def _degraded(section: Any, **fields: Any) -> Any:
    """把段的合法样本改为「不可用且已降级」形态（带异常码）."""
    return section(**{**fields, "available": False, "degraded": True, "error_code": "EXCEPTION_103"})


# ===================================================================
# 常量与端口
# ===================================================================


class TestPortContract:
    """端口与常量."""

    def test_sample_threshold_constant_is_twenty(self) -> None:
        """样本下限字面锁：20（nearest-rank 的 P95 在 n ≤ 19 时恒等于最大值）."""
        assert MIN_SAMPLES_FOR_TARGET == 20

    def test_port_is_runtime_checkable_and_declares_build(self) -> None:
        """HealthDashboardPort 是 runtime_checkable Protocol 且声明 async build_dashboard."""
        import inspect

        assert getattr(HealthDashboardPort, "_is_runtime_protocol", False)
        assert inspect.iscoroutinefunction(HealthDashboardPort.build_dashboard)

    def test_service_stub_satisfies_the_port(self) -> None:
        """实现 build_dashboard 的对象满足 Protocol（运行态判定按方法存在性）."""

        class _Stub:
            async def build_dashboard(self) -> HealthDashboard:
                raise NotImplementedError

        assert isinstance(_Stub(), HealthDashboardPort)


# ===================================================================
# 条目 DTO
# ===================================================================


class TestAgentHealth:
    """AgentHealth 条目."""

    def test_constructs_with_all_fields(self) -> None:
        """合法构造且字段逐值往返；无评估记录时四个分数为 None 是合法形态."""
        item = AgentHealth(**_agent_health())
        assert (item.agent_id, item.name, item.role, item.status) == (
            "11111111-1111-1111-1111-111111111111",
            "ceo-agent",
            "ceo",
            "running",
        )
        assert item.health is HealthStatus.HEALTHY and item.failure_reason == ""
        bare = AgentHealth(
            **_agent_health(overall_score=None, hallucination_score=None, context_relevance=None, confidence_accuracy=None)
        )
        assert (bare.overall_score, bare.hallucination_score, bare.context_relevance, bare.confidence_accuracy) == (None,) * 4

    @pytest.mark.parametrize("agent_id", ["", "   "])
    def test_blank_agent_id_rejected(self, agent_id: str) -> None:
        """agent_id 空白抛 242."""
        _expect_242(AgentHealth, **_agent_health(agent_id=agent_id))

    def test_naive_updated_at_rejected(self) -> None:
        """updated_at 不带时区抛 242."""
        _expect_242(AgentHealth, **_agent_health(updated_at=_NAIVE))


class TestLatencyStat:
    """LatencyStat 的达标标志与样本数关系."""

    def test_constructs_with_sufficient_samples(self) -> None:
        """样本充足：within_target 是布尔."""
        stat = LatencyStat(**_latency_stat())
        assert stat.within_target is True and stat.sample_count == 25

    def test_none_p95_requires_none_flag(self) -> None:
        """p95_ms 为 None 时 within_target 必须为 None（零样本空态）."""
        stat = LatencyStat(
            **_latency_stat(sample_count=0, p50_ms=None, p95_ms=None, p99_ms=None, max_ms=None, within_target=None)
        )
        assert stat.within_target is None and stat.sample_count == 0
        _expect_242(
            LatencyStat,
            **_latency_stat(sample_count=0, p50_ms=None, p95_ms=None, p99_ms=None, max_ms=None, within_target=False),
        )

    @pytest.mark.parametrize("within", [True, False])
    def test_insufficient_samples_require_none_flag(self, within: bool) -> None:
        """样本数恰为下限减一：p95 超标也不得给出达标结论（抛 242）."""
        _expect_242(LatencyStat, **_latency_stat(sample_count=MIN_SAMPLES_FOR_TARGET - 1, within_target=within))

    @pytest.mark.parametrize("within", [True, False])
    def test_samples_at_threshold_allow_a_verdict(self, within: bool) -> None:
        """样本数恰为下限：达标与否都必须给出布尔结论."""
        threshold = MIN_SAMPLES_FOR_TARGET
        assert LatencyStat(**_latency_stat(sample_count=threshold, within_target=within)).within_target is within

    def test_sufficient_samples_require_a_verdict(self) -> None:
        """p95 有值且样本充足时 within_target 为 None 抛 242（「为 None 当且仅当」的双向守卫）."""
        _expect_242(LatencyStat, **_latency_stat(within_target=None))

    @pytest.mark.parametrize(
        "overrides",
        [{"sample_count": -1}, {"window_seconds": 0}, {"target_p95_ms": -1.0}],
        ids=["negative-samples", "non-positive-window", "negative-target"],
    )
    def test_invalid_numeric_fields_rejected(self, overrides: dict[str, Any]) -> None:
        """样本数负、窗口非正、目标负各抛 242."""
        _expect_242(LatencyStat, **_latency_stat(**overrides))


class TestUsageEntries:
    """TokenTrendPoint / ModelTokenUsage 条目."""

    def test_trend_point_constructs(self) -> None:
        """合法构造."""
        point = TokenTrendPoint(hour_start=_NOW, calls=3, total_tokens=150)
        assert (point.calls, point.total_tokens) == (3, 150)

    @pytest.mark.parametrize("field", ["calls", "total_tokens"])
    def test_trend_point_negative_rejected(self, field: str) -> None:
        """计数负抛 242."""
        _expect_242(TokenTrendPoint, **{"hour_start": _NOW, "calls": 1, "total_tokens": 1, field: -1})

    def test_trend_point_naive_hour_rejected(self) -> None:
        """hour_start 不带时区抛 242."""
        _expect_242(TokenTrendPoint, hour_start=_NAIVE, calls=1, total_tokens=1)

    def test_model_usage_constructs(self) -> None:
        """合法构造."""
        usage = ModelTokenUsage(
            model="m", route_type="cloud", calls=1, prompt_tokens=10, completion_tokens=5, total_tokens=15, cost_cny=0.5
        )
        assert (usage.model, usage.route_type, usage.total_tokens) == ("m", "cloud", 15)

    @pytest.mark.parametrize(
        "overrides",
        [{"calls": -1}, {"prompt_tokens": -1}, {"completion_tokens": -1}, {"total_tokens": -1}, {"cost_cny": -0.1}],
        ids=["calls", "prompt", "completion", "total", "cost"],
    )
    def test_model_usage_negative_rejected(self, overrides: dict[str, Any]) -> None:
        """任一计数或成本为负抛 242."""
        _expect_242(
            ModelTokenUsage,
            **{
                "model": "m",
                "route_type": "cloud",
                "calls": 1,
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "cost_cny": 0.5,
                **overrides,
            },
        )


class TestOutboxBacklog:
    """OutboxBacklog 子源载荷."""

    def test_constructs_with_pending_rows(self) -> None:
        """合法构造：只含实际出现的状态键、年龄为浮点."""
        backlog = OutboxBacklog(counts_by_status={"pending": 2, "published": 5}, oldest_pending_age_seconds=12.5)
        assert backlog.counts_by_status == {"pending": 2, "published": 5}
        assert backlog.oldest_pending_age_seconds == 12.5

    def test_no_pending_rows_is_none_age(self) -> None:
        """无待发布行：年龄为 None、计数字典可以为空."""
        backlog = OutboxBacklog(counts_by_status={}, oldest_pending_age_seconds=None)
        assert backlog.counts_by_status == {} and backlog.oldest_pending_age_seconds is None

    @pytest.mark.parametrize(
        "overrides",
        [
            {"counts_by_status": {"pending": -1}, "oldest_pending_age_seconds": None},
            {"counts_by_status": {}, "oldest_pending_age_seconds": -0.5},
        ],
        ids=["negative-count", "negative-age"],
    )
    def test_negative_values_rejected(self, overrides: dict[str, Any]) -> None:
        """计数负、年龄负各抛 242."""
        valid: dict[str, Any] = {"counts_by_status": {"pending": 1}, "oldest_pending_age_seconds": 1.0}
        _expect_242(OutboxBacklog, **{**valid, **overrides})


class TestExceptionCounts:
    """ExceptionCounts 子源载荷."""

    def test_constructs_and_sums(self) -> None:
        """合法构造：total 等于 by_code 之和、server_errors 是其子集."""
        counts = ExceptionCounts(total=10, server_errors=4, by_code={"EXCEPTION_103": 4, "EXCEPTION_205": 6})
        assert counts.total == sum(counts.by_code.values()) == 10
        assert 0 <= counts.server_errors <= counts.total

    def test_total_must_equal_sum_of_by_code(self) -> None:
        """total 与 by_code 之和不等抛 242."""
        _expect_242(ExceptionCounts, total=9, server_errors=0, by_code={"EXCEPTION_103": 4, "EXCEPTION_205": 6})

    @pytest.mark.parametrize(
        "fields",
        [
            {"total": 5, "server_errors": -1, "by_code": {"EXCEPTION_103": 5}},
            {"total": 5, "server_errors": 6, "by_code": {"EXCEPTION_103": 5}},
        ],
        ids=["negative-server-errors", "server-errors-over-total"],
    )
    def test_server_errors_must_stay_within_total(self, fields: dict[str, Any]) -> None:
        """server_errors 为负或超过 total 抛 242."""
        _expect_242(ExceptionCounts, **fields)

    def test_negative_code_count_rejected(self) -> None:
        """by_code 的计数为负抛 242."""
        _expect_242(ExceptionCounts, total=-1, server_errors=0, by_code={"EXCEPTION_103": -1})


# ===================================================================
# 段 DTO
# ===================================================================


class TestSectionSentinels:
    """六个数据段的公共哨兵不变量."""

    @pytest.mark.parametrize(
        ("name", "section", "sample"),
        [
            ("agents", AgentsSection, _agents_section()),
            ("components", ComponentsSection, _components_section()),
            ("latency", LatencySection, _latency_section()),
            ("tokens", TokenUsageSection, _tokens_section()),
            ("cache", CacheSection, _cache_section()),
            ("events", EventsSection, _events_section()),
        ],
    )
    @pytest.mark.parametrize("error_code", [None, "EXCEPTION_103"], ids=["without-code", "with-code"])
    def test_unavailable_section_must_be_degraded(
        self, name: str, section: Any, sample: dict[str, Any], error_code: str | None
    ) -> None:
        """available=False 而 degraded=False 抛 242（不可用必降级——带不带异常码都拦）."""
        _expect_242(section, **{**sample, "available": False, "degraded": False, "error_code": error_code})

    @pytest.mark.parametrize(
        ("name", "section", "sample"),
        [
            ("agents", AgentsSection, _agents_section()),
            ("latency", LatencySection, _latency_section()),
            ("tokens", TokenUsageSection, _tokens_section()),
            ("cache", CacheSection, _cache_section()),
            ("events", EventsSection, _events_section()),
        ],
    )
    def test_undegraded_section_carries_no_error_code(self, name: str, section: Any, sample: dict[str, Any]) -> None:
        """degraded=False 而 error_code 非 None 抛 242."""
        _expect_242(section, **{**sample, "available": True, "degraded": False, "error_code": "EXCEPTION_103"})

    def test_events_section_may_be_available_and_degraded(self) -> None:
        """events 段允许 available=True、degraded=True 且带异常码（单子源失败）."""
        section = EventsSection(**_events_section(degraded=True, error_code="EXCEPTION_103", dead_letters_pending=None))
        assert section.available is True and section.degraded is True and section.error_code == "EXCEPTION_103"

    def test_degraded_section_without_error_code_rejected(self) -> None:
        """降级段必须带异常码：degraded=True 而 error_code 为 None 抛 242."""
        _expect_242(EventsSection, **_events_section(degraded=True, error_code=None))


class TestComponentsSection:
    """ComponentsSection 的哨兵恒定."""

    def test_items_follow_the_injected_probes(self) -> None:
        """items 长度随注入的探测——空元组与多个条目都合法."""
        assert ComponentsSection(**_components_section(items=())).items == ()
        items = (_healthy_component("postgresql"), _healthy_component("redis"))
        assert len(ComponentsSection(**_components_section(items=items)).items) == 2

    def test_sentinels_are_fixed(self) -> None:
        """哨兵恒为 available=True、degraded=False：不可用或降级形态都抛 242（探测失败已转化为条目结果）."""
        _expect_242(ComponentsSection, **_components_section(available=False, degraded=True, error_code="EXCEPTION_103"))
        _expect_242(ComponentsSection, **_components_section(degraded=True, error_code="EXCEPTION_103"))


class TestAgentsSection:
    """AgentsSection 计数."""

    def test_constructs(self) -> None:
        """合法构造：计数与上限往返."""
        section = AgentsSection(**_agents_section(active_sessions=3, failed_count=1, max_sessions=10))
        assert (section.active_sessions, section.failed_count, section.max_sessions) == (3, 1, 10)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"active_sessions": -1},
            {"failed_count": -1},
            {"max_sessions": 0},
            {"max_sessions": -1},
            {"max_sessions": True},
            {"max_sessions": 1.5},
        ],
        ids=["negative-active", "negative-failed", "zero-max", "negative-max", "bool-max", "float-max"],
    )
    def test_invalid_counts_rejected(self, overrides: dict[str, Any]) -> None:
        """计数负、上限非正整数（含 bool 与浮点）抛 242."""
        _expect_242(AgentsSection, **_agents_section(**overrides))


class TestCacheSection:
    """CacheSection 命中率."""

    def test_hit_rate_closed_interval(self) -> None:
        """命中率闭区间 [0, 1] 的两个端点都合法."""
        assert CacheSection(**_cache_section(hit_rate=0.0)).hit_rate == 0.0
        assert CacheSection(**_cache_section(hit_rate=1.0)).hit_rate == 1.0

    @pytest.mark.parametrize("hit_rate", [-0.01, 1.01], ids=["below", "above"])
    def test_hit_rate_out_of_range_rejected(self, hit_rate: float) -> None:
        """命中率越界抛 242."""
        _expect_242(CacheSection, **_cache_section(hit_rate=hit_rate))

    def test_hit_rate_nan_rejected(self) -> None:
        """命中率为 NaN 抛 242（链式比较对 NaN 恒 False）."""
        _expect_242(CacheSection, **_cache_section(hit_rate=float("nan")))

    @pytest.mark.parametrize(
        "overrides", [{"hits": -1}, {"misses": -1}, {"estimated_tokens_saved": -1}], ids=["hits", "misses", "tokens-saved"]
    )
    def test_negative_counters_rejected(self, overrides: dict[str, Any]) -> None:
        """命中、未命中与节省 Token 计数负抛 242."""
        _expect_242(CacheSection, **_cache_section(**overrides))


class TestTokenUsageSection:
    """TokenUsageSection 窗口起点."""

    def test_constructs(self) -> None:
        """合法构造."""
        section = TokenUsageSection(**_tokens_section())
        assert section.today.total_tokens == 0 and len(section.trend) == 1

    @pytest.mark.parametrize("field", ["today_start", "month_start", "trend_start"])
    def test_window_starts_must_be_aware(self, field: str) -> None:
        """三个窗口起点不带时区抛 242."""
        _expect_242(TokenUsageSection, **_tokens_section(**{field: _NAIVE}))


class TestEventsSection:
    """EventsSection 子源可空."""

    def test_all_sources_may_be_null_when_unavailable(self) -> None:
        """三子源全失败：三个字段皆 None、available=False、degraded=True."""
        section = EventsSection(
            **_events_section(
                outbox=None,
                dead_letters_pending=None,
                exceptions=None,
                available=False,
                degraded=True,
                error_code="EXCEPTION_103",
            )
        )
        assert (section.outbox, section.dead_letters_pending, section.exceptions) == (None, None, None)

    def test_negative_dead_letters_rejected(self) -> None:
        """死信计数负抛 242."""
        _expect_242(EventsSection, **_events_section(dead_letters_pending=-1))


# ===================================================================
# 顶层快照
# ===================================================================


class TestHealthDashboard:
    """HealthDashboard 顶层守卫."""

    def test_constructs_healthy(self) -> None:
        """全健康快照合法构造，六段齐全."""
        dashboard = HealthDashboard(**_dashboard())
        assert dashboard.status is HealthStatus.HEALTHY and dashboard.build_degraded is False
        assert dashboard.generated_at is _NOW

    def test_naive_generated_at_rejected(self) -> None:
        """generated_at 不带时区抛 242."""
        _expect_242(HealthDashboard, **_dashboard(generated_at=_NAIVE))

    @pytest.mark.parametrize(
        ("field", "section", "sample"),
        [
            ("agents", AgentsSection, _agents_section()),
            ("latency", LatencySection, _latency_section()),
            ("tokens", TokenUsageSection, _tokens_section()),
            ("cache", CacheSection, _cache_section()),
            ("events", EventsSection, _events_section()),
        ],
    )
    def test_healthy_status_rejects_degraded_sections(self, field: str, section: Any, sample: dict[str, Any]) -> None:
        """status 为 healthy 而某段降级抛 242."""
        _expect_242(HealthDashboard, **_dashboard(**{field: _degraded(section, **sample)}))

    def test_healthy_status_rejects_build_degraded(self) -> None:
        """status 为 healthy 而 build_degraded=True 抛 242."""
        _expect_242(HealthDashboard, **_dashboard(build_degraded=True))

    def test_non_healthy_status_tolerates_degraded_sections(self) -> None:
        """非 healthy 状态可带降级段（视图如实反映故障）."""
        dashboard = HealthDashboard(
            **_dashboard(
                status=HealthStatus.UNHEALTHY,
                build_degraded=True,
                agents=_degraded(AgentsSection, **_agents_section()),
            )
        )
        assert dashboard.status is HealthStatus.UNHEALTHY and dashboard.agents.available is False

    def test_component_results_keep_their_identity(self) -> None:
        """组件条目原样保留探测结果对象（名称、关键性与耗时）."""
        dashboard = HealthDashboard(**_dashboard())
        item = dashboard.components.items[0]
        assert (item.name, item.critical, item.latency_ms) == (_SPEC.name, _SPEC.critical, 1.5)
