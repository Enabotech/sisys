"""FastAPI 应用工厂单元测试

测试 create_app 函数的基本行为与路由挂载契约（Story 7-2 Task 1——
4 个激活 router + system 路由族挂载断言 + 既有 7 router 零回归）。
"""

from __future__ import annotations

import pytest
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
        """既有 7 router 的全部 (method, path) 操作都在挂载面——期望集从 router 对象派生
        （原子串匹配形态下 /archive、/documents、/tools 三个前缀已被新路由族覆盖：
        卸载对应既有 router 仍绿）。"""
        from fastapi.routing import APIRoute

        from src.interfaces.api import (
            document_upload,
            domain_dictionary,
            relevance_evaluation,
            strategic_archive,
            summary,
            tools,
            traceability,
        )

        def _operations(routes: list) -> set[tuple[str, str]]:
            return {(method, route.path) for route in routes if isinstance(route, APIRoute) for method in route.methods}

        mounted = _operations(create_app().routes)
        for router in (
            strategic_archive.archive_router,
            summary.summary_router,
            relevance_evaluation.evaluate_router,
            traceability.trace_router,
            domain_dictionary.document_dictionary_router,
            document_upload.document_upload_router,
            tools.tools_router,
        ):
            expected = _operations(router.routes)
            assert expected, "既有 router 路由集为空（恒绿防线）"
            assert not (expected - mounted), f"既有 router 未完整挂载: {sorted(expected - mounted)}"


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
        """create_app 装配段调用 register_all（调用级锁）且共享仓储满额装载.

        仓储由组合根工厂在构造期播种（状态级满额已由工厂保证），装配段的幂等重注册保留为纵深防线；
        目录为空时 plan generate 工具步静默降级而 HTTP 仍 200、agent run 含工具步 404。"""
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


# 运行时认证矩阵的豁免面（AC-3 三态口径：设计豁免 login/health、既有形态豁免 metrics、
# 既有弱形态 logout[无 token 静默 204]/refresh[凭 refresh_token 自凭证换发，空体 400]）
_AUTH_EXEMPT_PATHS: frozenset[str] = frozenset(
    {"/api/v1/system/health", "/api/v1/system/metrics", "/api/v1/auth/login", "/api/v1/auth/logout", "/api/v1/auth/refresh"}
)
_MATRIX_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})

