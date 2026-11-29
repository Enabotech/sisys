"""Tests for Auth Endpoint Exception Handling - 认证端点异常处理测试.

使用 dependency_overrides 正确注入 mock 服务
测试实际的 endpoint 代码路径
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi import FastAPI, status
from fastapi.testclient import TestClient

from src.application.use_cases.role_management import RoleService
from src.domain.ports.auth_service import AuthenticationError, AuthServicePort
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware


def create_test_app(
    auth_service: AuthServicePort,
    role_service: RoleService | None = None,
) -> tuple[FastAPI, TestClient]:
    """Create test FastAPI app with injected mock services.

    Args:
        auth_service: Mock auth service (passed directly to router)
        role_service: Mock role service (optional, a mock will be created if not provided)

    Returns:
        Tuple of (FastAPI app, TestClient)
    """
    from src.interfaces.api.auth import create_auth_router

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)

    # Create mock role_service if not provided
    if role_service is None:
        role_service = MagicMock(spec=RoleService)

    # Mock get_current_user that bypasses actual auth
    async def mock_get_current_user():
        return TokenPayload(
            user_id=uuid4(),
            username="testuser",
            roles=("admin",),
            exp=datetime.now(UTC) + timedelta(hours=24),
        )

    # Create router with injected mock services and mock auth dependency
    router = create_auth_router(
        auth_service,
        role_service,
        None,
        get_current_user_override=mock_get_current_user,
    )
    app.include_router(router)

    return app, TestClient(app)


class TestLoginEndpointExceptions:
    """Test Login endpoint exception handling."""

    def test_login_invalid_credentials_returns_401(self):
        """Invalid credentials should return 401."""
        mock_service = MagicMock(spec=AuthServicePort)
        mock_service.authenticate = AsyncMock(side_effect=AuthenticationError("Invalid credentials"))
        mock_service.verify_token = AsyncMock(
            return_value=TokenPayload(
                user_id=uuid4(),
                username="testuser",
                roles=(),
                exp=datetime.now(UTC) + timedelta(hours=24),
            )
        )

        app, client = create_test_app(mock_service)

        response = client.post(
            "/api/v1/auth/login",
            json={"username": "testuser", "password": "wrongpassword"},  # pragma: allowlist secret
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_login_account_locked_returns_423(self):
        """Locked account should return 423."""
        mock_service = MagicMock(spec=AuthServicePort)
        mock_service.authenticate = AsyncMock(side_effect=AuthenticationError("Account is locked", context={"locked": True}))

        app, client = create_test_app(mock_service)

        response = client.post(
            "/api/v1/auth/login",
            json={"username": "testuser", "password": "password"},  # pragma: allowlist secret
        )

        assert response.status_code == 423

    def test_login_user_inactive_returns_401(self):
        """Inactive user should return 401."""
        mock_service = MagicMock(spec=AuthServicePort)
        mock_service.authenticate = AsyncMock(side_effect=AuthenticationError("Account is inactive"))

        app, client = create_test_app(mock_service)

        response = client.post(
            "/api/v1/auth/login",
            json={"username": "testuser", "password": "password"},  # pragma: allowlist secret
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestRefreshTokenEndpointExceptions:
    """Test RefreshToken endpoint exception handling."""

    def test_refresh_token_invalid_returns_401(self):
        """Invalid refresh token should return 401."""
        mock_service = MagicMock(spec=AuthServicePort)
        mock_service.refresh_token = AsyncMock(side_effect=AuthenticationError("Invalid refresh token"))
        mock_service.verify_token = AsyncMock(
            return_value=TokenPayload(
                user_id=uuid4(),
                username="testuser",
                roles=(),
                exp=datetime.now(UTC) + timedelta(hours=24),
            )
        )

        app, client = create_test_app(mock_service)

        response = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": "invalid"},
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestRoleEndpointExceptions:
    """Test Role CRUD endpoint exception handling."""

    def test_create_role_conflict_returns_409(self):
        """Duplicate role name should return 409."""
        from src.application.use_cases.role_management import RoleAlreadyExistsError

        mock_service = MagicMock(spec=AuthServicePort)
        role_service = MagicMock(spec=RoleService)
        role_service.create_role = AsyncMock(side_effect=RoleAlreadyExistsError("admin"))

        app, client = create_test_app(mock_service, role_service)

        response = client.post(
            "/api/v1/roles",
            json={"name": "admin", "permissions": ["*:*"]},
        )

        assert response.status_code == status.HTTP_409_CONFLICT

    def test_get_role_not_found_returns_404(self):
        """Role not found should return 404."""
        mock_service = MagicMock(spec=AuthServicePort)
        role_service = MagicMock(spec=RoleService)
        role_service.get_role = AsyncMock(return_value=None)

        app, client = create_test_app(mock_service, role_service)

        response = client.get(f"/api/v1/roles/{uuid4()}")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_update_role_not_found_returns_404(self):
        """Update non-existent role should return 404."""
        from src.application.use_cases.role_management import RoleNotFoundError

        mock_service = MagicMock(spec=AuthServicePort)
        role_service = MagicMock(spec=RoleService)
        role_service.update_role = AsyncMock(side_effect=RoleNotFoundError(uuid4()))

        app, client = create_test_app(mock_service, role_service)

        response = client.put(
            f"/api/v1/roles/{uuid4()}",
            json={"name": "newname"},
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_delete_role_not_found_returns_404(self):
        """Delete non-existent role should return 404."""
        from src.application.use_cases.role_management import RoleNotFoundError

        mock_service = MagicMock(spec=AuthServicePort)
        role_service = MagicMock(spec=RoleService)
        role_service.delete_role = AsyncMock(side_effect=RoleNotFoundError(uuid4()))

        app, client = create_test_app(mock_service, role_service)

        response = client.delete(f"/api/v1/roles/{uuid4()}")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestPermissionEndpointExceptions:
    """Test Permission endpoint exception handling."""

    def test_assign_permission_role_not_found_returns_404(self):
        """Assign permission to non-existent role should return 404."""
        mock_service = MagicMock(spec=AuthServicePort)
        role_service = MagicMock(spec=RoleService)
        role_service.get_role = AsyncMock(return_value=None)

        app, client = create_test_app(mock_service, role_service)

        response = client.post(
            f"/api/v1/roles/{uuid4()}/permissions",
            json={"role_id": str(uuid4()), "permissions": ["document:read"]},
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_revoke_permission_role_not_found_returns_404(self):
        """Revoke permission from non-existent role should return 404."""
        mock_service = MagicMock(spec=AuthServicePort)
        role_service = MagicMock(spec=RoleService)
        role_service.get_role = AsyncMock(return_value=None)

        app, client = create_test_app(mock_service, role_service)

        response = client.delete(f"/api/v1/roles/{uuid4()}/permissions/document:read")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestLogoutRefreshTokenChannel:
    """登出的 refresh token 经请求体提交——长效凭证不进 URL（访问日志会记录查询串）."""

    _HEADERS = {"Authorization": "Bearer access-token"}

    def test_logout_passes_refresh_token_from_json_body(self):
        """请求体里的 refresh token 被传给登出用例（随 access token 一并吊销）."""
        mock_service = MagicMock(spec=AuthServicePort)
        mock_service.logout = AsyncMock(return_value=None)
        _, client = create_test_app(mock_service)

        response = client.post("/api/v1/auth/logout", json={"refresh_token": "refresh-to-revoke"}, headers=self._HEADERS)

        assert response.status_code == 204, response.text
        mock_service.logout.assert_awaited_once_with("access-token", "refresh-to-revoke")

    def test_logout_without_body_passes_no_refresh_token(self):
        """不带请求体的登出只吊销 access token."""
        mock_service = MagicMock(spec=AuthServicePort)
        mock_service.logout = AsyncMock(return_value=None)
        _, client = create_test_app(mock_service)

        response = client.post("/api/v1/auth/logout", headers=self._HEADERS)

        assert response.status_code == 204, response.text
        mock_service.logout.assert_awaited_once_with("access-token", None)

    def test_logout_ignores_refresh_token_in_query_string(self):
        """查询串里的 refresh token 不被采纳（凭证不进 URL）."""
        mock_service = MagicMock(spec=AuthServicePort)
        mock_service.logout = AsyncMock(return_value=None)
        _, client = create_test_app(mock_service)

        response = client.post("/api/v1/auth/logout", params={"refresh_token": "leaky"}, headers=self._HEADERS)

        assert response.status_code == 204, response.text
        mock_service.logout.assert_awaited_once_with("access-token", None)


class TestCreateRoleSystemReservedBit:
    """创建角色的系统保留位由服务端恒置 False——不可由客户端声明.

    系统保留角色不可删除，且该位一经设置不可撤销（经 API 铸造即永久占用）；仅经种子数据创建。
    """

    def test_create_role_forces_system_reserved_false(self):
        """admin 以 is_system_reserved=true 创建角色：下传用例的值与响应回显均为 False."""
        from src.domain.entities.role import Role

        role_service = MagicMock(spec=RoleService)

        async def _faithful_create(**kwargs):
            return Role(
                name=kwargs["name"], permissions=tuple(kwargs["permissions"]), is_system_reserved=kwargs["is_system_reserved"]
            )

        role_service.create_role = AsyncMock(side_effect=_faithful_create)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.post("/api/v1/roles", json={"name": "ops", "permissions": [], "is_system_reserved": True})

        assert response.status_code == 201, response.text
        assert role_service.create_role.await_args.kwargs["is_system_reserved"] is False
        assert response.json()["is_system_reserved"] is False
