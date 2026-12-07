"""Story 7-3 — 网关异常族单元测试（gateway 子域 500–505）。

覆盖：六类的 code / 父类 / 默认消息 / 自定义消息 / context 键 / to_dict() 结构；包级导出；
父类 GatewayError 的兜底映射（400）；具体五类的 context 契约（AC-4、AC-5 的 context 键为
中间件换算 ``X-RateLimit-Reset`` 与阶段日志的唯一来源）。网关异常不携带令牌、凭证或完整请求头。
"""

from __future__ import annotations

import pytest

import src.domain.exceptions as package
from src.domain.exceptions import (
    BusinessException,
    DomainError,
    GatewayError,
    GatewayInjectionDetectedError,
    GatewayLengthRequiredError,
    GatewayMalformedRequestError,
    GatewayPayloadTooLargeError,
    GatewayRateLimitedError,
    gateway_exceptions,
)

_CLASSES: dict[str, type[DomainError]] = {
    "GatewayError": GatewayError,
    "GatewayRateLimitedError": GatewayRateLimitedError,
    "GatewayMalformedRequestError": GatewayMalformedRequestError,
    "GatewayInjectionDetectedError": GatewayInjectionDetectedError,
    "GatewayPayloadTooLargeError": GatewayPayloadTooLargeError,
    "GatewayLengthRequiredError": GatewayLengthRequiredError,
}


class TestGatewayExceptionFamily:
    """六类的编码、继承与默认消息."""

    @pytest.mark.parametrize(
        "name,code,message",
        [
            ("GatewayError", "EXCEPTION_500", "Request rejected by gateway"),
            ("GatewayRateLimitedError", "EXCEPTION_501", "Too many requests"),
            ("GatewayMalformedRequestError", "EXCEPTION_502", "Malformed request"),
            ("GatewayInjectionDetectedError", "EXCEPTION_503", "Request blocked by security policy"),
            ("GatewayPayloadTooLargeError", "EXCEPTION_504", "Request body too large"),
            ("GatewayLengthRequiredError", "EXCEPTION_505", "Length required"),
        ],
    )
    def test_code_and_default_message(self, name: str, code: str, message: str) -> None:
        """每类的 code 唯一且默认消息面向调用方."""
        cls = _CLASSES[name]
        assert cls.code == code
        assert cls.message == message

    def test_inheritance_chain(self) -> None:
        """GatewayError 继承 BusinessException（网关拒绝是调用方的请求不被接受，不是基础设施故障）；
        其余五类继承 GatewayError."""
        assert issubclass(GatewayError, BusinessException)
        for name, cls in _CLASSES.items():
            if name != "GatewayError":
                assert issubclass(cls, GatewayError), name

    def test_rate_limited_context_contract(self) -> None:
        """GatewayRateLimitedError 的 context 含 tier / limit / retry_after / reset_at 四键."""
        exc = GatewayRateLimitedError(tier="user", limit=5, retry_after=60, reset_at="2026-12-05T00:01:00+00:00")
        assert exc.context == {"tier": "user", "limit": 5, "retry_after": 60, "reset_at": "2026-12-05T00:01:00+00:00"}

    @pytest.mark.parametrize("stage", ["path_validation", "request_size"])
    def test_malformed_request_context_stage(self, stage: str) -> None:
        """GatewayMalformedRequestError 的 context 只含 stage（路径校验 / 请求体量两阶段）."""
        assert GatewayMalformedRequestError(stage=stage).context == {"stage": stage}

    def test_injection_detected_context_stage(self) -> None:
        """GatewayInjectionDetectedError 的 context 只含 stage=injection_detection（命中规则与证据不进 context）."""
        assert GatewayInjectionDetectedError().context == {"stage": "injection_detection"}

    def test_injection_detected_rule_and_evidence_only_on_attributes(self) -> None:
        """rule 与 evidence 作为属性保留、缺省为空串，且不进 context 与 to_dict()（响应体不外泄）."""
        error = GatewayInjectionDetectedError(rule="sql/time_based", evidence="1' AND SLEEP(5)")
        assert error.rule == "sql/time_based"
        assert error.evidence == "1' AND SLEEP(5)"
        assert dict(error.context) == {"stage": "injection_detection"}
        assert set(error.to_dict()) == {"code", "message", "context"}
        assert "SLEEP" not in repr(error.to_dict())
        assert GatewayInjectionDetectedError().rule == ""
        assert GatewayInjectionDetectedError().evidence == ""

    def test_payload_too_large_context(self) -> None:
        """GatewayPayloadTooLargeError 的 context 含 stage=body_size_limit 与 limit."""
        assert GatewayPayloadTooLargeError(limit=2097152).context == {"stage": "body_size_limit", "limit": 2097152}

    def test_length_required_context(self) -> None:
        """GatewayLengthRequiredError 的 context 含 stage=body_size_limit 与 limit."""
        assert GatewayLengthRequiredError(limit=2097152).context == {"stage": "body_size_limit", "limit": 2097152}

    def test_custom_message_overrides_default(self) -> None:
        """自定义消息覆写默认消息；context 键不受影响."""
        exc = GatewayRateLimitedError(tier="ip", limit=200, retry_after=1, reset_at="r", message="slow down")
        assert exc.message == "slow down"
        assert str(exc) == "slow down"
        assert exc.context["tier"] == "ip"

    def test_to_dict_structure(self) -> None:
        """to_dict() 恒含 code / message / context 三键，context 经脱敏后原样输出."""
        exc = GatewayRateLimitedError(tier="auth", limit=10, retry_after=3, reset_at="2026-12-05T00:00:03Z")
        assert exc.to_dict() == {
            "code": "EXCEPTION_501",
            "message": "Too many requests",
            "context": {"tier": "auth", "limit": 10, "retry_after": 3, "reset_at": "2026-12-05T00:00:03Z"},
        }

    def test_to_dict_with_cause(self) -> None:
        """带 cause 的 to_dict() 输出 cause 链（嵌套领域异常为同形对象）."""
        cause = BusinessException(message="inner")
        exc = GatewayMalformedRequestError(stage="path_validation", cause=cause)
        assert exc.to_dict()["cause"] == cause.to_dict()

    def test_no_sensitive_payload_in_context(self) -> None:
        """网关异常的 context 不含令牌、凭证或请求头——context 键固定为契约取值."""
        for exc in (
            GatewayRateLimitedError(tier="ip", limit=1, retry_after=1, reset_at="r"),
            GatewayMalformedRequestError(stage="request_size"),
            GatewayInjectionDetectedError(),
            GatewayPayloadTooLargeError(limit=1),
            GatewayLengthRequiredError(limit=1),
        ):
            for key in exc.context:
                assert key in {"tier", "limit", "retry_after", "reset_at", "stage"}, key

    def test_module_all_exports_six_classes(self) -> None:
        """模块 ``__all__`` 恰为六类."""
        assert set(gateway_exceptions.__all__) == set(_CLASSES)

    def test_package_exports_gateway_exceptions(self) -> None:
        """包级 ``src.domain.exceptions`` 导出六类（编码唯一性与子域范围校验以 ``__all__`` 为发现面）."""
        for name in _CLASSES:
            assert name in package.__all__, name
            assert getattr(package, name) is _CLASSES[name]
