"""Story 7-5 — 无障碍设计（WCAG 2.1 AA）端口契约测试。

覆盖 3 个新增端口（2 个 R1 领域基础端口 + 1 个 R2 应用服务端口）的 8 维注册元数据、
工厂参数名 ``resolver`` 与落位（``src.infrastructure.config.accessibility``）以及 W-01 / W-02 接线锚。
``TestAccessibilityServiceWiring``（W-03）于 Task 3.4 增量补入，
``TestAccessibilityCliConsumption`` 于 Task 5.4 增量补入。

Run with:
    poetry run pytest tests/contracts/test_port_contract_accessibility.py -v
"""

from __future__ import annotations

import importlib
import inspect
from dataclasses import dataclass
from typing import Any

import pytest

from src.domain.ports.registry import Lifetime, _global_registry


@dataclass(frozen=True)
class _PortExpectation:
    """新增端口契约期望（端口清单 SSOT 镜像）。"""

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


_ACCESSIBILITY_PORTS: dict[str, _PortExpectation] = {
    "accessibility_preference_repository": _PortExpectation(
        interface_module="src.domain.ports.accessibility_preference_repository",
        interface_name="AccessibilityPreferenceRepositoryPort",
        version="v1.0.0",
        compatibility=(),
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-accessibility",
        module="src.infrastructure.storage.postgresql.repository.accessibility_preference_repository",
        factory_module="src.infrastructure.config.accessibility",
        factory_name="build_accessibility_preference_repository",
        tags=("accessibility", "storage", "postgresql"),
    ),
    "html_accessibility_auditor": _PortExpectation(
        interface_module="src.domain.ports.html_accessibility_auditor",
        interface_name="HtmlAccessibilityAuditorPort",
        version="v1.0.0",
        compatibility=(),
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-accessibility",
        module="src.infrastructure.accessibility.bs4_html_auditor",
        factory_module="src.infrastructure.config.accessibility",
        factory_name="build_html_accessibility_auditor",
        tags=("accessibility", "wcag", "html-audit"),
    ),
    "accessibility_service": _PortExpectation(
        interface_module="src.application.ports.accessibility",
        interface_name="AccessibilityServicePort",
        version="v1.0.0",
        compatibility=(),
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-accessibility",
        module="src.application.services.accessibility_service",
        factory_module="src.infrastructure.config.accessibility",
        factory_name="build_accessibility_service",
        tags=("accessibility", "wcag", "application"),
    ),
}


def _ensure_bootstrapped() -> None:
    """按需触发组合根初始化（与 api_app.py 同守卫，避免重复 bootstrap）。"""
    if _global_registry.get("agent_workflow_use_case") is None:
        from src.composition_root import bootstrap

        bootstrap()


def _load_interface(name: str) -> Any:
    """通过 importlib 延迟加载端口 Protocol 类，避免未建模块阻断红阶段收集。"""
    exp = _ACCESSIBILITY_PORTS[name]
    return getattr(importlib.import_module(exp.interface_module), exp.interface_name)


