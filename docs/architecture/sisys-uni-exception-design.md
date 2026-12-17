# 统一异常处理设计方案

**状态：** 已实现
**创建日期：** 2026-05-10
**最后修订日期：** 2026-09-24
**作者：** Agimtech
**评审状态：** 已评审

---

## 1. 现状分析

### 1.1 迁移前问题（已解决）

| 问题 | 描述 | 影响 |
|------|------|------|
| **散落定义** | 异常类散布在 domain/ports、application/use_cases、infrastructure/storage 等15+个文件中 | 难以维护、重复定义 |
| **无层次结构** | 所有异常继承自 Exception，缺少分类体系 | 无法按类型统一处理 |
| **重复定义** | `PermissionDeniedError`、`ComplianceLockError` 在多处重复定义 | 混淆与不一致 |
| **映射缺失** | 基础设施层 SDK 错误（如 S3Error）无统一映射机制 | 错误信息不友好 |
| **无追踪机制** | 异常不含错误码、上下文、追踪ID | 排查困难 |
| **日志不规范** | catch-and-log 模式各异，错误级别不统一 | 日志分析困难 |
| **API 转换重复** | 每个 API 端点重复编写 try/except HTTP 转换 | 代码冗余 |

### 1.2 迁移后残留问题（已解决）

| 问题 | 描述 | 影响范围 | 状态 |
|------|------|----------|------|
| **双重处理模式** | `auth.py` 等 5 个接口文件仍手动 `raise HTTPException`，绕过统一 `ExceptionHandlers` | 丢失错误码/上下文/结构化日志 | ✅ 已修复（仅 OAuth2 WWW-Authenticate 合法保留） |
| **重复 ErrorResponse 模型** | 5 个文件各自定义 `ErrorResponse(BaseModel)`，未合并到共享模块 | API 响应格式不一致 | ✅ 已合并到 `shared_models.py` |
| **越界异常** | `TransferNotFoundError`、`TransferNotApprovedError` 继承 Python 内置 `Exception` 而非领域 `BaseException` | 绕过集中处理器，仅被兜底捕获返回 500 | ✅ 已迁移到 `transfer_exceptions.py` |
| **错误码碰撞** | EXCEPTION_301 被 6 个类共享，EXCEPTION_302/303 各被 2 个类共享 | 违反唯一编码原则，监控告警无法精确定位 | ✅ 已全部分配独立编码 |
| **指标集成缺口** | `ExceptionMetricsPort` 已定义但未集成到 `ExceptionHandlers`；composition_root 注册路径错误 | 异常指标采集不可用 | ✅ 已集成并修复注册路径 |
| **ValueError 语义模糊** | 全系统 186 处 `raise ValueError` 与领域异常体系并存，语义模糊、错误码丢失 | 监控告警粗粒度、调用方无法精确处理 | ✅ 已全量迁移为领域异常（详见 `sisys-value-error-refactor.md`） |

### 1.3 异常分布

#### 迁移后集中管理结构

```
src/domain/exceptions/              # 统一管理（12 个模块）
├── __init__.py                     # 统一导出（42 个符号）
├── base_exceptions.py              # BaseException 根类
├── system_exceptions.py            # SystemException + 4 个具体类
├── business_exceptions.py          # BusinessException + 8 个具体类
├── external_exceptions.py          # ExternalException + 4 个具体类
├── service_exceptions.py           # AuditError, PasswordValidationError, ComplianceLockError
│                                   # + 5 个安全服务异常（层次违规，见 §3.7）
│                                   # 注：后 5 个类仅通过模块直接导入可用，未包含在包级 __init__.py 重导出中
├── storage_exceptions.py           # 6 个存储相关异常
├── role_exceptions.py              # 4 个角色管理异常
├── sandbox_exceptions.py           # 4 个沙箱异常
├── embedding_exceptions.py         # 3 个嵌入服务异常（306-308）
├── permission_exceptions.py        # InsufficientTokenError
└── event_exceptions.py             # VersionError
```

#### 残留散落位置（已清理）

```
# 已纳入领域异常体系（Phase 4 + ValueError 迁移完成）：
# - TransferNotFoundError/TransferNotApprovedError → src/domain/exceptions/transfer_exceptions.py
# - permission_middleware.py → 仅 OAuth2 WWW-Authenticate 合法保留（4 处）
# - ValueError → 领域异常全量迁移（186 处，116 文件变更）
#   详见 sisys-value-error-refactor.md
```

### 1.4 违反的架构原则

- **单一职责原则**：异常定义应集中管理
- **开闭原则**：新增异常类型应扩展而非修改现有代码
- **依赖倒置**：领域层异常应与具体实现无关

---

## 2. 业界最佳实践对标

### 2.1 主流框架异常体系

| 框架 | 异常基类 | 层次结构 | 特点 |
|------|---------|---------|------|
| **Java Spring** | RuntimeException → BusinessException | 三层分类（业务/系统/基础设施） | 统一异常处理器 + @ExceptionHandler |
| **Python Django** | DjangoException → ValidationError | 散射状 | 中间件统一处理 |
| **Go** | error 接口 + errors.New() | 轻量，无层级 | 错误包装 + 错误链 |
| **Rust** | std::error::Error trait | 轻量接口 | 错误枚举 + 错误链 |
| **C# .NET** | Exception → ApplicationException | 二叉分类（系统/应用） | 全局异常过滤器 |

### 2.2 推荐模式：分层异常体系

```
BaseException (抽象根)
├── SystemException (系统级)
│   ├── ConfigurationError
│   ├── NetworkError
│   └── StorageError
├── BusinessException (业务级)
│   ├── ValidationError
│   ├── NotFoundError
│   └── ConflictError
└── ExternalException (外部服务)
    ├── ThirdPartyError
    └── TimeoutError
```

### 2.3 关键设计要点

1. **错误码体系**：每类异常分配唯一错误码，便于追踪
2. **错误链**：保留原始异常信息，支持 cause 追溯
3. **上下文携带**：异常含请求ID、会话ID等调试信息
4. **统一日志格式**：结构化日志，便于分析
5. **HTTP 映射表**：异常类型 → HTTP 状态码自动映射
6. **二级编码**：领域+原因双层分类（参考 Google `domain+reason`、Stripe `type+code`），已应用于嵌入服务异常（306-308）

---

## 3. 设计方案

### 3.1 异常层次结构

```python
# src/domain/exceptions/base_exceptions.py

class BaseException(Exception):  # noqa: N818
    """异常层次结构根类.

    此基类定义在领域层（src/domain/exceptions/），仅使用 Python 标准库。
    HTTP 状态码等 Web 层关注点不在此定义，由接口层异常处理器负责映射。
    """

    code: str = "EXCEPTION_000"
    message: str = "Unknown error"
    cause: Exception | None = None
    context: dict = {}

    def __init__(
        self,
        message: str | None = None,
        cause: Exception | None = None,
        context: dict | None = None,
    ) -> None:
        self.message = message or self.__class__.message
        self.cause = cause
        self.context = context or {}
        super().__init__(self.message)

    def to_dict(self) -> dict:
        """转换为字典格式，便于序列化和日志记录."""
        result = {
            "code": self.code,
            "message": self.message,
            "context": self.context,
        }
        if self.cause:
            # 领域异常 cause 递归序列化，保留完整错误链
            if isinstance(self.cause, BaseException):
                result["cause"] = self.cause.to_dict()
            else:
                result["cause"] = {
                    "type": type(self.cause).__name__,
                    "message": str(self.cause),
                }
        return result


# === 系统级异常（System）===
class SystemException(BaseException):
    """系统级异常，基础设施故障."""
    code = "EXCEPTION_1XX"


class ConfigurationError(SystemException):
    """配置错误."""
    code = "EXCEPTION_101"
    message = "Configuration error"


class NetworkError(SystemException):
    """网络故障."""
    code = "EXCEPTION_102"
    message = "Network error"


class StorageError(SystemException):
    """存储服务故障."""
    code = "EXCEPTION_103"
    message = "Storage error"


class MessageBusError(SystemException):
    """消息总线故障."""
    code = "EXCEPTION_104"
    message = "Message bus error"


# === 业务级异常（Business）===
class BusinessException(BaseException):
    """业务级异常，业务规则违反."""
    code = "EXCEPTION_2XX"


class ValidationError(BusinessException):
    """验证失败."""
    code = "EXCEPTION_201"
    message = "Validation error"


class NotFoundError(BusinessException):
    """资源不存在."""
    code = "EXCEPTION_202"
    message = "Resource not found"


class ConflictError(BusinessException):
    """资源冲突（版本冲突、状态冲突等）."""
    code = "EXCEPTION_203"
    message = "Resource conflict"


class PermissionDeniedError(BusinessException):
    """权限不足."""
    code = "EXCEPTION_204"
    message = "Permission denied"


class AuthenticationError(BusinessException):
    """认证失败."""
    code = "EXCEPTION_205"
    message = "Authentication failed"


class InvalidStateError(BusinessException):
    """无效状态."""
    code = "EXCEPTION_206"
    message = "Invalid state"


class InvalidStateTransitionError(InvalidStateError):
    """状态转换异常（保留 from_status/to_status 接口）.

    用于 Outbox 等状态机的状态转换验证。
    """
    code = "EXCEPTION_208"
    def __init__(
        self,
        from_status: str,
        to_status: str,
        message: str | None = None,
    ) -> None:
        self.from_status = from_status
        self.to_status = to_status
        super().__init__(message or f"Invalid transition from {from_status} to {to_status}")


class BusinessRuleViolationError(BusinessException):
    """业务规则违反."""
    code = "EXCEPTION_207"
    message = "Business rule violation"


# === 外部服务异常（External）===
class ExternalException(BaseException):
    """外部服务异常."""
    code = "EXCEPTION_3XX"


class ThirdPartyError(ExternalException):
    """第三方服务错误."""
    code = "EXCEPTION_301"
    message = "Third party service error"


class TimeoutError(ExternalException):
    """外部服务超时."""
    code = "EXCEPTION_302"
    message = "External service timeout"


class ServiceUnavailableError(ExternalException):
    """外部服务不可用."""
    code = "EXCEPTION_303"
    message = "Service unavailable"


class UnknownError(ExternalException):
    """未知错误（未预期异常兜底）."""
    code = "EXCEPTION_999"
    message = "Unknown error"
```

#### 完整异常层次图

```
BaseException (EXCEPTION_000) — 抽象根，领域层
├── SystemException (EXCEPTION_1XX) — 系统级/基础设施故障
│   ├── ConfigurationError (101)
│   ├── NetworkError (102)
│   │   └── [storage] MinIOConnectionError (102)
│   ├── StorageError (103)
│   ├── MessageBusError (104)
│   └── [service] AuditError (105)
│       └── [service] IntrusionDetectionError (301) ⚠️ 编码违规
│       └── [service] DataIntegrityError (302) ⚠️ 编码违规
│       └── [service] BackupError (303) ⚠️ 编码违规
│       └── [service] EncryptionError (304) ⚠️ 编码违规
│       └── [service] ContainerSecurityError (305) ⚠️ 编码违规
├── BusinessException (EXCEPTION_2XX) — 业务规则违反
│   ├── ValidationError (201)
│   │   └── [service] PasswordValidationError (201)
│   │   └── [storage] BucketNameValidationError (201)
│   │   └── [entity] EntityValidationError (242) ← 实体不变量验证
│   ├── NotFoundError (202)
│   │   └── [storage] MemoryNotFoundError (202)
│   │   └── [storage] BucketNotFoundError (202)
│   │   └── [role] RoleNotFoundError (202)
│   ├── ConflictError (203)
│   │   └── [storage] MemoryVersionConflictError (203)
│   │   └── [role] RoleAlreadyExistsError (203)
│   │   └── [role] CannotDeleteRoleWithUsersError (203)
│   │   └── [event] VersionError (203)
│   ├── PermissionDeniedError (204)
│   │   └── [storage] MemoryAccessDeniedError (204)
│   │   └── [permission] InsufficientTokenError (204)
│   ├── AuthenticationError (205)
│   ├── InvalidStateError (206)
│   │   └── [service] ComplianceLockError (206)
│   │   └── InvalidStateTransitionError (208)
│   │       └── [entity] EntityStateTransitionError (243) ← 实体状态转换守卫
│   └── BusinessRuleViolationError (207)
│       └── [role] CannotDeleteSystemRoleError (207)
│       └── [entity] EntityBusinessRuleError (244) ← 实体跨字段业务约束
└── ExternalException (EXCEPTION_3XX) — 外部服务错误
    ├── ThirdPartyError (301)
    │   └── [embedding] EmbeddingAPIError (306)
    │   └── [embedding] EmbeddingResponseError (307)
    ├── [embedding] EmbeddingModelError (308) — 直接继承 ExternalException
    ├── TimeoutError (302)
    ├── ServiceUnavailableError (303)
    ├── [sandbox] SandboxError (309)
    │   ├── ContainerStartError (310)
    │   ├── ExecutionError (311)
    │   └── ContainerStopError (312)
    └── UnknownError (999)
```

