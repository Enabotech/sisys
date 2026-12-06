"""领域层限流器基础端口模块（v1.0.0 — 令牌桶原子「校验并消费」）

限流器只负责一个桶的原子扣减；命名空间、层级前缀与键的拼装是网关服务的职责。
实现类经 Redis 执行 Lua 脚本（单次往返、不可分割），也可替换为其他同类技术的实现（R3）。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.domain.value_objects.api_security_result import RateLimitResult
from src.domain.value_objects.rate_limit_policy import TokenBucketPolicy


@runtime_checkable
class RateLimiterPort(Protocol):
    """令牌桶限流器抽象端口."""

    async def acquire(self, bucket_key: str, policy: TokenBucketPolicy) -> RateLimitResult:
        """从桶中消费一个令牌并返回剩余与重置信息

        Args:
            bucket_key: 完整的存储键——原样使用，不改写、不附加任何前缀
            policy: 该桶的补充速率与容量；同一键被不同策略的调用方使用时互不放大

        Returns:
            allowed、remaining（判定后余量向下取整，拒绝时恒为 0）、limit（容量）、
            reset_at（桶回满时刻，ISO 8601 UTC）、retry_after_seconds（放行时 0）

        Raises:
            Exception: 存储不可达时原异常上抛——由网关服务转为 ServiceUnavailableError
        """
        ...
