"""BaseException 领域异常根类单元测试

验证异常初始化、序列化、cause 处理和默认值行为；另含 URL 敏感 query 参数脱敏的唯一事实源
（行首形态、凭据类参数名集合、不误伤非凭据参数、与 to_dict 的衔接）。
"""

from __future__ import annotations

from time import perf_counter

import pytest

from src.domain.exceptions.base_exceptions import (
    BaseException,
    is_sensitive_query_param_name,
    redact_url_sensitive_params,
)


class TestBaseExceptionInit:
    """BaseException 初始化测试"""

    def test_default_message(self) -> None:
        """默认消息应为类级别 message"""
        ex = BaseException()
        assert ex.message == "Unknown error"

    def test_custom_message(self) -> None:
        """自定义消息应覆盖默认值"""
        ex = BaseException(message="custom error")
        assert ex.message == "custom error"

    def test_default_code(self) -> None:
        """默认 code 应为 EXCEPTION_000"""
        ex = BaseException()
        assert ex.code == "EXCEPTION_000"

    def test_cause_stored(self) -> None:
        """cause 应被正确存储"""
        original = ValueError("original")
        ex = BaseException(message="wrapped", cause=original)
        assert ex.cause is original

    def test_context_default_empty_dict(self) -> None:
        """context 默认应为空字典"""
        ex = BaseException()
        assert ex.context == {}

    def test_context_custom(self) -> None:
        """自定义 context 应被正确存储"""
        ctx = {"field": "value", "count": 42}
        ex = BaseException(context=ctx)
        assert ex.context == ctx

    def test_inherits_from_python_exception(self) -> None:
        """应继承自 Python 内置 Exception"""
        assert issubclass(BaseException, Exception)

    def test_str_representation(self) -> None:
        """str() 应返回 message"""
        ex = BaseException(message="test message")
        assert str(ex) == "test message"


class TestBaseExceptionToDict:
    """BaseException.to_dict() 序列化测试"""

    def test_basic_dict(self) -> None:
        """无 cause 时应返回 code/message/context"""
        ex = BaseException(message="test", context={"k": "v"})
        d = ex.to_dict()
        assert d["code"] == "EXCEPTION_000"
        assert d["message"] == "test"
        assert d["context"] == {"k": "v"}
        assert "cause" not in d

    def test_cause_domain_exception(self) -> None:
        """cause 为领域异常时应递归序列化"""
        inner = BaseException(message="inner error", context={"layer": "repo"})
        outer = BaseException(message="outer error", cause=inner)
        d = outer.to_dict()

        assert isinstance(d["cause"], dict)
        assert d["cause"]["message"] == "inner error"
        assert d["cause"]["code"] == "EXCEPTION_000"
        assert d["cause"]["context"] == {"layer": "repo"}

    def test_cause_plain_exception(self) -> None:
        """cause 为普通异常时应序列化为 type/message 字典"""
        inner = ValueError("plain error")
        outer = BaseException(message="wrapped", cause=inner)
        d = outer.to_dict()

        assert isinstance(d["cause"], dict)
        assert d["cause"]["type"] == "ValueError"
        assert d["cause"]["message"] == "plain error"

    def test_cause_runtime_error(self) -> None:
        """cause 为 RuntimeError 时应正确序列化"""
        inner = RuntimeError("timeout")
        outer = BaseException(message="operation failed", cause=inner)
        d = outer.to_dict()

        assert d["cause"]["type"] == "RuntimeError"
        assert d["cause"]["message"] == "timeout"

    def test_nested_domain_exceptions(self) -> None:
        """嵌套领域异常应完整递归序列化"""
        inner = BaseException(message="db error", context={"table": "users"})
        middle = BaseException(message="service error", cause=inner)
        outer = BaseException(message="api error", cause=middle)
        d = outer.to_dict()

        assert d["cause"]["message"] == "service error"
        assert d["cause"]["cause"]["message"] == "db error"
        assert d["cause"]["cause"]["context"]["table"] == "users"


class TestBaseExceptionSubclass:
    """子类化 BaseException 的行为测试"""

    def test_subclass_default_message(self) -> None:
        """子类可以定义自己的默认 message"""

        class NotFoundError(BaseException):
            code = "ERR_404"
            message = "Resource not found"

        ex = NotFoundError()
        assert ex.message == "Resource not found"
        assert ex.code == "ERR_404"

    def test_subclass_override_message(self) -> None:
        """子类实例可以覆盖默认 message"""

        class AuthError(BaseException):
            code = "ERR_AUTH"
            message = "Authentication failed"

        ex = AuthError(message="Token expired")
        assert ex.message == "Token expired"
        assert ex.code == "ERR_AUTH"

    def test_subclass_to_dict_preserves_code(self) -> None:
        """子类 to_dict 应使用子类的 code"""

        class ValidationError(BaseException):
            code = "ERR_VALIDATION"
            message = "Validation failed"

        ex = ValidationError(context={"field": "email"})
        d = ex.to_dict()
        assert d["code"] == "ERR_VALIDATION"


