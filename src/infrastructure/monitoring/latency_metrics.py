"""基础设施层滑动窗口延迟度量模块

实现领域层 LatencyMetricsPort：进程内滑动窗口（窗口长度与样本上限由 LatencyWindow 决定）
加 Prometheus 直方图 sisys_operation_duration_seconds{operation}（进程生命周期的累计观测）。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

from prometheus_client import REGISTRY, CollectorRegistry, Histogram

from src.domain.ports.latency_metrics import LatencyMetricsPort, ensure_valid_sample
from src.domain.services.latency_percentiles import percentile
from src.domain.value_objects.latency import LatencySnapshot, LatencyWindow

logger = logging.getLogger(__name__)

HISTOGRAM_NAME: str = "sisys_operation_duration_seconds"
HISTOGRAM_LABEL: str = "operation"
HISTOGRAM_DESCRIPTION: str = "Operation duration in seconds by operation name"
#: 直方图桶——Prometheus 客户端缺省桶（含末位 INF 的 15 元组；有限部分与 OTel semconv 的桶边界逐值相同）
HISTOGRAM_BUCKETS: tuple[float, ...] = Histogram.DEFAULT_BUCKETS

_MILLISECONDS_PER_SECOND = 1000


class SlidingWindowLatencyMetrics(LatencyMetricsPort):
    """滑动窗口延迟度量（LatencyMetricsPort 的进程内实现）

    样本队列的读写由一把锁保护（线程安全）。度量组件自身故障不得影响主链——
    直方图观测失败只记 WARNING；入参校验在故障隔离之外，非法入参仍抛 242。

    Attributes:
        _window: 窗口规格（长度与样本上限）
        _registry: 直方图注册的 Prometheus 注册表（None 即默认 REGISTRY）
        _clock: 时钟（秒——time.monotonic 口径，测试可注入）
        _samples: 操作名 → 按记录时刻升序的 (记录时刻, 耗时) 样本队列
        _histogram: 直方图（首次记录时延迟构造）
    """

    def __init__(
        self,
        window: LatencyWindow,
        *,
        registry: CollectorRegistry | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """初始化度量（纯赋值——直方图在首次记录时才向注册表登记）.

        Args:
            window: 窗口规格
            registry: Prometheus 注册表（未指定即默认 REGISTRY——进程级资源；单测传私有注册表）
            clock: 时钟（返回秒；缺省 time.monotonic）
        """
        self._window = window
        self._registry = registry
        self._clock = clock
        self._lock = threading.Lock()
        self._samples: dict[str, deque[tuple[float, float]]] = {}
        self._histogram: Histogram | None = None

    def record(self, operation: str, duration_seconds: float) -> None:
        """记录一次耗时样本（入窗并观测到直方图）.

        Args:
            operation: 操作名（非空——取 LatencyOperations 常量）
            duration_seconds: 耗时（秒，非负）

        Raises:
            EntityValidationError: operation 为空或 duration_seconds 为负
        """
        ensure_valid_sample(operation, duration_seconds)
        with self._lock:
            # 时钟在锁内读取：样本时刻与入窗顺序一致（窗口逐出依赖 deque 时刻单调）
            samples = self._samples.setdefault(operation, deque())
            samples.append((self._clock(), duration_seconds))
            while len(samples) > self._window.max_samples:
                samples.popleft()
        self._observe(operation, duration_seconds)

    def snapshot(self, operation: str) -> LatencySnapshot:
        """返回窗口内样本的分位数快照（毫秒）；滑出窗口的样本同时被逐出。

        Args:
            operation: 操作名

        Returns:
            窗口内的 p50/p95/p99/max 与窗口规格；无样本时四个分位数为 None
        """
        cutoff = self._clock() - self._window.window_seconds
        with self._lock:
            samples = self._samples.get(operation)
            if samples is None:
                return self._empty_snapshot(operation)
            while samples and samples[0][0] <= cutoff:
                samples.popleft()
            durations = [duration for _, duration in samples]
        if not durations:
            return self._empty_snapshot(operation)
        milliseconds = [duration * _MILLISECONDS_PER_SECOND for duration in durations]
        return LatencySnapshot(
            operation=operation,
            sample_count=len(milliseconds),
            p50_ms=percentile(milliseconds, 0.5),
            p95_ms=percentile(milliseconds, 0.95),
            p99_ms=percentile(milliseconds, 0.99),
            max_ms=max(milliseconds),
            window_seconds=self._window.window_seconds,
        )

    def _empty_snapshot(self, operation: str) -> LatencySnapshot:
        """无样本的空态快照（四个分位数为 None）。"""
        return LatencySnapshot(
            operation=operation,
            sample_count=0,
            p50_ms=None,
            p95_ms=None,
            p99_ms=None,
            max_ms=None,
            window_seconds=self._window.window_seconds,
        )

    def _observe(self, operation: str, duration_seconds: float) -> None:
        """观测到 Prometheus 直方图（度量自身故障只记 WARNING，不外溢到调用方）。"""
        try:
            histogram = self._histogram
            if histogram is None:
                with self._lock:
                    histogram = self._histogram
                    if histogram is None:
                        # 延迟构造在锁内双检：锁外构造时多线程首次并发记录会各自向注册表登记，
                        # 败者抛 Duplicated timeseries 被吞——丢一次观测并记一条误报告警
                        # registry 未指定即 Prometheus 默认 REGISTRY——不能把 None 原样传给 Histogram：
                        # 锁定版客户端对显式 None 的语义是「不注册」，直方图将不出现在指标端点
                        histogram = Histogram(
                            HISTOGRAM_NAME,
                            HISTOGRAM_DESCRIPTION,
                            labelnames=(HISTOGRAM_LABEL,),
                            registry=self._registry if self._registry is not None else REGISTRY,
                            buckets=HISTOGRAM_BUCKETS,
                        )
                        self._histogram = histogram
            histogram.labels(**{HISTOGRAM_LABEL: operation}).observe(duration_seconds)
        except Exception as error:
            logger.warning(
                "延迟直方图观测失败（度量自身故障不影响主链）: operation=%s error=%s: %s",
                operation,
                type(error).__name__,
                error,
            )
