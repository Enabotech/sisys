"""健康度仪表盘聚合服务单测（Story 7-4——Task 6B/6C/6D）

覆盖面：
- ``derive_system_health`` 规则表全覆盖（关键组件、采集降级、Agent 两条、检索超目标、死信与积压超期、
  不可用段跳过数据型规则、unhealthy 的短路优先级）与 ``DashboardPolicy`` 缺省值字面锁
- 六段编排（字段来自各端口、六探测并发、超时权威、探测异常映射）、段级容错逐段、``events`` 段三子源容错与串行、
  ``CancelledError`` 透传、Agent 排序/截断/计数、评估读取、UTC 窗口推导、年龄的单时间锚派生、异常键拆码、
  服务端错误码求和、单次聚合查询与只读纪律
- span 发射（根 span、探测子 span、分段子 span、无 tracer 来源的降级分支、写入失败不影响返回值）
- 数据段读取的时间预算（挂起型故障按不可用降级、``events`` 段的子源级预算、组件段豁免）与进程级评估读取并发闸
  （代码审查 Round 1——DC-26）；``DashboardPolicy`` 的构造期守卫、不可用段的 span 属性不写入、Agent 排序的
  平局决胜与探测管线失败的兜底（代码审查 Round 1）

基础端口以 ``AsyncMock(spec=Protocol)`` / ``MagicMock(spec=...)`` 替身，时钟注入（单元测试 Mock 端口）。

Run with:
    poetry run pytest tests/unit/application/services/test_health_dashboard_service.py -v
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import FrozenInstanceError, dataclass, field, fields
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.application.ports.agent_checkpoint import (
    EVALUATION_SESSION_PREFIX,
    CheckpointWithEvaluation,
    EvaluationCheckpoint,
)
from src.application.ports.agent_tracing import SpanAttributeKeys, SpanNames
from src.application.ports.cache_metrics_port import CacheMetricsPort
from src.application.ports.exception_metrics_port import ExceptionMetricsPort
from src.application.ports.health_dashboard import (
    MIN_SAMPLES_FOR_TARGET,
    UNCODED_KEY,
    AgentsSection,
    ComponentsSection,
    EventsSection,
    ExceptionCounts,
    HealthDashboard,
    LatencySection,
    LatencyStat,
    ModelTokenUsage,
    OutboxBacklog,
    TokenTrendPoint,
)
from src.application.services import health_dashboard_service as service_module
from src.application.services.health_dashboard_service import DashboardPolicy, HealthDashboardService, derive_system_health
from src.domain.entities.agent import Agent, AgentRole, AgentStatus
from src.domain.exceptions import EntityValidationError, StorageError
from src.domain.ports.agent_repository import LIST_ALL_MAX_LIMIT, AgentRepository
from src.domain.ports.component_probe import DEFAULT_PROBE_TIMEOUT_SECONDS, ComponentProbePort
from src.domain.ports.dead_letter_queue import DeadLetterQueue
from src.domain.ports.latency_metrics import LatencyMetricsPort
from src.domain.ports.outbox import OutboxRepository
from src.domain.ports.snapshot_repository_protocol import SnapshotRepositoryProtocol
from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort, TokenUsageQuery
from src.domain.value_objects.component_health import ComponentProbeResult, ComponentSpec
from src.domain.value_objects.health_status import HealthStatus
from src.domain.value_objects.latency import LatencySnapshot
from src.domain.value_objects.token_usage import TokenUsageBucket, TokenUsageSummary, TokenUsageTotals
from src.infrastructure.config.redis import RedisConfig

_NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
_STALE_SECONDS = 300.0
_SPEC = ComponentSpec(name="postgresql", critical=True)
_REPO_ROOT = Path(__file__).resolve().parents[4]


# ===================================================================
# 段样本工厂
# ===================================================================


def _component(
    spec: ComponentSpec = _SPEC, status: HealthStatus = HealthStatus.HEALTHY, latency_ms: float | None = 1.5
) -> ComponentProbeResult:
    """组件探测结果条目."""
    return ComponentProbeResult(
        name=spec.name,
        critical=spec.critical,
        status=status,
        latency_ms=latency_ms,
        detail=None if status is HealthStatus.HEALTHY else "check_failed",
    )


def _components(*items: ComponentProbeResult) -> ComponentsSection:
    """组件段（哨兵恒定）."""
    return ComponentsSection(items=items or (_component(),), available=True, degraded=False, error_code=None)


def _agents(*, active: int = 0, failed: int = 0, max_sessions: int = 10, available: bool = True) -> AgentsSection:
    """Agent 段（条目为空——规则表只看计数与哨兵）."""
    return AgentsSection(
        items=(),
        active_sessions=active,
        failed_count=failed,
        max_sessions=max_sessions,
        available=available,
        degraded=not available,
        error_code=None if available else "EXCEPTION_103",
    )


def _stat(within: bool | None, *, samples: int = 25, operation: str = "retrieval.hybrid") -> LatencyStat:
    """延迟统计条目（p95 随达标标志取值）."""
    sufficient = samples >= MIN_SAMPLES_FOR_TARGET
    p95 = (700.0 if within is True else 900.0) if sufficient else None
    return LatencyStat(
        operation=operation,
        sample_count=samples,
        p50_ms=p95,
        p95_ms=p95,
        p99_ms=p95,
        max_ms=p95,
        window_seconds=600,
        target_p95_ms=800.0,
        within_target=within if sufficient else None,
    )


def _latency(*within: bool | None, available: bool = True) -> LatencySection:
    """延迟段（每个操作一条）."""
    items = tuple(_stat(flag) for flag in within)
    return LatencySection(
        items=items, available=available, degraded=not available, error_code=None if available else "EXCEPTION_103"
    )


def _events(
    *,
    dead_letters: int | None = 0,
    age: float | None = 10.0,
    available: bool = True,
) -> EventsSection:
    """事件段（三子源齐全；年龄为 None 表示无待发布行）."""
    outbox = OutboxBacklog(counts_by_status={"pending": 1} if age is not None else {}, oldest_pending_age_seconds=age)
    return EventsSection(
        outbox=outbox,
        dead_letters_pending=dead_letters,
        exceptions=ExceptionCounts(total=0, server_errors=0, by_code={}),
        available=available,
        degraded=not available,
        error_code=None if available else "EXCEPTION_103",
    )


def _derive(
    *,
    components: ComponentsSection | None = None,
    agents: AgentsSection | None = None,
    latency: LatencySection | None = None,
    events: EventsSection | None = None,
    build_degraded: bool = False,
    outbox_stale_seconds: float = _STALE_SECONDS,
) -> HealthStatus:
    """以缺省全健康样本调用状态推导（只变化被测入参）."""
    return derive_system_health(
        components=components or _components(),
        agents=agents or _agents(),
        latency=latency or _latency(True, True),
        events=events or _events(),
        build_degraded=build_degraded,
        outbox_stale_seconds=outbox_stale_seconds,
    )


# ===================================================================
# Task 6B：状态推导纯函数与聚合策略
# ===================================================================


class TestDashboardPolicy:
    """聚合策略的缺省值字面锁与构造期守卫（缺省值即规格）."""

    def test_default_values(self) -> None:
        """八个字段的缺省值逐项锁定；数据段预算与探测预算同源."""
        policy = DashboardPolicy()
        assert policy.probe_timeout_seconds == DEFAULT_PROBE_TIMEOUT_SECONDS == 2.0
        assert policy.section_timeout_seconds == DEFAULT_PROBE_TIMEOUT_SECONDS
        assert policy.token_trend_hours == 24
        assert policy.max_agents == 200
        assert policy.agent_scan_limit == 1000
        assert policy.max_agent_sessions == 10
        assert policy.retrieval_p95_target_ms == 800.0
        assert policy.outbox_stale_seconds == 300.0

    def test_sample_threshold_has_a_single_source(self) -> None:
        """样本下限只有一个真源（端口模块常量）——策略不设同名旋钮（它与 DTO 守卫硬编码的常量重复，改它只会冲突）."""
        assert MIN_SAMPLES_FOR_TARGET == 20
        assert "min_samples_for_target" not in {policy_field.name for policy_field in fields(DashboardPolicy)}

    def test_scan_limit_shares_the_repository_bound(self) -> None:
        """枚举上限与仓储的 limit 上界同源（端口常量）：缺省即上界、等于上界合法、越界在构造期抛 242.

        上界若分住多处而策略不守，`agent_scan_limit` 越界要到首次构建才在 `list_all` 抛 242——agents 段恒降级.
        """
        assert DashboardPolicy().agent_scan_limit == LIST_ALL_MAX_LIMIT == 1000
        assert DashboardPolicy(agent_scan_limit=LIST_ALL_MAX_LIMIT).agent_scan_limit == LIST_ALL_MAX_LIMIT

        with pytest.raises(EntityValidationError) as exc_info:
            DashboardPolicy(agent_scan_limit=LIST_ALL_MAX_LIMIT + 1)
        assert exc_info.value.code == "EXCEPTION_242"

    def test_policy_is_frozen(self) -> None:
        """策略对象不可变（frozen dataclass 的赋值抛 FrozenInstanceError）."""
        policy: Any = DashboardPolicy()
        with pytest.raises(FrozenInstanceError):
            policy.max_agents = 1

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("token_trend_hours", 0),
            ("token_trend_hours", 1.5),
            ("token_trend_hours", True),
            ("max_agents", 0),
            ("agent_scan_limit", -5),
            ("max_agent_sessions", 0),
        ],
    )
    def test_count_fields_must_be_positive_integers(self, name: str, value: Any) -> None:
        """计数字段为正整数（bool 排除）——违例在构造期抛 242，而不是首次请求时静默产出空趋势或恒降级."""
        with pytest.raises(EntityValidationError) as exc_info:
            DashboardPolicy(**{name: value})
        assert exc_info.value.code == "EXCEPTION_242"

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("probe_timeout_seconds", 0),
            ("probe_timeout_seconds", -1.0),
            ("probe_timeout_seconds", float("nan")),
            ("probe_timeout_seconds", float("inf")),
            ("section_timeout_seconds", 0),
            ("section_timeout_seconds", float("nan")),
            ("outbox_stale_seconds", -1.0),
            ("retrieval_p95_target_ms", -1.0),
            ("retrieval_p95_target_ms", float("inf")),
        ],
    )
    def test_duration_fields_must_be_finite_and_not_negative(self, name: str, value: Any) -> None:
        """预算与阈值为正的有限数、P95 目标为非负有限数——违例在构造期抛 242."""
        with pytest.raises(EntityValidationError) as exc_info:
            DashboardPolicy(**{name: value})
        assert exc_info.value.code == "EXCEPTION_242"

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("probe_timeout_seconds", "2"),
            ("probe_timeout_seconds", None),
            ("probe_timeout_seconds", 2 + 0j),
            ("section_timeout_seconds", Decimal("2")),
            ("retrieval_p95_target_ms", Decimal("800")),
        ],
    )
    def test_duration_fields_must_be_real_numbers(self, name: str, value: Any) -> None:
        """时长字段须为实数（int / float，bool 排除）——字符串、None、复数与 Decimal 都在构造期抛 242.

        不先判类型时 ``math.isfinite`` 对前三种泄漏裸 TypeError、Decimal 通过守卫后到 ``asyncio.wait_for`` 的
        实数算术处才炸——都与「违例抛 242、装配期即败」不符。
        """
        with pytest.raises(EntityValidationError) as exc_info:
            DashboardPolicy(**{name: value})
        assert exc_info.value.code == "EXCEPTION_242"


# ===================================================================
# 规则表
# ===================================================================


class TestDeriveSystemHealth:
    """``derive_system_health`` 的规则表（单条短路链）."""

    def test_all_healthy(self) -> None:
        """全健康 → healthy."""
        assert _derive() is HealthStatus.HEALTHY

    @pytest.mark.parametrize("name", ["postgresql", "redis", "rabbitmq"])
    def test_unhealthy_critical_component_is_unhealthy(self, name: str) -> None:
        """任一关键组件不健康 → unhealthy."""
        critical = ComponentSpec(name=name, critical=True)
        assert _derive(components=_components(_component(critical, HealthStatus.UNHEALTHY))) is HealthStatus.UNHEALTHY

    @pytest.mark.parametrize("name", ["qdrant", "minio", "neo4j"])
    def test_unhealthy_optional_component_is_degraded(self, name: str) -> None:
        """仅非关键组件不健康 → degraded."""
        optional = ComponentSpec(name=name, critical=False)
        assert (
            _derive(components=_components(_component(), _component(optional, HealthStatus.UNHEALTHY))) is HealthStatus.DEGRADED
        )

    def test_all_optional_components_unhealthy_stay_degraded(self) -> None:
        """三个非关键组件全部不健康仍是 degraded（关键组件全健康）."""
        items = (_component(),) + tuple(
            _component(ComponentSpec(name=name, critical=False), HealthStatus.UNHEALTHY)
            for name in ("qdrant", "minio", "neo4j")
        )
        assert _derive(components=_components(*items)) is HealthStatus.DEGRADED

    def test_failed_agent_is_degraded(self) -> None:
        """存在 failed 的 Agent → degraded."""
        assert _derive(agents=_agents(failed=1)) is HealthStatus.DEGRADED
        assert _derive(agents=_agents(failed=0)) is HealthStatus.HEALTHY

    def test_active_sessions_reaching_cap_is_degraded(self) -> None:
        """活跃会话数达到上限 → degraded；差一个不降级."""
        assert _derive(agents=_agents(active=10, max_sessions=10)) is HealthStatus.DEGRADED
        assert _derive(agents=_agents(active=9, max_sessions=10)) is HealthStatus.HEALTHY

    def test_active_sessions_over_cap_is_degraded(self) -> None:
        """活跃会话数超过上限（枚举到的 Agent 多于上限）→ degraded."""
        assert _derive(agents=_agents(active=12, max_sessions=10)) is HealthStatus.DEGRADED

    @pytest.mark.parametrize("index", [0, 1], ids=["first-operation", "second-operation"])
    def test_any_operation_over_target_is_degraded(self, index: int) -> None:
        """任一检索操作 within_target 为 False → degraded（另一个操作照常达标）."""
        flags: list[bool | None] = [True, True]
        flags[index] = False
        assert _derive(latency=_latency(*flags)) is HealthStatus.DEGRADED

    def test_both_operations_over_target_is_degraded(self) -> None:
        """两个检索操作都超目标 → degraded."""
        assert _derive(latency=_latency(False, False)) is HealthStatus.DEGRADED

    def test_insufficient_samples_do_not_degrade(self) -> None:
        """样本不足（within_target 为 None）不参与降级推导——零样本与 19 个样本都不降级.

        「19 个超标样本」在编排层的达标判定见服务用例（``test_over_target_samples_below_threshold_stay_undecided``）.
        """
        insufficient = LatencySection(
            items=(_stat(None, samples=19), _stat(None, samples=0)), available=True, degraded=False, error_code=None
        )
        assert _derive(latency=insufficient) is HealthStatus.HEALTHY

    def test_dead_letters_pending_is_degraded(self) -> None:
        """待处理死信数大于 0 → degraded；为 0 或子源为空不降级."""
        assert _derive(events=_events(dead_letters=1)) is HealthStatus.DEGRADED
        assert _derive(events=_events(dead_letters=0)) is HealthStatus.HEALTHY
        assert _derive(events=_events(dead_letters=None)) is HealthStatus.HEALTHY

    def test_stale_outbox_is_degraded(self) -> None:
        """最老待发布年龄超过阈值 → degraded."""
        assert _derive(events=_events(age=_STALE_SECONDS + 0.5)) is HealthStatus.DEGRADED

    def test_outbox_age_at_threshold_is_not_degraded(self) -> None:
        """最老待发布年龄恰等于阈值不降级（「超过」是严格大于）."""
        assert _derive(events=_events(age=_STALE_SECONDS)) is HealthStatus.HEALTHY

    def test_no_pending_rows_is_not_degraded(self) -> None:
        """无待发布行（年龄为 None）不降级."""
        assert _derive(events=_events(age=None)) is HealthStatus.HEALTHY

    def test_stale_threshold_comes_from_the_argument(self) -> None:
        """阈值取入参而非写死：年龄 100 秒在阈值 99 秒下降级、在 300 秒下不降级."""
        assert _derive(events=_events(age=100.0), outbox_stale_seconds=99.0) is HealthStatus.DEGRADED
        assert _derive(events=_events(age=100.0), outbox_stale_seconds=300.0) is HealthStatus.HEALTHY

    def test_failed_outbox_counts_do_not_degrade(self) -> None:
        """只看 pending：failed 与 archived 的展示计数不设降级规则."""
        events = EventsSection(
            outbox=OutboxBacklog(counts_by_status={"pending": 0, "failed": 40, "archived": 5}, oldest_pending_age_seconds=None),
            dead_letters_pending=0,
            exceptions=ExceptionCounts(total=0, server_errors=0, by_code={}),
            available=True,
            degraded=False,
            error_code=None,
        )
        assert _derive(events=events) is HealthStatus.HEALTHY

    def test_build_degraded_is_never_healthy(self) -> None:
        """采集降级（任一段 degraded）→ 不得 healthy."""
        assert _derive(build_degraded=True) is HealthStatus.DEGRADED

    def test_unhealthy_rule_short_circuits_first(self) -> None:
        """多条件并存时 unhealthy 最先：关键组件不健康叠加全部降级条件仍是 unhealthy."""
        status = _derive(
            components=_components(_component(_SPEC, HealthStatus.UNHEALTHY)),
            agents=_agents(active=10, failed=3),
            latency=_latency(False, False),
            events=_events(dead_letters=2, age=999.0),
            build_degraded=True,
        )
        assert status is HealthStatus.UNHEALTHY

    def test_unavailable_sections_skip_their_data_rules(self) -> None:
        """不可用段跳过对应的数据型规则——降级结论由 build_degraded 兜底给出.

        三段都带着足以触发降级规则的数据（活跃会话超限、检索超标、死信与超期积压），但因段不可用，
        数据型规则一律不看：``build_degraded=False`` 时结论是 healthy（证明规则被跳过），
        ``build_degraded=True`` 时结论是 degraded（证明兜底降级）.
        """
        agents = AgentsSection(
            items=(),
            active_sessions=99,
            failed_count=9,
            max_sessions=10,
            available=False,
            degraded=True,
            error_code="EXCEPTION_103",
        )
        latency = LatencySection(items=(_stat(False),), available=False, degraded=True, error_code="EXCEPTION_103")
        events = EventsSection(
            outbox=OutboxBacklog(counts_by_status={"pending": 9}, oldest_pending_age_seconds=9999.0),
            dead_letters_pending=9,
            exceptions=ExceptionCounts(total=0, server_errors=0, by_code={}),
            available=False,
            degraded=True,
            error_code="EXCEPTION_103",
        )
        assert _derive(agents=agents, latency=latency, events=events, build_degraded=True) is HealthStatus.DEGRADED
        assert _derive(agents=agents, latency=latency, events=events, build_degraded=False) is HealthStatus.HEALTHY

    def test_optional_component_unhealthy_with_build_degraded_is_degraded(self) -> None:
        """非关键组件不健康叠加采集降级 → degraded（不因合并升级为 unhealthy）."""
        optional = ComponentSpec(name="minio", critical=False)
        assert (
            _derive(components=_components(_component(), _component(optional, HealthStatus.UNHEALTHY)), build_degraded=True)
            is HealthStatus.DEGRADED
        )

    def test_empty_component_items_are_healthy(self) -> None:
        """探测集为空（服务级手工装配 probes=()）→ 没有不健康组件 → healthy."""
        assert _derive(components=_components()) is HealthStatus.HEALTHY
        assert (
            _derive(components=ComponentsSection(items=(), available=True, degraded=False, error_code=None))
            is HealthStatus.HEALTHY
        )

    def test_arguments_are_keyword_only(self) -> None:
        """签名 keyword-only（显式入参的单条短路链——防位置漂移）."""
        import inspect

        positional = [
            name
            for name, param in inspect.signature(derive_system_health).parameters.items()
            if param.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
        ]
        assert positional == []


# ===================================================================
# Task 6C：替身环境（基础端口 Mock——单元测试）
# ===================================================================

_CRITICAL = frozenset({"postgresql", "redis", "rabbitmq"})
_COMPONENT_NAMES = ("postgresql", "redis", "qdrant", "minio", "neo4j", "rabbitmq")
_SERVER_ERROR_CODES = frozenset({"EXCEPTION_103", "EXCEPTION_105"})
_ZERO_TOTALS = TokenUsageTotals(calls=0, prompt_tokens=0, completion_tokens=0, total_tokens=0, cost_cny=0.0)
_SERVICE_LOGGER = "src.application.services.health_dashboard_service"
_UNCODED = "UNCODED:ConnectionError"
_HOUR = timedelta(hours=1)


@dataclass
class _Concurrency:
    """并发度探针：在途计数、峰值与调用顺序."""

    in_flight: int = 0
    peak: int = 0
    order: list[str] = field(default_factory=list)

    def enter(self, label: str) -> None:
        """一个被测调用开始执行."""
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        self.order.append(label)

    def leave(self) -> None:
        """一个被测调用执行结束."""
        self.in_flight -= 1


class _RecordingTracer:
    """追踪端口薄替身：记录 span 名与属性；可配置为无 tracer 来源或写入即抛."""

    def __init__(self, *, yield_none: bool = False, fail_writes: bool = False) -> None:
        self.spans: list[dict[str, Any]] = []
        self.yield_none = yield_none
        self.fail_writes = fail_writes

    def create_span(self, name: str, attributes: dict[str, Any] | None = None) -> Any:
        """开一个记录型 span（同步方法返回上下文管理器——与端口签名同形）."""
        tracer = self
        record: dict[str, Any] = {"name": name, "attributes": {}}
        tracer.spans.append(record)

        class _Handle:
            def set_attribute(self, key: str, value: Any) -> None:
                if tracer.fail_writes:
                    raise RuntimeError("span write failed")
                record["attributes"][key] = value

        @contextmanager
        def _scope() -> Iterator[Any]:
            if tracer.yield_none:
                yield None
            else:
                yield _Handle()

        return _scope()


class _FailingCacheMetrics:
    """缓存指标端口的失败替身：四个属性的读取都抛出（属性型端口——MagicMock 的属性取值不触发 side_effect）."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    @property
    def hit_rate(self) -> float:
        """命中率（读取即抛）."""
        raise self._error

    @property
    def cache_hits_total(self) -> int:
        """命中总次数（读取即抛）."""
        raise self._error

    @property
    def cache_misses_total(self) -> int:
        """未命中总次数（读取即抛）."""
        raise self._error

    @property
    def estimated_tokens_saved(self) -> int:
        """预估节省令牌数（读取即抛）."""
        raise self._error


