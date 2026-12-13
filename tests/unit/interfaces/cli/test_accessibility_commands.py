"""Story 7-5 — CLI 多触点无障碍适配（accessible 格式、NO_COLOR、子命令组与双子进程轻量守卫）单元测试。

严禁调用 ``main_cli.main()``（规避 7-4-DF1 ``load_dotenv`` 污染进程环境），全部经
``create_cli_app`` / ``build_app`` + ``CliRunner`` 隔离验证。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from src.domain.exceptions import EntityValidationError, NotFoundError, PermissionDeniedError, ValidationError
from src.interfaces.cli import _params
from src.interfaces.cli.formatters import get_formatter
from src.interfaces.cli.main import create_cli_app

_ANSI_CSI = "\x1b["


class TestCliAccessibleOutputAndNoColor:
    """W-09 承载类：OutputFormat.ACCESSIBLE、accessible_formatter 与 NO_COLOR 抑制。"""

    def test_output_format_and_get_formatter_accessible(self) -> None:
        """OutputFormat 包含 accessible，get_formatter('accessible') 返回线性渲染器且未知提示含 accessible。"""
        assert _params.OutputFormat.ACCESSIBLE.value == "accessible"
        render = get_formatter("accessible")
        rendered = render(
            {
                "title": "\x1b[32m状态报告\x1b[0m",
                "empty_val": None,
                "items": ["第一项内容", "第二项内容"],
            }
        )
        assert _ANSI_CSI not in rendered
        assert "|" not in rendered
        assert "empty_val: 无" in rendered
        assert "第 1 项: 第一项内容" in rendered
        assert "第 2 项: 第二项内容" in rendered
        assert render("plain-string") == "plain-string"

        with pytest.raises(ValidationError) as exc_info:
            get_formatter("xml")
        assert exc_info.value.code == "EXCEPTION_201"
        assert "accessible" in exc_info.value.message
        assert "accessible" in exc_info.value.context["allowed"]

    @pytest.mark.parametrize("no_color_val", ["1", "0", "false"])
    def test_no_color_non_empty_suppresses_ansi_under_force_color(
        self,
        monkeypatch: pytest.MonkeyPatch,
        no_color_val: str,
    ) -> None:
        """NO_COLOR 任意非空值（含 '0'/'false'/'1'）与 FORCE_COLOR=1 并存时，根与子命令 --help 零 ANSI。"""
        monkeypatch.setenv("FORCE_COLOR", "1")
        monkeypatch.setenv("NO_COLOR", no_color_val)
        app = create_cli_app(lambda _: None)
        assert app.pretty_exceptions_enable is False
        runner = CliRunner()

        r_root = runner.invoke(app, ["--help"], color=True)
        assert r_root.exit_code == 0
        assert _ANSI_CSI not in r_root.output

        r_sub = runner.invoke(app, ["system", "--help"], color=True)
        assert r_sub.exit_code == 0
        assert _ANSI_CSI not in r_sub.output

    def test_positive_control_force_color_with_empty_no_color_emits_ansi(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """阳性对照：FORCE_COLOR=1 且 NO_COLOR='' 时，帮助文本确实输出 ANSI 转义序列。"""
        monkeypatch.setenv("FORCE_COLOR", "1")
        monkeypatch.setenv("NO_COLOR", "")
        app = create_cli_app(lambda _: None)
        assert app.pretty_exceptions_enable is True
        runner = CliRunner()

        r_root = runner.invoke(app, ["--help"], color=True)
        assert r_root.exit_code == 0
        assert _ANSI_CSI in r_root.output

    def test_standalone_accessibility_build_app_respects_no_color(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """独立调用 accessibility_commands.build_app() 自身透传 NO_COLOR，零 ANSI。"""
        from src.interfaces.cli.commands.accessibility_commands import build_app

        monkeypatch.setenv("FORCE_COLOR", "1")
        monkeypatch.setenv("NO_COLOR", "1")
        sub_app = build_app(lambda _: None)
        assert sub_app.pretty_exceptions_enable is False
        runner = CliRunner()
        res = runner.invoke(sub_app, ["--help"], color=True)
        assert res.exit_code == 0
        assert _ANSI_CSI not in res.output


def _make_offline_resolver() -> Any:
    """构造返回真实无障碍服务（零数据库构造）的测试解析器。"""
    from src.application.services.accessibility_service import AccessibilityService
    from src.domain.services.wcag_compliance_service import WcagComplianceService
    from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor
    from src.infrastructure.storage.postgresql.repository.accessibility_preference_repository import (
        PostgreSQLAccessibilityPreferenceRepository,
    )

    service = AccessibilityService(
        preference_repository=PostgreSQLAccessibilityPreferenceRepository(session_factory_provider=None),
        html_auditor=BeautifulSoupHtmlAccessibilityAuditor(WcagComplianceService()),
        wcag_service=WcagComplianceService(),
    )

    def _resolve(name: str) -> Any:
        assert name == "accessibility_service"
        return service

    return _resolve


class TestAccessibilitySubcommands:
    """sisys accessibility tokens / check-contrast / audit-html 子命令测试。"""

    def test_tokens_command_formats_and_case_insensitive_theme(self) -> None:
        """tokens 支持大小写归一、4 种格式输出，非法主题抛 ValidationError(201)。"""
        app = create_cli_app(_make_offline_resolver())
        runner = CliRunner()

        r_json = runner.invoke(app, ["accessibility", "tokens", "--theme", "HIGH-CONTRAST", "--format", "json"])
        assert r_json.exit_code == 0
        data = json.loads(r_json.output)
        assert data["wcag_standard"] == "WCAG 2.1 AA"
        assert data["theme"] == "high-contrast"
        assert data["wcag_level"] == "AAA"
        assert data["reduced_motion_supported"] is True
        assert data["reduced_motion_policy"] == "respect-prefers-reduced-motion"
        assert len(data["shortcuts"]) == 8
        assert len(data["statuses"]) == 9

        r_acc = runner.invoke(app, ["accessibility", "tokens", "--theme", "light", "--format", "accessible"])
        assert r_acc.exit_code == 0
        assert "|" not in r_acc.output
        assert "wcag_standard: WCAG 2.1 AA" in r_acc.output

        for fmt_name in ("table", "pretty"):
            r_fmt = runner.invoke(app, ["accessibility", "tokens", "--theme", "dark", "--format", fmt_name])
            assert r_fmt.exit_code == 0
            assert "WCAG 2.1 AA" in r_fmt.output
            # 扁平摘要杜绝 2000+ 字符 Python dict/list repr 炸屏
            assert max(len(line) for line in r_fmt.output.splitlines()) < 300
            assert "{'bg_primary':" not in r_fmt.output

        r_bad = runner.invoke(app, ["accessibility", "tokens", "--theme", "neon"])
        assert r_bad.exit_code == 1
        assert isinstance(r_bad.exception, ValidationError)
        assert r_bad.exception.code == "EXCEPTION_201"

    def test_check_contrast_pass_fail_verdict_and_zero_exit_code(self) -> None:
        """check-contrast 查询态退出码恒 0，达标与不达标均输出双重编码 verdict，非法 hex 抛 242。"""
        app = create_cli_app(_make_offline_resolver())
        runner = CliRunner()

        r_pass = runner.invoke(
            app,
            [
                "accessibility",
                "check-contrast",
                "--fg",
                "#0958D9",
                "--bg",
                "#FFFFFF",
                "--target",
                "NORMAL_TEXT",
                "--format",
                "json",
            ],
        )
        assert r_pass.exit_code == 0
        d_pass = json.loads(r_pass.output)
        assert d_pass["passes_aa"] is True
        assert d_pass["verdict"] == "[通过] PASS"

        r_fail = runner.invoke(
            app,
            ["accessibility", "check-contrast", "--fg", "#1890FF", "--bg", "#FFFFFF", "--format", "json"],
        )
        assert r_fail.exit_code == 0
        d_fail = json.loads(r_fail.output)
        assert d_fail["passes_aa"] is False
        assert d_fail["verdict"] == "[未通过] FAIL"

        r_bad_hex = runner.invoke(
            app,
            ["accessibility", "check-contrast", "--fg", "not-a-hex", "--bg", "#FFFFFF"],
        )
        assert r_bad_hex.exit_code == 1
        assert isinstance(r_bad_hex.exception, EntityValidationError)
        assert r_bad_hex.exception.code == "EXCEPTION_242"

        r_bad_target = runner.invoke(
            app,
            ["accessibility", "check-contrast", "--fg", "#000000", "--bg", "#FFFFFF", "--target", "bogus"],
        )
        assert r_bad_target.exit_code == 1
        assert isinstance(r_bad_target.exception, ValidationError)

    def test_audit_html_dry_run_mock_and_three_step_file_guards(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """audit-html --dry-run 零磁盘 IO 短路、--mock 冻结四键、原子有界文件守卫（含无权限 204）与退出码 0。"""
        resolve_calls: list[str] = []

        def _spy_resolve(name: str) -> Any:
            resolve_calls.append(name)
            return _make_offline_resolver()(name)

        app = create_cli_app(_spy_resolve)
        runner = CliRunner()

        # --dry-run 对不存在路径零磁盘 IO、零 resolve，command 与全仓口径对齐
        r_dry = runner.invoke(
            app,
            ["accessibility", "audit-html", "--file", "/nonexistent/path.html", "--dry-run", "--format", "json"],
        )
        assert r_dry.exit_code == 0
        dry_data = json.loads(r_dry.output)
        assert dry_data["port"] == "accessibility_service"
        assert dry_data["command"] == "accessibility audit-html"
        assert resolve_calls == []

        # --mock 返回冻结四键且零磁盘 IO
        r_mock = runner.invoke(
            app,
            [
                "accessibility",
                "audit-html",
                "--file",
                "/nonexistent/path.html",
                "--mock",
                "--session",
                "sess-1",
                "--format",
                "json",
            ],
        )
        assert r_mock.exit_code == 0
        mock_data = json.loads(r_mock.output)
        assert set(mock_data.keys()) == {"mock", "command", "parameters", "session"}
        assert mock_data["command"] == "accessibility audit-html"
        assert mock_data["mock"] is True
        assert mock_data["session"] == "sess-1"
        assert resolve_calls == []

        # 合规 HTML 与违规 HTML 退出码均为 0
        good_file = tmp_path / "good.html"
        good_file.write_text(
            '<html lang="zh-CN"><head><title>合规页</title></head><body><h1>标题</h1></body></html>', encoding="utf-8"
        )
        r_good_html = runner.invoke(
            app,
            ["accessibility", "audit-html", "--file", str(good_file), "--level", "AA", "--format", "json"],
        )
        assert r_good_html.exit_code == 0
        good_data = json.loads(r_good_html.output)
        assert good_data["passed"] is True
        assert good_data["verdict"] == "[通过] PASS"
        assert good_data["issue_count"] == 0

        bad_file = tmp_path / "bad.html"
        bad_file.write_text('<img src="a.png">', encoding="utf-8")
        r_bad_html = runner.invoke(
            app,
            ["accessibility", "audit-html", "--file", str(bad_file), "--level", "aa", "--format", "json"],
        )
        assert r_bad_html.exit_code == 0
        audit_data = json.loads(r_bad_html.output)
        assert audit_data["passed"] is False
        assert audit_data["verdict"] == "[未通过] FAIL"
        assert audit_data["issue_count"] == 1

        # 守卫 1：不存在文件或目录 -> NotFoundError(202)
        for bad_target in (str(tmp_path / "missing.html"), str(tmp_path)):
            r_nf = runner.invoke(app, ["accessibility", "audit-html", "--file", bad_target])
            assert r_nf.exit_code == 1
            assert isinstance(r_nf.exception, NotFoundError)
            assert r_nf.exception.code == "EXCEPTION_202"

        # 守卫 2：超 2 MiB -> ValidationError(201)
        huge_file = tmp_path / "huge.html"
        huge_file.write_bytes(b"a" * (2 * 1024 * 1024 + 1))
        r_huge = runner.invoke(app, ["accessibility", "audit-html", "--file", str(huge_file)])
        assert r_huge.exit_code == 1
        assert isinstance(r_huge.exception, ValidationError)
        assert r_huge.exception.code == "EXCEPTION_201"

        # 守卫 3：非 UTF-8 编码 -> ValidationError(201)
        bad_utf8 = tmp_path / "bad_utf8.html"
        bad_utf8.write_bytes(b"\xff\xfe<p>broken</p>")
        r_utf8 = runner.invoke(app, ["accessibility", "audit-html", "--file", str(bad_utf8)])
        assert r_utf8.exit_code == 1
        assert isinstance(r_utf8.exception, ValidationError)
        assert r_utf8.exception.code == "EXCEPTION_201"

        # 守卫 4：无读权限 -> PermissionDeniedError(204)（monkeypatch os.open 防 CI root 假红）
        def _deny_open(path: Any, flags: int) -> int:
            raise PermissionError(f"permission denied: {path}")

        monkeypatch.setattr("src.interfaces.cli.controllers.accessibility_controller.os.open", _deny_open)
        r_perm = runner.invoke(app, ["accessibility", "audit-html", "--file", str(bad_file)])
        assert r_perm.exit_code == 1
        assert isinstance(r_perm.exception, PermissionDeniedError)
        assert r_perm.exception.code == "EXCEPTION_204"
        monkeypatch.undo()

        # 守卫 5：含 NUL 字节或空路径 -> ValidationError(201) 防泄漏内置 ValueError
        for invalid_path in ("", f"{bad_file}\x00.html"):
            r_nul = runner.invoke(app, ["accessibility", "audit-html", "--file", invalid_path])
            assert r_nul.exit_code == 1
            assert isinstance(r_nul.exception, ValidationError)
            assert r_nul.exception.code == "EXCEPTION_201"
            assert r_nul.exception.context.get("reason") == "invalid_path"

        # 守卫 6：TOCTOU 有界读超限（fstat 报 0 字节但实际流超 2 MiB）-> ValidationError(201)
        real_fstat = os.fstat

        class _ZeroSizeStat:
            def __init__(self, orig: os.stat_result) -> None:
                self.st_mode = orig.st_mode
                self.st_size = 0

        monkeypatch.setattr(
            "src.interfaces.cli.controllers.accessibility_controller.os.fstat",
            lambda fd: _ZeroSizeStat(real_fstat(fd)),
        )
        r_toctou = runner.invoke(app, ["accessibility", "audit-html", "--file", str(huge_file)])
        assert r_toctou.exit_code == 1
        assert isinstance(r_toctou.exception, ValidationError)
        assert r_toctou.exception.code == "EXCEPTION_201"
        assert r_toctou.exception.context.get("reason") == "file_too_large"
        monkeypatch.undo()

        # 守卫 7：os.open 通用 OSError -> ValidationError(201)
        def _fail_oserror(path: Any, flags: int) -> int:
            raise OSError("io failure")

        monkeypatch.setattr("src.interfaces.cli.controllers.accessibility_controller.os.open", _fail_oserror)
        r_io = runner.invoke(app, ["accessibility", "audit-html", "--file", str(bad_file)])
        assert r_io.exit_code == 1
        assert isinstance(r_io.exception, ValidationError)
        assert r_io.exception.code == "EXCEPTION_201"
        monkeypatch.undo()

        # table / pretty 扁平摘要渲染无 Python repr 噪声（合规空列表以 "-" 占位）
        for fmt_name in ("table", "pretty"):
            r_bad_tbl = runner.invoke(
                app,
                ["accessibility", "audit-html", "--file", str(bad_file), "--format", fmt_name],
            )
            assert r_bad_tbl.exit_code == 0
            assert "wcag-1.1.1-img-alt" in r_bad_tbl.output
            assert "{'rule_id':" not in r_bad_tbl.output

            r_good_tbl = runner.invoke(
                app,
                ["accessibility", "audit-html", "--file", str(good_file), "--format", fmt_name],
            )
            assert r_good_tbl.exit_code == 0
            assert "[通过] PASS" in r_good_tbl.output

        # 非法 --level -> ValidationError(201)
        r_lvl = runner.invoke(app, ["accessibility", "audit-html", "--file", str(bad_file), "--level", "A"])
        assert r_lvl.exit_code == 1
        assert isinstance(r_lvl.exception, ValidationError)

    @pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="当前平台不支持 POSIX FIFO 命名管道")
    def test_audit_html_fifo_nonblocking_returns_not_found_immediately(self, tmp_path: Path) -> None:
        """真实 POSIX FIFO 管道经 O_NONBLOCK 打开立即返回 NotFoundError(202) 零阻塞。"""
        fifo_path = tmp_path / "pipe.html"
        os.mkfifo(fifo_path)
        app = create_cli_app(_make_offline_resolver())
        runner = CliRunner()
        res = runner.invoke(app, ["accessibility", "audit-html", "--file", str(fifo_path)])
        assert res.exit_code == 1
        assert isinstance(res.exception, NotFoundError)
        assert res.exception.code == "EXCEPTION_202"

    async def test_run_coro_inside_running_loop_raises_without_unawaited_warning(self) -> None:
        """在已运行事件循环内调用 _run_coro 提前抛 RuntimeError，不构造未 await 协程。"""
        from src.interfaces.cli.controllers.accessibility_controller import _run_coro

        called = False

        async def _sample() -> int:
            nonlocal called
            called = True
            return 1

        with pytest.raises(RuntimeError):
            _run_coro(_sample)
        assert called is False

    def test_shared_yes_and_cost_budget_guards(self) -> None:
        """6 项共享选项完备：--yes 缺预算拒、预算 0 与正数通过、非法/NaN/Inf/负预算抛 201。"""
        app = create_cli_app(_make_offline_resolver())
        runner = CliRunner()

        r_no_budget = runner.invoke(app, ["accessibility", "tokens", "--yes", "--dry-run"])
        assert r_no_budget.exit_code == 1
        assert isinstance(r_no_budget.exception, ValidationError)

        for ok_budget in ("0", "1.50"):
            r_ok = runner.invoke(
                app, ["accessibility", "tokens", "--yes", "--cost-budget", ok_budget, "--dry-run", "--format", "json"]
            )
            assert r_ok.exit_code == 0

        for bad_budget in ("abc", "NaN", "Infinity", "-1", "-0.01"):
            r_bad = runner.invoke(app, ["accessibility", "tokens", "--yes", "--cost-budget", bad_budget, "--dry-run"])
            assert r_bad.exit_code == 1
            assert isinstance(r_bad.exception, ValidationError)
            assert r_bad.exception.code == "EXCEPTION_201"

    def test_read_html_file_bounded_exact_limit_and_fdopen_error_closes_fd(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """恰好等于 max_bytes 放行，且 os.fdopen 自身抛 OSError 时严格关闭已打开 fd 零泄漏。"""
        from src.interfaces.cli.controllers.accessibility_controller import _read_html_file_bounded

        exact = tmp_path / "exact.html"
        exact.write_bytes(b"<p>exact-16b</p>")
        assert _read_html_file_bounded(str(exact), 16) == "<p>exact-16b</p>"

        closed_fds: list[int] = []
        real_close = os.close

        def _spy_close(fd: int) -> None:
            closed_fds.append(fd)
            real_close(fd)

        def _fail_fdopen(fd: int, mode: str) -> Any:
            raise OSError("fdopen failed")

        monkeypatch.setattr("src.interfaces.cli.controllers.accessibility_controller.os.close", _spy_close)
        monkeypatch.setattr("src.interfaces.cli.controllers.accessibility_controller.os.fdopen", _fail_fdopen)
        with pytest.raises(ValidationError) as exc_info:
            _read_html_file_bounded(str(exact), 64)
        assert exc_info.value.code == "EXCEPTION_201"
        assert len(closed_fds) == 1


class TestAccessibilityCliStartupLightweight:
    """W-10 承载类：双子进程 sys.modules 启动轻量守卫。"""

    def test_full_cli_app_import_excludes_heavy_web_and_parser_modules(self) -> None:
        """子进程 1：全量 create_cli_app 零加载 fastapi/pydantic/bs4/lxml/sqlalchemy/reportlab/accessibility 重模块。"""
        code = """
