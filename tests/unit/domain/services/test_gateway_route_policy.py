"""Story 7-3 — 网关路由策略表单元测试。

覆盖：缺省路由表逐规则命中、段边界 / 尾斜杠 / 大小写 / 优先级、构造期校验（规则 ID 重复、
同优先级重叠、非法层级、缺省规则唯一）、规则与表的不可变性。
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from src.domain.exceptions import ConfigurationError
from src.domain.services.gateway_route_policy import (
    AccessLevel,
    BodyLimitTier,
    GatewayRouteTable,
    PathMatch,
    RateLimitTier,
    RouteRule,
    build_default_route_table,
)

_ALL_METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "PROPFIND", "get")


def _default_table() -> GatewayRouteTable:
    """取缺省路由表."""
    return build_default_route_table()


def _rule(**overrides: Any) -> RouteRule:
    """以合法缺省构造 RouteRule（前缀匹配、GET、需认证、标准档）."""
    fields: dict[str, Any] = {
        "rule_id": "probe",
        "methods": frozenset({"GET"}),
        "paths": ("/probe",),
        "match": PathMatch.PREFIX,
        "access": AccessLevel.AUTHENTICATED,
        "required_role": None,
        "rate_limit_tier": RateLimitTier.IP_AND_USER,
        "body_limit_tier": BodyLimitTier.STANDARD,
    }
    fields.update(overrides)
    return RouteRule(**fields)


def _default_rule() -> RouteRule:
    """构造缺省规则（覆盖全域、需认证）."""
    return _rule(rule_id="default", methods=None, paths=("/",), is_default=True)


def _table(*rules: RouteRule) -> GatewayRouteTable:
    """以给定规则（外加缺省规则）构造路由表."""
    return GatewayRouteTable((*rules, _default_rule()))


def _resolve(method: str, path: str) -> RouteRule:
    """在缺省路由表上解析."""
    return _default_table().resolve(method, path)


class TestDefaultTableRules:
    """缺省路由表逐规则命中（唯一事实源——与运行时路由表对账）."""

    @pytest.mark.parametrize("path", ["/api/v1/auth/login", "/api/v1/auth/refresh"])
    def test_login_and_refresh_are_passthrough_on_auth_endpoint_tier(self, path: str) -> None:
        """登录与刷新：透传、认证端点层（取代 IP 层）、标准请求体上限、无角色要求."""
        rule = _resolve("POST", path)
        assert rule.rule_id == "auth-login"
        assert rule.access is AccessLevel.PUBLIC
        assert rule.rate_limit_tier is RateLimitTier.AUTH_ENDPOINT
        assert rule.body_limit_tier is BodyLimitTier.STANDARD
        assert rule.required_role is None

    def test_logout_is_passthrough_on_ip_tier(self) -> None:
        """登出：透传、IP 层、标准请求体上限."""
        rule = _resolve("POST", "/api/v1/auth/logout")
        assert rule.rule_id == "auth-logout"
        assert rule.access is AccessLevel.PUBLIC
        assert rule.rate_limit_tier is RateLimitTier.IP
        assert rule.body_limit_tier is BodyLimitTier.STANDARD

    def test_health_is_exempt_from_all_checks(self) -> None:
        """健康检查：透传并豁免全部检查（限流与请求体上限皆豁免）."""
        rule = _resolve("GET", "/api/v1/system/health")
        assert rule.rule_id == "health"
        assert rule.access is AccessLevel.PUBLIC
        assert rule.exempt is True
        assert rule.rate_limit_tier is RateLimitTier.EXEMPT
        assert rule.body_limit_tier is BodyLimitTier.EXEMPT

    def test_metrics_is_restricted_to_source_networks_and_exempt(self) -> None:
        """指标端点：透传 + 限来源网络、豁免限流与请求体上限（存储故障期间可观测性仍可用）."""
        rule = _resolve("GET", "/api/v1/system/metrics")
        assert rule.rule_id == "metrics"
        assert rule.access is AccessLevel.PUBLIC
        assert rule.restrict_source_network is True
        assert rule.exempt is True
        assert rule.rate_limit_tier is RateLimitTier.EXEMPT
        assert rule.body_limit_tier is BodyLimitTier.EXEMPT

    def test_dashboard_requires_admin_on_standard_tiers(self) -> None:
        """健康度仪表盘（Story 7-4）：需认证、admin 角色、标准限流档与标准请求体档——与两条既有 admin 规则同档."""
        rule = _resolve("GET", "/api/v1/system/dashboard")
        assert rule.rule_id == "system-dashboard"
        assert rule.access is AccessLevel.AUTHENTICATED
        assert rule.required_role == "admin"
        assert rule.rate_limit_tier is RateLimitTier.IP_AND_USER
        assert rule.body_limit_tier is BodyLimitTier.STANDARD
        assert rule.exempt is False

    def test_dashboard_rule_sits_right_after_metrics(self) -> None:
        """规则位置：紧随 metrics 规则之后（同属 system 族，顺序即阅读序）."""
        ids = [rule.rule_id for rule in _default_table().rules]
        assert ids.index("system-dashboard") == ids.index("metrics") + 1

    @pytest.mark.parametrize("method", [method for method in _ALL_METHODS if method != "GET"])
    def test_dashboard_rule_only_covers_get(self, method: str) -> None:
        """仪表盘规则的方法域只有 GET：其他方法落入缺省规则（仅认证）."""
        assert _resolve(method, "/api/v1/system/dashboard").rule_id == "default"

    @pytest.mark.parametrize("method", _ALL_METHODS)
    @pytest.mark.parametrize("path", ["/api/v1/audit", "/api/v1/audit/logs", "/api/v1/audit/logs/123"])
    def test_audit_family_requires_admin_on_all_methods(self, method: str, path: str) -> None:
        """审计路径（含前缀自身与子路径、全部方法）：需认证、admin 角色、IP 层 + 用户层."""
        rule = _resolve(method, path)
        assert rule.rule_id == "admin-audit"
        assert rule.access is AccessLevel.AUTHENTICATED
        assert rule.required_role == "admin"
        assert rule.rate_limit_tier is RateLimitTier.IP_AND_USER
        assert rule.body_limit_tier is BodyLimitTier.STANDARD

    @pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
    @pytest.mark.parametrize("path", ["/api/v1/roles", "/api/v1/roles/123", "/api/v1/roles/123/permissions"])
    def test_role_writes_require_admin(self, method: str, path: str) -> None:
        """角色写操作（POST/PUT/DELETE，前缀含自身与子路径）：需认证、admin 角色."""
        rule = _resolve(method, path)
        assert rule.rule_id == "admin-roles"
        assert rule.access is AccessLevel.AUTHENTICATED
        assert rule.required_role == "admin"
        assert rule.rate_limit_tier is RateLimitTier.IP_AND_USER
        assert rule.body_limit_tier is BodyLimitTier.STANDARD

    @pytest.mark.parametrize("method", ["GET", "PATCH", "HEAD", "OPTIONS"])
    def test_role_reads_only_require_authentication(self, method: str) -> None:
        """角色读端点不在 admin-roles 方法域内：落入缺省规则——仅认证、无角色要求."""
        for path in ("/api/v1/roles", "/api/v1/roles/123"):
            rule = _resolve(method, path)
            assert rule.rule_id == "default", path
            assert rule.access is AccessLevel.AUTHENTICATED
            assert rule.required_role is None

    @pytest.mark.parametrize("path", ["/api/v1/documents", "/api/v1/archive/archive"])
    def test_single_upload_and_archive_use_standard_tier_with_upload_body_limit(self, path: str) -> None:
        """单文件上传与归档：需认证、IP 层 + 用户层（标准档——单请求操作）、上传层请求体上限."""
        rule = _resolve("POST", path)
        assert rule.rule_id == "document-upload"
        assert rule.access is AccessLevel.AUTHENTICATED
        assert rule.required_role is None
        assert rule.rate_limit_tier is RateLimitTier.IP_AND_USER
        assert rule.body_limit_tier is BodyLimitTier.UPLOAD

    @pytest.mark.parametrize(
        "path",
        ["/api/v1/documents/chunked/init", "/api/v1/documents/chunked/upload", "/api/v1/documents/chunked/x/complete"],
    )
    def test_chunked_upload_uses_upload_tier(self, path: str) -> None:
        """分片上传：需认证、限流层级为分片上传档、上传层请求体上限."""
        rule = _resolve("PUT", path)
        assert rule.rule_id == "document-chunked"
        assert rule.access is AccessLevel.AUTHENTICATED
        assert rule.rate_limit_tier is RateLimitTier.UPLOAD
        assert rule.body_limit_tier is BodyLimitTier.UPLOAD

    def test_batch_upload_uses_standard_tier_with_batch_body_limit(self) -> None:
        """批量上传：需认证、IP 层 + 用户层（标准档）、批量层请求体上限."""
        rule = _resolve("POST", "/api/v1/documents/batch")
        assert rule.rule_id == "document-batch"
        assert rule.access is AccessLevel.AUTHENTICATED
        assert rule.rate_limit_tier is RateLimitTier.IP_AND_USER
        assert rule.body_limit_tier is BodyLimitTier.BATCH

    @pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
    def test_docs_rule_is_resident_on_ip_tier(self, path: str) -> None:
        """三条文档路径命中常驻的 docs 规则：透传、IP 层限流、标准请求体上限（文档路由照常经过请求体上限判定）."""
        rule = _resolve("GET", path)
        assert rule.rule_id == "docs"
        assert rule.access is AccessLevel.PUBLIC
        assert rule.rate_limit_tier is RateLimitTier.IP
        assert rule.body_limit_tier is BodyLimitTier.STANDARD

    def test_docs_oauth2_redirect_falls_to_default(self) -> None:
        """第四条文档路由 /docs/oauth2-redirect 不在 docs 规则内：落入缺省规则（需认证）."""
        rule = _resolve("GET", "/docs/oauth2-redirect")
        assert rule.rule_id == "default"
        assert rule.access is AccessLevel.AUTHENTICATED

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/nope"),
            ("POST", "/anything"),
            ("GET", "/"),
            ("PUT", "/api/v1/auth/login"),
            ("DELETE", "/api/v1/documents"),
            ("POST", "/api/v1/system/health"),
            ("get", "/api/v1/system/health"),
            ("GET", "/api/v1/system/metrics/"),
        ],
    )
    def test_unknown_paths_and_methods_outside_rule_domains_require_auth(self, method: str, path: str) -> None:
        """未知路径与不在任何规则方法域内的方法（含小写）：落入缺省规则——需认证、IP 层 + 用户层."""
        rule = _resolve(method, path)
        assert rule.rule_id == "default"
        assert rule.access is AccessLevel.AUTHENTICATED
        assert rule.required_role is None
        assert rule.rate_limit_tier is RateLimitTier.IP_AND_USER
        assert rule.body_limit_tier is BodyLimitTier.STANDARD

    def test_default_table_has_twelve_rules(self) -> None:
        """缺省路由表恰含 11 条具名规则与 1 条缺省规则，ID 唯一."""
        table = _default_table()
        ids = [rule.rule_id for rule in table.rules]
        assert len(ids) == 12
        assert len(set(ids)) == 12
        assert table.default_rule.rule_id == "default"


class TestPathMatching:
    """路径匹配：段边界、尾斜杠、大小写、优先级与方法域."""

    @pytest.mark.parametrize("path", ["/api/v1/roles-x", "/api/v1/rolesx", "/api/v1/audit-logs", "/api/v1/documents/chunkedx"])
    def test_prefix_matches_on_segment_boundary_only(self, path: str) -> None:
        """前缀以路径段为界：/api/v1/roles-x 不命中 admin-roles，/api/v1/documents/chunkedx 不是分片上传路径."""
        assert _resolve("PUT", path).rule_id == "default"

    def test_prefix_itself_matches(self) -> None:
        """前缀含前缀自身：PUT /api/v1/documents/chunked 命中分片上传规则."""
        assert _resolve("PUT", "/api/v1/documents/chunked").rule_id == "document-chunked"

    @pytest.mark.parametrize(
        ("method", "path"),
        [("GET", "/api/v1/system/health/"), ("POST", "/api/v1/auth/login/"), ("GET", "/docs/"), ("POST", "/api/v1/documents/")],
    )
    def test_trailing_slash_variants_fall_to_default(self, method: str, path: str) -> None:
        """不做尾斜杠归一：精确路径的尾斜杠变体落入缺省规则（需认证）."""
        assert _resolve(method, path).rule_id == "default"

    def test_trailing_slash_under_prefix_still_matches_prefix(self) -> None:
        """前缀规则含其子路径——/api/v1/roles/ 是前缀的子路径，仍命中 admin-roles."""
        assert _resolve("PUT", "/api/v1/roles/").rule_id == "admin-roles"

    @pytest.mark.parametrize(
        ("method", "path"),
        [("GET", "/API/V1/audit/x"), ("POST", "/api/v1/AUTH/LOGIN"), ("GET", "/Api/V1/System/Health")],
    )
    def test_path_matching_is_case_sensitive(self, method: str, path: str) -> None:
        """不做大小写归一：大小写变体落入缺省规则（需认证）——安全方向的偏差."""
        assert _resolve(method, path).rule_id == "default"

    def test_exact_path_outranks_prefix(self) -> None:
        """精确路径 > 前缀：同方法下精确规则胜出，前缀规则接管其余子路径."""
        table = _table(
            _rule(rule_id="items-prefix", paths=("/api/v1/items",)),
            _rule(rule_id="items-special", paths=("/api/v1/items/special",), match=PathMatch.EXACT),
        )
        assert table.resolve("GET", "/api/v1/items/special").rule_id == "items-special"
        assert table.resolve("GET", "/api/v1/items/special/x").rule_id == "items-prefix"
        assert table.resolve("GET", "/api/v1/items/other").rule_id == "items-prefix"

    def test_longer_prefix_outranks_shorter(self) -> None:
        """更长前缀 > 更短前缀."""
        table = _table(_rule(rule_id="short", paths=("/api/v1",)), _rule(rule_id="long", paths=("/api/v1/items",)))
        assert table.resolve("GET", "/api/v1/items/x").rule_id == "long"
        assert table.resolve("GET", "/api/v1/other").rule_id == "short"

    def test_matched_prefix_length_reports_the_prefix_that_matched(self) -> None:
        """matched_prefix_length 取路径实际命中的最长前缀；未命中为 -1."""
        rule = _rule(paths=("/api/v1", "/api/v1/legacy/x"))
        assert rule.matched_prefix_length("/api/v1/legacy/x/1") == len("/api/v1/legacy/x")
        assert rule.matched_prefix_length("/api/v1/items/x") == len("/api/v1")
        assert rule.matched_prefix_length("/other") == -1

    def test_the_prefix_that_actively_matched_decides_priority(self) -> None:
        """前缀优先级按路径实际命中的前缀长度比较，不按规则自带的最长前缀：
        规则 a 另带长前缀 /api/v1/legacy/x，但对 /api/v1/items/* 只命中短前缀 /api/v1，应输给规则 b."""
        table = _table(
            _rule(rule_id="a", paths=("/api/v1", "/api/v1/legacy/x")),
            _rule(rule_id="b", paths=("/api/v1/items",)),
        )
        assert table.resolve("GET", "/api/v1/items/x").rule_id == "b"
        assert table.resolve("GET", "/api/v1/items").rule_id == "b"
        assert table.resolve("GET", "/api/v1/legacy/x/1").rule_id == "a"
        assert table.resolve("GET", "/api/v1/other").rule_id == "a"

    @pytest.mark.parametrize("method", _ALL_METHODS)
    def test_rule_without_method_domain_matches_any_method(self, method: str) -> None:
        """方法域为空的规则（全部方法）对任何方法命中——含小写与自定义方法名."""
        table = _table(_rule(rule_id="any", methods=None, paths=("/x",)))
        assert table.resolve(method, "/x/y").rule_id == "any"

    def test_one_of_several_exact_paths_matches(self) -> None:
        """规则的多条精确路径任一相等即命中."""
        table = _table(_rule(rule_id="multi", paths=("/a", "/b"), match=PathMatch.EXACT))
        assert table.resolve("GET", "/a").rule_id == "multi"
        assert table.resolve("GET", "/b").rule_id == "multi"
        assert table.resolve("GET", "/c").rule_id == "default"


class TestTableValidation:
    """构造期校验：规则 ID 重复、同优先级重叠、非法层级、缺省规则唯一."""

    def test_duplicate_rule_id_raises_configuration_error(self) -> None:
        """规则 ID 重复 → ConfigurationError（101），上下文指明规则 ID."""
        with pytest.raises(ConfigurationError) as exc_info:
            _table(_rule(rule_id="dup", paths=("/a",)), _rule(rule_id="dup", paths=("/b",)))
        assert exc_info.value.code == "EXCEPTION_101"
        assert exc_info.value.context["rule_id"] == "dup"

    def test_overlapping_exact_rules_raise(self) -> None:
        """同为精确路径、路径相同且方法集相交 → 重叠."""
        with pytest.raises(ConfigurationError, match="overlap"):
            _table(
                _rule(rule_id="a", paths=("/x",), match=PathMatch.EXACT, methods=frozenset({"GET", "POST"})),
                _rule(rule_id="b", paths=("/x",), match=PathMatch.EXACT, methods=frozenset({"POST", "PUT"})),
            )

    def test_exact_rules_with_disjoint_methods_do_not_overlap(self) -> None:
        """同为精确路径、路径相同但方法集不相交 → 允许."""
        table = _table(
            _rule(rule_id="a", paths=("/x",), match=PathMatch.EXACT, methods=frozenset({"GET"})),
            _rule(rule_id="b", paths=("/x",), match=PathMatch.EXACT, methods=frozenset({"POST"})),
        )
        assert table.resolve("GET", "/x").rule_id == "a"
        assert table.resolve("POST", "/x").rule_id == "b"

    def test_exact_rules_on_different_paths_do_not_overlap(self) -> None:
        """同为精确路径、路径不同 → 允许."""
        _table(
            _rule(rule_id="a", paths=("/x",), match=PathMatch.EXACT),
            _rule(rule_id="b", paths=("/y",), match=PathMatch.EXACT),
        )

    def test_overlapping_prefix_rules_raise(self) -> None:
        """同为前缀、前缀相同且方法集相交 → 重叠."""
        with pytest.raises(ConfigurationError, match="overlap"):
            _table(_rule(rule_id="a", paths=("/x",)), _rule(rule_id="b", paths=("/x",)))

    def test_prefix_rules_with_disjoint_methods_do_not_overlap(self) -> None:
        """同为前缀、前缀相同但方法集不相交 → 允许."""
        table = _table(
            _rule(rule_id="a", paths=("/x",), methods=frozenset({"GET"})),
            _rule(rule_id="b", paths=("/x",), methods=frozenset({"POST"})),
        )
        assert table.resolve("GET", "/x/1").rule_id == "a"
        assert table.resolve("POST", "/x/1").rule_id == "b"

    def test_exact_and_prefix_on_same_path_do_not_overlap(self) -> None:
        """精确路径与前缀优先级不同：同路径同方法允许共存（精确优先）."""
        table = _table(_rule(rule_id="p", paths=("/x",)), _rule(rule_id="e", paths=("/x",), match=PathMatch.EXACT))
        assert table.resolve("GET", "/x").rule_id == "e"
        assert table.resolve("GET", "/x/y").rule_id == "p"

    def test_all_method_domain_intersects_every_domain(self) -> None:
        """方法域为空（全部方法）与任何方法集相交——与前缀相同的前缀规则重叠."""
        with pytest.raises(ConfigurationError, match="overlap"):
            _table(
                _rule(rule_id="a", paths=("/x",), methods=None),
                _rule(rule_id="b", paths=("/x",), methods=frozenset({"DELETE"})),
            )

    def test_default_rule_is_exempt_from_overlap_check(self) -> None:
        """缺省规则覆盖全域但不触发重叠校验——可与任何规则共存."""
        table = GatewayRouteTable((_rule(rule_id="wide", paths=("/",), methods=None), _default_rule()))
        assert table.resolve("GET", "/anything").rule_id == "wide"

    @pytest.mark.parametrize("field", ["rate_limit_tier", "body_limit_tier"])
    def test_invalid_tier_value_raises_configuration_error(self, field: str) -> None:
        """层级取值不是对应枚举成员（其他枚举的成员名、陌生字符串、整数、None）→ ConfigurationError."""
        for bad in ("ip_and_user", "upload", 1, None):
            with pytest.raises(ConfigurationError) as exc_info:
                _table(_rule(rule_id=f"bad-{field}-{bad!r}", **{field: bad}))
            assert exc_info.value.code == "EXCEPTION_101"
            assert field in str(exc_info.value.message)

    @pytest.mark.parametrize(
        ("field", "exempt_tier"),
        [("rate_limit_tier", RateLimitTier.EXEMPT), ("body_limit_tier", BodyLimitTier.EXEMPT)],
        ids=["rate-limit-tier", "body-limit-tier"],
    )
    def test_exempt_tier_without_exempt_flag_is_rejected(self, field: str, exempt_tier: Any) -> None:
        """层级为 EXEMPT 而规则未标 exempt → ConfigurationError（否则网关服务静默落到 IP 层与标准上限）."""
        with pytest.raises(ConfigurationError) as exc_info:
            _table(_rule(rule_id="silently-degraded", **{field: exempt_tier}))
        assert exc_info.value.code == "EXCEPTION_101"
        assert "exempt" in str(exc_info.value.message)
        assert exc_info.value.context["rule_id"] == "silently-degraded"

    def test_exempt_rule_may_carry_exempt_tiers(self) -> None:
        """标了 exempt 的规则取 EXEMPT 层级是合法组合（缺省表的健康与指标规则即此形态）."""
        table = _table(
            _rule(
                rule_id="probe-exempt", exempt=True, rate_limit_tier=RateLimitTier.EXEMPT, body_limit_tier=BodyLimitTier.EXEMPT
            )
        )
        assert table.resolve("GET", "/probe").rule_id == "probe-exempt"

    @pytest.mark.parametrize("field", ["access", "match"])
    def test_invalid_enum_value_raises_configuration_error(self, field: str) -> None:
        """访问级别或匹配方式不是对应枚举成员 → ConfigurationError."""
        with pytest.raises(ConfigurationError) as exc_info:
            _table(_rule(rule_id="bad", **{field: "authenticated" if field == "access" else "prefix"}))
        assert exc_info.value.code == "EXCEPTION_101"

    def test_missing_default_rule_raises_configuration_error(self) -> None:
        """没有缺省规则的表无法「默认拒绝」→ ConfigurationError."""
        with pytest.raises(ConfigurationError, match="default"):
            GatewayRouteTable((_rule(rule_id="only", paths=("/a",)),))

    def test_two_default_rules_raise_configuration_error(self) -> None:
        """缺省规则恰有一条."""
        with pytest.raises(ConfigurationError, match="default"):
            _table(_default_rule())


class TestPolicyModelImmutability:
    """规则与表的不可变性."""

    def test_rule_is_frozen(self) -> None:
        """RouteRule 构造后不可赋值."""
        rule = _rule()
        with pytest.raises(FrozenInstanceError):
            setattr(rule, "rule_id", "other")

    def test_table_rules_are_a_tuple(self) -> None:
        """表持有的规则集为元组."""
        assert isinstance(_default_table().rules, tuple)
