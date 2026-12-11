"""基础设施层延迟度量工厂模块

latency_metrics 端口的注册工厂住本模块（组合根零私有函数纪律）。
直方图注册到 Prometheus 默认 REGISTRY——进程级资源，不应随 resolver 的 SINGLETON
缓存驱逐而丢弃：本工厂以模块级实例缓存对齐两个生命周期（build_metrics_port 同款）。
"""

from __future__ import annotations

from typing import Any

from src.domain.value_objects.latency import LatencyWindow
from src.infrastructure.monitoring.latency_metrics import SlidingWindowLatencyMetrics

#: 仪表盘读取的滑动窗口规格：10 分钟、至多 2048 个样本
DASHBOARD_LATENCY_WINDOW: LatencyWindow = LatencyWindow(window_seconds=600, max_samples=2048)

_latency_metrics_instance: SlidingWindowLatencyMetrics | None = None


def build_latency_metrics(resolver: Any) -> SlidingWindowLatencyMetrics:
    """latency_metrics 端口注册工厂（进程级单例——重复构建返回同一实例）.

    Args:
        resolver: 端口解析器（spec.impl(resolver=self) 约定形参——本工厂不消费端口）

    Returns:
        绑定 Prometheus 默认 REGISTRY 的滑动窗口延迟度量
    """
    global _latency_metrics_instance
    if _latency_metrics_instance is None:
        _latency_metrics_instance = SlidingWindowLatencyMetrics(DASHBOARD_LATENCY_WINDOW)
    return _latency_metrics_instance
