"""基础设施层 API 网关配置模块（Story 7-3 — GatewayConfig）

提供网关准入判定的全部可调参数：五档限流配额、可信代理网段、指标端点来源网络、请求体三层上限、
路径长度上限与两个开关。装配侧注入网关服务与中间件——领域层不读环境变量。

解析口径：
- 整数须为正整数（两侧空白容忍，不接受小数）
- 布尔只接受 true/1/yes 与 false/0/no（大小写不敏感）——其余取值即非法，不静默当作假
- CIDR 列表以逗号分隔、每项剥离首尾空白、空项忽略，每项须是主机位为零的合法网段；
  IPv4 映射网段（::ffff:a.b.c.d/n）须写成 IPv4 网段——地址在判定前已归一为 IPv4，映射形态的条目永不命中
- GATEWAY_TRUSTED_PROXIES 另要求前缀长度不小于 8（IPv4）或 16（IPv6）——/0 与
  0.0.0.0/1 + 128.0.0.0/1 这类等价于无条件采信转发头的写法一并拒绝
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from typing import Any, NoReturn

from src.domain.exceptions import ConfigurationError

Network = ipaddress.IPv4Network | ipaddress.IPv6Network

_TRUSTED_PROXIES_ENV = "GATEWAY_TRUSTED_PROXIES"
_METRICS_NETWORKS_ENV = "GATEWAY_METRICS_ALLOWED_NETWORKS"
_MIN_TRUSTED_PREFIX_V4 = 8
_MIN_TRUSTED_PREFIX_V6 = 16

_TRUE_VALUES = frozenset({"true", "1", "yes"})
_FALSE_VALUES = frozenset({"false", "0", "no"})

# (环境变量, 配置字段)——正整数键；未设置时取字段缺省值
_POSITIVE_INT_SCHEMA: tuple[tuple[str, str], ...] = (
    ("GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE", "ip_requests_per_minute"),
    ("GATEWAY_RATE_LIMIT_IP_BURST", "ip_burst"),
    ("GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE", "auth_requests_per_minute"),
    ("GATEWAY_RATE_LIMIT_AUTH_BURST", "auth_burst"),
    ("GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE", "user_requests_per_minute"),
    ("GATEWAY_RATE_LIMIT_USER_BURST", "user_burst"),
    ("GATEWAY_RATE_LIMIT_USER_UPLOAD_REQUESTS_PER_MINUTE", "user_upload_requests_per_minute"),
    ("GATEWAY_RATE_LIMIT_USER_UPLOAD_BURST", "user_upload_burst"),
    ("GATEWAY_MAX_BODY_BYTES", "max_body_bytes"),
    ("GATEWAY_MAX_BODY_BYTES_UPLOAD", "max_body_bytes_upload"),
    ("GATEWAY_MAX_BODY_BYTES_BATCH", "max_body_bytes_batch"),
    ("GATEWAY_MAX_PATH_LENGTH", "max_path_length"),
)

# (环境变量, 配置字段)——布尔键
_BOOL_SCHEMA: tuple[tuple[str, str], ...] = (
    ("GATEWAY_HSTS_ENABLED", "hsts_enabled"),
    ("GATEWAY_DOCS_ENABLED", "docs_enabled"),
)


def _fail(env_name: str, raw: str, reason: str) -> NoReturn:
    """抛出指明键名与原始取值的 ConfigurationError."""
    raise ConfigurationError(
        message=f"Invalid gateway config: {env_name}={raw!r} ({reason})",
        context={"key": env_name, "value": raw},
    )


def _positive_int(env_name: str, raw: str) -> int:
    """解析正整数（两侧空白容忍，不接受小数）."""
    try:
        value = int(raw)
    except ValueError:
        _fail(env_name, raw, "must be a positive integer")
    if value <= 0:
        _fail(env_name, raw, "must be a positive integer")
    return value


def _boolean(env_name: str, raw: str) -> bool:
    """解析布尔（true/1/yes 与 false/0/no，大小写不敏感）."""
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    _fail(env_name, raw, "must be one of true/1/yes/false/0/no")


def _networks(env_name: str, raw: str, *, min_prefix_v4: int = 0, min_prefix_v6: int = 0) -> tuple[Network, ...]:
    """解析 CIDR 列表（逗号分隔、剥离首尾空白、空项忽略、严格模式；拒绝 IPv4 映射网段）."""
    networks: list[Network] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            network = ipaddress.ip_network(item)
        except ValueError:
            _fail(env_name, raw, f"invalid network {item!r}")
        min_prefix = min_prefix_v6 if network.version == 6 else min_prefix_v4
        if network.prefixlen < min_prefix:
            _fail(env_name, raw, f"prefix length of {item!r} must be >= {min_prefix}")
        if network.version == 6 and network.prefixlen >= 96 and network.network_address.ipv4_mapped is not None:
            _fail(env_name, raw, f"{item!r} is an IPv4-mapped network; write it as an IPv4 CIDR")
        networks.append(network)
    return tuple(networks)


@dataclass(frozen=True)
class GatewayConfig:
    """API 网关配置

    Attributes:
        ip_requests_per_minute: IP 层每分钟补充的令牌数
        ip_burst: IP 层桶容量
        auth_requests_per_minute: 认证端点层（登录、刷新，按客户端地址）每分钟补充的令牌数
        auth_burst: 认证端点层桶容量
        user_requests_per_minute: 用户层标准档（一般路由，按认证主体）每分钟补充的令牌数
        user_burst: 用户层标准档桶容量
        user_upload_requests_per_minute: 分片上传档每分钟补充的令牌数（匿名层与用户层同值）
        user_upload_burst: 分片上传档桶容量
        trusted_proxies: 可信代理网段（缺省只信回环；空元组表示不信任任何转发头）
        metrics_allowed_networks: 指标端点允许的来源网络
        max_body_bytes: 标准路由请求体上限（2 MiB）
        max_body_bytes_upload: 上传路由请求体上限（100 MiB + 1 MiB 多部分封装开销）
        max_body_bytes_batch: 批量上传请求体上限（512 MiB）
        max_path_length: 路径长度上限（按未解码的原始路径计）
        hsts_enabled: 是否下发 HSTS（TLS 在边缘终止，由部署方显式开启）
        docs_enabled: 文档端点开关（应用工厂与网关两层同时生效）
    """

    ip_requests_per_minute: int = 600
    ip_burst: int = 200
    auth_requests_per_minute: int = 20
    auth_burst: int = 10
    user_requests_per_minute: int = 300
    user_burst: int = 100
    user_upload_requests_per_minute: int = 1200
    user_upload_burst: int = 400
    trusted_proxies: tuple[Network, ...] = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1"))
    metrics_allowed_networks: tuple[Network, ...] = (
        ipaddress.ip_network("127.0.0.0/8"),
        ipaddress.ip_network("::1"),
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
    )
    max_body_bytes: int = 2 * 1024 * 1024
    max_body_bytes_upload: int = 100 * 1024 * 1024 + 1024 * 1024
    max_body_bytes_batch: int = 512 * 1024 * 1024
    max_path_length: int = 2048
    hsts_enabled: bool = False
    docs_enabled: bool = True

    @classmethod
    def from_env(cls) -> GatewayConfig:
        """从环境变量加载配置（未设置时取字段缺省值）

        Args:
            无（读取 _POSITIVE_INT_SCHEMA、_BOOL_SCHEMA 与两个 CIDR 键对应的环境变量）

        Returns:
            GatewayConfig 实例

        Raises:
            ConfigurationError: 取值无法解析或非法（消息指明键名）
        """
        values: dict[str, Any] = {}
        for env_name, field_name in _POSITIVE_INT_SCHEMA:
            raw = os.getenv(env_name)
            values[field_name] = _positive_int(env_name, raw) if raw is not None else getattr(cls, field_name)
        for env_name, field_name in _BOOL_SCHEMA:
            raw = os.getenv(env_name)
            values[field_name] = _boolean(env_name, raw) if raw is not None else getattr(cls, field_name)
        raw = os.getenv(_TRUSTED_PROXIES_ENV)
        if raw is not None:
            values["trusted_proxies"] = _networks(
                _TRUSTED_PROXIES_ENV,
                raw,
                min_prefix_v4=_MIN_TRUSTED_PREFIX_V4,
                min_prefix_v6=_MIN_TRUSTED_PREFIX_V6,
            )
        raw = os.getenv(_METRICS_NETWORKS_ENV)
        if raw is not None:
            values["metrics_allowed_networks"] = _networks(_METRICS_NETWORKS_ENV, raw)
        return cls(**values)
