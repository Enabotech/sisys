"""应用层无障碍设计服务端口（R2）、冻结 DTO 与单一真源上限常量。

组合领域层 R1 仓储端口与 R1 HTML 审计端口，为接口层（REST API / CLI）提供统一无障碍用例编排契约。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.value_objects.accessibility import (
    AccessibilityTokenPalette,
    ContrastEvaluation,
    ContrastTarget,
    DualEncodedStatus,
    HtmlAuditReport,
    WcagLevel,
)

MAX_CONTRAST_BATCH_PAIRS: int = 100
MAX_HTML_AUDIT_CHARS: int = 512_000
MAX_CLI_HTML_FILE_BYTES: int = 2 * 1024 * 1024

BRAND_COLOR_REQUIRED_KEYS: tuple[str, ...] = (
    "title_color",
    "header_bg_color",
    "grid_color",
    "callout_bg_color",
    "callout_text_color",
)

UPDATABLE_PREFERENCE_FIELDS: frozenset[str] = frozenset(
    {
        "color_vision_mode",
        "high_contrast",
        "reduced_motion",
        "font_scale_percent",
        "screen_reader_optimized",
        "keyboard_shortcuts_enabled",
        "focus_ring_width_px",
        "cli_no_color",
    }
)


@dataclass(frozen=True)
class PreferenceView:
    """用户无障碍偏好查询结果视图。

    Attributes:
        preference: 用户无障碍偏好领域实体。
        is_default: ``True`` 表示尚未落库而返回的系统默认配置。
    """

    preference: AccessibilityPreference
    is_default: bool


@dataclass(frozen=True)
class ContrastPairInput:
    """批量色彩对比度校验的单组输入 DTO。

    Attributes:
        foreground: 前景色十六进制字符串。
        background: 背景色十六进制字符串。
        target: 评估目标类别，默认常规文本。
        label: 语义标签。
    """

    foreground: str
    background: str
    target: ContrastTarget = ContrastTarget.NORMAL_TEXT
    label: str = ""


@dataclass(frozen=True)
class ContrastBatchItem:
    """批量色彩对比度校验的单条输出 DTO。

    Attributes:
        label: 语义标签。
        evaluation: WCAG 2.1 对比度评估明细。
    """

    label: str
    evaluation: ContrastEvaluation


@dataclass(frozen=True)
class ContrastBatchResult:
    """批量色彩对比度校验聚合结果 DTO。

    Attributes:
        all_passed_aa: 是否全部满足 WCAG 2.1 AA。
        all_passed_aaa: 是否全部满足 WCAG 2.1 AAA。
        results: 逐项评估明细元组。
    """

    all_passed_aa: bool
    all_passed_aaa: bool
    results: tuple[ContrastBatchItem, ...]


@dataclass(frozen=True)
class AccessibilityTokensSnapshot:
    """权威设计令牌与双重编码目录聚合快照 DTO。

    Attributes:
        palette: 对应主题的不可变设计令牌色板。
        statuses: 标准 9 态双重编码目录。
        wcag_standard: 合规标准标识。
    """

    palette: AccessibilityTokenPalette
    statuses: tuple[DualEncodedStatus, ...]
    wcag_standard: str = "WCAG 2.1 AA"


@dataclass(frozen=True)
class BrandColorCheckItem:
    """白标配色方案单项文本对比度检查结果 DTO。

    Attributes:
        role: 白标色键角色（``title_color`` / ``header_bg_color`` / ``callout_text_color``）。
        foreground: 参与评估的前景色。
        background: 参与评估的背景色。
        evaluation: WCAG 2.1 对比度评估明细。
    """

    role: str
    foreground: str
    background: str
    evaluation: ContrastEvaluation


@dataclass(frozen=True)
class BrandColorAuditResult:
    """白标五色方案 WCAG 合规审计结果 DTO。

    Attributes:
        passed_aa: 三组文本色对是否全部满足 WCAG 2.1 AA（不含装饰网格线）。
        passed_aaa: 三组文本色对是否全部满足 WCAG 2.1 AAA（不含装饰网格线）。
        checks: 三组文本色对检查明细。
        grid_advisory: 装饰网格线按 ``UI_COMPONENT`` 评估的信息提示。
        grid_exemption_note: WCAG 2.1 SC 1.4.11 纯装饰分隔豁免说明。
    """

    passed_aa: bool
    passed_aaa: bool
    checks: tuple[BrandColorCheckItem, ...]
    grid_advisory: ContrastEvaluation
    grid_exemption_note: str


@runtime_checkable
class AccessibilityServicePort(Protocol):
    """无障碍设计应用服务端口（R2 抽象）。"""

    async def get_preferences(self, user_id: UUID) -> PreferenceView:
        """读取用户无障碍偏好，未落库时返回默认配置且零写库。"""
        ...

    async def update_preferences(self, user_id: UUID, updates: Mapping[str, Any]) -> PreferenceView:
        """局部更新并原子持久化用户无障碍偏好。"""
        ...

    async def reset_preferences(self, user_id: UUID) -> PreferenceView:
        """幂等重置用户无障碍偏好为系统默认态。"""
        ...

    def get_tokens(self, theme: str = "light") -> AccessibilityTokensSnapshot:
        """查询指定主题的合规设计令牌与双重编码目录。"""
        ...

    def validate_contrast_batch(self, pairs: Sequence[ContrastPairInput]) -> ContrastBatchResult:
        """批量校验 1–100 组色值对的 WCAG 2.1 对比度。"""
        ...

    def audit_brand_colors(self, colors: Mapping[str, str]) -> BrandColorAuditResult:
        """审计白标五色方案的 WCAG 2.1 合规性并附装饰网格线提示。"""
        ...

    async def audit_html(self, html: str, *, level: WcagLevel = WcagLevel.AA) -> HtmlAuditReport:
        """审计 HTML 片段或完整文档的 WCAG 2.1 静态无障碍合规性。"""
        ...


__all__ = [
    "BRAND_COLOR_REQUIRED_KEYS",
    "MAX_CLI_HTML_FILE_BYTES",
    "MAX_CONTRAST_BATCH_PAIRS",
    "MAX_HTML_AUDIT_CHARS",
    "UPDATABLE_PREFERENCE_FIELDS",
    "AccessibilityServicePort",
    "AccessibilityTokensSnapshot",
    "BrandColorAuditResult",
    "BrandColorCheckItem",
    "ContrastBatchItem",
    "ContrastBatchResult",
    "ContrastPairInput",
    "PreferenceView",
]
