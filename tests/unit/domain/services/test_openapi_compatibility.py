"""Story 7-6 — 领域层 OpenAPI 兼容性判定引擎单元测试（30 类归级 + 型变/安全对照 + 有界性）。

以最小基线规范为夹具，对内存副本逐类注入变更并断言 ``kind`` 与 ``severity``；另有型变与安全易混淆对照
（请求逆变 / 响应协变）、``additionalProperties`` 三值格 16 组、非空联合型变 U1–U11、自引用双侧判环、
深度上限 64、报告上限 1000 与 ``openapi`` / ``info.version`` 守卫。

Author: SISYS Team
"""

from __future__ import annotations

import copy
import dataclasses
from typing import Any, cast

import pytest

from src.domain.exceptions import ValidationError

_BREAKING = "BREAKING"
_NON_BREAKING = "NON_BREAKING"
_INFO = "INFO"


@pytest.fixture
def module() -> Any:
    """延迟加载被测模块。"""
    import importlib

    return importlib.import_module("src.domain.services.openapi_compatibility")


@pytest.fixture
def kinds() -> Any:
    """延迟加载 ``ApiChangeKind`` / ``ChangeSeverity``。"""
    import importlib

    vo = importlib.import_module("src.domain.value_objects.api_contract")
    return vo.ApiChangeKind, vo.ChangeSeverity


def _baseline() -> dict[str, Any]:
    """最小基线规范：``/items/{id}`` GET（query + 对象响应）与 POST（对象请求体 + 200/404）。"""
    return {
        "openapi": "3.1.0",
        "info": {"title": "sisys API", "version": "0.1.0", "description": "d"},
        "servers": [{"url": "http://localhost:8000/api/v1"}],
        "paths": {
            "/items/{id}": {
                "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}],
                "get": {
                    "operationId": "getItem",
                    "summary": "s",
                    "tags": ["items"],
                    "security": [{"Bearer": []}],
                    "parameters": [
                        {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer", "default": 10}},
                        {"name": "verbose", "in": "query", "required": True, "schema": {"type": "boolean"}},
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["id"],
                                        "properties": {
                                            "id": {"type": "string"},
                                            "name": {"type": "string"},
                                            "count": {"type": "integer"},
                                            "tags": {"type": "array", "items": {"type": "string"}},
                                            "meta": {"type": "object", "additionalProperties": {"type": "string"}},
                                        },
                                    }
                                }
                            },
                        },
                        "404": {"description": "x", "content": {"application/json": {"schema": {"type": "object"}}}},
                    },
                },
                "post": {
                    "operationId": "createItem",
                    "summary": "s",
                    "security": [{"Bearer": []}],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["name"],
                                    "properties": {
                                        "name": {"type": "string", "maxLength": 50},
                                        "count": {"type": "integer", "minimum": 0},
                                        "kind": {"type": "string", "enum": ["a", "b"]},
                                        "meta": {"type": "object", "additionalProperties": True},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "201": {"description": "created", "content": {"application/json": {"schema": {"type": "object"}}}},
                        "409": {"description": "x", "content": {"application/json": {"schema": {"type": "object"}}}},
                    },
                },
            }
        },
        "components": {"securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"}}},
    }


def _get(doc: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], doc["paths"]["/items/{id}"]["get"])


def _post(doc: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], doc["paths"]["/items/{id}"]["post"])


def _get_schema(doc: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], _get(doc)["responses"]["200"]["content"]["application/json"]["schema"])


def _post_schema(doc: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], _post(doc)["requestBody"]["content"]["application/json"]["schema"])


def _diff(module: Any, current: dict[str, Any], baseline: dict[str, Any] | None = None) -> Any:
    return module.OpenApiCompatibilityService().diff(current, baseline or _baseline())


def _kinds_of(report: Any) -> dict[str, str]:
    return {change.kind.name: change.severity.name for change in report.changes}


class TestThirtyKindsPositiveSamples:
    """30 类变更逐类正样本：``kind`` 与 ``severity`` 同时断言。"""

    @pytest.mark.parametrize(
        ("kind_name", "severity", "prepare_baseline", "mutate"),
        [
            ("PATH_REMOVED", _BREAKING, None, lambda c: c["paths"].pop("/items/{id}")),
            ("OPERATION_REMOVED", _BREAKING, None, lambda c: c["paths"]["/items/{id}"].pop("post")),
            ("OPERATION_ID_CHANGED", _BREAKING, None, lambda c: _get(c).__setitem__("operationId", "fetchItem")),
            (
                "REQUEST_BODY_ADDED_REQUIRED",
                _BREAKING,
                None,
                lambda c: _get(c).__setitem__(
                    "requestBody", {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}}
                ),
            ),
            ("REQUEST_BODY_REMOVED", _BREAKING, None, lambda c: _post(c).pop("requestBody")),
            (
                "REQUEST_BODY_BECAME_REQUIRED",
                _BREAKING,
                lambda b: _post(b)["requestBody"].__setitem__("required", False),
                lambda c: None,
            ),
            (
                "PARAMETER_ADDED_REQUIRED",
                _BREAKING,
                None,
                lambda c: _get(c)["parameters"].append(
                    {"name": "force", "in": "query", "required": True, "schema": {"type": "boolean"}}
                ),
            ),
            ("PARAMETER_REMOVED", _BREAKING, None, lambda c: _get(c)["parameters"].pop(1)),
            (
                "PARAMETER_CONSTRAINT_TIGHTENED",
                _BREAKING,
                None,
                lambda c: _get(c)["parameters"][0]["schema"].__setitem__("maximum", 5),
            ),
            ("REQUEST_SCHEMA_TIGHTENED", _BREAKING, None, lambda c: _post_schema(c)["required"].append("count")),
            (
                "REQUEST_CONTENT_TYPE_REMOVED",
                _BREAKING,
                lambda b: _post(b)["requestBody"]["content"].__setitem__("text/plain", {"schema": {"type": "string"}}),
                lambda c: None,
            ),
            ("RESPONSE_STATUS_REMOVED", _BREAKING, None, lambda c: _post(c)["responses"].pop("201")),
            (
                "RESPONSE_CONTENT_TYPE_REMOVED",
                _BREAKING,
                lambda b: _get(b)["responses"]["200"]["content"].__setitem__("text/plain", {"schema": {"type": "string"}}),
                lambda c: None,
            ),
            (
                "RESPONSE_SCHEMA_INCOMPATIBLE",
                _BREAKING,
                None,
                lambda c: _get_schema(c)["properties"]["name"].__setitem__("type", ["string", "null"]),
            ),
            ("SECURITY_TIGHTENED", _BREAKING, None, lambda c: _get(c).__setitem__("security", [{"Bearer": [], "OAuth2": []}])),
            (
                "PATH_ADDED",
                _NON_BREAKING,
                None,
                lambda c: c["paths"].__setitem__(
                    "/new", {"get": {"operationId": "newOp", "responses": {"200": {"description": "ok"}}}}
                ),
            ),
            (
                "OPERATION_ADDED",
                _NON_BREAKING,
                None,
                lambda c: c["paths"]["/items/{id}"].__setitem__(
                    "delete", {"operationId": "deleteItem", "responses": {"204": {"description": "n"}}}
                ),
            ),
            (
                "REQUEST_BODY_ADDED_OPTIONAL",
                _NON_BREAKING,
                None,
                lambda c: _get(c).__setitem__(
                    "requestBody", {"required": False, "content": {"application/json": {"schema": {"type": "object"}}}}
                ),
            ),
            (
                "PARAMETER_ADDED_OPTIONAL",
                _NON_BREAKING,
                None,
                lambda c: _get(c)["parameters"].append(
                    {"name": "hint", "in": "query", "required": False, "schema": {"type": "string"}}
                ),
            ),
            (
                "PARAMETER_CONSTRAINT_LOOSENED",
                _NON_BREAKING,
                lambda b: _get(b)["parameters"][0]["schema"].__setitem__("maximum", 5),
                lambda c: None,
            ),
            ("REQUEST_SCHEMA_LOOSENED", _NON_BREAKING, lambda b: _post_schema(b)["required"].append("count"), lambda c: None),
            (
                "REQUEST_CONTENT_TYPE_ADDED",
                _NON_BREAKING,
                None,
                lambda c: _post(c)["requestBody"]["content"].__setitem__("text/plain", {"schema": {"type": "string"}}),
            ),
            (
                "RESPONSE_STATUS_ADDED",
                _NON_BREAKING,
                None,
                lambda c: _get(c)["responses"].__setitem__(
                    "410", {"description": "x", "content": {"application/json": {"schema": {"type": "object"}}}}
                ),
            ),
            ("RESPONSE_ERROR_STATUS_REMOVED", _NON_BREAKING, None, lambda c: _post(c)["responses"].pop("409")),
            (
                "RESPONSE_CONTENT_TYPE_ADDED",
                _NON_BREAKING,
                None,
                lambda c: _get(c)["responses"]["200"]["content"].__setitem__("text/plain", {"schema": {"type": "string"}}),
            ),
            ("RESPONSE_SCHEMA_COMPATIBLE", _NON_BREAKING, None, lambda c: _get_schema(c)["required"].append("name")),
            (
                "SECURITY_LOOSENED",
                _NON_BREAKING,
                lambda b: _get(b).__setitem__("security", [{"Bearer": [], "OAuth2": []}]),
                lambda c: None,
            ),
            (
                "DEPRECATED_OPERATION_REMOVED",
                _NON_BREAKING,
                lambda b: _post(b).__setitem__("deprecated", True),
                lambda c: c["paths"]["/items/{id}"].pop("post"),
            ),
            ("OPERATION_DEPRECATED", _INFO, None, lambda c: _post(c).__setitem__("deprecated", True)),
            ("METADATA_CHANGED", _INFO, None, lambda c: _get(c).__setitem__("summary", "changed")),
        ],
    )
    def test_kind_and_severity(
        self, module: Any, kinds: Any, kind_name: str, severity: str, prepare_baseline: Any, mutate: Any
    ) -> None:
        """注入样本 → 报告含该 ``kind`` 且严重度精确；``is_compatible`` 与破坏性一致。"""
        kind_enum, severity_enum = kinds
        assert kind_enum[kind_name].severity is getattr(severity_enum, severity)
        baseline = _baseline()
        if prepare_baseline is not None:
            prepare_baseline(baseline)
        current = _baseline()
        if mutate is not None:
            mutate(current)
        report = _diff(module, current, baseline)
        detected = _kinds_of(report)
        assert kind_name in detected, (kind_name, detected)
        assert detected[kind_name] == severity
        assert report.is_compatible is (severity != _BREAKING or not any(s == _BREAKING for s in detected.values()))


