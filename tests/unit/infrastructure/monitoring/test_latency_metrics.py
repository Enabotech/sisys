"""滑动窗口延迟度量单元测试（Story 7-4）.

验证 SlidingWindowLatencyMetrics 的记录与分位数读取、窗口滑出、样本上限截断、时钟注入、入参校验（242）、
Prometheus 直方图（桶边界等于 Histogram.DEFAULT_BUCKETS、其有限部分与 OTel semconv 的 14 个边界逐值相等）、
并发线程记录无丢失、直方图延迟构造只发生一次、样本时刻与读钟顺序一致、度量自身故障隔离。

Run with:
    poetry run pytest tests/unit/infrastructure/monitoring/test_latency_metrics.py -v
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from typing import Any

import pytest
from prometheus_client import CollectorRegistry, Histogram

from src.domain.exceptions import EntityValidationError
from src.domain.ports.latency_metrics import LatencyMetricsPort, LatencyOperations
from src.domain.value_objects.latency import LatencyWindow
from src.infrastructure.monitoring import latency_metrics as latency_metrics_module
from src.infrastructure.monitoring.latency_metrics import (
    HISTOGRAM_BUCKETS,
    HISTOGRAM_NAME,
    SlidingWindowLatencyMetrics,
)

# OTel 语义约定 http.server.request.duration 的 ExplicitBucketBoundaries（14 个有限边界）。
# 来源：https://opentelemetry.io/docs/specs/semconv/http/http-metrics/ ——锁定版 opentelemetry-semantic-conventions
# 包不含桶边界常量，对账值在此以字面量镜像
_OTEL_SEMCONV_EXPLICIT_BUCKET_BOUNDARIES: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.075,
    0.1,
    0.25,
    0.5,
    0.75,
    1.0,
    2.5,
    5.0,
    7.5,
    10.0,
)

_HYBRID = LatencyOperations.HYBRID_RETRIEVAL
_LAYERED = LatencyOperations.LAYERED_RETRIEVAL
_WINDOW_SECONDS = 600


class _FakeClock:
    """可推进的测试时钟（秒）."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _metrics(
    *,
    max_samples: int = 2048,
    clock: _FakeClock | None = None,
    registry: CollectorRegistry | None = None,
) -> tuple[SlidingWindowLatencyMetrics, _FakeClock]:
    """以私有注册表与测试时钟构造度量实例（不触碰 Prometheus 默认 REGISTRY）."""
    fake_clock = clock or _FakeClock()
    metrics = SlidingWindowLatencyMetrics(
        LatencyWindow(window_seconds=_WINDOW_SECONDS, max_samples=max_samples),
        registry=registry or CollectorRegistry(),
        clock=fake_clock,
    )
    return metrics, fake_clock


class TestRecordAndSnapshot:
    """记录与分位数读取."""

    def test_snapshot_of_unrecorded_operation_is_empty(self) -> None:
        """从未记录的操作：样本数 0、四分位为 None、窗口规格原值."""
        metrics, _ = _metrics()
        snapshot = metrics.snapshot(_HYBRID)
        assert snapshot.operation == _HYBRID
        assert snapshot.sample_count == 0
        assert (snapshot.p50_ms, snapshot.p95_ms, snapshot.p99_ms, snapshot.max_ms) == (None, None, None, None)
        assert snapshot.window_seconds == _WINDOW_SECONDS

    def test_snapshot_quantiles_take_their_own_ranks(self) -> None:
        """100 个互异样本下四个分位各就各位：p50=50、p95=95、p99=99、max=100（毫秒）."""
        metrics, _ = _metrics()
        for index in range(1, 101):
            metrics.record(_HYBRID, index / 1000)

        snapshot = metrics.snapshot(_HYBRID)
        assert snapshot.sample_count == 100
        assert snapshot.p50_ms == pytest.approx(50.0)
        assert snapshot.p95_ms == pytest.approx(95.0)
        assert snapshot.p99_ms == pytest.approx(99.0)
        assert snapshot.max_ms == pytest.approx(100.0)

    def test_samples_are_tracked_per_operation(self) -> None:
        """两个操作的样本互不混计."""
        metrics, _ = _metrics()
        metrics.record(_HYBRID, 0.1)
        metrics.record(_HYBRID, 0.3)
        metrics.record(_LAYERED, 0.2)
        assert metrics.snapshot(_HYBRID).sample_count == 2
        assert metrics.snapshot(_LAYERED).sample_count == 1

    def test_percentiles_are_reported_in_milliseconds(self) -> None:
        """秒入参、毫秒读出：[0.1, 0.2, 0.3, 0.4] → p50 200、p95 400、p99 400、max 400."""
        metrics, _ = _metrics()
        for duration in (0.1, 0.2, 0.3, 0.4):
            metrics.record(_LAYERED, duration)
        snapshot = metrics.snapshot(_LAYERED)
        assert snapshot.sample_count == 4
        assert (snapshot.p50_ms, snapshot.p95_ms, snapshot.p99_ms, snapshot.max_ms) == (200.0, 400.0, 400.0, 400.0)

    def test_zero_duration_is_a_valid_sample(self) -> None:
        """零耗时是合法样本（非负）."""
        metrics, _ = _metrics()
        metrics.record(_LAYERED, 0.0)
        snapshot = metrics.snapshot(_LAYERED)
        assert snapshot.sample_count == 1 and snapshot.p50_ms == 0.0

    def test_instance_satisfies_port_protocol(self) -> None:
        """实例满足 LatencyMetricsPort（runtime_checkable）."""
        metrics, _ = _metrics()
        assert isinstance(metrics, LatencyMetricsPort)


