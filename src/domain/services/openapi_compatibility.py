"""领域层 OpenAPI 向后兼容性判定引擎（Story 7-6）。

以 30 类变更归级表（``ApiChangeKind``）为单一真源，对 ``diff(current, baseline)`` 严格遵循子类型型变公理
（请求逆变 ``Req <: Req'``、响应协变 ``Res' <: Res``）与 OpenAPI 安全布尔蕴含公理（``B ⟹ C``）：

- **Schema 规范化公理**：基本类型偏序仅含 ``integer <: number``；``additionalProperties`` 三值格
  ``⊥(false) <: σ(schema 对象) <: ⊤(true/省略/{})``（σ 之间按值 schema 同向递归）；非空 ``anyOf``/``oneOf``
  按语言包含判定（分支按结构指纹无序配对，``oneOf ⊂ anyOf``，分支数增减本身不是判据）；可空 null 分支先归一为
  「可空标记 + 非空分支集」；``allOf`` 合并展平；``const: X`` 归约为 ``enum: [X]``；媒体类型键按 RFC 9110
  小写归一；``default`` 响应键并入 4xx/5xx 错误响应面；仅遍历 ``HTTP_METHODS`` 白名单。
- **有界性**：迭代式显式栈遍历 + 显式深度上限 ``MAX_SCHEMA_DEPTH``；单次 ``diff()`` 局部记忆化按
  ``baseline_refs`` / ``current_refs`` 分存（不依赖 ``id()``）；访问栈 ``(baseline_ref, current_ref)`` 双侧判环；
  报告上限 ``MAX_CHANGES_REPORTED``（超出按 ``location`` 字典序截断并置 ``truncated=True``）。

零外部依赖：仅 Python 标准库与 ``src.domain.*``。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.domain.exceptions import ValidationError
from src.domain.value_objects.api_contract import (
    HTTP_METHODS,
    MAX_CHANGES_REPORTED,
    MAX_SCHEMA_DEPTH,
    SUPPORTED_OPENAPI_VERSION,
    ApiChange,
    ApiChangeKind,
    CompatibilityReport,
    parse_api_version,
)

_EQ = "EQ"
_SUB = "SUB"
_SUPER = "SUPER"
_INC = "INC"

_SIDE_REQUEST = "request"
_SIDE_RESPONSE = "response"
_UNION_KEYWORDS = ("anyOf", "oneOf")
_BOUND_TIGHTENING_KEYS = ("minimum", "minLength", "minItems", "minProperties")
_BOUND_LOOSENING_KEYS = ("maximum", "maxLength", "maxItems", "maxProperties")
_EXCLUSIVE_KEYS = ("exclusiveMinimum", "exclusiveMaximum")
_STRING_KEYS = ("pattern", "format")


class _Context:
    """单次 ``diff()`` 的局部上下文（基线/当前文档、按侧分存的 ``$ref`` 解引用缓存与双侧访问栈）。"""

    __slots__ = ("baseline", "current", "baseline_refs", "current_refs", "visiting", "changes")

    def __init__(self, current: Mapping[str, Any], baseline: Mapping[str, Any]) -> None:
        self.baseline = baseline
        self.current = current
        self.baseline_refs: dict[str, Any] = {}
        self.current_refs: dict[str, Any] = {}
        self.visiting: set[tuple[str | None, str | None]] = set()
        self.changes: list[ApiChange] = []

    def resolve(self, schema: Mapping[str, Any], side: str) -> tuple[Mapping[str, Any], str | None]:
        """就地解引用 ``$ref``（按侧缓存）；返回 ``(解析后节点, 引用串)``。"""
        ref = schema.get("$ref")
        if not isinstance(ref, str):
            return schema, None
        cache = self.baseline_refs if side == "baseline" else self.current_refs
        if ref not in cache:
            cache[ref] = _resolve_pointer(self.baseline if side == "baseline" else self.current, ref)
        target = cache[ref]
        siblings = {key: value for key, value in schema.items() if key not in ("$ref", "description")}
        return ({**target, **siblings} if siblings else target), ref

    def emit(
        self, kind: ApiChangeKind, location: str, baseline_value: Any = None, current_value: Any = None, detail: str = ""
    ) -> None:
        """登记一条变更（严重度由 ``kind.severity`` 派生）。"""
        self.changes.append(
            ApiChange(
                kind=kind,
                severity=kind.severity,
                location=location,
                baseline_value=baseline_value,
                current_value=current_value,
                detail=detail,
            )
        )


def _resolve_pointer(document: Mapping[str, Any], ref: str) -> Any:
    """按 RFC 6901 在文档内解析 ``#/...`` 引用（先 ``~1``→``/`` 再 ``~0``→``~``）。"""
    if not ref.startswith("#/"):
        raise ValidationError(
            message="OpenAPI $ref 仅支持文档内引用",
            context={"field": "$ref", "reason": f"非法引用: {ref!r}"},
        )
    node: Any = document
    try:
        for raw in ref[2:].split("/"):
            segment = raw.replace("~1", "/").replace("~0", "~")
            if isinstance(node, list):
                node = node[int(segment)]
            elif isinstance(node, Mapping) and segment in node:
                node = node[segment]
            else:
                raise KeyError(segment)
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise ValidationError(
            message="OpenAPI $ref 无法解析",
            context={"field": "$ref", "reason": f"悬空引用: {ref!r}（{type(exc).__name__}）"},
        ) from exc
    return node


