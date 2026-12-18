"""AC-2 运行时 Schema 真实化与「运行时 ↔ 静态」双向零漂移门禁（Story 7-6）。

对账器 ``tests/contracts/_openapi_reconcile.py`` 按「归一化真源表」递归对账 ``docs/api/openapi.yaml`` 与
``create_app().openapi()``：先核对双方 ``servers[0]`` 的 ``(scheme, netloc)``，再以有效路径建立双向映射。
运行时应用经 ``_schemathesis_runtime.contract_runtime``（全量 Resolver 快照 + 7 步逆序 teardown）构造。

Author: SISYS Team
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from tests.contracts import _openapi_reconcile as reconcile
from tests.contracts._schemathesis_runtime import (
    TINY_RATE_LIMITS,
    contract_runtime,
    domain_error_validator,
    issue_admin_token,
    no_lifespan_asgi,
    service_reachable,
)
from tests.contracts.test_api_contract_openapi_conformance import (
    _API_PREFIX,
    _PENDING_OPERATION_IDS,
    _RUNTIME_OPERATION_IDS,
)

pytestmark = pytest.mark.xdist_group("api-contract-drift")


@pytest.fixture(scope="module")
def static_spec() -> dict[str, Any]:
    """静态规范（模块级加载一次）。"""
    return reconcile.load_static_spec()


@pytest.fixture(scope="module")
def runtime() -> Any:
    """契约运行态（真实 ``create_app()`` + 持久传输 + 全量快照）。"""
    with contract_runtime() as ctx:
        yield ctx


@pytest.fixture(scope="module")
def runtime_spec(runtime: Any) -> dict[str, Any]:
    """运行时 OpenAPI 文档。"""
    return copy.deepcopy(runtime.app.openapi())


def _mini_pair() -> tuple[dict[str, Any], dict[str, Any]]:
    """构造最小静态/运行时文档对（对账器自检夹具）。"""
    static_doc = {
        "openapi": "3.1.0",
        "info": {"title": "sisys API", "version": "0.1.0"},
        "servers": [{"url": "http://localhost:8000/api/v1"}],
        "paths": {
            "/roles/{role_id}": {
                "parameters": [
                    {"name": "role_id", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}
                ],
                "get": {
                    "operationId": "getRole",
                    "tags": ["roles"],
                    "security": [{"Bearer": []}],
                    "parameters": [
                        {
                            "name": "verbose",
                            "in": "query",
                            "required": False,
                            "schema": {"type": ["boolean", "null"], "default": True},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Role"}}},
                        },
                        "204": {"description": "no content"},
                        "404": {
                            "description": "x",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/DomainErrorResponse"}}},
                        },
                    },
                },
                "post": {
                    "operationId": "updateRole",
                    "tags": ["roles"],
                    "security": [{"Bearer": []}],
                    "requestBody": {
                        "required": False,
                        "content": {
                            "application/json": {"schema": {"anyOf": [{"$ref": "#/components/schemas/Role"}, {"type": "null"}]}}
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Role"}}},
                        }
                    },
                },
            }
        },
        "components": {
            "securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"}},
            "schemas": {
                "Role": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {
                        "id": {"type": "string", "format": "uuid"},
                        "flags": {"type": "object", "additionalProperties": {"type": "string"}},
                        "nested": {"$ref": "#/components/schemas/Role"},
                    },
                },
                "DomainErrorResponse": {
                    "type": "object",
                    "required": ["error", "request_id"],
                    "properties": {
                        "error": {"$ref": "#/components/schemas/DomainErrorDetail"},
                        "request_id": {"type": "string"},
                    },
                },
                "DomainErrorDetail": {
                    "type": "object",
                    "required": ["code"],
                    "properties": {
                        "code": {"type": "string"},
                        "cause": {
                            "oneOf": [
                                {"$ref": "#/components/schemas/DomainErrorDetail"},
                                {
                                    "type": "object",
                                    "required": ["type", "message"],
                                    "properties": {"type": {"type": "string"}, "message": {"type": "string"}},
                                },
                            ]
                        },
                    },
                },
            },
        },
    }
    runtime_doc = {
        "openapi": "3.1.0",
        "info": {"title": "sisys API", "version": "0.1.0"},
        "servers": [{"url": "http://localhost:8000"}],
        "paths": {
            "/api/v1/roles/{role_id}": {
                "parameters": [
                    {"name": "role_id", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}
                ],
                "get": {
                    "operationId": "getRole",
                    "tags": ["roles"],
                    "security": [{"Bearer": []}],
                    "parameters": [
                        {"name": "role_id", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}},
                        {
                            "name": "verbose",
                            "in": "query",
                            "required": False,
                            "schema": {"anyOf": [{"type": "boolean"}, {"type": "null"}], "default": 1.0},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Role"}}},
                        },
                        "204": {"description": "no content"},
                        "404": {
                            "description": "x",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/DomainErrorResponse"}}},
                        },
                    },
                },
                "post": {
                    "operationId": "updateRole",
                    "tags": ["roles"],
                    "security": [{"Bearer": []}],
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"anyOf": [{"$ref": "#/components/schemas/Role"}, {"type": "null"}]}}
                        }
                    },
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Role"}}},
                        }
                    },
                },
            }
        },
        "components": {
            "securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"}},
            "schemas": {
                "Role": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {
                        "id": {"type": "string", "format": "uuid"},
                        "flags": {"type": "object", "additionalProperties": {"type": "string"}},
                        "nested": {"allOf": [{"$ref": "#/components/schemas/Role"}]},
                    },
                },
                "DomainErrorResponse": {
                    "type": "object",
                    "required": ["error", "request_id"],
                    "properties": {
                        "error": {"$ref": "#/components/schemas/DomainErrorDetail"},
                        "request_id": {"type": "string"},
                    },
                },
                "DomainErrorDetail": {
                    "type": "object",
                    "required": ["code"],
                    "properties": {
                        "code": {"type": "string"},
                        "cause": {
                            "oneOf": [
                                {"$ref": "#/components/schemas/DomainErrorDetail"},
                                {
                                    "type": "object",
                                    "required": ["type", "message"],
                                    "properties": {"type": {"type": "string"}, "message": {"type": "string"}},
                                },
                            ]
                        },
                    },
                },
            },
        },
    }
    return static_doc, runtime_doc


class TestRuntimeSpecIdentity:
    """运行时 OpenAPI 元信息、安全方案与 schema 命名空间（AC-2 验证标准）。"""

    def test_info_and_version(self, runtime_spec: dict[str, Any]) -> None:
        """``title == sisys API`` / ``version == 0.1.0`` / ``openapi == 3.1.0``。"""
        assert runtime_spec["info"]["title"] == "sisys API"
        assert runtime_spec["info"]["version"] == "0.1.0"
        assert runtime_spec["openapi"] == "3.1.0"
        assert reconcile.server_origin(runtime_spec) == ("http", "localhost:8000")

    def test_single_bearer_scheme(self, runtime_spec: dict[str, Any]) -> None:
        """安全方案键集合 == {"Bearer"}。"""
        assert set(runtime_spec["components"]["securitySchemes"]) == {"Bearer"}

    def test_schema_namespace(self, runtime_spec: dict[str, Any]) -> None:
        """含 DomainErrorResponse 与 DomainErrorDetail；零框架校验错误模型与孤立 DomainErrorCause。"""
        schemas = runtime_spec["components"]["schemas"]
        assert {"DomainErrorResponse", "DomainErrorDetail"} <= set(schemas)
        assert not ({"HTTPValidationError", "ValidationError", "ErrorResponse", "DomainErrorCause"} & set(schemas))
        assert not [name for name in schemas if name.endswith(("-Input", "-Output"))]
        assert not [name for name in schemas if name.startswith("src__")], [n for n in schemas if n.startswith("src__")]
        assert not [name for name in schemas if name.startswith("Body_")], [n for n in schemas if n.startswith("Body_")]

    def test_domain_error_detail_schema_shape(self, runtime_spec: dict[str, Any]) -> None:
        """DomainErrorDetail.cause 为无 null、无 default 的两分支 oneOf；无 $defs 残留。"""
        detail = runtime_spec["components"]["schemas"]["DomainErrorDetail"]
        assert set(detail["required"]) == {"code", "message", "context"}
        cause = detail["properties"]["cause"]["oneOf"]
        assert len(cause) == 2
        assert cause[0] == {"$ref": "#/components/schemas/DomainErrorDetail"}
        assert cause[1]["required"] == ["type", "message"]
        assert "default" not in detail["properties"]["cause"]
        assert {"type": "object"} not in [branch for branch in cause if "type" in branch and len(branch) == 1]
        assert "$defs" not in runtime_spec["components"]

    def test_no_automatic_422_validation_error_anywhere(self, runtime_spec: dict[str, Any]) -> None:
        """全部操作零引用 HTTPValidationError 的自动 422；显式业务 422 保留。"""
        business_422 = 0
        for method, path, operation in reconcile.iter_operations(runtime_spec):
            response_422 = (operation.get("responses") or {}).get("422")
            if response_422 is None:
                continue
            schema = (((response_422 or {}).get("content") or {}).get("application/json") or {}).get("schema") or {}
            assert "HTTPValidationError" not in str(schema), f"{method} {path} 残留自动 422"
            business_422 += 1
        assert business_422 >= 3, "显式业务 422（deleteRole / layered 等）应保留"
        assert not [
            ref
            for _, _, op in reconcile.iter_operations(runtime_spec)
            for ref in reconcile.iter_refs(op)
            if "HTTPValidationError" in ref
        ]


class TestRuntimeStaticZeroDrift:
    """双向零漂移门禁：静态操作集（去白名单）== 运行时操作集，全维度逐一相等。"""

    def test_bidirectional_zero_drift(self, static_spec: dict[str, Any], runtime_spec: dict[str, Any]) -> None:
        """对账器差集为空。"""
        diffs = reconcile.diff_specs(static_spec, runtime_spec)
        assert diffs == [], f"运行时 ↔ 静态漂移 {len(diffs)} 项:\n" + "\n".join(diffs[:40])

    def test_operation_sets_equal(self, static_spec: dict[str, Any], runtime_spec: dict[str, Any]) -> None:
        """静态（去白名单）72 操作 == 运行时 72 操作且全部具备 operationId 并逐操作相等。"""
        base_path = reconcile.server_path(static_spec)
        static_ops = reconcile.operation_map(static_spec, base_path=base_path, exclude_pending=True)
        runtime_ops = reconcile.operation_map(runtime_spec)
        assert set(static_ops) == set(runtime_ops)
        assert len(static_ops) == 72
        for key, static_op in static_ops.items():
            assert static_op.get("operationId") == runtime_ops[key].get("operationId"), key
            assert static_op.get("operationId") in set(_RUNTIME_OPERATION_IDS.values())

    def test_pending_whitelist_frozen_and_absent_at_runtime(
        self, static_spec: dict[str, Any], runtime: Any, runtime_spec: dict[str, Any]
    ) -> None:
        """静态白名单 == 冻结 11 项；映射有效路径后运行时路由表与 OpenAPI 文档零命中。"""
        from fastapi.routing import APIRoute

        pending = reconcile.pending_operations(static_spec)
        assert pending == set(_PENDING_OPERATION_IDS.values())
        base_path = reconcile.server_path(static_spec)
        runtime_paths = {path for _, path, _ in reconcile.iter_operations(runtime_spec)}
        route_paths = {
            route.path for route in runtime.app.routes if isinstance(route, APIRoute) and route.path.startswith(_API_PREFIX)
        }
        assert route_paths == runtime_paths
        for method, path_key in _PENDING_OPERATION_IDS:
            assert f"{base_path}{path_key}" not in runtime_paths, f"待实现操作 {method} {path_key} 已挂载但未移出白名单"
            assert f"{base_path}{path_key}" not in route_paths

    def test_x_input_output_and_collision_names_absent(self, static_spec: dict[str, Any], runtime_spec: dict[str, Any]) -> None:
        """碰撞类名（AuditArchive*/StrategicArchive*）经生成器映射为规范名；运行时 schema 全部存在于静态，
        静态多出者仅为待实现操作（白名单）独占引用的 schema。"""
        from tests.contracts.test_api_contract_openapi_conformance import _PENDING_OPERATION_IDS

        static_names = reconcile.schema_names(static_spec)
        assert reconcile.schema_names(runtime_spec) <= static_names
        pending_only = static_names - reconcile.schema_names(runtime_spec)
        referenced_by_pending: set[str] = set()
        queue = [static_spec["paths"][key] for key in {key for _, key in _PENDING_OPERATION_IDS}]
        while queue:
            node = queue.pop()
            for ref in reconcile.iter_refs(node):
                if ref.startswith("#/components/schemas/"):
                    name = ref.rsplit("/", 1)[-1]
                    if name not in referenced_by_pending:
                        referenced_by_pending.add(name)
                        queue.append(static_spec["components"]["schemas"][name])
        assert pending_only <= referenced_by_pending, sorted(pending_only - referenced_by_pending)


def _assert_valid(validator: Any, instance: Any) -> None:
    """断言实例通过 JSON Schema 校验（失败时附错误明细）。"""
    errors = [f"{'/'.join(str(p) for p in error.absolute_path)}: {error.message}" for error in validator.iter_errors(instance)]
    assert errors == [], f"响应体不符合 DomainErrorResponse: {errors}"


class TestReconcilerSelfCheck:
    """对账器判别力：≥ 12 类正负样本（内存副本注入 → 必报；还原 → 零差）。"""

    def test_equivalent_forms_produce_zero_drift(self) -> None:
        """等价归一：可空形态 / 单元素 allOf / requestBody.required 省略 / default 数值等价 / 环占位。"""
        static_doc, runtime_doc = _mini_pair()
        assert reconcile.diff_specs(static_doc, runtime_doc) == []

    @pytest.mark.parametrize(
        ("label", "mutate", "fragment"),
        [
            (
                "operationId",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"].__setitem__("operationId", "getRoleX"),
                "operationId",
            ),
            (
                "add-method",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"].__setitem__(
                    "delete", {"operationId": "deleteRole", "responses": {"204": {"description": "n"}}}
                ),
                "only in runtime",
            ),
            ("remove-method", lambda d: d["paths"]["/api/v1/roles/{role_id}"].pop("post"), "only in static"),
            ("required", lambda d: d["components"]["schemas"]["Role"]["required"].append("flags"), "200 response"),
            (
                "field-type",
                lambda d: d["components"]["schemas"]["Role"]["properties"]["id"].__setitem__("type", "integer"),
                "200 response",
            ),
            (
                "nullable-form",
                lambda d: d["components"]["schemas"]["Role"]["properties"]["id"].__setitem__("type", ["string", "null"]),
                "200 response",
            ),
            (
                "format",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"]["parameters"][0]["schema"].pop("format"),
                "parameter path.role_id",
            ),
            (
                "add-parameter",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"]["parameters"].append(
                    {"name": "extra", "in": "query", "schema": {"type": "string"}}
                ),
                "parameters:",
            ),
            ("remove-parameter", lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"]["parameters"].pop(1), "parameters:"),
            (
                "security-scheme",
                lambda d: d["components"]["securitySchemes"].__setitem__(
                    "BearerAuth", d["components"]["securitySchemes"].pop("Bearer")
                ),
                "securitySchemes",
            ),
            (
                "request-body-required",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["post"]["requestBody"].__setitem__("required", True),
                "requestBody.required",
            ),
            (
                "request-body-structure",
                lambda d: d["components"]["schemas"]["Role"]["properties"].pop("flags"),
                "requestBody application/json schema",
            ),
            (
                "success-status",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"]["responses"].__setitem__(
                    "201", d["paths"]["/api/v1/roles/{role_id}"]["get"]["responses"].pop("200")
                ),
                "2xx statuses",
            ),
            (
                "error-body-ref",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"]["responses"]["404"]["content"]["application/json"][
                    "schema"
                ].__setitem__("$ref", "#/components/schemas/Role"),
                "404 error schema",
            ),
            ("tags", lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"]["tags"].append("extra"), "tags:"),
            ("info-version", lambda d: d["info"].__setitem__("version", "0.2.0"), "info.version"),
            (
                "204-with-content",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"]["responses"]["204"].__setitem__(
                    "content", {"application/json": {"schema": {"type": "string"}}}
                ),
                "204 response",
            ),
            (
                "security-declaration",
                lambda d: d["paths"]["/api/v1/roles/{role_id}"]["get"].__setitem__("security", []),
                "security:",
            ),
            (
                "additionalProperties",
                lambda d: d["components"]["schemas"]["Role"]["properties"]["flags"].__setitem__("additionalProperties", False),
                "200 response",
            ),
        ],
    )
    def test_injected_mutations_are_reported_and_revert_clean(self, label: str, mutate: Any, fragment: str) -> None:
        """注入漂移 → 对账器报含片段的明细；还原后零差。"""
        static_doc, runtime_doc = _mini_pair()
        pristine = copy.deepcopy(runtime_doc)
        mutate(runtime_doc)
        diffs = reconcile.diff_specs(static_doc, runtime_doc)
        assert diffs and any(fragment in diff for diff in diffs), f"[{label}] 未检出，实际 {diffs}"
        assert reconcile.diff_specs(static_doc, pristine) == []

    def test_cycle_placeholder_is_stable(self) -> None:
        """自引用 $ref 双侧以 $cycle 占位归一（不递归溢出）。"""
        static_doc, runtime_doc = _mini_pair()
        assert reconcile.normalize_schema(static_doc["components"]["schemas"]["DomainErrorDetail"], static_doc) == (
            reconcile.normalize_schema(runtime_doc["components"]["schemas"]["DomainErrorDetail"], runtime_doc)
        )
        entry = {"$ref": "#/components/schemas/DomainErrorDetail"}
        assert reconcile.normalize_schema(entry, static_doc)["properties"]["cause"]["oneOf"][0] == {
            "$cycle": "#/components/schemas/DomainErrorDetail"
        }

    def test_additional_properties_three_valued_lattice(self) -> None:
        """additionalProperties 省略 ≡ true ≡ {}；false 保留；schema 对象递归不坍缩。"""
        doc: dict[str, Any] = {"components": {"schemas": {}}}
        omitted = reconcile.normalize_schema({"type": "object", "properties": {"a": {"type": "string"}}}, doc)
        as_true = reconcile.normalize_schema(
            {"type": "object", "additionalProperties": True, "properties": {"a": {"type": "string"}}}, doc
        )
        as_empty = reconcile.normalize_schema(
            {"type": "object", "additionalProperties": {}, "properties": {"a": {"type": "string"}}}, doc
        )
        as_false = reconcile.normalize_schema(
            {"type": "object", "additionalProperties": False, "properties": {"a": {"type": "string"}}}, doc
        )
        as_schema = reconcile.normalize_schema(
            {"type": "object", "additionalProperties": {"type": "integer"}, "properties": {"a": {"type": "string"}}}, doc
        )
        assert omitted == as_true == as_empty
        assert as_false["additionalProperties"] is False
        assert as_schema["additionalProperties"] == {"type": "integer"}

    def test_response_default_ignored_but_parameter_default_compared(self) -> None:
        """响应属性 default 忽略；参数 default 比对且数值等价。"""
        doc: dict[str, Any] = {"components": {"schemas": {}}}
        assert reconcile.normalize_schema({"type": "integer", "default": 1}, doc, include_default=False) == {"type": "integer"}
        assert reconcile.normalize_schema({"type": "integer", "default": 1}, doc) == reconcile.normalize_schema(
            {"type": "integer", "default": 1.0}, doc
        )
        assert reconcile.normalize_schema({"type": "integer", "default": 1}, doc) != reconcile.normalize_schema(
            {"type": "integer", "default": 2}, doc
        )


class TestRuntimeBehaviorConsistency:
    """运行时声明的错误契约与真实行为一致（400 / 401 / 403 / 429 响应体过 DomainErrorResponse 校验）。"""

    @pytest.fixture(scope="class")
    def validator(self, static_spec: dict[str, Any]) -> Any:
        """静态 DomainErrorResponse 校验器。"""
        return domain_error_validator(static_spec)

    @pytest.fixture(autouse=True)
    def _require_services(self) -> None:
        """真实服务探活（Redis 不可达时动态跳过本类真实 HTTP 用例）。"""
        if not service_reachable(redis=True):
            pytest.skip("Redis 不可达，动态跳过运行时行为一致性用例")

    def test_invalid_request_body_returns_400_201(self, runtime: Any, validator: Any) -> None:
        """非法请求体 → 400 + EXCEPTION_201，响应体通过 DomainErrorResponse 校验。"""
        token, _ = issue_admin_token()
        response = runtime.request(
            "POST",
            f"{_API_PREFIX}/roles",
            headers={"Authorization": f"Bearer {token}"},
            json={"name": 12345},
        )
        assert response.status_code == 400, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_201"
        assert body["request_id"] == response.headers["X-Request-ID"]
        _assert_valid(validator, body)
        assert response.headers["X-Error-Code"] == "EXCEPTION_201"

    def test_invalid_role_id_returns_400_201(self, runtime: Any, validator: Any) -> None:
        """非法 role_id（非 UUID）→ 400 + EXCEPTION_201（非 500 / 422）。"""
        token, _ = issue_admin_token()
        response = runtime.request(
            "GET",
            f"{_API_PREFIX}/roles/not-a-uuid",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_201"
        _assert_valid(validator, response.json())

    def test_unauthenticated_returns_401_205(self, runtime: Any, validator: Any) -> None:
        """未认证访问受保护操作 → 401 + EXCEPTION_205 + WWW-Authenticate: Bearer。"""
        response = runtime.request("GET", f"{_API_PREFIX}/roles")
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_205"
        _assert_valid(validator, body)

    def test_injection_attempt_returns_403(self, runtime: Any, validator: Any) -> None:
        """网关注入检测 → 403 + EXCEPTION_503。"""
        token, _ = issue_admin_token()
        response = runtime.request(
            "GET",
            f"{_API_PREFIX}/roles",
            headers={"Authorization": f"Bearer {token}"},
            params={"q": "1 UNION SELECT pg_sleep(10)--"},
        )
        assert response.status_code == 403, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_503"
        _assert_valid(validator, body)

    def test_metrics_from_non_whitelisted_network_returns_403(self, static_spec: dict[str, Any]) -> None:
        """默认白名单（不含 198.18/15）下来源访问 metrics → 403 + EXCEPTION_204（stage=metrics_source_network）。"""
        with contract_runtime(metrics_networks="127.0.0.0/8") as isolated:
            response = isolated.request("GET", f"{_API_PREFIX}/system/metrics")
        assert response.status_code == 403, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_204"
        assert body["error"]["context"].get("stage") == "metrics_source_network"
        _assert_valid(domain_error_validator(static_spec), body)

    def test_metrics_from_whitelisted_network_returns_text_plain(self, runtime: Any) -> None:
        """白名单 IP 访问 metrics → 200 text/plain。"""
        response = runtime.request("GET", f"{_API_PREFIX}/system/metrics")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")

    def test_rate_limit_returns_429_501(self, static_spec: dict[str, Any]) -> None:
        """独立小桶实例超限 → 429 + EXCEPTION_501 + Retry-After + X-RateLimit-*。"""
        with contract_runtime(rate_limits=TINY_RATE_LIMITS) as small:
            for _ in range(3):
                response = small.request("POST", f"{_API_PREFIX}/auth/login", json={"username": "probe", "password": "x"})
        assert response.status_code == 429, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_501"
        assert int(response.headers["Retry-After"]) >= 1
        for header in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"):
            assert header in response.headers
        _assert_valid(domain_error_validator(static_spec), body)

    def test_500_probe_body_passes_domain_error_schema(self, runtime: Any, static_spec: dict[str, Any]) -> None:
        """探针应用路由抛非领域异常 → 统一异常处理器渲染 500 ``EXCEPTION_999``（``context = {}``），响应体通过
        ``DomainErrorResponse`` 校验且头体 ``request_id`` 一致（网关 500 兜底分支由
        ``TestGatewayRejectionRendering`` 单测承载）。"""
        from fastapi import FastAPI
        from starlette_testclient import TestClient

        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

        probe = FastAPI()
        probe.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(probe)

        @probe.get("/api/v1/probe-500")
        def _probe() -> dict[str, str]:
            raise RuntimeError("boom")

        with TestClient(
            no_lifespan_asgi(probe, runtime.peer_ip), raise_server_exceptions=False, base_url="http://testserver"
        ) as client:
            response = client.get("/api/v1/probe-500", headers={"X-Request-ID": "contract-500-probe"})
        assert response.status_code == 500
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_999"
        assert body["error"]["context"] == {}
        assert response.headers["X-Error-Code"] == "EXCEPTION_999"
        assert response.headers["X-Request-ID"] == body["request_id"] == "contract-500-probe"
        _assert_valid(domain_error_validator(static_spec), body)
