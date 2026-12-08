# Story 7.4: 健康度仪表盘（基础设施组件健康·Agent 健康度·真实 Token 消耗与成本·检索延迟·OpenTelemetry Trace 输出）

**Status:** `ready-for-dev`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→重构循环，禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。
> 来源：`epics_v1.0.md:2735-2775`（Story 7.4，FR-CP-03——`prd.md:2109`）、`prd.md:725-729`（陈工的运维监控场景）与 `prd.md:1133-1141`（运维监控要求）、`architecture.md:166-186`（§1.4 关键架构指标）与 `architecture.md:2687-2703`（§14.4 可观测性设计）、`interface-design.md:1497-1503`（§8.2.10 系统管理端点）、`interface-design.md:561-563`（§4.3 `sisys system health` 与 `monitor`）与 `interface-design.md:1845-1888`（§16 可观测性与监控）、Story 1-19 的集成承诺（`stories/1-19-cost-metrics-basic.md:35-37`）、台账前置项 `7-1-DF2`（`deferred-work.md:450`）、`7-2-OD-9`（`stories/7-2-rest-api-interface.md:756`）、`7-3-OD-7`/`OD-11`/`OD-13`（`deferred-work.md:593`、`:597`、`:598`）与事件消费基建锚位（`deferred-work.md:170`）。六项立项裁定已落档（2026-12-08，用户授权代理对标业界实践自行裁定——见 Dev Notes「立项裁定」）：四项维持推荐项，两项改判——Token 账本改为逐次调用明细、事件与异常面板纳入（新增 AC-12）。

---

## 📖 Story 描述

**As a** 运维工程师,
**I want** 一个可经 API 与 CLI 查看的健康度仪表盘——一次请求给出基础设施组件的实时健康、各 Agent 的生命周期状态与评估分数、真实 Token 消耗与成本、检索延迟分位数、事件发件箱积压与异常计数,
**So that** 我不必连进数据库或逐个服务探活就能判断系统是否在正常运行、哪个组件或 Agent 出了问题、事件是否积压、成本与检索性能是否在目标之内，并且同一组指标经 OpenTelemetry Trace 进入既有的追踪管道。

### 业务价值

- **履行 FR-CP-03（P0）与 Story 1-19 的集成承诺**：1-19 明写「健康度仪表盘显示 Token 消耗趋势和成本统计（Story 7.4 集成）」（`stories/1-19-cost-metrics-basic.md:35`、`:37`），至今无承载面
- **让「系统运行状态」第一次可被程序化读取**：六个基础设施组件的实时健康与探测耗时、各 Agent 的状态与失败原因、检索延迟分位数、今日与本月的 Token 与成本——此前唯一的系统端点是零依赖的存活探测（只证明进程活着）
- **在数据源头收口三处「指标恒 0 或数据被丢弃」的存量缺口**：LLM 响应里的真实用量被解析后丢弃、检索入口从不计时、组件探活能力散落在各连接管理器且口径不一——仪表盘展示的每一个数字都有真实数据源，没有估算值
- **补齐运维看板的「错误」与「饱和」两个维度**（RED 方法的 E、SRE 四大黄金信号的 errors 与 saturation）：发件箱各状态行数与最老待发布行的年龄、待处理死信数、进程启动以来的异常计数——`PostgreSQLOutboxRepository.count_by_status()` 的注释早已写明它是「SQL 巡检的正式替代，供 CLI/metrics 消费」，本 Story 第一次给它接上消费方
- **给运维一个不靠 SQL 巡检的入口**：台账里已有「短期 ops 可用 SQL 巡检 pending 数」这类权宜做法（`deferred-work.md:170`）；本 Story 交付的 `sisys system health` 与 `sisys system monitor` 同时清偿 7-1 缓交的 system 辅助命令组（`7-1-DF2`）
- **指标经 OpenTelemetry Trace 输出**（epics AC 的 And 子句）：仪表盘构建发射结构化 span，复用 Story 5.7 的追踪端口与 Phoenix 管道，不新增追踪基础设施

### 立项调研事实（2026-12-08 实测，Story 编写依据）

1. **健康端点是零依赖存活探测**：`GET /api/v1/system/health` 恒返回 `{"status": "ok", "version": …}`，不连任何存储（`src/interfaces/api/system.py:43-51`）；没有独立的 liveness/readiness 端点（归 7-3-OD-13 的 k3s 专项）。
2. **指标端点只有 Prometheus 文本面**：`GET /api/v1/system/metrics` 经 `metrics` 端口 `collect()` 返回（`src/interfaces/api/monitoring.py:19-64`），网关透传但限制来源网段（`src/domain/services/gateway_route_policy.py:277-288`）；无 yaml 契约（`7-2-DF7`）。
3. **全仓没有延迟度量**：`src/` 内无任何 Histogram 或 Summary 指标（`Histogram`、`Summary(` 零命中）；`MetricsPort` 只有计数、Gauge 与读取方法（`src/application/ports/metrics_port.py:12-92`），无通用计数器与直方图（7-3-OD-11）；`sisys_agent_sessions_active`、`sisys_task_queue_length`、`sisys_events_processing_rate`、`sisys_cache_hit_rate` 四个 Gauge 全仓没有生产写入方——`record_sessions`/`record_queue_length`/`update_processing_rate`/`record_event_processed` 只有 `metrics_port_impl.py:59-89` 的转发实现。
4. **Token 与成本指标链路不通电**：`record_token_usage`/`record_cost` 的唯一调用方是 `CostMetricsListener.on_routing_decided`（`src/application/event_handlers/cost_metrics_handler.py:103-109`）；该处理器在 bootstrap 里完成订阅注册（`src/composition_root.py:3841-3877`），但派发消息的监听循环全仓无人拉起（`DualChannelEventBus.start`/`RedisEventBus.start` 零调用——`src/infrastructure/config/metrics.py:75-80` 的诚实注记；台账锚位 `deferred-work.md:170`）。结论：`sisys_token_prompt_total`、`sisys_cost_total_cny` 等指标在运行进程中恒为 0。
5. **链路里的 Token 本身是估算值**：`RoutingDecided` 携带的 tokens 来自 `StaticTokenEstimator`（本地固定 256/512、云端固定 512/1024，`src/infrastructure/monitoring/static_token_estimator.py:26-31`）。
6. **真实用量在 LLM 边界被丢弃**：`LLMResponse.usage`（`src/domain/ports/llm_client.py:113-125`）由 `_parse_llm_response` 从响应提取（`src/infrastructure/external_services/llm/litellm_llm_client.py:514-532`），`generate`（`:541-616`）与 `structured_generate`（`:618` 起）两条路径都经它解析；除构造点外全仓没有读取 `.usage` 的代码。`LLMConfig` 没有路由或调用者维度（`llm_client.py:23-43`）。`LitellmLLMClient` 在 `src/` 内只有一个构造点——`llm_client` 端口工厂（`composition_root.py:2278-2291`），其余消费方（如 `entity_extraction_llm`，`:2325-2336`）都经该端口取客户端。
7. **成本汇总只有进程内实现且无消费方**：`RoutingDecisionLogRepository.query_cost_summary(start_time, end_time, route_type=None) -> CostSummary`（`src/domain/ports/routing_decision_log_repository.py:58`）注册为 InMemory（`composition_root.py:1050-1058`，内存上限 1000 条、TTL 24 小时、重启归零），调用方只有其单测。
8. **成本计算领域服务已就位**：`CostCalculator.calculate(consumption, route_type, model)`，`route_type` 取 `local`/`cloud`（`src/domain/services/cost_calculator.py:57-70`）；端口 `cost_calculator`（`composition_root.py:1774`）。
9. **检索入口不打点**：`HybridSearchService.search`（`src/application/services/hybrid_search_service.py:71-116`）与 `LayeredRetrievalService.search_top_down`/`search_bottom_up`（`src/application/services/layered_retrieval_service.py:124`、`:197`；`retrieve` 委托 `search_top_down`，`:117-122`）没有任何计时；`CacheMetricsPort.record_cache_latency` 的样本只进一个不可查询的 deque（`src/application/ports/cache_metrics_port.py:47`）。组合根注册：`hybrid_search_service` v1.1.0（`composition_root.py:1894-1911`，interface 绑定具体类）、`layered_retrieval_service` v1.0.0（`:1971-1984`）；两者的契约测试只锁 `spec.interface`、module 与生命周期（`tests/contracts/test_port_contract_search_services.py:71-119`、`tests/contracts/test_port_contract_layered_retrieval.py:24-62`），不锁构造参数。两个服务的存量单测按位置参数构造（`tests/unit/application/test_hybrid_search_service.py`、`tests/unit/application/services/test_layered_retrieval_service.py`）。
10. **缓存指标端口有读面**：`CacheMetricsPort` 的 `hit_rate`/`cache_hits_total`/`cache_misses_total`/`estimated_tokens_saved` 可直接读取（`cache_metrics_port.py:29-56`），语义缓存中间件已向它写入（`src/application/services/semantic_cache_middleware.py`，端口注册 `composition_root.py:1918-1927`）。
11. **Agent 状态可按 ID 读、不可枚举**：`AgentRepository` 只有 `save`/`get_by_id`/`delete`/`exists`（`src/domain/ports/agent_repository.py:42-78`），唯一实现是 `RedisAgentRepository`（键 `sisys:agent:{agent_id}`，Hash 单 field `latest`，`src/infrastructure/storage/redis/redis_agent_repository.py:6-8`、`:86`、`:105`；`scan_iter` 的用例先例在 `redis_adapter.py:71-74`）。端口契约测试断言 `REQUIRED_METHODS` 四方法与版本 `v1.0.0`（`tests/contracts/test_port_contract_agent_repository.py:53`、`:69-70`）。Agent 状态值域为 IDLE/RUNNING/WAITING/COMPLETED/FAILED，带 `failure_reason`（`src/domain/entities/agent.py:29`、`:61-70`）。
12. **评估分数可只读取得，但恢复式接口带副作用**：评估快照以 `agent-evaluation-{agent_id}` 为会话键（`EVALUATION_SESSION_PREFIX`，`src/application/ports/agent_checkpoint.py:55`）；`snapshot_repository.load(session_id) -> CheckpointSnapshot | None`（`src/domain/ports/snapshot_repository_protocol.py:28`）加 `CheckpointWithEvaluation.from_snapshot` 纯转换（`agent_checkpoint.py:216-217`）可无副作用读出；`AgentCheckpointPort.restore` 是「恢复式语义——非只读查询」（`:297-300` docstring，会把窗口灌回记录器内存）。`EvaluationCheckpoint` 七字段含四个分数（`:69-100`）。
13. **组件探活能力参差**：PostgreSQL、Redis、Qdrant、Neo4j 四个连接管理器实现 `ConnectionManager.health_check() -> bool`（`src/domain/ports/connection_manager.py:20`；`postgresql_manager.py:111`、`redis_manager.py:70`、`qdrant_manager.py:63`、`neo4j_manager.py:65`），组合根以 `postgresql_connection_manager`/`redis_connection_manager`/`qdrant_connection_manager`/`neo4j_connection_manager` 四个端口注册（`composition_root.py:148-213`）；MinIO 的 `health_check` 是同步方法且 `MinIOManager` 不是注册端口（`src/infrastructure/storage/minio/minio_manager.py:101`；`l4_object` 工厂内联构造 `BucketManager`，`composition_root.py:380-424`）；RabbitMQ 发布器没有 health_check，只有私有 `_connection.is_closed`（`src/infrastructure/messaging/rabbitmq_publisher.py:35`、`:106`），连接参数取自 `RabbitMQConfig`（`src/infrastructure/config/rabbitmq.py:61-68`）；云端 LLM 的 `CloudHealthChecker.check()` 超时 30 秒（`src/infrastructure/external_services/llm/cloud_health_checker.py:31`——1-17 AC-5）。
14. **既有 `HealthCheckPort` 语义不同**：`HealthCheckPort.check() -> bool`（`src/domain/ports/health_check.py`，端口 `cloud_health_checker`——`composition_root.py:1699-1717`）是 UDMR 云端模型可用性的布尔判定，没有组件身份、耗时与失败详情。
15. **span 通道**：`AgentTracingPort.create_span(name, attributes) -> AbstractContextManager[SpanHandle | None]`（`src/application/ports/agent_tracing.py:70-89`），实现 `PhoenixTracer(config=None, tracer_provider=None)`（`src/infrastructure/monitoring/phoenix_tracer.py:84`），`PHOENIX_TRACING_ENABLED` 缺省 false 时无可用 tracer 来源即 yield None；span 名与属性键的单一真源是 `SpanNames`/`SpanAttributeKeys`（`agent_tracing.py:105-140`）；接线函数 `wire_agent_tracing()`（`src/infrastructure/config/agent_tracing.py:15`，`composition_root.py:3381-3383`）。OTel 只有 Trace SDK，没有 MeterProvider（`src/infrastructure/monitoring/otel_config.py:167-263`）。验收观察 span 的既有通道：场景级 `TracerProvider + SimpleSpanProcessor + InMemorySpanExporter` 经真实 `PhoenixTracer(...).initialize()`，加文件级 autouse 双复位 `PhoenixTracer.reset_for_testing()`（`tests/acceptance/test_acceptance_phoenix_tracer.py:28-37`、`:123-129`）。
16. **查询聚合面的直接先例是 6-8 高管视图**：DTO 住 `src/application/ports/executive_view.py`（frozen dataclass、`available`/`degraded` 哨兵、负计数抛 242），`ExecutiveViewService` 以 keyword-only 构造注入四个依赖、段级独立容错「单源异常只把该段标 degraded、视图不抛」、模块级纯函数 `derive_health` 做状态推导（`src/application/services/executive_view_service.py:67-153`）；用例 `GetExecutiveViewUseCase`（`src/application/use_cases/get_executive_view.py:18-48`）；两个端口 SINGLETON 注册（`composition_root.py:2128-2157`）。「查询面零事件」是 6-7 至 6-10 的既定口径族（`deferred-work.md:170` 各 Task 0 处置注记）。
17. **网关准入**：缺省规则对全域要求认证（`gateway_route_policy.py:349-359`）；admin 门由网关规则的 `required_role="admin"` 与路由函数体内的 `has_any_role("admin")` 双向对账（`tests/unit/architecture/test_arch_api_gateway.py:240-272`，admin 辅助函数先例 `src/interfaces/api/audit.py:122-135`）；具名规则计数被锁在「10 条具名规则 + 1 条缺省规则」（`tests/unit/domain/services/test_gateway_route_policy.py:203-207`）；运行时认证矩阵 `_PROTECTED_OPERATIONS` 是手写常量，路由增删须同步（`tests/unit/interfaces/api/test_app.py:163-224`，对账 `:285-297`）；系统内唯一的特权角色名是 `admin`。响应 CSP `default-src 'none'`（`src/interfaces/api/middleware/api_gateway.py:64`）会压制 `/api/v1` 下任何页面脚本。
18. **路由与装配先例**：新路由文件平铺在 `src/interfaces/api/`（7-2 OD-4）；工厂 `create_*_router(...)` 加 `_lazy` 三级获取（`src/interfaces/api/plans.py:171-193`）；挂载于 `create_app()`（`src/entrypoints/api_app.py:154-168`）；interfaces 层不得 import infrastructure 与组合根（`.importlinter:78-84`）。
19. **openapi 现状**：`openapi: "3.1.0"`（`docs/api/openapi.yaml:7`），path 不带 `/api/v1`（servers 已含）；`/system/health` 条目在 `:2013-2027`，豁免面显式 `security: []`、受保护操作 `security: - OAuth2: []`；7-3 新增的 `DomainErrorResponse` 在 `:2826`；7-2 契约测试以 `_REST_FAMILY_PREFIXES` 防止新端点漏登记（`tests/contracts/test_api_contract_rest_api.py:186-198`、`:430-433`，其中 system 族只有 `/api/v1/system/health` 一条）。
20. **CLI 现状**：`sisys system health`/`monitor` 不存在——`create_cli_app` 只挂六个模块（`src/interfaces/cli/main.py:54-66`，`_MODULE_GROUPS` 为空），7-1 明示缓交（`7-1-DF2`，归宿「7-4/后续」）。命令样板是 `commands/archive_commands.py:20-52`（`CommandContext` + `execute_command`，`controllers/base.py:68-94`）加控制器 `resolve(PORT_NAME)` → `asyncio.run(...)`（`controllers/archive_controller.py:19-35`）；全局参数经共享注解声明（`_params.py:28-45`）；表格格式化器对嵌套值只做 `str()` 展平（`formatters/table_formatter.py:18-23`）。7-1 的「12 命令 / 13 消费对」口径是其 AC-5 表的 SSOT（`tests/contracts/test_port_contract_unified_cli.py:24-60`、`:124-130`）；框架测试只断言六模块在 `--help` 可见（非排他，`tests/unit/interfaces/cli/test_cli_framework.py:51-58`）。
21. **持久化样板**：迁移文件 `deploy/postgresql/alembic/versions/018_brand_templates.py`（`revision = "018"`、`down_revision = "017"`，只增不改）；ORM 模型住 `src/infrastructure/storage/postgresql/models/`（`Base` 取自 `models/outbox.py`，`models/brand_template.py:14`）；仓储住 `src/infrastructure/storage/postgresql/repository/`，会话双模式——有请求 session 用 `get_session()`，没有时经注入的 `session_factory` 走 `session_context`（`repository/brand_template_repository.py:117-125`；outbox 同款 `src/infrastructure/messaging/outbox/outbox_repository.py:78-97`）。
22. **Prometheus 注册表是进程级资源**：`BusinessMetricsCollector()` 构造即向默认 REGISTRY 注册指标，二次构造抛 Duplicated timeseries，`build_metrics_port` 以模块级实例缓存对齐生命周期（`src/infrastructure/config/metrics.py:62-115`）；`MetricsAggregator.collect()` 等于 `generate_latest(默认 REGISTRY)` 加事件指标文本（`src/infrastructure/monitoring/aggregator.py:98-119`）——注册到默认 REGISTRY 的新指标自动出现在 `/api/v1/system/metrics`。
23. **测试载体约束**：验收用 `@scenario` 显式逐场景绑定并带「feature 场景数 == 绑定数」对账用例，禁用 `scenarios()`（`tests/acceptance/test_acceptance_api_gateway.py:1746`、`:1926-1937`）；HTTP 级验收用 `httpx.AsyncClient(transport=ASGITransport(app, client=…))` 跑在文件级共享事件循环上（`:93-133`、`:206-244`），不用 `TestClient`；验收与集成禁用替身与 `unittest.mock`，计数断言用手写薄包装与哨兵（用户裁定 2026-12-08，`tests/integration/test_integration_api_gateway.py:421-468`）；验收 conftest 按文件名关键词自动打服务 marker（`tests/acceptance/conftest.py:110`、`:138`——文件名 `health_dashboard` 不含任何关键词，marker 须显式挂）；`tests/e2e/` 只有 `__init__.py`，全仓没有 `e2e` marker 的使用。验收清理 PG 行的先例是按精确键删除（`test_acceptance_api_gateway.py:333`、`tests/acceptance/test_acceptance_agent_isolation.py:197`）。
24. **依赖版本**（`pyproject.toml`）：fastapi `^0.111.0`（`:16`）、pydantic `^2.5.2`（`:49`）、opentelemetry-api/sdk/exporter-otlp `^1.21.0`（`:89-91`，锁定 1.44.0）、prometheus-client `^0.21.1`（`:92`）、pytest-bdd `^8.0.0`（`:122`）——本 Story 零新增运行时依赖。
25. **部署面没有可视化承载**：仓内无前端工程、无静态资源挂载；compose 栈没有 Prometheus/Grafana；k3s 应用以 `SISYS_ENTRYPOINT_MODE=placeholder` 运行（`deploy/kubernetes/apps/sisys/base/deployment.yaml:83`）。Grafana 看板 JSON 与 Prometheus 清单都不在 kustomization 资源列表内。
26. **文档现状与强制契约**：`architecture.md:2174` 的 `system_routes.py`、`:2077` 的 `settings.py`、`:2342-2343` 的 `collect_metrics.py`/`check_health.py`、`README.md:136` 的 `sisys system doctor` 均与仓库不符（存量漂移，本 Story 只修订与自身交付面直接相关的条目）；`architecture.md:155-160` 写「禁止 infrastructure import application」，而 `.importlinter` 强制的是 domain 零外依赖（`:8`）、interfaces→application→domain 层序（`:45`）与三层互不反向依赖（`:54`、`:63`、`:78`），既有基础设施模块普遍 import application 端口（如 `src/infrastructure/monitoring/metrics_port_impl.py:10`）——本 Story 以强制契约为准。
27. **发件箱的运维读面已有半成品**：`PostgreSQLOutboxRepository.count_by_status() -> dict[str, int]`（`src/infrastructure/messaging/outbox/outbox_repository.py:208-215`）按状态分组计数，注释写明「运维巡检面——D11-a 清偿……SQL 巡检的正式替代，供 CLI/metrics 消费」；但它只在实现类上——领域端口 `OutboxRepository` 只有 `save`/`get_unpublished`/`mark_published`/`mark_pending`/`mark_failed`/`cleanup_old_published_records`（`src/domain/ports/outbox.py:24-71`），`InMemoryOutboxRepository` 也没有这个方法（`src/infrastructure/messaging/outbox/inmemory_outbox.py:22`）；端口契约测试的 `REQUIRED_METHODS` 锁四个方法（`tests/contracts/test_port_contract_repositories.py:176-181`）；端口注册 `outbox_repo` v1.0.0、SINGLETON、已注入 `session_factory`（`composition_root.py:625-639`）。发件箱轮询间隔缺省 1 秒（`src/infrastructure/messaging/outbox/outbox_processor.py:38`），轮询器只在 REST 进程的 lifespan 启动（`src/entrypoints/api_app.py:39-40`）——CLI 与心跳路径没有轮询宿主，待发布行会累积（`deferred-work.md:170`）。
28. **死信读面未上升为端口、PG 实现无会话回退**：`DeadLetterQueue` 只有 `enqueue`/`dequeue`（`src/domain/ports/dead_letter_queue.py:21-23`）；`PostgresDeadLetterQueue` 有 `count_pending()`（`postgres_dead_letter_queue.py:258`）与 `get_by_status()`（`:226`），但 `_session` 只取请求 session、没有 `session_factory` 回退（`:136-138`）；该 Protocol 在组合根没有任何注册（`DeadLetterQueue` 零命中）；`InMemoryDeadLetterQueue` 不继承 Protocol，只有 `__len__`（`src/infrastructure/messaging/inmemory_dead_letter_queue.py:14-40`）。表 `dead_letter_queue` 的状态值域为 pending/processed/error（`postgres_dead_letter_queue.py:13-28`）。
29. **异常计数是进程生命周期的累计值**：`ExceptionMetricsPort` 只有 `record_exception`（`src/application/ports/exception_metrics_port.py:18-25`）；实现 `ExceptionMetricsImpl.collect_as_dict()` 返回以「类型」或「类型:异常码」为键的计数字典（`src/infrastructure/logging/exception_metrics_impl.py:34`、`:73-79`），重启归零、没有时间窗口；适配器 `ExceptionMetricsAdapter` 持有私有的实现实例并委托（`src/infrastructure/monitoring/exception_metrics_adapter.py:13-34`），以 `exception_metrics` SINGLETON 注册（`composition_root.py:942-950`）；适配器单测只用 `hasattr` 检查 `record_exception`（`tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py:70-73`）。
30. **端口扩方法的两类联动点**：显式继承 `OutboxRepository` 的测试替身有三处——`ConcreteOutboxRepository`（`tests/unit/domain/ports/test_outbox_repository.py:37`）与两个 `FailingOutboxRepository`（`tests/integration/test_integration_layer_collaboration.py:77`、`:112`），全仓没有对 `OutboxRepository` 的 `isinstance` 判定，端口加读方法对它们零影响；`DeadLetterQueue` 则不同——`test_protocol_is_runtime_checkable` 以 `isinstance(InMemoryDeadLetterQueue(), DeadLetterQueue)` 断言（`tests/unit/infrastructure/messaging/test_idempotency_retry.py:245-248`，`runtime_checkable` 按方法存在性判定），端口加 `count_pending` 后 `InMemoryDeadLetterQueue` 必须同步实现，否则该用例必红。

---

## ✅ Acceptance Criteria 验收标准

### AC-1: 健康度仪表盘聚合视图

**Given** 系统正在运行，请求方具备 `admin` 角色
**When** 请求 `GET /api/v1/system/dashboard`
**Then** 响应 200，响应体是一次仪表盘快照：`generated_at`（UTC，ISO 8601）、`status`（`healthy`/`degraded`/`unhealthy`）、`build_degraded` 与六个数据段 `components`、`agents`、`latency`、`tokens`、`cache`、`events`——每段恒含 `available` 与 `degraded` 两个哨兵键
**And** 任一数据源失败时只有对应段降级（`available=false`、`degraded=true`、`error_code` 为该失败的领域异常码），其余段照常返回，响应仍为 200；全部数据源失败时 `status` 不得为 `healthy`
**And** `cache` 段取自语义缓存的真实计数（`cache_metrics` 端口）：`hit_rate`、`hits`、`misses`、`estimated_tokens_saved`

**验证标准/Validation Criteria:**
- [ ] 全量装配下 admin 请求 200，六段键与两个哨兵齐全（验收）
- [ ] PostgreSQL 指向未监听端口后：`tokens.available == false`、`tokens.degraded == true`、`status == "unhealthy"`，HTTP 仍 200（验收）
- [ ] Redis 指向未监听端口后服务级直调：`agents.available == false`、`agents.degraded == true`（验收——该形态下 HTTP 面被网关的限流存储依赖挡住，见 7-3 AC-7）
- [ ] 样本数为 0 时 `latency` 段的 `sample_count == 0`，四个分位数与 `within_target` 均为 null（验收）
- [ ] 段级容错逐段成立：六个数据段各注入一种失败（`events` 段按三个子源分别注入），只有对应段降级（单测）
- [ ] 响应不缓存：经网关的响应带 `Cache-Control: no-store`（7-3 既有头，验收断言）

### AC-2: 基础设施组件健康

**Given** 六个组件探测已装配——PostgreSQL、Redis、Qdrant、MinIO、Neo4j、RabbitMQ
**When** 构建仪表盘
**Then** 六个探测并发执行，`components.items` 恰含这六个组件，各给出 `name`、`critical`、`status`（`healthy`/`unhealthy`）、`latency_ms`（非负）与 `detail`（失败时为失败类别名）
**And** 单个探测超过 2 秒按不健康处理（`detail` 为 `timeout`）；探测抛异常按不健康处理（`detail` 为异常类名）；`detail` 不含主机、端口、凭据或连接串
**And** 系统状态由组件健康推导：任一关键组件（PostgreSQL、Redis、RabbitMQ）不健康 → `unhealthy`；只有非关键组件（Qdrant、MinIO、Neo4j）不健康 → `degraded`
**And** 探测不改变被探测组件的状态——RabbitMQ 探测用独立短连接（不复用发布器连接），其余探测调用各连接管理器自己的 `health_check()`

**验证标准/Validation Criteria:**
- [ ] 六个组件名集合恒等于期望，健康环境下六项皆 `healthy` 且 `latency_ms >= 0`（验收）
- [ ] Neo4j 指向未监听端口后经 HTTP：`neo4j` 为 `unhealthy`、`status == "degraded"`、200（验收）
- [ ] RabbitMQ 指向未监听端口后经 HTTP：`rabbitmq` 为 `unhealthy`、`status == "unhealthy"`、200（验收）
- [ ] 超时路径：挂起的探测在 2 秒后被判 `unhealthy` 且 `detail == "timeout"`（单测，超时阈值经策略对象注入为小值）
- [ ] 异常路径：探测抛出领域异常 → `unhealthy`，`detail` 为异常类名（单测）
- [ ] `detail` 不含配置中的主机、端口与口令（单测：构造含口令的配置，断言结果对象与日志不出现该口令）
- [ ] 探测并发：六探测总耗时约等于最慢探测的耗时而非各探测耗时之和（单测：注入带延迟的 `AsyncMock(spec=ComponentProbePort)`）

### AC-3: Agent 健康度

**Given** Redis 中存在状态有效期内的 Agent 实例
**When** 构建仪表盘
**Then** `agents.items` 列出这些 Agent（按 `updated_at` 降序，至多 200 个）：`agent_id`、`name`、`role`、`status`（IDLE/RUNNING/WAITING/COMPLETED/FAILED）、`health`（FAILED → `unhealthy`，其余 `healthy`）、`failure_reason`、`updated_at`，以及最近一次评估的 `overall_score`、`hallucination_score`、`context_relevance`、`confidence_accuracy`（无评估记录时为 null）
**And** `agents.active_sessions` 等于状态为 RUNNING 或 WAITING 的 Agent 数，`failed_count` 等于 FAILED 数，`max_sessions` 为 10（architecture.md §1.4 的 MVP 并发 Agent 会话数）
**And** 评估分数经只读通道取得（`snapshot_repository.load` 加 `from_snapshot` 纯转换），仪表盘不调用带副作用的 `AgentCheckpointPort.restore`
**And** 枚举经 `AgentRepository.list_all`（端口扩展，v1.0.0 → v1.1.0）：Redis `SCAN` 匹配 `sisys:agent:*` 后逐键读取，单条损坏跳过并记日志，不因一条坏数据让整段失败