_CREDENTIAL_PARAMS = (
    "api_key",
    "API-KEY",
    "apikey",
    "api.key",
    "api_secret",
    "private_key",
    "access_key",
    "secret_key",
    "signing_key",
    "client_key",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "auth_token",
    "session_token",
    "bearer_token",
    "api_token",
    "secret",
    "client_secret",
    "client-secret",
    "password",
    "passwd",
    "pwd",
    "sig",
    "signature",
    "jwt",
    "bearer",
    "authorization",
    "X-Amz-Signature",
    "x_amz_credential",
    "X-Amz-Security-Token",
    "aws_access_key_id",
    "aws-access-key",
)
_NON_CREDENTIAL_PARAMS = (
    "key",
    "tokenizer",
    "secretary",
    "passwords",
    "monkey",
    "keyboard",
    "tokens",
    "sig_type",
    "authorization_mode",
    "pwd_hint",
    "jwt_issuer",
    "X-Amz-Expires",
    "X-Amz-Algorithm",
    "X-Amz-Date",
    "X-Amz-SignedHeaders",
    "x-amz-date",
    "x-amz-signatures",
)


class TestSensitiveQueryParamRedaction:
    """URL 敏感 query 参数脱敏：行首形态、凭据类名称集合与不误伤面."""

    @pytest.mark.parametrize("name", _CREDENTIAL_PARAMS)
    def test_credential_param_is_redacted_at_line_start_and_after_delimiter(self, name: str) -> None:
        """凭据类参数：行首（查询串检视目标没有前导 ?）与分隔符之后都脱敏，值整段替换、参数名保留."""
        assert redact_url_sensitive_params(f"{name}=v-VALUE&q=x") == f"{name}=***REDACTED***&q=x"
        assert redact_url_sensitive_params(f"?a=1&{name}=v-VALUE&q=x") == f"?a=1&{name}=***REDACTED***&q=x"

    @pytest.mark.parametrize("name", _NON_CREDENTIAL_PARAMS)
    def test_non_credential_param_is_kept(self, name: str) -> None:
        """名称后必须紧跟等号且属于凭据类：非凭据参数原样保留（防过度脱敏抹掉排障信息）."""
        assert redact_url_sensitive_params(f"{name}=v-VALUE&q=x") == f"{name}=v-VALUE&q=x"
        assert redact_url_sensitive_params(f"?a=1&{name}=v-VALUE&q=x") == f"?a=1&{name}=v-VALUE&q=x"

    @pytest.mark.parametrize("name", _CREDENTIAL_PARAMS)
    def test_name_predicate_is_the_single_source_of_truth(self, name: str) -> None:
        """名称谓词与脱敏正则同源：凭据类名称全部识别."""
        assert is_sensitive_query_param_name(name) is True

    @pytest.mark.parametrize("name", _NON_CREDENTIAL_PARAMS)
    def test_name_predicate_rejects_non_credential_names(self, name: str) -> None:
        """名称谓词对非凭据名称返回 False，大小写不敏感."""
        assert is_sensitive_query_param_name(name) is False
        assert is_sensitive_query_param_name(name.upper()) is False

    def test_url_form_is_unchanged_except_redaction(self) -> None:
        """http 形态的输入（to_dict 的 context.url）只多脱敏：非敏感参数与路径原样保留."""
        url = "https://host.example/bucket/object?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=c-1&X-Amz-Expires=3600"
        assert redact_url_sensitive_params(url) == (
            "https://host.example/bucket/object?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=***REDACTED***&X-Amz-Expires=3600"
        )

    def test_to_dict_redacts_credential_params_in_context_urls(self) -> None:
        """to_dict 对 context 里的预签名地址脱敏凭据参数，保留算法与有效期."""

        class ProbeError(BaseException):
            code = "ERR_PROBE"
            message = "probe"

        serialized = str(ProbeError(context={"url": "https://h/p?X-Amz-Signature=s-1&X-Amz-Date=d-1"}).to_dict())
        assert "s-1" not in serialized
        assert "***REDACTED***" in serialized
        assert "X-Amz-Date=d-1" in serialized

    def test_redaction_stays_linear_on_delimiter_flood(self) -> None:
        """分隔符洪泛（每个位置都要试一遍名称备选项）保持线性：16 KiB 最小耗时 < 50 ms."""
        target = "&api_key" * (16384 // 8)
        best = float("inf")
        for _ in range(15):
            started = perf_counter()
            redact_url_sensitive_params(target)
            best = min(best, perf_counter() - started)
        assert best < 0.05, f"16 KiB 最小耗时 {best:.4f}s"
