"""Story 7-2 — REST API 集成入口验收测试（BDD 步骤实现）。

真实服务声明：
    - 真实可达面（health/login 链/document parse 真实链/checkpoint 族/plan
      状态读面/export）走真实服务 + 动态 pytest.skip（服务不可达 `_require_services`
      探活形态——CI root 恒 skip 教训 efd0f11d）。
    - 纯 HTTP 适配层断言（路由挂载/状态码/错误体）可用 HTTP 级装配（裸 FastAPI
      + 路由工厂 DI + get_current_user_override——document_upload 验收先例子模式）。
    - LLM 依赖面（agent run/plan generate/tool execute 走 LLM 工具）无 Key 环境
      动态 skip（LLM_API_KEY/UDMR_CLOUD_* 探测——LLMConfig.from_env 同源）。

延迟 import 纪律：
    新交付路由模块（documents/tool_execution/agents/plans/checkpoints/
    archive_query/system）一律步骤函数/装配函数体内 import——Task 0 红形态
    = 运行期 ImportError（模块不存在）。

Run with:
    poetry run pytest tests/acceptance/test_acceptance_rest_api.py -v

Tenant Isolation:
    - 真实服务面 UUID 前缀租户（tenant_{uuid}）+ X-Tenant-ID header 承载
    - 测试自建资源（PG 行/测试用户/L0 文件）定向清理（断言失败也执行）
"""

from __future__ import annotations

import asyncio
import math
import os
import tempfile
import time
import uuid as uuid_module
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pytest_bdd import given, scenario, then, when

from src.domain.value_objects.token_payload import TokenPayload

# 组串行纪律（并入 blm-planning-perf 组）：本文件 21 场景（Fake LLM 化后全真跑）
# 默认被 loadgroup 分散多 worker 并行——各 worker 独立池叠加推过 PG
# max_connections 峰值（sorry, too many clients——全量实测）；与 blm 组
# （重 PG 消费大户）同 worker 串行互斥——7-2 占池窗口内 blm 组不跑，
# 全局峰值反降（unified-cli 组先例同款）。
pytestmark = pytest.mark.xdist_group("blm-planning-perf")

# ===================================================================
# Fixtures
# ===================================================================


_SHARED_LOOP: asyncio.AbstractEventLoop | None = None


def _shared_loop() -> asyncio.AbstractEventLoop:
    """文件级共享事件循环（REST 长驻进程形态——全场景单 loop：真实服务面
    seed/HTTP 请求/连接池绑定恒定同一循环，从根上消灭跨 loop Future 冲突；
    pytest-bdd 场景函数为同步形态，run_until_complete 驱动共享 loop）。"""
    global _SHARED_LOOP
    if _SHARED_LOOP is None or _SHARED_LOOP.is_closed():
        _SHARED_LOOP = asyncio.new_event_loop()
        asyncio.set_event_loop(_SHARED_LOOP)
    return _SHARED_LOOP


def _clear_resolver_caches(loop: asyncio.AbstractEventLoop | None = None) -> None:
    """驱逐 resolver SINGLETON/SCOPED 缓存（跨文件死池防线——全量跑时同 worker
    前序文件遗留的绑定已关 loop 的 Redis/PG SINGLETON 客户端，setup 双清后
    本场景 resolve 重建绑定共享 loop——集成 rest_env 同款纪律）。

    双清前 dispose PG 引擎连接池：clear_singleton 驱逐 engine 后旧池悬挂至
    GC——21 场景全真跑（Fake LLM 化后）×每场景悬挂多连接，全量并行下推过
    PG max_connections 峰值（sorry, too many clients——实测教训）；dispose
    归还连接。loop 给定时在共享 loop 上 await dispose（teardown 时序），
    缺省（setup 双清）跳过——setup 时旧池无在途引用可立即 dispose 的场景
    由前一次 teardown 兜底。"""
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    engine = resolver._instances.get("postgresql_async_engine")
    if engine is not None and loop is not None:
        loop.run_until_complete(engine.dispose())
    resolver.clear_singleton()
    resolver.clear_scoped()


@pytest.fixture
def context() -> Iterator[dict[str, Any]]:
    """跨步共享状态+共享事件循环（长驻形态单 loop；setup/teardown 双清——
    场景间与跨文件 resolver 缓存驱逐，防死客户端「Event loop is closed」）。"""
    _clear_resolver_caches()
    ctx: dict[str, Any] = {
        "_loop": _shared_loop(),
        "_cleanup_actions": [],
        "_tmp_files": [],
        "tenant_a": f"tenant_{uuid_module.uuid4().hex[:8]}",
        "tenant_b": f"tenant_{uuid_module.uuid4().hex[:8]}",
        "_tool_execution_ids": [],
    }
    # 工具执行记录器紧随缓存清空安装（先于本场景任何端口解析——引擎构造期捕获仓储实例）
    from tests.utils.side_effect_cleanup import cleanup_tool_executions, install_tool_execution_recorder

    install_tool_execution_recorder(ctx["_tool_execution_ids"])

    def _cleanup_tool_executions() -> None:
        execution_ids = ctx["_tool_execution_ids"]
        expected = int(ctx.get("_tool_execution_expect_min", 0))
        if len(execution_ids) < expected:
            raise AssertionError(
                f"工具执行记录器未捕获写入（登记 {len(execution_ids)} < 活性下限 {expected}）——包装未生效或写入面变更"
            )
        if execution_ids:
            ctx["_loop"].run_until_complete(cleanup_tool_executions(execution_ids))

    ctx["_cleanup_actions"].append(_cleanup_tool_executions)
    yield ctx
    failures: list[str] = []
    try:
        for action in reversed(ctx["_cleanup_actions"]):
            try:
                action()
            except Exception as error:  # 单项失败不阻断后续清理——汇总后统一报错（禁静默吞错）
                failures.append(f"{getattr(action, '__name__', 'cleanup')}: {error!r}")
        for path in ctx["_tmp_files"]:
            try:
                os.unlink(path)
            except OSError:
                pass
    finally:
        # 缓存清理必须执行——一次清理失败若跳过它会留下跨循环死实例，击穿同 worker 后续场景
        _clear_resolver_caches(ctx["_loop"])
    if failures:
        raise AssertionError(f"teardown 定向清理失效（测试自包含被破坏）: {failures}")


def _register_user_cleanup(ctx: dict[str, Any], username: str) -> None:
    """登记测试用户行的定向清理（用户名闭包捕获；登记须先于后续断言——断言失败也执行）."""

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


def _register_snapshot_cleanup(ctx: dict[str, Any], session_ids: list[str]) -> None:
    """登记快照键定向清理（键在登记时构造并快照——带 sisys:snapshot: 前缀；删除数断言防键形失效）."""
    from src.infrastructure.storage.redis.key_builder import build_key
    from tests.utils.side_effect_cleanup import _redis_client, run_coroutine

    keys = [build_key("snapshot", session_id) for session_id in session_ids]

    def _cleanup_snapshots() -> None:
        async def _delete() -> int:
            client = _redis_client()
            try:
                return int(await client.delete(*keys))
            finally:
                await client.aclose()

        deleted = run_coroutine(_delete())
        if deleted != len(keys):
            raise AssertionError(f"快照键清理失效（登记 {len(keys)} 实删 {deleted}）——键形或 TTL 异常")

    ctx["_cleanup_actions"].append(_cleanup_snapshots)


def _register_agent_cleanup(ctx: dict[str, Any], agent_id: str) -> None:
    """登记 agent 状态键、隔离状态键与评估快照键的定向清理.

    键删除在创建它们的共享循环上执行——仓储实例的 Redis 连接绑定该循环，换新事件循环
    清理会跨循环抛错（原实现即如此且被吞错——两键每轮泄漏）；删除后以独立客户端复核各键
    不存在（零删除的静默失效即刻报错）。评估快照键 `agent-evaluation-{agent_id}` 由 agent run
    链的评估检查点写入（无 TTL——不清理则每轮泄漏一键）。三步各自独立尝试后汇总。
    """

    def _cleanup_agent() -> None:
        from src.application.ports.agent_checkpoint import EVALUATION_SESSION_PREFIX
        from tests.utils.side_effect_cleanup import cleanup_agent_outbox_events, run_coroutine

        failures: list[str] = []
        evaluation_session_id = f"{EVALUATION_SESSION_PREFIX}{agent_id}"

        async def _delete() -> None:
            from src.domain.ports.resolver import resolve

            agent_uuid = uuid_module.UUID(agent_id)
            await resolve("agent_repository").delete(agent_uuid)
            await resolve("isolation_repository").delete(agent_uuid)
            await resolve("snapshot_repository").delete(evaluation_session_id)

        async def _verify_absent() -> int:
            from src.infrastructure.storage.redis.key_builder import build_key
            from tests.utils.side_effect_cleanup import _redis_client

            client = _redis_client()
            try:
                keys = [build_key(namespace, agent_id) for namespace in ("agent", "isolation")]
                remaining = [await client.exists(key) for key in [*keys, build_key("snapshot", evaluation_session_id)]]
                return int(sum(remaining))
            finally:
                await client.aclose()

        try:
            ctx["_loop"].run_until_complete(_delete())
        except Exception as error:
            failures.append(f"agent/isolation/评估快照键删除: {error!r}")
        try:
            remaining = run_coroutine(_verify_absent())
        except Exception as error:
            failures.append(f"agent/isolation/评估快照键复核: {error!r}")
        else:
            if remaining:
                failures.append(f"agent 状态键清理失效（残留 {remaining} 键）: {agent_id}")
        try:
            run_coroutine(cleanup_agent_outbox_events(agent_id))
        except Exception as error:
            failures.append(f"agent 事件行: {error!r}")
        if failures:
            raise AssertionError(f"agent {agent_id} 清理失效: {failures}")

    ctx["_cleanup_actions"].append(_cleanup_agent)


def _register_plan_cleanup(ctx: dict[str, Any], plan_id: str) -> None:
    """登记某 plan 全部副产物的定向清理（登记先于任何写入——生成链中途失败也执行；同一 plan 幂等）.

    覆盖面：归档行 + WORM 对象 + 向量点 + 图实体、event_outbox 行、BLM 快照键（latest + 各步）、
    报告行 + L0 报告文件。清理活性下限经 `_expect_plan_side_effects` 在副作用确认后武装。
    """
    registered: dict[str, object] = ctx.setdefault("_plan_cleanups", {})
    if plan_id in registered:
        return

    def _cleanup_plan() -> None:
        from tests.utils.side_effect_cleanup import cleanup_plan_side_effects

        expect_min = ctx.get("_plan_expectations", {}).get(plan_id)
        ctx["_loop"].run_until_complete(cleanup_plan_side_effects(plan_id, expect_min))

    registered[plan_id] = True
    ctx["_cleanup_actions"].append(_cleanup_plan)


def _expect_plan_side_effects(ctx: dict[str, Any], plan_id: str, **minimums: int) -> None:
    """武装清理活性锁：该 plan 的指定存储面在 teardown 须至少删到给定数（清理链「存在且活过」的防线）.

    只在副作用已确认发生之后调用——场景中途跳过时不武装，teardown 不误报。
    """
    expectations: dict[str, dict[str, int]] = ctx.setdefault("_plan_expectations", {})
    merged = expectations.setdefault(plan_id, {})
    for name, minimum in minimums.items():
        merged[name] = max(minimum, merged.get(name, 0))