class TestOperationNames:
    """操作名常量单一真源."""

    def test_operation_literals(self) -> None:
        """两个操作名的字面值（检索写入方与仪表盘读取方共用）."""
        assert LatencyOperations.HYBRID_RETRIEVAL == "retrieval.hybrid"
        assert LatencyOperations.LAYERED_RETRIEVAL == "retrieval.layered"


class TestSlidingWindow:
    """窗口滑出与样本上限."""

    def test_sample_just_inside_window_is_counted(self) -> None:
        """记录后 599.9 秒：样本仍在窗口内."""
        metrics, clock = _metrics()
        metrics.record(_HYBRID, 0.1)
        clock.advance(599.9)
        assert metrics.snapshot(_HYBRID).sample_count == 1

    def test_sample_beyond_window_is_not_counted(self) -> None:
        """记录后满 600 秒：样本滑出窗口，不再计入."""
        metrics, clock = _metrics()
        metrics.record(_HYBRID, 0.1)
        clock.advance(_WINDOW_SECONDS)
        snapshot = metrics.snapshot(_HYBRID)
        assert snapshot.sample_count == 0
        assert snapshot.p50_ms is None

    def test_only_expired_samples_are_dropped(self) -> None:
        """窗口内仅保留未过期的样本（两条中滑出一条）."""
        metrics, clock = _metrics()
        metrics.record(_HYBRID, 0.1)
        clock.advance(300)
        metrics.record(_HYBRID, 0.9)
        clock.advance(350)
        snapshot = metrics.snapshot(_HYBRID)
        assert snapshot.sample_count == 1 and snapshot.max_ms == 900.0

    def test_expired_sample_stays_out_on_later_snapshots(self) -> None:
        """滑出的样本被逐出后再读取仍不计入."""
        metrics, clock = _metrics()
        metrics.record(_HYBRID, 0.1)
        clock.advance(_WINDOW_SECONDS)
        assert metrics.snapshot(_HYBRID).sample_count == 0
        assert metrics.snapshot(_HYBRID).sample_count == 0

    def test_max_samples_truncates_oldest(self) -> None:
        """样本上限 3：记录 5 条后只保留最新 3 条."""
        metrics, _ = _metrics(max_samples=3)
        for duration in (0.1, 0.2, 0.3, 0.4, 0.5):
            metrics.record(_LAYERED, duration)
        snapshot = metrics.snapshot(_LAYERED)
        assert snapshot.sample_count == 3
        assert (snapshot.p50_ms, snapshot.max_ms) == (400.0, 500.0)


class TestInputValidation:
    """入参校验（非法入参抛 242 且不入窗）."""

    def test_negative_duration_raises_and_is_not_recorded(self) -> None:
        """负耗时抛 242，不产生样本."""
        metrics, _ = _metrics()
        with pytest.raises(EntityValidationError, match="duration_seconds") as exc_info:
            metrics.record(_HYBRID, -0.001)
        assert exc_info.value.code == "EXCEPTION_242"
        assert metrics.snapshot(_HYBRID).sample_count == 0

    def test_empty_operation_raises(self) -> None:
        """空操作名抛 242."""
        metrics, _ = _metrics()
        with pytest.raises(EntityValidationError, match="operation") as exc_info:
            metrics.record("", 0.1)
        assert exc_info.value.code == "EXCEPTION_242"

    def test_nan_duration_raises_and_is_not_recorded(self) -> None:
        """NaN 耗时与任何比较都为假——按非负不变量拒绝（242），不产生样本."""
        metrics, _ = _metrics()
        with pytest.raises(EntityValidationError, match="duration_seconds") as exc_info:
            metrics.record(_HYBRID, float("nan"))
        assert exc_info.value.code == "EXCEPTION_242"
        assert metrics.snapshot(_HYBRID).sample_count == 0


