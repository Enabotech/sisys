"""领域层延迟度量值对象模块

定义操作耗时的滑动窗口规格与分位数快照；仅使用标准库，
不变量违例抛 EntityValidationError（242）。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.exceptions import EntityValidationError


@dataclass(frozen=True)
class LatencyWindow:
    """滑动窗口规格（不可变值对象）

    Attributes:
        window_seconds: 窗口长度（秒）——快照只统计该时长之内记录的样本
        max_samples: 单个操作在窗口内保留的样本上限（超出时丢弃最旧样本）
    """

    window_seconds: int
    max_samples: int

    def __post_init__(self) -> None:
        """校验窗口长度与样本上限均为正，违例抛 EntityValidationError."""
        # 写成 not (x > 0) 而非 x <= 0：NaN 与任一比较都为假，也要被拒
        if not (self.window_seconds > 0):
            raise EntityValidationError(
                message=f"window_seconds must be positive: {self.window_seconds!r}",
                context={"entity": "LatencyWindow", "field": "window_seconds"},
            )
        if not (self.max_samples > 0):
            raise EntityValidationError(
                message=f"max_samples must be positive: {self.max_samples!r}",
                context={"entity": "LatencyWindow", "field": "max_samples"},
            )


@dataclass(frozen=True)
class LatencySnapshot:
    """一次分位数读取的快照（不可变值对象）

    Attributes:
        operation: 操作名
        sample_count: 窗口内的样本数
        p50_ms: P50 延迟（毫秒）——无样本时为 None
        p95_ms: P95 延迟（毫秒）——无样本时为 None
        p99_ms: P99 延迟（毫秒）——无样本时为 None
        max_ms: 最大延迟（毫秒）——无样本时为 None
        window_seconds: 窗口长度（秒）
    """

    operation: str
    sample_count: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None
    window_seconds: int

    def __post_init__(self) -> None:
        """校验样本数非负与四分位数的空态一致性，违例抛 EntityValidationError."""
        if self.sample_count < 0:
            raise EntityValidationError(
                message=f"sample_count must be non-negative: {self.sample_count!r}",
                context={"entity": "LatencySnapshot", "field": "sample_count"},
            )
        percentiles = (("p50_ms", self.p50_ms), ("p95_ms", self.p95_ms), ("p99_ms", self.p99_ms), ("max_ms", self.max_ms))
        if self.sample_count == 0:
            for field_name, value in percentiles:
                if value is not None:
                    raise EntityValidationError(
                        message=f"{field_name} must be None when sample_count is 0",
                        context={"entity": "LatencySnapshot", "field": field_name},
                    )
        else:
            for field_name, value in percentiles:
                if value is None:
                    raise EntityValidationError(
                        message=f"{field_name} must not be None when sample_count is {self.sample_count}",
                        context={"entity": "LatencySnapshot", "field": field_name},
                    )
