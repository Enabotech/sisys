"""健康度仪表盘查询用例（Story 7-4）——透传.

REST 与 CLI 的统一消费入口：仪表盘是全局快照（不按租户或计划标识查询），无入参、无守卫，
透传聚合端口并原样返回快照；端口的异常不包装、不吞（查询面零副作用）。

端口版本：(v1.0.0)
"""

from __future__ import annotations

from src.application.ports.health_dashboard import HealthDashboard, HealthDashboardPort


class GetHealthDashboardUseCase:
    """健康度仪表盘查询用例（透传——SINGLETON 无状态）."""

    def __init__(self, *, service: HealthDashboardPort) -> None:
        """聚合端口 keyword-only 注入（组合根 health_dashboard_service 注册名 resolve）."""
        self._service = service

    async def execute(self) -> HealthDashboard:
        """执行健康度仪表盘查询（透传聚合端口）.

        Returns:
            六段齐全的快照（数据源失败只令对应段降级——降级语义归聚合服务承载）.
        """
        return await self._service.build_dashboard()
