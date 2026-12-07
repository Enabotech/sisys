"""Story 7-3 — API 网关集成测试（真实服务）。

令牌桶原子性：真实 Redis 上验证 Lua 脚本的并发原子性——同一桶 200 路并发 acquire 恰放行「容量」次；
单次往返、不可分割，任何 Python 侧「先读后写」的拆分都会在此超额放行。

全量装配真实链（``create_app()`` + 会话级真实 bootstrap + 真实 PostgreSQL/Redis）：
- 拒绝形态：400/401/403/411/413/429/503 的统一错误体、``X-Error-Code``、安全响应头与 429 头
- 每请求认证恰一次（``verify_token`` 计数恰 1、网关发布的主体即认证服务返回的同一对象；无令牌 401 不触达认证服务）
- 网关拒绝不开会话；分片上传档（匿名层 ``ip_upload:`` / 用户层 ``user_upload:``）对账；标准档不受上传档配额影响
- 限流存储断链 fail-closed（503）后经 TCP 转发器恢复、不重建应用即放行；文档开关（路由消失 + 网关 404）
- 入口链测量门禁（AC-8）：200 次已认证请求的耗时 P95；100 路并发全部 200 且连接无泄漏（Redis 池可取满
  ``max_connections`` 条——在用数回到 0；PG 池检出数回到基线）

真实服务纪律：不用 TestClient（对端恒为非 IP、自带独立事件循环）——``httpx.AsyncClient`` + ``ASGITransport``，
对端地址可控（可信代理解析与按地址分桶的断言依赖它）；对端取 198.18.0.0/15 内的随机地址，桶不跨用例共享。

单 loop 纪律：文件级共享事件循环——PG 引擎与 Redis 连接池绑定恒定同一循环。setup/teardown 双清 resolver
SINGLETON/SCOPED 缓存（紧配额与断链用例重建过的单例不污染同 worker 的后续用例），双清前在共享循环上关闭
``redis_connection_manager`` 连接池并 dispose PG 引擎（被驱逐的池不随驱逐显式关闭，只靠垃圾回收兜底）。
"""

from __future__ import annotations

import asyncio
import math
import os
import socket
import time
from collections.abc import Callable, Iterator
from typing import Any, cast
from uuid import uuid4

import pytest
import redis.asyncio as redis
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import text

from src.domain.ports.resolver import get_resolver
from src.domain.value_objects.rate_limit_policy import TokenBucketPolicy
from src.domain.value_objects.token_payload import TokenPayload
from src.entrypoints.api_app import create_app
from src.infrastructure.config.gateway import GatewayConfig
from src.infrastructure.storage.redis.key_builder import build_key
from src.infrastructure.storage.redis.redis_adapter import RedisAdapter
from src.interfaces.api.middleware import api_gateway as gateway_module
from src.interfaces.api.middleware.session import SessionMiddleware
from tests.environments import get_test_env
from tests.isolation import TestTenant

pytestmark = [pytest.mark.xdist_group("blm-planning-perf"), pytest.mark.redis]


def _limiter(cache: Any) -> Any:
    """以给定缓存端口构造限流器."""
    from src.infrastructure.security.token_bucket_rate_limiter import RedisTokenBucketRateLimiter

    return RedisTokenBucketRateLimiter(cache=cache)


class TestTokenBucketAtomicity:
    """令牌桶原子性：并发 consume 恰放行容量次."""

    async def test_concurrent_acquire_admits_exactly_capacity(self, real_redis: redis.Redis) -> None:
        """同一桶 200 路并发 acquire、容量 50 → 恰 50 次放行、150 次拒绝（清理先于断言）."""
        tenant = TestTenant()
        key = build_key("gateway_ratelimit", f"ip:{tenant.redis_key_prefix}atomic")
        limiter = _limiter(RedisAdapter(real_redis))
        policy = TokenBucketPolicy(refill_tokens_per_second=1 / 60, capacity=50)
        try:
            results = await asyncio.gather(*(limiter.acquire(key, policy) for _ in range(200)))
            allowed = [r for r in results if r.allowed]
            rejected = [r for r in results if not r.allowed]
            assert len(allowed) == 50
            assert len(rejected) == 150
            assert all(r.retry_after_seconds >= 1 for r in rejected)
        finally:
            await real_redis.delete(key)