**验证标准/Validation Criteria:**
- [ ] 创建 RUNNING 与 FAILED 两个真实 Agent 后，两者的 `status`、`health` 与 `failure_reason` 逐字段相等（验收）
- [ ] 活跃会话计数等于响应中 RUNNING 与 WAITING 的 Agent 条目数，`failed_count` 等于 FAILED 条目数，`max_sessions == 10`（验收——内部一致性断言，不做跨场景相对计数）
- [ ] 经真实 `agent_checkpoint.record` 写入一条评估后，四个分数逐值相等（验收）
- [ ] 无评估记录的 Agent 四个分数为 null（验收，取 FAILED Agent 样本）
- [ ] `list_all`：键集合、`limit` 上界、损坏条目跳过、Redis 故障包装 `StorageError`（单测 + 真实 Redis 集成）
- [ ] 端口契约同步：`REQUIRED_METHODS` 含 `list_all`、版本 `v1.1.0`、`compatibility` 含 `v1.0.0`（契约测试）
- [ ] 仪表盘服务与用例模块不依赖 `AgentCheckpointPort`（架构测试 AST）

### AC-4: Token 消耗与成本（真实用量）

**Given** LLM 调用经 `LitellmLLMClient` 返回带 `usage` 的响应
**When** 响应解析成功（`generate` 与 `structured_generate` 两条路径）
**Then** 本次调用写入逐次调用明细账本（PostgreSQL 表 `token_usage_log`，一次 LLM 调用一行：发生时刻、实际模型名、路由类型、调用类型 `generate`/`structured_generate`、`prompt_tokens`/`completion_tokens`/`total_tokens`、按调用时单价算出的成本、调用耗时；以独立短事务提交——不随请求事务回滚），成本按 `CostCalculator` 计算；同一份用量转发到既有 `metrics.record_token_usage`/`record_cost`（Prometheus 计数器自此有真实写入方）
**And** 路由类型按模型是否属于 UDMR 启用中的云端模型判定（是 → `cloud`，否 → `local`）；入账失败只记警告日志，不影响 LLM 调用的返回值与异常
**And** 仪表盘 `tokens` 段的窗口由 SQL 对明细聚合得到（小时桶 × 模型 × 路由类型）：`today` 与 `month` 两个窗口的 `calls`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`cost_cny`，最近 24 个小时桶的 `trend`，按模型拆分的 `by_model`，以及三个窗口的起始时刻；日界与小时截断按 UTC 计算（日界时区显式固定为单一值——理由见 DC-10）
**And** 明细是成本数据的真相源——保留全部逐次记录，任何维度的统计都能从明细重算；应用重启后今日与本月合计不回退

**验证标准/Validation Criteria:**
- [ ] 经真实账本写入 3 条记录（本场景唯一的模型名）后，`by_model` 中该模型两个路由类型的合计逐值相等，`today` 与 `month` 各列等于 `by_model` 的逐列之和（验收——内部一致性断言）
- [ ] 当前小时桶的 `trend` 增量等于写入量，`trend` 恰 24 个桶且按小时升序（验收）
- [ ] 真实 LLM 一次调用后该模型的 `calls` 递增 1（验收；LLM 端点不可达时 `pytest.skip`——接线本身由单测与集成测试无条件承载）
- [ ] `generate` 与 `structured_generate` 各调用一次记录器，参数取自解析后的 `usage`、实际模型名、调用类型与调用耗时（单测）
- [ ] 记录器抛出任意异常时 `generate` 仍正常返回（单测）
- [ ] 账本真实 PG：两次 `record` 落两行明细、同一小时的两次调用聚合为同一小时桶且合计翻倍、跨小时分桶、`query` 的时间范围是半开区间 `[start, end)`、`start >= end` 抛 `ValidationError`（201）、PG 故障包装 `StorageError`（103）（集成）
- [ ] 明细可追溯：窗口内逐次行数等于写入次数（集成——按本场景唯一模型名直查明细表核对，不为此新增读面）
- [ ] 记录器 → 账本 → 既有 `metrics` 计数器的整链：真实 PG + 真实记录器 + 手工构造的 `LLMResponse`，账本行与 `sisys_token_prompt_total` 同步增加（集成）
- [ ] 迁移 `019` 在 head 链上：`upgrade head` 后表存在、`occurred_at` 索引在位且列与 ORM 模型一致（集成）

### AC-5: 检索延迟

**Given** `hybrid_search_service` 与 `layered_retrieval_service` 的工厂已注入延迟度量端口
**When** `HybridSearchService.search`、`LayeredRetrievalService.search_top_down` 或 `search_bottom_up` 被调用（成功或失败）
**Then** 调用耗时（`time.perf_counter`）记入进程内滑动窗口（10 分钟、至多 2048 个样本），并同步观测到 Prometheus 直方图 `sisys_operation_duration_seconds{operation}`；操作名 `retrieval.hybrid` 与 `retrieval.layered` 是常量单一真源
**And** `latency` 段对两个操作各给出 `operation`、`sample_count`、`p50_ms`、`p95_ms`、`p99_ms`、`max_ms`、`window_seconds`、`target_p95_ms`（800——architecture.md §1.4 的 MVP 检索延迟目标）与 `within_target`（无样本时 null）
**And** 分位数定义为 nearest-rank：窗口内样本升序排序后取第 `ceil(q × n)` 个

**验证标准/Validation Criteria:**
- [ ] 真实检索调用一次后，`retrieval.layered` 的 `sample_count` 恰递增 1、`retrieval.hybrid` 至少递增 1（验收——不经旁路的接线证据）
- [ ] 已知样本集的 `p50`/`p95`/`p99`/`max` 精确值（验收·服务级 + 单测，含 n=1、n=2、全等样本、样本滑出窗口四种形态）
- [ ] 样本超出窗口后不再计入（单测，时钟注入）
- [ ] 检索延迟超出目标时 `status == "degraded"`（验收·服务级）
- [ ] 失败路径同样记样本且异常原样上抛（单测：内层抛 `HybridSearchError` → 样本数 +1、异常透传）
- [ ] 未注入端口时零行为变化：两个服务的存量单测零改动全绿
- [ ] `/api/v1/system/metrics` 文本含 `sisys_operation_duration_seconds_bucket` 与 `_count`（集成）
- [ ] 直方图边界取 `Histogram.DEFAULT_BUCKETS`，与 OTel semconv 的 ExplicitBucketBoundaries 逐值相等（单测锁——防两侧演进后静默分叉）

### AC-6: 指标经 OpenTelemetry Trace 输出

**Given** 全局 TracerProvider 已由追踪开关或注入通道就位
**When** 构建仪表盘
**Then** 发射一个根 span `health_dashboard`，属性取值与同一快照的响应体同源：`health.status`、`health.build_degraded`、`health.failed_components`、`agents.active`、`agents.failed`、`retrieval.hybrid.p95_ms`、`retrieval.layered.p95_ms`、`token.today.total_tokens`、`token.month.total_tokens`、`token.month.cost_cny`、`cache.hit_rate`、`events.outbox_pending`、`events.outbox_oldest_pending_age_seconds`、`events.dead_letters_pending`、`events.exception_total`（不可用的段与子源其属性不写入）
**And** 每个组件探测一个子 span `health.probe`（`health.component`、`health.component_status`、`health.latency_ms`），每个数据段一个子 span `health.section.<段名>`（`health.section.available`、`health.section.degraded`）；span 名与属性键登记在 `SpanNames`/`SpanAttributeKeys`
**And** 追踪未启用（无可用 tracer 来源，`create_span` yield None）时仪表盘照常返回；span 写入失败不影响构建结果

**验证标准/Validation Criteria:**
- [ ] 经真实 `PhoenixTracer(...).initialize()` 加 `InMemorySpanExporter` 的全量装配请求：根 span 恰 1 个、`health.probe` 恰 6 个、`health.section.*` 恰 6 个，属性逐值与响应体相等（验收）
- [ ] 全局 provider 未 set：请求 200 且 exporter 无 span（验收）
- [ ] `create_span` yield None 的分支被覆盖且结果与可用分支一致（单测）
- [ ] 键字符串单一真源：新增键的字面值被字面断言锁定（单测，防拼写漂移）
- [ ] 属性值类型符合 OTel 契约（str/bool/int/float，None 不写入）（单测）

### AC-7: 访问控制与网关准入

**Given** 端点 `GET /api/v1/system/dashboard` 已挂载，并在网关路由表登记具名规则 `system-dashboard`（需认证、`admin`、标准限流档与标准请求体档）
**When** 未携带令牌 / 非 admin 用户 / admin 用户请求
**Then** 依次为 401（`EXCEPTION_205`，`WWW-Authenticate: Bearer`）/ 403（`EXCEPTION_204`，`context.stage == "role_routing"`）/ 200
**And** 路由函数体内保留 admin 判定（纵深防御），与网关规则双向对账

**验证标准/Validation Criteria:**
- [ ] 三类请求的端到端断言（验收；错误体断言 `error.code`、`error.context` 与 `request_id`，响应头 `X-Error-Code`、`X-Request-ID`）
- [ ] 运行时认证矩阵：`_PROTECTED_OPERATIONS` 增 `("GET", "/api/v1/system/dashboard")`，对账用例全绿
- [ ] admin 门对账：路由级判定与网关 `required_role == "admin"` 的操作集合双向相等
- [ ] 缺省路由表：具名规则 11 条 + 缺省 1 条，ID 唯一；`system-dashboard` 与任何规则无同优先级路径重叠
- [ ] 透传面不变：仍恰为 5 个操作，`_AUTH_EXEMPT_PATHS` 零改动
- [ ] 7-3 的 admin 门与透传面对账用例零改动全绿

### AC-8: CLI 触点

**Given** `sisys system` 命令组已挂载，含 `health` 与 `monitor` 两个命令
**When** 执行 `sisys system health [--format json|table|pretty]` 或 `sisys system monitor [--format …]`
**Then** 命令直接经端口解析器调用仪表盘用例（不走 HTTP）：`health` 的输出含六个组件名与各自状态；`monitor` 的 `json` 输出完整快照，`table` 与 `pretty` 输出摘要行（系统状态、不健康组件数、活跃会话、检索 P95、今日 Token、缓存命中率、发件箱待发布数、死信待处理数）
**And** `--yes`/`--dry-run`/`--mock` 遵守 7-1 的既有短路契约（`--dry-run` 不装配不执行，`--mock` 返回 mock DTO）；`--format` 非法值退出码 2；`sisys system --help` 与两条命令的 `--help` 退出码 0

**验证标准/Validation Criteria:**
- [ ] `system health --format table` 退出 0 且输出六组件名（验收，进程内直调 `main_cli.main`）
- [ ] `system monitor` 三种格式各退出 0，`json` 可解析且含 `status`（验收）
- [ ] `--dry-run` 与 `--mock` 短路输出（验收）
- [ ] `--help` 可达与 `--format` 非法值退出码（单测）
- [ ] 命令-端口消费对 `("system health", "health_dashboard_use_case")`、`("system monitor", "health_dashboard_use_case")` 注册可达（契约测试）
- [ ] 7-1 的 12 命令 / 13 消费对契约文件零改动全绿

### AC-9: 性能与并发

**Given** 六个组件健康，admin 令牌有效
**When** 连续请求仪表盘（预热后采样）与 20 路并发请求
**Then** 仪表盘数据刷新延迟 P95 < 500ms（epics 的性能条目；阈值乘并行因子 `SISYS_TEST_PARALLELISM`，集成测试承载）
**And** 20 路并发查看全部 2xx——epics「API 可用性≥99%」在本 Story 的验证口径即该场景的成功率（可用性比率本身不可在测试中证明，口径同 7-3-OD-10）

**验证标准/Validation Criteria:**
- [ ] 20 路并发全部 200，响应体均为合法快照（验收）
- [ ] 预热后采样的 P95 小于 500ms × 并行因子（集成）
- [ ] 单次构建对 PostgreSQL 的往返次数有上界：账本聚合 2 次 + 发件箱 2 次 + 死信 1 次 = 5 次查询（集成，手写计数薄包装断言）

### AC-10: API 契约与向后兼容

**Given** `docs/api/openapi.yaml` 新增 `/system/dashboard`
**When** 运行契约测试
**Then** yaml 通过 OpenAPI 3.1 校验；path 的 `security` 为 `OAuth2: []`，200 引用 `HealthDashboardResponse`，401 与 403 引用 `DomainErrorResponse`；yaml 与 `create_app().openapi()` 的结构对账零差异；验收取得的真实响应实例通过该 schema 的 jsonschema 校验
**And** 既有系统端点零变化：`/api/v1/system/health` 与 `/api/v1/system/metrics` 的响应不变，`/api/v1/system` 下的既有路径集合只多出 `dashboard`

**验证标准/Validation Criteria:**
- [ ] yaml 合法性、安全声明、响应引用、`operationId`（契约测试）
- [ ] yaml 与运行时结构对账（契约测试）
- [ ] 真实响应实例的 jsonschema 校验（验收）
- [ ] 既有两端点行为不变（验收）
- [ ] 7-2 的 `test_api_contract_rest_api.py` 零改动全绿

### AC-11: 架构与接线

**Given** 本 Story 交付的六边形四层代码
**When** 运行架构验证测试
**Then** 四层落点成立——领域值对象、三个基础端口与分位数纯函数在 domain；DTO 族、应用端口、聚合服务与用例在 application；滑动窗口、账本仓储、记录器、探测适配器在 infrastructure；路由、响应模型、CLI 命令与控制器在 interfaces；注册与装配在组合根与 `create_app()`
**And** interfaces 层新增文件零 infrastructure/composition_root import；domain 新增文件零第三方依赖；新增模块之间模块级 import 无环
**And** 查询面零事件、零副作用：仪表盘服务、用例、路由与控制器不依赖事件发布，不调用任何写方法；`configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 零 diff；存量 Gauge 不被仪表盘代写

**验证标准/Validation Criteria:**
- [ ] 分层守护（AST：新增 interfaces 文件 import 白名单；domain 新增文件第三方 import 零命中）（架构测试）
- [ ] 端口 SSOT：七个新注册端口与四个端口的方法扩展（`agent_repository`、`outbox_repo`、`dead_letter_queue`、`exception_metrics`）的注册、版本、生命周期、owner、interface 与 resolve 可达（契约测试）
- [ ] 链路接线断言清单逐项由归属测试承载（见 Task 0 的清单表）
- [ ] 零事件：四个模块 AST 零 `EventPublisher`/`publish`/`subscribe`（验收 + 架构测试）；`_FROZEN_EVENT_COUNT` 与事件通道映射的既有守护零变化（全量回归）
- [ ] 零副作用：服务与用例模块 AST 零写方法调用（按属性名精确匹配 `record`/`save`/`publish`/`enqueue`/`delete`/`set`/`set_nx`/`set_with_ttl`/`hset`——`set_attribute` 不在列）（验收 + 架构测试）
- [ ] 新增模块判环 + 判环器自检（架构测试）

### AC-12: 事件积压与异常计数

**Given** 系统正在运行（事件发件箱、死信队列与异常计数都是真实数据源）
**When** 构建仪表盘
**Then** `events` 段给出：`outbox.counts_by_status`（发件箱各状态行数——`pending`/`published`/`failed`/`archived` 中实际出现者）、`outbox.oldest_pending_age_seconds`（最老待发布行的年龄；无待发布行时 null）、`dead_letters_pending`（待处理死信数）、`exceptions.total` 与 `exceptions.by_code`（进程启动以来经 `exception_metrics` 记录的异常，按领域异常码聚合；无异常码的归入 `UNCODED`）
**And** 三个子源各自容错：任一子源失败只把该子源字段置 null 并令 `events.degraded=true`；三个子源全部失败才 `available=false`
**And** 系统状态推导增两条规则：`dead_letters_pending > 0` → `degraded`（死信需人工处置）；`oldest_pending_age_seconds` 超过 `DashboardPolicy.outbox_stale_seconds`（缺省 300 秒——发件箱轮询间隔 1 秒的三百倍，发布链路停滞的保守判据）→ `degraded`
**And** 读面一律经端口：发件箱经 `OutboxRepository.count_by_status()` 与 `oldest_pending_at()`（PG 实现已有前者、本 Story 上升到端口并补 `InMemoryOutboxRepository`），死信经 `DeadLetterQueue.count_pending()`（为该 Protocol 首次注册端口 `dead_letter_queue`），异常经 `ExceptionMetricsPort.collect_as_dict()`

**验证标准/Validation Criteria:**
- [ ] 写入 N 条真实待发布事件后，`outbox.counts_by_status["pending"]` 相对增量不少于 N 且最老待发布年龄非负（验收）
- [ ] 入队一条真实死信后经 HTTP：`events.dead_letters_pending` 相对增量恰为 1（验收）。「死信待处理 → degraded」规则由规则表单测承载——共享库里其他场景遗留的死信或超期待发布行会让状态在入队前已是 degraded，端到端的状态翻转断言没有判别力，验收不构造
- [ ] 经真实 `exception_metrics` 记录 N 次后，`exceptions.by_code` 中该异常码相对增量恰为 N（验收）
- [ ] 积压超期规则：注入时钟使最老待发布年龄超过阈值 → `degraded`（单测——验收不构造：需要回填 `created_at`）
- [ ] 子源容错：三个子源各注入一种失败（单测）
- [ ] 端口扩展的契约同步：`OutboxRepository`（`count_by_status`/`oldest_pending_at`，v1.0.0 → v1.1.0）、`DeadLetterQueue`（`count_pending`；新注册 `dead_letter_queue`）、`ExceptionMetricsPort`（`collect_as_dict`，v1.0.0 → v1.1.0）（契约测试）
- [ ] `InMemoryDeadLetterQueue` 同步实现 `count_pending`——`test_protocol_is_runtime_checkable` 的 `isinstance` 断言保持绿（回归）
- [ ] 无请求 session 的 CLI 路径：发件箱与死信读面经各自的 `session_factory` 回退执行（集成）

---

## 🏗️ SDD+TDD 融合开发

> ⚠️ **关键约束：** 每个 Task 必须独立完成完整的 TDD 循环（红→绿→重构），禁止将测试编写与代码实现分离到不同 Task。

### SDD 规范定义（Task 0 — 必选前置）

> **执行顺序：** Task 0 必须在所有实现 Task 之前完成。SDD 规范是后续 TDD 测试的输入来源。

#### 领域事件 Schema (Domain Events)
- [ ] 本 Story **不新增领域事件**（纯查询聚合面——6-7 至 6-10「双向皆无」先例族的第五连）：`src/domain/events/` 零变化；`configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 零 diff；事件计数与事件契约的既有守护零变化
- [ ] epics 的「指标通过 OpenTelemetry Trace 输出」由 span 承载（AC-6），不经事件总线；事件消费基建的锚位（`deferred-work.md:170`）不因本 Story 触发
- [ ] 事件定义使用标准库（既有口径不变）；本 Story 不触碰事件文件，无需校验

#### 数据模型 (Data Models)

**领域值对象**（`src/domain/value_objects/`，标准库 frozen dataclass，零第三方依赖）：

| 值对象 | 模块 | 字段 | 不变量（违例抛 `EntityValidationError`，EXCEPTION_242） |
|--------|------|------|--------------------------------------------------------|
| `HealthStatus` | `health_status.py` | `HEALTHY`/`DEGRADED`/`UNHEALTHY`/`UNKNOWN`（`str, Enum`） | — |
| `ComponentSpec` | `component_health.py` | `name`、`display_name`、`critical: bool` | `name` 非空小写标识符 |
| `COMPONENTS` | 同上 | 六个 `ComponentSpec` 的元组（组件清单单一真源） | `postgresql`/`redis`/`rabbitmq` 为关键，`qdrant`/`minio`/`neo4j` 非关键；名唯一 |
| `ComponentProbeResult` | 同上 | `component`、`status`、`latency_ms: float \| None`、`detail: str = ""` | `latency_ms` 非负；`healthy` 时 `latency_ms` 非 None |
| `LatencyWindow` | `latency.py` | `window_seconds: int`、`max_samples: int` | 两者为正 |
| `LatencySnapshot` | 同上 | `operation`、`sample_count`、`p50_ms`/`p95_ms`/`p99_ms`/`max_ms: float \| None`、`window_seconds` | `sample_count` 非负；为 0 时四个分位数为 None，大于 0 时均非 None |
| `TokenUsageRecord` | `token_usage.py` | `consumption: TokenConsumption`（**复用既有值对象** `token_consumption.py`——非负与合计不变量由其守护，不重复定义 tokens 三元组）、`model`（非空）、`route_type`（`local`/`cloud`）、`call_kind`（`generate`/`structured_generate`）、`latency_ms`（非负 int——该次 LLM 调用的端到端耗时）、`cost_cny`（非负 float——按调用时单价计算，写入后不随价目变更改写）、`occurred_at`（带时区 datetime） | `model` 非空、`route_type` 与 `call_kind` 取值域、`latency_ms`/`cost_cny` 非负、`occurred_at` 带时区 |
| `TokenUsageQuery` | 同上 | `start`、`end`（带时区）、`model: str \| None`、`route_type: str \| None` | 带时区；`start < end` 违例抛 `ValidationError`（EXCEPTION_201——应用层输入校验） |
| `TokenUsageBucket` | 同上 | `hour_start`、`model`、`route_type`、`calls`、`consumption: TokenConsumption`、`cost_cny` | 计数非负 |
| `TokenUsageTotals` | 同上 | `calls`、`consumption: TokenConsumption`、`cost_cny` | 非负 |
| `TokenUsageSummary` | 同上 | `buckets: tuple[TokenUsageBucket, ...]`、`totals: TokenUsageTotals` | `totals` 等于 `buckets` 逐列合计 |

**领域纯函数**：`percentile(values: Sequence[float], q: float) -> float`（`src/domain/services/latency_percentiles.py`）——nearest-rank：升序排序后取第 `ceil(q × n)` 个（下标 `ceil(q × n) − 1`）；`values` 为空或 `q` 不在 `(0, 1]` 抛 `EntityValidationError`（242）。自写而不取现成：标准库 `statistics.quantiles` 的切点定义（exclusive/inclusive）不是 nearest-rank，numpy 在领域层禁入。

**应用层读侧 DTO**（`src/application/ports/health_dashboard.py`，frozen dataclass——6-8 高管视图同层同风格）：

| DTO | 字段 | 不变量 |
|-----|------|--------|
| `AgentHealth` | `agent_id`、`name`、`role`、`status`、`health: HealthStatus`、`failure_reason`、`updated_at`、`overall_score`/`hallucination_score`/`context_relevance`/`confidence_accuracy: float \| None` | `agent_id` 非空 |
| `AgentsSection` | `items`、`active_sessions`、`failed_count`、`max_sessions`、`available`、`degraded`、`error_code: str \| None` | 计数非负 |
| `ComponentsSection` | `items: tuple[ComponentProbeResult, ...]`、`available`、`degraded`、`error_code` | — |
| `LatencyStat` | `operation`、`sample_count`、`p50_ms`/`p95_ms`/`p99_ms`/`max_ms`、`window_seconds`、`target_p95_ms`、`within_target: bool \| None` | `within_target` 为 None 当且仅当 `p95_ms` 为 None |
| `LatencySection` | `items: tuple[LatencyStat, ...]`、`available`、`degraded`、`error_code` | — |
| `TokenTrendPoint` | `hour_start`、`calls`、`total_tokens` | 非负 |
| `ModelTokenUsage` | `model`、`route_type`、`calls`、`total_tokens`、`cost_cny` | 非负 |
| `TokenUsageSection` | `today`/`month: TokenUsageTotals`、`trend: tuple[TokenTrendPoint, ...]`、`by_model: tuple[ModelTokenUsage, ...]`、`today_start`/`month_start`/`trend_start`、`available`、`degraded`、`error_code` | — |
| `CacheSection` | `hit_rate`、`hits`、`misses`、`estimated_tokens_saved`、`available`、`degraded`、`error_code` | `hit_rate` 在 `[0, 1]` |
| `OutboxBacklog` | `counts_by_status: dict[str, int]`（只含实际出现的状态键）、`oldest_pending_age_seconds: float \| None` | 计数非负；年龄非负 |
| `ExceptionCounts` | `total: int`、`by_code: dict[str, int]`（键为领域异常码；无码异常归 `UNCODED`） | 非负；`total` 等于 `by_code` 之和 |
| `EventsSection` | `outbox: OutboxBacklog \| None`、`dead_letters_pending: int \| None`、`exceptions: ExceptionCounts \| None`、`available`、`degraded`、`error_code: str \| None` | 计数非负 |
| `HealthDashboard` | `generated_at`、`status: HealthStatus`、`build_degraded`、`components`、`agents`、`latency`、`tokens`、`cache`、`events` | — |

**聚合策略**：`DashboardPolicy`（`src/application/services/health_dashboard_service.py`，frozen dataclass，缺省值即规格，不读环境变量）——`probe_timeout_seconds=2.0`、`token_trend_hours=24`、`max_agents=200`、`max_agent_sessions=10`（architecture.md §1.4 MVP 并发 Agent 会话）、`retrieval_p95_target_ms=800.0`（architecture.md §1.4 MVP 检索延迟 P95）、`outbox_stale_seconds=300.0`（发件箱轮询间隔 1 秒的三百倍——最老待发布行超过该年龄判发布链路停滞）；「今日/本月」与小时截断的日界时区固定为 UTC（不设参数——DC-10）；延迟窗口 `LatencyWindow(600, 2048)` 归延迟度量实现的工厂。

- [ ] 模型定义位于 `src/domain/value_objects/`（领域值对象）与 `src/application/ports/health_dashboard.py`（读侧 DTO），领域层零第三方依赖
- [ ] ORM 模型 `TokenUsageLogModel`（`src/infrastructure/storage/postgresql/models/token_usage.py`，`Base` 取自 `models/outbox.py`，`models/__init__.py` 导出）：表 `token_usage_log`，**一次 LLM 调用一行**——`usage_id`（UUID 主键）、`occurred_at`（`DateTime(timezone=True)`，非空）、`model`（`String(128)`）、`route_type`（`String(16)`）、`call_kind`（`String(32)`）、`prompt_tokens`/`completion_tokens`/`total_tokens`/`latency_ms`（`BigInteger`）、`cost_cny`（`Numeric(18, 6)`）；索引 `ix_token_usage_log_occurred_at`（窗口聚合的访问路径）；CHECK 约束：四个整数列非负、`cost_cny >= 0`、`route_type IN ('local', 'cloud')`、`call_kind IN ('generate', 'structured_generate')`
- [ ] 迁移 `deploy/postgresql/alembic/versions/019_token_usage_log.py`（`revision = "019"`、`down_revision = "018"`；只增 migration，downgrade 对称删表）
- [ ] Pydantic 响应模型（`src/interfaces/api/health_dashboard.py`，R4 响应格式化）：与 DTO 逐字段对应的 `…Response` 模型族，顶层 `HealthDashboardResponse`；JSON 字段名与 DTO 字段名逐一相同（snake_case），`None` 序列化为 `null`

#### 统一端口定义注册与管理 (Port Contract)
- [ ] 端口契约定义位于 `src/domain/ports` 与 `src/application/ports`
- [ ] 端口注册中心位于 `src/domain/ports/registry.py`，所有端口必须登记为 `PortSpec`
- [ ] 端口实现仅可在 `src/composition_root.py` 统一注册，禁止业务代码直接实例化具体实现
- [ ] 端口解析器位于 `src/domain/ports/resolver.py`，业务代码只通过抽象解析实现
- [ ] 端口契约门禁位于 `src/domain/ports/contract_gate.py`，端口变更必须通过兼容性检查
- [ ] 端口契约测试通过（`tests/contracts/test_port_contract_health_dashboard.py`）
- [ ] 接口命名符合单一职责，禁止同义接口重复定义
- [ ] 端口具备唯一名称、版本、owner、兼容策略
- [ ] 跨模块调用仅依赖抽象接口，不直接依赖实现类
- [ ] 端口变更配套契约测试与兼容性检查
- [ ] 禁止在服务文件中本地定义 Protocol / Port 抽象

#### 端口契约清单执行约束（强制）
- [ ] 本模板中的端口清单是唯一事实源（Single Source of Truth）
- [ ] 禁止新增未登记端口，禁止语义重复端口，禁止未同步更新 registry / resolver / contract test
- [ ] 每个端口必须同时具备 contract、registry、resolver、contract test、owner、version
- [ ] 未通过 Contract Gate 的端口变更不得进入实现 Task

**端口契约清单（SSOT）**

