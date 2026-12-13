"""Story 7-5 — 领域层 WCAG 2.1 AA 对比度引擎、权威色板与双重编码单元测试。

覆盖：
- ``ColorHex`` 严格 6 位 hex 校验（禁尾随换行、3 位简写、非字符串）与大小写归一化
- sRGB 线性化相对亮度与独立 W3C 参考值（``#767676/#FFFFFF = 4.54:1``）防公式同向漂移
- 未舍入精确对比度判定（``4.496 < 4.5`` 判失败）、旧 UX 色值 ``#1890FF`` / ``#B86E00`` 勘误
- 三套权威设计令牌（``light`` / ``dark`` / ``high-contrast``）全部文本对及 1.4.11 非文本焦点环/边框逐对自证
- ``MappingProxyType`` 不可变色板、``max_flash_frequency_hz = 3``、8 项快捷键目录（含滑块 4 键）
- 9 态色盲友好双重编码目录、ARIA 角色分层与未知状态统一回落 ``unknown``
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Any, cast

import pytest

from src.domain.exceptions import EntityValidationError, ValidationError
from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import (
    COLOR_TOKEN_KEYS,
    DUAL_ENCODED_STATUS_CODES,
    FOCUS_RING_MIN_WIDTH_PX,
    FONT_SCALE_MAX_PERCENT,
    FONT_SCALE_MIN_PERCENT,
    FONT_SCALE_STEP_PERCENT,
    MAX_FLASH_FREQUENCY_HZ,
    SUPPORTED_THEMES,
    ColorHex,
    ContrastTarget,
    StatusTone,
    WcagLevel,
)


class TestColorHex:
    """ColorHex 值对象严格校验测试。"""

    def test_valid_hex_normalized_uppercase_and_rgb(self) -> None:
        """合法 6 位十六进制归一为大写并正确解析 RGB 分量。"""
        color = ColorHex("#0958d9")
        assert color.value == "#0958D9"
        assert color.rgb_tuple() == (9, 88, 217)

    @pytest.mark.parametrize(
        "bad_value",
        [
            "",
            "FFFFFF",
            "#FFF",
            "#FFFF",
            "#FFFFFFF",
            "#GGGGGG",
            "#FFFFFF\n",
            " #FFFFFF",
            "#FFFFFF ",
            123456,
            None,
        ],
    )
    def test_invalid_hex_raises_entity_validation_error(self, bad_value: Any) -> None:
        """非法十六进制、尾随换行与非字符串均抛出 EntityValidationError(EXCEPTION_242)。"""
        with pytest.raises(EntityValidationError) as exc_info:
            ColorHex(cast(str, bad_value))
        assert exc_info.value.code == "EXCEPTION_242"
        assert exc_info.value.context.get("entity") == "ColorHex"
        assert exc_info.value.context.get("field") == "value"


class TestWcagContrastEngine:
    """WCAG 2.1 相对亮度与对比度计算引擎测试。"""

    def setup_method(self) -> None:
        """初始化纯领域服务实例。"""
        self.service = WcagComplianceService()

    def test_relative_luminance_anchors(self) -> None:
        """验证黑白端点、低段线性通道（#0A0A0A 锚定 12.92 除数）与纯三原色相对亮度。"""
        assert self.service.relative_luminance("#000000") == pytest.approx(0.0, abs=1e-9)
        assert self.service.relative_luminance("#FFFFFF") == pytest.approx(1.0, abs=1e-9)
        # 通道 10/255 <= 0.04045 走低段线性分支（锁死 12.92）；通道 11/255 > 0.04045 走高段 gamma 2.4（夹逼 0.04045 阈值）
        assert self.service.relative_luminance("#0A0A0A") == pytest.approx(10 / 255 / 12.92, abs=1e-9)
        assert self.service.relative_luminance("#0B0B0B") == pytest.approx(((11 / 255 + 0.055) / 1.055) ** 2.4, abs=1e-9)
        assert self.service.relative_luminance(ColorHex("#00FF00")) == pytest.approx(0.7152, abs=1e-6)
        assert self.service.relative_luminance("#FF0000") == pytest.approx(0.2126, abs=1e-6)
        assert self.service.relative_luminance("#0000FF") == pytest.approx(0.0722, abs=1e-6)

    def test_independent_w3c_reference_values(self) -> None:
        """独立 W3C 参考值锚点：黑白 21:1、同色 1:1、#767676/#FFFFFF = 4.54:1。"""
        bw = self.service.evaluate_contrast("#FFFFFF", "#000000")
        assert bw.ratio == 21.0
        assert bw.exact_ratio == pytest.approx(21.0, abs=1e-9)
        assert bw.passes_aa is True
        assert bw.passes_aaa is True

        same = self.service.evaluate_contrast(ColorHex("#123456"), ColorHex("#123456"))
        assert same.ratio == 1.0
        assert same.passes_aa is False
        assert same.passes_aaa is False

        w3c_anchor = self.service.evaluate_contrast("#767676", "#FFFFFF")
        assert w3c_anchor.ratio == 4.54
        assert w3c_anchor.exact_ratio == pytest.approx(4.542225, abs=1e-5)
        assert w3c_anchor.passes_aa is True
        assert w3c_anchor.passes_aaa is False

    def test_ux_spec_legacy_colors_fail_aa(self) -> None:
        """UX 规格书旧色值数学勘误验证：#1890FF(3.24:1) 与 #B86E00(3.99:1) 在白底不达 4.5:1。"""
        blue = self.service.evaluate_contrast("#1890FF", "#FFFFFF", ContrastTarget.NORMAL_TEXT)
        assert blue.ratio == 3.24
        assert blue.passes_aa is False

        warn = self.service.evaluate_contrast("#B86E00", "#FFFFFF", ContrastTarget.NORMAL_TEXT)
        assert warn.ratio == 3.99
        assert warn.passes_aa is False

    def test_unrounded_exact_ratio_prevents_rounding_false_pass(self) -> None:
        """精确比值 4.496 / 6.9951 舍入后为 4.5 / 7.0，但按未舍入精确比值必须判 AA / AAA 失败。"""
        result = self.service.evaluate_contrast("#767776", "#FFFFFF", ContrastTarget.NORMAL_TEXT)
        assert (result.required_aa_ratio, result.required_aaa_ratio) == (4.5, 7.0)
        assert 4.495 <= result.exact_ratio < 4.5
        assert result.ratio == 4.5
        assert result.passes_aa is False

        # AAA 边界双侧夹逼：#575A56 精确 6.9951（舍入 7.0 须失败） vs #595959 精确 7.0047（通过）
        aaa_fail = self.service.evaluate_contrast("#575A56", "#FFFFFF", ContrastTarget.NORMAL_TEXT)
        assert 6.995 <= aaa_fail.exact_ratio < 7.0
        assert aaa_fail.ratio == 7.0
        assert aaa_fail.passes_aa is True
        assert aaa_fail.passes_aaa is False

        aaa_pass = self.service.evaluate_contrast("#595959", "#FFFFFF", ContrastTarget.NORMAL_TEXT)
        assert aaa_pass.exact_ratio >= 7.0
        assert aaa_pass.passes_aaa is True

    def test_target_thresholds_large_text_and_ui_component(self) -> None:
        """验证 LARGE_TEXT(AA 3.0/AAA 4.5) 与 UI_COMPONENT(SC 1.4.11 AA/AAA 基线均 3.0) 的正负双侧判定。"""
        large = self.service.evaluate_contrast("#1890FF", "#FFFFFF", ContrastTarget.LARGE_TEXT)
        assert large.required_aa_ratio == 3.0
        assert large.required_aaa_ratio == 4.5
        assert large.passes_aa is True
        assert large.passes_aaa is False

        large_fail = self.service.evaluate_contrast("#959595", "#FFFFFF", ContrastTarget.LARGE_TEXT)
        assert large_fail.exact_ratio < 3.0 and large_fail.passes_aa is False

        ui = self.service.evaluate_contrast("#1890FF", "#FFFFFF", ContrastTarget.UI_COMPONENT)
        assert ui.required_aa_ratio == 3.0
        assert ui.required_aaa_ratio == 3.0
        assert ui.passes_aa is True
        assert ui.passes_aaa is True

        ui_fail = self.service.evaluate_contrast("#959595", "#FFFFFF", ContrastTarget.UI_COMPONENT)
        assert ui_fail.exact_ratio < 3.0 and ui_fail.passes_aa is False and ui_fail.passes_aaa is False

    def test_invalid_target_raises_entity_validation_error(self) -> None:
        """非 ContrastTarget 枚举入参（含裸字符串）抛出 EntityValidationError(242)。"""
        with pytest.raises(EntityValidationError) as exc_info:
            self.service.evaluate_contrast("#000000", "#FFFFFF", cast(ContrastTarget, "normal_text"))
        assert exc_info.value.code == "EXCEPTION_242"


