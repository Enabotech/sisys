"""领域层用户无障碍偏好仓储基础端口（R1）。

屏蔽底层持久化存储技术细节，为应用层提供按用户隔离的读取、原子写入与删除契约。

Author: SISYS Team
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable
from uuid import UUID

from src.domain.entities.accessibility_preference import AccessibilityPreference


@runtime_checkable
class AccessibilityPreferenceRepositoryPort(Protocol):
    """用户无障碍偏好仓储基础端口（R1 抽象）。"""

    async def get_by_user_id(self, user_id: UUID) -> AccessibilityPreference | None:
        """按用户标识查询已持久化的无障碍偏好。

        Args:
            user_id: 用户唯一标识。

        Returns:
            已落库的偏好实体；若该用户尚未保存配置则返回 ``None``。

        Raises:
            StorageError: 底层存储访问故障时抛出（``EXCEPTION_103``）。
        """
        ...

    async def upsert(self, preference: AccessibilityPreference) -> AccessibilityPreference:
        """原子幂等写入或更新用户无障碍偏好，更新时保留原 ``created_at``。

        Args:
            preference: 待持久化的偏好实体。

        Returns:
            持久化后从数据库读回的最新偏好实体。

        Raises:
            StorageError: 底层存储访问故障时抛出（``EXCEPTION_103``）。
        """
        ...

    async def delete_by_user_id(self, user_id: UUID) -> bool:
        """按用户标识删除已持久化的无障碍偏好记录。

        Args:
            user_id: 用户唯一标识。

        Returns:
            ``True`` 表示命中并删除记录；``False`` 表示记录原本不存在。

        Raises:
            StorageError: 底层存储访问故障时抛出（``EXCEPTION_103``）。
        """
        ...


__all__ = ["AccessibilityPreferenceRepositoryPort"]
