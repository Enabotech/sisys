"""Story 7-4 — 健康度仪表盘验收测试（BDD 步骤实现）。

真实服务声明：
    - HTTP 级场景经 ``create_app()`` 全量装配（网关中间件 + 会话中间件 + 真实认证服务），
      ``httpx.ASGITransport`` 跑在文件级共享事件循环上；PostgreSQL、Redis 不可达时
      ``pytest.skip`` 动态跳过；全程不使用替身与间谍。
    - admin 令牌取「真实用户行 + 真实 ``JWTService`` 签发的 roles=["admin"] 令牌」（共享库无预置
      admin 角色行——7-3 先例）；Agent、账本、发件箱、死信、评估快照与异常计数全部经真实端口写入。
    - span 观察用 OTel SDK 自带的 ``InMemorySpanExporter``；「干净窗口」场景以真实类手工装配
      聚合服务（私有 ``CollectorRegistry`` + 新 ``SlidingWindowLatencyMetrics``），不注入替身。
    - 调用计数与计时类断言（PostgreSQL 业务查询计数、刷新延迟 P95）由集成测试承载；本文件不含间谍。

身份与数据隔离：
    - 用户名前缀 ``dash_acc_{uuid8}``；Agent 名称、账本模型名 ``acc-{uuid8}`` 带场景唯一标识——
      断言只针对本场景身份数据；进程内计数器（延迟窗口、缓存计数、异常计数）一律断言相对增量。
    - 清理：Redis 键按精确键名删除、账本行按本场景唯一模型名删除、发件箱行按本场景 ``event_id``
      删除、死信条目经 ``mark_action_taken`` 置为 processed、用户行按用户名删除——禁止模式删除
      与全表删除；真实 LLM 场景留下的账本行不清理（与其他测试经同一生产路径留下的行不可区分）。

事件循环与清理：
    - 文件级共享事件循环；setup/teardown 双清 resolver 缓存，双清前在共享循环上依次关闭四个连接
      管理器（Redis、PostgreSQL 及其引擎、Qdrant、Neo4j）。
    - ``context`` 夹具同时请求 ``monkeypatch`` 与 ``capsys``，teardown 顺序 = 登记的清理动作（逆序）
      → ``monkeypatch.undo()`` → 清缓存；按断链配置构造的单例不泄漏到同 worker 的后续场景。
    - CLI 三场景走「直调前带关池双清 → ``SystemExit`` 兜底 → 直调后裸双清并复位共享循环」的
      ``_invoke_cli``——控制器经 ``asyncio.run`` 另起私有循环，其连接池无法在已关闭的循环上关闭
      （依赖 GC 回收，已知遗留）；CLI 场景的 teardown 只做零 IO 的裸双清。
    - Background 步骤同时执行迁移保障（``alembic upgrade head``，失败回退共享模型包的 ``create_all``）。

Run with:
    poetry run pytest tests/acceptance/test_acceptance_health_dashboard.py -v
"""

from __future__ import annotations

import ast
import asyncio
import copy
import dataclasses
import importlib
import json
import os
import random
import re
import socket
import subprocess
import sys
import time
import uuid as uuid_module
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import pytest
from pytest_bdd import given, scenario, then, when

pytestmark = [
    pytest.mark.database,
    pytest.mark.redis,
    pytest.mark.xdist_group("health-dashboard-acceptance"),
]

# ===================================================================
# Paths & Constants
# ===================================================================

ROOT = Path(__file__).resolve().parents[2]
_OPENAPI_PATH = ROOT / "docs" / "api" / "openapi.yaml"
_FEATURE_FILE = Path(__file__).with_suffix(".feature")

_DASHBOARD_PATH = "/api/v1/system/dashboard"
_HEALTH_PATH = "/api/v1/system/health"
_METRICS_PATH = "/api/v1/system/metrics"
_LOGIN_PATH = "/api/v1/auth/login"
_TEST_PASSWORD = "Acceptance#2026"  # pragma: allowlist secret

# 组件清单顺序（COMPONENTS 单一真源的验收侧字面镜像）
_COMPONENT_NAMES: tuple[str, ...] = ("postgresql", "redis", "qdrant", "minio", "neo4j", "rabbitmq")
_CRITICAL_COMPONENTS = frozenset({"postgresql", "redis", "rabbitmq"})
_SECTION_NAMES: tuple[str, ...] = ("components", "agents", "latency", "tokens", "cache", "events")
_HEALTH_STATUSES = frozenset({"healthy", "degraded", "unhealthy"})
_TOP_LEVEL_KEYS = frozenset({"generated_at", "status", "build_degraded", *_SECTION_NAMES})
_TOKEN_COLUMNS: tuple[str, ...] = ("calls", "prompt_tokens", "completion_tokens", "total_tokens", "cost_cny")
_CONCURRENT_DASHBOARD_REQUESTS = 20
_AGENT_STATE_TTL_SECONDS = 3600

# span 名与属性键的验收侧字面镜像（不依赖常量——端到端锁定字面值）
_ROOT_SPAN_NAME = "health_dashboard"
_PROBE_SPAN_NAME = "health.probe"
_SECTION_SPAN_PREFIX = "health.section."

# CLI 摘要行冻结键表（AC-8——扁平字典的键与 JSON 同源）
_CLI_SUMMARY_KEYS: tuple[str, ...] = (
    "status",
    "generated_at",
    "build_degraded",
    "degraded_sections",
    "unhealthy_components",
    "active_sessions",
    "agents_failed",
    "today_total_tokens",
    "today_cost_cny",
    "outbox_pending",
    "outbox_oldest_pending_age_seconds",
    "dead_letters_pending",
)
_USE_CASE_PORT_NAME = "health_dashboard_use_case"

# 仪表盘四个模块（零事件守护）与其中两个只读模块（零写守护）的源码路径
_DASHBOARD_SERVICE_MODULE = "src/application/services/health_dashboard_service.py"
_DASHBOARD_USE_CASE_MODULE = "src/application/use_cases/get_health_dashboard.py"
_DASHBOARD_ROUTE_MODULE = "src/interfaces/api/health_dashboard.py"
_DASHBOARD_CONTROLLER_MODULE = "src/interfaces/cli/controllers/system_controller.py"
_EVENT_CALL_NAMES = frozenset({"publish", "subscribe"})
_WRITE_METHOD_NAMES = frozenset({"record", "save", "publish", "enqueue", "delete", "set", "set_nx", "set_with_ttl", "hset"})
# 本 Story 新增的领域层源码（零第三方依赖守护）
_DOMAIN_NEW_MODULES: tuple[str, ...] = (
    "src/domain/value_objects/health_status.py",
    "src/domain/value_objects/component_health.py",
    "src/domain/value_objects/latency.py",
    "src/domain/value_objects/token_usage.py",
    "src/domain/ports/component_probe.py",
    "src/domain/ports/latency_metrics.py",
    "src/domain/ports/token_usage_ledger.py",
    "src/domain/services/latency_percentiles.py",
)

# ===================================================================
# Event loop & resolver caches
# ===================================================================

_SHARED_LOOP: asyncio.AbstractEventLoop | None = None


def _shared_loop() -> asyncio.AbstractEventLoop:
    """文件级共享事件循环（全场景单 loop——真实服务面连接池绑定恒定同一循环）."""
    global _SHARED_LOOP
    if _SHARED_LOOP is None or _SHARED_LOOP.is_closed():
        _SHARED_LOOP = asyncio.new_event_loop()
        asyncio.set_event_loop(_SHARED_LOOP)
    return _SHARED_LOOP


async def _close_connection_pools() -> None:
    """在共享循环上依次关闭四个连接管理器与 PG 引擎（各动作互不阻断——不可达端点的关闭失败不阻断清理）."""
    from src.domain.ports.resolver import get_resolver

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
    """带关池的双清：先在共享循环上关闭连接池，再驱逐 resolver SINGLETON/SCOPED 缓存.

    只用于共享循环路径与 CLI 直调之前——按断链配置构造的池绑定共享循环，可安全关闭。
    """
    from src.domain.ports.resolver import get_resolver

    loop = _shared_loop()
    resolver = get_resolver()
    try:
        loop.run_until_complete(_close_connection_pools())
    finally:
        resolver.clear_singleton()
        resolver.clear_scoped()


def _evict_resolver_caches() -> None:
    """零 IO 的裸双清（仅驱逐 resolver SINGLETON/SCOPED 缓存）.

    用于 CLI 直调之后与 CLI 场景的 teardown——控制器经 ``asyncio.run`` 建出的连接池绑定已关闭的
    私有循环，无法在其上 ``await close()``（依赖 GC 回收，三个 CLI 场景的已知遗留）。
    """
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    resolver.clear_singleton()
    resolver.clear_scoped()


# ===================================================================
# Fixtures
# ===================================================================


@pytest.fixture(autouse=True)
def _otel_global_state_isolation() -> Iterator[None]:
    """OTel 全局状态 function 级双复位兜底（前置 + teardown——锁定的 OTel 1.44.0 单复位不恢复 re-set 能力）."""
    from src.infrastructure.monitoring.phoenix_tracer import PhoenixTracer

    PhoenixTracer.reset_for_testing()
    yield
    PhoenixTracer.reset_for_testing()


