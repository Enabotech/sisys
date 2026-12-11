"""Story 7-4 — 健康度仪表盘集成测试（真实服务）。

检索打点真实链：经组合根装配的 ``layered_retrieval_service`` 在真实 Qdrant 与 embedding 下执行一次检索后，
``retrieval.layered`` 样本数恰 +1、``retrieval.hybrid`` 至少 +1；``/api/v1/system/metrics`` 文本含
``sisys_operation_duration_seconds_bucket`` 与 ``_count``（直方图经默认 REGISTRY 自动出现在指标端点）。

文件级显式 pytestmark：集成目录按文件名关键词自动打服务标记，``health_dashboard`` 不命中。本文件按测试类
分段并按类加挂外部服务 marker（避免错挂整文件 marker 误过滤纯 PG/Redis 用例）；同组串行防断链与计时互相干扰。

真实服务纪律：不用替身；HTTP 面用 ``httpx.AsyncClient`` + ``ASGITransport``（对端地址直设）。单 loop 纪律：
文件级共享事件循环——各连接池绑定恒定同一循环；夹具 setup/teardown 双清 resolver 缓存，双清前在共享循环上
依次关闭四个连接管理器并 dispose PG 引擎（被驱逐的池不随驱逐显式关闭）。

events 段读面（Task 5C，真实 PG）：组合根装配的 ``outbox_repo`` 与 ``dead_letter_queue`` 恒注入 session_factory——
三个运维读不并入请求事务（未提交行不可见；以手写哨兵请求 session 证明「零调用」——不引用替身库、不替换任何行为）；
已提交的待发布行与死信行读数可见；空库（表缺失）与未监听端口两种失败形态包装 StorageError；迁移 020
在位。读面读的是共享库的已提交数据——不对共享表断言精确增量：增量一律取「不少于」并以本用例独有的事件 ID
定位条目（清理按事件 ID 精确定向删除）。

全量装配下的性能与并发（Task 10）：20 路并发全部 2xx 且连接无泄漏（PG 池检出回基线、Redis 池可取满）；预热 5 次、
串行采样 50 次的 P95 小于 500ms × 并行因子（需六个组件可达——动态跳过）；单次构建对 PostgreSQL 的业务查询恰 4 次
（SQLAlchemy 的 ``before_cursor_execute`` 事件钩子计数——挂在 ``engine.sync_engine`` 上，天然覆盖全部独立短会话）；
三类断链的段降级与状态推导；黑洞型 PostgreSQL（进程内只接受不响应的监听器——代码审查 Round 1）下数据段读取
被段预算判降级、构建在预算内返回且连接无泄漏；经网关的 401 / 403 / 200。

Run with:
    poetry run pytest tests/integration/test_integration_health_dashboard.py -v
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import socket
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import URL, text
from sqlalchemy import event as sa_event
from sqlalchemy.exc import IntegrityError, ProgrammingError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema

from src.domain.events.base import DomainEvent
from src.domain.exceptions import StorageError
from src.domain.ports.latency_metrics import LatencyOperations
from src.domain.ports.resolver import get_resolver
from src.infrastructure.storage.postgresql.session_context import reset_session, session_context, set_session
from tests.environments import get_test_env

pytestmark = [
    pytest.mark.database,
    pytest.mark.redis,
    pytest.mark.xdist_group("health-dashboard-integration"),
]

_METRICS_PATH = "/api/v1/system/metrics"
#: Agent 状态 TTL（秒）——save 的下限是 60 秒
_AGENT_STATE_TTL_SECONDS = 3600
# 内网样本地址（10.255.0.0/16——指标端点白名单放行）
_INTRANET_PEER = "10.255.42.7"
_LATENCY_OPERATIONS = (LatencyOperations.LAYERED_RETRIEVAL, LatencyOperations.HYBRID_RETRIEVAL)

# ===================================================================
# Event loop & environment
# ===================================================================

_SHARED_LOOP: asyncio.AbstractEventLoop | None = None


def _shared_loop() -> asyncio.AbstractEventLoop:
    """文件级共享事件循环（全用例单 loop——各连接池绑定恒定同一循环）."""
    global _SHARED_LOOP
    if _SHARED_LOOP is None or _SHARED_LOOP.is_closed():
        _SHARED_LOOP = asyncio.new_event_loop()
        asyncio.set_event_loop(_SHARED_LOOP)
    return _SHARED_LOOP


def _tcp_reachable(host: str, port: int, timeout: float = 1.5) -> bool:
    """TCP 探活（仅握手——环境门控）."""
    probe = socket.socket()
    probe.settimeout(timeout)
    try:
        probe.connect((host, int(port)))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def _require_services() -> None:
    """PG + Redis 双探测（不可达 pytest.skip——环境门控动态形态）."""
    env = get_test_env()
    for host, port, name in ((env.postgres.host, env.postgres.port, "PostgreSQL"), (env.redis.host, env.redis.port, "Redis")):
        if not _tcp_reachable(host, int(port)):
            pytest.skip(f"{name} not available at {host}:{port}")


def _require_retrieval_services() -> None:
    """Qdrant 与 embedding 端点探测（任一不可达 pytest.skip——空 URL 判为不可达）."""
    from src.infrastructure.config.embedding import EmbeddingConfig

    env = get_test_env()
    if not _tcp_reachable(env.qdrant.host, int(env.qdrant.port), timeout=3.0):
        pytest.skip(f"Qdrant not available at {env.qdrant.host}:{env.qdrant.port}")
    embedding_url = EmbeddingConfig.from_env().api_url
    parsed = urlparse(embedding_url) if embedding_url else None
    if parsed is None or not parsed.hostname:
        pytest.skip(f"Embedding API not available at {embedding_url!r}")
    if not _tcp_reachable(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), timeout=3.0):
        pytest.skip(f"Embedding API not available at {embedding_url}")


async def _close_connection_pools() -> None:
    """在共享循环上依次关闭四个连接管理器与 PG 引擎（各动作互不阻断）."""
    resolver = get_resolver()
    for name in (
        "redis_connection_manager",
        "postgresql_connection_manager",
        "qdrant_connection_manager",
        "neo4j_connection_manager",
    ):
        manager = resolver._instances.get(name)
        if manager is None:
            continue
        try:
            await manager.close()
        except Exception:
            pass
    engine = resolver._instances.get("postgresql_async_engine")
    if engine is not None:
        try:
            await engine.dispose()
        except Exception:
            pass


def _clear_resolver_caches() -> None:
    """双清 resolver SINGLETON/SCOPED 缓存——先在共享循环上关闭连接池."""
    loop = _shared_loop()
    resolver = get_resolver()
    try:
        loop.run_until_complete(_close_connection_pools())
    finally:
        resolver.clear_singleton()
        resolver.clear_scoped()


@pytest.fixture
def dashboard_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """真实链环境：探活 → 双清 → 登记面；teardown 依次「还原环境变量 → 双清 → 登记的清理 → 再双清」.

    清理动作是协程函数，按登记的逆序在共享循环上执行。还原与双清先于清理：断链用例改写了服务地址，
    清理须在可达配置下重建单例后执行；清理之后再双清，丢弃清理期间重建的实例。
    """
    _require_services()
    _clear_resolver_caches()
    state: dict[str, Any] = {"cleanup": []}
    yield state
    monkeypatch.undo()
    _clear_resolver_caches()
    failures: list[str] = []
    for action in reversed(state["cleanup"]):
        try:
            _shared_loop().run_until_complete(action())
        except Exception as error:
            failures.append(f"{getattr(action, '__name__', 'cleanup')}: {error!r}")
    _clear_resolver_caches()
    if failures:
        raise AssertionError(f"teardown 定向清理失效（测试自包含被破坏）: {failures}")


def _register_cleanup(state: dict[str, Any], action: Any) -> None:
    """登记一个清理协程函数（登记先于断言——断言失败也执行）."""
    state["cleanup"].append(action)


def _sample_counts() -> dict[str, int]:
    """两个检索操作在窗口内的样本数（经组合根装配的 latency_metrics 实例读取）."""
    latency = get_resolver().resolve("latency_metrics")
    return {operation: latency.snapshot(operation).sample_count for operation in _LATENCY_OPERATIONS}


async def _fetch_metrics() -> Response:
    """内网来源 GET /api/v1/system/metrics（全量装配，共享循环）."""
    from src.entrypoints.api_app import create_app

    async with AsyncClient(
        transport=ASGITransport(app=create_app(), client=(_INTRANET_PEER, 40000)),
        base_url="http://dashboard-integration",
    ) as client:
        return await client.get(_METRICS_PATH)


# ===================================================================
# 检索打点真实链（Task 2C）
# ===================================================================


async def _retrieval_latency_scenario(state: dict[str, Any]) -> None:
    """自包含场景：建测试 Collection → 写入一条 Parent 样本 → 一次 L3 检索 → 断言两操作样本数递增."""
    from src.infrastructure.config.embedding import EmbeddingConfig
    from src.infrastructure.config.qdrant import QdrantConfig
    from src.infrastructure.external_services.embedding.embedding_api_client import EmbeddingAPIClient
    from src.infrastructure.storage.qdrant.collection_manager import QdrantCollectionManager
    from src.infrastructure.storage.qdrant.models import VectorPoint
    from src.infrastructure.storage.qdrant.qdrant_manager import QdrantManager
    from src.infrastructure.storage.qdrant.vector_storage import QdrantVectorStorage

    env = get_test_env()
    manager = QdrantManager(QdrantConfig(host=env.qdrant.host, port=env.qdrant.port, timeout=30.0))
    _register_cleanup(state, manager.close)
    collection_manager = QdrantCollectionManager(manager.get_client())
    storage = QdrantVectorStorage(manager.get_client())
    collection = f"dash_latency_{uuid4().hex[:8]}"
    await collection_manager.create_collection(name=collection, vector_size=1024, distance="Cosine")
    _register_cleanup(state, lambda: collection_manager.delete_collection(collection))

    text = "健康度仪表盘检索延迟集成样本"
    embed = EmbeddingAPIClient(EmbeddingConfig.from_env())
    vectors = await embed.embed_documents([text])
    await storage.upsert_points(
        collection,
        [VectorPoint(id="doc_0", vector=vectors[0], payload={"text": text, "index_level": "parent"})],
    )
    await embed.close()

    before = _sample_counts()
    service = get_resolver().resolve("layered_retrieval_service")
    await service.search_top_down(query_text="健康度仪表盘检索延迟", target_level="L3", collection=collection)
    after = _sample_counts()

    layered, hybrid = LatencyOperations.LAYERED_RETRIEVAL, LatencyOperations.HYBRID_RETRIEVAL
    assert after[layered] - before[layered] == 1, f"retrieval.layered 样本数应恰 +1: {before} -> {after}"
    assert after[hybrid] - before[hybrid] >= 1, f"retrieval.hybrid 样本数应至少 +1: {before} -> {after}"


@pytest.mark.qdrant
class TestRetrievalLatencyIntegration:
    """检索打点真实链（AC-5 的接线证据——真实 Qdrant 与 embedding，不经旁路）。"""

    def test_real_retrieval_records_latency_samples(self, dashboard_env: dict[str, Any]) -> None:
        """一次真实 L3 检索后：retrieval.layered 恰 +1、retrieval.hybrid 至少 +1."""
        _require_retrieval_services()
        _shared_loop().run_until_complete(_retrieval_latency_scenario(dashboard_env))

    def test_metrics_endpoint_exposes_duration_histogram(self, dashboard_env: dict[str, Any]) -> None:
        """/api/v1/system/metrics 文本含 sisys_operation_duration_seconds 的 _bucket 与 _count 序列."""

        async def _record_one_sample() -> None:
            get_resolver().resolve("latency_metrics").record(LatencyOperations.LAYERED_RETRIEVAL, 0.001)

        _shared_loop().run_until_complete(_record_one_sample())
        response = _shared_loop().run_until_complete(_fetch_metrics())
        assert response.status_code == 200, response.text
        assert "sisys_operation_duration_seconds_bucket" in response.text
        assert "sisys_operation_duration_seconds_count" in response.text


# ===================================================================
# 组件探测真实服务（Task 4B）
# ===================================================================


def _require_six_components() -> None:
    """六个组件 TCP 探活（任一不可达 pytest.skip——需六个服务全部可达）."""
    env = get_test_env()
    endpoints = (
        (env.postgres.host, env.postgres.port, "PostgreSQL"),
        (env.redis.host, env.redis.port, "Redis"),
        (env.qdrant.host, env.qdrant.port, "Qdrant"),
        (
            env.minio.endpoint.rpartition(":")[0] or env.minio.endpoint,
            int(env.minio.endpoint.rpartition(":")[2] or 9000),
            "MinIO",
        ),
        (env.neo4j.host, env.neo4j.bolt_port, "Neo4j"),
        (env.rabbitmq.host, env.rabbitmq.port, "RabbitMQ"),
    )
    for host, port, name in endpoints:
        if not _tcp_reachable(host, int(port), timeout=3.0):
            pytest.skip(f"{name} not available at {host}:{port}")


@pytest.mark.qdrant
@pytest.mark.minio
@pytest.mark.neo4j
class TestComponentProbesIntegration:
    """六探测对真实服务（六服务可达时全 healthy；Neo4j 指向断端口后 unhealthy）。"""

    def test_six_probes_are_healthy_on_real_services(self, dashboard_env: dict[str, Any]) -> None:
        """经组合根装配的六探测：顺序与关键性同 COMPONENTS，真实服务上全部 healthy 且耗时非负."""
        from src.domain.value_objects.component_health import COMPONENTS
        from src.domain.value_objects.health_status import HealthStatus

        _require_six_components()

        async def _probe_all() -> list[Any]:
            probes = get_resolver().resolve("component_health_probes")
            return [await probe.probe() for probe in probes]

        results = _shared_loop().run_until_complete(_probe_all())
        assert [(result.name, result.critical) for result in results] == [(spec.name, spec.critical) for spec in COMPONENTS]
        for result in results:
            assert result.status == HealthStatus.HEALTHY, result
            assert result.latency_ms is not None and result.latency_ms >= 0, result
            assert result.detail is None, result

    def test_unreachable_neo4j_reports_check_failed(
        self, dashboard_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Neo4j 指向未监听端口：连接管理器返回 False → unhealthy + check_failed（其余组件照常）。"""
        from src.domain.value_objects.component_health import COMPONENTS
        from src.domain.value_objects.health_status import HealthStatus

        _require_six_components()
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
        probe.close()
        monkeypatch.setenv("NEO4J_HOST", "127.0.0.1")
        monkeypatch.setenv("NEO4J_BOLT_PORT", str(closed_port))
        _clear_resolver_caches()

        async def _probe_neo4j() -> Any:
            probes = get_resolver().resolve("component_health_probes")
            neo4j_probe = probes[4]
            assert neo4j_probe.component is next(spec for spec in COMPONENTS if spec.name == "neo4j")
            return await neo4j_probe.probe()

        result = _shared_loop().run_until_complete(_probe_neo4j())
        assert result.status == HealthStatus.UNHEALTHY
        assert result.detail == "check_failed"


