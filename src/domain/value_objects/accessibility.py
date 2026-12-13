"""领域层无障碍设计（WCAG 2.1 AA）值对象、枚举与单一真源常量。

本模块严格遵守六边形架构领域层零外部依赖原则，仅使用 Python 标准库。

Author: SISYS Team
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from src.domain.exceptions import EntityValidationError

FONT_SCALE_MIN_PERCENT: int = 100
FONT_SCALE_MAX_PERCENT: int = 200
FONT_SCALE_STEP_PERCENT: int = 10
FOCUS_RING_MIN_WIDTH_PX: int = 2
FOCUS_RING_MAX_WIDTH_PX: int = 6
MAX_FLASH_FREQUENCY_HZ: int = 3
MAX_AUDIT_ELEMENT_SNIPPET_CHARS: int = 120

SUPPORTED_THEMES: tuple[str, ...] = ("light", "dark", "high-contrast")

COLOR_TOKEN_KEYS: tuple[str, ...] = (
    "bg_primary",
    "bg_surface",
    "text_primary",
    "text_body",
    "text_secondary",
    "brand_primary",
    "brand_hover",
    "focus_ring",
    "border_ui",
    "status_success_fg",
    "status_success_bg",
    "status_warning_fg",
    "status_warning_bg",
    "status_danger_fg",
    "status_danger_bg",
    "status_info_fg",
    "status_info_bg",
)

DUAL_ENCODED_STATUS_CODES: tuple[str, ...] = (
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

HTML_AUDIT_RULE_IDS: tuple[str, ...] = (
    "wcag-3.1.1-html-lang",
    "wcag-2.4.2-page-title",
    "wcag-1.1.1-img-alt",
    "wcag-1.3.1-form-label",
    "wcag-4.1.2-interactive-name",
    "wcag-1.3.1-heading-order",
    "wcag-1.3.1-table-headers",
    "wcag-2.4.7-focus-outline",
    "wcag-1.4.3-inline-contrast",
    "wcag-2.4.1-skip-link",
)

_HEX_COLOR_PATTERN = re.compile(r"#[0-9A-Fa-f]{6}")


class WcagLevel(str, Enum):
    """WCAG 2.1 合规等级枚举。"""

    AA = "AA"
    AAA = "AAA"


class ColorVisionMode(str, Enum):
    """色觉辅助模式枚举（4 值闭集，与高对比度布尔值正交）。"""

    STANDARD = "standard"
    PROTANOPIA = "protanopia"
    DEUTERANOPIA = "deuteranopia"
    TRITANOPIA = "tritanopia"


class ContrastTarget(str, Enum):
    """WCAG 2.1 对比度评估目标类别枚举。"""

    NORMAL_TEXT = "normal_text"
    LARGE_TEXT = "large_text"
    UI_COMPONENT = "ui_component"


class StatusTone(str, Enum):
    """双重编码状态语义色调枚举。"""

    SUCCESS = "success"
    WARNING = "warning"
    DANGER = "danger"
    INFO = "info"
    NEUTRAL = "neutral"


class AuditSeverity(str, Enum):
    """HTML 静态无障碍审计违规严重程度枚举。"""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class ColorHex:
    """严格 6 位十六进制色彩值对象（归一化为大写 ``#RRGGBB``）。

    Attributes:
        value: 大写 6 位十六进制颜色字符串。
    """

    value: str

    def __post_init__(self) -> None:
        """校验 6 位十六进制格式并归一为大写。"""
        if not isinstance(self.value, str) or _HEX_COLOR_PATTERN.fullmatch(self.value) is None:
            raise EntityValidationError(
                message=f"非法十六进制色值，必须为 6 位 #RRGGBB 格式: {self.value!r}",
                context={"entity": "ColorHex", "field": "value", "value": repr(self.value)},
            )
        object.__setattr__(self, "value", self.value.upper())

    def rgb_tuple(self) -> tuple[int, int, int]:
        """解析为 8 位整数 RGB 三元组。

        Returns:
            ``(red, green, blue)`` 三元组，各分量范围 ``0..255``。
        """
        hex_part = self.value[1:]
        return (int(hex_part[0:2], 16), int(hex_part[2:4], 16), int(hex_part[4:6], 16))


@dataclass(frozen=True)
class ContrastEvaluation:
    """WCAG 2.1 色彩对比度评估结果值对象。

    Attributes:
        foreground: 归一化大写前景色。
        background: 归一化大写背景色。
        ratio: 保留 2 位小数的展示对比度。
        exact_ratio: 未舍入精确对比度（用于严格阈值判定）。
        target: 对比度评估目标类别。
        passes_aa: 是否通过 WCAG 2.1 AA。
        passes_aaa: 是否通过 WCAG 2.1 AAA。
        required_aa_ratio: AA 最低要求比值。
        required_aaa_ratio: AAA 最低要求比值（UI_COMPONENT 沿用基线 3.0）。
    """

    foreground: str
    background: str
    ratio: float
    exact_ratio: float
    target: ContrastTarget
    passes_aa: bool
    passes_aaa: bool
    required_aa_ratio: float
    required_aaa_ratio: float


@dataclass(frozen=True)
class DualEncodedStatus:
    """色盲友好双重编码状态值对象。

    Attributes:
        status_code: 标准状态码。
        tone: 状态语义色调。
        label_zh: 中文状态文本。
        label_en: 英文状态文本。
        symbol: 非颜色语义符号。
        aria_role: ARIA 语义角色（``status`` 或 ``alert``）。
        aria_live: ARIA 实时播报级别（``polite`` 或 ``assertive``）。
        foreground: 前景色十六进制值。
        background: 背景色十六进制值。
        contrast_ratio: 前景与背景实测对比度（2 位小数）。
    """

    status_code: str
    tone: StatusTone
    label_zh: str
    label_en: str
    symbol: str
    aria_role: str
    aria_live: str
    foreground: str
    background: str
    contrast_ratio: float


@dataclass(frozen=True)
class KeyboardShortcutSpec:
    """键盘快捷键规范值对象。

    Attributes:
        keys: 组合键位表示。
        action_id: 绑定动作标识。
        description_zh: 中文说明。
        description_en: 英文说明。
        scope: 作用域（``global`` 或 ``slider``）。
    """

    keys: str
    action_id: str
    description_zh: str
    description_en: str
    scope: str


@dataclass(frozen=True)
class AccessibilityTokenPalette:
    """WCAG 2.1 合规设计令牌目录值对象（深度不可变）。

    Attributes:
        theme: 主题名称（``light`` / ``dark`` / ``high-contrast``）。
        wcag_level: 最低合规等级。
        colors: 17 项标准英文颜色键的不可变映射视图。
        focus_ring_color: 焦点环色值。
        focus_ring_width_px: 焦点环宽度像素。
        focus_ring_style: 焦点环边框样式。
        font_scale_min_percent: 最小字体缩放百分比。
        font_scale_max_percent: 最大字体缩放百分比。
        font_scale_step_percent: 字体缩放步进建议百分比。
        reduced_motion_supported: 是否支持减少动效。
        reduced_motion_policy: 减少动效策略标识。
        max_flash_frequency_hz: 最大允许闪烁频率上限（Hz）。
        shortcuts: 标准 8 项快捷键目录。
    """

    theme: str
    wcag_level: WcagLevel
    colors: Mapping[str, str]
    focus_ring_color: str
    focus_ring_width_px: int = FOCUS_RING_MIN_WIDTH_PX
    focus_ring_style: str = "solid"
    font_scale_min_percent: int = FONT_SCALE_MIN_PERCENT
    font_scale_max_percent: int = FONT_SCALE_MAX_PERCENT
    font_scale_step_percent: int = FONT_SCALE_STEP_PERCENT
    reduced_motion_supported: bool = True
    reduced_motion_policy: str = "respect-prefers-reduced-motion"
    max_flash_frequency_hz: int = MAX_FLASH_FREQUENCY_HZ
    shortcuts: tuple[KeyboardShortcutSpec, ...] = ()

    def __post_init__(self) -> None:
        """强制冻结颜色映射、校验色值格式与 17 项标准键完整，并强转快捷键为不可变元组。"""
        if not isinstance(self.colors, Mapping):
            raise EntityValidationError(
                message="设计令牌 colors 必须为映射类型",
                context={
                    "entity": "AccessibilityTokenPalette",
                    "field": "colors",
                    "value": repr(self.colors),
                },
            )
        raw_colors = dict(self.colors)
        if set(raw_colors.keys()) != set(COLOR_TOKEN_KEYS):
            raise EntityValidationError(
                message="设计令牌颜色键集合与 COLOR_TOKEN_KEYS 不一致",
                context={
                    "entity": "AccessibilityTokenPalette",
                    "field": "colors",
                    "value": str(sorted(raw_colors.keys())),
                },
            )
        normalized_colors = {key: ColorHex(val).value for key, val in raw_colors.items()}
        normalized_focus = ColorHex(self.focus_ring_color).value

        if not isinstance(self.shortcuts, Sequence) or isinstance(self.shortcuts, (str, bytes, bytearray, memoryview)):
            raise EntityValidationError(
                message="设计令牌 shortcuts 必须为 KeyboardShortcutSpec 序列",
                context={
                    "entity": "AccessibilityTokenPalette",
                    "field": "shortcuts",
                    "value": repr(self.shortcuts),
                },
            )
        shortcuts_tuple = tuple(self.shortcuts)
        for idx, item in enumerate(shortcuts_tuple):
            if not isinstance(item, KeyboardShortcutSpec):
                raise EntityValidationError(
                    message=f"设计令牌 shortcuts[{idx}] 必须为 KeyboardShortcutSpec 实例",
                    context={
                        "entity": "AccessibilityTokenPalette",
                        "field": "shortcuts",
                        "value": repr(item),
                    },
                )
        object.__setattr__(self, "colors", MappingProxyType(normalized_colors))
        object.__setattr__(self, "focus_ring_color", normalized_focus)
        object.__setattr__(self, "shortcuts", shortcuts_tuple)


@dataclass(frozen=True)
class HtmlAuditIssue:
    """HTML 静态无障碍审计单条违规明细值对象。

    Attributes:
        rule_id: 规则编号。
        wcag_criterion: WCAG 2.1 成功标准编号。
        severity: 严重级别（``error`` 或 ``warning``）。
        element: 违规元素开标签摘要（最多 120 字符）。
        message: 中文问题描述。
        remediation: 中文修复建议。
    """

    rule_id: str
    wcag_criterion: str
    severity: AuditSeverity
    element: str
    message: str
    remediation: str


@dataclass(frozen=True)
class HtmlAuditReport:
    """HTML 静态无障碍审计聚合报告值对象（W3C ACT/EARL 三态口径）。

    Attributes:
        level: 目标 WCAG 等级。
        passed: 是否通过（无 error 级违规时为 True）。
        total_checks: 本次触发适用的规则数。
        passed_checks: 适用规则中未触发 error 级违规的规则数。
        pass_rate: 通过率百分比（0–100，``total_checks == 0`` 时为 100.0）。
        checked_rules: 本次适用的规则编号元组。
        inapplicable_rules: 本次不适用的规则编号元组。
        issues: 违规明细元组。
    """

    level: WcagLevel
    passed: bool
    total_checks: int
    passed_checks: int
    pass_rate: float
    checked_rules: tuple[str, ...]
    inapplicable_rules: tuple[str, ...]
    issues: tuple[HtmlAuditIssue, ...]


__all__ = [
    "COLOR_TOKEN_KEYS",
    "DUAL_ENCODED_STATUS_CODES",
    "FOCUS_RING_MAX_WIDTH_PX",
    "FOCUS_RING_MIN_WIDTH_PX",
    "FONT_SCALE_MAX_PERCENT",
    "FONT_SCALE_MIN_PERCENT",
    "FONT_SCALE_STEP_PERCENT",
    "HTML_AUDIT_RULE_IDS",
    "MAX_AUDIT_ELEMENT_SNIPPET_CHARS",
    "MAX_FLASH_FREQUENCY_HZ",
    "SUPPORTED_THEMES",
    "AccessibilityTokenPalette",
    "AuditSeverity",
    "ColorHex",
    "ColorVisionMode",
    "ContrastEvaluation",
    "ContrastTarget",
    "DualEncodedStatus",
    "HtmlAuditIssue",
    "HtmlAuditReport",
    "KeyboardShortcutSpec",
    "StatusTone",
    "WcagLevel",
]
