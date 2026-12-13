"""Story 7-5 — 无障碍设计（WCAG 2.1 AA）真实服务集成测试与性能/并发验证。

铁律：
- 零 ``unittest.mock``，全部使用真实 PostgreSQL、真实 Redis、真实 FastAPI + 网关与真实 ReportLab；
- 写路径二分隔离：ContextVar 单会话用例显式包裹 ``async with with_session(pg_session):`` 随事务回滚；
  独立提交用例使用 ``uuid4()`` 唯一 ``user_id`` 并在写入前登记 teardown 逆序按 ``user_id`` 定向清理；
- Alembic ``021`` 往返使用独立临时库 + 子进程完整 5 个 ``POSTGRES_*`` 环境变量，零污染主测试库；
- 每段性能采样与 50 并发用例分配独立 ``_fresh_peer()`` 与独立 ``user_id``，teardown 经
  ``build_key("gateway_ratelimit", ...)`` 清理双层 Redis 限流键并断言 PG 连接池零泄漏。

Run with:
    poetry run pytest tests/integration/test_integration_accessibility.py -v
"""

from __future__ import annotations

import ast
import asyncio
import math
import os
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import Table, delete, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.application.ports.brand_template import COLOR_SCHEME_PRESETS
from src.application.ports.pdf_report import BrandRenderSpec
from src.application.services.accessibility_service import AccessibilityService
from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.exceptions import StorageError
from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import ContrastTarget, WcagLevel
from src.domain.value_objects.markdown_report import MarkdownReportDocument, ReportBlock, ReportSection
from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor
from src.infrastructure.config.auth import load_auth_config
from src.infrastructure.config.postgresql import PostgreSQLConfig
from src.infrastructure.reporting.reportlab_pdf_renderer import ReportLabPdfRenderer
from src.infrastructure.security.jwt_service import JWTService
from src.infrastructure.storage.postgresql.models.accessibility_preference import (
    AccessibilityPreferenceModel,
)
from src.infrastructure.storage.postgresql.models.outbox import Base
from src.infrastructure.storage.postgresql.repository.accessibility_preference_repository import (
    PostgreSQLAccessibilityPreferenceRepository,
)
from src.infrastructure.storage.postgresql.session_context import get_session_optional, with_session
from src.infrastructure.storage.redis.key_builder import build_key

pytestmark = [
    pytest.mark.xdist_group("accessibility-integration"),
    pytest.mark.database,
]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_MIGRATION_021_PATH = _REPO_ROOT / "deploy" / "postgresql" / "alembic" / "versions" / "021_accessibility_preferences.py"
_ALEMBIC_INI_PATH = _REPO_ROOT / "deploy" / "postgresql" / "alembic" / "alembic.ini"
_TEST_JWT_SECRET = "sisys-accessibility-integration-test-secret-min-32-chars"  # pragma: allowlist secret
_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))
_P95_BUDGET_MS = 100.0 * _PARALLELISM
_P95_WARMUP = 5
_P95_SAMPLES = 30
_CONCURRENCY = 50


def _fresh_peer() -> str:
    """生成互不碰撞的随机 RFC 2544 基准测试网段 IP，杜绝多进程/跨 job 碰撞同一 Redis 限流桶。"""
    val = uuid4().int
    third = (val >> 8) & 0xFF
    fourth = (val & 0xFE) | 1
    return f"198.18.{third}.{fourth}"


def _nearest_rank_p95(samples_ms: list[float]) -> float:
    """按 nearest-rank 定义计算样本毫秒时延的 P95。"""
    ordered = sorted(samples_ms)
    idx = math.ceil(0.95 * len(ordered)) - 1
    return ordered[max(0, min(idx, len(ordered) - 1))]


