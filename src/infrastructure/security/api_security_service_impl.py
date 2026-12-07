"""基础设施层网关准入决策服务（Story 7-3 — APISecurityServiceImpl）

对一个入口请求执行完整的准入判定：路由策略 → 路径规范性 → 请求体上限 → 注入检测 → 匿名层限流 →
认证 → 用户层限流 → 角色路由。阶段顺序是实现契约：纯计算的校验与检测先于任何存储往返，
匿名层限流先于认证（身份不明的洪峰在认证之前被卸载）。

设计规则 R2：以构造注入组合 RateLimiterPort 与 InjectionDetectorPort 两个基础端口；
认证以 TokenAuthenticator 回调注入（接口层复用共享认证依赖的闭包），其抛出的领域异常原样上抛。
"""

from __future__ import annotations

import ipaddress

from src.domain.exceptions import (
    GatewayInjectionDetectedError,
    GatewayLengthRequiredError,
    GatewayMalformedRequestError,
    GatewayPayloadTooLargeError,
    GatewayRateLimitedError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    redact_url_sensitive_params,
)
from src.domain.ports.api_security_service import APISecurityServicePort, TokenAuthenticator
from src.domain.ports.injection_detector import InjectionDetectorPort
from src.domain.ports.rate_limiter import RateLimiterPort
from src.domain.services.gateway_route_policy import (
    AccessLevel,
    BodyLimitTier,
    GatewayRouteTable,
    RateLimitTier,
    RouteRule,
    build_default_route_table,
)
from src.domain.value_objects.api_security_result import RateLimitResult
from src.domain.value_objects.gateway_decision import GatewayDecision
from src.domain.value_objects.gateway_request import GatewayRequest, normalize_client_ip
from src.domain.value_objects.rate_limit_policy import TokenBucketPolicy
from src.domain.value_objects.token_payload import TokenPayload
from src.infrastructure.config.gateway import GatewayConfig
from src.infrastructure.storage.redis.key_builder import build_key

_RATE_LIMIT_NAMESPACE = "gateway_ratelimit"
_DOCS_RULE_ID = "docs"
_SECONDS_PER_MINUTE = 60
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_CONTROL_CHARS = frozenset(chr(code) for code in range(0x20)) | {chr(0x7F)}


