"""memory_metadata / memory_change_history / memory_group_members 记忆三表（Story 7-6 — AC-7）。

DDL 单一真源为 ``src/infrastructure/storage/postgresql/models/memory.py``：三张记忆表此前仅由 ``create_all``
兜底建出、无迁移脚本（ORM ↔ 迁移对账缺口），本迁移补齐含全部 5 个索引、``name`` 唯一约束、``memory_id`` 外键
``ON DELETE CASCADE`` 与 ``(group_id, user_id)`` 复合主键的完整镜像。``event_outbox`` 的 ``status`` / ``created_at``
两索引已由 ``001`` 建出（本 Story 仅补 ORM 声明），不在此重复创建。已合入迁移禁改——只增本脚本。

Revision ID: 022
Revises: 021
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# revision identifiers, used by Alembic.
revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """建记忆三表（列 / 可空性 / 5 索引 / 唯一约束 / 外键 / 复合主键）."""
    op.create_table(
        "memory_metadata",
        sa.Column("memory_id", UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("type", sa.String(length=50), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("mtime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("owner", sa.String(length=255), nullable=True),
        sa.Column("group_id", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("memory_id"),
        sa.UniqueConstraint("name", name="uq_memory_metadata_name"),
    )
    op.create_index("ix_memory_metadata_user_id", "memory_metadata", ["user_id"])
    op.create_index("ix_memory_metadata_type", "memory_metadata", ["type"])
    op.create_index("ix_memory_metadata_deleted_at", "memory_metadata", ["deleted_at"])

    op.create_table(
        "memory_change_history",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("memory_id", UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_by", sa.String(length=255), nullable=True),
        sa.Column("change_type", sa.String(length=50), nullable=False),
        sa.Column("changed_fields", JSONB(), nullable=True),
        sa.Column("diff_summary", sa.Text(), nullable=True),
        sa.Column("archived_ref", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(
            ["memory_id"],
            ["memory_metadata.memory_id"],
            ondelete="CASCADE",
            name="fk_memory_change_history_memory_id",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_memory_change_history_memory_id", "memory_change_history", ["memory_id"])

    op.create_table(
        "memory_group_members",
        sa.Column("group_id", sa.String(length=255), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False),
        sa.PrimaryKeyConstraint("group_id", "user_id"),
    )
    op.create_index("ix_memory_group_members_group_user", "memory_group_members", ["group_id", "user_id"], unique=True)


def downgrade() -> None:
    """回滚：精确逆序删索引与表（按建表逆序：群组成员 → 变更历史 → 元数据）."""
    op.drop_index("ix_memory_group_members_group_user", table_name="memory_group_members")
    op.drop_table("memory_group_members")
    op.drop_index("ix_memory_change_history_memory_id", table_name="memory_change_history")
    op.drop_table("memory_change_history")
    op.drop_index("ix_memory_metadata_deleted_at", table_name="memory_metadata")
    op.drop_index("ix_memory_metadata_type", table_name="memory_metadata")
    op.drop_index("ix_memory_metadata_user_id", table_name="memory_metadata")
    op.drop_table("memory_metadata")
