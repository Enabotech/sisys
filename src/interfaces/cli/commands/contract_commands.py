"""CLI 契约治理命令组定义（``sisys contract``，Story 7-6）。

两级形态（``service + action``，与 ``system`` / ``accessibility`` 并存）：提供 ``check`` / ``compat`` / ``diff``
三条子命令，统一声明全部 6 项共享选项；控制器返回 ``int`` 退出码，命令入口对非零返回码显式
``raise typer.Exit(code=code)``（typer 忽略命令函数返回值——不转换即恒退出 0）。模块顶层零重导入。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer

from src.interfaces.adapters.accessibility_adapter import AccessibilityAdapter
from src.interfaces.cli import _params
from src.interfaces.cli.controllers import contract_controller

_DEFAULT_SPEC = "docs/api/openapi.yaml"
_DEFAULT_BASELINES_DIR = "docs/api/baselines"


def _exit(code: int) -> None:
    """非零退出码转为 ``typer.Exit``（typer 不以命令函数返回值判定退出码）。"""
    if code != 0:
        raise typer.Exit(code=code)


def build_app(resolve: Callable[[str], Any]) -> typer.Typer:
    """构建 ``sisys contract`` 子命令组应用。

    Args:
        resolve: 端口解析函数（由主 CLI 工厂或测试替身注入）。

    Returns:
        配置完成的 ``typer.Typer`` 子命令组实例。
    """
    no_color = AccessibilityAdapter.is_no_color_enabled()
    app = typer.Typer(
        help="API 契约治理（OpenAPI 3.1）：规范校验 check、基线兼容 compat 与逐对差异 diff",
        no_args_is_help=True,
        rich_markup_mode=None if no_color else "rich",
        pretty_exceptions_enable=not no_color,
    )

    @app.command("check")
    def check_cmd(
        spec: str = typer.Option(_DEFAULT_SPEC, "--spec", help="OpenAPI 规范文件路径（主规范或嵌入微服务规范）"),
        lenient: bool = typer.Option(
            False,
            "--lenient",
            help="宽松口径（嵌入微服务规范：不强制 DomainErrorResponse 纯净度规则）",
        ),
        yes: _params.YesOption = False,
        cost_budget: _params.CostBudgetOption = None,
        session: _params.SessionOption = "",
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> None:
        """校验规范：OAS 3.1 结构校验 + 领域纯净度 lint（L1–L8）；有问题退出 1。"""
        _exit(
            contract_controller.run_check(
                resolve,
                spec=spec,
                enforce_domain_error=not lenient,
                yes=yes,
                cost_budget=cost_budget,
                session=session,
                dry_run=dry_run,
                mock=mock,
                fmt=fmt,
            )
        )

    @app.command("compat")
    def compat_cmd(
        current: str = typer.Option(_DEFAULT_SPEC, "--current", help="当前 OpenAPI 规范文件路径"),
        baselines_dir: str = typer.Option(_DEFAULT_BASELINES_DIR, "--baselines-dir", help="基线目录（openapi-v*.yaml）"),
        window: int = typer.Option(2, "--window", help="基线窗口（1–2：对最近 N 个基线逐对 diff；越界拒绝执行）"),
        yes: _params.YesOption = False,
        cost_budget: _params.CostBudgetOption = None,
        session: _params.SessionOption = "",
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> None:
        """兼容门禁：当前规范相对窗口内全部基线零破坏性变更；不兼容或零基线退出 1。"""
        _exit(
            contract_controller.run_compat(
                resolve,
                current=current,
                baselines_dir=baselines_dir,
                window=window,
                yes=yes,
                cost_budget=cost_budget,
                session=session,
                dry_run=dry_run,
                mock=mock,
                fmt=fmt,
            )
        )

    @app.command("diff")
    def diff_cmd(
        current: str = typer.Option(..., "--current", help="当前 OpenAPI 规范文件路径"),
        baseline: str = typer.Option(..., "--baseline", help="对照基线 OpenAPI 规范文件路径"),
        yes: _params.YesOption = False,
        cost_budget: _params.CostBudgetOption = None,
        session: _params.SessionOption = "",
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> None:
        """逐对差异：当前规范相对指定基线的 30 类变更明细；存在破坏性变更退出 1。"""
        _exit(
            contract_controller.run_diff(
                resolve,
                current=current,
                baseline=baseline,
                yes=yes,
                cost_budget=cost_budget,
                session=session,
                dry_run=dry_run,
                mock=mock,
                fmt=fmt,
            )
        )

    return app


__all__ = ["build_app"]
