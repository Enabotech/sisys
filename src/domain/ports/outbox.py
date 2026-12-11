"""领域层事务发件箱仓储端口模块

使用 DomainEvent 实例，不感知 OutboxEntity
基础设施层负责 DomainEvent 与 OutboxEntity 转换
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable
from uuid import UUID

from src.domain.events.base import DomainEvent


@runtime_checkable
class OutboxRepository(Protocol):
    """事务发件箱仓储接口（领域层）

    所有方法使用 DomainEvent，基础设施层实现时在内部转换为 OutboxEntity
    保证领域层零 OutboxEntity 污染（方案 A 彻底隔离）
    所有异步操作的 Protocol 签名为 async（设计规则3：async一致性）
    """

    async def save(self, event: DomainEvent) -> None:
        """保存事件至发件箱（与业务操作同事务）

        Args:
            event: 领域事件实例
        """

    async def get_unpublished(self, limit: int) -> list[DomainEvent]:
        """获取未发布的事件列表

        Args:
            limit: 最大返回数量

        Returns:
            未发布的领域事件列表（FIFO 排序）
        """

    async def mark_published(self, event_id: UUID) -> None:
        """标记事件已发布

        Args:
            event_id: 事件唯一标识
        """

    async def mark_pending(self, event_id: UUID) -> None:
        """将失败事件恢复为待发布状态，供重试流程使用。

        Args:
            event_id: 事件唯一标识
        """

    async def mark_failed(self, event_id: UUID, error: str) -> None:
        """标记事件发布失败

        Args:
            event_id: 事件唯一标识
            error: 错误信息
        """

    async def cleanup_old_published_records(self, older_than_days: int = 30) -> int:
        """清理超过保留期的已发布记录

        Args:
            older_than_days: 保留天数（默认 30 天）

        Returns:
            清理的记录数量
        """

    async def count_by_status(self) -> dict[str, int]:
        """按状态分组统计发件箱记录数（运维读面——事件积压的队列深度）

        Returns:
            状态到记录数的映射（如 {"pending": 3, "published": 5}）；无记录时为空字典
        """

    async def oldest_pending_at(self) -> datetime | None:
        """取最老一条待发布（pending）记录的创建时间（运维读面——最老消息年龄的原始值）

        只返回时间戳、不计算年龄：年龄由调用方以各自的时钟派生，避免读面持有隐藏时钟。

        Returns:
            最老待发布记录的创建时间（UTC）；无待发布记录时为 None
        """
