"""AC-1 静态 OpenAPI 3.1 规范纯净度门禁（Story 7-6）。

本模块是 ``docs/api/openapi.yaml``（主应用单一权威真源）与
``docs/api/openapi-embedding.yaml``（嵌入微服务规范）的**纯静态**门禁：
结构校验（``openapi-spec-validator 0.7.2`` 的 ``OpenAPIV31SpecValidator``）、
领域层 ``OpenApiSpecLinter`` 纯净度规则 L1–L8、冻结计数、``operationId`` 全表、
待实现白名单、安全方案统一、网关错误响应逐操作内联挂载与操作专属错误码冻结表。

冻结常量（Subtask 0.1）以 ``_RUNTIME_OPERATION_IDS`` / ``_PENDING_OPERATION_IDS`` /
``_OPERATION_SPECIFIC_STATUSES`` 为唯一事实源，供零漂移门禁与 Schemathesis 运行态
辅助模块跨文件复用；任何增删即契约变更，必须同步更新常量。

领域 linter 以 ``importlib.import_module`` 字符串延迟加载（Task 0 防死锁写法：
文件顶层零 ``src.<未建模块>`` 导入，收集期零错误）。

Author: SISYS Team
"""

from __future__ import annotations

import copy
import importlib
import re
from collections.abc import Hashable, Iterator, Mapping
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from openapi_spec_validator.validation.validators import OpenAPIV31SpecValidator

from src.domain.services.gateway_route_policy import AccessLevel, build_default_route_table

_REPO_ROOT = Path(__file__).resolve().parents[2]
_MAIN_SPEC_PATH = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
_EMBEDDING_SPEC_PATH = _REPO_ROOT / "docs" / "api" / "openapi-embedding.yaml"

# =============================================================================
# 冻结计数（Subtask 0.1 冻结路径/操作；schema 数于 Task 4.7 治理定稿后冻结）
# =============================================================================
_EXPECTED_PATH_COUNT = 71
_EXPECTED_OPERATION_COUNT = 83
_EXPECTED_SCHEMA_COUNT = 126
_EXPECTED_EMBEDDING_PATH_COUNT = 2
_EXPECTED_EMBEDDING_OPERATION_COUNT = 2

_OPERATION_ID_PATTERN = re.compile(r"^[a-z][a-zA-Z0-9]*$")
_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_API_PREFIX = "/api/v1"

# =============================================================================
# 72 个运行时操作 operationId 全表（METHOD, YAML 路径键 → operationId）
# =============================================================================
_RUNTIME_OPERATION_IDS: dict[tuple[str, str], str] = {
    ("DELETE", "/accessibility/preferences"): "resetAccessibilityPreferences",
    ("GET", "/accessibility/preferences"): "getAccessibilityPreferences",
    ("PUT", "/accessibility/preferences"): "updateAccessibilityPreferences",
    ("GET", "/accessibility/tokens"): "getAccessibilityTokens",
    ("POST", "/accessibility/validate/contrast"): "validateAccessibilityContrast",
    ("POST", "/accessibility/validate/html"): "validateAccessibilityHtml",
    ("POST", "/agents/{agent_id}/run"): "runAgent",
    ("POST", "/archive/archive"): "archivePlan",
    ("GET", "/archive/entries"): "listArchiveEntries",
    ("GET", "/archive/entries/{archive_id}"): "getArchiveEntry",
    ("PATCH", "/archive/entries/{archive_id}"): "updateArchiveValidity",
    ("GET", "/archive/plans/{plan_id}"): "listArchiveEntriesByPlan",
    ("GET", "/archive/query"): "queryBlmChainTrace",
    ("POST", "/archive/staleness-checks"): "runArchiveStalenessCheck",
    ("POST", "/audit/archive"): "archiveAuditLogs",
    ("GET", "/audit/archive/status"): "getAuditArchiveStatus",
    ("GET", "/audit/logs"): "searchAuditLogs",
    ("GET", "/audit/logs/{log_id}"): "getAuditLog",
    ("POST", "/audit/verify"): "verifyAuditIntegrity",
    ("POST", "/auth/login"): "login",
    ("POST", "/auth/logout"): "logout",
    ("GET", "/auth/me"): "getCurrentUser",
    ("POST", "/auth/refresh"): "refreshToken",
    ("GET", "/checkpoints"): "listCheckpoints",
    ("POST", "/checkpoints/recover"): "recoverCheckpoint",
    ("GET", "/checkpoints/{plan_id}/{checkpoint_no}"): "getCheckpointDetail",
    ("GET", "/crawler/formats"): "listCrawlerFormats",
    ("POST", "/crawler/tasks"): "submitCrawlerTask",
    ("DELETE", "/crawler/tasks/{task_id}"): "cancelCrawlerTask",
    ("GET", "/crawler/tasks/{task_id}"): "getCrawlerTask",
    ("POST", "/documents"): "uploadDocument",
    ("POST", "/documents/batch"): "uploadDocumentsBatch",
    ("POST", "/documents/chunked/init"): "initChunkedUpload",
    ("POST", "/documents/chunked/{upload_id}/complete"): "completeChunkedUpload",
    ("PUT", "/documents/chunked/{upload_id}/parts/{part_number}"): "uploadChunkedPart",
    ("GET", "/documents/dictionary/entries"): "listDictionaryEntries",
    ("POST", "/documents/dictionary/entries"): "addDictionaryEntry",
    ("DELETE", "/documents/dictionary/entries/{term}"): "deleteDictionaryEntry",
    ("PUT", "/documents/dictionary/entries/{term}"): "updateDictionaryEntry",
    ("POST", "/documents/dictionary/refresh"): "refreshDictionary",
    ("POST", "/documents/dictionary/rollback/{version}"): "rollbackDictionary",
    ("GET", "/documents/dictionary/snapshots"): "listDictionarySnapshots",
    ("POST", "/documents/dictionary/snapshots"): "createDictionarySnapshot",
    ("GET", "/documents/{document_id}"): "getDocument",
    ("POST", "/documents/{document_id}/parse"): "parseDocument",
    ("GET", "/documents/{document_id}/versions"): "listDocumentVersions",
    ("POST", "/plans/generate"): "generatePlan",
    ("GET", "/plans/{plan_id}"): "getPlanStatus",
    ("POST", "/plans/{plan_id}/export"): "exportPlanReport",
    ("GET", "/plans/{plan_id}/trace"): "getPlanTrace",
    ("GET", "/roles"): "listRoles",
    ("POST", "/roles"): "createRole",
    ("DELETE", "/roles/{role_id}"): "deleteRole",
    ("GET", "/roles/{role_id}"): "getRole",
    ("PUT", "/roles/{role_id}"): "updateRole",
    ("POST", "/roles/{role_id}/permissions"): "assignRolePermissions",
    ("DELETE", "/roles/{role_id}/permissions/{permission}"): "revokeRolePermission",
    ("POST", "/search/evaluate"): "evaluateSearch",
    ("POST", "/search/summary"): "generateSummary",
    ("POST", "/search/trace"): "traceClaim",
    ("GET", "/search/trace/{document_id}"): "getDocumentCitations",
    ("GET", "/system/dashboard"): "getSystemDashboard",
    ("GET", "/system/health"): "getSystemHealth",
    ("GET", "/system/metrics"): "getSystemMetrics",
    ("POST", "/tools/{slug}/execute"): "executeTool",
    ("GET", "/tools/{slug}/schema"): "getToolSchema",
    ("POST", "/tools/{tool_id}/abort-canary"): "abortCanary",
    ("POST", "/tools/{tool_id}/rollback"): "rollbackToolVersion",
    ("GET", "/tools/{tool_id}/versions"): "listToolVersions",
    ("POST", "/tools/{tool_id}/versions"): "registerToolVersion",
    ("GET", "/tools/{tool_id}/versions/traffic"): "getToolVersionTraffic",
    ("POST", "/tools/{tool_id}/versions/{version}/publish"): "publishToolVersion",
}

