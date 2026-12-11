"""nearest-rank 分位数纯函数单元测试（Story 7-4）.

验证 percentile 的位次定义：升序排序后取第 ceil(q × n) 个；分位点闭集 {0.5, 0.95, 0.99} 内的位次与
整数精确算术逐一相等（全量枚举，n ≤ 2048）；空样本与闭集外的分位点抛 EntityValidationError 242。

Run with:
    poetry run pytest tests/unit/domain/services/test_latency_percentiles.py -v
"""

from __future__ import annotations

import random

import pytest

from src.domain.exceptions import EntityValidationError
from src.domain.services.latency_percentiles import PERCENTILE_QUANTILES, percentile

# 分位点闭集的整数精确表示（期望位次的 oracle——与实现的浮点算术相互独立）
_EXACT_RATIOS: dict[float, tuple[int, int]] = {0.5: (1, 2), 0.95: (19, 20), 0.99: (99, 100)}
_MAX_SAMPLES = 2048


def _exact_rank(q: float, n: int) -> int:
    """整数精确算术的 nearest-rank 位次：ceil(q × n)（q 以分数 num/den 表示）."""
    numerator, denominator = _EXACT_RATIOS[q]
    return -((-numerator * n) // denominator)


class TestPercentileClosedSet:
    """分位点闭集常量."""

    def test_closed_set_is_exactly_three_quantiles(self) -> None:
        """闭集恰为 {0.5, 0.95, 0.99}."""
        assert PERCENTILE_QUANTILES == frozenset(_EXACT_RATIOS)


class TestPercentileRank:
    """nearest-rank 位次定义."""

    def test_single_sample(self) -> None:
        """n=1：三个分位点都是唯一样本."""
        for q in sorted(PERCENTILE_QUANTILES):
            assert percentile([123.4], q) == 123.4

    def test_two_samples(self) -> None:
        """n=2：P50 取第 1 个、P95 与 P99 取第 2 个."""
        assert percentile([100.0, 200.0], 0.5) == 100.0
        assert percentile([100.0, 200.0], 0.95) == 200.0
        assert percentile([100.0, 200.0], 0.99) == 200.0

    def test_ten_samples(self) -> None:
        """n=10 的 [100, 200, …, 1000]：P50 == 500、P95 == P99 == 1000."""
        values = [float(millis) for millis in range(100, 1001, 100)]
        assert percentile(values, 0.5) == 500.0
        assert percentile(values, 0.95) == 1000.0
        assert percentile(values, 0.99) == 1000.0

    def test_identical_samples(self) -> None:
        """全等样本：三个分位点都等于该值."""
        assert [percentile([7.5] * 5, q) for q in sorted(PERCENTILE_QUANTILES)] == [7.5, 7.5, 7.5]

    def test_unsorted_input_ranked_after_sorting(self) -> None:
        """入参无序时按升序位次取值（P50 == 300）."""
        assert percentile([900.0, 100.0, 300.0, 500.0], 0.5) == 300.0

    def test_input_sequence_not_mutated(self) -> None:
        """排序不改动入参序列."""
        values = [900.0, 100.0, 300.0]
        percentile(values, 0.99)
        assert values == [900.0, 100.0, 300.0]

    @pytest.mark.parametrize("q", sorted(PERCENTILE_QUANTILES))
    def test_rank_equals_exact_integer_arithmetic_for_all_sample_counts(self, q: float) -> None:
        """闭集内全部 (q, n)（1 ≤ n ≤ 2048）的位次等于整数精确算术结果（全量枚举）.

        样本取乱序的 0..n−1：第 rank 个样本的值恰为 rank − 1。
        """
        rng = random.Random(20261210)
        for count in range(1, _MAX_SAMPLES + 1):
            values = [float(value) for value in range(count)]
            rng.shuffle(values)
            assert percentile(values, q) == float(_exact_rank(q, count) - 1), f"q={q} n={count}"


class TestPercentileValidation:
    """空样本与闭集外分位点."""

    def test_empty_samples_raise(self) -> None:
        """空样本抛 242."""
        with pytest.raises(EntityValidationError, match="样本") as exc_info:
            percentile([], 0.5)
        assert exc_info.value.code == "EXCEPTION_242"

    @pytest.mark.parametrize("q", [1.0, 0.0, 0.07, 0.25, 0.999, -0.5, 1.5])
    def test_quantile_outside_closed_set_raise(self, q: float) -> None:
        """闭集外的分位点抛 242（任意 q 有浮点误差面——收敛为闭集）."""
        with pytest.raises(EntityValidationError, match="分位点") as exc_info:
            percentile([1.0, 2.0, 3.0], q)
        assert exc_info.value.code == "EXCEPTION_242"
