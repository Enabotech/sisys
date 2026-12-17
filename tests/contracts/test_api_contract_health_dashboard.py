"""Story 7-4 — 健康度仪表盘的 OpenAPI 契约测试。

零服务依赖：只断言 `docs/api/openapi.yaml` 与进程内可构造的运行时形态
（`create_app().openapi()`、领域异常 `to_dict()`）。

维度：
- yaml 通过 OpenAPI 3.1 校验；`/system/dashboard` 的方法集、`operationId`（存在性与 camelCase——
  运行时 operationId 是路由函数名，不入对账）、`security` 声明、响应引用（401/403 为内联 response
  对象，`content.application/json.schema` 引用既有 `DomainErrorResponse`）
- 响应模型族 15 个 schema 在位；可空字段写 OpenAPI 3.1 形态（不用 `nullable: true`）；
  进程本地字段的 `description` 标注「本进程」
- 既有系统端点条目零改动：`/system/health` 的豁免面与 200 引用不变，yaml 的 system 族只多出 dashboard
- yaml ↔ `create_app().openapi()` 结构对账：方法集 + `200` 响应 schema 的字段名集合——递归解 `$ref`、
  可空 `anyOf`（取非 null 分支）与 `array.items` 后，对所有含 `properties` 的 object 节点逐层比较键集合
  （跳过 `additionalProperties` 字典与枚举 `$ref`）；响应码集合与 `security` 方案名不入对账域
  （运行时只声明 200 与 422——7-2 口径）
- yaml ↔ 运行时的字段说明对账：响应 schema 族的属性位 `description` 两侧逐字一致（按属性位比较、不解引用；
  schema 级说明与枚举组件定义不入对账域）
- 运行时 `/api/v1/system` 族的端点必须有 yaml 契约（`/system/metrics` 无契约是 7-2-DF7 既有归宿）
- 401/403 的错误体实例对 `DomainErrorResponse` 的 jsonschema 校验

Run with:
    poetry run pytest tests/contracts/test_api_contract_health_dashboard.py -v
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from src.domain.exceptions import AuthenticationError, DomainError, PermissionDeniedError
from src.interfaces.api.exception_handlers import build_domain_error_response

_OPENAPI_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"
_SPEC_BASE_URI = "urn:sisys:openapi"
_REQUEST_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
_API_PREFIX = "/api/v1"
_YAML_PATH = "/system/dashboard"
_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})
_CAMEL_CASE = re.compile(r"^[a-z][a-zA-Z0-9]*$")
_DOMAIN_ERROR_REF = "#/components/schemas/DomainErrorResponse"
_SUCCESS_SCHEMA_REF = "#/components/schemas/HealthDashboardResponse"

# 响应模型族 15 个 schema（API 契约节名单）
_RESPONSE_SCHEMA_NAMES: tuple[str, ...] = (
    "HealthDashboardResponse",
    "ComponentsSectionResponse",
    "ComponentProbeResultResponse",
    "AgentsSectionResponse",
    "AgentHealthResponse",
    "LatencySectionResponse",
    "LatencyStatResponse",
    "TokenUsageSectionResponse",
    "TokenUsageTotalsResponse",
    "TokenTrendPointResponse",
    "ModelTokenUsageResponse",
    "CacheSectionResponse",
    "EventsSectionResponse",
    "OutboxBacklogResponse",
    "ExceptionCountsResponse",
)

# 进程本地字段（延迟窗口、缓存计数、异常计数——OD-19）：description 须标注「本进程」
_PROCESS_LOCAL_FIELDS: tuple[tuple[str, str], ...] = (
    ("LatencyStatResponse", "sample_count"),
    ("LatencyStatResponse", "p50_ms"),
    ("LatencyStatResponse", "p95_ms"),
    ("LatencyStatResponse", "p99_ms"),
    ("LatencyStatResponse", "max_ms"),
    ("LatencyStatResponse", "window_seconds"),
    ("LatencyStatResponse", "within_target"),
    ("CacheSectionResponse", "hit_rate"),
    ("CacheSectionResponse", "hits"),
    ("CacheSectionResponse", "misses"),
    ("CacheSectionResponse", "estimated_tokens_saved"),
    ("ExceptionCountsResponse", "total"),
    ("ExceptionCountsResponse", "server_errors"),
    ("ExceptionCountsResponse", "by_code"),
)

# 运行时 /api/v1/system 族的既有端点：health（豁免探测）与 metrics（无 yaml 契约——7-2-DF7 归宿不变）
_RUNTIME_SYSTEM_PATHS: tuple[str, ...] = (
    "/api/v1/system/dashboard",
    "/api/v1/system/health",
    "/api/v1/system/metrics",
)
_UNDOCUMENTED_RUNTIME_PATHS: frozenset[str] = frozenset()  # Story 7-6：GET /system/metrics 已补入契约（原 7-4-OD-17 口径清空）


def _spec() -> dict:
    """读取 openapi.yaml（手工维护 SSOT）."""
    spec_dict, _ = read_from_filename(str(_OPENAPI_PATH))
    return dict(spec_dict)


def _schema_validator(schema_name: str) -> Draft202012Validator:
    """以 OpenAPI 文档为根资源构造 JSON Schema 校验器（文档内 ``#/components/...`` 引用可解析）."""
    resource = Resource.from_contents(_spec(), default_specification=DRAFT202012)
    registry = Registry().with_resource(_SPEC_BASE_URI, resource)
    return Draft202012Validator({"$ref": f"{_SPEC_BASE_URI}#/components/schemas/{schema_name}"}, registry=registry)


