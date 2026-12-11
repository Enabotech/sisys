"""Token 用量账本仓储单元测试（Story 7-4）.

以 mock session 验证 PostgreSQLTokenUsageLedger 的语句形态与会话策略（真实 PG 行为由集成测试承载）：
- ``record``：纯 ``INSERT``（列集与参数绑定、成本按 6 位小数绑定）；读写都经注入的 ``session_factory``
  走独立短会话——预置请求 session 后断言其零调用
- ``query``：单条聚合查询——``date_trunc('hour', occurred_at AT TIME ZONE 'UTC')`` × 模型 × 路由类型分组、
  ``COUNT``/``SUM``、半开区间谓词、可选过滤；``hour_start`` 读回补 UTC 时区；合计由仓储对桶逐列求和
- PG 故障包装 ``StorageError``（103）且带 ``cause``——``OperationalError`` 与裸穿的 ``ConnectionRefusedError`` 两种形态

Run with:
    poetry run pytest tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py -v
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import Numeric
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.exceptions import EntityValidationError, StorageError
from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort, TokenUsageQuery
from src.domain.value_objects.token_consumption import TokenConsumption
from src.domain.value_objects.token_usage import TokenUsageRecord, TokenUsageTotals
from src.infrastructure.storage.postgresql.models.token_usage import TokenUsageLogModel
from src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository import (
    PostgreSQLTokenUsageLedger,
)
from src.infrastructure.storage.postgresql.session_context import reset_session, set_session

_HOUR = datetime(2026, 12, 10, 9, tzinfo=UTC)
_MODEL = "qwen2.5:7b"


class _Row(NamedTuple):
    """聚合查询读回的一行（仓储按标签名取值）。"""

    hour_start: datetime
    model: str
    route_type: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_cny: Decimal


def _record(**overrides: Any) -> TokenUsageRecord:
    """构造一条合法明细（缺省落在 9 点钟头、本地路由），可按字段覆盖."""
    fields: dict[str, Any] = {
        "consumption": TokenConsumption(prompt_tokens=100, completion_tokens=50),
        "model": _MODEL,
        "route_type": "local",
        "call_kind": "generate",
        "latency_ms": 1200,
        "cost_cny": 0.25,
        "occurred_at": _HOUR + timedelta(minutes=20),
    }
    fields.update(overrides)
    return TokenUsageRecord(**fields)


def _session(rows: list[_Row] | None = None) -> AsyncMock:
    """独立会话的替身：``execute`` 返回给定行的结果对象。"""
    session = AsyncMock(spec=AsyncSession)
    session.execute.return_value = MagicMock(all=MagicMock(return_value=list(rows or [])))
    return session


def _repository(session: AsyncMock) -> PostgreSQLTokenUsageLedger:
    """以「返回给定会话替身」的工厂构造仓储（组合根恒注入 session_factory 的形态）。"""
    return PostgreSQLTokenUsageLedger(session_factory=MagicMock(return_value=session))


def _query(hours: int = 2) -> TokenUsageQuery:
    """以 9 点为起点的两小时查询窗口。"""
    return TokenUsageQuery(start=_HOUR, end=_HOUR + timedelta(hours=hours))


class TestRecordStatement:
    """``record``：纯 INSERT 的列集与参数绑定。"""

    async def test_inserts_every_column_with_bound_values(self) -> None:
        """一次调用一行：九个列全部绑定（成本按 6 位小数）。"""
        session = _session()
        record = _record(cost_cny=0.1234567)

        await _repository(session).record(record)

        session.add.assert_called_once()
        session.flush.assert_called_once()
        model = session.add.call_args.args[0]
        assert isinstance(model, TokenUsageLogModel)
        assert model.model == _MODEL
        assert (model.route_type, model.call_kind) == ("local", "generate")
        assert (model.prompt_tokens, model.completion_tokens, model.total_tokens) == (100, 50, 150)
        assert model.latency_ms == 1200
        assert model.occurred_at == record.occurred_at
        assert model.cost_cny == Decimal("0.123457"), "成本以 Decimal(str(round(value, 6))) 绑定"
        assert uuid.UUID(str(model.usage_id))

    async def test_each_record_gets_its_own_primary_key(self) -> None:
        """两次写入是两行：主键各不相同（无 Upsert）。"""
        session = _session()
        repository = _repository(session)

        await repository.record(_record())
        await repository.record(_record())

        first, second = (call.args[0] for call in session.add.call_args_list)
        assert first.usage_id != second.usage_id


class TestQueryStatement:
    """``query``：单条聚合查询的语句形态。"""

    def _compiled(self, session: AsyncMock) -> str:
        statement = session.execute.call_args.args[0]
        return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))

    async def test_single_statement_groups_by_hour_model_and_route(self) -> None:
        """恰一条语句；按小时截断 × 模型 × 路由类型分组，COUNT 与 SUM 各列。"""
        session = _session()
        await _repository(session).query(_query())
        assert session.execute.call_count == 1
        compiled = self._compiled(session)
        assert "date_trunc('hour'," in compiled
        assert "occurred_at AT TIME ZONE 'UTC'" in compiled
        assert (
            "GROUP BY date_trunc('hour', token_usage_log.occurred_at AT TIME ZONE 'UTC'), "
            "token_usage_log.model, token_usage_log.route_type"
        ) in compiled
        assert "count(" in compiled.lower()
        for column in ("prompt_tokens", "completion_tokens", "total_tokens", "cost_cny"):
            assert f"sum(token_usage_log.{column})" in compiled.lower(), column
        assert "ORDER BY date_trunc('hour'," in compiled

    async def test_half_open_window_predicate(self) -> None:
        """窗口谓词是 ``>= :start AND < :end``（半开区间——边界时刻的行不被相邻窗口重复计入）。"""
        session = _session()
        await _repository(session).query(_query())
        compiled = self._compiled(session)
        assert "token_usage_log.occurred_at >= " in compiled
        assert "token_usage_log.occurred_at < " in compiled, "上界须是严格小于（闭区间会让边界行被相邻窗口重复计入）"
        assert "occurred_at <= " not in compiled

    async def test_optional_filters_are_applied(self) -> None:
        """按模型与路由类型过滤时两个等值谓词都进入语句。"""
        session = _session()
        await _repository(session).query(
            TokenUsageQuery(start=_HOUR, end=_HOUR + timedelta(hours=1), model=_MODEL, route_type="cloud")
        )
        compiled = self._compiled(session)
        assert f"model = '{_MODEL}'" in compiled
        assert "route_type = 'cloud'" in compiled

    async def test_no_filters_means_no_equality_predicates(self) -> None:
        """不过滤时语句不含模型与路由类型的等值谓词。"""
        session = _session()
        await _repository(session).query(_query())
        compiled = self._compiled(session)
        assert "model =" not in compiled
        assert "route_type =" not in compiled


class TestQueryResult:
    """``query``：读回映射与合计。"""

    async def test_buckets_carry_utc_hour_start_and_column_values(self) -> None:
        """``date_trunc`` 读回的是 naive 的 UTC 时刻——仓储补 UTC 时区后构造值对象。"""
        session = _session(
            [
                _Row(datetime(2026, 12, 10, 9), _MODEL, "cloud", 2, 200, 100, 300, Decimal("0.5")),
                _Row(datetime(2026, 12, 10, 9), _MODEL, "local", 1, 30, 20, 50, Decimal("0.25")),
                _Row(datetime(2026, 12, 10, 10), _MODEL, "cloud", 4, 40, 20, 60, Decimal("1.0")),
            ]
        )

        summary = await _repository(session).query(_query())

        assert [(bucket.hour_start, bucket.route_type, bucket.calls) for bucket in summary.buckets] == [
            (_HOUR, "cloud", 2),
            (_HOUR, "local", 1),
            (_HOUR + timedelta(hours=1), "cloud", 4),
        ]
        first = summary.buckets[0]
        assert first.hour_start.tzinfo is not None and first.hour_start.utcoffset() == timedelta(0)
        assert (first.prompt_tokens, first.completion_tokens, first.total_tokens) == (200, 100, 300)
        assert first.cost_cny == 0.5

    async def test_totals_are_the_column_sums_of_buckets(self) -> None:
        """合计由仓储对桶逐列求和得出（成本以 Decimal 求和后转 float 一次）。"""
        session = _session(
            [
                _Row(datetime(2026, 12, 10, 9), _MODEL, "cloud", 2, 200, 100, 300, Decimal("0.1")),
                _Row(datetime(2026, 12, 10, 9), _MODEL, "local", 1, 30, 20, 50, Decimal("0.2")),
            ]
        )

        totals = (await _repository(session).query(_query())).totals

        assert totals.calls == 3
        assert (totals.prompt_tokens, totals.completion_tokens, totals.total_tokens) == (230, 120, 350)
        assert totals.cost_cny == 0.3

    async def test_no_rows_yields_zero_buckets_and_zero_totals(self) -> None:
        """无数据：零桶、合计全 0（含 start == end 的合法空窗）。"""
        session = _session()

        summary = await _repository(session).query(TokenUsageQuery(start=_HOUR, end=_HOUR))

        assert summary.buckets == ()
        assert summary.totals == _ZERO_TOTALS


_ZERO_TOTALS = TokenUsageTotals(calls=0, prompt_tokens=0, completion_tokens=0, total_tokens=0, cost_cny=0.0)


class TestIndependentSessionPolicy:
    """会话策略：始终经注入的 session_factory 走独立短会话。"""

    async def test_record_never_touches_the_request_session(self) -> None:
        """预置请求 session 后写入：请求 session 零调用，写入落在独立会话。"""
        request_session = _session()
        token = set_session(request_session)
        independent = _session()
        try:
            await _repository(independent).record(_record())
        finally:
            reset_session(token)
        request_session.add.assert_not_called()
        request_session.flush.assert_not_called()
        request_session.execute.assert_not_called()
        independent.add.assert_called_once()

    async def test_query_never_touches_the_request_session(self) -> None:
        """预置请求 session 后查询：请求 session 零调用。"""
        request_session = _session()
        token = set_session(request_session)
        independent = _session([_Row(datetime(2026, 12, 10, 9), _MODEL, "local", 1, 1, 1, 2, Decimal("0.0"))])
        try:
            summary = await _repository(independent).query(_query())
        finally:
            reset_session(token)
        request_session.execute.assert_not_called()
        assert len(summary.buckets) == 1

    async def test_request_session_is_restored_after_independent_scope(self) -> None:
        """独立会话作用域结束后，上下文中的请求 session 被还原。"""
        from src.infrastructure.storage.postgresql.session_context import get_session

        request_session = _session()
        token = set_session(request_session)
        try:
            await _repository(_session()).record(_record())
            assert get_session() is request_session
        finally:
            reset_session(token)

    def test_missing_session_factory_is_rejected(self) -> None:
        """session_factory 是必填参数（无「无工厂」回退分支）。"""
        positional_arguments: list[Any] = []
        with pytest.raises(TypeError):
            PostgreSQLTokenUsageLedger(*positional_arguments)


class TestStorageErrorWrapping:
    """PG 故障包装 StorageError（103）且保留 cause 链。"""

    async def test_operational_error_on_record_is_wrapped_with_cause(self) -> None:
        """提交阶段抛 OperationalError → StorageError，cause 是原异常。"""
        session = _session()
        session.commit.side_effect = OperationalError("INSERT", {}, Exception("boom"))
        with pytest.raises(StorageError) as exc_info:
            await _repository(session).record(_record())
        assert exc_info.value.code == "EXCEPTION_103"
        assert exc_info.value.cause is session.commit.side_effect

    async def test_bare_connection_refused_on_record_is_wrapped_with_cause(self) -> None:
        """建连阶段被拒裸穿 ConnectionRefusedError（OSError 子类）→ 同样包装 103。"""
        repository = PostgreSQLTokenUsageLedger(session_factory=MagicMock(side_effect=ConnectionRefusedError("refused")))
        with pytest.raises(StorageError) as exc_info:
            await repository.record(_record())
        assert exc_info.value.code == "EXCEPTION_103"
        assert isinstance(exc_info.value.cause, ConnectionRefusedError)

    async def test_bare_connection_refused_on_query_is_wrapped_with_cause(self) -> None:
        """查询路径的建连被拒同样包装 103。"""
        repository = PostgreSQLTokenUsageLedger(session_factory=MagicMock(side_effect=ConnectionRefusedError("refused")))
        with pytest.raises(StorageError) as exc_info:
            await repository.query(_query())
        assert exc_info.value.code == "EXCEPTION_103"

    async def test_failed_independent_session_is_rolled_back_and_closed(self) -> None:
        """独立会话失败：回滚并关闭（连接归还池）。"""
        session = _session()
        session.flush.side_effect = OperationalError("INSERT", {}, Exception("boom"))
        with pytest.raises(StorageError):
            await _repository(session).record(_record())
        session.rollback.assert_called_once()
        session.close.assert_called_once()


class TestModelDefinition:
    """ORM 模型声明（迁移与模型同源——验收环境的建表兜底只认模型声明）。"""

    def test_table_columns_and_cost_precision(self) -> None:
        """表名与九列、成本列精度 Numeric(18, 6)。"""
        from sqlalchemy import Table

        model = TokenUsageLogModel.__table__
        assert isinstance(model, Table), "ORM 模型 __table__ 恒为 Table（类型收窄）"
        assert model.name == "token_usage_log"
        assert set(model.columns.keys()) == {
            "usage_id",
            "occurred_at",
            "model",
            "route_type",
            "call_kind",
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "latency_ms",
            "cost_cny",
        }
        cost_type = model.columns["cost_cny"].type
        assert isinstance(cost_type, Numeric) and (cost_type.precision, cost_type.scale) == (18, 6)

    def test_named_check_constraints_and_index(self) -> None:
        """具名 CHECK 约束与 occurred_at 索引以模型声明为准。"""
        from sqlalchemy import CheckConstraint, Index, Table

        table = TokenUsageLogModel.__table__
        assert isinstance(table, Table), "ORM 模型 __table__ 恒为 Table（类型收窄）"
        checks = {constraint.name for constraint in table.constraints if isinstance(constraint, CheckConstraint)}
        assert checks == {
            "ck_token_usage_log_prompt_tokens_nonneg",
            "ck_token_usage_log_completion_tokens_nonneg",
            "ck_token_usage_log_total_tokens_nonneg",
            "ck_token_usage_log_total_tokens_sum",
            "ck_token_usage_log_latency_ms_nonneg",
            "ck_token_usage_log_cost_cny_nonneg",
            "ck_token_usage_log_model_nonempty",
            "ck_token_usage_log_route_type_values",
            "ck_token_usage_log_call_kind_values",
        }
        indexed_columns = {tuple(index.columns.keys()) for index in table.indexes if isinstance(index, Index)}
        assert indexed_columns == {("occurred_at",)}, "occurred_at 索引随模型的 index 声明——窗口聚合的访问路径"


class TestPortConformance:
    """仓储满足账本端口。"""

    def test_repository_satisfies_port_protocol(self) -> None:
        """实例满足 TokenUsageLedgerPort（runtime_checkable）。"""
        assert isinstance(_repository(_session()), TokenUsageLedgerPort)

    def test_query_object_rejects_reversed_window(self) -> None:
        """start > end 在构造查询对象时即抛 242（仓储不做二次校验）。"""
        with pytest.raises(EntityValidationError):
            TokenUsageQuery(start=_HOUR + timedelta(hours=1), end=_HOUR)