> **⚠️ 错误码碰撞与层次违规（已知问题）**
>
> 以下编码违反了"每类异常唯一编码"原则，需在后续迭代中解决：
>
> | 编码 | 碰撞类 | 根因 |
> |------|--------|------|
> | EXCEPTION_301 | ThirdPartyError, EmbeddingAPIError, EmbeddingResponseError, IntrusionDetectionError | IntrusionDetectionError 层次违规 |
> | EXCEPTION_302 | TimeoutError, DataIntegrityError | DataIntegrityError 层次违规 |
> | EXCEPTION_303 | ServiceUnavailableError, BackupError | BackupError 层次违规 |
> | EXCEPTION_304 | EncryptionError | 层次违规：继承 SystemException 但使用 3XX 编码 |
> | EXCEPTION_305 | ContainerSecurityError | 层次违规：继承 SystemException 但使用 3XX 编码 |
>
> **已解决**：沙箱异常已分配独立编码 309-312（✅）。
>
> **待解决**：安全服务异常（IntrusionDetectionError~ContainerSecurityError 5 个类）重新编码为 106-110，匹配其 SystemException 父类所属的 1XX 范围。

### 3.2 实际实现：模块化异常结构

`legacy.py` 已废弃，异常按职责拆分为独立模块：

```
src/domain/exceptions/
├── __init__.py              # 统一导出（42 个符号）
├── base_exceptions.py       # BaseException, SystemException, BusinessException, ExternalException
├── system_exceptions.py     # ConfigurationError, NetworkError, StorageError, MessageBusError
├── business_exceptions.py   # ValidationError, NotFoundError, ConflictError, PermissionDeniedError, ...
│                            # + EntityValidationError(242), EntityStateTransitionError(243), EntityBusinessRuleError(244)
├── external_exceptions.py   # ThirdPartyError, TimeoutError, ServiceUnavailableError, UnknownError
├── service_exceptions.py    # AuditError(105), PasswordValidationError(201), ComplianceLockError(206)
│                            # + IntrusionDetectionError(301)⚠️, DataIntegrityError(302)⚠️,
│                            #   BackupError(303)⚠️, EncryptionError(304)⚠️, ContainerSecurityError(305)⚠️
│                            # 注：后 5 个类需通过模块直接导入（from .service_exceptions import ...）
├── storage_exceptions.py    # MemoryVersionConflictError, MemoryNotFoundError, BucketNotFoundError, ...
├── role_exceptions.py       # RoleAlreadyExistsError, RoleNotFoundError, ...
├── sandbox_exceptions.py    # SandboxError, ContainerStartError, ExecutionError, ContainerStopError
├── embedding_exceptions.py  # EmbeddingAPIError(306), EmbeddingResponseError(307), EmbeddingModelError(308)
├── permission_exceptions.py # InsufficientTokenError
└── event_exceptions.py      # VersionError
```

统一导出（`from src.domain.exceptions import *`，共 42 个符号）：
- 抽象根类：`BaseException`
- 系统级：`SystemException`, `ConfigurationError`, `NetworkError`, `StorageError`, `MessageBusError`
- 业务级：`BusinessException`, `ValidationError`, `NotFoundError`, `ConflictError`, `PermissionDeniedError`, `AuthenticationError`, `InvalidStateError`, `InvalidStateTransitionError`, `BusinessRuleViolationError`, `EntityValidationError`, `EntityStateTransitionError`, `EntityBusinessRuleError`
- 外部服务：`ExternalException`, `ThirdPartyError`, `TimeoutError`, `ServiceUnavailableError`, `UnknownError`
- 服务异常：`AuditError`, `PasswordValidationError`, `ComplianceLockError`
- 存储异常：`MemoryVersionConflictError`, `MemoryNotFoundError`, `BucketNotFoundError`, `MinIOConnectionError`, `BucketNameValidationError`, `MemoryAccessDeniedError`
- 角色异常：`RoleAlreadyExistsError`, `RoleNotFoundError`, `CannotDeleteSystemRoleError`, `CannotDeleteRoleWithUsersError`
- Sandbox异常：`SandboxError`, `ContainerStartError`, `ExecutionError`, `ContainerStopError`
- 嵌入服务异常：`EmbeddingAPIError`, `EmbeddingResponseError`, `EmbeddingModelError`
- 权限异常：`InsufficientTokenError`
- 事件异常：`VersionError`

### 3.3 统一异常处理器

```python
# src/interfaces/api/exception_handlers.py

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError as PydanticValidationError

from src.domain.exceptions import (
    BaseException,
    SystemException,
    BusinessException,
    ExternalException,
    NotFoundError,
    PermissionDeniedError,
    AuthenticationError,
    ConflictError,
    ValidationError,
    InvalidStateError,
    InvalidStateTransitionError,
    BusinessRuleViolationError,
    ThirdPartyError,
    TimeoutError,
    ServiceUnavailableError,
    NetworkError,
    StorageError,
    MessageBusError,
    ConfigurationError,
    SandboxError,
    UnknownError,
)

# 异常类型 → HTTP 状态码映射表（唯一真相源）
# 未显式映射的异常通过 MRO 回退到基类默认值：
#   - EmbeddingAPIError/EmbeddingResponseError → ThirdPartyError → 502
#   - EmbeddingModelError → ExternalException → 502
#   - IntrusionDetectionError~ContainerSecurityError → SystemException → 500
#   - InsufficientTokenError → PermissionDeniedError → 403
#   - VersionError → ConflictError → 409
EXCEPTION_HTTP_MAP: dict[type[BaseException], int] = {
    # 三层基类
    SystemException: status.HTTP_500_INTERNAL_SERVER_ERROR,
    BusinessException: status.HTTP_400_BAD_REQUEST,
    ExternalException: status.HTTP_502_BAD_GATEWAY,
    # 具体异常精确覆盖
    NotFoundError: status.HTTP_404_NOT_FOUND,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    ConflictError: status.HTTP_409_CONFLICT,
    ValidationError: status.HTTP_400_BAD_REQUEST,
    InvalidStateError: status.HTTP_409_CONFLICT,
    InvalidStateTransitionError: status.HTTP_409_CONFLICT,
    BusinessRuleViolationError: status.HTTP_422_UNPROCESSABLE_ENTITY,
    ThirdPartyError: status.HTTP_502_BAD_GATEWAY,
    NetworkError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    StorageError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    MessageBusError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    ConfigurationError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    SandboxError: status.HTTP_502_BAD_GATEWAY,
    TimeoutError: status.HTTP_504_GATEWAY_TIMEOUT,
    ServiceUnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    SAPProtocolVersionError: status.HTTP_400_BAD_REQUEST,  # 463 — Story 7-6，SAP 协议版本不兼容（对端版本是调用方可处理结果，395/502 同口径）
    UnknownError: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


def _get_http_status(exc: BaseException) -> int:
    """获取异常对应的HTTP状态码，优先使用具体异常映射."""
    # 精确匹配优先
    for exc_type, http_status in EXCEPTION_HTTP_MAP.items():
        if type(exc) is exc_type:
            return http_status
    # MRO 匹配回退
    for exc_type, http_status in EXCEPTION_HTTP_MAP.items():
        if isinstance(exc, exc_type):
            return http_status
    return status.HTTP_500_INTERNAL_SERVER_ERROR


class ExceptionHandlers:
    """统一异常处理器注册."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app
        self._register_handlers()

    def _register_handlers(self) -> None:
        """注册全局异常处理器.

        注意：BaseException（领域根类）须在 Exception 之前注册。
        Starlette 对更具体的异常类型优先匹配：当领域异常抛出时
        BaseException handler 先于 Exception handler 命中。
        """
        self._app.add_exception_handler(RequestValidationError, self._handle_validation_error)
        self._app.add_exception_handler(PydanticValidationError, self._handle_pydantic_error)
        self._app.add_exception_handler(BaseException, self._handle_exception)
        self._app.add_exception_handler(Exception, self._handle_unexpected_error)

    async def _handle_exception(
        self, request: Request, exc: Exception
    ) -> JSONResponse:
        """处理领域基类异常，自动映射到 HTTP 状态码.

        Starlette add_exception_handler 要求 handler 参数类型为 Exception 或其父类，
        因此参数使用 Exception，内部通过 isinstance 分流到领域 BaseException。
        """
        if not isinstance(exc, BaseException):
            return await self._handle_unexpected_error(request, exc)
        request_id = getattr(request.state, "request_id", None) or "unknown"

        # 特殊处理：AuthenticationError 的 locked 状态
        if isinstance(exc, AuthenticationError):
            context = getattr(exc, 'context', {}) or {}
            if context.get("locked"):
                return JSONResponse(
                    status_code=status.HTTP_423_LOCKED,
                    content={
                        "error": {
                            "code": getattr(exc, 'code', "EXCEPTION_205") or "EXCEPTION_205",
                            "message": "Account is locked",
                            "context": context,
                        },
                        "request_id": request_id,
                    },
                    headers={"X-Error-Code": getattr(exc, 'code', "EXCEPTION_205") or "EXCEPTION_205"},
                )

        try:
            error_dict = exc.to_dict()
        except Exception:
            # to_dict() 失败时的降级处理
            error_dict = {
                "code": getattr(exc, 'code', None) or "EXCEPTION_999",
                "message": str(exc)[:500],
                "context": getattr(exc, 'context', None) or {},
            }
            cause = getattr(exc, 'cause', None)
            if cause:
                error_dict["cause"] = {
                    "type": type(cause).__name__,
                    "message": str(cause),
                }

        content = {
            "error": error_dict,
            "request_id": request_id,
        }

        return JSONResponse(
            status_code=_get_http_status(exc),
            content=content,
            headers={"X-Error-Code": str(getattr(exc, 'code', "EXCEPTION_999") or "EXCEPTION_999")},
        )

    async def _handle_validation_error(
        self, request: Request, exc: Exception
    ) -> JSONResponse:
        """处理请求验证错误."""
        if not isinstance(exc, RequestValidationError):
            raise TypeError(f"Expected RequestValidationError, got {type(exc).__name__}")
        request_id = getattr(request.state, "request_id", None) or "unknown"

        errors = []
        for error in exc.errors():
            errors.append({
                "field": ".".join(str(loc) for loc in error["loc"]),
                "message": error["msg"],
                "type": error["type"],
            })

        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": {
                    "code": "EXCEPTION_201",
                    "message": "Validation error",
                    "context": {"validation_errors": errors},
                },
                "request_id": request_id,
            },
            headers={"X-Error-Code": "EXCEPTION_201"},
        )

    async def _handle_pydantic_error(
        self, request: Request, exc: Exception
    ) -> JSONResponse:
        """处理 Pydantic 验证错误."""
        if not isinstance(exc, PydanticValidationError):
            raise TypeError(f"Expected PydanticValidationError, got {type(exc).__name__}")
        request_id = getattr(request.state, "request_id", None) or "unknown"
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "EXCEPTION_201",
                    "message": "Data validation error",
                    "context": {"errors": exc.errors()},
                },
                "request_id": request_id,
            },
        )

    async def _handle_unexpected_error(
        self, request: Request, exc: Exception
    ) -> JSONResponse:
        """处理未预期异常."""
        logger.exception("Unexpected error: %s", exc)

        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "EXCEPTION_999",
                    "message": "Internal server error",
                },
            },
            headers={"X-Error-Code": "EXCEPTION_999"},
        )


def register_exception_handlers(app: FastAPI) -> None:
    """注册异常处理器到 FastAPI 应用.

    实例被 app 引用链持有，无需保留返回值。
    用法：register_exception_handlers(app)  # 初始化时调用一次
    """
    ExceptionHandlers(app)
```

#### 3.3.1 双重处理模式（已知偏差）

尽管集中式 `ExceptionHandlers` 已注册，以下接口文件仍手动捕获领域异常并 re-raise 为 `HTTPException`：

| 文件 | 手动 HTTPException 数 | 模式 |
|------|----------------------|------|
| `src/interfaces/api/auth.py` | ~17 处 | 捕获 AuthenticationError、RoleAlreadyExistsError 等后 raise HTTPException |
| `src/interfaces/api/document_upload.py` | ~12 处 | 上传状态验证、文件检查直接 HTTPException |
| `src/interfaces/api/crawler.py` | ~4 处 | 服务通信错误直接 HTTPException |
| `src/interfaces/api/audit.py` | ~5 处 | 审计操作错误直接 HTTPException |
| `src/interfaces/api/equilibrium_security.py` | ~1 处 | 认证检查直接 HTTPException |
| `src/infrastructure/security/permission_middleware.py` | ~11 处 | 所有认证/权限失败使用 raw HTTPException |

**影响**：
- 错误码（`code`）丢失 — API 响应无法携带 `EXCEPTION_XXX` 编码
- 上下文（`context`）丢失 — 无法传递 request_id、操作详情等调试信息
- 结构化日志跳过 — `ExceptionHandlers` 的日志流程不触发
- 响应格式不一致 — 手动 HTTPException 使用 `{"detail": "..."}` 而非标准 `{"error": {...}, "request_id": "..."}` 格式

**修复建议**：见 §3.8 决策指南。`auth.py` 中的 OAuth2 Bearer token 提取属于可接受的例外（需要 `WWW-Authenticate` header），其余均应迁移到集中处理器。

#### 3.3.2 完整编码分配表

