"""Token 用量明细账本 ORM 模型（Story 7-4——token_usage_log 表）。

Mapped/mapped_column/SA_UUID/Base 继承 outbox.py（brand_template 同款形态）；
列结构与 alembic 019 migration 镜像。索引与具名 CHECK 以本模型声明为准
（验收环境的建表兜底是 create_all，只认模型声明）。本表是系统级账本，不带 tenant_id。
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, Numeric, String
from sqlalchemy.dialects.postgresql import UUID as SA_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.storage.postgresql.models.outbox import Base

__all__ = ["TokenUsageLogModel"]


class TokenUsageLogModel(Base):
    """Token 用量明细账本行（L2——一次 LLM 调用一行，成本数据的真相源）.

    纯 INSERT 追加、不更新：cost_cny 按调用时单价计算，写入后不随价目变更改写。
    ``occurred_at`` 索引是窗口聚合的访问路径；具名 CHECK 守非负、合计守恒与取值域。
    """

    __tablename__ = "token_usage_log"
    __table_args__ = (
        Index("ix_token_usage_log_occurred_at", "occurred_at"),
        CheckConstraint("prompt_tokens >= 0", name="ck_token_usage_log_prompt_tokens_nonneg"),
        CheckConstraint("completion_tokens >= 0", name="ck_token_usage_log_completion_tokens_nonneg"),
        CheckConstraint("total_tokens >= 0", name="ck_token_usage_log_total_tokens_nonneg"),
        CheckConstraint(
            "total_tokens = prompt_tokens + completion_tokens",
            name="ck_token_usage_log_total_tokens_sum",
        ),
        CheckConstraint("latency_ms >= 0", name="ck_token_usage_log_latency_ms_nonneg"),
        CheckConstraint("cost_cny >= 0", name="ck_token_usage_log_cost_cny_nonneg"),
        CheckConstraint("length(model) > 0", name="ck_token_usage_log_model_nonempty"),
        CheckConstraint("route_type IN ('local', 'cloud')", name="ck_token_usage_log_route_type_values"),
        CheckConstraint(
            "call_kind IN ('generate', 'structured_generate')",
            name="ck_token_usage_log_call_kind_values",
        ),
    )

    usage_id: Mapped[uuid.UUID] = mapped_column(SA_UUID, primary_key=True, default=uuid.uuid4)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    route_type: Mapped[str] = mapped_column(String(16), nullable=False)
    call_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    latency_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_cny: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