@pytest.fixture
def context(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Iterator[dict[str, Any]]:
    """跨步共享状态 + 共享事件循环；setup/teardown 双清 resolver 缓存.

    teardown 顺序：清理链（逆序）→ ``monkeypatch.undo()``（环境变量还原）→ 清缓存——清缓存必然
    发生在环境变量还原之后。CLI 场景标记「私有循环」后 teardown 只做裸双清（不关池不 dispose）。
    """
    _clear_resolver_caches()
    ctx: dict[str, Any] = {
        "_loop": _shared_loop(),
        "_monkeypatch": monkeypatch,
        "_capsys_ref": capsys,
        "_cleanup_actions": [],
        "_ratelimit_keys": [],
        "_private_loop_cli": False,
        "cli_calls": [],
    }
    yield ctx
    failures: list[str] = []
    for action in reversed(ctx["_cleanup_actions"]):
        try:
            action()
        except Exception as error:
            # 单项失败不阻断后续清理，汇总后统一报错（禁静默吞错）
            failures.append(f"{getattr(action, '__name__', 'cleanup')}: {error!r}")
    monkeypatch.undo()
    try:
        if ctx["_private_loop_cli"]:
            _evict_resolver_caches()
        else:
            _clear_resolver_caches()
    finally:
        if failures:
            raise AssertionError(f"teardown 定向清理失效（测试自包含被破坏）: {failures}")


# ===================================================================
# Background Steps
# ===================================================================

_migration_done = False


def _tcp_reachable(host: str, port: int, timeout: float = 1.5) -> bool:
    """TCP 探活（仅握手——服务门控与断链前的可达性判定）."""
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
    from tests.environments import get_test_env

    env = get_test_env()
    for host, port, name in ((env.postgres.host, env.postgres.port, "PostgreSQL"), (env.redis.host, env.redis.port, "Redis")):
        if not _tcp_reachable(host, int(port)):
            pytest.skip(f"{name} not available at {host}:{port}")


def _ensure_schema_migrated() -> None:
    """迁移保障：先子进程 ``alembic upgrade head``，失败回退共享模型包的 ``create_all``，再失败 skip.

    保证 ``token_usage_log`` 与 ``dead_letter_queue`` 在位——验收 conftest 不提供迁移保障、
    CI 交叉回归把目录随机排序，验收可能先于集成运行。模块级一次性标志在 xdist 下每 worker 各跑一次。
    """
    global _migration_done
    if _migration_done:
        return
    from tests.environments import get_test_env

    env = get_test_env()
    alembic_ini = ROOT / "deploy" / "postgresql" / "alembic" / "alembic.ini"
    migrated = False
    if alembic_ini.exists():
        child_env = {
            **os.environ,
            "POSTGRES_HOST": env.postgres.host,
            "POSTGRES_PORT": str(env.postgres.port),
            "POSTGRES_USERNAME": env.postgres.username,
            "POSTGRES_PASSWORD": env.postgres.password,
            "POSTGRES_DATABASE": env.postgres.database,
        }
        try:
            result = subprocess.run(
                ["poetry", "run", "alembic", "-c", str(alembic_ini), "upgrade", "head"],
                cwd=str(ROOT),
                env=child_env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            migrated = result.returncode == 0
            if not migrated:
                print(f"Alembic upgrade warning: {result.stderr}")
        except Exception as error:
            print(f"Alembic upgrade failed: {error}")
    if not migrated:
        from src.infrastructure.config.postgresql import PostgreSQLConfig
        from src.infrastructure.storage.postgresql.models import Base
        from src.infrastructure.storage.postgresql.postgresql_manager import PostgreSQLManager

        config = PostgreSQLConfig(
            host=env.postgres.host,
            port=env.postgres.port,
            database=env.postgres.database,
            username=env.postgres.username,
            password=env.postgres.password,
            pool_size=5,
            max_overflow=10,
        )
        try:
            Base.metadata.create_all(PostgreSQLManager(config).get_sync_engine())
        except Exception as error:
            pytest.skip(f"Failed to create schema: {error}")
    _migration_done = True


@given("基础服务可用")
def base_services_available(context: dict[str, Any]) -> None:
    """PG + Redis 双探活 + 迁移保障（动态跳过形态——不可达不是缺陷）."""
    _require_services()
    _ensure_schema_migrated()


@given("健康度仪表盘应用已装配完成")
def dashboard_app_assembled(context: dict[str, Any]) -> None:
    """真实服务装配（``create_app()`` 全量——网关中间件随应用工厂装配）."""
    _real_app(context)


# ===================================================================
# Helpers: app assembly & HTTP
# ===================================================================


def _real_app(ctx: dict[str, Any]) -> None:
    """真实服务装配（``create_app()`` 全量）."""
    from src.entrypoints.api_app import create_app

    ctx["_app"] = create_app()


def _rebuild_app(ctx: dict[str, Any]) -> None:
    """按当前环境变量重建应用：先关池并清缓存，使各单例按新配置重建."""
    _clear_resolver_caches()
    ctx["_loop"] = _shared_loop()
    _real_app(ctx)


def _client_for(ctx: dict[str, Any], client: tuple[str, int] | None = None) -> httpx.AsyncClient:
    """构造 httpx 客户端（ASGITransport；client 直设对端地址——缺省回环）."""
    transport = httpx.ASGITransport(app=ctx["_app"], client=client or ("127.0.0.1", 0))
    return httpx.AsyncClient(transport=transport, base_url="http://acc-dashboard")


def _record_response(ctx: dict[str, Any], resp: httpx.Response) -> dict[str, Any]:
    """把一次响应记录为可断言形态（状态码、小写头字典、JSON 体）."""
    content_type = resp.headers.get("content-type", "")
    body: dict[str, Any] = resp.json() if resp.text and content_type.startswith("application/json") else {}
    record = {
        "status_code": resp.status_code,
        "headers": {k.lower(): v for k, v in resp.headers.items()},
        "response": body,
    }
    ctx["status_code"] = record["status_code"]
    ctx["response"] = body
    ctx["response_headers"] = record["headers"]
    ctx["last_response"] = record
    return record


def _http(ctx: dict[str, Any], method: str, path: str, *, client: tuple[str, int] | None = None, **kwargs: Any) -> None:
    """单 loop HTTP 请求 helper（结果写入 ctx：status_code / response / response_headers）."""

    async def _do() -> httpx.Response:
        async with _client_for(ctx, client) as http:
            return await http.request(method, path, **kwargs)

    resp = ctx["_loop"].run_until_complete(_do())
    ctx["last_path"] = path
    _record_response(ctx, resp)


def _http_concurrent(ctx: dict[str, Any], path: str, count: int, **kwargs: Any) -> list[dict[str, Any]]:
    """``asyncio.gather`` 并发请求（同一对端地址——同一 admin 用户的用户层限流档）."""

    async def _one() -> httpx.Response:
        async with _client_for(ctx) as http:
            return await http.request("GET", path, **kwargs)

    async def _many() -> list[httpx.Response]:
        return list(await asyncio.gather(*(_one() for _ in range(count))))

    responses = ctx["_loop"].run_until_complete(_many())
    records = [_record_response(ctx, resp) for resp in responses]
    ctx["responses"] = records
    return records


# ===================================================================
# Helpers: identity, cleanup
# ===================================================================


def _intranet_address(ctx: dict[str, Any]) -> str:
    """需要内网来源的样本地址（10.255.0.0/16——指标端点白名单放行）."""
    return f"10.255.{random.randint(0, 255)}.{random.randint(1, 254)}"


def _untrusted_address(ctx: dict[str, Any]) -> str:
    """不可信 / 非内网样本地址（基准测试保留段 198.18.0.0/15——按场景随机）."""
    return f"198.18.{random.randint(0, 31)}.{random.randint(1, 254)}"


def _redis_delete_keys(keys: list[str]) -> int:
    """按精确键名删除 Redis 键（禁模式删除；键为空时直接返回 0）."""
    if not keys:
        return 0
    from tests.utils.side_effect_cleanup import _redis_client, run_coroutine

    async def _delete() -> int:
        client = _redis_client()
        try:
            return int(await client.delete(*sorted(set(keys))))
        finally:
            await client.aclose()

    return int(run_coroutine(_delete()))


def _register_ratelimit_key(ctx: dict[str, Any], key: str) -> None:
    """登记一枚限流键：登记即预清一次（随机取址的双重保险），收尾再删."""
    ctx["_ratelimit_keys"].append(key)
    _redis_delete_keys([key])


def _ratelimit_key(tier: str, identity: str) -> str:
    """限流键形态（sisys:gateway_ratelimit:<层级>:<身份>——与验收清理的精确键名一致）."""
    from src.infrastructure.storage.redis.key_builder import build_key

    return build_key("gateway_ratelimit", f"{tier}:{identity}")


def _register_user_cleanup(ctx: dict[str, Any], username: str) -> None:
    """登记测试用户行的定向清理（登记先于后续断言——断言失败也执行）."""

    def _cleanup_user() -> None:
        from tests.utils.side_effect_cleanup import pg_connect, run_coroutine

        async def _delete() -> None:
            conn = await pg_connect()
            try:
                tag = await conn.execute("DELETE FROM users WHERE username = $1", username)
            finally:
                await conn.close()
            if tag != "DELETE 1":
                raise AssertionError(f"测试用户行清理失效（{username}）: {tag}")

        run_coroutine(_delete())

    ctx["_cleanup_actions"].append(_cleanup_user)


def _create_user(ctx: dict[str, Any]) -> tuple[str, str]:
    """直建真实用户行（bcrypt 哈希——一次性用户名），返回 (username, user_id)."""
    from src.domain.ports.resolver import resolve
    from src.infrastructure.security.encryption_service import EncryptionService
    from src.infrastructure.storage.postgresql.models import UserModel

    username = f"dash_acc_{uuid_module.uuid4().hex[:8]}"
    user_id = uuid_module.uuid4()
    ctx["test_username"] = username
    ctx["test_password"] = _TEST_PASSWORD

    async def _create() -> None:
        user = UserModel(
            id=user_id,
            username=username,
            email=f"{username}@acceptance.local",
            hashed_password=EncryptionService().hash_password(_TEST_PASSWORD),
            is_active=True,
            is_locked=False,
        )
        async with resolve("session_factory")() as session:
            session.add(user)
            await session.commit()

    ctx["_loop"].run_until_complete(_create())
    _register_user_cleanup(ctx, username)
    return username, str(user_id)


def _bearer(token: str) -> dict[str, str]:
    """Bearer 头."""
    return {"Authorization": f"Bearer {token}"}


def _login(ctx: dict[str, Any]) -> None:
    """创建测试用户并真实登录（回环对端；登记用户层限流键清理）."""
    _create_user(ctx)
    _http(ctx, "POST", _LOGIN_PATH, json={"username": ctx["test_username"], "password": ctx["test_password"]})
    body = ctx["response"]
    ctx["access_token"] = body.get("access_token", "")
    ctx["auth"] = _bearer(ctx["access_token"])
    ctx["user_id"] = body.get("user", {}).get("id", "")
    if ctx["user_id"]:
        _register_ratelimit_key(ctx, _ratelimit_key("user", ctx["user_id"]))


def _admin_token(ctx: dict[str, Any]) -> None:
    """管理员令牌：真实用户行 + 真实 JWTService 签发的 admin 角色令牌（7-3 先例）."""
    from src.infrastructure.config.auth import AuthConfig
    from src.infrastructure.security.jwt_service import JWTService

    username, user_id = _create_user(ctx)
    token = JWTService(AuthConfig.from_env()).create_access_token(
        user_id=uuid_module.UUID(user_id),
        username=username,
        roles=["admin"],
    )
    ctx["admin_auth"] = _bearer(token)
    _register_ratelimit_key(ctx, _ratelimit_key("user", user_id))


def _error_code(record: dict[str, Any]) -> str:
    """错误体的 error.code."""
    return str(record["response"].get("error", {}).get("code", ""))


def _error_context(record: dict[str, Any]) -> dict[str, Any]:
    """错误体的 error.context."""
    return dict(record["response"].get("error", {}).get("context", {}) or {})


# ===================================================================
# Helpers: broken link, time boundary, snapshot shaping
# ===================================================================


def _unlistened_port() -> int:
    """取一个本机未监听端口（bind 后释放——断链构造用）."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = int(probe.getsockname()[1])
    probe.close()
    return port


def _break_endpoint(ctx: dict[str, Any], host_var: str, port_var: str) -> None:
    """把一个服务的环境变量指向未监听端口（主机同步设为回环——CI 的服务主机名可能超时而非被拒）."""
    ctx["_monkeypatch"].setenv(host_var, "127.0.0.1")
    ctx["_monkeypatch"].setenv(port_var, str(_unlistened_port()))


def _avoid_hour_boundary() -> None:
    """距下一个整点不足 5 秒时先等待（Token 窗口以响应 ``generated_at`` 截断到小时为锚——跨整点即错位）."""
    now = datetime.now(UTC)
    remaining = 3600 - (now.minute * 60 + now.second)
    if remaining < 5:
        time.sleep(remaining + 1)


def _hour_start(moment: datetime) -> datetime:
    """时刻截断到小时（UTC）."""
    return moment.replace(minute=0, second=0, microsecond=0)


def _snapshot_to_body(snapshot: Any) -> dict[str, Any]:
    """把聚合服务返回的快照 DTO 经响应模型转成与 HTTP 面同形的字典（服务级场景复用同一组断言）."""
    from src.interfaces.api.health_dashboard import HealthDashboardResponse

    body: dict[str, Any] = json.loads(HealthDashboardResponse.model_validate(snapshot, from_attributes=True).model_dump_json())
    return body


def _build_via_use_case(ctx: dict[str, Any]) -> None:
    """服务级直调仪表盘用例（共享循环）——HTTP 面被网关依赖挡住的形态走此通道."""
    from src.domain.ports.resolver import resolve

    async def _build() -> Any:
        return await resolve(_USE_CASE_PORT_NAME).execute()

    ctx["response"] = _snapshot_to_body(ctx["_loop"].run_until_complete(_build()))


def _build_via_service(ctx: dict[str, Any], service: Any) -> None:
    """服务级直调手工装配的聚合服务（共享循环）."""
    ctx["response"] = _snapshot_to_body(ctx["_loop"].run_until_complete(service.build_dashboard()))


def _make_clean_latency() -> Any:
    """新建真实滑动窗口度量实例（私有 CollectorRegistry——不触碰默认 REGISTRY，零样本）."""
    from prometheus_client import CollectorRegistry

    from src.domain.value_objects.latency import LatencyWindow
    from src.infrastructure.monitoring.latency_metrics import SlidingWindowLatencyMetrics

    return SlidingWindowLatencyMetrics(LatencyWindow(600, 2048), registry=CollectorRegistry())


def _make_manual_service(*, probes: Any, latency: Any, outbox: Any, dead_letter: Any) -> Any:
    """服务级手工装配聚合服务——11 必填依赖全部取真实类（真实端口或真实内存实现，非替身）."""
    from src.application.services.health_dashboard_service import HealthDashboardService
    from src.domain.ports.resolver import resolve
    from src.interfaces.api.exception_handlers import get_server_error_codes

    return HealthDashboardService(
        probes=probes,
        latency=latency,
        token_ledger=resolve("token_usage_ledger"),
        agent_repository=resolve("agent_repository"),
        snapshot_repository=resolve("snapshot_repository"),
        cache_metrics=resolve("cache_metrics"),
        outbox_repository=outbox,
        dead_letter_queue=dead_letter,
        exception_metrics=resolve("exception_metrics"),
        server_error_codes=get_server_error_codes(),
        tracing=resolve("agent_tracing"),
    )


def _component_item(body: dict[str, Any], name: str) -> dict[str, Any]:
    """组件段中指定组件的条目."""
    matches: list[dict[str, Any]] = [item for item in body["components"]["items"] if item["name"] == name]
    assert len(matches) == 1, f"组件段应恰含一个 {name} 条目: {body['components']['items']}"
    return matches[0]


def _latency_item(body: dict[str, Any], operation: str) -> dict[str, Any]:
    """延迟段中指定操作的条目."""
    matches: list[dict[str, Any]] = [item for item in body["latency"]["items"] if item["operation"] == operation]
    assert len(matches) == 1, f"延迟段应恰含一个 {operation} 条目: {body['latency']['items']}"
    return matches[0]


def _agent_item(body: dict[str, Any], agent_id: str) -> dict[str, Any]:
    """Agent 段中指定实例的条目."""
    matches: list[dict[str, Any]] = [item for item in body["agents"]["items"] if item["agent_id"] == agent_id]
    assert len(matches) == 1, f"Agent 段应恰含一个 {agent_id} 条目: {body['agents']['items']}"
    return matches[0]


def _model_calls(body: dict[str, Any], model: str) -> int:
    """本月按模型拆分中指定模型的调用次数之和（跨路由类型）."""
    entries: list[dict[str, Any]] = body["tokens"]["by_model"]
    return sum(int(entry["calls"]) for entry in entries if entry["model"] == model)


def _trend_bucket(body: dict[str, Any], hour_start: datetime) -> dict[str, Any]:
    """趋势中指定小时桶（响应 ``hour_start`` 带 UTC 偏移——与零时区锚比较前统一）."""
    trend: list[dict[str, Any]] = body["tokens"]["trend"]
    for point in trend:
        if datetime.fromisoformat(point["hour_start"]) == hour_start:
            return point
    raise AssertionError(f"趋势缺小时桶 {hour_start.isoformat()}: {trend}")


# ===================================================================
# AC-1 Steps（聚合视图、段级容错、缓存段）
# ===================================================================


@given("已取得管理员访问令牌")
def admin_token_ready(context: dict[str, Any]) -> None:
    """真实用户行 + 真实 JWTService 签发 admin 令牌（断链类场景必须先于断链完成）."""
    _admin_token(context)


@given("已以普通用户登录换取令牌")
def normal_user_logged_in(context: dict[str, Any]) -> None:
    """创建测试用户并真实登录."""
    _login(context)


@when("管理员请求健康度仪表盘")
def admin_requests_dashboard(context: dict[str, Any]) -> None:
    """admin 令牌 GET /api/v1/system/dashboard."""
    _http(context, "GET", _DASHBOARD_PATH, headers=context["admin_auth"])


@when("管理员再次请求健康度仪表盘")
def admin_requests_dashboard_again(context: dict[str, Any]) -> None:
    """admin 令牌再次 GET /api/v1/system/dashboard（相对增量类场景的第二次请求）."""
    _http(context, "GET", _DASHBOARD_PATH, headers=context["admin_auth"])


@when("管理员请求健康度仪表盘并记为基线")
def admin_requests_dashboard_baseline(context: dict[str, Any]) -> None:
    """取一次仪表盘响应并记为基线（共享数据上的断言一律比较相对增量）."""
    _http(context, "GET", _DASHBOARD_PATH, headers=context["admin_auth"])
    assert context["status_code"] == 200, f"基线请求失败 {context['status_code']}: {context['response']}"
    context["baseline_body"] = context["response"]


@given("已取一次仪表盘基线并预热连接池")
def dashboard_baseline_pool_warmed(context: dict[str, Any]) -> None:
    """避让整点后取基线，并在共享循环上执行一次空查询预热 PG 连接池（入账有 1 秒等待上限）."""
    from sqlalchemy import text

    from src.domain.ports.resolver import resolve

    _avoid_hour_boundary()
    admin_requests_dashboard_baseline(context)
    session_factory = resolve("session_factory")

    async def _warm() -> None:
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))

    context["_loop"].run_until_complete(_warm())


@when("未携带令牌请求健康度仪表盘")
def anonymous_requests_dashboard(context: dict[str, Any]) -> None:
    """无令牌 GET /api/v1/system/dashboard."""
    _http(context, "GET", _DASHBOARD_PATH)


@when("携带当前令牌请求健康度仪表盘")
def user_requests_dashboard(context: dict[str, Any]) -> None:
    """普通用户令牌 GET /api/v1/system/dashboard."""
    _http(context, "GET", _DASHBOARD_PATH, headers=context["auth"])


@then("响应包含六个数据段与两个哨兵键")
def verify_six_sections_with_sentinels(context: dict[str, Any]) -> None:
    """顶层键恰为生成时刻、状态、采集标志与六段；每段恒含 available 与 degraded 两个布尔哨兵."""
    body = context["response"]
    assert set(body) == _TOP_LEVEL_KEYS, f"顶层键集合不符: {sorted(body)}"
    assert body["status"] in _HEALTH_STATUSES, body["status"]
    assert isinstance(body["build_degraded"], bool)
    for name in _SECTION_NAMES:
        section = body[name]
        assert isinstance(section, dict), f"{name} 段应为对象: {section!r}"
        assert isinstance(section.get("available"), bool), f"{name}.available 缺失或非布尔: {section}"
        assert isinstance(section.get("degraded"), bool), f"{name}.degraded 缺失或非布尔: {section}"


@then("快照生成时刻可解析为零时区时刻")
def verify_generated_at_is_utc(context: dict[str, Any]) -> None:
    """generated_at 以 T 连接、以 Z 结尾，可解析为 UTC 时刻."""
    raw = context["response"]["generated_at"]
    assert "T" in raw and raw.endswith("Z"), f"generated_at 应为 Z 结尾的 ISO 8601: {raw}"
    parsed = datetime.fromisoformat(raw)
    assert parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0), raw


@then("响应头包含不缓存指令")
def verify_no_store_header(context: dict[str, Any]) -> None:
    """Cache-Control: no-store（7-3 既有头——仪表盘响应不缓存）."""
    assert context["response_headers"].get("cache-control") == "no-store", context["response_headers"].get("cache-control")


@when("经真实缓存指标端口记录三次命中与一次未命中")
def record_cache_hits_and_misses(context: dict[str, Any]) -> None:
    """记下当前响应为基线后，经 cache_metrics 端口记 3 次命中与 1 次未命中（进程内计数器）."""
    from src.domain.ports.resolver import resolve

    context["baseline_body"] = context["response"]
    port = resolve("cache_metrics")
    for _ in range(3):
        port.record_cache_hit()
    port.record_cache_miss()


@then("缓存段命中数相对增长恰为三次")
def verify_cache_hits_delta(context: dict[str, Any]) -> None:
    """cache.hits 相对增量恰为 3（进程内计数器跨场景累积——断言相对增量而非绝对值）."""
    before = context["baseline_body"]["cache"]["hits"]
    after = context["response"]["cache"]["hits"]
    assert after - before == 3, f"cache.hits 相对增量应恰为 3: {before} -> {after}"


@then("缓存段未命中数相对增长恰为一次")
def verify_cache_misses_delta(context: dict[str, Any]) -> None:
    """cache.misses 相对增量恰为 1."""
    before = context["baseline_body"]["cache"]["misses"]
    after = context["response"]["cache"]["misses"]
    assert after - before == 1, f"cache.misses 相对增量应恰为 1: {before} -> {after}"


@when("关系数据库指向未监听端口")
def postgres_unreachable(context: dict[str, Any]) -> None:
    """PostgreSQL 指向本机未监听端口后重建应用（真实客户端，不使用替身）."""
    _break_endpoint(context, "POSTGRES_HOST", "POSTGRES_PORT")
    _rebuild_app(context)


@then("令牌段不可用且已降级")
def verify_tokens_section_degraded(context: dict[str, Any]) -> None:
    """tokens.available == false 且 tokens.degraded == true."""
    tokens = context["response"]["tokens"]
    assert tokens["available"] is False and tokens["degraded"] is True, tokens


@then("事件段可用但已降级且发件箱与死信为空而异常计数仍在")
def verify_events_section_partially_degraded(context: dict[str, Any]) -> None:
    """同一数据源支撑多段时一并降级：events 段发件箱与死信两个子源为 null、异常计数子源仍在."""
    events = context["response"]["events"]
    assert events["available"] is True and events["degraded"] is True, events
    assert events["outbox"] is None and events["dead_letters_pending"] is None, events
    assert isinstance(events["exceptions"], dict), events


@then("令牌段与事件段的异常码为存储错误")
def verify_storage_error_code_on_sections(context: dict[str, Any]) -> None:
    """两段的 error_code 均为 EXCEPTION_103（PG 断链经仓储包装为 StorageError）."""
    assert context["response"]["tokens"]["error_code"] == "EXCEPTION_103", context["response"]["tokens"]
    assert context["response"]["events"]["error_code"] == "EXCEPTION_103", context["response"]["events"]


@then("系统状态为不健康")
def verify_status_unhealthy(context: dict[str, Any]) -> None:
    """status == unhealthy."""
    assert context["response"]["status"] == "unhealthy", context["response"]["status"]


@then("系统状态为降级")
def verify_status_degraded(context: dict[str, Any]) -> None:
    """status == degraded."""
    assert context["response"]["status"] == "degraded", context["response"]["status"]


@when("缓存服务指向未监听端口")
def redis_unreachable(context: dict[str, Any]) -> None:
    """Redis 指向本机未监听端口后关池清缓存（该形态下网关限流存储不可用，HTTP 面被 503 挡住——走服务级）."""
    _break_endpoint(context, "REDIS_HOST", "REDIS_PORT")
    _clear_resolver_caches()
    context["_loop"] = _shared_loop()


@when("直接调用仪表盘用例构建快照")
def build_snapshot_via_use_case(context: dict[str, Any]) -> None:
    """服务级直调仪表盘用例（不经 HTTP）."""
    _build_via_use_case(context)


@then("Agent 段不可用且已降级")
def verify_agents_section_degraded(context: dict[str, Any]) -> None:
    """agents.available == false 且 agents.degraded == true."""
    agents = context["response"]["agents"]
    assert agents["available"] is False and agents["degraded"] is True, agents


@then("缓存组件判不健康")
def verify_redis_component_unhealthy(context: dict[str, Any]) -> None:
    """redis 组件条目为 unhealthy."""
    assert _component_item(context["response"], "redis")["status"] == "unhealthy", context["response"]["components"]


@when("以空的延迟窗口手工装配聚合服务并构建快照")
def build_with_empty_latency_window(context: dict[str, Any]) -> None:
    """服务级：以真实的空窗口度量实例手工装配聚合服务（其余依赖经真实端口取得）."""
    from src.domain.ports.resolver import resolve

    service = _make_manual_service(
        probes=resolve("component_health_probes"),
        latency=_make_clean_latency(),
        outbox=resolve("outbox_repo"),
        dead_letter=resolve("dead_letter_queue"),
    )
    _build_via_service(context, service)


@then("延迟段各操作的样本数恰为零")
def verify_latency_sample_counts_zero(context: dict[str, Any]) -> None:
    """两个检索操作的 sample_count 均为 0."""
    items = context["response"]["latency"]["items"]
    assert {item["operation"] for item in items} == {"retrieval.hybrid", "retrieval.layered"}, items
    assert all(item["sample_count"] == 0 for item in items), items


@then("延迟段各操作的四个分位数与达标标志均为空")
def verify_latency_percentiles_null(context: dict[str, Any]) -> None:
    """无样本时四个分位数与 within_target 均为 null."""
    for item in context["response"]["latency"]["items"]:
        for key in ("p50_ms", "p95_ms", "p99_ms", "max_ms", "within_target"):
            assert item[key] is None, f"{item['operation']}.{key} 应为 null: {item[key]}"
        assert item["window_seconds"] == 600 and item["target_p95_ms"] == 800.0, item


# ===================================================================
# AC-2 Steps（基础设施组件健康）
# ===================================================================


@given("六个基础设施组件均可连通")
def six_components_reachable(context: dict[str, Any]) -> None:
    """六个组件 TCP 探活（任一不可达 pytest.skip——需六个服务全部可达）."""
    from tests.environments import get_test_env

    env = get_test_env()
    minio_host, _, minio_port = env.minio.endpoint.rpartition(":")
    endpoints = (
        (env.postgres.host, env.postgres.port, "PostgreSQL"),
        (env.redis.host, env.redis.port, "Redis"),
        (env.qdrant.host, env.qdrant.port, "Qdrant"),
        (minio_host or env.minio.endpoint, int(minio_port or 9000), "MinIO"),
        (env.neo4j.host, env.neo4j.bolt_port, "Neo4j"),
        (env.rabbitmq.host, env.rabbitmq.port, "RabbitMQ"),
    )
    for host, port, name in endpoints:
        if not _tcp_reachable(host, int(port), timeout=3.0):
            pytest.skip(f"{name} not available at {host}:{port}")


@then("组件段恰含六个组件且全部健康")
def verify_six_healthy_components(context: dict[str, Any]) -> None:
    """组件名与顺序同固定清单、六项皆 healthy、耗时非负、关键性取值一致."""
    items = context["response"]["components"]["items"]
    assert tuple(item["name"] for item in items) == _COMPONENT_NAMES, [item["name"] for item in items]
    for item in items:
        assert item["status"] == "healthy", item
        assert item["latency_ms"] is not None and item["latency_ms"] >= 0, item
        assert item["detail"] is None, item
        assert item["critical"] is (item["name"] in _CRITICAL_COMPONENTS), item
    section = context["response"]["components"]
    assert section["available"] is True and section["degraded"] is False and section["error_code"] is None, section


@when("图数据库指向未监听端口")
def neo4j_unreachable(context: dict[str, Any]) -> None:
    """Neo4j 指向本机未监听端口后重建应用."""
    _break_endpoint(context, "NEO4J_HOST", "NEO4J_BOLT_PORT")
    _rebuild_app(context)


@then("图数据库组件判不健康且失败类别为探活未通过")
def verify_neo4j_unhealthy_check_failed(context: dict[str, Any]) -> None:
    """neo4j 条目 unhealthy 且 detail == check_failed（连接管理器吞异常只返回 False）."""
    item = _component_item(context["response"], "neo4j")
    assert item["status"] == "unhealthy" and item["detail"] == "check_failed", item


@when("消息队列指向未监听端口")
def rabbitmq_unreachable(context: dict[str, Any]) -> None:
    """RabbitMQ 指向本机未监听端口后重建应用."""
    _break_endpoint(context, "RABBITMQ_HOST", "RABBITMQ_PORT")
    _rebuild_app(context)


@then("消息队列组件判不健康")
def verify_rabbitmq_unhealthy(context: dict[str, Any]) -> None:
    """rabbitmq 条目 unhealthy（连接被拒的异常类名或探活未通过）."""
    item = _component_item(context["response"], "rabbitmq")
    assert item["status"] == "unhealthy" and item["critical"] is True, item


# ===================================================================
# AC-3 Steps（Agent 健康度）
# ===================================================================


def _save_agent(context: dict[str, Any], *, status: Any, failure_reason: str = "") -> Any:
    """经真实 agent_repository 写入一个状态有效期内的 Agent，并登记精确键名清理."""
    from src.application.ports.agent_checkpoint import EVALUATION_SESSION_PREFIX
    from src.domain.entities.agent import Agent, AgentRole
    from src.domain.ports.resolver import resolve
    from src.infrastructure.storage.redis.key_builder import build_key

    agent = Agent(
        agent_id=uuid_module.uuid4(),
        role=AgentRole.CEO,
        name=f"dash-agent-{uuid_module.uuid4().hex[:8]}",
        status=status,
        failure_reason=failure_reason,
    )
    context["_loop"].run_until_complete(resolve("agent_repository").save(agent, ttl=_AGENT_STATE_TTL_SECONDS))
    context.setdefault("agents", []).append(agent)
    keys = [build_key("agent", str(agent.agent_id)), build_key("snapshot", f"{EVALUATION_SESSION_PREFIX}{agent.agent_id}")]
    context["_cleanup_actions"].append(lambda: _redis_delete_keys(keys))
    return agent


@given("已写入一个运行中的智能体实例与一个带失败原因的失败实例")
def save_running_and_failed_agents(context: dict[str, Any]) -> None:
    """写入一个 running 与一个 failed（带失败原因）的真实 Agent（夹具构造态——清理登记先于断言）."""
    from src.domain.entities.agent import AgentStatus

    context["running_agent"] = _save_agent(context, status=AgentStatus.RUNNING)
    context["failed_agent"] = _save_agent(context, status=AgentStatus.FAILED, failure_reason="验收构造的失败原因")


@given("已写入一个运行中的智能体实例与一个等待中的智能体实例")
def save_running_and_waiting_agents(context: dict[str, Any]) -> None:
    """写入一个 running 与一个 waiting 的真实 Agent."""
    from src.domain.entities.agent import AgentStatus

    context["running_agent"] = _save_agent(context, status=AgentStatus.RUNNING)
    context["waiting_agent"] = _save_agent(context, status=AgentStatus.WAITING)


@then("两个智能体实例的状态健康与失败原因逐字段一致")
def verify_agent_items(context: dict[str, Any]) -> None:
    """两个 Agent 的 status、health 与 failure_reason 逐字段相等."""
    running = _agent_item(context["response"], str(context["running_agent"].agent_id))
    failed = _agent_item(context["response"], str(context["failed_agent"].agent_id))
    assert (running["status"], running["health"], running["failure_reason"]) == ("running", "healthy", ""), running
    assert (failed["status"], failed["health"], failed["failure_reason"]) == (
        "failed",
        "unhealthy",
        "验收构造的失败原因",
    ), failed


@then("活跃会话数等于运行中与等待中的实例条目数")
def verify_active_sessions_consistency(context: dict[str, Any]) -> None:
    """active_sessions 等于响应 items 中状态为 running 或 waiting 的条目数（内部一致性断言）."""
    items = context["response"]["agents"]["items"]
    max_agents = 200
    if len(items) < max_agents:
        expected = sum(1 for item in items if item["status"] in ("running", "waiting"))
        assert context["response"]["agents"]["active_sessions"] == expected, context["response"]["agents"]
    else:
        in_items = sum(1 for item in items if item["status"] in ("running", "waiting"))
        assert context["response"]["agents"]["active_sessions"] >= in_items, context["response"]["agents"]


@then("失败实例数等于失败状态的实例条目数")
def verify_failed_count_consistency(context: dict[str, Any]) -> None:
    """failed_count 等于响应 items 中状态为 failed 的条目数（截断时退化为不少于）."""
    agents = context["response"]["agents"]
    in_items = sum(1 for item in agents["items"] if item["status"] == "failed")
    if len(agents["items"]) < 200:
        assert agents["failed_count"] == in_items, f"failed_count={agents['failed_count']} items 内 failed={in_items}"
    else:
        assert agents["failed_count"] >= in_items, f"failed_count={agents['failed_count']} items 内 failed={in_items}"


@then("并发上限为十")
def verify_max_sessions(context: dict[str, Any]) -> None:
    """max_sessions == 10（architecture.md §1.4 的 MVP 并发 Agent 会话数）."""
    assert context["response"]["agents"]["max_sessions"] == 10, context["response"]["agents"]


@when("为运行中的实例记录一次评估结果")
def record_evaluation_for_running_agent(context: dict[str, Any]) -> None:
    """经真实 agent_checkpoint.record 写入一条评估（四分数取非默认值）."""
    from src.application.ports.agent_checkpoint import AgentCheckpointPort
    from src.application.ports.agent_evaluation import EvaluationResult
    from src.domain.ports.resolver import resolve

    context["evaluation"] = {
        "hallucination_score": 0.12,
        "context_relevance": 0.83,
        "confidence_accuracy": 0.74,
        "overall_score": 0.91,
    }
    recorder: AgentCheckpointPort = resolve("agent_checkpoint")
    context["_loop"].run_until_complete(
        recorder.record(
            agent_id=str(context["running_agent"].agent_id),
            evaluation_result=EvaluationResult(**context["evaluation"]),
            predicted=0.66,
        )
    )


@then("已评估实例的四个评估分数逐值一致")
def verify_evaluated_agent_scores(context: dict[str, Any]) -> None:
    """有评估记录的 Agent：四个分数逐值等于写入值."""
    item = _agent_item(context["response"], str(context["running_agent"].agent_id))
    for key, value in context["evaluation"].items():
        assert item[key] == value, f"{key}: {item[key]} != {value}"


@then("未评估实例的四个评估分数均为空")
def verify_unevaluated_agent_scores(context: dict[str, Any]) -> None:
    """无评估记录的 Agent：四个分数均为 null."""
    item = _agent_item(context["response"], str(context["failed_agent"].agent_id))
    for key in ("overall_score", "hallucination_score", "context_relevance", "confidence_accuracy"):
        assert item[key] is None, f"{key} 应为 null: {item[key]}"


# ===================================================================
# AC-4 Steps（Token 消耗与成本）
# ===================================================================


def _register_ledger_cleanup(context: dict[str, Any], model: str) -> None:
    """登记账本行的定向清理（按本场景唯一模型名——账本走独立会话提交，事务回滚对其无效）."""

    def _cleanup_rows() -> None:
        from tests.utils.side_effect_cleanup import pg_connect, run_coroutine

        async def _delete() -> None:
            conn = await pg_connect()
            try:
                await conn.execute("DELETE FROM token_usage_log WHERE model = $1", model)
            finally:
                await conn.close()

        run_coroutine(_delete())

    context["_cleanup_actions"].append(_cleanup_rows)


def _record_usage(context: dict[str, Any], model: str, route_type: str, prompt: int, completion: int, cost: float) -> None:
    """经真实账本端口写入一条用量明细（成本取二进制可精确表示的值）."""
    from src.domain.ports.resolver import resolve
    from src.domain.ports.token_usage_ledger import TokenUsageRecord
    from src.domain.value_objects.token_consumption import TokenConsumption

    record = TokenUsageRecord(
        consumption=TokenConsumption(prompt_tokens=prompt, completion_tokens=completion),
        model=model,
        route_type=route_type,
        call_kind="generate",
        latency_ms=1200,
        cost_cny=cost,
        occurred_at=datetime.now(UTC),
    )
    context["_loop"].run_until_complete(resolve("token_usage_ledger").record(record))


@when("以本场景独有的模型名写入两条云端与一条本地的用量明细")
def write_ledger_records(context: dict[str, Any]) -> None:
    """写入 3 条记录（本场景唯一的模型名，两条 cloud 一条 local）——清理登记先于断言."""
    model = f"acc-{uuid_module.uuid4().hex[:8]}"
    context["ledger_model"] = model
    _register_ledger_cleanup(context, model)
    _avoid_hour_boundary()
    _record_usage(context, model, "cloud", 100, 50, 0.5)
    _record_usage(context, model, "cloud", 100, 50, 0.5)
    _record_usage(context, model, "local", 30, 20, 0.25)


@then("本月按模型拆分的用量逐值等于写入量")
def verify_by_model_entries(context: dict[str, Any]) -> None:
    """by_model 中该模型两个路由类型条目的五列逐值等于写入量."""
    model = context["ledger_model"]
    entries = {(entry["model"], entry["route_type"]): entry for entry in context["response"]["tokens"]["by_model"]}
    cloud, local = entries[(model, "cloud")], entries[(model, "local")]
    assert tuple(cloud[column] for column in _TOKEN_COLUMNS) == (2, 200, 100, 300, 1.0), cloud
    assert tuple(local[column] for column in _TOKEN_COLUMNS) == (1, 30, 20, 50, 0.25), local


@then("本月合计等于按模型拆分的逐列之和")
def verify_month_equals_by_model_sum(context: dict[str, Any]) -> None:
    """month 各列等于响应 by_model 全部条目的逐列之和（同一次聚合结果的内部一致性）."""
    tokens = context["response"]["tokens"]
    by_model = tokens["by_model"]
    for column in _TOKEN_COLUMNS[:-1]:
        assert tokens["month"][column] == sum(entry[column] for entry in by_model), column
    assert tokens["month"]["cost_cny"] == pytest.approx(sum(entry["cost_cny"] for entry in by_model))


@then("今日各列不大于本月对应列")
def verify_today_not_exceeding_month(context: dict[str, Any]) -> None:
    """today 各列不大于 month 对应列."""
    for column in _TOKEN_COLUMNS:
        assert context["response"]["tokens"]["today"][column] <= context["response"]["tokens"]["month"][column], column


@when("以本场景独有的模型名写入当前小时的用量明细")
def write_current_hour_record(context: dict[str, Any]) -> None:
    """向当前小时桶写入一条记录（令牌数记入 context 供相对增量断言）."""
    model = f"acc-{uuid_module.uuid4().hex[:8]}"
    context["ledger_model"] = model
    context["written_total_tokens"] = 100
    _register_ledger_cleanup(context, model)
    _avoid_hour_boundary()
    _record_usage(context, model, "cloud", 60, 40, 0.5)


@then("趋势恰含二十四个按小时升序且首尾相接的桶")
def verify_trend_buckets(context: dict[str, Any]) -> None:
    """trend 恰 24 桶、按小时升序、末桶为 generated_at 所在小时、首桶起点等于末桶起点减 23 小时."""
    body = context["response"]
    trend = body["tokens"]["trend"]
    assert len(trend) == 24, len(trend)
    starts = [datetime.fromisoformat(point["hour_start"]) for point in trend]
    assert starts == sorted(starts), starts
    current_hour = _hour_start(datetime.fromisoformat(body["generated_at"]))
    assert starts[-1] == current_hour, f"末桶 {starts[-1]} 应为 {current_hour}"
    assert starts[0] == current_hour - timedelta(hours=23), starts[0]
    assert datetime.fromisoformat(body["tokens"]["trend_start"]) == starts[0], body["tokens"]["trend_start"]


@then("当前小时桶的令牌数相对增长不少于写入量")
def verify_current_hour_bucket_delta(context: dict[str, Any]) -> None:
    """当前小时桶 total_tokens 相对基线增量不少于写入量."""
    current_hour = _hour_start(datetime.fromisoformat(context["response"]["generated_at"]))
    baseline = next(
        (
            point["total_tokens"]
            for point in context["baseline_body"]["tokens"]["trend"]
            if datetime.fromisoformat(point["hour_start"]) == current_hour
        ),
        0,
    )
    after = _trend_bucket(context["response"], current_hour)["total_tokens"]
    assert after - baseline >= context["written_total_tokens"], f"{baseline} -> {after}"


@when("经真实大模型客户端发起一次最短生成")
def real_llm_minimal_generation(context: dict[str, Any]) -> None:
    """经 llm_client 端口发起一次最短生成（端点不可达 pytest.skip；入账走生产路径）."""
    from src.domain.ports.resolver import resolve
    from src.infrastructure.config.llm import build_default_llm_config

    config = build_default_llm_config()
    if not _url_reachable(config.endpoint):
        pytest.skip(f"LLM endpoint not available at {config.endpoint}")
    call_config = dataclasses.replace(config, max_tokens=8, temperature=0.0)
    client = resolve("llm_client")

    async def _generate() -> Any:
        return await asyncio.wait_for(client.generate("回复一个字：好", call_config), timeout=180)

    context["llm_response"] = context["_loop"].run_until_complete(_generate())
    context["llm_model"] = call_config.model


def _url_reachable(url: str | None) -> bool:
    """URL 的 TCP 可达性（空 URL 判为不可达——不照搬「空串即可达」的本地模型假设）."""
    if not url:
        return False
    parsed = urlparse(url)
    if not parsed.hostname:
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return _tcp_reachable(parsed.hostname, port, timeout=3.0)


@then("生效模型的本月调用次数相对增长不少于一次")
def verify_llm_model_calls_delta(context: dict[str, Any]) -> None:
    """以生效配置的模型名定位 by_model 条目：calls 相对基线增量不少于 1."""
    model = context["llm_model"]
    before = _model_calls(context["baseline_body"], model)
    after = _model_calls(context["response"], model)
    assert after - before >= 1, f"模型 {model} 的本月调用次数 {before} -> {after}"


# ===================================================================
# AC-5 Steps（检索延迟）
# ===================================================================


@given("向量数据库与嵌入服务均可连通")
def qdrant_and_embedding_reachable(context: dict[str, Any]) -> None:
    """Qdrant 与 embedding 端点 TCP 探活（任一不可达 pytest.skip——空 URL 判为不可达）."""
    from src.infrastructure.config.embedding import EmbeddingConfig
    from tests.environments import get_test_env

    env = get_test_env()
    if not _tcp_reachable(env.qdrant.host, int(env.qdrant.port), timeout=3.0):
        pytest.skip(f"Qdrant not available at {env.qdrant.host}:{env.qdrant.port}")
    embedding_url = EmbeddingConfig.from_env().api_url
    if not _url_reachable(embedding_url):
        pytest.skip(f"Embedding API not available at {embedding_url!r}")


@when("记录当前检索延迟样本基线")
def record_latency_baseline(context: dict[str, Any]) -> None:
    """经真实 latency_metrics 端口读取两个操作的窗口样本数基线."""
    from src.domain.ports.latency_metrics import LatencyOperations
    from src.domain.ports.resolver import resolve

    metrics = resolve("latency_metrics")
    context["latency_baseline"] = {
        operation: metrics.snapshot(operation).sample_count
        for operation in (LatencyOperations.LAYERED_RETRIEVAL, LatencyOperations.HYBRID_RETRIEVAL)
    }


@when("经分层检索服务执行一次真实检索")
def run_real_layered_retrieval(context: dict[str, Any]) -> None:
    """经 layered_retrieval_service 的 L3 入口执行一次真实检索（成功与异常出口都计样本）."""
    from src.domain.ports.resolver import resolve

    async def _search() -> Any:
        return await resolve("layered_retrieval_service").search_top_down(
            query_text="健康度仪表盘验收检索", target_level="L3", collection="documents"
        )

    context["retrieval_result"] = context["_loop"].run_until_complete(_search())


@then("分层检索的样本数恰增长一个")
def verify_layered_sample_delta(context: dict[str, Any]) -> None:
    """retrieval.layered 的 sample_count 恰递增 1."""
    from src.domain.ports.latency_metrics import LatencyOperations
    from src.domain.ports.resolver import resolve

    count = resolve("latency_metrics").snapshot(LatencyOperations.LAYERED_RETRIEVAL).sample_count
    assert count - context["latency_baseline"]["retrieval.layered"] == 1, count


@then("混合检索的样本数至少增长一个")
def verify_hybrid_sample_delta(context: dict[str, Any]) -> None:
    """retrieval.hybrid 的 sample_count 至少递增 1（分层检索内部可多次调用混合检索）."""
    from src.domain.ports.latency_metrics import LatencyOperations
    from src.domain.ports.resolver import resolve

    count = resolve("latency_metrics").snapshot(LatencyOperations.HYBRID_RETRIEVAL).sample_count
    assert count - context["latency_baseline"]["retrieval.hybrid"] >= 1, count


@when("以干净的延迟窗口手工装配聚合服务并记入十个已知耗时的样本")
def build_with_known_samples(context: dict[str, Any]) -> None:
    """服务级：向手工装配的真实窗口实例记入 100~1000 毫秒共 10 个样本后构建快照."""
    from src.domain.ports.latency_metrics import LatencyOperations
    from src.domain.ports.resolver import resolve

    latency = _make_clean_latency()
    for millis in range(100, 1001, 100):
        latency.record(LatencyOperations.LAYERED_RETRIEVAL, millis / 1000)
    service = _make_manual_service(
        probes=resolve("component_health_probes"),
        latency=latency,
        outbox=resolve("outbox_repo"),
        dead_letter=resolve("dead_letter_queue"),
    )
    _build_via_service(context, service)


@then("分层检索的中位数耗时为五百毫秒")
def verify_latency_p50(context: dict[str, Any]) -> None:
    """retrieval.layered 的 p50_ms == 500（nearest-rank）."""
    item = _latency_item(context["response"], "retrieval.layered")
    assert item["sample_count"] == 10 and item["p50_ms"] == 500, item


@then("分层检索的百分之九十五分位耗时为一千毫秒")
def verify_latency_p95(context: dict[str, Any]) -> None:
    """retrieval.layered 的 p95_ms == 1000（样本不足 20——within_target 为 null）."""
    item = _latency_item(context["response"], "retrieval.layered")
    assert item["p95_ms"] == 1000 and item["within_target"] is None, item


@then("分层检索的百分之九十九分位与最大耗时均为一千毫秒")
def verify_latency_p99_and_max(context: dict[str, Any]) -> None:
    """retrieval.layered 的 p99_ms 与 max_ms 均为 1000."""
    item = _latency_item(context["response"], "retrieval.layered")
    assert item["p99_ms"] == 1000 and item["max_ms"] == 1000, item


@when("以空的探测集与空的内存事件存储手工装配聚合服务并记入二十个超目标耗时样本")
def build_with_over_target_samples(context: dict[str, Any]) -> None:
    """服务级：探测集取空元组、发件箱与死信取真实内存实现，记入 20 个 900 毫秒样本（脱离共享库基线）."""
    from src.domain.ports.latency_metrics import LatencyOperations
    from src.infrastructure.messaging.inmemory_dead_letter_queue import InMemoryDeadLetterQueue
    from src.infrastructure.messaging.outbox.inmemory_outbox import InMemoryOutboxRepository

    latency = _make_clean_latency()
    for _ in range(20):
        latency.record(LatencyOperations.LAYERED_RETRIEVAL, 0.9)
    service = _make_manual_service(
        probes=(), latency=latency, outbox=InMemoryOutboxRepository(), dead_letter=InMemoryDeadLetterQueue()
    )
    _build_via_service(context, service)


@then("分层检索的达标标志为否")
def verify_latency_within_target_false(context: dict[str, Any]) -> None:
    """retrieval.layered 的 within_target == false（p95 超过 800 毫秒目标且样本数达标）."""
    item = _latency_item(context["response"], "retrieval.layered")
    assert item["sample_count"] == 20 and item["p95_ms"] == 900 and item["within_target"] is False, item


# ===================================================================
# AC-6 Steps（OpenTelemetry Trace 输出）
# ===================================================================


@given("已启用进程内的链路追踪导出")
def enable_in_process_tracing(context: dict[str, Any]) -> None:
    """场景级 TracerProvider + SimpleSpanProcessor + InMemorySpanExporter 经真实 initialize 履行全局 set."""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from src.infrastructure.monitoring.phoenix_tracer import PhoenixTracer

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = PhoenixTracer(config=_tracing_enabled_config(), tracer_provider=provider)
    assert tracer.initialize() is True, "注入通道 initialize 应返回 True（全局 set 成功）"
    context["_exporter"] = exporter
    _rebuild_app(context)


def _tracing_enabled_config() -> Any:
    """启用态的追踪配置（端点占位——导出器已由注入通道给出）."""
    from src.infrastructure.config.phoenix import PhoenixConfig

    return PhoenixConfig(enabled=True, endpoint="http://localhost:4317", project_name="sisys-agent", sampling_ratio=1.0)


@given("全局链路追踪未启用")
def tracing_globally_disabled(context: dict[str, Any]) -> None:
    """断言 agent_tracing 端口的 create_span 句柄为 None（降级判据可观测——无可用 tracer 来源）."""
    from src.domain.ports.resolver import resolve

    tracer = resolve("agent_tracing")
    with tracer.create_span("acceptance_probe") as handle:
        assert handle is None, "全局 provider 未 set 时 create_span 应 yield None"


def _finished_spans(context: dict[str, Any]) -> list[Any]:
    """导出器中的已结束片段."""
    return list(context["_exporter"].get_finished_spans())


@then("导出的追踪恰含一个根片段与六个探测片段与六个分段片段")
def verify_span_counts(context: dict[str, Any]) -> None:
    """根片段 1 个、health.probe 6 个、health.section.* 6 个."""
    names = [span.name for span in _finished_spans(context)]
    assert names.count(_ROOT_SPAN_NAME) == 1, names
    assert names.count(_PROBE_SPAN_NAME) == 6, names
    section_names = [name for name in names if name.startswith(_SECTION_SPAN_PREFIX)]
    assert len(section_names) == 6, names
    assert {name.removeprefix(_SECTION_SPAN_PREFIX) for name in section_names} == set(_SECTION_NAMES), names


def _expected_root_attributes(body: dict[str, Any]) -> dict[str, Any]:
    """根片段期望属性——按规格独立构造：不可用的段（``available=false``）整体不写入、null 指标不写入.

    只读响应体的哨兵键与取值（不读服务内部状态）——与「空态数值不是观测量」的规格同向；
    降级段的结论由 ``health.status`` 与 ``health.build_degraded`` 给出。
    """
    outbox = body["events"]["outbox"]
    exceptions = body["events"]["exceptions"]
    agents_usable = body["agents"]["available"]
    latency_usable = body["latency"]["available"]
    tokens_usable = body["tokens"]["available"]
    cache_usable = body["cache"]["available"]
    latencies = {item["operation"]: item["p95_ms"] for item in body["latency"]["items"]}
    candidates: tuple[tuple[str, Any], ...] = (
        ("health.status", body["status"]),
        ("health.build_degraded", body["build_degraded"]),
        ("health.failed_components", sum(1 for item in body["components"]["items"] if item["status"] != "healthy")),
        ("agents.active", body["agents"]["active_sessions"] if agents_usable else None),
        ("agents.failed", body["agents"]["failed_count"] if agents_usable else None),
        ("retrieval.hybrid.p95_ms", latencies.get("retrieval.hybrid") if latency_usable else None),
        ("retrieval.layered.p95_ms", latencies.get("retrieval.layered") if latency_usable else None),
        ("token.today.total_tokens", body["tokens"]["today"]["total_tokens"] if tokens_usable else None),
        ("token.month.total_tokens", body["tokens"]["month"]["total_tokens"] if tokens_usable else None),
        ("token.month.cost_cny", body["tokens"]["month"]["cost_cny"] if tokens_usable else None),
        ("cache.hit_rate", body["cache"]["hit_rate"] if cache_usable else None),
        ("events.outbox_pending", None if outbox is None else outbox["counts_by_status"].get("pending", 0)),
        ("events.outbox_oldest_pending_age_seconds", None if outbox is None else outbox["oldest_pending_age_seconds"]),
        ("events.dead_letters_pending", body["events"]["dead_letters_pending"]),
        ("events.exception_total", None if exceptions is None else exceptions["total"]),
    )
    return {key: value for key, value in candidates if value is not None}


@then("根片段属性与响应体中可用段的指标逐值一致而对空指标与不可用段不写入")
def verify_root_span_attributes(context: dict[str, Any]) -> None:
    """根片段属性集恰等于规格期望集（逐值相等；null 指标与不可用段的键不在属性中）.

    期望集由测试侧按「不可用段整体不写入、null 指标不写入」独立构造，并带**期望构造自检**：对真实响应体的
    一次深拷贝人为置 ``tokens.available = false``——该副本的 ``token.*`` 三键必须不在期望集合中
    （期望构造若退化成「只滤 None」，自检即红）。
    """
    body = context["response"]
    roots = [span for span in _finished_spans(context) if span.name == _ROOT_SPAN_NAME]
    attributes = dict(roots[0].attributes)
    expected = _expected_root_attributes(body)
    assert set(attributes) == set(expected), (
        f"属性键漂移: 多出={sorted(set(attributes) - set(expected))} 缺失={sorted(set(expected) - set(attributes))}"
    )
    for key, value in expected.items():
        assert attributes[key] == value, f"{key}: {attributes[key]} != {value}"

    degraded_copy = copy.deepcopy(body)
    degraded_copy["tokens"]["available"] = False
    degraded_expected = _expected_root_attributes(degraded_copy)
    token_keys = {"token.today.total_tokens", "token.month.total_tokens", "token.month.cost_cny"}
    assert token_keys.isdisjoint(degraded_expected), (
        f"期望构造未按段可用性过滤——降级副本里仍期望 {sorted(token_keys & set(degraded_expected))}"
    )
    assert set(token_keys) <= set(expected), "自检前提：真实响应体的 tokens 段应可用（三个 token 键在期望集合中）"


@then("探测片段与分段片段的属性与响应体逐值一致")
def verify_child_span_attributes(context: dict[str, Any]) -> None:
    """每个探测片段的组件名、状态、耗时与每个分段片段的可用/降级哨兵等于响应体对应字段."""
    body = context["response"]
    spans = _finished_spans(context)
    probes = {span.attributes["health.component"]: dict(span.attributes) for span in spans if span.name == _PROBE_SPAN_NAME}
    assert set(probes) == {item["name"] for item in body["components"]["items"]}, sorted(probes)
    for item in body["components"]["items"]:
        attributes = probes[item["name"]]
        assert attributes["health.component_status"] == item["status"], (item, attributes)
        if item["latency_ms"] is None:
            assert "health.latency_ms" not in attributes, (item, attributes)
        else:
            assert attributes["health.latency_ms"] == item["latency_ms"], (item, attributes)
    sections = {
        span.name.removeprefix(_SECTION_SPAN_PREFIX): dict(span.attributes)
        for span in spans
        if span.name.startswith(_SECTION_SPAN_PREFIX)
    }
    for name, attributes in sections.items():
        assert attributes["health.section.available"] == body[name]["available"], (name, attributes)
        assert attributes["health.section.degraded"] == body[name]["degraded"], (name, attributes)


# ===================================================================
# AC-7 Steps（访问控制与网关准入）
# ===================================================================


@then("响应状态码为 200")
def verify_status_200(context: dict[str, Any]) -> None:
    """通用 200 断言."""
    assert context["status_code"] == 200, f"期望 200 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 401")
def verify_status_401(context: dict[str, Any]) -> None:
    """通用 401 断言."""
    assert context["status_code"] == 401, f"期望 401 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 403")
def verify_status_403(context: dict[str, Any]) -> None:
    """通用 403 断言."""
    assert context["status_code"] == 403, f"期望 403 实得 {context['status_code']}: {context['response']}"


@then("响应错误码为认证失败")
def verify_error_code_auth(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_205."""
    assert _error_code(context["last_response"]) == "EXCEPTION_205", context["response"]


@then("响应错误码为权限不足")
def verify_error_code_permission(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_204."""
    assert _error_code(context["last_response"]) == "EXCEPTION_204", context["response"]


@then("响应的拒绝阶段是角色路由")
def verify_stage_role_routing(context: dict[str, Any]) -> None:
    """error.context.stage == role_routing."""
    assert _error_context(context["last_response"]).get("stage") == "role_routing", context["response"]


@then("响应头包含认证质询头")
def verify_www_authenticate(context: dict[str, Any]) -> None:
    """WWW-Authenticate: Bearer."""
    assert context["response_headers"].get("www-authenticate") == "Bearer", context["response_headers"]


@then("响应头包含错误码与请求标识")
def verify_error_headers(context: dict[str, Any]) -> None:
    """X-Error-Code 与 X-Request-ID 双头."""
    assert "x-error-code" in context["response_headers"]
    assert "x-request-id" in context["response_headers"]


@then("响应头请求标识等于错误体请求标识")
def verify_request_id_matches(context: dict[str, Any]) -> None:
    """响应头 X-Request-ID 等于错误体的 request_id."""
    assert context["response_headers"]["x-request-id"] == context["response"]["request_id"]


# ===================================================================
# AC-8 Steps（CLI 触点——进程内直调）
# ===================================================================


def _invoke_cli(ctx: dict[str, Any], argv: list[str]) -> None:
    """in-process 直调 ``main_cli.main``（延迟 import）.

    直调前带关池双清（防 ConflictError 假红与共享循环上的死池）→ ``SystemExit`` 兜底捕获退出码 →
    直调后裸双清并复位共享循环。多次直调各次 stdout 分别保存（不共用覆写键）。
    """
    from src.entrypoints import main_cli

    ctx["_private_loop_cli"] = True
    _clear_resolver_caches()
    ctx["_capsys_ref"].readouterr()
    exit_code: int | None = None
    try:
        exit_code = int(main_cli.main(list(argv)))
    except SystemExit as error:
        exit_code = int(error.code or 0)
    finally:
        captured = ctx["_capsys_ref"].readouterr()
        ctx["cli_calls"].append({"argv": list(argv), "exit_code": exit_code, "stdout": captured.out, "stderr": captured.err})
        ctx["cli_exit_code"] = exit_code
        ctx["cli_stdout"] = captured.out
        ctx["cli_stderr"] = captured.err
        _evict_resolver_caches()
        asyncio.set_event_loop(ctx["_loop"])


@when("以表格格式执行系统健康命令")
def cli_health_table(context: dict[str, Any]) -> None:
    """sisys system health --format table."""
    _invoke_cli(context, ["system", "health", "--format", "table"])


@when("以结构化格式执行系统监控命令")
def cli_monitor_json(context: dict[str, Any]) -> None:
    """sisys system monitor --format json."""
    _invoke_cli(context, ["system", "monitor", "--format", "json"])


@when("以表格格式执行系统监控命令")
def cli_monitor_table(context: dict[str, Any]) -> None:
    """sisys system monitor --format table."""
    _invoke_cli(context, ["system", "monitor", "--format", "table"])


@when("以美化格式执行系统监控命令")
def cli_monitor_pretty(context: dict[str, Any]) -> None:
    """sisys system monitor --format pretty."""
    _invoke_cli(context, ["system", "monitor", "--format", "pretty"])


@when("以预演模式执行系统监控命令")
def cli_monitor_dry_run(context: dict[str, Any]) -> None:
    """sisys system monitor --dry-run --format json."""
    _invoke_cli(context, ["system", "monitor", "--dry-run", "--format", "json"])


@when("以模拟模式执行系统监控命令")
def cli_monitor_mock(context: dict[str, Any]) -> None:
    """sisys system monitor --mock --format json."""
    _invoke_cli(context, ["system", "monitor", "--mock", "--format", "json"])


@then("命令退出码为 0")
def verify_cli_exit_zero(context: dict[str, Any]) -> None:
    """最近一次直调退出码为 0."""
    assert context["cli_exit_code"] == 0, f"exit={context['cli_exit_code']} stderr={context['cli_stderr']!r}"


@then("两次命令退出码都为 0")
def verify_cli_two_exit_zeros(context: dict[str, Any]) -> None:
    """两次直调退出码均为 0."""
    codes = [call["exit_code"] for call in context["cli_calls"]]
    assert codes == [0, 0], f"exits={codes} stderr={[call['stderr'] for call in context['cli_calls']]}"


@then("三次命令退出码都为 0")
def verify_cli_three_exit_zeros(context: dict[str, Any]) -> None:
    """三次直调退出码均为 0."""
    codes = [call["exit_code"] for call in context["cli_calls"]]
    assert codes == [0, 0, 0], f"exits={codes} stderr={[call['stderr'] for call in context['cli_calls']]}"


@then("输出含六个组件名与各自状态")
def verify_cli_health_output(context: dict[str, Any]) -> None:
    """表格输出每个组件名恰占一行，状态单元格恰为 healthy 或 unhealthy.

    不做子串匹配——"healthy" 是 "unhealthy" 的子串（7-3 R1-F07 同型），子串判定分不出健康与不健康。
    """
    lines = [line for line in context["cli_stdout"].splitlines() if line.strip()]
    for name in _COMPONENT_NAMES:
        rows = [line for line in lines if line.split(" | ")[0].strip() == name]
        assert len(rows) == 1, f"组件 {name} 应恰有一行: {lines}"
        cells = [cell.strip() for cell in rows[0].split(" | ")]
        assert len(cells) >= 2 and cells[1] in {"healthy", "unhealthy"}, (
            f"组件 {name} 的状态单元格应为 healthy / unhealthy: {rows[0]}"
        )


@then("结构化输出可解析且含系统状态与以零时区标记结尾的生成时刻")
def verify_cli_json_output(context: dict[str, Any]) -> None:
    """JSON 输出可解析、含 status，generated_at 以 T 连接日期与时间、以 Z 结尾."""
    payload = json.loads(context["cli_calls"][0]["stdout"])
    assert payload["status"] in _HEALTH_STATUSES, payload.get("status")
    generated_at = payload["generated_at"]
    assert "T" in generated_at and generated_at.endswith("Z"), generated_at


@then("表格与美化输出都含摘要行字段")
def verify_cli_summary_outputs(context: dict[str, Any]) -> None:
    """表格与美化格式的输出含全部冻结摘要键."""
    for index in (1, 2):
        output = context["cli_calls"][index]["stdout"]
        missing = [key for key in _CLI_SUMMARY_KEYS if key not in output]
        assert not missing, f"第 {index + 1} 次输出缺摘要键 {missing}: {output}"


@then("预演输出声明消费仪表盘用例端口")
def verify_cli_dry_run_output(context: dict[str, Any]) -> None:
    """--dry-run 的 JSON 载荷 port 等于 health_dashboard_use_case."""
    payload = json.loads(context["cli_calls"][0]["stdout"])
    assert payload["port"] == _USE_CASE_PORT_NAME, payload


@then("模拟输出带模拟标记")
def verify_cli_mock_output(context: dict[str, Any]) -> None:
    """--mock 的 JSON 输出含 "mock": true."""
    assert '"mock": true' in context["cli_calls"][1]["stdout"], context["cli_calls"][1]["stdout"]


# ===================================================================
# AC-9 Steps（性能与并发）
# ===================================================================


@when("二十路并发请求健康度仪表盘")
def concurrent_dashboard_requests(context: dict[str, Any]) -> None:
    """asyncio.gather 20 路并发请求（同一 admin 令牌）."""
    _http_concurrent(context, _DASHBOARD_PATH, _CONCURRENT_DASHBOARD_REQUESTS, headers=context["admin_auth"])


@then("全部响应状态码都为 200")
def verify_all_200(context: dict[str, Any]) -> None:
    """一组响应全部 200."""
    codes = [record["status_code"] for record in context["responses"]]
    assert codes == [200] * _CONCURRENT_DASHBOARD_REQUESTS, codes


@then("每个响应体都是合法快照")
def verify_all_snapshots_valid(context: dict[str, Any]) -> None:
    """每个响应体均为合法快照（顶层键、状态枚举与两个哨兵键齐全——不是错误页）."""
    for record in context["responses"]:
        body = record["response"]
        assert set(body) == _TOP_LEVEL_KEYS, sorted(body)
        assert body["status"] in _HEALTH_STATUSES, body["status"]
        for name in _SECTION_NAMES:
            assert isinstance(body[name].get("available"), bool) and isinstance(body[name].get("degraded"), bool), name


# ===================================================================
# AC-10 Steps（API 契约与向后兼容）
# ===================================================================


@then("响应体通过接口文档的响应模型校验")
def verify_response_conforms_openapi(context: dict[str, Any]) -> None:
    """以 openapi.yaml 为根资源递归解全部引用，按 HealthDashboardResponse 校验真实响应实例."""
    from jsonschema import Draft202012Validator
    from openapi_spec_validator.readers import read_from_filename
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    spec, _ = read_from_filename(str(_OPENAPI_PATH))
    base_uri = "urn:sisys:openapi"
    resource = Resource.from_contents(dict(spec), default_specification=DRAFT202012)
    validator = Draft202012Validator(
        {"$ref": f"{base_uri}#/components/schemas/HealthDashboardResponse"},
        registry=Registry().with_resource(base_uri, resource),
    )
    errors = list(validator.iter_errors(context["response"]))
    assert not errors, f"响应体不符合 HealthDashboardResponse: {[error.message for error in errors]}"


@when("未携带令牌请求系统存活探测")
def anonymous_requests_health(context: dict[str, Any]) -> None:
    """无令牌 GET /api/v1/system/health（透传面）."""
    _http(context, "GET", _HEALTH_PATH)


@then("存活探测响应仍为就绪状态并带版本号")
def verify_health_unchanged(context: dict[str, Any]) -> None:
    """存活探测仍为 {status: ok, version}."""
    assert context["response"].get("status") == "ok", context["response"]
    assert isinstance(context["response"].get("version"), str), context["response"]


@when("自内网地址请求指标端点")
def request_metrics_from_intranet(context: dict[str, Any]) -> None:
    """内网段地址 GET /api/v1/system/metrics."""
    _http(context, "GET", _METRICS_PATH, client=(_intranet_address(context), 0))


@when("自基准测试保留段地址请求指标端点")
def request_metrics_from_benchmark_range(context: dict[str, Any]) -> None:
    """基准测试保留段地址 GET /api/v1/system/metrics."""
    _http(context, "GET", _METRICS_PATH, client=(_untrusted_address(context), 0))


# ===================================================================
# AC-11 Steps（架构守护——AST 扫描）
# ===================================================================


def _parse_module(relative_path: str) -> ast.Module:
    """解析源码模块的 AST（模块未交付时 FileNotFoundError——红形态为运行期失败，不连坐收集）."""
    return ast.parse((ROOT / relative_path).read_text(encoding="utf-8"))


def _imported_names(tree: ast.AST) -> list[str]:
    """收集全量 import 的模块名与导入名（含函数体内延迟 import）."""
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
            names.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _called_attribute_names(tree: ast.AST) -> set[str]:
    """收集全部被调用的属性名与裸函数名（ast.Call 的 func）."""
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                called.add(node.func.attr)
            elif isinstance(node.func, ast.Name):
                called.add(node.func.id)
    return called


@when("扫描仪表盘四个模块的源码")
def scan_dashboard_modules(context: dict[str, Any]) -> None:
    """解析服务、用例、路由与控制器四个模块."""
    context["scanned_trees"] = [
        _parse_module(path)
        for path in (
            _DASHBOARD_SERVICE_MODULE,
            _DASHBOARD_USE_CASE_MODULE,
            _DASHBOARD_ROUTE_MODULE,
            _DASHBOARD_CONTROLLER_MODULE,
        )
    ]


@then("零事件发布依赖与零发布订阅调用")
def verify_zero_event_publishing(context: dict[str, Any]) -> None:
    """四个模块零 EventPublisher import、零 publish/subscribe 调用（查询面零事件）."""
    for tree in context["scanned_trees"]:
        offenders = [name for name in _imported_names(tree) if name.rsplit(".", 1)[-1] == "EventPublisher"]
        assert not offenders, f"查询面不得依赖事件发布: {offenders}"
        called = _called_attribute_names(tree) & _EVENT_CALL_NAMES
        assert not called, f"查询面不得调用发布/订阅: {sorted(called)}"


@when("扫描聚合服务与用例两个模块的源码")
def scan_readonly_modules(context: dict[str, Any]) -> None:
    """解析聚合服务与查询用例两个模块."""
    context["scanned_trees"] = [_parse_module(path) for path in (_DASHBOARD_SERVICE_MODULE, _DASHBOARD_USE_CASE_MODULE)]


@then("零写方法调用")
def verify_zero_write_calls(context: dict[str, Any]) -> None:
    """服务与用例零写方法调用（按属性名精确匹配——set_attribute 不在列）."""
    for tree in context["scanned_trees"]:
        writes = _called_attribute_names(tree) & _WRITE_METHOD_NAMES
        assert not writes, f"查询面不得调用写方法: {sorted(writes)}"


@when("扫描本故事新增的领域层源码")
def scan_domain_modules(context: dict[str, Any]) -> None:
    """解析本 Story 新增的八个领域层模块."""
    context["scanned_trees"] = [_parse_module(path) for path in _DOMAIN_NEW_MODULES]


@then("第三方依赖导入零命中")
def verify_domain_zero_third_party(context: dict[str, Any]) -> None:
    """领域层新增文件的 import 只落标准库与 src.domain."""
    offenders: dict[str, list[str]] = {}
    for path, tree in zip(_DOMAIN_NEW_MODULES, context["scanned_trees"], strict=True):
        illegal = [
            name
            for name in _imported_names(tree)
            if name.split(".", 1)[0] not in sys.stdlib_module_names and not name.startswith("src.domain")
        ]
        if illegal:
            offenders[path] = illegal
    assert not offenders, f"领域层零第三方依赖被违反: {offenders}"


# ===================================================================
# AC-12 Steps（事件积压与异常计数）
# ===================================================================


@when("经真实发件箱仓储写入三条待发布事件")
def write_pending_outbox_events(context: dict[str, Any]) -> None:
    """经 outbox_repo.save 写入 3 条待发布事件（无请求 session——经 session_factory 独立会话提交）."""
    from src.domain.events.base import DomainEvent
    from src.domain.ports.resolver import resolve

    events = [
        DomainEvent(event_type="DashboardAcceptanceOutbox", source="acceptance", payload={"seq": index}) for index in range(3)
    ]
    context["outbox_event_ids"] = [str(event.event_id) for event in events]
    _register_outbox_cleanup(context, context["outbox_event_ids"])

    async def _save() -> None:
        repository = resolve("outbox_repo")
        for event in events:
            await repository.save(event)

    context["_loop"].run_until_complete(_save())


def _register_outbox_cleanup(context: dict[str, Any], event_ids: list[str]) -> None:
    """登记发件箱行的定向清理（按本场景的 event_id 精确删除）."""

    def _cleanup_rows() -> None:
        from tests.utils.side_effect_cleanup import pg_connect, run_coroutine

        async def _delete() -> None:
            conn = await pg_connect()
            try:
                await conn.execute("DELETE FROM event_outbox WHERE event_id = ANY($1::uuid[])", event_ids)
            finally:
                await conn.close()

        run_coroutine(_delete())

    context["_cleanup_actions"].append(_cleanup_rows)


@then("待发布事件数相对增长不少于三条")
def verify_outbox_pending_delta(context: dict[str, Any]) -> None:
    """events.outbox.counts_by_status 的 pending 相对基线增量不少于 3."""
    before = context["baseline_body"]["events"]["outbox"]["counts_by_status"].get("pending", 0)
    after = context["response"]["events"]["outbox"]["counts_by_status"].get("pending", 0)
    assert after - before >= 3, f"pending {before} -> {after}"


@then("最老待发布事件的年龄非负")
def verify_outbox_oldest_age(context: dict[str, Any]) -> None:
    """oldest_pending_age_seconds 非 null 且非负."""
    age = context["response"]["events"]["outbox"]["oldest_pending_age_seconds"]
    assert age is not None and age >= 0, age


@when("向真实死信队列入队一条死信")
def enqueue_dead_letter(context: dict[str, Any]) -> None:
    """在独立会话上下文内入队一条死信并按待处理状态定位（入队与定位都取请求 session）.

    清理登记先于入队：收尾以本场景的 event_id 定向取条目，再经既有 ``mark_action_taken`` 置为 processed
    （不删除）——入队失败、或共享库的 pending 死信多于定位窗口时，已提交的行不会成为孤儿。
    """
    from src.domain.events.base import DomainEvent
    from src.domain.ports.resolver import resolve
    from src.infrastructure.storage.postgresql.session_context import session_context

    event = DomainEvent(event_type="DashboardAcceptanceDeadLetter", source="acceptance", payload={})
    context["dead_letter_event_id"] = event.event_id

    def _cleanup_entry() -> None:
        from src.domain.ports.resolver import resolve
        from src.infrastructure.storage.postgresql.session_context import session_context
        from tests.utils.side_effect_cleanup import pg_connect, run_coroutine

        async def _locate() -> list[Any]:
            conn = await pg_connect()
            try:
                rows = await conn.fetch("SELECT id FROM dead_letter_queue WHERE event_id = $1", event.event_id)
            finally:
                await conn.close()
            return [row["id"] for row in rows]

        async def _mark(entry_ids: list[Any]) -> None:
            queue = resolve("dead_letter_queue")
            async with session_context(resolve("session_factory")):
                for entry_id in entry_ids:
                    await queue.mark_action_taken(entry_id, "acceptance cleanup")

        entry_ids = run_coroutine(_locate())
        if not entry_ids:
            return  # 入队失败、无行可标——零行即返回，不让 teardown 报错盖住原始失败
        context["_loop"].run_until_complete(_mark(entry_ids))

    context["_cleanup_actions"].append(_cleanup_entry)

    async def _enqueue() -> None:
        queue = resolve("dead_letter_queue")
        async with session_context(resolve("session_factory")):
            await queue.enqueue(event, "acceptance dashboard dead letter")
            entries = await queue.get_by_status("pending", limit=500)
        context["dead_letter_entry_id"] = next(entry.id for entry in entries if entry.event_id == event.event_id)

    context["_loop"].run_until_complete(_enqueue())


@then("待处理死信数相对增长不少于一条")
def verify_dead_letter_delta(context: dict[str, Any]) -> None:
    """events.dead_letters_pending 相对基线增量不少于 1."""
    before = context["baseline_body"]["events"]["dead_letters_pending"]
    after = context["response"]["events"]["dead_letters_pending"]
    assert after is not None and before is not None and after - before >= 1, f"{before} -> {after}"


@then("本场景的死信条目可按待处理状态定位")
def verify_dead_letter_located(context: dict[str, Any]) -> None:
    """入队后经 get_by_status 在待处理条目中定位到本场景条目."""
    assert context["dead_letter_entry_id"] is not None, "本场景死信条目未能在待处理状态中定位"


@when("经真实异常指标端口记录三次存储错误")
def record_storage_errors(context: dict[str, Any]) -> None:
    """经 exception_metrics 端口记录 3 次 StorageError/EXCEPTION_103."""
    from src.domain.ports.resolver import resolve

    port = resolve("exception_metrics")
    for _ in range(3):
        port.record_exception("StorageError", "EXCEPTION_103")


@then("存储错误码的计数与服务端错误数都相对增长恰为三次")
def verify_storage_error_delta(context: dict[str, Any]) -> None:
    """by_code 的 EXCEPTION_103 与 server_errors 相对基线增量恰为 3."""
    before, after = context["baseline_body"]["events"]["exceptions"], context["response"]["events"]["exceptions"]
    assert after["by_code"].get("EXCEPTION_103", 0) - before["by_code"].get("EXCEPTION_103", 0) == 3, (before, after)
    assert after["server_errors"] - before["server_errors"] == 3, (before, after)


@when("再经真实异常指标端口记录两次权限不足错误")
def record_permission_errors(context: dict[str, Any]) -> None:
    """记下当前响应为上一次后，记录 2 次 PermissionDeniedError/EXCEPTION_204（4xx 码）."""
    from src.domain.ports.resolver import resolve

    context["previous_body"] = context["response"]
    port = resolve("exception_metrics")
    for _ in range(2):
        port.record_exception("PermissionDeniedError", "EXCEPTION_204")


@then("权限不足错误码的计数相对增长恰为两次")
def verify_permission_error_delta(context: dict[str, Any]) -> None:
    """by_code 的 EXCEPTION_204 相对上一次增量恰为 2."""
    before, after = context["previous_body"]["events"]["exceptions"], context["response"]["events"]["exceptions"]
    assert after["by_code"].get("EXCEPTION_204", 0) - before["by_code"].get("EXCEPTION_204", 0) == 2, (before, after)


@then("服务端错误数相对上一次不变")
def verify_server_errors_unchanged(context: dict[str, Any]) -> None:
    """4xx 码不计入 server_errors."""
    assert (
        context["response"]["events"]["exceptions"]["server_errors"]
        == context["previous_body"]["events"]["exceptions"]["server_errors"]
    )


# ===================================================================
# ===================================================================
# 收尾验收（Task 11）：完成清单逐项确认
# ===================================================================

#: 文件清单「待创建」的源码模块（相对路径——File List 的 23 个）
_CREATED_SOURCE_MODULES: tuple[str, ...] = (
    "src/domain/value_objects/latency.py",
    "src/domain/services/latency_percentiles.py",
    "src/domain/ports/latency_metrics.py",
    "src/infrastructure/monitoring/latency_metrics.py",
    "src/infrastructure/config/latency_metrics.py",
    "src/domain/value_objects/health_status.py",
    "src/domain/value_objects/component_health.py",
    "src/domain/ports/component_probe.py",
    "src/domain/value_objects/token_usage.py",
    "src/domain/ports/token_usage_ledger.py",
    "src/application/ports/health_dashboard.py",
    "src/application/services/health_dashboard_service.py",
    "src/application/use_cases/get_health_dashboard.py",
    "src/infrastructure/config/token_usage.py",
    "src/infrastructure/config/health_dashboard.py",
    "src/infrastructure/monitoring/llm_usage_recorder.py",
    "src/infrastructure/monitoring/component_probes.py",
    "src/infrastructure/storage/postgresql/models/token_usage.py",
    "src/infrastructure/storage/postgresql/models/dead_letter_queue.py",
    "src/infrastructure/storage/postgresql/repository/token_usage_ledger_repository.py",
    "src/interfaces/api/health_dashboard.py",
    "src/interfaces/cli/commands/system_commands.py",
    "src/interfaces/cli/controllers/system_controller.py",
)

#: 文件清单中本 Story 新增的测试模块（收集数逐文件断言）
_NEW_TEST_PY_FILES: tuple[str, ...] = (
    "tests/acceptance/test_acceptance_health_dashboard.py",
    "tests/contracts/test_port_contract_health_dashboard.py",
    "tests/contracts/test_api_contract_health_dashboard.py",
    "tests/unit/domain/value_objects/test_latency.py",
    "tests/unit/domain/services/test_latency_percentiles.py",
    "tests/unit/infrastructure/monitoring/test_latency_metrics.py",
    "tests/unit/domain/value_objects/test_component_health.py",
    "tests/unit/domain/value_objects/test_token_usage.py",
    "tests/unit/infrastructure/monitoring/test_llm_usage_recorder.py",
    "tests/unit/infrastructure/monitoring/test_component_probes.py",
    "tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py",
    "tests/unit/infrastructure/messaging/test_outbox_backlog.py",
    "tests/unit/application/ports/test_health_dashboard.py",
    "tests/unit/application/services/test_health_dashboard_service.py",
    "tests/unit/application/use_cases/test_get_health_dashboard.py",
    "tests/unit/interfaces/api/test_health_dashboard_routes.py",
    "tests/unit/interfaces/cli/test_system_commands.py",
    "tests/unit/architecture/test_arch_health_dashboard.py",
    "tests/integration/test_integration_health_dashboard.py",
    "tests/integration/test_integration_token_usage.py",
)

#: 文件清单中本 Story 扩展的既有测试文件（存在性断言）
_EXTENDED_TEST_FILES: tuple[str, ...] = (
    "tests/environments.py",
    "tests/integration/conftest.py",
    "tests/integration/test_integration_layer_collaboration.py",
    "tests/unit/domain/ports/test_outbox_repository.py",
    "tests/unit/interfaces/api/test_app.py",
    "tests/unit/domain/services/test_gateway_route_policy.py",
    "tests/contracts/test_port_contract_agent_repository.py",
    "tests/contracts/test_port_contract_repositories.py",
    "tests/unit/application/test_hybrid_search_service.py",
    "tests/unit/application/services/test_layered_retrieval_service.py",
    "tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py",
    "tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py",
    "tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py",
    "tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py",
    "tests/unit/interfaces/api/test_exception_handlers.py",
    "tests/unit/application/test_tracing_decorator.py",
)

_STORY_TEST_FILES: tuple[str, ...] = (
    _FEATURE_FILE.relative_to(ROOT).as_posix(),
    *_NEW_TEST_PY_FILES,
    *_EXTENDED_TEST_FILES,
)

#: 故事文件（File List 是文件清单的单一事实源——上面的清单常量与之逐项对账）
_STORY_FILE = ROOT / "_bmad-output" / "implementation-artifacts" / "stories" / "7-4-health-dashboard.md"


def _file_list_entries() -> dict[str, tuple[str, ...]]:
    """故事文件 File List 两个区段的条目路径（「创建的文件」与「修改的既有文件」）."""
    text = _STORY_FILE.read_text(encoding="utf-8")
    created_start = text.index("**创建的文件/Created Files")
    modified_start = text.index("**修改的既有文件", created_start)
    end = text.index("> 零改动确认", modified_start)

    def _paths(block: str) -> tuple[str, ...]:
        return tuple(re.findall(r"^- \[[ x]\] `([^`]+)`", block, flags=re.MULTILINE))

    return {"created": _paths(text[created_start:modified_start]), "modified": _paths(text[modified_start:end])}


def _read(relative: str) -> str:
    """读仓库内文件的全文."""
    return (ROOT / relative).read_text(encoding="utf-8")


def _class_def(relative: str, name: str) -> ast.ClassDef:
    """取模块内指定类的定义节点（嵌套类全收集）."""
    return next(node for node in ast.walk(_parse_module(relative)) if isinstance(node, ast.ClassDef) and node.name == name)


def _function_def(relative: str, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """取模块内指定函数的定义节点（嵌套函数全收集；缺失返回 None）."""
    return next(
        (
            node
            for node in ast.walk(_parse_module(relative))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
        ),
        None,
    )


def _method_names(class_node: ast.ClassDef) -> set[str]:
    """类体内直接定义的方法名集合."""
    return {node.name for node in class_node.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _class_method(class_node: ast.ClassDef, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """取类体内直接定义的指定方法（缺失返回 None）."""
    return next(
        (node for node in class_node.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name),
        None,
    )


def _assigned_constant(tree: ast.Module, name: str) -> Any:
    """模块级常量的字面量值（兼容 ``NAME = value`` 与 ``NAME: type = value`` 两种形态；缺失返回 None）."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(target, "id", None) == name for target in node.targets):
            return getattr(node.value, "value", None)
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == name:
            return getattr(node.value, "value", None)
    return None


def _parameter_names(function_node: ast.FunctionDef | ast.AsyncFunctionDef | None) -> set[str]:
    """函数的全部参数名（含 keyword-only）."""
    if function_node is None:
        return set()
    args = function_node.args
    return {parameter.arg for parameter in (*args.posonlyargs, *args.args, *args.kwonlyargs)}


def _called_names(tree: ast.AST) -> set[str]:
    """全部调用中被调用的名字（obj.method() 取 method、func() 取 func）."""
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                called.add(node.func.attr)
            elif isinstance(node.func, ast.Name):
                called.add(node.func.id)
    return called


def _composition_port_specs() -> dict[str, dict[str, Any]]:
    """组合根内 register_port 调用的关键字面量与 impl 源码片段（按端口名索引）."""
    source = _read("src/composition_root.py")
    specs: dict[str, dict[str, Any]] = {}
    for call in ast.walk(ast.parse(source)):
        if not (isinstance(call, ast.Call) and getattr(call.func, "id", None) == "register_port"):
            continue
        literals = {
            keyword.arg: keyword.value.value
            for keyword in call.keywords
            if keyword.arg is not None and isinstance(keyword.value, ast.Constant)
        }
        impl = next((keyword.value for keyword in call.keywords if keyword.arg == "impl"), None)
        impl_source = (ast.get_source_segment(source, impl) or "") if impl is not None else ""
        specs[str(literals.get("name"))] = {"version": literals.get("version"), "impl_source": impl_source}
    return specs


def _source_identity_checks() -> list[tuple[str, str, bool]]:
    """逐项核对「待修改」源码文件的可断言标识——返回 (文件, 标识, 是否成立) 清单."""
    import src.application.ports.agent_tracing as tracing_module
    import src.infrastructure.messaging.outbox.postgres_dead_letter_queue as dlq_impl
    import src.infrastructure.storage.postgresql.models as models_module
    from src.domain.services.gateway_route_policy import build_default_route_table

    composition = "src/composition_root.py"
    specs = _composition_port_specs()
    new_ports = (
        "latency_metrics",
        "token_usage_ledger",
        "llm_usage_recorder",
        "component_health_probes",
        "health_dashboard_service",
        "health_dashboard_use_case",
        "dead_letter_queue",
    )
    service_factory = specs.get("health_dashboard_service", {}).get("impl_source", "")
    service_dependencies = (
        "component_health_probes",
        "latency_metrics",
        "token_usage_ledger",
        "agent_repository",
        "snapshot_repository",
        "cache_metrics",
        "outbox_repo",
        "dead_letter_queue",
        "exception_metrics",
        "agent_tracing",
    )
    tracing_keys = tracing_module.SpanAttributeKeys
    span_keys = (
        "HEALTH_STATUS",
        "HEALTH_BUILD_DEGRADED",
        "HEALTH_FAILED_COMPONENTS",
        "AGENTS_ACTIVE",
        "AGENTS_FAILED",
        "RETRIEVAL_HYBRID_P95_MS",
        "RETRIEVAL_LAYERED_P95_MS",
        "TOKEN_TODAY_TOTAL_TOKENS",
        "TOKEN_MONTH_TOTAL_TOKENS",
        "TOKEN_MONTH_COST_CNY",
        "CACHE_HIT_RATE",
        "EVENTS_OUTBOX_PENDING",
        "EVENTS_OUTBOX_OLDEST_PENDING_AGE_SECONDS",
        "EVENTS_DEAD_LETTERS_PENDING",
        "EVENTS_EXCEPTION_TOTAL",
        "HEALTH_COMPONENT",
        "HEALTH_COMPONENT_STATUS",
        "HEALTH_LATENCY_MS",
        "HEALTH_SECTION_AVAILABLE",
        "HEALTH_SECTION_DEGRADED",
    )
    table = build_default_route_table()
    rule_ids = [rule.rule_id for rule in table.rules]
    outbox_reads = {"count_by_status", "oldest_pending_at"}
    outbox_implementations = (
        ("src/infrastructure/messaging/outbox/outbox_repository.py", "PostgreSQLOutboxRepository"),
        ("src/infrastructure/messaging/outbox/inmemory_outbox.py", "InMemoryOutboxRepository"),
    )
    client_module = "src/infrastructure/external_services/llm/litellm_llm_client.py"
    dlq_module = "src/infrastructure/messaging/outbox/postgres_dead_letter_queue.py"
    handlers_module = "src/interfaces/api/exception_handlers.py"
    migration_019 = "deploy/postgresql/alembic/versions/019_token_usage_log.py"
    migration_020 = "deploy/postgresql/alembic/versions/020_dead_letter_queue.py"
    return [
        (
            composition,
            "七个新端口的注册块（各 v1.0.0）",
            all(specs.get(name, {}).get("version") == "v1.0.0" for name in new_ports),
        ),
        (
            composition,
            "三个既有端口升 v1.1.0",
            all(
                specs.get(name, {}).get("version") == "v1.1.0"
                for name in ("agent_repository", "outbox_repo", "exception_metrics")
            ),
        ),
        (
            composition,
            "两个检索服务工厂注入 latency_metrics",
            all(
                '"latency_metrics"' in specs.get(name, {}).get("impl_source", "")
                for name in ("hybrid_search_service", "layered_retrieval_service")
            ),
        ),
        (
            composition,
            "llm_client 工厂注入 llm_usage_recorder",
            '"llm_usage_recorder"' in specs.get("llm_client", {}).get("impl_source", ""),
        ),
        (
            composition,
            "聚合服务工厂按名解析十个端口并调用 get_server_error_codes",
            "get_server_error_codes" in service_factory
            and all(f'"{name}"' in service_factory for name in service_dependencies),
        ),
        (
            composition,
            "用例工厂按名解析 health_dashboard_service",
            '"health_dashboard_service"' in specs.get("health_dashboard_use_case", {}).get("impl_source", ""),
        ),
        (
            "src/entrypoints/api_app.py",
            "挂载 create_health_dashboard_router",
            "create_health_dashboard_router" in _called_names(_parse_module("src/entrypoints/api_app.py")),
        ),
        (
            "src/domain/services/gateway_route_policy.py",
            "具名规则 system-dashboard 紧随 metrics 且要求 admin",
            table.resolve("GET", "/api/v1/system/dashboard").required_role == "admin"
            and rule_ids.index("system-dashboard") == rule_ids.index("metrics") + 1,
        ),
        (
            handlers_module,
            "get_server_error_codes 顶层定义",
            "get_server_error_codes"
            in {node.name for node in _parse_module(handlers_module).body if isinstance(node, ast.FunctionDef)},
        ),
        (
            "src/interfaces/cli/main.py",
            "挂载 system 命令组",
            any(
                isinstance(call, ast.Call)
                and getattr(call.func, "attr", None) == "add_typer"
                and any(
                    keyword.arg == "name" and getattr(keyword.value, "value", None) == "system" for keyword in call.keywords
                )
                for call in ast.walk(_parse_module("src/interfaces/cli/main.py"))
            ),
        ),
        *[
            (
                relative,
                "__init__ 接受可选依赖 latency",
                "latency" in _parameter_names(_function_def(relative, "__init__")),
            )
            for relative in (
                "src/application/services/hybrid_search_service.py",
                "src/application/services/layered_retrieval_service.py",
            )
        ],
        (
            client_module,
            "用量捕获：常量 1.0 秒等待上限与可选依赖 usage_recorder",
            "usage_recorder" in _parameter_names(_function_def(client_module, "__init__"))
            and _assigned_constant(_parse_module(client_module), "USAGE_LEDGER_TIMEOUT_SECONDS") == 1.0,
        ),
        (
            "src/domain/ports/agent_repository.py",
            "端口追加 list_all",
            "list_all" in _method_names(_class_def("src/domain/ports/agent_repository.py", "AgentRepository")),
        ),
        (
            "src/infrastructure/storage/redis/redis_agent_repository.py",
            "Redis 实现追加 list_all",
            "list_all"
            in _method_names(_class_def("src/infrastructure/storage/redis/redis_agent_repository.py", "RedisAgentRepository")),
        ),
        (
            "src/domain/ports/outbox.py",
            "端口追加 count_by_status 与 oldest_pending_at",
            outbox_reads <= _method_names(_class_def("src/domain/ports/outbox.py", "OutboxRepository")),
        ),
        *[
            (
                relative,
                f"{class_name} 补 count_by_status 与 oldest_pending_at",
                outbox_reads <= _method_names(_class_def(relative, class_name)),
            )
            for relative, class_name in outbox_implementations
        ],
        (
            "src/domain/ports/dead_letter_queue.py",
            "端口追加 count_pending",
            "count_pending" in _method_names(_class_def("src/domain/ports/dead_letter_queue.py", "DeadLetterQueue")),
        ),
        (
            dlq_module,
            "模型自共享模型包 re-export 且构造器接受 session_factory",
            dlq_impl.DeadLetterQueueModel is models_module.DeadLetterQueueModel
            and "session_factory"
            in _parameter_names(_class_method(_class_def(dlq_module, "PostgresDeadLetterQueue"), "__init__")),
        ),
        (
            "src/infrastructure/messaging/inmemory_dead_letter_queue.py",
            "内存实现补 count_pending",
            "count_pending"
            in _method_names(
                _class_def("src/infrastructure/messaging/inmemory_dead_letter_queue.py", "InMemoryDeadLetterQueue")
            ),
        ),
        (
            "src/application/ports/exception_metrics_port.py",
            "端口追加 collect_as_dict",
            "collect_as_dict"
            in _method_names(_class_def("src/application/ports/exception_metrics_port.py", "ExceptionMetricsPort")),
        ),
        (
            "src/infrastructure/monitoring/exception_metrics_adapter.py",
            "适配器补 collect_as_dict 委托",
            "collect_as_dict"
            in _method_names(
                _class_def("src/infrastructure/monitoring/exception_metrics_adapter.py", "ExceptionMetricsAdapter")
            ),
        ),
        (
            "src/application/ports/agent_tracing.py",
            "span 名与 20 个属性键常量",
            tracing_module.SpanNames.HEALTH_DASHBOARD == "health_dashboard"
            and all(isinstance(getattr(tracing_keys, name, None), str) for name in span_keys),
        ),
        (
            "src/infrastructure/storage/postgresql/models/__init__.py",
            "导出两个新模型",
            all(getattr(models_module, name, None) is not None for name in ("TokenUsageLogModel", "DeadLetterQueueModel")),
        ),
        (
            migration_019,
            "revision 链 019 → 018",
            'revision = "019"' in _read(migration_019) and 'down_revision = "018"' in _read(migration_019),
        ),
        (
            migration_020,
            "revision 链 020 → 019",
            'revision = "020"' in _read(migration_020) and 'down_revision = "019"' in _read(migration_020),
        ),
        ("docs/api/openapi.yaml", "/system/dashboard 路径块", "  /system/dashboard:" in _read("docs/api/openapi.yaml")),
    ]


def _collected_counts(files: tuple[str, ...]) -> dict[str, int]:
    """子进程 ``pytest --collect-only -q`` 对给定测试文件的收集数（按文件计数）.

    子进程以 ``-o addopts=--strict-markers`` 覆盖 ini 的默认选项——不带覆盖率与 xdist
    （子进程写 ``.coverage`` 会污染父进程的覆盖数据）.
    """
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            "addopts=--strict-markers",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            *files,
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert completed.returncode == 0, f"测试文件收集失败:\n{completed.stdout}\n{completed.stderr}"
    counts = dict.fromkeys(files, 0)
    for line in completed.stdout.splitlines():
        collected_from = line.split("::", 1)[0]
        if collected_from in counts:
            counts[collected_from] += 1
    return counts


@when("逐项核对文件清单中待创建的源码模块")
def check_created_source_modules(context: dict[str, Any]) -> None:
    """待创建的源码模块：文件存在且可导入（缺失与不可导入分别登记，断言在 Then 步）."""
    context["created_source_missing"] = [module for module in _CREATED_SOURCE_MODULES if not (ROOT / module).is_file()]
    unimportable: list[str] = []
    for module in _CREATED_SOURCE_MODULES:
        try:
            importlib.import_module(module[:-3].replace("/", "."))
        except Exception as error:
            # 逐项核对到底后统一断言（首个失败不中断——清单一次报全）
            unimportable.append(f"{module}: {error!r}")
    context["created_source_unimportable"] = unimportable


@then("待创建的源码模块全部存在且可导入")
def verify_created_source_modules(context: dict[str, Any]) -> None:
    """缺失与不可导入清单均为空."""
    missing = context["created_source_missing"]
    unimportable = context["created_source_unimportable"]
    assert not missing and not unimportable, f"待创建的源码模块缺失: {missing}；不可导入: {unimportable}"


@when("逐项核对文件清单中待修改的源码文件")
def check_modified_source_files(context: dict[str, Any]) -> None:
    """逐项取「待修改」源码文件的可断言标识成立情况（登记清单，断言在 Then 步）."""
    context["source_identity_checks"] = _source_identity_checks()


def _diff(only_here: set[str], only_there: set[str]) -> str:
    """两侧差集的文字形态（对账失败时报出）."""
    return f"仅清单常量={sorted(only_here)} 仅 File List={sorted(only_there)}"


def _source_list_diffs() -> list[str]:
    """源码清单与故事 File List 的对账差异（空列表=一致——防清单自身漏列或多列）."""
    entries = _file_list_entries()
    created_src = {path for path in entries["created"] if path.startswith("src/")}
    identity_files = {relative for relative, _, _ in _source_identity_checks()}
    expected_identity = (
        {path for path in entries["modified"] if path.startswith("src/")}
        | {path for path in entries["created"] if path.startswith("deploy/")}
        | {"docs/api/openapi.yaml"}
    )
    diffs: list[str] = []
    if created_src != set(_CREATED_SOURCE_MODULES):
        diffs.append(f"待创建的源码模块清单与 File List 不一致: {_diff(set(_CREATED_SOURCE_MODULES), created_src)}")
    if identity_files != expected_identity:
        diffs.append(f"可断言标识清单与 File List 不一致: {_diff(identity_files, expected_identity)}")
    return diffs


def _test_list_diffs() -> list[str]:
    """测试清单与故事 File List 的对账差异（空列表=一致；清单内不得有重复条目）."""
    entries = _file_list_entries()
    story_tests = {path for path in (*entries["created"], *entries["modified"]) if path.startswith("tests/")}
    diffs = (
        []
        if set(_STORY_TEST_FILES) == story_tests
        else [f"测试清单与 File List 不一致: {_diff(set(_STORY_TEST_FILES), story_tests)}"]
    )
    duplicated = sorted({path for path in _STORY_TEST_FILES if _STORY_TEST_FILES.count(path) > 1})
    if duplicated:
        diffs.append(f"测试清单内有重复条目: {duplicated}")
    return diffs


@then("待修改的源码文件全部含本故事的可断言标识")
def verify_modified_source_files(context: dict[str, Any]) -> None:
    """每项标识均成立；源码清单与故事 File List 逐项一致；失败时报出 (文件, 标识) 清单."""
    failures = [(relative, identity) for relative, identity, holds in context["source_identity_checks"] if not holds]
    assert not failures, f"待修改的源码文件缺本故事的可断言标识: {failures}"
    assert not _source_list_diffs(), f"源码清单与故事 File List 不一致: {_source_list_diffs()}"


@when("逐项核对文件清单中的测试文件")
def check_story_test_files(context: dict[str, Any]) -> None:
    """测试文件存在性 + 新增测试模块的收集数（子进程 pytest --collect-only）."""
    context["missing_test_files"] = [relative for relative in _STORY_TEST_FILES if not (ROOT / relative).is_file()]
    context["collected_counts"] = _collected_counts(_NEW_TEST_PY_FILES)


@then("测试文件全部存在")
def verify_story_test_files_exist(context: dict[str, Any]) -> None:
    """缺失清单为空；测试清单与故事 File List 逐项一致."""
    assert not context["missing_test_files"], f"文件清单中的测试文件缺失: {context['missing_test_files']}"
    assert not _test_list_diffs(), f"测试清单与故事 File List 不一致: {_test_list_diffs()}"


@then("每个新增测试文件的收集数都大于 0")
def verify_each_new_test_file_collects(context: dict[str, Any]) -> None:
    """新增测试模块逐文件收集数 > 0（文件在而零收集即清单失守）."""
    empty = [relative for relative, count in context["collected_counts"].items() if count == 0]
    assert not empty, f"新增测试文件收集数为 0: {empty}"


# Scenario Bindings
# 33 个功能与架构场景 + 2 个收尾场景——@scenario 显式逐场景绑定（与验收模板一致），禁用 scenarios()。
# 需要外部服务的场景各自加挂 marker（文件名不触发 conftest 的自动服务标记）。
# ===================================================================


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "管理员查看健康度仪表盘")
def test_admin_views_dashboard(context: dict[str, Any]) -> None:
    """AC-1、AC-7：admin 令牌 200；六段与两个哨兵齐全；generated_at 为 UTC；Cache-Control: no-store."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘展示语义缓存命中率")
def test_cache_hit_rate(context: dict[str, Any]) -> None:
    """AC-1：经真实 cache_metrics 端口记 3 次命中 1 次未命中后相对增量恰为 3 与 1."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "Token 账本不可达时令牌段降级而仪表盘仍可用")
def test_tokens_section_degraded(context: dict[str, Any]) -> None:
    """AC-1、AC-4：PostgreSQL 断链后 200、令牌段降级、系统不健康、事件段子源降级."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "Agent 状态存储不可达时 Agent 段降级")
def test_agents_section_degraded(context: dict[str, Any]) -> None:
    """AC-1、AC-3：Redis 断链后服务级直调——Agent 段降级、redis 组件不健康."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "无检索样本时延迟段为空态")
def test_latency_empty_window(context: dict[str, Any]) -> None:
    """AC-1、AC-5：空窗口下 sample_count 为 0、四个分位数与达标标志为 null."""


@pytest.mark.neo4j
@pytest.mark.minio
@pytest.mark.qdrant
@scenario("test_acceptance_health_dashboard.feature", "仪表盘探测全部基础设施组件")
def test_six_components_probed(context: dict[str, Any]) -> None:
    """AC-2：六个组件名集合恒等于期望，健康环境下六项皆 healthy."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "Neo4j 不可达时该组件判不健康")
def test_neo4j_unhealthy(context: dict[str, Any]) -> None:
    """AC-2：Neo4j 断链后该组件 unhealthy 且 detail == check_failed."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "RabbitMQ 不可达时系统状态为不健康")
def test_rabbitmq_unhealthy(context: dict[str, Any]) -> None:
    """AC-2：RabbitMQ 断链后组件 unhealthy、系统状态 unhealthy."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘显示各 Agent 健康度")
def test_agent_health_items(context: dict[str, Any]) -> None:
    """AC-3：running 与 failed 两个真实 Agent 的状态、健康与失败原因逐字段相等."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘统计活跃会话数与并发上限")
def test_active_sessions(context: dict[str, Any]) -> None:
    """AC-3：活跃会话数与失败数的内部一致性；max_sessions == 10."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘展示 Agent 最近一次评估分数")
def test_agent_evaluation_scores(context: dict[str, Any]) -> None:
    """AC-3：经真实 agent_checkpoint.record 写入后四个分数逐值相等；无评估者为 null."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘统计今日与本月 Token 消耗与成本")
