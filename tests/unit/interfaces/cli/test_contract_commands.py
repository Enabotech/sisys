"""Story 7-6 — CLI ``sisys contract`` 命令组（check / compat / diff）单元测试。

严禁调用 ``main_cli.main()``（规避 7-4-DF1 ``load_dotenv`` 污染进程环境），全部经 ``create_cli_app`` /
``build_app`` + ``CliRunner`` 隔离验证；真实执行面以手写 Fake 服务（返回冻结 DTO）承载，双子进程
``sys.modules`` 守卫 CLI 启动轻量约束。

Run with:
    poetry run pytest tests/unit/interfaces/cli/test_contract_commands.py -v
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import click
import pytest
from typer.main import get_command
from typer.testing import CliRunner

from src.domain.exceptions import ValidationError
from src.interfaces.cli import _params
from src.interfaces.cli.commands import contract_commands
from src.interfaces.cli.controllers import contract_controller
from src.interfaces.cli.main import create_cli_app

_SHARED_OPTIONS: tuple[str, ...] = ("--yes", "--cost-budget", "--session", "--dry-run", "--mock", "--format")
_SPEC_PATH = "docs/api/openapi.yaml"


@dataclass(frozen=True)
class _Identity:
    openapi_version: str
    title: str
    api_version: str
    path_count: int
    operation_count: int
    pending_operations: tuple[str, ...]


@dataclass(frozen=True)
class _Change:
    kind_name: str
    severity: str
    location: str
    detail: str

    @property
    def kind(self) -> str:
        return self.kind_name


@dataclass(frozen=True)
class _CheckReport:
    identity: _Identity
    structural_issues: tuple[str, ...]
    purity_issues: tuple[str, ...]
    enforce_domain_error: bool
    is_valid: bool


@dataclass(frozen=True)
class _Baseline:
    version: str
    breaking_count: int
    non_breaking_count: int
    info_count: int
    is_compatible: bool


@dataclass(frozen=True)
class _BatchReport:
    current_version: str
    window: int
    baselines: tuple[_Baseline, ...]
    breaking_changes: tuple[_Change, ...]

    @property
    def is_compatible(self) -> bool:
        return bool(self.baselines) and all(item.is_compatible for item in self.baselines)


@dataclass(frozen=True)
class _DiffReport:
    baseline_version: str
    current_version: str
    changes: tuple[_Change, ...]
    truncated: bool = False

    @property
    def breaking_count(self) -> int:
        return sum(1 for change in self.changes if change.severity == "breaking")

    @property
    def allowed_removal_count(self) -> int:
        return sum(1 for change in self.changes if change.kind_name == "DEPRECATED_OPERATION_REMOVED")


class _FakeContractService:
    """手写 Fake：按 ``scenario`` 返回冻结 DTO 并记录调用。"""

    def __init__(self, scenario: str = "ok") -> None:
        self.scenario = scenario
        self.calls: list[tuple[str, dict[str, Any]]] = []
        identity = _Identity("3.1.0", "sisys API", "0.1.0", 71, 83, ("GET /security/intrusions",))
        if scenario == "invalid":
            self.check_report = _CheckReport(identity, ("paths./x: 缺少 responses",), ("L7 dangling-ref: ...",), True, False)
        else:
            self.check_report = _CheckReport(identity, (), (), True, True)
        if scenario == "breaking":
            change = _Change("OPERATION_REMOVED", "breaking", "/paths/~1roles/post", "移除操作 createRole")
            self.batch_report = _BatchReport("0.1.0", 2, (_Baseline("0.0.9", 1, 0, 0, False),), (change,))
            self.diff_report = _DiffReport(
                "0.0.9", "0.1.0", (change, _Change("PATH_ADDED", "non_breaking", "/paths/new", "新增路径"))
            )
        else:
            self.batch_report = _BatchReport("0.1.0", 2, (_Baseline("0.1.0", 0, 1, 0, True),), ())
            self.diff_report = _DiffReport(
                "0.1.0",
                "0.1.0",
                (
                    _Change("PATH_ADDED", "non_breaking", "/paths/new", "新增路径"),
                    _Change("DESCRIPTION_CHANGED", "info", "/info", "描述"),
                ),
            )

    async def check_spec(self, source: str, *, enforce_domain_error: bool = True) -> _CheckReport:
        self.calls.append(("check_spec", {"source": source, "enforce_domain_error": enforce_domain_error}))
        return self.check_report

    async def check_compatibility(self, current_source: str, baselines_dir: str, *, window: int = 2) -> _BatchReport:
        self.calls.append(
            ("check_compatibility", {"current_source": current_source, "baselines_dir": baselines_dir, "window": window})
        )
        return self.batch_report

    def diff(self, current: Any, baseline: Any) -> _DiffReport:
        self.calls.append(("diff", {"current": dict(current), "baseline": dict(baseline)}))
        return self.diff_report


class _FakeLoader:
    """手写 Fake：记录加载路径并返回最小文档。"""

    def __init__(self) -> None:
        self.loaded: list[str] = []

    async def load(self, source: str) -> dict[str, Any]:
        self.loaded.append(source)
        return {"openapi": "3.1.0", "info": {"title": "t", "version": "0.1.0" if "current" in source else "0.0.9"}, "paths": {}}


class _Resolver:
    """记录全部端口解析名的测试解析器（仅认领契约服务与规范加载器两个端口）。"""

    def __init__(self, service: _FakeContractService, loader: _FakeLoader | None = None) -> None:
        self.service = service
        self.loader = loader or _FakeLoader()
        self.resolved: list[str] = []

    def __call__(self, name: str) -> Any:
        self.resolved.append(name)
        if name == "api_contract_service":
            return self.service
        if name == "openapi_spec_loader":
            return self.loader
        raise AssertionError(f"意外端口解析: {name}")


def _resolver(service: _FakeContractService, loader: _FakeLoader | None = None) -> _Resolver:
    return _Resolver(service, loader)


@contextmanager
def _capture_context(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Any]]:
    """捕获 ``execute_command`` 收到的 ``CommandContext``。"""
    captured: list[Any] = []
    original = contract_controller.execute_command

    def _spy(ctx: Any, resolve: Any, real_runner: Any) -> int:
        captured.append(ctx)
        return original(ctx, resolve, real_runner)

    monkeypatch.setattr(contract_controller, "execute_command", _spy)
    yield captured


def _command_options(app: Any, group_name: str, name: str) -> list[str]:
    """读取命令组内指定子命令的全部选项名（经 click 命令树取参数——``CommandInfo`` 不携带参数定义）。"""
    click_group = get_command(app)
    assert isinstance(click_group, click.Group)
    group = click_group.commands[group_name]
    assert isinstance(group, click.Group)
    command = group.commands[name]
    return sorted(param.opts[0] for param in command.params if param.opts)


class TestContractCommandGroup:
    """命令组挂载、共享选项与短路契约。"""

    @pytest.mark.parametrize("subcommand", ["check", "compat", "diff"])
    def test_subcommands_declare_six_shared_options(self, subcommand: str) -> None:
        """三条子命令均声明 6 项共享选项（--yes/--cost-budget/--session/--dry-run/--mock/--format）。"""
        app = create_cli_app(lambda _: None)
        options = _command_options(app, "contract", subcommand)
        for option in _SHARED_OPTIONS:
            assert option in options, (subcommand, option, options)

    def test_contract_group_mounted_as_ninth_module(self) -> None:
        """``sisys contract`` 作为第九模块挂载（--help 自描述可达）。"""
        app = create_cli_app(lambda _: None)
        names = {item.name for item in app.registered_groups}
        assert {"document", "tool", "agent", "plan", "checkpoint", "archive", "system", "accessibility", "contract"} <= names
        result = CliRunner().invoke(app, ["contract", "--help"])
        assert result.exit_code == 0
        for subcommand in ("check", "compat", "diff"):
            assert subcommand in result.output

    @pytest.mark.parametrize(
        ("argv", "command", "parameters"),
        [
            (["check", "--dry-run"], "contract check", {"spec": _SPEC_PATH, "enforce_domain_error": True}),
            (
                ["compat", "--dry-run"],
                "contract compat",
                {"spec": _SPEC_PATH, "baselines": "docs/api/baselines", "window": 2},
            ),
            (
                ["diff", "--current", "a.yaml", "--baseline", "b.yaml", "--dry-run"],
                "contract diff",
                {"current": "a.yaml", "baseline": "b.yaml"},
            ),
        ],
    )
    def test_dry_run_renders_payload_without_resolving(
        self, argv: list[str], command: str, parameters: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``--dry-run``：零 resolve，输出 ``command/port/parameters`` 载荷且 ``CommandContext.command`` 为
        ``contract <subcmd>``."""
        resolve = _resolver(_FakeContractService())
        with _capture_context(monkeypatch) as captured:
            result = CliRunner().invoke(create_cli_app(resolve), ["contract", *argv, "--format", "json"])
        assert result.exit_code == 0, result.output
        assert resolve.resolved == []
        payload = json.loads(result.output)
        assert payload["command"] == command
        assert payload["port"] == "api_contract_service"
        assert payload["parameters"] == parameters
        assert captured[0].command == command
        assert captured[0].port_name == "api_contract_service"

    def test_mock_short_circuits_with_frozen_four_key_dto(self) -> None:
        """``--mock`` 由 ``execute_command`` 短路：固定四键 ``mock/command/parameters/session``，零 resolve."""
        resolve = _resolver(_FakeContractService())
        result = CliRunner().invoke(
            create_cli_app(resolve), ["contract", "check", "--mock", "--session", "s-1", "--format", "json"]
        )
        assert result.exit_code == 0, result.output
        assert resolve.resolved == []
        assert json.loads(result.output) == {
            "mock": True,
            "command": "contract check",
            "parameters": {"spec": _SPEC_PATH, "enforce_domain_error": True},
            "session": "s-1",
        }


