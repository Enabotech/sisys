"""yaml ↔ 运行时 OpenAPI 共享归一化对账器（Story 7-6，非测试辅助模块）。

「归一化真源表」（Task 0.2 冻结）：

- **签名树字段白名单**：``type`` / ``format`` / 可空标记 / ``enum`` / ``required`` / ``properties`` 键集 /
  ``items`` / ``prefixItems`` / ``additionalProperties`` 三值 / 边界类约束（``minimum`` / ``maximum`` /
  ``exclusive*`` / ``minLength`` / ``maxLength`` / ``pattern`` / ``const`` / ``minItems`` / ``maxItems`` /
  ``uniqueItems``）/ ``readOnly`` / ``writeOnly`` / 操作级 ``deprecated``。
- **忽略**：``title`` / ``description`` / ``example`` / ``examples``、``x-*`` 扩展与**响应属性**的 ``default``；
  **比对**参数/请求体的 ``default``（数值等价 ``1 == 1.0``）。
- **等价归一**（仅限语义恒等变形）：``anyOf``/``oneOf`` null 分支 ≡ ``type: [T, "null"]``；单元素 ``allOf`` 解包；
  ``additionalProperties`` 省略 ≡ ``true`` ≡ ``{}``（``false`` 保留；schema 对象递归归一，禁坍缩为 ``true``）；
  ``requestBody.required`` 省略 ≡ ``false``；``$ref`` 各侧就地解引用；环检测按当前访问栈 ``visiting`` 符号占位。

Author: SISYS Team
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote, urlsplit

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
MAIN_SPEC_PATH = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
API_PREFIX = "/api/v1"
HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")

_BOUND_KEYS = (
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "pattern",
    "const",
    "minItems",
    "maxItems",
    "uniqueItems",
    "minProperties",
    "maxProperties",
)
_FLAG_KEYS = ("readOnly", "writeOnly", "deprecated")
DOMAIN_ERROR_REF = "#/components/schemas/DomainErrorResponse"
NULLABLE_KEY = "nullable"
CYCLE_KEY = "$cycle"


def unshare(node: Any) -> Any:
    """递归结构拷贝：每个节点独立新建，彻底解除 YAML 锚点别名的共享引用（``deepcopy`` 的 memo 会保留同一性）。"""
    if isinstance(node, Mapping):
        return {key: unshare(value) for key, value in node.items()}
    if isinstance(node, list):
        return [unshare(item) for item in node]
    return node


def load_static_spec(path: Path = MAIN_SPEC_PATH) -> dict[str, Any]:
    """加载静态规范并解除锚点共享引用（各节点独立）。"""
    return cast(dict[str, Any], unshare(yaml.safe_load(path.read_text(encoding="utf-8"))))


def load_runtime_spec() -> dict[str, Any]:
    """构造真实 ``create_app()`` 并返回其 OpenAPI 文档（JWT 密钥缺省时注入测试密钥）。"""
    if len(os.environ.get("JWT_SECRET_KEY", "")) < 32:
        os.environ["JWT_SECRET_KEY"] = "sisys-openapi-reconcile-test-secret-min-32-chars"  # pragma: allowlist secret
    from src.entrypoints.api_app import create_app

    return cast(dict[str, Any], unshare(create_app().openapi()))


def server_path(document: Mapping[str, Any]) -> str:
    """提取 ``servers[0].url`` 的路径段（无尾斜杠）。"""
    servers = document.get("servers") or []
    if not servers:
        return ""
    return urlsplit(str(servers[0].get("url", ""))).path.rstrip("/")


def server_origin(document: Mapping[str, Any]) -> tuple[str, str]:
    """提取 ``servers[0].url`` 的 ``(scheme, netloc)``。"""
    servers = document.get("servers") or []
    if not servers:
        return ("", "")
    parts = urlsplit(str(servers[0].get("url", "")))
    return (parts.scheme, parts.netloc)


def iter_operations(document: Mapping[str, Any], *, base_path: str = "") -> Iterator[tuple[str, str, dict[str, Any]]]:
    """遍历 ``(METHOD, 有效完整路径, operation)``——静态侧拼接 ``base_path``，运行时侧路径已含前缀。"""
    for path_key, path_item in (document.get("paths") or {}).items():
        for method in HTTP_METHODS:
            operation = path_item.get(method) if isinstance(path_item, Mapping) else None
            if isinstance(operation, Mapping):
                yield method.upper(), f"{base_path}{path_key}", dict(operation)


def operation_map(
    document: Mapping[str, Any], *, base_path: str = "", exclude_pending: bool = False
) -> dict[tuple[str, str], dict[str, Any]]:
    """以 ``(METHOD, 有效路径)`` 为键构建操作映射（可剔除 ``x-implemented: false`` 待实现操作）。"""
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for method, path, operation in iter_operations(document, base_path=base_path):
        if exclude_pending and operation.get("x-implemented") is False:
            continue
        result[(method, path)] = operation
    return result


def pending_operations(document: Mapping[str, Any]) -> frozenset[str]:
    """``x-implemented: false`` 操作的 ``operationId`` 集合。"""
    return frozenset(
        op_id
        for _, _, operation in iter_operations(document)
        if operation.get("x-implemented") is False and isinstance(op_id := operation.get("operationId"), str)
    )


def resolve_ref(document: Mapping[str, Any], ref: str) -> Any:
    """按 RFC 6901 §4/§6 在文档内解析 ``#/...`` 引用（先 URL unquote，先 ``~1``→``/`` 再 ``~0``→``~``）。"""
    node: Any = document
    for raw_segment in unquote(ref[2:]).split("/"):
        segment = raw_segment.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            node = node[int(segment)]
        else:
            node = node[segment]
    return node


