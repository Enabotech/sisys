"""基础设施层 Token 用量账本仓储模块

实现领域层 TokenUsageLedgerPort：逐次调用明细的纯 INSERT 追加与单条 SQL 小时聚合。
会话策略——始终经注入的 session_factory 走独立短事务（session_context），不并入请求事务：
用量在 LLM 调用返回时已实际发生，不得随请求成败回滚（与 brand_template 仓储双模式先例的刻意差异）。

Run with:
    poetry run pytest tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py -v
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.domain.exceptions import StorageError
from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort, TokenUsageQuery
from src.domain.value_objects.token_usage import (
    TokenUsageBucket,
    TokenUsageRecord,
    TokenUsageSummary,
    TokenUsageTotals,
)
from src.infrastructure.storage.postgresql.models.token_usage import TokenUsageLogModel
from src.infrastructure.storage.postgresql.session_context import get_session, session_context

logger = logging.getLogger(__name__)

#: 成本列的小数位（Numeric(18, 6)）
_COST_SCALE = 6


def _to_model(record: TokenUsageRecord) -> TokenUsageLogModel:
    """明细值对象 → ORM 行（成本按列精度取整后以 Decimal 绑定）。"""
    consumption = record.consumption
    return TokenUsageLogModel(
        usage_id=uuid.uuid4(),
        occurred_at=record.occurred_at,
        model=record.model,
        route_type=record.route_type,
        call_kind=record.call_kind,
        prompt_tokens=consumption.prompt_tokens,
        completion_tokens=consumption.completion_tokens,
        total_tokens=consumption.total_tokens,
        latency_ms=record.latency_ms,
        cost_cny=Decimal(str(round(record.cost_cny, _COST_SCALE))),
    )


class PostgreSQLTokenUsageLedger(TokenUsageLedgerPort):
    """PostgreSQL Token 用量账本（TokenUsageLedgerPort 的 L2 实现）.

    ``record`` 与 ``query`` 都走注入的 ``session_factory`` 的短事务——``session_factory``
    是必填构造参数（组合根恒注入），无「无工厂」回退分支。

    Attributes:
        _session_factory: 独立会话工厂（async_sessionmaker 形态）
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        """初始化账本仓储.

        Args:
            session_factory: 独立会话工厂（不并入请求事务）
        """
        self._session_factory = session_factory

    async def record(self, record: TokenUsageRecord) -> None:
        """追加一行逐次调用明细（纯 INSERT，独立短事务提交）.

        Args:
            record: 逐次调用明细

        Raises:
            StorageError: PG 读写失败（SQLAlchemyError 与裸穿的 OSError 一并包装——
                asyncpg 建连阶段被拒会裸穿为 ConnectionRefusedError）
        """
        model = _to_model(record)
        try:
            async with session_context(self._session_factory):
                session = get_session()
                session.add(model)
                await session.flush()
        except (SQLAlchemyError, OSError) as exc:
            logger.error("Token 用量入账失败: model=%s error=%s", record.model, exc)
            raise StorageError(f"Failed to record token usage: {exc}", cause=exc) from exc

    async def query(self, query: TokenUsageQuery) -> TokenUsageSummary:
        """对 [start, end) 内的明细做单条 SQL 小时聚合.

        Args:
            query: 查询窗口与过滤项

        Returns:
            小时桶序列（按 hour_start 升序——端口契约；同小时内实现按 model / route_type 稳定排序，
            属实现细节、不构成契约，消费方不得依赖）与全查询窗口合计（由仓储对桶逐列求和得出）

        Raises:
            StorageError: PG 查询失败
        """
        try:
            async with session_context(self._session_factory):
                return await self._aggregate(query)
        except (SQLAlchemyError, OSError) as exc:
            logger.error("Token 用量聚合查询失败: error=%s", exc)
            raise StorageError(f"Failed to query token usage: {exc}", cause=exc) from exc

    async def _aggregate(self, query: TokenUsageQuery) -> TokenUsageSummary:
        """聚合主体（session_context 作用域内执行；半开区间 [start, end)）."""
        hour = func.date_trunc("hour", TokenUsageLogModel.occurred_at.op("AT TIME ZONE")("UTC"))
        statement = (
            select(
                hour.label("hour_start"),
                TokenUsageLogModel.model.label("model"),
                TokenUsageLogModel.route_type.label("route_type"),
                func.count().label("calls"),
                func.sum(TokenUsageLogModel.prompt_tokens).label("prompt_tokens"),
                func.sum(TokenUsageLogModel.completion_tokens).label("completion_tokens"),
                func.sum(TokenUsageLogModel.total_tokens).label("total_tokens"),
                func.sum(TokenUsageLogModel.cost_cny).label("cost_cny"),
            )
            .where(
                TokenUsageLogModel.occurred_at >= query.start,
                TokenUsageLogModel.occurred_at < query.end,
            )
            .group_by(hour, TokenUsageLogModel.model, TokenUsageLogModel.route_type)
            .order_by(hour, TokenUsageLogModel.model, TokenUsageLogModel.route_type)
        )
        if query.model is not None:
            statement = statement.where(TokenUsageLogModel.model == query.model)
        if query.route_type is not None:
            statement = statement.where(TokenUsageLogModel.route_type == query.route_type)

        session = get_session()
        result = await session.execute(statement)
        buckets = tuple(self._to_bucket(row) for row in result.all())
        return TokenUsageSummary(buckets=buckets, totals=_totals_of(buckets))

    @staticmethod
    def _to_bucket(row: Any) -> TokenUsageBucket:
        """聚合行 → 小时桶（``date_trunc`` 读回的是 naive 的 UTC 时刻——补 UTC 时区）。"""
        raw_hour: datetime = row.hour_start
        hour_start = raw_hour if raw_hour.tzinfo is not None else raw_hour.replace(tzinfo=UTC)
        return TokenUsageBucket(
            hour_start=hour_start,
            model=str(row.model),
            route_type=str(row.route_type),
            calls=int(row.calls),
            prompt_tokens=int(row.prompt_tokens or 0),
            completion_tokens=int(row.completion_tokens or 0),
            total_tokens=int(row.total_tokens or 0),
            cost_cny=float(Decimal(str(row.cost_cny or 0))),
        )


def _totals_of(buckets: tuple[TokenUsageBucket, ...]) -> TokenUsageTotals:
    """对桶逐列求和得出合计（成本以 Decimal 求和、最后一步转 float 一次）."""
    total_cost = Decimal("0")
    for bucket in buckets:
        total_cost += Decimal(str(bucket.cost_cny))
    return TokenUsageTotals(
        calls=sum(bucket.calls for bucket in buckets),
        prompt_tokens=sum(bucket.prompt_tokens for bucket in buckets),
        completion_tokens=sum(bucket.completion_tokens for bucket in buckets),
        total_tokens=sum(bucket.total_tokens for bucket in buckets),
        cost_cny=float(total_cost),
    )
