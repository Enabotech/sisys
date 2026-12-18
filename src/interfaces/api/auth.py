"""接口层认证授权 API 路由模块

提供用户认证、角色管理的 REST API 端点
遵循六边形架构：接口层仅依赖应用层用例和领域端口
"""

from __future__ import annotations

from typing import Annotated, Callable
from uuid import UUID

from fastapi import APIRouter, Depends, Path, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field, StrictBool

from src.application.use_cases.role_management import RoleService
from src.domain.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from src.domain.ports.auth_service import AuthenticationError, AuthServicePort
from src.domain.ports.permission_service import PermissionServicePort
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.auth_context import get_published_auth_result
from src.interfaces.api.shared_models import DomainErrorResponse


# Request/Response Models
class LoginRequest(BaseModel):
    """登录请求模型

    Attributes:
        username: 用户名
        password: 密码
    """

    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1)


class TokenResponse(BaseModel):
    """Token 响应模型

    Attributes:
        access_token: 访问令牌
        refresh_token: 刷新令牌（可选）
        token_type: 令牌类型，默认 "bearer"
        expires_in: 过期时间（秒）
        user: 用户信息
    """

    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int
    user: "UserResponse"


class UserResponse(BaseModel):
    """用户信息响应模型

    Attributes:
        id: 用户 ID
        username: 用户名
        roles: 角色列表
    """

    id: str
    username: str
    roles: list[str]


class RefreshTokenRequest(BaseModel):
    """刷新 Token 请求模型

    Attributes:
        refresh_token: 刷新令牌
    """

    refresh_token: str


class LogoutRequest(BaseModel):
    """登出请求模型（可选请求体）

    Attributes:
        refresh_token: 可选的 refresh token——提交时随 access token 一并吊销；经请求体提交，
            长效凭证不进 URL 与访问日志
    """

    refresh_token: str | None = None


class CreateRoleRequest(BaseModel):
    """创建角色请求模型

    Attributes:
        name: 角色名称
        description: 角色描述
        permissions: 权限列表
        is_system_reserved: 兼容字段——服务端恒置 False（系统保留角色不可删除且该位不可撤销，不可经 API 创建）
    """

    name: str = Field(..., min_length=1, max_length=50)
    description: str = Field(default="", max_length=200)
    permissions: list[Annotated[str, Field(min_length=1, max_length=50)]] = Field(default_factory=list, max_length=100)
    is_system_reserved: StrictBool = False


class UpdateRoleRequest(BaseModel):
    """更新角色请求模型

    Attributes:
        name: 新名称（可选）
        description: 新描述（可选）
        permissions: 新权限列表（可选）
        is_active: 是否激活（可选）
    """

    name: str | None = Field(default=None, min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=200)
    permissions: list[Annotated[str, Field(min_length=1, max_length=50)]] | None = Field(default=None, max_length=100)
    is_active: StrictBool | None = None


class RoleResponse(BaseModel):
    """角色响应模型

    Attributes:
        id: 角色 ID
        name: 角色名称
        description: 角色描述
        permissions: 权限列表
        is_system_reserved: 是否为系统保留角色
        is_active: 是否激活
        created_at: 创建时间
        updated_at: 更新时间
    """

    id: str
    name: str
    description: str
    permissions: list[str]
    is_system_reserved: bool
    is_active: bool
    created_at: str | None = None
    updated_at: str | None = None


class AssignPermissionRequest(BaseModel):
    """分配权限请求模型

    Attributes:
        role_id: 角色 ID
        permissions: 权限列表
    """

    role_id: str
    permissions: list[Annotated[str, Field(min_length=1, max_length=50)]] = Field(max_length=100)


# OAuth2 scheme
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def get_current_user_dependency(
    auth_service: AuthServicePort,
) -> Callable:
    """创建 get_current_user 依赖工厂.

    Args:
        auth_service: 认证服务实例

    Returns:
        依赖函数
    """

    async def get_current_user(
        token: str | None = Depends(oauth2_scheme),
    ) -> TokenPayload:
        """获取当前认证用户（共享认证依赖——Story 91-1 单点收敛）.

        认证失败统一 raise AuthenticationError（EXCEPTION_205，统一异常体系），
        由 ExceptionHandlers 映射 401 + WWW-Authenticate: Bearer header。

        verify_token 契约兼容（双形态守卫）：
        - 真实契约：token 无效/过期/撤销 raise AuthenticationError → 透传
        - 替身/漂移形态：返回 None 或抛非领域异常 → 包装（不静默放行）

        Args:
            token: OAuth2 Bearer token

        Returns:
            TokenPayload 领域值对象

        Raises:
            AuthenticationError: 用户未认证 / token 无效或过期
        """
        if not token:
            raise AuthenticationError(message="Not authenticated")
        published = get_published_auth_result(token)
        if published is not None:
            return published
        try:
            payload = await auth_service.verify_token(token)
        except AuthenticationError:
            raise
        except Exception as exc:
            raise AuthenticationError(message="Invalid or expired token", cause=exc) from exc
        if payload is None:
            raise AuthenticationError(message="Invalid or expired token")
        return payload

    return get_current_user