def _make_token(username: str = "rest-acceptance-user") -> TokenPayload:
    """构造 stub TokenPayload（认证 override 注入形态——document_upload 先例）。"""
    return TokenPayload(
        user_id=uuid_module.UUID("33333333-3333-3333-3333-333333333333"),
        username=username,
        roles=("admin",),
        exp=datetime(2099, 1, 1, tzinfo=UTC),
    )


def _current_user_override(token: TokenPayload):
    """认证 override 闭包（免真实 JWT 的 HTTP 级装配子模式）。"""

    def _override() -> TokenPayload:
        return token

    return _override


def _base_app() -> FastAPI:
    """裸 FastAPI + 中间件 + 异常处理器（既有模块零新依赖——document_upload :50-78 先例）。"""
    from src.interfaces.api.exception_handlers import register_exception_handlers
    from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)
    return app


def _mount_system_routes(app: FastAPI) -> None:
    """挂载 system 路由族（延迟 import——红形态=运行期 ImportError）。"""
    from src.interfaces.api.system import create_system_router

    app.include_router(create_system_router())


def _mount_documents_routes(app: FastAPI) -> None:
    """挂载 document 解析/版本路由族（延迟 import；服务参数缺省 lazy resolve 真实组合根）。"""
    from src.interfaces.api.documents import create_documents_router

    app.include_router(create_documents_router(get_current_user_override=_current_user_override(_make_token())))


def _mount_tool_routes(app: FastAPI) -> None:
    """挂载 tool 执行路由族（延迟 import）。"""
    from src.interfaces.api.tool_execution import create_tool_execution_router

    app.include_router(create_tool_execution_router(get_current_user_override=_current_user_override(_make_token())))


def _mount_plan_routes(app: FastAPI) -> None:
    """挂载 plan 路由族（延迟 import；per-plan 锁住路由模块内）。"""
    from src.interfaces.api.plans import create_plans_router

    app.include_router(create_plans_router(get_current_user_override=_current_user_override(_make_token())))


def _mount_agent_routes(app: FastAPI) -> None:
    """挂载 agent 运行路由族（延迟 import）。"""
    from src.interfaces.api.agents import create_agents_router

    app.include_router(create_agents_router(get_current_user_override=_current_user_override(_make_token())))


def _mount_checkpoint_routes(app: FastAPI) -> None:
    """挂载 checkpoint 路由族（延迟 import）。"""
    from src.interfaces.api.checkpoints import create_checkpoints_router

    app.include_router(create_checkpoints_router(get_current_user_override=_current_user_override(_make_token())))


def _mount_archive_query_routes(app: FastAPI) -> None:
    """挂载 archive query 路由族（延迟 import）。"""
    from src.interfaces.api.archive_query import create_archive_query_router

    app.include_router(create_archive_query_router(get_current_user_override=_current_user_override(_make_token())))


def _require_services(ctx: dict[str, Any]) -> None:
    """真实服务探活（PG 探测——不可达 pytest.skip，_require_services 形态）。"""
    import asyncpg

    from tests.environments import get_test_env

    env = get_test_env()

    async def _check() -> bool:
        try:
            conn = await asyncpg.connect(
                host=env.postgres.host,
                port=env.postgres.port,
                user=env.postgres.username,
                password=env.postgres.password,
                database=env.postgres.database,
            )
            await conn.close()
            return True
        except Exception:
            return False

    probe = asyncio.new_event_loop()
    is_available = probe.run_until_complete(_check())
    probe.close()
    asyncio.set_event_loop(ctx["_loop"])
    if not is_available:
        pytest.skip(f"PostgreSQL not available at {env.postgres.host}:{env.postgres.port}")


def _skip_without_llm(message: str) -> None:
    """无 Key 环境动态 skip（LLM_API_KEY/UDMR_CLOUD_* 探测+端点 TCP 可达探测——
    acceptance conftest helper，防内网不可达 endpoint 卡死/超时 500）。"""
    has_key = bool(os.getenv("LLM_API_KEY"))
    if not has_key:
        for index in range(10):
            if os.getenv(f"UDMR_CLOUD_{index}_ENABLED", "").lower() in ("1", "true", "yes"):
                has_key = True
                break
    if not has_key:
        pytest.skip(message)
    from src.infrastructure.config.llm import build_default_llm_config
    from tests.acceptance.conftest import probe_llm_endpoint_reachable

    config = build_default_llm_config()
    if not probe_llm_endpoint_reachable(config.endpoint):
        pytest.skip(f"LLM 端点不可达（{config.endpoint}）——真实 LLM 链环境门控: {message}")

    # 轻量真实调用探测（TCP 通≠可用：短超时——失败/超时即 skip，防场景内
    # 300s 级 LLM 超时假红；acompletion 同步驱动形态——litellm 类型面仅暴露
    # async 入口，探测经 run_coroutine_threadsafe 兼容）
    def _probe_completion() -> bool:
        try:
            import asyncio as _aio

            import litellm

            probe_loop = _aio.new_event_loop()
            try:
                probe_loop.run_until_complete(
                    litellm.acompletion(
                        model=config.model,
                        messages=[{"role": "user", "content": "回复一个字：好"}],
                        max_tokens=16,
                        timeout=15,
                        api_key=config.api_key,
                        base_url=config.endpoint,
                        custom_llm_provider=config.api_type,
                    )
                )
            finally:
                probe_loop.close()
            return True
        except Exception:
            return False

    probe_loop = asyncio.new_event_loop()
    try:
        usable = probe_loop.run_until_complete(asyncio.to_thread(_probe_completion))
    finally:
        probe_loop.close()
    if not usable:
        pytest.skip(f"LLM 端点调用探测失败（{config.endpoint}——服务慢/不可用）: {message}")


def _http(ctx: dict[str, Any], method: str, path: str, timeout: float | None = None, **kwargs: Any) -> None:
    """单 loop HTTP 请求 helper（ctx["_loop"] 驱动——真实服务面跨 loop 防线：
    PostgreSQLManager 引擎模块级单例，TestClient 自带独立 loop 必冲突；
    timeout 给定时超时形态 skip——LLM 真实链在慢模型环境确定性让路）。"""
    import httpx

    async def _do() -> Any:
        transport = httpx.ASGITransport(app=ctx["_app"])
        async with httpx.AsyncClient(transport=transport, base_url="http://acc") as client:
            return await client.request(method, path, **kwargs)

    coro = asyncio.wait_for(_do(), timeout) if timeout is not None else _do()
    try:
        resp = ctx["_loop"].run_until_complete(coro)
    except asyncio.TimeoutError:
        if not os.getenv("SISYS_REAL_LLM_E2E"):
            raise  # Fake 车道超时＝挂起或缺陷（确定性替身链远低于超时保护），不得让路
        pytest.skip(f"LLM 真实链执行超时（>{timeout:.0f}s——慢思考模型环境形态；快模型部署环境真跑）: {method} {path}")
    ctx["status_code"] = resp.status_code
    content_type = resp.headers.get("content-type", "")
    ctx["response"] = resp.json() if content_type.startswith("application/json") else {"text": resp.text}
    ctx["response_headers"] = dict(resp.headers)
    ctx["last_response"] = resp


def _real_app(ctx: dict[str, Any]) -> None:
    """真实服务装配（create_app 全量——SessionMiddleware 必须：仓储经 ContextVar
    session 工作；登录令牌换取后注入 ctx["auth"]）。工具执行记录型包装已在场景 setup
    安装（先于任何端口解析——引擎构造期捕获仓储实例）。"""
    from src.entrypoints.api_app import create_app

    ctx["_app"] = create_app()


def _login_headers(ctx: dict[str, Any]) -> dict[str, str]:
    """测试用户直创+login 换取 Bearer 头（真实认证链——create_app 无 override）."""

    async def _do() -> dict[str, str]:
        import httpx

        from src.domain.ports.resolver import resolve
        from src.infrastructure.security.encryption_service import EncryptionService
        from src.infrastructure.storage.postgresql.models import UserModel

        username = f"rest_acc_{uuid_module.uuid4().hex[:8]}"
        ctx["test_username"] = username
        session_factory = resolve("session_factory")
        user = UserModel(
            id=uuid_module.uuid4(),
            username=username,
            email=f"{username}@acceptance.local",
            hashed_password=EncryptionService().hash_password("Acceptance#2026"),  # pragma: allowlist secret
            is_active=True,
            is_locked=False,
        )
        async with session_factory() as session:
            session.add(user)
            await session.commit()
        _register_user_cleanup(ctx, username)
        transport = httpx.ASGITransport(app=ctx["_app"])
        async with httpx.AsyncClient(transport=transport, base_url="http://acc") as client:
            resp = await client.post(
                "/api/v1/auth/login",
                json={"username": username, "password": "Acceptance#2026"},  # pragma: allowlist secret
            )  # pragma: allowlist secret
        assert resp.status_code == 200, resp.text
        access_token = str(resp.json()["access_token"])
        return {"Authorization": f"Bearer {access_token}"}

    headers: dict[str, str] = ctx["_loop"].run_until_complete(_do())
    return headers


async def _upload_document_real(ctx: dict[str, Any], tenant: str) -> str:
    """真实上传单文档（upload_batch——2-7 校验 metadata 三字段必填）→ 登记 teardown。"""
    from src.domain.ports.resolver import resolve

    content = "# 验收真实上传\nREST acceptance".encode("utf-8")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix="_acc.md")
    tmp.write(content)
    tmp.close()
    ctx["_tmp_files"].append(tmp.name)
    result = await resolve("document_upload_service").upload_batch(
        files=[{"filename": "acc-doc.md", "mime_type": "text/markdown", "file_size_bytes": len(content)}],
        tenant_id=tenant,
        uploaded_by="rest-acceptance",
        file_paths=[tmp.name],
        metadata_list=[{"source": "acceptance", "license": "internal", "business_domain": "strategic-planning"}],
    )
    detail = result["details"][0]
    assert detail.get("status") == "success", f"上传失败: {detail}"
    document_id = str(detail["document_id"])
    _register_document_cleanup(ctx, uuid_module.UUID(document_id))
    return document_id


def _register_document_cleanup(ctx: dict[str, Any], document_id: uuid_module.UUID) -> None:
    """登记 documents 行及其副产物的定向清理（逐文档登记各清各的；行数断言防静默失效——修复前
    删除参数形态有误致删除恒抛错并被吞，documents 行每轮泄漏）.

    副产物（原始文件对象 + outbox 行——对象键取自行内 metadata，须在删行之前）与行删除各自
    独立尝试后汇总：副产物失败不跳过行删除。
    """

    def _cleanup() -> None:
        from tests.utils.side_effect_cleanup import cleanup_document_side_effects, pg_connect

        failures: list[str] = []

        async def _delete_row() -> None:
            conn = await pg_connect()
            try:
                tag = await conn.execute("DELETE FROM documents WHERE id = $1::uuid", document_id)
            finally:
                await conn.close()
            if tag != "DELETE 1":
                raise AssertionError(f"documents 行清理失效（{document_id}）: {tag}")

        try:
            ctx["_loop"].run_until_complete(cleanup_document_side_effects(document_id))
        except Exception as error:
            failures.append(f"document 副产物: {error!r}")
        try:
            ctx["_loop"].run_until_complete(_delete_row())
        except Exception as error:
            failures.append(f"documents 行: {error!r}")
        if failures:
            raise AssertionError(f"document {document_id} 清理失效: {failures}")

    ctx["_cleanup_actions"].append(_cleanup)


