"""接口层 agent 运行路由模块（Story 7-2 Task 4）

提供单 Agent 工作流运行端点：
- POST /api/v1/agents/{agent_id}/run —— agent_workflow_use_case →
  AgentWorkflowResult 元数据子集（深嵌套 ChainOfThought/TaskEvidencePackage
  裁剪——R6 序列化注记：响应字段子集按可观测需要裁定）
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme
from src.interfaces.api.shared_models import DomainErrorResponse


class AgentRunRequest(BaseModel):
    """Agent 工作流执行请求.

    Attributes:
        task: 任务描述（去首尾空白后的非空文本；20000 字符为接口层资源滥用护栏——
            超长载荷在多阶段 LLM 链全额付费前拦截，非领域契约；引擎内部键
            retry_count/executed_phases 等不入请求面——7-2 白名单注记：窄请求面承载，
            未知字段一律拒绝）
    """

    model_config = ConfigDict(extra="forbid")

    task: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]


class AgentRunResponse(BaseModel):
    """工作流执行结果元数据子集响应.

    Attributes:
        workflow_status: 工作流状态（completed/failed）
        retry_count: 重试次数
        executed_phases: 已执行阶段列表
    """

    workflow_status: str
    retry_count: int = 0
    executed_phases: list[str] = Field(default_factory=list)


def create_agents_router(
    agent_use_case: Any | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建 agent 运行路由.

    Args:
        agent_use_case: RunAgentWorkflowUseCase 实例（可选——缺省 lazy resolve）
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

    def _get_use_case() -> Any:
        """用例三级获取（注入 > lazy resolve）."""
        if agent_use_case is not None:
            return agent_use_case
        return get_resolver().resolve("agent_workflow_use_case")

    router = APIRouter(prefix="/api/v1/agents", tags=["agents"])

    @router.post(
        "/{agent_id}/run",
        response_model=AgentRunResponse,
        summary="运行 Agent 工作流",
        operation_id="runAgent",
        responses={
            404: {"model": DomainErrorResponse, "description": "资源不存在"},
            422: {"model": DomainErrorResponse, "description": "业务规则校验拒绝"},
            500: {"model": DomainErrorResponse, "description": "服务器内部错误（可预期的外部依赖失败）"},
        },
    )
    async def run_agent(
        agent_id: UUID,
        request: AgentRunRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> AgentRunResponse:
        """触发单 Agent 工作流（六阶段同步执行——agent_id 非 role，OD-1）."""
        result = await _get_use_case().execute(agent_id, request.task)
        return AgentRunResponse(
            workflow_status=result.workflow_status,
            retry_count=result.retry_count,
            executed_phases=list(result.executed_phases),
        )

    return router
