"""测试副产物定向清理工具（验收与集成共用）.

BLM 规划生成链/归档直构/报告导出/工具执行/文档上传在共享测试服务上的副产物，按测试
自产键（plan_id / document_id / agent_id / execution_id）精确清理。只清理调用方登记的键
对应资源，无任何批量或模式化删除。

各面的清理保证（适配器的删除返回值不可作断言——Qdrant/Neo4j 零命中亦返回 True）：
- 行数断言：归档行、报告行（PostgreSQL，实删数须等于读到的引用数）
- 在场数闭合：tool_executions 行（删前在场数 → 实删数相等 → 删后为零——登记键可能是请求
  回滚后的幽灵主键，实删数允许小于登记数）
- 删后不在：归档向量点（Qdrant）、归档图实体（Neo4j）。只证「删后不在」，不证「删前曾在」
- 键数断言：BLM 快照键（Redis，发现数须等于实删数）
- 零错误条目：MinIO 对象（S3 删除幂等，对象不存在不报错——计数为尝试数）
- 文件先于行：L0 报告文件在报告行删除前删除
- 只删不断言：event_outbox 行（载荷与元数据两条 JSONB 通道并查——表被并行用例或分发器
  消费时计数不稳定）

按 plan_id 的面清单（归档行先读引用——引用是其余各面的定位键）：
归档向量点（Qdrant）→ 归档图实体（Neo4j）→ 归档 WORM 对象（MinIO，治理模式绕过——仅测试
自建对象）→ L0 报告文件 → BLM 快照键（Redis）→ event_outbox 行 → strategic_archives 行 →
strategic_reports 行。
按 document_id：原始文件对象（MinIO）+ event_outbox 行。
按 agent_id：只带 agent_id 载荷的事件行（event_outbox）。
按 execution_id：tool_executions 行（经记录型仓储包装在写入时登记）。

行是定位键，最后删，且按类门控：归档行仅在向量点/图实体/对象三面全部成功后删除，报告行
仅在文件全部删除后删除——资源面失败则保留对应行（留给重试）并报错。各面独立尝试、全部
尝试后汇总报错（一面失败不阻断其余面——共享环境残留最小化）。

已知限度：向量点 ID 形态漂移使删除静默零命中时「删后不在」仍成立——集合名与桶类型取自
单一事实来源，ID 形态不在本模块守护范围。
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Callable, Coroutine
from functools import partial
from typing import Any

_RAW_DOCUMENT_BUCKET_TYPE = "raw-documents"  # 全仓无单一常量（minio_document_storage 等处字面量同值）
_TOOL_EXECUTIONS_PRESENT_SQL = "SELECT count(*) FROM tool_executions WHERE execution_id = ANY($1::uuid[])"


def run_coroutine(coro: Coroutine[Any, Any, Any]) -> Any:
    """在新建事件循环上运行清理协程（调用方须保证协程内解析的端口实例未绑定其它循环）."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def pg_connect() -> Coroutine[Any, Any, Any]:
    """建立测试库直连（asyncpg——清理专用独立连接，不复用被测会话）."""
    import asyncpg

    from tests.environments import get_test_env

    env = get_test_env()
    return asyncpg.connect(
        host=env.postgres.host,
        port=env.postgres.port,
        user=env.postgres.username,
        password=env.postgres.password,
        database=env.postgres.database,
    )


def _redis_client() -> Any:
    """裸 Redis 客户端（清理专用独立连接，连接参数取自测试环境配置）."""
    import redis.asyncio as aioredis

    from tests.environments import get_test_env

    env = get_test_env()
    return aioredis.Redis(
        host=env.redis.host,
        port=env.redis.port,
        password=env.redis.password or None,
        db=env.redis.db,
        ssl=env.redis.ssl,
        decode_responses=True,
    )


def _minio_client() -> Any:
    """裸 MinIO 客户端（teardown 清理专用——治理模式绕过通道前提）."""
    from minio import Minio

    from tests.environments import get_test_env

    env = get_test_env()
    return Minio(
        endpoint=env.minio.endpoint,
        access_key=env.minio.access_key,
        secret_key=env.minio.secret_key,
        secure=env.minio.secure,
    )


def _bucket_name(bucket_type: str) -> str:
    """经组合根 L4 仓储解析物理桶名（零硬编码——white-label 验收先例形态）."""
    from src.domain.ports.resolver import get_resolver

    l4 = get_resolver().resolve("l4_object")
    return str(l4._repository._resolve_bucket_name(bucket_type))


