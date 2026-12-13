"""Story 7-5 — 接口层无障碍 REST API 6 端点单元测试。

使用裸 ``FastAPI`` + ``ExceptionContextMiddleware`` + ``register_exception_handlers`` +
``AsyncMock(spec=AccessibilityServicePort)`` + ``TestClient``，验证 6 端点契约、
请求模型四原则、``PUT`` 枚举保真与 ``model_fields_set`` 守卫、用户隔离与三级认证 fallback。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.application.ports.accessibility import (
    AccessibilityServicePort,
    PreferenceView,
)
from src.application.ports.brand_template import COLOR_SCHEME_PRESETS
from src.application.services.accessibility_service import AccessibilityService
from src.domain.entities.accessibility_preference import AccessibilityPreference
from src.domain.ports.accessibility_preference_repository import AccessibilityPreferenceRepositoryPort
from src.domain.ports.auth_service import AuthServicePort
from src.domain.ports.html_accessibility_auditor import HtmlAccessibilityAuditorPort
from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import (
    ColorVisionMode,
    HtmlAuditReport,
    WcagLevel,
)
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.accessibility import create_accessibility_router
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware


def _make_token_payload(user_id: UUID) -> TokenPayload:
    """构造最小认证用户载荷。"""
    now = datetime.now(UTC)
    return TokenPayload(
        user_id=user_id,
        username="a11y-tester",
        roles=("analyst",),
        exp=now + timedelta(hours=1),
        iat=now,
    )


def _make_app(
    service: Any,
    user_id: UUID | None = None,
    *,
    auth_service: Any | None = None,
) -> tuple[TestClient, UUID]:
    """装配挂载无障碍路由与统一异常处理器的测试客户端。"""
    uid = user_id or uuid4()
    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)

    if auth_service is not None:
        router = create_accessibility_router(accessibility_service=service, auth_service=auth_service)
    else:
        payload = _make_token_payload(uid)

        async def _override_user() -> TokenPayload:
            return payload

        router = create_accessibility_router(
            accessibility_service=service,
            get_current_user_override=_override_user,
        )
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False), uid


class TestAccessibilityPreferencesEndpoints:
    """GET / PUT / DELETE /api/v1/accessibility/preferences 端点测试。"""

    def test_get_and_delete_preferences_pass_current_user_id_and_z_utc(self) -> None:
        """GET/DELETE 严格按 current_user.user_id 隔离并输出 Z 结尾 UTC 时间戳。"""
        service = AsyncMock(spec=AccessibilityServicePort)
        client, uid = _make_app(service)
        ts = datetime(2026, 12, 13, 10, 30, 0, tzinfo=UTC)
        pref = AccessibilityPreference.create_default(uid, now=ts)
        service.get_preferences.return_value = PreferenceView(preference=pref, is_default=True)
        service.reset_preferences.return_value = PreferenceView(preference=pref, is_default=True)

        resp_get = client.get("/api/v1/accessibility/preferences")
        assert resp_get.status_code == 200
        body_get = resp_get.json()
        assert body_get["user_id"] == str(uid)
        assert body_get["is_default"] is True
        assert body_get["created_at"].endswith("Z")
        assert body_get["updated_at"].endswith("Z")
        service.get_preferences.assert_awaited_once_with(uid)

        resp_del = client.delete("/api/v1/accessibility/preferences")
        assert resp_del.status_code == 200
        assert resp_del.json()["is_default"] is True
        service.reset_preferences.assert_awaited_once_with(uid)

    def test_put_preferences_preserves_enum_instance_and_rejects_empty_null_extra_and_strict_types(
        self,
    ) -> None:
        """PUT 保持 ColorVisionMode 枚举实例（禁 mode='json'）、拒空 {}/显式 null/未知键/非严格类型。"""
        service = AsyncMock(spec=AccessibilityServicePort)
        client, uid = _make_app(service)
        updated = AccessibilityPreference.create_default(uid).with_updates(
            color_vision_mode=ColorVisionMode.DEUTERANOPIA,
            high_contrast=True,
            font_scale_percent=125,
        )
        service.update_preferences.return_value = PreferenceView(preference=updated, is_default=False)

        resp = client.put(
            "/api/v1/accessibility/preferences",
            json={
                "color_vision_mode": "deuteranopia",
                "high_contrast": True,
                "font_scale_percent": 125,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["is_default"] is False
        passed_uid, passed_updates = service.update_preferences.call_args.args
        assert passed_uid == uid
        assert passed_updates["color_vision_mode"] is ColorVisionMode.DEUTERANOPIA

        # 空对象 {} -> 400 EXCEPTION_201（路由层领域 ValidationError）
        r_empty = client.put("/api/v1/accessibility/preferences", json={})
        assert r_empty.status_code == 400
        assert r_empty.json()["error"]["code"] == "EXCEPTION_201"
        assert r_empty.json()["error"]["context"]["reason"] == "empty_updates"

        # 显式 null -> 400 EXCEPTION_201
        r_null = client.put("/api/v1/accessibility/preferences", json={"high_contrast": None})
        assert r_null.status_code == 400
        assert r_null.json()["error"]["code"] == "EXCEPTION_201"
        assert r_null.json()["error"]["context"]["reason"] == "null_not_allowed"

        # 未知字段（混合法字段防止被空体守卫掩盖）-> extra="forbid" -> 400 EXCEPTION_201
        r_extra = client.put(
            "/api/v1/accessibility/preferences",
            json={"high_contrast": True, "user_id": str(uuid4())},
        )
        assert r_extra.status_code == 400
        assert r_extra.json()["error"]["code"] == "EXCEPTION_201"
        assert "validation_errors" in r_extra.json()["error"]["context"]

        # 字段级 StrictBool / StrictInt 拒绝字符串或布尔强转 -> 400 EXCEPTION_201
        for bad_body in (
            {"high_contrast": "true"},
            {"high_contrast": 1},
            {"font_scale_percent": True},
            {"font_scale_percent": "120"},
        ):
            r_bad = client.put("/api/v1/accessibility/preferences", json=bad_body)
            assert r_bad.status_code == 400
            assert r_bad.json()["error"]["code"] == "EXCEPTION_201"

    def test_put_preferences_out_of_range_reaches_entity_and_returns_400_exception_242(self) -> None:
        """请求模型不设 ge/le 抢跑，越界合法 int 直达实体抛出 EXCEPTION_242（HTTP 400）。"""
        repo = AsyncMock(spec=AccessibilityPreferenceRepositoryPort)
        repo.get_by_user_id.return_value = None
        auditor = AsyncMock(spec=HtmlAccessibilityAuditorPort)
        real_service = AccessibilityService(repo, auditor, WcagComplianceService())
        client, _ = _make_app(real_service)

        resp = client.put("/api/v1/accessibility/preferences", json={"font_scale_percent": 250})
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "EXCEPTION_242"
        assert resp.json()["error"]["context"]["field"] == "font_scale_percent"


class TestAccessibilityTokensContrastAndHtmlEndpoints:
    """tokens、validate/contrast、validate/html 与认证 fallback 测试。"""

    def _real_service(self) -> tuple[AccessibilityService, AsyncMock]:
        repo = AsyncMock(spec=AccessibilityPreferenceRepositoryPort)
        auditor = AsyncMock(spec=HtmlAccessibilityAuditorPort)
        return AccessibilityService(repo, auditor, WcagComplianceService()), auditor

    def test_get_tokens_nested_schema_and_strict_lowercase_query(self) -> None:
        """GET /tokens 显式组装 focus_ring/font_scale，大写 ?theme=LIGHT 返回 400 EXCEPTION_201。"""
        service, _ = self._real_service()
        client, _ = _make_app(service)

        resp = client.get("/api/v1/accessibility/tokens?theme=high-contrast")
        assert resp.status_code == 200
        body = resp.json()
        assert body["theme"] == "high-contrast"
        assert body["wcag_level"] == "AAA"
        assert body["focus_ring"] == {"color": "#003399", "width_px": 2, "style": "solid"}
        assert body["font_scale"] == {"min_percent": 100, "max_percent": 200, "step_percent": 10}
        assert len(body["shortcuts"]) == 8
        assert len(body["statuses"]) == 9

        for bad_theme in ("LIGHT", "invalid"):
            r_bad = client.get(f"/api/v1/accessibility/tokens?theme={bad_theme}")
            assert r_bad.status_code == 400
            assert r_bad.json()["error"]["code"] == "EXCEPTION_201"

    def test_validate_contrast_pairs_brand_colors_mutual_exclusion_and_nested_extra_forbid(self) -> None:
        """pairs / brand_colors 二选一互斥（is not None）、嵌套 extra='forbid' 与白标三预设真值矩阵。"""
        service, _ = self._real_service()
        client, _ = _make_app(service)

        # pairs 模式
        r_pairs = client.post(
            "/api/v1/accessibility/validate/contrast",
            json={"pairs": [{"label": "主按钮", "foreground": "#0958D9", "background": "#FFFFFF", "target": "normal_text"}]},
        )
        assert r_pairs.status_code == 200
        b_pairs = r_pairs.json()
        assert b_pairs["all_passed_aa"] is True
        assert b_pairs["all_passed_aaa"] is False
        assert b_pairs["results"][0]["label"] == "主按钮"
        assert b_pairs["grid_advisory"] is None

        # brand_colors 模式（graphite：AA=True, AAA=False，grid_advisory 不拖累聚合）
        graphite = COLOR_SCHEME_PRESETS["graphite"]
        r_brand = client.post(
            "/api/v1/accessibility/validate/contrast",
            json={
                "brand_colors": {
                    "title_color": graphite.title_color,
                    "header_bg_color": graphite.header_bg_color,
                    "grid_color": graphite.grid_color,
                    "callout_bg_color": graphite.callout_bg_color,
                    "callout_text_color": graphite.callout_text_color,
                }
            },
        )
        assert r_brand.status_code == 200
        b_brand = r_brand.json()
        assert b_brand["all_passed_aa"] is True
        assert b_brand["all_passed_aaa"] is False
        assert [item["label"] for item in b_brand["results"]] == [
            "title_color",
            "header_bg_color",
            "callout_text_color",
        ]
        assert b_brand["grid_advisory"]["target"] == "ui_component"
        assert b_brand["grid_exemption_note"] is not None

        # 三组严格互斥（双非空合法、空 pairs + 合法 brand、合法 pairs + 空 brand）均须由互斥分支拦截
        valid_pair_list = [{"foreground": "#000000", "background": "#FFFFFF"}]
        valid_brand = {
            "title_color": graphite.title_color,
            "header_bg_color": graphite.header_bg_color,
            "grid_color": graphite.grid_color,
            "callout_bg_color": graphite.callout_bg_color,
            "callout_text_color": graphite.callout_text_color,
        }
        for mutex_payload in (
            {"pairs": valid_pair_list, "brand_colors": valid_brand},
            {"pairs": [], "brand_colors": valid_brand},
            {"pairs": valid_pair_list, "brand_colors": {}},
        ):
            r_mutex = client.post("/api/v1/accessibility/validate/contrast", json=mutex_payload)
            assert r_mutex.status_code == 400
            assert r_mutex.json()["error"]["code"] == "EXCEPTION_201"
            assert r_mutex.json()["error"]["context"].get("reason") == "mutually_exclusive_required"

        # 互斥冲突、皆空、空字典 {} 与嵌套 ContrastPairSchema 未知字段
        bad_payloads: tuple[dict[str, Any], ...] = (
            {},
            {"pairs": [], "brand_colors": {}},
            {"brand_colors": {}},
            {"pairs": [{"foreground": "#000000", "background": "#FFFFFF", "extra": 1}]},
            {"unknown": 1},
        )
        for bad_payload in bad_payloads:
            r_err = client.post("/api/v1/accessibility/validate/contrast", json=bad_payload)
            assert r_err.status_code == 400
            assert r_err.json()["error"]["code"] == "EXCEPTION_201"

    def test_validate_html_and_auth_service_fallback_tier(self) -> None:
        """POST /validate/html 正常审计与空串 400；验证中间级 auth_service 认证 fallback。"""
        service, auditor = self._real_service()
        auditor.audit.return_value = HtmlAuditReport(
            level=WcagLevel.AA,
            passed=True,
            total_checks=1,
            passed_checks=1,
            pass_rate=100.0,
            checked_rules=("wcag-1.1.1-img-alt",),
            inapplicable_rules=(),
            issues=(),
        )
        uid = uuid4()
        auth_svc = MagicMock(spec=AuthServicePort)
        auth_svc.verify_token = AsyncMock(return_value=_make_token_payload(uid))
        client, _ = _make_app(service, uid, auth_service=auth_svc)

        # 未带 Token -> 401 EXCEPTION_205（含 X-Error-Code 与 request_id）
        r_unauth = client.post("/api/v1/accessibility/validate/html", json={"html": "<p>ok</p>"})
        assert r_unauth.status_code == 401
        assert r_unauth.headers.get("x-error-code") == "EXCEPTION_205"
        assert r_unauth.json()["error"]["code"] == "EXCEPTION_205"
        assert r_unauth.json()["request_id"]

        # 携带 Bearer Token -> 200
        headers = {"Authorization": "Bearer valid-test-token"}
        r_ok = client.post("/api/v1/accessibility/validate/html", json={"html": '<img alt="图">'}, headers=headers)
        assert r_ok.status_code == 200
        assert r_ok.json()["passed"] is True

        # 空 HTML / 额外字段 / 非法 level -> 400 EXCEPTION_201（含 X-Error-Code 与 request_id）
        for bad_html_body in (
            {"html": "   "},
            {"html": "<p>ok</p>", "extra_key": 1},
            {"html": "<p>ok</p>", "level": "A"},
        ):
            r_err = client.post("/api/v1/accessibility/validate/html", json=bad_html_body, headers=headers)
            assert r_err.status_code == 400
            assert r_err.headers.get("x-error-code") == "EXCEPTION_201"
            assert r_err.json()["error"]["code"] == "EXCEPTION_201"
            assert r_err.json()["request_id"]

    def test_third_tier_resolver_fallback_for_auth_and_service(self, monkeypatch: Any) -> None:
        """未注入 override 与 service 时走末级 get_resolver().resolve('auth_service'/'accessibility_service')。"""
        service, _ = self._real_service()
        uid = uuid4()
        auth_svc = MagicMock(spec=AuthServicePort)
        auth_svc.verify_token = AsyncMock(return_value=_make_token_payload(uid))

        class _FakeResolver:
            def resolve(self, name: str) -> Any:
                if name == "auth_service":
                    return auth_svc
                if name == "accessibility_service":
                    return service
                raise KeyError(name)

        monkeypatch.setattr("src.domain.ports.resolver.get_resolver", lambda: _FakeResolver())
        app = FastAPI()
        app.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(app)
        app.include_router(create_accessibility_router())
        client = TestClient(app, raise_server_exceptions=False)

        resp = client.get("/api/v1/accessibility/tokens?theme=dark", headers={"Authorization": "Bearer t"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["theme"] == "dark"
        assert body["statuses"][0]["background"] == body["colors"]["status_success_bg"]
