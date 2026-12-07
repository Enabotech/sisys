"""Story 7-3 — 网关请求值对象 GatewayRequest 单元测试。

覆盖：合法构造、可选字段缺省值、客户端地址校验（非法 IP 抛 EntityValidationError）、
方法名与路径不触发值对象校验、不可变性、包级导出、客户端地址的两个归一函数
（地址形态与限流键形态的分工；不可解析的输入抛领域异常并保留解析器的异常链）。
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.gateway_request import GatewayRequest, normalize_client_address, normalize_client_ip


def _make(**overrides: Any) -> GatewayRequest:
    """以合法缺省构造 GatewayRequest."""
    fields: dict[str, Any] = {
        "method": "GET",
        "raw_path": "/api/v1/documents",
        "path": "/api/v1/documents",
        "client_ip": "10.0.0.1",
    }
    fields.update(overrides)
    return GatewayRequest(**fields)


class TestGatewayRequestConstruction:
    """验证 GatewayRequest 的构造与字段缺省值."""

    def test_legal_construction_keeps_fields(self) -> None:
        """四个必填字段原样保留（raw_path 不解码、path 已解码，两者都不含查询串）."""
        request = _make(method="POST", raw_path="/api/v1/%61udit/x", path="/api/v1/audit/x", client_ip="2001:db8::1")
        assert request.method == "POST"
        assert request.raw_path == "/api/v1/%61udit/x"
        assert request.path == "/api/v1/audit/x"
        assert request.client_ip == "2001:db8::1"

    def test_optional_fields_default(self) -> None:
        """可选字段缺省：content_length=None、chunked=False、token=None、inspection_targets=()."""
        request = _make()
        assert request.content_length is None
        assert request.chunked is False
        assert request.token is None
        assert request.inspection_targets == ()

    def test_optional_fields_accept_values(self) -> None:
        """可选字段按传入值保留（inspection_targets 以元组承接）."""
        request = _make(content_length=1024, chunked=True, token="tok", inspection_targets=("/a", "q=1"))
        assert request.content_length == 1024
        assert request.chunked is True
        assert request.token == "tok"
        assert request.inspection_targets == ("/a", "q=1")

    @pytest.mark.parametrize(
        "ip",
        ["127.0.0.1", "0.0.0.0", "255.255.255.255", "::1", "::", "2001:db8:85a3::8a2e:370:7334", "::ffff:192.0.2.128"],
    )
    def test_accepts_ipv4_and_ipv6(self, ip: str) -> None:
        """合法 IPv4 与 IPv6 地址（含 IPv4 映射地址）全部接受."""
        assert _make(client_ip=ip).client_ip == ip

    @pytest.mark.parametrize(
        "bad",
        ["", "not-an-ip", "999.1.1.1", "10.0.0", "10.0.0.1:8080", "[::1]", "192.168.1.1/24", " 10.0.0.1"],
    )
    def test_illegal_client_ip_raises_entity_validation_error(self, bad: str) -> None:
        """非法客户端地址抛 EntityValidationError（242），上下文指明实体与字段."""
        with pytest.raises(EntityValidationError) as exc_info:
            _make(client_ip=bad)
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context == {"entity": "GatewayRequest", "field": "client_ip"}
        assert bad in exc_info.value.message

    @pytest.mark.parametrize("method", ["get", "trace", "PROPFIND", "X-CUSTOM", ""])
    def test_method_is_not_validated(self, method: str) -> None:
        """方法名不设白名单——不在路由表方法域内的请求由缺省规则接住，不让外部输入触发值对象异常."""
        assert _make(method=method).method == method

    def test_paths_are_not_validated(self) -> None:
        """路径不以值对象校验——长度与规范性由网关服务判定."""
        request = _make(raw_path="", path="")
        assert request.raw_path == ""
        assert request.path == ""


class TestGatewayRequestImmutability:
    """验证 GatewayRequest 不可变."""

    def test_frozen(self) -> None:
        """构造后任何字段都不可赋值."""
        request = _make()
        with pytest.raises(FrozenInstanceError):
            setattr(request, "client_ip", "10.0.0.2")

    def test_package_export(self) -> None:
        """包级导出照既有形态：显式导入并进 __all__."""
        import src.domain.value_objects as value_objects

        assert value_objects.GatewayRequest is GatewayRequest
        assert "GatewayRequest" in value_objects.__all__


class TestClientAddressNormalization:
    """两个归一函数的分工：地址归一只做 IPv4 映射归一，限流键形态在其之上把 IPv6 折叠为 /64."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("::ffff:10.0.0.7", "10.0.0.7"),
            ("::FFFF:0A00:0007", "10.0.0.7"),
            ("10.0.0.7", "10.0.0.7"),
            ("2001:DB8:1:2:ABCD::1", "2001:db8:1:2:abcd::1"),
            ("::1", "::1"),
        ],
    )
    def test_address_keeps_the_full_address(self, raw: str, expected: str) -> None:
        """地址归一：IPv4 映射地址转为 IPv4，IPv6 取小写压缩形态且不折叠 /64."""
        assert normalize_client_address(raw) == expected

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("::ffff:10.0.0.7", "10.0.0.7"),
            ("10.0.0.7", "10.0.0.7"),
            ("2001:DB8:1:2:ABCD::1", "2001:db8:1:2::"),
            ("::1", "::"),
            ("2001:db8::", "2001:db8::"),
        ],
    )
    def test_rate_limit_key_folds_ipv6_to_prefix_64(self, raw: str, expected: str) -> None:
        """限流键形态：IPv6 折叠为 /64 网络地址（小写压缩），IPv4 不变."""
        assert normalize_client_ip(raw) == expected

    @pytest.mark.parametrize("raw", ["bad", "10.0.0.256", "", "10.0.0.7:8080", "[::1]"])
    def test_unparseable_address_raises_domain_error_with_parser_cause(self, raw: str) -> None:
        """不可解析的输入抛领域异常——标准库解析器的 ValueError 不逃逸出领域层；
        `__cause__` 保留解析器的原异常，调用方（中间件适配层）按不可解析处理."""
        for normalizer in (normalize_client_address, normalize_client_ip):
            with pytest.raises(EntityValidationError) as exc_info:
                normalizer(raw)
            assert isinstance(exc_info.value.__cause__, ValueError)
            assert exc_info.value.context == {"entity": "GatewayRequest", "field": "client_ip"}
