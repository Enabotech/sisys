"""Story 7-5 — 领域层无障碍偏好实体与 R1 基础端口契约单元测试。

覆盖：
- ``AccessibilityPreference.create_default()`` 默认值与时间戳一致性
- 全字段不变量守卫（4 值 ``ColorVisionMode`` 闭集拒裸 ``str`` 与旧值 ``high_contrast``、
  ``font_scale_percent`` [100,200] 含 125/150、``focus_ring_width_px`` [2,6]、``type(v) is bool``、
  naive datetime 拒绝、非 UTC ``+08:00`` aware datetime 归一 UTC、``updated_at < created_at`` 拒绝）
- ``with_updates()`` 私有 ``Enum`` 单例 ``_UNSET`` 拒显式 ``None`` 且复用 ``utc_now_after(self.updated_at)``
- 两个异步 R1 端口 ``AccessibilityPreferenceRepositoryPort`` / ``HtmlAccessibilityAuditorPort`` 的
  ``@runtime_checkable`` 契约验证
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.exceptions import EntityValidationError
from src.domain.ports.accessibility_preference_repository import AccessibilityPreferenceRepositoryPort
from src.domain.ports.html_accessibility_auditor import HtmlAccessibilityAuditorPort
from src.domain.value_objects.accessibility import (
    COLOR_TOKEN_KEYS,
    AccessibilityTokenPalette,
    ColorVisionMode,
    HtmlAuditReport,
    KeyboardShortcutSpec,
    WcagLevel,
)


class TestAccessibilityPreferenceEntity:
    """AccessibilityPreference 实体不变量与状态更新测试。"""

    def test_create_default_values_and_utc_timestamps(self) -> None:
        """默认工厂产出 WCAG 2.1 AA 权威默认值且 created_at == updated_at（UTC）。"""
        uid = uuid4()
        pref = AccessibilityPreference.create_default(uid)
        assert pref.user_id == uid
        assert pref.color_vision_mode is ColorVisionMode.STANDARD
        assert pref.high_contrast is False
        assert pref.reduced_motion is False
        assert pref.font_scale_percent == 100
        assert pref.screen_reader_optimized is False
        assert pref.keyboard_shortcuts_enabled is True
        assert pref.focus_ring_width_px == 2
        assert pref.cli_no_color is False
        assert pref.created_at == pref.updated_at
        assert pref.created_at.tzinfo is UTC

    def test_direct_constructor_samples_fresh_atomic_timestamps_and_aligns_future_created(self) -> None:
        """直接默认构造每次实时单次采样（无模块导入冻结且 created_at == updated_at），仅传未来 created_at 自动对齐。"""
        uid = uuid4()
        p1 = AccessibilityPreference(user_id=uid)
        assert p1.created_at == p1.updated_at
        assert p1.created_at.tzinfo is UTC
        time.sleep(0.01)
        p2 = AccessibilityPreference(user_id=uid)
        assert p2.created_at == p2.updated_at
        assert p2.created_at > p1.created_at

        future_created = datetime.now(UTC) + timedelta(hours=1)
        p_future = AccessibilityPreference(user_id=uid, created_at=future_created)
        assert p_future.created_at == future_created
        assert p_future.updated_at == future_created

        # 仅 created_at 缺省、updated_at 显式给未来时刻 → created_at 实时采样且 <= updated_at
        future_updated = datetime.now(UTC) + timedelta(hours=2)
        p_only_upd = AccessibilityPreference(user_id=uid, updated_at=future_updated)
        assert p_only_upd.created_at <= p_only_upd.updated_at
        assert p_only_upd.updated_at == future_updated

    def test_allows_arbitrary_integer_font_scale_in_range(self) -> None:
        """font_scale_percent 允许 [100, 200] 闭区间（含 125/150/200 上界）与全部 4 种 ColorVisionMode。"""
        uid = uuid4()
        pref = AccessibilityPreference.create_default(uid).with_updates(
            font_scale_percent=125,
            focus_ring_width_px=6,
            color_vision_mode=ColorVisionMode.DEUTERANOPIA,
            high_contrast=True,
        )
        assert pref.font_scale_percent == 125
        assert pref.focus_ring_width_px == 6
        assert pref.color_vision_mode is ColorVisionMode.DEUTERANOPIA
        assert pref.high_contrast is True

        pref2 = pref.with_updates(font_scale_percent=150, color_vision_mode=ColorVisionMode.PROTANOPIA)
        assert pref2.font_scale_percent == 150
        assert pref2.color_vision_mode is ColorVisionMode.PROTANOPIA

        pref_upper = pref2.with_updates(font_scale_percent=200, color_vision_mode=ColorVisionMode.TRITANOPIA)
        assert pref_upper.font_scale_percent == 200
        assert pref_upper.color_vision_mode is ColorVisionMode.TRITANOPIA

    @pytest.mark.parametrize("bad_scale", [99, 201, -100, True, False, 120.5, "120", None])
    def test_invalid_font_scale_raises_entity_validation_error(self, bad_scale: Any) -> None:
        """越界或非精确 int（含 bool）的 font_scale_percent 抛出 EXCEPTION_242。"""
        pref = AccessibilityPreference.create_default(uuid4())
        with pytest.raises(EntityValidationError) as exc_info:
            pref.with_updates(font_scale_percent=cast(int, bad_scale))
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context.get("field") == "font_scale_percent"

    @pytest.mark.parametrize("bad_width", [1, 7, 0, True, False, 3.0, "2", None])
    def test_invalid_focus_ring_width_raises_entity_validation_error(self, bad_width: Any) -> None:
        """越界或非精确 int（含 bool）的 focus_ring_width_px 抛出 EXCEPTION_242。"""
        pref = AccessibilityPreference.create_default(uuid4())
        with pytest.raises(EntityValidationError) as exc_info:
            pref.with_updates(focus_ring_width_px=cast(int, bad_width))
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context.get("field") == "focus_ring_width_px"

    @pytest.mark.parametrize("bad_mode", ["standard", "high_contrast", "invalid", 1, None])
    def test_color_vision_mode_rejects_raw_str_and_legacy_high_contrast(self, bad_mode: Any) -> None:
        """color_vision_mode 严格要求 ColorVisionMode 4 值枚举实例，拒绝裸 str 与旧值 high_contrast。"""
        assert {m.value for m in ColorVisionMode} == {"standard", "protanopia", "deuteranopia", "tritanopia"}
        pref = AccessibilityPreference.create_default(uuid4())
        with pytest.raises(EntityValidationError) as exc_info:
            pref.with_updates(color_vision_mode=cast(ColorVisionMode, bad_mode))
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context.get("field") == "color_vision_mode"

    @pytest.mark.parametrize(
        "field_name",
        [
            "high_contrast",
            "reduced_motion",
            "screen_reader_optimized",
            "keyboard_shortcuts_enabled",
            "cli_no_color",
        ],
    )
    @pytest.mark.parametrize("bad_bool", [1, 0, "true", None])
    def test_bool_fields_reject_int_str_and_explicit_none(self, field_name: str, bad_bool: Any) -> None:
        """5 个布尔字段拒绝 int/str 及显式传 None，均抛 EXCEPTION_242。"""
        pref = AccessibilityPreference.create_default(uuid4())
        with pytest.raises(EntityValidationError) as exc_info:
            pref.with_updates(**{field_name: bad_bool})
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context.get("field") == field_name

    def test_non_uuid_user_id_rejected(self) -> None:
        """非 UUID 类型的 user_id 抛出 EXCEPTION_242。"""
        with pytest.raises(EntityValidationError) as exc_info:
            AccessibilityPreference.create_default(cast(UUID, "not-a-uuid"))
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context.get("field") == "user_id"

    def test_datetime_validation_utc_normalization_and_monotonic_updates(self) -> None:
        """拒绝 naive datetime 与倒挂时间；非 UTC aware datetime 强制归一 UTC；连续更新单调不回退。"""
        uid = uuid4()
        naive = datetime(2026, 12, 13, 12, 0, 0)
        with pytest.raises(EntityValidationError) as exc_naive:
            AccessibilityPreference.create_default(uid, now=naive)
        assert exc_naive.value.code == "EXCEPTION_242"

        tz_plus_8 = timezone(timedelta(hours=8))
        aware_cst = datetime(2026, 12, 13, 20, 0, 0, tzinfo=tz_plus_8)
        pref = AccessibilityPreference.create_default(uid, now=aware_cst)
        assert pref.created_at.tzinfo is UTC
        assert pref.created_at == datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
        assert pref.updated_at == pref.created_at

        # 直调实体构造器传入 updated_at < created_at 必须由 __post_init__ 独立拦截抛 EXCEPTION_242
        with pytest.raises(EntityValidationError) as exc_direct_order:
            AccessibilityPreference(
                user_id=uid,
                created_at=pref.created_at,
                updated_at=pref.created_at - timedelta(seconds=1),
            )
        assert exc_direct_order.value.code == "EXCEPTION_242"
        assert exc_direct_order.value.context.get("field") == "updated_at"

        # 显式传入早于 created_at 的 updated_at 必须拒绝
        earlier = pref.created_at - timedelta(seconds=1)
        with pytest.raises(EntityValidationError) as exc_order:
            pref.with_updates(reduced_motion=True, now=earlier)
        assert exc_order.value.code == "EXCEPTION_242"
        assert exc_order.value.context.get("field") == "updated_at"

        # 模拟未来时间 updated_at 后再默认更新（wall-clock 回拨）：utc_now_after(self.updated_at) 保证不倒退
        future_t = datetime.now(UTC) + timedelta(hours=2)
        updated_future = pref.with_updates(high_contrast=True, now=future_t)
        assert updated_future.created_at == pref.created_at
        assert updated_future.updated_at == future_t

        updated_again = updated_future.with_updates(cli_no_color=True)
        assert updated_again.created_at == pref.created_at
        assert updated_again.updated_at >= updated_future.updated_at

        # 显式传入早于当前 updated_at（但晚于 created_at）或 naive now 均须抛 EXCEPTION_242
        regressed = updated_future.updated_at - timedelta(minutes=1)
        assert regressed > updated_future.created_at
        with pytest.raises(EntityValidationError) as exc_regress:
            updated_future.with_updates(reduced_motion=True, now=regressed)
        assert exc_regress.value.code == "EXCEPTION_242"

        with pytest.raises(EntityValidationError) as exc_naive_upd:
            updated_future.with_updates(reduced_motion=True, now=datetime(2026, 12, 14, 0, 0, 0))
        assert exc_naive_upd.value.code == "EXCEPTION_242"


class TestAccessibilityTokenPaletteInvariants:
    """AccessibilityTokenPalette 构造期深度不可变与类型守卫测试（CR1-19）。"""

    def test_palette_validates_mapping_hex_and_coerces_shortcuts_tuple(self) -> None:
        """非 Mapping colors、非法 hex、非序列/非 KeyboardShortcutSpec shortcuts 均抛 242，list 强转 tuple。"""
        valid_colors = {k: "#0958d9" for k in COLOR_TOKEN_KEYS}
        sc = KeyboardShortcutSpec("Esc", "modal.close", "关闭", "Close", "global")
        pal = AccessibilityTokenPalette(
            theme="custom",
            wcag_level=WcagLevel.AA,
            colors=valid_colors,
            focus_ring_color="#0958d9",
            shortcuts=cast(tuple[KeyboardShortcutSpec, ...], [sc]),
        )
        assert pal.colors["bg_primary"] == "#0958D9"
        assert pal.focus_ring_color == "#0958D9"
        assert type(pal.shortcuts) is tuple
        assert pal.shortcuts == (sc,)

        with pytest.raises(EntityValidationError):
            AccessibilityTokenPalette(
                theme="bad",
                wcag_level=WcagLevel.AA,
                colors=cast(Any, 123),
                focus_ring_color="#000000",
            )
        bad_colors = {**valid_colors, "bg_primary": "not-hex"}
        with pytest.raises(EntityValidationError):
            AccessibilityTokenPalette(
                theme="bad",
                wcag_level=WcagLevel.AA,
                colors=bad_colors,
                focus_ring_color="#000000",
            )
        for bad_shortcuts in ("invalid-str", b"bytes", bytearray(b"ba"), memoryview(b"")):
            with pytest.raises(EntityValidationError):
                AccessibilityTokenPalette(
                    theme="bad",
                    wcag_level=WcagLevel.AA,
                    colors=valid_colors,
                    focus_ring_color="#000000",
                    shortcuts=cast(Any, bad_shortcuts),
                )
        # 缺少必填色键与非法 focus_ring_color 均抛 EXCEPTION_242
        missing_key_colors = dict(valid_colors)
        del missing_key_colors["border_ui"]
        with pytest.raises(EntityValidationError):
            AccessibilityTokenPalette(
                theme="bad",
                wcag_level=WcagLevel.AA,
                colors=missing_key_colors,
                focus_ring_color="#000000",
            )
        with pytest.raises(EntityValidationError):
            AccessibilityTokenPalette(
                theme="bad",
                wcag_level=WcagLevel.AA,
                colors=valid_colors,
                focus_ring_color="bad-focus-hex",
            )
        with pytest.raises(EntityValidationError):
            AccessibilityTokenPalette(
                theme="bad",
                wcag_level=WcagLevel.AA,
                colors=valid_colors,
                focus_ring_color="#000000",
                shortcuts=cast(Any, ["not-a-spec"]),
            )


class TestR1DomainPortProtocols:
    """R1 领域基础端口 @runtime_checkable 契约测试。"""

    def test_preference_repository_protocol_runtime_checkable(self) -> None:
        """验证 AccessibilityPreferenceRepositoryPort 支持 runtime isinstance 检查。"""

        class _FakeRepo:
            async def get_by_user_id(self, user_id: UUID) -> AccessibilityPreference | None:
                return None

            async def upsert(self, preference: AccessibilityPreference) -> AccessibilityPreference:
                return preference

            async def delete_by_user_id(self, user_id: UUID) -> bool:
                return False

        class _IncompleteRepo:
            async def get_by_user_id(self, user_id: UUID) -> AccessibilityPreference | None:
                return None

        assert isinstance(_FakeRepo(), AccessibilityPreferenceRepositoryPort)
        assert not isinstance(_IncompleteRepo(), AccessibilityPreferenceRepositoryPort)

    def test_html_auditor_protocol_runtime_checkable(self) -> None:
        """验证 HtmlAccessibilityAuditorPort 支持 runtime isinstance 检查。"""

        class _FakeAuditor:
            async def audit(self, html: str, *, level: WcagLevel = WcagLevel.AA) -> HtmlAuditReport:
                return HtmlAuditReport(
                    level=level,
                    passed=True,
                    total_checks=0,
                    passed_checks=0,
                    pass_rate=100.0,
                    checked_rules=(),
                    inapplicable_rules=(),
                    issues=(),
                )

        assert isinstance(_FakeAuditor(), HtmlAccessibilityAuditorPort)
        assert not isinstance(object(), HtmlAccessibilityAuditorPort)
