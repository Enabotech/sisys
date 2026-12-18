"""FastAPI 应用工厂（entrypoints 组装层——D1 方案 A 上移自 interfaces/api）

提供 FastAPI 应用实例创建，包含 lifecycle 管理，
在 startup/shutdown 事件中管理后台轮询器生命周期（bootstrap 装配 + outbox 轮询器）。
路由/中间件适配器仍位于 src/interfaces/api/，经本工厂装配成进程应用
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from src.composition_root import api_gateway_wiring, session_middleware_wiring
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.api_gateway import ApiGatewayMiddleware
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware
from src.interfaces.api.middleware.session import SessionMiddleware
from src.interfaces.api.openapi_schema import build_openapi_schema

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """应用生命周期管理，启动/停止后台轮询器"""
    from src.composition_root import bootstrap, shutdown
    from src.domain.ports.registry import _global_registry
    from src.domain.ports.resolver import get_resolver

    # 懒 bootstrap 幂等守卫（main_cli/agent_cli 先例——create_app 装配段可能已引导，
    # 同进程二次 bootstrap 因 lambda 工厂 spec 不幂等必抛 ConflictError）
    if _global_registry.get("agent_workflow_use_case") is None:
        bootstrap()
    resolver = get_resolver()
    rabbitmq_publisher = resolver.resolve("rabbitmq_publisher")
    await rabbitmq_publisher.connect()
    poller = resolver.resolve("outbox_poller")
    poller_task = asyncio.create_task(poller.run())

    logger.info("Application started with outbox poller")

    yield

    poller.stop()
    try:
        await poller_task
    except asyncio.CancelledError:
        pass
    await shutdown()
    logger.info("Application shut down")


def create_app() -> FastAPI:
    """创建 FastAPI 应用实例

    Returns:
        带 lifespan 管理的 FastAPI 实例
    """
    # 网关接线先于应用构造：文档开关须在构造应用时决定（四条文档路由的注册以 openapi_url 为条件）
    gateway_wiring = api_gateway_wiring()
    app = FastAPI(lifespan=_lifespan, openapi_url="/openapi.json" if gateway_wiring["config"].docs_enabled else None)
    # 注册中间件（Starlette add_middleware 为 insert(0)——user_middleware 列表序
    # = 外层优先；ExceptionContextMiddleware 后添加保持最外层，SessionMiddleware
    # 处于其内层管理请求事务边界：成功 commit / 异常 rollback / finally
    # close+reset（与 UoW 经 in_transaction() 共存）——infra 依赖绑定经组合根
    # session_middleware_wiring 注入（interfaces→infrastructure 零直接依赖）
    app.add_middleware(SessionMiddleware, **session_middleware_wiring())
    # 网关居中：拒绝响应取 ExceptionContext 提供的 request_id 经共享构造函数渲染，且在会话开启之前判定
    # （Story 7-3——端口 getter 与配置经组合根 api_gateway_wiring 注入，装配期零解析）
    app.add_middleware(ApiGatewayMiddleware, **gateway_wiring)
    app.add_middleware(ExceptionContextMiddleware)

    # ------------------------------------------------------------------
    # 既有 7 router（模块级实例挂载——零回归冻结面）
    # ------------------------------------------------------------------
    from src.interfaces.api.document_upload import document_upload_router
    from src.interfaces.api.domain_dictionary import document_dictionary_router
    from src.interfaces.api.relevance_evaluation import evaluate_router
    from src.interfaces.api.strategic_archive import archive_router
    from src.interfaces.api.summary import summary_router
    from src.interfaces.api.tools import tools_router
    from src.interfaces.api.traceability import trace_router

    app.include_router(archive_router)
    app.include_router(summary_router)
    app.include_router(evaluate_router)
    app.include_router(trace_router)
    app.include_router(document_dictionary_router)
    app.include_router(document_upload_router)
    app.include_router(tools_router)

    # ------------------------------------------------------------------
    # 激活 4 router（Story 7-2 AC-1——deferred-work:115 清偿；懒 bootstrap 幂等
    # 守卫[registry 探测关键端口已存在即跳过——main_cli/agent_cli 先例，防同进程
    # 二次 bootstrap 因 lambda 工厂 spec 不幂等抛 ConflictError]下 resolve 组装
    # 零外部 IO；auth/monitoring 工厂需服务实例、audit/crawler 工厂零参走
    # lazy 三级 fallback）
    # ------------------------------------------------------------------
    from src.composition_root import bootstrap
    from src.domain.ports.registry import _global_registry

    if _global_registry.get("agent_workflow_use_case") is None:
        bootstrap()
    from src.domain.ports.resolver import get_resolver

    resolver = get_resolver()

    # 进程内常量目录装配期装载：tool_repository 为进程级 InMemory 仓储，首个请求前
    # 未装载则 plan generate / agent run 按名查工具必然 380——前者工具步静默降级
    # （HTTP 仍 200）、后者含工具步直接 404。工具目录现由组合根的工具仓储工厂在构造期
    # 播种（入口无关不变量）；此处为 REST 入口的纵深防线，幂等重注册已满额的目录无副作用
    resolver.resolve("tool_registry_service").register_all()

    # 注册统一异常处理器（:116 exception_metrics 接线——Story 7-2 Subtask 1.3
    # 裁定清偿：端口注册面可用即一行接线，异常遥测激活）
    register_exception_handlers(app, metrics=resolver.resolve("exception_metrics"))

    from src.application.use_cases.role_management import RoleService
    from src.interfaces.api.auth import create_auth_router

    app.include_router(
        create_auth_router(
            auth_service=resolver.resolve("auth_service"),
            role_service=RoleService(
                role_repo=resolver.resolve("role_repo"),
                user_role_repo=resolver.resolve("user_role_repo"),
            ),
        )
    )
    from src.interfaces.api.monitoring import create_metrics_router

    app.include_router(
        create_metrics_router(metrics_port=resolver.resolve("metrics")),
        prefix="/api/v1/system",
    )
    from src.interfaces.api.audit import create_audit_router

    app.include_router(
        create_audit_router(
            get_audit_service=lambda: resolver.resolve("audit_service"),
            get_audit_repository=lambda: resolver.resolve("audit_repo"),
        )
    )
    from src.interfaces.api.crawler import create_crawler_router

    app.include_router(create_crawler_router())
    # equilibrium_security 不挂载（3 失效 impl——OD-6/7-2-DF3 等保接线专项）

    # ------------------------------------------------------------------
    # 新增路由族（Story 7-2——system/document/tool/agent/plan/checkpoint/archive）
    # ------------------------------------------------------------------
    from src.interfaces.api.accessibility import create_accessibility_router
    from src.interfaces.api.agents import create_agents_router
    from src.interfaces.api.archive_query import create_archive_query_router
    from src.interfaces.api.checkpoints import create_checkpoints_router
    from src.interfaces.api.documents import create_documents_router
    from src.interfaces.api.health_dashboard import create_health_dashboard_router
    from src.interfaces.api.plans import create_plans_router
    from src.interfaces.api.system import create_system_router
    from src.interfaces.api.tool_execution import create_tool_execution_router

    app.include_router(create_system_router())
    app.include_router(create_health_dashboard_router())
    app.include_router(create_accessibility_router())
    app.include_router(create_documents_router())
    app.include_router(create_tool_execution_router())
    app.include_router(create_agents_router())
    app.include_router(create_plans_router())
    app.include_router(create_checkpoints_router())
    app.include_router(create_archive_query_router())
    # 运行时 OpenAPI 集中生成器挂接（Story 7-6——保持 FastAPI setup() 对 /openapi.json 的惰性调用契约与缓存语义；
    # 文档开关 GATEWAY_DOCS_ENABLED=false 时四条文档路由仍不注册，既有开关语义不变）
    schema_cache: dict[str, dict[str, Any]] = {}

    def _openapi(**kwargs: Any) -> dict[str, Any]:
        if not schema_cache:
            schema_cache["document"] = build_openapi_schema(app)
        return schema_cache["document"]

    setattr(app, "openapi", _openapi)
    return app
