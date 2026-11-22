"""Story 7-2 — REST API 契约测试（openapi.yaml 消费型 + 既有端点行为型）。

Subtask 0.3 载体（R3-2 拆分定谳）：Task 0 仅 yaml 消费型 + 既有端点行为型
（auth login——既有 router 模块 import 安全）；新端点行为型断言随 Task 1-5
各族路由模块落地后逐族补入（防止收集期 ImportError 连坐 yaml 断言）。

契约面（AC-6 冻结）：
- 14 path 补入 yaml（13 域 path + /system/health；/documents/{document_id}/versions
  既有 path 参数形态修正为 X-Tenant-ID header——R1 勘正口径的实测落地）
- 单漂移修正：/documents GET 死契约删除（R1 实测零消费方）
- 成功码钦定：新增端点成功响应全部 200（R6-8）
- 设计豁免端点（login/health）显式 security: []（R6 措辞；metrics 无 yaml 契约
  不适用——R8-4 限定）
- 错误响应按实测行为锚定：请求校验失败 400（RequestValidationError→
  EXCEPTION_201→400，exception_handlers.py 实测映射——AC-4「断言先实测锚定」
  原则应用，Story 文本 422 与实现不符以实测为准）

Run with:
    poetry run pytest tests/contracts/test_api_contract_rest_api.py -v
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename

from src.domain.ports.auth_service import AuthTokens
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import create_auth_router
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

# 14 path 契约清单（13 新增域 path + /system/health；
# /documents/{document_id}/versions 为既有 path 参数形态修正，不在新增清单）
_NEW_PATHS: tuple[str, ...] = (
    "/documents/{document_id}/parse",
    "/plans/{plan_id}/trace",
    "/tools/{slug}/execute",
    "/tools/{slug}/schema",
    "/agents/{agent_id}/run",
    "/plans/generate",
    "/plans/{plan_id}",
    "/plans/{plan_id}/export",
    "/checkpoints",
    "/checkpoints/{plan_id}/{checkpoint_no}",
    "/checkpoints/recover",
    "/archive/query",
    "/system/health",
)

# 受保护 path（新增 + versions 修正）——security: OAuth2: [] 必填
_PROTECTED_PATHS: tuple[tuple[str, str], ...] = (
    ("/documents/{document_id}/parse", "post"),
    ("/documents/{document_id}/versions", "get"),
    ("/plans/{plan_id}/trace", "get"),
    ("/tools/{slug}/execute", "post"),
    ("/tools/{slug}/schema", "get"),
    ("/agents/{agent_id}/run", "post"),
    ("/plans/generate", "post"),
    ("/plans/{plan_id}", "get"),
    ("/plans/{plan_id}/export", "post"),
    ("/checkpoints", "get"),
    ("/checkpoints/{plan_id}/{checkpoint_no}", "get"),
    ("/checkpoints/recover", "post"),
    ("/archive/query", "get"),
)

# 新增端点（path, method）——成功状态码钦定 200 断言面
_NEW_ENDPOINTS_200: tuple[tuple[str, str], ...] = (
    ("/documents/{document_id}/parse", "post"),
    ("/plans/{plan_id}/trace", "get"),
    ("/tools/{slug}/execute", "post"),
    ("/tools/{slug}/schema", "get"),
    ("/agents/{agent_id}/run", "post"),
    ("/plans/generate", "post"),
    ("/plans/{plan_id}", "get"),
    ("/plans/{plan_id}/export", "post"),
    ("/checkpoints", "get"),
    ("/checkpoints/{plan_id}/{checkpoint_no}", "get"),
    ("/checkpoints/recover", "post"),
    ("/archive/query", "get"),
    ("/system/health", "get"),
)


def _spec() -> dict:
    """读取 openapi.yaml（手工维护 SSOT）。"""
    spec_dict, _ = read_from_filename("docs/api/openapi.yaml")
    return dict(spec_dict)


class TestRestApiOpenAPISpec:
    """yaml 消费型契约（OpenAPI 3.1 合法性 + 14 path + security + 成功码）。"""

    def test_openapi_spec_is_valid(self) -> None:
        """验证 OpenAPI 3.1 规范语法正确。"""
        validate(_spec())

    def test_new_paths_exist(self) -> None:
        """验证 7-2 新增 14 path（13 域 path + /system/health）全部在契约中。"""
        paths = _spec().get("paths", {})
        for path in _NEW_PATHS:
            assert path in paths, f"Path {path} not found in OpenAPI spec"

    def test_documents_get_dead_contract_removed(self) -> None:
        """验证 /documents GET 死契约已删除（无实现契约即死契约——单漂移修正）。"""
        paths = _spec().get("paths", {})
        assert "/documents" not in paths, "/documents GET 死契约应删除（OD-5 契约治理）"

    def test_health_embedding_contract_preserved(self) -> None:
        """验证既有 /health（embedding server 契约）原样保留不改名。"""
        paths = _spec().get("paths", {})
        assert "/health" in paths, "/health 为 embedding 契约（test_api_contract_embedding 消费方）应保留"

    def test_protected_paths_require_oauth2(self) -> None:
        """验证受保护 path 全部声明 OAuth2 security（新增+修正 13 path×method）。"""
        paths = _spec().get("paths", {})
        for path, method in _PROTECTED_PATHS:
            operation = paths.get(path, {}).get(method)
            assert operation is not None, f"{method.upper()} {path} 缺失"
            security = operation.get("security", [])
            assert any("OAuth2" in scheme for scheme in security), f"{method.upper()} {path} 应声明 OAuth2 security"

    def test_exempt_endpoints_declare_empty_security(self) -> None:
        """验证设计豁免端点（login/health）显式 security: []（防豁免面漂移——R6）。"""
        paths = _spec().get("paths", {})
        login_security = paths.get("/auth/login", {}).get("post", {}).get("security")
        assert login_security == [], "/auth/login 应显式声明 security: []（设计豁免）"
        health_security = paths.get("/system/health", {}).get("get", {}).get("security")
        assert health_security == [], "/system/health 应显式声明 security: []（设计豁免）"

    def test_new_endpoint_success_status_is_200(self) -> None:
        """验证新增端点成功响应全部 200（成功码钦定——动作执行/查询非资源创建）。"""
        paths = _spec().get("paths", {})
        for path, method in _NEW_ENDPOINTS_200:
            responses = paths.get(path, {}).get(method, {}).get("responses", {})
            assert "200" in responses, f"{method.upper()} {path} 成功响应应为 200"

    def test_operation_ids_present(self) -> None:
        """验证新增 path 全部含 operationId（AC-6 契约要素）。"""
        paths = _spec().get("paths", {})
        for path, method in _NEW_ENDPOINTS_200:
            operation = paths.get(path, {}).get(method, {})
            assert operation.get("operationId"), f"{method.upper()} {path} 缺 operationId"

    def test_versions_path_uses_tenant_header(self) -> None:
        """验证 versions path 参数形态修正为 X-Tenant-ID header（AC-5 消费形态对齐）。"""
        paths = _spec().get("paths", {})
        parameters = paths.get("/documents/{document_id}/versions", {}).get("get", {}).get("parameters", [])
        header_names = [p.get("name") for p in parameters if p.get("in") == "header"]
        assert "X-Tenant-ID" in header_names, "versions path 应声明 X-Tenant-ID header 参数"


class TestExistingAuthLoginBehavior:
    """既有端点行为型（auth login——既有 router 模块 import 安全，R3-2 口径）。

    新端点行为型断言随 Task 1-5 各族路由模块落地后逐族补入本文件。
    """

    def _make_client(self) -> tuple[TestClient, AsyncMock]:
        """装配裸 app + auth router 工厂 DI（_make_app 先例形态）。"""
        app = FastAPI()
        app.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(app)
        auth_service = AsyncMock()
        auth_service.authenticate.return_value = AuthTokens(access_token="token-1", refresh_token="refresh-1")
        auth_service.verify_token.return_value = TokenPayload(
            user_id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
            username="testuser",
            roles=("admin",),
            exp=datetime(2099, 1, 1, tzinfo=UTC),
        )

        def _override() -> TokenPayload:
            payload: TokenPayload = auth_service.verify_token.return_value
            return payload

        app.include_router(create_auth_router(auth_service, role_service=AsyncMock(), get_current_user_override=_override))
        return TestClient(app), auth_service

    def test_auth_login_endpoint_responds_tokens(self) -> None:
        """login 端点可达且返回双 token（JSON body 契约——非 OAuth2 表单）。"""
        client, auth_service = self._make_client()
        resp = client.post("/api/v1/auth/login", json={"username": "u1", "password": "p1"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["access_token"] == "token-1"
        assert body["refresh_token"] == "refresh-1"
        auth_service.authenticate.assert_awaited_once()


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