class TestTokenBucketStorageFailure:
    """存储不可达：原异常上抛（网关服务据此转为 ServiceUnavailableError）."""

    async def test_unreachable_store_reraises_original_exception(self) -> None:
        """指向不可达端点的真实客户端：连接异常原样上抛，不包装、不吞."""
        async with redis.Redis(host="127.0.0.1", port=1, decode_responses=True, socket_connect_timeout=0.5) as client:
            limiter = _limiter(RedisAdapter(client))
            policy = TokenBucketPolicy(refill_tokens_per_second=1 / 60, capacity=5)
            with pytest.raises(RedisConnectionError):
                await limiter.acquire("sisys:gateway_ratelimit:ip:unreachable", policy)


# ===================================================================
# 全量装配真实链：环境与辅助
# ===================================================================

_PASSWORD = "Integration#2026"  # pragma: allowlist secret
_UPLOAD_PART_PATH = "/api/v1/documents/chunked/missing/parts/1"
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect")
_SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
}

_SHARED_LOOP: asyncio.AbstractEventLoop | None = None


def _shared_loop() -> asyncio.AbstractEventLoop:
    """文件级共享事件循环（全用例单 loop——PG 引擎与 Redis 连接池绑定恒定同一循环）."""
    global _SHARED_LOOP
    if _SHARED_LOOP is None or _SHARED_LOOP.is_closed():
        _SHARED_LOOP = asyncio.new_event_loop()
        asyncio.set_event_loop(_SHARED_LOOP)
    return _SHARED_LOOP


def _require_services() -> None:
    """PG+Redis 双探测（不可达 pytest.skip——环境门控动态形态）."""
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


async def _close_singleton_pools() -> None:
    """关闭 redis_connection_manager 单例持有的连接池（被驱逐的池不会随驱逐显式关闭）."""
    manager = get_resolver()._instances.get("redis_connection_manager")
    if manager is None:
        return
    try:
        await manager.close()
    except Exception:
        # 指向不可达端点的管理器关闭失败不得阻断缓存清理
        pass


def _clear_resolver_caches() -> None:
    """双清 resolver SINGLETON/SCOPED 缓存——先在共享循环上关 Redis 池并 dispose PG 引擎."""
    loop = _shared_loop()
    resolver = get_resolver()
    try:
        loop.run_until_complete(_close_singleton_pools())
    finally:
        engine = resolver._instances.get("postgresql_async_engine")
        if engine is not None:
            loop.run_until_complete(engine.dispose())
        resolver.clear_singleton()
        resolver.clear_scoped()


def _fresh_peer() -> str:
    """198.18.0.0/15（基准测试段）内的随机对端地址——按地址分桶的断言不与其它用例共享桶."""
    value = uuid4().int
    return f"198.18.{(value >> 8) & 0xFF}.{value & 0xFF}"


def _client_for(app: FastAPI, peer: str) -> AsyncClient:
    """in-process AsyncClient（对端地址直设——共享循环上请求）."""
    return AsyncClient(transport=ASGITransport(app=app, client=(peer, 40000)), base_url="http://gateway-integration")


def _ratelimit_key(tier: str, identity: str) -> str:
    """限流桶的精确键名（与网关服务拼装口径一致）."""
    return build_key("gateway_ratelimit", f"{tier}:{identity}")


async def _direct_redis(state: dict[str, Any]) -> redis.Redis:
    """直连真实 Redis 的清理客户端（断链用例改写 REDIS_PORT 后单例不可用）."""
    host, port, password = state["redis"]
    return redis.Redis(host=host, port=port, password=password, decode_responses=True)


