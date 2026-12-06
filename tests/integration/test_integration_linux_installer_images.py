"""Story 7-3 — Linux 安装包 compose 服务定义与真实镜像的一致性核对.

安装包的 compose 从未在实机启动过，四处「配置与镜像实际能力不符」的存量缺陷（非法启动参数、未声明的设置、
健康检查用了镜像里没有的工具）由实机验收暴露。本文件以本机已有的真实镜像逐项核对：

- 每个带健康检查的服务，其探测命令所用的工具在该服务镜像内存在
- 出过缺陷的三个服务（minio / qdrant / neo4j）以 compose 里的环境变量与启动命令真实启动一次，
  compose 里的健康检查命令在容器内执行通过

Docker daemon 或镜像不在本机时动态 ``pytest.skip``（不在测试里拉镜像）；探测容器自包含（启动 → 核对 → 删除）。
"""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml

_COMPOSE = Path(__file__).resolve().parents[2] / "delivery" / "sisys-linux-installer" / "linux" / "docker-compose.yml"

pytestmark = [pytest.mark.integration, pytest.mark.docker]

# compose 环境变量里无缺省的 ${VAR}（安装时由安装脚本生成的凭据）的探测取值——容器启动只要求非空
_PROBE_SECRET = "installer-probe-password"  # pragma: allowlist secret
# 以 compose 的环境变量与启动命令真实启动并核对探测命令的服务（实机验收暴露缺陷的三个）
_STARTUP_PROBED_SERVICES = ("minio", "qdrant", "neo4j")
_STARTUP_TIMEOUT_SECONDS = 180.0

_VARIABLE_WITH_DEFAULT = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-([^}]*)\}")
_VARIABLE_WITHOUT_DEFAULT = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")


def _services() -> dict[str, dict[str, Any]]:
    """安装包 compose 的服务表."""
    compose: dict[str, Any] = yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))
    services: dict[str, dict[str, Any]] = compose["services"]
    return services


def _expand(value: str) -> str:
    """compose 取值里的 ${VAR:-缺省} 取缺省，无缺省的 ${VAR} 取探测用测试值."""
    return _VARIABLE_WITHOUT_DEFAULT.sub(_PROBE_SECRET, _VARIABLE_WITH_DEFAULT.sub(r"\1", value))


def _env_of(service: dict[str, Any]) -> dict[str, str]:
    """服务环境变量 → 取值（兼容 list 与 map 两种书写形态）."""
    environment = service.get("environment") or {}
    if isinstance(environment, list):
        return dict(item.split("=", 1) for item in environment)
    return {key: str(value) for key, value in environment.items()}


def _healthchecked_services() -> list[tuple[str, str]]:
    """带健康检查的服务 → (服务名, 镜像)，按服务名排序（参数化取值在收集时读取 compose）."""
    pairs = [(name, _expand(str(service["image"]))) for name, service in _services().items() if "healthcheck" in service]
    return sorted(pairs)


def _probe_tool(test: list[str]) -> str:
    """健康检查命令依赖的工具：CMD 取首个词，CMD-SHELL 取命令行里被调用的首个命令."""
    if test[0] == "CMD":
        return test[1]
    return shlex.split(test[1])[0]


def _require_docker() -> None:
    """Docker daemon 不可用时跳过（动态 pytest.skip）."""
    if shutil.which("docker") is None:
        pytest.skip("本机没有 docker")
    result = subprocess.run(
        ["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True, timeout=60
    )
    if result.returncode != 0:
        pytest.skip(f"Docker daemon 不可用：{result.stderr.strip()}")


def _image_present(image: str) -> bool:
    """镜像已在本机（只查存在性，不触发拉取）."""
    result = subprocess.run(["docker", "image", "inspect", image], capture_output=True, text=True, timeout=60)
    return result.returncode == 0


@contextmanager
def _isolated_network() -> Iterator[str]:
    """临时 internal 网络：容器能解析自身主机名（Neo4j 启动时取本机地址）且不出外网；退出上下文时删除."""
    name = f"sisys-installer-probe-net-{uuid.uuid4().hex[:8]}"
    subprocess.run(["docker", "network", "create", "--internal", name], check=True, capture_output=True, text=True, timeout=60)
    try:
        yield name
    finally:
        subprocess.run(["docker", "network", "rm", name], capture_output=True, text=True, timeout=60)


@contextmanager
def _started(service: dict[str, Any], image: str, network: str) -> Iterator[str]:
    """以 compose 的环境变量与启动命令在隔离网络上启动一个探测容器；退出上下文时连同匿名卷一并删除."""
    name = f"sisys-installer-probe-{uuid.uuid4().hex[:12]}"
    options: list[str] = []
    for key, value in _env_of(service).items():
        options += ["-e", f"{key}={_expand(value)}"]
    command = shlex.split(_expand(str(service.get("command") or "")))
    subprocess.run(
        ["docker", "run", "-d", "--name", name, "--network", network, *options, image, *command],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )
    try:
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, text=True, timeout=120)