class OpenApiCompatibilityService:
    """OpenAPI 3.1 向后兼容性判定引擎（纯领域服务，无状态）。"""

    def diff(self, current: Mapping[str, Any], baseline: Mapping[str, Any]) -> CompatibilityReport:
        """逐维度比较 ``current`` 与 ``baseline``，产出不可变 ``CompatibilityReport``。

        Args:
            current: 当前规范文档（映射）
            baseline: 基线规范文档（映射）

        Returns:
            兼容性报告（``changes`` 按 ``location`` 字典序，上限 ``MAX_CHANGES_REPORTED``）

        Raises:
            ValidationError: EXCEPTION_201——入参非映射、``openapi`` 非 3.1.0 或 ``info.version`` 非核心 SemVer
        """
        for label, document in (("current", current), ("baseline", baseline)):
            if not isinstance(document, Mapping):
                raise ValidationError(message="规范文档须为映射", context={"field": label, "reason": "非映射入参"})
            if document.get("openapi") != SUPPORTED_OPENAPI_VERSION:
                raise ValidationError(
                    message="仅支持 OpenAPI 3.1.0 规范",
                    context={"field": f"{label}.openapi", "reason": f"实际版本 {document.get('openapi')!r}"},
                )
        current_version = str(current.get("info", {}).get("version", ""))
        baseline_version = str(baseline.get("info", {}).get("version", ""))
        parse_api_version(current_version)
        parse_api_version(baseline_version)

        ctx = _Context(current, baseline)
        self._diff_info(ctx)
        self._diff_security_schemes(ctx)
        self._diff_paths(ctx)
        ordered = sorted(ctx.changes, key=lambda change: (change.location, change.kind.name))
        truncated = len(ordered) > MAX_CHANGES_REPORTED
        return CompatibilityReport(
            baseline_version=baseline_version,
            current_version=current_version,
            changes=tuple(ordered[:MAX_CHANGES_REPORTED]),
            truncated=truncated,
        )

    # ------------------------------------------------------------------ info / securitySchemes

    def _diff_info(self, ctx: _Context) -> None:
        """``info`` 纯文档文本变更 → ``METADATA_CHANGED``。"""
        base_info = ctx.baseline.get("info") or {}
        cur_info = ctx.current.get("info") or {}
        for key in ("title", "description"):
            if base_info.get(key) != cur_info.get(key):
                ctx.emit(
                    ApiChangeKind.METADATA_CHANGED, f"/info/{key}", base_info.get(key), cur_info.get(key), f"info.{key} 变更"
                )

    def _diff_security_schemes(self, ctx: _Context) -> None:
        """安全方案定义（``type`` / ``scheme`` / ``in`` / ``name``）变更或删除 → ``SECURITY_TIGHTENED``。"""
        base_schemes = (ctx.baseline.get("components") or {}).get("securitySchemes") or {}
        cur_schemes = (ctx.current.get("components") or {}).get("securitySchemes") or {}
        for name in sorted(base_schemes):
            base_def = base_schemes.get(name) or {}
            cur_def = cur_schemes.get(name)
            location = f"/components/securitySchemes/{_escape(name)}"
            if cur_def is None:
                ctx.emit(ApiChangeKind.SECURITY_TIGHTENED, location, base_def, None, "安全方案被删除")
                continue
            for key in ("type", "scheme", "in", "name"):
                if base_def.get(key) != cur_def.get(key):
                    ctx.emit(
                        ApiChangeKind.SECURITY_TIGHTENED,
                        f"{location}/{key}",
                        base_def.get(key),
                        cur_def.get(key),
                        f"安全方案 {name} 的 {key} 变更",
                    )

    # ------------------------------------------------------------------ paths

    def _diff_paths(self, ctx: _Context) -> None:
        """路径集与逐操作差分。"""
        base_paths = ctx.baseline.get("paths") or {}
        cur_paths = ctx.current.get("paths") or {}
        for path in sorted(set(base_paths) | set(cur_paths)):
            location = f"/paths/{_escape(path)}"
            base_item = base_paths.get(path)
            cur_item = cur_paths.get(path)
            if base_item is None:
                ctx.emit(ApiChangeKind.PATH_ADDED, location, None, cur_item, "新增路径")
                for method in HTTP_METHODS:
                    if isinstance(cur_item, Mapping) and isinstance(cur_item.get(method), Mapping):
                        ctx.emit(ApiChangeKind.OPERATION_ADDED, f"{location}/{method}", None, cur_item[method], "新增操作")
                continue
            if cur_item is None:
                self._emit_removed_path(ctx, location, base_item)
                continue
            for method in HTTP_METHODS:
                base_op = base_item.get(method) if isinstance(base_item, Mapping) else None
                cur_op = cur_item.get(method) if isinstance(cur_item, Mapping) else None
                op_location = f"{location}/{method}"
                if isinstance(base_op, Mapping) and not isinstance(cur_op, Mapping):
                    kind = (
                        ApiChangeKind.DEPRECATED_OPERATION_REMOVED
                        if base_op.get("deprecated") is True
                        else ApiChangeKind.OPERATION_REMOVED
                    )
                    ctx.emit(kind, op_location, base_op.get("operationId"), None, "操作被移除")
                elif isinstance(cur_op, Mapping) and not isinstance(base_op, Mapping):
                    ctx.emit(ApiChangeKind.OPERATION_ADDED, op_location, None, cur_op.get("operationId"), "新增操作")
                elif isinstance(base_op, Mapping) and isinstance(cur_op, Mapping):
                    self._diff_operation(ctx, method, op_location, base_item, cur_item, base_op, cur_op)

    def _emit_removed_path(self, ctx: _Context, location: str, base_item: Mapping[str, Any]) -> None:
        """路径消失：全部操作已弃用 → 逐操作降级；否则 ``PATH_REMOVED`` + 未弃用操作 ``OPERATION_REMOVED``。"""
        operations: list[tuple[str, Mapping[str, Any]]] = []
        for method in HTTP_METHODS:
            candidate = base_item.get(method)
            if isinstance(candidate, Mapping):
                operations.append((method, candidate))
        all_deprecated = bool(operations) and all(op.get("deprecated") is True for _, op in operations)
        if not all_deprecated:
            ctx.emit(ApiChangeKind.PATH_REMOVED, location, base_item, None, "路径被移除")
        for method, op in operations:
            kind = (
                ApiChangeKind.DEPRECATED_OPERATION_REMOVED if op.get("deprecated") is True else ApiChangeKind.OPERATION_REMOVED
            )
            if all_deprecated or op.get("deprecated") is True:
                kind = ApiChangeKind.DEPRECATED_OPERATION_REMOVED
            ctx.emit(kind, f"{location}/{method}", op.get("operationId"), None, "路径移除连带操作移除")

    def _diff_operation(
        self,
        ctx: _Context,
        method: str,
        location: str,
        base_item: Mapping[str, Any],
        cur_item: Mapping[str, Any],
        base_op: Mapping[str, Any],
        cur_op: Mapping[str, Any],
    ) -> None:
        """单个共有操作的全部维度差分。"""
        if base_op.get("operationId") != cur_op.get("operationId"):
            ctx.emit(
                ApiChangeKind.OPERATION_ID_CHANGED,
                f"{location}/operationId",
                base_op.get("operationId"),
                cur_op.get("operationId"),
                "operationId 变更",
            )
        if cur_op.get("deprecated") is True and base_op.get("deprecated") is not True:
            ctx.emit(ApiChangeKind.OPERATION_DEPRECATED, f"{location}/deprecated", base_op.get("deprecated"), True, "新标弃用")
        self._diff_metadata(ctx, location, base_op, cur_op)
        self._diff_security(ctx, f"{location}/security", base_op.get("security", _UNSET), cur_op.get("security", _UNSET))
        self._diff_parameters(
            ctx,
            f"{location}/parameters",
            _merged_parameters(base_item, base_op),
            _merged_parameters(cur_item, cur_op),
        )
        self._diff_request_body(ctx, f"{location}/requestBody", base_op.get("requestBody"), cur_op.get("requestBody"))
        self._diff_responses(ctx, f"{location}/responses", base_op.get("responses") or {}, cur_op.get("responses") or {})

    def _diff_metadata(self, ctx: _Context, location: str, base_op: Mapping[str, Any], cur_op: Mapping[str, Any]) -> None:
        """``summary`` / ``description`` / ``tags`` 纯文档变更 → ``METADATA_CHANGED``。"""
        for key in ("summary", "description", "tags"):
            if base_op.get(key) != cur_op.get(key):
                ctx.emit(ApiChangeKind.METADATA_CHANGED, f"{location}/{key}", base_op.get(key), cur_op.get(key), f"{key} 变更")

    def _diff_security(self, ctx: _Context, location: str, base_security: Any, cur_security: Any) -> None:
        """有效安全要求布尔蕴含：``B ⟹ C`` 且 ``C ⟹ B`` 无变更；仅 ``B ⟹ C`` 放宽；否则收紧。"""
        base_top = ctx.baseline.get("security")
        cur_top = ctx.current.get("security")
        base_effective = base_security if base_security is not _UNSET else base_top
        cur_effective = cur_security if cur_security is not _UNSET else cur_top
        base_list = _normalize_security(base_effective)
        cur_list = _normalize_security(cur_effective)
        if base_list == cur_list:
            return
        implies_forward = _security_implies(base_list, cur_list)
        implies_backward = _security_implies(cur_list, base_list)
        if implies_forward and not implies_backward:
            ctx.emit(ApiChangeKind.SECURITY_LOOSENED, location, base_list, cur_list, "有效安全要求放宽（B ⟹ C）")
        elif not implies_forward:
            ctx.emit(ApiChangeKind.SECURITY_TIGHTENED, location, base_list, cur_list, "有效安全要求收紧（B ⟹ C 不成立）")

    # ------------------------------------------------------------------ parameters

    def _diff_parameters(
        self,
        ctx: _Context,
        location: str,
        base_params: list[tuple[Mapping[str, Any], str | None]],
        cur_params: list[tuple[Mapping[str, Any], str | None]],
    ) -> None:
        """按 ``(name, in)`` 配对的参数差分。"""
        base_by_name = {p.get("name"): (p, ref) for p, ref in base_params}
        cur_by_name = {p.get("name"): (p, ref) for p, ref in cur_params}
        for name in sorted(set(base_by_name) | set(cur_by_name), key=str):
            param_location = f"{location}/{_escape(str(name))}"
            base_entry = base_by_name.get(name)
            cur_entry = cur_by_name.get(name)
            if base_entry is None:
                assert cur_entry is not None
                required = cur_entry[0].get("required") is True
                ctx.emit(
                    ApiChangeKind.PARAMETER_ADDED_REQUIRED if required else ApiChangeKind.PARAMETER_ADDED_OPTIONAL,
                    param_location,
                    None,
                    cur_entry[0],
                    "新增参数",
                )
                continue
            if cur_entry is None:
                if base_entry[0].get("deprecated") is True:
                    ctx.emit(ApiChangeKind.PARAMETER_CONSTRAINT_LOOSENED, param_location, base_entry[0], None, "弃用参数被移除")
                else:
                    ctx.emit(ApiChangeKind.PARAMETER_REMOVED, param_location, base_entry[0], None, "参数被移除")
                continue
            self._diff_parameter(ctx, param_location, base_entry, cur_entry)

    def _diff_parameter(
        self,
        ctx: _Context,
        location: str,
        base_entry: tuple[Mapping[str, Any], str | None],
        cur_entry: tuple[Mapping[str, Any], str | None],
    ) -> None:
        """单个共有参数：位置 / ``required`` / ``style`` / ``explode`` / schema 型变。"""
        base_param = base_entry[0]
        cur_param = cur_entry[0]
        if base_param.get("in") != cur_param.get("in"):
            ctx.emit(
                ApiChangeKind.PARAMETER_CONSTRAINT_TIGHTENED,
                f"{location}/in",
                base_param.get("in"),
                cur_param.get("in"),
                "参数位置变更",
            )
        for key in ("style", "explode"):
            if base_param.get(key) != cur_param.get(key):
                ctx.emit(
                    ApiChangeKind.PARAMETER_CONSTRAINT_TIGHTENED,
                    f"{location}/{key}",
                    base_param.get(key),
                    cur_param.get(key),
                    f"参数 {key} 变更",
                )
        base_required = base_param.get("required") is True
        cur_required = cur_param.get("required") is True
        if base_required != cur_required:
            kind = ApiChangeKind.PARAMETER_CONSTRAINT_TIGHTENED if cur_required else ApiChangeKind.PARAMETER_CONSTRAINT_LOOSENED
            ctx.emit(kind, f"{location}/required", base_required, cur_required, "参数必填性变更")
        verdict = self._compare_schema(
            ctx,
            base_param.get("schema", True),
            cur_param.get("schema", True),
            _SIDE_REQUEST,
            f"{location}/schema",
            None,
            None,
            0,
        )
        if verdict == _EQ:
            return
        kind = (
            ApiChangeKind.PARAMETER_CONSTRAINT_TIGHTENED
            if verdict in (_SUB, _INC)
            else ApiChangeKind.PARAMETER_CONSTRAINT_LOOSENED
        )
        ctx.emit(kind, f"{location}/schema", base_param.get("schema"), cur_param.get("schema"), "参数 schema 型变")

    # ------------------------------------------------------------------ requestBody

    def _diff_request_body(self, ctx: _Context, location: str, base_body: Any, cur_body: Any) -> None:
        """请求体存在性 / ``required`` / 媒体类型集 / 请求体 schema 逆变。"""
        base_present = isinstance(base_body, Mapping)
        cur_present = isinstance(cur_body, Mapping)
        if not base_present and cur_present:
            kind = (
                ApiChangeKind.REQUEST_BODY_ADDED_REQUIRED
                if cur_body.get("required") is True
                else ApiChangeKind.REQUEST_BODY_ADDED_OPTIONAL
            )
            ctx.emit(kind, location, None, cur_body.get("required"), "新增请求体")
        elif base_present and not cur_present:
            ctx.emit(ApiChangeKind.REQUEST_BODY_REMOVED, location, base_body, None, "请求体被移除")
        elif base_present and cur_present:
            base_required = base_body.get("required") is True
            cur_required = cur_body.get("required") is True
            if base_required != cur_required:
                kind = ApiChangeKind.REQUEST_BODY_BECAME_REQUIRED if cur_required else ApiChangeKind.REQUEST_SCHEMA_LOOSENED
                ctx.emit(kind, f"{location}/required", base_required, cur_required, "请求体必填性变更")
        if not (base_present and cur_present):
            return
        base_content = _normalized_media(base_body.get("content") or {})
        cur_content = _normalized_media(cur_body.get("content") or {})
        for media in sorted(set(base_content) | set(cur_content)):
            media_location = f"{location}/content/{media}"
            if media not in cur_content:
                ctx.emit(ApiChangeKind.REQUEST_CONTENT_TYPE_REMOVED, media_location, media, None, "请求媒体类型被移除")
            elif media not in base_content:
                ctx.emit(ApiChangeKind.REQUEST_CONTENT_TYPE_ADDED, media_location, None, media, "请求媒体类型新增")
            else:
                verdict = self._compare_schema(
                    ctx,
                    (base_content[media] or {}).get("schema", True),
                    (cur_content[media] or {}).get("schema", True),
                    _SIDE_REQUEST,
                    f"{media_location}/schema",
                    None,
                    None,
                    0,
                )
                self._emit_schema_verdict(ctx, verdict, _SIDE_REQUEST, f"{media_location}/schema")

    # ------------------------------------------------------------------ responses

    def _diff_responses(
        self, ctx: _Context, location: str, base_responses: Mapping[str, Any], cur_responses: Mapping[str, Any]
    ) -> None:
        """响应状态面（2xx / 4xx-5xx / default）与响应体协变。"""
        for code in sorted(set(base_responses) | set(cur_responses)):
            code_location = f"{location}/{_escape(str(code))}"
            base_response = base_responses.get(code)
            cur_response = cur_responses.get(code)
            is_success = str(code).isdigit() and 200 <= int(code) < 300
            if base_response is not None and cur_response is None:
                kind = ApiChangeKind.RESPONSE_STATUS_REMOVED if is_success else ApiChangeKind.RESPONSE_ERROR_STATUS_REMOVED
                ctx.emit(kind, code_location, code, None, "响应状态码被移除")
                continue
            if cur_response is not None and base_response is None:
                ctx.emit(ApiChangeKind.RESPONSE_STATUS_ADDED, code_location, None, code, "响应状态码新增")
                continue
            assert base_response is not None and cur_response is not None
            base_content = _normalized_media((base_response or {}).get("content") or {})
            cur_content = _normalized_media((cur_response or {}).get("content") or {})
            for media in sorted(set(base_content) | set(cur_content)):
                media_location = f"{code_location}/content/{media}"
                if media not in cur_content:
                    ctx.emit(ApiChangeKind.RESPONSE_CONTENT_TYPE_REMOVED, media_location, media, None, "响应媒体类型被移除")
                elif media not in base_content:
                    ctx.emit(ApiChangeKind.RESPONSE_CONTENT_TYPE_ADDED, media_location, None, media, "响应媒体类型新增")
                else:
                    verdict = self._compare_schema(
                        ctx,
                        (base_content[media] or {}).get("schema", True),
                        (cur_content[media] or {}).get("schema", True),
                        _SIDE_RESPONSE,
                        f"{media_location}/schema",
                        None,
                        None,
                        0,
                    )
                    self._emit_schema_verdict(ctx, verdict, _SIDE_RESPONSE, f"{media_location}/schema")

    def _emit_schema_verdict(self, ctx: _Context, verdict: str, side: str, location: str) -> None:
        """把 schema 型变结论映射为变更种类（请求：SUB/INC 收紧、SUPER 放宽；响应：SUB 兼容、SUPER/INC 不兼容）。"""
        if verdict == _EQ:
            return
        if side == _SIDE_REQUEST:
            kind = ApiChangeKind.REQUEST_SCHEMA_TIGHTENED if verdict in (_SUB, _INC) else ApiChangeKind.REQUEST_SCHEMA_LOOSENED
        else:
            kind = ApiChangeKind.RESPONSE_SCHEMA_COMPATIBLE if verdict == _SUB else ApiChangeKind.RESPONSE_SCHEMA_INCOMPATIBLE
        ctx.emit(kind, location, None, None, "schema 型变" if verdict != _INC else "schema 不可比变更")

    # ------------------------------------------------------------------ schema 子类型判定

    def _compare_schema(
        self,
        ctx: _Context,
        base_schema: Any,
        cur_schema: Any,
        side: str,
        location: str,
        base_ref: str | None,
        cur_ref: str | None,
        depth: int,
    ) -> str:
        """递归比较两侧 schema，返回 ``EQ`` / ``SUB``（当前收窄）/ ``SUPER``（当前放宽）/ ``INC``。"""
        if depth > MAX_SCHEMA_DEPTH:
            return _EQ
        if isinstance(base_schema, Mapping):
            base_schema, base_ref = ctx.resolve(base_schema, "baseline")
        if isinstance(cur_schema, Mapping):
            cur_schema, cur_ref = ctx.resolve(cur_schema, "current")
        key = (base_ref, cur_ref)
        if key != (None, None) and key in ctx.visiting:
            return _EQ
        if key != (None, None):
            ctx.visiting.add(key)
        try:
            base_nullable, base_core = _normalize(base_schema)
            cur_nullable, cur_core = _normalize(cur_schema)
            return self._compare_normalized(ctx, base_nullable, base_core, cur_nullable, cur_core, side, location, depth)
        finally:
            if key != (None, None):
                ctx.visiting.discard(key)

    def _compare_normalized(
        self,
        ctx: _Context,
        base_nullable: bool,
        base_core: Mapping[str, Any] | None,
        cur_nullable: bool,
        cur_core: Mapping[str, Any] | None,
        side: str,
        location: str,
        depth: int,
    ) -> str:
        """对已归一（可空剥离 / allOf 展平 / const→enum）的两侧核心 schema 比较。"""
        verdicts: set[str] = set()
        if base_nullable != cur_nullable:
            verdicts.add(_SUPER if cur_nullable else _SUB)
        base_empty = base_core is None
        cur_empty = cur_core is None
        if base_empty or cur_empty:
            if base_empty != cur_empty:
                verdicts.add(_SUB if base_empty else _SUPER)
            return _combine(verdicts)
        assert base_core is not None and cur_core is not None
        base_union = _union_of(base_core)
        cur_union = _union_of(cur_core)
        if base_union is not None or cur_union is not None:
            verdicts.add(self._compare_union(ctx, base_core, base_union, cur_core, cur_union, side, location, depth))
            return _combine(verdicts)
        base_object = _is_object(base_core)
        cur_object = _is_object(cur_core)
        if base_object != cur_object:
            verdicts.add(_INC)
            return _combine(verdicts)
        if base_object:
            assert cur_object
            verdicts.add(self._compare_object(ctx, base_core, cur_core, side, location, depth))
            return _combine(verdicts)
        base_array = _is_array(base_core)
        cur_array = _is_array(cur_core)
        if base_array != cur_array:
            verdicts.add(_INC)
            return _combine(verdicts)
        if base_array:
            assert cur_array
            verdicts.add(self._compare_array(ctx, base_core, cur_core, side, location, depth))
            return _combine(verdicts)
        verdicts.add(self._compare_scalar(base_core, cur_core))
        return _combine(verdicts)

    def _compare_scalar(self, base_core: Mapping[str, Any], cur_core: Mapping[str, Any]) -> str:
        """标量：类型偏序 / enum / 边界 / format / pattern 双向判定。"""
        sub = _scalar_sub(cur_core, base_core)
        super_ = _scalar_sub(base_core, cur_core)
        if sub and super_:
            return _EQ
        if sub:
            return _SUB
        if super_:
            return _SUPER
        return _INC

    def _compare_object(
        self, ctx: _Context, base: Mapping[str, Any], cur: Mapping[str, Any], side: str, location: str, depth: int
    ) -> str:
        """对象：属性增删 / required 集合 / 共有属性递归 / additionalProperties 三值格（按侧向）。"""
        verdicts: set[str] = set()
        skip_key = "readOnly" if side == _SIDE_REQUEST else "writeOnly"
        base_props = base.get("properties") or {}
        cur_props = cur.get("properties") or {}
        base_required = set(base.get("required") or [])
        cur_required = set(cur.get("required") or [])
        for name in sorted(set(base_props) | set(cur_props)):
            if (
                name in base_props
                and name in cur_props
                and ((base_props[name] or {}).get(skip_key) is True or (cur_props[name] or {}).get(skip_key) is True)
            ):
                continue
            if name not in cur_props:
                if (base_props[name] or {}).get(skip_key) is True:
                    continue
                verdicts.add(_SUB if side == _SIDE_REQUEST else _SUPER)
                continue
            if name not in base_props:
                if (cur_props[name] or {}).get(skip_key) is True:
                    continue
                if side == _SIDE_REQUEST:
                    verdicts.add(_EQ if name not in cur_required else _SUB)
                else:
                    verdicts.add(_SUB)
                continue
            verdicts.add(
                self._compare_schema(
                    ctx,
                    base_props[name],
                    cur_props[name],
                    side,
                    f"{location}/properties/{_escape(name)}",
                    None,
                    None,
                    depth + 1,
                )
            )
        if base_required != cur_required:
            added = cur_required - base_required
            removed = base_required - cur_required
            if added:
                verdicts.add(_SUB)
            if removed:
                verdicts.add(_SUPER)
        verdicts.add(_compare_additional_properties(ctx, base, cur, side, location, depth))
        return _combine(verdicts)

    def _compare_array(
        self, ctx: _Context, base: Mapping[str, Any], cur: Mapping[str, Any], side: str, location: str, depth: int
    ) -> str:
        """数组：``items`` / ``prefixItems`` 按侧向递归；元组长度收紧/放宽。"""
        verdicts: set[str] = set()
        if "items" in base or "items" in cur:
            verdicts.add(
                self._compare_schema(
                    ctx, base.get("items", True), cur.get("items", True), side, f"{location}/items", None, None, depth + 1
                )
            )
        raw_base_prefix = base.get("prefixItems")
        raw_cur_prefix = cur.get("prefixItems")
        base_prefix = raw_base_prefix if isinstance(raw_base_prefix, list) else []
        cur_prefix = raw_cur_prefix if isinstance(raw_cur_prefix, list) else []
        if base_prefix or cur_prefix:
            base_len = len(base_prefix)
            cur_len = len(cur_prefix)
            if cur_len != base_len:
                verdicts.add(_SUB if cur_len > base_len else _SUPER)
            for index in range(min(base_len, cur_len)):
                verdicts.add(
                    self._compare_schema(
                        ctx,
                        base_prefix[index],
                        cur_prefix[index],
                        side,
                        f"{location}/prefixItems/{index}",
                        None,
                        None,
                        depth + 1,
                    )
                )
        for key in ("minItems", "maxItems", "uniqueItems"):
            if base.get(key) != cur.get(key):
                verdicts.add(_bound_verdict(key, base.get(key), cur.get(key)))
        return _combine(verdicts)

    def _compare_union(
        self,
        ctx: _Context,
        base_core: Mapping[str, Any],
        base_union: tuple[str, list[Any]] | None,
        cur_core: Mapping[str, Any],
        cur_union: tuple[str, list[Any]] | None,
        side: str,
        location: str,
        depth: int,
    ) -> str:
        """非空联合：关键字互换（``oneOf ⊂ anyOf``）+ 分支按结构指纹无序配对的语言包含判定。"""
        if base_union is None:
            base_branches = [base_core]
            base_keyword = "anyOf"
        else:
            base_keyword, base_branches = base_union
        if cur_union is None:
            cur_branches = [cur_core]
            cur_keyword = "anyOf"
        else:
            cur_keyword, cur_branches = cur_union
        verdicts: set[str] = set()
        if base_union is not None and cur_union is not None and base_keyword != cur_keyword:
            verdicts.add(_SUB if (base_keyword, cur_keyword) == ("anyOf", "oneOf") else _SUPER)
        base_only = _set_difference(base_branches, cur_branches)
        cur_only = [
            c
            for c in _set_difference(cur_branches, base_branches)
            if not any(self._is_subtype(ctx, c, b, depth + 1) for b in base_branches)
        ]
        if not base_only and not cur_only:
            return _combine(verdicts)
        forward = all(any(self._is_subtype(ctx, b, c, depth + 1) for c in cur_branches) for b in base_only)
        backward = all(any(self._is_subtype(ctx, c, b, depth + 1) for b in base_branches) for c in cur_only)
        if forward and backward:
            pass
        elif forward:
            verdicts.add(_SUPER)
        elif backward:
            verdicts.add(_SUB)
        else:
            verdicts.add(_INC)
        return _combine(verdicts)

    def _is_subtype(self, ctx: _Context, narrow: Any, wide: Any, depth: int) -> bool:
        """纯格语义 ``narrow <: wide``（联合分支配对用；宽度子类型）。"""
        if depth > MAX_SCHEMA_DEPTH:
            return True
        if isinstance(narrow, Mapping):
            narrow, narrow_ref = ctx.resolve(narrow, "baseline")
        else:
            narrow_ref = None
        if isinstance(wide, Mapping):
            wide, wide_ref = ctx.resolve(wide, "current")
        else:
            wide_ref = None
        key = (narrow_ref, wide_ref)
        if key != (None, None) and key in ctx.visiting:
            return True
        if key != (None, None):
            ctx.visiting.add(key)
        try:
            narrow_nullable, narrow_core = _normalize(narrow)
            wide_nullable, wide_core = _normalize(wide)
            if narrow_nullable and not wide_nullable:
                return False
            if narrow_core is None or wide_core is None:
                return wide_core is None
            narrow_union = _union_of(narrow_core)
            wide_union = _union_of(wide_core)
            if narrow_union is not None or wide_union is not None:
                n_keyword, n_branches = narrow_union or ("anyOf", [narrow_core])
                w_keyword, w_branches = wide_union or ("anyOf", [wide_core])
                if n_keyword == "oneOf" and w_keyword == "anyOf":
                    return all(any(self._is_subtype(ctx, n, w, depth + 1) for w in w_branches) for n in n_branches)
                if n_keyword != w_keyword:
                    return False
                if _fingerprint(narrow_core) != _fingerprint(wide_core) and not _same_branches(n_branches, w_branches):
                    return all(any(self._is_subtype(ctx, n, w, depth + 1) for w in w_branches) for n in n_branches)
                return True
            if _is_object(narrow_core) != _is_object(wide_core) or _is_array(narrow_core) != _is_array(wide_core):
                return False
            if _is_object(narrow_core) and _is_object(wide_core):
                return self._object_subtype(ctx, narrow_core, wide_core, depth)
            if _is_array(narrow_core) and _is_array(wide_core):
                return self._is_subtype(ctx, narrow_core.get("items", True), wide_core.get("items", True), depth + 1)
            return _scalar_sub(narrow_core, wide_core)
        finally:
            if key != (None, None):
                ctx.visiting.discard(key)

    def _object_subtype(self, ctx: _Context, narrow: Mapping[str, Any], wide: Mapping[str, Any], depth: int) -> bool:
        """对象宽度子类型：``wide`` 的必填属性在 ``narrow`` 中存在且更窄；``required(wide) ⊆ required(narrow)``；AP 格。"""
        narrow_props = narrow.get("properties") or {}
        wide_props = wide.get("properties") or {}
        for name, wide_prop in wide_props.items():
            if name in narrow_props:
                if not self._is_subtype(ctx, narrow_props[name], wide_prop, depth + 1):
                    return False
            elif (wide_prop or {}).get("readOnly") is True:
                continue
            elif name in (wide.get("required") or []) or wide.get("additionalProperties", True) is False:
                return False
        if not set(wide.get("required") or []) <= set(narrow.get("required") or []):
            return False
        return _additional_properties_subtype(
            narrow.get("additionalProperties", True), wide.get("additionalProperties", True), ctx, depth
        )


