"""CLI 测试共享辅助——ANSI 转义剥离（help 文本断言环境确定性）.

typer 的 rich help 渲染在 FORCE_COLOR 等环境变量存在时向非 TTY 输出注入
ANSI 颜色序列（`\x1b[1;36m-\x1b[0m\x1b[1;36m-task`——连字符与选项名间夹
转义码，CI 容器实测形态），字符串断言 `--task` 匹配失败。剥离后断言在
本地纯文本/CI 上色两环境确定性一致（业界 CLI 测试标准做法——strip_ansi
helper，不依赖 NO_COLOR/FORCE_COLOR 优先级差异）。
"""

from __future__ import annotations

import re

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """剥离 ANSI 转义序列（颜色/光标控制——rich help 上色输出归一为纯文本）."""
    return _ANSI_ESCAPE_RE.sub("", text)
