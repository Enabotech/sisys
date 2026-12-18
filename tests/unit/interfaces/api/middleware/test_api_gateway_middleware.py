"""Story 7-3 — 网关中间件单元测试（HTTP 适配：Bearer 提取、体量上限、可信代理解析、检视目标、请求体形态）。

载体为 httpx.AsyncClient(transport=ASGITransport(app, client=(对端 IP, 端口))) 加探测路由——不用 TestClient
（它没有 client 参数、对端恒为非 IP 的 "testclient"、raw_path 含查询串、应用运行在 portal 线程）。
中间件以替身直接构造：get_service=lambda: AsyncMock(spec=APISecurityServicePort) 等。
"""

from __future__ import annotations

import ipaddress
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from unittest import mock
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport

from src.application.ports.exception_metrics_port import ExceptionMetricsPort
from src.domain.exceptions import AuthenticationError
from src.domain.ports.api_security_service import APISecurityServicePort
from src.domain.value_objects.api_security_result import RateLimitResult
from src.domain.value_objects.gateway_decision import GatewayDecision
from src.domain.value_objects.gateway_request import GatewayRequest
from src.domain.value_objects.token_payload import TokenPayload
from src.infrastructure.config.gateway import GatewayConfig
from src.interfaces.api.exception_handlers import build_domain_error_response

_PROBE_PATH = "/api/v1/probe"
_UNTRUSTED_PEER = "198.18.0.7"
_TRUSTED_PEER = "10.0.0.1"


def _config(**overrides: Any) -> GatewayConfig:
    """直构网关配置（可信代理缺省只信回环）."""
    return GatewayConfig(**overrides)


def _decision(rule_id: str = "default", principal: TokenPayload | None = None) -> GatewayDecision:
    """构造准入决策（豁免限流：rate=None）."""
    return GatewayDecision(rule_id=rule_id, principal=principal, rate=None)


class _Harness:
    """中间件替身与可观察副作用的集合."""

    def __init__(self, *, config: GatewayConfig | None = None, decision: GatewayDecision | None = None) -> None:
        self.config = config or _config()
        self.service = AsyncMock(spec=APISecurityServicePort)
        self.service.evaluate.return_value = decision or _decision()
        self.authenticate = AsyncMock()
        self.metrics = mock.Mock(spec=ExceptionMetricsPort)
        # get_metrics 回调可整体替换：换指标替身，或置 None 验证无指标端口时的拒绝渲染
        self.get_metrics: Callable[[], Any] = lambda: self.metrics
        self.render_calls: list[tuple[Any, str, dict[str, Any]]] = []

    def middleware_kwargs(self) -> dict[str, Any]:
        """add_middleware 的关键字实参."""
        return {
            "get_service": lambda: self.service,
            "authenticate": self.authenticate,
            "config": self.config,
            "render_error": self._render,
            "get_metrics": self.get_metrics,
        }

    def _render(self, exc: Any, request_id: str, **kwargs: Any) -> JSONResponse:
        """记录调用并以共享构造函数渲染."""
        self.render_calls.append((exc, request_id, kwargs))
        return build_domain_error_response(exc, request_id, **kwargs)

    def app(self, *, probe: Any = None) -> FastAPI:
        """构造挂了网关中间件与探测路由的应用."""
        from src.interfaces.api.middleware.api_gateway import ApiGatewayMiddleware

        application = FastAPI()
        application.add_middleware(ApiGatewayMiddleware, **self.middleware_kwargs())

        @application.get(_PROBE_PATH)
        async def route(request: Request) -> dict[str, Any]:
            from src.interfaces.api.auth_context import get_published_auth_result

            published = get_published_auth_result("tok")
            if probe is not None:
                payload: dict[str, Any] = await probe(request, published)
                return payload
            return {"published": published is not None}

        return application

    async def request(
        self,
        path: str = _PROBE_PATH,
        *,
        peer: str = _UNTRUSTED_PEER,
        headers: dict[str, str] | None = None,
        probe: Any = None,
    ) -> httpx.Response:
        """以直设对端的 ASGITransport 发一次请求."""
        async with httpx.AsyncClient(
            transport=ASGITransport(app=self.app(probe=probe), client=(peer, 40000)), base_url="http://testserver"
        ) as client:
            return await client.get(path, headers=headers or {})

    def captured(self) -> GatewayRequest:
        """取传给 evaluate 的 GatewayRequest."""
        captured: GatewayRequest = self.service.evaluate.await_args.args[0]
        return captured


# ---------------------------------------------------------------------------
# Bearer 提取
# ---------------------------------------------------------------------------


class TestBearerExtraction:
    """Bearer 提取复用路由级的同一实现."""

    @pytest.mark.parametrize(
        ("authorization", "expected"),
        [
            ("Bearer abc.def.ghi", "abc.def.ghi"),
            ("Bearer  x", " x"),
            ("bearer abc", "abc"),
            ("BEARER abc", "abc"),
            ("Bearer", ""),
            ("Basic abc", ""),
            ("BEARER\tabc", ""),
            ("", ""),
        ],
    )
    async def test_token_extraction_matches_route_level(self, authorization: str, expected: str) -> None:
        """按首个空格切分、scheme 大小写不敏感、其余原样（不 strip、不截断）."""
        harness = _Harness()
        await harness.request(headers={"Authorization": authorization})
        assert harness.captured().token == expected

    async def test_no_authorization_header_yields_none(self) -> None:
        """无 Authorization 头 → token 为 None."""
        harness = _Harness()
        await harness.request()
        assert harness.captured().token is None

    async def test_repeated_authorization_headers_take_the_first(self) -> None:
        """重复的 Authorization 头取第一个（与 Starlette Headers.get 同语义）."""
        harness = _Harness()
        app = harness.app()

        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            request = client.build_request("GET", _PROBE_PATH)
            request.headers = httpx.Headers(
                [("authorization", "Bearer first"), ("authorization", "Bearer second")], encoding="utf-8"
            )
            await client.send(request)
        assert harness.captured().token == "first"

    @pytest.mark.parametrize(
        "authorization",
        ["Bearer abc.def.ghi", "Bearer  x", "bearer abc", "BEARER abc", "Bearer", "Basic abc", "BEARER\tabc", "", "Bearer a b"],
    )
    async def test_gateway_token_string_equals_route_level_scheme_extraction(self, authorization: str) -> None:
        """网关提取的令牌串与路由级 OAuth2PasswordBearer 逐字节相同（空头的差异只在 None 与空串，均为假值）."""
        from fastapi.security import OAuth2PasswordBearer

        from src.interfaces.api.middleware.api_gateway import extract_bearer_token

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": b"",
            "headers": [(b"authorization", authorization.encode("latin-1"))],
        }
        request = Request(scope)
        route_level = await OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)(request)
        gateway_level = extract_bearer_token(request.headers)
        assert (gateway_level or None) == (route_level or None)
        assert bool(gateway_level) == bool(route_level)


# ---------------------------------------------------------------------------
# 体量上限
# ---------------------------------------------------------------------------