_UNSET = object()


def _normalize(schema: Any) -> tuple[bool, Mapping[str, Any] | None]:
    """归一：剥离可空 null 分支、展平 ``allOf``、``const→enum``；返回 ``(可空标记, 核心 schema 或 None)``。"""
    if schema is None:
        return True, None
    if schema is True:
        return True, None
    if schema is False:
        return False, None
    if not isinstance(schema, Mapping):
        return True, {"type": schema} if isinstance(schema, str) else None
    core = dict(schema)
    nullable = False
    declared = core.pop("type", None)
    types = list(declared) if isinstance(declared, list) else ([declared] if declared is not None else [])
    if "null" in types:
        nullable = True
        types = [t for t in types if t != "null"]
    if len(types) == 1:
        core["type"] = types[0]
    elif types:
        core["type"] = types
    if "const" in core and "enum" not in core:
        core["enum"] = [core.pop("const")]
    elif "const" in core:
        core.pop("const", None)
    all_of = core.pop("allOf", None)
    if isinstance(all_of, list) and all_of:
        merged: dict[str, Any] = {}
        for part in all_of:
            part_nullable, part_core = _normalize(part)
            nullable = nullable or part_nullable
            if part_core:
                merged = _merge_all_of(merged, part_core)
        core = _merge_all_of(merged, core) if merged else core
    for keyword in _UNION_KEYWORDS:
        branches = core.get(keyword)
        if not isinstance(branches, list):
            continue
        non_null = [b for b in branches if not _is_null_branch(b)]
        if len(branches) - len(non_null) == 1:
            nullable = True
        if len(non_null) <= 1:
            core.pop(keyword, None)
            if non_null:
                inner_nullable, inner_core = _normalize(non_null[0])
                nullable = nullable or inner_nullable
                if inner_core:
                    core = _merge_all_of(core, inner_core)
            break
    if not core or (set(core) <= {"description", "title", "example", "examples", "default"}):
        return nullable, None
    return nullable, core


