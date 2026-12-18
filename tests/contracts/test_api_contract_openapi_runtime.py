"""AC-3 Schemathesis 运行态契约测试——匿名层（全部 72 个已实现操作，Story 7-6）。

契约源为静态规范 ``docs/api/openapi.yaml``；每个操作按冻结 ``operationId`` 在收集期参数化为独立测试节点
（收集期零 ``create_app()`` 副作用；不使用 ``from_pytest_fixture`` 懒加载——该路径经 ``pytest_subtests`` 把
每个操作报成子测试，本项目无 subtests 先例与规划），应用经 ``_schemathesis_runtime.contract_runtime`` 构造
（全量 Resolver 快照 + 持久传输 + 7 步逆序 teardown），每例在 Hypothesis 内按确定性 profile 生成。
匿名层断言：67 个受保护操作 401 + ``WWW-Authenticate: Bearer`` + ``EXCEPTION_205``；5 个透传操作返回声明状态；
``GET /system/metrics`` 分别覆盖白名单 IP 200 ``text/plain`` 与默认非白名单 IP 403 ``DomainErrorResponse``。

Author: SISYS Team
"""

from __future__ import annotations

import copy
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
import schemathesis
from hypothesis import HealthCheck, given, settings
from schemathesis.exceptions import CheckFailed

from tests.contracts._openapi_reconcile import load_static_spec
from tests.contracts._schemathesis_runtime import (
    IMPLEMENTED_OPERATION_IDS,
    OPERATION_MAX_EXAMPLES,
    PENDING_OPERATION_IDS,
    PersistentASGITransport,
    contract_runtime,
    domain_error_validator,
    exclude_operations,
    iter_ok_operations,
    no_lifespan_asgi,
    operation_by_id,
    operation_id_of,
    run_examples,
    schema_operation_ids,
    service_reachable,
)
from tests.contracts.test_api_contract_openapi_conformance import _PASSTHROUGH_OPERATION_IDS

pytestmark = [
    pytest.mark.xdist_group("api-contract-runtime-anonymous"),
    pytest.mark.redis,
    pytest.mark.database,
]

_SUITE_TIMINGS: dict[str, float] = {}

#: 主 schema 覆盖的 70 个操作（72 − 2 个慢操作，慢操作由专属控例用例覆盖）；按 ``operationId`` 参数化
_ANONYMOUS_OPERATION_IDS: tuple[str, ...] = tuple(sorted(IMPLEMENTED_OPERATION_IDS - set(OPERATION_MAX_EXAMPLES)))


@pytest.fixture(scope="module")
def anonymous_runtime() -> Any:
    """匿名层契约运行态（真实服务不可达时动态跳过整层）。"""
    if not service_reachable(redis=True, postgres=True):
        pytest.skip("Redis / PostgreSQL 不可达，动态跳过 Schemathesis 匿名层")
    started = time.perf_counter()
    with contract_runtime() as runtime:
        yield runtime
    _SUITE_TIMINGS["anonymous"] = time.perf_counter() - started


@pytest.fixture(scope="module")
def anonymous_contract_schema(anonymous_runtime: Any) -> Any:
    """剔除待实现白名单与 2 个慢操作后的匿名层契约 schema（慢操作由专属控例用例覆盖）。"""
    return exclude_operations(anonymous_runtime.load_schema(), set(OPERATION_MAX_EXAMPLES))


@pytest.fixture(scope="module")
def static_spec() -> dict[str, Any]:
    """静态规范（错误体校验夹具）。"""
    return load_static_spec()


def draw_cases(operation: Any, count: int) -> list[Any]:
    """以固定种子从操作策略抽取 ``count`` 个用例（收集后逐个调用，供控例与负向桶使用）。"""
    drawn: list[Any] = []

    @settings(
        max_examples=count,
        deadline=None,
        derandomize=True,
        database=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much],
    )
    @given(case=operation.as_strategy())
    def _collect(case: Any) -> None:
        drawn.append(case)

    _collect()
    return drawn


