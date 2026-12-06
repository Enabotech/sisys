"""Story 7-3 — Redis 令牌桶限流器单元测试（fakeredis + Lua 执行，时钟注入）。

覆盖：新桶连续 acquire 恰放行「容量」次；拒绝时 retry_after_seconds 按 AC-4 定义式取值且 ≥ 1；
放行时 remaining 逐次递减、拒绝时为 0；limit 等于容量；reset_at 为 ISO 8601 UTC、拒绝时等于桶回满时刻；
跨请求读回一致；浮点边界（每 49 秒 1 令牌 / 每分钟 1 令牌前推 20 秒 retry_after 恰为 40）；
存储精度（时间戳按 %.17g 保存往返无损；带微秒基准前推 49 秒恰放行 1 次）。

算法口径：以整数微秒域计算——令牌按整补充、不足一个令牌的时间余量留在时间戳里，
二进制浮点误差不进入判定；时间戳字段以秒为单位、%.17g 格式保存与读回。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import fakeredis.aioredis
import pytest

from src.domain.value_objects.rate_limit_policy import TokenBucketPolicy
from src.infrastructure.storage.redis.key_builder import build_key
from src.infrastructure.storage.redis.redis_adapter import RedisAdapter

_EPOCH = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
_MICROSECOND_BASELINE = datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=UTC)


class _Clock:
    """可前推 / 回拨的注入时钟."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


@pytest.fixture
async def fake_cache() -> AsyncGenerator[RedisAdapter, None]:
    """场景级 fakeredis 包装的 L1CachePort（Lua 经 lupa 执行）."""
    async with fakeredis.aioredis.FakeRedis(decode_responses=True) as client:
        yield RedisAdapter(client)


def _limiter(cache: RedisAdapter, clock: _Clock) -> Any:
    """以注入时钟构造限流器."""
    from src.infrastructure.security.token_bucket_rate_limiter import RedisTokenBucketRateLimiter

    return RedisTokenBucketRateLimiter(cache=cache, clock=clock)


def _policy(rate_per_second: float, capacity: int) -> TokenBucketPolicy:
    """构造令牌桶策略."""
    return TokenBucketPolicy(refill_tokens_per_second=rate_per_second, capacity=capacity)


async def _drain(limiter: Any, key: str, policy: TokenBucketPolicy) -> list[Any]:
    """连续 acquire 直到拒绝，返回全部结果（拒绝项含在内，多取一次）."""
    results = []
    for _ in range(policy.capacity + 1):
        results.append(await limiter.acquire(key, policy))
    return results


class TestNewBucket:
    """新桶语义：放行次数、余量递减与 limit."""

    async def test_new_bucket_allows_exactly_capacity_times(self, fake_cache: RedisAdapter) -> None:
        """新桶连续 acquire 恰放行「容量」次，其后拒绝."""
        limiter = _limiter(fake_cache, _Clock(_EPOCH))
        policy = _policy(1 / 60, 5)
        results = await _drain(limiter, "bucket:new", policy)
        assert [r.allowed for r in results] == [True] * 5 + [False]
        assert all(r.limit == 5 for r in results)

    async def test_remaining_decrements_on_allow_and_is_zero_on_reject(self, fake_cache: RedisAdapter) -> None:
        """放行时 remaining 逐次递减（判定后余量），拒绝时恒为 0."""
        limiter = _limiter(fake_cache, _Clock(_EPOCH))
        policy = _policy(1 / 60, 5)
        results = await _drain(limiter, "bucket:remaining", policy)
        assert [r.remaining for r in results] == [4, 3, 2, 1, 0, 0]

    async def test_retry_after_is_zero_on_allow(self, fake_cache: RedisAdapter) -> None:
        """放行时 retry_after_seconds 为 0."""
        limiter = _limiter(fake_cache, _Clock(_EPOCH))
        result = await limiter.acquire("bucket:allow", _policy(1 / 60, 5))
        assert result.allowed is True
        assert result.retry_after_seconds == 0


