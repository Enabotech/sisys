"""dead_letter_queue 死信队列表首次入迁移链（Story 7-4——events 段死信读面的表基础）。

只增 migration（已合入 migration 禁改红线）；与 DeadLetterQueueModel ORM 镜像——
event_id 索引与具名 CHECK 以 ORM 模型声明为准（验收环境的建表兜底是 create_all）。

存量死信表从未入迁移链（ORM 模型此前挂在模块内独立的 Base 上）——全新部署没有
这张表，本迁移按既有模型的列结构原样建表，不改死信的写侧（消费基建归专项）。

Revision ID: 020
Revises: 019
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# revision identifiers, used by Alembic.
revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None

#: 具名 CHECK 约束（与 DeadLetterQueueModel.__table_args__ 逐条镜像）
_CHECK_STATUS_VALUES = ("ck_dead_letter_queue_status_values", "status IN ('pending', 'processed', 'error')")


def upgrade() -> None:
    """建 dead_letter_queue 表（id 主键 + event_id 索引 + 状态值域 CHECK）.

    一条发布失败的事件一行：待处理（pending）条数是最老消息年龄之外的另一个积压信号。
    """
    op.create_table(
        "dead_letter_queue",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("event_id", UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("context", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action_taken", sa.String(length=200), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(_CHECK_STATUS_VALUES[1], name=_CHECK_STATUS_VALUES[0]),
    )
    op.create_index("ix_dead_letter_queue_event_id", "dead_letter_queue", ["event_id"])


def downgrade() -> None:
    """回滚：先删索引再删表（对称回滚）。"""
    op.drop_index("ix_dead_letter_queue_event_id", table_name="dead_letter_queue")
    op.drop_table("dead_letter_queue")
