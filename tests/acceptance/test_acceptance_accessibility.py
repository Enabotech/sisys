"""Story 7-5 — 无障碍设计（WCAG 2.1 AA）端到端 BDD 验收测试。

严格遵循 R6 模板规范与显式 ``@scenario`` 绑定，按需标注 ``@pytest.mark.database`` /
``@pytest.mark.redis``（17 条纯内存/CLI/PDF/收尾场景零外部依赖不连坐 skip），禁用 ``unittest.mock``。
全部异步步骤统一经文件级共享事件循环 ``_shared_loop().run_until_complete()`` 执行，
CLI 场景严禁调用 ``main_cli.main()``（规避 ``7-4-DF1`` ``load_dotenv`` 环境污染）。

Run with:
    poetry run pytest tests/acceptance/test_acceptance_accessibility.py -v
"""

from __future__ import annotations

import ast
import asyncio
import json
import math
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from pydantic import BaseModel
from pytest_bdd import given, scenario, then, when
from sqlalchemy import Table, delete, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine
from typer.testing import CliRunner

from src.application.ports.brand_template import COLOR_SCHEME_PRESETS
from src.application.ports.pdf_report import BrandRenderSpec
from src.application.services.accessibility_service import AccessibilityService
from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.exceptions import EntityValidationError, NotFoundError, ValidationError
from src.domain.ports.resolver import get_resolver
from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import (
    DUAL_ENCODED_STATUS_CODES,
    HTML_AUDIT_RULE_IDS,
    AuditSeverity,
    ColorVisionMode,
    ContrastTarget,
    WcagLevel,
)
from src.domain.value_objects.markdown_report import MarkdownReportDocument, ReportBlock, ReportSection
from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor
from src.infrastructure.config.auth import load_auth_config
from src.infrastructure.config.postgresql import PostgreSQLConfig
from src.infrastructure.config.redis import RedisConfig
from src.infrastructure.reporting.reportlab_pdf_renderer import ReportLabPdfRenderer
from src.infrastructure.security.jwt_service import JWTService
from src.infrastructure.storage.postgresql.models.accessibility_preference import (
    AccessibilityPreferenceModel,
)
from src.infrastructure.storage.postgresql.models.outbox import Base
from src.infrastructure.storage.postgresql.repository.accessibility_preference_repository import (
    PostgreSQLAccessibilityPreferenceRepository,
)
from src.infrastructure.storage.redis.key_builder import build_key
from src.infrastructure.storage.redis.redis_manager import RedisManager
from src.interfaces.adapters.accessibility_adapter import AccessibilityAdapter
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware
from src.interfaces.cli.main import create_cli_app
from tests.integration.test_integration_accessibility import build_benchmark_50kb_html

pytestmark = [pytest.mark.xdist_group("accessibility-acceptance")]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_STORY_PATH = _REPO_ROOT / "_bmad-output" / "implementation-artifacts" / "stories" / "7-5-accessibility-design-wcag.md"
_FEATURE_FILE = "test_acceptance_accessibility.feature"
_FEATURE_PATH = Path(__file__).resolve().with_name(_FEATURE_FILE)
_EXPECTED_SCENARIO_COUNT = 23
_TEST_JWT_SECRET = "sisys-accessibility-acceptance-test-secret-min-32-chars"  # pragma: allowlist secret
_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))
_P95_BUDGET_MS = 100.0 * _PARALLELISM
_ANSI_CSI = "\x1b["

# ===================================================================
# AC-9 交付物清单常量（与 Story File List 五节双向对账）
# ===================================================================

_CREATED_SRC_AND_MIGRATION: tuple[str, ...] = (
    "deploy/postgresql/alembic/versions/021_accessibility_preferences.py",
    "src/domain/value_objects/accessibility.py",
    "src/domain/entities/accessibility_preference.py",
    "src/domain/services/wcag_compliance_service.py",
    "src/domain/ports/accessibility_preference_repository.py",
    "src/domain/ports/html_accessibility_auditor.py",
    "src/application/ports/accessibility.py",
    "src/application/services/accessibility_service.py",
    "src/infrastructure/storage/postgresql/models/accessibility_preference.py",
    "src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py",
    "src/infrastructure/accessibility/__init__.py",
    "src/infrastructure/accessibility/bs4_html_auditor.py",
    "src/infrastructure/config/accessibility.py",
    "src/interfaces/adapters/__init__.py",
    "src/interfaces/adapters/accessibility_adapter.py",
    "src/interfaces/api/accessibility.py",
    "src/interfaces/cli/formatters/accessible_formatter.py",
    "src/interfaces/cli/controllers/accessibility_controller.py",
    "src/interfaces/cli/commands/accessibility_commands.py",
)

_MODIFIED_SRC: tuple[str, ...] = (
    "src/composition_root.py",
    "src/entrypoints/api_app.py",
    "src/infrastructure/storage/postgresql/models/__init__.py",
    "src/infrastructure/reporting/reportlab_pdf_renderer.py",
    "src/interfaces/api/exception_handlers.py",
    "src/interfaces/cli/_params.py",
    "src/interfaces/cli/formatters/__init__.py",
    "src/interfaces/cli/main.py",
)

_MODIFIED_DOCS: tuple[str, ...] = (
    "docs/api/openapi.yaml",
    "docs/architecture/architecture.md",
    "docs/architecture/interface-design.md",
)

_CREATED_TESTS: tuple[str, ...] = (
    "tests/contracts/test_port_contract_accessibility.py",
    "tests/contracts/test_api_contract_accessibility.py",
    "tests/unit/domain/services/test_wcag_compliance_service.py",
    "tests/unit/domain/entities/test_accessibility_preference.py",
    "tests/unit/infrastructure/storage/test_accessibility_preference_repository.py",
    "tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py",
    "tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py",
    "tests/unit/application/services/test_accessibility_service.py",
    "tests/unit/interfaces/adapters/test_accessibility_adapter.py",
    "tests/unit/interfaces/api/test_accessibility_routes.py",
    "tests/unit/interfaces/cli/test_accessibility_commands.py",
    "tests/integration/test_integration_accessibility.py",
    "tests/unit/architecture/test_arch_accessibility.py",
    "tests/acceptance/test_acceptance_accessibility.feature",
    "tests/acceptance/test_acceptance_accessibility.py",
)

_MODIFIED_TESTS: tuple[str, ...] = (
    "tests/unit/interfaces/api/test_app.py",
    "tests/unit/interfaces/api/test_exception_handlers.py",
    "tests/unit/interfaces/cli/test_cli_framework.py",
)

# ===================================================================
# 文件级共享事件循环、缓存双清与隔离清理工具
# ===================================================================

_LOOP: asyncio.AbstractEventLoop | None = None
_ALEMBIC_INI_PATH = _REPO_ROOT / "deploy" / "postgresql" / "alembic" / "alembic.ini"
_PG_MIGRATION_DONE: bool = False


def _shared_loop() -> asyncio.AbstractEventLoop:
    """返回文件级共享事件循环，规避跨场景 Event loop is closed。"""
    global _LOOP
    if _LOOP is None or _LOOP.is_closed():
        _LOOP = asyncio.new_event_loop()
    asyncio.set_event_loop(_LOOP)
    return _LOOP


def _fresh_peer() -> str:
    """生成互不碰撞的随机 RFC 2544 测试 IP，杜绝多进程并发踩踏同一限流桶。"""
    val = uuid4().int
    third = (val >> 8) & 0xFF
    fourth = (val & 0xFE) | 1
    return f"198.18.{third}.{fourth}"


def _pg_url() -> URL:
    """经 SQLAlchemy ``URL.create`` 安全构造 PostgreSQL asyncpg 连接 URL。"""
    cfg = PostgreSQLConfig.from_env()
    return URL.create(
        drivername="postgresql+asyncpg",
        username=cfg.username,
        password=cfg.password,
        host=cfg.host,
        port=cfg.port,
        database=cfg.database,
    )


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
)


def _stash_isolated_singletons() -> dict[str, Any]:
    """暂存受 env/连接池影响的 14 个 SINGLETON 并从 resolver 弹出（绝不关闭旧池、不触碰事件处理器）。"""
    instances: dict[str, Any] = getattr(get_resolver(), "_instances", {})
    stashed: dict[str, Any] = {}
    for name in _ACCESSIBILITY_ISOLATED_PORTS:
        if name in instances:
            stashed[name] = instances.pop(name)
    return stashed


async def _close_new_pools_only(stashed: dict[str, Any]) -> None:
    """仅关闭本场景新建的 Redis/PG 连接池（cur is not saved）。"""
    resolver = get_resolver()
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


