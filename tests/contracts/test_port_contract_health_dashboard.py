"""Story 7-4 — 健康度仪表盘端口契约测试（七个新注册端口 + 三个既有端口的方法扩展）。

端口契约清单（故事文件「端口契约清单（SSOT）」）的测试侧镜像——防注册名、interface、
版本、生命周期与 owner 漂移（6.4-DF2 同族守护诉求在仪表盘消费面的落地）。

维度：
- 注册可达 / interface 一致 / 版本 / 生命周期 / owner / 实现模块路径——七个新注册端口
  （六个新增端口，加 `dead_letter_queue` 为既有 Protocol 首次注册）
- 四个 `build_*` 工厂的落位（`src.infrastructure.config.*`——组合根零私有函数纪律）
- 三个既有端口的兼容升版（`agent_repository`、`outbox_repo`、`exception_metrics`：
  v1.0.0 → v1.1.0，`compatibility` 含 `v1.0.0`，生命周期与 owner 不变）

形态对齐 test_port_contract_unified_cli.py：新端口的 interface 模块随实现 Task 才创建，
一律经 `importlib.import_module` 延迟导入——模块顶层 import 会使未交付端口的收集连坐。
契约测试不执行业务 IO（resolve 构造仅对象组装）；运行态维度（resolve 可达、工厂
getsource 锚、内省锚、CLI 消费对）由各实现 Task 增量补入，以 `-k <TestClass>` 逐端口验绿。

Run with:
    poetry run pytest tests/contracts/test_port_contract_health_dashboard.py -v
"""

from __future__ import annotations

import importlib
import inspect
from dataclasses import dataclass
from typing import Any

import pytest

from src.domain.ports.registry import Lifetime, _global_registry
from src.domain.ports.resolver import get_resolver


@dataclass(frozen=True)
class _PortExpectation:
    """新注册端口的契约期望（端口契约清单 SSOT 的测试侧镜像）。"""

    interface_module: str
    interface_name: str
    version: str
    lifetime: Lifetime
    owner: str
    module: str
    factory_module: str | None = None


# 七个新注册端口：名称 → 契约期望（`component_health_probes` 的 interface 是内置类型 tuple）
_NEW_PORTS: dict[str, _PortExpectation] = {
    "latency_metrics": _PortExpectation(
        interface_module="src.domain.ports.latency_metrics",
        interface_name="LatencyMetricsPort",
        version="v1.0.0",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
        module="src.infrastructure.monitoring.latency_metrics",
        factory_module="src.infrastructure.config.latency_metrics",
    ),
    "token_usage_ledger": _PortExpectation(
        interface_module="src.domain.ports.token_usage_ledger",
        interface_name="TokenUsageLedgerPort",
        version="v1.0.0",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
        module="src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository",
        factory_module="src.infrastructure.config.token_usage",
    ),
    "llm_usage_recorder": _PortExpectation(
        interface_module="src.infrastructure.monitoring.llm_usage_recorder",
        interface_name="LLMUsageRecorder",
        version="v1.0.0",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
        module="src.infrastructure.monitoring.llm_usage_recorder",
        factory_module="src.infrastructure.config.token_usage",
    ),
    "component_health_probes": _PortExpectation(
        interface_module="builtins",
        interface_name="tuple",
        version="v1.0.0",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        module="src.infrastructure.monitoring.component_probes",
        factory_module="src.infrastructure.config.health_dashboard",
    ),
    "health_dashboard_service": _PortExpectation(
        interface_module="src.application.ports.health_dashboard",
        interface_name="HealthDashboardPort",
        version="v1.0.0",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        module="src.application.services.health_dashboard_service",
    ),
    "health_dashboard_use_case": _PortExpectation(
        interface_module="src.application.use_cases.get_health_dashboard",
        interface_name="GetHealthDashboardUseCase",
        version="v1.0.0",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        module="src.application.use_cases.get_health_dashboard",
    ),
    "dead_letter_queue": _PortExpectation(
        interface_module="src.domain.ports.dead_letter_queue",
        interface_name="DeadLetterQueue",
        version="v1.0.0",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
        module="src.infrastructure.messaging.outbox.postgres_dead_letter_queue",
    ),
}

