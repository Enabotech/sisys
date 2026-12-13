"""Story 7-5 — 基础设施层 PostgreSQL 无障碍偏好仓储与 ORM 模型单元测试。

覆盖：
- ``AccessibilityPreferenceModel`` 元数据、主键无 ``users.id`` 外键、3 条具名 CHECK 约束及 ``models.__init__`` 导出
- 双模式会话分派（ContextVar 优先 / 惰性 ``session_factory_provider`` 回退）、构造期与 ContextVar 命中零调用 provider
- 无 ContextVar 且无 provider 透传 ``RuntimeError``（不被异常包装吞没）
- 仓储严禁调用 ``session.commit()``
- ``upsert`` 使用 ``ON CONFLICT DO UPDATE`` 不覆写 ``created_at``，以原子 ``GREATEST`` 保证 ``updated_at >= created_at``，
  并依靠 ``populate_existing=True`` / ``synchronize_session="fetch"`` 精确行级同步缓存（不调用全会话 ``expire_all()``）
- 底层 ``SQLAlchemyError`` 与 ``OSError`` / ``ConnectionRefusedError``（含提交期异常）统一包装为 ``StorageError(EXCEPTION_103)``
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.exceptions import StorageError
from src.domain.ports.accessibility_preference_repository import AccessibilityPreferenceRepositoryPort
from src.infrastructure.storage.postgresql.models import AccessibilityPreferenceModel
from src.infrastructure.storage.postgresql.repository.accessibility_preference_repository import (
    PostgreSQLAccessibilityPreferenceRepository,
)
from src.infrastructure.storage.postgresql.session_context import with_session


def _make_model(entity: AccessibilityPreference) -> AccessibilityPreferenceModel:
    """将领域实体转换为 ORM 实例。"""
    return AccessibilityPreferenceModel(
        user_id=entity.user_id,
        color_vision_mode=entity.color_vision_mode.value,
        high_contrast=entity.high_contrast,
        reduced_motion=entity.reduced_motion,
        font_scale_percent=entity.font_scale_percent,
        screen_reader_optimized=entity.screen_reader_optimized,
        keyboard_shortcuts_enabled=entity.keyboard_shortcuts_enabled,
        focus_ring_width_px=entity.focus_ring_width_px,
        cli_no_color=entity.cli_no_color,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


def _make_mock_session() -> MagicMock:
    """构造具备异步 execute/commit/rollback/close 与同步 expire_all 的模拟 AsyncSession。"""
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    session.expire_all = MagicMock()
    return session


class TestAccessibilityPreferenceOrmModel:
    """ORM 模型结构与约束静态核验。"""

    def test_table_name_no_foreign_keys_and_three_named_checks(self) -> None:
        """表名、无 users.id 外键以及 3 条具名 CHECK 约束符合 SDD 规范。"""
        table = AccessibilityPreferenceModel.__table__
        assert isinstance(table, Table)
        assert table.name == "accessibility_preferences"
        assert len(table.foreign_keys) == 0
        check_names = {c.name for c in table.constraints if getattr(c, "sqltext", None) is not None}
        assert check_names == {
            "ck_accessibility_pref_font_scale",
            "ck_accessibility_pref_focus_ring",
            "ck_accessibility_pref_color_mode",
        }


class TestPostgreSQLAccessibilityPreferenceRepository:
    """PostgreSQL 偏好仓储双模式与异常包装单元测试。"""

    def test_implements_r1_port_and_provider_is_lazy_on_init(self) -> None:
        """满足 R1 Protocol 且构造期零调用 session_factory_provider。"""
        provider_calls = 0

        def _provider() -> async_sessionmaker[AsyncSession]:
            nonlocal provider_calls
            provider_calls += 1
            raise AssertionError("构造期不应调用 provider")

        repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=_provider)
        assert isinstance(repo, AccessibilityPreferenceRepositoryPort)
        assert provider_calls == 0

    async def test_contextvar_session_preferred_no_commit_and_provider_not_called(self) -> None:
        """ContextVar 命中时优先使用上下文会话、provider 零调用、仓储不调用 commit()。"""
        provider_calls = 0

        def _provider() -> async_sessionmaker[AsyncSession]:
            nonlocal provider_calls
            provider_calls += 1
            raise AssertionError("ContextVar 命中时不应调用 provider")

        t1 = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)
        t2 = t1 + timedelta(minutes=15)
        uid = uuid4()
        pref = AccessibilityPreference.create_default(uid, now=t1).with_updates(
            high_contrast=True,
            font_scale_percent=125,
            now=t2,
        )
        orm_row = _make_model(pref)

        session = _make_mock_session()

        result_mock = MagicMock()
        result_mock.scalar_one.return_value = orm_row
        result_mock.scalar_one_or_none.return_value = orm_row
        session.execute.return_value = result_mock

        repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=_provider)
        async with with_session(cast(AsyncSession, session)):
            loaded = await repo.get_by_user_id(uid)
            assert loaded == pref
            get_stmt = session.execute.call_args_list[0].args[0]
            assert get_stmt.get_execution_options().get("populate_existing") is True

            saved = await repo.upsert(pref)
            assert saved.created_at == t1
            assert saved.updated_at == t2

            # 编译 SQL 确认 ON CONFLICT DO UPDATE 不覆写 created_at 且 updated_at 经原子 GREATEST 保单调
            upsert_stmt = session.execute.call_args_list[1].args[0]
            assert upsert_stmt.get_execution_options().get("populate_existing") is True
            compiled_sql = str(upsert_stmt.compile(dialect=postgresql.dialect()))
            assert "ON CONFLICT (user_id) DO UPDATE" in compiled_sql
            update_clause = compiled_sql.split("DO UPDATE SET", 1)[1].split("RETURNING", 1)[0]
            assert "created_at =" not in update_clause
            assert "updated_at" in update_clause
            assert "greatest(" in update_clause.lower()

            # delete_by_user_id 命中与未命中，确认使用行级 synchronize_session="fetch"
            del_hit = MagicMock()
            del_hit.scalar_one_or_none.return_value = uid
            session.execute.return_value = del_hit
            assert await repo.delete_by_user_id(uid) is True
            del_stmt = session.execute.call_args_list[2].args[0]
            assert del_stmt.get_execution_options().get("synchronize_session") == "fetch"

            del_miss = MagicMock()
            del_miss.scalar_one_or_none.return_value = None
            session.execute.return_value = del_miss
            assert await repo.delete_by_user_id(uid) is False

        assert provider_calls == 0
        session.commit.assert_not_awaited()
        session.expire_all.assert_not_called()

    async def test_fallback_to_session_factory_provider_when_no_contextvar(self) -> None:
        """无 ContextVar 时回退至 session_factory_provider 开启短事务。"""
        uid = uuid4()
        session = _make_mock_session()
        result_mock = MagicMock()
        result_mock.scalar_one_or_none.return_value = None
        session.execute.return_value = result_mock

        factory = MagicMock(return_value=session)
        provider_calls = 0

        def _provider() -> async_sessionmaker[AsyncSession]:
            nonlocal provider_calls
            provider_calls += 1
            return cast(async_sessionmaker[AsyncSession], factory)

        repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=_provider)
        assert await repo.get_by_user_id(uid) is None
        assert provider_calls == 1
        session.commit.assert_awaited_once()
        session.close.assert_awaited_once()

    async def test_raises_runtime_error_when_no_session_and_no_provider(self) -> None:
        """既无 ContextVar 会话又无 provider 时放行 RuntimeError，不被包装为 StorageError。"""
        repo = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=None)
        uid = uuid4()
        pref = AccessibilityPreference.create_default(uid)
        with pytest.raises(RuntimeError):
            await repo.get_by_user_id(uid)
        with pytest.raises(RuntimeError):
            await repo.upsert(pref)
        with pytest.raises(RuntimeError):
            await repo.delete_by_user_id(uid)

    @pytest.mark.parametrize(
        "raw_exc",
        [
            OperationalError("SELECT 1", {}, Exception("db down")),
            ConnectionRefusedError("connection refused"),
            OSError("network unreachable"),
        ],
    )
    async def test_wraps_sqlalchemy_and_oserror_including_commit_phase_as_storage_error(self, raw_exc: Exception) -> None:
        """执行期与提交期抛出的 SQLAlchemyError / OSError 均统一包装为 StorageError(EXCEPTION_103)。"""
        uid = uuid4()
        pref = AccessibilityPreference.create_default(uid)

        # 场景 1：执行期失败
        session_exec = _make_mock_session()
        session_exec.execute.side_effect = raw_exc
        factory_exec = MagicMock(return_value=session_exec)
        repo_exec = PostgreSQLAccessibilityPreferenceRepository(
            session_factory_provider=lambda: cast(async_sessionmaker[AsyncSession], factory_exec)
        )
        for op_name, coro in (
            ("get", repo_exec.get_by_user_id(uid)),
            ("upsert", repo_exec.upsert(pref)),
            ("delete", repo_exec.delete_by_user_id(uid)),
        ):
            with pytest.raises(StorageError) as exc_info:
                await coro
            assert exc_info.value.code == "EXCEPTION_103"
            assert exc_info.value.cause is raw_exc
            assert exc_info.value.context.get("operation") == op_name
            assert exc_info.value.context.get("table") == "accessibility_preferences"

        # 场景 2：session_context 退出块 commit() 期失败（外层 try 必须兜住）
        session_commit = _make_mock_session()
        res_ok = MagicMock()
        res_ok.scalar_one.return_value = _make_model(pref)
        session_commit.execute.return_value = res_ok
        session_commit.commit.side_effect = raw_exc
        factory_commit = MagicMock(return_value=session_commit)
        repo_commit = PostgreSQLAccessibilityPreferenceRepository(
            session_factory_provider=lambda: cast(async_sessionmaker[AsyncSession], factory_commit)
        )
        with pytest.raises(StorageError) as commit_exc:
            await repo_commit.upsert(pref)
        assert commit_exc.value.code == "EXCEPTION_103"
        assert commit_exc.value.cause is raw_exc
        assert commit_exc.value.context.get("operation") == "upsert"

        # 场景 3：ContextVar 活动会话路径下抛出底层异常同样包装为 StorageError(103)
        session_ctx = _make_mock_session()
        session_ctx.execute.side_effect = raw_exc
        repo_ctx = PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=None)
        async with with_session(cast(AsyncSession, session_ctx)):
            with pytest.raises(StorageError) as ctx_exc:
                await repo_ctx.get_by_user_id(uid)
            assert ctx_exc.value.code == "EXCEPTION_103"
            assert ctx_exc.value.cause is raw_exc


class TestAccessibilityConfigFactories:
    """无障碍 3 个端口装配工厂单元测试（CR2-10，覆盖惰性导入与 session_factory_provider lambda）。"""

    def test_three_builders_wire_dependencies_and_lazy_provider(self) -> None:
        """build_* 3 工厂正确装配各层适配器，且仓储工厂惰性 lambda 仅在调用时解析 session_factory。"""
        from src.application.services.accessibility_service import AccessibilityService
        from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor
        from src.infrastructure.config.accessibility import (
            build_accessibility_preference_repository,
            build_accessibility_service,
            build_html_accessibility_auditor,
        )

        resolved: list[str] = []
        sentinel_sf = MagicMock()

        class _StubResolver:
            def resolve(self, name: str) -> object:
                resolved.append(name)
                if name == "session_factory":
                    return sentinel_sf
                if name == "accessibility_preference_repository":
                    return repo
                if name == "html_accessibility_auditor":
                    return auditor
                raise KeyError(name)

        resolver = _StubResolver()
        repo = build_accessibility_preference_repository(resolver)
        assert isinstance(repo, PostgreSQLAccessibilityPreferenceRepository)
        assert resolved == []
        # 显式调用惰性 provider lambda，覆盖延迟解析分支
        assert repo._session_factory_provider is not None
        assert repo._session_factory_provider() is sentinel_sf
        assert resolved == ["session_factory"]

        auditor = build_html_accessibility_auditor(resolver)
        assert isinstance(auditor, BeautifulSoupHtmlAccessibilityAuditor)

        service = build_accessibility_service(resolver)
        assert isinstance(service, AccessibilityService)
        assert "accessibility_preference_repository" in resolved
        assert "html_accessibility_auditor" in resolved