def _restore_isolated_singletons(stashed: dict[str, Any], *, close_new_pools: bool) -> None:
    """按需关闭本场景新建连接池，随后精确恢复 14 端口原单例映射（禁全量 clear_singleton/clear_scoped）。"""
    try:
        if close_new_pools:
            _shared_loop().run_until_complete(_close_new_pools_only(stashed))
    finally:
        instances: dict[str, Any] = getattr(get_resolver(), "_instances", {})
        for name in _ACCESSIBILITY_ISOLATED_PORTS:
            if name in stashed:
                instances[name] = stashed[name]
            else:
                instances.pop(name, None)


async def _assert_redis_pool_clean() -> None:
    """轻量校验共享 Redis 连接池在用连接数归零并验证池健康可用（避免拉满 100 条 TCP 连接）。"""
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


def _delete_pg_rows_sync(user_ids: list[UUID]) -> None:
    """按精确 user_id 定向删除偏好行（同步封装供 teardown 调用）。"""
    if not user_ids:
        return

    async def _do() -> None:
        engine = create_async_engine(_pg_url())
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    delete(AccessibilityPreferenceModel).where(AccessibilityPreferenceModel.user_id.in_(user_ids))
                )
        finally:
            await engine.dispose()

    _shared_loop().run_until_complete(_do())


def _delete_redis_keys_sync(keys: list[str]) -> None:
    """经精确键名删除网关限流键（同步封装供 teardown 调用）。"""
    if not keys:
        return

    async def _do() -> None:
        mgr = RedisManager(RedisConfig.from_env())
        try:
            await mgr.get_client().delete(*keys)
        finally:
            await mgr.close()

    _shared_loop().run_until_complete(_do())


def _prepare_live_app(context: dict[str, Any], *, uses_external_io: bool = True) -> FastAPI:
    """按固定顺序：兜底 JWT_SECRET_KEY -> 定向暂存弹出 14 端口 -> create_app() 装配真实应用。"""
    mp: pytest.MonkeyPatch = context["mp"]
    if len(os.environ.get("JWT_SECRET_KEY", "")) < 32:
        mp.setenv("JWT_SECRET_KEY", _TEST_JWT_SECRET)
    if context["stashed_singletons"] is None:
        context["stashed_singletons"] = _stash_isolated_singletons()
    context["close_new_pools"] = context["close_new_pools"] or uses_external_io
    from src.entrypoints.api_app import create_app

    return create_app()


def _issue_token_headers(
    context: dict[str, Any],
    user_id: UUID,
    peer: str,
    *,
    register_redis_cleanup: bool = True,
    username: str = "a11y_acc_user",
) -> dict[str, str]:
    """签发真实 Bearer JWT，并在需要时登记 ip/user 双层限流键清理。"""
    token = JWTService(load_auth_config()).create_access_token(
        user_id=user_id,
        username=username,
        roles=["analyst"],
    )
    if register_redis_cleanup:
        keys = [
            build_key("gateway_ratelimit", f"ip:{peer}"),
            build_key("gateway_ratelimit", f"user:{user_id}"),
        ]
        context["cleanup"].append(lambda ks=keys: _delete_redis_keys_sync(ks))
    return {"Authorization": f"Bearer {token}"}


def _parse_file_list_section(heading_prefix: str) -> list[str]:
    """解析 Story File List 中指定无复选框分节下的反引号文件路径列表。"""
    story_text = _STORY_PATH.read_text(encoding="utf-8")
    idx = story_text.find(heading_prefix)
    assert idx != -1, f"Story File List 缺少分节: {heading_prefix}"
    tail = story_text[idx:]
    lines = tail.splitlines()[1:]
    paths: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if paths:
                break
            continue
        if stripped.startswith("**") or stripped.startswith("---"):
            break
        m = re.match(r"^-\s+`([^`]+)`", stripped)
        if m:
            paths.append(m.group(1))
    return paths


@pytest.fixture
def context() -> Iterator[dict[str, Any]]:
    """每场景独立上下文与确定性逆序清理夹具（14 端口定向暂存恢复，零污染同 worker 其他测试）。"""
    mp = pytest.MonkeyPatch()
    ctx: dict[str, Any] = {
        "mp": mp,
        "cleanup": [],
        "stashed_singletons": None,
        "close_new_pools": False,
        "used_cli_asyncio_run": False,
    }
    try:
        yield ctx
    finally:
        errors: list[Exception] = []
        for fn in reversed(ctx["cleanup"]):
            try:
                fn()
            except Exception as exc:
                errors.append(exc)
        mp.undo()
        if ctx["stashed_singletons"] is not None:
            _restore_isolated_singletons(ctx["stashed_singletons"], close_new_pools=ctx["close_new_pools"])
        if ctx["used_cli_asyncio_run"]:
            asyncio.set_event_loop(_shared_loop())
        if errors:
            raise errors[0]


# ===================================================================
# 显式 @scenario 绑定（23 条场景，按需标 database / redis）
# ===================================================================


@scenario(_FEATURE_FILE, "S-01 WCAG 2.1 对比度精确计算、未舍入边界与旧 UX 色值勘误判别")
def test_s01_wcag_contrast_engine() -> None:
    """AC-1: WCAG 2.1 对比度精确计算与未舍入边界。"""


@scenario(_FEATURE_FILE, "S-02 查询三套权威设计令牌并逐对自证文本与非文本对比度及快捷键目录")
def test_s02_design_token_palettes() -> None:
    """AC-1: 三套权威色板与 8 项快捷键目录。"""


@scenario(_FEATURE_FILE, "S-03 AccessibilityAdapter 9 态双重编码、未知态兜底与四级屏幕阅读器错误摘要")
def test_s03_accessibility_adapter() -> None:
    """AC-2: 双重编码与四级屏幕阅读器错误摘要。"""


@scenario(_FEATURE_FILE, "S-04 异常处理器 422 Pydantic 校验错误响应头一致性验收")
def test_s04_exception_handler_422_header() -> None:
    """AC-2: 422 响应头 X-Error-Code 一致性。"""


@scenario(_FEATURE_FILE, "S-05 异常处理器 500 未预期错误响应体与追踪头一致性验收")
def test_s05_exception_handler_500_consistency() -> None:
    """AC-2: 500 响应体 request_id/context 与追踪头一致性。"""


@scenario(_FEATURE_FILE, "S-06 合规完整 HTML 文档通过全部 10 条 WCAG 2.1 AA 静态规则")
def test_s06_html_audit_compliant_document() -> None:
    """AC-3: 合规 HTML 文档 10 规则全通过。"""


@scenario(_FEATURE_FILE, "S-07 含 5 类 ERROR 违规的 HTML 文档精确按 rule_id 集合定位")
def test_s07_html_audit_five_errors() -> None:
    """AC-3: 5 类 ERROR 违规精准定位。"""


@scenario(_FEATURE_FILE, "S-08 仅含标题跳级 WARNING 违规的 HTML 文档不阻断通过状态")
def test_s08_html_audit_warning_only() -> None:
    """AC-3: 仅 WARNING 不阻断 passed=True。"""


@scenario(_FEATURE_FILE, "S-09 HTML 片段不触发 lxml 伪标签误报且纯文本零适用规则不除零")
def test_s09_html_audit_fragment_inapplicable() -> None:
    """AC-3: HTML 片段与零适用规则防除零。"""


@pytest.mark.database
@scenario(_FEATURE_FILE, "S-10 真实 PostgreSQL 用户无障碍偏好默认读取、两次更新保留创建时间与重置")
def test_s10_pg_preference_lifecycle() -> None:
    """AC-4: 真实 PG 偏好生命周期。"""


@scenario(_FEATURE_FILE, "S-11 偏好实体不变量拦截非法缩放、焦点环宽度、旧色觉值与倒挂时间并归一非 UTC 时间")
def test_s11_preference_entity_invariants() -> None:
    """AC-4: 实体不变量与 UTC 归一化。"""


@pytest.mark.database
@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-12 已认证用户通过 REST API 完成偏好读写重置并验证双用户隔离")
def test_s12_rest_preferences_and_isolation() -> None:
    """AC-5: REST 偏好 CRUD 与用户隔离。"""


@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-13 已认证用户调用令牌查询、对比度与白标校验及 HTML 审计端点均返回 200")
def test_s13_rest_tokens_contrast_html() -> None:
    """AC-5: REST 令牌、对比度/白标校验与 HTML 审计。"""


@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-14 未认证请求访问无障碍受保护端点返回 401 EXCEPTION_205")
def test_s14_rest_unauthorized_401() -> None:
    """AC-5: 未认证 401 EXCEPTION_205。"""


