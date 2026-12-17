"""Story 7-2 — REST API 契约测试（openapi.yaml 消费型 + 既有端点行为型）。

Subtask 0.3 载体（R3-2 拆分定谳）：Task 0 仅 yaml 消费型 + 既有端点行为型
（auth login——既有 router 模块 import 安全）；新端点行为型断言随 Task 1-5
各族路由模块落地后逐族补入（防止收集期 ImportError 连坐 yaml 断言）。

契约面（AC-6 冻结）：
- 14 path 补入 yaml（13 域 path + /system/health；/documents/{document_id}/versions
  既有 path 参数形态修正为 X-Tenant-ID header——R1 勘正口径的实测落地）
- 单漂移修正：/documents GET 死契约删除（R1 实测零消费方）
- 成功码钦定：新增端点成功响应全部 200（R6-8）
- 设计豁免端点（login/health）显式 security: []（R6 措辞；metrics 无 yaml 契约
  不适用——R8-4 限定）
- 错误响应按实测行为锚定：请求校验失败 400（RequestValidationError→
  EXCEPTION_201→400，exception_handlers.py 实测映射——AC-4「断言先实测锚定」
  原则应用，Story 文本 422 与实现不符以实测为准）

Run with:
    poetry run pytest tests/contracts/test_api_contract_rest_api.py -v
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename

from src.domain.ports.auth_service import AuthTokens
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import create_auth_router
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

# 14 path 契约清单（13 新增域 path + /system/health；
# /documents/{document_id}/versions 为既有 path 参数形态修正，不在新增清单）
_NEW_PATHS: tuple[str, ...] = (
    "/documents/{document_id}/parse",
    "/plans/{plan_id}/trace",
    "/tools/{slug}/execute",
    "/tools/{slug}/schema",
    "/agents/{agent_id}/run",
    "/plans/generate",
    "/plans/{plan_id}",
    "/plans/{plan_id}/export",
    "/checkpoints",
    "/checkpoints/{plan_id}/{checkpoint_no}",
    "/checkpoints/recover",
    "/archive/query",
    "/system/health",
)

# 受保护 path（新增 + versions 修正）——security: OAuth2: [] 必填
_PROTECTED_PATHS: tuple[tuple[str, str], ...] = (
    ("/documents/{document_id}/parse", "post"),
    ("/documents/{document_id}/versions", "get"),
    ("/plans/{plan_id}/trace", "get"),
    ("/tools/{slug}/execute", "post"),
    ("/tools/{slug}/schema", "get"),
    ("/agents/{agent_id}/run", "post"),
    ("/plans/generate", "post"),
    ("/plans/{plan_id}", "get"),
    ("/plans/{plan_id}/export", "post"),
    ("/checkpoints", "get"),
    ("/checkpoints/{plan_id}/{checkpoint_no}", "get"),
    ("/checkpoints/recover", "post"),
    ("/archive/query", "get"),
)

# 新增端点（path, method）——成功状态码钦定 200 断言面
_NEW_ENDPOINTS_200: tuple[tuple[str, str], ...] = (
    ("/documents/{document_id}/parse", "post"),
    ("/plans/{plan_id}/trace", "get"),
    ("/tools/{slug}/execute", "post"),
    ("/tools/{slug}/schema", "get"),
    ("/agents/{agent_id}/run", "post"),
    ("/plans/generate", "post"),
    ("/plans/{plan_id}", "get"),
    ("/plans/{plan_id}/export", "post"),
    ("/checkpoints", "get"),
    ("/checkpoints/{plan_id}/{checkpoint_no}", "get"),
    ("/checkpoints/recover", "post"),
    ("/archive/query", "get"),
    ("/system/health", "get"),
)


def _spec() -> dict:
    """读取 openapi.yaml（手工维护 SSOT）。"""
    spec_dict, _ = read_from_filename("docs/api/openapi.yaml")
    return dict(spec_dict)


class TestRestApiOpenAPISpec:
    """yaml 消费型契约（OpenAPI 3.1 合法性 + 14 path + security + 成功码）。"""

    def test_openapi_spec_is_valid(self) -> None:
        """验证 OpenAPI 3.1 规范语法正确。"""
        validate(_spec())

    def test_new_paths_exist(self) -> None:
        """验证 7-2 新增 14 path（13 域 path + /system/health）全部在契约中。"""
        paths = _spec().get("paths", {})
        for path in _NEW_PATHS:
            assert path in paths, f"Path {path} not found in OpenAPI spec"

    def test_documents_get_dead_contract_removed(self) -> None:
        """验证 /documents GET 死契约已删除；Story 7-6 补齐的 POST /documents 为运行时真实操作（仅 GET 不存在）。"""
        paths = _spec().get("paths", {})
        documents = paths.get("/documents", {})
        assert "get" not in documents, "/documents GET 死契约应删除（OD-5 契约治理）"
        assert documents["post"]["operationId"] == "uploadDocument"

    def test_health_embedding_contract_preserved(self) -> None:
        """验证 /health（embedding server 契约）随 Story 7-6 OD-10 移入独立嵌入规范 ``docs/api/openapi-embedding.yaml``。"""
        import yaml as _yaml

        paths = _spec().get("paths", {})
        assert "/health" not in paths, "/health 属嵌入微服务（独立进程），应移出主规范"
        with open("docs/api/openapi-embedding.yaml", encoding="utf-8") as handle:
            embedding = _yaml.safe_load(handle)
        assert "/health" in embedding["paths"] and "/v1/embeddings" in embedding["paths"]

    def test_protected_paths_require_bearer(self) -> None:
        """验证受保护 path 全部声明单一 Bearer security（Story 7-6：占位 OAuth2 方案退役）。"""
        paths = _spec().get("paths", {})
        for path, method in _PROTECTED_PATHS:
            operation = paths.get(path, {}).get(method)
            assert operation is not None, f"{method.upper()} {path} 缺失"
            security = operation.get("security", [])
            assert security == [{"Bearer": []}], f"{method.upper()} {path} 应声明单一 Bearer security"

    def test_exempt_endpoints_declare_empty_security(self) -> None:
        """验证设计豁免端点（login/health）显式 security: []（防豁免面漂移——R6）。"""
        paths = _spec().get("paths", {})
        login_security = paths.get("/auth/login", {}).get("post", {}).get("security")
        assert login_security == [], "/auth/login 应显式声明 security: []（设计豁免）"
        health_security = paths.get("/system/health", {}).get("get", {}).get("security")
        assert health_security == [], "/system/health 应显式声明 security: []（设计豁免）"

    def test_new_endpoint_success_status_is_200(self) -> None:
        """验证新增端点成功响应全部 200（成功码钦定——动作执行/查询非资源创建）。"""
        paths = _spec().get("paths", {})
        for path, method in _NEW_ENDPOINTS_200:
            responses = paths.get(path, {}).get(method, {}).get("responses", {})
            assert "200" in responses, f"{method.upper()} {path} 成功响应应为 200"

    def test_operation_ids_present(self) -> None:
        """验证新增 path 全部含 operationId（AC-6 契约要素）。"""
        paths = _spec().get("paths", {})
        for path, method in _NEW_ENDPOINTS_200:
            operation = paths.get(path, {}).get(method, {})
            assert operation.get("operationId"), f"{method.upper()} {path} 缺 operationId"

    def test_versions_path_uses_tenant_header(self) -> None:
        """验证 versions path 参数形态修正为 X-Tenant-ID header（AC-5 消费形态对齐）。"""
        paths = _spec().get("paths", {})
        parameters = paths.get("/documents/{document_id}/versions", {}).get("get", {}).get("parameters", [])
        header_names = [p.get("name") for p in parameters if p.get("in") == "header"]
        assert "X-Tenant-ID" in header_names, "versions path 应声明 X-Tenant-ID header 参数"


# ---------------------------------------------------------------------------
# yaml ↔ 运行时 OpenAPI 结构对账（文档↔实现一致性）
# 对账域（仅结构）：方法集合 / 参数 (name, in, required) / 查询参数枚举 / 请求体
# (required, properties 键, additionalProperties, 顶层字段枚举)。枚举按集合比较，anyOf/oneOf
# 包装的枚举分支顺序无关；嵌套对象的内部结构不入对账域。响应码与 security 方案名不入
# 对账域——运行时文档恒声明 [200, 422] 与 OAuth2PasswordBearer，属存量契约治理专项（OD-5）。
# ---------------------------------------------------------------------------
_API_PREFIX = "/api/v1"
_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})
# 既有 audit 族：Round 1 修复幽灵端口后在生产装配下可达，补登 match_any 后整族零漂移——纳入对账域
_AUDIT_PATHS: tuple[str, ...] = (
    "/audit/logs",
    "/audit/logs/{log_id}",
    "/audit/verify",
    "/audit/archive/status",
    "/audit/archive",
)
# 认证族登出/刷新：登出吊销语义与可选请求体形态经代码审查订正后纳入对账域（其余认证路径不入）
_AUTH_PATHS: tuple[str, ...] = ("/auth/logout", "/auth/refresh")

_RECONCILED_PATHS: tuple[str, ...] = tuple(
    dict.fromkeys((*_NEW_PATHS, "/documents/{document_id}/versions", *_AUDIT_PATHS, *_AUTH_PATHS))
)
# 7-2 新增路由族前缀——运行时在这些前缀下出现的端点必须有 yaml 契约（防新增端点漏登记）
_REST_FAMILY_PREFIXES: tuple[str, ...] = (
    "/api/v1/plans",
    "/api/v1/agents",
    "/api/v1/checkpoints",
    "/api/v1/system/health",
    "/api/v1/archive/query",
    "/api/v1/tools/{slug}/",
    "/api/v1/documents/{document_id}/parse",
    "/api/v1/documents/{document_id}/versions",
    "/api/v1/audit",
    "/api/v1/auth/logout",
    "/api/v1/auth/refresh",
)


def _sole_non_null_variant(node: dict) -> Any | None:
    """anyOf/oneOf 仅含一个非 null 分支时返回该分支（可选请求体等可空包装形态），否则 None."""
    for keyword in ("anyOf", "oneOf"):
        variants = [variant for variant in node.get(keyword, []) if isinstance(variant, dict) and variant.get("type") != "null"]
        if len(variants) == 1 and len(node.get(keyword, [])) > 1:
            return variants[0]
    return None


def _resolve_schema(spec: dict, node: Any) -> Any:
    """解 $ref 与包装（单元素 allOf、可空 anyOf/oneOf——FastAPI 对带标题或可选请求体的包装形态）到实体 schema."""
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


def _operations(path_item: dict) -> dict[str, dict]:
    """路径项下的 HTTP 操作（method → operation），排除 summary/parameters 等非方法键."""
    return {method: op for method, op in path_item.items() if method in _HTTP_METHODS and isinstance(op, dict)}


def _merged_parameters(path_item: dict, op: dict) -> dict[tuple[str, str], dict]:
    """路径级+操作级参数合并（操作级同名覆盖）——键 (name, in)."""
    merged: dict[tuple[str, str], dict] = {}
    for param in [*path_item.get("parameters", []), *op.get("parameters", [])]:
        merged[(param["name"], param["in"])] = param
    return merged


def _enum_values(node: Any) -> frozenset[Any] | None:
    """取 schema 节点的枚举值集合；anyOf/oneOf 包装时取其中带 enum 的分支（分支顺序无关）；无枚举返回 None."""
    if not isinstance(node, dict):
        return None
    if "enum" in node:
        return frozenset(node["enum"])
    enum_variants = [
        variant
        for variant in [*node.get("anyOf", []), *node.get("oneOf", [])]
        if isinstance(variant, dict) and "enum" in variant
    ]
    if len(enum_variants) == 1:
        return frozenset(enum_variants[0]["enum"])
    return None


def _body_shape(spec: dict, op: dict) -> dict[str, Any]:
    """JSON 请求体结构形态；无 JSON 请求体为 {}.

    形态键：required 与 properties（升序键列表）、additionalProperties（未声明视为允许扩展）、
    enums（顶层字段的枚举集合，仅含有枚举的字段）。嵌套对象的内部结构不入对账域。
    """
    content = op.get("requestBody", {}).get("content", {})
    if "application/json" not in content:
        return {}
    schema = _resolve_schema(spec, content["application/json"].get("schema", {}))
    properties: dict[str, Any] = schema.get("properties", {})
    enums = {name: values for name, prop in properties.items() if (values := _enum_values(prop)) is not None}
    return {
        "required": sorted(schema.get("required", [])),
        "properties": sorted(properties),
        "additionalProperties": schema.get("additionalProperties", True),
        "enums": enums,
    }


def _structure_diffs(yaml_spec: dict, runtime_spec: dict, yaml_path: str) -> list[str]:
    """单路径的结构差集描述（空列表=结构一致；运行时路径带 /api/v1 前缀）."""
    yaml_item = yaml_spec["paths"][yaml_path]
    runtime_item = runtime_spec["paths"].get(_API_PREFIX + yaml_path, {})
    diffs: list[str] = []
    yaml_ops, runtime_ops = _operations(yaml_item), _operations(runtime_item)
    if set(yaml_ops) != set(runtime_ops):
        diffs.append(f"方法集: yaml={sorted(yaml_ops)} 运行时={sorted(runtime_ops)}")
    for method in sorted(set(yaml_ops) & set(runtime_ops)):
        yaml_params = _merged_parameters(yaml_item, yaml_ops[method])
        runtime_params = _merged_parameters(runtime_item, runtime_ops[method])
        yaml_shape = sorted((key, bool(p.get("required", False))) for key, p in yaml_params.items())
        runtime_shape = sorted((key, bool(p.get("required", False))) for key, p in runtime_params.items())
        if yaml_shape != runtime_shape:
            diffs.append(f"参数: {method} (name,in,required) yaml={yaml_shape} 运行时={runtime_shape}")
        yaml_enum = {
            k[0]: values
            for k, p in yaml_params.items()
            if k[1] == "query" and (values := _enum_values(p.get("schema"))) is not None
        }
        runtime_enum = {
            k[0]: values
            for k, p in runtime_params.items()
            if k[1] == "query" and (values := _enum_values(p.get("schema"))) is not None
        }
        if yaml_enum != runtime_enum:
            diffs.append(f"枚举: {method} 查询参数枚举 yaml={yaml_enum} 运行时={runtime_enum}")
        yaml_body, runtime_body = _body_shape(yaml_spec, yaml_ops[method]), _body_shape(runtime_spec, runtime_ops[method])
        if yaml_body != runtime_body:
            diffs.append(
                f"请求体: {method} (required, properties, additionalProperties, enums) yaml={yaml_body} 运行时={runtime_body}"
            )
    return diffs


class TestRuntimeOpenApiReconciliation:
    """yaml（手工 SSOT）↔ create_app().openapi()（运行时）结构对账——两份契约分叉的机器防线。"""

    @pytest.fixture(scope="class")
    def runtime_spec(self) -> dict[str, Any]:
        """运行时 OpenAPI（应用工厂全量装配——test_api_contract_tools 先例形态）。"""
        from src.entrypoints.api_app import create_app

        return dict(create_app().openapi())

    def test_reconciler_discriminates_drifted_sample(self) -> None:
        """对账器内置自检：内存样本的方法缺失/参数必填性/枚举/请求体四类漂移逐项被抓出，
        一致样本零差——判别力不以工作树突变自证.

        请求体漂移含三格：多出字段、运行时丢失 additionalProperties=false（放开扩展字段）、
        anyOf 包装的枚举缺值；anyOf 分支逆序且枚举同集合时零差（解包顺序无关、集合比较）。
        """
        import copy

        body_schema = {
            "type": "object",
            "required": ["a"],
            "properties": {"a": {"type": "string"}, "mode": {"type": "string", "enum": ["replay", "override"]}},
            "additionalProperties": False,
        }
        yaml_spec: dict = {
            "paths": {
                "/x": {
                    "get": {
                        "responses": {},
                        "parameters": [
                            {"name": "q", "in": "query", "required": True, "schema": {"type": "string", "enum": ["a", "b"]}}
                        ],
                    },
                    "post": {
                        "responses": {},
                        "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Body"}}}},
                    },
                }
            },
            "components": {"schemas": {"Body": body_schema}},
        }
        sample_a: dict = {
            "paths": {
                "/api/v1/x": {
                    "get": {
                        "responses": {},
                        "parameters": [
                            {"name": "q", "in": "query", "required": False, "schema": {"type": "string", "enum": ["a"]}}
                        ],
                    }
                }
            },
            "components": {"schemas": {}},
        }
        diffs_a = _structure_diffs(yaml_spec, sample_a, "/x")
        assert any(d.startswith("方法集") for d in diffs_a), diffs_a
        assert any(d.startswith("参数") for d in diffs_a), diffs_a
        assert any(d.startswith("枚举") for d in diffs_a), diffs_a

        sample_b: dict = copy.deepcopy(yaml_spec)
        sample_b["paths"] = {"/api/v1/x": sample_b["paths"].pop("/x")}
        sample_b["components"]["schemas"]["Body"] = {
            "type": "object",
            "required": ["a", "ghost"],
            "properties": {"a": {"type": "string"}, "ghost": {}},
        }
        diffs_b = _structure_diffs(yaml_spec, sample_b, "/x")
        assert [d.startswith("请求体") for d in diffs_b] == [True], diffs_b

        def _consistent_sample() -> dict:
            sample: dict = copy.deepcopy(yaml_spec)
            sample["paths"] = {"/api/v1/x": sample["paths"].pop("/x")}
            return sample

        sample_c: dict = _consistent_sample()
        assert _structure_diffs(yaml_spec, sample_c, "/x") == []

        sample_d: dict = _consistent_sample()
        sample_d["components"]["schemas"]["Body"].pop("additionalProperties")
        diffs_d = _structure_diffs(yaml_spec, sample_d, "/x")
        assert [d.startswith("请求体") for d in diffs_d] == [True], diffs_d

        sample_e: dict = _consistent_sample()
        sample_e["components"]["schemas"]["Body"]["properties"]["mode"] = {"anyOf": [{"type": "null"}, {"enum": ["replay"]}]}
        diffs_e = _structure_diffs(yaml_spec, sample_e, "/x")
        assert [d.startswith("请求体") for d in diffs_e] == [True], diffs_e

        sample_f: dict = _consistent_sample()
        body_f = sample_f["components"]["schemas"]["Body"]
        body_f["properties"]["mode"] = {"anyOf": [{"type": "null"}, {"enum": ["override", "replay"]}]}
        sample_f["paths"]["/api/v1/x"]["get"]["parameters"][0]["schema"] = {"anyOf": [{"type": "null"}, {"enum": ["b", "a"]}]}
        assert _structure_diffs(yaml_spec, sample_f, "/x") == []

        # 可空包装：运行时把可选请求体写成 anyOf[模型, null]——解包后与 yaml 的裸对象一致零差；
        # 包装内丢失 additionalProperties 仍须被抓出
        sample_g: dict = _consistent_sample()
        request_body = sample_g["paths"]["/api/v1/x"]["post"]["requestBody"]["content"]["application/json"]
        request_body["schema"] = {"anyOf": [request_body["schema"], {"type": "null"}], "title": "Request"}
        assert _structure_diffs(yaml_spec, sample_g, "/x") == []

        sample_h: dict = copy.deepcopy(sample_g)
        sample_h["components"]["schemas"]["Body"].pop("additionalProperties")
        diffs_h = _structure_diffs(yaml_spec, sample_h, "/x")
        assert [d.startswith("请求体") for d in diffs_h] == [True], diffs_h

    @pytest.mark.parametrize("yaml_path", _RECONCILED_PATHS)
    def test_path_structure_matches_runtime(self, runtime_spec: dict[str, Any], yaml_path: str) -> None:
        """对账域内每个路径：方法集/参数形态/查询枚举/请求体结构与运行时一致."""
        diffs = _structure_diffs(_spec(), runtime_spec, yaml_path)
        assert not diffs, f"{yaml_path} 文档↔实现结构漂移: {diffs}"

    def test_runtime_family_endpoints_all_documented(self, runtime_spec: dict[str, Any]) -> None:
        """运行时在 7-2 路由族前缀下出现的操作必须有 yaml 契约（新增端点须同步 openapi.yaml）."""
        documented = {_API_PREFIX + path for path in _RECONCILED_PATHS}
        undocumented = sorted(
            f"{method.upper()} {path}"
            for path, item in runtime_spec["paths"].items()
            if path.startswith(_REST_FAMILY_PREFIXES) and path not in documented
            for method in _operations(item)
        )
        assert not undocumented, f"运行时端点缺 yaml 契约: {undocumented}"


class TestExistingAuthLoginBehavior:
    """既有端点行为型（auth login——既有 router 模块 import 安全，R3-2 口径）。

    新端点的存在性由 TestRuntimeOpenApiReconciliation（yaml↔运行时结构对账）
    逐 (method, path) 承载；响应格式行为断言由各族路由单测承载。
    """

    def _make_client(self) -> tuple[TestClient, AsyncMock]:
        """装配裸 app + auth router 工厂 DI（_make_app 先例形态）。"""
        app = FastAPI()
        app.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(app)
        auth_service = AsyncMock()
        auth_service.authenticate.return_value = AuthTokens(access_token="token-1", refresh_token="refresh-1")
        auth_service.verify_token.return_value = TokenPayload(
            user_id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
            username="testuser",
            roles=("admin",),
            exp=datetime(2099, 1, 1, tzinfo=UTC),
        )

        def _override() -> TokenPayload:
            payload: TokenPayload = auth_service.verify_token.return_value
            return payload

        app.include_router(create_auth_router(auth_service, role_service=AsyncMock(), get_current_user_override=_override))
        return TestClient(app), auth_service

    def test_auth_login_endpoint_responds_tokens(self) -> None:
        """login 端点可达且返回双 token（JSON body 契约——非 OAuth2 表单）。"""
        client, auth_service = self._make_client()
        resp = client.post("/api/v1/auth/login", json={"username": "u1", "password": "p1"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["access_token"] == "token-1"
        assert body["refresh_token"] == "refresh-1"
        auth_service.authenticate.assert_awaited_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