| 端口名 | 版本 | 接口 | 实现 | 生命周期 | owner | 说明 |
|--------|------|------|------|----------|-------|------|
| `latency_metrics`（新增） | v1.0.0 | `LatencyMetricsPort`（`src/domain/ports/latency_metrics.py`） | `SlidingWindowLatencyMetrics`（`src/infrastructure/monitoring/latency_metrics.py`；工厂 `build_latency_metrics`，`src/infrastructure/config/latency_metrics.py`） | SINGLETON | monitoring-team | 操作耗时样本的进程内滑动窗口与分位数读取 |
| `token_usage_ledger`（新增） | v1.0.0 | `TokenUsageLedgerPort`（`src/domain/ports/token_usage_ledger.py`） | `PostgreSQLTokenUsageLedger`（`src/infrastructure/storage/postgresql/repository/token_usage_ledger_repository.py`；工厂 `build_token_usage_ledger`，`src/infrastructure/config/token_usage.py`） | SINGLETON | monitoring-team | 逐次 LLM 调用的用量与成本明细账本（L2 持久化；仪表盘窗口经 SQL 聚合） |
| `llm_usage_recorder`（新增） | v1.0.0 | `LLMUsageRecorder`（具体类，接口绑定自身类型——`sparse_search_service` 先例） | 同模块 `src/infrastructure/monitoring/llm_usage_recorder.py`；工厂 `build_llm_usage_recorder`（`src/infrastructure/config/token_usage.py`） | SINGLETON | monitoring-team | LLM 响应用量 → 成本计算 → 账本 + Prometheus 计数器 |
| `component_health_probes`（新增） | v1.0.0 | `tuple`（内置类型——`PortSpec.interface` 的类型标注是 `Type`，泛型别名不入参；元素契约是 `ComponentProbePort`） | 工厂 `build_component_probes`（`src/infrastructure/config/health_dashboard.py`）返回六个探测适配器（`src/infrastructure/monitoring/component_probes.py`） | SINGLETON | platform | 六个基础设施组件的探测适配器元组（顺序与 `COMPONENTS` 一致） |
| `health_dashboard_service`（新增） | v1.0.0 | `HealthDashboardPort`（`src/application/ports/health_dashboard.py`） | `HealthDashboardService`（`src/application/services/health_dashboard_service.py`） | SINGLETON | platform | 六段编排（含 `events` 段三子源）、段级容错、状态推导、span 发射 |
| `health_dashboard_use_case`（新增） | v1.0.0 | `GetHealthDashboardUseCase`（具体类） | `src/application/use_cases/get_health_dashboard.py` | SINGLETON | platform | REST 与 CLI 的统一消费入口 |
| `agent_repository`（既有，`composition_root.py:3090-3107`） | v1.0.0 → v1.1.0（追加方法，兼容变更；`compatibility=("v1.0.0",)`） | `AgentRepository`（追加 `list_all`） | `RedisAgentRepository`（追加 `list_all`） | SCOPED（不变） | platform（不变） | Agent 枚举 |
| `outbox_repo`（既有，`:625-639`） | v1.0.0 → v1.1.0（追加两个读方法，兼容变更） | `OutboxRepository`（`src/domain/ports/outbox.py`，追加 `count_by_status` 与 `oldest_pending_at`） | `PostgreSQLOutboxRepository`（`count_by_status` 已在 `:208-215`，补 `oldest_pending_at` 与两方法的独立会话回退）；`InMemoryOutboxRepository`（`inmemory_outbox.py`）同步补两方法 | SINGLETON（不变） | messaging-team（不变） | `events` 段的发件箱读源 |
| `dead_letter_queue`（**新注册**——为既有 Protocol 首次注册） | v1.0.0 | `DeadLetterQueue`（`src/domain/ports/dead_letter_queue.py`，追加 `count_pending`） | `PostgresDeadLetterQueue`（`src/infrastructure/messaging/outbox/postgres_dead_letter_queue.py:125`；`count_pending` 已在 `:258`——构造器补可选 `session_factory` 供该方法回退）；`InMemoryDeadLetterQueue` 同步补 `count_pending` | SINGLETON | messaging-team | `events` 段的死信读源（写侧仍由消费基建专项接线） |
| `exception_metrics`（既有，`:942-950`） | v1.0.0 → v1.1.0（追加读方法，兼容变更） | `ExceptionMetricsPort`（`src/application/ports/exception_metrics_port.py`，追加 `collect_as_dict`） | `ExceptionMetricsAdapter`（委托——实现类 `ExceptionMetricsImpl.collect_as_dict` 已在 `:73-79`） | SINGLETON（不变） | monitoring-team（不变） | `events` 段的异常计数读源 |
| `hybrid_search_service`（既有，`:1894-1911`） | 不变（接口不变，工厂增注 `latency_metrics`） | `HybridSearchService` | 同类，构造器追加可选依赖 | SCOPED（不变） | search-team（不变） | 检索打点接线位 |
| `layered_retrieval_service`（既有，`:1971-1984`） | 不变 | `LayeredRetrievalPort` | `LayeredRetrievalService`，构造器追加可选依赖 | SCOPED（不变） | search-team（不变） | 检索打点接线位 |
| `llm_client`（既有，`:2278-2291`，v1.1.0） | 不变（接口不变） | `LLMClientPort` | `LitellmLLMClient`，构造器追加可选依赖 `usage_recorder` | SINGLETON（不变） | foundation-team（不变） | 用量捕获接线位 |
| `metrics`（既有，`:932-940`） | 不变 | `MetricsPort` | — | SINGLETON | — | 记录器转发 `record_token_usage`/`record_cost` |
| `cost_calculator`（既有，`:1774`） | 不变 | `CostCalculator` | — | SINGLETON | — | 记录器的成本计算 |
| `cache_metrics`（既有，`:1918-1927`） | 不变 | `CacheMetricsPort` | — | SINGLETON | — | 仪表盘 `cache` 段的读源 |
| `snapshot_repository`（既有，`:985`） | 不变 | `SnapshotRepositoryProtocol` | — | SCOPED | — | Agent 评估快照的只读通道 |
| `agent_tracing`（既有，`:3358`） | 不变（接口不变；`SpanNames`/`SpanAttributeKeys` 增键） | `AgentTracingPort` | `PhoenixTracer` | SINGLETON | — | span 发射通道 |
| 四个 `*_connection_manager`（既有，`:148-213`） | 不变 | `ConnectionManager` | `RedisManager`/`PostgreSQLManager`/`QdrantManager`/`Neo4jManager` | SINGLETON | — | 四个探测的探活执行者 |

**设计规则 R1–R4 的落点**：R1 领域层统一抽象基础端口——新增三个基础端口 `ComponentProbePort`、`LatencyMetricsPort`、`TokenUsageLedgerPort` 均定义在 `src/domain/ports/`（与 7-3 的 `RateLimiterPort`/`InjectionDetectorPort` 同口径；既有 `MetricsPort` 族位于 application/ports 属存量形态，迁层不在本 Story，登记 OD-13）；R2 具体应用端口组合基础端口——`HealthDashboardPort` 的实现以构造注入组合三个新基础端口与既有的 `AgentRepository`、`CacheMetricsPort`、`SnapshotRepositoryProtocol`、`AgentTracingPort`，以及 `events` 段的三个既有端口 `OutboxRepository`、`DeadLetterQueue`、`ExceptionMetricsPort`（只扩展读面，不新增同义端口；组合不继承：聚合服务只需要各端口的方法面，对外不暴露它们）；R3 基础设施层实现端口——滑动窗口度量、账本仓储、用量记录器、六类探测适配器各为实现类，后端可替换为同类技术的其他实现（账本可换存储、度量可换算法、探测可换探活方式）；R4 接口层适配——REST 路由把 DTO 转为响应模型并施加 admin 门，CLI 命令把 DTO 摊平为三格式输出，二者都不含策略与算法。

**`ComponentProbePort` 方法契约**

| 成员 | 语义 | 约束 |
|------|------|------|
| `component: ComponentSpec`（属性） | 被探测组件的身份与关键性 | 与 `COMPONENTS` 中的同名项相等 |
| `async def probe(self) -> ComponentProbeResult` | 执行一次探活并返回结果 | 探测实现自身不设超时（超时权威在聚合服务，见下）；被探测方返回失败 → `UNHEALTHY`；抛出的异常原样上抛，由聚合服务转为结果；`detail` 只写失败类别名，不含主机、端口、凭据 |

- 超时权威：`HealthDashboardService` 对每个 `probe()` 施加 `asyncio.wait_for(…, timeout=DashboardPolicy.probe_timeout_seconds)`；超时 → `UNHEALTHY` + `detail="timeout"`。唯一例外是 RabbitMQ 探测——它自带等于该预算的连接超时并自行失败（不依赖外层取消，避免半开连接泄漏）。经 `asyncio.to_thread` 执行的同步探测在线程中不可取消——超时后结果丢弃、线程自然结束，不在事件循环上留下悬挂任务
- 适配器三类：`ConnectionManagerComponentProbe`（包装四个连接管理器的 `health_check()`）、`SyncCallComponentProbe`（MinIO——同步 `health_check()` 经 `asyncio.to_thread` 执行）、`RabbitMQComponentProbe`（以 `aio_pika.connect` 建独立短连接后立即关闭——不复用发布器的长连接）

**`LatencyMetricsPort` 方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `def record(self, operation: str, duration_seconds: float) -> None` | 同步记录一次耗时样本 | `duration_seconds` 非负、`operation` 非空（违例抛 242）；线程安全；窗口与样本上限由实现的构造参数 `LatencyWindow` 决定；同时观测到 Prometheus 直方图 `sisys_operation_duration_seconds{operation}`（桶取 `Histogram.DEFAULT_BUCKETS`）；度量组件自身故障不得影响主链——实现内部吞掉存储类异常并记警告日志 |
| `def snapshot(self, operation: str) -> LatencySnapshot` | 返回窗口内的分位数快照 | 只统计 `now − window_seconds` 之内的样本；分位数经领域纯函数 `percentile` 计算（毫秒） |

- 操作名常量住端口模块（`LatencyOperations.HYBRID_RETRIEVAL = "retrieval.hybrid"`、`LAYERED_RETRIEVAL = "retrieval.layered"`）——检索服务（写入方）与聚合服务（读取方）共用同一真源
- 进程级单例：直方图注册到 Prometheus 默认 REGISTRY，重复构造抛 Duplicated timeseries——`build_latency_metrics` 以模块级实例缓存（`build_metrics_port` 同款，`src/infrastructure/config/metrics.py:62-115`）；需要独立实例的单测向构造器传入私有 `CollectorRegistry()`

**`TokenUsageLedgerPort` 方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def record(self, record: TokenUsageRecord) -> None` | 追加一行逐次调用明细 | 纯 `INSERT`（无 Upsert、无热桶竞争）；PG 故障包装 `StorageError`（EXCEPTION_103，`cause` 链保留）。**会话策略——始终经注入的 `session_factory` 走独立短事务**（`session_context`），不并入请求事务：用量在 LLM 调用返回时已实际发生，不得随请求成败回滚。这是与 `brand_template_repository` 双模式先例的刻意差异；`session_factory` 是构造器的必填参数（组合根恒注入），无「无工厂」回退分支 |
| `async def query(self, query: TokenUsageQuery) -> TokenUsageSummary` | 对 `[start, end)` 内的明细做 SQL 聚合，返回小时桶与合计 | 半开区间；`start >= end` 抛 `ValidationError`（201）；单条聚合查询——`GROUP BY` 小时截断（`date_trunc('hour', occurred_at AT TIME ZONE 'UTC')`）× `model` × `route_type`，`calls = COUNT(*)`、tokens 与成本为 `SUM`；合计由仓储对桶逐列求和得出（`TokenUsageSummary` 的合计不变量由构造守卫）；无数据时 `buckets=()`、`totals` 全 0；结果按 `hour_start` 升序、同小时按 `model`/`route_type` 字典序；会话策略同 `record`；访问路径走 `ix_token_usage_log_occurred_at` |

**`OutboxRepository` 追加的读方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def count_by_status(self) -> dict[str, int]` | 发件箱各状态的行数 | 只读；PG 实现既有（`outbox_repository.py:208-215`，本 Story 上升到端口）；有请求 session 时复用，没有时经注入的 `session_factory` 走独立会话（CLI 与后台路径——与 `save` 的回退同款）；PG 故障包装 `StorageError`；`InMemoryOutboxRepository` 同步实现 |
| `async def oldest_pending_at(self) -> datetime \| None` | 最老待发布行的 `created_at`；无待发布行返回 None | 只读；单条 `SELECT MIN(created_at) … WHERE status = 'pending'`；**只返回时间戳，不算年龄**——年龄由聚合服务以其单时间锚（`clock`）派生，与 `generated_at` 同锚；会话与异常包装同上 |

**`DeadLetterQueue` 追加的读方法契约**：`async def count_pending(self) -> int`——`status = 'pending'` 的死信条数；PG 实现既有（`postgres_dead_letter_queue.py:258-267`），构造器追加可选 `session_factory`，**仅该方法**在无请求 session 时回退独立会话（`enqueue`/`dequeue` 等既有方法的会话形态不动——它们的消费基建归专项）；`InMemoryDeadLetterQueue` 以 `len` 同步实现（`isinstance` 判定依赖方法存在性，见事实 30）；PG 故障包装 `StorageError`。

**`ExceptionMetricsPort` 追加的读方法契约**：`def collect_as_dict(self) -> dict[str, int]`——进程启动以来按「异常类型」或「异常类型:异常码」为键的累计计数（实现类 `exception_metrics_impl.py:73-79` 既有，适配器补委托）；同步方法；不重置计数、不加时间窗口（窗口化的错误率归可观测性专项）。聚合服务把键拆成异常码（无码归 `UNCODED`）并求和为 `total`。

**`HealthDashboardPort` 方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def build_dashboard(self) -> HealthDashboard` | 构建一次六段聚合快照 | 永不因数据源失败抛出（段级容错：失败段 `available=False`；`events` 段按子源容错——子源抛出的非领域异常同样只把类型名写入 `error_code`）；`asyncio.CancelledError` 原样上抛；查询面零副作用——不写业务存储、不发布事件、不代写 Gauge；单次构建对 PostgreSQL 的往返有上界：账本聚合 2 次 + 发件箱 2 次 + 死信 1 次 |

**`AgentRepository.list_all` 方法契约**：`async def list_all(self, *, limit: int = 200) -> list[Agent]`——Redis `SCAN` 匹配 `build_key("agent", "*")`，逐键读 `latest` 并重建实体；`limit` 取 `1..1000`（越界抛 242）；单条损坏（JSON 或字段不可解析）跳过并记警告日志，计数入返回值之外的日志；Redis 故障包装 `StorageError`；返回顺序不约定（排序归聚合服务）。

**`LLMUsageRecorder` 方法契约**：`async def record(self, response: LLMResponse, config: LLMConfig, *, call_kind: str, duration_seconds: float) -> None`——`call_kind` 取 `generate`/`structured_generate`（由客户端的调用路径给出），`duration_seconds` 为该次 LLM 调用端到端耗时（客户端以 `time.perf_counter` 围绕网络调用测得）；`response.usage` 缺失或两个 tokens 任一为 `None` 时直接返回（不入账、不告警）；路由类型 = `response.model or config.model` 命中 UDMR 启用中的云端模型名集合 → `cloud`，否则 `local`；成本 = `CostCalculator.calculate(TokenConsumption(...), route_type, model)`（按调用时单价）；先写账本再转发 `metrics.record_token_usage`/`record_cost`；自身任何异常由调用方（LLM 客户端）捕获并记警告——记录器内部不吞异常（单一捕获点在客户端，便于断言）。

#### 领域异常契约 (Domain Exception Contract)

> **原则**：异常是领域契约的一部分。本 Story 新增/修改的领域异常必须在 Task 0 中完成设计，禁止在实现 Task 中临时定义。
> **适用范围：** 本清单仅针对定义在 `src/domain/exceptions/` 下、继承自 `DomainError`（别名 `BaseException`）的**领域异常**。
> **不在本清单范围：** FastAPI/Pydantic 框架原生异常、第三方 SDK 原始异常（由 `ErrorMapper` 映射）。
> **禁止 `raise ValueError`：** 所有验证失败均使用领域异常体系。
> 完整检查清单与全量异常分类详见 [`sisys-uni-exception-design.md §3.12`](../../../docs/architecture/sisys-uni-exception-design.md#312-异常注册检查清单)。

- [ ] 归属模块与基类 — **本 Story 不新增异常类**（「不新增同义异常」纪律——现有类的语义足以覆盖全部失败形态）：

| 场景 | 异常（既有） | code | HTTP | 抛出位置与 `context` |
|------|--------------|------|------|----------------------|
| 值对象不变量违例（负耗时、负 tokens、空操作名、`limit` 越界、naive 时间戳、空样本求分位数） | `EntityValidationError` | EXCEPTION_242 | 400 | 值对象 `__post_init__` 与 `percentile` |
| 账本时间范围非法（`start >= end`） | `ValidationError`（`business_exceptions.py:17-21`） | EXCEPTION_201 | 400 | `TokenUsageQuery.__post_init__`（应用层输入校验口径） |
| 账本 PG 读写失败、Agent 枚举的 Redis 故障、发件箱与死信读面的 PG 故障 | `StorageError`（`system_exceptions.py:31`） | EXCEPTION_103 | 500 | 仓储实现包装（`cause` 链保留）；聚合服务捕获后只把异常码写入该段 `error_code` |
| 路由级 admin 门 | `PermissionDeniedError`（`business_exceptions.py:38`） | EXCEPTION_204 | 403 | 路由函数体内 |
| 网关认证失败 | `AuthenticationError`（`business_exceptions.py:45`） | EXCEPTION_205 | 401 | 网关共享认证依赖 |
| 网关角色路由拒绝 | `PermissionDeniedError` | EXCEPTION_204 | 403 | 网关服务，`context.stage="role_routing"` |

- [ ] 唯一编码分配 — 零新增编码；`_code_ranges.py`、`src/domain/exceptions/__init__.py`、`EXCEPTION_HTTP_MAP` 零改动（既有 6 类映射不变）
- [ ] 构造器参数设计 — 仓储包装 `StorageError` 时保留 `cause`；聚合服务不把原始异常消息写入响应（`error_code` 只含异常码）
- [ ] 消息安全性审查 — 响应体与 span 属性不含连接串、口令、内部堆栈；探测 `detail` 只含失败类别名（`timeout` 或异常类名）
- [ ] 编码注册 — 不适用（零新增类）
- [ ] 导出完整性 — 不适用
- [ ] 测试覆盖 — 既有门禁保持全绿：`poetry run pytest tests/unit/domain/exceptions/ -v`、`poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`
- [ ] BDD 验收场景 — 异常路径纳入 Edge Cases（401、403、数据源不可达的段降级）

#### API 契约 (API Contract)
- [ ] 遵循 OpenAPI 标准的 API 契约定义位于 `docs/api/openapi.yaml`
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_health_dashboard.py`——只做 yaml 与进程内可构造响应的断言，不依赖真实服务：yaml 合法性（`openapi_spec_validator.validate`）、path 的方法集与 `operationId`、`security` 声明、响应引用、yaml 与 `create_app().openapi()` 的结构对账（复用 7-2 的 `_structure_diffs` 形态，不改其文件）、错误体实例对 `DomainErrorResponse` 的 jsonschema 校验）
- [ ] API 版本管理正确（`/api/v1/system/dashboard`）
- [ ] 新增 path `/system/dashboard`（tag `system`，块首 `# Story 7-4: …` 注释分隔——7-2 写法，`openapi.yaml:1515-1517`）：`operationId: getSystemDashboard`、`summary: 健康度仪表盘`、`security: - OAuth2: []`；200 引用新增的 `components.schemas.HealthDashboardResponse`；401 与 403 引用既有 `DomainErrorResponse`（`openapi.yaml:2826`）与既有组件级响应；`components.schemas` 新增响应模型族 15 个 schema（含 `events` 段的 `OutboxBacklogResponse`、`ExceptionCountsResponse`、`EventsSectionResponse`），按 Story 分段注释
- [ ] 既有条目零改动：`/system/health`（`:2013-2027`）与 `SystemHealthResponse`（`:3216`）不动；`/system/metrics` 仍无 path 条目（`7-2-DF7` 的归宿不变）
- [ ] 向后兼容（epics「接口兼容性测试」的承载位）：不改动任何既有 path/operation；新增 path 落在 `/api/v1/system` 族内，由本 Story 的契约测试自带「运行时端点必须有 yaml 契约」防线（7-2 的 `_REST_FAMILY_PREFIXES` 不含本端点，不扩其常量）

---

#### 六边形架构约束（必须遵守）
> **执行顺序：** 所有实现 Task 仅可依赖下述层间方向。领域层不得引入任何第三方依赖。

**四层架构定义**
| 层次 | 目录 | 职责 |
|------|------|------|
| domain | `src/domain/` | 核心业务逻辑，零外部依赖 |
| application | `src/application/` | 用例编排 |
| interfaces | `src/interfaces/` | 适配器 |
| infrastructure | `src/infrastructure/` | 技术实现 |

**领域层零依赖原则**
- 领域层（`src/domain/`）仅使用 Python 标准库
- 禁止导入：包括且不限于 langgraph, prefect, fastapi, pydantic, sqlalchemy, typer, redis, qdrant, minio, neo4j, aio_pika, litellm, instructor, requests, httpx, docker, psycopg2

**依赖方向矩阵**
| 起点 \ 终点 | domain | application | interfaces | infrastructure |
|--------------------|--------|-------------|------------|----------------|
| **domain** | — | ✗ 禁止 | ✗ 禁止 | ✗ 禁止 |
| **application** | ✓ 允许 | — | ✗ 禁止 | ✗ 禁止 |
| **interfaces** | ✓ 允许 | ✓ 允许 | — | ✗ 禁止 |
| **infrastructure** | ✓ 允许 | ✓ 允许 | ✗ 禁止 | — |

> 本 Story 的落点：值对象、三个基础端口与分位数纯函数在 **domain**；DTO 族与 `HealthDashboardPort`、聚合服务、用例、两个检索服务的打点改动在 **application**（检索服务只 import domain 端口 `LatencyMetricsPort`，`test_arch_hybrid_search.py:204` 的「仅导入 domain + application」守护不受影响）；滑动窗口度量、账本仓储、用量记录器、探测适配器与各自工厂在 **infrastructure**；发件箱、死信与异常计数三个读面是对既有端口的方法扩展（`src/domain/ports/outbox.py`、`src/domain/ports/dead_letter_queue.py`、`src/application/ports/exception_metrics_port.py` 各追加读方法，实现在既有类上补齐）；REST 路由、响应模型、CLI 命令与控制器在 **interfaces**；端口注册、工厂参数与既有四处注册的增注（三处工厂注入 `latency_metrics`/`llm_usage_recorder`、一处 `agent_repository` 版本升注）在**组合根**，路由挂载在 `create_app()`。四条落点纪律：①interfaces 层不 import 任何 infrastructure 模块与组合根（`.importlinter:78-84`，类型注解与 `TYPE_CHECKING` 导入都算）；②domain 新增文件的 docstring 与注释不得出现 `import src.infrastructure` 字样（`tests/unit/architecture/test_sqlalchemy_architecture.py` 对 `src/domain/**/*.py` 做全文子串扫描）；③探测适配器不得 import FastAPI/httpx 之外的 Web 框架层对象，RabbitMQ 探测只 import `aio_pika` 与 `RabbitMQConfig`；④聚合服务不得 import `AgentCheckpointPort`（只读通道纪律，AC-3）。

#### 验收标准 Gherkin (Acceptance Tests)
- [ ] 功能测试文件：`tests/acceptance/test_acceptance_health_dashboard.feature`
- [ ] 步骤实现文件：`tests/acceptance/test_acceptance_health_dashboard.py`
- [ ] 业务方评审通过
- [ ] 所有场景覆盖（Happy Path + Edge Cases）

**验收场景（35 个：33 个功能与架构场景 + 2 个收尾场景；场景名为中文，逐字用于绑定）**

| 场景名（中文，逐字用于绑定） | 类型 | 对应 AC | 说明 |
|------------------------------|------|---------|------|
| 管理员查看健康度仪表盘 | Happy Path | AC-1、AC-7 | admin 令牌 `GET /api/v1/system/dashboard` → 200；六段键与两个哨兵齐全；`generated_at` 可解析为 UTC 时刻；`Cache-Control: no-store` |
| 仪表盘展示语义缓存命中率 | Happy Path | AC-1 | 经真实 `cache_metrics` 端口记 3 次命中 1 次未命中后，`cache.hits` 相对增量恰为 3、`misses` 恰为 1（进程内计数器跨场景累积——断言相对增量而非绝对值） |
| Token 账本不可达时令牌段降级而仪表盘仍可用 | Edge | AC-1、AC-4 | 先取 admin 令牌，再把 `POSTGRES_PORT` 指向未监听端口并重建应用：200、`tokens.available == false`、`tokens.degraded == true`、`status == "unhealthy"`（PostgreSQL 是关键组件） |
| Agent 状态存储不可达时 Agent 段降级 | Edge | AC-1、AC-3 | `REDIS_PORT` 指向未监听端口并清缓存后**服务级直调**用例：`agents.available == false`、`agents.degraded == true`、`redis` 组件 `unhealthy`——该形态下网关的限流存储不可用，HTTP 面必被 503 挡住（7-3 AC-7），故不走 HTTP |
| 无检索样本时延迟段为空态 | Edge | AC-1、AC-5 | 服务级：以真实的空窗口度量实例手工装配聚合服务 → `sample_count == 0`、四个分位数与 `within_target` 均为 null |
| 仪表盘探测全部基础设施组件 | Happy Path | AC-2 | `components.items` 的组件名集合 == {postgresql, redis, qdrant, minio, neo4j, rabbitmq}，健康环境下六项皆 `healthy`、`latency_ms >= 0`、`critical` 取值与 `COMPONENTS` 一致 |
| Neo4j 不可达时该组件判不健康且系统状态为降级 | Edge | AC-2 | `NEO4J_BOLT_PORT` 指向未监听端口并重建应用后经 HTTP：`neo4j` 为 `unhealthy`、`status == "degraded"`、200 |
| RabbitMQ 不可达时系统状态为不健康 | Edge | AC-2 | `RABBITMQ_PORT` 指向未监听端口并重建应用后经 HTTP：`rabbitmq` 为 `unhealthy`、`status == "unhealthy"`、200（探测超时未到即连接被拒，响应仍在性能预算内） |
| 仪表盘显示各 Agent 健康度 | Happy Path | AC-3 | 经真实 `agent_repository.save` 写入 RUNNING 与 FAILED（带失败原因）两个 Agent → 两者 `status`/`health`/`failure_reason` 逐字段相等；按精确键名登记清理 |
| 仪表盘统计活跃会话数与并发上限 | Happy Path | AC-3 | 写入 RUNNING 与 WAITING 两个 Agent → `active_sessions` 等于响应 `items` 中状态为 RUNNING 或 WAITING 的条目数、`failed_count` 等于 FAILED 条目数（**内部一致性断言**——并行场景可能在同一 Redis 写入其他 Agent，不做跨场景相对计数）、`max_sessions == 10` |
| 仪表盘展示 Agent 最近一次评估分数 | Happy Path | AC-3 | 经真实 `agent_checkpoint.record` 写入一条评估（四分数取非默认值）→ 该 Agent 的四个分数逐值相等；无评估的 Agent 四值为 null |
| 仪表盘统计今日与本月 Token 消耗与成本 | Happy Path | AC-4 | 经真实账本写入 3 条记录（本场景唯一的模型名，两条 `cloud` 一条 `local`）→ `by_model` 中该模型两个路由类型的 `calls`/tokens/成本逐值相等；`today` 与 `month` 的各列等于响应 `by_model` 全部条目的逐列之和（内部一致性断言）；按唯一模型名精确清理 |
| 仪表盘展示最近二十四小时 Token 消耗趋势 | Happy Path | AC-4 | 写入落在当前小时桶的记录后，`trend` 恰 24 个桶、按小时升序、末桶为当前小时、首桶起点等于当前小时起点减 23 小时、当前小时桶 `total_tokens` 相对增量等于写入量 |
| LLM 响应的真实用量自动入账 | Happy Path | AC-4 | 经真实 `llm_client` 发起一次最短生成（`max_tokens` 取小值）→ 该模型 `calls` 递增 1；LLM 端点不可达时 `pytest.skip`（`llm` marker） |
| 执行一次真实检索调用后检索延迟样本递增 | Happy Path | AC-5 | 经真实 `layered_retrieval_service` 对不存在的 collection 发起一次检索（预期失败——失败调用同样计样本）→ `retrieval.layered` 的 `sample_count` 恰递增 1、`retrieval.hybrid` 至少递增 1（分层检索内部可多次调用混合检索）；embedding 服务不可达时 `pytest.skip`（`qdrant` marker；门控先例 `tests/acceptance/test_acceptance_hybrid_search.py:122-136`） |
| 延迟统计反映样本分布 | Happy Path | AC-5 | 服务级：向手工装配的真实窗口实例记入已知样本 [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000] 毫秒 → `p50 == 500`、`p95 == 1000`、`p99 == 1000`、`max == 1000`（nearest-rank） |
| 检索延迟超出目标时系统状态为降级 | Edge | AC-5 | 服务级：记入超 800 毫秒的样本使 `p95` 超目标 → `within_target == false`、`status == "degraded"` |
| 仪表盘指标经 OpenTelemetry Trace 输出 | Happy Path | AC-6 | 全局 provider 由真实 `PhoenixTracer.initialize()` 注入 InMemory 导出器后经 HTTP 请求 → 根 span 恰 1 个、`health.probe` 恰 6 个、`health.section.*` 恰 5 个，根 span 的属性逐值等于响应体对应字段 |
| 追踪未启用时仪表盘构建不受影响 | Edge | AC-6 | 前置双复位使全局 provider 未 set → 200、六段齐全、导出器零 span |
| 未携带令牌请求仪表盘被网关拒绝 | Edge | AC-7 | 401 + `EXCEPTION_205` + `WWW-Authenticate`/`X-Error-Code`/`X-Request-ID`（`request_id` 等于错误体的同名字段） |
| 普通用户请求仪表盘被网关拒绝 | Edge | AC-7 | 真实登录的普通用户 → 403 + `EXCEPTION_204` + `context.stage == "role_routing"` |
| 命令行查看系统组件健康 | Happy Path | AC-8 | 进程内直调 `main_cli.main(["system", "health", "--format", "table"])` → 退出 0，输出含六个组件名 |
| 命令行监控支持三种输出格式 | Happy Path | AC-8 | `system monitor` 的 `json`/`table`/`pretty` 各退出 0；`json` 可解析且含 `status`；`table` 与 `pretty` 含摘要行（系统状态、检索 P95、今日 Token） |
| 命令行监控的预览与模拟模式 | Happy Path | AC-8 | `--dry-run` 输出含端口名 `health_dashboard_use_case`、`--mock` 输出含 `mock: true`，二者均不触发装配（零端口解析） |
| 并发查看二十个仪表盘全部成功 | Happy Path | AC-9 | `asyncio.gather` 20 路并发请求 → 20 个 200，响应体均为合法快照 |
| 仪表盘响应符合 OpenAPI 契约 | Happy Path | AC-10 | 读取 `docs/api/openapi.yaml`，以 `jsonschema` + `referencing` 校验真实响应实例符合 `HealthDashboardResponse` |
| 既有系统端点行为保持不变 | Happy Path | AC-10 | `/api/v1/system/health` 仍为 `{status: ok, version}` 且免认证；`/api/v1/system/metrics` 内网来源 200、非内网来源 403（沿用 7-3 验收的来源地址段） |
| 仪表盘模块不依赖事件发布 | 架构 | AC-11 | AST 扫描四个模块（服务、用例、路由、控制器）：零 `EventPublisher` import、零 `publish`/`subscribe` 调用 |
| 仪表盘查询只读不写存储 | 架构 | AC-11 | AST 扫描服务与用例模块：零写方法调用（按属性名精确匹配 `record`/`save`/`publish`/`enqueue`/`delete`/`set`/`set_nx`/`set_with_ttl`/`hset`——`set_attribute` 不在列） |
| 领域层零第三方依赖 | 架构 | AC-11 | 模板 AC-6 同款：AST 扫描本 Story 新增的 domain 文件，fastapi/pydantic/sqlalchemy/prometheus_client/opentelemetry/redis 等导入零命中 |
| 仪表盘展示事件发件箱积压 | Happy Path | AC-12 | 经真实 `outbox_repo.save` 写入 N 条待发布事件（在独立会话上下文内提交——`ASGITransport` 不触发 lifespan，轮询器不在运行，行保持 pending）后：`events.outbox.counts_by_status["pending"]` 相对增量不少于 N、`oldest_pending_age_seconds` 非负；收尾按本场景的 `event_id` 精确删除 |
| 仪表盘展示死信待处理数 | Happy Path | AC-12 | 经真实 `dead_letter_queue.enqueue` 入队一条死信（独立会话上下文）后经 HTTP：`events.dead_letters_pending` 相对增量恰为 1；不断言系统状态的翻转（共享库下无判别力——见场景推演）；收尾经 `get_by_status` 定位本场景条目并以 `mark_action_taken` 置为 processed |
| 仪表盘展示进程启动以来的异常计数 | Happy Path | AC-12 | 经真实 `exception_metrics.record_exception` 记录 N 次带异常码的异常后，`events.exceptions.by_code` 中该码相对增量恰为 N |
| 源码完成清单逐项确认 | 收尾 | 全部 | 新增（Task 11） |
| 测试完成清单逐项确认 | 收尾 | 全部 | 新增（Task 11） |

