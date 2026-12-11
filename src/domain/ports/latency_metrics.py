"""领域层延迟度量基础端口模块

操作耗时样本的记录与分位数读取。写入方（检索入口）与读取方（健康度仪表盘）
共用操作名常量；实现类以进程内滑动窗口承载，也可替换为其他同类技术的实现。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.latency import LatencySnapshot


class LatencyOperations:
    """操作名常量（单一真源——延迟样本的写入方与读取方共用）."""

    HYBRID_RETRIEVAL: str = "retrieval.hybrid"
    LAYERED_RETRIEVAL: str = "retrieval.layered"


def ensure_valid_sample(operation: str, duration_seconds: float) -> None:
    """校验一次耗时样本的入参，违例抛 EntityValidationError（EXCEPTION_242）。

    实现类的入参校验统一调用本函数，并置于度量自身故障的隔离之外——非法入参不得被吞。

    Args:
        operation: 操作名（非空）
        duration_seconds: 耗时（秒，非负）

    Raises:
        EntityValidationError: operation 为空或 duration_seconds 为负
    """
    if not operation:
        raise EntityValidationError(
            message="operation must not be empty",
            context={"entity": "LatencySample", "field": "operation"},
        )
    # 写成 not (x >= 0) 而非 x < 0：NaN 与任一比较都为假，也要被拒
    if not (duration_seconds >= 0):
        raise EntityValidationError(
            message=f"duration_seconds must be non-negative: {duration_seconds!r}",
            context={"entity": "LatencySample", "field": "duration_seconds"},
        )


@runtime_checkable
class LatencyMetricsPort(Protocol):
    """操作耗时度量抽象端口."""

    def record(self, operation: str, duration_seconds: float) -> None:
        """同步记录一次耗时样本（线程安全）.

        Args:
            operation: 操作名（非空——取 LatencyOperations 常量）
            duration_seconds: 耗时（秒，非负）

        Raises:
            EntityValidationError: operation 为空或 duration_seconds 为负
        """
        ...

    def snapshot(self, operation: str) -> LatencySnapshot:
        """返回窗口内样本的分位数快照（毫秒）.

        Args:
            operation: 操作名

        Returns:
            窗口内的 p50/p95/p99/max 与窗口规格；无样本时四个分位数为 None
        """
        ...
