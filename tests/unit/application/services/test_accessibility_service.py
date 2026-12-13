"""Story 7-5 — 应用层无障碍服务（R2 编排）单元测试。

覆盖：
- 未落库用户 ``get_preferences`` 返回 ``is_default=True`` 且 ``created_at == updated_at``、仓储零写入
- ``update_preferences`` 201 守卫（空映射/未知键/显式 ``None``）、等值保存亦落库置 ``is_default=False``、
  裸 ``str`` ``color_vision_mode`` 交实体抛 ``EntityValidationError(242)``
- ``reset_preferences`` 幂等删除并返回默认态
- ``get_tokens`` 三套主题与严格小写守卫（``"LIGHT"`` 抛 201）
- ``validate_contrast_batch`` 空列表与超 ``MAX_CONTRAST_BATCH_PAIRS=100`` 抛 201
- ``audit_brand_colors`` 三套内置预设真值矩阵（corporate-blue/burgundy AA/AAA 全 True，graphite AA=True/AAA=False，
  grid_advisory 按 UI_COMPONENT 评估不拖累布尔聚合）及缺键/多余未知键抛 201
- ``audit_html`` 空串/空白/超 ``MAX_HTML_AUDIT_CHARS=512_000`` 抛 201
"""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.ports.accessibility import (
    MAX_CONTRAST_BATCH_PAIRS,
    MAX_HTML_AUDIT_CHARS,
    AccessibilityServicePort,
    ContrastPairInput,
)
from src.application.ports.brand_template import COLOR_SCHEME_PRESETS
from src.application.services.accessibility_service import AccessibilityService
from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.exceptions import EntityValidationError, ValidationError
from src.domain.ports.accessibility_preference_repository import AccessibilityPreferenceRepositoryPort
from src.domain.ports.html_accessibility_auditor import HtmlAccessibilityAuditorPort
from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import (
    ColorVisionMode,
    ContrastTarget,
    HtmlAuditReport,
    WcagLevel,
)


def _make_service() -> tuple[AccessibilityService, AsyncMock, AsyncMock]:
    """构造注入 mock R1 端口与真实领域 WCAG 服务的应用服务实例。"""
    repo = AsyncMock(spec=AccessibilityPreferenceRepositoryPort)
    auditor = AsyncMock(spec=HtmlAccessibilityAuditorPort)
    service = AccessibilityService(
        preference_repository=repo,
        html_auditor=auditor,
        wcag_service=WcagComplianceService(),
    )
    return service, repo, auditor


