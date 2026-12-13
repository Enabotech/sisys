"""基础设施层 PostgreSQL 用户无障碍偏好仓储实现（R3）。

支持 REST 请求级 ``SessionMiddleware`` ContextVar 会话与 CLI/独立调用的惰性
``session_factory_provider`` 双模式；原子 ``ON CONFLICT DO UPDATE ... RETURNING`` 写入保留
``created_at``、经 ``GREATEST`` 保证并发 ``updated_at >= created_at``，并依赖
``populate_existing=True`` / ``synchronize_session="fetch"`` 精确行级同步会话缓存。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TypeVar
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.exceptions import StorageError
from src.domain.value_objects.accessibility import ColorVisionMode
from src.infrastructure.storage.postgresql.models.accessibility_preference import (
    AccessibilityPreferenceModel,
)
from src.infrastructure.storage.postgresql.session_context import get_session, session_context

_TABLE_NAME = "accessibility_preferences"
_T = TypeVar("_T")


class PostgreSQLAccessibilityPreferenceRepository:
    """PostgreSQL 用户无障碍偏好仓储适配器（实现 R1 端口）。"""

    def __init__(
        self,
        session_factory_provider: Callable[[], async_sessionmaker[AsyncSession]] | None = None,
    ) -> None:
        """初始化仓储实例（惰性持有会话工厂提供者，构造期零数据库交互）。

        Args:
            session_factory_provider: 延迟返回 ``async_sessionmaker[AsyncSession]`` 的零参提供函数。
        """
        self._session_factory_provider = session_factory_provider

    @staticmethod
    def _to_entity(row: AccessibilityPreferenceModel) -> AccessibilityPreference:
        """将 ORM 行对象转换为领域实体。"""
        return AccessibilityPreference(
            user_id=row.user_id,
            color_vision_mode=ColorVisionMode(row.color_vision_mode),
            high_contrast=row.high_contrast,
            reduced_motion=row.reduced_motion,
            font_scale_percent=row.font_scale_percent,
            screen_reader_optimized=row.screen_reader_optimized,
            keyboard_shortcuts_enabled=row.keyboard_shortcuts_enabled,
            focus_ring_width_px=row.focus_ring_width_px,
            cli_no_color=row.cli_no_color,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def _run_in_session(
        self,
        operation: str,
        action: Callable[[AsyncSession], Awaitable[_T]],
    ) -> _T:
        """按 ContextVar 优先 / 惰性工厂回退执行会话操作，外层统一包装存储故障。

        先校验上下文会话或工厂提供者可用性（无会话且无工厂时正常透传 ``RuntimeError``），
        再于最外层捕获 ``(SQLAlchemyError, OSError)`` 覆盖建连、查询与退出块提交期错误。
        """
        try:
            active_session = get_session()
        except RuntimeError:
            active_session = None

        if active_session is not None:
            try:
                return await action(active_session)
            except (SQLAlchemyError, OSError) as exc:
                raise StorageError(
                    message=f"无障碍偏好持久化操作 {operation} 失败",
                    cause=exc,
                    context={"operation": operation, "table": _TABLE_NAME},
                ) from exc

        if self._session_factory_provider is None:
            raise RuntimeError("未检测到活动数据库会话且未提供 session_factory_provider，无法执行偏好持久化操作")

        try:
            factory = self._session_factory_provider()
            async with session_context(factory) as scoped_session:
                return await action(scoped_session)
        except (SQLAlchemyError, OSError) as exc:
            raise StorageError(
                message=f"无障碍偏好持久化操作 {operation} 失败",
                cause=exc,
                context={"operation": operation, "table": _TABLE_NAME},
            ) from exc

    async def get_by_user_id(self, user_id: UUID) -> AccessibilityPreference | None:
        """按用户标识查询已持久化的无障碍偏好。

        Args:
            user_id: 用户唯一标识。

        Returns:
            已落库的偏好实体；未配置时返回 ``None``。

        Raises:
            RuntimeError: 未检测到活动会话且未配置 ``session_factory_provider`` 时抛出。
            StorageError: 底层存储故障时抛出（``EXCEPTION_103``）。
        """

        async def _do_get(session: AsyncSession) -> AccessibilityPreference | None:
            stmt = (
                select(AccessibilityPreferenceModel)
                .where(AccessibilityPreferenceModel.user_id == user_id)
                .execution_options(populate_existing=True)
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            return self._to_entity(row) if row is not None else None

        return await self._run_in_session("get", _do_get)

    async def upsert(self, preference: AccessibilityPreference) -> AccessibilityPreference:
        """原子幂等插入或更新用户无障碍偏好，冲突更新时保留原 ``created_at`` 并保证 ``updated_at`` 单调。

        Args:
            preference: 待持久化的领域偏好实体。

        Returns:
            数据库 ``RETURNING`` 回读的最新实体。

        Raises:
            RuntimeError: 未检测到活动会话且未配置 ``session_factory_provider`` 时抛出。
            StorageError: 底层存储故障时抛出（``EXCEPTION_103``）。
        """

        async def _do_upsert(session: AsyncSession) -> AccessibilityPreference:
            insert_stmt = pg_insert(AccessibilityPreferenceModel).values(
                user_id=preference.user_id,
                color_vision_mode=preference.color_vision_mode.value,
                high_contrast=preference.high_contrast,
                reduced_motion=preference.reduced_motion,
                font_scale_percent=preference.font_scale_percent,
                screen_reader_optimized=preference.screen_reader_optimized,
                keyboard_shortcuts_enabled=preference.keyboard_shortcuts_enabled,
                focus_ring_width_px=preference.focus_ring_width_px,
                cli_no_color=preference.cli_no_color,
                created_at=preference.created_at,
                updated_at=preference.updated_at,
            )
            stmt = (
                insert_stmt.on_conflict_do_update(
                    index_elements=["user_id"],
                    set_={
                        "color_vision_mode": preference.color_vision_mode.value,
                        "high_contrast": preference.high_contrast,
                        "reduced_motion": preference.reduced_motion,
                        "font_scale_percent": preference.font_scale_percent,
                        "screen_reader_optimized": preference.screen_reader_optimized,
                        "keyboard_shortcuts_enabled": preference.keyboard_shortcuts_enabled,
                        "focus_ring_width_px": preference.focus_ring_width_px,
                        "cli_no_color": preference.cli_no_color,
                        "updated_at": func.greatest(
                            AccessibilityPreferenceModel.created_at,
                            AccessibilityPreferenceModel.updated_at,
                            insert_stmt.excluded.updated_at,
                        ),
                    },
                )
                .returning(AccessibilityPreferenceModel)
                .execution_options(populate_existing=True)
            )
            row = (await session.execute(stmt)).scalar_one()
            return self._to_entity(row)

        return await self._run_in_session("upsert", _do_upsert)

    async def delete_by_user_id(self, user_id: UUID) -> bool:
        """按用户标识删除已持久化的无障碍偏好记录并精确驱逐该主键会话缓存。

        Args:
            user_id: 用户唯一标识。

        Returns:
            ``True`` 表示命中删除，``False`` 表示记录不存在。

        Raises:
            RuntimeError: 未检测到活动会话且未配置 ``session_factory_provider`` 时抛出。
            StorageError: 底层存储故障时抛出（``EXCEPTION_103``）。
        """

        async def _do_delete(session: AsyncSession) -> bool:
            stmt = (
                delete(AccessibilityPreferenceModel)
                .where(AccessibilityPreferenceModel.user_id == user_id)
                .returning(AccessibilityPreferenceModel.user_id)
                .execution_options(synchronize_session="fetch")
            )
            deleted_id = (await session.execute(stmt)).scalar_one_or_none()
            return deleted_id is not None

        return await self._run_in_session("delete", _do_delete)


__all__ = ["PostgreSQLAccessibilityPreferenceRepository"]
