"""领域层组件健康值对象模块

基础设施组件的身份（ComponentSpec）、六组件清单（COMPONENTS——顺序与关键性的单一真源）
与单次探测结果（ComponentProbeResult）；仅使用标准库，不变量违例抛 EntityValidationError（242）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.domain.exceptions import EntityValidationError
from src.domain.value_objects.health_status import HealthStatus

#: 组件名形态：小写字母开头的标识符（字母、数字、下划线）
_COMPONENT_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class ComponentSpec:
    """组件身份与关键性（不可变值对象）

    Attributes:
        name: 组件名（非空小写标识符）
        critical: 是否关键组件（不健康时系统状态为 unhealthy）
    """

    name: str
    critical: bool

    def __post_init__(self) -> None:
        """校验组件名形态，违例抛 EntityValidationError."""
        if not isinstance(self.name, str) or not _COMPONENT_NAME_PATTERN.fullmatch(self.name):
            raise EntityValidationError(
                message=f"component name must be a non-empty lowercase identifier: {self.name!r}",
                context={"entity": "ComponentSpec", "field": "name"},
            )


@dataclass(frozen=True)
class ComponentProbeResult:
    """单个组件的一次探测结果（不可变值对象）

    Attributes:
        name: 组件名
        critical: 是否关键组件
        status: 组件健康状态（healthy / unhealthy）
        latency_ms: 探测耗时（毫秒）——探测完成时非负，超时取消时为 None
        detail: 失败类别名（timeout / 异常类名 / check_failed / http_<状态码>）；健康时为 None
    """

    name: str
    critical: bool
    status: HealthStatus
    latency_ms: float | None
    detail: str | None

    def __post_init__(self) -> None:
        """校验耗时非负与「健康即有耗时且无失败类别」，违例抛 EntityValidationError."""
        if self.latency_ms is not None and not (self.latency_ms >= 0):
            raise EntityValidationError(
                message=f"latency_ms must be non-negative: {self.latency_ms!r}",
                context={"entity": "ComponentProbeResult", "field": "latency_ms"},
            )
        if self.status == HealthStatus.HEALTHY:
            if self.latency_ms is None:
                raise EntityValidationError(
                    message="latency_ms must not be None when status is healthy",
                    context={"entity": "ComponentProbeResult", "field": "latency_ms"},
                )
            if self.detail is not None:
                raise EntityValidationError(
                    message="detail must be None when status is healthy",
                    context={"entity": "ComponentProbeResult", "field": "detail"},
                )


#: 六个基础设施组件（固定顺序；postgresql / redis / rabbitmq 为关键组件）
COMPONENTS: tuple[ComponentSpec, ...] = (
    ComponentSpec(name="postgresql", critical=True),
    ComponentSpec(name="redis", critical=True),
    ComponentSpec(name="qdrant", critical=False),
    ComponentSpec(name="minio", critical=False),
    ComponentSpec(name="neo4j", critical=False),
    ComponentSpec(name="rabbitmq", critical=True),
)
