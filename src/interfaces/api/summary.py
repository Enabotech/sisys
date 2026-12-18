"""接口层摘要生成 REST API 路由模块

提供契约化结构化摘要生成的 API 端点。
遵循六边形架构：接口层通过 DI 容器获取应用服务实例。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field

from src.domain.ports.auth_service import AuthServicePort
from src.domain.ports.resolver import get_resolver
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency
from src.interfaces.api.shared_models import DomainErrorResponse

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)

# ===================================================================
# 请求/响应 Schema
# ===================================================================


class SummaryRequest(BaseModel):
    """摘要生成请求

    Attributes:
        query_text: 查询文本
        perspective: 摘要视角类型（financial/market/technical）
        top_k: 检索结果数量（可选，默认 10）
        tenant_id: 租户 ID（可选）
        cross_document: 是否跨文档摘要模式（可选，默认 False）
    """

    query_text: str = Field(..., min_length=1, description="查询文本")
    perspective: str = Field(
        ...,
        pattern="^(financial|market|technical)$",
        description="摘要视角类型（financial/market/technical）",
    )
    top_k: int = Field(default=10, ge=1, le=100, description="检索结果数量")
    tenant_id: str | None = Field(default=None, description="租户 ID")
    cross_document: bool = Field(default=False, description="是否跨文档摘要模式")


class SummaryResponse(BaseModel):
    """摘要生成响应

    Attributes:
        summary: 结构化摘要对象
        query_text: 原始查询文本
        perspective: 摘要视角类型
        confidence_score: LLM 自评置信度
        source_documents: 来源文档 ID 列表
    """

    summary: dict[str, Any]
    query_text: str
    perspective: str
    confidence_score: float
    source_documents: list[str]


# ===================================================================
# 认证依赖
# ===================================================================

# ===================================================================
# 路由工厂
# ===================================================================


def create_summary_router(
    summary_service: Any | None = None,
    auth_service: AuthServicePort | None = None,
    get_current_user_override: Callable | None = None,
    layered_retrieval: Any | None = None,
) -> APIRouter:
    """创建摘要生成路由

    Args:
        summary_service: 摘要生成服务实例（可选，默认从 DI 容器获取）
        auth_service: 认证服务实例（可选，默认从 DI 容器获取）
        get_current_user_override: 测试用认证覆盖
        layered_retrieval: 分层检索服务实例（可选，默认从 DI 容器获取）

    Returns:
        APIRouter 实例
    """
    router = APIRouter(prefix="/api/v1/search", tags=["search"])

    # 延迟获取服务实例，避免模块导入时 DI 容器未初始化

    def _get_summary_service() -> Any:
        return summary_service if summary_service is not None else get_resolver().resolve("summary_generation_service")

    def _get_layered_retrieval() -> Any:
        return layered_retrieval if layered_retrieval is not None else get_resolver().resolve("layered_retrieval_service")

    async def _get_current_user(
        token: str | None = Depends(oauth2_scheme),
    ) -> TokenPayload:
        """验证 Bearer token（经共享认证依赖），未认证请求直接拒绝"""
        service = auth_service if auth_service is not None else get_resolver().resolve("auth_service")
        payload: TokenPayload = await get_current_user_dependency(service)(token)
        return payload

    # 允许测试覆盖认证依赖
    current_user_dep = get_current_user_override or _get_current_user

    @router.post(
        "/summary",
        response_model=SummaryResponse,
        summary="生成契约化结构化摘要",
        operation_id="generateSummary",
        responses={
            422: {"model": DomainErrorResponse, "description": "业务规则校验拒绝"},
            500: {"model": DomainErrorResponse, "description": "服务器内部错误（可预期的外部依赖失败）"},
        },
    )
    async def generate_summary(
        request: SummaryRequest,
        current_user: TokenPayload = Depends(current_user_dep),
    ) -> SummaryResponse:
        """生成契约化结构化摘要

        根据视角类型生成结构化摘要（财务/市场/技术），
        输出符合预定义 JSON Schema 的结构化摘要。
        """
        del current_user  # 仅认证

        summary_service = _get_summary_service()

        # 非跨文档模式：先执行检索获取上下文
        search_results: list[dict[str, Any]] = []
        if not request.cross_document:
            try:
                layered_retrieval = _get_layered_retrieval()
                search_results = await layered_retrieval.search_top_down(
                    query_text=request.query_text,
                    target_level="L4",
                    collection="documents",
                    limit=request.top_k,
                    tenant_id=request.tenant_id,
                    filter_payload=None,
                )
            except Exception as e:
                # 检索失败降级为空结果继续生成摘要，但记录 error 供运维观测
                logger.error("检索上下文获取失败，将使用空检索结果: %s", e)

        result = await summary_service.generate_summary(
            query_text=request.query_text,
            search_results=search_results,
            perspective=request.perspective,
            tenant_id=request.tenant_id,
            cross_document=request.cross_document,
            limit=request.top_k,
        )

        # 提取来源文档 ID（保留检索顺序去重）
        source_documents = list(
            dict.fromkeys(
                str(r.get("payload", {}).get("document_id", ""))
                for r in search_results
                if isinstance(r, dict) and r.get("payload", {}).get("document_id")
            )
        )
        summary_dict = {}
        confidence_score = 0.0

        if hasattr(result, "model_dump"):
            summary_dict = result.model_dump()
            confidence_score = summary_dict.get("confidence_score", 0.0)

        return SummaryResponse(
            summary=summary_dict,
            query_text=request.query_text,
            perspective=request.perspective,
            confidence_score=confidence_score,
            source_documents=source_documents,
        )

    return router


# 模块级默认实例
summary_router = create_summary_router()

__all__ = [
    "SummaryRequest",
    "SummaryResponse",
    "create_summary_router",
    "summary_router",
]