# ===================================================================
# Background Steps
# ===================================================================


@given("REST API 应用装配完成")
def rest_api_app_assembled(context: dict[str, Any]) -> None:
    """背景：基础 app 装配（middleware+handlers+system 路由族——零真实服务依赖）。"""
    app = _base_app()
    _mount_system_routes(app)
    context["base_client"] = TestClient(app)


@given("认证用户已注入测试令牌")
def auth_user_token_injected(context: dict[str, Any]) -> None:
    """背景：stub TokenPayload 注入（HTTP 级装配 override 子模式）。"""
    context["token"] = _make_token()
    context["auth_headers"] = {"Authorization": "Bearer acceptance-stub-token"}


# ===================================================================
# AC-1 Steps
# ===================================================================


@when("创建 API 应用实例")
def create_api_app_instance(context: dict[str, Any]) -> None:
    """调用真实 create_app 工厂（D1 方案 A 装配）。"""
    from src.entrypoints.api_app import create_app

    context["app"] = create_app()


@then("既有七个路由族全部可达")
def verify_existing_seven_routers(context: dict[str, Any]) -> None:
    """既有 7 router 零回归——期望集从 7 个 router 对象派生 (method, path)，全部须在应用路由表
    （原子串匹配形态下 /archive、/documents、/tools 三个前缀已被新路由族覆盖：卸载对应
    既有 router 仍绿）。"""
    from fastapi.routing import APIRoute

    from src.interfaces.api import (
        document_upload,
        domain_dictionary,
        relevance_evaluation,
        strategic_archive,
        summary,
        tools,
        traceability,
    )

    def _operations(routes: list) -> set[tuple[str, str]]:
        return {(method, route.path) for route in routes if isinstance(route, APIRoute) for method in route.methods}

    mounted = _operations(context["app"].routes)
    for router in (
        strategic_archive.archive_router,
        summary.summary_router,
        relevance_evaluation.evaluate_router,
        traceability.trace_router,
        domain_dictionary.document_dictionary_router,
        document_upload.document_upload_router,
        tools.tools_router,
    ):
        expected = _operations(router.routes)
        assert expected, "既有 router 路由集为空（恒绿防线）"
        assert not (expected - mounted), f"既有 router 未完整挂载: {sorted(expected - mounted)}"


@then("认证路由族可达")
def verify_auth_router_mounted(context: dict[str, Any]) -> None:
    """auth router 挂载激活（POST /api/v1/auth/login 可达）。"""
    paths = {getattr(route, "path", "") for route in context["app"].routes}
    assert "/api/v1/auth/login" in paths, "auth 路由族未挂载"


@then("审计路由族可达且前缀统一")
def verify_audit_router_mounted(context: dict[str, Any]) -> None:
    """audit router 挂载且前缀统一为 /api/v1/audit。"""
    paths = {getattr(route, "path", "") for route in context["app"].routes}
    assert any(p.startswith("/api/v1/audit") for p in paths), "audit 路由族前缀未统一 /api/v1/audit"


@then("爬虫路由族可达且端点已挂认证")
def verify_crawler_router_mounted(context: dict[str, Any]) -> None:
    """crawler router 挂载且 4 端点已挂认证（无 token 401 实证——单 loop 形态）。"""
    paths = {getattr(route, "path", "") for route in context["app"].routes}
    assert any(p.startswith("/api/v1/crawler") for p in paths), "crawler 路由族未挂载"
    context["_app"] = context["app"]
    _http(context, "POST", "/api/v1/crawler/tasks", json={"domains": ["example.com"]})
    assert context["status_code"] == 401, f"crawler 任务提交端点未挂认证（期望 401 实得 {context['status_code']}）"


@then("新增路由族文档工具规划检查点归档系统全部可达")
def verify_new_route_families_mounted(context: dict[str, Any]) -> None:
    """7-2 新增路由族（documents 扩展/tools 执行/plans/agents/checkpoints/archive query/system）可达。"""
    paths = {getattr(route, "path", "") for route in context["app"].routes}
    expected_fragments = (
        "/api/v1/documents/{document_id}/parse",
        "/api/v1/documents/{document_id}/versions",
        "/api/v1/tools/{slug}/execute",
        "/api/v1/tools/{slug}/schema",
        "/api/v1/agents/{agent_id}/run",
        "/api/v1/plans/generate",
        "/api/v1/plans/{plan_id}",
        "/api/v1/plans/{plan_id}/export",
        "/api/v1/plans/{plan_id}/trace",
        "/api/v1/checkpoints",
        "/api/v1/checkpoints/{plan_id}/{checkpoint_no}",
        "/api/v1/checkpoints/recover",
        "/api/v1/archive/query",
        "/api/v1/system/health",
    )
    for fragment in expected_fragments:
        assert fragment in paths, f"新增路由 {fragment} 不可达"


@when("请求系统存活探测端点且不携带令牌")
def request_health_no_token(context: dict[str, Any]) -> None:
    """GET /api/v1/system/health（认证豁免面）。"""
    resp = context["base_client"].get("/api/v1/system/health")
    context["status_code"] = resp.status_code
    context["response"] = resp.json()


@then("响应包含存活状态与版本号")
def verify_health_body(context: dict[str, Any]) -> None:
    """health 响应 {status: ok, version} 轻量形态。"""
    assert context["status_code"] == 200
    assert context["response"]["status"] == "ok"
    assert context["response"]["version"]


@when("请求系统指标端点且不携带令牌")
def request_metrics_no_token(context: dict[str, Any]) -> None:
    """GET /api/v1/system/metrics（既有形态豁免认证——Prometheus 抓取形态）。"""
    from src.domain.ports.resolver import get_resolver
    from src.interfaces.api.monitoring import create_metrics_router

    app = _base_app()
    app.include_router(
        create_metrics_router(metrics_port=get_resolver().resolve("metrics")),
        prefix="/api/v1/system",
    )
    resp = TestClient(app).get("/api/v1/system/metrics")
    context["status_code"] = resp.status_code
    context["metrics_text"] = resp.text


@then("响应为指标文本格式")
def verify_metrics_prometheus_format(context: dict[str, Any]) -> None:
    """metrics 响应为 Prometheus 文本格式（collect 真实采集）。"""
    assert context["status_code"] == 200
    assert "# HELP" in context["metrics_text"] or "# TYPE" in context["metrics_text"], "非 Prometheus 文本格式"


# ===================================================================
# AC-2 Steps（真实服务端到端）
# ===================================================================


@given("真实文档服务可用并且租户 A 已上传文档")
def real_document_service_tenant_a_uploaded(context: dict[str, Any]) -> None:
    """真实服务探活 + 租户 A 真实上传链（upload_batch+metadata 三字段——R3-8 given 形态，
    集成实测口径）+ create_app 全量装配 + login 令牌。"""
    _require_services(context)
    _real_app(context)
    context["auth"] = _login_headers(context)
    context["document_id"] = context["_loop"].run_until_complete(_upload_document_real(context, context["tenant_a"]))


@given("真实文档服务可用并且目标文档不存在")
def real_document_service_target_missing(context: dict[str, Any]) -> None:
    """真实服务探活 + 不存在文档 UUID（404 前置查询锚定）。"""
    _require_services(context)
    _real_app(context)
    context["auth"] = _login_headers(context)
    context["document_id"] = str(uuid_module.uuid4())


@when("租户 A 请求解析该文档")
def tenant_a_parse_document(context: dict[str, Any]) -> None:
    """POST /api/v1/documents/{id}/parse（X-Tenant-ID 透传+认证头）。"""
    _http(
        context,
        "POST",
        f"/api/v1/documents/{context['document_id']}/parse",
        headers={"X-Tenant-ID": context["tenant_a"], **context["auth"]},
    )


@then("响应包含解析完成状态与文档标识")
def verify_parse_completed(context: dict[str, Any]) -> None:
    """parse_status=completed 判别锚（7-1 CR6-1 先例——miss 形态合成 FAILED 的判别）。"""
    assert context["status_code"] == 200
    assert context["response"]["parse_status"] == "completed", f"解析状态 {context['response']['parse_status']} 非 completed"
    assert context["response"]["document_id"] == context["document_id"], "解析响应的文档标识须为请求解析的文档"


@then("响应不包含向量字段")
def verify_no_embedding_field(context: dict[str, Any]) -> None:
    """Document.embedding 响应剔除（R6 序列化注记）。"""
    assert "embedding" not in context["response"], "响应不应包含 embedding 向量字段"


@when("租户 A 请求查询该文档版本列表")
def tenant_a_list_versions(context: dict[str, Any]) -> None:
    """GET /api/v1/documents/{id}/versions。"""
    _http(
        context,
        "GET",
        f"/api/v1/documents/{context['document_id']}/versions",
        headers={"X-Tenant-ID": context["tenant_a"], **context["auth"]},
    )


@when("租户 B 请求查询该文档版本列表")
def tenant_b_list_versions(context: dict[str, Any]) -> None:
    """租户 B 查询租户 A 文档（跨租户 find miss → 404）。"""
    _http(
        context,
        "GET",
        f"/api/v1/documents/{context['document_id']}/versions",
        headers={"X-Tenant-ID": context["tenant_b"], **context["auth"]},
    )


@then("响应包含版本记录列表且新上传文档暂无版本")
def verify_versions_list(context: dict[str, Any]) -> None:
    """版本列表：恰为空列表——list_versions 只查版本快照行，上传链不建快照（空列表为
    真实行为；非空分支须经快照创建面构造，不在本场景范围）。"""
    assert context["status_code"] == 200
    assert context["response"] == [], f"仅上传的文档不应有版本快照: {context['response']}"