# 三个既有端口的兼容升版：名称 → (期望版本, 生命周期（不变）, owner（不变）)
_EXTENDED_PORTS: dict[str, tuple[str, Lifetime, str]] = {
    "agent_repository": ("v1.1.0", Lifetime.SCOPED, "platform"),
    "outbox_repo": ("v1.1.0", Lifetime.SINGLETON, "messaging-team"),
    "exception_metrics": ("v1.1.0", Lifetime.SINGLETON, "monitoring-team"),
}

_PREVIOUS_VERSION = "v1.0.0"


def _interface_cls(name: str) -> Any:
    """按端口名延迟导入 interface 类（新端口模块随实现 Task 创建——延迟导入防收集连坐）。"""
    expectation = _NEW_PORTS[name]
    if expectation.interface_module == "builtins":
        return tuple
    return getattr(importlib.import_module(expectation.interface_module), expectation.interface_name)


class TestNewPortRegistration:
    """七个新注册端口的注册面契约（注册可达 / interface / 版本 / 生命周期 / owner / 模块）。"""

    @pytest.mark.parametrize("name", sorted(_NEW_PORTS))
    def test_port_registered(self, name: str) -> None:
        """维度 1：注册可达（bootstrap 后 registry 可查——防注册名漂移）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.name == name

    @pytest.mark.parametrize("name", sorted(_NEW_PORTS))
    def test_interface_matches(self, name: str) -> None:
        """维度 2：interface 一致（组合根注册的 interface 与端口契约导入一致）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.interface is _interface_cls(name), f"{name} interface 与契约导入不一致"

    @pytest.mark.parametrize("name", sorted(_NEW_PORTS))
    def test_version_is_initial(self, name: str) -> None:
        """维度 3：首次注册版本 v1.0.0、无兼容声明（既有 Protocol 首次注册同理）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.version == _NEW_PORTS[name].version, f"{name} 版本应为 {_NEW_PORTS[name].version}"
        assert spec.compatibility == (), f"{name} 首次注册不应声明 compatibility"

    @pytest.mark.parametrize("name", sorted(_NEW_PORTS))
    def test_lifetime_matches(self, name: str) -> None:
        """维度 4：生命周期 SINGLETON（度量、账本与探测实例是进程级资源）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.lifetime == _NEW_PORTS[name].lifetime, f"{name} lifetime 应为 {_NEW_PORTS[name].lifetime}"

    @pytest.mark.parametrize("name", sorted(_NEW_PORTS))
    def test_owner_matches(self, name: str) -> None:
        """维度 5：owner 与端口契约清单一致。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.owner == _NEW_PORTS[name].owner, f"{name} owner 应为 {_NEW_PORTS[name].owner}"

    @pytest.mark.parametrize("name", sorted(_NEW_PORTS))
    def test_module_matches(self, name: str) -> None:
        """维度 6：实现模块路径与端口契约清单一致（延迟加载与内省的锚）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.module == _NEW_PORTS[name].module, f"{name} module 应为 {_NEW_PORTS[name].module}"

    @pytest.mark.parametrize("name", sorted(_NEW_PORTS))
    def test_impl_declared(self, name: str) -> None:
        """维度 7：impl 已声明（可调用工厂或延迟加载的模块路径字符串）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert callable(spec.impl) or (isinstance(spec.impl, str) and spec.impl), f"{name} impl 未声明"

    @pytest.mark.parametrize("name", sorted(name for name, item in _NEW_PORTS.items() if item.factory_module))
    def test_factory_lives_in_config_module(self, name: str) -> None:
        """维度 8：四个 build_* 工厂住 src.infrastructure.config（组合根零私有函数纪律）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert callable(spec.impl), f"{name} impl 应为工厂"
        module = inspect.getmodule(spec.impl)
        assert module is not None and module.__name__ == _NEW_PORTS[name].factory_module, (
            f"{name} 工厂应落位 {_NEW_PORTS[name].factory_module}"
        )