@pytest.mark.database
@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-15 非法参数、空更新与数值越界精准区分两类 400 EXCEPTION_201 与 EXCEPTION_242")
def test_s15_rest_validation_400_distinction() -> None:
    """AC-5: 两类 400 EXCEPTION_201 与 EXCEPTION_242 精确区分。"""


@scenario(_FEATURE_FILE, "S-16 携带有效令牌的查询串注入请求被网关拦截返回 403 EXCEPTION_503")
def test_s16_rest_gateway_injection_403() -> None:
    """AC-5: 网关注入拦截 403 EXCEPTION_503。"""


@scenario(_FEATURE_FILE, "S-17 NO_COLOR 非空生效与 FORCE_COLOR 并存时抑制全部 ANSI 转义码")
def test_s17_cli_no_color_suppression() -> None:
    """AC-6: CLI NO_COLOR 抑制 ANSI（含阳性对照）。"""


@scenario(_FEATURE_FILE, "S-18 CLI --format accessible 线性输出与 sisys accessibility 三条子命令离线执行")
def test_s18_cli_accessible_format_and_commands() -> None:
    """AC-6: CLI accessible 格式与 3 条离线子命令。"""


@scenario(_FEATURE_FILE, "S-19 CLI audit-html --dry-run 零磁盘 IO 短路与缺失/超大/非 UTF-8 文件守卫")
def test_s19_cli_audit_html_guards() -> None:
    """AC-6: audit-html --dry-run 与三步文件守卫。"""


@scenario(_FEATURE_FILE, "S-20 ReportLab PDF 默认态与三套白标预设包含无障碍元数据且配色审计匹配真值矩阵")
def test_s20_pdf_metadata_and_brand_audit() -> None:
    """AC-7: PDF 无障碍元数据与白标配色真值矩阵。"""


@pytest.mark.database
@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-21 50KB HTML 审计与令牌接口 P95 低于 100ms 且 50 路并发连接池零泄漏")
def test_s21_performance_and_concurrency() -> None:
    """AC-8: P95 < 100ms 与 50 并发连接池零泄漏。"""


@scenario(_FEATURE_FILE, "S-22 收尾验收 1 源码迁移与修改源码及文档交付清单与 Story File List 双向一致")
def test_s22_deliverables_source_and_docs_checklist() -> None:
    """AC-9: 源码、迁移与文档清单双向对账。"""


@scenario(_FEATURE_FILE, "S-23 收尾验收 2 测试文件完成清单双向一致且全部新增测试可收集与场景全量绑定")
def test_s23_deliverables_tests_checklist() -> None:
    """AC-9: 测试清单双向对账与收集校验。"""


# ===================================================================
# 按需外部依赖前置（Given）
# ===================================================================


@given("真实 PostgreSQL 服务可用且迁移 021 已就绪")
def given_pg_ready(context: dict[str, Any]) -> None:
    """按需探活真实 PG 并按 Alembic 迁移优先、失败回退 create_all 确保表就绪（不可达动态 skip）。"""
    global _PG_MIGRATION_DONE
    table = AccessibilityPreferenceModel.__table__
    assert isinstance(table, Table)

    async def _probe_connectivity() -> None:
        engine = create_async_engine(_pg_url(), pool_pre_ping=True)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        finally:
            await engine.dispose()

    async def _ensure_table_fallback() -> None:
        engine = create_async_engine(_pg_url(), pool_pre_ping=True)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=[table], checkfirst=True))
        finally:
            await engine.dispose()

    try:
        _shared_loop().run_until_complete(_probe_connectivity())
    except Exception as exc:
        pytest.skip(f"PostgreSQL 不可达，动态跳过数据库验收场景: {exc}")

    if _PG_MIGRATION_DONE:
        return

    cfg = PostgreSQLConfig.from_env()
    alembic_env = dict(os.environ)
    alembic_env.update(
        {
            "POSTGRES_HOST": cfg.host,
            "POSTGRES_PORT": str(cfg.port),
            "POSTGRES_USERNAME": cfg.username,
            "POSTGRES_PASSWORD": cfg.password,
            "POSTGRES_DATABASE": cfg.database,
        }
    )
    migrated = False
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(_ALEMBIC_INI_PATH), "upgrade", "head"],
            cwd=str(_REPO_ROOT),
            env=alembic_env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        migrated = proc.returncode == 0
    except Exception:
        migrated = False

    if not migrated:
        _shared_loop().run_until_complete(_ensure_table_fallback())
    _PG_MIGRATION_DONE = True


@given("真实 Redis 服务可用")
def given_redis_ready(context: dict[str, Any]) -> None:
    """按需探活真实 Redis 服务（不可达动态 skip）。"""

    async def _probe() -> None:
        mgr = RedisManager(RedisConfig.from_env())
        try:
            await mgr.get_client().ping()
        finally:
            await mgr.close()

    try:
        _shared_loop().run_until_complete(_probe())
    except Exception as exc:
        pytest.skip(f"Redis 不可达，动态跳过 Redis 验收场景: {exc}")


# ===================================================================
# AC-1 步骤实现（S-01 / S-02）
# ===================================================================


@when("计算标准参考色值与 UX 旧色值的 WCAG 2.1 对比度")
def when_compute_wcag_contrasts(context: dict[str, Any]) -> None:
    """When 步骤：计算标准参考色值与 UX 旧色值的 WCAG 2.1 对比度。"""
    svc = WcagComplianceService()
    context["s01"] = {
        "bw": svc.evaluate_contrast("#FFFFFF", "#000000"),
        "w3c": svc.evaluate_contrast("#767676", "#FFFFFF"),
        "boundary": svc.evaluate_contrast("#767776", "#FFFFFF"),
        "ux_blue": svc.evaluate_contrast("#1890FF", "#FFFFFF"),
        "ux_warn": svc.evaluate_contrast("#B86E00", "#FFFFFF"),
    }


@then("精确比值与未舍入边界判别全部符合 WCAG 2.1 标准且旧 UX 不达标色值被准确拒绝")
def then_verify_wcag_contrasts(context: dict[str, Any]) -> None:
    """Then 步骤：精确比值与未舍入边界判别全部符合 WCAG 2.1 标准且旧 UX 不达标色值被准确拒绝。"""
    res = context["s01"]
    assert res["bw"].ratio == 21.0 and res["bw"].passes_aaa is True
    assert res["w3c"].ratio == 4.54 and res["w3c"].passes_aa is True
    assert res["boundary"].exact_ratio < 4.5 and res["boundary"].ratio == 4.5 and res["boundary"].passes_aa is False
    assert res["ux_blue"].ratio == 3.24 and res["ux_blue"].passes_aa is False
    assert res["ux_warn"].ratio == 3.99 and res["ux_warn"].passes_aa is False


@when("查询 light、dark、high-contrast 三套设计令牌目录")
def when_query_three_palettes(context: dict[str, Any]) -> None:
    """When 步骤：查询 light、dark、high-contrast 三套设计令牌目录。"""
    svc = WcagComplianceService()
    context["s02_svc"] = svc
    context["s02_palettes"] = {t: svc.get_token_palette(t) for t in ("light", "dark", "high-contrast")}


@then("三套色板的全部文本对与非文本焦点环边框均经实测达标且包含完整 8 项快捷键与闪烁频率规范")
def then_verify_three_palettes(context: dict[str, Any]) -> None:
    """Then 步骤：三套色板的全部文本对与非文本焦点环边框均经实测达标且包含完整 8 项快捷键与闪烁频率规范。"""
    svc: WcagComplianceService = context["s02_svc"]
    for theme, pal in context["s02_palettes"].items():
        c = pal.colors
        for bg_key in ("bg_primary", "bg_surface"):
            for fg_key in ("text_primary", "text_body", "text_secondary", "brand_primary", "brand_hover"):
                ev = svc.evaluate_contrast(c[fg_key], c[bg_key], ContrastTarget.NORMAL_TEXT)
                assert ev.passes_aaa if theme == "high-contrast" else ev.passes_aa
            for ui_key in ("focus_ring", "border_ui"):
                assert svc.evaluate_contrast(c[ui_key], c[bg_key], ContrastTarget.UI_COMPONENT).passes_aa
        assert len(pal.shortcuts) == 8
        assert pal.max_flash_frequency_hz == 3
        assert pal.focus_ring_width_px == 2


# ===================================================================
# AC-2 步骤实现（S-03 / S-04 / S-05）
# ===================================================================


