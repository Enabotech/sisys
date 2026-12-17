"""exception_handlers 单元测试.

验证异常处理器正确映射领域异常到 HTTP 状态码，
正确处理请求验证错误、Pydantic 验证错误及未预期异常

Reference: src/interfaces/api/exception_handlers.py
"""

from __future__ import annotations

import asyncio
import re
from typing import Any
from unittest import mock
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import ValidationError as PydanticValidationError

from src.application.ports.exception_metrics_port import ExceptionMetricsPort
from src.domain.exceptions import (
    AgentConfigError,
    AgentEvaluationError,
    AgentNotFoundError,
    AgentProfileError,
    AgentRoleNotSupportedError,
    AgentWorkflowError,
    ArchiveConflictError,
    ArchiveNotFoundError,
    ArchiveStorageError,
    AuditError,
    AuthenticationError,
    BaseException,
    BrandTemplateStorageError,
    BrandTemplateValidationError,
    BucketNameValidationError,
    BucketNotFoundError,
    BusinessException,
    BusinessRuleViolationError,
    CannotDeleteRoleWithUsersError,
    CannotDeleteSystemRoleError,
    ChainOfThoughtValidationError,
    CheckpointCreationError,
    CheckpointIntegrityError,
    ChunkingError,
    ComplianceLockError,
    ConfigurationError,
    ConflictError,
    ContainerStartError,
    ContainerStopError,
    DataSourceError,
    DataSourceRateLimitError,
    DataSourceResponseError,
    DataSourceUnavailableError,
    DebateGenerationError,
    DebateLowDivergenceError,
    DebateSynthesisError,
    DictionaryEntryConflictError,
    DictionaryNotFoundError,
    DictionaryVersionConflictError,
    DocumentVersionConflictError,
    DomainError,
    DriftDetectionError,
    EntityBusinessRuleError,
    EntityExtractionError,
    EntityStateTransitionError,
    EntityValidationError,
    EvaluationHistoryError,
    EventPublishError,
    EvidenceValidationFailedError,
    ExecutionError,
    ExternalException,
    FinancialCalculationError,
    GatewayError,
    GatewayInjectionDetectedError,
    GatewayLengthRequiredError,
    GatewayMalformedRequestError,
    GatewayPayloadTooLargeError,
    GatewayRateLimitedError,
    HybridSearchError,
    InsufficientTokenError,
    InvalidStateError,
    InvalidStateTransitionError,
    IsolationAccessViolationError,
    IsolationLevelNotSupportedError,
    IsolationOperationForbiddenError,
    IsolationStateNotInitializedError,
    LayeredRetrievalError,
    LevelTransitionError,
    LLMAPIError,
    LLMConfigError,
    LLMResponseError,
    MemoryAccessDeniedError,
    MemoryNotFoundError,
    MemoryVersionConflictError,
    MessageBusError,
    MetadataValidationError,
    MinIOConnectionError,
    NetworkError,
    NotFoundError,
    OCRConnectionError,
    OCRProcessingError,
    PasswordValidationError,
    PdfRenderingError,
    PermissionDeniedError,
    PlanningExecutionError,
    PlanningNotFoundError,
    PlanningStateError,
    RelevanceEvaluationBlockedError,
    RelevanceEvaluationError,
    ReportEvidenceStorageError,
    ReportGenerationError,
    ReportStorageError,
    RerankError,
    RoleAlreadyExistsError,
    RoleNotFoundError,
    SandboxConfigurationError,
    SandboxError,
    SandboxImagePullError,
    SandboxQuotaExceededError,
    SandboxResourceLimitExceededError,
    SandboxTimeoutError,
    SAPBlackboardWriteError,
    SAPBusStateError,
    SAPTimeoutError,
    ServiceUnavailableError,
    SkillLoadError,
    SkillNotFoundError,
    StorageError,
    SummaryGenerationError,
    SummaryPerspectiveNotSupportedError,
    SystemException,
    ThirdPartyError,
    TimeoutError,
    ToolAlreadyExistsError,
    ToolChainCycleDetectedError,
    ToolChainDuplicateNodeError,
    ToolChainExecutionFailedError,
    ToolChainNodeNotFoundError,
    ToolChainNotFoundError,
    ToolExecutionFailedError,
    ToolExecutionRetryExhaustedError,
    ToolExecutionTimeoutError,
    ToolInputSchemaValidationError,
    ToolNotFoundError,
    ToolOutputSchemaValidationError,
    ToolResultValidationError,
    ToolSchemaCompatibilityError,
    ToolSchemaMissingError,
    ToolVersionAlreadyExistsError,
    ToolVersionNotFoundError,
    ToolVersionRollbackError,
    ToolVersionTrafficWeightError,
    TraceabilityError,
    TraceabilityNotFoundError,
    TransferNotApprovedError,
    TransferNotFoundError,
    UnknownError,
    UploadSessionExpiredError,
    ValidationError,
    ValidationFeedbackRetryExhaustedError,
    ValidityPeriodConflictError,
    VersionError,
)
from src.interfaces.api.exception_handlers import (
    EXCEPTION_HTTP_MAP,
    ExceptionHandlers,
    _get_http_status,
    build_domain_error_response,
    get_server_error_codes,
    register_exception_handlers,
)


async def _parse_json_response(resp):
    """从 JSONResponse 解析 JSON 内容."""
    import json

    return json.loads(resp.body.decode())


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def app() -> FastAPI:
    """创建注册了异常处理器的 FastAPI 应用."""
    application = FastAPI()
    register_exception_handlers(application)
    return application


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    """创建测试客户端."""
    return TestClient(app, raise_server_exceptions=False)


def _make_raising_route(exception: Exception):
    """创建一个抛出指定异常的路由工厂."""

    def route():
        raise exception

    return route


def _install_route(app: FastAPI, exception: Exception):
    """向 FastAPI 应用安装一个抛出异常的路由并返回 TestClient."""
    from fastapi import APIRouter

    router = APIRouter()
    router.get("/test")(lambda: (_ for _ in ()).throw(exception))
    # 使用显式抛出避免生成器 hack 的可读性问题
    # 重新用闭包实现
    exc = exception

    @router.get("/test")
    def raise_exc():
        raise exc

    app.include_router(router)


# ---------------------------------------------------------------------------
# EXCEPTION_HTTP_MAP 映射完整性
# ---------------------------------------------------------------------------