class TestRequestSizeLimits:
    """请求行与请求头体量上限：在网关服务之前判定、对豁免路由同样生效."""

    async def test_request_line_over_8_kib_is_rejected_before_service(self) -> None:
        """请求行 > 8 KiB → 400，stage=request_size，网关服务未被调用."""
        harness = _Harness()
        response = await harness.request("/api/v1/system/health?q=" + "a" * 9000)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "EXCEPTION_502"
        assert response.json()["error"]["context"]["stage"] == "request_size"
        harness.service.evaluate.assert_not_awaited()

    async def test_request_line_limit_applies_to_exempt_routes(self) -> None:
        """健康检查的请求行超限同样被拒（体量判定先于一切阶段）."""
        harness = _Harness()
        response = await harness.request("/api/v1/system/health?" + "b" * 9000)
        assert response.status_code == 400
        harness.service.evaluate.assert_not_awaited()

    async def test_header_count_over_100_is_rejected(self) -> None:
        """请求头 > 100 个 → 400（httpx 自带 5 个头：自定义头 96 个恰越界）."""
        harness = _Harness()
        headers = {f"x-probe-{index}": "v" for index in range(96)}
        response = await harness.request(headers=headers)
        assert response.status_code == 400
        assert response.json()["error"]["context"]["stage"] == "request_size"
        harness.service.evaluate.assert_not_awaited()

    async def test_header_count_at_boundary_passes(self) -> None:
        """自定义头 95 个恰在边界（合计 100 个）→ 放行到网关服务."""
        harness = _Harness()
        headers = {f"x-probe-{index}": "v" for index in range(95)}
        response = await harness.request(headers=headers)
        assert response.status_code == 200
        harness.service.evaluate.assert_awaited_once()

    async def test_headers_total_over_16_kib_is_rejected_including_authorization_and_cookie(self) -> None:
        """请求头合计 > 16 KiB → 400；合计含 Authorization 与 Cookie."""
        harness = _Harness()
        headers = {"Authorization": "Bearer " + "a" * 6000, "Cookie": "session=" + "c" * 6000, "x-big": "z" * 5000}
        response = await harness.request(headers=headers)
        assert response.status_code == 400
        assert response.json()["error"]["context"]["stage"] == "request_size"
        harness.service.evaluate.assert_not_awaited()


# ---------------------------------------------------------------------------
# 可信代理解析（纯函数直测）
# ---------------------------------------------------------------------------


def _resolve(peer: str | None, forwarded: list[str], trusted: tuple[str, ...] = ("127.0.0.0/8", "::1")) -> str:
    """直调可信代理解析函数."""
    from src.interfaces.api.middleware.api_gateway import resolve_client_ip

    return resolve_client_ip(peer, forwarded, tuple(ipaddress.ip_network(item) for item in trusted))


class TestTrustedProxyResolution:
    """可信代理解析规则（AC-6）."""

    def test_untrusted_peer_ignores_forwarded_header(self) -> None:
        """直连对端不在可信代理列表 → 取直连对端并忽略 X-Forwarded-For."""
        assert _resolve("198.18.0.7", ["1.2.3.4"]) == "198.18.0.7"

    def test_trusted_peer_multihop_chain_picks_rightmost_untrusted(self) -> None:
        """可信对端多级链自右向左取第一个非可信地址：198.51.100.7, 203.0.113.9, 10.0.0.1 → 203.0.113.9."""
        assert _resolve("10.0.0.1", ["198.51.100.7, 203.0.113.9, 10.0.0.1"], ("10.0.0.0/8",)) == "203.0.113.9"

    def test_chain_split_across_header_lines_resolves_identically(self) -> None:
        """把同一链拆成两个头行发送——结果与单行一致（全部头值逗号拼接后切分；只取首个头行会得 198.51.100.7）."""
        assert _resolve("10.0.0.1", ["198.51.100.7", "203.0.113.9, 10.0.0.1"], ("10.0.0.0/8",)) == "203.0.113.9"
        assert _resolve("10.0.0.1", ["198.51.100.7, 203.0.113.9", "10.0.0.1"], ("10.0.0.0/8",)) == "203.0.113.9"

    def test_items_are_stripped_before_parsing(self) -> None:
        """每项剥离首尾空格与制表符再解析（「逗号 + 空格」是常见形态）."""
        assert _resolve("10.0.0.1", ["\t198.51.100.7 ,\t203.0.113.9 , 10.0.0.1 "], ("10.0.0.0/8",)) == "203.0.113.9"

    def test_all_trusted_chain_falls_back_to_zero_address(self, caplog: pytest.LogCaptureFixture) -> None:
        """链上全部可信 → 0.0.0.0 并记 WARNING（含直连对端地址）."""
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            assert _resolve("10.9.9.1", ["10.0.0.2, 10.0.0.3"], ("10.0.0.0/8",)) == "0.0.0.0"
        assert any("10.9.9.1" in record.getMessage() for record in caplog.records)

    @pytest.mark.parametrize(
        "forwarded", [["unknown, 198.51.100.7"], ["198.51.100.7, unknown"], [" , "], ["10.0.0.5:8080"], ["[2001:db8::1]"]]
    )
    def test_unparseable_item_makes_whole_chain_untrusted(self, forwarded: list[str]) -> None:
        """含不可解析项（任一位置）→ 整链不可信 → 0.0.0.0；先对全部项解析，再自右向左选取."""
        assert _resolve("10.9.9.2", forwarded, ("10.0.0.0/8",)) == "0.0.0.0"

    @pytest.mark.parametrize("forwarded", [[], [""], ["   "], ["\t"]])
    def test_missing_or_blank_header_silently_uses_peer(self, forwarded: list[str], caplog: pytest.LogCaptureFixture) -> None:
        """头缺失或全部头值剥离空白后为空串 → 静默取直连对端、不告警."""
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            assert _resolve("10.9.9.3", forwarded, ("10.0.0.0/8",)) == "10.9.9.3"
        assert not caplog.records

    def test_non_ip_peer_falls_back_and_ignores_forwarded_header(self) -> None:
        """非 IP 对端 → 0.0.0.0 且不信任转发头."""
        assert _resolve("testclient", ["1.2.3.4"], ("10.0.0.0/8",)) == "0.0.0.0"

    def test_none_peer_falls_back(self) -> None:
        """scope["client"] 为 None → 0.0.0.0."""
        assert _resolve(None, ["1.2.3.4"]) == "0.0.0.0"

    def test_ipv4_mapped_peer_is_normalized_into_loopback_range(self) -> None:
        """::ffff:127.0.0.1 归一后落在回环网段——被当作可信代理."""
        assert _resolve("::ffff:127.0.0.1", ["198.51.100.7"]) == "198.51.100.7"

    def test_ipv6_client_address_is_canonical_and_not_prefixed_to_64(self) -> None:
        """IPv6 客户端地址取小写压缩的规范形态、不折叠 /64——折叠只在网关服务拼限流键时做
        （先折叠会让指标白名单里窄于 /64 的条目永不命中）."""
        assert _resolve("10.0.0.1", ["2001:DB8:1:2:ABCD::1"], ("10.0.0.0/8",)) == "2001:db8:1:2:abcd::1"

    def test_ipv6_loopback_peer_is_a_trusted_proxy(self) -> None:
        """IPv6 回环对端在缺省可信代理内：取转发链上的客户端地址（对端先被 /64 折叠会让 ::1 永不命中）."""
        assert _resolve("::1", ["198.51.100.7"]) == "198.51.100.7"

    def test_ipv6_loopback_peer_without_forwarded_header_is_the_client(self) -> None:
        """IPv6 回环对端不带转发头：客户端地址即该对端（未折叠，指标限源可按 ::1 放行）."""
        assert _resolve("::1", []) == "::1"

    def test_ipv6_trusted_proxy_narrower_than_64_is_honoured_in_chain(self) -> None:
        """可信代理是 /128 的 IPv6 地址：两跳链自右向左跳过它，取客户端地址."""
        assert _resolve("2001:db8::10", ["198.51.100.7, 2001:db8::10"], ("2001:db8::10/128",)) == "198.51.100.7"

    def test_ipv6_proxy_network_wider_than_64_keeps_full_client_address(self) -> None:
        """可信代理为宽于 /64 的网段（/56）：对端在其内即被信任，客户端地址保留完整形态（不折叠）."""
        assert _resolve("2001:db8:1::1", ["2001:db9::1"], ("2001:db8:1::/56",)) == "2001:db9::1"

    def test_fallback_warning_is_rate_limited_per_peer(self, caplog: pytest.LogCaptureFixture) -> None:
        """回退告警按对端限频：同一对端一分钟内多次回退只记一条."""
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            for _ in range(3):
                assert _resolve("10.9.9.4", ["10.0.0.2"], ("10.0.0.0/8",)) == "0.0.0.0"
        warnings = [record for record in caplog.records if "10.9.9.4" in record.getMessage()]
        assert len(warnings) == 1

    def test_different_peers_warn_independently(self, caplog: pytest.LogCaptureFixture) -> None:
        """不同对端各自告警."""
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            _resolve("10.9.9.5", ["10.0.0.2"], ("10.0.0.0/8",))
            _resolve("10.9.9.6", ["10.0.0.2"], ("10.0.0.0/8",))
        assert len([record for record in caplog.records if "10.9.9." in record.getMessage()]) == 2