def _is_null_branch(branch: Any) -> bool:
    return isinstance(branch, Mapping) and branch.get("type") == "null" and len(branch) == 1


def _with_nullable(normalized: Any, flag: bool) -> Any:
    """为已归一的 schema 节点打可空标记（非对象节点包一层）。"""
    if not isinstance(normalized, dict):
        return {"allOf": [normalized], NULLABLE_KEY: True}
    normalized[NULLABLE_KEY] = True
    return normalized


def normalize_schema(
    schema: Any,
    document: Mapping[str, Any],
    *,
    visiting: frozenset[str] = frozenset(),
    include_default: bool = True,
) -> Any:
    """按归一化真源表把 schema 节点归一为可比较签名树。"""
    if schema is True or schema is None:
        return True
    if schema is False:
        return False
    if not isinstance(schema, Mapping):
        return schema
    if "$ref" in schema:
        ref = str(schema["$ref"])
        if ref in visiting:
            return {CYCLE_KEY: ref}
        siblings = {key: value for key, value in schema.items() if key not in ("$ref", "description")}
        target = resolve_ref(document, ref)
        return normalize_schema({**target, **siblings}, document, visiting=visiting | {ref}, include_default=include_default)
    for keyword in ("allOf", "anyOf", "oneOf"):
        branches = schema.get(keyword)
        if isinstance(branches, list) and keyword == "allOf" and len(branches) == 1:
            return normalize_schema(branches[0], document, visiting=visiting, include_default=include_default)
        if isinstance(branches, list) and keyword in ("anyOf", "oneOf"):
            siblings = {key: value for key, value in schema.items() if key != keyword}
            non_null = [branch for branch in branches if not _is_null_branch(branch)]
            if len(branches) - len(non_null) == 1 and len(non_null) == 1:
                return _with_nullable(
                    normalize_schema({**non_null[0], **siblings}, document, visiting=visiting, include_default=include_default),
                    True,
                )
            if len(non_null) == 0:
                return {"type": "null", **siblings}
            return {
                **siblings,
                keyword: [
                    normalize_schema(branch, document, visiting=visiting, include_default=include_default)
                    for branch in branches
                ],
            }
    result: dict[str, Any] = {}
    if "type" in schema:
        declared = schema["type"]
        types = list(declared) if isinstance(declared, list) else [declared]
        non_null = [item for item in types if item != "null"]
        result["type"] = non_null[0] if len(non_null) == 1 else non_null
        if len(types) != len(non_null):
            result[NULLABLE_KEY] = True
    if "format" in schema:
        result["format"] = schema["format"]
    if "enum" in schema:
        result["enum"] = list(schema["enum"])
    for key in _FLAG_KEYS:
        if key in schema:
            result[key] = schema[key]
    for key in _BOUND_KEYS:
        if key in schema:
            result[key] = schema[key]
    if include_default and "default" in schema:
        result["default"] = schema["default"]
    if "properties" in schema:
        result["properties"] = {
            name: normalize_schema(sub, document, visiting=visiting, include_default=include_default)
            for name, sub in schema["properties"].items()
        }
    if "required" in schema:
        result["required"] = sorted(schema["required"])
    for key in ("items", "prefixItems"):
        if key in schema:
            items = schema[key]
            if isinstance(items, list):
                result[key] = [
                    normalize_schema(item, document, visiting=visiting, include_default=include_default) for item in items
                ]
            else:
                result[key] = normalize_schema(items, document, visiting=visiting, include_default=include_default)
    if result.get("type") == "object" or "properties" in result:
        if "additionalProperties" not in schema:
            result["additionalProperties"] = True
        else:
            declared_ap = schema["additionalProperties"]
            if declared_ap is True or declared_ap is None or (isinstance(declared_ap, Mapping) and not declared_ap):
                result["additionalProperties"] = True
            elif declared_ap is False:
                result["additionalProperties"] = False
            else:
                result["additionalProperties"] = normalize_schema(
                    declared_ap, document, visiting=visiting, include_default=include_default
                )
    if not result:
        return True
    return result


