"""接口层健康度仪表盘路由模块（Story 7-4）

GET /api/v1/system/dashboard：把聚合用例返回的读侧 DTO 转为响应模型并施加 admin 门（R4——
响应格式化与访问门，不含策略与算法）。

- 响应模型族 15 个与 DTO 逐字段同名（snake_case）；全部时间字段声明为 ``datetime``——由 Pydantic 2
  统一序列化为以 ``Z`` 结尾的 ISO 8601 字符串；``None`` 序列化为 ``null``。
- 访问门两层：网关规则 ``system-dashboard``（required_role=admin）与路由函数体内的 ``_require_admin``
  （纵深防御——7-3 对账检测器只识别「模块级下划线辅助 + 函数体内按名直接调用」这一种写法）。
- ``latency``、``cache`` 与 ``events.exceptions`` 是处理该请求的进程的本地状态（字段 description 标注「本进程」）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from src.application.use_cases.get_health_dashboard import GetHealthDashboardUseCase
from src.domain.exceptions import PermissionDeniedError
from src.domain.value_objects.health_status import HealthStatus
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme


class _DtoResponse(BaseModel):
    """响应模型公共配置（从 DTO 属性读取——嵌套 frozen dataclass 一次性校验）."""

    model_config = ConfigDict(from_attributes=True)


class ComponentProbeResultResponse(_DtoResponse):
    """单个基础设施组件的探测结果."""

    name: str = Field(description="组件名（postgresql / redis / qdrant / minio / neo4j / rabbitmq）")
    critical: bool = Field(description="是否关键组件（不健康时系统状态为 unhealthy）")
    status: HealthStatus = Field(description="组件健康状态（组件条目运行时只取 healthy / unhealthy）")
    latency_ms: float | None = Field(description="探测耗时（毫秒）——探测完成时非负，超时取消时为 null")
    detail: str | None = Field(
        description="失败类别名（timeout / 异常类名 / check_failed / http_<状态码>）；健康时为 null——不含主机、端口与凭据"
    )


class ComponentsSectionResponse(_DtoResponse):
    """基础设施组件健康段（探测失败已转化为条目结果——哨兵恒为 available=true、degraded=false）."""

    items: list[ComponentProbeResultResponse] = Field(description="组件探测结果（全量装配下恒含六个条目，顺序固定）")
    available: bool = Field(description="段可用哨兵（本段恒为 true）")
    degraded: bool = Field(description="段降级哨兵（本段恒为 false）")
    error_code: str | None = Field(description="段降级时的异常码（本段恒为 null——探测失败已转化为条目结果，该段不降级）")


class AgentHealthResponse(_DtoResponse):
    """单个 Agent 的健康条目."""

    agent_id: str = Field(description="Agent 实例标识（UUID）")
    name: str = Field(description="Agent 名称")
    role: str = Field(description="Agent 角色（ceo / cfo / cmo / cto / coo / cho / aud / sys）")
    status: str = Field(description="Agent 生命周期状态（idle / running / waiting / completed / failed）")
    health: HealthStatus = Field(description="Agent 健康状态——failed 为 unhealthy，其余为 healthy")
    failure_reason: str = Field(description="失败原因（无失败原因为空串）")
    updated_at: datetime = Field(description="Agent 状态最近更新时刻（UTC，ISO 8601）")
    overall_score: float | None = Field(
        description="最近一次评估的综合分数（无评估记录、或该 Agent 的评估快照读取失败 / 损坏时为 null）"
    )
    hallucination_score: float | None = Field(
        description="最近一次评估的幻觉分数（无评估记录、或该 Agent 的评估快照读取失败 / 损坏时为 null）"
    )
    context_relevance: float | None = Field(
        description="最近一次评估的上下文相关性（无评估记录、或该 Agent 的评估快照读取失败 / 损坏时为 null）"
    )
    confidence_accuracy: float | None = Field(
        description="最近一次评估的置信度校准（无评估记录、或该 Agent 的评估快照读取失败 / 损坏时为 null）"
    )


class AgentsSectionResponse(_DtoResponse):
    """Agent 健康度段."""

    items: list[AgentHealthResponse] = Field(description="Agent 健康条目（按 updated_at 降序，至多 200 个）")
    active_sessions: int = Field(
        description="活跃会话数——状态为 running 或 waiting 的 Agent 数（对枚举到的全部 Agent 求和，截断之前）"
    )
    failed_count: int = Field(description="状态为 failed 的 Agent 数（对枚举到的全部 Agent 求和，截断之前）")
    max_sessions: int = Field(description="并发 Agent 会话上限（MVP 为 10）")
    available: bool = Field(description="段可用哨兵")
    degraded: bool = Field(description="段降级哨兵")
    error_code: str | None = Field(
        description="段降级时的异常码（领域异常写其码，其余写 UNCODED:<异常类名>——如数据段读取超时；未降级为 null）"
    )


class LatencyStatResponse(_DtoResponse):
    """单个检索操作的延迟统计（本进程滑动窗口内的 nearest-rank 分位数）."""

    operation: str = Field(description="操作名（retrieval.hybrid / retrieval.layered）")
    sample_count: int = Field(description="窗口内样本数（本进程）")
    p50_ms: float | None = Field(description="P50 延迟（毫秒，本进程）——无样本时为 null")
    p95_ms: float | None = Field(description="P95 延迟（毫秒，本进程）——无样本时为 null")
    p99_ms: float | None = Field(description="P99 延迟（毫秒，本进程）——无样本时为 null")
    max_ms: float | None = Field(description="最大延迟（毫秒，本进程）——无样本时为 null")
    window_seconds: int = Field(description="滑动窗口长度（秒，本进程）")
    target_p95_ms: float = Field(description="检索延迟 P95 目标（毫秒，MVP 为 800）")
    within_target: bool | None = Field(
        description="P95 是否达标（本进程；p95_ms <= target_p95_ms 为 true）——无样本或样本数不足 20 时为 null"
    )


class LatencySectionResponse(_DtoResponse):
    """检索延迟段（进程内滑动窗口——本进程状态）."""

    items: list[LatencyStatResponse] = Field(description="各检索操作的延迟统计（retrieval.hybrid 与 retrieval.layered 各一项）")
    available: bool = Field(description="段可用哨兵")
    degraded: bool = Field(description="段降级哨兵")
    error_code: str | None = Field(
        description="段降级时的异常码（领域异常写其码，其余写 UNCODED:<异常类名>——如数据段读取超时；未降级为 null）"
    )


class TokenUsageTotalsResponse(_DtoResponse):
    """一个窗口内的 Token 用量与成本合计."""

    calls: int = Field(description="LLM 调用次数")
    prompt_tokens: int = Field(description="提示 Token 合计")
    completion_tokens: int = Field(description="补全 Token 合计")
    total_tokens: int = Field(description="Token 合计（prompt_tokens + completion_tokens）")
    cost_cny: float = Field(description="成本合计（人民币元，按调用时单价计算）")


class TokenTrendPointResponse(_DtoResponse):
    """趋势的一个小时桶."""

    hour_start: datetime = Field(description="小时桶起点（UTC）")
    calls: int = Field(description="该小时内的 LLM 调用次数")
    total_tokens: int = Field(description="该小时内的 Token 合计")


class ModelTokenUsageResponse(_DtoResponse):
    """本月窗口内按模型与路由类型拆分的用量."""

    model: str = Field(description="生效模型名（请求侧配置名——与价目表键同口径）")
    route_type: str = Field(description="路由类型")
    calls: int = Field(description="LLM 调用次数")
    prompt_tokens: int = Field(description="提示 Token 合计")
    completion_tokens: int = Field(description="补全 Token 合计")
    total_tokens: int = Field(description="Token 合计")
    cost_cny: float = Field(description="成本合计（人民币元）")


class TokenUsageSectionResponse(_DtoResponse):
    """Token 消耗与成本段（逐次调用明细账本经 SQL 聚合派生；日界与小时截断按 UTC）."""

    today: TokenUsageTotalsResponse = Field(description="今日窗口合计（段不可用时为空态零值占位、不是观测量）")
    month: TokenUsageTotalsResponse = Field(description="本月窗口合计（段不可用时为空态零值占位、不是观测量）")
    trend: list[TokenTrendPointResponse] = Field(
        description="最近 24 个小时桶的 Token 消耗趋势（按小时升序，无数据的小时补 0；段不可用时为 24 个零桶占位、不是观测量）"
    )
    by_model: list[ModelTokenUsageResponse] = Field(description="本月窗口按模型与路由类型拆分的用量（段降级时为空数组）")
    today_start: datetime = Field(description="今日窗口起点（UTC 日界）")
    month_start: datetime = Field(description="本月窗口起点（UTC 日界）")
    trend_start: datetime = Field(description="趋势窗口起点（最近 24 个小时桶的首桶起点，UTC）")
    available: bool = Field(description="段可用哨兵（为 false 时本段数值均为空态零值占位、不是观测量）")
    degraded: bool = Field(description="段降级哨兵")
    error_code: str | None = Field(
        description="段降级时的异常码（领域异常写其码，其余写 UNCODED:<异常类名>——如数据段读取超时；未降级为 null）"
    )


class CacheSectionResponse(_DtoResponse):
    """语义缓存段（本进程状态）."""

    hit_rate: float = Field(description="缓存命中率（0.0~1.0，本进程；段不可用时为 0.0 占位）")
    hits: int = Field(description="缓存命中次数（本进程；段不可用时为 0 占位）")
    misses: int = Field(description="缓存未命中次数（本进程；段不可用时为 0 占位）")
    estimated_tokens_saved: int = Field(description="估算节省的 Token 数（本进程；定义即估算的派生值；段不可用时为 0 占位）")
    available: bool = Field(description="段可用哨兵（为 false 时本段数值均为空态零值占位、不是观测量）")
    degraded: bool = Field(description="段降级哨兵")
    error_code: str | None = Field(
        description="段降级时的异常码（领域异常写其码，其余写 UNCODED:<异常类名>——如数据段读取超时；未降级为 null）"
    )


class OutboxBacklogResponse(_DtoResponse):
    """发件箱积压."""

    counts_by_status: dict[str, int] = Field(
        description=(
            "发件箱各状态的行数（只含实际出现的状态键——取值用缺省 0）；"
            "降级推导只看 pending 的最老年龄——failed / archived 展示计数但不设降级规则"
        )
    )
    oldest_pending_age_seconds: float | None = Field(
        description="最老待发布行的年龄（秒）；无待发布行时为 null；超过 outbox_stale_seconds（缺省 300 秒）即令系统状态降级"
    )


class ExceptionCountsResponse(_DtoResponse):
    """进程启动以来的异常计数（本进程）."""

    total: int = Field(description="已记录的异常总数（本进程；含 401/403/404/429 等客户端拒绝类）")
    server_errors: int = Field(
        description=(
            "属于服务端错误码集合的领域异常之和（本进程）——"
            "未编码的未预期异常与框架请求校验异常归入 UNCODED、不计入；判读以此为准"
        )
    )
    by_code: dict[str, int] = Field(description="按领域异常码聚合的计数（本进程；无异常码的归入 UNCODED）")


class EventsSectionResponse(_DtoResponse):
    """事件与异常段（发件箱积压、待处理死信数与异常计数）."""

    outbox: OutboxBacklogResponse | None = Field(description="发件箱积压（发件箱子源失败时为 null）")
    dead_letters_pending: int | None = Field(description="待处理死信数（死信子源失败时为 null）")
    exceptions: ExceptionCountsResponse | None = Field(
        description="进程启动以来的异常计数（本进程；异常计数子源失败时为 null）"
    )
    available: bool = Field(description="段可用哨兵（三个子源全部失败才为 false）")
    degraded: bool = Field(description="段降级哨兵（任一子源失败即为 true）")
    error_code: str | None = Field(
        description="第一个失败子源的异常码（领域异常写其码，其余写 UNCODED:<异常类名>；未降级为 null）"
    )


class HealthDashboardResponse(_DtoResponse):
    """健康度仪表盘快照（一次请求的六段聚合视图）."""

    generated_at: datetime = Field(description="快照生成时刻（UTC，ISO 8601，以 Z 结尾）")
    status: HealthStatus = Field(description="被观测系统的健康结论——任一关键组件不健康为 unhealthy，其余降级条件为 degraded")
    build_degraded: bool = Field(description="本次快照采集完整性标志——六个数据段任一 degraded 即为 true")
    components: ComponentsSectionResponse
    agents: AgentsSectionResponse
    latency: LatencySectionResponse
    tokens: TokenUsageSectionResponse
    cache: CacheSectionResponse
    events: EventsSectionResponse


def _require_admin(current_user: TokenPayload) -> None:
    """仪表盘管理面仅 admin 角色可用.

    仪表盘暴露组件名、Agent 身份与成本——系统内唯一特权角色是 admin；与审计管理端点的
    管理员门同形态（网关规则之外的路由级纵深防御）。

    Args:
        current_user: 当前认证用户

    Raises:
        PermissionDeniedError: 非 admin 角色
    """
    if not current_user.has_any_role("admin"):
        raise PermissionDeniedError("Admin role required")


def create_health_dashboard_router(
    dashboard_use_case: GetHealthDashboardUseCase | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建健康度仪表盘路由.

    Args:
        dashboard_use_case: 聚合用例实例（可选——缺省 lazy resolve ``health_dashboard_use_case``）.
        auth_service: AuthServicePort 实例（可选——三级 fallback 中间级）.
        get_current_user_override: 认证依赖注入（单测传替身）.

    Returns:
        APIRouter 实例
    """
    from src.domain.ports.resolver import get_resolver

    if get_current_user_override is not None:
        get_current_user = get_current_user_override
    elif auth_service is not None:
        get_current_user = get_current_user_dependency(auth_service)
    else:

        async def get_current_user(token: str | None = Depends(oauth2_scheme)) -> TokenPayload:
            """三级 fallback 认证依赖（plans.py 先例形态）."""
            from src.domain.ports.auth_service import AuthServicePort

            svc: AuthServicePort = get_resolver().resolve("auth_service")
            result: TokenPayload = await get_current_user_dependency(svc)(token)
            return result

    def _lazy(name: str, injected: Any | None) -> Any:
        """端口获取（注入优先，其次 lazy resolve）."""
        if injected is not None:
            return injected
        return get_resolver().resolve(name)

    router = APIRouter(prefix="/api/v1/system", tags=["system"])

    @router.get(
        "/dashboard",
        response_model=HealthDashboardResponse,
        summary="健康度仪表盘",
        description=(
            "一次请求给出系统运行状态的六段聚合快照（仅 `admin` 角色）。"
            "数据源失败时该段降级（`available=false`、`degraded=true`、`error_code` 给出异常码），"
            "未依赖该数据源的段照常返回，响应仍为 200。数据段读取受 2 秒预算约束——依赖挂起"
            "（冻结、网络黑洞）时同样按段降级，快照在预算内返回。响应不缓存（`Cache-Control: no-store`）。"
        ),
        operation_id="getSystemDashboard",
    )
    async def get_system_dashboard(current_user: TokenPayload = Depends(get_current_user)) -> HealthDashboardResponse:
        """返回健康度仪表盘快照（admin 角色）."""
        _require_admin(current_user)
        use_case: GetHealthDashboardUseCase = _lazy("health_dashboard_use_case", dashboard_use_case)
        dashboard = await use_case.execute()
        return HealthDashboardResponse.model_validate(dashboard, from_attributes=True)

    return router


__all__ = [
    "AgentHealthResponse",
    "AgentsSectionResponse",
    "CacheSectionResponse",
    "ComponentProbeResultResponse",
    "ComponentsSectionResponse",
    "EventsSectionResponse",
    "ExceptionCountsResponse",
    "HealthDashboardResponse",
    "LatencySectionResponse",
    "LatencyStatResponse",
    "ModelTokenUsageResponse",
    "OutboxBacklogResponse",
    "TokenTrendPointResponse",
    "TokenUsageSectionResponse",
    "TokenUsageTotalsResponse",
    "create_health_dashboard_router",
]
