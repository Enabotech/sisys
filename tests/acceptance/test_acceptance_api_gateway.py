"""Story 7-3 — API 网关统一入口验收测试（BDD 步骤实现）。

真实服务声明：
    - 全部场景经 ``create_app()`` 全量装配（网关中间件 + 会话中间件 + 真实认证服务），
      Redis、PostgreSQL 不可达时 ``pytest.skip`` 动态跳过；全程不使用替身与间谍。
    - 令牌经真实登录取得（直建用户行 → POST /api/v1/auth/login）；admin 令牌取「真实用户行 +
      真实 ``JWTService`` 签发的 roles=["admin"] 令牌」（共享库无预置 admin 角色行而角色名全库
      唯一——7-2 集成先例）。
    - 调用计数类断言（下游未被调用、认证恰一次、会话工厂未被调用）由单测与集成承载，本文件不含间谍。

身份隔离（两段地址，按场景随机取址）：
    - 不可信或非内网样本取基准测试保留段 ``198.18.0.0/15``；需要内网来源的样本取 ``10.255.0.0/16``。
      经 ``httpx.ASGITransport(client=…)`` 直设对端；只有配额敏感的场景需要唯一地址。
    - 限流键按精确键名删除（场景内登记即预清一次，收尾再删）；禁止模式删除。

事件循环与清理：文件级共享事件循环；setup/teardown 双清 resolver 缓存，双清前在共享循环上关闭
``redis_connection_manager`` 单例持有的连接池并 dispose PG 引擎（被驱逐的池不随驱逐显式关闭）。
``context`` 夹具请求 ``monkeypatch``，teardown 在 ``monkeypatch.undo()`` 之后才清缓存——环境变量还原
后再驱逐按病态配置构造的单例。

Run with:
    poetry run pytest tests/acceptance/test_acceptance_api_gateway.py -v
"""

from __future__ import annotations

import ast
import asyncio
import importlib
import os
import random
import re
import socket
import subprocess
import sys
import uuid as uuid_module
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pytest_bdd import given, scenario, then, when

pytestmark = pytest.mark.xdist_group("blm-planning-perf")

# ===================================================================
# Constants
# ===================================================================

_PROTECTED_PATH = "/api/v1/auth/me"
_HEALTH_PATH = "/api/v1/system/health"
_METRICS_PATH = "/api/v1/system/metrics"
_LOGIN_PATH = "/api/v1/auth/login"
_REFRESH_PATH = "/api/v1/auth/refresh"
_LOGOUT_PATH = "/api/v1/auth/logout"
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")
_OAUTH2_REDIRECT_PATH = "/docs/oauth2-redirect"
# 标准路由的请求体探针端点：透传 + 标准档上限 + 到达应用时对非法请求体只回 4xx、无状态变化
_STANDARD_BODY_PROBE_PATH = _REFRESH_PATH
_AUDIT_ADMIN_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("GET", "/api/v1/audit/logs"),
    ("GET", f"/api/v1/audit/logs/{uuid_module.uuid4()}"),
    ("POST", "/api/v1/audit/verify"),
    ("GET", "/api/v1/audit/archive/status"),
    ("POST", "/api/v1/audit/archive"),
)
_ROLE_WRITE_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("POST", "/api/v1/roles"),
    ("PUT", f"/api/v1/roles/{uuid_module.uuid4()}"),
    ("DELETE", f"/api/v1/roles/{uuid_module.uuid4()}"),
    ("POST", f"/api/v1/roles/{uuid_module.uuid4()}/permissions"),
    ("DELETE", f"/api/v1/roles/{uuid_module.uuid4()}/permissions/{uuid_module.uuid4()}"),
)
_TEST_PASSWORD = "Acceptance#2026"  # pragma: allowlist secret
_RATE_LIMIT_HEADERS = ("x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset")
_SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
}

_FEATURE_FILE = Path(__file__).with_suffix(".feature")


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


async def _close_redis_pool() -> None:
    """关闭 redis_connection_manager 单例持有的连接池（被驱逐的池不会随驱逐显式关闭）."""
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    manager = resolver._instances.get("redis_connection_manager")
    if manager is None:
        return
    try:
        await manager.close()
    except Exception:
        # 指向不可达端点的管理器关闭失败不得阻断缓存清理
        pass


def _clear_resolver_caches() -> None:
    """双清 resolver SINGLETON/SCOPED 缓存——先关 Redis 池与 PG 引擎（在共享循环上）."""
    from src.domain.ports.resolver import get_resolver

    loop = _shared_loop()
    resolver = get_resolver()
    try:
        loop.run_until_complete(_close_redis_pool())
    finally:
        engine = resolver._instances.get("postgresql_async_engine")
        if engine is not None:
            loop.run_until_complete(engine.dispose())
        resolver.clear_singleton()
        resolver.clear_scoped()


# ===================================================================
# Fixtures
# ===================================================================


