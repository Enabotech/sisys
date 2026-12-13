"""接口层无障碍设计（WCAG 2.1 AA）REST API 路由与 Pydantic 2 契约模型（R4）。

提供 6 个受 Bearer 认证保护的端点：
- ``GET /api/v1/accessibility/preferences``：读取本人无障碍偏好（首次返回权威默认态，零写库）
- ``PUT /api/v1/accessibility/preferences``：局部字段原子更新本人无障碍偏好
- ``DELETE /api/v1/accessibility/preferences``：幂等重置本人无障碍偏好为默认态
- ``GET /api/v1/accessibility/tokens``：获取合规设计令牌、8 项快捷键与 9 态双重编码目录
- ``POST /api/v1/accessibility/validate/contrast``：批量校验对比度或白标五色方案
- ``POST /api/v1/accessibility/validate/html``：执行 HTML 片段或文档 10 规则静态无障碍审计

Author: SISYS Team
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from src.application.ports.accessibility import (
    AccessibilityServicePort,
    AccessibilityTokensSnapshot,
    ContrastPairInput,
    PreferenceView,
)
from src.domain.exceptions import ValidationError
from src.domain.value_objects.accessibility import (
    AuditSeverity,
    ColorVisionMode,
    ContrastEvaluation,
    ContrastTarget,
    HtmlAuditReport,
    StatusTone,
    WcagLevel,
)
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth import get_current_user_dependency, oauth2_scheme

# =====================================================================
# 请求与响应模型（字段 description 与 docs/api/openapi.yaml 逐字对齐）
# =====================================================================


class AccessibilityPreferenceResponse(BaseModel):
    """用户无障碍偏好配置响应。"""

    user_id: UUID = Field(description="用户唯一标识")
    color_vision_mode: ColorVisionMode = Field(description="色觉辅助模式")
    high_contrast: bool = Field(description="是否启用高对比度 AAA 模式")
    reduced_motion: bool = Field(description="是否启用减少动效模式")
    font_scale_percent: int = Field(description="字体缩放百分比（100-200）")
    screen_reader_optimized: bool = Field(description="是否启用屏幕阅读器优化")
    keyboard_shortcuts_enabled: bool = Field(description="是否启用键盘快捷键")
    focus_ring_width_px: int = Field(description="焦点环宽度像素值（2-6）")
    cli_no_color: bool = Field(description="CLI 是否禁用 ANSI 颜色输出")
    is_default: bool = Field(description="是否为系统默认配置（未显式保存持久化记录时为 true）")
    created_at: datetime = Field(description="创建时间（UTC ISO 8601）")
    updated_at: datetime = Field(description="最后更新时间（UTC ISO 8601）")


class UpdateAccessibilityPreferenceRequest(BaseModel):
    """局部更新用户无障碍偏好请求（extra='forbid' + 字段级严格类型，数值越界交领域实体抛 242）。"""

    model_config = ConfigDict(extra="forbid")

    color_vision_mode: ColorVisionMode | None = Field(
        default=None,
        description="色觉模式（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )
    high_contrast: StrictBool | None = Field(
        default=None,
        description="是否启用高对比度 AAA 模式（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )
    reduced_motion: StrictBool | None = Field(
        default=None,
        description="是否启用减少动效模式（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )
    font_scale_percent: StrictInt | None = Field(
        default=None,
        description="字体缩放百分比，范围 100-200（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )
    screen_reader_optimized: StrictBool | None = Field(
        default=None,
        description="是否启用屏幕阅读器优化（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )
    keyboard_shortcuts_enabled: StrictBool | None = Field(
        default=None,
        description="是否启用键盘快捷键（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )
    focus_ring_width_px: StrictInt | None = Field(
        default=None,
        description="焦点环宽度像素值，范围 2-6（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )
    cli_no_color: StrictBool | None = Field(
        default=None,
        description="CLI 是否禁用 ANSI 颜色输出（省略表示不修改，显式传 null 返回 400 EXCEPTION_201）",
    )


class FocusRingSchema(BaseModel):
    """键盘焦点环样式规范。"""

    color: str = Field(description="焦点环十六进制色值")
    width_px: int = Field(description="焦点环宽度像素值")
    style: str = Field(description="焦点环边框样式")


class FontScaleSchema(BaseModel):
    """字体缩放区间规范。"""

    min_percent: int = Field(description="最小字体缩放百分比")
    max_percent: int = Field(description="最大字体缩放百分比")
    step_percent: int = Field(description="前端字体缩放建议步进百分比")


class KeyboardShortcutSchema(BaseModel):
    """键盘快捷键规范项。"""

    keys: str = Field(description="快捷键组合键位")
    action_id: str = Field(description="快捷键绑定动作标识")
    description_zh: str = Field(description="中文快捷键说明")
    description_en: str = Field(description="英文快捷键说明")
    scope: str = Field(description="快捷键作用域（global 或 slider）")


class DualEncodedStatusSchema(BaseModel):
    """色盲友好双重编码状态项。"""

    status_code: str = Field(description="标准状态码")
    tone: StatusTone = Field(description="状态语义色调")
    label_zh: str = Field(description="中文可读状态标签")
    label_en: str = Field(description="英文可读状态标签")
    symbol: str = Field(description="非颜色语义符号")
    aria_role: str = Field(description="ARIA 语义角色（status 或 alert）")
    aria_live: str = Field(description="ARIA 实时区域优先级（polite 或 assertive）")
    foreground: str = Field(description="状态前景色十六进制值")
    background: str = Field(description="状态背景色十六进制值")
    contrast_ratio: float = Field(description="前景与背景实测 WCAG 对比度（保留 2 位小数）")


class AccessibilityTokensResponse(BaseModel):
    """WCAG 2.1 AA 合规设计令牌目录响应。"""

    wcag_standard: str = Field(description="遵循的无障碍合规标准名称")
    theme: str = Field(description="设计令牌主题名称（light/dark/high-contrast）")
    wcag_level: WcagLevel = Field(description="令牌色板达到的 WCAG 最低合规等级")
    colors: dict[str, str] = Field(description="17 项标准英文颜色令牌映射")
    focus_ring: FocusRingSchema = Field(description="键盘焦点环样式规范")
    font_scale: FontScaleSchema = Field(description="字体缩放区间与步进建议规范")
    reduced_motion_supported: bool = Field(description="是否支持减少动效偏好")
    reduced_motion_policy: str = Field(description="减少动效媒体查询策略标识")
    max_flash_frequency_hz: int = Field(description="允许的最大闪烁频率上限（Hz，WCAG 2.3.1）")
    shortcuts: list[KeyboardShortcutSchema] = Field(description="标准 8 项键盘快捷键目录")
    statuses: list[DualEncodedStatusSchema] = Field(description="标准 9 态色盲友好双重编码目录")


class ContrastPairSchema(BaseModel):
    """单组色彩对比度校验输入。"""

    model_config = ConfigDict(extra="forbid")

    label: StrictStr = Field(default="", description="色值对语义标签")
    foreground: StrictStr = Field(description="前景色十六进制值（#RRGGBB）")
    background: StrictStr = Field(description="背景色十六进制值（#RRGGBB）")
    target: ContrastTarget = Field(default=ContrastTarget.NORMAL_TEXT, description="对比度评估目标类别")


class ContrastValidationRequest(BaseModel):
    """色彩对比度批量校验或白标五色方案审计请求。"""

    model_config = ConfigDict(extra="forbid")

    pairs: list[ContrastPairSchema] | None = Field(
        default=None,
        description="待校验色值对列表（1-100 组，与 brand_colors 二选一互斥）",
    )
    brand_colors: dict[StrictStr, StrictStr] | None = Field(
        default=None,
        description="白标五色方案映射（与 pairs 二选一互斥，必须精确包含 5 个标准键）",
    )


class ContrastEvaluationSchema(BaseModel):
    """WCAG 2.1 单组色彩对比度评估结果。"""

    foreground: str = Field(description="归一化大写前景色十六进制值")
    background: str = Field(description="归一化大写背景色十六进制值")
    ratio: float = Field(description="WCAG 2.1 对比度展示值（保留 2 位小数）")
    exact_ratio: float = Field(description="未舍入精确对比度数值（用于严格合规判别）")
    target: ContrastTarget = Field(description="对比度评估目标类别")
    passes_aa: bool = Field(description="是否满足 WCAG 2.1 AA 对比度阈值")
    passes_aaa: bool = Field(description="是否满足 WCAG 2.1 AAA 对比度阈值")
    required_aa_ratio: float = Field(description="目标类别对应的 AA 最低对比度阈值")
    required_aaa_ratio: float = Field(description="目标类别对应的 AAA 最低对比度阈值")


class ContrastEvaluationItemSchema(BaseModel):
    """带语义标签的对比度评估结果条目。"""

    label: str = Field(description="色值对语义标签或白标角色键")
    evaluation: ContrastEvaluationSchema = Field(description="WCAG 2.1 对比度评估明细")


class ContrastValidationResponse(BaseModel):
    """色彩对比度校验与白标配色合规响应。"""

    all_passed_aa: bool = Field(description="全部受检色值对是否均满足 WCAG 2.1 AA（白标模式不含装饰网格线）")
    all_passed_aaa: bool = Field(description="全部受检色值对是否均满足 WCAG 2.1 AAA（白标模式不含装饰网格线）")
    results: list[ContrastEvaluationItemSchema] = Field(description="逐项对比度评估结果列表")
    grid_advisory: ContrastEvaluationSchema | None = Field(
        default=None,
        description="白标表格装饰网格线非文本对比度信息提示（不参与布尔聚合）",
    )
    grid_exemption_note: str | None = Field(
        default=None,
        description="白标表格装饰网格线 WCAG 2.1 SC 1.4.11 豁免说明",
    )


class HtmlAccessibilityAuditRequest(BaseModel):
    """HTML 静态无障碍合规审计请求。"""

    model_config = ConfigDict(extra="forbid")

    html: StrictStr = Field(description="待审计 HTML 片段或完整文档（非空且不超过 512000 字符）")
    level: WcagLevel = Field(default=WcagLevel.AA, description="WCAG 合规审计等级（AA 或 AAA）")


class HtmlAuditIssueSchema(BaseModel):
    """HTML 无障碍审计单条违规明细。"""

    rule_id: str = Field(description="触发的 WCAG 静态审计规则编号")
    wcag_criterion: str = Field(description="对应的 WCAG 2.1 成功标准编号")
    severity: AuditSeverity = Field(description="违规严重程度（error 阻断通过，warning 不阻断）")
    element: str = Field(description="违规元素开标签摘要（最多 120 字符）")
    message: str = Field(description="中文无障碍问题描述")
    remediation: str = Field(description="中文修复建议")


class HtmlAccessibilityAuditResponse(BaseModel):
    """HTML WCAG 2.1 静态无障碍审计报告响应。"""

    level: WcagLevel = Field(description="本次审计使用的 WCAG 目标等级")
    passed: bool = Field(description="审计是否通过（无 error 级违规时为 true）")
    total_checks: int = Field(description="本次触发适用的规则总数")
    passed_checks: int = Field(description="适用规则中未触发 error 级违规的规则数")
    pass_rate: float = Field(description="适用规则通过率百分比（0-100，无适用规则时为 100.0）")
    checked_rules: list[str] = Field(description="本次触发适用的规则编号列表")
    inapplicable_rules: list[str] = Field(description="本次不适用的规则编号列表")
    issues: list[HtmlAuditIssueSchema] = Field(description="检出的全部无障碍问题明细列表")


# =====================================================================
# DTO → Response 显式映射辅助
# =====================================================================


def _to_preference_response(view: PreferenceView) -> AccessibilityPreferenceResponse:
    """将应用层 PreferenceView 显式映射为 API 响应模型。"""
    p = view.preference
    return AccessibilityPreferenceResponse(
        user_id=p.user_id,
        color_vision_mode=p.color_vision_mode,
        high_contrast=p.high_contrast,
        reduced_motion=p.reduced_motion,
        font_scale_percent=p.font_scale_percent,
        screen_reader_optimized=p.screen_reader_optimized,
        keyboard_shortcuts_enabled=p.keyboard_shortcuts_enabled,
        focus_ring_width_px=p.focus_ring_width_px,
        cli_no_color=p.cli_no_color,
        is_default=view.is_default,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


def _to_tokens_response(snapshot: AccessibilityTokensSnapshot) -> AccessibilityTokensResponse:
    """将应用层 AccessibilityTokensSnapshot 显式组装为嵌套 API 响应。"""
    pal = snapshot.palette
    return AccessibilityTokensResponse(
        wcag_standard=snapshot.wcag_standard,
        theme=pal.theme,
        wcag_level=pal.wcag_level,
        colors=dict(pal.colors),
        focus_ring=FocusRingSchema(
            color=pal.focus_ring_color,
            width_px=pal.focus_ring_width_px,
            style=pal.focus_ring_style,
        ),
        font_scale=FontScaleSchema(
            min_percent=pal.font_scale_min_percent,
            max_percent=pal.font_scale_max_percent,
            step_percent=pal.font_scale_step_percent,
        ),
        reduced_motion_supported=pal.reduced_motion_supported,
        reduced_motion_policy=pal.reduced_motion_policy,
        max_flash_frequency_hz=pal.max_flash_frequency_hz,
        shortcuts=[
            KeyboardShortcutSchema(
                keys=s.keys,
                action_id=s.action_id,
                description_zh=s.description_zh,
                description_en=s.description_en,
                scope=s.scope,
            )
            for s in pal.shortcuts
        ],
        statuses=[
            DualEncodedStatusSchema(
                status_code=st.status_code,
                tone=st.tone,
                label_zh=st.label_zh,
                label_en=st.label_en,
                symbol=st.symbol,
                aria_role=st.aria_role,
                aria_live=st.aria_live,
                foreground=st.foreground,
                background=st.background,
                contrast_ratio=st.contrast_ratio,
            )
            for st in snapshot.statuses
        ],
    )


def _to_contrast_eval_schema(ev: ContrastEvaluation) -> ContrastEvaluationSchema:
    """将领域 ContrastEvaluation 映射为响应子模型。"""
    return ContrastEvaluationSchema(
        foreground=ev.foreground,
        background=ev.background,
        ratio=ev.ratio,
        exact_ratio=ev.exact_ratio,
        target=ev.target,
        passes_aa=ev.passes_aa,
        passes_aaa=ev.passes_aaa,
        required_aa_ratio=ev.required_aa_ratio,
        required_aaa_ratio=ev.required_aaa_ratio,
    )


def _to_html_audit_response(report: HtmlAuditReport) -> HtmlAccessibilityAuditResponse:
    """将领域 HtmlAuditReport 映射为 API 响应模型。"""
    return HtmlAccessibilityAuditResponse(
        level=report.level,
        passed=report.passed,
        total_checks=report.total_checks,
        passed_checks=report.passed_checks,
        pass_rate=report.pass_rate,
        checked_rules=list(report.checked_rules),
        inapplicable_rules=list(report.inapplicable_rules),
        issues=[
            HtmlAuditIssueSchema(
                rule_id=item.rule_id,
                wcag_criterion=item.wcag_criterion,
                severity=item.severity,
                element=item.element,
                message=item.message,
                remediation=item.remediation,
            )
            for item in report.issues
        ],
    )


# =====================================================================
# 路由工厂（命名约束：router + Depends(get_current_user)）
# =====================================================================


def create_accessibility_router(
    accessibility_service: AccessibilityServicePort | None = None,
    auth_service: Any | None = None,
    get_current_user_override: Any | None = None,
) -> APIRouter:
    """创建无障碍设计（WCAG 2.1 AA）REST API 路由。

    Args:
        accessibility_service: 可选注入的应用层无障碍服务，缺省按需解析 ``accessibility_service`` 端口。
        auth_service: 可选认证服务实例（三级 fallback 中间级）。
        get_current_user_override: 可选认证依赖替身（单测注入）。

    Returns:
        配置完成的 FastAPI ``APIRouter`` 实例。
    """
    from src.domain.ports.resolver import get_resolver

    if get_current_user_override is not None:
        get_current_user = get_current_user_override
    elif auth_service is not None:
        get_current_user = get_current_user_dependency(auth_service)
    else:

        async def get_current_user(token: str | None = Depends(oauth2_scheme)) -> TokenPayload:
            """三级 fallback 认证依赖（延迟解析 auth_service）。"""
            from src.domain.ports.auth_service import AuthServicePort

            svc: AuthServicePort = get_resolver().resolve("auth_service")
            result: TokenPayload = await get_current_user_dependency(svc)(token)
            return result

    def _service() -> AccessibilityServicePort:
        """获取无障碍应用服务端口实现（注入优先，其次延迟解析）。"""
        if accessibility_service is not None:
            return accessibility_service
        resolved: AccessibilityServicePort = get_resolver().resolve("accessibility_service")
        return resolved

    router = APIRouter(prefix="/api/v1/accessibility", tags=["accessibility"])

    @router.get(
        "/preferences",
        response_model=AccessibilityPreferenceResponse,
        operation_id="getAccessibilityPreferences",
        summary="获取当前用户无障碍偏好",
        description=(
            "按当前认证用户隔离读取无障碍偏好；首次未配置用户返回 WCAG 2.1 AA 权威默认配置（is_default=true）且不触发写库。"
        ),
    )
    async def get_accessibility_preferences(
        current_user: TokenPayload = Depends(get_current_user),
    ) -> AccessibilityPreferenceResponse:
        """获取当前用户的无障碍偏好配置。"""
        view = await _service().get_preferences(current_user.user_id)
        return _to_preference_response(view)

    @router.put(
        "/preferences",
        response_model=AccessibilityPreferenceResponse,
        operation_id="updateAccessibilityPreferences",
        summary="更新当前用户无障碍偏好",
        description=(
            "支持局部字段原子 upsert 更新本人无障碍偏好；省略字段表示不修改，"
            "空对象 {} 或显式传 null 返回 400 EXCEPTION_201，数值越界返回 400 EXCEPTION_242。"
        ),
    )
    async def update_accessibility_preferences(
        body: UpdateAccessibilityPreferenceRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> AccessibilityPreferenceResponse:
        """局部字段原子更新当前用户的无障碍偏好。"""
        provided_fields = body.model_fields_set
        if not provided_fields:
            raise ValidationError(
                message="更新偏好请求体不能为空对象，至少需要提供一个有效字段",
                context={"field": "body", "reason": "empty_updates"},
            )
        # 严禁 model_dump(mode="json")，逐字段 getattr 保持 ColorVisionMode 枚举实例
        updates: dict[str, Any] = {}
        for field_name in sorted(provided_fields):
            val = getattr(body, field_name)
            if val is None:
                raise ValidationError(
                    message=f"字段 {field_name} 不允许显式传入 null，省略表示不修改",
                    context={"field": field_name, "reason": "null_not_allowed"},
                )
            updates[field_name] = val
        view = await _service().update_preferences(current_user.user_id, updates)
        return _to_preference_response(view)

    @router.delete(
        "/preferences",
        response_model=AccessibilityPreferenceResponse,
        operation_id="resetAccessibilityPreferences",
        summary="重置当前用户无障碍偏好",
        description="幂等删除本人已持久化的无障碍偏好记录并返回 WCAG 2.1 AA 权威默认配置（is_default=true）。",
    )
    async def reset_accessibility_preferences(
        current_user: TokenPayload = Depends(get_current_user),
    ) -> AccessibilityPreferenceResponse:
        """幂等重置当前用户的无障碍偏好为系统默认态。"""
        view = await _service().reset_preferences(current_user.user_id)
        return _to_preference_response(view)

    @router.get(
        "/tokens",
        response_model=AccessibilityTokensResponse,
        operation_id="getAccessibilityTokens",
        summary="获取 WCAG 2.1 AA 合规设计令牌目录",
        description=(
            "返回指定主题的 17 项实测达标颜色令牌、焦点环、字体缩放、减少动效策略、闪烁频率上限、"
            "8 项快捷键目录及 9 态色盲友好双重编码目录。"
        ),
    )
    async def get_accessibility_tokens(
        theme: Literal["light", "dark", "high-contrast"] = Query(
            default="light",
            description="设计令牌主题（严格小写：light / dark / high-contrast）",
        ),
        current_user: TokenPayload = Depends(get_current_user),
    ) -> AccessibilityTokensResponse:
        """获取 WCAG 2.1 AA 合规设计令牌与双重编码目录。"""
        _ = current_user
        snapshot = _service().get_tokens(theme)
        return _to_tokens_response(snapshot)

    @router.post(
        "/validate/contrast",
        response_model=ContrastValidationResponse,
        operation_id="validateAccessibilityContrast",
        summary="批量校验色彩对比度或白标配色方案",
        description=(
            "按 W3C WCAG 2.1 精确对比度公式校验 1-100 组色值对（pairs）或白标五色方案（brand_colors），两字段二选一互斥必填。"
        ),
    )
    async def validate_accessibility_contrast(
        body: ContrastValidationRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> ContrastValidationResponse:
        """批量校验色值对对比度或审计白标五色配色方案。"""
        _ = current_user
        if body.pairs is not None and body.brand_colors is None:
            pair_inputs = [
                ContrastPairInput(
                    foreground=item.foreground,
                    background=item.background,
                    target=item.target,
                    label=item.label,
                )
                for item in body.pairs
            ]
            batch = _service().validate_contrast_batch(pair_inputs)
            return ContrastValidationResponse(
                all_passed_aa=batch.all_passed_aa,
                all_passed_aaa=batch.all_passed_aaa,
                results=[
                    ContrastEvaluationItemSchema(
                        label=item.label,
                        evaluation=_to_contrast_eval_schema(item.evaluation),
                    )
                    for item in batch.results
                ],
                grid_advisory=None,
                grid_exemption_note=None,
            )

        if body.brand_colors is not None and body.pairs is None:
            audit = _service().audit_brand_colors(body.brand_colors)
            return ContrastValidationResponse(
                all_passed_aa=audit.passed_aa,
                all_passed_aaa=audit.passed_aaa,
                results=[
                    ContrastEvaluationItemSchema(
                        label=check.role,
                        evaluation=_to_contrast_eval_schema(check.evaluation),
                    )
                    for check in audit.checks
                ],
                grid_advisory=_to_contrast_eval_schema(audit.grid_advisory),
                grid_exemption_note=audit.grid_exemption_note,
            )

        raise ValidationError(
            message="pairs 与 brand_colors 必须且只能二选一提供",
            context={"field": "pairs", "reason": "mutually_exclusive_required"},
        )

    @router.post(
        "/validate/html",
        response_model=HtmlAccessibilityAuditResponse,
        operation_id="validateAccessibilityHtml",
        summary="执行 HTML 片段或文档 WCAG 2.1 静态无障碍审计",
        description=(
            "基于 10 条 W3C ACT/EARL 三态静态规则审计 HTML 片段或完整文档，返回适用/不适用规则清单、通过率与逐项修复建议。"
        ),
    )
    async def validate_accessibility_html(
        body: HtmlAccessibilityAuditRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> HtmlAccessibilityAuditResponse:
        """执行 HTML 片段或完整文档的 WCAG 2.1 静态无障碍审计。"""
        _ = current_user
        report = await _service().audit_html(body.html, level=body.level)
        return _to_html_audit_response(report)

    return router


__all__ = [
    "AccessibilityPreferenceResponse",
    "AccessibilityTokensResponse",
    "ContrastEvaluationItemSchema",
    "ContrastEvaluationSchema",
    "ContrastPairSchema",
    "ContrastValidationRequest",
    "ContrastValidationResponse",
    "DualEncodedStatusSchema",
    "FocusRingSchema",
    "FontScaleSchema",
    "HtmlAccessibilityAuditRequest",
    "HtmlAccessibilityAuditResponse",
    "HtmlAuditIssueSchema",
    "KeyboardShortcutSchema",
    "UpdateAccessibilityPreferenceRequest",
    "create_accessibility_router",
]
