"""Story 7-6 — 基础设施层契约治理端口装配工厂单测（``build_*(resolver)``）。

覆盖：函数对象引用注册（可重复 ``bootstrap()`` 幂等）、参数名 ``resolver``、落位模块、返回类型为实现类、
``SINGLETON`` 生命周期经 ``Resolver`` 缓存、第 3 个工厂 ``build_api_contract_service``（Task 3.1 增补段）。

Author: SISYS Team
"""

from __future__ import annotations

import importlib
import inspect
from typing import Any

import pytest

from src.domain.ports.registry import Lifetime, _global_registry
from src.domain.ports.resolver import Resolver


@pytest.fixture
def factories() -> Any:
    """延迟加载 ``src.infrastructure.config.api_contract``。"""
    return importlib.import_module("src.infrastructure.config.api_contract")


def _ensure_bootstrapped() -> None:
    if _global_registry.get("agent_workflow_use_case") is None:
        from src.composition_root import bootstrap

        bootstrap()


class _SpyResolver:
    """手写间谍解析器（零 unittest.mock）：记录 ``resolve`` 调用并按名返回占位。"""

    def __init__(self, returns: dict[str, Any] | None = None) -> None:
        self.calls: list[str] = []
        self._returns = returns or {}

    def resolve(self, name: str, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(name)
        return self._returns.get(name)


class TestR1FactoryContracts:
    """两个 R1 工厂（``build_openapi_spec_loader`` / ``build_openapi_spec_validator``）。"""

    @pytest.mark.parametrize(
        ("factory_name", "impl_class_name", "impl_module", "port_name", "interface_name", "interface_module", "tags"),
        [
            (
                "build_openapi_spec_loader",
                "YamlOpenApiSpecLoader",
                "src.infrastructure.contracts.yaml_spec_loader",
                "openapi_spec_loader",
                "OpenApiSpecLoaderPort",
                "src.domain.ports.openapi_spec_loader",
                ("api-contract", "openapi", "file-io"),
            ),
            (
                "build_openapi_spec_validator",
                "OpenApiSpecValidatorAdapter",
                "src.infrastructure.contracts.openapi_spec_validator_adapter",
                "openapi_spec_validator",
                "OpenApiSpecValidatorPort",
                "src.domain.ports.openapi_spec_validator",
                ("api-contract", "openapi", "validation"),
            ),
        ],
    )
    def test_factory_shape_and_registration(
        self,
        factories: Any,
        factory_name: str,
        impl_class_name: str,
        impl_module: str,
        port_name: str,
        interface_name: str,
        interface_module: str,
        tags: tuple[str, ...],
    ) -> None:
        """工厂参数名 ``resolver``、落位模块、返回实现类、构造期零调 ``resolve``；端口 8 维元数据精确。"""
        _ensure_bootstrapped()
        factory = getattr(factories, factory_name)
        assert callable(factory)
        assert list(inspect.signature(factory).parameters) == ["resolver"]
        factory_module = inspect.getmodule(factory)
        assert factory_module is not None and factory_module.__name__ == "src.infrastructure.config.api_contract"
        spy = _SpyResolver()
        instance = factory(resolver=spy)
        impl_module_obj = importlib.import_module(impl_module)
        interface = getattr(importlib.import_module(interface_module), interface_name)
        assert type(instance).__name__ == impl_class_name
        assert isinstance(instance, getattr(impl_module_obj, impl_class_name))
        assert isinstance(instance, interface)
        assert spy.calls == [], f"构造期不应急切解析任何端口: {spy.calls}"
        spec = _global_registry.get(port_name)
        assert spec is not None, port_name
        assert spec.impl is factory
        assert spec.name == port_name
        assert spec.version == "v1.0.0"
        assert spec.compatibility == ()
        assert spec.lifetime is Lifetime.SINGLETON
        assert spec.owner == "interfaces-contract"
        assert spec.module == impl_module
        assert spec.tags == tags
        assert factory_name in factories.__all__

    def test_factory_functions_registered_as_objects_not_lambdas(self, factories: Any) -> None:
        """``spec.impl`` 为模块级函数对象（非 lambda）；仅对本 Story 两端口重复 ``register_port`` 幂等（既有 lambda 端口的
        二次 ``bootstrap()`` 冲突属存量债，不在本测试范围）。"""
        _ensure_bootstrapped()
        from src.domain.ports.openapi_spec_loader import OpenApiSpecLoaderPort
        from src.domain.ports.openapi_spec_validator import OpenApiSpecValidatorPort
        from src.domain.ports.registry import register_port

        for port_name in ("openapi_spec_loader", "openapi_spec_validator"):
            spec = _global_registry.get(port_name)
            assert spec is not None
            impl = spec.impl
            assert inspect.isfunction(impl) and impl.__name__.startswith("build_")
        before = {name: _global_registry.get(name) for name in ("openapi_spec_loader", "openapi_spec_validator")}
        register_port(
            name="openapi_spec_loader",
            version="v1.0.0",
            interface=OpenApiSpecLoaderPort,
            impl=factories.build_openapi_spec_loader,
            module="src.infrastructure.contracts.yaml_spec_loader",
            lifetime=Lifetime.SINGLETON,
            owner="interfaces-contract",
            tags=("api-contract", "openapi", "file-io"),
        )
        register_port(
            name="openapi_spec_validator",
            version="v1.0.0",
            interface=OpenApiSpecValidatorPort,
            impl=factories.build_openapi_spec_validator,
            module="src.infrastructure.contracts.openapi_spec_validator_adapter",
            lifetime=Lifetime.SINGLETON,
            owner="interfaces-contract",
            tags=("api-contract", "openapi", "validation"),
        )
        after = {name: _global_registry.get(name) for name in ("openapi_spec_loader", "openapi_spec_validator")}
        assert before == after

    def test_singleton_cached_by_resolver(self, factories: Any) -> None:
        """经 ``Resolver`` 解析两次得同一实例（``SINGLETON`` 缓存）。"""
        _ensure_bootstrapped()
        resolver = Resolver()
        first = resolver.resolve("openapi_spec_loader")
        second = resolver.resolve("openapi_spec_loader")
        assert first is second
        resolver.clear_singleton()


class TestR2FactoryContract:
    """第 3 个工厂 ``build_api_contract_service``（Task 3.1 红补 / 3.4 转绿）。"""

    def test_factory_shape_and_wiring(self, factories: Any) -> None:
        """参数名 ``resolver``；构造期解析两个 R1 端口与领域服务并注入应用服务。"""
        _ensure_bootstrapped()
        factory = getattr(factories, "build_api_contract_service")
        assert list(inspect.signature(factory).parameters) == ["resolver"]
        spy = _SpyResolver(
            returns={
                "openapi_spec_loader": object(),
                "openapi_spec_validator": object(),
            }
        )
        instance = factory(resolver=spy)
        assert set(spy.calls) == {"openapi_spec_loader", "openapi_spec_validator"}
        held = list(vars(instance).values())
        assert spy._returns["openapi_spec_loader"] in held
        assert spy._returns["openapi_spec_validator"] in held
        spec = _global_registry.get("api_contract_service")
        assert spec is not None and spec.impl is factory
        assert spec.lifetime is Lifetime.SINGLETON
        assert spec.tags == ("api-contract", "openapi", "application")
        assert spec.module == "src.application.services.api_contract_service"
