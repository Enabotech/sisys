"""system 命令组单元测试（Story 7-4——Task 8A/8B）。

覆盖面：
- ``system health``：``table`` 与 ``pretty`` 输出六组件行（首列为组件名）；``json`` 载荷为快照的 ``components`` 段
  且可被响应模型的该字段反向校验
- ``system monitor``：三种格式各退出 0；``json`` 是完整快照——与 HTTP 面**解析后深度相等**（响应模型的
  ``model_dump(mode="json")``）；``table`` 与 ``pretty`` 输出扁平摘要行（12 个冻结键）
- 摘要取值：降级段与空子源取 ``None``（不冒充 0）；降级段与不健康组件以逗号分隔字符串给出，空列表占位 ``-``
  （表格格式化器会剪掉空串值的分隔符——行上只剩键名）；``agents_failed`` 给出「存在 failed Agent」规则的输入
- 7-1 短路契约：``--dry-run`` 声明消费 ``health_dashboard_use_case``、``--mock`` 带 ``"mock": true``，
  二者 stub 解析器零调用；``--format`` 非法值退出码 2；查询命令退出码恒 0；领域异常向上传播

替身：计数型 stub resolve（``test_cli_framework.py`` 同款）+ 返回真实 DTO 快照的用例替身。

Run with:
    poetry run pytest tests/unit/interfaces/cli/test_system_commands.py -v
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from src.application.ports.health_dashboard import (
    AgentsSection,
    CacheSection,
    ComponentsSection,
    EventsSection,
    ExceptionCounts,
    HealthDashboard,
    LatencySection,
    LatencyStat,
    OutboxBacklog,
    TokenUsageSection,
)
from src.domain.exceptions import StorageError
from src.domain.value_objects.component_health import ComponentProbeResult
from src.domain.value_objects.health_status import HealthStatus
from src.domain.value_objects.token_usage import TokenUsageTotals
from src.interfaces.cli.commands.system_commands import build_app as build_system_app

runner = CliRunner()

_NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
_COMPONENT_NAMES = ("postgresql", "redis", "qdrant", "minio", "neo4j", "rabbitmq")
_PORT_NAME = "health_dashboard_use_case"
_SUMMARY_KEYS = (
    "status",
    "generated_at",
    "build_degraded",
    "degraded_sections",
    "unhealthy_components",
    "active_sessions",
    "agents_failed",
    "today_total_tokens",
    "today_cost_cny",
    "outbox_pending",
    "outbox_oldest_pending_age_seconds",
    "dead_letters_pending",
)


def _component(name: str, *, status: HealthStatus = HealthStatus.HEALTHY) -> ComponentProbeResult:
    """组件探测结果（失败条目的耗时为 None、失败类别为 timeout）."""
    healthy = status is HealthStatus.HEALTHY
    return ComponentProbeResult(
        name=name,
        critical=name in {"postgresql", "redis", "rabbitmq"},
        status=status,
        latency_ms=1.5 if healthy else None,
        detail=None if healthy else "timeout",
    )


def _stat(operation: str, *, within: bool | None = True) -> LatencyStat:
    """延迟统计条目（within=None 表示零样本空态——四个分位数同為 None）."""
    p95 = None if within is None else (700.0 if within is True else 900.0)
    return LatencyStat(
        operation=operation,
        sample_count=0 if within is None else 25,
        p50_ms=p95,
        p95_ms=p95,
        p99_ms=p95,
        max_ms=p95,
        window_seconds=600,
        target_p95_ms=800.0,
        within_target=within,
    )


def _snapshot(*, degraded: bool = False) -> HealthDashboard:
    """快照样本（degraded=True 时 agents 段与发件箱子源降级、一个关键组件不健康）."""
    components = tuple(_component(name) for name in _COMPONENT_NAMES[:-1]) + (
        _component("rabbitmq", status=HealthStatus.UNHEALTHY if degraded else HealthStatus.HEALTHY),
    )
    agents = (
        AgentsSection(
            items=(),
            active_sessions=0,
            failed_count=0,
            max_sessions=10,
            available=False,
            degraded=True,
            error_code="EXCEPTION_103",
        )
        if degraded
        else AgentsSection(items=(), active_sessions=2, failed_count=0, max_sessions=10, available=True)
    )
    events = EventsSection(
        outbox=None if degraded else OutboxBacklog(counts_by_status={"pending": 127}, oldest_pending_age_seconds=4321.5),
        dead_letters_pending=3,
        exceptions=ExceptionCounts(total=0, server_errors=0, by_code={}),
        available=True,
        degraded=degraded,
        error_code="EXCEPTION_103" if degraded else None,
    )
    return HealthDashboard(
        generated_at=_NOW,
        status=HealthStatus.UNHEALTHY if degraded else HealthStatus.DEGRADED,
        build_degraded=degraded,
        components=ComponentsSection(items=components),
        agents=agents,
        latency=LatencySection(items=(_stat("retrieval.hybrid"), _stat("retrieval.layered", within=None)), available=True),
        tokens=TokenUsageSection(
            today=TokenUsageTotals(calls=3, prompt_tokens=100, completion_tokens=50, total_tokens=150, cost_cny=0.5),
            month=TokenUsageTotals(calls=8, prompt_tokens=400, completion_tokens=200, total_tokens=600, cost_cny=1.25),
            trend=(),
            by_model=(),
            today_start=_NOW.replace(hour=0, minute=0),
            month_start=_NOW.replace(day=1, hour=0, minute=0),
            trend_start=_NOW.replace(minute=0) - timedelta(hours=23),
            available=True,
        ),
        cache=CacheSection(hit_rate=0.75, hits=3, misses=1, estimated_tokens_saved=900, available=True),
        events=events,
    )


class _StubUseCase:
    """用例替身（记录调用次数；可配置抛出）."""

    def __init__(self, dashboard: HealthDashboard | None, error: Exception | None = None) -> None:
        self.calls = 0
        self._dashboard = dashboard
        self._error = error

    async def execute(self) -> HealthDashboard:
        self.calls += 1
        if self._error is not None:
            raise self._error
        assert self._dashboard is not None
        return self._dashboard


def _build_app(use_case: _StubUseCase | None) -> tuple[typer.Typer, dict[str, int]]:
    """以计数型 stub resolve 装配 system 子应用（只有 health_dashboard_use_case 可解析）."""
    calls: dict[str, int] = {}

    def _resolve(name: str) -> Any:
        calls[name] = calls.get(name, 0) + 1
        if name != _PORT_NAME or use_case is None:
            raise KeyError(f"测试未注册端口: {name}")
        return use_case

    return build_system_app(_resolve), calls


def _http_payload(dashboard: HealthDashboard) -> dict[str, Any]:
    """HTTP 面的 JSON 形态（响应模型的 model_dump(mode="json")——与 CLI 的 json 载荷比较的基准）."""
    from src.interfaces.api.health_dashboard import HealthDashboardResponse

    payload: dict[str, Any] = json.loads(
        HealthDashboardResponse.model_validate(dashboard, from_attributes=True).model_dump_json()
    )
    return payload


def _table_rows(output: str) -> list[list[str]]:
    """表格输出的单元格矩阵（按 `` | `` 切分并去首尾空白；跳过空行）.

    表格格式化器会修剪行尾空白与悬挂分隔符——值为空字符串的行只剩键名，按表头列数补空单元格
    （摘要的空列表占位已改为 ``-``，不再落进这条补偿）。
    """
    lines = [line for line in output.splitlines() if line.strip()]
    if not lines:
        return []
    width = len(lines[0].split(" | "))
    rows = [[cell.strip() for cell in line.split(" | ")] for line in lines]
    return [row + [""] * (width - len(row)) for row in rows]


# ===================================================================
# system health
# ===================================================================


class TestSystemHealthCommand:
    """sisys system health：六组件行（table / pretty）与 components 段（json）."""

    def test_table_outputs_one_row_per_component(self) -> None:
        """table 输出六组件行：每行以组件名开头、状态单元格恰为 healthy；退出 0.

        不做子串匹配——"healthy" 是 "unhealthy" 的子串，子串判定分不出健康与不健康。
        """
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, ["health", "--format", "table"])

        assert result.exit_code == 0, result.output
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        for name in _COMPONENT_NAMES:
            rows = [line for line in lines if line.split(" | ")[0].strip() == name]
            assert len(rows) == 1, f"组件 {name} 应恰有一行: {lines}"
            cells = [cell.strip() for cell in rows[0].split(" | ")]
            assert len(cells) >= 2 and cells[1] == "healthy", f"组件 {name} 的状态单元格应为 healthy: {rows[0]}"

    def test_pretty_outputs_one_block_per_component(self) -> None:
        """pretty 输出六组件分组：恰六个分组，每个分组内组件名与状态成对出现；退出 0."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, ["health", "--format", "pretty"])

        assert result.exit_code == 0, result.output
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        assert sum(1 for line in lines if line.startswith("--- 第")) == len(_COMPONENT_NAMES)
        for name in _COMPONENT_NAMES:
            name_index = lines.index(f"name: {name}")
            assert lines[name_index + 1] == "status: healthy", f"组件 {name} 的状态行应紧跟名称行: {lines}"

    def test_table_columns_follow_the_declared_key_order(self) -> None:
        """table 的列序是控制器显式构造的键序：name、status、latency_ms、critical、detail（不沿用值对象的字段序）."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, ["health", "--format", "table"])

        rows = _table_rows(result.stdout)
        assert rows[0] == ["name", "status", "latency_ms", "critical", "detail"]
        assert rows[1] == ["postgresql", "healthy", "1.5", "True", "None"], "载荷值如实：健康条目的 detail 为 None"

    def test_json_payload_is_the_components_section(self) -> None:
        """json 载荷是快照的 components 段，且可被响应模型的该字段反向校验并等于 HTTP 面的同一字段."""
        from src.interfaces.api.health_dashboard import ComponentsSectionResponse

        snapshot = _snapshot()
        app, _ = _build_app(_StubUseCase(snapshot))

        result = runner.invoke(app, ["health", "--format", "json"])

        assert result.exit_code == 0, result.output
        payload = json.loads(result.stdout)
        assert payload == _http_payload(snapshot)["components"]
        section = ComponentsSectionResponse.model_validate(payload)
        assert [item.name for item in section.items] == list(_COMPONENT_NAMES)

    def test_failed_component_row_carries_detail_and_empty_latency(self) -> None:
        """失败组件的行：状态 unhealthy、耗时为 None、失败类别为 timeout."""
        app, _ = _build_app(_StubUseCase(_snapshot(degraded=True)))

        result = runner.invoke(app, ["health", "--format", "table"])

        rows = _table_rows(result.stdout)
        rabbitmq = next(row for row in rows if row[0] == "rabbitmq")
        assert rabbitmq == ["rabbitmq", "unhealthy", "None", "True", "timeout"]

    def test_query_command_exits_zero_regardless_of_system_status(self) -> None:
        """查询命令退出码恒 0——系统状态经输出表达（unhealthy 也是 0）."""
        app, _ = _build_app(_StubUseCase(_snapshot(degraded=True)))

        result = runner.invoke(app, ["health", "--format", "json"])

        assert result.exit_code == 0, result.output
        assert any(item["status"] == "unhealthy" for item in json.loads(result.stdout)["items"])


# ===================================================================
# system monitor
# ===================================================================


class TestSystemMonitorCommand:
    """sisys system monitor：完整快照（json）与摘要行（table / pretty）."""

    @pytest.mark.parametrize("fmt", ["json", "table", "pretty"])
    def test_three_formats_exit_zero(self, fmt: str) -> None:
        """三种格式各退出 0."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, ["monitor", "--format", fmt])

        assert result.exit_code == 0, result.output

    def test_json_payload_equals_the_http_face_after_parsing(self) -> None:
        """json 载荷是完整快照——与 HTTP 面（响应模型的 model_dump(mode="json")）解析后深度相等."""
        snapshot = _snapshot()
        app, _ = _build_app(_StubUseCase(snapshot))

        result = runner.invoke(app, ["monitor", "--format", "json"])

        assert json.loads(result.stdout) == _http_payload(snapshot)

    def test_json_timestamps_end_with_z_and_carry_status(self) -> None:
        """json 的 generated_at 以 T 连接并以 Z 结尾（不是 +00:00 或空格分隔）；含 status."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        payload = json.loads(runner.invoke(app, ["monitor", "--format", "json"]).stdout)

        assert payload["generated_at"] == "2026-12-10T09:30:00Z"
        assert payload["tokens"]["month_start"] == "2026-12-01T00:00:00Z"
        assert payload["status"] == "degraded"

    def test_json_payload_is_validated_by_the_response_model(self) -> None:
        """json 载荷可被响应模型反向校验（往返无损）。"""
        from src.interfaces.api.health_dashboard import HealthDashboardResponse

        app, _ = _build_app(_StubUseCase(_snapshot(degraded=True)))

        payload = json.loads(runner.invoke(app, ["monitor", "--format", "json"]).stdout)

        model = HealthDashboardResponse.model_validate(payload)
        assert model.status is HealthStatus.UNHEALTHY and model.events.outbox is None

    @pytest.mark.parametrize("fmt", ["table", "pretty"])
    def test_text_formats_carry_the_frozen_summary_keys(self, fmt: str) -> None:
        """table 与 pretty 输出摘要行的全部冻结键."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, ["monitor", "--format", fmt])

        assert result.exit_code == 0, result.output
        missing = [key for key in _SUMMARY_KEYS if key not in result.stdout]
        assert not missing, f"{fmt} 输出缺摘要键 {missing}: {result.output}"

    @pytest.mark.parametrize("fmt", ["table", "pretty"])
    def test_process_local_metrics_stay_out_of_the_summary(self, fmt: str) -> None:
        """检索延迟、缓存命中与异常计数是进程本地状态——不进摘要（独立进程的 CLI 面恒为空值）."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, ["monitor", "--format", fmt])

        for absent in ("retrieval", "hit_rate", "cache", "exception", "p95"):
            assert absent not in result.stdout, f"摘要不应含进程本地指标 {absent!r}: {result.output}"

    def test_summary_values_on_a_healthy_snapshot(self) -> None:
        """摘要取值：状态、生成时刻、降级段与不健康组件为 ``-``（空列表）、活跃会话与 failed 数、今日用量、发件箱积压."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, ["monitor", "--format", "json"])
        # json 给完整快照；摘要的取值以 table 的键值两列表读取
        table = _table_rows(runner.invoke(app, ["monitor", "--format", "table"]).stdout)
        summary = {row[0]: row[1] for row in table[1:]}

        assert result.exit_code == 0
        assert summary["status"] == "degraded"
        assert summary["generated_at"] == "2026-12-10T09:30:00Z"
        assert summary["build_degraded"] == "False"
        assert summary["degraded_sections"] == "-"
        assert summary["unhealthy_components"] == "-"
        assert summary["active_sessions"] == "2"
        assert summary["agents_failed"] == "0"
        assert summary["today_total_tokens"] == "150"
        assert summary["today_cost_cny"] == "0.5"
        assert summary["outbox_pending"] == "127"
        assert summary["outbox_oldest_pending_age_seconds"] == "4321.5"
        assert summary["dead_letters_pending"] == "3"

    def test_empty_lists_render_as_a_dash_cell(self) -> None:
        """空列表占位 ``-`` 在表格里是可见单元格：行以 ``| -`` 结尾（空串占位会被格式化器剪成只剩键名）."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        output = runner.invoke(app, ["monitor", "--format", "table"]).stdout

        for key in ("degraded_sections", "unhealthy_components"):
            line = next(row for row in output.splitlines() if row.startswith(key))
            assert line.rstrip().endswith("| -"), f"{key} 行应以可见的 `-` 单元格结尾: {line!r}"

    def test_summary_reports_failed_agents(self) -> None:
        """``agents_failed`` 给出 failed Agent 数（「存在 failed Agent → degraded」规则的输入）."""
        snapshot = _snapshot()
        object.__setattr__(snapshot.agents, "failed_count", 3)
        app, _ = _build_app(_StubUseCase(snapshot))

        summary = {row[0]: row[1] for row in _table_rows(runner.invoke(app, ["monitor", "--format", "table"]).stdout)[1:]}

        assert summary["agents_failed"] == "3"

    def test_summary_treats_a_missing_pending_key_as_zero(self) -> None:
        """发件箱无 pending 行时 ``counts_by_status`` 不含该键（DTO 口径：只含实际出现的状态键）——摘要取 0."""
        snapshot = _snapshot()
        object.__setattr__(
            snapshot.events, "outbox", OutboxBacklog(counts_by_status={"published": 4}, oldest_pending_age_seconds=None)
        )
        app, _ = _build_app(_StubUseCase(snapshot))

        result = runner.invoke(app, ["monitor", "--format", "table"])

        assert result.exit_code == 0, result.output
        summary = {row[0]: row[1] for row in _table_rows(result.stdout)[1:]}
        assert summary["outbox_pending"] == "0"
        assert summary["outbox_oldest_pending_age_seconds"] == "None"

    def test_summary_values_on_a_degraded_snapshot(self) -> None:
        """降级快照：降级段形如「段名=码」、不健康组件以逗号分隔、段或子源不可用时数值取 None（不冒充 0）."""
        app, _ = _build_app(_StubUseCase(_snapshot(degraded=True)))

        result = runner.invoke(app, ["monitor", "--format", "table"])

        summary = {row[0]: row[1] for row in _table_rows(result.stdout)[1:]}
        assert summary["status"] == "unhealthy"
        assert summary["build_degraded"] == "True"
        assert summary["degraded_sections"] == "agents=EXCEPTION_103,events=EXCEPTION_103"
        assert summary["unhealthy_components"] == "rabbitmq"
        assert summary["active_sessions"] == "None"
        assert summary["agents_failed"] == "None"
        assert summary["outbox_pending"] == "None"
        assert summary["outbox_oldest_pending_age_seconds"] == "None"
        assert summary["dead_letters_pending"] == "3"

    def test_summary_reports_a_section_degraded_by_the_time_budget(self) -> None:
        """段被数据段预算判超时降级（非领域异常码形态）：摘要行给出「段名=UNCODED:TimeoutError」，数值键取 None."""
        snapshot = _snapshot()
        object.__setattr__(snapshot.tokens, "available", False)
        object.__setattr__(snapshot.tokens, "degraded", True)
        object.__setattr__(snapshot.tokens, "error_code", "UNCODED:TimeoutError")
        app, _ = _build_app(_StubUseCase(snapshot))

        result = runner.invoke(app, ["monitor", "--format", "table"])

        summary = {row[0]: row[1] for row in _table_rows(result.stdout)[1:]}
        assert summary["degraded_sections"] == "tokens=UNCODED:TimeoutError"
        assert summary["today_total_tokens"] == "None"
        assert summary["today_cost_cny"] == "None"

    def test_multiple_unhealthy_components_are_comma_separated(self) -> None:
        """多个不健康组件以逗号分隔（按组件段条目顺序）."""
        snapshot = _snapshot()
        items = (
            (_component("postgresql", status=HealthStatus.UNHEALTHY),)
            + tuple(_component(name) for name in _COMPONENT_NAMES[1:-1])
            + (_component("rabbitmq", status=HealthStatus.UNHEALTHY),)
        )
        object.__setattr__(snapshot.components, "items", items)
        app, _ = _build_app(_StubUseCase(snapshot))

        result = runner.invoke(app, ["monitor", "--format", "table"])

        summary = {row[0]: row[1] for row in _table_rows(result.stdout)[1:]}
        assert summary["unhealthy_components"] == "postgresql,rabbitmq"

    def test_use_case_is_resolved_once_per_real_execution(self) -> None:
        """真实执行恰解析一次 health_dashboard_use_case、恰调用一次 execute()."""
        use_case = _StubUseCase(_snapshot())
        app, calls = _build_app(use_case)

        assert runner.invoke(app, ["monitor", "--format", "json"]).exit_code == 0

        assert calls == {_PORT_NAME: 1}
        assert use_case.calls == 1


# ===================================================================
# 7-1 短路契约与错误面
# ===================================================================


class TestShortCircuitsAndErrors:
    """--dry-run / --mock 零端口解析；--format 非法值退出码 2；领域异常向上传播."""

    @pytest.mark.parametrize("command", ["health", "monitor"])
    def test_dry_run_declares_the_use_case_port_without_resolving(self, command: str) -> None:
        """--dry-run --format json：port 等于 health_dashboard_use_case，stub 解析器零调用."""
        app, calls = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, [command, "--dry-run", "--format", "json"])

        assert result.exit_code == 0, result.output
        payload = json.loads(result.stdout)
        assert payload == {"command": f"system {command}", "port": _PORT_NAME, "parameters": {}}
        assert calls == {}

    @pytest.mark.parametrize("command", ["health", "monitor"])
    def test_mock_payload_short_circuits_without_resolving(self, command: str) -> None:
        """--mock --format json：输出含 "mock": true，stub 解析器零调用."""
        app, calls = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, [command, "--mock", "--format", "json"])

        assert result.exit_code == 0, result.output
        assert '"mock": true' in result.stdout
        payload = json.loads(result.stdout)
        assert payload["command"] == f"system {command}" and payload["parameters"] == {}
        assert calls == {}

    @pytest.mark.parametrize("command", ["health", "monitor"])
    def test_invalid_format_exits_two(self, command: str) -> None:
        """--format 非法值 → 退出码 2（typer choice 守卫）."""
        app, _ = _build_app(_StubUseCase(_snapshot()))

        result = runner.invoke(app, [command, "--format", "yaml"])

        assert result.exit_code == 2

    @pytest.mark.parametrize("command", ["health", "monitor"])
    def test_domain_error_propagates_to_the_entry_point(self, command: str) -> None:
        """用例抛出的领域异常不被命令层吞掉——向上传播（退出码映射归入口统一出口）."""
        app, _ = _build_app(_StubUseCase(None, error=StorageError("db down", cause=None)))

        result = runner.invoke(app, [command])

        assert isinstance(result.exception, StorageError)
        assert result.exception.code == "EXCEPTION_103"


# ===================================================================
# Task 8B：挂载进统一 CLI 应用
# ===================================================================


class TestUnifiedAppMounting:
    """system 命令组挂载进统一 CLI 应用（--help 自描述可达、命令经总应用可达）.

    入口层 ``main_cli.main`` 的退出码映射是 7-1 的既有契约；本故事两条命令经真实入口的可达性
    由验收的进程内直调场景覆盖（单测不调用真实入口——其 ``load_dotenv`` 有进程级环境副作用）。
    """

    @staticmethod
    def _unified_app() -> tuple[typer.Typer, dict[str, int]]:
        """以计数型 stub resolve 装配统一 CLI 应用（全部端口返回 object()——只用 --help 与 dry-run）."""
        from src.interfaces.cli.main import create_cli_app

        calls: dict[str, int] = {}

        def _resolve(name: str) -> Any:
            calls[name] = calls.get(name, 0) + 1
            return object()

        return create_cli_app(_resolve), calls

    def test_root_help_lists_the_system_group(self) -> None:
        """sisys --help 可见 system 组；sisys system --help 退出 0 且列出 health 与 monitor."""
        from tests.unit.interfaces.cli._ansi_helpers import strip_ansi

        app, calls = self._unified_app()

        root_help = runner.invoke(app, ["--help"])
        group_help = runner.invoke(app, ["system", "--help"])

        assert root_help.exit_code == 0, root_help.output
        assert "system" in strip_ansi(root_help.output), root_help.output
        assert group_help.exit_code == 0, group_help.output
        text = strip_ansi(group_help.output)
        assert "health" in text and "monitor" in text, text
        assert calls == {}

    @pytest.mark.parametrize("command", ["health", "monitor"])
    def test_commands_are_reachable_through_the_unified_app(self, command: str) -> None:
        """sisys system <command> --dry-run --format json：经总应用可达，port 为 health_dashboard_use_case."""
        app, calls = self._unified_app()

        result = runner.invoke(app, ["system", command, "--dry-run", "--format", "json"])

        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["port"] == _PORT_NAME
        assert calls == {}

    @pytest.mark.parametrize("argv", [["system", "health", "--help"], ["system", "monitor", "--help"]])
    def test_command_help_exits_zero(self, argv: list[str]) -> None:
        """两条命令的 --help 退出码 0."""
        app, _ = self._unified_app()

        result = runner.invoke(app, argv)

        assert result.exit_code == 0, result.output

    def test_cli_startup_path_stays_lightweight(self) -> None:
        """CLI 启动路径不引入 Web 框架与响应模型（子进程内断言——装配全部命令组后 fastapi 不在导入面）.

        CLI 工厂在每次启动时装配全部命令组：控制器若在模块级导入响应模型，``--help`` / ``--dry-run``
        与其他命令都要为它多付约 300ms（框架开销门禁预算 500ms）——重依赖只在真正执行命令时导入。
        """
        import subprocess
        import sys

        # 本 Story 的重模块：Web 框架、响应模型族、仪表盘的应用端口 / 聚合服务 / 用例
        heavy_names = (
            "fastapi",
            "src.interfaces.api.health_dashboard",
            "src.application.ports.health_dashboard",
            "src.application.services.health_dashboard_service",
            "src.application.use_cases.get_health_dashboard",
        )
        probe = (
            "import sys; "
            "from src.interfaces.cli.main import create_cli_app; "
            "create_cli_app(lambda name: None); "
            f"heavy = sorted(name for name in {heavy_names!r} if name in sys.modules); "
            "assert not heavy, f'CLI 启动路径引入了重依赖: {heavy}'; "
            "print('lightweight')"
        )

        completed = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=120, check=False)

        assert completed.returncode == 0, completed.stderr[-600:]
        assert "lightweight" in completed.stdout
