"""接口层统一异常处理器模块

根据异常类型自动映射到正确的 HTTP 状态码，集成异常指标采集
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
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
    AuthenticationError,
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
    CheckpointRecoveryError,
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
    RecoveryModeConflictError,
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
    SAPProtocolVersionError,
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

logger = logging.getLogger(__name__)


# 异常类型 → HTTP 状态码映射表
EXCEPTION_HTTP_MAP: dict[type[DomainError], int] = {
    # 三层基类
    SystemException: status.HTTP_500_INTERNAL_SERVER_ERROR,
    BusinessException: status.HTTP_400_BAD_REQUEST,
    ExternalException: status.HTTP_502_BAD_GATEWAY,
    # 系统级具体异常
    ConfigurationError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    NetworkError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    StorageError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    MessageBusError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    EventPublishError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    # 存储层具体异常
    MinIOConnectionError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 106
    # 业务级具体异常
    ValidationError: status.HTTP_400_BAD_REQUEST,
    NotFoundError: status.HTTP_404_NOT_FOUND,
    UploadSessionExpiredError: status.HTTP_410_GONE,
    ConflictError: status.HTTP_409_CONFLICT,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    InvalidStateError: status.HTTP_409_CONFLICT,
    InvalidStateTransitionError: status.HTTP_409_CONFLICT,
    BusinessRuleViolationError: status.HTTP_422_UNPROCESSABLE_ENTITY,
    # 实体验证异常
    EntityValidationError: status.HTTP_400_BAD_REQUEST,
    EntityStateTransitionError: status.HTTP_409_CONFLICT,
    EntityBusinessRuleError: status.HTTP_422_UNPROCESSABLE_ENTITY,
    # 存储子域异常
    MemoryNotFoundError: status.HTTP_404_NOT_FOUND,  # 211
    BucketNotFoundError: status.HTTP_404_NOT_FOUND,  # 212
    MemoryVersionConflictError: status.HTTP_409_CONFLICT,  # 213
    BucketNameValidationError: status.HTTP_400_BAD_REQUEST,  # 214
    MemoryAccessDeniedError: status.HTTP_403_FORBIDDEN,  # 215
    DocumentVersionConflictError: status.HTTP_409_CONFLICT,  # 216
    MetadataValidationError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 217
    ChunkingError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 218
    # 角色子域异常
    RoleNotFoundError: status.HTTP_404_NOT_FOUND,  # 221
    RoleAlreadyExistsError: status.HTTP_409_CONFLICT,  # 222
    CannotDeleteRoleWithUsersError: status.HTTP_409_CONFLICT,  # 223
    CannotDeleteSystemRoleError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 224
    # 服务子域异常
    PasswordValidationError: status.HTTP_400_BAD_REQUEST,  # 231
    ComplianceLockError: status.HTTP_409_CONFLICT,  # 232
    # 权限子域异常
    InsufficientTokenError: status.HTTP_403_FORBIDDEN,  # 241
    # 事件子域异常
    VersionError: status.HTTP_409_CONFLICT,  # 251
    # 跨境传输子域异常
    TransferNotFoundError: status.HTTP_404_NOT_FOUND,  # 261
    TransferNotApprovedError: status.HTTP_409_CONFLICT,  # 262
    # 词典管理异常
    DictionaryNotFoundError: status.HTTP_404_NOT_FOUND,  # 270
    DictionaryEntryConflictError: status.HTTP_409_CONFLICT,  # 271
    DictionaryVersionConflictError: status.HTTP_409_CONFLICT,  # 272
    # 档案管理异常
    ArchiveNotFoundError: status.HTTP_404_NOT_FOUND,  # 282
    ArchiveConflictError: status.HTTP_409_CONFLICT,  # 283
    ArchiveStorageError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 284
    ValidityPeriodConflictError: status.HTTP_409_CONFLICT,  # 285
    # 外部服务异常
    ThirdPartyError: status.HTTP_502_BAD_GATEWAY,
    TimeoutError: status.HTTP_504_GATEWAY_TIMEOUT,
    ServiceUnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    SandboxError: status.HTTP_502_BAD_GATEWAY,  # 311
    ContainerStartError: status.HTTP_502_BAD_GATEWAY,  # 312
    ExecutionError: status.HTTP_502_BAD_GATEWAY,  # 313
    ContainerStopError: status.HTTP_502_BAD_GATEWAY,  # 314
    # Story 4.4 — Docker 沙箱执行新增 5 个异常 HTTP 映射
    SandboxImagePullError: status.HTTP_502_BAD_GATEWAY,  # 315 — 镜像拉取失败
    SandboxTimeoutError: status.HTTP_504_GATEWAY_TIMEOUT,  # 316 — 代码执行超时
    SandboxResourceLimitExceededError: status.HTTP_502_BAD_GATEWAY,  # 317 — 资源超限
    SandboxQuotaExceededError: status.HTTP_503_SERVICE_UNAVAILABLE,  # 318 — 并发配额超限
    SandboxConfigurationError: status.HTTP_502_BAD_GATEWAY,  # 319 — 配置错误
    # OCR 异常
    OCRConnectionError: status.HTTP_504_GATEWAY_TIMEOUT,  # 320 — 连接超时/不可达
    OCRProcessingError: status.HTTP_502_BAD_GATEWAY,  # 321 — 上游返回错误/响应解析失败
    # LLM 异常
    LLMAPIError: status.HTTP_502_BAD_GATEWAY,  # 330 — LLM API 返回错误
    LLMResponseError: status.HTTP_502_BAD_GATEWAY,  # 331 — 响应解析错误
    LLMConfigError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 332 — 配置错误
    EntityExtractionError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 340 — 实体抽取失败
    RerankError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 350 — 重排序失败（精确注册，避免回退 502）
    RelevanceEvaluationError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 360 — LLM 评估调用失败（精确注册，避免回退 502）
    RelevanceEvaluationBlockedError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 361 — 检索结果不足被阻断（精确注册，避免回退 400）
    HybridSearchError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 209 — 三路检索通道均失败
    # 分层检索异常
    LayeredRetrievalError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 280 — 分层检索编排失败
    LevelTransitionError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 281 — 层级遍历非法
    # 摘要生成异常
    SummaryGenerationError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 290 — 摘要生成失败
    SummaryPerspectiveNotSupportedError: status.HTTP_400_BAD_REQUEST,  # 291 — 不支持的视角
    # 溯源异常
    TraceabilityError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 370 — 溯源评估调用失败（精确注册，避免回退 502）
    TraceabilityNotFoundError: status.HTTP_404_NOT_FOUND,  # 371 — 按 ID/文档查询引文未找到（精确注册，避免回退 400）
    # 工具异常
    ToolNotFoundError: status.HTTP_404_NOT_FOUND,  # 380 — 工具不存在
    ToolAlreadyExistsError: status.HTTP_409_CONFLICT,  # 381 — 工具已存在（同 ID 或同名）
    ToolExecutionFailedError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 382 — 工具执行失败（不可重试）
    ToolExecutionRetryExhaustedError: status.HTTP_502_BAD_GATEWAY,  # 383 — 重试耗尽
    ToolExecutionTimeoutError: status.HTTP_504_GATEWAY_TIMEOUT,  # 385 — 工具执行超时
    EvidenceValidationFailedError: status.HTTP_400_BAD_REQUEST,  # 386 — 证据包校验失败
    SkillNotFoundError: status.HTTP_404_NOT_FOUND,  # 387 — 技能未找到
    SkillLoadError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 388 — 技能加载失败
    ToolResultValidationError: status.HTTP_400_BAD_REQUEST,  # 389 — 工具结果校验失败
    # 工具链异常（Story 4.2 — DAG 工具链编排）
    ToolChainCycleDetectedError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 390 — DAG 循环依赖
    ToolChainDuplicateNodeError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 391 — DAG 节点重复
    ToolChainNodeNotFoundError: status.HTTP_404_NOT_FOUND,  # 392 — DAG 边引用不存在的节点
    ToolChainExecutionFailedError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 393 — 工具链整体执行失败
    ToolChainNotFoundError: status.HTTP_404_NOT_FOUND,  # 394 — 工具链定义不存在（Round 1 审查新增）
    # 工具 Schema 验证异常（Story 4.3 — JSON Schema 契约验证）
    ToolInputSchemaValidationError: status.HTTP_400_BAD_REQUEST,  # 395 — 工具入参 Schema 校验失败
    ToolOutputSchemaValidationError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 396 — 工具出参 Schema 校验失败
    ToolSchemaCompatibilityError: status.HTTP_409_CONFLICT,  # 397 — Schema 版本兼容性冲突
    ToolSchemaMissingError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 398 — Schema 缺失配置错误
    ValidationFeedbackRetryExhaustedError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 399 — 增强重试耗尽（终态不可行）
    # 数据源异常（Story 4.1b — Skills 数据采集基础设施）
    DataSourceError: status.HTTP_502_BAD_GATEWAY,  # 410 — 数据源通用错误
    DataSourceUnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,  # 411 — 数据源不可用（重试耗尽）
    DataSourceRateLimitError: status.HTTP_429_TOO_MANY_REQUESTS,  # 412 — 数据源 429 限流
    DataSourceResponseError: status.HTTP_502_BAD_GATEWAY,  # 413 — 响应解析失败（不可重试）
    # 红蓝辩论异常（Story 4.5 — 单 Agent 多视角辩论）
    DebateGenerationError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 420 — 视角生成失败（精确注册，避免回退 502）
    DebateSynthesisError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 421 — 风险视图合成失败（精确注册，避免回退 502）
    DebateLowDivergenceError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 422 — 红蓝分化不足（精确注册，避免回退 400）
    # 工具版本异常（Story 4.6 — 灰度发布与回滚）
    ToolVersionNotFoundError: status.HTTP_404_NOT_FOUND,  # 430 — 版本不存在
    ToolVersionAlreadyExistsError: status.HTTP_409_CONFLICT,  # 431 — (tool_id,version) 重复注册
    ToolVersionTrafficWeightError: status.HTTP_400_BAD_REQUEST,  # 432 — 权重非法/发布约束/并存冲突族
    ToolVersionRollbackError: status.HTTP_409_CONFLICT,  # 433 — 回滚状态冲突
    # Agent 子域异常（Story 5.1 — CEO Agent 实例化 MVP；Story 5.2 追加档案加载）
    AgentConfigError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 440 — 配置资产无效（系统资源缺陷，精确注册避免回退歧义）
    AgentRoleNotSupportedError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 441 — MVP 未开放角色（精确注册，避免回退 400）
    AgentProfileError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 442 — 档案资产无效（系统资源缺陷，与 440 同族）
    AgentNotFoundError: status.HTTP_404_NOT_FOUND,  # 443 — 请求的 Agent 实例不存在（精确注册，避免回退 400）
    AgentWorkflowError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 444 — 工作流阶段执行失败（系统执行语义，精确注册防回退歧义）
    ChainOfThoughtValidationError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 445 — 思维链完整性校验失败（系统组装缺陷语义）
    IsolationLevelNotSupportedError: status.HTTP_422_UNPROCESSABLE_ENTITY,  # 446 — 隔离等级不支持（MVP 白名单）
    IsolationStateNotInitializedError: status.HTTP_404_NOT_FOUND,  # 447 — 隔离状态未初始化（404 族）
    IsolationAccessViolationError: status.HTTP_403_FORBIDDEN,  # 448 — 跨 Agent 私有资源访问越权（Story 5.5 三重硬隔离）
    IsolationOperationForbiddenError: status.HTTP_403_FORBIDDEN,  # 449 — 等级策略禁止操作（Story 5.5 白名单外工具/共享面写拒）
    # 评估子域异常（Story 5.8 — Agent 输出质量评估 + Story 5.9 漂移检测 + Story 5.10 评估历史持久化）
    AgentEvaluationError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 450 — 评估管线执行失败（系统可观测语义，精确注册防回退歧义）
    DriftDetectionError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 451 — CUSUM 漂移检测执行失败（精确注册防回退歧义）
    EvaluationHistoryError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 452 — 评估历史持久化失败（休眠映射——注册是完备性要求）
    # SAP 协议子域异常（Story 5.11 SAP 协议运行时——语义就近映射：DebateLowDivergenceError 422 先例）
    SAPTimeoutError: status.HTTP_504_GATEWAY_TIMEOUT,  # 460 — 请求-响应关联等待超时（385 三合一先例）
    SAPBusStateError: status.HTTP_409_CONFLICT,  # 461 — 总线状态违规（协议契约冲突；预留映射面）
    SAPBlackboardWriteError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 462 — 黑板写入失败（fail-loud OD-7）
    SAPProtocolVersionError: status.HTTP_400_BAD_REQUEST,  # 463 — 协议版本不兼容（Story 7-6，对端版本是调用方可处理结果）
    # 财务子域异常（Story 5.12 财务建模与估值——语义就近映射：BusinessRuleViolationError 422 惯例锚）
    # 470 — 财务计算失败（业务约束不可满足——调用方可调整输入重试）
    FinancialCalculationError: status.HTTP_422_UNPROCESSABLE_ENTITY,
    # 规划子域异常（Story 6-1 BLM 前两阶段——planning 段 480-489 新开）
    PlanningNotFoundError: status.HTTP_404_NOT_FOUND,  # 480 — 规划任务不存在（状态查询无快照第三态）
    PlanningExecutionError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 481 — 全流程失败终态（444 先例）
    PlanningStateError: status.HTTP_409_CONFLICT,  # 482 — 状态机非法推进（第二触发点——6.3 修正面乐观锁）
    CheckpointCreationError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 483 — Checkpoint 五步编排强制环节失败（Story 6.3）
    CheckpointIntegrityError: status.HTTP_409_CONFLICT,  # 484 — Checkpoint 完整性守卫/校验失败（Story 6.3）
    CheckpointRecoveryError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 486 — Checkpoint 恢复执行编排强制环节失败（Story 6.6）
    RecoveryModeConflictError: status.HTTP_409_CONFLICT,  # 487 — 恢复模式强制执法拒绝（Story 6.6）
    ReportGenerationError: status.HTTP_404_NOT_FOUND,  # 490 — 报告数据源全缺（chain total==0——Story 6.5a）
    ReportStorageError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 491 — 报告持久化失败（layer 二元 l0/l2——Story 6.5a）
    PdfRenderingError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 492 — PDF 报告渲染失败（reportlab 异常领域包装——Story 6.5b）
    ReportEvidenceStorageError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 493 — PDF 报告 L4 证据归档失败（Story 6.5b）
    BrandTemplateValidationError: status.HTTP_400_BAD_REQUEST,  # 494 — 品牌模板校验伞形（七形态——Story 6.11）
    BrandTemplateStorageError: status.HTTP_500_INTERNAL_SERVER_ERROR,  # 495 — 品牌配置持久化失败（l2/l4 二元——Story 6.11）
    # 网关异常族（Story 7-3 — API 网关统一入口；BusinessException 基类兜底是 400，六类全部显式注册）
    GatewayError: status.HTTP_400_BAD_REQUEST,  # 500 — 网关拒绝兜底父类（不直接抛出）
    GatewayRateLimitedError: status.HTTP_429_TOO_MANY_REQUESTS,  # 501 — 超出令牌桶配额
    GatewayMalformedRequestError: status.HTTP_400_BAD_REQUEST,  # 502 — 请求行/请求头体量超限或路径不规范
    GatewayInjectionDetectedError: status.HTTP_403_FORBIDDEN,  # 503 — 注入特征命中
    GatewayPayloadTooLargeError: status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,  # 504 — 声明长度超路由层级上限
    GatewayLengthRequiredError: status.HTTP_411_LENGTH_REQUIRED,  # 505 — 分块传输 / 声明长度不可解析
    UnknownError: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


def _http_status_of(exc_type: type[DomainError]) -> int:
    """取领域异常类对应的 HTTP 状态码（精确类型 → issubclass 回退 → 未映射按 500）.

    Args:
        exc_type: 领域异常类

    Returns:
        对应的 HTTP 状态码
    """
    exact = EXCEPTION_HTTP_MAP.get(exc_type)
    if exact is not None:
        return exact
    for mapped_type, http_status in EXCEPTION_HTTP_MAP.items():
        if issubclass(exc_type, mapped_type):
            return http_status
    return status.HTTP_500_INTERNAL_SERVER_ERROR


def _get_http_status(exc: DomainError) -> int:
    """获取异常对应的 HTTP 状态码，优先使用具体异常映射

    Args:
        exc: 领域异常实例

    Returns:
        对应的 HTTP 状态码
    """
    return _http_status_of(type(exc))


#: 领域异常码的纯数字形态——占位码 1XX / 2XX / 3XX 不匹配；根类占位码 EXCEPTION_000 能匹配，
#: 它靠下方「只取类自身定义的码、不遍历根类」的规则排除（跨层未覆写 code 的子类同样不取继承来的码）
_SERVER_ERROR_CODE_PATTERN = re.compile(r"EXCEPTION_\d+")
_VALID_REQUEST_ID_RE = re.compile(r"[\x21-\x7e]{1,128}")


def _sanitize_request_id(raw: Any) -> str:
    """按 RFC 9110 可见 ASCII 白名单校验请求追踪 ID（禁 .strip() 吞控制符，非法统一回退 unknown）。"""
    if raw is None:
        return "unknown"
    raw_str = str(raw)
    if _VALID_REQUEST_ID_RE.fullmatch(raw_str) is None:
        return "unknown"
    return raw_str


def get_server_error_codes() -> frozenset[str]:
    """派生映射到服务端错误（5xx）的领域异常码集合.

    供组合根在装配健康度仪表盘时注入（application 层不得 import 本模块的映射表——层序契约）。
    判定规则与 ``_get_http_status`` 单一真源：精确类型 → ``issubclass`` 回退 → 未映射按 500。

    只纳入在类自身定义了纯数字码的类——排除根类与三个分层基类的占位码，以及跨层未覆写 ``code``
    的子类（其码随 import 顺序漂移）；不按「无子类」过滤（带真实数字码的具体中间基类本身可抛）。
    遍历面是已导入的异常模块——本模块的导入清单即全量。

    Returns:
        映射到 5xx 的领域异常码集合
    """
    codes: set[str] = set()
    seen: set[type] = set()
    pending: list[type[DomainError]] = list(DomainError.__subclasses__())
    while pending:
        cls = pending.pop()
        if cls in seen:
            continue
        seen.add(cls)
        pending.extend(cls.__subclasses__())
        code = cls.__dict__.get("code")
        if isinstance(code, str) and _SERVER_ERROR_CODE_PATTERN.fullmatch(code) and _http_status_of(cls) >= 500:
            codes.add(code)
    return frozenset(codes)


def build_domain_error_response(
    exc: DomainError,
    request_id: str,
    *,
    metrics: ExceptionMetricsPort | None = None,
) -> JSONResponse:
    """由领域异常构造统一错误响应——异常处理器与网关中间件共用的唯一出口

    错误体固定为 {"error": <to_dict() 结果>, "request_id": <请求标识>}。
    响应头按状态码补齐：所有状态码带 X-Error-Code；401 带 WWW-Authenticate
    （供认证依赖与客户端触发重新认证）；429 且 context.retry_after 为正整数时带 Retry-After。
    传入 metrics 时在本函数内计数恰一次，调用方不得再自行计数。

    Args:
        exc: 领域异常实例
        request_id: 请求追踪标识
        metrics: 可选的异常指标采集端口

    Returns:
        JSON 格式的错误响应
    """
    try:
        error_dict = exc.to_dict()
    except Exception as to_dict_err:
        logger.warning(
            "to_dict() failed for %s: %s, falling back to manual serialization",
            type(exc).__name__,
            to_dict_err,
        )
        code_raw = getattr(exc, "code", None)
        error_dict = {
            "code": code_raw if code_raw else "EXCEPTION_999",
            "message": str(exc)[:500],
            "context": getattr(exc, "context", None) or {},
        }
        cause = getattr(exc, "cause", None)
        if cause:
            error_dict["cause"] = {
                "type": type(cause).__name__,
                "message": str(cause),
            }

    safe_request_id = _sanitize_request_id(request_id)
    status_code = _get_http_status(exc)
    headers: dict[str, str] = {
        "X-Error-Code": str(getattr(exc, "code", "EXCEPTION_999") or "EXCEPTION_999"),
        "X-Request-ID": safe_request_id,
    }
    if status_code == status.HTTP_401_UNAUTHORIZED:
        headers["WWW-Authenticate"] = "Bearer"
    context = getattr(exc, "context", None)
    retry_after = context.get("retry_after") if isinstance(context, dict) else None
    if status_code == status.HTTP_429_TOO_MANY_REQUESTS and type(retry_after) is int and retry_after > 0:
        headers["Retry-After"] = str(retry_after)

    if metrics is not None:
        metrics.record_exception(type(exc).__name__, getattr(exc, "code", None))

    return JSONResponse(
        status_code=status_code,
        content={"error": error_dict, "request_id": safe_request_id},
        headers=headers,
    )


class ExceptionHandlers:
    """统一异常处理器注册

    Attributes:
        _app: FastAPI 应用实例
        _metrics: 可选的异常指标采集端口
    """

    def __init__(
        self,
        app: FastAPI,
        metrics: ExceptionMetricsPort | None = None,
    ) -> None:
        """初始化异常处理器

        Args:
            app: FastAPI 应用实例
            metrics: 可选的异常指标采集端口
        """
        self._app = app
        self._metrics = metrics
        self._register_handlers()

    def _register_handlers(self) -> None:
        """注册所有异常处理器到 FastAPI 应用"""
        self._app.add_exception_handler(RequestValidationError, self._handle_validation_error)
        self._app.add_exception_handler(PydanticValidationError, self._handle_pydantic_error)
        self._app.add_exception_handler(DomainError, self._handle_exception)
        self._app.add_exception_handler(Exception, self._handle_unexpected_error)

    def _record(self, exc: Exception) -> None:
        """记录异常指标

        Args:
            exc: 捕获的异常实例
        """
        if self._metrics is None:
            return
        code = getattr(exc, "code", None) if isinstance(exc, DomainError) else None
        self._metrics.record_exception(type(exc).__name__, code)

    @staticmethod
    def _extract_request_id(request: Request) -> str:
        """提取并校验请求追踪 ID（复用共享 RFC 9110 可见 ASCII 白名单）。"""
        raw = getattr(getattr(request, "state", None), "request_id", None)
        return _sanitize_request_id(raw)

    async def _handle_exception(self, request: Request, exc: Exception) -> JSONResponse:
        """处理领域基类异常，自动映射到 HTTP 状态码

        Args:
            request: 当前 HTTP 请求
            exc: 捕获的异常实例

        Returns:
            JSON 格式的错误响应
        """
        if not isinstance(exc, DomainError):
            return await self._handle_unexpected_error(request, exc)
        request_id = self._extract_request_id(request)

        # AuthenticationError locked 状态特殊处理
        if isinstance(exc, AuthenticationError):
            context: dict[str, Any] = getattr(exc, "context", {}) or {}
            if context.get("locked"):
                self._record(exc)
                error_code = getattr(exc, "code", "EXCEPTION_205") or "EXCEPTION_205"
                return JSONResponse(
                    status_code=status.HTTP_423_LOCKED,
                    content={
                        "error": {
                            "code": error_code,
                            "message": "Account is locked",
                            "context": context,
                        },
                        "request_id": request_id,
                    },
                    headers={"X-Error-Code": error_code, "X-Request-ID": request_id},
                )

        return build_domain_error_response(exc, request_id, metrics=self._metrics)

    async def _handle_validation_error(self, request: Request, exc: Exception) -> JSONResponse:
        """处理请求参数校验异常

        Args:
            request: 当前 HTTP 请求
            exc: RequestValidationError 实例

        Returns:
            JSON 格式的校验错误响应
        """
        if not isinstance(exc, RequestValidationError):
            raise TypeError(f"Expected RequestValidationError, got {type(exc).__name__}")
        request_id = self._extract_request_id(request)
        errors = []
        for error in exc.errors():
            errors.append(
                {
                    "field": ".".join(str(loc) for loc in error["loc"]),
                    "message": error["msg"],
                    "type": error["type"],
                }
            )

        self._record(exc)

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
            headers={"X-Error-Code": "EXCEPTION_201", "X-Request-ID": request_id},
        )

    async def _handle_pydantic_error(self, request: Request, exc: Exception) -> JSONResponse:
        """处理 Pydantic 数据校验异常

        Args:
            request: 当前 HTTP 请求
            exc: PydanticValidationError 实例

        Returns:
            JSON 格式的校验错误响应
        """
        if not isinstance(exc, PydanticValidationError):
            raise TypeError(f"Expected PydanticValidationError, got {type(exc).__name__}")
        request_id = self._extract_request_id(request)
        self._record(exc)
        try:
            serialized_errors = json.loads(exc.json())
        except ValueError:
            serialized_errors = json.loads(exc.json(include_input=False))
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "EXCEPTION_201",
                    "message": "Data validation error",
                    "context": {"errors": serialized_errors},
                },
                "request_id": request_id,
            },
            headers={"X-Error-Code": "EXCEPTION_201", "X-Request-ID": request_id},
        )

    async def _handle_unexpected_error(self, request: Request, exc: Exception) -> JSONResponse:
        """处理未预期的异常，返回 500 内部错误

        Args:
            request: 当前 HTTP 请求
            exc: 未预期的异常实例

        Returns:
            JSON 格式的 500 错误响应
        """
        logger.exception("Unexpected error: %s", exc)
        self._record(exc)
        request_id = self._extract_request_id(request)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "EXCEPTION_999",
                    "message": "Internal server error",
                    "context": {},
                },
                "request_id": request_id,
            },
            headers={"X-Error-Code": "EXCEPTION_999", "X-Request-ID": request_id},
        )


def register_exception_handlers(
    app: FastAPI,
    metrics: ExceptionMetricsPort | None = None,
) -> None:
    """注册异常处理器到 FastAPI 应用

    用法：register_exception_handlers(app)  # 初始化时调用一次

    Args:
        app: FastAPI 应用实例
        metrics: 可选的异常指标采集端口
    """
    ExceptionHandlers(app, metrics)
