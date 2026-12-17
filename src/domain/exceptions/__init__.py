"""领域层异常模块

领域异常层次结构：
- DomainError: 异常层次结构根类
- SystemException: 系统级异常（基础设施故障）
- BusinessException: 业务级异常（业务规则违反）
- ExternalException: 外部服务异常

架构约束：领域层零依赖，仅使用 Python 标准库
"""

from __future__ import annotations

from src.domain.exceptions.agent_exceptions import (
    AgentConfigError,
    AgentNotFoundError,
    AgentProfileError,
    AgentRoleNotSupportedError,
    AgentWorkflowError,
    ChainOfThoughtValidationError,
    IsolationAccessViolationError,
    IsolationLevelNotSupportedError,
    IsolationOperationForbiddenError,
    IsolationStateNotInitializedError,
)
from src.domain.exceptions.archive_exceptions import (
    ArchiveConflictError,
    ArchiveNotFoundError,
    ArchiveStorageError,
    ValidityPeriodConflictError,
)
from src.domain.exceptions.base_exceptions import (  # BaseException 是向后兼容别名
    BaseException,
    DomainError,
    is_sensitive_query_param_name,
    redact_url_sensitive_params,
)
from src.domain.exceptions.business_exceptions import (
    AuthenticationError,
    BusinessException,
    BusinessRuleViolationError,
    ConflictError,
    EntityBusinessRuleError,
    EntityStateTransitionError,
    EntityValidationError,
    InvalidStateError,
    InvalidStateTransitionError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from src.domain.exceptions.data_source_exceptions import (
    DataSourceError,
    DataSourceRateLimitError,
    DataSourceResponseError,
    DataSourceUnavailableError,
)
from src.domain.exceptions.debate_exceptions import (
    DebateGenerationError,
    DebateLowDivergenceError,
    DebateSynthesisError,
)
from src.domain.exceptions.dictionary_exceptions import (
    DictionaryEntryConflictError,
    DictionaryNotFoundError,
    DictionaryVersionConflictError,
)
from src.domain.exceptions.embedding_exceptions import (
    ConcurrencyOverloadError,
    EmbeddingAPIError,
    EmbeddingModelError,
    EmbeddingResponseError,
    ModelInferenceError,
)
from src.domain.exceptions.entity_extraction_exceptions import EntityExtractionError
from src.domain.exceptions.evaluation_exceptions import (
    AgentEvaluationError,
    DriftDetectionError,
    EvaluationHistoryError,
)
from src.domain.exceptions.event_exceptions import EventPublishError, VersionError
from src.domain.exceptions.external_exceptions import (
    ExternalException,
    ServiceUnavailableError,
    ThirdPartyError,
    TimeoutError,
    UnknownError,
)
from src.domain.exceptions.financial_exceptions import FinancialCalculationError
from src.domain.exceptions.gateway_exceptions import (
    GatewayError,
    GatewayInjectionDetectedError,
    GatewayLengthRequiredError,
    GatewayMalformedRequestError,
    GatewayPayloadTooLargeError,
    GatewayRateLimitedError,
)
from src.domain.exceptions.hybrid_search_exceptions import HybridSearchError
from src.domain.exceptions.layered_retrieval_exceptions import (
    LayeredRetrievalError,
    LevelTransitionError,
)
from src.domain.exceptions.llm_exceptions import (
    LLMAPIError,
    LLMConfigError,
    LLMResponseError,
)
from src.domain.exceptions.ocr_exceptions import (
    OCRConnectionError,
    OCRProcessingError,
)
from src.domain.exceptions.permission_exceptions import InsufficientTokenError
from src.domain.exceptions.planning_exceptions import (
    CheckpointCreationError,
    CheckpointIntegrityError,
    CheckpointRecoveryError,
    PlanningExecutionError,
    PlanningNotFoundError,
    PlanningStateError,
    RecoveryModeConflictError,
)
from src.domain.exceptions.relevance_exceptions import (
    RelevanceEvaluationBlockedError,
    RelevanceEvaluationError,
)
from src.domain.exceptions.report_exceptions import (
    BrandTemplateStorageError,
    BrandTemplateValidationError,
    PdfRenderingError,
    ReportEvidenceStorageError,
    ReportGenerationError,
    ReportStorageError,
)
from src.domain.exceptions.reranker_exceptions import RerankError
from src.domain.exceptions.role_exceptions import (
    CannotDeleteRoleWithUsersError,
    CannotDeleteSystemRoleError,
    RoleAlreadyExistsError,
    RoleNotFoundError,
)
from src.domain.exceptions.sandbox_exceptions import (
    ContainerStartError,
    ContainerStopError,
    ExecutionError,
    SandboxConfigurationError,
    SandboxError,
    SandboxImagePullError,
    SandboxQuotaExceededError,
    SandboxResourceLimitExceededError,
    SandboxTimeoutError,
)
from src.domain.exceptions.sap_exceptions import (
    SAPBlackboardWriteError,
    SAPBusStateError,
    SAPProtocolVersionError,
    SAPTimeoutError,
)
from src.domain.exceptions.service_exceptions import (
    AuditError,
    ComplianceLockError,
    PasswordValidationError,
)
from src.domain.exceptions.storage_exceptions import (
    BucketNameValidationError,
    BucketNotFoundError,
    ChunkingError,
    DocumentVersionConflictError,
    MemoryAccessDeniedError,
    MemoryNotFoundError,
    MemoryVersionConflictError,
    MetadataValidationError,
    MinIOConnectionError,
    UploadSessionExpiredError,
)
from src.domain.exceptions.summary_exceptions import (
    SummaryGenerationError,
    SummaryPerspectiveNotSupportedError,
)
from src.domain.exceptions.system_exceptions import (
    ConfigurationError,
    MessageBusError,
    NetworkError,
    StorageError,
    SystemException,
)
from src.domain.exceptions.tool_chain_exceptions import (
    ToolChainCycleDetectedError,
    ToolChainDuplicateNodeError,
    ToolChainExecutionFailedError,
    ToolChainNodeNotFoundError,
    ToolChainNotFoundError,
)
from src.domain.exceptions.tool_exceptions import (
    EvidenceValidationFailedError,
    SkillLoadError,
    SkillNotFoundError,
    ToolAlreadyExistsError,
    ToolExecutionFailedError,
    ToolExecutionRetryExhaustedError,
    ToolExecutionTimeoutError,
    ToolNotFoundError,
    ToolResultValidationError,
)
from src.domain.exceptions.tool_schema_exceptions import (
    ToolInputSchemaValidationError,
    ToolOutputSchemaValidationError,
    ToolSchemaCompatibilityError,
    ToolSchemaMissingError,
)
from src.domain.exceptions.tool_version_exceptions import (
    ToolVersionAlreadyExistsError,
    ToolVersionNotFoundError,
    ToolVersionRollbackError,
    ToolVersionTrafficWeightError,
)
from src.domain.exceptions.traceability_exceptions import (
    TraceabilityError,
    TraceabilityNotFoundError,
)
from src.domain.exceptions.transfer_exceptions import (
    TransferNotApprovedError,
    TransferNotFoundError,
)
from src.domain.exceptions.validation_feedback_exceptions import (
    ValidationFeedbackRetryExhaustedError,
)

__all__ = [
    # 抽象根类
    "DomainError",
    "BaseException",  # 向后兼容别名
    "redact_url_sensitive_params",  # URL 敏感 query 参数脱敏（事件/日志自由文本通道）
    "is_sensitive_query_param_name",  # 凭据类 query 参数名的判定（与脱敏正则同源）
    # 系统级异常
    "SystemException",
    "ConfigurationError",
    "NetworkError",
    "StorageError",
    "MessageBusError",
    # 业务级异常
    "BusinessException",
    "ValidationError",
    "NotFoundError",
    "ConflictError",
    "PermissionDeniedError",
    "AuthenticationError",
    "InvalidStateError",
    "InvalidStateTransitionError",
    "BusinessRuleViolationError",
    "EntityValidationError",
    "EntityStateTransitionError",
    "EntityBusinessRuleError",
    # 外部服务异常
    "ExternalException",
    "ThirdPartyError",
    "TimeoutError",
    "ServiceUnavailableError",
    "UnknownError",
    # 服务异常
    "AuditError",
    "PasswordValidationError",
    "ComplianceLockError",
    "DocumentVersionConflictError",
    "MetadataValidationError",
    "ChunkingError",
    # 存储异常
    "MemoryVersionConflictError",
    "MemoryNotFoundError",
    "BucketNotFoundError",
    "MinIOConnectionError",
    "BucketNameValidationError",
    "MemoryAccessDeniedError",
    "UploadSessionExpiredError",
    # 角色管理异常
    "RoleAlreadyExistsError",
    "RoleNotFoundError",
    "CannotDeleteSystemRoleError",
    "CannotDeleteRoleWithUsersError",
    # Sandbox异常
    "SandboxError",
    "ContainerStartError",
    "ExecutionError",
    "ContainerStopError",
    # Sandbox 扩展异常（Story 4.4 — Docker 沙箱执行）
    "SandboxImagePullError",
    "SandboxTimeoutError",
    "SandboxResourceLimitExceededError",
    "SandboxQuotaExceededError",
    "SandboxConfigurationError",
    # 嵌入服务异常
    "EmbeddingAPIError",
    "EmbeddingResponseError",
    "EmbeddingModelError",
    "ModelInferenceError",
    "ConcurrencyOverloadError",
    # LLM 异常
    "LLMAPIError",
    "LLMResponseError",
    "LLMConfigError",
    # 实体抽取异常
    "EntityExtractionError",
    # 重排序异常
    "RerankError",
    # 检索相关性评估异常
    "RelevanceEvaluationError",
    "RelevanceEvaluationBlockedError",
    # 混合检索异常
    "HybridSearchError",
    # 分层检索异常
    "LayeredRetrievalError",
    "LevelTransitionError",
    # OCR 异常
    "OCRConnectionError",
    "OCRProcessingError",
    # 权限异常
    "InsufficientTokenError",
    # 事件异常
    "EventPublishError",
    "VersionError",
    # 跨境传输异常
    "TransferNotFoundError",
    "TransferNotApprovedError",
    # 词典管理异常
    "DictionaryNotFoundError",
    "DictionaryEntryConflictError",
    "DictionaryVersionConflictError",
    # 数据源异常（Story 4.1b）
    "DataSourceError",
    "DataSourceUnavailableError",
    "DataSourceRateLimitError",
    "DataSourceResponseError",
    # 红蓝辩论异常（Story 4.5）
    "DebateGenerationError",
    "DebateSynthesisError",
    "DebateLowDivergenceError",
    # 工具版本异常（Story 4.6）
    "ToolVersionNotFoundError",
    "ToolVersionAlreadyExistsError",
    "ToolVersionTrafficWeightError",
    "ToolVersionRollbackError",
    # Agent 子域异常（Story 5.1 + Story 5.2 + Story 5.3 + Story 5.4 + Story 5.5）
    "AgentConfigError",
    "AgentRoleNotSupportedError",
    "AgentProfileError",
    "AgentNotFoundError",
    "AgentWorkflowError",
    "ChainOfThoughtValidationError",
    "IsolationLevelNotSupportedError",
    "IsolationStateNotInitializedError",
    "IsolationAccessViolationError",
    "IsolationOperationForbiddenError",
    # 评估子域异常（Story 5.8 + Story 5.9 漂移检测 + Story 5.10 评估历史持久化）
    "AgentEvaluationError",
    "DriftDetectionError",
    "EvaluationHistoryError",
    # SAP 协议子域异常（Story 5.11 SAP 协议运行时——460 超时/461 总线状态/462 黑板写失败）
    "SAPTimeoutError",
    "SAPBusStateError",
    "SAPBlackboardWriteError",
    "SAPProtocolVersionError",
    # 财务子域异常（Story 5.12 财务建模与估值——470 计算失败[IRR 求解失败 + NPV 为零]）
    "FinancialCalculationError",
    "PlanningNotFoundError",
    "PlanningExecutionError",
    "PlanningStateError",
    "CheckpointCreationError",
    "CheckpointIntegrityError",
    # 恢复执行面异常（Story 6-6 Checkpoint 摘要查看与恢复——486 编排强制
    # 环节失败[500] + 487 模式强制执法拒绝[409]）
    "CheckpointRecoveryError",
    "RecoveryModeConflictError",
    # 报告子域异常（Story 6-5a Markdown 报告生成——490 数据源全缺[404] +
    # 491 持久化失败[layer 二元 500]；6-5b PDF 报告——492 渲染失败[500] +
    # 493 L4 证据归档失败[500]；6-11 白标报告基础——494 品牌模板校验伞形
    # [七形态 400] + 495 品牌配置持久化失败[layer 二元 {l2,l4} 500]）
    "ReportGenerationError",
    "ReportStorageError",
    "PdfRenderingError",
    "ReportEvidenceStorageError",
    "BrandTemplateValidationError",
    "BrandTemplateStorageError",
    # 网关异常（Story 7-3 API 网关统一入口——500 兜底父类[400] + 501 限流[429] +
    # 502 请求不规范[400] + 503 注入命中[403] + 504 请求体过大[413] + 505 需要长度[411]）
    "GatewayError",
    "GatewayRateLimitedError",
    "GatewayMalformedRequestError",
    "GatewayInjectionDetectedError",
    "GatewayPayloadTooLargeError",
    "GatewayLengthRequiredError",
    # 档案管理异常
    "ArchiveNotFoundError",
    "ArchiveConflictError",
    "ArchiveStorageError",
    "ValidityPeriodConflictError",
    # 摘要生成异常
    "SummaryGenerationError",
    "SummaryPerspectiveNotSupportedError",
    # 溯源异常
    "TraceabilityError",
    "TraceabilityNotFoundError",
    # 工具异常
    "ToolNotFoundError",
    "ToolAlreadyExistsError",
    "ToolExecutionFailedError",
    "ToolExecutionRetryExhaustedError",
    "ToolExecutionTimeoutError",
    "EvidenceValidationFailedError",
    "SkillNotFoundError",
    "SkillLoadError",
    "ToolResultValidationError",
    # 工具链异常
    "ToolChainCycleDetectedError",
    "ToolChainDuplicateNodeError",
    "ToolChainNodeNotFoundError",
    "ToolChainExecutionFailedError",
    "ToolChainNotFoundError",
    # 工具 Schema 验证异常
    "ToolInputSchemaValidationError",
    "ToolOutputSchemaValidationError",
    "ToolSchemaCompatibilityError",
    "ToolSchemaMissingError",
    # Validation Feedback 异常（Story 4.7）
    "ValidationFeedbackRetryExhaustedError",
]