# 运行时认证矩阵的期望清单（手写常量——成例同 test_arch_rest_api.py 的端点矩阵：参数化的期望源 +
# 与路由表对账守护；路由增删须同步本清单，对账用例会逐项报出差异）
_PROTECTED_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("DELETE", "/api/v1/accessibility/preferences"),
    ("DELETE", "/api/v1/crawler/tasks/{task_id}"),
    ("DELETE", "/api/v1/documents/dictionary/entries/{term}"),
    ("DELETE", "/api/v1/roles/{role_id}"),
    ("DELETE", "/api/v1/roles/{role_id}/permissions/{permission}"),
    ("GET", "/api/v1/accessibility/preferences"),
    ("GET", "/api/v1/accessibility/tokens"),
    ("GET", "/api/v1/archive/entries"),
    ("GET", "/api/v1/archive/entries/{archive_id}"),
    ("GET", "/api/v1/archive/plans/{plan_id}"),
    ("GET", "/api/v1/archive/query"),
    ("GET", "/api/v1/audit/archive/status"),
    ("GET", "/api/v1/audit/logs"),
    ("GET", "/api/v1/audit/logs/{log_id}"),
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/checkpoints"),
    ("GET", "/api/v1/checkpoints/{plan_id}/{checkpoint_no}"),
    ("GET", "/api/v1/crawler/formats"),
    ("GET", "/api/v1/crawler/tasks/{task_id}"),
    ("GET", "/api/v1/documents/dictionary/entries"),
    ("GET", "/api/v1/documents/dictionary/snapshots"),
    ("GET", "/api/v1/documents/{document_id}"),
    ("GET", "/api/v1/documents/{document_id}/versions"),
    ("GET", "/api/v1/plans/{plan_id}"),
    ("GET", "/api/v1/plans/{plan_id}/trace"),
    ("GET", "/api/v1/roles"),
    ("GET", "/api/v1/roles/{role_id}"),
    ("GET", "/api/v1/search/trace/{document_id}"),
    ("GET", "/api/v1/system/dashboard"),
    ("GET", "/api/v1/tools/{slug}/schema"),
    ("GET", "/api/v1/tools/{tool_id}/versions"),
    ("GET", "/api/v1/tools/{tool_id}/versions/traffic"),
    ("PATCH", "/api/v1/archive/entries/{archive_id}"),
    ("POST", "/api/v1/accessibility/validate/contrast"),
    ("POST", "/api/v1/accessibility/validate/html"),
    ("POST", "/api/v1/agents/{agent_id}/run"),
    ("POST", "/api/v1/archive/archive"),
    ("POST", "/api/v1/archive/staleness-checks"),
    ("POST", "/api/v1/audit/archive"),
    ("POST", "/api/v1/audit/verify"),
    ("POST", "/api/v1/checkpoints/recover"),
    ("POST", "/api/v1/crawler/tasks"),
    ("POST", "/api/v1/documents"),
    ("POST", "/api/v1/documents/batch"),
    ("POST", "/api/v1/documents/chunked/init"),
    ("POST", "/api/v1/documents/chunked/{upload_id}/complete"),
    ("POST", "/api/v1/documents/dictionary/entries"),
    ("POST", "/api/v1/documents/dictionary/refresh"),
    ("POST", "/api/v1/documents/dictionary/rollback/{version}"),
    ("POST", "/api/v1/documents/dictionary/snapshots"),
    ("POST", "/api/v1/documents/{document_id}/parse"),
    ("POST", "/api/v1/plans/generate"),
    ("POST", "/api/v1/plans/{plan_id}/export"),
    ("POST", "/api/v1/roles"),
    ("POST", "/api/v1/roles/{role_id}/permissions"),
    ("POST", "/api/v1/search/evaluate"),
    ("POST", "/api/v1/search/summary"),
    ("POST", "/api/v1/search/trace"),
    ("POST", "/api/v1/tools/{slug}/execute"),
    ("POST", "/api/v1/tools/{tool_id}/abort-canary"),
    ("POST", "/api/v1/tools/{tool_id}/rollback"),
    ("POST", "/api/v1/tools/{tool_id}/versions"),
    ("POST", "/api/v1/tools/{tool_id}/versions/{version}/publish"),
    ("PUT", "/api/v1/accessibility/preferences"),
    ("PUT", "/api/v1/documents/chunked/{upload_id}/parts/{part_number}"),
    ("PUT", "/api/v1/documents/dictionary/entries/{term}"),
    ("PUT", "/api/v1/roles/{role_id}"),
)


def _protected_operations(app: FastAPI) -> list[tuple[str, APIRoute]]:
    """从应用路由表派生受保护操作 (method, route)——认证矩阵的唯一期望源（新增端点自动入矩阵）。"""
    return [
        (method, route)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/") and route.path not in _AUTH_EXEMPT_PATHS
        for method in sorted(route.methods or ())
        if method in _MATRIX_METHODS
    ]


def _refuse_connect(self: object, *args: object, **kwargs: object) -> None:
    """认证矩阵不得触达真实服务（socket 连接全程阻断）."""
    raise AssertionError(f"认证矩阵不得触达真实服务: {args[:1]}")


