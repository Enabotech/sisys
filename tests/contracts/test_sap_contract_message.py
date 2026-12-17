"""AC-5 SAP 消息契约与协议版本兼容（Story 7-6 — W-10）。

16 字段存在性与类型、10 核心字段 vs 6 无默认必填、枚举复用、默认值、遗留 15 字段报文归一 ``"1.0"``、
463 拒绝面、兼容窗口数学不变量、wire 往返。未建符号（``SAPProtocolVersionError`` / ``check_protocol_version`` /
``validate_supported_versions`` / ``SAP_PROTOCOL_VERSION``）经 ``importlib`` 延迟加载。

Author: SISYS Team
"""

from __future__ import annotations

import importlib
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError as PydanticValidationError

pytestmark = pytest.mark.xdist_group("api-contract-sap")

_CORE_TEN_FIELDS: tuple[str, ...] = (
    "message_id",
    "conversation_id",
    "sender_id",
    "receiver_id",
    "message_type",
    "priority",
    "content",
    "correlation_id",
    "isolation_level",
    "blackboard_visible",
)
_REQUIRED_WITHOUT_DEFAULT: tuple[str, ...] = (
    "message_id",
    "conversation_id",
    "sender_id",
    "receiver_id",
    "message_type",
    "content",
)
_REJECTED_VERSIONS: tuple[str, ...] = ("2.0", "0.9", "01.0", "1", "v1.0", "1.0.0", "")


def _sap_types() -> Any:
    """延迟加载 ``src.interfaces.sap.types``。"""
    return importlib.import_module("src.interfaces.sap.types")


def _sap_bus() -> Any:
    """加载 ``src.interfaces.sap.bus``。"""
    return importlib.import_module("src.interfaces.sap.bus")


def _sap_exception(name: str) -> Any:
    """延迟加载领域 SAP 异常类。"""
    return getattr(importlib.import_module("src.domain.exceptions"), name)


def _make_message(**overrides: Any) -> Any:
    """构造满载 16 字段报文。"""
    from src.interfaces.sap.message import SAPMessage

    payload: dict[str, Any] = {
        "message_id": uuid.uuid4(),
        "conversation_id": uuid.uuid4(),
        "sender_id": "agent-ceo",
        "receiver_id": "broadcast",
        "message_type": "broadcast",
        "priority": "urgent",
        "content": "契约探针",
        "correlation_id": uuid.uuid4(),
        "isolation_level": "L2",
        "blackboard_visible": True,
        "timestamp": datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC),
        "subject": "契约",
        "context": {"tags": ["a", "b"]},
        "requires_response": True,
        "timeout_seconds": 30,
    }
    payload.update(overrides)
    return SAPMessage.model_validate(payload)