@given("真实规划快照数据已就绪")
def real_plan_snapshot_ready(context: dict[str, Any]) -> None:
    """真实服务探活 + plan 域快照族直构（R3-3：blm-planning 快照直构绕开 LLM
    依赖链——status 消费面真实数据；trace/archive query 空态真实读面）。"""
    _require_services(context)
    _real_app(context)
    context["auth"] = _login_headers(context)
    context["plan_id"] = str(uuid_module.uuid4())
    _register_plan_cleanup(context, context["plan_id"])

    def _seed() -> None:
        async def _do() -> None:
            from src.application.ports.blm_planning import BLM_PLANNING_SESSION_PREFIX
            from src.domain.entities.checkpoint_snapshot import CheckpointSnapshot
            from src.domain.ports.resolver import resolve

            session_id = f"{BLM_PLANNING_SESSION_PREFIX}{context['plan_id']}"
            snapshot = CheckpointSnapshot(
                session_id=session_id,
                stage_id="market_insight",
                state_version=1,
                state_data={
                    "plan_id": context["plan_id"],
                    "phase": "market_insight",
                    "current_step": "trend_analysis",
                    "completed_steps": 1,
                    "timeline": [],
                },
            )
            await resolve("snapshot_repository").save(snapshot)

            # export 数据前置：思维链归档行直构（490 守卫——chain total==0 则
            # ReportGenerationError；json_chain_of_thought 验收先例同款链路）
            from src.application.ports.chain_of_thought_archive import StepChainMaterial
            from src.application.services.chain_of_thought_archive_service import (
                ChainOfThoughtArchiveService,
            )
            from src.application.services.strategic_archive_service import StrategicArchiveService
            from src.infrastructure.storage.postgresql.session_context import session_context

            archive_service = StrategicArchiveService(
                archive_repo=resolve("archive_repository"),
                embedding_service=None,
                vector_storage=None,
                object_storage=resolve("l4_object"),
                graph_storage=None,
                event_publisher=None,
                staleness_service=None,
            )
            chain_service = ChainOfThoughtArchiveService(
                archive_service=archive_service,
                object_storage=resolve("l4_object"),
            )
            material = StepChainMaterial(
                stage="market_insight_trend",
                display_name="看趋势",
                role_prefix="以 CEO 宏观趋势判断与 CTO 技术趋势分析的双重视角",
                task="验收归档直构",
                evidence_count=1,
                tool_slug="PESTEL 分析",
                evidence_refs=(f"chunk-{context['plan_id'][:8]}-001",),
                summary="市场洞察产物:trend（验收直构）",
                findings_count=2,
                degraded=False,
                degrade_reason="",
                payload={
                    "summary": "市场洞察产物:trend（验收直构）",
                    "findings": ["发现一：政策与技术双趋势信号明确", "发现二：情景分化风险上升"],
                },
                structured_ok=True,
            )
            async with session_context(resolve("session_factory")):
                record = await chain_service.compose_and_archive_step_chain(
                    plan_id=uuid_module.UUID(context["plan_id"]),
                    stage=material.stage,
                    material=material,
                )
            assert record is not None and record.archived, "归档行直构失败（export 前置缺失）"

        context["_loop"].run_until_complete(_do())

    _seed()
    from src.application.ports.blm_planning import BLM_PLANNING_SESSION_PREFIX

    _register_snapshot_cleanup(context, [f"{BLM_PLANNING_SESSION_PREFIX}{context['plan_id']}"])
    # 归档直构已确认落库（行 + WORM 对象）——武装清理活性下限（直构不带向量/图面：embedding/graph 注入为 None）
    _expect_plan_side_effects(context, context["plan_id"], archives=1, objects=1)


@when("请求规划溯源树端点")
def request_plan_trace(context: dict[str, Any]) -> None:
    """GET /api/v1/plans/{plan_id}/trace（plan 域溯源树——OD-10）。"""
    _http(context, "GET", f"/api/v1/plans/{context['plan_id']}/trace", headers=context["auth"])


@then("响应包含规划标识与溯源树视图")
def verify_trace_tree(context: dict[str, Any]) -> None:
    """溯源树视图：seed 恰 1 条归档行 → 计数单源 1/1、构建非降级；三层节点逐键回读
    （结论层 plan 锚与阶段数／分析层 seed 阶段材料／证据层合成引用的 point_missing 与阶段上卷）
    ——原仅断键存在与根节点非空，树内容错位亦绿。"""
    assert context["status_code"] == 200
    assert context["response"]["plan_id"] == context["plan_id"]
    assert context["response"]["total_archives"] == 1, context["response"]
    assert context["response"]["adopted_archives"] == 1, context["response"]
    assert context["response"]["build_degraded"] is False
    root = context["response"]["root"]
    assert root is not None, "seed 归档行在场时溯源树不应为空"
    # 结论层：plan 锚、固定标题、分析层节点数（seed 恰 1 个阶段）；synthesis 行未直构 → summary 为空
    assert root["plan_id"] == context["plan_id"], root
    assert root["title"] == "BLM 战略规划溯源", root
    assert root["summary"] == "", root
    assert root["stage_count"] == 1, root
    # 分析层：seed 直构的阶段材料逐键回读
    stage = root["children"][0]
    assert stage["stage"] == "market_insight_trend", stage
    assert stage["display_name"] == "看趋势", stage
    assert stage["summary"] == "市场洞察产物:trend（验收直构）", stage
    assert stage["degraded"] is False, stage
    assert stage["tools_used"] == ["PESTEL 分析"], stage
    assert stage["evidence_count"] == 1, stage
    assert stage["reflection_excerpt"] == "步骤产出: 市场洞察产物:trend（验收直构）；要点 2 项；流程正常", stage
    # 证据层：合成证据引用无向量点 → point_missing，并使该阶段上卷进顶层 degraded_stages
    # （与 build_degraded=False 分立——「拿不到数据」与「数据自身不完整」是两个信号）
    assert [chunk["chunk_id"] for chunk in stage["children"]] == [f"chunk-{context['plan_id'][:8]}-001"], stage
    assert stage["children"][0]["status"] == "point_missing", stage
    assert context["response"]["degraded_stages"] == ["market_insight_trend"], context["response"]


@when("请求已知工具的 Schema 查询端点")
def request_tool_schema(context: dict[str, Any]) -> None:
    """GET /api/v1/tools/{slug}/schema（slug 走 SLUG_TO_TOOL_ID SSOT 链——真实 registry）。"""
    _require_services(context)
    _real_app(context)
    context["auth"] = _login_headers(context)
    from src.application.skills.skill_manifest import SLUG_TO_TOOL_ID

    context["slug"] = sorted(SLUG_TO_TOOL_ID)[0]
    _http(context, "GET", f"/api/v1/tools/{context['slug']}/schema", headers=context["auth"])


@then("响应包含工具标识与输入示例")
def verify_tool_schema(context: dict[str, Any]) -> None:
    """schema：slug 回显、tool_id 经 SLUG_TO_TOOL_ID SSOT 链解析、input_examples 非空
    （ansoff-matrix 的 SKILL.md frontmatter 含示例——skill_loader 通路真实读面）。"""
    from src.application.skills.skill_manifest import SLUG_TO_TOOL_ID

    slug = context["slug"]
    assert context["status_code"] == 200
    assert context["response"]["slug"] == slug
    assert context["response"]["tool_id"] == str(SLUG_TO_TOOL_ID[slug]), "tool_id 须由 slug 经 SSOT 链解析"
    assert isinstance(context["response"]["input_examples"], list) and context["response"]["input_examples"], (
        "SKILL.md 含 input_examples 时 schema 响应不得为空"
    )


@given("工具执行不依赖大模型或测试环境具备大模型密钥")
def tool_exec_llm_gate(context: dict[str, Any]) -> None:
    """LLM 边界形态分支：默认注入确定性 Fake LLM+Sandbox 替身（6-x _make_fake_llm
    先例共享化——工具执行编排链确定性真跑）；SISYS_REAL_LLM_E2E=1 时走真实
    LLM 门控路径（独立 lane——快模型部署验证）。"""
    if not os.getenv("SISYS_REAL_LLM_E2E"):
        from tests.fakes.llm_stub import inject_deterministic_llm

        inject_deterministic_llm()
        return
    _skip_without_llm("LLM API Key 未配置——工具执行链依赖 LLM")


@when("请求该工具的执行端点")
def request_tool_execute(context: dict[str, Any]) -> None:
    """POST /api/v1/tools/{slug}/execute（ToolCall+ExecutionContext 透传——真实执行
    服务；240s 超时保护——思考模型 SOP 执行链慢环境确定性让路）。"""
    _http(
        context,
        "POST",
        f"/api/v1/tools/{context['slug']}/execute",
        json={"input_data": {"query": "REST API acceptance tool exec"}},
        headers=context["auth"],
        timeout=240.0,
    )


@then("响应包含工具标识与执行状态")
def verify_tool_execute(context: dict[str, Any]) -> None:
    """ToolResult 序列化：tool_id 经 SSOT 链解析、状态 success（引擎成功路径恒 SUCCESS，
    失败即抛非 200——原仅断真值，failed/invalid 亦过）。"""
    from src.application.skills.skill_manifest import SLUG_TO_TOOL_ID

    assert context["status_code"] == 200
    assert context["response"]["tool_id"] == str(SLUG_TO_TOOL_ID[context["slug"]])
    assert context["response"]["status"] == "success", context["response"]
    assert context["response"]["validation_violations"] == []
    assert context["response"]["retry_count"] == 0
    # 工具执行已确认成功——teardown 时记录器须捕获到该执行行（包装未生效即报错，不静默泄漏）
    context["_tool_execution_expect_min"] = 1


@given("真实 Agent 服务可用并且测试环境具备大模型密钥")
def real_agent_service_llm_ready(context: dict[str, Any]) -> None:
    """Agent 面前置：服务探活+agent 直构；LLM 边界形态分支——默认确定性
    Fake LLM（六阶段编排全链真跑），SISYS_REAL_LLM_E2E=1 走真实门控 lane。"""
    _require_services(context)
    if not os.getenv("SISYS_REAL_LLM_E2E"):
        from tests.fakes.llm_stub import inject_deterministic_llm

        inject_deterministic_llm()
    else:
        _skip_without_llm("LLM API Key 未配置——agent run/plan generate 依赖 LLM")
    _real_app(context)
    context["auth"] = _login_headers(context)

    async def _create_agent() -> str:
        from src.domain.entities.agent import Agent, AgentRole
        from src.domain.events.enums import IsolationLevel
        from src.domain.ports.resolver import resolve

        agent = Agent(agent_id=uuid_module.uuid4(), role=AgentRole.CEO, name="rest-acceptance-agent")
        await resolve("agent_repository").save(agent, ttl=3600)
        await resolve("isolation_management_service").initialize_agent_isolation(
            agent.agent_id, IsolationLevel.L4_HARD, ttl_seconds=3600
        )
        return str(agent.agent_id)

    context["agent_id"] = context["_loop"].run_until_complete(_create_agent())
    _register_agent_cleanup(context, context["agent_id"])


@given("应用装配后工具目录已满额装载")
def tool_catalog_loaded_after_assembly(context: dict[str, Any]) -> None:
    """装配期装载前置断言：REST 进程 create_app 后、未访问任何工具端点时共享工具目录已满额
    （场景 setup 已清空 resolver 缓存——每场景从空目录开始，本断言仅对装配期装载成立；
    目录为空时 plan generate 工具步静默降级而 HTTP 仍 200、agent run 含工具步 404）."""
    from src.domain.entities.strategic_tool_catalog import TOOL_CATALOG
    from src.domain.ports.resolver import resolve

    loaded = resolve("tool_registry_service").tool_count()
    assert loaded == len(TOOL_CATALOG), (
        f"REST 进程装配后工具目录未装载（{loaded}/{len(TOOL_CATALOG)}）——未访问工具端点即规划生成将静默降级"
    )


@when("请求 Agent 运行端点")
def request_agent_run(context: dict[str, Any]) -> None:
    """POST /api/v1/agents/{agent_id}/run（agent_id UUID path 参数——OD-1；
    400s 超时保护——六阶段 LLM 真实链慢环境确定性让路；
    302 超时 500 形态 skip——8s/阶段性能契约[5-3 DC-7/DC-8]与思考模型不兼容）。"""
    _http(
        context,
        "POST",
        f"/api/v1/agents/{context['agent_id']}/run",
        json={"task": "REST API acceptance agent run"},
        headers=context["auth"],
        timeout=400.0,
    )
    if context["status_code"] == 500 and os.getenv("SISYS_REAL_LLM_E2E"):
        # 让路仅限真实 LLM 车道（8s/阶段性能契约与思考模型不兼容）——Fake 车道 500 即缺陷
        code = str(context["response"].get("error", {}).get("code", ""))
        if code in ("EXCEPTION_302", "EXCEPTION_444"):
            pytest.skip("LLM 请求超时（444/302）——agent 工作流 8s/阶段性能契约（5-3 DC-7/DC-8）与思考模型不兼容")