def test_token_usage_totals(context: dict[str, Any]) -> None:
    """AC-4：by_model 逐值等于写入量、month 等于 Σby_model、today 不大于 month."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘展示最近二十四小时 Token 消耗趋势")
def test_token_trend(context: dict[str, Any]) -> None:
    """AC-4：trend 恰 24 桶按小时升序首尾相接、当前小时桶增量不少于写入量."""


@pytest.mark.llm
@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "LLM 响应的真实用量自动入账")
def test_llm_usage_recorded(context: dict[str, Any]) -> None:
    """AC-4：真实 LLM 一次调用后生效模型的本月调用次数相对增量不少于 1（端点不可达则跳过）."""


@pytest.mark.qdrant
@scenario("test_acceptance_health_dashboard.feature", "执行一次真实检索调用后检索延迟样本递增")
def test_retrieval_latency_samples(context: dict[str, Any]) -> None:
    """AC-5：真实检索后 retrieval.layered 样本恰 +1、retrieval.hybrid 至少 +1."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "延迟统计反映样本分布")
def test_latency_percentiles(context: dict[str, Any]) -> None:
    """AC-5：已知样本集的 p50/p95/p99/max 精确值（nearest-rank）."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "检索延迟超出目标时系统状态为降级")
def test_latency_over_target_degraded(context: dict[str, Any]) -> None:
    """AC-5：20 个超目标样本使 within_target 为 false、系统状态 degraded（手工装配脱离共享库基线）."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘指标经 OpenTelemetry Trace 输出")
