"""领域层用户无障碍偏好聚合实体与不变量守卫。

本模块仅使用 Python 标准库与同层领域定义，严守六边形架构零外部依赖约束。

Author: SISYS Team
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum, auto
from typing import Final, Literal
from uuid import UUID

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.accessibility import (
    FOCUS_RING_MAX_WIDTH_PX,
    FOCUS_RING_MIN_WIDTH_PX,
    FONT_SCALE_MAX_PERCENT,
    FONT_SCALE_MIN_PERCENT,
    ColorVisionMode,
)
from src.domain.value_objects.timestamps import utc_now_after


class _DefaultNow(datetime):
    """默认时间戳哨兵子类，在 ``__post_init__`` 单次采样 UTC 避免导入期冻结与微秒差。"""


_DEFAULT_NOW: Final[datetime] = _DefaultNow(1970, 1, 1, tzinfo=UTC)


class _Unset(Enum):
    """局部更新未传入参数哨兵（私有 Enum 单例，支持静态类型自动缩窄）。"""

    VALUE = auto()


_UNSET: Final[Literal[_Unset.VALUE]] = _Unset.VALUE


def _ensure_utc_datetime(value: datetime, field_name: str) -> datetime:
    """校验时间戳为时区感知 datetime 并强制归一化至 UTC。"""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise EntityValidationError(
            message=f"{field_name} 必须为带时区偏移的 aware datetime",
            context={"entity": "AccessibilityPreference", "field": field_name, "value": repr(value)},
        )
    return value.astimezone(UTC)


def _ensure_exact_bool(value: object, field_name: str) -> None:
    """校验字段为精确 bool 类型（拒绝 int 等子类冒充）。"""
    if type(value) is not bool:
        raise EntityValidationError(
            message=f"{field_name} 必须为布尔值",
            context={"entity": "AccessibilityPreference", "field": field_name, "value": repr(value)},
        )


@dataclass(frozen=True)
class AccessibilityPreference:
    """用户无障碍偏好领域实体（不可变值语义）。

    Attributes:
        user_id: 用户唯一标识。
        color_vision_mode: 色觉辅助模式（4 值闭集，与 ``high_contrast`` 正交）。
        high_contrast: 是否启用高对比度 AAA 模式。
        reduced_motion: 是否启用减少动效模式。
        font_scale_percent: 字体缩放百分比（范围 100–200 任意整数）。
        screen_reader_optimized: 是否启用屏幕阅读器优化。
        keyboard_shortcuts_enabled: 是否启用键盘快捷键。
        focus_ring_width_px: 焦点环宽度像素（范围 2–6）。
        cli_no_color: CLI 是否禁用 ANSI 颜色输出。
        created_at: 首次创建时间戳（UTC）。
        updated_at: 最后更新时间戳（UTC，不早于 ``created_at``）。
    """

    user_id: UUID
    color_vision_mode: ColorVisionMode = ColorVisionMode.STANDARD
    high_contrast: bool = False
    reduced_motion: bool = False
    font_scale_percent: int = FONT_SCALE_MIN_PERCENT
    screen_reader_optimized: bool = False
    keyboard_shortcuts_enabled: bool = True
    focus_ring_width_px: int = FOCUS_RING_MIN_WIDTH_PX
    cli_no_color: bool = False
    created_at: datetime = _DEFAULT_NOW
    updated_at: datetime = _DEFAULT_NOW

    def __post_init__(self) -> None:
        """执行全部领域不变量校验与 UTC 时间戳归一化。"""
        if not isinstance(self.user_id, UUID):
            raise EntityValidationError(
                message="user_id 必须为有效 UUID",
                context={"entity": "AccessibilityPreference", "field": "user_id", "value": repr(self.user_id)},
            )
        if not isinstance(self.color_vision_mode, ColorVisionMode):
            raise EntityValidationError(
                message="color_vision_mode 必须为 ColorVisionMode 枚举实例",
                context={
                    "entity": "AccessibilityPreference",
                    "field": "color_vision_mode",
                    "value": repr(self.color_vision_mode),
                },
            )
        _ensure_exact_bool(self.high_contrast, "high_contrast")
        _ensure_exact_bool(self.reduced_motion, "reduced_motion")
        _ensure_exact_bool(self.screen_reader_optimized, "screen_reader_optimized")
        _ensure_exact_bool(self.keyboard_shortcuts_enabled, "keyboard_shortcuts_enabled")
        _ensure_exact_bool(self.cli_no_color, "cli_no_color")

        if type(self.font_scale_percent) is not int or not (
            FONT_SCALE_MIN_PERCENT <= self.font_scale_percent <= FONT_SCALE_MAX_PERCENT
        ):
            raise EntityValidationError(
                message=(f"font_scale_percent 必须为 {FONT_SCALE_MIN_PERCENT} 到 {FONT_SCALE_MAX_PERCENT} 之间的整数"),
                context={
                    "entity": "AccessibilityPreference",
                    "field": "font_scale_percent",
                    "value": repr(self.font_scale_percent),
                },
            )
        if type(self.focus_ring_width_px) is not int or not (
            FOCUS_RING_MIN_WIDTH_PX <= self.focus_ring_width_px <= FOCUS_RING_MAX_WIDTH_PX
        ):
            raise EntityValidationError(
                message=(f"focus_ring_width_px 必须为 {FOCUS_RING_MIN_WIDTH_PX} 到 {FOCUS_RING_MAX_WIDTH_PX} 之间的整数"),
                context={
                    "entity": "AccessibilityPreference",
                    "field": "focus_ring_width_px",
                    "value": repr(self.focus_ring_width_px),
                },
            )

        created_is_default = isinstance(self.created_at, _DefaultNow)
        updated_is_default = isinstance(self.updated_at, _DefaultNow)
        if created_is_default and updated_is_default:
            now_utc = datetime.now(UTC)
            norm_created = now_utc
            norm_updated = now_utc
        elif created_is_default:
            norm_created = datetime.now(UTC)
            norm_updated = _ensure_utc_datetime(self.updated_at, "updated_at")
        elif updated_is_default:
            norm_created = _ensure_utc_datetime(self.created_at, "created_at")
            norm_updated = norm_created
        else:
            norm_created = _ensure_utc_datetime(self.created_at, "created_at")
            norm_updated = _ensure_utc_datetime(self.updated_at, "updated_at")

        if norm_updated < norm_created:
            raise EntityValidationError(
                message="updated_at 不得早于 created_at",
                context={
                    "entity": "AccessibilityPreference",
                    "field": "updated_at",
                    "value": norm_updated.isoformat(),
                },
            )
        object.__setattr__(self, "created_at", norm_created)
        object.__setattr__(self, "updated_at", norm_updated)

    @classmethod
    def create_default(cls, user_id: UUID, *, now: datetime | None = None) -> AccessibilityPreference:
        """创建指定用户的 WCAG 2.1 AA 权威默认偏好实例。

        Args:
            user_id: 用户唯一标识。
            now: 可选当前时间戳，缺省取当前 UTC 时刻。

        Returns:
            初始化完成的默认 ``AccessibilityPreference``（``created_at == updated_at``）。

        Raises:
            EntityValidationError: ``user_id`` 非法或 ``now`` 非 aware datetime 时抛出（``EXCEPTION_242``）。
        """
        ts = datetime.now(UTC) if now is None else now
        return cls(
            user_id=user_id,
            color_vision_mode=ColorVisionMode.STANDARD,
            high_contrast=False,
            reduced_motion=False,
            font_scale_percent=FONT_SCALE_MIN_PERCENT,
            screen_reader_optimized=False,
            keyboard_shortcuts_enabled=True,
            focus_ring_width_px=FOCUS_RING_MIN_WIDTH_PX,
            cli_no_color=False,
            created_at=ts,
            updated_at=ts,
        )

    def with_updates(
        self,
        *,
        color_vision_mode: ColorVisionMode | Literal[_Unset.VALUE] = _UNSET,
        high_contrast: bool | Literal[_Unset.VALUE] = _UNSET,
        reduced_motion: bool | Literal[_Unset.VALUE] = _UNSET,
        font_scale_percent: int | Literal[_Unset.VALUE] = _UNSET,
        screen_reader_optimized: bool | Literal[_Unset.VALUE] = _UNSET,
        keyboard_shortcuts_enabled: bool | Literal[_Unset.VALUE] = _UNSET,
        focus_ring_width_px: int | Literal[_Unset.VALUE] = _UNSET,
        cli_no_color: bool | Literal[_Unset.VALUE] = _UNSET,
        now: datetime | None = None,
    ) -> AccessibilityPreference:
        """返回应用局部字段更新后的新不可变实体实例，保持 ``created_at`` 不变。

        未传入的字段保留原值；显式传入 ``None`` 将进入不变量守卫并抛出 ``EntityValidationError``。

        Args:
            color_vision_mode: 新的色觉模式（可选）。
            high_contrast: 新的高对比度开关（可选）。
            reduced_motion: 新的减少动效开关（可选）。
            font_scale_percent: 新的字体缩放百分比（可选）。
            screen_reader_optimized: 新的屏幕阅读器优化开关（可选）。
            keyboard_shortcuts_enabled: 新的键盘快捷键开关（可选）。
            focus_ring_width_px: 新的焦点环宽度像素（可选）。
            cli_no_color: 新的 CLI 无色开关（可选）。
            now: 可选更新时刻，默认经 ``utc_now_after(self.updated_at)`` 保证双单调递增；显式传入时不得早于原 ``updated_at``。

        Returns:
            更新后的 ``AccessibilityPreference`` 新实例。

        Raises:
            EntityValidationError: 字段类型、取值或更新时刻违背领域不变量时抛出（``EXCEPTION_242``）。
        """
        if now is None:
            next_updated = utc_now_after(self.updated_at)
        else:
            norm_now = _ensure_utc_datetime(now, "updated_at")
            if norm_now < self.updated_at:
                raise EntityValidationError(
                    message="updated_at 不得早于原更新时间",
                    context={
                        "entity": "AccessibilityPreference",
                        "field": "updated_at",
                        "value": norm_now.isoformat(),
                    },
                )
            next_updated = norm_now
        return AccessibilityPreference(
            user_id=self.user_id,
            color_vision_mode=(self.color_vision_mode if color_vision_mode is _UNSET else color_vision_mode),
            high_contrast=self.high_contrast if high_contrast is _UNSET else high_contrast,
            reduced_motion=self.reduced_motion if reduced_motion is _UNSET else reduced_motion,
            font_scale_percent=(self.font_scale_percent if font_scale_percent is _UNSET else font_scale_percent),
            screen_reader_optimized=(
                self.screen_reader_optimized if screen_reader_optimized is _UNSET else screen_reader_optimized
            ),
            keyboard_shortcuts_enabled=(
                self.keyboard_shortcuts_enabled if keyboard_shortcuts_enabled is _UNSET else keyboard_shortcuts_enabled
            ),
            focus_ring_width_px=(self.focus_ring_width_px if focus_ring_width_px is _UNSET else focus_ring_width_px),
            cli_no_color=self.cli_no_color if cli_no_color is _UNSET else cli_no_color,
            created_at=self.created_at,
            updated_at=next_updated,
        )


__all__ = ["AccessibilityPreference"]
