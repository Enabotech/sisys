"""Story 7-3 — 应用镜像 Dockerfile 的静态断言（纯文本解析，不依赖 Docker 守护进程）.

锁定生产阶段的运行用户（数值 UID/GID）、暴露端口、健康检查（经网关的健康路由 + curl）、拷贝属主、
迁移脚本目录与端口标签——镜像构建产物由 CI 的镜像构建作业验证，本文件只断言口径。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_DOCKERFILE = Path(__file__).resolve().parents[4] / "deploy" / "docker" / "dockerfile.app"


def _text() -> str:
    """Dockerfile 全文."""
    return _DOCKERFILE.read_text(encoding="utf-8")


def _stage(name: str) -> str:
    """取 ``FROM … AS <name>`` 阶段的指令段（到下一个 FROM 或文件末尾）."""
    text = _text()
    start = text.index(f"AS {name}")
    start = text.index("\n", start) + 1
    following = re.search(r"\nFROM ", text[start:])
    return text[start : start + following.start()] if following else text[start:]


def _instruction(stage: str, keyword: str) -> str:
    """取阶段内以 keyword 起首的指令全文（含续行）."""
    match = re.search(rf"^{keyword}\b.*?(?=^\S|\Z)", stage, re.M | re.S)
    assert match, f"生产阶段缺 {keyword} 指令"
    return match.group(0)


@pytest.fixture
def production() -> str:
    """生产阶段指令段."""
    return _stage("production")


class TestAppImageDockerfile:
    """生产镜像的运行形态."""

    def test_runs_as_numeric_non_root_user(self, production: str) -> None:
        """生产阶段 USER 为数值 1000:1000（与 k8s securityContext 的 runAsUser/fsGroup 同口径）."""
        assert re.search(r"^USER 1000:1000$", production, re.M), production

    def test_exposes_8080(self, production: str) -> None:
        """EXPOSE 8080（与 k3s containerPort、入口脚本缺省端口一致）."""
        assert re.search(r"^EXPOSE 8080$", production, re.M), production

    def test_healthcheck_probes_gateway_health_route_with_curl(self, production: str) -> None:
        """HEALTHCHECK 以 curl -fsS 探 /api/v1/system/health（经入口链，不再是恒真的 Python 自检）."""
        healthcheck = _instruction(production, "HEALTHCHECK")
        assert "curl -fsS" in healthcheck, healthcheck
        assert re.search(r"http://127\.0\.0\.1[^ ]*/api/v1/system/health", healthcheck), healthcheck

    def test_copy_uses_numeric_owner(self, production: str) -> None:
        """生产阶段全部 COPY 以数值 UID/GID 声明属主."""
        copies = [line for line in production.splitlines() if line.startswith("COPY")]
        assert copies, "生产阶段应有 COPY"
        for line in copies:
            assert "--chown=1000:1000" in line, line

    def test_named_user_is_gone(self) -> None:
        """全文不再出现 appuser / appgroup（基础镜像未建该用户，用户名形态会让容器起不来）."""
        text = _text()
        assert "appuser" not in text
        assert "appgroup" not in text

    def test_port_label_is_8080(self, production: str) -> None:
        """sisys.app.port 标签为 8080."""
        assert 'sisys.app.port="8080"' in production, production

    def test_production_stage_carries_alembic_migrations(self, production: str) -> None:
        """生产阶段 COPY 了 deploy/postgresql/alembic（安装包的一次性迁移服务经 command 覆盖入口执行 alembic）."""
        pattern = r"^COPY --chown=1000:1000 deploy/postgresql/alembic \./deploy/postgresql/alembic$"
        assert re.search(pattern, production, re.M), production
