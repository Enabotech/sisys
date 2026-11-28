"""Story 7-2 — 清理原语契约测试（真实 PostgreSQL / Redis）.

tests/utils/side_effect_cleanup.py 的清理原语以 SQL 文本与键形模式定位副产物；原语侧或
生产者侧（事件信封层级、BLM 快照键形）漂移都会让清理静默零命中。本文件经真实生产者落种
后行使清理原语，使两类漂移必红。

自包含：手造行只存在于回滚事务内；真实落库的行/键在 finally 另有按自身主键的兜底删除。
单 loop 纪律同 test_integration_rest_api（PG 引擎为模块级单例——落种与请求共用场景循环）。

Run with:
    poetry run pytest tests/integration/test_integration_side_effect_cleanup.py -v
"""

from __future__ import annotations

import asyncio
import json
import socket
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from tests.utils.side_effect_cleanup import _delete_outbox, _delete_snapshot_keys, _redis_client, pg_connect


def _require_services() -> None:
    """PG+Redis 双探测（不可达 pytest.skip——环境门控动态形态）."""
    from tests.environments import get_test_env

    env = get_test_env()
    for host, port, name in (
        (env.postgres.host, env.postgres.port, "PostgreSQL"),
        (env.redis.host, env.redis.port, "Redis"),
    ):
        probe = socket.socket()
        probe.settimeout(1.0)
        try:
            probe.connect((host, int(port)))
        except OSError as error:
            pytest.skip(f"{name} not available at {host}:{port}: {error}")
        finally:
            probe.close()


def _clear_resolver_caches() -> None:
    """驱逐 resolver SINGLETON/SCOPED 缓存."""
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    resolver.clear_singleton()
    resolver.clear_scoped()


@pytest.fixture
def isolated_resolver() -> Iterator[None]:
    """场景前后驱逐 resolver 缓存——本文件在一次性循环上解析过端口，不驱逐即留下绑定已关闭循环的实例."""
    _clear_resolver_caches()
    yield
    _clear_resolver_caches()


class TestOutboxDeleteContract:
    """outbox 定向删除（_delete_outbox）——载荷与元数据两条 JSONB 通道."""

    def test_deletes_row_produced_by_real_event_envelope(self, isolated_resolver: None) -> None:
        """生产者侧信封：PlanningStarted 经真实 outbox 仓储落库后，按 plan_id 恰可删到 1 行且删尽."""
        _require_services()

        async def _scenario() -> None:
            from src.domain.events.planning_events import PlanningStarted
            from src.domain.ports.resolver import resolve

            plan_id = str(uuid.uuid4())
            event = PlanningStarted(plan_id=plan_id, agent_id=uuid.uuid4())
            await resolve("outbox_repo").save(event)
            conn = await pg_connect()
            try:
                try:
                    deleted = await _delete_outbox(conn, "'plan_id'", [plan_id])
                    assert deleted == 1, "真实事件信封的 plan_id 应恰在 outbox 行的可定位通道上"
                finally:
                    # 兜底：断言失败（清理原语漂移）时按事件自身主键删除，保证自包含
                    await conn.execute("DELETE FROM event_outbox WHERE event_id = $1", event.event_id)
                remaining = await conn.fetchval("SELECT count(*) FROM event_outbox WHERE event_id = $1", event.event_id)
                assert remaining == 0
            finally:
                await conn.close()

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_hits_payload_and_metadata_channels(self, isolated_resolver: None) -> None:
        """两条 JSONB 通道各命中一行、异值对照行不动（回滚事务内手造——连接关闭即回滚，零残留）."""
        _require_services()

        async def _scenario() -> None:
            marker = f"side-effect-cleanup-{uuid.uuid4()}"
            conn = await pg_connect()
            try:
                await conn.transaction().start()
                rows: tuple[tuple[str, dict[str, Any]], ...] = (
                    ("payload", {"payload": {"plan_id": marker}}),
                    ("metadata", {"metadata": {"plan_id": marker}}),
                    ("control", {"payload": {"plan_id": f"{marker}-other"}}),
                )
                row_ids = [uuid.uuid4() for _ in rows]
                for row_id, (label, payload) in zip(row_ids, rows, strict=True):
                    # status/retry_count/max_retries/created_at 为 ORM 侧默认值（库内 NOT NULL 无服务端默认）——直插须显式给值
                    await conn.execute(
                        "INSERT INTO event_outbox "
                        "(id, event_id, event_type, payload, status, retry_count, max_retries, created_at) "
                        "VALUES ($1, $2, $3, $4::jsonb, 'pending', 0, 3, now())",
                        row_id,
                        uuid.uuid4(),
                        f"cleanup-probe:{label}",
                        json.dumps(payload),
                    )
                assert await _delete_outbox(conn, "'plan_id'", [marker]) == 2
                assert await conn.fetchval("SELECT count(*) FROM event_outbox WHERE id = ANY($1::uuid[])", row_ids) == 1
            finally:
                await conn.close()

        asyncio.new_event_loop().run_until_complete(_scenario())


class TestSnapshotKeyScanContract:
    """BLM 快照键扫描删除（_delete_snapshot_keys）——键形取自真实快照仓储."""

    def test_deletes_only_target_plan_keys(self, isolated_resolver: None) -> None:
        """目标 plan 的 latest 与一步键被删尽、另一 plan 的对照键不动（种子经真实 snapshot_repository 写入）."""
        _require_services()

        async def _scenario() -> None:
            from src.application.ports.blm_planning import BLM_PLANNING_SESSION_PREFIX
            from src.domain.entities.checkpoint_snapshot import CheckpointSnapshot
            from src.domain.ports.resolver import resolve
            from src.infrastructure.storage.redis.key_builder import build_key

            plan_id, other_plan_id = str(uuid.uuid4()), str(uuid.uuid4())
            own_session_ids = [f"{BLM_PLANNING_SESSION_PREFIX}{plan_id}", f"{BLM_PLANNING_SESSION_PREFIX}{plan_id}:trend"]
            other_session_id = f"{BLM_PLANNING_SESSION_PREFIX}{other_plan_id}"
            repository = resolve("snapshot_repository")
            for session_id in [*own_session_ids, other_session_id]:
                await repository.save(
                    CheckpointSnapshot(session_id=session_id, stage_id="market_insight", state_version=1, state_data={})
                )
            own_keys = [build_key("snapshot", session_id) for session_id in own_session_ids]
            other_key = build_key("snapshot", other_session_id)
            client = _redis_client()
            try:
                try:
                    assert await _delete_snapshot_keys(plan_id) == 2
                    assert [await client.exists(key) for key in [*own_keys, other_key]] == [0, 0, 1]
                finally:
                    # 兜底：断言失败时清掉本用例写入的全部键（含对照键），保证自包含
                    await client.delete(*own_keys, other_key)
            finally:
                await client.aclose()

        asyncio.new_event_loop().run_until_complete(_scenario())
