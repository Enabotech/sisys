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
时间预算（DC-26）：数据段读取受 ``DashboardPolicy.section_timeout_seconds`` 约束——挂起型故障（依赖冻结、
网络黑洞）按不可用降级（``error_code`` 为 ``UNCODED:TimeoutError``），快照在预算内返回；组件段豁免
（逐探测已有超时权威），``events`` 段按子源计（两个 PostgreSQL 子源读共享同一截止时刻，进程内的异常
计数子源不占预算——三子源各自容错）。
评估读取的并发闸按事件循环分（同一循环内在途的构建共享一个——跨请求合计不超过 ``_EVALUATION_LOAD_CONCURRENCY`` 路）。
查询面零副作用：不写业务存储、不发布事件、不代写 Gauge。

端口版本：(v1.0.0)
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
import weakref
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar, cast

from src.application.ports.agent_checkpoint import EVALUATION_SESSION_PREFIX, CheckpointWithEvaluation, EvaluationCheckpoint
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
from src.domain.exceptions import DomainError, EntityValidationError
from src.domain.ports.agent_repository import LIST_ALL_MAX_LIMIT, AgentRepository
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

#: 单个读取的返回类型（预算包裹不改变被包裹读取的类型）
_T = TypeVar("_T")

#: 事件循环单调钟的分辨率——定时器可提前至多一个分辨率触发（CPython ``base_events._run_once`` 的
#: ``end_time = now + _clock_resolution``）。模块级常量：供「预算耗尽即不发起读」的判定与单测放大共用
_CLOCK_RESOLUTION = time.get_clock_info("monotonic").resolution

#: 评估快照读取的并发上限——进程级（按事件循环分），跨请求合计不超过该值，而不是每次构建各留一份额度。
#: 取值随两侧预算双向标定（代码审查 Round 2）：
#:   ① 被保护资源的预算——Redis 连接池非阻塞、超限即抛，评估读超限会被快照存储吞成 None 分数（段仍可用）：
#:      单次构建 = 闸 + 组件探测 PING 1 + Agent 枚举 SCAN 1，须落在仓内部署模板的池上限内
#:      （``deploy/redis/.env.example`` 的 20）——16 + 2 = 18；N 路并发满载须 ``2N + 闸 ≤ 池上限``
#:      （模板池 20 下 N ≤ 2、代码缺省池 100 下 N ≤ 42；该模板当前未被任何 compose 引用——不变量锚的是
#:      仓内文档化的最保守池口径，应用的实际池上限以运行环境为准）；
#:   ② 调用方的时延预算——排队时延下界 ≈ 构建数 × 读取数 × RTT ÷ 闸（实测 make-span 高约两成）：
#:      20 路并发 × 200 Agent × RTT 5ms 时约 1.56 秒，在 2 秒段预算内（闸 8 约 3.1 秒——约 35% 请求的
#:      agents 段超时降级；RTT 超过约 6ms 时开始降级——公式保守值，实测起点在 RTT 7~8ms，形态可见、非静默）。
#: 守护：单测的字面锁、两级连接预算不变量与时延侧算术不变量（闸值上调须重标实测放大系数）
_EVALUATION_LOAD_CONCURRENCY = 16

#: 评估读取的并发闸登记表：事件循环 → 闸的弱引用。弱键 + 弱值——被争用过的 ``asyncio.Semaphore`` 强引用
#: 其事件循环，值若存强引用则已关闭的循环永不回收；构建期间由调用方的局部变量持强引用，同时在途的构建
#: 取到同一闸，无构建在途时闸随最后一个持有者回收（循环存活期间留下的死弱引用桩在下次取闸时被覆盖）
_EVALUATION_GATES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, weakref.ref[asyncio.Semaphore]]" = (
    weakref.WeakKeyDictionary()
)


def _evaluation_gate() -> asyncio.Semaphore:
    """取当前事件循环的评估读取并发闸（无则在途构建共享一个新闸）."""
    loop = asyncio.get_running_loop()
    gate: asyncio.Semaphore | None = None
    reference = _EVALUATION_GATES.get(loop)
    if reference is not None:
        gate = reference()
    if gate is None:
        gate = asyncio.Semaphore(_EVALUATION_LOAD_CONCURRENCY)
        _EVALUATION_GATES[loop] = weakref.ref(gate)
    return gate


