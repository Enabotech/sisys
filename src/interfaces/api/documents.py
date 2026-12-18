"""接口层 document 解析/版本查询路由模块（Story 7-2 Task 2）

提供文档解析触发与版本历史查询端点：
- POST /api/v1/documents/{document_id}/parse —— 解析后 Document 元数据（响应剔除
  embedding 向量字段——R6 序列化注记）
- GET /api/v1/documents/{document_id}/versions —— 版本快照列表

端点层 find() 前置查询锚（R1-9 设计决策）：端口宽语义不承担 404——
parse_document 文档不存在返回合成 FAILED Document、list_versions 租户不匹配
返回 []，均由端点经 find(DocumentQuery)（tenant_id 过滤）前置查询后 None→
NotFoundError→404 承载。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from src.domain.exceptions import NotFoundError
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme
from src.interfaces.api.shared_models import DomainErrorResponse


class DocumentParseResponse(BaseModel):
    """文档解析响应（剔除 embedding 向量字段）.

    Attributes:
        document_id: 文档 UUID
        filename: 原始文件名
        mime_type: MIME 类型
        file_size_bytes: 文件大小（字节）
        parse_status: 解析状态（pending/in_progress/completed/failed）
        metadata: 文档元数据
    """

    document_id: UUID
    filename: str
    mime_type: str | None = None
    file_size_bytes: int | None = None
    parse_status: str
    metadata: dict[str, Any] | None = None


class DocumentVersionSnapshotResponse(BaseModel):
    """文档版本快照响应.

    Attributes:
        document_id: 文档 UUID
        version: 版本号
        snapshot_id: 快照 UUID
        created_at: 快照创建时间
        created_by: 操作者
        change_description: 变更描述
        diff_summary: 差异摘要
        file_size_bytes: 文件大小（字节）
        checksum: 校验和
    """

    document_id: UUID
    version: int
    snapshot_id: UUID
    created_at: datetime | None = None
    created_by: str | None = None
    change_description: str = ""
    diff_summary: str = ""
    file_size_bytes: int | None = None
    checksum: str | None = None


def create_documents_router(
    parsing_service: Any | None = None,
    document_repository: Any | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建 document 解析/版本查询路由.

    Args:
        parsing_service: DocumentParsingService 实例（可选——缺省 lazy resolve）
        document_repository: DocumentRepositoryPort 实例（可选——缺省 lazy resolve）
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
            """三级 fallback 认证依赖（lazy resolve auth_service——document_upload :158-163 先例形态）."""
            from src.domain.ports.auth_service import AuthServicePort

            svc: AuthServicePort = get_resolver().resolve("auth_service")
            result: TokenPayload = await get_current_user_dependency(svc)(token)
            return result

    def _get_parsing_service() -> Any:
        """解析服务三级获取（注入 > lazy resolve）."""
        if parsing_service is not None:
            return parsing_service
        return get_resolver().resolve("document_parsing_service")

    def _get_repository() -> Any:
        """文档仓储三级获取（注入 > lazy resolve）."""
        if document_repository is not None:
            return document_repository
        return get_resolver().resolve("document_repository")

    router = APIRouter(prefix="/api/v1/documents", tags=["documents"])

    @router.post(
        "/{document_id}/parse",
        response_model=DocumentParseResponse,
        summary="触发文档解析",
        operation_id="parseDocument",
        responses={404: {"model": DomainErrorResponse, "description": "资源不存在"}},
    )
    async def parse_document_endpoint(
        document_id: UUID,
        x_tenant_id: str = Header(..., alias="X-Tenant-ID"),
        current_user: TokenPayload = Depends(get_current_user),
    ) -> DocumentParseResponse:
        """触发文档解析并返回元数据（响应剔除 embedding）.

        Raises:
            NotFoundError: 文档不存在（端点层 find 前置查询——AC-4 404 锚）
        """
        from src.domain.ports.document_repository import DocumentQuery

        repository = _get_repository()
        existing = await repository.find(DocumentQuery(tenant_id=x_tenant_id, document_id=document_id))
        if existing is None:
            raise NotFoundError(message="Document not found", context={"document_id": str(document_id)})

        document = await _get_parsing_service().parse_document(document_id, x_tenant_id)
        return DocumentParseResponse(
            document_id=document.document_id,
            filename=document.filename,
            mime_type=getattr(document, "mime_type", None),
            file_size_bytes=getattr(document, "file_size_bytes", None),
            parse_status=document.parse_status.value if hasattr(document.parse_status, "value") else str(document.parse_status),
            metadata=getattr(document, "metadata", None),
        )

    @router.get(
        "/{document_id}/versions",
        response_model=list[DocumentVersionSnapshotResponse],
        summary="查询文档版本历史",
        operation_id="listDocumentVersions",
        responses={404: {"model": DomainErrorResponse, "description": "资源不存在"}},
    )
    async def list_document_versions(
        document_id: UUID,
        x_tenant_id: str = Header(..., alias="X-Tenant-ID"),
        current_user: TokenPayload = Depends(get_current_user),
    ) -> list[DocumentVersionSnapshotResponse]:
        """返回按版本号排序的版本快照列表.

        Raises:
            NotFoundError: 文档不存在（端点层 find 前置查询——宽语义 [] 不承担 404）
        """
        from src.domain.ports.document_repository import DocumentQuery

        repository = _get_repository()
        existing = await repository.find(DocumentQuery(tenant_id=x_tenant_id, document_id=document_id))
        if existing is None:
            raise NotFoundError(message="Document not found", context={"document_id": str(document_id)})

        snapshots = await repository.list_versions(document_id, x_tenant_id)
        return [
            DocumentVersionSnapshotResponse(
                document_id=snapshot.document_id,
                version=snapshot.version,
                snapshot_id=snapshot.snapshot_id,
                created_at=snapshot.created_at,
                created_by=snapshot.created_by,
                change_description=snapshot.change_description,
                diff_summary=snapshot.diff_summary,
                file_size_bytes=getattr(snapshot, "file_size_bytes", None),
                checksum=getattr(snapshot, "checksum", None),
            )
            for snapshot in snapshots
        ]

    return router
