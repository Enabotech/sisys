"""Story 7-3 — Linux 安装包收口的静态与行为断言（纯文件解析 + 加载副本的子 shell 行为）.

载体：``delivery/sisys-linux-installer``。compose、Traefik 静态配置与 ``.env.example`` 以 ``yaml.safe_load``
解析；安装脚本与验证脚本的文本以逐字断言锁定（守护正则自身由样本自检）；行为断言在临时目录生成加载副本
（按行首模式改写六处副作用）后 ``source``，外部命令以 shell 函数替身顶替（先于加载副本在同一个 bash 里
``source``——不依赖临时目录可执行：CI 的 job 容器把 ``/tmp`` 挂成 noexec 的 tmpfs）；验证脚本另有行为用例
（脚本副本经 ``source`` 运行，替身覆盖 ``docker ps/inspect/exec/port`` 与 ``curl``，Neo4j 端口探测由进程内
监听器承接）——不得写 ``/opt/sisys`` 与 ``/var/log/sisys``。
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.routing import APIRoute

_ROOT = Path(__file__).resolve().parents[4]
_INSTALLER = _ROOT / "delivery" / "sisys-linux-installer"
_COMPOSE = _INSTALLER / "linux" / "docker-compose.yml"
_INSTALL_SH = _INSTALLER / "linux" / "install.sh"
_VERIFY_SH = _INSTALLER / "tests" / "verify_install.sh"
_ENV_EXAMPLE = _INSTALLER / "linux" / ".env.example"
_TRAEFIK_YML = _INSTALLER / "linux" / "configs" / "traefik" / "traefik.yml"

# Dev Notes「Linux 安装包运行契约」映射表——compose 内取值（逐字）
_APP_ENV_CONTRACT: dict[str, str] = {
    "POSTGRES_HOST": "sisys-postgres",
    "POSTGRES_PORT": "5432",
    "POSTGRES_DATABASE": "sisys",
    "POSTGRES_USERNAME": "sisys",
    "POSTGRES_PASSWORD": "${POSTGRES_PASSWORD}",
    "REDIS_HOST": "sisys-redis",
    "REDIS_PORT": "6379",
    "QDRANT_HOST": "sisys-qdrant",
    "QDRANT_PORT": "6333",
    "MINIO_HOST": "sisys-minio",
    "MINIO_API_PORT": "9000",
    "MINIO_ROOT_USER": "${MINIO_ROOT_USER:-sisysadmin}",
    "MINIO_ROOT_PASSWORD": "${MINIO_ROOT_PASSWORD}",
    "NEO4J_HOST": "sisys-neo4j",
    "NEO4J_BOLT_PORT": "7687",
    "NEO4J_USERNAME": "neo4j",
    "NEO4J_PASSWORD": "${NEO4J_PASSWORD}",
    "RABBITMQ_HOST": "sisys-rabbitmq",
    "RABBITMQ_PORT": "5672",
    "RABBITMQ_USERNAME": "${RABBITMQ_USERNAME}",
    "RABBITMQ_PASSWORD": "${RABBITMQ_PASSWORD}",
    "JWT_SECRET_KEY": "${JWT_SECRET_KEY}",
    "JWT_ISSUER": "sisys",
    "JWT_AUDIENCE": "sisys-api",
    "GATEWAY_TRUSTED_PROXIES": "${SISYS_TRAEFIK_IP:-172.31.250.250}/32",
    "GATEWAY_DOCS_ENABLED": "${GATEWAY_DOCS_ENABLED:-false}",
    "REDIS_MAX_CONNECTIONS": "512",
    "GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE": "${GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE:-600}",
    "GATEWAY_RATE_LIMIT_IP_BURST": "${GATEWAY_RATE_LIMIT_IP_BURST:-200}",
    "GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE": "${GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE:-20}",
    "GATEWAY_RATE_LIMIT_AUTH_BURST": "${GATEWAY_RATE_LIMIT_AUTH_BURST:-10}",
    "TZ": "Asia/Shanghai",
}
_LEGACY_APP_ENV_KEYS = (
    "DATABASE_URL",
    "REDIS_URL",
    "QDRANT_URL",
    "MINIO_ENDPOINT",
    "MINIO_ACCESS_KEY",
    "MINIO_SECRET_KEY",
    "NEO4J_URI",
    "NEO4J_USER",
    "SISYS_ADMIN_PASSWORD",
)


def _search(pattern: str, text: str, flags: int = 0) -> re.Match[str]:
    """断言命中后的匹配对象（未命中以断言失败报出模式）."""
    match = re.search(pattern, text, flags)
    assert match is not None, f"未匹配到 {pattern!r}"
    return match


def _compose() -> dict[str, Any]:
    """安装包 compose 全文."""
    compose: dict[str, Any] = yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))
    return compose


def _service(name: str) -> dict[str, Any]:
    """compose 内指定服务."""
    services: dict[str, Any] = _compose()["services"]
    assert name in services, f"compose 缺 {name} 服务"
    service: dict[str, Any] = services[name]
    return service


def _env_of(service: dict[str, Any]) -> dict[str, str]:
    """服务环境变量 → 取值（兼容 list 与 map 两种书写形态；取值一律转字符串）."""
    environment = service.get("environment") or {}
    if isinstance(environment, list):
        pairs = [item.split("=", 1) for item in environment]
        return {key: value for key, value in pairs}
    return {key: str(value) for key, value in environment.items()}


def _depends_on(service: dict[str, Any]) -> dict[str, Any]:
    """服务 depends_on（兼容 list 与 map 形态；list 形态取值为 None）."""
    depends = service.get("depends_on") or {}
    if isinstance(depends, list):
        return {name: None for name in depends}
    return depends


class TestAppRuntimeContract:
    """compose 应用环境变量与「Linux 安装包运行契约」映射表逐字相等（循环 A）."""

    def test_app_env_equals_contract(self) -> None:
        """键集合与取值逐项等于映射表（含容器时区 TZ 一行）."""
        env = _env_of(_service("sisys-app"))
        assert env == _APP_ENV_CONTRACT

    def test_legacy_env_keys_are_gone(self) -> None:
        """旧键名零残留（URL 形态与 SISYS_ADMIN_PASSWORD 都不再出现在应用环境变量）."""
        env = _env_of(_service("sisys-app"))
        for key in _LEGACY_APP_ENV_KEYS:
            assert key not in env, key

    def test_service_hosts_point_to_compose_services(self) -> None:
        """取值指向 compose 内可解析的主机名——每个 *_HOST 等于某个服务的 container_name（Docker DNS 解析容器名）."""
        services = _compose()["services"]
        hostnames = {service["container_name"] for service in services.values()}
        env = _env_of(services["sisys-app"])
        for key in ("POSTGRES_HOST", "REDIS_HOST", "QDRANT_HOST", "MINIO_HOST", "NEO4J_HOST", "RABBITMQ_HOST"):
            assert env[key] in hostnames, key


class TestRabbitmqService:
    """RabbitMQ 服务（循环 A）：REST 启动的硬依赖，随安装包落位."""

    def test_service_image_without_host_port(self) -> None:
        """镜像 rabbitmq:3.13-management；不映射宿主端口（运维访问经 SSH 隧道）."""
        rabbitmq = _service("rabbitmq")
        assert rabbitmq["image"].endswith("rabbitmq:3.13-management")
        assert "ports" not in rabbitmq

    def test_healthcheck_matches_reference_compose(self) -> None:
        """健康检查参数与 deploy/app/docker-compose.yml 的 rabbitmq 段逐项一致."""
        reference = yaml.safe_load((_ROOT / "deploy" / "app" / "docker-compose.yml").read_text(encoding="utf-8"))
        expected = reference["services"]["rabbitmq"]["healthcheck"]
        assert _service("rabbitmq")["healthcheck"] == expected

    def test_data_volume_mount_point(self) -> None:
        """容器内挂载点 /var/lib/rabbitmq，数据卷落在安装包数据目录的 rabbitmq 子目录."""
        rabbitmq = _service("rabbitmq")
        mounts = [str(volume).split(":")[1] for volume in rabbitmq["volumes"]]
        assert "/var/lib/rabbitmq" in mounts
        volume_name = next(
            str(volume).split(":")[0] for volume in rabbitmq["volumes"] if str(volume).endswith(":/var/lib/rabbitmq")
        )
        device = _compose()["volumes"][volume_name]["driver_opts"]["device"]
        assert device == "${SISYS_DATA_PATH:-/opt/sisys/data}/rabbitmq"

    def test_default_credentials_come_from_env(self) -> None:
        """默认用户、密码与 vhost 经 compose 变量注入（安装脚本生成凭据）."""
        env = _env_of(_service("rabbitmq"))
        assert env["RABBITMQ_DEFAULT_USER"] == "${RABBITMQ_USERNAME}"
        assert env["RABBITMQ_DEFAULT_PASS"] == "${RABBITMQ_PASSWORD}"
        assert env["RABBITMQ_DEFAULT_VHOST"] == "/"

    def test_app_depends_on_rabbitmq_healthy(self) -> None:
        """应用服务 depends_on rabbitmq 且要求健康."""
        assert _depends_on(_service("sisys-app")).get("rabbitmq") == {"condition": "service_healthy"}

    def test_install_script_creates_rabbitmq_data_dir(self) -> None:
        """install.sh 的数据目录创建清单含 rabbitmq."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        match = re.search(r'mkdir -p "\$DATA_DIR"/\{([^}]*)\}', text)
        assert match, '数据目录创建清单应保持 mkdir -p "$DATA_DIR"/{…} 形态'
        assert "rabbitmq" in [item.strip() for item in match.group(1).split(",")]

    def test_pull_list_contains_rabbitmq_image(self) -> None:
        """pull_images() 的镜像清单含 rabbitmq:3.13-management."""
        assert "rabbitmq:3.13-management" in _INSTALL_SH.read_text(encoding="utf-8")


_INFRASTRUCTURE_SERVICES = ("redis", "postgres", "qdrant", "minio", "neo4j")


def _label(service: dict[str, Any], key: str) -> str:
    """取 Traefik 路由标签的取值."""
    labels: list[str] = service["labels"]
    label = next(item for item in labels if item.startswith(f"{key}="))
    return label.split("=", 1)[1]


class TestExposureBoundary:
    """端口暴露边界（循环 B）：只经 Traefik 对外、只提供 IPv4 入口、基础设施只绑回环."""

    def test_app_publishes_no_host_port(self) -> None:
        """应用服务无宿主端口映射（应用端口不可直连）."""
        assert "ports" not in _service("sisys-app")

    @pytest.mark.parametrize("service", _INFRASTRUCTURE_SERVICES)
    def test_infrastructure_ports_bind_loopback(self, service: str) -> None:
        """Redis、PostgreSQL、Qdrant、MinIO、Neo4j 的端口映射以 127.0.0.1: 开头."""
        for mapping in _service(service)["ports"]:
            assert str(mapping).startswith("127.0.0.1:"), mapping

    def test_traefik_ports_bind_ipv4_all_interfaces(self) -> None:
        """Traefik 对外端口以 0.0.0.0: 开头（安装包只提供 IPv4 入口）."""
        ports = [str(mapping) for mapping in _service("traefik")["ports"]]
        assert ports == ["0.0.0.0:${TRAEFIK_HTTP_PORT:-80}:80", "0.0.0.0:${TRAEFIK_HTTPS_PORT:-443}:443"]

    def test_no_service_other_than_traefik_binds_all_interfaces(self) -> None:
        """除 Traefik 外没有绑定全部接口的端口映射."""
        for name, service in _compose()["services"].items():
            if name == "traefik":
                continue
            for mapping in service.get("ports") or []:
                assert str(mapping).startswith("127.0.0.1:"), (name, mapping)

    def test_rabbitmq_and_migrate_publish_no_port(self) -> None:
        """RabbitMQ 与一次性迁移容器都不映射宿主端口."""
        assert "ports" not in _service("rabbitmq")
        migrate = _compose()["services"].get("sisys-migrate")
        assert migrate is None or "ports" not in migrate


