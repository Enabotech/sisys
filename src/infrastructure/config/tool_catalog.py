"""基础设施层战略工具目录装配工厂模块

tool_repository 端口注册工厂（组合根装配用——组合根零私有函数纪律，工厂归宿
infrastructure/config/）。
"""

from __future__ import annotations

from typing import Any

from src.domain.ports.tool_repository import ToolRepositoryPort


def build_tool_repository(resolver: Any) -> ToolRepositoryPort:
    """创建进程级工具仓储并在构造期播种战略工具目录.

    仓储是进程级内存态，全部入口（REST 应用工厂、统一 CLI、旧 agent CLI）共用同一装配
    不变量——解析即满额装载，不依赖各入口记得调用 register_all（入口遗漏即工具步静默
    降级而退出码为 0）。

    Args:
        resolver: 端口解析器（本工厂不依赖其它端口）

    Returns:
        满额装载后的工具仓储
    """
    from src.application.services.tool_registry_service import ToolRegistryService
    from src.infrastructure.storage.inmemory.tool_repository import InMemoryToolRepository

    repository = InMemoryToolRepository()
    ToolRegistryService(repository=repository).register_all()
    return repository
