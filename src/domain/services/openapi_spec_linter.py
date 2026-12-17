"""领域层 OpenAPI 规范纯净度 linter（Story 7-6）。

纯标准库实现 ``OpenApiSpecLinter``（L1–L8，``openapi-spec-validator`` 不覆盖的语义只能由本 linter 承载）：

=====  ==========================================================================================================
规则    判定
=====  ==========================================================================================================
L1      Schema Object 上下文内任意节点含 ``nullable`` 键（true/false 均禁；排除 ``example``/``examples``/``x-*``）
L2      路径键以非空 ``servers[*].url`` 路径段开头（双前缀，段边界匹配；空路径段与 ``/api/v10`` 不误伤）
L3      路径模板语法合法且与合并后的 ``parameters[in: path]`` 双向一致、全部 ``required: true``
L4      仅遍历 ``HTTP_METHODS``；``operationId`` 全文唯一且匹配 ``OPERATION_ID_PATTERN``；``x-implemented`` 仅允许 false
L5      (a) 主规范：每个操作（含待实现）的每个 4xx/5xx 必含 ``content`` 且 JSON 体引用 ``DomainErrorResponse``；
        (b) 唯一例外四元组 ``("GET", "/system/metrics", 500, "text/plain")``（须为字符串 schema 且禁同时声明 JSON 500）；
        (c) 任意规范：禁 ``$ref`` 指向 ``ErrorResponse`` 与操作级 ``$ref`` 指向 ``components.responses``
L6      路径键以 ``/`` 开头、不含 ``//`` / ``?`` / ``#`` / 空白，非根路径不以 ``/`` 结尾
L7      ``$ref`` 以 ``#/`` 开头并按 RFC 6901 可解析（键名层与 ``example``/``x-*`` 子树不入扫描）
L8      操作同时缺有效 ``summary`` 与 ``description``（须为 str 且 ``.strip()`` 非空）
=====  ==========================================================================================================

问题文案以 ``L<n> <slug>: <location>`` 形式升序去重返回；顶层 ``x-*`` 扩展键（如 ``x-response-templates``）不入扫描。

零外部依赖：仅 Python 标准库与 ``src.domain.*``。

Author: SISYS Team
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote, urlsplit

from src.domain.exceptions import ValidationError
from src.domain.value_objects.api_contract import HTTP_METHODS, OPERATION_ID_PATTERN

_DOMAIN_ERROR_REF = "#/components/schemas/DomainErrorResponse"
_LEGACY_ERROR_REF = "#/components/schemas/ErrorResponse"
_COMPONENTS_RESPONSES_PREFIX = "#/components/responses/"
_METRICS_TEXT_PLAIN_EXCEPTION = ("GET", "/system/metrics", 500, "text/plain")
_EXCLUDED_SUBTREES = frozenset({"example", "examples"})
_OPERATION_ID_RE = re.compile(OPERATION_ID_PATTERN)
_TEMPLATE_RE = re.compile(r"\{([^{}]*)\}")
_FORBIDDEN_PATH_CHARS = re.compile(r"[?#\s]")
_MAX_NODES = 200_000


class OpenApiSpecLinter:
    """OpenAPI 3.1 规范纯净度 linter（纯领域服务，无状态，迭代式遍历有界）。"""

    def lint(self, document: Mapping[str, Any], *, enforce_domain_error: bool = True) -> tuple[str, ...]:
        """执行 L1–L8 纯净度检查。

        Args:
            document: 已解析的 OpenAPI 文档映射
            enforce_domain_error: 主规范置真（L5 要求 4xx/5xx JSON 体引用 ``DomainErrorResponse``）；
                嵌入微服务规范置假（保留禁 ``ErrorResponse`` 与禁操作级 ``components.responses`` ``$ref``）

        Returns:
            问题文案元组（升序去重）

        Raises:
            ValidationError: EXCEPTION_201——入参非映射
        """
        if not isinstance(document, Mapping):
            raise ValidationError(message="规范文档须为映射", context={"field": "document", "reason": "lint 入参非映射"})
        issues: set[str] = set()
        budget = [_MAX_NODES]
        seen_operation_ids: dict[str, str] = {}
        self._lint_nullable(document, document, issues, budget)
        prefix = self._server_prefix(document)
        for path_key, path_item in (document.get("paths") or {}).items():
            if not isinstance(path_item, Mapping):
                continue
            if prefix and (path_key == prefix or path_key.startswith(f"{prefix}/")):
                issues.add(f"L2 double-prefix: {path_key}")
            if not self._path_key_valid(path_key):
                issues.add(f"L6 path-key: {path_key}")
            merged_path_params = self._collect_path_parameters(path_item, document)
            for method in HTTP_METHODS:
                operation = path_item.get(method)
                if not isinstance(operation, Mapping):
                    continue
                where = f"{method.upper()} {path_key}"
                operation_id = operation.get("operationId")
                if isinstance(operation_id, str) and operation_id in seen_operation_ids:
                    issues.add(f"L4 operationId: {where} 与 {seen_operation_ids[operation_id]} 重复")
                elif isinstance(operation_id, str):
                    seen_operation_ids[operation_id] = where
                merged_params = self._merge_parameters(document, merged_path_params, operation)
                self._lint_operation(document, path_item, operation, where, merged_params, enforce_domain_error, issues, budget)
        self._lint_refs(document, document, issues, budget)
        return tuple(sorted(issues))

    def pending_operations(self, document: Mapping[str, Any]) -> tuple[str, ...]:
        """返回 ``x-implemented: false`` 的操作清单（``METHOD path``，按 ``(path, method)`` 升序）。

        Raises:
            ValidationError: EXCEPTION_201——入参非映射
        """
        if not isinstance(document, Mapping):
            raise ValidationError(
                message="规范文档须为映射", context={"field": "document", "reason": "pending_operations 入参非映射"}
            )
        pending: list[tuple[str, str]] = []
        for path_key, path_item in (document.get("paths") or {}).items():
            if not isinstance(path_item, Mapping):
                continue
            for method in HTTP_METHODS:
                operation = path_item.get(method)
                if isinstance(operation, Mapping) and operation.get("x-implemented") is False:
                    pending.append((path_key, method.upper()))
        return tuple(f"{method} {path_key}" for path_key, method in sorted(pending))

    # ------------------------------------------------------------------ L1

    def _lint_nullable(
        self, node: Any, document: Mapping[str, Any], issues: set[str], budget: list[int], path: str = ""
    ) -> None:
        """L1：Schema Object 上下文内任意 ``nullable`` 键（排除 example/examples/x-*）。"""
        if budget[0] <= 0 or not isinstance(node, Mapping):
            return
        budget[0] -= 1
        if "nullable" in node and not any(
            part in _EXCLUDED_SUBTREES or part.startswith("x-") for part in path.split("/") if part
        ):
            issues.add(f"L1 nullable: {path or '/'}")
        for key, value in node.items():
            if key in _EXCLUDED_SUBTREES or (isinstance(key, str) and key.startswith("x-")):
                continue
            self._lint_nullable(value, document, issues, budget, f"{path}/{key}")

    # ------------------------------------------------------------------ L3 / L4 / L5 / L8

    def _lint_operation(
        self,
        document: Mapping[str, Any],
        path_item: Mapping[str, Any],
        operation: Mapping[str, Any],
        where: str,
        merged_path_params: list[Mapping[str, Any]],
        enforce_domain_error: bool,
        issues: set[str],
        budget: list[int],
    ) -> None:
        method, path_key = where.split(" ", 1)
        operation_id = operation.get("operationId")
        if not isinstance(operation_id, str) or not _OPERATION_ID_RE.fullmatch(operation_id):
            issues.add(f"L4 operationId: {where}")
        if "x-implemented" in operation and operation["x-implemented"] is not False:
            issues.add(f"L4 x-implemented: {where}")
        if not _has_doc(operation):
            issues.add(f"L8 no-doc: {where}")
        declared = {p.get("name") for p in merged_path_params if p.get("in") == "path"}
        template_names = _TEMPLATE_RE.findall(path_key)
        malformed = (
            path_key.count("{") != path_key.count("}")
            or any(not name.strip() or name != name.strip() for name in template_names)
            or len(set(template_names)) != len(template_names)
        )
        if malformed:
            issues.add(f"L3 path-param: {where} 畸形路径模板")
        if set(template_names) != declared:
            issues.add(f"L3 path-param: {where} 模板与参数不一致")
        for param in merged_path_params:
            if param.get("in") == "path" and param.get("required") is not True:
                issues.add(f"L3 path-param: {where} 参数 {param.get('name')} 须 required: true")
        self._lint_error_responses(document, operation, method, path_key, where, enforce_domain_error, issues, budget)
        budget[0] -= 1

    def _lint_error_responses(
        self,
        document: Mapping[str, Any],
        operation: Mapping[str, Any],
        method: str,
        path_key: str,
        where: str,
        enforce_domain_error: bool,
        issues: set[str],
        budget: list[int],
    ) -> None:
        """L5：4xx/5xx 内联 JSON DomainErrorResponse；唯一 metrics text/plain 500 例外；禁遗留引用。"""
        responses = operation.get("responses")
        if not isinstance(responses, Mapping):
            return
        for key, response in responses.items():
            if key == "default" or not str(key).isdigit() or int(key) < 400:
                continue
            code = int(key)
            location = f"{where} {code}"
            if isinstance(response, Mapping) and isinstance(response.get("$ref"), str):
                issues.add(f"L5 error-response: {location} 操作级 responses $ref")
                continue
            content = response.get("content") if isinstance(response, Mapping) else None
            is_exception = (method, path_key, code, "text/plain") == _METRICS_TEXT_PLAIN_EXCEPTION
            if not isinstance(content, Mapping) or not content:
                issues.add(f"L5 error-response: {location} 缺少 content")
                continue
            if is_exception:
                if content.get("text/plain", {}).get("schema") != {"type": "string"} or "application/json" in content:
                    issues.add(f"L5 error-response: {location} text/plain 例外形态不合规")
                continue
            if enforce_domain_error:
                if set(content) != {"application/json"} or content["application/json"].get("schema") != {
                    "$ref": _DOMAIN_ERROR_REF
                }:
                    issues.add(f"L5 error-response: {location} 须为 application/json DomainErrorResponse")
            for ref in _iter_refs(content):
                if ref == _LEGACY_ERROR_REF:
                    issues.add(f"L5 error-response: {location} 残留 ErrorResponse 引用")
        for ref in _iter_refs(responses):
            if ref == _LEGACY_ERROR_REF:
                issues.add(f"L5 error-response: {where} 残留 ErrorResponse 引用")
            elif ref.startswith(_COMPONENTS_RESPONSES_PREFIX):
                issues.add(f"L5 error-response: {where} 操作级 components.responses $ref")

    # ------------------------------------------------------------------ L2 / L6 helpers

    def _server_prefix(self, document: Mapping[str, Any]) -> str:
        """提取 ``servers[*].url`` 路径段（``rstrip('/')``，仅非空时参与 L2 判定）。"""
        for server in document.get("servers") or []:
            if isinstance(server, Mapping) and isinstance(server.get("url"), str):
                prefix = urlsplit(server["url"]).path.rstrip("/")
                if prefix:
                    return prefix
        return ""

    def _path_key_valid(self, path_key: Any) -> bool:
        """L6：路径键形态。"""
        if not isinstance(path_key, str) or not path_key.startswith("/") or _FORBIDDEN_PATH_CHARS.search(path_key):
            return False
        if "//" in path_key:
            return False
        return path_key == "/" or not path_key.endswith("/")

    def _collect_path_parameters(self, path_item: Mapping[str, Any], document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        """收集路径级 ``parameters``（展开 ``$ref``）。"""
        collected: list[Mapping[str, Any]] = []
        for param in path_item.get("parameters") or []:
            if isinstance(param, Mapping):
                collected.append(_resolve(document, str(param["$ref"])) if "$ref" in param else param)
        return collected

    def _merge_parameters(
        self, document: Mapping[str, Any], path_params: list[Mapping[str, Any]], operation: Mapping[str, Any]
    ) -> list[Mapping[str, Any]]:
        """合并路径级与操作级参数（操作级覆盖路径级同名参数，展开 ``$ref``）。"""
        op_params: list[Mapping[str, Any]] = []
        for param in operation.get("parameters") or []:
            if isinstance(param, Mapping):
                op_params.append(_resolve(document, str(param["$ref"])) if "$ref" in param else param)
        op_names = {(p.get("name"), p.get("in")) for p in op_params}
        return [p for p in path_params if (p.get("name"), p.get("in")) not in op_names] + op_params

    # ------------------------------------------------------------------ L7

    def _lint_refs(self, root: Mapping[str, Any], node: Any, issues: set[str], budget: list[int], path: str = "") -> None:
        """L7：Reference Object 语境下 ``$ref`` 以 ``#/`` 开头且可解析（键名层天然不入扫描；跳过 example/x-* 子树）。"""
        if budget[0] <= 0:
            return
        budget[0] -= 1
        if isinstance(node, Mapping):
            ref = node.get("$ref")
            if isinstance(ref, str) and (not ref.startswith("#/") or not _resolvable(root, ref)):
                issues.add(f"L7 dangling-ref: {path}")
            for key, value in node.items():
                if key in _EXCLUDED_SUBTREES or (isinstance(key, str) and key.startswith("x-")):
                    continue
                self._lint_refs(root, value, issues, budget, f"{path}/{key}")
        elif isinstance(node, list):
            for index, item in enumerate(node):
                self._lint_refs(root, item, issues, budget, f"{path}/{index}")


