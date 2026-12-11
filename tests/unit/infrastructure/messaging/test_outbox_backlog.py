"""events 段读面单元测试（Story 7-4）

仪表盘 ``events`` 段三个读面的语句形态与会话策略（真实 PG 行为由集成测试承载）：
- 发件箱 ``count_by_status`` / ``oldest_pending_at``：按状态分组计数、最老待发布行只取时间戳；
  ``session_factory`` 优先走独立短只读会话（预置请求 session 后断言其零调用），无工厂时回退请求 session
- 死信 ``count_pending``：只数 pending；同样的会话双分支；内存实现以 async 签名实现
- 异常指标 ``collect_as_dict``：适配器委托到实现

行为断言而非 ``hasattr``——显式继承 Protocol 的实现未实现的新方法会继承方法体 ``...`` 静默返回 None。

Run with:
    poetry run pytest tests/unit/infrastructure/messaging/test_outbox_backlog.py -v
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.ports.exception_metrics_port import ExceptionMetricsPort
from src.domain.events.base import DomainEvent
from src.domain.exceptions import StorageError
from src.domain.ports.dead_letter_queue import DeadLetterQueue
from src.domain.ports.outbox import OutboxRepository
from src.infrastructure.messaging.inmemory_dead_letter_queue import InMemoryDeadLetterQueue
from src.infrastructure.messaging.outbox.inmemory_outbox import InMemoryOutboxRepository
from src.infrastructure.messaging.outbox.outbox_repository import PostgreSQLOutboxRepository
from src.infrastructure.messaging.outbox.postgres_dead_letter_queue import PostgresDeadLetterQueue
from src.infrastructure.monitoring.exception_metrics_adapter import ExceptionMetricsAdapter
from src.infrastructure.storage.postgresql.session_context import reset_session, set_session

_NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)


def _event(**overrides: Any) -> DomainEvent:
    """构造一条发件箱/死信用的领域事件."""
    fields: dict[str, Any] = {
        "event_type": "DashboardBacklogEvent",
        "timestamp": _NOW,
        "source": "unit",
        "payload": {"k": "v"},
    }
    fields.update(overrides)
    return DomainEvent(**fields)


def _mock_session() -> AsyncMock:
    """AsyncSession 替身（add 是同步方法）。"""
    session = AsyncMock(spec=AsyncSession)
    session.add = mock.Mock()
    session.flush = AsyncMock()
    session.execute.return_value = MagicMock()
    return session


def _compiled(session: AsyncMock) -> str:
    """取替身执行过的首条语句并以 PG 方言编译（literal_binds——断言字面子串）。"""
    statement = session.execute.call_args.args[0]
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()


# ===================================================================
# 发件箱读面（PG 实现）
# ===================================================================


class TestPostgreSQLOutboxBacklogReads:
    """PostgreSQLOutboxRepository 的两个运维读面."""

    async def test_count_by_status_groups_by_status(self) -> None:
        """count_by_status 按状态分组计数（GROUP BY status + count）."""
        session = _mock_session()
        session.execute.return_value.all.return_value = [("pending", 3), ("published", 5)]
        token = set_session(session)
        try:
            counts = await PostgreSQLOutboxRepository().count_by_status()
        finally:
            reset_session(token)
        compiled = _compiled(session)
        assert "group by event_outbox.status" in compiled
        assert "count(" in compiled
        assert counts == {"pending": 3, "published": 5}

    async def test_oldest_pending_at_selects_min_created_at_of_pending_rows(self) -> None:
        """oldest_pending_at：单条 SELECT MIN(created_at) … WHERE status = 'pending'（只看 pending）."""
        oldest = _NOW - timedelta(minutes=12)
        session = _mock_session()
        session.execute.return_value.scalar.return_value = oldest
        token = set_session(session)
        try:
            value = await PostgreSQLOutboxRepository().oldest_pending_at()
        finally:
            reset_session(token)
        compiled = _compiled(session)
        assert "min(event_outbox.created_at)" in compiled
        assert "where event_outbox.status = 'pending'" in compiled
        assert value == oldest, "只返回时间戳，不算年龄（年龄由聚合服务以单一时钟派生）"

    async def test_oldest_pending_at_returns_none_without_pending_rows(self) -> None:
        """无待发布行返回 None."""
        session = _mock_session()
        session.execute.return_value.scalar.return_value = None
        token = set_session(session)
        try:
            assert await PostgreSQLOutboxRepository().oldest_pending_at() is None
        finally:
            reset_session(token)

    @pytest.mark.parametrize("method", ["count_by_status", "oldest_pending_at"])
    async def test_with_factory_reads_through_an_independent_session(self, method: str) -> None:
        """注入了 session_factory：始终经它走独立短会话——预置请求 session 后断言其零调用."""
        request_session = _mock_session()
        token = set_session(request_session)
        independent = _mock_session()
        repository = PostgreSQLOutboxRepository(session_factory=MagicMock(return_value=independent))
        try:
            await getattr(repository, method)()
        finally:
            reset_session(token)
        request_session.execute.assert_not_called()
        independent.execute.assert_called_once()

    @pytest.mark.parametrize("method", ["count_by_status", "oldest_pending_at"])
    async def test_without_factory_falls_back_to_the_request_session(self, method: str) -> None:
        """未注入工厂：回退请求 session（存量无参构造的用例零改动）."""
        request_session = _mock_session()
        token = set_session(request_session)
        try:
            await getattr(PostgreSQLOutboxRepository(), method)()
        finally:
            reset_session(token)
        request_session.execute.assert_called_once()

    @pytest.mark.parametrize(
        "raised",
        [OperationalError("SELECT", {}, Exception("boom")), ConnectionRefusedError("refused")],
        ids=["operational", "bare-oserror"],
    )
    @pytest.mark.parametrize("method", ["count_by_status", "oldest_pending_at"])
    async def test_pg_failure_is_wrapped_as_storage_error_with_cause(self, method: str, raised: Exception) -> None:
        """PG 故障（SQLAlchemyError 与裸穿的 OSError）包装 StorageError（103）且保留 cause 链."""
        factory = MagicMock(side_effect=raised) if isinstance(raised, ConnectionRefusedError) else None
        if factory is None:
            independent = _mock_session()
            independent.execute.side_effect = raised
            factory = MagicMock(return_value=independent)
        repository = PostgreSQLOutboxRepository(session_factory=factory)
        with pytest.raises(StorageError) as exc_info:
            await getattr(repository, method)()
        assert exc_info.value.code == "EXCEPTION_103"
        assert exc_info.value.cause is raised


# ===================================================================
# 发件箱读面（内存实现）
# ===================================================================


class TestInMemoryOutboxBacklogReads:
    """InMemoryOutboxRepository 同步补两个读方法（行为断言——未实现的 Protocol 方法静默返回 None）."""

    async def test_counts_by_status(self) -> None:
        """按状态计数；无数据返回空字典."""
        repository = InMemoryOutboxRepository()
        assert await repository.count_by_status() == {}
        first, second, third = _event(), _event(), _event()
        for event in (first, second, third):
            await repository.save(event)
        await repository.mark_published(first.event_id)

        assert await repository.count_by_status() == {"pending": 2, "published": 1}

    async def test_oldest_pending_at_is_the_earliest_pending_timestamp(self) -> None:
        """最老待发布行的 created_at；发布后不再计入；无待发布行返回 None."""
        repository = InMemoryOutboxRepository()
        assert await repository.oldest_pending_at() is None
        earlier = _event(timestamp=_NOW - timedelta(minutes=30))
        later = _event(timestamp=_NOW - timedelta(minutes=5))
        await repository.save(later)
        await repository.save(earlier)

        assert await repository.oldest_pending_at() == earlier.timestamp
        await repository.mark_published(earlier.event_id)
        assert await repository.oldest_pending_at() == later.timestamp

    def test_in_memory_outbox_satisfies_the_extended_port(self) -> None:
        """内存实现满足扩展后的 OutboxRepository Protocol（runtime_checkable）。"""
        assert isinstance(InMemoryOutboxRepository(), OutboxRepository)


# ===================================================================
# 死信读面（PG 实现 + 内存实现）
# ===================================================================


class TestPostgresDeadLetterQueueCountPending:
    """PostgresDeadLetterQueue.count_pending 的语句形态与会话策略."""

    async def test_count_pending_counts_only_pending_rows(self) -> None:
        """SELECT count(*) … WHERE status = 'pending'."""
        session = _mock_session()
        session.execute.return_value.scalar.return_value = 4
        token = set_session(session)
        try:
            assert await PostgresDeadLetterQueue().count_pending() == 4
        finally:
            reset_session(token)
        compiled = _compiled(session)
        assert "count(" in compiled
        assert "where dead_letter_queue.status = 'pending'" in compiled

    async def test_with_factory_reads_through_an_independent_session(self) -> None:
        """注入了 session_factory：count_pending 始终经它走独立短会话——请求 session 零调用."""
        request_session = _mock_session()
        token = set_session(request_session)
        independent = _mock_session()
        queue = PostgresDeadLetterQueue(session_factory=MagicMock(return_value=independent))
        try:
            await queue.count_pending()
        finally:
            reset_session(token)
        request_session.execute.assert_not_called()
        independent.execute.assert_called_once()

    async def test_without_factory_falls_back_to_the_request_session(self) -> None:
        """未注入工厂：回退请求 session（存量无参构造用例零改动）."""
        request_session = _mock_session()
        token = set_session(request_session)
        try:
            await PostgresDeadLetterQueue().count_pending()
        finally:
            reset_session(token)
        request_session.execute.assert_called_once()

    async def test_without_arg_constructor_is_still_valid(self) -> None:
        """无参构造仍是合法形态（session_factory 是可选参数）."""
        assert PostgresDeadLetterQueue() is not None

    @pytest.mark.parametrize(
        "raised",
        [OperationalError("SELECT", {}, Exception("boom")), ConnectionRefusedError("refused")],
        ids=["operational", "bare-oserror"],
    )
    async def test_pg_failure_is_wrapped_as_storage_error_with_cause(self, raised: Exception) -> None:
        """PG 故障包装 StorageError（103）且保留 cause 链（SQLAlchemyError 与裸穿的 OSError）."""
        factory = MagicMock(side_effect=raised) if isinstance(raised, ConnectionRefusedError) else None
        if factory is None:
            independent = _mock_session()
            independent.execute.side_effect = raised
            factory = MagicMock(return_value=independent)
        with pytest.raises(StorageError) as exc_info:
            await PostgresDeadLetterQueue(session_factory=factory).count_pending()
        assert exc_info.value.code == "EXCEPTION_103"
        assert exc_info.value.cause is raised


class TestInMemoryDeadLetterQueueCountPending:
    """InMemoryDeadLetterQueue.count_pending（async 签名——isinstance 联动点）."""

    async def test_counts_pending_entries(self) -> None:
        """入队两条、出队一条后待处理数为 1；空队列为 0."""
        queue = InMemoryDeadLetterQueue()
        assert await queue.count_pending() == 0
        await queue.enqueue(_event(), "error-a")
        await queue.enqueue(_event(), "error-b")
        await queue.dequeue()

        assert await queue.count_pending() == 1

    def test_count_pending_is_an_async_method(self) -> None:
        """count_pending 是协程函数（同步实现会让 ``await dq.count_pending()`` 抛 TypeError）."""
        assert inspect.iscoroutinefunction(InMemoryDeadLetterQueue.count_pending)

    def test_in_memory_queue_satisfies_the_extended_protocol(self) -> None:
        """内存死信队列满足扩展后的 DeadLetterQueue Protocol（runtime_checkable 按方法存在性判定）."""
        assert isinstance(InMemoryDeadLetterQueue(), DeadLetterQueue)


# ===================================================================
# 异常指标读面（适配器）
# ===================================================================


class TestExceptionMetricsAdapterCollectAsDict:
    """ExceptionMetricsAdapter.collect_as_dict 委托到实现."""

    def test_delegates_to_the_implementation(self) -> None:
        """collect_as_dict 返回实现实例的计数字典."""
        adapter = ExceptionMetricsAdapter()
        impl_mock = MagicMock()
        impl_mock.collect_as_dict.return_value = {"StorageError:EXCEPTION_103": 2}
        adapter._impl = impl_mock

        assert adapter.collect_as_dict() == {"StorageError:EXCEPTION_103": 2}
        impl_mock.collect_as_dict.assert_called_once_with()

    def test_returns_the_process_lifetime_counters_by_key_shape(self) -> None:
        """真实实现：键形态是「类型:异常码」或「类型」，计数是进程生命周期累计值."""
        adapter = ExceptionMetricsAdapter()
        adapter.record_exception("StorageError", "EXCEPTION_103")
        adapter.record_exception("StorageError", "EXCEPTION_103")
        adapter.record_exception("PermissionDeniedError", "EXCEPTION_204")
        adapter.record_exception("BareError")

        assert adapter.collect_as_dict() == {
            "StorageError:EXCEPTION_103": 2,
            "PermissionDeniedError:EXCEPTION_204": 1,
            "BareError": 1,
        }


# ===================================================================
# 端口契约类自身（isinstance 只查实现的方法存在性——守护必须落在 Protocol 声明上）
# ===================================================================


class TestExtendedPortContracts:
    """三个端口契约本身声明了各自的读面（防实现有方法而端口契约漏声明）."""

    def test_outbox_port_declares_both_backlog_reads(self) -> None:
        """OutboxRepository 声明 count_by_status 与 oldest_pending_at."""
        assert {"count_by_status", "oldest_pending_at"} <= set(vars(OutboxRepository))

    def test_dead_letter_port_declares_count_pending(self) -> None:
        """DeadLetterQueue 声明 count_pending."""
        assert "count_pending" in vars(DeadLetterQueue)

    def test_exception_metrics_port_declares_collect_as_dict(self) -> None:
        """ExceptionMetricsPort 声明 collect_as_dict 且可调用."""
        assert callable(getattr(ExceptionMetricsPort, "collect_as_dict", None))
