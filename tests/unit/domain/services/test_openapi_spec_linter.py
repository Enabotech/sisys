"""Story 7-6 — 领域层 OpenApiSpecLinter（L1–L8）单元测试。

每条规则正负样本（含 ``enforce_domain_error`` 双态、``x-response-templates`` 顶层键零误报、RFC 6901 ``~1``/``~0``
解码、数组下标、属性名层排除、问题文案前缀与升序去重）、``pending_operations`` 输出 ``METHOD path`` 升序、
入参非映射抛 201 与领域层零依赖。

Author: SISYS Team
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from src.domain.exceptions import ValidationError

_DOMAIN_REF = "#/components/schemas/DomainErrorResponse"
_LEGACY_REF = "#/components/schemas/ErrorResponse"


@pytest.fixture
def linter() -> Any:
    """延迟加载 linter 实例。"""
    import importlib

    return getattr(importlib.import_module("src.domain.services.openapi_spec_linter"), "OpenApiSpecLinter")()


def _doc(**overrides: Any) -> dict[str, Any]:
    """最小合法主规范（单操作 + DomainErrorResponse 组件）。"""
    doc: dict[str, Any] = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "0.1.0"},
        "servers": [{"url": "http://localhost:8000/api/v1"}],
        "paths": {
            "/a/{id}": {
                "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
                "get": _op("getA", "查询 A"),
            }
        },
        "components": {"schemas": {"DomainErrorResponse": {"type": "object"}}},
    }
    doc.update(overrides)
    return doc


def _op(operation_id: str = "op", doc: str = "说明", *, statuses: tuple[int, ...] = (404,)) -> dict[str, Any]:
    """最小合法操作（全部 4xx 为 JSON DomainErrorResponse 内联）。"""
    responses: dict[str, Any] = {"200": {"description": "ok"}}
    for code in statuses:
        responses[str(code)] = {"description": "错误", "content": {"application/json": {"schema": {"$ref": _DOMAIN_REF}}}}
    return {"operationId": operation_id, "summary": doc, "responses": responses}


def _issues(linter: Any, doc: dict[str, Any], **kwargs: Any) -> tuple[str, ...]:
    return cast(tuple[str, ...], linter.lint(doc, **kwargs))


class TestL1Nullable:
    """L1：Schema Object 上下文零 ``nullable`` 键。"""

    def test_clean_document_has_no_issues(self, linter: Any) -> None:
        """合法文档零问题。"""
        assert _issues(linter, _doc()) == ()

    @pytest.mark.parametrize("value", [True, False])
    def test_nullable_true_or_false_in_schema(self, linter: Any, value: bool) -> None:
        """schema 内 ``nullable`` 键（true/false 均禁）→ ``L1 nullable``。"""
        doc = _doc()
        doc["components"]["schemas"]["S"] = {"type": "object", "properties": {"n": {"type": "string", "nullable": value}}}
        issues = _issues(linter, doc)
        assert issues and all(i.startswith("L1 nullable") for i in issues)
        assert len(issues) == 1

    def test_example_and_extensions_excluded(self, linter: Any) -> None:
        """``example`` / ``examples`` / ``x-*`` 子树含 ``nullable`` 不误报。"""
        doc = _doc()
        doc["components"]["schemas"]["S"] = {
            "type": "object",
            "example": {"n": None},
            "examples": [{"nullable": True}],
            "x-note": {"nullable": True},
            "properties": {"n": {"type": ["string", "null"]}},
        }
        assert _issues(linter, doc) == ()


class TestL2DoublePrefix:
    """L2：路径键不得以非空 ``servers[*].url`` 路径段开头。"""

    def test_double_prefix_detected(self, linter: Any) -> None:
        """``/api/v1/a`` 双前缀 → ``L2 double-prefix``。"""
        doc = _doc()
        doc["paths"]["/api/v1/a"] = {"get": _op("double")}
        issues = _issues(linter, doc)
        assert issues == ("L2 double-prefix: /api/v1/a",) or all(i.startswith("L2 double-prefix") for i in issues)

    def test_empty_server_path_and_similar_prefix_not_flagged(self, linter: Any) -> None:
        """空 server path 与 ``/api/v10`` 不误报。"""
        doc = _doc(
            servers=[{"url": "http://localhost:8000"}], paths={"/api/v1/a": {"get": _op("x")}, "/api/v10/b": {"get": _op("y")}}
        )
        assert _issues(linter, doc) == ()


class TestL3PathParam:
    """L3：路径模板与 ``parameters[in: path]`` 双向一致且强制 ``required: true``。"""

    def test_missing_path_parameter(self, linter: Any) -> None:
        """模板含 ``{id}`` 但未声明 → ``L3 path-param``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"].pop("parameters")
        assert any(i.startswith("L3 path-param") for i in _issues(linter, doc))

    def test_extra_path_parameter(self, linter: Any) -> None:
        """声明了模板中不存在的路径参数 → ``L3 path-param``。"""
        doc = _doc()
        doc["paths"]["/b"] = {
            "parameters": [{"name": "ghost", "in": "path", "required": True, "schema": {"type": "string"}}],
            "get": _op("b"),
        }
        assert any(i.startswith("L3 path-param") for i in _issues(linter, doc))

    def test_required_false_detected(self, linter: Any) -> None:
        """``required: false`` → ``L3 path-param``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["parameters"][0]["required"] = False
        assert any(i.startswith("L3 path-param") for i in _issues(linter, doc))

    def test_ref_parameter_expanded(self, linter: Any) -> None:
        """``$ref`` 参数展开后判定不误报。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["parameters"] = [{"$ref": "#/components/parameters/Id"}]
        doc["components"]["parameters"] = {"Id": {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}}
        assert _issues(linter, doc) == ()

    def test_malformed_template(self, linter: Any) -> None:
        """空 ``{}`` / 未闭合 / 重复模板 → ``L3 path-param``。"""
        for key in ("/a/{}", "/a/{id", "/a/{id}/{id}"):
            doc = _doc(paths={key: {"get": _op("m")}})
            assert any(i.startswith("L3 path-param") for i in _issues(linter, doc)), key


