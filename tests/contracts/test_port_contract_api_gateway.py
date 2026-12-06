"""Story 7-3 — API 网关三端口契约测试。

覆盖端口（契约清单 SSOT——Story 7-3「端口契约清单」）：
- api_security_service（既有，整改至 v2.0.0——网关准入决策）
- rate_limiter（新增 v1.0.0——令牌桶原子「校验并消费」）
- injection_detector（新增 v1.0.0——高置信注入特征检测）

五维断言：已注册 / interface 一致 / lifetime 一致 / 元数据齐备 / resolve 产物公共方法面可调用；
另断言三个 Protocol 的公共方法面恰为各自契约，并以冻结的 v1 Protocol 夹具调用 ContractGate
判定 v1 → v2 为不兼容变更（四个 Removed method）。
实现缺失即失败（fail-loud——替代等保契约测试「实现缺失静默 return」的恒绿形态）。

Task 0 落注册表维度；接口维度与契约门禁判定由 Task 2 循环 C 补入。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

import pytest

from src.domain.ports.api_security_service import APISecurityServicePort
from src.domain.ports.contract_gate import ContractGate
from src.domain.ports.injection_detector import InjectionDetectorPort
from src.domain.ports.rate_limiter import RateLimiterPort
from src.domain.ports.registry import Lifetime, PortSpec


def _public_surface(protocol: type) -> frozenset[str]:
    """取 Protocol 的公共方法面（不含下划线成员）."""
    return frozenset(name for name in dir(protocol) if not name.startswith("_"))


@runtime_checkable
class _FrozenV1APISecurityServicePort(Protocol):
    """冻结的 v1.0.0 接口形态（四方法）——契约门禁判定的旧版本夹具.

    只用于 ContractGate 的方法集比对；返回类型以 Any 承载——AuthValidationResult 随 v2 退场，
    本夹具不得依赖它。
    """

    async def check_rate_limit(self, client_id: str, endpoint: str = "") -> Any: ...

    async def validate_api_auth(self, request: Any) -> Any: ...

    async def detect_injection_attack(self, input_data: str, context: str = "") -> Any: ...

    async def add_security_headers(self, response: Any) -> Any: ...


_V1_REMOVED_METHODS = (
    "Removed method: add_security_headers",
    "Removed method: check_rate_limit",
    "Removed method: detect_injection_attack",
    "Removed method: validate_api_auth",
)


class TestRateLimiterPort:
    """rate_limiter 端口契约（令牌桶基础端口——Story 7-3 新增）."""

    PORT_NAME = "rate_limiter"
    PORT_VERSION = "v1.0.0"
    PORT_OWNER = "security-team"
    PUBLIC_METHODS = frozenset({"acquire"})

    def test_port_is_registered(self, registry) -> None:
        """端口必须在全局注册中心注册."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"

    def test_interface_is_rate_limiter_port(self, registry) -> None:
        """注册的 interface 必须是领域层 RateLimiterPort."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.interface is RateLimiterPort

    def test_protocol_public_surface_is_exactly_acquire(self) -> None:
        """RateLimiterPort 的公共方法面恰为 {acquire}（无旧方法残留、无多余方法）."""
        assert _public_surface(RateLimiterPort) == self.PUBLIC_METHODS

    def test_lifetime_is_singleton(self, registry) -> None:
        """生命周期必须为 SINGLETON（限流器持有 SINGLETON redis_adapter）."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.lifetime is Lifetime.SINGLETON

    def test_metadata_complete(self, registry) -> None:
        """端口元数据必须完整：版本、owner、module."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.version == self.PORT_VERSION
        assert spec.owner == self.PORT_OWNER
        assert spec.module and spec.module != ""
        assert spec.impl is not None and spec.impl != ""

    def test_implementation_resolves_with_callable_surface(self, resolver) -> None:
        """resolve 产物可调用：acquire 为协程方法——实现缺失即失败（不静默 return）."""
        impl = resolver.resolve(self.PORT_NAME)
        acquire = getattr(impl, "acquire", None)
        assert acquire is not None, "Implementation missing method: acquire"
        assert callable(acquire)


class TestInjectionDetectorPort:
    """injection_detector 端口契约（注入检测基础端口——Story 7-3 新增）."""

    PORT_NAME = "injection_detector"
    PORT_VERSION = "v1.0.0"
    PORT_OWNER = "security-team"
    PUBLIC_METHODS = frozenset({"inspect"})

    def test_port_is_registered(self, registry) -> None:
        """端口必须在全局注册中心注册."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"

    def test_interface_is_injection_detector_port(self, registry) -> None:
        """注册的 interface 必须是领域层 InjectionDetectorPort."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.interface is InjectionDetectorPort

    def test_protocol_public_surface_is_exactly_inspect(self) -> None:
        """InjectionDetectorPort 的公共方法面恰为 {inspect}."""
        assert _public_surface(InjectionDetectorPort) == self.PUBLIC_METHODS

    def test_lifetime_is_singleton(self, registry) -> None:
        """生命周期必须为 SINGLETON."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.lifetime is Lifetime.SINGLETON

    def test_metadata_complete(self, registry) -> None:
        """端口元数据必须完整：版本、owner、module."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.version == self.PORT_VERSION
        assert spec.owner == self.PORT_OWNER
        assert spec.module and spec.module != ""
        assert spec.impl is not None and spec.impl != ""

    def test_implementation_resolves_with_callable_surface(self, resolver) -> None:
        """resolve 产物可调用：inspect 为协程方法——实现缺失即失败."""
        impl = resolver.resolve(self.PORT_NAME)
        inspect = getattr(impl, "inspect", None)
        assert inspect is not None, "Implementation missing method: inspect"
        assert callable(inspect)


class TestAPISecurityServicePort:
    """api_security_service 端口契约（既有端口整改至 v2.0.0——单一 evaluate 入口）.

    等保契约测试（test_port_contract_equilibrium.py）中的同名类在实现缺失时静默 return；
    本类以硬断言替代——幽灵端口清零是 Story 7-3 的验收面。
    """

    PORT_NAME = "api_security_service"
    PORT_VERSION = "v2.0.0"
    PORT_OWNER = "compliance-team"
    PUBLIC_METHODS = frozenset({"evaluate"})

    def test_port_is_registered(self, registry) -> None:
        """端口必须在全局注册中心注册（既有端口——Task 0 即绿）."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.interface is APISecurityServicePort

    def test_version_is_v2(self, registry) -> None:
        """版本必须为 v2.0.0（方法集整体变更——不兼容变更递增主版本）."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.version == self.PORT_VERSION

    def test_protocol_public_surface_is_exactly_evaluate(self) -> None:
        """APISecurityServicePort 的公共方法面恰为 {evaluate}（v1 四方法整体退场）."""
        assert _public_surface(APISecurityServicePort) == self.PUBLIC_METHODS

    def test_lifetime_is_singleton(self, registry) -> None:
        """生命周期必须为 SINGLETON."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.lifetime is Lifetime.SINGLETON

    def test_metadata_complete(self, registry) -> None:
        """端口元数据必须完整：owner 沿用 compliance-team，module 指向实现模块."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.owner == self.PORT_OWNER
        assert spec.module == "src.infrastructure.security.api_security_service_impl"
        assert spec.impl is not None and spec.impl != ""

    def test_implementation_resolves_with_callable_surface(self, resolver) -> None:
        """resolve 产物可调用：evaluate 为协程方法——实现缺失即失败（幽灵端口清零）."""
        impl = resolver.resolve(self.PORT_NAME)
        evaluate = getattr(impl, "evaluate", None)
        assert evaluate is not None, "Implementation missing method: evaluate"
        assert callable(evaluate)


@pytest.mark.parametrize(
    "port_name",
    ["api_security_service", "rate_limiter", "injection_detector"],
)
def test_gateway_ports_resolve_without_override(port_name: str, resolver) -> None:
    """三端口在生产 resolver 上全部可解析（幽灵端口清零守护——实现缺失即红）."""
    impl = resolver.resolve(port_name)
    assert impl is not None


class TestContractGateJudgement:
    """api_security_service v1 → v2 的契约门禁判定.

    以冻结的 v1 Protocol 夹具构造 old_spec、以注册表规格为 new_spec：方法集整体变更必须被判为
    不兼容并逐个列出 Removed method——递增主版本的依据由契约测试落档，而非口头声明。
    """

    PORT_NAME = "api_security_service"

    def test_v1_to_v2_is_judged_incompatible(self, registry) -> None:
        """v1 → v2 判为不兼容变更."""
        new_spec = registry.get(self.PORT_NAME)
        assert new_spec is not None, f"Port {self.PORT_NAME} not registered"
        old_spec = PortSpec(
            name="api_security_service",
            version="v1.0.0",
            interface=_FrozenV1APISecurityServicePort,
            impl="src.infrastructure.security.api_security_service_impl.APISecurityServiceImpl",
            module="src.infrastructure.security.api_security_service_impl",
            lifetime=new_spec.lifetime,
            owner="compliance-team",
        )
        result = ContractGate().check_compatibility(old_spec, new_spec)
        assert result.is_compatible is False

    def test_breaking_changes_are_exactly_the_four_removed_v1_methods(self, registry) -> None:
        """破坏性变更恰为四个 v1 方法的 Removed（无 Changed signature——v2 无同名方法）."""
        new_spec = registry.get(self.PORT_NAME)
        assert new_spec is not None, f"Port {self.PORT_NAME} not registered"
        old_spec = PortSpec(
            name="api_security_service",
            version="v1.0.0",
            interface=_FrozenV1APISecurityServicePort,
            impl="src.infrastructure.security.api_security_service_impl.APISecurityServiceImpl",
            module="src.infrastructure.security.api_security_service_impl",
            lifetime=new_spec.lifetime,
            owner="compliance-team",
        )
        result = ContractGate().check_compatibility(old_spec, new_spec)
        assert tuple(sorted(result.breaking_changes)) == _V1_REMOVED_METHODS

    def test_new_spec_version_is_v2(self, registry) -> None:
        """注册表规格版本为 v2.0.0——不兼容变更须递增主版本."""
        spec = registry.get(self.PORT_NAME)
        assert spec is not None, f"Port {self.PORT_NAME} not registered"
        assert spec.version == "v2.0.0"