def _assert_anonymous_case(case: Any, operation_id: str) -> None:
    """匿名调用单例断言：受保护操作 401 + WWW-Authenticate（随机路径段不规范时被网关路径校验先于认证以 400 拒绝）；
    透传操作返回声明状态；全部默认检查通过。"""
    response = case.call_and_validate()
    if operation_id in _PASSTHROUGH_OPERATION_IDS:
        return
    if response.status_code == 400:
        error = response.json()["error"]
        assert (error["code"], error["context"].get("stage")) == ("EXCEPTION_502", "path_validation"), (
            operation_id,
            response.text,
        )
        return
    assert response.status_code == 401, (operation_id, response.status_code, response.text)
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "EXCEPTION_205"


@pytest.mark.parametrize("operation_id", _ANONYMOUS_OPERATION_IDS)
def test_anonymous_contract(anonymous_contract_schema: Any, operation_id: str) -> None:
    """每个已实现操作以确定性 profile 生成用例匿名调用（每操作独立测试节点，Hypothesis 失败自动收缩）。"""
    operation = operation_by_id(anonymous_contract_schema, operation_id)
    assert len(_ANONYMOUS_OPERATION_IDS) == 70
    assert operation_id not in PENDING_OPERATION_IDS
    run_examples(operation, lambda case: _assert_anonymous_case(case, operation_id))


_LEGAL_PATH_VALUES = {"uuid": "11111111-1111-1111-1111-111111111111", "integer": "1"}


def legal_path(operation: Any) -> str:
    """把路径参数替换为合法取值（``format: uuid`` → UUID、``integer`` → 1、其余 → 字母数字串）."""
    path: str = operation.path
    for parameter in operation.path_parameters:
        parameter_schema = (getattr(parameter, "definition", None) or {}).get("schema") or {}
        kind: str = parameter_schema.get("format") or parameter_schema.get("type") or ""
        value = _LEGAL_PATH_VALUES.get(kind, "alpha-1")
        path = path.replace(f"{{{parameter.name}}}", value)
    return path


class TestAnonymousLayerCoverage:
    """覆盖数守卫：72 操作（主 schema 70 + 2 个慢操作）；67 受保护操作以合法路径匿名调用恒 401。"""

    def test_covers_all_implemented_operations(self, anonymous_contract_schema: Any) -> None:
        """主 schema 操作集合 ∪ 慢操作 == 72 个运行时 operationId；待实现白名单零混入。"""
        ids = schema_operation_ids(anonymous_contract_schema)
        assert len(ids) == 70
        assert ids | set(OPERATION_MAX_EXAMPLES) == IMPLEMENTED_OPERATION_IDS
        assert not (ids & PENDING_OPERATION_IDS)

    def test_every_protected_operation_rejects_anonymous_with_401(self, anonymous_runtime: Any) -> None:
        """全部 67 个受保护操作（72 − 5 透传）以合法路径匿名调用 → 401 + WWW-Authenticate + EXCEPTION_205，
        且错误体通过静态 ``DomainErrorResponse`` 校验（确定性守卫，不依赖随机生成的路径段）."""
        operations = [
            op
            for op in iter_ok_operations(anonymous_runtime.load_schema())
            if operation_id_of(op) not in _PASSTHROUGH_OPERATION_IDS
        ]
        assert len(operations) == 67
        validator = domain_error_validator(load_static_spec())
        for operation in operations:
            response = anonymous_runtime.request(operation.method, f"/api/v1{legal_path(operation)}")
            operation_id = operation_id_of(operation)
            assert response.status_code == 401, (operation_id, response.status_code, response.text)
            assert response.headers["WWW-Authenticate"] == "Bearer", operation_id
            assert response.json()["error"]["code"] == "EXCEPTION_205", operation_id
            assert list(validator.iter_errors(response.json())) == [], operation_id


