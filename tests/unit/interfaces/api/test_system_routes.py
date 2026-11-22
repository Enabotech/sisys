"""system 路由族单元测试（Story 7-2 Task 1——health 轻量形态 + metrics 真实采集）。

承载面钦定（R3-6）：metrics 断言住本文件（resolve 真实 collect 零 IO——
build_metrics_port 进程级单例内存对象）；验收 AC-1×2 场景聚焦挂载可达+health。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware


def _make_system_app() -> TestClient:
    """装配 system 路由族应用（裸 FastAPI→中间件→handlers→路由工厂 DI→TestClient）。"""
    from src.domain.ports.resolver import get_resolver
    from src.interfaces.api.monitoring import create_metrics_router
    from src.interfaces.api.system import create_system_router

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)
    app.include_router(create_system_router())
    app.include_router(
        create_metrics_router(metrics_port=get_resolver().resolve("metrics")),
        prefix="/api/v1/system",
    )
    return TestClient(app)


class TestSystemHealth:
    """health 轻量存活探测（认证豁免面——AC-1/AC-3 设计豁免）。"""

    def test_health_returns_200_without_token(self) -> None:
        """无认证 GET /api/v1/system/health → 200（设计豁免——存活探测）。"""
        resp = _make_system_app().get("/api/v1/system/health")
        assert resp.status_code == 200

    def test_health_body_status_ok_with_version(self) -> None:
        """health 响应 {status: ok, version} 轻量形态。"""
        body = _make_system_app().get("/api/v1/system/health").json()
        assert body["status"] == "ok"
        assert isinstance(body["version"], str)
        assert body["version"], "version 非空（importlib.metadata 装配期解析）"

    def test_health_lightweight_no_storage_io(self) -> None:
        """health 不连真实存储（轻量探测——响应时间约束承载）。"""
        import time

        client = _make_system_app()
        start = time.monotonic()
        resp = client.get("/api/v1/system/health")
        elapsed_ms = (time.monotonic() - start) * 1000
        assert resp.status_code == 200
        assert elapsed_ms < 1000, f"health 应为轻量探测（<1s），实得 {elapsed_ms:.0f}ms——疑似连接真实存储"


class TestSystemMetrics:
    """metrics 端点（既有形态豁免认证——Prometheus 抓取形态，R6 三态口径②）。"""

    def test_metrics_returns_200_without_token(self) -> None:
        """无认证 GET /api/v1/system/metrics → 200（Prometheus 抓取形态豁免）。"""
        resp = _make_system_app().get("/api/v1/system/metrics")
        assert resp.status_code == 200

    def test_metrics_prometheus_text_format(self) -> None:
        """metrics 响应为 Prometheus 文本格式（真实 collect 零 IO）。"""
        text = _make_system_app().get("/api/v1/system/metrics").text
        assert "# HELP" in text or "# TYPE" in text, "非 Prometheus 文本格式"


class TestFallbackBranches:
    """三级 fallback 分支覆盖（auth_service 中间级+版本兜底——伞形覆盖补齐）。"""

    def test_health_version_fallback_when_package_missing(self) -> None:
        """importlib PackageNotFoundError 兜底分支（0.0.0 常量——mock 触发）。"""
        import importlib.metadata
        from unittest.mock import patch

        from src.interfaces.api import system as system_module

        def _raise_missing(name: str) -> str:
            raise importlib.metadata.PackageNotFoundError(name)

        with patch.object(importlib.metadata, "version", _raise_missing):
            assert system_module._resolve_package_version() == "0.0.0"
