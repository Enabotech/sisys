"""接口层 system 路由模块（Story 7-2 Task 1）

提供系统级轻量端点：存活探测 health（认证豁免面——AC-1/AC-3 设计豁免）。
metrics 端点由 monitoring.py 既有 router 承载（挂载形态冻结：include_router
prefix="/api/v1/system" 拼装 /api/v1/system/metrics——本模块不重复实现）。
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1/system", tags=["system"])

_FALLBACK_VERSION = "0.0.0"


def _resolve_package_version() -> str:
    """装配期解析 sisys 包版本（importlib.metadata——R3-5 钦定来源+常量兜底）."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("sisys")
    except PackageNotFoundError:
        return _FALLBACK_VERSION


class SystemHealthResponse(BaseModel):
    """系统存活状态响应.

    Attributes:
        status: 存活状态（ok）
        version: sisys 包版本（装配期解析）
    """

    status: str
    version: str


_HEALTH_RESPONSE = SystemHealthResponse(status="ok", version=_resolve_package_version())


@router.get(
    "/health",
    response_model=SystemHealthResponse,
    summary="系统存活探测",
    description="轻量存活探测（不连真实存储）——设计豁免认证（AC-3 三态口径①）",
    operation_id="getSystemHealth",
)
async def get_system_health() -> SystemHealthResponse:
    """返回存活状态与版本号（轻量零存储 IO）."""
    return _HEALTH_RESPONSE


def create_system_router() -> APIRouter:
    """创建 system 路由（工厂形态对齐存量 create_*_router 先例）.

    Returns:
        APIRouter 实例
    """
    return router
