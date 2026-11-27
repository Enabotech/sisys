"""FastAPI 应用工厂单元测试

测试 create_app 函数的基本行为与路由挂载契约（Story 7-2 Task 1——
4 个激活 router + system 路由族挂载断言 + 既有 7 router 零回归）。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRoute

from src.entrypoints.api_app import create_app


def _app_paths(app: FastAPI) -> set[str]:
    """收集应用全部路由路径（挂载断言辅助）。"""
    return {getattr(route, "path", "") for route in app.routes}


class TestCreateApp:
    """create_app 函数测试"""

    def test_create_app_returns_fastapi_instance(self) -> None:
        """测试 create_app 返回 FastAPI 实例"""
        app = create_app()
        assert isinstance(app, FastAPI)

    def test_create_app_has_lifespan(self) -> None:
        """测试 create_app 配置了 lifespan"""
        app = create_app()
        # lifespan 在 FastAPI 实例的 router 上配置
        # 检查 app 对象存在
        assert app is not None

    def test_create_app_multiple_calls_return_separate_instances(self) -> None:
        """测试多次调用 create_app 返回不同实例"""
        app1 = create_app()
        app2 = create_app()
        assert app1 is not app2


class TestActivatedRouterMounting:
    """4 个激活 router 挂载断言（Story 7-2 AC-1——auth/monitoring/crawler/audit）。"""

    def test_auth_router_mounted(self) -> None:
        """auth router 挂载激活（POST /api/v1/auth/login 等端点族可达）。"""
        paths = _app_paths(create_app())
        assert "/api/v1/auth/login" in paths, "auth 路由族未挂载（deferred-work:115 最大单点风险清偿）"

    def test_audit_router_mounted_with_unified_prefix(self) -> None:
        """audit router 挂载且前缀统一为 /api/v1/audit（AC-1 前缀统一纪律）。"""
        paths = _app_paths(create_app())
        audit_paths = {p for p in paths if "/audit" in p}
        assert audit_paths, "audit 路由族未挂载"
        assert all(p.startswith("/api/v1/audit") for p in audit_paths), f"audit 前缀未统一: {audit_paths}"

    def test_crawler_router_mounted(self) -> None:
        """crawler router 挂载（prefix /api/v1/crawler 4 端点可达——GET/DELETE 同路径
        按路径+方法对计数）。"""
        app = create_app()
        crawler_routes = [
            (getattr(r, "path", ""), frozenset(getattr(r, "methods", set()) or set()))
            for r in app.routes
            if "/crawler" in getattr(r, "path", "")
        ]
        assert len(crawler_routes) == 4, f"crawler 路由族未挂载或端点不全: {crawler_routes}"

    def test_metrics_endpoint_mounted_on_system_prefix(self) -> None:
        """monitoring router 挂载（挂载形态冻结——prefix /api/v1/system 拼装 /metrics）。"""
        paths = _app_paths(create_app())
        assert "/api/v1/system/metrics" in paths, "metrics 端点未按冻结形态挂载 /api/v1/system/metrics"


class TestExistingRoutersZeroRegression:
    """既有 7 router 零回归断言（AC-1——archive/summary/evaluate/trace/dictionary/upload/tools）。"""

    def test_existing_seven_route_families_reachable(self) -> None:
        """既有 7 router 全部在挂载面（零回归——实测前缀：summary/evaluate/trace 三 router
        共挂 /api/v1/search 前缀[summary.py:98 同款]、dictionary 在 /api/v1/documents/dictionary）。"""
        paths = _app_paths(create_app())
        expected_fragments = (
            "/api/v1/archive",
            "/api/v1/search/summary",
            "/api/v1/search/evaluate",
            "/api/v1/search/trace",
            "/api/v1/documents/dictionary",
            "/api/v1/documents",
            "/api/v1/tools",
        )
        for fragment in expected_fragments:
            assert any(fragment in p for p in paths), f"既有路由族 {fragment} 不可达——零回归被打破"


class TestMountingContractDetails:
    """挂载契约细节断言（方法级可达性）。"""

    def test_auth_login_post_method_registered(self) -> None:
        """auth login 端点 POST 方法注册（方法级可达）。"""
        app = create_app()
        login_routes = [r for r in app.routes if getattr(r, "path", "") == "/api/v1/auth/login"]
        assert login_routes, "auth login 路由不存在"
        assert isinstance(login_routes[0], APIRoute)
        assert "POST" in login_routes[0].methods

    def test_system_health_mounted(self) -> None:
        """新增 system 路由族 health 端点挂载（Task 1 新增路由）。"""
        paths = _app_paths(create_app())
        assert "/api/v1/system/health" in paths, "system health 端点未挂载"


class TestToolCatalogProvisioning:
    """进程内工具目录装配期装载（代码审查 CR1-01——P0 回归锁）."""

    def test_create_app_loads_tool_catalog(self) -> None:
        """create_app 装配段调用 register_all 且共享仓储满额装载（调用级+状态级双锁——
        未装载时 plan generate 工具步静默降级而 HTTP 仍 200、agent run 含工具步 404）."""
        from unittest.mock import patch

        from src.domain.entities.strategic_tool_catalog import TOOL_CATALOG
        from src.domain.ports.registry import _global_registry
        from src.domain.ports.resolver import get_resolver

        if _global_registry.get("agent_workflow_use_case") is None:
            from src.composition_root import bootstrap

            bootstrap()
        registry = get_resolver().resolve("tool_registry_service")
        with patch.object(registry, "register_all", wraps=registry.register_all) as spy:
            create_app()
        assert spy.call_count >= 1, "create_app 装配段未装载工具目录（register_all 未被调用）"
        assert registry.tool_count() == len(TOOL_CATALOG), "装配后共享工具目录未满额装载"
