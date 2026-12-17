"""应用层组合根模块

所有端口的注册和装配在此完成，是唯一允许注册端口的位置
遵循六边形架构原则：领域层定义端口，基础设施层实现端口，组合根负责装配
"""

from __future__ import annotations

import logging
import os
from typing import Any, cast

import redis.asyncio as aioredis

from src.domain.ports.registry import (
    Lifetime,
    _global_registry,
    register_port,
)

logger = logging.getLogger(__name__)


# 工厂函数已迁移至对应 infrastructure/config/ 模块；组合根仅做装配，不包含业务逻辑
# 组合根仅做装配，不包含业务逻辑


def bootstrap() -> None:
    """引导端口注册表，注册所有已知端口

    在应用启动时调用一次

    Args:
        无

    Returns:
        无
    """
    logger.info("Bootstrapping port registry...")

    # Import all domain ports for registration
    # Storage layer ports
    # Auto-Invocation Pipeline
    from src.application.event_handlers.auto_execute_completed_handler import (
        AutoExecuteCompletedHandler,
    )
    from src.application.event_handlers.auto_route_handler import AutoRouteHandler
    from src.application.event_handlers.auto_trigger_handler import AutoTriggerHandler
    from src.application.event_handlers.udmr_handler import UDMRHandler
    from src.application.ports.compressor_service import CompressorService
    from src.application.ports.document_storage_port import DocumentStoragePort
    from src.application.ports.event_subscriber import EventSubscriber
    from src.application.ports.exception_metrics_port import ExceptionMetricsPort
    from src.application.ports.memory_cache_port import MemoryCachePort
    from src.application.ports.memory_file_port import MemoryFilePort
    from src.application.ports.memory_graph_port import MemoryGraphPort
    from src.application.ports.memory_vector_port import MemoryVectorPort
    from src.application.ports.metrics_port import MetricsPort
    from src.application.ports.public_blackboard import PublicBlackboard
    from src.application.ports.semantic_cache import SemanticCache
    from src.application.ports.session_cache_port import SessionCachePort
    from src.application.ports.text_extractor_service import TextExtractorService
    from src.application.services.unified_storage_gateway import UnifiedStorageGateway
    from src.domain.ports.api_security_service import APISecurityServicePort
    from src.domain.ports.audit_repository import AuditRepositoryPort
    from src.domain.ports.audit_service import AuditServicePort

    # Auth ports
    from src.domain.ports.auth_service import AuthServicePort

    # Security Level 3 Compliance Ports (等保2.0三级)
    from src.domain.ports.backup_recovery_service import BackupRecoveryServicePort

    # Other domain ports
    # Compliance ports
    from src.domain.ports.compliance_gateway import ComplianceGatewayPort

    # Connection manager
    from src.domain.ports.connection_manager import ConnectionManager
    from src.domain.ports.container_security_service import ContainerSecurityServicePort
    from src.domain.ports.cross_border_transfer_service import CrossBorderTransferServicePort
    from src.domain.ports.data_integrity_service import DataIntegrityServicePort
    from src.domain.ports.data_residency_enforcer import DataResidencyEnforcerPort

    # Event listener port
    from src.domain.ports.event_listener import EventListener

    # Event ports
    from src.domain.ports.event_publisher import EventPublisher
    from src.domain.ports.hash_router_protocol import HashRouterProtocol
    from src.domain.ports.injection_detector import InjectionDetectorPort
    from src.domain.ports.intrusion_detection_service import IntrusionDetectionServicePort
    from src.domain.ports.l0_storage import L0StoragePort
    from src.domain.ports.l1_cache import L1CachePort
    from src.domain.ports.login_attempt_repository import LoginAttemptRepositoryPort
    from src.domain.ports.outbox import OutboxRepository
    from src.domain.ports.password_validation_service import PasswordValidationServicePort
    from src.domain.ports.permission_service import PermissionServicePort
    from src.domain.ports.pipl_compliance_service import PIPLComplianceServicePort
    from src.domain.ports.rate_limiter import RateLimiterPort
    from src.domain.ports.role_repository import RoleRepositoryPort
    from src.domain.ports.saga import SagaRepositoryProtocol

    # Service protocols (migrated from services)
    from src.domain.ports.sandbox_executor import SandboxExecutor
    from src.domain.ports.semantic_router_protocol import SemanticRouterProtocol
    from src.domain.ports.sensitive_data_detector import SensitiveDataDetectorPort
    from src.domain.ports.session_storage import SessionStorage
    from src.domain.ports.snapshot_repository_protocol import SnapshotRepositoryProtocol
    from src.domain.ports.storage_encryption_service import StorageEncryptionServicePort
    from src.domain.ports.token_blacklist import TokenBlacklistPort
    from src.domain.ports.unified_storage import UnifiedStoragePort

    # Transaction subsystem
    from src.domain.ports.unit_of_work import UnitOfWorkFactory

    # Repository ports
    from src.domain.ports.user_repository import UserRepositoryPort
    from src.domain.ports.user_role_repository import UserRoleRepositoryPort
    from src.domain.ports.whitelist_service import WhitelistServicePort
    from src.domain.services.auto_execute_service import AutoExecuteService
    from src.domain.services.auto_route_service import AutoRouteService
    from src.domain.services.auto_trigger_service import AutoTriggerService

    # === Storage Layer ===
    from src.infrastructure.config.auto_route import AutoRouteConfig
    from src.infrastructure.config.gateway import GatewayConfig
    from src.infrastructure.config.redis import RedisConfig
    from src.infrastructure.config.sandbox import SandboxConfig
    from src.infrastructure.external_services.sandbox.session_namespace_manager import (
        SessionNamespaceManager,
    )
    from src.infrastructure.messaging.inmemory_event_listener import InMemoryEventListener
    from src.infrastructure.messaging.unit_of_work.postgresql_unit_of_work import (
        PostgreSQLUnitOfWork,
    )
    from src.infrastructure.saga.saga_repository import PostgreSQLSagaRepository
    from src.infrastructure.scheduler.heartbeat_scheduler import HeartbeatScheduler
    from src.infrastructure.security.api_security_service_impl import APISecurityServiceImpl
    from src.infrastructure.security.audit_service_impl import AuditServiceImpl
    from src.infrastructure.security.auth_service_impl import AuthServiceImpl
    from src.infrastructure.security.encryption_service import EncryptionService
    from src.infrastructure.security.jwt_service import JWTService
    from src.infrastructure.security.token_blacklist import RedisTokenBlacklist
    from src.infrastructure.security.token_bucket_rate_limiter import RedisTokenBucketRateLimiter
    from src.infrastructure.storage.redis.redis_manager import RedisManager

    register_port(
        name="redis_connection_manager",
        version="v1.0.0",
        interface=ConnectionManager,
        impl=lambda resolver: RedisManager(RedisConfig.from_env()),
        module="src.infrastructure.storage.redis.redis_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("redis", "infrastructure"),
    )

    register_port(
        name="redis_client",
        version="v1.0.0",
        interface=aioredis.Redis,
        impl=lambda resolver: resolver.resolve("redis_connection_manager").get_client(),
        module="src.infrastructure.storage.redis.redis_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("redis", "infrastructure"),
    )

    # === ConnectionManagers (L2/L3/L5) ===
    from neo4j import AsyncDriver
    from qdrant_client import AsyncQdrantClient
    from sqlalchemy.ext.asyncio import AsyncEngine

    from src.infrastructure.config.neo4j import Neo4jConfig
    from src.infrastructure.config.postgresql import PostgreSQLConfig
    from src.infrastructure.config.qdrant import QdrantConfig
    from src.infrastructure.storage.neo4j.neo4j_manager import Neo4jManager
    from src.infrastructure.storage.postgresql.postgresql_manager import PostgreSQLManager
    from src.infrastructure.storage.qdrant.qdrant_manager import QdrantManager

    register_port(
        name="postgresql_connection_manager",
        version="v1.0.0",
        interface=ConnectionManager,
        impl=lambda resolver: PostgreSQLManager(PostgreSQLConfig.from_env()),
        module="src.infrastructure.storage.postgresql.postgresql_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("postgresql", "infrastructure"),
    )

    register_port(
        name="qdrant_connection_manager",
        version="v1.0.0",
        interface=ConnectionManager,
        impl=lambda resolver: QdrantManager(QdrantConfig.from_env()),
        module="src.infrastructure.storage.qdrant.qdrant_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("qdrant", "infrastructure"),
    )

    register_port(
        name="neo4j_connection_manager",
        version="v1.0.0",
        interface=ConnectionManager,
        impl=lambda resolver: Neo4jManager.from_config(Neo4jConfig.from_env()),
        module="src.infrastructure.storage.neo4j.neo4j_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("neo4j", "infrastructure"),
    )

    register_port(
        name="postgresql_async_engine",
        version="v1.0.0",
        interface=AsyncEngine,
        impl=lambda resolver: resolver.resolve("postgresql_connection_manager").get_client(),
        module="src.infrastructure.storage.postgresql.postgresql_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("postgresql", "infrastructure"),
    )

    # === Session Factory (ContextVar-based session management) ===
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    register_port(
        name="session_factory",
        version="v1.0.0",
        interface=async_sessionmaker,
        impl=lambda resolver: async_sessionmaker(
            bind=resolver.resolve("postgresql_async_engine"),
            class_=AsyncSession,
            expire_on_commit=False,
        ),
        module="src.infrastructure.storage.postgresql.session_context",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("postgresql", "session"),
    )

    register_port(
        name="qdrant_client",
        version="v1.0.0",
        interface=AsyncQdrantClient,
        impl=lambda resolver: resolver.resolve("qdrant_connection_manager").get_client(),
        module="src.infrastructure.storage.qdrant.qdrant_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("qdrant", "infrastructure"),
    )

    register_port(
        name="neo4j_driver",
        version="v1.0.0",
        interface=AsyncDriver,
        impl=lambda resolver: resolver.resolve("neo4j_connection_manager").get_client(),
        module="src.infrastructure.storage.neo4j.neo4j_manager",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("neo4j", "infrastructure"),
    )

    # l0_storage 工厂 lambda（核销 R2 批 K5——原字符串 impl 缺 fs 层级必炸；
    # from_env 防裸构陷阱[空 path 落相对路径污染 CWD]；FileMemoryAdapter 实现
    # 在 storage/fs/，工厂注入形态与 redis_connection_manager 先例同款）
    from src.infrastructure.config.memory import MemoryConfig
    from src.infrastructure.storage.fs.file_memory_adapter import FileMemoryAdapter

    register_port(
        name="l0_storage",
        version="v1.1.0",
        interface=L0StoragePort,
        impl=lambda resolver: FileMemoryAdapter(MemoryConfig.from_env()),
        module="src.infrastructure.storage.fs.file_memory_adapter",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    register_port(
        name="redis_adapter",
        version="v1.0.0",
        interface=L1CachePort,
        impl="src.infrastructure.storage.redis.redis_adapter.RedisAdapter",
        module="src.infrastructure.storage.redis.redis_adapter",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
        tags=("redis", "cache"),
    )

    register_port(
        name="memory_cache",
        version="v1.0.0",
        interface=MemoryCachePort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.redis.redis_memory_cache",
            fromlist=["RedisMemoryCache"],
        ).RedisMemoryCache(
            adapter=resolver.resolve("redis_adapter"),
        ),
        module="src.infrastructure.storage.redis.redis_memory_cache",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
        tags=("redis", "cache", "memory"),
    )

    register_port(
        name="session_storage",
        version="v1.0.0",
        interface=SessionStorage,
        impl="src.infrastructure.storage.redis.session_storage.RedisSessionStorage",
        module="src.infrastructure.storage.redis.session_storage",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
        tags=("redis", "session"),
    )

    # === L2 Memory Repository Ports (Rule 3) ===
    from src.domain.ports.memory_repository import (
        L2ChangeHistoryRepositoryPort,
        L2GroupMemberRepositoryPort,
        L2MetadataRepositoryPort,
    )

    register_port(
        name="memory_metadata",
        version="v1.0.0",
        interface=L2MetadataRepositoryPort,
        impl="src.infrastructure.storage.postgresql.repository.memory_metadata_repository.PostgreSQLMemoryMetadataRepository",
        module="src.infrastructure.storage.postgresql.repository.memory_metadata_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    register_port(
        name="memory_change_history",
        version="v1.0.0",
        interface=L2ChangeHistoryRepositoryPort,
        impl="src.infrastructure.storage.postgresql.repository.memory_change_history_repository.PostgreSQLMemoryChangeHistoryRepository",
        module="src.infrastructure.storage.postgresql.repository.memory_change_history_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    register_port(
        name="memory_group_member",
        version="v1.0.0",
        interface=L2GroupMemberRepositoryPort,
        impl="src.infrastructure.storage.postgresql.repository.memory_group_member_repository.PostgreSQLMemoryGroupMemberRepository",
        module="src.infrastructure.storage.postgresql.repository.memory_group_member_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    # === L3/L4/L5 Storage Layer Ports (Rule 3) ===
    from src.domain.ports.l3_vector import L3VectorPort
    from src.domain.ports.l4_object import L4ObjectPort
    from src.domain.ports.l5_graph import L5GraphPort
    from src.infrastructure.storage.qdrant.collection_manager import (
        QdrantCollectionManager,
    )
    from src.infrastructure.storage.qdrant.qdrant_adapter import QdrantAdapter
    from src.infrastructure.storage.qdrant.vector_storage import QdrantVectorStorage

    register_port(
        name="l3_vector",
        version="v1.0.0",
        interface=L3VectorPort,
        impl=lambda resolver: QdrantAdapter(
            storage=QdrantVectorStorage(resolver.resolve("qdrant_client")),
            collection_manager=QdrantCollectionManager(resolver.resolve("qdrant_client")),
        ),
        module="src.infrastructure.storage.qdrant.qdrant_adapter",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    register_port(
        name="l4_object",
        version="v1.0.0",
        interface=L4ObjectPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.minio.minio_adapter",
            fromlist=["MinIOAdapter"],
        ).MinIOAdapter(
            repository=__import__(
                "src.infrastructure.storage.minio.minio_repository",
                fromlist=["MinIORepository"],
            ).MinIORepository(
                bucket_manager=__import__(
                    "src.infrastructure.storage.minio.bucket_manager",
                    fromlist=["BucketManager"],
                ).BucketManager(
                    config=__import__(
                        "src.infrastructure.config.minio",
                        fromlist=["MinIOConfig"],
                    ).MinIOConfig.from_env(),
                ),
                object_operations=__import__(
                    "src.infrastructure.storage.minio.object_operations",
                    fromlist=["ObjectOperations"],
                ).ObjectOperations(
                    config=__import__(
                        "src.infrastructure.config.minio",
                        fromlist=["MinIOConfig"],
                    ).MinIOConfig.from_env(),
                ),
                worm_manager=__import__(
                    "src.infrastructure.storage.minio.worm_lifecycle",
                    fromlist=["WORMManager"],
                ).WORMManager(
                    config=__import__(
                        "src.infrastructure.config.minio",
                        fromlist=["MinIOConfig"],
                    ).MinIOConfig.from_env(),
                ),
            ),
        ),
        module="src.infrastructure.storage.minio.minio_adapter",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    register_port(
        name="l5_graph",
        version="v1.0.0",
        interface=L5GraphPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.neo4j.neo4j_adapter",
            fromlist=["Neo4jAdapter"],
        ).Neo4jAdapter(
            storage=__import__(
                "src.infrastructure.storage.neo4j.graph_storage",
                fromlist=["Neo4jGraphStorage"],
            ).Neo4jGraphStorage(
                driver=resolver.resolve("neo4j_driver"),
            ),
        ),
        module="src.infrastructure.storage.neo4j.neo4j_adapter",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    # === Repository Ports ===
    register_port(
        name="user_repo",
        version="v1.0.0",
        interface=UserRepositoryPort,
        impl="src.infrastructure.storage.postgresql.repository.user_repository.UserRepository",
        module="src.infrastructure.storage.postgresql.repository.user_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    register_port(
        name="role_repo",
        version="v1.0.0",
        interface=RoleRepositoryPort,
        impl="src.infrastructure.storage.postgresql.repository.role_repository.RoleRepository",
        module="src.infrastructure.storage.postgresql.repository.role_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    register_port(
        name="user_role_repo",
        version="v1.0.0",
        interface=UserRoleRepositoryPort,
        impl="src.infrastructure.storage.postgresql.repository.user_role_repository.UserRoleRepository",
        module="src.infrastructure.storage.postgresql.repository.user_role_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    register_port(
        name="login_attempt_repo",
        version="v1.0.0",
        interface=LoginAttemptRepositoryPort,
        impl="src.infrastructure.storage.postgresql.repository.login_attempt_repository.LoginAttemptRepository",
        module="src.infrastructure.storage.postgresql.repository.login_attempt_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    # audit_repo 双模式写入（核销 R2 批 K10——CLI set-isolation 路径 audit 联动
    # 降级修复：session_factory fallback 注入，isolation_switch_log DC-5 同款）
    from src.infrastructure.security.audit_repository_impl import AuditRepository as _AuditRepoImpl

    register_port(
        name="audit_repo",
        version="v1.1.0",
        interface=AuditRepositoryPort,
        impl=lambda resolver: _AuditRepoImpl(
            session_factory=resolver.resolve("session_factory"),
        ),
        module="src.infrastructure.security.audit_repository_impl",
        lifetime=Lifetime.SCOPED,
        owner="compliance-team",
    )

    register_port(
        name="audit_service",
        version="v1.0.0",
        interface=AuditServicePort,
        impl=lambda resolver: AuditServiceImpl(
            audit_repository=resolver.resolve("audit_repo"),
        ),
        module="src.infrastructure.security.audit_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
    )

    # === Auth Ports ===
    from src.infrastructure.config.auth import load_auth_config

    # token_blacklist 注入：登出吊销与验签/刷新的黑名单校验以此为前提（未注入时 logout 空操作、
    # 令牌至到期前仍有效）。认证配置经 load_auth_config() 受校验加载（Story 7-3——配置不完整
    # 即在接线处 fail-fast，不以空密钥签发令牌）
    register_port(
        name="auth_service",
        version="v1.0.0",
        interface=AuthServicePort,
        impl=lambda resolver: AuthServiceImpl(
            jwt_service=JWTService(load_auth_config()),
            encryption_service=EncryptionService(),
            user_repository=resolver.resolve("user_repo"),
            user_role_repository=resolver.resolve("user_role_repo"),
            login_attempt_repository=resolver.resolve("login_attempt_repo"),
            token_blacklist=resolver.resolve("token_blacklist"),
        ),
        module="src.infrastructure.security.auth_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="security-team",
    )

    register_port(
        name="permission_service",
        version="v1.0.0",
        interface=PermissionServicePort,
        impl="src.infrastructure.security.permission_service_impl.PermissionServiceImpl",
        module="src.infrastructure.security.permission_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="security-team",
    )

    register_port(
        name="token_blacklist",
        version="v1.0.0",
        interface=TokenBlacklistPort,
        impl=lambda resolver: RedisTokenBlacklist(redis_client=resolver.resolve("redis_client")),
        module="src.infrastructure.security.token_blacklist",
        lifetime=Lifetime.SINGLETON,
        owner="security-team",
    )

    register_port(
        name="password_validation",
        version="v1.0.0",
        interface=PasswordValidationServicePort,
        impl="src.infrastructure.security.password_validation_service.PasswordValidationService",
        module="src.infrastructure.security.password_validation_service",
        lifetime=Lifetime.SINGLETON,
        owner="security-team",
    )

    # === Event Ports ===
    from src.infrastructure.messaging.channel_router import ChannelRouter
    from src.infrastructure.messaging.rabbitmq_event_bus import RabbitMQEventBus
    from src.infrastructure.messaging.redis_event_bus import RedisEventBus
    from src.infrastructure.messaging.redis_publisher import RedisEventPublisher
    from src.infrastructure.messaging.redis_subscriber import RedisEventSubscriber

    register_port(
        name="router",
        version="v1.0.0",
        interface=ChannelRouter,
        impl=lambda resolver: ChannelRouter.from_default_config(),
        module="src.infrastructure.messaging.channel_router",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
    )

    register_port(
        name="redis_bus",
        version="v1.0.0",
        interface=EventPublisher,
        impl=lambda resolver: RedisEventBus(
            publisher=RedisEventPublisher(RedisConfig.from_env()),
            subscriber=RedisEventSubscriber(RedisConfig.from_env()),
            router=resolver.resolve("router"),
        ),
        module="src.infrastructure.messaging.redis_event_bus",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
        tags=("redis",),
    )

    register_port(
        name="rabbitmq_bus",
        version="v1.0.0",
        interface=EventPublisher,
        impl=lambda resolver: RabbitMQEventBus(
            outbox_repository=resolver.resolve("outbox_repo"),
            router=resolver.resolve("router"),
        ),
        module="src.infrastructure.messaging.rabbitmq_event_bus",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
        tags=("rabbitmq",),
    )

    register_port(
        name="event_publisher",
        version="v1.0.0",
        interface=EventPublisher,
        impl="src.infrastructure.messaging.dual_channel_event_bus.DualChannelEventBus",
        module="src.infrastructure.messaging.dual_channel_event_bus",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
        tags=("redis", "rabbitmq"),
    )

    register_port(
        name="outbox_repo",
        # Story 7-4：追加 count_by_status / oldest_pending_at 读面（兼容变更）——v1.0.0 → v1.1.0
        version="v1.1.0",
        interface=OutboxRepository,
        # Story 4.7：lambda 注入 session_factory（后台/CLI 路径 fallback 独立
        # session——无请求 session 时事件静默丢失的结构性修复；HTTP 路径仍走
        # 请求 session 同事务，事务性原子性不变）
        # Story 7-4：注入的工厂对两个运维读面是优先通道（读面经它走独立短只读会话，不并入请求事务）
        impl=lambda resolver: __import__(
            "src.infrastructure.messaging.outbox.outbox_repository",
            fromlist=["PostgreSQLOutboxRepository"],
        ).PostgreSQLOutboxRepository(session_factory=resolver.resolve("session_factory")),
        module="src.infrastructure.messaging.outbox.outbox_repository",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
        compatibility=("v1.0.0",),
    )

    # Story 7-4：死信队列首次注册（events 段死信读面——延迟加载的 PG 实现经构造器参数名
    # 自动注入 session_factory，count_pending 据此走独立短只读会话；写侧仍由消费基建专项接线）
    from src.domain.ports.dead_letter_queue import DeadLetterQueue

    register_port(
        name="dead_letter_queue",
        version="v1.0.0",
        interface=DeadLetterQueue,
        impl="src.infrastructure.messaging.outbox.postgres_dead_letter_queue.PostgresDeadLetterQueue",
        module="src.infrastructure.messaging.outbox.postgres_dead_letter_queue",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
    )

    from src.infrastructure.config.rabbitmq import RabbitMQConfig
    from src.infrastructure.messaging.outbox.outbox_processor import AsyncOutboxPoller
    from src.infrastructure.messaging.rabbitmq_publisher import RabbitMQPublisher

    register_port(
        name="rabbitmq_publisher",
        version="v1.0.0",
        interface=RabbitMQPublisher,
        impl=lambda resolver: RabbitMQPublisher(config=RabbitMQConfig.from_env()),
        module="src.infrastructure.messaging.rabbitmq_publisher",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
    )

    register_port(
        name="outbox_poller",
        version="v1.0.0",
        interface=AsyncOutboxPoller,
        impl=lambda resolver: AsyncOutboxPoller(
            outbox_repository=resolver.resolve("outbox_repo"),
            publisher=resolver.resolve("rabbitmq_publisher"),
            router=resolver.resolve("router"),
            session_factory=resolver.resolve("session_factory"),
        ),
        module="src.infrastructure.messaging.outbox.outbox_processor",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
    )

    # === Transaction Ports ===
    register_port(
        name="uow_factory",
        version="v1.0.0",
        interface=UnitOfWorkFactory,
        impl=lambda resolver: PostgreSQLUnitOfWork,
        module="src.infrastructure.messaging.unit_of_work.postgresql_unit_of_work",
        lifetime=Lifetime.TRANSIENT,
        owner="platform-team",
    )

    register_port(
        name="saga_repository",
        version="v1.0.0",
        interface=SagaRepositoryProtocol,
        impl=PostgreSQLSagaRepository,
        module="src.infrastructure.saga.saga_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform-team",
    )

    # === Compliance Ports ===
    register_port(
        name="compliance_gateway",
        version="v1.0.0",
        interface=ComplianceGatewayPort,
        impl="src.infrastructure.security.compliance_gateway_impl.ComplianceGatewayImpl",
        module="src.infrastructure.security.compliance_gateway_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
    )

    register_port(
        name="sensitive_data_detector",
        version="v1.0.0",
        interface=SensitiveDataDetectorPort,
        impl="src.infrastructure.security.sensitive_data_detector_impl.SensitiveDataDetectorImpl",
        module="src.infrastructure.security.sensitive_data_detector_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
    )

    register_port(
        name="data_residency_enforcer",
        version="v1.0.0",
        interface=DataResidencyEnforcerPort,
        impl="src.infrastructure.security.data_residency_enforcer_impl.DataResidencyEnforcerImpl",
        module="src.infrastructure.security.data_residency_enforcer_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
    )

    register_port(
        name="whitelist_service",
        version="v1.0.0",
        interface=WhitelistServicePort,
        impl="src.infrastructure.security.whitelist_service_impl.WhitelistServiceImpl",
        module="src.infrastructure.security.whitelist_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
    )

    register_port(
        name="pipl_compliance",
        version="v1.0.0",
        interface=PIPLComplianceServicePort,
        impl="src.infrastructure.security.pipl_compliance_service_impl.PIPLComplianceServiceImpl",
        module="src.infrastructure.security.pipl_compliance_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
    )

    register_port(
        name="cross_border_transfer",
        version="v1.0.0",
        interface=CrossBorderTransferServicePort,
        impl="src.infrastructure.security.cross_border_transfer_service_impl.CrossBorderTransferServiceImpl",
        module="src.infrastructure.security.cross_border_transfer_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
    )

    # === Security Level 3 Compliance Ports (等保2.0三级) ===
    register_port(
        name="intrusion_detection_service",
        version="v1.0.0",
        interface=IntrusionDetectionServicePort,
        impl="src.infrastructure.security.intrusion_detection_service_impl.IntrusionDetectionServiceImpl",
        module="src.infrastructure.security.intrusion_detection_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
        tags=("security", "compliance", "intrusion-detection"),
    )

    register_port(
        name="data_integrity_service",
        version="v1.0.0",
        interface=DataIntegrityServicePort,
        impl="src.infrastructure.security.data_integrity_service_impl.DataIntegrityServiceImpl",
        module="src.infrastructure.security.data_integrity_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
        tags=("security", "compliance", "data-integrity"),
    )

    register_port(
        name="backup_recovery_service",
        version="v1.0.0",
        interface=BackupRecoveryServicePort,
        impl="src.infrastructure.security.backup_recovery_service_impl.BackupRecoveryServiceImpl",
        module="src.infrastructure.security.backup_recovery_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
        tags=("security", "compliance", "backup-recovery"),
    )

    register_port(
        name="storage_encryption_service",
        version="v1.0.0",
        interface=StorageEncryptionServicePort,
        impl="src.infrastructure.security.storage_encryption_service_impl.StorageEncryptionServiceImpl",
        module="src.infrastructure.security.storage_encryption_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
        tags=("security", "compliance", "encryption"),
    )

    register_port(
        name="injection_detector",
        version="v1.0.0",
        interface=InjectionDetectorPort,
        impl="src.infrastructure.security.injection_detector_impl.RegexInjectionDetector",
        module="src.infrastructure.security.injection_detector_impl",
        lifetime=Lifetime.SINGLETON,
        owner="security-team",
        tags=("security", "gateway", "injection-detection"),
    )

    register_port(
        name="rate_limiter",
        version="v1.0.0",
        interface=RateLimiterPort,
        impl=lambda resolver: RedisTokenBucketRateLimiter(cache=resolver.resolve("redis_adapter")),
        module="src.infrastructure.security.token_bucket_rate_limiter",
        lifetime=Lifetime.SINGLETON,
        owner="security-team",
        tags=("security", "gateway", "rate-limit"),
    )

    register_port(
        name="api_security_service",
        version="v2.0.0",
        interface=APISecurityServicePort,
        impl=lambda resolver: APISecurityServiceImpl(
            rate_limiter=resolver.resolve("rate_limiter"),
            injection_detector=resolver.resolve("injection_detector"),
            config=GatewayConfig.from_env(),
        ),
        module="src.infrastructure.security.api_security_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
        tags=("security", "compliance", "api-security"),
    )

    register_port(
        name="container_security_service",
        version="v1.0.0",
        interface=ContainerSecurityServicePort,
        impl="src.infrastructure.security.container_security_service_impl.ContainerSecurityServiceImpl",
        module="src.infrastructure.security.container_security_service_impl",
        lifetime=Lifetime.SINGLETON,
        owner="compliance-team",
        tags=("security", "compliance", "container-security"),
    )

    # === Application Layer Ports ===
    # semantic_cache 从 SCOPED 升级为 SINGLETON（缓存实例全局共享）
    register_port(
        name="semantic_cache",
        version="v1.1.0",
        interface=SemanticCache,
        impl="src.infrastructure.storage.redis.semantic_cache.RedisSemanticCache",
        module="src.infrastructure.storage.redis.semantic_cache",
        lifetime=Lifetime.SINGLETON,
        owner="cache-team",
        compatibility=("v1.0.0",),
    )

    register_port(
        name="public_blackboard",
        version="v1.0.0",
        interface=PublicBlackboard,
        impl="src.infrastructure.storage.redis.public_blackboard.RedisPublicBlackboard",
        module="src.infrastructure.storage.redis.public_blackboard",
        lifetime=Lifetime.SCOPED,
        owner="collaboration-team",
    )

    register_port(
        name="sandbox_executor",
        version="v1.0.0",
        interface=SandboxExecutor,
        # Story 4.4 — 切换 impl 至 aiodocker 实现(mock 已 git tag 保留紧急回滚)
        # lambda 工厂注入 session_repo,确保 is_container_running / execute_code 能查询 container_id
        # Round 2 审查修订: 注入 event_publisher(生命周期事件发布) + SandboxConfig(配额配置化)
        impl=lambda resolver: __import__(
            "src.infrastructure.external_services.sandbox.aiodocker_sandbox_adapter",
            fromlist=["AioDockerSandboxAdapter"],
        ).AioDockerSandboxAdapter(
            max_concurrent=SandboxConfig.from_env().max_concurrent_containers,
            session_repo=resolver.resolve("sandbox_session_repository"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.infrastructure.external_services.sandbox.aiodocker_sandbox_adapter",
        lifetime=Lifetime.SCOPED,
        owner="sandbox-team",
        tags=("sandbox", "docker", "execution"),
    )

    # Story 4.4 — SandboxSession 仓储(Postgres 实现,与既有 3/4 仓储惯例一致)
    register_port(
        name="sandbox_session_repository",
        version="v1.0.0",
        interface=__import__(
            "src.domain.ports.sandbox_session_repository",
            fromlist=["SandboxSessionRepositoryPort"],
        ).SandboxSessionRepositoryPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.sandbox_session_repository",
            fromlist=["PostgreSQLSandboxSessionRepository"],
        ).PostgreSQLSandboxSessionRepository(),
        module="src.infrastructure.storage.postgresql.repository.sandbox_session_repository",
        lifetime=Lifetime.SCOPED,
        owner="sandbox-team",
        tags=("sandbox", "repository", "postgresql"),
    )

    # Story 4.4 — SandboxSessionReaper(30 分钟空闲清理 + 孤儿扫描)
    register_port(
        name="sandbox_session_reaper",
        version="v1.0.0",
        interface=__import__(
            "src.application.services.sandbox_session_reaper",
            fromlist=["SandboxSessionReaper"],
        ).SandboxSessionReaper,
        impl=lambda resolver: __import__(
            "src.application.services.sandbox_session_reaper",
            fromlist=["SandboxSessionReaper"],
        ).SandboxSessionReaper(
            sandbox=resolver.resolve("sandbox_executor"),
            session_repo=resolver.resolve("sandbox_session_repository"),
            idle_timeout_minutes=SandboxConfig.from_env().idle_timeout_minutes,
        ),
        module="src.application.services.sandbox_session_reaper",
        lifetime=Lifetime.SINGLETON,
        owner="sandbox-team",
        tags=("sandbox", "reaper", "ttl"),
    )

    # metrics 端口工厂（infrastructure/config/metrics.py——组合根零私有函数纪律）
    from src.infrastructure.config.metrics import build_metrics_port

    register_port(
        name="metrics",
        version="v1.0.0",
        interface=MetricsPort,
        impl=build_metrics_port,
        module="src.infrastructure.monitoring.metrics_port_impl",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
    )

    register_port(
        name="exception_metrics",
        # Story 7-4：追加 collect_as_dict 读面（兼容变更）——v1.0.0 → v1.1.0
        version="v1.1.0",
        interface=ExceptionMetricsPort,
        impl="src.infrastructure.monitoring.exception_metrics_adapter.ExceptionMetricsAdapter",
        module="src.infrastructure.monitoring.exception_metrics_adapter",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
        compatibility=("v1.0.0",),
    )

    # Story 7-4：延迟度量（滑动窗口 + Prometheus 直方图——检索入口打点的写入方 / 健康度仪表盘的读取方）
    from src.domain.ports.latency_metrics import LatencyMetricsPort
    from src.infrastructure.config.latency_metrics import build_latency_metrics

    register_port(
        name="latency_metrics",
        version="v1.0.0",
        interface=LatencyMetricsPort,
        impl=build_latency_metrics,
        module="src.infrastructure.monitoring.latency_metrics",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
    )

    # Story 7-4：Token 用量账本（逐次调用明细——仪表盘 tokens 段的读源；恒注入 session_factory 走独立短事务）
    from src.domain.ports.token_usage_ledger import TokenUsageLedgerPort
    from src.infrastructure.config.token_usage import build_token_usage_ledger

    register_port(
        name="token_usage_ledger",
        version="v1.0.0",
        interface=TokenUsageLedgerPort,
        impl=build_token_usage_ledger,
        module="src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
    )

    # Story 7-4：LLM 用量记录器（响应 usage → 成本计算 → metrics 计数器 + 逐次调用明细账本）
    from src.infrastructure.config.token_usage import build_llm_usage_recorder
    from src.infrastructure.monitoring.llm_usage_recorder import LLMUsageRecorder

    register_port(
        name="llm_usage_recorder",
        version="v1.0.0",
        interface=LLMUsageRecorder,
        impl=build_llm_usage_recorder,
        module="src.infrastructure.monitoring.llm_usage_recorder",
        lifetime=Lifetime.SINGLETON,
        owner="monitoring-team",
    )

    # Story 7-4：组件健康探测（六探测适配器元组——顺序与 COMPONENTS 一致；interface 是内置类型 tuple，
    # PortSpec.interface 的类型标注是 Type、泛型别名不入参，元素契约是 ComponentProbePort）
    from src.infrastructure.config.health_dashboard import build_component_probes

    register_port(
        name="component_health_probes",
        version="v1.0.0",
        interface=tuple,
        impl=build_component_probes,
        module="src.infrastructure.monitoring.component_probes",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
    )

    # Story 7-4：健康度仪表盘聚合服务（读侧聚合——R2 应用层具体端口组合注入十个端口：
    # component_health_probes / latency_metrics / token_usage_ledger / dead_letter_queue 四个为本 Story 首次注册，其余六个既有）
    # SINGLETON 捕获 SCOPED 声明注记（6-8 executive_view_service 先例同款）：本服务捕获 agent_repository 与
    # snapshot_repository 两个 SCOPED 依赖——clear_scoped() 生产未接线，SCOPED 与 SINGLETON 行为等价；
    # CLI 一次性进程 + 测试双清下无故障面。
    # server_error_codes 在装配时自统一异常处理器的公开辅助派生（DC-25——HTTP 映射表住 interfaces 层，
    # application 层不得 import；组合根是其既有消费方）。
    from src.application.ports.health_dashboard import HealthDashboardPort
    from src.application.services.health_dashboard_service import HealthDashboardService
    from src.application.use_cases.get_health_dashboard import GetHealthDashboardUseCase
    from src.interfaces.api.exception_handlers import get_server_error_codes

    register_port(
        name="health_dashboard_service",
        version="v1.0.0",
        interface=HealthDashboardPort,
        impl=lambda resolver: HealthDashboardService(
            probes=resolver.resolve("component_health_probes"),
            latency=resolver.resolve("latency_metrics"),
            token_ledger=resolver.resolve("token_usage_ledger"),
            agent_repository=resolver.resolve("agent_repository"),
            snapshot_repository=resolver.resolve("snapshot_repository"),
            cache_metrics=resolver.resolve("cache_metrics"),
            outbox_repository=resolver.resolve("outbox_repo"),
            dead_letter_queue=resolver.resolve("dead_letter_queue"),
            exception_metrics=resolver.resolve("exception_metrics"),
            server_error_codes=get_server_error_codes(),
            tracing=resolver.resolve("agent_tracing"),
        ),
        module="src.application.services.health_dashboard_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("health", "dashboard", "application"),
    )

    register_port(
        name="health_dashboard_use_case",
        version="v1.0.0",
        interface=GetHealthDashboardUseCase,
        impl=lambda resolver: GetHealthDashboardUseCase(service=resolver.resolve("health_dashboard_service")),
        module="src.application.use_cases.get_health_dashboard",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("health", "dashboard", "use_case", "application"),
    )

    register_port(
        name="text_extractor",
        version="v1.0.0",
        interface=TextExtractorService,
        impl="src.infrastructure.document.text_extractor_impl.TextExtractorService",
        module="src.infrastructure.document.text_extractor_impl",
        lifetime=Lifetime.SINGLETON,
        owner="document-team",
    )

    register_port(
        name="compressor",
        version="v1.0.0",
        interface=CompressorService,
        impl="src.infrastructure.storage.compressor_impl.CompressorService",
        module="src.infrastructure.storage.compressor_impl",
        lifetime=Lifetime.SINGLETON,
        owner="storage-team",
    )

    register_port(
        name="event_subscriber",
        version="v1.0.0",
        interface=EventSubscriber,
        impl=lambda resolver: resolver.resolve("event_publisher"),
        module="src.infrastructure.messaging.dual_channel_event_bus",
        lifetime=Lifetime.SINGLETON,
        owner="messaging-team",
    )

    # === Service Protocols ===

    register_port(
        name="snapshot_repository",
        version="v1.0.0",
        interface=SnapshotRepositoryProtocol,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.redis.redis_snapshot_store",
            fromlist=["RedisSnapshotStore"],
        ).RedisSnapshotStore(
            adapter=resolver.resolve("redis_adapter"),
        ),
        module="src.infrastructure.storage.redis.redis_snapshot_store",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
        tags=("redis", "snapshot"),
    )

    register_port(
        name="hash_router",
        version="v1.0.0",
        interface=HashRouterProtocol,
        impl="src.infrastructure.routing.hash_router.HashRouter",
        module="src.infrastructure.routing.hash_router",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
    )

    register_port(
        name="semantic_router",
        version="v1.0.0",
        interface=SemanticRouterProtocol,
        impl="src.infrastructure.routing.semantic_router.SemanticRouter",
        module="src.infrastructure.routing.semantic_router",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
    )

    # === Auto-Invocation Pipeline ===

    register_port(
        name="event_listener",
        version="v1.0.0",
        interface=EventListener,
        impl=lambda resolver: InMemoryEventListener(),
        module="src.infrastructure.messaging.inmemory_event_listener",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="auto_trigger_service",
        version="v1.0.0",
        interface=AutoTriggerService,
        impl=lambda resolver: AutoTriggerService(
            publisher=resolver.resolve("event_publisher"),
        ),
        module="src.domain.services.auto_trigger_service",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    # RoutingDecisionLogRepository — 路由决策日志仓储
    from src.domain.ports.routing_decision_log_repository import RoutingDecisionLogRepository
    from src.infrastructure.messaging.inmemory_routing_decision_log_repository import (
        InMemoryRoutingDecisionLogRepository,
    )

    register_port(
        name="routing_decision_log_repository",
        version="v1.0.0",
        interface=RoutingDecisionLogRepository,
        impl=lambda resolver: InMemoryRoutingDecisionLogRepository(),
        module="src.infrastructure.messaging.inmemory_routing_decision_log_repository",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="auto_route_service",
        version="v1.0.0",
        interface=AutoRouteService,
        impl=lambda resolver: AutoRouteService(
            publisher=resolver.resolve("event_publisher"),
            hash_router=resolver.resolve("hash_router"),
            semantic_router=resolver.resolve("semantic_router"),
            semantic_threshold=AutoRouteConfig.from_env().semantic_threshold,
            decision_log_repo=resolver.resolve("routing_decision_log_repository"),
        ),
        module="src.domain.services.auto_route_service",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="auto_execute_service",
        version="v1.0.0",
        interface=AutoExecuteService,
        impl=lambda resolver: AutoExecuteService(
            sandbox=resolver.resolve("sandbox_executor"),
            snapshot_repo=resolver.resolve("snapshot_repository"),
        ),
        module="src.domain.services.auto_execute_service",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="auto_route_handler",
        version="v1.0.0",
        interface=AutoRouteHandler,
        impl=lambda resolver: AutoRouteHandler(
            auto_route_service=resolver.resolve("auto_route_service"),
        ),
        module="src.application.event_handlers.auto_route_handler",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="auto_execute_completed_handler",
        version="v1.0.0",
        interface=AutoExecuteCompletedHandler,
        impl=lambda resolver: AutoExecuteCompletedHandler(
            publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.event_handlers.auto_execute_completed_handler",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="heartbeat_scheduler",
        version="v1.0.0",
        interface=HeartbeatScheduler,
        impl=lambda resolver: HeartbeatScheduler(
            redis_config=RedisConfig.from_env(),
        ),
        module="src.infrastructure.scheduler.heartbeat_scheduler",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="session_namespace_manager",
        version="v1.0.0",
        interface=SessionNamespaceManager,
        impl=lambda resolver: SessionNamespaceManager(
            sandbox=resolver.resolve("sandbox_executor"),
        ),
        module="src.infrastructure.external_services.sandbox.session_namespace_manager",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    register_port(
        name="auto_trigger_handler",
        version="v1.0.0",
        interface=AutoTriggerHandler,
        impl=lambda resolver: AutoTriggerHandler(
            auto_trigger_service=resolver.resolve("auto_trigger_service"),
            event_listener=resolver.resolve("event_listener"),
        ),
        module="src.application.event_handlers.auto_trigger_handler",
        lifetime=Lifetime.SINGLETON,
        owner="auto-invocation-team",
    )

    # === Rule 4: Application Port Implementations ===
    # memory_file_storage 工厂 lambda（核销 R2 批 K5——impl 路径修正 + 懒 resolve
    # l0_storage 依赖注入；MemoryFileStorage 实现在 storage/fs/）
    register_port(
        name="memory_file_storage",
        version="v1.1.0",
        interface=MemoryFilePort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.fs.memory_file_storage",
            fromlist=["MemoryFileStorage"],
        ).MemoryFileStorage(resolver.resolve("l0_storage")),
        module="src.infrastructure.storage.fs.memory_file_storage",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    register_port(
        name="session_cache",
        version="v1.0.0",
        interface=SessionCachePort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.redis.redis_session_cache",
            fromlist=["RedisSessionCache"],
        ).RedisSessionCache(
            adapter=resolver.resolve("redis_adapter"),
        ),
        module="src.infrastructure.storage.redis.redis_session_cache",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
        tags=("redis", "session"),
    )

    register_port(
        name="memory_vector_storage",
        version="v1.0.0",
        interface=MemoryVectorPort,
        impl="src.infrastructure.storage.qdrant.qdrant_memory_vector_storage.QdrantMemoryVectorStorage",
        module="src.infrastructure.storage.qdrant.qdrant_memory_vector_storage",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    register_port(
        name="document_storage",
        version="v1.0.0",
        interface=DocumentStoragePort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.minio.minio_document_storage",
            fromlist=["MinIODocumentStorage"],
        ).MinIODocumentStorage(
            adapter=resolver.resolve("l4_object"),
        ),
        module="src.infrastructure.storage.minio.minio_document_storage",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    # Document Repository — PostgreSQL 文档元数据持久化
    # Story 7-1：impl 字符串→lambda（session_factory 注入——save/find 双模式
    # session 的 CLI/后台 fallback 装配位，archive/report 仓储族先例对齐；
    # 请求路径行为不变——ContextVar 活动会话优先分支）
    from src.domain.ports.document_repository import DocumentRepositoryPort
    from src.infrastructure.storage.postgresql.repository.document_repository import PostgreSQLDocumentRepository

    register_port(
        name="document_repository",
        version="v1.1.0",
        interface=DocumentRepositoryPort,
        impl=lambda resolver: PostgreSQLDocumentRepository(
            session_factory=resolver.resolve("session_factory"),
        ),
        module="src.infrastructure.storage.postgresql.repository.document_repository",
        lifetime=Lifetime.SCOPED,
        owner="doc-team",
    )

    # DocumentUploadService — 应用层文档上传编排
    from src.application.services.document_upload_service import DocumentUploadService

    register_port(
        name="document_upload_service",
        version="v1.0.0",
        interface=DocumentUploadService,
        impl=lambda resolver: DocumentUploadService(
            document_repository=resolver.resolve("document_repository"),
            document_storage=resolver.resolve("document_storage"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.document_upload_service",
        lifetime=Lifetime.SCOPED,
        owner="doc-team",
    )

    # === OCR Port (Story 2-5) ===
    # 必须在 document_parser 之前注册，以便 ImageParser 可以通过 resolver 获取 OCR 实例
    from src.domain.ports.ocr import OCRPort

    register_port(
        name="ocr",
        version="v1.0.0",
        interface=OCRPort,
        impl="src.infrastructure.document_parsing.rapidocr_adapter.RapidOCRAdapter",
        module="src.infrastructure.document_parsing.rapidocr_adapter",
        lifetime=Lifetime.SINGLETON,
        owner="epic-2",
        tags=("ocr", "rapidocr", "local"),
    )

    # DocumentParser — 文档解析（MIME 路由组合模式）
    from src.domain.ports.document_parser import DocumentParserPort

    register_port(
        name="document_parser",
        version="v1.1.0",
        interface=DocumentParserPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.document_parsing.composite_parser",
            fromlist=["CompositeDocumentParser"],
        ).CompositeDocumentParser(
            parsers={
                "application/pdf": __import__(
                    "src.infrastructure.document_parsing.pdf_parser",
                    fromlist=["PDFParser"],
                ).PDFParser(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": __import__(
                    "src.infrastructure.document_parsing.word_parser",
                    fromlist=["WordParser"],
                ).WordParser(),
                "application/msword": __import__(  # DOC 格式由 WordParser 返回友好拒绝消息
                    "src.infrastructure.document_parsing.word_parser",
                    fromlist=["WordParser"],
                ).WordParser(),
                "text/plain": __import__(
                    "src.infrastructure.document_parsing.text_parser",
                    fromlist=["TextParser"],
                ).TextParser(),
                # --- Story 2-2b 扩展格式 ---
                "application/vnd.openxmlformats-officedocument.presentationml.presentation": __import__(
                    "src.infrastructure.document_parsing.pptx_parser",
                    fromlist=["PptxParser"],
                ).PptxParser(),
                "application/vnd.ms-powerpoint": __import__(  # PPT 格式由 PptxParser 返回友好拒绝消息
                    "src.infrastructure.document_parsing.pptx_parser",
                    fromlist=["PptxParser"],
                ).PptxParser(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": __import__(
                    "src.infrastructure.document_parsing.excel_parser",
                    fromlist=["ExcelParser"],
                ).ExcelParser(),
                "application/vnd.ms-excel": __import__(  # XLS 格式由 ExcelParser 返回友好拒绝消息
                    "src.infrastructure.document_parsing.excel_parser",
                    fromlist=["ExcelParser"],
                ).ExcelParser(),
                "text/csv": __import__(
                    "src.infrastructure.document_parsing.csv_parser",
                    fromlist=["CSVParser"],
                ).CSVParser(),
                "image/jpeg": __import__(
                    "src.infrastructure.document_parsing.image_parser",
                    fromlist=["ImageParser"],
                ).ImageParser(ocr=resolver.resolve("ocr")),
                "image/png": __import__(
                    "src.infrastructure.document_parsing.image_parser",
                    fromlist=["ImageParser"],
                ).ImageParser(ocr=resolver.resolve("ocr")),
                "image/gif": __import__(
                    "src.infrastructure.document_parsing.image_parser",
                    fromlist=["ImageParser"],
                ).ImageParser(ocr=resolver.resolve("ocr")),
                "text/html": __import__(
                    "src.infrastructure.document_parsing.html_parser",
                    fromlist=["HTMLParser"],
                ).HTMLParser(),
                "text/markdown": __import__(
                    "src.infrastructure.document_parsing.markdown_parser",
                    fromlist=["MarkdownParser"],
                ).MarkdownParser(),
                "application/rtf": __import__(
                    "src.infrastructure.document_parsing.rtf_parser",
                    fromlist=["RTFParser"],
                ).RTFParser(),
            },
        ),
        module="src.infrastructure.document_parsing.composite_parser",
        lifetime=Lifetime.SCOPED,
        owner="epic-2",
    )

    # === Layout Detection Ports (Story 2-3) ===
    from src.domain.ports.layout_detector import LayoutDetector
    from src.domain.ports.pdf_page_renderer import PdfPageRendererPort

    register_port(
        name="layout_detector",
        version="v1.0.0",
        interface=LayoutDetector,
        impl=lambda resolver: __import__(
            "src.infrastructure.document_parsing.onnx_layout_detector",
            fromlist=["OnnxLayoutDetector"],
        ).OnnxLayoutDetector(
            model_path=os.getenv(
                "SISYS_LAYOUT_MODEL_PATH",
                os.path.expanduser("~/models/docling-layout-heron.onnx"),
            ),
        ),
        module="src.infrastructure.document_parsing.onnx_layout_detector",
        lifetime=Lifetime.SINGLETON,
        owner="epic-2",
        tags=("layout", "onnx", "document"),
    )

    register_port(
        name="pdf_page_renderer",
        version="v1.0.0",
        interface=PdfPageRendererPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.document_parsing.pdf_page_renderer",
            fromlist=["PdfPageRenderer"],
        ).PdfPageRenderer(),
        module="src.infrastructure.document_parsing.pdf_page_renderer",
        lifetime=Lifetime.SCOPED,
        owner="epic-2",
        tags=("layout", "pdf", "document"),
    )

    # === Table Extraction Ports (Story 2-4) ===
    from src.domain.ports.table_detector import TableDetectorPort
    from src.domain.ports.table_enhancer import TableSemanticEnhancerPort

    register_port(
        name="table_detector",
        version="v1.0.0",
        interface=TableDetectorPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.document_parsing.pdf_table_extractor",
            fromlist=["PdfTableDetector"],
        ).PdfTableDetector(),
        module="src.infrastructure.document_parsing.pdf_table_extractor",
        lifetime=Lifetime.SCOPED,
        owner="epic-2",
        tags=("table", "pdf", "document"),
    )

    register_port(
        name="table_enhancer",
        version="v1.0.0",
        interface=TableSemanticEnhancerPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.document_parsing.table_semantic_extractor",
            fromlist=["TableSemanticExtractor"],
        ).TableSemanticExtractor(),
        module="src.infrastructure.document_parsing.table_semantic_extractor",
        lifetime=Lifetime.SCOPED,
        owner="epic-2",
        tags=("table", "semantic", "document"),
    )

    # DocumentParsingService — 应用层文档解析编排
    # 可选端口通过 resolver.resolve_optional() 解析，依赖缺失时自动降级为 None
    from src.application.services.document_parsing_service import DocumentParsingService

    register_port(
        name="document_parsing_service",
        version="v1.3.0",
        interface=DocumentParsingService,
        impl=lambda resolver: DocumentParsingService(
            document_repository=resolver.resolve("document_repository"),
            document_storage=resolver.resolve("document_storage"),
            event_publisher=resolver.resolve("event_publisher"),
            document_parser=resolver.resolve("document_parser"),
            redis_client=resolver.resolve("redis_client"),
            layout_detector=resolver.resolve_optional(
                "layout_detector",
                fallback_on=(FileNotFoundError, ImportError, RuntimeError, OSError),
            ),
            pdf_page_renderer=resolver.resolve_optional(
                "pdf_page_renderer",
                fallback_on=(FileNotFoundError, ImportError, RuntimeError, OSError),
            ),
            table_detector=resolver.resolve_optional(
                "table_detector",
                fallback_on=(FileNotFoundError, ImportError, RuntimeError, OSError),
            ),
            table_enhancer=resolver.resolve_optional(
                "table_enhancer",
                fallback_on=(FileNotFoundError, ImportError, RuntimeError, OSError),
            ),
            ocr=resolver.resolve_optional(
                "ocr",
                fallback_on=(FileNotFoundError, ImportError, RuntimeError, OSError),
            ),
        ),
        module="src.application.services.document_parsing_service",
        lifetime=Lifetime.SCOPED,
        owner="epic-2",
    )

    # DocumentVersionService — 文档版本快照服务
    from src.application.services.document_version_service import DocumentVersionService

    register_port(
        name="document_version_service",
        version="v1.0.0",
        interface=DocumentVersionService,
        impl=lambda resolver: DocumentVersionService(
            document_repository=resolver.resolve("document_repository"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.document_version_service",
        lifetime=Lifetime.SCOPED,
        owner="epic-2",
    )

    # DocumentVersionHandler — 事件驱动自动触发版本快照
    from src.application.event_handlers.document_version_handler import DocumentVersionHandler

    register_port(
        name="document_version_handler",
        version="v1.0.0",
        interface=DocumentVersionHandler,
        impl=lambda resolver: DocumentVersionHandler(
            document_version_service=resolver.resolve("document_version_service"),
            event_listener=resolver.resolve("event_listener"),
        ),
        module="src.application.event_handlers.document_version_handler",
        lifetime=Lifetime.SINGLETON,
        owner="epic-2",
    )

    # SemanticChunkerPort — 语义分块器端口
    from src.domain.ports.semantic_chunker import SemanticChunkerPort

    register_port(
        name="semantic_chunker",
        version="v1.1.0",
        interface=SemanticChunkerPort,
        impl="src.infrastructure.document_parsing.semantic_chunker_impl.SemanticChunkerImpl",
        module="src.infrastructure.document_parsing.semantic_chunker_impl",
        lifetime=Lifetime.SINGLETON,
        owner="epic-2",
    )

    # SemanticChunkingService — 语义分块编排服务
    from src.application.services.semantic_chunking_service import SemanticChunkingService

    register_port(
        name="semantic_chunking_service",
        version="v1.0.0",
        interface=SemanticChunkingService,
        impl=lambda resolver: SemanticChunkingService(
            document_repository=resolver.resolve("document_repository"),
            semantic_chunker=resolver.resolve("semantic_chunker"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.semantic_chunking_service",
        lifetime=Lifetime.SCOPED,
        owner="epic-2",
    )

    # SemanticChunkingHandler — 事件驱动自动触发语义分块
    from src.application.event_handlers.semantic_chunking_handler import SemanticChunkingHandler

    register_port(
        name="semantic_chunking_handler",
        version="v1.0.0",
        interface=SemanticChunkingHandler,
        impl=lambda resolver: SemanticChunkingHandler(
            semantic_chunking_service=resolver.resolve("semantic_chunking_service"),
            event_listener=resolver.resolve("event_listener"),
        ),
        module="src.application.event_handlers.semantic_chunking_handler",
        lifetime=Lifetime.SINGLETON,
        owner="epic-2",
    )

    # ChunkedUploadManager — 分片上传状态管理
    from src.infrastructure.storage.redis.chunked_upload_manager import ChunkedUploadManager

    register_port(
        name="chunked_upload_manager",
        version="v1.0.0",
        interface=ChunkedUploadManager,
        impl=lambda resolver: ChunkedUploadManager(
            cache=resolver.resolve("redis_adapter"),
        ),
        module="src.infrastructure.storage.redis.chunked_upload_manager",
        lifetime=Lifetime.SCOPED,
        owner="doc-team",
    )

    register_port(
        name="memory_graph_storage",
        version="v1.0.0",
        interface=MemoryGraphPort,
        impl="src.infrastructure.storage.neo4j.neo4j_memory_graph_storage.Neo4jMemoryGraphStorage",
        module="src.infrastructure.storage.neo4j.neo4j_memory_graph_storage",
        lifetime=Lifetime.SCOPED,
        owner="storage-team",
    )

    # UnifiedStorageGateway — 六层存储统一入口
    register_port(
        name="unified_storage",
        version="v1.0.0",
        interface=UnifiedStoragePort,
        impl=lambda resolver: UnifiedStorageGateway(
            l0_storage=resolver.resolve("l0_storage"),
            memory_cache=resolver.resolve("memory_cache"),
            l2_metadata=resolver.resolve("memory_metadata"),
            l2_history=resolver.resolve("memory_change_history"),
            l2_group_member=resolver.resolve("memory_group_member"),
            l3_vector=resolver.resolve("memory_vector_storage"),
            l4_object=resolver.resolve("document_storage"),
            l5_graph=resolver.resolve("memory_graph_storage"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.unified_storage_gateway",
        lifetime=Lifetime.SCOPED,
        owner="platform",
        tags=("storage", "gateway", "application", "unified"),
    )

    # Workflow Engine — Prefect 工作流引擎适配器
    from src.domain.ports.workflow_engine import WorkflowEnginePort
    from src.infrastructure.config.prefect import PrefectConfig

    register_port(
        name="workflow_engine",
        version="v1.0.0",
        interface=WorkflowEnginePort,
        # 惰性 import（bootstrap 冷启动优化——prefect 宽树 ~2.2s；crawler 端口
        # __import__ 同款先例：首次 resolve 时才拉入，探针/注册态断言零影响）
        impl=lambda resolver: __import__(
            "src.infrastructure.workflow.prefect_engine",
            fromlist=["PrefectEngine"],
        ).PrefectEngine(
            PrefectConfig.from_env(),
            resolver.resolve("event_publisher"),
        ),
        module="src.infrastructure.workflow.prefect_engine",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("workflow", "prefect"),
    )

    # Agent Engine — LangGraph Agent 编排引擎适配器
    from src.domain.ports.agent_engine import AgentEnginePort
    from src.infrastructure.config.langgraph import LangGraphConfig

    register_port(
        name="agent_engine",
        version="v1.1.0",
        interface=AgentEnginePort,
        # Story 5-3：lambda 注入 workflow_service（六阶段图真跑的硬前置——
        # 不注入则 SingleAgentWorkflow 分派抛 ValidationError；惰性 resolve
        # 不要求注册顺序）。
        # Story 6-1：尾部增 blm_planning_service 注入（SpBlmGraph 分派前置——
        # 同款硬前置语义；version v1.0.0→v1.1.0 增量注入位）
        # 惰性 import（bootstrap 冷启动优化——langgraph ~0.25s；crawler __import__ 先例）
        impl=lambda resolver: __import__(
            "src.infrastructure.agent_orch.langgraph_engine",
            fromlist=["LangGraphEngine"],
        ).LangGraphEngine(
            LangGraphConfig.from_env(),
            resolver.resolve("event_publisher"),
            workflow_service=resolver.resolve("agent_workflow_service"),
            blm_planning_service=resolver.resolve("blm_planning_service"),
        ),
        module="src.infrastructure.agent_orch.langgraph_engine",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "langgraph"),
    )

    # BlmPlanningService — BLM 前两阶段规划服务（Story 6-1）
    from src.application.ports.blm_planning import BlmPlanningServicePort
    from src.application.services.blm_planning_service import BlmPlanningService

    register_port(
        name="blm_planning_service",
        version="v1.1.0",
        interface=BlmPlanningServicePort,
        # Story 6-4：尾部增 chain_archive_service 注入（思维链挂接；version
        # v1.0.0→v1.1.0——agent_engine :1555-1574 同款单行版本变更先例）
        impl=lambda resolver: BlmPlanningService(
            llm_client=resolver.resolve("llm_client"),
            tool_execution_service=resolver.resolve("tool_execution_service"),
            tool_registry_service=resolver.resolve("tool_registry_service"),
            isolation_guard=resolver.resolve("isolation_guard_service"),
            hybrid_search=resolver.resolve("hybrid_search_service"),
            search_collection=os.getenv("BLM_SEARCH_COLLECTION", "documents"),
            event_publisher=resolver.resolve("event_publisher"),
            snapshot_repository=resolver.resolve("snapshot_repository"),
            chain_archive_service=resolver.resolve("chain_of_thought_archive_service"),
        ),
        module="src.application.services.blm_planning_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("blm", "planning", "sp"),
    )

    # OrchestrationService — 应用层编排服务（service 注册，非 port）
    from src.application.services.orchestration_service import OrchestrationService

    register_port(
        name="orchestration_service",
        version="v1.0.0",
        interface=OrchestrationService,
        impl=lambda resolver: OrchestrationService(
            resolver.resolve("workflow_engine"),
            resolver.resolve("agent_engine"),
        ),
        module="src.application.services.orchestration_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("orchestration", "application", "service"),
    )

    # === UDMR (Unified Dynamic Model Routing) ===
    from src.application.event_handlers.cost_metrics_handler import CostMetricsListener
    from src.domain.ports.health_check import HealthCheckPort
    from src.domain.ports.routing_decision_log_repository import (
        RoutingDecisionLogRepository,
    )
    from src.domain.ports.token_estimator import TokenEstimatorPort
    from src.domain.ports.udmr_policy import UdmrPolicyPort
    from src.domain.services.cost_calculator import CostCalculator
    from src.domain.services.udmr_service import UDMRService
    from src.infrastructure.config.udmr import UDMRConfig, build_cost_calculator
    from src.infrastructure.monitoring.static_token_estimator import StaticTokenEstimator
    from src.infrastructure.routing.udmr_policy import StaticUdmrPolicy

    # UDMR Policy — 静态路由策略
    register_port(
        name="udmr_policy",
        version="v1.0.0",
        interface=UdmrPolicyPort,
        impl=lambda resolver: StaticUdmrPolicy(
            cloud_configs=UDMRConfig.from_env().cloud_configs,
            local_model=UDMRConfig.from_env().local_model,
            local_first=UDMRConfig.from_env().local_first,
        ),
        module="src.infrastructure.routing.udmr_policy",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
        tags=("udmr", "routing", "policy"),
    )

    # CloudHealthChecker — 云端健康检查
    register_port(
        name="cloud_health_checker",
        version="v1.0.0",
        interface=HealthCheckPort,
        # 惰性 import（bootstrap 冷启动优化——litellm 宽树 ~1.8s+出网方差；与
        # llm_client 端口成对下沉——任一 eager 都会拉入 litellm；crawler 先例）
        impl=lambda resolver: __import__(
            "src.infrastructure.external_services.llm.cloud_health_checker",
            fromlist=["CloudHealthChecker"],
        ).CloudHealthChecker(
            cloud_configs=UDMRConfig.from_env().cloud_configs,
            timeout=UDMRConfig.from_env().llm_timeout,
            cache_ttl=UDMRConfig.from_env().healthcheck_interval,
        ),
        module="src.infrastructure.external_services.llm.cloud_health_checker",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
        tags=("udmr", "health-check"),
    )

    # UDMRService — 三层决策服务
    register_port(
        name="udmr_service",
        version="v1.0.0",
        interface=UDMRService,
        impl=lambda resolver: UDMRService(
            compliance_gateway=resolver.resolve("compliance_gateway"),
            policy=resolver.resolve("udmr_policy"),
            health_checker=resolver.resolve("cloud_health_checker"),
            log_repo=resolver.resolve("routing_decision_log_repository"),
            publisher=resolver.resolve("event_publisher"),
            local_first=UDMRConfig.from_env().local_first,
            local_model=UDMRConfig.from_env().local_model,
            llm_timeout=UDMRConfig.from_env().llm_timeout,
            token_estimator=resolver.resolve("token_estimator"),
            cost_calculator=resolver.resolve("cost_calculator"),
        ),
        module="src.domain.services.udmr_service",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
        tags=("udmr", "service", "domain"),
    )

    # UDMRHandler — 事件处理器
    register_port(
        name="udmr_handler",
        version="v1.0.0",
        interface=UDMRHandler,
        impl=lambda resolver: UDMRHandler(
            udmr_service=resolver.resolve("udmr_service"),
            event_bus=resolver.resolve("event_publisher"),
            enabled=UDMRConfig.from_env().enabled,
        ),
        module="src.application.event_handlers.udmr_handler",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
        tags=("udmr", "handler", "application"),
    )

    # === Cost Metrics (Story 1.19) ===

    # TokenEstimatorPort — 静态 Token 估算器
    register_port(
        name="token_estimator",
        version="v1.0.0",
        interface=TokenEstimatorPort,
        impl=lambda resolver: StaticTokenEstimator(),
        module="src.infrastructure.monitoring.static_token_estimator",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
        tags=("udmr", "cost", "infrastructure"),
    )

    # CostCalculator — 成本计算领域服务（工厂函数已迁移至 infrastructure/config/cost.py）
    register_port(
        name="cost_calculator",
        version="v1.0.0",
        interface=CostCalculator,
        impl=lambda resolver: build_cost_calculator(),
        module="src.domain.services.cost_calculator",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
        tags=("udmr", "cost", "domain"),
    )

    # CostMetricsListener — 成本度量事件处理器
    register_port(
        name="cost_metrics_handler",
        version="v1.0.0",
        interface=CostMetricsListener,
        impl=lambda resolver: CostMetricsListener(
            token_estimator=resolver.resolve("token_estimator"),
            cost_calculator=resolver.resolve("cost_calculator"),
            log_repo=resolver.resolve("routing_decision_log_repository"),
            metrics=resolver.resolve("metrics"),
            event_bus=resolver.resolve("event_subscriber"),
        ),
        module="src.application.event_handlers.cost_metrics_handler",
        lifetime=Lifetime.SINGLETON,
        owner="routing-team",
        tags=("udmr", "cost", "handler", "application"),
    )

    # === Search Ports (Epic 3) ===
    from src.application.services.dense_search_service import DenseSemanticSearchService
    from src.domain.ports.crawler_client import CrawlerClientPort
    from src.domain.ports.embedding_service import EmbeddingServicePort
    from src.infrastructure.config.embedding import EmbeddingConfig
    from src.infrastructure.external_services.embedding.embedding_api_client import (
        EmbeddingAPIClient,
    )

    register_port(
        name="embedding_service",
        version="v1.1.0",
        interface=EmbeddingServicePort,
        impl=lambda resolver: EmbeddingAPIClient(EmbeddingConfig.from_env()),
        module="src.infrastructure.external_services.embedding.embedding_api_client",
        lifetime=Lifetime.SINGLETON,
        owner="search-team",
        tags=("embedding", "search"),
    )

    register_port(
        name="dense_search_service",
        version="v1.0.0",
        interface=DenseSemanticSearchService,
        impl=lambda resolver: DenseSemanticSearchService(
            embedding_service=resolver.resolve("embedding_service"),
            vector_storage=resolver.resolve("l3_vector"),
        ),
        module="src.application.services.dense_search_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "dense"),
    )

    # === Story 3-1b: Sparse Search + Hybrid Search Ports ===
    from src.application.services.hybrid_search_service import HybridSearchService
    from src.application.services.sparse_search_service import Bm25SparseSearchService
    from src.domain.services.rrf_fusion import fuse

    register_port(
        name="sparse_search_service",
        version="v1.0.0",
        interface=Bm25SparseSearchService,
        impl=lambda resolver: Bm25SparseSearchService(
            embedding_service=resolver.resolve("embedding_service"),
            vector_storage=resolver.resolve("l3_vector"),
        ),
        module="src.application.services.sparse_search_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "sparse", "bm25"),
    )

    # === Story 3-4: Graph Search + Reranker + 升级 HybridSearchService ===
    from src.application.services.graph_search_service import GraphSearchService
    from src.domain.ports.reranker import RerankerPort
    from src.infrastructure.external_services.reranker import LiteLLMRerankerClient
    from src.infrastructure.external_services.reranker.config import RerankerConfig

    # 注册 GraphSearchService（第三路检索，仅注入 L5GraphPort）
    register_port(
        name="graph_search_service",
        version="v1.0.0",
        interface=GraphSearchService,
        impl=lambda resolver: GraphSearchService(
            l5_graph=resolver.resolve("l5_graph"),
        ),
        module="src.application.services.graph_search_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "graph", "neo4j"),
    )

    # 注册重排序器（LiteLLMRerankerClient 实现 RerankerPort，注入 RerankerConfig）
    reranker_enabled = os.getenv("RERANKER_ENABLED", "true").lower() == "true"
    if reranker_enabled:
        register_port(
            name="reranker",
            version="v1.0.0",
            interface=RerankerPort,
            impl=lambda resolver: LiteLLMRerankerClient(
                config=RerankerConfig.from_env(),
            ),
            module="src.infrastructure.external_services.reranker.litellm_reranker_client",
            lifetime=Lifetime.SCOPED,
            owner="search-team",
            tags=("reranker", "colbert", "search"),
        )

    # 升级 HybridSearchService 注册（三路注入 + 可配置权重 + 重排序）
    # v1.0.0 → v1.1.0：先 unregister 旧端口再 register
    # unregister 对不存在的名字是静默 no-op，无需异常防护
    register_port(
        name="hybrid_search_service",
        version="v1.1.0",
        interface=HybridSearchService,
        impl=lambda resolver: HybridSearchService(
            dense_search=resolver.resolve("dense_search_service"),
            sparse_search=resolver.resolve("sparse_search_service"),
            fuse=fuse,
            graph_search=resolver.resolve("graph_search_service"),
            weights=[1.0, 1.0, 0.5],
            reranker=resolver.resolve_optional("reranker"),
            # Story 7-4：检索耗时打点（接口面未变的可选构造参数——端口版本与生命周期不动）
            latency=resolver.resolve("latency_metrics"),
        ),
        module="src.application.services.hybrid_search_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "hybrid", "rrf", "three-way"),
        compatibility=("v1.0.0",),
    )

    # === Story 3-9: Semantic Cache ===
    # CacheMetricsPort — 应用层缓存指标端口（EventMetricsCollector 作为实现注入）
    from src.application.ports.cache_metrics_port import CacheMetricsPort
    from src.infrastructure.monitoring.event_metrics import EventMetricsCollector

    register_port(
        name="cache_metrics",
        version="v1.0.0",
        interface=CacheMetricsPort,
        impl=lambda resolver: EventMetricsCollector(),
        module="src.infrastructure.monitoring.event_metrics",
        lifetime=Lifetime.SINGLETON,
        owner="cache-team",
        tags=("cache", "metrics", "search"),
    )

    # SemanticCacheMiddleware — 语义缓存中间件（包装 HybridSearchService）
    from src.application.services.semantic_cache_middleware import SemanticCacheMiddleware

    register_port(
        name="semantic_cache_middleware",
        version="v1.0.0",
        interface=SemanticCacheMiddleware,
        impl=lambda resolver: SemanticCacheMiddleware(
            search_service=resolver.resolve("hybrid_search_service"),
            cache=resolver.resolve("semantic_cache"),
            embedding_service=resolver.resolve("embedding_service"),
            metrics=resolver.resolve("cache_metrics"),
        ),
        module="src.application.services.semantic_cache_middleware",
        lifetime=Lifetime.SCOPED,
        owner="cache-team",
        tags=("cache", "semantic", "middleware", "search"),
    )

    # CacheInvalidationHandler — 缓存失效事件监听器（订阅 DocumentProcessed）
    from src.infrastructure.messaging.event_handlers.cache_invalidation_handler import (
        CacheInvalidationHandler,
    )

    register_port(
        name="cache_invalidation_handler",
        version="v1.0.0",
        interface=CacheInvalidationHandler,
        impl=lambda resolver: CacheInvalidationHandler(
            cache=resolver.resolve("semantic_cache"),
            event_listener=resolver.resolve("event_listener"),
        ),
        module="src.infrastructure.messaging.event_handlers.cache_invalidation_handler",
        lifetime=Lifetime.SINGLETON,
        owner="cache-team",
        tags=("cache", "invalidation", "handler", "messaging"),
    )

    # === Story 3-5: Layered Retrieval (L1-L4) Port ===
    from src.application.services.layered_retrieval_service import LayeredRetrievalService
    from src.domain.ports.layered_retrieval import LayeredRetrievalPort

    register_port(
        name="layered_retrieval_service",
        version="v1.0.0",
        interface=LayeredRetrievalPort,
        impl=lambda resolver: LayeredRetrievalService(
            hybrid_search=resolver.resolve("hybrid_search_service"),
            l3_vector=resolver.resolve("l3_vector"),
            embedding_service=resolver.resolve("embedding_service"),
            # Story 7-4：检索耗时打点（接口面未变的可选构造参数——端口版本与生命周期不动）
            latency=resolver.resolve("latency_metrics"),
        ),
        module="src.application.services.layered_retrieval_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "layered", "l1-l4"),
    )

    # === Story 3-6: Summary Generation Port ===
    from src.application.services.summary_generation_service import SummaryGenerationService
    from src.domain.ports.summary_generation import SummaryGenerationPort

    register_port(
        name="summary_generation_service",
        version="v1.1.0",
        interface=SummaryGenerationPort,
        impl=lambda resolver: SummaryGenerationService(
            llm_client=resolver.resolve("llm_client"),
            layered_retrieval=resolver.resolve("layered_retrieval_service"),
            embedding_service=resolver.resolve("embedding_service"),
            l3_vector=resolver.resolve("l3_vector"),
            relevance_evaluation_service=resolver.resolve_optional("relevance_evaluation_service"),
            archive_repo=resolver.resolve_optional("archive_repository"),
        ),
        module="src.application.services.summary_generation_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "summary", "generation"),
        compatibility=("v1.0.0",),
    )

    # === Story 3-7: Relevance Evaluation Port ===
    from src.application.services.relevance_evaluation_service import RelevanceEvaluationService
    from src.domain.ports.relevance_evaluation import RelevanceEvaluationPort

    register_port(
        name="relevance_evaluation_service",
        version="v1.0.0",
        interface=RelevanceEvaluationPort,
        impl=lambda resolver: RelevanceEvaluationService(
            llm_client=resolver.resolve("llm_client"),
        ),
        module="src.application.services.relevance_evaluation_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "relevance", "evaluation"),
    )

    # ChunkIndexingHandler — 分块向量索引（Story 3.5 分层检索依赖）
    from src.application.event_handlers.chunk_indexing_handler import ChunkIndexingHandler

    register_port(
        name="chunk_indexing_handler",
        version="v1.0.0",
        interface=ChunkIndexingHandler,
        impl=lambda resolver: ChunkIndexingHandler(
            embedding_service=resolver.resolve("embedding_service"),
            l3_vector=resolver.resolve("l3_vector"),
            document_repository=resolver.resolve("document_repository"),
            event_listener=resolver.resolve("event_listener"),
        ),
        module="src.application.event_handlers.chunk_indexing_handler",
        lifetime=Lifetime.SINGLETON,
        owner="search-team",
        tags=("search", "layered", "indexing"),
    )

    # === Story 3-8: Traceability (High-Fidelity Bounding Box) Port ===
    from src.application.services.traceability_service import TraceabilityService
    from src.domain.ports.traceability import TraceabilityPort

    register_port(
        name="traceability_service",
        version="v1.0.0",
        interface=TraceabilityPort,
        impl=lambda resolver: TraceabilityService(
            retrieval_port=resolver.resolve("layered_retrieval_service"),
        ),
        module="src.application.services.traceability_service",
        lifetime=Lifetime.SCOPED,
        owner="search-team",
        tags=("search", "traceability", "bounding-box"),
    )

    # === Story 6-7: Traceability Tree（溯源树四层聚合查询——纯读侧零事件）===
    # SINGLETON 捕获 SCOPED 三依赖声明（DR1-18）：CLI 一次性进程 + 测试双清下无
    # 故障面（6-6 checkpoint_service 同款先例已跑通）；未来 7-2 长驻 REST 面改
    # SCOPED（3-8 traceability_service 同构）——触发器注记。
    from src.application.ports.traceability_tree import TraceabilityTreePort
    from src.application.services.agent_workflow_context import MVP_TENANT_ID
    from src.application.services.traceability_tree_service import TraceabilityTreeService

    register_port(
        name="traceability_tree_service",
        version="v1.0.0",
        interface=TraceabilityTreePort,
        impl=lambda resolver: TraceabilityTreeService(
            strategic_archive_service=resolver.resolve("strategic_archive_service"),
            l3_vector=resolver.resolve("l3_vector"),
            # cast 契约面收窄注记：包装对象仅承载 find 会话语境（6-5b pdf 注册
            # 同款形态——document_repository 严格 ContextVar 会话，CLI/后台读
            # 场景需显式会话；_SessionScopedDocumentRepository 定义于本函数下方，
            # lambda 闭包 late binding 于 resolve 时可见）
            document_repository=cast(
                "DocumentRepositoryPort",
                _SessionScopedDocumentRepository(
                    resolver.resolve("document_repository"),
                    resolver.resolve("session_factory"),
                ),
            ),
            search_collection=os.getenv("BLM_SEARCH_COLLECTION", "documents"),
            tenant_id=str(MVP_TENANT_ID),
        ),
        module="src.application.services.traceability_tree_service",
        # Story 7-2（AC-7 R1 重设计）：SINGLETON→SCOPED 迁移——捕获主体兑现触发器
        # 注记（SINGLETON 捕获 strategic_archive_service/document_repository 等 SCOPED
        # 依赖）；机制诚实注记：clear_scoped 生产未接线（resolver.py :253）下
        # SCOPED≡SINGLETON 行为等价——本迁移为生命周期声明语义正确化（未来接线
        # 自动生效），真实 per-request 隔离归 clear_scoped 接线专项（7-2-DF8/OD-15）
        lifetime=Lifetime.SCOPED,
        owner="platform",
        tags=("traceability", "tree", "application"),
    )

    from src.application.use_cases.get_traceability_tree import GetTraceabilityTreeUseCase

    register_port(
        name="traceability_tree_use_case",
        version="v1.0.0",
        interface=GetTraceabilityTreeUseCase,
        impl=lambda resolver: GetTraceabilityTreeUseCase(
            tree_service=resolver.resolve("traceability_tree_service"),
        ),
        module="src.application.use_cases.get_traceability_tree",
        # Story 7-2（AC-7 R1 重设计）：SINGLETON→SCOPED 迁移——消费面与捕获主体
        # （traceability_tree_service）双对象一并兑现（仅迁 use_case 不解决捕获）
        lifetime=Lifetime.SCOPED,
        owner="platform",
        tags=("traceability", "use_case", "application"),
    )

    # === Story 6-8: Executive View（高管简化视图四段聚合——纯读侧零事件）===
    # SINGLETON 捕获 SCOPED 三依赖声明（OD-11）：snapshot_repository/report_repository/
    # audit_repo 三 SCOPED + checkpoint_service 一 SINGLETON 的混态捕获——CLI 一次性
    # 进程 + 测试双清下无故障面（6-6/6-7 双先例已跑通）；未来 7-2 长驻 REST 面改
    # SCOPED 触发器注记。get_latest_by_plan 经 report_repository 既有注册名消费
    # （首消费方激活——零新仓储成员，OD-11/OD-12）。
    from src.application.ports.executive_view import ExecutiveViewPort
    from src.application.services.executive_view_service import ExecutiveViewService

    register_port(
        name="executive_view_service",
        version="v1.0.0",
        interface=ExecutiveViewPort,
        impl=lambda resolver: ExecutiveViewService(
            snapshot_repository=resolver.resolve("snapshot_repository"),
            checkpoint_service=resolver.resolve("checkpoint_service"),
            report_repository=resolver.resolve("report_repository"),
            audit_repository=resolver.resolve("audit_repo"),
        ),
        module="src.application.services.executive_view_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("executive", "view", "application"),
    )

    from src.application.use_cases.get_executive_view import GetExecutiveViewUseCase

    register_port(
        name="executive_view_use_case",
        version="v1.0.0",
        interface=GetExecutiveViewUseCase,
        impl=lambda resolver: GetExecutiveViewUseCase(
            view_service=resolver.resolve("executive_view_service"),
        ),
        module="src.application.use_cases.get_executive_view",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("executive", "use_case", "application"),
    )

    # === Story 6-9: Analyst View（分析师视图三段聚合——纯读侧零事件）===
    # SINGLETON 捕获 SCOPED 三依赖声明（OD-11）：skill_selector（SINGLETON）+
    # snapshot_repository（SCOPED）+ traceability_tree_service（SINGLETON）的
    # 两单一 SCOPED 混态捕获——CLI 一次性进程 + 测试双清下无故障面（6-8 OD-11
    # 同款注记先例）；未来 7-2 长驻 REST 面改 SCOPED 触发器注记。三依赖全既有
    # 注册名消费（零新仓储成员/零 infra 面——OD-12 纯三零）。
    from src.application.ports.analyst_view import AnalystViewPort
    from src.application.services.analyst_view_service import AnalystViewService

    register_port(
        name="analyst_view_service",
        version="v1.0.0",
        interface=AnalystViewPort,
        impl=lambda resolver: AnalystViewService(
            skill_selector=resolver.resolve("skill_selector"),
            snapshot_repository=resolver.resolve("snapshot_repository"),
            traceability_tree_service=resolver.resolve("traceability_tree_service"),
        ),
        module="src.application.services.analyst_view_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("analyst", "view", "application"),
    )

    from src.application.use_cases.get_analyst_view import GetAnalystViewUseCase

    register_port(
        name="analyst_view_use_case",
        version="v1.0.0",
        interface=GetAnalystViewUseCase,
        impl=lambda resolver: GetAnalystViewUseCase(
            view_service=resolver.resolve("analyst_view_service"),
        ),
        module="src.application.use_cases.get_analyst_view",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("analyst", "use_case", "application"),
    )

    # === Story 6-10: Consultant View（顾问视图三段聚合——纯读侧零事件）===
    # SINGLETON 捕获两 SCOPED 依赖声明（OD-10）：archive_repository（SCOPED v1.1.0）+
    # report_repository（SCOPED v1.0.0）的两 SCOPED 无混态最简捕获（6-8 三 SCOPED+
    # 一 SINGLETON/6-9 两 SINGLETON+一 SCOPED 后的最简形态）——CLI 一次性进程 +
    # 测试双清下无故障面（三连注记先例）；未来 7-2 长驻 REST 面改 SCOPED 触发器注记。
    # Story 6-11 v1.1.0：增第三依赖 brand_template_repository（SCOPED v1.0.0）——
    # 三 SCOPED 捕获+1 注记；品牌段读配置面激活（对接锚兑现），use_case 维持 v1.0.0。
    from src.application.ports.consultant_view import ConsultantViewPort
    from src.application.services.consultant_view_service import ConsultantViewService

    register_port(
        name="consultant_view_service",
        version="v1.1.0",
        interface=ConsultantViewPort,
        impl=lambda resolver: ConsultantViewService(
            archive_repository=resolver.resolve("archive_repository"),
            report_repository=resolver.resolve("report_repository"),
            brand_template_repository=resolver.resolve("brand_template_repository"),
        ),
        module="src.application.services.consultant_view_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("consultant", "view", "application"),
        compatibility=("v1.0.0",),
    )

    from src.application.use_cases.get_consultant_view import GetConsultantViewUseCase

    register_port(
        name="consultant_view_use_case",
        version="v1.0.0",
        interface=GetConsultantViewUseCase,
        impl=lambda resolver: GetConsultantViewUseCase(
            view_service=resolver.resolve("consultant_view_service"),
        ),
        module="src.application.use_cases.get_consultant_view",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("consultant", "use_case", "application"),
    )

    # === ArchiveValidityHandler — 档案有效期事件处理器（Story 3.11/3.12）===
    from src.application.event_handlers.archive_handlers import ArchiveValidityHandler

    register_port(
        name="archive_validity_handler",
        version="v1.1.0",
        interface=ArchiveValidityHandler,
        impl=lambda resolver: ArchiveValidityHandler(
            event_listener=resolver.resolve("event_listener"),
            l3_vector=resolver.resolve_optional("l3_vector"),
            l5_graph=resolver.resolve_optional("l5_graph"),
        ),
        module="src.application.event_handlers.archive_handlers",
        lifetime=Lifetime.SINGLETON,
        owner="foundation-team",
        tags=("archive", "validity", "event"),
    )

    # === Crawler Ports ===
    register_port(
        name="crawler_client",
        version="v1.0.0",
        interface=CrawlerClientPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.crawler.http_crawler_client",
            fromlist=["HttpCrawlerClient"],
        ).HttpCrawlerClient(
            base_url=os.getenv("CRAWLER_SERVICE_URL", "http://localhost:8900"),
        ),
        module="src.infrastructure.crawler.http_crawler_client",
        lifetime=Lifetime.SINGLETON,
        owner="crawler-team",
        tags=("crawler", "client"),
    )

    # === LLM Client Port ===
    from src.domain.ports.llm_client import LLMClientPort
    from src.infrastructure.config.llm import build_default_llm_config

    register_port(
        name="llm_client",
        version="v1.1.0",  # 升级: UDMR SSOT 接线（审计修复 F1——UDMR 云端配置优先）
        interface=LLMClientPort,
        # 惰性 import（bootstrap 冷启动优化——直模块绕过 llm/__init__ 聚合；
        # 与 cloud_health_checker 成对下沉；crawler __import__ 同款先例）
        impl=lambda resolver: __import__(
            "src.infrastructure.external_services.llm.litellm_llm_client",
            fromlist=["LitellmLLMClient"],
        ).LitellmLLMClient(
            build_default_llm_config(),
            # Story 7-4：真实用量捕获（接口面未变的可选构造参数——端口版本与生命周期不动）
            usage_recorder=resolver.resolve("llm_usage_recorder"),
        ),
        module="src.infrastructure.external_services.llm.litellm_llm_client",
        lifetime=Lifetime.SINGLETON,
        owner="foundation-team",
        tags=("llm", "client", "infrastructure"),
    )

    # === Entity Extraction Ports ===
    from src.application.services.entity_extraction_service import EntityExtractionService
    from src.domain.ports.entity_extraction import (
        EntityArbitratorPort,
        EntityExtractionPort,
    )
    from src.infrastructure.external_services.entity_extraction.conflict_arbitrator import (
        ConflictArbitrator,
    )
    from src.infrastructure.external_services.entity_extraction.llm_extractor import (
        LLMEntityExtractor,
    )
    from src.infrastructure.external_services.entity_extraction.rule_extractor import (
        RuleBasedExtractor,
    )

    # 注册规则基实体抽取器（RuleBasedExtractor 实现 EntityExtractionPort + DictionaryConsumerPort）
    # 生命周期 SINGLETON：确保词典热更新跨请求全局共享（词典消费端）
    register_port(
        name="entity_extraction_rule",
        version="v1.0.0",
        interface=EntityExtractionPort,
        impl=lambda resolver: RuleBasedExtractor(),
        module="src.infrastructure.external_services.entity_extraction.rule_extractor",
        lifetime=Lifetime.SINGLETON,
        owner="foundation-team",
        tags=("entity_extraction", "rule", "nlp", "dictionary_consumer"),
    )

    # 注册 LLM 语义实体抽取器（LLMEntityExtractor 实现 EntityExtractionPort）
    register_port(
        name="entity_extraction_llm",
        version="v1.0.0",
        interface=EntityExtractionPort,
        impl=lambda resolver: LLMEntityExtractor(
            llm_client=resolver.resolve("llm_client"),
        ),
        module="src.infrastructure.external_services.entity_extraction.llm_extractor",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("entity_extraction", "llm"),
    )

    # 注册冲突仲裁器
    register_port(
        name="conflict_arbitrator",
        version="v1.0.0",
        interface=EntityArbitratorPort,
        impl=lambda resolver: ConflictArbitrator(),
        module="src.infrastructure.external_services.entity_extraction.conflict_arbitrator",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("entity_extraction", "arbitrator"),
    )

    # 注册 EntityExtractionService 应用服务（注入所需的端口）
    register_port(
        name="entity_extraction_service",
        version="v1.0.0",
        interface=EntityExtractionService,
        impl=lambda resolver: EntityExtractionService(
            rule_extractor=resolver.resolve("entity_extraction_rule"),
            llm_extractor=resolver.resolve("entity_extraction_llm"),
            l5_graph=resolver.resolve("l5_graph"),
            arbitrator=resolver.resolve("conflict_arbitrator"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.entity_extraction_service",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("entity_extraction", "service"),
    )

    # === Domain Dictionary Ports ===
    from src.application.services.domain_dictionary_service import DomainDictionaryService
    from src.domain.ports.domain_dictionary import (
        DomainDictionaryPort,
    )
    from src.infrastructure.storage.postgresql.repository.domain_dictionary_repository import (
        PostgreSQLDomainDictionaryRepository,
    )

    register_port(
        name="domain_dictionary_repo",
        version="v1.0.0",
        interface=DomainDictionaryPort,
        impl=lambda resolver: PostgreSQLDomainDictionaryRepository(),
        module="src.infrastructure.storage.postgresql.repository.domain_dictionary_repository",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("dictionary", "gateway", "application"),
    )

    # 注册 DomainDictionaryService 应用服务（注入仓储 + 词典消费端 + 事件发布）
    # dictionary_consumer 复用 entity_extraction_rule（RuleBasedExtractor 同时实现
    # EntityExtractionPort 与 DictionaryConsumerPort）
    register_port(
        name="domain_dictionary_service",
        version="v1.0.0",
        interface=DomainDictionaryService,
        impl=lambda resolver: DomainDictionaryService(
            dictionary_repo=resolver.resolve("domain_dictionary_repo"),
            dictionary_consumer=resolver.resolve("entity_extraction_rule"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.domain_dictionary_service",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("dictionary", "service", "application"),
    )

    # === Strategic Archive Ports (Story 3.10) ===
    from src.application.services.strategic_archive_service import StrategicArchiveService
    from src.domain.ports.archive_repository import ArchiveRepositoryPort
    from src.infrastructure.storage.postgresql.repository.archive_repository import (
        PostgreSQLArchiveRepository,
    )

    # 注册档案仓储（PostgreSQLArchiveRepository 实现 ArchiveRepositoryPort）
    # Story 6-4 代码审查 CR1-F1：lambda 注入 session_factory（CLI/后台路径
    # fallback 独立会话——isolation DC-5 / audit R1-DF1 / outbox 家族同款第五成员；
    # version v1.0.0→v1.1.0 单行版本变更）
    register_port(
        name="archive_repository",
        version="v1.1.0",
        interface=ArchiveRepositoryPort,
        impl=lambda resolver: PostgreSQLArchiveRepository(session_factory=resolver.resolve("session_factory")),
        module="src.infrastructure.storage.postgresql.repository.archive_repository",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("archive", "gateway", "application"),
    )

    # 注册 StalenessWeightService 降权服务（Story 3.12 AC-7）
    # SCOPED 生命周期：依赖 archive_repo（SCOPED），避免持有过期引用
    from src.application.services.staleness_weight_service import StalenessWeightService

    register_port(
        name="staleness_weight_service",
        version="v1.0.0",
        interface=StalenessWeightService,
        impl=lambda resolver: StalenessWeightService(
            archive_repo=resolver.resolve_optional("archive_repository"),
        ),
        module="src.application.services.staleness_weight_service",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("archive", "staleness", "weight", "application"),
    )

    # 注册 StrategicArchiveService 应用服务（注入 L2-L5 各层存储 + 事件发布 + 降权服务）
    # L3/L5 使用 resolve_optional 实现优雅降级（依赖缺失时自动降级为 None）
    register_port(
        name="strategic_archive_service",
        version="v1.1.0",
        interface=StrategicArchiveService,
        impl=lambda resolver: StrategicArchiveService(
            archive_repo=resolver.resolve("archive_repository"),
            embedding_service=resolver.resolve("embedding_service"),
            vector_storage=resolver.resolve_optional("l3_vector"),
            object_storage=resolver.resolve_optional("l4_object"),
            graph_storage=resolver.resolve_optional("l5_graph"),
            event_publisher=resolver.resolve("event_publisher"),
            staleness_service=resolver.resolve_optional("staleness_weight_service"),
        ),
        module="src.application.services.strategic_archive_service",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("archive", "service", "application"),
        compatibility=("v1.0.0",),
    )

    # === 检索-压缩循环（系统公理二：压缩前必须持久化）===
    # 实现 PersistentNoteTaker → ContextCompressor → CompressionQualityEvaluator 链路
    # 注册顺序：必须先注册 persistent_note_taker（ContextCompressor 依赖 verify_persisted）
    from src.domain.services.compression_quality_evaluator import CompressionQualityEvaluator
    from src.domain.services.context_compressor import ContextCompressor
    from src.domain.services.persistent_note_taker import PersistentNoteTaker

    register_port(
        name="persistent_note_taker",
        version="v1.0.0",
        interface=PersistentNoteTaker,
        impl=lambda resolver: PersistentNoteTaker(
            entity_extractor=resolver.resolve("entity_extraction_service"),
            audit_service=resolver.resolve_optional("audit_service"),
            l1_cache=resolver.resolve_optional("redis_adapter"),
        ),
        module="src.domain.services.persistent_note_taker",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("retrieval", "compression", "domain"),
    )

    register_port(
        name="compression_quality_evaluator",
        version="v1.0.0",
        interface=CompressionQualityEvaluator,
        impl=lambda resolver: CompressionQualityEvaluator(),
        module="src.domain.services.compression_quality_evaluator",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("retrieval", "compression", "domain"),
    )

    # context_compressor 端口工厂（infrastructure/config/compression.py——LLM 预算构造时取自环境配置，
    # 缺省为领域默认值；组合根零私有函数纪律）
    from src.infrastructure.config.compression import build_context_compressor

    register_port(
        name="context_compressor",
        version="v1.0.0",
        interface=ContextCompressor,
        impl=build_context_compressor,
        module="src.domain.services.context_compressor",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("retrieval", "compression", "domain"),
    )

    # === Story 6-3 — Checkpoint 完整形态快照（五步编排：持久化笔记→压缩→归档→落库→发布）===
    # checkpoint_service：SINGLETON 编排服务注入四 SCOPED 依赖（blm_planning_service
    # :1580-1598 直接先例——单例捕获首次 resolve 的 SCOPED 实例，进程级共享既有形态）；
    # 检索-压缩循环激活：persistent_note_taker/context_compressor 首个生产消费方
    # （deferred-work L132 部分核销——循环主链三组件）；
    # Story 6-6：v1.0.0 → v1.1.0 端口演进（纯新增 list_checkpoints/execute_recovery
    # 两方法组——ContractGate 兼容检查通过路径，OD-4；impl lambda 零变化）
    from src.application.ports.checkpoint import CheckpointServicePort
    from src.application.services.checkpoint_service import CheckpointService
    from src.application.use_cases.checkpoint_approval import ListCheckpointsUseCase
    from src.application.use_cases.create_checkpoint import CreateCheckpointUseCase, RecoverCheckpointUseCase

    register_port(
        name="checkpoint_service",
        version="v1.1.0",
        interface=CheckpointServicePort,
        impl=lambda resolver: CheckpointService(
            note_taker=resolver.resolve("persistent_note_taker"),
            compressor=resolver.resolve("context_compressor"),
            archive_service=resolver.resolve("strategic_archive_service"),
            snapshot_repository=resolver.resolve("snapshot_repository"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.checkpoint_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("checkpoint", "sp", "application"),
    )
    register_port(
        name="checkpoint_use_case",
        version="v1.0.0",
        interface=CreateCheckpointUseCase,
        impl=lambda resolver: CreateCheckpointUseCase(
            checkpoint_service=resolver.resolve("checkpoint_service"),
        ),
        module="src.application.use_cases.create_checkpoint",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("checkpoint", "use_case", "application"),
    )
    register_port(
        name="checkpoint_recovery_use_case",
        version="v1.0.0",
        interface=RecoverCheckpointUseCase,
        impl=lambda resolver: RecoverCheckpointUseCase(
            checkpoint_service=resolver.resolve("checkpoint_service"),
        ),
        module="src.application.use_cases.create_checkpoint",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("checkpoint", "use_case", "application"),
    )
    # Story 6-6：审批面两用例（薄透传+守卫——SINGLETON 无状态，6-3 用例注册形态同构；
    # checkpoint_list_use_case=AC-1 清单面 / checkpoint_recovery_execute_use_case=AC-3 执行面）
    from src.application.use_cases.checkpoint_approval import ExecuteCheckpointRecoveryUseCase

    register_port(
        name="checkpoint_list_use_case",
        version="v1.0.0",
        interface=ListCheckpointsUseCase,
        impl=lambda resolver: ListCheckpointsUseCase(
            checkpoint_service=resolver.resolve("checkpoint_service"),
        ),
        module="src.application.use_cases.checkpoint_approval",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("checkpoint", "use_case", "application"),
    )
    register_port(
        name="checkpoint_recovery_execute_use_case",
        version="v1.0.0",
        interface=ExecuteCheckpointRecoveryUseCase,
        impl=lambda resolver: ExecuteCheckpointRecoveryUseCase(
            checkpoint_service=resolver.resolve("checkpoint_service"),
        ),
        module="src.application.use_cases.checkpoint_approval",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("checkpoint", "use_case", "application"),
    )
    # Story 6-4：思维链归档服务（SINGLETON 编排服务注入 SCOPED 依赖——
    # checkpoint_service/blm_planning_service 双先例同款既有模式）
    from src.application.ports.chain_of_thought_archive import ChainOfThoughtArchiveServicePort
    from src.application.services.chain_of_thought_archive_service import ChainOfThoughtArchiveService
    from src.application.use_cases.get_blm_chain_trace import GetBlmChainTraceUseCase

    register_port(
        name="chain_of_thought_archive_service",
        version="v1.0.0",
        interface=ChainOfThoughtArchiveServicePort,
        impl=lambda resolver: ChainOfThoughtArchiveService(
            archive_service=resolver.resolve("strategic_archive_service"),
            object_storage=resolver.resolve_optional("l4_object"),  # R1-F6 双注入：include_blob 解引用通道
        ),
        module="src.application.services.chain_of_thought_archive_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("chain-of-thought", "blm", "archive", "application"),
    )
    register_port(
        name="blm_chain_trace_use_case",
        version="v1.0.0",
        interface=GetBlmChainTraceUseCase,
        impl=lambda resolver: GetBlmChainTraceUseCase(
            chain_archive_service=resolver.resolve("chain_of_thought_archive_service"),
        ),
        module="src.application.use_cases.get_blm_chain_trace",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("chain-of-thought", "use_case", "application"),
    )

    # === Strategic Toolbox Ports (Story 4.1) ===
    from src.application.ports.tool_registry_service import ToolRegistryServicePort
    from src.domain.ports.tool_repository import ToolRepositoryPort

    # tool_repository 端口工厂（infrastructure/config/tool_catalog.py——构造期播种战略工具目录，
    # 全部入口解析即满额；组合根零私有函数纪律）
    from src.infrastructure.config.tool_catalog import build_tool_repository

    register_port(
        name="tool_repository",
        version="v1.0.0",
        interface=ToolRepositoryPort,
        impl=build_tool_repository,
        module="src.infrastructure.storage.inmemory.tool_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "repository", "inmemory"),
    )

    register_port(
        name="tool_registry_service",
        version="v1.0.0",
        interface=ToolRegistryServicePort,
        impl=lambda resolver: __import__(
            "src.application.services.tool_registry_service",
            fromlist=["ToolRegistryService"],
        ).ToolRegistryService(
            repository=resolver.resolve("tool_repository"),
        ),
        module="src.application.services.tool_registry_service",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "registry", "service"),
    )

    # === Strategic Toolbox Ports (Story 4.1a) ===
    from src.application.ports.skill_loader import SkillLoaderPort
    from src.application.ports.tool_execution_service import ToolExecutionServicePort
    from src.domain.ports.tool_execution_repository import ToolExecutionRepositoryPort

    register_port(
        name="tool_execution_repository",
        version="v1.1.0",  # ← 升级:InMemory → PostgreSQL ORM(SQLAlchemy)
        interface=ToolExecutionRepositoryPort,
        # session_factory 注入（技术债清偿 A 类）：后台路径 save fallback 独立
        # 会话写入——_persist_execution 失败态持久化不再 RuntimeError 丢失
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.tool_execution_repository",
            fromlist=["PostgreSQLToolExecutionRepository"],
        ).PostgreSQLToolExecutionRepository(
            session_factory=resolver.resolve("session_factory"),
        ),
        module="src.infrastructure.storage.postgresql.repository.tool_execution_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "execution", "repository", "postgresql", "sqlalchemy"),
    )

    # === Story 4.6 — 工具版本管理（灰度发布与回滚）===
    register_port(
        name="tool_version_repository",
        version="v1.0.0",
        interface=__import__(
            "src.domain.ports.tool_version_repository",
            fromlist=["ToolVersionRepositoryPort"],
        ).ToolVersionRepositoryPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.tool_version_repository",
            fromlist=["PostgreSQLToolVersionRepository"],
        ).PostgreSQLToolVersionRepository(),
        module="src.infrastructure.storage.postgresql.repository.tool_version_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "version", "repository", "postgresql", "sqlalchemy"),
    )

    # === Story 4.7 — Validation Feedback 闭环（错误案例库 + 演进日志仓储）===
    register_port(
        name="error_case_repository",
        version="v1.0.0",
        interface=__import__(
            "src.domain.ports.error_case_repository",
            fromlist=["ErrorCaseRepositoryPort"],
        ).ErrorCaseRepositoryPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.error_case_repository",
            fromlist=["PostgreSQLErrorCaseRepository"],
        ).PostgreSQLErrorCaseRepository(),
        module="src.infrastructure.storage.postgresql.repository.error_case_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "repository", "feedback"),
    )

    register_port(
        name="evolution_log_repository",
        version="v1.0.0",
        interface=__import__(
            "src.domain.ports.evolution_log_repository",
            fromlist=["EvolutionLogRepositoryPort"],
        ).EvolutionLogRepositoryPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.evolution_log_repository",
            fromlist=["PostgreSQLEvolutionLogRepository"],
        ).PostgreSQLEvolutionLogRepository(),
        module="src.infrastructure.storage.postgresql.repository.evolution_log_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "repository", "feedback"),
    )

    register_port(
        name="tool_version_service",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.tool_version_service",
            fromlist=["ToolVersionServicePort"],
        ).ToolVersionServicePort,
        # 标量注入（分层红线：应用层禁止 import infrastructure——
        # ToolVersionConfig.from_env() 在组合根解析后传 max_retained_versions）
        impl=lambda resolver: __import__(
            "src.application.services.tool_version_service",
            fromlist=["ToolVersionService"],
        ).ToolVersionService(
            repository=resolver.resolve("tool_version_repository"),
            schema_validator=resolver.resolve("schema_validator"),
            tool_registry=resolver.resolve("tool_registry_service"),
            event_publisher=resolver.resolve("event_publisher"),
            max_retained_versions=__import__(
                "src.infrastructure.config.tool_version",
                fromlist=["ToolVersionConfig"],
            )
            .ToolVersionConfig.from_env()
            .max_retained_versions,
        ),
        module="src.application.services.tool_version_service",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "version", "service"),
    )

    # Story 4.1b：Engine 后注入数据源解析器（set_data_source_resolver 模式，
    # __init__ 签名不变以保护 Story 4.4 AC-7.4 BDD 断言）
    # 组装逻辑（重试白名单收窄 + 后注入）归 engine 域模块公开工厂——组合根纯组合边界
    register_port(
        name="tool_execution_engine",
        version="v1.1.0",  # 升级: Story 4.1b 数据源采集后注入（set_data_source_resolver）
        interface=__import__(
            "src.application.ports.tool_execution_engine",
            fromlist=["ToolExecutionEnginePort"],
        ).ToolExecutionEnginePort,
        impl=lambda resolver: __import__(
            "src.application.services.tool_execution_engine",
            fromlist=["build_tool_execution_engine"],
        ).build_tool_execution_engine(resolver),
        module="src.application.services.tool_execution_engine",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "execution", "engine"),
        compatibility=("v1.0.0",),
    )

    register_port(
        name="tool_execution_service",
        version="v1.4.0",  # 升级: VFD 最外层(4.7) + 版本路由(4-6) + Sandbox(4.4) + OutputValidator(4.3)
        interface=ToolExecutionServicePort,
        impl=lambda resolver: __import__(
            "src.application.services.tool_execution_service",
            fromlist=["ToolExecutionService"],
        ).ToolExecutionService(
            registry=resolver.resolve("tool_registry_service"),
            tool_version_service=resolver.resolve("tool_version_service"),
            # Story 4.7 升级：装饰链层叠为 ValidationFeedbackDecorator(最外层) >
            # SandboxSecurityDecorator > ToolOutputValidator > Engine（链构造上提
            # 共享至 application 域模块工厂——R10-3「组合根零私有函数」纪律，
            # build_tool_execution_engine 先例同款；双句柄注入见工厂 docstring；
            # R1-F3 后 engine 句柄为只读——防放大封顶策略经 ContextVar per-task
            # 覆盖传递，engine._retry 零写入、并发安全）
            engine=__import__(
                "src.application.services.validation_feedback_service",
                fromlist=["build_tool_execution_chain"],
            )
            .build_tool_execution_chain(
                resolver,
                max_concurrent_containers=SandboxConfig.from_env().max_concurrent_containers,
            )
            .outer,
        ),
        module="src.application.services.tool_execution_service",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "execution", "service", "decorated", "versioned", "feedback"),
        compatibility=("v1.3.0", "v1.2.0"),  # Story SSOT 表：反馈闭环为新增行为不破坏既有版本
        deprecated=False,
    )

    # === Story 4.7 — Validation Feedback 闭环服务（触发增强重试与不可行标记）===
    register_port(
        name="validation_feedback_service",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.validation_feedback_service",
            fromlist=["ValidationFeedbackServicePort"],
        ).ValidationFeedbackServicePort,
        # 双句柄注入（SSOT 表行为准——R9-14）：engine 引用（防放大封顶策略的
        # replace 派生基线来源——只读，resolver.resolve("tool_execution_engine")
        # SCOPED 同上下文与链内引擎同实例；R1-F3 后封顶经 ContextVar 覆盖传递，
        # 不再写入 engine._retry）+ inner_chain 引用（重执行用完整内层链）；
        # 不注入 RetryPolicy（fix-gen 封顶由服务内自建——防「按值恢复」陷阱）
        impl=lambda resolver: __import__(
            "src.application.services.validation_feedback_service",
            fromlist=["build_validation_feedback_service"],
        ).build_validation_feedback_service(
            resolver,
            max_concurrent_containers=SandboxConfig.from_env().max_concurrent_containers,
        ),
        module="src.application.services.validation_feedback_service",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "feedback", "service"),
    )

    # === 数据源适配器端口（Story 4.1b 引入；4.1f R-REG 收敛——注册表派生） ===
    # 组合根是「组合」边界——「注册哪些数据源」收敛为注册表 SSOT
    # （src/infrastructure/external_services/datasources/registration.py）；
    # 13 个适配器的注册语义（A 组无条件 / B 组 env 门 / C 组凭据文件门 /
    # china_nbs 复用 CrawlerClientPort 特殊工厂）由注册表条目声明式承载，
    # 本文件仅一行调用。契约测试表与架构测试静态表同样从注册表派生——
    # 消除多 SSOT 漂移（4-1f 审查 R1-1「静态表漏改静默」问题的结构根治）。
    from src.infrastructure.external_services.datasources.registration import register_all_data_sources

    register_all_data_sources(register_port)

    # 数据源解析编排服务（R2 组合注入：聚合 data_source_* 适配器 + L1 缓存 + 事件发布）
    # Key 缺失的适配器（uspto/newsapi/tavily/epo-ops/google-patents）未注册
    # → resolve_optional 返回 None → 映射中不含（优雅降级）
    from src.application.ports.data_source_resolver import DataSourceResolverPort
    from src.infrastructure.external_services.datasources.registration import build_adapters_mapping

    register_port(
        name="data_source_resolver",
        version="v1.0.0",
        interface=DataSourceResolverPort,
        impl=lambda resolver: __import__(
            "src.application.services.data_source_resolver",
            fromlist=["DataSourceResolverService"],
        ).DataSourceResolverService(
            adapters=build_adapters_mapping(resolver.resolve_optional),
            cache=resolver.resolve("redis_adapter"),
            event_publisher=resolver.resolve_optional("event_publisher"),
        ),
        module="src.application.services.data_source_resolver",
        lifetime=Lifetime.SINGLETON,
        owner="tool-team",
        tags=("data-source", "resolver", "service"),
    )

    # === Story 4.3 — Tool IO Schema Validation Ports ===
    register_port(
        name="schema_validator",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.schema_validator",
            fromlist=["SchemaValidatorPort"],
        ).SchemaValidatorPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.validation.jsonschema_validator",
            fromlist=["JsonSchemaValidatorImpl"],
        ).JsonSchemaValidatorImpl(),
        module="src.infrastructure.validation.jsonschema_validator",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "schema", "validator"),
        compatibility=("v1.0.0",),
        deprecated=False,
    )

    register_port(
        name="schema_validation_record_repository",
        version="v1.1.0",  # ← 升级:InMemory → PostgreSQL ORM(SQLAlchemy)
        interface=__import__(
            "src.domain.ports.schema_validation_record_repository",
            fromlist=["SchemaValidationRecordRepositoryPort"],
        ).SchemaValidationRecordRepositoryPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.schema_validation_record_repository",
            fromlist=["PostgreSQLSchemaValidationRecordRepository"],
        ).PostgreSQLSchemaValidationRecordRepository(),
        module="src.infrastructure.storage.postgresql.repository.schema_validation_record_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "schema", "repository", "postgresql", "sqlalchemy"),
        compatibility=("v1.0.0",),
        deprecated=False,
    )

    register_port(
        name="skill_loader",
        version="v1.0.0",
        interface=SkillLoaderPort,
        impl=lambda resolver: __import__(
            "src.application.skills.loader",
            fromlist=["InMemorySkillLoader"],
        ).InMemorySkillLoader(),
        module="src.application.skills.loader",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("skills", "loader", "inmemory"),
    )

    # === Strategic Toolbox Ports (Story 4.2 — ToolChain DAG Orchestration) ===
    from src.application.ports.tool_chain_orchestrator import (
        ToolChainOrchestratorProtocol,
    )
    from src.application.ports.tool_chain_service import ToolChainServicePort
    from src.application.use_cases.run_tool_chain import RunToolChainUseCase
    from src.domain.ports.tool_chain_repository import ToolChainRepositoryPort

    register_port(
        name="tool_chain_repository",
        version="v1.1.0",  # ← 升级:InMemory → PostgreSQL ORM(SQLAlchemy)
        interface=ToolChainRepositoryPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.tool_chain_repository",
            fromlist=["PostgreSQLToolChainRepository"],
        ).PostgreSQLToolChainRepository(),
        module="src.infrastructure.storage.postgresql.repository.tool_chain_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "chain", "repository", "postgresql", "sqlalchemy"),
    )

    register_port(
        name="tool_chain_orchestrator",
        version="v1.0.0",
        interface=ToolChainOrchestratorProtocol,
        impl=lambda resolver: __import__(
            "src.application.services.tool_chain_orchestrator",
            fromlist=["ToolChainOrchestrator"],
        ).ToolChainOrchestrator(
            tool_execution_service=resolver.resolve("tool_execution_service"),
            tool_registry_service=resolver.resolve("tool_registry_service"),
        ),
        module="src.application.services.tool_chain_orchestrator",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "chain", "orchestrator"),
    )

    register_port(
        name="tool_chain_service",
        version="v1.0.0",
        interface=ToolChainServicePort,
        impl=lambda resolver: __import__(
            "src.application.services.tool_chain_service",
            fromlist=["ToolChainService"],
        ).ToolChainService(
            repository=resolver.resolve("tool_chain_repository"),
            orchestrator=resolver.resolve("tool_chain_orchestrator"),
        ),
        module="src.application.services.tool_chain_service",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "chain", "service"),
    )

    register_port(
        name="run_tool_chain_use_case",
        version="v1.0.0",
        interface=RunToolChainUseCase,
        impl=lambda resolver: RunToolChainUseCase(
            repository=resolver.resolve("tool_chain_repository"),
            service=resolver.resolve("tool_chain_service"),
            skill_loader=resolver.resolve("skill_loader"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.use_cases.run_tool_chain",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("tool", "chain", "usecase"),
    )

    # === Story 4.5 — Red/Blue Debate（红蓝辩论机制基础，单 Agent 多视角 MVP）===
    # 辩论会话仓储（InMemory，PG 持久化随 Epic 10 审计需求落地）
    register_port(
        name="debate_session_repository",
        version="v1.0.0",
        interface=__import__(
            "src.domain.ports.debate_session_repository",
            fromlist=["DebateSessionRepositoryPort"],
        ).DebateSessionRepositoryPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.inmemory.debate_session_repository",
            fromlist=["InMemoryDebateSessionRepository"],
        ).InMemoryDebateSessionRepository(),
        module="src.infrastructure.storage.inmemory.debate_session_repository",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("debate", "repository", "inmemory"),
    )

    # 辩论质量评估器（无状态领域服务，类即接口——context_compressor 先例）
    register_port(
        name="debate_evaluator",
        version="v1.0.0",
        interface=__import__(
            "src.domain.services.debate_evaluator",
            fromlist=["DebateEvaluator"],
        ).DebateEvaluator,
        impl="src.domain.services.debate_evaluator.DebateEvaluator",
        module="src.domain.services.debate_evaluator",
        lifetime=Lifetime.SINGLETON,
        owner="tool-team",
        tags=("debate", "domain", "service"),
    )

    # 红蓝辩论编排服务（四依赖注入：LLM/评估器/仓储/事件发布；
    # base_config 提供连接字段基底，per-call 仅覆写温度阶梯与超时）
    register_port(
        name="red_blue_debate_service",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.red_blue_debate_service",
            fromlist=["RedBlueDebateServicePort"],
        ).RedBlueDebateServicePort,
        impl=lambda resolver: __import__(
            "src.application.services.red_blue_debate_service",
            fromlist=["RedBlueDebateService"],
        ).RedBlueDebateService(
            llm_client=resolver.resolve("llm_client"),
            evaluator=resolver.resolve("debate_evaluator"),
            session_repository=resolver.resolve("debate_session_repository"),
            event_publisher=resolver.resolve("event_publisher"),
            # F1 SSOT：辩论 base_config 也走 UDMR 优先（原 from_env 双轨消除）
            base_config=build_default_llm_config(),
        ),
        module="src.application.services.red_blue_debate_service",
        lifetime=Lifetime.SCOPED,
        owner="tool-team",
        tags=("debate", "service"),
    )

    # === Story 5.1 — Agent 协作系统（CEO Agent 实例化 MVP）===
    # AgentConfigLoader — Agent 基础配置加载端口（YAML 解析在 infrastructure，
    # SINGLETON 无状态加载器；构造零 IO，目录仓库根锚定不依赖 cwd）
    register_port(
        name="agent_config_loader",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_config_loader",
            fromlist=["AgentConfigLoader"],
        ).AgentConfigLoader,
        impl=lambda resolver: __import__(
            "src.infrastructure.agent_orch.yaml_agent_config_loader",
            fromlist=["YamlAgentConfigLoader"],
        ).YamlAgentConfigLoader(),
        module="src.infrastructure.agent_orch.yaml_agent_config_loader",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "config"),
    )
    # AgentRepository — Agent 聚合仓储端口（Redis 实现，键 sisys:agent:{agent_id}；
    # SCOPED 对齐仓储端口主流惯例与 snapshot_repository 先例——构造零 IO，
    # adapter 经组合根 SINGLETON redis_adapter 注入）
    register_port(
        name="agent_repository",
        # Story 7-4：追加 list_all 枚举（兼容变更）——v1.0.0 → v1.1.0
        version="v1.1.0",
        interface=__import__(
            "src.domain.ports.agent_repository",
            fromlist=["AgentRepository"],
        ).AgentRepository,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.redis.redis_agent_repository",
            fromlist=["RedisAgentRepository"],
        ).RedisAgentRepository(
            adapter=resolver.resolve("redis_adapter"),
        ),
        module="src.infrastructure.storage.redis.redis_agent_repository",
        lifetime=Lifetime.SCOPED,
        owner="platform",
        tags=("redis", "agent"),
        compatibility=("v1.0.0",),
    )
    # InstantiateAgentUseCase — Agent 实例化用例（应用层，interface 绑定自身类型——
    # 对齐 orchestration_service 先例；SINGLETON，工厂 resolve 四依赖：
    # agent_config_loader + agent_repository + event_publisher +
    # isolation_management_service——Story 5.4 隔离初始化接线）
    register_port(
        name="agent_instantiation_use_case",
        version="v1.0.0",
        interface=__import__(
            "src.application.use_cases.agent_instantiation",
            fromlist=["InstantiateAgentUseCase"],
        ).InstantiateAgentUseCase,
        impl=lambda resolver: __import__(
            "src.application.use_cases.agent_instantiation",
            fromlist=["InstantiateAgentUseCase"],
        ).InstantiateAgentUseCase(
            config_loader=resolver.resolve("agent_config_loader"),
            repository=resolver.resolve("agent_repository"),
            event_publisher=resolver.resolve("event_publisher"),
            isolation_service=resolver.resolve("isolation_management_service"),
        ),
        module="src.application.use_cases.agent_instantiation",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent",),
    )

    # === Story 5.2 — Agent 身份档案加载（六档案 + SkillSelector + 加载用例）===
    register_port(
        name="agent_profile_loader",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_profile_loader",
            fromlist=["AgentProfileLoader"],
        ).AgentProfileLoader,
        impl=lambda resolver: __import__(
            "src.infrastructure.agent_orch.markdown_agent_profile_loader",
            fromlist=["MarkdownAgentProfileLoader"],
        ).MarkdownAgentProfileLoader(),
        module="src.infrastructure.agent_orch.markdown_agent_profile_loader",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "profile"),
    )
    register_port(
        name="skill_selector",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.skill_selector",
            fromlist=["SkillSelectorPort"],
        ).SkillSelectorPort,
        impl=lambda resolver: __import__(
            "src.application.skills.registry.selector",
            fromlist=["SkillSelector"],
        ).SkillSelector(
            skill_loader=resolver.resolve("skill_loader"),
        ),
        module="src.application.skills.registry.selector",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("skills", "selector"),
    )
    register_port(
        name="agent_profile_use_case",
        version="v1.0.0",
        interface=__import__(
            "src.application.use_cases.agent_profile_loading",
            fromlist=["LoadAgentProfileUseCase"],
        ).LoadAgentProfileUseCase,
        impl=lambda resolver: __import__(
            "src.application.use_cases.agent_profile_loading",
            fromlist=["LoadAgentProfileUseCase"],
        ).LoadAgentProfileUseCase(
            profile_loader=resolver.resolve("agent_profile_loader"),
            repository=resolver.resolve("agent_repository"),
            skill_selector=resolver.resolve("skill_selector"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.use_cases.agent_profile_loading",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent",),
    )
    # Story 5-3 — 单 Agent 六阶段工作流服务（R2 组合端口四依赖：
    # LLM 客户端 + 工具执行服务（唯一调用通道）+ 技能加载 + 工具注册；
    # base_config 注入生产 LLM 配置——温度分档基于基底派生完整配置，
    # 防裸 LLMConfig() 丢 endpoint/api_key 连接字段——4-5 辩论纪律）
    register_port(
        name="agent_workflow_service",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_workflow",
            fromlist=["AgentWorkflowServicePort"],
        ).AgentWorkflowServicePort,
        impl=lambda resolver: __import__(
            "src.application.services.agent_workflow_service",
            fromlist=["AgentWorkflowService"],
        ).AgentWorkflowService(
            llm_client=resolver.resolve("llm_client"),
            tool_execution_service=resolver.resolve("tool_execution_service"),
            skill_loader=resolver.resolve("skill_loader"),
            tool_registry_service=resolver.resolve("tool_registry_service"),
            isolation_guard=resolver.resolve("isolation_guard_service"),
            base_config=__import__(
                "src.infrastructure.config.llm",
                fromlist=["build_default_llm_config"],
            ).build_default_llm_config(),
        ),
        module="src.application.services.agent_workflow_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "workflow"),
    )
    # Story 5-3 — 单 Agent 工作流执行用例（run-task 全链编排：守卫→入口隔离检查
    # [Story 5.5 fail-closed]→档案加载→装配→图执行→结果组装；R2 组合端口五依赖）
    # agent_workflow_use_case 工厂（infrastructure/config/agent_workflow.py——组合根零私有函数纪律）
    from src.infrastructure.config.agent_workflow import build_agent_workflow_use_case

    register_port(
        name="agent_workflow_use_case",
        version="v1.0.0",
        interface=__import__(
            "src.application.use_cases.run_agent_workflow",
            fromlist=["RunAgentWorkflowUseCase"],
        ).RunAgentWorkflowUseCase,
        impl=build_agent_workflow_use_case,
        module="src.application.use_cases.run_agent_workflow",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "workflow"),
    )

    # === Story 5.4 — EIP 弹性隔离协议基础（四级隔离等级模型 + 默认 L4 + 切换）===
    # IsolationRepository — EIP 隔离状态仓储端口（Redis 实现，键 sisys:isolation:{agent_id}；
    # SINGLETON——D7 评估落地（Story 5.4 DC-7）：无状态仓储构造零 IO，被 SINGLETON
    # isolation_management_service 捕获无 captive 实害，新增面从源头避免 captive dependency；
    # adapter 经组合根 SINGLETON redis_adapter 注入）
    register_port(
        name="isolation_repository",
        version="v1.0.0",
        interface=__import__(
            "src.domain.ports.isolation_repository",
            fromlist=["IsolationRepository"],
        ).IsolationRepository,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.redis.redis_isolation_repository",
            fromlist=["RedisIsolationRepository"],
        ).RedisIsolationRepository(
            adapter=resolver.resolve("redis_adapter"),
        ),
        module="src.infrastructure.storage.redis.redis_isolation_repository",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("redis", "agent", "isolation"),
    )
    # IsolationManagementService — EIP 隔离管理服务（R2 组合端口六依赖:
    # isolation_repository + agent_repository[443 守卫] + event_publisher +
    # agent_config_loader[switch 重置 TTL 真源——R1-F01] + isolation_switch_log_
    # repository[Story 5.6 第五依赖必填——audit-first 切换日志 PG 仓储] +
    # audit_service[Story 5.6 第六依赖可选——resolve_optional 联动审计 + 失败
    # 降级，DC-6；PersistentNoteTaker L2201 先例]；SINGLETON——无状态服务，
    # 捕获关系注记（5-4 DC-7 + 5.6 DC-11）: 捕获存量 SCOPED agent_repository
    # 无实害（无状态仓储）；新捕获 SINGLETON isolation_switch_log_repository
    # 与 SINGLETON audit_service 零 captive）
    register_port(
        name="isolation_management_service",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.isolation_management",
            fromlist=["IsolationManagementServicePort"],
        ).IsolationManagementServicePort,
        impl=lambda resolver: __import__(
            "src.application.services.isolation_management_service",
            fromlist=["IsolationManagementService"],
        ).IsolationManagementService(
            isolation_repository=resolver.resolve("isolation_repository"),
            agent_repository=resolver.resolve("agent_repository"),
            event_publisher=resolver.resolve("event_publisher"),
            agent_config_loader=resolver.resolve("agent_config_loader"),
            isolation_switch_log_repository=resolver.resolve("isolation_switch_log_repository"),
            audit_service=resolver.resolve_optional("audit_service"),
        ),
        module="src.application.services.isolation_management_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "isolation"),
    )
    # IsolationGuardService — 三重隔离守卫服务（Story 5.5 PEP——Policy
    # Enforcement Point；R2 组合端口三依赖: isolation_management_service
    # [状态获取 + 443→447 守卫序复用——禁绕过直查隔离仓储] + agent_repository
    # [ensure_tool_access 经 get_by_id 取 role] + agent_config_loader
    # [白名单真源 AgentConfig.allowed_tools]；SINGLETON——无状态纯判定服务，
    # 捕获关系注记沿 5-4 DC-7 形态: 捕获 SCOPED agent_repository 无实害
    # （无状态仓储 + clear_scoped 未接线环境下 SCOPED≡SINGLETON））
    register_port(
        name="isolation_guard_service",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.isolation_guard",
            fromlist=["IsolationGuardPort"],
        ).IsolationGuardPort,
        impl=lambda resolver: __import__(
            "src.application.services.isolation_guard_service",
            fromlist=["IsolationGuardService"],
        ).IsolationGuardService(
            isolation_management_service=resolver.resolve("isolation_management_service"),
            agent_repository=resolver.resolve("agent_repository"),
            agent_config_loader=resolver.resolve("agent_config_loader"),
        ),
        module="src.application.services.isolation_guard_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "isolation", "security"),
    )
    # IsolationSwitchLogRepository — 隔离切换日志仓储端口（Story 5.6 — FR-AC-06
    # 审计留痕面；R1 领域层基础端口，PG 实现 isolation_switch_logs 表——双模式
    # session: 请求 ContextVar 优先 + session_factory fallback 独立会话 commit
    # [DC-5，outbox 4-7 修复形态]；SINGLETON——DC-11 新增面政策（5-4 DC-7）：
    # 新端口从源头避免被 SINGLETON isolation_management_service 捕获形成新
    # captive；同域先例 isolation_repository 亦 SINGLETON；仓储无状态（session
    # 每调用 ContextVar/fallback 现取），SINGLETON 无共享态风险；防篡改由表级
    # RLS deny UPDATE/DELETE + FORCE + CheckConstraint 承载——migration 015）
    register_port(
        name="isolation_switch_log_repository",
        version="v1.0.0",
        interface=__import__(
            "src.domain.ports.isolation_switch_log_repository",
            fromlist=["IsolationSwitchLogRepository"],
        ).IsolationSwitchLogRepository,
        impl=lambda resolver: __import__(
            "src.infrastructure.storage.postgresql.repository.isolation_switch_log_repository",
            fromlist=["PostgreSQLIsolationSwitchLogRepository"],
        ).PostgreSQLIsolationSwitchLogRepository(
            session_factory=resolver.resolve("session_factory"),
        ),
        module="src.infrastructure.storage.postgresql.repository.isolation_switch_log_repository",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "isolation", "audit"),
    )

    # === Story 5.7 — Phoenix 全链路追踪（PhoenixTracer + @trace 装饰器 + agent_tracing 端口）===
    # AgentTracingPort — Agent 评估可观测族（5.7 追踪/5.8 评估/5.9 漂移检测）应用
    # 契约；OTel SDK 实现（OD-1 零新运行时依赖——project_name 经 Resource
    # service.name 承载，span 经 OTLP gRPC 指向独立部署 Phoenix server）；
    # SINGLETON——Epic 5 全家政策（isolation 四注册块连先例）+ PhoenixTracer
    # 持 provider 单例语义天然 SINGLETON（initialize 实例闩幂等）；lambda 直构
    # from_env（config 构造轻量零依赖——无需独立端口；⚠️ SINGLETON 实例 config
    # 在首次 resolve 构造期定格——env 后置变更不经 resolve 传导，设计事实
    # 见 5-7 DC-9）；enabled=false 默认 NoOp 零开销（DC-7 纯旁路哲学）
    register_port(
        name="agent_tracing",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_tracing",
            fromlist=["AgentTracingPort"],
        ).AgentTracingPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.monitoring.phoenix_tracer",
            fromlist=["PhoenixTracer"],
        ).PhoenixTracer(
            config=__import__(
                "src.infrastructure.config.phoenix",
                fromlist=["PhoenixConfig"],
            ).PhoenixConfig.from_env(),
        ),
        module="src.infrastructure.monitoring.phoenix_tracer",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "observability", "tracing"),
    )
    # Story 5.7 initialize 接线（enabled=false 默认 NoOp 零开销；配置错误
    # warning 降级跳过不阻断主链启动——DC-7；独立可调用单元便于负路径直测——
    # 接线单元在 infrastructure/config/agent_tracing.py，组合根零私有函数纪律）
    from src.infrastructure.config.agent_tracing import wire_agent_tracing

    wire_agent_tracing()

    # === Story 5.8 — Agent 输出质量评估（EvaluationHarness + UDMR in-band 评估模型路由）===
    # 双 SINGLETON（Epic 5 全家政策——DC-9：EvaluationHarness 无状态纯函数式 evaluate
    # [无 eval_history 累积——5.9/5.10 范围]；resolver 持 UDMRService 单例引用 +
    # UDMRConfig 原始值构造期定格）。use case 第六依赖注入（resolve_optional 可选
    # 接线）归 Task 3 循环 B 与第六构造参数同窗落地——本区段仅双端口注册
    # （R1-F1 时序约束：第六参数不存在时注入 kwarg 必 TypeError）。
    register_port(
        name="agent_evaluation",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_evaluation",
            fromlist=["AgentEvaluationPort"],
        ).AgentEvaluationPort,
        impl=lambda resolver: __import__(
            "src.application.services.evaluation_harness",
            fromlist=["EvaluationHarness"],
        ).EvaluationHarness(
            llm_client=resolver.resolve("llm_client"),
            model_resolver=resolver.resolve("evaluation_model_resolver"),
        ),
        module="src.application.services.evaluation_harness",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "evaluation", "observability"),
    )
    register_port(
        name="evaluation_model_resolver",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_evaluation",
            fromlist=["EvaluationModelResolverPort"],
        ).EvaluationModelResolverPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.routing.udmr_evaluation_model_resolver",
            fromlist=["UdmrEvaluationModelResolver"],
        ).UdmrEvaluationModelResolver(
            udmr_service=resolver.resolve("udmr_service"),
            cloud_configs=UDMRConfig.from_env().cloud_configs,
            local_model=UDMRConfig.from_env().local_model,
            llm_timeout=UDMRConfig.from_env().llm_timeout,
        ),
        module="src.infrastructure.routing.udmr_evaluation_model_resolver",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "evaluation", "udmr"),
    )

    # === Story 5.9 — CUSUM 漂移检测与触发重校准（CUSUMDriftDetector + DriftDetected 事件）===
    # SINGLETON（DC-6 有状态单例——状态即功能：跨 run 序列累积[预热 30 + 检测期]必须
    # 跨 execute 调用存活，与 5.8 无状态 SINGLETON 论证分立；重启归零 MVP 知悉[OD-3⑤]，
    # V1 Redis 持久化 V1-EV12）。use case 第七依赖注入（resolve_optional 可选接线）归
    # Task 3 循环 B 与第七构造参数同窗落地——本区段仅端口注册（R1-F1[5.8] 时序约束：
    # 第七参数不存在时注入 kwarg 必 TypeError）。检测器 lambda 无 env 依赖（纯常量
    # 构造——k/h/N/M/预热窗是代码常量单源，.env.example 零改动）。
    register_port(
        name="agent_drift",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_drift",
            fromlist=["DriftDetectionPort"],
        ).DriftDetectionPort,
        impl=lambda resolver: __import__(
            "src.infrastructure.monitoring.cusum_detector",
            fromlist=["CUSUMDriftDetector"],
        ).CUSUMDriftDetector(
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.infrastructure.monitoring.cusum_detector",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "drift", "observability"),
    )

    # === Story 5.10 — CheckpointWithEvaluation 集成（评估历史存入 Checkpoint）===
    # SINGLETON（DC-7 有状态单例——状态即功能：跨 run 评估历史累积必须跨 execute
    # 调用存活，5.9 检测器同款论证）。注入的 snapshot_repository 是 SCOPED 注册，
    # 但 lambda 在本 SINGLETON 端口首次 resolve 时执行一次并固定实例——
    # RedisSnapshotStore 无状态（委托 adapter，连接由 adapter 持有）固定实例安全。
    # use case 第八依赖注入（resolve_optional 可选接线）归 Task 3 与第八构造参数
    # 同窗落地——本区段仅端口注册（R1-F1 时序约束：第八参数不存在时注入 kwarg
    # 必 TypeError）。Recorder lambda 无 env 依赖（MAX_HISTORY_SIZE 是代码常量
    # 单源，.env.example 零改动）。MVP 单进程前提（多 worker 累积器分叉 +
    # Redis latest 覆盖写最后写者胜——Recorder docstring 注记；进程内
    # per-agent 窗口键控已落地[代码审查 R1——同进程多 Agent 各窗隔离]，
    # 跨进程键控/粘性路由是 V1 多进程面）。
    register_port(
        name="agent_checkpoint",
        version="v1.0.0",
        interface=__import__(
            "src.application.ports.agent_checkpoint",
            fromlist=["AgentCheckpointPort"],
        ).AgentCheckpointPort,
        impl=lambda resolver: __import__(
            "src.application.services.evaluation_checkpoint_recorder",
            fromlist=["EvaluationCheckpointRecorder"],
        ).EvaluationCheckpointRecorder(
            snapshot_repository=resolver.resolve("snapshot_repository"),
        ),
        module="src.application.services.evaluation_checkpoint_recorder",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "checkpoint", "observability"),
    )

    # === Story 5.11 — SAP 协议支持（内部 Agent 通信运行时）===
    # SAPBus 总线（接口层横向协议——architecture L2172 钦定位；SAP 非领域事件，
    # 不进事件通道体系[5-3 职责边界]）。SINGLETON（DC-6 有状态：订阅表 +
    # correlation 索引 + per-receiver 优先级队列跨 send/wait/subscribe 共享，
    # 状态即功能——5-9 DC-6/5-10 DC-7 同族论证）。captive 依赖知悉：SINGLETON
    # 捕获 SCOPED public_blackboard 快照，RedisPublicBlackboard 无状态包装（客户端
    # 经 redis_client 端口间接持有）快照无害——未来实现引入状态后需防 clear_scoped
    # 击穿（docstring 注记）。fail-fast 装配（DC-12）：两依赖 resolve 失败 →
    # ConfigurationError（与 5.6/5.8/5.9 可选依赖 resolve_optional→None 降级族相反
    # 裁定——SAP 总线是功能主面且零存量消费方，无 None 兼容包袱）；翻译三元组
    # (KeyError, RuntimeError, ImportError)——resolver fallback_on 仓内规范形态
    # （isolation_guard_service 是内联 __import__ lambda，import 失败抛裸 ImportError
    # 逃出二元组）；装配工厂在 SAP 实现域 bus.py（build_sap_bus——组合根零
    # 私有函数纪律；infrastructure/config 不可承接：import-linter 禁 infra 依赖 interfaces）。
    from src.interfaces.sap.bus import build_sap_bus

    register_port(
        name="sap_bus",
        version="v1.0.0",
        interface=__import__(
            "src.interfaces.sap.bus",
            fromlist=["SAPBus"],
        ).SAPBus,
        impl=build_sap_bus,
        module="src.interfaces.sap.bus",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("agent", "sap", "collaboration"),
    )

    # === Story 5.12 — 财务建模与估值基础（FR-ST-09 确定性计算引擎）===
    # 财务建模领域服务（无状态纯计算，类即接口——debate_evaluator 字符串 impl
    # SINGLETON 先例照抄；Decimal 全程精确计算[OD-5]，零 LLM/零沙箱[OD-2 确定性
    # 裁定]，零事件面[DC-10——计算服务无状态变化事件]。SINGLETON（DC-9 并发
    # 安全：VO in/VO out 全 frozen，localcontext 线程隔离，10 路并发隔离锚直接
    # 验证）。零 REST/零 Tool catalog（OD-6/OD-3——嵌入式计算能力，消费面
    # Epic 6/9/21-1 在范围边界表显式登记）。
    register_port(
        name="financial_modeling_service",
        version="v1.0.0",
        interface=__import__(
            "src.domain.services.financial_modeling",
            fromlist=["FinancialModelingService"],
        ).FinancialModelingService,
        impl="src.domain.services.financial_modeling.FinancialModelingService",
        module="src.domain.services.financial_modeling",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("financial", "valuation", "domain-service"),
    )
    # 估值用例（应用层纯编排——interface 绑用例类自身，agent_instantiation_use_case
    # 先例；lambda 单依赖注入 financial_modeling_service——本区段先行注册，缺依赖
    # KeyError 自然传播零包装[组合根既有惯例——与 5-11 DC-12 ConfigurationError
    # 翻译差异钦定：interface 参数 bootstrap 期 eager __import__ 已预热
    # sys.modules，impl lambda 的内联 __import__ 实践中不可再抛 ImportError——
    # CR2-5 勘误：原注「无 __import__ 内联」与紧邻 lambda 形态失实]）。
    register_port(
        name="financial_modeling_use_case",
        version="v1.0.0",
        interface=__import__(
            "src.application.use_cases.financial_modeling",
            fromlist=["FinancialModelingUseCase"],
        ).FinancialModelingUseCase,
        impl=lambda resolver: __import__(
            "src.application.use_cases.financial_modeling",
            fromlist=["FinancialModelingUseCase"],
        ).FinancialModelingUseCase(
            service=resolver.resolve("financial_modeling_service"),
        ),
        module="src.application.use_cases.financial_modeling",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("financial", "valuation", "usecase"),
    )

    # BLM 规划用例族（Story 6-1——执行用例 + 状态查询用例）
    register_port(
        name="blm_planning_use_case",
        version="v1.0.0",
        interface=__import__(
            "src.application.use_cases.run_blm_planning",
            fromlist=["RunBlmPlanningUseCase"],
        ).RunBlmPlanningUseCase,
        impl=lambda resolver: __import__(
            "src.application.use_cases.run_blm_planning",
            fromlist=["RunBlmPlanningUseCase"],
        ).RunBlmPlanningUseCase(
            agent_repository=resolver.resolve("agent_repository"),
            agent_profile_use_case=resolver.resolve("agent_profile_use_case"),
            agent_engine=resolver.resolve("agent_engine"),
            blm_planning_service=resolver.resolve("blm_planning_service"),
            isolation_guard=resolver.resolve("isolation_guard_service"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.use_cases.run_blm_planning",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("blm", "planning", "usecase"),
    )

    register_port(
        name="blm_planning_status_use_case",
        version="v1.0.0",
        interface=__import__(
            "src.application.use_cases.get_blm_planning_status",
            fromlist=["GetBlmPlanningStatusUseCase"],
        ).GetBlmPlanningStatusUseCase,
        impl=lambda resolver: __import__(
            "src.application.use_cases.get_blm_planning_status",
            fromlist=["GetBlmPlanningStatusUseCase"],
        ).GetBlmPlanningStatusUseCase(
            snapshot_repository=resolver.resolve("snapshot_repository"),
        ),
        module="src.application.use_cases.get_blm_planning_status",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("blm", "planning", "status", "usecase"),
    )

    # === Story 6-5a — Markdown 报告生成（双源聚合+领域渲染+L0/L2 持久化+ReportGenerated 首激活）===
    # report_repository：SCOPED 仓储带 session_factory 注入（6-4 CR1-F1 修复后
    # 形态——第一天带 factory 不走裸构造后补；archive_repository :2181-2194 同款）
    from src.domain.ports.report_repository import ReportRepositoryProtocol
    from src.infrastructure.storage.postgresql.repository.report_repository import PostgreSQLReportRepository

    register_port(
        name="report_repository",
        version="v1.0.0",
        interface=ReportRepositoryProtocol,
        impl=lambda resolver: PostgreSQLReportRepository(session_factory=resolver.resolve("session_factory")),
        module="src.infrastructure.storage.postgresql.repository.report_repository",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("report", "gateway", "application"),
    )
    # report_generation_service：SINGLETON 编排服务注入五依赖（R2 组合律——
    # chain_trace[经 chain_of_thought_archive_service] + snapshot + l0 +
    # report_repository + event_publisher；checkpoint_service/
    # chain_of_thought_archive_service 双先例同款 SINGLETON 捕获 SCOPED 依赖
    # 既有形态——服务无状态约束 AC-7 并发安全）
    from src.application.ports.report_generation import ReportGenerationServicePort
    from src.application.services.report_generation_service import ReportGenerationService

    register_port(
        name="report_generation_service",
        version="v1.0.0",
        interface=ReportGenerationServicePort,
        impl=lambda resolver: ReportGenerationService(
            chain_archive_service=resolver.resolve("chain_of_thought_archive_service"),
            snapshot_repository=resolver.resolve("snapshot_repository"),
            l0_storage=resolver.resolve("l0_storage"),
            report_repository=resolver.resolve("report_repository"),
            event_publisher=resolver.resolve("event_publisher"),
        ),
        module="src.application.services.report_generation_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("report", "markdown", "application"),
    )
    # report_generation_use_case：CLI report-generate 入口用例（SINGLETON）
    from src.application.use_cases.generate_markdown_report import GenerateMarkdownReportUseCase

    register_port(
        name="report_generation_use_case",
        version="v1.0.0",
        interface=GenerateMarkdownReportUseCase,
        impl=lambda resolver: GenerateMarkdownReportUseCase(
            report_service=resolver.resolve("report_generation_service"),
        ),
        module="src.application.use_cases.generate_markdown_report",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("report", "use_case", "application"),
    )

    # === Story 6-5b — PDF 报告生成（同源双渲染 + 引文索引 + L4 WORM 归档 + report_type=pdf）===
    # 渲染器/服务/用例三注册块（增量注册零既有 lambda 改动）；collection/
    # tenant_id 构造参数不显式传参即用服务默认值（"documents"/str(MVP_TENANT_ID)
    # ——OD-6 单源默认，测试经服务构造参数覆写注入）
    from src.application.ports.pdf_report import (
        PdfRendererPort,
        PdfReportGenerationServicePort,
    )
    from src.application.services.pdf_report_generation_service import PdfReportGenerationService
    from src.application.use_cases.generate_pdf_report import GeneratePdfReportUseCase
    from src.infrastructure.reporting.reportlab_pdf_renderer import ReportLabPdfRenderer
    from src.infrastructure.storage.postgresql.session_context import session_context

    class _SessionScopedDocumentRepository:
        """引文链 find 的会话包装（组合根装配位——CLI/后台上下文对偶）。

        document_repository 严格 ContextVar 会话（无 factory fallback——与
        archive/report 仓储双模式不同族），PDF 引文解析的 find 在 Web 请求
        外（CLI）需显式会话；包装在组合根（infrastructure import 合法层）
        注入，服务层保持纯 application（session_context 是 infrastructure
        模块——entrypoints/application 均禁引，装配是唯一合法宿主）。
        """

        def __init__(self, inner: Any, session_factory: Any) -> None:
            """初始化包装。

            Args:
                inner: 被包装的 document_repository 实例。
                session_factory: 会话工厂（session_context 入参形态）。
            """
            self._inner = inner
            self._session_factory = session_factory

        async def find(self, query: Any) -> Any:
            """会话内执行 find（每次经 session_context 新建独立会话——退出经 Token 恢复）。

            实际语义：无条件新建会话并遮蔽当前活动会话（session_context 无
            optional 复用分支）——不参与 Web 请求事务（READ COMMITTED 快照），
            每次调用独立 commit。读场景每条引文一次会话 checkout 是已知形态
            （6.5b-DF4 登记台账）；扩展消费面（新增端口方法调用）时须同步
            扩展本包装——未包装方法以 AttributeError 裸露（单方法收窄的
            显式失败面）。
            """
            async with session_context(self._session_factory):
                return await self._inner.find(query)

    register_port(
        name="pdf_renderer",
        # Story 6-11：render 增 keyword-only brand 可选参（端口签名演进——
        # impl 类直传不变；默认 None 走既有路径，compatibility 元组承载
        # v1.0.0 调用方零破坏——hybrid_search_service :1844-1861 元组先例）
        version="v1.1.0",
        interface=PdfRendererPort,
        impl=ReportLabPdfRenderer,
        module="src.infrastructure.reporting.reportlab_pdf_renderer",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("report", "pdf", "infrastructure"),
        compatibility=("v1.0.0",),
    )
    register_port(
        name="pdf_report_generation_service",
        # Story 6-11：v1.1.0 增第十依赖 brand_template_service（SINGLETON→
        # SINGLETON 同态无捕获注记；lambda 9 参→10 参）+ generate_pdf_report
        # 增 keyword-only brand_template_name 可选参（导出前置校验语义——
        # compatibility 元组承载 v1.0.0 调用方零破坏）
        version="v1.1.0",
        interface=PdfReportGenerationServicePort,
        impl=lambda resolver: PdfReportGenerationService(
            chain_archive_service=resolver.resolve("chain_of_thought_archive_service"),
            snapshot_repository=resolver.resolve("snapshot_repository"),
            report_repository=resolver.resolve("report_repository"),
            event_publisher=resolver.resolve("event_publisher"),
            pdf_renderer=resolver.resolve("pdf_renderer"),
            l4_object=resolver.resolve("l4_object"),
            l3_vector=resolver.resolve("l3_vector"),
            # cast 契约面收窄注记：包装对象仅承载 find 会话语境（服务消费面
            # 唯一方法——6-5a cast 先例形态；端口七方法全量委托非本 Story 面）
            document_repository=cast(
                "DocumentRepositoryPort",
                _SessionScopedDocumentRepository(resolver.resolve("document_repository"), resolver.resolve("session_factory")),
            ),
            archive_service=resolver.resolve("strategic_archive_service"),
            brand_template_service=resolver.resolve("brand_template_service"),
        ),
        module="src.application.services.pdf_report_generation_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("report", "pdf", "application"),
        compatibility=("v1.0.0",),
    )
    register_port(
        name="pdf_report_generation_use_case",
        version="v1.0.0",
        interface=GeneratePdfReportUseCase,
        impl=lambda resolver: GeneratePdfReportUseCase(
            report_service=resolver.resolve("pdf_report_generation_service"),
        ),
        module="src.application.use_cases.generate_pdf_report",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("report", "pdf", "use_case", "application"),
    )

    # === Story 6-11: 白标报告基础（品牌模板配置——预设常量+UPSERT 修订+
    # L4 logo 通道+CLI 两命令；consultant_view v1.1.0 联动归 Task 6 原子批）===
    # brand_template_repository：SCOPED 仓储带 session_factory 注入
    # （report_repository :3550-3559 直系形态——6-4 CR1-F1 后第一天带 factory）
    from src.domain.ports.brand_template_repository import BrandTemplateRepositoryProtocol
    from src.infrastructure.storage.postgresql.repository.brand_template_repository import (
        PostgreSQLBrandTemplateRepository,
    )

    register_port(
        name="brand_template_repository",
        version="v1.0.0",
        interface=BrandTemplateRepositoryProtocol,
        impl=lambda resolver: PostgreSQLBrandTemplateRepository(session_factory=resolver.resolve("session_factory")),
        module="src.infrastructure.storage.postgresql.repository.brand_template_repository",
        lifetime=Lifetime.SCOPED,
        owner="foundation-team",
        tags=("brand", "template", "gateway", "application"),
    )
    from src.application.ports.brand_template import BrandTemplateServicePort
    from src.application.services.brand_template_service import BrandTemplateService

    # SINGLETON 捕获 SCOPED 依赖声明（consultant_view :2141-2146 三连注记先例
    # 形态）：brand_template_repository（SCOPED v1.0.0）单捕获——CLI 一次性
    # 进程+测试双清下无故障面；未来 7-2 长驻 REST 面改 SCOPED 触发器注记。
    register_port(
        name="brand_template_service",
        version="v1.0.0",
        interface=BrandTemplateServicePort,
        impl=lambda resolver: BrandTemplateService(
            brand_template_repository=resolver.resolve("brand_template_repository"),
            l4_object=resolver.resolve("l4_object"),
        ),
        module="src.application.services.brand_template_service",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("brand", "template", "application"),
    )
    from src.application.use_cases.list_brand_templates import ListBrandTemplatesUseCase
    from src.application.use_cases.save_brand_template import SaveBrandTemplateUseCase

    register_port(
        name="save_brand_template_use_case",
        version="v1.0.0",
        interface=SaveBrandTemplateUseCase,
        impl=lambda resolver: SaveBrandTemplateUseCase(
            brand_service=resolver.resolve("brand_template_service"),
        ),
        module="src.application.use_cases.save_brand_template",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("brand", "template", "use_case", "application"),
    )
    register_port(
        name="list_brand_templates_use_case",
        version="v1.0.0",
        interface=ListBrandTemplatesUseCase,
        impl=lambda resolver: ListBrandTemplatesUseCase(
            brand_service=resolver.resolve("brand_template_service"),
        ),
        module="src.application.use_cases.list_brand_templates",
        lifetime=Lifetime.SINGLETON,
        owner="platform",
        tags=("brand", "template", "use_case", "application"),
    )

    # === Story 7-5: 无障碍设计（WCAG 2.1 AA）端口注册（R1 → R2）===
    from src.application.ports.accessibility import AccessibilityServicePort
    from src.domain.ports.accessibility_preference_repository import (
        AccessibilityPreferenceRepositoryPort,
    )
    from src.domain.ports.html_accessibility_auditor import HtmlAccessibilityAuditorPort
    from src.infrastructure.config.accessibility import (
        build_accessibility_preference_repository,
        build_accessibility_service,
        build_html_accessibility_auditor,
    )

    register_port(
        name="accessibility_preference_repository",
        version="v1.0.0",
        interface=AccessibilityPreferenceRepositoryPort,
        impl=build_accessibility_preference_repository,
        module="src.infrastructure.storage.postgresql.repository.accessibility_preference_repository",
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-accessibility",
        tags=("accessibility", "storage", "postgresql"),
    )
    register_port(
        name="html_accessibility_auditor",
        version="v1.0.0",
        interface=HtmlAccessibilityAuditorPort,
        impl=build_html_accessibility_auditor,
        module="src.infrastructure.accessibility.bs4_html_auditor",
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-accessibility",
        tags=("accessibility", "wcag", "html-audit"),
    )
    register_port(
        name="accessibility_service",
        version="v1.0.0",
        interface=AccessibilityServicePort,
        impl=build_accessibility_service,
        module="src.application.services.accessibility_service",
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-accessibility",
        tags=("accessibility", "wcag", "application"),
    )

    # === Story 7-6: API 契约测试（OpenAPI 3.1）端口注册（R1 → R2）===
    # 两个 R1 基础端口屏蔽「YAML/JSON 文件解析」与「OpenAPI 3.1 结构校验」技术细节；
    # 工厂以函数对象引用登记（幂等），参数名 resolver 匹配 Resolver._instantiate 契约。
    from src.application.ports.api_contract import ApiContractServicePort
    from src.domain.ports.openapi_spec_loader import OpenApiSpecLoaderPort
    from src.domain.ports.openapi_spec_validator import OpenApiSpecValidatorPort
    from src.infrastructure.config.api_contract import (
        build_api_contract_service,
        build_openapi_spec_loader,
        build_openapi_spec_validator,
    )

    register_port(
        name="openapi_spec_loader",
        version="v1.0.0",
        interface=OpenApiSpecLoaderPort,
        impl=build_openapi_spec_loader,
        module="src.infrastructure.contracts.yaml_spec_loader",
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-contract",
        tags=("api-contract", "openapi", "file-io"),
    )
    register_port(
        name="openapi_spec_validator",
        version="v1.0.0",
        interface=OpenApiSpecValidatorPort,
        impl=build_openapi_spec_validator,
        module="src.infrastructure.contracts.openapi_spec_validator_adapter",
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-contract",
        tags=("api-contract", "openapi", "validation"),
    )
    # R2 契约服务端口（组合注入两个 R1 端口与两个领域服务；HTTP 契约由领域兼容性引擎承载，
    # 不进入 ContractGate 的 Python Protocol 语义）
    register_port(
        name="api_contract_service",
        version="v1.0.0",
        interface=ApiContractServicePort,
        impl=build_api_contract_service,
        module="src.application.services.api_contract_service",
        lifetime=Lifetime.SINGLETON,
        owner="interfaces-contract",
        tags=("api-contract", "openapi", "application"),
    )

    # === 事件处理器注册（register_handlers）===
    # 所有事件处理器端口注册完成后，统一调用注册方法——同步 handler
    # （register_handlers 方法，event_listener 端口注入 InMemoryEventListener）
    # 与异步 handler（register 方法，event_subscriber 别名经 DualChannelEventBus
    # 落位 RedisEventSubscriber 纯内存 dict）双通道分述[终局审查 R3-N2 收口]
    from src.domain.ports.resolver import get_resolver

    handler_names = [
        "document_version_handler",
        "chunk_indexing_handler",
        "semantic_chunking_handler",
        "archive_validity_handler",
        # UDMR 审计修复 F2（2026-10-11）：激活 1-17/1-19 交付的带外决策流
        # 与成本追踪（此前注册了端口但未在 bootstrap 订阅——生产休眠）
        "udmr_handler",
        "cost_metrics_handler",
    ]
    resolver = get_resolver()
    for handler_name in handler_names:
        try:
            handler = resolver.resolve(handler_name)
        except Exception:
            logger.warning("事件处理器未注册，跳过 register_handlers: %s", handler_name)
            continue
        # 同步 handler（register_handlers 方法——既有 4 个事件处理器）
        register_fn = getattr(handler, "register_handlers", None)
        if callable(register_fn):
            register_fn()
            continue
        # 异步 handler（register 方法——UDMR/CostMetrics，需事件循环；
        # bootstrap 为同步上下文，通过新建事件循环执行异步注册——
        # 订阅落位 DualChannelEventBus→RedisEventSubscriber 纯内存 dict，
        # 零连接零 loop 绑定资源；循环用毕即关防 selector fd 泄漏[终局审查 R2②-F3]）
        async_register = getattr(handler, "register", None)
        if callable(async_register):
            import asyncio

            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(async_register())
            except Exception as e:
                logger.warning("异步事件处理器注册失败 %s: %s", handler_name, type(e).__name__)
            finally:
                loop.close()


async def shutdown() -> None:
    """关闭所有连接管理器，释放资源

    在应用退出时调用，优雅释放所有连接池和资源

    Args:
        无

    Returns:
        无
    """
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()

    # Story 5.7 R1-F7——追踪缓冲 span 显式刷盘（先于连接管理器关闭，避免后续
    # 释放耗时挤占 flush 窗口）。仅用 peek_singleton 清理已实例化单例（对齐
    # L3113 datasource 段治理——resolve() 在 shutdown 路径有懒实例化危险副作用）；
    # SIGTERM/SIGKILL 不经 atexit，本调用是信号退出路径的刷盘加固（正常退出
    # 另有 TracerProvider 默认 shutdown_on_exit 的 atexit 钩子——双调安全，
    # provider.shutdown 幂等 + PhoenixTracer.shutdown 自带异常降级）。
    # CLI 面（agent_cli/ocr_cli）不调本函数的 SIGTERM 缺口见 5-7 R1-DF6 留痕。
    try:
        tracer = resolver.peek_singleton("agent_tracing")
        if tracer is not None:
            tracer.shutdown()
            logger.info("Closed agent_tracing（追踪缓冲已刷盘）")
    except Exception as e:
        logger.warning("agent_tracing shutdown 降级: %s", e)
    managers = [
        "redis_connection_manager",
        "postgresql_connection_manager",
        "qdrant_connection_manager",
        "neo4j_connection_manager",
    ]
    for name in managers:
        try:
            manager = resolver.resolve(name)
            await manager.close()
            logger.info("Closed %s", name)
        except Exception as e:
            logger.error("Failed to close %s: %s", name, e)

    # 关闭 RabbitMQ 发布器连接
    try:
        rabbitmq_publisher = resolver.resolve("rabbitmq_publisher")
        await rabbitmq_publisher.close()
        logger.info("Closed rabbitmq_publisher")
    except Exception as e:
        logger.error("Failed to close rabbitmq_publisher: %s", e)

    # 关闭 embedding_service HTTP 客户端连接池
    try:
        embedding = resolver.resolve("embedding_service")
        if embedding is not None:
            await embedding.close()
            logger.info("Closed embedding_service")
    except Exception as e:
        logger.error("Failed to close embedding_service: %s", e)

    # 关闭 llm_client HTTP 连接池
    try:
        llm_client = resolver.resolve("llm_client")
        if llm_client is not None:
            await llm_client.close()
            logger.info("Closed llm_client")
    except Exception as e:
        logger.error("Failed to close llm_client: %s", e)

    # 关闭数据源适配器 httpx 连接池（Story 4.1b R2-2-B1 修复；4.1f R-REG 收敛——
    # 注册表派生 httpx_owned_port_names()，新源自动入列）
    # 仅用 peek_singleton 清理**已实例化**的单例——resolve() 会对未使用过的端口
    # 现场懒实例化（在 shutdown 路径是危险副作用：适配器构造读 env 可能抛
    # ConfigurationError）；未注册（条件注册的 newsapi/tavily/epo-ops/google-patents）
    # /未实例化统一跳过。china_nbs 无自持 httpx 客户端（复用 CrawlerClientPort），
    # 注册表 factory_kind 恒排除。
    from src.infrastructure.external_services.datasources.registration import httpx_owned_port_names

    for port_name in httpx_owned_port_names():
        try:
            adapter = resolver.peek_singleton(port_name)
            if adapter is not None:
                await adapter.close()
                logger.info("Closed %s", port_name)
        except Exception as e:  # 单端口关闭失败不阻断其余端口清理
            logger.error("Failed to close %s: %s", port_name, e)

    # 关闭 ONNX 版面检测模型会话（释放 GPU/CPU 推理资源）
    try:
        layout_detector = resolver.resolve("layout_detector")
        if layout_detector is not None and hasattr(layout_detector, "close"):
            layout_detector.close()
            logger.info("Closed layout_detector ONNX session")
    except (FileNotFoundError, ImportError, RuntimeError, OSError, KeyError):
        pass  # 端口未注册或初始化失败，无需清理
    except Exception as e:
        logger.error("Failed to close layout_detector: %s", e)

    # Round 4 P0-3/14 修复:优雅排空 schema 事件(避免 RabbitMQ 已关闭后
    # fire-and-forget task publish 失败,导致 4.7 Validation Feedback 订阅者
    # 收不到终止事件 is_final=True)
    try:
        from src.application.services.schema_event_helpers import drain_schema_events

        await drain_schema_events(timeout=5.0)
        logger.info("Drained pending schema validation events")
    except Exception as e:
        logger.error("Failed to drain schema events: %s", e)

    # CR-R3-4 统一治理:排空 Validation Feedback 后台发布任务(两处模块级
    # task set 同款治理——与 schema 事件共用 drain_background_tasks 实现)
    try:
        from src.application.services.validation_feedback_service import drain_feedback_events

        await drain_feedback_events(timeout=5.0)
        logger.info("Drained pending validation feedback events")
    except Exception as e:
        logger.error("Failed to drain validation feedback events: %s", e)


def session_middleware_wiring() -> dict:
    """SessionMiddleware 装配参数（interfaces 层中间件的 infra 依赖绑定——
    技术债清偿 A 类：ASGI 中间件在 interfaces/api/middleware，set/reset 与
    工厂的具体绑定经组合根注入，interfaces→infrastructure 零直接依赖）.

    Returns:
        {"session_factory", "session_setter", "session_resetter"} 三键——工厂
        惰性经 resolver 解析 SINGLETON session_factory（bootstrap 后可用）
    """
    from src.domain.ports.resolver import get_resolver
    from src.infrastructure.storage.postgresql.session_context import reset_session, set_session

    def _factory() -> Any:
        return get_resolver().resolve("session_factory")()

    return {
        "session_factory": _factory,
        "session_setter": set_session,
        "session_resetter": reset_session,
    }


def api_gateway_wiring() -> dict[str, Any]:
    """ApiGatewayMiddleware 装配参数（Story 7-3——网关中间件的端口绑定与配置）

    返回时零解析：get_service / get_metrics 只构造 getter；authenticate 以共享认证依赖的闭包承接
    惰性代理（请求到来才 resolve auth_service）——create_app() 在 bootstrap 之前可调用。
    config 在此处即由环境变量构造：create_app() 每次调用都重新读取，文档开关随之在构造应用时决定。

    Returns:
        {"get_service", "authenticate", "get_metrics", "config", "render_error"} 五键——
        与 ApiGatewayMiddleware 的关键字参数一一对应
    """
    from typing import cast

    from src.domain.ports.auth_service import AuthServicePort
    from src.domain.ports.resolver import get_resolver
    from src.domain.value_objects.token_payload import TokenPayload
    from src.infrastructure.config.gateway import GatewayConfig
    from src.interfaces.api.auth import get_current_user_dependency
    from src.interfaces.api.exception_handlers import build_domain_error_response

    def _get_service() -> Any:
        return get_resolver().resolve("api_security_service")

    def _get_metrics() -> Any:
        return get_resolver().resolve("exception_metrics")

    class _LazyAuthService:
        """auth_service 的惰性代理——共享认证依赖只调用 verify_token，请求到来才解析."""

        async def verify_token(self, token: str) -> TokenPayload:
            payload: TokenPayload = await get_resolver().resolve("auth_service").verify_token(token)
            return payload

    return {
        "get_service": _get_service,
        "authenticate": get_current_user_dependency(cast(AuthServicePort, _LazyAuthService())),
        "get_metrics": _get_metrics,
        "config": GatewayConfig.from_env(),
        "render_error": build_domain_error_response,
    }


__all__ = ["bootstrap", "shutdown", "_global_registry"]