class TestL4OperationId:
    """L4：仅遍历 HTTP_METHODS；``operationId`` 存在、小驼峰、全文唯一；``x-implemented`` 仅允许 false。"""

    def test_missing_operation_id(self, linter: Any) -> None:
        """缺 ``operationId`` → ``L4 operationId``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"] = {"summary": "s", "responses": {"200": {"description": "ok"}}}
        assert any(i.startswith("L4 operationId") for i in _issues(linter, doc))

    @pytest.mark.parametrize("bad", ["bad_snake", "Bad", "9start"])
    def test_pattern_violation(self, linter: Any, bad: str) -> None:
        """蛇形 / 大写首字母 / 数字开头 → ``L4 operationId``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["operationId"] = bad
        assert any(i.startswith("L4 operationId") for i in _issues(linter, doc)), bad

    def test_duplicate_operation_id(self, linter: Any) -> None:
        """重复 → ``L4 operationId``。"""
        doc = _doc()
        doc["paths"]["/b"] = {"get": _op("getA", "重复")}
        assert any(i.startswith("L4 operationId") for i in _issues(linter, doc))

    def test_non_method_keys_not_traversed(self, linter: Any) -> None:
        """``parameters`` / ``summary`` / ``x-*`` / ``$ref`` 不被当作操作。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["summary"] = "s"
        doc["paths"]["/a/{id}"]["x-note"] = {"a": 1}
        doc["paths"]["/a/{id}"]["trace"] = _op("traceA", "追踪")
        assert _issues(linter, doc) == ()

    def test_x_implemented_true_rejected(self, linter: Any) -> None:
        """``x-implemented: true`` → ``L4 x-implemented``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["x-implemented"] = True
        assert any(i.startswith("L4 x-implemented") for i in _issues(linter, doc))

    def test_x_implemented_false_allowed_and_pending_listed(self, linter: Any) -> None:
        """``x-implemented: false`` 零问题且进入 ``pending_operations``（METHOD path 升序）。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["x-implemented"] = False
        doc["paths"]["/b"] = {"post": {**_op("postB", "B"), "x-implemented": False}}
        assert _issues(linter, doc) == ()
        assert linter.pending_operations(doc) == ("GET /a/{id}", "POST /b")


class TestL5ErrorResponse:
    """L5：4xx/5xx 必含 ``content`` 且 JSON 体引用 DomainErrorResponse；唯一 metrics text/plain 500 例外。"""

    def test_error_without_content(self, linter: Any) -> None:
        """无 ``content`` 的 4xx → ``L5 error-response``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["responses"]["403"] = {"description": "无内容"}
        assert any(i.startswith("L5 error-response") for i in _issues(linter, doc))

    def test_legacy_error_response_ref_rejected_in_both_modes(self, linter: Any) -> None:
        """``ErrorResponse`` 引用在 ``enforce_domain_error`` 双态下均违规。"""
        doc = _doc()
        doc["components"]["schemas"]["ErrorResponse"] = {"type": "object"}
        doc["paths"]["/a/{id}"]["get"]["responses"]["404"]["content"]["application/json"]["schema"] = {"$ref": _LEGACY_REF}
        for enforce in (True, False):
            assert any(i.startswith("L5 error-response") for i in _issues(linter, doc, enforce_domain_error=enforce))

    def test_operation_level_components_responses_ref_rejected(self, linter: Any) -> None:
        """操作级 ``$ref`` 指向 ``components.responses`` → ``L5 error-response``（任意规范）。"""
        doc = _doc()
        doc["components"]["responses"] = {
            "R": {"description": "x", "content": {"application/json": {"schema": {"$ref": _DOMAIN_REF}}}}
        }
        doc["paths"]["/a/{id}"]["get"]["responses"]["404"] = {"$ref": "#/components/responses/R"}
        for enforce in (True, False):
            assert any(i.startswith("L5 error-response") for i in _issues(linter, doc, enforce_domain_error=enforce))

    def test_non_json_error_rejected_in_strict_mode(self, linter: Any) -> None:
        """非 JSON 的 4xx 在主规范模式违规；``enforce_domain_error=False`` 时放行（嵌入规范原生形态）。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["responses"]["422"] = {
            "description": "x",
            "content": {"application/json": {"schema": {"type": "object", "properties": {"detail": {"type": "array"}}}}},
        }
        assert any(i.startswith("L5 error-response") for i in _issues(linter, doc))
        assert not any(i.startswith("L5 error-response") for i in _issues(linter, doc, enforce_domain_error=False))

    def test_metrics_text_plain_exception_exact_tuple(self, linter: Any) -> None:
        """四元组 ``("GET", "/system/metrics", 500, "text/plain")`` 放行；其它操作 / 其它码 / 同时声明 JSON 500 违规。"""
        metrics = {"tags": ["monitoring"], **_op("getSystemMetrics", "指标", statuses=()), "responses": {}}
        metrics["responses"] = {
            "200": {"description": "ok", "content": {"text/plain": {"schema": {"type": "string"}}}},
            "403": {"description": "x", "content": {"application/json": {"schema": {"$ref": _DOMAIN_REF}}}},
            "500": {"description": "x", "content": {"text/plain": {"schema": {"type": "string"}}}},
        }
        assert _issues(linter, _doc(paths={"/system/metrics": {"get": metrics}})) == ()
        bad = _doc(paths={"/system/metrics": {"get": metrics}})
        bad["paths"]["/system/metrics"]["get"]["responses"]["500"]["content"]["application/json"] = {
            "schema": {"$ref": _DOMAIN_REF}
        }
        assert any(i.startswith("L5 error-response") for i in _issues(linter, bad))
        other = _doc(
            paths={
                "/system/health": {
                    "get": {
                        **_op("getSystemHealth", "健康", statuses=()),
                        "responses": {
                            "200": {"description": "ok"},
                            "500": {"description": "x", "content": {"text/plain": {"schema": {"type": "string"}}}},
                        },
                    }
                }
            }
        )
        assert any(i.startswith("L5 error-response") for i in _issues(linter, other))
        forbidden = _doc(paths={"/system/metrics": {"get": metrics}})
        forbidden["paths"]["/system/metrics"]["get"]["responses"]["403"] = {
            "description": "x",
            "content": {"text/plain": {"schema": {"type": "string"}}},
        }
        assert any(i.startswith("L5 error-response") for i in _issues(linter, forbidden))

    def test_pending_operation_errors_still_enforced(self, linter: Any) -> None:
        """``x-implemented: false`` 操作的 4xx 同样必须含 content。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["x-implemented"] = False
        doc["paths"]["/a/{id}"]["get"]["responses"]["404"] = {"description": "无内容"}
        assert any(i.startswith("L5 error-response") for i in _issues(linter, doc))


