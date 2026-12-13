"""基础设施层无障碍适配包。

提供基于 BeautifulSoup4 的 WCAG 2.1 AA 静态 HTML 无障碍审计适配器。

Author: SISYS Team
"""

from __future__ import annotations

from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor

__all__ = ["BeautifulSoupHtmlAccessibilityAuditor"]