class TestSlowOperationControl:
    """慢操作控例：``getSystemDashboard`` 1 例、``login`` 5 例（合并计数 == 72）。"""

    def test_system_dashboard_anonymous(self, anonymous_runtime: Any) -> None:
        """匿名访问 dashboard → 401 + WWW-Authenticate。"""
        operation = _operation(anonymous_runtime, "getSystemDashboard")
        for case in draw_cases(operation, OPERATION_MAX_EXAMPLES["getSystemDashboard"]):
            response = case.call_and_validate()
            assert response.status_code == 401
            assert response.headers["WWW-Authenticate"] == "Bearer"

    def test_login_anonymous_declared_statuses(self, anonymous_runtime: Any) -> None:
        """匿名 login（无凭据或随机凭据）→ 400 / 401（声明集合内）。"""
        operation = _operation(anonymous_runtime, "login")
        for case in draw_cases(operation, OPERATION_MAX_EXAMPLES["login"]):
            response = case.call_and_validate()
            assert response.status_code in {400, 401}, response.text


def _operation(runtime: Any, operation_id: str) -> Any:
    """从完整 schema（含慢操作）定位指定 operationId。"""
    return next(op for op in iter_ok_operations(runtime.load_schema()) if operation_id_of(op) == operation_id)


class TestMetricsSourceNetworkContract:
    """``GET /system/metrics`` 白名单 IP 200 text/plain 与默认非白名单 IP 403。"""

    def test_whitelisted_peer_returns_text_plain(self, anonymous_runtime: Any) -> None:
        """夹具对端 IP 属于 198.18.0.0/15 → 200 text/plain。"""
        response = anonymous_runtime.request("GET", "/api/v1/system/metrics")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")

    def test_default_network_returns_403_domain_error(self, static_spec: dict[str, Any]) -> None:
        """默认配置（不含 198.18/15）→ 403 DomainErrorResponse（stage=metrics_source_network）。"""
        with contract_runtime(metrics_networks="127.0.0.0/8") as isolated:
            response = isolated.request("GET", "/api/v1/system/metrics")
        assert response.status_code == 403, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_204"
        assert body["error"]["context"].get("stage") == "metrics_source_network"
        assert list(domain_error_validator(static_spec).iter_errors(body)) == []


