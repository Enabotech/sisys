"""Schemathesis 共享运行态辅助（Story 7-6，非测试辅助模块）。

承载 Schemathesis 3.39.16 运行态契约测试的全部进程级隔离与传输基础设施（Task 0.4 实证探针结论）：

- **OAS 3.1 与 UUID 格式**：模块加载期调用 ``schemathesis.experimental.OPEN_API_3_1.enable()`` 与
  ``schemathesis.openapi.format("uuid", st.uuids().map(str))``（不覆写内置 ``date-time``）。
- **导入期零副作用**：模块顶层不调用 ``create_app()``；测试模块以 ``from_pytest_fixture`` 延迟加载。
- **持久传输**：``no_lifespan_asgi(app, peer_ip)`` 拦截 lifespan 握手并为 ``http`` 作用域注入对端 IP；
  ``PersistentASGITransport`` 持有夹具级唯一 ``StarletteTestClient``（进入上下文 = 单 portal 单事件循环，
  实测未入上下文时每请求新建 portal 致 Redis 客户端跨循环返 ``EXCEPTION_303``），
  ``base_url`` 为 ``None`` 时回退 ``case.get_full_base_url()``（实测缺失回退会得到 ``file://`` URL）。
- **全量 Resolver 快照 + 7 步逆序 teardown**：保留 ``PRESERVED_SINGLETON_PORTS``（10 项），弹出其余
  ``_instances`` 并暂存/清空 ``_scoped_context``；teardown 顺序：关闭新建连接池（portal 存活期）→ 退出
  TestClient → 还原快照 → ``MonkeyPatch.undo()`` → 销毁临时库 → 清理限流键 → 汇总异常。
- **确定性**：Hypothesis 命名 profile ``sisys_contract``（``derandomize=True``，``SISYS_CONTRACT_MAX_EXAMPLES`` 缺省 25）。

Author: SISYS Team
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, MutableMapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import hypothesis.strategies as st
import schemathesis
from hypothesis import HealthCheck, given, settings
from schemathesis.experimental import OPEN_API_3_1
from schemathesis.generation import GenerationConfig
from schemathesis.internal.result import Ok
from schemathesis.transports import RequestsTransport
from starlette_testclient import TestClient

from tests.contracts.test_api_contract_openapi_conformance import (
    _PENDING_OPERATION_IDS,
    _RUNTIME_OPERATION_IDS,
)

OPEN_API_3_1.enable()  # 实测 3.39.16 默认拒绝加载 OAS 3.1（SchemaError）
schemathesis.openapi.format("uuid", st.uuids().map(str))

_REPO_ROOT = Path(__file__).resolve().parents[2]
MAIN_SPEC_PATH = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
_ALEMBIC_INI = _REPO_ROOT / "deploy" / "postgresql" / "alembic" / "alembic.ini"
_TEST_JWT_SECRET = "sisys-contract-runtime-test-secret-min-32-chars"  # pragma: allowlist secret
_UNREACHABLE_EMBEDDING_URL = "http://127.0.0.1:9/v1"
_PEER_NETWORK = "198.18.0.0/15"
CONTRACT_PROFILE = "sisys_contract"
DEFAULT_MAX_EXAMPLES = 25

settings.register_profile(
    CONTRACT_PROFILE,
    max_examples=int(os.getenv("SISYS_CONTRACT_MAX_EXAMPLES", str(DEFAULT_MAX_EXAMPLES))),
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much],
)
CONTRACT_SETTINGS = settings.get_profile(CONTRACT_PROFILE)

# 进程级全局资源与 bootstrap 事件处理器——快照时保留、不关闭
PRESERVED_SINGLETON_PORTS: tuple[str, ...] = (
    "document_version_handler",
    "chunk_indexing_handler",
    "semantic_chunking_handler",
    "archive_validity_handler",
    "udmr_handler",
    "cost_metrics_handler",
    "event_listener",
    "agent_tracing",
    "metrics",
    "latency_metrics",
)

# 认证层排除集（16 项，按 operationId 索引；每项附原因）
STATEFUL_EXCLUDED_OPERATIONS: dict[str, str] = {
    "generatePlan": "触发 LLM 规划调用（CI 无凭据必然 5xx，属性测试成本不可控）",
    "runAgent": "触发 Agent 运行时 LLM 调用",
    "executeTool": "触发 Docker 沙箱与外部工具执行",
    "evaluateSearch": "触发 LLM 相关性评估",
    "generateSummary": "触发 LLM 摘要生成",
    "traceClaim": "触发 LLM 溯源生成",
    "recoverCheckpoint": "写共享检查点存储且触发 LangGraph 恢复",
    "parseDocument": "触发文档解析管线（MinIO + 解析引擎）",
    "listCrawlerFormats": "依赖外部爬虫服务 :8900（CI 恒 503）",
    "submitCrawlerTask": "依赖外部爬虫服务 :8900（CI 恒 503）",
    "getCrawlerTask": "依赖外部爬虫服务 :8900（CI 恒 503）",
    "cancelCrawlerTask": "依赖外部爬虫服务 :8900（CI 恒 503）",
    "archivePlan": "写共享 MinIO 桶",
    "uploadDocument": "写共享 MinIO 桶",
    "uploadDocumentsBatch": "写共享 MinIO 桶",
    "initChunkedUpload": "写共享 MinIO 桶（分片会话）",
}

# 双守卫必然 2xx 基线：14 个受保护 + 3 个透传
MUST_SUCCEED_PROTECTED: tuple[str, ...] = (
    "getCurrentUser",
    "listRoles",
    "getSystemDashboard",
    "getAccessibilityPreferences",
    "resetAccessibilityPreferences",
    "getAccessibilityTokens",
    "runArchiveStalenessCheck",
    "queryBlmChainTrace",
    "listCheckpoints",
    "searchAuditLogs",
    "archiveAuditLogs",
    "refreshDictionary",
    "listDictionarySnapshots",
    "createDictionarySnapshot",
)
MUST_SUCCEED_PASSTHROUGH: tuple[str, ...] = ("getSystemHealth", "getSystemMetrics", "logout")

# 慢操作控例（主 schema 剔除后由专属用例覆盖）
OPERATION_MAX_EXAMPLES: dict[str, int] = {"getSystemDashboard": 1, "login": 5}

# Negative 四桶（互斥完备 11 + 7 + 26 + 12 == 56；初版由输入形态机械推导，Task 6.5 固定种子实测冻结）
NATIVE_NEGATIVE_OPERATIONS: frozenset[str] = frozenset(
    {
        "addDictionaryEntry",
        "archiveAuditLogs",
        "assignRolePermissions",
        "createRole",
        "login",
        "refreshToken",
        "updateAccessibilityPreferences",
        "validateAccessibilityContrast",
        "validateAccessibilityHtml",
        "verifyAuditIntegrity",
        "uploadChunkedPart",
    }
)
B1_QUERY_ONLY_OPERATIONS: frozenset[str] = frozenset(
    {
        "getAccessibilityTokens",
        "listArchiveEntries",
        "listDictionaryEntries",
        "searchAuditLogs",
        "getAuditArchiveStatus",
        "listCheckpoints",
        "queryBlmChainTrace",
    }
)
B2_PATH_PARAMETER_OPERATIONS: frozenset[str] = frozenset(
    {
        "abortCanary",
        "completeChunkedUpload",
        "deleteDictionaryEntry",
        "deleteRole",
        "exportPlanReport",
        "getArchiveEntry",
        "getAuditLog",
        "getCheckpointDetail",
        "getDocument",
        "getDocumentCitations",
        "getPlanStatus",
        "getPlanTrace",
        "getRole",
        "getToolSchema",
        "getToolVersionTraffic",
        "listArchiveEntriesByPlan",
        "listDocumentVersions",
        "listToolVersions",
        "publishToolVersion",
        "registerToolVersion",
        "revokeRolePermission",
        "rollbackDictionary",
        "rollbackToolVersion",
        "updateArchiveValidity",
        "updateDictionaryEntry",
        "updateRole",
    }
)
B3_ZERO_INPUT_OPERATIONS: frozenset[str] = frozenset(
    {
        "logout",
        "createDictionarySnapshot",
        "getAccessibilityPreferences",
        "getCurrentUser",
        "getSystemDashboard",
        "getSystemHealth",
        "getSystemMetrics",
        "listDictionarySnapshots",
        "listRoles",
        "refreshDictionary",
        "resetAccessibilityPreferences",
        "runArchiveStalenessCheck",
    }
)

# 原生 Negative 检查显式允许的拒绝状态码（Schemathesis 缺省集不含本 API 真实使用的 410）
NEGATIVE_ALLOWED_STATUSES: tuple[str, ...] = ("400", "401", "403", "404", "406", "410", "422", "428", "5xx")

IMPLEMENTED_OPERATION_IDS: frozenset[str] = frozenset(_RUNTIME_OPERATION_IDS.values())
AUTHENTICATED_OPERATION_IDS: frozenset[str] = IMPLEMENTED_OPERATION_IDS - frozenset(STATEFUL_EXCLUDED_OPERATIONS)
PENDING_OPERATION_IDS: frozenset[str] = frozenset(_PENDING_OPERATION_IDS.values())


def operation_id_of(operation: Any) -> str | None:
    """读取 ``APIOperation.definition.raw['operationId']``。"""
    return getattr(getattr(operation, "definition", None), "raw", {}).get("operationId")


def fresh_peer() -> str:
    """生成 ``198.18.x.y`` 对端 IP（``uuid4().int`` 派生防多进程碰撞）。"""
    value = uuid.uuid4().int
    return f"198.18.{(value >> 8) & 0xFF}.{((value & 0xFE) | 1) & 0xFF}"


class _WrappedASGI:
    """拦截 lifespan 握手并为 ``http`` 作用域注入 ``scope['client']`` 的 ASGI 包装。

    指定 ``peer_header`` 时按请求头取对端 IP（缺省回退 ``peer_ip``）——并发用例各用独立对端 IP 共用单 portal。
    """

    def __init__(self, inner: Any, peer_ip: str, peer_header: bytes | None = None) -> None:
        self._inner = inner
        self._peer = peer_ip
        self._peer_header = peer_header

    async def __call__(self, scope: MutableMapping[str, Any], receive: Callable[[], Any], send: Callable[[Any], Any]) -> None:
        if scope.get("type") == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope.get("type") == "http":
            peer = self._peer
            if self._peer_header is not None:
                peer = next((value.decode() for name, value in scope.get("headers") or [] if name == self._peer_header), peer)
            scope["client"] = (peer, 50000)
        await self._inner(scope, receive, send)


def no_lifespan_asgi(app: Any, peer_ip: str, *, peer_header: bytes | None = None) -> _WrappedASGI:
    """包装真实应用（非 ``FastAPI`` 实例，规避 ``fixups.fast_api`` 破坏 OAS 3.1）。"""
    return _WrappedASGI(app, peer_ip, peer_header)


class PersistentASGITransport(RequestsTransport):
    """夹具级单 ``StarletteTestClient`` 传输（单 portal 单事件循环；进入上下文期 lifespan 被拦截）。"""

    def __init__(self, wrapped_app: Any) -> None:
        super().__init__()
        self.app = wrapped_app
        self._client = TestClient(wrapped_app, raise_server_exceptions=False, base_url="http://testserver")
        self._entered = False

    def start(self) -> None:
        """进入 TestClient 上下文（建立唯一 portal）。"""
        if not self._entered:
            self._client.__enter__()
            self._entered = True

    def stop(self) -> None:
        """退出 TestClient 上下文（关闭 BlockingPortal）。"""
        if self._entered:
            self._client.__exit__(None, None, None)
            self._entered = False

    @property
    def portal(self) -> Any:
        """暴露 portal 以便在存活期关闭新建连接池。"""
        return getattr(self._client, "portal", None)

    @property
    def client(self) -> TestClient:
        """夹具级唯一 ``StarletteTestClient``（单 portal；线程安全地并发发起请求）。"""
        return self._client

    def send(
        self,
        case: Any,
        *,
        session: Any = None,
        base_url: str | None = None,
        headers: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        cookies: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        if case.query:
            case.query = _without_null_query_params(case)
        if base_url is None:
            base_url = case.get_full_base_url()
        return super().send(
            case, session=self._client, base_url=base_url, headers=headers, params=params, cookies=cookies, **kwargs
        )


def _is_nullable_query_parameter(operation: Any, name: str) -> bool:
    """查询参数声明是否可空（OpenAPI 3.1 ``type`` 数组含 ``"null"``）."""
    parameter = operation.get_parameter(name, "query")
    schema = (getattr(parameter, "definition", None) or {}).get("schema") or {}
    declared = schema.get("type")
    declared_types = declared if isinstance(declared, list) else [declared]
    return "null" in declared_types


def _without_null_query_params(case: Any) -> dict[str, Any]:
    """可空查询参数的 ``None`` 还原为「省略」（HTTP 查询串无 null 字面量）.

    Schemathesis 对 query 参数做 JSON 化（``None → "null"``、httpx 则把 ``None`` 序列化为空串），
    FastAPI 会把 ``"null"`` 当作字符串解析——可空 ``date-time`` 参数因此被拒 400。
    """
    operation = case.operation
    return {
        key: value
        for key, value in case.query.items()
        if value is not None and not (value == "null" and _is_nullable_query_parameter(operation, key))
    }


_RATE_LIMIT_TIERS = ("IP", "AUTH", "USER", "USER_UPLOAD")
WIDENED_RATE_LIMITS: dict[str, str] = {
    f"GATEWAY_RATE_LIMIT_{tier}_{metric}": "1000000"
    for tier in _RATE_LIMIT_TIERS
    for metric in ("REQUESTS_PER_MINUTE", "BURST")
}
TINY_RATE_LIMITS: dict[str, str] = {
    f"GATEWAY_RATE_LIMIT_{tier}_{metric}": "1" for tier in _RATE_LIMIT_TIERS for metric in ("REQUESTS_PER_MINUTE", "BURST")
}


def apply_contract_environment(
    mp: Any, *, metrics_networks: str | None = None, rate_limits: dict[str, str] | None = None
) -> None:
    """注入契约测试环境变量（JWT 密钥、4 档 8 个限流、指标白名单网络、嵌入地址）。"""
    if len(os.environ.get("JWT_SECRET_KEY", "")) < 32:
        mp.setenv("JWT_SECRET_KEY", _TEST_JWT_SECRET)
    for key, value in (rate_limits or WIDENED_RATE_LIMITS).items():
        mp.setenv(key, value)
    mp.setenv("GATEWAY_METRICS_ALLOWED_NETWORKS", metrics_networks or f"127.0.0.0/8,{_PEER_NETWORK}")
    mp.setenv("EMBEDDING_API_URL", _UNREACHABLE_EMBEDDING_URL)


@dataclass
class ResolverSnapshot:
    """全量 Resolver 快照（保留 10 个进程级 SINGLETON）。"""

    resolver: Any
    instances: dict[str, Any] = field(default_factory=dict)
    scoped: dict[str, Any] = field(default_factory=dict)


def stash_resolver() -> ResolverSnapshot:
    """暂存并弹出非保留 SINGLETON 实例，清空 SCOPED 上下文（严禁 ``clear_singleton()`` 直接丢弃）。"""
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    snapshot = ResolverSnapshot(resolver=resolver)
    instances: dict[str, Any] = getattr(resolver, "_instances", {})
    for name in list(instances):
        if name not in PRESERVED_SINGLETON_PORTS:
            snapshot.instances[name] = instances.pop(name)
    scoped: dict[str, Any] = getattr(resolver, "_scoped_context", {})
    for name in list(scoped):
        snapshot.scoped[name] = scoped.pop(name)
    return snapshot


_POOL_CLOSE_ATTRIBUTES: tuple[str, ...] = ("close", "dispose", "aclose", "disconnect")


async def close_new_pools(snapshot: ResolverSnapshot) -> None:
    """仅关闭本夹具新建的连接池（对比快照中保留实例）；单步失败不阻断后续清理。"""
    resolver = snapshot.resolver
    instances: dict[str, Any] = getattr(resolver, "_instances", {})
    scoped: dict[str, Any] = getattr(resolver, "_scoped_context", {})
    current = {**scoped, **instances}
    for name, instance in current.items():
        if name in PRESERVED_SINGLETON_PORTS or snapshot.instances.get(name) is instance:
            continue
        for attribute in _POOL_CLOSE_ATTRIBUTES:
            target = getattr(instance, attribute, None)
            if callable(target):
                try:
                    result = target()
                    if asyncio.iscoroutine(result):
                        await result
                except Exception:
                    pass
                break
    for name in list(scoped):
        scoped.pop(name)
    for name in list(instances):
        if name not in PRESERVED_SINGLETON_PORTS:
            instances.pop(name)


def restore_resolver(snapshot: ResolverSnapshot) -> None:
    """还原 ``_instances`` / ``_scoped_context`` 快照。"""
    instances: dict[str, Any] = getattr(snapshot.resolver, "_instances", {})
    scoped: dict[str, Any] = getattr(snapshot.resolver, "_scoped_context", {})
    instances.update(snapshot.instances)
    scoped.update(snapshot.scoped)


def build_contract_app() -> Any:
    """构造真实 ``create_app()``（调用方须先注入环境变量并完成 Resolver 快照）。"""
    from src.entrypoints.api_app import create_app

    return create_app()


def load_contract_schema(wrapped_app: Any) -> Any:
    """以静态规范为契约源加载 schema（不覆写 ``base_url`` 复用 ``/api/v1``）并剔除待实现白名单。"""
    schema = schemathesis.from_path(
        MAIN_SPEC_PATH,
        app=wrapped_app,
        validate_schema=True,
        generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False),
    )
    return schema.exclude(operation_id=sorted(PENDING_OPERATION_IDS))


def exclude_operations(schema: Any, operation_ids: frozenset[str] | set[str]) -> Any:
    """按 ``operationId`` 剔除操作（``exclude()`` 返回新实例）。"""
    return schema.exclude(operation_id=sorted(operation_ids))


def iter_ok_operations(schema: Any) -> Iterator[Any]:
    """遍历 ``get_all_operations()`` 的 ``Ok`` 分支（``Err`` 跳过）。"""
    for result in schema.get_all_operations():
        if isinstance(result, Ok):
            yield result.ok()


def schema_operation_ids(schema: Any) -> set[str]:
    """schema 内全部 ``operationId`` 集合。"""
    return {op_id for op in iter_ok_operations(schema) if isinstance(op_id := operation_id_of(op), str)}


def operation_by_id(schema: Any, operation_id: str) -> Any:
    """按 ``operationId`` 在 schema 中定位操作（不在集合内即 ``StopIteration``——冻结表陈旧的红信号）。"""
    return next(op for op in iter_ok_operations(schema) if operation_id_of(op) == operation_id)


def run_examples(operation: Any, runner: Callable[[Any], None], *, max_examples: int = DEFAULT_MAX_EXAMPLES) -> None:
    """在 Hypothesis 内对操作策略逐例执行 ``runner``（确定性 profile：固定种子、无 deadline）。

    每个操作是独立 pytest 测试节点（经 ``operationId`` 参数化），不使用 ``from_pytest_fixture`` 懒加载——
    该路径经 ``pytest_subtests`` 把每个操作报成子测试（本项目无 subtests 先例与规划）。失败时由 Hypothesis
    自动收缩为最小复现用例后抛出。
    """
    profile = settings.get_profile(CONTRACT_PROFILE)

    @settings(parent=profile, max_examples=max_examples)
    @given(case=operation.as_strategy())
    def _examples(case: Any) -> None:
        runner(case)

    _examples()


def issue_admin_token(*, username: str | None = None) -> tuple[str, str]:
    """经真实 ``JWTService(load_auth_config())`` 签发管理员令牌（``username`` ≤ 100 字符）；返回 ``(token, user_id)``。"""
    from src.infrastructure.config.auth import load_auth_config
    from src.infrastructure.security.jwt_service import JWTService

    user_id = uuid.uuid4()
    token_username = (username or f"contract-admin-{user_id.hex[:12]}")[:100]
    token = JWTService(load_auth_config()).create_access_token(user_id=user_id, username=token_username, roles=["admin"])
    return token, str(user_id)


def ensure_case_headers(case: Any) -> Any:
    """规避 3.39.16 ``ignored_auth → _set_auth_for_case`` 对 ``None`` 抛 ``TypeError``。"""
    if case.headers is None:
        case.headers = {}
    return case


def call_with_token(case: Any, token: str) -> Any:
    """带令牌调用并执行全部默认检查。"""
    ensure_case_headers(case)
    return case.call_and_validate(headers={**case.headers, "Authorization": f"Bearer {token}"})


async def _delete_rate_limit_keys(pattern: str) -> None:
    """按模式扫描并删除网关限流键。"""
    from src.infrastructure.config.redis import RedisConfig
    from src.infrastructure.storage.redis.redis_manager import RedisManager

    manager = RedisManager(RedisConfig.from_env())
    try:
        client = await manager.get_client()
        keys = [
            key async for key in client.scan_iter(match=pattern, count=500) if isinstance(key, bytes) or isinstance(key, str)
        ]
        if keys:
            await client.delete(*keys)
    finally:
        await manager.close()


def clear_rate_limit_keys(*, peer_ip: str, user_id: str | None = None) -> None:
    """清理本次 ``peer_ip`` / ``user_id`` 的 Redis 限流键（独立事件循环）。"""
    patterns = [f"gateway_ratelimit*ip:{peer_ip}*"]
    if user_id:
        patterns.append(f"gateway_ratelimit*user:{user_id}*")

    async def _run() -> None:
        for pattern in patterns:
            await _delete_rate_limit_keys(pattern)

    asyncio.run(_run())


def postgres_env(database: str) -> dict[str, str]:
    """组装覆写目标库的 5 个 ``POSTGRES_*`` 环境变量。"""
    from src.infrastructure.config.postgresql import PostgreSQLConfig

    config = PostgreSQLConfig.from_env()
    return {
        "POSTGRES_HOST": config.host,
        "POSTGRES_PORT": str(config.port),
        "POSTGRES_USERNAME": config.username,
        "POSTGRES_PASSWORD": config.password,
        "POSTGRES_DATABASE": database,
    }


def _admin_url() -> str:
    from src.infrastructure.config.postgresql import PostgreSQLConfig

    config = PostgreSQLConfig.from_env()
    return f"postgresql+asyncpg://{config.username}:{config.password}@{config.host}:{config.port}/postgres"


def create_temp_database(prefix: str) -> str:
    """在管理连接上创建临时库 ``sisys_contract_<prefix>_<uuid8>``；无权限抛 ``sqlalchemy.exc.ProgrammingError``。"""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    database = f"sisys_contract_{prefix}_{uuid.uuid4().hex[:8]}"

    async def _run() -> None:
        engine = create_async_engine(_admin_url(), isolation_level="AUTOCOMMIT", poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                await conn.execute(sa.text(f'CREATE DATABASE "{database}"'))
        finally:
            await engine.dispose()

    asyncio.run(_run())
    return database


def drop_temp_database(database: str) -> None:
    """删除临时库（``WITH (FORCE)``）。"""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    async def _run() -> None:
        engine = create_async_engine(_admin_url(), isolation_level="AUTOCOMMIT", poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                await conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
        finally:
            await engine.dispose()

    asyncio.run(_run())


def alembic_command(database: str, *args: str, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    """对临时库执行 alembic 子进程命令。"""
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(_ALEMBIC_INI), *args],
        cwd=str(_REPO_ROOT),
        env={**os.environ, **postgres_env(database)},
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def alembic_upgrade(database: str, *, target: str = "head") -> None:
    """升级临时库到目标版本，失败抛 ``RuntimeError``。"""
    proc = alembic_command(database, "upgrade", target)
    if proc.returncode != 0:
        raise RuntimeError(f"alembic upgrade {target} 失败:\n{proc.stdout}\n{proc.stderr}")


def service_reachable(*, redis: bool = False, postgres: bool = False) -> bool:
    """按需探活 Redis / PostgreSQL（不可达返回 ``False``，供动态 ``pytest.skip``）。"""
    try:
        if redis:
            import redis.asyncio as redis_asyncio

            from src.infrastructure.config.redis import RedisConfig

            config = RedisConfig.from_env()

            async def _ping_redis() -> None:
                client = redis_asyncio.Redis(host=config.host, port=config.port, decode_responses=True)
                try:
                    await client.ping()
                finally:
                    await client.close()

            asyncio.run(_ping_redis())
        if postgres:
            import sqlalchemy as sa
            from sqlalchemy.ext.asyncio import create_async_engine
            from sqlalchemy.pool import NullPool

            async def _ping_pg() -> None:
                engine = create_async_engine(_admin_url(), poolclass=NullPool)
                try:
                    async with engine.connect() as conn:
                        await conn.execute(sa.text("SELECT 1"))
                finally:
                    await engine.dispose()

            asyncio.run(_ping_pg())
        return True
    except Exception:
        return False


@dataclass
class ContractRuntime:
    """契约运行态上下文（应用 / 传输 / 对端 IP / 临时库 / 快照）。"""

    app: Any
    transport: PersistentASGITransport
    peer_ip: str
    database: str | None
    snapshot: ResolverSnapshot

    @property
    def wrapped_app(self) -> Any:
        """已包装（lifespan 拦截 + 对端注入）的 ASGI 应用。"""
        return self.transport.app

    def load_schema(self) -> Any:
        """加载剔除待实现白名单的契约 schema 并绑定持久传输。"""
        schema = load_contract_schema(self.wrapped_app)
        schema.transport = self.transport
        return schema

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """经夹具级 TestClient（单 portal）发起真实请求（``path`` 为 ``/api/v1`` 起始的有效路径）。"""
        return self.transport.client.request(method, path, **kwargs)


@contextmanager
def contract_runtime(
    *,
    with_temp_database: bool = False,
    rate_limits: dict[str, str] | None = None,
    metrics_networks: str | None = None,
    peer_header: bytes | None = None,
) -> Iterator[ContractRuntime]:
    """契约运行态夹具：环境注入 → [临时库 + alembic] → Resolver 快照 → 真实应用 → 持久传输 → 7 步逆序 teardown。

    ``peer_header``：给定请求头名时，对端 IP 取自该请求头（缺省回退夹具对端 IP）——并发用例各用独立
    ``fresh_peer()`` 经同一 portal 发请求（限流按 IP 分桶）。
    """
    import pytest

    mp = pytest.MonkeyPatch()
    peer_ip = fresh_peer()
    snapshot: ResolverSnapshot | None = None
    database: str | None = None
    transport: PersistentASGITransport | None = None
    errors: list[Exception] = []
    try:
        apply_contract_environment(mp, metrics_networks=metrics_networks, rate_limits=rate_limits)
        for key, value in (rate_limits or {}).items():
            mp.setenv(key, value)
        if with_temp_database:
            database = create_temp_database("st")
            for key, value in postgres_env(database).items():
                mp.setenv(key, value)
            alembic_upgrade(database)
        snapshot = stash_resolver()
        app = build_contract_app()
        transport = PersistentASGITransport(no_lifespan_asgi(app, peer_ip, peer_header=peer_header))
        transport.start()
        yield ContractRuntime(app=app, transport=transport, peer_ip=peer_ip, database=database, snapshot=snapshot)
    finally:
        # ① portal 存活期仅关闭本夹具新建连接池
        if transport is not None and snapshot is not None:
            portal = transport.portal
            try:
                if portal is not None:
                    portal.call(close_new_pools, snapshot)
                else:
                    asyncio.run(close_new_pools(snapshot))
            except Exception as exc:
                errors.append(exc)
        # ② 退出 TestClient（BlockingPortal）
        if transport is not None:
            try:
                transport.stop()
            except Exception as exc:
                errors.append(exc)
        # ③ 还原 _instances / _scoped_context
        if snapshot is not None:
            try:
                restore_resolver(snapshot)
            except Exception as exc:
                errors.append(exc)
        # ④ MonkeyPatch.undo()
        try:
            mp.undo()
        except Exception as exc:
            errors.append(exc)
        # ⑤ 销毁临时库
        if database is not None:
            try:
                drop_temp_database(database)
            except Exception as exc:
                errors.append(exc)
        # ⑥ 清理本次 peer_ip 限流键
        try:
            clear_rate_limit_keys(peer_ip=peer_ip)
        except Exception as exc:
            errors.append(exc)
        # ⑦ 汇总异常
        if errors:
            raise errors[0]


def domain_error_validator(spec: Mapping[str, Any]) -> Any:
    """构造静态 ``DomainErrorResponse`` 的 JSON Schema 2020-12 校验器。"""
    import jsonschema

    root = {"$ref": "#/components/schemas/DomainErrorResponse", "components": spec["components"]}
    return jsonschema.Draft202012Validator(root)


def _deref(spec: Mapping[str, Any], node: Any) -> Any:
    """解析节点自身的 ``$ref``（``#/components/...``）；非引用原样返回。"""
    if isinstance(node, dict) and "$ref" in node:
        target: Any = spec
        for part in str(node["$ref"])[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        return target
    return node


def _validate_against(spec: Mapping[str, Any], schema: Mapping[str, Any], value: Any) -> list[str]:
    """以静态 ``components`` 为引用根校验单个值，返回违规消息列表。"""
    import jsonschema

    validator = jsonschema.Draft202012Validator({**schema, "components": spec["components"]})
    return [f"{error.json_path}: {error.message}" for error in validator.iter_errors(value)]


def _multipart_view(body: Any) -> Any:
    """multipart 用例体中的 ``bytes`` 部件按 ``format: binary`` 语义映射为字符串以便 schema 校验。"""
    if isinstance(body, dict):
        return {key: value.decode("latin-1") if isinstance(value, bytes) else value for key, value in body.items()}
    return body


def schema_violations(spec: Mapping[str, Any], operation: Any, case: Any) -> list[str]:
    """判定用例的请求数据是否违反静态契约（body + query + path + header），返回违规消息列表。

    Schemathesis 原生 Negative 在 ``additionalProperties`` 未约束（``true``）的对象上仍会生成「额外属性」变异体，
    这类用例按契约实为合法输入（服务端 2xx 正确）；真实漏网定义为「契约非法输入被 2xx 接受」，据此区分。
    """
    from schemathesis.transports import NOT_SET

    raw = operation.definition.raw
    path_item = spec["paths"][operation.path]
    declared: dict[str, dict[str, Mapping[str, Any]]] = {"query": {}, "path": {}, "header": {}, "cookie": {}}
    required: dict[str, set[str]] = {"query": set(), "path": set(), "header": set(), "cookie": set()}
    for parameter in [*path_item.get("parameters", []), *raw.get("parameters", [])]:
        parameter = _deref(spec, parameter)
        location, name = parameter["in"], parameter["name"]
        declared[location][name] = parameter.get("schema") or {}
        if parameter.get("required"):
            required[location].add(name)

    violations: list[str] = []
    containers = {"query": case.query, "path": case.path_parameters, "header": case.headers or {}, "cookie": case.cookies or {}}
    for location, values in containers.items():
        values = values or {}
        for name in required[location] - set(values):
            violations.append(f"{location} 参数 {name} 缺失（必填）")
        for name, schema in declared[location].items():
            if name in values:
                violations.extend(
                    f"{location} 参数 {name}: {message}" for message in _validate_against(spec, schema, values[name])
                )

    if case.body is not NOT_SET:
        request_body = _deref(spec, raw.get("requestBody") or {})
        content = request_body.get("content") or {}
        media_type = case.media_type or next(iter(content), None)
        body_schema = (content.get(media_type) or {}).get("schema")
        if body_schema is not None:
            body = _multipart_view(case.body) if media_type != "application/json" else case.body
            violations.extend(f"body: {message}" for message in _validate_against(spec, body_schema, body))
    return violations


_CAMEL_PATTERN = re.compile(r"^[a-z][a-zA-Z0-9]*$")


def is_lower_camel(value: str) -> bool:
    """小驼峰判定（``^[a-z][a-zA-Z0-9]*$``）。"""
    return bool(_CAMEL_PATTERN.fullmatch(value))


@asynccontextmanager
async def async_contract_runtime() -> AsyncIterator[ContractRuntime]:
    """``contract_runtime`` 的异步封装（供 asyncio 自动模式用例按需使用）。"""
    with contract_runtime() as runtime:
        yield runtime


__all__ = [
    "AUTHENTICATED_OPERATION_IDS",
    "B1_QUERY_ONLY_OPERATIONS",
    "B2_PATH_PARAMETER_OPERATIONS",
    "B3_ZERO_INPUT_OPERATIONS",
    "CONTRACT_PROFILE",
    "CONTRACT_SETTINGS",
    "ContractRuntime",
    "IMPLEMENTED_OPERATION_IDS",
    "MUST_SUCCEED_PASSTHROUGH",
    "MUST_SUCCEED_PROTECTED",
    "NEGATIVE_ALLOWED_STATUSES",
    "NATIVE_NEGATIVE_OPERATIONS",
    "OPERATION_MAX_EXAMPLES",
    "PENDING_OPERATION_IDS",
    "PRESERVED_SINGLETON_PORTS",
    "PersistentASGITransport",
    "STATEFUL_EXCLUDED_OPERATIONS",
    "alembic_command",
    "alembic_upgrade",
    "apply_contract_environment",
    "build_contract_app",
    "call_with_token",
    "clear_rate_limit_keys",
    "close_new_pools",
    "contract_runtime",
    "create_temp_database",
    "domain_error_validator",
    "drop_temp_database",
    "ensure_case_headers",
    "exclude_operations",
    "fresh_peer",
    "is_lower_camel",
    "issue_admin_token",
    "iter_ok_operations",
    "load_contract_schema",
    "no_lifespan_asgi",
    "operation_by_id",
    "operation_id_of",
    "postgres_env",
    "restore_resolver",
    "run_examples",
    "schema_operation_ids",
    "schema_violations",
    "service_reachable",
    "stash_resolver",
]
