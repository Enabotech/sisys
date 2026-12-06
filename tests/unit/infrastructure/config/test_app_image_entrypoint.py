"""Story 7-3 — 应用镜像入口脚本的行为与形态测试（宿主可直接运行的三条路径）.

子进程运行 ``scripts/entrypoint.sh``：带参 → 原样执行；占位模式 → 经 ``SISYS_APP_LISTEN_PORT`` 在空闲端口
起服务、任意 GET 返回 200，收尾终止并等待退出；非法模式 → 非零退出且 stderr 含合法取值。REST 路径以文本
断言锁定命令形态（镜像外的宿主没有 ``/app/.venv``，不能实跑）。模式取值经子进程环境变量传入，不改进程级环境。
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "entrypoint.sh"
_REST_COMMAND = "/app/.venv/bin/python -m uvicorn src.entrypoints.api_app:create_app --factory"


def _free_port() -> int:
    """取一个本机当前空闲的回环端口（绑定后立即释放）."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _child_env(**overrides: str) -> dict[str, str]:
    """子进程环境：剥掉进程内残留的 SISYS_* 取值，再叠加用例给定的模式与端口."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("SISYS_")}
    environment.update(overrides)
    return environment


def _run(*args: str, timeout: float = 30.0, **env: str) -> subprocess.CompletedProcess[str]:
    """同步运行入口脚本."""
    return subprocess.run(
        ["bash", str(_SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=_child_env(**env),
    )


def _wait_http_ok(port: int, timeout: float = 10.0) -> bool:
    """轮询至占位服务对任意 GET 返回 200（或超时）."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/any/path", timeout=1) as response:
                if response.status == 200:
                    return True
        except OSError:
            time.sleep(0.1)
    return False


def _script_text() -> str:
    """入口脚本文本."""
    return _SCRIPT.read_text(encoding="utf-8")


def _code_text() -> str:
    """剔除注释行后的脚本文本（命令形态的断言不得被注释满足）."""
    return "\n".join(line for line in _script_text().splitlines() if not line.lstrip().startswith("#"))


def _branch_body(marker: str) -> str:
    """取含 marker 的分支行到下一同级分支（else/elif/fi）之间的脚本体."""
    text = _script_text()
    start = text.index(marker)
    start = text.rfind("\n", 0, start) + 1
    tail = text[start:]
    match = re.search(r"\n    (?:else|elif|fi)\b", tail)
    return tail[: match.start()] if match else tail


class TestEntrypointBehaviour:
    """三条宿主可达路径：带参、占位模式、非法模式."""

    def test_arguments_are_executed_as_is(self) -> None:
        """带参 → 原样执行、退出 0 且输出含 ok（环境检查日志也写 stdout，不断言输出恰为 ok）."""
        result = _run("echo", "ok")
        assert result.returncode == 0, result.stderr
        assert "ok" in result.stdout

    def test_placeholder_mode_serves_any_get_on_configured_port(self) -> None:
        """显式占位模式 → 在 SISYS_APP_LISTEN_PORT 指定的空闲端口起服务、任意路径 GET 返回 200；收尾终止并等待退出."""
        port = _free_port()
        process = subprocess.Popen(
            ["bash", str(_SCRIPT)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=_child_env(SISYS_ENTRYPOINT_MODE="placeholder", SISYS_APP_LISTEN_PORT=str(port)),
        )
        try:
            assert _wait_http_ok(port), "占位服务未在指定端口就绪"
            assert process.poll() is None, "占位服务应持续运行"
        finally:
            process.terminate()
            process.wait(timeout=10)
        assert process.poll() is not None

    def test_invalid_mode_exits_nonzero_and_names_valid_values(self) -> None:
        """非法模式 → 立即以非零退出，stderr 说明合法取值与收到的取值."""
        result = _run(SISYS_ENTRYPOINT_MODE="bogus", timeout=15.0)
        assert result.returncode != 0
        assert "placeholder" in result.stderr, result.stderr
        assert "bogus" in result.stderr, result.stderr


class TestEntrypointText:
    """REST 路径与守卫的文本形态（REST 不能在宿主实跑）."""

    def test_script_passes_bash_syntax_check(self) -> None:
        """bash -n 语法检查通过."""
        result = subprocess.run(["bash", "-n", str(_SCRIPT)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr

    def test_rest_branch_command_shape(self) -> None:
        """缺省分支启动 uvicorn 应用工厂：python -m、工厂导入、0.0.0.0、端口变量、--no-proxy-headers."""
        text = _code_text()
        assert _REST_COMMAND in text
        assert '--host 0.0.0.0 --port "${SISYS_APP_LISTEN_PORT:-8080}" --no-proxy-headers' in text, text

    def test_placeholder_branch_reads_same_port_variable(self) -> None:
        """占位分支读取与 REST 相同的端口变量（不硬编码端口）."""
        body = _branch_body('= "placeholder"')
        assert "SISYS_APP_LISTEN_PORT" in body, body
        assert not re.search(r"['\"]8080['\"]", body), body

    def test_placeholder_branch_is_guarded_by_explicit_mode(self) -> None:
        """占位分支只在 SISYS_ENTRYPOINT_MODE 显式为 placeholder 时进入."""
        assert re.search(r'\$\{SISYS_ENTRYPOINT_MODE[^}]*\}"\s*=\s*"placeholder"', _script_text())

    def test_directory_probe_for_app_is_gone(self) -> None:
        """不再以 /app/src/app 目录存在与否决定启动形态."""
        assert "/app/src/app" not in _script_text()

    def test_error_log_writes_to_stderr(self) -> None:
        """log_error 写 stderr（stdout 留给正常输出）."""
        body = _branch_body("log_error()")
        assert ">&2" in body, body
