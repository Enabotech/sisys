"""组件探测适配器单元测试（Story 7-4）.

验证三类探测适配器（Task 4B——DC-19）：
- 连接管理器包装：True → healthy 带耗时；False → unhealthy + check_failed；抛异常 → 原样上抛
- RabbitMQ：独立短连接（连接后关闭、不复用发布器连接）；连接函数与内层超时可注入；
  注入忽略超时的挂起连接函数时对 ``probe()`` 包外层 ``wait_for`` → 正常返回 timeout 而非抛 TimeoutError
- MinIO HTTP 健康端点（经注入的 ``transport`` 挂 ``httpx.MockTransport``，不访问真实网络）：
  200 → healthy；503 → unhealthy + http_503；连接异常 → 原样上抛；请求超时等于探测预算的 0.8 倍；
  构造 HTTP 客户端时显式 ``trust_env=False``（不读代理环境变量——与 minio-py 缺省客户端同口径）
- RabbitMQ 连接关闭加屏蔽并显式保活（外层预算在关闭阶段触发时关闭仍完成——代码审查 Round 1）
- 各类确定性 ``detail`` 不含配置口令

Run with:
    poetry run pytest tests/unit/infrastructure/monitoring/test_component_probes.py -v
"""

from __future__ import annotations

import asyncio
import gc
import logging
import time
import weakref
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from src.domain.ports.component_probe import (
    DEFAULT_PROBE_TIMEOUT_SECONDS,
    PROBE_INNER_TIMEOUT_RATIO,
    ComponentProbePort,
)
from src.domain.value_objects.component_health import COMPONENTS, ComponentProbeResult, ComponentSpec
from src.domain.value_objects.health_status import HealthStatus
from src.infrastructure.monitoring import component_probes as component_probes_module
from src.infrastructure.monitoring.component_probes import (
    ConnectionManagerComponentProbe,
    MinioHttpHealthProbe,
    RabbitMQComponentProbe,
)

_INNER_TIMEOUT = DEFAULT_PROBE_TIMEOUT_SECONDS * PROBE_INNER_TIMEOUT_RATIO
_SECRET = "s3cr3t-pass"  # pragma: allowlist secret


def _spec(name: str = "postgresql") -> ComponentSpec:
    return next(spec for spec in COMPONENTS if spec.name == name)