# ---------------------------------------------------------------------------
# 可信代理解析（经真实请求）
# ---------------------------------------------------------------------------


class TestTrustedProxyViaRequests:
    """可信代理解析经 ASGITransport 直设对端."""

    async def test_untrusted_peer_cannot_forge_new_bucket(self) -> None:
        """不可信对端伪造 X-Forwarded-For 不生效：客户端地址为对端."""
        harness = _Harness()
        await harness.request(peer=_UNTRUSTED_PEER, headers={"X-Forwarded-For": "1.2.3.4"})
        assert harness.captured().client_ip == _UNTRUSTED_PEER

    async def test_trusted_peer_uses_forwarded_chain(self) -> None:
        """可信对端：按转发链解析."""
        harness = _Harness(config=_config(trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),)))
        await harness.request(peer=_TRUSTED_PEER, headers={"X-Forwarded-For": "198.51.100.7, 203.0.113.9, 10.0.0.1"})
        assert harness.captured().client_ip == "203.0.113.9"

    async def test_non_ip_peer_falls_back_to_zero_address(self) -> None:
        """非 IP 对端经真实请求同样回退 0.0.0.0（以自定义 transport 直设对端为非 IP 字符串）."""
        harness = _Harness()
        async with httpx.AsyncClient(
            transport=ASGITransport(app=harness.app(), client=("testclient", 50000)), base_url="http://testserver"
        ) as client:
            await client.get(_PROBE_PATH, headers={"X-Forwarded-For": "1.2.3.4"})
        assert harness.captured().client_ip == "0.0.0.0"

    async def test_trusted_ipv6_loopback_peer_forwards_full_client_address(self) -> None:
        """可信 IPv6 回环对端：传给准入判定的客户端地址是转发链上的完整地址（适配边界不折叠 /64）."""
        harness = _Harness()
        await harness.request(peer="::1", headers={"X-Forwarded-For": "2001:DB8:1:2:ABCD::1"})
        assert harness.captured().client_ip == "2001:db8:1:2:abcd::1"

    async def test_ipv6_loopback_peer_without_forwarded_header_is_the_client_address(self) -> None:
        """IPv6 回环对端不带转发头：客户端地址就是 ::1（未折叠，指标端点限源可据此放行）."""
        harness = _Harness()
        await harness.request(peer="::1")
        assert harness.captured().client_ip == "::1"

    async def test_untrusted_ipv6_peer_passes_full_address(self) -> None:
        """不可信 IPv6 对端带伪造转发头：客户端地址为对端的完整地址（接口标识不丢失）."""
        harness = _Harness()
        await harness.request(peer="2001:db8:1:2::9", headers={"X-Forwarded-For": "1.2.3.4"})
        assert harness.captured().client_ip == "2001:db8:1:2::9"


# ---------------------------------------------------------------------------
# 检视目标
# ---------------------------------------------------------------------------


class TestInspectionTargets:
    """检视目标：原始与解码形态、重复头逐个取值、豁免 Authorization 与 Cookie."""

    async def test_targets_cover_raw_decoded_and_query_forms(self) -> None:
        """含原始路径、解码路径、查询串原始形态与按表单规则解码的形态."""
        harness = _Harness()
        await harness.request("/api/v1/search?q=%E6%88%98%E7%95%A5+%E8%A7%84%E5%88%92&lang=zh")
        targets = harness.captured().inspection_targets
        assert "/api/v1/search" in targets
        assert "q=%E6%88%98%E7%95%A5+%E8%A7%84%E5%88%92&lang=zh" in targets
        assert "q=战略 规划&lang=zh" in targets

    async def test_query_is_decoded_at_most_two_layers(self) -> None:
        """查询串按表单规则解码、至多两层（双重编码形态在第二层露出），且目标不重复."""
        harness = _Harness()
        await harness.request("/api/v1/search?next=%252e%252e%252fetc%252fpasswd")
        targets = harness.captured().inspection_targets
        assert "next=%252e%252e%252fetc%252fpasswd" in targets
        assert "next=%2e%2e%2fetc%2fpasswd" in targets
        assert "next=../etc/passwd" in targets
        assert len(targets) == len(set(targets))

    async def test_headers_are_inspected_individually_except_authorization_and_cookie(self) -> None:
        """同名重复的头逐个取值；Authorization 与 Cookie 不进检视目标."""
        harness = _Harness()
        app = harness.app()
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            request = client.build_request("GET", _PROBE_PATH)
            request.headers = httpx.Headers(
                [
                    ("x-tag", "alpha"),
                    ("x-tag", "beta"),
                    ("authorization", "Bearer secret-token"),
                    ("cookie", "sid=secret-cookie"),
                ],
                encoding="utf-8",
            )
            await client.send(request)
        targets = harness.captured().inspection_targets
        assert "alpha" in targets and "beta" in targets
        assert not any("secret-token" in target or "secret-cookie" in target for target in targets)

    async def test_raw_path_excludes_query_string(self) -> None:
        """原始路径取 raw_path 并按首个 ? 截断——不含查询串."""
        harness = _Harness()
        await harness.request("/api/v1/documents/%61bc?q=1")
        captured = harness.captured()
        assert captured.raw_path == "/api/v1/documents/%61bc"
        assert captured.path == "/api/v1/documents/abc"
        assert "/api/v1/documents/%61bc" in captured.inspection_targets
        assert "/api/v1/documents/abc" in captured.inspection_targets


