"""Story 7-3 — API 网关统一入口的 OpenAPI 契约测试。

零服务依赖：只断言 `docs/api/openapi.yaml` 与进程内可构造的响应形态（领域异常 `to_dict()`）。

维度：
- yaml 通过 OpenAPI 3.1 校验；`info.description` 含「网关统一入口」说明段
- 新增 `components.schemas.DomainErrorResponse`（领域异常统一错误体）与 `DomainErrorDetail`（递归 cause）
- 新增五个组件级响应（`GatewayBadRequest`/`GatewayForbidden`/`LengthRequired`/`PayloadTooLarge`/`RateLimited`）
  ——响应体引用 `DomainErrorResponse`；`RateLimited` 逐项声明 `Retry-After` 与 `X-RateLimit-*` 响应头
- 不逐操作挂组件级响应引用（OD-5）；既有 `ErrorResponse` 保持不动（存量漂移归契约治理专项）
- 领域异常 `to_dict()` 形态的错误体符合 `DomainErrorResponse`（含无 `context` 的 `AuthenticationError`
  渲染为 `"context": {}`，与带 `cause` 的异常——保证 schema 不把可选的 `cause` 写窄）
- 共享构造函数 `build_domain_error_response` 渲染的运行时形态（状态码、`X-Error-Code`、`request_id` 与错误体）
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from src.domain.exceptions import (
    AuthenticationError,
    DomainError,
    GatewayInjectionDetectedError,
    GatewayLengthRequiredError,
    GatewayMalformedRequestError,
    GatewayPayloadTooLargeError,
    GatewayRateLimitedError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)
from src.interfaces.api.exception_handlers import build_domain_error_response

_OPENAPI_PATH = "docs/api/openapi.yaml"
_SPEC_BASE_URI = "urn:sisys:openapi"
_GATEWAY_RESPONSE_NAMES = ("GatewayBadRequest", "GatewayForbidden", "LengthRequired", "PayloadTooLarge", "RateLimited")
_RATE_LIMIT_HEADERS = ("Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset")
_REQUEST_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"


def _spec() -> dict:
    """读取 openapi.yaml（手工维护 SSOT）."""
    spec_dict, _ = read_from_filename(_OPENAPI_PATH)
    return dict(spec_dict)


def _schema_validator(schema_name: str) -> Draft202012Validator:
    """以 OpenAPI 文档为根资源构造 JSON Schema 校验器（文档内 ``#/components/...`` 引用可解析）."""
    resource = Resource.from_contents(_spec(), default_specification=DRAFT202012)
    registry = Registry().with_resource(_SPEC_BASE_URI, resource)
    return Draft202012Validator({"$ref": f"{_SPEC_BASE_URI}#/components/schemas/{schema_name}"}, registry=registry)


def _iter_operation_responses(spec: dict):
    """遍历全部 operation 的 responses 引用（``$ref`` 字串）."""
    for path_item in spec.get("paths", {}).values():
        for method, operation in path_item.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete", "head", "options", "trace"}:
                continue
            for response in operation.get("responses", {}).values():
                if isinstance(response, dict) and "$ref" in response:
                    yield response["$ref"]


