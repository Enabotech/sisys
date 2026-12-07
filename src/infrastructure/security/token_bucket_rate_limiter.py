"""基础设施层 Redis 令牌桶限流器（Story 7-3 — RateLimiterPort 实现）

单条 Lua 脚本经 L1CachePort.eval 执行：读状态 → 按流逝时间补充 → 判定 → 扣减 → 写回，一次往返、不可分割。

算法口径（整数微秒域，与「小数令牌」教科书模型等价）：
- 令牌按整补充，不足一个令牌的时间余量留在时间戳里——二进制浮点误差不进入判定
  （容量 5、每 49 秒 1 令牌的空桶前推 49 秒恰放行 1 次；每分钟 1 令牌前推 20 秒 retry_after 恰为 40）
- 补充后余量触及容量时，时间戳对齐到当前时刻、余量丢弃——桶已回满，补充间隔自此重新起算；
  否则静置期的零头会折成下一次补充（容量 3、每分钟 1 令牌的桶静置 200 秒回满后被连取 3 次，
  第 4 次应等满 60 秒，而非 40 秒）
- 时钟以构造参数注入（脚本内的时间由调用方传入）；流逝时间取 max(0, now − last)——回拨不产生负补充，
  已存时间戳不被改小
- 桶状态以 Hash 保存：tokens（整数令牌余量）、ts（上次补充基准时刻，epoch 秒，%.17g 格式——不用 tostring，
  它只保留 14 位有效数字，带微秒的时间戳会丢精度）
- 同一键被不同策略的调用方使用时互不放大：余量以调用方容量封顶、按调用方速率补充
- bucket_key 原样作 Redis 键；命名空间与层级前缀由网关服务拼装
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from src.domain.ports.l1_cache import L1CachePort
from src.domain.ports.rate_limiter import RateLimiterPort
from src.domain.value_objects.api_security_result import RateLimitResult
from src.domain.value_objects.rate_limit_policy import TokenBucketPolicy

Clock = Callable[[], datetime]

_ACQUIRE_SCRIPT = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local interval_us = tonumber(ARGV[2])
local now_us = math.floor(tonumber(ARGV[3]) * 1000000 + 0.5)
local ttl = tonumber(ARGV[4])

local state = redis.call('HMGET', key, 'tokens', 'ts')
local tokens
local last_us
if state[1] and state[2] then
  tokens = tonumber(state[1])
  last_us = math.floor(tonumber(state[2]) * 1000000 + 0.5)
  local elapsed = now_us - last_us
  if elapsed > 0 then
    local added = math.floor(elapsed / interval_us)
    if added > 0 then
      tokens = tokens + added
      last_us = last_us + added * interval_us
      if tokens >= capacity then
        last_us = now_us
      end
    end
  end
else
  tokens = capacity
  last_us = now_us
end
tokens = math.min(capacity, tokens)

local allowed = 0
local retry_after = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  local until_next = interval_us - (now_us - last_us)
  if until_next <= 1000000 then
    retry_after = 1
  else
    retry_after = math.ceil(until_next / 1000000)
  end
end

redis.call('HSET', key, 'tokens', string.format('%d', tokens), 'ts', string.format('%.17g', last_us / 1000000))
redis.call('EXPIRE', key, ttl)
return {allowed, tokens, last_us, retry_after}
"""


def _default_clock() -> datetime:
    """本机 UTC 时钟."""
    return datetime.now(UTC)


class RedisTokenBucketRateLimiter(RateLimiterPort):
    """Redis 令牌桶限流器（RateLimiterPort 实现）

    Attributes:
        _cache: L1 缓存端口——Lua 脚本的执行通道（EVAL）
        _clock: 时钟（可注入，缺省本机 UTC）
    """

    def __init__(self, cache: L1CachePort, clock: Clock | None = None) -> None:
        """初始化限流器.

        Args:
            cache: L1 缓存端口
            clock: 时钟（返回带时区的 datetime）
        """
        self._cache = cache
        self._clock = clock or _default_clock

    async def acquire(self, bucket_key: str, policy: TokenBucketPolicy) -> RateLimitResult:
        """从桶中消费一个令牌并返回剩余与重置信息（单次 Redis 往返）

        Args:
            bucket_key: 完整的存储键——原样使用，不改写、不附加任何前缀
            policy: 该桶的补充速率与容量

        Returns:
            allowed、remaining、limit、reset_at（ISO 8601 UTC）、retry_after_seconds

        Raises:
            Exception: 存储不可达时原异常上抛
        """
        interval_us = max(1, round(1_000_000 / policy.refill_tokens_per_second))
        now_epoch = self._clock().timestamp()
        ttl = math.ceil(policy.capacity / policy.refill_tokens_per_second) + 1
        reply = await self._cache.eval(
            _ACQUIRE_SCRIPT,
            [bucket_key],
            [str(policy.capacity), str(interval_us), repr(now_epoch), str(ttl)],
        )
        allowed, tokens, last_us, retry_after = self._parse_reply(reply)
        reset_epoch = (last_us + (policy.capacity - tokens) * interval_us) / 1_000_000
        return RateLimitResult(
            allowed=allowed,
            remaining=tokens,
            limit=policy.capacity,
            reset_at=datetime.fromtimestamp(reset_epoch, tz=UTC).isoformat(),
            retry_after_seconds=retry_after,
        )

    @staticmethod
    def _parse_reply(reply: Any) -> tuple[bool, int, int, int]:
        """解析脚本回复：(allowed, tokens, last_us, retry_after_seconds) 四个整数."""
        allowed, tokens, last_us, retry_after = reply
        return bool(allowed), int(tokens), int(last_us), int(retry_after)
