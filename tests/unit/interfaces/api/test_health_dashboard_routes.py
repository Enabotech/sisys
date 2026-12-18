"""健康度仪表盘路由单元测试（Story 7-4——Task 7A）。

承载面：裸 ``FastAPI()`` + 异常上下文中间件 + 异常处理器 + 路由工厂注入用例替身
（``test_system_routes.py`` 同款形态）——admin → 200 且响应体逐字段等于 DTO（None → null、
时间以 ``Z`` 结尾）；非 admin → 403 + ``EXCEPTION_204``；响应模型校验拒绝缺字段的载荷；
路由挂认证依赖且不显式声明 ``operation_id``。网关准入与认证矩阵归循环 B。

Run with:
    poetry run pytest tests/unit/interfaces/api/test_health_dashboard_routes.py -v
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.application.ports.health_dashboard import (
    AgentHealth,
    AgentsSection,
    CacheSection,
    ComponentsSection,
    EventsSection,
    ExceptionCounts,
    HealthDashboard,
    LatencySection,
    LatencyStat,
    ModelTokenUsage,
    OutboxBacklog,
    TokenTrendPoint,
    TokenUsageSection,
)
from src.domain.value_objects.component_health import ComponentProbeResult
from src.domain.value_objects.health_status import HealthStatus
from src.domain.value_objects.token_payload import TokenPayload
from src.domain.value_objects.token_usage import TokenUsageTotals
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.health_dashboard import HealthDashboardResponse, create_health_dashboard_router
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

_PATH = "/api/v1/system/dashboard"
_NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
_ADMIN_ID = UUID("11111111-1111-1111-1111-111111111111")
_AGENT_ID = "22222222-2222-2222-2222-222222222222"


def _user(*roles: str) -> TokenPayload:
    """认证用户载荷."""
    return TokenPayload(user_id=_ADMIN_ID, username="dashboard-user", roles=roles, exp=_NOW + timedelta(hours=1))


def _snapshot() -> HealthDashboard:
    """带降级段与空指标的全形态快照（覆盖「有值」与「None → null」两类字段）."""
    healthy = ComponentProbeResult(name="postgresql", critical=True, status=HealthStatus.HEALTHY, latency_ms=1.5, detail=None)
    timed_out = ComponentProbeResult(
        name="rabbitmq", critical=True, status=HealthStatus.UNHEALTHY, latency_ms=None, detail="timeout"
    )
    evaluated = AgentHealth(
        agent_id=_AGENT_ID,
        name="ceo-agent",
        role="ceo",
        status="failed",
        health=HealthStatus.UNHEALTHY,
        failure_reason="工具调用超时",
        updated_at=_NOW - timedelta(minutes=5),
        overall_score=0.42,
        hallucination_score=0.1,
        context_relevance=0.8,
        confidence_accuracy=0.7,
    )
    unevaluated = AgentHealth(
        agent_id="33333333-3333-3333-3333-333333333333",
        name="cfo-agent",
        role="cfo",
        status="idle",
        health=HealthStatus.HEALTHY,
        failure_reason="",
        updated_at=_NOW - timedelta(minutes=9),
        overall_score=None,
        hallucination_score=None,
        context_relevance=None,
        confidence_accuracy=None,
    )
    return HealthDashboard(
        generated_at=_NOW,
        status=HealthStatus.UNHEALTHY,
        build_degraded=True,
        components=ComponentsSection(items=(healthy, timed_out)),
        agents=AgentsSection(
            items=(evaluated, unevaluated), active_sessions=0, failed_count=1, max_sessions=10, available=True
        ),
        latency=LatencySection(
            items=(
                LatencyStat(
                    operation="retrieval.hybrid",
                    sample_count=20,
                    p50_ms=300.0,
                    p95_ms=900.0,
                    p99_ms=950.0,
                    max_ms=980.0,
                    window_seconds=600,
                    target_p95_ms=800.0,
                    within_target=False,
                ),
                LatencyStat(
                    operation="retrieval.layered",
                    sample_count=0,
                    p50_ms=None,
                    p95_ms=None,
                    p99_ms=None,
                    max_ms=None,
                    window_seconds=600,
                    target_p95_ms=800.0,
                    within_target=None,
                ),
            ),
            available=True,
        ),
        tokens=TokenUsageSection(
            today=TokenUsageTotals(calls=3, prompt_tokens=100, completion_tokens=50, total_tokens=150, cost_cny=0.5),
            month=TokenUsageTotals(calls=8, prompt_tokens=400, completion_tokens=200, total_tokens=600, cost_cny=1.25),
            trend=(
                TokenTrendPoint(hour_start=_NOW.replace(minute=0) - timedelta(hours=1), calls=0, total_tokens=0),
                TokenTrendPoint(hour_start=_NOW.replace(minute=0), calls=3, total_tokens=150),
            ),
            by_model=(
                ModelTokenUsage(
                    model="m",
                    route_type="cloud",
                    calls=8,
                    prompt_tokens=400,
                    completion_tokens=200,
                    total_tokens=600,
                    cost_cny=1.25,
                ),
            ),
            today_start=_NOW.replace(hour=0, minute=0),
            month_start=_NOW.replace(day=1, hour=0, minute=0),
            trend_start=_NOW.replace(minute=0) - timedelta(hours=23),
            available=True,
        ),
        cache=CacheSection(hit_rate=0.75, hits=3, misses=1, estimated_tokens_saved=900, available=True),
        events=EventsSection(
            outbox=OutboxBacklog(counts_by_status={"pending": 2, "published": 5}, oldest_pending_age_seconds=None),
            dead_letters_pending=0,
            exceptions=ExceptionCounts(total=2, server_errors=2, by_code={"EXCEPTION_103": 2}),
            available=True,
        ),
    )


def _use_case(dashboard: HealthDashboard) -> AsyncMock:
    """用例替身（按用例类做规格——记录调用次数与入参）."""
    from src.application.use_cases.get_health_dashboard import GetHealthDashboardUseCase

    use_case = AsyncMock(spec=GetHealthDashboardUseCase)
    use_case.execute.return_value = dashboard
    return use_case


def _make_client(use_case: Any, user: TokenPayload) -> TestClient:
    """装配仪表盘路由（裸 FastAPI → 中间件 → 异常处理器 → 路由工厂注入用例替身与认证依赖）."""
    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)
    app.include_router(create_health_dashboard_router(dashboard_use_case=use_case, get_current_user_override=lambda: user))
    return TestClient(app)


class TestAdminResponse:
    """admin → 200，响应体逐字段等于 DTO."""

    def test_admin_gets_200_and_the_body_mirrors_the_dto(self) -> None:
        """admin 请求：200；六个数据段、条目与合计逐字段等于 DTO."""
        use_case = _use_case(_snapshot())

        response = _make_client(use_case, _user("admin")).get(_PATH)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "unhealthy" and body["build_degraded"] is True
        assert [item["name"] for item in body["components"]["items"]] == ["postgresql", "rabbitmq"]
        assert body["components"]["items"][0] == {
            "name": "postgresql",
            "critical": True,
            "status": "healthy",
            "latency_ms": 1.5,
            "detail": None,
        }
        assert body["agents"]["active_sessions"] == 0
        assert body["agents"]["failed_count"] == 1
        assert body["agents"]["max_sessions"] == 10
        assert body["agents"]["items"][0]["agent_id"] == _AGENT_ID
        assert body["agents"]["items"][0]["health"] == "unhealthy"
        assert body["agents"]["items"][0]["failure_reason"] == "工具调用超时"
        assert body["agents"]["items"][1]["health"] == "healthy"
        assert body["latency"]["items"][0] == {
            "operation": "retrieval.hybrid",
            "sample_count": 20,
            "p50_ms": 300.0,
            "p95_ms": 900.0,
            "p99_ms": 950.0,
            "max_ms": 980.0,
            "window_seconds": 600,
            "target_p95_ms": 800.0,
            "within_target": False,
        }
        assert body["tokens"]["month"] == {
            "calls": 8,
            "prompt_tokens": 400,
            "completion_tokens": 200,
            "total_tokens": 600,
            "cost_cny": 1.25,
        }
        assert body["tokens"]["by_model"] == [
            {
                "model": "m",
                "route_type": "cloud",
                "calls": 8,
                "prompt_tokens": 400,
                "completion_tokens": 200,
                "total_tokens": 600,
                "cost_cny": 1.25,
            }
        ]
        assert body["cache"] == {
            "hit_rate": 0.75,
            "hits": 3,
            "misses": 1,
            "estimated_tokens_saved": 900,
            "available": True,
            "degraded": False,
            "error_code": None,
        }
        assert body["events"]["outbox"] == {
            "counts_by_status": {"pending": 2, "published": 5},
            "oldest_pending_age_seconds": None,
        }
        assert body["events"]["exceptions"] == {"total": 2, "server_errors": 2, "by_code": {"EXCEPTION_103": 2}}

    def test_null_metrics_serialize_to_null(self) -> None:
        """取值为 None 的指标序列化为 null：四个分位数与达标标志、四个评估分数、探测耗时、失败类别、最老待发布年龄."""
        use_case = _use_case(_snapshot())

        body = _make_client(use_case, _user("admin")).get(_PATH).json()

        layered = body["latency"]["items"][1]
        assert layered["p50_ms"] is None and layered["within_target"] is None
        unevaluated = body["agents"]["items"][1]
        assert (
            unevaluated["overall_score"],
            unevaluated["hallucination_score"],
            unevaluated["context_relevance"],
            unevaluated["confidence_accuracy"],
        ) == (None, None, None, None)
        assert body["components"]["items"][1]["latency_ms"] is None
        assert body["events"]["outbox"]["oldest_pending_age_seconds"] is None
        assert body["events"]["dead_letters_pending"] == 0

    def test_degraded_sections_keep_keys_with_error_code(self) -> None:
        """降级段：哨兵 available=false、degraded=true、error_code 为领域异常码，数据取空态且键恒在."""
        degraded = _snapshot()
        object.__setattr__(
            degraded,
            "agents",
            AgentsSection(
                items=(),
                active_sessions=0,
                failed_count=0,
                max_sessions=10,
                available=False,
                degraded=True,
                error_code="EXCEPTION_103",
            ),
        )
        events = EventsSection(
            outbox=None,
            dead_letters_pending=None,
            exceptions=degraded.events.exceptions,
            available=True,
            degraded=True,
            error_code="EXCEPTION_103",
        )
        object.__setattr__(degraded, "events", events)
        use_case = _use_case(degraded)

        body = _make_client(use_case, _user("admin")).get(_PATH).json()

        assert body["agents"] == {
            "items": [],
            "active_sessions": 0,
            "failed_count": 0,
            "max_sessions": 10,
            "available": False,
            "degraded": True,
            "error_code": "EXCEPTION_103",
        }
        assert body["events"]["outbox"] is None and body["events"]["dead_letters_pending"] is None
        assert body["events"]["available"] is True and body["events"]["degraded"] is True

    def test_timestamps_are_utc_iso_ending_with_z(self) -> None:
        """时间字段序列化为以 T 连接、以 Z 结尾的 ISO 8601（不是 +00:00）."""
        use_case = _use_case(_snapshot())

        body = _make_client(use_case, _user("admin")).get(_PATH).json()

        assert body["generated_at"] == "2026-12-10T09:30:00Z"
        assert body["tokens"]["today_start"] == "2026-12-10T00:00:00Z"
        assert body["tokens"]["month_start"] == "2026-12-01T00:00:00Z"
        assert body["tokens"]["trend_start"] == "2026-12-09T10:00:00Z"
        assert body["tokens"]["trend"][-1]["hour_start"] == "2026-12-10T09:00:00Z"
        assert body["agents"]["items"][0]["updated_at"] == "2026-12-10T09:25:00Z"

    def test_use_case_is_executed_once_without_arguments(self) -> None:
        """一次请求恰调用一次 execute()，无入参."""
        use_case = _use_case(_snapshot())

        _make_client(use_case, _user("admin", "auditor")).get(_PATH)

        use_case.execute.assert_awaited_once_with()

    def test_component_section_keeps_probe_order(self) -> None:
        """组件条目顺序与 DTO 一致（探测集的装配顺序）."""
        snapshot = _snapshot()
        ordered = (snapshot.components.items[1], snapshot.components.items[0])
        object.__setattr__(snapshot.components, "items", ordered)
        use_case = _use_case(snapshot)

        body = _make_client(use_case, _user("admin")).get(_PATH).json()

        assert [item["name"] for item in body["components"]["items"]] == ["rabbitmq", "postgresql"]


class TestAdminGate:
    """非 admin → 403（路由函数体内的纵深防御判定）."""

    @pytest.mark.parametrize("roles", [(), ("user",), ("user", "auditor")], ids=["no-role", "user", "user+auditor"])
    def test_non_admin_gets_403_with_domain_code(self, roles: tuple[str, ...]) -> None:
        """非 admin：403、错误码 EXCEPTION_204，且用例不被调用."""
        use_case = _use_case(_snapshot())

        response = _make_client(use_case, _user(*roles)).get(_PATH)

        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_204"
        use_case.execute.assert_not_called()


class TestResponseModelAndRouteShape:
    """响应模型校验与路由结构（认证依赖、operationId）."""

    def test_response_model_rejects_payload_with_missing_fields(self) -> None:
        """响应模型拒绝缺字段的载荷（模型不是宽松透传器）."""
        with pytest.raises(ValidationError):
            HealthDashboardResponse.model_validate({"generated_at": _NOW, "status": "healthy"})

    def test_response_model_validates_the_dto_from_attributes(self) -> None:
        """DTO（嵌套 frozen dataclass）经 from_attributes 一次性校验通过."""
        model = HealthDashboardResponse.model_validate(_snapshot(), from_attributes=True)

        assert model.status is HealthStatus.UNHEALTHY
        assert model.components.items[1].latency_ms is None
        assert model.tokens.by_model[0].model == "m"

    def test_route_declares_the_auth_dependency_with_frozen_operation_id(self) -> None:
        """路由挂认证依赖（参数名 current_user）且显式声明小驼峰 operation_id（Story 7-6 契约冻结）."""
        app = FastAPI()
        app.include_router(
            create_health_dashboard_router(
                dashboard_use_case=_use_case(_snapshot()), get_current_user_override=lambda: _user("admin")
            )
        )
        route = next(item for item in app.routes if isinstance(item, APIRoute) and item.path == _PATH)

        assert route.methods == {"GET"}
        assert [dependency.name for dependency in route.dependant.dependencies] == ["current_user"]
        assert route.operation_id == "getSystemDashboard"
        assert route.endpoint.__name__ == "get_system_dashboard"

    def test_use_case_defaults_to_lazy_resolve(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """未注入用例时经 resolver 按名取 health_dashboard_use_case."""
        import src.domain.ports.resolver as resolver_module

        use_case = _use_case(_snapshot())
        requested: list[str] = []

        class _Resolver:
            def resolve(self, name: str) -> Any:
                requested.append(name)
                return use_case

        monkeypatch.setattr(resolver_module, "get_resolver", lambda: _Resolver())
        app = FastAPI()
        app.include_router(create_health_dashboard_router(get_current_user_override=lambda: _user("admin")))

        response = TestClient(app).get(_PATH)

        assert response.status_code == 200
        assert requested == ["health_dashboard_use_case"]

    def test_auth_service_injection_builds_the_middle_level_dependency(self) -> None:
        """注入 auth_service 时认证依赖由它构造（三级 fallback 的中间级）：合法令牌 → 200."""

        class _AuthService:
            async def verify_token(self, token: str) -> TokenPayload:
                return _user("admin")

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_health_dashboard_router(dashboard_use_case=_use_case(_snapshot()), auth_service=_AuthService())
        )

        response = TestClient(app).get(_PATH, headers={"Authorization": "Bearer token"})

        assert response.status_code == 200, response.text

    def test_factory_without_overrides_builds_the_fallback_auth_dependency(self) -> None:
        """既未注入认证依赖也未给 auth_service 时走三级 fallback：无令牌请求 → 401（认证先于 admin 判定）."""
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_health_dashboard_router(dashboard_use_case=_use_case(_snapshot())))

        response = TestClient(app).get(_PATH)

        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_205"