# ---------------------------------------------------------------------------
# 请求体形态
# ---------------------------------------------------------------------------


class TestRequestBodyShape:
    """Content-Length 缺省、Transfer-Encoding 与不可解析的声明长度."""

    async def test_no_content_length_yields_none(self) -> None:
        """无 Content-Length、无 Transfer-Encoding → content_length=None、chunked=False."""
        harness = _Harness()
        await harness.request()
        assert harness.captured().content_length is None
        assert harness.captured().chunked is False

    async def test_content_length_is_parsed(self) -> None:
        """可解析的 Content-Length → 整数."""
        harness = _Harness()
        await harness.request(headers={"Content-Length": "123"})
        assert harness.captured().content_length == 123
        assert harness.captured().chunked is False

    async def test_transfer_encoding_sets_chunked_even_with_content_length(self) -> None:
        """带 Transfer-Encoding 时 chunked=True（同时带 Content-Length 亦然）."""
        harness = _Harness()
        await harness.request(headers={"Transfer-Encoding": "chunked", "Content-Length": "123"})
        assert harness.captured().chunked is True

    @pytest.mark.parametrize("value", ["abc", "-1", "12 34", "1.5"])
    async def test_unparseable_or_negative_content_length_sets_chunked(self, value: str) -> None:
        """声明长度无法解析为非负整数 → chunked=True、content_length=None."""
        harness = _Harness()
        await harness.request(headers={"Content-Length": value})
        assert harness.captured().chunked is True
        assert harness.captured().content_length is None

    async def test_content_length_with_surrounding_whitespace_is_parsed(self) -> None:
        """两侧空白容忍（剥离后可解析）."""
        harness = _Harness()
        await harness.request(headers={"Content-Length": " 123 "})
        assert harness.captured().content_length == 123
        assert harness.captured().chunked is False


# ---------------------------------------------------------------------------
# 认证结果发布与调用约束
# ---------------------------------------------------------------------------


class TestAuthPublication:
    """认证结果在 call_next 之前发布；中间件不读取请求体."""

    async def test_decision_principal_is_published_before_downstream(self) -> None:
        """evaluate 返回的 principal 以令牌为键在 call_next 之前发布——探测路由内取得到同一对象."""
        principal = TokenPayload.__new__(TokenPayload)
        harness = _Harness(decision=_decision(principal=principal))

        async def probe(request: Request, published: Any) -> dict[str, Any]:
            return {"same": published is principal}

        response = await harness.request(headers={"Authorization": "Bearer tok"}, probe=probe)
        assert response.json() == {"same": True}

    async def test_request_adaptation_never_reads_body(self) -> None:
        """请求适配不调用 request.body()/request.stream()——只依据 Content-Length 与 Transfer-Encoding 头.

        直测适配函数：BaseHTTPMiddleware 框架层会为下游缓存请求体（_CachedRequest 调 stream），
        经真实请求断言会误抓框架行为。
        """
        from src.interfaces.api.middleware.api_gateway import build_gateway_request

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/documents",
            "query_string": b"",
            "headers": [(b"content-length", b"10")],
            "client": (_UNTRUSTED_PEER, 40000),
        }
        with (
            mock.patch.object(Request, "body", side_effect=AssertionError("body read")),
            mock.patch.object(Request, "stream", side_effect=AssertionError("stream read")),
        ):
            gateway_request = build_gateway_request(Request(scope), ())
        assert gateway_request.content_length == 10
        assert gateway_request.chunked is False

    async def test_service_is_resolved_lazily_per_request(self) -> None:
        """get_service 在请求到来才解析，每请求恰一次."""
        harness = _Harness()
        calls = []

        def get_service() -> Any:
            calls.append(1)
            return harness.service

        from src.interfaces.api.middleware.api_gateway import ApiGatewayMiddleware

        app = FastAPI()
        app.add_middleware(
            ApiGatewayMiddleware,
            get_service=get_service,
            authenticate=harness.authenticate,
            config=harness.config,
            render_error=harness._render,
            get_metrics=lambda: harness.metrics,
        )

        @app.get(_PROBE_PATH)
        async def route() -> dict[str, bool]:
            return {"ok": True}

        assert calls == []
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            await client.get(_PROBE_PATH)
        assert calls == [1]


# ---------------------------------------------------------------------------
# 响应格式化（循环 C）
# ---------------------------------------------------------------------------

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
_CSP = "default-src 'none'; frame-ancestors 'none'"
_HSTS = "max-age=31536000; includeSubDomains"
_DOCS_PATHS = frozenset({"/docs", "/redoc", "/openapi.json"})
_RESET_AT = "2026-01-01T00:01:00+00:00"
_RESET_EPOCH = str(int(datetime(2026, 1, 1, 0, 1, tzinfo=UTC).timestamp()))


def _rate(allowed: bool = True, remaining: int = 3, limit: int = 100, retry_after: int = 0) -> RateLimitResult:
    """限流结果."""
    return RateLimitResult(
        allowed=allowed, remaining=remaining, limit=limit, reset_at=_RESET_AT, retry_after_seconds=retry_after
    )


def _rejecting(exc: BaseException, *, config: GatewayConfig | None = None) -> _Harness:
    """网关服务抛出给定异常的替身."""
    harness = _Harness(config=config)
    harness.service.evaluate.side_effect = exc
    return harness