@dataclass
class _Stubs:
    """聚合服务的全部基础端口替身."""

    probes: tuple[AsyncMock, ...]
    latency: MagicMock
    token_ledger: AsyncMock
    agent_repository: AsyncMock
    snapshot_repository: AsyncMock
    cache_metrics: Any
    outbox_repository: AsyncMock
    dead_letter_queue: AsyncMock
    exception_metrics: MagicMock
    tracing: Any


def _latency_snapshot(operation: str = "retrieval.hybrid", *, samples: int = 25, p95: float | None = 700.0) -> LatencySnapshot:
    """延迟快照（四个分位数同值——编排只做透传与达标判定）."""
    return LatencySnapshot(
        operation=operation,
        sample_count=samples,
        p50_ms=p95,
        p95_ms=p95,
        p99_ms=p95,
        max_ms=p95,
        window_seconds=600,
    )


def _probe(
    name: str,
    *,
    result: ComponentProbeResult | None = None,
    error: BaseException | None = None,
    delay: float = 0.0,
    concurrency: _Concurrency | None = None,
) -> AsyncMock:
    """探测替身（component 属性显式设定；可注入结果、异常、延迟与并发探针）."""
    spec = ComponentSpec(name=name, critical=name in _CRITICAL)
    probe = AsyncMock(spec=ComponentProbePort)
    probe.component = spec

    async def _run() -> ComponentProbeResult:
        if concurrency is not None:
            concurrency.enter(name)
        try:
            if delay:
                await asyncio.sleep(delay)
            if error is not None:
                raise error
            return result if result is not None else _component(spec)
        finally:
            if concurrency is not None:
                concurrency.leave()

    probe.probe.side_effect = _run
    return probe


def _malformed_probe(name: str) -> AsyncMock:
    """违约的探测替身（component 属性合规、probe 返回 None——适配器契约之外的畸形结果）."""
    spec = ComponentSpec(name=name, critical=name in _CRITICAL)
    probe = AsyncMock(spec=ComponentProbePort)
    probe.component = spec
    probe.probe.return_value = None
    return probe


def _bucket(hour_start: datetime, calls: int, *, model: str = "m", route: str = "cloud", tokens: int = 100) -> TokenUsageBucket:
    """账本小时桶（每次调用 prompt 与 completion 各 tokens 个）."""
    return TokenUsageBucket(
        hour_start=hour_start,
        model=model,
        route_type=route,
        calls=calls,
        prompt_tokens=tokens * calls,
        completion_tokens=tokens * calls,
        total_tokens=2 * tokens * calls,
        cost_cny=0.5 * calls,
    )


def _summary(*buckets: TokenUsageBucket) -> TokenUsageSummary:
    """账本聚合结果（合计由仓储对桶逐列求和得出——与真实仓储同形）."""
    return TokenUsageSummary(
        buckets=buckets,
        totals=TokenUsageTotals(
            calls=sum(item.calls for item in buckets),
            prompt_tokens=sum(item.prompt_tokens for item in buckets),
            completion_tokens=sum(item.completion_tokens for item in buckets),
            total_tokens=sum(item.total_tokens for item in buckets),
            cost_cny=float(sum(item.cost_cny for item in buckets)),
        ),
    )


def _agent(
    *,
    status: AgentStatus = AgentStatus.IDLE,
    updated_at: datetime,
    failure_reason: str = "",
    role: AgentRole = AgentRole.CEO,
) -> Agent:
    """Agent 实体（更新时刻由用例给定——排序键）."""
    return Agent(
        agent_id=uuid4(),
        role=role,
        name=f"agent-{uuid4().hex[:6]}",
        status=status,
        failure_reason=failure_reason,
        updated_at=updated_at,
    )


def _evaluation_checkpoint(agent: Agent, *, overall: float = 0.9, at: datetime = _NOW) -> EvaluationCheckpoint:
    """一条评估记录（四分数固定，综合分由用例给定）."""
    return EvaluationCheckpoint(
        recorded_at=at,
        agent_id=str(agent.agent_id),
        hallucination_score=0.1,
        context_relevance=0.8,
        confidence_accuracy=0.7,
        overall_score=overall,
        predicted_confidence=0.6,
    )


def _evaluation_snapshot(agent: Agent, *history: EvaluationCheckpoint) -> Any:
    """Agent 的评估快照（经聚合的纯转换产出——与写入方同形；键名与只读通道一致）."""
    records = history or (_evaluation_checkpoint(agent),)
    aggregate = CheckpointWithEvaluation(
        agent_id=str(agent.agent_id),
        evaluation_history=tuple(records),
        hallucination_trend=tuple(0.1 for _ in records),
        confidence_accuracy_trend=tuple(0.7 for _ in records),
    )
    return aggregate.to_checkpoint_snapshot(session_id=f"{EVALUATION_SESSION_PREFIX}{agent.agent_id}")