async def _track_and_purge(state: dict[str, Any], *keys: str) -> None:
    """登记待清理的桶键并先行清空（随机对端地址的碰撞不得让用例以旧令牌起步）."""
    state["ratelimit_keys"].extend(keys)
    client = await _direct_redis(state)
    async with client:
        for key in keys:
            await client.delete(key)


async def _teardown(state: dict[str, Any]) -> None:
    """登记面清理：限流桶键（直连真实 Redis）与用户行（经用例内的 session_factory）."""
    client = await _direct_redis(state)
    async with client:
        for key in state["ratelimit_keys"]:
            await client.delete(key)
    if state["usernames"]:
        async with get_resolver().resolve("session_factory")() as session:
            await session.execute(text("DELETE FROM users WHERE username = ANY(:usernames)"), {"usernames": state["usernames"]})
            await session.commit()


@pytest.fixture
def gateway_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """真实链环境：探活 → 双清 → 登记面；teardown 先清理、再还原环境变量、最后再次双清.

    清缓存必须发生在 ``monkeypatch.undo()`` 之后：按紧配额或断链配置构造的单例不得污染同 worker 的后续用例。
    真实 Redis 坐标在用例改写 ``REDIS_PORT`` 之前读取（``get_test_env()`` 会把端口类环境变量强制同步回测试端口）。
    """
    _require_services()
    env = get_test_env()
    _clear_resolver_caches()
    state: dict[str, Any] = {
        "redis": (env.redis.host, env.redis.port, env.redis.password),
        "usernames": [],
        "ratelimit_keys": [],
    }
    yield state
    failures: list[str] = []
    try:
        _shared_loop().run_until_complete(_teardown(state))
    except Exception as error:
        failures.append(f"登记面清理: {error!r}")
    finally:
        monkeypatch.undo()
        _clear_resolver_caches()
    if failures:
        raise AssertionError(f"teardown 清理失效（测试自包含被破坏）: {failures}")


async def _login(client: AsyncClient, state: dict[str, Any]) -> tuple[str, str, str]:
    """创建测试用户并经网关登录：返回 (username, access_token, 用户层限流身份)."""
    from src.infrastructure.security.encryption_service import EncryptionService
    from src.infrastructure.storage.postgresql.models import UserModel

    username = f"gw_intg_{uuid4().hex[:8]}"
    user = UserModel(
        id=uuid4(),
        username=username,
        email=f"{username}@integration.local",
        hashed_password=EncryptionService().hash_password(_PASSWORD),
        is_active=True,
        is_locked=False,
    )
    async with get_resolver().resolve("session_factory")() as session:
        session.add(user)
        await session.commit()
    state["usernames"].append(username)
    response = await client.post("/api/v1/auth/login", json={"username": username, "password": _PASSWORD})
    assert response.status_code == 200, response.text
    return username, response.json()["access_token"], str(user.id)


def _assert_domain_error(response: Response, status: int, code: str, *, csp_exempt: bool = False) -> dict[str, Any]:
    """统一错误体 + X-Error-Code + request_id 回显 + 安全响应头；返回 error.context.

    Args:
        response: 全量装配下的拒绝响应
        status: 期望状态码
        code: 期望异常码（体内与 X-Error-Code 同值）
        csp_exempt: 文档三路径（/docs、/redoc、/openapi.json）——按设计豁免 CSP（页面需加载脚本）
    """
    assert response.status_code == status, response.text
    body = response.json()
    assert body["error"]["code"] == code == response.headers["X-Error-Code"]
    assert body["request_id"] == response.headers["X-Request-ID"] != ""
    for name, value in _SECURITY_HEADERS.items():
        if csp_exempt and name == "content-security-policy":
            assert name not in response.headers, "文档路径不带 CSP"
            continue
        assert response.headers[name] == value, f"缺安全响应头 {name}"
    if response.request.url.path.startswith("/api/v1"):
        assert response.headers["cache-control"] == "no-store"
    context: dict[str, Any] = body["error"]["context"]
    return context


