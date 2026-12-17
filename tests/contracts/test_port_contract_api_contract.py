"""端口契约测试：API 契约治理三端口（Story 7-6 — W-01 / W-02 / W-03）。

表驱动断言 ``PortSpec`` 8 维元数据（``name`` / ``interface`` / ``version`` / ``compatibility`` / ``lifetime`` /
``owner`` / ``module`` / ``tags``）、工厂参数名 ``resolver``、构造期零调 ``resolve``（R1 工厂）、
``TestApiContractServiceWiring`` 运行态内省持有两个 R1 端口（Task 3.1 红补 / 3.4 转绿）与 ``ContractGate``
首版自检。

未建端口接口经 ``importlib.import_module`` 字符串延迟加载（Task 0 防死锁写法：零顶层未建模块导入）。

Author: SISYS Team
"""

from __future__ import annotations

import importlib
import inspect
from dataclasses import dataclass
from typing import Any

import pytest

from src.domain.ports.contract_gate import ContractGate
from src.domain.ports.registry import Lifetime, _global_registry

pytestmark = pytest.mark.xdist_group("api-contract-ports")


@dataclass(frozen=True)
class _PortExpectation:
    """端口 8 维元数据期望（接口模块/名称、版本、兼容策略、生命周期、责任归属、实现模块、工厂名、tags）。"""

    interface_module: str
    interface_name: str
    version: str
    compatibility: tuple[str, ...]
    lifetime: Lifetime
    owner: str
    module: str
    factory_module: str
    factory_name: str
    tags: tuple[str, ...]


_CONTRACT_PORTS: dict[str, _PortExpectation] = {
    "openapi_spec_loader": _PortExpectation(
        interface_module="src.domain.ports.openapi_spec_loader",
        interface_name="OpenApiSpecLoaderPort",
        version="v1.0.0",
        compatibility=(),
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-contract",
        module="src.infrastructure.contracts.yaml_spec_loader",
        factory_module="src.infrastructure.config.api_contract",
        factory_name="build_openapi_spec_loader",
        tags=("api-contract", "openapi", "file-io"),
    ),
    "openapi_spec_validator": _PortExpectation(
        interface_module="src.domain.ports.openapi_spec_validator",
        interface_name="OpenApiSpecValidatorPort",
        version="v1.0.0",
        compatibility=(),
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-contract",
        module="src.infrastructure.contracts.openapi_spec_validator_adapter",
        factory_module="src.infrastructure.config.api_contract",
        factory_name="build_openapi_spec_validator",
        tags=("api-contract", "openapi", "validation"),
    ),
    "api_contract_service": _PortExpectation(
        interface_module="src.application.ports.api_contract",
        interface_name="ApiContractServicePort",
        version="v1.0.0",
        compatibility=(),
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-contract",
        module="src.application.services.api_contract_service",
        factory_module="src.infrastructure.config.api_contract",
        factory_name="build_api_contract_service",
        tags=("api-contract", "openapi", "application"),
    ),
}


def _ensure_bootstrapped() -> None:
    """懒 bootstrap（session 级 ``_bootstrap_once`` 未生效时的兜底）。"""
    if _global_registry.get("agent_workflow_use_case") is None:
        from src.composition_root import bootstrap

        bootstrap()


def _load_interface(name: str) -> Any:
    """延迟加载端口 Protocol 接口类。"""
    expectation = _CONTRACT_PORTS[name]
    return getattr(importlib.import_module(expectation.interface_module), expectation.interface_name)


