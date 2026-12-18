"""接口层 plan 路由模块（Story 7-2 Task 4）

提供 BLM 规划生成、状态查询、报告导出与溯源树端点：
- POST /api/v1/plans/generate —— blm_planning_use_case → BlmPlanningResult
  元数据子集（plan_id 接口层 UUID 校验、规范化为 canonical 字符串后下传——端口签名为 str）
- GET /api/v1/plans/{plan_id} —— blm_planning_status_use_case → BlmPlanningStatus
- POST /api/v1/plans/{plan_id}/export —— 报告生成用例（format 枚举分派
  markdown|pdf，非法值 400）
- GET /api/v1/plans/{plan_id}/trace —— traceability_tree_use_case → 溯源树视图

REST 并发安全（AC-7 / 6.1-DF6① 清偿）：API 层 per-plan_id 互斥——
模块级锁字典+守卫锁（asyncio.Lock 必须模块级/类变量——CLAUDE.md Gotcha：
实例变量协程间不共享）。482 守卫保留为语义兜底（锁防竞态窗口[守卫深居
图节点 asyncio.gather 实证双过]，守卫见已完成态）。锁字典只增不减与
_runs 同域同性质——淘汰策略归 BLM 长驻专项（7-2-DF4/OD-7 关联注记）。
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme
from src.interfaces.api.shared_models import DomainErrorResponse

# per-plan 锁字典（模块级纪律——CLAUDE.md Gotcha：实例变量协程间不共享）
_plan_locks: dict[str, asyncio.Lock] = {}
# 守卫锁（保护锁字典本身——并发取锁时字典变更互斥）
_locks_guard: asyncio.Lock = asyncio.Lock()


async def _acquire_plan_lock(plan_id: str) -> asyncio.Lock:
    """获取 plan 级互斥锁（守卫锁保护字典取键——双锁结构收敛单一模块级函数）."""
    async with _locks_guard:
        lock = _plan_locks.get(plan_id)
        if lock is None:
            lock = asyncio.Lock()
            _plan_locks[plan_id] = lock
        return lock


class PlanGenerateRequest(BaseModel):
    """BLM 规划生成请求.

    Attributes:
        agent_id: 执行 Agent UUID
        task: 任务描述（去首尾空白后的非空文本；20000 字符为接口层资源滥用护栏——
            超长载荷在 8 步 LLM 链全额付费前拦截，非领域契约）
        plan_id: 指定规划任务标识（可选——幂等续跑锚；接口层以 UUID 校验并规范化为
            canonical 字符串下传——端口签名为 str，与 CLI canonical 归一守卫同口径）
    """

    model_config = ConfigDict(extra="forbid")

    agent_id: UUID
    task: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
    plan_id: UUID | None = None


class PlanGenerateResponse(BaseModel):
    """规划生成结果元数据子集响应（gap_artifacts/insight_steps/synthesis 深嵌套裁剪）.

    Attributes:
        plan_id: 规划任务标识
        agent_id: 执行 Agent 标识
        degraded_steps: 降级步骤清单
        execution_ms: 执行耗时（毫秒）
    """

    plan_id: str
    agent_id: str
    degraded_steps: list[str] = Field(default_factory=list)
    execution_ms: int = 0


class BlmPlanningStatusResponse(BaseModel):
    """BLM 规划状态视图响应（6.1-DF5 首激活）.

    Attributes:
        plan_id: 规划任务标识
        phase: 当前阶段
        current_step: 最近完成步标识
        completed_steps: 已完成步骤数
        total_steps: 总步骤数（恒 8）
        degraded_steps: 降级步骤清单
        timeline: 步骤时间线
    """

    plan_id: str
    phase: str
    current_step: str | None = None
    completed_steps: int
    total_steps: int
    degraded_steps: list[str] = Field(default_factory=list)
    timeline: list[dict[str, Any]] = Field(default_factory=list)


class StrategicReportResponse(BaseModel):
    """战略报告元数据响应（纯元数据实体无内容字段——R6 定谳；文件内容获取面 OD-18）.

    Attributes:
        report_id: 报告 UUID
        plan_id: 规划任务标识
        report_type: 报告类型（markdown/pdf）
        file_path: L0 逻辑路径（集成方不可直读）
        section_count: 章节数
        degraded_section_count: 降级章节数
        generation_ms: 生成耗时（毫秒）
        created_at: 创建时间
    """

    report_id: UUID
    plan_id: str
    report_type: str
    file_path: str
    section_count: int
    degraded_section_count: int
    generation_ms: int
    created_at: str | None = None


class TraceabilityTreeResponse(BaseModel):
    """plan 域溯源树视图响应（OD-10 域迁；空树 build_degraded 哨兵合法非 404）.

    Attributes:
        plan_id: 规划任务标识
        root: 结论根节点（空树为 None）
        adopted_archives: 采纳归档行数
        total_archives: 思维链候选行数
        degraded_stages: 降级 stage 清单
        build_degraded: 顶层异常降级哨兵
        generated_at: 生成时间（isoformat）
    """

    plan_id: str
    root: dict[str, Any] | None = None
    adopted_archives: int
    total_archives: int
    degraded_stages: list[str] = Field(default_factory=list)
    build_degraded: bool
    generated_at: str = ""


def create_plans_router(
    planning_use_case: Any | None = None,
    status_use_case: Any | None = None,
    report_use_case: Any | None = None,
    pdf_report_use_case: Any | None = None,
    trace_use_case: Any | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建 plan 路由.

    Args:
        planning_use_case: RunBlmPlanningUseCase 实例（可选——缺省 lazy resolve）
        status_use_case: GetBlmPlanningStatusUseCase 实例（可选——缺省 lazy resolve）
        report_use_case: GenerateMarkdownReportUseCase 实例（可选——缺省 lazy resolve）
        pdf_report_use_case: GeneratePdfReportUseCase 实例（可选——缺省 lazy resolve）
        trace_use_case: GetTraceabilityTreeUseCase 实例（可选——缺省 lazy resolve）
        auth_service: AuthServicePort 实例（可选——三级 fallback 中间级）
        get_current_user_override: 认证依赖注入

    Returns:
        APIRouter 实例
    """
    from src.domain.ports.resolver import get_resolver

    if get_current_user_override is not None:
        get_current_user = get_current_user_override
    elif auth_service is not None:
        get_current_user = get_current_user_dependency(auth_service)
    else:

        async def get_current_user(
            token: str | None = Depends(oauth2_scheme),
        ) -> TokenPayload:
            """三级 fallback 认证依赖（document_upload :158-163 先例形态）."""
            from src.domain.ports.auth_service import AuthServicePort

            svc: AuthServicePort = get_resolver().resolve("auth_service")
            result: TokenPayload = await get_current_user_dependency(svc)(token)
            return result

    def _lazy(name: str, injected: Any | None) -> Any:
        """端口三级获取（注入 > lazy resolve）."""
        if injected is not None:
            return injected
        return get_resolver().resolve(name)

    router = APIRouter(prefix="/api/v1/plans", tags=["plans"])

    @router.post(
        "/generate",
        response_model=PlanGenerateResponse,
        summary="生成战略规划",
        operation_id="generatePlan",
        responses={
            404: {"model": DomainErrorResponse, "description": "资源不存在"},
            409: {"model": DomainErrorResponse, "description": "状态冲突"},
            422: {"model": DomainErrorResponse, "description": "业务规则校验拒绝"},
            500: {"model": DomainErrorResponse, "description": "服务器内部错误（可预期的外部依赖失败）"},
        },
    )
    async def generate_plan(
        request: PlanGenerateRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> PlanGenerateResponse:
        """触发 BLM 前两阶段规划生成（per-plan 锁串行化——并发双跑守卫竞态关闭）."""
        plan_key = str(request.plan_id or request.agent_id)
        lock = await _acquire_plan_lock(plan_key)
        async with lock:
            result = await _lazy("blm_planning_use_case", planning_use_case).execute(
                request.agent_id,
                request.task,
                str(request.plan_id) if request.plan_id is not None else None,
            )
        return PlanGenerateResponse(
            plan_id=result.plan_id,
            agent_id=str(result.agent_id),
            degraded_steps=list(result.degraded_steps),
            execution_ms=result.execution_ms,
        )

    @router.get(
        "/{plan_id}",
        response_model=BlmPlanningStatusResponse,
        summary="查询规划状态",
        operation_id="getPlanStatus",
        responses={404: {"model": DomainErrorResponse, "description": "资源不存在"}},
    )
    async def get_plan_status(
        plan_id: UUID,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> BlmPlanningStatusResponse:
        """查询 BLM 规划执行状态（6.1-DF5 首激活——快照族消费面）."""
        status = await _lazy("blm_planning_status_use_case", status_use_case).execute(str(plan_id))
        return BlmPlanningStatusResponse(
            plan_id=status.plan_id,
            phase=str(getattr(status.phase, "value", status.phase)),
            current_step=status.current_step,
            completed_steps=status.completed_steps,
            total_steps=status.total_steps,
            degraded_steps=list(status.degraded_steps),
            timeline=[
                {k: getattr(entry, k, None) for k in getattr(entry, "__dataclass_fields__", getattr(entry, "__dict__", {}))}
                for entry in status.timeline
            ],
        )

    @router.post(
        "/{plan_id}/export",
        response_model=StrategicReportResponse,
        summary="导出战略报告",
        operation_id="exportPlanReport",
        responses={404: {"model": DomainErrorResponse, "description": "资源不存在"}},
    )
    async def export_plan_report(
        plan_id: UUID,
        format: Literal["markdown", "pdf"] = "markdown",
        brand_template_name: str | None = None,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> StrategicReportResponse:
        """生成 Markdown/PDF 战略报告（6.5a-DF1 清偿；元数据 JSON 非文件流——OD-18；
        format 为枚举约束——非法值 400，与 openapi.yaml enum 契约一致）."""
        plan_key = str(plan_id)
        if format == "pdf":
            report = await _lazy("pdf_report_generation_use_case", pdf_report_use_case).execute(
                plan_id=plan_key, brand_template_name=brand_template_name
            )
        else:
            report = await _lazy("report_generation_use_case", report_use_case).execute(plan_id=plan_key)
        return StrategicReportResponse(
            report_id=report.report_id,
            plan_id=report.plan_id,
            report_type=str(getattr(report.report_type, "value", report.report_type)),
            file_path=report.file_path,
            section_count=report.section_count,
            degraded_section_count=report.degraded_section_count,
            generation_ms=report.generation_ms,
            created_at=report.created_at.isoformat() if hasattr(report.created_at, "isoformat") else str(report.created_at),
        )

    @router.get(
        "/{plan_id}/trace",
        response_model=TraceabilityTreeResponse,
        summary="查询规划溯源树",
        operation_id="getPlanTrace",
    )
    async def get_plan_trace(
        plan_id: UUID,
        depth: Annotated[int, Query(ge=1, le=4)] = 4,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> TraceabilityTreeResponse:
        """返回 plan 域溯源树视图（OD-10；空树 build_degraded 降级为合法响应非 404）."""
        tree = await _lazy("traceability_tree_use_case", trace_use_case).execute(plan_id=str(plan_id), depth=depth)
        return TraceabilityTreeResponse(
            plan_id=tree.plan_id,
            root=None if tree.root is None else getattr(tree.root, "__dict__", None),
            adopted_archives=tree.adopted_archives,
            total_archives=tree.total_archives,
            degraded_stages=list(tree.degraded_stages),
            build_degraded=tree.build_degraded,
            generated_at=tree.generated_at,
        )

    return router