def _make_stubs(
    *,
    probes: tuple[AsyncMock, ...] | None = None,
    clock: Callable[[], datetime] | None = None,
    policy: DashboardPolicy | None = None,
    cache_error: BaseException | None = None,
    tracing: _RecordingTracer | None = None,
) -> tuple[HealthDashboardService, _Stubs]:
    """以缺省全健康的替身装配聚合服务（缓存段的失败须在装配前经 cache_error 注入）."""
    latency = MagicMock(spec=LatencyMetricsPort)
    latency.snapshot.side_effect = lambda operation: _latency_snapshot(operation)
    token_ledger = AsyncMock(spec=TokenUsageLedgerPort)
    token_ledger.query.return_value = _summary()
    agent_repository = AsyncMock(spec=AgentRepository)
    agent_repository.list_all.return_value = []
    snapshot_repository = AsyncMock(spec=SnapshotRepositoryProtocol)
    snapshot_repository.load.return_value = None
    cache_metrics: Any = _FailingCacheMetrics(cache_error) if cache_error is not None else MagicMock(spec=CacheMetricsPort)
    if cache_error is None:
        cache_metrics.hit_rate = 0.75
        cache_metrics.cache_hits_total = 3
        cache_metrics.cache_misses_total = 1
        cache_metrics.estimated_tokens_saved = 900
    outbox_repository = AsyncMock(spec=OutboxRepository)
    outbox_repository.count_by_status.return_value = {"pending": 1}
    outbox_repository.oldest_pending_at.return_value = _NOW - timedelta(seconds=90)
    dead_letter_queue = AsyncMock(spec=DeadLetterQueue)
    dead_letter_queue.count_pending.return_value = 0
    exception_metrics = MagicMock(spec=ExceptionMetricsPort)
    exception_metrics.collect_as_dict.return_value = {}
    stubs = _Stubs(
        probes=probes if probes is not None else tuple(_probe(name) for name in _COMPONENT_NAMES),
        latency=latency,
        token_ledger=token_ledger,
        agent_repository=agent_repository,
        snapshot_repository=snapshot_repository,
        cache_metrics=cache_metrics,
        outbox_repository=outbox_repository,
        dead_letter_queue=dead_letter_queue,
        exception_metrics=exception_metrics,
        tracing=tracing if tracing is not None else _RecordingTracer(),
    )
    service = HealthDashboardService(
        probes=stubs.probes,
        latency=stubs.latency,
        token_ledger=stubs.token_ledger,
        agent_repository=stubs.agent_repository,
        snapshot_repository=stubs.snapshot_repository,
        cache_metrics=stubs.cache_metrics,
        outbox_repository=stubs.outbox_repository,
        dead_letter_queue=stubs.dead_letter_queue,
        exception_metrics=stubs.exception_metrics,
        server_error_codes=_SERVER_ERROR_CODES,
        tracing=stubs.tracing,
        policy=policy,
        clock=clock if clock is not None else (lambda: _NOW),
    )
    return service, stubs


def _section(dashboard: Any, name: str) -> Any:
    """按段名取段对象."""
    return getattr(dashboard, name)


_DOWN = ConnectionError("down")


def _source_member(stubs: _Stubs, name: str) -> Any:
    """取指定数据源在替身上的方法型成员（段级容错与挂起用例的统一注入点）.

    缓存指标是属性型端口，其失败不能经 side_effect 注入——须在装配前经 ``_make_stubs(cache_error=...)`` 给出。
    """
    members: dict[str, Any] = {
        "agents": stubs.agent_repository.list_all,
        "latency": stubs.latency.snapshot,
        "tokens": stubs.token_ledger.query,
        "outbox": stubs.outbox_repository.count_by_status,
        "dead_letter": stubs.dead_letter_queue.count_pending,
        "exceptions": stubs.exception_metrics.collect_as_dict,
    }
    return members[name]


def _break(stubs: _Stubs, name: str, error: BaseException = _DOWN) -> None:
    """令指定数据源的下一次调用抛出（段级容错用例）."""
    _source_member(stubs, name).side_effect = error


def _hang(stubs: _Stubs, name: str, tracker: _Concurrency) -> None:
    """令指定数据源挂起（永不返回——直到被段预算取消；在途标志在 finally 复位，用于证明内层协程确被取消）."""

    async def _never(*args: Any, **kwargs: Any) -> None:
        tracker.enter(name)
        try:
            await asyncio.Event().wait()
        finally:
            tracker.leave()

    _source_member(stubs, name).side_effect = _never


async def _contended_builds(
    *,
    held: threading.Event | None = None,
    stall: threading.Event | None = None,
    policy: DashboardPolicy | None = None,
) -> list[HealthDashboard]:
    """足以令评估读取并发闸发生争用的两路并发构建（Agent 数取闸值的两倍——闸只在争用时绑定事件循环）.

    评估读取返回该 Agent 的评估快照（分数 0.9）——闸不可用时读取会在取许可处抛错、分数落为 None，
    「四个分数逐值在位」因此是「读取真的跑过」的判据。传入 ``stall`` 时读取挂起到它被置位
    （传入 ``held`` 则在首次读取时报告「已持闸」）——持闸挂起的一方放行后同样返回快照。
    ``policy`` 供需要放大段预算的一侧注入（挂起时长不由自己控制的持闸一侧）。
    """
    agents = [
        _agent(updated_at=_NOW - timedelta(seconds=index)) for index in range(service_module._EVALUATION_LOAD_CONCURRENCY * 2)
    ]
    snapshots = {f"{EVALUATION_SESSION_PREFIX}{agent.agent_id}": _evaluation_snapshot(agent) for agent in agents}

    async def _load(session_id: str) -> Any:
        if stall is not None:
            if held is not None:
                held.set()
            while not stall.is_set():
                await asyncio.sleep(0.01)
        else:
            await asyncio.sleep(0.01)
        return snapshots[session_id]

    service, stubs = _make_stubs(policy=policy)
    stubs.agent_repository.list_all.return_value = agents
    stubs.snapshot_repository.load.side_effect = _load
    return list(await asyncio.gather(service.build_dashboard(), service.build_dashboard()))


# ===================================================================
# Task 6C：六段编排
# ===================================================================


class TestOrchestration:
    """六段齐全、字段来源、采集降级哨兵、查询上界、只读纪律与单时间锚."""

    async def test_six_sections_reflect_their_ports(self) -> None:
        """六段齐全且字段来自各端口：组件条目、延迟两操作、账本窗口、缓存四计数、事件三子源."""
        service, stubs = _make_stubs()
        dashboard = await service.build_dashboard()

        assert dashboard.generated_at == _NOW
        assert dashboard.status is HealthStatus.HEALTHY and dashboard.build_degraded is False
        assert [item.name for item in dashboard.components.items] == list(_COMPONENT_NAMES)
        assert all(item.status is HealthStatus.HEALTHY for item in dashboard.components.items)
        assert {item.operation for item in dashboard.latency.items} == {"retrieval.hybrid", "retrieval.layered"}
        assert dashboard.tokens.available is True and dashboard.tokens.today == _ZERO_TOTALS
        assert (dashboard.cache.hit_rate, dashboard.cache.hits, dashboard.cache.misses) == (0.75, 3, 1)
        assert dashboard.cache.estimated_tokens_saved == 900
        assert dashboard.events.outbox is not None and dashboard.events.outbox.counts_by_status == {"pending": 1}
        assert dashboard.events.dead_letters_pending == 0
        assert dashboard.events.exceptions == ExceptionCounts(total=0, server_errors=0, by_code={})
        names = ("components", "agents", "latency", "tokens", "cache", "events")
        assert all(_section(dashboard, name).available for name in names)
        stubs.agent_repository.list_all.assert_awaited_once_with(limit=1000)
        stubs.token_ledger.query.assert_awaited_once()

    async def test_build_degraded_is_the_logical_or_of_section_flags(self) -> None:
        """build_degraded 等于六段 degraded 的逻辑或——仅一段降级即为 True，其余段照常."""
        service, _ = _make_stubs(cache_error=_DOWN)
        dashboard = await service.build_dashboard()

        assert dashboard.build_degraded is True
        assert dashboard.cache.available is False and dashboard.cache.degraded is True
        assert dashboard.agents.available is True and dashboard.tokens.available is True
        assert dashboard.status is HealthStatus.DEGRADED

    async def test_postgresql_business_queries_are_bounded(self) -> None:
        """单次构建对 PostgreSQL 的业务查询恰 4 次：账本聚合 1 + 发件箱 2 + 死信 1."""
        service, stubs = _make_stubs()
        await service.build_dashboard()

        assert stubs.token_ledger.query.await_count == 1
        assert stubs.outbox_repository.count_by_status.await_count == 1
        assert stubs.outbox_repository.oldest_pending_at.await_count == 1
        assert stubs.dead_letter_queue.count_pending.await_count == 1

    async def test_query_face_is_read_only(self) -> None:
        """只读：各端口的写方法零调用（不写账本、不存 Agent、不写发件箱与死信、不记指标、不存删快照）."""
        service, stubs = _make_stubs()
        await service.build_dashboard()

        stubs.token_ledger.record.assert_not_called()
        stubs.agent_repository.save.assert_not_called()
        stubs.outbox_repository.save.assert_not_called()
        stubs.outbox_repository.mark_published.assert_not_called()
        stubs.outbox_repository.mark_failed.assert_not_called()
        stubs.dead_letter_queue.enqueue.assert_not_called()
        stubs.dead_letter_queue.dequeue.assert_not_called()
        stubs.exception_metrics.record_exception.assert_not_called()
        stubs.latency.record.assert_not_called()
        stubs.cache_metrics.record_cache_hit.assert_not_called()
        stubs.cache_metrics.record_cache_miss.assert_not_called()
        stubs.cache_metrics.record_cache_latency.assert_not_called()
        stubs.cache_metrics.set_avg_tokens_per_search.assert_not_called()
        stubs.snapshot_repository.save.assert_not_called()
        stubs.snapshot_repository.delete.assert_not_called()

    async def test_all_sections_failed_is_never_healthy(self) -> None:
        """全部数据源失败（含六个探测）→ status 不得为 healthy，视图不抛."""
        probes = tuple(_probe(name, error=_DOWN) for name in _COMPONENT_NAMES)
        service, stubs = _make_stubs(probes=probes, cache_error=_DOWN)
        for source in ("agents", "latency", "tokens", "outbox", "dead_letter", "exceptions"):
            _break(stubs, source)
        dashboard = await service.build_dashboard()

        assert dashboard.status is HealthStatus.UNHEALTHY and dashboard.build_degraded is True
        assert all(_section(dashboard, name).available is False for name in ("agents", "latency", "tokens", "cache", "events"))
        assert dashboard.events.error_code == _UNCODED

    async def test_age_is_derived_from_the_single_clock_anchor(self) -> None:
        """最老待发布年龄由 clock 单时间锚派生：与 generated_at 同锚、clock 只取一次、查询窗口终点同锚."""
        anchors = iter([_NOW])
        calls: list[int] = []

        def _clock() -> datetime:
            calls.append(1)
            return next(anchors)

        service, stubs = _make_stubs(clock=_clock)
        dashboard = await service.build_dashboard()

        assert calls == [1], "时间锚只取一次"
        assert dashboard.generated_at == _NOW
        assert dashboard.events.outbox is not None
        assert dashboard.events.outbox.oldest_pending_age_seconds == pytest.approx(90.0)
        assert stubs.token_ledger.query.await_args.args[0].end == _NOW

    async def test_age_is_clamped_when_the_oldest_row_is_after_the_anchor(self) -> None:
        """最老待发布行晚于时间锚（并发插入或时钟偏斜）→ 年龄钳位为 0.0，不抛 242."""
        service, stubs = _make_stubs()
        stubs.outbox_repository.oldest_pending_at.return_value = _NOW + timedelta(seconds=30)
        dashboard = await service.build_dashboard()

        assert dashboard.events.outbox is not None and dashboard.events.outbox.oldest_pending_age_seconds == 0.0

    async def test_no_pending_rows_gives_none_age(self) -> None:
        """无待发布行 → 年龄为 None、计数字典照常给出."""
        service, stubs = _make_stubs()
        stubs.outbox_repository.oldest_pending_at.return_value = None
        stubs.outbox_repository.count_by_status.return_value = {"published": 4}
        dashboard = await service.build_dashboard()

        assert dashboard.events.outbox is not None
        assert dashboard.events.outbox.oldest_pending_age_seconds is None
        assert dashboard.events.outbox.counts_by_status == {"published": 4}

    async def test_default_policy_is_used_when_none_is_injected(self) -> None:
        """未注入策略时取缺省值（趋势 24 槽、目标 800 毫秒、扫描上限 1000）."""
        service, stubs = _make_stubs()
        dashboard = await service.build_dashboard()

        assert len(dashboard.tokens.trend) == 24
        assert {item.target_p95_ms for item in dashboard.latency.items} == {800.0}
        stubs.agent_repository.list_all.assert_awaited_once_with(limit=1000)

    async def test_repeated_builds_do_not_share_state(self) -> None:
        """连续两次构建互不串扰（服务无实例态——同入参两次结果逐段相等）."""
        service, _ = _make_stubs()
        assert await service.build_dashboard() == await service.build_dashboard()


# ===================================================================
# Task 6C：组件探测编排
# ===================================================================