@then("响应包含工作流状态")
def verify_agent_run(context: dict[str, Any]) -> None:
    """AgentWorkflowResult 元数据子集（workflow_status）.

    确定性 Fake 车道断言终态 completed（替身链验证必过——failed 即缺陷，仅断言真值
    会让失败终态恒绿）；真实 LLM 车道失败可能源于模型，维持字段存在性断言。
    """
    assert context["status_code"] == 200
    status = context["response"]["workflow_status"]
    assert status
    if not os.getenv("SISYS_REAL_LLM_E2E"):
        assert status == "completed", f"Fake 车道 agent 工作流终态应为 completed，实得 {status!r}"


@when("请求规划生成端点")
def request_plan_generate(context: dict[str, Any]) -> None:
    """POST /api/v1/plans/generate（agent_id/task/plan_id? 三参数——plan_id 为 str；
    600s 超时保护——BLM 八步真实链慢环境确定性让路）。"""
    context["plan_id"] = str(uuid_module.uuid4())
    _register_plan_cleanup(context, context["plan_id"])
    _http(
        context,
        "POST",
        "/api/v1/plans/generate",
        json={
            "agent_id": context["agent_id"],
            "task": "REST API acceptance plan generate",
            "plan_id": context["plan_id"],
        },
        headers=context["auth"],
        timeout=600.0,
    )


@then("响应包含规划标识")
def verify_plan_generate(context: dict[str, Any]) -> None:
    """BlmPlanningResult 元数据子集：plan_id 回显请求锚、agent_id 回显执行 Agent
    （degraded_steps 不在此断言——与检索可用性耦合，由后续「无工具未注册降级」原因锁承载）。"""
    assert context["status_code"] == 200
    assert context["response"]["plan_id"] == context["plan_id"], "生成结果须回显请求指定的 plan_id"
    assert context["response"]["agent_id"] == context["agent_id"]
    # 生成链已确认跑通——BLM 规划快照键必然写入，武装清理活性下限
    _expect_plan_side_effects(context, context["plan_id"], snapshots=1)


@then("规划生成全程无工具未注册降级")
def verify_plan_generate_no_unregistered_tool(context: dict[str, Any], caplog: pytest.LogCaptureFixture) -> None:
    """工具面原因锁（环境无关）：规划生成全程不得出现「工具未注册（380）」告警——
    该告警是进程内工具目录未装载的直接信号。不以 degraded_steps 判别：检索连接
    失败同样记降级，会与测试环境的检索可用性耦合而误红。

    消息经 %s 惰性格式化，须用 getMessage() 取终值。
    """
    unregistered = [record.getMessage() for record in caplog.records if "未注册（380" in record.getMessage()]
    assert not unregistered, f"规划生成出现工具未注册降级（进程内工具目录未装载）: {unregistered}"


@when("请求规划状态查询端点")
def request_plan_status(context: dict[str, Any]) -> None:
    """GET /api/v1/plans/{plan_id}（6.1-DF5 首激活）。"""
    _http(context, "GET", f"/api/v1/plans/{context['plan_id']}", headers=context["auth"])


@then("响应包含规划标识与阶段进度")
def verify_plan_status(context: dict[str, Any]) -> None:
    """BlmPlanningStatus 视图：seed 快照直构的进度逐键回读（1/8、阶段与当前步、
    零降级、空时间线——原仅断键存在）。"""
    assert context["status_code"] == 200
    assert context["response"]["plan_id"] == context["plan_id"]
    assert context["response"]["completed_steps"] == 1
    assert context["response"]["total_steps"] == 8
    assert context["response"]["phase"] == "market_insight"
    assert context["response"]["current_step"] == "trend_analysis"
    assert context["response"]["degraded_steps"] == []
    assert context["response"]["timeline"] == []


@when("请求报告导出端点且格式为 markdown")
def request_plan_export_markdown(context: dict[str, Any]) -> None:
    """POST /api/v1/plans/{plan_id}/export?format=markdown（6.5a-DF1 清偿）。"""
    _http(
        context,
        "POST",
        f"/api/v1/plans/{context['plan_id']}/export?format=markdown",
        headers=context["auth"],
    )


@then("响应包含报告标识与逻辑路径")
def verify_plan_export(context: dict[str, Any]) -> None:
    """StrategicReport 元数据 JSON：markdown 类型、plan 锚回显、L0 逻辑路径形态
    `reports/{plan_id}_{YYYYmmddHHMMSS}.md`、章节计数（11 = gap 4 + 六子 6 + 综合 1；
    seed 仅 1 条归档行 → 10 节内容缺失）。"""
    import re

    plan_id = context["plan_id"]
    assert context["status_code"] == 200
    assert context["response"]["report_id"]
    assert context["response"]["plan_id"] == plan_id
    assert context["response"]["report_type"] == "markdown"
    assert re.fullmatch(rf"reports/{re.escape(plan_id)}_\d{{14}}\.md", context["response"]["file_path"]), context["response"][
        "file_path"
    ]
    assert context["response"]["section_count"] == 11, context["response"]
    assert context["response"]["degraded_section_count"] == 10, context["response"]
    # 报告已确认生成（行 + L0 文件）——武装清理活性下限
    _expect_plan_side_effects(context, plan_id, reports=1)


@given("真实 Checkpoint 快照数据已就绪")
def real_checkpoint_snapshot_ready(context: dict[str, Any]) -> None:
    """真实服务探活 + checkpoint 快照直构（R3-1 勘正口径——绕开 LLM 依赖链；
    checksum 显式封印——484 完整性守卫要求，集成实测口径）。"""
    _require_services(context)
    _real_app(context)
    context["auth"] = _login_headers(context)
    context["plan_id"] = str(uuid_module.uuid4())
    _register_plan_cleanup(context, context["plan_id"])  # CheckpointRecovered 事件行按 plan_id 载荷清理

    context["cp1_snapshot_id"] = context["_loop"].run_until_complete(_seed_checkpoint(context, context["plan_id"], "CP-1"))
    context["checkpoint_no"] = "CP-1"


async def _seed_checkpoint(context: dict[str, Any], plan_id: str, checkpoint_no: str) -> str:
    """直构一枚 checkpoint 快照并登记键清理（checksum 显式封印——484 完整性守卫要求）.

    Returns:
        快照标识（恢复预览视图 snapshot_id 的期望锚）
    """
    from dataclasses import replace

    from src.application.ports.checkpoint import CHECKPOINT_SESSION_PREFIX
    from src.domain.entities.checkpoint_snapshot import CheckpointSnapshot
    from src.domain.ports.resolver import resolve

    session_id = f"{CHECKPOINT_SESSION_PREFIX}{plan_id}:{checkpoint_no}"
    snapshot = CheckpointSnapshot(
        session_id=session_id,
        stage_id="market_insight",
        state_version=1,
        state_data={"phase": "market_insight", "summary": "验收直构快照"},
        checkpoint_no=checkpoint_no,
        persistent_note_ref=str(uuid_module.uuid4()),
    )
    snapshot = replace(snapshot, checksum=snapshot.calculate_checksum())
    await resolve("snapshot_repository").save(snapshot)
    _register_snapshot_cleanup(context, [session_id])
    return str(snapshot.snapshot_id)


@given("真实 Checkpoint 快照数据已就绪且存在两个后续检查点")
def real_checkpoint_snapshot_with_two_successors(context: dict[str, Any]) -> None:
    """恢复场景前置：CP-1 之外再直构 CP-2/CP-3——两个后续检查点使命中建议模式 REPLAY
    （阈值 2；仅补一个时建议 OVERRIDE、恢复后标记 pending_sync 而非「作废」）。"""
    real_checkpoint_snapshot_ready(context)
    for checkpoint_no in ("CP-2", "CP-3"):
        context["_loop"].run_until_complete(_seed_checkpoint(context, context["plan_id"], checkpoint_no))


@when("请求该规划的 Checkpoint 列表端点")
def request_checkpoint_list(context: dict[str, Any]) -> None:
    """GET /api/v1/checkpoints?plan_id={uuid}。"""
    _http(
        context,
        "GET",
        "/api/v1/checkpoints",
        params={"plan_id": context["plan_id"]},
        headers=context["auth"],
    )


@then("响应包含 Checkpoint 摘要列表")
def verify_checkpoint_list(context: dict[str, Any]) -> None:
    """CheckpointSummaryView 列表：恰 1 条直构 CP-1，摘要键逐键回读（无恢复记录 → in_sync；
    原仅断 len>=1）。"""
    assert context["status_code"] == 200
    assert len(context["response"]) == 1, context["response"]
    summary = context["response"][0]
    assert summary["checkpoint_no"] == "CP-1"
    assert summary["stage_id"] == "market_insight"
    assert summary["state_version"] == 1
    assert summary["summary"] == "验收直构快照"
    assert summary["completed"] is False
    assert summary["sync_status"] == "in_sync", summary


@when("请求该规划的 Checkpoint 详情端点")
def request_checkpoint_detail(context: dict[str, Any]) -> None:
    """GET /api/v1/checkpoints/{plan_id}/{checkpoint_no}（复合定位——OD-16）。"""
    _http(
        context,
        "GET",
        f"/api/v1/checkpoints/{context['plan_id']}/{context['checkpoint_no']}",
        headers=context["auth"],
    )


@then("响应包含 Checkpoint 编号与恢复预览视图")
def verify_checkpoint_detail(context: dict[str, Any]) -> None:
    """CheckpointRecoveryView：编号、快照 id、版本、预览状态数据逐键回读；仅 CP-1 时
    无后续检查点（空清单）、建议模式 override（阈值 2 之前推荐覆盖）。"""
    view = context["response"]
    assert context["status_code"] == 200
    assert view["checkpoint_no"] == "CP-1"
    assert view["snapshot_id"] == context["cp1_snapshot_id"]
    assert view["state_version"] == 1
    assert view["state_data"] == {"phase": "market_insight", "summary": "验收直构快照"}
    assert view["subsequent_checkpoints"] == []
    assert view["recommended_mode"] == "override"
    assert view["correction_history"] == []


@then("响应包含 Checkpoint 编号与两个后续检查点且推荐模式为重放")
def verify_checkpoint_detail_two_successors(context: dict[str, Any]) -> None:
    """恢复前预览：后续清单恰为 [CP-2, CP-3]、建议模式 REPLAY（后续检查点 ≥2 强制重放）。"""
    view = context["response"]
    assert context["status_code"] == 200
    assert view["checkpoint_no"] == "CP-1"
    assert view["subsequent_checkpoints"] == ["CP-2", "CP-3"], view
    assert view["recommended_mode"] == "replay", view


@then("两个后续检查点被标记为作废")
def verify_recovery_marks_invalidated(context: dict[str, Any]) -> None:
    """恢复结果：REPLAY 模式、两个后续检查点全数作废、无修正、快照版本不变。"""
    outcome = context["response"]
    assert outcome["recovery_mode"] == "replay", outcome
    assert outcome["affected_checkpoints"] == ["CP-2", "CP-3"], outcome
    assert outcome["marked_checkpoints"] == ["CP-2", "CP-3"], outcome
    assert outcome["corrected"] is False
    assert outcome["new_state_version"] == 1


@then("列表显示后续检查点已作废")
def verify_list_after_recovery(context: dict[str, Any]) -> None:
    """恢复后 list 复核：恢复点仍 in_sync、两个后续检查点 invalidated
    （恢复记录 invalidated 清单命中制——原仅断 200）。"""
    assert context["status_code"] == 200
    observed = [(item["checkpoint_no"], item["sync_status"]) for item in context["response"]]
    assert observed == [("CP-1", "in_sync"), ("CP-2", "invalidated"), ("CP-3", "invalidated")], observed