class TestRealExecution:
    """真实执行面：Fake 服务返回冻结 DTO → 四格式输出与退出码。"""

    def test_check_passes_exit_zero_in_all_formats(self) -> None:
        """``check`` 有效规范：四格式输出且退出码 0；服务收到 ``enforce_domain_error=True``."""
        service = _FakeContractService("ok")
        app = create_cli_app(_resolver(service))
        runner = CliRunner()

        r_json = runner.invoke(app, ["contract", "check", "--format", "json"])
        assert r_json.exit_code == 0, r_json.output
        data = json.loads(r_json.output)
        assert data["is_valid"] is True
        assert data["identity"]["operation_count"] == 83
        assert data["structural_issues"] == [] and data["purity_issues"] == []
        assert data["enforce_domain_error"] is True
        assert service.calls == [("check_spec", {"source": _SPEC_PATH, "enforce_domain_error": True})]

        r_acc = runner.invoke(app, ["contract", "check", "--format", "accessible"])
        assert r_acc.exit_code == 0
        assert "|" not in r_acc.output
        assert "operation_count: 83" in r_acc.output

        for fmt_name in ("table", "pretty"):
            r_fmt = runner.invoke(app, ["contract", "check", "--format", fmt_name])
            assert r_fmt.exit_code == 0
            assert "sisys API" in r_fmt.output and "0.1.0" in r_fmt.output
            assert max(len(line) for line in r_fmt.output.splitlines()) < 300
            assert "{'openapi_version':" not in r_fmt.output

    def test_check_lenient_flag_forwards_enforce_domain_error_false(self) -> None:
        """``--lenient``（嵌入微服务规范口径）下传 ``enforce_domain_error=False``."""
        service = _FakeContractService("ok")
        result = CliRunner().invoke(
            create_cli_app(_resolver(service)),
            ["contract", "check", "--spec", "docs/api/openapi-embedding.yaml", "--lenient", "--format", "json"],
        )
        assert result.exit_code == 0, result.output
        assert service.calls == [("check_spec", {"source": "docs/api/openapi-embedding.yaml", "enforce_domain_error": False})]

    def test_check_failing_gate_returns_exit_code_one(self) -> None:
        """规范无效（结构或纯净度有问题）→ 退出码 1 且报告列出问题."""
        result = CliRunner().invoke(create_cli_app(_resolver(_FakeContractService("invalid"))), ["contract", "check"])
        assert result.exit_code == 1, result.output
        assert "L7 dangling-ref" in result.output
        r_json = CliRunner().invoke(
            create_cli_app(_resolver(_FakeContractService("invalid"))), ["contract", "check", "--format", "json"]
        )
        assert r_json.exit_code == 1
        assert json.loads(r_json.output)["is_valid"] is False

    def test_compat_passes_and_breaking_copies_fail(self) -> None:
        """``compat``：全部基线兼容退出 0；存在破坏性变更的临时基线退出 1 并列出变更定位."""
        ok_service = _FakeContractService("ok")
        r_ok = CliRunner().invoke(create_cli_app(_resolver(ok_service)), ["contract", "compat", "--format", "json"])
        assert r_ok.exit_code == 0, r_ok.output
        data = json.loads(r_ok.output)
        assert data["is_compatible"] is True
        assert data["baselines"] == [
            {"version": "0.1.0", "breaking_count": 0, "non_breaking_count": 1, "info_count": 0, "is_compatible": True}
        ]
        assert ok_service.calls == [
            ("check_compatibility", {"current_source": _SPEC_PATH, "baselines_dir": "docs/api/baselines", "window": 2})
        ]

        bad_service = _FakeContractService("breaking")
        r_bad = CliRunner().invoke(create_cli_app(_resolver(bad_service)), ["contract", "compat", "--window", "1"])
        assert r_bad.exit_code == 1, r_bad.output
        assert "/paths/~1roles/post" in r_bad.output
        assert bad_service.calls[0][1]["window"] == 1

    def test_diff_loads_both_documents_and_counts(self) -> None:
        """``diff``：经 R1 加载器加载两份文档后委派 ``diff``，破坏性变更退出 1、零破坏性退出 0."""
        service = _FakeContractService("breaking")
        loader = _FakeLoader()
        result = CliRunner().invoke(
            create_cli_app(_resolver(service, loader)),
            ["contract", "diff", "--current", "current.yaml", "--baseline", "baseline.yaml", "--format", "json"],
        )
        assert result.exit_code == 1, result.output
        assert loader.loaded == ["current.yaml", "baseline.yaml"]
        assert service.calls[0][0] == "diff"
        data = json.loads(result.output)
        assert data["breaking_count"] == 1
        assert data["changes"][0]["kind"] == "OPERATION_REMOVED"
        assert data["changes"][0]["severity"] == "breaking"

        ok = CliRunner().invoke(
            create_cli_app(_resolver(_FakeContractService("ok"), _FakeLoader())),
            ["contract", "diff", "--current", "c.yaml", "--baseline", "b.yaml", "--format", "table"],
        )
        assert ok.exit_code == 0, ok.output
        assert "0.1.0" in ok.output


