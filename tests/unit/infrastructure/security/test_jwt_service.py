"""Tests for JWTService - RED PHASE (failing tests).

TDD Phase 🔴: Tests must fail before implementation.
"""

# pragma: allowlist secret  # Test fixtures - not real secrets
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.domain.ports.auth_service import AuthenticationError
from src.infrastructure.config.auth import AuthConfig
from src.infrastructure.security.jwt_service import JWTService
from tests.utils.token_variants import non_canonical_variants


class TestJWTServiceCreation:
    """Tests for JWT token creation."""

    def setup_method(self):
        """Set up test fixtures."""
        self.config = AuthConfig(
            jwt_secret_key="test-secret-key-at-least-32-characters-long!",  # pragma: allowlist secret
            jwt_algorithm="HS256",
            jwt_expiration_hours=24,
            jwt_refresh_expiration_days=7,
        )
        self.jwt_service = JWTService(self.config)

    def test_create_access_token_returns_string(self):
        """🔴 RED: Access token should be a non-empty string."""
        user_id = uuid4()
        token = self.jwt_service.create_access_token(
            user_id=user_id,
            username="testuser",
            roles=["admin", "viewer"],
        )
        assert isinstance(token, str)
        assert len(token) > 0

    def test_access_token_contains_three_parts(self):
        """🔴 RED: JWT should be JWT format (header.payload.signature)."""
        user_id = uuid4()
        token = self.jwt_service.create_access_token(
            user_id=user_id,
            username="testuser",
            roles=["admin"],
        )
        parts = token.split(".")
        assert len(parts) == 3, "JWT must have 3 parts"

    def test_create_access_token_with_custom_expiration(self):
        """🔴 RED: Custom expiration should be respected."""
        user_id = uuid4()
        custom_delta = timedelta(hours=1)
        token = self.jwt_service.create_access_token(
            user_id=user_id,
            username="testuser",
            roles=["admin"],
            expires_delta=custom_delta,
        )
        assert isinstance(token, str)
        assert len(token) > 0

    def test_create_refresh_token_returns_string(self):
        """🔴 RED: Refresh token should be a non-empty string."""
        user_id = uuid4()
        token = self.jwt_service.create_refresh_token(user_id=user_id)
        assert isinstance(token, str)
        assert len(token) > 0


class TestJWTServiceVerification:
    """Tests for JWT token verification."""

    def setup_method(self):
        """Set up test fixtures."""
        self.config = AuthConfig(
            jwt_secret_key="test-secret-key-at-least-32-characters-long!",  # pragma: allowlist secret
            jwt_algorithm="HS256",
            jwt_expiration_hours=24,
        )
        self.jwt_service = JWTService(self.config)

    def test_verify_valid_access_token_returns_token_payload(self):
        """🔴 RED: Valid access token should return TokenPayload."""
        user_id = uuid4()
        token = self.jwt_service.create_access_token(
            user_id=user_id,
            username="testuser",
            roles=["admin"],
        )
        payload = self.jwt_service.verify_token(token)
        assert payload is not None
        assert str(payload.user_id) == str(user_id)
        assert payload.username == "testuser"
        assert "admin" in payload.roles

    def test_verify_token_with_expired_token_raises_error(self):
        """🔴 RED: Expired token should raise AuthenticationError."""
        user_id = uuid4()
        # Create token that expires immediately
        token = self.jwt_service.create_access_token(
            user_id=user_id,
            username="testuser",
            roles=["admin"],
            expires_delta=timedelta(seconds=-1),  # Already expired
        )
        with pytest.raises(AuthenticationError):
            self.jwt_service.verify_token(token)

    def test_verify_token_with_invalid_signature_raises_error(self):
        """🔴 RED: Token with wrong signature should raise AuthenticationError."""
        user_id = uuid4()
        token = self.jwt_service.create_access_token(
            user_id=user_id,
            username="testuser",
            roles=["admin"],
        )
        # Try to verify with different secret
        other_config = AuthConfig(
            jwt_secret_key="different-secret-key-at-least-32-chars!",  # pragma: allowlist secret
            jwt_algorithm="HS256",
        )
        other_jwt_service = JWTService(other_config)
        with pytest.raises(AuthenticationError):
            other_jwt_service.verify_token(token)

    def test_verify_refresh_token_returns_user_id(self):
        """🔴 RED: Valid refresh token should return user UUID."""
        user_id = uuid4()
        token = self.jwt_service.create_refresh_token(user_id=user_id)
        result = self.jwt_service.verify_refresh_token(token)
        assert result == user_id

    def test_verify_access_token_as_refresh_raises_error(self):
        """🔴 RED: Access token cannot be used as refresh token."""
        user_id = uuid4()
        token = self.jwt_service.create_access_token(
            user_id=user_id,
            username="testuser",
            roles=["admin"],
        )
        with pytest.raises(AuthenticationError):
            self.jwt_service.verify_refresh_token(token)