def test_dashboard_spans(context: dict[str, Any]) -> None:
    """AC-6：根片段 1 个、探测片段 6 个、分段片段 6 个，属性与响应体逐值相等."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "追踪未启用时仪表盘构建不受影响")
def test_tracing_disabled(context: dict[str, Any]) -> None:
    """AC-6：create_span 句柄为 None 的降级分支下仪表盘照常 200 且六段齐全."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "未携带令牌请求仪表盘被网关拒绝")
def test_anonymous_rejected(context: dict[str, Any]) -> None:
    """AC-7：401 + EXCEPTION_205 + WWW-Authenticate/X-Error-Code/X-Request-ID."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "普通用户请求仪表盘被网关拒绝")
def test_non_admin_rejected(context: dict[str, Any]) -> None:
    """AC-7：真实登录的普通用户 403 + EXCEPTION_204 + context.stage == role_routing."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "命令行查看系统组件健康")
def test_cli_health(context: dict[str, Any]) -> None:
    """AC-8：system health --format table 退出 0，输出含六个组件名与状态."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "命令行监控支持三种输出格式")
def test_cli_monitor_formats(context: dict[str, Any]) -> None:
    """AC-8：system monitor 三种格式各退出 0；JSON 可解析且以 Z 结尾；表格与美化含摘要键."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "命令行监控的预览与模拟模式")