# ===================================================================
# Agent 枚举真实 Redis（Task 5A）
# ===================================================================


async def _delete_redis_keys(keys: list[str]) -> None:
    """按精确键名删除（共享循环上的直连客户端——禁模式删除）."""
    import redis.asyncio as redis

    env = get_test_env()
    async with redis.Redis(
        host=env.redis.host, port=int(env.redis.port), password=env.redis.password or None, decode_responses=True
    ) as client:
        if keys:
            await client.delete(*keys)


class TestAgentEnumerationIntegration:
    """AgentRepository.list_all 真实 Redis：写入后可枚举；键过期后不再出现。"""

    def test_list_all_returns_saved_agents_and_skips_expired_keys(self, dashboard_env: dict[str, Any]) -> None:
        """三个真实 Agent（running / waiting / failed）保存后在枚举结果中；EXPIRE 1 秒的键等待后消失."""
        from datetime import UTC, datetime

        import redis.asyncio as redis

        from src.domain.entities.agent import Agent, AgentRole, AgentStatus
        from src.infrastructure.storage.redis.key_builder import build_key

        async def _scenario() -> None:
            repository = get_resolver().resolve("agent_repository")
            agents = [
                Agent(
                    agent_id=uuid4(),
                    role=AgentRole.CEO,
                    name=f"dash-agent-{uuid4().hex[:8]}",
                    status=status,
                    failure_reason="集成构造的失败原因" if status == AgentStatus.FAILED else "",
                    updated_at=datetime.now(UTC),
                )
                for status in (AgentStatus.RUNNING, AgentStatus.WAITING, AgentStatus.FAILED)
            ]
            for agent in agents:
                await repository.save(agent, ttl=_AGENT_STATE_TTL_SECONDS)
            expiring = Agent(
                agent_id=uuid4(), role=AgentRole.CFO, name=f"dash-agent-{uuid4().hex[:8]}", status=AgentStatus.IDLE
            )
            await repository.save(expiring, ttl=_AGENT_STATE_TTL_SECONDS)
            keys = [build_key("agent", str(agent.agent_id)) for agent in (*agents, expiring)]
            _register_cleanup(dashboard_env, lambda: _delete_redis_keys(keys))

            env = get_test_env()
            async with redis.Redis(
                host=env.redis.host, port=int(env.redis.port), password=env.redis.password or None, decode_responses=True
            ) as client:
                # save 的 TTL 下限是 60 秒——以裸客户端把该键 TTL 缩到 1 秒模拟过期
                await client.expire(build_key("agent", str(expiring.agent_id)), 1)
            await asyncio.sleep(1.1)

            listed = await repository.list_all()
            listed_ids = {str(agent.agent_id) for agent in listed}

            assert {str(agent.agent_id) for agent in agents} <= listed_ids
            assert str(expiring.agent_id) not in listed_ids
            # 按本用例的 agent_id 定位——共享键空间里可有其他场景写入的 failed Agent（验收文件与本组可并行）
            failed = next(agent for agent in listed if agent.agent_id == agents[2].agent_id)
            assert failed.status is AgentStatus.FAILED and failed.failure_reason == "集成构造的失败原因"

        _shared_loop().run_until_complete(_scenario())


