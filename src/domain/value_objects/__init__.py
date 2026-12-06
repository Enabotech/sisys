"""领域层值对象模块

领域值对象是领域模型中的不可变对象，通过值而非标识来衡量
本模块聚合所有值对象定义，统一对外导出
"""

from src.domain.value_objects.api_security_result import (
    InjectionDetectionResult,
    RateLimitResult,
)
from src.domain.value_objects.auto_trigger_context import AutoTriggerContext
from src.domain.value_objects.backup_result import (
    BackupResult,
    BackupStatus,
    BackupType,
    RestoreResult,
)
from src.domain.value_objects.citation import Citation
from src.domain.value_objects.compliance_result import ComplianceResult
from src.domain.value_objects.container_security_result import (
    EscapeAttempt,
    IsolationVerificationResult,
    NetworkIsolationResult,
    ResourceLimitsStatus,
)
from src.domain.value_objects.data_integrity_result import IntegrityResult
from src.domain.value_objects.debate import (
    ConsensusArea,
    DebatePerspective,
    DebateQuality,
    DebateResult,
    DebateTopic,
    DisagreementArea,
    PerspectiveAnalysis,
    RiskView,
)
from src.domain.value_objects.document_format import (
    ARCHIVE_EXTENSIONS,
    DOCUMENT_EXTENSIONS,
    SUPPORTED_FORMATS,
    get_extension,
    get_mime_type,
    is_supported,
)
from src.domain.value_objects.document_version import (
    DocumentVersionDiff,
    DocumentVersionSnapshot,
)
from src.domain.value_objects.flow_status import FlowStatus
from src.domain.value_objects.gateway_decision import GatewayDecision
from src.domain.value_objects.gateway_request import GatewayRequest
from src.domain.value_objects.intrusion_detection_result import (
    AttackDetectionResult,
    IntrusionStats,
)
from src.domain.value_objects.isolation_access import (
    AccessOperation,
    IsolationAccessDecision,
    IsolationResource,
    IsolationViolationKind,
    decide_isolation_access,
    decide_tool_access,
    resource_is_private,
)
from src.domain.value_objects.isolation_policy import (
    ISOLATION_POLICIES,
    MVP_ALLOWED_LEVELS,
    DataIsolationMode,
    IsolationPolicy,
    get_isolation_policy,
)
from src.domain.value_objects.parsed_document import (
    BoundingBox,
    BoundingBoxResult,
    ColumnInfo,
    ColumnType,
    MergedCell,
    ParsedDocument,
    ParsedElement,
    ParsedPage,
    ParsedTable,
)
from src.domain.value_objects.rate_limit_policy import TokenBucketPolicy
from src.domain.value_objects.semantic_chunk import (
    ChunkBoundaryType,
    ChunkingConfig,
    ChunkingProfile,
    IndexLevel,
    SemanticChunk,
)
from src.domain.value_objects.storage_encryption_result import (
    EncryptedData,
    EncryptionVerificationResult,
)
from src.domain.value_objects.timestamps import utc_now_after
from src.domain.value_objects.token_payload import TokenPayload
from src.domain.value_objects.udmr_task import UDMRTask
from src.domain.value_objects.upload_limits import (
    CHUNK_SIZES,
    CHUNKED_UPLOAD_TTL,
    MAX_ARCHIVE_EXTRACTED_SIZE,
    MAX_BATCH_COUNT,
    MAX_BATCH_SIZE,
    MAX_COMPRESSION_RATIO,
    MAX_FILE_SIZE,
    MAX_FILENAME_LENGTH,
    MAX_NESTING_DEPTH,
    get_chunk_size,
)

__all__ = [
    "ARCHIVE_EXTENSIONS",
    "AttackDetectionResult",
    "AutoTriggerContext",
    "BackupResult",
    "BackupStatus",
    "BackupType",
    "BoundingBox",
    "BoundingBoxResult",
    "Citation",
    "ChunkBoundaryType",
    "ChunkingConfig",
    "CHUNKED_UPLOAD_TTL",
    "CHUNK_SIZES",
    "ColumnInfo",
    "ColumnType",
    "ComplianceResult",
    "DocumentVersionDiff",
    "DocumentVersionSnapshot",
    "DOCUMENT_EXTENSIONS",
    "EncryptedData",
    "EncryptionVerificationResult",
    "EscapeAttempt",
    "FlowStatus",
    "GatewayDecision",
    "GatewayRequest",
    "InjectionDetectionResult",
    "IntegrityResult",
    "ISOLATION_POLICIES",
    "ConsensusArea",
    "DebatePerspective",
    "DebateQuality",
    "DebateResult",
    "DebateTopic",
    "DisagreementArea",
    "PerspectiveAnalysis",
    "RiskView",
    "IntrusionStats",
    "IsolationVerificationResult",
    "MVP_ALLOWED_LEVELS",
    "DataIsolationMode",
    "IsolationPolicy",
    "get_isolation_policy",
    "AccessOperation",
    "IsolationAccessDecision",
    "IsolationResource",
    "IsolationViolationKind",
    "decide_isolation_access",
    "decide_tool_access",
    "resource_is_private",
    "MAX_ARCHIVE_EXTRACTED_SIZE",
    "MAX_BATCH_COUNT",
    "MAX_BATCH_SIZE",
    "MAX_COMPRESSION_RATIO",
    "MAX_FILE_SIZE",
    "MAX_FILENAME_LENGTH",
    "MAX_NESTING_DEPTH",
    "MergedCell",
    "NetworkIsolationResult",
    "ParsedDocument",
    "ParsedElement",
    "ParsedPage",
    "ParsedTable",
    "RateLimitResult",
    "ResourceLimitsStatus",
    "RestoreResult",
    "SemanticChunk",
    "ChunkingProfile",
    "IndexLevel",
    "SUPPORTED_FORMATS",
    "TokenBucketPolicy",
    "TokenPayload",
    "UDMRTask",
    "utc_now_after",
    "get_chunk_size",
    "get_extension",
    "get_mime_type",
    "is_supported",
]
