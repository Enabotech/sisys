"""领域层组件探测基础端口模块

六个基础设施组件的探测抽象：聚合服务对每个 ``probe()`` 施加统一超时
（``DEFAULT_PROBE_TIMEOUT_SECONDS``），探测适配器只处理自身可识别的确定性失败形态，
其余连接/传输异常原样上抛、由聚合服务统一转为失败类别名。实现类位于 infrastructure 层
（连接管理器包装 / RabbitMQ 短连接 / MinIO HTTP 健康端点三类），也可替换为其他同类技术的实现。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.domain.value_objects.component_health import ComponentProbeResult, ComponentSpec

#: 默认探测预算（秒）——聚合服务的超时权威
DEFAULT_PROBE_TIMEOUT_SECONDS: float = 2.0

#: 内层超时比例：自带超时的探测（RabbitMQ 连接、MinIO HTTP 请求）取预算的该比例——
#: 与外层预算相等时外层定时器先注册必先触发，内层「自行失败」不可达
PROBE_INNER_TIMEOUT_RATIO: float = 0.8


@runtime_checkable
class ComponentProbePort(Protocol):
    """组件探测抽象端口."""

    @property
    def component(self) -> ComponentSpec:
        """被探测组件的身份与关键性（与 COMPONENTS 中的同名项相等）."""
        ...

    async def probe(self) -> ComponentProbeResult:
        """执行一次探活并返回结果.

        仅处理自身可识别的确定性失败形态（返回 False / 非 2xx / 内层超时）；
        其余连接/传输异常原样上抛，由聚合服务统一转为 UNHEALTHY + 异常类名。
        ``detail`` 只写失败类别名，不含主机、端口与凭据。
        """
        ...
