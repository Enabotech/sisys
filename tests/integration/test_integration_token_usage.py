"""Story 7-4 — Token 用量账本与真实用量捕获集成测试（真实 PostgreSQL）。

账本（逐次调用明细表 ``token_usage_log``）：两次写入落两行；同一小时的多次调用聚合为同一小时桶且合计翻倍；
跨小时分桶；``[start, end)`` 半开区间；按模型与路由类型过滤；空结果全 0；千行明细下聚合查询耗时小于 100ms
（1-19「聚合查询延迟 P95<100ms」的同口径）；独立会话提交后对其他会话可见；迁移 ``019`` 在位
（表、``occurred_at`` 索引与具名 CHECK 约束——alembic 与 ``create_all`` 两条建表路径下均成立）。

测试隔离：账本写入走独立会话提交，事务回滚隔离对其无效——每个用例使用本用例唯一的模型名，收尾按模型名
定向 ``DELETE``（不走事务回滚、不做全表删除），**聚合查询一律带模型名过滤**：固定锚窗口在全目录并行回归下
会有其他 worker 上尚未清理的行（无过滤的查询会把它们并入结果）。每个用例自建引擎并在收尾 dispose
（连接池绑定本用例循环）。

Run with:
    poetry run pytest tests/integration/test_integration_token_usage.py -v
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from src.domain.ports.token_usage_ledger import TokenUsageQuery
from src.domain.value_objects.token_consumption import TokenConsumption
from src.domain.value_objects.token_usage import TokenUsageRecord

pytestmark = [pytest.mark.database]

#: 迁移 019 文件路径（只增 migration 红线——已合入禁改）
_MIGRATION_FILE = Path(__file__).resolve().parents[2] / "deploy/postgresql/alembic/versions/019_token_usage_log.py"

#: 固定锚点时刻（2026-12-10 09:00 UTC）——明细的 occurred_at 由用例显式给定
_ANCHOR = datetime(2026, 12, 10, 9, tzinfo=UTC)
#: 聚合查询耗时上界（1-19「聚合查询延迟 P95<100ms」同口径）
_QUERY_BUDGET_SECONDS = 0.1
_BULK_ROWS = 1000


def _unique_model() -> str:
    """本用例唯一的模型名（账本行定位与清理键）。"""
    return f"acc-{uuid4().hex[:8]}"


def _record(
    model: str,
    *,
    route_type: str = "cloud",
    occurred_at: datetime = _ANCHOR,
    prompt: int = 100,
    completion: int = 50,
    cost: float = 0.5,
) -> TokenUsageRecord:
    """构造一条账本明细."""
    return TokenUsageRecord(
        consumption=TokenConsumption(prompt_tokens=prompt, completion_tokens=completion),
        model=model,
        route_type=route_type,
        call_kind="generate",
        latency_ms=1200,
        cost_cny=cost,
        occurred_at=occurred_at,
    )


class _LedgerHarness:
    """用例级账本环境：自建引擎 + 组合根同款工厂注入；收尾按模型名定向删除并 dispose。"""

    def __init__(self, engine: AsyncEngine, repository: Any) -> None:
        self.engine = engine
        self.repository = repository
        self.models: list[str] = []

    def model(self) -> str:
        """登记一个新的唯一模型名（登记先于断言——清理键先入账）。"""
        name = _unique_model()
        self.models.append(name)
        return name

    async def count_rows(self, model: str) -> int:
        """以独立会话直查明细行数（不经被测仓储）。"""
        async with self.engine.connect() as connection:
            result = await connection.execute(
                text("SELECT count(*) FROM token_usage_log WHERE model = :model"), {"model": model}
            )
            return int(result.scalar_one())

    async def bulk_insert(self, model: str, rows: int) -> None:
        """经单会话批量写入明细（构造性能用例的数据面——写入方式不是被测对象）。"""
        from src.infrastructure.storage.postgresql.models.token_usage import TokenUsageLogModel
        from src.infrastructure.storage.postgresql.session_context import session_context

        session_factory = async_sessionmaker(self.engine)
        async with session_context(session_factory):
            from src.infrastructure.storage.postgresql.session_context import get_session

            session = get_session()
            session.add_all(
                TokenUsageLogModel(
                    occurred_at=_ANCHOR + timedelta(seconds=index),
                    model=model,
                    route_type="cloud",
                    call_kind="generate",
                    prompt_tokens=100,
                    completion_tokens=50,
                    total_tokens=150,
                    latency_ms=1000,
                    cost_cny=Decimal("0.5"),
                )
                for index in range(rows)
            )
            await session.flush()

    def chain_recorder(self) -> Any:
        """经组合根同款工厂构造用量记录器.

        账本绑定本用例引擎（组合根的账本单例绑定其首次解析时的事件循环——跨用例复用会跨循环）；
        metrics 与成本计算器取组合根端口实例（进程级、无循环绑定）。
        """
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.config.token_usage import build_llm_usage_recorder
        from src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository import (
            PostgreSQLTokenUsageLedger,
        )

        composition = get_resolver()
        ports: dict[str, Any] = {
            "token_usage_ledger": PostgreSQLTokenUsageLedger(session_factory=async_sessionmaker(self.engine)),
            "metrics": composition.resolve("metrics"),
            "cost_calculator": composition.resolve("cost_calculator"),
        }

        class _Ports:
            def resolve(self, name: str) -> Any:
                return ports[name]

        return build_llm_usage_recorder(_Ports())

    async def cleanup(self) -> None:
        """按本用例登记的模型名定向删除（登记了模型名但未写入行的用例删除 0 行属正常）；无论删除成败都释放引擎."""
        try:
            if self.models:
                async with self.engine.begin() as connection:
                    await connection.execute(
                        text("DELETE FROM token_usage_log WHERE model = ANY(:models)"), {"models": self.models}
                    )
        finally:
            await self.engine.dispose()


@pytest.fixture
async def ledger(ensure_alembic_migration: None, pg_config: Any) -> AsyncIterator[_LedgerHarness]:
    """真实 PG 账本环境（迁移保障 → 自建引擎 → 组合根同款仓储构造）。"""
    from src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository import PostgreSQLTokenUsageLedger

    engine = create_async_engine(
        URL.create(
            "postgresql+asyncpg",
            username=pg_config.username,
            password=pg_config.password,
            host=pg_config.host,
            port=int(pg_config.port),
            database=pg_config.database,
        )
    )
    repository = PostgreSQLTokenUsageLedger(session_factory=async_sessionmaker(engine))
    harness = _LedgerHarness(engine, repository)
    yield harness
    await harness.cleanup()


class TestTokenUsageLedgerIntegration:
    """账本读写真实链。"""

    async def test_two_records_persist_two_rows(self, ledger: _LedgerHarness) -> None:
        """两次 record 落两行明细（一次 LLM 调用一行）。"""
        model = ledger.model()
        await ledger.repository.record(_record(model))
        await ledger.repository.record(_record(model, occurred_at=_ANCHOR + timedelta(minutes=5)))
        assert await ledger.count_rows(model) == 2

    async def test_same_hour_calls_merge_into_one_bucket(self, ledger: _LedgerHarness) -> None:
        """同一小时不同时刻的两次调用聚合为同一小时桶，合计翻倍。"""
        model = ledger.model()
        await ledger.repository.record(_record(model))
        await ledger.repository.record(
            _record(model, occurred_at=_ANCHOR + timedelta(minutes=37), prompt=60, completion=40, cost=0.25)
        )

        summary = await ledger.repository.query(
            TokenUsageQuery(start=_ANCHOR - timedelta(hours=1), end=_ANCHOR + timedelta(hours=2), model=model)
        )

        assert [(bucket.hour_start, bucket.model, bucket.route_type) for bucket in summary.buckets] == [
            (_ANCHOR, model, "cloud")
        ]
        bucket = summary.buckets[0]
        assert bucket.calls == 2
        assert (bucket.prompt_tokens, bucket.completion_tokens, bucket.total_tokens) == (160, 90, 250)
        assert bucket.cost_cny == 0.75

    async def test_records_split_across_hour_buckets(self, ledger: _LedgerHarness) -> None:
        """跨小时的调用分属两个桶，按小时升序。"""
        model = ledger.model()
        await ledger.repository.record(_record(model, occurred_at=_ANCHOR + timedelta(hours=1, minutes=59)))
        await ledger.repository.record(_record(model, occurred_at=_ANCHOR + timedelta(minutes=1)))

        summary = await ledger.repository.query(TokenUsageQuery(start=_ANCHOR, end=_ANCHOR + timedelta(hours=3), model=model))

        assert [bucket.hour_start for bucket in summary.buckets] == [_ANCHOR, _ANCHOR + timedelta(hours=1)]
        assert {bucket.model for bucket in summary.buckets} == {model}
        assert all(bucket.calls == 1 for bucket in summary.buckets)

    async def test_window_is_half_open(self, ledger: _LedgerHarness) -> None:
        """[start, end)：恰在 end 的行不计入本窗、计入下一窗。"""
        model = ledger.model()
        boundary = _ANCHOR + timedelta(hours=1)
        await ledger.repository.record(_record(model, occurred_at=boundary))

        before = await ledger.repository.query(TokenUsageQuery(start=_ANCHOR, end=boundary, model=model))
        after = await ledger.repository.query(TokenUsageQuery(start=boundary, end=boundary + timedelta(hours=1), model=model))

        assert before.buckets == ()
        assert after.totals.calls == 1

    async def test_filters_by_model_and_route_type(self, ledger: _LedgerHarness) -> None:
        """按模型与路由类型过滤：两个模型 × 两种路由各一行，过滤后只剩匹配项。"""
        first, second = ledger.model(), ledger.model()
        await ledger.repository.record(_record(first, route_type="cloud"))
        await ledger.repository.record(_record(first, route_type="local", prompt=7, completion=3, cost=0.1))
        await ledger.repository.record(_record(second, route_type="cloud"))
        window = TokenUsageQuery(start=_ANCHOR - timedelta(hours=1), end=_ANCHOR + timedelta(hours=2))

        by_model = await ledger.repository.query(TokenUsageQuery(start=window.start, end=window.end, model=first))
        by_route = await ledger.repository.query(
            TokenUsageQuery(start=window.start, end=window.end, model=first, route_type="local")
        )

        assert sorted(bucket.route_type for bucket in by_model.buckets) == ["cloud", "local"]
        assert [(bucket.route_type, bucket.total_tokens) for bucket in by_route.buckets] == [("local", 10)]

    async def test_empty_window_returns_zero_buckets_and_totals(self, ledger: _LedgerHarness) -> None:
        """无数据窗口与 start == end 空窗都返回零桶、合计全 0。"""
        model = ledger.model()
        await ledger.repository.record(_record(model))

        far_past = await ledger.repository.query(
            TokenUsageQuery(start=datetime(2000, 1, 1, tzinfo=UTC), end=datetime(2000, 1, 2, tzinfo=UTC), model=model)
        )
        empty = await ledger.repository.query(TokenUsageQuery(start=_ANCHOR, end=_ANCHOR, model=model))

        for summary in (far_past, empty):
            assert summary.buckets == ()
            assert summary.totals.calls == 0 and summary.totals.total_tokens == 0 and summary.totals.cost_cny == 0.0

    async def test_independent_session_commit_is_visible_to_other_sessions(self, ledger: _LedgerHarness) -> None:
        """record 经独立会话提交——对另一个会话立即可见（不依赖请求事务）。"""
        model = ledger.model()
        await ledger.repository.record(_record(model))
        assert await ledger.count_rows(model) == 1

    async def test_query_latency_under_budget_with_thousand_rows(self, ledger: _LedgerHarness) -> None:
        """千行明细下 query 单次耗时小于 100ms。"""
        model = ledger.model()
        await ledger.bulk_insert(model, _BULK_ROWS)
        assert await ledger.count_rows(model) == _BULK_ROWS

        started = time.perf_counter()
        summary = await ledger.repository.query(
            TokenUsageQuery(start=_ANCHOR - timedelta(hours=1), end=_ANCHOR + timedelta(hours=1), model=model)
        )
        elapsed = time.perf_counter() - started

        assert summary.totals.calls == _BULK_ROWS
        assert elapsed < _QUERY_BUDGET_SECONDS, f"聚合耗时 {elapsed * 1000:.1f}ms 超过 {_QUERY_BUDGET_SECONDS * 1000:.0f}ms"


class TestTokenUsageLedgerMigration:
    """迁移 019 在 head 链上（表、索引与约束——alembic 与 create_all 两条建表路径下均成立）。"""

    async def test_table_index_and_check_constraints(self, ledger: _LedgerHarness) -> None:
        """token_usage_log 表存在、occurred_at 索引在位、列与具名约束同 ORM 模型。"""
        from sqlalchemy import CheckConstraint, Table

        from src.infrastructure.storage.postgresql.models.token_usage import TokenUsageLogModel

        table = TokenUsageLogModel.__table__
        assert isinstance(table, Table), "ORM 模型 __table__ 恒为 Table（类型收窄）"
        expected_checks = {str(constraint.name) for constraint in table.constraints if isinstance(constraint, CheckConstraint)}
        async with ledger.engine.connect() as connection:
            exists = await connection.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'token_usage_log')"
                )
            )
            columns = {
                row[0]
                for row in (
                    await connection.execute(
                        text("SELECT column_name FROM information_schema.columns WHERE table_name = 'token_usage_log'")
                    )
                ).all()
            }
            indexes = {
                row[0]
                for row in (
                    await connection.execute(text("SELECT indexname FROM pg_indexes WHERE tablename = 'token_usage_log'"))
                ).all()
            }
            constraints = {
                row[0]
                for row in (
                    await connection.execute(
                        text("SELECT conname FROM pg_constraint WHERE conrelid = 'token_usage_log'::regclass")
                    )
                ).all()
            }

        assert exists is True
        assert columns == set(table.columns.keys()), f"列集漂移: {columns ^ set(table.columns.keys())}"
        assert "ix_token_usage_log_occurred_at" in indexes
        assert expected_checks <= constraints, f"缺约束: {expected_checks - constraints}"
        assert "token_usage_log_pkey" in constraints

    def test_migration_file_revision_chain(self) -> None:
        """迁移文件 019 存在、revision 链 019 → 018（只增 migration 红线）。"""
        migration = _MIGRATION_FILE
        assert migration.is_file(), f"migration 缺失: {migration}"
        source = migration.read_text(encoding="utf-8")
        assert 'revision = "019"' in source
        assert 'down_revision = "018"' in source
        assert "token_usage_log" in source

    def test_migration_declares_the_same_named_objects_as_the_model(self) -> None:
        """迁移与模型同源：模型的每条具名 CHECK 与 occurred_at 索引都在迁移文件里声明.

        静态断言补足「数据库已建表后改坏迁移文件」的判别空白——库内约束断言只在建表当时生效。
        """
        from sqlalchemy import CheckConstraint, Table

        from src.infrastructure.storage.postgresql.models.token_usage import TokenUsageLogModel

        source = _MIGRATION_FILE.read_text(encoding="utf-8")
        table = TokenUsageLogModel.__table__
        assert isinstance(table, Table), "ORM 模型 __table__ 恒为 Table（类型收窄）"
        model_checks = {str(constraint.name) for constraint in table.constraints if isinstance(constraint, CheckConstraint)}
        missing = sorted(name for name in model_checks if f'"{name}"' not in source)
        assert not missing, f"迁移文件缺模型声明的具名 CHECK: {missing}"
        assert 'op.create_index("ix_token_usage_log_occurred_at"' in source, "迁移的 upgrade 须创建 occurred_at 索引"
        assert 'op.drop_index("ix_token_usage_log_occurred_at"' in source, "迁移的 downgrade 须对称删索引"


class TestUsageRecorderChainIntegration:
    """记录器 → 账本 → 既有 metrics 计数器的整链（真实 PG + 工厂装配的真实记录器 + 真实 metrics 端口）。"""

    async def test_recorder_writes_ledger_row_and_prometheus_counters(self, ledger: _LedgerHarness) -> None:
        """手工构造的 LLMResponse 经真实记录器：账本落一行，Token 与成本计数器同步增加."""
        from prometheus_client import REGISTRY

        from src.domain.ports.llm_client import LLMConfig, LLMResponse
        from src.domain.ports.resolver import get_resolver
        from src.domain.value_objects.token_consumption import TokenConsumption

        model = ledger.model()  # acc- 前缀的模型名不在云端集合 → local
        recorder = ledger.chain_recorder()
        labels = {"model": model, "route_type": "local"}
        prompt_before = REGISTRY.get_sample_value("sisys_token_prompt_total", labels) or 0.0
        completion_before = REGISTRY.get_sample_value("sisys_token_completion_total", labels) or 0.0
        cost_before = REGISTRY.get_sample_value("sisys_cost_model_cny_total", labels) or 0.0
        response = LLMResponse(
            content="ok", finish_reason="stop", usage={"prompt_tokens": 100, "completion_tokens": 50}, model=model
        )
        config = LLMConfig(
            api_type="openai",
            model=model,
            endpoint="http://localhost:8000",
            api_key="",
            temperature=0.7,
            max_tokens=16,
            timeout=30.0,
        )
        expected_cost = get_resolver().resolve("cost_calculator").calculate(TokenConsumption(100, 50), "local", model)

        await recorder.record(response, config, call_kind="generate", duration_seconds=0.25)

        assert await ledger.count_rows(model) == 1
        assert (REGISTRY.get_sample_value("sisys_token_prompt_total", labels) or 0.0) - prompt_before == 100.0
        assert (REGISTRY.get_sample_value("sisys_token_completion_total", labels) or 0.0) - completion_before == 50.0
        assert (REGISTRY.get_sample_value("sisys_cost_model_cny_total", labels) or 0.0) - cost_before == pytest.approx(
            expected_cost
        )

    async def test_ledger_row_carries_the_recorded_shape(self, ledger: _LedgerHarness) -> None:
        """账本行可追溯：模型、路由、调用类型、耗时与成本逐列等于写入量."""
        from src.domain.ports.llm_client import LLMConfig, LLMResponse

        model = ledger.model()
        recorder = ledger.chain_recorder()
        response = LLMResponse(content="ok", usage={"prompt_tokens": 8, "completion_tokens": 4}, model=model)
        config = LLMConfig(
            api_type="openai", model=model, endpoint="http://localhost:8000", api_key="", max_tokens=16, timeout=30.0
        )

        await recorder.record(response, config, call_kind="structured_generate", duration_seconds=2.5)

        async with ledger.engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT model, route_type, call_kind, prompt_tokens, completion_tokens, total_tokens, latency_ms "
                        "FROM token_usage_log WHERE model = :model"
                    ),
                    {"model": model},
                )
            ).one()
        assert tuple(row) == (model, "local", "structured_generate", 8, 4, 12, 2500)
