"""AC-3 Schemathesis 运行态契约测试——认证 Positive / Negative 层与行为一致性（Story 7-6）。

复用 ``_schemathesis_runtime``：独立临时 PG 库（``alembic upgrade head``）+ 全量 Resolver 快照 7 步逆序 teardown +
持久传输 + ``GenerationConfig(with_security_parameters=False, allow_x00=False)`` + 管理员令牌注入
（``POST /auth/logout`` 单独签发一次性专用 JWT，绝不吊销共享令牌）。Positive 层每个操作按冻结 ``operationId``
在收集期参数化为独立测试节点（不使用 ``from_pytest_fixture`` 懒加载——该路径经 ``pytest_subtests`` 报子测试，
本项目无 subtests 先例与规划），每例在 Hypothesis 内按确定性 profile 生成。

- Positive：全部 56 个非排除操作（``72 − 16``），2xx/4xx 符合契约；双守卫必然 2xx 基线 17/17（14 受保护 + 3 透传）。
- Negative 四桶互斥完备 ``11 + 7 + 26 + 12 == 56``：原生 11（``DataGenerationMethod.negative``）、B1 7（零路径纯 query）、
  B2 26（``string``/``uuid`` 路径参数 ``Unsatisfiable``：24 返 400 + 2 返 404）、B3 12（可选 body logout + 11 零输入）。
- 行为一致性：400 / 401 / 403（role_routing + injection + metrics 来源网络）/ 411 / 413 / 429 / 500 七类真实响应体
  逐一通过 ``DomainErrorResponse`` JSON Schema 2020-12 校验。

Author: SISYS Team
"""

from __future__ import annotations

import os
import time
from typing import Any

import pytest
import schemathesis
from schemathesis.generation import DataGenerationMethod

from tests.contracts._openapi_reconcile import load_static_spec
from tests.contracts._schemathesis_runtime import (
    AUTHENTICATED_OPERATION_IDS,
    B1_QUERY_ONLY_OPERATIONS,
    B2_PATH_PARAMETER_OPERATIONS,
    B3_ZERO_INPUT_OPERATIONS,
    IMPLEMENTED_OPERATION_IDS,
    MUST_SUCCEED_PASSTHROUGH,
    MUST_SUCCEED_PROTECTED,
    NATIVE_NEGATIVE_OPERATIONS,
    NEGATIVE_ALLOWED_STATUSES,
    OPERATION_MAX_EXAMPLES,
    PENDING_OPERATION_IDS,
    STATEFUL_EXCLUDED_OPERATIONS,
    TINY_RATE_LIMITS,
    call_with_token,
    contract_runtime,
    domain_error_validator,
    exclude_operations,
    issue_admin_token,
    iter_ok_operations,
    operation_by_id,
    operation_id_of,
    run_examples,
    schema_operation_ids,
    service_reachable,
)
from tests.contracts.test_api_contract_openapi_runtime import draw_cases

pytestmark = [
    pytest.mark.xdist_group("api-contract-runtime-auth"),
    pytest.mark.redis,
    pytest.mark.database,
]

_SUITE_TIMINGS: dict[str, float] = {}
_NEGATIVE_EXAMPLES = int(os.getenv("SISYS_CONTRACT_MAX_EXAMPLES", "25"))

#: 认证层 Positive 主 schema 覆盖的 54 个操作（56 − 2 个慢操作，慢操作由专属控例用例覆盖）；按 ``operationId`` 参数化
_POSITIVE_OPERATION_IDS: tuple[str, ...] = tuple(sorted(AUTHENTICATED_OPERATION_IDS - set(OPERATION_MAX_EXAMPLES)))


@pytest.fixture(scope="module")
def auth_runtime() -> Any:
    """认证层契约运行态（独立临时库；无 CREATEDB 权限或服务不可达时动态跳过）。"""
    if not service_reachable(redis=True, postgres=True):
        pytest.skip("Redis / PostgreSQL 不可达，动态跳过 Schemathesis 认证层")
    from sqlalchemy.exc import ProgrammingError

    started = time.perf_counter()
    try:
        with contract_runtime(with_temp_database=True) as runtime:
            yield runtime
    except ProgrammingError as exc:
        pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限，动态跳过认证层: {exc}")
    finally:
        _SUITE_TIMINGS["auth"] = time.perf_counter() - started


