"""接口层 SAP 消息类型枚举与协议版本兼容窗口（Story 5-3 — FR-IF-03 SAP 消息契约定义；Story 7-6 — AC-5）

SAP（Structured Agent Protocol）消息类型与优先级枚举——Agent 间结构化通信
协议的基础类型定义。属接口层横向协议（非领域事件——职责矩阵 interface-design
§2.2），5.11 实现 bus/传输/黑板交互时消费本契约。

协议版本（Story 7-6）：``SAP_PROTOCOL_VERSION`` 为 ``SAPMessage.protocol_version`` 默认值的单一真源；
``SAP_SUPPORTED_PROTOCOL_VERSIONS`` 为兼容窗口（1..2 项、严格升序去重、同主版本、小版本连续、当前版本为末项），
``validate_supported_versions`` 在运行期强制该数学不变量，``check_protocol_version`` 对对端版本做格式与窗口校验
（不支持抛 ``SAPProtocolVersionError``，EXCEPTION_463）。本模块纯标准库 + 领域异常。

设计源：interface-design.md §7.4 L1302-1335 + sisys-core-domain-design.md
§17.3.7 L1558-1585（两份一致）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import Enum

from src.domain.exceptions import SAPProtocolVersionError, ValidationError

#: 当前协议版本（``major.minor``，禁前导零）——``SAPMessage.protocol_version`` 默认值的单一真源
SAP_PROTOCOL_VERSION = "1.0"
#: 兼容窗口：本端仍能解析的协议版本（严格升序、同主版本、小版本连续、当前版本为末项）
SAP_SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("1.0",)

_PROTOCOL_VERSION_PATTERN = re.compile(r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$")
_MAX_WINDOW_SIZE = 2


def _parse_version(version: str) -> tuple[int, int]:
    """把 ``major.minor`` 解析为整数对；格式非法抛领域 ``ValidationError``（EXCEPTION_201）."""
    if not isinstance(version, str) or _PROTOCOL_VERSION_PATTERN.fullmatch(version) is None:
        raise ValidationError(
            message="协议版本格式非法（须为 major.minor 且禁前导零）",
            context={"reason": "malformed", "version": repr(version)[:64]},
        )
    major, minor = version.split(".")
    return int(major), int(minor)


def validate_supported_versions(current: str, supported: Sequence[str]) -> None:
    """校验兼容窗口的数学不变量（任一不满足即抛领域 ``ValidationError``）.

    不变量：窗口 1..2 项；每项格式合法；严格升序（隐含去重）；同一主版本；小版本连续（不跳版本）；
    ``current`` 恰为窗口末项（最高版本）。

    Args:
        current: 本端当前协议版本
        supported: 兼容窗口（升序序列）

    Raises:
        ValidationError: ``context.reason`` 指明违反的不变量（length / malformed / ascending /
            same-major / consecutive-minor / current-last）
    """
    if not 1 <= len(supported) <= _MAX_WINDOW_SIZE:
        raise ValidationError(
            message="兼容窗口须为 1..2 项",
            context={"reason": "length", "current": current, "supported": list(supported)},
        )
    parsed = [_parse_version(version) for version in supported]
    if any(later <= earlier for earlier, later in zip(parsed, parsed[1:])):
        raise ValidationError(
            message="兼容窗口须严格升序且不重复",
            context={"reason": "ascending", "supported": list(supported)},
        )
    if len({major for major, _ in parsed}) != 1:
        raise ValidationError(
            message="兼容窗口须同一主版本",
            context={"reason": "same-major", "supported": list(supported)},
        )
    if any(next_minor != minor + 1 for (_, minor), (_, next_minor) in zip(parsed, parsed[1:])):
        raise ValidationError(
            message="兼容窗口小版本须连续",
            context={"reason": "consecutive-minor", "supported": list(supported)},
        )
    if supported[-1] != current:
        raise ValidationError(
            message="当前协议版本须为兼容窗口末项",
            context={"reason": "current-last", "current": current, "supported": list(supported)},
        )


def check_protocol_version(version: str, supported: Sequence[str] = SAP_SUPPORTED_PROTOCOL_VERSIONS) -> str:
    """校验对端声明的协议版本：格式合法且在兼容窗口内 → 原样归一返回；否则抛 463.

    首行强制兼容窗口不变量（窗口配置被改坏即刻暴露，而非静默放行）。

    Args:
        version: 对端声明的协议版本（wire 报文原值）
        supported: 兼容窗口（缺省取单一真源常量）

    Returns:
        归一后的协议版本字符串

    Raises:
        SAPProtocolVersionError: EXCEPTION_463——格式非法或不在兼容窗口内
    """
    validate_supported_versions(SAP_PROTOCOL_VERSION, supported)
    if _PROTOCOL_VERSION_PATTERN.fullmatch(version) is not None and version in supported:
        return version
    raise SAPProtocolVersionError(protocol_version=version, supported=supported)


class MessageType(str, Enum):
    """SAP 消息类型（五值）

    语义：
    - request: 请求（期待接收方响应）
    - response: 响应（对 request 的回复——correlation_id 关联原请求）
    - notification: 通知（单播告知，不期待响应）
    - broadcast: 广播（receiver_id 约定值 "broadcast"）
    - debate: 辩论（多 Agent 对抗性论证消息）
    """

    REQUEST = "request"
    RESPONSE = "response"
    NOTIFICATION = "notification"
    BROADCAST = "broadcast"
    DEBATE = "debate"


class MessagePriority(str, Enum):
    """SAP 消息优先级（四值）

    语义：low（低）/ normal（普通——默认）/ high（高）/ urgent（紧急）。
    """

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


__all__ = [
    "MessagePriority",
    "MessageType",
    "SAP_PROTOCOL_VERSION",
    "SAP_SUPPORTED_PROTOCOL_VERSIONS",
    "check_protocol_version",
    "validate_supported_versions",
]