class TestExceptionHttpMap:
    """验证 EXCEPTION_HTTP_MAP 映射表的完整性和正确性."""

    def test_map_contains_all_expected_exception_types(self):
        """验证映射表包含所有关键异常类型."""
        # Story 6-6 两新异常延迟 import（类未落地时红=运行期 ImportError，收集期零错误——6-x 纪律）
        from src.domain.exceptions import CheckpointRecoveryError, RecoveryModeConflictError, SAPProtocolVersionError

        expected_types = {
            # 三层基类
            SystemException,
            BusinessException,
            ExternalException,
            # 系统级具体异常
            ConfigurationError,
            NetworkError,
            StorageError,
            MessageBusError,
            EventPublishError,
            MinIOConnectionError,
            # 业务级具体异常
            NotFoundError,
            PermissionDeniedError,
            AuthenticationError,
            ConflictError,
            ValidationError,
            InvalidStateError,
            InvalidStateTransitionError,
            BusinessRuleViolationError,
            # 实体验证异常
            EntityValidationError,
            EntityStateTransitionError,
            EntityBusinessRuleError,
            # 存储子域异常
            MemoryNotFoundError,
            BucketNotFoundError,
            MemoryVersionConflictError,
            BucketNameValidationError,
            UploadSessionExpiredError,
            MemoryAccessDeniedError,
            DocumentVersionConflictError,
            MetadataValidationError,
            ChunkingError,
            # 角色子域异常
            RoleNotFoundError,
            RoleAlreadyExistsError,
            CannotDeleteRoleWithUsersError,
            CannotDeleteSystemRoleError,
            # 服务子域异常
            PasswordValidationError,
            ComplianceLockError,
            # 权限子域异常
            InsufficientTokenError,
            # 事件子域异常
            VersionError,
            # 跨境传输子域异常
            TransferNotFoundError,
            TransferNotApprovedError,
            # 外部服务异常
            ThirdPartyError,
            TimeoutError,
            ServiceUnavailableError,
            SandboxError,
            ContainerStartError,
            ExecutionError,
            ContainerStopError,
            # Story 4.4 — Docker 沙箱执行新增 5 个异常
            SandboxImagePullError,  # 315
            SandboxTimeoutError,  # 316
            SandboxResourceLimitExceededError,  # 317
            SandboxQuotaExceededError,  # 318
            SandboxConfigurationError,  # 319
            # OCR 异常
            OCRConnectionError,
            OCRProcessingError,
            # LLM 异常
            LLMAPIError,
            LLMResponseError,
            LLMConfigError,
            # 实体抽取异常
            EntityExtractionError,
            # 重排序异常
            RerankError,
            # 检索相关性评估异常
            RelevanceEvaluationError,
            RelevanceEvaluationBlockedError,
            # 混合检索异常
            HybridSearchError,
            # 分层检索异常
            LayeredRetrievalError,
            LevelTransitionError,
            # 档案子域异常
            ArchiveNotFoundError,
            ArchiveConflictError,
            ArchiveStorageError,
            ValidityPeriodConflictError,
            # 词典管理异常
            DictionaryNotFoundError,
            DictionaryEntryConflictError,
            DictionaryVersionConflictError,
            # 摘要生成异常
            SummaryGenerationError,
            SummaryPerspectiveNotSupportedError,
            # 溯源异常
            TraceabilityError,
            TraceabilityNotFoundError,
            # 工具异常
            ToolNotFoundError,
            ToolAlreadyExistsError,
            ToolExecutionFailedError,
            ToolExecutionRetryExhaustedError,
            ToolExecutionTimeoutError,
            EvidenceValidationFailedError,
            SkillNotFoundError,
            SkillLoadError,
            ToolResultValidationError,
            # 工具链异常（Story 4.2 — DAG 工具链编排）
            ToolChainCycleDetectedError,
            ToolChainDuplicateNodeError,
            ToolChainNodeNotFoundError,
            ToolChainExecutionFailedError,
            ToolChainNotFoundError,  # 394 — Round 1 审查新增
            ToolInputSchemaValidationError,  # 395 — Story 4.3 工具入参 Schema 校验失败
            ToolOutputSchemaValidationError,  # 396 — Story 4.3 工具出参 Schema 校验失败
            ToolSchemaCompatibilityError,  # 397 — Story 4.3 Schema 版本兼容性冲突
            ToolSchemaMissingError,  # 398 — Story 4.3 Schema 缺失配置错误
            ValidationFeedbackRetryExhaustedError,  # 399 — Story 4.7 增强重试耗尽（终态不可行）
            ToolVersionNotFoundError,  # 430 — Story 4.6 版本不存在
            ToolVersionAlreadyExistsError,  # 431 — Story 4.6 重复注册
            ToolVersionTrafficWeightError,  # 432 — Story 4.6 权重/发布约束/并存冲突族
            ToolVersionRollbackError,  # 433 — Story 4.6 回滚状态冲突
            DataSourceError,  # 410 — Story 4.1b 数据源通用错误
            DataSourceUnavailableError,  # 411 — Story 4.1b 数据源不可用
            DataSourceRateLimitError,  # 412 — Story 4.1b 数据源限流
            DataSourceResponseError,  # 413 — Story 4.1b 响应解析失败
            DebateGenerationError,  # 420 — Story 4.5 辩论视角生成失败
            DebateSynthesisError,  # 421 — Story 4.5 风险视图合成失败
            DebateLowDivergenceError,  # 422 — Story 4.5 红蓝分化不足
            AgentConfigError,  # 440 — Story 5.1 Agent 配置资产无效
            AgentRoleNotSupportedError,  # 441 — Story 5.1 MVP 未开放角色
            AgentProfileError,  # 442 — Story 5.2 Agent 档案资产无效
            AgentNotFoundError,  # 443 — Story 5.2 Agent 不存在（404）
            AgentWorkflowError,  # 444 — Story 5.3 工作流阶段执行失败（500）
            ChainOfThoughtValidationError,  # 445 — Story 5.3 思维链完整性校验失败（500）
            IsolationLevelNotSupportedError,  # 446 — Story 5.4 隔离等级不支持（422）
            IsolationStateNotInitializedError,  # 447 — Story 5.4 隔离状态未初始化（404）
            IsolationAccessViolationError,  # 448 — Story 5.5 跨 Agent 私有资源访问越权（403）
            IsolationOperationForbiddenError,  # 449 — Story 5.5 隔离等级策略禁止操作（403）
            AgentEvaluationError,  # 450 — Story 5.8 评估管线执行失败（500）
            DriftDetectionError,  # 451 — Story 5.9 CUSUM 漂移检测执行失败（500）
            EvaluationHistoryError,  # 452 — Story 5.10 评估历史持久化执行失败（500——休眠映射）
            SAPTimeoutError,  # 460 — Story 5.11 SAP 请求-响应关联等待超时（504）
            SAPBusStateError,  # 461 — Story 5.11 SAP 总线状态违规（409）
            SAPBlackboardWriteError,  # 462 — Story 5.11 SAP 公共黑板写入失败（500）
            SAPProtocolVersionError,  # 463 — Story 7-6 SAP 协议版本不兼容（400）
            FinancialCalculationError,  # 470 — Story 5.12 财务计算失败（422）
            PlanningNotFoundError,  # 480 — Story 6.1 规划任务不存在（404）
            PlanningExecutionError,  # 481 — Story 6.1 规划执行失败终态（500）
            PlanningStateError,  # 482 — Story 6.1 状态机非法推进（409——已激活：重跑守卫 R1-5）
            CheckpointCreationError,  # 483 — Story 6.3 Checkpoint 五步编排强制环节失败（500）
            CheckpointIntegrityError,  # 484 — Story 6.3 完整性守卫/校验失败（409）
            CheckpointRecoveryError,  # 486 — Story 6.6 恢复执行编排强制环节失败（500）
            RecoveryModeConflictError,  # 487 — Story 6.6 模式强制执法拒绝（409）
            ReportGenerationError,  # 490 — Story 6.5a 报告数据源全缺（404）
            ReportStorageError,  # 491 — Story 6.5a 报告持久化失败（500）
            PdfRenderingError,  # 492 — Story 6.5b PDF 报告渲染失败（500）
            ReportEvidenceStorageError,  # 493 — Story 6.5b PDF 报告 L4 证据归档失败（500）
            BrandTemplateValidationError,  # 494 — Story 6.11 品牌模板校验伞形（400）
            BrandTemplateStorageError,  # 495 — Story 6.11 品牌配置持久化失败（500）
            # 网关异常族（Story 7-3——gateway 子域 500-505）
            GatewayError,
            GatewayRateLimitedError,
            GatewayMalformedRequestError,
            GatewayInjectionDetectedError,
            GatewayPayloadTooLargeError,
            GatewayLengthRequiredError,
            UnknownError,
        }
        assert set(EXCEPTION_HTTP_MAP.keys()) == expected_types

    def test_gateway_exception_http_map_values(self):
        """验证网关异常族六类值级映射（Story 7-3——改挂状态码即红）：兜底父类 400、429、400、403、413、411."""
        assert EXCEPTION_HTTP_MAP[GatewayError] == status.HTTP_400_BAD_REQUEST
        assert EXCEPTION_HTTP_MAP[GatewayRateLimitedError] == status.HTTP_429_TOO_MANY_REQUESTS
        assert EXCEPTION_HTTP_MAP[GatewayMalformedRequestError] == status.HTTP_400_BAD_REQUEST
        assert EXCEPTION_HTTP_MAP[GatewayInjectionDetectedError] == status.HTTP_403_FORBIDDEN
        assert EXCEPTION_HTTP_MAP[GatewayPayloadTooLargeError] == status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
        assert EXCEPTION_HTTP_MAP[GatewayLengthRequiredError] == status.HTTP_411_LENGTH_REQUIRED

    def test_checkpoint_exception_http_map_values(self):
        """验证 483→500 / 484→409 值级映射（Story 6.3——改挂状态码即红）。"""
        assert EXCEPTION_HTTP_MAP[CheckpointCreationError] == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert EXCEPTION_HTTP_MAP[CheckpointIntegrityError] == status.HTTP_409_CONFLICT

    def test_recovery_exception_http_map_values(self):
        """验证 486→500 / 487→409 值级映射（Story 6.6——改挂状态码即红）。"""
        from src.domain.exceptions import CheckpointRecoveryError, RecoveryModeConflictError

        assert EXCEPTION_HTTP_MAP[CheckpointRecoveryError] == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert EXCEPTION_HTTP_MAP[RecoveryModeConflictError] == status.HTTP_409_CONFLICT

    def test_system_exception_maps_to_500(self):
        """验证系统级异常映射到 500."""
        assert EXCEPTION_HTTP_MAP[SystemException] == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_business_exception_maps_to_400(self):
        """验证业务级异常映射到 400."""
        assert EXCEPTION_HTTP_MAP[BusinessException] == status.HTTP_400_BAD_REQUEST

    def test_external_exception_maps_to_502(self):
        """验证外部服务异常映射到 502."""
        assert EXCEPTION_HTTP_MAP[ExternalException] == status.HTTP_502_BAD_GATEWAY

    def test_not_found_maps_to_404(self):
        """验证 NotFoundError 映射到 404."""
        assert EXCEPTION_HTTP_MAP[NotFoundError] == status.HTTP_404_NOT_FOUND

    def test_permission_denied_maps_to_403(self):
        """验证 PermissionDeniedError 映射到 403."""
        assert EXCEPTION_HTTP_MAP[PermissionDeniedError] == status.HTTP_403_FORBIDDEN

    def test_authentication_error_maps_to_401(self):
        """验证 AuthenticationError 映射到 401."""
        assert EXCEPTION_HTTP_MAP[AuthenticationError] == status.HTTP_401_UNAUTHORIZED

    def test_conflict_maps_to_409(self):
        """验证 ConflictError 映射到 409."""
        assert EXCEPTION_HTTP_MAP[ConflictError] == status.HTTP_409_CONFLICT

    def test_validation_error_maps_to_400(self):
        """验证 ValidationError 映射到 400."""
        assert EXCEPTION_HTTP_MAP[ValidationError] == status.HTTP_400_BAD_REQUEST

    def test_invalid_state_maps_to_409(self):
        """验证 InvalidStateError 映射到 409."""
        assert EXCEPTION_HTTP_MAP[InvalidStateError] == status.HTTP_409_CONFLICT

    def test_invalid_state_transition_maps_to_409(self):
        """验证 InvalidStateTransitionError 映射到 409."""
        assert EXCEPTION_HTTP_MAP[InvalidStateTransitionError] == status.HTTP_409_CONFLICT

    def test_business_rule_violation_maps_to_422(self):
        """验证 BusinessRuleViolationError 映射到 422."""
        assert EXCEPTION_HTTP_MAP[BusinessRuleViolationError] == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_third_party_maps_to_502(self):
        """验证 ThirdPartyError 映射到 502."""
        assert EXCEPTION_HTTP_MAP[ThirdPartyError] == status.HTTP_502_BAD_GATEWAY

    def test_network_error_maps_to_500(self):
        """验证 NetworkError 映射到 500."""
        assert EXCEPTION_HTTP_MAP[NetworkError] == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_storage_error_maps_to_500(self):
        """验证 StorageError 映射到 500."""
        assert EXCEPTION_HTTP_MAP[StorageError] == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_message_bus_maps_to_500(self):
        """验证 MessageBusError 映射到 500."""
        assert EXCEPTION_HTTP_MAP[MessageBusError] == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_configuration_error_maps_to_500(self):
        """验证 ConfigurationError 映射到 500."""
        assert EXCEPTION_HTTP_MAP[ConfigurationError] == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_sandbox_error_maps_to_502(self):
        """验证 SandboxError 映射到 502."""
        assert EXCEPTION_HTTP_MAP[SandboxError] == status.HTTP_502_BAD_GATEWAY

    def test_timeout_error_maps_to_504(self):
        """验证 TimeoutError 映射到 504."""
        assert EXCEPTION_HTTP_MAP[TimeoutError] == status.HTTP_504_GATEWAY_TIMEOUT

    def test_service_unavailable_maps_to_503(self):
        """验证 ServiceUnavailableError 映射到 503."""
        assert EXCEPTION_HTTP_MAP[ServiceUnavailableError] == status.HTTP_503_SERVICE_UNAVAILABLE

    def test_unknown_error_maps_to_500(self):
        """验证 UnknownError 映射到 500."""
        assert EXCEPTION_HTTP_MAP[UnknownError] == status.HTTP_500_INTERNAL_SERVER_ERROR


