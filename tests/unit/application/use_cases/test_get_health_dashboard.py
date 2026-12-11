"""健康度仪表盘查询用例单测（Story 7-4——Task 6E）。

用例是 REST 与 CLI 的统一消费入口：无入参、无守卫，透传聚合端口并原样返回快照。

Run with:
    poetry run pytest tests/unit/application/use_cases/test_get_health_dashboard.py -v
"""

from __future__ import annotations

import inspect
from unittest.mock import AsyncMock

from src.application.ports.health_dashboard import HealthDashboardPort
from src.application.use_cases.get_health_dashboard import GetHealthDashboardUseCase


class TestGetHealthDashboardUseCase:
    """透传用例."""

    async def test_execute_returns_the_dashboard_built_by_the_port(self) -> None:
        """execute() 原样返回端口构建的快照（同一对象，恰调用一次、无入参）."""
        dashboard = object()
        service = AsyncMock(spec=HealthDashboardPort)
        service.build_dashboard.return_value = dashboard
        use_case = GetHealthDashboardUseCase(service=service)

        assert await use_case.execute() is dashboard

        service.build_dashboard.assert_awaited_once_with()

    async def test_port_failures_propagate_unchanged(self) -> None:
        """端口抛出的异常原样上抛（用例不包装、不吞）."""
        error = RuntimeError("port failed")
        service = AsyncMock(spec=HealthDashboardPort)
        service.build_dashboard.side_effect = error
        use_case = GetHealthDashboardUseCase(service=service)

        try:
            await use_case.execute()
        except RuntimeError as raised:
            assert raised is error
        else:
            raise AssertionError("端口异常应原样上抛")

    def test_dependency_is_keyword_only(self) -> None:
        """依赖 keyword-only 注入（与 6-8 的 GetExecutiveViewUseCase 同形）."""
        parameters = inspect.signature(GetHealthDashboardUseCase.__init__).parameters
        assert list(parameters) == ["self", "service"]
        assert parameters["service"].kind is inspect.Parameter.KEYWORD_ONLY

    def test_execute_takes_no_arguments(self) -> None:
        """execute 无入参（仪表盘是全局快照——不按租户或计划标识查询）."""
        parameters = inspect.signature(GetHealthDashboardUseCase.execute).parameters
        assert list(parameters) == ["self"]