# ===================================================================
# events 段读面真实 PG（Task 5C）
# ===================================================================

#: 迁移 020 文件路径（只增 migration 红线——已合入禁改）
_DLQ_MIGRATION_FILE = Path(__file__).resolve().parents[2] / "deploy/postgresql/alembic/versions/020_dead_letter_queue.py"
#: 钉在 2001 年的待发布行——早于共享库里任何存量行，是「最老待发布时间」断言的确定性锚
_BACKLOG_ANCHOR = datetime(2001, 1, 1, tzinfo=UTC)


def _backlog_event(at: datetime) -> DomainEvent:
    """构造一条事件（发件箱行的 created_at 取事件时间戳——PG 适配器口径）."""
    return DomainEvent(
        event_id=uuid4(),
        event_type="DashboardBacklogEvent",
        timestamp=at,
        source="dashboard-integration",
        payload={},
    )


def _postgres_url(database: str, host: str | None = None, port: int | None = None) -> URL:
    """测试库（或指定库与地址）的 asyncpg 连接地址（URL.create——凭据不做手工转义）."""
    env = get_test_env()
    return URL.create(
        "postgresql+asyncpg",
        username=env.postgres.username,
        password=env.postgres.password,
        host=host or env.postgres.host,
        port=port or int(env.postgres.port),
        database=database,
    )


def _targeted_delete(statement: str, event_ids: list[UUID]) -> Callable[[], Awaitable[None]]:
    """构造按事件 ID 精确定向删除的清理协程函数（不做全表删除）."""

    async def _run() -> None:
        async with get_resolver().resolve("session_factory").begin() as session:
            await session.execute(text(statement), {"ids": event_ids})

    return _run


async def _scalar_int(statement: str, params: dict[str, Any]) -> int:
    """标量查询助手——以本用例独有的事件 ID 定向计数（不对共享表做全局精确计数）."""
    async with get_resolver().resolve("session_factory")() as session:
        return int(await session.scalar(text(statement), params))