class TestHistogram:
    """Prometheus 直方图 sisys_operation_duration_seconds{operation}."""

    def test_buckets_equal_prometheus_default_buckets(self) -> None:
        """直方图桶取 Histogram.DEFAULT_BUCKETS——含末位 INF 的 15 元组."""
        assert len(Histogram.DEFAULT_BUCKETS) == 15
        assert Histogram.DEFAULT_BUCKETS[-1] == float("inf")
        assert HISTOGRAM_BUCKETS == Histogram.DEFAULT_BUCKETS

    def test_finite_buckets_equal_otel_semconv_boundaries(self) -> None:
        """有限边界（去掉末位 INF）与 OTel semconv 的 14 个 ExplicitBucketBoundaries 逐值相等（防两侧演进后静默分叉）."""
        assert Histogram.DEFAULT_BUCKETS[:-1] == _OTEL_SEMCONV_EXPLICIT_BUCKET_BOUNDARIES

    def test_histogram_series_carry_operation_label(self) -> None:
        """记录后 _count/_sum 与按 le 累积的 _bucket 带操作名标签."""
        registry = CollectorRegistry()
        metrics, _ = _metrics(registry=registry)
        metrics.record(_HYBRID, 0.1)
        metrics.record(_HYBRID, 0.3)
        labels = {"operation": _HYBRID}
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_count", labels) == 2.0
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_sum", labels) == pytest.approx(0.4)
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_bucket", {**labels, "le": "0.25"}) == 1.0
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_bucket", {**labels, "le": "0.5"}) == 2.0
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_bucket", {**labels, "le": "+Inf"}) == 2.0

    def test_operations_are_distinct_label_values(self) -> None:
        """不同操作名的直方图序列相互独立."""
        registry = CollectorRegistry()
        metrics, _ = _metrics(registry=registry)
        metrics.record(_HYBRID, 0.1)
        metrics.record(_LAYERED, 0.2)
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_count", {"operation": _HYBRID}) == 1.0
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_count", {"operation": _LAYERED}) == 1.0

    def test_histogram_counts_samples_even_after_window_expiry(self) -> None:
        """直方图是进程生命周期的累计观测——窗口滑出不回退直方图."""
        registry = CollectorRegistry()
        metrics, clock = _metrics(registry=registry)
        metrics.record(_HYBRID, 0.1)
        clock.advance(_WINDOW_SECONDS)
        assert metrics.snapshot(_HYBRID).sample_count == 0
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_count", {"operation": _HYBRID}) == 1.0