class TestTraefikConfiguration:
    """Traefik 路由与静态配置（循环 B）."""

    def test_app_router_enters_via_websecure_with_tls(self) -> None:
        """应用路由 entrypoints=websecure、tls=true，Host 取自 ${SISYS_HOST}."""
        app = _service("sisys-app")
        assert _label(app, "traefik.http.routers.sisys.entrypoints") == "websecure"
        assert _label(app, "traefik.http.routers.sisys.tls") == "true"
        assert _label(app, "traefik.http.routers.sisys.rule") == "Host(`${SISYS_HOST}`)"

    def test_static_config_declares_ping_and_redirect_without_dashboard(self) -> None:
        """traefik.yml 含 ping（绑定容器内 traefik 入口点）、web → websecure 重定向保留、dashboard 关闭."""
        config = yaml.safe_load(_TRAEFIK_YML.read_text(encoding="utf-8"))
        assert config["api"]["dashboard"] is False
        redirect = config["entryPoints"]["web"]["http"]["redirections"]["entryPoint"]
        assert redirect == {"to": "websecure", "scheme": "https"}
        assert config["entryPoints"]["traefik"]["address"] == ":8080"
        assert config["ping"]["entryPoint"] == "traefik"

    def test_traefik_healthcheck_uses_healthcheck_command(self) -> None:
        """Traefik 容器健康检查命令为 traefik healthcheck --ping."""
        assert _service("traefik")["healthcheck"]["test"] == ["CMD", "traefik", "healthcheck", "--ping"]

    def test_app_healthcheck_probes_gateway_health_route(self) -> None:
        """应用容器 healthcheck 探网关豁免的健康路由，且该路由在运行时路由表中."""
        from src.entrypoints.api_app import create_app

        healthcheck = _service("sisys-app")["healthcheck"]
        assert healthcheck["test"] == ["CMD-SHELL", "curl -f http://localhost:8080/api/v1/system/health || exit 1"]
        assert "/api/v1/system/health" in {route.path for route in create_app().routes if isinstance(route, APIRoute)}


class TestNetworkShape:
    """固定网段与静态地址（循环 B）：可信代理只含 Traefik 的前提."""

    def test_network_has_ipv4_only_fixed_subnet(self) -> None:
        """sisys-network 声明 ipam 子网、enable_ipv6: false 与 name."""
        network = _compose()["networks"]["sisys-network"]
        assert network["name"] == "sisys-network"
        assert network["enable_ipv6"] is False
        assert network["ipam"]["config"] == [{"subnet": "${SISYS_NETWORK_SUBNET:-172.31.250.0/24}"}]

    def test_traefik_has_static_ipv4_address(self) -> None:
        """Traefik 服务取静态 ipv4_address ${SISYS_TRAEFIK_IP:-172.31.250.250}."""
        assert _service("traefik")["networks"] == {"sisys-network": {"ipv4_address": "${SISYS_TRAEFIK_IP:-172.31.250.250}"}}

    def test_traefik_static_address_stays_above_dynamic_range(self) -> None:
        """Traefik 静态地址取网段高位——内置 IPAM 从网关后的首个地址起向上动态分配，低位静态地址会被先启动的容器占用
        （实机：.2 被 Neo4j 占用，Traefik 启动即 Address already in use）."""
        address = _service("traefik")["networks"]["sisys-network"]["ipv4_address"]
        assert int(_search(r"(\d+)\}$", address).group(1)) >= 200

    def test_traefik_address_default_is_identical_across_delivery_files(self) -> None:
        """compose 两处缺省、install.sh 的补缺值与 .env.example 示例四处的 Traefik 地址逐字一致."""
        address = _service("traefik")["networks"]["sisys-network"]["ipv4_address"]
        default = _search(r"\$\{SISYS_TRAEFIK_IP:-([0-9.]+)\}", address).group(1)
        assert f"GATEWAY_TRUSTED_PROXIES: ${{SISYS_TRAEFIK_IP:-{default}}}/32" in _COMPOSE.read_text(encoding="utf-8")
        assert f'env_file_ensure_key SISYS_TRAEFIK_IP "{default}"' in _INSTALL_SH.read_text(encoding="utf-8")
        assert f"SISYS_TRAEFIK_IP={default}" in _ENV_EXAMPLE.read_text(encoding="utf-8")


# ===================================================================
# 安装脚本的行为断言载体：临时目录内的加载副本 + shell 函数替身
# ===================================================================

# 按行首模式改写 install.sh 的六处副作用（与 sed 表达式逐字对应——文本守护用例锁定原文）
_SED_PROGRAM: tuple[str, ...] = (
    "/^if ! sudo -n true/,/^fi$/d",
    '/^main "\\$@"$/d',
    "/^trap cleanup /d",
    's#^readonly LOG_FILE=.*#LOG_FILE="$PWD/install.log"#',
    's#^readonly DATA_DIR=.*#DATA_DIR="$PWD/data"#',
    's#^readonly CRED_FILE=.*#CRED_FILE="$PWD/initial-credentials.txt"#',
)
_REWRITTEN_ANCHORS: tuple[str, ...] = (
    "if ! sudo -n true 2>/dev/null; then",
    'readonly LOG_FILE="/var/log/sisys/install.log"',
    'readonly DATA_DIR="/opt/sisys/data"',
    'readonly CRED_FILE="/opt/sisys/initial-credentials.txt"',
    "trap cleanup SIGINT SIGTERM",
    'main "$@"',
)

# 替身函数体（fixture 拼成 ``名称() { 函数体 }`` 写入 stubs.sh，先于加载副本 source）：函数优先于 PATH 查找，
# 命令替换、管道与 ``( … ) &`` 子 shell 均继承；函数体内不得用 exit / exec（会结束承载安装脚本的 bash）。
# sudo 原样执行其后的命令（真实 sudo 的 secure_path 不继承测试 PATH）；sleep 立即返回（STUB_SLEEP_RC 非空时
# 以该码返回，模拟被信号打断；STUB_SLEEP_MARKER 非空时落一个标记文件，供「先 starting、轮询一次后才健康」的
# 替身分支判断）；at 吞掉调度；hostname / openssl / ss / ip / docker / curl 由用例经 STUB_* 定制。
# docker：`--version` 恒有应答；`info` 在 STUB_DOCKER_INFO_FAIL 非空时失败；`inspect` 的组合格式
# 「运行状态|健康状态」按 STUB_DOCKER_UNHEALTHY 点名回 unhealthy、运行状态与 `ps` 清单对齐（清单非空且不含该容器
# 即 exited——停止的容器保留陈旧的 healthy，其余取 STUB_DOCKER_HEALTH / STUB_DOCKER_STATUS）；
# STUB_DOCKER_STARTING_ONCE 点名的容器在 sleep 标记出现之前回 running|starting；迁移容器的
# 「运行状态|退出码」取 STUB_DOCKER_MIGRATE_STATUS / STUB_DOCKER_MIGRATE_EXIT；`logs` 在 STUB_DOCKER_LOGS_RAW
# 非空时不带尾换行；`port` 按 STUB_DOCKER_PORT 输出、STUB_DOCKER_PORT_RC 非零模拟容器不存在；`exec` 回组件探测的应答
_STUBS: dict[str, str] = {
    "sudo": '"$@"',
    "sleep": (
        'if [ -n "${STUB_SLEEP_MARKER:-}" ]; then : > "$PWD/.slept"; fi\n'
        'if [ -n "${STUB_SLEEP_RC:-}" ]; then return "$STUB_SLEEP_RC"; fi\nreturn 0'
    ),
    "at": 'cat >/dev/null\necho "stub: scheduled"\nreturn 0',
    "hostname": (
        'if [ "$1" = "-I" ]; then printf "%s\\n" "${STUB_HOSTNAME_I:-192.168.1.10 10.0.0.5}"; else echo stubhost; fi\n'
    ),
    "openssl": (
        "# openssl rand -hex N → N 字节的十六进制串\n"
        'local bytes="${3:-16}"\n'
        'head -c "$bytes" /dev/urandom | od -An -tx1 | tr -d " \\n"\n'
        "echo"
    ),
    "ss": (
        'if [ -n "${STUB_SS_OUT:-}" ]; then printf "%b\\n" "$STUB_SS_OUT"; '
        'else echo "State Recv-Q Send-Q Local Address:Port Peer Address:Port Process"; fi'
    ),
    "ip": (
        'if [ "$1" = "-o" ]; then printf "%b\\n" "${STUB_IP_ROUTES:-'
        '192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.10\\n}"; '
        'else printf "%s\\n" "${STUB_IPV4:-192.168.1.10}"; fi'
    ),
    "docker": (
        'echo "docker $*" >> "$PWD/docker.calls"\n'
        'case " $* " in\n'
        '  *" --version "*) echo "Docker version 27.0.1, build 1234" ;;\n'
        '  *" info "*)\n'
        '    if [ -n "${STUB_DOCKER_INFO_FAIL:-}" ]; then echo "Cannot connect to the Docker daemon" >&2; return 1; fi ;;\n'
        '  *" network inspect "*)\n'
        '    if [ -n "${STUB_DOCKER_NETWORK:-}" ]; then printf "%s\\n" "$STUB_DOCKER_NETWORK"; '
        'else echo "Error: No such network" >&2; return 1; fi ;;\n'
        '  *" pull "*)\n'
        '    if [ -n "${STUB_DOCKER_PULL_FAIL:-}" ] && [[ " $* " == *" $STUB_DOCKER_PULL_FAIL "* ]]; then '
        'echo "pull failed" >&2; return 1; fi ;;\n'
        '  *" compose "*)\n'
        '    if [ -n "${STUB_DOCKER_UP_RC:-}" ]; then echo "up failed" >&2; return "$STUB_DOCKER_UP_RC"; fi ;;\n'
        '  *" ps "*) printf "%s\\n" "${STUB_DOCKER_PS:-}" ;;\n'
        '  *" inspect "*)\n'
        '    if [[ " $* " == *"sisys-migrate"* ]] && [ "${STUB_DOCKER_MIGRATE_EXISTS:-1}" = "0" ]; then '
        'echo "No such object" >&2; return 1; fi\n'
        '    if [[ " $* " == *"{{.State.Status}}|{{.State.ExitCode}}"* ]]; then\n'
        '      echo "${STUB_DOCKER_MIGRATE_STATUS:-exited}|${STUB_DOCKER_MIGRATE_EXIT:-0}";\n'
        '    elif [[ " $* " == *"{{.State.Status}}|{{.State.Health.Status}}"* ]]; then\n'
        '      local target="${*: -1}" state="${STUB_DOCKER_STATUS:-running}"\n'
        '      if [ -n "${STUB_DOCKER_PS:-}" ] && ! grep -qx "$target" <<< "$STUB_DOCKER_PS"; then state=exited; fi\n'
        '      if [ "$target" = "${STUB_DOCKER_STARTING_ONCE:-}" ] && [ ! -f "$PWD/.slept" ]; then\n'
        '        echo "running|starting"; return 0; fi\n'
        '      case " ${STUB_DOCKER_UNHEALTHY:-} " in\n'
        '        *" $target "*) echo "$state|unhealthy" ;;\n'
        '        *) echo "$state|${STUB_DOCKER_HEALTH:-healthy}" ;;\n'
        "      esac\n"
        '    elif [[ " $* " == *"{{.State.Health.Status}}"* ]]; then\n'
        '      case " ${STUB_DOCKER_UNHEALTHY:-} " in *" ${*: -1} "*) echo unhealthy ;; '
        '*) echo "${STUB_DOCKER_HEALTH:-healthy}" ;; esac\n'
        '    elif [[ " $* " == *"{{.State.ExitCode}}"* ]]; then echo "${STUB_DOCKER_MIGRATE_EXIT:-0}";\n'
        '    else echo "${STUB_DOCKER_MIGRATE_STATUS:-exited}"; fi ;;\n'
        '  *" logs "*)\n'
        '    if [ -n "${STUB_DOCKER_LOGS_RAW:-}" ]; then printf "%s" "${STUB_DOCKER_LOGS:-migration log line}"; '
        'else printf "%s\\n" "${STUB_DOCKER_LOGS:-migration log line}"; fi ;;\n'
        '  *" exec "*)\n'
        '    case " $* " in *" sisys-redis "*) echo PONG ;; '
        '*) echo "/var/run/postgresql:5432 - accepting connections" ;; esac ;;\n'
        '  *" port "*)\n'
        '    if [ -n "${STUB_DOCKER_PORT_RC:-}" ]; then echo "Error response from daemon: No such container" >&2; '
        'return "$STUB_DOCKER_PORT_RC"; fi\n'
        '    if [ -n "${STUB_DOCKER_PORT:-}" ]; then printf "%s\\n" "$STUB_DOCKER_PORT"; fi ;;\n'
        "esac\nreturn 0"
    ),
}

