"""Story 7-6 — 运行时 OpenAPI 集中生成器与共享错误模型单测（W-05）。

以最小真实 ``FastAPI`` 探针应用（受保护 / 透传 / ``logout`` / 豁免 / ``metrics`` / 业务 422 / multipart）验证
``build_openapi_schema(app)``：``title`` / ``version`` / ``openapi`` / ``servers``；安全方案键集合 == ``{"Bearer"}``；
零 ``HTTPValidationError`` / ``ValidationError`` / ``ErrorResponse`` 且业务 ``422 DomainErrorResponse`` 保留；
``POST /auth/logout`` 强制 ``security: []``；领域 ``GatewayRouteTable`` 驱动错误响应；碰撞类名与 ``Body_*`` 消歧；
``DomainErrorDetail`` 递归模型五项硬契约（独立 ``model_json_schema()`` 无 ``KeyError``、零 ``$defs`` 残留、
``cause`` 两分支 ``oneOf``、裸 ``model_dump()`` 被拒绝、零 ``-Input`` / ``-Output``）。

Author: SISYS Team
"""

from __future__ import annotations

import importlib
import json
from typing import Any, cast

import jsonschema
import pydantic
import pytest
from fastapi import Depends, FastAPI, File, UploadFile
from fastapi.responses import PlainTextResponse
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012


@pytest.fixture
def schema_module() -> Any:
    """延迟加载 ``src.interfaces.api.openapi_schema``。"""
    return importlib.import_module("src.interfaces.api.openapi_schema")


@pytest.fixture
def models() -> Any:
    """延迟加载 ``src.interfaces.api.shared_models``。"""
    return importlib.import_module("src.interfaces.api.shared_models")


class _Probe(BaseModel):
    name: str


# 碰撞样本：经 create_model 伪装模块名，复现运行时 src__interfaces__api__audit__ArchiveRequest 形态的全限定名
_AuditArchiveRequest = pydantic.create_model("ArchiveRequest", __module__="src.interfaces.api.audit", q=(str, ...))
_StrategicArchiveRequest = pydantic.create_model(
    "ArchiveRequest", __module__="src.interfaces.api.strategic_archive", depth=(int, ...)
)
_AuditArchiveResponse = pydantic.create_model("ArchiveResponse", __module__="src.interfaces.api.audit", ok=(bool, ...))
_StrategicArchiveResponse = pydantic.create_model(
    "ArchiveResponse", __module__="src.interfaces.api.strategic_archive", entry_id=(str, ...)
)


def _probe_app() -> FastAPI:
    """最小探针应用：覆盖受保护 / 透传 / 豁免 / metrics / 业务 422 / multipart 与同名模型碰撞。"""
    from src.interfaces.api.shared_models import DomainErrorResponse

    oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)
    app = FastAPI()

    @app.post(
        "/api/v1/audit/archive",
        response_model=_AuditArchiveResponse,
        operation_id="archiveAuditLogs",
    )
    async def _audit_archive(payload: _AuditArchiveRequest) -> _AuditArchiveResponse:
        return _AuditArchiveResponse(ok=True)

    @app.post("/api/v1/archive/archive", response_model=_StrategicArchiveResponse, operation_id="archivePlan")
    async def _archive_plan(payload: _StrategicArchiveRequest) -> Any:
        return _StrategicArchiveResponse(entry_id="e1")

    @app.post("/api/v1/auth/logout", status_code=204, response_model=None, operation_id="logout")
    async def _logout(token: str = Depends(oauth2)) -> None:
        return None

    @app.get(
        "/api/v1/roles/{role_id}",
        operation_id="getRole",
        responses={404: {"model": DomainErrorResponse, "description": "角色不存在"}},
    )
    async def _role(role_id: str, token: str = Depends(oauth2)) -> dict[str, str]:
        return {"role": role_id}

    @app.delete(
        "/api/v1/roles/{role_id}",
        status_code=204,
        response_model=None,
        operation_id="deleteRole",
        responses={422: {"model": DomainErrorResponse, "description": "系统角色"}},
    )
    async def _delete_role(role_id: str, token: str = Depends(oauth2)) -> None:
        return None

    @app.get("/api/v1/system/health", operation_id="getSystemHealth")
    async def _health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get(
        "/api/v1/system/metrics",
        response_class=PlainTextResponse,
        operation_id="getSystemMetrics",
        responses={500: {"description": "指标采集失败", "content": {"text/plain": {"schema": {"type": "string"}}}}},
    )
    async def _metrics() -> PlainTextResponse:
        return PlainTextResponse("# metrics")

    @app.post("/api/v1/documents", operation_id="uploadDocument")
    async def _upload(file: UploadFile = File(...), token: str = Depends(oauth2)) -> dict[str, str]:
        return {"name": file.filename or ""}

    @app.post(
        "/api/v1/tools/{tool_id}/rollback",
        operation_id="rollbackToolVersion",
        responses={409: {"model": DomainErrorResponse, "description": "状态冲突"}},
    )
    async def _rollback(tool_id: str, token: str = Depends(oauth2)) -> dict[str, str]:
        return {"ok": tool_id}

    @app.get("/api/v1/tools/{slug}/schema", response_model=_Probe, operation_id="getToolSchema")
    async def _schema(slug: str, token: str = Depends(oauth2)) -> _Probe:
        return _Probe(name=slug)

    return app