@pytest.fixture(scope="module")
def admin_token() -> tuple[str, str]:
    """共享管理员令牌（``username`` ≤ 100 字符）。"""
    return issue_admin_token()


@pytest.fixture(scope="module")
def auth_contract_schema(auth_runtime: Any) -> Any:
    """剔除待实现白名单、16 项排除集与 2 个慢操作后的认证层契约 schema。"""
    return exclude_operations(auth_runtime.load_schema(), set(STATEFUL_EXCLUDED_OPERATIONS) | set(OPERATION_MAX_EXAMPLES))


@pytest.fixture(scope="module")
def static_spec() -> dict[str, Any]:
    """静态规范（错误体校验夹具）。"""
    return load_static_spec()


@pytest.mark.parametrize("operation_id", _POSITIVE_OPERATION_IDS)
def test_authenticated_positive_contract(auth_contract_schema: Any, admin_token: tuple[str, str], operation_id: str) -> None:
    """认证 Positive：每个非排除操作以确定性 profile 生成用例带令牌调用，2xx/4xx 全部符合契约；
    必然 2xx 基线操作 100% 产出 2xx（零非预期 401/403）。"""
    operation = operation_by_id(auth_contract_schema, operation_id)
    assert len(_POSITIVE_OPERATION_IDS) == 54
    assert set(_POSITIVE_OPERATION_IDS) == schema_operation_ids(auth_contract_schema)
    token = issue_admin_token()[0] if operation_id == "logout" else admin_token[0]

    def _run(case: Any) -> None:
        response = call_with_token(case, token)
        if operation_id in MUST_SUCCEED_PROTECTED:
            assert 200 <= response.status_code < 300, (operation_id, response.status_code, response.text)

    run_examples(operation, _run)


class TestAuthenticatedCoverage:
    """覆盖数与排除集守卫：``56 + 16 == 72``、四桶互斥完备 ``11 + 7 + 26 + 12 == 56``。"""

    def test_exclusion_set_subset_of_implemented_and_frozen_to_16(self, auth_contract_schema: Any) -> None:
        """排除集 ⊆ 规范已实现 operationId 集（陈旧条目即红）且精确 16 项；5 个 /roles 与 2 个分片端点不在集内。"""
        assert len(STATEFUL_EXCLUDED_OPERATIONS) == 16
        assert set(STATEFUL_EXCLUDED_OPERATIONS) <= IMPLEMENTED_OPERATION_IDS
        assert set(schema_operation_ids(auth_contract_schema)) == AUTHENTICATED_OPERATION_IDS - set(OPERATION_MAX_EXAMPLES)
        for protected in (
            "getRole",
            "updateRole",
            "deleteRole",
            "assignRolePermissions",
            "revokeRolePermission",
            "uploadChunkedPart",
            "completeChunkedUpload",
        ):
            assert protected not in STATEFUL_EXCLUDED_OPERATIONS, protected

    def test_counts_close_over_72(self) -> None:
        """``len(AUTHENTICATED) == 56``、``56 + 16 == 72``。"""
        assert len(AUTHENTICATED_OPERATION_IDS) == 56
        assert len(AUTHENTICATED_OPERATION_IDS) + len(STATEFUL_EXCLUDED_OPERATIONS) == len(IMPLEMENTED_OPERATION_IDS) == 72

    def test_negative_buckets_mutually_exclusive_and_complete(self) -> None:
        """四桶两两互斥且并集 == 56。"""
        buckets = (NATIVE_NEGATIVE_OPERATIONS, B1_QUERY_ONLY_OPERATIONS, B2_PATH_PARAMETER_OPERATIONS, B3_ZERO_INPUT_OPERATIONS)
        assert (
            len(NATIVE_NEGATIVE_OPERATIONS),
            len(B1_QUERY_ONLY_OPERATIONS),
            len(B2_PATH_PARAMETER_OPERATIONS),
            len(B3_ZERO_INPUT_OPERATIONS),
        ) == (
            11,
            7,
            26,
            12,
        )
        union: set[str] = set()
        for bucket in buckets:
            assert not (union & bucket), union & bucket
            union |= bucket
        assert union == AUTHENTICATED_OPERATION_IDS

    def test_slow_operations_covered_by_dedicated_tests(self, auth_runtime: Any) -> None:
        """``getSystemDashboard`` 1 例 + ``login`` 5 例经专属控例执行且 2xx/4xx 契约通过。"""
        full = auth_runtime.load_schema()
        for operation_id in OPERATION_MAX_EXAMPLES:
            operation = next(op for op in iter_ok_operations(full) if operation_id_of(op) == operation_id)
            for case in draw_cases(operation, OPERATION_MAX_EXAMPLES[operation_id]):
                response = call_with_token(case, issue_admin_token()[0])
                assert response.status_code < 500, (operation_id, response.status_code, response.text)