> 场景计数口径：功能与架构场景 33 个 = AC-1 的 5 个 + AC-2 的 3 个 + AC-3 的 3 个 + AC-4 的 3 个 + AC-5 的 3 个 + AC-6 的 2 个 + AC-7 的 2 个 + AC-8 的 3 个 + AC-9 的 1 个 + AC-10 的 2 个 + AC-11 的 3 个 + AC-12 的 3 个；收尾 2 个。两个场景可被动态跳过（「LLM 响应的真实用量自动入账」「执行一次真实检索调用后检索延迟样本递增」）——跳过条件是外部服务不可达，不是缺陷。
> 异常路径说明：本 Story 的端点是单例查询，无资源 ID——404 与 409 不适用；401、403 与数据源不可达（段降级）各有端到端场景。探测超时在验收中不可稳定构造（需挂起的真实组件），由单测承载并在 AC-2 注明。

**验收测试编写规范（R6：形式严格对齐 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 与 `.py`）**
- feature 文件：首行 `# language: zh-CN`；`功能: 健康度仪表盘`；三行「作为 / 我想要 / 以便」与 Story 描述逐字一致（模板 `:2-6`）；`背景:` 两步——`假如 基础服务可用`、`并且 健康度仪表盘应用已装配完成`（模板 `:8-10` 的 Background 形态）；按 AC 分节，用 `# ====` 横幅注释加 `# AC-n: 标题`（模板 `:12-15`）；场景标题为中文短句、不带 AC 前缀；步骤文本为纯中文业务语言，无引号字面量、无参数化；步骤关键字取 `假如`/`当`/`那么`/`并且`
- 步骤绑定：只用 `@scenario("test_acceptance_health_dashboard.feature", "场景名")` 逐场景显式绑定（模板 `:212-218` 的多行字面量形态），测试函数体 `pass`；禁用 `scenarios()`——同文件两者并存会使每个场景被收集并执行两遍；加一条对账用例「feature 场景名集合 == `@scenario` 绑定集合」（7-3 `test_acceptance_api_gateway.py:1926-1937` 形态）。不使用未注册的 marker（`--strict-markers`）
- 步骤实现：模块 docstring 写明「真实服务声明 / 身份隔离 / 事件循环与清理 / Run with」（模板 `:1-18` 与 7-3 `:1-23` 的 docstring 形态）；路径与常量节、fixture 节、Background 节、按 AC 分节的步骤函数、文件尾 `Shared Fixtures` 节（模板 `:41-51`、`:105-107`、`:778-780`、`:849-851` 的节横幅形态）；步骤函数模块级平铺、按名注入 fixture；跨步状态经 `context` fixture 持有（模板的 `outbox_repo` 同样是 fixture 持有对象、步骤按名注入——同构形态）；**所有 `@then` 写真实断言，禁止 `pass` 占位**（模板 AC-3/AC-5 的空步骤是其瑕疵，只取其形不取其瑕——7-3 同款口径）；新模块在步骤函数体内延迟 import（Task 0 的红形态是运行期 ImportError，不得因模块顶层 import 连坐收集）
- 事件循环：HTTP 级经文件级共享事件循环的 `run_until_complete()`（7-3 `:93-133` 的 `_shared_loop` 形态，照写最小必要子集，不改既有文件）；服务级 async 步骤同样在共享循环上 `run_until_complete()`（模板 `:279-286` 的 `event_loop.run_until_complete` 同构）；禁止 `@pytest.mark.asyncio`、禁止 `asyncio.run()` 承载已绑定共享循环的连接池、不定义 `scope=module` 的 `event_loop` fixture
- 清理：`context` 夹具请求 `monkeypatch`，teardown 顺序 = 登记的清理动作（逆序）→ `monkeypatch.undo()` → 关 Redis 池并双清 resolver 缓存（7-3 `:141-168`）；**清理登记先于断言**；Redis 键按精确键名删除（本场景写入的 `sisys:agent:{agent_id}` 与评估快照键）、账本行按本场景唯一的模型名删除、发件箱行按本场景的 `event_id` 删除、死信条目经 `mark_action_taken` 置为 processed——禁止模式删除与全表删除
- 标记：文件名 `health_dashboard` 不触发验收 conftest 的自动服务标记（`tests/acceptance/conftest.py:110`、`:138`）——文件级 `pytestmark = [pytest.mark.database, pytest.mark.redis, pytest.mark.xdist_group("health-dashboard-acceptance")]`；两个外部服务门控场景各自加挂 `@pytest.mark.llm` 与 `@pytest.mark.qdrant`
- 身份与数据隔离：admin 令牌取「真实用户行 + 真实 `JWTService` 签发的 `roles=["admin"]` 令牌」（共享库无预置 admin 角色行——7-3 `:398-404` 的 `_admin_token` 先例）；用户名前缀 `dash_acc_{uuid8}`；Agent `name` 前缀、账本模型名 `acc-{uuid8}` 均带场景唯一标识——断言只针对本场景身份数据，共享环境下其他测试遗留的 Agent 与指标样本不做绝对计数（进程内计数器一律断言相对增量）
- 断链构造：`POSTGRES_PORT`/`NEO4J_BOLT_PORT`/`RABBITMQ_PORT`/`REDIS_PORT` 以 `monkeypatch.setenv` 指向 `socket.bind(("127.0.0.1", 0))` 取得的空闲端口（7-3「限流存储不可达」场景先例）；需要登录的场景先登录再断链；重建应用前双清 resolver 缓存
- 真实服务：全程不使用替身——应用经 `create_app()` 全量装配；span 观察用 OTel SDK 自带的 `InMemorySpanExporter`（真实导出器类——5-7 验收同款通道，`tests/acceptance/test_acceptance_phoenix_tracer.py:123-129`）；「干净窗口」场景以真实类手工装配（新 `CollectorRegistry()` + 新 `SlidingWindowLatencyMetrics`），不注入任何替身
- OTel 全局状态：场景级 `TracerProvider + SimpleSpanProcessor + InMemorySpanExporter` 经真实 `PhoenixTracer(config, tracer_provider=…).initialize()`（initialize 履行全局 set——测试不直接调 `trace.set_tracer_provider`）；文件级 function-scope autouse 双复位 `PhoenixTracer.reset_for_testing()`（OTel 1.44.0 的 Once 闩锁下单复位不恢复 re-set 能力）
- 调用计数与计时类断言（PostgreSQL 往返计数、刷新延迟 P95）由集成测试承载；验收不含间谍

**BDD 步骤实现约束：**
- 步骤函数用文件级共享事件循环的 `run_until_complete()` 运行 async 测试
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- **Edge Cases 必须包含异常路径** — 401、403 与三类数据源不可达的段降级各有端到端场景，响应体验证 `error.code` + `error.message` + `request_id`（本 Story 不新增资源端点：404 与 409 不适用，见场景表下注记）

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕
- [ ] Gherkin 验收测试已编写，运行确认失败（红阶段验证——新场景因行为未实现而红；不得因 ImportError 连坐）
- [ ] 规范文档通过人工评审或自动化校验
- [ ] **链路接线断言清单**已定义（Epic 4 回顾行动项 7.1-1）——逐项列出并在归属 Task 以测试锁定（Epic 4 回顾教训：「定义-登记完备但接线为零」是 dev 后审查的 P0 形态，每条接线必须有不经旁路的端到端证据）：

| 组件 | 接线断言 | 承载 |
|------|----------|------|
| `latency_metrics` | 组合根注册；`resolve()` 返回实现类实例；两个检索服务的工厂源码含 `latency_metrics` 解析（契约测试 `inspect.getsource` 锚）；**真实检索调用后 `retrieval.layered` 样本数 +1、`retrieval.hybrid` 至少 +1**（验收，不经旁路） | Task 1、Task 2 |
| `token_usage_ledger` | 注册；`resolve()` 产物实现端口；迁移 `019` 在 head 链上（集成：`upgrade head` 后表存在、`occurred_at` 索引在位） | Task 3 |
| `llm_usage_recorder` | `llm_client` 工厂把记录器注入 `LitellmLLMClient`（契约测试 getsource 锚 + 单测断言构造参数透传）；`generate`/`structured_generate` 解析后各调用一次记录器（单测）；记录器 → 真实账本 → 既有 `metrics` 计数器整链（集成） | Task 3 |
| `component_health_probes` | 注册；`resolve()` 返回 6 个探测，组件名与关键性同 `COMPONENTS` 逐一相等（契约测试）；六探测在真实服务上全部 `healthy`（集成） | Task 4 |
| `agent_repository.list_all` | 注册版本 `v1.1.0` 且 `compatibility` 含 `v1.0.0`；`resolve()` 产物具备 `list_all`；真实 Redis 写入后可枚举（集成 + 验收） | Task 5 |
| `events` 段三个读面 | `outbox_repo` 版本 `v1.1.0` 且 `resolve()` 产物具备 `count_by_status`/`oldest_pending_at`；`dead_letter_queue` 注册可达、产物为 `PostgresDeadLetterQueue` 且具备 `count_pending`；`exception_metrics` 版本 `v1.1.0` 且 `collect_as_dict` 委托到实现；真实待发布事件、死信与异常计数经 HTTP 可见（验收，不经旁路）；无请求 session 时发件箱与死信读面走 `session_factory` 回退（集成） | Task 5 |
| 评估快照只读通道 | 聚合服务持有 `snapshot_repository` 而非 `agent_checkpoint`（契约测试内省锚：私有依赖属性 isinstance）；真实 `record` 后可读出分数（验收） | Task 5、Task 6 |
| `health_dashboard_service` / `health_dashboard_use_case` | 注册；`resolve()` 可达；服务的私有依赖属性 isinstance 对应端口或实现（接线内省锚，属性名 = `_` + 构造参数名——本表钉死，防 dev 自创名） | Task 6 |
| REST 端点 | `create_app()` 路由表含 `GET /api/v1/system/dashboard`；`_PROTECTED_OPERATIONS` 同步；网关具名规则 11 + 缺省 1；admin 门双向对账；openapi 运行时对账零差异 | Task 7 |
| CLI 命令组 | `create_cli_app(...)` 的 `--help` 可见 `system`；两条命令 `--help` 退出 0；控制器 `PORT_NAME == "health_dashboard_use_case"`；消费对注册可达 | Task 8 |
| span 键注册 | `SpanNames.HEALTH_DASHBOARD` 等新增常量的字面值锁定；InMemory 导出器的 span 名与属性逐值断言（验收） | Task 5、Task 6 |
| Prometheus 输出 | `/api/v1/system/metrics` 文本含 `sisys_operation_duration_seconds_bucket`、`_count` 与 `sisys_token_prompt_total` 的 label 组合（集成） | Task 2、Task 3 |
| 事件零接线 | 四个模块 AST 零 `EventPublisher`/`publish`/`subscribe`；`configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 零 diff（既有守护全量回归零变化） | Task 9、验收 |

---

### TDD 循环约束（适用于每个 Task）

> **每个 Task 必须依次执行以下步骤，禁止跳过或颠倒顺序：**

| 阶段 | 动作 | 完成标志 |
|------|------|----------|
| **🔴 红** | 根据 SDD 规范编写失败测试 | `pytest` 运行失败，且失败原因符合预期 |
| **🟢 绿** | 编写最小实现让测试通过 | `pytest` 全部通过 |
| **🟡 变异** | 对新行为契约的断言做突变注入-还原实证（Epic 4 回顾行动项 7.1-2） | 改坏生产代码 → 测试红 → 还原 → 绿（证明断言活着） |
| **🔄 重构** | 优化代码（保持测试通过） | `ruff check` + `mypy` + `pytest` 全部通过 |

**变异实证纪律**（Epic 4 教训与 7-3 Round 1~5 实战口径）：变异体必须语法合法（用 `pass` 顶替被删语句，不靠删行造成语法错误而红）；「X 失败时不得 Y」类用例落码后必做变异；同族多通道的修复逐通道变异（检索打点两个服务、LLM 客户端两条路径、六类探测）；变异脚本须磁盘备份 + 自愈还原 + 结束校验（被工具超时杀掉时源文件不得残留变异）。

**禁止行为：**
- ❌ 先写代码后写测试（违反 TDD 测试先行原则）
- ❌ 将测试编写集中到最后一个 Task（违反 TDD 小步快跑原则）
- ❌ 跳过红阶段验证（未确认测试失败就直接写实现）——红格里标注「特征化锁定，红阶段即绿」的用例外：它们锁定现状、防止后续改动破坏既有契约
- ❌ 跳过变异实证（新断言未经突变验证即视为不可信——Epic 4 教训：8/13 Story 存在恒真断言）

---

### 测试分类与归属

> **明确区分 TDD 单元测试 与 SDD 架构验证测试，避免混淆。**

| 测试类型 | 归属 | 验证内容 | 测试文件 | 对应 Task |
|---------|------|----------|----------|-----------|
| **TDD 单元测试** | 组件健康值对象 | `HealthStatus`、`ComponentSpec`、`ComponentProbeResult` 的构造与不变量（242）；`COMPONENTS` 六项与关键性 | `tests/unit/domain/value_objects/test_component_health.py` | Task 4 |
| **TDD 单元测试** | 延迟值对象与分位数 | `LatencyWindow`/`LatencySnapshot` 不变量；`percentile` 的 nearest-rank 四种形态、空样本与非法 q 抛 242 | `tests/unit/domain/value_objects/test_latency.py`、`tests/unit/domain/services/test_latency_percentiles.py` | Task 1 |
| **TDD 单元测试** | Token 用量值对象 | 负值 242、`start >= end` 201、naive 时间戳拒绝、`call_kind`/`route_type` 取值域；`TokenUsageSummary` 合计一致性 | `tests/unit/domain/value_objects/test_token_usage.py` | Task 3 |
| **TDD 契约测试** | 端口契约 | 七个新注册端口与四个端口的方法扩展的注册、interface、版本、生命周期、元数据、resolve 可达、工厂依赖内省；`agent_repository`/`outbox_repo`/`exception_metrics` 的 v1.1.0 兼容判定；CLI 两条消费对 | `tests/contracts/test_port_contract_health_dashboard.py`、`tests/contracts/test_port_contract_agent_repository.py`（扩展）、`tests/contracts/test_port_contract_repositories.py`（扩展——`TestOutboxRepository.REQUIRED_METHODS` 增两读方法） | Task 0、Task 1~6、Task 8 |
| **TDD 单元测试** | 滑动窗口度量 | 记录与快照、窗口滑出、样本上限、时钟注入、线程安全、直方图桶边界锁、度量自身故障隔离 | `tests/unit/infrastructure/monitoring/test_latency_metrics.py` | Task 1 |
| **TDD 单元测试** | 检索服务打点 | 成功与失败路径样本 +1、异常透传、未注入端口零行为变化（存量用例零改动） | `tests/unit/application/test_hybrid_search_service.py`（扩展）、`tests/unit/application/services/test_layered_retrieval_service.py`（扩展） | Task 2 |
| **TDD 单元测试** | 账本仓储 | `INSERT` 与聚合查询语句的稳定子串、小时截断表达式、参数绑定、异常包装 103、独立会话策略（断言不调用 `get_session()`） | `tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py` | Task 3 |
| **TDD 单元测试** | 用量记录器 | `usage` 缺失直接返回、路由分类、成本计算入参、调用类型与耗时透传、账本与 `metrics` 的调用序列、异常上抛（不吞） | `tests/unit/infrastructure/monitoring/test_llm_usage_recorder.py` | Task 3 |
| **TDD 单元测试** | LLM 客户端用量捕获 | 两条路径各调用一次记录器且入参含各自的调用类型与测得的耗时；记录器异常被吞且返回值不变；`usage` 缺失不调用 | `tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py`（扩展） | Task 3 |
| **TDD 单元测试** | 探测适配器 | 连接管理器包装（True/False/异常）、同步调用包装、RabbitMQ 独立连接与关闭、`detail` 不含口令 | `tests/unit/infrastructure/monitoring/test_component_probes.py` | Task 4 |
| **TDD 单元测试** | Agent 枚举 | 键匹配与实体重建、`limit` 上界、损坏条目跳过、Redis 故障包装 | `tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py`（扩展） | Task 5 |
| **TDD 单元测试** | `events` 段读面 | 发件箱 PG 实现的两个读方法与独立会话回退、`InMemoryOutboxRepository` 两读方法、`PostgresDeadLetterQueue.count_pending` 的回退、`InMemoryDeadLetterQueue.count_pending`、`ExceptionMetricsAdapter.collect_as_dict` 委托 | `tests/unit/infrastructure/messaging/test_outbox_backlog.py`、`tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py`（扩展）、`tests/unit/infrastructure/messaging/test_idempotency_retry.py`（回归——`isinstance` 断言保持绿）、`tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py`（扩展） | Task 5 |
| **TDD 单元测试** | DTO 族 | 构造与不变量 242、空态形态 | `tests/unit/application/ports/test_health_dashboard.py` | Task 6 |
| **TDD 单元测试** | 聚合服务 | `derive_system_health` 规则表全覆盖（含死信与积压超期两条）；六段编排与探测并发、段级容错逐段、`events` 段三子源容错、超时权威、span 发射与 None 降级、UTC 窗口推导、年龄的单时间锚派生、只读（无写调用） | `tests/unit/application/services/test_health_dashboard_service.py` | Task 6 |
| **TDD 单元测试** | 查询用例 | 透传 | `tests/unit/application/use_cases/test_get_health_dashboard.py` | Task 6 |
| **TDD 单元测试** | REST 路由 | 隔离应用下 200 响应形态、admin 门 403、DTO → 响应模型映射、None → null | `tests/unit/interfaces/api/test_health_dashboard_routes.py` | Task 7 |
| **TDD 单元测试** | CLI 命令与控制器 | `--help` 可达、三格式载荷、dry-run/mock 短路、`--format` 非法值退出码、摘要行字段 | `tests/unit/interfaces/cli/test_system_commands.py` | Task 8 |
| **TDD 验收测试** | Gherkin 场景 | 业务价值验收 | `test_acceptance_health_dashboard.feature` | Task 0 |
| **TDD 验收测试** | BDD 步骤实现 | 步骤函数实现 | `test_acceptance_health_dashboard.py` | Task 0 |
| **TDD 验收测试** | 收尾验收场景 | `src` 与测试目录完成清单最终确认 | `test_acceptance_health_dashboard.feature` | Task 11 |
| **TDD 验收测试** | 收尾 BDD 步骤实现 | 完成清单断言与步骤函数 | `test_acceptance_health_dashboard.py` | Task 11 |
| **TDD 契约测试** | API 契约 / openapi 接口 | yaml 合法性、结构对账、错误体 jsonschema（零服务依赖） | `tests/contracts/test_api_contract_health_dashboard.py` | Task 0、Task 7 |
| **TDD 领域异常测试** | `src/domain/exceptions/` 与 `exception_handlers.py` | 本 Story 零新增异常类——既有门禁保持全绿（基线与收尾各跑一次） | `tests/unit/domain/exceptions/`、`tests/unit/interfaces/api/test_exception_handlers.py` | Task 0、Task 10 |
| **SDD 架构验证** | 六边形架构约束 | 分层守护、端口对账、接线内省、零事件零写、判环与判环器自检 | `tests/unit/architecture/test_arch_health_dashboard.py` | Task 9 |
| **集成测试** | 检索打点真实链 | 真实 Qdrant 与 embedding 下的一次检索后样本 +1；`/metrics` 含直方图 | `tests/integration/test_integration_health_dashboard.py` | Task 2 |
| **集成测试** | 账本与记录器真实 PG | 明细落行（两次写入两行）、小时聚合与跨小时分桶、范围查询、迁移在位与索引、记录器整链、独立会话写入（按唯一模型名定向清理，不走事务回滚） | `tests/integration/test_integration_token_usage.py` | Task 3 |
| **集成测试** | 探测真实服务 | 六探测对真实服务全部 `healthy`；Neo4j 指向断端口后 `unhealthy` | `tests/integration/test_integration_health_dashboard.py` | Task 4 |
| **集成测试** | Agent 枚举真实 Redis | 写入后 `list_all` 读出；键过期后不再出现 | `tests/integration/test_integration_health_dashboard.py` | Task 5 |
| **集成测试** | `events` 段读面真实 PG | 待发布事件写入后计数与最老时间戳、死信入队后 `count_pending`、无请求 session 时发件箱与死信读面的回退 | `tests/integration/test_integration_health_dashboard.py` | Task 5 |
| **集成测试** | 端到端全量装配 | 200 形态、401/403、断链段降级、并发 20、刷新延迟 P95、PostgreSQL 往返计数 | `tests/integration/test_integration_health_dashboard.py` | Task 7、Task 10 |

> epics 名义测试文件 ↔ 实际落位：`tests/unit/interfaces/test_health_dashboard.py` → 按组件拆入上表单元测试文件（主要面在 `tests/unit/application/services/test_health_dashboard_service.py` 与 `tests/unit/interfaces/api/test_health_dashboard_routes.py`）；`tests/integration/test_health_dashboard_integration.py` → `tests/integration/test_integration_health_dashboard.py`（账本单列 `tests/integration/test_integration_token_usage.py`）；`tests/e2e/test_health_dashboard_e2e.py` → 端到端语义由验收承载（`tests/e2e/` 为空目录，全仓无 `e2e` marker 使用）。文件名一律功能性命名，不含故事编号（登记 OD-2）。
> 既有测试的改动面（全部为增量，不删不改既有用例）：`tests/unit/interfaces/api/test_app.py`（`_PROTECTED_OPERATIONS` 增一行）、`tests/unit/domain/services/test_gateway_route_policy.py`（具名规则计数 11 → 12）、`tests/contracts/test_port_contract_agent_repository.py`（`REQUIRED_METHODS` 与版本）、两个检索服务的存量单测（只追加用例）、`test_litellm_llm_client.py` 与 `test_redis_agent_repository.py`（只追加用例）、`tests/unit/application/test_tracing_decorator.py`（可选：新增键的字面断言）。

---

### 测试要求与质量门禁

#### 覆盖率要求

根据 epics_v1.0.md CI/CD 质量门禁和 prd.md NFR 测试覆盖计划：

- [ ] **整体覆盖率 ≥80%**（`pytest --cov=src --cov-fail-under=80`）- **P0 阻断门禁**
- [ ] **各层覆盖率达标**——以仓内门禁为准（CI 与 `make test-cov-gates` 调用 `scripts/check_coverage_gates.py`：先生成全量覆盖数据，再 `coverage report --include="src/<层>/*"` 分层判定；不得用 `--cov=src/<层> --cov-fail-under` 形式——`[tool.coverage.run] source=["src"]` 会覆盖 `--cov`，TOTAL 恒为全 `src`，门禁必红）- **P1 阻断门禁**
  - 领域层：≥90%（新增值对象与分位数纯函数）
  - 应用层：≥85%（DTO 族、聚合服务、用例与两个检索服务的打点）
  - 基础设施层：≥75%（度量、账本、记录器、探测适配器与工厂）
  - 本 Story 的自检目标（不入门禁脚本）：接口层新增与改动文件（`health_dashboard.py`、`system_commands.py`、`system_controller.py`、`main.py`）与基础设施层改动文件（`litellm_llm_client.py` 的用量捕获分支、`redis_agent_repository.py` 的 `list_all`）各 ≥85%——以 `coverage report --include` 逐文件查看，未达标补用例
- [ ] **关键路径覆盖率 100%**：`derive_system_health` 的全部分支（含死信与积压超期两条规则）；`build_dashboard` 六段容错（含 `events` 段三个子源）与超时分支；`percentile`；`LLMUsageRecorder.record`；`SlidingWindowLatencyMetrics` 的窗口与上限分支；`list_all` 的跳过分支；发件箱与死信读面的会话回退分支
- [ ] **验收出口覆盖 100%**：仪表盘的三种系统状态（healthy/degraded/unhealthy）与三类可构造的段降级（账本不可达、Agent 存储不可达、空窗口）各有端到端场景，401 与 403 各一个（epics「E2E 测试覆盖率≥80%」的落地口径）；死信与积压超期两条降级规则因共享库下无判别力由规则表单测承载（见场景推演）

#### 代码质量门禁
- [ ] **Ruff 检查通过**（`ruff check src/`）
- [ ] **MyPy 类型检查通过**（`mypy src/`；pre-commit 的 mypy 钩子覆盖暂存的测试文件——改动的测试文件同样要类型干净）
- [ ] **无 P0/P1 级别问题**（代码审查）
- [ ] **预提交 Hooks 通过**（`pre-commit run --all-files`，含 `lint-imports`）

#### 测试隔离约束

> ⚠️ **核心原则：测试必须自包含（Self-contained），不污染共享状态，不依赖执行顺序。**

**约束规则：**

| 约束类型 | 规则 | 违反后果 |
|---------|------|---------|
| **事务隔离** | 集成测试使用 transaction rollback | 数据泄漏导致随机失败 |
| **Schema 自创建** | fixture 内完成 Schema 初始化 | 依赖外部迁移，环境不一致 |
| **资源唯一性** | 测试数据使用 UUID 等唯一标识符 | ID 冲突或状态污染 |
| **外部服务隔离** | Redis/Neo4j/Qdrant 测试前清理或用 mock | 真实数据被污染 |
| **并行隔离** | 并行测试使用 UUID 前缀隔离资源；语义缓存测试用不同 embedding 向量 | 资源冲突导致并行失败 |
| **语义缓存隔离** | 语义缓存基于向量相似度，多测试用相同 embedding 会互相覆盖缓存 | 需要用 unique_cache_key 生成不同 embedding |
| **清理粒度** | 每个测试只清理自己创建的资源 | 误删其他测试资源 |
| **依赖声明** | Fixture 必须显式声明依赖 | 并行时清理顺序不确定 |
| **asyncio 上下文** | asyncio.Lock 类变量；处理 thread.ident 为 None | 锁失效或类型错误 |
| **pytest-asyncio** | 删除 scope=module 的 event_loop fixture | 与 auto mode 冲突 |
| **BDD async 配合** | BDD 步骤函数不使用 @pytest.mark.asyncio，用 event_loop.run_until_complete() 运行 async | 直接用 @pytest.mark.asyncio 会导致 BDD context 数据丢失 |
| **asyncio.run 使用** | 独立脚本用 asyncio.run()；pytest-xdist 并行测试中 BDD 步骤函数用 event_loop fixture | asyncio.run() 创建新循环，并行测试时可能关闭错误循环 |
| **并发测试方法** | 单进程测试用 asyncio.run()；pytest-xdist 并行时 BDD 步骤用 event_loop fixture；真正并发测试在 async 函数内用 asyncio.gather() | 根据场景正确选择否则失败 |
| **外部客户端** | 第三方 API 必须验证方法存在性 | AttributeError |

**本 Story 的落地约束：**

| 约束 | 落地形态 |
|------|----------|
| 进程级计数器与共享数据 | 断言取三种形态之一：进程内计数器断言「相对增量」（延迟窗口、缓存计数）；带唯一标识的数据断言过滤后的精确值（账本按本场景模型名、Agent 按本场景 `agent_id`）；派生计数断言响应内部一致性（`active_sessions` 等于 `items` 中相应状态的条目数）。禁止对共享数据做全局绝对计数 |
| Prometheus 注册表 | 需要 isolated 实例的单测向 `SlidingWindowLatencyMetrics` 传入私有 `CollectorRegistry()`；不得在测试里二次构造绑定默认 REGISTRY 的实例（Duplicated timeseries） |
| OTel 全局状态 | 文件级 function-scope autouse 双复位 `PhoenixTracer.reset_for_testing()`；需要全局 provider 的场景统一经 `PhoenixTracer(...).initialize()`，不直接调 `trace.set_tracer_provider` |
| 断链构造 | 环境变量经 `monkeypatch.setenv`；重建前双清 resolver 缓存；`context` 夹具的 teardown 先 `monkeypatch.undo()` 再清缓存——按断链配置构造的单例不泄漏到同 worker 的后续场景 |
| 账本行清理 | 账本写入走独立会话提交，事务回滚隔离对其无效——验收与集成测试都按本场景唯一的模型名 `DELETE FROM token_usage_log WHERE model = $1` 定向清理（验收先例 `test_acceptance_api_gateway.py:333`） |
| 发件箱与死信清理 | 发件箱行按本场景的 `event_id` 精确删除（`DELETE FROM event_outbox WHERE event_id = ANY(:ids)`——6-x 验收 teardown 的定向清理先例）；死信条目经 `mark_action_taken` 置为 processed，不删除 |
| Agent 数据清理 | 按精确键名删除本场景写入的 `sisys:agent:{agent_id}` 与评估快照键；不用 `scan_iter` 做清理 |
| 连接池 | 双清 resolver 缓存前在共享循环上关闭 `redis_connection_manager` 的连接池并 dispose PG 引擎（7-3 `:105-133`） |
| 集成测试计数 | 手写薄包装与哨兵，`finally` 还原并断言已还原；不引用 `unittest.mock`（用户裁定 2026-12-08） |

**禁止行为：**
- ❌ 集成测试手动 `delete`/`truncate`（应用 transaction rollback）
- ❌ autouse fixture 删除全局匹配资源（如 `test_*`）
- ❌ Fixture 假设清理顺序（必须显式声明依赖）
- ❌ asyncio.Lock 使用实例变量
- ❌ scope=module 的 event_loop fixture
- ❌ BDD 步骤函数使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- ❌ pytest-xdist 并行测试时，BDD 步骤函数内使用 asyncio.run()（应使用 event_loop fixture）
- ❌ 验收与集成测试引入替身或 `unittest.mock`
- ❌ `# noqa`、`# type: ignore`、`--ignore`、修改阈值消除告警