def _merge_all_of(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, Any]:
    """``allOf`` 展平：属性并集、required 并集、其余右侧覆盖。"""
    merged = dict(left)
    for key, value in right.items():
        if key == "properties" and isinstance(merged.get("properties"), Mapping):
            merged["properties"] = {**merged["properties"], **value}
        elif key == "required" and isinstance(merged.get("required"), list):
            merged["required"] = sorted(set(merged["required"]) | set(value))
        else:
            merged[key] = value
    return merged


def _is_null_branch(branch: Any) -> bool:
    return isinstance(branch, Mapping) and branch.get("type") == "null"


def _union_of(core: Mapping[str, Any]) -> tuple[str, list[Any]] | None:
    """提取非空联合 ``(关键字, 全部分支)``；单分支联合视为非联合。"""
    for keyword in _UNION_KEYWORDS:
        branches = core.get(keyword)
        if isinstance(branches, list) and len(branches) > 1:
            return keyword, list(branches)
    return None


def _is_object(core: Mapping[str, Any]) -> bool:
    declared = core.get("type")
    types = declared if isinstance(declared, list) else [declared]
    return "object" in types or "properties" in core


def _is_array(core: Mapping[str, Any]) -> bool:
    declared = core.get("type")
    types = declared if isinstance(declared, list) else [declared]
    return "array" in types or "items" in core or "prefixItems" in core


