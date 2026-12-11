"""领域层 Token 用量账本基础端口模块

逐次 LLM 调用的用量与成本明细账本（L2 持久化）的抽象：一次调用一行，窗口统计经 SQL 聚合派生。
实现类位于 infrastructure 层（PostgreSQLTokenUsageLedger），也可替换为其他同类技术的实现。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.token_usage import TokenUsageRecord, TokenUsageSummary

__all__ = ["TokenUsageLedgerPort", "TokenUsageQuery"]


@dataclass(frozen=True)
class TokenUsageQuery:
    """账本聚合的查询窗口（Query Object——多字段组合命中决策规则）.

    Attributes:
        start: 窗口下界（含，带时区）
        end: 窗口上界（不含，带时区）——半开区间 [start, end)
        model: 按生效模型名精确过滤（None 即不过滤）
        route_type: 按路由类型过滤（None 即不过滤）

    Raises:
        EntityValidationError: 任一端点非带时区的 datetime、start > end（EXCEPTION_242）；
            start == end 是合法空窗。
    """

    start: datetime
    end: datetime
    model: str | None = None
    route_type: str | None = None

    def __post_init__(self) -> None:
        """查询窗口守卫（242——时区与区间拒绝）。"""
        for field_name in ("start", "end"):
            value = getattr(self, field_name)
            if not isinstance(value, datetime) or value.tzinfo is None:
                raise EntityValidationError(
                    message=f"{field_name} 必须为带时区的 datetime 实例（naive 时间在跨时区部署下窗口语义歧义）",
                    context={"field_name": str(value)},
                )
        if self.start > self.end:
            raise EntityValidationError(
                message="start 不能晚于 end（反转窗口以空结果静默呈现会与「该窗确无用量」不可区分）",
                context={"start": str(self.start), "end": str(self.end)},
            )


@runtime_checkable
class TokenUsageLedgerPort(Protocol):
    """Token 用量账本抽象端口."""

    async def record(self, record: TokenUsageRecord) -> None:
        """追加一行逐次调用明细（纯 INSERT）.

        Args:
            record: 逐次调用明细

        Raises:
            StorageError: 持久化失败（EXCEPTION_103）
        """
        ...

    async def query(self, query: TokenUsageQuery) -> TokenUsageSummary:
        """对 [start, end) 内的明细做 SQL 聚合.

        Args:
            query: 查询窗口与过滤项

        Returns:
            小时桶序列（按 hour_start 升序）与全查询窗口合计；无数据时零桶、合计全 0

        Raises:
            StorageError: 查询失败（EXCEPTION_103）
        """
        ...