#: 两个检索操作（延迟段对每个操作各给出一条统计）
_LATENCY_OPERATIONS: tuple[str, ...] = (LatencyOperations.HYBRID_RETRIEVAL, LatencyOperations.LAYERED_RETRIEVAL)

#: 计入「活跃会话」的 Agent 状态
_ACTIVE_AGENT_STATUSES: frozenset[AgentStatus] = frozenset({AgentStatus.RUNNING, AgentStatus.WAITING})


@dataclass(frozen=True)
class DashboardPolicy:
    """聚合策略（缺省值即规格——不读环境变量）.

    Attributes:
        probe_timeout_seconds: 单个探测的预算（秒）；超时判 ``unhealthy`` 且 ``detail="timeout"``.
        section_timeout_seconds: 数据段读取的预算（秒）；超时该段按不可用降级（``UNCODED:TimeoutError``）.
        token_trend_hours: 趋势的小时槽数（正整数——槽数与起点由它派生）.
        max_agents: Agent 条目的展示上限.
        agent_scan_limit: 枚举的安全上限（超过时不保证展示的是全局最新的）；允许域上界取端口常量
            ``LIST_ALL_MAX_LIMIT``（与仓储的 ``list_all`` 守界同源——越界在构造期即败）.
        max_agent_sessions: 并发 Agent 会话上限（正整数——活跃会话达到即降级）.
        retrieval_p95_target_ms: 检索延迟 P95 目标（毫秒）.
        outbox_stale_seconds: 最老待发布行的降级阈值（秒）.

    Note:
        达标判定的样本下限不在此配置——它与 DTO 守卫共用端口模块常量 ``MIN_SAMPLES_FOR_TARGET``（单一真源）。
    """

    probe_timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS
    section_timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS
    token_trend_hours: int = 24
    max_agents: int = 200
    agent_scan_limit: int = LIST_ALL_MAX_LIMIT
    max_agent_sessions: int = 10
    retrieval_p95_target_ms: float = 800.0
    outbox_stale_seconds: float = 300.0

    def __post_init__(self) -> None:
        """构造守卫（242）：计数字段为正整数（bool 排除）；预算与阈值为正的有限数、P95 目标为非负有限数.

        在装配期即败——非法取值若被接受，会到首次请求才静默产出「六组件全 timeout」「趋势为空」或恒降级。
        ``agent_scan_limit`` 另守上界：它是 ``list_all`` 入参允许域的上界，越界若被接受，每次构建都会在
        ``list_all`` 抛 242、``agents`` 段恒降级。
        """
        for name in ("token_trend_hours", "max_agents", "agent_scan_limit", "max_agent_sessions"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise EntityValidationError(
                    message=f"{name} 必须为正整数（bool 排除）: {value!r}",
                    context={"entity": "DashboardPolicy", "field": name},
                )
        if self.agent_scan_limit > LIST_ALL_MAX_LIMIT:
            raise EntityValidationError(
                message=f"agent_scan_limit 不得超过枚举上界 {LIST_ALL_MAX_LIMIT}: {self.agent_scan_limit!r}",
                context={"entity": "DashboardPolicy", "field": "agent_scan_limit", "max": str(LIST_ALL_MAX_LIMIT)},
            )
        for name in ("probe_timeout_seconds", "section_timeout_seconds", "outbox_stale_seconds"):
            value = getattr(self, name)
            # 先判实数类型再判有限：math.isfinite 对字符串 / None / 复数泄漏裸 TypeError，
            # Decimal 虽通过 isfinite 却在 asyncio.wait_for 的实数算术处才炸——都与「违例抛 242、装配期即败」不符
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise EntityValidationError(
                    message=f"{name} 必须为正的有限数: {value!r}",
                    context={"entity": "DashboardPolicy", "field": name},
                )
        target = self.retrieval_p95_target_ms
        if isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target) or target < 0:
            raise EntityValidationError(
                message=f"retrieval_p95_target_ms 必须为非负的有限数: {target!r}",
                context={"entity": "DashboardPolicy", "field": "retrieval_p95_target_ms"},
            )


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

    实例无状态（SINGLETON 并发共享安全）：每次构建的时间锚与 span 在调用内产生；评估读取的并发闸是
    模块级、按事件循环分的共享状态（``_EVALUATION_GATES``），不随构建新建。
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
                # 组件段与 events 段自带各自的超时权威（逐探测超时 / 子源级预算）——不套段预算
                self._traced_section("components", self._build_components, self._failed_components, bounded=False),
                self._traced_section("agents", self._build_agents, self._degraded_agents),
                self._traced_section("latency", self._build_latency, self._degraded_latency),
                self._traced_section(
                    "tokens", lambda: self._build_tokens(now), lambda error: self._degraded_tokens(now, error)
                ),
                self._traced_section("cache", self._build_cache, self._degraded_cache),
                self._traced_section("events", lambda: self._build_events(now), self._degraded_events, bounded=False),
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
        *,
        bounded: bool = True,
    ) -> _SectionT:
        """构建一个数据段并包裹其分段子 span；段级异常（含段预算超时）转为降级段（只捕获 Exception）.

        Args:
            name: 段名（分段子 span 名的后缀）.
            build: 段构建协程.
            fallback: 段失败时的降级载荷工厂.
            bounded: 是否套段预算——自带超时权威的段（组件段、events 段）取 False.
        """
        budget = self._policy.section_timeout_seconds if bounded else None
        with self._tracing.create_span(f"{SpanNames.HEALTH_SECTION_PREFIX}{name}") as span:
            try:
                section = await self._within_budget(build(), budget)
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

    @staticmethod
    async def _within_budget(read: Awaitable[_T], timeout: float | None) -> _T:
        """在预算内等待一个读取；``None`` 即不设预算（直接等待）."""
        if timeout is None:
            return await read
        return await asyncio.wait_for(read, timeout)

    @staticmethod
    def _remaining_budget(deadline: float, now: float) -> float:
        """共享截止时刻的剩余预算：余量不超过一个时钟分辨率取 0（读不发起），否则取满余量.

        事件循环的定时器可提前至多一个时钟分辨率触发——若把余量减去一个分辨率再交给 ``wait_for``，落在
        (0, RES) 的正超时仍会抢在读任务首步之前触发，粗时钟平台（Windows 约 15.6ms）上「先启动再取消」的
        窗口反而由 (RES, RES+δ) 扩成 (RES, 2×RES)；按阈值钳 0 则「不发起读」的判据恰是「余量不超过一个
        分辨率」，大于阈值时读至少跑满「余量 − 一个分辨率」。
        """
        remaining = deadline - now
        return remaining if remaining > _CLOCK_RESOLUTION else 0.0

    @staticmethod
    async def _before(deadline: float, read: Awaitable[_T]) -> _T:
        """在共享截止时刻之前完成一个读取（余量不超过一个时钟分辨率即读不发起、直接超时）.

        ``timeout <= 0`` 分支不启动内层协程（协程以已关闭态结束）并抛 ``TimeoutError``——超时由 asyncio
        发出，口径与预算内超时同为 ``UNCODED:TimeoutError``。取值规则见 ``_remaining_budget``。
        """
        now = asyncio.get_running_loop().time()
        return await asyncio.wait_for(read, HealthDashboardService._remaining_budget(deadline, now))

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

    def _failed_components(self, error: BaseException) -> ComponentsSection:
        """组件段的兜底载荷：探测管线自身失败时每个探测各给一条 unhealthy 条目（取不到数据不得报绿）.

        段哨兵恒定（探测失败已转化为条目结果）；关键组件在列即令系统状态为 ``unhealthy``——宁红勿绿。
        """
        detail = type(error).__name__
        return ComponentsSection(
            items=tuple(
                ComponentProbeResult(
                    name=probe.component.name,
                    critical=probe.component.critical,
                    status=HealthStatus.UNHEALTHY,
                    latency_ms=None,
                    detail=detail,
                )
                for probe in self._probes
            )
        )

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
            self._warn_probe_failure(component.name, result.detail or "unhealthy")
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
        # 平局以 agent_id 决胜——更新时刻相同的 Agent 不随枚举（SCAN）顺序漂移出截断边界
        ordered = sorted(agents, key=lambda agent: (agent.updated_at, str(agent.agent_id)), reverse=True)[
            : self._policy.max_agents
        ]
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

    def _agent_health(self, agent: Agent, latest: EvaluationCheckpoint | None) -> AgentHealth:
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

    async def _load_latest_evaluations(self, agents: Sequence[Agent]) -> list[EvaluationCheckpoint | None]:
        """有界并发读取各 Agent 的最近一次评估记录（单 Agent 失败或快照损坏按无评估处理）.

        并发闸按事件循环分（进程级）——同循环内并发构建的评估读取合计不超过 ``_EVALUATION_LOAD_CONCURRENCY`` 路；
        局部变量在读取期间持有闸的强引用，同时在途的构建因此取到同一闸。
        """
        gate = _evaluation_gate()
        results: list[Any] = await asyncio.gather(
            *(self._load_latest_evaluation(agent, gate) for agent in agents), return_exceptions=True
        )
        _raise_if_base_exception(results)
        # gather 的返回注解是 list[Any]：扫描后列表里只有成功值与按无评估处理的 None
        return cast(list[EvaluationCheckpoint | None], results)

    async def _load_latest_evaluation(self, agent: Agent, gate: asyncio.Semaphore) -> EvaluationCheckpoint | None:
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
        if snapshot.p95_ms is not None and snapshot.sample_count >= MIN_SAMPLES_FOR_TARGET:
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
        """三个子源顺序读取、各自容错：单子源失败只置空对应字段，三个全失败才不可用.

        两个 PostgreSQL 子源读共享同一截止时刻（``section_timeout_seconds``）——预算耗尽后其后的读立即超时
        且不发起；异常计数是进程内同步读，不占预算（PG 挂起时错误计数仍在）。
        """
        deadline = asyncio.get_running_loop().time() + self._policy.section_timeout_seconds
        outbox, outbox_error = await self._read_outbox(now, deadline)
        dead_letters, dead_error = await self._read_dead_letters(deadline)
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

    async def _read_outbox(self, now: datetime, deadline: float) -> tuple[OutboxBacklog | None, Exception | None]:
        """发件箱子源：两读依次执行（第一个读失败即短路）；年龄以快照时间锚派生并钳位."""
        try:
            counts = await self._before(deadline, self._outbox_repository.count_by_status())
            oldest = await self._before(deadline, self._outbox_repository.oldest_pending_at())
            age = None if oldest is None else max(0.0, (now - oldest).total_seconds())
        except Exception as error:
            logger.warning("仪表盘子源降级: source=outbox error=%s", _error_code(error))
            return None, error
        return OutboxBacklog(counts_by_status=dict(counts), oldest_pending_age_seconds=age), None

    async def _read_dead_letters(self, deadline: float) -> tuple[int | None, Exception | None]:
        """死信子源：待处理条数."""
        try:
            return await self._before(deadline, self._dead_letter_queue.count_pending()), None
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
        """根 span 属性：与同一快照的响应体同源（取值为 None 的指标与不可用段的空态零值都不写入）.

        降级段的空态载荷是响应面「键恒在」的形态，不是观测量——``available=False`` 的段其属性整体不写
        （追踪后端不该在账本断链时读到「成本 0」），降级结论由 ``health.build_degraded`` 与 ``health.status`` 给出。
        """
        keys = SpanAttributeKeys
        agents_available = dashboard.agents.available
        latency_available = dashboard.latency.available
        tokens_available = dashboard.tokens.available
        cache_available = dashboard.cache.available
        p95_by_operation = {item.operation: item.p95_ms for item in dashboard.latency.items} if latency_available else {}
        outbox = dashboard.events.outbox
        exceptions = dashboard.events.exceptions
        candidates: dict[str, Any] = {
            keys.HEALTH_STATUS: dashboard.status.value,
            keys.HEALTH_BUILD_DEGRADED: dashboard.build_degraded,
            keys.HEALTH_FAILED_COMPONENTS: sum(
                1 for item in dashboard.components.items if item.status is not HealthStatus.HEALTHY
            ),
            keys.AGENTS_ACTIVE: dashboard.agents.active_sessions if agents_available else None,
            keys.AGENTS_FAILED: dashboard.agents.failed_count if agents_available else None,
            keys.RETRIEVAL_HYBRID_P95_MS: p95_by_operation.get(LatencyOperations.HYBRID_RETRIEVAL),
            keys.RETRIEVAL_LAYERED_P95_MS: p95_by_operation.get(LatencyOperations.LAYERED_RETRIEVAL),
            keys.TOKEN_TODAY_TOTAL_TOKENS: dashboard.tokens.today.total_tokens if tokens_available else None,
            keys.TOKEN_MONTH_TOTAL_TOKENS: dashboard.tokens.month.total_tokens if tokens_available else None,
            keys.TOKEN_MONTH_COST_CNY: dashboard.tokens.month.cost_cny if tokens_available else None,
            keys.CACHE_HIT_RATE: dashboard.cache.hit_rate if cache_available else None,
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
