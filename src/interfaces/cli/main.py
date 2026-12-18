"""CLI 主入口工厂（create_cli_app）

统一 ``sisys`` 入口的 typer 应用工厂（DC-2）：``resolve`` 函数由
``src/entrypoints/main_cli.py`` 组装层注入，interfaces 层零组合根知识
（importlinter 传导禁令合规）。

九模块命令组挂载形态（R3-4 / Story 7-4 / Story 7-5 / Story 7-6）：九模块命令组全部由 ``commands/`` 包实现
（``--help`` 自描述即可达挂载断言）。前六组是三级结构（service / resource /
action）；``system``（Story 7-4）、``accessibility``（Story 7-5）与 ``contract``（Story 7-6）
是两级形态（service + action），与三级结构自述并存。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer

_APP_HELP = (
    "SISYS 战略规划与决策智能平台统一入口（document/tool/agent/plan/checkpoint/archive/system/accessibility/contract 九模块）"
)

# 骨架态命令组注册表（九模块已全部由 commands/ 包实现替换——R3-4/7-4/7-5/7-6 收官）
_MODULE_GROUPS: dict[str, str] = {}


def _print_version(value: bool) -> None:
    """--version 选项回调（R3-6 豁免边界：顶层前置形态无尾置可达性问题）。"""
    if value:
        from importlib.metadata import version

        try:
            package_version = version("sisys")
        except Exception:  # 元数据缺失（开发形态）回退占位——版本可观测优先
            package_version = "0.0.0+dev"
        typer.echo(f"sisys version {package_version}")
        raise typer.Exit


def create_cli_app(resolve: Callable[[str], Any]) -> typer.Typer:
    """构造统一 CLI 应用（九模块命令组挂载+--version 顶层选项+NO_COLOR 感知）。

    Args:
        resolve: 端口解析函数（由入口组装层注入——懒 bootstrap 包装或测试 stub）

    Returns:
        typer.Typer 应用实例（--help 自描述三级命令结构）
    """

    def _root(
        version: bool = typer.Option(None, "--version", callback=_print_version, is_eager=True, help="显示版本号"),
    ) -> None:
        """SISYS 统一入口（sisys <service> <resource> <action> 三级命令结构）。"""

    from src.interfaces.adapters.accessibility_adapter import AccessibilityAdapter

    no_color = AccessibilityAdapter.is_no_color_enabled()
    app = typer.Typer(
        help=_APP_HELP,
        no_args_is_help=True,
        invoke_without_command=True,
        rich_markup_mode=None if no_color else "rich",
        pretty_exceptions_enable=not no_color,
    )
    app.callback()(_root)
    from src.interfaces.cli.commands.accessibility_commands import build_app as build_accessibility_app
    from src.interfaces.cli.commands.agent_commands import build_app as build_agent_app
    from src.interfaces.cli.commands.archive_commands import build_app as build_archive_app
    from src.interfaces.cli.commands.checkpoint_commands import build_app as build_checkpoint_app
    from src.interfaces.cli.commands.contract_commands import build_app as build_contract_app
    from src.interfaces.cli.commands.document_commands import build_app as build_document_app
    from src.interfaces.cli.commands.planning_commands import build_app as build_plan_app
    from src.interfaces.cli.commands.system_commands import build_app as build_system_app
    from src.interfaces.cli.commands.tool_commands import build_app as build_tool_app

    app.add_typer(build_document_app(resolve), name="document")
    app.add_typer(build_tool_app(resolve), name="tool")
    app.add_typer(build_agent_app(resolve), name="agent")
    app.add_typer(build_plan_app(resolve), name="plan")
    app.add_typer(build_checkpoint_app(resolve), name="checkpoint")
    app.add_typer(build_archive_app(resolve), name="archive")
    app.add_typer(build_system_app(resolve), name="system")
    app.add_typer(build_accessibility_app(resolve), name="accessibility")
    app.add_typer(build_contract_app(resolve), name="contract")
    for module_name, module_help in _MODULE_GROUPS.items():
        app.add_typer(typer.Typer(help=module_help), name=module_name)
    return app