| 编码 | 类名 | 继承 | HTTP |
|------|------|------|------|
| EXCEPTION_000 | BaseException | Exception | 500 |
| EXCEPTION_1XX | SystemException | BaseException | 500 |
| EXCEPTION_101 | ConfigurationError | SystemException | 500 |
| EXCEPTION_102 | NetworkError | SystemException | 500 |
| EXCEPTION_103 | StorageError | SystemException | 500 |
| EXCEPTION_104 | MessageBusError | SystemException | 500 |
| EXCEPTION_105 | AuditError | SystemException | 500 |
| EXCEPTION_106 | MinIOConnectionError | NetworkError | 500 |
| EXCEPTION_2XX | BusinessException | BaseException | 400 |
| EXCEPTION_201 | ValidationError | BusinessException | 400 |
| EXCEPTION_202 | NotFoundError | BusinessException | 404 |
| EXCEPTION_203 | ConflictError | BusinessException | 409 |
| EXCEPTION_204 | PermissionDeniedError | BusinessException | 403 |
| EXCEPTION_205 | AuthenticationError | BusinessException | 401 |
| EXCEPTION_206 | InvalidStateError | BusinessException | 409 |
| EXCEPTION_207 | BusinessRuleViolationError | BusinessException | 422 |
| EXCEPTION_208 | InvalidStateTransitionError | InvalidStateError | 409 |
| EXCEPTION_211 | MemoryNotFoundError | NotFoundError | 404 |
| EXCEPTION_212 | BucketNotFoundError | NotFoundError | 404 |
| EXCEPTION_213 | MemoryVersionConflictError | ConflictError | 409 |
| EXCEPTION_214 | BucketNameValidationError | ValidationError | 400 |
| EXCEPTION_215 | MemoryAccessDeniedError | PermissionDeniedError | 403 |
| EXCEPTION_221 | RoleNotFoundError | NotFoundError | 404 |
| EXCEPTION_222 | RoleAlreadyExistsError | ConflictError | 409 |
| EXCEPTION_223 | CannotDeleteRoleWithUsersError | ConflictError | 409 |
| EXCEPTION_224 | CannotDeleteSystemRoleError | BusinessRuleViolationError | 422 |
| EXCEPTION_231 | PasswordValidationError | ValidationError | 400 |
| EXCEPTION_232 | ComplianceLockError | InvalidStateError | 409 |
| EXCEPTION_241 | InsufficientTokenError | PermissionDeniedError | 403 |
| EXCEPTION_242 | EntityValidationError | ValidationError | 400 |
| EXCEPTION_243 | EntityStateTransitionError | InvalidStateTransitionError | 409 |
| EXCEPTION_244 | EntityBusinessRuleError | BusinessRuleViolationError | 422 |
| EXCEPTION_251 | VersionError | ConflictError | 409 |
| EXCEPTION_261 | TransferNotFoundError | NotFoundError | 404 |
| EXCEPTION_262 | TransferNotApprovedError | InvalidStateError | 409 |
| EXCEPTION_3XX | ExternalException | BaseException | 502 |
| EXCEPTION_301 | ThirdPartyError | ExternalException | 502 |
| EXCEPTION_302 | TimeoutError | ExternalException | 504 |
| EXCEPTION_303 | ServiceUnavailableError | ExternalException | 503 |
| EXCEPTION_306 | EmbeddingAPIError | ThirdPartyError | 502 |
| EXCEPTION_307 | EmbeddingResponseError | ThirdPartyError | 502 |
| EXCEPTION_308 | EmbeddingModelError | ExternalException | 502 |
| EXCEPTION_309 | SandboxError | ExternalException | 502 |
| EXCEPTION_310 | ContainerStartError | SandboxError | 502 |
| EXCEPTION_311 | ExecutionError | SandboxError | 502 |
| EXCEPTION_312 | ContainerStopError | SandboxError | 502 |
| EXCEPTION_380 | ToolNotFoundError | NotFoundError | 404 |（Story 4.1，工具元数据查询）|
| EXCEPTION_381 | ToolAlreadyExistsError | ConflictError | 409 |（Story 4.1，工具重复注册）|
| EXCEPTION_382 | ToolExecutionFailedError | BusinessException | 500 |（Story 4.1a，五阶段任一阶段失败）|
| EXCEPTION_383 | ToolExecutionRetryExhaustedError | BusinessException | 502 |（Story 4.1a，重试 3 次耗尽）|
| EXCEPTION_384 | （保留未占用）| — | — |（保留给未来 tool 子域扩展）|
| EXCEPTION_385 | ToolExecutionTimeoutError | BusinessException | 504 |（Story 4.1a，超过 max_total_duration_sec）|
| EXCEPTION_386 | EvidenceValidationFailedError | ValidationError | 400 |（Story 4.1a，证据包完整性校验失败）|
| EXCEPTION_387 | SkillNotFoundError | NotFoundError | 404 |（Story 4.1a，Skill slug 查不到对应 SKILL.md）|
| EXCEPTION_388 | SkillLoadError | BusinessException | 500 |（Story 4.1a，SKILL.md IO/YAML 解析失败）|
| EXCEPTION_389 | ToolResultValidationError | ValidationError | 400 |（Story 4.1a，ToolResult.status=invalid 上下文）|
| EXCEPTION_390 | ToolChainCycleDetectedError | BusinessException | 422 |（Story 4.2，ToolChain DAG 检测到环）|
| EXCEPTION_391 | ToolChainDuplicateNodeError | BusinessException | 422 |（Story 4.2，ToolChain DAG 重复节点）|
| EXCEPTION_392 | ToolChainNodeNotFoundError | NotFoundError | 404 |（Story 4.2，ToolChain DAG 节点不存在）|
| EXCEPTION_393 | ToolChainExecutionFailedError | BusinessException | 500 |（Story 4.2，ToolChain DAG 执行失败；context 扩展键（error_signature/enhanced_retry_count，4.7）——INFEASIBLE 触发 FAIL_FAST 中断时携带失败签名与尝试次数）|
| EXCEPTION_394 | ToolChainNotFoundError | NotFoundError | 404 |（Story 4.2，ToolChain 聚合根不存在）|
| EXCEPTION_395 | ToolInputSchemaValidationError | ValidationError | 400 |（Story 4.3，Tool.arguments 违反 Tool.input_schema）|
| EXCEPTION_396 | ToolOutputSchemaValidationError | ValidationError | 422 |（Story 4.3，Tool.output 违反 Tool.output_schema，Round 2 文档化保留）|
| EXCEPTION_397 | ToolSchemaCompatibilityError | BusinessException | 409 |（Story 4.6 灰度发布拦截，schema 不兼容）|
| EXCEPTION_398 | ToolSchemaMissingError | ConfigurationError | 500 |（Story 4.7 required_schema 集成）|
| EXCEPTION_399 | ValidationFeedbackRetryExhaustedError | BusinessException | 422 |（Story 4.7，增强重试耗尽——任务终态不可行的内部信号；400-409 按需扩域，触发条件：反馈闭环降级链路立项）|
| EXCEPTION_410 | DataSourceError | ExternalException | 502 |（Story 4.1b，数据源通用错误基类）|
| EXCEPTION_411 | DataSourceUnavailableError | DataSourceError | 503 |（Story 4.1b，数据源 5xx/连接失败/熔断断开，重试耗尽后）|
| EXCEPTION_412 | DataSourceRateLimitError | DataSourceError | 429 |（Story 4.1b，数据源 429 限流）|
| EXCEPTION_413 | DataSourceResponseError | DataSourceError | 502 |（Story 4.1b，响应解析失败/结构不符，不可重试）|
| EXCEPTION_420 | DebateGenerationError | ExternalException | 500 |（Story 4.5，红/蓝视角 LLM 生成失败，精确注册避免回退 502）|
| EXCEPTION_421 | DebateSynthesisError | ExternalException | 500 |（Story 4.5，风险视图合成 LLM 调用失败，精确注册避免回退 502）|
| EXCEPTION_422 | DebateLowDivergenceError | BusinessException | 422 |（Story 4.5，红蓝重叠率 ≥0.95 分化不足，精确注册避免回退 400）|
| EXCEPTION_423~429 | （预留 debate 子域）| — | — |（V1 多轮辩论扩展：轮次超限/裁决置信度不足/辩论过热等，Story 10.6）|
| EXCEPTION_430 | ToolVersionNotFoundError | NotFoundError | 404 |（Story 4.6，版本不存在/回滚目标无记录/无活跃版本可路由）|
| EXCEPTION_431 | ToolVersionAlreadyExistsError | ConflictError | 409 |（Story 4.6，(tool_id,version) 重复注册——并发 IntegrityError 经仓储转换）|
| EXCEPTION_432 | ToolVersionTrafficWeightError | ValidationError | 400 |（Story 4.6，权重非法/canary_only 直接全量/并存冲突族）|
| EXCEPTION_433 | ToolVersionRollbackError | InvalidStateError | 409 |（Story 4.6，无可回滚稳定历史/目标非可回滚态）|
| EXCEPTION_434~439 | （预留 tool_version 子域）| — | — |（后续协调，暂不分配）|
| EXCEPTION_440 | AgentConfigError | SystemException | 500 |（Story 5.1，配置文件缺失/YAML 解析失败/配置文件不可读（目录占位、权限、TOCTOU）/编码非法（非 UTF-8）/必填字段无效/role 不匹配/可选字段类型非法（preferred_model、default_isolation_level 非 null 非 str）/可选段非映射结构（llm_config/eip_config/memory_config 非 dict）/VO 字段类型非法（responsibilities/domain_knowledge 非 tuple）/state_ttl 非整数或越界——全部失败路径统一 440 禁裸内置异常逃逸（R1-R3 审查补强）；配置资产属系统资源，精确注册避免回退歧义）|
| EXCEPTION_441 | AgentRoleNotSupportedError | BusinessException | 422 |（Story 5.1，MVP 未开放角色实例化请求——阶段性业务能力范围限制，精确注册避免回退 400）|
| EXCEPTION_442 | AgentProfileError | SystemException | 500 |（Story 5.2，档案目录缺失/档案文件缺失/文件不可读（OSError 家族）/编码非法（非 UTF-8）/内容纯空白/单文件超 64KB 上限/VO 字段类型非法（六档案非 str）——档案资产属系统资源（部署缺陷非调用方输入错误），同 440 继承链语义分码监控）|
| EXCEPTION_443 | AgentNotFoundError | BusinessException | 404 |（Story 5.2，get_by_id(agent_id) 返回 None——键不存在或 TTL 过期后重放旧 agent_id，请求资源不存在语义，精确注册避免回退 400）|
| EXCEPTION_444 | AgentWorkflowError | SystemException | 500 |（Story 5.3，单 Agent 工作流阶段执行失败——六阶段 LLM 调用失败包装/图执行异常收敛，context.phase ∈ perceive/plan/execute/verify/reflect/package 为同码多因区分锚点；LLMConfigError 与 CancelledError 透传不包装——4-5 辩论纪律先例）|
| EXCEPTION_445 | ChainOfThoughtValidationError | SystemException | 500 |（Story 5.3，思维链终局组装后完整性校验失败——五字段缺一/空值/结构非法，context.missing_fields 区分锚点；三层校验次序：LLM Schema 失败→331→444、VO 242 改写 445、服务自检直接 445）|
| EXCEPTION_446 | IsolationLevelNotSupportedError | BusinessException | 422 |（Story 5.4，EIP 隔离等级不合法——双触发路径：①非法枚举值字符串（CLI `_parse_isolation_level` 第一道转换守卫，禁裸 IsolationLevel(value) 的 ValueError 逃逸）②合法枚举但越 MVP_ALLOWED_LEVELS 即 L1 融合态（实体 initialize/switch_to 双条件 isinstance 守卫）；构造器对齐 441 形态，context={level, supported_levels}；HTTP 422 对齐 441「不支持的取值」族精确注册先例）|
| EXCEPTION_447 | IsolationStateNotInitializedError | BusinessException | 404 |（Story 5.4，Agent EIP 隔离状态缺失——三成因：存量 Agent 无隔离键（5.4 部署前实例化）/未初始化查询/实例化 fail-fast 后键残留（服务级同 id 重 initialize 可自愈，用例/CLI 通道靠 TTL 回收）；与 443「Agent 不存在」是两聚合两语义的精确诊断分离，context={agent_id}；HTTP 404 对齐 443 NotFound 族）|
| EXCEPTION_448 | IsolationAccessViolationError | BusinessException | 403 |（Story 5.5，跨 Agent 私有资源访问越权——三重隔离判定矩阵 private+cross 格拦截（Prompt/数据面全资源，L4/L3/L2 全等级）；与 449 两语义轴正交：448=跨主体越权（actor≠target 私有资源）、449=单主体操作被自身等级禁止；构造器对齐 446/441 首参必填形态，context 五字段={actor_agent_id, target_agent_id, resource, operation, reason}——reason 承载判定依据含等级名（decision.reason，并发串扰判别锚）；消息面向调用方可理解禁泄露资源内容/内部键名；HTTP 403 权限不足族（Forbidden 语义，非 404 非 422））|
| EXCEPTION_449 | IsolationOperationForbiddenError | BusinessException | 403 |（Story 5.5，当前隔离等级策略禁止的操作——双触发路径（同码多因 context.reason 编码区分，446 双路径先例）：①L4 严格白名单外工具请求（reason=tool_not_in_allowlist:{tool_name}——白名单明细不进 context 禁泄露，经配置通道可查）②READ_ONLY/RESTRICTED_WRITE 等级共享面写（reason=data_isolation:{mode}——MVP 受限写白名单未定义一律拒，D-4）；context 三字段={agent_id, operation, reason}；HTTP 403；agent 段 440-449 至此全分配）|
| EXCEPTION_450 | AgentEvaluationError | SystemException | 500 |（Story 5.8，Agent 输出质量评估管线执行失败——幻觉检测 LLM 调用失败包装（LLM 族 330/331/Timeout/ServiceUnavailable 收敛）+ Schema 实例守卫失败 + 评估模型路由匹配失败（配置漂移禁静默回退）+ local 分支 from_env 防御性包装；context 三键={agent_id, phase, reason}——reason ∈ llm_call/schema_validation/model_resolution 标识失败环节（+ context_extra 诊断键如 selected_model/available_models）；LLMConfigError 与 CancelledError 透传不包装——_structured_call 纪律先例（透传的 332 在 use case 评估块同入降级网[CR1-F1：332 现实可达源是运行期 env 半配置态——附加面边界=catch 边界，主链六阶段 332 显性失败语义不变]）；use case 降级 catch（可观测附加面哲学——评估失败 warning 跳过不阻断主链）；evaluation 子域 450-459 新开——agent 段 440-449 已满后四代开段先例第五段）|
| EXCEPTION_451 | DriftDetectionError | SystemException | 500 |（Story 5.9，CUSUM 漂移检测管线执行失败——检测状态机异常防御面；context 三键={metric_name, phase, reason}——phase 恒 drift_detection（与 450 的 evaluation 区分——三层降级网诊断锚），reason ∈ invalid_state/degenerate_baseline；use case 评估块 catch 元组第三元素（450/332/451 单一 catch 点 warning 降级）；evaluation 预留段首个取用——_code_ranges 段注释钦定位）|
| EXCEPTION_452 | EvaluationHistoryError | SystemException | 500 |（Story 5.10，评估历史持久化管线执行失败——record 时存储 save 失败（StorageError 103 链路透传包装）+ record 时输入域违规（EvaluationCheckpoint 守卫 ValidationError 收敛——端口唯一异常契约）+ restore 时快照结构不完整（state_data 缺键/类型错/分数值域违规/trend 元素非法/等长破坏的 fail-loud 防御面）；context 三键={agent_id, phase, reason}——phase ∈ record/restore，reason ∈ save_failed/invalid_structure/invalid_input[代码审查 R1 收敛——结构异常族单值收敛，cause 链携精确原异常]；message 静态文案「评估历史持久化失败」（str 恒等于 message——cause 链只进 to_dict，主链 warning 文本断言锚）；record 块专属内层独立降级网（不进共享 catch 三元组——历史持久化与漂移检测两附加面互不牵连）；HTTP 500 休眠映射（主链内层 catch 降级无 HTTP 浮现路径，注册是完备性要求）；452-459 预留段首个取用）|
| EXCEPTION_453~459 | （预留 evaluation 子域）| — | — |（后续评估域异常如需新码在此段取）|
| EXCEPTION_460 | SAPTimeoutError | BusinessException | 504 |（Story 5.11，SAP 请求-响应关联等待超时——wait_for_response 等满 timeout 无 resolve / 未挂起条目超时路径（等满 timeout 不 special-case）；context 双键={correlation_id（str 换算——OD-9 锚=REQUEST.message_id）, timeout_seconds（数值保真）}；计时锚=wait 调用时刻 duration 语义；语义归属 business——协议交互超时是调用方可处理结果（等待方决定降级/裁决升级），ToolExecutionTimeoutError 385「business+超时+504」三合一先例；与 domain 外部族 TimeoutError 302 零码冲突且语义不同域[302=外部服务故障、460=进程内协议交互]；sap 子域 460-469 新开——五代开段先例第六段）|
| EXCEPTION_461 | SAPBusStateError | SystemException | 409 |（Story 5.11，SAP 总线状态违规——单播目标未注册（fail-loud 比静默入队更诚实）/sender 或 receiver 非 UUID 形态（OD-5 标识口径，"broadcast" 约定值豁免 receiver 侧）/BROADCAST ⇔ receiver_id="broadcast" 组合双向违规（OD-8）/关闭后调用三方法；context 单键={reason}——闭集五成员 {receiver_not_registered, invalid_sender_id, invalid_receiver_id, broadcast_convention_violation, bus_closed} 全部有触发用例，非法 reason 构造拒绝 → EntityValidationError 携 context={entity, field}（ArchiveStorageError._VALID_LAYERS 先例）；语义就近映射 409（协议契约冲突——DebateLowDivergenceError 422 语义就近先例；零 REST 消费方现状下为预留映射面，7-2 REST 立项时可评审）；语义归属 system——协议契约违规与 InvalidStateError 同族）|
| EXCEPTION_462 | SAPBlackboardWriteError | SystemException | 500 |（Story 5.11，SAP 公共黑板写入失败——blackboard_visible=True 消息经守卫放行后 PublicBlackboard.post 返 version==0 检测点（RedisPublicBlackboard 吞 ConnectionError/TimeoutError 返 0 既有语义），fail-loud 非降级（OD-7：显式置位的黑板可见性是消息主语义面，静默降级=静默丢协作数据）；context 单键={conversation_id（str 换算——黑板键口径）}+cause 链透传；发送原子性：黑板承诺面失败则整条 send 失败（先黑板后入队）；与 StorageError 103 系统资源族同族但不复用——子域分立（MessageBusError 与 SAP 协议分立同款先例：debate 420 段独立于 event 段））|
| EXCEPTION_463 | SAPProtocolVersionError | BusinessException | 400 |（Story 7-6，SAP 协议版本不兼容——`bus.deserialize` 收到格式非法（非 `^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$`）或不在 `SAP_SUPPORTED_PROTOCOL_VERSIONS` 内的 `protocol_version`；`context = {"protocol_version": <截断 64 字符>, "supported": ["1.0"]}`；对端版本不兼容是调用方可处理结果——与 `ToolInputSchemaValidationError 395 → 400`、`GatewayMalformedRequestError 502 → 400` 同口径）|
| EXCEPTION_464~469 | （预留 sap 子域）| — | — |（后续 SAP 协议域异常如需新码在此段取）|
| EXCEPTION_470 | FinancialCalculationError | BusinessException | 422 |（Story 5.12，财务计算失败——DCF 数值求解失败双路径（V1 实际触发面：①IRR bracket 端点同号等病态输入 ②NPV=0 时 terminal_value_weight 分母为零[盈亏平衡精确抵消输入——代码审查 CR1-1 补充路径]，均 fail-loud 显式报错而非静默返回 None——Excel #NUM! 类比参照非逐字对齐）；context 双键={method, detail}——method ∈ {dcf, comparable, precedent} 闭集语义但 docstring 约定非闭集校验（诊断标注面与 SAPBusStateError reason 协议契约面差异钦定）；构造形态模板照抄 AgentEvaluationError 450（kwargs 领域参数在前 + message 缺省回落 + context_extra 合并）；语义归属 business——数值求解失败=输入数据使计算约束不可满足，调用方可调整输入/换方法重试（BusinessRuleViolationError 422 族语义就近映射）；comparable/precedent 统计面 V1 零失败路径（空集合已由 VO 层 242 拦截）；financial 子域 470-479 新开——六代开段先例第七段；471-479 预留 financial 域）|
| EXCEPTION_471~479 | （预留 financial 子域）| — | — |（后续财务域异常如需新码在此段取）|
| EXCEPTION_480 | PlanningNotFoundError | BusinessException | 404 |（Story 6.1，规划任务不存在——BLM 状态查询无快照第三态显式失败；context 单键={plan_id}；404 语义就近映射 NotFoundError 202 族；planning 子域 480-489 新开——七代开段先例第八段（data_source 410/debate 420/tool_version 430/agent 440/evaluation 450/sap 460/financial 470——规划流程域语义分立）；开段依据：business 物理段 (201,209) 已满、financial 471-479 双重成文预留不侵占）|
| EXCEPTION_481 | PlanningExecutionError | BusinessException | 500 |（Story 6.1，规划执行失败终态——BLM 前两阶段全部 8 步降级（阶段 1+六子步骤+synthesis）时 RunBlmPlanningUseCase 终态组装处抛出；部分降级（如 7/8）返回成功 DTO+degraded_steps 成文语义不触发；context 三键={agent_id, plan_id, reason}；系统执行语义 500 就近映射 AgentWorkflowError 444 先例）|
| EXCEPTION_482 | PlanningStateError | BusinessException | 409 |（Story 6.1，规划状态机非法推进——预留码：6.1 前两阶段顺序执行不触发，6.3 Checkpoint 恢复面状态机守卫消费时激活；context 双键={plan_id, transition}）|
| EXCEPTION_483 | CheckpointCreationError | BusinessException | 500 |（Story 6.3，Checkpoint 五步编排强制环节失败——持久化笔记/压缩终态门禁/归档 L2·L4 及 ArchiveCreated 发布/快照落库；context 含={plan_id, checkpoint_no, reason}；485 独立码不设——OD-7 门禁落编排层恰是 483 触发面）|
| EXCEPTION_484 | CheckpointIntegrityError | BusinessException | 409 |（Story 6.3，Checkpoint 完整性违约——完整形态缺失 persistent_note_ref 构造守卫 + checksum 校验失败/篡改检测；context 含={session_id, checkpoint_no, reason}）|
| EXCEPTION_485 | （段内空洞·永不设码）| — | — |（OD-7 三处成文钦定「独立码不设」——compress 二次路径耗尽静默返回，门禁落编排层后恰是 483 触发面，独立码语义冗余；缺席守护保留）|
| EXCEPTION_486 | CheckpointRecoveryError | BusinessException | 500 |（Story 6.6，Checkpoint 恢复执行编排强制环节失败——try 面扩包③修正应用/④恢复记录两处 save 的 StorageError 统一包裹 fail-loud（不扩包则 StorageError 103 裸逃逸破坏六码全景）；except 面钦定 StorageError（RedisSnapshotStore.save 唯一异常出口）；480/482/484 在 save 之前触发经既有触发点透传不并入；⑤发布独立降级面不属本码；context 含={plan_id, checkpoint_no, reason}——reason 组合进默认 message[6-3 R1-F3 组合先例继承]）|
| EXCEPTION_487 | RecoveryModeConflictError | BusinessException | 409 |（Story 6.6，恢复模式强制执法拒绝——建议 Replay[后续≥2] 而请求 Override 时零副作用拒绝[or.md L622 不变约束承载；执法点②.5 前置于修正应用]；建议 Override 而请求 Replay 允许[弱替强允方向性执法]；context 双键={recommended_mode, requested_mode}——默认 message 携双模式[可理解性裁决面]）|
| EXCEPTION_488~489 | （预留 planning 子域）| — | — |（`_code_ranges.py` 成文预留；后续规划域异常如需新码在此段取）|
| EXCEPTION_490 | ReportGenerationError | BusinessException | 404 |（Story 6.5a，报告数据源全缺——chain total==0（plan 从未跑过与归档全失败两形态同判，报告读侧以 PG 行为准；最新快照在位亦同判——时间线摘要非报告素材）；context 单键={plan_id}；message 钦定可观测事实口径「该 plan_id 无思维链归档记录，无法生成报告」；404 语义就近映射 PlanningNotFoundError 480 同族；report 子域 490-499 新开——九代开段先例第九段（data_source 410/debate 420/tool_version 430/agent 440/evaluation 450/sap 460/financial 470/planning 480——报告交付物域与规划流程域语义分立）；开段依据：planning 段 485 预留、486-489 成文「留 6-6 恢复执行面」不可占）|
| EXCEPTION_491 | ReportStorageError | BusinessException | 500 |（Story 6.5a，报告持久化失败——L0 文件写失败 layer="l0" / L2 元数据行落库失败 layer="l2"（二元值域自有元组 `_VALID_LAYERS=("l0","l2")`——语境借鉴 284 但值域独立，284 值域 (l2,l3,l4,l5) 不含 l0 照抄即漏）；非法 layer 抛 242 守卫（家族形态同构 284）；事件发布失败不走本码（AC-5 宽容语义 warning 不回滚——上抛回滚不了已落盘 L0/L2）；context 单键={layer}）|
| EXCEPTION_492 | PdfRenderingError | BusinessException | 500 |（Story 6.5b，PDF 报告渲染失败——reportlab 渲染异常/中文字体注册失败/未注册锚点引用 save 期抛错（``ValueError: format not resolved`` 悬空链接天然守护）等原生异常的领域包装；构造器领域参在前同构 490 形态；context 单键={plan_id}）|
| EXCEPTION_493 | ReportEvidenceStorageError | BusinessException | 500 |（Story 6.5b，PDF 报告 L4 证据对象归档失败——``L4ObjectPort.archive`` 抛异常/返回异常态（MinIO 不可达/WORM retention 失败）；**开新码不复用 491**：491 ``_VALID_LAYERS=("l0","l2")`` 二元值域是 6-5a 冻结面且有负向测试钉死（"l4" 现为非法值抛 242），最小契约变更原则取新码；context 单键={plan_id}）|
| EXCEPTION_494 | BrandTemplateValidationError | BusinessException | 400 |（Story 6.11，品牌模板校验伞形——七形态=全触发面：非法 color_scheme key/非法 font_preset key/Logo magic bytes 非 PNG-JPEG/超 2MB/路径不存在/模板不存在/``--brand-template``+markdown 组合非法（消息含合法预设键清单——调用方可理解性，不泄露 SQL/堆栈）；name 空值/超长归 242 实体守卫形态非本码；CLI choices 面的非法预设 key 是 argparse exit 2 硬拦截——494 值域校验经编程面 use case 直调触达；构造器 ``field`` 必参是七形态区分键；context={field, [template_name, reason]}）|
| EXCEPTION_495 | BrandTemplateStorageError | BusinessException | 500 |（Story 6.11，品牌配置持久化失败——brand_templates PG 读写 layer="l2"/L4 logo 对象存取 layer="l4" 二元值域（与 491 ``{l0,l2}`` 同族分立：彼为报告产物持久化、此为品牌配置持久化，触发面与消费方不同——值域分立双向判别，491 的 l0 在本类非法）；并发双 INSERT 撞 UNIQUE(name) 的 IntegrityError 防御包装归仓储；**HTTP_MAP 显式注册**——BusinessException 基类兜底是 400，495→500 必须显式[491 :320 先例]；context 单键={layer}）|
| EXCEPTION_496~499 | （预留 report 子域）| — | — |（后续报告域异常如需新码在此段取）|
| EXCEPTION_500 | GatewayError | BusinessException | 400 |（Story 7-3，API 网关统一入口——网关拒绝的兜底父类，不直接抛出；gateway 子域 500-509 新开——十代开段先例第十段：5xx 段此前全空，网关拒绝是入口层的独立语义[调用方的请求不被接受]，与报告/规划等业务域语义分立）|
| EXCEPTION_501 | GatewayRateLimitedError | GatewayError | 429 |（Story 7-3，超出令牌桶配额；context 四键={tier, limit, retry_after, reset_at}——`reset_at` 为桶回满时刻，是中间件换算 `X-RateLimit-Reset` 的唯一来源）|
| EXCEPTION_502 | GatewayMalformedRequestError | GatewayError | 400 |（Story 7-3，请求行/请求头体量超限[stage="request_size"] 或路径不规范/超长[stage="path_validation"]；context 单键={stage}）|
| EXCEPTION_503 | GatewayInjectionDetectedError | GatewayError | 403 |（Story 7-3，路径/查询串/请求头命中高置信注入特征；命中规则与证据片段只进日志不进响应；context 单键={stage="injection_detection"}）|
| EXCEPTION_504 | GatewayPayloadTooLargeError | GatewayError | 413 |（Story 7-3，声明的请求体长度超过路由层级上限；context={stage="body_size_limit", limit}）|
| EXCEPTION_505 | GatewayLengthRequiredError | GatewayError | 411 |（Story 7-3，分块传输[带 Transfer-Encoding]或声明长度不可解析的请求体——RFC 9110 §15.5.12；context={stage="body_size_limit", limit}）|
| EXCEPTION_506~509 | （预留 gateway 子域）| — | — |（后续网关域异常如需新码在此段取）|
| EXCEPTION_999 | UnknownError | ExternalException | 500 |

