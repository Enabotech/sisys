"""接口层运行时 OpenAPI 集中生成器（R4 — Story 7-6）。

``build_openapi_schema(app)`` 以 ``fastapi.openapi.utils.get_openapi`` 取基础文档后集中后处理，并由
``src/entrypoints/api_app.py::create_app`` 挂接为 ``app.openapi``：

- 元信息真实化：``API_TITLE`` / ``API_VERSION`` / ``servers`` / ``openapi 3.1.0``；
- 单一 ``Bearer`` 安全方案（``http`` / ``bearer`` / ``JWT``），透传 5 操作强制 ``security: []``（修正
  ``POST /auth/logout`` 因 ``Depends(oauth2_scheme)`` 产生的误标），受保护操作 ``[{Bearer: []}]``；
- 以领域单一真源 ``build_default_route_table()`` 驱动逐操作网关错误响应（全部 400；受保护加 401；非豁免加
  403/411/413/429；``metrics`` 挂 403 不挂 411/413/429），豁免端点不挂 411/413/429；
- 精准剥离 FastAPI 自动生成的引用 ``HTTPValidationError`` 的 422 与 ``HTTPValidationError`` / ``ValidationError``
  schema（显式声明的业务 ``422 DomainErrorResponse`` 完整保留）；
- 注入 ``DomainErrorResponse`` / ``DomainErrorDetail``（``$defs`` 提升至 ``components.schemas`` 平级，零 ``$defs`` 残留）；
- 碰撞类名（``src__interfaces__api__audit__ArchiveRequest`` 等）与 multipart ``Body_*`` 自动名统一映射为规范名并同步 ``$ref``；
- ``separate_input_output_schemas=False`` 规避 ``-Input`` / ``-Output`` 双名 schema。

``interfaces`` 层零 ``composition_root`` / ``infrastructure`` / ``entrypoints`` 导入（含 ``TYPE_CHECKING``）。

Author: SISYS Team
"""

from __future__ import annotations

from typing import Any

from fastapi.openapi.utils import get_openapi
from fastapi.security.base import SecurityBase

from src.domain.services.gateway_route_policy import AccessLevel, GatewayRouteTable, build_default_route_table
from src.interfaces.api.shared_models import DomainErrorDetail, DomainErrorResponse

API_TITLE = "sisys API"
API_VERSION = "0.1.0"
OPENAPI_VERSION = "3.1.0"
SERVERS: tuple[dict[str, str], ...] = ({"url": "http://localhost:8000", "description": "Local development server"},)
API_PREFIX = "/api/v1"
_BEARER_SCHEME: dict[str, str] = {
    "type": "http",
    "scheme": "bearer",
    "bearerFormat": "JWT",
    "description": "统一认证：`Authorization: Bearer <JWT>`（`EXCEPTION_205` 未认证 / `EXCEPTION_204` 角色路由拒绝）",
}
_PASSTHROUGH_OPERATION_IDS: frozenset[str] = frozenset(
    {"login", "refreshToken", "logout", "getSystemHealth", "getSystemMetrics"}
)
_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_GATEWAY_RESPONSE_DESCRIPTIONS: dict[int, str] = {
    400: "请求参数或请求体校验失败（`EXCEPTION_201` / `EXCEPTION_242`）或网关请求行/路径不规范（`EXCEPTION_502`）",
    401: "未认证、令牌无效/过期或已吊销（`EXCEPTION_205`），响应头携带 `WWW-Authenticate: Bearer`",
    403: "网关注入检测拦截（`EXCEPTION_503`）或角色路由拒绝 / 指标来源网络限制（`EXCEPTION_204`）",
    411: "请求体缺少 `Content-Length` 且未声明 `Transfer-Encoding`（`EXCEPTION_505`）",
    413: "请求体超出分层上限（`EXCEPTION_504`）",
    429: "超出令牌桶配额（`EXCEPTION_501`，`context` 含 tier / limit / retry_after / reset_at）",
}
_DOMAIN_ERROR_REF = "#/components/schemas/DomainErrorResponse"
_AUTO_VALIDATION_ERROR_REFS = ("#/components/schemas/HTTPValidationError", "#/components/schemas/ValidationError")
_DROPPED_SCHEMA_NAMES = frozenset({"HTTPValidationError", "ValidationError", "ErrorResponse"})
_SCHEMA_RENAMES: dict[str, str] = {
    "src__interfaces__api__audit__ArchiveRequest": "AuditArchiveRequest",
    "src__interfaces__api__audit__ArchiveResponse": "AuditArchiveResponse",
    "src__interfaces__api__strategic_archive__ArchiveRequest": "StrategicArchiveRequest",
    "src__interfaces__api__strategic_archive__ArchiveResponse": "StrategicArchiveResponse",
    "Body_upload_document_api_v1_documents_post": "DocumentUploadMultipartRequest",
    "Body_upload_batch_api_v1_documents_batch_post": "BatchUploadMultipartRequest",
    "Body_chunked_upload_part_api_v1_documents_chunked__upload_id__parts__part_number__put": (
        "ChunkedUploadPartMultipartRequest"
    ),
    "Body_uploadDocument": "DocumentUploadMultipartRequest",
    "Body_uploadDocumentsBatch": "BatchUploadMultipartRequest",
    "Body_uploadChunkedPart": "ChunkedUploadPartMultipartRequest",
}