def normalize_parameters(operation: Mapping[str, Any], document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """归一操作参数（含路径级合并）：``name`` / ``in`` / ``required`` / schema 签名树（比对 ``default``）。"""
    normalized: list[dict[str, Any]] = []
    for parameter in operation.get("parameters") or []:
        if not isinstance(parameter, Mapping):
            continue
        if "$ref" in parameter:
            parameter = resolve_ref(document, str(parameter["$ref"]))
        schema = parameter.get("schema", True)
        normalized.append(
            {
                "name": parameter.get("name"),
                "in": parameter.get("in"),
                "required": bool(parameter.get("required", False)),
                "schema": normalize_schema(schema, document, include_default=True),
            }
        )
    return sorted(normalized, key=lambda item: (str(item["in"]), str(item["name"])))


def normalize_request_body(operation: Mapping[str, Any], document: Mapping[str, Any]) -> dict[str, Any] | None:
    """归一请求体：``required``（省略 ≡ false）+ 各媒体类型 schema 签名树（比对 ``default``）。"""
    body = operation.get("requestBody")
    if not isinstance(body, Mapping):
        return None
    if "$ref" in body:
        body = resolve_ref(document, str(body["$ref"]))
    content: dict[str, Any] = {}
    for media_type, media in (body.get("content") or {}).items():
        content[media_type.lower()] = normalize_schema(media.get("schema", True), document, include_default=True)
    return {"required": bool(body.get("required", False)), "content": content}


def normalize_responses(operation: Mapping[str, Any], document: Mapping[str, Any]) -> dict[int, Any]:
    """归一响应：2xx 返回 ``{媒体类型: 签名树}``（``204`` 签名为 ``None``，任一侧带 content 即漂移）；忽略响应属性 default。"""
    result: dict[int, Any] = {}
    for code, response in (operation.get("responses") or {}).items():
        if code == "default":
            continue
        numeric = int(code)
        if isinstance(response, Mapping) and "$ref" in response:
            response = resolve_ref(document, str(response["$ref"]))
        content = response.get("content") if isinstance(response, Mapping) else None
        if numeric == 204:
            result[numeric] = None if not content else {mt.lower(): "content-present" for mt in content}
            continue
        result[numeric] = (
            {
                mt.lower(): normalize_schema(media.get("schema", True), document, include_default=False)
                for mt, media in content.items()
            }
            if content
            else None
        )
    return result


def _error_schema_refs(operation: Mapping[str, Any], document: Mapping[str, Any]) -> dict[int, Any]:
    """提取 4xx/5xx 响应的 JSON 体 schema 签名树（忽略响应属性 default）。"""
    normalized = normalize_responses(operation, document)
    return {code: signature for code, signature in normalized.items() if code >= 400}


def _merge_path_level_parameters(
    path_item: Mapping[str, Any], operation: Mapping[str, Any], document: Mapping[str, Any]
) -> dict[str, Any]:
    """路径级 parameters 合并入操作级（操作级覆盖路径级同名参数）。"""
    merged = dict(operation)
    path_params = [p for p in (path_item.get("parameters") or []) if isinstance(p, Mapping)]
    op_params = [p for p in (operation.get("parameters") or []) if isinstance(p, Mapping)]
    op_keys = {(p.get("name"), p.get("in")) for p in op_params}
    merged["parameters"] = [p for p in path_params if (p.get("name"), p.get("in")) not in op_keys] + op_params
    return merged


def _iter_path_items(document: Mapping[str, Any], base_path: str) -> Iterator[tuple[str, Mapping[str, Any]]]:
    for path_key, path_item in (document.get("paths") or {}).items():
        if isinstance(path_item, Mapping):
            yield f"{base_path}{path_key}", path_item


def _format(value: Any) -> str:
    return repr(value) if not isinstance(value, str) else value


def diff_specs(static_doc: Mapping[str, Any], runtime_doc: Mapping[str, Any]) -> list[str]:
    """静态 ↔ 运行时双向零漂移对账，返回按字典序排序的漂移明细（空列表 = 零漂移）。"""
    diffs: list[str] = []
    static_origin, runtime_origin = server_origin(static_doc), server_origin(runtime_doc)
    if static_origin != runtime_origin:
        diffs.append(f"servers[0] origin: static={static_origin} runtime={runtime_origin}")

    for key in ("title", "version"):
        static_value = static_doc.get("info", {}).get(key)
        runtime_value = runtime_doc.get("info", {}).get(key)
        if static_value != runtime_value:
            diffs.append(f"info.{key}: static={_format(static_value)} runtime={_format(runtime_value)}")
    if static_doc.get("openapi") != runtime_doc.get("openapi"):
        diffs.append(f"openapi: static={static_doc.get('openapi')} runtime={runtime_doc.get('openapi')}")
    static_schemes = set((static_doc.get("components", {}).get("securitySchemes") or {}))
    runtime_schemes = set((runtime_doc.get("components", {}).get("securitySchemes") or {}))
    if static_schemes != runtime_schemes:
        diffs.append(f"securitySchemes: static={sorted(static_schemes)} runtime={sorted(runtime_schemes)}")

    base_path = server_path(static_doc)
    if base_path != API_PREFIX:
        diffs.append(f"servers[0].url path: expected {API_PREFIX}, got {base_path!r}")
    static_ops = operation_map(static_doc, base_path=base_path, exclude_pending=True)
    runtime_ops = operation_map(runtime_doc)
    pending_paths = {
        path
        for _, path, operation in iter_operations(static_doc, base_path=base_path)
        if operation.get("x-implemented") is False
    }
    static_path_items = {
        path: item
        for path, item in _iter_path_items(static_doc, base_path)
        if any(isinstance(item.get(m), Mapping) and item[m].get("x-implemented") is not False for m in HTTP_METHODS)
    }
    runtime_path_items = {path: item for path, item in _iter_path_items(runtime_doc, "")}

    for path in sorted(set(static_path_items) | set(runtime_path_items)):
        if path not in static_path_items:
            if path in pending_paths:
                continue
            diffs.append(f"path {path}: only in runtime")
            continue
        if path not in runtime_path_items:
            diffs.append(f"path {path}: only in static (且不在待实现白名单)")
            continue
        static_methods = {m for m, p in static_ops if p == path}
        runtime_methods = {m for m, p in runtime_ops if p == path}
        for method in sorted(static_methods | runtime_methods):
            if method not in static_methods:
                diffs.append(f"{method} {path}: only in runtime")
                continue
            if method not in runtime_methods:
                diffs.append(f"{method} {path}: only in static")
                continue
            static_op = _merge_path_level_parameters(static_path_items[path], static_ops[(method, path)], static_doc)
            runtime_op = _merge_path_level_parameters(runtime_path_items[path], runtime_ops[(method, path)], runtime_doc)
            diffs.extend(_diff_operation(method, path, static_op, static_doc, runtime_op, runtime_doc))
    return sorted(diffs)


def _diff_operation(
    method: str,
    path: str,
    static_op: Mapping[str, Any],
    static_doc: Mapping[str, Any],
    runtime_op: Mapping[str, Any],
    runtime_doc: Mapping[str, Any],
) -> list[str]:
    """逐维度对账单个共有操作。"""
    diffs: list[str] = []
    where = f"{method} {path}"
    if static_op.get("operationId") != runtime_op.get("operationId"):
        diffs.append(f"{where} operationId: static={static_op.get('operationId')} runtime={runtime_op.get('operationId')}")
    if list(static_op.get("tags") or []) != list(runtime_op.get("tags") or []):
        diffs.append(f"{where} tags: static={static_op.get('tags')} runtime={runtime_op.get('tags')}")
    if static_op.get("security") != runtime_op.get("security"):
        diffs.append(f"{where} security: static={static_op.get('security')} runtime={runtime_op.get('security')}")
    if bool(static_op.get("deprecated")) != bool(runtime_op.get("deprecated")):
        diffs.append(f"{where} deprecated: static={static_op.get('deprecated')} runtime={runtime_op.get('deprecated')}")

    static_params = normalize_parameters(static_op, static_doc)
    runtime_params = normalize_parameters(runtime_op, runtime_doc)
    if static_params != runtime_params:
        static_keys = {(p["in"], p["name"]) for p in static_params}
        runtime_keys = {(p["in"], p["name"]) for p in runtime_params}
        if static_keys != runtime_keys:
            diffs.append(f"{where} parameters: static={sorted(static_keys)} runtime={sorted(runtime_keys)}")
        else:
            for left, right in zip(static_params, runtime_params, strict=True):
                if left != right:
                    diffs.append(f"{where} parameter {left['in']}.{left['name']}: static={left} runtime={right}")

    static_body = normalize_request_body(static_op, static_doc)
    runtime_body = normalize_request_body(runtime_op, runtime_doc)
    if static_body != runtime_body:
        if (static_body is None) != (runtime_body is None):
            diffs.append(f"{where} requestBody presence: static={static_body is not None} runtime={runtime_body is not None}")
        else:
            assert static_body is not None and runtime_body is not None
            if static_body["required"] != runtime_body["required"]:
                diffs.append(
                    f"{where} requestBody.required: static={static_body['required']} runtime={runtime_body['required']}"
                )
            if set(static_body["content"]) != set(runtime_body["content"]):
                diffs.append(
                    f"{where} requestBody media types: static={sorted(static_body['content'])} "
                    f"runtime={sorted(runtime_body['content'])}"
                )
            else:
                for media_type in sorted(static_body["content"]):
                    if static_body["content"][media_type] != runtime_body["content"][media_type]:
                        diffs.append(
                            f"{where} requestBody {media_type} schema: static={static_body['content'][media_type]} "
                            f"runtime={runtime_body['content'][media_type]}"
                        )

    static_responses = normalize_responses(static_op, static_doc)
    runtime_responses = normalize_responses(runtime_op, runtime_doc)
    static_success = {code for code in static_responses if code < 300}
    runtime_success = {code for code in runtime_responses if code < 300}
    if static_success != runtime_success:
        diffs.append(f"{where} 2xx statuses: static={sorted(static_success)} runtime={sorted(runtime_success)}")
    for code in sorted(static_success & runtime_success):
        if static_responses[code] != runtime_responses[code]:
            diffs.append(f"{where} {code} response: static={static_responses[code]} runtime={runtime_responses[code]}")
    static_errors = set(_error_schema_refs(static_op, static_doc))
    runtime_errors = set(_error_schema_refs(runtime_op, runtime_doc))
    if static_errors != runtime_errors:
        diffs.append(f"{where} 4xx/5xx statuses: static={sorted(static_errors)} runtime={sorted(runtime_errors)}")
    static_error_refs = _error_schema_refs(static_op, static_doc)
    runtime_error_refs = _error_schema_refs(runtime_op, runtime_doc)
    for code in sorted(static_errors & runtime_errors):
        if static_error_refs[code] != runtime_error_refs[code]:
            diffs.append(f"{where} {code} error schema: static={static_error_refs[code]} runtime={runtime_error_refs[code]}")
    return diffs


def schema_names(document: Mapping[str, Any]) -> set[str]:
    """``components.schemas`` 键集合。"""
    return set((document.get("components", {}).get("schemas") or {}))


def _walk_mappings(node: Any) -> Iterator[Mapping[str, Any]]:
    """递归遍历全部映射节点。"""
    if isinstance(node, Mapping):
        yield node
        for value in node.values():
            yield from _walk_mappings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_mappings(item)


def find_format_float(document: Mapping[str, Any]) -> list[str]:
    """定位全部 ``format: float``（以路径形式描述）。"""
    offenders: list[str] = []
    for node in _walk_mappings(document):
        if node.get("format") == "float":
            offenders.append(repr(node)[:120])
    return offenders


def iter_refs(node: Any) -> Iterator[str]:
    """递归遍历全部 ``$ref`` 字符串。"""
    if isinstance(node, Mapping):
        ref = node.get("$ref")
        if isinstance(ref, str):
            yield ref
        for value in node.values():
            yield from iter_refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from iter_refs(item)