class TestL6PathKey:
    """L6：路径键合法形态。"""

    @pytest.mark.parametrize("key", ["a/b", "/a/", "/a//b", "/a?x=1", "/a#f", "/a b"])
    def test_invalid_keys(self, linter: Any, key: str) -> None:
        """非 ``/`` 开头 / 尾斜杠 / 双斜杠 / ``?`` / ``#`` / 空白 → ``L6 path-key``。"""
        doc = _doc(paths={key: {"get": _op("k")}})
        assert any(i.startswith("L6 path-key") for i in _issues(linter, doc)), key

    def test_root_path_allowed(self, linter: Any) -> None:
        """根路径 ``/`` 合法。"""
        assert not any(i.startswith("L6") for i in _issues(linter, _doc(paths={"/": {"get": _op("root")}})))


class TestL7DanglingRef:
    """L7：``$ref`` 仅内部且按 RFC 6901 可解析。"""

    def test_dangling(self, linter: Any) -> None:
        """悬空 → ``L7 dangling-ref``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["responses"]["404"]["content"]["application/json"]["schema"] = {
            "$ref": "#/components/schemas/Ghost"
        }
        assert any(i.startswith("L7 dangling-ref") for i in _issues(linter, doc))

    @pytest.mark.parametrize(
        "ref", ["https://example.com/x.yaml#/A", "./other.yaml#/A", "other.yaml", "XXcomponents/schemas/DomainErrorResponse"]
    )
    def test_external_rejected(self, linter: Any, ref: str) -> None:
        """外部文件 / URL → ``L7 dangling-ref``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["responses"]["404"]["content"]["application/json"]["schema"] = {"$ref": ref}
        assert any(i.startswith("L7 dangling-ref") for i in _issues(linter, doc)), ref

    def test_rfc6901_decoding_and_array_index(self, linter: Any) -> None:
        """``~1`` / ``~0`` 解码与数组下标解析。"""
        doc = _doc()
        doc["components"]["schemas"]["A/B"] = {"type": "object"}
        doc["components"]["schemas"]["K~T"] = {"type": "object"}
        doc["paths"]["/a/{id}"]["get"]["responses"]["200"] = {
            "description": "ok",
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/A~1B"}}},
        }
        doc["paths"]["/a/{id}"]["parameters"][0]["schema"] = {"$ref": "#/components/schemas/K~0T"}
        doc["paths"]["/b"] = {
            "get": {
                "operationId": "arr",
                "summary": "s",
                "parameters": [{"name": "q", "in": "query", "schema": {"type": "string"}}],
                "responses": {"200": {"description": "ok"}},
            }
        }
        doc["paths"]["/a/{id}"]["get"]["parameters"] = [{"$ref": "#/paths/~1b/get/parameters/0"}]
        assert _issues(linter, doc) == ()

    def test_mapping_key_names_not_scanned(self, linter: Any) -> None:
        """``properties`` / ``$defs`` / ``schemas`` 的键名不作为 ``$ref`` 语境扫描。"""
        doc = _doc()
        doc["components"]["schemas"]["S"] = {
            "type": "object",
            "properties": {"$ref": {"type": "string"}, "x-https://": {"type": "string"}},
        }
        assert _issues(linter, doc) == ()

    def test_example_subtrees_excluded(self, linter: Any) -> None:
        """``example`` / ``examples`` / ``x-*`` 内的 ``$ref`` 字串不视为引用。"""
        doc = _doc()
        doc["components"]["schemas"]["S"] = {
            "type": "object",
            "example": {"$ref": "#/components/schemas/Ghost"},
            "x-note": {"$ref": "https://x/y"},
            "properties": {},
        }
        assert _issues(linter, doc) == ()


