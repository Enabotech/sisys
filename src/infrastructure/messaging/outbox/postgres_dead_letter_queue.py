"""基础设施层 PostgreSQL 死信队列模块

基于 PostgreSQL 实现持久化死信队列，支持事件持久化存储、FIFO 出队、
状态管理（pending/processed）和人工干预

Session 通过 ContextVar 由 middleware 或 test fixture 提供，
无需构造器注入 session 参数。例外是运维读面 count_pending（Story 7-4）：
注入了 session_factory 时经它走独立短只读会话，不并入请求事务。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.events.base import DomainEvent
from src.domain.exceptions import StorageError
from src.domain.ports.dead_letter_queue import DeadLetterQueue

# Story 7-4：ORM 模型迁入共享模型包（dead_letter_queue 表首次入迁移链）——此处 re-export 保持既有 import 零改动
from src.infrastructure.storage.postgresql.models import DeadLetterQueueModel
from src.infrastructure.storage.postgresql.session_context import get_session, session_context

logger = logging.getLogger(__name__)


class DeadLetterQueueEntry:
    """死信队列条目数据类（由 dequeue 返回）

    Attributes:
        id: 主键（UUID）
        event_id: 事件唯一标识
        event_type: 事件类型名称
        payload: 事件负载
        error_message: 错误信息
        retry_count: 重试次数
        context: 额外上下文信息
        created_at: 创建时间
        status: 条目状态
        processed_at: 处理时间
        action_taken: 人工处理动作描述
    """

    def __init__(
        self,
        event_id: UUID,
        event_type: str,
        payload: dict,
        error_message: str | None = None,
        retry_count: int = 0,
        context: dict | None = None,
        created_at: datetime | None = None,
        status: str = "pending",
        processed_at: datetime | None = None,
        action_taken: str | None = None,
        id: UUID | None = None,
    ):
        from uuid import uuid4

        self.id = id or uuid4()
        self.event_id = event_id
        self.event_type = event_type
        self.payload = payload
        self.error_message = error_message
        self.retry_count = retry_count
        self.context = context
        self.created_at = created_at or datetime.now(UTC)
        self.status = status
        self.processed_at = processed_at
        self.action_taken = action_taken

    def to_domain_event(self) -> DomainEvent:
        """从负载重建领域事件

        Returns:
            重建的 DomainEvent 实例
        """
        return DomainEvent.from_dict(self.payload)

    def __repr__(self) -> str:
        return (
            f"DeadLetterQueueEntry(id={self.id}, event_id={self.event_id}, event_type={self.event_type}, status={self.status})"
        )


class PostgresDeadLetterQueue(DeadLetterQueue):
    """PostgreSQL 持久化死信队列

    实现 DeadLetterQueue Protocol，使用 PostgreSQL 存储死信事件，支持：
    - 入队（持久化）
    - 出队（FIFO，支持状态更新）
    - 状态查询
    - 人工干预

    Attributes:
        _session_factory: 独立会话工厂（可选）——仅运维读面 count_pending 使用；
            未注入时该方法回退请求 session（写侧与其余读方法恒取请求 session）
    """

    def __init__(self, session_factory: Any = None) -> None:
        """初始化可选的独立会话工厂.

        Args:
            session_factory: 独立会话工厂（async_sessionmaker 形态——session_context
                类型契约）；None 时 count_pending 回退请求 session
        """
        self._session_factory = session_factory

    @property
    def _session(self) -> AsyncSession:
        return get_session()

    async def enqueue(self, event: DomainEvent, error: str, retry_count: int = 0, context: dict | None = None) -> None:
        """入队失败事件至 PostgreSQL

        Args:
            event: 领域事件
            error: 错误信息
            retry_count: 重试次数
            context: 额外上下文信息
        """
        from uuid import uuid4

        model = DeadLetterQueueModel(
            id=uuid4(),
            event_id=event.event_id,
            event_type=event.event_type,
            payload=event.to_dict(),
            error_message=error,
            retry_count=retry_count,
            context=context,
            created_at=datetime.now(UTC),
            status="pending",
        )
        self._session.add(model)
        await self._session.flush()
        logger.warning(
            "Event %s enqueued to PostgresDLQ: %s (retry_count=%d)",
            event.event_id,
            error,
            retry_count,
        )

    async def dequeue(self) -> tuple[DomainEvent, str, int] | None:
        """出队最旧的 pending 事件（逐条毒隔离）

        队头畸形 payload（from_dict 失败）标记 error 终态（action_taken 记录
        毒因）并继续取下一条——单条毒消息不阻塞队列（D11-a 清偿，语义对齐
        发布侧 get_unpublished 的毒隔离；原形态 from_dict 裸调且先行改标，
        毒条目每轮重炸队头）。

        Returns:
            (event, error, retry_count) 元组，队列无合法条目时返回 None
        """
        while True:
            result = await self._session.execute(
                select(DeadLetterQueueModel)
                .where(DeadLetterQueueModel.status == "pending")
                .order_by(DeadLetterQueueModel.created_at.asc())
                .limit(1)
            )
            model = result.scalar_one_or_none()
            if model is None:
                return None

            # 先重建再改标——畸形 payload 不落 processed（标记 error 终态）
            try:
                event = DomainEvent.from_dict(model.payload)
            except Exception as exc:
                model.status = "error"
                model.action_taken = f"deserialization failed: {exc}"[:200]
                await self._session.flush()
                logger.error(
                    "DLQ 条目反序列化失败（毒消息隔离，标记 error 终态）: id=%s error=%s",
                    model.id,
                    exc,
                )
                continue

            # 标记为已处理
            model.status = "processed"
            model.processed_at = datetime.now(UTC)
            return (event, model.error_message or "", model.retry_count)

    async def get_all(self, limit: int = 100) -> list[DeadLetterQueueEntry]:
        """获取所有 DLQ 条目（最近优先）

        Args:
            limit: 最大返回数量

        Returns:
            DLQ 条目列表
        """
        result = await self._session.execute(
            select(DeadLetterQueueModel).order_by(DeadLetterQueueModel.created_at.desc()).limit(limit)
        )
        models = result.scalars().all()
        return [self._model_to_entry(m) for m in models]

    async def get_by_status(self, status: str, limit: int = 100) -> list[DeadLetterQueueEntry]:
        """按状态筛选 DLQ 条目

        Args:
            status: 状态筛选（pending/processed）
            limit: 最大返回数量

        Returns:
            符合条件的 DLQ 条目列表
        """
        result = await self._session.execute(
            select(DeadLetterQueueModel)
            .where(DeadLetterQueueModel.status == status)
            .order_by(DeadLetterQueueModel.created_at.desc())
            .limit(limit)
        )
        models = result.scalars().all()
        return [self._model_to_entry(m) for m in models]

    async def mark_action_taken(self, entry_id: UUID, action: str) -> None:
        """标记人工处理动作

        Args:
            entry_id: 条目 ID
            action: 采取的动作
        """
        result = await self._session.execute(select(DeadLetterQueueModel).where(DeadLetterQueueModel.id == entry_id))
        model = result.scalar_one_or_none()
        if model:
            model.action_taken = action
            model.status = "processed"

    async def count_pending(self) -> int:
        """统计 pending 条目数量（运维读面——工厂优先独立短只读会话，无工厂回退请求 session）

        Returns:
            pending 状态条目数量

        Raises:
            StorageError: 数据库访问失败
        """
        statement = select(func.count()).select_from(DeadLetterQueueModel).where(DeadLetterQueueModel.status == "pending")
        try:
            if self._session_factory is None:
                result = await self._session.execute(statement)
            else:
                async with session_context(self._session_factory):
                    result = await get_session().execute(statement)
            return result.scalar() or 0
        except (SQLAlchemyError, OSError) as exc:
            logger.error("死信待处理数读取失败: error=%s", exc)
            raise StorageError(f"Failed to count pending dead letters: {exc}", cause=exc) from exc

    def _model_to_entry(self, model: DeadLetterQueueModel) -> DeadLetterQueueEntry:
        """将 SQLAlchemy 模型转换为 DeadLetterQueueEntry 数据类

        Args:
            model: SQLAlchemy 模型实例

        Returns:
            转换后的 DeadLetterQueueEntry 实例
        """
        return DeadLetterQueueEntry(
            id=model.id,
            event_id=model.event_id,
            event_type=model.event_type,
            payload=model.payload,
            error_message=model.error_message,
            retry_count=model.retry_count,
            context=model.context,
            created_at=model.created_at,
            status=model.status,
            processed_at=model.processed_at,
            action_taken=model.action_taken,
        )
