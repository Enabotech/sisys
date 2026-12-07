"""领域层网关请求值对象模块

封装接口层适配器从一次入口请求提炼出的、网关准入判定所需的全部输入。
仅使用标准库；构造期只校验客户端地址，其余字段的原样保留是刻意的——
方法名与路径的合法性由路由表缺省规则与网关服务判定，不让外部输入触发值对象异常。
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from src.domain.exceptions import EntityValidationError


def normalize_client_address(client_ip: str) -> str:
    """把客户端地址归一为规范形态：IPv4 映射地址（::ffff:a.b.c.d）归一为 IPv4，其余取规范字符串.

    可信代理判定与指标端点限源都按这个地址进行——信任与限源基于地址本身，不做前缀聚合。

    Args:
        client_ip: 客户端地址字符串

    Returns:
        规范地址字符串

    Raises:
        EntityValidationError: 地址无法解析为 IP 地址（`__cause__` 保留标准库解析器的 `ValueError`）
    """
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError as error:
        # 标准库解析器的 ValueError 不逃逸出领域层——失败信号走领域异常体系
        raise EntityValidationError(
            message=f"Invalid client_ip: {client_ip!r}",
            context={"entity": "GatewayRequest", "field": "client_ip"},
        ) from error
    mapped = address.ipv4_mapped if address.version == 6 else None
    return str(mapped if mapped is not None else address)


def normalize_client_ip(client_ip: str) -> str:
    """把客户端地址归一为限流键形态：在规范地址之上把 IPv6 折叠为 /64 网络地址.

    只在拼限流键时调用——可信代理判定、指标端点限源与拒绝日志都用未折叠的地址。

    Args:
        client_ip: 经可信代理解析后的客户端地址（规范 IP 或 0.0.0.0）

    Returns:
        限流键形态的地址字符串

    Raises:
        EntityValidationError: 地址无法解析为 IP 地址（`__cause__` 保留标准库解析器的 `ValueError`）
    """
    address = ipaddress.ip_address(normalize_client_address(client_ip))
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False).network_address)
    return str(address)


@dataclass(frozen=True)
class GatewayRequest:
    """网关准入判定的输入（不可变值对象）

    Attributes:
        method: HTTP 方法（原样，不做大小写归一）
        raw_path: 未解码的原始路径（不含查询串）——路径长度上限以它计
        path: 已解码的路径（不含查询串）——路由策略的唯一匹配输入
        client_ip: 客户端地址（经可信代理解析后的规范 IP——IPv4 映射地址已归一为 IPv4，IPv6 未折叠 /64）
        content_length: 声明的请求体长度（字节）；无法解析或带 Transfer-Encoding 时为 None
        chunked: 请求带 Transfer-Encoding 头，或声明长度存在但无法解析为非负整数
        token: Bearer 令牌（未提供时为 None）
        inspection_targets: 注入检测目标（由接口层适配器构造并受体量上限约束）
    """

    method: str
    raw_path: str
    path: str
    client_ip: str
    content_length: int | None = None
    chunked: bool = False
    token: str | None = None
    inspection_targets: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """校验客户端地址为合法 IP 地址，违例抛 EntityValidationError.

        只校验、丢弃归一结果——字段原样保留传入的取值；映射归一在可信代理解析处完成，
        /64 折叠在拼限流键时完成。
        """
        normalize_client_address(self.client_ip)
