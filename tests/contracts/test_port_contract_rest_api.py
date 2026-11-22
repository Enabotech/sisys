"""Story 7-2 — REST API 端口消费契约测试（18 唯一端口注册面可达）。

Subtask 0.2 载体：Story 端口消费 SSOT 表是唯一事实源——15 行端点-端口消费对
（3 行双端口：tool schema[registry+loader]/plan export[markdown+pdf]/auth 族
[auth_service+permission_service]）构成 18 唯一注册名。本测试逐一断言注册面
可达与元数据契约，防注册名漂移（7-1 Subtask 0.4 同款零 IO 直查形态）。

lifetime 断言口径：traceability_tree_use_case 的 SINGLETON→SCOPED 迁移断言
（连同 traceability_tree_service）归 Task 2 🔴红阶段编写（防 Task 0→2 间
CI 可见红窗——Story R1 定谳），故本文件 lifetime 维度暂不含该端口。

Run with:
    poetry run pytest tests/contracts/test_port_contract_rest_api.py -v
"""

from __future__ import annotations

from typing import Any

import pytest

from src.domain.ports.registry import _global_registry

# 18 唯一端口清单（SSOT 表）：名称 → (interface 模块, interface 类名, 期望 lifetime)
# traceability_tree_use_case 不在 lifetime 断言面（迁移断言归 Task 2，见文件头注记）。
_PORT_IMPORTS: dict[str, tuple[str, str, str | None]] = {
    "auth_service": ("src.domain.ports.auth_service", "AuthServicePort", "SINGLETON"),
    "permission_service": ("src.domain.ports.permission_service", "PermissionServicePort", "SINGLETON"),
    "metrics": ("src.application.ports.metrics_port", "MetricsPort", "SINGLETON"),
    "document_parsing_service": ("src.application.services.document_parsing_service", "DocumentParsingService", "SCOPED"),
    "document_repository": ("src.domain.ports.document_repository", "DocumentRepositoryPort", "SCOPED"),
    "traceability_tree_use_case": ("src.application.use_cases.get_traceability_tree", "GetTraceabilityTreeUseCase", None),
    "tool_execution_service": ("src.application.ports.tool_execution_service", "ToolExecutionServicePort", "SCOPED"),
    "tool_registry_service": ("src.application.ports.tool_registry_service", "ToolRegistryServicePort", "SCOPED"),
    "skill_loader": ("src.application.ports.skill_loader", "SkillLoaderPort", "SCOPED"),
    "agent_workflow_use_case": ("src.application.use_cases.run_agent_workflow", "RunAgentWorkflowUseCase", "SINGLETON"),
    "blm_planning_use_case": ("src.application.use_cases.run_blm_planning", "RunBlmPlanningUseCase", "SINGLETON"),
    "blm_planning_status_use_case": (
        "src.application.use_cases.get_blm_planning_status",
        "GetBlmPlanningStatusUseCase",
        "SINGLETON",
    ),
    "report_generation_use_case": (
        "src.application.use_cases.generate_markdown_report",
        "GenerateMarkdownReportUseCase",
        "SINGLETON",
    ),
    "pdf_report_generation_use_case": (
        "src.application.use_cases.generate_pdf_report",
        "GeneratePdfReportUseCase",
        "SINGLETON",
    ),
    "checkpoint_list_use_case": ("src.application.use_cases.checkpoint_approval", "ListCheckpointsUseCase", "SINGLETON"),
    "checkpoint_recovery_use_case": ("src.application.use_cases.create_checkpoint", "RecoverCheckpointUseCase", "SINGLETON"),
    "checkpoint_recovery_execute_use_case": (
        "src.application.use_cases.checkpoint_approval",
        "ExecuteCheckpointRecoveryUseCase",
        "SINGLETON",
    ),
    "blm_chain_trace_use_case": ("src.application.use_cases.get_blm_chain_trace", "GetBlmChainTraceUseCase", "SINGLETON"),
}

# 15 行端点-端口消费对（SSOT 表行序；auth 族含 roles 端点的 permission_service 消费）
_ENDPOINT_PORT_PAIRS: tuple[tuple[str, str], ...] = (
    ("auth login/refresh/logout/me 族", "auth_service"),
    ("auth roles 族", "permission_service"),
    ("system metrics", "metrics"),
    ("document parse", "document_parsing_service"),
    ("plan trace", "traceability_tree_use_case"),
    ("document versions", "document_repository"),
    ("tool execute", "tool_execution_service"),
    ("tool schema", "tool_registry_service"),
    ("tool schema", "skill_loader"),
    ("agent run", "agent_workflow_use_case"),
    ("plan generate", "blm_planning_use_case"),
    ("plan status", "blm_planning_status_use_case"),
    ("plan export markdown", "report_generation_use_case"),
    ("plan export pdf", "pdf_report_generation_use_case"),
    ("checkpoint list", "checkpoint_list_use_case"),
    ("checkpoint show", "checkpoint_recovery_use_case"),
    ("checkpoint recover", "checkpoint_recovery_execute_use_case"),
    ("archive query", "blm_chain_trace_use_case"),
)


