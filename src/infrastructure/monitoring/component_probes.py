"""基础设施层组件探测适配器模块

实现领域层 ComponentProbePort 的三类适配器：连接管理器包装（PostgreSQL / Redis / Qdrant / Neo4j）、
RabbitMQ 独立短连接、MinIO 官方免认证健康检查端点（HTTP）。

职责边界：适配器只处理自身可识别的确定性失败形态——返回 False → check_failed、非 2xx →
http_<状态码>、内层超时 → timeout（latency_ms=None）；其余连接/传输异常一律原样上抛，
由聚合服务统一转为 UNHEALTHY + 异常类名。detail 只写失败类别名，不含主机、端口与凭据。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import aio_pika
import httpx

from src.domain.ports.component_probe import DEFAULT_PROBE_TIMEOUT_SECONDS, PROBE_INNER_TIMEOUT_RATIO
from src.domain.ports.connection_manager import ConnectionManager
from src.domain.value_objects.component_health import COMPONENTS, ComponentProbeResult, ComponentSpec
from src.domain.value_objects.health_status import HealthStatus

logger = logging.getLogger(__name__)

_MILLISECONDS_PER_SECOND = 1000

#: 屏蔽取消的关闭任务的强引用登记表（任务完成即移除）。事件循环只持任务的弱引用、``asyncio.shield`` 的引用
#: 随外层 future 完成而消失——不显式登记时，外层预算超时后的关闭任务可能在中途被回收（Python 文档：
#: 「Save a reference to the result of this function, to avoid a task disappearing mid-execution」）
_PENDING_CLOSE_TASKS: set[asyncio.Task[None]] = set()


def _spec(name: str) -> ComponentSpec:
    """取 COMPONENTS 中的同名项（探测实例的组件身份与清单同一对象）。"""
    return next(spec for spec in COMPONENTS if spec.name == name)


def _log_abandoned_close_failure(task: asyncio.Task[None]) -> None:
    """外层已放弃等待的关闭任务失败时留痕并取回异常.

    未取回的异常会在任务析构时经事件循环异常处理器输出「Task exception was never retrieved」
    （带堆栈的 ERROR 级噪声）；留痕只含异常类名。
    """
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.warning("组件探测连接的关闭任务失败（外层已放弃等待）: error=%s", type(error).__name__)


async def _close_shielded(connection: Any) -> None:
    """关闭连接并屏蔽取消：外层预算在关闭阶段触发时，关闭仍作为后台任务跑完（常驻进程）.

    关闭任务先登记进模块级集合再等待——登记的强引用让它在 ``shield`` 的外层结束后依然存活。
    外层放弃等待后关闭任务的成败不再有调用方接收：失败由完成回调取回并留痕（正常路径的失败仍由
    调用方处理）。一次性进程（CLI 的 ``asyncio.run``）由 ``asyncio.runners`` 在循环结束时取消剩余任务，
    连接随进程回收。
    """
    task = asyncio.ensure_future(connection.close())
    _PENDING_CLOSE_TASKS.add(task)
    task.add_done_callback(_PENDING_CLOSE_TASKS.discard)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        task.add_done_callback(_log_abandoned_close_failure)
        raise


class ConnectionManagerComponentProbe:
    """连接管理器包装探测（四个存储组件共用）.

    调用各连接管理器自己的 ``health_check()``：返回 True 即健康；返回 False（四个连接管理器
    吞掉异常只返回 False——真实断链最常见的形态）即 check_failed；``health_check()`` 自身抛出的
    异常原样上抛。

    Attributes:
        _manager: 被包装的连接管理器
        _component: 组件身份与关键性
    """

    def __init__(self, manager: ConnectionManager, component: ComponentSpec) -> None:
        """初始化探测.

        Args:
            manager: 连接管理器（组合根注册的四个 *_connection_manager 之一）
            component: 组件身份与关键性
        """
        self._manager = manager
        self._component = component

    @property
    def component(self) -> ComponentSpec:
        """被探测组件的身份与关键性."""
        return self._component

    async def probe(self) -> ComponentProbeResult:
        """执行一次 ``health_check()`` 并测得耗时.

        Returns:
            健康或 check_failed 的探测结果

        Raises:
            Exception: ``health_check()`` 自身抛出的异常原样上抛
        """
        started = time.perf_counter()
        healthy = await self._manager.health_check()
        latency_ms = (time.perf_counter() - started) * _MILLISECONDS_PER_SECOND
        if healthy:
            return ComponentProbeResult(
                name=self._component.name,
                critical=self._component.critical,
                status=HealthStatus.HEALTHY,
                latency_ms=latency_ms,
                detail=None,
            )
        return ComponentProbeResult(
            name=self._component.name,
            critical=self._component.critical,
            status=HealthStatus.UNHEALTHY,
            latency_ms=latency_ms,
            detail="check_failed",
        )


class RabbitMQComponentProbe:
    """RabbitMQ 独立短连接探测.

        以 ``aio_pika.connect`` 建独立短连接后立即关闭——不复用发布器的长连接。连接函数与内层
        超时可注入（单测注入挂起形态）。内层超时严格小于外层预算（预算的 0.8 倍）并以
        ``asyncio.wait_for`` 双层施加——收口 ``connection.ready()`` 在 aio_pika 自身 wait_for 之外的悬空面。

    Attributes:
        _connect: 连接函数（缺省 aio_pika.connect）
        _inner_timeout: 内层超时（秒）
        _component: 组件身份（关键组件 rabbitmq）
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        virtual_host: str,
        connect: Callable[..., Any] = aio_pika.connect,
        inner_timeout: float = DEFAULT_PROBE_TIMEOUT_SECONDS * PROBE_INNER_TIMEOUT_RATIO,
        component: ComponentSpec | None = None,
    ) -> None:
        """初始化探测.

        Args:
            host: RabbitMQ 主机
            port: RabbitMQ 端口
            username: 登录用户名（aio-pika 的关键字是 login）
            password: 登录口令
            virtual_host: 虚拟主机（aio-pika 的关键字是 virtualhost）
            connect: 连接函数（缺省 aio_pika.connect）
            inner_timeout: 内层超时（秒）——须严格小于聚合服务的外层预算
            component: 组件身份（缺省取 COMPONENTS 的 rabbitmq 项）
        """
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._virtual_host = virtual_host
        self._connect = connect
        self._inner_timeout = inner_timeout
        self._component = component if component is not None else _spec("rabbitmq")

    @property
    def component(self) -> ComponentSpec:
        """被探测组件的身份与关键性."""
        return self._component

    async def probe(self) -> ComponentProbeResult:
        """建独立短连接、用毕即关.

        Returns:
            连接成功即健康；内层超时 → unhealthy + timeout（latency_ms 为 None）

        Raises:
            Exception: 连接失败等传输异常原样上抛（由聚合服务统一转异常类名）
        """
        started = time.perf_counter()
        try:
            connection = await asyncio.wait_for(
                self._connect(
                    host=self._host,
                    port=self._port,
                    login=self._username,
                    password=self._password,
                    virtualhost=self._virtual_host,
                    timeout=self._inner_timeout,
                ),
                timeout=self._inner_timeout,
            )
        except TimeoutError:
            return ComponentProbeResult(
                name=self._component.name,
                critical=self._component.critical,
                status=HealthStatus.UNHEALTHY,
                latency_ms=None,
                detail="timeout",
            )
        try:
            await _close_shielded(connection)
        finally:
            latency_ms = (time.perf_counter() - started) * _MILLISECONDS_PER_SECOND
        return ComponentProbeResult(
            name=self._component.name,
            critical=self._component.critical,
            status=HealthStatus.HEALTHY,
            latency_ms=latency_ms,
            detail=None,
        )