class TestJWTExpiresAt:
    """读取令牌过期时间（登出吊销按令牌剩余有效期设置黑名单存活时间的依据）."""

    def setup_method(self):
        """Set up test fixtures."""
        self.jwt_service = JWTService(
            AuthConfig(
                jwt_secret_key="test-secret-key-at-least-32-characters-long!",  # pragma: allowlist secret
                jwt_algorithm="HS256",
                jwt_expiration_hours=24,
                jwt_refresh_expiration_days=7,
            )
        )

    def test_access_and_refresh_token_expiration_are_readable(self):
        """access（24 小时）与 refresh（7 天）令牌的过期时间均可读取——不校验令牌类型."""
        user_id = uuid4()
        now = datetime.now(UTC)

        access_expires = self.jwt_service.get_expires_at(
            self.jwt_service.create_access_token(user_id=user_id, username="u", roles=[])
        )
        refresh_expires = self.jwt_service.get_expires_at(self.jwt_service.create_refresh_token(user_id=user_id))

        assert abs((access_expires - now) - timedelta(hours=24)) < timedelta(minutes=1)
        assert abs((refresh_expires - now) - timedelta(days=7)) < timedelta(minutes=1)

    @pytest.mark.parametrize("token_kind", ["garbage", "expired", "wrong-signature", "missing-exp"])
    def test_unusable_token_returns_none(self, token_kind):
        """无效、已过期、签名不符或缺少过期声明的令牌返回 None（无需吊销——缺声明不抛内置异常）。"""
        if token_kind == "missing-exp":
            with patch("src.infrastructure.security.jwt_service.jwt.decode", return_value={"sub": "no-exp-claim"}) as decode:
                assert self.jwt_service.get_expires_at("YWJj.YWJj.YWJj") is None
                decode.assert_called_once()
            return
        if token_kind == "garbage":
            token = "not-a-jwt"
        else:
            minted_by = self.jwt_service
            if token_kind == "wrong-signature":
                minted_by = JWTService(
                    AuthConfig(
                        jwt_secret_key="another-secret-key-at-least-32-characters-long!!",  # pragma: allowlist secret
                        jwt_algorithm="HS256",
                    )
                )
            token = minted_by.create_access_token(
                user_id=uuid4(),
                username="u",
                roles=[],
                expires_delta=timedelta(seconds=-5) if token_kind == "expired" else None,
            )

        assert self.jwt_service.get_expires_at(token) is None


