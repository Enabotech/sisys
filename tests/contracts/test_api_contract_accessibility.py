"""Story 7-5 — 无障碍设计（WCAG 2.1 AA）OpenAPI 3.1 契约测试。

零服务依赖：校验 ``docs/api/openapi.yaml`` 语法与结构、yaml ↔ ``create_app().openapi()``
全维度深度递归对账（路径方法集、``operationId``、``requestBody``/``200`` 的字段/``required``/``type``/``format``/
可空形态、5 个枚举值集合、``additionalProperties: false`` 与 ``?theme`` 参数），以及领域异常实例
对 ``DomainErrorResponse`` 的 JSON Schema 校验与对账器正负样本自检。

Run with:
    poetry run pytest tests/contracts/test_api_contract_accessibility.py -v
"""

from __future__ import annotations

import copy
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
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
    EntityValidationError,
    GatewayInjectionDetectedError,
    GatewayPayloadTooLargeError,
    ValidationError,
)
from src.interfaces.api.exception_handlers import build_domain_error_response

_OPENAPI_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"
_SPEC_BASE_URI = "urn:sisys:openapi"
_REQUEST_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
_API_PREFIX = "/api/v1"
_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})
_CAMEL_CASE = re.compile(r"^[a-z][a-zA-Z0-9]*$")
_DOMAIN_ERROR_REF = "#/components/schemas/DomainErrorResponse"
_TEST_JWT_SECRET = "sisys-accessibility-contract-test-secret-key-min-32-chars"  # pragma: allowlist secret

# 4 路径 6 operation 契约定义（yaml 键不含 /api/v1 前缀）
_ACCESSIBILITY_OPERATIONS: dict[str, dict[str, dict[str, Any]]] = {
    "/accessibility/preferences": {
        "get": {
            "operationId": "getAccessibilityPreferences",
            "response_ref": "#/components/schemas/AccessibilityPreferenceResponse",
            "error_statuses": ("401", "403"),
        },
        "put": {
            "operationId": "updateAccessibilityPreferences",
            "request_ref": "#/components/schemas/UpdateAccessibilityPreferenceRequest",
            "response_ref": "#/components/schemas/AccessibilityPreferenceResponse",
            "error_statuses": ("400", "401", "403"),
        },
        "delete": {
            "operationId": "resetAccessibilityPreferences",
            "response_ref": "#/components/schemas/AccessibilityPreferenceResponse",
            "error_statuses": ("401", "403"),
        },
    },
    "/accessibility/tokens": {
        "get": {
            "operationId": "getAccessibilityTokens",
            "response_ref": "#/components/schemas/AccessibilityTokensResponse",
            "error_statuses": ("400", "401", "403"),
        },
    },
    "/accessibility/validate/contrast": {
        "post": {
            "operationId": "validateAccessibilityContrast",
            "request_ref": "#/components/schemas/ContrastValidationRequest",
            "response_ref": "#/components/schemas/ContrastValidationResponse",
            "error_statuses": ("400", "401", "403"),
        },
    },
    "/accessibility/validate/html": {
        "post": {
            "operationId": "validateAccessibilityHtml",
            "request_ref": "#/components/schemas/HtmlAccessibilityAuditRequest",
            "response_ref": "#/components/schemas/HtmlAccessibilityAuditResponse",
            "error_statuses": ("400", "401", "403", "413"),
        },
    },
}

_REQUEST_SCHEMA_NAMES: tuple[str, ...] = (
    "UpdateAccessibilityPreferenceRequest",
    "ContrastPairSchema",
    "ContrastValidationRequest",
    "HtmlAccessibilityAuditRequest",
)

_RESPONSE_SCHEMA_NAMES: tuple[str, ...] = (
    "AccessibilityPreferenceResponse",
    "FocusRingSchema",
    "FontScaleSchema",
    "KeyboardShortcutSchema",
    "DualEncodedStatusSchema",
    "AccessibilityTokensResponse",
    "ContrastEvaluationSchema",
    "ContrastEvaluationItemSchema",
    "ContrastValidationResponse",
    "HtmlAuditIssueSchema",
    "HtmlAccessibilityAuditResponse",
)

_ALL_OBJECT_SCHEMA_NAMES: tuple[str, ...] = _REQUEST_SCHEMA_NAMES + _RESPONSE_SCHEMA_NAMES

_ENUM_SCHEMA_NAMES: tuple[str, ...] = (
    "ColorVisionMode",
    "WcagLevel",
    "ContrastTarget",
    "StatusTone",
    "AuditSeverity",
)