class TestMustSucceedBaseline:
    """双守卫必然 2xx 基线：14 受保护 + 3 透传 = 17/17。"""

    def test_all_must_succeed_operations_return_2xx(self, auth_runtime: Any, admin_token: tuple[str, str]) -> None:
        """逐操作 1 例：受保护 14 项零非预期 401/403；透传 3 项 2xx。"""
        full = auth_runtime.load_schema()
        hits = 0
        for operation in iter_ok_operations(full):
            operation_id = operation_id_of(operation)
            if operation_id not in MUST_SUCCEED_PROTECTED and operation_id not in MUST_SUCCEED_PASSTHROUGH:
                continue
            for case in draw_cases(operation, 1):
                if operation_id in MUST_SUCCEED_PASSTHROUGH:
                    response = case.call_and_validate()
                else:
                    token = issue_admin_token()[0] if operation_id == "logout" else admin_token[0]
                    response = call_with_token(case, token)
                assert 200 <= response.status_code < 300, (operation_id, response.status_code, response.text)
                hits += 1
        assert hits == 17

    def test_without_token_protected_baseline_collapses(self, auth_runtime: Any) -> None:
        """反证：去掉令牌注入后 14 个受保护基线端点全部 401（0/14 命中 2xx）。"""
        full = auth_runtime.load_schema()
        successes = 0
        for operation in iter_ok_operations(full):
            if operation_id_of(operation) in MUST_SUCCEED_PROTECTED:
                for case in draw_cases(operation, 1):
                    from tests.contracts._schemathesis_runtime import ensure_case_headers

                    ensure_case_headers(case)
                    response = case.call()
                    successes += 200 <= response.status_code < 300
        assert successes == 0