def _load_recovery_record(context: dict[str, Any], session_id: str) -> Any:
    """直读恢复记录（快照仓储——恢复的审计真相源）。"""
    from src.domain.ports.resolver import resolve

    return context["_loop"].run_until_complete(resolve("snapshot_repository").load(session_id))


@when("请求 Checkpoint 恢复端点且请求体声明他人为确认人")
def request_checkpoint_recover_with_forged_confirmer(context: dict[str, Any]) -> None:
    """伪造确认人请求（请求体携带 confirmed_by）——审计确认人不可由请求体声明。"""
    _http(
        context,
        "POST",
        "/api/v1/checkpoints/recover",
        json={
            "plan_id": context["plan_id"],
            "checkpoint_no": context["checkpoint_no"],
            "confirmed_by": "伪造的审批人",
        },
        headers=context["auth"],
    )


@then("伪造请求被拒绝且未产生恢复记录")
def verify_forged_recover_rejected(context: dict[str, Any]) -> None:
    """400+EXCEPTION_201（未知字段拒绝）且恢复记录未落库（零副作用——修复前确认人可被
    写成任意名字并落入恢复记录这一审计真相源）。"""
    from src.application.ports.checkpoint import CHECKPOINT_RECOVERY_SESSION_PREFIX

    assert context["status_code"] == 400, f"伪造确认人应被拒绝，实得 {context['status_code']}"
    assert context["response"]["error"]["code"] == "EXCEPTION_201"
    record = _load_recovery_record(context, f"{CHECKPOINT_RECOVERY_SESSION_PREFIX}{context['plan_id']}")
    assert record is None, f"伪造请求不应产生恢复记录，实得 {record}"


@when("请求 Checkpoint 恢复端点且确认人为认证用户")
def request_checkpoint_recover(context: dict[str, Any]) -> None:
    """POST /api/v1/checkpoints/recover（created_via=api+confirmed_by 恒取认证用户）。"""
    from src.application.ports.checkpoint import CHECKPOINT_RECOVERY_SESSION_PREFIX

    _http(
        context,
        "POST",
        "/api/v1/checkpoints/recover",
        json={"plan_id": context["plan_id"], "checkpoint_no": context["checkpoint_no"]},
        headers=context["auth"],
    )
    _register_snapshot_cleanup(context, [f"{CHECKPOINT_RECOVERY_SESSION_PREFIX}{context['plan_id']}"])


@then("响应包含恢复结果与新模式版本")
def verify_checkpoint_recover(context: dict[str, Any]) -> None:
    """CheckpointRecoveryOutcome（checkpoint_no+new_state_version）。"""
    assert context["status_code"] == 200
    assert context["response"]["checkpoint_no"]
    assert "new_state_version" in context["response"]


@then("恢复记录创建来源为 api")
def verify_created_via_api(context: dict[str, Any]) -> None:
    """恢复记录已创建且 created_via=api（直读恢复记录——审计真相源精确断言；
    调用契约级断言由路由单测承载）。"""
    assert context["response"]["recovery_record_session_id"], "恢复记录未创建（recovery_record_session_id 空）"
    record = _load_recovery_record(context, context["response"]["recovery_record_session_id"])
    assert record is not None, "恢复记录未落库"
    created_via = record.state_data.get("created_via")
    assert created_via == "api", f"恢复记录 created_via 应为 api，实得 {created_via!r}"


@then("恢复记录确认人为认证用户")
def verify_recovery_record_confirmed_by(context: dict[str, Any]) -> None:
    """恢复记录 confirmed_by == 登录用户名（认证主体——请求面不可指定）。"""
    record = _load_recovery_record(context, context["response"]["recovery_record_session_id"])
    assert record is not None, "恢复记录未落库"
    confirmed_by = record.state_data.get("confirmed_by")
    assert confirmed_by == context["test_username"], (
        f"恢复记录确认人应为认证用户 {context['test_username']!r}，实得 {confirmed_by!r}"
    )


@when("再次请求该规划的 Checkpoint 列表端点")
def request_checkpoint_list_again(context: dict[str, Any]) -> None:
    """recover 后 checkpoint list 复核（R3-9 建议注记）。"""
    _http(
        context,
        "GET",
        "/api/v1/checkpoints",
        params={"plan_id": context["plan_id"]},
        headers=context["auth"],
    )


@when("请求归档链路追溯端点")
def request_archive_query(context: dict[str, Any]) -> None:
    """GET /api/v1/archive/query?plan_id={uuid}（blm_chain_trace 消费面）。"""
    _http(
        context,
        "GET",
        "/api/v1/archive/query",
        params={"plan_id": context["plan_id"]},
        headers=context["auth"],
    )


@then("响应包含规划标识与链路记录总数")
def verify_archive_query(context: dict[str, Any]) -> None:
    """ChainOfThoughtTraceView：seed 恰 1 条思维链归档行 → 计数 1/1，记录内容逐键回读
    （阶段、链路输入/反思/工具、终答 JSON 的摘要与要点数；未带 include_blob 不回传对象内容）。"""
    import json

    assert context["status_code"] == 200
    assert context["response"]["plan_id"] == context["plan_id"]
    assert context["response"]["total"] == 1, context["response"]
    assert context["response"]["archived_count"] == 1, context["response"]
    record = context["response"]["records"][0]
    assert record["stage"] == "market_insight_trend", record
    assert record["degraded"] is False, record
    assert record["archive_id"], record
    assert record["blob_content"] is None, record  # 未带 include_blob——不回传归档对象内容
    chain = record["chain"]
    assert chain["tools_used"] == ["PESTEL 分析"], chain
    assert chain["reflection"] == "步骤产出: 市场洞察产物:trend（验收直构）；要点 2 项；流程正常", chain
    assert "检索证据 1 条" in chain["input_summary"], chain
    final_answer = json.loads(chain["final_answer"])
    assert final_answer["summary"] == "市场洞察产物:trend（验收直构）", final_answer
    assert len(final_answer["findings"]) == 2, final_answer


# ===================================================================
# AC-3 Steps（认证契约）
# ===================================================================


@when("请求受保护端点且不携带令牌")
def request_protected_no_token(context: dict[str, Any]) -> None:
    """无 token → 401（受保护端点=documents parse——零参装配走 lazy fallback 真实认证）."""
    app = _base_app()
    from src.interfaces.api.documents import create_documents_router

    app.include_router(create_documents_router())
    context["_app"] = app
    _http(
        context,
        "POST",
        f"/api/v1/documents/{uuid_module.uuid4()}/parse",
        headers={"X-Tenant-ID": context["tenant_a"]},
    )


@then("响应包含认证质询头")
def verify_www_authenticate_header(context: dict[str, Any]) -> None:
    """401 + WWW-Authenticate 头（ExceptionHandlers :453-454 统一附加）。"""
    assert context["status_code"] == 401
    assert "www-authenticate" in {k.lower() for k in context["response_headers"]}


@when("请求受保护端点且携带伪造令牌")
def request_protected_forged_token(context: dict[str, Any]) -> None:
    """伪造 token → 401（verify_token 失败→AuthenticationError——零参装配真实认证链）。"""
    app = _base_app()
    from src.interfaces.api.documents import create_documents_router

    app.include_router(create_documents_router())
    context["_app"] = app
    _http(
        context,
        "POST",
        f"/api/v1/documents/{uuid_module.uuid4()}/parse",
        headers={"X-Tenant-ID": context["tenant_a"], "Authorization": "Bearer forged-token-invalid"},
    )


@then("响应错误码为认证失败")
def verify_authentication_error_code(context: dict[str, Any]) -> None:
    """error.code == EXCEPTION_205 族（AuthenticationError）。"""
    code = context["response"]["error"]["code"]
    assert code == "EXCEPTION_205", f"认证失败错误码应为 EXCEPTION_205，实得 {code}"


@given("真实认证服务可用并且测试用户已创建")
def real_auth_service_test_user(context: dict[str, Any]) -> None:
    """真实 auth_service + 测试用户直创（UserModel+EncryptionService bcrypt——一次性用户名防锁定）。"""
    _require_services(context)
    _real_app(context)
    context["test_username"] = f"rest_acc_{uuid_module.uuid4().hex[:8]}"
    context["test_password"] = "Acceptance#2026"  # pragma: allowlist secret

    async def _create_user() -> None:
        from src.domain.ports.resolver import resolve
        from src.infrastructure.security.encryption_service import EncryptionService
        from src.infrastructure.storage.postgresql.models import UserModel

        session_factory = resolve("session_factory")
        user = UserModel(
            id=uuid_module.uuid4(),
            username=context["test_username"],
            email=f"{context['test_username']}@acceptance.local",
            hashed_password=EncryptionService().hash_password(context["test_password"]),
            is_active=True,
            is_locked=False,
        )
        async with session_factory() as session:
            session.add(user)
            await session.commit()

    context["_loop"].run_until_complete(_create_user())
    _register_user_cleanup(context, context["test_username"])


@when("使用测试用户凭证请求登录端点")
def request_login_with_credentials(context: dict[str, Any]) -> None:
    """POST /api/v1/auth/login（真实 auth_service 验证——JSON body）。"""
    _http(
        context,
        "POST",
        "/api/v1/auth/login",
        json={"username": context["test_username"], "password": context["test_password"]},
    )


@then("响应包含访问令牌")
def verify_access_token(context: dict[str, Any]) -> None:
    """AuthTokens（access_token）。"""
    assert context["status_code"] == 200
    assert context["response"]["access_token"]
    context["login_token"] = context["response"]["access_token"]


@when("携带该访问令牌请求受保护端点")
def request_protected_with_login_token(context: dict[str, Any]) -> None:
    """Bearer 真实 JWT 访问受保护端点（随机 UUID 文档——认证通过后由端点前置查询落 404）。"""
    context["login_probe_document_id"] = uuid_module.uuid4()
    _http(
        context,
        "GET",
        f"/api/v1/documents/{context['login_probe_document_id']}/versions",
        headers={"X-Tenant-ID": context["tenant_a"], "Authorization": f"Bearer {context['login_token']}"},
    )


@then("响应状态码为 404 且错误码为资源不存在")
def verify_login_token_authenticated(context: dict[str, Any]) -> None:
    """认证通过的证据：随机 UUID 文档的 404 只可能出自 handler 内的前置 find 查询
    （认证先于资源解析；500 等其它状态码＝认证链或序列化缺陷——原「不为 401」
    断言对 500 亦过）。"""
    assert context["status_code"] == 404, f"真实 JWT 应通过认证并落资源 404，实得 {context['status_code']}"
    assert context["response"]["error"]["code"] == "EXCEPTION_202"
    assert context["response"]["error"]["context"]["document_id"] == str(context["login_probe_document_id"])


# ===================================================================
# AC-4 Steps（统一错误响应契约）
# ===================================================================

# ---- 通用状态码断言（纯中文步骤文本——无 parsers.re 参数化，R6 要点④）----


@then("响应状态码为 200")
def verify_status_200(context: dict[str, Any]) -> None:
    """通用 200 断言。"""
    assert context["status_code"] == 200, f"期望 200 实得 {context['status_code']}"


@then("响应状态码为 400")
def verify_status_400(context: dict[str, Any]) -> None:
    """通用 400 断言（请求校验失败实测形态）。"""
    assert context["status_code"] == 400, f"期望 400 实得 {context['status_code']}"