@when("使用无障碍入站适配器编码 9 种标准状态与未知状态并格式化四级错误载荷")
def when_run_accessibility_adapter(context: dict[str, Any]) -> None:
    """When 步骤：使用无障碍入站适配器编码 9 种标准状态与未知状态并格式化四级错误载荷。"""
    adapter = AccessibilityAdapter()
    context["s03_statuses"] = [adapter.encode_status(c) for c in DUAL_ENCODED_STATUS_CODES]
    context["s03_dark"] = [adapter.encode_status(c, theme="dark") for c in DUAL_ENCODED_STATUS_CODES]
    context["s03_hc"] = [adapter.encode_status(c, high_contrast=True) for c in DUAL_ENCODED_STATUS_CODES]
    context["s03_unknown"] = adapter.encode_status("unrecognized")
    context["s03_errors"] = [
        adapter.format_error_for_screen_reader(
            {
                "error": {
                    "code": "EXCEPTION_201",
                    "message": "Validation error",
                    "context": {"validation_errors": [{"field": "theme", "message": "无效"}]},
                },
                "request_id": "r1",
            }
        ),
        adapter.format_error_for_screen_reader(
            {
                "error": {
                    "code": "EXCEPTION_201",
                    "message": "Data validation error",
                    "context": {"errors": [{"loc": ("body", "html"), "msg": "missing"}]},
                },
                "request_id": "r2",
            }
        ),
        adapter.format_error_for_screen_reader(
            {
                "error": {
                    "code": "EXCEPTION_201",
                    "message": "空对象",
                    "context": {"field": "body", "reason": "empty_updates"},
                },
                "request_id": "r3",
            }
        ),
        adapter.format_error_for_screen_reader(
            {
                "error": {
                    "code": "EXCEPTION_242",
                    "message": "缩放越界",
                    "context": {"entity": "AccessibilityPreference", "field": "font_scale_percent", "value": "250"},
                },
                "request_id": "r4",
            }
        ),
    ]


@then("所有状态均具非颜色语义符号与 ARIA 属性且四级错误链完整输出可读中文播报摘要")
def then_verify_accessibility_adapter(context: dict[str, Any]) -> None:
    """Then 步骤：所有状态均具非颜色语义符号与 ARIA 属性且四级错误链完整输出可读中文播报摘要。"""
    for st in context["s03_statuses"]:
        assert st.symbol and st.label_zh and st.label_en and st.contrast_ratio >= 4.5
        assert st.aria_role in ("status", "alert") and st.aria_live in ("polite", "assertive")
    assert all(st.contrast_ratio >= 6.85 for st in context["s03_dark"])
    assert context["s03_dark"][0].background == "#162312"
    assert all(st.contrast_ratio >= 7.0 for st in context["s03_hc"])
    assert context["s03_unknown"].status_code == "unknown" and context["s03_unknown"].symbol == "?"
    for err in context["s03_errors"]:
        assert err["role"] == "alert" and err["aria_live"] == "assertive"
        assert len(err["field_errors"]) == 1
        assert "请求追踪编号" in err["announcement"]


@when("向最小真实 FastAPI 探针触发 PydanticValidationError")
def when_probe_422(context: dict[str, Any]) -> None:
    """When 步骤：向最小真实 FastAPI 探针触发 PydanticValidationError。"""

    class _ProbeIn(BaseModel):
        count: int

    probe_app = FastAPI()
    probe_app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(probe_app)

    @probe_app.get("/probe-422")
    async def _trigger_422() -> dict[str, int]:
        _ProbeIn.model_validate({"count": "not-int"})
        return {"count": 0}

    async def _call() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=probe_app),
            base_url="http://testserver",
        ) as client:
            return await client.get("/probe-422")

    context["s04_resp"] = _shared_loop().run_until_complete(_call())


@then("探针返回 422 且响应头包含 X-Error-Code 为 EXCEPTION_201")
def then_verify_probe_422(context: dict[str, Any]) -> None:
    """Then 步骤：探针返回 422 且响应头包含 X-Error-Code 为 EXCEPTION_201。"""
    resp: httpx.Response = context["s04_resp"]
    assert resp.status_code == 422
    assert resp.headers.get("x-error-code") == "EXCEPTION_201"
    body = resp.json()
    assert body["error"]["code"] == "EXCEPTION_201"
    assert "errors" in body["error"]["context"]


@when("向最小真实 FastAPI 探针触发未预期运行时异常")
def when_probe_500(context: dict[str, Any]) -> None:
    """When 步骤：向最小真实 FastAPI 探针触发未预期运行时异常。"""
    probe_app = FastAPI()
    probe_app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(probe_app)

    @probe_app.get("/probe-500")
    async def _trigger_500() -> dict[str, str]:
        raise RuntimeError("unexpected acceptance boom")

    async def _call() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=probe_app, raise_app_exceptions=False),
            base_url="http://testserver",
        ) as client:
            return await client.get("/probe-500", headers={"X-Request-ID": "acc-trace-500"})

    context["s05_resp"] = _shared_loop().run_until_complete(_call())


@then("探针返回 500 且响应体包含 request_id 与空 context 且响应头包含 X-Error-Code 与 X-Request-ID")
def then_verify_probe_500(context: dict[str, Any]) -> None:
    """Then 步骤：探针返回 500 且响应体包含 request_id 与空 context 且响应头包含 X-Error-Code 与 X-Request-ID。"""
    resp: httpx.Response = context["s05_resp"]
    assert resp.status_code == 500
    assert resp.headers.get("x-error-code") == "EXCEPTION_999"
    assert resp.headers.get("x-request-id") == "acc-trace-500"
    assert resp.json() == {
        "error": {"code": "EXCEPTION_999", "message": "Internal server error", "context": {}},
        "request_id": "acc-trace-500",
    }


# ===================================================================
# AC-3 步骤实现（S-06 / S-07 / S-08 / S-09）
# ===================================================================


@when("审计包含装饰图空 alt 与现代 focus-visible 样式的合规完整 HTML 文档")
def when_audit_compliant_html(context: dict[str, Any]) -> None:
    """When 步骤：审计包含装饰图空 alt 与现代 focus-visible 样式的合规完整 HTML 文档。"""
    auditor = BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService())
    html = build_benchmark_50kb_html()
    context["s06_report"] = _shared_loop().run_until_complete(auditor.audit(html, level=WcagLevel.AA))


@then("审计报告通过且通过率为 100 且 10 条规则全部适用且零不适用规则")
def then_verify_compliant_html(context: dict[str, Any]) -> None:
    """Then 步骤：审计报告通过且通过率为 100 且 10 条规则全部适用且零不适用规则。"""
    rep = context["s06_report"]
    assert rep.passed is True
    assert rep.pass_rate == 100.0
    assert rep.checked_rules == HTML_AUDIT_RULE_IDS
    assert rep.inapplicable_rules == ()
    assert rep.issues == ()


@when("审计包含 5 类明确 WCAG 错误违规的完整 HTML 文档")
def when_audit_five_errors_html(context: dict[str, Any]) -> None:
    """When 步骤：审计包含 5 类明确 WCAG 错误违规的完整 HTML 文档。"""
    auditor = BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService())
    html = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <title>违规测试页</title>
  <style>button:focus { outline: none; }</style>
</head>
<body>
  <a href="#main-area">跳至主内容</a>
  <nav><a href="/a">A</a></nav>
  <main id="main-area">
    <h1>标题</h1>
    <img src="x.png">
    <label><select><option>值</option></select></label>
    <button type="button">确定</button>
    <table><caption>仅标题无表头</caption><tr><td>1</td></tr></table>
    <p style="color: #1890FF; background-color: #FFFFFF;">低对比</p>
  </main>
</body>
</html>"""
    context["s07_report"] = _shared_loop().run_until_complete(auditor.audit(html, level=WcagLevel.AA))


@then("审计报告不通过且检出的违规 rule_id 集合与预期 5 项完全一致")
def then_verify_five_errors_html(context: dict[str, Any]) -> None:
    """Then 步骤：审计报告不通过且检出的违规 rule_id 集合与预期 5 项完全一致。"""
    rep = context["s07_report"]
    assert rep.passed is False
    assert {i.rule_id for i in rep.issues} == {
        "wcag-1.1.1-img-alt",
        "wcag-1.3.1-form-label",
        "wcag-1.3.1-table-headers",
        "wcag-2.4.7-focus-outline",
        "wcag-1.4.3-inline-contrast",
    }


@when("审计仅存在 h1 直接跳 h3 警告且其余规则全合规的 HTML 文档")
def when_audit_warning_only_html(context: dict[str, Any]) -> None:
    """When 步骤：审计仅存在 h1 直接跳 h3 警告且其余规则全合规的 HTML 文档。"""
    auditor = BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService())
    html = """<!DOCTYPE html><html lang="zh-CN"><head><title>警告测试</title></head>
