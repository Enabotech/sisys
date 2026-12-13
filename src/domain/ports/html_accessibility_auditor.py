"""领域层 HTML 无障碍合规审计基础端口（R1）。

采用异步签名隔离底层静态解析器与未来浏览器级审计引擎（如 Playwright / axe-core），
支持在不改动领域层与应用层的前提下替换实现适配器。

Author: SISYS Team
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.domain.value_objects.accessibility import HtmlAuditReport, WcagLevel


@runtime_checkable
class HtmlAccessibilityAuditorPort(Protocol):
    """HTML / 文档片段 WCAG 2.1 静态无障碍审计基础端口（R1 抽象）。"""

    async def audit(self, html: str, *, level: WcagLevel = WcagLevel.AA) -> HtmlAuditReport:
        """对给定 HTML 片段或完整文档执行 WCAG 2.1 无障碍合规审计。

        Args:
            html: 非空 HTML 文本内容。
            level: 目标 WCAG 合规等级，默认 ``WcagLevel.AA``。

        Returns:
            遵循 W3C ACT / EARL 三态计分口径的 ``HtmlAuditReport``。
        """
        ...


__all__ = ["HtmlAccessibilityAuditorPort"]