def _exit_code_if_stopped(name: str) -> int | None:
    """容器已退出时返回退出码，仍在运行返回 None."""
    result = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", name],
        capture_output=True,
        text=True,
        timeout=60,
    )
    fields = result.stdout.split()
    return int(fields[1]) if len(fields) == 2 and fields[0] == "exited" else None


def _run_probe(name: str, probe: list[str]) -> subprocess.CompletedProcess[str]:
    """在容器内按 compose 的健康检查写法执行一次探测."""
    command = probe[1:] if probe[0] == "CMD" else ["sh", "-c", probe[1]]
    return subprocess.run(["docker", "exec", name, *command], capture_output=True, text=True, timeout=60)


def _logs_tail(name: str, lines: int = 8) -> str:
    """容器日志的末尾若干行（失败原因所在）."""
    result = subprocess.run(["docker", "logs", "--tail", str(lines), name], capture_output=True, text=True, timeout=60)
    return (result.stdout + result.stderr).strip()


def _wait_for_probe(name: str, probe: list[str]) -> str:
    """轮询到探测命令通过返回空串；容器退出、探测工具缺失或超时返回原因."""
    deadline = time.monotonic() + _STARTUP_TIMEOUT_SECONDS
    last = ""
    while time.monotonic() < deadline:
        exit_code = _exit_code_if_stopped(name)
        if exit_code is not None:
            return f"容器启动后退出（退出码 {exit_code}）"
        result = _run_probe(name, probe)
        if result.returncode == 0:
            return ""
        # 「|| exit 1」写法会把「命令不存在」的退出码 127 改写成 1——工具缺失只能按 shell 的报错文本判定
        if "not found" in result.stderr or "No such file" in result.stderr:
            return f"探测命令所依赖的工具在镜像内不存在：{result.stderr.strip()}"
        last = f"{result.stdout.strip()} {result.stderr.strip()}".strip()
        time.sleep(2)
    return f"{_STARTUP_TIMEOUT_SECONDS:.0f} 秒内探测未通过：{last}"


class TestHealthcheckToolExists:
    """健康检查所用工具在该服务的镜像内存在（实机验收：Qdrant 镜像没有 curl、Neo4j 镜像没有 nc，容器恒 unhealthy）."""

    @pytest.mark.parametrize(("service", "image"), _healthchecked_services())
    def test_tool_is_in_image(self, service: str, image: str) -> None:
        """compose 里的探测命令所用的工具在镜像内可被找到."""
        _require_docker()
        if not _image_present(image):
            pytest.skip(f"镜像不在本机：{image}")
        tool = _probe_tool(_services()[service]["healthcheck"]["test"])
        result = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--entrypoint",
                "sh",
                image,
                "-c",
                f"command -v {shlex.quote(tool)}",
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert result.returncode == 0, f"{service} 的健康检查依赖 {tool}，但 {image} 内没有：{result.stderr.strip()}"


class TestStartupProbe:
    """以 compose 的环境变量与启动命令真实启动后，compose 里的健康检查命令在容器内执行通过."""

    @pytest.mark.parametrize("service", _STARTUP_PROBED_SERVICES)
    def test_service_starts_and_passes_its_healthcheck(self, service: str) -> None:
        """容器不退出，且健康检查命令在容器内执行成功."""
        _require_docker()
        definition = _services()[service]
        image = _expand(str(definition["image"]))
        if not _image_present(image):
            pytest.skip(f"镜像不在本机：{image}")
        with _isolated_network() as network, _started(definition, image, network) as name:
            failure = _wait_for_probe(name, definition["healthcheck"]["test"])
            logs = _logs_tail(name) if failure else ""
        assert not failure, f"{service}：{failure}\n{logs}"