> **Story 4.1c 复用声明（2026-09-26）：** Story 4.1c（Skills 数据采集集成）**零新增异常**——
> 全部失败路径复用上表既有编码（201/207/101/302/387/388/411/412/413），显式决策依据与
> 场景↔异常映射表以 Story 文件「🎯 领域异常契约」节为 single-source-of-truth
> （`_bmad-output/implementation-artifacts/stories/4-1c-skills-data-collection-integration.md`），
> 本节仅登记复用事实，不重复列举，避免双维护漂移。data_source 子域 414-419 保持空闲。

> **Story 4.1d 复用声明（2026-09-28）：** Story 4.1d（Skills 混合数据增强，纯内容成熟化零
> Python 生产代码改动）**零新增异常**——全部失败路径复用上表既有编码
> （201 标记语法 / 207 白名单违规 / 101 配置缺失 / 302 数据源超时 / 387-388 Skill 加载 /
> 411 不可用与未注册 / 412 限流 / 413 解析失败），场景↔异常映射表以 Story 文件
> 「🎯 领域异常契约」节为 single-source-of-truth
> （`_bmad-output/implementation-artifacts/stories/4-1d-skills-framework-enhancement.md`），
> 本节仅登记复用事实，不重复列举。data_source 子域 414-419 保持空闲。

