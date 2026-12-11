"""死信队列表 ORM 模型（Story 7-4——dead_letter_queue 表首次入迁移链）。

自 ``messaging/outbox/postgres_dead_letter_queue.py`` 的模块内独立 ``Base`` 迁入
共享模型包（原模块 re-export——既有 import 零改动），使它进入 alembic 元数据
与验收建表兜底（create_all）；列结构与 alembic 020 migration 镜像。``event_id``
索引与具名 CHECK 以本模型声明为准。本表是系统级队列表，不带 tenant_id。
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.storage.postgresql.models.outbox import Base

__all__ = ["DeadLetterQueueModel"]


class DeadLetterQueueModel(Base):
    """死信队列表的 SQLAlchemy 模型

    Attributes:
        id: 主键（UUID）
        event_id: 事件唯一标识
        event_type: 事件类型名称
        payload: 事件负载（JSONB）
        error_message: 错误信息
        retry_count: 重试次数
        context: 额外上下文信息（JSONB）
        created_at: 创建时间
        status: 条目状态（pending/processed/error——error 为毒 payload 终态，D11-a）
        processed_at: 处理时间
        action_taken: 人工处理动作描述
    """

    __tablename__ = "dead_letter_queue"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'processed', 'error')", name="ck_dead_letter_queue_status_values"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    event_id: Mapped[UUID] = mapped_column(nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    context: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    action_taken: Mapped[str | None] = mapped_column(String(200), nullable=True)