def build_benchmark_50kb_html() -> str:
    """构造 48–50KB、含 350–450 个完整 DOM 节点（表单/表格/图片/内联样式）的基准 HTML 文档。

    供集成性能门禁（Subtask 6.5）与验收场景 S-21 共用单一基准构造器。
    """
    sections: list[str] = []
    # 30 个结构化业务区块 × 约 12 节点 ≈ 380 个 DOM 节点，正文填充使总字节落在 48–50KB
    filler = "企业战略规划与决策智能分析平台持续跟踪核心经营指标与长期增长曲线以确保战略落地与组织对齐。" * 10
    for idx in range(1, 31):
        sections.append(
            f"""
            <section id="sec-{idx}">
              <h2>战略主题 {idx}</h2>
              <p style="color: #262626; background-color: #FFFFFF;">{filler}</p>
              <img src="/assets/chart-{idx}.png" alt="第 {idx} 项战略趋势图">
              <img src="/assets/deco-{idx}.png" alt="">
              <label for="input-{idx}">指标权重 {idx}</label>
              <input id="input-{idx}" type="text" value="10">
              <button type="button">更新主题 {idx}</button>
              <table>
                <thead><tr><th>指标</th><th>目标</th></tr></thead>
                <tbody><tr><td>营收增速 {idx}</td><td>15%</td></tr></tbody>
              </table>
            </section>
            """
        )
    doc = (
        '<!DOCTYPE html><html lang="zh-CN"><head><title>SISYS 50KB 无障碍基准文档</title>'
        "<style>"
        "button:focus:not(:focus-visible) { outline: none; }"
        "button:focus-visible { outline: 2px solid #0958D9; }"
        "</style></head><body>"
        '<a href="#main-bench">跳至主内容</a>'
        '<nav aria-label="主导航"><a href="/cockpit">决策舱</a><a href="/workspace">工作台</a></nav>'
        '<main id="main-bench"><h1>企业年度战略规划全景评估</h1>' + "".join(sections) + "</main></body></html>"
    )
    return doc


def _pg_env_dict(db_override: str | None = None) -> dict[str, str]:
    """读取当前 PostgreSQL 配置并组装完整 5 个 POSTGRES_* 环境变量。"""
    cfg = PostgreSQLConfig.from_env()
    env = dict(os.environ)
    env["POSTGRES_HOST"] = cfg.host
    env["POSTGRES_PORT"] = str(cfg.port)
    env["POSTGRES_USERNAME"] = cfg.username
    env["POSTGRES_PASSWORD"] = cfg.password
    env["POSTGRES_DATABASE"] = db_override or cfg.database
    return env


def _pg_url(database: str | None = None, *, host_override: str | None = None, port_override: int | None = None) -> URL:
    """经 SQLAlchemy ``URL.create`` 安全构造 asyncpg 连接 URL（避免特殊字符密码解析失败）。"""
    cfg = PostgreSQLConfig.from_env()
    return URL.create(
        drivername="postgresql+asyncpg",
        username=cfg.username,
        password=cfg.password,
        host=host_override or cfg.host,
        port=port_override if port_override is not None else cfg.port,
        database=database or cfg.database,
    )


async def _ensure_accessibility_table_ready() -> None:
    """确保主测试库已存在 accessibility_preferences 表（不可达时动态 skip）。"""
    table = AccessibilityPreferenceModel.__table__
    assert isinstance(table, Table)
    engine = create_async_engine(_pg_url(), pool_pre_ping=True)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: Base.metadata.create_all(
                    sync_conn,
                    tables=[table],
                    checkfirst=True,
                )
            )
    except Exception as exc:
        pytest.skip(f"PostgreSQL 不可达，跳过数据库集成测试: {exc}")
    finally:
        await engine.dispose()


async def _ensure_redis_ready() -> None:
    """探活真实 Redis 服务（不可达时动态 skip）。"""
    from src.infrastructure.config.redis import RedisConfig
    from src.infrastructure.storage.redis.redis_manager import RedisManager

    mgr = RedisManager(RedisConfig.from_env())
    try:
        client = mgr.get_client()
        await client.ping()
    except Exception as exc:
        pytest.skip(f"Redis 不可达，跳过网关集成测试: {exc}")
    finally:
        await mgr.close()


_ACCESSIBILITY_ISOLATED_PORTS: tuple[str, ...] = (
    "redis_connection_manager",
    "redis_client",
    "redis_adapter",
    "rate_limiter",
    "token_blacklist",
    "auth_service",
    "api_security_service",
    "injection_detector",
    "postgresql_connection_manager",
    "postgresql_async_engine",
    "session_factory",
    "accessibility_preference_repository",
    "accessibility_service",
    "html_accessibility_auditor",
    "exception_metrics",
    "metrics",
)


def _stash_isolated_singletons() -> dict[str, Any]:
    """暂存受 env/连接池/计数影响的 16 个 SINGLETON 并从 resolver 弹出（绝不关闭既有旧池、绝不触碰事件处理器）。"""
    from src.domain.ports.resolver import get_resolver

    instances: dict[str, Any] = getattr(get_resolver(), "_instances", {})
    stashed: dict[str, Any] = {}
    for name in _ACCESSIBILITY_ISOLATED_PORTS:
        if name in instances:
            stashed[name] = instances.pop(name)
    return stashed


