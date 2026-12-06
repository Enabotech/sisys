"""AuthConfig 配置模型单元测试

验证 JWT 认证配置的初始化、环境变量加载和完整性校验。
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from src.domain.exceptions import ConfigurationError
from src.infrastructure.config.auth import AuthConfig


class TestAuthConfigInit:
    """AuthConfig 初始化测试"""

    def test_default_values(self) -> None:
        """默认值验证"""
        config = AuthConfig()
        assert config.jwt_secret_key == ""
        assert config.jwt_algorithm == "HS256"
        assert config.jwt_expiration_hours == 24
        assert config.jwt_refresh_expiration_days == 7
        assert config.password_min_length == 8
        assert config.password_require_uppercase is True
        assert config.password_require_lowercase is True
        assert config.password_require_digit is True
        assert config.password_require_special is True
        assert config.max_login_attempts == 5
        assert config.lockout_duration_minutes == 30
        assert config.session_timeout_minutes == 30

    def test_custom_values(self) -> None:
        """自定义值验证"""
        config = AuthConfig(
            jwt_secret_key="a" * 32,
            jwt_algorithm="RS256",
            jwt_expiration_hours=1,
            jwt_refresh_expiration_days=30,
            password_min_length=12,
            password_require_uppercase=False,
            password_require_lowercase=False,
            password_require_digit=False,
            password_require_special=False,
            max_login_attempts=3,
            lockout_duration_minutes=15,
            session_timeout_minutes=60,
        )
        assert config.jwt_algorithm == "RS256"
        assert config.jwt_expiration_hours == 1
        assert config.password_min_length == 12
        assert config.password_require_uppercase is False
        assert config.max_login_attempts == 3
        assert config.session_timeout_minutes == 60


class TestAuthConfigFromEnv:
    """from_env 类方法测试"""

    def test_from_env_defaults(self) -> None:
        """无环境变量时使用默认值"""
        with patch.dict(os.environ, {}, clear=True):
            config = AuthConfig.from_env()
            assert config.jwt_secret_key == ""
            assert config.jwt_algorithm == "HS256"
            assert config.jwt_expiration_hours == 24

    def test_from_env_custom_values(self) -> None:
        """完整自定义环境变量"""
        with patch.dict(
            os.environ,
            {
                "JWT_SECRET_KEY": "my-secret-key-at-least-32-chars!!",  # pragma: allowlist secret
                "JWT_ALGORITHM": "RS256",
                "JWT_EXPIRATION_HOURS": "12",
                "JWT_REFRESH_EXPIRATION_DAYS": "14",
                "PASSWORD_MIN_LENGTH": "10",
                "PASSWORD_REQUIRE_UPPERCASE": "false",  # pragma: allowlist secret
                "PASSWORD_REQUIRE_LOWERCASE": "false",  # pragma: allowlist secret
                "PASSWORD_REQUIRE_DIGIT": "false",  # pragma: allowlist secret
                "PASSWORD_REQUIRE_SPECIAL": "false",  # pragma: allowlist secret
                "MAX_LOGIN_ATTEMPTS": "3",
                "LOCKOUT_DURATION_MINUTES": "15",
                "SESSION_TIMEOUT_MINUTES": "60",
            },
            clear=True,
        ):
            config = AuthConfig.from_env()
            assert config.jwt_secret_key == "my-secret-key-at-least-32-chars!!"  # pragma: allowlist secret
            assert config.jwt_algorithm == "RS256"
            assert config.jwt_expiration_hours == 12
            assert config.jwt_refresh_expiration_days == 14
            assert config.password_min_length == 10
            assert config.password_require_uppercase is False
            assert config.password_require_lowercase is False
            assert config.password_require_digit is False
            assert config.password_require_special is False
            assert config.max_login_attempts == 3
            assert config.lockout_duration_minutes == 15
            assert config.session_timeout_minutes == 60

    def test_from_env_boolean_variants(self) -> None:
        """布尔环境变量支持 true/1/yes 变体"""
        for true_val in ("true", "1", "yes"):
            with patch.dict(os.environ, {"PASSWORD_REQUIRE_UPPERCASE": true_val}, clear=True):
                config = AuthConfig.from_env()
                assert config.password_require_uppercase is True, f"值 '{true_val}' 应解析为 True"

        for false_val in ("false", "0", "no", "no"):
            with patch.dict(os.environ, {"PASSWORD_REQUIRE_UPPERCASE": false_val}, clear=True):
                config = AuthConfig.from_env()
                assert config.password_require_uppercase is False, f"值 '{false_val}' 应解析为 False"


class TestAuthConfigValidate:
    """validate 完整性校验测试"""

    def test_validate_empty_secret_key(self) -> None:
        """空密钥应报告错误"""
        config = AuthConfig(jwt_secret_key="")
        errors = config.validate()
        assert "JWT_SECRET_KEY is required" in errors

    def test_validate_short_secret_key_for_hs256(self) -> None:
        """HS256 算法下密钥长度不足 32 应报告错误"""
        config = AuthConfig(jwt_secret_key="short", jwt_algorithm="HS256")
        errors = config.validate()
        assert any("JWT_SECRET_KEY must be at least 32 characters" in e for e in errors)

    def test_validate_short_secret_key_for_hs512(self) -> None:
        """HS512 算法下密钥长度不足 32 也应报告错误"""
        config = AuthConfig(jwt_secret_key="short", jwt_algorithm="HS512")
        errors = config.validate()
        assert any("JWT_SECRET_KEY must be at least 32 characters" in e for e in errors)

    def test_validate_short_key_ok_for_rs256(self) -> None:
        """RS256 算法不检查密钥长度（非 HS 前缀）"""
        config = AuthConfig(jwt_secret_key="short", jwt_algorithm="RS256")
        errors = config.validate()
        # RS256 使用非对称密钥，不需要长度检查
        assert not any("JWT_SECRET_KEY must be at least 32 characters" in e for e in errors)

    def test_validate_negative_expiration(self) -> None:
        """过期时间 ≤0 应报告错误"""
        config = AuthConfig(jwt_expiration_hours=0)
        errors = config.validate()
        assert "JWT_EXPIRATION_HOURS must be positive" in errors

        config2 = AuthConfig(jwt_expiration_hours=-1)
        errors2 = config2.validate()
        assert "JWT_EXPIRATION_HOURS must be positive" in errors2

    def test_validate_password_min_length_too_short(self) -> None:
        """密码最小长度 <8 应报告错误"""
        config = AuthConfig(password_min_length=6)
        errors = config.validate()
        assert "PASSWORD_MIN_LENGTH must be at least 8" in errors

    def test_validate_max_login_attempts_zero(self) -> None:
        """max_login_attempts <1 应报告错误"""
        config = AuthConfig(max_login_attempts=0)
        errors = config.validate()
        assert "MAX_LOGIN_ATTEMPTS must be at least 1" in errors

        config2 = AuthConfig(max_login_attempts=-1)
        errors2 = config2.validate()
        assert "MAX_LOGIN_ATTEMPTS must be at least 1" in errors2

    def test_validate_lockout_duration_zero(self) -> None:
        """lockout_duration_minutes <1 应报告错误"""
        config = AuthConfig(lockout_duration_minutes=0)
        errors = config.validate()
        assert "LOCKOUT_DURATION_MINUTES must be at least 1" in errors

    def test_validate_all_valid(self) -> None:
        """有效配置返回空错误列表"""
        config = AuthConfig(
            jwt_secret_key="a" * 32,
            jwt_expiration_hours=24,
            password_min_length=8,
            max_login_attempts=5,
            lockout_duration_minutes=30,
        )
        errors = config.validate()
        assert errors == []

    def test_validate_multiple_errors(self) -> None:
        """多个验证错误应同时返回"""
        config = AuthConfig(
            jwt_secret_key="",
            jwt_expiration_hours=0,
            password_min_length=4,
            max_login_attempts=0,
            lockout_duration_minutes=0,
        )
        errors = config.validate()
        assert len(errors) >= 4
        assert "JWT_SECRET_KEY is required" in errors
        assert "JWT_EXPIRATION_HOURS must be positive" in errors
        assert "MAX_LOGIN_ATTEMPTS must be at least 1" in errors
        assert "LOCKOUT_DURATION_MINUTES must be at least 1" in errors


class TestAuthConfigIssuerAudience:
    """签发者与受众两个配置键（Story 7-3——访问令牌携带并校验 iss / aud）"""

    def test_default_issuer_and_audience(self) -> None:
        """直构缺省值：jwt_issuer=sisys、jwt_audience=sisys-api."""
        config = AuthConfig()
        assert config.jwt_issuer == "sisys"
        assert config.jwt_audience == "sisys-api"

    def test_from_env_defaults_issuer_and_audience(self) -> None:
        """无环境变量时两个键取缺省值."""
        with patch.dict(os.environ, {}, clear=True):
            config = AuthConfig.from_env()
        assert config.jwt_issuer == "sisys"
        assert config.jwt_audience == "sisys-api"

    @pytest.mark.parametrize(
        ("env_name", "field", "value"),
        [("JWT_ISSUER", "jwt_issuer", "corp-sso"), ("JWT_AUDIENCE", "jwt_audience", "corp-api")],
        ids=["issuer", "audience"],
    )
    def test_from_env_overrides_each_key(self, env_name: str, field: str, value: str) -> None:
        """逐键覆盖：只设其中一个键，另一个仍为缺省值."""
        with patch.dict(os.environ, {env_name: value}, clear=True):
            config = AuthConfig.from_env()
        assert getattr(config, field) == value
        other = "jwt_audience" if field == "jwt_issuer" else "jwt_issuer"
        assert getattr(config, other) == ("sisys-api" if other == "jwt_audience" else "sisys")

    @pytest.mark.parametrize(
        ("field", "env_name"),
        [("jwt_issuer", "JWT_ISSUER"), ("jwt_audience", "JWT_AUDIENCE")],
        ids=["issuer", "audience"],
    )
    @pytest.mark.parametrize("blank", ["", "   "], ids=["empty", "whitespace"])
    def test_validate_rejects_blank_issuer_or_audience(self, field: str, env_name: str, blank: str) -> None:
        """签发者或受众为空串（或全空白）→ validate() 报错，其余校验项不受影响."""
        config = AuthConfig(jwt_secret_key="a" * 32)
        setattr(config, field, blank)
        errors = config.validate()
        assert f"{env_name} is required" in errors, errors
        assert len(errors) == 1, errors

    def test_validate_passes_with_default_issuer_and_audience(self) -> None:
        """两个键取缺省值时 validate() 不因它们报错."""
        config = AuthConfig(jwt_secret_key="a" * 32)
        assert config.validate() == []

    def test_repr_includes_issuer_and_audience(self) -> None:
        """脱敏表示含两个非秘密字段."""
        rendered = repr(AuthConfig(jwt_issuer="corp-sso", jwt_audience="corp-api"))
        assert "jwt_issuer='corp-sso'" in rendered
        assert "jwt_audience='corp-api'" in rendered


class TestLoadAuthConfig:
    """受校验的加载函数 load_auth_config()（Story 7-3——组合根接线处 fail-fast，校验集为 validate() 全集）"""

    _VALID_SECRET = "test-secret-key-at-least-32-characters-long!"  # pragma: allowlist secret

    @staticmethod
    def _set_complete_env(monkeypatch: pytest.MonkeyPatch) -> None:
        """配置完整的环境：密钥合法、其余键取缺省值（先清掉进程内可能残留的覆盖）."""
        for key in (
            "JWT_SECRET_KEY",
            "JWT_ISSUER",
            "JWT_AUDIENCE",
            "JWT_EXPIRATION_HOURS",
            "PASSWORD_MIN_LENGTH",
            "MAX_LOGIN_ATTEMPTS",
            "LOCKOUT_DURATION_MINUTES",
        ):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv("JWT_SECRET_KEY", TestLoadAuthConfig._VALID_SECRET)

    def test_complete_env_returns_validated_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """配置完整时返回通过校验的 AuthConfig（环境覆盖逐键生效）."""
        from src.infrastructure.config.auth import load_auth_config

        self._set_complete_env(monkeypatch)
        monkeypatch.setenv("JWT_ISSUER", "corp-sso")
        config = load_auth_config()
        assert isinstance(config, AuthConfig)
        assert config.jwt_secret_key == self._VALID_SECRET
        assert config.jwt_issuer == "corp-sso"
        assert config.validate() == []

    @pytest.mark.parametrize(
        ("overrides", "remove", "fragment"),
        [
            ({}, ("JWT_SECRET_KEY",), "JWT_SECRET_KEY is required"),
            ({"JWT_SECRET_KEY": "short"}, (), "JWT_SECRET_KEY must be at least 32 characters"),  # pragma: allowlist secret
            ({"JWT_ISSUER": ""}, (), "JWT_ISSUER is required"),
            ({"JWT_AUDIENCE": ""}, (), "JWT_AUDIENCE is required"),
            ({"JWT_EXPIRATION_HOURS": "0"}, (), "JWT_EXPIRATION_HOURS must be positive"),
            ({"PASSWORD_MIN_LENGTH": "4"}, (), "PASSWORD_MIN_LENGTH must be at least 8"),
            ({"MAX_LOGIN_ATTEMPTS": "0"}, (), "MAX_LOGIN_ATTEMPTS must be at least 1"),
            ({"LOCKOUT_DURATION_MINUTES": "0"}, (), "LOCKOUT_DURATION_MINUTES must be at least 1"),
        ],
        ids=[
            "missing-secret",
            "short-secret",
            "blank-issuer",
            "blank-audience",
            "zero-expiration",
            "short-password",
            "zero-attempts",
            "zero-lockout",
        ],
    )
    def test_broken_env_raises_configuration_error(
        self, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, str], remove: tuple[str, ...], fragment: str
    ) -> None:
        """validate() 的任一校验项不过 → ConfigurationError（EXCEPTION_101），消息含该项."""
        from src.infrastructure.config.auth import load_auth_config

        self._set_complete_env(monkeypatch)
        for key in remove:
            monkeypatch.delenv(key)
        for key, value in overrides.items():
            monkeypatch.setenv(key, value)
        with pytest.raises(ConfigurationError) as exc_info:
            load_auth_config()
        assert exc_info.value.code == "EXCEPTION_101"
        assert fragment in exc_info.value.message

    def test_message_lists_every_violation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """多项不过时消息列出全部错误项（不只报第一条）."""
        from src.infrastructure.config.auth import load_auth_config

        self._set_complete_env(monkeypatch)
        monkeypatch.setenv("JWT_SECRET_KEY", "short")
        monkeypatch.setenv("JWT_ISSUER", "")
        monkeypatch.setenv("JWT_EXPIRATION_HOURS", "0")
        with pytest.raises(ConfigurationError) as exc_info:
            load_auth_config()
        for fragment in ("must be at least 32 characters", "JWT_ISSUER is required", "JWT_EXPIRATION_HOURS must be positive"):
            assert fragment in exc_info.value.message, exc_info.value.message
        assert exc_info.value.context["errors"] == [
            "JWT_SECRET_KEY must be at least 32 characters for HS256",
            "JWT_ISSUER is required",
            "JWT_EXPIRATION_HOURS must be positive",
        ]

    def test_from_env_keeps_empty_secret_default(self) -> None:
        """既有契约不变：from_env() 不校验，无环境变量时返回空密钥缺省."""
        with patch.dict(os.environ, {}, clear=True):
            assert AuthConfig.from_env().jwt_secret_key == ""


class TestAuthServiceWiringFailFast:
    """组合根 auth_service 工厂经 load_auth_config() 构造：清空密钥后解析即 fail-fast，还原后解析成功"""

    def test_resolve_fails_fast_without_secret_then_recovers(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """清空 JWT_SECRET_KEY 并清缓存 → resolve 抛 ConfigurationError；还原并清缓存 → 解析成功."""
        from src.domain.ports.resolver import get_resolver

        resolver = get_resolver()
        monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
        resolver.clear_singleton()
        with pytest.raises(ConfigurationError) as exc_info:
            resolver.resolve("auth_service")
        assert "JWT_SECRET_KEY is required" in exc_info.value.message
        assert resolver.peek_singleton("auth_service") is None, "失败不缓存半成品"

        monkeypatch.undo()
        resolver.clear_singleton()
        service = resolver.resolve("auth_service")
        assert service is resolver.peek_singleton("auth_service"), "配置完整时解析成功并缓存"