def _language(core: Mapping[str, Any]) -> frozenset[str]:
    """基本类型语言（``number`` 含 ``integer``）。"""
    declared = core.get("type")
    types = set(declared) if isinstance(declared, list) else ({declared} if declared else set())
    if "number" in types:
        types.add("integer")
    return frozenset(types) if types else frozenset({"string", "integer", "number", "boolean", "object", "array", "null"})


def _enum_of(core: Mapping[str, Any]) -> tuple[Any, ...] | None:
    """``enum`` 取值（``None`` 表示无枚举约束）。"""
    values = core.get("enum")
    return tuple(values) if isinstance(values, list) else None


def _scalar_sub(narrow: Mapping[str, Any], wide: Mapping[str, Any]) -> bool:
    """标量/通用格：``narrow <: wide``（类型语言 ⊆、enum ⊆、边界更紧、format/pattern 保持）。"""
    if not _language(narrow) <= _language(wide):
        return False
    narrow_enum = _enum_of(narrow)
    wide_enum = _enum_of(wide)
    if wide_enum is not None and narrow_enum is None:
        return False
    if (
        narrow_enum is not None
        and wide_enum is not None
        and not set(map(_hashable, narrow_enum)) <= set(map(_hashable, wide_enum))
    ):
        return False
    for key in _BOUND_TIGHTENING_KEYS:
        if key in wide and key in narrow and narrow[key] < wide[key]:
            return False
        if key in wide and key not in narrow and wide[key] > 0:
            return False
    for key in _BOUND_LOOSENING_KEYS:
        if key in wide and key in narrow and narrow[key] > wide[key]:
            return False
        if key in wide and key not in narrow:
            return False
    for key in _EXCLUSIVE_KEYS:
        if wide.get(key) is True and narrow.get(key) is not True:
            return False
    for key in _STRING_KEYS:
        if key in wide and wide[key] != narrow.get(key):
            return False
    return True