# 只在验证脚本的行为用例里追加的替身：组件健康端点探测（curl）缺省通过，STUB_CURL_FAIL 命中其值的调用失败
_VERIFY_STUBS: dict[str, str] = {
    "curl": ('if [ -n "${STUB_CURL_FAIL:-}" ] && [[ " $* " == *" $STUB_CURL_FAIL "* ]]; then return 22; fi\nreturn 0'),
}


@pytest.fixture
def installer_dir(tmp_path: Path) -> Path:
    """临时目录：加载副本、安装包 .env.example 与替身函数文件."""
    command = ["sed"]
    for expression in _SED_PROGRAM:
        command += ["-e", expression]
    loaded = subprocess.run([*command, str(_INSTALL_SH)], capture_output=True, text=True, check=True).stdout
    (tmp_path / "install.sh").write_text(loaded, encoding="utf-8")
    shutil.copy(_ENV_EXAMPLE, tmp_path / ".env.example")
    (tmp_path / "stubs.sh").write_text("".join(f"{name}() {{\n{body}\n}}\n" for name, body in _STUBS.items()), encoding="utf-8")
    return tmp_path


def _bash(cwd: Path, statements: str, **env: str) -> subprocess.CompletedProcess[str]:
    """运行一段 bash（source 替身函数与加载副本后执行 statements）."""
    environment = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        **env,
    }
    return subprocess.run(["bash", "-c", statements], cwd=cwd, env=environment, capture_output=True, text=True, timeout=120)


def _source(statements: str) -> str:
    """source 替身函数与加载副本并执行断言用语句（任一加载失败即整段失败）."""
    return f"source ./stubs.sh >/dev/null 2>&1; source ./install.sh >/dev/null 2>&1; {statements}"


def _after_setup(statements: str) -> str:
    """source 加载副本、静默跑完 setup_env_file（导出可见）后执行断言用语句."""
    return _source(f"setup_env_file >/dev/null 2>&1 && {statements}")


def _last_line(result: subprocess.CompletedProcess[str]) -> str:
    """stdout 的最后一个非空行（log 的终端输出与断言输出同在 stdout）."""
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _dotenv_of(tmp_path: Path) -> dict[str, str]:
    """读取临时目录内生成的 .env（逐行 KEY=VALUE，不做 shell 求值）."""
    result: dict[str, str] = {}
    for line in (tmp_path / ".env").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            result[key.strip()] = value
    return result


def _write_env(tmp_path: Path, content: str) -> None:
    """写入预置的 .env（权限 644——模拟 cp .env.example .env）."""
    (tmp_path / ".env").write_text(content, encoding="utf-8")
    (tmp_path / ".env").chmod(0o644)


_PORT_KEYS = (
    "TRAEFIK_HTTP_PORT",
    "TRAEFIK_HTTPS_PORT",
    "REDIS_PORT",
    "POSTGRES_PORT",
    "QDRANT_PORT",
    "MINIO_API_PORT",
    "MINIO_CONSOLE_PORT",
    "NEO4J_PORT",
)