class TestDetectionPower:
    """检出力自检：篡改响应 schema / 移除 401 声明 / 探针返回未声明 5xx → 对应检查项必红；还原绿。"""

    def test_schema_tampering_is_detected(self) -> None:
        """把 ``GET /system/health`` 200 字段类型改错 → response_schema_conformance 红；还原绿。"""
        from fastapi import FastAPI
        from pydantic import BaseModel

        class _Health(BaseModel):
            status: str

        app = FastAPI()

        @app.get("/api/v1/system/health", response_model=_Health)
        def _health() -> _Health:
            return _Health(status="ok")

        with probe_transport(app) as transport:
            with pytest.raises(CheckFailed):
                first_case(from_dict(_health_spec("integer"), transport)).call_and_validate()
            first_case(from_dict(_health_spec("string"), transport)).call_and_validate()

    def test_undeclared_status_is_detected(self) -> None:
        """受保护探针实际返 401 而契约未声明 → status_code_conformance 红。"""
        from fastapi import FastAPI, Response

        app = FastAPI()

        @app.get("/api/v1/protected")
        def _protected() -> Response:
            return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})

        spec = _mini_spec(
            "/protected",
            "protected",
            responses={"200": {"description": "ok"}},
        )
        with probe_transport(app) as transport:
            with pytest.raises(CheckFailed):
                first_case(from_dict(spec, transport)).call_and_validate()

    def test_undeclared_5xx_is_detected(self) -> None:
        """探针路由返回未声明 503 → not_a_server_error 红。"""
        from fastapi import FastAPI

        app = FastAPI()

        @app.get("/api/v1/flaky")
        def _flaky() -> tuple[dict[str, str], int]:
            return {"error": "down"}, 503

        spec = _mini_spec(
            "/flaky",
            "flaky",
            responses={"200": {"description": "ok", "content": {"application/json": {"schema": {"type": "object"}}}}},
        )
        with probe_transport(app) as transport:
            with pytest.raises(CheckFailed):
                first_case(from_dict(spec, transport)).call_and_validate()

    def test_real_spec_schema_tampering_is_detected(self, anonymous_runtime: Any) -> None:
        """真实规范内存副本：``GET /system/health`` 200 引用的 ``SystemHealthResponse.status`` 类型改为 integer →
        真实应用响应 ``response_schema_conformance`` 红；未篡改副本绿."""
        spec = load_static_spec()
        health_schema = spec["components"]["schemas"]["SystemHealthResponse"]
        assert health_schema["properties"]["status"]["type"] == "string"
        tampered = copy.deepcopy(spec)
        tampered["components"]["schemas"]["SystemHealthResponse"]["properties"]["status"]["type"] = "integer"
        with pytest.raises(CheckFailed):
            case_for(from_dict(tampered, anonymous_runtime.transport), "getSystemHealth").call_and_validate()
        case_for(from_dict(spec, anonymous_runtime.transport), "getSystemHealth").call_and_validate()

    def test_real_spec_missing_401_declaration_is_detected(self, anonymous_runtime: Any) -> None:
        """真实规范内存副本：删除 ``getRole`` 的 401 声明 → 匿名调用的真实 401 触发 ``status_code_conformance`` 红."""
        spec = load_static_spec()
        responses = spec["paths"]["/roles/{role_id}"]["get"]["responses"]
        assert "401" in responses
        tampered = copy.deepcopy(spec)
        del tampered["paths"]["/roles/{role_id}"]["get"]["responses"]["401"]
        with pytest.raises(CheckFailed):
            case_for(from_dict(tampered, anonymous_runtime.transport), "getRole").call_and_validate()
        case_for(from_dict(spec, anonymous_runtime.transport), "getRole").call_and_validate()


def _health_spec(status_type: str) -> dict[str, Any]:
    """最小 health 契约（检出力自检）。"""
    return _mini_spec(
        "/system/health",
        "getSystemHealth",
        responses={
            "200": {
                "description": "ok",
                "content": {
                    "application/json": {
                        "schema": {"type": "object", "required": ["status"], "properties": {"status": {"type": status_type}}}
                    }
                },
            }
        },
    )


def _mini_spec(path: str, operation_id: str, *, responses: dict[str, Any]) -> dict[str, Any]:
    """最小单操作契约。"""
    return {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "0.0.1"},
        "servers": [{"url": "http://testserver/api/v1"}],
        "paths": {path: {"get": {"operationId": operation_id, "summary": "s", "responses": responses}}},
    }


@contextmanager
def probe_transport(app: Any) -> Iterator[PersistentASGITransport]:
    """以持久传输包装最小探针 app（独立 portal，lifespan 拦截）。"""
    transport = PersistentASGITransport(no_lifespan_asgi(app, "198.18.250.1"))
    transport.start()
    try:
        yield transport
    finally:
        transport.stop()


def from_dict(spec: dict[str, Any], transport: PersistentASGITransport) -> Any:
    """从内存字典加载 schema 并绑定传输。"""
    from schemathesis.generation import GenerationConfig

    loaded = schemathesis.from_dict(
        copy.deepcopy(spec),
        app=transport.app,
        validate_schema=True,
        generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False),
    )
    loaded.transport = transport
    return loaded


def first_case(loaded_schema: Any) -> Any:
    """抽取首个用例。"""
    return draw_cases(next(iter(iter_ok_operations(loaded_schema))), 1)[0]


def case_for(loaded_schema: Any, operation_id: str) -> Any:
    """按 operationId 定位操作并抽取首个用例（真实规范内存副本检出力自检）."""
    operation = next(op for op in iter_ok_operations(loaded_schema) if operation_id_of(op) == operation_id)
    return draw_cases(operation, 1)[0]