import json, sys
from src.interfaces.cli.main import create_cli_app
app = create_cli_app(lambda _: None)
forbidden = [
    "fastapi",
    "pydantic",
    "bs4",
    "lxml",
    "sqlalchemy",
    "reportlab",
    "src.interfaces.api.accessibility",
    "src.application.services.accessibility_service",
    "src.domain.services.wcag_compliance_service",
    "src.domain.value_objects.accessibility",
]
loaded = [m for m in forbidden if m in sys.modules]
print(json.dumps(loaded))
"""
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60)
        loaded = json.loads(proc.stdout.strip())
        assert loaded == [], f"create_cli_app 启动路径意外加载重模块: {loaded}"

    def test_accessibility_cli_modules_alone_exclude_domain_services_and_value_objects(self) -> None:
        """子进程 2：独立导入无障碍 4 个接口模块零加载 src.domain.services 与 src.domain.value_objects。"""
        code = """
import json, sys
from src.interfaces.adapters.accessibility_adapter import AccessibilityAdapter
from src.interfaces.cli.formatters import accessible_formatter
from src.interfaces.cli.controllers import accessibility_controller
from src.interfaces.cli.commands.accessibility_commands import build_app
_ = (AccessibilityAdapter, accessible_formatter, accessibility_controller, build_app(lambda _: None))
forbidden = [
    "src.domain.services",
    "src.domain.value_objects",
    "src.application.ports.accessibility",
]
loaded = [m for m in forbidden if m in sys.modules]
print(json.dumps(loaded))
"""
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60)
        loaded = json.loads(proc.stdout.strip())
        assert loaded == [], f"无障碍 CLI/适配器模块顶层意外触发领域/应用级联导入: {loaded}"