class TestComponentProbing:
    """六探测并发、超时权威与探测异常映射."""

    async def test_six_probes_run_concurrently(self) -> None:
        """六探测并发执行：同时在途的探测峰值等于探测数（串行实现的峰值为 1）."""
        concurrency = _Concurrency()
        probes = tuple(_probe(name, delay=0.02, concurrency=concurrency) for name in _COMPONENT_NAMES)
        service, _ = _make_stubs(probes=probes)

        dashboard = await service.build_dashboard()

        assert concurrency.peak == len(_COMPONENT_NAMES), f"六探测应同时在途: peak={concurrency.peak}"
        assert [item.name for item in dashboard.components.items] == list(_COMPONENT_NAMES)

    async def test_hanging_probe_times_out_as_unhealthy(self) -> None:
        """挂起的探测在预算耗尽后被判 unhealthy、latency_ms 为 None、detail 为 timeout."""
        probes = tuple(_probe(name) for name in _COMPONENT_NAMES[:-1]) + (_probe("rabbitmq", delay=30.0),)
        service, _ = _make_stubs(probes=probes, policy=DashboardPolicy(probe_timeout_seconds=0.05))

        dashboard = await asyncio.wait_for(service.build_dashboard(), timeout=2.0)

        item = dashboard.components.items[-1]
        assert item.status is HealthStatus.UNHEALTHY and item.detail == "timeout" and item.latency_ms is None
        assert dashboard.status is HealthStatus.UNHEALTHY, "超时的是关键组件（rabbitmq）"
        assert all(other.status is HealthStatus.HEALTHY for other in dashboard.components.items[:-1])

    async def test_probe_exception_becomes_unhealthy_with_class_name(self) -> None:
        """探测抛异常 → unhealthy、detail 为异常类名、latency_ms 为测得耗时（非负）."""
        probes = (
            _probe("postgresql"),
            _probe("redis"),
            _probe("qdrant"),
            _probe("minio"),
            _probe("neo4j", error=ConnectionRefusedError("refused")),
            _probe("rabbitmq", error=StorageError("boom", cause=None)),
        )
        service, _ = _make_stubs(probes=probes)
        dashboard = await service.build_dashboard()

        neo4j, rabbitmq = dashboard.components.items[4], dashboard.components.items[5]
        assert (neo4j.detail, neo4j.status) == ("ConnectionRefusedError", HealthStatus.UNHEALTHY)
        assert neo4j.latency_ms is not None and neo4j.latency_ms >= 0
        assert (rabbitmq.detail, rabbitmq.status) == ("StorageError", HealthStatus.UNHEALTHY)
        assert dashboard.status is HealthStatus.UNHEALTHY

    async def test_probe_failure_logs_component_and_detail_only(self, caplog: pytest.LogCaptureFixture) -> None:
        """探测失败以 WARNING 记组件名与失败类别——不记异常消息（消息可能含主机、端口与口令）."""
        secret = "postgres://user:SECRET-PASSWORD@10.0.0.9:5432/db"  # pragma: allowlist secret
        probes = (_probe("postgresql", error=ConnectionError(secret)),) + tuple(_probe(name) for name in _COMPONENT_NAMES[1:])
        service, _ = _make_stubs(probes=probes)
        with caplog.at_level(logging.WARNING, logger=_SERVICE_LOGGER):
            await service.build_dashboard()

        warnings = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
        assert any("postgresql" in message and "ConnectionError" in message for message in warnings), warnings
        assert all("SECRET-PASSWORD" not in message and "10.0.0.9" not in message for message in warnings), warnings

    async def test_check_failed_result_passes_through(self) -> None:
        """适配器给出的 check_failed 结果原样进入组件段（失败类别映射归适配器）."""
        check_failed = ComponentProbeResult(
            name="neo4j", critical=False, status=HealthStatus.UNHEALTHY, latency_ms=3.0, detail="check_failed"
        )
        probes = tuple(_probe(name) for name in _COMPONENT_NAMES[:4]) + (
            _probe("neo4j", result=check_failed),
            _probe("rabbitmq"),
        )
        service, _ = _make_stubs(probes=probes)
        dashboard = await service.build_dashboard()

        assert dashboard.components.items[4] == check_failed
        assert dashboard.status is HealthStatus.DEGRADED

    async def test_empty_probe_set_gives_empty_items(self) -> None:
        """探测集为空（服务级手工装配）→ 组件段条目为空元组、哨兵照常."""
        service, _ = _make_stubs(probes=())
        dashboard = await service.build_dashboard()

        assert dashboard.components.items == () and dashboard.components.available is True

    async def test_component_pipeline_failure_marks_every_component_unhealthy(self) -> None:
        """探测管线自身失败（适配器违约——返回畸形结果）：六条 unhealthy 条目（失败类别取异常类名），不报绿."""
        probes = tuple(_malformed_probe(name) for name in _COMPONENT_NAMES)
        service, _ = _make_stubs(probes=probes)
        dashboard = await service.build_dashboard()

        assert [(item.name, item.critical, item.status, item.detail) for item in dashboard.components.items] == [
            (name, name in _CRITICAL, HealthStatus.UNHEALTHY, "AttributeError") for name in _COMPONENT_NAMES
        ]
        assert all(item.latency_ms is None for item in dashboard.components.items)
        assert dashboard.status is HealthStatus.UNHEALTHY

    async def test_probe_latency_on_the_exception_path_is_in_milliseconds(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """探测抛异常路径的耗时以毫秒计（两次读钟相差 0.012 秒 → 12.0 毫秒）.

        打桩全局 ``time.perf_counter``（探测适配器与服务引用的是同一个 ``time`` 模块）；只挂一个失败探测——
        该路径恰读钟两次；用 ``monkeypatch.context()`` 在用例返回前还原（pytest 自身的耗时统计也读它）.
        """
        ticks = iter([1.0, 1.012])
        with monkeypatch.context() as patched:
            patched.setattr(time, "perf_counter", lambda: next(ticks, 1.012))
            service, _ = _make_stubs(probes=(_probe("postgresql", error=ConnectionError("down")),))
            dashboard = await service.build_dashboard()

        (item,) = dashboard.components.items
        assert (item.status, item.detail) == (HealthStatus.UNHEALTHY, "ConnectionError")
        assert item.latency_ms == pytest.approx(12.0)


# ===================================================================
# Task 6C：段级容错
# ===================================================================


class TestSectionFaultTolerance:
    """五段各注入一种失败只降级该段；events 段按子源容错、三子源串行、取消透传."""

    @pytest.mark.parametrize(
        ("section", "source"), [("agents", "agents"), ("latency", "latency"), ("tokens", "tokens"), ("cache", "cache")]
    )
    async def test_section_failure_degrades_only_that_section(self, section: str, source: str) -> None:
        """单段失败：只有该段 available=False 且 error_code 为 UNCODED:<异常类名>，其余段照常、视图不抛."""
        service, stubs = _make_stubs(cache_error=_DOWN if source == "cache" else None)
        if source != "cache":
            _break(stubs, source)
        dashboard = await service.build_dashboard()

        failed = _section(dashboard, section)
        assert failed.available is False and failed.degraded is True and failed.error_code == _UNCODED
        others = [name for name in ("components", "agents", "latency", "tokens", "cache", "events") if name != section]
        assert all(_section(dashboard, name).available for name in others), section
        assert dashboard.build_degraded is True and dashboard.status is HealthStatus.DEGRADED

    async def test_domain_exception_code_is_reported_verbatim(self) -> None:
        """领域异常的 error_code 写异常码（如 EXCEPTION_103），不是 UNCODED 形态."""
        service, stubs = _make_stubs()
        _break(stubs, "tokens", StorageError("db down", cause=None))
        dashboard = await service.build_dashboard()

        assert dashboard.tokens.available is False and dashboard.tokens.error_code == "EXCEPTION_103"

    async def test_degraded_agents_section_carries_empty_payload(self) -> None:
        """agents 降级：条目为空、两个计数为 0、上限照常给出."""
        service, stubs = _make_stubs()
        _break(stubs, "agents")
        dashboard = await service.build_dashboard()

        assert dashboard.agents == AgentsSection(
            items=(), active_sessions=0, failed_count=0, max_sessions=10, available=False, degraded=True, error_code=_UNCODED
        )

    async def test_degraded_latency_section_carries_empty_payload(self) -> None:
        """latency 降级：条目为空元组."""
        service, stubs = _make_stubs()
        _break(stubs, "latency")
        dashboard = await service.build_dashboard()

        assert dashboard.latency == LatencySection(items=(), available=False, degraded=True, error_code=_UNCODED)

    async def test_degraded_tokens_section_keeps_window_starts(self) -> None:
        """tokens 降级：零合计、24 个零桶、by_model 为空，三个窗口起点照常给出."""
        service, stubs = _make_stubs()
        _break(stubs, "tokens")
        dashboard = await service.build_dashboard()

        tokens = dashboard.tokens
        assert tokens.today == _ZERO_TOTALS and tokens.month == _ZERO_TOTALS and tokens.by_model == ()
        assert len(tokens.trend) == 24 and all(point.calls == 0 and point.total_tokens == 0 for point in tokens.trend)
        assert tokens.trend[0].hour_start == tokens.trend_start
        assert (tokens.today_start, tokens.month_start) == (
            _NOW.replace(hour=0, minute=0),
            _NOW.replace(day=1, hour=0, minute=0),
        )

    async def test_degraded_cache_section_is_zeroed(self) -> None:
        """cache 降级：命中率与三个计数取 0."""
        service, _ = _make_stubs(cache_error=_DOWN)
        dashboard = await service.build_dashboard()

        cache = dashboard.cache
        assert (cache.hit_rate, cache.hits, cache.misses, cache.estimated_tokens_saved) == (0.0, 0, 0, 0)
        assert cache.available is False and cache.degraded is True

    async def test_events_section_all_sources_failed_is_unavailable(self) -> None:
        """events 三子源全失败 → available=False、三个字段皆 None、带第一个失败子源的码."""
        service, stubs = _make_stubs()
        for source in ("outbox", "dead_letter", "exceptions"):
            _break(stubs, source)
        dashboard = await service.build_dashboard()

        events = dashboard.events
        assert (events.outbox, events.dead_letters_pending, events.exceptions) == (None, None, None)
        assert events.available is False and events.degraded is True and events.error_code == _UNCODED
        assert dashboard.build_degraded is True

    @pytest.mark.parametrize(
        ("source", "null_field"),
        [("outbox", "outbox"), ("dead_letter", "dead_letters_pending"), ("exceptions", "exceptions")],
        ids=["outbox", "dead-letter", "exceptions"],
    )
    async def test_single_source_failure_keeps_events_available(self, source: str, null_field: str) -> None:
        """events 单子源失败：只有对应字段为 None、available=True、degraded=True 并带异常码."""
        service, stubs = _make_stubs()
        _break(stubs, source, StorageError("down", cause=None))
        dashboard = await service.build_dashboard()

        events = dashboard.events
        assert getattr(events, null_field) is None, f"{null_field} 应为 None"
        others = {"outbox", "dead_letters_pending", "exceptions"} - {null_field}
        assert all(getattr(events, name) is not None for name in others)
        assert events.available is True and events.degraded is True and events.error_code == "EXCEPTION_103"

    async def test_multiple_source_failures_report_the_first_one(self) -> None:
        """多个子源失败：error_code 取第一个失败子源的码."""
        service, stubs = _make_stubs()
        _break(stubs, "dead_letter", StorageError("db down", cause=None))
        _break(stubs, "exceptions")
        dashboard = await service.build_dashboard()

        assert dashboard.events.error_code == "EXCEPTION_103" and dashboard.events.exceptions is None

    async def test_outbox_first_read_failure_short_circuits(self) -> None:
        """发件箱子源第一个读失败即短路——第二个读不再执行."""
        service, stubs = _make_stubs()
        _break(stubs, "outbox")
        dashboard = await service.build_dashboard()

        assert dashboard.events.outbox is None
        stubs.outbox_repository.oldest_pending_at.assert_not_called()

    async def test_events_sources_run_sequentially(self) -> None:
        """events 段三子源顺序执行：发件箱两读依次、再读死信、最后同步读异常计数——无重叠在途."""
        concurrency = _Concurrency()

        async def _traced_async(label: str, value: Any) -> Any:
            concurrency.enter(label)
            await asyncio.sleep(0)
            concurrency.leave()
            return value

        def _traced_sync(label: str, value: Any) -> Any:
            concurrency.enter(label)
            concurrency.leave()
            return value

        service, stubs = _make_stubs()
        stubs.outbox_repository.count_by_status.side_effect = partial(_traced_async, "count_by_status", {"pending": 1})
        stubs.outbox_repository.oldest_pending_at.side_effect = partial(_traced_async, "oldest_pending_at", None)
        stubs.dead_letter_queue.count_pending.side_effect = partial(_traced_async, "count_pending", 0)
        stubs.exception_metrics.collect_as_dict.side_effect = lambda: _traced_sync("collect_as_dict", {})

        await service.build_dashboard()

        assert concurrency.peak == 1, f"三子源应顺序执行（无重叠在途）: peak={concurrency.peak}"
        assert concurrency.order == ["count_by_status", "oldest_pending_at", "count_pending", "collect_as_dict"]

    @pytest.mark.parametrize(
        "failing", ["section", "probe", "evaluation"], ids=["section-gather", "probe-gather", "evaluation-gather"]
    )
    async def test_cancelled_error_raised_by_a_child_propagates(self, failing: str) -> None:
        """子任务抛出 CancelledError：三类 gather（六段、六探测、评估快照）都原样上抛，不被当作失败结果."""
        cancelled = asyncio.CancelledError()
        probes = tuple(
            _probe(name, error=cancelled) if failing == "probe" and name == "redis" else _probe(name)
            for name in _COMPONENT_NAMES
        )
        service, stubs = _make_stubs(probes=probes)
        if failing == "section":
            stubs.agent_repository.list_all.side_effect = cancelled
        elif failing == "evaluation":
            stubs.agent_repository.list_all.return_value = [_agent(updated_at=_NOW)]
            stubs.snapshot_repository.load.side_effect = cancelled

        with pytest.raises(asyncio.CancelledError):
            await service.build_dashboard()

    async def test_outer_task_cancellation_propagates(self) -> None:
        """外层任务取消：构建协程被取消且 CancelledError 上抛."""
        probes = tuple(_probe(name, delay=30.0) for name in _COMPONENT_NAMES)
        service, _ = _make_stubs(probes=probes)
        task = asyncio.ensure_future(service.build_dashboard())
        await asyncio.sleep(0.02)
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task


# ===================================================================
# 代码审查 Round 1：数据段读取的时间预算（DC-26）
# ===================================================================


class TestSectionTimeBudget:
    """挂起型故障按不可用降级：数据段读取受段预算约束，快照在预算内返回；组件段豁免、events 段按子源计."""

    @pytest.mark.parametrize(("source", "section"), [("tokens", "tokens"), ("agents", "agents")])
    async def test_hanging_source_times_out_as_a_degraded_section(
        self, source: str, section: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        """挂起的数据源被段预算判超时：该段不可用且异常码 UNCODED:TimeoutError，内层协程被取消，快照在预算内返回."""
        service, stubs = _make_stubs(policy=DashboardPolicy(section_timeout_seconds=0.05))
        tracker = _Concurrency()
        _hang(stubs, source, tracker)
        started = time.perf_counter()
        with caplog.at_level(logging.WARNING, logger=_SERVICE_LOGGER):
            dashboard = await asyncio.wait_for(service.build_dashboard(), timeout=2.0)
        elapsed = time.perf_counter() - started

        degraded = _section(dashboard, section)
        assert degraded.available is False and degraded.degraded is True
        assert degraded.error_code == "UNCODED:TimeoutError"
        assert dashboard.build_degraded is True and dashboard.status is HealthStatus.DEGRADED
        assert elapsed < 1.0, f"快照应在段预算量级内返回: {elapsed:.3f}s"
        assert tracker.in_flight == 0, "挂起的内层协程应已被取消"
        assert any("UNCODED:TimeoutError" in record.getMessage() for record in caplog.records)

    async def test_hanging_outbox_read_spares_the_exception_counter(self, caplog: pytest.LogCaptureFixture) -> None:
        """挂起的发件箱读耗尽 events 段预算：两个 PG 子源为 null，进程内的异常计数子源仍在（三子源各自容错）."""
        service, stubs = _make_stubs(policy=DashboardPolicy(section_timeout_seconds=0.05))
        tracker = _Concurrency()
        _hang(stubs, "outbox", tracker)
        with caplog.at_level(logging.WARNING, logger=_SERVICE_LOGGER):
            dashboard = await asyncio.wait_for(service.build_dashboard(), timeout=2.0)

        events = dashboard.events
        assert events.outbox is None and events.dead_letters_pending is None
        assert events.exceptions is not None
        assert events.available is True and events.degraded is True
        assert events.error_code == "UNCODED:TimeoutError"
        assert tracker.in_flight == 0
        stubs.dead_letter_queue.count_pending.assert_not_awaited()  # 预算耗尽后内层协程不启动
        assert any("dead_letters" in record.getMessage() for record in caplog.records)

    async def test_components_section_is_exempt_from_the_section_budget(self) -> None:
        """组件段不受段预算包裹：探测预算与段预算等值且六探测挂起 → 仍得六个 timeout 条目（外层包裹会抢先取消 gather）."""
        probes = tuple(_probe(name, delay=30.0) for name in _COMPONENT_NAMES)
        policy = DashboardPolicy(probe_timeout_seconds=0.05, section_timeout_seconds=0.05)
        service, _ = _make_stubs(probes=probes, policy=policy)
        dashboard = await asyncio.wait_for(service.build_dashboard(), timeout=2.0)

        assert [(item.name, item.detail) for item in dashboard.components.items] == [
            (name, "timeout") for name in _COMPONENT_NAMES
        ]
        assert dashboard.status is HealthStatus.UNHEALTHY

    async def test_read_is_not_started_when_remaining_budget_is_within_clock_resolution(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """余量不超过时钟分辨率时读不发起（协程以已关闭态结束），以 TimeoutError 返回.

        事件循环的定时器可提前至多一个时钟分辨率触发——粗时钟平台（Windows 约 15.6ms）上预算耗尽后的余量
        是 0 ~ 15.6ms 的正数，``wait_for`` 会先启动读再取消。Linux 的分辨率是 1 纳秒、自然构造不出这样的
        正余量（两次读钟间隔数十纳秒）——以放大分辨率常量构造。
        「协程已被关闭」以 ``inspect.getcoroutinestate`` 判定（确定性）——不以 never-awaited 告警判定：
        告警在协程对象析构时发出、取决于 GC 时机（变异实证：忘关协程时该告警落不进观测块）。
        """
        monkeypatch.setattr(service_module, "_CLOCK_RESOLUTION", 0.05)
        started: list[int] = []

        async def _read() -> None:
            started.append(1)

        loop = asyncio.get_running_loop()
        read = _read()
        with pytest.raises(TimeoutError):
            await HealthDashboardService._before(loop.time() + 0.01, read)

        assert started == [], "余量不超过分辨率时读不应发起"
        assert inspect.getcoroutinestate(read) == inspect.CORO_CLOSED, "未发起的协程应已关闭（否则析构时发 never-awaited 告警）"

    @pytest.mark.parametrize("offset", [0.0, -1.0], ids=["exactly-exhausted", "past-deadline"])
    async def test_read_is_not_started_when_budget_is_exhausted(self, offset: float) -> None:
        """余量恰为 0 或为负：读不发起、协程被关闭、以 TimeoutError 返回（回归锁）."""
        started: list[int] = []

        async def _read() -> None:
            started.append(1)

        loop = asyncio.get_running_loop()
        read = _read()
        with pytest.raises(TimeoutError):
            await HealthDashboardService._before(loop.time() + offset, read)

        assert started == []
        assert inspect.getcoroutinestate(read) == inspect.CORO_CLOSED, "未发起的协程应已关闭"

    def test_remaining_budget_keeps_the_full_margin_above_one_clock_resolution(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """余量大于一个时钟分辨率时取满余量（不减一个分辨率）；不超过则取 0.

        事件循环的定时器可提前至多一个分辨率触发——减掉一个分辨率后落在 (0, RES) 的正超时仍会抢在读任务
        首步之前触发，粗时钟平台上「先启动再取消」的窗口由 (RES, RES+δ) 扩成 (RES, 2×RES)。
        """
        monkeypatch.setattr(service_module, "_CLOCK_RESOLUTION", 0.05)

        budget = HealthDashboardService._remaining_budget(deadline=1000.08, now=1000.0)

        assert budget > service_module._CLOCK_RESOLUTION, "余量 0.08（介于一个与两个分辨率之间）应取满"
        assert budget == pytest.approx(0.08)
        assert HealthDashboardService._remaining_budget(deadline=1000.05, now=1000.0) == 0.0
        assert HealthDashboardService._remaining_budget(deadline=1000.0, now=1000.0) == 0.0
        assert HealthDashboardService._remaining_budget(deadline=999.0, now=1000.0) == 0.0


# ===================================================================
# Task 6C：Agent 段
# ===================================================================


class TestAgentsSection:
    """Agent 条目映射、排序/截断/计数、评估读取与有界并发."""

    async def test_agent_items_map_entity_fields(self) -> None:
        """条目逐字段来自实体：标识字符串化、角色与状态取枚举值、failed 判 unhealthy 并带失败原因."""
        running = _agent(status=AgentStatus.RUNNING, role=AgentRole.CFO, updated_at=_NOW)
        failed = _agent(status=AgentStatus.FAILED, updated_at=_NOW - timedelta(minutes=1), failure_reason="工具调用超时")
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = [failed, running]
        dashboard = await service.build_dashboard()

        items = dashboard.agents.items
        assert [item.agent_id for item in items] == [str(running.agent_id), str(failed.agent_id)], "按更新时间降序"
        assert (items[0].name, items[0].role, items[0].status, items[0].health) == (
            running.name,
            "cfo",
            "running",
            HealthStatus.HEALTHY,
        )
        assert (items[1].status, items[1].health, items[1].failure_reason) == ("failed", HealthStatus.UNHEALTHY, "工具调用超时")
        assert items[1].updated_at == failed.updated_at
        assert dashboard.status is HealthStatus.DEGRADED, "存在 failed 的 Agent → 降级"

    async def test_counts_cover_all_enumerated_agents_before_truncation(self) -> None:
        """300 个键：条目是最新的 200 个（按更新时间降序），两个计数覆盖全部 300 个（截断之前求和）."""
        cycle = (AgentStatus.RUNNING, AgentStatus.FAILED, AgentStatus.WAITING, AgentStatus.IDLE, AgentStatus.COMPLETED)
        agents = [_agent(status=cycle[index % 5], updated_at=_NOW - timedelta(seconds=index)) for index in range(300)]
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = agents
        dashboard = await service.build_dashboard()

        agents_section = dashboard.agents
        assert len(agents_section.items) == 200
        newest = sorted(agents, key=lambda item: item.updated_at, reverse=True)
        assert [item.updated_at for item in agents_section.items] == [agent.updated_at for agent in newest[:200]]
        assert (agents_section.active_sessions, agents_section.failed_count) == (120, 60)
        assert agents_section.max_sessions == 10

    async def test_scan_limit_comes_from_policy(self) -> None:
        """枚举上限取策略的 agent_scan_limit."""
        service, stubs = _make_stubs(policy=DashboardPolicy(agent_scan_limit=500))
        await service.build_dashboard()
        stubs.agent_repository.list_all.assert_awaited_once_with(limit=500)

    async def test_evaluation_scores_come_from_the_read_only_channel(self) -> None:
        """评估分数走只读通道：load(agent-evaluation-{agent_id}) + 最近一次评估的四分数."""
        agent = _agent(updated_at=_NOW)
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = [agent]
        stubs.snapshot_repository.load.return_value = _evaluation_snapshot(agent, _evaluation_checkpoint(agent, overall=0.42))
        dashboard = await service.build_dashboard()

        stubs.snapshot_repository.load.assert_awaited_once_with(f"{EVALUATION_SESSION_PREFIX}{agent.agent_id}")
        item = dashboard.agents.items[0]
        assert (item.overall_score, item.hallucination_score, item.context_relevance, item.confidence_accuracy) == (
            0.42,
            0.1,
            0.8,
            0.7,
        )

    async def test_agent_without_evaluation_has_null_scores(self) -> None:
        """无评估记录（快照缺席）的 Agent 四个分数为 None."""
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = [_agent(updated_at=_NOW)]
        dashboard = await service.build_dashboard()

        item = dashboard.agents.items[0]
        assert (item.overall_score, item.hallucination_score, item.context_relevance, item.confidence_accuracy) == (None,) * 4

    async def test_latest_evaluation_wins(self) -> None:
        """多个评估记录取最近一次（evaluation_history[-1]）."""
        agent = _agent(updated_at=_NOW)
        older = EvaluationCheckpoint(
            recorded_at=_NOW - _HOUR,
            agent_id=str(agent.agent_id),
            hallucination_score=0.9,
            context_relevance=0.2,
            confidence_accuracy=0.3,
            overall_score=0.1,
            predicted_confidence=0.5,
        )
        latest = EvaluationCheckpoint(
            recorded_at=_NOW,
            agent_id=str(agent.agent_id),
            hallucination_score=0.2,
            context_relevance=0.6,
            confidence_accuracy=0.4,
            overall_score=0.8,
            predicted_confidence=0.5,
        )
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = [agent]
        stubs.snapshot_repository.load.return_value = _evaluation_snapshot(agent, older, latest)
        dashboard = await service.build_dashboard()

        item = dashboard.agents.items[0]
        assert (item.overall_score, item.hallucination_score, item.context_relevance, item.confidence_accuracy) == (
            0.8,
            0.2,
            0.6,
            0.4,
        )

    async def test_corrupt_snapshot_is_treated_as_no_evaluation(self, caplog: pytest.LogCaptureFixture) -> None:
        """损坏快照按无评估处理（四分数 None）并留 WARNING 痕迹——不令整段失败."""
        from src.domain.entities.checkpoint_snapshot import CheckpointSnapshot

        agent = _agent(updated_at=_NOW)
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = [agent]
        stubs.snapshot_repository.load.return_value = CheckpointSnapshot(
            session_id=f"{EVALUATION_SESSION_PREFIX}{agent.agent_id}", state_data={"agent_id": str(agent.agent_id)}
        )
        with caplog.at_level(logging.WARNING, logger=_SERVICE_LOGGER):
            dashboard = await service.build_dashboard()

        assert dashboard.agents.available is True
        item = dashboard.agents.items[0]
        assert (item.overall_score, item.hallucination_score, item.context_relevance, item.confidence_accuracy) == (None,) * 4
        assert any(record.levelno == logging.WARNING for record in caplog.records)

    async def test_evaluation_load_failure_is_isolated_per_agent(self) -> None:
        """单个 Agent 的评估读取失败只影响该 Agent（四分数 None），其余 Agent 照常."""
        first, second = _agent(updated_at=_NOW), _agent(updated_at=_NOW - timedelta(minutes=1))
        first_snapshot = _evaluation_snapshot(first)
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = [first, second]

        async def _load(session_id: str) -> Any:
            if session_id == f"{EVALUATION_SESSION_PREFIX}{first.agent_id}":
                return first_snapshot
            raise ConnectionError("snapshot store down")

        stubs.snapshot_repository.load.side_effect = _load
        dashboard = await service.build_dashboard()

        assert dashboard.agents.available is True
        assert {item.agent_id: item.overall_score for item in dashboard.agents.items} == {
            str(first.agent_id): 0.9,
            str(second.agent_id): None,
        }

    async def test_evaluation_loads_are_bounded(self) -> None:
        """评估读取有界并发：100 个 Agent 的 load 同时在途数不超过闸上限，且全部完成."""
        concurrency = _Concurrency()
        agents = [_agent(updated_at=_NOW - timedelta(seconds=index)) for index in range(100)]

        async def _load(session_id: str) -> None:
            concurrency.enter("load")
            await asyncio.sleep(0.01)
            concurrency.leave()
            return None

        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = agents
        stubs.snapshot_repository.load.side_effect = _load
        dashboard = await asyncio.wait_for(service.build_dashboard(), timeout=5.0)

        gate = service_module._EVALUATION_LOAD_CONCURRENCY
        assert len(dashboard.agents.items) == 100
        assert 1 <= concurrency.peak <= gate, f"评估读取并发度应不超过闸上限 {gate}: peak={concurrency.peak}"
        assert concurrency.in_flight == 0

    async def test_evaluation_loads_are_bounded_across_concurrent_builds(self) -> None:
        """进程级并发闸：同一事件循环内两路并发构建的评估读取合计在途峰值不超过闸上限."""
        concurrency = _Concurrency()
        agents = [_agent(updated_at=_NOW - timedelta(seconds=index)) for index in range(100)]

        async def _load(session_id: str) -> None:
            concurrency.enter("load")
            await asyncio.sleep(0.01)
            concurrency.leave()
            return None

        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = agents
        stubs.snapshot_repository.load.side_effect = _load
        first, second = await asyncio.wait_for(
            asyncio.gather(service.build_dashboard(), service.build_dashboard()), timeout=5.0
        )

        gate = service_module._EVALUATION_LOAD_CONCURRENCY
        assert len(first.agents.items) == len(second.agents.items) == 100
        assert concurrency.peak <= gate, f"两路构建的评估读取合计并发应不超过闸上限 {gate}: peak={concurrency.peak}"
        assert concurrency.in_flight == 0

    async def test_permits_are_returned_when_a_build_times_out(self) -> None:
        """共享闸的许可不因取消而泄漏：挂起构建超时期间在途的慢构建，超时后仍能占满闸上限.

        两路构建分属预算不同的两个服务实例（闸是模块级按事件循环分的，与实例无关）——同一实例的两路构建
        共享同一预算与截止时刻、会同时超时。慢构建的段预算显式放大（不依赖缺省预算的余量）；峰值只计慢构建的读取。
        """
        concurrency = _Concurrency()
        hanging, hanging_stubs = _make_stubs(policy=DashboardPolicy(section_timeout_seconds=0.05))
        slow, slow_stubs = _make_stubs(policy=DashboardPolicy(section_timeout_seconds=10.0))
        hanging_stubs.agent_repository.list_all.return_value = [
            _agent(updated_at=_NOW - timedelta(seconds=index)) for index in range(100)
        ]
        slow_stubs.agent_repository.list_all.return_value = [
            _agent(updated_at=_NOW - timedelta(minutes=10, seconds=index)) for index in range(100)
        ]

        async def _hang_forever(session_id: str) -> None:
            await asyncio.Event().wait()

        async def _slow_load(session_id: str) -> None:
            concurrency.enter("slow")
            await asyncio.sleep(0.01)
            concurrency.leave()
            return None

        hanging_stubs.snapshot_repository.load.side_effect = _hang_forever
        slow_stubs.snapshot_repository.load.side_effect = _slow_load
        timed_out, healthy = await asyncio.wait_for(
            asyncio.gather(hanging.build_dashboard(), slow.build_dashboard()), timeout=5.0
        )

        assert timed_out.agents.available is False and timed_out.agents.error_code == "UNCODED:TimeoutError"
        assert healthy.agents.available is True
        gate = service_module._EVALUATION_LOAD_CONCURRENCY
        assert concurrency.peak == gate, f"慢构建在挂起构建超时后应能占满闸上限 {gate}: peak={concurrency.peak}"
        assert concurrency.in_flight == 0

    def test_concurrent_builds_on_two_event_loops_do_not_share_a_gate(self) -> None:
        """跨循环回归锁：两个事件循环上的构建并发在途时各用各的闸.

        闸只在争用时绑定事件循环——若两个循环共用一个闸（登记表不按循环分键），后到的循环在争用时取许可会抛
        「bound to a different event loop」，被单 Agent 读取的容错吞为「无评估」（分数落为 None、段仍可用）。
        构造：线程 1 的构建持闸挂起（令闸在它的循环上保持存活），线程 2 同时在另一循环上做争用构建；
        以「两侧的四个评估分数都逐值在位」判定各自用上了自己的闸。
        """
        held = threading.Event()
        release = threading.Event()
        errors: list[BaseException] = []
        dashboards: dict[str, list[HealthDashboard]] = {}

        def _run(key: str, *, is_holder: bool) -> None:
            try:
                if is_holder:
                    # 持闸一侧挂起多久取决于争用一侧的耗时——段预算显式放大，慢 CI 上不先于放行超时
                    dashboards[key] = asyncio.run(
                        _contended_builds(held=held, stall=release, policy=DashboardPolicy(section_timeout_seconds=30.0))
                    )
                else:
                    dashboards[key] = asyncio.run(_contended_builds())
            except BaseException as error:
                # 线程内的异常带回主线程断言（线程内静默吞错会让本用例恒绿）
                errors.append(error)

        holder = threading.Thread(target=_run, args=("holder",), kwargs={"is_holder": True})
        holder.start()
        assert held.wait(timeout=5.0), "线程 1 的构建应已持闸挂起"
        contender = threading.Thread(target=_run, args=("contender",), kwargs={"is_holder": False})
        contender.start()
        contender.join(timeout=10.0)
        assert not contender.is_alive(), "线程 2 的争用构建应在 10 秒内结束（可能卡在了别人的闸上）"
        release.set()
        holder.join(timeout=10.0)
        assert not holder.is_alive(), "线程 1 的持闸构建应在放行后结束"

        assert not errors, errors
        for key in ("holder", "contender"):
            assert len(dashboards[key]) == 2
            for dashboard in dashboards[key]:
                assert dashboard.agents.available is True
                assert {item.overall_score for item in dashboard.agents.items} == {0.9}, f"{key} 一侧的读取应全部跑完"

    async def test_truncation_breaks_ties_by_agent_id(self) -> None:
        """更新时刻相同的 Agent 以 agent_id 决胜：截断结果不随枚举顺序漂移."""
        agents = sorted((_agent(updated_at=_NOW) for _ in range(201)), key=lambda agent: str(agent.agent_id))
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = agents
        dashboard = await service.build_dashboard()

        kept = {item.agent_id for item in dashboard.agents.items}
        assert len(kept) == 200
        assert kept == {str(agent.agent_id) for agent in agents[1:]}, "被截掉的应是 agent_id 最小的那条"

    async def test_agent_health_follows_status(self) -> None:
        """health 只看状态：failed 为 unhealthy，其余（idle/running/waiting/completed）为 healthy."""
        agents = [_agent(status=status, updated_at=_NOW - timedelta(minutes=index)) for index, status in enumerate(AgentStatus)]
        service, stubs = _make_stubs()
        stubs.agent_repository.list_all.return_value = agents
        dashboard = await service.build_dashboard()

        by_status = {item.status: item.health for item in dashboard.agents.items}
        assert by_status["failed"] is HealthStatus.UNHEALTHY
        assert all(
            by_status[status.value] is HealthStatus.HEALTHY for status in AgentStatus if status is not AgentStatus.FAILED
        )


class TestEvaluationGateBudget:
    """评估读取并发闸的取值依据：字面锁 + 两级连接预算不变量 + 时延侧算术不变量（代码审查 Round 2）.

    闸是进程级（按事件循环分）的依赖保护值，须随被保护资源的预算（Redis 连接池——非阻塞，超限即抛）
    与调用方的时延预算（数据段预算）双向标定；只按一侧取值会把另一侧击穿。
    """

    #: AC-9 的并发查看路数（验收与集成的 20 路并发场景同值）
    _CONCURRENT_BUILDS = 20
    #: 跨可用区 Redis 的往返量级
    _RTT_SECONDS = 0.005
    #: 实测放大系数——真实服务替身探针（含 SCAN、探测与段编排）的 make-span 比排队公式高约两成；
    #: 系数按闸 16 标定：字面锁钉住闸值，上调须重标
    _MEASURED_AMPLIFICATION = 1.25

    def test_gate_literal(self) -> None:
        """闸上限的字面锁：16——单构建 16 + 组件探测 PING 1 + Agent 枚举 SCAN 1 = 18，落在部署模板的池上限 20 内."""
        assert service_module._EVALUATION_LOAD_CONCURRENCY == 16

    def test_single_build_fits_the_deployment_template_pool(self) -> None:
        """单构建连接预算：评估读 + PING + SCAN 不超过部署模板的 Redis 池上限.

        池非阻塞——超限即抛；评估读超限会被快照存储吞成 None 分数（段仍可用，静默空分）。
        """
        template = _REPO_ROOT / "deploy" / "redis" / ".env.example"
        matched = re.search(r"^REDIS_MAX_CONNECTIONS=(\d+)$", template.read_text(encoding="utf-8"), flags=re.MULTILINE)
        assert matched is not None, f"部署模板缺少 REDIS_MAX_CONNECTIONS: {template}"
        template_pool = int(matched.group(1))
        gate = service_module._EVALUATION_LOAD_CONCURRENCY
        assert gate + 2 <= template_pool, (
            f"评估闸 {gate} + 2 超出部署模板池上限 {template_pool}——超出的评估读会被吞成 None 分数"
        )

    def test_twenty_concurrent_builds_fit_the_default_pool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """20 路并发满载的连接预算：闸 + 每路 (SCAN + PING) 不超过代码缺省池上限.

        pytest 进程内 ``tests/environments.py`` 把 ``REDIS_MAX_CONNECTIONS`` 强制为 256——不删环境变量时该断言恒真。
        """
        monkeypatch.delenv("REDIS_MAX_CONNECTIONS", raising=False)
        default_pool = RedisConfig.from_env().max_connections
        assert default_pool == 100
        gate = service_module._EVALUATION_LOAD_CONCURRENCY
        assert gate + 2 * self._CONCURRENT_BUILDS <= default_pool, f"评估闸 {gate} + 2 × 20 超出缺省池上限 {default_pool}"

    def test_queueing_delay_stays_within_the_section_budget(self) -> None:
        """时延侧算术不变量：20 路并发 × 满载 Agent × RTT 5ms 的排队时延（乘实测放大系数）不超过段预算."""
        policy = DashboardPolicy()
        gate = service_module._EVALUATION_LOAD_CONCURRENCY
        queue_seconds = policy.max_agents * self._RTT_SECONDS * self._CONCURRENT_BUILDS / gate * self._MEASURED_AMPLIFICATION
        assert queue_seconds <= policy.section_timeout_seconds, (
            f"排队时延估算 {queue_seconds:.2f}s 超出段预算 {policy.section_timeout_seconds}s"
        )


# ===================================================================
# Task 6C：延迟段
# ===================================================================


class TestLatencySection:
    """两个检索操作恒在、达标判定的三条边界."""

    async def test_latency_items_come_from_window_snapshots(self) -> None:
        """两个操作各一条：分位数与样本数来自窗口快照，窗口长度与目标来自快照与策略."""
        service, stubs = _make_stubs()
        stubs.latency.snapshot.side_effect = lambda operation: _latency_snapshot(operation, samples=40, p95=321.5)
        dashboard = await service.build_dashboard()

        assert {item.operation for item in dashboard.latency.items} == {"retrieval.hybrid", "retrieval.layered"}
        for item in dashboard.latency.items:
            assert (item.sample_count, item.p50_ms, item.p95_ms, item.p99_ms, item.max_ms) == (40, 321.5, 321.5, 321.5, 321.5)
            assert item.window_seconds == 600 and item.target_p95_ms == 800.0 and item.within_target is True

    async def test_target_exactly_met_counts_as_within_target(self) -> None:
        """within_target = (p95 <= target)：恰等于目标算达标."""
        service, stubs = _make_stubs()
        stubs.latency.snapshot.side_effect = lambda operation: _latency_snapshot(operation, samples=20, p95=800.0)
        dashboard = await service.build_dashboard()

        assert {item.within_target for item in dashboard.latency.items} == {True}
        assert dashboard.status is HealthStatus.HEALTHY

    async def test_over_target_samples_degrade_the_system(self) -> None:
        """样本数达标且 P95 超过目标 → within_target 为 False → 系统降级."""
        service, stubs = _make_stubs()
        stubs.latency.snapshot.side_effect = lambda operation: _latency_snapshot(operation, samples=20, p95=900.0)
        dashboard = await service.build_dashboard()

        assert {item.within_target for item in dashboard.latency.items} == {False}
        assert dashboard.status is HealthStatus.DEGRADED

    async def test_over_target_samples_below_threshold_stay_undecided(self) -> None:
        """19 个超标样本：within_target 为 None，系统不因此降级."""
        service, stubs = _make_stubs()
        stubs.latency.snapshot.side_effect = lambda operation: _latency_snapshot(operation, samples=19, p95=900.0)
        dashboard = await service.build_dashboard()

        assert {item.within_target for item in dashboard.latency.items} == {None}
        assert dashboard.status is HealthStatus.HEALTHY

    async def test_sample_threshold_is_applied_by_the_service(self) -> None:
        """样本下限由服务按端口模块常量施加：19 个超标样本不给结论，第 20 个才判超标."""
        service, stubs = _make_stubs()
        stubs.latency.snapshot.side_effect = lambda operation: _latency_snapshot(operation, samples=19, p95=900.0)
        undecided = await service.build_dashboard()
        stubs.latency.snapshot.side_effect = lambda operation: _latency_snapshot(operation, samples=20, p95=900.0)
        decided = await service.build_dashboard()

        assert {item.within_target for item in undecided.latency.items} == {None}
        assert undecided.latency.available is True
        assert {item.within_target for item in decided.latency.items} == {False}

    async def test_stat_takes_each_quantile_from_its_own_field(self) -> None:
        """统计条的四个分位各取自快照的对应字段（p50 / p95 / p99 / max 互异）."""
        service, stubs = _make_stubs()
        stubs.latency.snapshot.side_effect = lambda operation: LatencySnapshot(
            operation=operation,
            sample_count=25,
            p50_ms=10.0,
            p95_ms=20.0,
            p99_ms=30.0,
            max_ms=40.0,
            window_seconds=600,
        )
        dashboard = await service.build_dashboard()

        for item in dashboard.latency.items:
            assert (item.p50_ms, item.p95_ms, item.p99_ms, item.max_ms) == (10.0, 20.0, 30.0, 40.0)


# ===================================================================
# Task 6C：Token 窗口推导（UTC 日界 + 单次聚合）
# ===================================================================


def _use_non_utc_local_timezone(monkeypatch: pytest.MonkeyPatch) -> None:
    """令本地时区非 UTC（CI 容器缺省就是 UTC——不注入则「窗口按本地时区」的变异体存活）."""
    monkeypatch.setenv("TZ", "Asia/Shanghai")
    time.tzset()


def _restore_local_timezone(monkeypatch: pytest.MonkeyPatch) -> None:
    """用例收尾复位 C 库时区（monkeypatch 不复位 tzset 的效果，否则污染同 worker 的后续测试）."""
    monkeypatch.undo()
    time.tzset()


def _tokens_query(stubs: _Stubs) -> TokenUsageQuery:
    """取账本被查询的窗口对象."""
    return cast(TokenUsageQuery, stubs.token_ledger.query.await_args.args[0])


class TestTokenWindows:
    """UTC 的今日/本月/趋势窗口推导与单次聚合查询."""

    async def test_windows_use_utc_calendar_boundaries(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """本地时区非 UTC（上海 +8）时窗口仍按 UTC 日界与月初推导；查询窗口取本月起点与趋势起点的较小者."""
        now = datetime(2026, 12, 1, 18, 30, tzinfo=UTC)  # 上海本地已是 12-02 凌晨——本地日界与 UTC 日界不同
        _use_non_utc_local_timezone(monkeypatch)
        try:
            service, stubs = _make_stubs(clock=lambda: now)
            dashboard = await service.build_dashboard()
            query = _tokens_query(stubs)
        finally:
            _restore_local_timezone(monkeypatch)

        month_start = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
        trend_start = datetime(2026, 11, 30, 19, 0, tzinfo=UTC)
        assert dashboard.generated_at == now
        assert dashboard.tokens.today_start == month_start
        assert dashboard.tokens.month_start == month_start
        assert dashboard.tokens.trend_start == trend_start
        assert (query.start, query.end) == (trend_start, now)

    async def test_today_start_follows_utc_midnight_not_local(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """同一天的另一个晚间时刻：UTC 日界仍是当天零点（本地已是次日）."""
        now = datetime(2026, 12, 10, 16, 30, tzinfo=UTC)  # 上海本地 12-11 00:30
        _use_non_utc_local_timezone(monkeypatch)
        try:
            service, _ = _make_stubs(clock=lambda: now)
            dashboard = await service.build_dashboard()
        finally:
            _restore_local_timezone(monkeypatch)

        assert dashboard.tokens.today_start == datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
        assert dashboard.tokens.trend_start == datetime(2026, 12, 9, 17, 0, tzinfo=UTC)

    async def test_month_start_on_a_midnight_utc_boundary(self) -> None:
        """时钟恰为月初整点 00:00:00Z：今日与本月起点重合于同一时刻."""
        now = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
        service, _ = _make_stubs(clock=lambda: now)
        dashboard = await service.build_dashboard()

        assert dashboard.tokens.today_start == dashboard.tokens.month_start == now
        assert dashboard.tokens.trend_start == now - 23 * _HOUR

    async def test_first_day_of_month_excludes_last_month_from_month_window(self) -> None:
        """月初第一天：查询结果含上月经细——合计含之，而 month 与 Σby_model 不含（不直取 totals）."""
        now = datetime(2026, 12, 1, 18, 30, tzinfo=UTC)
        last_month = _bucket(datetime(2026, 11, 30, 20, tzinfo=UTC), 5, model="nov")
        this_month = _bucket(datetime(2026, 12, 1, 2, tzinfo=UTC), 2, model="dec")
        today = _bucket(datetime(2026, 12, 1, 10, tzinfo=UTC), 1, model="dec")
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(last_month, this_month, today)
        dashboard = await service.build_dashboard()

        tokens = dashboard.tokens
        assert stubs.token_ledger.query.return_value.totals.calls == 8, "聚合结果的合计含上月经细"
        assert (tokens.month.calls, tokens.today.calls) == (3, 3), "月初第一天：今日窗口即本月已过的部分"
        assert sum(entry.calls for entry in tokens.by_model) == 3
        assert (tokens.month.total_tokens, tokens.today.total_tokens) == (600, 600)
        assert [entry.model for entry in tokens.by_model] == ["dec"], "上月经细不进本月窗口"

    async def test_trend_keeps_the_last_24_hour_slots_not_the_last_24_rows(self) -> None:
        """月内 30 桶、仅 3 桶落在末 24 小时：trend 恰 24 槽、首槽等于 trend_start、不含窗口外的旧桶."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        trend_start = datetime(2026, 12, 9, 10, tzinfo=UTC)
        first = datetime(2026, 12, 8, 7, tzinfo=UTC)
        buckets = tuple(_bucket(first + index * _HOUR, 1) for index in range(30))
        assert sum(1 for item in buckets if item.hour_start >= trend_start) == 3, "夹具自检：30 桶中恰 3 桶落在趋势窗口"
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(*buckets)
        dashboard = await service.build_dashboard()

        trend = dashboard.tokens.trend
        assert len(trend) == 24
        assert trend[0].hour_start == dashboard.tokens.trend_start == trend_start
        assert trend[-1].hour_start == datetime(2026, 12, 10, 9, tzinfo=UTC)
        assert sum(point.calls for point in trend) == 3
        assert [point.calls for point in trend[:4]] == [1, 1, 1, 0], "窗口内的 3 个桶落在首三槽"
        assert trend[0].calls == 1, "首槽恰是窗口内最早的桶（结果列表的末 24 项会以更早的桶开头）"

    async def test_trend_merges_models_and_routes_within_an_hour(self) -> None:
        """同小时双模型双路由：四个桶累加进同一个趋势点."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        hour = datetime(2026, 12, 10, 9, tzinfo=UTC)
        buckets = (
            _bucket(hour, 1, model="a", route="cloud", tokens=10),
            _bucket(hour, 2, model="a", route="local", tokens=20),
            _bucket(hour, 3, model="b", route="cloud", tokens=30),
            _bucket(hour, 4, model="b", route="local", tokens=40),
        )
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(*buckets)
        dashboard = await service.build_dashboard()

        point = dashboard.tokens.trend[-1]
        assert (point.hour_start, point.calls) == (hour, 10)
        assert point.total_tokens == 2 * (10 * 1 + 20 * 2 + 30 * 3 + 40 * 4)
        assert dashboard.tokens.month.calls == 10

    async def test_trend_pads_missing_hours_with_zero(self) -> None:
        """无数据的小时补零：24 个槽里只有当前小时有量."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        current_hour = datetime(2026, 12, 10, 9, tzinfo=UTC)
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(_bucket(current_hour, 7))
        dashboard = await service.build_dashboard()

        trend = dashboard.tokens.trend
        assert len(trend) == 24
        assert [point.calls for point in trend[:-1]] == [0] * 23 and trend[-1].calls == 7
        assert all(isinstance(point, TokenTrendPoint) for point in trend)

    async def test_exact_hour_anchor_makes_the_last_slot_a_zero_partial_bucket(self) -> None:
        """时钟恰为整点 10:00:00Z：趋势末槽是当前整点的零填充部分桶."""
        now = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
        previous_hour = datetime(2026, 12, 10, 9, tzinfo=UTC)
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(_bucket(previous_hour, 4))
        dashboard = await service.build_dashboard()

        trend = dashboard.tokens.trend
        assert trend[-1].hour_start == now and trend[-1].calls == 0
        assert (trend[-2].hour_start, trend[-2].calls) == (previous_hour, 4)

    async def test_by_model_covers_the_month_window_and_sums_to_month(self) -> None:
        """by_model 取本月窗口（按模型 × 路由类型合并小时桶），其逐列之和等于 month."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        buckets = (
            _bucket(datetime(2026, 11, 30, 23, tzinfo=UTC), 9, model="old"),
            _bucket(datetime(2026, 12, 2, 8, tzinfo=UTC), 2, model="a", route="cloud", tokens=10),
            _bucket(datetime(2026, 12, 3, 8, tzinfo=UTC), 3, model="a", route="local", tokens=20),
            _bucket(datetime(2026, 12, 9, 8, tzinfo=UTC), 4, model="b", route="cloud", tokens=30),
            _bucket(datetime(2026, 12, 9, 18, tzinfo=UTC), 1, model="b", route="cloud", tokens=30),
        )
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(*buckets)
        dashboard = await service.build_dashboard()

        by_model = dashboard.tokens.by_model
        assert [(entry.model, entry.route_type, entry.calls) for entry in by_model] == [
            ("a", "cloud", 2),
            ("a", "local", 3),
            ("b", "cloud", 5),
        ]
        assert sum(entry.calls for entry in by_model) == dashboard.tokens.month.calls == 10
        assert sum(entry.total_tokens for entry in by_model) == dashboard.tokens.month.total_tokens == 460
        assert dashboard.tokens.month.cost_cny == pytest.approx(5.0)
        assert all(isinstance(entry, ModelTokenUsage) for entry in by_model)

    async def test_today_window_is_a_subset_of_the_month_window(self) -> None:
        """今日窗口取今日零点起的桶；今日各列不大于本月对应列."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        buckets = (
            _bucket(datetime(2026, 12, 9, 23, tzinfo=UTC), 5),
            _bucket(datetime(2026, 12, 10, 1, tzinfo=UTC), 2),
            _bucket(datetime(2026, 12, 10, 9, tzinfo=UTC), 1),
        )
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(*buckets)
        dashboard = await service.build_dashboard()

        assert (dashboard.tokens.today.calls, dashboard.tokens.month.calls) == (3, 8)
        assert dashboard.tokens.today.total_tokens <= dashboard.tokens.month.total_tokens

    async def test_trend_hours_come_from_policy(self) -> None:
        """趋势槽数取策略的 token_trend_hours：3 小时 → 恰 3 槽."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        service, _ = _make_stubs(clock=lambda: now, policy=DashboardPolicy(token_trend_hours=3))
        dashboard = await service.build_dashboard()

        assert [point.hour_start for point in dashboard.tokens.trend] == [
            datetime(2026, 12, 10, 7, tzinfo=UTC),
            datetime(2026, 12, 10, 8, tzinfo=UTC),
            datetime(2026, 12, 10, 9, tzinfo=UTC),
        ]

    async def test_single_aggregation_query_serves_all_three_windows(self) -> None:
        """三个窗口由一次聚合查询派生——恰 1 次 query."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(_bucket(datetime(2026, 12, 10, 9, tzinfo=UTC), 1))
        await service.build_dashboard()

        assert stubs.token_ledger.query.await_count == 1
        assert isinstance(_tokens_query(stubs), TokenUsageQuery)

    async def test_query_starts_at_the_earlier_of_month_and_trend_starts(self) -> None:
        """查询起点取本月起点与趋势起点的较早者：月中日期取本月起点（趋势窗口只有 24 小时）."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        service, stubs = _make_stubs(clock=lambda: now)
        dashboard = await service.build_dashboard()

        query = _tokens_query(stubs)
        assert query.start == dashboard.tokens.month_start == datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
        assert dashboard.tokens.month_start < dashboard.tokens.trend_start

    async def test_window_lower_bounds_are_inclusive(self) -> None:
        """恰落在今日零点与本月起点的桶都计入对应窗口（下界闭）."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        month_start = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
        today_start = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
        buckets = (
            _bucket(today_start - _HOUR, 4),
            _bucket(today_start, 2),
            _bucket(month_start, 1),
            _bucket(month_start - _HOUR, 8),
        )
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(*buckets)
        dashboard = await service.build_dashboard()

        tokens = dashboard.tokens
        assert tokens.today.calls == 2, "恰在今日零点的桶计入今日、昨日 23 点的不计"
        assert tokens.month.calls == 7, "恰在本月起点（1 日零点）的桶计入本月、上月末的不计"

    async def test_trend_counts_buckets_from_before_the_month_start(self) -> None:
        """趋势取查询结果的全部桶（不按本月过滤）：月初首日，上月末的桶仍落在趋势槽上."""
        now = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
        last_month_hour = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(_bucket(last_month_hour, 5))
        dashboard = await service.build_dashboard()

        tokens = dashboard.tokens
        assert tokens.month.calls == 0, "上月的桶不进本月窗口"
        assert tokens.trend_start == datetime(2026, 11, 30, 6, 0, tzinfo=UTC)
        assert tokens.trend[17].hour_start == last_month_hour
        assert tokens.trend[17].calls == 5 and sum(point.calls for point in tokens.trend) == 5

    async def test_by_model_is_sorted_by_model_then_route_type(self) -> None:
        """by_model 按（模型, 路由类型）字典序——与聚合结果的返回顺序无关."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        hour = datetime(2026, 12, 10, 9, tzinfo=UTC)
        buckets = (
            _bucket(hour, 1, model="b", route="cloud"),
            _bucket(hour, 2, model="a", route="local"),
            _bucket(hour, 3, model="a", route="cloud"),
        )
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(*buckets)
        dashboard = await service.build_dashboard()

        assert [(entry.model, entry.route_type) for entry in dashboard.tokens.by_model] == [
            ("a", "cloud"),
            ("a", "local"),
            ("b", "cloud"),
        ]

    async def test_totals_keep_prompt_and_completion_columns_apart(self) -> None:
        """合计与 by_model 的 prompt / completion 两列各取各的（桶的 prompt=30、completion=20）."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        bucket = TokenUsageBucket(
            hour_start=datetime(2026, 12, 10, 9, tzinfo=UTC),
            model="m",
            route_type="cloud",
            calls=1,
            prompt_tokens=30,
            completion_tokens=20,
            total_tokens=50,
            cost_cny=0.5,
        )
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(bucket)
        dashboard = await service.build_dashboard()

        tokens = dashboard.tokens
        assert (tokens.month.prompt_tokens, tokens.month.completion_tokens) == (30, 20)
        assert (tokens.by_model[0].prompt_tokens, tokens.by_model[0].completion_tokens) == (30, 20)

    async def test_window_anchor_is_normalized_to_utc(self) -> None:
        """时间锚带非 UTC 时区（+08:00）时，日界与月初按 UTC 归一后推导."""
        anchor = datetime(2026, 12, 10, 6, 30, tzinfo=timezone(timedelta(hours=8)))  # 即 UTC 12-09 22:30
        service, _ = _make_stubs(clock=lambda: anchor)
        dashboard = await service.build_dashboard()

        assert dashboard.generated_at == anchor
        assert dashboard.tokens.today_start == datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
        assert dashboard.tokens.month_start == datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


# ===================================================================
# Task 6C：缓存段与事件段数据面
# ===================================================================


class TestCacheAndEventsData:
    """缓存四计数、异常键拆码与服务端错误码求和."""

    async def test_cache_counters_come_from_the_port(self) -> None:
        """cache 段四个字段取自缓存指标端口."""
        service, stubs = _make_stubs()
        stubs.cache_metrics.hit_rate = 0.5
        stubs.cache_metrics.cache_hits_total = 10
        stubs.cache_metrics.cache_misses_total = 10
        stubs.cache_metrics.estimated_tokens_saved = 4000
        dashboard = await service.build_dashboard()

        cache = dashboard.cache
        assert (cache.hit_rate, cache.hits, cache.misses, cache.estimated_tokens_saved) == (0.5, 10, 10, 4000)
        assert cache.available is True and cache.degraded is False

    async def test_exception_keys_are_split_into_codes(self) -> None:
        """异常键按首个冒号拆码：无码归 UNCODED；total 等于 by_code 之和."""
        service, stubs = _make_stubs()
        stubs.exception_metrics.collect_as_dict.return_value = {
            "StorageError:EXCEPTION_103": 2,
            "PermissionDeniedError:EXCEPTION_204": 5,
            "BareError": 3,
        }
        dashboard = await service.build_dashboard()

        counts = dashboard.events.exceptions
        assert counts is not None
        assert counts.by_code == {"EXCEPTION_103": 2, "EXCEPTION_204": 5, UNCODED_KEY: 3}
        assert counts.total == 10

    async def test_exception_counts_are_sorted_by_code(self) -> None:
        """by_code 按码升序——与计数源的键序无关."""
        service, stubs = _make_stubs()
        stubs.exception_metrics.collect_as_dict.return_value = {
            "ZetaError:EXCEPTION_503": 3,
            "Rogue": 4,
            "AlphaError:EXCEPTION_103": 2,
        }
        dashboard = await service.build_dashboard()

        counts = dashboard.events.exceptions
        assert counts is not None
        assert list(counts.by_code) == ["EXCEPTION_103", "EXCEPTION_503", UNCODED_KEY]

    async def test_server_errors_sum_only_injected_server_codes(self) -> None:
        """server_errors 只累加属于注入码集的码：5xx 码计入、4xx 码与 UNCODED 不计."""
        service, stubs = _make_stubs()
        stubs.exception_metrics.collect_as_dict.return_value = {
            "StorageError:EXCEPTION_103": 2,
            "AuditError:EXCEPTION_105": 1,
            "PermissionDeniedError:EXCEPTION_204": 7,
            "Rogue": 4,
        }
        dashboard = await service.build_dashboard()

        counts = dashboard.events.exceptions
        assert counts is not None and (counts.server_errors, counts.total) == (3, 14)

    async def test_same_code_from_different_exception_types_is_merged(self) -> None:
        """同一异常码被多个异常类型共用时按码累加（by_code 的键是码而非类型）."""
        service, stubs = _make_stubs()
        stubs.exception_metrics.collect_as_dict.return_value = {
            "StorageError:EXCEPTION_103": 2,
            "OtherStorageError:EXCEPTION_103": 3,
        }
        dashboard = await service.build_dashboard()

        counts = dashboard.events.exceptions
        assert counts is not None and counts.by_code == {"EXCEPTION_103": 5} and counts.server_errors == 5

    async def test_empty_exception_counters(self) -> None:
        """进程启动以来无异常记录：total 与 server_errors 为 0、by_code 为空字典."""
        service, _ = _make_stubs()
        dashboard = await service.build_dashboard()

        assert dashboard.events.exceptions == ExceptionCounts(total=0, server_errors=0, by_code={})

    async def test_dead_letters_and_outbox_counts_pass_through(self) -> None:
        """死信待处理数与发件箱各状态行数原样进入事件段."""
        service, stubs = _make_stubs()
        stubs.dead_letter_queue.count_pending.return_value = 4
        stubs.outbox_repository.count_by_status.return_value = {"pending": 127, "published": 3, "failed": 2}
        dashboard = await service.build_dashboard()

        assert dashboard.events.dead_letters_pending == 4
        assert dashboard.events.outbox is not None
        assert dashboard.events.outbox.counts_by_status == {"pending": 127, "published": 3, "failed": 2}
        assert dashboard.status is HealthStatus.DEGRADED, "死信待处理 → 降级"

    async def test_no_events_data_leaves_the_system_healthy(self) -> None:
        """无积压、无死信、无异常：系统保持 healthy."""
        service, stubs = _make_stubs()
        stubs.outbox_repository.count_by_status.return_value = {}
        stubs.outbox_repository.oldest_pending_at.return_value = None
        dashboard = await service.build_dashboard()

        assert dashboard.status is HealthStatus.HEALTHY and dashboard.events.degraded is False


# ===================================================================
# Task 6D：span 发射
# ===================================================================

_OTEL_VALUE_TYPES = (str, bool, int, float)


def _spans_named(tracer: Any, name: str) -> list[dict[str, Any]]:
    """追踪替身记录的指定名称的 span."""
    return [span for span in tracer.spans if span["name"] == name]


class TestSpanEmission:
    """根 span、探测子 span、分段子 span、无 tracer 来源的降级分支、写入失败不影响返回值."""

    async def test_one_root_span_carries_the_snapshot_metrics(self) -> None:
        """恰一个根 span health_dashboard；属性与同一快照的指标逐值相等（取值为 None 的指标不写入）."""
        service, stubs = _make_stubs()
        stubs.outbox_repository.oldest_pending_at.return_value = None  # 无待发布行 → 年龄为 None → 不写入
        dashboard = await service.build_dashboard()

        roots = _spans_named(stubs.tracing, "health_dashboard")
        assert len(roots) == 1
        assert roots[0]["attributes"] == {
            "health.status": "healthy",
            "health.build_degraded": False,
            "health.failed_components": 0,
            "agents.active": dashboard.agents.active_sessions,
            "agents.failed": dashboard.agents.failed_count,
            "retrieval.hybrid.p95_ms": 700.0,
            "retrieval.layered.p95_ms": 700.0,
            "token.today.total_tokens": 0,
            "token.month.total_tokens": 0,
            "token.month.cost_cny": 0.0,
            "cache.hit_rate": 0.75,
            "events.outbox_pending": 1,
            "events.dead_letters_pending": 0,
            "events.exception_total": 0,
        }

    async def test_root_span_attributes_follow_degraded_sections(self) -> None:
        """不可用段的属性整体不写入（空态零值不是观测量）；降级结论经 health.status 与 health.build_degraded 给出."""
        service, stubs = _make_stubs(cache_error=_DOWN)
        _break(stubs, "latency")
        _break(stubs, "agents")
        _break(stubs, "tokens")
        _break(stubs, "outbox")
        dashboard = await service.build_dashboard()

        attributes = _spans_named(stubs.tracing, "health_dashboard")[0]["attributes"]
        unavailable_section_keys = {
            "retrieval.hybrid.p95_ms",
            "retrieval.layered.p95_ms",
            "agents.active",
            "agents.failed",
            "token.today.total_tokens",
            "token.month.total_tokens",
            "token.month.cost_cny",
            "cache.hit_rate",
        }
        assert unavailable_section_keys.isdisjoint(attributes), sorted(unavailable_section_keys & set(attributes))
        assert "events.outbox_pending" not in attributes
        assert "events.outbox_oldest_pending_age_seconds" not in attributes
        assert attributes["health.build_degraded"] is True
        assert attributes["health.status"] == dashboard.status.value == "degraded"
        # 未降级的子源照常写入（死信与进程内异常计数两个子源都可用）
        assert attributes["events.dead_letters_pending"] == 0
        assert attributes["events.exception_total"] == 0

    async def test_unhealthy_components_are_counted_in_the_root_span(self) -> None:
        """health.failed_components 是不健康组件数；health.status 取 unhealthy."""
        probes = tuple(_probe(name) for name in _COMPONENT_NAMES[:4]) + (
            _probe("neo4j", error=ConnectionError("down")),
            _probe("rabbitmq", error=ConnectionError("down")),
        )
        service, stubs = _make_stubs(probes=probes)
        await service.build_dashboard()

        attributes = _spans_named(stubs.tracing, "health_dashboard")[0]["attributes"]
        assert attributes["health.failed_components"] == 2 and attributes["health.status"] == "unhealthy"

    async def test_root_span_reports_each_operation_p95_under_its_own_key(self) -> None:
        """两操作的 P95 各写各的键（互异的 P95——两键互换即红）."""
        service, stubs = _make_stubs()

        def _snapshot(operation: str) -> LatencySnapshot:
            return _latency_snapshot(operation, p95=710.0 if operation == "retrieval.hybrid" else 720.0)

        stubs.latency.snapshot.side_effect = _snapshot
        await service.build_dashboard()

        attributes = _spans_named(stubs.tracing, "health_dashboard")[0]["attributes"]
        assert attributes["retrieval.hybrid.p95_ms"] == 710.0
        assert attributes["retrieval.layered.p95_ms"] == 720.0

    async def test_root_span_month_cost_comes_from_the_month_window(self) -> None:
        """token.month.cost_cny 取本月窗口（夹具令今日 ≠ 本月——误取今日即红）."""
        now = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        service, stubs = _make_stubs(clock=lambda: now)
        stubs.token_ledger.query.return_value = _summary(
            _bucket(datetime(2026, 12, 9, 23, tzinfo=UTC), 2), _bucket(datetime(2026, 12, 10, 9, tzinfo=UTC), 1)
        )
        dashboard = await service.build_dashboard()

        assert dashboard.tokens.today.cost_cny != dashboard.tokens.month.cost_cny
        attributes = _spans_named(stubs.tracing, "health_dashboard")[0]["attributes"]
        assert attributes["token.month.cost_cny"] == dashboard.tokens.month.cost_cny == 1.5

    async def test_one_probe_span_per_component(self) -> None:
        """每个组件探测一个 health.probe 子 span：组件名、状态与耗时；空探测集不产生探测 span."""
        service, stubs = _make_stubs()
        await service.build_dashboard()

        probes = _spans_named(stubs.tracing, "health.probe")
        assert {span["attributes"]["health.component"] for span in probes} == set(_COMPONENT_NAMES)
        for span in probes:
            assert span["attributes"] == {
                "health.component_status": "healthy",
                "health.latency_ms": 1.5,
                "health.component": span["attributes"]["health.component"],
            }

        empty_service, empty_stubs = _make_stubs(probes=())
        await empty_service.build_dashboard()
        assert _spans_named(empty_stubs.tracing, "health.probe") == []

    async def test_probe_span_omits_latency_when_it_is_null(self) -> None:
        """超时条目的耗时为 null → health.latency_ms 不写入；探测异常的条目带测得耗时."""
        probes = (
            _probe("postgresql", delay=30.0),
            _probe("redis", error=ConnectionError("down")),
            *(_probe(name) for name in _COMPONENT_NAMES[2:]),
        )
        service, stubs = _make_stubs(probes=probes, policy=DashboardPolicy(probe_timeout_seconds=0.05))
        await asyncio.wait_for(service.build_dashboard(), timeout=2.0)

        by_component = {
            span["attributes"]["health.component"]: span["attributes"] for span in _spans_named(stubs.tracing, "health.probe")
        }
        assert by_component["postgresql"] == {"health.component": "postgresql", "health.component_status": "unhealthy"}
        assert by_component["redis"]["health.component_status"] == "unhealthy"
        assert isinstance(by_component["redis"]["health.latency_ms"], float)

    async def test_one_section_span_per_section(self) -> None:
        """六个数据段各一个 health.section.<段名> 子 span：可用与降级哨兵等于快照对应字段."""
        service, stubs = _make_stubs(cache_error=_DOWN)
        _break(stubs, "agents")
        dashboard = await service.build_dashboard()

        section_spans = {
            span["name"].removeprefix("health.section."): span["attributes"]
            for span in stubs.tracing.spans
            if span["name"].startswith("health.section.")
        }
        assert set(section_spans) == {"components", "agents", "latency", "tokens", "cache", "events"}
        for name, attributes in section_spans.items():
            section = _section(dashboard, name)
            expected_attributes = {
                "health.section.available": section.available,
                "health.section.degraded": section.degraded,
            }
            assert attributes == expected_attributes, name
        assert section_spans["agents"] == {"health.section.available": False, "health.section.degraded": True}
        assert section_spans["components"] == {"health.section.available": True, "health.section.degraded": False}

    async def test_no_tracer_source_matches_the_available_branch(self, caplog: pytest.LogCaptureFixture) -> None:
        """create_span 句柄为 None（无 tracer 来源）：结果与可用分支逐字段相等，且不产生 WARNING."""
        handle_service, _ = _make_stubs()
        expected = await handle_service.build_dashboard()

        with caplog.at_level(logging.WARNING, logger=_SERVICE_LOGGER):
            none_service, _ = _make_stubs(tracing=_RecordingTracer(yield_none=True))
            actual = await none_service.build_dashboard()

        assert actual == expected
        warnings = [record for record in caplog.records if record.levelno >= logging.WARNING]
        assert warnings == [], [record.getMessage() for record in warnings]

    async def test_span_write_failures_do_not_affect_the_result(self, caplog: pytest.LogCaptureFixture) -> None:
        """span 属性写入抛错：返回值与正常分支相等，并记 WARNING."""
        handle_service, _ = _make_stubs()
        expected = await handle_service.build_dashboard()

        with caplog.at_level(logging.WARNING, logger=_SERVICE_LOGGER):
            failing_service, _ = _make_stubs(tracing=_RecordingTracer(fail_writes=True))
            actual = await failing_service.build_dashboard()

        assert actual == expected
        warnings = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
        assert warnings and all("span" in message for message in warnings), warnings

    async def test_no_span_attribute_is_ever_null_or_of_a_foreign_type(self) -> None:
        """任何 span 的属性值都不是 None，类型限于 OTel 契约（str/bool/int/float）."""
        failing_redis = tuple(
            _probe(name, error=ConnectionError("down")) if name == "redis" else _probe(name) for name in _COMPONENT_NAMES[1:]
        )
        probes = (_probe("postgresql", delay=30.0),) + failing_redis
        service, stubs = _make_stubs(probes=probes, cache_error=_DOWN, policy=DashboardPolicy(probe_timeout_seconds=0.05))
        _break(stubs, "latency")
        _break(stubs, "outbox")
        await asyncio.wait_for(service.build_dashboard(), timeout=2.0)

        assert stubs.tracing.spans
        for span in stubs.tracing.spans:
            for key, value in span["attributes"].items():
                assert value is not None, f"{span['name']}.{key}"
                assert isinstance(value, _OTEL_VALUE_TYPES), f"{span['name']}.{key}={value!r}"

    async def test_span_names_and_keys_are_emitted_via_the_registry_constants(self) -> None:
        """发射用的 span 名与属性键逐字等于 5.7 键注册表的常量（单一真源——常量与发射不脱节）."""
        service, stubs = _make_stubs()
        await service.build_dashboard()

        emitted_keys = {key for span in stubs.tracing.spans for key in span["attributes"]}
        expected_keys = {
            SpanAttributeKeys.HEALTH_STATUS,
            SpanAttributeKeys.HEALTH_BUILD_DEGRADED,
            SpanAttributeKeys.HEALTH_FAILED_COMPONENTS,
            SpanAttributeKeys.AGENTS_ACTIVE,
            SpanAttributeKeys.AGENTS_FAILED,
            SpanAttributeKeys.RETRIEVAL_HYBRID_P95_MS,
            SpanAttributeKeys.RETRIEVAL_LAYERED_P95_MS,
            SpanAttributeKeys.TOKEN_TODAY_TOTAL_TOKENS,
            SpanAttributeKeys.TOKEN_MONTH_TOTAL_TOKENS,
            SpanAttributeKeys.TOKEN_MONTH_COST_CNY,
            SpanAttributeKeys.CACHE_HIT_RATE,
            SpanAttributeKeys.EVENTS_OUTBOX_PENDING,
            SpanAttributeKeys.EVENTS_OUTBOX_OLDEST_PENDING_AGE_SECONDS,
            SpanAttributeKeys.EVENTS_DEAD_LETTERS_PENDING,
            SpanAttributeKeys.EVENTS_EXCEPTION_TOTAL,
            SpanAttributeKeys.HEALTH_COMPONENT,
            SpanAttributeKeys.HEALTH_COMPONENT_STATUS,
            SpanAttributeKeys.HEALTH_LATENCY_MS,
            SpanAttributeKeys.HEALTH_SECTION_AVAILABLE,
            SpanAttributeKeys.HEALTH_SECTION_DEGRADED,
        }
        assert emitted_keys == expected_keys
        names = {span["name"] for span in stubs.tracing.spans}
        assert SpanNames.HEALTH_DASHBOARD in names and SpanNames.HEALTH_PROBE in names
