"""应用层无障碍设计用例编排服务（R2 实现）。

通过构造注入组合领域 R1 基础端口（偏好仓储、HTML 静态审计器）与领域服务 ``WcagComplianceService``，
承载偏好读写重置、权威设计令牌快照、对比度批量/白标五色校验与 HTML 静态审计守卫。

Author: SISYS Team
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from src.application.ports.accessibility import (
    BRAND_COLOR_REQUIRED_KEYS,
    MAX_CONTRAST_BATCH_PAIRS,
    MAX_HTML_AUDIT_CHARS,
    UPDATABLE_PREFERENCE_FIELDS,
    AccessibilityTokensSnapshot,
    BrandColorAuditResult,
    BrandColorCheckItem,
    ContrastBatchItem,
    ContrastBatchResult,
    ContrastPairInput,
    PreferenceView,
)
from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.exceptions import EntityValidationError, ValidationError
from src.domain.ports.accessibility_preference_repository import AccessibilityPreferenceRepositoryPort
from src.domain.ports.html_accessibility_auditor import HtmlAccessibilityAuditorPort
from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import (
    ContrastTarget,
    HtmlAuditReport,
    WcagLevel,
)

_GRID_EXEMPTION_NOTE = (
    "依据 WCAG 2.1 SC 1.4.11（非文本对比度）纯装饰性视觉分隔豁免条款，"
    "grid_color 仅作信息级参考提示，不参与 passed_aa / passed_aaa 合规聚合判定。"
)


class AccessibilityService:
    """无障碍设计应用服务（实现 R2 ``AccessibilityServicePort``）。"""

    def __init__(
        self,
        preference_repository: AccessibilityPreferenceRepositoryPort,
        html_auditor: HtmlAccessibilityAuditorPort,
        wcag_service: WcagComplianceService | None = None,
    ) -> None:
        """初始化应用服务并组合注入两个 R1 基础端口与领域 WCAG 服务。

        Args:
            preference_repository: R1 用户偏好仓储端口实现。
            html_auditor: R1 HTML 静态无障碍审计端口实现。
            wcag_service: 领域 WCAG 对比度与色板服务，缺省自动实例化。
        """
        self._preference_repository = preference_repository
        self._html_auditor = html_auditor
        self._wcag_service = wcag_service or WcagComplianceService()

    @staticmethod
    def _ensure_user_uuid(user_id: Any) -> None:
        """前置校验 user_id 必须为有效 UUID，防非 UUID 直击底层仓储抛出 500 StorageError。"""
        if not isinstance(user_id, UUID):
            raise EntityValidationError(
                message="user_id 必须为有效 UUID",
                context={
                    "entity": "AccessibilityPreference",
                    "field": "user_id",
                    "value": repr(user_id),
                },
            )

    async def get_preferences(self, user_id: UUID) -> PreferenceView:
        """读取用户无障碍偏好；首次未配置返回当次 UTC 默认配置且零写库。

        Args:
            user_id: 用户唯一标识。

        Returns:
            包含偏好实体及 ``is_default`` 标记的 ``PreferenceView``。

        Raises:
            EntityValidationError: ``user_id`` 非有效 UUID 时抛出（``EXCEPTION_242``）。
            StorageError: 底层存储故障时抛出（``EXCEPTION_103``）。
        """
        self._ensure_user_uuid(user_id)
        existing = await self._preference_repository.get_by_user_id(user_id)
        if existing is None:
            return PreferenceView(
                preference=AccessibilityPreference.create_default(user_id),
                is_default=True,
            )
        return PreferenceView(preference=existing, is_default=False)

    async def update_preferences(self, user_id: UUID, updates: Mapping[str, Any]) -> PreferenceView:
        """局部字段校验并原子持久化用户无障碍偏好。

        服务层独立校验非空、字段白名单与禁显式 ``None``（违约抛 ``ValidationError(201)``）；
        字段类型与值域不变量（含裸 ``str`` 色觉模式、缩放/焦点环越界）由实体 ``with_updates``
        守卫抛出 ``EntityValidationError(242)``。每次调用均视为显式保存意图，恒落库置 ``is_default=False``。

        Args:
            user_id: 用户唯一标识。
            updates: 待更新的可变字段映射。

        Returns:
            持久化后的 ``PreferenceView(is_default=False)``。

        Raises:
            ValidationError: 更新映射为空、含未知键或含显式 ``None`` 时抛出（``EXCEPTION_201``）。
            EntityValidationError: 字段类型或取值违背领域不变量时抛出（``EXCEPTION_242``）。
            StorageError: 底层持久化失败时抛出（``EXCEPTION_103``）。
        """
        self._ensure_user_uuid(user_id)
        if not isinstance(updates, Mapping):
            raise ValidationError(
                message="更新偏好参数 updates 必须为字段映射",
                context={"field": "updates", "reason": "invalid_type"},
            )
        if not updates:
            raise ValidationError(
                message="更新偏好请求至少需要包含一个有效字段",
                context={"field": "updates", "reason": "empty_updates"},
            )
        if not all(isinstance(k, str) for k in updates.keys()):
            raise ValidationError(
                message="更新偏好字段键名必须为字符串",
                context={"field": "updates", "reason": "invalid_key_type"},
            )
        unknown_fields = sorted(set(updates.keys()) - UPDATABLE_PREFERENCE_FIELDS)
        if unknown_fields:
            raise ValidationError(
                message=f"包含不支持的偏好字段: {', '.join(unknown_fields)}",
                context={"field": unknown_fields[0], "reason": "unknown_field"},
            )
        for key, val in updates.items():
            if val is None:
                raise ValidationError(
                    message=f"偏好字段 {key} 不允许显式传入 null，省略该字段表示不修改",
                    context={"field": key, "reason": "null_not_allowed"},
                )

        existing = await self._preference_repository.get_by_user_id(user_id)
        base = existing if existing is not None else AccessibilityPreference.create_default(user_id)
        updated = base.with_updates(**dict(updates))
        saved = await self._preference_repository.upsert(updated)
        return PreferenceView(preference=saved, is_default=False)

    async def reset_preferences(self, user_id: UUID) -> PreferenceView:
        """幂等删除用户自定义偏好并返回系统权威默认态。

        Args:
            user_id: 用户唯一标识。

        Returns:
            默认态 ``PreferenceView(is_default=True)``。

        Raises:
            EntityValidationError: ``user_id`` 非有效 UUID 时抛出（``EXCEPTION_242``）。
            StorageError: 底层存储故障时抛出（``EXCEPTION_103``）。
        """
        self._ensure_user_uuid(user_id)
        await self._preference_repository.delete_by_user_id(user_id)
        return PreferenceView(
            preference=AccessibilityPreference.create_default(user_id),
            is_default=True,
        )

    def get_tokens(self, theme: str = "light") -> AccessibilityTokensSnapshot:
        """返回指定主题的权威设计令牌与同主题 9 态双重编码目录。

        Args:
            theme: 严格小写主题名（``light`` / ``dark`` / ``high-contrast``）。

        Returns:
            ``AccessibilityTokensSnapshot`` 快照对象。

        Raises:
            ValidationError: 非法或大写主题名时抛出（``EXCEPTION_201``）。
        """
        palette = self._wcag_service.get_token_palette(theme)
        statuses = self._wcag_service.list_status_catalog(theme=theme)
        return AccessibilityTokensSnapshot(palette=palette, statuses=statuses)

    def validate_contrast_batch(self, pairs: Sequence[ContrastPairInput]) -> ContrastBatchResult:
        """批量校验 1–100 组色值对的 WCAG 2.1 对比度。

        Args:
            pairs: 色值对输入序列。

        Returns:
            汇总 AA/AAA 结论与逐项明细的 ``ContrastBatchResult``。

        Raises:
            ValidationError: 序列为空或超过 ``MAX_CONTRAST_BATCH_PAIRS`` 时抛出（``EXCEPTION_201``）。
            EntityValidationError: 色值或目标枚举非法时抛出（``EXCEPTION_242``）。
        """
        if not isinstance(pairs, Sequence) or isinstance(pairs, (str, bytes, bytearray, memoryview)):
            raise ValidationError(
                message="对比度校验列表 pairs 必须为 ContrastPairInput 序列",
                context={"field": "pairs", "reason": "invalid_type"},
            )
        if len(pairs) == 0:
            raise ValidationError(
                message="对比度校验列表 pairs 不能为空",
                context={"field": "pairs", "reason": "empty_pairs"},
            )
        if len(pairs) > MAX_CONTRAST_BATCH_PAIRS:
            raise ValidationError(
                message=f"单次最多校验 {MAX_CONTRAST_BATCH_PAIRS} 组色值对，当前收到 {len(pairs)} 组",
                context={"field": "pairs", "reason": "batch_limit_exceeded"},
            )
        if not all(isinstance(pair, ContrastPairInput) for pair in pairs):
            raise ValidationError(
                message="pairs 列表中每一项必须为 ContrastPairInput 实例",
                context={"field": "pairs", "reason": "invalid_item_type"},
            )
        items = tuple(
            ContrastBatchItem(
                label=pair.label,
                evaluation=self._wcag_service.evaluate_contrast(
                    pair.foreground,
                    pair.background,
                    pair.target,
                ),
            )
            for pair in pairs
        )
        return ContrastBatchResult(
            all_passed_aa=all(item.evaluation.passes_aa for item in items),
            all_passed_aaa=all(item.evaluation.passes_aaa for item in items),
            results=items,
        )

    def audit_brand_colors(self, colors: Mapping[str, str]) -> BrandColorAuditResult:
        """校验白标五色方案的 WCAG 2.1 合规性，并附装饰网格线非文本提示。

        Args:
            colors: 必须精确包含 ``BRAND_COLOR_REQUIRED_KEYS`` 全部 5 键的颜色映射。

        Returns:
            ``BrandColorAuditResult`` 审计结果（布尔聚合仅涵盖 3 组文本色对，不含装饰网格线）。

        Raises:
            ValidationError: 缺键或含多余未知键时抛出（``EXCEPTION_201``）。
            EntityValidationError: 任一色值非法时抛出（``EXCEPTION_242``）。
        """
        if not isinstance(colors, Mapping):
            raise ValidationError(
                message="白标配色方案 brand_colors 必须为颜色映射",
                context={"field": "brand_colors", "reason": "invalid_type"},
            )
        if not all(isinstance(k, str) for k in colors.keys()):
            raise ValidationError(
                message="白标配色方案键名必须为字符串",
                context={"field": "brand_colors", "reason": "invalid_key_type"},
            )
        expected_keys = set(BRAND_COLOR_REQUIRED_KEYS)
        actual_keys = set(colors.keys())
        missing = sorted(expected_keys - actual_keys)
        if missing:
            raise ValidationError(
                message=f"白标配色方案缺少必填色键: {', '.join(missing)}",
                context={"field": "brand_colors", "reason": "missing_keys"},
            )
        extra = sorted(actual_keys - expected_keys)
        if extra:
            raise ValidationError(
                message=f"白标配色方案包含不支持的未知色键: {', '.join(extra)}",
                context={"field": "brand_colors", "reason": "unknown_keys"},
            )

        title_ev = self._wcag_service.evaluate_contrast(colors["title_color"], "#FFFFFF", ContrastTarget.NORMAL_TEXT)
        header_ev = self._wcag_service.evaluate_contrast("#000000", colors["header_bg_color"], ContrastTarget.NORMAL_TEXT)
        callout_ev = self._wcag_service.evaluate_contrast(
            colors["callout_text_color"], colors["callout_bg_color"], ContrastTarget.NORMAL_TEXT
        )
        checks = (
            BrandColorCheckItem(
                role="title_color",
                foreground=title_ev.foreground,
                background=title_ev.background,
                evaluation=title_ev,
            ),
            BrandColorCheckItem(
                role="header_bg_color",
                foreground=header_ev.foreground,
                background=header_ev.background,
                evaluation=header_ev,
            ),
            BrandColorCheckItem(
                role="callout_text_color",
                foreground=callout_ev.foreground,
                background=callout_ev.background,
                evaluation=callout_ev,
            ),
        )
        grid_advisory = self._wcag_service.evaluate_contrast(colors["grid_color"], "#FFFFFF", ContrastTarget.UI_COMPONENT)
        return BrandColorAuditResult(
            passed_aa=all(item.evaluation.passes_aa for item in checks),
            passed_aaa=all(item.evaluation.passes_aaa for item in checks),
            checks=checks,
            grid_advisory=grid_advisory,
            grid_exemption_note=_GRID_EXEMPTION_NOTE,
        )

    async def audit_html(self, html: str, *, level: WcagLevel = WcagLevel.AA) -> HtmlAuditReport:
        """执行入参守卫并委托 R1 审计端口完成 HTML WCAG 2.1 静态无障碍审计。

        Args:
            html: 非空且不超过 ``MAX_HTML_AUDIT_CHARS`` 字符的 HTML 文本。
            level: WCAG 审计目标等级，默认 ``WcagLevel.AA``。

        Returns:
            ``HtmlAuditReport`` 审计报告。

        Raises:
            ValidationError: 内容为空/全空白/仅不可见格式符、超字符上限或等级非法时抛出（``EXCEPTION_201``）。
        """
        if not isinstance(html, str):
            raise ValidationError(
                message="待审计 HTML 内容必须为字符串",
                context={"field": "html", "reason": "invalid_type"},
            )
        if len(html) > MAX_HTML_AUDIT_CHARS:
            raise ValidationError(
                message=f"HTML 内容长度 {len(html)} 超过上限 {MAX_HTML_AUDIT_CHARS} 字符",
                context={"field": "html", "reason": "html_too_large"},
            )
        if not html or all(ch.isspace() or unicodedata.category(ch) == "Cf" for ch in html):
            raise ValidationError(
                message="待审计 HTML 内容不能为空或仅包含空白字符",
                context={"field": "html", "reason": "empty_html"},
            )
        if not isinstance(level, WcagLevel):
            raise ValidationError(
                message=f"不支持的 WCAG 审计等级: {level!r}",
                context={"field": "level", "reason": "invalid_level"},
            )
        return await self._html_auditor.audit(html, level=level)


__all__ = ["AccessibilityService"]