class TestExtendedPortVersions:
    """三个既有端口的兼容升版（追加读方法——版本 v1.1.0、compatibility 含 v1.0.0、其余不变）。"""

    @pytest.mark.parametrize("name", sorted(_EXTENDED_PORTS))
    def test_version_bumped_to_minor(self, name: str) -> None:
        """版本 v1.0.0 → v1.1.0（追加方法是兼容变更——不升主版本）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert spec.version == _EXTENDED_PORTS[name][0], f"{name} 版本应为 {_EXTENDED_PORTS[name][0]}"

    @pytest.mark.parametrize("name", sorted(_EXTENDED_PORTS))
    def test_compatibility_declares_previous_version(self, name: str) -> None:
        """compatibility 含 v1.0.0（消费方可按旧版本契约解析）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        assert _PREVIOUS_VERSION in spec.compatibility, f"{name} compatibility 应含 {_PREVIOUS_VERSION}"

    @pytest.mark.parametrize("name", sorted(_EXTENDED_PORTS))
    def test_lifetime_and_owner_unchanged(self, name: str) -> None:
        """生命周期与 owner 不因方法扩展而变。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"
        _, lifetime, owner = _EXTENDED_PORTS[name]
        assert spec.lifetime == lifetime, f"{name} lifetime 不应变"
        assert spec.owner == owner, f"{name} owner 不应变"


class TestLatencyMetricsPort:
    """latency_metrics 的运行态契约（Task 1 循环 B 增量：resolve 可达 + 进程级实例缓存）。"""

    def test_resolve_yields_sliding_window_instance(self) -> None:
        """resolve 产物是滑动窗口度量实现（真实构造仅对象组装零业务 IO）。"""
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.monitoring.latency_metrics import SlidingWindowLatencyMetrics

        instance = get_resolver().resolve("latency_metrics")
        assert isinstance(instance, SlidingWindowLatencyMetrics), type(instance).__name__

    def test_factory_caches_process_level_instance(self) -> None:
        """工厂的模块级实例缓存：重复构建返回同一实例，且 resolve 产物即该实例。

        直方图注册到 Prometheus 默认 REGISTRY（进程级资源）——去掉缓存后第二次构建会抛
        Duplicated timeseries，本断言即红。
        """
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.config.latency_metrics import build_latency_metrics

        resolver = get_resolver()
        first = build_latency_metrics(resolver)
        assert build_latency_metrics(resolver) is first, "重复构建应返回同一进程级实例"
        assert resolver.resolve("latency_metrics") is first, "resolve 产物应是工厂缓存的同一实例"


class TestRetrievalLatencyWiring:
    """两个检索服务的延迟打点接线（Task 2 循环 C 增量：工厂 getsource 锚 + 私有依赖内省锚）。"""

    _SEARCH_PORT_VERSIONS: dict[str, str] = {"hybrid_search_service": "v1.1.0", "layered_retrieval_service": "v1.0.0"}

    @pytest.mark.parametrize("port_name", sorted(_SEARCH_PORT_VERSIONS))
    def test_search_service_factory_injects_latency_metrics(self, port_name: str) -> None:
        """工厂源码含 latency_metrics 解析（getsource 锚——组合根接线不经旁路）。"""
        spec = _global_registry.get(port_name)
        assert spec is not None, f"端口 {port_name} 未注册"
        assert callable(spec.impl), f"{port_name} impl 应为工厂"
        source = inspect.getsource(spec.impl)
        assert '"latency_metrics"' in source, f"{port_name} 工厂应 resolve 注入 latency_metrics（getsource 锚）"

    @pytest.mark.parametrize("port_name", sorted(_SEARCH_PORT_VERSIONS))
    def test_resolved_search_service_holds_the_latency_port(self, port_name: str) -> None:
        """resolve 产物的私有依赖 ``_latency`` 恰是 latency_metrics 端口实例（内省锚）。"""
        from src.domain.ports.resolver import get_resolver

        resolver = get_resolver()
        latency = resolver.resolve("latency_metrics")
        service = resolver.resolve(port_name)
        assert getattr(service, "_latency", None) is latency, f"{port_name} 未持有 latency_metrics 端口实例"

    @pytest.mark.parametrize(("port_name", "version"), sorted(_SEARCH_PORT_VERSIONS.items()))
    def test_search_service_port_version_unchanged(self, port_name: str, version: str) -> None:
        """追加可选构造参数不是端口契约变更——两端口版本保持原值。"""
        spec = _global_registry.get(port_name)
        assert spec is not None, f"端口 {port_name} 未注册"
        assert spec.version == version, f"{port_name} 版本不应因可选依赖注入而变: {spec.version}"


class TestTokenUsageLedgerPort:
    """token_usage_ledger 的运行态契约（Task 3 循环 B 增量：resolve 可达 + 独立会话工厂内省锚）。"""

    def test_resolve_yields_ledger_implementing_the_port(self) -> None:
        """resolve 产物是 PostgreSQL 账本实现且满足 TokenUsageLedgerPort。"""
        from src.domain.ports.resolver import get_resolver
        from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort
        from src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository import (
            PostgreSQLTokenUsageLedger,
        )

        instance = get_resolver().resolve("token_usage_ledger")
        assert isinstance(instance, PostgreSQLTokenUsageLedger), type(instance).__name__
        assert isinstance(instance, TokenUsageLedgerPort), "账本实现应满足 TokenUsageLedgerPort"


class TestEventsSectionReadFaces:
    """events 段三个读面的运行态契约（Task 5 循环 C 增量：resolve 可达 + 方法面 + 读面委托）。"""

    def test_outbox_repository_exposes_both_backlog_reads(self) -> None:
        """outbox_repo 升 v1.1.0 且兼容 v1.0.0；resolve 产物具备 count_by_status / oldest_pending_at 且可调用."""
        from src.domain.ports.resolver import get_resolver

        spec = _global_registry.get("outbox_repo")
        assert spec is not None, "端口 outbox_repo 未注册"
        assert spec.version == "v1.1.0"
        assert "v1.0.0" in spec.compatibility
        repository = get_resolver().resolve("outbox_repo")
        for method in ("count_by_status", "oldest_pending_at"):
            assert callable(getattr(repository, method, None)), f"outbox_repo 实现缺少读方法 {method}"

    def test_dead_letter_queue_is_registered_and_counts_pending(self) -> None:
        """dead_letter_queue 为既有 Protocol 首次注册；resolve 产物是 PG 实现且具备 count_pending."""
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.messaging.outbox.postgres_dead_letter_queue import PostgresDeadLetterQueue

        spec = _global_registry.get("dead_letter_queue")
        assert spec is not None, "端口 dead_letter_queue 未注册"
        queue = get_resolver().resolve("dead_letter_queue")
        assert isinstance(queue, PostgresDeadLetterQueue), type(queue).__name__
        assert callable(getattr(queue, "count_pending", None)), "死信实现缺少 count_pending"

    def test_exception_metrics_collect_as_dict_delegates(self) -> None:
        """exception_metrics 升 v1.1.0 且兼容 v1.0.0；resolve 产物的 collect_as_dict 反映已记录的异常."""
        from src.domain.ports.resolver import get_resolver

        spec = _global_registry.get("exception_metrics")
        assert spec is not None, "端口 exception_metrics 未注册"
        assert spec.version == "v1.1.0"
        assert "v1.0.0" in spec.compatibility
        port = get_resolver().resolve("exception_metrics")
        port.record_exception("StorageError", "EXCEPTION_103")
        assert port.collect_as_dict().get("StorageError:EXCEPTION_103", 0) >= 1

    def test_ledger_holds_the_composition_root_session_factory(self) -> None:
        """账本持有组合根的 session_factory（独立短事务——不并入请求事务）。"""
        from src.domain.ports.resolver import get_resolver

        resolver = get_resolver()
        ledger = resolver.resolve("token_usage_ledger")
        assert getattr(ledger, "_session_factory", None) is resolver.resolve("session_factory")


class TestLlmUsageRecorderPort:
    """llm_usage_recorder 的运行态契约（Task 3 循环 C 增量：resolve 可达 + 四依赖内省锚 + 云端集合派生）。"""

    def test_resolve_yields_recorder_holding_its_dependencies(self) -> None:
        """resolve 产物是 LLMUsageRecorder；账本、metrics 与成本计算器三依赖即组合根端口实例."""
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.monitoring.llm_usage_recorder import LLMUsageRecorder

        resolver = get_resolver()
        recorder = resolver.resolve("llm_usage_recorder")
        assert isinstance(recorder, LLMUsageRecorder), type(recorder).__name__
        assert getattr(recorder, "_ledger", None) is resolver.resolve("token_usage_ledger")
        assert getattr(recorder, "_metrics", None) is resolver.resolve("metrics")
        assert getattr(recorder, "_cost_calculator", None) is resolver.resolve("cost_calculator")

    def test_cloud_models_derive_from_udmr_cloud_configs(self) -> None:
        """云端模型名集合等于 UDMR 配置里各云端项的模型名（停用项已被解析滤除；不以主开关门控）。"""
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.config.udmr import UDMRConfig

        recorder = get_resolver().resolve("llm_usage_recorder")
        expected = frozenset(cloud.model for cloud in UDMRConfig.from_env().cloud_configs if cloud.model)
        assert getattr(recorder, "_cloud_models", None) == expected

    def test_llm_client_factory_injects_the_usage_recorder(self) -> None:
        """llm_client 工厂源码含 llm_usage_recorder 解析（getsource 锚——用量捕获接线不经旁路）。"""
        spec = _global_registry.get("llm_client")
        assert spec is not None, "端口 llm_client 未注册"
        assert callable(spec.impl), "llm_client impl 应为工厂"
        source = inspect.getsource(spec.impl)
        assert '"llm_usage_recorder"' in source, "llm_client 工厂应 resolve 注入 llm_usage_recorder（getsource 锚）"

    def test_resolved_llm_client_holds_the_usage_recorder(self) -> None:
        """resolve 出的 LLM 客户端持有 llm_usage_recorder 端口实例（内省锚）。"""
        from src.domain.ports.resolver import get_resolver

        resolver = get_resolver()
        client = resolver.resolve("llm_client")
        assert getattr(client, "_usage_recorder", None) is resolver.resolve("llm_usage_recorder")


class TestComponentHealthProbesPort:
    """component_health_probes 的运行态契约（Task 4 循环 B 增量：resolve 可达 + 六探测与 COMPONENTS 逐一相等）。"""

    def test_resolve_returns_six_probes_matching_the_catalog(self) -> None:
        """resolve 返回恰六个探测，顺序、组件名与关键性同 COMPONENTS；每个探测满足 ComponentProbePort."""
        from src.domain.ports.component_probe import ComponentProbePort
        from src.domain.ports.resolver import get_resolver
        from src.domain.value_objects.component_health import COMPONENTS

        probes = get_resolver().resolve("component_health_probes")
        assert isinstance(probes, tuple) and len(probes) == 6
        for probe, spec in zip(probes, COMPONENTS, strict=True):
            assert isinstance(probe, ComponentProbePort), type(probe).__name__
            assert probe.component is spec, f"探测身份应与清单同一对象: {spec.name}"

    def test_self_timed_probes_stay_strictly_inside_the_outer_budget(self) -> None:
        """工厂装配的 RabbitMQ 连接超时与 MinIO 请求超时统一取预算的 0.8 倍（严格小于外层预算）。"""
        from src.domain.ports.component_probe import DEFAULT_PROBE_TIMEOUT_SECONDS, PROBE_INNER_TIMEOUT_RATIO
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.monitoring.component_probes import MinioHttpHealthProbe, RabbitMQComponentProbe

        expected = DEFAULT_PROBE_TIMEOUT_SECONDS * PROBE_INNER_TIMEOUT_RATIO
        probes = get_resolver().resolve("component_health_probes")
        for probe in probes:
            if isinstance(probe, RabbitMQComponentProbe):
                assert probe._inner_timeout == pytest.approx(expected)
            if isinstance(probe, MinioHttpHealthProbe):
                assert probe._timeout == pytest.approx(expected)
        assert expected < DEFAULT_PROBE_TIMEOUT_SECONDS


class TestHealthDashboardWiring:
    """聚合服务与用例的接线（Task 6E 增量：工厂依赖名 getsource 锚 + resolve 可达 + 私有依赖内省锚）。"""

    #: 聚合服务工厂必须按名解析的十个端口（码集经 get_server_error_codes 派生，不是端口）
    _SERVICE_PORT_DEPENDENCIES: tuple[str, ...] = (
        "component_health_probes",
        "latency_metrics",
        "token_usage_ledger",
        "agent_repository",
        "snapshot_repository",
        "cache_metrics",
        "outbox_repo",
        "dead_letter_queue",
        "exception_metrics",
        "agent_tracing",
    )

    @staticmethod
    def _factory(port_name: str) -> Any:
        spec = _global_registry.get(port_name)
        assert spec is not None, f"端口 {port_name} 未注册"
        assert callable(spec.impl), f"{port_name} impl 应为工厂"
        return spec.impl

    @pytest.mark.parametrize("dependency", _SERVICE_PORT_DEPENDENCIES)
    def test_service_factory_names_the_port(self, dependency: str) -> None:
        """聚合服务工厂源码含该依赖的端口名（getsource 锚——接线不经旁路）。"""
        assert f'"{dependency}"' in inspect.getsource(self._factory("health_dashboard_service")), (
            f"health_dashboard_service 工厂应按名解析 {dependency}"
        )

    def test_service_factory_derives_the_server_error_codes(self) -> None:
        """码集由组合根自统一异常处理器的公开辅助派生后注入（application 层不 import interfaces 层）。"""
        assert "get_server_error_codes" in inspect.getsource(self._factory("health_dashboard_service"))

    def test_use_case_factory_resolves_the_service_port(self) -> None:
        """用例工厂按名解析 health_dashboard_service."""
        assert '"health_dashboard_service"' in inspect.getsource(self._factory("health_dashboard_use_case"))

    def test_resolved_service_satisfies_the_port(self) -> None:
        """resolve 产物是 HealthDashboardService 且满足 HealthDashboardPort（runtime_checkable）。"""
        from src.application.ports.health_dashboard import HealthDashboardPort
        from src.application.services.health_dashboard_service import HealthDashboardService

        service = get_resolver().resolve("health_dashboard_service")
        assert isinstance(service, HealthDashboardService), type(service).__name__
        assert isinstance(service, HealthDashboardPort), "聚合服务应满足 HealthDashboardPort"

    @pytest.mark.parametrize(
        ("attribute", "port_name", "scoped"),
        [
            ("_probes", "component_health_probes", False),
            ("_latency", "latency_metrics", False),
            ("_token_ledger", "token_usage_ledger", False),
            ("_agent_repository", "agent_repository", True),
            ("_snapshot_repository", "snapshot_repository", True),
            ("_cache_metrics", "cache_metrics", False),
            ("_outbox_repository", "outbox_repo", False),
            ("_dead_letter_queue", "dead_letter_queue", False),
            ("_tracing", "agent_tracing", False),
        ],
    )
    def test_resolved_service_holds_the_registered_port(self, attribute: str, port_name: str, scoped: bool) -> None:
        """resolve 产物的私有依赖来自该端口（内省锚）.

        SINGLETON 端口断言同一实例；SCOPED 端口按作用域上下文缓存——跨上下文解析得到新实例，断言同一实现类
        （SINGLETON 服务捕获 SCOPED 依赖的声明见组合关注记）.
        """
        resolver = get_resolver()
        held = getattr(resolver.resolve("health_dashboard_service"), attribute, None)
        registered = resolver.resolve(port_name)
        if scoped:
            assert held is not None and type(held) is type(registered), f"{attribute} 不是端口 {port_name} 的实现类实例"
        else:
            assert held is registered, f"{attribute} 未持有端口 {port_name} 的实例"

    def test_exception_metrics_dependency_is_judged_by_the_implementation_class(self) -> None:
        """异常指标端口 Protocol 不是 runtime_checkable——对其实现类判定."""
        from src.infrastructure.monitoring.exception_metrics_adapter import ExceptionMetricsAdapter

        service = get_resolver().resolve("health_dashboard_service")
        assert isinstance(getattr(service, "_exception_metrics", None), ExceptionMetricsAdapter)

    def test_resolved_service_carries_the_derived_server_error_codes(self) -> None:
        """注入的码集：含精确注册的 5xx 码与经 issubclass 回退的 5xx 码；不含 4xx 码、占位码与未覆写 code 者."""
        codes = getattr(get_resolver().resolve("health_dashboard_service"), "_server_error_codes", None)

        assert isinstance(codes, frozenset)
        assert {"EXCEPTION_103", "EXCEPTION_105"} <= codes
        assert not ({"EXCEPTION_204", "EXCEPTION_1XX", "EXCEPTION_3XX", "EXCEPTION_000"} & codes)

    def test_resolved_use_case_delegates_to_the_registered_service(self) -> None:
        """resolve 产物是 GetHealthDashboardUseCase，其服务依赖恰是已注册的聚合服务实例."""
        from src.application.use_cases.get_health_dashboard import GetHealthDashboardUseCase

        resolver = get_resolver()
        use_case = resolver.resolve("health_dashboard_use_case")
        assert isinstance(use_case, GetHealthDashboardUseCase), type(use_case).__name__
        assert getattr(use_case, "_service", None) is resolver.resolve("health_dashboard_service")


class TestSystemCliConsumption:
    """system 命令组的命令-端口消费对（Task 8B 增量：两条命令共用 health_dashboard_use_case——7-1 的消费对形态）。"""

    _PAIRS: tuple[tuple[str, str], ...] = (
        ("system health", "health_dashboard_use_case"),
        ("system monitor", "health_dashboard_use_case"),
    )

    @pytest.mark.parametrize(("command", "port"), _PAIRS)
    def test_consumed_port_is_registered(self, command: str, port: str) -> None:
        """消费对的端口注册可达."""
        assert _global_registry.get(port) is not None, f"命令 {command} 消费的端口 {port} 未注册"

    @pytest.mark.parametrize(("command", "port"), _PAIRS)
    def test_dry_run_declares_the_consumed_port_without_resolving(self, command: str, port: str) -> None:
        """经统一 CLI 应用执行该命令的 --dry-run：载荷 port 等于消费端口，且端口解析器零调用."""
        import json as json_module

        from typer.testing import CliRunner

        from src.interfaces.cli.main import create_cli_app

        calls: list[str] = []

        def _resolve(name: str) -> Any:
            calls.append(name)
            raise KeyError(name)

        result = CliRunner().invoke(create_cli_app(_resolve), [*command.split(), "--dry-run", "--format", "json"])

        assert result.exit_code == 0, result.output
        assert json_module.loads(result.stdout)["port"] == port
        assert calls == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