def test_cli_dry_run_and_mock(context: dict[str, Any]) -> None:
    """AC-8：--dry-run 声明消费仪表盘用例端口；--mock 输出带模拟标记."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "并发查看二十个仪表盘全部成功")
def test_concurrent_dashboards(context: dict[str, Any]) -> None:
    """AC-9：20 路并发全部 200，响应体均为合法快照."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘响应符合 OpenAPI 契约")
def test_response_conforms_contract(context: dict[str, Any]) -> None:
    """AC-10：真实响应实例通过 HealthDashboardResponse 的 jsonschema 校验."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "既有系统端点行为保持不变")
def test_existing_system_endpoints(context: dict[str, Any]) -> None:
    """AC-10：存活探测免认证且形态不变；指标端点内网来源 200、非内网来源 403."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘模块不依赖事件发布")
def test_zero_events(context: dict[str, Any]) -> None:
    """AC-11：四个模块零 EventPublisher import、零 publish/subscribe 调用."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘查询只读不写存储")
def test_readonly_query(context: dict[str, Any]) -> None:
    """AC-11：服务与用例零写方法调用."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "领域层零第三方依赖")
def test_domain_zero_third_party(context: dict[str, Any]) -> None:
    """AC-11：新增 domain 文件第三方 import 零命中."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘展示事件发件箱积压")
def test_outbox_backlog(context: dict[str, Any]) -> None:
    """AC-12：写入 3 条真实待发布事件后 pending 相对增量不少于 3、最老年龄非负."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘展示死信待处理数")