def _interface_cls(name: str) -> Any:
    """按端口名延迟导入 interface 类（契约测试零业务 IO）。"""
    import importlib

    module_path, cls_name, _ = _PORT_IMPORTS[name]
    return getattr(importlib.import_module(module_path), cls_name)


class TestRestApiPortContracts:
    """REST API 18 唯一端口契约（注册可达/interface 一致/lifetime/元数据/resolve 可达）。"""

    @pytest.mark.parametrize("name", sorted(_PORT_IMPORTS))
    def test_port_registered(self, name: str) -> None:
        """维度 1：注册可达（bootstrap 后 registry 可查——防注册名漂移）。"""
        spec = _global_registry.get(name)
        assert spec is not None, f"端口 {name} 未注册"

    @pytest.mark.parametrize("name", sorted(_PORT_IMPORTS))
    def test_interface_matches(self, name: str) -> None:
        """维度 2：interface 类一致（组合根注册的 interface 与端口契约导入一致）。"""
        spec = _global_registry.get(name)
        assert spec is not None
        assert spec.interface is _interface_cls(name), f"{name} interface 与契约导入不一致"

    @pytest.mark.parametrize("name", [n for n, (_, _, lt) in _PORT_IMPORTS.items() if lt is not None])
    def test_lifetime_matches(self, name: str) -> None:
        """维度 3：生命周期一致（组合根冻结态；traceability_tree_use_case 归 Task 2 迁移断言）。"""
        from src.domain.ports.registry import Lifetime

        spec = _global_registry.get(name)
        assert spec is not None
        expected = getattr(Lifetime, _PORT_IMPORTS[name][2] or "")
        assert spec.lifetime == expected, f"{name} lifetime 应为 {expected}"

    @pytest.mark.parametrize("name", sorted(_PORT_IMPORTS))
    def test_spec_metadata_complete(self, name: str) -> None:
        """维度 4：PortSpec 元数据齐备（version/module/owner/impl callable 或字符串延迟加载）。"""
        spec = _global_registry.get(name)
        assert spec is not None
        assert spec.version.startswith("v"), f"{name} version 缺失"
        assert spec.module, f"{name} module 缺失"
        assert spec.owner, f"{name} owner 缺失"
        assert callable(spec.impl) or isinstance(spec.impl, str), f"{name} impl 应为工厂或延迟加载字符串"

    @pytest.mark.parametrize("name", sorted(_PORT_IMPORTS))
    def test_resolve_yields_interface_instance(self, name: str) -> None:
        """维度 5：resolve 可达 + 产物满足 interface 行为面（真实构造仅对象组装零业务 IO）。

        MetricsPort 等端口为未标 runtime_checkable 的 Protocol，isinstance 不可用
        （TypeError）——按 test_port_contract_application.py 先例以方法面行为验证
        代替结构检查（Protocol 测试原则：行为验证优先）。
        """
        from src.domain.ports.resolver import resolve

        instance = resolve(name)
        interface_cls = _interface_cls(name)
        method_names = [attr for attr in dir(interface_cls) if not attr.startswith("_")]
        assert method_names, f"{name} interface {interface_cls.__name__} 无公共方法面可验证"
        for method in method_names:
            attr = getattr(instance, method, None)
            assert callable(attr), f"{name} resolve 产物缺方法 {method}（interface 契约面）"


class TestEndpointPortConsumptionMatrix:
    """端点-端口消费对口径守卫（15 行消费对 / 18 唯一端口——SSOT 表口径）。"""

    def test_unique_port_count(self) -> None:
        """唯一端口数 = 18（3 行双端口使 18 = 15 行 + 3——R1 口径推导）。"""
        assert len(_PORT_IMPORTS) == 18
        assert len({port for _, port in _ENDPOINT_PORT_PAIRS}) == 18

    @pytest.mark.parametrize("pair", _ENDPOINT_PORT_PAIRS)
    def test_pair_port_registered(self, pair: tuple[str, str]) -> None:
        """逐消费对端口注册可达（SSOT 表接线断言清单）。"""
        endpoint, port = pair
        spec = _global_registry.get(port)
        assert spec is not None, f"端点 {endpoint} 消费的端口 {port} 未注册"

    def test_consumed_ports_all_in_registry(self) -> None:
        """消费面端口全部在 18 唯一端口清单内（禁超 SSOT 消费未登记端口）。"""
        consumed = {port for _, port in _ENDPOINT_PORT_PAIRS}
        assert consumed == set(_PORT_IMPORTS), "消费面与 18 唯一端口清单不一致"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