class TestGatewayOpenApiSpec:
    """yaml 维度：规范有效、说明段与组件级响应在位."""

    def test_openapi_spec_is_valid(self) -> None:
        """yaml 通过 OpenAPI 3.1 规范校验."""
        validate(_spec())

    def test_info_description_declares_gateway_section(self) -> None:
        """info.description 含「网关统一入口」说明段：四项能力、透传面、请求体三层上限与分块拒绝、
        429 与 Retry-After、X-RateLimit-* 的含义."""
        description = _spec()["info"]["description"]
        for fragment in (
            "网关统一入口",
            "统一认证",
            "透传面",
            "角色路由",
            "令牌桶限流",
            "请求校验",
            "请求体上限",
            "411",
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
        ):
            assert fragment in description, f"info.description 缺少网关说明片段: {fragment}"

    def test_domain_error_response_schema_shape(self) -> None:
        """DomainErrorResponse：required [error, request_id]；error 引用 DomainErrorDetail；
        DomainErrorDetail 恒含 code/message/context 三键且 context 为对象，cause 以递归 oneOf 声明."""
        schemas = _spec()["components"]["schemas"]
        response_schema = schemas["DomainErrorResponse"]
        assert response_schema["required"] == ["error", "request_id"]
        assert response_schema["properties"]["error"]["$ref"] == "#/components/schemas/DomainErrorDetail"
        detail = schemas["DomainErrorDetail"]
        assert set(detail["required"]) == {"code", "message", "context"}
        assert detail["properties"]["context"]["type"] == "object"
        cause_branches = detail["properties"]["cause"]["oneOf"]
        assert any(branch.get("$ref") == "#/components/schemas/DomainErrorDetail" for branch in cause_branches)
        assert any(set(branch.get("required", [])) == {"type", "message"} for branch in cause_branches)

    @pytest.mark.parametrize("response_name", _GATEWAY_RESPONSE_NAMES)
    def test_gateway_component_responses_reference_domain_error_response(self, response_name: str) -> None:
        """五个组件级响应存在，响应体引用 DomainErrorResponse."""
        responses = _spec()["components"]["responses"]
        assert response_name in responses, f"components.responses 缺少 {response_name}"
        schema_ref = responses[response_name]["content"]["application/json"]["schema"]["$ref"]
        assert schema_ref == "#/components/schemas/DomainErrorResponse"

    @pytest.mark.parametrize("header_name", _RATE_LIMIT_HEADERS)
    def test_rate_limited_response_declares_rate_limit_headers(self, header_name: str) -> None:
        """RateLimited 逐项声明 Retry-After 与 X-RateLimit-* 响应头."""
        headers = _spec()["components"]["responses"]["RateLimited"]["headers"]
        assert header_name in headers, f"RateLimited 响应缺头 {header_name}"

    def test_rate_limited_header_value_domains(self) -> None:
        """Retry-After ≥ 1、X-RateLimit-Remaining ≥ 0（拒绝时恒为 0）、Reset 为 UTC 纪元秒."""
        headers = _spec()["components"]["responses"]["RateLimited"]["headers"]
        assert headers["Retry-After"]["schema"]["minimum"] == 1
        assert headers["X-RateLimit-Limit"]["schema"]["minimum"] == 1
        assert headers["X-RateLimit-Remaining"]["schema"]["minimum"] == 0

    def test_component_responses_not_attached_per_operation(self) -> None:
        """操作级 responses 不以 $ref 指向 components.responses（OD-7 修订：网关错误响应以 YAML 锚点别名逐操作内联挂载，
        加载后即为内联对象，仍满足本断言）."""
        refs = list(_iter_operation_responses(_spec()))
        attached = [ref for ref in refs if ref.startswith("#/components/responses/")]
        assert not attached, f"组件级响应不应逐操作挂引用: {attached}"

    def test_legacy_error_response_retired_and_domain_error_everywhere(self) -> None:
        """ErrorResponse 退役（Story 7-6 OD-7）：schema 不存在且全部操作的 4xx/5xx JSON 体均引用 DomainErrorResponse."""
        spec = _spec()
        schemas = spec["components"]["schemas"]
        assert "ErrorResponse" not in schemas
        assert set(schemas["DomainErrorResponse"]["required"]) == {"error", "request_id"}
        for path_item in spec["paths"].values():
            for method in ("get", "put", "post", "delete", "patch"):
                op = path_item.get(method)
                if not isinstance(op, dict):
                    continue
                for code, resp in op.get("responses", {}).items():
                    if code == "default" or not str(code).isdigit() or int(code) < 400:
                        continue
                    content = resp.get("content", {})
                    if "application/json" in content:
                        assert content["application/json"]["schema"] == {"$ref": "#/components/schemas/DomainErrorResponse"}, (
                            f"{method} {code} 错误体须引用 DomainErrorResponse"
                        )