def _rejections() -> dict[str, tuple[BaseException, int, str, str]]:
    """十一类拒绝出口：名称 → (异常, 期望状态码, 期望 X-Error-Code, 期望日志阶段)."""
    from src.domain.exceptions import (
        GatewayInjectionDetectedError,
        GatewayLengthRequiredError,
        GatewayMalformedRequestError,
        GatewayPayloadTooLargeError,
        GatewayRateLimitedError,
        NotFoundError,
        PermissionDeniedError,
        ServiceUnavailableError,
    )

    authentication = AuthenticationError("bad token")
    return {
        "path_validation": (GatewayMalformedRequestError(stage="path_validation"), 400, "EXCEPTION_502", "path_validation"),
        "length_required": (GatewayLengthRequiredError(limit=2), 411, "EXCEPTION_505", "body_size_limit"),
        "payload_too_large": (GatewayPayloadTooLargeError(limit=2), 413, "EXCEPTION_504", "body_size_limit"),
        "injection": (GatewayInjectionDetectedError(), 403, "EXCEPTION_503", "injection_detection"),
        "rate_limited": (
            GatewayRateLimitedError(tier="ip", limit=100, retry_after=7, reset_at=_RESET_AT),
            429,
            "EXCEPTION_501",
            "rate_limit",
        ),
        "authentication": (authentication, 401, "EXCEPTION_205", "authentication"),
        "role_routing": (PermissionDeniedError(context={"stage": "role_routing"}), 403, "EXCEPTION_204", "role_routing"),
        "metrics_source_network": (
            PermissionDeniedError(context={"stage": "metrics_source_network"}),
            403,
            "EXCEPTION_204",
            "metrics_source_network",
        ),
        "docs_disabled": (NotFoundError("Not Found"), 404, "EXCEPTION_202", "docs_disabled"),
        "rate_limit_store": (
            ServiceUnavailableError(context={"component": "rate_limiter_store"}),
            503,
            "EXCEPTION_303",
            "rate_limit_store",
        ),
    }


class TestAllowedResponseHeaders:
    """放行响应的 X-RateLimit-* 与安全头."""

    async def test_allowed_response_carries_rate_limit_headers_and_security_headers(self) -> None:
        """放行响应带 X-RateLimit-Limit/-Remaining/-Reset（Reset 为桶回满时刻的 UTC 纪元秒）与三个安全头."""
        harness = _Harness(decision=GatewayDecision(rule_id="default", principal=None, rate=_rate()))
        response = await harness.request()
        assert response.status_code == 200
        assert response.headers["X-RateLimit-Limit"] == "100"
        assert response.headers["X-RateLimit-Remaining"] == "3"
        assert response.headers["X-RateLimit-Reset"] == _RESET_EPOCH
        for name, value in _SECURITY_HEADERS.items():
            assert response.headers[name] == value
        assert response.headers["Content-Security-Policy"] == _CSP
        assert "Retry-After" not in response.headers
        assert "Strict-Transport-Security" not in response.headers

    async def test_exempt_route_has_no_rate_limit_headers(self) -> None:
        """rate 为 None（豁免路由的决策）时不带 X-RateLimit-*."""
        harness = _Harness(decision=_decision(rule_id="health"))
        response = await harness.request()
        assert response.status_code == 200
        assert "X-RateLimit-Limit" not in response.headers

    async def test_api_responses_get_no_store_cache_control(self) -> None:
        """/api/v1/** 响应未自带 Cache-Control 时补 no-store."""
        harness = _Harness()
        response = await harness.request()
        assert response.headers["Cache-Control"] == "no-store"

    async def test_existing_cache_control_is_preserved(self) -> None:
        """下游自带的 Cache-Control 不被覆盖."""
        harness = _Harness()

        async def probe(request: Request, published: Any) -> JSONResponse:
            return JSONResponse({"ok": True}, headers={"Cache-Control": "max-age=60"})

        response = await harness.request(probe=probe)
        assert response.headers["Cache-Control"] == "max-age=60"

    @pytest.mark.parametrize("path", sorted(_DOCS_PATHS))
    async def test_docs_paths_are_exempt_from_csp(self, path: str) -> None:
        """CSP 对 docs 规则的三条路径豁免；其余安全头照常."""
        harness = _Harness(decision=_decision(rule_id="docs"))

        async def probe(request: Request, published: Any) -> dict[str, bool]:
            return {"ok": True}

        app = harness.app(probe=probe)
        for route in list(app.router.routes):
            if getattr(route, "path", None) == _PROBE_PATH:
                app.router.routes.remove(route)
        app.get(path)(lambda: {"ok": True})
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            response = await client.get(path)
        assert response.status_code == 200
        assert "Content-Security-Policy" not in response.headers
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "Cache-Control" not in response.headers

    async def test_oauth_redirect_path_gets_csp(self) -> None:
        """/docs/oauth2-redirect 不在豁免名单：带 CSP."""
        harness = _Harness()

        async def probe(request: Request, published: Any) -> dict[str, bool]:
            return {"ok": True}

        app = harness.app(probe=probe)
        app.get("/docs/oauth2-redirect")(lambda: {"ok": True})
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            response = await client.get("/docs/oauth2-redirect")
        assert response.headers["Content-Security-Policy"] == _CSP

    async def test_hsts_only_when_enabled(self) -> None:
        """HSTS 仅在开关开启时下发."""
        disabled = await _Harness().request()
        assert "Strict-Transport-Security" not in disabled.headers
        enabled = await _Harness(config=_config(hsts_enabled=True)).request()
        assert enabled.headers["Strict-Transport-Security"] == _HSTS

    async def test_gateway_overrides_weaker_security_headers_set_downstream(self) -> None:
        """下游自设较弱的安全头与 CSP 被网关强制覆写；Cache-Control 自带时不被覆盖."""

        async def probe(request: Request, published: Any) -> JSONResponse:
            return JSONResponse(
                {"ok": True},
                headers={
                    "X-Content-Type-Options": "",
                    "X-Frame-Options": "SAMEORIGIN",
                    "Referrer-Policy": "unsafe-url",
                    "Content-Security-Policy": "default-src *",
                    "Cache-Control": "max-age=60",
                },
            )

        response = await _Harness().request(probe=probe)
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["Content-Security-Policy"] == _CSP
        assert response.headers["Cache-Control"] == "max-age=60"

    async def test_hsts_overrides_weaker_downstream_value(self) -> None:
        """开关开启时 HSTS 由网关强制下发：下游自设的较弱取值（max-age=0）被覆写."""

        async def probe(request: Request, published: Any) -> JSONResponse:
            return JSONResponse({"ok": True}, headers={"Strict-Transport-Security": "max-age=0"})

        response = await _Harness(config=_config(hsts_enabled=True)).request(probe=probe)
        assert response.headers["Strict-Transport-Security"] == _HSTS