async def _close_new_and_restore_singletons(stashed: dict[str, Any]) -> None:
    """仅关闭本用例新建的 Redis/PG 连接池（cur is not saved），随后精确恢复原单例映射。"""
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()
    instances: dict[str, Any] = getattr(resolver, "_instances", {})
    new_redis = resolver.peek_singleton("redis_connection_manager")
    if new_redis is not None and new_redis is not stashed.get("redis_connection_manager") and hasattr(new_redis, "close"):
        try:
            await new_redis.close()
        except Exception:
            pass
    new_pg = resolver.peek_singleton("postgresql_async_engine")
    if new_pg is not None and new_pg is not stashed.get("postgresql_async_engine") and hasattr(new_pg, "dispose"):
        try:
            await new_pg.dispose()
        except Exception:
            pass
    for name in _ACCESSIBILITY_ISOLATED_PORTS:
        if name in stashed:
            instances[name] = stashed[name]
        else:
            instances.pop(name, None)


async def _assert_redis_pool_clean() -> None:
    """轻量校验共享 Redis 连接池在用连接数归零并验证池健康可用（避免拉满 100 条 TCP 连接）。"""
    from src.domain.ports.resolver import get_resolver

    client = get_resolver().resolve("redis_connection_manager").get_client()
    pool = client.connection_pool
    in_use: set[Any] = getattr(pool, "_in_use_connections", set())
    assert len(in_use) == 0, f"Redis 连接池存在未归还连接: {len(in_use)}"
    conn = await pool.get_connection()
    try:
        assert conn is not None
    finally:
        await pool.release(conn)
    assert await client.ping() is True
    assert len(in_use) == 0


async def _delete_preference_rows(user_ids: list[UUID]) -> None:
    """按精确 user_id 列表定向删除测试写入的偏好行（严禁全表 DELETE）。"""
    if not user_ids:
        return
    engine = create_async_engine(_pg_url())
    try:
        async with engine.begin() as conn:
            await conn.execute(delete(AccessibilityPreferenceModel).where(AccessibilityPreferenceModel.user_id.in_(user_ids)))
    finally:
        await engine.dispose()


async def _delete_redis_keys(keys: list[str]) -> None:
    """定向清理网关双层限流键。"""
    if not keys:
        return
    from src.infrastructure.config.redis import RedisConfig
    from src.infrastructure.storage.redis.redis_manager import RedisManager

    mgr = RedisManager(RedisConfig.from_env())
    try:
        await mgr.get_client().delete(*keys)
    finally:
        await mgr.close()