class MinioHttpHealthProbe:
    """MinIO 官方免认证健康检查端点探测（HTTP HEAD ``/minio/health/cluster``）.

    MinIO 的 ``cluster`` 端点在写 quorum 不可用时返回 503（``live`` 永不返回 503——不可判别）。
    每次探测新建 ``httpx.AsyncClient`` 并在 ``async with`` 内用毕即关——SINGLETON 探测实例
    没有生命周期钩子，不在工厂期持有长连接。请求超时取预算的 0.8 倍、可被外层取消、不占线程。
    客户端以 ``trust_env=False`` 构造——不读环境变量里的代理配置，与 minio-py 缺省客户端（不读代理
    环境变量）同口径：探测与被探测的真实路径须一致，否则设了 ``HTTP_PROXY`` 而 MinIO 主机不在
    ``NO_PROXY`` 的环境里会经代理误判。

    Attributes:
        _endpoint: host:port 形态的端点
        _secure: 是否走 HTTPS
        _transport: HTTP 传输（测试经它挂 httpx.MockTransport；缺省 None 即 httpx 缺省传输）
        _timeout: 请求超时（秒）
        _component: 组件身份（非关键组件 minio）
    """

    HEALTH_PATH: str = "/minio/health/cluster"

    def __init__(
        self,
        endpoint: str,
        *,
        secure: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = DEFAULT_PROBE_TIMEOUT_SECONDS * PROBE_INNER_TIMEOUT_RATIO,
        component: ComponentSpec | None = None,
    ) -> None:
        """初始化探测.

        Args:
            endpoint: host:port 形态的端点
            secure: 是否走 HTTPS（部署面 MinIO 为单节点明文 HTTP）
            transport: HTTP 传输（统一注入点——单测传 httpx.MockTransport）
            timeout: 请求超时（秒）
            component: 组件身份（缺省取 COMPONENTS 的 minio 项）
        """
        self._endpoint = endpoint
        self._secure = secure
        self._transport = transport
        self._timeout = timeout
        self._component = component if component is not None else _spec("minio")

    @property
    def component(self) -> ComponentSpec:
        """被探测组件的身份与关键性."""
        return self._component

    async def probe(self) -> ComponentProbeResult:
        """对健康检查端点发一次 HEAD 请求.

        Returns:
            2xx 即健康；非 2xx → unhealthy + http_<状态码>；请求超时 → unhealthy + timeout

        Raises:
            httpx.HTTPError: 连接异常等传输异常原样上抛（由聚合服务统一转异常类名）
        """
        url = f"{'https' if self._secure else 'http'}://{self._endpoint}{self.HEALTH_PATH}"
        started = time.perf_counter()
        async with httpx.AsyncClient(transport=self._transport, trust_env=False) as client:
            try:
                response = await client.head(url, timeout=self._timeout)
            except httpx.TimeoutException:
                return ComponentProbeResult(
                    name=self._component.name,
                    critical=self._component.critical,
                    status=HealthStatus.UNHEALTHY,
                    latency_ms=None,
                    detail="timeout",
                )
        latency_ms = (time.perf_counter() - started) * _MILLISECONDS_PER_SECOND
        if 200 <= response.status_code < 300:
            return ComponentProbeResult(
                name=self._component.name,
                critical=self._component.critical,
                status=HealthStatus.HEALTHY,
                latency_ms=latency_ms,
                detail=None,
            )
        return ComponentProbeResult(
            name=self._component.name,
            critical=self._component.critical,
            status=HealthStatus.UNHEALTHY,
            latency_ms=latency_ms,
            detail=f"http_{response.status_code}",
        )