class TestConnectionManagerProbe:
    """连接管理器包装（四个存储组件共用）。"""

    async def test_healthy_check_returns_healthy_with_latency(self) -> None:
        """health_check() 返回 True → healthy、耗时非负、无失败类别."""
        manager = AsyncMock()
        manager.health_check.return_value = True
        probe = ConnectionManagerComponentProbe(manager, _spec("postgresql"))

        result = await probe.probe()

        assert (result.name, result.critical, result.status) == ("postgresql", True, HealthStatus.HEALTHY)
        assert result.latency_ms is not None and result.latency_ms >= 0
        assert result.detail is None

    async def test_false_check_maps_to_check_failed(self) -> None:
        """health_check() 返回 False（四个连接管理器吞掉异常的形态）→ unhealthy + check_failed，耗时仍测得."""
        manager = AsyncMock()
        manager.health_check.return_value = False
        probe = ConnectionManagerComponentProbe(manager, _spec("neo4j"))

        result = await probe.probe()

        assert result.status == HealthStatus.UNHEALTHY
        assert result.detail == "check_failed"
        assert result.latency_ms is not None and result.latency_ms >= 0

    async def test_latency_is_measured_in_milliseconds(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """耗时以毫秒计（两次读钟相差 0.012 秒 → 12.0 毫秒）；打桩在用例返回前还原——pytest 自身也读 perf_counter."""
        manager = AsyncMock()
        manager.health_check.return_value = False
        probe = ConnectionManagerComponentProbe(manager, _spec("neo4j"))
        ticks = iter([1.0, 1.012])

        with monkeypatch.context() as patched:
            patched.setattr(time, "perf_counter", lambda: next(ticks, 1.012))
            result = await probe.probe()

        assert result.latency_ms == pytest.approx(12.0)

    async def test_raised_exception_propagates_unchanged(self) -> None:
        """探测抛出的异常原样上抛（由聚合服务统一转为异常类名）."""
        sentinel = RuntimeError("boom")
        manager = AsyncMock()
        manager.health_check.side_effect = sentinel
        probe = ConnectionManagerComponentProbe(manager, _spec("qdrant"))

        with pytest.raises(RuntimeError) as exc_info:
            await probe.probe()
        assert exc_info.value is sentinel

    def test_component_identity_is_exposed(self) -> None:
        """component 属性与注入的组件身份相等；实例满足 ComponentProbePort."""
        probe = ConnectionManagerComponentProbe(AsyncMock(), _spec("redis"))
        assert probe.component is _spec("redis")
        assert isinstance(probe, ComponentProbePort)


class _HangingConnect:
    """忽略 timeout 形参的挂起连接函数（模拟 aio_pika 的 ready() 悬空面）."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        await asyncio.sleep(30)
        raise AssertionError("不可达")


class TestRabbitMQProbe:
    """RabbitMQ 独立短连接探测."""

    def _probe(self, connect: Any = None) -> RabbitMQComponentProbe:
        arguments: dict[str, Any] = {
            "host": "mq.example",
            "port": 5672,
            "username": "guest",
            "password": _SECRET,
            "virtual_host": "/",
        }
        if connect is not None:
            arguments["connect"] = connect
        return RabbitMQComponentProbe(**arguments)

    async def test_uses_an_independent_short_lived_connection(self) -> None:
        """以 aio_pika.connect 形参建连并立即关闭（不复用发布器连接）；内层超时为预算的 0.8 倍."""
        connection = MagicMock(close=AsyncMock())
        connect = AsyncMock(return_value=connection)
        probe = self._probe(connect)

        result = await probe.probe()

        assert (result.status, result.detail) == (HealthStatus.HEALTHY, None)
        assert result.latency_ms is not None and result.latency_ms >= 0
        connect.assert_called_once()
        kwargs = connect.call_args.kwargs
        assert (kwargs["host"], kwargs["port"]) == ("mq.example", 5672)
        assert (kwargs["login"], kwargs["password"], kwargs["virtualhost"]) == ("guest", _SECRET, "/")
        assert kwargs["timeout"] == pytest.approx(_INNER_TIMEOUT)
        connection.close.assert_awaited_once()

    async def test_connection_failure_propagates_unchanged(self) -> None:
        """连接失败原样上抛（由聚合服务转为异常类名）."""
        sentinel = ConnectionRefusedError("refused")
        connect = AsyncMock(side_effect=sentinel)
        probe = self._probe(connect)

        with pytest.raises(ConnectionRefusedError) as exc_info:
            await probe.probe()
        assert exc_info.value is sentinel

    async def test_hanging_connect_is_cut_by_the_inner_timeout(self) -> None:
        """注入忽略超时的挂起连接函数、对 probe() 包外层 wait_for → 正常返回 timeout（而非抛 TimeoutError）."""
        probe = self._probe(_HangingConnect())
        # 内层超时缩小注入：不实等 1.6 秒
        probe._inner_timeout = 0.05

        started = time.perf_counter()
        result = await asyncio.wait_for(probe.probe(), timeout=DEFAULT_PROBE_TIMEOUT_SECONDS)
        elapsed = time.perf_counter() - started

        assert (result.status, result.detail, result.latency_ms) == (HealthStatus.UNHEALTHY, "timeout", None)
        assert elapsed < 1.0, "内层超时应先于外层预算触发"

    def test_default_connect_is_aio_pika_connect(self) -> None:
        """缺省连接函数是 aio_pika.connect."""
        import aio_pika

        assert self._probe()._connect is aio_pika.connect

    def test_default_inner_timeout_is_strictly_below_the_outer_budget(self) -> None:
        """缺省内层超时严格小于外层预算（等于时外层定时器先注册必先触发，内层自行失败不可达）."""
        assert self._probe()._inner_timeout == pytest.approx(_INNER_TIMEOUT)
        assert self._probe()._inner_timeout < DEFAULT_PROBE_TIMEOUT_SECONDS

    def test_component_identity(self) -> None:
        """组件身份为关键组件 rabbitmq."""
        assert self._probe().component is _spec("rabbitmq")
        assert self._probe().component.critical is True


class TestRabbitMQProbeCloseShielding:
    """连接关闭加屏蔽并显式保活：外层预算在关闭阶段触发时，关闭仍作为后台任务跑完（常驻进程）."""

    @staticmethod
    def _probe(connect: Any) -> RabbitMQComponentProbe:
        return RabbitMQComponentProbe(
            host="mq.example",
            port=5672,
            username="guest",
            password=_SECRET,
            virtual_host="/",
            connect=connect,
            inner_timeout=5.0,
        )

    async def test_close_is_shielded_from_the_outer_budget(self) -> None:
        """关闭期间外层预算到期：probe() 以 TimeoutError 返回，放行后关闭完成；登记表随之清空."""
        closed = asyncio.Event()
        release = asyncio.Event()

        class _SlowCloseConnection:
            async def close(self) -> None:
                await release.wait()
                closed.set()

        probe = self._probe(AsyncMock(return_value=_SlowCloseConnection()))
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(probe.probe(), timeout=0.02)

        release.set()
        await asyncio.wait_for(closed.wait(), timeout=1.0)
        assert not component_probes_module._PENDING_CLOSE_TASKS

    async def test_close_task_survives_garbage_collection(self) -> None:
        """关闭任务由显式登记的强引用保活：外层超时后连接只剩弱引用并 GC，经弱引用放行仍能完成关闭.

        放行事件只经连接自身可达——裸 ``await asyncio.shield(connection.close())`` 下，连接与事件随关闭任务
        一并被回收、无从放行（事件循环只持任务的弱引用）。
        """
        outcome: dict[str, bool] = {}
        handles: list[Any] = []

        class _SelfContainedConnection:
            """放行事件由连接自身持有（连接被回收即无从放行）."""

            def __init__(self) -> None:
                self.release = asyncio.Event()

            async def close(self) -> None:
                await self.release.wait()
                outcome["closed"] = True

        async def _connect(**kwargs: Any) -> Any:
            connection = _SelfContainedConnection()
            handles.append(weakref.ref(connection))
            return connection

        probe = self._probe(_connect)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(probe.probe(), timeout=0.02)

        gc.collect()
        connection = handles[0]()
        assert connection is not None, "连接应被登记在册的关闭任务保活"
        connection.release.set()
        for _ in range(200):
            if outcome:
                break
            await asyncio.sleep(0.01)
        assert outcome == {"closed": True}
        assert not component_probes_module._PENDING_CLOSE_TASKS

    async def test_abandoned_close_failure_is_retrieved_and_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        """被外层预算遗弃的关闭任务随后抛错：异常被取回并留一条只含类名的 WARNING.

        未取回的异常会在任务析构时经事件循环异常处理器输出「Task exception was never retrieved」
        （带堆栈的 ERROR 级噪声——故障期每次探测一条）。以 WARNING 的有无判定，不依赖 GC 时机。
        """
        release = asyncio.Event()
        handler_messages: list[str] = []
        loop = asyncio.get_running_loop()
        original_handler = loop.get_exception_handler()
        loop.set_exception_handler(lambda _loop, context: handler_messages.append(str(context.get("message"))))

        class _FailingCloseConnection:
            async def close(self) -> None:
                await release.wait()
                raise RuntimeError("raw close detail")

        try:
            probe = self._probe(AsyncMock(return_value=_FailingCloseConnection()))
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(probe.probe(), timeout=0.02)

            with caplog.at_level(logging.WARNING, logger="src.infrastructure.monitoring.component_probes"):
                release.set()
                for _ in range(200):
                    if not component_probes_module._PENDING_CLOSE_TASKS:
                        break
                    await asyncio.sleep(0.01)
        finally:
            loop.set_exception_handler(original_handler)

        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 1, "被遗弃的关闭任务失败应恰留一条 WARNING"
        assert "RuntimeError" in warnings[0].getMessage()
        assert "raw close detail" not in warnings[0].getMessage(), "留痕只含类名，不含异常消息"
        assert handler_messages == [], "异常应已被取回——循环异常处理器不应收到「Task exception was never retrieved」"
        assert not component_probes_module._PENDING_CLOSE_TASKS


def _mock_transport(handler: Any) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


class TestMinioHttpProbe:
    """MinIO 官方健康检查端点探测（经 MockTransport，不访问真实网络）。"""

    def test_request_targets_the_cluster_health_endpoint_with_inner_timeout(self) -> None:
        """HEAD /minio/health/cluster；请求超时等于探测预算的 0.8 倍；URL 方案随 secure."""
        seen: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["method"] = request.method
            seen["timeout"] = request.extensions["timeout"]
            return httpx.Response(200)

        probe = MinioHttpHealthProbe("minio.example:9000", transport=_mock_transport(handler))

        result = asyncio.run(probe.probe())

        assert (result.status, result.detail) == (HealthStatus.HEALTHY, None)
        assert result.latency_ms is not None and result.latency_ms >= 0
        assert seen["method"] == "HEAD"
        assert seen["url"] == "http://minio.example:9000/minio/health/cluster"
        assert set(seen["timeout"].values()) == {_INNER_TIMEOUT}

    def test_secure_flag_switches_to_https(self) -> None:
        """secure=True 时 URL 方案为 https."""
        seen: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            return httpx.Response(200)

        asyncio.run(MinioHttpHealthProbe("minio.example:9000", secure=True, transport=_mock_transport(handler)).probe())

        assert seen["url"].startswith("https://")

    @pytest.mark.parametrize("status", [503, 500, 404, 302, 301, 101])
    def test_non_2xx_maps_to_http_status_detail(self, status: int) -> None:
        """非 2xx（含重定向）→ unhealthy + http_<状态码>，耗时仍测得."""
        probe = MinioHttpHealthProbe("minio.example:9000", transport=_mock_transport(lambda request: httpx.Response(status)))

        result = asyncio.run(probe.probe())

        assert result.status == HealthStatus.UNHEALTHY
        assert result.detail == f"http_{status}"
        assert result.latency_ms is not None

    @pytest.mark.parametrize("status", [200, 204, 299])
    def test_any_2xx_is_healthy(self, status: int) -> None:
        """2xx 全域健康（不只有 200）."""
        probe = MinioHttpHealthProbe("minio.example:9000", transport=_mock_transport(lambda request: httpx.Response(status)))

        result = asyncio.run(probe.probe())

        assert (result.status, result.detail) == (HealthStatus.HEALTHY, None)

    def test_connect_error_propagates_unchanged(self) -> None:
        """连接异常原样上抛（由聚合服务转为异常类名）."""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        probe = MinioHttpHealthProbe("minio.example:9000", transport=_mock_transport(handler))

        with pytest.raises(httpx.ConnectError):
            asyncio.run(probe.probe())

    def test_timeout_exception_maps_to_timeout(self) -> None:
        """httpx.TimeoutException → unhealthy、latency_ms=None、detail == timeout."""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("read timed out")

        probe = MinioHttpHealthProbe("minio.example:9000", transport=_mock_transport(handler))

        result = asyncio.run(probe.probe())

        assert (result.status, result.detail, result.latency_ms) == (HealthStatus.UNHEALTHY, "timeout", None)

    def test_default_request_timeout_is_strictly_below_the_outer_budget(self) -> None:
        """缺省请求超时等于预算的 0.8 倍、严格小于外层预算."""
        assert MinioHttpHealthProbe("minio.example:9000")._timeout == pytest.approx(_INNER_TIMEOUT)
        assert MinioHttpHealthProbe("minio.example:9000")._timeout < DEFAULT_PROBE_TIMEOUT_SECONDS

    def test_component_identity(self) -> None:
        """组件身份为非关键组件 minio."""
        assert MinioHttpHealthProbe("minio.example:9000").component is _spec("minio")
        assert isinstance(MinioHttpHealthProbe("minio.example:9000"), ComponentProbePort)

    def test_probe_client_does_not_trust_proxy_environment_variables(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """构造 httpx.AsyncClient 时显式 trust_env=False——与 minio-py 缺省客户端（不读代理环境变量）同口径.

        设了 HTTP_PROXY 而 MinIO 主机不在 NO_PROXY 的环境里，读环境代理的探测会经代理、真实对象存储直连。
        显式 transport 下环境代理本就不生效，用例只能捕获构造实参。
        """
        captured: dict[str, Any] = {}
        real_client = httpx.AsyncClient

        def _capture(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            captured.update(kwargs)
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", _capture)
        probe = MinioHttpHealthProbe("minio.example:9000", transport=_mock_transport(lambda request: httpx.Response(200)))

        result: ComponentProbeResult = asyncio.run(probe.probe())

        assert result.status is HealthStatus.HEALTHY
        assert captured.get("trust_env") is False


class TestDetailHygiene:
    """detail 脱敏：只写失败类别名，不含主机、端口与凭据。"""

    async def test_rabbitmq_failure_details_never_carry_the_password(self) -> None:
        """RabbitMQ 连接失败的异常消息含口令时，由聚合服务转成的类名不携带它——探测自身不产出 detail.

        本用例锁定探测侧契约：连接异常原样上抛、不构造带消息的 detail（异常路径不返回结果）。
        """
        connect = AsyncMock(side_effect=RuntimeError(f"auth failed for password={_SECRET}"))
        probe = RabbitMQComponentProbe(
            host="h", port=5672, username="guest", password=_SECRET, virtual_host="/", connect=connect
        )

        with pytest.raises(RuntimeError):
            await probe.probe()

    async def test_check_failed_detail_is_a_bare_category(self) -> None:
        """check_failed 不含任何配置值（配置对象根本不进入连接管理器包装探测）."""
        manager = AsyncMock()
        manager.health_check.return_value = False
        result = await ConnectionManagerComponentProbe(manager, _spec("postgresql")).probe()
        assert result.detail == "check_failed"
        assert _SECRET not in repr(result)

    def test_minio_http_detail_is_a_bare_status_category(self) -> None:
        """http_<状态码> 不含端点与口令."""
        probe = MinioHttpHealthProbe("minio.example:9000", transport=_mock_transport(lambda request: httpx.Response(403)))
        result: ComponentProbeResult = asyncio.run(probe.probe())
        assert result.detail == "http_403"
        assert "minio.example" not in (result.detail or "")
