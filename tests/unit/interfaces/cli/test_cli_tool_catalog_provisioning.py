"""统一 CLI 入口的工具目录装载不变量（7-2-DF9——CLI 入口同缺口回归锁）.

REST 入口在应用工厂装配期装载工具目录（Story 7-2 代码审查 CR1-01）；CLI 的 planning/agent
控制器只解析用例、不装载——全新进程里 ``sisys plan generate`` 的工具步静默降级（380）而退出码
为 0、``agent run`` 含工具步失败。本用例从 CLI 入口的懒引导路径出发，不访问任何 tool 子命令
即断言目录满额。
"""

from __future__ import annotations

from src.domain.entities.strategic_tool_catalog import TOOL_CATALOG
from src.domain.ports.resolver import get_resolver, resolve
from src.entrypoints.main_cli import _ensure_bootstrapped


class TestCliToolCatalogProvisioning:
    """CLI 引导后工具目录即满额（入口无关的装配不变量）."""

    def test_catalog_is_full_once_cli_entry_is_bootstrapped(self) -> None:
        """CLI 懒引导后、未访问任何 tool 子命令：工具目录满额且全部可按名解析.

        先清 SCOPED 缓存——同 worker 的前序用例可能经 REST 应用工厂留下已装载的仓储实例，
        不清则本断言对「CLI 入口未装载」恒绿。
        """
        get_resolver().clear_scoped()
        _ensure_bootstrapped()
        registry = resolve("tool_registry_service")
        assert registry.tool_count() == len(TOOL_CATALOG), "CLI 入口引导后工具目录未装载——plan generate 的工具步将静默降级"
        for tool in TOOL_CATALOG:
            assert registry.get_tool(tool_name=tool.name).tool_id == tool.tool_id