def _bound_verdict(key: str, base_value: Any, cur_value: Any) -> str:
    """边界变更方向：收紧 → SUB；放宽 → SUPER；其余 INC。"""
    tightening = key in _BOUND_TIGHTENING_KEYS
    if base_value is None or cur_value is None:
        return _SUB if cur_value is not None else _SUPER
    if cur_value == base_value:
        return _EQ
    tightened = cur_value > base_value if tightening else cur_value < base_value
    return _SUB if tightened else _SUPER


def _compare_additional_properties(
    ctx: _Context, base: Mapping[str, Any], cur: Mapping[str, Any], side: str, location: str, depth: int
) -> str:
    """``additionalProperties`` 三值格按侧向：请求 ``AP_old <: AP_new`` 成立=放宽；响应 ``AP_new <: AP_old`` 成立=兼容。"""
    base_ap = base.get("additionalProperties", True)
    cur_ap = cur.get("additionalProperties", True)
    base_rank, base_sigma = _ap_rank(base_ap)
    cur_rank, cur_sigma = _ap_rank(cur_ap)
    if base_rank == cur_rank:
        if base_sigma is None or cur_sigma is None:
            return _EQ
        if _fingerprint(base_sigma) == _fingerprint(cur_sigma):
            return _EQ
        verdict = _compare_sigma(ctx, base_sigma, cur_sigma, depth)
        return verdict
    old_sub_new = cur_rank >= base_rank or (base_rank == 1 and cur_rank == 0)
    new_sub_old = cur_rank <= base_rank
    if side == _SIDE_REQUEST:
        if old_sub_new and not new_sub_old:
            return _SUPER
        if new_sub_old and not old_sub_new:
            return _SUB
        return _INC
    if new_sub_old and not old_sub_new:
        return _SUB
    if old_sub_new and not new_sub_old:
        return _SUPER
    return _INC


