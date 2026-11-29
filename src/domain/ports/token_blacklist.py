"""领域层 Token 黑名单仓储端口模块

领域层接口，定义 Token 黑名单数据访问的契约
遵循六边形架构：领域层零依赖，仅使用标准库
"""

from __future__ import annotations

from datetime import timedelta
from typing import Protocol, runtime_checkable


@runtime_checkable
class TokenBlacklistPort(Protocol):
    """Token 黑名单仓储端口（领域层定义，仅使用标准库）

    负责存储已撤销的 JWT token
    """

    async def add(self, token: str, ttl: timedelta | None = None) -> None:
        """将 token 加入黑名单

        Args:
            token: JWT token 字符串
            ttl: 条目存活时间（缺省由实现决定——须覆盖令牌剩余有效期，否则被吊销的令牌会重新可用）
        """

    async def is_blacklisted(self, token: str) -> bool:
        """检查 token 是否在黑名单中

        Args:
            token: JWT token 字符串

        Returns:
            True 如果 token 已被撤销
        """
