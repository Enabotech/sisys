"""RedisAgentRepository 单元测试（Story 5-1）

覆盖 Agent 聚合 Redis 仓储（Mock 工厂模式——AsyncMock(spec=aioredis.Redis)
raw_client + 闭包 Hash 存储仿真 + _make_agent() 工厂）：
- save/get_by_id/exists/delete 基本行为
- save 的 hset+expire 经单次 MULTI/EXEC pipeline 原子提交（防崩溃窗口孤儿键）
- 同 agent_id 二次 save 的 upsert 语义（读回第二实体、TTL 重置为第二次值）
- _agent_to_hash/_hash_to_agent 序列化往返（UUID/AgentRole/AgentStatus/datetime
  显式重建——json_loads 不还原类型，调用方重建责任）
- save(agent, ttl) TTL 必填（缺参 TypeError 契约）
- ttl 非整数（字符串/浮点/布尔）或越界（<60 或 >2592000）抛
  AgentConfigError(440)（仓储防御性二次校验，与 VO 校验同式）
- Redis 连接异常（pipeline execute 抛 ConnectionError）→ save 包装
  StorageError 向上传播不静默（对齐 RedisSnapshotStore.save 先例）

Subtask 3.5 fakeredis 快速回归见 TestFakeredisSemantics（真实 hset/expire/ttl 语义）。

Run with:
    poetry run pytest tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py -v
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from datetime import UTC, datetime
from functools import partial
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.domain.entities.agent import Agent, AgentRole, AgentStatus
from src.domain.exceptions import AgentConfigError, EntityValidationError, StorageError
from src.infrastructure.storage.redis.key_builder import build_key
from src.infrastructure.storage.redis.redis_adapter import RedisAdapter
from src.infrastructure.storage.redis.redis_agent_repository import RedisAgentRepository

# pipeline 操作清单形态：(命令名, 参数元组)
_PipelineOps = list[tuple[str, tuple[Any, ...]]]


class _PipelineStub:
    """redis pipeline 替身：命令同步入队 + execute 原子应用（MULTI/EXEC 语义仿真）。

    Args:
        apply: execute 的提交函数（接收操作清单逐条应用；None 时不落库——
            错误注入用例可直接重配 execute 的 side_effect）
    """

    def __init__(self, apply: Callable[[_PipelineOps], Awaitable[list[Any]]] | None = None) -> None:
        self.operations: _PipelineOps = []
        self.execute = AsyncMock(side_effect=partial(self._apply_operations, apply) if apply is not None else None)

    def hset(self, key: str, field: str, value: str) -> None:
        """入队 HSET（同步调用——对齐 redis-py pipeline 命令排队语义）。"""
        self.operations.append(("hset", (key, field, value)))

    def expire(self, key: str, ttl: int) -> None:
        """入队 EXPIRE（同步调用）。"""
        self.operations.append(("expire", (key, ttl)))

    async def _apply_operations(self, apply: Callable[[_PipelineOps], Awaitable[list[Any]]]) -> list[Any]:
        """execute 提交：按入队顺序逐条应用并返回结果清单。"""
        return await apply(self.operations)

    async def __aenter__(self) -> _PipelineStub:
        """进入 async with（对齐 redis-py Pipeline 异步上下文管理器）。"""
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        """退出 async with（不吞异常）。"""


def _make_agent(**overrides) -> Agent:
    """工厂：构造合法 Agent 实体（可覆盖任意字段）。"""
    defaults: dict = {
        "agent_id": uuid.uuid4(),
        "role": AgentRole.CEO,
        "name": "CEO Agent",
        "description": "首席执行官 Agent",
        "domain_knowledge": ["宏观趋势", "竞争格局"],
        "responsibilities": ["战略方向", "最终决策"],
    }
    defaults.update(overrides)
    return Agent(**defaults)


def _make_repo_with_store() -> tuple[RedisAgentRepository, dict[str, Any]]:
    """构造带 Hash 存储语义的仓储 + raw_client 替身（AsyncMock spec + 闭包存储）。

    Returns:
        (仓储实例, 状态字典 {"client": 替身, "store": 键→field→值, "ttls": 键→TTL,
        "pipes": 每次 pipeline() 调用创建的替身清单})
    """
    import redis.asyncio as aioredis

    store: dict[str, dict[str, str]] = {}
    ttls: dict[str, int] = {}
    client = AsyncMock(spec=aioredis.Redis)

    async def _hset(key: str, field: str, value: str) -> int:
        store.setdefault(key, {})[field] = value
        return 1

    async def _hget(key: str, field: str) -> str | None:
        return store.get(key, {}).get(field)

    async def _expire(key: str, ttl: int) -> int:
        ttls[key] = ttl
        return 1

    async def _delete(*keys: str) -> int:
        count = sum(1 for key in keys if key in store)
        for key in keys:
            store.pop(key, None)
            ttls.pop(key, None)
        return count

    async def _exists(*keys: str) -> int:
        return sum(1 for key in keys if key in store)

    async def _ttl(key: str) -> int:
        return ttls.get(key, -2)

    async def _apply_pipeline(operations: _PipelineOps) -> list[Any]:
        """pipeline execute 提交：入队操作按序原子应用（MULTI/EXEC 语义仿真）。"""
        results: list[Any] = []
        for op, args in operations:
            if op == "hset":
                results.append(await _hset(*args))
            else:
                results.append(await _expire(*args))
        return results

    pipes: list[_PipelineStub] = []

    def _pipeline(**_kwargs: Any) -> _PipelineStub:
        stub = _PipelineStub(apply=_apply_pipeline)
        pipes.append(stub)
        return stub

    client.hset = AsyncMock(side_effect=_hset)
    client.hget = AsyncMock(side_effect=_hget)
    client.expire = AsyncMock(side_effect=_expire)
    client.delete = AsyncMock(side_effect=_delete)
    client.exists = AsyncMock(side_effect=_exists)
    client.ttl = AsyncMock(side_effect=_ttl)
    client.pipeline = MagicMock(side_effect=_pipeline)

    repo = RedisAgentRepository(adapter=RedisAdapter(redis_client=client))
    return repo, {"client": client, "store": store, "ttls": ttls, "pipes": pipes}


# ===================================================================
# save / get_by_id / exists / delete 基本行为
# ===================================================================


class TestBasicOperations:
    """仓储四方法基本行为。"""

    async def test_save_persists_hash_with_latest_field(self) -> None:
        repo, state = _make_repo_with_store()
        agent = _make_agent()
        await repo.save(agent, ttl=86400)
        key = build_key("agent", str(agent.agent_id))
        assert key in state["store"], "键未写入"
        assert "latest" in state["store"][key], "必须单 field latest 承载 JSON blob"

    async def test_save_sets_ttl(self) -> None:
        repo, state = _make_repo_with_store()
        agent = _make_agent()
        await repo.save(agent, ttl=3600)
        key = build_key("agent", str(agent.agent_id))
        assert state["ttls"][key] == 3600

    async def test_save_ttl_is_required_positional(self) -> None:
        """save(agent, ttl) TTL 必填——无默认值（避免与 VO 默认值双真源，DC-8）。"""
        repo, _ = _make_repo_with_store()
        agent = _make_agent()
        extra: dict[str, Any] = {}
        with pytest.raises(TypeError):
            await repo.save(agent, **extra)  # kwargs 经空 dict 动态解包（缺 ttl 是测试意图）

    async def test_save_uses_single_pipeline_transaction(self) -> None:
        """hset+expire 必须经单次 MULTI/EXEC pipeline 原子提交（防崩溃窗口孤儿键）。"""
        repo, state = _make_repo_with_store()
        agent = _make_agent()
        await repo.save(agent, ttl=3600)
        client = state["client"]
        assert len(state["pipes"]) == 1, "save 必须经 pipeline 提交"
        client.pipeline.assert_called_once_with(transaction=True)
        pipe = state["pipes"][0]
        assert [op for op, _ in pipe.operations] == ["hset", "expire"], "hset 与 expire 必须在同一事务管道内"
        key = build_key("agent", str(agent.agent_id))
        assert pipe.operations[0][1][0] == pipe.operations[1][1][0] == key, "hset 与 expire 必须作用于同一键"
        pipe.execute.assert_awaited_once()

    async def test_get_by_id_returns_agent(self) -> None:
        repo, _ = _make_repo_with_store()
        agent = _make_agent()
        await repo.save(agent, ttl=86400)
        restored = await repo.get_by_id(agent.agent_id)
        assert restored is not None
        assert restored.agent_id == agent.agent_id

    async def test_get_by_id_missing_returns_none(self) -> None:
        repo, _ = _make_repo_with_store()
        assert await repo.get_by_id(uuid.uuid4()) is None

    async def test_exists_true_after_save_false_after_delete(self) -> None:
        repo, _ = _make_repo_with_store()
        agent = _make_agent()
        assert await repo.exists(agent.agent_id) is False
        await repo.save(agent, ttl=86400)
        assert await repo.exists(agent.agent_id) is True
        await repo.delete(agent.agent_id)
        assert await repo.exists(agent.agent_id) is False

    async def test_delete_missing_key_no_error(self) -> None:
        repo, _ = _make_repo_with_store()
        await repo.delete(uuid.uuid4())  # 幂等删除，不抛


# ===================================================================
# upsert 语义（同 agent_id 二次 save）
# ===================================================================


class TestUpsertSemantics:
    """save 的 insert-or-update 语义契约。"""

    async def test_second_save_overwrites_entity(self) -> None:
        repo, _ = _make_repo_with_store()
        agent_id = uuid.uuid4()
        first = _make_agent(agent_id=agent_id, name="第一版")
        await repo.save(first, ttl=86400)
        second = _make_agent(agent_id=agent_id, name="第二版", status=AgentStatus.WAITING)
        await repo.save(second, ttl=7200)

        restored = await repo.get_by_id(agent_id)
        assert restored is not None
        assert restored.name == "第二版", "读回必须是第二实体（upsert 覆盖）"
        assert restored.status == AgentStatus.WAITING

    async def test_second_save_resets_ttl(self) -> None:
        repo, state = _make_repo_with_store()
        agent_id = uuid.uuid4()
        await repo.save(_make_agent(agent_id=agent_id), ttl=86400)
        await repo.save(_make_agent(agent_id=agent_id), ttl=7200)
        key = build_key("agent", str(agent_id))
        assert state["ttls"][key] == 7200, "TTL 必须重置为第二次值"


# ===================================================================
# 序列化往返（UUID/Enum/datetime 显式重建）
# ===================================================================


class TestSerializationRoundtrip:
    """实体↔Hash 转换全字段往返（非恒真断言——类型重建逐一校验）。"""

    async def test_roundtrip_all_fields(self) -> None:
        repo, _ = _make_repo_with_store()
        created = datetime(2026, 10, 14, 8, 30, 0, tzinfo=UTC)
        updated = datetime(2026, 10, 14, 9, 0, 0, tzinfo=UTC)
        agent = _make_agent(
            status=AgentStatus.RUNNING,
            failure_reason="",
            created_at=created,
            updated_at=updated,
        )
        await repo.save(agent, ttl=86400)
        restored = await repo.get_by_id(agent.agent_id)

        assert restored is not None
        assert restored.agent_id == agent.agent_id
        assert isinstance(restored.agent_id, uuid.UUID)
        assert restored.role == agent.role
        assert restored.name == agent.name
        assert restored.description == agent.description
        assert restored.status == agent.status
        assert restored.failure_reason == agent.failure_reason
        assert restored.domain_knowledge == agent.domain_knowledge
        assert restored.responsibilities == agent.responsibilities
        assert restored.created_at == created
        assert restored.updated_at == updated

    async def test_roundtrip_rebuilds_types_explicitly(self) -> None:
        """json_loads 不还原类型——Enum/datetime 必须 isinstance 重建断言。"""
        repo, _ = _make_repo_with_store()
        agent = _make_agent()
        await repo.save(agent, ttl=86400)
        restored = await repo.get_by_id(agent.agent_id)

        assert restored is not None
        assert isinstance(restored.role, AgentRole), "role 必须重建为 AgentRole 枚举"
        assert isinstance(restored.status, AgentStatus), "status 必须重建为 AgentStatus 枚举"
        assert isinstance(restored.created_at, datetime), "created_at 必须重建为 datetime"
        assert isinstance(restored.domain_knowledge, list), "domain_knowledge 必须重建为 list[str]"
        assert isinstance(restored.responsibilities, list), "responsibilities 必须重建为 list[str]"

    def test_agent_to_hash_converts_to_primitives(self) -> None:
        """静态转换方法：UUID→str、Enum→value、datetime→ISO 字符串。"""
        agent = _make_agent()
        hash_data = RedisAgentRepository._agent_to_hash(agent)
        for value in hash_data.values():
            assert isinstance(value, str), f"hash field 值必须是 str 原始类型: {value!r}"
        assert hash_data["agent_id"] == str(agent.agent_id)
        assert hash_data["role"] == "ceo"
        assert hash_data["status"] == "idle"


# ===================================================================
# TTL 防御性校验（范围 60~2592000）
# ===================================================================


class TestTtlValidation:
    """仓储层防御性二次校验（VO 是主校验，本层防直调绕过）。"""

    @pytest.mark.parametrize("ttl", [59, 30, 2592001, 9999999])
    async def test_out_of_range_ttl_raises_440(self, ttl: int) -> None:
        repo, _ = _make_repo_with_store()
        with pytest.raises(AgentConfigError) as exc_info:
            await repo.save(_make_agent(), ttl=ttl)
        assert exc_info.value.code == "EXCEPTION_440"

    @pytest.mark.parametrize("ttl", [60, 86400, 2592000])
    async def test_boundary_ttl_accepted(self, ttl: int) -> None:
        repo, _ = _make_repo_with_store()
        agent = _make_agent()
        await repo.save(agent, ttl=ttl)  # 端点值合法，不抛

    @pytest.mark.parametrize("ttl", ["3600", 3600.5, True])
    async def test_non_integer_ttl_raises_440(self, ttl: Any) -> None:
        """TTL 非整数（字符串/浮点/布尔）→ 440（禁裸 TypeError 逃逸——与 VO 校验同式）。"""
        repo, _ = _make_repo_with_store()
        with pytest.raises(AgentConfigError) as exc_info:
            await repo.save(_make_agent(), ttl=ttl)
        assert exc_info.value.code == "EXCEPTION_440"


# ===================================================================
# 连接异常包装（不静默）
# ===================================================================


class TestConnectionErrorPropagation:
    """Redis 不可达 → 包装 StorageError 向上传播（禁静默吞异常）。"""

    async def test_save_connection_error_wrapped_as_storage_error(self) -> None:
        import redis.asyncio as aioredis

        client = AsyncMock(spec=aioredis.Redis)
        pipe = _PipelineStub()
        pipe.execute = AsyncMock(side_effect=aioredis.ConnectionError("connection refused"))
        client.pipeline = MagicMock(return_value=pipe)
        repo = RedisAgentRepository(adapter=RedisAdapter(redis_client=client))

        with pytest.raises(StorageError) as exc_info:
            await repo.save(_make_agent(), ttl=86400)
        assert exc_info.value.code == "EXCEPTION_103"
        assert isinstance(exc_info.value.cause, aioredis.ConnectionError)

    async def test_get_by_id_connection_error_wrapped(self) -> None:
        import redis.asyncio as aioredis

        client = AsyncMock(spec=aioredis.Redis)
        client.hget = AsyncMock(side_effect=aioredis.ConnectionError("connection refused"))
        repo = RedisAgentRepository(adapter=RedisAdapter(redis_client=client))

        with pytest.raises(StorageError) as exc_info:
            await repo.get_by_id(uuid.uuid4())
        assert exc_info.value.code == "EXCEPTION_103"


# ===================================================================
# fakeredis 快速回归（真实 hset/expire/ttl 语义）
# ===================================================================


class TestFakeredisSemantics:
    """fakeredis 实测 hset+expire+ttl 语义（TTL 断言先例 test_redis_cache.py）。"""

    async def test_save_then_key_exists_with_positive_ttl(self) -> None:
        fakeredis = pytest.importorskip("fakeredis.aioredis")
        client = fakeredis.FakeRedis(decode_responses=True)
        try:
            repo = RedisAgentRepository(adapter=RedisAdapter(redis_client=client))
            agent = _make_agent()
            await repo.save(agent, ttl=86400)
            key = build_key("agent", str(agent.agent_id))
            assert await client.exists(key) == 1
            assert await client.ttl(key) == 86400

            restored = await repo.get_by_id(agent.agent_id)
            assert restored is not None
            assert restored.role == AgentRole.CEO
        finally:
            await client.aclose()


# ===================================================================
# Story 7-4: list_all 枚举（SCAN count=1000 + pipeline hget；排序、截断与计数归聚合服务）
# ===================================================================


class _HgetPipelineStub:
    """pipeline 替身：同步入队 hget、execute 按序返回原始值（None 即键已过期）."""

    def __init__(self) -> None:
        self.operations: list[tuple[str, tuple[Any, ...]]] = []
        self.execute = AsyncMock(side_effect=self._apply)

    def hget(self, key: str, field: str) -> None:
        self.operations.append(("hget", (key, field)))

    async def _apply(self) -> list[Any]:
        return [_LISTING_VALUES.get(args[0]) for _op, args in self.operations]

    async def __aenter__(self) -> _HgetPipelineStub:
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        pass


_LISTING_VALUES: dict[str, str | None] = {}


def _make_listing_repo(
    values: Mapping[str, str | None],
    *,
    scan_error: Exception | None = None,
    scan_keys: list[str] | None = None,
) -> tuple[RedisAgentRepository, AsyncMock, list[_HgetPipelineStub]]:
    """构造枚举用仓储：raw_client 替身的 scan_iter 产出 values 的键、pipeline 返回对应原始值.

    scan_keys 给定时改用其指定的键序列（可含重复键——模拟 SCAN 在 rehash 期间返回重复元素）。
    """
    import redis.asyncio as aioredis

    _LISTING_VALUES.clear()
    _LISTING_VALUES.update(values)
    client = AsyncMock(spec=aioredis.Redis)

    async def _scan_iter(match: str | None = None, count: int | None = None) -> AsyncIterator[str]:
        _SCAN_CALLS.append({"match": match, "count": count})
        if scan_error is not None:
            raise scan_error
        for key in scan_keys if scan_keys is not None else list(values):
            yield key

    pipes: list[_HgetPipelineStub] = []

    def _pipeline(**_kwargs: Any) -> _HgetPipelineStub:
        stub = _HgetPipelineStub()
        pipes.append(stub)
        return stub

    client.scan_iter = MagicMock(side_effect=_scan_iter)
    client.pipeline = MagicMock(side_effect=_pipeline)
    repo = RedisAgentRepository(adapter=RedisAdapter(redis_client=client))
    return repo, client, pipes


_SCAN_CALLS: list[dict[str, Any]] = []


def _stored(agent: Agent) -> str:
    """实体经仓储自身的序列化形态落为原始值（与 save 的写入口径同源）."""
    from src.infrastructure.utils import json_dumps

    return json_dumps(RedisAgentRepository._agent_to_hash(agent))


class TestListAll:
    """list_all：SCAN + pipeline hget 的枚举语义（Story 7-4 AC-3）。"""

    async def test_returns_every_stored_agent_rebuilt(self) -> None:
        """键集合内的有效 Agent 全部读回并重建为实体."""
        agents = [_make_agent(), _make_agent(status=AgentStatus.FAILED, failure_reason="x")]
        values = {build_key("agent", str(agent.agent_id)): _stored(agent) for agent in agents}
        repo, _, _ = _make_listing_repo(values)

        listed = await repo.list_all()

        assert {str(agent.agent_id) for agent in listed} == {str(agent.agent_id) for agent in agents}
        failed = next(agent for agent in listed if agent.status == AgentStatus.FAILED)
        assert failed.failure_reason == "x"

    async def test_scan_uses_count_step_and_agent_key_pattern(self) -> None:
        """scan_iter 以 count=1000 显式步进、匹配 sisys:agent:*（缺省步进 10 在大键空间过慢）."""
        repo, client, _ = _make_listing_repo({})
        _SCAN_CALLS.clear()

        await repo.list_all()

        assert _SCAN_CALLS == [{"match": build_key("agent", "*"), "count": 1000}]
        assert client.scan_iter.call_count == 1

    async def test_reads_each_key_through_one_pipeline(self) -> None:
        """逐键经单次 pipeline 的 hget 读取 latest field（不用 KEYS、不逐键往返）."""
        agents = [_make_agent(), _make_agent(), _make_agent()]
        values = {build_key("agent", str(agent.agent_id)): _stored(agent) for agent in agents}
        repo, _, pipes = _make_listing_repo(values)

        listed = await repo.list_all()

        assert len(listed) == 3
        assert len(pipes) == 1
        assert [op for op, _ in pipes[0].operations] == ["hget", "hget", "hget"]
        assert all(args[1] == "latest" for _, args in pipes[0].operations)

    async def test_duplicate_keys_returned_by_scan_are_read_once(self) -> None:
        """SCAN 在键空间 rehash 期间可返回重复键（redis-py 的 scan_iter 不去重）：重复键只读一次，条目与计数不重复."""
        first = _make_agent()
        second = _make_agent(status=AgentStatus.FAILED, failure_reason="x")
        key_first, key_second = build_key("agent", str(first.agent_id)), build_key("agent", str(second.agent_id))
        repo, _, pipes = _make_listing_repo(
            {key_first: _stored(first), key_second: _stored(second)},
            scan_keys=[key_first, key_second, key_first],
        )

        listed = await repo.list_all()

        assert sorted(str(agent.agent_id) for agent in listed) == sorted([str(first.agent_id), str(second.agent_id)])
        assert [op for op, _ in pipes[0].operations] == ["hget", "hget"], "重复键不应再入 pipeline"

    @pytest.mark.parametrize("limit", [0, -1, 1001, 1.5, True, "5"])
    async def test_limit_out_of_range_raises_242(self, limit: Any) -> None:
        """limit 取 1..1000 的整数（bool 排除）——越界抛 EntityValidationError（242）."""
        repo, _, _ = _make_listing_repo({})

        with pytest.raises(EntityValidationError) as exc_info:
            await repo.list_all(limit=limit)
        assert exc_info.value.code == "EXCEPTION_242"

    async def test_limit_caps_the_number_of_valid_agents(self) -> None:
        """limit 是返回的有效 Agent 数上限（取前 limit 个扫描到的键）."""
        agents = [_make_agent() for _ in range(5)]
        values = {build_key("agent", str(agent.agent_id)): _stored(agent) for agent in agents}
        repo, _, _ = _make_listing_repo(values)

        assert len(await repo.list_all(limit=3)) == 3
        assert len(await repo.list_all(limit=1000)) == 5

    async def test_limit_counts_valid_agents_not_scanned_keys(self) -> None:
        """limit 是有效 Agent 数上限：损坏与过期键不占名额（扫描 4 个键、2 个有效 + limit=2 → 返回 2 个）."""
        healthy = [_make_agent(), _make_agent()]
        values: dict[str, str | None] = {
            build_key("agent", str(uuid.uuid4())): "{damaged",
            build_key("agent", str(uuid.uuid4())): None,
        }
        values.update({build_key("agent", str(agent.agent_id)): _stored(agent) for agent in healthy})
        repo, _, _ = _make_listing_repo(values)

        listed = await repo.list_all(limit=2)

        assert {str(agent.agent_id) for agent in listed} == {str(agent.agent_id) for agent in healthy}

    async def test_damaged_entry_is_skipped_without_leaking_raw_json(self, caplog: pytest.LogCaptureFixture) -> None:
        """单条损坏（JSON 不可解析）跳过并记警告——日志只含键与异常类名，不含原始 JSON."""
        damaged_key = build_key("agent", str(uuid.uuid4()))
        secret_payload = "{not-json SECRET-PAYLOAD-MARKER"
        healthy = _make_agent()
        values = {damaged_key: secret_payload, build_key("agent", str(healthy.agent_id)): _stored(healthy)}
        repo, _, _ = _make_listing_repo(values)

        with caplog.at_level(logging.WARNING, logger="src.infrastructure.storage.redis.redis_agent_repository"):
            listed = await repo.list_all()

        assert [str(agent.agent_id) for agent in listed] == [str(healthy.agent_id)]
        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert damaged_key in warnings[0].getMessage()
        assert "JSONDecodeError" in warnings[0].getMessage()
        assert "SECRET-PAYLOAD-MARKER" not in warnings[0].getMessage()

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("name", None),
            ("description", 123),
            ("failure_reason", None),
            ("updated_at", "2026-12-10T09:30:00"),
            ("created_at", "2026-12-10T09:30:00"),
        ],
        ids=["name-null", "description-int", "failure_reason-null", "updated_at-naive", "created_at-naive"],
    )
    async def test_entry_with_type_drifted_field_is_skipped_as_damaged(
        self, field: str, value: Any, caplog: pytest.LogCaptureFixture
    ) -> None:
        """类型漂移（自由文本字段非 str、时间戳无时区）按损坏跳过，且不占 limit 名额.

        ``Agent`` 实体不校验这些字段——漂移条目若穿出：``name`` 非 str 要到响应模型的字符串校验处才令整个
        仪表盘 422；无时区时间戳与正常条目混排时排序键不可比、单条时 DTO 的带时区守卫抛 242——都令
        ``agents`` 整段降级（违背「不因一条坏数据让整段失败」）。日志只含键与异常类名。

        夹具取三条漂移条目配 ``limit=1``：漂移条目不占名额 → 三条都被检查、各留一条警告、返回空列表
        （与枚举顺序无关——端口契约不约定返回顺序；若漂移条目占了名额，循环在第一条后即停）。
        """
        from src.infrastructure.utils import json_dumps, json_loads

        template = json_loads(_stored(_make_agent()))
        values: dict[str, str | None] = {}
        for _ in range(3):
            drifted = dict(template)
            drifted["agent_id"] = str(uuid.uuid4())
            drifted[field] = value
            values[build_key("agent", drifted["agent_id"])] = json_dumps(drifted)
        drifted_keys = tuple(values)
        repo, _, _ = _make_listing_repo(values)

        with caplog.at_level(logging.WARNING, logger="src.infrastructure.storage.redis.redis_agent_repository"):
            listed = await repo.list_all(limit=1)

        assert listed == [], "漂移条目不占 limit 名额——名额不会被漂移条目消耗"
        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 3
        assert all("TypeError" in record.getMessage() for record in warnings)
        assert {key for key in drifted_keys if any(key in record.getMessage() for record in warnings)} == set(drifted_keys)

    async def test_expired_key_is_skipped_silently(self, caplog: pytest.LogCaptureFixture) -> None:
        """hget 得 None（键在扫描后过期）静默跳过、不计损坏、不记日志."""
        healthy = _make_agent()
        values = {build_key("agent", str(uuid.uuid4())): None, build_key("agent", str(healthy.agent_id)): _stored(healthy)}
        repo, _, _ = _make_listing_repo(values)

        with caplog.at_level(logging.WARNING, logger="src.infrastructure.storage.redis.redis_agent_repository"):
            listed = await repo.list_all()

        assert [str(agent.agent_id) for agent in listed] == [str(healthy.agent_id)]
        assert not [record for record in caplog.records if record.levelno >= logging.WARNING]

    async def test_redis_failure_is_wrapped_as_storage_error(self) -> None:
        """SCAN 阶段的 Redis 故障包装 StorageError（103）且保留 cause."""
        repo, _, _ = _make_listing_repo({}, scan_error=ConnectionError("redis down"))

        with pytest.raises(StorageError) as exc_info:
            await repo.list_all()
        assert exc_info.value.code == "EXCEPTION_103"
        assert isinstance(exc_info.value.cause, ConnectionError)

    async def test_empty_keyspace_returns_empty_list(self) -> None:
        """键空间无 Agent 键：返回空列表（不建 pipeline）."""
        repo, _, pipes = _make_listing_repo({})

        assert await repo.list_all() == []
        assert pipes == []