def build_openapi_schema(app: Any) -> dict[str, Any]:
    """构造运行时 OpenAPI 文档（集中后处理；不修改应用路由对象）。

    Args:
        app: ``FastAPI`` 应用实例

    Returns:
        真实化后的 OpenAPI 3.1 文档
    """
    doc = get_openapi(
        title=API_TITLE,
        version=API_VERSION,
        openapi_version=OPENAPI_VERSION,
        description=getattr(app, "description", None) or None,
        routes=app.routes,
        servers=list(SERVERS),
        separate_input_output_schemas=False,
    )
    doc["servers"] = [dict(server) for server in SERVERS]
    components = doc.setdefault("components", {})
    components["securitySchemes"] = {"Bearer": dict(_BEARER_SCHEME)}
    security_names = _security_scheme_names(app)
    table = build_default_route_table()
    for path, path_item in (doc.get("paths") or {}).items():
        if not isinstance(path_item, dict):
            continue
        for method in _HTTP_METHODS:
            operation = path_item.get(method)
            if isinstance(operation, dict):
                _process_operation(operation, path, method, table, security_names)
    schemas = components.get("schemas") or {}
    _drop_automatic_schemas(schemas)
    _rename_schemas(doc, schemas)
    _inject_domain_error_schemas(schemas)
    components["schemas"] = schemas
    return doc


def _security_scheme_names(app: Any) -> set[str]:
    """收集应用使用的全部自动安全方案名（``OAuth2PasswordBearer`` 等 ``SecurityBase`` 实例）。"""
    names: set[str] = {"OAuth2PasswordBearer"}
    for route in getattr(app, "routes", []) or []:
        dependant = getattr(route, "dependant", None)
        for security_requirement in getattr(dependant, "security_requirements", None) or []:
            scheme = getattr(security_requirement, "security_scheme", None)
            if isinstance(scheme, SecurityBase):
                names.add(scheme.scheme_name)
    return names


def _process_operation(
    operation: dict[str, Any], path: str, method: str, table: GatewayRouteTable, security_names: set[str]
) -> None:
    """按网关规则处理单个操作：安全声明、自动 422 剥离、网关错误响应注入。"""
    operation_id = operation.get("operationId")
    operation["security"] = [req for req in operation.get("security") or [] if not any(name in req for name in security_names)]
    if not path.startswith(API_PREFIX + "/") and path != API_PREFIX:
        if not operation["security"]:
            operation.pop("security")
        return
    if operation_id in _PASSTHROUGH_OPERATION_IDS:
        operation["security"] = []
        rule = table.resolve(method.upper(), path)
    else:
        rule = table.resolve(method.upper(), path)
        operation["security"] = [{"Bearer": []}] if rule.access is AccessLevel.AUTHENTICATED else []
    _strip_automatic_422(operation)
    responses = operation.setdefault("responses", {})
    for code in _gateway_codes(rule):
        responses.setdefault(str(code), _domain_error_response(code))