**验证要求：**
- [ ] 并行测试 `pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6 --no-cov -o addopts="--strict-markers --tb=short" -p no:cacheprovider` 通过
- [ ] 连续 5 次运行无随机失败（或以「首轮修复 + 连续稳定 + 预存环境项排除法」的等效证据记录，如实注明）
- [ ] `poetry run ruff check` 通过
- [ ] `poetry run mypy` 通过

---

## 📊 AC → Task → Subtask 追溯矩阵

> **目的：** 确保每个 AC 都有明确的 Task 和 Subtask 对应，避免遗漏或重复。

| AC | 验收标准描述 | 关联 Task | 负责 Subtask | 测试文件 |
|----|-------------|-----------|-------------|----------|
| AC-1 | 聚合视图六段与哨兵、段级容错、缓存段 | Task 6 | 6.1~6.20（DTO 族、推导、六段编排、用例与注册） | `test_health_dashboard.py`、`test_health_dashboard_service.py`、`test_acceptance_health_dashboard.*` |
| AC-2 | 六组件并发探测、超时、关键性推导 | Task 4、Task 6 | 4.1~4.8、6.9~6.12 | `test_component_probes.py`、`test_component_health.py`、`test_acceptance_health_dashboard.*` |
| AC-3 | Agent 枚举、健康映射、评估分数、会话计数 | Task 5、Task 6 | 5.1~5.4、6.9~6.12 | `test_redis_agent_repository.py`、`test_health_dashboard_service.py`、`test_acceptance_health_dashboard.*` |
| AC-4 | 真实用量入账、今日/本月/趋势/按模型 | Task 3、Task 6 | 3.1~3.16、6.9~6.12 | `test_token_usage.py`、`test_token_usage_ledger_repository.py`、`test_llm_usage_recorder.py`、`test_litellm_llm_client.py`、`test_integration_token_usage.py`、`test_acceptance_health_dashboard.*` |
| AC-5 | 检索打点、滑动窗口分位数、目标对照 | Task 1、Task 2、Task 6 | 1.1~1.8、2.1~2.12、6.9~6.12 | `test_latency.py`、`test_latency_percentiles.py`、`test_latency_metrics.py`、`test_hybrid_search_service.py`、`test_layered_retrieval_service.py`、`test_acceptance_health_dashboard.*` |
| AC-6 | 根 span、探测与分段子 span、NoOp 降级 | Task 5、Task 6 | 5.5~5.8、6.13~6.16 | `test_health_dashboard_service.py`、`test_acceptance_health_dashboard.*` |
| AC-7 | admin 门与网关准入登记 | Task 7 | 7.1~7.8 | `test_health_dashboard_routes.py`、`test_gateway_route_policy.py`、`test_app.py`、`test_arch_api_gateway.py`、`test_acceptance_health_dashboard.*` |
| AC-8 | CLI system 命令组 | Task 8 | 8.1~8.8 | `test_system_commands.py`、`test_port_contract_health_dashboard.py`、`test_acceptance_health_dashboard.*` |
| AC-9 | 刷新延迟 P95 与并发 20 | Task 10 | 10.1~10.6 | `test_integration_health_dashboard.py`、`test_acceptance_health_dashboard.*` |
| AC-10 | openapi 契约与向后兼容 | Task 0、Task 7 | 0.2、0.10、7.9~7.12 | `test_api_contract_health_dashboard.py`、`test_api_contract_rest_api.py`、`test_acceptance_health_dashboard.*` |
| AC-11 | 四层落点、端口 SSOT、零事件零副作用 | Task 9 | 9.1~9.5 | `test_arch_health_dashboard.py`、`test_port_contract_health_dashboard.py`、`test_acceptance_health_dashboard.*` |
| AC-12 | 事件积压与异常计数、三个读面的端口扩展、死信与积压超期的降级规则 | Task 5、Task 6 | 5.9~5.12、6.5~6.12 | `test_outbox_backlog.py`、`test_postgres_dead_letter_queue.py`、`test_exception_metrics_adapter.py`、`test_health_dashboard_service.py`、`test_integration_health_dashboard.py`、`test_acceptance_health_dashboard.*` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个 Task 必须独立完成 红→绿→变异→重构 循环，禁止将测试编写推迟到单独 Task。
> 每个 Subtask 组内的 TDD 循环按领域粒度拆分。Subtask 编号 `m.n` 全局连续（m = Task 号）。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** 全部

> **目的：** 在进入代码实现前，明确数据模型、端口契约、API 契约、异常契约、迁移契约、验收标准与六边形架构边界。这是 SDD 规范驱动的基础。

- [ ] Subtask 0.1: 冻结领域模型与端口契约——值对象、三个基础端口、`HealthDashboardPort` 与 DTO 族、方法契约（以上各表即规格）；编写端口契约测试 `tests/contracts/test_port_contract_health_dashboard.py`（七个新注册端口与四个端口方法扩展的注册、interface、版本、生命周期、元数据断言；resolve 维度随实现就位逐端口转绿，不得以静默 `return` 保留恒绿分支——1-12 幽灵端口教训）；运行确认失败（🔴 红阶段验证）
- [ ] Subtask 0.2: 创建/更新 `docs/api/openapi.yaml`（`/system/dashboard` 与 15 个响应 schema）；编写 `tests/contracts/test_api_contract_health_dashboard.py`；运行确认失败（🔴 红——运行时无该端点）
- [ ] Subtask 0.3: 领域异常契约复核——确认零新增异常类；跑既有异常门禁取基线（`poetry run pytest tests/unit/domain/exceptions/ -v` 与 `tests/unit/interfaces/api/test_exception_handlers.py`）
- [ ] Subtask 0.4: 编写 Gherkin 验收测试 `tests/acceptance/test_acceptance_health_dashboard.feature`（35 场景）与 BDD 步骤实现 `tests/acceptance/test_acceptance_health_dashboard.py`（含场景绑定对账用例）；运行确认失败（🔴 红阶段验证——失败原因是行为未实现，不得因 ImportError 连坐）
- [ ] Subtask 0.5: 修订架构文档（精确落点见 Dev Notes「文档同步清单」）
- [ ] Subtask 0.6: 确认 `.env.example` 零改动（本 Story 不新增环境变量——聚合策略是代码常量；在 File List 留痕说明）
- [ ] Subtask 0.7: 链路接线断言清单落档（上方清单表即规格——逐条核对承载测试文件在测试分类表中存在）
- [ ] Subtask 0.8: 台账落档——`deferred-work.md` 新增「Story 7-4 Task 0 前置落档」一节（逐条处置见 Dev Notes「台账处置清单」）
- [ ] Subtask 0.9: 交付规格冻结——35 个验收场景逐个做三轴推演（前置可达 / 期望唯一可写 / 测试环境可观测），结论写入故事文件「场景推演留痕」
- [ ] Subtask 0.10: 迁移与响应 schema 契约冻结——表结构、约束、迁移文件名、响应模型字段表定稿（即上方「数据模型」节与 API 契约节；实现期不得改字段名，改名须回到本 Subtask 修订规格）

**完成标准/Definition of Done:**
- [ ] 规范项全部定义完毕
- [ ] 端口契约测试、API 契约测试、验收测试运行失败（预期行为，红阶段确认）
- [ ] 异常门禁基线全绿

---

### Task 1: 延迟度量基础端口

**关联 AC:** AC-5

#### TDD 循环 A：延迟值对象与分位数纯函数

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_latency.py`（`LatencyWindow`/`LatencySnapshot` 不变量：非正窗口、负样本数、0 样本带分位数、非 0 样本缺分位数均抛 242）与 `tests/unit/domain/services/test_latency_percentiles.py`（n=1、n=10、全等样本、q=1、空样本、q 越界） |
| 🟢 绿 | 实现 `src/domain/value_objects/latency.py` 与 `src/domain/services/latency_percentiles.py` 最小代码 |
| 🟡 变异 | 把 nearest-rank 的下标改为 `floor(q × n)` → n=10 的 `p50` 断言必红；去掉空样本守卫 → 必红；还原后绿 |
| 🔄 重构 | 类型注解、中文 docstring，运行 `ruff` + `mypy` |

- [ ] Subtask 1.1: 🔴 红 — 编写延迟值对象与分位数失败测试
- [ ] Subtask 1.2: 🟢 绿 — 实现值对象与 `percentile`
- [ ] Subtask 1.3: 🟡 变异 — 下标取整方向与空样本守卫各做一次突变注入-还原实证
- [ ] Subtask 1.4: 🔄 重构 — 优化代码

#### TDD 循环 B：滑动窗口度量与端口契约

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/monitoring/test_latency_metrics.py`（私有 `CollectorRegistry`：记录与快照、样本滑出窗口、样本上限截断、时钟注入、负耗时抛 242、直方图桶边界等于 `Histogram.DEFAULT_BUCKETS` 且与 semconv 边界逐值相等、并发线程记录无丢失）；扩展端口契约测试的 `latency_metrics` 维度（注册、版本、生命周期、resolve 为实现类） |
| 🟢 绿 | 实现 `src/domain/ports/latency_metrics.py`、`src/infrastructure/monitoring/latency_metrics.py`、工厂 `src/infrastructure/config/latency_metrics.py`；组合根注册 `latency_metrics` |
| 🟡 变异 | 去掉窗口过滤 → 「滑出样本不计入」必红；去掉样本上限截断 → 上限断言必红；去掉模块级实例缓存 → 契约测试的「重复 resolve 得同一实例」必红；还原后绿 |
| 🔄 重构 | 线程安全与锁粒度收敛，运行 `ruff` + `mypy` |

- [ ] Subtask 1.5: 🔴 红 — 编写滑动窗口度量失败测试并扩展端口契约
- [ ] Subtask 1.6: 🟢 绿 — 实现度量、端口与工厂并注册
- [ ] Subtask 1.7: 🟡 变异 — 窗口过滤、样本上限、实例缓存三处突变实证
- [ ] Subtask 1.8: 🔄 重构 — 优化代码

**完成标准/Definition of Done:**
- [ ] 值对象、纯函数、度量实现完成并注册
- [ ] TDD 循环全部通过
- [ ] 领域层新增文件覆盖率 ≥90%，度量实现 ≥85%

---

### Task 2: 检索入口打点与接线

**关联 AC:** AC-5

#### TDD 循环 A：`HybridSearchService` 计时

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/application/test_hybrid_search_service.py`：注入 `AsyncMock(spec=LatencyMetricsPort)` 后一次成功检索 → `record` 恰被调用一次且 `operation == LatencyOperations.HYBRID_RETRIEVAL`、耗时不小于内层延迟；内层抛 `HybridSearchError` → `record` 仍恰一次且异常原样上抛；不注入端口 → 行为与返回值不变（存量用例零改动） |
| 🟢 绿 | `HybridSearchService.__init__` 追加 keyword-only 可选依赖 `latency: LatencyMetricsPort \| None = None`；`search` 以 `time.perf_counter` 计时，成功与异常出口都记录（异常原样上抛）；度量自身异常不得外溢（捕获并记警告） |
| 🟡 变异 | 删掉异常出口的记录 → 「失败路径样本 +1」必红；把操作名换成 `LAYERED_RETRIEVAL` → 断言必红；还原后绿 |
| 🔄 重构 | 计时逻辑收敛为私有辅助，运行 `ruff` + `mypy` |

- [ ] Subtask 2.1: 🔴 红 — 编写混合检索计时失败测试
- [ ] Subtask 2.2: 🟢 绿 — 实现可选依赖与计时
- [ ] Subtask 2.3: 🟡 变异 — 异常出口与操作名两处突变实证
- [ ] Subtask 2.4: 🔄 重构 — 优化代码

#### TDD 循环 B：`LayeredRetrievalService` 计时

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/application/services/test_layered_retrieval_service.py`：`search_top_down` 与 `search_bottom_up` 各一次调用 → `record` 各恰一次且操作名为 `LAYERED_RETRIEVAL`；经 `retrieve` 入口一次 → 只记一次（`retrieve` 委托 `search_top_down`，不得双计）；失败路径同样记样本 |
| 🟢 绿 | `LayeredRetrievalService.__init__` 追加同款可选依赖，两个入口计时（`retrieve` 不另计） |
| 🟡 变异 | 在 `retrieve` 上也加计时 → 「只记一次」必红；删掉 `search_bottom_up` 的记录 → 必红；还原后绿 |
| 🔄 重构 | 与循环 A 共用的计时形态保持同构（不抽跨服务公共抽象——两个服务各自私有） |

- [ ] Subtask 2.5: 🔴 红 — 编写分层检索计时失败测试
- [ ] Subtask 2.6: 🟢 绿 — 实现可选依赖与两入口计时
- [ ] Subtask 2.7: 🟡 变异 — `retrieve` 双计与漏记两处突变实证
- [ ] Subtask 2.8: 🔄 重构 — 优化代码

#### TDD 循环 C：组合根接线与真实链

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展端口契约测试：两个检索服务工厂的 `inspect.getsource` 含 `latency_metrics`；编写 `tests/integration/test_integration_health_dashboard.py` 的打点真实链用例（真实 Qdrant 与 embedding 可达时一次检索后 `retrieval.layered` 样本数 +1、`retrieval.hybrid` 至少 +1；`/api/v1/system/metrics` 文本含 `sisys_operation_duration_seconds_bucket` 与 `_count`） |
| 🟢 绿 | 组合根两个工厂增注 `latency=resolver.resolve("latency_metrics")`（版本与生命周期不变） |
| 🟡 变异 | 去掉某一工厂的注入 → 该服务对应的「样本 +1」断言必红（接线内省锚同时红）；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；两个服务的存量单测零改动全绿 |

- [ ] Subtask 2.9: 🔴 红 — 编写接线契约与真实链失败测试
- [ ] Subtask 2.10: 🟢 绿 — 组合根两个工厂增注
- [ ] Subtask 2.11: 🟡 变异 — 逐工厂移除注入的突变实证（两通道）
- [ ] Subtask 2.12: 🔄 重构 — 全量回归（检索族验收与集成）

**完成标准/Definition of Done:**
- [ ] 两个检索服务完成打点并经组合根接线
- [ ] TDD 循环全部通过
- [ ] 检索族存量测试零改动全绿

---

### Task 3: Token 用量账本与真实用量捕获

**关联 AC:** AC-4

#### TDD 循环 A：用量值对象与端口

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_token_usage.py`（负 tokens 242——经既有 `TokenConsumption` 守卫传导、非法 `route_type` 与 `call_kind` 242、负 `latency_ms` 242、naive 时间戳 242、`start >= end` 201、`TokenUsageSummary` 合计等于逐桶之和） |
| 🟢 绿 | 实现 `src/domain/value_objects/token_usage.py`（复用 `TokenConsumption`）与 `src/domain/ports/token_usage_ledger.py` |
| 🟡 变异 | 把 `start < end` 守卫删掉 → 201 断言必红；把 `TokenUsageSummary` 的合计守卫删掉 → 必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 3.1: 🔴 红 — 编写用量值对象失败测试
- [ ] Subtask 3.2: 🟢 绿 — 实现值对象与端口
- [ ] Subtask 3.3: 🟡 变异 — 时间范围守卫与合计守卫突变实证
- [ ] Subtask 3.4: 🔄 重构 — 优化代码

#### TDD 循环 B：迁移、ORM 模型与账本仓储

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py`（`INSERT` 的列集与参数绑定、聚合查询的稳定子串——`date_trunc('hour', occurred_at AT TIME ZONE 'UTC')`、`GROUP BY` 小时 × 模型 × 路由类型与 `COUNT`/`SUM`、PG 异常包装 103 且带 `cause`、独立会话策略——断言不调用 `get_session()` 而走注入的 `session_factory`）与 `tests/integration/test_integration_token_usage.py` 的账本用例（迁移在位与 `occurred_at` 索引、两次 `record` 落两行、同一小时的两次调用聚合为同一小时桶且合计翻倍、跨小时分桶、`[start, end)` 半开区间、按模型与路由类型过滤、空结果全 0、独立会话提交后对其他会话可见） |
| 🟢 绿 | 实现迁移 `019_token_usage_log.py`、`models/token_usage.py`（`TokenUsageLogModel`，`models/__init__.py` 导出）、`repository/token_usage_ledger_repository.py`（`INSERT` + 单条聚合查询）、工厂 `build_token_usage_ledger`；组合根注册 `token_usage_ledger` |
| 🟡 变异 | 去掉聚合查询的小时截断 → 跨小时分桶断言必红；把窗口谓词 `>= :start AND < :end` 改成闭区间 → 半开区间断言必红（边界时刻的行被相邻窗口重复计入）；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；迁移往返（`upgrade head` → `downgrade -1` → `upgrade head`）在一次性临时数据库上手工验证并留痕，不对共享测试库执行 downgrade |

- [ ] Subtask 3.5: 🔴 红 — 编写账本仓储单测与真实 PG 集成失败测试
- [ ] Subtask 3.6: 🟢 绿 — 实现迁移、模型、仓储与工厂并注册
- [ ] Subtask 3.7: 🟡 变异 — 小时截断与半开区间两处突变实证
- [ ] Subtask 3.8: 🔄 重构 — 优化代码

#### TDD 循环 C：用量记录器

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/monitoring/test_llm_usage_recorder.py`（`usage` 缺失或任一 token 为 None → 账本与 `metrics` 零调用；路由分类：模型命中云端集合 → `cloud`、未命中 → `local`、`response.model` 优先于 `config.model`；成本等于 `CostCalculator` 对同参的返回值；调用类型与耗时原样进入 `TokenUsageRecord`；调用序列为账本 → `record_token_usage` → `record_cost`；账本抛错时异常上抛且不再转发 `metrics`——基础端口以 `AsyncMock(spec=...)`、`MagicMock(spec=CostCalculator)` 替身） |
| 🟢 绿 | 实现 `src/infrastructure/monitoring/llm_usage_recorder.py` 与工厂 `build_llm_usage_recorder`（云端模型名集合取自 `UDMRConfig.from_env().cloud_configs` 中 `enabled` 者——在工厂内提取原始值注入，记录器不 import 配置对象）；组合根注册 `llm_usage_recorder` |
| 🟡 变异 | 把路由分类取反 → `route_type` 断言必红；调换账本与 `metrics` 的调用顺序 → 序列断言必红；在记录器内吞掉账本异常 → 「异常上抛」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 3.9: 🔴 红 — 编写记录器失败测试
- [ ] Subtask 3.10: 🟢 绿 — 实现记录器与工厂并注册
- [ ] Subtask 3.11: 🟡 变异 — 路由分类、调用顺序、异常上抛三处突变实证
- [ ] Subtask 3.12: 🔄 重构 — 优化代码

#### TDD 循环 D：LLM 客户端接入与整链

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py`（`generate` 与 `structured_generate` 各调用一次 `usage_recorder.record`，入参为解析后的 `LLMResponse`、生效配置、各自的调用类型与测得的耗时；`usage` 缺失不调用；记录器抛出任意异常时返回值不变且记一条警告；未传记录器零行为变化）；扩展端口契约测试（`llm_client` 工厂源码含 `llm_usage_recorder`）；扩展集成测试（真实 PG + 真实记录器 + 手工构造的 `LLMResponse` → 账本行与 `sisys_token_prompt_total` 同步增加） |
| 🟢 绿 | `LitellmLLMClient.__init__` 追加 keyword-only 可选依赖 `usage_recorder=None`；两条路径解析成功后调用记录器（耗时以 `time.perf_counter` 围绕 `litellm.acompletion` 调用测得，调用类型由所在路径给出），捕获记录器异常并记警告；组合根 `llm_client` 工厂增注 |
| 🟡 变异 | 只在 `generate` 接入 → `structured_generate` 断言必红（反之亦然）；去掉对记录器异常的捕获 → 「返回值不变」必红；去掉工厂注入 → 契约 getsource 锚必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；LLM 客户端存量单测零改动全绿 |

- [ ] Subtask 3.13: 🔴 红 — 编写客户端捕获、接线契约与整链集成失败测试
- [ ] Subtask 3.14: 🟢 绿 — 实现客户端可选依赖与组合根增注
- [ ] Subtask 3.15: 🟡 变异 — 两条路径逐一移除接入、移除异常捕获、移除工厂注入四处突变实证
- [ ] Subtask 3.16: 🔄 重构 — 全量回归（LLM 族单测与集成）

**完成标准/Definition of Done:**
- [ ] 账本（迁移 + 模型 + 仓储）、记录器、客户端捕获完成并接线
- [ ] TDD 循环全部通过
- [ ] 领域新增文件覆盖率 ≥90%，仓储与记录器 ≥85%

---

### Task 4: 组件健康探测

**关联 AC:** AC-2

#### TDD 循环 A：组件健康值对象与探测端口

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_component_health.py`（`ComponentSpec` 空名 242、`COMPONENTS` 恰六项且名唯一、三项关键、`ComponentProbeResult` 负耗时 242、healthy 带 None 耗时 242） |
| 🟢 绿 | 实现 `src/domain/value_objects/health_status.py`、`component_health.py` 与 `src/domain/ports/component_probe.py` |
| 🟡 变异 | 把 `rabbitmq` 的 `critical` 改为 False → 清单断言必红；去掉 healthy 的耗时守卫 → 必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 4.1: 🔴 红 — 编写组件健康值对象失败测试
- [ ] Subtask 4.2: 🟢 绿 — 实现值对象与 `ComponentProbePort`
- [ ] Subtask 4.3: 🟡 变异 — 关键性与耗时守卫突变实证
- [ ] Subtask 4.4: 🔄 重构 — 优化代码

#### TDD 循环 B：探测适配器与工厂

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/monitoring/test_component_probes.py`（连接管理器包装：True → healthy 带耗时、False → unhealthy、抛异常 → 原样上抛；同步调用包装经 `asyncio.to_thread`；RabbitMQ 探测以独立连接连接后关闭、失败时 `detail` 为异常类名；`detail` 不含配置口令）；扩展端口契约（`component_health_probes` 注册、resolve 返回六项且与 `COMPONENTS` 逐一相等）；扩展集成测试（六探测对真实服务全部 healthy；Neo4j 指向断端口后 unhealthy） |
| 🟢 绿 | 实现 `src/infrastructure/monitoring/component_probes.py` 与工厂 `build_component_probes`（`src/infrastructure/config/health_dashboard.py`）；组合根注册 |
| 🟡 变异 | 把 RabbitMQ 探测改为复用发布器连接状态 → 「独立连接」断言必红；去掉同步包装的 `to_thread` → 「不阻塞事件循环」断言必红；工厂漏掉一个探测 → 契约「恰六项」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 4.5: 🔴 红 — 编写探测适配器失败测试并扩展契约与集成
- [ ] Subtask 4.6: 🟢 绿 — 实现三类适配器与工厂并注册
- [ ] Subtask 4.7: 🟡 变异 — 独立连接、线程卸载、工厂完整性三处突变实证
- [ ] Subtask 4.8: 🔄 重构 — 优化代码

**完成标准/Definition of Done:**
- [ ] 六个探测适配器完成并注册
- [ ] TDD 循环全部通过
- [ ] 领域新增文件覆盖率 ≥90%，适配器 ≥85%

---

### Task 5: Agent 枚举、事件读面与追踪键注册

**关联 AC:** AC-3、AC-6、AC-12

#### TDD 循环 A：`AgentRepository.list_all`

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py`（键匹配 `sisys:agent:*`、实体重建、`limit` 0 与 1001 抛 242、损坏条目跳过、Redis 故障包装 103）；扩展 `tests/contracts/test_port_contract_agent_repository.py`（`REQUIRED_METHODS` 增 `list_all`、版本 `v1.1.0`、`compatibility` 含 `v1.0.0`）；扩展集成测试（真实 Redis 写入三个 Agent → `list_all` 含三者；键过期后不再出现） |
| 🟢 绿 | `AgentRepository` 追加 `list_all`；`RedisAgentRepository.list_all` 以 `scan_iter(match=…)` + pipeline `hget` 实现；组合根注册版本升 `v1.1.0` 并写 `compatibility=("v1.0.0",)` |
| 🟡 变异 | 把损坏条目改为抛出 → 「跳过」断言必红；把 `limit` 守卫去掉 → 越界断言必红；把版本改回 `v1.0.0` → 契约断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；Agent 族存量测试零改动（除契约文件的两处同步）全绿 |

- [ ] Subtask 5.1: 🔴 红 — 编写枚举失败测试并同步端口契约
- [ ] Subtask 5.2: 🟢 绿 — 实现端口方法、Redis 实现与注册版本
- [ ] Subtask 5.3: 🟡 变异 — 损坏处理、limit 守卫、注册版本三处突变实证
- [ ] Subtask 5.4: 🔄 重构 — 全量回归（Agent 族验收）

#### TDD 循环 B：span 名与属性键注册

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写键字面断言（`tests/unit/application/test_tracing_decorator.py` 追加或并入服务单测）：`SpanNames.HEALTH_DASHBOARD == "health_dashboard"`、`HEALTH_PROBE == "health.probe"`、`HEALTH_SECTION_PREFIX == "health.section."` 与 20 个 `SpanAttributeKeys` 新键的字面值 |
| 🟢 绿 | 在 `src/application/ports/agent_tracing.py` 的两个常量类追加常量（只增不改既有键） |
| 🟡 变异 | 改任一新键的字面值 → 字面断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；5.7 的追踪族测试零改动全绿 |

- [ ] Subtask 5.5: 🔴 红 — 编写 span 名与键字面断言
- [ ] Subtask 5.6: 🟢 绿 — 追加常量
- [ ] Subtask 5.7: 🟡 变异 — 键字面值突变实证
- [ ] Subtask 5.8: 🔄 重构 — 全量回归（追踪族）

#### TDD 循环 C：`events` 段读面的端口扩展

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/messaging/test_outbox_backlog.py`（PG 发件箱 `count_by_status`/`oldest_pending_at` 的语句稳定子串、有请求 session 时复用与无请求 session 时走 `session_factory`、无待发布行返回 None、PG 故障包装 103；`InMemoryOutboxRepository` 两读方法）；扩展 `tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py`（`count_pending` 的回退与故障包装）与 `tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py`（`collect_as_dict` 委托）；扩展 `tests/contracts/test_port_contract_repositories.py` 的 `TestOutboxRepository.REQUIRED_METHODS` 与本 Story 端口契约（`outbox_repo`/`exception_metrics` 升 v1.1.0、`dead_letter_queue` 新注册）；扩展集成测试（真实 PG：待发布事件与死信的读数、无请求 session 的回退） |
| 🟢 绿 | `OutboxRepository` 追加 `count_by_status`/`oldest_pending_at`（PG 实现补 `oldest_pending_at` 与两方法的独立会话回退，`InMemoryOutboxRepository` 补两方法）；`DeadLetterQueue` 追加 `count_pending`（PG 实现补可选 `session_factory` 与该方法的回退，`InMemoryDeadLetterQueue` 以 `len` 实现）；`ExceptionMetricsPort` 追加 `collect_as_dict`（适配器补委托）；组合根升两处版本并注册 `dead_letter_queue` |
| 🟡 变异 | 去掉 `oldest_pending_at` 的 `status = 'pending'` 谓词（取到已发布行的时间）→ 「无待发布行返回 None」必红；去掉 `InMemoryDeadLetterQueue.count_pending` → `test_protocol_is_runtime_checkable` 必红（联动点的实证）；让适配器的 `collect_as_dict` 返回空字典 → 委托断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；发件箱、死信与异常指标三族的存量测试零改动（契约文件与适配器单测的增量除外）全绿 |