def _has_doc(operation: Mapping[str, Any]) -> bool:
    """L8：``summary`` 或 ``description`` 为非空白 str。"""
    for key in ("summary", "description"):
        value = operation.get(key)
        if isinstance(value, str) and value.strip():
            return True
    return False


def _iter_refs(node: Any) -> list[str]:
    """递归收集 ``$ref`` 字符串（含嵌套 content/schema）。"""
    found: list[str] = []
    if isinstance(node, Mapping):
        ref = node.get("$ref")
        if isinstance(ref, str):
            found.append(ref)
        for value in node.values():
            found.extend(_iter_refs(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_iter_refs(item))
    return found


def _resolve(document: Mapping[str, Any], ref: str) -> Mapping[str, Any]:
    """按 RFC 6901 解析 ``#/...`` 引用（失败返回空映射）。"""
    try:
        node: Any = document
        for raw in ref[2:].split("/"):
            segment = unquote(raw).replace("~1", "/").replace("~0", "~")
            node = node[int(segment)] if isinstance(node, list) else node[segment]
        return node if isinstance(node, Mapping) else {}
    except (KeyError, IndexError, ValueError, TypeError):
        return {}


def _resolvable(document: Mapping[str, Any], ref: str) -> bool:
    """``$ref`` 是否可在文档内解析。"""
    node: Any = document
    for raw in ref[2:].split("/"):
        segment = unquote(raw).replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            if not segment.isdigit() or int(segment) >= len(node):
                return False
            node = node[int(segment)]
        elif isinstance(node, Mapping) and segment in node:
            node = node[segment]
        else:
            return False
    return True


__all__ = ["OpenApiSpecLinter"]