@then("响应状态码为 401")
def verify_status_401(context: dict[str, Any]) -> None:
    """通用 401 断言。"""
    assert context["status_code"] == 401, f"期望 401 实得 {context['status_code']}"


@then("响应状态码为 404")
def verify_status_404(context: dict[str, Any]) -> None:
    """通用 404 断言。"""
    assert context["status_code"] == 404, f"期望 404 实得 {context['status_code']}"


@when("请求该文档的解析端点")
def request_target_document_parse(context: dict[str, Any]) -> None:
    """目标不存在文档的 parse 请求（带租户头——404 前置查询锚定路径）。"""
    _http(
        context,
        "POST",
        f"/api/v1/documents/{context['document_id']}/parse",
        headers={"X-Tenant-ID": context["tenant_a"], **context["auth"]},
    )


@when("请求文档解析端点且不携带令牌")
def request_parse_no_token(context: dict[str, Any]) -> None:
    """无 token 的 parse 请求（AC-4 场景 2 形态——记录响应头供双头断言；
    零参装配真实认证）。"""
    app = _base_app()
    from src.interfaces.api.documents import create_documents_router

    app.include_router(create_documents_router())
    context["_app"] = app
    _http(
        context,
        "POST",
        f"/api/v1/documents/{uuid_module.uuid4()}/parse",
        headers={"X-Tenant-ID": context["tenant_a"]},
    )


@then("响应体包含错误码错误消息与上下文三字段")
def verify_error_body_three_fields(context: dict[str, Any]) -> None:
    """响应体 {error: {code, message, context}, request_id}（实测锚定形态）。"""
    body = context["response"]
    assert "error" in body, "响应体缺 error 字段"
    for field in ("code", "message", "context"):
        assert field in body["error"], f"error 缺 {field} 字段"
    assert "request_id" in body, "响应体缺 request_id 字段"


@then("响应头包含错误码与请求标识")
def verify_error_headers(context: dict[str, Any]) -> None:
    """X-Error-Code + X-Request-ID 双头（middleware 回写）。"""
    headers = {k.lower() for k in context["response_headers"]}
    assert "x-error-code" in headers, "缺 X-Error-Code 头"
    assert "x-request-id" in headers, "缺 X-Request-ID 头"


@when("请求文档解析端点且缺失租户头")
def request_parse_missing_tenant_header(context: dict[str, Any]) -> None:
    """缺 X-Tenant-ID header → 请求校验失败（实测 400+EXCEPTION_201——断言实测锚定）。"""
    _http(
        context,
        "POST",
        f"/api/v1/documents/{uuid_module.uuid4()}/parse",
        headers=context["auth"],
    )


@then("响应体包含错误码字段")
def verify_error_code_field(context: dict[str, Any]) -> None:
    """校验失败响应体含 error.code（400 实测形态）。"""
    assert context["status_code"] == 400
    assert "code" in context["response"]["error"]


@given("并发双跑守卫已触发")
def concurrent_guard_armed(context: dict[str, Any]) -> None:
    """守卫前置铺垫（482 守卫在用例层——per-plan 锁+守卫双机制）；
    LLM 边界形态分支同款（Fake 默认/真实 lane 门控）。"""
    if not os.getenv("SISYS_REAL_LLM_E2E"):
        return
    _skip_without_llm("LLM API Key 未配置——并发双跑场景依赖真实 LLM 生成链")


def _concurrent_generate_requests(context: dict[str, Any], task: str) -> list[dict[str, Any]]:
    """同 plan_id 两并发 generate 请求（login+agent+isolation 直构）；
    LLM 边界形态分支：默认 Fake LLM（call_delay 撑开 A 持锁窗口——B 稳定
    落入锁等待后 482 守卫拒，「恰一 200 一 409」确定性全断言）；真实 lane 门控.

    Returns:
        两请求的观测列表 [{status_code, error_code}]——409 须携 EXCEPTION_482
        （区分锁+守卫与其它 409 来源）。
    """
    if not os.getenv("SISYS_REAL_LLM_E2E"):
        from tests.fakes.llm_stub import inject_deterministic_llm

        inject_deterministic_llm(call_delay_sec=0.3)
    else:
        _skip_without_llm("LLM API Key 未配置——并发双跑场景依赖真实 LLM 生成链")
    _real_app(context)
    auth = _login_headers(context)
    plan_id = str(uuid_module.uuid4())
    context["concurrent_plan_id"] = plan_id
    _register_plan_cleanup(context, plan_id)

    async def _prepare() -> str:
        from src.domain.entities.agent import Agent, AgentRole
        from src.domain.events.enums import IsolationLevel
        from src.domain.ports.resolver import resolve

        agent = Agent(agent_id=uuid_module.uuid4(), role=AgentRole.CEO, name="acc-concurrent-agent")
        await resolve("agent_repository").save(agent, ttl=3600)
        try:
            await resolve("isolation_management_service").initialize_agent_isolation(
                agent.agent_id, IsolationLevel.L4_HARD, ttl_seconds=3600
            )
        except Exception:
            await resolve("agent_repository").delete(agent.agent_id)  # 隔离初始化失败不留孤儿 agent 键
            raise
        return str(agent.agent_id)

    agent_id = context["_loop"].run_until_complete(_prepare())
    _register_agent_cleanup(context, agent_id)

    async def _gather() -> list[dict[str, Any]]:
        import asyncio as aio

        import httpx

        transport = httpx.ASGITransport(app=context["_app"])
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=300.0) as client:
            payload = {"agent_id": agent_id, "task": task, "plan_id": plan_id}

            async def _one() -> dict[str, Any]:
                resp = await client.post("/api/v1/plans/generate", json=payload, headers=auth)
                body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                return {"status_code": resp.status_code, "error_code": body.get("error", {}).get("code")}

            return list(await aio.gather(_one(), _one()))

    # 600s 超时保护（双跑=A 全程×B 阻塞串行——慢思考模型环境确定性让路）
    try:
        results: list[dict[str, Any]] = context["_loop"].run_until_complete(asyncio.wait_for(_gather(), 600.0))
    except asyncio.TimeoutError:
        if not os.getenv("SISYS_REAL_LLM_E2E"):
            raise  # Fake 车道超时＝挂起或缺陷，不得让路
        pytest.skip("并发双跑真实链超时（>600s——慢思考模型环境形态；快模型部署环境真跑）")
    return results


def _assert_exactly_one_success(context: dict[str, Any]) -> None:
    """两并发恰一 200 一 409：409 恰一个且携 EXCEPTION_482，另一请求 200.

    500 让路仅限真实 LLM 车道（思考模型 8s/步性能契约不兼容致全降级 481）——
    Fake 车道 500 即真实缺陷（CR1-01 修复前「200/500 恒绿或被 skip」的形态）。
    """
    results = context["concurrent_results"]
    statuses = [item["status_code"] for item in results]
    assert statuses.count(409) == 1, f"应有且仅有一个 409（锁+守卫生效）: {results}"
    conflict = next(item for item in results if item["status_code"] == 409)
    assert conflict["error_code"] == "EXCEPTION_482", f"409 须来自 482 并发守卫: {conflict}"
    other = next(item for item in results if item["status_code"] != 409)
    if other["status_code"] == 500 and os.getenv("SISYS_REAL_LLM_E2E"):
        pytest.skip("generate 全链 500（481 全降级——LLM 8s/步性能契约与思考模型不兼容）——真实 LLM 车道让路")
    assert other["status_code"] == 200, f"恰一成功断言失败: {results}"


@when("请求规划生成端点且使用同一规划标识并发两次")
def request_plan_generate_concurrent(context: dict[str, Any]) -> None:
    """同 plan_id 两并发 generate（AC-4 认证并发族形态）。"""
    context["concurrent_results"] = _concurrent_generate_requests(context, "concurrent-threads")


@then("恰有一个请求成功")
def verify_exactly_one_success(context: dict[str, Any]) -> None:
    """两并发恰一 200（500 让路仅真实 LLM 车道）。"""
    _assert_exactly_one_success(context)


@then("另一个请求响应状态码为 409")
def verify_other_is_409(context: dict[str, Any]) -> None:
    """另一请求 409 且错误码为 EXCEPTION_482（per-plan 锁释放后 482 守卫见已完成态）。"""
    conflicts = [item for item in context["concurrent_results"] if item["status_code"] == 409]
    assert len(conflicts) == 1, f"应恰有一个 409 冲突响应: {context['concurrent_results']}"
    assert conflicts[0]["error_code"] == "EXCEPTION_482", f"409 须来自 482 并发守卫: {conflicts[0]}"


# ===================================================================
# AC-5 Steps（租户契约）
# ===================================================================

# 租户 A/B 查询步骤复用 AC-2 的 tenant_a_list_versions / tenant_b_list_versions

# ===================================================================
# AC-7 Steps（per-plan 锁并发安全）
# ===================================================================


@given("真实规划服务可用")
def real_plan_service_available(context: dict[str, Any]) -> None:
    """真实规划服务探活（LLM 生成链）。"""
    _require_services(context)


@given("测试环境具备大模型密钥")
def llm_key_env_available(context: dict[str, Any]) -> None:
    """LLM 边界形态分支（AC-7 场景前置）：默认 Fake LLM（call_delay 撑开
    持锁窗口——恰一 409 确定性）；SISYS_REAL_LLM_E2E=1 真实门控 lane。"""
    if not os.getenv("SISYS_REAL_LLM_E2E"):
        from tests.fakes.llm_stub import inject_deterministic_llm

        inject_deterministic_llm(call_delay_sec=0.3)
        return
    _skip_without_llm("LLM API Key 未配置——并发双跑场景依赖真实 LLM 生成链")


@when("使用同一规划标识并发发起两次生成请求")
def concurrent_generate_same_plan(context: dict[str, Any]) -> None:
    """同 plan_id 两并发（asyncio.gather 形态——AC-7 时序注记；
    LLM 边界分支在 given/共享 helper 内承载——此处直发）。"""
    context["concurrent_results"] = _concurrent_generate_requests(context, "concurrent-gather")


@then("恰有一个请求响应状态码为 200")
def verify_exactly_one_200(context: dict[str, Any]) -> None:
    """恰一 200 一 409（AC-7 口径——409 携 EXCEPTION_482；500 让路仅真实 LLM 车道）。"""
    _assert_exactly_one_success(context)


# ===================================================================
# Scenario Bindings（17 场景——@scenario 显式逐场景绑定，禁 scenarios()）
# ===================================================================


@scenario("test_acceptance_rest_api.feature", "应用工厂挂载激活路由族")
def test_app_factory_mounts_route_families(context: dict[str, Any]) -> None:
    """AC-1 场景 1：4 router 挂载+新增路由族+既有零回归。"""


@scenario("test_acceptance_rest_api.feature", "存活探测与指标端点零认证可达")
def test_health_and_metrics_no_auth(context: dict[str, Any]) -> None:
    """AC-1 场景 2：health 200+metrics Prometheus 文本。"""


@scenario("test_acceptance_rest_api.feature", "文档解析与版本查询端到端")
def test_document_parse_versions_e2e(context: dict[str, Any]) -> None:
    """AC-2 场景 1：parse+versions 同场景（document 域前置查询链）。"""


@scenario("test_acceptance_rest_api.feature", "规划溯源树查询")
def test_plan_trace_query(context: dict[str, Any]) -> None:
    """AC-2 场景 2：trace 独场景（plan 域溯源树）。"""