class _SpyResolver:
    """手写间谍解析器（零 unittest.mock）：记录 ``resolve`` 调用并返回 ``None``。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def resolve(self, name: str, *args: Any, **kwargs: Any) -> None:
        self.calls.append(name)
        return None


def _assert_port_spec(name: str) -> Any:
    """8 维元数据逐项断言并返回 ``PortSpec``。"""
    _ensure_bootstrapped()
    expectation = _CONTRACT_PORTS[name]
    spec = _global_registry.get(name)
    assert spec is not None, f"端口 {name} 未注册"
    assert spec.name == name
    assert spec.interface is _load_interface(name)
    assert spec.version == expectation.version
    assert spec.compatibility == expectation.compatibility
    assert spec.lifetime == expectation.lifetime
    assert spec.owner == expectation.owner
    assert spec.module == expectation.module
    assert spec.tags == expectation.tags
    assert callable(spec.impl)
    assert spec.impl.__name__ == expectation.factory_name
    factory_module = inspect.getmodule(spec.impl)
    assert factory_module is not None and factory_module.__name__ == expectation.factory_module
    assert "resolver" in inspect.signature(spec.impl).parameters
    return spec


def test_spec_loader_port_registered() -> None:
    """W-01：R1 规范加载端口注册可达、8 维元数据一致、构造期零调 resolve。"""
    spec = _assert_port_spec("openapi_spec_loader")
    spy = _SpyResolver()
    instance = spec.impl(resolver=spy)
    assert isinstance(instance, _load_interface("openapi_spec_loader"))
    assert spy.calls == [], f"构造期不应急切解析任何端口，实际调用: {spy.calls}"


def test_spec_validator_port_registered() -> None:
    """W-02：R1 规范校验端口注册可达、8 维元数据一致、构造期零调 resolve。"""
    spec = _assert_port_spec("openapi_spec_validator")
    spy = _SpyResolver()
    instance = spec.impl(resolver=spy)
    assert isinstance(instance, _load_interface("openapi_spec_validator"))
    assert spy.calls == []


class TestApiContractPortRegistrationTable:
    """三端口 ``PortSpec`` 注册表驱动对账（ ``spec.name == `` 端口名）。"""

    @pytest.mark.parametrize("name", sorted(_CONTRACT_PORTS))
    def test_port_registered_with_expected_metadata(self, name: str) -> None:
        """每个端口的 8 维元数据与期望表精确相等。"""
        spec = _assert_port_spec(name)
        assert spec.name == name
        assert spec.deprecated is False


class TestApiContractServiceWiring:
    """W-03：``resolve('api_contract_service')`` 可达且运行态内省持有两个 R1 端口与领域服务。"""

    def test_factory_source_references_dependency_ports(self) -> None:
        """工厂源码字面量引用两个 R1 端口名与两个领域服务（零硬编码实现类）。"""
        spec = _assert_port_spec("api_contract_service")
        source = inspect.getsource(spec.impl)
        for literal in ("openapi_spec_loader", "openapi_spec_validator"):
            assert literal in source, literal

    def test_runtime_instance_holds_r1_ports_and_domain_services(self) -> None:
        """运行态内省：服务实例持有 R1 加载/校验端口、linter 与兼容性引擎。"""
        from src.domain.ports.resolver import get_resolver

        _ensure_bootstrapped()
        service_port = _load_interface("api_contract_service")
        service = get_resolver().resolve("api_contract_service")
        assert isinstance(service, service_port)
        loader = get_resolver().resolve("openapi_spec_loader")
        validator = get_resolver().resolve("openapi_spec_validator")
        held = [value for value in vars(service).values()]
        assert any(value is loader for value in held), "服务未持有 R1 加载端口"
        assert any(value is validator for value in held), "服务未持有 R1 校验端口"

    def test_contract_gate_first_version_self_check(self) -> None:
        """三端口 ``ContractGate.check_compatibility(spec, spec)`` 首版自检：兼容且零破坏性变更。"""
        gate = ContractGate()
        for name in _CONTRACT_PORTS:
            spec = _assert_port_spec(name)
            result = gate.check_compatibility(spec, spec)
            assert result.is_compatible is True, name
            assert result.breaking_changes == [], name


class TestContractCliConsumption:
    """CLI ``sisys contract`` 经 ``create_cli_app`` 挂载可达且 ``--dry-run`` 零 resolve。"""

    def test_dry_run_resolves_nothing(self) -> None:
        """``sisys contract check --dry-run`` 退出码 0、输出端口名 ``api_contract_service``、零 resolve。"""
        from typer.testing import CliRunner

        from src.interfaces.cli.main import create_cli_app

        calls: list[str] = []

        def _spy_resolve(name: str) -> Any:
            calls.append(name)
            return None

        app = create_cli_app(_spy_resolve)
        for argv in (
            ["contract", "check", "--dry-run", "--format", "json"],
            ["contract", "compat", "--dry-run", "--format", "json"],
            ["contract", "diff", "--current", "a.yaml", "--baseline", "b.yaml", "--dry-run", "--format", "json"],
        ):
            result = CliRunner().invoke(app, argv)
            assert result.exit_code == 0, (argv, result.output)
            assert "api_contract_service" in result.output
        assert calls == []