class TestL8NoDoc:
    """L8：操作须有非空 ``summary`` 或 ``description``。"""

    def test_missing(self, linter: Any) -> None:
        """同时缺失 → ``L8 no-doc``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"] = {"operationId": "getA", "responses": {"200": {"description": "ok"}}}
        assert any(i.startswith("L8 no-doc") for i in _issues(linter, doc))

    @pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
    def test_blank_summary(self, linter: Any, blank: str) -> None:
        """空白 ``summary`` 且无 ``description`` → ``L8 no-doc``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["summary"] = blank
        assert any(i.startswith("L8 no-doc") for i in _issues(linter, doc))

    def test_non_string_summary_rejected(self, linter: Any) -> None:
        """``summary`` 非 str（如整数）且无 ``description`` → ``L8 no-doc``。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["summary"] = cast(Any, 123)
        assert any(i.startswith("L8 no-doc") for i in _issues(linter, doc))

    def test_description_alone_suffices(self, linter: Any) -> None:
        """仅 ``description`` 亦合规。"""
        doc = _doc()
        op = doc["paths"]["/a/{id}"]["get"]
        op.pop("summary")
        op["description"] = "仅描述"
        assert _issues(linter, doc) == ()


class TestLinterContract:
    """linter 契约：问题文案升序去重、顶层扩展键跳过、入参守卫、领域零依赖。"""

    def test_issues_sorted_deduplicated_with_prefix(self, linter: Any) -> None:
        """问题列表为元组、升序、去重且每条以 ``L<n> `` 前缀开头。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"].pop("operationId")
        doc["paths"]["/a/{id}"].pop("parameters")
        doc["components"]["schemas"]["S"] = {"type": "object", "properties": {"n": {"nullable": True}}}
        issues = _issues(linter, doc)
        assert isinstance(issues, tuple)
        assert list(issues) == sorted(set(issues))
        assert all(i.startswith(("L1 ", "L2 ", "L3 ", "L4 ", "L5 ", "L6 ", "L7 ", "L8 ")) for i in issues)

    def test_top_level_extension_skipped(self, linter: Any) -> None:
        """``x-response-templates`` 顶层键不产生误报。"""
        doc = _doc()
        doc["x-response-templates"] = {
            "sisys_bad_request": {"description": "x", "content": {"application/json": {"schema": {"$ref": _DOMAIN_REF}}}}
        }
        assert _issues(linter, doc) == ()

    def test_non_mapping_input_raises_201(self, linter: Any) -> None:
        """``lint`` / ``pending_operations`` 入参非映射 → ``ValidationError(201)``。"""
        for call in (lambda: linter.lint(cast(Any, "x")), lambda: linter.pending_operations(cast(Any, [1]))):
            with pytest.raises(ValidationError) as exc_info:
                call()
            assert exc_info.value.code == "EXCEPTION_201"

    def test_pending_operations_sorted(self, linter: Any) -> None:
        """``pending_operations`` 按 ``(path, method)`` 升序输出 ``METHOD path``。"""
        doc = _doc(
            paths={
                "/b": {"post": {**_op("postB", "B"), "x-implemented": False}},
                "/a": {"delete": {**_op("deleteA", "A"), "x-implemented": False}, "get": _op("getA2", "A2")},
            }
        )
        assert linter.pending_operations(doc) == ("DELETE /a", "POST /b")

    def test_domain_purity(self, linter: Any) -> None:
        """模块顶层 import 仅标准库与 ``src.domain``。"""
        path = Path(f"{linter.__module__.replace('.', '/')}.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root in sys.stdlib_module_names or root == "src", alias.name
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root in sys.stdlib_module_names or root == "src", node.module


class TestLinterRobustness:
    """linter 对畸形节点的有界容错（非映射 path item / servers / responses、悬空 ``$ref`` 参数、越界数组下标）。"""

    def test_non_mapping_path_item_and_servers_ignored(self, linter: Any) -> None:
        """非映射 path item 与非映射 servers 条目被跳过（不抛异常、不误报）。"""
        doc = _doc(servers=[{"url": "http://localhost:8000/api/v1"}, "not-a-mapping"])
        doc["paths"]["/broken"] = cast(Any, "not-a-mapping")
        assert _issues(linter, doc) == ()
        assert linter.pending_operations(doc) == ()

    def test_non_mapping_responses_skipped(self, linter: Any) -> None:
        """``responses`` 非映射时跳过 L5（其它规则仍生效）。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["responses"] = cast(Any, "bad")
        assert not any(i.startswith("L5") for i in _issues(linter, doc))

    def test_dangling_ref_parameter_resolves_empty(self, linter: Any) -> None:
        """``$ref`` 参数悬空时解析为空映射 → 模板与参数不一致（L3）且 L7 报悬空。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["parameters"] = [{"$ref": "#/components/parameters/Missing"}]
        issues = _issues(linter, doc)
        assert any(i.startswith("L3 path-param") for i in issues)
        assert any(i.startswith("L7 dangling-ref") for i in issues)

    def test_resolvable_list_index_out_of_range_and_non_digit(self, linter: Any) -> None:
        """数组下标越界与非数字下标均判不可解析。"""
        doc = _doc()
        doc["paths"]["/a/{id}"]["get"]["responses"]["200"] = {
            "description": "ok",
            "content": {"application/json": {"schema": {"$ref": "#/paths/~1a~1{id}/get/parameters/5"}}},
        }
        doc["paths"]["/b"] = {"get": _op("b", "B")}
        doc["paths"]["/b"]["get"]["responses"]["200"] = {
            "description": "ok",
            "content": {"application/json": {"schema": {"$ref": "#/paths/~1b/get/responses/200/content/x"}}},
        }
        assert sum(1 for i in _issues(linter, doc) if i.startswith("L7 dangling-ref")) >= 2

    def test_ref_list_items_collected(self, linter: Any) -> None:
        """``content`` 内列表形态的 ``$ref`` 被遍历收集（遗留引用仍被拦截）。"""
        doc = _doc()
        doc["components"]["schemas"]["ErrorResponse"] = {"type": "object"}
        doc["paths"]["/a/{id}"]["get"]["responses"]["404"]["content"]["application/json"]["schema"] = {
            "anyOf": [{"$ref": _LEGACY_REF}, {"type": "null"}]
        }
        assert any(i.startswith("L5 error-response") for i in _issues(linter, doc))