@scenario("test_acceptance_rest_api.feature", "工具执行与 Schema 查询")
def test_tool_execute_schema(context: dict[str, Any]) -> None:
    """AC-2 场景 3：execute+schema 同场景（slug 链）。"""


@scenario("test_acceptance_rest_api.feature", "Agent 运行与规划生成")
def test_agent_run_plan_generate(context: dict[str, Any]) -> None:
    """AC-2 场景 4：run+generate 同场景（LLM skip 同类）。"""


@scenario("test_acceptance_rest_api.feature", "规划状态查询与报告导出")
def test_plan_status_export(context: dict[str, Any]) -> None:
    """AC-2 场景 5：status+export 同场景。"""


@scenario("test_acceptance_rest_api.feature", "Checkpoint 列表与详情查询")
def test_checkpoint_list_detail(context: dict[str, Any]) -> None:
    """AC-2 场景 6：list+show 同场景。"""


@scenario("test_acceptance_rest_api.feature", "Checkpoint 恢复执行")
def test_checkpoint_recover(context: dict[str, Any]) -> None:
    """AC-2 场景 7：recover 独场景（created_via=api+list 复核）。"""


@scenario("test_acceptance_rest_api.feature", "BLM 链路追溯查询")
def test_archive_chain_trace(context: dict[str, Any]) -> None:
    """AC-2 场景 8：archive query 独场景。"""


@scenario("test_acceptance_rest_api.feature", "无令牌请求受保护端点被拒绝")
def test_no_token_rejected(context: dict[str, Any]) -> None:
    """AC-3 场景 1：无 token 401+WWW-Authenticate。"""


@scenario("test_acceptance_rest_api.feature", "登录换取令牌访问受保护端点")
def test_login_token_access(context: dict[str, Any]) -> None:
    """AC-3 场景 2：login→token→受保护端点真实链。"""


@scenario("test_acceptance_rest_api.feature", "伪造令牌请求被拒绝")
def test_forged_token_rejected(context: dict[str, Any]) -> None:
    """AC-3 场景 3：伪造 token 401。"""


@scenario("test_acceptance_rest_api.feature", "资源不存在与请求校验错误响应")
def test_not_found_and_validation_errors(context: dict[str, Any]) -> None:
    """AC-4 场景 1：404+400 请求校验族（422→400 实测锚定）。"""


@scenario("test_acceptance_rest_api.feature", "认证失败与并发冲突错误响应")
def test_auth_and_conflict_errors(context: dict[str, Any]) -> None:
    """AC-4 场景 2：401+409 认证并发族。"""


@scenario("test_acceptance_rest_api.feature", "跨租户数据隔离")
def test_cross_tenant_isolation(context: dict[str, Any]) -> None:
    """AC-5 场景：A 租户上传→A 正查 200 对照+B 查询 404。"""


@scenario("test_acceptance_rest_api.feature", "同规划并发生成恰一成功")
def test_concurrent_generate_exactly_one(context: dict[str, Any]) -> None:
    """AC-7 场景：同 plan_id 并发恰一 200 一 409。"""


# ===================================================================
# AC-8 Steps（性能与并发口径——Task 9 追加）
# ===================================================================


@when("对受保护的轻量查询端点执行二十轮采样且携带认证头")
def sample_protected_endpoint_twenty_rounds(context: dict[str, Any]) -> None:
    """20 轮 in-process 采样——端点为受保护的 GET /api/v1/tools/{slug}/schema（真实 JWT 经
    认证依赖与 SessionMiddleware——认证路径开销计入口径，AC-8 验证标准③）；采样前先以
    无 token 对照得 401，锁定「采样端点确为受保护端点」（原采免认证 health：Authorization
    头从未被校验，「采样含认证路径」恒不满足）。schema 端点零写副作用（进程内目录幂等
    重注册+SKILL.md 读盘）。P95 取法：升序第 ceil(0.95×20)=19 个 1-based；monotonic 差值
    ——7-1 R3-8 先例。"""
    import httpx

    from src.application.skills.skill_manifest import SLUG_TO_TOOL_ID

    _require_services(context)
    _real_app(context)
    auth = _login_headers(context)
    slug = sorted(SLUG_TO_TOOL_ID)[0]

    async def _sample() -> float:
        transport = httpx.ASGITransport(app=context["_app"])
        async with httpx.AsyncClient(transport=transport, base_url="http://perf") as client:
            unauthenticated = await client.get(f"/api/v1/tools/{slug}/schema")
            assert unauthenticated.status_code == 401, (
                f"采样端点须为受保护端点（无 token 应 401，实得 {unauthenticated.status_code}）"
            )
            durations: list[float] = []
            for _ in range(20):
                start = time.monotonic()
                resp = await client.get(f"/api/v1/tools/{slug}/schema", headers=auth)
                durations.append((time.monotonic() - start) * 1000)
                assert resp.status_code == 200, resp.text
                assert resp.json()["slug"] == slug
        ordered = sorted(durations)
        p95_index = math.ceil(0.95 * len(ordered)) - 1  # 升序第 19 个（1-based）
        return ordered[p95_index]

    context["p95_ms"] = context["_loop"].run_until_complete(_sample())


@then("百分位九十五响应延迟低于八百毫秒")
def verify_p95_under_800ms(context: dict[str, Any]) -> None:
    """P95 < 800ms（epics:2672 口径）。"""
    assert context["p95_ms"] < 800, f"P95 {context['p95_ms']:.1f}ms 超过 800ms 口径"


@when("对存活探测端点发起五十次并发请求")
def fifty_concurrent_health_requests(context: dict[str, Any]) -> None:
    """50 并发轻量请求（asyncio.gather——epics:2674 口径 ≥50）。"""
    import httpx

    app = _base_app()
    _mount_system_routes(app)

    async def _gather() -> list[int]:
        import asyncio as aio

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://conc") as client:
            headers = {"Authorization": "Bearer acceptance-stub-token"}

            async def _one() -> int:
                resp = await client.get("/api/v1/system/health", headers=headers)
                return resp.status_code

            return list(await aio.gather(*[_one() for _ in range(50)]))

    context["concurrent_status_codes"] = context["_loop"].run_until_complete(_gather())


@then("全部并发请求响应成功")
def verify_all_concurrent_2xx(context: dict[str, Any]) -> None:
    """50 并发全部 2xx。"""
    codes = context["concurrent_status_codes"]
    assert len(codes) == 50
    assert all(200 <= code < 300 for code in codes), f"非 2xx 响应存在: {[c for c in codes if not 200 <= c < 300]}"


# ===================================================================
# 收尾完成清单 Steps（Task 9 追加）
# ===================================================================


@when("检查源码交付清单")
def check_src_delivery(context: dict[str, Any]) -> None:
    """src 交付清单检查（7 新增路由模块+api_app 挂载面）。"""
    src_dir = Path(__file__).resolve().parents[2] / "src" / "interfaces" / "api"
    context["src_files_check"] = [
        src_dir / name
        for name in (
            "documents.py",
            "tool_execution.py",
            "agents.py",
            "plans.py",
            "checkpoints.py",
            "archive_query.py",
            "system.py",
        )
    ]


@then("七个新增路由模块文件全部存在")
def verify_seven_route_modules(context: dict[str, Any]) -> None:
    """7 新增路由模块存在断言。"""
    for file_path in context["src_files_check"]:
        assert file_path.is_file(), f"源码交付缺失: {file_path.name}"


@then("应用工厂挂载全部路由族")
def verify_factory_mounts_all(context: dict[str, Any]) -> None:
    """create_app 挂载面（既有 7+激活 4+新增 7 路由族——AC-1 验收同款口径复核）。"""
    from src.entrypoints.api_app import create_app

    app = create_app()
    paths = {getattr(route, "path", "") for route in app.routes}
    # 族前缀（该族任一路径在挂载面即视为族可达——crawler/audit 的逐操作完整性由单测
    # test_app.py 的路由表派生断言与运行时 401 矩阵承载）
    for family_prefix in ("/api/v1/crawler", "/api/v1/audit"):
        assert any(p.startswith(family_prefix) for p in paths), f"挂载面缺失路由族 {family_prefix}"
    # 精确路径（子串形态下 /api/v1/checkpoints 可被 /api/v1/checkpoints/recover 冒充）
    for exact_path in (
        "/api/v1/auth/login",
        "/api/v1/system/metrics",
        "/api/v1/system/health",
        "/api/v1/documents/{document_id}/parse",
        "/api/v1/tools/{slug}/execute",
        "/api/v1/agents/{agent_id}/run",
        "/api/v1/plans/generate",
        "/api/v1/checkpoints",
        "/api/v1/archive/query",
    ):
        assert exact_path in paths, f"挂载面缺失 {exact_path}"


@when("检查测试交付清单")
def check_test_delivery(context: dict[str, Any]) -> None:
    """测试交付清单检查（5 领域单测+系统单测+架构+双契约+集成+验收双文件）。"""
    tests_root = Path(__file__).resolve().parents[1]
    context["test_files_check"] = [
        tests_root / "unit" / "interfaces" / "api" / name
        for name in (
            "test_document_routes.py",
            "test_tool_execution_routes.py",
            "test_agent_plan_routes.py",
            "test_checkpoint_archive_routes.py",
            "test_system_routes.py",
        )
    ]
    context["test_files_check"].extend(
        [
            tests_root / "unit" / "architecture" / "test_arch_rest_api.py",
            tests_root / "contracts" / "test_port_contract_rest_api.py",
            tests_root / "contracts" / "test_api_contract_rest_api.py",
            tests_root / "integration" / "test_integration_rest_api.py",
            tests_root / "acceptance" / "test_acceptance_rest_api.py",
            Path(__file__).resolve(),
        ]
    )


@then("五个领域单测文件与系统单测全部存在")
def verify_unit_test_files(context: dict[str, Any]) -> None:
    """5 领域单测文件存在断言（system_routes 含于清单）。"""
    for file_path in context["test_files_check"][:5]:
        assert file_path.is_file(), f"单测交付缺失: {file_path.name}"


@then("架构验证与端口契约与接口契约与集成与验收文件全部存在")
def verify_other_test_files(context: dict[str, Any]) -> None:
    """架构/双契约/集成/验收文件存在断言。"""
    for file_path in context["test_files_check"][5:]:
        assert file_path.is_file(), f"测试交付缺失: {file_path.name}"


# ===================================================================
# Task 9 Scenario Bindings（AC-8×2+收尾×2——追加至 21 场景终态）
# ===================================================================


@scenario("test_acceptance_rest_api.feature", "轻量端点性能采样达标")
def test_health_p95_sampling(context: dict[str, Any]) -> None:
    """AC-8 场景 1：20 轮 in-process P95 < 800ms。"""


@scenario("test_acceptance_rest_api.feature", "五十并发轻量请求全部成功")
def test_fifty_concurrent_all_success(context: dict[str, Any]) -> None:
    """AC-8 场景 2：50 并发全部 2xx。"""


@scenario("test_acceptance_rest_api.feature", "源码交付完成清单确认")
def test_src_delivery_checklist(context: dict[str, Any]) -> None:
    """收尾场景 1：src 完成清单逐项确认。"""


@scenario("test_acceptance_rest_api.feature", "测试交付完成清单确认")
def test_test_delivery_checklist(context: dict[str, Any]) -> None:
    """收尾场景 2：测试目录完成清单逐项确认。"""


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