_RoleIdPath = Annotated[str, Path(json_schema_extra={"format": "uuid"})]


def _parse_role_id(role_id: str) -> UUID:
    """把路径参数 ``role_id`` 解析为 UUID，非法形态转为 ``ValidationError(201)``（400）。

    Args:
        role_id: 路径参数原始字符串

    Returns:
        解析后的 UUID

    Raises:
        ValidationError: EXCEPTION_201——非 UUID 形态
    """
    try:
        return UUID(role_id)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValidationError(
            message="role_id 须为 UUID",
            context={"field": "role_id", "reason": f"invalid uuid: {role_id!r}"},
        ) from exc


def create_auth_router(
    auth_service: AuthServicePort,
    role_service: RoleService,
    permission_service: PermissionServicePort | None = None,
    get_current_user_override: Callable | None = None,
) -> APIRouter:
    """创建认证路由

    Args:
        auth_service: 认证服务
        role_service: 角色服务
        permission_service: 权限服务（可选，当前未使用）
        get_current_user_override: 可选的 get_current_user 依赖覆盖（用于测试）

    Returns:
        APIRouter
    """
    router = APIRouter(prefix="/api/v1")

    # Create get_current_user dependency with injected auth_service
    # Use override if provided (for testing), otherwise use real implementation
    get_current_user = get_current_user_override or get_current_user_dependency(auth_service)

    # Auth endpoints
    @router.post(
        "/auth/login",
        response_model=TokenResponse,
        responses={
            401: {"model": DomainErrorResponse, "description": "Invalid credentials"},
        },
        operation_id="login",
        tags=["authentication"],
    )
    async def login(request: LoginRequest) -> TokenResponse:
        """用户登录

        Args:
            request: 登录请求（username, password）

        Returns:
            Token 响应（access_token, refresh_token, token_type, expires_in, user）

        Raises:
            AuthenticationError: 无效凭证（由统一异常处理器映射为 401）
        """
        tokens = await auth_service.authenticate(
            request.username,
            request.password,
        )
        # Verify token to get user info
        payload = await auth_service.verify_token(tokens.access_token)
        return TokenResponse(
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            token_type="bearer",
            expires_in=86400,  # 24 hours
            user=UserResponse(
                id=str(payload.user_id),
                username=payload.username,
                roles=list(payload.roles),
            ),
        )

    @router.post(
        "/auth/refresh",
        response_model=TokenResponse,
        responses={
            401: {"model": DomainErrorResponse, "description": "Invalid refresh token"},
        },
        operation_id="refreshToken",
        tags=["authentication"],
    )
    async def refresh_token(request: RefreshTokenRequest) -> TokenResponse:
        """刷新访问令牌

        Args:
            request: 刷新令牌请求

        Returns:
            新的 Token 响应

        Raises:
            AuthenticationError: 刷新令牌无效（由统一异常处理器映射为 401）
        """
        access_token = await auth_service.refresh_token(request.refresh_token)
        payload = await auth_service.verify_token(access_token)
        return TokenResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=86400,
            user=UserResponse(
                id=str(payload.user_id),
                username=payload.username,
                roles=list(payload.roles),
            ),
        )

    @router.post(
        "/auth/logout",
        status_code=status.HTTP_204_NO_CONTENT,
        response_model=None,
        operation_id="logout",
        tags=["authentication"],
    )
    async def logout(
        request: LogoutRequest | None = None,
        token: str = Depends(oauth2_scheme),
    ) -> None:
        """用户登出——吊销当前 access token；请求体带 refresh token 时一并吊销

        Args:
            request: 登出请求（可选；refresh token 经请求体提交，不进 URL 与访问日志）
            token: 当前用户的 access token

        Returns:
            204 No Content
        """
        if token:
            await auth_service.logout(token, request.refresh_token if request else None)

    @router.get(
        "/auth/me",
        response_model=UserResponse,
        responses={
            401: {"model": DomainErrorResponse, "description": "Not authenticated"},
        },
        operation_id="getCurrentUser",
        tags=["authentication"],
    )
    async def get_me(current_user: TokenPayload = Depends(get_current_user)) -> UserResponse:
        """获取当前用户信息

        Args:
            current_user: 当前认证用户

        Returns:
            用户信息
        """
        return UserResponse(
            id=str(current_user.user_id),
            username=current_user.username,
            roles=list(current_user.roles),
        )

    # Role management endpoints
    @router.post(
        "/roles",
        response_model=RoleResponse,
        status_code=status.HTTP_201_CREATED,
        responses={
            409: {"model": DomainErrorResponse, "description": "Role already exists"},
        },
        operation_id="createRole",
        tags=["roles"],
    )
    async def create_role(
        request: CreateRoleRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> RoleResponse:
        """创建新角色

        Args:
            request: 创建角色请求
            current_user: 当前认证用户

        Returns:
            创建的角色

        Raises:
            PermissionDeniedError: 非 admin 角色
            RoleAlreadyExistsError: 角色名已存在（由统一异常处理器映射为 409）
        """
        if not current_user.has_any_role("admin"):
            raise PermissionDeniedError("Admin role required")

        role = await role_service.create_role(
            name=request.name,
            permissions=request.permissions,
            description=request.description,
            # 系统保留位不可由客户端声明——经 API 创建的角色恒为非保留（保留角色不可删除且该位不可撤销）
            is_system_reserved=False,
        )
        return RoleResponse(
            id=str(role.id) if role.id else "",
            name=role.name,
            description=role.description,
            permissions=list(role.permissions),
            is_system_reserved=role.is_system_reserved,
            is_active=role.is_active,
            created_at=role.created_at.isoformat() if role.created_at else None,
            updated_at=role.updated_at.isoformat() if role.updated_at else None,
        )

    @router.get(
        "/roles",
        response_model=list[RoleResponse],
        operation_id="listRoles",
        tags=["roles"],
    )
    async def list_roles(
        current_user: TokenPayload = Depends(get_current_user),
    ) -> list[RoleResponse]:
        """获取所有角色

        Args:
            current_user: 当前认证用户

        Returns:
            角色列表
        """
        roles = await role_service.list_roles()
        return [
            RoleResponse(
                id=str(role.id) if role.id else "",
                name=role.name,
                description=role.description,
                permissions=list(role.permissions),
                is_system_reserved=role.is_system_reserved,
                is_active=role.is_active,
                created_at=role.created_at.isoformat() if role.created_at else None,
                updated_at=role.updated_at.isoformat() if role.updated_at else None,
            )
            for role in roles
        ]

    @router.get(
        "/roles/{role_id}",
        response_model=RoleResponse,
        responses={
            404: {"model": DomainErrorResponse, "description": "Role not found"},
        },
        operation_id="getRole",
        tags=["roles"],
    )
    async def get_role(
        role_id: _RoleIdPath,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> RoleResponse:
        """获取角色详情

        Args:
            role_id: 角色 UUID
            current_user: 当前认证用户

        Returns:
            角色详情

        Raises:
            NotFoundError: 角色不存在
        """
        role = await role_service.get_role(_parse_role_id(role_id))
        if not role:
            raise NotFoundError(
                f"Role '{role_id}' not found",
                context={"role_id": role_id},
            )
        return RoleResponse(
            id=str(role.id) if role.id else "",
            name=role.name,
            description=role.description,
            permissions=list(role.permissions),
            is_system_reserved=role.is_system_reserved,
            is_active=role.is_active,
            created_at=role.created_at.isoformat() if role.created_at else None,
            updated_at=role.updated_at.isoformat() if role.updated_at else None,
        )

    @router.put(
        "/roles/{role_id}",
        response_model=RoleResponse,
        responses={
            404: {"model": DomainErrorResponse, "description": "Role not found"},
            409: {"model": DomainErrorResponse, "description": "Role name conflict"},
        },
        operation_id="updateRole",
        tags=["roles"],
    )
    async def update_role(
        role_id: _RoleIdPath,
        request: UpdateRoleRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> RoleResponse:
        """更新角色

        Args:
            role_id: 角色 UUID
            request: 更新角色请求
            current_user: 当前认证用户

        Returns:
            更新后的角色

        Raises:
            PermissionDeniedError: 非 admin 角色
            RoleNotFoundError: 角色不存在（由统一异常处理器映射为 404）
            RoleAlreadyExistsError: 角色名冲突（由统一异常处理器映射为 409）
        """
        if not current_user.has_any_role("admin"):
            raise PermissionDeniedError("Admin role required")
        role = await role_service.update_role(
            _parse_role_id(role_id),
            name=request.name,
            description=request.description,
            permissions=request.permissions,
            is_active=request.is_active,
        )
        return RoleResponse(
            id=str(role.id) if role.id else "",
            name=role.name,
            description=role.description,
            permissions=list(role.permissions),
            is_system_reserved=role.is_system_reserved,
            is_active=role.is_active,
            created_at=role.created_at.isoformat() if role.created_at else None,
            updated_at=role.updated_at.isoformat() if role.updated_at else None,
        )

    @router.delete(
        "/roles/{role_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        response_model=None,
        responses={
            404: {"model": DomainErrorResponse, "description": "Role not found"},
            409: {"model": DomainErrorResponse, "description": "角色存在关联用户，无法删除"},
            422: {"model": DomainErrorResponse, "description": "系统保留角色不可删除"},
        },
        operation_id="deleteRole",
        tags=["roles"],
    )
    async def delete_role(
        role_id: _RoleIdPath,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> None:
        """删除角色（软删除）

        Args:
            role_id: 角色 UUID
            current_user: 当前认证用户

        Raises:
            PermissionDeniedError: 非 admin 角色
            RoleNotFoundError: 角色不存在（由统一异常处理器映射为 404）
            CannotDeleteSystemRoleError: 系统保留角色（由统一异常处理器映射为 422）
            CannotDeleteRoleWithUsersError: 角色关联用户（由统一异常处理器映射为 409）
        """
        if not current_user.has_any_role("admin"):
            raise PermissionDeniedError("Admin role required")
        await role_service.delete_role(_parse_role_id(role_id))

    # Permission endpoints
    @router.post(
        "/roles/{role_id}/permissions",
        response_model=RoleResponse,
        responses={
            404: {"model": DomainErrorResponse, "description": "Role not found"},
        },
        operation_id="assignRolePermissions",
        tags=["roles"],
    )
    async def assign_permissions(
        role_id: _RoleIdPath,
        request: AssignPermissionRequest,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> RoleResponse:
        """为角色分配权限

        Args:
            role_id: 角色 UUID
            request: 权限分配请求
            current_user: 当前认证用户

        Returns:
            更新后的角色

        Raises:
            PermissionDeniedError: 非 admin 角色
            NotFoundError: 角色不存在
        """
        if not current_user.has_any_role("admin"):
            raise PermissionDeniedError("Admin role required")
        role = await role_service.get_role(_parse_role_id(role_id))
        if not role:
            raise NotFoundError(
                f"Role '{role_id}' not found",
                context={"role_id": role_id},
            )

        # Add new permissions
        current_perms = list(role.permissions)
        for perm in request.permissions:
            if perm not in current_perms:
                current_perms.append(perm)

        updated_role = await role_service.update_role(
            _parse_role_id(role_id),
            permissions=current_perms,
        )
        return RoleResponse(
            id=str(updated_role.id) if updated_role.id else "",
            name=updated_role.name,
            description=updated_role.description,
            permissions=list(updated_role.permissions),
            is_system_reserved=updated_role.is_system_reserved,
            is_active=updated_role.is_active,
            created_at=updated_role.created_at.isoformat() if updated_role.created_at else None,
            updated_at=updated_role.updated_at.isoformat() if updated_role.updated_at else None,
        )

    @router.delete(
        "/roles/{role_id}/permissions/{permission}",
        response_model=RoleResponse,
        responses={
            404: {"model": DomainErrorResponse, "description": "Role not found"},
        },
        operation_id="revokeRolePermission",
        tags=["roles"],
    )
    async def revoke_permission(
        role_id: _RoleIdPath,
        permission: str,
        current_user: TokenPayload = Depends(get_current_user),
    ) -> RoleResponse:
        """撤销角色的指定权限

        Args:
            role_id: 角色 UUID
            permission: 权限字符串（如 "document:read"）
            current_user: 当前认证用户

        Returns:
            更新后的角色

        Raises:
            PermissionDeniedError: 非 admin 角色
            NotFoundError: 角色不存在
        """
        if not current_user.has_any_role("admin"):
            raise PermissionDeniedError("Admin role required")
        role = await role_service.get_role(_parse_role_id(role_id))
        if not role:
            raise NotFoundError(
                f"Role '{role_id}' not found",
                context={"role_id": role_id},
            )

        # Remove permission
        current_perms = [p for p in role.permissions if p != permission]

        updated_role = await role_service.update_role(
            _parse_role_id(role_id),
            permissions=current_perms,
        )
        return RoleResponse(
            id=str(updated_role.id) if updated_role.id else "",
            name=updated_role.name,
            description=updated_role.description,
            permissions=list(updated_role.permissions),
            is_system_reserved=updated_role.is_system_reserved,
            is_active=updated_role.is_active,
            created_at=updated_role.created_at.isoformat() if updated_role.created_at else None,
            updated_at=updated_role.updated_at.isoformat() if updated_role.updated_at else None,
        )

    return router