def _operations(path_item: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """路径项下的 HTTP 操作（method → operation），排除 summary/parameters 等非方法键."""
    return {method: op for method, op in path_item.items() if method in _HTTP_METHODS and isinstance(op, dict)}


def _sole_non_null_variant(node: dict[str, Any]) -> dict[str, Any] | None:
    """anyOf/oneOf 仅含一个非 null 分支时返回该分支（可空包装形态），否则 None."""
    for keyword in ("anyOf", "oneOf"):
        variants = [variant for variant in node.get(keyword, []) if isinstance(variant, dict) and variant.get("type") != "null"]
        if len(variants) == 1 and len(node.get(keyword, [])) > 1:
            return variants[0]
    return None


def _resolve_schema(spec: dict[str, Any], node: Any) -> Any:
    """解 `$ref` 与包装（单元素 allOf、可空 anyOf/oneOf——取非 null 分支）到实体 schema."""
    while isinstance(node, dict):
        variant = _sole_non_null_variant(node)
        if "$ref" in node:
            target: Any = spec
            for part in str(node["$ref"])[2:].split("/"):
                target = target[part.replace("~1", "/").replace("~0", "~")]
            node = target
        elif len(node.get("allOf", [])) == 1:
            node = node["allOf"][0]
        elif variant is not None:
            node = variant
        else:
            break
    return node


def _object_key_paths(spec: dict[str, Any], node: Any, prefix: str, paths: dict[str, list[str]]) -> None:
    """递归收集响应 schema 中全部 object 节点的 properties 键集合（路径 → 升序键列表）.

    穿透 `$ref`、可空 anyOf 与 `array.items`；跳过 `additionalProperties` 字典（自由键值对）
    与枚举 `$ref`（无 properties 的标量节点）。
    """
    schema = _resolve_schema(spec, node)
    if not isinstance(schema, dict):
        return
    properties = schema.get("properties")
    if isinstance(properties, dict):
        paths[prefix] = sorted(properties)
        for name, child in properties.items():
            _object_key_paths(spec, child, f"{prefix}/{name}", paths)
    items = schema.get("items")
    if items is not None:
        _object_key_paths(spec, items, f"{prefix}[]", paths)


def _response_schema(spec: dict[str, Any], path: str, status: str) -> Any:
    """取 GET 操作指定状态码的 JSON 响应 schema 节点（path 已含运行时前缀或 yaml 相对形态）."""
    operation = spec.get("paths", {}).get(path, {}).get("get", {})
    return operation.get("responses", {}).get(status, {}).get("content", {}).get("application/json", {}).get("schema")


def _dashboard_field_diffs(yaml_spec: dict[str, Any], runtime_spec: dict[str, Any]) -> list[str]:
    """`/system/dashboard` 的 yaml ↔ 运行时结构差集（空列表=一致）.

    对账域：方法集 + `200` 响应 schema 的字段名集合（递归穿透引用、可空包装与数组元素）。
    """
    runtime_path = _API_PREFIX + _YAML_PATH
    diffs: list[str] = []
    yaml_item = yaml_spec["paths"][_YAML_PATH]
    runtime_item = runtime_spec["paths"].get(runtime_path, {})
    yaml_ops, runtime_ops = _operations(yaml_item), _operations(runtime_item)
    if set(yaml_ops) != set(runtime_ops):
        diffs.append(f"方法集: yaml={sorted(yaml_ops)} 运行时={sorted(runtime_ops)}")
    if "get" not in runtime_ops:
        return [*diffs, f"运行时缺端点 GET {runtime_path}"]
    yaml_schema = _response_schema(yaml_spec, _YAML_PATH, "200")
    runtime_schema = _response_schema(runtime_spec, runtime_path, "200")
    if runtime_schema is None:
        return [*diffs, "运行时缺 GET 200 的 JSON 响应 schema"]
    yaml_paths: dict[str, list[str]] = {}
    runtime_paths: dict[str, list[str]] = {}
    _object_key_paths(yaml_spec, yaml_schema, "$", yaml_paths)
    _object_key_paths(runtime_spec, runtime_schema, "$", runtime_paths)
    for node_path in sorted(set(yaml_paths) | set(runtime_paths)):
        if node_path not in runtime_paths:
            diffs.append(f"运行时缺对象节点 {node_path}")
        elif node_path not in yaml_paths:
            diffs.append(f"yaml 缺对象节点 {node_path}")
        elif yaml_paths[node_path] != runtime_paths[node_path]:
            diffs.append(f"字段集 {node_path}: yaml={yaml_paths[node_path]} 运行时={runtime_paths[node_path]}")
    return diffs


def _field_description_diffs(yaml_spec: dict[str, Any], runtime_spec: dict[str, Any]) -> list[str]:
    """响应 schema 族的属性位 description 差集（yaml ↔ 运行时；空列表=一致）.

    对账域限 `_RESPONSE_SCHEMA_NAMES` 的属性位——按属性位比较、不解引用（引用位的说明挂在被引用 schema 上，
    由 Pydantic 自类 docstring 生成、带句末句号；枚举组件定义仅运行时有——都不入对账域）。族外 schema 不入
    对账域（yaml 手写更全，两侧本就不同）。
    """
    diffs: list[str] = []
    yaml_schemas = yaml_spec["components"]["schemas"]
    runtime_schemas = runtime_spec["components"]["schemas"]
    for name in _RESPONSE_SCHEMA_NAMES:
        yaml_properties = yaml_schemas.get(name, {}).get("properties", {})
        runtime_properties = runtime_schemas.get(name, {}).get("properties", {})
        for field in sorted(set(yaml_properties) | set(runtime_properties)):
            yaml_description = str(yaml_properties.get(field, {}).get("description", ""))
            runtime_description = str(runtime_properties.get(field, {}).get("description", ""))
            if yaml_description != runtime_description:
                diffs.append(f"{name}.{field}: yaml={yaml_description!r} 运行时={runtime_description!r}")
    return diffs


class TestDashboardOpenApiSpec:
    """yaml 维度：规范有效、路径与响应引用、响应模型族、既有系统条目零改动."""

    def test_openapi_spec_is_valid(self) -> None:
        """yaml 通过 OpenAPI 3.1 规范校验."""
        validate(_spec())

    def test_path_methods_and_operation_id(self) -> None:
        """`/system/dashboard` 只有 GET，`operationId` 为 getSystemDashboard（存在且 camelCase）."""
        operations = _operations(_spec()["paths"][_YAML_PATH])
        assert set(operations) == {"get"}
        operation_id = str(operations["get"].get("operationId", ""))
        assert operation_id == "getSystemDashboard"
        assert _CAMEL_CASE.fullmatch(operation_id), f"operationId 应为 camelCase: {operation_id}"

    def test_path_declares_bearer_security(self) -> None:
        """受保护操作声明 `security: - Bearer: []`（Story 7-6：安全方案统一为单一 Bearer）."""
        security = _spec()["paths"][_YAML_PATH]["get"].get("security", [])
        assert security == [{"Bearer": []}], "/system/dashboard 应声明单一 Bearer security"

    def test_success_response_references_dashboard_schema(self) -> None:
        """200 引用 `HealthDashboardResponse`."""
        schema = _response_schema(_spec(), _YAML_PATH, "200")
        assert schema == {"$ref": _SUCCESS_SCHEMA_REF}

    @pytest.mark.parametrize("status", ["401", "403"])
    def test_error_response_inline_with_domain_error_schema(self, status: str) -> None:
        """401/403 为内联 response 对象，`content.application/json.schema` 引用既有 `DomainErrorResponse`——
        禁止操作级 `$ref: '#/components/responses/...'`（7-3 契约测试强制全文件零引用）."""
        response = _spec()["paths"][_YAML_PATH]["get"]["responses"][status]
        assert "$ref" not in response, f"{status} 响应应为内联对象"
        assert response["content"]["application/json"]["schema"]["$ref"] == _DOMAIN_ERROR_REF

    def test_response_schema_family_present(self) -> None:
        """响应模型族 15 个 schema 全部在 `components.schemas`."""
        schemas = _spec()["components"]["schemas"]
        missing = [name for name in _RESPONSE_SCHEMA_NAMES if name not in schemas]
        assert not missing, f"components.schemas 缺少: {missing}"

    def test_nullable_fields_use_openapi_31_forms(self) -> None:
        """响应模型族内可空字段写 3.1 形态——不出现 OpenAPI 3.0 的 `nullable: true`（校验器忽略它）."""
        schemas = _spec()["components"]["schemas"]

        def _walk(node: Any) -> bool:
            if isinstance(node, dict):
                if "nullable" in node:
                    return True
                return any(_walk(value) for value in node.values())
            if isinstance(node, list):
                return any(_walk(item) for item in node)
            return False

        offenders = [name for name in _RESPONSE_SCHEMA_NAMES if _walk(schemas[name])]
        assert not offenders, f"响应模型族不应使用 nullable: true: {offenders}"

    @pytest.mark.parametrize(("schema_name", "field"), _PROCESS_LOCAL_FIELDS)
    def test_process_local_fields_annotated(self, schema_name: str, field: str) -> None:
        """进程本地字段的 description 标注「本进程」（OD-19）."""
        description = str(_spec()["components"]["schemas"][schema_name]["properties"][field].get("description", ""))
        assert "本进程" in description, f"{schema_name}.{field} 的 description 应标注「本进程」"

    def test_existing_system_entries_untouched(self) -> None:
        """既有系统端点条目零改动：`/system/health` 的豁免面与 200 引用不变；yaml 的 system 族只多出 dashboard."""
        paths = _spec()["paths"]
        health = paths["/system/health"]["get"]
        assert health["security"] == [], "/system/health 应保持显式 security: []（设计豁免）"
        health_schema = health["responses"]["200"]["content"]["application/json"]["schema"]
        assert health_schema == {"$ref": "#/components/schemas/SystemHealthResponse"}
        assert sorted(path for path in paths if path.startswith("/system/")) == [
            "/system/dashboard",
            "/system/health",
            "/system/metrics",
        ]


class TestDashboardRuntimeReconciliation:
    """yaml（手工 SSOT）↔ `create_app().openapi()`（运行时）结构对账——两份契约分叉的机器防线."""

    @pytest.fixture(scope="class")
    def runtime_spec(self) -> dict[str, Any]:
        """运行时 OpenAPI（应用工厂全量装配）."""
        from src.entrypoints.api_app import create_app

        return dict(create_app().openapi())

    def test_reconciler_discriminates_drifted_sample(self) -> None:
        """对账器自检：以内存样本证明判别力——方法缺失、顶层/嵌套/数组元素的字段缺失与多出逐项被抓出，
        一致样本零差；可空 anyOf 解包、`additionalProperties` 字典与枚举 `$ref` 不入对账域."""
        base: dict[str, Any] = {
            "paths": {
                "/system/dashboard": {
                    "get": {
                        "responses": {
                            "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Root"}}}}
                        }
                    }
                }
            },
            "components": {
                "schemas": {
                    "Root": {
                        "type": "object",
                        "required": ["status", "child", "items", "counts"],
                        "properties": {
                            "status": {"type": "string", "enum": ["healthy"]},
                            "child": {"anyOf": [{"$ref": "#/components/schemas/Child"}, {"type": "null"}]},
                            "items": {"type": "array", "items": {"$ref": "#/components/schemas/Item"}},
                            "counts": {"type": "object", "additionalProperties": {"type": "integer"}},
                        },
                    },
                    "Child": {"type": "object", "required": ["a"], "properties": {"a": {"type": "number"}}},
                    "Item": {"type": "object", "required": ["b"], "properties": {"b": {"type": "string"}}},
                }
            },
        }

        def _runtime() -> dict[str, Any]:
            sample = copy.deepcopy(base)
            sample["paths"] = {_API_PREFIX + _YAML_PATH: sample["paths"].pop(_YAML_PATH)}
            sample["components"]["schemas"]["Root"]["properties"]["status"] = {"$ref": "#/components/schemas/Status"}
            sample["components"]["schemas"]["Status"] = {"type": "string", "enum": ["healthy"]}
            return sample

        assert _dashboard_field_diffs(base, _runtime()) == []

        method_missing = _runtime()
        method_missing["paths"] = {}
        assert any(diff.startswith("方法集") for diff in _dashboard_field_diffs(base, method_missing))

        # 顶层字段缺失：报在根对象节点的键集上
        top_missing = _runtime()
        top_missing["components"]["schemas"]["Root"]["properties"].pop("status")
        caught = _dashboard_field_diffs(base, top_missing)
        assert caught == ["字段集 $: yaml=['child', 'counts', 'items', 'status'] 运行时=['child', 'counts', 'items']"], caught

        # 嵌套对象的字段缺失：报在该嵌套对象节点的键集上（经可空 anyOf 解包后到达）
        nested_missing = _runtime()
        nested_missing["components"]["schemas"]["Child"]["properties"].pop("a")
        caught = _dashboard_field_diffs(base, nested_missing)
        assert caught == ["字段集 $/child: yaml=['a'] 运行时=[]"], caught

        # 数组元素对象的字段多出：经 array.items 到达
        item_extra = _runtime()
        item_extra["components"]["schemas"]["Item"]["properties"]["ghost"] = {"type": "string"}
        caught = _dashboard_field_diffs(base, item_extra)
        assert caught == ["字段集 $/items[]: yaml=['b'] 运行时=['b', 'ghost']"], caught

        # 嵌套对象整体丢失：父节点键集缺项 + 运行时缺该对象节点
        child_dropped = _runtime()
        child_dropped["components"]["schemas"]["Root"]["properties"].pop("child")
        caught = _dashboard_field_diffs(base, child_dropped)
        assert caught == [
            "字段集 $: yaml=['child', 'counts', 'items', 'status'] 运行时=['counts', 'items', 'status']",
            "运行时缺对象节点 $/child",
        ], caught

    def test_dashboard_structure_matches_runtime(self, runtime_spec: dict[str, Any]) -> None:
        """`/system/dashboard`：方法集与 `200` 响应 schema 的字段名集合（递归）与运行时一致."""
        diffs = _dashboard_field_diffs(_spec(), runtime_spec)
        assert not diffs, f"/system/dashboard 文档↔实现结构漂移: {diffs}"

    def test_description_reconciler_discriminates_one_sided_edit(self) -> None:
        """对账器自检：只改一侧的属性位说明即被抓出；schema 级说明的句末句号与引用位（两侧都无说明）不入对账域."""
        base: dict[str, Any] = {
            "components": {
                "schemas": {
                    "HealthDashboardResponse": {
                        "type": "object",
                        "properties": {"status": {"$ref": "#/components/schemas/HealthStatus", "description": "结论"}},
                    },
                    "AgentsSectionResponse": {
                        "type": "object",
                        "description": "Agent 段",
                        "properties": {"failed_count": {"type": "integer", "description": "failed 数"}},
                    },
                }
            }
        }

        def _runtime() -> dict[str, Any]:
            sample = copy.deepcopy(base)
            # schema 级说明差一个句末句号（Pydantic 自类 docstring 生成）；引用位的引用名两侧不同
            sample["components"]["schemas"]["AgentsSectionResponse"]["description"] = "Agent 段."
            sample["components"]["schemas"]["HealthDashboardResponse"]["properties"]["status"]["$ref"] = (
                "#/components/schemas/HealthStatusRuntime"
            )
            return sample

        assert _field_description_diffs(base, _runtime()) == []

        one_sided = _runtime()
        one_sided["components"]["schemas"]["AgentsSectionResponse"]["properties"]["failed_count"]["description"] = "失败数"
        assert _field_description_diffs(base, one_sided) == [
            "AgentsSectionResponse.failed_count: yaml='failed 数' 运行时='失败数'"
        ]

    def test_field_descriptions_match_runtime(self, runtime_spec: dict[str, Any]) -> None:
        """`/system/dashboard` 响应 schema 族的属性位 description 在 yaml 与运行时两侧逐字一致（防手改一侧）."""
        diffs = _field_description_diffs(_spec(), runtime_spec)
        assert not diffs, f"/system/dashboard 文档↔实现字段说明漂移: {diffs}"

    def test_runtime_system_family_only_gains_dashboard(self, runtime_spec: dict[str, Any]) -> None:
        """运行时 `/api/v1/system` 族的路径集合只多出 dashboard；族内端点必须有 yaml 契约
        （`/system/metrics` 无契约是 7-2-DF7 的既有归宿）."""
        runtime_system = sorted(path for path in runtime_spec["paths"] if path.startswith("/api/v1/system"))
        assert runtime_system == sorted(_RUNTIME_SYSTEM_PATHS), "system 族路径集合应恰为 dashboard/health/metrics"
        documented = {_API_PREFIX + path for path in _spec()["paths"]}
        undocumented = sorted(path for path in runtime_system if path not in documented)
        assert undocumented == sorted(_UNDOCUMENTED_RUNTIME_PATHS), f"运行时端点缺 yaml 契约: {undocumented}"


class TestDashboardErrorBodyConformsSchema:
    """运行时形态（进程内可构造）：401/403 的错误体符合 `DomainErrorResponse`."""

    @pytest.mark.parametrize(
        ("exc", "expected_status", "expected_code"),
        [
            (AuthenticationError(message="Not authenticated"), 401, "EXCEPTION_205"),
            (PermissionDeniedError(message="Admin role required", context={"stage": "role_routing"}), 403, "EXCEPTION_204"),
        ],
        ids=["unauthenticated", "non-admin"],
    )
    def test_error_body_conforms_schema(self, exc: DomainError, expected_status: int, expected_code: str) -> None:
        """状态码、`X-Error-Code`、`request_id` 与错误体逐项对账，并通过 `DomainErrorResponse` 校验."""
        response = build_domain_error_response(exc, _REQUEST_ID)
        body = json.loads(response.body)
        assert response.status_code == expected_status
        assert response.headers["X-Error-Code"] == expected_code == body["error"]["code"]
        assert body["request_id"] == _REQUEST_ID
        errors = list(_schema_validator("DomainErrorResponse").iter_errors(body))
        assert not errors, f"错误体不符合 DomainErrorResponse: {[e.message for e in errors]}"
