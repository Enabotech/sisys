"""Story 7-6 真实服务集成测试——契约门禁端到端有效性、耗时预算与并发契约一致性（AC-3 / AC-7 / AC-9）。

在真实 PostgreSQL + Redis + 进程内真实 ``create_app()`` 上验证：Alembic 全链往返（复用 Task 10 临时库工厂与
版本读取函数——pytest fixture 对 ``tests/integration/`` 不可见，且禁止新增第三个 ``_`` 前缀辅助模块）、认证层全部
非排除操作的契约通过、50 路并发（各用例独立 ``fresh_peer()`` 经单 portal 线程安全并发）访问认证态只读端点
100% 返回声明状态码且零 5xx、契约套件子进程墙钟耗时 < 300s × ``SISYS_TEST_PARALLELISM``。

禁用 ``unittest.mock``；服务不可达或无 ``CREATEDB`` 权限时动态 ``pytest.skip``（7-5 先例）；文件级
``xdist_group``。

Run with:
    poetry run pytest tests/integration/test_integration_api_contract.py -v
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from tests.contracts._schemathesis_runtime import (
    AUTHENTICATED_OPERATION_IDS,
    OPERATION_MAX_EXAMPLES,
    STATEFUL_EXCLUDED_OPERATIONS,
    alembic_command,
    call_with_token,
    clear_rate_limit_keys,
    contract_runtime,
    create_temp_database,
    drop_temp_database,
    exclude_operations,
    fresh_peer,
    issue_admin_token,
    operation_by_id,
    operation_id_of,
    run_examples,
    schema_operation_ids,
    service_reachable,
)
from tests.contracts.test_database_contract_alembic import _alembic_version, _migration_tables

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RUNTIME_FILES = (
    "tests/contracts/test_api_contract_openapi_runtime.py",
    "tests/contracts/test_api_contract_openapi_runtime_auth.py",
)
_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))
#: 套件墙钟预算：300s × 并行回归因子（CI 双 pytest 进程交叉回归时 ``SISYS_TEST_PARALLELISM=2``）
_SUITE_BUDGET_SECONDS = 300.0 * _PARALLELISM
_CONCURRENCY = 50
_PEER_HEADER = "x-contract-peer"
_EXPECTED_HEAD = "022"
_MEMORY_TABLES = frozenset({"memory_metadata", "memory_change_history", "memory_group_members"})

#: 50 路并发访问的认证态只读端点（空临时库上 100% 确定性 200；全部在静态规范声明 200）
_CONCURRENT_READS: tuple[str, ...] = (
    "/api/v1/auth/me",
    "/api/v1/roles",
    "/api/v1/audit/logs",
    "/api/v1/documents/dictionary/snapshots",
    "/api/v1/system/health",
)

pytestmark = [
    pytest.mark.xdist_group("api-contract-integration"),
    pytest.mark.integration,
    pytest.mark.redis,
    pytest.mark.database,
]


def _require_services() -> None:
    """真实服务探活（不可达动态跳过）。"""
    if not service_reachable(redis=True, postgres=True):
        pytest.skip("Redis / PostgreSQL 不可达，动态跳过 API 契约集成测试")


class TestAlembicFullChainIntegration:
    """AC-7 / W-13：CI compose 同款真实 PostgreSQL 上的全链往返 ``022 → 空 → 022``。"""

    def test_full_chain_roundtrip_on_real_postgres(self) -> None:
        """临时库 ``upgrade head`` 后版本表为 ``{022}``；``downgrade base`` 后零业务表；再 ``upgrade head`` 幂等。"""
        from sqlalchemy.exc import ProgrammingError

        _require_services()
        try:
            database = create_temp_database("int")
        except ProgrammingError as exc:
            pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限，动态跳过全链往返: {exc}")
        try:
            upgraded = alembic_command(database, "upgrade", "head")
            assert upgraded.returncode == 0, upgraded.stderr
            assert _alembic_version(database) == {_EXPECTED_HEAD}
            assert _MEMORY_TABLES <= _migration_tables(database)

            downgraded = alembic_command(database, "downgrade", "base")
            assert downgraded.returncode == 0, downgraded.stderr
            assert _migration_tables(database) == set()
            assert _alembic_version(database) == set()

            re_upgraded = alembic_command(database, "upgrade", "head")
            assert re_upgraded.returncode == 0, re_upgraded.stderr
            assert _alembic_version(database) == {_EXPECTED_HEAD}
            assert _MEMORY_TABLES <= _migration_tables(database)
        finally:
            drop_temp_database(database)


class TestAuthenticatedContractUnderRealServices:
    """AC-3：真实应用 + 真实 JWT + 真实 PG/Redis 上的认证层契约与 50 路并发一致性。"""

    def test_full_authenticated_layer_contract_passes(self) -> None:
        """全部 54 个非排除操作（56 − 2 慢操作）以确定性 profile 生成用例带管理员令牌调用，契约检查全部通过；
        必然 2xx 基线 14 受保护操作每例 2xx（``logout`` 用一次性专用令牌，不吊销共享令牌）。"""
        from sqlalchemy.exc import ProgrammingError

        from tests.contracts._schemathesis_runtime import MUST_SUCCEED_PROTECTED

        _require_services()
        try:
            with contract_runtime(with_temp_database=True) as runtime:
                schema = exclude_operations(
                    runtime.load_schema(), set(STATEFUL_EXCLUDED_OPERATIONS) | set(OPERATION_MAX_EXAMPLES)
                )
                covered = schema_operation_ids(schema)
                assert covered == AUTHENTICATED_OPERATION_IDS - set(OPERATION_MAX_EXAMPLES)
                assert len(covered) == 54
                shared_token = issue_admin_token()[0]
                statuses: dict[str, list[int]] = {}

                def _runner_factory(operation_id: str) -> Callable[[Any], None]:
                    """按操作构造带令牌的执行器（``logout`` 用一次性专用令牌，不吊销共享令牌）."""
                    token = issue_admin_token()[0] if operation_id == "logout" else shared_token

                    def _runner(case: Any) -> None:
                        response = call_with_token(case, token)
                        statuses.setdefault(operation_id, []).append(response.status_code)

                    return _runner

                for operation_id in sorted(covered):
                    operation = operation_by_id(schema, operation_id)
                    assert operation_id_of(operation) == operation_id
                    run_examples(operation, _runner_factory(operation_id))
                full = runtime.load_schema()
                for slow_id, max_examples in OPERATION_MAX_EXAMPLES.items():
                    run_examples(operation_by_id(full, slow_id), _runner_factory(slow_id), max_examples=max_examples)
                for baseline_id in MUST_SUCCEED_PROTECTED:
                    assert statuses[baseline_id] and all(200 <= code < 300 for code in statuses[baseline_id]), (
                        baseline_id,
                        statuses[baseline_id],
                    )
        except ProgrammingError as exc:
            pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限，动态跳过认证层契约: {exc}")

    def test_fifty_concurrent_authenticated_reads_are_consistent(self) -> None:
        """50 路并发（5 端点 × 10，各用例独立 ``fresh_peer()``）经单 portal 发起认证态只读请求：
        100% 返回声明状态码 200（零 5xx）且 50 个对端 IP 互异（限流按 IP 分桶不被串扰）。"""
        from sqlalchemy.exc import ProgrammingError

        _require_services()
        peers = [fresh_peer() for _ in range(_CONCURRENCY)]
        assert len(set(peers)) == _CONCURRENCY
        try:
            with contract_runtime(with_temp_database=True, peer_header=_PEER_HEADER.encode()) as runtime:
                token = issue_admin_token()[0]
                client = runtime.transport.client
                headers_base = {"Authorization": f"Bearer {token}"}

                def _request(index: int) -> tuple[int, int, str]:
                    path = _CONCURRENT_READS[index % len(_CONCURRENT_READS)]
                    response = client.get(path, headers={**headers_base, _PEER_HEADER: peers[index]})
                    return index, response.status_code, response.text

                started = time.perf_counter()
                with ThreadPoolExecutor(max_workers=_CONCURRENCY) as pool:
                    results = list(pool.map(_request, range(_CONCURRENCY)))
                elapsed = time.perf_counter() - started

                assert len(results) == _CONCURRENCY
                assert {index for index, _code, _text in results} == set(range(_CONCURRENCY))
                failures = [(index, code, text[:200]) for index, code, text in results if code != 200]
                assert failures == [], failures
                assert elapsed < 60.0 * _PARALLELISM, f"50 路并发耗时 {elapsed:.1f}s 超预算"
        except ProgrammingError as exc:
            pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限，动态跳过并发一致性: {exc}")
        finally:
            for peer in peers:
                clear_rate_limit_keys(peer_ip=peer)


class TestContractSuiteBudget:
    """AC-9：全量 Schemathesis 运行态套件墙钟耗时 < 300s × ``SISYS_TEST_PARALLELISM``（子进程单进程口径）。"""

    def test_runtime_suite_wall_clock_within_budget(self) -> None:
        """子进程 ``pytest <两运行态文件> -o addopts= -p no:cacheprovider -n 0``（进程内 ``pytest.main`` 会与外层
        Hypothesis profile / Resolver 快照冲突）退出码 0 且墙钟 < 预算。"""
        _require_services()
        started = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", *_RUNTIME_FILES, "-o", "addopts=", "-p", "no:cacheprovider", "-n", "0", "-q"],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=int(_SUITE_BUDGET_SECONDS * 2),
            check=False,
        )
        elapsed = time.perf_counter() - started
        summary = next((line for line in reversed(proc.stdout.splitlines()) if "passed" in line), proc.stdout[-300:])
        print(f"\n[budget] 子进程摘要: {summary.strip()} | 墙钟 {elapsed:.1f}s / 预算 {_SUITE_BUDGET_SECONDS:.0f}s")
        assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
        assert "skipped" not in summary, f"子进程内出现跳过（CI 须真实执行而非 skip）: {summary}"
        assert elapsed < _SUITE_BUDGET_SECONDS, f"套件墙钟 {elapsed:.1f}s 超预算 {_SUITE_BUDGET_SECONDS:.0f}s"