<body><main><h1>主标题</h1><h3>跳级标题</h3></main></body></html>"""
    context["s08_report"] = _shared_loop().run_until_complete(auditor.audit(html, level=WcagLevel.AA))


@then("审计报告仍通过且通过率为 100 且问题明细包含 warning 级 heading-order 提示")
def then_verify_warning_only_html(context: dict[str, Any]) -> None:
    """Then 步骤：审计报告仍通过且通过率为 100 且问题明细包含 warning 级 heading-order 提示。"""
    rep = context["s08_report"]
    assert rep.passed is True
    assert rep.pass_rate == 100.0
    assert len(rep.issues) == 1
    assert rep.issues[0].rule_id == "wcag-1.3.1-heading-order"
    assert rep.issues[0].severity is AuditSeverity.WARNING


@when("审计无 html 与 head 标签的 HTML 片段及纯文本段落片段")
def when_audit_fragments(context: dict[str, Any]) -> None:
    """When 步骤：审计无 html 与 head 标签的 HTML 片段及纯文本段落片段。"""
    auditor = BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService())
    context["s09_frag"] = _shared_loop().run_until_complete(
        auditor.audit('<!-- <html lang=""><head></head> --><img src="a.png" alt="ok">')
    )
    context["s09_plain"] = _shared_loop().run_until_complete(auditor.audit("<p>ok</p>"))


@then("不适用规则正确归入 inapplicable_rules 且零适用规则时通过率为 100 且不发生除零异常")
def then_verify_fragments(context: dict[str, Any]) -> None:
    """Then 步骤：不适用规则正确归入 inapplicable_rules 且零适用规则时通过率为 100 且不发生除零异常。"""
    frag = context["s09_frag"]
    assert "wcag-3.1.1-html-lang" in frag.inapplicable_rules
    assert "wcag-2.4.2-page-title" in frag.inapplicable_rules
    assert frag.passed is True

    plain = context["s09_plain"]
    assert plain.total_checks == 0
    assert plain.passed is True
    assert plain.pass_rate == 100.0


# ===================================================================
# AC-4 步骤实现（S-10 / S-11）
# ===================================================================


@when("对全新随机用户依次执行默认读取、两次局部更新与重置操作")
def when_pg_preference_lifecycle(context: dict[str, Any]) -> None:
    """When 步骤：对全新随机用户依次执行默认读取、两次局部更新与重置操作。"""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    uid = uuid4()
    context["cleanup"].append(lambda u=uid: _delete_pg_rows_sync([u]))

    async def _run() -> dict[str, Any]:
        engine = create_async_engine(_pg_url())
        sf = async_sessionmaker(engine, expire_on_commit=False)
        try:
            repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=lambda: sf)
            svc = AccessibilityService(
                preference_repository=repo,
                html_auditor=BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService()),
                wcag_service=WcagComplianceService(),
            )
            v0 = await svc.get_preferences(uid)
            raw_after_read = await repo.get_by_user_id(uid)
            v1 = await svc.update_preferences(uid, {"font_scale_percent": 125})
            v2 = await svc.update_preferences(uid, {"high_contrast": True})
            v3 = await svc.reset_preferences(uid)
            raw_after_reset = await repo.get_by_user_id(uid)
            return {
                "v0": v0,
                "raw_after_read": raw_after_read,
                "v1": v1,
                "v2": v2,
                "v3": v3,
                "raw_after_reset": raw_after_reset,
            }
        finally:
            await engine.dispose()

    context["s10"] = _shared_loop().run_until_complete(_run())


@then("默认读取零写库、二次更新保留首次创建时间且重置后恢复默认态")
def then_verify_pg_preference_lifecycle(context: dict[str, Any]) -> None:
    """Then 步骤：默认读取零写库、二次更新保留首次创建时间且重置后恢复默认态。"""
    d = context["s10"]
    assert d["v0"].is_default is True and d["v0"].preference.created_at == d["v0"].preference.updated_at
    assert d["raw_after_read"] is None
    assert d["v1"].is_default is False
    t1 = d["v1"].preference.created_at
    assert d["v2"].is_default is False
    assert d["v2"].preference.created_at == t1
    assert d["v2"].preference.updated_at >= t1
    assert d["v2"].preference.font_scale_percent == 125 and d["v2"].preference.high_contrast is True
    assert d["v3"].is_default is True and d["raw_after_reset"] is None


@when("构造越界与非法的无障碍偏好实体以及非 UTC 时区时间戳")
def when_construct_invalid_and_tz_entities(context: dict[str, Any]) -> None:
    """When 步骤：构造越界与非法的无障碍偏好实体以及非 UTC 时区时间戳。"""
    uid = uuid4()
    base = AccessibilityPreference.create_default(uid)
    errors: list[str] = []
    bad_calls = [
        lambda: base.with_updates(font_scale_percent=99),
        lambda: base.with_updates(font_scale_percent=201),
        lambda: base.with_updates(focus_ring_width_px=1),
        lambda: base.with_updates(focus_ring_width_px=7),
        lambda: base.with_updates(color_vision_mode=cast(ColorVisionMode, "high_contrast")),
        lambda: base.with_updates(color_vision_mode=cast(ColorVisionMode, "standard")),
        lambda: base.with_updates(high_contrast=True, now=base.created_at - timedelta(seconds=5)),
    ]
    for fn in bad_calls:
        try:
            fn()
        except EntityValidationError as exc:
            errors.append(exc.code)
    cst = datetime(2026, 12, 13, 20, 0, 0, tzinfo=timezone(timedelta(hours=8)))
    context["s11_codes"] = errors
    context["s11_norm"] = AccessibilityPreference.create_default(uid, now=cst)


@then("非法实体均抛出 EXCEPTION_242 且非 UTC aware 时间戳被规范归一为 UTC")
def then_verify_invalid_and_tz_entities(context: dict[str, Any]) -> None:
    """Then 步骤：非法实体均抛出 EXCEPTION_242 且非 UTC aware 时间戳被规范归一为 UTC。"""
    assert context["s11_codes"] == ["EXCEPTION_242"] * 7
    norm: AccessibilityPreference = context["s11_norm"]
    assert norm.created_at.tzinfo is UTC
    assert norm.created_at == datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)


# ===================================================================
# AC-5 步骤实现（S-12 / S-13 / S-14 / S-15 / S-16）
# ===================================================================


@when("用户 A 与用户 B 分别经真实 HTTP 端点读写与重置无障碍偏好")
def when_rest_preferences_isolation(context: dict[str, Any]) -> None:
    """When 步骤：用户 A 与用户 B 分别经真实 HTTP 端点读写与重置无障碍偏好。"""
    app = _prepare_live_app(context, uses_external_io=True)
    ua, ub = uuid4(), uuid4()
    context["cleanup"].append(lambda ids=[ua, ub]: _delete_pg_rows_sync(ids))
    peer = _fresh_peer()
    ha = _issue_token_headers(context, ua, peer, username="acc_user_a")
    hb = _issue_token_headers(context, ub, peer, username="acc_user_b")

    async def _run() -> dict[str, Any]:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer, 40000)),
            base_url="http://testserver",
        ) as client:
            a1 = await client.put(
                "/api/v1/accessibility/preferences",
                headers=ha,
                json={"high_contrast": True, "font_scale_percent": 150},
            )
            a2 = await client.put(
                "/api/v1/accessibility/preferences",
                headers=ha,
                json={"reduced_motion": True},
            )
            b0 = await client.get("/api/v1/accessibility/preferences", headers=hb)
            a_del = await client.delete("/api/v1/accessibility/preferences", headers=ha)
            return {"a1": a1, "a2": a2, "b0": b0, "a_del": a_del}

    context["s12"] = _shared_loop().run_until_complete(_run())


@then("用户 A 的更新仅对 A 可见、二次更新保留创建时间且时间戳为 Z 结尾 UTC")
def then_verify_rest_preferences_isolation(context: dict[str, Any]) -> None:
    """Then 步骤：用户 A 的更新仅对 A 可见、二次更新保留创建时间且时间戳为 Z 结尾 UTC。"""
    d = context["s12"]
    assert d["a1"].status_code == 200 and d["a2"].status_code == 200
    j1, j2 = d["a1"].json(), d["a2"].json()
    assert j1["created_at"].endswith("Z") and j2["updated_at"].endswith("Z")
    assert j2["created_at"] == j1["created_at"]
    assert j2["high_contrast"] is True and j2["reduced_motion"] is True
    assert d["b0"].status_code == 200 and d["b0"].json()["is_default"] is True
    assert d["a_del"].status_code == 200 and d["a_del"].json()["is_default"] is True


@when("已认证用户依次调用 tokens、pairs 与 brand_colors 对比度校验及含 script 标签的 HTML 审计端点")
def when_rest_tokens_contrast_html(context: dict[str, Any]) -> None:
    """When 步骤：已认证用户依次调用 tokens、pairs 与 brand_colors 对比度校验及含 script 标签的 HTML 审计端点。"""
    app = _prepare_live_app(context, uses_external_io=True)
    peer = _fresh_peer()
    headers = _issue_token_headers(context, uuid4(), peer, username="acc_s13")
    graphite = COLOR_SCHEME_PRESETS["graphite"]

    async def _run() -> dict[str, httpx.Response]:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer, 40000)),
            base_url="http://testserver",
        ) as client:
            r_tok = await client.get("/api/v1/accessibility/tokens?theme=dark", headers=headers)
            r_pairs = await client.post(
                "/api/v1/accessibility/validate/contrast",
                headers=headers,
                json={"pairs": [{"label": "btn", "foreground": "#0958D9", "background": "#FFFFFF"}]},
            )
            r_brand = await client.post(
                "/api/v1/accessibility/validate/contrast",
                headers=headers,
                json={
                    "brand_colors": {
                        "title_color": graphite.title_color,
                        "header_bg_color": graphite.header_bg_color,
                        "grid_color": graphite.grid_color,
                        "callout_bg_color": graphite.callout_bg_color,
                        "callout_text_color": graphite.callout_text_color,
                    }
                },
            )
            r_html = await client.post(
                "/api/v1/accessibility/validate/html",
                headers=headers,
                json={
                    "html": (
                        '<html lang="zh-CN"><head><title>ok</title></head>'
                        "<body><script>var x=1;</script><p>hi</p></body></html>"
                    )
                },
            )
            return {"tok": r_tok, "pairs": r_pairs, "brand": r_brand, "html": r_html}

    context["s13"] = _shared_loop().run_until_complete(_run())


@then("全部端点返回 200 且白标响应映射与布尔聚合符合契约且 HTML 审计不被网关误杀")
def then_verify_rest_tokens_contrast_html(context: dict[str, Any]) -> None:
    """Then 步骤：全部端点返回 200 且白标响应映射与布尔聚合符合契约且 HTML 审计不被网关误杀。"""
    d = context["s13"]
    assert d["tok"].status_code == 200
    tok_body = d["tok"].json()
    assert tok_body["theme"] == "dark"
    assert tok_body["statuses"][0]["foreground"] == tok_body["colors"]["status_success_fg"]
    assert tok_body["statuses"][0]["background"] == tok_body["colors"]["status_success_bg"]
    assert d["pairs"].status_code == 200 and d["pairs"].json()["all_passed_aa"] is True
    b = d["brand"].json()
    assert d["brand"].status_code == 200
    assert b["all_passed_aa"] is True and b["all_passed_aaa"] is False
    assert [item["label"] for item in b["results"]] == ["title_color", "header_bg_color", "callout_text_color"]
    assert b["grid_advisory"]["target"] == "ui_component"
    assert d["html"].status_code == 200 and d["html"].json()["passed"] is True


@when("未携带 Bearer Token 访问无障碍偏好端点")
def when_rest_unauth_401(context: dict[str, Any]) -> None:
    """When 步骤：未携带 Bearer Token 访问无障碍偏好端点。"""
    app = _prepare_live_app(context, uses_external_io=True)
    peer = _fresh_peer()
    ip_key = build_key("gateway_ratelimit", f"ip:{peer}")
    context["cleanup"].append(lambda ks=[ip_key]: _delete_redis_keys_sync(ks))

    async def _call() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer, 40000)),
            base_url="http://testserver",
        ) as client:
            return await client.get("/api/v1/accessibility/preferences")

    context["s14"] = _shared_loop().run_until_complete(_call())


@then("返回 401 且错误码为 EXCEPTION_205 且响应头携带 WWW-Authenticate Bearer")
def then_verify_rest_unauth_401(context: dict[str, Any]) -> None:
    """Then 步骤：返回 401 且错误码为 EXCEPTION_205 且响应头携带 WWW-Authenticate Bearer。"""
    resp: httpx.Response = context["s14"]
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "EXCEPTION_205"
    assert "bearer" in resp.headers.get("www-authenticate", "").lower()


@when("已认证用户分别提交未知键、非法主题、空对象、显式 null、空 HTML 与越界缩放值")
def when_rest_400_cases(context: dict[str, Any]) -> None:
    """When 步骤：已认证用户分别提交未知键、非法主题、空对象、显式 null、空 HTML 与越界缩放值。"""
    app = _prepare_live_app(context, uses_external_io=True)
    peer = _fresh_peer()
    headers = _issue_token_headers(context, uuid4(), peer, username="acc_s15")

    async def _run() -> dict[str, httpx.Response]:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer, 40000)),
            base_url="http://testserver",
        ) as client:
            return {
                "extra": await client.put(
                    "/api/v1/accessibility/preferences",
                    headers=headers,
                    json={"high_contrast": True, "bogus": 1},
                ),
                "bad_theme": await client.get("/api/v1/accessibility/tokens?theme=LIGHT", headers=headers),
                "empty_obj": await client.put("/api/v1/accessibility/preferences", headers=headers, json={}),
                "explicit_null": await client.put(
                    "/api/v1/accessibility/preferences", headers=headers, json={"high_contrast": None}
                ),
                "empty_html": await client.post("/api/v1/accessibility/validate/html", headers=headers, json={"html": "  "}),
                "out_of_range": await client.put(
                    "/api/v1/accessibility/preferences", headers=headers, json={"font_scale_percent": 250}
                ),
            }

    context["s15"] = _shared_loop().run_until_complete(_run())


@then("入口校验返回 400 EXCEPTION_201 且领域数值越界返回 400 EXCEPTION_242 且 context 结构精确区分")
def then_verify_rest_400_cases(context: dict[str, Any]) -> None:
    """Then 步骤：入口校验返回 400 EXCEPTION_201 且领域数值越界返回 400 EXCEPTION_242 且 context 结构精确区分。"""
    d = context["s15"]
    for key in ("extra", "bad_theme"):
        assert d[key].status_code == 400
        body = d[key].json()
        assert body["error"]["code"] == "EXCEPTION_201"
        assert "validation_errors" in body["error"]["context"]
    for key in ("empty_obj", "explicit_null", "empty_html"):
        assert d[key].status_code == 400
        body = d[key].json()
        assert body["error"]["code"] == "EXCEPTION_201"
        assert {"field", "reason"} <= set(body["error"]["context"].keys())
    assert d["out_of_range"].status_code == 400
    b242 = d["out_of_range"].json()
    assert b242["error"]["code"] == "EXCEPTION_242"
    assert {"entity", "field", "value"} <= set(b242["error"]["context"].keys())


@when("已认证用户携带 script 注入查询串访问令牌端点")
def when_rest_gateway_403(context: dict[str, Any]) -> None:
    # S-16：网关阶段 3 拦截零外部 IO，不登记 Redis/PG 清理
    """When 步骤：已认证用户携带 script 注入查询串访问令牌端点。"""
    app = _prepare_live_app(context, uses_external_io=False)
    peer = _fresh_peer()
    headers = _issue_token_headers(context, uuid4(), peer, register_redis_cleanup=False, username="acc_s16")

    async def _call() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer, 40000)),
            base_url="http://testserver",
        ) as client:
            return await client.get(
                "/api/v1/accessibility/tokens?theme=<script>alert(1)</script>",
                headers=headers,
            )

    context["s16"] = _shared_loop().run_until_complete(_call())


@then("网关拦截并返回 403 且错误码为 EXCEPTION_503")
def then_verify_rest_gateway_403(context: dict[str, Any]) -> None:
    """Then 步骤：网关拦截并返回 403 且错误码为 EXCEPTION_503。"""
    resp: httpx.Response = context["s16"]
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "EXCEPTION_503"


# ===================================================================
# AC-6 步骤实现（S-17 / S-18 / S-19）
# ===================================================================


@when("在 FORCE_COLOR=1 下分别以 NO_COLOR=1、NO_COLOR=0 与空 NO_COLOR 调用统一 CLI 帮助")
def when_cli_no_color(context: dict[str, Any]) -> None:
    """When 步骤：在 FORCE_COLOR=1 下分别以 NO_COLOR=1、NO_COLOR=0 与空 NO_COLOR 调用统一 CLI 帮助。"""
    mp: pytest.MonkeyPatch = context["mp"]
    runner = CliRunner()
    outputs: dict[str, str] = {}
    for label, val in (("one", "1"), ("zero", "0"), ("empty", "")):
        mp.setenv("FORCE_COLOR", "1")
        mp.setenv("NO_COLOR", val)
        app = create_cli_app(lambda _: None)
        res = runner.invoke(app, ["--help"], color=True)
        assert res.exit_code == 0
        outputs[label] = res.output
    context["s17"] = outputs


@then("NO_COLOR 非空时输出零 ANSI 序列而空串阳性对照确实包含 ANSI 转义码")
def then_verify_cli_no_color(context: dict[str, Any]) -> None:
    """Then 步骤：NO_COLOR 非空时输出零 ANSI 序列而空串阳性对照确实包含 ANSI 转义码。"""
    out = context["s17"]
    assert _ANSI_CSI not in out["one"]
    assert _ANSI_CSI not in out["zero"]
    assert _ANSI_CSI in out["empty"]


@when("通过统一 CLI 执行 tokens、check-contrast 与 audit-html 命令并使用 accessible 格式输出")
def when_cli_offline_subcommands(context: dict[str, Any], tmp_path: Path) -> None:
    """When 步骤：通过统一 CLI 执行 tokens、check-contrast 与 audit-html 命令并使用 accessible 格式输出。"""
    context["used_cli_asyncio_run"] = True
    from src.domain.ports.registry import _global_registry

    if _global_registry.get("agent_workflow_use_case") is None:
        from src.composition_root import bootstrap

        bootstrap()

    html_file = tmp_path / "sample.html"
    html_file.write_text('<html lang="zh-CN"><head><title>ok</title></head><body><p>ok</p></body></html>', encoding="utf-8")
    app = create_cli_app(get_resolver().resolve)
    runner = CliRunner()
    context["s18"] = {
        "tokens": runner.invoke(app, ["accessibility", "tokens", "--theme", "light", "--format", "accessible"]),
        "contrast": runner.invoke(
            app,
            [
                "accessibility",
                "check-contrast",
                "--fg",
                "#0958D9",
                "--bg",
                "#FFFFFF",
                "--format",
                "accessible",
            ],
        ),
        "audit": runner.invoke(
            app,
            ["accessibility", "audit-html", "--file", str(html_file), "--format", "accessible"],
        ),
    }


@then("三条命令均在零数据库环境下成功退出码 0 且 accessible 输出无竖线噪声并含双重编码结论")
def then_verify_cli_offline_subcommands(context: dict[str, Any]) -> None:
    """Then 步骤：三条命令均在零数据库环境下成功退出码 0 且 accessible 输出无竖线噪声并含双重编码结论。"""
    d = context["s18"]
    for key in ("tokens", "contrast", "audit"):
        assert d[key].exit_code == 0, d[key].output
        assert "|" not in d[key].output
        assert _ANSI_CSI not in d[key].output
    assert "[通过] PASS" in d["contrast"].output
    assert "[通过] PASS" in d["audit"].output


@when("对不存在路径执行 --dry-run 并对不存在文件、目录、超大文件与非 UTF-8 文件执行真实审计")
def when_cli_audit_html_guards(context: dict[str, Any], tmp_path: Path) -> None:
    """When 步骤：对不存在路径执行 --dry-run 并对不存在文件、目录、超大文件与非 UTF-8 文件执行真实审计。"""
    context["used_cli_asyncio_run"] = True
    calls: list[str] = []

    def _spy(name: str) -> Any:
        calls.append(name)
        return get_resolver().resolve(name)

    app = create_cli_app(_spy)
    runner = CliRunner()
    r_dry = runner.invoke(app, ["accessibility", "audit-html", "--file", "/missing_dry.html", "--dry-run", "--format", "json"])
    dry_calls = list(calls)

    huge = tmp_path / "huge.html"
    huge.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    bad_utf8 = tmp_path / "bad_utf8.html"
    bad_utf8.write_bytes(b"\xff\xfe<p>bad</p>")
    fifo_res = None
    if hasattr(os, "mkfifo"):
        fifo_path = tmp_path / "fifo_probe.html"
        os.mkfifo(fifo_path)
        fifo_res = runner.invoke(app, ["accessibility", "audit-html", "--file", str(fifo_path)])

    context["s19"] = {
        "dry": r_dry,
        "dry_calls": dry_calls,
        "missing": runner.invoke(app, ["accessibility", "audit-html", "--file", str(tmp_path / "none.html")]),
        "dir": runner.invoke(app, ["accessibility", "audit-html", "--file", str(tmp_path)]),
        "fifo": fifo_res,
        "huge": runner.invoke(app, ["accessibility", "audit-html", "--file", str(huge)]),
        "utf8": runner.invoke(app, ["accessibility", "audit-html", "--file", str(bad_utf8)]),
    }


@then("dry-run 零磁盘 IO 短路返回端口名且三步文件守卫分别抛出 EXCEPTION_202 与 EXCEPTION_201")
def then_verify_cli_audit_html_guards(context: dict[str, Any]) -> None:
    """Then 步骤：dry-run 零磁盘 IO 短路返回端口名且三步文件守卫分别抛出 EXCEPTION_202 与 EXCEPTION_201。"""
    d = context["s19"]
    assert d["dry"].exit_code == 0
    assert json.loads(d["dry"].output)["port"] == "accessibility_service"
    assert d["dry_calls"] == []
    for k in ("missing", "dir"):
        assert d[k].exit_code == 1
        assert isinstance(d[k].exception, NotFoundError) and d[k].exception.code == "EXCEPTION_202"
    if d["fifo"] is not None:
        assert d["fifo"].exit_code == 1
        assert isinstance(d["fifo"].exception, NotFoundError) and d["fifo"].exception.code == "EXCEPTION_202"
    for k in ("huge", "utf8"):
        assert d[k].exit_code == 1
        assert isinstance(d[k].exception, ValidationError) and d[k].exception.code == "EXCEPTION_201"


# ===================================================================
# AC-7 步骤实现（S-20）
# ===================================================================


@when("渲染默认态与三套白标预设 PDF 报告并对三套预设执行白标对比度审计")
def when_pdf_and_brand_audit(context: dict[str, Any]) -> None:
    """When 步骤：渲染默认态与三套白标预设 PDF 报告并对三套预设执行白标对比度审计。"""
    doc = MarkdownReportDocument(
        plan_id="33333333-4444-5555-6666-777777777777",
        title="SISYS 验收 PDF 无障碍报告",
        meta_rows=(("编制主题", "验收测试"),),
        sections=(ReportSection(title="1 结论", level=2, blocks=(ReportBlock(kind="paragraph", text="合规验证"),)),),
        toc_enabled=True,
    )
    renderer = ReportLabPdfRenderer()
    svc = AccessibilityService(
        preference_repository=PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=None),
        html_auditor=BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService()),
        wcag_service=WcagComplianceService(),
    )
    pdfs: dict[str, bytes] = {"default": renderer.render(doc)}
    audits: dict[str, Any] = {}
    for name, preset in COLOR_SCHEME_PRESETS.items():
        spec = BrandRenderSpec(
            font_name="STSong-Light",
            title_color=preset.title_color,
            header_bg_color=preset.header_bg_color,
            grid_color=preset.grid_color,
            callout_bg_color=preset.callout_bg_color,
            callout_text_color=preset.callout_text_color,
        )
        pdfs[name] = renderer.render(doc, brand=spec)
        audits[name] = svc.audit_brand_colors(
            {
                "title_color": preset.title_color,
                "header_bg_color": preset.header_bg_color,
                "grid_color": preset.grid_color,
                "callout_bg_color": preset.callout_bg_color,
                "callout_text_color": preset.callout_text_color,
            }
        )
    context["s20_pdfs"] = pdfs
    context["s20_audits"] = audits


@then("全部 PDF 字节流包含 Lang zh-CN 与 DisplayDocTitle true 且三套预设 AA/AAA 判定与真值矩阵完全一致")
def then_verify_pdf_and_brand_audit(context: dict[str, Any]) -> None:
    """Then 步骤：全部 PDF 字节流包含 Lang zh-CN 与 DisplayDocTitle true 且三套预设 AA/AAA 判定与真值矩阵完全一致。"""
    for label, raw in context["s20_pdfs"].items():
        assert b"/Lang (zh-CN)" in raw, f"{label} PDF 缺 /Lang (zh-CN)"
        assert b"/DisplayDocTitle true" in raw, f"{label} PDF 缺 /DisplayDocTitle true"
    expected = {"corporate-blue": (True, True), "burgundy": (True, True), "graphite": (True, False)}
    for name, (exp_aa, exp_aaa) in expected.items():
        res = context["s20_audits"][name]
        assert res.passed_aa is exp_aa and res.passed_aaa is exp_aaa
        assert res.grid_advisory.target is ContrastTarget.UI_COMPONENT and res.grid_advisory.exact_ratio < 3.0


# ===================================================================
# AC-8 步骤实现（S-21）
# ===================================================================


@when("采样 50KB HTML 静态审计与令牌接口 P95 并执行 50 路并发偏好读取")
def when_perf_and_concurrency(context: dict[str, Any]) -> None:
    """When 步骤：采样 50KB HTML 静态审计与令牌接口 P95 并执行 50 路并发偏好读取。"""
    app = _prepare_live_app(context, uses_external_io=True)
    auditor = BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService())
    html_50kb = build_benchmark_50kb_html()
    peer_tok = _fresh_peer()
    headers_tok = _issue_token_headers(context, uuid4(), peer_tok, username="acc_p95_tok")
    peer_conc = _fresh_peer()
    headers_conc = _issue_token_headers(context, uuid4(), peer_conc, username="acc_conc_50")

    async def _run() -> dict[str, Any]:
        for _ in range(5):
            await auditor.audit(html_50kb, level=WcagLevel.AA)
        html_ms: list[float] = []
        for _ in range(30):
            t0 = time.perf_counter()
            rep = await auditor.audit(html_50kb, level=WcagLevel.AA)
            html_ms.append((time.perf_counter() - t0) * 1000.0)
            assert rep.passed is True

        tok_ms: list[float] = []
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer_tok, 40000)),
            base_url="http://testserver",
        ) as c_tok:
            for _ in range(5):
                assert (await c_tok.get("/api/v1/accessibility/tokens", headers=headers_tok)).status_code == 200
            for _ in range(30):
                t0 = time.perf_counter()
                r = await c_tok.get("/api/v1/accessibility/tokens", headers=headers_tok)
                tok_ms.append((time.perf_counter() - t0) * 1000.0)
                assert r.status_code == 200

        pg_engine = get_resolver().resolve("postgresql_async_engine")
        checked_before = int(pg_engine.pool.checkedout())
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(peer_conc, 40000)),
            base_url="http://testserver",
        ) as c_conc:
            resps = await asyncio.gather(
                *(c_conc.get("/api/v1/accessibility/preferences", headers=headers_conc) for _ in range(50))
            )
        await asyncio.sleep(0)
        checked_after = int(pg_engine.pool.checkedout())
        await _assert_redis_pool_clean()

        def _p95(vals: list[float]) -> float:
            ordered = sorted(vals)
            return ordered[math.ceil(0.95 * len(ordered)) - 1]

        return {
            "html_p95": _p95(html_ms),
            "tok_p95": _p95(tok_ms),
            "statuses": [r.status_code for r in resps],
            "checked_before": checked_before,
            "checked_after": checked_after,
        }

    context["s21"] = _shared_loop().run_until_complete(_run())


@then("两项 P95 均低于缩放阈值且 50 路并发 100% 返回 200 且 PostgreSQL 连接池检出数归位")
def then_verify_perf_and_concurrency(context: dict[str, Any]) -> None:
    """Then 步骤：两项 P95 均低于缩放阈值且 50 路并发 100% 返回 200 且 PostgreSQL 连接池检出数归位。"""
    d = context["s21"]
    assert d["html_p95"] < _P95_BUDGET_MS, f"HTML 50KB P95={d['html_p95']:.2f}ms >= {_P95_BUDGET_MS:.2f}ms"
    assert d["tok_p95"] < _P95_BUDGET_MS, f"GET /tokens P95={d['tok_p95']:.2f}ms >= {_P95_BUDGET_MS:.2f}ms"
    assert len(d["statuses"]) == 50 and all(s == 200 for s in d["statuses"])
    assert d["checked_after"] == d["checked_before"]


# ===================================================================
# AC-9 步骤实现（S-22 / S-23）
# ===================================================================


@when("核验 Story 7-5 源码、迁移与文档完成清单")
def when_check_source_and_docs_deliverables(context: dict[str, Any]) -> None:
    """When 步骤：核验 Story 7-5 源码、迁移与文档完成清单。"""
    context["s22"] = {
        "created_src": _parse_file_list_section("**待创建源码与迁移文件"),
        "modified_src": _parse_file_list_section("**待修改既有源码文件"),
        "modified_docs": _parse_file_list_section("**待修改既有契约与架构文档"),
    }


@then("全部交付文件存在非空且与故事 File List 对应三节双向完全一致")
def then_verify_source_and_docs_deliverables(context: dict[str, Any]) -> None:
    """Then 步骤：全部交付文件存在非空且与故事 File List 对应三节双向完全一致。"""
    d = context["s22"]
    assert len(d["created_src"]) == 19 and set(d["created_src"]) == set(_CREATED_SRC_AND_MIGRATION)
    assert len(d["modified_src"]) == 8 and set(d["modified_src"]) == set(_MODIFIED_SRC)
    assert len(d["modified_docs"]) == 3 and set(d["modified_docs"]) == set(_MODIFIED_DOCS)
    for rel in (*_CREATED_SRC_AND_MIGRATION, *_MODIFIED_SRC, *_MODIFIED_DOCS):
        p = _REPO_ROOT / rel
        assert p.is_file() and p.stat().st_size > 0, f"交付文件缺失或为空: {rel}"


@when("核验 Story 7-5 新增与修改测试完成清单并执行子进程用例收集")
def when_check_tests_deliverables(context: dict[str, Any]) -> None:
    """When 步骤：核验 Story 7-5 新增与修改测试完成清单并执行子进程用例收集。"""
    created_tests = _parse_file_list_section("**待创建测试文件")
    modified_tests = _parse_file_list_section("**待修改既有测试文件")
    py_tests = [p for p in _CREATED_TESTS if p.endswith(".py")]
    proc = subprocess.run(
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
            *py_tests,
        ],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    context["s23"] = {
        "created_tests": created_tests,
        "modified_tests": modified_tests,
        "py_tests": py_tests,
        "collect_rc": proc.returncode,
        "collect_out": proc.stdout,
        "collect_err": proc.stderr,
    }


@then("全部 14 个新增测试文件均可收集非零用例且修改测试含专属新增标识且清单双向一致")
def then_verify_tests_deliverables(context: dict[str, Any]) -> None:
    """Then 步骤：全部 14 个新增测试文件均可收集非零用例且修改测试含专属新增标识且清单双向一致。"""
    d = context["s23"]
    assert len(d["created_tests"]) == 15 and set(d["created_tests"]) == set(_CREATED_TESTS)
    assert len(d["modified_tests"]) == 3 and set(d["modified_tests"]) == set(_MODIFIED_TESTS)
    assert len(d["py_tests"]) == 14
    assert d["collect_rc"] == 0, f"pytest --collect-only 失败:\n{d['collect_out']}\n{d['collect_err']}"

    collected_lines = [line.strip() for line in d["collect_out"].splitlines() if "::" in line]
    for rel in d["py_tests"]:
        count = sum(1 for line in collected_lines if line.startswith(f"{rel}::"))
        assert count > 0, f"新增测试文件 {rel} 收集用例数为 0"

    assert _FEATURE_PATH.is_file() and _FEATURE_PATH.stat().st_size > 0
    assert '"/api/v1/accessibility/preferences"' in (_REPO_ROOT / _MODIFIED_TESTS[0]).read_text(encoding="utf-8")
    eh_tree = ast.parse((_REPO_ROOT / _MODIFIED_TESTS[1]).read_text(encoding="utf-8"))
    top_level_classes = {node.name for node in eh_tree.body if isinstance(node, ast.ClassDef)}
    assert "TestAccessibilityErrorConsistency" in top_level_classes
    cli_fw = (_REPO_ROOT / _MODIFIED_TESTS[2]).read_text(encoding="utf-8")
    assert '"accessible"' in cli_fw and "test_format_option_is_enum_choice" in cli_fw


def test_feature_scenarios_all_bound() -> None:
    """核验 .feature 中全部 23 条场景与本文件 @scenario 装饰器 1:1 精确双向绑定。"""
    feature_text = _FEATURE_PATH.read_text(encoding="utf-8")
    feature_scenarios = re.findall(r"^\s*场景(?:大纲)?:\s*(.+?)\s*$", feature_text, flags=re.MULTILINE)
    py_text = Path(__file__).read_text(encoding="utf-8")
    bound_scenarios = re.findall(r'@scenario\(_FEATURE_FILE,\s*"([^"]+)"\)', py_text)

    assert len(feature_scenarios) == _EXPECTED_SCENARIO_COUNT, (
        f"预期 {_EXPECTED_SCENARIO_COUNT} 条场景，实际 {len(feature_scenarios)}"
    )
    assert len(set(feature_scenarios)) == len(feature_scenarios), "feature 存在重复场景名"
    assert len(set(bound_scenarios)) == len(bound_scenarios), "py 存在重复 @scenario 绑定"
    assert set(feature_scenarios) == set(bound_scenarios), (
        f"未绑定={set(feature_scenarios) - set(bound_scenarios)}, 多余绑定={set(bound_scenarios) - set(feature_scenarios)}"
    )
