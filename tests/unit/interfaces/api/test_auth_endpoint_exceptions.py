"""Tests for Auth Endpoint Exception Handling - 认证端点异常处理测试.

使用 dependency_overrides 正确注入 mock 服务
测试实际的 endpoint 代码路径
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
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

    系统保留角色不可删除，且该位一经设置不可撤销（经 API 铸造即永久占用）。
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


class TestRoleIdPathGuard:
    """5 个 ``/roles/{role_id}*`` 端点的路径参数经 ``_parse_role_id`` 守卫（Story 7-6 契约冻结）.

    非法形态由未捕获 ``ValueError``（500）转为 ``ValidationError``（400 + ``EXCEPTION_201``），
    且角色用例不被触达；admin 判定先于路径解析（非 admin 仍 403）。
    """

    @pytest.mark.parametrize(
        ("method", "suffix", "request_kwargs"),
        [
            ("GET", "", {}),
            ("PUT", "", {"json": {"name": "ops"}}),
            ("DELETE", "", {}),
            ("POST", "/permissions", {"json": {"role_id": "not-a-uuid", "permissions": ["document:read"]}}),
            ("DELETE", "/permissions/document:read", {}),
        ],
        ids=["getRole", "updateRole", "deleteRole", "assignRolePermissions", "revokeRolePermission"],
    )
    def test_invalid_role_id_is_400_before_service(self, method: str, suffix: str, request_kwargs: dict[str, Any]) -> None:
        """非 UUID 形态：400 + EXCEPTION_201，角色用例零调用."""
        role_service = MagicMock(spec=RoleService)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.request(method, f"/api/v1/roles/not-a-uuid{suffix}", **request_kwargs)

        assert response.status_code == 400, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_201"
        assert body["error"]["context"]["field"] == "role_id"
        role_service.get_role.assert_not_called()
        role_service.update_role.assert_not_called()
        role_service.delete_role.assert_not_called()

    def test_valid_role_id_reaches_service_as_uuid(self) -> None:
        """合法 UUID 原样解析下传（守卫不改变正常路径）."""
        from src.domain.entities.role import Role

        role_id = uuid4()
        role_service = MagicMock(spec=RoleService)
        role_service.get_role = AsyncMock(return_value=Role(id=role_id, name="ops", permissions=("document:read",)))
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.get(f"/api/v1/roles/{role_id}")

        assert response.status_code == 200, response.text
        role_service.get_role.assert_awaited_once_with(role_id)


class TestRoleRequestFieldLimits:
    """角色请求模型字段上限对齐 DB 列宽（``VARCHAR(50)`` / ``VARCHAR(200)`` / 权限最多 100 项）.

    超长或超条数 → 400 + ``EXCEPTION_201`` 且用例未被触达（契约 fuzz 暴露：超长值直达数据库触发
    ``StringDataRightTruncation`` 500）。
    """

    @pytest.mark.parametrize(
        ("payload", "field"),
        [
            ({"name": "n" * 51, "permissions": []}, "body.name"),
            ({"name": "ops", "description": "d" * 201, "permissions": []}, "body.description"),
            ({"name": "ops", "permissions": ["p" * 51]}, "body.permissions.0"),
            ({"name": "ops", "permissions": [f"perm:{index}" for index in range(101)]}, "body.permissions"),
        ],
        ids=["name-51", "description-201", "permission-item-51", "permissions-101-items"],
    )
    def test_create_role_over_limit_is_400(self, payload: dict[str, Any], field: str) -> None:
        """创建角色：越界载荷 400 + EXCEPTION_201，``create_role`` 零调用."""
        role_service = MagicMock(spec=RoleService)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.post("/api/v1/roles", json=payload)

        assert response.status_code == 400, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_201"
        assert any(error["field"] == field for error in body["error"]["context"]["validation_errors"]), body
        role_service.create_role.assert_not_called()

    def test_create_role_at_limits_is_201(self) -> None:
        """恰在上限（name 50 / description 200 / 100 项且每项 50 字符）→ 201（边界值不被误拒）."""
        from src.domain.entities.role import Role

        role_service = MagicMock(spec=RoleService)

        async def _faithful_create(**kwargs: Any) -> Role:
            return Role(name=kwargs["name"], permissions=tuple(kwargs["permissions"]))

        role_service.create_role = AsyncMock(side_effect=_faithful_create)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.post(
            "/api/v1/roles",
            json={"name": "n" * 50, "description": "d" * 200, "permissions": ["p" * 50] * 100},
        )

        assert response.status_code == 201, response.text
        role_service.create_role.assert_awaited_once()

    @pytest.mark.parametrize(
        ("payload", "field"),
        [
            ({"name": "n" * 51}, "body.name"),
            ({"description": "d" * 201}, "body.description"),
            ({"permissions": ["p" * 51]}, "body.permissions.0"),
        ],
        ids=["name-51", "description-201", "permission-item-51"],
    )
    def test_update_role_over_limit_is_400(self, payload: dict[str, Any], field: str) -> None:
        """更新角色：越界载荷 400 + EXCEPTION_201，``update_role`` 零调用."""
        role_service = MagicMock(spec=RoleService)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.put(f"/api/v1/roles/{uuid4()}", json=payload)

        assert response.status_code == 400, response.text
        body = response.json()
        assert body["error"]["code"] == "EXCEPTION_201"
        assert any(error["field"] == field for error in body["error"]["context"]["validation_errors"]), body
        role_service.update_role.assert_not_called()

    @pytest.mark.parametrize(
        "permissions",
        [[f"perm:{index}" for index in range(101)], ["p" * 51]],
        ids=["101-items", "item-51-chars"],
    )
    def test_assign_permissions_over_limit_is_400(self, permissions: list[str]) -> None:
        """分配权限：越界载荷 400 + EXCEPTION_201，``get_role`` 零调用."""
        role_service = MagicMock(spec=RoleService)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.post(f"/api/v1/roles/{uuid4()}/permissions", json={"permissions": permissions})

        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_201"
        role_service.get_role.assert_not_called()


class TestRoleRequestStrictBool:
    """``is_system_reserved`` / ``is_active`` 收紧 ``StrictBool``——非布尔值不再被宽容强转（契约 Negative fuzz 漏网）."""

    @pytest.mark.parametrize("value", ["true", "false", 1, 0], ids=["str-true", "str-false", "int-1", "int-0"])
    def test_create_role_rejects_non_boolean_system_reserved(self, value: object) -> None:
        """创建角色携带非布尔 ``is_system_reserved``：400 + EXCEPTION_201，``create_role`` 零调用."""
        role_service = MagicMock(spec=RoleService)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.post("/api/v1/roles", json={"name": "ops", "permissions": [], "is_system_reserved": value})

        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_201"
        role_service.create_role.assert_not_called()

    @pytest.mark.parametrize("value", ["false", 1], ids=["str", "int"])
    def test_update_role_rejects_non_boolean_is_active(self, value: object) -> None:
        """更新角色携带非布尔 ``is_active``：400 + EXCEPTION_201，``update_role`` 零调用."""
        role_service = MagicMock(spec=RoleService)
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.put(f"/api/v1/roles/{uuid4()}", json={"is_active": value})

        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_201"
        role_service.update_role.assert_not_called()

    def test_update_role_accepts_boolean_is_active(self) -> None:
        """布尔 ``is_active=false`` 被接受并原样下传."""
        from src.domain.entities.role import Role

        role_service = MagicMock(spec=RoleService)
        role_service.update_role = AsyncMock(return_value=Role(name="ops", permissions=(), is_active=False))
        _, client = create_test_app(MagicMock(spec=AuthServicePort), role_service)

        response = client.put(f"/api/v1/roles/{uuid4()}", json={"is_active": False})

        assert response.status_code == 200, response.text
        assert role_service.update_role.await_args.kwargs["is_active"] is False