class _ProbeCounter:
    """探测路由调用计数器."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, request: Request, published: Any) -> dict[str, bool]:
        self.calls += 1
        return {"ok": True}


class TestRejectionRendering:
    """十二类出口：状态码、统一错误体、X-Error-Code、不触达下游、单次计数."""

    @pytest.mark.parametrize("name", sorted(_rejections()))
    async def test_service_rejections_render_unified_error(self, name: str) -> None:
        """网关服务抛出的十类拒绝：状态码、错误体、X-Error-Code；探测路由未被调用；指标对该异常恰计数一次."""
        exc, status_code, error_code, _stage = _rejections()[name]
        harness = _rejecting(exc)
        probe = _ProbeCounter()
        metrics = mock.Mock(spec=ExceptionMetricsPort)
        harness.get_metrics = lambda: metrics
        response = await harness.request(headers={"Authorization": "Bearer secret-token"}, probe=probe)
        assert response.status_code == status_code, name
        body = response.json()
        assert set(body) == {"error", "request_id"}, name
        assert body["error"]["code"] == error_code, name
        assert body["request_id"] == "unknown", name
        assert response.headers["X-Error-Code"] == error_code, name
        assert probe.calls == 0, name
        metrics.record_exception.assert_called_once_with(type(exc).__name__, error_code), name
        assert "secret-token" not in response.text, name

    async def test_request_size_rejection_is_rendered_and_counted(self) -> None:
        """适配器层的 request_size（不经 evaluate）同样经 render_error 渲染并计数."""
        harness = _Harness()
        metrics = mock.Mock(spec=ExceptionMetricsPort)
        harness.get_metrics = lambda: metrics
        response = await harness.request(headers={"x-big": "z" * 17000})
        assert response.status_code == 400
        assert response.json()["error"]["context"]["stage"] == "request_size"
        assert response.headers["X-Error-Code"] == "EXCEPTION_502"
        harness.service.evaluate.assert_not_awaited()
        assert len(harness.render_calls) == 1
        assert harness.render_calls[0][0].context["stage"] == "request_size"
        assert harness.render_calls[0][2] == {"metrics": metrics}
        metrics.record_exception.assert_called_once_with("GatewayMalformedRequestError", "EXCEPTION_502")

    async def test_rejections_render_without_metrics(self) -> None:
        """get_metrics 为 None 时拒绝照常渲染、不抛错（向 render_error 传 metrics=None）."""
        harness = _rejecting(_rejections()["path_validation"][0])
        harness.get_metrics = lambda: None
        response = await harness.request()
        assert response.status_code == 400
        assert harness.render_calls[0][2] == {"metrics": None}

    async def test_rate_limit_rejection_carries_retry_after_and_rate_headers(self) -> None:
        """429 带 Retry-After（= context.retry_after）与完整的 X-RateLimit-*（-Remaining 为 0）."""
        harness = _rejecting(_rejections()["rate_limited"][0])
        response = await harness.request()
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "7"
        assert response.headers["X-RateLimit-Limit"] == "100"
        assert response.headers["X-RateLimit-Remaining"] == "0"
        assert response.headers["X-RateLimit-Reset"] == _RESET_EPOCH
        for name, value in _SECURITY_HEADERS.items():
            assert response.headers[name] == value

    @pytest.mark.parametrize("name", sorted(set(_rejections()) - {"rate_limited"}))
    async def test_other_rejections_have_neither_retry_after_nor_rate_headers(self, name: str) -> None:
        """非 429 的拒绝出口不带 Retry-After 与 X-RateLimit-*."""
        exc, _status_code, _error_code, _stage = _rejections()[name]
        response = await _rejecting(exc).request()
        assert "Retry-After" not in response.headers, name
        assert "X-RateLimit-Limit" not in response.headers, name

    async def test_rejections_carry_security_headers(self) -> None:
        """拒绝响应同样带三个安全头、CSP 与 /api/v1 的 no-store."""
        response = await _rejecting(_rejections()["path_validation"][0]).request()
        for name, value in _SECURITY_HEADERS.items():
            assert response.headers[name] == value
        assert response.headers["Content-Security-Policy"] == _CSP
        assert response.headers["Cache-Control"] == "no-store"

    async def test_request_id_is_taken_from_state(self) -> None:
        """request_id 取自 request.state（外层中间件注入）."""
        harness = _rejecting(_rejections()["path_validation"][0])
        app = harness.app()

        @app.middleware("http")
        async def set_request_id(request: Request, call_next: Any) -> Any:
            request.state.request_id = "req-abc-123"
            return await call_next(request)

        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            response = await client.get(_PROBE_PATH)
        assert response.json()["request_id"] == "req-abc-123"
        assert harness.render_calls[0][1] == "req-abc-123"


class TestGatewayRejectionRendering:
    """W-08：网关 500 兜底一致性——体含 ``error.context = {}`` 与清洗后 ``request_id``，响应头含 ``X-Error-Code`` 与
    ``X-Request-ID``，日志保留 ``_quoted(request_id)``（清偿 7-5-DF1 / 7-5-DF2 / 7-3-DF30）."""

    async def test_non_domain_exception_renders_500_shape(self) -> None:
        """500 + EXCEPTION_999（体与 X-Error-Code 同路由级形态：code/message/context，另补 request_id）、
        X-Request-ID 头、ERROR 日志、直接计数."""
        harness = _rejecting(RuntimeError("boom"))
        metrics = mock.Mock(spec=ExceptionMetricsPort)
        harness.get_metrics = lambda: metrics
        with mock.patch("src.interfaces.api.middleware.api_gateway.logger") as logger:
            response = await harness.request()
        assert response.status_code == 500
        assert response.json() == {
            "error": {"code": "EXCEPTION_999", "message": "Internal server error", "context": {}},
            "request_id": "unknown",
        }
        assert response.headers["X-Error-Code"] == "EXCEPTION_999"
        assert response.headers["X-Request-ID"] == "unknown"
        logger.exception.assert_called_once()
        assert harness.render_calls == []
        metrics.record_exception.assert_called_once_with("RuntimeError", None)
        for name, value in _SECURITY_HEADERS.items():
            assert response.headers[name] == value

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("req-abc-123", "req-abc-123"), ("x" * 128, "x" * 128), ("bad id", "unknown"), ("x" * 129, "unknown")],
        ids=["legal", "legal-max-length", "whitespace", "over-length"],
    )
    async def test_500_fallback_echoes_sanitized_request_id_in_header_and_body(self, raw: str, expected: str) -> None:
        """state 带合法 request_id → 原样回显；非法值 → 网关回退 unknown；响应头与响应体恒一致."""
        harness = _rejecting(RuntimeError("boom"))
        app = harness.app()

        @app.middleware("http")
        async def set_request_id(request: Request, call_next: Any) -> Any:
            request.state.request_id = raw
            return await call_next(request)

        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            response = await client.get(_PROBE_PATH)

        assert response.status_code == 500
        assert response.json()["request_id"] == expected
        assert response.headers["X-Request-ID"] == expected

    async def test_domain_rejection_echoes_request_id_in_header_and_body(self) -> None:
        """领域拒绝经共享构造函数渲染：X-Request-ID 头与体一致（与 500 兜底同形态）."""
        harness = _rejecting(_rejections()["path_validation"][0])
        app = harness.app()

        @app.middleware("http")
        async def set_request_id(request: Request, call_next: Any) -> Any:
            request.state.request_id = "bad id"
            return await call_next(request)

        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            response = await client.get(_PROBE_PATH)

        assert response.status_code == 400
        assert response.json()["request_id"] == "unknown"
        assert response.headers["X-Request-ID"] == "unknown"
        assert harness.render_calls[0][1] == "unknown"

    async def test_internal_error_has_neither_retry_after_nor_rate_headers(self) -> None:
        """500 兜底出口不带 Retry-After 与 X-RateLimit-*（该组头只出现在放行响应与 429 上）."""
        response = await _rejecting(RuntimeError("boom")).request()
        assert "Retry-After" not in response.headers
        assert "X-RateLimit-Limit" not in response.headers
        assert "X-RateLimit-Remaining" not in response.headers
        assert "X-RateLimit-Reset" not in response.headers


class TestRejectionLogging:
    """拒绝日志：六个基础字段不含令牌；取自请求的三个字段（请求 ID、路径、证据）截断后加引号、引号内转义
    反斜杠、双引号与控制字符；注入命中另带 rule 与 evidence（证据经凭据类参数脱敏）；客户端地址转义控制字符."""

    @pytest.mark.parametrize("name", sorted(_rejections()))
    async def test_rejection_logs_six_fields_without_token(self, name: str, caplog: pytest.LogCaptureFixture) -> None:
        """WARNING 日志含 request_id、异常码、方法、路径、客户端地址与阶段，不含令牌与 Cookie."""
        exc, _status_code, error_code, stage = _rejections()[name]
        harness = _rejecting(exc)
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            await harness.request(headers={"Authorization": "Bearer secret-token", "Cookie": "sid=secret-cookie"})
        messages = [record.getMessage() for record in caplog.records]
        assert len(messages) == 1, name
        message = messages[0]
        for field in ('request_id="unknown"', error_code, "GET", f'path="{_PROBE_PATH}"', _UNTRUSTED_PEER, f"stage={stage}"):
            assert field in message, (name, field)
        assert "secret-token" not in message
        assert "secret-cookie" not in message

    async def test_rejection_log_records_resolved_client_behind_trusted_proxy(self, caplog: pytest.LogCaptureFixture) -> None:
        """经可信代理的请求被限流：日志的客户端地址是转发链解析出的真实客户端，不是代理对端
        （实机：经 Traefik 部署时拒绝日志全部记成 Traefik 的地址，查不出是谁触发的限流）."""
        harness = _rejecting(
            _rejections()["rate_limited"][0],
            config=_config(trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),)),
        )
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            await harness.request(peer=_TRUSTED_PEER, headers={"X-Forwarded-For": "198.51.100.7, 203.0.113.9, 10.0.0.1"})
        message = caplog.records[0].getMessage()
        assert " client=203.0.113.9 " in message, message
        assert f"client={_TRUSTED_PEER} " not in message

    async def test_rejection_log_falls_back_to_peer_when_no_request_was_built(self, caplog: pytest.LogCaptureFixture) -> None:
        """网关请求尚未构建即被拒（请求行超限）：日志的客户端地址回退为直连对端."""
        harness = _Harness()
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            await harness.request("/api/v1/system/health?q=" + "a" * 9000, peer=_UNTRUSTED_PEER)
        assert f" client={_UNTRUSTED_PEER} " in caplog.records[0].getMessage()

    async def test_long_path_is_truncated_to_512_in_log(self, caplog: pytest.LogCaptureFixture) -> None:
        """600 字符路径（低于长度上限）→ 401，拒绝日志中的路径恰为前 512 字符."""
        harness = _rejecting(AuthenticationError("bad token"))
        long_path = "/api/v1/" + "p" * 592
        assert len(long_path) == 600
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            await harness.request(long_path)
        message = caplog.records[0].getMessage()
        assert f'path="{long_path[:512]}" client=' in message, "路径恰为前 512 字符"

    def test_log_formatter_escapes_control_characters_and_truncates(self) -> None:
        """日志格式化函数：路径截断至 512 并转义控制字符（直测——httpx 对非打印 ASCII 的 URL 直接抛错）."""
        from src.interfaces.api.middleware.api_gateway import format_rejection_log

        formatted = format_rejection_log(
            request_id="req-1",
            code="EXCEPTION_502",
            method="GET",
            path="/api/v1/x\x00y\r\nforged",
            client_ip="10.0.0.1",
            stage="path_validation",
        )
        assert 'path="/api/v1/x\\x00y\\r\\nforged"' in formatted
        assert "\x00" not in formatted
        assert "\r" not in formatted and "\n" not in formatted
        long = "/" + "a" * 600
        truncated = format_rejection_log(request_id="r", code="c", method="GET", path=long, client_ip="10.0.0.1", stage="s")
        assert f'path="{long[:512]}" client=' in truncated, "路径恰为前 512 字符"

    def test_log_formatter_quotes_external_values_so_spaces_cannot_forge_fields(self) -> None:
        """外部取值的三个字段加引号：含空格的请求 ID 与解码后含空格的路径不能在单行里伪造字段."""
        from src.interfaces.api.middleware.api_gateway import format_rejection_log

        formatted = format_rejection_log(
            request_id="a code=FAKE method=POST stage=ok",
            code="EXCEPTION_502",
            method="GET",
            path="/x%20code=FAKE2",
            client_ip="10.0.0.1",
            stage="path_validation",
        )
        assert formatted == (
            'Gateway rejected request request_id="a code=FAKE method=POST stage=ok" code=EXCEPTION_502 method=GET '
            'path="/x%20code=FAKE2" client=10.0.0.1 stage=path_validation'
        )

    def test_log_formatter_escapes_quotes_and_backslashes_inside_quoted_fields(self) -> None:
        """引号内的双引号与反斜杠被转义：字段不能被提前闭合、转义序列不能被借来伪造内容."""
        from src.interfaces.api.middleware.api_gateway import format_rejection_log

        formatted = format_rejection_log(
            request_id='a"b\\c',
            code="EXCEPTION_503",
            method="GET",
            path="/x",
            client_ip="10.0.0.1",
            stage="injection_detection",
            rule="sql/tautology",
            evidence='q=" UNION SELECT 1\\',
        )
        assert 'request_id="a\\"b\\\\c" code=' in formatted
        assert ' evidence="q=\\" UNION SELECT 1\\\\"' in formatted

    def test_log_formatter_bounds_a_huge_request_id(self) -> None:
        """8 KiB 的请求 ID：引号内恰为前 128 字符，日志行有界."""
        from src.interfaces.api.middleware.api_gateway import format_rejection_log

        formatted = format_rejection_log(
            request_id="A" * 8192, code="EXCEPTION_205", method="GET", path="/x", client_ip="10.0.0.1", stage="authentication"
        )
        quoted = re.search(r'request_id="([^"]*)"', formatted)
        assert quoted is not None and quoted.group(1) == "A" * 128
        assert len(formatted) < 400

    async def test_internal_error_logs_a_quoted_request_id(self, caplog: pytest.LogCaptureFixture) -> None:
        """500 兜底分支走 logger.exception（非领域异常不进拒绝日志的格式化函数）：请求 ID 同样加引号.

        ID 为通过共享清洗的可见 ASCII（含双引号与反斜杠）——日志里仍须加引号并转义，防止伪造字段边界。"""
        from starlette.middleware.base import BaseHTTPMiddleware

        class _RequestId(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next: Any) -> Any:
                request.state.request_id = 'x"code=FAKE\\method=POST'
                return await call_next(request)

        harness = _Harness()
        harness.service.evaluate.side_effect = RuntimeError("boom")
        app = harness.app()
        app.add_middleware(_RequestId)
        with caplog.at_level(logging.ERROR, logger="src.interfaces.api.middleware.api_gateway"):
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
            ) as client:
                response = await client.get(_PROBE_PATH)
        assert response.status_code == 500
        messages = [record.getMessage() for record in caplog.records]
        assert messages == ['Gateway unexpected error (request_id="x\\"code=FAKE\\\\method=POST")'], messages

    async def test_injection_rejection_logs_rule_and_escaped_evidence(self, caplog: pytest.LogCaptureFixture) -> None:
        """注入拒绝：日志带特征级 rule 与加引号、转义控制字符的证据片段；证据不进响应体."""
        from src.domain.exceptions import GatewayInjectionDetectedError

        exc = GatewayInjectionDetectedError(rule="sql/union_select", evidence='q=x UNION SELECT 1\r\n"forged"')
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            response = await _rejecting(exc).request()
        message = caplog.records[0].getMessage()
        assert "rule=sql/union_select" in message
        assert 'evidence="q=x UNION SELECT 1\\r\\n\\"forged\\""' in message, message
        assert "\r" not in message and "\n" not in message
        assert "UNION" not in response.text
        assert set(response.json()["error"]) == {"code", "message", "context"}

    @pytest.mark.parametrize("name", sorted(set(_rejections()) - {"injection"}))
    async def test_other_rejections_log_no_rule_or_evidence(self, name: str, caplog: pytest.LogCaptureFixture) -> None:
        """非注入出口的日志不出现 rule= 与 evidence= 字段."""
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            await _rejecting(_rejections()[name][0]).request()
        message = caplog.records[0].getMessage()
        assert "rule=" not in message and "evidence=" not in message, message

    def test_log_formatter_escapes_client_address(self) -> None:
        """日志格式化函数对客户端地址同样转义控制字符（规范 IP 上是空操作）."""
        from src.interfaces.api.middleware.api_gateway import format_rejection_log

        formatted = format_rejection_log(
            request_id="req-1",
            code="EXCEPTION_502",
            method="GET",
            path="/x",
            client_ip="peer\x1b[31m",
            stage="request_size",
        )
        assert "client=peer\\x1b[31m" in formatted
        assert "\x1b" not in formatted


class TestForwardedChainLimit:
    """转发链长上限：链只当短清单处理."""

    def test_chain_at_the_limit_is_resolved(self) -> None:
        """32 项的链照常自右向左解析."""
        chain = ", ".join(["203.0.113.9"] * 32)
        assert _resolve("10.9.9.71", [chain], ("10.0.0.0/8",)) == "203.0.113.9"

    def test_chain_longer_than_the_limit_falls_back(self, caplog: pytest.LogCaptureFixture) -> None:
        """33 项的链按整链不可信处理（0.0.0.0 加限频告警）——正常部署的链只有几跳，
        超长链只会来自构造请求，而解析它的同步耗时发生在限流之前."""
        chain = ", ".join(["203.0.113.9"] * 33)
        with caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"):
            assert _resolve("10.9.9.72", [chain], ("10.0.0.0/8",)) == "0.0.0.0"
        assert any("10.9.9.72" in record.getMessage() for record in caplog.records)


class TestAuthContextRestore:
    """还原义务与异常边界."""

    async def test_auth_context_is_reset_once_after_downstream(self) -> None:
        """每请求恰调用一次还原、发生在下游处理之后（以 call-through 间谍包住还原函数）."""
        from src.interfaces.api import auth_context

        events: list[str] = []
        real_reset = auth_context.reset_auth_context
        harness = _Harness()

        def spy() -> None:
            events.append("reset")
            real_reset()

        async def probe(request: Request, published: Any) -> dict[str, Any]:
            events.append("downstream")
            return {"ok": True}

        with mock.patch("src.interfaces.api.middleware.api_gateway.reset_auth_context", side_effect=spy) as reset_spy:
            await harness.request(probe=probe)
        assert events == ["downstream", "reset"]
        reset_spy.assert_called_once()

    async def test_auth_context_is_reset_on_rejection(self) -> None:
        """拒绝出口同样还原."""
        with mock.patch("src.interfaces.api.middleware.api_gateway.reset_auth_context", wraps=lambda: None) as reset_spy:
            await _rejecting(_rejections()["authentication"][0]).request()
        reset_spy.assert_called_once()

    async def test_downstream_exception_propagates_and_context_is_reset(self, caplog: pytest.LogCaptureFixture) -> None:
        """call_next() 抛出的下游异常不被网关捕获：不渲染、不计数、不记拒绝日志，由最外层渲染 500；认证上下文仍被还原."""

        async def probe(request: Request, published: Any) -> dict[str, Any]:
            raise RuntimeError("downstream failed")

        harness = _Harness()
        app = harness.app(probe=probe)
        with (
            mock.patch("src.interfaces.api.middleware.api_gateway.reset_auth_context", wraps=lambda: None) as reset_spy,
            caplog.at_level(logging.WARNING, logger="src.interfaces.api.middleware.api_gateway"),
        ):
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app, client=(_UNTRUSTED_PEER, 40000), raise_app_exceptions=False),
                base_url="http://testserver",
            ) as client:
                response = await client.get(_PROBE_PATH)
        assert response.status_code == 500, "下游未捕获异常由 ServerErrorMiddleware 渲染"
        assert "X-Error-Code" not in response.headers, "网关未渲染（渲染过必带 X-Error-Code）"
        assert harness.render_calls == []
        assert harness.metrics.record_exception.call_count == 0, "下游异常的指标不由网关记录"
        assert caplog.records == [], "网关未记拒绝日志"
        reset_spy.assert_called_once()


class TestTwoPathsEquivulence:
    """两条路径等值：同一 AuthenticationError 经路由级处理器与经网关渲染."""

    async def test_gateway_rendering_equals_route_level_handler(self) -> None:
        """响应体逐字节相等、基础错误头相等；网关多出的恰为安全响应头."""
        from src.interfaces.api.exception_handlers import register_exception_handlers

        exc = AuthenticationError("bad token")
        bare = FastAPI()
        register_exception_handlers(bare)

        @bare.get(_PROBE_PATH)
        async def route() -> dict[str, bool]:
            raise exc

        async with httpx.AsyncClient(
            transport=ASGITransport(app=bare, client=(_UNTRUSTED_PEER, 40000)), base_url="http://testserver"
        ) as client:
            route_level = await client.get(_PROBE_PATH)
        gateway_level = await _rejecting(exc).request()
        assert gateway_level.content == route_level.content
        for name in ("X-Error-Code", "WWW-Authenticate", "Content-Type"):
            assert gateway_level.headers[name] == route_level.headers[name]
        extra = set(gateway_level.headers) - set(route_level.headers)
        assert extra == {
            "x-content-type-options",
            "x-frame-options",
            "referrer-policy",
            "content-security-policy",
            "cache-control",
        }