def _bearer(token: str) -> dict[str, str]:
    """Bearer 头."""
    return {"Authorization": f"Bearer {token}"}


def _unused_port() -> int:
    """取一个本机当前未监听的端口（绑定后立即释放）."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


async def _start_relay(listen_port: int, target: tuple[str, int, str | None]) -> asyncio.AbstractServer:
    """在本机 listen_port 起一个字节级 TCP 转发器，转发到真实 Redis（模拟存储恢复）."""
    host, port, _password = target

    async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while chunk := await reader.read(65536):
                writer.write(chunk)
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    async def _handle(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
        upstream_reader, upstream_writer = await asyncio.open_connection(host, port)
        await asyncio.gather(
            _pipe(client_reader, upstream_writer),
            _pipe(upstream_reader, client_writer),
            return_exceptions=True,
        )

    return await asyncio.start_server(_handle, "127.0.0.1", listen_port)


# ===================================================================
# 全量装配真实链
# ===================================================================


class TestFullStackRejections:
    """create_app() 全量装配下的拒绝形态：统一错误体、响应头与阶段上下文."""

    @pytest.mark.database
    def test_path_auth_and_role_rejections_carry_unified_body(self, gateway_env: dict[str, Any]) -> None:
        """400（路径超长，认证之前判定）/ 401（无令牌）/ 403（非 admin 访问审计管理面）——错误体、头与阶段."""

        async def _scenario() -> None:
            async with _client_for(create_app(), _fresh_peer()) as client:
                too_long = await client.get("/api/v1/auth/me/" + "a" * 2100)
                assert _assert_domain_error(too_long, 400, "EXCEPTION_502")["stage"] == "path_validation"

                anonymous = await client.get("/api/v1/auth/me")
                _assert_domain_error(anonymous, 401, "EXCEPTION_205")
                assert anonymous.headers["www-authenticate"] == "Bearer"

                _username, token, _identity = await _login(client, gateway_env)
                forbidden = await client.get("/api/v1/audit/logs", headers=_bearer(token))
                assert _assert_domain_error(forbidden, 403, "EXCEPTION_204")["stage"] == "role_routing"
                assert token not in forbidden.text, "错误体不外泄令牌"

        _shared_loop().run_until_complete(_scenario())

    def test_body_shape_rejections_precede_auth(self, gateway_env: dict[str, Any]) -> None:
        """411（分片上传带 Transfer-Encoding——无令牌亦然）/ 413（登录请求体 2 MiB + 1）——上限值进上下文."""

        async def _scenario() -> None:
            async with _client_for(create_app(), _fresh_peer()) as client:
                chunked = await client.put(_UPLOAD_PART_PATH, headers={"Transfer-Encoding": "chunked"}, content=b"x")
                assert _assert_domain_error(chunked, 411, "EXCEPTION_505")["limit"] == 100 * 1024 * 1024 + 1024 * 1024

                oversized = await client.post("/api/v1/auth/login", content=b"x" * (2 * 1024 * 1024 + 1))
                assert _assert_domain_error(oversized, 413, "EXCEPTION_504")["limit"] == 2 * 1024 * 1024

        _shared_loop().run_until_complete(_scenario())

    @pytest.mark.database
    def test_ip_tier_rejection_carries_rate_headers(self, gateway_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
        """IP 层紧配额（突发 2）：第三次请求 429，带 Retry-After 与完整的 X-RateLimit-*."""
        monkeypatch.setenv("GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE", "1")
        monkeypatch.setenv("GATEWAY_RATE_LIMIT_IP_BURST", "2")

        async def _scenario() -> None:
            peer = _fresh_peer()
            await _track_and_purge(gateway_env, _ratelimit_key("ip", peer))
            async with _client_for(create_app(), peer) as client:
                responses = [await client.get("/api/v1/auth/me") for _ in range(3)]
                assert [response.status_code for response in responses] == [401, 401, 429]
                rejected = responses[2]
                assert _assert_domain_error(rejected, 429, "EXCEPTION_501")["tier"] == "ip"
                retry_after = int(rejected.headers["Retry-After"])
                reset_at = int(rejected.headers["X-RateLimit-Reset"])
                assert rejected.headers["X-RateLimit-Limit"] == "2"
                assert rejected.headers["X-RateLimit-Remaining"] == "0"
                assert retry_after >= 1
                assert reset_at >= int(time.time()), "Reset 为桶回满时刻的 UTC 纪元秒"
                assert retry_after <= reset_at - int(time.time()) + 1, "Retry-After 不超过桶回满所需秒数"

        _shared_loop().run_until_complete(_scenario())

    @pytest.mark.database
    def test_store_outage_fails_closed_then_recovers_without_rebuild(
        self, gateway_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """限流存储不可达 → 503（fail-closed）；该端口起转发器后同一应用实例恢复 200."""
        outage_port = _unused_port()
        loop = _shared_loop()

        async def _login_phase() -> str:
            async with _client_for(create_app(), _fresh_peer()) as client:
                _username, token, _identity = await _login(client, gateway_env)
                return token

        async def _outage_phase(token: str) -> None:
            async with _client_for(create_app(), _fresh_peer()) as client:
                headers = _bearer(token)
                outage = await client.get("/api/v1/auth/me", headers=headers)
                assert _assert_domain_error(outage, 503, "EXCEPTION_303")["component"] == "rate_limiter_store"
                server = await _start_relay(outage_port, gateway_env["redis"])
                try:
                    recovered = await client.get("/api/v1/auth/me", headers=headers)
                    assert recovered.status_code == 200, recovered.text
                    assert recovered.headers["X-RateLimit-Limit"] == "1000000", "放行响应带用户层配额"
                finally:
                    server.close()
                    await server.wait_closed()

        token = loop.run_until_complete(_login_phase())
        # 配置切换在循环空闲时进行：双清须 run_until_complete 关池与 dispose 引擎。
        # 存储地址显式指向本进程回环：配置里的 Redis 主机未必是本机地址（CI 为 host.docker.internal，即宿主网关），
        # 而模拟存储恢复的转发器只能在测试进程内监听
        monkeypatch.setenv("REDIS_HOST", "127.0.0.1")
        monkeypatch.setenv("REDIS_PORT", str(outage_port))
        _clear_resolver_caches()
        loop.run_until_complete(_outage_phase(token))


class TestAuthenticateExactlyOnce:
    """每请求认证恰一次与拒绝路径的零副作用."""

    @pytest.mark.database
    def test_verify_token_runs_once_and_publishes_the_same_payload(self, gateway_env: dict[str, Any]) -> None:
        """已认证请求：verify_token 恰一次且网关发布的主体即认证服务返回的同一对象；无令牌的 401 不触达认证服务.

        计数用薄包装包住真实方法（转发调用、只做记录）——集成测试不引入替身库。两处替换都在 finally 里还原：
        认证服务是组合根里的单例、发布函数是中间件模块的全局名，不还原会污染同进程的其余用例。
        """
        auth_service = get_resolver().resolve("auth_service")
        real_verify = auth_service.verify_token
        real_publish = gateway_module.publish_auth_result
        returned: list[TokenPayload] = []
        verify_calls: list[str] = []
        publish_calls: list[tuple[str, TokenPayload]] = []

        async def _recording(token: str) -> TokenPayload:
            verify_calls.append(token)
            payload: TokenPayload = await real_verify(token)
            returned.append(payload)
            return payload

        def _counting_publish(token: str, payload: TokenPayload) -> None:
            publish_calls.append((token, payload))
            real_publish(token, payload)

        async def _scenario() -> None:
            # 登录处理器自身调用 verify_token（换取用户信息）——包装在登录之后安装，只计请求级认证
            app = create_app()
            async with _client_for(app, _fresh_peer()) as client:
                username, token, _identity = await _login(client, gateway_env)
            auth_service.verify_token = _recording
            gateway_module.publish_auth_result = _counting_publish
            try:
                async with _client_for(app, _fresh_peer()) as client:
                    anonymous = await client.get("/api/v1/auth/me")
                    _assert_domain_error(anonymous, 401, "EXCEPTION_205")
                    assert verify_calls == [], "无令牌的 401 不触达认证服务"

                    allowed = await client.get("/api/v1/auth/me", headers=_bearer(token))
                    assert allowed.status_code == 200, allowed.text
                    assert len(verify_calls) == 1, "每请求认证恰一次"
                    assert len(publish_calls) == 1
                    assert publish_calls[0][1] is returned[0], "网关发布的是认证服务返回的同一对象"
            finally:
                auth_service.verify_token = real_verify
                gateway_module.publish_auth_result = real_publish
            assert auth_service.verify_token is real_verify, "包装必须还原——认证服务是跨用例的单例"
            assert gateway_module.publish_auth_result is real_publish

        _shared_loop().run_until_complete(_scenario())

    def test_gateway_rejection_never_opens_session(self, gateway_env: dict[str, Any]) -> None:
        """网关拒绝时会话工厂调用计数为 0；放行请求才开启会话."""

        async def _scenario() -> None:
            app = create_app()
            session_middleware = next(m for m in app.user_middleware if m.cls is SessionMiddleware)
            # Middleware.kwargs 的值类型是 object（ParamSpec 泛型未参数化）——按会话中间件的构造约定取可调用对象
            real_factory = cast(Callable[[], Any], session_middleware.kwargs["session_factory"])
            opened: list[int] = []

            def counting_factory() -> Any:
                opened.append(1)
                return real_factory()

            session_middleware.kwargs["session_factory"] = counting_factory
            async with _client_for(app, _fresh_peer()) as client:
                rejected = await client.get("/api/v1/auth/me")
                _assert_domain_error(rejected, 401, "EXCEPTION_205")
                assert opened == [], "网关拒绝不开会话"

                allowed = await client.get("/api/v1/system/health")
                assert allowed.status_code == 200, allowed.text
                assert len(opened) == 1, "放行请求开启恰一个会话"

        _shared_loop().run_until_complete(_scenario())


class TestUploadTierQuota:
    """分片上传档在真实链上的对账：匿名层 ip_upload、用户层 user_upload、标准档独立."""

    @staticmethod
    def _pin_upload_tier(monkeypatch: pytest.MonkeyPatch) -> None:
        """上传档钉为突发 2、每分钟 1 个令牌（标准档与 IP 层保持测试环境的宽松缺省）."""
        monkeypatch.setenv("GATEWAY_RATE_LIMIT_USER_UPLOAD_REQUESTS_PER_MINUTE", "1")
        monkeypatch.setenv("GATEWAY_RATE_LIMIT_USER_UPLOAD_BURST", "2")

    @pytest.mark.database
    def test_anonymous_upload_requests_hit_ip_upload_tier(
        self, gateway_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """同一新地址未认证连发 3 次分片上传：401、401、429 且 tier == ip_upload."""
        self._pin_upload_tier(monkeypatch)

        async def _scenario() -> None:
            peer = _fresh_peer()
            await _track_and_purge(gateway_env, _ratelimit_key("ip_upload", peer))
            async with _client_for(create_app(), peer) as client:
                responses = [await client.put(_UPLOAD_PART_PATH) for _ in range(3)]
                assert [response.status_code for response in responses] == [401, 401, 429]
                assert _assert_domain_error(responses[2], 429, "EXCEPTION_501")["tier"] == "ip_upload"

        _shared_loop().run_until_complete(_scenario())

    @pytest.mark.database
    def test_authenticated_upload_requests_share_user_upload_tier(
        self, gateway_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """同一用户自三个新地址各发一次：前两次经网关放行后由应用回 4xx，第三次 429 且 tier == user_upload."""
        self._pin_upload_tier(monkeypatch)

        async def _scenario() -> None:
            async with _client_for(create_app(), _fresh_peer()) as client:
                _username, token, identity = await _login(client, gateway_env)
            app = create_app()
            peers = [_fresh_peer() for _ in range(3)]
            for peer in peers:
                await _track_and_purge(gateway_env, _ratelimit_key("ip_upload", peer), _ratelimit_key("user_upload", identity))
            responses: list[Response] = []
            for peer in peers:
                async with _client_for(app, peer) as client:
                    responses.append(await client.put(_UPLOAD_PART_PATH, headers=_bearer(token)))
            statuses = [response.status_code for response in responses]
            assert all(400 <= status < 500 and status != 429 for status in statuses[:2]), statuses
            assert statuses[2] == 429, statuses
            assert responses[2].json()["error"]["context"]["tier"] == "user_upload"

        _shared_loop().run_until_complete(_scenario())

    @pytest.mark.database
    def test_standard_tier_ignores_upload_quota(self, gateway_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
        """同一用户自新地址连发 3 次标准档请求：全部 200（上传档紧配额不波及标准档）."""
        self._pin_upload_tier(monkeypatch)

        async def _scenario() -> None:
            async with _client_for(create_app(), _fresh_peer()) as client:
                _username, token, identity = await _login(client, gateway_env)
            peer = _fresh_peer()
            await _track_and_purge(gateway_env, _ratelimit_key("ip", peer), _ratelimit_key("user", identity))
            async with _client_for(create_app(), peer) as client:
                responses = [await client.get("/api/v1/auth/me", headers=_bearer(token)) for _ in range(3)]
                assert [response.status_code for response in responses] == [200, 200, 200]

        _shared_loop().run_until_complete(_scenario())


class TestDocsSwitch:
    """文档开关在应用工厂与网关两层同时生效."""

    @pytest.mark.database
    def test_docs_disabled_removes_routes_and_gates_paths(
        self, gateway_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """四条文档路由不在 routes；三条文档路径未认证 404；/docs/oauth2-redirect 未认证 401、已认证 404."""
        monkeypatch.setenv("GATEWAY_DOCS_ENABLED", "false")

        async def _scenario() -> None:
            app = create_app()
            registered = {getattr(route, "path", None) for route in app.routes}
            for path in _DOCS_PATHS:
                assert path not in registered, f"文档关闭时不应注册 {path}"
            async with _client_for(app, _fresh_peer()) as client:
                for path in ("/docs", "/redoc", "/openapi.json"):
                    _assert_domain_error(await client.get(path), 404, "EXCEPTION_202", csp_exempt=True)
                _assert_domain_error(await client.get("/docs/oauth2-redirect"), 401, "EXCEPTION_205")
                _username, token, _identity = await _login(client, gateway_env)
                authenticated = await client.get("/docs/oauth2-redirect", headers=_bearer(token))
                assert authenticated.status_code == 404, authenticated.text

        _shared_loop().run_until_complete(_scenario())


# ===================================================================
# 入口链性能与并发（AC-8——装配完成后的测量门禁，不含新生产行为）
# ===================================================================

# P95 门禁按并行回归因子缩放：SISYS_TEST_PARALLELISM（cr.yaml 双 pytest 进程交叉回归时为 2——
# traceability_tree / hybrid_search 时延门禁先例同款约定）
_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))
_P95_BUDGET_MS = 50.0 * _PARALLELISM
_ME_PATH = "/api/v1/auth/me"
_P95_WARMUP_REQUESTS = 5
_P95_SAMPLE_REQUESTS = 200
_CONCURRENT_REQUESTS = 100


def _pg_checked_out() -> int:
    """PG 连接池当前检出数（``postgresql_async_engine`` 单例的池——``QueuePool.checkedout()``）."""
    engine = get_resolver().resolve("postgresql_async_engine")
    return int(engine.pool.checkedout())


async def _acquire_every_redis_pool_connection() -> None:
    """从共享 Redis 连接池连续取满 ``max_connections`` 条连接，随即全部归还.

    redis-py 5.3.1 的异步连接池没有公开的在用计数——在用数不为 0 时，第 ``max_connections`` 次取用立即抛
    ``Too many connections``（池耗尽不等待）；取满即证在用数回到 0.
    """
    pool = get_resolver().resolve("redis_connection_manager").get_client().connection_pool
    held: list[Any] = []
    try:
        for _ in range(pool.max_connections):
            held.append(await pool.get_connection())
    finally:
        for connection in held:
            await pool.release(connection)


class TestEntryChainLoad:
    """AC-8：入口链耗时 P95 与百并发承载下的连接无泄漏."""

    @pytest.mark.database
    def test_entry_chain_p95_latency_under_budget(self, gateway_env: dict[str, Any]) -> None:
        """200 次已认证请求串行访问 GET /api/v1/auth/me：入口链耗时 P95 < 50 ms × 并行因子."""

        async def _scenario() -> float:
            async with _client_for(create_app(), _fresh_peer()) as client:
                _username, token, _identity = await _login(client, gateway_env)
                headers = _bearer(token)
                # 预热：端口懒加载与连接池首批建连不计入稳态采样
                for _ in range(_P95_WARMUP_REQUESTS):
                    assert (await client.get(_ME_PATH, headers=headers)).status_code == 200
                samples: list[float] = []
                for _ in range(_P95_SAMPLE_REQUESTS):
                    started = time.monotonic()
                    response = await client.get(_ME_PATH, headers=headers)
                    samples.append((time.monotonic() - started) * 1000)
                    assert response.status_code == 200, response.text
            ordered = sorted(samples)
            return ordered[math.ceil(0.95 * len(ordered)) - 1]

        p95 = _shared_loop().run_until_complete(_scenario())
        assert p95 < _P95_BUDGET_MS, f"入口链 P95 = {p95:.1f} ms，超出阈值 {_P95_BUDGET_MS:.1f} ms（并行因子 {_PARALLELISM}）"

    @pytest.mark.database
    def test_concurrent_requests_return_200_without_leaking_connections(self, gateway_env: dict[str, Any]) -> None:
        """100 路并发已认证请求全部 200；Redis 池可取满（在用数回到 0）；PG 池检出数回到用例开始前的基线."""
        config = GatewayConfig.from_env()
        assert config.user_requests_per_minute >= 100 and config.user_burst >= 100, (
            "用户层配额须不低于 100——避免与限流场景互相干扰"
        )

        async def _scenario() -> None:
            app = create_app()
            async with _client_for(app, _fresh_peer()) as client:
                _username, token, _identity = await _login(client, gateway_env)
            checked_out_before = _pg_checked_out()
            async with _client_for(app, _fresh_peer()) as client:
                responses = await asyncio.gather(
                    *(client.get(_ME_PATH, headers=_bearer(token)) for _ in range(_CONCURRENT_REQUESTS))
                )
                statuses = [response.status_code for response in responses]
                assert statuses == [200] * _CONCURRENT_REQUESTS, statuses
            # 泄漏断言须在 fixture teardown 关闭 Redis 连接池之前完成
            assert _pg_checked_out() == checked_out_before, "PG 连接池检出数未回到用例开始前的基线"
            await _acquire_every_redis_pool_connection()

        _shared_loop().run_until_complete(_scenario())
