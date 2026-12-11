"""健康度仪表盘端口契约（Story 7-4）——读侧 DTO 族 + HealthDashboardPort.

读侧聚合 DTO（归应用层——6-8 高管视图同层同风格）：六个数据段 + 顶层快照。
    - components：六个基础设施组件的探测结果（探测失败已转化为条目结果——该段哨兵恒为可用且未降级）；
    - agents：Agent 健康度条目与两个计数；
    - latency：两个检索操作的窗口分位数与达标标志；
    - tokens：今日 / 本月 / 趋势三个窗口的用量与成本（一次 SQL 聚合派生）；
    - cache：语义缓存的命中与节省计数；
    - events：发件箱积压、死信待处理数与异常计数三个子源（可各自为空）。

公共不变量（违例抛 ``EntityValidationError``，EXCEPTION_242）：``available=False`` 必带 ``degraded=True``；
降级段必须带 ``error_code``、未降级段不得带；``status == healthy`` 的快照六段皆未降级且 ``build_degraded`` 为 False。

时间纪律（显式区别于 6-8 的 ``str``）：时间戳字段一律是 UTC 带时区 ``datetime``，由响应层统一序列化为
以 ``Z`` 结尾的 ISO 8601 字符串（``isoformat()`` 会产出 ``+00:00``）。

端口版本：(v1.0.0)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, NoReturn, Protocol, runtime_checkable

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.component_health import ComponentProbeResult
from src.domain.value_objects.health_status import HealthStatus
from src.domain.value_objects.token_usage import TokenUsageTotals

#: 达标判定的样本下限——nearest-rank 的 P95 在样本数不足该值时恒等于最大值，一次慢检索不足以判定超标。
#: 常量住本模块：DTO 的守卫与聚合服务的策略（``DashboardPolicy.min_samples_for_target``）同源引用。
MIN_SAMPLES_FOR_TARGET: int = 20

#: 无异常码的异常在 ``ExceptionCounts.by_code`` 中的归并键（段级 ``error_code`` 用同口径的 ``UNCODED:<类名>``）。
UNCODED_KEY: str = "UNCODED"


def _reject(message: str, **context: Any) -> NoReturn:
    """抛构造守卫违例（242）."""
    raise EntityValidationError(message=message, context=context)


def _require_aware(section: str, field: str, value: datetime) -> None:
    """时间戳必须带时区."""
    if value.tzinfo is None or value.utcoffset() is None:
        _reject(f"{section}.{field} 必须为带时区的 datetime", dto=section, field=field, value=str(value))


def _require_non_negative(section: str, **counts: int) -> None:
    """计数必须非负."""
    negative = {name: value for name, value in counts.items() if isinstance(value, bool) or not value >= 0}
    if negative:
        _reject(f"{section} 计数不得为负", dto=section, **negative)


def _require_section_sentinels(section: str, available: bool, degraded: bool, error_code: str | None) -> None:
    """段哨兵不变量：不可用必降级；降级必带异常码、未降级不得带."""
    if not available and not degraded:
        _reject(f"{section} 不可用的数据段必须降级", dto=section, available=available, degraded=degraded)
    if degraded and error_code is None:
        _reject(f"{section} 降级的数据段必须带异常码", dto=section, degraded=degraded)
    if not degraded and error_code is not None:
        _reject(f"{section} 未降级的数据段不得带异常码", dto=section, error_code=error_code)


@dataclass(frozen=True)
class AgentHealth:
    """Agent 健康度条目.

    Attributes:
        agent_id: Agent 标识（字符串化的 UUID）.
        name: Agent 名称.
        role: 角色枚举值.
        status: 执行状态枚举值（小写）.
        health: 健康结论（``failed`` 为 ``unhealthy``，其余为 ``healthy``）.
        failure_reason: 失败原因（无失败原因为空串）.
        updated_at: 最后更新时间（UTC 带时区）.
        overall_score: 最近一次评估的综合分（无评估记录为 None）.
        hallucination_score: 最近一次评估的幻觉分.
        context_relevance: 最近一次评估的上下文相关性.
        confidence_accuracy: 最近一次评估的置信度准确性.
    """

    agent_id: str
    name: str
    role: str
    status: str
    health: HealthStatus
    failure_reason: str
    updated_at: datetime
    overall_score: float | None
    hallucination_score: float | None
    context_relevance: float | None
    confidence_accuracy: float | None

    def __post_init__(self) -> None:
        """构造守卫：标识非空白、更新时间带时区."""
        if not self.agent_id or not self.agent_id.strip():
            _reject("AgentHealth.agent_id 不得为空白", dto="AgentHealth", agent_id=str(self.agent_id))
        _require_aware("AgentHealth", "updated_at", self.updated_at)


@dataclass(frozen=True)
class AgentsSection:
    """Agent 健康度段（条目已按更新时间降序截断；两个计数对截断前的全部枚举结果求和）.

    Attributes:
        items: 至多 ``max_agents`` 个条目.
        active_sessions: 状态为 running 或 waiting 的 Agent 数.
        failed_count: 状态为 failed 的 Agent 数.
        max_sessions: 并发会话上限（正整数）.
        available: 数据源是否可用.
        degraded: 数据源是否降级.
        error_code: 降级时的异常码.
    """

    items: tuple[AgentHealth, ...]
    active_sessions: int
    failed_count: int
    max_sessions: int
    available: bool = False
    degraded: bool = False
    error_code: str | None = None

    def __post_init__(self) -> None:
        """构造守卫：计数非负、上限为正整数、条目归一化为元组、段哨兵."""
        object.__setattr__(self, "items", tuple(self.items))
        _require_non_negative("AgentsSection", active_sessions=self.active_sessions, failed_count=self.failed_count)
        if isinstance(self.max_sessions, bool) or not isinstance(self.max_sessions, int) or self.max_sessions <= 0:
            _reject("AgentsSection.max_sessions 必须为正整数", dto="AgentsSection", max_sessions=str(self.max_sessions))
        _require_section_sentinels("AgentsSection", self.available, self.degraded, self.error_code)


@dataclass(frozen=True)
class ComponentsSection:
    """基础设施组件段（探测失败已转化为条目结果——哨兵恒为可用且未降级）.

    Attributes:
        items: 探测结果条目，长度随注入的探测集.
        available: 恒为 True.
        degraded: 恒为 False.
        error_code: 恒为 None.
    """

    items: tuple[ComponentProbeResult, ...]
    available: bool = True
    degraded: bool = False
    error_code: str | None = None

    def __post_init__(self) -> None:
        """构造守卫：条目归一化为元组、哨兵恒定."""
        object.__setattr__(self, "items", tuple(self.items))
        if not self.available or self.degraded or self.error_code is not None:
            _reject(
                "ComponentsSection 哨兵恒为可用且未降级（探测失败已转化为条目结果）",
                dto="ComponentsSection",
                available=self.available,
                degraded=self.degraded,
            )


@dataclass(frozen=True)
class LatencyStat:
    """单个检索操作的窗口分位数与达标标志.

    Attributes:
        operation: 操作名（``LatencyOperations`` 常量）.
        sample_count: 窗口内样本数.
        p50_ms: 中位数（毫秒；零样本为 None）.
        p95_ms: 95 分位（毫秒；零样本为 None）.
        p99_ms: 99 分位（毫秒；零样本为 None）.
        max_ms: 最大值（毫秒；零样本为 None）.
        window_seconds: 窗口长度（秒）.
        target_p95_ms: P95 目标（毫秒）.
        within_target: ``p95_ms <= target_p95_ms``；``p95_ms`` 为 None 或样本数不足
            ``MIN_SAMPLES_FOR_TARGET`` 时为 None（不参与降级推导）.
    """

    operation: str
    sample_count: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None
    window_seconds: int
    target_p95_ms: float
    within_target: bool | None

    def __post_init__(self) -> None:
        """构造守卫：样本数非负、窗口为正、目标非负、达标标志与样本条件的双向一致."""
        _require_non_negative("LatencyStat", sample_count=self.sample_count)
        if not self.window_seconds > 0:
            _reject("LatencyStat.window_seconds 必须为正", dto="LatencyStat", window_seconds=str(self.window_seconds))
        if isinstance(self.target_p95_ms, bool) or not self.target_p95_ms >= 0:
            _reject("LatencyStat.target_p95_ms 不得为负", dto="LatencyStat", target_p95_ms=str(self.target_p95_ms))
        insufficient = self.p95_ms is None or self.sample_count < MIN_SAMPLES_FOR_TARGET
        if insufficient and self.within_target is not None:
            _reject(
                "LatencyStat.within_target 在无分位数或样本不足时必须为 None",
                dto="LatencyStat",
                operation=self.operation,
                sample_count=self.sample_count,
                min_samples=MIN_SAMPLES_FOR_TARGET,
            )
        if not insufficient and self.within_target is None:
            _reject(
                "LatencyStat.within_target 在有分位数且样本充足时必须给出结论",
                dto="LatencyStat",
                operation=self.operation,
                sample_count=self.sample_count,
            )


@dataclass(frozen=True)
class LatencySection:
    """检索延迟段（两个检索操作各一条）.

    Attributes:
        items: 每个检索操作一条分位数统计；降级时为空元组.
        available: 数据源是否可用.
        degraded: 数据源是否降级.
        error_code: 降级时的异常码.
    """

    items: tuple[LatencyStat, ...]
    available: bool = False
    degraded: bool = False
    error_code: str | None = None

    def __post_init__(self) -> None:
        """构造守卫：条目归一化为元组、段哨兵."""
        object.__setattr__(self, "items", tuple(self.items))
        _require_section_sentinels("LatencySection", self.available, self.degraded, self.error_code)


@dataclass(frozen=True)
class TokenTrendPoint:
    """趋势小时桶（同小时内不同模型与路由类型的用量累加为一点）.

    Attributes:
        hour_start: 小时起点（UTC 带时区）.
        calls: 该小时的调用次数.
        total_tokens: 该小时的令牌总数.
    """

    hour_start: datetime
    calls: int
    total_tokens: int

    def __post_init__(self) -> None:
        """构造守卫：计数非负、小时起点带时区."""
        _require_non_negative("TokenTrendPoint", calls=self.calls, total_tokens=self.total_tokens)
        _require_aware("TokenTrendPoint", "hour_start", self.hour_start)


@dataclass(frozen=True)
class ModelTokenUsage:
    """按模型与路由类型拆分的用量（本月窗口）.

    Attributes:
        model: 生效模型名.
        route_type: 路由类型（local/cloud）.
        calls: 调用次数.
        prompt_tokens: 提示令牌数.
        completion_tokens: 补全令牌数.
        total_tokens: 令牌总数.
        cost_cny: 成本（元）.
    """

    model: str
    route_type: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_cny: float

    def __post_init__(self) -> None:
        """构造守卫：计数与成本非负."""
        _require_non_negative(
            "ModelTokenUsage",
            calls=self.calls,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            total_tokens=self.total_tokens,
        )
        if isinstance(self.cost_cny, bool) or not self.cost_cny >= 0:
            _reject("ModelTokenUsage.cost_cny 不得为负", dto="ModelTokenUsage", cost_cny=str(self.cost_cny))


@dataclass(frozen=True)
class TokenUsageSection:
    """Token 消耗与成本段（今日 / 本月 / 趋势三个窗口由一次聚合查询派生）.

    Attributes:
        today: 今日窗口合计（UTC 日界）.
        month: 本月窗口合计（UTC 月初）.
        trend: 最近 ``token_trend_hours`` 个小时桶（无数据的小时补零）.
        by_model: 本月窗口按模型与路由类型拆分.
        today_start: 今日窗口起点（UTC 带时区）.
        month_start: 本月窗口起点（UTC 带时区）.
        trend_start: 趋势窗口起点（UTC 带时区）.
        available: 数据源是否可用.
        degraded: 数据源是否降级.
        error_code: 降级时的异常码.
    """

    today: TokenUsageTotals
    month: TokenUsageTotals
    trend: tuple[TokenTrendPoint, ...]
    by_model: tuple[ModelTokenUsage, ...]
    today_start: datetime
    month_start: datetime
    trend_start: datetime
    available: bool = False
    degraded: bool = False
    error_code: str | None = None

    def __post_init__(self) -> None:
        """构造守卫：条目归一化为元组、三个窗口起点带时区、段哨兵."""
        object.__setattr__(self, "trend", tuple(self.trend))
        object.__setattr__(self, "by_model", tuple(self.by_model))
        for field in ("today_start", "month_start", "trend_start"):
            _require_aware("TokenUsageSection", field, getattr(self, field))
        _require_section_sentinels("TokenUsageSection", self.available, self.degraded, self.error_code)


@dataclass(frozen=True)
class CacheSection:
    """语义缓存段（处理该请求的进程的本地计数）.

    Attributes:
        hit_rate: 命中率，闭区间 [0, 1].
        hits: 命中次数.
        misses: 未命中次数.
        estimated_tokens_saved: 预估节省的令牌数.
        available: 数据源是否可用.
        degraded: 数据源是否降级.
        error_code: 降级时的异常码.
    """

    hit_rate: float
    hits: int
    misses: int
    estimated_tokens_saved: int
    available: bool = False
    degraded: bool = False
    error_code: str | None = None

    def __post_init__(self) -> None:
        """构造守卫：命中率闭区间、计数非负、段哨兵."""
        if isinstance(self.hit_rate, bool) or not 0.0 <= self.hit_rate <= 1.0:
            _reject("CacheSection.hit_rate 必须在 [0, 1] 内", dto="CacheSection", hit_rate=str(self.hit_rate))
        _require_non_negative(
            "CacheSection", hits=self.hits, misses=self.misses, estimated_tokens_saved=self.estimated_tokens_saved
        )
        _require_section_sentinels("CacheSection", self.available, self.degraded, self.error_code)


@dataclass(frozen=True)
class OutboxBacklog:
    """发件箱积压子源.

    Attributes:
        counts_by_status: 各状态的行数（只含实际出现的状态键——取值用 ``.get(key, 0)``）.
        oldest_pending_age_seconds: 最老待发布行的年龄（秒）；无待发布行为 None.
    """

    counts_by_status: dict[str, int]
    oldest_pending_age_seconds: float | None

    def __post_init__(self) -> None:
        """构造守卫：计数与年龄非负、计数字典拷贝为独立副本."""
        object.__setattr__(self, "counts_by_status", dict(self.counts_by_status))
        _require_non_negative("OutboxBacklog", **self.counts_by_status)
        if self.oldest_pending_age_seconds is not None and not self.oldest_pending_age_seconds >= 0:
            _reject(
                "OutboxBacklog.oldest_pending_age_seconds 不得为负",
                dto="OutboxBacklog",
                oldest_pending_age_seconds=str(self.oldest_pending_age_seconds),
            )


@dataclass(frozen=True)
class ExceptionCounts:
    """异常计数子源（进程启动以来的累计值——重启归零，无时间窗口）.

    Attributes:
        total: 等于 ``by_code`` 之和.
        server_errors: 属于服务端错误码集合的码之和（集合由聚合服务持有，DTO 不持有码集）.
        by_code: 按领域异常码聚合的计数；无码异常归 ``UNCODED``.
    """

    total: int
    server_errors: int
    by_code: dict[str, int]

    def __post_init__(self) -> None:
        """构造守卫：计数非负、合计恒等式、服务端错误数不超过合计、字典拷贝为独立副本."""
        object.__setattr__(self, "by_code", dict(self.by_code))
        _require_non_negative("ExceptionCounts", total=self.total, server_errors=self.server_errors, **self.by_code)
        if self.total != sum(self.by_code.values()):
            _reject(
                "ExceptionCounts.total 必须等于 by_code 之和",
                dto="ExceptionCounts",
                total=self.total,
                by_code_sum=str(sum(self.by_code.values())),
            )
        if self.server_errors > self.total:
            _reject(
                "ExceptionCounts.server_errors 不得超过 total",
                dto="ExceptionCounts",
                server_errors=self.server_errors,
                total=self.total,
            )


@dataclass(frozen=True)
class EventsSection:
    """事件段（发件箱积压、死信待处理数与异常计数三个子源——任一失败只把对应字段置空）.

    Attributes:
        outbox: 发件箱积压；该子源失败为 None.
        dead_letters_pending: 待处理死信数；该子源失败为 None.
        exceptions: 异常计数；该子源失败为 None.
        available: 三个子源是否至少有一个可用.
        degraded: 任一子源失败即 True.
        error_code: 第一个失败子源的异常码.
    """

    outbox: OutboxBacklog | None
    dead_letters_pending: int | None
    exceptions: ExceptionCounts | None
    available: bool = False
    degraded: bool = False
    error_code: str | None = None

    def __post_init__(self) -> None:
        """构造守卫：死信计数非负、段哨兵."""
        if self.dead_letters_pending is not None:
            _require_non_negative("EventsSection", dead_letters_pending=self.dead_letters_pending)
        _require_section_sentinels("EventsSection", self.available, self.degraded, self.error_code)


@dataclass(frozen=True)
class HealthDashboard:
    """健康度仪表盘快照（六段聚合 + 系统状态 + 采集完整性哨兵）.

    ``status`` 是被观测系统的健康结论；``build_degraded`` 是本次快照采集完整性的标志
    （六段 ``degraded`` 的逻辑或）——组件不健康而 ``build_degraded`` 为 False 是合法组合。

    Attributes:
        generated_at: 快照生成时刻（UTC 带时区；全快照的唯一时间锚）.
        status: 系统健康结论.
        build_degraded: 六段中是否有降级段.
        components: 基础设施组件段.
        agents: Agent 健康度段.
        latency: 检索延迟段.
        tokens: Token 消耗与成本段.
        cache: 语义缓存段.
        events: 事件段.
    """

    generated_at: datetime
    status: HealthStatus
    build_degraded: bool
    components: ComponentsSection
    agents: AgentsSection
    latency: LatencySection
    tokens: TokenUsageSection
    cache: CacheSection
    events: EventsSection

    def __post_init__(self) -> None:
        """构造守卫：生成时刻带时区；healthy 结论不得与降级段或采集降级并存."""
        _require_aware("HealthDashboard", "generated_at", self.generated_at)
        if self.status is not HealthStatus.HEALTHY:
            return
        sections: tuple[tuple[str, Any], ...] = (
            ("agents", self.agents),
            ("latency", self.latency),
            ("tokens", self.tokens),
            ("cache", self.cache),
            ("events", self.events),
        )
        degraded = [name for name, section in sections if section.degraded] + (
            ["components"] if self.components.degraded else []
        )
        if degraded or self.build_degraded:
            _reject(
                "healthy 快照不得带降级段或采集降级标志",
                dto="HealthDashboard",
                degraded_sections=degraded,
                build_degraded=self.build_degraded,
            )


@runtime_checkable
class HealthDashboardPort(Protocol):
    """健康度仪表盘聚合端口（读侧聚合——R2 应用层具体端口组合注入各基础端口）.

    消费方：GetHealthDashboardUseCase（REST 与 CLI 的统一入口）。
    端口版本：(v1.0.0)
    """

    async def build_dashboard(self) -> HealthDashboard:
        """构建一次六段聚合快照.

        永不因数据源失败抛出——失败段降级为 available=False 并带异常码；查询面零副作用。
        asyncio.CancelledError 原样上抛。

        Returns:
            六段齐全的快照（降级段取空态载荷——哨兵键是唯一判读依据）.
        """
        ...


__all__ = [
    "MIN_SAMPLES_FOR_TARGET",
    "UNCODED_KEY",
    "AgentHealth",
    "AgentsSection",
    "CacheSection",
    "ComponentsSection",
    "EventsSection",
    "ExceptionCounts",
    "HealthDashboard",
    "HealthDashboardPort",
    "LatencySection",
    "LatencyStat",
    "ModelTokenUsage",
    "OutboxBacklog",
    "TokenTrendPoint",
    "TokenUsageSection",
]
