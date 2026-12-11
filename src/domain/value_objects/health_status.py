"""领域层健康状态枚举模块

系统与组件的健康结论三值（响应 JSON 的 status 字段同形）。组件与 Agent 条目
运行时只取 healthy / unhealthy——枚举仍是三值，供顶层系统状态复用。
"""

from __future__ import annotations

from enum import Enum


class HealthStatus(str, Enum):
    """健康状态枚举（healthy / degraded / unhealthy）."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
