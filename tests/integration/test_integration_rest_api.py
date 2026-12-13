"""Story 7-2 — REST API 集成测试（真实服务面）。

真实服务声明：
    真实 bootstrap（conftest session 自动）+ create_app 全量装配（SessionMiddleware
    必须——仓储经 ContextVar session 工作）+ httpx.AsyncClient+ASGITransport
    in-process 请求；PG/Redis 不可达动态 pytest.skip（_require_services 探活）。

单 loop 纪律（跨 loop Future 冲突防线）：
    PostgreSQLManager 引擎为模块级单例（resolver 双清不覆盖）——seed（用户/上传/
    快照直构）与 HTTP 请求全程共用同一事件循环（场景函数 _scenario 内
    AsyncClient 请求），禁 TestClient（自带独立 loop 必跨 loop 冲突）。

链路覆盖（Task 7 Subtask）：
    7.1 login→token→受保护端点真实链
    7.2 document parse 真实链（upload_batch→parse→versions）+ trace/跨租户读面
    7.3 checkpoint 族真实链（snapshot 直构绕开 LLM——R3-1 勘正）+ plan status
    7.4 并发双跑真实链（LLM 门控 skip）
    7.5 6.4-DF2 残余裁定（见文件尾注记）

Run with:
    poetry run pytest tests/integration/test_integration_rest_api.py -v
"""

from __future__ import annotations

import asyncio
import socket
import tempfile
import uuid as uuid_module
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.domain.entities.audit_log import AuditLog
from src.entrypoints.api_app import create_app
from tests.utils.token_variants import non_canonical_variants

# 组串行纪律（并入 blm-planning-perf 组——验收文件同款注记）：Fake LLM 化后全场景真跑，loadgroup 分散
# 多 worker 并行曾推过 PG 连接峰值——同组串行收敛单池峰值。
pytestmark = pytest.mark.xdist_group("blm-planning-perf")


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
    """驱逐 resolver SINGLETON/SCOPED 缓存（跨 loop 死池防线——7-1 先例）."""
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    resolver.clear_singleton()
    resolver.clear_scoped()


@pytest.fixture
def rest_env() -> Iterator[dict[str, Any]]:
    """REST 集成环境（产物登记 + teardown 定向清理）."""
    from tests.utils.side_effect_cleanup import install_tool_execution_recorder

    _clear_resolver_caches()
    state: dict[str, Any] = {
        "document_ids": [],
        "usernames": [],
        "snapshot_keys": [],
        "temp_files": [],
        "audit_log_ids": [],
        "plan_ids": [],
        "agent_ids": [],
        "tool_execution_ids": [],
    }
    # 工具执行记录器紧随缓存清空安装（先于用例内任何端口解析——引擎构造期捕获仓储实例）
    install_tool_execution_recorder(state["tool_execution_ids"])
    yield state
    failures: list[str] = []
    try:
        _teardown(state)
    except Exception as error:
        failures.append(f"定向清理: {error!r}")
    finally:
        _clear_resolver_caches()
    try:
        # 缓存清空之后才做登记面副产物清理：清理经已注册端口（向量/图/对象）执行，端口实例
        # 须在本清理循环上新建——沿用场景循环上的缓存实例会跨事件循环
        _teardown_side_effects(state)
    except Exception as error:
        failures.append(f"副产物清理: {error!r}")
    finally:
        # 副产物清理在一次性循环上解析过端口实例——不驱逐即残留绑定已关闭循环的实例
        _clear_resolver_caches()
    if failures:
        raise AssertionError(f"teardown 清理失效（测试自包含被破坏）: {failures}")


# 定向清理面：(表, 列, SQL 参数数组形态)——表名与列名为本文件常量（非外部输入）
_PG_CLEANUP_TARGETS: tuple[tuple[str, str, str], ...] = (
    ("audit_log", "log_id", "uuid[]"),
    ("documents", "id", "uuid[]"),
    ("users", "username", "text[]"),
)

# audit 探针行时间戳——刻意置于「近 N 天」审计窗口之外：共享库上存在全局时间窗差值
# 断言（如 6-8 executive-view 验收「窗内行差值==6」），以当前时间写入的行若落入其
# 基线—视图生成窗口即被多计一行
_AUDIT_PROBE_TIMESTAMP = "2000-01-01T00:00:00+00:00"


def _audit_probe(actor: str, action_type: str) -> AuditLog:
    """窗口外时间戳的审计探针（校验和按改写后的时间戳重算）."""
    return replace(
        AuditLog.create(actor=actor, action_type=action_type, target_resource="/api/v1/audit/logs"),
        timestamp=datetime.fromisoformat(_AUDIT_PROBE_TIMESTAMP),
    )


async def _save_audit_probe(state: dict[str, Any], probe: AuditLog) -> None:
    """经真实 audit_repo 落库探针行并登记清理."""
    from src.domain.ports.resolver import resolve

    await resolve("audit_repo").save(
        {
            "log_id": str(probe.log_id),
            "timestamp": probe.timestamp.isoformat(),
            "actor": probe.actor,
            "action_type": probe.action_type,
            "target_resource": probe.target_resource,
            "old_value": probe.old_value,
            "new_value": probe.new_value,
            "correction_level": probe.correction_level,
            "checksum": probe.compute_checksum(),
            "correlation_id": None,
        }
    )
    state["audit_log_ids"].append(probe.log_id)


