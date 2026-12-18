"""接口层 archive query 路由模块（Story 7-2 Task 5）

提供 BLM 链路追溯查询端点：
- GET /api/v1/archive/query?plan_id={uuid} —— blm_chain_trace_use_case →
  ChainOfThoughtTraceView（BLM 思维链归档追溯）

语义分立注记（CLI archive query 同款消费面）：与既有 GET /api/v1/archive/plans/
{plan_id}（strategic_archive 档案条目查询）不同源不同义——本端点承载 BLM
链路追溯视图。独立 router 不动既有 strategic_archive.py（防回归——Task 5 裁定）。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme


class BlmChainTraceResponse(BaseModel):
    """BLM 链路追溯视图响应（四键）.

    Attributes:
        plan_id: 规划任务标识
        records: 思维链归档记录列表
        total: 记录总数
        archived_count: 已归档数
    """

    plan_id: str
    records: list[dict[str, Any]] = Field(default_factory=list)
    total: int
    archived_count: int


def create_archive_query_router(
    trace_use_case: Any | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建 archive query 路由.

    Args:
        trace_use_case: GetBlmChainTraceUseCase 实例（可选——缺省 lazy resolve）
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

    def _get_trace_use_case() -> Any:
        """链路追溯用例三级获取."""
        if trace_use_case is not None:
            return trace_use_case
        return get_resolver().resolve("blm_chain_trace_use_case")

    router = APIRouter(prefix="/api/v1/archive", tags=["archive"])

    @router.get(
        "/query",
        response_model=BlmChainTraceResponse,
        summary="查询 BLM 链路追溯",
        operation_id="queryBlmChainTrace",
    )
    async def query_blm_chain_trace(
        plan_id: UUID,
        include_blob: bool = False,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> BlmChainTraceResponse:
        """返回 BLM 思维链归档追溯视图（与档案条目查询语义分立）."""
        view = await _get_trace_use_case().execute(plan_id=str(plan_id), include_blob=include_blob)
        return BlmChainTraceResponse(
            plan_id=view.plan_id,
            records=[getattr(record, "__dict__", {}) if not isinstance(record, dict) else record for record in view.records],
            total=view.total,
            archived_count=view.archived_count,
        )

    return router