def _find_unbound_loopback_port() -> int:
    """分配一个瞬时空闲且随后关闭的本地回环端口用于模拟连接拒绝。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
async def live_env(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[dict[str, Any]]:
    """真实 PG + Redis + create_app() 隔离环境夹具（逆序清理 + 16 端口定向暂存/关新池/恢复 + 零残留双向断言）。"""
    from src.domain.ports.resolver import get_resolver

    await _ensure_accessibility_table_ready()
    await _ensure_redis_ready()
    if len(os.environ.get("JWT_SECRET_KEY", "")) < 32:
        monkeypatch.setenv("JWT_SECRET_KEY", _TEST_JWT_SECRET)
    instances: dict[str, Any] = getattr(get_resolver(), "_instances", {})
    before_keys = set(instances.keys())
    stashed = _stash_isolated_singletons()

    cleanup_actions: list[Callable[[], Awaitable[None]]] = []
    state: dict[str, Any] = {"cleanup": cleanup_actions}
    try:
        from src.entrypoints.api_app import create_app

        app = create_app()
        state["app"] = app
        yield state
    finally:
        errors: list[Exception] = []
        for action in reversed(cleanup_actions):
            try:
                await action()
            except Exception as exc:
                errors.append(exc)
        monkeypatch.undo()
        await _close_new_and_restore_singletons(stashed)
        if errors:
            raise errors[0]
        assert set(instances.keys()) == before_keys, (
            f"resolver 单例集合未恢复原状: extra={set(instances.keys()) - before_keys}, "
            f"missing={before_keys - set(instances.keys())}"
        )


def _sign_token(
    state: dict[str, Any],
    user_id: UUID,
    peer: str,
    *,
    username: str = "a11y_intg_user",
    roles: list[str] | None = None,
) -> dict[str, str]:
    """用真实 JWTService 签发访问令牌并预登记 ip/user 双层限流键清理。"""
    token = JWTService(load_auth_config()).create_access_token(
        user_id=user_id,
        username=username,
        roles=roles or ["analyst"],
    )
    keys = [
        build_key("gateway_ratelimit", f"ip:{peer}"),
        build_key("gateway_ratelimit", f"user:{user_id}"),
    ]
    state["cleanup"].append(lambda ks=keys: _delete_redis_keys(ks))
    return {"Authorization": f"Bearer {token}"}


class TestAccessibilityPreferenceMigrationAndPersistence:
    """W-04 承载类：Alembic 021 独立临时库往返、静态同源校验、真实 PG 双模式与异常分拆验证。"""

    def test_migration_021_ast_and_orm_static_mirror(self) -> None:
        """静态解析 021_accessibility_preferences.py 语法并与 ORM 列及 3 条 CHECK 镜像对账。"""
        source = _MIGRATION_021_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(_MIGRATION_021_PATH))
        func_names = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
        assert {"upgrade", "downgrade"} <= func_names
        assert 'revision = "021"' in source
        assert 'down_revision = "020"' in source

        table = AccessibilityPreferenceModel.__table__
        assert isinstance(table, Table)
        for col_name in table.columns.keys():
            assert f'"{col_name}"' in source, f"迁移 021 缺少列 {col_name}"
        for check_name in (
            "ck_accessibility_pref_font_scale",
            "ck_accessibility_pref_focus_ring",
            "ck_accessibility_pref_color_mode",
        ):
            assert check_name in source

    async def test_alembic_021_roundtrip_on_isolated_temp_database(self) -> None:
        """在独立临时库子进程隔离执行 upgrade 020 -> 021 -> downgrade 020 -> 021 往返验证。"""
        temp_db = f"sisys_a11y_mig_{uuid4().hex[:8]}"
        admin_engine = create_async_engine(_pg_url("postgres"), isolation_level="AUTOCOMMIT")
        created = False
        try:
            try:
                async with admin_engine.connect() as conn:
                    await conn.execute(text(f'CREATE DATABASE "{temp_db}"'))
                created = True
            except ProgrammingError as exc:
                pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限，动态跳过临时库往返测试: {exc}")
            except Exception as exc:
                pytest.skip(f"PostgreSQL 不可达，跳过迁移往返测试: {exc}")

            env = _pg_env_dict(db_override=temp_db)
            alembic_cmd = [sys.executable, "-m", "alembic", "-c", str(_ALEMBIC_INI_PATH)]

            for args in (["upgrade", "020"], ["upgrade", "021"]):
                proc = subprocess.run(
                    alembic_cmd + args,
                    cwd=str(_REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                assert proc.returncode == 0, f"alembic {args} 失败:\n{proc.stdout}\n{proc.stderr}"

            # 验证表、11 列与 3 条具名 CHECK 约束均在临时库真实存在
            tmp_engine = create_async_engine(_pg_url(temp_db))
            try:
                async with tmp_engine.connect() as conn:
                    cols = (
                        (
                            await conn.execute(
                                text(
                                    "SELECT column_name FROM information_schema.columns "
                                    "WHERE table_schema = 'public' AND table_name = 'accessibility_preferences'"
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    assert set(cols) == set(AccessibilityPreferenceModel.__table__.columns.keys())

                    checks = (
                        (
                            await conn.execute(
                                text(
                                    "SELECT conname FROM pg_constraint "
                                    "WHERE conrelid = 'accessibility_preferences'::regclass AND contype = 'c'"
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    assert set(checks) == {
                        "ck_accessibility_pref_font_scale",
                        "ck_accessibility_pref_focus_ring",
                        "ck_accessibility_pref_color_mode",
                    }
            finally:
                await tmp_engine.dispose()

            # downgrade 020 -> 表已删 -> 再次 upgrade 021 幂等重建
            proc_down = subprocess.run(
                alembic_cmd + ["downgrade", "020"],
                cwd=str(_REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert proc_down.returncode == 0, proc_down.stderr

            tmp_engine2 = create_async_engine(_pg_url(temp_db))
            try:
                async with tmp_engine2.connect() as conn:
                    exists_after_down = (
                        await conn.execute(text("SELECT to_regclass('public.accessibility_preferences')"))
                    ).scalar_one()
                    assert exists_after_down is None
            finally:
                await tmp_engine2.dispose()

            proc_reup = subprocess.run(
                alembic_cmd + ["upgrade", "021"],
                cwd=str(_REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert proc_reup.returncode == 0, proc_reup.stderr
        finally:
            try:
                if created:
                    async with admin_engine.connect() as conn:
                        await conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_db}" WITH (FORCE)'))
            finally:
                await admin_engine.dispose()

    async def test_contextvar_single_session_rollback_and_no_identity_map_stale_read(self, pg_session: AsyncSession) -> None:
        """ContextVar 单会话回滚：显式 with_session(pg_session)，同事务 get->upsert->get 零脏读。"""
        await _ensure_accessibility_table_ready()
        repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=None)
        uid = uuid4()
        t1 = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)
        t2 = t1 + timedelta(minutes=10)

        async with with_session(pg_session):
            assert await repo.get_by_user_id(uid) is None
            p1 = AccessibilityPreference.create_default(uid, now=t1).with_updates(font_scale_percent=125, now=t1)
            saved1 = await repo.upsert(p1)
            assert saved1.font_scale_percent == 125
            assert saved1.created_at == t1

            # 同会话立即二次 upsert 并全 8 字段翻转回读，验证无 Identity Map 脏读、8 字段全落库且 created_at 保持 t1
            from src.domain.value_objects.accessibility import ColorVisionMode

            p2 = saved1.with_updates(
                color_vision_mode=ColorVisionMode.TRITANOPIA,
                high_contrast=True,
                reduced_motion=True,
                font_scale_percent=150,
                screen_reader_optimized=True,
                keyboard_shortcuts_enabled=False,
                focus_ring_width_px=5,
                cli_no_color=True,
                now=t2,
            )
            saved2 = await repo.upsert(p2)
            assert saved2.created_at == t1
            assert saved2.updated_at == t2
            reloaded = await repo.get_by_user_id(uid)
            assert reloaded is not None
            assert reloaded.color_vision_mode is ColorVisionMode.TRITANOPIA
            assert reloaded.high_contrast is True
            assert reloaded.reduced_motion is True
            assert reloaded.font_scale_percent == 150
            assert reloaded.screen_reader_optimized is True
            assert reloaded.keyboard_shortcuts_enabled is False
            assert reloaded.focus_ring_width_px == 5
            assert reloaded.cli_no_color is True
            assert reloaded.created_at == t1

            assert await repo.delete_by_user_id(uid) is True
            assert await repo.get_by_user_id(uid) is None
            assert await repo.delete_by_user_id(uid) is False

    async def test_session_factory_fallback_and_concurrent_dual_upsert_lww(self) -> None:
        """无 ContextVar 走 session_factory_provider 双模式；热更新与冷启动并发双写均不崩溃且保 updated_at >= created_at。"""
        await _ensure_accessibility_table_ready()
        uid = uuid4()
        cold_uid = uuid4()
        engine = create_async_engine(_pg_url())
        sf = async_sessionmaker(engine, expire_on_commit=False)
        try:
            repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=lambda: sf)
            t1 = datetime(2026, 12, 11, 9, 0, 0, tzinfo=UTC)
            first = AccessibilityPreference.create_default(uid, now=t1).with_updates(font_scale_percent=110, now=t1)
            await repo.upsert(first)

            w1 = first.with_updates(font_scale_percent=130, now=t1 + timedelta(seconds=5))
            w2 = first.with_updates(high_contrast=True, font_scale_percent=160, now=t1 + timedelta(seconds=6))
            r1, r2 = await asyncio.gather(repo.upsert(w1), repo.upsert(w2))
            assert r1.created_at == t1 and r2.created_at == t1

            final = await repo.get_by_user_id(uid)
            assert final is not None
            assert final.created_at == t1
            assert final.font_scale_percent in (130, 160)

            # 冷启动并发首次 upsert 竞态回归锁（CR1-05）：较晚 T2 先插入，较早 T1 后冲突更新不得触发 updated_at < created_at
            cold_t1 = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
            cold_t2 = cold_t1 + timedelta(milliseconds=50)
            later_first = AccessibilityPreference.create_default(cold_uid, now=cold_t2).with_updates(
                high_contrast=True, now=cold_t2
            )
            earlier_conflict = AccessibilityPreference.create_default(cold_uid, now=cold_t1).with_updates(
                font_scale_percent=140, now=cold_t1
            )
            inserted = await repo.upsert(later_first)
            assert inserted.created_at == cold_t2
            conflicted = await repo.upsert(earlier_conflict)
            assert conflicted.created_at == cold_t2
            assert conflicted.updated_at >= conflicted.created_at
            assert conflicted.updated_at == cold_t2
            assert conflicted.font_scale_percent == 140

            assert await repo.delete_by_user_id(uid) is True
            assert await repo.get_by_user_id(uid) is None
        finally:
            await _delete_preference_rows([uid, cold_uid])
            await engine.dispose()

    async def test_db_check_constraints_and_storage_error_wrapping_split(self, pg_session: AsyncSession) -> None:
        """分拆验证：原生 SQL 违背 3 条 DB CHECK 抛 IntegrityError；缺表与坏端口均包装 StorageError(103)。"""
        await _ensure_accessibility_table_ready()
        now = datetime.now(UTC)
        # 1. 原生 SQL 分别违背 3 条 CHECK 约束的双侧紧边界（99/201、1/7 与非法 5 值枚举）
        violations = [
            ("ck_accessibility_pref_font_scale", 99, 2, "standard"),
            ("ck_accessibility_pref_font_scale", 201, 2, "standard"),
            ("ck_accessibility_pref_focus_ring", 100, 1, "standard"),
            ("ck_accessibility_pref_focus_ring", 100, 7, "standard"),
            ("ck_accessibility_pref_color_mode", 100, 2, "high_contrast"),
        ]
        for check_name, scale, ring, mode in violations:
            with pytest.raises(IntegrityError) as exc_info:
                async with pg_session.begin_nested():
                    await pg_session.execute(
                        text(
                            "INSERT INTO accessibility_preferences "
                            "(user_id, color_vision_mode, high_contrast, reduced_motion, font_scale_percent, "
                            "screen_reader_optimized, keyboard_shortcuts_enabled, focus_ring_width_px, "
                            "cli_no_color, created_at, updated_at) "
                            "VALUES (:uid, :mode, false, false, :scale, false, true, :ring, false, :ts, :ts)"
                        ),
                        {"uid": uuid4(), "mode": mode, "scale": scale, "ring": ring, "ts": now},
                    )
            assert check_name in str(exc_info.value)

        # 2a. 真实 PG 缺表（search_path=pg_temp 零 DDL）触发真 ProgrammingError -> StorageError(103)
        assert get_session_optional() is None
        missing_table_engine = create_async_engine(
            _pg_url(),
            connect_args={"server_settings": {"search_path": "pg_temp"}},
        )
        missing_sf = async_sessionmaker(missing_table_engine, expire_on_commit=False)
        try:
            missing_repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=lambda: missing_sf)
            uid_miss = uuid4()
            pref_miss = AccessibilityPreference.create_default(uid_miss)
            for op_name, coro in (
                ("get", missing_repo.get_by_user_id(uid_miss)),
                ("upsert", missing_repo.upsert(pref_miss)),
                ("delete", missing_repo.delete_by_user_id(uid_miss)),
            ):
                with pytest.raises(StorageError) as prog_exc:
                    await coro
                assert prog_exc.value.code == "EXCEPTION_103"
                assert isinstance(prog_exc.value.cause, ProgrammingError)
                assert prog_exc.value.context["operation"] == op_name
        finally:
            await missing_table_engine.dispose()

        # 2b. 不可达回环端口触发真实连接拒绝 OSError -> StorageError(103)
        dead_port = _find_unbound_loopback_port()
        bad_engine = create_async_engine(
            _pg_url(host_override="127.0.0.1", port_override=dead_port),
            connect_args={"timeout": 1},
        )
        bad_sf = async_sessionmaker(bad_engine, expire_on_commit=False)
        try:
            bad_repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=lambda: bad_sf)
            uid = uuid4()
            pref = AccessibilityPreference.create_default(uid)
            for op_name, coro in (
                ("get", bad_repo.get_by_user_id(uid)),
                ("upsert", bad_repo.upsert(pref)),
                ("delete", bad_repo.delete_by_user_id(uid)),
            ):
                with pytest.raises(StorageError) as st_exc:
                    await coro
                assert st_exc.value.code == "EXCEPTION_103"
                assert st_exc.value.cause is not None
                assert st_exc.value.context["operation"] == op_name
        finally:
            await bad_engine.dispose()


@pytest.mark.redis
class TestAccessibilityRestApiRealIntegration:
    """真实 FastAPI + ApiGatewayMiddleware(Redis) + PostgreSQL 的 6 端点端到端集成测试。"""

    async def test_six_endpoints_user_isolation_errors_and_script_passthrough(self, live_env: dict[str, Any]) -> None:
        """验证 A/B 用户隔离、401/400/403 异常与 POST /validate/html 请求体含 <script> 安全透传。"""
        app = live_env["app"]
        user_a, user_b = uuid4(), uuid4()
        live_env["cleanup"].append(lambda: _delete_preference_rows([user_a, user_b]))
        peer = _fresh_peer()
        headers_a = _sign_token(live_env, user_a, peer, username="user_a")
        headers_b = _sign_token(live_env, user_b, peer, username="user_b")

        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer, 40000)),
            base_url="http://testserver",
        ) as client:
            # 401 未认证
            r_unauth = await client.get("/api/v1/accessibility/preferences")
            assert r_unauth.status_code == 401
            assert r_unauth.json()["error"]["code"] == "EXCEPTION_205"

            # 用户 A 首次读取默认态 -> PUT 更新 -> 二次 PUT 保留 created_at -> 用户 B 隔离
            r_a0 = await client.get("/api/v1/accessibility/preferences", headers=headers_a)
            assert r_a0.status_code == 200 and r_a0.json()["is_default"] is True

            r_a1 = await client.put(
                "/api/v1/accessibility/preferences",
                headers=headers_a,
                json={"high_contrast": True, "font_scale_percent": 125, "color_vision_mode": "deuteranopia"},
            )
            assert r_a1.status_code == 200
            b_a1 = r_a1.json()
            assert b_a1["is_default"] is False
            assert b_a1["created_at"].endswith("Z")

            r_a2 = await client.put(
                "/api/v1/accessibility/preferences",
                headers=headers_a,
                json={"reduced_motion": True},
            )
            assert r_a2.status_code == 200
            assert r_a2.json()["created_at"] == b_a1["created_at"]
            assert r_a2.json()["font_scale_percent"] == 125

            # 用户 B 不受用户 A 影响
            r_b0 = await client.get("/api/v1/accessibility/preferences", headers=headers_b)
            assert r_b0.status_code == 200
            assert r_b0.json()["is_default"] is True
            assert r_b0.json()["high_contrast"] is False

            # 用户 A 重置恢复默认
            r_del = await client.delete("/api/v1/accessibility/preferences", headers=headers_a)
            assert r_del.status_code == 200 and r_del.json()["is_default"] is True

            # 400 入口校验 vs 领域越界 242
            r_empty = await client.put("/api/v1/accessibility/preferences", headers=headers_a, json={})
            assert r_empty.status_code == 400 and r_empty.json()["error"]["code"] == "EXCEPTION_201"
            r_242 = await client.put("/api/v1/accessibility/preferences", headers=headers_a, json={"font_scale_percent": 250})
            assert r_242.status_code == 400 and r_242.json()["error"]["code"] == "EXCEPTION_242"

            # 403 查询串注入（携带有效 Bearer Token）
            r_403 = await client.get(
                "/api/v1/accessibility/tokens?theme=<script>alert(1)</script>",
                headers=headers_a,
            )
            assert r_403.status_code == 403
            assert r_403.json()["error"]["code"] == "EXCEPTION_503"

            # POST /validate/html 请求体含 <script> 不被网关误杀
            script_html = (
                '<html lang="zh-CN"><head><title>测试</title></head>'
                "<body><script>console.log(1)</script><p>ok</p></body></html>"
            )
            r_html = await client.post(
                "/api/v1/accessibility/validate/html",
                headers=headers_a,
                json={"html": script_html},
            )
            assert r_html.status_code == 200
            assert r_html.json()["passed"] is True


class TestPdfAccessibilityAndBrandAuditIntegration:
    """ReportLab PDF 无障碍元数据 + 白标三套预设对比度真实集成测试。"""

    def test_pdf_metadata_and_three_brand_presets_truth_matrix(self) -> None:
        """默认与三套白标预设 PDF 均含 /Lang 与 /DisplayDocTitle，且三预设匹配 AA/AAA 真值矩阵。"""
        doc = MarkdownReportDocument(
            plan_id="22222222-3333-4444-5555-666666666666",
            title="SISYS 集成无障碍 PDF 报告",
            meta_rows=(("编制主题", "白标 PDF 无障碍集成验证"),),
            sections=(
                ReportSection(
                    title="1 摘要",
                    level=2,
                    blocks=(ReportBlock(kind="paragraph", text="验证 PDF/UA 基础文档元数据与白标配色合规。"),),
                ),
            ),
            toc_enabled=True,
        )
        renderer = ReportLabPdfRenderer()
        default_pdf = renderer.render(doc)
        assert b"/Lang (zh-CN)" in default_pdf
        assert b"/DisplayDocTitle true" in default_pdf

        service = AccessibilityService(
            preference_repository=PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=None),
            html_auditor=BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService()),
            wcag_service=WcagComplianceService(),
        )
        expected_matrix = {
            "corporate-blue": (True, True),
            "burgundy": (True, True),
            "graphite": (True, False),
        }
        for preset_name, (exp_aa, exp_aaa) in expected_matrix.items():
            preset = COLOR_SCHEME_PRESETS[preset_name]
            spec = BrandRenderSpec(
                font_name="STSong-Light",
                title_color=preset.title_color,
                header_bg_color=preset.header_bg_color,
                grid_color=preset.grid_color,
                callout_bg_color=preset.callout_bg_color,
                callout_text_color=preset.callout_text_color,
            )
            branded_pdf = renderer.render(doc, brand=spec)
            assert b"/Lang (zh-CN)" in branded_pdf
            assert b"/DisplayDocTitle true" in branded_pdf

            audit = service.audit_brand_colors(
                {
                    "title_color": preset.title_color,
                    "header_bg_color": preset.header_bg_color,
                    "grid_color": preset.grid_color,
                    "callout_bg_color": preset.callout_bg_color,
                    "callout_text_color": preset.callout_text_color,
                }
            )
            assert audit.passed_aa is exp_aa
            assert audit.passed_aaa is exp_aaa
            assert audit.grid_advisory.target is ContrastTarget.UI_COMPONENT
            assert audit.grid_advisory.exact_ratio < 3.0


@pytest.mark.redis
class TestAccessibilityPerformanceAndConcurrency:
    """AC-8 性能与并发门禁：P95 < 100ms × 并行因子 + 50 路并发 100% 200 与连接池零泄漏。"""

    async def test_p95_latency_under_100ms_and_50_concurrent_no_pool_leak(self, live_env: dict[str, Any]) -> None:
        """对比度、50KB HTML 审计与 GET /tokens P95 均 < 100ms×因子；50 并发 PG 池归位无泄漏。"""
        from src.domain.ports.resolver import get_resolver

        app = live_env["app"]
        wcag = WcagComplianceService()
        auditor = BeautifulSoupHtmlAccessibilityAuditor(wcag)
        html_50kb = build_benchmark_50kb_html()
        assert 40_000 <= len(html_50kb.encode("utf-8")) <= 65_000

        # 1. 对比度校验 P95
        for _ in range(_P95_WARMUP):
            wcag.evaluate_contrast("#0958D9", "#FFFFFF", ContrastTarget.NORMAL_TEXT)
        contrast_samples: list[float] = []
        for _ in range(_P95_SAMPLES):
            t0 = time.perf_counter()
            ev = wcag.evaluate_contrast("#0958D9", "#FFFFFF", ContrastTarget.NORMAL_TEXT)
            contrast_samples.append((time.perf_counter() - t0) * 1000.0)
            assert ev.passes_aa is True
        assert _nearest_rank_p95(contrast_samples) < _P95_BUDGET_MS

        # 2. 50KB 典型 HTML 静态审计 P95
        for _ in range(_P95_WARMUP):
            await auditor.audit(html_50kb, level=WcagLevel.AA)
        html_samples: list[float] = []
        for _ in range(_P95_SAMPLES):
            t0 = time.perf_counter()
            rep = await auditor.audit(html_50kb, level=WcagLevel.AA)
            html_samples.append((time.perf_counter() - t0) * 1000.0)
            assert rep.passed is True
        assert _nearest_rank_p95(html_samples) < _P95_BUDGET_MS

        # 3. GET /api/v1/accessibility/tokens P95（独立 peer/user 避免撞 100 突发桶）
        peer_p95 = _fresh_peer()
        headers_p95 = _sign_token(live_env, uuid4(), peer_p95, username="p95_user")
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer_p95, 40000)),
            base_url="http://testserver",
        ) as client:
            for _ in range(_P95_WARMUP):
                assert (await client.get("/api/v1/accessibility/tokens", headers=headers_p95)).status_code == 200
            token_samples: list[float] = []
            for _ in range(_P95_SAMPLES):
                t0 = time.perf_counter()
                resp = await client.get("/api/v1/accessibility/tokens", headers=headers_p95)
                token_samples.append((time.perf_counter() - t0) * 1000.0)
                assert resp.status_code == 200
            assert _nearest_rank_p95(token_samples) < _P95_BUDGET_MS

        # 4. 50 路并发 GET /preferences（真实 PG 池路径，独立 user_id/peer）+ 50 路并发 GET /tokens
        pg_engine = get_resolver().resolve("postgresql_async_engine")
        checked_out_before = int(pg_engine.pool.checkedout())

        peer_pref = _fresh_peer()
        headers_pref = _sign_token(live_env, uuid4(), peer_pref, username="conc_pref_user")
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer_pref, 40000)),
            base_url="http://testserver",
        ) as client_pref:
            pref_resps = await asyncio.gather(
                *(client_pref.get("/api/v1/accessibility/preferences", headers=headers_pref) for _ in range(_CONCURRENCY))
            )
            assert all(r.status_code == 200 for r in pref_resps)

        peer_tok = _fresh_peer()
        headers_tok = _sign_token(live_env, uuid4(), peer_tok, username="conc_tok_user")
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer_tok, 40000)),
            base_url="http://testserver",
        ) as client_tok:
            tok_resps = await asyncio.gather(
                *(client_tok.get("/api/v1/accessibility/tokens", headers=headers_tok) for _ in range(_CONCURRENCY))
            )
            assert all(r.status_code == 200 for r in tok_resps)

        # 让 SessionMiddleware.finally 异步收尾完成，再断言 PG 与 Redis 连接池双归位无泄漏
        await asyncio.sleep(0)
        assert int(pg_engine.pool.checkedout()) == checked_out_before
        await _assert_redis_pool_clean()