class TestLoaderCopyAnchors:
    """加载副本的文本守护：被改写的六处在 install.sh 原文中逐字不变（原文改动时提醒同步载体）."""

    @pytest.mark.parametrize("anchor", _REWRITTEN_ANCHORS)
    def test_rewritten_anchor_is_verbatim(self, anchor: str) -> None:
        """每一处锚定行逐字存在于原文."""
        assert anchor in _INSTALL_SH.read_text(encoding="utf-8"), anchor

    def test_main_invocation_is_the_last_statement(self) -> None:
        """main "$@" 是末行（加载副本删除它后只留下函数定义）."""
        lines = [line for line in _INSTALL_SH.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert lines[-1] == 'main "$@"'

    def test_loaded_copy_has_no_side_effects_left(self, installer_dir: Path) -> None:
        """加载副本不含 sudo 预检、trap 与 main 调用，三处 readonly 已改到临时目录."""
        loaded = (installer_dir / "install.sh").read_text(encoding="utf-8")
        for fragment in ("sudo -n true", "trap cleanup", 'main "$@"', "/var/log/sisys", "/opt/sisys"):
            assert fragment not in loaded, fragment


class TestShellSyntax:
    """三个 shell 脚本 bash -n 通过."""

    @pytest.mark.parametrize(
        "relative",
        ["linux/install.sh", "linux/uninstall.sh", "tests/verify_install.sh"],
        ids=["install", "uninstall", "verify"],
    )
    def test_bash_n(self, relative: str) -> None:
        """bash -n 语法检查通过."""
        result = subprocess.run(["bash", "-n", str(_INSTALLER / relative)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


class TestEnvFileGeneration:
    """`.env` 不存在时生成凭据与网络配置；导出在函数返回后仍可见."""

    def test_fresh_env_file_contains_credentials_and_network(self, installer_dir: Path) -> None:
        """生成不少于 32 字符的 JWT_SECRET_KEY、数据库与 RabbitMQ 凭据，写入 SISYS_HOST / 网段 / Traefik 地址；权限 600."""
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stderr
        env = _dotenv_of(installer_dir)
        assert len(env["JWT_SECRET_KEY"]) >= 32
        for key in ("POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "NEO4J_PASSWORD", "RABBITMQ_USERNAME", "RABBITMQ_PASSWORD"):
            assert env[key], key
        assert env["SISYS_HOST"] == "sisys.local"
        assert env["SISYS_NETWORK_SUBNET"] == "172.31.250.0/24"
        assert env["SISYS_TRAEFIK_IP"] == "172.31.250.250"
        for key in _PORT_KEYS:
            assert env[key], key
        assert stat.S_IMODE((installer_dir / ".env").stat().st_mode) == 0o600
        assert "SISYS_APP_PORT" not in env

    def test_exports_survive_function_return(self, installer_dir: Path) -> None:
        """函数返回后，端口、密码、镜像三元组、SISYS_HOST、SERVER_IP、MINIO_CONSOLE_PORT、TRAEFIK_HTTPS_PORT 在环境中可见."""
        result = _bash(
            installer_dir,
            _after_setup(
                'printf "%s\\n" "$TRAEFIK_HTTP_PORT|$TRAEFIK_HTTPS_PORT|$REDIS_PORT|$MINIO_CONSOLE_PORT|$SISYS_HOST|'
                '$SERVER_IP|$SISYS_REGISTRY|$SISYS_IMAGE_PREFIX|$SISYS_IMAGE_TAG|$POSTGRES_PASSWORD"'
            ),
            STUB_IP_ROUTES="",
        )
        assert result.returncode == 0, result.stderr
        fields = _last_line(result).split("|")
        assert fields[0] == "80" and fields[1] == "443" and fields[2] == "6379" and fields[3] == "9001"
        assert fields[4] == "sisys.local" and fields[5] == "192.168.1.10"
        assert fields[6:9] == ["docker.io", "sisys", "latest"]
        assert fields[9]

    def test_server_ip_prefers_first_ipv4(self, installer_dir: Path) -> None:
        """hostname -I 以 IPv6 打头时取首个 IPv4（取到 IPv6 会让 curl --resolve 必败）."""
        result = _bash(
            installer_dir,
            _after_setup('printf "%s\\n" "$SERVER_IP"'),
            STUB_HOSTNAME_I="2001:db8::1 10.9.8.7 fe80::1",
            STUB_IP_ROUTES="",
        )
        assert _last_line(result) == "10.9.8.7", result.stderr

    def test_server_ip_falls_back_to_loopback_without_ipv4(self, installer_dir: Path) -> None:
        """没有 IPv4 则取 127.0.0.1."""
        result = _bash(
            installer_dir, _after_setup('printf "%s\\n" "$SERVER_IP"'), STUB_HOSTNAME_I="2001:db8::1", STUB_IP_ROUTES=""
        )
        assert _last_line(result) == "127.0.0.1", result.stderr


class TestEnvFileTopUp:
    """`.env` 已存在时只补缺失键、既有值原样保留；导出、打印与探测一律用 `.env` 的值."""

    _EXISTING = (
        "# SISYS 自动生成的环境配置\n"
        "SISYS_REGISTRY=registry.example.com\n"
        "SISYS_IMAGE_PREFIX=corp\n"
        "SISYS_IMAGE_TAG=v1.2.3\n"
        "TRAEFIK_HTTP_PORT=8081\n"
        "TRAEFIK_HTTPS_PORT=8443\n"
        "REDIS_PORT=6379\n"
        "POSTGRES_PORT=5432\n"
        "QDRANT_PORT=6333\n"
        "MINIO_API_PORT=9000\n"
        "MINIO_CONSOLE_PORT=9001\n"
        "NEO4J_PORT=7687\n"
        "POSTGRES_PASSWORD=Str0ng Pass\n"
        "MINIO_ROOT_PASSWORD=\n"
        "NEO4J_PASSWORD=neo-secret\n"
        "SERVER_IP=10.0.0.99\n"
    )

    def test_existing_values_are_preserved_and_only_missing_keys_filled(self, installer_dir: Path) -> None:
        """手改的端口、密码与镜像三元组原样保留；空值键（MINIO_ROOT_PASSWORD）与缺失键被补上；权限回到 600."""
        _write_env(installer_dir, self._EXISTING)
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stderr
        env = _dotenv_of(installer_dir)
        assert env["POSTGRES_PASSWORD"] == "Str0ng Pass"  # pragma: allowlist secret
        assert env["TRAEFIK_HTTP_PORT"] == "8081" and env["TRAEFIK_HTTPS_PORT"] == "8443"
        assert (env["SISYS_REGISTRY"], env["SISYS_IMAGE_PREFIX"], env["SISYS_IMAGE_TAG"]) == (
            "registry.example.com",
            "corp",
            "v1.2.3",
        )
        assert env["MINIO_ROOT_PASSWORD"], "空值键视为缺失并被补缺"
        assert env["NEO4J_PASSWORD"] == "neo-secret"  # pragma: allowlist secret
        for key in (
            "JWT_SECRET_KEY",
            "RABBITMQ_USERNAME",
            "RABBITMQ_PASSWORD",
            "SISYS_HOST",
            "SISYS_NETWORK_SUBNET",
            "SISYS_TRAEFIK_IP",
        ):
            assert env[key], key
        assert stat.S_IMODE((installer_dir / ".env").stat().st_mode) == 0o600

    def test_exports_and_prints_use_env_file_values(self, installer_dir: Path) -> None:
        """函数返回后导出的是 .env 里的值（8081），不是本函数的缺省计算值."""
        _write_env(installer_dir, self._EXISTING)
        result = _bash(installer_dir, _after_setup('printf "%s\\n" "$TRAEFIK_HTTP_PORT $POSTGRES_PASSWORD"'), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stderr
        assert _last_line(result) == "8081 Str0ng Pass", result.stdout

    def test_unquoted_value_with_spaces_is_exported_verbatim(self, installer_dir: Path) -> None:
        """未加引号的含空格值（不含 $）原样导出、安装不中止——逐键回读而非 source .env."""
        _write_env(installer_dir, self._EXISTING)
        result = _bash(installer_dir, _after_setup('printf "[%s]\\n" "$POSTGRES_PASSWORD"'), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stderr
        assert _last_line(result) == "[Str0ng Pass]"

    def test_server_ip_is_reprobed_and_overwritten(self, installer_dir: Path) -> None:
        """SERVER_IP 是宿主事实：每次运行重新探测并覆写 .env（地址变化后打印新地址）."""
        _write_env(installer_dir, self._EXISTING)
        result = _bash(
            installer_dir, _after_setup('printf "%s\\n" "$SERVER_IP"'), STUB_HOSTNAME_I="203.0.113.7", STUB_IP_ROUTES=""
        )
        assert _last_line(result) == "203.0.113.7", result.stderr
        assert _dotenv_of(installer_dir)["SERVER_IP"] == "203.0.113.7"

    @pytest.mark.parametrize(
        ("line", "label"),
        [
            ("POSTGRES_PASSWORD = value", "spaces-before-equals"),
            ("POSTGRES_PASSWORD='abc' # c", "trailing-comment-after-quotes"),
            ("POSTGRES_PASSWORD: v", "colon-separated"),
            ("POSTGRES_PASSWORD=abc # c", "trailing-comment"),
            ('POSTGRES_PASSWORD="a\\b"', "backslash-in-double-quotes"),  # pragma: allowlist secret
            ("POSTGRES_PASSWORD=$HOME", "unquoted-dollar"),
            ('POSTGRES_PASSWORD="a"b', "text-after-quotes"),
            ("POSTGRES_PASSWORD='a'b'", "unescaped-quote-inside"),
        ],
        ids=[
            "spaces-before-equals",
            "trailing-comment-after-quotes",
            "colon-separated",
            "trailing-comment",
            "backslash-in-double-quotes",
            "unquoted-dollar",
            "text-after-quotes",
            "unescaped-quote-inside",
        ],
    )
    def test_malformed_line_aborts_before_touching_values(self, installer_dir: Path, line: str, label: str) -> None:
        """形态预检：整行不在保守白名单内即 error_exit（提示改写、不自行猜测取值），不追加任何键."""
        _write_env(installer_dir, self._EXISTING + line + "\n")
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        assert result.returncode != 0, result.stdout
        combined = result.stdout + result.stderr
        assert "POSTGRES_PASSWORD" in combined and "无法按字面取值" in combined, combined
        assert "JWT_SECRET_KEY" not in _dotenv_of(installer_dir), "预检失败前不得补缺"

    @pytest.mark.parametrize(
        "line",
        [
            "POSTGRES_PASSWORD=Str0ng Pass",
            "NEO4J_PASSWORD='neo secret'",  # pragma: allowlist secret
            'MINIO_ROOT_PASSWORD="neo secret"',  # pragma: allowlist secret
            "JWT_SECRET_KEY=",
        ],
        ids=["bare", "single-quoted", "double-quoted", "empty"],
    )
    def test_whitelisted_shapes_pass_preflight(self, installer_dir: Path, line: str) -> None:
        """四种放行形态（裸值 / 单引号 / 双引号 / 空值）通过预检."""
        _write_env(installer_dir, self._EXISTING + line + "\n")
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stdout + result.stderr

    def test_image_defaults_come_from_environment_when_absent(self, installer_dir: Path) -> None:
        """镜像三元组：既有 .env 优先，其次同名环境变量，都没有才用缺省 docker.io."""
        _write_env(installer_dir, "SISYS_IMAGE_TAG=\n")
        result = _bash(
            installer_dir,
            _after_setup('printf "%s\\n" "$SISYS_REGISTRY/$SISYS_IMAGE_PREFIX/app:$SISYS_IMAGE_TAG"'),
            SISYS_REGISTRY="harbor.example.com",
            SISYS_IMAGE_PREFIX="team",
            STUB_IP_ROUTES="",
        )
        assert result.returncode == 0, result.stderr
        assert _last_line(result) == "harbor.example.com/team/app:latest", result.stdout
        assert _dotenv_of(installer_dir)["SISYS_IMAGE_TAG"] == "latest"


class TestPortAvoidance:
    """端口避让函数的三处存量硬伤与 SIGPIPE 潜伏缺陷."""

    def test_free_port_keeps_value(self, installer_dir: Path) -> None:
        """端口空闲 → 变量不变（首次调用不中止——nameref 写法在 set -e 下首次调用即报错）."""
        statements = _source('p=80; detect_and_resolve_ports p "81-90" "Traefik HTTP"; printf "%s\\n" "$p"')
        result = _bash(installer_dir, statements, STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stderr
        assert _last_line(result) == "80"

    def test_occupied_port_moves_to_first_free_in_range(self, installer_dir: Path) -> None:
        """端口被占 → 变量取区间内首个空闲端口."""
        ss_out = r"LISTEN 0 128 0.0.0.0:80 0.0.0.0:*\nLISTEN 0 128 0.0.0.0:81 0.0.0.0:*\n"
        statements = _source('p=80; detect_and_resolve_ports p "81-90" "Traefik HTTP"; printf "%s\\n" "$p"')
        result = _bash(installer_dir, statements, STUB_SS_OUT=ss_out)
        assert _last_line(result) == "82", result.stdout + result.stderr

    def test_exhausted_range_exits_with_error(self, installer_dir: Path) -> None:
        """区间占满 → error_exit（非零退出、消息含区间）."""
        ss_out = r"\n".join(f"LISTEN 0 128 0.0.0.0:{port} 0.0.0.0:*" for port in range(80, 91))
        statements = _source('p=80; detect_and_resolve_ports p "81-90" "Traefik HTTP"; printf "%s\\n" "$p"')
        result = _bash(installer_dir, statements, STUB_SS_OUT=ss_out)
        assert result.returncode != 0
        assert "81-90" in result.stdout + result.stderr

    def test_large_ss_output_does_not_trip_sigpipe(self, installer_dir: Path) -> None:
        """ss 输出 4000 行且目标端口在首行：grep -q 提前退出不得让管道以 141 误判端口空闲."""
        lines = ["LISTEN 0 128 0.0.0.0:80 0.0.0.0:*"] + [f"LISTEN 0 128 [::]:{20000 + i} [::]:*" for i in range(4000)]
        statements = _source('p=80; detect_and_resolve_ports p "81-90" "Traefik HTTP"; printf "%s\\n" "$p"')
        result = _bash(installer_dir, statements, STUB_SS_OUT=r"\n".join(lines))
        assert _last_line(result) == "81", result.stdout + result.stderr

    def test_avoidance_skipped_when_env_has_all_ports(self, installer_dir: Path) -> None:
        """.env 已存在且各端口键均有值时跳过端口避让（宿主端口全忙的重跑不被一个用不上的结果中止）."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        ss_out = r"\n".join(f"LISTEN 0 128 0.0.0.0:{port} 0.0.0.0:*" for port in range(1, 120))
        result = _bash(installer_dir, _after_setup('printf "%s\\n" "$TRAEFIK_HTTP_PORT"'), STUB_SS_OUT=ss_out)
        assert result.returncode == 0, result.stderr
        assert _last_line(result) == "8081"

    def test_ports_taken_earlier_in_the_run_count_as_occupied(self, installer_dir: Path) -> None:
        """同一趟内先定下的端口视为占用（它们此刻尚未监听，ss 看不见）：MinIO API 自 9000 避让到 9001 后，
        缺省取 9001 的 MinIO Console 继而避让到 9002；.env 里手工写成 6379 的 PostgreSQL 先登记，
        缺省取 6379 的 Redis 让开它."""
        _write_env(installer_dir, "POSTGRES_PORT=6379\n")
        result = _bash(
            installer_dir,
            _source("setup_env_file"),
            STUB_SS_OUT=r"LISTEN 0 128 0.0.0.0:9000 0.0.0.0:*",
            STUB_IP_ROUTES="",
        )
        assert result.returncode == 0, result.stdout + result.stderr
        env = _dotenv_of(installer_dir)
        assert (env["MINIO_API_PORT"], env["MINIO_CONSOLE_PORT"]) == ("9001", "9002")
        assert (env["REDIS_PORT"], env["POSTGRES_PORT"]) == ("6380", "6379")

    def test_port_present_in_env_is_kept_even_when_occupied(self, installer_dir: Path) -> None:
        """.env 里已有的端口取值原样保留（避让结果不写回）：宿主上已被占用也不改写，
        且不再打印「已自动改用」的告警——占用者可能是本项目上一次安装的容器，compose up -d 会原位替换."""
        _write_env(installer_dir, "REDIS_PORT=6379\n")
        ss_out = r"LISTEN 0 128 0.0.0.0:6379 0.0.0.0:*"
        result = _bash(installer_dir, _source("setup_env_file"), STUB_SS_OUT=ss_out, STUB_IP_ROUTES="")
        combined = result.stdout + result.stderr
        assert result.returncode == 0, combined
        assert _dotenv_of(installer_dir)["REDIS_PORT"] == "6379"
        assert "已自动改用" not in combined, combined

    def test_duplicate_ports_in_a_complete_env_abort_before_anything_is_written(self, installer_dir: Path) -> None:
        """.env 已含全部端口且有两键重复（跳过避让的分支）→ 写入之前中止并提示两两不同，不补任何键."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING.replace("NEO4J_PORT=7687", "NEO4J_PORT=6379"))
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "两两不同" in combined, combined
        assert "JWT_SECRET_KEY" not in _dotenv_of(installer_dir), "重复端口中止前不得补缺"

    @pytest.mark.parametrize(
        "value",
        ["abc", "8080abc", "-1", "70000", "0", "0080", '" 9001 "'],
        ids=["letters", "digits-and-letters", "negative", "above-65535", "zero", "leading-zero", "quoted-with-spaces"],
    )
    def test_invalid_port_value_in_env_aborts_before_writing(self, installer_dir: Path, value: str) -> None:
        """.env 里的端口不是 1~65535 的十进制整数 → 写入之前中止并指明键与取值（不校验会拖到 compose up 才失败，
        前导零与空白还会绕过判重与同趟占用登记）."""
        _write_env(installer_dir, f"REDIS_PORT={value}\n")
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "REDIS_PORT 取值非法" in combined and value.strip('"') in combined, combined
        assert "JWT_SECRET_KEY" not in _dotenv_of(installer_dir), "非法端口中止前不得补缺"

    def test_leading_zero_duplicate_is_caught_by_the_value_check(self, installer_dir: Path) -> None:
        """0080 与 80 是同一个端口：按取值校验在 0080 处即中止."""
        _write_env(installer_dir, 'TRAEFIK_HTTP_PORT=0080\nTRAEFIK_HTTPS_PORT="80"\n')
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "TRAEFIK_HTTP_PORT 取值非法: '0080'" in combined, combined

    def test_quoted_numeric_port_is_accepted_and_kept_as_written(self, installer_dir: Path) -> None:
        """带引号的合法端口通过校验，.env 里原样保留."""
        _write_env(installer_dir, 'REDIS_PORT="6380"\n')
        result = _bash(installer_dir, _after_setup('printf "%s\\n" "$REDIS_PORT"'), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == "6380"
        assert _dotenv_of(installer_dir)["REDIS_PORT"] == '"6380"'


class TestEnvFileWriting:
    """以字面值写 .env：取值往返原样；无法按字面保存的取值在写入之前中止."""

    @pytest.mark.parametrize("value", ["v1&2", "a|b", "a/b", "team.app"], ids=["ampersand", "pipe", "slash", "plain"])
    def test_value_round_trips_verbatim_through_set_and_get(self, installer_dir: Path, value: str) -> None:
        """写入再回读，取值逐字相同（sed 的替换串里 & 与 | 曾把取值改写）."""
        _write_env(installer_dir, "SISYS_IMAGE_TAG=\n")
        result = _bash(
            installer_dir,
            _source('env_file_set SISYS_IMAGE_TAG "$TAG_VALUE" "$PWD/.env"; env_file_get SISYS_IMAGE_TAG "$PWD/.env"'),
            TAG_VALUE=value,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == value
        assert _dotenv_of(installer_dir)["SISYS_IMAGE_TAG"] == value

    def test_ampersand_in_image_tag_from_environment_survives_setup(self, installer_dir: Path) -> None:
        """取值来自进程环境、.env 里该键为空的公开路径：写入与导出都是原值."""
        _write_env(installer_dir, "SISYS_IMAGE_TAG=\n")
        result = _bash(
            installer_dir, _after_setup('printf "%s\\n" "$SISYS_IMAGE_TAG"'), SISYS_IMAGE_TAG="v1&2", STUB_IP_ROUTES=""
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == "v1&2"
        assert _dotenv_of(installer_dir)["SISYS_IMAGE_TAG"] == "v1&2"

    @pytest.mark.parametrize(
        "value",
        ["v1${HOME}", "a#b", "a\\b", "a\nb", " padded "],
        ids=["dollar-interpolation", "hash", "backslash", "newline", "padded"],
    )
    def test_value_that_cannot_be_stored_literally_is_refused(self, installer_dir: Path, value: str) -> None:
        """含 $、#、反斜杠、换行或首尾空白的取值 → 写入之前中止、.env 不被改动
        （$ 会被 Compose 插值，反斜杠与 $ 下次会被自己的形态预检拒绝）."""
        _write_env(installer_dir, "SISYS_IMAGE_TAG=\n")
        before = (installer_dir / ".env").read_text(encoding="utf-8")
        result = _bash(installer_dir, _source('env_file_set SISYS_IMAGE_TAG "$TAG_VALUE" "$PWD/.env"'), TAG_VALUE=value)
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "无法把 SISYS_IMAGE_TAG 写入 .env" in combined, combined
        assert (installer_dir / ".env").read_text(encoding="utf-8") == before


class TestNetworkLayoutValidation:
    """地址预检：Traefik 地址落在网段内且非网关/广播；网段与宿主现有路由不重叠（排除自有残留网络）."""

    def test_traefik_ip_outside_subnet_aborts(self, installer_dir: Path) -> None:
        """改了网段而忘了改 Traefik 地址 → error_exit."""
        _write_env(installer_dir, "SISYS_NETWORK_SUBNET=172.31.251.0/24\nSISYS_TRAEFIK_IP=172.31.250.250\n")
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        assert result.returncode != 0
        assert "SISYS_TRAEFIK_IP" in result.stdout + result.stderr

    @pytest.mark.parametrize("ip", ["172.31.250.1", "172.31.250.255"], ids=["gateway", "broadcast"])
    def test_gateway_or_broadcast_address_aborts(self, installer_dir: Path, ip: str) -> None:
        """Traefik 地址是网关（.1）或广播地址 → error_exit."""
        _write_env(installer_dir, f"SISYS_TRAEFIK_IP={ip}\n")
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        assert result.returncode != 0
        assert ip in result.stdout + result.stderr

    def test_overlapping_foreign_route_aborts(self, installer_dir: Path) -> None:
        """宿主现有路由与本网段相交 → error_exit（提示改用其他网段）."""
        routes = r"172.31.0.0/16 dev eth1 proto kernel scope link src 172.31.0.9"
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES=routes)
        assert result.returncode != 0
        assert "172.31.0.0/16" in result.stdout + result.stderr

    def test_subnet_of_ours_on_host_aborts(self, installer_dir: Path) -> None:
        """对方是本网段的子网（172.31.250.128/25）→ 相交判定成立（不只比较网络地址）."""
        routes = r"172.31.250.128/25 dev eth1 proto kernel scope link src 172.31.250.130"
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES=routes)
        assert result.returncode != 0

    def test_own_stale_network_is_not_an_overlap(self, installer_dir: Path) -> None:
        """上一次 up -d 失败后本项目网络仍在：同网段的残留网络不算重叠，重跑走通（default 与自有网桥行跳过）."""
        existing = "abc123def4567890fedcba|172.31.250.0/24|"
        routes = "\\n".join(
            (
                "default via 192.168.1.1 dev eth0 proto dhcp metric 100",
                "172.31.250.0/24 dev br-abc123def456 proto kernel scope link src 172.31.250.1",
                "192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.10",
            )
        )
        result = _bash(installer_dir, _after_setup('printf "%s\\n" ok'), STUB_DOCKER_NETWORK=existing, STUB_IP_ROUTES=routes)
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == "ok"
        assert "docker network inspect sisys-network" in (installer_dir / "docker.calls").read_text(encoding="utf-8")

    def test_stale_network_with_other_subnet_aborts(self, installer_dir: Path) -> None:
        """残留的 sisys-network 与配置网段不一致 → error_exit（提示先 compose down）."""
        existing = "abc123def4567890fedcba|10.99.0.0/24|"
        result = _bash(installer_dir, _source("setup_env_file"), STUB_DOCKER_NETWORK=existing, STUB_IP_ROUTES="")
        assert result.returncode != 0
        assert "10.99.0.0/24" in result.stdout + result.stderr


# 文本守护正则（模式自身由样本自检——见 test_guard_patterns_recognise_legacy_form_and_pass_the_legit_one）：
# 前三条抓「grep -q 的子串匹配」（-x 整行匹配放行），第四条抓「ss 接单条管道」（`|| true` 放行），
# 第五条抓 `$(openssl …)` 命令替换（带引号与不带引号一并计入）
_HEALTH_SUBSTRING_PATTERN = re.compile(r'grep -q[x]?\s+"?healthy')
_CONTAINER_NAME_SUBSTRING_PATTERN = re.compile(r'grep -q(?!x)\s+"?\$(?:service|service_name)\b')
_LITERAL_CONTAINER_SUBSTRING_PATTERN = re.compile(r'grep -q(?!x)\s+"?(?:\^)?sisys-')
_SS_PIPE_PATTERN = re.compile(r"ss -tln[^|]*\|(?!\|)")
_OPENSSL_SUBSTITUTION_PATTERN = re.compile(r"\$\(openssl\b")


class TestInstallScriptText:
    """install.sh 的文本形态：访问地址、镜像拉取、应用端口键、等待清单."""

    def test_app_port_key_is_gone(self) -> None:
        """SISYS_APP_PORT 的全部出现位删除（预检端口数组里的 8080 一并去掉）."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        assert "SISYS_APP_PORT" not in text
        assert "8080" not in _search(r"check_ports=\(([^)]*)\)", text).group(1)

    def test_printed_access_address_is_https_via_traefik(self) -> None:
        """完成信息打印 https://$SISYS_HOST:$TRAEFIK_HTTPS_PORT；不打印 Dashboard 与 http://$SERVER_IP:$SISYS_APP_PORT."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        body = text[text.index("show_completion_message() {") : text.index("check_idempotency() {")]
        assert "https://$SISYS_HOST:$TRAEFIK_HTTPS_PORT" in body
        assert "Dashboard" not in body
        assert "http://$SERVER_IP" not in body
        assert "127.0.0.1" in body and "SSH" in body

    def test_completion_mkdir_uses_cred_file_dir(self) -> None:
        """show_completion_message 的 mkdir 以 $(dirname "$CRED_FILE") 取目录，不硬编码 /opt/sisys."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        body = text[text.index("show_completion_message() {") : text.index("check_idempotency() {")]
        assert 'mkdir -p "$(dirname "$CRED_FILE")"' in body
        assert "/opt/sisys" not in body

    def test_app_image_is_assembled_from_env_triplet(self) -> None:
        """pull_images() 的应用镜像名由镜像三元组组装（不硬编码 sisys/app:latest），清单含 rabbitmq."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        body = text[text.index("pull_images() {") : text.index("start_services() {")]
        assert "sisys/app:latest" not in body
        assert "${SISYS_REGISTRY}/${SISYS_IMAGE_PREFIX}/app:${SISYS_IMAGE_TAG}" in body
        assert '"rabbitmq:3.13-management"' in body

    def test_wait_lists_include_rabbitmq(self) -> None:
        """start_services 与 check_idempotency 的服务清单含 sisys-rabbitmq；幂等清单不含一次性迁移容器."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        for function in ("start_services() {", "check_idempotency() {"):
            start = text.index(function)
            body = text[start : text.index("\n}\n", start)]
            services = _search(r"local services=\(([^)]*)\)|services=\(\"([^\"]*)\"\)", body)
            listed = services.group(1) or services.group(2)
            assert "sisys-rabbitmq" in listed, function
            assert "sisys-migrate" not in listed, function

    def test_health_wait_covers_the_dependency_chain(self) -> None:
        """八个长驻容器的统一等待上限覆盖依赖链：基础设施里最慢的就绪时刻（start_period 加一个 interval）、
        应用在其依赖与迁移全部就绪后的就绪时刻，再加 60 秒迁移与拉起依赖连接的余量."""
        services = _compose()["services"]

        def ready_seconds(service: dict[str, Any]) -> int:
            healthcheck = service["healthcheck"]
            return int(str(healthcheck["start_period"]).rstrip("s")) + int(str(healthcheck["interval"]).rstrip("s"))

        infra_latest = max(
            ready_seconds(service) for name, service in services.items() if "healthcheck" in service and name != "sisys-app"
        )
        text = _INSTALL_SH.read_text(encoding="utf-8")
        timeout = int(
            _search(r"HEALTH_WAIT_TIMEOUT=(\d+)", _search(r"wait_services_healthy\(\) \{.*?\n\}", text, re.S).group(0)).group(1)
        )
        assert timeout >= infra_latest + ready_seconds(services["sisys-app"]) + 60

    def test_wait_list_covers_every_service_with_a_healthcheck(self) -> None:
        """start_services 的等待清单恰为 compose 里带健康检查的全部服务（八个长驻容器；一次性迁移容器无健康检查）."""
        expected = {service["container_name"] for service in _compose()["services"].values() if "healthcheck" in service}
        assert expected == set(_LONG_RUNNING_CONTAINERS)
        text = _INSTALL_SH.read_text(encoding="utf-8")
        start = text.index("start_services() {")
        listed = _search(r"local services=\(([^)]*)\)", text[start : text.index("\n}\n", start)]).group(1)
        assert set(re.findall(r'"([^"]+)"', listed)) == expected

    @pytest.mark.parametrize(
        ("pattern", "legacy", "legit"),
        [
            (
                _HEALTH_SUBSTRING_PATTERN,
                'if ! grep -q "healthy" <<< "$(container_state "$service")"; then',
                'if [ "$(container_state "$service")" != "running|healthy" ]; then',
            ),
            (
                _CONTAINER_NAME_SUBSTRING_PATTERN,
                'sudo docker ps --format "{{.Names}}" 2>/dev/null | grep -q "$service"',
                'if grep -qx "$service_name" <<< "$running"; then',
            ),
            (
                _LITERAL_CONTAINER_SUBSTRING_PATTERN,
                'sudo docker ps --format "{{.Names}}" 2>/dev/null | grep -q "sisys-app"',
                'if grep -qx "sisys-app" <<< "$running"; then',
            ),
            (
                _SS_PIPE_PATTERN,
                'if ss -tln 2>/dev/null | grep -q ":${port} "; then',
                'ss_out="$(ss -tln 2>/dev/null || true)"',
            ),
            (
                _OPENSSL_SUBSTITUTION_PATTERN,
                'local secret="$(openssl rand -hex "$bytes")"',
                'ensure_secret POSTGRES_PASSWORD 16 "$env_file"',
            ),
        ],
        ids=["health", "container-name", "literal-container", "ss-pipe", "openssl"],
    )
    def test_guard_patterns_recognise_legacy_form_and_pass_the_legit_one(
        self, pattern: re.Pattern[str], legacy: str, legit: str
    ) -> None:
        """守护正则自检：旧写法必须被识别、合法写法必须放行——守护自身也要有判别力
        （代码审查 Round 1 的一条守护因 `(?!)` 恒失败而对任何输入都不命中）."""
        assert pattern.search(legacy), f"守护正则不识别旧写法: {legacy}"
        assert not pattern.search(legit), f"守护正则误伤合法写法: {legit}"

    def test_health_status_and_container_names_are_never_substring_matched(self) -> None:
        """健康状态与容器名不做子串匹配：unhealthy 含 healthy 子串，sisys-app 是 sisys-app-backup 的子串.
        剩余的 grep -q 只用于键存在性（-E）、端口（带冒号与空格界定）与版本号抽取."""
        for script in (_INSTALL_SH, _VERIFY_SH):
            text = script.read_text(encoding="utf-8")
            for pattern in (_HEALTH_SUBSTRING_PATTERN, _CONTAINER_NAME_SUBSTRING_PATTERN, _LITERAL_CONTAINER_SUBSTRING_PATTERN):
                assert not pattern.search(text), f"{script.name}: {pattern.pattern}"

    def test_secrets_are_generated_only_through_ensure_secret(self) -> None:
        """凭据生成只经 ensure_secret：去掉注释行后 $(openssl …) 命令替换全文恰一处（带引号与不带引号一并计入），
        且该行是「赋值后显式中止」的规定写法、不含 local（local x=$(…) 的退出码恒为 0，吞掉 openssl 的失败）."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        occurrences = [line for line in code if _OPENSSL_SUBSTITUTION_PATTERN.search(line)]
        assert len(occurrences) == 1, occurrences
        assert 'secret="$(openssl rand -hex "$bytes")" || error_exit ' in occurrences[0]
        assert not re.search(r"\blocal\b", occurrences[0]), "local x=$(…) 的退出码恒为 0，吞掉 openssl 的失败"
        body = _search(r"ensure_secret\(\) \{.*?\n\}", text, re.S).group(0)
        assert '[ -n "$secret" ] || error_exit ' in body

    def test_precheck_report_judges_ports_on_cached_ss_output(self) -> None:
        """安装前检查报告的端口判定不与 ss 构成管道（pipefail 下 grep 提前退出会让 ss 以 SIGPIPE 结束，端口被误报为空闲）."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        assert not any(_SS_PIPE_PATTERN.search(line) for line in code), "ss 不得接管道（|| 除外）"
        report = text[text.index("show_check_report_and_confirm() {") : text.index("install_docker() {")]
        assert 'ss_out="$(ss -tln 2>/dev/null || true)"' in report
        assert 'grep -q ":${port} " <<< "$ss_out"' in report

    def test_env_file_is_read_key_by_key_not_sourced(self) -> None:
        """安装脚本与验证脚本都不 source .env（逐键回读）."""
        for script in (_INSTALL_SH, _VERIFY_SH):
            text = script.read_text(encoding="utf-8")
            assert not re.search(r"^\s*source\s+\"?\$ENV_FILE|^\s*\.\s+\"?\$ENV_FILE|^\s*source\s+\"?\$env_file", text, re.M), (
                script.name
            )


_POSTGRES_KEYS = ("POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DATABASE", "POSTGRES_USERNAME", "POSTGRES_PASSWORD")
_MIGRATE_COMMAND = "/app/.venv/bin/python -m alembic -c deploy/postgresql/alembic/alembic.ini upgrade head"


class TestMigrationService:
    """sisys-migrate 一次性容器（循环 D）：应用在其成功结束后启动."""

    def test_service_definition(self) -> None:
        """与应用镜像相同、接入 sisys-network、working_dir /app、python -m alembic 命令、restart no、依赖 PostgreSQL 健康."""
        migrate = _service("sisys-migrate")
        assert migrate["image"] == _service("sisys-app")["image"]
        assert "sisys-network" in migrate["networks"]
        assert migrate["working_dir"] == "/app"
        assert migrate["command"] == _MIGRATE_COMMAND
        assert migrate["restart"] == "no"
        assert _depends_on(migrate)["postgres"] == {"condition": "service_healthy"}

    def test_migration_env_equals_app_postgres_settings(self) -> None:
        """环境变量恰为 PostgreSQL 五键，取值与应用服务一致."""
        migrate_env = _env_of(_service("sisys-migrate"))
        app_env = _env_of(_service("sisys-app"))
        assert set(migrate_env) == set(_POSTGRES_KEYS)
        for key in _POSTGRES_KEYS:
            assert migrate_env[key] == app_env[key], key

    def test_app_waits_for_migration_success(self) -> None:
        """应用服务 depends_on sisys-migrate 且要求 service_completed_successfully."""
        assert _depends_on(_service("sisys-app")).get("sisys-migrate") == {"condition": "service_completed_successfully"}

    def test_migrate_is_not_in_wait_lists(self) -> None:
        """等待清单（start_services 与 check_idempotency）不含一次性迁移容器."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        for function in ("start_services() {", "check_idempotency() {"):
            start = text.index(function)
            body = text[start : text.index("\n}\n", start)]
            listed = _search(r"services=\(([^)]*)\)", body).group(1)
            assert "sisys-migrate" not in listed, function


class TestStartServicesFailure:
    """up -d 失败不得被 set -e 静默中止（循环 D）：显式捕获、打印迁移诊断、非零退出."""

    _Existing = None

    def test_failed_migration_prints_logs_and_exits_nonzero(self, installer_dir: Path) -> None:
        """迁移退出码 3、up -d 返回 1 → 输出含迁移容器日志，以非零码退出."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services"),
            STUB_DOCKER_UP_RC="1",
            STUB_DOCKER_MIGRATE_EXIT="3",
            STUB_DOCKER_LOGS="ERROR: migration failed: relation already exists",
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr + (installer_dir / "install.log").read_text(encoding="utf-8")
        assert result.returncode != 0, combined
        assert "relation already exists" in combined, combined
        assert "up -d" in combined

    def test_missing_migrate_container_exits_without_polling(self, installer_dir: Path) -> None:
        """迁移容器不存在（up -d 因端口冲突等失败）→ 直接打印 up -d 的错误并退出，不空等."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services"),
            STUB_DOCKER_UP_RC="1",
            STUB_DOCKER_MIGRATE_EXISTS="0",
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "up failed" in combined, combined
        calls = (installer_dir / "docker.calls").read_text(encoding="utf-8")
        assert calls.count("inspect sisys-migrate") <= 2, calls

    def test_nonzero_migration_exit_after_successful_up_aborts(self, installer_dir: Path) -> None:
        """up -d 成功返回但迁移退出码非 0 → error_exit."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services"),
            STUB_DOCKER_MIGRATE_EXIT="2",
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "sisys-migrate" in combined or "迁移" in combined

    def test_success_path_records_compose_up(self, installer_dir: Path) -> None:
        """迁移退出码 0 → 流程走完；docker compose up -d 经替身调用."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(installer_dir, _source("setup_env_file && start_services && echo done"), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == "done"
        assert "compose" in (installer_dir / "docker.calls").read_text(encoding="utf-8")

    def test_failed_up_prints_migration_log_line_without_trailing_newline(self, installer_dir: Path) -> None:
        """up -d 失败分支打印迁移日志：末行没有尾换行时同样进诊断输出（与收尾核对的日志循环同一写法）."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services"),
            STUB_DOCKER_UP_RC="1",
            STUB_DOCKER_LOGS="ERROR: migration failed\nLAST LINE WITHOUT NEWLINE",
            STUB_DOCKER_LOGS_RAW="1",
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "ERROR: migration failed" in combined, combined
        assert "LAST LINE WITHOUT NEWLINE" in combined, combined


_LONG_RUNNING_CONTAINERS = (
    "sisys-redis",
    "sisys-postgres",
    "sisys-qdrant",
    "sisys-minio",
    "sisys-neo4j",
    "sisys-rabbitmq",
    "sisys-traefik",
    "sisys-app",
)


class TestLongRunningHealth:
    """八个长驻容器全部 healthy 才算启动完成：未健康者打印日志末 50 行并中止，不再带着告警打印「安装成功」."""

    @pytest.mark.parametrize("container", _LONG_RUNNING_CONTAINERS)
    def test_unhealthy_container_aborts_with_its_logs(self, installer_dir: Path, container: str) -> None:
        """任一长驻容器未健康 → 非零退出，输出含该容器的健康状态与日志；不走到完成信息."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services && echo done"),
            STUB_DOCKER_UNHEALTHY=container,
            STUB_DOCKER_LOGS="probe failed: connection refused",
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert f"{container} 未通过健康检查（状态: running|unhealthy）" in combined, combined
        assert "probe failed: connection refused" in combined, combined
        assert "done" not in result.stdout.splitlines(), combined

    def test_only_the_unhealthy_container_is_reported(self, installer_dir: Path) -> None:
        """只报告未健康的容器：其余七个不在失败清单内."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services && echo done"),
            STUB_DOCKER_UNHEALTHY="sisys-neo4j",
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert combined.count("未通过健康检查") == 1, combined
        assert "服务健康检查未通过: sisys-neo4j" in combined, combined

    def test_missing_healthcheck_status_is_not_healthy(self, installer_dir: Path) -> None:
        """docker inspect 没有输出（容器不存在或没有健康检查）→ 视为未健康并中止."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("container_state() { :; }; setup_env_file && start_services && echo done"),
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "未通过健康检查（状态: 容器不存在、未运行或无健康检查）" in combined, combined

    def test_stopped_container_with_stale_health_is_not_healthy(self, installer_dir: Path) -> None:
        """容器已停止但 Docker 仍保留着陈旧的 healthy（停止容器时不清健康状态）→ 按「在运行且健康」判为未健康.
        替身的运行状态与 docker ps 清单对齐：清单里没有的容器，inspect 回 exited|healthy."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        running = "\n".join(name for name in _LONG_RUNNING_CONTAINERS if name != "sisys-neo4j")
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services && echo done"),
            STUB_DOCKER_PS=running,
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "sisys-neo4j 未通过健康检查（状态: exited|healthy）" in combined, combined

    def test_interrupted_sleep_does_not_abort_the_health_wait(self, installer_dir: Path) -> None:
        """轮询之间的 sleep 被信号打断（返回非零）不让 set -e 中止脚本.
        前置一：首个容器先处于 starting、一次轮询之后才健康——健康等待确实走到了 sleep（成功路径上 sleep 根本不被调用，
        没有这个前置时本用例对「去掉 || true」没有判别力）。前置二：start_services 以独立语句调用、不放进 && 链——
        && 链里的命令不受 errexit 约束，放进去时脚本的真实行为（被中止）在测试里观察不到."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source('setup_env_file; start_services; echo "rc=$?"'),
            STUB_DOCKER_STARTING_ONCE="sisys-neo4j",
            STUB_SLEEP_MARKER="1",
            STUB_SLEEP_RC="1",
            STUB_IP_ROUTES="",
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == "rc=0", result.stdout + result.stderr
        assert (installer_dir / ".slept").exists(), "健康等待应至少轮询一次"

    def test_starting_container_becomes_healthy_after_a_poll(self, installer_dir: Path) -> None:
        """处于 starting 的容器不是失败：等到它健康后照常完成（不为 starting 提前中止）."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services && echo done"),
            STUB_DOCKER_STARTING_ONCE="sisys-app",
            STUB_SLEEP_MARKER="1",
            STUB_IP_ROUTES="",
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == "done"

    def test_log_line_without_trailing_newline_is_still_printed(self, installer_dir: Path) -> None:
        """容器日志的末行没有尾换行时同样进诊断输出."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file && start_services && echo done"),
            STUB_DOCKER_UNHEALTHY="sisys-app",
            STUB_DOCKER_LOGS="first line\nLAST LINE WITHOUT NEWLINE",
            STUB_DOCKER_LOGS_RAW="1",
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "first line" in combined and "LAST LINE WITHOUT NEWLINE" in combined, combined


def _run_idempotency(installer_dir: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """以给定的 docker ps 清单运行幂等检查（应用未运行时函数返回、由随后的 echo 给出退出码）."""
    return _bash(installer_dir, _source('check_idempotency; echo "not-installed rc=$?"'), STUB_IP_ROUTES="", **env)


class TestIdempotencyCheck:
    """幂等检查与安装流程同口径：八个长驻容器全部在运行且健康才算「已是最新状态」."""

    def test_all_healthy_exits_zero(self, installer_dir: Path) -> None:
        """八个容器在运行且健康 → 逐一列出已运行、打印「所有组件已是最新状态」并以 0 退出."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _run_idempotency(installer_dir, STUB_DOCKER_PS="\n".join(_LONG_RUNNING_CONTAINERS))
        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "所有组件已是最新状态，无需操作。" in output
        assert output.count("已运行") == 8
        assert "Docker 已安装 (v27.0.1)" in output

    def test_unhealthy_container_exits_one_and_names_it(self, installer_dir: Path) -> None:
        """应用在运行但 Neo4j unhealthy → 退出码 1，点名未健康的容器与其状态."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _run_idempotency(
            installer_dir, STUB_DOCKER_PS="\n".join(_LONG_RUNNING_CONTAINERS), STUB_DOCKER_UNHEALTHY="sisys-neo4j"
        )
        output = result.stdout + result.stderr
        assert result.returncode == 1, output
        assert "以下容器未运行或未健康" in output
        assert "sisys-neo4j（状态: running|unhealthy）" in output, output
        assert "已是最新状态" not in output

    def test_stopped_containers_exit_one_without_waiting(self, installer_dir: Path) -> None:
        """应用在运行、其余七个已停止（保留陈旧的 healthy）→ 退出码 1 并点名；不等待——停止的容器不会自己变健康.
        等待与否以 `sleep` 是否被调用来区分：不等待时 sleep 调用数为 0."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        statements = _source('sleep() { echo "sleep-called" >> "$PWD/sleep.calls"; }; check_idempotency; echo "rc=$?"')
        result = _bash(installer_dir, statements, STUB_DOCKER_PS="sisys-app", STUB_IP_ROUTES="")
        output = result.stdout + result.stderr
        assert result.returncode == 1, output
        for container in _LONG_RUNNING_CONTAINERS:
            if container != "sisys-app":
                assert f"{container}（状态: exited|healthy）" in output, container
        assert not (installer_dir / "sleep.calls").exists(), "有容器未运行时不应等待"

    def test_app_not_running_does_not_enter_the_installed_branch(self, installer_dir: Path) -> None:
        """应用容器不在运行清单 → 幂等检查直接返回（安装流程继续），不打印「已是最新状态」."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _run_idempotency(installer_dir, STUB_DOCKER_PS="sisys-redis")
        output = result.stdout + result.stderr
        assert _last_line(result) == "not-installed rc=0"
        assert "已是最新状态" not in output and "当前 SISYS 状态" not in output


class TestSecretGeneration:
    """凭据生成失败一律中止：空密码在下次运行会被补缺逻辑当成「仍缺失」重新生成，与已初始化的数据目录永久失配."""

    @pytest.mark.parametrize(
        "stub",
        ["return 1", 'printf "%s\\n" ""', 'printf "%s\\n" ab; return 1'],
        ids=["nonzero-exit", "empty-output", "partial-output-then-nonzero-exit"],
    )
    def test_failed_or_empty_generation_aborts_without_writing(self, installer_dir: Path, stub: str) -> None:
        """openssl 执行失败、输出为空、或先有输出再失败 → 非零退出并指名，.env 里不留空凭据."""
        result = _bash(installer_dir, _source(f"openssl() {{ {stub}; }}; setup_env_file"), STUB_IP_ROUTES="")
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "生成 POSTGRES_PASSWORD 失败" in combined and "openssl" in combined, combined
        env = _dotenv_of(installer_dir)
        assert "POSTGRES_PASSWORD" not in env, "失败的中止点之后不得写入凭据键"
        assert all(env.values()), "不得留下空值键"

    def test_generated_secret_is_written_when_openssl_succeeds(self, installer_dir: Path) -> None:
        """openssl 正常输出 → 六个凭据键写入且互不相同；既有非空凭据不重新生成."""
        _write_env(installer_dir, "NEO4J_PASSWORD=keep-this-one\n")  # pragma: allowlist secret
        result = _bash(installer_dir, _source("setup_env_file"), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stdout + result.stderr
        env = _dotenv_of(installer_dir)
        secrets = [
            env[key]
            for key in (
                "POSTGRES_PASSWORD",
                "SISYS_ADMIN_PASSWORD",
                "MINIO_ROOT_PASSWORD",
                "RABBITMQ_PASSWORD",
                "JWT_SECRET_KEY",
            )
        ]
        assert all(secrets) and len(set(secrets)) == len(secrets)
        assert env["NEO4J_PASSWORD"] == "keep-this-one"  # pragma: allowlist secret


class TestRequiredCommands:
    """端口避让（ss）与凭据生成（openssl）依赖的命令在使用点之前预检."""

    def test_present_commands_pass(self, installer_dir: Path) -> None:
        """命令齐备 → 预检通过."""
        result = _bash(installer_dir, _source("check_required_commands && echo all-present"), STUB_IP_ROUTES="")
        assert result.returncode == 0, result.stdout + result.stderr
        assert _last_line(result) == "all-present"

    def test_missing_command_aborts_and_names_it(self, installer_dir: Path) -> None:
        """命令缺失 → 非零退出并指名；凭据生成与端口避让都还没发生."""
        result = _bash(
            installer_dir,
            _source("REQUIRED_COMMANDS=(no-such-command-for-test); check_required_commands && echo never"),
            STUB_IP_ROUTES="",
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "缺少必需命令: no-such-command-for-test" in combined, combined
        assert "never" not in result.stdout.splitlines(), combined

    def test_required_commands_are_ss_and_openssl_and_run_before_port_avoidance(self) -> None:
        """必需命令清单恰为 ss 与 openssl，由资源预检调用（先于环境配置里的端口避让与凭据生成）."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        assert re.search(r"^REQUIRED_COMMANDS=\(ss openssl\)$", text, re.M)
        resources = text[text.index("check_resources() {") : text.index("show_check_report_and_confirm() {")]
        assert "check_required_commands" in resources
        assert text.index("check_resources\n") < text.index("setup_env_file\n"), "main 内资源预检先于环境配置"


# neo4j:5.15 实机验证可启动的环境键——NEO4J_<设置名> 形式的键须是该版本声明的设置，未声明的设置会让容器启动即退出
_NEO4J_ENV_KEYS = frozenset({"NEO4J_AUTH", "NEO4J_PLUGINS", "NEO4J_dbms_security_auth__enabled"})


def _expand_image(image: str) -> str | None:
    """镜像引用里的 ${VAR:-缺省} 取缺省；含应用镜像三元组的变量（${SISYS_…}，安装时才定）则无法确定."""
    if "${SISYS_" in image:
        return None
    return re.sub(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-([^}]*)\}", r"\1", image)


def _pull_image_list() -> list[str]:
    """install.sh 的 pull_images() 清单（应用镜像由变量组装，原样保留为 $app_image）."""
    text = _INSTALL_SH.read_text(encoding="utf-8")
    body = text[text.index("pull_images() {") : text.index("start_services() {")]
    block = _search(r"local images=\(([^)]*)\)", body, re.S).group(1)
    return [line.strip().strip('"') for line in block.splitlines() if line.strip()]


class TestServiceStartupContract:
    """服务定义与镜像实际能力一致（实机验收暴露的四处存量缺陷）：启动参数、设置键、健康检查工具、镜像来源.

    真实镜像层面的核对（探测工具在镜像内存在、三个服务启动后探测命令可通过）见
    ``tests/integration/test_integration_linux_installer_images.py``；本类只做 compose 与安装脚本的文本断言。
    """

    def test_minio_command_is_server_with_console_address(self) -> None:
        """minio 启动命令恰为 server /data --console-address ":9001"（--keep-etag 不是 minio server 的参数）."""
        assert _service("minio")["command"] == 'server /data --console-address ":9001"'

    def test_minio_image_is_resolved_from_harbor(self) -> None:
        """minio 镜像取自 Harbor——Docker Hub 上的 minio/minio 自 2026-09-12 起不再提供拉取（与 Qdrant 镜像同一做法）."""
        assert _service("minio")["image"] == "harbor.sisys.local/sisys/tools/minio:RELEASE.2025-09-07T16-13-09Z"

    def test_neo4j_environment_only_verified_keys(self) -> None:
        """neo4j 的环境键全部在实机验证可启动的键之内（dbms.startup.timeout 不是 5.15 声明的设置）."""
        assert set(_env_of(_service("neo4j"))) <= _NEO4J_ENV_KEYS

    def test_neo4j_healthcheck_probes_bolt_port_with_bash(self) -> None:
        """neo4j 健康检查用 bash 的 /dev/tcp 探 7687（镜像内没有 nc 与 curl——探测命令找不到工具即恒 unhealthy）."""
        assert _service("neo4j")["healthcheck"]["test"] == ["CMD", "bash", "-c", "echo > /dev/tcp/localhost/7687 || exit 1"]

    def test_qdrant_healthcheck_probes_http_port_with_bash(self) -> None:
        """qdrant 健康检查用 bash 的 /dev/tcp 探 6333（镜像内没有 curl 与 wget）."""
        assert _service("qdrant")["healthcheck"]["test"] == ["CMD", "bash", "-c", "echo > /dev/tcp/localhost/6333 || exit 1"]

    def test_fixed_images_are_all_pulled_by_installer(self) -> None:
        """compose 里写死的镜像全部在 install.sh 的 pull_images 清单内（应用镜像三元组由变量组装，不在此列）."""
        pulled = _pull_image_list()
        for name, service in _compose()["services"].items():
            image = _expand_image(str(service["image"]))
            if image is not None:
                assert image in pulled, name


class TestCompletionMessage:
    """完成信息：凭据文件落在 CRED_FILE 所在目录、经 at 替身调度删除、访问地址为 https."""

    def test_completion_message_writes_credentials_and_prints_https(self, installer_dir: Path) -> None:
        """show_completion_message 后凭据文件存在、仍含内容（删除被替身吞掉），输出含 https 访问地址与 SSH 隧道提示."""
        _write_env(installer_dir, TestEnvFileTopUp._EXISTING)
        result = _bash(
            installer_dir,
            _source("setup_env_file >/dev/null && show_completion_message"),
            STUB_IP_ROUTES="",
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "https://sisys.local:8443" in result.stdout, result.stdout
        assert "Dashboard" not in result.stdout
        assert "SSH" in result.stdout
        cred = installer_dir / "initial-credentials.txt"
        assert cred.exists() and "https://sisys.local:8443" in cred.read_text(encoding="utf-8")


class TestVerifyScript:
    """验证脚本：经 Traefik 探测、应用端口不可达断言、逐键回读与容器清单."""

    def test_probes_health_through_traefik(self) -> None:
        """经 Traefik 以 curl -k --resolve 探健康端点."""
        text = _VERIFY_SH.read_text(encoding="utf-8")
        assert 'curl -k --resolve "${SISYS_HOST}:${TRAEFIK_HTTPS_PORT}:${SERVER_IP}"' in text
        assert "/api/v1/system/health" in text

    def test_app_port_boundary_is_judged_by_docker_port(self) -> None:
        """应用端口暴露边界以 docker port sisys-app 判定：容器存在且未发布端口时退出码为 0 且无输出.
        不用 curl 探 8080——宿主上恰好有其他服务监听 8080 时会被误报."""
        text = _VERIFY_SH.read_text(encoding="utf-8")
        assert re.search(r'^APP_PORT_OUTPUT="\$\(docker port sisys-app 2>/dev/null\)"$', text, re.M)
        assert 'if [ "$APP_PORT_RC" -eq 0 ] && [ -z "$APP_PORT_OUTPUT" ]; then' in text
        assert "localhost:8080" not in text and "127.0.0.1:8080" not in text

    def test_unreadable_env_file_prompts_sudo_and_exits_before_probing(self) -> None:
        """.env 存在但不可读（权限 600，属主是 root）→ 提示改用 sudo 并以 1 退出，不进入探测.
        非 root 以当前用户运行；root（CI 的 job 容器）下经 subprocess 的 user/group 参数降权到 nobody——
        两种身份下都真实执行。脚本副本放进用例自建的全局可读临时根（mkdtemp 缺省 0700，须显式放权）."""
        base = Path(tempfile.mkdtemp(prefix="sisys-verify-unreadable-"))
        try:
            (base / "tests").mkdir()
            (base / "linux").mkdir()
            script = base / "tests" / "verify_install.sh"
            shutil.copy(_VERIFY_SH, script)
            for directory in (base, base / "tests", base / "linux"):
                directory.chmod(0o755)
            script.chmod(0o644)
            env_file = base / "linux" / ".env"
            env_file.write_text("TRAEFIK_HTTPS_PORT=8443\n", encoding="utf-8")
            env_file.chmod(0o000)
            result = _run_verify_script_as_unprivileged_user(base)
        finally:
            shutil.rmtree(base, ignore_errors=True)
        output = result.stdout + result.stderr
        assert result.returncode == 1, output
        assert "无法读取" in output and "sudo" in output, output
        assert "SISYS 安装验证" not in output, "不可读时不得继续探测"

    def test_every_container_is_checked_by_exact_health_status(self) -> None:
        """八个长驻容器逐一以 check_service 核对（精确健康状态在函数体内判定），
        应用与 Traefik 没有「在运行即算通过」的兜底."""
        text = _VERIFY_SH.read_text(encoding="utf-8")
        checked = re.findall(r'^check_service "([^"]+)" "[^"]+"$', text, re.M)
        assert set(checked) == set(_LONG_RUNNING_CONTAINERS)
        assert "docker ps --format '{{.Names}}' | grep -q" not in text
        assert '[ "$health" = "healthy" ]' in text

    def test_default_branch_has_traefik_host_and_server_ip(self) -> None:
        """无 .env 时的缺省分支补 TRAEFIK_HTTPS_PORT、SISYS_HOST、SERVER_IP."""
        text = _VERIFY_SH.read_text(encoding="utf-8")
        for key in ("TRAEFIK_HTTPS_PORT", "SISYS_HOST", "SERVER_IP"):
            assert re.search(rf"^\s*{key}=\S+", text, re.M), key

    def test_container_list_and_migration_exit_code(self) -> None:
        """容器清单补 sisys-rabbitmq；迁移判断同时看运行状态与退出码（迁移容器仍在运行时退出码就是 0）."""
        text = _VERIFY_SH.read_text(encoding="utf-8")
        assert 'check_service "sisys-rabbitmq"' in text
        assert re.search(r"docker inspect --format '\{\{\.State\.Status\}\}\|\{\{\.State\.ExitCode\}\}' sisys-migrate", text)
        assert '[ "$MIGRATE_STATE" = "exited|0" ]' in text

    def test_daemon_precheck_precedes_probing_and_bolt_probe_uses_ipv4_loopback(self) -> None:
        """守护进程不可达的预检在逐项检查之前；Neo4j 端口探测写 127.0.0.1（compose 绑在 IPv4 回环，
        bash 的 /dev/tcp 不做地址族回退）."""
        text = _VERIFY_SH.read_text(encoding="utf-8")
        precheck = text.index("docker info >/dev/null 2>&1")
        assert precheck < text.index("SISYS 安装验证")
        assert "无法连接 Docker 守护进程" in text
        assert "/dev/tcp/127.0.0.1/${NEO4J_PORT}" in text
        assert "/dev/tcp/localhost/" not in text

    def test_app_port_key_is_gone(self) -> None:
        """SISYS_APP_PORT 的出现位删除."""
        assert "SISYS_APP_PORT" not in _VERIFY_SH.read_text(encoding="utf-8")


def _bash_environment(home: Path) -> dict[str, str]:
    """子进程 bash 的最小环境（PATH 继承本机，供 grep / sed / dirname 等系统命令）."""
    return {"PATH": os.environ["PATH"], "HOME": str(home), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}


def _run_verify_script_as_unprivileged_user(base: Path) -> subprocess.CompletedProcess[str]:
    """运行 base/tests 下的验证脚本副本：非 root 以当前用户运行，root 下降权到 nobody（uid 65534）."""
    options: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": 60,
        "cwd": str(base),
        "env": _bash_environment(base),
    }
    if os.geteuid() == 0:
        options.update(user=65534, group=65534, extra_groups=[])
    return subprocess.run(["bash", str(base / "tests" / "verify_install.sh")], **options)


@contextmanager
def _neo4j_bolt_listener() -> Iterator[int]:
    """在进程内起 IPv4 回环监听器承接验证脚本的 Neo4j 端口探测（bash 的 /dev/tcp/127.0.0.1/… 写法），给出端口号."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        yield int(listener.getsockname()[1])


def _run_verify(base: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """以替身 docker/curl 运行验证脚本副本：脚本与替身放 base/tests、.env 放 base/linux.

    以 `bash -c 'source ./stubs.sh; source ./verify_install.sh' <脚本副本绝对路径>` 运行——显式给出 `$0`
    （脚本以 `dirname "$0"` 定位 `.env`）；八个长驻容器缺省全部在运行且健康.
    """
    tests_dir = base / "tests"
    tests_dir.mkdir(exist_ok=True)
    (base / "linux").mkdir(exist_ok=True)
    shutil.copy(_VERIFY_SH, tests_dir / "verify_install.sh")
    (tests_dir / "stubs.sh").write_text(
        "".join(f"{name}() {{\n{body}\n}}\n" for name, body in {**_STUBS, **_VERIFY_STUBS}.items()), encoding="utf-8"
    )
    with _neo4j_bolt_listener() as port:
        (base / "linux" / ".env").write_text(
            f"NEO4J_PORT={port}\nTRAEFIK_HTTPS_PORT=8443\nSISYS_HOST=sisys.local\nSERVER_IP=127.0.0.1\n",
            encoding="utf-8",
        )
        environment = {**_bash_environment(tests_dir), "STUB_DOCKER_PS": "\n".join(_LONG_RUNNING_CONTAINERS), **env}
        return subprocess.run(
            [
                "bash",
                "-c",
                "source ./stubs.sh >/dev/null 2>&1; source ./verify_install.sh",
                str(tests_dir / "verify_install.sh"),
            ],
            cwd=tests_dir,
            env=environment,
            capture_output=True,
            text=True,
            timeout=120,
        )


class TestVerifyScriptBehaviour:
    """验证脚本的行为：以替身 docker/curl 跑脚本副本，以退出码与输出断言（文本守护只锁写法）."""

    def test_all_healthy_passes(self, tmp_path: Path) -> None:
        """八个长驻容器健康、迁移退出码 0、应用未发布端口 → 退出码 0 且打印「所有检查通过」."""
        result = _run_verify(tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "所有检查通过" in result.stdout
        assert "失败: 0" in result.stdout
        assert "警告" not in result.stdout and "失败 (" not in result.stdout

    def test_unhealthy_app_fails_with_its_status(self, tmp_path: Path) -> None:
        """应用容器 unhealthy → 退出码 1，输出含该容器与状态（不再是「在运行即算通过」）."""
        result = _run_verify(tmp_path, STUB_DOCKER_UNHEALTHY="sisys-app")
        assert result.returncode == 1
        assert "SISYS App" in result.stdout and "状态: unhealthy" in result.stdout

    def test_published_app_port_breaks_the_exposure_boundary(self, tmp_path: Path) -> None:
        """应用发布了宿主端口 → 退出码 1，输出「端口暴露边界被破坏」与发布明细."""
        result = _run_verify(tmp_path, STUB_DOCKER_PORT="8080/tcp -> 0.0.0.0:8080")
        assert result.returncode == 1
        assert "端口暴露边界被破坏" in result.stdout
        assert "8080/tcp -> 0.0.0.0:8080" in result.stdout

    def test_missing_app_container_fails_the_port_check(self, tmp_path: Path) -> None:
        """应用容器不存在（docker port 非零退出）→ 退出码 1，输出指明容器不存在."""
        result = _run_verify(tmp_path, STUB_DOCKER_PORT_RC="1")
        assert result.returncode == 1
        assert "端口暴露边界被破坏" in result.stdout and "容器不存在" in result.stdout

    def test_failed_migration_fails_with_its_state_and_exit_code(self, tmp_path: Path) -> None:
        """迁移已退出但退出码非 0 → 退出码 1，输出含状态与退出码."""
        result = _run_verify(tmp_path, STUB_DOCKER_MIGRATE_EXIT="3")
        assert result.returncode == 1
        assert "迁移未成功（状态 exited，退出码 3）" in result.stdout

    def test_running_migration_container_is_not_reported_as_done(self, tmp_path: Path) -> None:
        """迁移容器仍在运行（此时 Docker 的退出码就是 0）→ 退出码 1，不再误报「迁移完成」."""
        result = _run_verify(tmp_path, STUB_DOCKER_MIGRATE_STATUS="running", STUB_DOCKER_MIGRATE_EXIT="0")
        assert result.returncode == 1
        assert "迁移未成功（状态 running，退出码 0）" in result.stdout
        assert "迁移完成" not in result.stdout

    def test_unreachable_docker_daemon_is_named_as_the_cause(self, tmp_path: Path) -> None:
        """Docker 守护进程不可达 → 入口预检指明原因并以 1 退出，不把它报成八次「容器未运行」."""
        result = _run_verify(tmp_path, STUB_DOCKER_INFO_FAIL="1")
        output = result.stdout + result.stderr
        assert result.returncode == 1, output
        assert "无法连接 Docker 守护进程" in output
        assert "SISYS 安装验证" not in output and "容器未运行" not in output

    def test_missing_container_is_reported_as_not_running(self, tmp_path: Path) -> None:
        """Traefik 不在运行清单 → 退出码 1，输出「容器未运行」."""
        running = [name for name in _LONG_RUNNING_CONTAINERS if name != "sisys-traefik"]
        result = _run_verify(tmp_path, STUB_DOCKER_PS="\n".join(running))
        assert result.returncode == 1
        assert "Traefik" in result.stdout and "容器未运行" in result.stdout


def _env_example_keys() -> set[str]:
    """安装包 .env.example 的键集合."""
    return set(re.findall(r"^([A-Za-z_][A-Za-z0-9_]*)=", _ENV_EXAMPLE.read_text(encoding="utf-8"), re.M))


def _compose_vars_without_default() -> set[str]:
    """compose 里无缺省的 ${VAR} 引用."""
    return set(re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", _COMPOSE.read_text(encoding="utf-8")))


class TestEnvExampleConsistency:
    """安装包 .env.example 的键与 compose、安装脚本的引用一致."""

    def test_compose_vars_without_default_have_keys(self) -> None:
        """compose 里无缺省的 ${VAR} 引用在 .env.example 中都有键."""
        keys = _env_example_keys()
        for var in _compose_vars_without_default():
            assert var in keys, var

    def test_install_script_env_keys_have_entries(self) -> None:
        """安装脚本从 .env 回读或写入 .env 的键（含 ensure_secret 生成的凭据键）在 .env.example 中都有键."""
        text = _INSTALL_SH.read_text(encoding="utf-8")
        referenced = (
            set(re.findall(r"env_file_get\s+([A-Z][A-Z0-9_]*)", text))
            | set(re.findall(r"env_file_ensure_key\s+([A-Z][A-Z0-9_]*)", text))
            | set(re.findall(r"ensure_secret\s+([A-Z][A-Z0-9_]*)", text))
        )
        assert referenced, "安装脚本应以 env_file_get / env_file_ensure_key / ensure_secret 逐键读写 .env"
        keys = _env_example_keys()
        for key in referenced | {"SERVER_IP"}:
            assert key in keys, key

    def test_gateway_tunables_match_compose_defaults(self) -> None:
        """.env.example 列出的网关可调项恰为 compose 带缺省读取的五个键，取值与 compose 缺省逐字相等；
        可信代理不在此列——compose 固定取 ${SISYS_TRAEFIK_IP:-…}/32，列出来会让运维以为改它生效."""
        compose = _COMPOSE.read_text(encoding="utf-8")
        example = _ENV_EXAMPLE.read_text(encoding="utf-8")
        listed = {key for key in _env_example_keys() if key.startswith("GATEWAY_")}
        assert listed == {
            "GATEWAY_DOCS_ENABLED",
            "GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE",
            "GATEWAY_RATE_LIMIT_IP_BURST",
            "GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE",
            "GATEWAY_RATE_LIMIT_AUTH_BURST",
        }
        for key in listed:
            value = _search(rf"^{key}=(.*)$", example, re.M).group(1)
            default = _search(rf"\$\{{{key}:-([^}}]*)\}}", compose).group(1)
            assert value == default, key
        assert "GATEWAY_TRUSTED_PROXIES" not in example

    def test_app_port_key_is_gone(self) -> None:
        """SISYS_APP_PORT 不再出现在 .env.example."""
        assert "SISYS_APP_PORT" not in _ENV_EXAMPLE.read_text(encoding="utf-8")