def _teardown(state: dict[str, Any]) -> None:
    """定向清理（自建资源逐行/逐键删除——断言失败也执行）.

    每条删除带行数断言：清理失效（SQL 参数形态错/外键阻塞/键名不符）即在
    teardown 报错，禁静默吞错——修复前 ``ANY($1::uuid)`` 标量形态使 documents
    删除恒抛错并被 ``except: pass`` 吞没，同块其后的 users 删除从未执行。
    """

    async def _cleanup() -> None:
        from tests.environments import get_test_env
        from tests.utils.side_effect_cleanup import cleanup_document_side_effects

        env = get_test_env()
        failures: list[str] = []
        # 原始文件对象 + outbox 行（对象键取自 documents 行内 metadata——须在删行之前）
        for document_id in state["document_ids"]:
            try:
                await cleanup_document_side_effects(document_id)
            except Exception as error:
                failures.append(f"document 副产物清理异常 ({document_id}): {error!r}")
        registered = {
            "audit_log": state["audit_log_ids"],
            "documents": state["document_ids"],
            "users": state["usernames"],
        }
        if any(registered.values()):
            import asyncpg

            conn = await asyncpg.connect(
                host=env.postgres.host,
                port=env.postgres.port,
                user=env.postgres.username,
                password=env.postgres.password,
                database=env.postgres.database,
            )
            try:
                for table, column, array_type in _PG_CLEANUP_TARGETS:
                    values = registered[table]
                    if not values:
                        continue
                    try:
                        tag = await conn.execute(f"DELETE FROM {table} WHERE {column} = ANY($1::{array_type})", values)
                        deleted = int(tag.split()[-1])
                    except Exception as error:  # 单语句失败不阻断后续语句——汇总后统一报错
                        failures.append(f"{table} 删除异常: {error!r}")
                        continue
                    if deleted != len(values):
                        failures.append(f"{table} 删除行数 {deleted} != 登记 {len(values)}")
            finally:
                await conn.close()
        if state["snapshot_keys"]:
            import redis.asyncio as aioredis

            from src.infrastructure.storage.redis.key_builder import build_key

            keys = [build_key("snapshot", session_id) for session_id in state["snapshot_keys"]]
            client = aioredis.Redis(host=env.redis.host, port=env.redis.port, decode_responses=True)
            try:
                deleted = await client.delete(*keys)
                if deleted != len(keys):
                    failures.append(f"snapshot 键删除数 {deleted} != 登记 {len(keys)}")
            except Exception as error:
                failures.append(f"snapshot 键删除异常: {error!r}")
            finally:
                await client.close()
        if failures:
            raise AssertionError(f"teardown 定向清理失效（测试自包含被破坏）: {failures}")

    for path in state["temp_files"]:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_cleanup())
    finally:
        loop.close()


def _teardown_side_effects(state: dict[str, Any]) -> None:
    """登记面副产物清理：plan（归档各存储面/outbox/快照键/报告）、agent 事件行与工具执行行.

    全部登记项在同一个新建事件循环上执行——向量/图/对象端口实例只在该循环上创建并使用
    （逐项各开循环会让后项复用绑定已关闭循环的实例）；每项独立容错后汇总报错。
    """
    from tests.utils.side_effect_cleanup import (
        cleanup_agent_outbox_events,
        cleanup_plan_side_effects,
        cleanup_tool_executions,
        run_coroutine,
    )

    failures: list[str] = []

    async def _one_loop() -> None:
        for plan_id in state["plan_ids"]:
            try:
                await cleanup_plan_side_effects(plan_id)
            except Exception as error:
                failures.append(f"plan {plan_id}: {error!r}")
        for agent_id in state["agent_ids"]:
            try:
                await cleanup_agent_outbox_events(agent_id)
            except Exception as error:
                failures.append(f"agent {agent_id}: {error!r}")
        if state["tool_execution_ids"]:
            try:
                await cleanup_tool_executions(state["tool_execution_ids"])
            except Exception as error:
                failures.append(f"tool_executions: {error!r}")

    run_coroutine(_one_loop())
    if failures:
        raise AssertionError(f"登记面副产物清理失效（测试自包含被破坏）: {failures}")


async def _create_test_user(state: dict[str, Any], username: str, password: str) -> uuid_module.UUID:
    """测试用户直创（UserModel+EncryptionService bcrypt——RBAC 验收先例），返回用户 ID。"""
    from src.domain.ports.resolver import resolve
    from src.infrastructure.security.encryption_service import EncryptionService
    from src.infrastructure.storage.postgresql.models import UserModel

    session_factory = resolve("session_factory")
    user = UserModel(
        id=uuid_module.uuid4(),
        username=username,
        email=f"{username}@integration.local",
        hashed_password=EncryptionService().hash_password(password),
        is_active=True,
        is_locked=False,
    )
    async with session_factory() as session:
        session.add(user)
        await session.commit()
    state["usernames"].append(username)
    return user.id


