"""Story 7-3 — 网关准入决策服务（APISecurityServiceImpl）单元测试。

替身：AsyncMock(spec=RateLimiterPort)、AsyncMock(spec=InjectionDetectorPort)、可编程的 authenticate、
直构的 GatewayConfig。阶段顺序以可观察副作用锁定：纯计算的校验与检测先于任何存储往返；
匿名层限流先于认证；认证在用户层限流之前；角色路由在最后。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest

from src.domain.exceptions import (
    AuthenticationError,
    DomainError,
    GatewayInjectionDetectedError,
    GatewayLengthRequiredError,
    GatewayMalformedRequestError,
    GatewayPayloadTooLargeError,
    GatewayRateLimitedError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)
from src.domain.ports.injection_detector import InjectionDetectorPort
from src.domain.ports.rate_limiter import RateLimiterPort
from src.domain.value_objects.api_security_result import InjectionDetectionResult, RateLimitResult
from src.domain.value_objects.gateway_request import GatewayRequest
from src.domain.value_objects.token_payload import TokenPayload
from src.infrastructure.config.gateway import GatewayConfig

_INSIDER = "10.0.0.7"
_OUTSIDER = "198.18.0.7"
_NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _config(**overrides: Any) -> GatewayConfig:
    """直构网关配置（缺省取模块缺省值）."""
    return GatewayConfig(**overrides)


def _principal(*roles: str) -> TokenPayload:
    """构造已认证主体."""
    return TokenPayload(user_id=uuid.uuid4(), username="alice", roles=roles, exp=_NOW + timedelta(hours=1))


def _allow(remaining: int = 5, limit: int = 10) -> RateLimitResult:
    """放行的限流结果."""
    return RateLimitResult(allowed=True, remaining=remaining, limit=limit, reset_at="2026-01-01T00:01:00+00:00")


def _reject(limit: int = 10) -> RateLimitResult:
    """拒绝的限流结果."""
    return RateLimitResult(allowed=False, remaining=0, limit=limit, reset_at="2026-01-01T00:01:00+00:00", retry_after_seconds=7)


def _request(
    method: str,
    path: str,
    *,
    raw_path: str | None = None,
    client_ip: str = _INSIDER,
    **overrides: Any,
) -> GatewayRequest:
    """构造网关请求（缺省带可解析的声明长度；raw_path 缺省与 path 相同）."""
    fields: dict[str, Any] = {
        "method": method,
        "raw_path": raw_path if raw_path is not None else path,
        "path": path,
        "client_ip": client_ip,
        "content_length": 10,
    }
    fields.update(overrides)
    return GatewayRequest(**fields)


class _Harness:
    """服务替身与可观察副作用的集合."""

    def __init__(self, *, config: GatewayConfig | None = None, principal: TokenPayload | None = None) -> None:
        self.rate_limiter = AsyncMock(spec=RateLimiterPort)
        self.rate_limiter.acquire.return_value = _allow()
        self.injection_detector = AsyncMock(spec=InjectionDetectorPort)
        self.injection_detector.inspect.return_value = InjectionDetectionResult()
        self.config = config or _config()
        self._principal = principal if principal is not None else _principal("user")
        self.authenticate_calls: list[str] = []
        self._error: AuthenticationError | None = None

    def service(self) -> Any:
        """构造被测服务."""
        from src.infrastructure.security.api_security_service_impl import APISecurityServiceImpl

        return APISecurityServiceImpl(
            rate_limiter=self.rate_limiter,
            injection_detector=self.injection_detector,
            config=self.config,
        )

    def raising(self, error: AuthenticationError) -> "_Harness":
        """让 authenticate 抛出给定异常对象."""
        self._error = error
        return self

    async def authenticate(self, token: str) -> TokenPayload:
        """记录调用并返回主体（或抛出预设异常）."""
        self.authenticate_calls.append(token)
        if self._error is not None:
            raise self._error
        return self._principal


def _authenticated_request(path: str = "/api/v1/auth/me", method: str = "GET") -> GatewayRequest:
    """带令牌的请求."""
    return _request(method, path, token="tok")


class TestStageOrder:
    """八阶段顺序：以可观察副作用锁定."""

    async def test_pure_checks_precede_every_store_roundtrip(self) -> None:
        """路径不规范、体量超限、分块与注入命中四种拒绝都不触达限流器与认证（注入命中只触达检测器）."""
        rejection_types = (
            GatewayMalformedRequestError,
            GatewayLengthRequiredError,
            GatewayPayloadTooLargeError,
            GatewayInjectionDetectedError,
        )
        cases = {
            "path": _request("GET", "/api/v1/%zz"),
            "body": _request("POST", "/api/v1/strategies", content_length=_config().max_body_bytes + 1),
            "chunked": _request("POST", "/api/v1/documents", chunked=True),
            "injection": _request("GET", "/api/v1/search", inspection_targets=("<script>",)),
        }
        for name, request in cases.items():
            harness = _Harness()
            if name == "injection":
                harness.injection_detector.inspect.return_value = InjectionDetectionResult(detected=True)
            with pytest.raises(rejection_types):
                await harness.service().evaluate(request, harness.authenticate)
            harness.rate_limiter.acquire.assert_not_awaited()
            assert harness.authenticate_calls == [], name

    async def test_anonymous_rate_limit_precedes_authentication(self) -> None:
        """匿名层限流拒绝时认证回调未被调用."""
        harness = _Harness()
        harness.rate_limiter.acquire.return_value = _reject()
        with pytest.raises(GatewayRateLimitedError):
            await harness.service().evaluate(_authenticated_request(), harness.authenticate)
        assert harness.authenticate_calls == []
        assert harness.rate_limiter.acquire.await_count == 1

    async def test_authentication_precedes_user_tier_and_authentication_error_propagates(self) -> None:
        """认证失败：异常对象原样上抛（同一性），用户层限流未发生——只一次匿名层往返."""
        error = AuthenticationError("bad token")
        harness = _Harness().raising(error)
        with pytest.raises(AuthenticationError) as exc_info:
            await harness.service().evaluate(_authenticated_request(), harness.authenticate)
        assert exc_info.value is error
        assert harness.authenticate_calls == ["tok"]
        assert harness.rate_limiter.acquire.await_count == 1

    async def test_authenticated_request_makes_two_roundtrips_and_one_authentication(self) -> None:
        """已认证请求：匿名层 + 用户层两次往返，authenticate 恰调用一次且以令牌串为实参."""
        harness = _Harness()
        decision = await harness.service().evaluate(_authenticated_request(), harness.authenticate)
        assert harness.rate_limiter.acquire.await_count == 2
        assert harness.authenticate_calls == ["tok"]
        assert decision.principal is harness._principal
        assert decision.rate is harness.rate_limiter.acquire.return_value
        assert decision.rule_id == "default"

    async def test_role_routing_comes_last(self) -> None:
        """角色不足时匿名层与用户层往返都已完成、认证已发生，再以 403 拒绝."""
        harness = _Harness(principal=_principal("user"))
        with pytest.raises(PermissionDeniedError) as exc_info:
            await harness.service().evaluate(_authenticated_request("/api/v1/audit/logs"), harness.authenticate)
        assert exc_info.value.code == "EXCEPTION_204"
        assert exc_info.value.context == {"stage": "role_routing"}
        assert harness.rate_limiter.acquire.await_count == 2
        assert harness.authenticate_calls == ["tok"]


class TestPassthroughRules:
    """透传只表示路由不要求认证."""

    @pytest.mark.parametrize("path", ["/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout", "/docs"])
    async def test_passthrough_skips_authentication_but_not_other_stages(self, path: str) -> None:
        """透传路由不调用 authenticate，仍做路径规范性、请求体上限、注入检测与匿名层限流."""
        harness = _Harness()
        decision = await harness.service().evaluate(_request("POST" if "auth" in path else "GET", path), harness.authenticate)
        assert harness.authenticate_calls == []
        harness.injection_detector.inspect.assert_awaited_once()
        assert harness.rate_limiter.acquire.await_count == 1
        assert decision.principal is None
        assert decision.rule_id in {"auth-login", "auth-logout", "docs"}

    async def test_passthrough_rejects_injection(self) -> None:
        """登录请求命中注入特征 → 403（透传不豁免注入检测）."""
        harness = _Harness()
        harness.injection_detector.inspect.return_value = InjectionDetectionResult(detected=True)
        with pytest.raises(GatewayInjectionDetectedError):
            await harness.service().evaluate(
                _request("POST", "/api/v1/auth/login", inspection_targets=("$(id)",)), harness.authenticate
            )
        assert harness.authenticate_calls == []

    async def test_passthrough_rejects_malformed_path(self) -> None:
        """登录请求路径不规范 → 400（透传不豁免路径规范性）."""
        harness = _Harness()
        with pytest.raises(GatewayMalformedRequestError):
            await harness.service().evaluate(_request("POST", "/api/v1/auth/%zzlogin"), harness.authenticate)
        assert harness.authenticate_calls == []

    async def test_passthrough_rejects_chunked_body(self) -> None:
        """登录请求分块 → 411（透传不豁免请求体上限）."""
        harness = _Harness()
        with pytest.raises(GatewayLengthRequiredError):
            await harness.service().evaluate(_request("POST", "/api/v1/auth/login", chunked=True), harness.authenticate)
        assert harness.authenticate_calls == []

    async def test_passthrough_is_rate_limited(self) -> None:
        """登录请求匿名层限流拒绝 → 429（透传不豁免匿名层限流）."""
        harness = _Harness()
        harness.rate_limiter.acquire.return_value = _reject()
        with pytest.raises(GatewayRateLimitedError):
            await harness.service().evaluate(_request("POST", "/api/v1/auth/login"), harness.authenticate)
        assert harness.authenticate_calls == []

    @pytest.mark.parametrize("path", ["/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout"])
    async def test_passthrough_with_token_never_authenticates(self, path: str) -> None:
        """认证端点自带令牌也不做认证判定（令牌由端点自身处理，无效令牌不产生 401）."""
        harness = _Harness()
        decision = await harness.service().evaluate(_request("POST", path, token="tok"), harness.authenticate)
        assert harness.authenticate_calls == []
        assert decision.principal is None


class TestExemptRules:
    """健康与指标规则豁免除路由策略判定外的全部阶段."""

    async def test_health_touches_no_foundation_port(self) -> None:
        """健康检查：不触达检测器、限流器与认证；decision 的 principal 与 rate 皆为 None."""
        harness = _Harness()
        decision = await harness.service().evaluate(_request("GET", "/api/v1/system/health"), harness.authenticate)
        assert decision.rule_id == "health"
        assert decision.principal is None
        assert decision.rate is None
        harness.injection_detector.inspect.assert_not_called()
        harness.rate_limiter.acquire.assert_not_called()
        assert harness.authenticate_calls == []

    async def test_health_exempt_even_with_hostile_input(self) -> None:
        """健康检查豁免路径规范性、请求体上限与注入检测."""
        harness = _Harness()
        decision = await harness.service().evaluate(
            _request("GET", "/api/v1/system/health", chunked=True, inspection_targets=("<script>",)),
            harness.authenticate,
        )
        assert decision.rule_id == "health"

    async def test_metrics_from_intranet_is_exempt(self) -> None:
        """指标端点内网来源：透传且豁免全部阶段."""
        harness = _Harness()
        decision = await harness.service().evaluate(
            _request("GET", "/api/v1/system/metrics", client_ip="192.168.1.9"), harness.authenticate
        )
        assert decision.rule_id == "metrics"
        assert decision.rate is None
        harness.rate_limiter.acquire.assert_not_called()
        assert harness.authenticate_calls == []


class TestValidationStages:
    """各阶段的拒绝码与 context."""

    @pytest.mark.parametrize(
        ("gateway_request", "expected_type", "stage"),
        [
            (_request("GET", "/api/v1/%zz"), GatewayMalformedRequestError, "path_validation"),
            (_request("GET", "/api/v1/x/../y"), GatewayMalformedRequestError, "path_validation"),
            (_request("GET", "/api/v1/x\x00y", raw_path="/api/v1/x%00y"), GatewayMalformedRequestError, "path_validation"),
            (_request("GET", "/api/v1/" + "a" * 3000), GatewayMalformedRequestError, "path_validation"),
            (_request("POST", "/api/v1/documents", chunked=True), GatewayLengthRequiredError, "body_size_limit"),
            (
                _request("POST", "/api/v1/documents", content_length=None, chunked=True),
                GatewayLengthRequiredError,
                "body_size_limit",
            ),
            (
                _request("POST", "/api/v1/strategies", content_length=_config().max_body_bytes + 1),
                GatewayPayloadTooLargeError,
                "body_size_limit",
            ),
            (
                _request("GET", "/api/v1/search", inspection_targets=("<script>",)),
                GatewayInjectionDetectedError,
                "injection_detection",
            ),
        ],
    )
    async def test_rejection_code_and_stage(
        self, gateway_request: GatewayRequest, expected_type: type[DomainError], stage: str
    ) -> None:
        """路径不规范 502 / 分块 505 / 超限 504 / 注入 503，context.stage 逐类正确."""
        harness = _Harness()
        if expected_type is GatewayInjectionDetectedError:
            harness.injection_detector.inspect.return_value = InjectionDetectionResult(detected=True)
        with pytest.raises(expected_type) as exc_info:
            await harness.service().evaluate(gateway_request, harness.authenticate)
        assert exc_info.value.context["stage"] == stage
        assert exc_info.value.context.keys() == ({"stage", "limit"} if "body_size" in stage else {"stage"})

    async def test_length_required_wins_over_payload_too_large(self) -> None:
        """分块与超限同时出现时 411 在先."""
        harness = _Harness()
        with pytest.raises(GatewayLengthRequiredError):
            await harness.service().evaluate(
                _request("POST", "/api/v1/documents", chunked=True, content_length=_config().max_body_bytes + 1),
                harness.authenticate,
            )

    async def test_body_limit_uses_route_tier(self) -> None:
        """上传路由的上限取上传层（标准层上限对它不生效）."""
        harness = _Harness()
        size = _config().max_body_bytes + 1
        decision = await harness.service().evaluate(
            _request("POST", "/api/v1/documents", token="tok", content_length=size), harness.authenticate
        )
        assert decision.rule_id == "document-upload"
        harness2 = _Harness()
        with pytest.raises(GatewayPayloadTooLargeError) as exc_info:
            await harness2.service().evaluate(
                _request("PUT", "/api/v1/documents/chunked/x", token="tok", content_length=_config().max_body_bytes_upload + 1),
                harness2.authenticate,
            )
        assert exc_info.value.context["limit"] == _config().max_body_bytes_upload

    async def test_rejection_carries_only_stage(self) -> None:
        """路径不规范的拒绝响应 context 只含 stage（命中细节不外泄）."""
        harness = _Harness()
        with pytest.raises(GatewayMalformedRequestError) as exc_info:
            await harness.service().evaluate(_request("GET", "/api/v1/%zz"), harness.authenticate)
        assert dict(exc_info.value.context) == {"stage": "path_validation"}


class TestInjectionEvidence:
    """注入命中：特征标识与证据随异常带出（只进日志）."""

    async def test_hit_carries_rule_and_redacted_evidence(self) -> None:
        """rule 取检测结果的特征标识；证据经 URL 敏感参数脱敏；context 仍只有 stage."""
        harness = _Harness()
        harness.injection_detector.inspect.return_value = InjectionDetectionResult(
            detected=True,
            injection_type="sql",
            rule="sql/union_select",
            original_input="q=x' UNION SELECT 1--&api_key=abc123",
        )
        with pytest.raises(GatewayInjectionDetectedError) as exc_info:
            await harness.service().evaluate(_authenticated_request("/api/v1/search"), harness.authenticate)
        error = exc_info.value
        assert error.rule == "sql/union_select"
        assert error.evidence == "q=x' UNION SELECT 1--&api_key=***REDACTED***"
        assert dict(error.context) == {"stage": "injection_detection"}

    async def test_hit_without_rule_falls_back_to_category(self) -> None:
        """检测结果不带特征标识时 rule 回落为注入类别（日志字段不为空）."""
        harness = _Harness()
        harness.injection_detector.inspect.return_value = InjectionDetectionResult(detected=True, injection_type="xss")
        with pytest.raises(GatewayInjectionDetectedError) as exc_info:
            await harness.service().evaluate(_authenticated_request("/api/v1/search"), harness.authenticate)
        assert exc_info.value.rule == "xss"
        assert exc_info.value.evidence == ""

    @pytest.mark.parametrize(
        ("evidence", "expected"),
        [
            ("api_key=v-SECRET-777&q=<script>alert(1)</script>", "api_key=***REDACTED***&q=<script>alert(1)</script>"),
            ("access_token=v-TOKEN&q=' or 1=1", "access_token=***REDACTED***&q=' or 1=1"),
            ("refresh_token=v-REFRESH&sig=v-SIG&q=x", "refresh_token=***REDACTED***&sig=***REDACTED***&q=x"),
        ],
        ids=["first-param", "access-token", "refresh-and-signature"],
    )
    async def test_credentials_in_evidence_are_redacted(self, evidence: str, expected: str) -> None:
        """证据里的凭据类参数全部脱敏——查询串检视目标没有前导 `?`，首个参数靠行首形态识别."""
        harness = _Harness()
        harness.injection_detector.inspect.return_value = InjectionDetectionResult(
            detected=True, injection_type="sql", rule="sql/tautology", original_input=evidence
        )
        with pytest.raises(GatewayInjectionDetectedError) as exc_info:
            await harness.service().evaluate(_authenticated_request("/api/v1/search"), harness.authenticate)
        assert exc_info.value.evidence == expected


class TestAuthenticationAndRoles:
    """认证恰一次、异常透传、角色路由与缺省规则."""

    async def test_missing_token_on_protected_route_is_rejected_by_authenticator(self) -> None:
        """受保护路由无令牌：authenticate 以空串被调用恰一次，其抛出的异常原样上抛."""
        error = AuthenticationError("missing token")
        harness = _Harness().raising(error)
        with pytest.raises(AuthenticationError) as exc_info:
            await harness.service().evaluate(_request("GET", "/api/v1/auth/me"), harness.authenticate)
        assert exc_info.value is error
        assert harness.authenticate_calls == [""]

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/audit/logs"),
            ("DELETE", "/api/v1/audit/logs/1"),
            ("POST", "/api/v1/roles"),
            ("PUT", "/api/v1/roles/1"),
            ("DELETE", "/api/v1/roles/1/permissions/9"),
        ],
    )
    async def test_admin_routes_reject_non_admin(self, method: str, path: str) -> None:
        """admin 规则对无 admin 角色的已认证用户 403，context 不含角色清单与规则细节."""
        harness = _Harness(principal=_principal("user", "auditor"))
        with pytest.raises(PermissionDeniedError) as exc_info:
            await harness.service().evaluate(_request(method, path, token="tok"), harness.authenticate)
        assert exc_info.value.context == {"stage": "role_routing"}

    async def test_admin_route_admits_admin(self) -> None:
        """admin 用户访问审计路径放行."""
        harness = _Harness(principal=_principal("admin"))
        decision = await harness.service().evaluate(_request("GET", "/api/v1/audit/logs", token="tok"), harness.authenticate)
        assert decision.rule_id == "admin-audit"
        assert decision.principal is harness._principal

    async def test_role_read_route_requires_no_admin(self) -> None:
        """角色读端点仅认证：普通用户放行并落入缺省规则."""
        harness = _Harness(principal=_principal("user"))
        decision = await harness.service().evaluate(_request("GET", "/api/v1/roles", token="tok"), harness.authenticate)
        assert decision.rule_id == "default"

    async def test_unknown_path_requires_authentication(self) -> None:
        """缺省规则对未知路径要求认证：无令牌 → 认证异常."""
        error = AuthenticationError("missing token")
        harness = _Harness().raising(error)
        with pytest.raises(AuthenticationError):
            await harness.service().evaluate(_request("GET", "/api/v1/nope"), harness.authenticate)

    async def test_percent_encoded_path_matches_decoded_route(self) -> None:
        """匹配输入是解码后的路径：raw_path 为百分号编码形态的审计路径命中 admin-audit."""
        harness = _Harness(principal=_principal("user"))
        with pytest.raises(PermissionDeniedError):
            await harness.service().evaluate(
                _request("GET", "/api/v1/audit/x", raw_path="/api/v1/%61udit/x", token="tok"), harness.authenticate
            )
        harness2 = _Harness(principal=_principal("admin"))
        decision = await harness2.service().evaluate(
            _request("GET", "/api/v1/audit/x", raw_path="/api/v1/%61udit/x", token="tok"), harness2.authenticate
        )
        assert decision.rule_id == "admin-audit"


class TestTieredRateLimit:
    """五档逻辑桶：键形态、配额取值与 decision.rate 的读法."""

    def _acquire_args(self, harness: _Harness, index: int) -> tuple[Any, Any]:
        """取第 index 次限流调用的 (bucket_key, policy) 实参."""
        call = harness.rate_limiter.acquire.await_args_list[index]
        return call.args[0], call.args[1]

    def _expected_key(self, tier_identity: str) -> str:
        """经 build_key 拼装的期望键."""
        from src.infrastructure.storage.redis.key_builder import build_key

        return build_key("gateway_ratelimit", tier_identity)

    async def test_login_consumes_only_auth_endpoint_tier(self) -> None:
        """登录与刷新只消耗认证端点层桶（auth:<地址>），配额取认证端点层数值，且不消耗 IP 层."""
        config = _config(auth_requests_per_minute=30, auth_burst=9, ip_requests_per_minute=600, ip_burst=200)
        harness = _Harness(config=config)
        for path in ("/api/v1/auth/login", "/api/v1/auth/refresh"):
            harness.rate_limiter.acquire.reset_mock()
            await harness.service().evaluate(_request("POST", path), harness.authenticate)
            assert harness.rate_limiter.acquire.await_count == 1
            key, policy = self._acquire_args(harness, 0)
            assert key == self._expected_key(f"auth:{_INSIDER}")
            assert policy.capacity == 9
            assert policy.refill_tokens_per_second == pytest.approx(30 / 60)

    async def test_logout_and_docs_consume_ip_tier(self) -> None:
        """登出与文档路由消耗 IP 层桶（ip:<地址>），配额取 IP 层数值."""
        harness = _Harness(config=_config(ip_requests_per_minute=600, ip_burst=200))
        for method, path in (("POST", "/api/v1/auth/logout"), ("GET", "/docs")):
            harness.rate_limiter.acquire.reset_mock()
            await harness.service().evaluate(_request(method, path), harness.authenticate)
            key, policy = self._acquire_args(harness, 0)
            assert key == self._expected_key(f"ip:{_INSIDER}")
            assert policy.capacity == 200
            assert policy.refill_tokens_per_second == pytest.approx(600 / 60)

    async def test_standard_route_consumes_ip_then_user_tier(self) -> None:
        """一般已认证路由：匿名层 ip:<地址>（IP 层配额）→ 用户层 user:<用户标识>（标准档配额）."""
        harness = _Harness(
            config=_config(ip_requests_per_minute=600, ip_burst=200, user_requests_per_minute=300, user_burst=100)
        )
        principal = harness._principal
        await harness.service().evaluate(_authenticated_request("/api/v1/strategies"), harness.authenticate)
        first_key, first_policy = self._acquire_args(harness, 0)
        second_key, second_policy = self._acquire_args(harness, 1)
        assert first_key == self._expected_key(f"ip:{_INSIDER}")
        assert (first_policy.capacity, first_policy.refill_tokens_per_second) == (200, pytest.approx(10))
        assert second_key == self._expected_key(f"user:{principal.user_id}")
        assert (second_policy.capacity, second_policy.refill_tokens_per_second) == (100, pytest.approx(5))

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("POST", "/api/v1/documents"),
            ("POST", "/api/v1/archive/archive"),
            ("POST", "/api/v1/documents/batch"),
        ],
    )
    async def test_single_upload_batch_and_archive_take_standard_tier(self, method: str, path: str) -> None:
        """单文件上传、批量与归档是最重的单请求操作：取标准档（请求体上限层级不变）."""
        harness = _Harness(config=_config(user_burst=100, user_upload_burst=400))
        await harness.service().evaluate(_request(method, path, token="tok", content_length=10), harness.authenticate)
        _, user_policy = self._acquire_args(harness, 1)
        assert user_policy.capacity == 100
        assert harness.rate_limiter.acquire.await_count == 2

    async def test_chunked_upload_takes_upload_tier_for_both_layers(self) -> None:
        """分片上传：匿名层 ip_upload:<地址> 与用户层 user_upload:<用户标识> 都取上传档配额."""
        harness = _Harness(
            config=_config(ip_burst=200, user_burst=100, user_upload_requests_per_minute=1200, user_upload_burst=400)
        )
        principal = harness._principal
        await harness.service().evaluate(_request("PUT", "/api/v1/documents/chunked/init", token="tok"), harness.authenticate)
        first_key, first_policy = self._acquire_args(harness, 0)
        second_key, second_policy = self._acquire_args(harness, 1)
        assert first_key == self._expected_key(f"ip_upload:{_INSIDER}")
        assert second_key == self._expected_key(f"user_upload:{principal.user_id}")
        for policy in (first_policy, second_policy):
            assert policy.capacity == 400
            assert policy.refill_tokens_per_second == pytest.approx(1200 / 60)

    async def test_ipv6_client_is_keyed_by_prefix_64(self) -> None:
        """IPv6 客户端按 /64 网络地址入键（小写压缩形态）."""
        harness = _Harness()
        await harness.service().evaluate(
            _request("GET", "/api/v1/auth/me", client_ip="2001:DB8:1:2:ABCD::1", token="tok"), harness.authenticate
        )
        key, _ = self._acquire_args(harness, 0)
        assert key == self._expected_key("ip:2001:db8:1:2::")

    async def test_ipv4_mapped_ipv6_is_normalized_to_ipv4(self) -> None:
        """IPv4 映射的 IPv6 地址归一为 IPv4 后入键."""
        harness = _Harness()
        await harness.service().evaluate(
            _request("GET", "/api/v1/auth/me", client_ip="::ffff:10.0.0.7", token="tok"), harness.authenticate
        )
        key, _ = self._acquire_args(harness, 0)
        assert key == self._expected_key(f"ip:{_INSIDER}")

    async def test_user_tier_key_is_shared_across_source_addresses(self) -> None:
        """同一用户自两个来源地址请求：用户层桶键相同（按 principal.user_id，与客户端地址无关）."""
        harness = _Harness()
        await harness.service().evaluate(_authenticated_request("/api/v1/strategies"), harness.authenticate)
        await harness.service().evaluate(
            _request("GET", "/api/v1/strategies", client_ip="10.0.0.8", token="tok"), harness.authenticate
        )
        keys = [call.args[0] for call in harness.rate_limiter.acquire.await_args_list]
        assert keys[1] == keys[3] == self._expected_key(f"user:{harness._principal.user_id}")
        assert keys[0] != keys[2]

    async def test_rejection_context_carries_tier_limit_retry_after_and_reset_at(self) -> None:
        """限流拒绝：context 含 tier（取被拒的那一层）、limit、retry_after、reset_at."""
        harness = _Harness()
        harness.rate_limiter.acquire.side_effect = [_allow(remaining=0), _reject(limit=100)]
        with pytest.raises(GatewayRateLimitedError) as exc_info:
            await harness.service().evaluate(_authenticated_request("/api/v1/strategies"), harness.authenticate)
        assert exc_info.value.code == "EXCEPTION_501"
        assert exc_info.value.context == {
            "tier": "user",
            "limit": 100,
            "retry_after": 7,
            "reset_at": "2026-01-01T00:01:00+00:00",
        }

    async def test_anonymous_rejection_reports_ip_tier(self) -> None:
        """匿名层被拒时 tier 为 ip，且认证未发生."""
        harness = _Harness()
        harness.rate_limiter.acquire.return_value = _reject(limit=200)
        with pytest.raises(GatewayRateLimitedError) as exc_info:
            await harness.service().evaluate(_authenticated_request(), harness.authenticate)
        assert exc_info.value.context["tier"] == "ip"
        assert harness.authenticate_calls == []

    async def test_decision_rate_reads_user_tier_when_authenticated(self) -> None:
        """已认证请求的 decision.rate 取用户层结果（第二次往返），未认证取匿名层结果."""
        harness = _Harness()
        user_result = _allow(remaining=1)
        harness.rate_limiter.acquire.side_effect = [_allow(remaining=9), user_result]
        decision = await harness.service().evaluate(_authenticated_request(), harness.authenticate)
        assert decision.rate is user_result

    async def test_decision_rate_reads_anonymous_tier_when_passthrough(self) -> None:
        """透传请求的 decision.rate 取匿名层结果."""
        harness = _Harness()
        anonymous = _allow(remaining=3)
        harness.rate_limiter.acquire.return_value = anonymous
        decision = await harness.service().evaluate(_request("POST", "/api/v1/auth/logout"), harness.authenticate)
        assert decision.rate is anonymous


class TestStorageFailure:
    """限流存储不可达：fail-closed."""

    async def test_rate_limiter_exception_becomes_service_unavailable(self) -> None:
        """限流器抛连接异常 → ServiceUnavailableError（303），context.component=rate_limiter_store，原异常为 cause."""
        cause = ConnectionError("redis down")
        harness = _Harness()
        harness.rate_limiter.acquire.side_effect = cause
        with pytest.raises(ServiceUnavailableError) as exc_info:
            await harness.service().evaluate(_authenticated_request(), harness.authenticate)
        assert exc_info.value.code == "EXCEPTION_303"
        assert exc_info.value.context == {"component": "rate_limiter_store"}
        assert exc_info.value.cause is cause
        assert harness.authenticate_calls == []

    async def test_storage_failure_never_admits(self) -> None:
        """存储不可达的请求不得放行（受保护路径与透传路径都拒绝）."""
        harness = _Harness()
        harness.rate_limiter.acquire.side_effect = TimeoutError("slow")
        for request in (_authenticated_request(), _request("POST", "/api/v1/auth/login")):
            with pytest.raises(ServiceUnavailableError):
                await harness.service().evaluate(request, harness.authenticate)

    async def test_exempt_routes_do_not_depend_on_rate_limiter_store(self) -> None:
        """健康检查与指标端点不依赖限流存储：存储故障期间仍放行."""
        harness = _Harness()
        harness.rate_limiter.acquire.side_effect = ConnectionError("redis down")
        for path in ("/api/v1/system/health", "/api/v1/system/metrics"):
            decision = await harness.service().evaluate(_request("GET", path), harness.authenticate)
            assert decision.rate is None


class TestMetricsSourceNetwork:
    """指标端点限来源网络."""

    @pytest.mark.parametrize(
        "source",
        [
            "127.0.0.1",
            "::1",
            "10.0.0.7",
            "172.16.5.5",
            "172.31.255.254",
            "192.168.1.9",
        ],
    )
    async def test_allowed_networks_are_passed_through(self, source: str) -> None:
        """回环与三个私有网段来源透传（豁免全部阶段）."""
        harness = _Harness()
        decision = await harness.service().evaluate(
            _request("GET", "/api/v1/system/metrics", client_ip=source), harness.authenticate
        )
        assert decision.rule_id == "metrics"
        harness.rate_limiter.acquire.assert_not_awaited()

    @pytest.mark.parametrize(
        "source",
        [
            "198.18.0.7",
            "198.19.255.254",
            "192.0.2.1",
            "198.51.100.1",
            "203.0.113.1",
            "8.8.8.8",
            "2001:db8::1",
            "0.0.0.0",
        ],
    )
    async def test_other_sources_are_forbidden(self, source: str) -> None:
        """基准保留段、文档保留段、公网与 0.0.0.0 来源 → 403，context.stage=metrics_source_network."""
        harness = _Harness()
        with pytest.raises(PermissionDeniedError) as exc_info:
            await harness.service().evaluate(_request("GET", "/api/v1/system/metrics", client_ip=source), harness.authenticate)
        assert exc_info.value.code == "EXCEPTION_204"
        assert exc_info.value.context == {"stage": "metrics_source_network"}
        harness.rate_limiter.acquire.assert_not_awaited()
        assert harness.authenticate_calls == []

    async def test_allowed_networks_are_configurable(self) -> None:
        """来源网络按配置的 CIDR 列表逐项包含判断（不使用 ipaddress 的聚合属性）."""
        import ipaddress

        harness = _Harness(
            config=_config(metrics_allowed_networks=(ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("::1")))
        )
        decision = await harness.service().evaluate(
            _request("GET", "/api/v1/system/metrics", client_ip="198.18.5.5"), harness.authenticate
        )
        assert decision.rule_id == "metrics"
        with pytest.raises(PermissionDeniedError):
            await harness.service().evaluate(
                _request("GET", "/api/v1/system/metrics", client_ip="10.0.0.7"), harness.authenticate
            )

    async def test_ipv6_loopback_peer_resolved_by_middleware_is_allowed(self) -> None:
        """IPv6 回环对端经中间件真实解析后仍是 ::1（未折叠 /64）——落在缺省白名单内，指标可取."""
        from src.interfaces.api.middleware.api_gateway import resolve_client_ip

        resolved = resolve_client_ip("::1", [], _config().trusted_proxies)
        assert resolved == "::1"
        harness = _Harness()
        decision = await harness.service().evaluate(
            _request("GET", "/api/v1/system/metrics", client_ip=resolved), harness.authenticate
        )
        assert decision.rule_id == "metrics"
        assert decision.rate is None


class TestDocsSwitch:
    """文档开关关闭 → 路由判定之后 404、不进入认证."""

    @pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
    async def test_docs_disabled_returns_404_before_authentication(self, path: str) -> None:
        """关闭时三条文档路径 404（NotFoundError），不触达检测器、限流器与认证."""
        harness = _Harness(config=_config(docs_enabled=False))
        with pytest.raises(NotFoundError):
            await harness.service().evaluate(_request("GET", path, token="tok"), harness.authenticate)
        assert harness.authenticate_calls == []
        harness.injection_detector.inspect.assert_not_called()
        harness.rate_limiter.acquire.assert_not_awaited()

    async def test_docs_oauth_redirect_falls_to_default_rule(self) -> None:
        """关闭时 /docs/oauth2-redirect 走缺省规则：带有效令牌则放行（由应用回 404）."""
        harness = _Harness(config=_config(docs_enabled=False))
        decision = await harness.service().evaluate(_request("GET", "/docs/oauth2-redirect", token="tok"), harness.authenticate)
        assert decision.rule_id == "default"

    async def test_docs_enabled_passes_through(self) -> None:
        """开启时文档路径透传（不要求认证）."""
        harness = _Harness(config=_config(docs_enabled=True))
        decision = await harness.service().evaluate(_request("GET", "/docs"), harness.authenticate)
        assert decision.rule_id == "docs"
        assert decision.principal is None