def _ap_rank(value: Any) -> tuple[int, Mapping[str, Any] | None]:
    """三值格取秩：``⊥(false)=0 < σ=1 < ⊤(true/省略/{})=2``。"""
    if value is True or value is None or (isinstance(value, Mapping) and not value):
        return 2, None
    if value is False:
        return 0, None
    return 1, value


def _compare_sigma(ctx: _Context, base_sigma: Mapping[str, Any], cur_sigma: Mapping[str, Any], depth: int) -> str:
    """σ 之间按值 schema 同向比较（当前更窄 = SUB；更宽 = SUPER；不可比 = INC）。"""
    base_nullable, base_core = _normalize(base_sigma)
    cur_nullable, cur_core = _normalize(cur_sigma)
    verdicts: set[str] = set()
    if base_nullable != cur_nullable:
        verdicts.add(_SUPER if cur_nullable else _SUB)
    if base_core is None or cur_core is None:
        if base_core is None and cur_core is None:
            return _combine(verdicts)
        verdicts.add(_SUB if base_core is None else _SUPER)
        return _combine(verdicts)
    if _is_object(base_core) and _is_object(cur_core):
        verdicts.add(_compare_sigma_objects(ctx, base_core, cur_core, depth))
        return _combine(verdicts)
    cur_narrower = _scalar_sub(cur_core, base_core)
    base_narrower = _scalar_sub(base_core, cur_core)
    if cur_narrower and base_narrower:
        pass
    elif cur_narrower:
        verdicts.add(_SUB)
    elif base_narrower:
        verdicts.add(_SUPER)
    else:
        verdicts.add(_INC)
    return _combine(verdicts)


