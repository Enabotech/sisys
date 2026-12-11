"""system 命令组（health / monitor）

两级形态（service + action——interface-design §4.3 既有口径）：``sisys system health`` 输出六个
基础设施组件的实时健康，``sisys system monitor`` 输出运行监控快照或摘要行。

typer 命令定义层；编排与端口消费归 ``controllers/system_controller.py``。两条命令是查询命令
（退出码恒 0），``--yes``/``--dry-run``/``--mock`` 遵守 7-1 的既有短路契约；CLI 面不经网关、
无角色门（信任边界是主机账号与 ``.env`` 读权限）。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer

from src.interfaces.cli import _params
from src.interfaces.cli.controllers.base import CommandContext, execute_command
from src.interfaces.cli.controllers.system_controller import PORT_NAME, run_health, run_monitor


def build_app(resolve: Callable[[str], Any]) -> typer.Typer:
    """构造 system 命令组（挂载 health / monitor 两命令）.

    Args:
        resolve: 端口解析函数（工厂注入）

    Returns:
        system 模块 typer.Typer 子应用
    """
    system_app = typer.Typer(help="系统运维（health 组件健康 / monitor 运行监控）")

    @system_app.command("health")
    def health(
        yes: _params.YesOption = False,
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> int:
        """六个基础设施组件的实时健康（json 输出组件段）."""
        ctx = CommandContext(
            command="system health",
            port_name=PORT_NAME,
            fmt=fmt.value,
            dry_run=dry_run,
            mock=mock,
            yes=yes,
        )
        return execute_command(ctx, resolve, lambda r: run_health(fmt=fmt.value, resolve=r))

    @system_app.command("monitor")
    def monitor(
        yes: _params.YesOption = False,
        dry_run: _params.DryRunOption = False,
        mock: _params.MockOption = False,
        fmt: _params.FormatOption = _params.OutputFormat.TABLE,
    ) -> int:
        """运行监控（json 输出完整快照；table / pretty 输出摘要行）.

        退出码恒 0——系统状态经输出表达，脚本判定请解析 --format json 的 status。检索延迟、缓存命中与
        异常计数是进程本地状态：独立进程的本命令里恒为空态值（样本 0、分位数 null、计数 0），available 仍为 true。
        outbox_oldest_pending_age_seconds 超过 300 秒（outbox_stale_seconds 的缺省值）即令 status 降级。
        """
        ctx = CommandContext(
            command="system monitor",
            port_name=PORT_NAME,
            fmt=fmt.value,
            dry_run=dry_run,
            mock=mock,
            yes=yes,
        )
        return execute_command(ctx, resolve, lambda r: run_monitor(fmt=fmt.value, resolve=r))

    return system_app