- [ ] Subtask 5.9: 🔴 红 — 编写事件读面失败测试并同步端口契约
- [ ] Subtask 5.10: 🟢 绿 — 扩展三个端口的读面并注册 `dead_letter_queue`
- [ ] Subtask 5.11: 🟡 变异 — 待发布谓词、内存死信方法、适配器委托三处突变实证
- [ ] Subtask 5.12: 🔄 重构 — 三族存量测试零回归

**完成标准/Definition of Done:**
- [ ] `list_all`、追踪键常量与 `events` 段三个读面完成并接线
- [ ] TDD 循环全部通过
- [ ] Agent 族、追踪族与消息族存量测试零回归

---

### Task 6: 仪表盘聚合服务与用例

**关联 AC:** AC-1、AC-2、AC-3、AC-4、AC-5、AC-6、AC-12

#### TDD 循环 A：DTO 族与 `HealthDashboardPort`

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/application/ports/test_health_dashboard.py`（各 DTO 构造、负计数 242、`within_target` 与 `p95_ms` 的同 None 关系、`hit_rate` 越界 242） |
| 🟢 绿 | 实现 `src/application/ports/health_dashboard.py`（DTO 族、`HealthDashboardPort`） |
| 🟡 变异 | 去掉 `within_target` 同 None 守卫 → 必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 6.1: 🔴 红 — 编写 DTO 族失败测试
- [ ] Subtask 6.2: 🟢 绿 — 实现 DTO 族与端口
- [ ] Subtask 6.3: 🟡 变异 — 同 None 守卫突变实证
- [ ] Subtask 6.4: 🔄 重构 — 优化代码

#### TDD 循环 B：系统状态推导纯函数

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `derive_system_health` 的规则表用例（全健康 → healthy；关键组件不健康 → unhealthy；仅非关键不健康 → degraded；Agent FAILED → degraded；检索 P95 超目标 → degraded；活跃会话达上限 → degraded；死信待处理 → degraded；最老待发布年龄超过 `outbox_stale_seconds` → degraded；任一段 degraded → 不得 healthy；多条件并存的短路优先级） |
| 🟢 绿 | 实现 `src/application/services/health_dashboard_service.py` 的模块级纯函数与 `DashboardPolicy` |
| 🟡 变异 | 交换 unhealthy 与 degraded 两条规则的顺序 → 短路优先级断言必红；删掉 `build_degraded` 合取 → 「降级不得报绿」必红；删掉死信规则 → 「死信待处理判降级」必红；还原后绿 |
| 🔄 重构 | 规则表保持单一短路链，运行 `ruff` + `mypy` |

- [ ] Subtask 6.5: 🔴 红 — 编写状态推导失败测试
- [ ] Subtask 6.6: 🟢 绿 — 实现纯函数与策略对象
- [ ] Subtask 6.7: 🟡 变异 — 规则顺序、降级合取、死信规则三处突变实证
- [ ] Subtask 6.8: 🔄 重构 — 优化代码

#### TDD 循环 C：六段编排与段级容错

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/application/services/test_health_dashboard_service.py` 的编排用例（基础端口以 `AsyncMock(spec=...)`/`MagicMock(spec=...)` 替身，时钟注入）：六段齐全且字段来自各端口；六探测并发（带延迟的替身总耗时约等于最慢者）；探测超时 → `unhealthy` + `timeout`；探测异常 → `unhealthy` + 异常类名；六段各注入一种失败 → 只有该段 `available=False` 且 `error_code` 为异常码；全段失败 → `status` 非 healthy；评估读取走 `snapshot_repository.load` + `from_snapshot`，损坏快照按无评估处理；Agent 段排序与 200 上限；活跃会话与失败计数；UTC 的今日/本月/趋势窗口推导（含月初与跨日边界）；`trend` 补齐 24 个桶（无数据的小时补 0）；`by_model` 聚合；`events` 段三个子源（发件箱两读、死信、异常计数）的编排与子源容错、最老待发布年龄由 `clock` 单时间锚派生、异常键拆码与 `UNCODED`、`total` 等于 `by_code` 之和；PostgreSQL 往返恰 5 次；`CancelledError` 透传；**只读**——替身的写方法零调用 |
| 🟢 绿 | 实现 `HealthDashboardService`（keyword-only 构造：`probes`、`latency`、`token_ledger`、`agent_repository`、`snapshot_repository`、`cache_metrics`、`outbox_repository`、`dead_letter_queue`、`exception_metrics`、`tracing`、可选 `policy` 与 `clock`）；六段以 `asyncio.gather(return_exceptions=True)` 并发，段级异常 → `error_code`；`events` 段内三个子源再以 `gather(return_exceptions=True)` 容错 |
| 🟡 变异 | 把探测改为串行 → 并发耗时断言必红；去掉 `wait_for` → 超时断言必红（或超时）；让某段异常外溢 → 「视图不抛」必红；把窗口时区改成本地时区 → UTC 边界断言必红；在服务里调用 `agent_checkpoint.restore` → 只读通道断言必红；让年龄脱离单时间锚（改用仓储返回后的当前时刻）→ 同锚断言必红；还原后绿 |
| 🔄 重构 | 段构建拆分为私有方法，运行 `ruff` + `mypy` |

- [ ] Subtask 6.9: 🔴 红 — 编写编排、容错、窗口、事件段与只读失败测试
- [ ] Subtask 6.10: 🟢 绿 — 实现聚合服务
- [ ] Subtask 6.11: 🟡 变异 — 串行化、去超时、异常外溢、时区、只读通道、单时间锚六处突变实证
- [ ] Subtask 6.12: 🔄 重构 — 优化代码

#### TDD 循环 D：span 发射

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展服务单测（`tracing` 以可记录上下文管理器的手写薄替身——记录 span 名与属性）：根 span 名与属性取值；每个探测一个 `health.probe` 子 span；每段一个 `health.section.<段名>` 子 span；`create_span` yield None 时结果与可用分支逐字段相等；span 写入抛错不影响返回值；属性不含 None |
| 🟢 绿 | 实现服务内的 span 发射（根 span 包裹整个构建；探测与分段子 span 分别包裹对应调用；None 判空） |
| 🟡 变异 | 去掉根 span 的属性写入 → 属性断言必红；去掉 None 判空 → 降级断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 6.13: 🔴 红 — 编写 span 发射失败测试
- [ ] Subtask 6.14: 🟢 绿 — 实现 span 发射
- [ ] Subtask 6.15: 🟡 变异 — 属性写入与 None 判空两处突变实证
- [ ] Subtask 6.16: 🔄 重构 — 优化代码

#### TDD 循环 E：查询用例与组合根注册

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/application/use_cases/test_get_health_dashboard.py`（透传）与端口契约的 `health_dashboard_service`/`health_dashboard_use_case` 维度（注册、interface、SINGLETON、工厂依赖名 getsource 锚、resolve 可达、私有依赖属性 isinstance 内省锚） |
| 🟢 绿 | 实现 `src/application/use_cases/get_health_dashboard.py`；组合根注册两个端口 |
| 🟡 变异 | 工厂漏注任一依赖 → getsource 锚与内省锚必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 6.17: 🔴 红 — 编写用例测试并扩展端口契约
- [ ] Subtask 6.18: 🟢 绿 — 实现用例并注册两个端口
- [ ] Subtask 6.19: 🟡 变异 — 逐依赖移除注入的突变实证
- [ ] Subtask 6.20: 🔄 重构 — 优化代码

**完成标准/Definition of Done:**
- [ ] 聚合服务与用例完成并注册
- [ ] TDD 循环全部通过
- [ ] 应用层新增文件覆盖率 ≥90%

---

### Task 7: REST 端点与网关准入

**关联 AC:** AC-7、AC-10

#### TDD 循环 A：路由与响应模型

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_health_dashboard_routes.py`（裸 `FastAPI()` + 异常上下文中间件 + 异常处理器 + 路由工厂注入用例替身，`test_system_routes.py:16-30` 形态）：admin → 200 且响应模型各字段与 DTO 一致、None → null；非 admin → 403 + `EXCEPTION_204`；响应模型校验拒绝缺字段的 payload |
| 🟢 绿 | 实现 `src/interfaces/api/health_dashboard.py`（响应模型族、`create_health_dashboard_router(get_dashboard_use_case, auth_service=None, get_current_user_override=None)`、`_require_admin` 判定、DTO → 模型映射） |
| 🟡 变异 | 去掉函数体内的 admin 判定 → 403 断言必红；把映射里任一字段错位 → 逐字段断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 7.1: 🔴 红 — 编写路由失败测试
- [ ] Subtask 7.2: 🟢 绿 — 实现路由与响应模型
- [ ] Subtask 7.3: 🟡 变异 — admin 判定与字段映射突变实证
- [ ] Subtask 7.4: 🔄 重构 — 优化代码

#### TDD 循环 B：网关准入与认证矩阵

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 更新 `tests/unit/domain/services/test_gateway_route_policy.py`（具名规则计数 11 → 12、新规则解析为 `admin` + 标准档）与 `tests/unit/interfaces/api/test_app.py`（`_PROTECTED_OPERATIONS` 增一行）；运行确认对账用例红（路由表已有端点而矩阵/规则未同步） |
| 🟢 绿 | `gateway_route_policy.py` 增具名规则 `system-dashboard` 并同步 docstring 的规则计数；`create_app()` 挂载路由 |
| 🟡 变异 | 去掉规则的 `required_role` → admin 门双向对账必红；去掉路由函数体判定 → 对账必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；`test_arch_api_gateway.py` 与 `test_arch_rest_api.py` 零改动全绿 |

- [ ] Subtask 7.5: 🔴 红 — 更新路由表与认证矩阵期望并确认红
- [ ] Subtask 7.6: 🟢 绿 — 增网关规则并挂载路由
- [ ] Subtask 7.7: 🟡 变异 — 规则角色要求与路由级判定两处突变实证（双向）
- [ ] Subtask 7.8: 🔄 重构 — 既有网关与 REST 架构测试零改动全绿

#### TDD 循环 C：openapi 契约转绿

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 运行 Task 0 的 `tests/contracts/test_api_contract_health_dashboard.py`，确认仍红的原因只剩运行时结构差异 |
| 🟢 绿 | 对齐 yaml 与运行时（方法集、`operationId`、响应 schema 字段）使其全绿 |
| 🟡 变异 | 从 yaml 删掉任一响应字段 → 结构对账必红；把 `security` 改为 `[]` → 安全声明断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 7.9: 🔴 红 — 确认契约测试剩余红因
- [ ] Subtask 7.10: 🟢 绿 — 对齐 yaml 与运行时
- [ ] Subtask 7.11: 🟡 变异 — 删字段与改安全声明两处突变实证
- [ ] Subtask 7.12: 🔄 重构 — `test_api_contract_rest_api.py` 零改动全绿

**完成标准/Definition of Done:**
- [ ] 端点挂载、网关准入与契约对齐完成
- [ ] TDD 循环全部通过
- [ ] 接口层新增与改动文件覆盖率 ≥85%

---

### Task 8: CLI system 命令组

**关联 AC:** AC-8

#### TDD 循环 A：命令与控制器

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/cli/test_system_commands.py`（stub resolve 先例 `test_cli_framework.py` 的 `_stub_resolve_factory`）：`system health`/`monitor --help` 退出 0；`health --format table` 输出含六组件名；`monitor` 三格式各退出 0 且 `json` 含 `status`、table/pretty 含摘要行字段；`--dry-run` 输出含 `health_dashboard_use_case`、`--mock` 含 `mock: true` 且二者零端口解析；`--format` 非法值退出 2；DomainError 向上传播由入口统一映射 |
| 🟢 绿 | 实现 `src/interfaces/cli/commands/system_commands.py`（`build_app(resolve)`，两命令声明共享参数注解）与 `controllers/system_controller.py`（`PORT_NAME`、`run_health`、`run_monitor`——摘要行在控制器内摊平为扁平字典，避免表格格式化器对嵌套值做 `str()` 展平） |
| 🟡 变异 | 把 `PORT_NAME` 改为服务端口名 → 契约消费对断言必红；去掉摘要摊平 → 表格字段断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 8.1: 🔴 红 — 编写命令与控制器失败测试
- [ ] Subtask 8.2: 🟢 绿 — 实现命令与控制器
- [ ] Subtask 8.3: 🟡 变异 — 端口名与摘要摊平两处突变实证
- [ ] Subtask 8.4: 🔄 重构 — 优化代码

#### TDD 循环 B：挂载与契约

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展端口契约（两条命令-端口消费对注册可达）与架构测试（`create_cli_app(...)` 的 `--help` 可见 `system`） |
| 🟢 绿 | `src/interfaces/cli/main.py` 挂载 `system` 组并更新 `_APP_HELP`（「六模块」→ 列出七模块） |
| 🟡 变异 | 去掉挂载 → `--help` 断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；`test_cli_framework.py` 与 7-1 契约文件零改动全绿 |

- [ ] Subtask 8.5: 🔴 红 — 扩展契约与架构测试
- [ ] Subtask 8.6: 🟢 绿 — 挂载命令组
- [ ] Subtask 8.7: 🟡 变异 — 移除挂载的突变实证
- [ ] Subtask 8.8: 🔄 重构 — CLI 族存量测试零改动全绿

**完成标准/Definition of Done:**
- [ ] `sisys system health` 与 `monitor` 可用
- [ ] TDD 循环全部通过
- [ ] CLI 新增文件覆盖率 ≥85%

---

### Task 9: SDD 架构约束验证测试

**关联 AC:** AC-11

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。
> 它验证前面 Task 创建的代码是否符合六边形架构与「查询面零事件零副作用」规则。

#### 架构验证测试实现

- [ ] Subtask 9.1: 创建 `tests/unit/architecture/test_arch_health_dashboard.py`——复用 `test_arch_rest_api.py` 的 `_iter_imports` 形态（AST 全量，含延迟 import）
- [ ] Subtask 9.2: 实现分层守护验证器（新增 interfaces 文件零 `composition_root`/`src.infrastructure` import；domain 新增文件第三方 import 零命中；聚合服务零 `AgentCheckpointPort` import）
- [ ] Subtask 9.3: 实现查询面守护验证器（四个模块零事件发布依赖；服务与用例零写方法调用——按属性名精确匹配）
- [ ] Subtask 9.4: 实现循环依赖检测（新增模块级 import 的有向图深度优先判环 + 判环器自检，`test_arch_api_gateway.py:344-383` 形态——使用 ruff/isort 既有的导入秩序，不引入新工具）与接线断言承载文件复核（`_WIRING_ASSERTION_FILES` 同款）
- [ ] Subtask 9.5: 运行完整测试套件并生成报告

**完成标准/Definition of Done:**
- [ ] 所有架构/约束测试通过
- [ ] 每个验证器配「内存样本自检」（旧写法必被识别、合法写法必放行）
- [ ] 任何违规都会导致测试失败
- [ ] 循环依赖检测使用 ruff/isort（不引入额外工具）

---

### Task 10: 性能、并发与集成收口

**关联 AC:** AC-9

#### TDD 循环 A：全量装配下的性能与并发

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/integration/test_integration_health_dashboard.py`：20 路并发全部 2xx；预热后采样 P95 < 500ms × 并行因子（`test_integration_api_gateway.py:595-651` 形态）；PostgreSQL 往返恰 5 次（账本聚合 2 + 发件箱 2 + 死信 1——手写计数薄包装，`finally` 还原并断言已还原）；三类断链（PostgreSQL/Neo4j/RabbitMQ）的端到端段降级与状态推导；401/403 |
| 🟢 绿 | 修正实现中使断言不成立之处（接线遗漏、查询冗余、串行探测） |
| 🟡 变异 | 给发件箱读面多加一次冗余查询 → 「恰 5 次」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 10.1: 🔴 红 — 编写并发、时延、查询计数与断链集成失败测试
- [ ] Subtask 10.2: 🟢 绿 — 修正实现
- [ ] Subtask 10.3: 🟡 变异 — 冗余查询突变实证
- [ ] Subtask 10.4: 🔄 重构 — 优化代码

#### 收尾回归

- [ ] Subtask 10.5: 四目录并行回归（`pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6 --no-cov -o addopts="--strict-markers --tb=short" -p no:cacheprovider`）；失败项做「相关面隔离复跑 + 预存环境项排除法」甄别并如实记录
- [ ] Subtask 10.6: 门禁自检——`poetry run ruff check src/ tests/`、`poetry run mypy src/` 与改动的测试文件、覆盖率门禁脚本；异常门禁（`tests/unit/domain/exceptions/` 与 `test_exception_handlers.py`）收尾复跑

**完成标准/Definition of Done:**
- [ ] 性能与并发断言通过
- [ ] 四目录回归通过（或等效证据如实记录）
- [ ] 门禁全绿

---

### Task 11: 开发结束验收测试

**关联 AC:** 全部

> **性质说明：** 本 Task 不是功能实现，而是对 Story 收尾阶段的交付物与完成清单进行最终验收。
> 它验证 `src` 以及 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 的完成清单是否已逐项确认，确保 Story 进入 `done` 之前没有遗漏。

#### 开发结束验收测试实现

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/acceptance/test_acceptance_health_dashboard.feature` 中的收尾验收场景（「源码完成清单逐项确认」「测试完成清单逐项确认」） |
| 🟢 绿 | 编写 `tests/acceptance/test_acceptance_health_dashboard.py` 的 BDD 步骤实现（新增源码模块可导入、新增测试文件 `pytest --collect-only` 收集数大于 0、关键标识的 AST 身份断言——7-3 `:1429-1741` 形态） |
| 🔄 重构 | 收敛场景命名、统一断言表达、保持步骤函数可维护性；复核场景绑定对账用例（35 == 35） |

- [ ] Subtask 11.1: 场景 1 — 验证 `src` 完成清单的逐项确认
- [ ] Subtask 11.2: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认
- [ ] Subtask 11.3: 运行开发结束验收测试并确认通过
- [ ] Subtask 11.4: 运行 `pytest`、`ruff check`、`mypy` 进行收尾校验

**完成标准/Definition of Done:**
- [ ] `src` 完成清单已逐项验证确认
- [ ] `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单已逐项验证确认
- [ ] 开发结束验收测试通过
- [ ] Story 可进入 `done`

---

## 📝 Dev Notes 开发笔记

### 相关架构模式和约束 Architecture Patterns & Constraints

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md) §1.4 关键架构指标（L166-186）、§14.4 可观测性设计（L2687-2703）、§13 完整目录结构；[`interface-design.md`](../../../docs/architecture/interface-design.md) §8.2.10（L1497-1503）、§4.3（L561-563）、§16 可观测性与监控（L1845-1888）；[`sisys-port-management-design.md`](../../../docs/architecture/sisys-port-management-design.md)（端口注册、解析与契约门禁）；[`sisys-uni-exception-design.md`](../../../docs/architecture/sisys-uni-exception-design.md) §3.12

- **架构模式:** 六边形架构 + 端口适配；读侧聚合视图（6-8 高管视图同款：DTO 投影 + 段级容错 + 模块级纯函数状态推导）；适配器包装（探测适配器包装既有连接管理器，不改其实现）；基础端口在领域层统一抽象（设计规则 R1）
- **设计约束:** 领域层零依赖、依赖方向、仓储模式、依赖倒置；可观测组件故障不得影响主链（5-7 DC-7——度量与入账失败只记日志）；查询面零事件零副作用（6-7 至 6-10 口径族）；取不到数据不得报绿（6-8 `derive_health` 判据⑦）
- **接口治理:** 统一端口注册、`PortSpec` 元数据、Registry/Resolver/ContractGate、Composition Root 装配、契约优先、版本化兼容、禁止跨模块直接依赖实现类
- **技术栈:** Python 3.11+、FastAPI 0.111+、Pydantic 2.5+、SQLAlchemy 2.0（既有）、prometheus-client 0.21+、OpenTelemetry SDK 1.44.0（锁定）、Typer 0.24+、PostgreSQL 15+、Redis 7+

### 关键架构决策

**来源:** Story 立项调研（事实 1~26）与下表方案对比；编号 DC-n 供审查轮次引用。

**DC-1 交付形态：JSON API + CLI**

| 方案 | 优点 | 缺点 | 评分 |
|------|------|------|------|
| **JSON API + CLI 表格（选中）** | 路由、端口、CLI 样板与三格式化器全部现成；落在 `/api/v1/**` 自动获得认证、限流与安全头；零安全面扩张；响应模型按 UI 就绪设计，前端接入时直接复用 | 没有浏览器页面，「可视化」以结构化数据与表格承载 | ✅ 9/10 |
| FastAPI 托管静态 HTML 单页 | 有页面可看 | 无前端工程链；静态资源请求不带 Bearer 会落缺省规则被拒；CSP `default-src 'none'` 拦截页内脚本与 fetch，须改 7-3 的安全契约；镜像只打包 `src/`、`configs/` | 4/10 |
| Grafana 看板即代码 | 复用既有看板 JSON | 仓内无 Grafana 服务端清单、provisioning 未渲染、不在 kustomization；安装包栈无 Prometheus；k3s 应用仍是占位模式 | 3/10 |
| React 前端 | 体验最好 | 零支撑：生产镜像无 Node、无构建流程、无静态托管路径（Epic 21/22 范围） | 2/10 |

**DC-2 Token 账本：PostgreSQL 逐次调用明细账本（窗口经 SQL 聚合）**

| 方案 | 优点 | 缺点 | 评分 |
|------|------|------|------|
| **PG 逐次调用明细表（选中——立项裁定改判，原推荐项为小时预聚合）** | 成本可追溯到单次调用（CFO ROI 验证、成本异常下钻）；任何维度的统计都能从明细重算——Epic 11 的任务级/会话级成本熔断需要归因时只需加可空列前向填充，不丢历史；写入是纯 `INSERT`、没有热桶锁竞争；调用类型与耗时顺带可分析。业界同款：LiteLLM 的 `LiteLLM_SpendLogs`（一次请求一行——成本、模型、tokens、metadata、request id）与云厂商的账单明细（来源见「最新技术要点」） | 行数 = 调用数，需要 `occurred_at` 索引与量级增长后的保留策略；窗口聚合是查询时的 `GROUP BY`（月窗口万级行，毫秒级） | ✅ 9/10 |
| PG 小时预聚合表 | 行数极小、无保留问题 | 维度在写入时冻结——按任务/会话归因、单次下钻与价目回溯都做不到；Epic 11 要另建一套存储 | 6/10 |
| Redis 小时计数 | 无迁移 | 持久化取决于 Redis 配置，成本数据可能回退；HINCRBY 需端口扩面 | 4/10 |
| 进程内累计 | 最简单 | 重启归零——「本月」在每次部署后失真 | 2/10 |

**DC-3 真实用量捕获点：LLM 客户端解析成功之后**

| 方案 | 优点 | 缺点 | 评分 |
|------|------|------|------|
| **`LitellmLLMClient` 两条路径解析后调用记录器（选中）** | `src/` 内唯一构造点，一处接入覆盖全部 LLM 调用；`structured_generate` 的用量在外部不可见，只有这里拿得到；不依赖事件链 | 需要给客户端加一个可选构造参数 | ✅ 9/10 |
| 修复既有事件链（拉起监听循环让 `CostMetricsListener` 生效） | 不改客户端 | 链路里的 Token 是静态估算值——修通了也不真；监听循环涉及多 worker 重复消费等独立议题（`deferred-work.md:170` 锚位） | 3/10 |
| `LLMClientPort` 装饰器 | 客户端零改动 | `structured_generate` 返回 Schema 对象，装饰器拿不到 `usage` | 4/10 |
| 新增领域事件承载用量 | 解耦 | 事件链休眠；新增事件要动事件契约、通道映射与三个守护 | 3/10 |

**DC-4 检索打点方式：服务可选构造依赖**

| 方案 | 优点 | 缺点 | 评分 |
|------|------|------|------|
| **两个服务追加 keyword-only 可选依赖（选中）** | 显式、可单测；缺省 None 使存量构造零影响；`interface` 不变（两个端口注册的 interface 绑定具体类，装饰器会造成类型元数据漂移） | 改动两个应用服务文件 | ✅ 9/10 |
| 端口装饰器（组合根包装） | 服务零改动 | `hybrid_search_service` 的 `spec.interface` 是具体类，包装实例不是其子类；判环与契约断言需连锁修改 | 5/10 |
| HTTP 中间件 RED 指标 | 覆盖全部路由 | 只量得到 HTTP 入口，量不到 Agent 运行中的检索；新增中间件会改变 7-3 锁定的中间件层序断言 | 5/10 |
| OTel 自动插桩 | 业界标准 | 仓内只有手动 span，没有 HTTP 自动插桩设施；且同样量不到服务层 | 4/10 |

- **DC-5 延迟分位数**：进程内滑动窗口（10 分钟、2048 样本）自算 nearest-rank 分位数供仪表盘「实时」展示，同时观测到 Prometheus 直方图供服务器侧长期趋势——Python 客户端的 Summary 不在客户端计算分位数、Histogram 只暴露桶计数，进程内分位数只能自算（来源见「最新技术要点」）
- **DC-6 探测超时权威**：聚合服务以 `asyncio.wait_for` 统一施加 2 秒超时；RabbitMQ 探测自带等于该预算的连接超时并自行失败（不依赖外层取消，避免半开连接泄漏）；探测实现自身不设其他超时
- **DC-7 Agent 评估读取走只读通道**：`snapshot_repository.load(agent-evaluation-{agent_id})` + `CheckpointWithEvaluation.from_snapshot`——`AgentCheckpointPort.restore` 是恢复式语义、会把窗口灌回记录器内存（`agent_checkpoint.py:297-300`），查询面不得调用
- **DC-8 访问门为 admin**：仪表盘暴露组件名、Agent 身份与成本——系统内唯一特权角色是 `admin`，网关规则与路由级判定双层把守（7-3 的 admin 门对账用例强制两层一致）
- **DC-9 状态推导是应用层模块级纯函数**：`derive_system_health` 以显式入参的单条短路链推导（6-8 `derive_health` 同款），不读全局、不散落 if 链、不做配置化规则引擎
- **DC-10 时间窗口按 UTC 日历边界、不设时区参数**：与全系统 UTC 口径一致、测试可确定。业界口径：AWS Cost Explorer 的日桶固定为 UTC（「Daily = 12:00:00 AM to 11:59:59 PM UTC」），OpenAI Usage Dashboard 明示「Dashboard data is displayed in UTC」；Stripe 则因图表用账户时区、导出用 UTC 而同一数据两个视图对不上（反例）。本地时区展示是前端职责，日界换算登记 OD-4
- **DC-11 span 通道复用 `AgentTracingPort`**：不新增同义追踪端口、不引入 OTel MeterProvider（FR-CP-04「自适应采样」不属本 Story）；span 名与属性键登记进 5.7 的键注册表
- **DC-12 既有端口版本**：`agent_repository`、`outbox_repo`、`exception_metrics` 追加方法各升 v1.1.0（前两者声明兼容 v1.0.0）；`llm_client` 与两个检索服务的接口未变——版本不动（改版本会让 `test_port_contract_llm_client.py` 等既有断言无谓变红）
- **DC-13 聚合策略是代码常量**：`DashboardPolicy` 缺省值即规格，不新增环境变量（PRD 与 architecture.md 对探测超时、窗口长度、积压阈值零定义——预设可配置项属臆测，7-3 OD-4 同款论证）
- **DC-14 新基础端口落 domain 层**：按设计规则 R1 与 7-3 的 `RateLimiterPort`/`InjectionDetectorPort` 先例；既有 `MetricsPort` 族留在 application/ports（迁层不在本 Story，OD-13）
- **DC-15 `events` 段纳入（立项裁定改判，原推荐项为不纳入）**：运维看板的最小完备集是 RED 三信号加黄金信号的饱和度——错误与队列积压是事件驱动系统的核心信号（来源见「最新技术要点」）；SISYS 的发件箱读面早有半成品（事实 27），台账也记着「靠 SQL 巡检 pending」的运维痛点（`deferred-work.md:170`）。实现上不新建同义端口：`OutboxRepository` 与 `DeadLetterQueue` 各加读方法、`ExceptionMetricsPort` 加读方法，`dead_letter_queue` 为既有 Protocol 首次注册
- **DC-16 积压的降级口径**：`dead_letters_pending > 0` 即降级（死信需人工处置，系统内没有自动出队者）；最老待发布行年龄超过 `outbox_stale_seconds`（300 秒——轮询间隔 1 秒的三百倍）即降级（发布链路停滞——业界把「最老未发布行的年龄」视为比计数更可操作的指标）。阈值是 Story 自定口径（OD-10）；告警与更细的阈值归定时探测专项（OD-7）
- **DC-17 异常计数只做累计、不做窗口**：`ExceptionMetricsImpl` 的计数是进程生命周期的累计值（重启归零），本 Story 如实呈现并在响应字段名上标注口径；窗口化的错误率归可观测性专项（7-3-OD-11 关联）

