"""健康度仪表盘聚合服务（Story 7-4）——六段编排 + derive_system_health 状态推导.

读侧聚合（R2 应用层具体端口组合注入各基础端口）：
    - components 段：六探测并发，每个施加 ``asyncio.wait_for`` 超时权威；探测失败已转化为条目结果；
    - agents 段：``AgentRepository.list_all`` 枚举 → 计数（截断前）→ 按更新时间降序截断 → 评估分数走只读通道
      （``snapshot_repository.load`` + ``CheckpointWithEvaluation.from_snapshot``）有界并发读取；
    - latency 段：两个检索操作的窗口分位数快照 + 达标标志；
    - tokens 段：账本一次聚合查询派生今日 / 本月 / 趋势三个窗口（UTC 日界）；
    - cache 段：语义缓存端口的四个计数；
    - events 段：发件箱积压、死信待处理数与异常计数三个子源顺序读取、各自容错。

段级容错：单源异常只令该段降级（``available=False`` 并带异常码），快照不抛；``asyncio.CancelledError`` 原样上抛。
查询面零副作用：不写业务存储、不发布事件、不代写 Gauge。

端口版本：(v1.0.0)
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from src.application.ports.agent_checkpoint import EVALUATION_SESSION_PREFIX, CheckpointWithEvaluation
from src.application.ports.agent_tracing import AgentTracingPort, SpanAttributeKeys, SpanAttributeValue, SpanNames
from src.application.ports.cache_metrics_port import CacheMetricsPort
from src.application.ports.exception_metrics_port import ExceptionMetricsPort
from src.application.ports.health_dashboard import (
    MIN_SAMPLES_FOR_TARGET,
    UNCODED_KEY,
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
from src.domain.entities.agent import Agent, AgentStatus
from src.domain.exceptions import DomainError
from src.domain.ports.agent_repository import AgentRepository
from src.domain.ports.component_probe import DEFAULT_PROBE_TIMEOUT_SECONDS, ComponentProbePort
from src.domain.ports.dead_letter_queue import DeadLetterQueue
from src.domain.ports.latency_metrics import LatencyMetricsPort, LatencyOperations
from src.domain.ports.outbox import OutboxRepository
from src.domain.ports.snapshot_repository_protocol import SnapshotRepositoryProtocol
from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort, TokenUsageQuery
from src.domain.value_objects.component_health import ComponentProbeResult, ComponentSpec
from src.domain.value_objects.health_status import HealthStatus
from src.domain.value_objects.token_usage import TokenUsageBucket, TokenUsageTotals

logger = logging.getLogger(__name__)

#: 六个数据段（分段子 span 读取每个段的「可用 / 降级」哨兵）
_SectionT = TypeVar(
    "_SectionT", ComponentsSection, AgentsSection, LatencySection, TokenUsageSection, CacheSection, EventsSection
)

#: 评估快照读取的并发上限（低于 Redis 池上限——无界并发在键多时会立即抛 Too many connections）
_EVALUATION_LOAD_CONCURRENCY = 8

#: 两个检索操作（延迟段对每个操作各给出一条统计）
_LATENCY_OPERATIONS: tuple[str, ...] = (LatencyOperations.HYBRID_RETRIEVAL, LatencyOperations.LAYERED_RETRIEVAL)

#: 计入「活跃会话」的 Agent 状态
_ACTIVE_AGENT_STATUSES: frozenset[AgentStatus] = frozenset({AgentStatus.RUNNING, AgentStatus.WAITING})


@dataclass(frozen=True)
class DashboardPolicy:
    """聚合策略（缺省值即规格——不读环境变量）.

    Attributes:
        probe_timeout_seconds: 单个探测的预算（秒）；超时判 ``unhealthy`` 且 ``detail="timeout"``.
        token_trend_hours: 趋势的小时槽数（正整数——槽数与起点由它派生）.
        max_agents: Agent 条目的展示上限.
        agent_scan_limit: 枚举的安全上限（超过时不保证展示的是全局最新的）.
        max_agent_sessions: 并发 Agent 会话上限（正整数——活跃会话达到即降级）.
        retrieval_p95_target_ms: 检索延迟 P95 目标（毫秒）.
        min_samples_for_target: 达标判定的样本下限（与 DTO 守卫同源）.
        outbox_stale_seconds: 最老待发布行的降级阈值（秒）.
    """

    probe_timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS
    token_trend_hours: int = 24
    max_agents: int = 200
    agent_scan_limit: int = 1000
    max_agent_sessions: int = 10
    retrieval_p95_target_ms: float = 800.0
    min_samples_for_target: int = MIN_SAMPLES_FOR_TARGET
    outbox_stale_seconds: float = 300.0


def derive_system_health(
    *,
    components: ComponentsSection,
    agents: AgentsSection,
    latency: LatencySection,
    events: EventsSection,
    build_degraded: bool,
    outbox_stale_seconds: float,
) -> HealthStatus:
    """系统健康状态推导（单条短路链——unhealthy 规则最先）.

    规则表（命中即返回）：
      1. 任一关键组件不健康 → ``unhealthy``；
      2. 采集降级（任一段 ``degraded``）→ ``degraded``（「拿不到数据不得报绿」）；
      3. 仅非关键组件不健康 → ``degraded``；
      4. 存在 ``failed`` 的 Agent，或活跃会话数达到上限 → ``degraded``；
      5. 任一检索操作 ``within_target is False`` → ``degraded``（样本不足时不参与推导）；
      6. 待处理死信数大于 0，或最老待发布年龄超过阈值 → ``degraded``；
      7. 其余 → ``healthy``。

    不可用的段跳过对应的数据型规则——降级结论由 ``build_degraded`` 兜底给出。

    Args:
        components: 基础设施组件段.
        agents: Agent 健康度段.
        latency: 检索延迟段.
        events: 事件段.
        build_degraded: 六段 ``degraded`` 的逻辑或（采集完整性哨兵）.
        outbox_stale_seconds: 最老待发布行的降级阈值（秒）.

    Returns:
        系统健康结论.
    """
    if components.available and any(item.critical and item.status is HealthStatus.UNHEALTHY for item in components.items):
        return HealthStatus.UNHEALTHY
    if build_degraded:
        return HealthStatus.DEGRADED
    if components.available and any(item.status is HealthStatus.UNHEALTHY for item in components.items):
        return HealthStatus.DEGRADED
    if agents.available and (agents.failed_count > 0 or agents.active_sessions >= agents.max_sessions):
        return HealthStatus.DEGRADED
    if latency.available and any(item.within_target is False for item in latency.items):
        return HealthStatus.DEGRADED
    if events.available:
        if events.dead_letters_pending is not None and events.dead_letters_pending > 0:
            return HealthStatus.DEGRADED
        outbox = events.outbox
        if outbox is not None:
            age = outbox.oldest_pending_age_seconds
            if age is not None and age > outbox_stale_seconds:
                return HealthStatus.DEGRADED
    return HealthStatus.HEALTHY


def _error_code(error: BaseException) -> str:
    """异常码口径：领域异常写其码，其余写 UNCODED:<异常类名>（原始消息与堆栈不进响应）."""
    if isinstance(error, DomainError):
        return error.code
    return f"{UNCODED_KEY}:{type(error).__name__}"


def _raise_if_base_exception(results: Sequence[Any]) -> None:
    """扫描 gather(return_exceptions=True) 的结果：子任务的取消等 BaseException 被当作失败结果收进列表——立即上抛."""
    for result in results:
        if isinstance(result, BaseException):
            raise result


def _token_windows(now: datetime, trend_hours: int) -> tuple[datetime, datetime, datetime]:
    """由单一时间锚推导三个窗口起点（UTC 日历边界）.

    Args:
        now: 快照的时间锚.
        trend_hours: 趋势的小时槽数.

    Returns:
        (今日起点, 本月起点, 趋势起点)——趋势起点是末槽（当前小时）减去槽数减一小时.
    """
    anchor = now.astimezone(UTC)
    today_start = anchor.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today_start.replace(day=1)
    current_hour = anchor.replace(minute=0, second=0, microsecond=0)
    trend_start = current_hour - timedelta(hours=trend_hours - 1)
    return today_start, month_start, trend_start


def _sum_columns(buckets: Sequence[TokenUsageBucket]) -> tuple[int, int, int, int, float]:
    """对小时桶逐列求和（调用、提示、补全、合计、成本——成本用 fsum 抑制浮点累加误差）."""
    return (
        sum(item.calls for item in buckets),
        sum(item.prompt_tokens for item in buckets),
        sum(item.completion_tokens for item in buckets),
        sum(item.total_tokens for item in buckets),
        math.fsum(item.cost_cny for item in buckets),
    )


def _totals(buckets: Sequence[TokenUsageBucket]) -> TokenUsageTotals:
    """小时桶的合计."""
    calls, prompt, completion, total, cost = _sum_columns(buckets)
    return TokenUsageTotals(calls=calls, prompt_tokens=prompt, completion_tokens=completion, total_tokens=total, cost_cny=cost)


def _merge_by_model(buckets: Sequence[TokenUsageBucket]) -> tuple[ModelTokenUsage, ...]:
    """按模型 × 路由类型合并小时桶（模型与路由类型的字典序）."""
    groups: dict[tuple[str, str], list[TokenUsageBucket]] = {}
    for item in buckets:
        groups.setdefault((item.model, item.route_type), []).append(item)
    merged: list[ModelTokenUsage] = []
    for (model, route_type), group in sorted(groups.items()):
        calls, prompt, completion, total, cost = _sum_columns(group)
        merged.append(
            ModelTokenUsage(
                model=model,
                route_type=route_type,
                calls=calls,
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=total,
                cost_cny=cost,
            )
        )
    return tuple(merged)


def _hour_trend(buckets: Sequence[TokenUsageBucket], *, trend_start: datetime, hours: int) -> tuple[TokenTrendPoint, ...]:
    """趋势小时槽：同小时的不同模型与路由类型先累加合并，再按槽补零.

    只取落在槽上的桶（窗口外的桶不会被槽命中——调用方无须预先过滤）。

    Args:
        buckets: 查询结果的小时桶.
        trend_start: 首槽起点.
        hours: 槽数.

    Returns:
        恰 ``hours`` 个按小时升序的趋势点.
    """
    merged: dict[datetime, list[int]] = {}
    for item in buckets:
        accumulated = merged.setdefault(item.hour_start, [0, 0])
        accumulated[0] += item.calls
        accumulated[1] += item.total_tokens
    empty = (0, 0)
    return tuple(
        TokenTrendPoint(
            hour_start=slot,
            calls=merged.get(slot, empty)[0],
            total_tokens=merged.get(slot, empty)[1],
        )
        for slot in (trend_start + timedelta(hours=index) for index in range(hours))
    )


class HealthDashboardService(HealthDashboardPort):
    """健康度仪表盘聚合服务（六段编排——段级容错、状态推导、span 发射；查询面零副作用）.

    服务无实例态（SINGLETON 并发共享安全）：每次构建的时间锚、评估读取并发闸与 span 都在调用内产生。
    """

    def __init__(
        self,
        *,
        probes: tuple[ComponentProbePort, ...],
        latency: LatencyMetricsPort,
        token_ledger: TokenUsageLedgerPort,
        agent_repository: AgentRepository,
        snapshot_repository: SnapshotRepositoryProtocol,
        cache_metrics: CacheMetricsPort,
        outbox_repository: OutboxRepository,
        dead_letter_queue: DeadLetterQueue,
        exception_metrics: ExceptionMetricsPort,
        server_error_codes: frozenset[str],
        tracing: AgentTracingPort,
        policy: DashboardPolicy | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """各基础端口 keyword-only 注入.

        Args:
            probes: 组件探测集（顺序即组件段条目顺序）.
            latency: 检索延迟的窗口度量.
            token_ledger: 逐次调用明细账本.
            agent_repository: Agent 状态仓储（枚举）.
            snapshot_repository: 评估快照的只读通道.
            cache_metrics: 语义缓存计数.
            outbox_repository: 事件发件箱（积压读面）.
            dead_letter_queue: 死信队列（待处理数读面）.
            exception_metrics: 异常累计计数.
            server_error_codes: 映射到服务端错误的领域异常码集合（由组合根自统一异常处理器派生）.
            tracing: span 通道.
            policy: 聚合策略（缺省取 ``DashboardPolicy()``）.
            clock: 时间锚（缺省取当前 UTC 时刻）.
        """
        self._probes = tuple(probes)
        self._latency = latency
        self._token_ledger = token_ledger
        self._agent_repository = agent_repository
        self._snapshot_repository = snapshot_repository
        self._cache_metrics = cache_metrics
        self._outbox_repository = outbox_repository
        self._dead_letter_queue = dead_letter_queue
        self._exception_metrics = exception_metrics
        self._server_error_codes = server_error_codes
        self._tracing = tracing
        self._policy = policy if policy is not None else DashboardPolicy()
        self._clock = clock if clock is not None else (lambda: datetime.now(UTC))

    async def build_dashboard(self) -> HealthDashboard:
        """构建一次六段聚合快照（数据源失败只降级对应段；asyncio.CancelledError 原样上抛）.

        Returns:
            六段齐全的快照（降级段取空态载荷）.
        """
        now = self._clock()
        with self._tracing.create_span(SpanNames.HEALTH_DASHBOARD) as root_span:
            sections = await self._build_sections(now)
            dashboard = self._assemble(now, sections)
            self._write_span_attributes(root_span, self._root_attributes(dashboard))
        return dashboard

    # ========== 六段编排 ==========

    async def _build_sections(
        self, now: datetime
    ) -> tuple[ComponentsSection, AgentsSection, LatencySection, TokenUsageSection, CacheSection, EventsSection]:
        """六段并发构建（段级异常在各段内转为降级段；取消等 BaseException 上抛）."""
        # list(...)：六参数重载返回定长元组，统一以序列处理（下标取段）
        outcomes: list[Any] = list(
            await asyncio.gather(
                self._traced_section("components", self._build_components, self._empty_components),
                self._traced_section("agents", self._build_agents, self._degraded_agents),
                self._traced_section("latency", self._build_latency, self._degraded_latency),
                self._traced_section(
                    "tokens", lambda: self._build_tokens(now), lambda error: self._degraded_tokens(now, error)
                ),
                self._traced_section("cache", self._build_cache, self._degraded_cache),
                self._traced_section("events", lambda: self._build_events(now), self._degraded_events),
                return_exceptions=True,
            )
        )
        _raise_if_base_exception(outcomes)
        return outcomes[0], outcomes[1], outcomes[2], outcomes[3], outcomes[4], outcomes[5]

    async def _traced_section(
        self,
        name: str,
        build: Callable[[], Awaitable[_SectionT]],
        fallback: Callable[[BaseException], _SectionT],
    ) -> _SectionT:
        """构建一个数据段并包裹其分段子 span；段级异常转为降级段（只捕获 Exception）."""
        with self._tracing.create_span(f"{SpanNames.HEALTH_SECTION_PREFIX}{name}") as span:
            try:
                section = await build()
            except Exception as error:
                logger.warning("仪表盘数据段降级: section=%s error=%s", name, _error_code(error))
                section = fallback(error)
            self._write_span_attributes(
                span,
                {
                    SpanAttributeKeys.HEALTH_SECTION_AVAILABLE: section.available,
                    SpanAttributeKeys.HEALTH_SECTION_DEGRADED: section.degraded,
                },
            )
        return section

    def _assemble(
        self,
        now: datetime,
        sections: tuple[ComponentsSection, AgentsSection, LatencySection, TokenUsageSection, CacheSection, EventsSection],
    ) -> HealthDashboard:
        """组装快照：采集完整性哨兵取六段降级的逻辑或，系统状态交状态推导."""
        components, agents, latency, tokens, cache, events = sections
        build_degraded = any(section.degraded for section in sections)
        status = derive_system_health(
            components=components,
            agents=agents,
            latency=latency,
            events=events,
            build_degraded=build_degraded,
            outbox_stale_seconds=self._policy.outbox_stale_seconds,
        )
        return HealthDashboard(
            generated_at=now,
            status=status,
            build_degraded=build_degraded,
            components=components,
            agents=agents,
            latency=latency,
            tokens=tokens,
            cache=cache,
            events=events,
        )

    # ========== components 段 ==========

    def _empty_components(self, error: BaseException) -> ComponentsSection:
        """组件段的兜底载荷（哨兵恒定：探测失败已转化为条目结果，段本身不降级）."""
        return ComponentsSection(items=())

    async def _build_components(self) -> ComponentsSection:
        """六探测并发执行（每个施加超时权威）；探测失败已转化为条目结果——该段不降级."""
        # 单个探测已把超时与一切异常映射为结果条目——结果里除取消等 BaseException 外只会是探测结果
        outcomes: list[Any] = await asyncio.gather(*(self._probe_one(probe) for probe in self._probes), return_exceptions=True)
        _raise_if_base_exception(outcomes)
        return ComponentsSection(items=tuple(outcomes), available=True, degraded=False, error_code=None)

    async def _probe_one(self, probe: ComponentProbePort) -> ComponentProbeResult:
        """执行一次探测并包裹其子 span（结果或失败类别都写入属性）."""
        with self._tracing.create_span(SpanNames.HEALTH_PROBE) as span:
            result = await self._run_probe(probe)
            self._write_span_attributes(
                span,
                {
                    SpanAttributeKeys.HEALTH_COMPONENT: result.name,
                    SpanAttributeKeys.HEALTH_COMPONENT_STATUS: result.status.value,
                    SpanAttributeKeys.HEALTH_LATENCY_MS: result.latency_ms,
                },
            )
        return result

    async def _run_probe(self, probe: ComponentProbePort) -> ComponentProbeResult:
        """施加超时权威并把三类失败形态映射为 unhealthy 条目（超时、探测异常、适配器给出的失败结果）."""
        component = probe.component
        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(probe.probe(), timeout=self._policy.probe_timeout_seconds)
        except asyncio.TimeoutError:
            self._warn_probe_failure(component.name, "timeout")
            return self._unhealthy(component, None, "timeout")
        except Exception as error:
            detail = type(error).__name__
            self._warn_probe_failure(component.name, detail)
            return self._unhealthy(component, max(0.0, (time.perf_counter() - started) * 1000), detail)
        if result.status is HealthStatus.UNHEALTHY:
            self._warn_probe_failure(component.name, result.detail or type(result.status).__name__)
        return result

    def _unhealthy(self, component: ComponentSpec, latency_ms: float | None, detail: str) -> ComponentProbeResult:
        """构造 unhealthy 条目（detail 只写失败类别名）."""
        return ComponentProbeResult(
            name=component.name,
            critical=component.critical,
            status=HealthStatus.UNHEALTHY,
            latency_ms=latency_ms,
            detail=detail,
        )

    @staticmethod
    def _warn_probe_failure(name: str, detail: str) -> None:
        """探测失败留痕：只记组件名与失败类别名（不记主机、端口、凭据与异常消息）."""
        logger.warning("组件探测失败: component=%s detail=%s", name, detail)

    # ========== agents 段 ==========

    async def _build_agents(self) -> AgentsSection:
        """枚举 Agent → 计数（截断前）→ 按更新时间降序截断 → 评估分数（只读通道、有界并发）."""
        agents = await self._agent_repository.list_all(limit=self._policy.agent_scan_limit)
        active_sessions = sum(1 for agent in agents if agent.status in _ACTIVE_AGENT_STATUSES)
        failed_count = sum(1 for agent in agents if agent.status is AgentStatus.FAILED)
        ordered = sorted(agents, key=lambda agent: agent.updated_at, reverse=True)[: self._policy.max_agents]
        latest_records = await self._load_latest_evaluations(ordered)
        items = tuple(self._agent_health(agent, record) for agent, record in zip(ordered, latest_records, strict=True))
        return AgentsSection(
            items=items,
            active_sessions=active_sessions,
            failed_count=failed_count,
            max_sessions=self._policy.max_agent_sessions,
            available=True,
            degraded=False,
            error_code=None,
        )

    def _agent_health(self, agent: Agent, latest: Any) -> AgentHealth:
        """实体 → 条目（failed 判 unhealthy；四个评估分数取最近一次评估）."""
        return AgentHealth(
            agent_id=str(agent.agent_id),
            name=agent.name,
            role=agent.role.value,
            status=agent.status.value,
            health=HealthStatus.UNHEALTHY if agent.status is AgentStatus.FAILED else HealthStatus.HEALTHY,
            failure_reason=agent.failure_reason or "",
            updated_at=agent.updated_at,
            overall_score=latest.overall_score if latest is not None else None,
            hallucination_score=latest.hallucination_score if latest is not None else None,
            context_relevance=latest.context_relevance if latest is not None else None,
            confidence_accuracy=latest.confidence_accuracy if latest is not None else None,
        )

    async def _load_latest_evaluations(self, agents: Sequence[Agent]) -> list[Any]:
        """有界并发读取各 Agent 的最近一次评估记录（单 Agent 失败或快照损坏按无评估处理）."""
        gate = asyncio.Semaphore(_EVALUATION_LOAD_CONCURRENCY)
        results: list[Any] = await asyncio.gather(
            *(self._load_latest_evaluation(agent, gate) for agent in agents), return_exceptions=True
        )
        _raise_if_base_exception(results)
        return [None if isinstance(result, BaseException) else result for result in results]

    async def _load_latest_evaluation(self, agent: Agent, gate: asyncio.Semaphore) -> Any:
        """读取一个 Agent 的最近一次评估（只读通道：load + from_snapshot，不调用恢复式接口）."""
        try:
            async with gate:
                snapshot = await self._snapshot_repository.load(f"{EVALUATION_SESSION_PREFIX}{agent.agent_id}")
            if snapshot is None:
                return None
            history = CheckpointWithEvaluation.from_snapshot(snapshot).evaluation_history
            return history[-1] if history else None
        except Exception as error:
            logger.warning("Agent 评估读取降级: agent_id=%s error=%s", agent.agent_id, _error_code(error))
            return None

    def _degraded_agents(self, error: BaseException) -> AgentsSection:
        """agents 段的降级载荷（键恒在、数据取空态）."""
        return AgentsSection(
            items=(),
            active_sessions=0,
            failed_count=0,
            max_sessions=self._policy.max_agent_sessions,
            available=False,
            degraded=True,
            error_code=_error_code(error),
        )

    # ========== latency 段 ==========

    async def _build_latency(self) -> LatencySection:
        """两个检索操作各一条窗口分位数统计."""
        return LatencySection(
            items=tuple(self._latency_stat(operation) for operation in _LATENCY_OPERATIONS),
            available=True,
            degraded=False,
            error_code=None,
        )

    def _latency_stat(self, operation: str) -> LatencyStat:
        """窗口快照 → 统计条目（达标判定：有分位数且样本数达到下限——等于目标算达标）."""
        snapshot = self._latency.snapshot(operation)
        target = self._policy.retrieval_p95_target_ms
        within_target: bool | None = None
        if snapshot.p95_ms is not None and snapshot.sample_count >= self._policy.min_samples_for_target:
            within_target = snapshot.p95_ms <= target
        return LatencyStat(
            operation=operation,
            sample_count=snapshot.sample_count,
            p50_ms=snapshot.p50_ms,
            p95_ms=snapshot.p95_ms,
            p99_ms=snapshot.p99_ms,
            max_ms=snapshot.max_ms,
            window_seconds=snapshot.window_seconds,
            target_p95_ms=target,
            within_target=within_target,
        )

    def _degraded_latency(self, error: BaseException) -> LatencySection:
        """latency 段的降级载荷."""
        return LatencySection(items=(), available=False, degraded=True, error_code=_error_code(error))

    # ========== tokens 段 ==========

    async def _build_tokens(self, now: datetime) -> TokenUsageSection:
        """一次聚合查询派生今日 / 本月 / 趋势三个窗口."""
        today_start, month_start, trend_start = _token_windows(now, self._policy.token_trend_hours)
        summary = await self._token_ledger.query(TokenUsageQuery(start=min(month_start, trend_start), end=now))
        buckets = summary.buckets
        # 月初第一天查询窗口含上月经细：month/today/by_model 一律由桶过滤后重算，不直取合计
        month_buckets = [item for item in buckets if item.hour_start >= month_start]
        today_buckets = [item for item in month_buckets if item.hour_start >= today_start]
        return TokenUsageSection(
            today=_totals(today_buckets),
            month=_totals(month_buckets),
            trend=_hour_trend(buckets, trend_start=trend_start, hours=self._policy.token_trend_hours),
            by_model=_merge_by_model(month_buckets),
            today_start=today_start,
            month_start=month_start,
            trend_start=trend_start,
            available=True,
            degraded=False,
            error_code=None,
        )

    def _degraded_tokens(self, now: datetime, error: BaseException) -> TokenUsageSection:
        """tokens 段的降级载荷（零合计、零填充的趋势槽、窗口起点照常给出）."""
        today_start, month_start, trend_start = _token_windows(now, self._policy.token_trend_hours)
        return TokenUsageSection(
            today=_totals(()),
            month=_totals(()),
            trend=_hour_trend((), trend_start=trend_start, hours=self._policy.token_trend_hours),
            by_model=(),
            today_start=today_start,
            month_start=month_start,
            trend_start=trend_start,
            available=False,
            degraded=True,
            error_code=_error_code(error),
        )

    # ========== cache 段 ==========

    async def _build_cache(self) -> CacheSection:
        """语义缓存的四个计数（本进程状态）."""
        metrics = self._cache_metrics
        return CacheSection(
            hit_rate=metrics.hit_rate,
            hits=metrics.cache_hits_total,
            misses=metrics.cache_misses_total,
            estimated_tokens_saved=metrics.estimated_tokens_saved,
            available=True,
            degraded=False,
            error_code=None,
        )

    def _degraded_cache(self, error: BaseException) -> CacheSection:
        """cache 段的降级载荷."""
        return CacheSection(
            hit_rate=0.0,
            hits=0,
            misses=0,
            estimated_tokens_saved=0,
            available=False,
            degraded=True,
            error_code=_error_code(error),
        )

    # ========== events 段 ==========

    async def _build_events(self, now: datetime) -> EventsSection:
        """三个子源顺序读取、各自容错：单子源失败只置空对应字段，三个全失败才不可用."""
        outbox, outbox_error = await self._read_outbox(now)
        dead_letters, dead_error = await self._read_dead_letters()
        exceptions, exceptions_error = self._read_exceptions()
        first_error = outbox_error or dead_error or exceptions_error
        available = not (outbox is None and dead_letters is None and exceptions is None)
        return EventsSection(
            outbox=outbox,
            dead_letters_pending=dead_letters,
            exceptions=exceptions,
            available=available,
            degraded=first_error is not None,
            error_code=_error_code(first_error) if first_error is not None else None,
        )

    async def _read_outbox(self, now: datetime) -> tuple[OutboxBacklog | None, Exception | None]:
        """发件箱子源：两读依次执行（第一个读失败即短路）；年龄以快照时间锚派生并钳位."""
        try:
            counts = await self._outbox_repository.count_by_status()
            oldest = await self._outbox_repository.oldest_pending_at()
            age = None if oldest is None else max(0.0, (now - oldest).total_seconds())
        except Exception as error:
            logger.warning("仪表盘子源降级: source=outbox error=%s", _error_code(error))
            return None, error
        return OutboxBacklog(counts_by_status=dict(counts), oldest_pending_age_seconds=age), None

    async def _read_dead_letters(self) -> tuple[int | None, Exception | None]:
        """死信子源：待处理条数."""
        try:
            return await self._dead_letter_queue.count_pending(), None
        except Exception as error:
            logger.warning("仪表盘子源降级: source=dead_letters error=%s", _error_code(error))
            return None, error

    def _read_exceptions(self) -> tuple[ExceptionCounts | None, Exception | None]:
        """异常计数子源：键按首个冒号拆码（无码归 UNCODED），服务端错误数按注入的码集求和."""
        try:
            counters = self._exception_metrics.collect_as_dict()
        except Exception as error:
            logger.warning("仪表盘子源降级: source=exceptions error=%s", _error_code(error))
            return None, error
        by_code: dict[str, int] = {}
        for key, count in counters.items():
            code = key.split(":", 1)[1] if ":" in key else UNCODED_KEY
            by_code[code] = by_code.get(code, 0) + count
        ordered = dict(sorted(by_code.items()))
        return (
            ExceptionCounts(
                total=sum(ordered.values()),
                server_errors=sum(count for code, count in ordered.items() if code in self._server_error_codes),
                by_code=ordered,
            ),
            None,
        )

    def _degraded_events(self, error: BaseException) -> EventsSection:
        """events 段整体构建失败时的降级载荷（三个子源字段皆空）."""
        return EventsSection(
            outbox=None,
            dead_letters_pending=None,
            exceptions=None,
            available=False,
            degraded=True,
            error_code=_error_code(error),
        )

    # ========== span 发射 ==========

    def _root_attributes(self, dashboard: HealthDashboard) -> dict[str, SpanAttributeValue]:
        """根 span 属性：与同一快照的响应体同源（取值为 None 的指标不写入）."""
        keys = SpanAttributeKeys
        p95_by_operation = {item.operation: item.p95_ms for item in dashboard.latency.items}
        outbox = dashboard.events.outbox
        exceptions = dashboard.events.exceptions
        candidates: dict[str, Any] = {
            keys.HEALTH_STATUS: dashboard.status.value,
            keys.HEALTH_BUILD_DEGRADED: dashboard.build_degraded,
            keys.HEALTH_FAILED_COMPONENTS: sum(
                1 for item in dashboard.components.items if item.status is not HealthStatus.HEALTHY
            ),
            keys.AGENTS_ACTIVE: dashboard.agents.active_sessions,
            keys.AGENTS_FAILED: dashboard.agents.failed_count,
            keys.RETRIEVAL_HYBRID_P95_MS: p95_by_operation.get(LatencyOperations.HYBRID_RETRIEVAL),
            keys.RETRIEVAL_LAYERED_P95_MS: p95_by_operation.get(LatencyOperations.LAYERED_RETRIEVAL),
            keys.TOKEN_TODAY_TOTAL_TOKENS: dashboard.tokens.today.total_tokens,
            keys.TOKEN_MONTH_TOTAL_TOKENS: dashboard.tokens.month.total_tokens,
            keys.TOKEN_MONTH_COST_CNY: dashboard.tokens.month.cost_cny,
            keys.CACHE_HIT_RATE: dashboard.cache.hit_rate,
            keys.EVENTS_OUTBOX_PENDING: None if outbox is None else outbox.counts_by_status.get("pending", 0),
            keys.EVENTS_OUTBOX_OLDEST_PENDING_AGE_SECONDS: (None if outbox is None else outbox.oldest_pending_age_seconds),
            keys.EVENTS_DEAD_LETTERS_PENDING: dashboard.events.dead_letters_pending,
            keys.EVENTS_EXCEPTION_TOTAL: None if exceptions is None else exceptions.total,
        }
        return {key: value for key, value in candidates.items() if value is not None}

    def _write_span_attributes(self, span: Any, attributes: Mapping[str, SpanAttributeValue | None]) -> None:
        """写入 span 属性：无 tracer 来源（句柄为 None）时静默跳过；取值为 None 的属性不写入；写入失败只记一条警告."""
        if span is None:
            return
        try:
            for key, value in attributes.items():
                if value is not None:
                    span.set_attribute(key, value)
        except Exception as error:
            logger.warning("仪表盘 span 属性写入失败: error=%s", type(error).__name__)


__all__ = ["DashboardPolicy", "HealthDashboardService", "derive_system_health"]