class TestNativeNegative:
    """原生 Schemathesis Negative（11 个）：契约非法输入零漏网 2xx；拒绝码显式纳入 410。"""

    def test_native_negative_cases_are_rejected(
        self, auth_runtime: Any, admin_token: tuple[str, str], static_spec: dict[str, Any]
    ) -> None:
        """以 ``DataGenerationMethod.negative`` 生成变异体（固定种子）：契约非法用例全部被拒绝（零 2xx）；
        生成器在 ``additionalProperties`` 未约束对象上产出的「额外属性」变异体实为契约合法输入（2xx 正确），
        经 ``schema_violations`` 逐用例区分后计入 ``generator_false_positives``（非漏网）。"""
        from schemathesis.generation import GenerationConfig

        from tests.contracts._schemathesis_runtime import MAIN_SPEC_PATH, schema_violations

        loaded = schemathesis.from_path(
            MAIN_SPEC_PATH,
            app=auth_runtime.wrapped_app,
            validate_schema=True,
            data_generation_methods=[DataGenerationMethod.negative],
            generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False),
        )
        loaded = exclude_operations(loaded, (IMPLEMENTED_OPERATION_IDS | PENDING_OPERATION_IDS) - NATIVE_NEGATIVE_OPERATIONS)
        loaded.transport = auth_runtime.transport
        leaks: list[tuple[str, int, list[str], str]] = []
        generator_false_positives: list[str] = []
        seen: set[str] = set()
        for operation in iter_ok_operations(loaded):
            operation_id = operation_id_of(operation)
            seen.add(operation_id or "")
            for case in draw_cases(operation, _NEGATIVE_EXAMPLES):
                response = call_with_token(case, admin_token[0])
                if response.status_code < 300:
                    violations = schema_violations(static_spec, operation, case)
                    if violations:
                        leaks.append((operation_id or "?", response.status_code, violations[:3], str(case.body)[:200]))
                    else:
                        generator_false_positives.append(operation_id or "?")
                    continue
                assert response.status_code >= 400, (operation_id, response.status_code, response.text)
        assert seen == NATIVE_NEGATIVE_OPERATIONS
        assert leaks == [], f"Negative 漏网 2xx（契约非法输入被接受）: {leaks}"
        print(
            f"\n[negative] 契约合法的生成器误判样本 {len(generator_false_positives)} 例: "
            f"{sorted(set(generator_false_positives))}"
        )

    def test_schema_violations_classifier_self_check(self, auth_runtime: Any, static_spec: dict[str, Any]) -> None:
        """分类器自检：缺必填 / 超长判为违规，额外属性（``additionalProperties`` 未约束）判为合法——防止分类器静默失效."""
        from tests.contracts._schemathesis_runtime import schema_violations

        operation = next(op for op in iter_ok_operations(auth_runtime.load_schema()) if operation_id_of(op) == "createRole")
        assert schema_violations(static_spec, operation, operation.make_case(body={"description": "x"}, headers={}))
        assert schema_violations(static_spec, operation, operation.make_case(body={"name": "x" * 51}, headers={}))
        assert not schema_violations(
            static_spec, operation, operation.make_case(body={"name": "ops", "unexpected": 1}, headers={})
        )

    def test_negative_allowed_statuses_include_410(self) -> None:
        """原生 Negative 显式允许集纳入 410（分片续传整型路径参数负向变异可达处理器）。"""
        assert "410" in NEGATIVE_ALLOWED_STATUSES


class TestDeterministicNegativeBuckets:
    """B1 / B2 / B3 确定性负向用例（不盲关全局 negative_data_rejection）。"""

    def test_b1_invalid_query_rejected_with_400(self, auth_runtime: Any, admin_token: tuple[str, str]) -> None:
        """B1：零路径纯 query 操作以类型违规值调用 → 400 EXCEPTION_201。"""
        full = auth_runtime.load_schema()
        seen: set[str] = set()
        for operation in iter_ok_operations(full):
            operation_id = operation_id_of(operation)
            if operation_id not in B1_QUERY_ONLY_OPERATIONS:
                continue
            query = {param.name: _invalid_value_for(param) for param in operation.query}
            case = operation.make_case(query=query, headers={})
            response = call_with_token(case, admin_token[0])
            assert response.status_code == 400, (operation_id, response.status_code, response.text)
            seen.add(operation_id or "")
        assert seen == B1_QUERY_ONLY_OPERATIONS

    def test_b2_invalid_path_parameters_rejected(self, auth_runtime: Any, admin_token: tuple[str, str]) -> None:
        """B2：路径参数以非 UUID / 负数变异 → 24 返 400、2 返 404（无约束路径）。"""
        full = auth_runtime.load_schema()
        outcomes: dict[str, int] = {}
        for operation in iter_ok_operations(full):
            operation_id = operation_id_of(operation)
            if operation_id not in B2_PATH_PARAMETER_OPERATIONS:
                continue
            path_parameters = {param.name: _invalid_value_for(param) for param in operation.path_parameters}
            case = operation.make_case(path_parameters=path_parameters, headers={})
            response = call_with_token(case, admin_token[0])
            outcomes[operation_id or ""] = response.status_code
        assert set(outcomes) == B2_PATH_PARAMETER_OPERATIONS
        assert sorted(outcomes.values()).count(400) + sorted(outcomes.values()).count(404) == 26
        assert set(outcomes.values()) <= {400, 404}, outcomes

    def test_b3_zero_input_and_optional_logout_body(self, auth_runtime: Any, admin_token: tuple[str, str]) -> None:
        """B3：11 个零输入操作无可负向输入（归行为一致性层）；logout 可选 body 类型违规 → 400。"""
        full = auth_runtime.load_schema()
        zero_input = []
        for operation in iter_ok_operations(full):
            operation_id = operation_id_of(operation)
            if operation_id in B3_ZERO_INPUT_OPERATIONS and operation_id != "logout":
                zero_input.append(operation_id)
                assert not operation.query and not operation.path_parameters and not operation.body, operation_id
        assert set(zero_input) == B3_ZERO_INPUT_OPERATIONS - {"logout"}
        logout = next(op for op in iter_ok_operations(full) if operation_id_of(op) == "logout")
        assert logout.body
        case = logout.make_case(body={"refresh_token": 12345}, media_type="application/json", headers={})
        response = call_with_token(case, issue_admin_token()[0])
        assert response.status_code == 400, response.text