> **Story 4.1e 复用声明（2026-09-29）：** Story 4.1e（Skills 内部框架增强，7 个纯内部
> 框架 Skills 纯内容成熟化——零引擎/接线/端口/异常层改动，唯一生产 .py 增强 =
> strategic_tool_catalog.py 的 org-design 四维 schema 扩展）**零新增异常**——全部失败
> 路径复用上表既有编码（207 空白名单标记误用守护 / 101 标记存在但 resolver 未注入 /
> 387-388 Skill 加载失败），场景↔异常映射表以 Story 文件「🎯 领域异常契约」节为
> single-source-of-truth
> （`_bmad-output/implementation-artifacts/stories/4-1e-skills-internal-framework.md`），
> 本节仅登记复用事实，不重复列举。内部数据不足走 ToolResultStatus.INSUFFICIENT_DATA
> 状态语义（SOP 文档级关键词承载，非异常）。data_source 子域 414-419 保持空闲。

> **Story 4.1f 复用声明（2026-09-30；D-09 2026-10-02 补充：google-patents 适配器（BigQuery 服务账号 JWT + jobs.query REST 直连 + 月配额守卫）同款零新增异常——412 月配额守卫与 101 令牌重取复用同款既有编码，GCP 双门缺失抛 101）：** Story 4.1f（Skills 数据源扩展——EPO OPS/SEC
> EDGAR/UN Comtrade 三新源适配器 + CJK 自适应 + required_fields 四元组化 + 声明重分配，
> 生产改动全部位于 infrastructure 层 + composition_root 注册）**零新增异常**——全部失败
> 路径复用上表既有编码。**两个新语义映射归属既有**（无新码位）：① EPO/Comtrade 配额守卫
> 前置拦截 → `DataSourceRateLimitError`（EXCEPTION_412，与 HTTP 429 限流同族语义——守卫
> 在 fetch 前置抛出零请求消耗）；② EPO 业务请求 401 令牌失效重取 → 捕获 `ConfigurationError`
> （EXCEPTION_101，helper 统一 401/403 映射）按 `context.status_code` 判别刷新重发一次。
> HTTP 状态码/传输异常映射全部经 `_http_helpers.request_json_with_resilience` 集中点
> （411/412/413/101/302），适配器仅三类自抛（201 输入前置校验 / 413 结构校验 / 412 配额
> 守卫）。场景↔异常映射表以 Story 文件「🎯 领域异常契约」节为 single-source-of-truth
> （`_bmad-output/implementation-artifacts/stories/4-1f-skills-datasource-enhancement.md`），
> 本节仅登记复用事实，不重复列举。data_source 子域 414-419 保持空闲。

### 3.3 编码分配策略：人工编码 + CI 自动校验

#### 3.3.1 设计原则

借鉴 Google Error Model（`domain + reason`）、Stripe（`type + code` 前缀命名空间）、Kubernetes（`StatusReason` 字符串常量）等五大业界的共同实践，本系统采用 **"人工分配编码 + CI 自动校验边界"** 的策略：

| 维度 | 人工决策（开发者责任） | CI 自动校验（机器责任） |
|------|----------------------|----------------------|
| **编码选择** | 按子域范围选取未占用的连续编号 | 编码唯一性 + 子域范围边界校验 |
| **继承设计** | 子类编码放在专属子域（如 entity 242-249），继承 business 基类 | 继承链编码一致性校验（仅允许合法跨子域继承） |
| **子域扩展** | 新增子域时在 `_code_ranges.py` 注册范围 | 子域范围不重叠校验（允许嵌套子域） |
| **文档同步** | 更新 §3.3.2 编码分配表 | 编码集合与 `__all__` 一致性校验 |

> **为什么不用自动编码生成？** 编码是 API 契约——一旦分配，监控告警规则、历史日志解析、运维脚本均依赖其稳定性。自动生成（如 `hash(module+class)`）在重构时破坏编码，导致运维灾难。Google/Stripe/Kubernetes 无一采用自动编码生成。

#### 3.3.2 子域编码范围约束

定义在 `src/domain/exceptions/_code_ranges.py`（CI 专用，非运行时），作为所有校验的唯一权威输入：

| 子域 | 编码范围 | 说明 |
|------|---------|------|
| `system` | 101–109 | ConfigurationError, NetworkError, StorageError, MessageBusError, AuditError, MinIOConnectionError |
| `business` | 201–208 | 业务级基类（ValidationError, NotFoundError, ConflictError 等） |
| `storage` | 211–219 | MemoryNotFoundError, BucketNotFoundError 等 |
| `role` | 221–229 | RoleNotFoundError, RoleAlreadyExistsError 等 |
| `service` | 231–239 | PasswordValidationError, ComplianceLockError |
| `permission` | 241 | InsufficientTokenError |
| `entity` | 242–249 | EntityValidationError, EntityStateTransitionError, EntityBusinessRuleError |
| `event` | 251–259 | VersionError |
| `transfer` | 261–269 | TransferNotFoundError, TransferNotApprovedError |
| `external` | 301–399 | ThirdPartyError, TimeoutError, ServiceUnavailableError（父域） |
| `embedding` | 306–308 | EmbeddingAPIError 等（嵌套在 external 内） |
| `sandbox` | 309–319 | SandboxError 等（嵌套在 external 内） |
| `tool` | 380–389 | ToolNotFoundError, ToolAlreadyExistsError, ToolExecutionFailedError, ToolExecutionRetryExhaustedError, ToolExecutionTimeoutError, EvidenceValidationFailedError, SkillNotFoundError, SkillLoadError, ToolResultValidationError 等（战略性工具异常，物理范围 380-389 嵌套在 external 301-399 内但语义独立；EXCEPTION_384 保留未占用） |
| `toolchain` | 390–399 | ToolChainCycleDetectedError 等 5 个（Story 4.2）+ ToolInputSchemaValidationError 等 4 个（Story 4.3）+ ValidationFeedbackRetryExhaustedError（Story 4.7——399 预留码位兑现，子域段已全部分配） |
| `data_source` | 410–419 | DataSourceError, DataSourceUnavailableError, DataSourceRateLimitError, DataSourceResponseError（Story 4.1b Skills 数据采集；语义归属 external，物理段独立于 301-399——external 已满且 399 已由 Story 4.7 分配） |
| `debate` | 420–429 | DebateGenerationError, DebateSynthesisError, DebateLowDivergenceError（Story 4.5 红蓝辩论 MVP；420/421 语义归属 external、422 语义归属 business，物理段独立——business 2XX 与 external 3XX 均无整段空位，遵循 data_source 410-419 独立段先例；423-429 预留 V1 多轮辩论 Story 10.6） |
| `tool_version` | 430–439 | ToolVersionNotFoundError, ToolVersionAlreadyExistsError, ToolVersionTrafficWeightError, ToolVersionRollbackError（Story 4.6 灰度发布与回滚；语义归属 business——继承 NotFoundError/ConflictError/ValidationError/InvalidStateError 具体类，物理段独立——tool 380-389 仅剩 384 保留位、toolchain 390-399 已由 4.7 分配 399（ValidationFeedbackRetryExhaustedError），遵循 data_source/debate 独立段先例；434-439 预留） |
| `agent` | 440–449 | AgentConfigError, AgentRoleNotSupportedError（Story 5.1 CEO Agent 实例化 MVP）+ AgentProfileError, AgentNotFoundError（Story 5.2 Agent 身份档案加载；440/442 语义归属 system（SystemException 子类——配置/档案资产属系统资源）、441/443 语义归属 business（BusinessException 子类——阶段性能力范围限制/请求资源不存在），物理段独立——遵循 data_source/debate/tool_version 独立段先例；444-449 预留 5.4-5.5 EIP 隔离 / 5.3 工作流异常） |
| `evaluation` | 450–459 | AgentEvaluationError（Story 5.8 Agent 输出质量评估）+ DriftDetectionError（Story 5.9 CUSUM 漂移检测——预留段首个取用）+ EvaluationHistoryError（Story 5.10 评估历史持久化——452-459 预留段首个取用）；450/451/452 语义归属 system（SystemException 子类——评估/漂移检测/历史持久化均系统侧可观测行为，AgentWorkflowError[444] 同族论证），物理段独立——agent 段 440-449 已满后四代开段先例第五段（data_source 410/debate 420/tool_version 430/agent 440）；453-459 预留后续评估域异常） |
| `sap` | 460–469 | SAPTimeoutError, SAPBusStateError, SAPBlackboardWriteError（Story 5.11 SAP 协议支持——内部 Agent 通信运行时）；460 语义归属 business（协议交互超时是调用方可处理结果——ToolExecutionTimeoutError 385 三合一先例）、461/462 语义归属 system（SystemException 子类——协议契约违规/基础设施写失败），物理段独立——五代开段先例第六段（data_source 410/debate 420/tool_version 430/agent 440/evaluation 450——SAP 协议域与事件总线/评估域语义分立，MessageBusError 与 SAP 分立先例同款）；463 SAPProtocolVersionError（Story 7-6，协议版本不兼容——business 语义归属：对端版本是调用方可处理结果，460 同口径）；464-469 预留 sap 域后续异常 |
| `financial` | 470–479 | FinancialCalculationError（Story 5.12 财务建模与估值基础——DCF/可比/先例三方法确定性估值计算）；470 语义归属 business（数值求解失败=输入数据使计算约束不可满足，调用方可调整输入/换方法重试——BusinessRuleViolationError 422 族语义就近映射），物理段独立——六代开段先例第七段（data_source 410/debate 420/tool_version 430/agent 440/evaluation 450/sap 460——财务估值计算域语义分立）；471-479 预留 financial 域后续异常 |
| `planning` | 480–489 | PlanningNotFoundError, PlanningExecutionError, PlanningStateError（Story 6.1 BLM 前两阶段流程——规划任务不存在/全流程失败终态/状态机非法推进[预留]）+ CheckpointCreationError, CheckpointIntegrityError（Story 6.3 Checkpoint 快照创建——五步编排强制环节失败[500]/完整性违约[409]）+ CheckpointRecoveryError, RecoveryModeConflictError（Story 6.6 Checkpoint 摘要查看与恢复——恢复执行编排强制环节失败[500]/模式强制执法拒绝[409]）；480-484+486/487 语义归属 business（BusinessException 子类——规划流程结果是调用方可处理结果），物理段独立——七代开段先例第八段（data_source 410/debate 420/tool_version 430/agent 440/evaluation 450/sap 460/financial 470——规划流程域与财务计算域语义分立）；开段依据：business 物理段 (201,209) 已满、financial 471-479 双重成文预留（_code_ranges 段条目注释+本表双处成文）不侵占；485 段内空洞维持（OD-7 永不设码）、488/489 预留 planning 域 |
| `report` | 490–499 | ReportGenerationError, ReportStorageError（Story 6.5a Markdown 报告生成——数据源全缺[404，chain total==0 两形态同判]/持久化失败[500，layer 二元 l0/l2]）+ PdfRenderingError, ReportEvidenceStorageError（Story 6.5b PDF 报告生成——渲染失败[500，reportlab 原生异常领域包装]/L4 证据归档失败[500，开新码不扩 491 值域]）；490-493 语义归属 business（BusinessException 子类——报告失败是调用方可处理结果），物理段独立——九代开段先例第九段（data_source 410/debate 420/tool_version 430/agent 440/evaluation 450/sap 460/financial 470/planning 480——报告交付物域与规划流程域语义分立：报告是规划产物的事后聚合交付 ≠ 规划流程本身）；开段依据：planning 段 485 预留、486/487 由 6-6 实占、488/489 成文预留不可占；494-499 预留 report 域后续异常 |
| `gateway` | 500–509 | GatewayError（Story 7-3 兜底父类，400）+ GatewayRateLimitedError（501，429）/ GatewayMalformedRequestError（502，400）/ GatewayInjectionDetectedError（503，403）/ GatewayPayloadTooLargeError（504，413）/ GatewayLengthRequiredError（505，411）；500-505 语义归属 business（BusinessException 子类——网关拒绝是调用方的请求不被接受），物理段独立——十代开段先例第十段（5xx 段此前全空，网关拒绝是入口层独立语义与报告/规划等业务域分立）；506-509 预留 gateway 域后续异常 |
| `fallback` | 999 | UnknownError（兜底，独立于所有子域） |

