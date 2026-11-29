"""PG 连接预算助手——统计本进程持有的 PostgreSQL 连接数，超水位线时回收被丢弃的引擎。

集成用例多在专属事件循环上新建引擎，用例结束只清 resolver 缓存或直接丢弃，不 dispose；
已关闭循环上的 asyncpg 连接无法协作关闭，池内空闲连接要等分代 GC 才释放。单 worker 的连接数
因此锯齿式累积到 30~40 条，cr.yaml 双进程交叉回归下四个 worker 相加撞破 PostgreSQL 的
max_connections，随机用例报 TooManyConnectionsError。
"""

from __future__ import annotations

import gc
import os

#: 触发回收的连接数水位线。推导前提：cr.yaml 为 2 进程 × 2 worker，PostgreSQL 缺省
#: max_connections=100——四个 worker 同时处于水位线时合计仍留有余量；任一前提变化须重估
PG_CONNECTION_WATERMARK = 14

#: 触发下限的下调容差：读数比当前下限低出该幅度才认定「高基线已结束」
_FLOOR_RELEASE_MARGIN = 3

#: 触发下限：最近一次回收后仍存留的连接数（属于仍被引用的引擎，GC 对其无效）。读数不超过
#: max(水位线, 下限) 时回收必然零收益，故跳过；读数回落后下限随之下调
_reachable_floor = PG_CONNECTION_WATERMARK

_forced_reclaims = 0


def _own_socket_inodes() -> set[str]:
    """列举本进程持有的 socket inode（遍历期间被其他线程关闭的 fd 跳过）。"""
    inodes: set[str] = set()
    for fd in os.listdir("/proc/self/fd"):
        try:
            target = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            continue
        if target.startswith("socket:["):
            inodes.add(target[8:-1])
    return inodes


def count_pg_connections(port: int) -> int:
    """统计本进程持有的、到 ``port`` 的已建立 TCP 连接数。

    读 /proc 完成，不连数据库；非 Linux（无 /proc）返回 0，回收安全网随之不生效。

    Args:
        port: 对端端口

    Returns:
        连接数
    """
    try:
        inodes = _own_socket_inodes()
    except OSError:
        return 0
    remote_port = f":{port:04X}"
    count = 0
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as handle:
                next(handle)  # 表头
                for line in handle:
                    fields = line.split()
                    # 列序：sl local_address rem_address st ... inode；st=01 即 ESTABLISHED
                    if len(fields) > 9 and fields[3] == "01" and fields[2].endswith(remote_port) and fields[9] in inodes:
                        count += 1
        except (OSError, StopIteration):
            continue
    return count


def forced_reclaim_count() -> int:
    """返回本进程迄今执行的强制回收次数（安全网被触发频度的观测面）。"""
    return _forced_reclaims


def reclaim_abandoned_connections(port: int) -> None:
    """本进程持有的 PG 连接数超过触发线时，执行一次完整分代 GC。

    被丢弃的引擎与连接池互为引用环，只能靠完整分代 GC 回收；无条件逐用例回收单次 0.2~0.5 秒
    代价过高，故按压力触发。

    Args:
        port: PostgreSQL 端口
    """
    global _forced_reclaims, _reachable_floor
    count = count_pg_connections(port)
    if count <= max(PG_CONNECTION_WATERMARK, _reachable_floor):
        if count < _reachable_floor - _FLOOR_RELEASE_MARGIN:
            _reachable_floor = count
        return
    gc.collect()
    _forced_reclaims += 1
    _reachable_floor = count_pg_connections(port)