# ---------------------------------------------------------------------------
# _get_http_status 函数
# ---------------------------------------------------------------------------


class TestGetHttpStatus:
    """验证 _get_http_status 状态码查找逻辑."""

    def test_exact_type_match_returns_mapped_status(self):
        """验证精确类型匹配返回映射的状态码."""
        exc = NotFoundError("test")
        assert _get_http_status(exc) == status.HTTP_404_NOT_FOUND

    def test_isinstance_fallback_for_subclass(self):
        """验证子类通过 isinstance 回退机制匹配父类映射.

         ContainerStartError 继承自 SandboxError（在 EXCEPTION_HTTP_MAP 中），
        但自身不在映射表中，应通过 isinstance 回退找到 SandboxError 的映射
        """
        from src.domain.exceptions.sandbox_exceptions import ContainerStartError

        exc = ContainerStartError("container failed to start")
        assert _get_http_status(exc) == status.HTTP_502_BAD_GATEWAY

    def test_unknown_exception_returns_500(self):
        """验证未映射的异常类型返回 500."""

        class UnmappedException(BaseException):
            pass

        exc = UnmappedException("nobody knows me")
        assert _get_http_status(exc) == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_exact_match_takes_priority_over_isinstance(self):
        """验证精确类型匹配优先于 isinstance 回退.

        ConflictError 同时是 ConflictError 和 BusinessException 的实例
        精确匹配 ConflictError 应返回 409 而非 400
        """
        exc = ConflictError("conflict")
        assert _get_http_status(exc) == status.HTTP_409_CONFLICT

    def test_base_exception_subclass_without_exact_match(self):
        """验证不在映射表中的 BaseException 子类通过 isinstance 回退.

        AuditError 继承自 SystemException，自身不在 EXCEPTION_HTTP_MAP 中
        """
        from src.domain.exceptions.service_exceptions import AuditError

        exc = AuditError("audit failure")
        # AuditError 是 SystemException 子类
        assert _get_http_status(exc) == status.HTTP_500_INTERNAL_SERVER_ERROR


# ---------------------------------------------------------------------------
# 领域异常 HTTP 集成测试（每种异常类型）
# ---------------------------------------------------------------------------