async def _login_headers(state: dict[str, Any]) -> dict[str, str]:
    """创建测试用户并 login 换取 Bearer 头（真实认证链——create_app 全量装配无 override）."""
    username = f"rest_intg_{uuid_module.uuid4().hex[:8]}"
    password = "Integration#2026"  # pragma: allowlist secret
    await _create_test_user(state, username, password)
    async with _client_for(create_app()) as client:
        resp = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _admin_headers(state: dict[str, Any]) -> dict[str, str]:
    """管理员凭证头：真实用户 + 经真实 JWT 服务签发的 admin 角色令牌.

    审计管理面仅 admin 可用。共享库无预置 admin 角色行（角色名全库唯一——并行用例各自自建并
    清理同名角色会互相干扰），故不落角色行与关联行；令牌的角色在签发时声明，校验链（验签/
    过期/黑名单/admin 门）全为真实路径。用户行经 rest_env 登记清理。
    """
    from src.infrastructure.config.auth import AuthConfig
    from src.infrastructure.security.jwt_service import JWTService

    username = f"rest_intg_admin_{uuid_module.uuid4().hex[:8]}"
    user_id = await _create_test_user(state, username, "Integration#2026")  # pragma: allowlist secret
    token = JWTService(AuthConfig.from_env()).create_access_token(user_id=user_id, username=username, roles=["admin"])
    return {"Authorization": f"Bearer {token}"}


def _ensure_raw_documents_bucket() -> None:
    """确保共享 default bucket 存在（bucket 依赖显式化——store 无 ensure 逻辑，
    隐式依赖部署/历史预置；新环境/MinIO 重建后首跑幂等补建，防 NoSuchBucket 212）."""
    from src.infrastructure.config.minio import MinIOConfig
    from src.infrastructure.storage.minio.bucket_manager import BucketManager

    manager = BucketManager(config=MinIOConfig.from_env())
    bucket_name = manager.build_bucket_name("raw-documents", "default")
    if not manager.bucket_exists(bucket_name):
        manager.create_bucket(bucket_name)


async def _upload_document(state: dict[str, Any], tenant: str, filename: str) -> str:
    """真实上传单文档（upload_batch——tempfile 供 file_path）→ document_id."""
    from src.domain.ports.resolver import resolve

    _ensure_raw_documents_bucket()
    content = f"# {filename}\n真实上传集成链".encode("utf-8")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=f"_{filename}")
    tmp.write(content)
    tmp.close()
    state["temp_files"].append(tmp.name)
    result = await resolve("document_upload_service").upload_batch(
        files=[{"filename": filename, "mime_type": "text/markdown", "file_size_bytes": len(content)}],
        tenant_id=tenant,
        uploaded_by="rest-integration",
        file_paths=[tmp.name],
        metadata_list=[
            {
                "source": "integration-test",
                "license": "internal",
                "business_domain": "strategic-planning",
            }
        ],
    )
    detail = result["details"][0]
    assert detail.get("status") == "success", f"上传失败: {detail}"
    document_id = str(detail["document_id"])
    state["document_ids"].append(uuid_module.UUID(document_id))
    return document_id


