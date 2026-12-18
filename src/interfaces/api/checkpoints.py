"""接口层 checkpoint 路由模块（Story 7-2 Task 5）

提供 Checkpoint 列表/详情/恢复端点：
- GET /api/v1/checkpoints?plan_id={uuid} —— checkpoint_list_use_case →
  CheckpointSummaryView 列表（plan 内上限 8 条——分页 YAGNI 注记）
- GET /api/v1/checkpoints/{plan_id}/{checkpoint_no} —— 预览面（复合双参定位——
  OD-16：端口签名现实层优先，无 id 单参解析面）
- POST /api/v1/checkpoints/recover —— 执行恢复（**created_via 固定 "api"**——
  触发源审计标识 7-1 R4-2 同款；confirmed_by 恒取认证用户标识——审计确认人
  不可由请求体声明；correction 静默裁剪——R6 注记）
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme
from src.interfaces.api.shared_models import DomainErrorResponse


class CheckpointSummaryViewResponse(BaseModel):
    """Checkpoint 摘要视图响应（八键）.

    Attributes:
        checkpoint_no: 检查点编号（CP-1..CP-8）
        stage_id: 阶段标识
        completed: 完成状态
        summary: 阶段摘要
        state_version: 快照当前版本
        created_via: 创建来源
        timestamp: 时间戳（isoformat）
        sync_status: 同步状态
    """

    checkpoint_no: str
    stage_id: str
    completed: bool
    summary: str | None = None
    state_version: int
    created_via: str
    timestamp: str | None = None
    sync_status: str


class CheckpointRecoveryViewResponse(BaseModel):
    """Checkpoint 恢复预览视图响应（九键）.

    Attributes:
        checkpoint_no: 检查点编号
        stage: 阶段标识
        compressed_context: 压缩上下文
        state_data: 状态数据
        correction_history: 修正历史
        subsequent_checkpoints: 后续检查点
        recommended_mode: 推荐恢复模式
        state_version: 快照版本
        snapshot_id: 快照标识
    """

    checkpoint_no: str
    stage: str | None = None
    compressed_context: Any = None
    state_data: dict[str, Any] | None = None
    correction_history: list[dict[str, Any]] = Field(default_factory=list)
    subsequent_checkpoints: list[str] = Field(default_factory=list)
    recommended_mode: str | None = None
    state_version: int
    snapshot_id: str | None = None


class CheckpointRecoverRequest(BaseModel):
    """Checkpoint 恢复执行请求（correction 静默裁剪——R6 注记；created_via 由
    端点固定注入 "api" 不入请求面；confirmed_by 同样不入请求面——审计确认人
    恒取认证主体，请求体携带即 400）.

    Attributes:
        plan_id: 规划任务标识（接口层 UUID 校验、规范化为 canonical 字符串下传）
        checkpoint_no: 检查点编号
        mode: 恢复模式（可选 replay|override）
    """

    model_config = ConfigDict(extra="forbid")

    plan_id: UUID
    checkpoint_no: str
    mode: Literal["replay", "override"] | None = None


class CheckpointRecoveryOutcomeResponse(BaseModel):
    """Checkpoint 恢复执行结果响应（十键）.

    Attributes:
        checkpoint_no: 检查点编号
        recovery_mode: 恢复模式
        corrected: 是否修正
        new_state_version: 新快照版本
        affected_checkpoints: 受影响检查点
        marked_checkpoints: 标记检查点
        execution_ms: 执行耗时（毫秒——perf_counter 差值，float 形态）
        next_action_hint: 下一步提示
        recovery_record_session_id: 恢复记录会话标识
        recovered_snapshot_id: 恢复快照标识
    """

    checkpoint_no: str
    recovery_mode: str | None = None
    corrected: bool
    new_state_version: int
    affected_checkpoints: list[str] = Field(default_factory=list)
    marked_checkpoints: list[str] = Field(default_factory=list)
    execution_ms: float
    next_action_hint: str | None = None
    recovery_record_session_id: str | None = None
    recovered_snapshot_id: str | None = None


def create_checkpoints_router(
    list_use_case: Any | None = None,
    recovery_use_case: Any | None = None,
    execute_use_case: Any | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建 checkpoint 路由.

    Args:
        list_use_case: ListCheckpointsUseCase 实例（可选——缺省 lazy resolve）
        recovery_use_case: RecoverCheckpointUseCase 实例（预览面——可选）
        execute_use_case: ExecuteCheckpointRecoveryUseCase 实例（可选）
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

    router = APIRouter(prefix="/api/v1/checkpoints", tags=["checkpoints"])

    @router.get(
        "",
        response_model=list[CheckpointSummaryViewResponse],
        summary="查询 Checkpoint 列表",
        operation_id="listCheckpoints",
    )
    async def list_plan_checkpoints(
        plan_id: UUID,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> list[CheckpointSummaryViewResponse]:
        """返回 plan 内 Checkpoint 摘要列表（空态 200+[]；分页 YAGNI——上限 8 条）."""
        views = await _lazy("checkpoint_list_use_case", list_use_case).execute(plan_id=str(plan_id))
        return [
            CheckpointSummaryViewResponse(
                checkpoint_no=view.checkpoint_no,
                stage_id=view.stage_id,
                completed=view.completed,
                summary=view.summary,
                state_version=view.state_version,
                created_via=view.created_via,
                timestamp=view.timestamp,
                sync_status=view.sync_status,
            )
            for view in views
        ]

    @router.get(
        "/{plan_id}/{checkpoint_no}",
        response_model=CheckpointRecoveryViewResponse,
        summary="查询 Checkpoint 详情",
        operation_id="getCheckpointDetail",
        responses={
            404: {"model": DomainErrorResponse, "description": "资源不存在"},
            409: {"model": DomainErrorResponse, "description": "状态冲突"},
        },
    )
    async def get_checkpoint_detail(
        plan_id: UUID,
        checkpoint_no: str,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> CheckpointRecoveryViewResponse:
        """返回 Checkpoint 恢复预览视图（plan_id+checkpoint_no 复合定位——OD-16）."""
        view = await _lazy("checkpoint_recovery_use_case", recovery_use_case).execute(
            plan_id=str(plan_id), checkpoint_no=checkpoint_no
        )
        return CheckpointRecoveryViewResponse(
            checkpoint_no=view.checkpoint_no,
            stage=view.stage,
            compressed_context=view.compressed_context,
            state_data=view.state_data,
            correction_history=list(view.correction_history),
            subsequent_checkpoints=list(view.subsequent_checkpoints),
            recommended_mode=view.recommended_mode,
            state_version=view.state_version,
            snapshot_id=view.snapshot_id,
        )

    @router.post(
        "/recover",
        response_model=CheckpointRecoveryOutcomeResponse,
        summary="执行 Checkpoint 恢复",
        operation_id="recoverCheckpoint",
        responses={
            404: {"model": DomainErrorResponse, "description": "资源不存在"},
            409: {"model": DomainErrorResponse, "description": "状态冲突"},
        },
    )
    async def recover_checkpoint(
        request: CheckpointRecoverRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> CheckpointRecoveryOutcomeResponse:
        """执行恢复（created_via="api" 固定注入+confirmed_by 恒取认证用户——请求面不可指定）."""
        from src.domain.entities.checkpoint import RecoveryMode

        mode = RecoveryMode(request.mode) if request.mode is not None else None
        outcome = await _lazy("checkpoint_recovery_execute_use_case", execute_use_case).execute(
            plan_id=str(request.plan_id),
            checkpoint_no=request.checkpoint_no,
            correction=None,
            mode=mode,
            confirmed_by=current_user.username,
            created_via="api",
        )
        return CheckpointRecoveryOutcomeResponse(
            checkpoint_no=outcome.checkpoint_no,
            recovery_mode=outcome.recovery_mode,
            corrected=outcome.corrected,
            new_state_version=outcome.new_state_version,
            affected_checkpoints=list(outcome.affected_checkpoints),
            marked_checkpoints=list(outcome.marked_checkpoints),
            execution_ms=outcome.execution_ms,
            next_action_hint=outcome.next_action_hint,
            recovery_record_session_id=outcome.recovery_record_session_id,
            recovered_snapshot_id=outcome.recovered_snapshot_id,
        )

    return router