class TestRejection:
    """拒绝语义：retry_after 与 reset_at."""

    @pytest.mark.parametrize(
        ("rate", "capacity", "advance", "expected"),
        [
            (1 / 60, 1, 0, 60),
            (1 / 60, 1, 20, 40),
            (1 / 60, 1, 59.5, 1),
            (10, 200, 0, 1),
            (1 / 49, 5, 0, 49),
            (1 / 49, 5, 48.2, 1),
        ],
    )
    async def test_retry_after_follows_definition_with_floor_one(
        self,
        fake_cache: RedisAdapter,
        rate: float,
        capacity: int,
        advance: float,
        expected: int,
    ) -> None:
        """拒绝时 retry_after_seconds = 到下一个令牌可用所需秒数（向上取整，下限 1）."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(rate, capacity)
        await _drain(limiter, "bucket:retry", policy)
        clock.advance(advance)
        result = await limiter.acquire("bucket:retry", policy)
        assert result.allowed is False
        assert result.retry_after_seconds == expected

    async def test_reset_at_is_iso8601_utc(self, fake_cache: RedisAdapter) -> None:
        """reset_at 为 ISO 8601 UTC 时间串（可被 fromisoformat 解析为 UTC 时刻）."""
        limiter = _limiter(fake_cache, _Clock(_EPOCH))
        result = await limiter.acquire("bucket:reset", _policy(1 / 60, 2))
        parsed = datetime.fromisoformat(result.reset_at)
        assert parsed.tzinfo is not None
        assert parsed.utcoffset() == timedelta(0)

    async def test_reset_at_equals_refill_time_on_rejection(self, fake_cache: RedisAdapter) -> None:
        """拒绝时 reset_at 等于桶回满时刻：容量 2、每分钟 1 令牌、首个令牌于 EPOCH 消耗 → EPOCH + 120 秒."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 60, 2)
        results = await _drain(limiter, "bucket:reset-full", policy)
        assert results[-1].allowed is False
        assert datetime.fromisoformat(results[-1].reset_at) == _EPOCH + timedelta(minutes=2)

        clock.advance(20)
        later = await limiter.acquire("bucket:reset-full", policy)
        assert later.allowed is False
        assert datetime.fromisoformat(later.reset_at) == _EPOCH + timedelta(minutes=2)

    async def test_reset_at_moves_forward_as_tokens_are_consumed(self, fake_cache: RedisAdapter) -> None:
        """每消耗一个令牌，桶回满时刻相应后移一个令牌间隔（容量 3：余 2 → +1 分钟，余 1 → +2 分钟）."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 60, 3)
        first = await limiter.acquire("bucket:reset-move", policy)
        second = await limiter.acquire("bucket:reset-move", policy)
        assert datetime.fromisoformat(first.reset_at) == _EPOCH + timedelta(minutes=1)
        assert datetime.fromisoformat(second.reset_at) == _EPOCH + timedelta(minutes=2)


class TestStateReadback:
    """跨请求读回一致：状态经存储往返."""

    async def test_empty_bucket_refills_after_two_half_advances(self, fake_cache: RedisAdapter) -> None:
        """空桶、每分钟 1 令牌：两次各前推 30 秒后恰可再放行 1 次（余量时间跨请求累积）."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 60, 1)
        assert (await limiter.acquire("bucket:readback", policy)).allowed is True
        clock.advance(30)
        assert (await limiter.acquire("bucket:readback", policy)).allowed is False
        clock.advance(30)
        assert (await limiter.acquire("bucket:readback", policy)).allowed is True
        assert (await limiter.acquire("bucket:readback", policy)).allowed is False

    async def test_sub_token_remainder_is_kept_in_timestamp(self, fake_cache: RedisAdapter) -> None:
        """补充只按整令牌推进时间戳基准，不足一个令牌的余量留在基准里：
        容量 2、每分钟 1 令牌，两次消耗后前推 90 秒放行 1 次（基准推进到 60 秒），
        再前推 20 秒时到下一个令牌恰为 10 秒（若基准被推进到 90 秒，余量丢失，会算成 40）."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 60, 2)
        await limiter.acquire("bucket:remainder", policy)
        await limiter.acquire("bucket:remainder", policy)
        clock.advance(90)
        assert (await limiter.acquire("bucket:remainder", policy)).allowed is True
        clock.advance(20)
        later = await limiter.acquire("bucket:remainder", policy)
        assert later.allowed is False
        assert later.retry_after_seconds == 10


class TestFloatBoundaries:
    """浮点边界：补充量与 retry_after 的取整不得因二进制浮点误差出错."""

    async def test_empty_bucket_admits_exactly_one_after_49_seconds(self, fake_cache: RedisAdapter) -> None:
        """容量 5、每 49 秒 1 令牌：空桶前推 49 秒后恰可再放行 1 次（朴素实现把余量算成 0.999… 而误拒）."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 49, 5)
        await _drain(limiter, "bucket:49", policy)
        clock.advance(49)
        assert (await limiter.acquire("bucket:49", policy)).allowed is True
        assert (await limiter.acquire("bucket:49", policy)).allowed is False

    async def test_retry_after_is_exactly_40_after_20_seconds(self, fake_cache: RedisAdapter) -> None:
        """每分钟 1 令牌的桶前推 20 秒时 retry_after_seconds 恰为 40（朴素 ceil 会算成 41）."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 60, 1)
        await limiter.acquire("bucket:40", policy)
        clock.advance(20)
        result = await limiter.acquire("bucket:40", policy)
        assert result.allowed is False
        assert result.retry_after_seconds == 40


class TestStoragePrecision:
    """存储精度：时间戳按 %.17g 保存，往返无损."""

    async def test_timestamp_round_trips_losslessly(self, fake_cache: RedisAdapter) -> None:
        """一次 acquire 后读回存储中的时间戳字段，等于注入时钟的时间戳（带微秒基准）."""
        clock = _Clock(_MICROSECOND_BASELINE)
        limiter = _limiter(fake_cache, clock)
        await limiter.acquire("bucket:precision", _policy(1 / 60, 5))
        stored = await fake_cache.raw_client.hget("bucket:precision", "ts")
        assert stored is not None
        assert float(stored) == clock.now.timestamp()

    async def test_microsecond_baseline_admits_exactly_one_after_49_seconds(self, fake_cache: RedisAdapter) -> None:
        """带会进位的微秒基准（.123456，整数部分 10 位）：前推 49 秒后恰可再放行 1 次."""
        clock = _Clock(_MICROSECOND_BASELINE)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 49, 5)
        await _drain(limiter, "bucket:baseline", policy)
        clock.advance(49)
        assert (await limiter.acquire("bucket:baseline", policy)).allowed is True
        assert (await limiter.acquire("bucket:baseline", policy)).allowed is False


class TestKeyAndExpiry:
    """键原样使用与过期时间."""

    async def test_bucket_key_is_used_verbatim(self, fake_cache: RedisAdapter) -> None:
        """传入经 build_key 拼装的完整键，Redis 中出现的键与它逐字相等——限流器不改写、不附加前缀."""
        key = build_key("gateway_ratelimit", "user:abc")
        assert key == "sisys:gateway_ratelimit:user:abc"
        await _limiter(fake_cache, _Clock(_EPOCH)).acquire(key, _policy(1 / 60, 5))
        keys = [k async for k in fake_cache.raw_client.scan_iter(match="*")]
        assert keys == [key]
        assert await fake_cache.raw_client.type(key) == "hash"

    @pytest.mark.parametrize(("rate", "capacity", "expected_ttl"), [(2, 30, 16), (1 / 60, 5, 301), (10, 100, 11)])
    async def test_key_expires_after_capacity_over_rate_plus_one_second(
        self,
        fake_cache: RedisAdapter,
        rate: float,
        capacity: int,
        expected_ttl: int,
    ) -> None:
        """过期时间 = ceil(容量 ÷ 补充速率) + 1 秒."""
        key = f"bucket:ttl:{capacity}"
        await _limiter(fake_cache, _Clock(_EPOCH)).acquire(key, _policy(rate, capacity))
        assert await fake_cache.raw_client.ttl(key) == expected_ttl


class TestClockSemantics:
    """时钟前推补充、回拨钳制."""

    async def test_refill_follows_rate_and_is_capped_at_capacity(self, fake_cache: RedisAdapter) -> None:
        """容量 5、每秒 2 令牌：耗尽后前推 1 秒恰补充 2 个；前推很久也只补到容量."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(2, 5)
        await _drain(limiter, "bucket:refill", policy)
        clock.advance(1)
        assert [r.allowed for r in [await limiter.acquire("bucket:refill", policy) for _ in range(3)]] == [True, True, False]
        clock.advance(1000)
        results = await _drain(limiter, "bucket:refill", policy)
        assert [r.allowed for r in results] == [True] * 5 + [False]

    async def test_rollback_neither_refills_nor_moves_timestamp_backwards(self, fake_cache: RedisAdapter) -> None:
        """时钟回拨：补充量为 0、已存时间戳不被改小；拒绝时的 retry_after 以已存时间戳为基准."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        policy = _policy(1 / 60, 3)
        await limiter.acquire("bucket:rollback", policy)
        stored_before = await fake_cache.raw_client.hget("bucket:rollback", "ts")
        assert stored_before is not None, "首次 acquire 后应写入时间戳"
        assert float(stored_before) == _EPOCH.timestamp()

        clock.advance(-30)
        assert (await limiter.acquire("bucket:rollback", policy)).allowed is True
        assert (await limiter.acquire("bucket:rollback", policy)).allowed is True
        rejected = await limiter.acquire("bucket:rollback", policy)
        assert rejected.allowed is False
        assert rejected.retry_after_seconds == 90
        stored_after = await fake_cache.raw_client.hget("bucket:rollback", "ts")
        assert stored_after == stored_before


class TestCapacityCap:
    """同一键被不同策略使用时互不放大."""

    async def test_smaller_policy_never_admits_more_than_its_capacity(self, fake_cache: RedisAdapter) -> None:
        """先以大容量策略写入，再以小容量策略获取：放行数不超过小容量."""
        clock = _Clock(_EPOCH)
        limiter = _limiter(fake_cache, clock)
        key = "bucket:cap"
        assert (await limiter.acquire(key, _policy(1 / 60, 100))).allowed is True
        results = await _drain(limiter, key, _policy(1 / 60, 5))
        assert [r.allowed for r in results] == [True] * 5 + [False]
        assert all(r.limit == 5 for r in results)
