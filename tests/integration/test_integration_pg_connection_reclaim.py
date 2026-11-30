"""PG 连接回收安全网的判别力锚。

安全网按 count_pg_connections 的读数决定是否回收：计数器若恒返回 0（解析失配），安全网会
静默失效、连接风暴重现；若把其他端口的连接也计入，则会无谓地触发回收。前两条锚分别锁住这两个
判别面，第三条锚锁住安全网的核心前提——被丢弃引擎的连接在完整 GC 后确实被释放。

Run with:
    poetry run pytest tests/integration/test_integration_pg_connection_reclaim.py -v
"""

from __future__ import annotations

import asyncio
import gc
import socket
from pathlib import Path

import pytest
from sqlalchemy import text

from src.infrastructure.config.postgresql import PostgreSQLConfig
from src.infrastructure.storage.postgresql.postgresql_manager import PostgreSQLManager
from tests.environments import get_test_env
from tests.utils.pg_connection_budget import PG_CONNECTION_WATERMARK, count_pg_connections, reclaim_abandoned_connections

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not Path("/proc/net/tcp").exists(), reason="连接计数读 /proc，仅 Linux 可用"),
]

#: 丢弃的引擎个数——保证超过水位线，从而真实触发一次回收
_ABANDONED_ENGINES = PG_CONNECTION_WATERMARK + 1

#: 判别下限——留出一半余量，吸收同进程无关连接的瞬时开关
_MIN_VISIBLE = PG_CONNECTION_WATERMARK // 2

#: 锚测试对同进程无关连接瞬时开关的容忍度
_UNRELATED_CHURN = 1


def _pg_config() -> PostgreSQLConfig:
    """真实 PostgreSQL 配置（测试环境三层覆盖链）。"""
    env = get_test_env()
    return PostgreSQLConfig(
        host=env.postgres.host,
        port=env.postgres.port,
        database=env.postgres.database,
        username=env.postgres.username,
        password=env.postgres.password,
    )


async def _open_then_drop_engine(config: PostgreSQLConfig, keepers: list[PostgreSQLManager]) -> None:
    """在当前事件循环上建引擎并开一条连接；引擎经 keepers 保持被引用，返回后由调用方决定何时丢弃。"""
    manager = PostgreSQLManager(config)
    async with manager.get_async_engine().connect() as connection:
        await connection.execute(text("SELECT 1"))
    keepers.append(manager)


@pytest.mark.database
async def test_count_pg_connections_tracks_own_pg_connection() -> None:
    """计数器对「本进程 → 测试 PG 端口」的已建立连接敏感：建立即多计、关闭即少计。"""
    import asyncpg

    config = _pg_config()
    baseline = count_pg_connections(config.port)
    try:
        connection = await asyncpg.connect(
            host=config.host,
            port=config.port,
            user=config.username,
            password=config.password,
            database=config.database,
        )
    except (OSError, TimeoutError) as error:
        # 仅连接不可达才跳过——认证、库名等 PostgresError 属配置错误，必须失败
        pytest.skip(f"PostgreSQL 不可用: {error}")

    opened = count_pg_connections(config.port)
    await connection.close()
    closed = count_pg_connections(config.port)

    assert opened - max(baseline, closed) >= 1, "本进程的 PG 连接未被计入"


def test_count_pg_connections_ignores_connections_to_other_ports() -> None:
    """本进程持有其他端口的已建立连接时，PG 连接计数不随之增加。

    回环连接占两个 socket（客户端与服务端各一）——容忍度取 1，退化成统计全部端口时会被抓到。
    """
    pg_port = get_test_env().postgres.port
    baseline = count_pg_connections(pg_port)
    with (
        socket.create_server(("127.0.0.1", 0)) as listener,
        socket.create_connection(listener.getsockname(), timeout=5),
    ):
        listener.settimeout(5)
        accepted, _peer = listener.accept()
        try:
            held = count_pg_connections(pg_port)
        finally:
            accepted.close()

    assert held - baseline <= _UNRELATED_CHURN, "非 PG 端口的连接被计入了 PG 连接数"


@pytest.mark.database
def test_reclaim_releases_connections_of_abandoned_engines() -> None:
    """被丢弃引擎的连接在回收后确实被释放——安全网的核心前提。

    每个引擎在各自的专属（随后关闭）事件循环上开一条连接，晋升到老年代后不再被引用且不 dispose，
    与回归中被丢弃引擎的形态一致。同步函数：须自行驱动这些一次性循环。
    """
    config = _pg_config()
    # 先经公开入口走一次用例边界，把同 worker 此前用例留下的触发下限收敛到当前读数——
    # 高基线模块留下的下限会让本锚随后的超线读数不触发回收
    reclaim_abandoned_connections(config.port)
    # 再做一次完整回收：本锚以「创建前后连接数之差」度量被丢弃引擎的连接——基线里若还留着此前
    # 用例遗留的被丢弃引擎（未超水位线时安全网不回收），测试期间的自动分代 GC 会顺手清掉它们，
    # 差值随之被低估（cr.yaml 交叉并行下实测 15 条新连接只读出 4 条）
    gc.collect()
    baseline = count_pg_connections(config.port)
    keepers: list[PostgreSQLManager] = []
    try:
        for _ in range(_ABANDONED_ENGINES):
            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(_open_then_drop_engine(config, keepers))
            finally:
                loop.close()
        # 引擎仍被引用时整体晋升到老年代，随后才丢弃：停留在年轻代的被丢弃引擎会被下一次自动回收
        # 立即清掉；回归中它们滞留，正是因为重型用例的巨量分配把它们迅速晋升了
        gc.collect()
    except (OSError, TimeoutError) as error:
        pytest.skip(f"PostgreSQL 不可用: {error}")
    keepers.clear()

    abandoned = count_pg_connections(config.port)

    reclaim_abandoned_connections(config.port)
    reclaimed = count_pg_connections(config.port)

    assert abandoned - baseline >= _MIN_VISIBLE, "被丢弃引擎的连接未被计入"
    assert abandoned - reclaimed >= _MIN_VISIBLE, "被丢弃引擎的连接在回收后仍未释放"
