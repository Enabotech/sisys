"""领域层 WCAG 2.1 AA 对比度计算引擎、权威设计令牌与双重编码服务。

严格遵循 W3C WCAG 2.1 sRGB 线性化公式（阈值常数 ``0.04045``）与未舍入精确比值判别，
纯 Python 标准库实现，零第三方依赖。

Author: SISYS Team
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.exceptions import EntityValidationError, ValidationError
from src.domain.value_objects.accessibility import (
    DUAL_ENCODED_STATUS_CODES,
    SUPPORTED_THEMES,
    AccessibilityTokenPalette,
    ColorHex,
    ContrastEvaluation,
    ContrastTarget,
    DualEncodedStatus,
    KeyboardShortcutSpec,
    StatusTone,
    WcagLevel,
)

# W3C WCAG 2.1 2021 勘误标准 sRGB 线性化常数与相对亮度权重
_SRGB_LINEAR_THRESHOLD: float = 0.04045
_SRGB_LOW_DIVISOR: float = 12.92
_SRGB_OFFSET: float = 0.055
_SRGB_SCALE: float = 1.055
_SRGB_GAMMA: float = 2.4
_LUMINANCE_WEIGHT_R: float = 0.2126
_LUMINANCE_WEIGHT_G: float = 0.7152
_LUMINANCE_WEIGHT_B: float = 0.0722

# WCAG 2.1 对比度目标阈值：(AA, AAA)——SC 1.4.11 无独立 AAA 阈值，沿用基线 3.0
_TARGET_THRESHOLDS: dict[ContrastTarget, tuple[float, float]] = {
    ContrastTarget.NORMAL_TEXT: (4.5, 7.0),
    ContrastTarget.LARGE_TEXT: (3.0, 4.5),
    ContrastTarget.UI_COMPONENT: (3.0, 3.0),
}

# 8 项快捷键冻结真源（对齐 prd.md:1967,2014 与 ux-design-specification.md:1442,1444）
_STANDARD_SHORTCUTS: tuple[KeyboardShortcutSpec, ...] = (
    KeyboardShortcutSpec(
        keys="Ctrl+1",
        action_id="navigate.cockpit",
        description_zh="切换到决策舱页面",
        description_en="Switch to Decision Cockpit",
        scope="global",
    ),
    KeyboardShortcutSpec(
        keys="Ctrl+2",
        action_id="navigate.workspace",
        description_zh="切换到工作台页面",
        description_en="Switch to Analysis Workspace",
        scope="global",
    ),
    KeyboardShortcutSpec(
        keys="Ctrl+3",
        action_id="navigate.strategy_map",
        description_zh="切换到战略地图页面",
        description_en="Switch to Strategy Map",
        scope="global",
    ),
    KeyboardShortcutSpec(
        keys="Esc",
        action_id="modal.close",
        description_zh="关闭当前弹窗或抽屉",
        description_en="Close active dialog or drawer",
        scope="global",
    ),
    KeyboardShortcutSpec(
        keys="ArrowLeft",
        action_id="slider.decrement",
        description_zh="权重滑块向最小方向步进减少",
        description_en="Decrease slider value by one step",
        scope="slider",
    ),
    KeyboardShortcutSpec(
        keys="ArrowRight",
        action_id="slider.increment",
        description_zh="权重滑块向最大方向步进增加",
        description_en="Increase slider value by one step",
        scope="slider",
    ),
    KeyboardShortcutSpec(
        keys="Home",
        action_id="slider.min",
        description_zh="权重滑块跳转至最小值",
        description_en="Jump slider to minimum value",
        scope="slider",
    ),
    KeyboardShortcutSpec(
        keys="End",
        action_id="slider.max",
        description_zh="权重滑块跳转至最大值",
        description_en="Jump slider to maximum value",
        scope="slider",
    ),
)

# 三套经 W3C 0.04045 公式实测达标的权威设计色板（DC-2）
_LIGHT_COLORS: dict[str, str] = {
    "bg_primary": "#FFFFFF",
    "bg_surface": "#F5F5F5",
    "text_primary": "#262626",
    "text_body": "#595959",
    "text_secondary": "#6B6B6B",
    "brand_primary": "#0958D9",
    "brand_hover": "#003EB3",
    "focus_ring": "#0958D9",
    "border_ui": "#767676",
    "status_success_fg": "#006644",
    "status_success_bg": "#E6F7F1",
    "status_warning_fg": "#8C5000",
    "status_warning_bg": "#FFF8E6",
    "status_danger_fg": "#B91C1C",
    "status_danger_bg": "#FFF1F0",
    "status_info_fg": "#0958D9",
    "status_info_bg": "#E6F4FF",
}

_DARK_COLORS: dict[str, str] = {
    "bg_primary": "#141414",
    "bg_surface": "#1F1F1F",
    "text_primary": "#E6E6E6",
    "text_body": "#CCCCCC",
    "text_secondary": "#B3B3B3",
    "brand_primary": "#69B1FF",
    "brand_hover": "#91CAFF",
    "focus_ring": "#69B1FF",
    "border_ui": "#8C8C8C",
    "status_success_fg": "#52C41A",
    "status_success_bg": "#162312",
    "status_warning_fg": "#FAAD14",
    "status_warning_bg": "#2B2111",
    "status_danger_fg": "#FF7875",
    "status_danger_bg": "#2A1215",
    "status_info_fg": "#69B1FF",
    "status_info_bg": "#111D2C",
}

_HIGH_CONTRAST_COLORS: dict[str, str] = {
    "bg_primary": "#FFFFFF",
    "bg_surface": "#F5F5F5",
    "text_primary": "#000000",
    "text_body": "#1A1A1A",
    "text_secondary": "#333333",
    "brand_primary": "#003399",
    "brand_hover": "#001F66",
    "focus_ring": "#003399",
    "border_ui": "#333333",
    "status_success_fg": "#005A32",
    "status_success_bg": "#E6F7F1",
    "status_warning_fg": "#7A4100",
    "status_warning_bg": "#FFF8E6",
    "status_danger_fg": "#990000",
    "status_danger_bg": "#FFF1F0",
    "status_info_fg": "#003399",
    "status_info_bg": "#E6F4FF",
}

_PALETTES: dict[str, AccessibilityTokenPalette] = {
    "light": AccessibilityTokenPalette(
        theme="light",
        wcag_level=WcagLevel.AA,
        colors=_LIGHT_COLORS,
        focus_ring_color=_LIGHT_COLORS["focus_ring"],
        shortcuts=_STANDARD_SHORTCUTS,
    ),
    "dark": AccessibilityTokenPalette(
        theme="dark",
        wcag_level=WcagLevel.AA,
        colors=_DARK_COLORS,
        focus_ring_color=_DARK_COLORS["focus_ring"],
        shortcuts=_STANDARD_SHORTCUTS,
    ),
    "high-contrast": AccessibilityTokenPalette(
        theme="high-contrast",
        wcag_level=WcagLevel.AAA,
        colors=_HIGH_CONTRAST_COLORS,
        focus_ring_color=_HIGH_CONTRAST_COLORS["focus_ring"],
        shortcuts=_STANDARD_SHORTCUTS,
    ),
}


@dataclass(frozen=True)
class _StatusSpec:
    """内部 9 态双重编码定义元数据。"""

    status_code: str
    tone: StatusTone
    label_zh: str
    label_en: str
    symbol: str
    aria_role: str
    aria_live: str
    fg_key: str
    bg_key: str


_STATUS_SPECS: dict[str, _StatusSpec] = {
    "healthy": _StatusSpec(
        "healthy", StatusTone.SUCCESS, "健康", "Healthy", "✓", "status", "polite", "status_success_fg", "status_success_bg"
    ),
    "degraded": _StatusSpec(
        "degraded", StatusTone.WARNING, "降级", "Degraded", "▲", "status", "polite", "status_warning_fg", "status_warning_bg"
    ),
    "unhealthy": _StatusSpec(
        "unhealthy", StatusTone.DANGER, "异常", "Unhealthy", "✕", "alert", "assertive", "status_danger_fg", "status_danger_bg"
    ),
    "unavailable": _StatusSpec(
        "unavailable",
        StatusTone.DANGER,
        "不可用",
        "Unavailable",
        "⊘",
        "alert",
        "assertive",
        "status_danger_fg",
        "status_danger_bg",
    ),
    "unknown": _StatusSpec(
        "unknown", StatusTone.NEUTRAL, "未知", "Unknown", "?", "status", "polite", "text_secondary", "bg_surface"
    ),
    "success": _StatusSpec(
        "success", StatusTone.SUCCESS, "成功", "Success", "✓", "status", "polite", "status_success_fg", "status_success_bg"
    ),
    "warning": _StatusSpec(
        "warning", StatusTone.WARNING, "警告", "Warning", "▲", "status", "polite", "status_warning_fg", "status_warning_bg"
    ),
    "danger": _StatusSpec(
        "danger", StatusTone.DANGER, "危险", "Danger", "✕", "alert", "assertive", "status_danger_fg", "status_danger_bg"
    ),
    "info": _StatusSpec("info", StatusTone.INFO, "提示", "Info", "ℹ", "status", "polite", "status_info_fg", "status_info_bg"),
}


def _linearize_channel(channel_8bit: int) -> float:
    """将 8 位 sRGB 通道值按 W3C WCAG 2.1 公式转换为线性分量。"""
    srgb = channel_8bit / 255.0
    if srgb <= _SRGB_LINEAR_THRESHOLD:
        return srgb / _SRGB_LOW_DIVISOR
    return float(((srgb + _SRGB_OFFSET) / _SRGB_SCALE) ** _SRGB_GAMMA)


def _to_color_hex(color: str | ColorHex) -> ColorHex:
    """统一将原始字符串或 ColorHex 转换为已校验 ColorHex。"""
    if isinstance(color, ColorHex):
        return color
    return ColorHex(color)


class WcagComplianceService:
    """WCAG 2.1 AA/AAA 合规对比度计算、设计令牌目录与双重编码领域服务。"""

    def relative_luminance(self, color: str | ColorHex) -> float:
        """按 W3C WCAG 2.1 公式计算十六进制颜色的相对亮度。

        Args:
            color: 6 位十六进制颜色字符串或 ``ColorHex`` 实例。

        Returns:
            区间 ``[0.0, 1.0]`` 的相对亮度浮点数。

        Raises:
            EntityValidationError: 色值非法时抛出（``EXCEPTION_242``）。
        """
        hex_color = _to_color_hex(color)
        r, g, b = hex_color.rgb_tuple()
        return (
            _LUMINANCE_WEIGHT_R * _linearize_channel(r)
            + _LUMINANCE_WEIGHT_G * _linearize_channel(g)
            + _LUMINANCE_WEIGHT_B * _linearize_channel(b)
        )

    def evaluate_contrast(
        self,
        foreground: str | ColorHex,
        background: str | ColorHex,
        target: ContrastTarget = ContrastTarget.NORMAL_TEXT,
    ) -> ContrastEvaluation:
        """计算前景与背景色的 WCAG 2.1 对比度并按未舍入精确比值判定达标状态。

        Args:
            foreground: 前景色（``#RRGGBB`` 或 ``ColorHex``）。
            background: 背景色（``#RRGGBB`` 或 ``ColorHex``）。
            target: 对比度评估目标类别，默认常规文本。

        Returns:
            包含展示比值、未舍入精确比值及 AA/AAA 判定结论的 ``ContrastEvaluation``。

        Raises:
            EntityValidationError: 色值非法或 ``target`` 非 ``ContrastTarget`` 枚举实例时抛出。
        """
        if not isinstance(target, ContrastTarget):
            raise EntityValidationError(
                message=f"对比度目标必须为 ContrastTarget 枚举实例: {target!r}",
                context={"entity": "ContrastEvaluation", "field": "target", "value": repr(target)},
            )
        fg_hex = _to_color_hex(foreground)
        bg_hex = _to_color_hex(background)
        l1 = self.relative_luminance(fg_hex)
        l2 = self.relative_luminance(bg_hex)
        lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
        exact_ratio = (lighter + 0.05) / (darker + 0.05)
        required_aa, required_aaa = _TARGET_THRESHOLDS[target]
        return ContrastEvaluation(
            foreground=fg_hex.value,
            background=bg_hex.value,
            ratio=round(exact_ratio, 2),
            exact_ratio=exact_ratio,
            target=target,
            passes_aa=exact_ratio >= required_aa,
            passes_aaa=exact_ratio >= required_aaa,
            required_aa_ratio=required_aa,
            required_aaa_ratio=required_aaa,
        )

    def get_token_palette(self, theme: str = "light") -> AccessibilityTokenPalette:
        """按严格小写主题名返回权威合规设计令牌目录。

        Args:
            theme: 主题名（``light`` / ``dark`` / ``high-contrast``）。

        Returns:
            对应主题的不可变 ``AccessibilityTokenPalette``。

        Raises:
            ValidationError: 主题名非支持值或大小写不匹配时抛出（``EXCEPTION_201``）。
        """
        if not isinstance(theme, str) or theme not in _PALETTES:
            raise ValidationError(
                message=f"不支持的无障碍主题 {theme!r}，允许值: {', '.join(SUPPORTED_THEMES)}",
                context={"field": "theme", "reason": "unsupported_theme"},
            )
        return _PALETTES[theme]

    def encode_status(
        self,
        status_code: str,
        *,
        high_contrast: bool = False,
        theme: str | None = None,
    ) -> DualEncodedStatus:
        """将系统状态码转换为色盲友好双重编码表示，未知码统一回落 ``unknown``。

        Args:
            status_code: 状态码字符串（忽略首尾空白与大小写）。
            high_contrast: 是否切换高对比度 AAA 色板（当 ``theme`` 为 ``None`` 时生效）。
            theme: 可选显式主题名（``light`` / ``dark`` / ``high-contrast``），传入时优先于 ``high_contrast``。

        Returns:
            包含非颜色语义符号、中英文标签、ARIA 角色与实测对比度的 ``DualEncodedStatus``。

        Raises:
            ValidationError: 显式传入不支持的 ``theme`` 时抛出（``EXCEPTION_201``）。
        """
        normalized = status_code.strip().lower() if isinstance(status_code, str) else ""
        spec = _STATUS_SPECS.get(normalized, _STATUS_SPECS["unknown"])
        target_theme = theme if theme is not None else ("high-contrast" if high_contrast else "light")
        palette = self.get_token_palette(target_theme)
        fg = palette.colors[spec.fg_key]
        bg = palette.colors[spec.bg_key]
        evaluation = self.evaluate_contrast(fg, bg, ContrastTarget.NORMAL_TEXT)
        return DualEncodedStatus(
            status_code=spec.status_code,
            tone=spec.tone,
            label_zh=spec.label_zh,
            label_en=spec.label_en,
            symbol=spec.symbol,
            aria_role=spec.aria_role,
            aria_live=spec.aria_live,
            foreground=fg,
            background=bg,
            contrast_ratio=evaluation.ratio,
        )

    def list_status_catalog(
        self,
        *,
        high_contrast: bool = False,
        theme: str | None = None,
    ) -> tuple[DualEncodedStatus, ...]:
        """按冻结真源顺序返回全部 9 态色盲友好双重编码目录。

        Args:
            high_contrast: 是否使用高对比度 AAA 色板（当 ``theme`` 为 ``None`` 时生效）。
            theme: 可选显式主题名（``light`` / ``dark`` / ``high-contrast``），传入时优先于 ``high_contrast``。

        Returns:
            定序 9 项 ``DualEncodedStatus`` 元组。

        Raises:
            ValidationError: 显式传入不支持的 ``theme`` 时抛出（``EXCEPTION_201``）。
        """
        if theme is not None:
            self.get_token_palette(theme)
        return tuple(self.encode_status(code, high_contrast=high_contrast, theme=theme) for code in DUAL_ENCODED_STATUS_CODES)


__all__ = ["WcagComplianceService"]