### 设计要点（实现须遵守）

- **聚合服务的依赖捕获**：`HealthDashboardService` 是 SINGLETON，捕获两个 SCOPED 依赖（`agent_repository`、`snapshot_repository`）——`clear_scoped()` 生产未接线，SCOPED 与 SINGLETON 行为等价（`resolver.py:253`）；注册块上方写明该声明注记（`composition_root.py:2119-2124` 先例）
- **工厂住 `src/infrastructure/config/`**：组合根零私有函数纪律——`build_latency_metrics`、`build_token_usage_ledger`、`build_llm_usage_recorder`、`build_component_probes` 四个工厂放配置模块，组合根只装配；`build_*` 签名带 `resolver` 形参（`spec.impl(resolver=self)` 约定）
- **记录器的单一捕获点**：记录器自身不吞异常；`LitellmLLMClient` 在调用记录器处捕获一切异常并记一条警告——捕获点唯一，单测断言才有判别力
- **入账失败不影响主链**：账本写失败 → 警告日志；LLM 调用的返回值与异常不变
- **`error_code` 只含异常码**：段降级时把 `type(exc).__name__` 与 `exc.code` 写入段（响应不含原始消息与堆栈）
- **探测 `detail` 脱敏**：只写 `timeout` 或异常类名；日志同样不得输出连接串与口令
- **`list_all` 不用 `KEYS`**：`scan_iter(match=…)` + pipeline `hget`，`limit` 生效于收集阶段
- **账本写入是纯 `INSERT`**：一次调用一行；`cost_cny` 以 `Decimal(str(round(value, 6)))` 绑定，读出转 float；聚合在查询侧——`date_trunc('hour', occurred_at AT TIME ZONE 'UTC')` × `model` × `route_type`，合计由仓储对桶逐列求和（单条聚合查询，访问路径 `ix_token_usage_log_occurred_at`）
- **窗口补零**：`trend` 的 24 个小时桶中无数据的小时补 0——响应形状恒定，便于前端直接绘图
- **账本恰 2 次聚合查询**：本月窗口 `[month_start, now)` 与趋势窗口 `[当前小时起点 − 23h, now)`（以当前小时为末桶的 24 个整点桶）；今日合计取本月结果中 `hour_start >= today_start` 的子集
- **账本会话独立**：`record` 与 `query` 都走注入的 `session_factory` 的短事务，不并入请求事务（用量不随请求成败回滚）——集成测试因此按唯一模型名定向清理，不能依赖事务回滚
- **发件箱与死信读面的会话回退**：有请求 session 用请求 session（HTTP 路径的只读查询），没有时经 `session_factory` 走独立会话（CLI 与后台路径）——与 `save` 的回退同款；只给本 Story 新增的读方法加回退，既有方法的会话形态不动
- **年龄只在服务里派生**：`oldest_pending_at()` 返回时间戳，聚合服务以单时间锚（`clock`）计算年龄——与 `generated_at` 同锚
- **异常键拆码**：`collect_as_dict()` 的键是「异常类型」或「异常类型:异常码」，服务按首个冒号拆分；无码归 `UNCODED`；`total` 由 `by_code` 求和
- **`count_by_status` 是全表分组**：发件箱行的保留由 91-2 的清理扩展承担，本 Story 不另加过滤或限制
- **CLI 摘要在控制器内摊平**为扁平字典（表格格式化器对嵌套值只做 `str()` 展平）
- **DTO → 响应模型**：以 `model_validate(dto, from_attributes=True)`（嵌套 frozen dataclass）或逐字段映射实现，二者选一；契约测试锁定 JSON 形态
- **不代写 Gauge**：聚合服务不调用 `metrics.record_sessions` 等 Gauge 写方法（查询面零副作用）；存量 Gauge 无写入方的现状归 7-3-OD-11

### 范围边界

| 面 | 在本 Story 内 | 不在本 Story 内（归宿） |
|----|---------------|--------------------------|
| 触点 | REST `GET /api/v1/system/dashboard`；CLI `sisys system health` 与 `monitor` | 浏览器页面、Grafana 看板（OD-1）；`sisys system auth/route` 与 `sisys config` 命令族（`7-1-DF2` 剩余部分，顺延） |
| 数据源 | 六个基础设施组件探测；Agent 状态与评估分数；真实 Token 与成本；检索延迟；缓存命中率；发件箱积压、死信待处理数与异常计数 | 云端 LLM 可用性（OD-5）；事件处理成功率与消费者滞后（OD-6）；可用性比率与连续失败计数（OD-7）；缓存命中延迟分位数（OD-8）；请求级 RED 指标（OD-9） |
| 存储 | 一张逐次调用明细表与一条迁移；无配置项变更 | 成本明细的保留策略（OD-15）、按 Agent/任务的 Token 归因（OD-3）；部署面（compose、k3s、Prometheus 接线——7-3-OD-13） |
| 事件 | 零事件 | 事件消费基建（`deferred-work.md:170` 锚位，不触发） |
| 既有代码 | 两个检索服务与 LLM 客户端各加一个可选依赖；`AgentRepository` 加一个方法；`OutboxRepository`、`DeadLetterQueue`、`ExceptionMetricsPort` 各加读方法；网关路由表加一条规则 | `MetricsPort` 迁层与扩面（7-3-OD-11）；独立就绪探针（7-3-OD-13）；`equilibrium_security` 路由挂载（`7-2-DF3`）与 Story 1-12 的安全监控仪表盘（等保接线专项） |

### AC 一致性校验（`docs/developer/story-ac-consistency-check.md` 五维）

| # | 参数名 | architecture.md 值 | Story AC 值 | 一致性 | 差异说明 |
|---|--------|-------------------|-------------|--------|----------|
| 1 | 检索延迟 P95 目标 | <800ms（MVP）/ <500ms（V1）/ <300ms（V2），§1.4 L170 | `target_p95_ms = 800`（AC-5） | ✅ | 当前阶段取 MVP 值；V1 值不适用于本阶段 |
| 2 | 并发 Agent 会话 | MVP 10 / V1 50 / V2 200，§1.4 L175 | `max_sessions = 10`（AC-3） | ✅ | 取 MVP 值 |
| 3 | 系统可用性 | MVP 99%，§1.4 L174 | epics「API 可用性≥99%」以并发场景成功率承载（AC-9） | ✅ | prd NFR-IF-05 只给 V1/V2 值（`prd.md:2557`）；可用性比率不可在测试中证明，口径同 7-3-OD-10 |
| 4 | 仪表盘刷新延迟 | 无对应条目 | P95 < 500ms（epics `:2756`） | ➕ 架构扩展 | Story 自定性能口径，登记 OD-10 |
| 5 | 应用端口 | 8000（技术栈章节） | 不新增端口 | ✅ | 端点挂在既有应用端口 |
| 6 | API 路径 | `/system/health`、`/system/metrics`（interface-design §8.2.10） | 新增 `/api/v1/system/dashboard`，同族同前缀 | ➕ 架构扩展 | interface-design §8.2.10 随 Task 0 同步补行 |
| 7 | 存储层端口命名 | `l0_storage`…`l5_graph` | 本 Story 不新增存储层端口；新端口名不含层号 | ✅ | 账本仓储不是六层存储端口 |
| 8 | 配置字段 | 无探测超时、窗口长度、趋势时长的定义 | 代码常量（`DashboardPolicy`），不新增环境变量 | ✅ | `.env.example` 零改动 |
| 9 | 超时值 | LLM 调用超时 600 秒、单轮 30 秒等与本 Story 无交集 | 探测超时 2 秒（Story 自定） | ➕ 架构扩展 | 归 OD-10 |
| 10 | 依赖版本 | OpenTelemetry 追踪（§2.5） | 零新增运行时依赖 | ✅ | |
| 11 | 积压降级阈值 | 无对应条目 | 死信待处理数大于 0 即降级；最老待发布行年龄超过 300 秒即降级（AC-12） | ➕ 架构扩展 | Story 自定口径，归 OD-10 |

### 最新技术要点（规范依据）