def _spec() -> dict[str, Any]:
    """读取 docs/api/openapi.yaml（手工维护 SSOT）。"""
    spec_dict, _ = read_from_filename(str(_OPENAPI_PATH))
    return {str(k): v for k, v in spec_dict.items()}


def _schema_validator(schema_name: str) -> Draft202012Validator:
    """以 OpenAPI 文档为根资源构造 JSON Schema 校验器。"""
    resource = Resource.from_contents(_spec(), default_specification=DRAFT202012)
    registry = Registry().with_resource(_SPEC_BASE_URI, resource)
    return Draft202012Validator({"$ref": f"{_SPEC_BASE_URI}#/components/schemas/{schema_name}"}, registry=registry)


def _operations(path_item: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """提取路径项下的 HTTP 方法字典。"""
    return {method: op for method, op in path_item.items() if method in _HTTP_METHODS and isinstance(op, dict)}


def _has_null_variant(node: Any) -> bool:
    """判断 schema 节点是否通过 anyOf/oneOf 显式允许 null。"""
    if not isinstance(node, dict):
        return False
    for keyword in ("anyOf", "oneOf"):
        raw = node.get(keyword, [])
        if any(isinstance(variant, dict) and variant.get("type") == "null" for variant in raw):
            return True
    return False


def _sole_non_null_variant(node: dict[str, Any]) -> dict[str, Any] | None:
    """anyOf/oneOf 仅含单个非 null 分支时返回该分支，否则返回 None。"""
    for keyword in ("anyOf", "oneOf"):
        raw = node.get(keyword, [])
        variants = [variant for variant in raw if isinstance(variant, dict) and variant.get("type") != "null"]
        if len(variants) == 1 and len(raw) > 1:
            return variants[0]
    return None


def _resolve_schema(spec: dict[str, Any], node: Any) -> tuple[Any, bool]:
    """递归解析 $ref、单元素 allOf 与可空 anyOf/oneOf 包装，返回 ``(目标节点, is_nullable)``。"""
    nullable = False
    while isinstance(node, dict):
        if _has_null_variant(node):
            nullable = True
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
    return node, nullable


def _effective_type(schema: dict[str, Any]) -> tuple[Any, bool]:
    """OpenAPI 3.1 ``type: [T, "null"]`` 数组形态归一为 ``(T, 可空)``——与 anyOf/oneOf 可空包装同义。"""
    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        non_null = [item for item in schema_type if item != "null"]
        return (non_null[0] if len(non_null) == 1 else non_null), "null" in schema_type
    return schema_type, False


def _collect_schema_signatures(
    spec: dict[str, Any],
    node: Any,
    prefix: str,
    signatures: dict[str, dict[str, Any]],
) -> None:
    """递归采集每个节点的深度契约签名（type/format/nullable/enum/required/properties）。"""
    schema, nullable = _resolve_schema(spec, node)
    if not isinstance(schema, dict):
        return

    effective_type, type_nullable = _effective_type(schema)
    sig: dict[str, Any] = {
        "type": effective_type,
        "format": schema.get("format"),
        "nullable": nullable or type_nullable,
    }
    if "enum" in schema:
        sig["enum"] = list(schema["enum"])
    properties = schema.get("properties")
    if isinstance(properties, dict):
        sig["properties"] = sorted(properties)
        sig["required"] = sorted(schema.get("required", []))
    signatures[prefix] = sig

    if isinstance(properties, dict):
        for name, child in properties.items():
            _collect_schema_signatures(spec, child, f"{prefix}/{name}", signatures)
    items = schema.get("items")
    if items is not None:
        _collect_schema_signatures(spec, items, f"{prefix}[]", signatures)
    additional = schema.get("additionalProperties")
    if isinstance(additional, dict):
        _collect_schema_signatures(spec, additional, f"{prefix}/*", signatures)


def _request_schema(spec: dict[str, Any], path: str, method: str) -> Any:
    """取指定路径与方法的 application/json 请求体 schema。"""
    operation = spec.get("paths", {}).get(path, {}).get(method, {})
    return operation.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")


def _response_schema(spec: dict[str, Any], path: str, method: str, status: str) -> Any:
    """取指定路径、方法与状态码的 application/json 响应 schema。"""
    operation = spec.get("paths", {}).get(path, {}).get(method, {})
    return operation.get("responses", {}).get(status, {}).get("content", {}).get("application/json", {}).get("schema")


def _compare_schema_trees(
    yaml_spec: dict[str, Any],
    runtime_spec: dict[str, Any],
    yaml_schema: Any,
    runtime_schema: Any,
    label: str,
) -> list[str]:
    """深度比较两棵 schema 树递归解引用后的 fields、required、type、format、nullable 与 enum。"""
    if runtime_schema is None:
        return [f"{label}: 运行时缺少 JSON schema"]
    yaml_sigs: dict[str, dict[str, Any]] = {}
    runtime_sigs: dict[str, dict[str, Any]] = {}
    _collect_schema_signatures(yaml_spec, yaml_schema, "$", yaml_sigs)
    _collect_schema_signatures(runtime_spec, runtime_schema, "$", runtime_sigs)
    diffs: list[str] = []
    for node_path in sorted(set(yaml_sigs) | set(runtime_sigs)):
        if node_path not in runtime_sigs:
            diffs.append(f"{label} 运行时缺节点 {node_path}")
        elif node_path not in yaml_sigs:
            diffs.append(f"{label} yaml 缺节点 {node_path}")
        elif yaml_sigs[node_path] != runtime_sigs[node_path]:
            diffs.append(f"{label} 节点签名 {node_path}: yaml={yaml_sigs[node_path]} 运行时={runtime_sigs[node_path]}")
    return diffs


def _strip_param_schema_meta(schema: dict[str, Any]) -> dict[str, Any]:
    """剥离 FastAPI 在参数 schema 自动生成的 title/description 元数据，保留 type/enum/default 等约束。"""
    return {k: v for k, v in schema.items() if k not in ("title", "description")}


def _reconcile_accessibility_specs(yaml_spec: dict[str, Any], runtime_spec: dict[str, Any]) -> list[str]:
    """执行 yaml ↔ runtime 全维度深度对账（路径方法集、operationId、requestBody、parameters、200 响应、枚举值）。"""
    diffs: list[str] = []
    yaml_paths_root = yaml_spec.get("paths", {})
    runtime_paths_root = runtime_spec.get("paths", {})

    # 维度 1：4 路径 6 operation 方法集与 operationId 双向对账
    runtime_acc_paths = sorted(p for p in runtime_paths_root if p.startswith(f"{_API_PREFIX}/accessibility"))
    expected_runtime_paths = sorted(_API_PREFIX + p for p in _ACCESSIBILITY_OPERATIONS)
    if runtime_acc_paths != expected_runtime_paths:
        diffs.append(f"路径集合不一致: yaml={expected_runtime_paths} 运行时={runtime_acc_paths}")

    for yaml_path, expected_ops in _ACCESSIBILITY_OPERATIONS.items():
        runtime_path = _API_PREFIX + yaml_path
        yaml_ops = _operations(yaml_paths_root.get(yaml_path, {}))
        runtime_ops = _operations(runtime_paths_root.get(runtime_path, {}))
        if set(yaml_ops) != set(runtime_ops):
            diffs.append(f"{yaml_path} 方法集: yaml={sorted(yaml_ops)} 运行时={sorted(runtime_ops)}")
            continue
        for method, meta in expected_ops.items():
            y_op_id = yaml_ops[method].get("operationId")
            r_op_id = runtime_ops[method].get("operationId")
            if y_op_id != r_op_id:
                diffs.append(f"{method.upper()} {yaml_path} operationId: yaml={y_op_id!r} 运行时={r_op_id!r}")
            # 维度 2：requestBody 深度对账
            if "request_ref" in meta:
                diffs.extend(
                    _compare_schema_trees(
                        yaml_spec,
                        runtime_spec,
                        _request_schema(yaml_spec, yaml_path, method),
                        _request_schema(runtime_spec, runtime_path, method),
                        f"{method.upper()} {yaml_path} requestBody",
                    )
                )
            # 维度 4：200 响应深度对账
            diffs.extend(
                _compare_schema_trees(
                    yaml_spec,
                    runtime_spec,
                    _response_schema(yaml_spec, yaml_path, method, "200"),
                    _response_schema(runtime_spec, runtime_path, method, "200"),
                    f"{method.upper()} {yaml_path} 200",
                )
            )

    # 维度 2b：全部 4 个请求侧模型（含嵌套 ContrastPairSchema）additionalProperties: false
    yaml_schemas = yaml_spec.get("components", {}).get("schemas", {})
    runtime_schemas = runtime_spec.get("components", {}).get("schemas", {})
    for req_name in _REQUEST_SCHEMA_NAMES:
        y_add = yaml_schemas.get(req_name, {}).get("additionalProperties")
        r_add = runtime_schemas.get(req_name, {}).get("additionalProperties")
        if y_add is not False or r_add is not False:
            diffs.append(f"{req_name}.additionalProperties: yaml={y_add!r} 运行时={r_add!r}（应均为 False）")

    # 维度 2c：全部 5 个枚举值集合与 type 双向对账
    for enum_name in _ENUM_SCHEMA_NAMES:
        y_enum_def = yaml_schemas.get(enum_name, {})
        r_enum_def = runtime_schemas.get(enum_name, {})
        if y_enum_def.get("type") != r_enum_def.get("type") or y_enum_def.get("enum") != r_enum_def.get("enum"):
            diffs.append(
                f"枚举 {enum_name} 不一致: yaml=({y_enum_def.get('type')}, {y_enum_def.get('enum')}) "
                f"运行时=({r_enum_def.get('type')}, {r_enum_def.get('enum')})"
            )

    # 维度 3：GET /accessibility/tokens 查询参数 theme 完整 schema（剥离 title/description 后）对账
    y_params = yaml_paths_root.get("/accessibility/tokens", {}).get("get", {}).get("parameters", [])
    r_params = runtime_paths_root.get(f"{_API_PREFIX}/accessibility/tokens", {}).get("get", {}).get("parameters", [])
    y_theme = next((p for p in y_params if p.get("name") == "theme"), None)
    r_theme = next((p for p in r_params if p.get("name") == "theme"), None)
    if y_theme is None or r_theme is None:
        diffs.append(f"GET /accessibility/tokens 缺少 theme 查询参数: yaml={y_theme is not None} 运行时={r_theme is not None}")
    else:
        y_clean = _strip_param_schema_meta(y_theme.get("schema", {}))
        r_clean = _strip_param_schema_meta(r_theme.get("schema", {}))
        if y_clean != r_clean:
            diffs.append(f"theme 参数 schema 不一致: yaml={y_clean} 运行时={r_clean}")

    return diffs


def _field_description_diffs(yaml_spec: dict[str, Any], runtime_spec: dict[str, Any]) -> list[str]:
    """对账请求与响应对象 schema 族的属性位 description（含非空 $ref 属性位逐字对齐）。"""
    diffs: list[str] = []
    yaml_schemas = yaml_spec.get("components", {}).get("schemas", {})
    runtime_schemas = runtime_spec.get("components", {}).get("schemas", {})
    for name in _ALL_OBJECT_SCHEMA_NAMES:
        y_props = yaml_schemas.get(name, {}).get("properties", {})
        r_props = runtime_schemas.get(name, {}).get("properties", {})
        for field in sorted(set(y_props) | set(r_props)):
            y_desc = str(y_props.get(field, {}).get("description", ""))
            r_desc = str(r_props.get(field, {}).get("description", ""))
            if not y_desc or y_desc != r_desc:
                diffs.append(f"{name}.{field} description: yaml={y_desc!r} 运行时={r_desc!r}")
    return diffs


class TestAccessibilityOpenApiSpec:
    """OpenAPI 3.1 静态规范检查。"""

    def test_openapi_spec_is_valid(self) -> None:
        """docs/api/openapi.yaml 通过 OpenAPI 3.1 规范校验且无顶层 tags 块。"""
        spec_dict, _ = read_from_filename(str(_OPENAPI_PATH))
        validate(spec_dict)
        assert "tags" not in spec_dict, "openapi.yaml 不应新增顶层 tags 块"

    def test_accessibility_paths_methods_and_security(self) -> None:
        """4 路径 6 operation 全部声明 camelCase operationId、accessibility tag 与 Bearer security。"""
        paths = _spec()["paths"]
        for yaml_path, expected_ops in _ACCESSIBILITY_OPERATIONS.items():
            assert yaml_path in paths, f"openapi.yaml 缺少路径 {yaml_path}"
            ops = _operations(paths[yaml_path])
            assert set(ops) == set(expected_ops), f"{yaml_path} 方法集不符"
            for method, meta in expected_ops.items():
                op = ops[method]
                op_id = str(op.get("operationId", ""))
                assert op_id == meta["operationId"]
                assert _CAMEL_CASE.fullmatch(op_id), f"operationId 应为 camelCase: {op_id}"
                assert op.get("tags") == ["accessibility"]
                security = op.get("security", [])
                assert any("Bearer" in scheme for scheme in security), f"{yaml_path} {method} 缺少 Bearer security"
                assert _response_schema(_spec(), yaml_path, method, "200") == {"$ref": meta["response_ref"]}
                if "request_ref" in meta:
                    assert _request_schema(_spec(), yaml_path, method) == {"$ref": meta["request_ref"]}
                for err_status in meta["error_statuses"]:
                    resp = op["responses"][err_status]
                    assert "$ref" not in resp, f"{yaml_path} {method} {err_status} 必须为内联 response 对象"
                    assert resp["content"]["application/json"]["schema"]["$ref"] == _DOMAIN_ERROR_REF

    def test_schemas_present_and_no_openapi_30_nullable(self) -> None:
        """全部新增 schema 在位、无 OpenAPI 3.0 nullable: true、请求模型均设 additionalProperties: false。"""
        schemas = _spec()["components"]["schemas"]
        expected = _ALL_OBJECT_SCHEMA_NAMES + _ENUM_SCHEMA_NAMES
        missing = [name for name in expected if name not in schemas]
        assert not missing, f"components.schemas 缺少: {missing}"

        def _has_nullable(node: Any) -> bool:
            if isinstance(node, dict):
                return "nullable" in node or any(_has_nullable(v) for v in node.values())
            if isinstance(node, list):
                return any(_has_nullable(item) for item in node)
            return False

        offenders = [name for name in expected if _has_nullable(schemas[name])]
        assert not offenders, f"禁止使用 OpenAPI 3.0 nullable: true: {offenders}"

        for req_name in _REQUEST_SCHEMA_NAMES:
            assert schemas[req_name].get("additionalProperties") is False, f"{req_name} 须声明 additionalProperties: false"

    @pytest.mark.parametrize(
        "exc",
        [
            ValidationError("主题无效", context={"field": "theme", "reason": "unsupported"}),
            EntityValidationError(
                "字体缩放越界",
                context={"entity": "AccessibilityPreference", "field": "font_scale_percent", "value": "250"},
            ),
            AuthenticationError("缺少认证令牌"),
            GatewayInjectionDetectedError(message="检测到注入特征", rule="xss", evidence="<script>"),
            GatewayPayloadTooLargeError(message="请求体超过上限", limit=2 * 1024 * 1024),
        ],
    )
    def test_domain_error_payloads_match_domain_error_response_schema(self, exc: DomainError) -> None:
        """400/401/403/413 对应领域异常实例通过 DomainErrorResponse JSON Schema 校验。"""
        response = build_domain_error_response(exc, request_id=_REQUEST_ID)
        body = json.loads(bytes(response.body).decode("utf-8"))
        validator = _schema_validator("DomainErrorResponse")
        errors = list(validator.iter_errors(body))
        assert not errors, f"{type(exc).__name__} 响应不符合 DomainErrorResponse: {errors}"


class TestAccessibilityOpenApiSync:
    """W-05 承载类：docs/api/openapi.yaml ↔ create_app().openapi() 深度双向对账与自检。"""

    @pytest.fixture(scope="class")
    def runtime_spec(self) -> Iterator[dict[str, Any]]:
        """装配真实 FastAPI 应用获取运行时 OpenAPI 3.1 文档（定向暂存 auth_service，严禁 clear_singleton 破坏同 worker 池）。"""
        from src.domain.ports.resolver import get_resolver

        mp = pytest.MonkeyPatch()
        resolver = get_resolver()
        instances = getattr(resolver, "_instances", {})
        swapped_auth = False
        prev_auth: Any = None
        had_prev_auth = False
        try:
            current_secret = os.environ.get("JWT_SECRET_KEY", "")
            if len(current_secret) < 32:
                mp.setenv("JWT_SECRET_KEY", _TEST_JWT_SECRET)
                had_prev_auth = "auth_service" in instances
                prev_auth = instances.pop("auth_service", None)
                swapped_auth = True
            from src.entrypoints.api_app import create_app

            app = create_app()
            yield dict(app.openapi())
        finally:
            mp.undo()
            if swapped_auth:
                if had_prev_auth:
                    instances["auth_service"] = prev_auth
                else:
                    instances.pop("auth_service", None)

    def test_yaml_and_runtime_four_dimensions_match(self, runtime_spec: dict[str, Any]) -> None:
        """深度全维度结构对账：路径方法集、operationId、requestBody/200 字段+类型+required+可空、5 枚举值与 theme 参数。"""
        diffs = _reconcile_accessibility_specs(_spec(), runtime_spec)
        assert not diffs, "yaml 与运行时 OpenAPI 存在漂移:\n" + "\n".join(diffs)

    def test_field_descriptions_match_verbatim(self, runtime_spec: dict[str, Any]) -> None:
        """请求与响应模型全部属性位（含非空 $ref 属性位）description 逐字一致。"""
        diffs = _field_description_diffs(_spec(), runtime_spec)
        assert not diffs, "字段 description 漂移:\n" + "\n".join(diffs)

    def test_reconciler_self_check_detects_mutations(self) -> None:
        """正负内存样本自检：验证对账器对合法镜像通过、对 10 类结构/类型/枚举/operationId 篡改必检出差异。"""
        yaml_spec = _spec()
        synthetic_runtime: dict[str, Any] = {
            "paths": {
                _API_PREFIX + k: copy.deepcopy(v) for k, v in yaml_spec["paths"].items() if k.startswith("/accessibility")
            },
            "components": {"schemas": copy.deepcopy(yaml_spec["components"]["schemas"])},
        }
        assert _reconcile_accessibility_specs(yaml_spec, synthetic_runtime) == []
        assert _field_description_diffs(yaml_spec, synthetic_runtime) == []

        # 负样本 1：删掉响应字段
        bad_field = copy.deepcopy(synthetic_runtime)
        del bad_field["components"]["schemas"]["AccessibilityPreferenceResponse"]["properties"]["is_default"]
        assert _reconcile_accessibility_specs(yaml_spec, bad_field)

        # 负样本 2：放开嵌套请求模型 additionalProperties
        bad_extra = copy.deepcopy(synthetic_runtime)
        bad_extra["components"]["schemas"]["ContrastPairSchema"]["additionalProperties"] = True
        assert _reconcile_accessibility_specs(yaml_spec, bad_extra)

        # 负样本 3：篡改 theme 查询参数枚举
        bad_param = copy.deepcopy(synthetic_runtime)
        bad_param["paths"][f"{_API_PREFIX}/accessibility/tokens"]["get"]["parameters"][0]["schema"]["enum"] = ["light"]
        assert _reconcile_accessibility_specs(yaml_spec, bad_param)

        # 负样本 4：篡改非空 $ref 属性位 description
        bad_desc = copy.deepcopy(synthetic_runtime)
        bad_desc["components"]["schemas"]["AccessibilityTokensResponse"]["properties"]["focus_ring"]["description"] = "已篡改"
        assert _field_description_diffs(yaml_spec, bad_desc)

        # 负样本 5：删除请求模型 required 键
        bad_required = copy.deepcopy(synthetic_runtime)
        bad_required["components"]["schemas"]["HtmlAccessibilityAuditRequest"]["required"] = []
        assert _reconcile_accessibility_specs(yaml_spec, bad_required)

        # 负样本 6：篡改字段 type
        bad_type = copy.deepcopy(synthetic_runtime)
        bad_type["components"]["schemas"]["AccessibilityPreferenceResponse"]["properties"]["font_scale_percent"]["type"] = (
            "string"
        )
        assert _reconcile_accessibility_specs(yaml_spec, bad_type)

        # 负样本 7：篡改字段 format（uuid -> email）
        bad_format = copy.deepcopy(synthetic_runtime)
        bad_format["components"]["schemas"]["AccessibilityPreferenceResponse"]["properties"]["user_id"]["format"] = "email"
        assert _reconcile_accessibility_specs(yaml_spec, bad_format)

        # 负样本 8：破坏可空形态（去掉 anyOf null 分支）
        bad_nullable = copy.deepcopy(synthetic_runtime)
        bad_nullable["components"]["schemas"]["UpdateAccessibilityPreferenceRequest"]["properties"]["high_contrast"] = {
            "type": "boolean",
            "description": "已篡改",
        }
        assert _reconcile_accessibility_specs(yaml_spec, bad_nullable)

        # 负样本 9：ColorVisionMode 枚举混入废弃值 high_contrast
        bad_enum_val = copy.deepcopy(synthetic_runtime)
        bad_enum_val["components"]["schemas"]["ColorVisionMode"]["enum"].append("high_contrast")
        assert _reconcile_accessibility_specs(yaml_spec, bad_enum_val)

        # 负样本 10：operationId 漂移
        bad_op_id = copy.deepcopy(synthetic_runtime)
        bad_op_id["paths"][f"{_API_PREFIX}/accessibility/tokens"]["get"]["operationId"] = "wrongOperationId"
        assert _reconcile_accessibility_specs(yaml_spec, bad_op_id)