class _SpyResolver:
    """记录 resolve 调用名的轻量间谍解析器（无 mock 依赖）。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def resolve(self, name: str, *args: Any, **kwargs: Any) -> Any:
        """记录解析调用并返回占位对象。"""
        self.calls.append(name)
        return None


def test_preference_repository_port_registered() -> None:
    """W-01 承载断言：R1 偏好仓储端口 8 维注册完整，且工厂构造期零调 resolve('session_factory')。"""
    _ensure_bootstrapped()
    name = "accessibility_preference_repository"
    exp = _ACCESSIBILITY_PORTS[name]
    spec = _global_registry.get(name)
    assert spec is not None, f"端口 {name} 未注册"
    assert spec.interface is _load_interface(name)
    assert spec.version == exp.version
    assert spec.compatibility == exp.compatibility
    assert spec.lifetime == exp.lifetime
    assert spec.owner == exp.owner
    assert spec.module == exp.module
    assert spec.tags == exp.tags
    assert callable(spec.impl)
    assert spec.impl.__name__ == exp.factory_name
    factory_mod = inspect.getmodule(spec.impl)
    assert factory_mod is not None and factory_mod.__name__ == exp.factory_module
    assert "resolver" in inspect.signature(spec.impl).parameters

    # 惰性 session_factory_provider 守卫：构造仓储实例时严禁急切解析 session_factory
    spy = _SpyResolver()
    instance = spec.impl(resolver=spy)
    assert isinstance(instance, _load_interface(name))
    assert "session_factory" not in spy.calls, f"构造期不应急切解析 session_factory，实际调用: {spy.calls}"


def test_html_auditor_port_registered() -> None:
    """W-02 承载断言：R1 HTML 静态无障碍审计端口 8 维注册完整且工厂落位合规。"""
    _ensure_bootstrapped()
    name = "html_accessibility_auditor"
    exp = _ACCESSIBILITY_PORTS[name]
    spec = _global_registry.get(name)
    assert spec is not None, f"端口 {name} 未注册"
    assert spec.interface is _load_interface(name)
    assert spec.version == exp.version
    assert spec.compatibility == exp.compatibility
    assert spec.lifetime == exp.lifetime
    assert spec.owner == exp.owner
    assert spec.module == exp.module
    assert spec.tags == exp.tags
    assert callable(spec.impl)
    assert spec.impl.__name__ == exp.factory_name
    factory_mod = inspect.getmodule(spec.impl)
    assert factory_mod is not None and factory_mod.__name__ == exp.factory_module
    assert "resolver" in inspect.signature(spec.impl).parameters

    spy = _SpyResolver()
    instance = spec.impl(resolver=spy)
    assert isinstance(instance, _load_interface(name))


class TestAccessibilityPortRegistrationTable:
    """3 个无障碍端口的 8 维元数据表驱动核验。"""

    @pytest.mark.parametrize("name", sorted(_ACCESSIBILITY_PORTS))
    def test_port_metadata_matches_ssot(self, name: str) -> None:
        """核验注册名、interface、版本/兼容、生命周期、owner、module、tags 与工厂签名/落位。"""
        _ensure_bootstrapped()
        exp = _ACCESSIBILITY_PORTS[name]
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.name == name
        assert spec.interface is _load_interface(name)
        assert spec.version == exp.version
        assert spec.compatibility == exp.compatibility
        assert spec.lifetime == exp.lifetime
        assert spec.owner == exp.owner
        assert spec.module == exp.module
        assert spec.tags == exp.tags
        assert callable(spec.impl), f"端口 {name} impl 必须为工厂函数"
        assert spec.impl.__name__ == exp.factory_name
        factory_mod = inspect.getmodule(spec.impl)
        assert factory_mod is not None and factory_mod.__name__ == exp.factory_module
        sig = inspect.signature(spec.impl)
        assert "resolver" in sig.parameters, f"{exp.factory_name} 参数名必须含 resolver"


class TestAccessibilityServiceWiring:
    """W-03 承载类：accessibility_service R2 工厂源码锚、运行态内省与 ContractGate 校验。"""

    def test_factory_source_injects_both_r1_ports(self) -> None:
        """工厂源码显式经 resolver.resolve 解析两个 R1 端口（防旁路直建）。"""
        _ensure_bootstrapped()
        spec = _global_registry.get("accessibility_service")
        assert spec is not None and callable(spec.impl)
        source = inspect.getsource(spec.impl)
        assert '"accessibility_preference_repository"' in source
        assert '"html_accessibility_auditor"' in source

    def test_resolve_service_wires_real_r1_adapters_without_db_io(self) -> None:
        """resolve('accessibility_service') 零 DB IO 构造，且运行态持有两个 R1 适配器实例。"""
        from src.application.ports.accessibility import AccessibilityServicePort
        from src.application.services.accessibility_service import AccessibilityService
        from src.domain.ports.accessibility_preference_repository import (
            AccessibilityPreferenceRepositoryPort,
        )
        from src.domain.ports.html_accessibility_auditor import HtmlAccessibilityAuditorPort
        from src.domain.ports.resolver import get_resolver

        _ensure_bootstrapped()
        service = get_resolver().resolve("accessibility_service")
        assert isinstance(service, AccessibilityServicePort)
        assert isinstance(service, AccessibilityService)
        assert isinstance(service._preference_repository, AccessibilityPreferenceRepositoryPort)
        assert isinstance(service._html_auditor, HtmlAccessibilityAuditorPort)

    def test_contract_gate_compatibility_passes_for_all_three_ports(self) -> None:
        """3 个新增端口全部通过 ContractGate v1.0.0 兼容性检查。"""
        from src.domain.ports.contract_gate import ContractGate

        _ensure_bootstrapped()
        gate = ContractGate()
        for port_name in sorted(_ACCESSIBILITY_PORTS):
            spec = _global_registry.get(port_name)
            assert spec is not None
            result = gate.check_compatibility(spec, spec)
            assert result.is_compatible is True, f"{port_name} ContractGate 校验失败: {result.breaking_changes}"
            assert result.breaking_changes == []


class TestAccessibilityCliConsumption:
    """CLI 消费对契约：3 条 sisys accessibility 子命令 --dry-run 零 resolve 且指向 accessibility_service。"""

    @pytest.mark.parametrize(
        ("argv", "expected_command"),
        [
            (["accessibility", "tokens", "--dry-run", "--format", "json"], "accessibility tokens"),
            (
                [
                    "accessibility",
                    "check-contrast",
                    "--fg",
                    "#0958D9",
                    "--bg",
                    "#FFFFFF",
                    "--dry-run",
                    "--format",
                    "json",
                ],
                "accessibility check-contrast",
            ),
            (
                [
                    "accessibility",
                    "audit-html",
                    "--file",
                    "/nonexistent.html",
                    "--dry-run",
                    "--format",
                    "json",
                ],
                "accessibility audit-html",
            ),
        ],
    )
    def test_cli_subcommands_dry_run_bind_accessibility_service_without_resolve(
        self,
        argv: list[str],
        expected_command: str,
    ) -> None:
        """每条子命令传入完整必填参数 + --dry-run 时均声明 port='accessibility_service'、标准 command 且零解析。"""
        import json

        from typer.testing import CliRunner

        from src.interfaces.cli.controllers.accessibility_controller import PORT_NAME
        from src.interfaces.cli.main import create_cli_app

        assert PORT_NAME == "accessibility_service"
        calls: list[str] = []

        def _stub_resolve(name: str) -> Any:
            calls.append(name)
            raise AssertionError(f"--dry-run 不应触发 resolve({name!r})")

        app = create_cli_app(_stub_resolve)
        res = CliRunner().invoke(app, argv)
        assert res.exit_code == 0, res.output
        payload = json.loads(res.output)
        assert payload["port"] == "accessibility_service"
        assert payload["command"] == expected_command
        assert calls == []