def _compare_sigma_objects(ctx: _Context, base_core: Mapping[str, Any], cur_core: Mapping[str, Any], depth: int) -> str:
    """σ 为对象时的同向比较：共有属性递归、属性增删与 required 集合（宽 = SUPER / 窄 = SUB）。"""
    verdicts: set[str] = set()
    base_props = base_core.get("properties") or {}
    cur_props = cur_core.get("properties") or {}
    for name in sorted(set(base_props) & set(cur_props)):
        verdicts.add(_compare_sigma(ctx, base_props[name], cur_props[name], depth + 1))
    for name in sorted(set(base_props) - set(cur_props)):
        verdicts.add(_SUPER if name not in (base_core.get("required") or []) else _SUPER)
    for name in sorted(set(cur_props) - set(base_props)):
        verdicts.add(_SUB)
    base_required = set(base_core.get("required") or [])
    cur_required = set(cur_core.get("required") or [])
    if cur_required - base_required:
        verdicts.add(_SUB)
    if base_required - cur_required:
        verdicts.add(_SUPER)
    return _combine(verdicts)


def _additional_properties_subtype(narrow_ap: Any, wide_ap: Any, ctx: _Context, depth: int) -> bool:
    """纯格 ``AP(narrow) <: AP(wide)``。"""
    narrow_rank, narrow_sigma = _ap_rank(narrow_ap)
    wide_rank, wide_sigma = _ap_rank(wide_ap)
    if wide_rank == 2:
        return True
    if narrow_rank == 2:
        return False
    if wide_rank == 0:
        return narrow_rank == 0
    if narrow_rank == 0:
        return True
    assert narrow_sigma is not None and wide_sigma is not None
    return _compare_sigma(ctx, wide_sigma, narrow_sigma, depth) in (_EQ, _SUB)


def _fingerprint(schema: Any) -> str:
    """结构指纹（键排序、``$ref`` 归一为组件名、环占位）。"""
    import json

    def _norm(node: Any) -> Any:
        if isinstance(node, Mapping):
            return {k: ("$ref" if k == "$ref" else _norm(v)) for k, v in sorted(node.items())}
        if isinstance(node, list):
            return [_norm(item) for item in node]
        return node

    return json.dumps(_norm(schema), sort_keys=True, default=str)


def _same_branches(left: list[Any], right: list[Any]) -> bool:
    """分支集合按指纹相等。"""
    return sorted(map(_fingerprint, left)) == sorted(map(_fingerprint, right))


def _set_difference(left: list[Any], right: list[Any]) -> list[Any]:
    """按指纹求 ``left − right``。"""
    right_prints = {fingerprint for fingerprint in map(_fingerprint, right)}
    return [item for item in left if _fingerprint(item) not in right_prints]


def _hashable(value: Any) -> Any:
    """把枚举值转为可哈希形态。"""
    return _fingerprint(value) if isinstance(value, (Mapping, list)) else value


def _combine(verdicts: set[str]) -> str:
    """汇总嵌套结论：含 INC 或 SUB/SUPER 并存 → INC。"""
    verdicts = verdicts - {_EQ}
    if not verdicts:
        return _EQ
    if _INC in verdicts or (_SUB in verdicts and _SUPER in verdicts):
        return _INC
    return next(iter(verdicts))


def _normalized_media(content: Mapping[str, Any]) -> dict[str, Any]:
    """媒体类型键按 RFC 9110 小写归一。"""
    return {str(media).lower(): media_value for media, media_value in content.items()}


def _normalize_security(value: Any) -> list[dict[str, list[str]]]:
    """归一安全要求列表（``None`` 视为 ``[]``；列表项键排序）。"""
    if not isinstance(value, list):
        return []
    normalized: list[dict[str, list[str]]] = []
    for item in value:
        if isinstance(item, Mapping):
            normalized.append({str(k): sorted(map(str, v or [])) for k, v in sorted(item.items())})
    return normalized


def _security_implies(base: list[dict[str, list[str]]], cur: list[dict[str, list[str]]]) -> bool:
    """布尔蕴含 ``B ⟹ C``：``C`` 为空（无认证）恒真；否则每个基线 OR 项须被某当前 OR 项的键与 scopes 包含。"""
    if not cur:
        return True
    if not base:
        return False
    for b_item in base:
        if not any(
            set(c_item) <= set(b_item) and all(set(c_item[k]) <= set(b_item.get(k, [])) for k in c_item) for c_item in cur
        ):
            return False
    return True


def _merged_parameters(
    path_item: Mapping[str, Any], operation: Mapping[str, Any]
) -> list[tuple[Mapping[str, Any], str | None]]:
    """合并路径级与操作级参数（操作级覆盖同名），就地展开 ``$ref`` 由 ``_compare_schema`` 处理。"""
    path_params = [p for p in (path_item.get("parameters") or []) if isinstance(p, Mapping)]
    op_params = [p for p in (operation.get("parameters") or []) if isinstance(p, Mapping)]
    op_names = {p.get("name") for p in op_params}
    merged = [p for p in path_params if p.get("name") not in op_names] + op_params
    return [(p, None) for p in merged]


def _escape(token: str) -> str:
    """JSON Pointer 转义（``~``→``~0``、``/``→``~1``）。"""
    return token.replace("~", "~0").replace("/", "~1")