| 要点 | 结论 | 来源 |
|------|------|------|
| Python 客户端的分位数 | `Summary` 不在客户端计算分位数；`Histogram` 只暴露桶计数、`_sum`、`_count`——分位数在 PromQL 查询里算（`histogram_quantile`）。进程内实时分位数必须自算 | [prometheus/client_python Histogram](https://prometheus.github.io/client_python/instrumenting/histogram/)、[Prometheus Histograms and summaries](https://prometheus.io/docs/practices/histograms/)（2026-12-08 查证） |
| `Histogram` 构造与缺省桶 | `Histogram(name, documentation, labelnames=(), namespace='', subsystem='', unit='', registry=REGISTRY, buckets=DEFAULT_BUCKETS)`；`DEFAULT_BUCKETS` = `.005, .01, .025, .05, .075, .1, .25, .5, .75, 1.0, 2.5, 5.0, 7.5, 10.0`（+Inf 自动追加） | 同上 |
| OTel 语义约定 | `http.server.request.duration`（Histogram，单位 `s`，Stable）的 ExplicitBucketBoundaries 为 `[0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10]`——与 Python 客户端缺省桶逐值相同；本 Story 的操作级延迟直方图沿用该边界与「秒为单位」的命名惯例（`sisys_operation_duration_seconds`） | [Semantic conventions for HTTP metrics](https://opentelemetry.io/docs/specs/semconv/http/http-metrics/)（2026-12-08 查证） |
| OTel 全局 provider 的 Once 闩锁 | 1.44.0 的 `set_tracer_provider` 经 `_TRACER_PROVIDER_SET_ONCE.do_once`——单复位变量不恢复 re-set 能力，须双复位（`PhoenixTracer.reset_for_testing`） | 仓内实证：`src/infrastructure/monitoring/otel_config.py:315-337`、5-7 R1 批 K2 |
| 健康端点的信息披露分级 | 探针端点匿名只返回顶层状态；组件级细节须授权角色可见（`show-details=when-authorized` + roles） | [Spring Boot Actuator — Endpoints](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html)、[Should the Actuator health endpoint show details?（Safeguard.sh）](https://safeguard.sh/resources/blog/spring-boot-actuator-health-show-details)（2026-12-08 查证） |
| LLM 成本的记账粒度 | LiteLLM 把每次请求的成本、模型、tokens、metadata、request id 逐条写入 PostgreSQL 的 `LiteLLM_SpendLogs`，经 `/spend/logs` 读取；明细默认无限增长，官方另提供保留期配置 | [LiteLLM — Spend Tracking](https://docs.litellm.ai/docs/proxy/cost_tracking)、[LiteLLM — What is stored in the DB](https://docs.litellm.ai/docs/proxy/db_info)、[LiteLLM — Maximum Retention Period for Spend Logs](https://docs.litellm.ai/docs/proxy/spend_logs_deletion)（2026-12-08 查证） |
| 用量看板的日界时区 | AWS Cost Explorer 的日桶固定 UTC；OpenAI Usage Dashboard 固定 UTC；Stripe 的图表用账户时区而导出用 UTC——同一数据两个视图对不上（反例） | [AWS — Explore your data in the Billing and Cost Management console](https://docs.aws.amazon.com/cost-management/latest/userguide/bcm-lite-ce-exploring-data.html)、[OpenAI Help Center — Reviewing API usage and costs](https://help.openai.com/en/articles/10478918-reviewing-api-usage-and-costs)、[Stripe — Analytics](https://docs.stripe.com/billing/subscriptions/analytics)（2026-12-08 查证） |
| 运维看板的必备信号 | RED 方法 = Rate / Errors / Duration；SRE 四大黄金信号 = 延迟 / 流量 / 错误 / 饱和；事件驱动系统的看板须含队列深度、最老消息年龄与死信深度；事务发件箱的对应指标 = 待发布行数与最老未发布行的年龄，年龄比计数更可操作 | [The RED Method（Tom Wilkie，GrafanaCon EU 2018）](https://grafana.com/files/grafanacon_eu_2018/Tom_Wilkie_GrafanaCon_EU_2018.pdf)、[Google SRE Book — Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems)、[Queue Depth as an Early Warning System](https://medium.com/@mark.w.1987/queue-depth-as-an-early-warning-system-reading-message-queues-before-they-become-incidents-fb31bbee4a42)、[WarpStream — Kafka consumer lag is the wrong metric](https://www.warpstream.com/blog/the-kafka-metric-youre-not-using-stop-counting-messages-start-measuring-time)（2026-12-08 查证） |
| aio_pika 短连接 | `aio_pika.connect(host, port, login, password, virtualhost, timeout=…)`；探测用 `connect`（非发布器的 `connect_robust`），用毕即关 | 仓内用法 `src/infrastructure/messaging/rabbitmq_publisher.py:45-51`；`timeout` 形参以锁定版本的签名实测为准（落码时核对 `aio_pika.connect` 签名） |

### 项目结构说明 Project Structure（本 Story 相关面）

```
src/
├── composition_root.py                       # 端口注册（七个新注册端口 + 六处既有注册增注）
├── domain/
│   ├── ports/
│   │   ├── component_probe.py                # 组件探测基础端口 ⭐（R1）
│   │   ├── latency_metrics.py                # 延迟度量基础端口 + 操作名常量 ⭐（R1）
│   │   ├── token_usage_ledger.py             # Token 用量账本基础端口 ⭐（R1）
│   │   ├── agent_repository.py               # 追加 list_all（v1.1.0）
│   │   ├── outbox.py                         # 追加 count_by_status / oldest_pending_at（v1.1.0）
│   │   └── dead_letter_queue.py              # 追加 count_pending（为该 Protocol 首次注册端口）
│   ├── services/
│   │   ├── latency_percentiles.py            # nearest-rank 分位数纯函数 ⭐
│   │   └── gateway_route_policy.py           # 追加具名规则 system-dashboard
│   └── value_objects/
│       ├── health_status.py                  # HealthStatus ⭐
│       ├── component_health.py               # ComponentSpec / COMPONENTS / ComponentProbeResult ⭐
│       ├── latency.py                        # LatencyWindow / LatencySnapshot ⭐
│       └── token_usage.py                    # TokenUsage* 值对象族 ⭐
├── application/
│   ├── ports/
│   │   ├── health_dashboard.py               # DTO 族 + HealthDashboardPort ⭐（R2）
│   │   ├── agent_tracing.py                  # SpanNames / SpanAttributeKeys 增键
│   │   └── exception_metrics_port.py         # 追加 collect_as_dict（v1.1.0）
│   ├── services/
│   │   ├── health_dashboard_service.py       # 聚合服务 + derive_system_health + DashboardPolicy ⭐
│   │   ├── hybrid_search_service.py          # 可选依赖 latency + 计时
│   │   └── layered_retrieval_service.py      # 可选依赖 latency + 两入口计时
│   └── use_cases/
│       └── get_health_dashboard.py           # 查询用例 ⭐
├── infrastructure/
│   ├── config/
│   │   ├── latency_metrics.py                # build_latency_metrics ⭐
│   │   ├── token_usage.py                    # build_token_usage_ledger / build_llm_usage_recorder ⭐
│   │   └── health_dashboard.py               # build_component_probes ⭐
│   ├── monitoring/
│   │   ├── latency_metrics.py                # SlidingWindowLatencyMetrics ⭐
│   │   ├── llm_usage_recorder.py             # LLMUsageRecorder ⭐
│   │   ├── component_probes.py               # 三类探测适配器 ⭐
│   │   └── exception_metrics_adapter.py      # 补 collect_as_dict 委托
│   ├── messaging/
│   │   ├── inmemory_dead_letter_queue.py     # 补 count_pending（isinstance 联动点）
│   │   └── outbox/
│   │       ├── outbox_repository.py          # 补 oldest_pending_at 与两读方法的独立会话回退
│   │       ├── inmemory_outbox.py            # 补两读方法
│   │       └── postgres_dead_letter_queue.py # 构造器补可选 session_factory + count_pending 回退
│   ├── storage/
│   │   ├── postgresql/
│   │   │   ├── models/token_usage.py         # TokenUsageLogModel ⭐
│   │   │   └── repository/token_usage_ledger_repository.py   # PostgreSQLTokenUsageLedger ⭐
│   │   └── redis/redis_agent_repository.py   # list_all
│   └── external_services/llm/litellm_llm_client.py   # 可选依赖 usage_recorder + 捕获
├── interfaces/
│   ├── api/health_dashboard.py               # 路由 + 响应模型 + admin 门 ⭐（R4）
│   └── cli/
│       ├── main.py                           # 挂载 system 组
│       ├── commands/system_commands.py       # health / monitor ⭐
│       └── controllers/system_controller.py  # ⭐
└── entrypoints/api_app.py                    # 挂载仪表盘路由

deploy/postgresql/alembic/versions/019_token_usage_log.py   # ⭐ 逐次调用明细表 + occurred_at 索引
docs/api/openapi.yaml                                         # /system/dashboard + 响应 schema 族
```

（⭐ 为本 Story 新增；其余为既有文件的增量改动。完整四层目录见 `architecture.md` §13。）

### 回归面清单（必然受影响的既有资产——实现时逐项同步）

| 既有资产 | 影响 | 处置 |
|----------|------|------|
| `tests/unit/interfaces/api/test_app.py`（`:163-224`） | 新端点必须进认证矩阵，否则对账用例红 | `_PROTECTED_OPERATIONS` 增 `("GET", "/api/v1/system/dashboard")`（保持字典序位置） |
| `tests/unit/domain/services/test_gateway_route_policy.py`（`:203-207`） | 具名规则计数被锁 | 11 → 12 并同步 docstring |
| `tests/contracts/test_port_contract_agent_repository.py`（`:53`、`:69-70`） | 端口方法集与版本被锁 | `REQUIRED_METHODS` 增 `list_all`、版本 `v1.1.0` |
| `tests/contracts/test_port_contract_repositories.py`（`:176-181`） | `TestOutboxRepository.REQUIRED_METHODS` 锁四个方法（`hasattr`） | 增 `count_by_status` 与 `oldest_pending_at` |
| `tests/unit/infrastructure/messaging/test_idempotency_retry.py`（`:245-248`） | `isinstance(InMemoryDeadLetterQueue(), DeadLetterQueue)` 按方法存在性判定 | `InMemoryDeadLetterQueue` 同步实现 `count_pending`——漏了必红（事实 30 的联动点） |
| `test_postgres_dead_letter_queue.py`、`test_exception_metrics_adapter.py` | PG 死信与异常适配器追加读方法 | 只追加用例 |
| `tests/unit/domain/ports/test_outbox_repository.py`、`tests/integration/test_integration_layer_collaboration.py` 的发件箱替身；`test_event_bus_architecture.py:80-86` | 显式继承 `OutboxRepository` 但无 `isinstance` 判定；后者只查 `save` 签名 | 零改动（事实 30） |
| `tests/unit/architecture/test_arch_api_gateway.py`（`:240-272`） | admin 门双向对账自动纳入新端点 | 零改动——新增规则与路由级判定同时到位即绿；只加规则不加判定必红 |
| `tests/unit/architecture/test_arch_rest_api.py` | 认证依赖三写法检测器自动纳入新路由 | 零改动——路由函数带 `Depends(get_current_user)` 即绿 |
| `tests/contracts/test_api_contract_rest_api.py`（`:186-198`、`:430-433`） | `_REST_FAMILY_PREFIXES` 不含新端点 | 零改动——新端点的契约防线由本 Story 的契约测试自带 |
| 两个检索服务的存量单测、`test_port_contract_search_services.py`、`test_port_contract_layered_retrieval.py` | 构造器追加可选依赖 | 零改动——位置参数构造与 `spec.interface` 断言不受影响；只追加用例 |
| `test_litellm_llm_client.py`、`test_port_contract_llm_client.py` | 客户端追加可选依赖 | 零改动——只追加用例；版本不动 |
| `tests/contracts/test_port_contract_unified_cli.py` | 7-1 的 12 命令 / 13 消费对口径 | 零改动——其对象是 7-1 的 AC-5 表；本 Story 的消费对在新契约文件守护 |
| `tests/unit/interfaces/cli/test_cli_framework.py` | 六模块可见断言为非排他 | 零改动 |
| `tests/contracts/test_event_channel_mapping_report.py`（`:25`）等事件守护 | `_FROZEN_EVENT_COUNT = 56` | 零改动全绿（零事件证据） |
| 追踪族（5-7/5-8/5-9 的单测、集成、验收） | `SpanNames`/`SpanAttributeKeys` 增键、全局 provider 纪律 | 零改动全绿——只增不改既有键；本 Story 验收文件自带双复位 |
| `docs/architecture/architecture.md`（全文 CRLF） | 文档同步 | Edit 工具保留原换行形态；`git diff --check` 把 CR 报成尾随空白属误报 |
| `architecture.md:155-160`（infrastructure→application 的表述） | 与强制契约不符的存量漂移 | 不随本 Story 清理（事实 26）；本 Story 以 `.importlinter` 为准 |

### 前一个故事学习经验 Lessons Learned from Previous Story

**来源:** [Story 7-3-api-gateway-unified-entry](./7-3-api-gateway-unified-entry.md)（五轮审查收敛）、[Story 7-2-rest-api-interface](./7-2-rest-api-interface.md)、[Story 7-1-cli-command-interface](./7-1-cli-command-interface.md)

**关键学习/Key Learnings:**
- **「已实现未接线」是 dev 后审查的 P0 形态**（Epic 4 教训，7-3 以链路接线断言清单落实到 Task 11）：登记面完整不等于运行面接线——本 Story 的每条接线都配了不经旁路的端到端证据（真实检索后样本 +1、真实 LLM 调用后 calls +1、InMemory 导出器里的 span）
- **恒真断言的两类新形态**（7-3 Round 2~5）：守护正则自身永不匹配、失败路径在成功路径上不可达——本 Story 的每个守护验证器配内存样本自检；「X 失败时不得 Y」类用例（入账失败不影响返回、span 不可用不影响构建）落码后必做变异
- **验收模板只取其形不取其瑕**：模板 `test_acceptance_postgresql_relational_layer.py` 的 AC-3/AC-5 多数步骤体是 `pass`——本 Story 承其结构（`@scenario` 显式绑定、按 AC 分节、fixture 按名注入）并禁 `then` 占位
- **测试文件命名不带故事编号**（4-1c 裁定）——epics 的名义文件名在「测试分类与归属」注记中映射到功能性命名
- **集成测试的计数断言用手写薄包装与哨兵**（用户裁定 2026-12-08）——账本查询计数照此办理，`finally` 还原并断言已还原
- **新增受保护端点必同步认证矩阵；admin 门必须网关规则与路由级判定同时到位**（7-3 的对账用例强制）
- **Prometheus 注册表是进程级资源**：`clear_singleton()` 后重建绑定默认 REGISTRY 的实例必抛 Duplicated timeseries（5.x 教训）——延迟度量以模块级实例缓存对齐生命周期
- **OTel 全局 provider 须双复位**（5-7 R1 批 K2）——验收文件自带 function-scope autouse 兜底
- **文档修订精确到行、台账落档逐条处置**（7-3 Task 0 的 0.5~0.8 形态）

**应用到本故事/Applied to This Story:**
- [ ] 链路接线断言清单（Task 0 完成标志表）逐项有承载测试
- [ ] 守护验证器配自检；失败隔离类用例逐一变异实证
- [ ] 验收文件带场景绑定对账用例（35 == 35）
- [ ] 计数薄包装 + `finally` 还原；零 `unittest.mock`（集成与验收）
- [ ] `_PROTECTED_OPERATIONS`、路由表计数、端口契约三处同步列入回归面清单

### Git 情报（近期提交模式）

- 最近 45 个提交（2026-11-25 至 2026-12-08）几乎全部属 Story 7-3：每轮审查一个提交，提交信息形如 `fix(story-7.3): 代码审查 Round N 修正——…（v1.x.y）`；每个提交只含本 Story 文件，提交信息不含 AI 辅助署名
- 7-3 的改动面集中在 `src/interfaces/api/middleware/`、`src/infrastructure/security/`、`src/domain/services/gateway_route_policy.py`、`docs/api/openapi.yaml`、`docs/architecture/architecture.md` 与 `tests/unit/architecture/test_arch_api_gateway.py`——本 Story 在 `gateway_route_policy.py` 与 `test_arch_api_gateway.py` 上与之相邻：规则新增须遵守其既有形态（`RouteRule` 关键字构造、规则顺序按路径族、docstring 计数同步）
- Bot 提交 `build: automatic update of sisys-app-dev [skip actions]` 会周期性插入 main——提交前 `git fetch` 后 `HEAD..origin/main` 非空则先 `git rebase origin/main`
- 7-3 的 Linux 安装包交付面（`delivery/`、`scripts/entrypoint.sh`）本 Story 不触碰

### 文档同步清单（Task 0 Subtask 0.5）

| 文档 | 落点 | 改动 |
|------|------|------|
| `docs/api/openapi.yaml` | paths 与 `components.schemas` | 新增 `/system/dashboard` 与 15 个响应 schema（Subtask 0.2） |
| `docs/architecture/interface-design.md` | §8.2.10 系统管理（`:1497-1503`） | 端点表增 `/system/dashboard`（GET，健康度仪表盘，P1） |
| 同上 | §4.3 完整命令清单（`:561-563`） | `sisys system health` 与 `monitor` 标注已实现（Story 7-4），`auth/route` 与 `config` 族保持未实现标注 |
| 同上 | §16 可观测性与监控（`:1845-1888`） | 补「健康度仪表盘」小节：六个数据段（含事件与异常段）、span 名与属性键、延迟度量口径（滑动窗口 + 直方图）、逐次调用明细账本 |
| `docs/architecture/architecture.md` | §13.4 基础设施层目录（`:2092-2097` monitoring 段） | 增 `latency_metrics.py`、`llm_usage_recorder.py`、`component_probes.py`；config 段（`:2076-2078`）增三个工厂模块 |
| 同上 | §13.5 接口层目录（`:2158-2200`） | `src/interfaces/api/` 平铺清单语境下补 `health_dashboard.py`；CLI 段补 `commands/system_commands.py` 与 `controllers/system_controller.py` |
| 同上 | §14.4 可观测性设计（`:2687-2703`） | 追加「Story 7.4 交付注记」（FR-CP-03 承载面：数据源、span 通道、延迟口径）——与 5.7/5.8 的交付注记同款 |
| 同上 | §13 领域层目录（value_objects、ports、services 三段，`:1823-1854`） | 增四个值对象模块、三个基础端口与 `latency_percentiles.py` |
| `README.md` | — | 若存在端点或 CLI 命令清单则同步；`:136` 的 `sisys system doctor` 属存量漂移，不在本 Story 清理（事实 26） |

### 台账处置清单（Task 0 Subtask 0.8——`deferred-work.md` 逐条落档）

| 台账条目 | 处置 |
|----------|------|
| `7-1-DF2`（`:450`，system/config 辅助命令组缺失，归宿「7-4/后续」） | **部分清偿**：`sisys system health` 与 `monitor` 由本 Story 交付；`sisys system auth`/`route` 与 `sisys config` 族顺延（触发条件改为「后续命令扩展立项」） |
| `7-2-OD-9`（`stories/7-2-rest-api-interface.md:756`，可用性口径，归宿「运维监控专项（7-4 协同）」） | **协同结论落档**：仪表盘以组件级当前状态与并发场景成功率承载运维面的可用性判据输入；可用性比率与连续失败计数归定时探测专项（OD-7），锚位自「7-4 协同」改为「可观测性专项」 |
| `7-3-OD-7`（`:593`，CORS，触发条件点名「Story 7.4、Epic 21/22」） | **不触发**：本 Story 不接入浏览器前端（OD-1）；触发条件保留，点名对象改为「Epic 21/22 前端集成立项」 |
| `7-3-OD-11`（`:597`，`MetricsPort` 无计数器/直方图、`sisys_exception_total` 未入指标端点） | **部分关联**：本 Story 新增独立的延迟直方图（经默认 REGISTRY 自动出现在指标端点）并让 Token/成本计数器有了真实写入方；`MetricsPort` 扩面与异常指标接线维持原归宿 |
| `7-3-OD-13`（`:598`，k3s 运行环境与独立就绪探针） | **不触发**：仪表盘不复用探针语义，就绪探针仍归 k3s 专项 |
| `7-2-DF7`（`:465`，monitoring 端点无 yaml 契约） | **不触发**：`/system/metrics` 仍无 path 条目；本 Story 不扩其口径 |
| 事件消费基建锚位（`:170`，listen loop 零调用等四件） | **不触发，锚位顺延**：本 Story 是纯查询聚合面（零发布零订阅——「双向皆无」先例族第五连）；仪表盘的 Token 数据不依赖该链路（DC-3）。同条记录的「短期 ops 可用 SQL 巡检 pending 数」权宜做法由 `events` 段经端口读面取代——不再直连表巡检，消费基建本身仍归锚位 |
| 本 Story 偏离声明中带外部归宿的条目（OD-1 ~ OD-15） | **新增登记**：「Story 7-4 Task 0 前置落档」一节，按 gap 四要素（描述 / 触发条件 / 归宿 / 承接方）逐条落档 |

### 立项裁定（2026-12-08——用户授权代理对标业界实践自行裁定）

> 授权原文：「对标业界最佳成功实践，针对SISYS系统自行裁定六项立项」。以下六项由代理对标后作出并落档，**不是用户逐项裁定**。用户复核时改裁任一项，同步修订对应的 AC、Task、追溯矩阵与偏离声明表，并改记为「用户裁定（日期）」。业界依据的出处统一列在「最新技术要点」。

| # | 裁定点 | 裁定 | 业界依据与针对 SISYS 的取舍 | 对故事的改动 |
|---|--------|------|---------------------------|--------------|
| 1 | 交付形态 | **JSON API + CLI**（维持推荐项） | 健康数据的机器可读端点是观测体系的源头：Spring Boot Actuator 以 JSON 端点暴露健康与指标、由外部看板消费。SISYS 的架构既定栈是 Prometheus + Grafana + OpenTelemetry，业务界面归 Epic 21/22——本 Story 把 API 做成 UI 就绪形态（状态枚举、哨兵键、定长趋势、窗口起止），Grafana 在监控栈接线后直接消费 `/metrics`。浏览器页面须改 7-3 的 CSP 与静态资源认证契约，不在本 Story（DC-1） | 无 |
| 2 | 访问门 | **仅 admin**（维持推荐项） | 业界共识是健康端点分两层：探针匿名只拿顶层状态，组件级细节须授权角色（Actuator 的 `show-details=when-authorized` + roles；K8s 探针只拿 `{"status":"UP"}`）。SISYS 的 `/system/health` 即匿名探针层；仪表盘含组件名、Agent 身份与成本——属授权层。系统内唯一特权角色是 `admin`；未来引入只读运维角色时把 `required_role` 扩成角色集合，归 RBAC 角色体系专项（DC-8） | 无 |
| 3 | Token 账本 | **PostgreSQL 逐次调用明细**（**改判**——原推荐为小时预聚合） | LiteLLM（SISYS 自己的 LLM 网关层）把每次请求的成本、模型、tokens、metadata、request id 逐条写入 PostgreSQL 的 `LiteLLM_SpendLogs`；云厂商账单同样保存逐条明细。明细让成本可追溯到单次调用，也让 Epic 11 的任务级/会话级熔断在需要归因时只加可空列、不丢历史；写入是纯 `INSERT`。代价：行数 = 调用数（LLM 调用秒级、量级小）、窗口聚合走 `GROUP BY`（月窗口万级行，毫秒级）。保留策略不在本 Story 定（LiteLLM 的明细默认无限增长、另配保留期——OD-15）（DC-2） | DC-2 重写；数据模型与迁移 `019_token_usage_log.py`；仓储契约改 INSERT + 聚合；AC-4；Task 3 循环 A~D；验收场景「今日与本月 Token 消耗」断言口径 |
| 4 | 「今日/本月」日界 | **UTC，不设时区参数**（维持推荐项并收紧） | AWS Cost Explorer 的日桶固定 UTC，OpenAI Usage Dashboard 明示按 UTC 显示；Stripe 因图表用账户时区、导出用 UTC 而同一数据两个视图对不上（反例）。SISYS 全系统 UTC（等保审计时间戳），单一日界最稳；本地时区展示是前端职责（DC-10） | 无（补业界依据） |
| 5 | 事件积压与异常计数面板 | **纳入**（**改判**——原推荐为不纳入） | RED 方法的 E 与 SRE 黄金信号的「错误」「饱和」是运维看板的必备信号；事件驱动系统须看队列深度、最老消息年龄与死信深度。SISYS 的 `count_by_status()` 注释早已写明「SQL 巡检的正式替代，供 CLI/metrics 消费」却无消费方（事实 27），台账也记着靠 SQL 巡检 pending 的痛点。回归面可控：`OutboxRepository` 无 `isinstance` 判定，`DeadLetterQueue` 的唯一 `isinstance` 判定以同步实现 `InMemoryDeadLetterQueue.count_pending` 保绿（事实 30）（DC-15 ~ DC-17） | 新增 AC-12；`events` 数据段；`OutboxRepository`/`DeadLetterQueue`/`ExceptionMetricsPort` 三个读面扩展与 `dead_letter_queue` 注册；Task 5 循环 C；Task 6 六段编排；验收场景 +3；回归面清单 +5 行 |
| 6 | CLI 范围 | **仅 `system health` 与 `monitor`**（维持推荐项） | 12-Factor 的「管理进程」要求管理操作与 API 同等地位（同用例、同端口）——两条命令直接消费仪表盘用例即满足；`auth`/`route`/`config` 是另外的用例（interface-design §4.3 的其余 SystemOperations 命令与配置管理），没有仪表盘验收牵引，并入会破坏单 Story 单价值组纪律 | 无 |

### 场景推演留痕（Task 0 Subtask 0.9 的初稿——三轴：前置可达 / 期望唯一可写 / 测试环境可观测）

| 场景 | 推演结论 |
|------|----------|
| Agent 状态存储不可达时 Agent 段降级 | **HTTP 面不可达**：Redis 断链后网关限流存储不可用，除存活探测与指标端点外一律 503（7-3 AC-7）——改为服务级直调用例；期望唯一：`agents` 段降级 + `redis` 组件不健康 |
| Token 账本不可达时令牌段降级而仪表盘仍可用 | 可达：先以健康配置登录取 admin 令牌，再断 PostgreSQL；令牌校验只依赖本地验签与 Redis 黑名单；会话中间件惰性连接、本端点无数据库查询；探测对断端口的连接被拒是即时的——响应仍在性能预算内 |
| Neo4j / RabbitMQ 不可达 | 可达：`NEO4J_BOLT_PORT`/`RABBITMQ_PORT` 指向未监听端口后重建应用；`ASGITransport` 不触发 lifespan，发布器不会在启动期连接 RabbitMQ；期望唯一：非关键 → degraded、关键 → unhealthy |
| 执行一次真实检索调用后检索延迟样本递增 | 可达但对 embedding 服务有依赖：对不存在的 collection 检索在三个通道上都失败并抛 `HybridSearchError`——失败出口同样计样本，所以断言成立且无需造数据；embedding 端点为黑洞时调用可能长时间挂起——以 TCP 探活门控，不可达即跳过 |
| LLM 响应的真实用量自动入账 | 外部 LLM 端点在 CI 不可达——动态跳过；接线的无条件证据在单测与集成 |
| 延迟统计反映样本分布 / 超目标降级 / 无样本空态 | 进程内窗口跨场景累积——以真实类手工装配的干净窗口构造，期望值可唯一写出 |
| 并发查看二十个仪表盘 | 测试进程的限流环境变量取宽松值（7-3 回归锁）——20 路不触限；每路响应体字段校验保证不是错误页 |
| 仪表盘指标经 OpenTelemetry Trace 输出 | 全局 provider 的 Once 闩锁要求场景前双复位；`PhoenixTracer.initialize()` 履行全局 set；仪表盘经 `agent_tracing` 端口走全局 API 取到同一 provider——span 进入 InMemory 导出器 |
| 命令行三场景 | 进程内直调 `main_cli.main([...])`；conftest 的 `_bootstrap_once` 已完成引导，控制器经全局解析器取到用例 |
| 既有系统端点行为保持不变 | 指标端点的非内网来源 403 需要 `ASGITransport(client=…)` 直设对端——沿用 7-3 的两段样本地址 |
| 仪表盘展示事件发件箱积压 | 可达：`outbox_repo.save` 经其 `session_factory` 回退在独立会话提交；`ASGITransport` 不触发 lifespan、轮询器不运行，行保持 pending。共享表的 `pending` 含其他场景遗留——断言相对增量而非绝对值 |
| 仪表盘展示死信待处理数 | 可达：`dead_letter_queue.enqueue` 只取请求 session——须在独立会话上下文内调用。**原设计的「入队后 `status == degraded`」被推演否决**：共享库里其他场景遗留的死信或超期待发布行会让状态在入队前已是 degraded，断言无判别力——验收只断言计数相对增量，规则由规则表单测承载（证伪留痕） |
| 仪表盘展示进程启动以来的异常计数 | 可达：进程内计数器、同一 worker 内场景串行——相对增量可唯一写出；`record_exception` 的键形态「类型:异常码」对应 `by_code` 拆码 |

---

## 🤖 开发代理记录 Dev Agent Record

### 使用模型 Agent Model Used

| 配置项 | 值 |
|--------|-----|
| **Model** | Claude Code (glm-5.4) |
| **Version** | create-story workflow（`bmad-create-story` skill） |
| **Execution Date** | 2026-12-08 |

### 调试日志引用 Debug Log References

| 配置项 | 路径 |
|--------|------|
| **Workflow Config** | `.claude/skills/bmad-create-story/workflow.md` |
| **Instructions** | `.claude/skills/bmad-create-story/discover-inputs.md`、`checklist.md` |
| **Template** | `.claude/skills/bmad-create-story/template.md` |
| **Epic 配置** | `_bmad-output/planning-artifacts/epics_v1.0.md`（Epic 7，L2565-2995；Story 7.4，L2735-2775） |
| **架构文档** | `docs/architecture/architecture.md`、`docs/architecture/interface-design.md`、`docs/architecture/sisys-port-management-design.md`、`docs/architecture/sisys-uni-exception-design.md` |
| **前一个 Story** | `_bmad-output/implementation-artifacts/stories/7-3-api-gateway-unified-entry.md`（另参考 7-2、7-1、1-19、1-12） |
| **Sprint 状态** | `_bmad-output/implementation-artifacts/sprint-status.yaml` |
| **前置留项源** | `_bmad-output/implementation-artifacts/deferred-work.md`（L170、L450、L465、L593、L597、L598） |
| **AC 一致性校验流程** | `docs/developer/story-ac-consistency-check.md` |

### 完成清单 Completion Notes List

- [x] 故事需求从 `epics_v1.0.md` 提取（Story 7.4，L2735-2775；FR-CP-03）
- [x] 架构约束从 `architecture.md` 提取（§1.4 关键架构指标、§14.4 可观测性设计、依赖方向矩阵）
- [x] 前一个故事学习经验整合（Story 7-3、7-2、7-1）
- [x] 状态设置为 `ready-for-dev`
- [x] SDD+TDD 融合开发要求定义完成
- [x] 项目结构对齐统一规范
- [x] AC 一致性校验（五维十一项）执行完毕——见 Dev Notes「AC 一致性校验」
- [x] 终极上下文引擎分析完成——已创建全面的开发者指南（六路并行只读调研 + 关键代码事实逐项独立核验）
- [x] 六项立项裁定落档（2026-12-08，用户授权代理对标业界实践自行裁定——见 Dev Notes「立项裁定」；四项维持、两项改判，改判项已同步到 AC、Task、追溯矩阵与偏离声明）
- [ ] 用户对代理裁定的复核（改裁任一项时按 Dev Notes「立项裁定」的说明同步修订并改记为「用户裁定（日期）」）

### 文件清单 File List

**创建的文件/Created Files:**
- `_bmad-output/implementation-artifacts/stories/7-4-health-dashboard.md`

**待创建的文件/To Be Created (Dev Story 实施):**

源码（22 个）：
- `src/domain/value_objects/health_status.py`、`component_health.py`、`latency.py`、`token_usage.py`（4）
- `src/domain/ports/component_probe.py`、`latency_metrics.py`、`token_usage_ledger.py`（3）
- `src/domain/services/latency_percentiles.py`（1）
- `src/application/ports/health_dashboard.py`（1）
- `src/application/services/health_dashboard_service.py`（1）
- `src/application/use_cases/get_health_dashboard.py`（1）
- `src/infrastructure/config/latency_metrics.py`、`token_usage.py`、`health_dashboard.py`（3）
- `src/infrastructure/monitoring/latency_metrics.py`、`llm_usage_recorder.py`、`component_probes.py`（3）
- `src/infrastructure/storage/postgresql/models/token_usage.py`、`repository/token_usage_ledger_repository.py`（2）
- `src/interfaces/api/health_dashboard.py`（1）
- `src/interfaces/cli/commands/system_commands.py`、`controllers/system_controller.py`（2）

迁移（1 个）：`deploy/postgresql/alembic/versions/019_token_usage_log.py`

测试（新增 21 个）：
- `tests/acceptance/test_acceptance_health_dashboard.feature`、`test_acceptance_health_dashboard.py`
- `tests/contracts/test_port_contract_health_dashboard.py`、`test_api_contract_health_dashboard.py`
- `tests/unit/domain/value_objects/test_component_health.py`、`test_latency.py`、`test_token_usage.py`
- `tests/unit/domain/services/test_latency_percentiles.py`
- `tests/unit/infrastructure/monitoring/test_latency_metrics.py`、`test_llm_usage_recorder.py`、`test_component_probes.py`
- `tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py`
- `tests/unit/infrastructure/messaging/test_outbox_backlog.py`
- `tests/unit/application/ports/test_health_dashboard.py`、`tests/unit/application/services/test_health_dashboard_service.py`、`tests/unit/application/use_cases/test_get_health_dashboard.py`
- `tests/unit/interfaces/api/test_health_dashboard_routes.py`、`tests/unit/interfaces/cli/test_system_commands.py`
- `tests/unit/architecture/test_arch_health_dashboard.py`
- `tests/integration/test_integration_health_dashboard.py`、`test_integration_token_usage.py`

修改的既有文件（源码 19 个 + 文档 3 个 + 测试 11 个）：
- 源码：`src/composition_root.py`、`src/domain/ports/agent_repository.py`、`src/domain/ports/outbox.py`、`src/domain/ports/dead_letter_queue.py`、`src/domain/services/gateway_route_policy.py`、`src/application/ports/agent_tracing.py`、`src/application/ports/exception_metrics_port.py`、`src/application/services/hybrid_search_service.py`、`src/application/services/layered_retrieval_service.py`、`src/infrastructure/storage/redis/redis_agent_repository.py`、`src/infrastructure/external_services/llm/litellm_llm_client.py`、`src/infrastructure/storage/postgresql/models/__init__.py`、`src/infrastructure/messaging/outbox/outbox_repository.py`、`src/infrastructure/messaging/outbox/inmemory_outbox.py`、`src/infrastructure/messaging/outbox/postgres_dead_letter_queue.py`、`src/infrastructure/messaging/inmemory_dead_letter_queue.py`、`src/infrastructure/monitoring/exception_metrics_adapter.py`、`src/interfaces/cli/main.py`、`src/entrypoints/api_app.py`
- 文档：`docs/api/openapi.yaml`、`docs/architecture/architecture.md`、`docs/architecture/interface-design.md`
- 测试（增量）：`tests/unit/interfaces/api/test_app.py`、`tests/unit/domain/services/test_gateway_route_policy.py`、`tests/contracts/test_port_contract_agent_repository.py`、`tests/contracts/test_port_contract_repositories.py`、`tests/unit/application/test_hybrid_search_service.py`、`tests/unit/application/services/test_layered_retrieval_service.py`、`tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py`、`tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py`、`tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py`、`tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py`、`tests/unit/application/test_tracing_decorator.py`（可选）
- 台账：`_bmad-output/implementation-artifacts/deferred-work.md`

> 零改动确认：`.env.example`（不新增环境变量）、`configs/event_channels.yaml`、`src/domain/events/`、`src/domain/exceptions/`、`.importlinter`、部署面（`deploy/kubernetes/`、`delivery/`、`scripts/`）。

---

## 📊 故事详情 Story Details

| 配置项 | 值 |
|--------|-----|
| **Story ID** | 7.4 |
| **Story Key** | 7-4-health-dashboard |
| **File** | `_bmad-output/implementation-artifacts/stories/7-4-health-dashboard.md` |
| **Status** | `backlog` → `ready-for-dev` → `in-progress` → `review` → `done` |
| **Epic** | Epic 7: 多触点用户界面与 API 集成 |
| **价值组** | 多触点操作与监控能力——系统运行状态可观测 |
| **优先级** | P1-4（`epics_v1.0.md:2579`；FR-CP-03 为 P0，`epics_v1.0.md:431`） |
| **覆盖 FR** | FR-CP-03（P0，`prd.md:2109`）；关联 FR-CP-01 的成本读面（Story 1-19 集成承诺）与 PRD 运维监控要求（`prd.md:1133-1141`） |
| **来源** | epics Story 7.4 + Story 1-19 集成承诺 + 台账前置项（见文件头）+ 立项裁定六项（2026-12-08，用户授权代理对标业界实践自行裁定——见 Dev Notes「立项裁定」） |

### 完成总结 Completion Summary

1. [x] All tasks defined 所有任务定义完成（Task 0~11，121 个 Subtask，26 个 TDD 循环——含 Task 11 的收尾循环）
2. [x] All acceptance criteria specified 所有验收标准已定义（12 条 AC，35 个验收场景）
3. [x] Architecture constraints extracted 架构约束已提取
4. [x] Previous story learnings integrated 前一个故事学习经验已整合
5. [x] Sprint status synced to `ready-for-dev`

### 偏离声明（OD-n 前缀）

> 编号规则：偏离声明用 `OD-n`（Original-plan Deviation），与代码审查留项的 `D#`、文档审查修复的 `R<n>-<nn>` 分属三个命名空间。每项含 gap 四要素（描述 / 触发条件 / 归宿 / 承接方）；带外部归宿的条目在 Task 0 Subtask 0.8 登记 `deferred-work.md`。

| OD | Gap（四要素：描述 / 触发条件 / 归宿 / 承接方） | V1 归宿 |
|----|-----------------------------------------------|--------|
| OD-1 | **交付形态不含浏览器页面** — 描述：epics 写「实时可视化」，落地为 JSON API + CLI 表格；仓内无前端工程链，浏览器页面须改 7-3 的 CSP 与静态资源认证契约，Grafana 看板依赖仓内不存在的监控栈。补偿控制：响应模型按 UI 就绪设计（状态枚举、哨兵键、窗口起止、24 桶定长趋势） — 触发条件：浏览器前端接入立项 — 归宿：前端集成专项 — 承接方：Epic 21/22（`epics_v1.0.md:3369` 起） | Epic 21/22 |
| OD-2 | **epics 名义测试文件不落位** — 描述：epics 指定 `tests/unit/interfaces/test_health_dashboard.py`、`tests/integration/test_health_dashboard_integration.py`、`tests/e2e/test_health_dashboard_e2e.py`；按项目四目录规范与功能性命名落位（映射见「测试分类与归属」注记），端到端语义由验收承载 — 触发条件：`tests/e2e/` 目录启用时 — 归宿：测试体系专项 — 承接方：Story 7.7（api-e2e-testing） | Epic 7 |
| OD-3 | **Token 不按 Agent 或任务类型归因** — 描述：1-19 AC 的「按任务类型/Agent/时间范围聚合」中 Agent 维度没有数据来源——`LLMClientPort` 签名无调用者身份、`LLMConfig` 无路由维度（事实 6）。补偿控制：按模型与路由类型拆分，时间范围聚合完整；逐次调用明细是未来归因的承载面——届时新增可空列前向填充即可，历史不丢（DC-2） — 触发条件：调用上下文贯通到 LLM 客户端时 — 归宿：Epic 11 成本熔断专项 — 承接方：Story 11.3（三级成本熔断器） | Epic 11 |
| OD-4 | **「今日/本月」固定 UTC 日界、不设时区参数** — 描述：与全系统 UTC 口径一致、测试可确定；业界口径同为固定 UTC（AWS Cost Explorer、OpenAI Usage Dashboard），Stripe 的双时区是反例（DC-10）。补偿控制：响应带三个窗口的起始时刻；本地时区展示由前端换算 — 触发条件：出现后端按本地时区出账的需求（如财务对账口径） — 归宿：仪表盘需求专项 — 承接方：届时立项 | V1 |
| OD-5 | **云端 LLM 可用性不入同步探测** — 描述：`CloudHealthChecker.check()` 超时 30 秒（1-17 AC-5），入同步路径必破 500ms 预算。补偿控制：LLM 故障经 Agent 的 FAILED 状态与失败原因间接可见 — 触发条件：可观测性专项立项（异步或缓存探测） — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-6 | **事件处理成功率与消费者滞后不在面板内** — 描述：立项裁定已把发件箱积压、死信待处理数与异常计数纳入 `events` 段（DC-15），但 PRD「事件监听处理成功率 ≥99%」与消费者滞后没有数据源——消费循环尚未拉起（`deferred-work.md:170` 锚位）。补偿控制：待发布行数与最老待发布年龄已覆盖「发布链路停滞」这一主要故障形态 — 触发条件：事件消费基建专项立项 — 归宿：事件消费基建专项（与 `deferred-work.md:170` 锚位同锚） — 承接方：届时立项 | 事件消费基建专项 |
| OD-7 | **可用性比率与连续失败计数不做** — 描述：PRD 运维监控表的「服务健康检查连续 3 次失败」与「系统可用性 99%」属定时探测与 Uptime 监控，仪表盘只在被查看时探测。补偿控制：组件级当前状态 + 并发场景成功率口径（AC-9）；承接 7-2-OD-9 的协同结论 — 触发条件：定时探测专项立项 — 归宿：定时探测/Uptime 监控专项 — 承接方：届时立项 | 可观测性专项 |
| OD-8 | **缓存命中延迟分位数不可查询** — 描述：`record_cache_latency` 的样本只进不可查询的 deque。补偿控制：缓存段展示命中率与估算节省 tokens — 触发条件：V1-EV6（真实评估调用延迟遥测）立项 — 归宿：监控域扩展专项 — 承接方：届时立项 | V1 |
| OD-9 | **请求级 RED 指标不做** — 描述：只对检索入口打点，不做每路由延迟；新增中间件会改变 7-3 锁定的中间件层序。补偿控制：检索延迟是 epics AC 点名的指标 — 触发条件：可观测性专项立项 — 归宿：可观测性专项（7-3-OD-11 关联） — 承接方：届时立项 | 可观测性专项 |
| OD-10 | **性能与超时口径属架构扩展** — 描述：epics「仪表盘数据刷新延迟 P95<500ms」无测量对象定义（本 Story 定为 admin 请求的端到端时延）；探测超时 2 秒、窗口 10 分钟、趋势 24 小时在 architecture.md 无对应参数。补偿控制：以代码常量承载并写入架构文档交付注记 — 触发条件：性能基线专项或架构评审 — 归宿：架构评审 — 承接方：同 7-3-OD-10 | 架构评审 |
| OD-11 | **检索延迟窗口是进程内滑动窗口** — 描述：重启归零，只反映最近 10 分钟；长期趋势由 Prometheus 直方图承载，而仓内部署面尚无 Prometheus 栈接线 — 触发条件：部署专项接线 Prometheus（`deploy/kubernetes/metrics/prometheus.yaml` 纳入 ArgoCD 管理） — 归宿：部署专项 — 承接方：届时立项 | 部署专项 |
| OD-12 | **存量 Gauge 不由仪表盘代写** — 描述：`sisys_agent_sessions_active` 等四个 Gauge 仍无生产写入方——查询面零副作用纪律优先 — 触发条件：同 7-3-OD-11 — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-13 | **新基础端口落 domain，既有 MetricsPort 族留在 application** — 描述：按设计规则 R1 落 domain（7-3 的限流与注入检测端口同款）；既有 `MetricsPort`/`CacheMetricsPort`/`ExceptionMetricsPort` 与 5.7 的追踪端口留在 application/ports（5.7 的「追踪非领域概念不设 domain 端口」口径）——同类端口两层分居 — 触发条件：端口治理专项 — 归宿：端口治理专项 — 承接方：届时立项 | 端口治理专项 |
| OD-14 | **不承接 Story 1-12 的安全监控仪表盘 API** — 描述：epics 表写 Story 7.4「依赖 Epic 1 Story 1.12」，而 1-12 的 AC-4 下列有「安全监控仪表盘 API ⚠️ 待实现」（`stories/1-12-equilibrium-level-3-compliance.md:173`）——那是等保入侵防范面的安全仪表盘，其依赖的路由尚未挂载（`7-2-DF3`）。补偿控制：本 Story 的组件健康与 Agent 健康覆盖「系统运行状态」，安全监控面维持 1-12 的登记 — 触发条件：等保接线专项立项 — 归宿：等保接线专项 — 承接方：届时立项 | 等保专项 |
| OD-15 | **成本明细的保留策略不在本 Story 定** — 描述：逐次调用明细默认全量保留（本 Story 不删除任何成本数据）；LiteLLM 的花费日志同样默认无限增长、由使用方另配保留期。量级评估：LLM 调用秒级、日均千级——年百万行量级，`occurred_at` 索引下窗口聚合仍在毫秒级。补偿控制：迁移与索引在位、聚合查询走索引 — 触发条件：明细行数达百万级或窗口聚合查询超出性能预算 — 归宿：Epic 11 成本专项 — 承接方：Story 11.3（与 OD-3 同承接方） | Epic 11 |

---

### 🔧 文档审查修复 Docs Review Fixes [文档审查/修订必选]

> 如果本 Story 经过 `bmad-review-adversarial-general` 审查，在此记录所有对故事文件的修复项。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| 1 | — | — | — |

---

### 🔍 代码审查发现 Review Findings [代码审查/修正必选]

**审查日期:** —
**审查模式:** full（Blind Hunter + Edge Case Hunter + Acceptance Auditor）

#### 需决策 Decision Needed

- [ ] （尚无——Story 处于 `ready-for-dev`，代码审查未开始）

#### 已修复 Patch

- [ ] （尚无——Story 处于 `ready-for-dev`，代码审查未开始）

#### 已推迟 Defer

- [ ] （尚无——Story 处于 `ready-for-dev`，代码审查未开始）

---

### 下一步 Next Steps

- [x] Story created with `ready-for-dev` status
- [x] 六项立项裁定落档（2026-12-08，用户授权代理对标业界实践自行裁定——Dev Notes「立项裁定」）
- [ ] 用户复核代理裁定（改裁项同步修订 AC、Task、追溯矩阵与偏离声明并改记为用户裁定）
- [ ] 运行 `dev-story` 开始实施
- [ ] 运行 `code-review` 进行代码审查
- [ ] 运行 `/bmad:tea:automate` 生成测试（可选）

---

**故事版本/Story Version:** v1.1.0
**创建日期/Created:** 2026-12-08
**最后更新/Last Updated:** 2026-12-08
**更新说明/Description:**
- v1.1.0: 六项立项裁定落档（2026-12-08，用户授权代理对标业界实践自行裁定——业界依据经官方文档查证）。四项维持推荐项（交付形态 JSON API + CLI、访问门仅 admin、日界 UTC 并收紧为不设时区参数、CLI 仅 health/monitor）；两项改判——①Token 账本由小时预聚合改为 PostgreSQL 逐次调用明细（对标 LiteLLM `LiteLLM_SpendLogs`）：迁移更名 `019_token_usage_log.py`、记录增 `call_kind`/`latency_ms`、仓储改 INSERT + SQL 小时聚合（DC-2 重写）；②事件积压与异常计数面板纳入（对标 RED 方法的 E 与黄金信号的饱和度）：新增 AC-12、`events` 数据段、`OutboxRepository`/`DeadLetterQueue`/`ExceptionMetricsPort` 三个读面扩展与 `dead_letter_queue` 注册（DC-15 ~ DC-17、Task 5 循环 C）。联动：数据段五 → 六、验收场景 32 → 35、Subtask 117 → 121、TDD 循环 25 → 26、AC 11 → 12、span 新键 16 → 20、响应 schema 12 → 15；立项调研事实补 27–30（发件箱读面半成品、死信读面与注册现状、异常计数累计口径、端口扩方法的两类联动点）；回归面清单补 5 行（含 `test_idempotency_retry.py` 的 `isinstance` 联动点）；偏离声明 OD-3/OD-4/OD-6 改写、新增 OD-15；场景推演否决「入队死信后状态翻转」的端到端断言（共享库下无判别力——规则改由规则表单测承载）。未改动 Status（仍为 `ready-for-dev`）
- v1.0.0: 创建故事文件（来源：epics Story 7.4 与 FR-CP-03、Story 1-19 集成承诺、台账前置项 7-1-DF2 / 7-2-OD-9 / 7-3-OD-7 / OD-11 / OD-13 与事件消费基建锚位；六路并行只读调研——健康端点与网关准入、监控基础设施与数据源、端口注册与契约与异常规范、验收模板与测试风格、交付形态与部署与 CLI、前序故事与留项台账——关键代码事实逐项独立核验，两处外部规范经官方文档查证）。11 条 AC、Task 0~11、117 个 Subtask、25 个 TDD 循环、32 个验收场景、14 条架构决策（DC-1 ~ DC-14）、14 条偏离声明（OD-1 ~ OD-14）；六项立项默认待用户裁定