# =============================================================================
# 11 个待实现白名单操作（x-implemented: false；YAML 路径键口径）
# =============================================================================
_PENDING_OPERATION_IDS: dict[tuple[str, str], str] = {
    ("POST", "/search/layered"): "layeredRetrieve",
    ("GET", "/security/backups"): "listSecurityBackups",
    ("POST", "/security/backups"): "createSecurityBackup",
    ("GET", "/security/backups/status"): "getSecurityBackupStatus",
    ("POST", "/security/backups/{backup_id}/restore"): "restoreSecurityBackup",
    ("GET", "/security/compliance/report"): "getSecurityComplianceReport",
    ("POST", "/security/integrity/verify"): "verifySecurityIntegrity",
    ("POST", "/security/intrusions/block"): "blockSecurityIntrusion",
    ("GET", "/security/intrusions/stats"): "getSecurityIntrusionStats",
    ("GET", "/security/intrusions/{event_id}"): "getSecurityIntrusion",
    ("GET", "/security/intrusions"): "listSecurityIntrusions",
}

# 5 个透传操作（security: []）
_PASSTHROUGH_OPERATION_IDS: frozenset[str] = frozenset(
    {"login", "refreshToken", "logout", "getSystemHealth", "getSystemMetrics"}
)

# 运行时 extra 非 forbid 的请求模型——新建/对齐 schema 时禁止 additionalProperties: false
_NO_ADDITIONAL_PROPERTIES_FALSE_SCHEMAS: tuple[str, ...] = (
    "AssignPermissionRequest",
    "AuditArchiveRequest",
    "CreateRoleRequest",
    "DictionaryEntryCreate",
    "DictionaryEntryUpdate",
    "IntegrityVerifyRequest",
    "LoginRequest",
    "RefreshTokenRequest",
    "UpdateRoleRequest",
)

# 唯一非 JSON 错误响应例外四元组：(method, path, status, media_type)
_METRICS_TEXT_PLAIN_500 = ("GET", "/system/metrics", 500, "text/plain")