class APISecurityServiceImpl(APISecurityServicePort):
    """网关准入决策服务（APISecurityServicePort 实现）

    Attributes:
        _rate_limiter: 令牌桶限流器基础端口
        _injection_detector: 注入检测器基础端口
        _config: 网关配置（配额、请求体上限、路径上限、开关）
        _routes: 路由策略表（缺省取缺省路由表）
    """

    def __init__(
        self,
        *,
        rate_limiter: RateLimiterPort,
        injection_detector: InjectionDetectorPort,
        config: GatewayConfig,
        routes: GatewayRouteTable | None = None,
    ) -> None:
        """初始化网关服务.

        Args:
            rate_limiter: 令牌桶限流器
            injection_detector: 注入检测器
            config: 网关配置
            routes: 路由策略表（None 时取缺省路由表）
        """
        self._rate_limiter = rate_limiter
        self._injection_detector = injection_detector
        self._config = config
        self._routes = routes if routes is not None else build_default_route_table()

    async def evaluate(self, request: GatewayRequest, authenticate: TokenAuthenticator) -> GatewayDecision:
        """对一个入口请求做完整准入判定

        Args:
            request: 网关准入判定的输入
            authenticate: 认证回调——仅当路由策略要求认证时调用，且每个请求至多一次

        Returns:
            全部阶段通过后的决策结果

        Raises:
            GatewayError: 网关拒绝
            AuthenticationError: 认证失败（由回调抛出，原样上抛）
            PermissionDeniedError: 角色不足
            ServiceUnavailableError: 限流存储不可达（fail-closed）
        """
        rule = self._routes.resolve(request.method, request.path)
        if rule.exempt:
            if rule.restrict_source_network:
                self._check_source_network(request)
            return GatewayDecision(rule_id=rule.rule_id, principal=None, rate=None)
        if rule.rule_id == _DOCS_RULE_ID and not self._config.docs_enabled:
            raise NotFoundError(message="Not Found")

        self._validate_path(request)
        self._check_body_size(request, rule)
        await self._inspect(request)

        client_ip = normalize_client_ip(request.client_ip)
        rate = await self._acquire(*self._anonymous_bucket(rule, client_ip))
        principal: TokenPayload | None = None
        if rule.access is AccessLevel.AUTHENTICATED:
            principal = await authenticate(request.token or "")
            rate = await self._acquire(*self._user_bucket(rule, principal))
            self._check_role(rule, principal)
        return GatewayDecision(rule_id=rule.rule_id, principal=principal, rate=rate)

    def _check_source_network(self, request: GatewayRequest) -> None:
        """指标端点来源网络：按配置的 CIDR 列表逐项包含判断（0.0.0.0 不在任何白名单内）."""
        address = ipaddress.ip_address(request.client_ip)
        if not any(address in network for network in self._config.metrics_allowed_networks):
            raise PermissionDeniedError(context={"stage": "metrics_source_network"})

    def _anonymous_bucket(self, rule: RouteRule, client_ip: str) -> tuple[str, str, TokenBucketPolicy]:
        """取路由层级的匿名层逻辑桶 (tier, identity, policy)——登录/刷新取认证端点层，分片上传取上传档."""
        tier = rule.rate_limit_tier
        if tier is RateLimitTier.AUTH_ENDPOINT:
            return "auth", client_ip, self._policy(self._config.auth_requests_per_minute, self._config.auth_burst)
        if tier is RateLimitTier.UPLOAD:
            return (
                "ip_upload",
                client_ip,
                self._policy(self._config.user_upload_requests_per_minute, self._config.user_upload_burst),
            )
        return "ip", client_ip, self._policy(self._config.ip_requests_per_minute, self._config.ip_burst)

    def _user_bucket(self, rule: RouteRule, principal: TokenPayload) -> tuple[str, str, TokenBucketPolicy]:
        """取路由层级的用户层逻辑桶——分片上传取上传档，其余取标准档（按 principal.user_id）."""
        identity = str(principal.user_id)
        if rule.rate_limit_tier is RateLimitTier.UPLOAD:
            return (
                "user_upload",
                identity,
                self._policy(self._config.user_upload_requests_per_minute, self._config.user_upload_burst),
            )
        return "user", identity, self._policy(self._config.user_requests_per_minute, self._config.user_burst)

    @staticmethod
    def _policy(requests_per_minute: int, burst: int) -> TokenBucketPolicy:
        """由「每分钟补充量 + 突发容量」构造令牌桶策略."""
        return TokenBucketPolicy(refill_tokens_per_second=requests_per_minute / _SECONDS_PER_MINUTE, capacity=burst)

    def _validate_path(self, request: GatewayRequest) -> None:
        """路径规范性：长度、控制字符、点段与非法百分号编码（以 400 拒绝）."""
        raw = request.raw_path
        if len(raw) > self._config.max_path_length:
            raise GatewayMalformedRequestError(stage="path_validation")
        if any(ch in _CONTROL_CHARS for ch in raw) or any(ch in _CONTROL_CHARS for ch in request.path):
            raise GatewayMalformedRequestError(stage="path_validation")
        if any(segment in (".", "..") for segment in request.path.split("/")):
            raise GatewayMalformedRequestError(stage="path_validation")
        index = raw.find("%")
        while index != -1:
            if index + 3 > len(raw) or raw[index + 1] not in _HEX_DIGITS or raw[index + 2] not in _HEX_DIGITS:
                raise GatewayMalformedRequestError(stage="path_validation")
            index = raw.find("%", index + 3)

    def _check_body_size(self, request: GatewayRequest, rule: RouteRule) -> None:
        """请求体上限：分块或声明长度不可解析 → 411（先于超限）；声明长度超限 → 413.

        豁免规则（health / metrics）在 evaluate 的豁免分支已返回，不会走到这里。
        """
        limit = self._body_limit(rule.body_limit_tier)
        if request.chunked:
            raise GatewayLengthRequiredError(limit=limit)
        if request.content_length is not None and request.content_length > limit:
            raise GatewayPayloadTooLargeError(limit=limit)

    def _body_limit(self, tier: BodyLimitTier) -> int:
        """取请求体上限层级对应的字节上限."""
        if tier is BodyLimitTier.UPLOAD:
            return self._config.max_body_bytes_upload
        if tier is BodyLimitTier.BATCH:
            return self._config.max_body_bytes_batch
        return self._config.max_body_bytes

    async def _inspect(self, request: GatewayRequest) -> None:
        """注入检测：命中高置信特征即拒（命中特征与证据片段随异常带出，只进日志、不外泄到响应）."""
        detection = await self._injection_detector.inspect(request.inspection_targets)
        if detection.detected:
            raise GatewayInjectionDetectedError(
                rule=detection.rule or detection.injection_type,
                evidence=redact_url_sensitive_params(detection.original_input),
            )

    async def _acquire(self, tier: str, identity: str, policy: TokenBucketPolicy) -> RateLimitResult:
        """从指定层级的逻辑桶消费一个令牌；拒绝抛 429，存储不可达转为 503（fail-closed）."""
        key = build_key(_RATE_LIMIT_NAMESPACE, f"{tier}:{identity}")
        try:
            result = await self._rate_limiter.acquire(key, policy)
        except Exception as error:
            raise ServiceUnavailableError(
                message="Rate limiter store unavailable",
                cause=error,
                context={"component": "rate_limiter_store"},
            ) from error
        if not result.allowed:
            raise GatewayRateLimitedError(
                tier=tier,
                limit=result.limit,
                retry_after=result.retry_after_seconds,
                reset_at=result.reset_at,
            )
        return result

    def _check_role(self, rule: RouteRule, principal: TokenPayload) -> None:
        """角色路由：规则要求的角色不在认证主体角色集中即拒（上下文只含 stage）."""
        if rule.required_role is not None and not principal.has_role(rule.required_role):
            raise PermissionDeniedError(context={"stage": "role_routing"})
