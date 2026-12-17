"""Embedding API 契约测试（Story 7-6 — W-07，自主规范 ``docs/api/openapi-embedding.yaml``）

验证嵌入微服务独立 OpenAPI 3.1 契约（``GET /health``、``POST /v1/embeddings``）结构合法、两操作 ``operationId``
为小驼峰、可空形态为 3.1 写法，并与真实 ``FastAPI`` 实现（``embedding_api_server.py``）一致：200 路径以手写
引擎替身校验响应 schema，503 / 422 路径零 mock（``_engine = None`` 与空 ``texts``）按 FastAPI 原生 ``{detail}``
契约校验；运行时装饰器显式声明 ``operation_id`` 与 503 响应。

Author: SISYS Team
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

import jsonschema
import pytest
import yaml
from fastapi.testclient import TestClient
from openapi_spec_validator import validate
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

_EMBEDDING_SPEC = Path("docs/api/openapi-embedding.yaml")
_MAIN_SPEC = Path("docs/api/openapi.yaml")
_CAMEL = re.compile(r"^[a-z][a-zA-Z0-9]*$")


def _load(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        return cast(dict[str, Any], yaml.safe_load(handle))


def _validator(spec: dict[str, Any], schema: dict[str, Any]) -> jsonschema.Draft202012Validator:
    """构造带 ``#/components/...`` 解析环境的 JSON Schema 2020-12 校验器。"""
    registry = Registry().with_resource("urn:sisys:embedding", Resource.from_contents(spec, default_specification=DRAFT202012))
    return jsonschema.Draft202012Validator({"$ref": "urn:sisys:embedding#" + _pointer(spec, schema)}, registry=registry)


def _pointer(spec: dict[str, Any], schema: dict[str, Any]) -> str:
    for name, candidate in spec["components"]["schemas"].items():
        if candidate is schema:
            return f"/components/schemas/{name}"
    raise AssertionError("schema 不在 components.schemas 中")


class _StubEngine:
    """手写引擎替身（固定 1024 维向量；非 unittest.mock）。"""

    is_ready = True
    load_error = None

    def encode(self, texts: list[str], return_sparse: bool = False) -> dict[str, Any]:
        n = len(texts)
        result: dict[str, Any] = {"dense": [[0.0] * 1024 for _ in range(n)]}
        if return_sparse:
            result["sparse"] = [{"indices": [0, 1], "values": [0.5, 0.5]} for _ in range(n)]
        else:
            result["sparse"] = None
        return result


