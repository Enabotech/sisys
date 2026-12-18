"""接口层 tool 执行/Schema 路由模块（Story 7-2 Task 3）

提供工具执行与 Schema 查询端点（与既有 tools.py 版本管理面共 prefix
/api/v1/tools 但独立文件独立 router）：
- POST /api/v1/tools/{slug}/execute —— slug 解析链（skill_manifest.get_tool_id →
  get_tool(tool_id=)——7-1 CR1-F7b 冻结链复用，禁 get_tool(tool_name=slug) 直查）
  → tool_execution_service → ToolResult
- GET /api/v1/tools/{slug}/schema —— tool_registry_service + skill_loader →
  含 input_examples 的 schema 视图

租户面：ExecutionContext.tenant_id 必须 UUID 实例——CLI_DEFAULT_TENANT_UUID
同款文档化缺省（7-1 OD-10 口径继承）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from src.application.skills.skill_manifest import get_tool_id
from src.domain.exceptions import ToolNotFoundError
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme
from src.interfaces.api.shared_models import DomainErrorResponse

# REST 面固定租户标识（ExecutionContext.tenant_id 必须 UUID——CLI 先例同款文档化缺省）
REST_DEFAULT_TENANT_UUID = "00000000-0000-0000-0000-000000000101"


class ToolExecuteRequest(BaseModel):
    """工具执行请求（请求面仅 input_data；cost_budget 无透传落点已删——R6）.

    不入请求面的字段（代码审查 Round 2 勘正）：
    - session_id：沙箱会话身份由服务端铸造——客户端声明即成为容器会话键，
      命中运行中的同名会话会复用他人在途容器并在请求结束时拆除；缺省空串时
      引擎按 execution_id 自铸唯一会话，容器随每次执行销毁，客户端指定零功能收益
    - timeout：映射 ExecutionContext.timeout_sec 后全仓零消费点（OpenAPI 宣传
      无效旋钮即契约失真——接线属工具域决策）

    Attributes:
        input_data: 工具输入参数（ToolCall.arguments）
    """

    model_config = ConfigDict(extra="forbid")

    input_data: dict[str, Any] = Field(default_factory=dict)


class ToolResultResponse(BaseModel):
    """工具执行结果响应（ToolResult 序列化）.

    Attributes:
        tool_id: 工具 UUID
        status: 结果状态（success/failed/invalid/insufficient_data/infeasible）
        output: 输出字典
        started_at: 启动时间
        completed_at: 完成时间
        validation_violations: Schema 验证违规列表
        retry_count: 重试次数
    """

    tool_id: UUID
    status: str
    output: dict[str, Any] | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    validation_violations: list[str] = Field(default_factory=list)
    retry_count: int = 0


class ToolSchemaResponse(BaseModel):
    """工具 Schema 视图响应（含 SOP input_examples——skill_loader 通路）.

    Attributes:
        slug: 工具 slug（skill_manifest SSOT 键）
        tool_id: 工具 UUID
        tool_name: 工具显示名
        description: 工具描述
        input_schema: 输入 Schema
        output_schema: 输出 Schema
        input_examples: SOP 输入示例（frontmatter.input_examples）
    """

    slug: str
    tool_id: UUID
    tool_name: str
    description: str | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    input_examples: list[str] = Field(default_factory=list)


def create_tool_execution_router(
    tool_registry_service: Any | None = None,
    skill_loader: Any | None = None,
    tool_execution_service: Any | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建 tool 执行路由.

    Args:
        tool_registry_service: ToolRegistryServicePort 实例（可选——缺省 lazy resolve）
        skill_loader: SkillLoaderPort 实例（可选——缺省 lazy resolve）
        tool_execution_service: ToolExecutionServicePort 实例（可选——缺省 lazy resolve）
        auth_service: AuthServicePort 实例（可选——三级 fallback 中间级）
        get_current_user_override: 认证依赖注入（document_upload.py 先例参数名）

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

    def _get_registry() -> Any:
        """工具注册表三级获取（注入 > lazy resolve）."""
        if tool_registry_service is not None:
            return tool_registry_service
        return get_resolver().resolve("tool_registry_service")

    def _get_loader() -> Any:
        """技能装载器三级获取."""
        if skill_loader is not None:
            return skill_loader
        return get_resolver().resolve("skill_loader")

    def _get_execution_service() -> Any:
        """工具执行服务三级获取."""
        if tool_execution_service is not None:
            return tool_execution_service
        return get_resolver().resolve("tool_execution_service")

    def _resolve_tool(slug: str) -> Any:
        """slug→Tool 解析链（get_tool_id → get_tool(tool_id=)——R1-F4 冻结链）.

        目录装载以入口期为准：REST 进程的权威装载点在 create_app 装配段
        （api_app——plan generate / agent run 同依赖该进程级目录）；此处的
        register_all() 为幂等重注册，仅为不经 create_app 装配（裸 app 挂载本
        router）时端点自足而保留。

        Raises:
            ToolNotFoundError: slug 未登记（380——与仓储 get_by_id miss 同码）
        """
        registry = _get_registry()
        registry.register_all()
        tool_id = get_tool_id(slug)
        if tool_id is None:
            raise ToolNotFoundError(tool_name=slug)
        return registry.get_tool(tool_id=tool_id)

    router = APIRouter(prefix="/api/v1/tools", tags=["tools"])

    @router.post(
        "/{slug}/execute",
        response_model=ToolResultResponse,
        summary="执行战略工具",
        operation_id="executeTool",
        responses={
            404: {"model": DomainErrorResponse, "description": "资源不存在"},
            422: {"model": DomainErrorResponse, "description": "业务规则校验拒绝"},
            500: {"model": DomainErrorResponse, "description": "服务器内部错误（可预期的外部依赖失败）"},
            502: {"model": DomainErrorResponse, "description": "上游依赖返回无效响应"},
            503: {"model": DomainErrorResponse, "description": "外部依赖不可用"},
            504: {"model": DomainErrorResponse, "description": "上游依赖超时"},
        },
    )
    async def execute_tool(
        slug: str,
        request: ToolExecuteRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> ToolResultResponse:
        """按 slug 解析并执行工具（ToolCall+ExecutionContext 透传）.

        Raises:
            ToolNotFoundError: 未知 slug（380→404）
        """
        from src.domain.value_objects.tool_execution import ExecutionContext, ToolCall

        tool = _resolve_tool(slug)
        tool_call = ToolCall(
            tool_id=tool.tool_id,
            arguments=request.input_data,
            tenant_id=UUID(REST_DEFAULT_TENANT_UUID),
        )
        context = ExecutionContext(
            tenant_id=UUID(REST_DEFAULT_TENANT_UUID),
            user_id=current_user.user_id,
            session_id="",  # 缺省空串——引擎按 execution_id 自铸唯一沙箱会话
        )
        result = await _get_execution_service().execute(tool.tool_id, tool_call, context)
        return ToolResultResponse(
            tool_id=result.tool_id,
            status=result.status.value if hasattr(result.status, "value") else str(result.status),
            output=result.output,
            started_at=result.started_at,
            completed_at=result.completed_at,
            validation_violations=[str(v) for v in result.validation_violations],
            retry_count=result.retry_count,
        )

    @router.get(
        "/{slug}/schema",
        response_model=ToolSchemaResponse,
        summary="查询工具 Schema",
        operation_id="getToolSchema",
        responses={404: {"model": DomainErrorResponse, "description": "资源不存在"}},
    )
    async def get_tool_schema(
        slug: str,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> ToolSchemaResponse:
        """返回工具 Schema 与 SOP input_examples.

        Raises:
            ToolNotFoundError: 未知 slug（380→404）
        """
        tool = _resolve_tool(slug)
        document = await _get_loader().load_sop(slug)
        input_examples = getattr(getattr(document, "frontmatter", None), "input_examples", ())
        return ToolSchemaResponse(
            slug=slug,
            tool_id=tool.tool_id,
            tool_name=tool.name,
            description=getattr(tool, "description", None),
            input_schema=getattr(tool, "input_schema", None),
            output_schema=getattr(tool, "output_schema", None),
            input_examples=list(input_examples),
        )

    return router
