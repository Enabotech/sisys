"""CLI 无障碍命令组定义（``sisys accessibility``，Story 7-5）。

提供三条查询/诊断子命令（``tokens`` / ``check-contrast`` / ``audit-html``），
统一声明全部 6 项共享选项、返回 ``int`` 退出码并透传 ``NO_COLOR`` 环境变量，模块顶层零重导入。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer

from src.interfaces.adapters.accessibility_adapter import AccessibilityAdapter
from src.interfaces.cli import _params
from src.interfaces.cli.controllers import accessibility_controller


def build_app(resolve: Callable[[str], Any]) -> typer.Typer:
    """构建 ``sisys accessibility`` 子命令组应用。

    Args:
        resolve: 端口解析函数（由主 CLI 工厂或测试替身注入）。

    Returns:
        配置完成的 ``typer.Typer`` 子命令组实例。
    """
    no_color = AccessibilityAdapter.is_no_color_enabled()
    app = typer.Typer(
        help="无障碍设计（WCAG 2.1 AA）合规令牌查询、对比度校验与 HTML 静态审计",
        no_args_is_help=True,
        rich_markup_mode=None if no_color else "rich",
        pretty_exceptions_enable=not no_color,
    )

    @app.command("tokens")
    def tokens_cmd(
        theme: str = typer.Option("light", "--theme", help="主题名称（light / dark / high-contrast）"),
        yes: _params.YesOption = False,
        cost_budget: _params.CostBudgetOption = None,
        session: _params.SessionOption = "",
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> int:
        """查询 WCAG 2.1 AA 权威设计令牌、快捷键与双重编码目录。"""
        return accessibility_controller.run_tokens(
            resolve,
            theme=theme,
            yes=yes,
            cost_budget=cost_budget,
            session=session,
            dry_run=dry_run,
            mock=mock,
            fmt=fmt,
        )

    @app.command("check-contrast")
    def check_contrast_cmd(
        fg: str = typer.Option(..., "--fg", help="前景色 6 位十六进制值（例如 #0958D9）"),
        bg: str = typer.Option(..., "--bg", help="背景色 6 位十六进制值（例如 #FFFFFF）"),
        target: str = typer.Option(
            "normal_text",
            "--target",
            help="评估目标类别（normal_text / large_text / ui_component）",
        ),
        yes: _params.YesOption = False,
        cost_budget: _params.CostBudgetOption = None,
        session: _params.SessionOption = "",
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> int:
        """按 W3C WCAG 2.1 精确公式校验单组前景/背景色对比度。"""
        return accessibility_controller.run_check_contrast(
            resolve,
            fg=fg,
            bg=bg,
            target=target,
            yes=yes,
            cost_budget=cost_budget,
            session=session,
            dry_run=dry_run,
            mock=mock,
            fmt=fmt,
        )

    @app.command("audit-html")
    def audit_html_cmd(
        file: str = typer.Option(..., "--file", help="待审计本地 HTML 文件路径（UTF-8，不超过 2 MiB）"),
        level: str = typer.Option("AA", "--level", help="WCAG 审计等级（AA / AAA）"),
        yes: _params.YesOption = False,
        cost_budget: _params.CostBudgetOption = None,
        session: _params.SessionOption = "",
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> int:
        """对本地 HTML 文件执行 10 条 WCAG 2.1 静态无障碍合规审计。"""
        return accessibility_controller.run_audit_html(
            resolve,
            file_path=file,
            level=level,
            yes=yes,
            cost_budget=cost_budget,
            session=session,
            dry_run=dry_run,
            mock=mock,
            fmt=fmt,
        )

    return app


__all__ = ["build_app"]