def _client_for(app: FastAPI) -> AsyncClient:
    """in-process AsyncClient（单 loop 纪律——与 seed 共用场景 loop）."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://integration-test")


async def _assert_access_token_rejected(client: AsyncClient, variants: dict[str, str], state_label: str) -> None:
    """以各非规范编码变体访问受保护端点，逐一断言 401（仅报告变体名，不回显令牌）."""
    for label, variant in variants.items():
        resp_variant = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {variant}"})
        assert resp_variant.status_code == 401, f"{state_label} access token 经非规范编码被接受: {label}"


class TestLoginTokenRealChain:
    """Subtask 7.1 — login→token→受保护端点真实链."""

    def test_login_token_protected_endpoint_roundtrip(self, rest_env: dict[str, Any]) -> None:
        """真实 auth_service 验证凭证 → Bearer JWT 访问受保护端点非 401."""
        _require_services()

        async def _scenario() -> None:
            username = f"rest_intg_{uuid_module.uuid4().hex[:8]}"
            password = "Integration#2026"  # pragma: allowlist secret
            await _create_test_user(rest_env, username, password)
            app = create_app()
            async with _client_for(app) as client:
                resp_login = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
                assert resp_login.status_code == 200, resp_login.text
                access_token = resp_login.json()["access_token"]
                assert access_token

                resp = await client.get(
                    f"/api/v1/documents/{uuid_module.uuid4()}/versions",
                    headers={
                        "X-Tenant-ID": f"tenant_{uuid_module.uuid4().hex[:8]}",
                        "Authorization": f"Bearer {access_token}",
                    },
                )
                # 随机 UUID 文档的 404 只可能出自认证通过后的端点前置查询（原「!= 401」对 500 亦过）
                assert resp.status_code == 404, f"真实 JWT 应通过认证并落资源 404，实得 {resp.status_code}"
                assert resp.json()["error"]["code"] == "EXCEPTION_202"

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_login_wrong_password_401(self, rest_env: dict[str, Any]) -> None:
        """错误密码 → 401（真实 verify 链——AuthenticationError）."""
        _require_services()

        async def _scenario() -> None:
            username = f"rest_intg_{uuid_module.uuid4().hex[:8]}"
            await _create_test_user(rest_env, username, "Integration#2026")  # pragma: allowlist secret
            app = create_app()
            async with _client_for(app) as client:
                resp = await client.post(
                    "/api/v1/auth/login",
                    json={"username": username, "password": "Wrong#Password"},  # pragma: allowlist secret
                )  # pragma: allowlist secret
                assert resp.status_code == 401

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_logout_revokes_access_and_refresh_tokens(self, rest_env: dict[str, Any]) -> None:
        """登出吊销令牌（真实认证链 + 真实 Redis 黑名单）.

        登出后 access token 立即失效（401）；登出时一并提交的 refresh token 不能再换发新令牌；
        黑名单条目存活时间覆盖令牌剩余有效期——修复前组合根未向 auth_service 注入黑名单、
        refresh_token() 不查黑名单、条目固定存活 24 小时（短于 refresh token 的 7 天有效期）。

        非规范编码的令牌一律被拒：黑名单按令牌字节取哈希，而 JWT 库容忍同一个令牌的多种非规范写法——
        修复前已登出的 access / refresh token 换个写法即可分别复活访问、继续换发令牌。
        """
        _require_services()

        async def _scenario() -> None:
            import hashlib

            from src.domain.ports.resolver import resolve
            from src.infrastructure.security.token_blacklist import BLACKLIST_KEY_PREFIX

            username = f"rest_intg_{uuid_module.uuid4().hex[:8]}"
            password = "Integration#2026"  # pragma: allowlist secret
            await _create_test_user(rest_env, username, password)
            async with _client_for(create_app()) as client:
                resp_login = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
                assert resp_login.status_code == 200, resp_login.text
                access_token, refresh_token = resp_login.json()["access_token"], resp_login.json()["refresh_token"]

            redis = resolve("redis_client")
            keys = [
                f"{BLACKLIST_KEY_PREFIX}{hashlib.sha256(token.encode()).hexdigest()}" for token in (access_token, refresh_token)
            ]
            try:
                async with _client_for(create_app()) as client:
                    headers = {"Authorization": f"Bearer {access_token}"}
                    resp_before = await client.get("/api/v1/auth/me", headers=headers)
                    assert resp_before.status_code == 200, resp_before.text
                    await _assert_access_token_rejected(client, non_canonical_variants(access_token), "未吊销的")

                    resp_logout = await client.post(
                        "/api/v1/auth/logout", json={"refresh_token": refresh_token}, headers=headers
                    )
                    assert resp_logout.status_code == 204, resp_logout.text

                    resp_after = await client.get("/api/v1/auth/me", headers=headers)
                    assert resp_after.status_code == 401, f"登出后 access token 仍可用: {resp_after.status_code}"
                    assert resp_after.json()["error"]["code"] == "EXCEPTION_205"

                    resp_refresh = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
                    assert resp_refresh.status_code == 401, f"登出时吊销的 refresh token 仍可换发令牌: {resp_refresh.text}"
                    await _assert_access_token_rejected(client, non_canonical_variants(access_token), "已登出的")

                    for label, variant in non_canonical_variants(refresh_token).items():
                        resp_variant = await client.post("/api/v1/auth/refresh", json={"refresh_token": variant})
                        assert resp_variant.status_code == 401, f"登出时吊销的 refresh token 经非规范编码仍可换发令牌: {label}"

                access_ttl, refresh_ttl = [await redis.ttl(key) for key in keys]
                assert 23 * 3600 < access_ttl <= 24 * 3600, f"access token 黑名单存活时间异常: {access_ttl}"
                assert 6 * 24 * 3600 < refresh_ttl <= 7 * 24 * 3600, f"refresh token 黑名单存活时间异常: {refresh_ttl}"
                assert await redis.delete(*keys) == 2, "黑名单键清理失效"
            finally:
                # 黑名单键自清理（测试自产键——按令牌哈希精确删除；断言失败同样执行，最长存活 7 天）
                await redis.delete(*keys)

        asyncio.new_event_loop().run_until_complete(_scenario())


class TestAuditReadRealChain:
    """audit 读端点真实链（应用工厂经组合根解析 audit_repo）+ 分页参数加界."""

    def test_audit_read_endpoints_roundtrip(self, rest_env: dict[str, Any]) -> None:
        """经真实 audit_repo 写一行窗口外时间戳的审计行 → 按显式时间范围检索命中（响应映射
        分支被真实行行使）→ 详情 200 → 不存在 404+202 → 坏 UUID 400+201 → 分页越界
        400+201（修复前应用工厂解析未注册的 audit_repository，三个读端点生产装配下
        恒 500 而单测/验收全绿）。"""
        _require_services()

        async def _scenario() -> None:
            probe = _audit_probe("rest-integration-audit", "integration:audit_probe")
            await _save_audit_probe(rest_env, probe)
            auth = await _admin_headers(rest_env)
            missing_id = uuid_module.uuid4()
            probe_window = {
                "actor": "rest-integration-audit",
                "start_time": _AUDIT_PROBE_TIMESTAMP,
                "end_time": "2000-01-02T00:00:00+00:00",
            }
            async with _client_for(create_app()) as client:
                resp_search = await client.get("/api/v1/audit/logs", params=probe_window, headers=auth)
                assert resp_search.status_code == 200, resp_search.text
                items = resp_search.json()["items"]
                assert any(item["log_id"] == str(probe.log_id) for item in items), "自写审计行应可检索"

                resp_detail = await client.get(f"/api/v1/audit/logs/{probe.log_id}", headers=auth)
                assert resp_detail.status_code == 200, resp_detail.text
                assert resp_detail.json()["actor"] == "rest-integration-audit"
                assert datetime.fromisoformat(resp_detail.json()["timestamp"]) == probe.timestamp

                resp_missing = await client.get(f"/api/v1/audit/logs/{missing_id}", headers=auth)
                assert resp_missing.status_code == 404
                assert resp_missing.json()["error"]["code"] == "EXCEPTION_202"

                resp_archive_status = await client.get(
                    "/api/v1/audit/archive/status", params={"log_id": str(missing_id)}, headers=auth
                )
                assert resp_archive_status.status_code == 404
                assert resp_archive_status.json()["error"]["code"] == "EXCEPTION_202"

                resp_bad_uuid = await client.get("/api/v1/audit/logs/not-a-uuid", headers=auth)
                assert resp_bad_uuid.status_code == 400
                assert resp_bad_uuid.json()["error"]["code"] == "EXCEPTION_201"

                for params in ({"limit": -1}, {"offset": -5}, {"limit": 201}, {"offset": 10001}):
                    resp_bounds = await client.get("/api/v1/audit/logs", params=params, headers=auth)
                    assert resp_bounds.status_code == 400, params
                    assert resp_bounds.json()["error"]["code"] == "EXCEPTION_201", params

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_audit_search_match_any_total_matches_items(self, rest_env: dict[str, Any]) -> None:
        """match_any=true 多条件检索：total 与 items 同为「任一条件命中」口径.

        三行探针共用唯一标记 action_type，其中两行共享 actor——actor OR action_type 命中 3 行。
        修复前计数查询恒按 AND（报 2）而分页查询按 OR（返回 3 行）：按 total 翻页的客户端会
        提前停止，漏掉其余命中行。
        """
        _require_services()

        async def _scenario() -> None:
            marker = f"match_any_{uuid_module.uuid4().hex[:10]}"
            shared_actor = f"rest_intg_{uuid_module.uuid4().hex[:8]}"
            for probe_actor, action_type in (
                (shared_actor, f"integration:{marker}:login"),
                (shared_actor, f"integration:{marker}:upload"),
                (f"{shared_actor}-other", f"integration:{marker}:login"),
            ):
                await _save_audit_probe(rest_env, _audit_probe(probe_actor, action_type))
            auth = await _admin_headers(rest_env)
            async with _client_for(create_app()) as client:
                resp = await client.get(
                    "/api/v1/audit/logs",
                    params={"actor": shared_actor, "action_type": marker, "match_any": "true"},
                    headers=auth,
                )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert len(body["items"]) == 3, body
            assert body["total"] == 3, f"match_any 下 total 须与 items 同口径（任一条件命中）: {body['total']}"
            assert {item["actor"] for item in body["items"]} == {shared_actor, f"{shared_actor}-other"}

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_audit_management_plane_rejects_non_admin(self, rest_env: dict[str, Any]) -> None:
        """非 admin 的真实登录用户访问审计管理面 → 403+EXCEPTION_204（五个端点全覆盖）.

        修复前五个端点仅挂认证——任意认证用户可全量检索审计日志、触发不可逆的归档、批量校验。
        """
        _require_services()

        async def _scenario() -> None:
            auth = await _login_headers(rest_env)
            probe_requests: tuple[tuple[str, str, dict[str, Any]], ...] = (
                ("GET", "/api/v1/audit/logs", {}),
                ("GET", f"/api/v1/audit/logs/{uuid_module.uuid4()}", {}),
                ("POST", "/api/v1/audit/verify", {"json": {}}),
                ("GET", "/api/v1/audit/archive/status", {"params": {"log_id": str(uuid_module.uuid4())}}),
                ("POST", "/api/v1/audit/archive", {"json": {}}),
            )
            async with _client_for(create_app()) as client:
                responses = [
                    (method, path, await client.request(method, path, headers=auth, **kwargs))
                    for method, path, kwargs in probe_requests
                ]
            for method, path, response in responses:
                assert response.status_code == 403, f"{method} {path}: {response.status_code} {response.text[:120]}"
                assert response.json()["error"]["code"] == "EXCEPTION_204"

        asyncio.new_event_loop().run_until_complete(_scenario())


class TestAuditLikeLiteralMatchRealChain:
    """audit 检索包含匹配的字面语义（真实 PostgreSQL）."""

    def test_search_like_filters_match_literal_wildcards(self, rest_env: dict[str, Any]) -> None:
        """检索值里的下划线按字面匹配，不作单字符通配.

        两行探针的动作类型分别是 …:aXb 与 …:a_b；按字面检索 a_b 只命中后者——未转义时 _
        匹配任意单字符、两行都命中（检索值来自请求查询参数，匹配范围与扫描代价由调用方控制）。
        """
        _require_services()

        async def _scenario() -> None:
            marker = f"like_{uuid_module.uuid4().hex[:10]}"
            for action_type in (f"integration:{marker}:aXb", f"integration:{marker}:a_b"):
                await _save_audit_probe(rest_env, _audit_probe(f"rest_intg_like_{uuid_module.uuid4().hex[:6]}", action_type))
            auth = await _admin_headers(rest_env)
            async with _client_for(create_app()) as client:
                resp = await client.get("/api/v1/audit/logs", params={"action_type": f"{marker}:a_b"}, headers=auth)
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["total"] == 1, body
            assert [item["action_type"] for item in body["items"]] == [f"integration:{marker}:a_b"]

        asyncio.new_event_loop().run_until_complete(_scenario())


class TestDocumentParseRealChain:
    """Subtask 7.2 — document parse 真实链 + trace/versions/跨租户读面."""

    def test_upload_parse_versions_roundtrip(self, rest_env: dict[str, Any]) -> None:
        """真实上传 → parse（completed 判别锚）→ versions ≥1（embedding 剔除）."""
        _require_services()

        async def _scenario() -> None:
            tenant = f"tenant_{uuid_module.uuid4().hex[:8]}"
            auth = await _login_headers(rest_env)
            document_id = await _upload_document(rest_env, tenant, "rest-integration.md")
            app = create_app()
            async with _client_for(app) as client:
                resp_parse = await client.post(
                    f"/api/v1/documents/{document_id}/parse",
                    headers={"X-Tenant-ID": tenant, **auth},
                )
                assert resp_parse.status_code == 200, resp_parse.text
                parse_body = resp_parse.json()
                assert parse_body["document_id"] == document_id
                assert parse_body["parse_status"] == "completed", (
                    f"真实 md 解析期望 completed（miss 形态合成 FAILED 判别），实得 {parse_body['parse_status']}"
                )
                assert "embedding" not in parse_body

                resp_versions = await client.get(
                    f"/api/v1/documents/{document_id}/versions",
                    headers={"X-Tenant-ID": tenant, **auth},
                )
                assert resp_versions.status_code == 200
                versions = resp_versions.json()
                # 版本快照为手动创建面（2-6 POST /versions/snapshot）——上传仅建
                # Document 行（version=1），无快照记录时空列表为真实行为
                assert isinstance(versions, list)

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_cross_tenant_isolation_404(self, rest_env: dict[str, Any]) -> None:
        """跨租户隔离：租户 B 查租户 A 文档 → 404；同租户正查 200 对照（CR6-2 防线）."""
        _require_services()

        async def _scenario() -> None:
            tenant_a = f"tenant_{uuid_module.uuid4().hex[:8]}"
            tenant_b = f"tenant_{uuid_module.uuid4().hex[:8]}"
            auth = await _login_headers(rest_env)
            document_id = await _upload_document(rest_env, tenant_a, "iso.md")
            app = create_app()
            async with _client_for(app) as client:
                resp_b = await client.get(
                    f"/api/v1/documents/{document_id}/versions",
                    headers={"X-Tenant-ID": tenant_b, **auth},
                )
                assert resp_b.status_code == 404, f"跨租户查询应 404，实得 {resp_b.status_code}"
                resp_a = await client.get(
                    f"/api/v1/documents/{document_id}/versions",
                    headers={"X-Tenant-ID": tenant_a, **auth},
                )
                assert resp_a.status_code == 200, "同租户正查对照（假绿防线）"

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_plan_trace_empty_tree_degraded(self, rest_env: dict[str, Any]) -> None:
        """trace 真实读面：任意 plan_id 空树 build_degraded 合法 200（非 404）."""
        _require_services()

        async def _scenario() -> None:
            plan_id = str(uuid_module.uuid4())
            auth = await _login_headers(rest_env)
            async with _client_for(create_app()) as client:
                resp = await client.get(f"/api/v1/plans/{plan_id}/trace", headers=auth)
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["plan_id"] == plan_id
            assert "build_degraded" in body

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_archive_query_empty_state_real_read(self, rest_env: dict[str, Any]) -> None:
        """archive query 真实读面（lazy 服务分支覆盖）：任意 plan_id 空态 200+total."""
        _require_services()

        async def _scenario() -> None:
            plan_id = str(uuid_module.uuid4())
            auth = await _login_headers(rest_env)
            async with _client_for(create_app()) as client:
                resp = await client.get("/api/v1/archive/query", params={"plan_id": plan_id}, headers=auth)
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["plan_id"] == plan_id
            assert body["total"] == 0

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_tool_schema_real_read(self, rest_env: dict[str, Any]) -> None:
        """tool schema 真实读面（lazy registry+loader 分支覆盖——零 LLM 确定性）."""
        _require_services()

        async def _scenario() -> None:
            from src.application.skills.skill_manifest import SLUG_TO_TOOL_ID

            slug = sorted(SLUG_TO_TOOL_ID)[0]
            auth = await _login_headers(rest_env)
            async with _client_for(create_app()) as client:
                resp = await client.get(f"/api/v1/tools/{slug}/schema", headers=auth)
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["slug"] == slug
            assert body["tool_id"] == str(SLUG_TO_TOOL_ID[slug])
            assert "input_examples" in body

        asyncio.new_event_loop().run_until_complete(_scenario())


class TestCheckpointAndPlanRealChain:
    """Subtask 7.3 — checkpoint 族真实链（snapshot 直构绕开 LLM）+ plan status 真实读面."""

    @staticmethod
    async def _seed_checkpoint_snapshot(state: dict[str, Any], plan_id: str) -> None:
        """直构最小 checkpoint 快照（CP-1——绕开 LLM 依赖链，R3-1 勘正口径）."""
        from src.application.ports.checkpoint import CHECKPOINT_SESSION_PREFIX
        from src.domain.entities.checkpoint_snapshot import CheckpointSnapshot
        from src.domain.ports.resolver import resolve

        session_id = f"{CHECKPOINT_SESSION_PREFIX}{plan_id}:CP-1"
        snapshot = CheckpointSnapshot(
            session_id=session_id,
            stage_id="market_insight",
            state_version=1,
            state_data={"phase": "market_insight", "summary": "集成直构快照"},
            checkpoint_no="CP-1",
            persistent_note_ref=str(uuid_module.uuid4()),
        )
        # checksum 显式封印（编排④步同款——AC-3 钦定构造器不自动算）
        from dataclasses import replace

        snapshot = replace(snapshot, checksum=snapshot.calculate_checksum())
        await resolve("snapshot_repository").save(snapshot)
        state["snapshot_keys"].append(session_id)

    def test_checkpoint_list_show_recover_roundtrip(self, rest_env: dict[str, Any]) -> None:
        """直构快照 → list 可见 → show 预览 → recover 往返 → list 复核."""
        _require_services()

        async def _scenario() -> None:
            plan_id = str(uuid_module.uuid4())
            rest_env["plan_ids"].append(plan_id)  # CheckpointRecovered 事件行按 plan_id 载荷清理
            auth = await _login_headers(rest_env)
            await self._seed_checkpoint_snapshot(rest_env, plan_id)
            app = create_app()
            async with _client_for(app) as client:
                resp_list = await client.get("/api/v1/checkpoints", params={"plan_id": plan_id}, headers=auth)
                assert resp_list.status_code == 200, resp_list.text
                summaries = resp_list.json()
                assert len(summaries) == 1 and summaries[0]["checkpoint_no"] == "CP-1"

                resp_show = await client.get(f"/api/v1/checkpoints/{plan_id}/CP-1", headers=auth)
                assert resp_show.status_code == 200, resp_show.text
                assert resp_show.json()["checkpoint_no"] == "CP-1"

                resp_recover = await client.post(
                    "/api/v1/checkpoints/recover",
                    json={"plan_id": plan_id, "checkpoint_no": "CP-1"},
                    headers=auth,
                )
                assert resp_recover.status_code == 200, resp_recover.text
                outcome = resp_recover.json()
                assert outcome["recovery_record_session_id"], "恢复记录应创建"

                resp_list_again = await client.get("/api/v1/checkpoints", params={"plan_id": plan_id}, headers=auth)
                assert resp_list_again.status_code == 200, "recover 后 list 复核（R3-9 注记）"
            rest_env["snapshot_keys"].append(f"blm-checkpoint-recovery-{plan_id}")

        asyncio.new_event_loop().run_until_complete(_scenario())

    def test_plan_status_reads_seeded_snapshot(self, rest_env: dict[str, Any]) -> None:
        """plan status 真实读面：直构 blm-planning 快照 → status 读回；无记录 480→404."""
        _require_services()

        async def _scenario() -> None:
            from src.application.ports.blm_planning import BLM_PLANNING_SESSION_PREFIX
            from src.domain.entities.checkpoint_snapshot import CheckpointSnapshot
            from src.domain.ports.resolver import resolve

            plan_id = str(uuid_module.uuid4())
            session_id = f"{BLM_PLANNING_SESSION_PREFIX}{plan_id}"
            snapshot = CheckpointSnapshot(
                session_id=session_id,
                stage_id="market_insight",
                state_version=1,
                state_data={
                    "plan_id": plan_id,
                    "phase": "market_insight",
                    "current_step": "trend_analysis",
                    "completed_steps": 1,
                    "timeline": [],
                },
            )
            await resolve("snapshot_repository").save(snapshot)
            rest_env["snapshot_keys"].append(session_id)
            auth = await _login_headers(rest_env)

            async with _client_for(create_app()) as client:
                resp = await client.get(f"/api/v1/plans/{plan_id}", headers=auth)
                assert resp.status_code == 200, resp.text
                body = resp.json()
                assert body["plan_id"] == plan_id
                assert body["total_steps"] == 8
                assert body["completed_steps"] == 1

                resp_missing = await client.get(f"/api/v1/plans/{uuid_module.uuid4()}", headers=auth)
                assert resp_missing.status_code == 404
                assert resp_missing.json()["error"]["code"] == "EXCEPTION_480"

        asyncio.new_event_loop().run_until_complete(_scenario())


class TestConcurrentDoubleRunRealChain:
    """Subtask 7.4 — 并发双跑真实链（LLM 生成链——无 Key 环境动态 skip）."""

    def test_same_plan_concurrent_exactly_one_success(self, rest_env: dict[str, Any]) -> None:
        """同 plan_id 两并发 generate——恰一 200 一 409（per-plan 锁+482 守卫双机制）.

        时序注记（R1）：B 阻塞时长=A 全程——409 来自锁释放后 482 守卫见已完成
        态非超时。LLM 边界形态分支：默认确定性 Fake LLM（call_delay 撑开 A 持锁
        窗口——恰一 200/409 确定性全断言；6-x _make_fake_llm 先例共享化替身）；
        SISYS_REAL_LLM_E2E=1 走真实 LLM 门控 lane（快模型部署验证）。
        """
        _require_services()
        import os

        if not os.getenv("SISYS_REAL_LLM_E2E"):
            from tests.fakes.llm_stub import inject_deterministic_llm

            inject_deterministic_llm(call_delay_sec=0.3)
        else:
            has_llm_key = bool(os.getenv("LLM_API_KEY")) or any(
                os.getenv(f"UDMR_CLOUD_{index}_ENABLED", "").lower() in ("1", "true", "yes") for index in range(10)
            )
            if not has_llm_key:
                pytest.skip("LLM API Key 未配置——并发双跑依赖真实 LLM 生成链（检索链在 LLM 前已需语料环境）")

        async def _scenario() -> list[dict[str, Any]]:
            plan_id = str(uuid_module.uuid4())
            rest_env["plan_ids"].append(plan_id)
            auth = await _login_headers(rest_env)

            # 真实 agent 直构（随机 UUID 会 443→404——AgentNotFoundError 首要路径）
            # + 隔离状态初始化（generate 链 447 前置——isolation_management_service）
            from src.domain.entities.agent import Agent, AgentRole
            from src.domain.events.enums import IsolationLevel
            from src.domain.ports.resolver import resolve

            agent = Agent(agent_id=uuid_module.uuid4(), role=AgentRole.CEO, name="concurrent-agent")
            await resolve("agent_repository").save(agent, ttl=3600)
            rest_env["agent_ids"].append(str(agent.agent_id))  # 只带 agent_id 载荷的事件行按 agent_id 清理
            try:
                await resolve("isolation_management_service").initialize_agent_isolation(
                    agent.agent_id, IsolationLevel.L4_HARD, ttl_seconds=3600
                )
            except Exception:
                await resolve("agent_repository").delete(agent.agent_id)  # 隔离初始化失败不留孤儿 agent 键
                raise

            app = create_app()
            payload = {"agent_id": str(agent.agent_id), "task": "并发双跑集成", "plan_id": plan_id}
            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t", timeout=300.0) as client:

                    async def _one() -> dict[str, Any]:
                        resp = await client.post("/api/v1/plans/generate", json=payload, headers=auth)
                        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                        return {"status_code": resp.status_code, "error_code": body.get("error", {}).get("code")}

                    return list(await asyncio.gather(_one(), _one()))
            finally:
                await resolve("agent_repository").delete(agent.agent_id)
                await resolve("isolation_repository").delete(agent.agent_id)

        try:
            results: list[dict[str, Any]] = asyncio.new_event_loop().run_until_complete(
                asyncio.wait_for(_scenario(), timeout=300.0)
            )
        except Exception as error:
            # 无 Key/配置缺失的让路仅限真实 LLM 车道（Fake 车道注入确定性替身不存在 Key 缺失——
            # 含该子串的真实异常不得被文本门控降级为 skip）
            real_lane = bool(os.getenv("SISYS_REAL_LLM_E2E"))
            if real_lane and ("API Key" in str(error) or "LLMConfig" in type(error).__name__):
                pytest.skip(f"LLM API Key 未配置——并发双跑依赖真实 LLM 生成链: {error}")
            raise
        # 恰一 409 且携 482（锁+守卫双机制核心断言——本地可验证面）
        statuses = [item["status_code"] for item in results]
        assert statuses.count(409) == 1, f"恰一 409 断言失败（锁/守卫未生效）: {results}"
        conflict = next(item for item in results if item["status_code"] == 409)
        assert conflict["error_code"] == "EXCEPTION_482", f"409 须来自 482 并发守卫: {conflict}"
        other = next(item for item in results if item["status_code"] != 409)
        if other["status_code"] == 500 and os.getenv("SISYS_REAL_LLM_E2E"):
            # 481 全降级形态（BLM 8s/步 LLM 性能契约[5-3 DC-7/8+6-1 预算]与思考模型 reasoning
            # 时长不兼容——环境模型形态非代码缺陷）——仅真实 LLM 车道让路；Fake 车道 500 即缺陷
            pytest.skip("generate 全链 500（481 全降级——LLM 8s/步性能契约与思考模型不兼容）")
        assert other["status_code"] == 200, f"另一请求应 200（成功生成）: {results}"


# Subtask 7.5 — 6.4-DF2 残余裁定（注记归档）：
#   REST 长驻会话×CLI 无会话双形态交叉覆盖 save fallback 写路径的前提是 REST 面
#   触发 strategic_archive save——本 Story REST 端点为读侧面（archive query/trace
#   读），零 save 写路径触发；recover 写恢复记录（session 族第三键）非 archive
#   save fallback 面。裁定：**注记残余落档**（交叉覆盖前提不成立——save fallback
#   的测试覆盖归 CLI 归档/BLM 链消费 Story；deferred-work 6.4-DF2 行已注记）。
