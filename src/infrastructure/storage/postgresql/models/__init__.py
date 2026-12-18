"""基础设施层 PostgreSQL 模型包

定义所有 SQLAlchemy ORM 模型，映射到 PostgreSQL 数据库表
"""

from src.infrastructure.storage.postgresql.models.accessibility_preference import (
    AccessibilityPreferenceModel,
)
from src.infrastructure.storage.postgresql.models.archive import ArchiveModel
from src.infrastructure.storage.postgresql.models.audit import AuditLogModel
from src.infrastructure.storage.postgresql.models.audit_outbox import AuditOutboxModel
from src.infrastructure.storage.postgresql.models.brand_template import BrandTemplateModel
from src.infrastructure.storage.postgresql.models.dead_letter_queue import DeadLetterQueueModel
from src.infrastructure.storage.postgresql.models.dictionary import (
    DictionaryEntryModel,
    DictionarySnapshotModel,
)
from src.infrastructure.storage.postgresql.models.document import DocumentModel
from src.infrastructure.storage.postgresql.models.document_version import (
    DocumentVersionSnapshotModel,
)
from src.infrastructure.storage.postgresql.models.error_case import ErrorCaseModel
from src.infrastructure.storage.postgresql.models.evolution_log_entry import (
    EvolutionLogEntryModel,
)
from src.infrastructure.storage.postgresql.models.isolation_switch_log import (
    IsolationSwitchLogModel,
)
from src.infrastructure.storage.postgresql.models.login_attempt import LoginAttemptModel
from src.infrastructure.storage.postgresql.models.memory import (
    MemoryChangeHistoryModel,
    MemoryGroupMemberModel,
    MemoryMetadataModel,
)
from src.infrastructure.storage.postgresql.models.outbox import (
    Base,
    OutboxModel,
    pg_registry,
)
from src.infrastructure.storage.postgresql.models.permission import PermissionModel
from src.infrastructure.storage.postgresql.models.rbac_association import (
    role_permissions_table,
    user_roles_table,
)
from src.infrastructure.storage.postgresql.models.report import ReportModel
from src.infrastructure.storage.postgresql.models.role import RoleModel
from src.infrastructure.storage.postgresql.models.sandbox_session import SandboxSessionModel
from src.infrastructure.storage.postgresql.models.schema_validation import (
    SchemaValidationRecordModel,
)
from src.infrastructure.storage.postgresql.models.token_usage import TokenUsageLogModel
from src.infrastructure.storage.postgresql.models.tool_chain import ToolChainModel
from src.infrastructure.storage.postgresql.models.tool_execution import ToolExecutionModel
from src.infrastructure.storage.postgresql.models.tool_version import ToolVersionModel
from src.infrastructure.storage.postgresql.models.user import UserModel

__all__ = [
    "AccessibilityPreferenceModel",
    "ArchiveModel",
    "AuditLogModel",
    "AuditOutboxModel",
    "Base",
    "BrandTemplateModel",
    "DeadLetterQueueModel",
    "OutboxModel",
    "UserModel",
    "RoleModel",
    "PermissionModel",
    "DocumentModel",
    "DocumentVersionSnapshotModel",
    "ErrorCaseModel",
    "EvolutionLogEntryModel",
    "DictionaryEntryModel",
    "DictionarySnapshotModel",
    "MemoryMetadataModel",
    "MemoryChangeHistoryModel",
    "MemoryGroupMemberModel",
    "LoginAttemptModel",
    "ToolChainModel",
    "ToolExecutionModel",
    "ToolVersionModel",
    "SchemaValidationRecordModel",
    "SandboxSessionModel",
    "IsolationSwitchLogModel",
    "ReportModel",
    "TokenUsageLogModel",
    "user_roles_table",
    "role_permissions_table",
    "pg_registry",
]