class TestJWTCanonicalEncoding:
    """令牌只认 JWS 紧凑序列的规范编码.

    python-jose 容忍补填充、夹带杂质、尾位非零等非规范变体——同一个令牌有多种通过验签的字节表示；
    黑名单按令牌字节取哈希，被吊销的令牌换个写法即可绕过吊销。
    """

    _VARIANT_NAMES = ["签名段补填充", "签名段夹带杂质", "签名段尾位变体"]

    def setup_method(self):
        """构造规范编码的 access 与 refresh 令牌."""
        self.jwt_service = JWTService(
            AuthConfig(
                jwt_secret_key="test-secret-key-at-least-32-characters-long!",  # pragma: allowlist secret
                jwt_algorithm="HS256",
                jwt_expiration_hours=24,
                jwt_refresh_expiration_days=7,
            )
        )
        self.access_token = self.jwt_service.create_access_token(user_id=uuid4(), username="testuser", roles=["admin"])
        self.refresh_token = self.jwt_service.create_refresh_token(user_id=uuid4())

    @pytest.mark.parametrize("variant_name", _VARIANT_NAMES)
    def test_non_canonical_access_token_variant_is_rejected(self, variant_name):
        """非规范 access token 变体验签不通过、取不到过期时间（规范令牌本身照常可用）."""
        assert self.jwt_service.verify_token(self.access_token).username == "testuser"
        variant = non_canonical_variants(self.access_token)[variant_name]

        with pytest.raises(AuthenticationError):
            self.jwt_service.verify_token(variant)
        assert self.jwt_service.get_expires_at(variant) is None

    @pytest.mark.parametrize("variant_name", _VARIANT_NAMES)
    def test_non_canonical_refresh_token_variant_is_rejected(self, variant_name):
        """非规范 refresh token 变体验签不通过、取不到 jti 与过期时间（规范令牌本身照常可用）."""
        assert self.jwt_service.verify_refresh_token(self.refresh_token)
        assert self.jwt_service.get_refresh_token_jti(self.refresh_token)
        variant = non_canonical_variants(self.refresh_token)[variant_name]

        with pytest.raises(AuthenticationError):
            self.jwt_service.verify_refresh_token(variant)
        assert self.jwt_service.get_refresh_token_jti(variant) is None
        assert self.jwt_service.get_expires_at(variant) is None


class TestTokenPayloadMethods:
    """Tests for TokenPayload value object methods."""

    def test_is_expired_returns_false_for_valid_token(self):
        """🔴 RED: TokenPayload.is_expired() returns False for valid token."""
        from src.domain.value_objects.token_payload import TokenPayload

        future_exp = datetime.now(UTC) + timedelta(hours=1)
        payload = TokenPayload(
            user_id=uuid4(),
            username="testuser",
            roles=("admin",),
            exp=future_exp,
        )
        assert payload.is_expired() is False

    def test_is_expired_returns_true_for_expired_token(self):
        """🔴 RED: TokenPayload.is_expired() returns True for expired token."""
        from src.domain.value_objects.token_payload import TokenPayload

        past_exp = datetime.now(UTC) - timedelta(hours=1)
        payload = TokenPayload(
            user_id=uuid4(),
            username="testuser",
            roles=("admin",),
            exp=past_exp,
        )
        assert payload.is_expired() is True

    def test_has_role_returns_true_for_existing_role(self):
        """🔴 RED: TokenPayload.has_role() returns True for existing role."""
        from src.domain.value_objects.token_payload import TokenPayload

        payload = TokenPayload(
            user_id=uuid4(),
            username="testuser",
            roles=("admin", "viewer"),
            exp=datetime.now(UTC) + timedelta(hours=1),
        )
        assert payload.has_role("admin") is True

    def test_has_role_returns_false_for_missing_role(self):
        """🔴 RED: TokenPayload.has_role() returns False for missing role."""
        from src.domain.value_objects.token_payload import TokenPayload

        payload = TokenPayload(
            user_id=uuid4(),
            username="testuser",
            roles=("viewer",),
            exp=datetime.now(UTC) + timedelta(hours=1),
        )
        assert payload.has_role("admin") is False

    def test_has_any_role_returns_true_when_one_matches(self):
        """🔴 RED: TokenPayload.has_any_role() returns True when one role matches."""
        from src.domain.value_objects.token_payload import TokenPayload

        payload = TokenPayload(
            user_id=uuid4(),
            username="testuser",
            roles=("viewer",),
            exp=datetime.now(UTC) + timedelta(hours=1),
        )
        assert payload.has_any_role("admin", "viewer") is True

    def test_has_any_role_returns_false_when_none_match(self):
        """🔴 RED: TokenPayload.has_any_role() returns False when no roles match."""
        from src.domain.value_objects.token_payload import TokenPayload

        payload = TokenPayload(
            user_id=uuid4(),
            username="testuser",
            roles=("guest",),
            exp=datetime.now(UTC) + timedelta(hours=1),
        )
        assert payload.has_any_role("admin", "viewer") is False


