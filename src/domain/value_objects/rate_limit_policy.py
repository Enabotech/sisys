"""领域层令牌桶策略值对象模块

限流器以它描述一个桶的补充速率与容量；仅使用标准库。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.exceptions import EntityValidationError


@dataclass(frozen=True)
class TokenBucketPolicy:
    """令牌桶策略（不可变值对象）

    Attributes:
        refill_tokens_per_second: 每秒补充的令牌数（可为分数）
        capacity: 桶容量——突发上限
    """

    refill_tokens_per_second: float
    capacity: int

    def __post_init__(self) -> None:
        """校验补充速率与容量均为正，违例抛 EntityValidationError."""
        # 写成 not (x > 0) 而非 x <= 0：NaN 与任一比较都为假，也要被拒
        if not (self.refill_tokens_per_second > 0):
            raise EntityValidationError(
                message=f"refill_tokens_per_second must be positive: {self.refill_tokens_per_second!r}",
                context={"entity": "TokenBucketPolicy", "field": "refill_tokens_per_second"},
            )
        if not (self.capacity > 0):
            raise EntityValidationError(
                message=f"capacity must be positive: {self.capacity!r}",
                context={"entity": "TokenBucketPolicy", "field": "capacity"},
            )