class TestInputGuards:
    """参数守卫：窗口越界 / 空路径 / NUL 路径 → ``ValidationError(201)``；守卫先于 resolve。"""

    @pytest.mark.parametrize("window", ["0", "3", "-1"])
    def test_compat_window_out_of_range_is_rejected(self, window: str) -> None:
        resolve = _resolver(_FakeContractService())
        result = CliRunner().invoke(create_cli_app(resolve), ["contract", "compat", "--window", window])
        assert result.exit_code == 1
        assert isinstance(result.exception, ValidationError)
        assert result.exception.code == "EXCEPTION_201"
        assert resolve.resolved == []

    @pytest.mark.parametrize(
        ("argv", "field"),
        [
            (["check", "--spec", ""], "spec"),
            (["check", "--spec", "a\x00b"], "spec"),
            (["compat", "--spec", ""], "spec"),
            (["compat", "--baselines", "x\x00"], "baselines"),
            (["diff", "--current", "", "--baseline", "b.yaml"], "current"),
            (["diff", "--current", "a.yaml", "--baseline", "bad\x00"], "baseline"),
        ],
        ids=["check-empty", "check-nul", "compat-spec-empty", "compat-dir-nul", "diff-current-empty", "diff-baseline-nul"],
    )
    def test_invalid_paths_are_rejected_before_resolve(self, argv: list[str], field: str) -> None:
        """真实执行面（``real_runner``）先拦截空 / NUL 路径 → 201，且先于任何端口解析。"""
        resolve = _resolver(_FakeContractService())
        result = CliRunner().invoke(create_cli_app(resolve), ["contract", *argv])
        assert result.exit_code == 1
        assert isinstance(result.exception, ValidationError)
        assert result.exception.code == "EXCEPTION_201"
        assert result.exception.context.get("field") == field
        assert resolve.resolved == []

    @pytest.mark.parametrize(
        "argv",
        [
            ["compat", "--dry-run", "--window", "0"],
            ["check", "--dry-run", "--spec", ""],
            ["diff", "--dry-run", "--current", "", "--baseline", "b.yaml"],
        ],
    )
    def test_dry_run_precedes_path_and_window_validation(self, argv: list[str]) -> None:
        """``--dry-run`` 零磁盘 IO：先于窗口校验与路径守卫短路（越界窗口 / 空路径仍退出 0 且零 resolve）。"""
        resolve = _resolver(_FakeContractService())
        result = CliRunner().invoke(create_cli_app(resolve), ["contract", *argv, "--format", "json"])
        assert result.exit_code == 0, result.output
        assert resolve.resolved == []
        assert json.loads(result.output)["port"] == "api_contract_service"

    def test_shared_yes_cost_budget_guard(self) -> None:
        """共享守卫：``--yes`` 缺 ``--cost-budget`` 拒（201）；提供后 ``--dry-run`` 通过."""
        app = create_cli_app(_resolver(_FakeContractService()))
        r_bad = CliRunner().invoke(app, ["contract", "check", "--yes", "--dry-run"])
        assert r_bad.exit_code == 1 and isinstance(r_bad.exception, ValidationError)
        r_ok = CliRunner().invoke(app, ["contract", "check", "--yes", "--cost-budget", "1.5", "--dry-run", "--format", "json"])
        assert r_ok.exit_code == 0