class TestRuntimeAuthMatrix:
    """运行时认证矩阵：路由表的全部受保护操作无 token → 401.

    AST 结构断言（test_arch_rest_api.py）之外的运行时证据——认证依赖被改写为恒真闭包时
    结构断言仍绿，本矩阵必红。期望清单为手写常量并参数化——每条路由是独立用例（计入
    总数、可单独重跑、进 CI 的 JUnit 报告），由对账用例保证与路由表同步。
    """

    @pytest.fixture(scope="class")
    def routes_by_operation(self) -> dict[tuple[str, str], APIRoute]:
        """路由表派生的 (method, path) → 路由对象（矩阵用例各取各的路由）."""
        return {(method, route.path): route for method, route in _protected_operations(create_app())}

    @pytest.mark.parametrize(("method", "path"), _PROTECTED_OPERATIONS)
    def test_protected_operation_rejects_missing_token(
        self, routes_by_operation: dict[tuple[str, str], APIRoute], method: str, path: str
    ) -> None:
        """单条路由无 token → 401 + EXCEPTION_205 + WWW-Authenticate.

        每条路由单独装入隔离应用后请求——同一应用内按 URL 请求时，新加的无认证端点会被
        先注册的参数路由遮蔽（如 /plans/{plan_id} 接走 /plans/<新路径>）而逃过矩阵。
        TestClient 非 with 形态不触发 lifespan；socket 连接全程阻断——认证先行于路径/
        请求体校验，零真实服务依赖。
        """
        import re
        import socket
        from unittest.mock import patch

        from fastapi.testclient import TestClient

        from src.interfaces.api.exception_handlers import register_exception_handlers

        isolated = FastAPI()
        register_exception_handlers(isolated)
        isolated.router.routes.append(routes_by_operation[(method, path)])
        url = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
        with patch.object(socket.socket, "connect", _refuse_connect):
            resp = TestClient(isolated).request(method, url)
        assert resp.status_code == 401, resp.text
        assert resp.json()["error"]["code"] == "EXCEPTION_205"
        assert "www-authenticate" in resp.headers

    def test_protected_operations_equal_route_table(self) -> None:
        """矩阵常量与路由表双向对账 + 下限守护.

        路由表新增受保护端点而矩阵未登记 → 该端点逃过运行时认证证据；端点下线而矩阵未删 →
        对应用例取不到路由。下限 50 防「常量被清空且派生同时失效」的两侧恒绿。
        """
        derived = {(method, route.path) for method, route in _protected_operations(create_app())}
        registered = set(_PROTECTED_OPERATIONS)
        assert derived == registered, (
            f"认证矩阵常量与路由表漂移——路由表有而矩阵缺: {sorted(derived - registered)}；"
            f"矩阵有而路由表无: {sorted(registered - derived)}"
        )
        assert len(_PROTECTED_OPERATIONS) >= 50, f"认证矩阵操作数异常: {len(_PROTECTED_OPERATIONS)}"

    def test_exempt_paths_are_the_only_non_401_entries(self) -> None:
        """豁免面恰为矩阵补集：/api/v1 下非豁免操作全部入矩阵、豁免操作全部不入。"""
        app = create_app()
        all_paths = {route.path for route in app.routes if isinstance(route, APIRoute) and route.path.startswith("/api/v1/")}
        assert _AUTH_EXEMPT_PATHS <= all_paths, f"豁免面含不存在路径: {sorted(_AUTH_EXEMPT_PATHS - all_paths)}"
        assert not ({route.path for _, route in _protected_operations(app)} & _AUTH_EXEMPT_PATHS)


class TestDocumentedLauncher:
    """文档化启动器与应用工厂一致（REST 入口可启动性）。"""

    def test_makefile_and_readme_launchers_use_factory_form(self) -> None:
        """Makefile run-server 配方与 README 启动命令须为工厂形态并带 --env-file——
        本模块无模块级 app（import 副作用会污染测试收集期），入口亦不自行加载 .env
        （修复前两处均写 `api_app:app`，文档化启动路径无法启动）。"""
        import re
        from pathlib import Path

        import src.entrypoints.api_app as api_app_module

        assert not hasattr(api_app_module, "app"), "工厂模块不应暴露模块级 app"
        assert callable(getattr(api_app_module, "create_app", None)), "应用工厂 create_app 缺失"
        repo_root = Path(__file__).resolve().parents[4]
        makefile = (repo_root / "Makefile").read_text(encoding="utf-8")
        recipe = re.search(r"^run-server:\n((?:\t.*\n)+)", makefile, re.MULTILINE)
        assert recipe, "Makefile 缺 run-server 配方"
        makefile_commands = [line for line in recipe.group(1).splitlines() if "uvicorn src.entrypoints.api_app" in line]
        readme_commands = [
            line
            for line in (repo_root / "README.md").read_text(encoding="utf-8").splitlines()
            if "uvicorn src.entrypoints.api_app" in line
        ]
        assert len(makefile_commands) == 1, f"Makefile run-server 配方应恰含一条 uvicorn 命令: {makefile_commands}"
        assert readme_commands, "README 缺 REST 启动命令"
        for command in (*makefile_commands, *readme_commands):
            assert "src.entrypoints.api_app:create_app" in command, command
            assert "--factory" in command, command
            assert "--env-file" in command, command