def _invalid_value_for(parameter: Any) -> Any:
    """按参数 schema 类型给出确定性违规值（integer → -1；boolean → 'not-bool'；uuid → 'not-a-uuid'；其余 → 嵌套对象）。"""
    schema = (getattr(parameter, "definition", None) or {}).get("schema") or {}
    declared = schema.get("type")
    if declared == "integer":
        return -1
    if isinstance(declared, list) and "integer" in declared:
        return -1
    if schema.get("format") == "uuid":
        return "not-a-uuid"
    return {"$nested": True}


class TestBehaviorConsistencyBodies:
    """400 / 401 / 403（role_routing + injection + metrics 来源网络）/ 411 / 413 / 429 / 500 响应体过 DomainErrorResponse。"""

    def _assert_domain_error(self, validator: Any, response: Any, code: str) -> dict[str, Any]:
        """断言状态体为统一错误体：``code`` 相符、头体 ``request_id`` 一致、通过 ``DomainErrorResponse`` 校验."""
        body: dict[str, Any] = response.json()
        assert body["error"]["code"] == code, response.text
        assert response.headers["X-Error-Code"] == code
        assert body["request_id"] == response.headers["X-Request-ID"]
        assert list(validator.iter_errors(body)) == [], body
        return body

    def test_validation_error_body(self, auth_runtime: Any, admin_token: tuple[str, str], static_spec: dict[str, Any]) -> None:
        """非法请求体 → 400 EXCEPTION_201."""
        response = auth_runtime.request(
            "POST", "/api/v1/roles", headers={"Authorization": f"Bearer {admin_token[0]}"}, json={"name": 12345}
        )
        assert response.status_code == 400, response.text
        self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_201")

    def test_unauthenticated_body(self, auth_runtime: Any, static_spec: dict[str, Any]) -> None:
        """未认证访问受保护操作 → 401 EXCEPTION_205 + WWW-Authenticate."""
        response = auth_runtime.request("GET", "/api/v1/roles")
        assert response.status_code == 401, response.text
        assert response.headers["WWW-Authenticate"] == "Bearer"
        self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_205")

    def test_role_routing_forbidden_body(self, auth_runtime: Any, static_spec: dict[str, Any]) -> None:
        """非 admin 令牌访问 admin 路由（``/audit/*`` 全方法受 admin 限制）→ 403 EXCEPTION_204（stage=role_routing）."""
        import uuid

        from src.infrastructure.config.auth import load_auth_config
        from src.infrastructure.security.jwt_service import JWTService

        token = JWTService(load_auth_config()).create_access_token(
            user_id=uuid.uuid4(), username="contract-analyst", roles=["analyst"]
        )
        response = auth_runtime.request("GET", "/api/v1/audit/logs", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 403, response.text
        body = self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_204")
        assert body["error"]["context"].get("stage") == "role_routing"

    def test_injection_forbidden_body(
        self, auth_runtime: Any, admin_token: tuple[str, str], static_spec: dict[str, Any]
    ) -> None:
        """网关注入检测 → 403 EXCEPTION_503（证据不外泄到响应体）."""
        response = auth_runtime.request(
            "GET",
            "/api/v1/roles",
            headers={"Authorization": f"Bearer {admin_token[0]}"},
            params={"q": "1 UNION SELECT pg_sleep(10)--"},
        )
        assert response.status_code == 403, response.text
        self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_503")
        assert "UNION" not in response.text

    def test_metrics_source_network_forbidden_body(self, static_spec: dict[str, Any]) -> None:
        """默认白名单（不含 198.18/15）下来源访问 metrics → 403 EXCEPTION_204（stage=metrics_source_network）。"""
        with contract_runtime(metrics_networks="127.0.0.0/8") as isolated:
            response = isolated.request("GET", "/api/v1/system/metrics")
        assert response.status_code == 403, response.text
        body = self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_204")
        assert body["error"]["context"].get("stage") == "metrics_source_network"

    def test_length_required_body(self, auth_runtime: Any, admin_token: tuple[str, str], static_spec: dict[str, Any]) -> None:
        """Transfer-Encoding 分块请求体 → 411 EXCEPTION_505."""
        response = auth_runtime.request(
            "POST",
            "/api/v1/roles",
            headers={"Authorization": f"Bearer {admin_token[0]}", "Transfer-Encoding": "chunked"},
            data=b"",
        )
        assert response.status_code == 411, response.text
        self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_505")

    def test_payload_too_large_body(self, admin_token: tuple[str, str], static_spec: dict[str, Any]) -> None:
        """超出请求体上限 → 413 EXCEPTION_504（独立小上限实例：``GATEWAY_MAX_BODY_BYTES=16``）。"""
        with contract_runtime(rate_limits={"GATEWAY_MAX_BODY_BYTES": "16"}) as small:
            response = small.request(
                "POST",
                "/api/v1/roles",
                headers={"Authorization": f"Bearer {admin_token[0]}"},
                data=b"x" * 64,
            )
        assert response.status_code == 413, response.text
        self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_504")

    def test_rate_limit_body(self, static_spec: dict[str, Any]) -> None:
        """独立小桶实例超限 → 429 EXCEPTION_501 + Retry-After + X-RateLimit-*."""
        with contract_runtime(rate_limits=TINY_RATE_LIMITS) as small:
            for _ in range(3):
                response = small.request("POST", "/api/v1/auth/login", json={"username": "probe", "password": "x"})
        assert response.status_code == 429, response.text
        body = self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_501")
        assert int(response.headers["Retry-After"]) >= 1
        for header in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"):
            assert header in response.headers
        assert {"tier", "limit", "retry_after", "reset_at"} <= set(body["error"]["context"])

    def test_internal_error_body(self, auth_runtime: Any, static_spec: dict[str, Any]) -> None:
        """探针应用（``raise_server_exceptions=False``）路由抛非领域异常 → 统一异常处理器渲染 500 EXCEPTION_999
        （``context = {}``），头体 ``request_id`` 一致；网关自身的 500 兜底分支由 ``TestGatewayRejectionRendering`` 承载."""
        from fastapi import FastAPI
        from starlette_testclient import TestClient

        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware
        from tests.contracts._schemathesis_runtime import no_lifespan_asgi

        probe = FastAPI()
        probe.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(probe)

        @probe.get("/api/v1/probe-500")
        def _probe() -> dict[str, str]:
            raise RuntimeError("boom")

        with TestClient(
            no_lifespan_asgi(probe, auth_runtime.peer_ip), raise_server_exceptions=False, base_url="http://testserver"
        ) as client:
            response = client.get("/api/v1/probe-500", headers={"X-Request-ID": "contract-500-probe"})
        assert response.status_code == 500
        body = self._assert_domain_error(domain_error_validator(static_spec), response, "EXCEPTION_999")
        assert body["error"]["context"] == {}
        assert body["request_id"] == "contract-500-probe"