class TestContractCliStartupLightweight:
    """双子进程 ``sys.modules`` 启动轻量守卫（Story 7-4 教训）。"""

    def test_full_cli_app_import_excludes_heavy_contract_modules(self) -> None:
        """子进程 1：全量 ``create_cli_app`` 零加载校验器 / 领域契约引擎 / 应用服务等重模块
        （``yaml`` 由存量 ``tool`` 命令组经领域值对象级联加载，非本 Story 引入——归子进程 2 对本模块单独守卫）."""
        code = """
import json, sys
from src.interfaces.cli.main import create_cli_app
app = create_cli_app(lambda _: None)
forbidden = [
    "openapi_spec_validator",
    "jsonschema",
    "referencing",
    "schemathesis",
    "hypothesis",
    "fastapi",
    "pydantic",
    "sqlalchemy",
    "src.domain.services.openapi_compatibility",
    "src.domain.services.openapi_spec_linter",
    "src.domain.value_objects.api_contract",
    "src.application.services.api_contract_service",
    "src.infrastructure.contracts",
]
loaded = [m for m in forbidden if m in sys.modules]
print(json.dumps(loaded))
"""
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60)
        loaded = json.loads(proc.stdout.strip().splitlines()[-1])
        assert loaded == [], f"create_cli_app 启动路径意外加载重模块: {loaded}"

    def test_contract_cli_modules_alone_exclude_domain_and_yaml(self) -> None:
        """子进程 2：独立导入 contract 控制器与命令模块零加载领域/应用层与 yaml."""
        code = """
import json, sys
from src.interfaces.cli.controllers import contract_controller
from src.interfaces.cli.commands.contract_commands import build_app
_ = build_app(lambda _: None)
forbidden = [
    "yaml",
    "openapi_spec_validator",
    "src.domain.services",
    "src.domain.value_objects.api_contract",
    "src.application.services.api_contract_service",
    "src.application.ports.api_contract",
]
loaded = [m for m in forbidden if m in sys.modules]
print(json.dumps(loaded))
"""
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60)
        loaded = json.loads(proc.stdout.strip().splitlines()[-1])
        assert loaded == [], f"contract CLI 模块顶层意外触发领域/应用级联导入: {loaded}"


def test_port_name_constant_and_output_format_enum() -> None:
    """控制器 ``PORT_NAME`` 与组合根注册名一致；``OutputFormat`` 四态."""
    assert contract_controller.PORT_NAME == "api_contract_service"
    assert {item.value for item in _params.OutputFormat} == {"json", "table", "pretty", "accessible"}
    assert Path(contract_commands.__file__).name == "contract_commands.py"
