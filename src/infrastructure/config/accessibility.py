"""基础设施层无障碍端口装配工厂（Story 7-5）。

遵循组合根零私有工厂函数纪律，所有 ``build_*(resolver)`` 装配工厂统一落位本模块。
仓储工厂采用惰性 ``session_factory_provider``，确保离线 CLI 命令构造期间零数据库引擎初始化；
重依赖适配器（``bs4``/SQLAlchemy）在 ``build_*`` 函数体内按需导入，避免 ``bootstrap()`` 期拖累启动。

Author: SISYS Team
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.application.services.accessibility_service import AccessibilityService
    from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor
    from src.infrastructure.storage.postgresql.repository.accessibility_preference_repository import (
        PostgreSQLAccessibilityPreferenceRepository,
    )


def build_accessibility_preference_repository(
    resolver: Any,
) -> PostgreSQLAccessibilityPreferenceRepository:
    """构造 PostgreSQL 用户无障碍偏好仓储（惰性提供 session_factory，构造期零解析）。

    Args:
        resolver: 端口解析器实例（由 ``Resolver._instantiate`` 以关键字 ``resolver`` 注入）。

    Returns:
        实现 ``AccessibilityPreferenceRepositoryPort`` 的 PostgreSQL 仓储实例。
    """
    from src.infrastructure.storage.postgresql.repository.accessibility_preference_repository import (
        PostgreSQLAccessibilityPreferenceRepository,
    )

    return PostgreSQLAccessibilityPreferenceRepository(
        session_factory_provider=lambda: resolver.resolve("session_factory"),
    )


def build_html_accessibility_auditor(
    resolver: Any,
) -> BeautifulSoupHtmlAccessibilityAuditor:
    """构造基于 BeautifulSoup4 的 WCAG 2.1 AA 静态 HTML 无障碍审计器。

    Args:
        resolver: 端口解析器实例（保持统一工厂签名，本适配器零外部存储依赖）。

    Returns:
        实现 ``HtmlAccessibilityAuditorPort`` 的静态审计器实例。
    """
    from src.domain.services.wcag_compliance_service import WcagComplianceService
    from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor

    _ = resolver
    return BeautifulSoupHtmlAccessibilityAuditor(wcag_service=WcagComplianceService())


def build_accessibility_service(resolver: Any) -> AccessibilityService:
    """构造无障碍设计应用服务（组合注入两个 R1 端口与领域 WCAG 服务）。

    Args:
        resolver: 端口解析器实例。

    Returns:
        实现 ``AccessibilityServicePort`` 的应用服务实例。
    """
    from src.application.services.accessibility_service import AccessibilityService
    from src.domain.services.wcag_compliance_service import WcagComplianceService

    return AccessibilityService(
        preference_repository=resolver.resolve("accessibility_preference_repository"),
        html_auditor=resolver.resolve("html_accessibility_auditor"),
        wcag_service=WcagComplianceService(),
    )


__all__ = [
    "build_accessibility_preference_repository",
    "build_accessibility_service",
    "build_html_accessibility_auditor",
]