def test_dead_letters_pending(context: dict[str, Any]) -> None:
    """AC-12：入队一条真实死信后待处理数相对增量不少于 1 且条目可定位."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "仪表盘展示进程启动以来的异常计数")
def test_exception_counts(context: dict[str, Any]) -> None:
    """AC-12：5xx 码计入 server_errors、4xx 码不计入（相对增量）."""


# ===================================================================
# Scenario Bindings（收尾验收——Task 11）
# ===================================================================


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "源码完成清单逐项确认")
def test_source_completion_checklist(context: dict[str, Any]) -> None:
    """收尾：待创建的源码模块全部存在且可导入；待修改的源码文件全部含本故事的可断言标识."""


@pytest.mark.redis
@scenario("test_acceptance_health_dashboard.feature", "测试完成清单逐项确认")
def test_test_completion_checklist(context: dict[str, Any]) -> None:
    """收尾：文件清单中的测试文件全部存在；每个新增测试文件的收集数都大于 0."""


# ===================================================================
# Scenario Reconciliation（场景绑定对账）
# ===================================================================


def test_feature_scenarios_all_bound() -> None:
    """feature 文件的全部场景各有且仅有一个逐字绑定的 @scenario（防 scenarios() 双执行与漏绑定）."""
    feature_text = _FEATURE_FILE.read_text(encoding="utf-8")
    declared = re.findall(r"^\s*场景(?:大纲)?\s*:\s*(.+?)\s*$", feature_text, flags=re.MULTILINE)
    source = Path(__file__).read_text(encoding="utf-8")
    bound = re.findall(r'@scenario\(\s*"test_acceptance_health_dashboard\.feature"\s*,\s*"([^"]+)"\s*\)', source)
    assert len(declared) == len(set(declared)), "feature 内场景名重复"
    assert len(bound) == len(set(bound)), "@scenario 绑定重复"
    assert set(declared) == set(bound), (
        f"场景与绑定不一致：未绑定={sorted(set(declared) - set(bound))} 多余={sorted(set(bound) - set(declared))}"
    )
    assert len(declared) == 35, f"Task 11 收尾后功能、架构与收尾场景应为 35 个（实得 {len(declared)}）"