class TestVarianceContrasts:
    """型变与安全易混淆对照（≥ 10 组）。"""

    @pytest.mark.parametrize(
        ("label", "prepare_baseline", "mutate", "request_kind", "response_kind"),
        [
            (
                "required-field-added",
                None,
                lambda s: s["required"].append("count"),
                "REQUEST_SCHEMA_TIGHTENED",
                "RESPONSE_SCHEMA_COMPATIBLE",
            ),
            (
                "field-nullable",
                None,
                lambda s: s["properties"]["name"].__setitem__("type", ["string", "null"]),
                "REQUEST_SCHEMA_LOOSENED",
                "RESPONSE_SCHEMA_INCOMPATIBLE",
            ),
            (
                "field-non-nullable",
                lambda s: s["properties"]["name"].__setitem__("type", ["string", "null"]),
                lambda s: s["properties"]["name"].__setitem__("type", "string"),
                "REQUEST_SCHEMA_TIGHTENED",
                "RESPONSE_SCHEMA_COMPATIBLE",
            ),
            (
                "integer-to-number",
                None,
                lambda s: s["properties"]["count"].__setitem__("type", "number"),
                "REQUEST_SCHEMA_LOOSENED",
                "RESPONSE_SCHEMA_INCOMPATIBLE",
            ),
            (
                "number-to-integer",
                lambda s: s["properties"]["count"].__setitem__("type", "number"),
                lambda s: s["properties"]["count"].__setitem__("type", "integer"),
                "REQUEST_SCHEMA_TIGHTENED",
                "RESPONSE_SCHEMA_COMPATIBLE",
            ),
            (
                "enum-expanded",
                lambda s: s["properties"]["kind"].__setitem__("enum", ["a"]),
                lambda s: s["properties"]["kind"].__setitem__("enum", ["a", "b"]),
                "REQUEST_SCHEMA_LOOSENED",
                "RESPONSE_SCHEMA_INCOMPATIBLE",
            ),
            (
                "enum-shrunk",
                None,
                lambda s: s["properties"]["kind"].__setitem__("enum", ["a"]),
                "REQUEST_SCHEMA_TIGHTENED",
                "RESPONSE_SCHEMA_COMPATIBLE",
            ),
            (
                "format-added",
                None,
                lambda s: s["properties"]["name"].__setitem__("format", "uuid"),
                "REQUEST_SCHEMA_TIGHTENED",
                "RESPONSE_SCHEMA_COMPATIBLE",
            ),
            (
                "format-removed",
                lambda s: s["properties"]["name"].__setitem__("format", "uuid"),
                None,
                "REQUEST_SCHEMA_LOOSENED",
                "RESPONSE_SCHEMA_INCOMPATIBLE",
            ),
            (
                "min-tightened",
                None,
                lambda s: s["properties"]["count"].__setitem__("minimum", 10),
                "REQUEST_SCHEMA_TIGHTENED",
                "RESPONSE_SCHEMA_COMPATIBLE",
            ),
            (
                "max-loosened",
                lambda s: s["properties"]["name"].__setitem__("maxLength", 20),
                lambda s: s["properties"]["name"].__setitem__("maxLength", 50),
                "REQUEST_SCHEMA_LOOSENED",
                "RESPONSE_SCHEMA_INCOMPATIBLE",
            ),
            (
                "field-removed",
                lambda s: s["properties"].__setitem__("extra", {"type": "string"}),
                None,
                "REQUEST_SCHEMA_TIGHTENED",
                "RESPONSE_SCHEMA_INCOMPATIBLE",
            ),
            (
                "field-added",
                None,
                lambda s: s["properties"].__setitem__("extra", {"type": "string"}),
                None,
                "RESPONSE_SCHEMA_COMPATIBLE",
            ),
        ],
    )
    def test_request_vs_response_direction(
        self, module: Any, label: str, prepare_baseline: Any, mutate: Any, request_kind: str | None, response_kind: str
    ) -> None:
        """同一变更作用于请求体与响应体时归级方向相反。"""
        baseline = _baseline()
        current = _baseline()
        for schema in (_post_schema(baseline), _get_schema(baseline), _post_schema(current), _get_schema(current)):
            schema["properties"].setdefault("kind", {"type": "string", "enum": ["a", "b"]})
        if prepare_baseline is not None:
            prepare_baseline(_post_schema(baseline))
            prepare_baseline(_get_schema(baseline))
        if mutate is not None:
            mutate(_post_schema(current))
            mutate(_get_schema(current))
        detected = _kinds_of(_diff(module, current, baseline))
        if request_kind is None:
            assert not [k for k in detected if k.startswith("REQUEST_SCHEMA")], (label, detected)
        else:
            assert detected.get(request_kind) is not None or request_kind in detected, (label, detected, request_kind)
            assert detected[request_kind] == ("BREAKING" if request_kind.endswith("TIGHTENED") else "NON_BREAKING")
        assert response_kind in detected, (label, detected)
        assert detected[response_kind] == ("BREAKING" if response_kind.endswith("INCOMPATIBLE") else "NON_BREAKING")

    def test_security_or_vs_and(self, module: Any) -> None:
        """``security`` 列表新增 OR 项 = NON_BREAKING；单项内新增 AND 键 = BREAKING。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        _get(current)["security"] = [{"Bearer": []}, {"OAuth2": []}]
        detected = _kinds_of(_diff(module, current, baseline))
        assert detected.get("SECURITY_LOOSENED") == "NON_BREAKING"
        baseline2 = _baseline()
        current2 = copy.deepcopy(baseline2)
        _get(current2)["security"] = [{"Bearer": [], "OAuth2": []}]
        detected2 = _kinds_of(_diff(module, current2, baseline2))
        assert detected2.get("SECURITY_TIGHTENED") == "BREAKING"

    def test_security_to_none_is_loosened(self, module: Any) -> None:
        """受保护 → 无认证（``security: []``）= SECURITY_LOOSENED。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        _get(current)["security"] = []
        assert _kinds_of(_diff(module, current, baseline)).get("SECURITY_LOOSENED") == "NON_BREAKING"

    def test_readonly_writeonly_symmetry(self, module: Any) -> None:
        """``readOnly`` 属性在请求侧跳过；``writeOnly`` 属性在响应侧跳过。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        _post_schema(current)["properties"]["name"]["type"] = "integer"
        _post_schema(current)["properties"]["name"]["readOnly"] = True
        _get_schema(current)["properties"]["name"]["type"] = "integer"
        _get_schema(current)["properties"]["name"]["writeOnly"] = True
        detected = _kinds_of(_diff(module, current, baseline))
        assert "REQUEST_SCHEMA_TIGHTENED" not in detected
        assert "RESPONSE_SCHEMA_INCOMPATIBLE" not in detected

    def test_optional_request_body_added_is_non_breaking(self, module: Any) -> None:
        """可选请求体新增 = NON_BREAKING（与必填新增 BREAKING 对照）。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        _get(current)["requestBody"] = {"required": False, "content": {"application/json": {"schema": {"type": "object"}}}}
        assert _kinds_of(_diff(module, current, baseline)).get("REQUEST_BODY_ADDED_OPTIONAL") == "NON_BREAKING"

    def test_path_removed_all_deprecated_downgrades_per_operation(self, module: Any) -> None:
        """路径下全部操作已弃用 → 逐操作降级为 DEPRECATED_OPERATION_REMOVED，不报 PATH_REMOVED。"""
        baseline = _baseline()
        _get(baseline)["deprecated"] = True
        _post(baseline)["deprecated"] = True
        current = copy.deepcopy(baseline)
        current["paths"].pop("/items/{id}")
        report = _diff(module, current, baseline)
        detected = _kinds_of(report)
        assert "DEPRECATED_OPERATION_REMOVED" in detected
        assert "PATH_REMOVED" not in detected
        assert report.allowed_removal_count == 2
        assert report.is_compatible is True

    def test_parameter_deprecated_removal_is_loosened(self, module: Any) -> None:
        """基线已标 ``deprecated: true`` 的参数被移除 → PARAMETER_CONSTRAINT_LOOSENED。"""
        baseline = _baseline()
        _get(baseline)["parameters"][1]["deprecated"] = True
        current = copy.deepcopy(baseline)
        _get(current)["parameters"].pop(1)
        detected = _kinds_of(_diff(module, current, baseline))
        assert "PARAMETER_CONSTRAINT_LOOSENED" in detected and "PARAMETER_REMOVED" not in detected

    def test_deprecated_path_mixed_reports_path_removed(self, module: Any) -> None:
        """路径下仅部分操作弃用 → 仍报 PATH_REMOVED（BREAKING）。"""
        baseline = _baseline()
        _get(baseline)["deprecated"] = True
        current = copy.deepcopy(baseline)
        current["paths"].pop("/items/{id}")
        detected = _kinds_of(_diff(module, current, baseline))
        assert "PATH_REMOVED" in detected and "DEPRECATED_OPERATION_REMOVED" in detected

    def test_parameter_required_true_to_false_loosened(self, module: Any) -> None:
        """参数 ``required`` true→false = LOOSENED；false→true = TIGHTENED。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        _get(current)["parameters"][1]["required"] = False
        assert _kinds_of(_diff(module, current, baseline)).get("PARAMETER_CONSTRAINT_LOOSENED") == "NON_BREAKING"
        current2 = copy.deepcopy(baseline)
        _get(current2)["parameters"][0]["required"] = True
        detected2 = _kinds_of(_diff(module, current2, baseline))
        assert detected2.get("PARAMETER_CONSTRAINT_TIGHTENED") == "BREAKING"
        assert "PARAMETER_ADDED_REQUIRED" not in detected2

    def test_media_types_case_insensitive(self, module: Any) -> None:
        """媒体类型键按 RFC 9110 小写归一：``Application/JSON`` ≡ ``application/json``。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        body = _post(current)["requestBody"]["content"]
        body["Application/JSON"] = body.pop("application/json")
        detected = _kinds_of(_diff(module, current, baseline))
        assert "REQUEST_CONTENT_TYPE_REMOVED" not in detected and "REQUEST_CONTENT_TYPE_ADDED" not in detected

    def test_parameter_in_or_style_change_is_tightened(self, module: Any) -> None:
        """参数 ``in`` 位置变化与 ``style``/``explode`` 变化 = BREAKING。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        _get(current)["parameters"][1]["in"] = "header"
        assert _kinds_of(_diff(module, current, baseline)).get("PARAMETER_CONSTRAINT_TIGHTENED") == "BREAKING"
        current2 = copy.deepcopy(baseline)
        _get(current2)["parameters"][1]["style"] = "form"
        _get(current2)["parameters"][1]["explode"] = False
        detected2 = _kinds_of(_diff(module, current2, baseline))
        assert detected2.get("PARAMETER_CONSTRAINT_TIGHTENED") == "BREAKING"

    def test_default_response_key_merged_into_error_face(self, module: Any) -> None:
        """``default`` 响应键并入错误面（禁 ``int('default')``）。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        _get(current)["responses"]["default"] = {
            "description": "x",
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
        assert _kinds_of(_diff(module, current, baseline)).get("RESPONSE_STATUS_ADDED") == "NON_BREAKING"

    def test_only_http_methods_traversed(self, module: Any) -> None:
        """Path Item 的 ``parameters``/``summary``/``x-*`` 不被当作操作。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        current["paths"]["/items/{id}"]["summary"] = "changed"
        current["paths"]["/items/{id}"]["x-note"] = {"a": 1}
        assert _kinds_of(_diff(module, current, baseline)) == {}


class TestAdditionalPropertiesLattice:
    """``additionalProperties`` 三值格 ⊥ < σ < ⊤（请求侧 8 组 + 响应侧 8 组）。"""

    @pytest.mark.parametrize(
        ("label", "before", "after", "severity"),
        [
            ("top-to-top", True, True, None),
            ("top-to-bottom", True, False, _BREAKING),
            ("top-to-sigma", True, {"type": "string"}, _BREAKING),
            ("bottom-to-bottom", False, False, None),
            ("bottom-to-top", False, True, _NON_BREAKING),
            ("bottom-to-sigma", False, {"type": "string"}, _NON_BREAKING),
            ("sigma-to-top", {"type": "string"}, True, _NON_BREAKING),
            ("sigma-to-sigma-tightened", {"type": "number"}, {"type": "integer"}, _BREAKING),
        ],
    )
    def test_request_side(self, module: Any, label: str, before: Any, after: Any, severity: str | None) -> None:
        """请求侧：``AP_old <: AP_new`` 成立 = 放宽/无变更，否则收紧。"""
        baseline = _baseline()
        _post_schema(baseline)["properties"]["meta"]["additionalProperties"] = before
        current = copy.deepcopy(baseline)
        _post_schema(current)["properties"]["meta"]["additionalProperties"] = after
        detected = _kinds_of(_diff(module, current, baseline))
        if severity is None:
            assert not [k for k in detected if k.startswith("REQUEST_SCHEMA")], (label, detected)
        else:
            expected = "REQUEST_SCHEMA_TIGHTENED" if severity == _BREAKING else "REQUEST_SCHEMA_LOOSENED"
            assert expected in detected, (label, detected)

    @pytest.mark.parametrize(
        ("label", "before", "after", "severity"),
        [
            ("top-to-top", True, True, None),
            ("top-to-bottom", True, False, _NON_BREAKING),
            ("top-to-sigma", True, {"type": "string"}, _NON_BREAKING),
            ("bottom-to-bottom", False, False, None),
            ("bottom-to-top", False, True, _BREAKING),
            ("bottom-to-sigma", False, {"type": "string"}, _BREAKING),
            ("sigma-to-top", {"type": "string"}, True, _BREAKING),
            ("sigma-to-sigma-narrowed", {"type": "number"}, {"type": "integer"}, _NON_BREAKING),
        ],
    )
    def test_response_side(self, module: Any, label: str, before: Any, after: Any, severity: str | None) -> None:
        """响应侧：``AP_new <: AP_old`` 成立 = 兼容/无变更，否则不兼容。"""
        baseline = _baseline()
        _get_schema(baseline)["properties"]["meta"]["additionalProperties"] = before
        current = copy.deepcopy(baseline)
        _get_schema(current)["properties"]["meta"]["additionalProperties"] = after
        detected = _kinds_of(_diff(module, current, baseline))
        if severity is None:
            assert not [k for k in detected if k.startswith("RESPONSE_SCHEMA")], (label, detected)
        else:
            expected = "RESPONSE_SCHEMA_INCOMPATIBLE" if severity == _BREAKING else "RESPONSE_SCHEMA_COMPATIBLE"
            assert expected in detected, (label, detected)

    def test_omitted_equals_true(self, module: Any) -> None:
        """省略 ≡ true ≡ {}：三种写法互相无变更。"""
        for left, right in ((None, True), (True, {}), ({}, None)):
            baseline = _baseline()
            if left is not None:
                _post_schema(baseline)["properties"]["meta"]["additionalProperties"] = left
            current = copy.deepcopy(baseline)
            if right is not None:
                _post_schema(current)["properties"]["meta"]["additionalProperties"] = right
            assert not [k for k in _kinds_of(_diff(module, current, baseline)) if k.startswith("REQUEST_SCHEMA")], (left, right)

    def test_sigma_object_not_collapsed_to_true(self, module: Any) -> None:
        """σ(schema 对象) 不坍缩为 ⊤：值 schema 新增必填属性（收紧）可检出。"""
        baseline = _baseline()
        _post_schema(baseline)["properties"]["meta"]["additionalProperties"] = {
            "type": "object",
            "properties": {"k": {"type": "string"}},
        }
        current = copy.deepcopy(baseline)
        _post_schema(current)["properties"]["meta"]["additionalProperties"] = {
            "type": "object",
            "required": ["k"],
            "properties": {"k": {"type": "string"}},
        }
        assert "REQUEST_SCHEMA_TIGHTENED" in _kinds_of(_diff(module, current, baseline))


class TestUnionVariance:
    """非空联合按语言包含判定（分支无序配对、``oneOf ⊂ anyOf``、分支数增减非判据）。"""

    def _spec_with_union(self, keyword: str, branches: list[Any]) -> dict[str, Any]:
        doc = _baseline()
        _get_schema(doc)["properties"]["uni"] = {keyword: copy.deepcopy(branches)}
        _post_schema(doc)["properties"]["uni"] = {keyword: copy.deepcopy(branches)}
        return doc

    @pytest.mark.parametrize(
        ("label", "keyword", "before", "after", "request_kind", "response_kind"),
        [
            ("U1 expand", "anyOf", [{"type": "string"}], [{"type": "string"}, {"type": "integer"}], _NON_BREAKING, _BREAKING),
            ("U2 shrink", "anyOf", [{"type": "string"}, {"type": "integer"}], [{"type": "string"}], _BREAKING, _NON_BREAKING),
            ("U3 language-equal", "anyOf", [{"type": "number"}], [{"type": "number"}, {"type": "integer"}], None, None),
            ("U4 anyOf-to-oneOf", "anyOf", [{"type": "string"}, {"type": "integer"}], "oneOf", _BREAKING, _NON_BREAKING),
            (
                "U8 nullable-branch-removed",
                "anyOf",
                [{"type": "string"}, {"type": "null"}],
                [{"type": "string"}],
                _BREAKING,
                _NON_BREAKING,
            ),
            ("U9 branch-type-widened", "anyOf", [{"type": "integer"}], [{"type": "number"}], _NON_BREAKING, _BREAKING),
            ("U10 branch-type-narrowed", "anyOf", [{"type": "number"}], [{"type": "integer"}], _BREAKING, _NON_BREAKING),
        ],
    )
    def test_union_direction(
        self, module: Any, label: str, keyword: str, before: list[Any], after: Any, request_kind: str | None, response_kind: str
    ) -> None:
        """联合语言扩大/收窄在请求与响应两侧归级相反。"""
        baseline = self._spec_with_union(keyword, before)
        current = copy.deepcopy(baseline)
        if isinstance(after, str):
            for schema in (_get_schema(current), _post_schema(current)):
                schema["properties"]["uni"] = {after: copy.deepcopy(before)}
        else:
            for schema in (_get_schema(current), _post_schema(current)):
                schema["properties"]["uni"] = {keyword: copy.deepcopy(after)}
        detected = _kinds_of(_diff(module, current, baseline))
        if request_kind is None:
            assert not [k for k in detected if k.startswith("REQUEST_SCHEMA")], (label, detected)
        else:
            assert ("REQUEST_SCHEMA_TIGHTENED" if request_kind == _BREAKING else "REQUEST_SCHEMA_LOOSENED") in detected, (
                label,
                detected,
            )
        if response_kind is None:
            assert not [k for k in detected if k.startswith("RESPONSE_SCHEMA")], (label, detected)
        else:
            assert (
                "RESPONSE_SCHEMA_INCOMPATIBLE" if response_kind == _BREAKING else "RESPONSE_SCHEMA_COMPATIBLE"
            ) in detected, (
                label,
                detected,
            )

    def test_one_of_to_any_of(self, module: Any) -> None:
        """U5 ``oneOf→anyOf``：请求放宽 / 响应扩大。"""
        baseline = self._spec_with_union("oneOf", [{"type": "string"}, {"type": "integer"}])
        current = copy.deepcopy(baseline)
        for schema in (_get_schema(current), _post_schema(current)):
            schema["properties"]["uni"] = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
        detected = _kinds_of(_diff(module, current, baseline))
        assert "REQUEST_SCHEMA_LOOSENED" in detected and "RESPONSE_SCHEMA_INCOMPATIBLE" in detected

    def test_branch_order_irrelevant(self, module: Any) -> None:
        """分支无序：交换分支顺序不构成变更。"""
        baseline = self._spec_with_union("anyOf", [{"type": "string"}, {"type": "integer"}])
        current = copy.deepcopy(baseline)
        for schema in (_get_schema(current), _post_schema(current)):
            schema["properties"]["uni"]["anyOf"].reverse()
        assert not [k for k in _kinds_of(_diff(module, current, baseline)) if "SCHEMA" in k]

    def test_null_union_equals_type_list(self, module: Any) -> None:
        """``anyOf [T, null]`` ≡ ``type: [T, null]``；与 ``type: T`` 不等价。"""
        baseline = self._spec_with_union("anyOf", [{"type": "string"}, {"type": "null"}])
        current = copy.deepcopy(baseline)
        for schema in (_get_schema(current), _post_schema(current)):
            schema["properties"]["uni"] = {"type": ["string", "null"]}
        assert not [k for k in _kinds_of(_diff(module, current, baseline)) if "SCHEMA" in k]
        current2 = copy.deepcopy(baseline)
        for schema in (_get_schema(current2), _post_schema(current2)):
            schema["properties"]["uni"] = {"type": "string"}
        detected = _kinds_of(_diff(module, current2, baseline))
        assert "REQUEST_SCHEMA_TIGHTENED" in detected and "RESPONSE_SCHEMA_COMPATIBLE" in detected

    def test_const_reduces_to_enum(self, module: Any) -> None:
        """``const: X`` 归约为 ``enum: [X]``。"""
        baseline = self._spec_with_union("anyOf", [{"const": "a"}, {"type": "null"}])
        current = copy.deepcopy(baseline)
        for schema in (_get_schema(current), _post_schema(current)):
            schema["properties"]["uni"] = {"anyOf": [{"enum": ["a"]}, {"type": "null"}]}
        assert not [k for k in _kinds_of(_diff(module, current, baseline)) if "SCHEMA" in k]

    def test_all_of_flattened(self, module: Any) -> None:
        """``allOf`` 合并展平：``allOf [{type: string}, {maxLength: 5}]`` ≡ ``{type: string, maxLength: 5}``。"""
        baseline = self._spec_with_union("anyOf", [{"allOf": [{"type": "string"}, {"maxLength": 5}]}, {"type": "null"}])
        current = copy.deepcopy(baseline)
        for schema in (_get_schema(current), _post_schema(current)):
            schema["properties"]["uni"] = {"anyOf": [{"type": "string", "maxLength": 5}, {"type": "null"}]}
        assert not [k for k in _kinds_of(_diff(module, current, baseline)) if "SCHEMA" in k]


class TestBoundedness:
    """线性复杂度与有界性：双侧判环、深度上限、报告截断、入参守卫。"""

    def test_self_reference_does_not_overflow_and_reports_first_level(self, module: Any) -> None:
        """自引用 ``$ref`` 双侧判环不溢出；首层字段差异不漏报。"""
        doc = _baseline()
        doc["components"]["schemas"] = {
            "Node": {
                "type": "object",
                "required": ["code"],
                "properties": {
                    "code": {"type": "string"},
                    "cause": {"oneOf": [{"$ref": "#/components/schemas/Node"}, {"type": "null"}]},
                },
            }
        }
        _get_schema(doc)["properties"]["meta"] = {"$ref": "#/components/schemas/Node"}
        baseline = copy.deepcopy(doc)
        current = copy.deepcopy(doc)
        current["components"]["schemas"]["Node"]["properties"]["code"]["type"] = "integer"
        report = _diff(module, current, baseline)
        assert "RESPONSE_SCHEMA_INCOMPATIBLE" in _kinds_of(report)
        assert _diff(module, copy.deepcopy(doc), copy.deepcopy(doc)).changes == ()

    def test_memoization_not_id_based(self, module: Any) -> None:
        """同一 ``$ref`` 多次出现（不同 dict 身份）按引用串记忆化，结果稳定。"""
        doc = _baseline()
        doc["components"]["schemas"] = {"Shared": {"type": "object", "properties": {"v": {"type": "integer"}}}}
        _get_schema(doc)["properties"]["a"] = {"$ref": "#/components/schemas/Shared"}
        _get_schema(doc)["properties"]["b"] = {"$ref": "#/components/schemas/Shared"}
        report = _diff(module, copy.deepcopy(doc), copy.deepcopy(doc))
        assert report.changes == ()

    def test_deep_schema_bounded_report(self, module: Any) -> None:
        """深度 > 64 的嵌套 schema 返回带 ``location`` 的有界报告而非 ``RecursionError``。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        node = _get_schema(current)
        for _ in range(80):
            node["properties"]["deep"] = {"type": "object", "properties": {"leaf": {"type": "integer"}}}
            node = node["properties"]["deep"]
        report = _diff(module, current, baseline)
        assert all(isinstance(change.location, str) for change in report.changes)
        assert report.is_compatible is True

    def test_difference_beyond_depth_cap_is_bounded(self, module: Any) -> None:
        """深度 > 64 处的差异不被遍历（有界报告，``is_compatible`` 为真）。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        base_node = _get_schema(baseline)
        cur_node = _get_schema(current)
        for _ in range(80):
            base_node["properties"]["deep"] = {"type": "object", "properties": {}}
            cur_node["properties"]["deep"] = {"type": "object", "properties": {}}
            base_node = base_node["properties"]["deep"]
            cur_node = cur_node["properties"]["deep"]
        base_node["properties"]["leaf"] = {"type": "string"}
        cur_node["properties"]["leaf"] = {"type": "integer"}
        report = _diff(module, current, baseline)
        assert report.is_compatible is True, [c.kind.name for c in report.changes]

    def test_extremely_deep_schema_does_not_overflow(self, module: Any) -> None:
        """1500 层嵌套 schema diff 不抛 ``RecursionError``。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        base_node = _get_schema(baseline)
        cur_node = _get_schema(current)
        for _ in range(1500):
            base_node["properties"]["deep"] = {"type": "object", "properties": {}}
            cur_node["properties"]["deep"] = {"type": "object", "properties": {}}
            base_node = base_node["properties"]["deep"]
            cur_node = cur_node["properties"]["deep"]
        base_node["properties"]["leaf"] = {"type": "string"}
        cur_node["properties"]["leaf"] = {"type": "integer"}
        report = _diff(module, current, baseline)
        assert report.is_compatible is True

    def test_report_truncated_over_one_thousand(self, module: Any) -> None:
        """``changes`` 超过 1000 条按 ``location`` 字典序截断且 ``truncated=True``。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        for index in range(1200):
            current["paths"][f"/extra/{index:04d}"] = {
                "get": {"operationId": f"extra{index}", "summary": "s", "responses": {"200": {"description": "ok"}}}
            }
        report = _diff(module, current, baseline)
        assert len(report.changes) == 1000
        assert report.truncated is True
        assert [change.location for change in report.changes] == sorted(change.location for change in report.changes)

    def test_invalid_openapi_or_version_raises_201(self, module: Any) -> None:
        """``openapi`` 非 3.1.0 或 ``info.version`` 非核心 SemVer 抛 201；入参非映射抛 201。"""
        baseline = _baseline()
        current = copy.deepcopy(baseline)
        current["openapi"] = "3.0.3"
        with pytest.raises(ValidationError):
            _diff(module, current, baseline)
        current = copy.deepcopy(baseline)
        current["info"]["version"] = "01.0.0"
        with pytest.raises(ValidationError):
            _diff(module, current, baseline)
        with pytest.raises(ValidationError):
            _diff(module, cast(Any, "not-a-mapping"), baseline)

    def test_report_and_change_are_frozen(self, module: Any) -> None:
        """报告与变更项为冻结 dataclass。"""
        report: Any = _diff(module, _baseline(), _baseline())
        assert dataclasses.is_dataclass(report.__class__) and report.__dataclass_params__.frozen
        assert (report.baseline_version, report.current_version) == ("0.1.0", "0.1.0")

    def test_change_location_is_json_pointer(self, module: Any) -> None:
        """``location`` 为 JSON Pointer 风格（``/paths/~1items~1{id}/get/operationId``）。"""
        current = _baseline()
        _get(current)["operationId"] = "fetchItem"
        report = _diff(module, current)
        change = next(c for c in report.changes if c.kind.name == "OPERATION_ID_CHANGED")
        assert change.location == "/paths/~1items~1{id}/get/operationId"
        assert (change.baseline_value, change.current_value) == ("getItem", "fetchItem")


class TestEngineBranchCoverage:
    """引擎分支补全：info / 安全方案定义 / ``$ref`` 解析 / 数组 / 空核心 / ``default`` 键 / 请求体放宽。"""

    def test_info_metadata_change(self, module: Any) -> None:
        """``info.title`` / ``info.description`` 变更 → ``METADATA_CHANGED``。"""
        current = _baseline()
        current["info"]["title"] = "sisys API v2"
        current["info"]["description"] = "changed"
        detected = _kinds_of(_diff(module, current))
        assert detected.get("METADATA_CHANGED") == _INFO

    def test_security_scheme_definition_change_and_removal(self, module: Any) -> None:
        """安全方案 ``scheme`` 变更与方案删除 → ``SECURITY_TIGHTENED``。"""
        current = _baseline()
        current["components"]["securitySchemes"]["Bearer"]["scheme"] = "digest"
        assert _kinds_of(_diff(module, current)).get("SECURITY_TIGHTENED") == _BREAKING
        current = _baseline()
        current["components"]["securitySchemes"].pop("Bearer")
        report = _diff(module, current)
        assert "SECURITY_TIGHTENED" in _kinds_of(report)
        assert any(c.location == "/components/securitySchemes/Bearer" for c in report.changes)

    def test_ref_properties_resolved_on_both_sides(self, module: Any) -> None:
        """``$ref`` 属性两侧就地解引用后比较：被引用 schema 类型放宽 → 响应不兼容、请求放宽。"""
        doc = _baseline()
        doc["components"]["schemas"] = {"Shared": {"type": "object", "properties": {"v": {"type": "integer"}}}}
        _get_schema(doc)["properties"]["meta"] = {"$ref": "#/components/schemas/Shared"}
        _post_schema(doc)["properties"]["meta"] = {"$ref": "#/components/schemas/Shared"}
        current = copy.deepcopy(doc)
        current["components"]["schemas"]["Shared"]["properties"]["v"]["type"] = "number"
        detected = _kinds_of(_diff(module, current, doc))
        assert detected.get("RESPONSE_SCHEMA_INCOMPATIBLE") == _BREAKING
        assert detected.get("REQUEST_SCHEMA_LOOSENED") == _NON_BREAKING

    def test_external_or_dangling_ref_raises_201(self, module: Any) -> None:
        """非 ``#/`` 引用或悬空引用 → ``ValidationError``。"""
        doc = _baseline()
        _get_schema(doc)["properties"]["meta"] = {"$ref": "https://example.com/x#/A"}
        with pytest.raises(ValidationError):
            _diff(module, copy.deepcopy(doc), doc)
        doc = _baseline()
        _get_schema(doc)["properties"]["meta"] = {"$ref": "#/components/schemas/Ghost"}
        with pytest.raises(ValidationError):
            _diff(module, copy.deepcopy(doc), doc)

    def test_array_items_prefix_and_bounds(self, module: Any) -> None:
        """数组 ``items`` 型变、``prefixItems`` 长度增减与 ``minItems``/``maxItems``/``uniqueItems`` 变更。"""
        doc = _baseline()
        _post_schema(doc)["properties"]["tags"] = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 10}
        _get_schema(doc)["properties"]["tags"] = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 10}
        doc["paths"]["/items/{id}"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]["tags"][
            "items"
        ] = {"type": "number"}
        _get_schema(doc)["properties"]["tags"]["items"] = {"type": "number"}
        current = copy.deepcopy(doc)
        _post_schema(current)["properties"]["tags"]["items"]["type"] = "integer"
        _get_schema(current)["properties"]["tags"]["items"]["type"] = "integer"
        detected = _kinds_of(_diff(module, current, doc))
        assert detected.get("REQUEST_SCHEMA_TIGHTENED") == _BREAKING
        assert detected.get("RESPONSE_SCHEMA_COMPATIBLE") == _NON_BREAKING
        current = copy.deepcopy(doc)
        _post_schema(current)["properties"]["tags"]["minItems"] = 2
        _get_schema(current)["properties"]["tags"]["maxItems"] = 5
        _post_schema(current)["properties"]["tags"]["uniqueItems"] = True
        detected = _kinds_of(_diff(module, current, doc))
        assert detected.get("REQUEST_SCHEMA_TIGHTENED") == _BREAKING
        assert detected.get("RESPONSE_SCHEMA_COMPATIBLE") == _NON_BREAKING
        current = copy.deepcopy(doc)
        for schema in (_post_schema(current), _get_schema(current)):
            schema["properties"]["tags"] = {"type": "array", "prefixItems": [{"type": "string"}]}
        doc2 = copy.deepcopy(doc)
        for schema in (_post_schema(doc2), _get_schema(doc2)):
            schema["properties"]["tags"] = {"type": "array", "prefixItems": [{"type": "string"}]}
        for schema in (_post_schema(current), _get_schema(current)):
            schema["properties"]["tags"] = {"type": "array", "prefixItems": [{"type": "string"}, {"type": "integer"}]}
        detected = _kinds_of(_diff(module, current, doc2))
        assert detected.get("REQUEST_SCHEMA_TIGHTENED") == _BREAKING
        assert detected.get("RESPONSE_SCHEMA_COMPATIBLE") == _NON_BREAKING

    def test_object_vs_scalar_is_incomparable(self, module: Any) -> None:
        """对象 ↔ 标量互换 → 请求收紧 / 响应不兼容（不可比）。"""
        current = _baseline()
        _post_schema(current)["properties"]["meta"] = {"type": "string"}
        _get_schema(current)["properties"]["meta"] = {"type": "string"}
        detected = _kinds_of(_diff(module, current))
        assert detected.get("REQUEST_SCHEMA_TIGHTENED") == _BREAKING
        assert detected.get("RESPONSE_SCHEMA_INCOMPATIBLE") == _BREAKING

    def test_empty_core_vs_typed_core(self, module: Any) -> None:
        """空 schema（``{}``）与具类型 schema 互换：请求 ``{}→string`` 收紧、响应 ``string→{}`` 不兼容。"""
        doc = _baseline()
        _post_schema(doc)["properties"]["meta"] = {}
        _get_schema(doc)["properties"]["meta"] = {"type": "string"}
        current = copy.deepcopy(doc)
        _post_schema(current)["properties"]["meta"] = {"type": "string"}
        _get_schema(current)["properties"]["meta"] = {}
        detected = _kinds_of(_diff(module, current, doc))
        assert detected.get("REQUEST_SCHEMA_TIGHTENED") == _BREAKING
        assert detected.get("RESPONSE_SCHEMA_INCOMPATIBLE") == _BREAKING

    def test_default_response_key_added_and_removed(self, module: Any) -> None:
        """``default`` 响应键按字符串键比较：新增 → ``RESPONSE_STATUS_ADDED``；移除 → ``RESPONSE_ERROR_STATUS_REMOVED``。"""
        current = _baseline()
        _get(current)["responses"]["default"] = {
            "description": "x",
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
        assert _kinds_of(_diff(module, current)).get("RESPONSE_STATUS_ADDED") == _NON_BREAKING
        baseline = _baseline()
        _get(baseline)["responses"]["default"] = {
            "description": "x",
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
        current = _baseline()
        assert _kinds_of(_diff(module, current, baseline)).get("RESPONSE_ERROR_STATUS_REMOVED") == _NON_BREAKING

    def test_request_body_became_optional_is_loosened(self, module: Any) -> None:
        """请求体 ``required`` true→false → ``REQUEST_SCHEMA_LOOSENED``。"""
        current = _baseline()
        _post(current)["requestBody"]["required"] = False
        assert _kinds_of(_diff(module, current)).get("REQUEST_SCHEMA_LOOSENED") == _NON_BREAKING

    def test_new_path_with_operations_reports_both(self, module: Any) -> None:
        """新增路径及其操作 → ``PATH_ADDED`` + ``OPERATION_ADDED``。"""
        current = _baseline()
        current["paths"]["/new"] = {
            "get": {"operationId": "newOp", "summary": "s", "responses": {"200": {"description": "ok"}}}
        }
        report = _diff(module, current)
        detected = _kinds_of(report)
        assert detected.get("PATH_ADDED") == _NON_BREAKING
        assert detected.get("OPERATION_ADDED") == _NON_BREAKING
        assert any(c.location == "/paths/~1new/get" for c in report.changes)

    def test_readonly_added_property_skipped_on_request_and_writeonly_on_response(self, module: Any) -> None:
        """新增 ``readOnly`` 属性在请求侧跳过；新增 ``writeOnly`` 属性在响应侧跳过。"""
        current = _baseline()
        _post_schema(current)["properties"]["ro"] = {"type": "string", "readOnly": True}
        _get_schema(current)["properties"]["wo"] = {"type": "string", "writeOnly": True}
        detected = _kinds_of(_diff(module, current))
        assert "REQUEST_SCHEMA_TIGHTENED" not in detected
        assert "RESPONSE_SCHEMA_INCOMPATIBLE" not in detected

    def test_one_of_to_any_of_via_subtype_pairing(self, module: Any) -> None:
        """``oneOf``→``anyOf`` 多分支配对：请求放宽、响应扩大；反向分支类型收窄经 ``_is_subtype`` 判定。"""
        doc = _baseline()
        for schema in (_post_schema(doc), _get_schema(doc)):
            schema["properties"]["uni"] = {"oneOf": [{"type": "string"}, {"type": "integer"}]}
        current = copy.deepcopy(doc)
        for schema in (_post_schema(current), _get_schema(current)):
            schema["properties"]["uni"] = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
        detected = _kinds_of(_diff(module, current, doc))
        assert detected.get("REQUEST_SCHEMA_LOOSENED") == _NON_BREAKING
        assert detected.get("RESPONSE_SCHEMA_INCOMPATIBLE") == _BREAKING
        current = copy.deepcopy(doc)
        for schema in (_post_schema(current), _get_schema(current)):
            schema["properties"]["uni"] = {"oneOf": [{"type": "string"}, {"type": "number"}]}
        detected = _kinds_of(_diff(module, current, doc))
        assert detected.get("REQUEST_SCHEMA_LOOSENED") == _NON_BREAKING
        assert detected.get("RESPONSE_SCHEMA_INCOMPATIBLE") == _BREAKING

    def test_sigma_object_property_and_required_changes(self, module: Any) -> None:
        """σ 对象：属性删除 / 新增 / ``required`` 变化双向判定（不坍缩为 ⊤）。"""
        doc = _baseline()
        _post_schema(doc)["properties"]["meta"] = {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "required": ["k"],
                "properties": {"k": {"type": "string"}, "x": {"type": "integer"}},
            },
        }
        current = copy.deepcopy(doc)
        _post_schema(current)["properties"]["meta"]["additionalProperties"]["properties"].pop("x")
        assert "REQUEST_SCHEMA_LOOSENED" in _kinds_of(_diff(module, current, doc))
        current = copy.deepcopy(doc)
        _post_schema(current)["properties"]["meta"]["additionalProperties"]["properties"]["y"] = {"type": "string"}
        assert "REQUEST_SCHEMA_TIGHTENED" in _kinds_of(_diff(module, current, doc))
        current = copy.deepcopy(doc)
        _post_schema(current)["properties"]["meta"]["additionalProperties"]["required"] = []
        assert "REQUEST_SCHEMA_LOOSENED" in _kinds_of(_diff(module, current, doc))
        current = copy.deepcopy(doc)
        _post_schema(current)["properties"]["meta"]["additionalProperties"]["required"] = ["k", "x"]
        assert "REQUEST_SCHEMA_TIGHTENED" in _kinds_of(_diff(module, current, doc))

    def test_object_subtype_branches(self, module: Any) -> None:
        """``_object_subtype``：必填属性缺失 / AP 格 / 数组 items 子类型经联合分支配对间接覆盖。"""
        doc = _baseline()
        for schema in (_post_schema(doc), _get_schema(doc)):
            schema["properties"]["uni"] = {
                "anyOf": [
                    {
                        "type": "object",
                        "properties": {"a": {"type": "string"}},
                        "required": ["a"],
                        "additionalProperties": False,
                    },
                    {"type": "integer"},
                ]
            }
        current = copy.deepcopy(doc)
        for schema in (_post_schema(current), _get_schema(current)):
            schema["properties"]["uni"] = {
                "anyOf": [
                    {
                        "type": "object",
                        "properties": {"a": {"type": "string"}},
                        "required": ["a"],
                        "additionalProperties": {"type": "string"},
                    },
                    {"type": "integer"},
                    {"type": "array", "items": {"type": "string"}},
                ]
            }
        detected = _kinds_of(_diff(module, current, doc))
        assert detected.get("REQUEST_SCHEMA_LOOSENED") == _NON_BREAKING
        assert detected.get("RESPONSE_SCHEMA_INCOMPATIBLE") == _BREAKING


class TestLatticePrimitives:
    """格基础原语白盒：``_is_subtype`` / ``_compare_sigma`` / ``_normalize`` / ``_bound_verdict`` / 三值格。"""

    def _svc(self, module: Any) -> Any:
        return module.OpenApiCompatibilityService()

    def _ctx(self, module: Any, current: Any, baseline: Any) -> Any:
        return module._Context(current, baseline)

    def test_is_subtype_union_keyword_and_branch_pairing(self, module: Any) -> None:
        """``oneOf ⊂ anyOf``、关键字不同不兼容、分支逐对包含、数组 items 递归。"""
        svc = self._svc(module)
        ctx = self._ctx(module, {"openapi": "3.1.0"}, {"openapi": "3.1.0"})
        assert svc._is_subtype(
            ctx, {"oneOf": [{"type": "string"}, {"type": "integer"}]}, {"anyOf": [{"type": "string"}, {"type": "number"}]}, 0
        )
        assert not svc._is_subtype(
            ctx, {"anyOf": [{"type": "string"}, {"type": "integer"}]}, {"oneOf": [{"type": "string"}, {"type": "integer"}]}, 0
        )
        assert svc._is_subtype(ctx, {"anyOf": [{"type": "string"}]}, {"oneOf": [{"type": "string"}]}, 0)
        assert not svc._is_subtype(
            ctx, {"anyOf": [{"type": "string"}, {"type": "object"}]}, {"anyOf": [{"type": "integer"}]}, 0
        )
        assert svc._is_subtype(
            ctx, {"type": "array", "items": {"type": "integer"}}, {"type": "array", "items": {"type": "number"}}, 0
        )
        assert not svc._is_subtype(
            ctx, {"type": "array", "items": {"type": "string"}}, {"type": "array", "items": {"type": "integer"}}, 0
        )
        assert not svc._is_subtype(ctx, {"type": "string"}, {"type": "array", "items": {"type": "string"}}, 0)
        assert not svc._is_subtype(ctx, True, {"type": "string"}, 0)
        assert svc._is_subtype(ctx, {"type": "string"}, True, 0)
        assert svc._is_subtype(ctx, True, True, 0)

    def test_is_subtype_object_required_and_readonly(self, module: Any) -> None:
        """对象宽度子类型：必填缺失 / readOnly 跳过 / AP 格。"""
        svc = self._svc(module)
        ctx = self._ctx(module, {"openapi": "3.1.0"}, {"openapi": "3.1.0"})
        wide = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "ro": {"type": "string", "readOnly": True}},
            "required": ["a"],
        }
        assert svc._is_subtype(
            ctx, {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a", "b"]}, wide, 0
        )
        assert not svc._is_subtype(ctx, {"type": "object", "properties": {"b": {"type": "string"}}}, wide, 0)
        assert not svc._is_subtype(ctx, {"type": "object", "properties": {"a": {"type": "string"}}}, wide, 0)
        strict = {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": False}
        assert not svc._is_subtype(
            ctx, {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": True}, strict, 0
        )
        assert svc._is_subtype(
            ctx,
            {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": False},
            {"type": "object", "additionalProperties": {"type": "string"}},
            0,
        )
        assert svc._is_subtype(
            ctx,
            {"type": "object", "additionalProperties": {"type": "integer"}},
            {"type": "object", "additionalProperties": {"type": "number"}},
            0,
        )
        assert not svc._is_subtype(
            ctx,
            {"type": "object", "additionalProperties": {"type": "number"}},
            {"type": "object", "additionalProperties": {"type": "integer"}},
            0,
        )

    def test_is_subtype_cycle_and_depth(self, module: Any) -> None:
        """双侧 ``$ref`` 访问栈判环与深度上限。"""
        svc = self._svc(module)
        doc = {
            "openapi": "3.1.0",
            "components": {"schemas": {"N": {"type": "object", "properties": {"next": {"$ref": "#/components/schemas/N"}}}}},
        }
        ctx = self._ctx(module, doc, doc)
        assert svc._is_subtype(ctx, {"$ref": "#/components/schemas/N"}, {"$ref": "#/components/schemas/N"}, 0)
        assert svc._is_subtype(ctx, {"type": "string"}, {"type": "integer"}, module.MAX_SCHEMA_DEPTH + 1)
        assert (
            svc._compare_schema(
                ctx, {"type": "string"}, {"type": "integer"}, "request", "/x", None, None, module.MAX_SCHEMA_DEPTH + 1
            )
            == "EQ"
        )

    def test_normalize_edge_forms(self, module: Any) -> None:
        """``_normalize``：True/False/None/字符串/多类型列表/const 与 enum 并存/allOf 空分支。"""
        n = module._normalize
        assert n(None) == (True, None)
        assert n(True) == (True, None)
        assert n(False) == (False, None)
        assert n("string") == (True, {"type": "string"})
        assert n(123) == (True, None)
        nullable, core = n({"type": ["string", "integer", "null"]})
        assert nullable is True and core is not None and core["type"] == ["string", "integer"]
        _, core = n({"const": "a", "enum": ["a", "b"]})
        assert core is not None and core["enum"] == ["a", "b"]
        _, core = n({"allOf": [{"type": "string"}, {"maxLength": 5}, {"maxLength": 3}]})
        assert core is not None and core["maxLength"] == 3 and core["type"] == "string"
        _, core = n({"description": "only"})
        assert core is None

    def test_bound_verdict_and_sigma(self, module: Any) -> None:
        """``_bound_verdict`` 边界方向与 ``_compare_sigma`` 三态。"""
        assert module._bound_verdict("minimum", 1, 2) == "SUB"
        assert module._bound_verdict("maximum", 10, 5) == "SUB"
        assert module._bound_verdict("minimum", None, 1) == "SUB"
        assert module._bound_verdict("maximum", 1, None) == "SUPER"
        assert module._bound_verdict("minItems", 1, 1) == "EQ"
        ctx = self._ctx(module, {"openapi": "3.1.0"}, {"openapi": "3.1.0"})
        assert module._compare_sigma(ctx, {"type": "number"}, {"type": "integer"}, 0) == "SUB"
        assert module._compare_sigma(ctx, {"type": "integer"}, {"type": "number"}, 0) == "SUPER"
        assert module._compare_sigma(ctx, {"type": "string"}, {"type": "integer"}, 0) == "INC"
        assert module._compare_sigma(ctx, {"type": "string"}, {"type": ["string", "null"]}, 0) == "SUPER"
        assert module._compare_sigma(ctx, {"type": "string"}, {"description": "x"}, 0) == "SUPER"

    def test_resolve_pointer_errors(self, module: Any) -> None:
        """``_resolve_pointer``：非 ``#/`` 前缀与不可解析段均抛 201；列表下标解析成功。"""
        with pytest.raises(ValidationError):
            module._resolve_pointer({}, "other.yaml")
        with pytest.raises(ValidationError):
            module._resolve_pointer({"a": {}}, "#/a/b")
        with pytest.raises(ValidationError):
            module._resolve_pointer({"a": []}, "#/a/0")
        assert module._resolve_pointer({"a": [{"x": 1}]}, "#/a/0") == {"x": 1}