async def _create_empty_database(name: str) -> None:
    """创建空库（无表——SQL 级错误形态的载体；无建库权限时 pytest.skip）."""
    admin = create_async_engine(_postgres_url(get_test_env().postgres.database), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{name}"'))
    except ProgrammingError as error:
        pytest.skip(f"当前数据库账号无建库权限，跳过 SQL 级错误形态验证: {error}")
    finally:
        await admin.dispose()


async def _drop_database(name: str) -> None:
    """删除临时库（用例自包含的收尾动作）."""
    admin = create_async_engine(_postgres_url(get_test_env().postgres.database), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
    finally:
        await admin.dispose()


async def _reads_bypass_request_transaction() -> None:
    """请求事务内未提交的待发布行对两个读面不可见；回滚后读数回到原值."""
    factory = get_resolver().resolve("session_factory")
    repository = get_resolver().resolve("outbox_repo")
    before = await repository.oldest_pending_at()
    uncommitted = _backlog_event(_BACKLOG_ANCHOR)

    async with factory() as request_session:
        token = set_session(request_session)
        try:
            # save 优先请求 session（写路径语义不变）——行停留在未提交的请求事务内
            await repository.save(uncommitted)
        finally:
            reset_session(token)
        visible_in_transaction = await request_session.scalar(
            text("SELECT count(*) FROM event_outbox WHERE event_id = :event_id"), {"event_id": uncommitted.event_id}
        )
        assert visible_in_transaction == 1, "前置：未提交行应在请求事务内可见"
        counts_during = await repository.count_by_status()
        oldest_during = await repository.oldest_pending_at()
        assert oldest_during != uncommitted.timestamp, "读面并入了请求事务（看见了未提交的最老待发布行）"
        assert oldest_during == before, f"读面读数应与请求事务外一致: {oldest_during} != {before}"
        await request_session.rollback()

    assert await repository.oldest_pending_at() == before
    assert counts_during == await repository.count_by_status(), "回滚后的计数应与请求事务期间的读数一致"


class _UntouchedSession:
    """手写哨兵请求 session（集成测试不引用替身库）：任何成员取值都返回「记账即抛错」的可调用."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Callable[..., Any]:
        def _forbidden(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(name)
            raise AssertionError(f"读面触碰了请求 session: {name}")

        return _forbidden


async def _sentinel_request_session() -> dict[str, Any]:
    """预置手写哨兵请求 session 后依次调用三个读面（哨兵只证明「零调用」，不替换任何行为）."""
    sentinel = _UntouchedSession()
    token = set_session(cast(AsyncSession, sentinel))
    try:
        repository = get_resolver().resolve("outbox_repo")
        queue = get_resolver().resolve("dead_letter_queue")
        counts = await repository.count_by_status()
        oldest = await repository.oldest_pending_at()
        pending = await queue.count_pending()
    finally:
        reset_session(token)
    assert sentinel.calls == [], f"读面触碰了请求 session: {sentinel.calls!r}"
    return {"counts": counts, "oldest": oldest, "pending": pending}


async def _committed_backlog_rows(state: dict[str, Any]) -> None:
    """后台路径提交的两条待发布行：pending 计数不少于 +2（本用例两行可定位且均为 pending），最老待发布时间是本用例的锚.

    共享表的增量断言取「不少于」——并行回归下其他 worker 会并发写入或清理发件箱行，精确增量会偶红。
    """
    repository = get_resolver().resolve("outbox_repo")
    older = _backlog_event(_BACKLOG_ANCHOR)
    newer = _backlog_event(_BACKLOG_ANCHOR + timedelta(minutes=5))
    event_ids = [older.event_id, newer.event_id]
    _register_cleanup(state, _targeted_delete("DELETE FROM event_outbox WHERE event_id = ANY(:ids)", event_ids))

    before = await repository.count_by_status()
    for event in (newer, older):
        # 无请求 session → 经注入的工厂走独立会话提交（后台/CLI 写路径）
        await repository.save(event)
    after = await repository.count_by_status()
    own_pending = await _scalar_int(
        "SELECT count(*) FROM event_outbox WHERE event_id = ANY(:ids) AND status = 'pending'", {"ids": event_ids}
    )

    assert own_pending == 2, "本用例提交的两行应已落库且均为 pending"
    assert after.get("pending", 0) - before.get("pending", 0) >= 2, f"pending 增量应不少于 2: {before} -> {after}"
    assert await repository.oldest_pending_at() == _BACKLOG_ANCHOR, "最老待发布时间应为本用例钉在 2001 年的行"


async def _dead_letter_rows(state: dict[str, Any]) -> None:
    """入队两条死信后 count_pending 不少于 +2；其中一条被处理后本用例只剩 1 条 pending（只数 pending）；条目可经既有读方法定位.

    共享表的增量断言取「不少于」——并行回归下其他 worker 会并发入队或处置死信，精确增量会偶红。
    """
    factory = get_resolver().resolve("session_factory")
    queue = get_resolver().resolve("dead_letter_queue")
    events = [_backlog_event(_BACKLOG_ANCHOR + timedelta(minutes=index)) for index in range(2)]
    event_ids = [event.event_id for event in events]
    _register_cleanup(state, _targeted_delete("DELETE FROM dead_letter_queue WHERE event_id = ANY(:ids)", event_ids))

    before = await queue.count_pending()
    async with session_context(factory):
        for event in events:
            # 写侧仍取请求 session（消费基建归专项）——在独立会话上下文内入队
            await queue.enqueue(event, "dashboard-integration")
    after_enqueue = await queue.count_pending()
    assert after_enqueue - before >= 2, f"入队后待处理死信应不少于 +2: {before} -> {after_enqueue}"

    async with session_context(factory):
        entries = await queue.get_by_status("pending", limit=1000)
        own_entries = [entry for entry in entries if entry.event_id in set(event_ids)]
        assert len(own_entries) == 2, "入队的死信应可经 get_by_status 定位"
        await queue.mark_action_taken(own_entries[0].id, "dashboard-integration-processed")
        own_pending_after = [
            entry for entry in await queue.get_by_status("pending", limit=1000) if entry.event_id in set(event_ids)
        ]
    assert len(own_pending_after) == 1, "本用例一条被处置后应只剩 1 条 pending（只数 pending）"
    assert await queue.count_pending() - before >= 1, f"处置一条后待处理死信应不少于 +1: 基线 {before}"


async def _failure_shapes(state: dict[str, Any]) -> None:
    """两种失败形态均包装 StorageError 且 cause 链保留：空库（表缺失）与未监听端口（连接被拒）."""
    from src.infrastructure.messaging.outbox.outbox_repository import PostgreSQLOutboxRepository
    from src.infrastructure.messaging.outbox.postgres_dead_letter_queue import PostgresDeadLetterQueue

    database = f"sisys_dlq_probe_{uuid4().hex[:8]}"
    await _create_empty_database(database)
    _register_cleanup(state, lambda: _drop_database(database))
    empty_engine = create_async_engine(_postgres_url(database))
    _register_cleanup(state, empty_engine.dispose)  # 登记在删库之后 → 先 dispose 再删库（逆序执行）

    outbox = PostgreSQLOutboxRepository(session_factory=async_sessionmaker(empty_engine))
    queue = PostgresDeadLetterQueue(session_factory=async_sessionmaker(empty_engine))
    for read in (outbox.count_by_status, outbox.oldest_pending_at, queue.count_pending):
        with pytest.raises(StorageError) as sql_level:
            await read()
        assert isinstance(sql_level.value.cause, SQLAlchemyError), type(sql_level.value.cause).__name__

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()
    refused_engine = create_async_engine(_postgres_url(get_test_env().postgres.database, host="127.0.0.1", port=closed_port))
    _register_cleanup(state, refused_engine.dispose)
    refused_outbox = PostgreSQLOutboxRepository(session_factory=async_sessionmaker(refused_engine))
    refused_queue = PostgresDeadLetterQueue(session_factory=async_sessionmaker(refused_engine))
    for read in (refused_outbox.count_by_status, refused_outbox.oldest_pending_at, refused_queue.count_pending):
        with pytest.raises(StorageError) as refused:
            await read()
        assert refused.value.code == "EXCEPTION_103"


async def _dead_letter_table_shape() -> dict[str, Any]:
    """读取 dead_letter_queue 表的库内形态（列、索引、约束）."""
    from sqlalchemy import CheckConstraint, Table

    from src.infrastructure.storage.postgresql.models import DeadLetterQueueModel

    table = DeadLetterQueueModel.__table__
    assert isinstance(table, Table), "ORM 模型 __table__ 恒为 Table（类型收窄）"
    expected_checks = {str(item.name) for item in table.constraints if isinstance(item, CheckConstraint)}
    engine = create_async_engine(_postgres_url(get_test_env().postgres.database))
    try:
        async with engine.connect() as connection:
            exists = await connection.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'dead_letter_queue')"
                )
            )
            columns = {
                row[0]
                for row in (
                    await connection.execute(
                        text("SELECT column_name FROM information_schema.columns WHERE table_name = 'dead_letter_queue'")
                    )
                ).all()
            }
            indexes = {
                row[0]
                for row in (
                    await connection.execute(text("SELECT indexname FROM pg_indexes WHERE tablename = 'dead_letter_queue'"))
                ).all()
            }
            constraints = {
                row[0]
                for row in (
                    await connection.execute(
                        text("SELECT conname FROM pg_constraint WHERE conrelid = 'dead_letter_queue'::regclass")
                    )
                ).all()
            }
    finally:
        await engine.dispose()
    return {
        "columns": set(table.columns.keys()),
        "expected_checks": expected_checks,
        "exists": exists,
        "actual_columns": columns,
        "indexes": indexes,
        "constraints": constraints,
    }


async def _drop_schema(name: str) -> None:
    """删除本用例自建的临时 schema（级联删除其中由 create_all 建出的表）."""
    admin = create_async_engine(_postgres_url(get_test_env().postgres.database), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{name}" CASCADE'))
    finally:
        await admin.dispose()


async def _create_all_fallback_shape(state: dict[str, Any]) -> dict[str, set[str]]:
    """在临时 schema 上以共享模型包的 create_all 建出死信表（验收环境迁移失败时的兜底路径）并读取其形态.

    只建死信表：存量模型的固定名 RLS 策略在全库内唯一，整包建到临时 schema 会与之冲突（与本用例无关）。
    """
    from sqlalchemy.schema import Table

    from src.infrastructure.storage.postgresql.models import Base, DeadLetterQueueModel

    table = DeadLetterQueueModel.__table__
    assert isinstance(table, Table), "ORM 模型 __table__ 恒为 Table（类型收窄）"

    schema = f"dash_dlq_{uuid4().hex[:8]}"
    _register_cleanup(state, lambda: _drop_schema(schema))
    engine = create_async_engine(_postgres_url(get_test_env().postgres.database), isolation_level="AUTOCOMMIT")
    _register_cleanup(state, engine.dispose)  # 逆序执行：先 dispose 再删 schema
    async with engine.connect() as connection:
        await connection.execute(CreateSchema(schema))
        # 默认 schema（None）整体映射到临时 schema——create_all 只在临时 schema 内建表
        await connection.execution_options(schema_translate_map={None: schema})
        await connection.run_sync(lambda sync_connection: Base.metadata.create_all(sync_connection, tables=[table]))
        constraints = {
            row[0]
            for row in (
                await connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = (quote_ident(:schema) || '.dead_letter_queue')::regclass"
                    ),
                    {"schema": schema},
                )
            ).all()
        }
        indexes = {
            row[0]
            for row in (
                await connection.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = :schema AND tablename = 'dead_letter_queue'"),
                    {"schema": schema},
                )
            ).all()
        }
    return {"constraints": constraints, "indexes": indexes}


async def _status_check_rejects_unknown_value() -> None:
    """状态值域 CHECK 生效：未知状态值的插入被数据库拒绝（单事务，异常即回滚，不留数据）."""
    from src.infrastructure.storage.postgresql.models import DeadLetterQueueModel

    factory = get_resolver().resolve("session_factory")
    with pytest.raises(IntegrityError):
        async with factory.begin() as session:
            session.add(
                DeadLetterQueueModel(
                    id=uuid4(), event_id=uuid4(), event_type="DashboardBacklogEvent", payload={}, status="bogus"
                )
            )
            await session.flush()


class TestEventsSectionReadFacesIntegration:
    """events 段三个读面对真实 PG（组合根装配的实例恒注入 session_factory——读面工厂优先）。"""

    def test_reads_bypass_the_request_transaction(self, dashboard_env: dict[str, Any]) -> None:
        """请求事务内未提交的待发布行对读面不可见，回滚后读数不变."""
        _shared_loop().run_until_complete(_reads_bypass_request_transaction())

    def test_reads_never_touch_the_request_session(self, dashboard_env: dict[str, Any]) -> None:
        """预置哨兵请求 session 后三个读面对它零调用（通道证明；读数形态同时校验）."""
        readings = _shared_loop().run_until_complete(_sentinel_request_session())
        assert isinstance(readings["counts"], dict)
        assert isinstance(readings["pending"], int)

    def test_committed_pending_rows_are_visible_to_the_reads(self, dashboard_env: dict[str, Any]) -> None:
        """后台路径提交的两条待发布行：pending 计数 +2、最老待发布时间取本用例的锚."""
        _shared_loop().run_until_complete(_committed_backlog_rows(dashboard_env))

    def test_dead_letter_count_pending_reflects_enqueued_rows(self, dashboard_env: dict[str, Any]) -> None:
        """入队两条死信后 count_pending +2，条目可经既有读方法定位."""
        _shared_loop().run_until_complete(_dead_letter_rows(dashboard_env))

    def test_pg_failures_are_wrapped_as_storage_error(self, dashboard_env: dict[str, Any]) -> None:
        """空库（SQL 级错误）与未监听端口（连接被拒）两种形态：三个读面均抛 StorageError（103）."""
        _shared_loop().run_until_complete(_failure_shapes(dashboard_env))

    def test_migration_020_places_table_index_and_check(self, dashboard_env: dict[str, Any]) -> None:
        """dead_letter_queue 表存在、event_id 索引在位、列集与具名约束同 ORM 模型."""
        shape = _shared_loop().run_until_complete(_dead_letter_table_shape())

        assert shape["exists"] is True, "迁移 020 未应用：dead_letter_queue 表不存在"
        assert shape["actual_columns"] == shape["columns"], f"列集漂移: {shape['actual_columns'] ^ shape['columns']}"
        assert "ix_dead_letter_queue_event_id" in shape["indexes"], shape["indexes"]
        assert shape["expected_checks"] <= shape["constraints"], f"缺约束: {shape['expected_checks'] - shape['constraints']}"
        assert "dead_letter_queue_pkey" in shape["constraints"], shape["constraints"]

    def test_status_check_rejects_unknown_value(self, dashboard_env: dict[str, Any]) -> None:
        """状态值域 CHECK 生效：status='bogus' 的插入被拒绝."""
        _shared_loop().run_until_complete(_status_check_rejects_unknown_value())

    def test_migration_file_declares_the_same_named_objects_as_the_model(self) -> None:
        """迁移 020 与模型同源：revision 链 020 → 019、模型的具名 CHECK 与索引在迁移里声明、downgrade 对称."""
        from sqlalchemy import CheckConstraint, Table

        from src.infrastructure.storage.postgresql.models import DeadLetterQueueModel

        source = _DLQ_MIGRATION_FILE.read_text(encoding="utf-8")
        table = DeadLetterQueueModel.__table__
        assert isinstance(table, Table), "ORM 模型 __table__ 恒为 Table（类型收窄）"
        model_checks = {str(item.name) for item in table.constraints if isinstance(item, CheckConstraint)}
        model_indexes = {index.name for index in table.indexes}

        assert 'revision = "020"' in source
        assert 'down_revision = "019"' in source
        assert "dead_letter_queue" in source
        missing = sorted(name for name in model_checks if f'"{name}"' not in source)
        assert not missing, f"迁移文件缺模型声明的具名 CHECK: {missing}"
        for name in model_indexes:
            assert f'op.create_index("{name}"' in source, f"迁移的 upgrade 须创建索引 {name}"
            assert f'op.drop_index("{name}"' in source, f"迁移的 downgrade 须对称删索引 {name}"
        assert "ck_dead_letter_queue_status_values" in model_checks, "模型须声明状态值域 CHECK（create_all 兜底路径的唯一来源）"
        migration_checks = set(re.findall(r"(ck_dead_letter_queue_\w+)", source))
        assert migration_checks == model_checks, f"迁移与模型的具名 CHECK 不同源: {migration_checks ^ model_checks}"
        migration_columns = set(re.findall(r'sa\.Column\("(\w+)"', source))
        assert migration_columns == set(table.columns.keys()), (
            f"迁移与模型的列集不同源: {migration_columns ^ set(table.columns.keys())}"
        )

    def test_create_all_fallback_builds_the_same_named_objects(self, dashboard_env: dict[str, Any]) -> None:
        """共享模型包的 create_all（验收环境迁移失败时的兜底）建出同名的状态 CHECK 与 event_id 索引."""
        shape = _shared_loop().run_until_complete(_create_all_fallback_shape(dashboard_env))

        assert "ck_dead_letter_queue_status_values" in shape["constraints"], shape["constraints"]
        assert "ix_dead_letter_queue_event_id" in shape["indexes"], shape["indexes"]
        assert "dead_letter_queue_pkey" in shape["constraints"], shape["constraints"]


# ===================================================================
# Task 10：全量装配下的性能、并发、查询上界与断链（AC-9 / AC-1 / AC-7）
# ===================================================================

_DASHBOARD_PATH = "/api/v1/system/dashboard"
_P95_WARMUP_REQUESTS = 5
_P95_SAMPLE_REQUESTS = 50
_CONCURRENT_REQUESTS = 20
#: P95 门禁按并行回归因子缩放（网关集成 P95 门禁同款约定——cr.yaml 双进程交叉回归时为 2）
_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))
_P95_BUDGET_MS = 500.0 * _PARALLELISM
_SECTION_KEYS = frozenset(
    {"generated_at", "status", "build_degraded", "components", "agents", "latency", "tokens", "cache", "events"}
)
#: 探测语句（组件探活——不计入业务查询）
_PROBE_STATEMENTS = frozenset({"SELECT 1", "SELECT 1;"})


def _fresh_peer() -> str:
    """198.18.0.0/15（基准测试段）内的随机对端地址——按地址分桶的限流不与其它用例共享桶."""
    value = uuid4().int
    return f"198.18.{(value >> 8) & 0xFF}.{value & 0xFF}"


def _client_for(app: FastAPI, peer: str) -> AsyncClient:
    """in-process AsyncClient（对端地址直设——共享循环上请求）."""
    return AsyncClient(transport=ASGITransport(app=app, client=(peer, 40000)), base_url="http://dashboard-integration")


def _build_app() -> FastAPI:
    """全量装配应用（网关 + 会话中间件 + 真实认证服务）."""
    from src.entrypoints.api_app import create_app

    return create_app()


def _unlistened_port() -> int:
    """取一个本机未监听端口（bind 后释放——断链构造用）."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = int(probe.getsockname()[1])
    probe.close()
    return port


def _break_endpoint(monkeypatch: pytest.MonkeyPatch, host_var: str, port_var: str) -> None:
    """把一个服务的环境变量指向未监听端口（主机同步设为回环）并丢弃按旧配置构造的单例."""
    monkeypatch.setenv(host_var, "127.0.0.1")
    monkeypatch.setenv(port_var, str(_unlistened_port()))
    _clear_resolver_caches()


async def _delete_users(usernames: list[str]) -> None:
    """按用户名定向删除测试用户行（不做全表删除）."""
    async with get_resolver().resolve("session_factory")() as session:
        await session.execute(text("DELETE FROM users WHERE username = ANY(:usernames)"), {"usernames": usernames})
        await session.commit()


async def _create_user(state: dict[str, Any]) -> tuple[str, UUID]:
    """直建真实用户行（一次性用户名；登记定向清理——登记先于返回）."""
    from src.infrastructure.security.encryption_service import EncryptionService
    from src.infrastructure.storage.postgresql.models import UserModel

    username = f"dash_intg_{uuid4().hex[:8]}"
    user_id = uuid4()
    async with get_resolver().resolve("session_factory")() as session:
        session.add(
            UserModel(
                id=user_id,
                username=username,
                email=f"{username}@integration.local",
                hashed_password=EncryptionService().hash_password(uuid4().hex),
                is_active=True,
                is_locked=False,
            )
        )
        await session.commit()
    _register_cleanup(state, lambda: _delete_users([username]))
    return username, user_id


def _ratelimit_key(tier: str, identity: str) -> str:
    """限流桶的精确键名（与网关服务拼装口径一致）."""
    from src.infrastructure.storage.redis.key_builder import build_key

    return build_key("gateway_ratelimit", f"{tier}:{identity}")


def _token_headers(state: dict[str, Any], user_id: UUID, username: str, roles: list[str], peer: str) -> dict[str, str]:
    """真实 JWTService 签发的访问令牌头（7-3 集成先例）；登记两层限流桶键的清理."""
    from src.infrastructure.config.auth import AuthConfig
    from src.infrastructure.security.jwt_service import JWTService

    token = JWTService(AuthConfig.from_env()).create_access_token(user_id=user_id, username=username, roles=roles)
    keys = [_ratelimit_key("user", str(user_id)), _ratelimit_key("ip", peer)]
    _register_cleanup(state, lambda: _delete_redis_keys(keys))
    return {"Authorization": f"Bearer {token}"}


def _pg_checked_out() -> int:
    """PG 连接池当前检出数（``postgresql_async_engine`` 单例的池）."""
    return int(get_resolver().resolve("postgresql_async_engine").pool.checkedout())


async def _acquire_every_redis_pool_connection() -> None:
    """从共享 Redis 连接池连续取满 max_connections 条连接，随即全部归还（取满即证在用数回到 0）."""
    pool = get_resolver().resolve("redis_connection_manager").get_client().connection_pool
    held: list[Any] = []
    try:
        for _ in range(pool.max_connections):
            held.append(await pool.get_connection())
    finally:
        for connection in held:
            await pool.release(connection)


def _assert_snapshot_body(response: Response) -> dict[str, Any]:
    """响应是 200 且响应体可被响应模型校验（合法快照）——返回 JSON 形态的字典."""
    from src.interfaces.api.health_dashboard import HealthDashboardResponse

    assert response.status_code == 200, response.text
    body: dict[str, Any] = json.loads(HealthDashboardResponse.model_validate(response.json()).model_dump_json())
    return body


def _admin_client(state: dict[str, Any]) -> tuple[FastAPI, AsyncClient, dict[str, str]]:
    """建用户 → 签 admin 令牌 → 全量装配应用 → in-process 客户端（同一随机对端）."""
    username, user_id = _shared_loop().run_until_complete(_create_user(state))
    peer = _fresh_peer()
    headers = _token_headers(state, user_id, username, ["admin"], peer)
    app = _build_app()
    return app, _client_for(app, peer), headers


@pytest.mark.qdrant
@pytest.mark.minio
@pytest.mark.neo4j
class TestDashboardConcurrencyAndLatency:
    """AC-9：20 路并发全部 2xx 且连接无泄漏；预热后采样的 P95 小于 500ms × 并行因子."""

    def test_twenty_concurrent_requests_return_200_without_leaking_connections(self, dashboard_env: dict[str, Any]) -> None:
        """20 路并发 admin 请求全部 200 且响应体均为合法快照；PG 池检出回基线；Redis 池可取满."""
        _require_six_components()

        async def _scenario(client: AsyncClient, headers: dict[str, str]) -> None:
            async with client:
                for _ in range(_P95_WARMUP_REQUESTS):
                    assert (await client.get(_DASHBOARD_PATH, headers=headers)).status_code == 200
                checked_out_before = _pg_checked_out()
                responses = await asyncio.gather(
                    *(client.get(_DASHBOARD_PATH, headers=headers) for _ in range(_CONCURRENT_REQUESTS))
                )
                for response in responses:
                    assert set(_assert_snapshot_body(response)) == _SECTION_KEYS
                # 泄漏断言须在夹具 teardown 关闭连接池之前完成
                assert _pg_checked_out() == checked_out_before, "PG 连接池检出数未回到用例开始前的基线"
                await _acquire_every_redis_pool_connection()

        _, client, headers = _admin_client(dashboard_env)
        _shared_loop().run_until_complete(_scenario(client, headers))

    def test_dashboard_p95_latency_under_budget(self, dashboard_env: dict[str, Any]) -> None:
        """预热 5 次后串行采样 50 次：仪表盘端到端时延 P95 < 500ms × 并行因子."""
        _require_six_components()

        async def _scenario(client: AsyncClient, headers: dict[str, str]) -> list[float]:
            async with client:
                for _ in range(_P95_WARMUP_REQUESTS):
                    assert (await client.get(_DASHBOARD_PATH, headers=headers)).status_code == 200
                samples: list[float] = []
                for _ in range(_P95_SAMPLE_REQUESTS):
                    started = time.monotonic()
                    response = await client.get(_DASHBOARD_PATH, headers=headers)
                    samples.append((time.monotonic() - started) * 1000)
                    assert response.status_code == 200, response.text
                return samples

        _, client, headers = _admin_client(dashboard_env)
        ordered = sorted(_shared_loop().run_until_complete(_scenario(client, headers)))

        assert len(ordered) == _P95_SAMPLE_REQUESTS
        p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
        assert p95 < _P95_BUDGET_MS, (
            f"仪表盘 P95 = {p95:.1f} ms，超出阈值 {_P95_BUDGET_MS:.1f} ms"
            f"（并行因子 {_PARALLELISM}；中位数 {ordered[len(ordered) // 2]:.1f} ms）"
        )


class TestDashboardQueryBudget:
    """AC-9：单次构建对 PostgreSQL 的业务查询恰 4 次（账本聚合 1 + 发件箱 2 + 死信 1）."""

    def test_one_build_issues_exactly_four_business_queries(self, dashboard_env: dict[str, Any]) -> None:
        """事件钩子计数：过滤探测的 SELECT 1 后恰 4 条.

        账本聚合 1、发件箱分组计数与最老待发布各 1、死信待处理数 1.
        """
        statements: list[str] = []

        def _before_cursor_execute(
            conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: Any
        ) -> None:
            statements.append(" ".join(statement.split()))

        sync_engine = get_resolver().resolve("postgresql_async_engine").sync_engine
        sa_event.listen(sync_engine, "before_cursor_execute", _before_cursor_execute)
        try:
            dashboard = _shared_loop().run_until_complete(get_resolver().resolve("health_dashboard_use_case").execute())
        finally:
            sa_event.remove(sync_engine, "before_cursor_execute", _before_cursor_execute)
        assert not list(sync_engine.dispatch.before_cursor_execute), "事件监听未移除"

        assert dashboard.tokens.available and dashboard.events.outbox is not None
        business = [statement for statement in statements if statement.upper() not in _PROBE_STATEMENTS]
        by_table = {
            "token_usage_log": sum(1 for statement in business if "token_usage_log" in statement),
            "event_outbox": sum(1 for statement in business if "event_outbox" in statement),
            "dead_letter_queue": sum(1 for statement in business if "dead_letter_queue" in statement),
        }
        assert len(business) == 4, f"单次构建的业务查询应恰 4 次: {business}"
        assert by_table == {"token_usage_log": 1, "event_outbox": 2, "dead_letter_queue": 1}, by_table
        outbox_statements = [statement.upper() for statement in business if "event_outbox" in statement]
        assert any("GROUP BY" in statement for statement in outbox_statements)
        assert any("MIN(" in statement and "CREATED_AT" in statement for statement in outbox_statements)


class TestDashboardBrokenChain:
    """AC-1 / AC-2：三类断链的端到端段降级与状态推导（真实客户端，不使用替身）."""

    def test_broken_postgres_degrades_tokens_and_two_event_sources(
        self, dashboard_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PostgreSQL 指向未监听端口：tokens 段不可用（103）；events 段可用但降级；status unhealthy.

        events 段的发件箱与死信两个子源为 None、异常计数仍在.
        """
        from src.domain.value_objects.health_status import HealthStatus

        _break_endpoint(monkeypatch, "POSTGRES_HOST", "POSTGRES_PORT")
        dashboard = _shared_loop().run_until_complete(get_resolver().resolve("health_dashboard_use_case").execute())

        assert dashboard.tokens.available is False and dashboard.tokens.error_code == "EXCEPTION_103"
        assert dashboard.events.available is True and dashboard.events.degraded is True
        assert dashboard.events.error_code == "EXCEPTION_103"
        assert dashboard.events.outbox is None and dashboard.events.dead_letters_pending is None
        assert dashboard.events.exceptions is not None
        postgresql = next(item for item in dashboard.components.items if item.name == "postgresql")
        assert postgresql.status is HealthStatus.UNHEALTHY
        assert dashboard.status is HealthStatus.UNHEALTHY

    def test_broken_postgres_keeps_http_200_for_admin(
        self, dashboard_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PostgreSQL 断链后经 HTTP（admin 令牌在断链前签发）：仍 200.

        降级段的空态载荷与异常码可见；响应带 no-store.
        """
        app, client, headers = _admin_client(dashboard_env)
        _break_endpoint(monkeypatch, "POSTGRES_HOST", "POSTGRES_PORT")

        async def _get() -> Response:
            async with client:
                return await client.get(_DASHBOARD_PATH, headers=headers)

        response = _shared_loop().run_until_complete(_get())
        body = _assert_snapshot_body(response)
        tokens = body["tokens"]
        zero_totals = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost_cny": 0.0}
        assert tokens["today"] == zero_totals and tokens["month"] == zero_totals
        assert tokens["by_model"] == [] and len(tokens["trend"]) == 24
        assert all(point["calls"] == 0 and point["total_tokens"] == 0 for point in tokens["trend"])
        assert tokens["available"] is False and tokens["degraded"] is True and tokens["error_code"] == "EXCEPTION_103"
        assert body["events"]["outbox"] is None and body["events"]["dead_letters_pending"] is None
        assert body["events"]["exceptions"] is not None
        assert body["events"]["available"] is True and body["events"]["error_code"] == "EXCEPTION_103"
        assert response.headers["cache-control"] == "no-store"

    def test_sql_level_failure_keeps_http_200_for_admin(
        self, dashboard_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """SQL 级错误（应用指向空库——表缺失，模拟迁移未应用）经 HTTP：仍 200.

        tokens 段与 events 的发件箱 / 死信两个子源降级且异常码为 EXCEPTION_103；异常计数子源（进程内）不受影响；
        PostgreSQL 组件照常 healthy（探活语句成功——SQL 级错误不是组件宕机）.
        """
        # 状态断言隐含「其余组件健康」——环境里任一组件不可达时跳过而非红
        _require_six_components()
        database = f"sisys_dash_sqlerr_{uuid4().hex[:8]}"
        _shared_loop().run_until_complete(_create_empty_database(database))
        _register_cleanup(dashboard_env, lambda: _drop_database(database))
        app, client, headers = _admin_client(dashboard_env)  # 用户行与令牌落在主库
        monkeypatch.setenv("POSTGRES_DATABASE", database)
        _clear_resolver_caches()

        async def _get() -> Response:
            async with client:
                return await client.get(_DASHBOARD_PATH, headers=headers)

        response = _shared_loop().run_until_complete(_get())
        body = _assert_snapshot_body(response)
        assert body["tokens"]["available"] is False and body["tokens"]["error_code"] == "EXCEPTION_103"
        assert body["events"]["outbox"] is None and body["events"]["dead_letters_pending"] is None
        assert body["events"]["exceptions"] is not None
        assert body["events"]["error_code"] == "EXCEPTION_103"
        postgresql = next(item for item in body["components"]["items"] if item["name"] == "postgresql")
        assert postgresql["status"] == "healthy", "SQL 级错误不等于组件宕机——探活语句成功"
        assert body["status"] == "degraded"

    def test_broken_neo4j_marks_the_component_unhealthy(
        self, dashboard_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Neo4j 指向未监听端口：neo4j 条目 unhealthy 且失败类别为 check_failed（六个条目仍齐全）."""
        from src.domain.value_objects.health_status import HealthStatus

        _require_six_components()
        _break_endpoint(monkeypatch, "NEO4J_HOST", "NEO4J_BOLT_PORT")
        dashboard = _shared_loop().run_until_complete(get_resolver().resolve("health_dashboard_use_case").execute())

        neo4j = next(item for item in dashboard.components.items if item.name == "neo4j")
        assert neo4j.status is HealthStatus.UNHEALTHY and neo4j.detail == "check_failed"
        assert len(dashboard.components.items) == 6

    def test_broken_rabbitmq_makes_the_system_unhealthy(
        self, dashboard_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """RabbitMQ 指向未监听端口：rabbitmq 条目 unhealthy（关键组件）→ status unhealthy."""
        from src.domain.value_objects.health_status import HealthStatus

        _require_six_components()
        _break_endpoint(monkeypatch, "RABBITMQ_HOST", "RABBITMQ_PORT")
        dashboard = _shared_loop().run_until_complete(get_resolver().resolve("health_dashboard_use_case").execute())

        rabbitmq = next(item for item in dashboard.components.items if item.name == "rabbitmq")
        assert rabbitmq.critical is True and rabbitmq.status is HealthStatus.UNHEALTHY
        assert dashboard.status is HealthStatus.UNHEALTHY


async def _start_tarpit() -> tuple[asyncio.AbstractServer, int, set[asyncio.StreamWriter]]:
    """起黑洞型监听器：只接受连接、读走对端字节、永不回应（返回服务器、端口与已接入连接的登记表）.

    端口由 ``start_server`` 分配并全程持有——不存在「绑定后释放再复用」的竞态；主机显式取回环。
    """
    writers: set[asyncio.StreamWriter] = set()

    async def _hold(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writers.add(writer)
        try:
            while await reader.read(4096):
                pass
        except Exception:
            pass
        finally:
            writers.discard(writer)

    server = await asyncio.start_server(_hold, "127.0.0.1", 0)
    bound = server.sockets
    assert bound, "监听器应已绑定"
    return server, int(bound[0].getsockname()[1]), writers


async def _close_tarpit(server: asyncio.AbstractServer, writers: set[asyncio.StreamWriter]) -> None:
    """收尾：显式关闭各连接后关监听器（Python 3.11 的 ``Server.wait_closed`` 不等处理器结束）."""
    for writer in list(writers):
        writer.close()
    server.close()
    await server.wait_closed()


class TestDashboardFrozenDependency:
    """挂起型故障（依赖冻结、网络黑洞）下仪表盘仍可用——数据段读取受段预算约束（代码审查 Round 1，DC-26）."""

    def test_frozen_postgres_is_bounded_by_the_section_budget(
        self, dashboard_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """黑洞型 PostgreSQL（TCP 接受但不响应）：构建在预算内返回.

        ``tokens`` 段与 ``events`` 的两个 PG 子源降级且异常码 ``UNCODED:TimeoutError``、异常计数子源仍在；
        postgresql 组件 ``detail == "timeout"``（探测预算）；构建后 PG 池检出数回到基线（取消后无连接泄漏）。
        """
        from src.domain.ports.component_probe import DEFAULT_PROBE_TIMEOUT_SECONDS
        from src.domain.value_objects.health_status import HealthStatus

        server, port, writers = _shared_loop().run_until_complete(_start_tarpit())
        # 清理登记先于断言——用例失败也关闭监听器
        _register_cleanup(dashboard_env, lambda: _close_tarpit(server, writers))
        monkeypatch.setenv("POSTGRES_HOST", "127.0.0.1")
        monkeypatch.setenv("POSTGRES_PORT", str(port))
        _clear_resolver_caches()

        started = time.monotonic()
        dashboard = _shared_loop().run_until_complete(
            asyncio.wait_for(get_resolver().resolve("health_dashboard_use_case").execute(), timeout=10.0)
        )
        elapsed = time.monotonic() - started

        # 六段与六探测并发：上界取探测预算与段预算的较大者加余量（写和值会放过串行结构）
        assert elapsed < DEFAULT_PROBE_TIMEOUT_SECONDS + 3.0, f"构建应在预算量级内返回: {elapsed:.2f}s"
        assert dashboard.tokens.available is False and dashboard.tokens.error_code == "UNCODED:TimeoutError"
        assert dashboard.events.available is True and dashboard.events.degraded is True
        assert dashboard.events.outbox is None and dashboard.events.dead_letters_pending is None
        assert dashboard.events.exceptions is not None, "进程内的异常计数子源不应被 PG 挂起拖累"
        assert dashboard.events.error_code == "UNCODED:TimeoutError"
        postgresql = next(item for item in dashboard.components.items if item.name == "postgresql")
        assert postgresql.status is HealthStatus.UNHEALTHY and postgresql.detail == "timeout"
        assert dashboard.status is HealthStatus.UNHEALTHY
        assert _pg_checked_out() == 0, "段预算取消后独立会话的连接应全部归还"


class TestDashboardAccessGate:
    """AC-7：经网关的 401 / 403 / 200."""

    def test_missing_token_is_rejected_with_401(self, dashboard_env: dict[str, Any]) -> None:
        """未携带令牌：401 + EXCEPTION_205（体内与 X-Error-Code 同值）+ WWW-Authenticate."""
        app = _build_app()

        async def _get() -> Response:
            async with _client_for(app, _fresh_peer()) as client:
                return await client.get(_DASHBOARD_PATH)

        response = _shared_loop().run_until_complete(_get())
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_205"
        assert response.headers["X-Error-Code"] == "EXCEPTION_205"
        assert response.headers["WWW-Authenticate"].startswith("Bearer")

    def test_non_admin_token_is_rejected_with_403(self, dashboard_env: dict[str, Any]) -> None:
        """非 admin 用户的令牌：403 + EXCEPTION_204，拒绝阶段为角色路由."""
        username, user_id = _shared_loop().run_until_complete(_create_user(dashboard_env))
        peer = _fresh_peer()
        headers = _token_headers(dashboard_env, user_id, username, ["user"], peer)
        app = _build_app()

        async def _get() -> Response:
            async with _client_for(app, peer) as client:
                return await client.get(_DASHBOARD_PATH, headers=headers)

        response = _shared_loop().run_until_complete(_get())
        assert response.status_code == 403, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_204" == response.headers["X-Error-Code"]
        assert body["error"]["context"]["stage"] == "role_routing"
        assert body["request_id"] == response.headers["X-Request-ID"]

    def test_admin_token_gets_the_dashboard_over_http(self, dashboard_env: dict[str, Any]) -> None:
        """admin 令牌：200，顶层键与六段哨兵键齐全，generated_at 以 Z 结尾."""
        from src.domain.value_objects.health_status import HealthStatus

        _, client, headers = _admin_client(dashboard_env)

        async def _get() -> Response:
            async with client:
                return await client.get(_DASHBOARD_PATH, headers=headers)

        body = _assert_snapshot_body(_shared_loop().run_until_complete(_get()))
        assert set(body) == _SECTION_KEYS
        assert body["status"] in {status.value for status in HealthStatus}
        assert body["generated_at"].endswith("Z") and "T" in body["generated_at"]
        for section in ("components", "agents", "latency", "tokens", "cache", "events"):
            assert {"available", "degraded"} <= set(body[section]), section