_SECRET = "test-secret-key-at-least-32-characters-long!"  # pragma: allowlist secret


def _service(**overrides) -> JWTService:
    """以给定签发者/受众构造 JWT 服务（缺省取配置缺省值）."""
    from dataclasses import replace

    base = AuthConfig(jwt_secret_key=_SECRET, jwt_algorithm="HS256")
    return JWTService(replace(base, **overrides))


def _sign(payload: dict, headers: dict | None = None) -> str:
    """以同一密钥手签令牌（构造声明或头被改写的样本）."""
    from jose import jwt

    return jwt.encode(payload, _SECRET, algorithm="HS256", headers=headers)


def _access_claims(service: JWTService) -> dict:
    """取服务签发的访问令牌的声明（未经校验的读取——带 aud 的令牌不能经不带 audience 的 decode 读取）."""
    from jose import jwt

    return jwt.get_unverified_claims(service.create_access_token(user_id=uuid4(), username="testuser", roles=["admin"]))


class TestTokenIssuerAudienceTyp:
    """访问令牌携带并严格校验 iss / aud / typ（Story 7-3——部分对标 RFC 9068）"""

    def test_access_token_carries_iss_aud_and_at_jwt_header(self):
        """签发产物：claims 含配置的 iss 与 aud，头 typ=at+jwt."""
        from jose import jwt

        service = _service(jwt_issuer="corp-sso", jwt_audience="corp-api")
        token = service.create_access_token(user_id=uuid4(), username="testuser", roles=["admin"])
        claims = jwt.get_unverified_claims(token)
        assert claims["iss"] == "corp-sso"
        assert claims["aud"] == "corp-api"
        assert jwt.get_unverified_header(token)["typ"] == "at+jwt"
        assert service.verify_token(token).username == "testuser"

    def test_refresh_token_carries_iss_and_aud_with_default_header(self):
        """刷新令牌 claims 含 iss 与 aud；头保持缺省 typ=JWT（类型互斥仍由 type 声明承担）."""
        from jose import jwt

        service = _service()
        token = service.create_refresh_token(user_id=uuid4())
        claims = jwt.get_unverified_claims(token)
        assert claims["iss"] == "sisys" and claims["aud"] == "sisys-api"
        assert jwt.get_unverified_header(token)["typ"] == "JWT"
        assert service.verify_refresh_token(token)

    def test_tokens_signed_by_other_issuer_or_audience_are_rejected(self):
        """另一签发者或另一受众签发的访问令牌 → 401（verify_token 拒绝）."""
        service = _service()
        user_id = uuid4()
        for other in (_service(jwt_issuer="corp-sso"), _service(jwt_audience="corp-api")):
            foreign = other.create_access_token(user_id=user_id, username="testuser", roles=["admin"])
            with pytest.raises(AuthenticationError):
                service.verify_token(foreign)

    def test_legacy_tokens_without_iss_or_aud_stop_working(self):
        """部署前签发的无 iss/aud 令牌——访问与刷新——随之失效（含 iss 正确但缺 aud：jose 对此放行，校验须自己活着）."""
        service = _service()
        user_id = uuid4()
        now = datetime.now(UTC)
        base = {"sub": str(user_id), "iat": now, "exp": now + timedelta(hours=1)}
        access_headers = {"typ": "at+jwt"}
        samples = [
            _sign({**base, "username": "u", "roles": []}, access_headers),
            _sign({**base, "username": "u", "roles": [], "iss": "sisys"}, access_headers),
            _sign({**base, "type": "refresh", "jti": "jti-1"}),
            _sign({**base, "type": "refresh", "jti": "jti-1", "iss": "sisys"}),
        ]
        with pytest.raises(AuthenticationError):
            service.verify_token(samples[0])
        with pytest.raises(AuthenticationError):
            service.verify_token(samples[1])
        with pytest.raises(AuthenticationError):
            service.verify_refresh_token(samples[2])
        with pytest.raises(AuthenticationError):
            service.verify_refresh_token(samples[3])

    @pytest.mark.parametrize(
        ("headers", "label"),
        [
            ({"typ": "at+jwt"}, "at+jwt"),
            ({"typ": "application/at+jwt"}, "application/at+jwt"),
            (None, "default-JWT"),
            ({"typ": "refresh+jwt"}, "refresh+jwt"),
        ],
    )
    def test_verify_token_accepts_only_at_jwt_typ(self, headers, label):
        """头 typ 只接受 at+jwt：application/at+jwt、缺省 JWT 与其他取值一律拒绝."""
        from jose import jwt

        service = _service()
        claims = _access_claims(service)
        del claims["aud"]
        token = _sign({**claims, "iss": "sisys", "aud": "sisys-api"}, headers)
        assert jwt.get_unverified_header(token)["typ"] == ("JWT" if headers is None else headers["typ"])
        if label == "at+jwt":
            assert service.verify_token(token).username == "testuser"
        else:
            with pytest.raises(AuthenticationError):
                service.verify_token(token)

    def test_verify_token_accepts_list_audience_containing_configured_one(self):
        """aud 为数组且含配置受众时通过；不含则拒绝."""
        service = _service()
        claims = _access_claims(service)
        accepted = _sign({**claims, "iss": "sisys", "aud": ["sisys-api", "other-api"]}, {"typ": "at+jwt"})
        assert service.verify_token(accepted).username == "testuser"
        rejected = _sign({**claims, "iss": "sisys", "aud": ["other-api"]}, {"typ": "at+jwt"})
        with pytest.raises(AuthenticationError):
            service.verify_token(rejected)

    @pytest.mark.parametrize(
        "caller",
        ["verify_token", "verify_refresh_token", "get_refresh_token_jti", "get_expires_at"],
    )
    def test_missing_audience_is_rejected_for_every_caller(self, caller):
        """aud 存在性校验对四个调用方一致（iss 正确、仅缺 aud）."""
        service = _service()
        now = datetime.now(UTC)
        base = {"sub": str(uuid4()), "iss": "sisys", "iat": now, "exp": now + timedelta(hours=1)}
        access = _sign({**base, "username": "u", "roles": []}, {"typ": "at+jwt"})
        refresh = _sign({**base, "type": "refresh", "jti": "jti-2"})
        for token in (access, refresh):
            if caller in ("get_refresh_token_jti", "get_expires_at"):
                assert getattr(service, caller)(token) is None, caller
            else:
                with pytest.raises(AuthenticationError):
                    getattr(service, caller)(token)

    def test_refresh_path_keeps_working_for_new_refresh_tokens(self):
        """verify_refresh_token 对新签发的刷新令牌照常通过、对访问令牌照常拒绝."""
        service = _service()
        refresh = service.create_refresh_token(user_id=uuid4())
        assert service.verify_refresh_token(refresh)
        assert service.get_refresh_token_jti(refresh)
        assert service.get_expires_at(refresh) is not None
        access = service.create_access_token(user_id=uuid4(), username="testuser", roles=[])
        with pytest.raises(AuthenticationError):
            service.verify_refresh_token(access)

    def test_verify_token_decodes_exactly_once_with_configured_algorithm_only(self):
        """verify_token 恰调用一次 jwt.decode，且 algorithms 恒为配置的单个算法."""
        from jose import jwt

        service = _service()
        token = service.create_access_token(user_id=uuid4(), username="testuser", roles=["admin"])
        with patch("src.infrastructure.security.jwt_service.jwt.decode", wraps=jwt.decode) as decode_spy:
            assert service.verify_token(token).username == "testuser"
        assert decode_spy.call_count == 1
        assert decode_spy.call_args.kwargs["algorithms"] == ["HS256"]
        assert decode_spy.call_args.kwargs["issuer"] == "sisys"
        assert decode_spy.call_args.kwargs["audience"] == "sisys-api"