class TestProtocolVersion:
    """W-10：16 字段、默认 ``"1.0"``、遗留兼容、463 拒绝面、兼容窗口守卫、wire 往返。"""

    def test_message_has_sixteen_fields_with_protocol_version(self) -> None:
        """16 字段存在性与类型；``protocol_version: str`` 默认 ``"1.0"``。"""
        from src.interfaces.sap.message import SAPMessage

        fields = SAPMessage.model_fields
        assert len(fields) == 16, sorted(fields)
        assert "protocol_version" in fields
        message = _make_message()
        assert getattr(message, "protocol_version") == "1.0"
        assert isinstance(getattr(message, "protocol_version"), str)

    def test_core_ten_and_required_six(self) -> None:
        """10 个 epics 核心字段与 6 个 Pydantic 无默认必填字段精确区分；枚举复用领域定义。"""
        from src.domain.events.enums import IsolationLevel
        from src.interfaces.sap.message import SAPMessage
        from src.interfaces.sap.types import MessagePriority, MessageType

        fields = SAPMessage.model_fields
        for name in _CORE_TEN_FIELDS:
            assert name in fields, name
        required = {name for name, field in fields.items() if field.is_required()}
        assert required == set(_REQUIRED_WITHOUT_DEFAULT), required
        assert len(MessageType) == 5 and len(MessagePriority) == 4
        assert fields["isolation_level"].annotation is IsolationLevel

    def test_defaults(self) -> None:
        """默认值：priority NORMAL / isolation L4_HARD / blackboard_visible False / timeout 300 / protocol_version 1.0。"""
        from src.interfaces.sap.message import SAPMessage

        message = SAPMessage(
            message_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            sender_id="a",
            receiver_id="b",
            message_type="request",
            content="x",
        )
        assert message.priority.value == "normal"
        assert message.isolation_level.value == "L4"
        assert message.blackboard_visible is False
        assert message.timeout_seconds == 300
        assert getattr(message, "protocol_version") == "1.0"

    def test_constants_and_window_guard(self) -> None:
        """单一真源常量与 ``validate_supported_versions`` 数学不变量正负样本。"""
        types = _sap_types()
        assert types.SAP_PROTOCOL_VERSION == "1.0"
        assert types.SAP_SUPPORTED_PROTOCOL_VERSIONS == ("1.0",)
        validate = types.validate_supported_versions
        validate("1.0", ("1.0",))
        validate("1.1", ("1.0", "1.1"))
        validation_error = _sap_exception("ValidationError")
        for current, supported in (
            ("1.0", ()),
            ("1.0", ("1.0", "1.1", "1.2")),
            ("1.2", ("1.0", "1.2")),
            ("1.0", ("1.1", "1.0")),
            ("2.1", ("1.0", "2.1")),
            ("01.0", ("01.0",)),
            ("1.1", ("1.0", "1.0")),
        ):
            with pytest.raises(validation_error):
                validate(current, supported)

    def test_check_protocol_version_accepts_and_normalizes(self) -> None:
        """合法 ``"1.0"`` 归一返回；7 类非法/不支持串抛 463 且 ``context.supported`` 为 list。"""
        types = _sap_types()
        error_cls = _sap_exception("SAPProtocolVersionError")
        assert types.check_protocol_version("1.0") == "1.0"
        for bad in _REJECTED_VERSIONS:
            with pytest.raises(error_cls) as exc_info:
                types.check_protocol_version(bad)
            error = exc_info.value
            assert error.code == "EXCEPTION_463"
            assert error.context["supported"] == ["1.0"]
            assert isinstance(error.context["supported"], list)
            assert error.context["protocol_version"] == bad
            assert error.context["protocol_version"] == bad[:64]

    def test_context_truncates_overlong_version(self) -> None:
        """超长原始值经 ``repr()`` 截断至 64 字符。"""
        error_cls = _sap_exception("SAPProtocolVersionError")
        error = error_cls(protocol_version="x" * 500, supported=("1.0",))
        assert len(error.context["protocol_version"]) <= 64

    def test_deserialize_legacy_fifteen_field_payload(self) -> None:
        """删去 ``protocol_version`` 键的 wire 报文 → 模块级 ``deserialize`` 成功且归一 ``"1.0"``。"""
        bus = _sap_bus()
        message = _make_message()
        payload = message.model_dump_json()
        import json

        legacy = json.loads(payload)
        legacy.pop("protocol_version")
        restored = bus.deserialize(json.dumps(legacy))
        assert restored.protocol_version == "1.0"
        assert len(legacy) == 15

    def test_deserialize_rejects_unsupported_version(self) -> None:
        """不支持版本抛 ``SAPProtocolVersionError``（463）；非字符串形态抛 ``pydantic.ValidationError``。"""
        bus = _sap_bus()
        error_cls = _sap_exception("SAPProtocolVersionError")
        message = _make_message()
        import json

        for bad in _REJECTED_VERSIONS:
            payload = json.loads(message.model_dump_json())
            payload["protocol_version"] = bad
            with pytest.raises(error_cls):
                bus.deserialize(json.dumps(payload))
        for non_str in (None, 1.0, [1], {"v": 1}):
            payload = json.loads(message.model_dump_json())
            payload["protocol_version"] = non_str
            with pytest.raises(PydanticValidationError):
                bus.deserialize(json.dumps(payload))

    def test_unknown_keys_are_ignored(self) -> None:
        """未知键按 ``extra='ignore'`` 宽容忽略（容忍读者，前向兼容）。"""
        bus = _sap_bus()
        message = _make_message()
        import json

        payload = json.loads(message.model_dump_json())
        payload["x_future_field"] = {"k": 1}
        restored = bus.deserialize(json.dumps(payload))
        assert restored == message
        assert not hasattr(restored, "x_future_field")

    def test_wire_roundtrip_sixteen_fields(self) -> None:
        """``deserialize(serialize(msg)) == msg`` 且 ``serialize()`` 输出 16 字段 JSON。"""
        bus = _sap_bus()
        message = _make_message(protocol_version="1.0")
        payload = bus.serialize(message)
        import json

        assert len(json.loads(payload)) == 16
        assert bus.deserialize(payload) == message

    def test_exception_contract_registration(self) -> None:
        """463 四项强制清单：定义点 / 子域映射 / 包导出 / HTTP 400 映射。"""
        from fastapi import status

        import src.domain.exceptions as exceptions_pkg
        from src.domain.exceptions import _code_ranges
        from src.interfaces.api.exception_handlers import EXCEPTION_HTTP_MAP, _get_http_status

        error_cls = _sap_exception("SAPProtocolVersionError")
        assert "SAPProtocolVersionError" in exceptions_pkg.__all__
        assert _code_ranges._CLASS_TO_SUBDOMAIN["SAPProtocolVersionError"] == "sap"
        assert _code_ranges.CODE_RANGES["sap"] == (460, 469)
        assert EXCEPTION_HTTP_MAP[error_cls] == status.HTTP_400_BAD_REQUEST
        assert _get_http_status(error_cls("2.0", ("1.0",))) == status.HTTP_400_BAD_REQUEST
        assert error_cls.__mro__[1].__name__ == "BusinessException"
        error = error_cls("2.0", ("1.0",), context_extra={"peer": "x"})
        assert error.to_dict()["code"] == "EXCEPTION_463"
        assert error.to_dict()["context"]["peer"] == "x"