#### 3.3.3 CI 校验规则

`tests/unit/domain/exceptions/test_code_ranges.py` 包含 5 项自动校验：

| # | 规则 | 说明 |
|---|------|------|
| R1 | **子域范围** | 每个异常类的数值编码落在其声明子域的 `[start, end]` 范围内 |
| R2 | **继承链一致性** | 子域专用类继承 business/external 基类 → 允许；非法跨子域继承（如 entity 继承 storage）→ 拒绝 |
| R3 | **预留保护** | 禁止具体异常类使用 `000`, `1XX`, `2XX`, `3XX` 占位符编码 |
| R4 | **注册覆盖** | `_CLASS_TO_SUBDOMAIN` 覆盖所有 `__all__` 导出的具体异常类 |
| R5 | **范围有效性** | 子域 start ≤ end，同级子域范围不重叠，嵌套子域必须完全在父域范围内 |

#### 3.3.4 新增异常编码的标准流程

```
1. 确定子域归属（参考 §3.3.2 子域范围表）
   存储相关 → storage(211-219)；实体相关 → entity(242-249) 等
   无适配子域 → 在 _code_ranges.py 中新增子域范围

2. 在子域范围内选取未占用编码
   grep -r "EXCEPTION_NNN" src/domain/exceptions/

3. 编码实现
   类属性 code = "EXCEPTION_NNN"
   更新业务模块的 __all__ + __init__.py 导入和 __all__

4. CI 自动校验
   pytest tests/unit/domain/exceptions/ → 5 项规则全绿

5. 文档同步
   更新 §3.3.2 编码分配表；
   如新增子域，同时更新 _code_ranges.py 和本节的子域范围表
```

### 3.4 外部 SDK 错误映射器

```python
# src/infrastructure/messaging/error_mapper.py

"""外部 SDK 错误到异常的标准化映射.

优先使用类型匹配（isinstance）和错误码属性直接映射。
对于 MinIO S3Error，使用 error.code 属性直接映射（见 map_s3_error）。
装饰器方案仅用于无法使用类型匹配的场景。
"""

import logging
from functools import wraps
from typing import Any, Callable, TypeVar

from src.domain.exceptions import (
    ConflictError,
    InvalidStateError,
    MessageBusError,
    NetworkError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    SystemException,
    ThirdPartyError,
    TimeoutError,
    ValidationError,
)
from src.domain.exceptions.base_exceptions import BaseException

logger = logging.getLogger(__name__)

T = TypeVar("T")


class ErrorMapper:
    """外部错误标准化映射器.

    使用示例：
        try:
            await client.stat(bucket, object_key)
        except S3Error as e:
            raise ErrorMapper.map_s3_error(e.code, e.message) from e
    """

    # MinIO S3Error 映射（使用 error.code 直接查找，非字符串匹配）
    S3_ERROR_MAP: dict[str, type[BaseException]] = {
        "nosuchbucket": NotFoundError,
        "nosuchkey": NotFoundError,
        "nosuchlifecycleconfiguration": NotFoundError,
        "bucketalreadyexists": ConflictError,
        "bucketalreadyownedbyyou": ConflictError,
        "accessdenied": PermissionDeniedError,
        "forbidden": PermissionDeniedError,
        "invalidobjectstate": InvalidStateError,
        "objectlockconfigurationnotfound": InvalidStateError,
        "requesttimeout": TimeoutError,
        "serviceunavailable": ServiceUnavailableError,
        "internalerror": ThirdPartyError,
        "nosuchupload": NotFoundError,
        "nosuchversion": NotFoundError,
        "entitytoolarge": ValidationError,
        "methodnotallowed": ThirdPartyError,
        "slowdown": ServiceUnavailableError,
    }

    # RabbitMQ 错误映射
    RABBITMQ_ERROR_MAP: dict[str, type[BaseException]] = {
        "ConnectionError": NetworkError,
        "ChannelError": MessageBusError,
        "TimeoutError": TimeoutError,
    }

    # Redis 错误映射
    REDIS_ERROR_MAP: dict[str, type[BaseException]] = {
        "ConnectionError": NetworkError,
        "TimeoutError": TimeoutError,
        "ClusterDownError": ServiceUnavailableError,
    }

    @classmethod
    def map_s3_error(cls, code: str, message: str | None = None) -> BaseException:
        """映射 MinIO S3 错误.

        Args:
            code: S3Error.code 属性值（如 "NoSuchBucket"）
            message: 原始错误消息

        Returns:
            对应的异常实例
        """
        exc_class = cls.S3_ERROR_MAP.get(code.lower(), ThirdPartyError)
        if exc_class is ThirdPartyError:
            logger.warning("Unknown S3 error code: %s, defaulting to ThirdPartyError", code)
        return exc_class(message=message or f"S3 error: {code}")

    @classmethod
    def map_rabbitmq_error(cls, error_type: str, message: str | None = None) -> BaseException:
        """映射 RabbitMQ 错误为领域异常."""
        exc_class = cls.RABBITMQ_ERROR_MAP.get(error_type, MessageBusError)
        return exc_class(message=message or f"RabbitMQ error: {error_type}")

    @classmethod
    def map_redis_error(cls, error_type: str, message: str | None = None) -> BaseException:
        """映射 Redis 错误为领域异常."""
        exc_class = cls.REDIS_ERROR_MAP.get(error_type, SystemException)
        return exc_class(message=message or f"Redis error: {error_type}")

    @classmethod
    def wrap_external_error(
        cls,
        error: Exception,
        target_exc_class: type[BaseException],
        context: dict | None = None,
    ) -> BaseException:
        """包装外部错误为领域异常.

        推荐用法（替代装饰器）：
            try:
                await external_call()
            except SomeError as e:
                raise ErrorMapper.wrap_external_error(
                    e, TargetException, {"operation": "xxx"}
                ) from e
        """
        logger.warning("Wrapping external error: %s -> %s", type(error).__name__, target_exc_class.__name__)
        return target_exc_class(
            message=str(error),
            cause=error if isinstance(error, BaseException) else None,
            context={**(context or {}), "original_error_type": type(error).__name__},
        )


def with_error_mapping(
    error_map: dict[str, type[BaseException]],
    default_exc: type[BaseException] = ThirdPartyError,
    *,
    exact_match: bool = False,
) -> Callable:
    """装饰器：自动映射外部错误（仅用于无法使用类型匹配的场景）.

    注意：这是兜底方案。优先使用 ErrorMapper.map_* 方法直接映射。

    参数：
        exact_match: 为 True 时使用精确匹配（==），避免子串误匹配。
                   为 False（默认）时使用子串匹配（in），用于包含错误消息的场景。
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await func(*args, **kwargs)
            except Exception as e:
                error_str = str(e)
                for key, exc_class in error_map.items():
                    if exact_match:
                        if key.lower() == error_str.lower():
                            raise exc_class(
                                message=str(e),
                                cause=e if isinstance(e, BaseException) else None,
                                context={"original_error_type": type(e).__name__},
                            ) from e
                    else:
                        if key.lower() in error_str.lower():
                            raise exc_class(
                                message=str(e),
                                cause=e if isinstance(e, BaseException) else None,
                                context={"original_error_type": type(e).__name__},
                            ) from e
                raise default_exc(
                    message=str(e),
                    cause=e if isinstance(e, BaseException) else None,
                    context={"original_error_type": type(e).__name__},
                ) from e
        return wrapper
    return decorator
```

#### 3.4.1 数据源 HTTP 韧性映射契约（Story 4.1b）

详见 `src/infrastructure/external_services/datasources/_http_helpers.py` 模块级 docstring 与 `is_retryable_http_error()` 实现。

| 输入 | 输出 | 编码 | 重试 | 熔断 | 触发场景 |
|------|------|------|------|------|----------|
| HTTP 429 | DataSourceRateLimitError | 412 | ✗ | ✓ | API Key 限流（NewsAPI 免费 100/天 等） |
| HTTP 401 / 403 | ConfigurationError | 101 | ✗ | ✗ | API Key 无效 / 未授权 / 配额超限（Round 2 修复：明确凭证语义，避免归"响应解析失败"误导运维） |
| HTTP 3xx | DataSourceResponseError | 413 | ✗ | ✗ | 端点迁移 / 配置漂移（确定性错误；location 仅入 context 经 to_dict 脱敏，禁入 message——R2-2-B7 修复，禁止开启 follow_redirects 防跨域转发泄露 header 内 Key） |
| HTTP 其他 4xx | DataSourceResponseError | 413 | ✗ | ✗ | 客户端确定性错误（400/404/422 等） |
| HTTP 5xx（重试耗尽） | DataSourceUnavailableError | 411 | ✓ | ✓ | 服务端瞬时故障（500/502/503/504） |
| `httpx.TimeoutException` | TimeoutError | 302 | ✓ | ✓ | 网络抖动超时（与全项目 embedding/llm 共用；TimeoutException 是 TransportError 子类，except 顺序硬约束在最前） |
| `httpx.DecodingError` | DataSourceResponseError | 413 | ✗ | ✗ | 响应体解码失败（截断 gzip/不支持的 content-encoding）——确定性错误（R3-P1-6 修复：原穿透为原始异常 500 兜底） |
| `httpx.InvalidURL` | ConfigurationError | 101 | ✗ | ✗ | API 地址配置畸形（env/配置类 URL 格式错误）——确定性配置错误（R3-P1-6 修复） |
| `httpx.UnsupportedProtocol` | ConfigurationError | 101 | ✗ | ✗ | URL scheme 缺失（如 base_url 无 http:// 前缀）——确定性配置错误（R3-4 K1 修复：原 ⊂ TransportError 被白名单重试且计熔断） |
| `httpx.RequestError`（其余传输类） | DataSourceUnavailableError | 411 | ✓ | ✓ | DNS 失败 / 连接拒绝 / TLS 握手失败 / TooManyRedirects 等（R3-P1-6：TransportError 放宽为 RequestError，闭合 DecodingError 等非传输子类穿透缺口——DecodingError/InvalidURL 已前置分流） |
| JSON 解析失败 | DataSourceResponseError | 413 | ✗ | ✗ | 响应 schema 不符（不计入熔断统计） |
| `CircuitBreakerOpenError` | DataSourceUnavailableError | 411 | — | — | 熔断器已断开（fast-fail，避免重试浪费配额） |

> **熔断器探测槽位语义（R3-P0-1 修复）：** 全部确定性错误路径（429/401/403/3xx/4xx/DecodingError/InvalidURL/JSON 解析失败）经 `on_ignored()` 释放半开探测槽位（不计熔断统计）；熔断器 `before_call()` 半开分支带超时再武装（探测回调缺失时经 recovery_timeout 自愈，杜绝半开拒绝态永久楔死）。

**差异化熔断配置**（Story 4.1b AC-2）：WorldBank/Eurostat/USPTO 默认 `5/30s`；NewsAPI 早断开 `2/600s`（免费配额敏感）；IPCC 立即熔断 `2/120s`（大文件传输代价高）；ChinaNBS 放宽 `10/120s`（爬虫失败率天然高）。

### 3.5 结构化日志集成