class TestDomainExceptionHttpIntegration:
    """通过 FastAPI TestClient 验证每种领域异常的 HTTP 响应."""

    def _make_app_with_exc(self, exc: BaseException) -> TestClient:
        """创建包含异常抛出路由的测试应用."""
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/test")
        def route():
            raise exc

        return TestClient(app, raise_server_exceptions=False)

    def test_system_exception_returns_500(self):
        """验证 SystemException 返回 500."""
        client = self._make_app_with_exc(SystemException("system failure"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_business_exception_returns_400(self):
        """验证 BusinessException 返回 400."""
        client = self._make_app_with_exc(BusinessException("business error"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_external_exception_returns_502(self):
        """验证 ExternalException 返回 502."""
        client = self._make_app_with_exc(ExternalException("external error"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_502_BAD_GATEWAY

    def test_not_found_returns_404(self):
        """验证 NotFoundError 返回 404."""
        client = self._make_app_with_exc(NotFoundError("resource missing"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_permission_denied_returns_403(self):
        """验证 PermissionDeniedError 返回 403."""
        client = self._make_app_with_exc(PermissionDeniedError("no access"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_authentication_error_returns_401_with_www_authenticate(self):
        """验证 AuthenticationError 返回 401（含 WWW-Authenticate header）。"""
        client = self._make_app_with_exc(AuthenticationError("bad credentials"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp.headers.get("www-authenticate", "").lower() == "bearer"
        assert resp.headers.get("x-error-code", "") == "EXCEPTION_205"

    @pytest.mark.parametrize(
        "case,expected_status,expected_code",
        [
            ("rate-limited", status.HTTP_429_TOO_MANY_REQUESTS, "EXCEPTION_501"),
            ("malformed", status.HTTP_400_BAD_REQUEST, "EXCEPTION_502"),
            ("injection", status.HTTP_403_FORBIDDEN, "EXCEPTION_503"),
            ("payload-too-large", status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "EXCEPTION_504"),
            ("length-required", status.HTTP_411_LENGTH_REQUIRED, "EXCEPTION_505"),
        ],
    )
    def test_gateway_exceptions_render_status_and_code(self, case, expected_status, expected_code):
        """网关异常族经统一处理器渲染：状态码与 X-Error-Code / error.code 逐一对应（Story 7-3）."""
        exc = {
            "rate-limited": lambda: GatewayRateLimitedError(
                tier="user", limit=5, retry_after=60, reset_at="2026-12-05T00:01:00Z"
            ),
            "malformed": lambda: GatewayMalformedRequestError(stage="path_validation"),
            "injection": GatewayInjectionDetectedError,
            "payload-too-large": lambda: GatewayPayloadTooLargeError(limit=2097152),
            "length-required": lambda: GatewayLengthRequiredError(limit=2097152),
        }[case]()
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.status_code == expected_status
        assert resp.headers.get("x-error-code", "") == expected_code
        body = resp.json()
        assert body["error"]["code"] == expected_code
        assert body["error"]["context"] == exc.context
        assert "request_id" in body

    def test_conflict_returns_409(self):
        """验证 ConflictError 返回 409."""
        client = self._make_app_with_exc(ConflictError("duplicate"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_409_CONFLICT

    def test_validation_error_returns_400(self):
        """验证 ValidationError 返回 400."""
        client = self._make_app_with_exc(ValidationError("invalid input"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_invalid_state_returns_409(self):
        """验证 InvalidStateError 返回 409."""
        client = self._make_app_with_exc(InvalidStateError("bad state"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_409_CONFLICT

    def test_invalid_state_transition_returns_409(self):
        """验证 InvalidStateTransitionError 返回 409."""
        exc = InvalidStateTransitionError("PENDING", "COMPLETED")
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_409_CONFLICT

    def test_business_rule_violation_returns_422(self):
        """验证 BusinessRuleViolationError 返回 422."""
        client = self._make_app_with_exc(BusinessRuleViolationError("rule broken"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_entity_validation_error_returns_400(self):
        """验证 EntityValidationError 返回 400."""
        client = self._make_app_with_exc(
            EntityValidationError(
                message="agent_id must be a valid UUID",
                context={"entity": "Agent", "field": "agent_id"},
            )
        )
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        data = resp.json()
        assert data["error"]["code"] == "EXCEPTION_242"

    def test_entity_state_transition_error_returns_409(self):
        """验证 EntityStateTransitionError 返回 409."""
        client = self._make_app_with_exc(
            EntityStateTransitionError(
                from_status="running",
                to_status="running",
                message="Agent is already running",
            )
        )
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_409_CONFLICT
        data = resp.json()
        assert data["error"]["code"] == "EXCEPTION_243"

    def test_entity_business_rule_error_returns_422(self):
        """验证 EntityBusinessRuleError 返回 422."""
        client = self._make_app_with_exc(
            EntityBusinessRuleError(
                message="total_tokens must equal prompt + completion",
                context={"rule": "token_sum_invariant"},
            )
        )
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        data = resp.json()
        assert data["error"]["code"] == "EXCEPTION_244"

    def test_metadata_validation_error_returns_422(self):
        """验证 MetadataValidationError 返回 422."""
        from uuid import uuid4

        from src.domain.exceptions.storage_exceptions import MetadataValidationError

        client = self._make_app_with_exc(
            MetadataValidationError(
                document_id=uuid4(),
                missing_fields=["license", "source"],
            )
        )
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        data = resp.json()
        assert data["error"]["code"] == "EXCEPTION_217"
        assert "license" in data["error"]["context"]["missing_fields"]

    def test_third_party_returns_502(self):
        """验证 ThirdPartyError 返回 502."""
        client = self._make_app_with_exc(ThirdPartyError("ext service down"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_502_BAD_GATEWAY

    def test_network_error_returns_500(self):
        """验证 NetworkError 返回 500."""
        client = self._make_app_with_exc(NetworkError("network down"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_storage_error_returns_500(self):
        """验证 StorageError 返回 500."""
        client = self._make_app_with_exc(StorageError("disk full"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_message_bus_returns_500(self):
        """验证 MessageBusError 返回 500."""
        client = self._make_app_with_exc(MessageBusError("bus offline"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_configuration_error_returns_500(self):
        """验证 ConfigurationError 返回 500."""
        client = self._make_app_with_exc(ConfigurationError("bad config"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_sandbox_error_returns_502(self):
        """验证 SandboxError 返回 502."""
        client = self._make_app_with_exc(SandboxError("sandbox crash"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_502_BAD_GATEWAY

    def test_timeout_returns_504(self):
        """验证 TimeoutError 返回 504."""
        client = self._make_app_with_exc(TimeoutError("timed out"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_504_GATEWAY_TIMEOUT

    def test_service_unavailable_returns_503(self):
        """验证 ServiceUnavailableError 返回 503."""
        client = self._make_app_with_exc(ServiceUnavailableError("unavailable"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE

    def test_unknown_error_returns_500(self):
        """验证 UnknownError 返回 500."""
        client = self._make_app_with_exc(UnknownError("mystery"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


# ---------------------------------------------------------------------------
# _handle_exception 响应结构
# ---------------------------------------------------------------------------


class TestHandleExceptionResponse:
    """验证 _handle_exception 返回的 JSON 响应结构."""

    def _make_app_with_exc(self, exc: BaseException) -> TestClient:
        """创建包含异常抛出路由的测试应用."""
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/test")
        def route():
            raise exc

        return TestClient(app, raise_server_exceptions=False)

    def test_response_has_error_and_request_id(self):
        """验证响应包含 error 和 request_id 字段."""
        client = self._make_app_with_exc(NotFoundError("not found"))
        resp = client.get("/test")
        body = resp.json()
        assert "error" in body
        assert "request_id" in body

    def test_error_dict_contains_code_message_context(self):
        """验证 error 字典包含 code/message/context."""
        client = self._make_app_with_exc(NotFoundError("resource x"))
        resp = client.get("/test")
        error = resp.json()["error"]
        assert error["code"] == "EXCEPTION_202"
        assert "not found" in error["message"].lower() or error["message"]
        assert "context" in error

    def test_x_error_code_header(self):
        """验证响应包含 X-Error-Code 头."""
        client = self._make_app_with_exc(NotFoundError("gone"))
        resp = client.get("/test")
        assert "x-error-code" in resp.headers
        assert resp.headers["x-error-code"] == "EXCEPTION_202"

    def test_request_id_from_request_state(self):
        """验证 request_id 来自 request.state.request_id."""
        app = FastAPI()
        register_exception_handlers(app)

        @app.middleware("http")
        async def set_request_id(request, call_next):

            request.state.request_id = "req-test-123"
            response = await call_next(request)
            return response

        @app.get("/test")
        def route():
            raise NotFoundError("missing")

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/test")
        assert resp.json()["request_id"] == "req-test-123"

    def test_request_id_defaults_to_unknown(self):
        """验证未设置 request_id 时默认为 'unknown'."""
        client = self._make_app_with_exc(NotFoundError("missing"))
        resp = client.get("/test")
        assert resp.json()["request_id"] == "unknown"

    def test_cause_included_in_error_dict(self):
        """验证异常的 cause 字段被序列化到响应中."""
        root_cause = ValueError("db connection refused")
        exc = StorageError("storage failed", cause=root_cause)
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        error = resp.json()["error"]
        assert "cause" in error
        assert error["cause"]["type"] == "ValueError"
        assert "db connection refused" in error["cause"]["message"]


# ---------------------------------------------------------------------------
# AuthenticationError locked 特殊处理
# ---------------------------------------------------------------------------


class TestAuthenticationErrorLocked:
    """验证 AuthenticationError 的 locked 状态特殊处理."""

    def _make_app_with_exc(self, exc: AuthenticationError) -> TestClient:
        """创建包含异常抛出路由的测试应用."""
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/test")
        def route():
            raise exc

        return TestClient(app, raise_server_exceptions=False)

    def test_locked_returns_423(self):
        """验证 locked AuthenticationError 返回 423 LOCKED."""
        exc = AuthenticationError("account locked", context={"locked": True})
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_423_LOCKED

    def test_locked_response_message(self):
        """验证 locked 响应的 message 为 'Account is locked'."""
        exc = AuthenticationError("any", context={"locked": True})
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.json()["error"]["message"] == "Account is locked"

    def test_locked_includes_context(self):
        """验证 locked 响应包含原始 context."""
        ctx = {"locked": True, "attempts": 5}
        exc = AuthenticationError("locked out", context=ctx)
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        body = resp.json()
        assert body["error"]["context"]["locked"] is True
        assert body["error"]["context"]["attempts"] == 5

    def test_locked_includes_x_error_code_header(self):
        """验证 locked 响应包含 X-Error-Code 头."""
        exc = AuthenticationError("locked", context={"locked": True})
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.headers["x-error-code"] == "EXCEPTION_205"

    def test_unlocked_authentication_error_returns_401(self):
        """验证未 locked 的 AuthenticationError 返回 401."""
        exc = AuthenticationError("wrong password")
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_authentication_error_with_empty_context_returns_401(self):
        """验证 context 为空字典的 AuthenticationError 返回 401."""
        exc = AuthenticationError("bad token", context={})
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_authentication_error_with_none_context_returns_401(self):
        """验证 context 为 None 的 AuthenticationError 返回 401."""
        exc = AuthenticationError("bad token")
        exc.context = None
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# to_dict() 失败回退
# ---------------------------------------------------------------------------


class TestToDictFailureFallback:
    """验证 to_dict() 抛出异常时的回退处理."""

    def _make_app_with_exc(self, exc: BaseException) -> TestClient:
        """创建包含异常抛出路由的测试应用."""
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/test")
        def route():
            raise exc

        return TestClient(app, raise_server_exceptions=False)

    def test_to_dict_failure_returns_fallback_code(self):
        """验证 to_dict() 失败时使用异常的 code 属性作为回退."""
        exc = NotFoundError("missing")

        def broken_to_dict():
            raise RuntimeError("serialization failed")

        exc.to_dict = broken_to_dict
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        error = resp.json()["error"]
        assert error["code"] == "EXCEPTION_202"

    def test_to_dict_failure_returns_str_message(self):
        """验证 to_dict() 失败时使用 str(exc) 的前 500 字符."""
        exc = NotFoundError("resource gone")

        def broken_to_dict():
            raise RuntimeError("boom")

        exc.to_dict = broken_to_dict
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        error = resp.json()["error"]
        assert "resource gone" in error["message"]

    def test_to_dict_failure_returns_empty_context(self):
        """验证 to_dict() 失败且无 context 时回退为空字典."""
        exc = NotFoundError("missing")
        exc.context = None

        def broken_to_dict():
            raise RuntimeError("boom")

        exc.to_dict = broken_to_dict
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        error = resp.json()["error"]
        assert error["context"] == {}

    def test_to_dict_failure_with_cause(self):
        """验证 to_dict() 失败且异常有 cause 时，回退序列化 cause."""
        root = ValueError("original error")
        exc = StorageError("storage fail", cause=root)

        def broken_to_dict():
            raise RuntimeError("serialization failed")

        exc.to_dict = broken_to_dict
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        error = resp.json()["error"]
        assert "cause" in error
        assert error["cause"]["type"] == "ValueError"
        assert "original error" in error["cause"]["message"]

    def test_to_dict_failure_with_no_code_uses_default(self):
        """验证 to_dict() 失败且异常 code 为 None 时使用 EXCEPTION_999 回退."""
        exc = BaseException("unknown issue")
        exc.code = None

        def broken_to_dict():
            raise RuntimeError("boom")

        exc.to_dict = broken_to_dict
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        error = resp.json()["error"]
        assert error["code"] == "EXCEPTION_999"

    def test_to_dict_failure_message_truncated_to_500(self):
        """验证 to_dict() 失败时超长消息被截断到 500 字符."""
        long_message = "x" * 1000
        exc = NotFoundError(long_message)

        def broken_to_dict():
            raise RuntimeError("boom")

        exc.to_dict = broken_to_dict
        client = self._make_app_with_exc(exc)
        resp = client.get("/test")
        error = resp.json()["error"]
        assert len(error["message"]) <= 500


# ---------------------------------------------------------------------------
# 共享错误响应构造 build_domain_error_response（异常处理器与网关中间件共用）
# ---------------------------------------------------------------------------


def _make_state_request(request_id: str) -> MagicMock:
    """创建携带 request_id 状态的 mock Request 对象."""
    request = MagicMock()
    request.state.request_id = request_id
    return request


def _body_of(resp: JSONResponse) -> dict[str, Any]:
    """同步解析 JSONResponse 的响应体."""
    return asyncio.run(_parse_json_response(resp))


class TestBuildDomainErrorResponse:
    """验证共享错误响应构造 build_domain_error_response 的错误体、响应头与计数."""

    def test_body_mirrors_to_dict_with_request_id(self):
        """验证错误体为 {error: to_dict(), request_id}，状态码取自映射表."""
        exc = NotFoundError("resource x")
        resp = build_domain_error_response(exc, "req-shared-7")
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        assert _body_of(resp) == {"error": exc.to_dict(), "request_id": "req-shared-7"}

    def test_x_error_code_header(self):
        """验证响应头携带 X-Error-Code."""
        resp = build_domain_error_response(NotFoundError("gone"), "req-shared-1")
        assert resp.headers["x-error-code"] == "EXCEPTION_202"

    def test_x_error_code_falls_back_when_code_missing(self):
        """验证异常 code 为空时 X-Error-Code 回退为 EXCEPTION_999."""
        exc = BaseException("unknown issue")
        exc.code = None
        resp = build_domain_error_response(exc, "req-shared-1")
        assert resp.headers["x-error-code"] == "EXCEPTION_999"

    def test_401_adds_www_authenticate_bearer(self):
        """验证 401 响应携带 WWW-Authenticate: Bearer."""
        resp = build_domain_error_response(AuthenticationError("bad token"), "req-shared-1")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp.headers["www-authenticate"] == "Bearer"

    def test_non_401_has_no_www_authenticate(self):
        """验证非 401 响应不带 WWW-Authenticate."""
        resp = build_domain_error_response(NotFoundError("gone"), "req-shared-1")
        assert "www-authenticate" not in resp.headers

    def test_429_with_positive_integer_retry_after_adds_retry_after_header(self):
        """验证 429 且 context.retry_after 为正整数时追加 Retry-After（值与 context 相等）."""
        exc = GatewayRateLimitedError(tier="ip", limit=100, retry_after=30, reset_at="2026-12-05T00:01:00Z")
        resp = build_domain_error_response(exc, "req-shared-1")
        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert resp.headers["retry-after"] == "30"
        assert resp.headers["x-error-code"] == "EXCEPTION_501"

    def test_429_without_retry_after_has_no_header(self):
        """验证 429 但 context 无 retry_after 时不带 Retry-After（既有出站限流语义不变）."""
        resp = build_domain_error_response(DataSourceRateLimitError("newsapi quota"), "req-shared-1")
        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert "retry-after" not in resp.headers

    @pytest.mark.parametrize("retry_after", [0, -5, "30", 1.5, True, None])
    def test_429_with_non_positive_integer_retry_after_has_no_header(self, retry_after):
        """验证 retry_after 非正整数（零/负/字符串/浮点/布尔/None）时不带 Retry-After."""
        exc = DataSourceRateLimitError("quota", context={"retry_after": retry_after})
        resp = build_domain_error_response(exc, "req-shared-1")
        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert "retry-after" not in resp.headers

    def test_non_429_with_retry_after_has_no_header(self):
        """验证非 429 响应即使 context 含 retry_after 也不带 Retry-After."""
        exc = ValidationError("bad", context={"retry_after": 5})
        resp = build_domain_error_response(exc, "req-shared-1")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "retry-after" not in resp.headers

    def test_to_dict_failure_falls_back_to_manual_serialization(self):
        """验证 to_dict() 抛错时回退为手工序列化（code/消息/context/cause）."""
        exc = StorageError("storage fail", cause=ValueError("original error"))

        def broken_to_dict():
            raise RuntimeError("serialization failed")

        exc.to_dict = broken_to_dict
        resp = build_domain_error_response(exc, "req-shared-1")
        error = _body_of(resp)["error"]
        assert error["code"] == "EXCEPTION_103"
        assert error["message"] == "storage fail"
        assert error["context"] == {}
        assert error["cause"] == {"type": "ValueError", "message": "original error"}

    def test_metrics_records_exception_once_with_type_and_code(self):
        """验证传入 metrics 时按（类型名, code）计数恰一次."""
        metrics = mock.Mock(spec=ExceptionMetricsPort)
        build_domain_error_response(NotFoundError("x"), "req-shared-1", metrics=metrics)
        metrics.record_exception.assert_called_once_with("NotFoundError", "EXCEPTION_202")

    def test_metrics_none_does_not_record(self):
        """验证未提供 metrics 时正常构造、不计数."""
        resp = build_domain_error_response(NotFoundError("x"), "req-shared-1", metrics=None)
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_metrics_records_none_code_when_code_missing(self):
        """验证异常 code 为空时以 None 计数（与处理器既有口径一致；BaseException 别名的类真名为 DomainError）."""
        exc = BaseException("unknown issue")
        exc.code = None
        metrics = mock.Mock(spec=ExceptionMetricsPort)
        build_domain_error_response(exc, "req-shared-1", metrics=metrics)
        metrics.record_exception.assert_called_once_with("DomainError", None)


class TestHandlerUsesSharedBuilder:
    """验证 _handle_exception 经共享构造函数产出响应且每个异常只计数一次."""

    def _app_with_route(self, exc: BaseException, metrics: ExceptionMetricsPort | None = None) -> FastAPI:
        """创建注册了异常处理器与异常抛出路由的应用."""
        app = FastAPI()
        register_exception_handlers(app, metrics)

        @app.get("/test")
        def route():
            raise exc

        return app

    def test_handler_delegates_to_shared_builder(self):
        """验证处理器把领域异常交给共享构造函数，HTTP 响应体即其产物."""
        from src.interfaces.api import exception_handlers as module

        app = self._app_with_route(NotFoundError("delegated"))
        with mock.patch.object(module, "build_domain_error_response", wraps=module.build_domain_error_response) as spy:
            resp = TestClient(app, raise_server_exceptions=False).get("/test")

        spy.assert_called_once()
        raised, request_id = spy.call_args.args
        assert isinstance(raised, NotFoundError)
        assert request_id == "unknown"
        assert spy.call_args.kwargs["metrics"] is None
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        rebuilt = build_domain_error_response(raised, request_id, **spy.call_args.kwargs)
        assert resp.json() == _body_of(rebuilt)

    def test_handler_passes_metrics_and_records_exactly_once(self):
        """验证处理器以关键字实参传入 metrics，且每个异常只计数一次（不双计）."""
        from src.interfaces.api import exception_handlers as module

        metrics = mock.Mock(spec=ExceptionMetricsPort)
        app = self._app_with_route(NotFoundError("once"), metrics)
        with mock.patch.object(module, "build_domain_error_response", wraps=module.build_domain_error_response) as spy:
            TestClient(app, raise_server_exceptions=False).get("/test")

        assert spy.call_args.kwargs["metrics"] is metrics
        metrics.record_exception.assert_called_once_with("NotFoundError", "EXCEPTION_202")

    def test_locked_branch_keeps_own_response_and_single_count(self):
        """验证 HTTP 423 Locked 分支不经共享构造函数，且仍只计数一次."""
        from src.interfaces.api import exception_handlers as module

        metrics = mock.Mock(spec=ExceptionMetricsPort)
        exc = AuthenticationError("locked", context={"locked": True})
        app = self._app_with_route(exc, metrics)
        with mock.patch.object(module, "build_domain_error_response", wraps=module.build_domain_error_response) as spy:
            resp = TestClient(app, raise_server_exceptions=False).get("/test")

        spy.assert_not_called()
        assert resp.status_code == status.HTTP_423_LOCKED
        metrics.record_exception.assert_called_once_with("AuthenticationError", "EXCEPTION_205")

    def test_429_renders_retry_after_through_http(self):
        """验证 429 领域异常经 HTTP 路径携带 Retry-After 与 X-Error-Code."""
        exc = GatewayRateLimitedError(tier="user", limit=5, retry_after=12, reset_at="2026-12-05T00:01:00Z")
        resp = TestClient(self._app_with_route(exc), raise_server_exceptions=False).get("/test")
        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert resp.headers["retry-after"] == "12"
        assert resp.headers["x-error-code"] == "EXCEPTION_501"
        assert resp.json() == {"error": exc.to_dict(), "request_id": "unknown"}


class TestSharedBuilderPreservesHandlerOutput:
    """既有异常经共享构造函数与经处理器产出的响应逐字段相等（零变化锁定）."""

    @pytest.mark.parametrize(
        "make_exc",
        [
            pytest.param(lambda: NotFoundError("missing"), id="not-found-404"),
            pytest.param(lambda: ValidationError("bad input"), id="validation-400"),
            pytest.param(lambda: PermissionDeniedError("no"), id="forbidden-403"),
            pytest.param(lambda: AuthenticationError("bad token"), id="unauthorized-401"),
            pytest.param(lambda: ConflictError("dup"), id="conflict-409"),
            pytest.param(lambda: BusinessRuleViolationError("rule"), id="business-rule-422"),
            pytest.param(lambda: StorageError("storage failed", cause=ValueError("db refused")), id="storage-500-with-cause"),
            pytest.param(lambda: DataSourceRateLimitError("quota"), id="rate-limited-429"),
            pytest.param(lambda: ServiceUnavailableError("down"), id="unavailable-503"),
            pytest.param(lambda: UnknownError("oops"), id="unknown-500"),
        ],
    )
    def test_builder_output_equals_handler_output(self, make_exc):
        """验证同一异常经两条路径产出的状态码、错误体与响应头逐字段相等."""
        exc = make_exc()
        app = FastAPI()
        register_exception_handlers(app)
        handler = app.exception_handlers[DomainError]
        from_handler = asyncio.run(handler(_make_state_request("req-zero-diff"), exc))
        built = build_domain_error_response(exc, "req-zero-diff")
        assert built.status_code == from_handler.status_code
        assert _body_of(built) == _body_of(from_handler)
        assert dict(built.headers) == dict(from_handler.headers)


# ---------------------------------------------------------------------------
# RequestValidationError 处理
# ---------------------------------------------------------------------------


class TestHandleValidationError:
    """验证 RequestValidationError 处理逻辑."""

    @pytest.fixture
    def handlers_app(self) -> FastAPI:
        """创建注册了异常处理器的 FastAPI 应用."""
        app = FastAPI()
        register_exception_handlers(app)
        return app

    @pytest.fixture
    def mock_request(self) -> MagicMock:
        """创建 mock Request 对象."""
        request = MagicMock()
        request.state.request_id = "test-req-id"
        return request

    def test_validation_error_returns_400(self, handlers_app, mock_request):
        """验证 RequestValidationError 返回 400."""
        handler = handlers_app.exception_handlers[RequestValidationError]
        errors = [
            {"loc": ("body", "name"), "msg": "field required", "type": "value_error.missing"},
        ]
        exc = RequestValidationError(errors)

        resp = asyncio.run(handler(mock_request, exc))
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_validation_error_response_structure(self, handlers_app, mock_request):
        """验证 RequestValidationError 响应结构."""
        handler = handlers_app.exception_handlers[RequestValidationError]
        errors = [
            {"loc": ("body", "name"), "msg": "field required", "type": "value_error.missing"},
        ]
        exc = RequestValidationError(errors)
        import asyncio

        resp = asyncio.run(handler(mock_request, exc))
        body = asyncio.run(_parse_json_response(resp))
        assert body["error"]["code"] == "EXCEPTION_201"
        assert body["error"]["message"] == "Validation error"
        assert "validation_errors" in body["error"]["context"]

    def test_validation_error_extracts_field_message_type(self, handlers_app, mock_request):
        """验证 RequestValidationError 提取 field/message/type."""
        handler = handlers_app.exception_handlers[RequestValidationError]
        errors = [
            {"loc": ("body", "email"), "msg": "invalid email", "type": "value_error.email"},
            {"loc": ("query", "page"), "msg": "not a valid integer", "type": "type_error.integer"},
        ]
        exc = RequestValidationError(errors)
        import asyncio

        resp = asyncio.run(handler(mock_request, exc))
        body = asyncio.run(_parse_json_response(resp))
        validation_errors = body["error"]["context"]["validation_errors"]
        assert len(validation_errors) == 2
        assert validation_errors[0]["field"] == "body.email"
        assert validation_errors[0]["message"] == "invalid email"
        assert validation_errors[0]["type"] == "value_error.email"
        assert validation_errors[1]["field"] == "query.page"

    def test_validation_error_includes_x_error_code(self, handlers_app, mock_request):
        """验证 RequestValidationError 响应包含 X-Error-Code 头."""
        handler = handlers_app.exception_handlers[RequestValidationError]
        errors = [{"loc": ("body", "x"), "msg": "bad", "type": "value_error"}]
        exc = RequestValidationError(errors)
        import asyncio

        resp = asyncio.run(handler(mock_request, exc))
        assert resp.headers["x-error-code"] == "EXCEPTION_201"

    def test_validation_error_includes_request_id(self, handlers_app, mock_request):
        """验证 RequestValidationError 响应包含 request_id."""
        handler = handlers_app.exception_handlers[RequestValidationError]
        errors = [{"loc": ("body", "x"), "msg": "bad", "type": "value_error"}]
        exc = RequestValidationError(errors)
        import asyncio

        resp = asyncio.run(handler(mock_request, exc))
        body = asyncio.run(_parse_json_response(resp))
        assert body["request_id"] == "test-req-id"

    def test_validation_error_request_id_defaults_to_unknown(self, handlers_app):
        """验证未设置 request_id 时默认为 'unknown'."""
        request = MagicMock()
        del request.state.request_id
        handler = handlers_app.exception_handlers[RequestValidationError]
        errors = [{"loc": ("body", "x"), "msg": "bad", "type": "value_error"}]
        exc = RequestValidationError(errors)
        import asyncio

        resp = asyncio.run(handler(request, exc))
        body = asyncio.run(_parse_json_response(resp))
        assert body["request_id"] == "unknown"


# ---------------------------------------------------------------------------
# PydanticValidationError 处理
# ---------------------------------------------------------------------------


class TestHandlePydanticError:
    """验证 PydanticValidationError 处理逻辑."""

    @pytest.fixture
    def handlers_app(self) -> FastAPI:
        """创建注册了异常处理器的 FastAPI 应用."""
        app = FastAPI()
        register_exception_handlers(app)
        return app

    @pytest.fixture
    def mock_request(self) -> MagicMock:
        """创建 mock Request 对象."""
        request = MagicMock()
        request.state.request_id = "test-req-id"
        return request

    def test_pydantic_error_returns_422(self, handlers_app: Any, mock_request: Any) -> None:
        """验证 PydanticValidationError 返回 422."""
        # 创建一个真实的 PydanticValidationError
        from pydantic import BaseModel

        class TestModel(BaseModel):
            name: str
            age: int

        # 触发验证错误
        try:
            TestModel.model_validate({"name": 123, "age": "abc"})
        except PydanticValidationError as exc:
            handler = handlers_app.exception_handlers[PydanticValidationError]
            import asyncio

            resp = asyncio.run(handler(mock_request, exc))
            assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_pydantic_error_response_structure(self, handlers_app: Any, mock_request: Any) -> None:
        """验证 PydanticValidationError 响应结构."""
        from pydantic import BaseModel

        class TestModel(BaseModel):
            value: int

        try:
            TestModel.model_validate({"value": "not_an_int"})
        except PydanticValidationError as exc:
            handler = handlers_app.exception_handlers[PydanticValidationError]
            import asyncio

            resp = asyncio.run(handler(mock_request, exc))
            body = asyncio.run(_parse_json_response(resp))
            assert body["error"]["code"] == "EXCEPTION_201"
            assert body["error"]["message"] == "Data validation error"
            assert "errors" in body["error"]["context"]

    def test_pydantic_error_includes_request_id(self, handlers_app: Any, mock_request: Any) -> None:
        """验证 PydanticValidationError 响应包含 request_id."""
        from pydantic import BaseModel

        class TestModel(BaseModel):
            x: int

        try:
            TestModel.model_validate({"x": "bad"})
        except PydanticValidationError as exc:
            handler = handlers_app.exception_handlers[PydanticValidationError]
            import asyncio

            resp = asyncio.run(handler(mock_request, exc))
            body = asyncio.run(_parse_json_response(resp))
            assert body["request_id"] == "test-req-id"


# ---------------------------------------------------------------------------
# 未预期异常处理
# ---------------------------------------------------------------------------


class TestHandleUnexpectedError:
    """验证未预期异常（非领域异常）的处理."""

    def _make_unexpected_error_app(self, exc: Exception) -> TestClient:
        """创建抛出未预期异常的测试应用."""
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/test")
        def route():
            raise exc

        return TestClient(app, raise_server_exceptions=False)

    def test_generic_exception_returns_500(self):
        """验证普通 Exception 返回 500."""
        client = self._make_unexpected_error_app(RuntimeError("unexpected"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_generic_exception_returns_generic_message(self):
        """验证普通 Exception 返回通用错误消息."""
        client = self._make_unexpected_error_app(RuntimeError("some details"))
        resp = client.get("/test")
        body = resp.json()
        assert body["error"]["message"] == "Internal server error"

    def test_generic_exception_returns_exception_999_code(self):
        """验证普通 Exception 返回 EXCEPTION_999 错误码."""
        client = self._make_unexpected_error_app(RuntimeError("oops"))
        resp = client.get("/test")
        body = resp.json()
        assert body["error"]["code"] == "EXCEPTION_999"

    def test_generic_exception_includes_x_error_code_header(self):
        """验证普通 Exception 响应包含 X-Error-Code 头."""
        client = self._make_unexpected_error_app(RuntimeError("oops"))
        resp = client.get("/test")
        assert resp.headers["x-error-code"] == "EXCEPTION_999"

    def test_generic_exception_no_request_id(self):
        """验证无中间件注入时普通 Exception 响应回退 request_id='unknown' 并附空 context（Story 7-5 裁定 3c）."""
        client = self._make_unexpected_error_app(RuntimeError("oops"))
        resp = client.get("/test")
        body = resp.json()
        assert body["request_id"] == "unknown"
        assert body["error"]["context"] == {}
        assert resp.headers["x-request-id"] == "unknown"

    def test_key_error_returns_500(self):
        """验证 KeyError 返回 500."""
        client = self._make_unexpected_error_app(KeyError("missing_key"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_value_error_returns_500(self):
        """验证 ValueError 返回 500（兜底处理器已移除，归入通用异常处理）."""
        client = self._make_unexpected_error_app(ValueError("bad value"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    @mock.patch("src.interfaces.api.exception_handlers.logger")
    def test_unexpected_error_logs_exception(self, mock_logger):
        """验证未预期异常被记录日志."""
        client = self._make_unexpected_error_app(RuntimeError("logged error"))
        client.get("/test")
        mock_logger.exception.assert_called_once()


# ---------------------------------------------------------------------------
# ExceptionHandlers 注册逻辑
# ---------------------------------------------------------------------------


class TestExceptionHandlersRegistration:
    """验证 ExceptionHandlers 正确注册到 FastAPI 应用."""

    def test_register_exception_handlers_creates_handlers(self):
        """验证 register_exception_handlers 注册异常处理器."""
        app = FastAPI()
        register_exception_handlers(app)
        # FastAPI stores exception handlers in app.exception_handlers
        handler_count = len(app.exception_handlers)
        assert handler_count >= 4

    def test_exception_handlers_class_registers_four_handlers(self):
        """验证 ExceptionHandlers 注册 4 个处理器."""
        app = FastAPI()
        _ = ExceptionHandlers(app)
        # 验证关键异常类型的处理器已注册
        from fastapi.exceptions import RequestValidationError  # noqa: N817
        from pydantic import ValidationError  # noqa: N814

        assert RequestValidationError in app.exception_handlers
        assert ValidationError in app.exception_handlers
        assert BaseException in app.exception_handlers
        assert Exception in app.exception_handlers


class TestAccessibilityErrorConsistency:
    """W-07 承载类：Story 7-5 裁定 3c — 422/500 统一错误头与 DomainErrorResponse 契约闭合。"""

    def test_pydantic_error_422_includes_x_error_code_header(self) -> None:
        """422 PydanticValidationError 恒携带 X-Error-Code: EXCEPTION_201 响应头。"""
        from pydantic import BaseModel

        class _ProbeModel(BaseModel):
            count: int

        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/probe-422")
        def _probe_422() -> dict[str, int]:
            _ProbeModel.model_validate({"count": "invalid"})
            return {"count": 0}

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/probe-422")
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert resp.headers.get("x-error-code") == "EXCEPTION_201"
        body = resp.json()
        assert body["error"]["code"] == "EXCEPTION_201"
        assert "errors" in body["error"]["context"]

    def test_pydantic_error_422_serializes_custom_validator_exception_and_non_utf8_bytes(self) -> None:
        """Pydantic v2 自定义 validator 异常对象与非 UTF-8 bytes 均安全返回 422 而非崩成 500。"""
        from pydantic import BaseModel, field_validator

        class _CustomValidatorModel(BaseModel):
            name: str

            @field_validator("name")
            @classmethod
            def _check_name(cls, v: str) -> str:
                assert v != "bad", "自定义校验失败"
                return v

        class _BytesInputModel(BaseModel):
            text: str

        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/probe-422-ctx")
        def _probe_422_ctx() -> dict[str, str]:
            _CustomValidatorModel.model_validate({"name": "bad"})
            return {"name": "ok"}

        @app.get("/probe-422-bytes")
        def _probe_422_bytes() -> dict[str, str]:
            _BytesInputModel.model_validate({"text": b"\xff\xfe"})
            return {"text": "ok"}

        client = TestClient(app, raise_server_exceptions=False)
        resp_ctx = client.get("/probe-422-ctx")
        assert resp_ctx.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert resp_ctx.headers.get("x-error-code") == "EXCEPTION_201"
        assert resp_ctx.json()["error"]["context"]["errors"][0]["loc"] == ["name"]

        resp_bytes = client.get("/probe-422-bytes")
        assert resp_bytes.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert resp_bytes.headers.get("x-error-code") == "EXCEPTION_201"
        assert resp_bytes.json()["error"]["context"]["errors"][0]["loc"] == ["text"]

    def test_unexpected_error_500_propagates_request_id_and_empty_context(self) -> None:
        """500 未预期异常在挂 ExceptionContextMiddleware 时透传 request_id、context={} 与双响应头。"""
        from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

        app = FastAPI()
        app.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(app)

        @app.get("/probe-500")
        def _probe_500() -> dict[str, str]:
            raise RuntimeError("boom")

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/probe-500", headers={"X-Request-ID": "trace-acc-500"})
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert resp.headers.get("x-error-code") == "EXCEPTION_999"
        assert resp.headers.get("x-request-id") == "trace-acc-500"
        body = resp.json()
        assert body == {
            "error": {
                "code": "EXCEPTION_999",
                "message": "Internal server error",
                "context": {},
            },
            "request_id": "trace-acc-500",
        }

    @pytest.mark.parametrize(
        "bad_request_id",
        [
            "   ",
            "请求-123",
            "bad\r\nX-Inject: 1",
            "bad\r\n",
            "abc\x00def",
            "a\x01b",
            "a\x7fb",
            "x" * 129,
            12345,
        ],
    )
    def test_extract_request_id_sanitizes_invalid_headers_without_crashing_500(self, bad_request_id: object) -> None:
        """空白、非 ASCII、控制字符、尾随换行、超长与非字符串 request_id 均按 RFC 9110 白名单归一，避免崩溃或注入。"""
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/probe-500-bad-id")
        def _probe_500_bad_id(request: Request) -> dict[str, str]:
            request.state.request_id = bad_request_id
            raise RuntimeError("boom")

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/probe-500-bad-id")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        expected_id = "12345" if bad_request_id == 12345 else "unknown"
        assert resp.headers.get("x-request-id") == expected_id
        assert resp.json()["request_id"] == expected_id

    def test_build_domain_error_response_sanitizes_request_id_and_emits_x_request_id_header(self) -> None:
        """直调 build_domain_error_response 清洗非法 id、放行 128 字符边界，且无中间件时 400/422/423 恒带 X-Request-ID。"""
        from pydantic import BaseModel

        from src.domain.exceptions import AuthenticationError as DomainAuthError
        from src.domain.exceptions import ValidationError as DomainValidationError
        from src.interfaces.api.exception_handlers import build_domain_error_response

        resp_bad = build_domain_error_response(DomainValidationError("bad"), "bad\x00id")
        assert resp_bad.headers.get("x-request-id") == "unknown"
        assert resp_bad.headers.get("x-error-code") == "EXCEPTION_201"

        exact_128 = "x" * 128
        resp_ok = build_domain_error_response(DomainValidationError("ok"), exact_128)
        assert resp_ok.headers.get("x-request-id") == exact_128

        # 无 ExceptionContextMiddleware 下，验证 400 / 422 / 423 处理器自身均附带 X-Request-ID 响应头
        class _ProbeBody(BaseModel):
            count: int

        app = FastAPI()
        register_exception_handlers(app)

        @app.post("/probe-400")
        def _probe_400(body: _ProbeBody) -> dict[str, int]:
            return {"count": body.count}

        @app.get("/probe-422-hdr")
        def _probe_422_hdr(request: Request) -> dict[str, int]:
            request.state.request_id = exact_128
            _ProbeBody.model_validate({"count": "bad"})
            return {"count": 0}

        @app.get("/probe-423-hdr")
        def _probe_423_hdr(request: Request) -> dict[str, str]:
            request.state.request_id = "trace-locked-423"
            raise DomainAuthError("账号已锁定", context={"locked": True})

        client = TestClient(app, raise_server_exceptions=False)
        r400 = client.post("/probe-400", json={"count": "bad"})
        assert r400.status_code == status.HTTP_400_BAD_REQUEST
        assert r400.headers.get("x-request-id") == "unknown"

        r422 = client.get("/probe-422-hdr")
        assert r422.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert r422.headers.get("x-request-id") == exact_128

        r423 = client.get("/probe-423-hdr")
        assert r423.status_code == status.HTTP_423_LOCKED
        assert r423.headers.get("x-request-id") == "trace-locked-423"


# ---------------------------------------------------------------------------
# 子类继承映射
# ---------------------------------------------------------------------------


class TestSubclassMapping:
    """验证未在 EXCEPTION_HTTP_MAP 中显式注册的子类通过 isinstance 回退."""

    def _make_app_with_exc(self, exc: BaseException) -> TestClient:
        """创建包含异常抛出路由的测试应用."""
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/test")
        def route():
            raise exc

        return TestClient(app, raise_server_exceptions=False)

    def test_container_start_error_returns_502(self):
        """验证 ContainerStartError（SandboxError 子类）返回 502."""
        from src.domain.exceptions.sandbox_exceptions import ContainerStartError

        client = self._make_app_with_exc(ContainerStartError("start failed"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_502_BAD_GATEWAY

    def test_execution_error_returns_502(self):
        """验证 ExecutionError（SandboxError 子类）返回 502."""
        from src.domain.exceptions.sandbox_exceptions import ExecutionError

        client = self._make_app_with_exc(ExecutionError("exec failed"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_502_BAD_GATEWAY

    def test_container_stop_error_returns_502(self):
        """验证 ContainerStopError（SandboxError 子类）返回 502."""
        from src.domain.exceptions.sandbox_exceptions import ContainerStopError

        client = self._make_app_with_exc(ContainerStopError("stop failed"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_502_BAD_GATEWAY

    def test_role_not_found_matches_business_exception(self):
        """验证 RoleNotFoundError 精确映射到 404.

        EXCEPTION_HTTP_MAP 中 RoleNotFoundError 有精确映射（404），
        精确匹配优先于 isinstance 回退到 BusinessException（400）
        """
        from src.domain.exceptions.role_exceptions import RoleNotFoundError

        client = self._make_app_with_exc(RoleNotFoundError(uuid4()))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_audit_error_returns_500(self):
        """验证 AuditError（SystemException 子类）通过 isinstance 匹配 500."""
        from src.domain.exceptions.service_exceptions import AuditError

        client = self._make_app_with_exc(AuditError("audit failed"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_minio_connection_error_returns_500(self):
        """验证 MinIOConnectionError（SystemException 子类）通过 isinstance 匹配 500."""
        from src.domain.exceptions.storage_exceptions import MinIOConnectionError

        client = self._make_app_with_exc(MinIOConnectionError("minio down"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_insufficient_token_error_matches_business_exception(self):
        """验证 InsufficientTokenError 精确映射到 403.

        EXCEPTION_HTTP_MAP 中 InsufficientTokenError 有精确映射（403），
        精确匹配优先于 isinstance 回退到 BusinessException（400）
        """
        from src.domain.exceptions.permission_exceptions import InsufficientTokenError

        client = self._make_app_with_exc(InsufficientTokenError("token expired"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_version_error_matches_business_exception(self):
        """验证 VersionError 精确映射到 409.

        EXCEPTION_HTTP_MAP 中 VersionError 有精确映射（409），
        精确匹配优先于 isinstance 回退到 BusinessException（400）
        """
        from src.domain.exceptions.event_exceptions import VersionError

        client = self._make_app_with_exc(VersionError("version conflict"))
        resp = client.get("/test")
        assert resp.status_code == status.HTTP_409_CONFLICT


# =============================================================================
# Story 7-2 Task 6 — REST API 错误响应矩阵 + 消息安全 + 认证矩阵
# =============================================================================


def _make_matrix_app(exc: BaseException) -> TestClient:
    """矩阵测试装配（middleware+handlers——X-Request-ID 头由 middleware 回写）."""
    from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)

    @app.get("/test")
    def route():
        raise exc

    return TestClient(app, raise_server_exceptions=False)


class TestRestApiExceptionMatrix:
    """Story 7-2 端点消费异常族→HTTP 状态码映射矩阵（AC-4——映射断言）.

    与 Task 3/4/5 端点单测的调用契约断言语义不同非重复（R8-5 注记）：
    本矩阵直构异常过 handler 断言映射；端点单测经真实端点触发断言调用链。
    """

    def test_tool_not_found_380_maps_404(self):
        """ToolNotFoundError 380→404（未知 slug 首要路径——R6-4 补行）."""
        client = _make_matrix_app(ToolNotFoundError(tool_name="ghost-slug"))
        resp = client.get("/test")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_380"

    def test_agent_not_found_443_maps_404(self):
        """AgentNotFoundError 443→404（agent 不存在首要路径——R6-4 补行）."""
        client = _make_matrix_app(AgentNotFoundError(agent_id="x" * 8))
        resp = client.get("/test")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_443"

    def test_planning_not_found_480_maps_404(self):
        """PlanningNotFoundError 480→404（R6-3 勘正——非泛 202）."""
        client = _make_matrix_app(PlanningNotFoundError(plan_id="p1"))
        resp = client.get("/test")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_480"

    def test_planning_state_482_maps_409(self):
        """PlanningStateError 482→409（BLM 并发双跑守卫——实测类名非 ConflictError）."""
        client = _make_matrix_app(PlanningStateError(plan_id="p1", transition="rerun"))
        resp = client.get("/test")
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "EXCEPTION_482"

    def test_entity_validation_242_maps_400(self):
        """EntityValidationError 242→400（confirmed_by 空串守卫等）."""
        client = _make_matrix_app(EntityValidationError(message="plan_id 值域违规", context={"field": "plan_id"}))
        resp = client.get("/test")
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "EXCEPTION_242"

    def test_permission_denied_maps_403(self):
        """PermissionDeniedError→403（RBAC 映射正确性——AC-3）."""
        client = _make_matrix_app(PermissionDeniedError(message="角色不足"))
        resp = client.get("/test")
        assert resp.status_code == 403

    def test_business_rule_violation_maps_422(self):
        """BusinessRuleViolationError→422."""
        client = _make_matrix_app(BusinessRuleViolationError(message="业务约束"))
        resp = client.get("/test")
        assert resp.status_code == 422

    def test_not_found_202_maps_404(self):
        """NotFoundError 202→404（端点层 find 前置查询锚定路径）."""
        client = _make_matrix_app(NotFoundError(message="Document not found"))
        resp = client.get("/test")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_202"

    def test_matrix_body_three_fields_and_headers(self):
        """矩阵响应体三字段+双头（X-Error-Code+X-Request-ID——middleware 回写）."""
        client = _make_matrix_app(NotFoundError(message="x"))
        resp = client.get("/test")
        body = resp.json()
        for field in ("code", "message", "context"):
            assert field in body["error"]
        assert "request_id" in body
        assert resp.headers["x-error-code"] == "EXCEPTION_202"
        assert resp.headers.get("x-request-id"), "X-Request-ID 头应由 middleware 回写"


class TestRestApiMessageSafety:
    """消息安全新增断言（R6-6 勘正——全仓零既有承载，本 Story 补主路径）."""

    def test_main_path_no_stack_trace_leak(self):
        """主路径 to_dict 三字段无堆栈子串（Traceback/文件路径泄露检查）."""
        try:
            try:
                raise ValueError("inner cause")
            except ValueError as inner:
                raise NotFoundError(message="not found", cause=inner) from inner
        except NotFoundError as exc:
            client = _make_matrix_app(exc)
        resp = client.get("/test")
        text = resp.text
        assert "Traceback" not in text
        assert ".py" not in text, f"响应泄露源码文件路径: {text[:200]}"

    def test_main_path_no_sql_leak(self):
        """主路径响应无 SQL 语句子串."""
        client = _make_matrix_app(NotFoundError(message="Document not found", context={"document_id": "d1"}))
        text = client.get("/test").text
        for sql_fragment in ("SELECT ", "INSERT ", "DELETE FROM", "UPDATE "):
            assert sql_fragment not in text


class TestRestApiAuthMatrix:
    """Story 7-2 新增端点族认证矩阵（AC-3——每族 ≥1 受保护端点无 token→401）.

    豁免面（三态口径 R6-2）：login/health 设计豁免 2xx+metrics 既有形态豁免 200；
    refresh/logout 弱形态不在断言面。
    """

    @staticmethod
    def _no_auth_client(mount: str) -> TestClient:
        """无认证装配（lazy fallback——真实认证依赖）."""
        from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

        app = FastAPI()
        app.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(app)
        if mount == "documents":
            from src.interfaces.api.documents import create_documents_router

            app.include_router(create_documents_router())
        elif mount == "tools":
            from src.interfaces.api.tool_execution import create_tool_execution_router

            app.include_router(create_tool_execution_router())
        elif mount == "agents":
            from src.interfaces.api.agents import create_agents_router

            app.include_router(create_agents_router())
        elif mount == "plans":
            from src.interfaces.api.plans import create_plans_router

            app.include_router(create_plans_router())
        elif mount == "checkpoints":
            from src.interfaces.api.checkpoints import create_checkpoints_router

            app.include_router(create_checkpoints_router())
        elif mount == "archive_query":
            from src.interfaces.api.archive_query import create_archive_query_router

            app.include_router(create_archive_query_router())
        return TestClient(app)

    def test_documents_family_no_token_401(self):
        """document 族受保护端点无 token→401+WWW-Authenticate."""
        resp = self._no_auth_client("documents").get(f"/api/v1/documents/{uuid4()}/versions", headers={"X-Tenant-ID": "t1"})
        assert resp.status_code == 401
        assert "www-authenticate" in resp.headers

    def test_tools_family_no_token_401(self):
        """tool 族受保护端点无 token→401."""
        resp = self._no_auth_client("tools").get("/api/v1/tools/ansoff-matrix/schema")
        assert resp.status_code == 401

    def test_agents_family_no_token_401(self):
        """agent 族受保护端点无 token→401."""
        resp = self._no_auth_client("agents").post(f"/api/v1/agents/{uuid4()}/run", json={"task": "t"})
        assert resp.status_code == 401

    def test_plans_family_no_token_401(self):
        """plan 族受保护端点无 token→401."""
        resp = self._no_auth_client("plans").get(f"/api/v1/plans/{uuid4()}")
        assert resp.status_code == 401

    def test_checkpoints_family_no_token_401(self):
        """checkpoint 族受保护端点无 token→401."""
        resp = self._no_auth_client("checkpoints").get("/api/v1/checkpoints", params={"plan_id": str(uuid4())})
        assert resp.status_code == 401

    def test_archive_query_family_no_token_401(self):
        """archive query 族受保护端点无 token→401."""
        resp = self._no_auth_client("archive_query").get("/api/v1/archive/query", params={"plan_id": str(uuid4())})
        assert resp.status_code == 401

    def test_health_exempt_no_token_200(self):
        """豁免面 health 无 token→200（三态口径①）."""
        from src.interfaces.api.system import create_system_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_system_router())
        resp = TestClient(app).get("/api/v1/system/health")
        assert resp.status_code == 200

    def test_metrics_exempt_no_token_200(self):
        """既有形态豁免 metrics 无 token→200（三态口径②——Prometheus 抓取形态）."""
        from src.domain.ports.resolver import get_resolver
        from src.interfaces.api.monitoring import create_metrics_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_metrics_router(metrics_port=get_resolver().resolve("metrics")),
            prefix="/api/v1/system",
        )
        resp = TestClient(app).get("/api/v1/system/metrics")
        assert resp.status_code == 200

    def test_forged_token_401(self):
        """伪造 token→401（documents 族抽查——verify 失败链）."""
        resp = self._no_auth_client("documents").get(
            f"/api/v1/documents/{uuid4()}/versions",
            headers={"X-Tenant-ID": "t1", "Authorization": "Bearer forged-invalid"},
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Story 7-4：服务端错误码集合的派生（健康度仪表盘 events 段的注入码集）
# ---------------------------------------------------------------------------


class TestGetServerErrorCodes:
    """get_server_error_codes：规则与 _get_http_status 单一真源（精确类型 → issubclass 回退 → 未映射按 500）。"""

    def test_returns_a_frozen_set_of_concrete_numeric_codes(self):
        """返回 frozenset，每个成员都是纯数字码形态（无占位形态）。"""
        codes = get_server_error_codes()

        assert isinstance(codes, frozenset)
        assert codes
        assert all(re.fullmatch(r"EXCEPTION_\d+", code) for code in codes), sorted(codes)

    @pytest.mark.parametrize(
        ("exception_type", "code"),
        [
            (StorageError, "EXCEPTION_103"),
            (ConfigurationError, "EXCEPTION_101"),
            (NetworkError, "EXCEPTION_102"),
        ],
    )
    def test_exact_registered_server_errors_are_included(self, exception_type, code):
        """精确注册为 5xx 的异常码计入（ConfigurationError 带子类——不因「有子类」被排除）。"""
        assert code in get_server_error_codes()
        assert _get_http_status(exception_type("x")) >= 500

    def test_subclass_fallback_to_server_error_is_included(self):
        """自身未精确注册、经 issubclass 回退到 5xx 的异常码计入（AuditError → SystemException → 500）。"""
        assert "EXCEPTION_105" in get_server_error_codes()
        assert AuditError not in EXCEPTION_HTTP_MAP, "前置：AuditError 自身未精确注册（确实走了回退）"

    def test_subclass_fallback_to_502_is_included(self):
        """经 issubclass 回退到 502 的外部依赖类异常码同样计入（5xx 口径）。"""
        from src.domain.exceptions.embedding_exceptions import EmbeddingAPIError, EmbeddingModelError

        codes = get_server_error_codes()

        assert EmbeddingAPIError not in EXCEPTION_HTTP_MAP and EmbeddingModelError not in EXCEPTION_HTTP_MAP
        assert _get_http_status(EmbeddingAPIError("x")) == 502
        assert {"EXCEPTION_306", "EXCEPTION_308"} <= codes

    @pytest.mark.parametrize(
        ("exception_type", "code"),
        [
            (PermissionDeniedError, "EXCEPTION_204"),
            (AuthenticationError, "EXCEPTION_205"),
        ],
    )
    def test_client_errors_are_excluded(self, exception_type, code):
        """映射到 4xx 的异常码不计入。"""
        assert code not in get_server_error_codes()
        assert _get_http_status(exception_type("x")) < 500

    def test_gateway_5xx_statuses_count_as_server_errors(self):
        """5xx 口径含 502/503/504：外部依赖类的 5xx 码同样计入。"""
        codes = get_server_error_codes()

        assert "EXCEPTION_303" in codes
        assert _get_http_status(ServiceUnavailableError("x")) == 503

    def test_placeholder_codes_are_excluded(self):
        """占位码（根类与三个分层基类）不计入。"""
        codes = get_server_error_codes()

        assert not ({"EXCEPTION_000", "EXCEPTION_1XX", "EXCEPTION_2XX", "EXCEPTION_3XX"} & codes)

    def test_unmapped_class_with_its_own_code_counts_as_server_error(self):
        """用例内动态定义、赋专属合法码的未映射子类按 500 计入（不按「无子类」过滤，也不要求精确注册）.

        类在函数内定义——用例收尾显式丢弃并回收，免得它经 ``__subclasses__`` 常驻全局类树、
        令同进程后续用例派生出的码集持续含该码。
        """
        import gc

        class _UnmappedServerError(AuditError):
            code = "EXCEPTION_996"

        try:
            assert "EXCEPTION_996" in get_server_error_codes()
        finally:
            del _UnmappedServerError
            gc.collect()

        assert "_UnmappedServerError" not in {subclass.__name__ for subclass in AuditError.__subclasses__()}, (
            "用例内定义的异常类不应常驻全局类树"
        )
        assert "EXCEPTION_996" not in get_server_error_codes()

    def test_derivation_agrees_with_the_status_lookup_on_a_sample(self):
        """逐类对账：某类的码在集合中，当且仅当它映射到 5xx（抽样可无参构造的具体异常）。"""
        codes = get_server_error_codes()
        sampled = (
            StorageError,
            NetworkError,
            PermissionDeniedError,
            AuthenticationError,
            ServiceUnavailableError,
        )
        for exception_type in sampled:
            expected = _get_http_status(exception_type("x")) >= 500
            assert (exception_type.code in codes) is expected, exception_type.__name__