def _remove_objects(bucket: str, keys: list[str], *, bypass_governance: bool) -> None:
    """删除对象并校验零错误（remove_objects 惰性——须迭代触发）."""
    from minio.deleteobjects import DeleteObject

    errors = list(
        _minio_client().remove_objects(bucket, [DeleteObject(key) for key in keys], bypass_governance_mode=bypass_governance)
    )
    if errors:
        raise AssertionError(f"对象清理失效（{len(errors)} 个错误）: {[str(error)[:120] for error in errors[:3]]}")


async def _delete_snapshot_keys(plan_id: str) -> int:
    """删除该 plan 的 BLM 快照键（latest + 各步）并返回实删数.

    plan_id 为测试自产完整 UUID，前缀匹配不会越界；SCAN 可能重复返回同一键而 DEL 对重复键
    只计一次——去重后再比删除数。
    """
    from src.application.ports.blm_planning import BLM_PLANNING_SESSION_PREFIX
    from src.infrastructure.storage.redis.key_builder import build_key

    client = _redis_client()
    try:
        pattern = f"{build_key('snapshot', f'{BLM_PLANNING_SESSION_PREFIX}{plan_id}')}*"
        keys = sorted({key async for key in client.scan_iter(match=pattern, count=200)})
        deleted = int(await client.delete(*keys)) if keys else 0
    finally:
        await client.aclose()
    if deleted != len(keys):
        raise AssertionError(f"BLM 快照键清理失效（发现 {len(keys)} 实删 {deleted}）: {plan_id}")
    return deleted


def _unlink_report_files(file_paths: list[str]) -> None:
    """删除 L0 报告文件（物理路径 = 记忆 L0 基准目录 + 逻辑路径）.

    逐个尝试、缺失的文件汇总报错——报告行在场时文件必须在场（行在文件不在即清理失效）。
    逻辑路径取自库内报告行：解析后须落在基准目录之内，越界路径拒绝删除（文件删除是破坏性操作）。
    """
    from src.infrastructure.config.memory import MemoryConfig

    base_path = os.path.realpath(MemoryConfig.from_env().get_base_path())
    outside = [
        path for path in file_paths if not os.path.realpath(os.path.join(base_path, path)).startswith(base_path + os.sep)
    ]
    if outside:
        raise AssertionError(f"L0 报告逻辑路径越出基准目录（拒绝删除）: {outside[:3]}")
    missing = [path for path in file_paths if not os.path.isfile(os.path.join(base_path, path))]
    for path in file_paths:
        if path not in missing:
            os.unlink(os.path.join(base_path, path))
    if missing:
        raise AssertionError(f"L0 报告文件缺失（报告行在场而文件不在）: {missing[:3]}")


async def _delete_archive_points(point_ids: list[str]) -> int:
    """删除归档向量点、复核已不在并返回实删数."""
    from src.application.services.strategic_archive_service import StrategicArchiveService
    from src.domain.ports.resolver import get_resolver

    storage = get_resolver().resolve("l3_vector")
    collection = StrategicArchiveService.L3_COLLECTION
    await storage.delete_points(collection, point_ids)
    remaining = [point_id for point_id in point_ids if await storage.get_point(collection, point_id) is not None]
    if remaining:
        raise AssertionError(f"归档向量点删除后仍在（{len(remaining)}/{len(point_ids)}）: {remaining[:3]}")
    return len(point_ids)


async def _delete_archive_entities(graph_ids: list[str]) -> int:
    """删除归档图实体、复核已不在并返回实删数."""
    from src.domain.ports.resolver import get_resolver

    storage = get_resolver().resolve("l5_graph")
    for graph_id in graph_ids:
        await storage.delete_entity(graph_id)
    remaining = [graph_id for graph_id in graph_ids if await storage.get_entity(graph_id) is not None]
    if remaining:
        raise AssertionError(f"归档图实体删除后仍在（{len(remaining)}/{len(graph_ids)}）: {remaining[:3]}")
    return len(graph_ids)


async def _delete_rows(conn: Any, label: str, sql: str, param: Any, expected: int) -> int:
    """按 SQL 删除并断言实删行数（表名与列名为本模块常量，非外部输入）."""
    tag = await conn.execute(sql, param)
    if tag != f"DELETE {expected}":
        raise AssertionError(f"{label}清理失效（应删 {expected}）: {tag}")
    return expected


def _outbox_delete_sql(key_literal: str) -> str:
    """按键字面量（SQL 单引号形态，调用方常量）生成 outbox 定向删除语句（返回删除数）——载荷与元数据两条 JSONB 通道并查."""
    return (
        "WITH deleted AS (DELETE FROM event_outbox "
        f"WHERE payload->'payload'->>{key_literal} = ANY($1::text[]) "
        f"OR payload->'metadata'->>{key_literal} = ANY($1::text[]) "
        "RETURNING 1) SELECT count(*) FROM deleted"
    )