class TestAccessibilityServicePreferences:
    """偏好默认读取、更新守卫与重置测试。"""

    async def test_implements_r2_port_and_default_read_does_not_write(self) -> None:
        """未配置用户返回默认态且仓储零写入。"""
        service, repo, _ = _make_service()
        assert isinstance(service, AccessibilityServicePort)
        uid = uuid4()
        repo.get_by_user_id.return_value = None

        view = await service.get_preferences(uid)
        assert view.is_default is True
        assert view.preference.user_id == uid
        assert view.preference.created_at == view.preference.updated_at
        repo.upsert.assert_not_awaited()

    async def test_update_preferences_equal_value_persists_and_validation_guards(self) -> None:
        """等值更新亦显式落库置 is_default=False；空/未知键/None 抛 201，裸 str 枚举交实体抛 242。"""
        service, repo, _ = _make_service()
        uid = uuid4()
        repo.get_by_user_id.return_value = None
        repo.upsert.side_effect = lambda entity: entity

        # 等值更新（默认 font_scale_percent=100）依然显式保存
        view = await service.update_preferences(uid, {"font_scale_percent": 100})
        assert view.is_default is False
        repo.upsert.assert_awaited_once()

        # 空映射、非 Mapping、非 str 键、未知键、显式 None 均抛 201
        for bad_updates in (
            {},
            ["high_contrast"],
            {1: True},
            {1: True, "unknown": True},
            {"unknown_field": True},
            {"high_contrast": None},
        ):
            with pytest.raises(ValidationError) as exc_201:
                await service.update_preferences(uid, cast(Any, bad_updates))
            assert exc_201.value.code == "EXCEPTION_201"

        # 裸字符串 color_vision_mode 不强转，交实体抛 EXCEPTION_242
        with pytest.raises(EntityValidationError) as exc_242:
            await service.update_preferences(uid, {"color_vision_mode": "deuteranopia"})
        assert exc_242.value.code == "EXCEPTION_242"

        # 合法枚举实例成功更新
        view2 = await service.update_preferences(uid, {"color_vision_mode": ColorVisionMode.PROTANOPIA})
        assert view2.preference.color_vision_mode is ColorVisionMode.PROTANOPIA
        assert view2.is_default is False

    async def test_reset_preferences_deletes_and_returns_default(self) -> None:
        """重置偏好调用仓储删除并返回 is_default=True 默认态。"""
        service, repo, _ = _make_service()
        uid = uuid4()
        repo.delete_by_user_id.return_value = True

        view = await service.reset_preferences(uid)
        repo.delete_by_user_id.assert_awaited_once_with(uid)
        assert view.is_default is True
        assert view.preference.user_id == uid
        assert view.preference.high_contrast is False

    async def test_get_preferences_returns_existing_as_non_default(self) -> None:
        """已持久化用户读取返回 is_default=False。"""
        service, repo, _ = _make_service()
        uid = uuid4()
        existing = AccessibilityPreference.create_default(uid).with_updates(high_contrast=True)
        repo.get_by_user_id.return_value = existing

        view = await service.get_preferences(uid)
        assert view.is_default is False
        assert view.preference == existing

    async def test_preference_methods_reject_non_uuid_user_id_before_repository(self) -> None:
        """非 UUID user_id 在偏好三方法入口即抛 EntityValidationError(242)，零触碰仓储。"""
        service, repo, _ = _make_service()
        bad_uid = cast(Any, "not-a-uuid")
        for coro in (
            service.get_preferences(bad_uid),
            service.update_preferences(bad_uid, {"high_contrast": True}),
            service.reset_preferences(bad_uid),
        ):
            with pytest.raises(EntityValidationError) as exc_info:
                await coro
            assert exc_info.value.code == "EXCEPTION_242"
            assert exc_info.value.context.get("field") == "user_id"
        repo.get_by_user_id.assert_not_awaited()
        repo.upsert.assert_not_awaited()
        repo.delete_by_user_id.assert_not_awaited()


