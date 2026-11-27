"""document 解析/版本查询路由单元测试（Story 7-2 Task 2）。

覆盖面：parse 参数透传（X-Tenant-ID header+document_id）/端点层 find() 前置查询
404 锚（R1-9 设计决策——端口宽语义不承担 404）/versions 调用契约/响应剔除
embedding（R6 序列化注记）/认证 dependency 挂载/租户头必填 400（实测
RequestValidationError 映射）+ traceability 双对象 lifetime SCOPED 迁移断言
（AC-7——从 Task 0 移入防 CI 可见红窗，R1 定谳）。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.domain.entities.document import Document, DocumentType, ParseStatus
from src.domain.value_objects.token_payload import TokenPayload

_TENANT = "tenant-doc-routes"


def _make_token() -> TokenPayload:
    """认证 override stub（document_upload 先例形态）。"""
    return TokenPayload(
        user_id=uuid.UUID("55555555-5555-5555-5555-555555555555"),
        username="doc-routes-user",
        roles=("admin",),
        exp=datetime(2099, 1, 1, tzinfo=UTC),
    )


def _make_doc(parse_status: ParseStatus = ParseStatus.COMPLETED) -> Document:
    """构造测试 Document 实体（mock 服务返回值）。"""
    return Document(
        document_id=uuid.UUID("66666666-6666-6666-6666-666666666666"),
        filename="test.md",
        mime_type="text/markdown",
        file_size_bytes=1024,
        document_type=DocumentType.OTHER,
        parse_status=parse_status,
        tenant_id=_TENANT,
        uploaded_by="55555555-5555-5555-5555-555555555555",
        metadata={"pages": 3},
    )


def _make_version(document_id: uuid.UUID) -> Any:
    """构造测试 DocumentVersionSnapshot 值对象。"""
    from src.domain.value_objects.document_version import DocumentVersionSnapshot

    return DocumentVersionSnapshot(
        document_id=document_id,
        version=1,
        snapshot_id=uuid.uuid4(),
        created_at=datetime(2026, 11, 21, tzinfo=UTC),
        created_by="doc-routes-user",
        change_description="initial",
        diff_summary="",
        file_size_bytes=1024,
    )


def _make_app(with_auth: bool = True) -> tuple[TestClient, AsyncMock, AsyncMock]:
    """装配 document 路由应用（_make_app 工厂先例——AsyncMock 服务注入）。

    Returns:
        (TestClient, parsing_service mock, document_repository mock)
    """
    from src.interfaces.api.documents import create_documents_router
    from src.interfaces.api.exception_handlers import register_exception_handlers
    from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)

    parsing_service = AsyncMock()
    parsing_service.parse_document.return_value = _make_doc()
    repository = AsyncMock()
    repository.find.return_value = _make_doc()

    def _override() -> TokenPayload:
        return _make_token()

    app.include_router(
        create_documents_router(
            parsing_service=parsing_service,
            document_repository=repository,
            get_current_user_override=_override if with_auth else None,
        )
    )
    return TestClient(app), parsing_service, repository


class TestParseEndpoint:
    """POST /api/v1/documents/{document_id}/parse 端点契约。"""

    def test_parse_returns_200_with_completed_status(self) -> None:
        """parse 成功响应（parse_status=completed 判别锚——7-1 CR6-1 先例）。"""
        client, _, _ = _make_app()
        resp = client.post(
            f"/api/v1/documents/{uuid.uuid4()}/parse",
            headers={"X-Tenant-ID": _TENANT},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["parse_status"] == "completed"
        assert body["document_id"]

    def test_parse_passes_document_id_and_tenant(self) -> None:
        """参数透传断言（document_id+tenant_id 经 X-Tenant-ID header）。"""
        client, parsing_service, _ = _make_app()
        doc_id = uuid.uuid4()
        client.post(f"/api/v1/documents/{doc_id}/parse", headers={"X-Tenant-ID": _TENANT})
        parsing_service.parse_document.assert_awaited_once_with(doc_id, _TENANT)

    def test_parse_response_excludes_embedding(self) -> None:
        """响应剔除 embedding 向量字段（R6 序列化注记——体积+向量面外泄）。"""
        client, _, _ = _make_app()
        resp = client.post(f"/api/v1/documents/{uuid.uuid4()}/parse", headers={"X-Tenant-ID": _TENANT})
        assert "embedding" not in resp.json()

    def test_parse_preflight_find_returns_404_when_missing(self) -> None:
        """端点层 find() 前置查询锚（AC-4——端口宽语义[合成 FAILED Document]不承担 404）。"""
        client, _, repository = _make_app()
        repository.find.return_value = None
        resp = client.post(
            f"/api/v1/documents/{uuid.uuid4()}/parse",
            headers={"X-Tenant-ID": _TENANT},
        )
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"]["code"] == "EXCEPTION_202", "文档不存在须为 NotFoundError 202（后缀匹配放过同尾码）"

    def test_parse_preflight_find_filters_by_tenant(self) -> None:
        """find 前置查询按 tenant_id 过滤（DocumentQuery 构造断言——AC-5）。"""
        client, _, repository = _make_app()
        doc_id = uuid.uuid4()
        client.post(f"/api/v1/documents/{doc_id}/parse", headers={"X-Tenant-ID": _TENANT})
        find_query = repository.find.call_args[0][0]
        assert find_query.tenant_id == _TENANT
        assert find_query.document_id == doc_id

    def test_parse_preflight_before_parse_call(self) -> None:
        """find 前置查询先于 parse_document（404 短路——parse 不被调用）。"""
        client, parsing_service, repository = _make_app()
        repository.find.return_value = None
        client.post(f"/api/v1/documents/{uuid.uuid4()}/parse", headers={"X-Tenant-ID": _TENANT})
        parsing_service.parse_document.assert_not_awaited()


class TestVersionsEndpoint:
    """GET /api/v1/documents/{document_id}/versions 端点契约。"""

    def test_versions_returns_200_list(self) -> None:
        """versions 成功响应（版本列表序列化）。"""
        client, _, repository = _make_app()
        doc_id = uuid.UUID("66666666-6666-6666-6666-666666666666")
        repository.list_versions.return_value = [_make_version(doc_id)]
        resp = client.get(f"/api/v1/documents/{doc_id}/versions", headers={"X-Tenant-ID": _TENANT})
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        assert body[0]["version"] == 1
        assert body[0]["snapshot_id"]

    def test_versions_passes_document_id_and_tenant(self) -> None:
        """list_versions 调用契约（document_id+tenant_id 透传）。"""
        client, _, repository = _make_app()
        doc_id = uuid.uuid4()
        client.get(f"/api/v1/documents/{doc_id}/versions", headers={"X-Tenant-ID": _TENANT})
        repository.list_versions.assert_awaited_once_with(doc_id, _TENANT)

    def test_versions_preflight_find_returns_404_when_missing(self) -> None:
        """versions 前置查询 404（list_versions 宽语义[租户不匹配返回 []]不承担）。"""
        client, _, repository = _make_app()
        repository.find.return_value = None
        resp = client.get(f"/api/v1/documents/{uuid.uuid4()}/versions", headers={"X-Tenant-ID": _TENANT})
        assert resp.status_code == 404


class TestTenantHeaderContract:
    """X-Tenant-ID 租户契约（AC-5）。"""

    def test_parse_missing_tenant_header_returns_400(self) -> None:
        """缺 X-Tenant-ID header → 400（实测 RequestValidationError 映射——422 勘正）。"""
        client, _, _ = _make_app()
        resp = client.post(f"/api/v1/documents/{uuid.uuid4()}/parse")
        assert resp.status_code == 400

    def test_versions_missing_tenant_header_returns_400(self) -> None:
        """versions 缺租户头 → 400。"""
        client, _, _ = _make_app()
        resp = client.get(f"/api/v1/documents/{uuid.uuid4()}/versions")
        assert resp.status_code == 400


class TestAuthContract:
    """认证契约（AC-3——无 override 装配走 lazy fallback）。"""

    def test_no_auth_returns_401(self) -> None:
        """无 token → 401（认证 dependency 激活）。"""
        from src.interfaces.api.documents import create_documents_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_documents_router())
        resp = TestClient(app).post(
            f"/api/v1/documents/{uuid.uuid4()}/parse",
            headers={"X-Tenant-ID": _TENANT},
        )
        assert resp.status_code == 401


class TestTraceabilityLifetimeMigration:
    """traceability 双对象 SINGLETON→SCOPED 迁移断言（AC-7 R1 重设计——Task 2 红阶段承载）。"""

    def test_traceability_tree_service_lifetime_is_scoped(self) -> None:
        """traceability_tree_service（:2036 捕获主体）lifetime==SCOPED。"""
        from src.domain.ports.registry import Lifetime, _global_registry

        spec = _global_registry.get("traceability_tree_service")
        assert spec is not None
        assert spec.lifetime == Lifetime.SCOPED, (
            f"traceability_tree_service lifetime 应为 SCOPED（长驻 REST 面声明语义正确化），实得 {spec.lifetime}"
        )

    def test_traceability_tree_use_case_lifetime_is_scoped(self) -> None:
        """traceability_tree_use_case（:2065 消费面）lifetime==SCOPED。"""
        from src.domain.ports.registry import Lifetime, _global_registry

        spec = _global_registry.get("traceability_tree_use_case")
        assert spec is not None
        assert spec.lifetime == Lifetime.SCOPED, f"traceability_tree_use_case lifetime 应为 SCOPED，实得 {spec.lifetime}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestAuthMiddleTierBranch:
    """三级 fallback 中间级分支覆盖（auth_service 参数注入形态——伞形覆盖补齐）。"""

    def test_auth_service_middle_tier_assembly(self) -> None:
        """auth_service 参数注入走 get_current_user_dependency 工厂（中间级分支）.

        repository 注入 mock（单测纪律——lazy resolve 真身连 PG 在全量并行下
        连接峰值抖动）；find 返回 None → 404 收口断言。
        """
        from unittest.mock import MagicMock

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from src.interfaces.api.documents import create_documents_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        auth_service = MagicMock()
        auth_service.verify_token = AsyncMock(return_value=_make_token())
        repository = AsyncMock()
        repository.find.return_value = None
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_documents_router(auth_service=auth_service, document_repository=repository))
        resp = TestClient(app).post(
            f"/api/v1/documents/{uuid.uuid4()}/parse",
            headers={"X-Tenant-ID": _TENANT, "Authorization": "Bearer any-token"},
        )
        assert resp.status_code == 404, "中间级认证应通过（404 为文档不存在收口——非 401）"
        repository.find.assert_awaited_once()
        auth_service.verify_token.assert_awaited_once_with("any-token")