class TestTokenPalettesAndShortcuts:
    """三套权威设计令牌、1.4.11 非文本自证与 8 项快捷键目录测试。"""

    def setup_method(self) -> None:
        """初始化纯领域服务实例。"""
        self.service = WcagComplianceService()

    @pytest.mark.parametrize("theme", SUPPORTED_THEMES)
    def test_palette_metadata_immutability_and_keys(self, theme: str) -> None:
        """三套色板均为深度不可变 MappingProxyType、含 17 标准键、焦点环/缩放/闪烁与 8 项快捷键。"""
        palette = self.service.get_token_palette(theme)
        assert palette.theme == theme
        assert isinstance(palette.colors, MappingProxyType)
        assert tuple(palette.colors.keys()) == COLOR_TOKEN_KEYS
        assert palette.focus_ring_width_px == 2
        assert palette.focus_ring_style == "solid"
        assert palette.focus_ring_color == palette.colors["focus_ring"]
        assert palette.font_scale_min_percent == 100
        assert palette.font_scale_max_percent == 200
        assert palette.font_scale_step_percent == 10
        assert palette.reduced_motion_supported is True
        assert palette.reduced_motion_policy == "respect-prefers-reduced-motion"
        assert palette.max_flash_frequency_hz == 3
        assert len(palette.shortcuts) == 8
        assert [(s.keys, s.action_id, s.scope) for s in palette.shortcuts] == [
            ("Ctrl+1", "navigate.cockpit", "global"),
            ("Ctrl+2", "navigate.workspace", "global"),
            ("Ctrl+3", "navigate.strategy_map", "global"),
            ("Esc", "modal.close", "global"),
            ("ArrowLeft", "slider.decrement", "slider"),
            ("ArrowRight", "slider.increment", "slider"),
            ("Home", "slider.min", "slider"),
            ("End", "slider.max", "slider"),
        ]
        assert FOCUS_RING_MIN_WIDTH_PX == 2
        assert (FONT_SCALE_MIN_PERCENT, FONT_SCALE_MAX_PERCENT, FONT_SCALE_STEP_PERCENT) == (100, 200, 10)
        assert MAX_FLASH_FREQUENCY_HZ == 3
        with pytest.raises(TypeError):
            cast(Any, palette.colors)["bg_primary"] = "#000000"

    @pytest.mark.parametrize("theme", ["light", "dark"])
    def test_light_and_dark_palettes_pass_aa_text_and_ui_components(self, theme: str) -> None:
        """light 与 dark 色板全部文本对在主/次背景及状态底色均 ≥4.5:1，焦点环/边框均 ≥3.0:1。"""
        palette = self.service.get_token_palette(theme)
        assert palette.wcag_level == WcagLevel.AA
        c = palette.colors
        for bg_key in ("bg_primary", "bg_surface"):
            for fg_key in ("text_primary", "text_body", "text_secondary", "brand_primary", "brand_hover"):
                ev = self.service.evaluate_contrast(c[fg_key], c[bg_key], ContrastTarget.NORMAL_TEXT)
                assert ev.passes_aa, f"{theme} {fg_key} on {bg_key} 对比度 {ev.exact_ratio:.3f} < 4.5"
            for ui_key in ("focus_ring", "border_ui"):
                ev = self.service.evaluate_contrast(c[ui_key], c[bg_key], ContrastTarget.UI_COMPONENT)
                assert ev.passes_aa, f"{theme} {ui_key} on {bg_key} 对比度 {ev.exact_ratio:.3f} < 3.0"
        for status_name in ("success", "warning", "danger", "info"):
            fg = c[f"status_{status_name}_fg"]
            bg = c[f"status_{status_name}_bg"]
            assert self.service.evaluate_contrast(fg, bg, ContrastTarget.NORMAL_TEXT).passes_aa
            assert self.service.evaluate_contrast(fg, c["bg_primary"], ContrastTarget.NORMAL_TEXT).passes_aa
            assert self.service.evaluate_contrast(fg, c["bg_surface"], ContrastTarget.NORMAL_TEXT).passes_aa

    def test_high_contrast_palette_passes_aaa_all_pairs(self) -> None:
        """high-contrast 色板全部文本对在主/次背景及状态底色均 ≥7.0:1，非文本均 ≥3.0:1。"""
        palette = self.service.get_token_palette("high-contrast")
        assert palette.wcag_level == WcagLevel.AAA
        c = palette.colors
        for bg_key in ("bg_primary", "bg_surface"):
            for fg_key in ("text_primary", "text_body", "text_secondary", "brand_primary", "brand_hover"):
                ev = self.service.evaluate_contrast(c[fg_key], c[bg_key], ContrastTarget.NORMAL_TEXT)
                assert ev.passes_aaa, f"high-contrast {fg_key} on {bg_key} 对比度 {ev.exact_ratio:.3f} < 7.0"
            for ui_key in ("focus_ring", "border_ui"):
                ev = self.service.evaluate_contrast(c[ui_key], c[bg_key], ContrastTarget.UI_COMPONENT)
                assert ev.passes_aa, f"high-contrast {ui_key} on {bg_key} 对比度 {ev.exact_ratio:.3f} < 3.0"
        for status_name in ("success", "warning", "danger", "info"):
            fg = c[f"status_{status_name}_fg"]
            bg = c[f"status_{status_name}_bg"]
            assert self.service.evaluate_contrast(fg, bg, ContrastTarget.NORMAL_TEXT).passes_aaa
            assert self.service.evaluate_contrast(fg, c["bg_primary"], ContrastTarget.NORMAL_TEXT).passes_aaa
            assert self.service.evaluate_contrast(fg, c["bg_surface"], ContrastTarget.NORMAL_TEXT).passes_aaa

    @pytest.mark.parametrize("bad_theme", ["LIGHT", "Dark", "unknown", ""])
    def test_invalid_or_uppercase_theme_raises_validation_error(self, bad_theme: str) -> None:
        """严格小写匹配主题，大写或非法主题抛出 ValidationError(EXCEPTION_201)。"""
        with pytest.raises(ValidationError) as exc_info:
            self.service.get_token_palette(bad_theme)
        assert exc_info.value.code == "EXCEPTION_201"