def _build(schema_module: Any) -> dict[str, Any]:
    return cast(dict[str, Any], schema_module.build_openapi_schema(_probe_app()))


class TestRuntimeOpenApiSchema:
    """W-05：集中式 OpenAPI 生成器。"""

    def test_identity_servers_and_version(self, schema_module: Any) -> None:
        """``title == sisys API`` / ``version == 0.1.0`` / ``openapi == 3.1.0`` / ``servers[0].url`` 本地地址。"""
        doc = _build(schema_module)
        assert doc["info"]["title"] == "sisys API"
        assert doc["info"]["version"] == "0.1.0"
        assert doc["openapi"] == "3.1.0"
        assert doc["servers"] == [{"url": "http://localhost:8000", "description": "Local development server"}]

    def test_single_bearer_scheme_and_security_declarations(self, schema_module: Any) -> None:
        """安全方案仅 ``Bearer``；``logout`` 强制 ``security: []``；受保护操作 ``[{Bearer: []}]``；透传 ``[]``。"""
        doc = _build(schema_module)
        schemes = doc["components"]["securitySchemes"]
        assert set(schemes) == {"Bearer"}
        assert (schemes["Bearer"]["type"], schemes["Bearer"]["scheme"], schemes["Bearer"]["bearerFormat"]) == (
            "http",
            "bearer",
            "JWT",
        )
        paths = doc["paths"]
        assert paths["/api/v1/auth/logout"]["post"].get("security") == []
        assert paths["/api/v1/system/health"]["get"].get("security") == []
        assert paths["/api/v1/system/metrics"]["get"].get("security") == []
        assert paths["/api/v1/roles/{role_id}"]["get"]["security"] == [{"Bearer": []}]
        assert paths["/api/v1/audit/archive"]["post"]["security"] == [{"Bearer": []}]

    def test_automatic_422_stripped_but_business_422_kept(self, schema_module: Any) -> None:
        """零 ``HTTPValidationError`` 自动 422 与 ``ValidationError`` schema；显式业务 ``422 DomainErrorResponse`` 保留。"""
        doc = _build(schema_module)
        schemas = doc["components"]["schemas"]
        assert not ({"HTTPValidationError", "ValidationError", "ErrorResponse"} & set(schemas))
        delete_role = doc["paths"]["/api/v1/roles/{role_id}"]["delete"]
        assert "422" in delete_role["responses"]
        assert delete_role["responses"]["422"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/DomainErrorResponse"
        }
        for path_item in doc["paths"].values():
            for operation in path_item.values():
                for response in operation.get("responses", {}).values():
                    text = json.dumps(response)
                    assert "HTTPValidationError" not in text

    def test_gateway_error_responses_driven_by_route_table(self, schema_module: Any) -> None:
        """网关错误响应按 ``GatewayRouteTable`` 注入：受保护 401、非豁免 403/411/413/429、health 无、metrics 仅 403。"""
        doc = _build(schema_module)
        paths = doc["paths"]
        domain_ref = {"$ref": "#/components/schemas/DomainErrorResponse"}

        def _codes(operation: dict[str, Any]) -> set[int]:
            return {int(code) for code, resp in operation["responses"].items() if code.isdigit() and int(code) >= 400}

        role = paths["/api/v1/roles/{role_id}"]["get"]
        assert _codes(role) == {400, 401, 403, 404, 411, 413, 429}
        for code in (400, 401, 403, 411, 413, 429):
            assert role["responses"][str(code)]["content"]["application/json"]["schema"] == domain_ref
        health = paths["/api/v1/system/health"]["get"]
        assert _codes(health) == {400}
        metrics = paths["/api/v1/system/metrics"]["get"]
        assert _codes(metrics) == {400, 403, 500}
        assert metrics["responses"]["500"]["content"] == {"text/plain": {"schema": {"type": "string"}}}
        logout = paths["/api/v1/auth/logout"]["post"]
        assert _codes(logout) == {400, 403, 411, 413, 429}
        rollback = paths["/api/v1/tools/{tool_id}/rollback"]["post"]
        assert _codes(rollback) == {400, 401, 403, 409, 411, 413, 429}
        assert rollback["responses"]["409"]["content"]["application/json"]["schema"] == domain_ref

    def test_collision_names_and_body_schemas_renamed(self, schema_module: Any) -> None:
        """同名碰撞（两处 ``AuditArchiveRequest``）与 ``Body_*`` 自动名统一映射为规范名并同步全部 ``$ref``。"""
        doc = _build(schema_module)
        schemas = doc["components"]["schemas"]
        assert not [name for name in schemas if name.startswith(("src__", "Body_"))], sorted(schemas)
        audit = doc["paths"]["/api/v1/audit/archive"]["post"]
        assert audit["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith("/AuditArchiveRequest")
        assert audit["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/AuditArchiveResponse")
        strategic = doc["paths"]["/api/v1/archive/archive"]["post"]
        assert strategic["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith("/StrategicArchiveRequest")
        assert strategic["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
            "/StrategicArchiveResponse"
        )
        upload = doc["paths"]["/api/v1/documents"]["post"]
        multipart = upload["requestBody"]["content"]["multipart/form-data"]["schema"]
        assert multipart["$ref"].endswith("/DocumentUploadMultipartRequest")
        assert "DocumentUploadMultipartRequest" in schemas

    def test_domain_error_models_present_without_duplex_suffix(self, schema_module: Any) -> None:
        """两个错误模型平铺于 ``components.schemas``：零 ``$defs``、零孤立 ``DomainErrorCause``、零 ``-Input``/``-Output``。"""
        doc = _build(schema_module)
        schemas = doc["components"]["schemas"]
        assert {"DomainErrorResponse", "DomainErrorDetail"} <= set(schemas)
        assert "DomainErrorCause" not in schemas
        assert "$defs" not in schemas
        assert "$defs" not in schemas["DomainErrorResponse"]
        assert not [name for name in schemas if name.endswith(("-Input", "-Output"))]
        assert schemas["DomainErrorResponse"]["required"] == ["error", "request_id"]
        assert schemas["DomainErrorResponse"]["properties"]["error"] == {"$ref": "#/components/schemas/DomainErrorDetail"}

    def test_cause_is_two_branch_one_of_without_null_or_default(self, schema_module: Any) -> None:
        """``cause``：``oneOf [$self, {type, message}]``，无 ``null`` 与 ``default``，第二分支必填 ``type``/``message``。"""
        detail = _build(schema_module)["components"]["schemas"]["DomainErrorDetail"]
        cause = detail["properties"]["cause"]
        assert set(cause) == {"description", "oneOf"}
        assert len(cause["oneOf"]) == 2
        assert cause["oneOf"][0] == {"$ref": "#/components/schemas/DomainErrorDetail"}
        second = cause["oneOf"][1]
        assert second["required"] == ["type", "message"]
        assert set(second["properties"]) == {"type", "message"}
        assert "additionalProperties" not in second

    def test_build_is_idempotent_and_does_not_mutate_app(self, schema_module: Any) -> None:
        """两次构建逐字节相等且不修改应用路由 ``responses``。"""
        app = _probe_app()
        first = schema_module.build_openapi_schema(app)
        second = schema_module.build_openapi_schema(app)
        assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
        route = next(r for r in app.routes if getattr(r, "path", None) == "/api/v1/roles/{role_id}")
        assert set(getattr(route, "responses", {})) == {404}, "生成器不得修改路由对象的 responses"

    def test_create_app_openapi_matches_generator(self, schema_module: Any) -> None:
        """真实 ``create_app()`` 的 ``app.openapi()`` 与生成器产出一致（挂接 ``functools.partial`` 缓存契约）。"""
        import os

        if len(os.environ.get("JWT_SECRET_KEY", "")) < 32:
            os.environ["JWT_SECRET_KEY"] = "sisys-openapi-schema-unit-test-secret-min-32-chars"  # pragma: allowlist secret
        from src.entrypoints.api_app import create_app

        app = create_app()
        assert app.openapi() == schema_module.build_openapi_schema(app)
        assert app.openapi() is app.openapi()

    def test_create_app_twice_yields_identical_schema(self, schema_module: Any) -> None:
        """``create_app()`` 多次调用互不串扰：两个应用实例的 ``openapi()`` 逐字节相等（组合根重复装配不污染文档）。"""
        import os

        if len(os.environ.get("JWT_SECRET_KEY", "")) < 32:
            os.environ["JWT_SECRET_KEY"] = "sisys-openapi-schema-unit-test-secret-min-32-chars"  # pragma: allowlist secret
        from src.entrypoints.api_app import create_app

        first = create_app().openapi()
        second = create_app().openapi()

        assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
        assert second == schema_module.build_openapi_schema(create_app())


class TestDomainErrorDetailModel:
    """``DomainErrorDetail`` 递归模型五项硬契约（三态 ``model_dump``）。"""

    def test_standalone_json_schema_has_no_key_error(self, models: Any) -> None:
        """① 独立 ``DomainErrorResponse.model_json_schema()`` 含 ``#/$defs/DomainErrorDetail`` 自引用且无 ``KeyError``。"""
        schema = models.DomainErrorResponse.model_json_schema()
        assert "DomainErrorDetail" in schema["$defs"]
        assert schema["$defs"]["DomainErrorDetail"]["properties"]["cause"]["oneOf"][0]["$ref"] == "#/$defs/DomainErrorDetail"

    def test_three_state_dump_against_schema(self, models: Any) -> None:
        """② 三态 ``model_dump(exclude_none=True)`` 均通过 2020-12 校验；③ 裸 ``model_dump()`` 被 schema 拒绝。"""
        schema = models.DomainErrorResponse.model_json_schema()
        validator = jsonschema.Draft202012Validator(schema)
        detail = models.DomainErrorDetail(code="EXCEPTION_201", message="bad", context={"field": "x"})
        validator.validate(models.DomainErrorResponse(error=detail, request_id="r1").model_dump(exclude_none=True))
        nested = models.DomainErrorDetail(code="EXCEPTION_000", message="root", context={}, cause=detail)
        validator.validate(models.DomainErrorResponse(error=nested, request_id="r2").model_dump(exclude_none=True))
        dict_cause = models.DomainErrorDetail(
            code="EXCEPTION_999", message="x", context={}, cause={"type": "RuntimeError", "message": "boom"}
        )
        validator.validate(models.DomainErrorResponse(error=dict_cause, request_id="r3").model_dump(exclude_none=True))
        raw = models.DomainErrorResponse(error=detail, request_id="r4").model_dump()
        assert not validator.is_valid(raw), "裸 model_dump() 的 cause=None 应被无 null 的 oneOf 拒绝"

    def test_error_body_matches_static_contract(self, models: Any) -> None:
        """运行时 ``DomainErrorDetail`` 序列化形态与静态规范 ``DomainErrorDetail`` 一致（JSON Schema 2020-12 校验）。"""
        import yaml

        static = yaml.safe_load(open("docs/api/openapi.yaml", encoding="utf-8"))
        registry = Registry().with_resource("urn:sisys:main", Resource.from_contents(static, default_specification=DRAFT202012))
        validator = jsonschema.Draft202012Validator(
            {"$ref": "urn:sisys:main#/components/schemas/DomainErrorResponse"}, registry=registry
        )
        detail = models.DomainErrorDetail(
            code="EXCEPTION_205",
            message="未认证",
            context={},
            cause=models.DomainErrorDetail(code="EXCEPTION_000", message="root", context={"k": "v"}),
        )
        validator.validate(models.DomainErrorResponse(error=detail, request_id="req-1").model_dump(exclude_none=True))

    def test_context_is_required(self, models: Any) -> None:
        """``context`` 无默认值（必填）。"""
        assert models.DomainErrorDetail.model_fields["context"].is_required()
        with pytest.raises(Exception):
            models.DomainErrorDetail(**cast(dict[str, Any], {"code": "x", "message": "y"}))

    def test_legacy_error_response_retired(self, models: Any) -> None:
        """遗留 ``ErrorResponse(detail: str)`` 退役删除。"""
        assert not hasattr(models, "ErrorResponse")
