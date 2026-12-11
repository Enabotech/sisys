"""system 命令控制器（Story 7-4）

消费端口：``health_dashboard_use_case``（``execute()`` → 健康度仪表盘快照）——命令直接经端口解析器调用，
不走 HTTP（CLI 面不经网关、无角色门）。

载荷形态（R4——摊平与格式适配归本层，不含策略与算法）：
- ``monitor`` 的 ``json``：响应模型的 ``model_dump(mode="json")``——与 HTTP 面**解析后深度相等**
  （JSON 格式化器的 ``default=str`` 会把 datetime 输出成空格分隔形态、把嵌套 dataclass 降维成 repr 字符串）；
- ``monitor`` 的 ``table`` / ``pretty``：扁平摘要字典（键与 JSON 同源——表格格式化器对嵌套值只做 ``str()`` 展平，
  故在控制器内摊平）；检索延迟、缓存命中与异常计数是进程本地状态，独立进程的 CLI 面恒为空值，不进摘要；
- ``health``：``json`` 为快照的 ``components`` 段；``table`` / ``pretty`` 为逐组件的扁平字典列表
  （键序显式构造，不沿用值对象的字段序）。

导入纪律：CLI 工厂在每次启动时装配全部命令组——本模块的模块级 import 必须保持轻量（只含 typer 参数注解
与格式化器）；响应模型（连带 Web 框架）与应用层类型只在真正执行命令时或仅类型检查时导入，
否则 ``--help`` / ``--dry-run`` 与其他命令都要为它多付启动开销。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from src.interfaces.cli._params import OutputFormat
from src.interfaces.cli.formatters import get_formatter

if TYPE_CHECKING:
    from src.application.ports.health_dashboard import HealthDashboard
    from src.domain.value_objects.component_health import ComponentProbeResult

#: 消费端口的注册名（两条命令共用——dry-run 载荷的 port 字段来源）
PORT_NAME = "health_dashboard_use_case"

#: 六个数据段的段名与 JSON 载荷中的键（降级段清单的顺序来源）
_SECTION_NAMES: tuple[str, ...] = ("components", "agents", "latency", "tokens", "cache", "events")

_JSON_FORMAT = OutputFormat.JSON.value

#: 摘要里空列表的占位——可见单元格（取值域是组件名与「段名=码」，不可能等于它）
_EMPTY_LIST = "-"


def run_health(*, fmt: str, resolve: Callable[[str], Any]) -> int:
    """执行系统健康命令（六组件的实时健康）.

    Args:
        fmt: 输出格式（json 为组件段；table / pretty 为逐组件的扁平字典列表）
        resolve: 端口解析函数

    Returns:
        退出码（查询命令恒 0——系统状态经输出表达）
    """
    dashboard = _build_dashboard(resolve)
    payload: Any = _snapshot_payload(dashboard)["components"]
    if fmt != _JSON_FORMAT:
        payload = [_component_row(item) for item in dashboard.components.items]
    print(get_formatter(fmt)(payload))
    return 0


def run_monitor(*, fmt: str, resolve: Callable[[str], Any]) -> int:
    """执行系统监控命令（完整快照或摘要行）.

    Args:
        fmt: 输出格式（json 为完整快照；table / pretty 为摘要行）
        resolve: 端口解析函数

    Returns:
        退出码（查询命令恒 0——系统状态经输出表达）
    """
    snapshot = _snapshot_payload(_build_dashboard(resolve))
    payload: Any = snapshot if fmt == _JSON_FORMAT else _summary(snapshot)
    print(get_formatter(fmt)(payload))
    return 0


def _build_dashboard(resolve: Callable[[str], Any]) -> HealthDashboard:
    """经端口解析器取用例并构建快照（CLI 是独立进程——另起私有事件循环）."""
    use_case = resolve(PORT_NAME)
    dashboard: HealthDashboard = asyncio.run(use_case.execute())
    return dashboard


def _snapshot_payload(dashboard: HealthDashboard) -> dict[str, Any]:
    """快照的 JSON 形态（响应模型的 model_dump(mode="json")——与 HTTP 面解析后深度相等）."""
    from src.interfaces.api.health_dashboard import HealthDashboardResponse

    return HealthDashboardResponse.model_validate(dashboard, from_attributes=True).model_dump(mode="json")


def _component_row(item: ComponentProbeResult) -> dict[str, Any]:
    """组件条目 → 扁平字典（键序显式构造，不沿用值对象的字段序；状态取枚举值）."""
    return {
        "name": item.name,
        "status": item.status.value,
        "latency_ms": item.latency_ms,
        "critical": item.critical,
        "detail": item.detail,
    }


def _summary(snapshot: dict[str, Any]) -> dict[str, Any]:
    """快照的 JSON 形态 → 扁平摘要字典（键与 JSON 同源）.

    空列表以 ``-`` 占位（表格格式化器会剪掉空串值的分隔符——行上只剩键名，形似截断）；段或子源不可用时
    数值取 None，不冒充 0。``agents_failed`` 是「存在 failed Agent → degraded」规则的输入——摘要据此可判读。
    """
    outbox = snapshot["events"]["outbox"]
    tokens = snapshot["tokens"]
    agents_usable = snapshot["agents"]["available"]
    return {
        "status": snapshot["status"],
        "generated_at": snapshot["generated_at"],
        "build_degraded": snapshot["build_degraded"],
        "degraded_sections": ",".join(
            f"{name}={snapshot[name]['error_code']}" for name in _SECTION_NAMES if snapshot[name]["degraded"]
        )
        or _EMPTY_LIST,
        "unhealthy_components": ",".join(
            item["name"] for item in snapshot["components"]["items"] if item["status"] != "healthy"
        )
        or _EMPTY_LIST,
        "active_sessions": snapshot["agents"]["active_sessions"] if agents_usable else None,
        "agents_failed": snapshot["agents"]["failed_count"] if agents_usable else None,
        "today_total_tokens": tokens["today"]["total_tokens"] if tokens["available"] else None,
        "today_cost_cny": tokens["today"]["cost_cny"] if tokens["available"] else None,
        "outbox_pending": None if outbox is None else outbox["counts_by_status"].get("pending", 0),
        "outbox_oldest_pending_age_seconds": None if outbox is None else outbox["oldest_pending_age_seconds"],
        "dead_letters_pending": snapshot["events"]["dead_letters_pending"],
    }