```python
# src/infrastructure/logging/exception_logger.py

"""异常结构化日志处理器.

所有日志输出均为 JSON 格式，包含异常时附带结构化错误信息。
使用 duck-typing（getattr）检测异常属性，兼容领域异常和非领域异常。
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any


class ExceptionJsonFormatter(logging.Formatter):
    """异常结构化日志格式化器."""

    def format(self, record: logging.LogRecord) -> str:
        """格式化日志记录.

        包含异常信息时输出结构化错误 JSON，否则输出标准日志 JSON。
        """
        if record.exc_info and record.exc_info[0]:
            exc = record.exc_info[1]
            if exc is not None:
                return self._format_exception(record, exc)
        return self._format_standard(record)

    def _format_exception(self, record: logging.LogRecord, exc: Any) -> str:
        """格式化异常日志，使用 duck-typing 提取异常属性."""
        log_entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "error": {
                "code": getattr(exc, "code", None) or "EXCEPTION_000",
                "message": getattr(exc, "message", None) or str(exc),
                "context": getattr(exc, "context", None) or {},
            },
        }
        cause = getattr(exc, "cause", None)
        if cause:
            log_entry["error"]["cause"] = {
                "type": type(cause).__name__,
                "message": str(cause),
            }
        return json.dumps(log_entry)

    def _format_standard(self, record: logging.LogRecord) -> str:
        """格式化标准日志为 JSON."""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        return json.dumps(log_entry)


def configure_exception_logging() -> None:
    """配置异常日志处理器."""
    handler = logging.StreamHandler()
    handler.setFormatter(ExceptionJsonFormatter())

    logger = logging.getLogger("exception")
    logger.addHandler(handler)
    logger.setLevel(logging.ERROR)
```

### 3.6 异常上下文中间件

```python
# src/interfaces/api/middleware/exception_context.py

"""请求上下文注入中间件."""

import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


class ExceptionContextMiddleware(BaseHTTPMiddleware):
    """为每个请求注入唯一追踪ID."""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
```

### 3.7 错误码分配注册表

| 范围 | 分支 | 已分配编码 | 状态 |
|------|------|-----------|------|
| 000 | BaseException | 000（根类默认） | 正常 |
| 1XX | SystemException | 101 ConfigurationError, 102 NetworkError/MinIOConnectionError, 103 StorageError, 104 MessageBusError, 105 AuditError | 正常 |
| 2XX | BusinessException | 201 ValidationError/PasswordValidationError/BucketNameValidationError/EntityValidationError, 202 NotFoundError/MemoryNotFoundError/BucketNotFoundError/RoleNotFoundError, 203 ConflictError/MemoryVersionConflictError/RoleAlreadyExistsError/CannotDeleteRoleWithUsersError/VersionError, 204 PermissionDeniedError/MemoryAccessDeniedError/InsufficientTokenError, 205 AuthenticationError, 206 InvalidStateError/ComplianceLockError, 207 BusinessRuleViolationError/CannotDeleteSystemRoleError/EntityBusinessRuleError, 208 InvalidStateTransitionError/EntityStateTransitionError | 正常（同编码类语义一致；242-244 为实体专用子类） |
| 3XX | ExternalException | 301 ThirdPartyError/EmbeddingAPIError/EmbeddingResponseError/SandboxError/ContainerStartError/ExecutionError/ContainerStopError ⚠️碰撞, 302 TimeoutError/DataIntegrityError ⚠️碰撞, 303 ServiceUnavailableError/BackupError ⚠️碰撞, 304 EncryptionError ⚠️违规, 305 ContainerSecurityError ⚠️违规, 306 EmbeddingAPIError, 307 EmbeddingResponseError, 308 EmbeddingModelError | 存在碰撞和层次违规 |
| 5XX | BusinessException（gateway 子域 500-509） | 500 GatewayError, 501 GatewayRateLimitedError, 502 GatewayMalformedRequestError, 503 GatewayInjectionDetectedError, 504 GatewayPayloadTooLargeError, 505 GatewayLengthRequiredError | 正常（Story 7-3 新开；HTTP 400/429/400/403/413/411 全部显式注册于 `EXCEPTION_HTTP_MAP`） |
| 999 | UnknownError | 兜底 | 正常 |

**碰撞解决状态**：

1. **沙箱异常**（SandboxError/ContainerStartError/ExecutionError/ContainerStopError）→ ✅ 已分配独立编码 309-312
2. **安全服务异常**（IntrusionDetectionError~ContainerSecurityError 5 个类）→ 待解决：重新编码为 106-110（匹配 SystemException 的 1XX 范围），或重分类至 ExternalException

> **编码碰撞自动检测**：新增的 `test_code_ranges.py`（§3.3.3）在 CI 阶段自动检测编码碰撞、子域范围违规和非法跨子域继承，降低人工分配出错概率。

### 3.8 异常处理决策指南

#### 推荐使用集中处理器（默认）

所有新端点应让领域异常自然上浮到 `ExceptionHandlers`，由其自动完成 HTTP 映射、响应格式化和结构化日志记录。

适用场景：
- 领域异常从应用层传播到 API 边界
- 需要错误码（`code`）、上下文（`context`）、追踪ID（`request_id`）
- 需要结构化日志自动记录

#### 可接受手动 HTTPException 的场景

| 场景 | 原因 | 示例 |
|------|------|------|
| OAuth2 Bearer token 提取 | FastAPI 安全机制依赖 HTTPException 的 `WWW-Authenticate` header | `get_current_user_dependency` 中无 token 或 token 无效 |
| 请求级输入前验证 | 在进入领域逻辑之前快速拒绝 | 参数格式校验、必填字段检查 |
| 外部 API 契约约束 | 特定外部系统要求非标准响应格式 | 第三方回调、Webhook 确认 |

#### 不允许手动 HTTPException 的场景

- **捕获领域异常后 re-raise**：如 `except NotFoundError: raise HTTPException(404, ...)` — 丢失 `code`、`context`、`cause` 链
- **业务逻辑错误使用 HTTPException**：如 `HTTPException(403)` 代替 `PermissionDeniedError`
- **权限中间件使用 raw HTTPException**：如 `permission_middleware.py` 中 11 处直接 `raise HTTPException`

#### 标准错误响应 Schema

所有 API 错误响应应使用以下格式（由 `ExceptionHandlers` 统一生成）：

```json
{
    "error": {
        "code": "EXCEPTION_XXX",
        "message": "Human-readable message",
        "context": {}
    },
    "request_id": "uuid"
}
```

响应头：`X-Error-Code: EXCEPTION_XXX`、`X-Request-ID: uuid`

当前 5 个文件中的重复 `ErrorResponse(BaseModel)` 定义应合并到 `src/interfaces/api/schemas.py` 共享模块。

### 3.9 异常指标集成

#### 端口定义（应用层）

```python
# src/application/ports/exception_metrics_port.py

class ExceptionMetricsPort(Protocol):
    """异常指标采集端口定义.

    应用层定义此端口，基础设施层实现。
    接口层通过此接口记录异常指标。
    """

    def record_exception(self, exception_type: str, code: str | None = None) -> None: ...
```

#### 实现（基础设施层）

```python
# src/infrastructure/logging/exception_metrics_impl.py

@dataclass
class ExceptionMetricsImpl(ExceptionMetricsPort):
    """异常指标收集器（线程安全），支持 Prometheus 格式导出."""
    _counters: dict[str, int] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock)

    def record_exception(self, exception_type: str, code: str | None = None) -> None:
        key = f"{exception_type}:{code}" if code else exception_type
        with self._lock:
            self._counters[key] = self._counters.get(key, 0) + 1

    def collect(self) -> bytes: ...       # Prometheus 文本格式
    def collect_as_dict(self) -> dict: ... # 字典格式
    def reset(self) -> None: ...          # 测试用
```

全局单例通过 `get_exception_metrics()` 获取。

`ExceptionHandlers` 通过 `ExceptionMetricsPort` 在 `_handle_exception()` 和 `_handle_unexpected_error()` 中调用 `record_exception(type(exc).__name__, exc.code)` 完成指标采集。

### 3.10 事件处理器错误模式

系统使用死信队列（DLQ）处理事件消费失败：

- **端口定义**：`src/domain/ports/dead_letter_queue.py` — `DeadLetterQueue` Protocol（`enqueue`、`dequeue`）
- **内存实现**：`src/infrastructure/messaging/inmemory_dead_letter_queue.py` — 开发/测试用
- **持久化实现**：`src/infrastructure/messaging/outbox/postgres_dead_letter_queue.py` — 生产用

错误处理流程：

```
事件消费 → 捕获异常 → 增量 retry_count
    ├── retry_count < max_retries → 重新入队（指数退避+抖动）
    └── retry_count ≥ max_retries → 入 DLQ（记录失败原因）

重试策略（src/infrastructure/messaging/retry/retry_policy.py）：
    base_delay=1.0s, max_delay=60.0s, max_retries=3
    delay = min(base * 2^attempt * jitter, max_delay)
```

事件处理器中的异常应使用领域异常，确保 DLQ 元数据包含完整错误码和上下文信息。

### 3.11 领域实体验证异常

系统中 **186 处 `raise ValueError`** 已全量迁移为领域异常。新增三类实体专用异常：

#### 推荐模式

| 场景 | 推荐异常 | 编码 | HTTP | 适用位置 |
|------|---------|------|------|---------|
| 实体不变量验证（UUID/非空/枚举/数值范围） | `EntityValidationError` | EXCEPTION_242 | 400 | `validate()` / `__post_init__()` |
| 实体状态转换守卫（状态机方法） | `EntityStateTransitionError` | EXCEPTION_243 | 409 | `start()` / `complete()` / `fail()` / `recover()` 等 |
| 实体跨字段业务约束 | `EntityBusinessRuleError` | EXCEPTION_244 | 422 | `validate()` 中的跨字段约束 |
| 配置参数验证 | `ConfigurationError` | EXCEPTION_101 | 500 | `*.from_env()` / `validate()` |
| 应用层输入校验 | `ValidationError` | EXCEPTION_201 | 400 | 用例/服务输入验证 |

#### 迁移原则

- **禁止 `raise ValueError`**：所有验证失败使用领域异常
- **消息文本不变**：迁移仅改变异常类型和上下文，错误消息保持向后兼容
- **分批实施**：每个批次独立 PR，每批全量测试验证无回归

### 3.12 异常注册检查清单

> **适用范围：** 本清单针对「领域异常」—— 即定义在 `src/domain/exceptions/` 下、继承自 `DomainError`（别名 `BaseException`）的异常类。这类异常由 `ExceptionHandlers` 自动映射为 HTTP 响应，携带错误码（`EXCEPTION_NNN`）、上下文（`context`）和追踪 ID（`request_id`）。

#### 异常分类与处理策略（SISYS 全量）

| 类别 | 定义位置 | 根类型 | 处理方式 | 需遵循本清单？ |
|------|---------|--------|---------|:---:|
| **领域异常** | `src/domain/exceptions/` | `DomainError` | `ExceptionHandlers` 自动映射 HTTP + 记录指标 | ✅ 是 |
| **Python 内置异常** | 全系统禁止主动 `raise ValueError` | `Exception` | 不应出现（如出现则落入 `_handle_unexpected_error` → 500） | 🔴 禁止新增 |
| **FastAPI 异常** | `interfaces/api/` | `RequestValidationError` | `_handle_validation_error` → 400 | ❌ 否（框架原生） |
| **Pydantic 异常** | `interfaces/api/` | `PydanticValidationError` | `_handle_pydantic_error` → 422 | ❌ 否（框架原生） |
| **第三方 SDK 异常** | 外部库（`S3Error` 等） | 各 SDK 定义 | `ErrorMapper.map_*()` 映射为领域异常 | 🟡 仅映射规则 |
| **基础设施内部异常** | `infrastructure/` | `RuntimeError` 等 | 由调用方捕获后转为领域异常或记录日志 | 🟡 转为领域异常时是 |

> **关键决策规则：** 任何需要向 API 消费者传达的**业务/系统/外部错误**，必须定义为领域异常（遵循本清单）。仅在以下场景使用其他异常：
> - **OAuth2 Bearer token 提取**：必须用 `HTTPException(401, headers={"WWW-Authenticate": "Bearer"})`（FastAPI 安全机制要求）
> - **第三方 SDK 调用**：原始异常由 `ErrorMapper` 包装为领域异常后重新抛出
> - **禁止 `raise ValueError`**：所有验证失败使用领域异常（详见 [`sisys-value-error-refactor.md`](sisys-value-error-refactor.md)）

---

新增领域异常类时必须按三阶段依次完成。每阶段包含强制项（🔴）和建议项（🟡）。

---

#### 阶段 A：设计阶段（Task 0 — 规范先行）

> **原则**：异常是领域契约的一部分，须在 SDD 规范定义阶段完成设计，禁止在实现 Task 中临时拼凑。

