"""resolver SCOPED 缓存的用例间卫生（7-2-DF16 回归锁）.

进程内新建事件循环跑协程的用例，在循环关闭后 SCOPED 桶里的实例仍持有绑定该循环的连接；同 worker
后续只清单例缓存的用例会解析到死连接（Event loop is closed——四目录全量回归下的顺序依赖型失败）。
全仓函数级 autouse 夹具 reset_test_environment 在每个用例后清空 SCOPED 桶，令残留不跨用例。
"""

from __future__ import annotations

import pytest

from src.domain.ports.resolver import get_resolver, resolve
from src.entrypoints.main_cli import _ensure_bootstrapped

# 两用例须在同 worker 按序执行（污染者→受害者）
pytestmark = pytest.mark.xdist_group("resolver-scoped-cache-hygiene")


def test_polluter_leaves_a_scoped_instance_behind() -> None:
    """污染者：在用例内解析 SCOPED 端口且自身不清缓存（对应进程内自管循环、只清单例缓存的用例）."""
    _ensure_bootstrapped()
    resolve("tool_registry_service")

    assert get_resolver()._scoped_context, "前置：本用例内 SCOPED 桶应留有实例"


def test_victim_starts_with_an_empty_scoped_bucket() -> None:
    """受害者：下一用例开始时 SCOPED 桶为空——本用例解析到的是新建实例，而非上一用例留下的实例."""
    assert get_resolver()._scoped_context == {}, (
        "上一用例留在 SCOPED 桶的实例跨用例存活——其中绑定已关闭循环的连接会让本用例解析到死实例"
    )
    assert resolve("tool_registry_service") is resolve("tool_registry_service")