class TestConcurrency:
    """线程安全."""

    def test_concurrent_threads_record_without_loss(self) -> None:
        """8 线程各记 250 条：窗口内样本数恰为 2000（无丢失）."""
        metrics, _ = _metrics()
        barrier = threading.Barrier(8)

        def _worker() -> None:
            barrier.wait()
            for _ in range(250):
                metrics.record(_HYBRID, 0.01)

        threads = [threading.Thread(target=_worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert metrics.snapshot(_HYBRID).sample_count == 2000

    def test_snapshot_during_concurrent_recording_never_raises(self) -> None:
        """记录进行中并发读取快照不抛异常."""
        metrics, _ = _metrics()
        stop = threading.Event()
        errors: list[BaseException] = []

        def _writer() -> None:
            try:
                while not stop.is_set():
                    metrics.record(_LAYERED, 0.02)
            except BaseException as error:
                # 写线程的异常带回主线程断言（线程内静默吞错会让本用例恒绿）
                errors.append(error)

        thread = threading.Thread(target=_writer)
        thread.start()
        try:
            for _ in range(200):
                snapshot = metrics.snapshot(_LAYERED)
                assert snapshot.sample_count <= 2048
        finally:
            stop.set()
            thread.join()
        assert not errors, errors

    def test_histogram_is_constructed_once_under_concurrent_first_records(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """直方图的延迟构造在锁内双检：多线程首次并发 record 只构造一次.

        锁外构造时各线程各自向注册表登记、败者抛 Duplicated timeseries 被吞——丢一次观测并记一条误报告警。
        """
        registry = CollectorRegistry()
        constructions: list[int] = []
        real_histogram = latency_metrics_module.Histogram

        def _slow_histogram(*args: Any, **kwargs: Any) -> Histogram:
            constructions.append(1)
            time.sleep(0.005)  # 拉长构造窗口，令并发线程重叠
            return real_histogram(*args, **kwargs)

        monkeypatch.setattr(latency_metrics_module, "Histogram", _slow_histogram)
        metrics, _ = _metrics(registry=registry)
        barrier = threading.Barrier(8)

        def _worker() -> None:
            barrier.wait()
            metrics.record(_HYBRID, 0.01)

        threads = [threading.Thread(target=_worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert sum(constructions) == 1, f"直方图应只构造一次: {sum(constructions)}"
        assert metrics.snapshot(_HYBRID).sample_count == 8
        assert registry.get_sample_value(f"{HISTOGRAM_NAME}_count", {"operation": _HYBRID}) == 8.0

    def test_sample_timestamps_follow_the_clock_call_order(self) -> None:
        """时钟在锁内读取：样本时刻与入窗顺序一致（锁外读钟可令 deque 时刻非单调——窗口逐出依赖单调）.

        构造：首个读到钟的线程在读钟之后让出，直到另一线程完成一次 record（带超时——修复后该线程持锁等待，
        另一线程阻塞在锁上，超时后才轮到它读钟）。两条样本的时刻因此为 0.0 与 1.0：锁内读钟时入窗顺序即
        时刻顺序；锁外读钟时先读钟者后入窗，deque 为 [1.0, 0.0]。以「cutoff 落在两时刻之间」的快照分辨。
        """
        second_recorded = threading.Event()
        state: dict[str, float] = {"now": 50.0}
        sequence = itertools.count()
        sequence_lock = threading.Lock()

        def _clock() -> float:
            with sequence_lock:
                index = next(sequence)
            if index == 0:
                second_recorded.wait(timeout=0.2)
                return 0.0
            if index == 1:
                return 1.0
            return state["now"]

        metrics = SlidingWindowLatencyMetrics(
            LatencyWindow(window_seconds=_WINDOW_SECONDS, max_samples=16),
            registry=CollectorRegistry(),
            clock=_clock,
        )
        barrier = threading.Barrier(2)

        def _worker() -> None:
            barrier.wait()
            metrics.record(_HYBRID, 0.01)
            second_recorded.set()

        threads = [threading.Thread(target=_worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        # cutoff = 600.5 − 600 = 0.5：只逐出时刻 0.0 的样本；时刻非单调时 0.0 排在 1.0 之后而逐不出
        state["now"] = _WINDOW_SECONDS + 0.5
        assert metrics.snapshot(_HYBRID).sample_count == 1


class TestFaultIsolation:
    """度量自身故障不影响主链."""

    def test_histogram_failure_is_swallowed_with_warning(self, caplog: pytest.LogCaptureFixture) -> None:
        """直方图注册冲突（同注册表二次构造抛 Duplicated timeseries）：record 不中断、样本入窗、记一条 WARNING."""
        registry = CollectorRegistry()
        metrics, _ = _metrics(registry=registry)
        metrics.record(_HYBRID, 0.1)
        duplicate, _ = _metrics(registry=registry)
        with caplog.at_level(logging.WARNING, logger="src.infrastructure.monitoring.latency_metrics"):
            duplicate.record(_LAYERED, 0.2)
        assert duplicate.snapshot(_LAYERED).sample_count == 1
        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 1, [record.getMessage() for record in warnings]
        assert _LAYERED in warnings[0].getMessage()

    def test_invalid_input_still_raises_when_histogram_is_broken(self) -> None:
        """入参校验在故障隔离的 try 之外：直方图不可用时非法入参仍抛 242."""
        registry = CollectorRegistry()
        metrics, _ = _metrics(registry=registry)
        metrics.record(_HYBRID, 0.1)
        duplicate, _ = _metrics(registry=registry)
        with pytest.raises(EntityValidationError):
            duplicate.record("", 0.2)
        with pytest.raises(EntityValidationError):
            duplicate.record(_LAYERED, -1.0)


class TestDefaultRegistryWiring:
    """未指定注册表时的默认 REGISTRY 接线.

    锁定版 prometheus_client 的 ``Histogram.__init__`` 缺省形参即默认 REGISTRY，而显式传 ``registry=None``
    的语义是「不注册」——工厂不传 registry 时直方图必须落到默认 REGISTRY 才会出现在指标端点
    （集成真实链 ``/api/v1/system/metrics`` 的端到端证据由集成测试承载，本处锁定映射本身）。
    """

    def test_histogram_goes_to_default_registry_when_unspecified(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """registry 未指定：直方图序列出现在模块级默认 REGISTRY（不触碰进程真实的默认注册表）."""
        from src.infrastructure.monitoring import latency_metrics as latency_metrics_module

        default_registry = CollectorRegistry()
        monkeypatch.setattr(latency_metrics_module, "REGISTRY", default_registry)
        metrics = SlidingWindowLatencyMetrics(LatencyWindow(window_seconds=_WINDOW_SECONDS, max_samples=16))

        metrics.record(_HYBRID, 0.1)

        labels = {"operation": _HYBRID}
        assert default_registry.get_sample_value(f"{HISTOGRAM_NAME}_count", labels) == 1.0
        assert default_registry.get_sample_value(f"{HISTOGRAM_NAME}_bucket", {**labels, "le": "+Inf"}) == 1.0