class TestDualEncodedStatusCatalog:
    """9 态双重编码目录、ARIA 分层与未知状态兜底测试。"""

    def setup_method(self) -> None:
        """初始化纯领域服务实例。"""
        self.service = WcagComplianceService()

    def test_list_status_catalog_nine_states_and_aria_split(self) -> None:
        """9 态按字面冻结真源定序、逐项校验中英文标签/符号/色调与 ARIA 分层。"""
        catalog = self.service.list_status_catalog(high_contrast=False)
        assert DUAL_ENCODED_STATUS_CODES == (
            "healthy",
            "degraded",
            "unhealthy",
            "unavailable",
            "unknown",
            "success",
            "warning",
            "danger",
            "info",
        )
        assert [(s.status_code, s.tone, s.label_zh, s.label_en, s.symbol, s.aria_role, s.aria_live) for s in catalog] == [
            ("healthy", StatusTone.SUCCESS, "健康", "Healthy", "✓", "status", "polite"),
            ("degraded", StatusTone.WARNING, "降级", "Degraded", "▲", "status", "polite"),
            ("unhealthy", StatusTone.DANGER, "异常", "Unhealthy", "✕", "alert", "assertive"),
            ("unavailable", StatusTone.DANGER, "不可用", "Unavailable", "⊘", "alert", "assertive"),
            ("unknown", StatusTone.NEUTRAL, "未知", "Unknown", "?", "status", "polite"),
            ("success", StatusTone.SUCCESS, "成功", "Success", "✓", "status", "polite"),
            ("warning", StatusTone.WARNING, "警告", "Warning", "▲", "status", "polite"),
            ("danger", StatusTone.DANGER, "危险", "Danger", "✕", "alert", "assertive"),
            ("info", StatusTone.INFO, "提示", "Info", "ℹ", "status", "polite"),
        ]
        assert all(item.contrast_ratio >= 4.5 for item in catalog)

    def test_dark_theme_status_catalog_uses_dark_palette_tokens(self) -> None:
        """显式 theme='dark' 时 9 态全部取暗色主题色板令牌且对比度均 ≥6.85:1；非法 theme 抛 201。"""
        dark_pal = self.service.get_token_palette("dark")
        dark_catalog = self.service.list_status_catalog(theme="dark")
        assert len(dark_catalog) == 9
        by_code = {item.status_code: item for item in dark_catalog}
        assert by_code["healthy"].foreground == dark_pal.colors["status_success_fg"]
        assert by_code["healthy"].background == dark_pal.colors["status_success_bg"]
        assert by_code["unknown"].foreground == dark_pal.colors["text_secondary"]
        assert by_code["unknown"].background == dark_pal.colors["bg_surface"]
        assert all(item.contrast_ratio >= 6.85 for item in dark_catalog)

        with pytest.raises(ValidationError) as exc_info:
            self.service.encode_status("healthy", theme="DARK")
        assert exc_info.value.code == "EXCEPTION_201"

    def test_high_contrast_status_catalog_exceeds_aaa(self) -> None:
        """高对比度模式下全部 9 态实测对比度均 ≥7.0:1。"""
        catalog = self.service.list_status_catalog(high_contrast=True)
        assert len(catalog) == 9
        for item in catalog:
            assert item.contrast_ratio >= 7.0

    def test_encode_status_case_insensitive_and_unknown_fallback(self) -> None:
        """输入自动 strip().lower()，未知状态码统一兜底 unknown 中性态。"""
        degraded = self.service.encode_status("  DEGRADED ")
        assert degraded.status_code == "degraded"
        assert degraded.tone == StatusTone.WARNING
        assert degraded.symbol == "▲"
        assert degraded.label_zh == "降级"

        fallback = self.service.encode_status("totally_custom_state")
        assert fallback.status_code == "unknown"
        assert fallback.tone == StatusTone.NEUTRAL
        assert fallback.label_zh == "未知"
        assert fallback.label_en == "Unknown"
        assert fallback.symbol == "?"
        assert fallback.aria_role == "status"
        assert fallback.aria_live == "polite"