async def _delete_outbox(conn: Any, key_literal: str, values: list[str]) -> int:
    """按键值删除 outbox 行并返回删除数（无固定对应关系，不做计数断言）."""
    if not values:
        return 0
    return int(await conn.fetchval(_outbox_delete_sql(key_literal), values))


async def cleanup_plan_side_effects(plan_id: str, expect_min: dict[str, int] | None = None) -> dict[str, int]:
    """清理某 plan 的全部副产物并返回各面实删数.

    Args:
        plan_id: 测试自产的规划任务标识（UUID 字符串）
        expect_min: 清理活性下限（面名 → 实删数下限）——只应在副作用已确认发生后武装，
            场景中途跳过时不武装

    Returns:
        各面实删数（archives/points/graph/objects/outbox/snapshots/reports）

    Raises:
        AssertionError: 任一存储面清理失效或实删数低于活性下限（消息含全部失效面）
    """
    from src.application.services.strategic_archive_service import StrategicArchiveService

    plan_uuid = uuid.UUID(plan_id)
    conn = await pg_connect()
    try:
        archive_rows = await conn.fetch(
            "SELECT archive_id, blob_ref, graph_ref, embedding_ref FROM strategic_archives WHERE plan_id = $1",
            plan_uuid,
        )
        report_rows = await conn.fetch("SELECT report_id, file_path FROM strategic_reports WHERE plan_id = $1", plan_uuid)
    finally:
        await conn.close()
    point_ids = [row["embedding_ref"] for row in archive_rows if row["embedding_ref"]]
    graph_ids = [row["graph_ref"] for row in archive_rows if row["graph_ref"]]
    blob_refs = [row["blob_ref"] for row in archive_rows if row["blob_ref"]]
    archive_ids = [row["archive_id"] for row in archive_rows]
    report_ids = [str(row["report_id"]) for row in report_rows]
    report_paths = [row["file_path"] for row in report_rows]

    failures: list[str] = []

    async def _face(label: str, action: Coroutine[Any, Any, int]) -> int | None:
        """尝试一个异步存储面：成功返回实删数，失败登记后返回 None（协程由调用方按需构造）."""
        try:
            return await action
        except Exception as error:
            failures.append(f"{label}: {error!r}")
            return None

    def _face_sync(label: str, action: Callable[[], object]) -> bool:
        """尝试一个同步存储面：成功返回 True，失败登记后返回 False."""
        try:
            action()
            return True
        except Exception as error:
            failures.append(f"{label}: {error!r}")
            return False

    points = await _face("归档向量点", _delete_archive_points(point_ids)) if point_ids else 0
    entities = await _face("归档图实体", _delete_archive_entities(graph_ids)) if graph_ids else 0

    def _remove_archive_objects() -> None:
        # 桶名解析须在容错块内求值——写进 partial 的参数位会在块外抛错并中断该 plan 其余各面
        _remove_objects(_bucket_name(StrategicArchiveService.L4_BUCKET_TYPE), blob_refs, bypass_governance=True)

    objects = len(blob_refs) if blob_refs and _face_sync("归档对象", _remove_archive_objects) else 0
    archives_deletable = (points, entities, objects) == (len(point_ids), len(graph_ids), len(blob_refs))
    files_deletable = not report_paths or _face_sync("L0 报告文件", partial(_unlink_report_files, report_paths))
    snapshots = await _face("BLM 快照键", _delete_snapshot_keys(plan_id)) or 0

    conn = await pg_connect()
    try:
        archives = 0
        if archives_deletable:
            archives = (
                await _face(
                    "归档行",
                    _delete_rows(
                        conn,
                        "归档行",
                        "DELETE FROM strategic_archives WHERE archive_id = ANY($1::uuid[])",
                        archive_ids,
                        len(archive_rows),
                    ),
                )
                or 0
            )
        elif archive_rows:
            failures.append(f"归档行保留 {len(archive_rows)} 行（资源面失败——保留定位键供重试）")
        outbox = await _face("outbox(plan_id)", _delete_outbox(conn, "'plan_id'", [plan_id])) or 0
        reports = 0
        if files_deletable:
            reports = (
                await _face(
                    "报告行",
                    _delete_rows(
                        conn, "报告行", "DELETE FROM strategic_reports WHERE plan_id = $1", plan_uuid, len(report_rows)
                    ),
                )
                or 0
            )
        else:
            failures.append(f"报告行保留 {len(report_rows)} 行（文件未删尽——保留定位键供重试）")
        outbox += await _face("outbox(report_id)", _delete_outbox(conn, "'report_id'", report_ids)) or 0
    finally:
        await conn.close()

    counts = {
        "archives": archives,
        "points": points or 0,
        "graph": entities or 0,
        "objects": objects,
        "outbox": outbox,
        "snapshots": snapshots,
        "reports": reports,
    }
    shortfalls = [
        f"{name} 实删 {counts[name]} 低于活性下限 {minimum}"
        for name, minimum in (expect_min or {}).items()
        if counts[name] < minimum
    ]
    if failures or shortfalls:
        raise AssertionError(f"plan {plan_id} 副产物清理失效: {[*failures, *shortfalls]}")
    return counts