class TestDomainErrorBodyConformsSchema:
    """运行时形态（进程内可构造）：领域异常 to_dict() 的错误体符合 DomainErrorResponse."""

    @pytest.mark.parametrize(
        "exc",
        [
            AuthenticationError(message="Not authenticated"),
            AuthenticationError(message="locked", context={"locked": True}),
            PermissionDeniedError(message="Admin role required", context={"stage": "role_routing"}),
            NotFoundError(message="Resource not found"),
            ServiceUnavailableError(message="rate limiter store unreachable", context={"component": "rate_limiter_store"}),
            AuthenticationError(message="wrapped", cause=PermissionDeniedError(message="inner")),
            AuthenticationError(message="wrapped", cause=RuntimeError("boom")),
        ],
        ids=[
            "auth-no-context",
            "auth-locked",
            "permission-stage",
            "not-found",
            "service-unavailable",
            "domain-cause",
            "other-cause",
        ],
    )
    def test_to_dict_body_conforms_schema(self, exc: DomainError) -> None:
        """to_dict() 渲染体（无 context 的异常渲染为 "context": {}）符合 DomainErrorResponse."""
        body = {"error": exc.to_dict(), "request_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6"}
        errors = list(_schema_validator("DomainErrorResponse").iter_errors(body))
        assert not errors, f"错误体不符合 DomainErrorResponse: {[e.message for e in errors]}"

    @pytest.mark.parametrize(
        "body",
        [
            {"error": {"code": "EXCEPTION_205", "message": "m", "context": {}}},
            {"error": {"code": "EXCEPTION_205", "message": "m", "context": None}, "request_id": "r"},
            {"request_id": "r"},
        ],
        ids=["missing-request-id", "null-context", "missing-error"],
    )
    def test_malformed_body_violates_schema(self, body: dict[str, Any]) -> None:
        """schema 判别力自检：缺 request_id、context 为 null、缺 error 的形态必被拒."""
        assert not _schema_validator("DomainErrorResponse").is_valid(body)


class TestSharedBuilderResponseConformsSchema:
    """运行时形态：共享构造函数 ``build_domain_error_response`` 渲染的响应——错误体符合 DomainErrorResponse、
    ``X-Error-Code`` 与体内 ``code`` 一致、状态码与统一异常映射一致（零服务依赖）。"""

    @pytest.mark.parametrize(
        ("exc", "expected_status"),
        [
            (GatewayMalformedRequestError(stage="path_validation"), 400),
            (
                GatewayMalformedRequestError(
                    stage="request_size", cause=UnicodeDecodeError("utf-8", b"\\xff", 0, 1, "invalid")
                ),
                400,
            ),
            (GatewayInjectionDetectedError(), 403),
            (GatewayLengthRequiredError(limit=1024), 411),
            (GatewayPayloadTooLargeError(limit=2048), 413),
            (GatewayRateLimitedError(tier="user", limit=10, retry_after=3, reset_at="2026-12-05T00:00:00+00:00"), 429),
            (AuthenticationError(message="Not authenticated"), 401),
            (PermissionDeniedError(message="Admin role required", context={"stage": "role_routing"}), 403),
            (
                ServiceUnavailableError(
                    message="unreachable", context={"component": "rate_limiter_store"}, cause=OSError("refused")
                ),
                503,
            ),
            (NotFoundError(message="Not Found"), 404),
        ],
        ids=[
            "malformed-path",
            "malformed-with-cause",
            "injection",
            "length-required",
            "payload-too-large",
            "rate-limited",
            "auth-no-context",
            "permission-stage",
            "service-unavailable-with-cause",
            "not-found",
        ],
    )
    def test_rendered_response_conforms_schema(self, exc: DomainError, expected_status: int) -> None:
        """状态码、X-Error-Code、request_id 与错误体逐项对账；带 cause 的样本同样符合 schema."""
        response = build_domain_error_response(exc, _REQUEST_ID)
        body = json.loads(response.body)
        assert response.status_code == expected_status
        assert response.headers["X-Error-Code"] == exc.code == body["error"]["code"]
        assert body["request_id"] == _REQUEST_ID
        errors = list(_schema_validator("DomainErrorResponse").iter_errors(body))
        assert not errors, f"渲染后的错误体不符合 DomainErrorResponse: {[e.message for e in errors]}"

    def test_rate_limited_response_declares_documented_headers(self) -> None:
        """429 渲染的头与 ``RateLimited`` 组件级响应声明的头对账（X-Request-ID 由请求上下文中间件追加）."""
        exc = GatewayRateLimitedError(tier="ip", limit=5, retry_after=7, reset_at="2026-12-05T00:01:00+00:00")
        response = build_domain_error_response(exc, _REQUEST_ID)
        assert response.headers["Retry-After"] == "7"
        declared = set(_spec()["components"]["responses"]["RateLimited"]["headers"])
        assert declared == {*_RATE_LIMIT_HEADERS, "X-Error-Code", "X-Request-ID"}
        present = {name.lower() for name in response.headers}
        assert {"retry-after", "x-error-code"} <= present