| # | 强制 | 检查项 | 说明 |
|---|------|--------|------|
| A1 | 🔴 | **确定归属模块** | 按职责归入 `src/domain/exceptions/` 下适当模块（`system`/`business`/`external`/`storage`/`role`/`service`/`sandbox`/`embedding`/`permission`/`event`/`transfer`/`gateway`）．若现有模块均不匹配，评估是否新建模块 |
| A2 | 🔴 | **选择正确基类** | `SystemException`（1XX）用于基础设施故障；`BusinessException`（2XX）用于业务规则违反；`ExternalException`（3XX）用于外部服务错误．禁止直接继承 Python 内置 `Exception` |
| A3 | 🔴 | **分配唯一编码** | 从对应范围选取：系统 101-199、业务 201-299、外部 301-399．运行 `grep -r "EXCEPTION_NNN" src/domain/exceptions/` 验证无碰撞 |
| A4 | 🔴 | **设计构造器参数** | 携带领域上下文（如 `transfer_id`、`role_id`、`user_count`），避免仅含字符串消息．参数通过 `context` 字典暴露给 API 响应和结构化日志 |
| A5 | 🔴 | **设计错误消息** | 面向调用方（API 消费者/运维），包含资源标识但不泄露内部实现细节（如 SQL 语句、堆栈路径） |
| A6 | 🟡 | **评估二级编码** | 同一领域内多种失败模式时使用二级编码（参考 Google `domain+reason`、嵌入服务 306-308 模式），如 `EmbeddingAPIError(306)` / `EmbeddingResponseError(307)` |

#### 阶段 B：实现阶段（编码 Task）

| # | 强制 | 检查项 | 说明 |
|---|------|--------|------|
| B1 | 🔴 | **模块级导出** | 在所在模块的 `__all__` 列表中注册类名 |
| B2 | 🔴 | **包级重导出** | 在 `src/domain/exceptions/__init__.py` 中：添加 `from` 导入 → 加入 `__all__` → 按注释分组正确归类 |
| B3 | 🔴 | **Google 风格 docstring** | 包含 `Attributes:` 段（code/message/自定义属性），中文注释 |
| B4 | 🔴 | **EXCEPTION_HTTP_MAP 映射** | 在 `src/interfaces/api/exception_handlers.py` 的 `EXCEPTION_HTTP_MAP` 中添加条目，即使 MRO 回退可正确映射也应显式声明（优化精确匹配性能 + 文档清晰） |
| B5 | 🟡 | **ErrorMapper 映射** | 如异常包装外部 SDK 错误（MinIO/RabbitMQ/Redis），在 `src/infrastructure/messaging/error_mapper.py` 的相应 `*_ERROR_MAP` 字典中添加条目 |
| B6 | 🟡 | **事件通道配置** | 如异常触发死信队列（DLQ）重试/入队，在 `configs/event_channels.yaml` 中配置对应通道 |
| B7 | 🔴 | **禁止抑制注释** | 不得在异常定义中添加 `# noqa`、`# type: ignore`、`# pylint: disable` 等抑制注释．如 Ruff/MyPy 报错，必须通过代码修改解决根因 |

#### 阶段 C：验证阶段（质量门禁）

| # | 强制 | 检查项 | 说明 |
|---|------|--------|------|
| C1 | 🔴 | **编码唯一性 + 子域范围测试** | 运行 `pytest tests/unit/domain/exceptions/ -v`（含 `test_error_code_uniqueness.py` + `test_code_ranges.py`），确认编码唯一、子域范围正确、继承链合规 |
| C2 | 🔴 | **构造与 to_dict() 测试** | 在 `tests/unit/domain/exceptions/` 添加或更新测试：默认消息、自定义消息、`to_dict()` 输出结构、`cause` 链正确性 |
| C3 | 🔴 | **HTTP 映射测试** | 在 `tests/unit/interfaces/api/test_exception_handlers.py` 中：验证 `EXCEPTION_HTTP_MAP` 包含新异常类型、`_get_http_status` 返回正确状态码、HTTP 集成测试返回正确 JSON 结构 |
| C4 | 🔴 | **更新设计文档 + 编码注册** | 更新 §3.3.2 编码分配表、§3.7 错误码注册表、`_code_ranges.py` 的 `_CLASS_TO_SUBDOMAIN` 字典和 `CODE_RANGES` 表（如新增子域） |
| C5 | 🔴 | **更新 story-template.md** | 如新增异常模块或编码范围，同步更新故事模板中的领域异常清单（确保后续 Story 的 Task 0 规范定义包含新模块） |
| C6 | 🟡 | **BDD 验收场景** | 在 Story 的 Gherkin feature 文件中添加异常路径场景（如 `Scenario: 资源不存在返回 404`），确保异常传播的端到端行为被验收 |
| C7 | 🟡 | **指标告警阈值** | 如新异常代表关键故障模式，在 `src/infrastructure/logging/exception_metrics_impl.py` 中评估是否需要添加告警规则 |

---

#### 快速自检脚本

```bash
# 阶段 A: 编码碰撞 + 子域范围检查
grep -r "EXCEPTION_XXX" src/domain/exceptions/  # 替换 XXX 为目标编码
# 确认编码落在 _code_ranges.py 的子域范围内

# 阶段 B: 导出完整性检查
python -c "from src.domain.exceptions import NewErrorName; print('✅ 导入成功')"

# 阶段 C: 测试验证（编码唯一性 + 子域范围 + HTTP 映射）
poetry run pytest tests/unit/domain/exceptions/ -v
poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v -k "NewErrorName"
poetry run ruff check src/domain/exceptions/ src/interfaces/api/exception_handlers.py
```

---

## 4. 实施阶段

### 4.1 阶段一：基础设施

建立异常根类、三层体系、模块化文件、统一处理器、SDK 映射器、结构化日志。

### 4.2 阶段二：API/应用/基础设施层迁移

- 领域端口异常归类至新体系
- 应用层用例异常迁移
- 基础设施 SDK 错误统一映射

### 4.3 阶段三：完善与优化

结构化日志集成、异常监控指标实现、回归测试。

### 4.4 阶段四：残留清理与 ValueError 全量迁移（已完成）

- 错误码碰撞解决、共享 ErrorResponse 模型
- 手动 HTTPException → 领域异常（OAuth2 合法保留）
- ValueError → 领域异常全量迁移（186 处，116 文件变更，详见 [`sisys-value-error-refactor.md`](sisys-value-error-refactor.md)）
- 移除 `_handle_value_error` 兜底处理器

---

## 5. 文件变更清单（完整版）

### 新建文件

| 文件 | 操作 | 描述 |
|------|------|------|
| `src/domain/exceptions/__init__.py` | 新建 | 异常根类与三层异常体系（统一导出，127 行，42 符号） |
| `src/domain/exceptions/base_exceptions.py` | 新建 | BaseException, SystemException, BusinessException, ExternalException |
| `src/domain/exceptions/system_exceptions.py` | 新建 | ConfigurationError, NetworkError, StorageError, MessageBusError |
| `src/domain/exceptions/business_exceptions.py` | 新建 | ValidationError, NotFoundError, ConflictError, PermissionDeniedError, ... |
| `src/domain/exceptions/external_exceptions.py` | 新建 | ThirdPartyError, TimeoutError, ServiceUnavailableError, UnknownError |
| `src/domain/exceptions/service_exceptions.py` | 新建 | AuditError, PasswordValidationError, ComplianceLockError, IntrusionDetectionError, DataIntegrityError, BackupError, EncryptionError, ContainerSecurityError |
| `src/domain/exceptions/storage_exceptions.py` | 新建 | Memory*, Bucket*, MinIO* 等存储相关异常 |
| `src/domain/exceptions/role_exceptions.py` | 新建 | Role* 等角色管理异常 |
| `src/domain/exceptions/sandbox_exceptions.py` | 新建 | SandboxError, ContainerStartError, ExecutionError, ContainerStopError |
| `src/domain/exceptions/embedding_exceptions.py` | 新建 | EmbeddingAPIError(306), EmbeddingResponseError(307), EmbeddingModelError(308) |
| `src/domain/exceptions/permission_exceptions.py` | 新建 | InsufficientTokenError |
| `src/domain/exceptions/event_exceptions.py` | 新建 | VersionError |
| `src/interfaces/api/exception_handlers.py` | 新建 | FastAPI 统一异常处理器 |
| `src/interfaces/api/middleware/exception_context.py` | 新建 | 异常上下文中间件 |
| `src/infrastructure/messaging/error_mapper.py` | 新建 | SDK 错误映射器 |
| `src/infrastructure/logging/exception_logger.py` | 新建 | 结构化日志格式化器 |
| `src/infrastructure/logging/exception_metrics_impl.py` | 新建 | ExceptionMetricsPort 实现，Prometheus 格式导出 |
| `src/application/ports/exception_metrics_port.py` | 新建 | 异常指标采集端口定义（应用层 Protocol） |

### 删除文件

| 文件 | 操作 | 描述 |
|------|------|------|
| `src/domain/exceptions/legacy.py` | 删除 | 已拆分为 12 个模块化文件 |

### 修改文件（按优先级）

#### P0 - API 层异常迁移

| 文件 | 操作 | 描述 |
|------|------|------|
| `src/domain/ports/audit_service.py` | 修改 | AuditError → SystemException |
| `src/domain/ports/auth_service.py` | 修改 | AuthenticationError → BusinessException |
| `src/interfaces/api/auth.py` | 修改 | 移除 try/except，改用全局异常处理器（OAuth2 部分保留） |
| `src/infrastructure/security/permission_middleware.py` | 修改 | PermissionDeniedError → 新体系 |

#### P1 - 应用层异常迁移

| 文件 | 操作 | 描述 |
|------|------|------|
| `src/application/use_cases/role_management.py` | 修改 | 4个角色异常类 |
| `src/domain/ports/sandbox_executor.py` | 修改 | SandboxError 等 4 个 → ExternalException |
| `src/domain/services/memory_service.py` | 修改 | MemoryVersionConflictError → ConflictError |

#### P2 - 基础设施层异常迁移

| 文件 | 操作 | 描述 |
|------|------|------|
| `src/infrastructure/storage/minio/minio_manager.py` | 修改 | 使用 ErrorMapper.map_s3_error |
| `src/infrastructure/messaging/outbox/outbox.py` | 修改 | InvalidStateTransitionError → InvalidStateError |
| `src/infrastructure/messaging/event_store.py` | 修改 | VersionError → ConflictError |
| `src/domain/ports/password_validation_service.py` | 修改 | PasswordValidationError → ValidationError |
| `src/domain/ports/storage.py` | 修改 | ComplianceLockError → BusinessException |

#### P3 - 残留清理（已完成）

| 文件 | 操作 | 描述 |
|------|------|------|
| `src/infrastructure/security/permission_middleware.py` | 修改 | 替换 raw HTTPException 为领域异常 |
| `src/infrastructure/security/cross_border_transfer_service_impl.py` | 修改 | 迁移 TransferNotFoundError/TransferNotApprovedError 到领域层次 |
| `src/interfaces/api/auth.py` | 修改 | 移除非 OAuth2 场景的手动异常捕获 |
| `src/interfaces/api/crawler.py` | 修改 | 移除手动 HTTPException |
| `src/interfaces/api/audit.py` | 修改 | 移除手动 HTTPException |
| `src/interfaces/api/document_upload.py` | 修改 | 移除手动 HTTPException |
| `src/interfaces/api/equilibrium_security.py` | 修改 | 移除手动 HTTPException |
| `src/interfaces/api/schemas.py` | 新建 | 共享 ErrorResponse 模型（替代 5 处重复定义） |
| `src/composition_root.py` | 修改 | 修复 exception_metrics 注册路径 |
| `src/interfaces/api/exception_handlers.py` | 修改 | 集成 ExceptionMetricsPort、移除 ValueError 兜底处理器 |
| `src/domain/exceptions/service_exceptions.py` | 修改 | 解决 5 个类的层次违规/编码碰撞 |

---

## 6. 验收标准

| 标准 | 描述 | 当前状态 |
|------|------|----------|
| **集中管理** | 所有异常定义在 `src/domain/exceptions/` 下 | ✅ 已达标 |
| **层次清晰** | 三层异常体系（System/Business/External） | ✅ 已达标 |
| **错误码唯一** | 每个异常有唯一错误码，无碰撞 | ✅ 已达标（48 个编码全部唯一） |
| **HTTP 映射** | API 层自动根据异常类型返回正确 HTTP 状态码 | ✅ 已达标 |
| **日志规范** | 异常日志包含错误码、上下文、追踪ID | ✅ 已达标 |
| **向后兼容** | 遗留异常引用保持正常工作 | ✅ 已达标 |
| **SDK 映射** | MinIO、RabbitMQ、Redis 错误统一映射 | ✅ 已达标 |
| **覆盖率** | 异常处理分支覆盖率 ≥90% | ✅ 已达标 |
| **指标集成** | ExceptionHandlers 调用 record_exception() 记录异常指标 | ✅ 已达标 |
| **接口层一致性** | 所有 API 端点使用统一异常处理器，无手动 HTTPException（OAuth2 除外） | ✅ 已达标（仅 8 处 OAuth2 合法保留） |
| **共享响应模型** | 错误响应模型统一到 `src/interfaces/api/shared_models.py` | ✅ 已达标 |
| **无越界异常** | 所有异常继承自领域根类，无直接继承 Python 内置 Exception 的情况 | ✅ 已达标 |
| **ValueError 清零** | 全系统零 `raise ValueError`，所有验证使用领域异常（186 处全量迁移） | ✅ 已达标 |

---

## 7. 参考资料

- [Python Exception Hierarchy Best Practices](https://docs.python.org/3/library/exceptions.html)
- [Spring Exception Handling](https://spring.io/blog/2013/11/01/exception-handling-in-spring-mvc)
- [Embedding Service Exception Design](../../src/domain/exceptions/embedding_exceptions.py)（源码级文档，含二级编码设计说明）
- [Dead Letter Queue Protocol](../../src/domain/ports/dead_letter_queue.py)
- [ADR-XXX: 统一异常处理决策记录](./adr-unified-exception-handling.md) *(待创建)*