def _gateway_codes(rule: Any) -> tuple[int, ...]:
    """按 ``RouteRule`` 推导该操作须声明的网关错误状态码。"""
    codes = [400]
    if rule.access is AccessLevel.AUTHENTICATED:
        codes.append(401)
    if not rule.exempt:
        codes.extend((403, 411, 413, 429))
    elif rule.restrict_source_network:
        codes.append(403)
    return tuple(codes)


def _domain_error_response(code: int) -> dict[str, Any]:
    """网关错误响应（内联对象 + ``DomainErrorResponse`` 引用）。"""
    return {
        "description": _GATEWAY_RESPONSE_DESCRIPTIONS[code],
        "content": {"application/json": {"schema": {"$ref": _DOMAIN_ERROR_REF}}},
    }


def _strip_automatic_422(operation: dict[str, Any]) -> None:
    """仅删除引用 ``HTTPValidationError`` 的自动 422；显式业务 422 保留。"""
    responses = operation.setdefault("responses", {})
    auto_422 = responses.get("422")
    if isinstance(auto_422, dict) and any(_ref in str(auto_422) for _ref in _AUTO_VALIDATION_ERROR_REFS):
        del responses["422"]


def _drop_automatic_schemas(schemas: dict[str, Any]) -> None:
    """删除 ``HTTPValidationError`` / ``ValidationError`` / ``ErrorResponse`` 组件 schema。"""
    for name in _DROPPED_SCHEMA_NAMES:
        schemas.pop(name, None)


def _rename_schemas(doc: dict[str, Any], schemas: dict[str, Any]) -> None:
    """碰撞类名与 ``Body_*`` 自动名统一重命名并同步全部 ``$ref``。"""
    renames = {old: new for old, new in _SCHEMA_RENAMES.items() if old in schemas}
    if not renames:
        return
    for old, new in renames.items():
        schemas[new] = schemas.pop(old)
    _rewrite_refs(doc, {f"#/components/schemas/{old}": f"#/components/schemas/{new}" for old, new in renames.items()})


def _rewrite_refs(node: Any, mapping: dict[str, str]) -> None:
    """就地重写全部 ``$ref``（含 ``$defs`` 与嵌套结构）。"""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref in mapping:
            node["$ref"] = mapping[ref]
        for value in node.values():
            _rewrite_refs(value, mapping)
    elif isinstance(node, list):
        for item in node:
            _rewrite_refs(item, mapping)


def _inject_domain_error_schemas(schemas: dict[str, Any]) -> None:
    """注入 ``DomainErrorResponse`` / ``DomainErrorDetail``（``$defs`` 提升至 ``components.schemas`` 平级）。

    自引用模型的根 schema 会退化为纯 ``$ref``（完整定义位于 ``$defs``），故仅在根非 ``$ref`` 时写入。
    """
    for model in (DomainErrorResponse, DomainErrorDetail):
        generated = model.model_json_schema(ref_template="#/components/schemas/{model}")
        for name, definition in (generated.pop("$defs", None) or {}).items():
            schemas[name] = _strip_titles(definition)
        if "$ref" not in generated:
            schemas[model.__name__] = _strip_titles(generated)


def _strip_titles(schema: Any) -> Any:
    """递归剔除 Pydantic 自动生成的 ``title``（静态契约不比对 ``title``，剔除以保持文档整洁）。"""
    if isinstance(schema, dict):
        return {key: _strip_titles(value) for key, value in schema.items() if key != "title"}
    if isinstance(schema, list):
        return [_strip_titles(item) for item in schema]
    return schema


__all__ = ["API_TITLE", "API_VERSION", "OPENAPI_VERSION", "SERVERS", "build_openapi_schema"]