async def cleanup_agent_outbox_events(agent_id: str) -> int:
    """清理某 agent 的事件行（AgentProfileLoaded/AgentDecided 等载荷只带 agent_id）."""
    conn = await pg_connect()
    try:
        return await _delete_outbox(conn, "'agent_id'", [agent_id])
    finally:
        await conn.close()


async def cleanup_document_side_effects(document_id: uuid.UUID) -> dict[str, int]:
    """清理某文档的原始文件对象与 outbox 行（文档行本身的删除留在调用方；对象键取自行内 metadata——须在删行之前）."""
    conn = await pg_connect()
    failures: list[str] = []
    try:
        object_key = await conn.fetchval("SELECT metadata->>'storage_object_key' FROM documents WHERE id = $1", document_id)
        if object_key:
            try:
                _remove_objects(_bucket_name(_RAW_DOCUMENT_BUCKET_TYPE), [object_key], bypass_governance=False)
            except Exception as error:
                failures.append(f"原始文件对象: {error!r}")
        outbox_deleted = await _delete_outbox(conn, "'document_id'", [str(document_id)])
    finally:
        await conn.close()
    if failures:
        raise AssertionError(f"document {document_id} 副产物清理失效: {failures}")
    return {"objects": 1 if object_key else 0, "outbox": outbox_deleted}


class RecordingToolExecutionRepository:
    """委托真实仓储的记录型包装（非 mock）——写入时登记 execution_id 供定向清理.

    tool_executions 无 plan/agent 关联键，只能在其写入时刻捕获主键；引擎在构造期捕获
    仓储实例，故包装须先于任何端口解析写入 resolver 的 SCOPED 缓存。
    """

    def __init__(self, inner: Any, sink: list[uuid.UUID]) -> None:
        """以真实仓储与登记表构造.

        Args:
            inner: 真实仓储实例
            sink: execution_id 登记表（测试侧持有，teardown 据此清理）
        """
        self._inner = inner
        self._sink = sink

    def __getattr__(self, name: str) -> Any:
        """其余能力原样委托真实仓储."""
        return getattr(self._inner, name)

    def _record(self, execution: Any) -> Any:
        if execution.execution_id not in self._sink:
            self._sink.append(execution.execution_id)
        return execution

    async def save(self, entity: Any) -> Any:
        """委托真实 save 并登记."""
        return self._record(await self._inner.save(entity))

    async def save_with_state_version(self, entity: Any, expected_state_version: int) -> Any:
        """委托真实乐观锁 save 并登记."""
        return self._record(await self._inner.save_with_state_version(entity, expected_state_version))


def install_tool_execution_recorder(sink: list[uuid.UUID]) -> None:
    """把记录型包装前置写入 resolver 的 SCOPED 缓存（须在缓存清空之后、任何端口解析之前调用）.

    Args:
        sink: execution_id 登记表（测试侧持有，teardown 据此清理）
    """
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    if "tool_execution_engine" in resolver._scoped_context:
        raise AssertionError("记录器安装过晚：工具执行引擎已构造并持有未包装的真实仓储")
    wrapper = RecordingToolExecutionRepository(resolver.resolve("tool_execution_repository"), sink)
    resolver._scoped_context["tool_execution_repository"] = wrapper
    if resolver.resolve("tool_execution_repository") is not wrapper:
        raise AssertionError("记录器未生效：tool_execution_repository 未从 SCOPED 缓存解析（lifetime 变更？）")


async def cleanup_tool_executions(execution_ids: list[uuid.UUID]) -> int:
    """按登记的 execution_id 删除 tool_executions 行并返回实删数（删前在场数 → 实删数相等 → 删后为零）."""
    conn = await pg_connect()
    try:
        present = int(await conn.fetchval(_TOOL_EXECUTIONS_PRESENT_SQL, execution_ids))
        tag = await conn.execute("DELETE FROM tool_executions WHERE execution_id = ANY($1::uuid[])", execution_ids)
        remaining = int(await conn.fetchval(_TOOL_EXECUTIONS_PRESENT_SQL, execution_ids))
    finally:
        await conn.close()
    deleted = int(tag.split()[-1])
    if deleted != present or remaining:
        raise AssertionError(f"tool_executions 行清理失效（删前在场 {present}，实删 {deleted}，删后残留 {remaining}）")
    return deleted
