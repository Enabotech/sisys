"""基础设施层健康度仪表盘工厂模块

component_health_probes 端口的注册工厂住本模块（组合根零私有函数纪律）：按 COMPONENTS 的固定
顺序装配六个探测适配器——四个连接管理器包装、MinIO HTTP 健康端点探测、RabbitMQ 独立短连接探测。
两处内层超时统一取 ``DEFAULT_PROBE_TIMEOUT_SECONDS × PROBE_INNER_TIMEOUT_RATIO``（引自领域层
component_probe 端口模块，与聚合服务的 DashboardPolicy 同源引用）；连接参数与端点在工厂内
自配置提取原始值注入——探测适配器不 import 配置对象。
"""

from __future__ import annotations

from typing import Any

from src.domain.ports.component_probe import DEFAULT_PROBE_TIMEOUT_SECONDS, PROBE_INNER_TIMEOUT_RATIO
from src.domain.value_objects.component_health import COMPONENTS
from src.infrastructure.monitoring.component_probes import (
    ConnectionManagerComponentProbe,
    MinioHttpHealthProbe,
    RabbitMQComponentProbe,
)

#: 内层超时（RabbitMQ 连接与 MinIO HTTP 请求共用）
_INNER_TIMEOUT_SECONDS: float = DEFAULT_PROBE_TIMEOUT_SECONDS * PROBE_INNER_TIMEOUT_RATIO


def _component(name: str) -> Any:
    """取 COMPONENTS 中的同名项."""
    return next(spec for spec in COMPONENTS if spec.name == name)


def build_component_probes(resolver: Any) -> tuple[Any, ...]:
    """component_health_probes 端口注册工厂——返回六个探测适配器（顺序与 COMPONENTS 一致）.

    Args:
        resolver: 端口解析器（spec.impl(resolver=self) 约定）

    Returns:
        (postgresql, redis, qdrant, minio, neo4j, rabbitmq) 六个探测实例
    """
    from src.infrastructure.config.minio import MinIOConfig
    from src.infrastructure.config.rabbitmq import RabbitMQConfig

    minio_config = MinIOConfig.from_env()
    rabbitmq_config = RabbitMQConfig.from_env()
    return (
        ConnectionManagerComponentProbe(resolver.resolve("postgresql_connection_manager"), _component("postgresql")),
        ConnectionManagerComponentProbe(resolver.resolve("redis_connection_manager"), _component("redis")),
        ConnectionManagerComponentProbe(resolver.resolve("qdrant_connection_manager"), _component("qdrant")),
        MinioHttpHealthProbe(minio_config.endpoint, secure=minio_config.secure, timeout=_INNER_TIMEOUT_SECONDS),
        ConnectionManagerComponentProbe(resolver.resolve("neo4j_connection_manager"), _component("neo4j")),
        RabbitMQComponentProbe(
            host=rabbitmq_config.host,
            port=rabbitmq_config.port,
            username=rabbitmq_config.username,
            password=rabbitmq_config.password,
            virtual_host=rabbitmq_config.virtual_host,
            inner_timeout=_INNER_TIMEOUT_SECONDS,
        ),
    )