class TestEmbeddingContract:
    """W-07：嵌入微服务规范拆分与诚实契约。"""

    @pytest.fixture(scope="class")
    def spec(self) -> dict[str, Any]:
        return _load(_EMBEDDING_SPEC)

    def test_embedding_spec_is_valid_openapi_31(self, spec: dict[str, Any]) -> None:
        """独立规范结构合法且为 3.1.0；主规范不再含嵌入路径与 schema。"""
        validate(cast(Any, spec))
        assert spec["openapi"] == "3.1.0"
        assert spec["servers"][0]["url"] == "http://localhost:8000"
        main = _load(_MAIN_SPEC)
        for path in ("/health", "/v1/embeddings"):
            assert path not in main["paths"], f"嵌入路径 {path} 应移出主规范"
        for schema in ("EmbedRequest", "EmbedResponse", "EmbeddingHealthResponse"):
            assert schema not in main["components"]["schemas"], f"嵌入 schema {schema} 应移出主规范"

    def test_paths_operation_ids_and_nullability(self, spec: dict[str, Any]) -> None:
        """两操作具备小驼峰 operationId；``sparse`` / ``error`` 以 ``type: [T, "null"]`` 表达可空；零 ``nullable``。"""
        health = spec["paths"]["/health"]["get"]
        embeddings = spec["paths"]["/v1/embeddings"]["post"]
        assert health["operationId"] == "getEmbeddingHealth"
        assert embeddings["operationId"] == "createEmbeddings"
        for op in (health, embeddings):
            assert _CAMEL.fullmatch(op["operationId"]), op["operationId"]
            assert op["tags"] == ["embedding"]
        schemas = spec["components"]["schemas"]
        assert schemas["EmbedResponse"]["properties"]["sparse"]["type"] == ["array", "null"]
        assert schemas["EmbeddingHealthResponse"]["properties"]["error"]["type"] == ["string", "null"]
        assert "nullable" not in yaml.safe_dump(_EMBEDDING_SPEC.read_text(encoding="utf-8"))

    def test_honest_error_contracts_declared(self, spec: dict[str, Any]) -> None:
        """运行时 ``app.openapi()``：两 operationId 与规范相等且均声明 503 与 422。"""
        health_503 = spec["paths"]["/health"]["get"]["responses"]["503"]
        assert health_503["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/EmbeddingHealthErrorResponse"
        }
        assert spec["components"]["schemas"]["EmbeddingHealthErrorResponse"]["properties"]["detail"] == {
            "$ref": "#/components/schemas/EmbeddingHealthResponse"
        }
        embeddings = spec["paths"]["/v1/embeddings"]["post"]["responses"]
        assert embeddings["503"]["content"]["application/json"]["schema"]["properties"]["detail"] == {"type": "string"}
        detail_422 = embeddings["422"]["content"]["application/json"]["schema"]["properties"]["detail"]
        assert detail_422["type"] == "array"
        assert set(detail_422["items"]["required"]) == {"loc", "msg", "type"}

    def test_runtime_decorators_declare_operation_ids_and_503(self) -> None:
        """运行时 ``app.openapi()``：两 operationId 与规范相等且均声明 503。"""
        from src.infrastructure.external_services.embedding.embedding_api_server import app

        runtime = cast(dict[str, Any], app.openapi())
        health = runtime["paths"]["/health"]["get"]
        embeddings = runtime["paths"]["/v1/embeddings"]["post"]
        assert health.get("operationId") == "getEmbeddingHealth"
        assert embeddings.get("operationId") == "createEmbeddings"
        assert "503" in health["responses"], "/health 须声明 503"
        assert "503" in embeddings["responses"]
        assert "422" in embeddings["responses"]

    def test_real_responses_conform_to_contract(self, spec: dict[str, Any]) -> None:
        """真实 ``TestClient`` 响应（200 / 503 / 422；503 与 422 零 mock）符合静态 schema。"""
        import src.infrastructure.external_services.embedding.embedding_api_server as server

        schemas = spec["components"]["schemas"]
        setattr(server, "_engine", _StubEngine())
        client = TestClient(server.app)
        try:
            health = client.get("/health")
            assert health.status_code == 200
            _validator(spec, schemas["EmbeddingHealthResponse"]).validate(health.json())
            embedded = client.post("/v1/embeddings", json={"texts": ["test"], "return_sparse": True})
            assert embedded.status_code == 200
            _validator(spec, schemas["EmbedResponse"]).validate(embedded.json())

            setattr(server, "_engine", None)
            unavailable = client.get("/health")
            assert unavailable.status_code == 503
            assert set(unavailable.json()) == {"detail"}
            _validator(spec, schemas["EmbeddingHealthErrorResponse"]).validate(unavailable.json())
            _validator(spec, schemas["EmbeddingHealthResponse"]).validate(unavailable.json()["detail"])
            embeddings_503 = client.post("/v1/embeddings", json={"texts": ["test"]})
            assert embeddings_503.status_code == 503
            assert isinstance(embeddings_503.json()["detail"], str)

            invalid = client.post("/v1/embeddings", json={"texts": [], "return_sparse": False})
            assert invalid.status_code == 422
            jsonschema.Draft202012Validator(
                spec["paths"]["/v1/embeddings"]["post"]["responses"]["422"]["content"]["application/json"]["schema"]
            ).validate(invalid.json())  # 422 为内联 schema（无 $ref）
        finally:
            setattr(server, "_engine", None)
