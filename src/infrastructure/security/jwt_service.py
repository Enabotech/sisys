"""基础设施层 JWT 令牌服务模块

基于 python-jose 库实现 JWT 令牌的创建、验证和刷新功能
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from jose import JWTError, jwt

from src.domain.value_objects.token_payload import TokenPayload
from src.infrastructure.config.auth import AuthConfig


def _is_canonical_segment(segment: str) -> bool:
    """判断一段是否为规范的 base64url 编码（无填充、尾位为零——解码再编码须与原文逐字节相同）."""
    try:
        decoded = base64.b64decode(segment + "=" * (-len(segment) % 4), altchars="-_", validate=True)
    except ValueError:
        return False
    return base64.urlsafe_b64encode(decoded).rstrip(b"=").decode("ascii") == segment


class JWTService:
    """JWT 令牌服务，负责令牌的生成、验证和刷新

    Attributes:
        _config: AuthConfig 认证配置实例
        _algorithm: JWT 签名算法
        _secret_key: JWT 签名密钥
    """

    def __init__(self, config: AuthConfig):
        """初始化 JWT 服务

        Args:
            config: AuthConfig 配置实例
        """
        self._config = config
        self._algorithm = config.jwt_algorithm
        self._secret_key = config.jwt_secret_key

    def _decode(self, token: str) -> dict[str, Any]:
        """校验令牌为规范编码后解码

        只接受 JWS 紧凑序列的唯一规范形式：三段均为无填充、尾位为零的 base64url。python-jose 容忍
        补填充、夹带杂质、尾位非零等非规范变体——同一个令牌因此有多种通过验签的字节表示，而黑名单
        按令牌字节取哈希，变体即可绕过吊销。

        验签同时校验签发者与受众（算法集恒为配置的单个算法）；受众存在性另行判定——python-jose 对
        缺 ``aud`` 的令牌放行，这条校验在这里统一完成后，四个调用方（访问校验、刷新校验、取 jti、
        取过期时间）行为一致。

        Args:
            token: JWT token 字符串

        Returns:
            解码后的声明字典

        Raises:
            AuthenticationError: 令牌不是规范编码，或缺少受众声明
            JWTError: 未通过验签，或签发者、受众、过期时间等声明不符
        """
        from src.domain.ports.auth_service import AuthenticationError

        segments = token.split(".")
        if len(segments) != 3 or not all(_is_canonical_segment(segment) for segment in segments):
            raise AuthenticationError("Invalid token: Token is not in canonical encoding")
        claims = jwt.decode(
            token,
            self._secret_key,
            algorithms=[self._algorithm],
            audience=self._config.jwt_audience,
            issuer=self._config.jwt_issuer,
        )
        if "aud" not in claims:
            raise AuthenticationError("Invalid token: aud claim is required")
        return claims

    def create_access_token(
        self,
        user_id: UUID,
        username: str,
        roles: list[str],
        expires_delta: timedelta | None = None,
    ) -> str:
        """创建 JWT access token

        声明携带签发者与受众，头 ``typ`` 为 ``at+jwt``（RFC 9068 的访问令牌类型标识）。

        Args:
            user_id: 用户 UUID
            username: 用户名
            roles: 角色列表
            expires_delta: 过期时间增量（默认使用配置值）

        Returns:
            JWT token 字符串
        """
        if expires_delta is None:
            expires_delta = timedelta(hours=self._config.jwt_expiration_hours)

        now = datetime.now(UTC)
        expire = now + expires_delta

        payload = {
            "sub": str(user_id),
            "username": username,
            "roles": roles,
            "iss": self._config.jwt_issuer,
            "aud": self._config.jwt_audience,
            "iat": now,
            "exp": expire,
        }

        return jwt.encode(payload, self._secret_key, algorithm=self._algorithm, headers={"typ": "at+jwt"})

    def create_refresh_token(
        self,
        user_id: UUID,
        expires_delta: timedelta | None = None,
    ) -> str:
        """创建 JWT refresh token

        声明携带签发者与受众；头保持缺省 ``typ: JWT``——类型互斥由 ``type`` 声明承担。

        Args:
            user_id: 用户 UUID
            expires_delta: 过期时间增量（默认使用配置值）

        Returns:
            JWT refresh token 字符串
        """
        if expires_delta is None:
            expires_delta = timedelta(days=self._config.jwt_refresh_expiration_days)

        now = datetime.now(UTC)
        expire = now + expires_delta

        payload = {
            "sub": str(user_id),
            "type": "refresh",
            "jti": str(uuid4()),  # JWT ID for rotation tracking
            "iss": self._config.jwt_issuer,
            "aud": self._config.jwt_audience,
            "iat": now,
            "exp": expire,
        }

        return jwt.encode(payload, self._secret_key, algorithm=self._algorithm)

    def verify_token(self, token: str) -> TokenPayload:
        """验证 JWT token 并返回 TokenPayload

        头 ``typ`` 只接受 ``at+jwt``（RFC 9068 另允许 ``application/at+jwt``——本仓唯一签发方固定签发
        ``at+jwt``，不放宽）。

        Args:
            token: JWT token 字符串

        Returns:
            TokenPayload 领域值对象

        Raises:
            AuthenticationError: token 无效或过期，或头 typ 不是 at+jwt
        """
        from src.domain.ports.auth_service import AuthenticationError

        try:
            claims = self._decode(token)

            if jwt.get_unverified_header(token).get("typ") != "at+jwt":
                raise AuthenticationError("Invalid token: typ header must be at+jwt")

            # 检查 token 类型（如果是 refresh token，拒绝用于 access）
            if claims.get("type") == "refresh":
                raise AuthenticationError("Refresh token cannot be used for access")

            return TokenPayload.from_jwt_claims(claims)

        except JWTError as e:
            raise AuthenticationError(f"Invalid token: {e}")

    def verify_refresh_token(self, token: str) -> UUID:
        """验证 JWT refresh token 并返回 user_id

        Args:
            token: JWT refresh token 字符串

        Returns:
            用户 UUID

        Raises:
            AuthenticationError: refresh token 无效或过期
        """
        from src.domain.ports.auth_service import AuthenticationError

        try:
            claims = self._decode(token)

            # 检查 token 类型
            if claims.get("type") != "refresh":
                raise AuthenticationError("Not a refresh token")

            user_id_str = claims.get("sub")
            if not user_id_str:
                raise AuthenticationError("Missing sub claim")

            return UUID(user_id_str)

        except JWTError as e:
            raise AuthenticationError(f"Invalid refresh token: {e}")

    def get_refresh_token_jti(self, token: str) -> str | None:
        """从 refresh token 中提取 jti

        Args:
            token: JWT refresh token 字符串

        Returns:
            jti 字符串，如果不存在返回 None
        """
        from src.domain.ports.auth_service import AuthenticationError

        try:
            claims = self._decode(token)
            return claims.get("jti")
        except (JWTError, AuthenticationError):
            return None

    def get_expires_at(self, token: str) -> datetime | None:
        """读取令牌的过期时间（access 与 refresh 令牌通用，不校验令牌类型）

        Args:
            token: JWT token 字符串

        Returns:
            过期时间（UTC）；签名无效、已过期或非规范编码的令牌返回 None（此类令牌无需吊销）
        """
        from src.domain.ports.auth_service import AuthenticationError

        try:
            claims = self._decode(token)
        except (JWTError, AuthenticationError):
            return None
        exp = claims.get("exp")
        if exp is None:
            return None
        return datetime.fromtimestamp(exp, tz=UTC)
