"""CLI 屏幕阅读器友好线性纯文本格式化器（Story 7-5）。

模块顶层零外部与领域依赖，调用 ``render()`` 时按需延迟导入 ``AccessibilityAdapter``，
确保统一 CLI 启动路径轻量化。

Author: SISYS Team
"""

from __future__ import annotations

from typing import Any


def render(payload: Any) -> str:
    """将任意 CLI 命令载荷渲染为面向屏幕阅读器的无 ANSI 线性纯文本。

    Args:
        payload: 命令输出载荷（字典、列表、字符串等）。

    Returns:
        无竖线框、无 ANSI 转义序列、带语义序号前缀的纯文本字符串。
    """
    from src.interfaces.adapters.accessibility_adapter import AccessibilityAdapter

    return AccessibilityAdapter().format_cli_accessible(payload, screen_reader=True, no_color=True)


__all__ = ["render"]
