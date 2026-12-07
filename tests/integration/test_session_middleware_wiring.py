"""SessionMiddleware / ApiGatewayMiddleware 生产接线冒烟（技术债清偿 A 类 + Story 7-3——接线回归防线）

接线前生产全路径无请求 session（outbox/仓储 save 恒走 RuntimeError fallback）；
接线后每请求经 SessionMiddleware 创建 AsyncSession 注入 ContextVar。

真实服务纪律：conftest 会话级 bootstrap 的真实 resolver + 真实 session_factory
（async_sessionmaker 绑 postgres_async_engine）+ TestClient 走完整中间件链
（SessionMiddleware 最内层 / ApiGatewayMiddleware 居中 / ExceptionContextMiddleware 最外层）。

探测路径取豁免路由 ``/api/v1/system/health``（Story 7-3）：豁免规则不走限流存储，
本文件保持不依赖 Redis；``/openapi.json`` 属 ``docs`` 规则（经限流）。

覆盖：
1. 请求过中间件链成功（200——factory 解析 + session 创建/关闭全程正常）
2. 请求后 ContextVar 无泄漏（finally reset 生效）
3. 中间件层序：ExceptionContextMiddleware → ApiGatewayMiddleware → SessionMiddleware（外层优先）
4. 网关接线形态：五键齐备、返回时零解析、getter 首次调用才 resolve、config 即时读环境变量
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.domain.ports.resolver import get_resolver
from src.interfaces.api.exception_handlers import build_domain_error_response


@pytest.fixture
def app() -> Any:
    """真实 create_app 产物（conftest 会话级 bootstrap 已就绪 resolver）."""
    from src.entrypoints.api_app import create_app

    return create_app()


class TestSessionMiddlewareWiring:
    """接线冒烟：请求经中间件链且会话生命周期完整."""

    def test_request_through_middleware_chain_succeeds(self, app: Any) -> None:
        """GET /api/v1/system/health 过完整中间件链——session factory 解析 + 会话
        创建/关闭全程正常（PG 不可达时 sessionmaker 构建在 bootstrap 期，
        此处验证的是请求路径零异常）."""
        client = TestClient(app)
        response = client.get("/api/v1/system/health")
        assert response.status_code == 200, "请求应经 SessionMiddleware 链成功返回"

    def test_session_contextvar_reset_after_request(self, app: Any) -> None:
        """请求结束后 ContextVar session 已 reset（中间件 finally 生效——
        无跨请求会话泄漏；get_session 无会话时抛 RuntimeError）."""
        from src.infrastructure.storage.postgresql.session_context import get_session

        client = TestClient(app)
        client.get("/api/v1/system/health")
        with pytest.raises(RuntimeError):
            get_session()

    def test_middleware_ordering_exception_outermost(self, app: Any) -> None:
        """中间件层序：ExceptionContextMiddleware → ApiGatewayMiddleware → SessionMiddleware.

        Starlette `add_middleware` 为 insert(0)——user_middleware 列表序 =
        外层优先（先出现者更外层）。网关拒绝（含 request_id 的统一错误体）须经
        ExceptionContext 提供的 request_id 渲染、且在会话开启之前判定——
        网关被挂到 Session 内层或 ExceptionContext 外层时本断言必红。
        """
        from src.interfaces.api.middleware.session import SessionMiddleware

        assert any(m.cls is SessionMiddleware for m in app.user_middleware), "SessionMiddleware 应已注册"
        names = [m.cls.__name__ for m in app.user_middleware]
        for outer in ("ExceptionContextMiddleware", "ApiGatewayMiddleware"):
            assert outer in names, f"{outer} 应已注册，实际: {names}"
        assert (
            names.index("ExceptionContextMiddleware") < names.index("ApiGatewayMiddleware") < names.index("SessionMiddleware")
        ), f"层序应为 ExceptionContext → ApiGateway → Session（列表序外层优先），实际: {names}"

    def test_session_factory_resolvable_from_production_resolver(self) -> None:
        """组合根 session_factory（SINGLETON async_sessionmaker）可解析且调用
        返回 AsyncSession——接线 lazy factory 的解析路径实证."""
        from sqlalchemy.ext.asyncio import AsyncSession

        factory = get_resolver().resolve("session_factory")
        session = factory()
        assert isinstance(session, AsyncSession), "factory() 应产出 AsyncSession"


class TestApiGatewayWiring:
    """网关接线形态（Story 7-3）：五键齐备、装配期零解析、getter 惰性解析、config 即时读环境变量."""

    def test_wiring_returns_five_keys_without_resolving(self) -> None:
        """返回五键且构造期不触发 resolve——create_app() 在 bootstrap 之前可调用的前提.

        用「一调用即记一笔并抛错」的哨兵替换 resolver 入口（集成测试不引入替身库），finally 还原——
        resolver 入口是跨用例共享的模块全局名.
        """
        from src.composition_root import api_gateway_wiring
        from src.domain.ports import resolver as resolver_module

        real_get_resolver = resolver_module.get_resolver
        resolved: list[str] = []

        def _sentinel() -> Any:
            resolved.append("resolve")
            raise AssertionError("装配期不得解析端口")

        resolver_module.get_resolver = _sentinel
        try:
            wiring = api_gateway_wiring()
        finally:
            resolver_module.get_resolver = real_get_resolver
        assert resolved == []
        assert resolver_module.get_resolver is real_get_resolver
        assert set(wiring) == {"get_service", "authenticate", "get_metrics", "config", "render_error"}

    def test_wiring_binds_shared_error_builder_and_env_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """render_error 即共享构造函数本身；config 由环境变量即时构造（monkeypatch 后重建即生效）."""
        from src.composition_root import api_gateway_wiring

        monkeypatch.setenv("GATEWAY_HSTS_ENABLED", "true")
        monkeypatch.setenv("GATEWAY_RATE_LIMIT_IP_BURST", "7")
        wiring = api_gateway_wiring()
        assert wiring["render_error"] is build_domain_error_response
        assert wiring["config"].hsts_enabled is True
        assert wiring["config"].ip_burst == 7

    def test_getters_resolve_production_ports_on_call(self) -> None:
        """get_service / get_metrics 调用时才经生产 resolver 解析；authenticate 为共享认证依赖的协程."""
        from src.composition_root import api_gateway_wiring

        wiring = api_gateway_wiring()
        assert wiring["get_service"]() is get_resolver().resolve("api_security_service")
        assert wiring["get_metrics"]() is get_resolver().resolve("exception_metrics")
        assert asyncio.iscoroutinefunction(wiring["authenticate"])
