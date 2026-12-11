"""token_usage_log 逐次调用明细账本表（Story 7-4——FR-CP-03 真实 Token 与成本读面）。

只增 migration（已合入 migration 禁改红线）；与 TokenUsageLogModel ORM 镜像——
索引与具名 CHECK 以 ORM 模型声明为准（验收环境的建表兜底是 create_all）。

Revision ID: 019
Revises: 018
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# revision identifiers, used by Alembic.
revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None

#: 具名 CHECK 约束（与 TokenUsageLogModel.__table_args__ 逐条镜像）
_CHECK_CONSTRAINTS: tuple[tuple[str, str], ...] = (
    ("ck_token_usage_log_prompt_tokens_nonneg", "prompt_tokens >= 0"),
    ("ck_token_usage_log_completion_tokens_nonneg", "completion_tokens >= 0"),
    ("ck_token_usage_log_total_tokens_nonneg", "total_tokens >= 0"),
    ("ck_token_usage_log_total_tokens_sum", "total_tokens = prompt_tokens + completion_tokens"),
    ("ck_token_usage_log_latency_ms_nonneg", "latency_ms >= 0"),
    ("ck_token_usage_log_cost_cny_nonneg", "cost_cny >= 0"),
    ("ck_token_usage_log_model_nonempty", "length(model) > 0"),
    ("ck_token_usage_log_route_type_values", "route_type IN ('local', 'cloud')"),
    ("ck_token_usage_log_call_kind_values", "call_kind IN ('generate', 'structured_generate')"),
)


def upgrade() -> None:
    """建 token_usage_log 表（usage_id 主键 + occurred_at 索引 + 九条具名 CHECK）.

    一次 LLM 调用一行：明细是成本数据的真相源，任何维度的统计都能从明细重算；
    occurred_at 索引是仪表盘窗口聚合的访问路径。
    """
    op.create_table(
        "token_usage_log",
        sa.Column("usage_id", UUID(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("route_type", sa.String(length=16), nullable=False),
        sa.Column("call_kind", sa.String(length=32), nullable=False),
        sa.Column("prompt_tokens", sa.BigInteger(), nullable=False),
        sa.Column("completion_tokens", sa.BigInteger(), nullable=False),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False),
        sa.Column("latency_ms", sa.BigInteger(), nullable=False),
        sa.Column("cost_cny", sa.Numeric(18, 6), nullable=False),
        sa.PrimaryKeyConstraint("usage_id"),
        *(sa.CheckConstraint(sql, name=name) for name, sql in _CHECK_CONSTRAINTS),
    )
    op.create_index("ix_token_usage_log_occurred_at", "token_usage_log", ["occurred_at"])


def downgrade() -> None:
    """回滚：先删索引再删表（对称回滚）。"""
    op.drop_index("ix_token_usage_log_occurred_at", table_name="token_usage_log")
    op.drop_table("token_usage_log")