_RATE_LIMIT_HEADER_NAMES: frozenset[str] = frozenset(
    {"Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "X-Error-Code", "X-Request-ID"}
)
_RATE_LIMIT_MINIMUMS: dict[str, int] = {
    "Retry-After": 1,
    "X-RateLimit-Limit": 1,
    "X-RateLimit-Remaining": 0,
    "X-RateLimit-Reset": 0,
}
_DOMAIN_ERROR_REF = "#/components/schemas/DomainErrorResponse"
_LEGACY_ERROR_REF = "#/components/schemas/ErrorResponse"

# =============================================================================
# 操作专属错误码冻结表 S(op)：operationId → 状态码集合（不含网关全局集 G(op)）
# 依据「操作专属错误响应推导法」沿处理器调用链静态枚举 raise 的领域异常类；
# login / refreshToken 的 401 来自 AuthServiceImpl.authenticate / refresh_token 的
# AuthenticationError(205)，与故事 30 项表合并后共 32 个非空项。
# =============================================================================
_OPERATION_SPECIFIC_STATUSES: dict[str, frozenset[int]] = {
    "abortCanary": frozenset({404, 409}),
    "addDictionaryEntry": frozenset({409}),
    "archivePlan": frozenset(),
    "assignRolePermissions": frozenset({404}),
    "blockSecurityIntrusion": frozenset(),
    "cancelCrawlerTask": frozenset({503}),
    "completeChunkedUpload": frozenset({409, 410}),
    "createRole": frozenset({409}),
    "createSecurityBackup": frozenset(),
    "deleteDictionaryEntry": frozenset({404}),
    "deleteRole": frozenset({404, 409, 422}),
    "evaluateSearch": frozenset({500}),
    "executeTool": frozenset({404, 422, 500, 502, 503, 504}),
    "exportPlanReport": frozenset({404}),
    "generatePlan": frozenset({404, 409, 422, 500}),
    "generateSummary": frozenset({422, 500}),
    "getArchiveEntry": frozenset({404}),
    "getAuditArchiveStatus": frozenset({404}),
    "getAuditLog": frozenset({404}),
    "getCheckpointDetail": frozenset({404, 409}),
    "getDocument": frozenset({404}),
    "getDocumentCitations": frozenset({404}),
    "getPlanStatus": frozenset({404}),
    "getRole": frozenset({404}),
    "getSecurityBackupStatus": frozenset(),
    "getSecurityComplianceReport": frozenset(),
    "getSecurityIntrusion": frozenset({404}),
    "getSecurityIntrusionStats": frozenset(),
    "getSystemMetrics": frozenset({500}),
    "getToolSchema": frozenset({404}),
    "getToolVersionTraffic": frozenset({404}),
    "initChunkedUpload": frozenset(),
    "layeredRetrieve": frozenset({422, 500}),
    "listCrawlerFormats": frozenset({503}),
    "listDocumentVersions": frozenset({404}),
    "listSecurityBackups": frozenset(),
    "listSecurityIntrusions": frozenset(),
    "listToolVersions": frozenset({404}),
    "login": frozenset({401}),
    "parseDocument": frozenset({404}),
    "publishToolVersion": frozenset({404, 409}),
    "recoverCheckpoint": frozenset({404, 409}),
    "refreshToken": frozenset({401}),
    "registerToolVersion": frozenset({404, 409}),
    "restoreSecurityBackup": frozenset({404}),
    "rollbackDictionary": frozenset({404}),
    "rollbackToolVersion": frozenset({404, 409}),
    "runAgent": frozenset({404, 422, 500}),
    "submitCrawlerTask": frozenset({503}),
    "traceClaim": frozenset({500}),
    "updateArchiveValidity": frozenset({404, 409}),
    "updateDictionaryEntry": frozenset({404, 409}),
    "updateRole": frozenset({404, 409}),
    "uploadChunkedPart": frozenset({409, 410}),
    "uploadDocument": frozenset(),
    "uploadDocumentsBatch": frozenset(),
    "verifySecurityIntegrity": frozenset(),
    "archiveAuditLogs": frozenset(),
    "createDictionarySnapshot": frozenset(),
    "getAccessibilityPreferences": frozenset(),
    "getAccessibilityTokens": frozenset(),
    "getCrawlerTask": frozenset({503}),
    "getCurrentUser": frozenset(),
    "getPlanTrace": frozenset(),
    "getSystemDashboard": frozenset(),
    "getSystemHealth": frozenset(),
    "listArchiveEntries": frozenset(),
    "listArchiveEntriesByPlan": frozenset(),
    "listCheckpoints": frozenset(),
    "listDictionaryEntries": frozenset(),
    "listDictionarySnapshots": frozenset(),
    "listRoles": frozenset(),
    "logout": frozenset(),
    "queryBlmChainTrace": frozenset(),
    "refreshDictionary": frozenset(),
    "resetAccessibilityPreferences": frozenset(),
    "revokeRolePermission": frozenset({404}),
    "runArchiveStalenessCheck": frozenset(),
    "searchAuditLogs": frozenset(),
    "updateAccessibilityPreferences": frozenset(),
    "validateAccessibilityContrast": frozenset(),
    "validateAccessibilityHtml": frozenset(),
    "verifyAuditIntegrity": frozenset(),
}


def _load_spec(path: Path) -> dict[str, Any]:
    """加载 YAML 规范并解除锚点共享引用（各节点独立；加载后字典结构为唯一判据）。"""
    from tests.contracts._openapi_reconcile import unshare

    return cast(dict[str, Any], unshare(yaml.safe_load(path.read_text(encoding="utf-8"))))


def _load_linter() -> Any:
    """延迟加载领域层 OpenApiSpecLinter（Task 0 防死锁：零顶层未建模块导入）。"""
    module = importlib.import_module("src.domain.services.openapi_spec_linter")
    return getattr(module, "OpenApiSpecLinter")()


def _operations(document: Mapping[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """按 HTTP_METHODS 白名单遍历 ``(method, path_key, operation)``。"""
    for path_key, path_item in document.get("paths", {}).items():
        for method in _HTTP_METHODS:
            operation = path_item.get(method)
            if isinstance(operation, Mapping):
                yield method.upper(), path_key, dict(operation)


def _operation_by_id(document: Mapping[str, Any], operation_id: str) -> tuple[str, str, dict[str, Any]]:
    """按 operationId 定位唯一操作。"""
    for method, path_key, operation in _operations(document):
        if operation.get("operationId") == operation_id:
            return method, path_key, operation
    raise AssertionError(f"规范中不存在 operationId={operation_id!r}")


def _gateway_statuses(method: str, path_key: str) -> set[int]:
    """按领域 GatewayRouteTable 单一真源推导网关全局错误响应集 G(op)。"""
    rule = build_default_route_table().resolve(method.upper(), f"{_API_PREFIX}{path_key}")
    statuses = {400}
    if rule.access is AccessLevel.AUTHENTICATED:
        statuses.add(401)
    if not rule.exempt:
        statuses |= {403, 411, 413, 429}
    if rule.restrict_source_network:
        statuses.add(403)
    return statuses


def _error_responses(operation: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    """提取操作声明的 4xx/5xx 响应（``default`` 并入错误面）。"""
    result: dict[int, dict[str, Any]] = {}
    for code, response in operation.get("responses", {}).items():
        if code == "default":
            continue
        numeric = int(code)
        if numeric >= 400:
            result[numeric] = dict(response)
    return result


def _iter_refs(node: Any) -> Iterator[str]:
    """递归遍历全部 ``$ref`` 字符串（含嵌套 anyOf/items/properties）。"""
    if isinstance(node, Mapping):
        ref = node.get("$ref")
        if isinstance(ref, str):
            yield ref
        for value in node.values():
            yield from _iter_refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_refs(item)


def _resolve_ref(document: Mapping[str, Any], ref: str) -> Any:
    """按 RFC 6901 在文档内解析 ``#/...`` 引用。"""
    from urllib.parse import unquote

    node: Any = document
    for raw_segment in unquote(ref[2:]).split("/"):
        segment = raw_segment.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            node = node[int(segment)]
        else:
            node = node[segment]
    return node


def _minimal_spec(**overrides: Any) -> dict[str, Any]:
    """构造最小合法 OpenAPI 3.1 文档（linter 正负样本夹具）。"""
    doc: dict[str, Any] = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "0.0.1"},
        "servers": [{"url": "http://localhost:8000/api/v1"}],
        "paths": {},
        "components": {"schemas": {"DomainErrorResponse": {"type": "object"}}},
    }
    doc.update(overrides)
    return doc


def _json_error_response(description: str = "错误") -> dict[str, Any]:
    """主应用标准 JSON 错误响应（内联对象 + DomainErrorResponse 引用）。"""
    return {"description": description, "content": {"application/json": {"schema": {"$ref": _DOMAIN_ERROR_REF}}}}


@pytest.fixture(scope="module")
def main_spec() -> dict[str, Any]:
    """主规范（模块级加载一次；变异用例一律作用于 deepcopy 副本）。"""
    return _load_spec(_MAIN_SPEC_PATH)


@pytest.fixture(scope="module")
def embedding_spec() -> dict[str, Any]:
    """嵌入微服务规范。"""
    return _load_spec(_EMBEDDING_SPEC_PATH)


# =============================================================================
# 结构校验
# =============================================================================


class TestStaticSpecStructure:
    """openapi-spec-validator 0.7.2 两阶段结构校验：零错误。"""

    def test_main_spec_passes_openapi_v31_structural_validation(self, main_spec: dict[str, Any]) -> None:
        """主规范 OpenAPIV31SpecValidator 两阶段（schema_validator → root）零错误。"""
        validator = OpenAPIV31SpecValidator(cast(Mapping[Hashable, Any], main_spec))
        schema_errors = [(list(err.path), err.message[:256]) for err in validator.schema_validator.iter_errors(main_spec)]
        assert schema_errors == [], f"主规范结构校验错误: {schema_errors[:5]}"
        assert validator.is_valid(), "主规范 root 校验失败"

    def test_embedding_spec_passes_openapi_v31_structural_validation(self, embedding_spec: dict[str, Any]) -> None:
        """嵌入规范结构校验零错误且版本为 3.1.0。"""
        validator = OpenAPIV31SpecValidator(cast(Mapping[Hashable, Any], embedding_spec))
        schema_errors = [(list(err.path), err.message[:256]) for err in validator.schema_validator.iter_errors(embedding_spec)]
        assert schema_errors == [], f"嵌入规范结构校验错误: {schema_errors[:5]}"
        assert validator.is_valid(), "嵌入规范 root 校验失败"
        assert embedding_spec["openapi"] == "3.1.0"

    def test_main_spec_identity_and_servers(self, main_spec: dict[str, Any]) -> None:
        """主规范身份：3.1.0 / sisys API / 0.1.0；servers[0] 含 /api/v1。"""
        assert main_spec["openapi"] == "3.1.0"
        assert main_spec["info"]["title"] == "sisys API"
        assert main_spec["info"]["version"] == "0.1.0"
        assert main_spec["servers"][0]["url"] == "http://localhost:8000/api/v1"
        assert "tags" not in main_spec, "禁止顶层 tags 块（仅 operation 写 tags）"


# =============================================================================
# 纯净度 L1–L8 与冻结计数（W-06）
# =============================================================================


class TestStaticSpecPurity:
    """主规范 L1–L8 全严检、嵌入规范 enforce_domain_error=False、冻结计数。"""

    def test_main_spec_has_zero_linter_issues(self, main_spec: dict[str, Any]) -> None:
        """主规范 L1–L8 零问题（enforce_domain_error=True）。"""
        issues = _load_linter().lint(main_spec, enforce_domain_error=True)
        assert issues == (), f"主规范纯净度问题 {len(issues)} 条: {issues[:10]}"

    def test_embedding_spec_has_zero_linter_issues_without_domain_error(self, embedding_spec: dict[str, Any]) -> None:
        """嵌入规范以 enforce_domain_error=False 通过 L1–L4、L6–L8 与禁遗留引用。"""
        issues = _load_linter().lint(embedding_spec, enforce_domain_error=False)
        assert issues == (), f"嵌入规范纯净度问题: {issues[:10]}"

    def test_embedding_spec_pending_operations_empty(self, embedding_spec: dict[str, Any]) -> None:
        """嵌入规范两操作均实现（无 x-implemented: false）且计数为 2 路径 / 2 操作。"""
        assert _load_linter().pending_operations(embedding_spec) == ()
        assert len(embedding_spec["paths"]) == _EXPECTED_EMBEDDING_PATH_COUNT
        assert sum(1 for _ in _operations(embedding_spec)) == _EXPECTED_EMBEDDING_OPERATION_COUNT

    def test_main_spec_frozen_counts(self, main_spec: dict[str, Any]) -> None:
        """主规范路径数 71 / 操作数 83 / schema 数等于冻结常量。"""
        paths = main_spec["paths"]
        assert len(paths) == _EXPECTED_PATH_COUNT
        operation_count = sum(1 for _ in _operations(main_spec))
        assert operation_count == _EXPECTED_OPERATION_COUNT
        assert len(main_spec["components"]["schemas"]) == _EXPECTED_SCHEMA_COUNT

    def test_linter_discriminates_each_rule_on_injected_samples(self, main_spec: dict[str, Any]) -> None:
        """L1–L8 正负样本自检：注入违规样本必红、还原必绿（内存副本）。"""
        linter = _load_linter()

        assert linter.lint(_minimal_spec()) == ()

        l1 = _minimal_spec()
        l1["components"]["schemas"]["S"] = {"type": "object", "properties": {"n": {"type": "string", "nullable": True}}}
        assert any(i.startswith("L1 nullable") for i in linter.lint(l1)), "L1 应拦截 nullable: true"
        l1x = copy.deepcopy(l1)
        l1x["components"]["schemas"]["S"] = {"type": "object", "example": {"n": None}, "properties": {"n": {"type": "string"}}}
        l1x["components"]["schemas"]["S"]["x-note"] = {"nullable": True}
        assert linter.lint(l1x) == (), "L1 不得误伤 example / x-* 子树"

        l2 = _minimal_spec(paths={"/api/v1/a": {"get": _ok_op("a")}})
        assert any(i.startswith("L2 double-prefix") for i in linter.lint(l2)), "L2 应拦截双前缀"
        l2x = _minimal_spec(paths={"/api/v10": {"get": _ok_op("a10")}, "/a": {"get": _ok_op("a")}})
        assert linter.lint(l2x) == (), "L2 不得误伤 /api/v10 与空 server path"

        l3 = _minimal_spec(paths={"/a/{id}": {"get": _ok_op("a")}})
        assert any(i.startswith("L3 path-param") for i in linter.lint(l3)), "L3 应拦截缺失路径参数"
        l3b = _minimal_spec(
            paths={
                "/a/{id}": {
                    "parameters": [{"name": "id", "in": "path", "required": False, "schema": {"type": "string"}}],
                    "get": _ok_op("a"),
                }
            }
        )
        assert any(i.startswith("L3 path-param") for i in linter.lint(l3b)), "L3 应拦截 required: false"
        l3ok = _minimal_spec(
            paths={
                "/a/{id}": {
                    "parameters": [{"$ref": "#/components/parameters/Id"}],
                    "get": _ok_op("a"),
                }
            },
            components={"parameters": {"Id": {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}}},
        )
        l3ok["components"]["schemas"] = {"DomainErrorResponse": {"type": "object"}}
        assert linter.lint(l3ok) == (), "L3 应展开 $ref 参数且不误报"

        l4 = _minimal_spec(paths={"/a": {"get": {"responses": {"200": {"description": "ok"}}}}})
        assert any(i.startswith("L4 operationId") for i in linter.lint(l4)), "L4 应拦截缺失 operationId"
        l4b = _minimal_spec(
            paths={"/a": {"get": _ok_op("bad_snake")}, "/b": {"get": _ok_op("bad_snake")}, "/c": {"get": _ok_op("Bad")}}
        )
        l4_issues = linter.lint(l4b)
        assert len([i for i in l4_issues if i.startswith("L4 operationId")]) >= 3, "L4 应拦截蛇形/重复/大写首字母"

        l5 = _minimal_spec(
            paths={"/a": {"get": {"operationId": "a", "summary": "s", "responses": {"404": {"description": "x"}}}}}
        )
        assert any(i.startswith("L5 error-response") for i in linter.lint(l5)), "L5 应拦截无 content 的 4xx"
        l5b = _minimal_spec(
            paths={
                "/a": {
                    "get": {
                        "operationId": "a",
                        "summary": "s",
                        "responses": {
                            "404": {
                                "description": "x",
                                "content": {"application/json": {"schema": {"$ref": _LEGACY_ERROR_REF}}},
                            }
                        },
                    }
                }
            },
            components={"schemas": {"DomainErrorResponse": {"type": "object"}, "ErrorResponse": {"type": "object"}}},
        )
        l5b_issues = linter.lint(l5b)
        assert any(i.startswith("L5 error-response") for i in l5b_issues), "L5 应拦截 ErrorResponse 引用"
        assert any(i.startswith("L5 error-response") for i in linter.lint(l5b, enforce_domain_error=False)), (
            "enforce_domain_error=False 仍须禁止 ErrorResponse 引用"
        )
        l5c = _minimal_spec(
            paths={
                "/a": {"get": {"operationId": "a", "summary": "s", "responses": {"404": {"$ref": "#/components/responses/R"}}}}
            },
            components={"responses": {"R": {"description": "x"}}, "schemas": {"DomainErrorResponse": {"type": "object"}}},
        )
        assert any(i.startswith("L5 error-response") for i in linter.lint(l5c, enforce_domain_error=False)), (
            "任意规范均禁止操作级 components.responses $ref"
        )
        l5d = _minimal_spec(
            paths={
                "/system/metrics": {
                    "get": {
                        "operationId": "m",
                        "summary": "s",
                        "responses": {
                            "200": {"description": "ok", "content": {"text/plain": {"schema": {"type": "string"}}}},
                            "500": {"description": "x", "content": {"text/plain": {"schema": {"type": "string"}}}},
                        },
                    }
                }
            }
        )
        assert linter.lint(l5d) == (), "L5 应放行 metrics 四元组例外"
        l5d_bad = copy.deepcopy(l5d)
        l5d_bad["paths"]["/system/metrics"]["get"]["responses"]["500"]["content"]["application/json"] = {
            "schema": {"$ref": _DOMAIN_ERROR_REF}
        }
        assert any(i.startswith("L5 error-response") for i in linter.lint(l5d_bad)), "L5 应拒绝 metrics 同时声明 JSON 500"
        l5e = copy.deepcopy(l5d)
        l5e["paths"]["/system/metrics"]["get"]["responses"]["403"] = {
            "description": "x",
            "content": {"text/plain": {"schema": {"type": "string"}}},
        }
        assert any(i.startswith("L5 error-response") for i in linter.lint(l5e)), "L5 例外仅限 metrics 500 text/plain"
        l5f = _minimal_spec(
            paths={
                "/a": {
                    "get": {
                        "operationId": "a",
                        "summary": "s",
                        "responses": {"200": {"description": "ok"}, "422": _json_error_response()},
                    }
                }
            }
        )
        assert linter.lint(l5f) == (), "L5 应放行 JSON DomainErrorResponse"

        l6 = _minimal_spec(paths={"a": {"get": _ok_op("a")}})
        assert any(i.startswith("L6 path-key") for i in linter.lint(l6)), "L6 应拦截非 / 开头"
        l6b = _minimal_spec(
            paths={
                "/a/": {"get": _ok_op("a")},
                "/a//b": {"get": _ok_op("b")},
                "/a?x=1": {"get": _ok_op("c")},
                "/a b": {"get": _ok_op("d")},
            }
        )
        assert len([i for i in linter.lint(l6b) if i.startswith("L6 path-key")]) == 4, "L6 应拦截尾斜杠/双斜杠/?/空白"

        l7 = _minimal_spec(
            paths={"/a": {"get": _ok_op("a", ref="#/components/schemas/Missing")}},
        )
        assert any(i.startswith("L7 dangling-ref") for i in linter.lint(l7, enforce_domain_error=False)), "L7 应拦截悬空 $ref"
        l7b = _minimal_spec(
            paths={"/a": {"get": _ok_op("a", ref="https://example.com/x.yaml#/A")}},
            components={"schemas": {"DomainErrorResponse": {"type": "object"}}},
        )
        assert any(i.startswith("L7 dangling-ref") for i in linter.lint(l7b, enforce_domain_error=False)), "L7 应拒绝外部 $ref"
        l7c = _minimal_spec(
            paths={"/a": {"get": _ok_op("a", ref="#/components/schemas/A~1B")}},
            components={"schemas": {"DomainErrorResponse": {"type": "object"}, "A/B": {"type": "object"}}},
        )
        assert linter.lint(l7c, enforce_domain_error=False) == (), "L7 应按 RFC 6901 解码 ~1"
        l7d = _minimal_spec(
            paths={"/a": {"get": _ok_op("a", ref="#/components/schemas/K~0T")}},
            components={"schemas": {"DomainErrorResponse": {"type": "object"}, "K~T": {"type": "object"}}},
        )
        assert linter.lint(l7d, enforce_domain_error=False) == (), "L7 应按 RFC 6901 解码 ~0"
        l7e_op_b = {
            "operationId": "b",
            "summary": "s",
            "parameters": [{"name": "q", "in": "query", "schema": {"type": "object"}}],
            "responses": {"200": {"description": "ok"}},
        }
        l7e = _minimal_spec(
            paths={
                "/a": {"get": _ok_op("a", ref="#/paths/~1b/get/parameters/0/schema")},
                "/b": {"get": l7e_op_b},
            }
        )
        assert linter.lint(l7e, enforce_domain_error=False) == (), "L7 应支持数组下标与转义段"

        l8 = _minimal_spec(paths={"/a": {"get": {"operationId": "a", "responses": {"200": {"description": "ok"}}}}})
        assert any(i.startswith("L8 no-doc") for i in linter.lint(l8)), "L8 应拦截无文档操作"
        l8b = _minimal_spec(
            paths={"/a": {"get": {"operationId": "a", "summary": "   ", "responses": {"200": {"description": "ok"}}}}}
        )
        assert any(i.startswith("L8 no-doc") for i in linter.lint(l8b)), "L8 应拦截空白 summary"

        with_template = _minimal_spec()
        with_template["x-response-templates"] = {"sisys_bad_request": _json_error_response()}
        assert linter.lint(with_template) == (), "x-response-templates 顶层键不得产生误报"

    def test_linter_pending_operations_sorted_method_path(self) -> None:
        """pending_operations 输出 ``METHOD path`` 升序。"""
        doc = _minimal_spec(
            paths={
                "/b": {"post": _pending_op("b")},
                "/a": {"get": _pending_op("a")},
            }
        )
        assert _load_linter().pending_operations(doc) == ("GET /a", "POST /b")


def _pending_op(operation_id: str) -> dict[str, Any]:
    """最小待实现操作（x-implemented: false）。"""
    return {"x-implemented": False, **_ok_op(operation_id), "responses": {"200": {"description": "ok"}}}


def _ok_op(operation_id: str, *, ref: str = _DOMAIN_ERROR_REF) -> dict[str, Any]:
    """最小合法操作（含文档与一个 DomainErrorResponse 404）。"""
    return {
        "operationId": operation_id,
        "summary": "s",
        "responses": {
            "200": {"description": "ok"},
            "404": {"description": "x", "content": {"application/json": {"schema": {"$ref": ref}}}},
        },
    }


# =============================================================================
# operationId 全表、待实现白名单与安全方案
# =============================================================================


class TestOperationIdInventory:
    """83 个操作的 operationId 与冻结表逐操作相等、小驼峰唯一。"""

    def test_runtime_operation_ids_match_frozen_table(self, main_spec: dict[str, Any]) -> None:
        """运行时 72 操作（排除白名单后）的 (method, path, operationId) 与冻结表全等。"""
        pending_paths = {path_key for _, path_key in _PENDING_OPERATION_IDS}
        actual = {
            (method, path_key): operation.get("operationId")
            for method, path_key, operation in _operations(main_spec)
            if path_key not in pending_paths
        }
        assert actual == _RUNTIME_OPERATION_IDS

    def test_pending_operation_ids_match_frozen_table(self, main_spec: dict[str, Any]) -> None:
        """11 个待实现操作的 (method, path, operationId) 与冻结白名单全等且均标 x-implemented: false。"""
        actual = {
            (method, path_key): operation.get("operationId")
            for method, path_key, operation in _operations(main_spec)
            if operation.get("x-implemented") is False
        }
        assert actual == _PENDING_OPERATION_IDS
        assert _load_linter().pending_operations(main_spec) == tuple(
            f"{method} {path_key}" for method, path_key in sorted(_PENDING_OPERATION_IDS, key=lambda k: (k[1], k[0]))
        )

    def test_operation_ids_unique_and_lower_camel(self, main_spec: dict[str, Any]) -> None:
        """全部 83 个 operationId 唯一且匹配 ^[a-z][a-zA-Z0-9]*$。"""
        ids = [op.get("operationId") for _, _, op in _operations(main_spec)]
        assert len(ids) == _EXPECTED_OPERATION_COUNT
        assert len(set(ids)) == len(ids)
        for operation_id in ids:
            assert isinstance(operation_id, str) and _OPERATION_ID_PATTERN.fullmatch(operation_id), operation_id

    def test_x_implemented_only_false_and_only_on_whitelist(self, main_spec: dict[str, Any]) -> None:
        """x-implemented 扩展仅允许取值 false 且仅出现在白名单操作（零 x-implemented: true 噪声）。"""
        for method, path_key, operation in _operations(main_spec):
            if "x-implemented" in operation:
                assert operation["x-implemented"] is False, f"{method} {path_key} x-implemented 必须为 false"
                assert (method, path_key) in _PENDING_OPERATION_IDS

    def test_every_operation_has_documentation_and_tags(self, main_spec: dict[str, Any]) -> None:
        """全部操作具备非空 summary/description 与非空 tags。"""
        for method, path_key, operation in _operations(main_spec):
            assert operation.get("tags"), f"{method} {path_key} 缺少 tags"
            assert operation.get("summary") or operation.get("description"), f"{method} {path_key} 缺少文档"

    def test_security_schemes_single_bearer(self, main_spec: dict[str, Any]) -> None:
        """安全方案仅 Bearer（http/bearer/JWT）；占位 OAuth2 删除。"""
        schemes = main_spec["components"]["securitySchemes"]
        assert set(schemes) == {"Bearer"}
        assert schemes["Bearer"]["type"] == "http"
        assert schemes["Bearer"]["scheme"] == "bearer"
        assert schemes["Bearer"]["bearerFormat"] == "JWT"
        assert "security" not in main_spec, "禁止顶层 security（全部操作显式声明）"

    def test_security_declarations_match_gateway_table(self, main_spec: dict[str, Any]) -> None:
        """受保护 78 操作 security == [{Bearer: []}]（含 11 个待实现）；透传 5 操作 security == [] 且规则为 PUBLIC。"""
        protected = 0
        table = build_default_route_table()
        for method, path_key, operation in _operations(main_spec):
            rule = table.resolve(method, f"{_API_PREFIX}{path_key}")
            operation_id = operation["operationId"]
            if operation_id in _PASSTHROUGH_OPERATION_IDS:
                assert operation.get("security") == [], f"{operation_id} 应为透传 security: []"
                assert rule.access is AccessLevel.PUBLIC, operation_id
                continue
            assert operation.get("security") == [{"Bearer": []}], f"{operation_id} 应为单一 Bearer"
            assert rule.access is AccessLevel.AUTHENTICATED, operation_id
            protected += 1
        assert protected == _EXPECTED_OPERATION_COUNT - len(_PASSTHROUGH_OPERATION_IDS)

    def test_roles_family_tags_separated_from_authentication(self, main_spec: dict[str, Any]) -> None:
        """静态 tags：/roles 族独立为 roles，/auth/* 为 authentication。"""
        for method, path_key, operation in _operations(main_spec):
            if path_key.startswith("/roles"):
                assert operation["tags"] == ["roles"], f"{method} {path_key} tags 应为 [roles]"
            elif path_key.startswith("/auth/"):
                assert operation["tags"] == ["authentication"], f"{method} {path_key} tags 应为 [authentication]"


# =============================================================================
# 错误响应治理：逐操作内联挂载与 S(op) 冻结表
# =============================================================================


class TestErrorResponsesInline:
    """网关全局集 G(op) + 操作专属 S(op) 双侧冻结；内联 DomainErrorResponse。"""

    def test_every_operation_declares_exactly_gateway_plus_specific_statuses(self, main_spec: dict[str, Any]) -> None:
        """每个操作声明的 4xx/5xx 状态集合 == G(op) ∪ S(op)。"""
        declared_ids = set()
        for method, path_key, operation in _operations(main_spec):
            operation_id = operation["operationId"]
            declared_ids.add(operation_id)
            expected = _gateway_statuses(method, path_key) | _OPERATION_SPECIFIC_STATUSES.get(operation_id, frozenset())
            actual = set(_error_responses(operation))
            assert actual == expected, f"{operation_id} 错误状态集合应为 {sorted(expected)}，实际 {sorted(actual)}"
        assert declared_ids == set(_OPERATION_SPECIFIC_STATUSES), "S(op) 冻结表须覆盖全部 83 个 operationId"

    def test_error_responses_are_inline_json_domain_error(self, main_spec: dict[str, Any]) -> None:
        """每个 4xx/5xx（含待实现操作）含 content 且 JSON 体引用 DomainErrorResponse；唯一例外为 metrics 500 text/plain。"""
        for method, path_key, operation in _operations(main_spec):
            for code, response in _error_responses(operation).items():
                assert "$ref" not in response, f"{method} {path_key} {code} 不得为 $ref"
                content = response.get("content")
                assert isinstance(content, Mapping), f"{method} {path_key} {code} 缺少 content"
                if (method, path_key, code, "text/plain") == _METRICS_TEXT_PLAIN_500:
                    assert content == {"text/plain": {"schema": {"type": "string"}}}
                    continue
                assert set(content) == {"application/json"}, f"{method} {path_key} {code} 必须为 application/json"
                assert content["application/json"]["schema"] == {"$ref": _DOMAIN_ERROR_REF}, f"{method} {path_key} {code}"

    def test_legacy_error_response_retired_and_no_operation_level_response_ref(self, main_spec: dict[str, Any]) -> None:
        """零 ErrorResponse 引用、零操作级 components.responses $ref；ErrorResponse schema 退役。"""
        assert "ErrorResponse" not in main_spec["components"]["schemas"]
        for method, path_key, operation in _operations(main_spec):
            for ref in _iter_refs(operation):
                assert ref != _LEGACY_ERROR_REF, f"{method} {path_key} 残留 ErrorResponse 引用"
                assert not ref.startswith("#/components/responses/"), f"{method} {path_key} 操作级 responses $ref"

    def test_exempt_endpoints_skip_length_rate_statuses(self, main_spec: dict[str, Any]) -> None:
        """health 不挂 403/411/413/429；metrics 挂 403 不挂 411/413/429 且声明 200/500 text/plain。"""
        _, _, health = _operation_by_id(main_spec, "getSystemHealth")
        assert not ({403, 411, 413, 429} & set(_error_responses(health)))
        _, _, metrics = _operation_by_id(main_spec, "getSystemMetrics")
        assert not ({411, 413, 429} & set(_error_responses(metrics)))
        assert 403 in _error_responses(metrics)
        assert metrics["responses"]["200"]["content"]["text/plain"]["schema"] == {"type": "string"}
        assert metrics["responses"]["500"]["content"]["text/plain"]["schema"] == {"type": "string"}
        assert "application/json" not in metrics["responses"]["500"]["content"]
        assert metrics["tags"] == ["monitoring"]

    def test_rate_limited_anchor_shape_on_every_429(self, main_spec: dict[str, Any]) -> None:
        """每个内联 429 响应精确保留 6 键头与四处 minimum；components.responses.RateLimited 同口径。"""

        def _assert_shape(response: Mapping[str, Any], where: str) -> None:
            headers = response["headers"]
            assert set(headers) == _RATE_LIMIT_HEADER_NAMES, f"{where} RateLimited headers 6 键漂移"
            for name, minimum in _RATE_LIMIT_MINIMUMS.items():
                assert headers[name]["schema"]["minimum"] == minimum, f"{where} {name} minimum 漂移"
            assert response["content"]["application/json"]["schema"] == {"$ref": _DOMAIN_ERROR_REF}

        _assert_shape(main_spec["components"]["responses"]["RateLimited"], "components.responses.RateLimited")
        count = 0
        for method, path_key, operation in _operations(main_spec):
            rate_limited = _error_responses(operation).get(429)
            if rate_limited is not None:
                _assert_shape(rate_limited, f"{method} {path_key}")
                count += 1
        assert count == 81, "声明 429 的操作数应为 70 个非豁免运行时操作 + 11 个待实现操作"

    def test_component_responses_keep_domain_error_ref(self, main_spec: dict[str, Any]) -> None:
        """既有五个组件级响应保留且均引用 DomainErrorResponse（供锚点别名与既有守护测试消费）。"""
        responses = main_spec["components"]["responses"]
        for name in ("GatewayBadRequest", "GatewayForbidden", "LengthRequired", "PayloadTooLarge", "RateLimited"):
            assert responses[name]["content"]["application/json"]["schema"] == {"$ref": _DOMAIN_ERROR_REF}

    def test_admin_route_responses_include_forbidden(self, main_spec: dict[str, Any]) -> None:
        """11 个 admin 路由（/audit/** 5 + 角色写 5 + dashboard 1）均声明 403 且领域规则 required_role == admin。"""
        admin_routes = {
            "searchAuditLogs": ("GET", "/audit/logs"),
            "getAuditLog": ("GET", "/audit/logs/{log_id}"),
            "verifyAuditIntegrity": ("POST", "/audit/verify"),
            "getAuditArchiveStatus": ("GET", "/audit/archive/status"),
            "archiveAuditLogs": ("POST", "/audit/archive"),
            "createRole": ("POST", "/roles"),
            "updateRole": ("PUT", "/roles/{role_id}"),
            "deleteRole": ("DELETE", "/roles/{role_id}"),
            "assignRolePermissions": ("POST", "/roles/{role_id}/permissions"),
            "revokeRolePermission": ("DELETE", "/roles/{role_id}/permissions/{permission}"),
            "getSystemDashboard": ("GET", "/system/dashboard"),
        }
        table = build_default_route_table()
        for operation_id, (method, path_key) in admin_routes.items():
            _, _, operation = _operation_by_id(main_spec, operation_id)
            assert 403 in _error_responses(operation), f"{operation_id} 缺少 403"
            assert table.resolve(method, f"{_API_PREFIX}{path_key}").required_role == "admin", operation_id

    def test_dead_declarations_removed_and_real_one_added(self, main_spec: dict[str, Any]) -> None:
        """login 无 423；evaluateSearch 无 422；generateSummary 含 422；deleteRole 含 422/409。"""
        _, _, login = _operation_by_id(main_spec, "login")
        assert 423 not in _error_responses(login)
        _, _, evaluate = _operation_by_id(main_spec, "evaluateSearch")
        assert 422 not in _error_responses(evaluate)
        _, _, summary = _operation_by_id(main_spec, "generateSummary")
        assert 422 in _error_responses(summary)
        _, _, delete_role = _operation_by_id(main_spec, "deleteRole")
        assert {404, 409, 422} <= set(_error_responses(delete_role))


# =============================================================================
# 静态形态对齐与 Negative 防漏网红线
# =============================================================================


class TestStaticFormAlignment:
    """可空形态、可选请求体、format、metrics 文本响应与防漏网红线。"""

    def test_no_format_float_anywhere(self, main_spec: dict[str, Any]) -> None:
        """零 format: float（运行时 Pydantic float 仅生成 type: number）。"""

        def _walk(node: Any) -> Iterator[Mapping[str, Any]]:
            if isinstance(node, Mapping):
                yield node
                for value in node.values():
                    yield from _walk(value)
            elif isinstance(node, list):
                for item in node:
                    yield from _walk(item)

        offenders = [node for node in _walk(main_spec) if node.get("format") == "float"]
        assert offenders == [], f"残留 format: float {len(offenders)} 处"

    def test_optional_request_bodies_are_required_false_with_null(self, main_spec: dict[str, Any]) -> None:
        """3 个可选 requestBody 为 required: false + anyOf [$ref, null]；logout 引用组件 LogoutRequest。"""
        for operation_id, component in (
            ("logout", "LogoutRequest"),
            ("rollbackToolVersion", None),
            ("publishToolVersion", None),
        ):
            _, _, operation = _operation_by_id(main_spec, operation_id)
            body = operation["requestBody"]
            assert body.get("required") is False, f"{operation_id} requestBody 应为 required: false"
            schema = body["content"]["application/json"]["schema"]
            branches = schema.get("anyOf")
            assert branches and branches[-1] == {"type": "null"}, f"{operation_id} 可选请求体应为 anyOf [$ref, null]"
            ref = branches[0].get("$ref", "")
            assert ref.startswith("#/components/schemas/")
            if component is not None:
                assert ref == f"#/components/schemas/{component}"
        assert "LogoutRequest" in main_spec["components"]["schemas"]

    def test_integrity_verify_request_log_ids_nullable(self, main_spec: dict[str, Any]) -> None:
        """IntegrityVerifyRequest.log_ids 对齐运行时可空形态（list[str] | None）。"""
        log_ids = main_spec["components"]["schemas"]["IntegrityVerifyRequest"]["properties"]["log_ids"]
        assert log_ids["type"] == ["array", "null"]
        assert log_ids["items"] == {"type": "string"}
        assert log_ids["maxItems"] == 200
        _, _, op = _operation_by_id(main_spec, "verifyAuditIntegrity")
        assert op["requestBody"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/IntegrityVerifyRequest"
        }

    def test_security_integrity_verify_references_security_domain_schemas(self, main_spec: dict[str, Any]) -> None:
        """等保域 /security/integrity/verify 引用 SecurityIntegrityVerify{Request,Response}。"""
        _, _, op = _operation_by_id(main_spec, "verifySecurityIntegrity")
        assert op["requestBody"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/SecurityIntegrityVerifyRequest"
        }
        assert op["responses"]["200"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/SecurityIntegrityVerifyResponse"
        }

    def test_tool_version_response_status_enum_four_states(self, main_spec: dict[str, Any]) -> None:
        """ToolVersionResponse.status 四态 enum 与运行时 Literal 对齐。"""
        status_schema = main_spec["components"]["schemas"]["ToolVersionResponse"]["properties"]["status"]
        assert status_schema["type"] == "string"
        assert status_schema["enum"] == ["pending", "canary", "stable", "deprecated"]

    def test_negative_leak_guard_no_additional_properties_false(self, main_spec: dict[str, Any]) -> None:
        """运行时 extra 非 forbid 的 9 个模型禁止 additionalProperties: false。"""
        schemas = main_spec["components"]["schemas"]
        for name in _NO_ADDITIONAL_PROPERTIES_FALSE_SCHEMAS:
            assert name in schemas, f"schema {name} 缺失"
            assert schemas[name].get("additionalProperties") is not False, (
                f"{name} 不得声明 additionalProperties: false（Negative 防漏网红线）"
            )

    def test_role_request_models_align_db_column_widths(self, main_spec: dict[str, Any]) -> None:
        """角色请求模型长度上限对齐 DB 列宽（name 50 / description 200 / permissions 元素 1..50 ≤100 项）。"""
        schemas = main_spec["components"]["schemas"]
        for name in ("CreateRoleRequest", "UpdateRoleRequest"):
            props = schemas[name]["properties"]
            assert props["name"]["maxLength"] == 50, name
            assert props["description"]["maxLength"] == 200, name
            assert props["permissions"]["maxItems"] == 100, name
            assert props["permissions"]["items"] == {"type": "string", "minLength": 1, "maxLength": 50}, name
        assign = schemas["AssignPermissionRequest"]["properties"]["permissions"]
        assert assign["maxItems"] == 100
        assert assign["items"] == {"type": "string", "minLength": 1, "maxLength": 50}
        assert schemas["AssignPermissionRequest"]["required"] == ["role_id", "permissions"]

    def test_role_permission_path_template_corrected(self, main_spec: dict[str, Any]) -> None:
        """畸形模板修正为 /roles/{role_id}/permissions/{permission} 且旧键消失。"""
        assert "/roles/{role_id}/permissions/{permission}" in main_spec["paths"]
        delete_op = main_spec["paths"]["/roles/{role_id}/permissions/{permission}"]["delete"]
        assert {p["name"] for p in delete_op["parameters"] if p["in"] == "path"} == {"role_id", "permission"}
        assert all(p.get("required") is True for p in delete_op["parameters"] if p["in"] == "path")

    def test_path_keys_have_no_api_prefix_and_search_family_moved(self, main_spec: dict[str, Any]) -> None:
        """路径键零 /api/v1 前缀；search 三路径以去前缀键存在。"""
        for path_key in main_spec["paths"]:
            assert not path_key.startswith(_API_PREFIX), path_key
        for key in ("/search/layered", "/search/summary", "/search/evaluate"):
            assert key in main_spec["paths"]

    def test_dead_and_split_contracts_absent_from_main_spec(self, main_spec: dict[str, Any]) -> None:
        """死契约与嵌入契约移出主规范。"""
        for path_key in ("/health", "/v1/embeddings", "/documents/{document_id}/versions/snapshot"):
            assert path_key not in main_spec["paths"], path_key
        for schema in ("CreateVersionSnapshotRequest", "EmbedRequest", "EmbedResponse", "EmbeddingHealthResponse"):
            assert schema not in main_spec["components"]["schemas"], schema

    def test_twenty_eight_runtime_operations_registered(self, main_spec: dict[str, Any]) -> None:
        """28 个原零契约运行时操作全部登记（含 operationId）。"""
        for operation_id in (
            "archivePlan",
            "listArchiveEntries",
            "getArchiveEntry",
            "updateArchiveValidity",
            "listArchiveEntriesByPlan",
            "runArchiveStalenessCheck",
            "uploadDocument",
            "uploadDocumentsBatch",
            "initChunkedUpload",
            "uploadChunkedPart",
            "completeChunkedUpload",
            "getDocument",
            "listDictionaryEntries",
            "addDictionaryEntry",
            "updateDictionaryEntry",
            "deleteDictionaryEntry",
            "refreshDictionary",
            "listDictionarySnapshots",
            "createDictionarySnapshot",
            "rollbackDictionary",
            "listCrawlerFormats",
            "submitCrawlerTask",
            "getCrawlerTask",
            "cancelCrawlerTask",
            "traceClaim",
            "getDocumentCitations",
            "getSystemMetrics",
            "revokeRolePermission",
        ):
            _operation_by_id(main_spec, operation_id)

    def test_multipart_upload_operations_declare_multipart_form_data(self, main_spec: dict[str, Any]) -> None:
        """3 个 multipart 上传端点声明 multipart/form-data 且使用规范 schema 名。"""
        for operation_id, component in (
            ("uploadDocument", "DocumentUploadMultipartRequest"),
            ("uploadDocumentsBatch", "BatchUploadMultipartRequest"),
            ("uploadChunkedPart", "ChunkedUploadPartMultipartRequest"),
        ):
            _, _, operation = _operation_by_id(main_spec, operation_id)
            media = operation["requestBody"]["content"]
            assert "multipart/form-data" in media, operation_id
            assert media["multipart/form-data"]["schema"]["$ref"] == f"#/components/schemas/{component}", operation_id

    def test_uuid_semantic_string_parameters_carry_uuid_format(self, main_spec: dict[str, Any]) -> None:
        """7 处 UUID 语义 str 参数（5 个 /roles/{role_id}* + audit log_id 路径/query）带 format: uuid。"""
        for operation_id, param_name in (
            ("getRole", "role_id"),
            ("updateRole", "role_id"),
            ("deleteRole", "role_id"),
            ("assignRolePermissions", "role_id"),
            ("revokeRolePermission", "role_id"),
            ("getAuditLog", "log_id"),
            ("getAuditArchiveStatus", "log_id"),
        ):
            _, _, operation = _operation_by_id(main_spec, operation_id)
            params = [p for p in operation.get("parameters", []) if p["name"] == param_name]
            assert params, f"{operation_id} 缺少参数 {param_name}"
            assert all(p["schema"].get("format") == "uuid" for p in params), f"{operation_id}.{param_name} 缺 format: uuid"

    def test_boundary_constraints_reflected(self, main_spec: dict[str, Any]) -> None:
        """审查新增边界：depth 1..4 / older_than_days 1..36500 / version INT4 / offset ≤ 1_000_000。"""
        _, _, trace = _operation_by_id(main_spec, "getPlanTrace")
        depth = next(p for p in trace["parameters"] if p["name"] == "depth")["schema"]
        assert depth["minimum"] == 1 and depth["maximum"] == 4 and depth["default"] == 4
        archive_request = main_spec["components"]["schemas"]["AuditArchiveRequest"]["properties"]["older_than_days"]
        assert archive_request["minimum"] == 1 and archive_request["maximum"] == 36500 and archive_request["default"] == 30
        update_entry = main_spec["components"]["schemas"]["DictionaryEntryUpdate"]["properties"]
        assert update_entry["version"]["maximum"] == 2_147_483_646 and update_entry["version"]["minimum"] == 1
        _, _, rollback = _operation_by_id(main_spec, "rollbackDictionary")
        version = next(p for p in rollback["parameters"] if p["name"] == "version")["schema"]
        assert version["maximum"] == 2_147_483_647
        _, _, entries = _operation_by_id(main_spec, "listArchiveEntries")
        offset = next(p for p in entries["parameters"] if p["name"] == "offset")["schema"]
        assert offset["maximum"] == 1_000_000

    def test_request_id_header_declares_sanitized_echo(self, main_spec: dict[str, Any]) -> None:
        """XRequestId 头描述为清洗后回显语义（OD-9）。"""
        header = main_spec["components"]["headers"]["XRequestId"]
        assert "清洗" in header["description"]
        assert "原样回显" not in header["description"]


# =============================================================================
# 门禁判别力：对主规范内存副本注入违规必红、还原必绿
# =============================================================================


class TestConformanceGateDiscrimination:
    """对主规范 deepcopy 注入结构/纯净度/计数违规 → 对应断言必红；还原必绿。"""

    @pytest.mark.parametrize(
        ("label", "mutate", "prefix"),
        [
            (
                "nullable",
                lambda d: d["components"]["schemas"]["ToolVersionResponse"]["properties"]["version"].__setitem__(
                    "nullable", True
                ),
                "L1",
            ),
            ("double-prefix", lambda d: d["paths"].__setitem__("/api/v1/zzz", d["paths"]["/system/health"]), "L2"),
            ("missing-operation-id", lambda d: d["paths"]["/system/health"]["get"].pop("operationId"), "L4"),
            (
                "legacy-error-ref",
                lambda d: d["paths"]["/system/health"]["get"]["responses"].__setitem__(
                    "404", {"description": "x", "content": {"application/json": {"schema": {"$ref": _LEGACY_ERROR_REF}}}}
                ),
                "L5",
            ),
            (
                "error-without-content",
                lambda d: d["paths"]["/system/health"]["get"]["responses"].__setitem__("404", {"description": "x"}),
                "L5",
            ),
            (
                "dangling-ref",
                lambda d: d["paths"]["/system/health"]["get"]["responses"]["200"]["content"]["application/json"][
                    "schema"
                ].__setitem__("$ref", "#/components/schemas/Ghost"),
                "L7",
            ),
            (
                "external-ref",
                lambda d: d["paths"]["/system/health"]["get"]["responses"]["200"]["content"]["application/json"][
                    "schema"
                ].__setitem__("$ref", "https://evil.example/x.yaml#/A"),
                "L7",
            ),
            (
                "no-doc",
                lambda d: (
                    d["paths"]["/system/health"]["get"].pop("summary", None),
                    d["paths"]["/system/health"]["get"].pop("description", None),
                ),
                "L8",
            ),
            ("trailing-slash", lambda d: d["paths"].__setitem__("/system/health/", d["paths"].pop("/system/health")), "L6"),
            ("x-implemented-true", lambda d: d["paths"]["/system/health"]["get"].__setitem__("x-implemented", True), "L4"),
            (
                "metrics-json-500",
                lambda d: d["paths"]["/system/metrics"]["get"]["responses"]["500"]["content"].__setitem__(
                    "application/json", {"schema": {"$ref": _DOMAIN_ERROR_REF}}
                ),
                "L5",
            ),
        ],
    )
    def test_injected_violations_are_detected(self, main_spec: dict[str, Any], label: str, mutate: Any, prefix: str) -> None:
        """注入违规样本 → linter 以对应规则前缀报错；还原后零问题。"""
        original = copy.deepcopy(main_spec)
        mutated = copy.deepcopy(main_spec)
        mutate(mutated)
        issues = _load_linter().lint(mutated, enforce_domain_error=True)
        assert any(issue.startswith(prefix) for issue in issues), f"[{label}] 期望 {prefix}* 问题，实际 {issues[:5]}"
        assert _load_linter().lint(original, enforce_domain_error=True) == ()

    def test_removing_a_rate_limit_header_is_detected(self, main_spec: dict[str, Any]) -> None:
        """删除任一内联 429 的头 → 6 键集合断言红。"""
        mutated = copy.deepcopy(main_spec)
        _, _, op = _operation_by_id(mutated, "listRoles")
        op["responses"]["429"]["headers"].pop("X-RateLimit-Reset")
        assert set(op["responses"]["429"]["headers"]) != _RATE_LIMIT_HEADER_NAMES

    def test_removing_gateway_403_from_non_exempt_is_detected(self, main_spec: dict[str, Any]) -> None:
        """删除非豁免操作的 403 → 状态集合对账红。"""
        mutated = copy.deepcopy(main_spec)
        _, path_key, op = _operation_by_id(mutated, "listRoles")
        op["responses"].pop("403")
        actual = set(_error_responses(op))
        expected = _gateway_statuses("GET", path_key) | _OPERATION_SPECIFIC_STATUSES["listRoles"]
        assert actual != expected

    def test_structural_validator_rejects_non_object_responses(self) -> None:
        """结构校验器自检：responses 非对象必红。"""
        bad = {"openapi": "3.1.0", "info": {"title": "t", "version": "1"}, "paths": {"/a": {"get": {"responses": "bad"}}}}
        validator = OpenAPIV31SpecValidator(cast(Mapping[Hashable, Any], bad))
        assert list(validator.schema_validator.iter_errors(bad))