class TestAccessibilityServiceTokensAndValidation:
    """令牌目录、对比度批校验、白标五色审计与 HTML 长度守卫测试。"""

    def test_get_tokens_themes_and_strict_lowercase(self) -> None:
        """light/dark/high-contrast 返回同主题色板与 9 态双重编码目录，大写抛 201。"""
        service, _, _ = _make_service()
        light_snap = service.get_tokens("light")
        assert light_snap.wcag_standard == "WCAG 2.1 AA"
        assert light_snap.palette.theme == "light"
        assert len(light_snap.statuses) == 9
        assert light_snap.statuses[0].background == light_snap.palette.colors["status_success_bg"]

        dark_snap = service.get_tokens("dark")
        assert dark_snap.palette.theme == "dark"
        assert dark_snap.statuses[0].foreground == dark_snap.palette.colors["status_success_fg"]
        assert dark_snap.statuses[0].background == dark_snap.palette.colors["status_success_bg"]
        assert all(s.contrast_ratio >= 6.85 for s in dark_snap.statuses)

        hc_snap = service.get_tokens("high-contrast")
        assert hc_snap.palette.wcag_level is WcagLevel.AAA
        assert all(s.contrast_ratio >= 7.0 for s in hc_snap.statuses)

        with pytest.raises(ValidationError) as exc_info:
            service.get_tokens("LIGHT")
        assert exc_info.value.code == "EXCEPTION_201"

    def test_validate_contrast_batch_limits_and_aggregation(self) -> None:
        """对比度批校验守卫容器/元素类型与 1..100 上限并正确聚合 AA/AAA 结论。"""
        service, _, _ = _make_service()
        for bad_pairs in (
            [],
            None,
            "abc",
            b"abc",
            bytearray(b"ab"),
            memoryview(b""),
            memoryview(b"ab"),
            (ContrastPairInput("#000000", "#FFFFFF") for _ in range(2)),
            [None],
        ):
            with pytest.raises(ValidationError) as bad_exc:
                service.validate_contrast_batch(cast(Any, bad_pairs))
            assert bad_exc.value.code == "EXCEPTION_201"
            if isinstance(bad_pairs, memoryview):
                assert bad_exc.value.context.get("reason") == "invalid_type"

        too_many = [ContrastPairInput("#000000", "#FFFFFF") for _ in range(MAX_CONTRAST_BATCH_PAIRS + 1)]
        with pytest.raises(ValidationError) as max_exc:
            service.validate_contrast_batch(too_many)
        assert max_exc.value.code == "EXCEPTION_201"

        batch = service.validate_contrast_batch(
            [
                ContrastPairInput("#0958D9", "#FFFFFF", ContrastTarget.NORMAL_TEXT, "primary"),
                ContrastPairInput("#262626", "#FFFFFF", ContrastTarget.NORMAL_TEXT, "title"),
            ]
        )
        assert batch.all_passed_aa is True
        assert batch.all_passed_aaa is False
        assert len(batch.results) == 2
        assert batch.results[0].label == "primary"

        # 混合批次含失败项须置 all_passed_aa=False；全 AAA 批次置 all_passed_aaa=True；恰好 100 组上限放行
        mixed = service.validate_contrast_batch(
            [
                ContrastPairInput("#000000", "#FFFFFF", ContrastTarget.NORMAL_TEXT, "pass"),
                ContrastPairInput("#1890FF", "#FFFFFF", ContrastTarget.NORMAL_TEXT, "fail"),
            ]
        )
        assert mixed.all_passed_aa is False
        assert mixed.all_passed_aaa is False

        all_aaa = service.validate_contrast_batch([ContrastPairInput("#000000", "#FFFFFF", ContrastTarget.NORMAL_TEXT, "bw")])
        assert all_aaa.all_passed_aa is True and all_aaa.all_passed_aaa is True

        exact_max = [ContrastPairInput("#000000", "#FFFFFF") for _ in range(MAX_CONTRAST_BATCH_PAIRS)]
        assert len(service.validate_contrast_batch(exact_max).results) == MAX_CONTRAST_BATCH_PAIRS

    @pytest.mark.parametrize(
        ("preset_name", "expected_aa", "expected_aaa"),
        [
            ("corporate-blue", True, True),
            ("burgundy", True, True),
            ("graphite", True, False),
        ],
    )
    def test_audit_brand_colors_three_presets_truth_matrix(
        self, preset_name: str, expected_aa: bool, expected_aaa: bool
    ) -> None:
        """三套内置白标预设精准匹配 AA/AAA 真值矩阵，grid_advisory 不拖累布尔聚合。"""
        service, _, _ = _make_service()
        preset = COLOR_SCHEME_PRESETS[preset_name]
        colors = {
            "title_color": preset.title_color,
            "header_bg_color": preset.header_bg_color,
            "grid_color": preset.grid_color,
            "callout_bg_color": preset.callout_bg_color,
            "callout_text_color": preset.callout_text_color,
        }
        result = service.audit_brand_colors(colors)
        assert result.passed_aa is expected_aa
        assert result.passed_aaa is expected_aaa
        assert tuple(c.role for c in result.checks) == ("title_color", "header_bg_color", "callout_text_color")
        assert result.grid_advisory.target is ContrastTarget.UI_COMPONENT
        assert result.grid_advisory.exact_ratio < 3.0
        assert "1.4.11" in result.grid_exemption_note

    def test_audit_brand_colors_key_validation_and_custom_failure(self) -> None:
        """缺键或多余未知键均抛 201；不达标自定义色板精准定位违规色键。"""
        service, _, _ = _make_service()
        base = {
            "title_color": "#1F4E79",
            "header_bg_color": "#DCE6F1",
            "grid_color": "#9CB4D6",
            "callout_bg_color": "#EEF3FA",
            "callout_text_color": "#33517A",
        }
        # 非 Mapping 与非 str 键均抛 201
        hetero_colors: dict[Any, str] = {**base, 2: "#FFFFFF"}
        for bad_colors in (["title_color"], {1: "#FFFFFF"}, hetero_colors):
            with pytest.raises(ValidationError) as exc_type:
                service.audit_brand_colors(cast(Any, bad_colors))
            assert exc_type.value.code == "EXCEPTION_201"

        # 缺键
        missing = dict(base)
        del missing["grid_color"]
        with pytest.raises(ValidationError) as exc_missing:
            service.audit_brand_colors(missing)
        assert exc_missing.value.code == "EXCEPTION_201"

        # 多余未知键
        extra = {**base, "extra_key": "#FFFFFF"}
        with pytest.raises(ValidationError) as exc_extra:
            service.audit_brand_colors(extra)
        assert exc_extra.value.code == "EXCEPTION_201"

        # 低对比自定义色板定位 title_color 失败，且校验条目色值统一大写归一
        bad_custom = {**base, "title_color": "#cccccc"}
        res = service.audit_brand_colors(bad_custom)
        assert res.passed_aa is False
        assert res.checks[0].foreground == "#CCCCCC"
        assert res.checks[0].foreground == res.checks[0].evaluation.foreground
        failed_roles = [c.role for c in res.checks if not c.evaluation.passes_aa]
        assert failed_roles == ["title_color"]

    async def test_audit_html_guards_empty_whitespace_and_max_length(self) -> None:
        """非 str、空串、全空白、仅不可见格式符、超长或非法 level 均抛 201。"""
        service, _, auditor = _make_service()
        with pytest.raises(ValidationError) as exc_non_str:
            await service.audit_html(cast(Any, 123))
        assert exc_non_str.value.code == "EXCEPTION_201"
        assert exc_non_str.value.context.get("reason") == "invalid_type"

        for bad_html in ("", "   \n\t ", "﻿​⁠", "a" * (MAX_HTML_AUDIT_CHARS + 1)):
            with pytest.raises(ValidationError) as exc_info:
                await service.audit_html(bad_html)
            assert exc_info.value.code == "EXCEPTION_201"

        with pytest.raises(ValidationError) as exc_lvl:
            await service.audit_html("<p>ok</p>", level=cast(Any, "AA"))
        assert exc_lvl.value.code == "EXCEPTION_201"
        assert exc_lvl.value.context.get("reason") == "invalid_level"
        auditor.audit.assert_not_awaited()

        expected_report = HtmlAuditReport(
            level=WcagLevel.AA,
            passed=True,
            total_checks=0,
            passed_checks=0,
            pass_rate=100.0,
            checked_rules=(),
            inapplicable_rules=(),
            issues=(),
        )
        auditor.audit.return_value = expected_report
        report = await service.audit_html("<p>合法片段</p>", level=WcagLevel.AA)
        assert report == expected_report
        auditor.audit.assert_awaited_once_with("<p>合法片段</p>", level=WcagLevel.AA)

        # 恰好等于 MAX_HTML_AUDIT_CHARS (512_000) 字符边界放行（mock auditor 零开销）
        exact_html = "a" * MAX_HTML_AUDIT_CHARS
        assert await service.audit_html(exact_html, level=WcagLevel.AA) == expected_report
