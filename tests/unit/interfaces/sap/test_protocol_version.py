"""SAP 协议版本与兼容窗口单元测试（Story 7-6 — AC-5 `protocol_version` 第 16 字段）

覆盖：
- 单一真源常量 ``SAP_PROTOCOL_VERSION`` / ``SAP_SUPPORTED_PROTOCOL_VERSIONS``
- ``validate_supported_versions`` 兼容窗口数学不变量（1..2 项、严格升序、同主版本、小版本连续、current 为末项）
- ``check_protocol_version`` 归一返回与 463 拒绝面（``context.supported`` 为 list）
- 模块级 ``bus.deserialize`` 集成：16 字段往返、遗留 15 字段报文归一 ``"1.0"``、不支持版本 463、
  非字符串形态 ``pydantic.ValidationError``、未知键宽容忽略

Run with:
    poetry run pytest tests/unit/interfaces/sap/test_protocol_version.py -v
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError as PydanticValidationError

from src.domain.exceptions import SAPProtocolVersionError, ValidationError
from src.interfaces.sap.bus import deserialize, serialize
from src.interfaces.sap.message import SAPMessage
from src.interfaces.sap.types import (
    SAP_PROTOCOL_VERSION,
    SAP_SUPPORTED_PROTOCOL_VERSIONS,
    check_protocol_version,
    validate_supported_versions,
)

_REJECTED_VERSIONS: tuple[str, ...] = ("2.0", "0.9", "01.0", "1", "v1.0", "1.0.0", "")


def _make_message(**overrides: Any) -> SAPMessage:
    """构造满载 16 字段报文。"""
    payload: dict[str, Any] = {
        "message_id": uuid.uuid4(),
        "conversation_id": uuid.uuid4(),
        "sender_id": "agent-ceo",
        "receiver_id": "broadcast",
        "message_type": "broadcast",
        "priority": "urgent",
        "content": "协议版本探针",
        "correlation_id": uuid.uuid4(),
        "isolation_level": "L2",
        "blackboard_visible": True,
        "timestamp": datetime(2026, 12, 18, 9, 0, 0, tzinfo=UTC),
        "subject": "契约",
        "context": {"tags": ["a", "b"]},
        "requires_response": True,
        "timeout_seconds": 30,
    }
    payload.update(overrides)
    return SAPMessage.model_validate(payload)


class TestConstants:
    """单一真源常量。"""

    def test_constants_exist_and_default_window_is_1_0(self) -> None:
        """``SAP_PROTOCOL_VERSION == "1.0"``、``SAP_SUPPORTED_PROTOCOL_VERSIONS == ("1.0",)``。"""
        assert SAP_PROTOCOL_VERSION == "1.0"
        assert SAP_SUPPORTED_PROTOCOL_VERSIONS == ("1.0",)

    def test_window_constant_satisfies_its_own_invariant(self) -> None:
        """缺省窗口自身满足不变量（常量被改坏即红）。"""
        validate_supported_versions(SAP_PROTOCOL_VERSION, SAP_SUPPORTED_PROTOCOL_VERSIONS)


class TestValidateSupportedVersions:
    """兼容窗口数学不变量：1..2 项、严格升序去重、同主版本、小版本连续、current 为末项。"""

    @pytest.mark.parametrize(("current", "supported"), [("1.0", ("1.0",)), ("1.1", ("1.0", "1.1")), ("3.7", ("3.7",))])
    def test_accepts_valid_windows(self, current: str, supported: tuple[str, ...]) -> None:
        """合法窗口：长度 1 或 2、升序连续、同主版本、current 为末项。"""
        validate_supported_versions(current, supported)

    @pytest.mark.parametrize(
        ("current", "supported", "reason"),
        [
            ("1.0", (), "length"),
            ("1.0", ("1.0", "1.1", "1.2"), "length"),
            ("1.2", ("1.0", "1.2"), "consecutive-minor"),
            ("1.1", ("1.1", "1.0"), "ascending"),
            ("2.1", ("1.0", "2.1"), "same-major"),
            ("01.0", ("01.0",), "malformed"),
            ("1.0", ("1.1",), "current-last"),
            ("1.1", ("1.0", "1.0"), "ascending"),
        ],
        ids=["length-0", "length-3", "skipped-minor", "descending", "cross-major", "leading-zero", "not-last", "duplicated"],
    )
    def test_rejects_invalid_windows(self, current: str, supported: tuple[str, ...], reason: str) -> None:
        """非法窗口 → 领域 ``ValidationError``（EXCEPTION_201），``context.reason`` 指明违反的不变量."""
        with pytest.raises(ValidationError) as exc_info:
            validate_supported_versions(current, supported)
        assert exc_info.value.code == "EXCEPTION_201", reason
        assert exc_info.value.context.get("reason") == reason


class TestCheckProtocolVersion:
    """``check_protocol_version``：合法归一返回；非法/不支持抛 463 且 ``context.supported`` 为 list。"""

    def test_supported_version_is_returned(self) -> None:
        """合法 ``"1.0"`` 原样归一返回。"""
        assert check_protocol_version("1.0") == "1.0"

    @pytest.mark.parametrize(
        "bad",
        _REJECTED_VERSIONS,
        ids=["future-major", "older-minor", "leading-zero", "no-minor", "prefix", "three-part", "empty"],
    )
    def test_unsupported_or_malformed_versions_raise_463(self, bad: str) -> None:
        """7 类非法/不支持串 → ``EXCEPTION_463``，``context`` 含原始值与 ``list`` 形态的 ``supported``."""
        with pytest.raises(SAPProtocolVersionError) as exc_info:
            check_protocol_version(bad)
        error = exc_info.value
        assert error.code == "EXCEPTION_463"
        assert error.context["protocol_version"] == bad
        assert error.context["supported"] == ["1.0"]
        assert isinstance(error.context["supported"], list)

    def test_window_invariant_is_enforced_at_runtime(self) -> None:
        """首行强制窗口不变量：传入跨主版本窗口 → ``ValidationError`` 而非 463."""
        with pytest.raises(ValidationError):
            check_protocol_version("1.0", ("1.0", "2.1"))


class TestDeserializeIntegration:
    """模块级 ``bus.deserialize``：模型校验后调用版本校验。"""

    def test_sixteen_field_roundtrip(self) -> None:
        """``deserialize(serialize(msg)) == msg`` 且 wire 报文恰 16 键."""
        message = _make_message()
        payload = serialize(message)
        assert len(json.loads(payload)) == 16
        assert deserialize(payload) == message

    def test_legacy_fifteen_field_payload_normalizes_to_1_0(self) -> None:
        """删去 ``protocol_version`` 的遗留 15 字段报文 → 反序列化成功且归一 ``"1.0"``."""
        legacy = json.loads(serialize(_make_message()))
        legacy.pop("protocol_version")
        assert len(legacy) == 15
        assert deserialize(json.dumps(legacy)).protocol_version == "1.0"

    @pytest.mark.parametrize("bad", _REJECTED_VERSIONS)
    def test_unsupported_version_raises_463(self, bad: str) -> None:
        """不支持版本的 wire 报文 → ``SAPProtocolVersionError``（463）."""
        payload = json.loads(serialize(_make_message()))
        payload["protocol_version"] = bad
        with pytest.raises(SAPProtocolVersionError):
            deserialize(json.dumps(payload))

    @pytest.mark.parametrize("non_str", [None, 1.0, [1], {"v": 1}], ids=["null", "float", "list", "dict"])
    def test_non_string_version_raises_pydantic_validation_error(self, non_str: Any) -> None:
        """非字符串形态由 Pydantic Schema 层拒绝（不进入 463 分支）."""
        payload = json.loads(serialize(_make_message()))
        payload["protocol_version"] = non_str
        with pytest.raises(PydanticValidationError):
            deserialize(json.dumps(payload))

    def test_unknown_keys_are_ignored(self) -> None:
        """未知键 ``extra='ignore'`` 宽容忽略（前向兼容）."""
        message = _make_message()
        payload = json.loads(serialize(message))
        payload["x_future_field"] = {"k": 1}
        restored = deserialize(json.dumps(payload))
        assert restored == message
        assert not hasattr(restored, "x_future_field")
