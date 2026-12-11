"""领域层网关路由策略模块（Story 7-3 — 路由规则 / 路由表 / 缺省路由表）

纯领域、无 I/O：GatewayRouteTable.resolve(method, path) 把一次入口请求的方法与
解码后路径映射为唯一命中的 RouteRule；网关服务据规则的访问级别、角色、限流层级、
请求体上限层级与豁免标记编排后续准入阶段。

匹配口径：
- 以解码后的路径（不含查询串）为输入，与应用路由器同源——不在原始路径上匹配
- 「<前缀>/**」是「前缀以路径段为界、含前缀自身」的简写；根前缀 "/" 覆盖全部路径
- 不做尾斜杠与大小写归一：变体落入缺省规则（需认证），属安全方向的偏差
- 优先级：精确路径 > 更长前缀 > 缺省规则；方法不在规则方法域内的请求由缺省规则接住
- 文档开关不在此判定——docs 规则常驻，开关关闭时由网关服务在路由判定之后拒绝
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from src.domain.exceptions import ConfigurationError


class AccessLevel(Enum):
    """访问级别：PUBLIC（透传——路由不要求认证）/ AUTHENTICATED（需认证）."""

    PUBLIC = "public"
    AUTHENTICATED = "authenticated"


class RateLimitTier(Enum):
    """限流层级：决定匿名层与用户层各取哪个逻辑桶.

    EXEMPT 豁免不计量；AUTH_ENDPOINT 仅匿名层 auth 桶（取代 IP 层）；IP 仅匿名层 ip 桶；
    IP_AND_USER 匿名层 ip 桶 + 用户层 user 桶（标准档）；UPLOAD 匿名层 ip_upload 桶 +
    用户层 user_upload 桶（分片上传档）.
    """

    EXEMPT = "exempt"
    AUTH_ENDPOINT = "auth_endpoint"
    IP = "ip"
    IP_AND_USER = "ip_and_user"
    UPLOAD = "upload"


class BodyLimitTier(Enum):
    """请求体上限层级：标准 / 上传 / 批量 / 豁免."""

    STANDARD = "standard"
    UPLOAD = "upload"
    BATCH = "batch"
    EXEMPT = "exempt"


class PathMatch(Enum):
    """路径匹配方式：EXACT 精确路径 / PREFIX 以路径段为界的前缀（含前缀自身）."""

    EXACT = "exact"
    PREFIX = "prefix"


def _matches_prefix(path: str, prefix: str) -> bool:
    """判断路径是否落在前缀之下（以路径段为界，含前缀自身；根前缀覆盖全部路径）."""
    if prefix == "/":
        return path.startswith("/")
    return path == prefix or path.startswith(prefix + "/")


@dataclass(frozen=True)
class RouteRule:
    """路由规则（不可变值对象）

    Attributes:
        rule_id: 规则唯一标识
        methods: 方法域；None 表示全部方法（含未知方法名）
        paths: 精确路径集或前缀集——任一命中即匹配
        match: 路径匹配方式
        access: 访问级别
        required_role: 所需角色；无角色要求为 None
        rate_limit_tier: 限流层级
        body_limit_tier: 请求体上限层级
        exempt: 豁免标记——跳过除路由策略判定外的全部准入阶段
        restrict_source_network: 来源网络限制标记（指标端点）
        is_default: 缺省规则——覆盖全域、不参与重叠校验
    """

    rule_id: str
    methods: frozenset[str] | None
    paths: tuple[str, ...]
    match: PathMatch
    access: AccessLevel
    required_role: str | None
    rate_limit_tier: RateLimitTier
    body_limit_tier: BodyLimitTier
    exempt: bool = False
    restrict_source_network: bool = False
    is_default: bool = False

    def matches_method(self, method: str) -> bool:
        """判断方法是否在规则方法域内（None 表示全部方法；大小写敏感）."""
        return self.methods is None or method in self.methods

    def matches_path(self, path: str) -> bool:
        """判断路径是否匹配规则（精确相等，或以路径段为界落在任一前缀之下）."""
        if self.match is PathMatch.EXACT:
            return path in self.paths
        return any(_matches_prefix(path, prefix) for prefix in self.paths)

    def matched_prefix_length(self, path: str) -> int:
        """返回路径实际命中的最长前缀的长度（未命中为 -1）——同为前缀匹配时用于比较优先级."""
        return max((len(prefix) for prefix in self.paths if _matches_prefix(path, prefix)), default=-1)


class GatewayRouteTable:
    """网关路由表：持有静态规则集并解析唯一命中的规则

    构造期校验（违例抛 ConfigurationError）：规则 ID 唯一；层级与枚举字段取值合法；
    层级为 EXEMPT 的规则必须标 exempt；缺省规则恰有一条；同优先级（同为精确路径，或同为前缀且
    前缀相同）且方法域相交的规则不重叠——缺省规则天然覆盖全域，豁免重叠校验。
    """

    def __init__(self, rules: Iterable[RouteRule]) -> None:
        """以规则集初始化并执行构造期校验."""
        self._rules: tuple[RouteRule, ...] = tuple(rules)
        self._candidates = tuple(rule for rule in self._rules if not rule.is_default)
        self._default_rule = self._validate()

    @property
    def rules(self) -> tuple[RouteRule, ...]:
        """全部规则（含缺省规则）."""
        return self._rules

    @property
    def default_rule(self) -> RouteRule:
        """缺省规则（覆盖全域）."""
        return self._default_rule

    def resolve(self, method: str, path: str) -> RouteRule:
        """解析方法与路径唯一命中的规则：精确路径 > 更长前缀 > 缺省规则

        前缀之间按路径实际命中的前缀长度比较——规则自带的其他更长前缀若未命中，不参与比较。

        Args:
            method: HTTP 方法（原样，大小写敏感）
            path: 已解码的路径（不含查询串）

        Returns:
            命中的规则；无规则命中时返回缺省规则
        """
        best: RouteRule | None = None
        best_length = -1
        for rule in self._candidates:
            if not rule.matches_method(method):
                continue
            if rule.match is PathMatch.EXACT:
                if rule.matches_path(path):
                    return rule
                continue
            length = rule.matched_prefix_length(path)
            if length > best_length:
                best, best_length = rule, length
        return best if best is not None else self._default_rule

    def _validate(self) -> RouteRule:
        """执行构造期校验并返回唯一的缺省规则."""
        self._check_rule_ids()
        self._check_enum_fields()
        self._check_exempt_tiers()
        default_rule = self._check_default_rule()
        self._check_overlaps()
        return default_rule

    def _fail(self, message: str, **context: Any) -> None:
        """抛出带上下文的 ConfigurationError."""
        raise ConfigurationError(message=message, context={"component": "gateway_route_table", **context})

    def _check_rule_ids(self) -> None:
        """校验规则 ID 唯一."""
        seen: set[str] = set()
        for rule in self._rules:
            if rule.rule_id in seen:
                self._fail(f"Duplicate route rule ID: {rule.rule_id}", rule_id=rule.rule_id)
            seen.add(rule.rule_id)

    def _check_enum_fields(self) -> None:
        """校验匹配方式、访问级别与两个层级的取值是对应枚举的成员."""
        expected = (
            ("match", PathMatch),
            ("access", AccessLevel),
            ("rate_limit_tier", RateLimitTier),
            ("body_limit_tier", BodyLimitTier),
        )
        for rule in self._rules:
            for field, enum_type in expected:
                if not isinstance(getattr(rule, field), enum_type):
                    self._fail(
                        f"Route rule {rule.rule_id}: {field} must be a {enum_type.__name__} member",
                        rule_id=rule.rule_id,
                        field=field,
                    )

    def _check_exempt_tiers(self) -> None:
        """校验层级为 EXEMPT 的规则必须标 exempt——未标时网关服务不会走豁免分支，静默落到 IP 层与标准上限."""
        for rule in self._rules:
            if rule.exempt:
                continue
            if rule.rate_limit_tier is RateLimitTier.EXEMPT or rule.body_limit_tier is BodyLimitTier.EXEMPT:
                self._fail(f"Route rule {rule.rule_id}: EXEMPT tier requires exempt=True", rule_id=rule.rule_id)

    def _check_default_rule(self) -> RouteRule:
        """校验缺省规则恰有一条（默认拒绝必须由缺省规则兜底）."""
        defaults = [rule for rule in self._rules if rule.is_default]
        if len(defaults) != 1:
            self._fail(f"Route table must have exactly one default rule, got {len(defaults)}")
        return defaults[0]

    def _check_overlaps(self) -> None:
        """校验同优先级且方法域相交的规则不重叠（缺省规则豁免）."""
        for index, left in enumerate(self._candidates):
            for right in self._candidates[index + 1 :]:
                if left.match is not right.match:
                    continue
                if not (left.methods is None or right.methods is None or bool(left.methods & right.methods)):
                    continue
                shared = set(left.paths) & set(right.paths)
                if shared:
                    self._fail(
                        f"Route rules overlap at same priority: {left.rule_id} and {right.rule_id} ({sorted(shared)})",
                        rule_id=left.rule_id,
                        other_rule_id=right.rule_id,
                    )


def build_default_route_table() -> GatewayRouteTable:
    """构造缺省路由表（唯一事实源——与运行时路由表对账）.

    Returns:
        含 11 条具名规则与 1 条缺省规则的路由表
    """
    authenticated = AccessLevel.AUTHENTICATED
    public = AccessLevel.PUBLIC
    exact = PathMatch.EXACT
    prefix = PathMatch.PREFIX
    rules = (
        RouteRule(
            rule_id="auth-login",
            methods=frozenset({"POST"}),
            paths=("/api/v1/auth/login", "/api/v1/auth/refresh"),
            match=exact,
            access=public,
            required_role=None,
            rate_limit_tier=RateLimitTier.AUTH_ENDPOINT,
            body_limit_tier=BodyLimitTier.STANDARD,
        ),
        RouteRule(
            rule_id="auth-logout",
            methods=frozenset({"POST"}),
            paths=("/api/v1/auth/logout",),
            match=exact,
            access=public,
            required_role=None,
            rate_limit_tier=RateLimitTier.IP,
            body_limit_tier=BodyLimitTier.STANDARD,
        ),
        RouteRule(
            rule_id="health",
            methods=frozenset({"GET"}),
            paths=("/api/v1/system/health",),
            match=exact,
            access=public,
            required_role=None,
            rate_limit_tier=RateLimitTier.EXEMPT,
            body_limit_tier=BodyLimitTier.EXEMPT,
            exempt=True,
        ),
        RouteRule(
            rule_id="metrics",
            methods=frozenset({"GET"}),
            paths=("/api/v1/system/metrics",),
            match=exact,
            access=public,
            required_role=None,
            rate_limit_tier=RateLimitTier.EXEMPT,
            body_limit_tier=BodyLimitTier.EXEMPT,
            exempt=True,
            restrict_source_network=True,
        ),
        RouteRule(
            rule_id="system-dashboard",
            methods=frozenset({"GET"}),
            paths=("/api/v1/system/dashboard",),
            match=exact,
            access=authenticated,
            required_role="admin",
            rate_limit_tier=RateLimitTier.IP_AND_USER,
            body_limit_tier=BodyLimitTier.STANDARD,
        ),
        RouteRule(
            rule_id="docs",
            methods=frozenset({"GET"}),
            paths=("/docs", "/redoc", "/openapi.json"),
            match=exact,
            access=public,
            required_role=None,
            rate_limit_tier=RateLimitTier.IP,
            body_limit_tier=BodyLimitTier.STANDARD,
        ),
        RouteRule(
            rule_id="admin-audit",
            methods=None,
            paths=("/api/v1/audit",),
            match=prefix,
            access=authenticated,
            required_role="admin",
            rate_limit_tier=RateLimitTier.IP_AND_USER,
            body_limit_tier=BodyLimitTier.STANDARD,
        ),
        RouteRule(
            rule_id="admin-roles",
            methods=frozenset({"POST", "PUT", "DELETE"}),
            paths=("/api/v1/roles",),
            match=prefix,
            access=authenticated,
            required_role="admin",
            rate_limit_tier=RateLimitTier.IP_AND_USER,
            body_limit_tier=BodyLimitTier.STANDARD,
        ),
        RouteRule(
            rule_id="document-upload",
            methods=frozenset({"POST"}),
            paths=("/api/v1/documents", "/api/v1/archive/archive"),
            match=exact,
            access=authenticated,
            required_role=None,
            rate_limit_tier=RateLimitTier.IP_AND_USER,
            body_limit_tier=BodyLimitTier.UPLOAD,
        ),
        RouteRule(
            rule_id="document-chunked",
            methods=frozenset({"PUT"}),
            paths=("/api/v1/documents/chunked",),
            match=prefix,
            access=authenticated,
            required_role=None,
            rate_limit_tier=RateLimitTier.UPLOAD,
            body_limit_tier=BodyLimitTier.UPLOAD,
        ),
        RouteRule(
            rule_id="document-batch",
            methods=frozenset({"POST"}),
            paths=("/api/v1/documents/batch",),
            match=exact,
            access=authenticated,
            required_role=None,
            rate_limit_tier=RateLimitTier.IP_AND_USER,
            body_limit_tier=BodyLimitTier.BATCH,
        ),
        RouteRule(
            rule_id="default",
            methods=None,
            paths=("/",),
            match=prefix,
            access=authenticated,
            required_role=None,
            rate_limit_tier=RateLimitTier.IP_AND_USER,
            body_limit_tier=BodyLimitTier.STANDARD,
            is_default=True,
        ),
    )
    return GatewayRouteTable(rules)
