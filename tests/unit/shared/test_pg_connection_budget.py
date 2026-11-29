"""pg_connection_budget 回收触发逻辑的单元测试。

打桩连接计数与 gc.collect，钉住「按压力触发」的三条判别面：不超水位线不回收、超线回收、
可达基线高于水位线时不逐用例做零回收的全量 GC。

Run with:
    poetry run pytest tests/unit/shared/test_pg_connection_budget.py -v
"""

from __future__ import annotations

import pytest

from tests.utils import pg_connection_budget

_WATERMARK = pg_connection_budget.PG_CONNECTION_WATERMARK


@pytest.fixture
def stubbed_budget(monkeypatch: pytest.MonkeyPatch) -> tuple[list[int], list[int]]:
    """重置模块态并打桩。

    Returns:
        (readings, gc_calls)——readings 依次作为各次连接计数的读数；gc_calls 记录 gc.collect 调用次数。
    """
    readings: list[int] = []
    gc_calls: list[int] = []

    def fake_count(port: int) -> int:
        assert readings, "读数已耗尽：实现读取连接计数的次数多于本用例预期"
        return readings.pop(0)

    monkeypatch.setattr(pg_connection_budget, "count_pg_connections", fake_count)
    monkeypatch.setattr(pg_connection_budget.gc, "collect", lambda: gc_calls.append(1))
    monkeypatch.setattr(pg_connection_budget, "_reachable_floor", _WATERMARK)
    monkeypatch.setattr(pg_connection_budget, "_forced_reclaims", 0)
    return readings, gc_calls


def test_at_or_below_watermark_never_reclaims(stubbed_budget: tuple[list[int], list[int]]) -> None:
    """读数不超过水位线：不回收。"""
    readings, gc_calls = stubbed_budget
    readings.append(_WATERMARK)

    pg_connection_budget.reclaim_abandoned_connections(5432)

    assert gc_calls == []
    assert pg_connection_budget.forced_reclaim_count() == 0


def test_above_watermark_reclaims_once(stubbed_budget: tuple[list[int], list[int]]) -> None:
    """读数超过水位线：回收一次并计数。"""
    readings, gc_calls = stubbed_budget
    readings.extend([_WATERMARK + 1, 8])

    pg_connection_budget.reclaim_abandoned_connections(5432)

    assert gc_calls == [1]
    assert pg_connection_budget.forced_reclaim_count() == 1


def test_reachable_baseline_above_watermark_does_not_thrash(stubbed_budget: tuple[list[int], list[int]]) -> None:
    """回收后仍存留的连接属于仍被引用的引擎：读数不超过该残留量时不再做零回收的全量 GC。

    读数回落（高基线的模块结束）后触发下限随之下调，再次超线照常回收。
    读数序列依次对应：首次超线 18 → 回收后残留 16 → 高基线期间 16/15/16 → 模块结束回落 8 →
    新泄漏超线 15 → 回收后残留 9 → 末次读数 9。
    """
    readings, gc_calls = stubbed_budget
    readings.extend([18, 16, 16, 15, 16, 8, 15, 9, 9])

    for _ in range(7):
        pg_connection_budget.reclaim_abandoned_connections(5432)

    assert gc_calls == [1, 1], "仅在首次超线与回落后再次超线时各回收一次"
    assert pg_connection_budget.forced_reclaim_count() == 2


def test_floor_holds_across_small_dips(stubbed_budget: tuple[list[int], list[int]]) -> None:
    """高基线下的小幅回落（个别用例少持有一两条）不下调触发下限——否则逐用例零回收。"""
    readings, gc_calls = stubbed_budget
    readings.extend([18, 16, 14, 16])

    for _ in range(3):
        pg_connection_budget.reclaim_abandoned_connections(5432)

    assert gc_calls == [1], "回落幅度在下限容差内时不应再次回收"
