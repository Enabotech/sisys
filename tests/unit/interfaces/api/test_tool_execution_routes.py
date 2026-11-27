"""tool 执行/Schema 路由单元测试（Story 7-2 Task 3）。

覆盖面：slug 解析链断言（skill_manifest.get_tool_id → get_tool(tool_id=)——
7-1 CR1-F7b 冻结链复用，禁 get_tool(tool_name=slug) 直查）/未知 slug→
ToolNotFoundError 380→404+error.code 精确断言/execute 构造 ToolCall+
ExecutionContext（服务端铸造会话与缺省超时——session_id/timeout 不入请求面）/
schema 输出含 input_examples（skill_loader 通路）/认证断言。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.domain.value_objects.token_payload import TokenPayload

_KNOWN_SLUG = "ansoff-matrix"
_KNOWN_TOOL_ID = uuid.UUID("00000000-0000-0000-0000-000000000007")


def _make_token() -> TokenPayload:
    """认证 override stub。"""
    return TokenPayload(
        user_id=uuid.UUID("77777777-7777-7777-7777-777777777777"),
        username="tool-routes-user",
        roles=("admin",),
        exp=datetime(2099, 1, 1, tzinfo=UTC),
    )


class _FakeTool:
    """测试 Tool 实体替身（最小字段面——对齐真实实体字段名 name）。"""

    def __init__(self) -> None:
        self.tool_id = _KNOWN_TOOL_ID
        self.name = "安索夫矩阵"
        self.slug = _KNOWN_SLUG
        self.description = "安索夫矩阵分析"
        self.input_schema: dict[str, Any] | None = {"type": "object"}
        self.output_schema: dict[str, Any] | None = {"type": "object"}


class _FakeSopDocument:
    """测试 SkillDocument 替身（frontmatter.input_examples 通路）。"""

    def __init__(self) -> None:
        self.tool_name = "安索夫矩阵"
        self.slug = _KNOWN_SLUG
        self.content = "SOP content"
        self.frontmatter = type(
            "Frontmatter",
            (),
            {"input_examples": ("示例输入一", "示例输入二")},
        )()


def _make_app() -> tuple[TestClient, AsyncMock, AsyncMock, AsyncMock]:
    """装配 tool 执行路由应用（_make_app 工厂先例——AsyncMock 服务注入）。

    Returns:
        (TestClient, registry mock, loader mock, execution_service mock)
    """
    from src.interfaces.api.exception_handlers import register_exception_handlers
    from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware
    from src.interfaces.api.tool_execution import create_tool_execution_router

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)

    registry = MagicMock()
    registry.register_all.return_value = None
    registry.get_tool.return_value = _FakeTool()
    loader = AsyncMock()
    loader.load_sop.return_value = _FakeSopDocument()
    execution_service = AsyncMock()

    def _override() -> TokenPayload:
        return _make_token()

    app.include_router(
        create_tool_execution_router(
            tool_registry_service=registry,
            skill_loader=loader,
            tool_execution_service=execution_service,
            get_current_user_override=_override,
        )
    )
    return TestClient(app), registry, loader, execution_service


class TestSchemaEndpoint:
    """GET /api/v1/tools/{slug}/schema 端点契约。"""

    def test_schema_returns_200_with_input_examples(self) -> None:
        """schema 响应含 input_examples（skill_loader.load_sop 通路）。"""
        client, _, _, _ = _make_app()
        resp = client.get(f"/api/v1/tools/{_KNOWN_SLUG}/schema")
        assert resp.status_code == 200
        body = resp.json()
        assert body["tool_id"] == str(_KNOWN_TOOL_ID)
        assert body["input_examples"] == ["示例输入一", "示例输入二"]

    def test_schema_resolves_via_slug_ssot_chain(self) -> None:
        """slug 解析链断言（get_tool(tool_id=)——禁 tool_name=slug 直查）。"""
        client, registry, _, _ = _make_app()
        client.get(f"/api/v1/tools/{_KNOWN_SLUG}/schema")
        registry.get_tool.assert_called_once_with(tool_id=_KNOWN_TOOL_ID)

    def test_schema_unknown_slug_returns_404_with_code_380(self) -> None:
        """未知 slug → ToolNotFoundError 380→404（error.code 精确断言——R6-4）。"""
        client, _, _, _ = _make_app()
        resp = client.get("/api/v1/tools/nonexistent-slug/schema")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_380"

    def test_schema_loads_sop_by_slug(self) -> None:
        """load_sop(slug) 调用契约（loader 通路双解析——入参为 slug）。"""
        client, _, loader, _ = _make_app()
        client.get(f"/api/v1/tools/{_KNOWN_SLUG}/schema")
        loader.load_sop.assert_awaited_once_with(_KNOWN_SLUG)


class TestExecuteEndpoint:
    """POST /api/v1/tools/{slug}/execute 端点契约。"""

    def test_execute_returns_200_with_tool_result(self) -> None:
        """execute 成功响应（ToolResult 序列化——tool_id+status）。"""
        from src.domain.value_objects.tool_execution import ToolResult, ToolResultStatus

        client, _, _, execution_service = _make_app()
        execution_service.execute.return_value = ToolResult(
            tool_id=_KNOWN_TOOL_ID, status=ToolResultStatus.SUCCESS, output={"result": "ok"}
        )
        resp = client.post(
            f"/api/v1/tools/{_KNOWN_SLUG}/execute",
            json={"input_data": {"market": "test"}},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["tool_id"] == str(_KNOWN_TOOL_ID)
        assert body["status"] == "success"

    def test_execute_builds_tool_call_and_context(self) -> None:
        """execute 构造 ToolCall+ExecutionContext：参数透传+服务端铸造的会话与缺省超时
        （session_id 缺省空串→引擎按 execution_id 自铸；timeout_sec 取值对象缺省——
        请求面不再暴露 session_id/timeout）."""
        from src.domain.value_objects.tool_execution import ToolResult, ToolResultStatus

        client, _, _, execution_service = _make_app()
        execution_service.execute.return_value = ToolResult(tool_id=_KNOWN_TOOL_ID, status=ToolResultStatus.SUCCESS)
        client.post(
            f"/api/v1/tools/{_KNOWN_SLUG}/execute",
            json={"input_data": {"market": "test"}},
        )
        call_args = execution_service.execute.call_args[0]
        tool_call, context = call_args[1], call_args[2]
        assert call_args[0] == _KNOWN_TOOL_ID
        assert tool_call.tool_id == _KNOWN_TOOL_ID
        assert tool_call.arguments == {"market": "test"}
        assert context.session_id == "", "沙箱会话身份由服务端铸造——请求面不可指定"
        assert context.timeout_sec == 60.0
        assert context.user_id == _make_token().user_id

    def test_execute_rejects_fields_outside_request_surface(self) -> None:
        """请求体携带 session_id/timeout/未知字段 → 400+EXCEPTION_201 且用例未执行
        （session_id 客户端声明即成为沙箱会话键——跨会话干扰面；timeout 全仓零消费点）。"""
        client, _, _, execution_service = _make_app()
        for payload in (
            {"input_data": {}, "session_id": "sess-123"},
            {"input_data": {}, "timeout": 120.0},
            {"input_data": {}, "confirmed_by": "x"},
        ):
            resp = client.post(f"/api/v1/tools/{_KNOWN_SLUG}/execute", json=payload)
            assert resp.status_code == 400, payload
            assert resp.json()["error"]["code"] == "EXCEPTION_201", payload
        execution_service.execute.assert_not_awaited()

    def test_execute_unknown_slug_returns_404_with_code_380(self) -> None:
        """未知 slug execute → 404+380（与 schema 端点同链）。"""
        client, _, _, _ = _make_app()
        resp = client.post(
            "/api/v1/tools/nonexistent-slug/execute",
            json={"input_data": {}},
        )
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_380"


class TestAuthContract:
    """认证契约（AC-3）。"""

    def test_no_auth_returns_401(self) -> None:
        """无 token → 401。"""
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.tool_execution import create_tool_execution_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_tool_execution_router())
        resp = TestClient(app).get(f"/api/v1/tools/{_KNOWN_SLUG}/schema")
        assert resp.status_code == 401


class TestAuthMiddleTierBranch:
    """三级 fallback 中间级分支覆盖（auth_service 参数注入形态——伞形覆盖补齐）。"""

    def test_auth_service_middle_tier_assembly(self) -> None:
        """auth_service 参数注入走 get_current_user_dependency 工厂（中间级分支）."""
        from unittest.mock import MagicMock

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.tool_execution import create_tool_execution_router

        auth_service = MagicMock()
        auth_service.verify_token = AsyncMock(return_value=_make_token())
        registry = MagicMock()
        registry.register_all.return_value = None
        registry.get_tool.return_value = _FakeTool()
        loader = AsyncMock()
        loader.load_sop.return_value = _FakeSopDocument()
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_tool_execution_router(tool_registry_service=registry, skill_loader=loader, auth_service=auth_service)
        )
        client = TestClient(app)
        resp = client.get("/api/v1/tools/ansoff-matrix/schema", headers={"Authorization": "Bearer any-token"})
        assert resp.status_code == 200, f"中间级认证应通过（实得 {resp.status_code}）"
        auth_service.verify_token.assert_awaited_once_with("any-token")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
