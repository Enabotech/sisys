"""领域层 nearest-rank 分位数纯函数模块

进程内实时分位数须自算（Prometheus 客户端的 Summary 不在客户端计算分位数、
Histogram 只暴露桶计数）。分位点收敛为闭集 {0.5, 0.95, 0.99}：任意 q 的浮点积
有误差面（如 0.07 × 100 略大于 7，ceil 会多进一位），闭集内与整数精确算术一致。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from src.domain.exceptions import EntityValidationError

#: 允许的分位点闭集
PERCENTILE_QUANTILES: frozenset[float] = frozenset({0.5, 0.95, 0.99})


def percentile(values: Sequence[float], q: float) -> float:
    """计算 nearest-rank 分位数：升序排序后取第 ceil(q × n) 个样本。

    Args:
        values: 样本序列（非空；入参不被改动）
        q: 分位点——须取自闭集 {0.5, 0.95, 0.99}

    Returns:
        第 ceil(q × n) 个样本（下标 ceil(q × n) − 1）

    Raises:
        EntityValidationError: q 不在闭集内或样本为空（EXCEPTION_242）
    """
    if q not in PERCENTILE_QUANTILES:
        raise EntityValidationError(
            message=f"分位点 q 必须取自闭集 {sorted(PERCENTILE_QUANTILES)}: {q!r}",
            context={"field": "q", "q": str(q)},
        )
    if not values:
        raise EntityValidationError(
            message="分位数计算的样本不能为空",
            context={"field": "values", "sample_count": 0},
        )
    ordered = sorted(values)
    return ordered[math.ceil(q * len(ordered)) - 1]