@pytest.fixture
def context(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """跨步共享状态 + 共享事件循环；setup/teardown 双清 resolver 缓存.

    teardown 顺序：清理链（逆序）→ ``monkeypatch.undo()``（环境变量还原）→ 关池并清缓存——
    清缓存必然发生在环境变量还原之后，按紧配额或断链配置构造的单例不污染同 worker 的后续场景。
    """
    _clear_resolver_caches()
    ctx: dict[str, Any] = {
        "_loop": _shared_loop(),
        "_monkeypatch": monkeypatch,
        "_cleanup_actions": [],
        "_ratelimit_keys": [],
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
        _clear_resolver_caches()
    finally:
        if failures:
            raise AssertionError(f"teardown 定向清理失效（测试自包含被破坏）: {failures}")


def _require_services() -> None:
    """PG + Redis 双探测（不可达 pytest.skip——环境门控动态形态）."""
    from tests.environments import get_test_env

    env = get_test_env()
    for host, port, name in ((env.postgres.host, env.postgres.port, "PostgreSQL"), (env.redis.host, env.redis.port, "Redis")):
        probe = socket.socket()
        probe.settimeout(1.0)
        try:
            probe.connect((host, int(port)))
        except OSError as error:
            pytest.skip(f"{name} not available at {host}:{port}: {error}")
        finally:
            probe.close()


# ===================================================================
# Helpers: app assembly & HTTP
# ===================================================================


def _real_app(ctx: dict[str, Any]) -> None:
    """真实服务装配（create_app 全量——网关中间件随应用工厂装配）."""
    from src.entrypoints.api_app import create_app

    ctx["_app"] = create_app()


def _rebuild_app(ctx: dict[str, Any]) -> None:
    """按当前环境变量重建应用：先关池并清缓存，使网关服务单例按新配置重建."""
    _clear_resolver_caches()
    ctx["_loop"] = _shared_loop()
    _real_app(ctx)


def _client_for(ctx: dict[str, Any], client: tuple[str, int] | None = None) -> httpx.AsyncClient:
    """构造 httpx 客户端（ASGITransport；client 直设对端地址——缺省回环）."""
    transport = httpx.ASGITransport(app=ctx["_app"], client=client or ("127.0.0.1", 0))
    return httpx.AsyncClient(transport=transport, base_url="http://acc-gateway")


def _http(ctx: dict[str, Any], method: str, path: str, *, client: tuple[str, int] | None = None, **kwargs: Any) -> None:
    """单 loop HTTP 请求 helper（结果写入 ctx：status_code / response / response_headers / last_response）."""

    async def _do() -> httpx.Response:
        async with _client_for(ctx, client) as http:
            return await http.request(method, path, **kwargs)

    resp = ctx["_loop"].run_until_complete(_do())
    ctx["last_path"] = path
    _record_response(ctx, resp)


def _record_response(ctx: dict[str, Any], resp: Any) -> dict[str, Any]:
    """把一次响应记录为可断言形态（状态码、小写头字典、JSON 体；空体——如 204——记为空字典）."""
    content_type = resp.headers.get("content-type", "")
    text = resp.text
    if not text:
        body: dict[str, Any] = {}
    elif content_type.startswith("application/json"):
        body = resp.json()
    else:
        body = {"text": text}
    record = {
        "status_code": resp.status_code,
        "headers": {k.lower(): v for k, v in resp.headers.items()},
        "response": body,
        "raw": resp,
    }
    ctx["status_code"] = record["status_code"]
    ctx["response"] = record["response"]
    ctx["response_headers"] = record["headers"]
    ctx["last_response"] = record
    return record


def _http_many(
    ctx: dict[str, Any],
    requests: list[tuple[str, str, dict[str, Any]]],
    *,
    concurrent: bool = False,
) -> list[dict[str, Any]]:
    """多次请求（串行或 asyncio.gather 并发）——每项 (method, path, kwargs)，kwargs 内 ``_client`` 为对端地址；
    返回响应记录列表（与请求保序，并发形态下亦按请求序）."""
    prepared = [
        (method, path, {k: v for k, v in kwargs.items() if k != "_client"}, kwargs.get("_client"))
        for method, path, kwargs in requests
    ]

    async def _one(method: str, path: str, kwargs: dict[str, Any], client: tuple[str, int] | None) -> httpx.Response:
        async with _client_for(ctx, client) as http:
            return await http.request(method, path, **kwargs)

    async def _sequential() -> list[httpx.Response]:
        responses: list[httpx.Response] = []
        for method, path, kwargs, client in prepared:
            responses.append(await _one(method, path, kwargs, client))
        return responses

    async def _concurrent() -> list[httpx.Response]:
        return list(await asyncio.gather(*(_one(method, path, kwargs, client) for method, path, kwargs, client in prepared)))

    responses = ctx["_loop"].run_until_complete(_concurrent() if concurrent else _sequential())
    records = [_record_response(ctx, resp) for resp in responses]
    ctx["last_path"] = prepared[-1][1]
    ctx["responses"] = records
    return records


# ===================================================================
# Helpers: identity, login, cleanup
# ===================================================================


def _untrusted_address(ctx: dict[str, Any]) -> str:
    """不可信 / 非内网样本地址（基准测试保留段 198.18.0.0/15——按场景随机）."""
    return f"198.18.{random.randint(0, 31)}.{random.randint(1, 254)}"


def _intranet_address(ctx: dict[str, Any]) -> str:
    """需要内网来源的样本地址（10.255.0.0/16——指标端点白名单放行）."""
    return f"10.255.{random.randint(0, 255)}.{random.randint(1, 254)}"


def _redis_delete_keys(keys: list[str]) -> int:
    """按精确键名删除限流键（禁模式删除；键为空时直接返回 0）."""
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


def _create_user(ctx: dict[str, Any], prefix: str) -> tuple[str, str]:
    """直建真实用户行（bcrypt 哈希——一次性用户名），返回 (username, user_id)."""
    from src.domain.ports.resolver import resolve
    from src.infrastructure.security.encryption_service import EncryptionService
    from src.infrastructure.storage.postgresql.models import UserModel

    username = f"{prefix}_{uuid_module.uuid4().hex[:8]}"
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


def _login(ctx: dict[str, Any], *, headers: dict[str, str] | None = None, client: tuple[str, int] | None = None) -> None:
    """创建测试用户并真实登录（回环对端；登记用户层限流键清理）."""
    _create_user(ctx, "gw_acc")
    _http(
        ctx,
        "POST",
        _LOGIN_PATH,
        json={"username": ctx["test_username"], "password": ctx["test_password"]},
        headers=headers,
        client=client,
    )
    body = ctx["response"]
    ctx["access_token"] = body.get("access_token", "")
    ctx["refresh_token"] = body.get("refresh_token", "")
    ctx["auth"] = _bearer(ctx["access_token"])
    ctx["user_id"] = body.get("user", {}).get("id", "")
    if ctx["user_id"]:
        _register_ratelimit_key(ctx, _ratelimit_key("user", ctx["user_id"]))


def _admin_token(ctx: dict[str, Any]) -> None:
    """管理员令牌：真实用户行 + 真实 JWTService 签发的 admin 角色令牌（7-2 集成先例）."""
    from src.infrastructure.config.auth import AuthConfig
    from src.infrastructure.security.jwt_service import JWTService

    username, user_id = _create_user(ctx, "gw_admin")
    token = JWTService(AuthConfig.from_env()).create_access_token(
        user_id=uuid_module.UUID(user_id),
        username=username,
        roles=["admin"],
    )
    ctx["admin_auth"] = _bearer(token)
    _register_ratelimit_key(ctx, _ratelimit_key("user", user_id))


def _count_pg_scalar(sql: str, *params: Any) -> int:
    """只读计数助手（asyncpg 直连）."""
    from tests.utils.side_effect_cleanup import pg_connect, run_coroutine

    async def _count() -> int:
        conn = await pg_connect()
        try:
            return int(await conn.fetchval(sql, *params))
        finally:
            await conn.close()

    return int(run_coroutine(_count()))


def _error_code(record: dict[str, Any]) -> str:
    """错误体的 error.code."""
    return str(record["response"].get("error", {}).get("code", ""))


def _error_context(record: dict[str, Any]) -> dict[str, Any]:
    """错误体的 error.context."""
    return dict(record["response"].get("error", {}).get("context", {}) or {})


# ===================================================================
# Background Steps
# ===================================================================


@given("网关应用已按当前配置装配完成")
def gateway_app_assembled(context: dict[str, Any]) -> None:
    """真实服务探活 + create_app 全量装配（网关中间件随应用工厂装配）."""
    _require_services()
    _real_app(context)


# ===================================================================
# AC-1 Steps（默认拒绝）
# ===================================================================


@when("未携带令牌请求受保护端点")
def request_protected_without_token(context: dict[str, Any]) -> None:
    """GET /api/v1/auth/me 无 Authorization 头."""
    _http(context, "GET", _PROTECTED_PATH)


@when("未携带令牌请求不存在的路径")
def request_unknown_path_without_token(context: dict[str, Any]) -> None:
    """GET /api/v1/not-exist（/api/v1 下的未知路径）无令牌."""
    context["unknown_path"] = f"/api/v1/not-exist-{uuid_module.uuid4().hex[:8]}"
    _http(context, "GET", context["unknown_path"])


@when("以普通用户登录换取令牌后请求同一路径")
def login_then_request_unknown_path(context: dict[str, Any]) -> None:
    """登录后携带令牌请求同一未知路径（应用的 404 语义保留）."""
    _login(context)
    _http(context, "GET", context["unknown_path"], headers=context["auth"])


@when("请求存活探测端点")
def request_health(context: dict[str, Any]) -> None:
    """GET /api/v1/system/health（回环对端，不带转发头——静默回退）."""
    _http(context, "GET", _HEALTH_PATH)


# ===================================================================
# AC-2 Steps（统一认证）
# ===================================================================


@when("以测试用户凭证请求登录端点")
def request_login_with_test_user(context: dict[str, Any]) -> None:
    """创建测试用户 → POST /api/v1/auth/login（真实认证服务）."""
    _login(context)


@given("以普通用户登录换取令牌")
@when("以普通用户登录换取令牌")
def login_as_normal_user(context: dict[str, Any]) -> None:
    """创建普通用户并真实登录（令牌写入 ctx）——同一文本兼作 Given 与 When."""
    _login(context)


@when("使用登录响应中的刷新令牌请求刷新端点")
def request_refresh_with_refresh_token(context: dict[str, Any]) -> None:
    """POST /api/v1/auth/refresh（refresh_token 取自同场景的登录响应）."""
    _http(context, "POST", _REFRESH_PATH, json={"refresh_token": context["refresh_token"]})


@when("携带访问令牌请求登出端点")
def request_logout_with_access_token(context: dict[str, Any]) -> None:
    """POST /api/v1/auth/logout（Bearer 访问令牌）."""
    _http(context, "POST", _LOGOUT_PATH, headers=context["auth"])


@when("携带访问令牌请求当前用户端点")
def request_me_with_access_token(context: dict[str, Any]) -> None:
    """GET /api/v1/auth/me（Bearer 访问令牌）."""
    _http(context, "GET", _PROTECTED_PATH, headers=context["auth"])


@then("响应包含当前登录用户名")
def verify_response_contains_username(context: dict[str, Any]) -> None:
    """响应 user.username 等于登录用户名."""
    assert context["response"].get("username") == context["test_username"], context["response"]


@when("携带以另一密钥签发的令牌请求当前用户端点")
def request_me_with_other_key_token(context: dict[str, Any]) -> None:
    """以另一密钥的 JWTService 签发令牌（验签必败）."""
    from src.infrastructure.config.auth import AuthConfig
    from src.infrastructure.security.jwt_service import JWTService

    other = JWTService(AuthConfig(jwt_secret_key="another-secret-key-" + "x" * 40, jwt_expiration_hours=1))
    token = other.create_access_token(user_id=uuid_module.uuid4(), username="other-key", roles=["user"])
    _http(context, "GET", _PROTECTED_PATH, headers=_bearer(token))


@when("携带已过期的令牌请求当前用户端点")
def request_me_with_expired_token(context: dict[str, Any]) -> None:
    """以应用密钥签发已过期令牌."""
    from src.infrastructure.config.auth import AuthConfig
    from src.infrastructure.security.jwt_service import JWTService

    service = JWTService(AuthConfig.from_env())
    token = service.create_access_token(
        user_id=uuid_module.uuid4(),
        username="expired",
        roles=["user"],
        expires_delta=timedelta(seconds=-5),
    )
    _http(context, "GET", _PROTECTED_PATH, headers=_bearer(token))


@when("再以同一访问令牌请求当前用户端点")
def request_me_again_with_same_token(context: dict[str, Any]) -> None:
    """登出后再以同一访问令牌请求受保护端点."""
    _http(context, "GET", _PROTECTED_PATH, headers=context["auth"])


@when("携带伪造令牌以测试用户凭证请求登录端点")
def request_login_with_forged_bearer(context: dict[str, Any]) -> None:
    """登录端点带伪造 Bearer 头（透传——网关不做认证判定，交由应用处理）."""
    _create_user(context, "gw_acc")
    _http(
        context,
        "POST",
        _LOGIN_PATH,
        json={"username": context["test_username"], "password": context["test_password"]},
        headers=_bearer("forged-token-not-a-jwt"),
    )
    assert context["response"].get("access_token"), context["response"]
    context["access_token"] = context["response"]["access_token"]


# ===================================================================
# AC-3 Steps（角色路由）
# ===================================================================


@when("携带该令牌依次请求全部审计管理操作")
def request_all_audit_admin_operations(context: dict[str, Any]) -> None:
    """5 个审计管理操作（全部方法）依次请求."""
    context["admin_results"] = _http_many(
        context,
        [(method, path, {"headers": context["auth"], "json": {}}) for method, path in _AUDIT_ADMIN_OPERATIONS],
    )


@when("携带该令牌依次请求全部角色写操作")
def request_all_role_write_operations(context: dict[str, Any]) -> None:
    """5 个角色写操作依次请求（请求体携带本场景唯一角色名前缀）."""
    role_name = f"gw_role_{uuid_module.uuid4().hex[:8]}"
    context["role_name"] = role_name
    context["role_results"] = _http_many(
        context,
        [
            (method, path, {"headers": context["auth"], "json": {"name": role_name, "description": "gw"}})
            for method, path in _ROLE_WRITE_OPERATIONS
        ],
    )


@then("每个响应状态码都为 403")
def verify_each_status_403(context: dict[str, Any]) -> None:
    """上一组响应全部 403."""
    records = context["responses"]
    assert records and all(r["status_code"] == 403 for r in records), [r["status_code"] for r in records]


@then("每个响应错误码都为权限不足")
def verify_each_error_code_permission(context: dict[str, Any]) -> None:
    """上一组响应全部 EXCEPTION_204."""
    codes = [_error_code(r) for r in context["responses"]]
    assert all(code == "EXCEPTION_204" for code in codes), codes


@then("每个响应的拒绝阶段都是角色路由")
def verify_each_stage_role_routing(context: dict[str, Any]) -> None:
    """上一组响应的 context.stage 恒为 role_routing（应用侧 admin 门同样 403 但不带 stage）."""
    stages = [_error_context(r).get("stage") for r in context["responses"]]
    assert all(stage == "role_routing" for stage in stages), stages


@then("本场景未产生角色与审计副作用")
def verify_no_role_or_audit_side_effects(context: dict[str, Any]) -> None:
    """无副作用：本场景唯一角色名前缀的 roles 行数为 0、以本场景用户为 actor 的审计行数为 0
    （按场景身份过滤——不做全表计数）."""
    role_prefix = context["role_name"].rsplit("_", 1)[0] + "_"
    role_rows = _count_pg_scalar("SELECT COUNT(*) FROM roles WHERE name LIKE $1", f"{role_prefix}%")
    assert role_rows == 0, f"角色写操作不应落库: {role_rows}"
    audit_rows = _count_pg_scalar("SELECT COUNT(*) FROM audit_log WHERE actor = $1", context["test_username"])
    assert audit_rows == 0, f"审计管理操作不应落库: {audit_rows}"


@given("管理员身份的令牌已签发")
def admin_token_issued(context: dict[str, Any]) -> None:
    """真实用户行 + 真实 JWTService 签发的 admin 令牌."""
    _admin_token(context)


@when("携带管理员令牌请求审计日志检索端点")
def admin_request_audit_logs(context: dict[str, Any]) -> None:
    """GET /api/v1/audit/logs（admin）."""
    _http(context, "GET", "/api/v1/audit/logs", headers=context["admin_auth"])


@when("携带管理员令牌请求角色列表端点")
def admin_request_role_list(context: dict[str, Any]) -> None:
    """GET /api/v1/roles（admin）."""
    _http(context, "GET", "/api/v1/roles", headers=context["admin_auth"])


# ===================================================================
# AC-4 Steps（分层令牌桶限流）
# ===================================================================


def _pin_quota_and_rebuild(context: dict[str, Any], **env: str) -> None:
    """钉住某层配额（monkeypatch.setenv）并重建应用；其余各层取测试宽松缺省."""
    for key, value in env.items():
        context["_monkeypatch"].setenv(key, value)
    _rebuild_app(context)


@given("用户层限流配额设为突发五且每分钟一个令牌")
def quota_user_burst_5(context: dict[str, Any]) -> None:
    """用户层容量 5、每分钟补充 1 个令牌."""
    _pin_quota_and_rebuild(context, GATEWAY_RATE_LIMIT_USER_BURST="5", GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE="1")


@given("用户层限流配额设为突发二十且每分钟一个令牌")
def quota_user_burst_20(context: dict[str, Any]) -> None:
    """用户层容量 20、每分钟补充 1 个令牌."""
    _pin_quota_and_rebuild(context, GATEWAY_RATE_LIMIT_USER_BURST="20", GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE="1")


@given("用户层限流配额不低于一百")
def quota_user_at_least_100(context: dict[str, Any]) -> None:
    """用户层配额不低于 100（测试环境宽松缺省即满足——显式重建以确认取值生效）."""
    _pin_quota_and_rebuild(context, GATEWAY_RATE_LIMIT_USER_BURST="1000", GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE="1000")


@given("认证端点限流配额设为突发三且每分钟一个令牌")
def quota_auth_burst_3(context: dict[str, Any]) -> None:
    """认证端点层容量 3、每分钟补充 1 个令牌."""
    _pin_quota_and_rebuild(context, GATEWAY_RATE_LIMIT_AUTH_BURST="3", GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE="1")


@given("客户端地址限流配额设为突发三且每分钟一个令牌")
def quota_ip_burst_3(context: dict[str, Any]) -> None:
    """IP 层容量 3、每分钟补充 1 个令牌."""
    _pin_quota_and_rebuild(context, GATEWAY_RATE_LIMIT_IP_BURST="3", GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE="1")


@given("客户端地址限流配额设为突发二且每分钟一个令牌")
def quota_ip_burst_2(context: dict[str, Any]) -> None:
    """IP 层容量 2、每分钟补充 1 个令牌."""
    _pin_quota_and_rebuild(context, GATEWAY_RATE_LIMIT_IP_BURST="2", GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE="1")


@when("携带该令牌连续八次请求当前用户端点")
def request_me_eight_times(context: dict[str, Any]) -> None:
    """串行 8 次 GET /api/v1/auth/me."""
    _http_many(context, [("GET", _PROTECTED_PATH, {"headers": context["auth"]}) for _ in range(8)])


@when("每次更换客户端地址与客户端可控头携带该令牌连续八次请求当前用户端点")
def request_me_rotating_eight_times(context: dict[str, Any]) -> None:
    """每次请求换客户端并轮换 X-Tenant-ID / User-Agent / 对端地址（PT-15）."""
    requests = []
    for index in range(8):
        address = _untrusted_address(context)
        _register_ratelimit_key(context, _ratelimit_key("ip", address))
        headers = {
            **context["auth"],
            "X-Tenant-ID": f"tenant-{uuid_module.uuid4().hex[:8]}",
            "User-Agent": f"gw-acceptance/{index}",
        }
        requests.append(("GET", _PROTECTED_PATH, {"headers": headers, "_client": (address, 0)}))
    _http_many(context, requests)


@when("携带该令牌并发一百次请求当前用户端点")
def request_me_concurrent_100(context: dict[str, Any]) -> None:
    """asyncio.gather 100 路并发 GET /api/v1/auth/me."""
    _http_many(
        context,
        [("GET", _PROTECTED_PATH, {"headers": context["auth"]}) for _ in range(100)],
        concurrent=True,
    )


@when("自唯一客户端地址以无效刷新令牌连续四次请求刷新端点")
def request_refresh_invalid_four_times(context: dict[str, Any]) -> None:
    """刷新端点 4 次（唯一对端地址；无效 refresh token——前三次由应用回 401）."""
    address = _untrusted_address(context)
    context["refresh_probe_address"] = address
    _register_ratelimit_key(context, _ratelimit_key("auth", address))
    _register_ratelimit_key(context, _ratelimit_key("ip", address))
    _http_many(
        context,
        [
            ("POST", _REFRESH_PATH, {"json": {"refresh_token": "not-a-valid-refresh-token"}, "_client": (address, 0)})
            for _ in range(4)
        ],
    )


@when("自内网地址未携带令牌连续四次请求当前用户端点")
def request_me_from_intranet_four_times_no_token(context: dict[str, Any]) -> None:
    """内网段地址（直设对端）无令牌连发 4 次受保护请求."""
    address = _intranet_address(context)
    context["intranet_probe_address"] = address
    _register_ratelimit_key(context, _ratelimit_key("ip", address))
    _http_many(context, [("GET", _PROTECTED_PATH, {"_client": (address, 0)}) for _ in range(4)])


@when("再以同一地址请求存活探测端点")
def request_health_same_address(context: dict[str, Any]) -> None:
    """同一内网地址 GET /api/v1/system/health."""
    _http(context, "GET", _HEALTH_PATH, client=(context["intranet_probe_address"], 0))


@when("再以同一地址请求指标端点")
def request_metrics_same_address(context: dict[str, Any]) -> None:
    """同一内网地址 GET /api/v1/system/metrics."""
    _http(context, "GET", _METRICS_PATH, client=(context["intranet_probe_address"], 0))


def _split_by_status(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把一组响应分为放行（2xx）与限流（429）两组."""
    return [r for r in records if 200 <= r["status_code"] < 300], [r for r in records if r["status_code"] == 429]


@then("成功响应恰有五个")
def verify_success_count_5(context: dict[str, Any]) -> None:
    """2xx 恰 5 个."""
    allowed, _ = _split_by_status(context["responses"])
    assert len(allowed) == 5, [r["status_code"] for r in context["responses"]]


@then("成功响应恰有二十个")
def verify_success_count_20(context: dict[str, Any]) -> None:
    """2xx 恰 20 个."""
    allowed, _ = _split_by_status(context["responses"])
    assert len(allowed) == 20, [r["status_code"] for r in context["responses"]]


@then("限流响应恰有三个")
def verify_rate_limited_count_3(context: dict[str, Any]) -> None:
    """429 恰 3 个."""
    _, limited = _split_by_status(context["responses"])
    assert len(limited) == 3, [r["status_code"] for r in context["responses"]]


@then("限流响应恰有八十个")
def verify_rate_limited_count_80(context: dict[str, Any]) -> None:
    """429 恰 80 个."""
    _, limited = _split_by_status(context["responses"])
    assert len(limited) == 80, [r["status_code"] for r in context["responses"]]


@then("放行响应的剩余令牌数依次为四三二一零")
def verify_remaining_sequence(context: dict[str, Any]) -> None:
    """放行响应的 X-RateLimit-Remaining 依次 4、3、2、1、0."""
    allowed, _ = _split_by_status(context["responses"])
    remaining = [int(r["headers"]["x-ratelimit-remaining"]) for r in allowed]
    assert remaining == [4, 3, 2, 1, 0], remaining


@then("每个限流响应的重试秒数等于上下文中的重试秒数")
def verify_retry_after_matches_context(context: dict[str, Any]) -> None:
    """429 的 Retry-After 逐响应等于 context.retry_after."""
    _, limited = _split_by_status(context["responses"])
    assert limited, "应有限流响应"
    for record in limited:
        retry_after = int(record["headers"]["retry-after"])
        assert retry_after == int(_error_context(record)["retry_after"]), record


@then("每个限流响应的重试秒数等于上下文中的重试秒数且在一到六十之间")
def verify_retry_after_matches_context_bounded(context: dict[str, Any]) -> None:
    """429 的 Retry-After 逐响应等于 context.retry_after，且 1 ≤ 值 ≤ 60."""
    verify_retry_after_matches_context(context)
    _, limited = _split_by_status(context["responses"])
    for record in limited:
        assert 1 <= int(record["headers"]["retry-after"]) <= 60, record["headers"]


@then("每个限流响应携带限流头")
def verify_rate_limited_responses_have_headers(context: dict[str, Any]) -> None:
    """429 携带 Retry-After 与三个 X-RateLimit-* 头."""
    _, limited = _split_by_status(context["responses"])
    for record in limited:
        for header in ("retry-after", *_RATE_LIMIT_HEADERS):
            assert header in record["headers"], f"限流响应缺头 {header}: {record['headers']}"


@then("前三次响应状态码都为 401")
def verify_first_three_401(context: dict[str, Any]) -> None:
    """前三次响应 401."""
    codes = [r["status_code"] for r in context["responses"][:3]]
    assert codes == [401, 401, 401], codes


@then("前三次响应错误码都为认证失败")
def verify_first_three_error_code_auth(context: dict[str, Any]) -> None:
    """前三次响应 EXCEPTION_205（应用对无效 refresh token 的 401）."""
    codes = [_error_code(r) for r in context["responses"][:3]]
    assert codes == ["EXCEPTION_205"] * 3, codes


@then("第四次响应状态码为 429")
def verify_fourth_429(context: dict[str, Any]) -> None:
    """第四次响应 429（网关认证端点层）."""
    assert context["responses"][3]["status_code"] == 429, context["responses"][3]


@then("第四次响应错误码为超出配额")
def verify_fourth_error_code_rate_limited(context: dict[str, Any]) -> None:
    """第四次响应 EXCEPTION_501 且 tier 为 auth."""
    record = context["responses"][3]
    assert _error_code(record) == "EXCEPTION_501", record
    assert _error_context(record).get("tier") == "auth", record


@then("响应头不含限流头")
def verify_no_rate_limit_headers(context: dict[str, Any]) -> None:
    """豁免端点不带任何 X-RateLimit-* 头."""
    for header in _RATE_LIMIT_HEADERS:
        assert header not in context["response_headers"], header


# ===================================================================
# AC-5 Steps（请求校验与注入检测）
# ===================================================================


@when("携带该令牌请求含结构化查询语言注入特征的查询串")
def request_with_sql_injection_query(context: dict[str, Any]) -> None:
    """查询串 ' OR 1=1--（SQL 恒真式）."""
    _http(context, "GET", _PROTECTED_PATH, params={"q": "' OR 1=1--"}, headers=context["auth"])


@when("携带该令牌请求含脚本标签的查询串")
def request_with_xss_query(context: dict[str, Any]) -> None:
    """查询串 <script>alert(1)</script>."""
    _http(context, "GET", _PROTECTED_PATH, params={"q": "<script>alert(1)</script>"}, headers=context["auth"])


@when("携带该令牌请求含路径穿越的查询串")
def request_with_traversal_query(context: dict[str, Any]) -> None:
    """查询串 ../../etc/passwd."""
    _http(context, "GET", _PROTECTED_PATH, params={"file": "../../etc/passwd"}, headers=context["auth"])


@when("携带该令牌请求含命令替换的查询串")
def request_with_command_query(context: dict[str, Any]) -> None:
    """查询串 $(cat /etc/passwd)（命令替换）."""
    _http(context, "GET", _PROTECTED_PATH, params={"cmd": "$(cat /etc/passwd)"}, headers=context["auth"])


@when("携带该令牌请求含中文与排版符号与唯一标识的查询串")
def request_with_benign_query(context: dict[str, Any]) -> None:
    """良性查询串：中文、# / -- / 反引号 / 下划线 / 百分号、UUID、ISO 时间、含撇号自然语言."""
    _http(
        context,
        "GET",
        _PROTECTED_PATH,
        params={
            "q": "# 2026年战略规划 `npm run build` SWOT--优势_100%",
            "id": str(uuid_module.uuid4()),
            "t": "2026-12-05T00:00:00Z",
            "note": "it's a plan",
            "b64": "QWxhZGRpbjpvcGVuIHNlc2FtZQ",
        },
        headers=context["auth"],
    )


@when("携带该令牌请求含中文与唯一标识的路径")
def request_with_benign_path(context: dict[str, Any]) -> None:
    """良性路径：中文段 + UUID（到达应用后由应用回 4xx——不是网关的 403）."""
    path = f"/api/v1/documents/战略-{uuid_module.uuid4().hex[:8]}/versions"
    _http(context, "GET", path, headers=context["auth"])


@when("携带该令牌请求含编码点段的路径")
def request_encoded_dot_segment_path(context: dict[str, Any]) -> None:
    """编码点段穿越（%2e%2e）——路径规范性 400."""
    _http(context, "GET", "/api/v1/documents/%2e%2e/%2e%2e/etc/passwd/versions", headers=context["auth"])


@when("携带该令牌请求含编码空字节的路径")
def request_encoded_null_byte_path(context: dict[str, Any]) -> None:
    """编码空字节（%00）——路径规范性 400."""
    _http(context, "GET", "/api/v1/documents/%00/versions", headers=context["auth"])


@when("携带该令牌请求超长路径")
def request_overlong_path(context: dict[str, Any]) -> None:
    """路径长度超过上限（3000 字节 < 请求行上限 8 KiB）——路径规范性 400."""
    _http(context, "GET", f"/api/v1/documents/{'a' * 3000}/versions", headers=context["auth"])


@when("携带该令牌请求体量超限的请求行")
def request_oversized_request_line(context: dict[str, Any]) -> None:
    """请求行 > 8 KiB（9001 字节查询串）——适配器层 400."""
    _http(context, "GET", _PROTECTED_PATH, params={"pad": "a" * 9001}, headers=context["auth"])


@when("携带该令牌请求数量超限的请求头")
def request_too_many_headers(context: dict[str, Any]) -> None:
    """自定义头 96 个 + httpx 自带 5 个 = 101 > 100——适配器层 400."""
    headers = {**context["auth"], **{f"X-Gw-Pad-{i}": "p" for i in range(96)}}
    _http(context, "GET", _PROTECTED_PATH, headers=headers)


@when("携带该令牌向标准路由发送三兆字节的请求体")
def request_oversized_body(context: dict[str, Any]) -> None:
    """标准路由 3 MiB 请求体（> 2 MiB 上限）——413."""
    _http(
        context,
        "POST",
        _STANDARD_BODY_PROBE_PATH,
        content=b"x" * (3 * 1024 * 1024),
        headers={**context["auth"], "Content-Type": "application/octet-stream"},
    )


async def _chunked_body() -> AsyncIterator[bytes]:
    """分块请求体生成器（两块各 1 KiB）."""
    yield b"x" * 1024
    yield b"y" * 1024


@when("携带该令牌以分块方式向标准路由发送请求体")
def request_chunked_body(context: dict[str, Any]) -> None:
    """Transfer-Encoding: chunked（无 Content-Length）——411."""
    _http(
        context,
        "POST",
        _STANDARD_BODY_PROBE_PATH,
        content=_chunked_body(),
        headers={**context["auth"], "Content-Type": "application/octet-stream"},
    )


@when("携带该令牌以分块方式并同时声明长度向标准路由发送请求体")
def request_chunked_body_with_length(context: dict[str, Any]) -> None:
    """同时带 Transfer-Encoding 与 Content-Length——411（Transfer-Encoding 生效时声明长度不可信）."""
    _http(
        context,
        "POST",
        _STANDARD_BODY_PROBE_PATH,
        content=b"x" * 1024,
        headers={
            **context["auth"],
            "Content-Type": "application/octet-stream",
            "Transfer-Encoding": "chunked",
            "Content-Length": "1024",
        },
    )


# ===================================================================
# AC-6 Steps（客户端身份可信与安全响应头）
# ===================================================================


@when("经回环可信代理携带第一地址的转发头连续三次请求当前用户端点")
def request_via_proxy_forwarded_a_three_times(context: dict[str, Any]) -> None:
    """回环对端（可信代理）+ X-Forwarded-For: A 连发 3 次."""
    address = _untrusted_address(context)
    context["forwarded_a"] = address
    _register_ratelimit_key(context, _ratelimit_key("ip", address))
    headers = {**context["auth"], "X-Forwarded-For": address}
    _http_many(context, [("GET", _PROTECTED_PATH, {"headers": headers}) for _ in range(3)])


@when("经回环可信代理携带第二地址的转发头连续两次请求当前用户端点")
def request_via_proxy_forwarded_b_two_times(context: dict[str, Any]) -> None:
    """回环对端 + X-Forwarded-For: B 连发 2 次（与 A 分属两桶）."""
    address = _untrusted_address(context)
    while address == context.get("forwarded_a"):
        address = _untrusted_address(context)
    _register_ratelimit_key(context, _ratelimit_key("ip", address))
    headers = {**context["auth"], "X-Forwarded-For": address}
    _http_many(context, [("GET", _PROTECTED_PATH, {"headers": headers}) for _ in range(2)])


@when("自不可信地址携带伪造转发头连续三次请求当前用户端点")
def request_from_untrusted_with_forged_forwarded_three_times(context: dict[str, Any]) -> None:
    """不可信对端直设来源地址 + 伪造 X-Forwarded-For——落在对端地址的桶."""
    peer = _untrusted_address(context)
    forged = _untrusted_address(context)
    context["untrusted_peer"] = peer
    _register_ratelimit_key(context, _ratelimit_key("ip", peer))
    _register_ratelimit_key(context, _ratelimit_key("ip", forged))
    headers = {**context["auth"], "X-Forwarded-For": forged}
    _http_many(context, [("GET", _PROTECTED_PATH, {"headers": headers, "_client": (peer, 0)}) for _ in range(3)])


@then("前两次响应状态码都为 200")
def verify_first_two_200(context: dict[str, Any]) -> None:
    """前两次响应 200."""
    codes = [r["status_code"] for r in context["responses"][:2]]
    assert codes == [200, 200], codes


@then("两次响应状态码都为 200")
def verify_both_200(context: dict[str, Any]) -> None:
    """两次响应均 200."""
    codes = [r["status_code"] for r in context["responses"]]
    assert codes == [200, 200], codes


@then("第三次响应状态码为 429")
def verify_third_429(context: dict[str, Any]) -> None:
    """第三次响应 429."""
    assert context["responses"][2]["status_code"] == 429, context["responses"][2]


@then("响应携带全部安全头")
def verify_security_headers(context: dict[str, Any]) -> None:
    """三个固定安全头 + CSP 逐项相等；/api/v1/** 另带 Cache-Control: no-store."""
    headers = context["response_headers"]
    for name, value in _SECURITY_HEADERS.items():
        assert headers.get(name) == value, f"{name}: {headers.get(name)!r}"
    if context.get("last_path", "").startswith("/api/v1/"):
        assert headers.get("cache-control") == "no-store", headers.get("cache-control")


@when("自内网地址请求指标端点")
def request_metrics_from_intranet(context: dict[str, Any]) -> None:
    """内网段地址 GET /api/v1/system/metrics."""
    _http(context, "GET", _METRICS_PATH, client=(_intranet_address(context), 0))


@when("自基准测试保留段地址请求指标端点")
def request_metrics_from_benchmark_range(context: dict[str, Any]) -> None:
    """基准测试保留段地址 GET /api/v1/system/metrics."""
    _http(context, "GET", _METRICS_PATH, client=(_untrusted_address(context), 0))


@when("文档开关开启时请求开放接口文档端点")
def request_openapi_docs_enabled(context: dict[str, Any]) -> None:
    """缺省开关开启：GET /openapi.json 透传可达."""
    context["_monkeypatch"].setenv("GATEWAY_DOCS_ENABLED", "true")
    _rebuild_app(context)
    _http(context, "GET", "/openapi.json")


def _ensure_docs_disabled(context: dict[str, Any]) -> None:
    """关闭文档开关并重建应用（同场景内幂等）."""
    if context.get("_docs_disabled"):
        return
    context["_monkeypatch"].setenv("GATEWAY_DOCS_ENABLED", "false")
    _rebuild_app(context)
    context["_docs_disabled"] = True


@when("文档开关关闭时未携带令牌请求开放接口文档端点")
def docs_disabled_request_openapi(context: dict[str, Any]) -> None:
    """关闭后 GET /openapi.json 未认证即 404（网关在认证之前拒绝）."""
    _ensure_docs_disabled(context)
    _http(context, "GET", "/openapi.json")


@when("文档开关关闭时未携带令牌请求交互式文档端点")
def docs_disabled_request_docs(context: dict[str, Any]) -> None:
    """关闭后 GET /docs 未认证即 404."""
    _ensure_docs_disabled(context)
    _http(context, "GET", "/docs")


@when("文档开关关闭时未携带令牌请求重排文档端点")
def docs_disabled_request_redoc(context: dict[str, Any]) -> None:
    """关闭后 GET /redoc 未认证即 404."""
    _ensure_docs_disabled(context)
    _http(context, "GET", "/redoc")


@when("文档开关关闭时未携带令牌请求文档回调端点")
def docs_disabled_request_oauth2_redirect_no_token(context: dict[str, Any]) -> None:
    """关闭后 GET /docs/oauth2-redirect 走缺省规则：未认证 401."""
    _ensure_docs_disabled(context)
    _http(context, "GET", _OAUTH2_REDIRECT_PATH)


@when("文档开关关闭时携带令牌请求文档回调端点")
def docs_disabled_request_oauth2_redirect_with_token(context: dict[str, Any]) -> None:
    """关闭后 GET /docs/oauth2-redirect 带有效令牌：应用未注册该路由 → 404."""
    _ensure_docs_disabled(context)
    _login(context)
    _http(context, "GET", _OAUTH2_REDIRECT_PATH, headers=context["auth"])


# ===================================================================
# AC-7 Steps（故障语义）
# ===================================================================


@given("限流存储指向未监听端口")
def rate_limit_store_unreachable(context: dict[str, Any]) -> None:
    """Redis 指向本机未监听端口后重建应用（真实客户端，不使用替身）."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()
    context["_monkeypatch"].setenv("REDIS_HOST", "127.0.0.1")
    context["_monkeypatch"].setenv("REDIS_PORT", str(closed_port))
    _rebuild_app(context)


@then("响应上下文组件为限流存储")
def verify_context_component_rate_limiter_store(context: dict[str, Any]) -> None:
    """error.context.component == rate_limiter_store."""
    assert _error_context(context["last_response"]).get("component") == "rate_limiter_store", context["response"]


# ===================================================================
# AC-8 Steps（性能与并发）
# ===================================================================


@then("全部响应状态码都为 200")
def verify_all_200(context: dict[str, Any]) -> None:
    """一组响应全部 200."""
    codes = [r["status_code"] for r in context["responses"]]
    assert codes and all(code == 200 for code in codes), codes


# ===================================================================
# AC-10 Steps（令牌与密钥加固）
# ===================================================================


@then("访问令牌声明签发者为配置值")
def verify_token_issuer_claim(context: dict[str, Any]) -> None:
    """claims['iss'] == 'sisys'（get_unverified_claims——带 aud 的令牌不能经不带 audience 的 decode 读取）."""
    from jose import jwt

    claims = jwt.get_unverified_claims(context["access_token"])
    assert claims.get("iss") == "sisys", claims


@then("访问令牌声明受众为配置值")
def verify_token_audience_claim(context: dict[str, Any]) -> None:
    """claims['aud'] == 'sisys-api'."""
    from jose import jwt

    claims = jwt.get_unverified_claims(context["access_token"])
    assert claims.get("aud") == "sisys-api", claims


@then("访问令牌头类型为访问令牌类型")
def verify_token_header_typ(context: dict[str, Any]) -> None:
    """header['typ'] == 'at+jwt'."""
    from jose import jwt

    header = jwt.get_unverified_header(context["access_token"])
    assert header.get("typ") == "at+jwt", header


@when("携带以另一受众签发的令牌请求当前用户端点")
def request_me_with_other_audience_token(context: dict[str, Any]) -> None:
    """以真实 JWTService 按另一受众配置签发令牌（构造写在步骤内——另一受众签发）."""
    from src.infrastructure.config.auth import AuthConfig
    from src.infrastructure.security.jwt_service import JWTService

    config = AuthConfig(jwt_secret_key=os.environ["JWT_SECRET_KEY"], jwt_audience="other-api")
    token = JWTService(config).create_access_token(user_id=uuid_module.uuid4(), username="other-aud", roles=["user"])
    _http(context, "GET", _PROTECTED_PATH, headers=_bearer(token))


@when("清空签名密钥环境变量后重新装配应用")
def clear_secret_and_rebuild_app(context: dict[str, Any]) -> None:
    """monkeypatch.delenv 清空 JWT_SECRET_KEY 并清 resolver 缓存后 create_app()."""
    context["_monkeypatch"].delenv("JWT_SECRET_KEY", raising=False)
    _clear_resolver_caches()
    from src.entrypoints.api_app import create_app

    try:
        create_app()
    except Exception as error:
        # 捕获后交由断言步骤判定类型与消息
        context["startup_error"] = error
    else:
        context["startup_error"] = None


@then("应用装配抛出配置错误且消息包含全部校验错误项")
def verify_configuration_error_raised(context: dict[str, Any]) -> None:
    """ConfigurationError（EXCEPTION_101），消息含 validate() 对当前环境返回的全部错误项."""
    from src.domain.exceptions import ConfigurationError

    error = context.get("startup_error")
    assert isinstance(error, ConfigurationError), repr(error)
    assert error.code == "EXCEPTION_101"
    from src.infrastructure.config.auth import AuthConfig

    for item in AuthConfig.from_env().validate():
        assert item in str(error), f"配置错误消息缺校验项 {item!r}: {error}"


@when("还原签名密钥环境变量后再次装配应用")
def restore_secret_and_rebuild_app(context: dict[str, Any]) -> None:
    """monkeypatch.undo 还原环境变量 → 清缓存 → create_app()."""
    context["_monkeypatch"].undo()
    _rebuild_app(context)


@then("应用装配成功")
def verify_app_assembled(context: dict[str, Any]) -> None:
    """应用实例在位且健康路由可达."""
    assert context["_app"] is not None
    _http(context, "GET", _HEALTH_PATH)
    assert context["status_code"] == 200


# ===================================================================
# 通用状态码 / 错误码 / 阶段断言
# ===================================================================


@then("响应状态码为 200")
def verify_status_200(context: dict[str, Any]) -> None:
    """通用 200 断言."""
    assert context["status_code"] == 200, f"期望 200 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 204")
def verify_status_204(context: dict[str, Any]) -> None:
    """通用 204 断言."""
    assert context["status_code"] == 204, f"期望 204 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 400")
def verify_status_400(context: dict[str, Any]) -> None:
    """通用 400 断言."""
    assert context["status_code"] == 400, f"期望 400 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 401")
def verify_status_401(context: dict[str, Any]) -> None:
    """通用 401 断言."""
    assert context["status_code"] == 401, f"期望 401 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 403")
def verify_status_403(context: dict[str, Any]) -> None:
    """通用 403 断言."""
    assert context["status_code"] == 403, f"期望 403 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 404")
def verify_status_404(context: dict[str, Any]) -> None:
    """通用 404 断言."""
    assert context["status_code"] == 404, f"期望 404 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 411")
def verify_status_411(context: dict[str, Any]) -> None:
    """通用 411 断言."""
    assert context["status_code"] == 411, f"期望 411 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 413")
def verify_status_413(context: dict[str, Any]) -> None:
    """通用 413 断言."""
    assert context["status_code"] == 413, f"期望 413 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 429")
def verify_status_429(context: dict[str, Any]) -> None:
    """通用 429 断言."""
    assert context["status_code"] == 429, f"期望 429 实得 {context['status_code']}: {context['response']}"


@then("响应状态码为 503")
def verify_status_503(context: dict[str, Any]) -> None:
    """通用 503 断言."""
    assert context["status_code"] == 503, f"期望 503 实得 {context['status_code']}: {context['response']}"


@then("响应状态码不为 403")
def verify_status_not_403(context: dict[str, Any]) -> None:
    """未被注入检测误拦（不为 403）."""
    assert context["status_code"] != 403, context["response"]


@then("响应错误码为认证失败")
def verify_error_code_auth(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_205."""
    assert _error_code(context["last_response"]) == "EXCEPTION_205", context["response"]


@then("响应错误码为权限不足")
def verify_error_code_permission(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_204."""
    assert _error_code(context["last_response"]) == "EXCEPTION_204", context["response"]


@then("响应错误码为注入特征命中")
def verify_error_code_injection(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_503."""
    assert _error_code(context["last_response"]) == "EXCEPTION_503", context["response"]


@then("响应错误码为请求不规范")
def verify_error_code_malformed(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_502."""
    assert _error_code(context["last_response"]) == "EXCEPTION_502", context["response"]


@then("响应错误码为请求体过大")
def verify_error_code_payload_too_large(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_504."""
    assert _error_code(context["last_response"]) == "EXCEPTION_504", context["response"]


@then("响应错误码为需要长度")
def verify_error_code_length_required(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_505."""
    assert _error_code(context["last_response"]) == "EXCEPTION_505", context["response"]


@then("响应错误码为服务不可用")
def verify_error_code_service_unavailable(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_303."""
    assert _error_code(context["last_response"]) == "EXCEPTION_303", context["response"]


@then("响应的拒绝阶段是角色路由")
def verify_stage_role_routing(context: dict[str, Any]) -> None:
    """context.stage == role_routing."""
    assert _error_context(context["last_response"]).get("stage") == "role_routing", context["response"]


@then("响应的拒绝阶段是注入检测")
def verify_stage_injection(context: dict[str, Any]) -> None:
    """context.stage == injection_detection."""
    assert _error_context(context["last_response"]).get("stage") == "injection_detection", context["response"]


@then("响应的拒绝阶段是路径校验")
def verify_stage_path_validation(context: dict[str, Any]) -> None:
    """context.stage == path_validation."""
    assert _error_context(context["last_response"]).get("stage") == "path_validation", context["response"]


@then("响应的拒绝阶段是请求体量")
def verify_stage_request_size(context: dict[str, Any]) -> None:
    """context.stage == request_size."""
    assert _error_context(context["last_response"]).get("stage") == "request_size", context["response"]


@then("响应的拒绝阶段是请求体上限")
def verify_stage_body_size_limit(context: dict[str, Any]) -> None:
    """context.stage == body_size_limit."""
    assert _error_context(context["last_response"]).get("stage") == "body_size_limit", context["response"]


@then("响应的拒绝阶段是指标来源网络")
def verify_stage_metrics_source_network(context: dict[str, Any]) -> None:
    """context.stage == metrics_source_network."""
    assert _error_context(context["last_response"]).get("stage") == "metrics_source_network", context["response"]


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
    """请求不自带 X-Request-ID——响应头等于错误体的 request_id."""
    assert context["response_headers"]["x-request-id"] == context["response"]["request_id"]


# ===================================================================
# 收尾验收 Steps（Task 12——完成清单逐项确认；清单与 Story「文件清单」逐项对应）
# ===================================================================

_REPO_ROOT = Path(__file__).resolve().parents[2]

# 文件清单「待创建」的源码模块（相对路径）
_CREATED_SOURCE_MODULES: tuple[str, ...] = (
    "src/domain/ports/rate_limiter.py",
    "src/domain/ports/injection_detector.py",
    "src/domain/value_objects/gateway_request.py",
    "src/domain/value_objects/gateway_decision.py",
    "src/domain/value_objects/rate_limit_policy.py",
    "src/domain/services/gateway_route_policy.py",
    "src/domain/exceptions/gateway_exceptions.py",
    "src/infrastructure/config/gateway.py",
    "src/infrastructure/security/api_security_service_impl.py",
    "src/infrastructure/security/token_bucket_rate_limiter.py",
    "src/infrastructure/security/injection_detector_impl.py",
    "src/interfaces/api/auth_context.py",
    "src/interfaces/api/middleware/api_gateway.py",
)

# 文件清单中本 Story 新增的测试模块（收集数逐文件断言）
_NEW_TEST_PY_FILES: tuple[str, ...] = (
    "tests/acceptance/test_acceptance_api_gateway.py",
    "tests/contracts/test_api_contract_api_gateway.py",
    "tests/contracts/test_port_contract_api_gateway.py",
    "tests/integration/test_integration_api_gateway.py",
    "tests/unit/architecture/test_arch_api_gateway.py",
    "tests/unit/domain/exceptions/test_gateway_exceptions.py",
    "tests/unit/domain/services/test_gateway_route_policy.py",
    "tests/unit/domain/value_objects/test_api_security_result.py",
    "tests/unit/domain/value_objects/test_gateway_decision.py",
    "tests/unit/domain/value_objects/test_gateway_request.py",
    "tests/unit/domain/value_objects/test_token_bucket_policy.py",
    "tests/unit/infrastructure/config/test_app_image_dockerfile.py",
    "tests/unit/infrastructure/config/test_app_image_entrypoint.py",
    "tests/unit/infrastructure/config/test_delivery_linux_installer.py",
    "tests/unit/infrastructure/config/test_gateway_config.py",
    "tests/unit/infrastructure/security/test_api_security_service.py",
    "tests/unit/infrastructure/security/test_injection_detector.py",
    "tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py",
    "tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py",
    "tests/unit/interfaces/api/test_auth_context.py",
    "tests/integration/test_integration_linux_installer_images.py",
)

# 文件清单中本 Story 扩展的既有测试文件（存在性断言）
_EXTENDED_TEST_FILES: tuple[str, ...] = (
    "tests/environments.py",
    "tests/isolation.py",
    "tests/acceptance/test_acceptance_document_parse_extended.py",
    "tests/contracts/test_port_contract_equilibrium.py",
    "tests/unit/domain/exceptions/test_base_exceptions.py",
    "tests/unit/domain/exceptions/test_code_ranges.py",
    "tests/unit/infrastructure/config/test_auth_config.py",
    "tests/unit/infrastructure/config/test_k8s_config.py",
    "tests/unit/infrastructure/security/test_jwt_service.py",
    "tests/unit/interfaces/api/test_auth_dependency.py",
    "tests/unit/interfaces/api/test_document_upload_routes.py",
    "tests/unit/interfaces/api/test_exception_handlers.py",
    "tests/integration/test_session_middleware_wiring.py",
)

_STORY_TEST_FILES: tuple[str, ...] = (
    _FEATURE_FILE.relative_to(_REPO_ROOT).as_posix(),
    *_NEW_TEST_PY_FILES,
    *_EXTENDED_TEST_FILES,
)


def _read(relative: str) -> str:
    """读仓库内文件的全文."""
    return (_REPO_ROOT / relative).read_text(encoding="utf-8")


def _tree(relative: str) -> ast.Module:
    """解析仓库内源码文件的 AST."""
    return ast.parse(_read(relative))


def _literals(keywords: list[ast.keyword]) -> dict[str, Any]:
    """取调用中关键字实参的字面量值（非字面量的关键字跳过）."""
    return {kw.arg: kw.value.value for kw in keywords if kw.arg is not None and isinstance(kw.value, ast.Constant)}


def _top_level_functions(tree: ast.Module) -> set[str]:
    """模块顶层函数名集合."""
    return {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _imports(relative: str) -> set[str]:
    """文件内 import 的模块名与导入名集合."""
    tree = _tree(relative)
    modules = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
    return modules


def _source_identity_checks() -> list[tuple[str, str, bool]]:
    """逐项核对「待修改」源码文件的可断言标识——返回 (文件, 标识, 是否成立) 清单."""
    composition_root = _tree("src/composition_root.py")
    registered: dict[str, Any] = {}
    for call in ast.walk(composition_root):
        if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "register_port":
            literals = _literals(call.keywords)
            if "name" in literals:
                registered[literals["name"]] = literals.get("version")
    api_app_middlewares = {
        call.args[0].id
        for call in ast.walk(_tree("src/entrypoints/api_app.py"))
        if isinstance(call, ast.Call)
        and getattr(call.func, "attr", None) == "add_middleware"
        and call.args
        and isinstance(call.args[0], ast.Name)
    }
    decode = next(
        node
        for node in ast.walk(_tree("src/infrastructure/security/jwt_service.py"))
        if isinstance(node, ast.FunctionDef) and node.name == "_decode"
    )
    decode_keywords = {
        kw.arg
        for call in ast.walk(decode)
        if isinstance(call, ast.Call) and getattr(call.func, "attr", None) == "decode"
        for kw in call.keywords
    }
    metadata_limits: list[Any] = []
    for node in ast.walk(_tree("src/interfaces/api/document_upload.py")):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.args.defaults:
            continue
        for arg, default in zip(node.args.args[-len(node.args.defaults) :], node.args.defaults, strict=True):
            if arg.arg == "metadata" and isinstance(default, ast.Call):
                metadata_limits.append(_literals(default.keywords).get("max_length"))
    port_path = "src/domain/ports/api_security_service.py"
    port_class = next(
        node for node in _tree(port_path).body if isinstance(node, ast.ClassDef) and node.name == "APISecurityServicePort"
    )
    port_methods = {node.name for node in port_class.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    legacy_methods = ("check_rate_limit", "validate_api_auth", "detect_injection_attack", "add_security_headers")
    # 模块 docstring 的版本沿革会提到 v1 方法名——只以函数定义判定旧方法退场
    defined_methods = {
        node.name for node in ast.walk(_tree(port_path)) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    import src.domain.exceptions as exceptions_module
    import src.domain.value_objects as value_objects_module

    gateway_exceptions = (
        "GatewayError",
        "GatewayRateLimitedError",
        "GatewayMalformedRequestError",
        "GatewayInjectionDetectedError",
        "GatewayPayloadTooLargeError",
        "GatewayLengthRequiredError",
    )
    new_value_objects = ("GatewayDecision", "GatewayRequest", "TokenBucketPolicy")
    result_path = "src/domain/value_objects/api_security_result.py"
    init_path = "src/domain/value_objects/__init__.py"
    return [
        (
            "src/composition_root.py",
            "api_gateway_wiring 顶层定义",
            "api_gateway_wiring" in _top_level_functions(composition_root),
        ),
        (
            "src/composition_root.py",
            "三个网关端口的注册块（api_security_service 为 v2.0.0）",
            registered.get("rate_limiter") is not None
            and registered.get("injection_detector") is not None
            and registered.get("api_security_service") == "v2.0.0",
        ),
        ("src/entrypoints/api_app.py", "挂载 ApiGatewayMiddleware", "ApiGatewayMiddleware" in api_app_middlewares),
        (
            "src/interfaces/api/auth.py",
            "import auth_context",
            any(name.startswith("src.interfaces.api.auth_context") for name in _imports("src/interfaces/api/auth.py")),
        ),
        ("src/interfaces/api/document_upload.py", "两处 metadata 的 max_length=65536", metadata_limits == [65536, 65536]),
        (
            "src/infrastructure/security/jwt_service.py",
            "_decode 的 jwt.decode 含 issuer 与 audience",
            {"issuer", "audience"} <= decode_keywords,
        ),
        (
            "src/infrastructure/config/auth.py",
            "load_auth_config 顶层定义",
            "load_auth_config" in _top_level_functions(_tree("src/infrastructure/config/auth.py")),
        ),
        (
            "src/interfaces/api/exception_handlers.py",
            "build_domain_error_response 顶层定义",
            "build_domain_error_response" in _top_level_functions(_tree("src/interfaces/api/exception_handlers.py")),
        ),
        (
            "src/domain/exceptions/_code_ranges.py",
            "gateway 子域登记",
            any(
                isinstance(node, ast.Constant) and node.value == "gateway"
                for node in ast.walk(_tree("src/domain/exceptions/_code_ranges.py"))
            ),
        ),
        (
            port_path,
            "端口仅含 evaluate 入口（旧四方法退场）",
            port_methods == {"evaluate"} and not defined_methods & set(legacy_methods),
        ),
        (result_path, "不再含 AuthValidationResult", "AuthValidationResult" not in _read(result_path)),
        (
            init_path,
            "不再含 AuthValidationResult 并导出三个新值对象",
            "AuthValidationResult" not in _read(init_path)
            and all(_exports_class(value_objects_module, name) for name in new_value_objects),
        ),
        (
            "src/domain/exceptions/__init__.py",
            "导出六类网关异常",
            all(_exports_class(exceptions_module, name) for name in gateway_exceptions),
        ),
    ]


def _exports_class(module: Any, name: str) -> bool:
    """模块以该名字导出一个类."""
    return isinstance(getattr(module, name, None), type)


def _collected_counts(files: tuple[str, ...]) -> dict[str, int]:
    """子进程 ``pytest --collect-only -q`` 对给定测试文件的收集数（按文件计数）.

    子进程以 ``-o addopts=--strict-markers`` 覆盖 ini 的默认选项——不带覆盖率与 xdist（子进程写 ``.coverage``
    会污染父进程的覆盖数据）。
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
        cwd=_REPO_ROOT,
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
    context["created_source_missing"] = [module for module in _CREATED_SOURCE_MODULES if not (_REPO_ROOT / module).is_file()]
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


@then("待修改的源码文件全部含本故事的可断言标识")
def verify_modified_source_files(context: dict[str, Any]) -> None:
    """每项标识均成立；失败时报出 (文件, 标识) 清单."""
    failures = [(relative, identity) for relative, identity, holds in context["source_identity_checks"] if not holds]
    assert not failures, f"待修改的源码文件缺本故事的可断言标识: {failures}"


@when("逐项核对文件清单中的测试文件")
def check_story_test_files(context: dict[str, Any]) -> None:
    """测试文件存在性 + 新增测试模块的收集数（子进程 pytest --collect-only）."""
    context["missing_test_files"] = [relative for relative in _STORY_TEST_FILES if not (_REPO_ROOT / relative).is_file()]
    context["collected_counts"] = _collected_counts(_NEW_TEST_PY_FILES)


@then("测试文件全部存在")
def verify_story_test_files_exist(context: dict[str, Any]) -> None:
    """缺失清单为空."""
    assert not context["missing_test_files"], f"文件清单中的测试文件缺失: {context['missing_test_files']}"


@then("每个新增测试文件的收集数都大于 0")
def verify_each_new_test_file_collects(context: dict[str, Any]) -> None:
    """新增测试模块逐文件收集数 > 0（文件在而零收集即清单失守）."""
    empty = [relative for relative, count in context["collected_counts"].items() if count == 0]
    assert not empty, f"新增测试文件收集数为 0: {empty}"


# ===================================================================
# Scenario Bindings
# 29 场景——@scenario 显式逐场景绑定（与验收模板一致），禁用 scenarios()。
# 需要 Redis 的场景挂 redis marker（「限流存储不可达」「认证配置不完整」两个除外）。
# ===================================================================


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "未携带令牌请求受保护端点被网关拒绝")
def test_reject_without_token(context: dict[str, Any]) -> None:
    """AC-1：401 + EXCEPTION_205 + 三头；X-Request-ID 等于错误体 request_id."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "未知路径未认证被拒而已认证交由应用处理")
def test_unknown_path_unauthenticated_then_authenticated(context: dict[str, Any]) -> None:
    """AC-1：无令牌 401；有令牌 404（应用的 404 语义保留）."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "登录刷新登出与存活探测经网关透传")
def test_pass_through_surface(context: dict[str, Any]) -> None:
    """AC-1：透传面逐个可达."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "登录换取令牌经网关访问受保护端点")
def test_login_token_access(context: dict[str, Any]) -> None:
    """AC-2：GET /auth/me 200 且返回当前用户."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "伪造与过期令牌被网关拒绝")
def test_forged_and_expired_tokens_rejected(context: dict[str, Any]) -> None:
    """AC-2：另一密钥签发 / 过期令牌各一次 → 401."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "登出后令牌经网关同样失效")
def test_logout_revokes_token_at_gateway(context: dict[str, Any]) -> None:
    """AC-2：登出 → 同一令牌 401."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "透传端点携带无效令牌仍交由应用处理")
def test_pass_through_ignores_bearer(context: dict[str, Any]) -> None:
    """AC-2：登录端点带伪造 Bearer → 仍 200."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "普通用户访问管理面被网关拒绝")
def test_normal_user_admin_surface_forbidden(context: dict[str, Any]) -> None:
    """AC-3：5 审计 + 5 角色写 → 403 + EXCEPTION_204 + stage=role_routing，无副作用."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "管理员用户访问管理面被放行")
def test_admin_user_admin_surface_allowed(context: dict[str, Any]) -> None:
    """AC-3：审计读与角色读 2xx."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "超出配额的请求被限流并返回重试信息")
def test_rate_limited_with_retry_information(context: dict[str, Any]) -> None:
    """AC-4：容量 5 → 5×2xx、3×429；Remaining 4..0."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "并发百次请求恰放行配额数")
def test_concurrent_hundred_exact_quota(context: dict[str, Any]) -> None:
    """AC-4：容量 20 → 100 并发恰 20×2xx、80×429."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "更换客户端可控头不能绕过限流")
def test_rotating_headers_cannot_bypass(context: dict[str, Any]) -> None:
    """AC-4：轮换客户端与可控头 → 仍 5×2xx、3×429（PT-15）."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "登录端点按更严配额限流")
def test_auth_endpoints_stricter_quota(context: dict[str, Any]) -> None:
    """AC-4：认证端点层容量 3 → 3×401 + 1×429."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "存活探测不受限流影响")
def test_health_unaffected_by_rate_limit(context: dict[str, Any]) -> None:
    """AC-4：IP 层打满后健康与指标仍 200 且无限流头."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "注入特征请求被网关拦截")
def test_injection_signatures_blocked(context: dict[str, Any]) -> None:
    """AC-5：SQL/XSS/穿越/命令替换 → 403 + EXCEPTION_503."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "合法业务请求不被注入检测误拦")
def test_benign_requests_not_blocked(context: dict[str, Any]) -> None:
    """AC-5：中文/Markdown/UUID 正常到达应用."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "不规范路径被网关拒绝")
def test_malformed_paths_rejected(context: dict[str, Any]) -> None:
    """AC-5：编码点段/空字节/超长路径 → 400 path_validation；请求行与请求头体量 → 400 request_size."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "超过上限的请求体被网关拒绝")
def test_oversized_body_rejected(context: dict[str, Any]) -> None:
    """AC-5：3 MiB → 413 + EXCEPTION_504."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "以分块方式发送的请求体被网关拒绝")
def test_chunked_body_rejected(context: dict[str, Any]) -> None:
    """AC-5：Transfer-Encoding → 411 + EXCEPTION_505."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "可信代理解析决定客户端身份")
def test_trusted_proxy_resolution(context: dict[str, Any]) -> None:
    """AC-6：两转发地址分属两桶；不可信对端忽略转发头."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "响应携带安全头与请求标识")
def test_security_headers_and_request_id(context: dict[str, Any]) -> None:
    """AC-6：放行与各拒绝出口的安全头."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "指标端点仅限内网来源")
def test_metrics_intranet_only(context: dict[str, Any]) -> None:
    """AC-6：内网 200；基准测试保留段 403."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "文档端点随开关启停")
def test_docs_toggle(context: dict[str, Any]) -> None:
    """AC-6：开启时 openapi.json 200；关闭时三条 404、回调页未认证 401 已认证 404."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "百并发已认证请求全部成功")
def test_hundred_concurrent_authenticated(context: dict[str, Any]) -> None:
    """AC-8：100 路并发全部 200."""


@pytest.mark.redis
@scenario("test_acceptance_api_gateway.feature", "访问令牌携带签发者与受众且被校验")
def test_token_iss_aud_typ(context: dict[str, Any]) -> None:
    """AC-10：iss/aud/typ 逐一断言；另一受众签发 → 401."""


@scenario("test_acceptance_api_gateway.feature", "限流存储不可达时除存活探测与指标端点外一律拒绝")
def test_rate_limit_store_unreachable(context: dict[str, Any]) -> None:
    """AC-7：受保护 503 + EXCEPTION_303；健康与指标 200."""


@scenario("test_acceptance_api_gateway.feature", "认证配置不完整时应用拒绝启动")
def test_auth_config_fail_fast(context: dict[str, Any]) -> None:
    """AC-10：清空密钥 → ConfigurationError；还原后正常."""


@scenario("test_acceptance_api_gateway.feature", "源码完成清单逐项确认")
def test_source_completion_checklist(context: dict[str, Any]) -> None:
    """收尾（Task 12.2）：待创建源码模块可导入、待修改源码文件含本故事标识."""


@scenario("test_acceptance_api_gateway.feature", "测试完成清单逐项确认")
def test_test_completion_checklist(context: dict[str, Any]) -> None:
    """收尾（Task 12.3）：测试文件全部存在，新增测试模块收集数均大于 0."""


# ===================================================================
# 对账用例：feature 场景数 == @scenario 绑定数（名称逐字相等）
# ===================================================================


def test_feature_scenarios_all_bound() -> None:
    """feature 文件的全部场景各有且仅有一个逐字绑定的 @scenario（防 scenarios() 双执行与漏绑定）."""
    feature_text = _FEATURE_FILE.read_text(encoding="utf-8")
    declared = re.findall(r"^\s*场景(?:大纲)?\s*:\s*(.+?)\s*$", feature_text, flags=re.MULTILINE)
    source = Path(__file__).read_text(encoding="utf-8")
    bound = re.findall(r'@scenario\(\s*"test_acceptance_api_gateway\.feature"\s*,\s*"([^"]+)"\s*\)', source)
    assert len(declared) == len(set(declared)), "feature 内场景名重复"
    assert len(bound) == len(set(bound)), "@scenario 绑定重复"
    assert set(declared) == set(bound), (
        f"场景与绑定不一致：未绑定={sorted(set(declared) - set(bound))} 多余={sorted(set(bound) - set(declared))}"
    )
    assert len(declared) >= 27
