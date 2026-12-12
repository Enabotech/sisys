# Story 7.4: 健康度仪表盘（基础设施组件健康·Agent 健康度·真实 Token 消耗与成本·检索延迟·OpenTelemetry Trace 输出）

**Status:** `done`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→重构循环，禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。
> 来源：`epics_v1.0.md:2735-2775`（Story 7.4，FR-CP-03——`prd.md:2109`）、`prd.md:725-729`（陈工的运维监控场景）与 `prd.md:1133-1141`（运维监控要求）、`architecture.md:166-187`（§1.4 关键架构指标）与 `architecture.md:2687-2703`（§14.4 可观测性设计）、`interface-design.md:1497-1503`（§8.2.10 系统管理端点）、`interface-design.md:561-563`（§4.3 `sisys system health` 与 `monitor`）与 `interface-design.md:1845-1888`（§16 可观测性与监控）、Story 1-19 的集成承诺（`stories/1-19-cost-metrics-basic.md:35-37`）、台账前置项 `7-1-DF2`（`deferred-work.md:450`）、`7-2-OD-9`（`stories/7-2-rest-api-interface.md:756`）、`7-3-OD-7`/`OD-11`/`OD-13`（`deferred-work.md:593`、`:597`、`:598`）与事件消费基建锚位（`deferred-work.md:170`）。六项立项裁定已落档（2026-12-08，代理对标业界提出、**用户已复核确认**——见 Dev Notes「立项裁定」）：四项维持推荐项，两项改判——Token 账本改为逐次调用明细、事件与异常面板纳入（新增 AC-12）。文档审查五轮（Round 1~5，2026-12-08）的修复见文末「文档审查修复」（审查新增的死信表迁移范围 DC-22 已于 2026-12-08 经用户裁定纳入本 Story 执行）。

---

## 📖 Story 描述

**As a** 运维工程师,
**I want** 一个可经 API 与 CLI 查看的健康度仪表盘——一次请求给出基础设施组件的实时健康、各 Agent 的生命周期状态与评估分数、真实 Token 消耗与成本、检索延迟分位数、事件发件箱积压与异常计数,
**So that** 我不必连进数据库或逐个服务探活就能判断系统是否在正常运行、哪个组件或 Agent 出了问题、事件是否积压、成本与检索性能是否在目标之内，并且同一组指标经 OpenTelemetry Trace 进入既有的追踪管道。

### 业务价值

- **履行 FR-CP-03（P0）与 Story 1-19 的集成承诺**：1-19 把「Story 7.4（健康度仪表盘集成）」列为后续依赖，并在覆盖 FR 一栏声明「FR-CP-03（健康度仪表盘 Token 消耗趋势）」（`stories/1-19-cost-metrics-basic.md:35`、`:37`），至今无承载面
- **让「系统运行状态」第一次可被结构化读取**：六个基础设施组件的实时健康与探测耗时、各 Agent 的状态与评估分数、检索延迟分位数、今日与本月的 Token 与成本、发件箱积压与死信数——此前系统端点只有零依赖的存活探测（只证明进程活着）与内网限定的 Prometheus 文本面（其 Token 与成本计数器恒为 0）
- **在数据源头收口三处「指标恒 0 或数据被丢弃」的存量缺口**：LLM 响应里的真实用量被解析后丢弃、检索入口从不计时、组件探活能力散落在各连接管理器且口径不一——仪表盘展示的 Token、成本与检索延迟都有真实数据源，没有估算值（缓存段的 `estimated_tokens_saved` 是定义即估算的派生值，字段名已如实标注）
- **如实标注承载面**：Agent 段展示的 `status`/`health`/`failure_reason` 与两个计数目前只是承载面——生产链路只在实例化时写入 `idle`，状态迁移方法在 `src/` 内没有调用方（事实 31）；写入方接入后这些字段才有非缺省值（OD-18）
- **补齐运维看板的「错误」与「饱和」两个维度**（RED 方法的 E、SRE 四大黄金信号的 errors 与 saturation）：发件箱各状态行数与最老待发布行的年龄、待处理死信数、进程启动以来的异常计数——`PostgreSQLOutboxRepository.count_by_status()` 的注释早已写明它是「SQL 巡检的正式替代，供 CLI/metrics 消费」，本 Story 第一次给它接上消费方
- **给运维一个不靠 SQL 巡检的入口**：台账里已有「短期 ops 可用 SQL 巡检 pending 数」这类权宜做法（`deferred-work.md:170`）；本 Story 交付的 `sisys system health` 与 `sisys system monitor` 同时清偿 7-1 缓交的 system 辅助命令组（`7-1-DF2`）
- **指标经 OpenTelemetry Trace 输出**（epics AC 的 And 子句）：仪表盘构建发射结构化 span，复用 Story 5.7 的追踪端口，不新增追踪基础设施；Phoenix 管道目前是代码面——部署面尚无采集端、追踪缺省关闭，span 只在启用追踪的部署进入管道（OD-23）

### 立项调研事实（2026-12-08 实测，Story 编写依据）

1. **健康端点是零依赖存活探测**：`GET /api/v1/system/health` 恒返回 `{"status": "ok", "version": …}`，不连任何存储（`src/interfaces/api/system.py:43-51`）；没有独立的 liveness/readiness 端点（归 7-3-OD-13 的 k3s 专项）。
2. **指标端点只有 Prometheus 文本面**：`GET /api/v1/system/metrics` 经 `metrics` 端口 `collect()` 返回（`src/interfaces/api/monitoring.py:19-64`），网关透传但限制来源网段（`src/domain/services/gateway_route_policy.py:277-288`）；无 yaml 契约（`7-2-DF7`）。
3. **全仓没有延迟度量**：`src/` 内没有任何 Prometheus `Histogram`/`Summary` 的构造（`Histogram` 零命中；`Summary(` 的命中全是 `CostSummary` 等 pydantic/值对象类名）；`MetricsPort` 只有计数、Gauge 与读取方法（`src/application/ports/metrics_port.py:12-92`），无通用计数器与直方图（7-3-OD-11）；`sisys_agent_sessions_active`、`sisys_task_queue_length`、`sisys_events_processing_rate`、`sisys_cache_hit_rate` 四个 Gauge 全仓没有生产写入方——`record_sessions`/`record_queue_length`/`update_processing_rate`/`record_event_processed` 只有 `metrics_port_impl.py:59-89` 的转发实现。
4. **Token 与成本指标链路不通电**：`record_token_usage`/`record_cost` 的唯一调用方是 `CostMetricsListener.on_routing_decided`（`src/application/event_handlers/cost_metrics_handler.py:103-113`——`record_token_usage` `:103-108`、`record_cost` `:109-113`）；该处理器在 bootstrap 里完成订阅注册（`src/composition_root.py:3841-3877`），但派发消息的监听循环`src/` 内无人拉起（`DualChannelEventBus.start`/`RedisEventBus.start` 在 `src/` 零调用——仅单测调用）——`src/infrastructure/config/metrics.py:75-80` 的诚实注记；台账锚位 `deferred-work.md:170`）。结论：`sisys_token_prompt_total`、`sisys_cost_total_cny` 等指标在运行进程中恒为 0。
5. **链路里的 Token 本身是估算值**：`RoutingDecided` 携带的 tokens 来自 `StaticTokenEstimator`（本地固定 256/512、云端固定 512/1024，`src/infrastructure/monitoring/static_token_estimator.py:26-30`）。
6. **真实用量在 LLM 边界被丢弃**：`LLMResponse.usage` 是普通 `dict | None`（`src/domain/ports/llm_client.py:113-126`），由 `_parse_llm_response` 从响应提取——`None` 值已被滤除，缺失形态是「键不存在」（`src/infrastructure/external_services/llm/litellm_llm_client.py:514-532`）；`generate`（`:541-616`）与 `structured_generate`（`:618` 起）两条路径都经它解析，重试（tenacity）只包裹 `litellm.acompletion`（`:581-593`、`:702-714`）、解析在重试之后；`structured_generate` 在解析后还有 tool_json 重建（`:739-746`，此处读取并复制 `usage`）与 Schema 转换（`:754` 起，失败抛 `LLMResponseError`——此时 token 已实际消耗）。除解析点与该重建点外，全仓没有读取 `.usage` 的代码。`LLMConfig` 没有路由或调用者维度（`llm_client.py:23-43`）；客户端构造器现有五个位置或关键字参数（`:192-199`）。`LitellmLLMClient` 在 `src/` 内只有一个构造点——`llm_client` 端口工厂（`composition_root.py:2278-2291`），其余消费方（如 `entity_extraction_llm`，`:2324-2335`）都经该端口取客户端。
7. **成本汇总只有进程内实现且无消费方**：`RoutingDecisionLogRepository.query_cost_summary(start_time, end_time, route_type=None) -> CostSummary`（`src/domain/ports/routing_decision_log_repository.py:58`）注册为 InMemory（`composition_root.py:1050-1058`，内存上限 1000 条、TTL 24 小时、重启归零），调用方只有其单测与集成测试（`src/` 生产代码零调用）。
8. **成本计算领域服务已就位**：`CostCalculator.calculate(consumption, route_type, model)`，`route_type` 取 `local`/`cloud`（`src/domain/services/cost_calculator.py:57-70`）；端口 `cost_calculator`（`composition_root.py:1774`）。
9. **检索入口不打点**：`HybridSearchService.search`（`src/application/services/hybrid_search_service.py:71-176`；入参校验在 `:100-105`，失败抛 `ValidationError`）与 `LayeredRetrievalService.search_top_down`/`search_bottom_up`（`src/application/services/layered_retrieval_service.py:124`、`:197`；`retrieve` 委托 `search_top_down`，`:117-122`）没有任何计时；对不存在的 collection 检索不抛异常——稀疏通道自身吞异常返回空列表（`src/infrastructure/storage/qdrant/vector_storage.py:241-243`）、Graph 通道不依赖 collection，「三路全失败」的合取不成立，调用通常以空列表成功结束。`CacheMetricsPort.record_cache_latency` 的样本只进一个不可查询的 deque（声明在 `src/application/ports/cache_metrics_port.py:47`，deque 在 `src/infrastructure/monitoring/event_metrics.py:55-57`）。组合根注册：`hybrid_search_service` v1.1.0（`composition_root.py:1894-1911`，interface 绑定具体类）、`layered_retrieval_service` v1.0.0（`:1971-1984`）；两者的契约测试都不锁构造参数——`hybrid_search_service` 侧锁 interface、module、owner、生命周期与精确版本 `v1.1.0`（`tests/contracts/test_port_contract_search_services.py:71-126`），`layered_retrieval_service` 侧锁 interface、module、生命周期及版本与 owner 的非空（不锁精确值）（`tests/contracts/test_port_contract_layered_retrieval.py:20-62`）。两个服务的存量单测按关键字构造（`test_hybrid_search_service.py:75-82`、`test_layered_retrieval_service.py:143-147`），尾部追加 keyword-only 可选参数对两种构造形态都兼容。
10. **缓存指标端口有读面**：`CacheMetricsPort` 的 `hit_rate`/`cache_hits_total`/`cache_misses_total`/`estimated_tokens_saved` 可直接读取（`cache_metrics_port.py:28-62`），语义缓存中间件已向它写入（`src/application/services/semantic_cache_middleware.py`，端口注册 `composition_root.py:1918-1927`）。
11. **Agent 状态可按 ID 读、不可枚举**：`AgentRepository` 只有 `save`/`get_by_id`/`delete`/`exists`（`src/domain/ports/agent_repository.py:42-84`），唯一实现是 `RedisAgentRepository`（键 `sisys:agent:{agent_id}`，Hash 单 field `latest`，`src/infrastructure/storage/redis/redis_agent_repository.py:6-8`、`:86`、`:105`；`scan_iter` 的用例先例在 `redis_adapter.py:71-75`）。端口契约测试断言 `REQUIRED_METHODS` 四方法与版本 `v1.0.0`（`tests/contracts/test_port_contract_agent_repository.py:53`、`:69-70`）。Agent 状态枚举 `AgentStatus` 的值是小写字符串 `idle`/`running`/`waiting`/`completed`/`failed`（`src/domain/entities/agent.py:29-36`），`failure_reason` 缺省空串（`:66`）；`save(agent, ttl)` 的 `ttl` 是必填参数（`agent_repository.py:42`，下限 60 秒、缺省 86400——`src/domain/value_objects/agent_config.py:61`）。
12. **评估分数可只读取得，但恢复式接口带副作用**：评估快照以 `agent-evaluation-{agent_id}` 为会话键（`EVALUATION_SESSION_PREFIX`，`src/application/ports/agent_checkpoint.py:55`），Redis 键为 `sisys:snapshot:agent-evaluation-{agent_id}`、TTL 缺省 86400 秒（`src/infrastructure/storage/redis/redis_snapshot_store.py:47`、`:161`）；`snapshot_repository.load(session_id) -> CheckpointSnapshot | None`（`src/domain/ports/snapshot_repository_protocol.py:28`）加 `CheckpointWithEvaluation.from_snapshot` 纯转换（`agent_checkpoint.py:216-217`）可无副作用读出——`load` 把一切异常吞为 None（`redis_snapshot_store.py:179-181`，故障与无快照同形）；`AgentCheckpointPort.restore` 是「恢复式语义——非只读查询」（`:297-300` docstring，会把窗口灌回记录器内存）。`EvaluationCheckpoint` 七字段 = `recorded_at`/`agent_id` + 五个分数（`:93-99`，第五个是 `predicted_confidence`）；评估历史随快照持久化，最近一次即 `evaluation_history[-1]`（`:144`）。写入入口 `record(agent_id: str, evaluation_result: EvaluationResult, predicted: float)`（`:270-275`）有生产写方（`src/application/use_cases/run_agent_workflow.py:242`）。`AgentCheckpointPort` 与只读通道所需的 `CheckpointWithEvaluation`、`EVALUATION_SESSION_PREFIX` 同住一个模块（`:55`、`:128`、`:253`）——只读通道守护只能按名字判定，不能按模块判定。
13. **组件探活能力参差**：PostgreSQL、Redis、Qdrant、Neo4j 四个连接管理器实现 `ConnectionManager.health_check() -> bool`（`src/domain/ports/connection_manager.py:20`；`postgresql_manager.py:111`、`redis_manager.py:70`、`qdrant_manager.py:63`、`neo4j_manager.py:65`），组合根以四个 `*_connection_manager` 端口注册（`composition_root.py:148-213`）；四个 `health_check()` 都是 async、吞掉一切异常只返回 False（`postgresql_manager.py:111-125` 的形态——真实断链最常见的表现是返回 False 而不是抛异常；PG/Qdrant/Neo4j 三者不记日志，Redis 记一条 error——`redis_manager.py:70-77`），各自的连接超时都不小于 2 秒，与外层统一超时权威相容。MinIO 的 `health_check()` 是同步方法，经 `list_buckets()`（`src/infrastructure/storage/minio/minio_manager.py:101-112`），`MinioManager`（类名如此，`minio_manager.py:29`）不是注册端口（`l4_object` 工厂内联构造 `BucketManager`，`composition_root.py:380-424`）；`MinioManager.from_config` 构造客户端时不传 `http_client`，配置里的 `connect_timeout`/`read_timeout`（5/30 秒，`src/infrastructure/config/minio.py:37-38`）并未生效——minio-py 客户端缺省超时是 5 分钟（`minio_manager.py:46-62`）。RabbitMQ 发布器没有 health_check，只有私有 `_connection.is_closed`（`src/infrastructure/messaging/rabbitmq_publisher.py:35`、`:106`），连接参数取自 `RabbitMQConfig`（`src/infrastructure/config/rabbitmq.py:61-68`；字段是 `username`/`virtual_host`，aio_pika 的关键字是 `login`/`virtualhost`）。云端 LLM 的 `CloudHealthChecker.check()` 超时 30 秒、结果缓存 300 秒（`src/infrastructure/external_services/llm/cloud_health_checker.py:31-54`——1-17 AC-5）。
14. **既有 `HealthCheckPort` 语义不同**：`HealthCheckPort.check() -> bool`（`src/domain/ports/health_check.py`，端口 `cloud_health_checker`——`composition_root.py:1699-1717`）是 UDMR 云端模型可用性的布尔判定，没有组件身份、耗时与失败详情。
15. **span 通道**：`AgentTracingPort.create_span(name, attributes) -> AbstractContextManager[SpanHandle | None]`（`src/application/ports/agent_tracing.py:70-89`），实现 `PhoenixTracer(config=None, tracer_provider=None)`（`src/infrastructure/monitoring/phoenix_tracer.py:84`），`PHOENIX_TRACING_ENABLED` 缺省 false 时无可用 tracer 来源即 yield None（`:241-250`——降级判据是「无 tracer 来源」而非「未 initialize」：全局 provider 已 set 时，未注入 provider 的实例经全局 API 取到同一 provider；instrumentation scope 硬编码 `sisys.agent`，`:244`）；span 名与属性键的单一真源是 `SpanNames`/`SpanAttributeKeys`（`agent_tracing.py:105-139`；既有键的字面值已被 `tests/unit/application/test_tracing_decorator.py:183-230` 锁定）；接线函数 `wire_agent_tracing()`（`src/infrastructure/config/agent_tracing.py:15`，`composition_root.py:3381-3383`）。OTel 只有 Trace SDK，没有 MeterProvider（`src/infrastructure/monitoring/otel_config.py:167-274`）。验收观察 span 的既有通道：场景级 `TracerProvider + SimpleSpanProcessor + InMemorySpanExporter` 经真实 `PhoenixTracer(...).initialize()`，加文件级 autouse 双复位 `PhoenixTracer.reset_for_testing()`（`tests/acceptance/test_acceptance_phoenix_tracer.py:28-37`、`:122-143`——构造段 `:122-131`、`initialize()` `:134-143`；文件级 autouse 双复位在 `:69-85`）。
16. **查询聚合面的直接先例是 6-8 高管视图**：DTO 住 `src/application/ports/executive_view.py`（frozen dataclass、`available`/`degraded` 哨兵、负计数抛 242），`ExecutiveViewService` 以 keyword-only 构造注入四个依赖、段级独立容错「单源异常只把该段标 degraded、视图不抛」、模块级纯函数 `derive_health` 做状态推导（`src/application/services/executive_view_service.py:67-153`）；用例 `GetExecutiveViewUseCase`（`src/application/use_cases/get_executive_view.py:18-48`）；两个端口 SINGLETON 注册（`composition_root.py:2128-2157`）。「查询面零事件」是 6-7 至 6-10 的既定口径族（`deferred-work.md:170` 各 Task 0 处置注记）。
17. **网关准入**：缺省规则对全域要求认证（`gateway_route_policy.py:349-359`）；admin 门由网关规则的 `required_role="admin"` 与路由函数体内的 `has_any_role("admin")` 双向对账（`tests/unit/architecture/test_arch_api_gateway.py:240-272`，admin 辅助函数先例 `src/interfaces/api/audit.py:122-135`）；具名规则计数被锁在「10 条具名规则 + 1 条缺省规则」（`tests/unit/domain/services/test_gateway_route_policy.py:203-207`）；运行时认证矩阵 `_PROTECTED_OPERATIONS` 是手写常量，路由增删须同步（`tests/unit/interfaces/api/test_app.py:163-224`，对账 `:285-297`）；系统内唯一的特权角色名是 `admin`。响应 CSP `default-src 'none'`（`src/interfaces/api/middleware/api_gateway.py:64`）会压制 `/api/v1` 下任何页面脚本。
18. **路由与装配先例**：新路由文件平铺在 `src/interfaces/api/`（7-2 OD-4）；工厂 `create_*_router(...)` 加 `_lazy` 三级获取（`src/interfaces/api/plans.py:148-193`）；挂载于 `create_app()`（`src/entrypoints/api_app.py:154-168`）；interfaces 层不得 import infrastructure 与组合根（`.importlinter:78-84`）。
19. **openapi 现状**：`openapi: "3.1.0"`（`docs/api/openapi.yaml:7`），path 不带 `/api/v1`（servers 已含）；`/system/health` 条目在 `:2013-2027`，豁免面显式 `security: []`、受保护操作 `security: - OAuth2: []`；7-3 新增的 `DomainErrorResponse` 在 `:2826`；7-2 契约测试以 `_REST_FAMILY_PREFIXES` 防止新端点漏登记（`tests/contracts/test_api_contract_rest_api.py:186-198`、`:430-433`，其中 system 族只有 `/api/v1/system/health` 一条）。
20. **CLI 现状**：`sisys system health`/`monitor` 不存在——`create_cli_app` 只挂六个模块（`src/interfaces/cli/main.py:54-66`，`_MODULE_GROUPS` 为空），7-1 明示缓交（`7-1-DF2`，归宿「7-4/后续」）。命令样板是 `commands/archive_commands.py:20-52`（`CommandContext` + `execute_command`，`controllers/base.py:68-94`）加控制器 `resolve(PORT_NAME)` → `asyncio.run(...)`（`controllers/archive_controller.py:19-34`）；全局参数经共享注解声明（`_params.py:28-45`）；表格格式化器对嵌套值只做 `str()` 展平（`formatters/table_formatter.py:18-22`）。7-1 的「12 命令 / 13 消费对」口径是其 AC-5 表的 SSOT（`tests/contracts/test_port_contract_unified_cli.py:24-60`、`:124-130`）；框架测试只断言六模块在 `--help` 可见（非排他，`tests/unit/interfaces/cli/test_cli_framework.py:51-59`）。
21. **持久化样板**：迁移文件 `deploy/postgresql/alembic/versions/018_brand_templates.py`（`revision = "018"`、`down_revision = "017"`，只增不改）；ORM 模型住 `src/infrastructure/storage/postgresql/models/`（`Base` 取自 `models/outbox.py`，`models/brand_template.py:14`）；仓储住 `src/infrastructure/storage/postgresql/repository/`，会话双模式——有请求 session 用 `get_session()`，没有时经注入的 `session_factory` 走 `session_context`（`repository/brand_template_repository.py:117-125`；outbox 同款 `src/infrastructure/messaging/outbox/outbox_repository.py:78-97`）。
22. **Prometheus 注册表是进程级资源**：`BusinessMetricsCollector()` 构造即向默认 REGISTRY 注册指标，二次构造抛 Duplicated timeseries，`build_metrics_port` 以模块级实例缓存对齐生命周期（`src/infrastructure/config/metrics.py:62-115`）；`MetricsAggregator.collect()` 等于 `generate_latest(默认 REGISTRY)` 加事件指标文本（`src/infrastructure/monitoring/aggregator.py:98-119`）——注册到默认 REGISTRY 的新指标自动出现在 `/api/v1/system/metrics`。
23. **测试载体约束**：验收用 `@scenario` 显式逐场景绑定并带「feature 场景数 == 绑定数」对账用例，禁用 `scenarios()`（`tests/acceptance/test_acceptance_api_gateway.py:1746`、`:1926-1937`）；HTTP 级验收用 `httpx.AsyncClient(transport=ASGITransport(app, client=…))` 跑在文件级共享事件循环上（`:93-133`、`:206-244`），不用 `TestClient`；验收与集成禁用替身与 `unittest.mock`，计数断言用手写薄包装与哨兵（用户裁定 2026-12-08，`tests/integration/test_integration_api_gateway.py:421-468`）；验收 conftest 按文件名关键词自动打服务 marker（`tests/acceptance/conftest.py:110`、`:138`——文件名 `health_dashboard` 不含任何关键词，marker 须显式挂）；`tests/e2e/` 只有 `__init__.py`，全仓没有 `e2e` marker 的使用。验收清理 PG 行的先例是按精确键删除（`test_acceptance_api_gateway.py:333`、`tests/acceptance/test_acceptance_agent_isolation.py:197`）。
24. **依赖版本**（`pyproject.toml`）：fastapi `^0.111.0`（`:16`）、pydantic `^2.5.2`（`:49`）、opentelemetry-api/sdk/exporter-otlp `^1.21.0`（`:89-91`，锁定 1.44.0）、prometheus-client `^0.21.1`（`:92`）、pytest-bdd `^8.0.0`（`:122`）——本 Story 零新增运行时依赖。
25. **部署面没有可视化承载**：仓内无前端工程、无静态资源挂载；compose 栈没有 Prometheus/Grafana；k3s 应用以 `SISYS_ENTRYPOINT_MODE=placeholder` 运行（`deploy/kubernetes/apps/sisys/base/deployment.yaml:83`）。Grafana 看板 JSON 与 Prometheus 清单都不在 kustomization 资源列表内。
26. **文档现状与强制契约**：`architecture.md:2174` 的 `system_routes.py`、`:2077` 的 `settings.py`、`:2342-2343` 的 `collect_metrics.py`/`check_health.py`、`README.md:136` 的 `sisys system doctor` 均与仓库不符（存量漂移，本 Story 只修订与自身交付面直接相关的条目）；`architecture.md:155-160` 写「禁止 infrastructure import application」，而 `.importlinter` 强制的是 domain 零外依赖（`:8`）、interfaces→application→domain 层序（`:45`）与三层互不反向依赖（`:54`、`:63`、`:78`），既有基础设施模块普遍 import application 端口（如 `src/infrastructure/monitoring/metrics_port_impl.py:10`）——本 Story 以强制契约为准。
27. **发件箱的运维读面已有半成品**：`PostgreSQLOutboxRepository.count_by_status() -> dict[str, int]`（`src/infrastructure/messaging/outbox/outbox_repository.py:208-215`）按状态分组计数，注释写明「运维巡检面——D11-a 清偿……SQL 巡检的正式替代，供 CLI/metrics 消费」；但它只在实现类上——领域端口 `OutboxRepository` 只有 `save`/`get_unpublished`/`mark_published`/`mark_pending`/`mark_failed`/`cleanup_old_published_records`（`src/domain/ports/outbox.py:24-71`），`InMemoryOutboxRepository` 也没有这个方法（`src/infrastructure/messaging/outbox/inmemory_outbox.py:22`）；端口契约测试的 `REQUIRED_METHODS` 锁四个方法（`tests/contracts/test_port_contract_repositories.py:176-181`）；端口注册 `outbox_repo` v1.0.0、SINGLETON、已注入 `session_factory`（`composition_root.py:625-639`）。发件箱轮询间隔缺省 1 秒（`src/infrastructure/messaging/outbox/outbox_processor.py:38`），轮询器只在 REST 进程的 lifespan 启动（`src/entrypoints/api_app.py:39-40`）——CLI 与心跳路径没有轮询宿主，待发布行会累积（`deferred-work.md:170`）。状态机：`get_unpublished` 取 `pending` 与 `failed` 两种状态（`outbox_repository.py:112`）——`failed` 是会被下一轮恢复重试的瞬态，重试耗尽归档为终态 `archived`（`archive`，`:217`；可经 `requeue` 显式重放，`:228`）；`cleanup_old_published_records`（`:247`）在 `src/` 内零调用——`published` 行无界累积，而 `count_by_status` 是无 WHERE 的全表分组（`:214`），代价随表增长。
28. **死信读面未上升为端口，死信表从未入迁移链**：`DeadLetterQueue` 只有 `enqueue`/`dequeue`（`src/domain/ports/dead_letter_queue.py:21-23`）；`PostgresDeadLetterQueue` 有 `count_pending()`（`src/infrastructure/messaging/outbox/postgres_dead_letter_queue.py:258`）与 `get_by_status()`（`:226`），但 `_session` 只取请求 session、没有 `session_factory` 回退（`:135-137`）；该 Protocol 在组合根没有任何注册；`InMemoryDeadLetterQueue` 不继承 Protocol，只有 `__len__`（`src/infrastructure/messaging/inmemory_dead_letter_queue.py:14-41`）；状态值域为 pending/processed/error（`postgres_dead_letter_queue.py:46`，列是 `String(20)`、无 CHECK）。**`dead_letter_queue` 表不在迁移链里**：`deploy/postgresql/alembic/versions/` 对它零命中，`DeadLetterQueueModel` 挂在模块内独立的 `Base(DeclarativeBase)` 上（`:28-31`），而 alembic 的 `target_metadata` 是 `pg_registry.metadata`（`deploy/postgresql/alembic/env.py:61`）、验收建表兜底 `Base.metadata.create_all` 只认共享模型包（`tests/acceptance/test_acceptance_postgresql_relational_layer.py:193-201`）——唯一建过这张表的验收在测试专用 schema 里手写 SQL（`tests/acceptance/test_acceptance_event_messaging_refactor.py:117-133`（`SET search_path` 在 `:165-185`））。生产写入面同样休眠：`enqueue` 的唯一调用点在未注册的消费者（`src/infrastructure/messaging/rabbitmq_consumer.py:205`；`set_dead_letter_queue` 零调用——`rabbitmq_listener.py:65`），`dequeue` 零调用。
29. **异常计数是进程生命周期的累计值**：`ExceptionMetricsPort` 只有 `record_exception`（`src/application/ports/exception_metrics_port.py:19-25`）；实现 `ExceptionMetricsImpl.collect_as_dict()` 返回以「类型」或「类型:异常码」为键的计数字典（`src/infrastructure/logging/exception_metrics_impl.py:35`、`:73-80`），重启归零、没有时间窗口；适配器 `ExceptionMetricsAdapter` 持有私有的实现实例并委托（`src/infrastructure/monitoring/exception_metrics_adapter.py:13-34`），以 `exception_metrics` SINGLETON 注册（`composition_root.py:942-950`）；适配器单测只用 `hasattr` 检查 `record_exception`（`tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py:70-74`）。
30. **端口扩方法的联动点**：显式继承 `OutboxRepository` 的测试替身有三处——`ConcreteOutboxRepository`（`tests/unit/domain/ports/test_outbox_repository.py:37`）与两个 `FailingOutboxRepository`（`tests/integration/test_integration_layer_collaboration.py:77`、`:112`），全仓没有对 `OutboxRepository` 的 `isinstance` 判定，端口加读方法对它们零影响；`DeadLetterQueue` 则不同——`test_protocol_is_runtime_checkable` 以 `isinstance(InMemoryDeadLetterQueue(), DeadLetterQueue)` 断言（`tests/unit/infrastructure/messaging/test_idempotency_retry.py:245-248`，`runtime_checkable` 按方法存在性判定），端口加 `count_pending` 后 `InMemoryDeadLetterQueue` 必须同步实现，否则该用例必红。另有四处须知：生产实现 `InMemoryOutboxRepository`（`inmemory_outbox.py:22`）与 `ExceptionMetricsAdapter`（`src/infrastructure/monitoring/exception_metrics_adapter.py:13`）显式继承 Protocol——未实现的新方法会继承方法体 `...`、静默返回 None，`hasattr` 测不出，须配行为断言；`AgentCheckpointPort` 与只读通道所需的 `CheckpointWithEvaluation`、`EVALUATION_SESSION_PREFIX` 同住一个模块（`agent_checkpoint.py:55`、`:128`、`:253`），只读通道守护只能按名字判定；`ExceptionMetricsPort` 不是 `runtime_checkable`（`src/application/ports/exception_metrics_port.py:12`），接线内省锚须对其实现类判定；`ContractGate` 对同一 interface 的原地扩方法恒判兼容且在 `src/` 内没有自动调用点（`src/domain/ports/contract_gate.py:63`）——兼容判定以契约测试断言版本与 `compatibility` 为准。
31. **Agent 状态机在生产链路没有写方**：`src/` 内唯一的 Agent 持久化是实例化用例的 `save`（`src/application/use_cases/agent_instantiation.py:138`，新建实例的状态恒为 `idle`）；实体的 `start()`/`complete()`/`fail()` `src/` 内零调用（单测 `tests/unit/domain/entities/test_agent.py` 有调用），工作流用例只把仓储当存在性守卫（`src/application/use_cases/run_agent_workflow.py:134`）。当前生产环境下 `status` 恒 `idle`、`failure_reason` 恒空、两个计数恒 0——文档审查 Round 1 新增的披露。
32. **进程级状态的单进程前提**：滑动窗口、异常计数与缓存计数都是进程内状态；评估检查点端口已自认「MVP 单进程前提，多 worker 下各进程分叉」（`src/application/ports/agent_checkpoint.py:262-267`）；生产清单的副本意图为 3（`deploy/kubernetes/apps/sisys/prod/kustomization.yaml:43-46`，现因 7-3-OD-17 实际渲染为 1），uvicorn 未开 `--workers`（`scripts/entrypoint.sh:66`）。
33. **PostgreSQL 连接池与 `AsyncSession` 的并发限制**：池 `pool_size=5`/`max_overflow=10`/`pool_timeout=30s`（`src/infrastructure/config/postgresql.py:36-38`）；请求会话惰性建连并持有到请求结束（`src/interfaces/api/middleware/session.py:69-82`）；同一个 `AsyncSession` 上的语句必须串行——连接尚未建立时并发执行会抛 `InvalidRequestError: This session is provisioning a new connection; concurrent operations are not permitted`（只读探针实测间歇复现）。Redis 池上限缺省 100、非阻塞（`src/infrastructure/config/redis.py:82`、`src/infrastructure/storage/redis/redis_manager.py:50-55`）——无界并发取连接会立即抛 `Too many connections`。PG 断链时 `session.execute()` 抛裸 `ConnectionRefusedError`（`OSError` 子类）而非 `OperationalError`——仓内包装先例捕 `(SQLAlchemyError, OSError)`（`src/infrastructure/storage/postgresql/repository/isolation_switch_log_repository.py` 捕 `(SQLAlchemyError, OSError)` 的两处先例）
34. **测试环境的共享库基线**：测试缺省解析为 LOCAL 环境、连本机开发库（`tests/environments.py:275-323` 的 `resolve_env` 缺省返回 LOCAL、`:224-229` 的 LOCAL 预设）；开发库 `event_outbox` 有上千行存量 `pending`（轮询器从未运行）——「最老待发布年龄超期」规则在测试环境恒触发，端到端的 `status == healthy` 不可构造；`sisys:agent:*` 当前为 0 键（全库约 1.8 万键，SCAN 实测：缺省步进约 357~666 毫秒，`count=1000` 约 8~16 毫秒）。pytest 的 `addopts` 含 `--dist loadgroup`（`pyproject.toml:285-293`）。
35. **验收建表走迁移兜底**：验收 conftest 不提供迁移保障，迁移保障是各文件自带的 fixture（`ensure_alembic_migration`——先子进程 `alembic upgrade head`，失败回退共享模型包的 `create_all`，`tests/acceptance/test_acceptance_postgresql_relational_layer.py:151-203`）；集成侧是 `tests/integration/conftest.py:503` 的进程级一次性缓存。CI 的交叉回归把测试目录随机排序（`.gitea/workflows/cr.yaml:309`），验收可能先于集成运行。
36. **CLI 载荷与执行形态**：`--mock` 载荷是 `{"mock": True, "command", "parameters", "session"}`、`--dry-run` 载荷是 `{"command", "port", "parameters"}`（`src/interfaces/cli/controllers/base.py:59-65`）；JSON 格式化器是 `json.dumps(default=str)`（`src/interfaces/cli/formatters/json_formatter.py:24`）——datetime 输出空格分隔形态、嵌套 dataclass 会被降维成 repr 字符串；控制器以 `asyncio.run` 另起私有循环（`src/interfaces/cli/controllers/archive_controller.py:26`）；7-1 的进程内直调先例是「直调前双清 → `SystemExit` 兜底 → 直调后再双清」（`tests/acceptance/test_acceptance_unified_cli.py:253-270`）。
37. **admin 门对账只识别一种写法**：`test_admin_gate_operations_equal_admin_rules`（`tests/unit/architecture/test_arch_api_gateway.py:240-272`）按单文件收集——辅助函数须名字以下划线开头且体内含 `has_any_role("admin")` 位置参数形态（`:106-114`），路由函数须以 `ast.Name` 直接调用该辅助函数（`:250-254`）；`Depends(_require_admin)`、关键字实参与跨文件复用都不被识别。7-2 的认证依赖检测器只遍历其冻结的 `_ENDPOINT_MATRIX`（`tests/unit/architecture/test_arch_rest_api.py:26-53`），不覆盖新路由文件；新路由的运行时防线是 `test_app.py` 的认证矩阵（`tests/unit/interfaces/api/test_app.py:163-224`、对账 `:285-297`）。
38. **锁定版本的两个事实**：prometheus-client 0.21.1 的 `Histogram.DEFAULT_BUCKETS` 是含末位 `INF` 的 15 元组；aio-pika 9.6.2 的 `connect(..., timeout=...)` 以 `asyncio.wait_for` 包裹建连、`connection.ready()` 在其外（`aio_pika/abc.py` 的 `connect` 签名——锁定版依赖库文件），关键字是 `login`/`virtualhost`。

---

## ✅ Acceptance Criteria 验收标准

### AC-1: 健康度仪表盘聚合视图

**Given** 系统正在运行，请求方具备 `admin` 角色
**When** 请求 `GET /api/v1/system/dashboard`
**Then** 响应 200，响应体是一次仪表盘快照：`generated_at`（UTC，ISO 8601）、`status`（`healthy`/`degraded`/`unhealthy`）、`build_degraded`（六个数据段任一 `degraded=true` 即为 true——它是**本次快照采集完整性**的标志；`status` 是被观测系统的健康结论，组件不健康时 `status` 为 `unhealthy`/`degraded` 而 `build_degraded` 为 false 是合法组合）与六个数据段 `components`、`agents`、`latency`、`tokens`、`cache`、`events`——每段恒含 `available` 与 `degraded` 两个哨兵键；其中 `latency`、`cache` 与 `events.exceptions` 是**处理该请求的进程**的本地状态（响应模型的字段 description 标注「本进程」——OD-19）
**And** 某数据段整体失败时该段降级（`available=false`、`degraded=true`、`error_code` 口径见 DC-18；降级段的载荷形状见数据模型节「降级载荷口径」——键恒在、非 `events` 段取空态），未依赖该数据源的段照常返回，响应仍为 200；同一数据源支撑多个段时一并降级（PostgreSQL 断链同时令 `tokens` 段与 `events` 段的发件箱、死信两个子源降级）；`events` 段单子源失败只置 `degraded=true`（AC-12）；全部数据源失败时 `status` 不得为 `healthy`
**And** `cache` 段取自语义缓存的真实计数（`cache_metrics` 端口）：`hit_rate`、`hits`、`misses`、`estimated_tokens_saved`
**And** 数据段读取受时间预算约束（`DashboardPolicy.section_timeout_seconds`，缺省 2 秒——与探测预算同源，DC-26）：预算耗尽时该段按不可用降级（`error_code` 为 `UNCODED:TimeoutError`），快照在「探测预算与段预算的较大者」加汇总开销内返回——挂起型故障（依赖冻结、网络黑洞）下仪表盘仍可用；组件段不设段预算（逐探测已有超时权威），`events` 段按子源计（两个 PostgreSQL 子源读共享同一截止时刻，进程内的异常计数子源不占预算——PG 挂起时 `outbox` 与 `dead_letters_pending` 为 null 而 `exceptions` 非 null、`events.available == true`）

**验证标准/Validation Criteria:**
- [ ] 全量装配下 admin 请求 200，六段键与两个哨兵齐全（验收）
- [ ] PostgreSQL 指向未监听端口后：`tokens.available == false`、`tokens.degraded == true`、`status == "unhealthy"`，HTTP 仍 200；同时 `events.available == true`、`events.degraded == true`、`events.outbox` 与 `events.dead_letters_pending` 为 null、`events.exceptions` 非 null（验收）
- [ ] Redis 指向未监听端口后服务级直调：`agents.available == false`、`agents.degraded == true`（验收——该形态下 HTTP 面被网关的限流存储依赖挡住，见 7-3 AC-7）
- [ ] 样本数为 0 时 `latency.items[*]` 的 `sample_count == 0`，四个分位数与 `within_target` 均为 null（验收）
- [ ] 段级容错逐段成立：五个数据段（`agents`、`latency`、`tokens`、`cache` 与 `events` 的三子源全失败）各注入一种失败 → 该段 `available=false`；`events` 段单子源失败另测（`available=true`、`degraded=true`、对应字段为 null）。`components` 段不参与——探测失败已转化为条目结果，该段哨兵恒为 `available=true`、`degraded=false`（单测）
- [ ] 挂起的数据源被段预算判降级：挂起的账本聚合 / Agent 枚举 + 缩小预算 → 快照在预算内返回、该段 `available=false` 且 `error_code == "UNCODED:TimeoutError"`、内层协程被取消（单测）
- [ ] `events` 段的子源级预算：挂起的发件箱读耗尽预算 → `outbox` 与 `dead_letters_pending` 为 null、`exceptions` 非 null、`events.available == true`；预算耗尽后死信读不发起（单测）
- [ ] 组件段豁免段预算：探测预算与段预算等值且六探测挂起 → 仍得六个 `timeout` 条目（单测——外层包裹会抢在探测结果汇总前取消 gather）
- [ ] 黑洞型 PostgreSQL（进程内只接受不响应的监听器）下服务级直调：构建在预算量级内返回、`tokens` 段与 `events` 的两个 PG 子源降级且异常码 `UNCODED:TimeoutError`、postgresql 组件 `detail == "timeout"`、构建后 PG 池检出数回到基线（集成）
- [ ] 哨兵不变量：`available=false` 而 `degraded=false` 的段构造抛 242；`status == healthy` 而存在降级段或 `build_degraded == true` 的快照构造抛 242（单测）
- [ ] 探测管线自身失败（适配器违约）时六个组件各得一条 `unhealthy` 条目（失败类别取异常类名）、系统状态 `unhealthy`——不以「零条目 + 可用」兜底（单测）
- [ ] 响应不缓存：经网关的响应带 `Cache-Control: no-store`（7-3 既有头，验收断言）

### AC-2: 基础设施组件健康

**Given** 六个组件探测已装配——PostgreSQL、Redis、Qdrant、MinIO、Neo4j、RabbitMQ
**When** 构建仪表盘
**Then** 六个探测并发执行，`components.items` 恰含这六个组件，各以扁平字段给出 `name`、`critical`、`status`（`healthy`/`unhealthy`）、`latency_ms`（探测完成时非负、超时取消时为 null）与 `detail`（健康时为 null；失败时为失败类别名）
**And** 失败类别名只有四类取值：单个探测超过 2 秒 → `timeout`；探测抛异常 → 异常类名；`health_check()` 返回 False → `check_failed`（四个连接管理器吞掉异常只返回 False，是真实断链最常见的形态）；MinIO HTTP 探测的非 2xx 响应 → `http_<状态码>`；`detail` 不含主机、端口、凭据或连接串
**And** 系统状态由组件健康推导：任一关键组件（PostgreSQL、Redis、RabbitMQ）不健康 → `unhealthy`；只有非关键组件（Qdrant、MinIO、Neo4j）不健康 → `degraded`
**And** 探测不改变被探测组件的状态、不复用业务连接——RabbitMQ 探测用独立短连接（不复用发布器连接），MinIO 探测访问其免认证的健康检查端点 `/minio/health/cluster`（DC-19），其余四个探测调用各连接管理器自己的 `health_check()`

**验证标准/Validation Criteria:**
- [ ] 六个组件名集合恒等于期望，健康环境下六项皆 `healthy` 且 `latency_ms >= 0`（验收——需六个服务全部可达，任一不可达时 `pytest.skip`）
- [ ] Neo4j 指向未监听端口后经 HTTP：`neo4j` 为 `unhealthy`、`detail == "check_failed"`、200（验收——不断言 `status == "degraded"` 的翻转：共享库基线下无判别力）
- [ ] RabbitMQ 指向未监听端口后经 HTTP：`rabbitmq` 为 `unhealthy`、`status == "unhealthy"`、200（验收）
- [ ] 超时路径：挂起的探测在预算耗尽后被判 `unhealthy` 且 `detail == "timeout"`（单测，超时阈值经策略对象注入为小值）
- [ ] 异常与 False 路径：探测抛出领域异常 → `unhealthy`，`detail` 为异常类名；`health_check()` 返回 False → `detail == "check_failed"`（单测）
- [ ] `detail` 不含配置中的主机、端口与口令（单测：构造含口令的配置，断言结果对象与日志不出现该口令）
- [ ] 探测并发：六探测总耗时约等于最慢探测的耗时而非各探测耗时之和（单测：注入带延迟的探测替身）
- [ ] RabbitMQ 探测自带严格小于外层预算的连接超时：注入忽略超时的挂起连接函数、对 `probe()` 包外层 `wait_for` → 正常返回 `detail == "timeout"` 而非抛 `TimeoutError`（单测）
- [ ] MinIO 探测：健康端点 200 → `healthy`；503 → `unhealthy` 且 `detail == "http_503"`；连接异常 → 原样上抛（由聚合服务统一转为异常类名，Task 6C）；请求超时等于探测预算的 0.8 倍（`httpx.TimeoutException` → `unhealthy`、`latency_ms=None`、`detail == "timeout"`）（单测——经注入的 `transport` 挂 `httpx.MockTransport`，不访问真实网络）
- [ ] MinIO 探测不读代理环境变量：构造 HTTP 客户端时显式 `trust_env=False`——与 minio-py 缺省客户端（不读代理环境变量）同口径（单测以薄包装捕获构造实参；显式 `transport` 下环境代理本就不生效，只能捕获实参——代码审查 Round 1）
- [ ] RabbitMQ 探测的连接关闭加屏蔽并显式保活：外层预算在关闭阶段触发时 `probe()` 以 `TimeoutError` 返回，关闭仍作为后台任务跑完（常驻进程）——关闭任务登记进模块级集合（事件循环只持任务的弱引用，裸 `shield` 下连接只剩弱引用并 GC 后无从放行）（单测——代码审查 Round 1）
- [ ] 被外层预算遗弃的关闭任务随后失败：异常被取回并留一条只含类名的 WARNING、事件循环异常处理器零消息——不再落「Task exception was never retrieved」（单测——代码审查 Round 3；验收标准随 Round 4 补齐）
- [ ] `ComponentProbeResult` 的状态类型与失败类别守卫：`status` 须为 `HealthStatus` 成员（`str, Enum` 混入语义下裸字符串与成员相等、却被 `is` 比较放过）、`unhealthy` 必带 `detail`——违例抛 242（单测——代码审查 Round 1）

### AC-3: Agent 健康度

**Given** Redis 中存在状态有效期内的 Agent 实例
**When** 构建仪表盘
**Then** `agents.items` 列出这些 Agent（按 `updated_at` 降序，至多 200 个）：`agent_id`、`name`、`role`、`status`（线上值为小写 `idle`/`running`/`waiting`/`completed`/`failed`——`AgentStatus` 的枚举值）、`health`（`failed` → `unhealthy`，其余 `healthy`）、`failure_reason`（无失败原因为空串——与实体缺省一致）、`updated_at`，以及最近一次评估的 `overall_score`、`hallucination_score`、`context_relevance`、`confidence_accuracy`（无评估记录时为 null）
**And** `agents.active_sessions` 与 `agents.failed_count` 对**枚举到的全部** Agent 求和（截断之前）——前者等于状态为 `running` 或 `waiting` 的数，后者等于 `failed` 的数；`max_sessions` 为 10（architecture.md §1.4 的 MVP 并发 Agent 会话数）
**And** 系统状态推导含两条 Agent 规则：存在 `failed` 的 Agent → `degraded`（语义是「存在需关注的 Agent」而非组件故障——该状态在 Agent 状态 TTL 内存续，直到被重新运行或过期）；`active_sessions >= max_sessions` → `degraded`
**And** 评估分数经只读通道取得（`snapshot_repository.load` 加 `from_snapshot` 纯转换），仪表盘不调用带副作用的 `AgentCheckpointPort.restore`；最近一次评估取 `evaluation_history[-1]`，空历史时四个分数为 null；读取以有界并发进行（进程级并发闸——每个事件循环至多 16 路在途、跨请求合计不超；取值随 Redis 池上限与段预算双向标定，不得无界 `gather`——代码审查 Round 2 订正，原为 8 路）
**And** 枚举经 `AgentRepository.list_all`（端口扩展，v1.0.0 → v1.1.0）：Redis `SCAN`（`count=1000` 显式步进）匹配 `sisys:agent:*` 后以 pipeline 逐键读取；单条损坏跳过并记警告（损坏含反序列化抛错、自由文本字段类型漂移与无时区时间戳三类——代码审查 Round 3 / Round 4；日志只含 `agent_id` 与异常类名，不含原始 JSON），读取前已过期的键静默跳过，`SCAN` 返回的重复键保序去重，都不因一条坏数据让整段失败；排序（更新时刻相同以 `agent_id` 决胜）与 200 截断在聚合服务内完成——键空间内的有效 Agent 多于扫描上限时不保证是全局最新、两个计数只覆盖枚举上限内的 Agent（如实注记）
**And** 生产链路的状态迁移写方尚未接入（事实 31）——`running`/`failed` 在当前生产环境不出现，本 Story 交付的是承载面（OD-18）

**验证标准/Validation Criteria:**
- [ ] 创建 `running` 与 `failed` 两个真实 Agent（`save(agent, ttl=3600)`——`ttl` 是必填参数）后，两者的 `status`、`health` 与 `failure_reason` 逐字段相等（验收；这两个状态是夹具构造态，不是当前生产可达态）
- [ ] 活跃会话计数等于响应中 `running` 与 `waiting` 的 Agent 条目数，`failed_count` 等于 `failed` 条目数，`max_sessions == 10`（验收——内部一致性断言，不做跨场景相对计数；前提是键空间内有效 Agent 不超过 200 个：`len(items) < max_agents`——超过时 `items` 被截断，断言退化为 `active_sessions >= items 内相应状态的条目数`）
- [ ] 经真实 `agent_checkpoint.record(agent_id=str(agent_id), evaluation_result=EvaluationResult(四分数), predicted=0.x)` 写入一条评估后，四个分数逐值相等（验收——装配先例 `tests/acceptance/test_acceptance_checkpoint_evaluation.py:596-636`、`record` 调用先例 `:1265`）
- [ ] 无评估记录的 Agent 四个分数为 null（验收，取 `failed` Agent 样本）
- [ ] `list_all`：键集合、`limit` 上界、损坏条目跳过（含自由文本字段类型漂移与无时区时间戳——代码审查 Round 3 / Round 4）、过期键跳过、Redis 故障包装 `StorageError`、`scan_iter` 调用参数含 `count`（单测 + 真实 Redis 集成）
- [ ] 评估闸上限的取值依据（代码审查 Round 2）：字面锁 16；单构建连接预算 `闸 + 2 ≤ 部署模板池上限`（从 `deploy/redis/.env.example` 解析）；20 路并发满载 `闸 + 2 × 20 ≤ 代码缺省池上限`；排队时延 `200 × 5ms × 20 ÷ 闸 × 1.25 ≤ 段预算`（单测——四条算术不变量）
- [ ] 枚举上限的单一真源（代码审查 Round 5）：`DashboardPolicy().agent_scan_limit == LIST_ALL_MAX_LIMIT == 1000`；等于上界合法、越界在构造期抛 242（单测）
- [ ] 截断语义：300 个键时 `items` 为按 `updated_at` 最新的 200 个，`active_sessions`/`failed_count` 覆盖全部 300 个（单测）
- [ ] 端口契约同步：`REQUIRED_METHODS` 含 `list_all`、版本 `v1.1.0`、`compatibility` 含 `v1.0.0`（契约测试）
- [ ] 只读通道守护：服务与用例模块零 `AgentCheckpointPort` 名字引用、零 `"agent_checkpoint"` 端口解析；从同模块按名导入 `CheckpointWithEvaluation` 与 `EVALUATION_SESSION_PREFIX` 允许（架构测试 AST）

### AC-4: Token 消耗与成本（真实用量）

**Given** LLM 调用经 `LitellmLLMClient` 返回带 `usage` 的响应
**When** 响应解析成功（`generate` 与 `structured_generate` 两条路径——后者在 Schema 转换之前记录，转换失败时用量已实际发生）
**Then** 本次调用写入逐次调用明细账本（PostgreSQL 表 `token_usage_log`，一次 LLM 调用一行：入账时刻、生效模型名（请求侧 `config.model`——与 UDMR 配置名、价目表键同口径，DC-24）、路由类型、调用类型 `generate`/`structured_generate`、`prompt_tokens`/`completion_tokens`/`total_tokens`（合计由前两者重算）、按调用时单价算出的成本、调用耗时（重试块整体的墙钟耗时，含退避——调用方感知的端到端时长）；以独立短事务提交——不随请求事务回滚），成本按 `CostCalculator` 计算；同一份用量转发到既有 `metrics.record_token_usage`/`record_cost`（Prometheus 计数器自此有真实写入方）
**And** 路由类型按生效模型名是否属于 UDMR 启用中的云端模型名集合判定（是 → `cloud`，否 → `local`；集合取 `UDMRConfig.from_env().cloud_configs` 的模型名——单模型停用项在解析时已被滤除；**不以主开关 `UDMR_ENABLED` 门控**：既有的 `build_default_llm_config()` 与 `build_cost_calculator()` 都不看主开关（`src/infrastructure/config/llm.py:27-39`），门控会让「实际请求云端、按云端价计费」的调用被标成 `local`；入参取 `_merge_config` 合并后的生效配置 `cfg`（其 `model` 才是实际送入 `litellm.acompletion` 的模型））。转发顺序是先 `metrics`（进程内、零 IO）后账本（IO）；账本写入以 `asyncio.wait_for` 设 1 秒等待上限（DC-20）；入账失败只记警告日志，不影响 LLM 调用的返回值与异常，也不吞掉已转发给 `metrics` 的用量
**And** 仪表盘 `tokens` 段由**一次** SQL 聚合得到（窗口 `[min(本月起点, 趋势起点), now)`，小时桶 × 模型 × 路由类型——DC-21）：`today` 与 `month` 两个窗口的 `calls`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`cost_cny`；最近 24 个小时桶的 `trend`（`hour_start`、`calls`、`total_tokens`——同小时内不同模型与路由类型的桶累加为一点）；按模型拆分的 `by_model`（本月窗口：`model`、`route_type`、`calls`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`cost_cny`）；以及三个窗口的起始时刻。日界与小时截断按 UTC 计算（日界时区显式固定为单一值——理由见 DC-10）
**And** 明细是成本数据的真相源——保留全部逐次记录，任何维度的统计都能从明细重算；应用重启后今日与本月合计不回退
**And** 账本口径是「经 `LitellmLLMClient` 的调用」——Embedding 与 Reranker 客户端的 token 不入账（OD-3）

**验证标准/Validation Criteria:**
- [ ] 经真实账本写入 3 条记录（本场景唯一的模型名，两条 `cloud` 一条 `local`；成本取二进制可精确表示的值）后：`by_model` 中该模型两个路由类型条目的 `calls`/`prompt_tokens`/`completion_tokens`/`total_tokens`/`cost_cny` 逐值等于写入量；`month` 各列等于响应 `by_model` 全部条目的逐列之和（同一次聚合结果的内部一致性，`cost_cny` 用 `pytest.approx`）；`today` 各列不大于 `month` 对应列（验收）
- [ ] 最近 24 个小时桶：`trend` 恰 24 个桶、按小时升序、末桶为响应 `generated_at` 所在小时、首桶起点等于末桶起点减 23 小时、当前小时桶 `total_tokens` 相对增量不少于写入量（验收）
- [ ] 真实 LLM 一次调用后该模型的 `calls` 相对增量不少于 1（验收；LLM 端点不可达时 `pytest.skip`——接线本身由单测与集成测试无条件承载；该场景留下的账本行不清理，见测试隔离约束；入账须在 1 秒等待上限内提交成功——慢 CI 上存在偶红窗口，如实注记）
- [ ] `generate` 与 `structured_generate` 各调用一次记录器，参数取自解析后的 `usage`、生效配置、调用类型与测得的耗时；`structured_generate` 在 Schema 转换失败时记录器仍恰被调用一次；`usage` 缺失或 `prompt_tokens`/`completion_tokens` 任一缺失（解析器已滤除 None 值——形态为键不存在）时不调用（单测）
- [ ] 记录器抛出任意异常或挂起时 `generate` 仍正常返回且耗时有界（单测——挂起用例把超时常量缩小注入，不实睡 1 秒；并以 `== 1.0` 锁生产缺省值）
- [ ] 账本真实 PG：两次 `record` 落两行明细、同一小时的两次调用聚合为同一小时桶且合计翻倍、跨小时分桶、`query` 的时间范围是半开区间 `[start, end)`、`start > end` 抛 `EntityValidationError`（242）、`start == end` 返回零桶、PG 故障包装 `StorageError`（103）、千行明细下 `query` 单次耗时小于 100ms（集成——1-19「聚合查询延迟 P95<100ms」的同口径）
- [ ] 明细可追溯：窗口内逐次行数等于写入次数（集成——按本场景唯一模型名直查明细表核对，不为此新增读面）
- [ ] 记录器 → 账本 → 既有 `metrics` 计数器的整链：真实 PG + 真实记录器 + 手工构造的 `LLMResponse`，账本行与 `sisys_token_prompt_total{model,route_type}` 同步增加（集成）
- [ ] 迁移 `019` 在 head 链上：测试库中表存在、`occurred_at` 索引在位、列与约束同 ORM 模型（`information_schema` 断言——alembic 与 `create_all` 两条建表路径下均成立；`upgrade head` → `downgrade -1` → `upgrade head` 往返在一次性临时库上手工留痕）（集成）

### AC-5: 检索延迟

**Given** `hybrid_search_service` 与 `layered_retrieval_service` 的工厂已注入延迟度量端口
**When** `HybridSearchService.search`、`LayeredRetrievalService.search_top_down` 或 `search_bottom_up` 被调用（成功或失败——入参校验失败的瞬时拒绝不计）
**Then** 调用耗时（`time.perf_counter`，计时起点在入参校验之后——`LayeredRetrievalService` 须置于 `_validate_inputs` 与 `_validate_level` 两步校验之后，`ValidationError` 与 `LevelTransitionError` 均不记样本）记入进程内滑动窗口（10 分钟、至多 2048 个样本——**本进程**状态，OD-19），并同步观测到 Prometheus 直方图 `sisys_operation_duration_seconds{operation}`；操作名 `retrieval.hybrid` 与 `retrieval.layered` 是常量单一真源
**And** `latency.items` 对两个操作各给出 `operation`、`sample_count`、`p50_ms`、`p95_ms`、`p99_ms`、`max_ms`、`window_seconds`、`target_p95_ms`（800——architecture.md §1.4 的 MVP 检索延迟目标；`within_target = (p95_ms <= target_p95_ms)`，等于目标算达标）与 `within_target`；`within_target` 在无样本或样本数不足 20 时为 null（nearest-rank 的 P95 在 n ≤ 19 时恒等于最大值——一次慢检索不足以判定超标）
**And** 任一操作的 `within_target == false` → 系统状态 `degraded`（样本不足时不参与推导）
**And** 分位数定义为 nearest-rank：窗口内样本升序排序后取第 `ceil(q × n)` 个；分位点取闭集 {0.5, 0.95, 0.99}

**验证标准/Validation Criteria:**
- [ ] 经 `search_top_down(target_level="L3", collection=…)` 入口真实检索调用一次后，`retrieval.layered` 的 `sample_count` 恰递增 1、`retrieval.hybrid` 至少递增 1（验收——不以调用结果形态为前置：对不存在的 collection 检索时稀疏通道吞异常返回空、Graph 通道不依赖 collection，调用通常以空列表成功结束；成功与异常出口都计样本）
- [ ] 已知样本集的 `p50`/`p95`/`p99`/`max` 精确值（验收·服务级 + 单测，含 n=1、n=2、全等样本、样本滑出窗口四种形态）
- [ ] 样本不足判据：记入 19 个超标样本 → `within_target == null` 且系统状态不因此降级；第 20 个样本记入后 → `within_target == false`（单测）
- [ ] 样本超出窗口后不再计入（单测，时钟注入）
- [ ] 检索延迟超出目标时 `status == "degraded"`（验收·服务级——记入至少 20 个样本；手工装配：`probes` 取空元组、发件箱与死信取空的内存实现——脱离真实探测与共享库基线）
- [ ] 失败路径同样记样本且异常原样上抛（单测：内层抛 `HybridSearchError` → 样本数 +1、异常透传）；入参校验失败（`ValidationError`）不记样本（单测）
- [ ] 未注入端口时零行为变化：两个服务的存量单测零改动全绿
- [ ] `/api/v1/system/metrics` 文本含 `sisys_operation_duration_seconds_bucket` 与 `_count`（集成）
- [ ] 直方图有限边界锁：`Histogram.DEFAULT_BUCKETS` 去掉末位 `INF` 后与 OTel semconv 的 14 个 ExplicitBucketBoundaries 逐值相等（semconv 边界以字面量元组写在测试里并注规范出处——锁定版 SDK 的 semconv 包不含桶边界常量；锁定版 `DEFAULT_BUCKETS` 是含 `INF` 的 15 元组）（单测锁，防两侧演进后静默分叉）
- [ ] 分位点闭集：`q` 不在 {0.5, 0.95, 0.99} 抛 242；闭集内全部 `(q, n)`（n ≤ 2048）的位次等于整数精确算术结果（单测全量枚举）

### AC-6: 指标经 OpenTelemetry Trace 输出

**Given** 全局 TracerProvider 已由追踪开关或注入通道就位
**When** 构建仪表盘
**Then** 发射一个根 span `health_dashboard`，属性取值与同一快照的响应体同源：`health.status`、`health.build_degraded`、`health.failed_components`（不健康组件数，int）、`agents.active`、`agents.failed`、`retrieval.hybrid.p95_ms`、`retrieval.layered.p95_ms`、`token.today.total_tokens`、`token.month.total_tokens`、`token.month.cost_cny`、`cache.hit_rate`、`events.outbox_pending`、`events.outbox_oldest_pending_age_seconds`、`events.dead_letters_pending`、`events.exception_total`（不可用的段——`available=false`——其属性整体不写入，空态零值不是观测量；`events` 的子源为 null 者与取值为 null 的指标亦不写入——服务在传入前滤除，不依赖 SDK 的静默丢弃；降级结论由 `health.status` 与 `health.build_degraded` 给出）
**And** 每个组件探测一个子 span `health.probe`（`health.component`、`health.component_status`、`health.latency_ms`），每个数据段一个子 span `health.section.<段名>`（`health.section.available`、`health.section.degraded`）；span 名与属性键登记在 `SpanNames`/`SpanAttributeKeys`；仪表盘 span 归入 5.7 既有的 instrumentation scope `sisys.agent`
**And** 追踪未启用（无可用 tracer 来源，`create_span` yield None）时仪表盘照常返回；span 写入失败不影响构建结果

**验证标准/Validation Criteria:**
- [ ] 经真实 `PhoenixTracer(...).initialize()` 加 `InMemorySpanExporter` 的全量装配请求：根 span 恰 1 个、`health.probe` 恰 6 个、`health.section.*` 恰 6 个，属性逐值与响应体相等（验收）
- [ ] 全局 provider 未 set：先断言 `agent_tracing` 端口的 `create_span` 句柄为 None（降级判据可观测），再经 HTTP 断言 200 且六段齐全（验收——该形态下没有导出器可挂，「导出器零 span」恒真不作断言）
- [ ] `create_span` yield None 的分支被覆盖且结果与可用分支一致（单测）
- [ ] 键字符串单一真源：新增键的字面值被字面断言锁定（单测，防拼写漂移）
- [ ] 属性值类型符合 OTel 契约（str/bool/int/float；None 不传入）（单测）
- [ ] 不可用段的属性整体不写入：`agents` / `tokens` / `cache` / `latency` 段降级时对应键不在根 span 属性中，未降级的子源照常写入（单测——代码审查 Round 1）；验收侧的期望构造按段可用性独立构造并带自检——对响应体的副本置 `tokens.available = false` 后 `token.*` 三键不在期望集合中（验收——代码审查 Round 2）

### AC-7: 访问控制与网关准入

**Given** 端点 `GET /api/v1/system/dashboard` 已挂载，并在网关路由表登记具名规则 `system-dashboard`（需认证、`admin`、标准限流档与标准请求体档——`RateLimitTier.IP_AND_USER` 与 `BodyLimitTier.STANDARD`，与两条既有 admin 规则同档；`methods=frozenset({"GET"})`、`match=PathMatch.EXACT`，置于 `metrics` 规则之后）
**When** 未携带令牌 / 非 admin 用户 / admin 用户请求
**Then** 依次为 401（`EXCEPTION_205`，`WWW-Authenticate: Bearer`）/ 403（`EXCEPTION_204`，`context.stage == "role_routing"`）/ 200
**And** 路由函数体内保留 admin 判定（纵深防御），与网关规则双向对账——判定须取 7-3 对账检测器识别的写法（事实 37）：`_require_admin` 在路由文件内本地定义（下划线开头、体内含 `has_any_role("admin")` 位置参数形态），路由函数体内按名直接调用 `_require_admin(current_user)`；`Depends(_require_admin)`、关键字实参与跨文件复用辅助函数都不被识别

**验证标准/Validation Criteria:**
- [ ] 三类请求的端到端断言（验收；错误体断言 `error.code`、`error.context` 与 `request_id`，响应头 `X-Error-Code`、`X-Request-ID`）
- [ ] 运行时认证矩阵：`_PROTECTED_OPERATIONS` 增 `("GET", "/api/v1/system/dashboard")`（置于 `/api/v1/search/trace/{document_id}` 之后，保持字典序惯例；对账是集合比较，不强制顺序），对账用例全绿
- [ ] admin 门对账：路由级判定与网关 `required_role == "admin"` 的操作集合双向相等
- [ ] 缺省路由表：规则总数 12（具名 11 + 缺省 1），ID 唯一；`system-dashboard` 与任何规则无同优先级路径重叠
- [ ] 透传面不变：仍恰为 5 个操作，`_AUTH_EXEMPT_PATHS` 零改动
- [ ] 7-3 的 admin 门与透传面对账用例零改动全绿

### AC-8: CLI 触点

**Given** `sisys system` 命令组已挂载，含 `health` 与 `monitor` 两个命令（两级形态——service + action，interface-design §4.3 既有口径）
**When** 执行 `sisys system health [--format json|table|pretty]` 或 `sisys system monitor [--format …]`
**Then** 命令直接经端口解析器调用仪表盘用例（不走 HTTP）：`health` 的 `table` 与 `pretty` 输出六组件行（控制器显式按 `name`、`status`、`latency_ms`、`critical`、`detail` 键序构造字典，不沿用 `ComponentProbeResult` 的字段序），`json` 输出快照的 `components` 段；`monitor` 的 `json` 输出完整快照（与 HTTP 面**解析后深度相等**——复用响应模型的 `model_dump(mode="json")`，DC-23；不是逐字节：CLI 格式化器用 JSON 缺省分隔符、HTTP 用紧凑分隔符），`table` 与 `pretty` 输出摘要行，扁平字典的键与 JSON 同源（snake_case 英文键，冻结如下）：`status`、`generated_at`、`build_degraded`、`degraded_sections`（逗号分隔字符串，元素形如 `段名=码`，无降级段时为 `"-"`）、`unhealthy_components`（逗号分隔字符串，无不健康组件时为 `"-"`；避免表格格式化器对 `list` 做 `str()` 展平——占位取 `"-"` 而非 `""`：格式化器会剪掉空串值的分隔符、行上只剩键名，`-` 是可见单元格）、`active_sessions`、`agents_failed`（`agents` 段不可用时与 `active_sessions` 同为 `None`——「存在 failed Agent → degraded」规则的输入；代码审查 Round 4，审查新增——用户 2026-12-12 已追认）、`today_total_tokens`、`today_cost_cny`、`outbox_pending`、`outbox_oldest_pending_age_seconds`、`dead_letters_pending`；两种空值形态有别——`-` 是空列表，`None` 是段或子源不可用；检索延迟、缓存命中与异常计数三项是进程本地状态，在独立进程的 CLI 面恒为空态值（样本 0、分位数 null、计数 0），不进摘要；段降级（`available=False`）或 `events` 子源为 `None` 时对应摘要数值键取 `None`（不冒充 `0`）
**And** 两条命令是查询命令，退出码恒 0（系统状态经输出表达——探针语义归 7-3-OD-13 的独立就绪探针；脚本判定解析 `--format json` 的 `status`；`monitor` 的 `--help` 写明退出码口径、进程本地段恒为空态值与最老待发布年龄的降级阈值（缺省 300 秒）——代码审查 Round 4 / Round 5）；`--yes`/`--dry-run`/`--mock` 遵守 7-1 的既有短路契约（`--dry-run` 不装配不执行，`--mock` 返回 mock 载荷）；`--format` 非法值退出码 2；`sisys system --help` 与两条命令的 `--help` 退出码 0
**And** CLI 面不经网关、无角色门——信任边界是主机账号与 `.env` 读权限（7-1 既定口径，OD-20）

**验证标准/Validation Criteria:**
- [ ] `system health --format table` 退出 0 且输出六组件名与状态（验收，进程内直调 `main_cli.main`）
- [ ] `system monitor` 三种格式各退出 0，`json` 可解析、含 `status` 且 `generated_at` 以 `T` 连接日期与时间、以 `Z` 结尾（验收）
- [ ] `--dry-run --format json` 输出的 `port` 等于 `health_dashboard_use_case`；`--mock --format json` 输出含 `"mock": true`（验收——JSON 键带引号，7-1 `test_cli_framework.py:211` 同款；`table`/`pretty` 不以其断言）
- [ ] `--help` 可达与 `--format` 非法值退出码；摘要行字段；`health` 的 `json` 载荷可被响应模型的 `components` 字段反向校验；「零端口解析」以 stub 解析器的调用计数断言（单测）
- [ ] 摘要含 `agents_failed`（段可用时为 failed 数、不可用时为 `None`）；空列表占位在表格里是可见单元格（`degraded_sections` 行以 `| -` 结尾——空串占位会被格式化器剪成只剩键名）（单测——代码审查 Round 4）
- [ ] 命令-端口消费对 `("system health", "health_dashboard_use_case")`、`("system monitor", "health_dashboard_use_case")` 注册可达（契约测试）
- [ ] 7-1 的 12 命令 / 13 消费对契约文件零改动全绿

### AC-9: 性能与并发

**Given** 六个组件健康，admin 令牌有效
**When** 连续请求仪表盘（预热 5 次后串行采样 50 次）与 20 路并发请求
**Then** 仪表盘数据刷新延迟 P95 < 500ms（epics 的性能条目；阈值乘并行因子 `SISYS_TEST_PARALLELISM`，集成测试承载）
**And** 20 路并发查看全部 2xx，且连接无泄漏——PG 池检出数回到用例前的基线、Redis 池可被取满（在用数回 0）。epics「API 可用性≥99%」在本 Story 的验证口径即该场景的成功率（可用性比率本身不可在测试中证明，口径同 7-3-OD-10）
**And** 单次构建对 PostgreSQL 的业务查询有上界：账本聚合 1 次 + 发件箱 2 次 + 死信 1 次 = 4 次（不含组件探测的 `SELECT 1`）。池上限 15 条连接、`pool_timeout` 30 秒（事实 33）——并发下短连接的排队只影响时延，不致失败（前提是毫秒级短查询：单次构建同时占至多 3 条 PG 连接——探测、账本聚合、事件读各 1；单条慢到约 0.5 秒以上时 20 路并发下后到构建开始在 2 秒预算内取不到连接，估算 20 × 3 × 0.5 ÷ 15 = 2 秒。连接预算此前只标定了 Redis 侧——代码审查 Round 3）

**验证标准/Validation Criteria:**
- [ ] 20 路并发全部 200，响应体均为合法快照（验收）
- [ ] 预热后采样的 P95 小于 500ms × 并行因子（集成）
- [ ] 单次构建的 PG 业务查询恰 4 次（集成——以 SQLAlchemy 的 `event.listen(engine.sync_engine, "before_cursor_execute", …)` 事件钩子计数（AsyncEngine 必须挂 `sync_engine`，直挂抛 `NotImplementedError`）：官方机制、非替身、天然覆盖全部独立短会话（asyncpg 的 BEGIN/COMMIT 不经 cursor 事件，只数业务语句）；按语句稳定子串分类并排除探测的 `SELECT 1`；`finally` 移除监听并断言已移除）
- [ ] 20 路并发后 PG 池检出回基线、Redis 池可取满（集成——`test_integration_api_gateway.py:605-624` 形态）

### AC-10: API 契约与向后兼容

**Given** `docs/api/openapi.yaml` 新增 `/system/dashboard`
**When** 运行契约测试
**Then** yaml 通过 OpenAPI 3.1 校验；path 的 `security` 为 `OAuth2: []`，200 引用 `HealthDashboardResponse`，401 与 403 引用 `DomainErrorResponse`；yaml 与 `create_app().openapi()` 的结构对账零差异（对账域 = 方法集 + `200` 响应 schema 的字段名集合——递归解 `$ref`、可空 `anyOf`（取非 null 分支）与 `array.items` 后，对所有含 `properties` 的 object 节点逐层比较键集合（跳过 `additionalProperties` 字典与枚举 `$ref`）；响应码集合（运行时只声明 200 与 422）与 `security` 方案名**不入对账域**（7-2 口径 `tests/contracts/test_api_contract_rest_api.py:166-167`——401/403 引用 `DomainErrorResponse` 与 `OAuth2` 由 yaml 侧断言）；`operationId` 不入对账——仓内路由一律不显式声明 `operation_id`，运行时 operationId 是路由函数名，7-2 的对账域口径）；验收取得的真实响应实例通过该 schema 的 jsonschema 校验
**And** 既有系统端点零变化：`/api/v1/system/health` 与 `/api/v1/system/metrics` 的响应不变，`/api/v1/system` 下的既有路径集合只多出 `dashboard`

**验证标准/Validation Criteria:**
- [ ] yaml 合法性、安全声明、响应引用、`operationId` 的存在性与 camelCase 形态（契约测试）
- [ ] yaml 与运行时结构对账（契约测试）
- [ ] 真实响应实例的 jsonschema 校验（验收）
- [ ] 既有两端点行为不变（验收）
- [ ] 7-2 的 `test_api_contract_rest_api.py` 零改动全绿

### AC-11: 架构与接线

**Given** 本 Story 交付的六边形四层代码
**When** 运行架构验证测试
**Then** 四层落点成立——领域值对象、三个基础端口与分位数纯函数在 domain；DTO 族、应用端口、聚合服务与用例在 application；滑动窗口、账本仓储、记录器、探测适配器在 infrastructure；路由、响应模型、CLI 命令与控制器在 interfaces；注册与装配在组合根与 `create_app()`
**And** interfaces 层新增文件零 infrastructure/composition_root import；domain 新增文件零第三方依赖，且全文（含 docstring 与注释）不出现 `sqlalchemy`、`from src.infrastructure`、`import src.infrastructure` 字样；新增模块之间模块级 import 无环
**And** 查询面零事件、零副作用：仪表盘服务、用例、路由与控制器不依赖事件发布，不调用任何写方法；`configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 零 diff；存量 Gauge 不被仪表盘代写

**验证标准/Validation Criteria:**
- [ ] 分层守护（AST：新增 interfaces 文件 import 白名单；domain 新增文件第三方 import 零命中；domain 新增文件全文子串零命中；新路由端点挂认证依赖的三写法；服务与用例两模块零 `AgentCheckpointPort` 名字引用与零 `"agent_checkpoint"` 端口解析）（架构测试）
- [ ] 端口 SSOT：七个新注册端口（六个新增，加 `dead_letter_queue` 为既有 Protocol 首次注册）与另三个既有端口的方法扩展（`agent_repository`、`outbox_repo`、`exception_metrics`）的注册、版本、生命周期、owner、interface 与 resolve 可达（契约测试）
- [ ] 链路接线断言清单逐项由归属测试承载（见 Task 0 的清单表）
- [ ] 零事件：四个模块 AST 零 `EventPublisher`/`publish`/`subscribe`（验收 + 架构测试）；`_FROZEN_EVENT_COUNT` 与事件通道映射的既有守护零变化（全量回归）
- [ ] 零副作用：服务与用例模块 AST 零写方法调用（按属性名精确匹配 `record`/`save`/`publish`/`enqueue`/`delete`/`set`/`set_nx`/`set_with_ttl`/`hset`——`set_attribute` 不在列）（验收 + 架构测试）
- [ ] 新增模块判环 + 判环器自检（架构测试）

### AC-12: 事件积压与异常计数

**Given** 系统正在运行（事件发件箱、死信队列与异常计数都是真实数据源）
**When** 构建仪表盘
**Then** `events` 段给出：`outbox.counts_by_status`（发件箱各状态行数——`pending`/`published`/`failed`/`archived` 中实际出现者；UI 取值用 `.get(key, 0)`）、`outbox.oldest_pending_age_seconds`（最老待发布行的年龄；无待发布行时 null）、`dead_letters_pending`（待处理死信数）、`exceptions.total`、`exceptions.server_errors`（服务端错误码集合内的异常之和——5xx 口径；集合由组合根自统一异常处理器的 HTTP 映射派生后注入，见 DC-25；非领域的未预期 500 异常与 400/422 校验异常同归 `UNCODED`，不计入 `server_errors`）与 `exceptions.by_code`（进程启动以来经 `exception_metrics` 记录的异常，按领域异常码聚合；无异常码的归入 `UNCODED`；计数源是 REST 入口链的统一异常处理器与网关，含 401/403/404/429 等客户端拒绝类——后台与 Agent 执行链的异常不在其中，`total` 会被扫描与限流流量主导，判读以 `server_errors` 为准）
**And** 三个子源各自容错：任一子源失败只把该子源字段置 null、令 `events.degraded=true` 并把该子源的异常码写入 `error_code`（多个子源失败取第一个）；三个子源全部失败才 `available=false`。发件箱子源的两个读方法任一失败即视该子源失败（`outbox` 整体置 null；第一个读失败即短路，不再执行第二个读）
**And** 三个子源顺序执行（发件箱两读依次 `await`、再读死信、最后同步读异常计数）；三个 PG 读各自走独立短只读会话、不并入请求事务（共享请求 session 时一次 SQL 级错误会连坐其余读，并令会话中间件的 `commit()` 把 200 变 500——事实 33）；发件箱子源第一个读失败即短路；两个 PostgreSQL 子源读共享同一截止时刻（`section_timeout_seconds`——挂起型故障下按子源降级、异常计数子源不占预算，见 AC-1 与 DC-26）
**And** 系统状态推导增两条规则：`dead_letters_pending > 0` → `degraded`（死信需人工处置——处置入口归事件消费基建专项，OD-6）；`oldest_pending_age_seconds` 超过 `DashboardPolicy.outbox_stale_seconds`（缺省 300 秒——发件箱轮询间隔 1 秒的三百倍，发布链路停滞的保守判据）→ `degraded`。只看 `pending`：`failed` 是轮询器下一轮即恢复重试或归档的瞬态，`archived` 是重试耗尽的终态（按 91-2 语义保留、经 `requeue` 显式重放）——两者展示计数但不设降级规则（DC-16）
**And** 读面一律经端口：发件箱经 `OutboxRepository.count_by_status()` 与 `oldest_pending_at()`（PG 实现已有前者、本 Story 上升到端口并补 `InMemoryOutboxRepository`），死信经 `DeadLetterQueue.count_pending()`（为该 Protocol 首次注册端口 `dead_letter_queue`），异常经 `ExceptionMetricsPort.collect_as_dict()`
**And** 死信表首次入迁移链（文档审查 Round 1 新增；用户裁定 2026-12-08 纳入本 Story 执行）：`dead_letter_queue` 的 ORM 模型此前挂在独立 `Base` 上，既不在 alembic 元数据里也不在迁移链中（事实 28）——本 Story 把模型迁入共享模型包并新增迁移 `020_dead_letter_queue.py`（建表、`event_id` 索引、状态 CHECK），原模块 re-export 使既有 import 零改动（DC-22）

**验证标准/Validation Criteria:**
- [ ] 写入 N 条真实待发布事件后，`outbox.counts_by_status["pending"]` 相对增量不少于 N 且最老待发布年龄非负（验收）
- [ ] 入队一条真实死信后经 HTTP：`events.dead_letters_pending` 相对增量不少于 1，且本场景条目经 `get_by_status` 可定位（验收——其他 worker 的集成测试可能并发入队）。「死信待处理 → degraded」规则由规则表单测承载——共享库里其他场景遗留的死信或超期待发布行会让状态在入队前已是 degraded，端到端的状态翻转断言没有判别力，验收不构造
- [ ] 经真实 `exception_metrics.record_exception("StorageError", "EXCEPTION_103")` 记录 N 次后，`exceptions.by_code["EXCEPTION_103"]` 与 `server_errors` 的相对增量恰为 N；再以 4xx 码（`EXCEPTION_204`）记录 M 次 → `by_code` 增量 M 而 `server_errors` 不变（验收——进程内计数器，同 worker 串行）
- [ ] 积压超期规则：注入时钟使最老待发布年龄超过阈值 → `degraded`（单测——验收不构造：需要回填 `created_at`）
- [ ] 子源容错：三个子源各注入一种失败（单测）；三子源串行——替身在方法执行期间置「进行中」标志，并发调用即红（单测）
- [ ] 端口扩展的契约同步：`OutboxRepository`（`count_by_status`/`oldest_pending_at`，v1.0.0 → v1.1.0）、`DeadLetterQueue`（`count_pending`；新注册 `dead_letter_queue`）、`ExceptionMetricsPort`（`collect_as_dict`，v1.0.0 → v1.1.0）（契约测试）
- [ ] `InMemoryDeadLetterQueue` 以 async 签名实现 `count_pending`——`test_protocol_is_runtime_checkable` 的 `isinstance` 断言保持绿（回归）；显式继承 Protocol 的两个实现（内存发件箱、异常适配器）的新读方法各有行为断言（未实现的 Protocol 方法体是 `...`，静默返回 None，`hasattr` 测不出）
- [ ] 三个 PG 读面在注入了 `session_factory` 时始终经它走独立只读会话——不并入请求事务；无工厂时回退请求 session（集成：以**手写哨兵**预置请求 session 后断言其零调用——集成测试不引用替身库；连接被拒与 SQL 级错误两种失败形态下 HTTP 仍 200；无工厂回退分支由存量用例零改动承载）
- [ ] 共享表断言口径：集成侧对发件箱与死信的增量断言取「不少于」并以本场景的事件 ID 定位条目（并行回归下其他 worker 会并发写入或清理——精确增量会偶红）；死信验收的清理登记先于入队（收尾按 `event_id` 定向取条目后经 `mark_action_taken` 置为 processed，无行可标时零行即返回）（代码审查 Round 1）
- [ ] 迁移 `020` 在 head 链上：测试库中 `dead_letter_queue` 表存在、`event_id` 索引与状态 CHECK 到位（集成——口径同 `019`）

---

## 🏗️ SDD+TDD 融合开发

> ⚠️ **关键约束：** 每个 Task 必须独立完成完整的 TDD 循环（红→绿→重构），禁止将测试编写与代码实现分离到不同 Task。

### SDD 规范定义（Task 0 — 必选前置）

> **执行顺序：** Task 0 必须在所有实现 Task 之前完成。SDD 规范是后续 TDD 测试的输入来源。

> **代码锚约定（代码审查 Round 5 起）：** 本节及 Dev Notes 里新写的代码锚一律写「文件 + 符号名」（方法名、`register_port(name="…")` 段、schema 名）——行号锚只对写下的那个版本成立，本 Story 自身插行已令 12 个行号锚过期；既有未漂移的行号锚暂不回填。

#### 领域事件 Schema (Domain Events)
- [ ] 本 Story **不新增领域事件**（纯查询聚合面——6-7 至 6-10「双向皆无」先例族的第五连）：`src/domain/events/` 零变化；`configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 零 diff；事件计数与事件契约的既有守护零变化
- [ ] epics 的「指标通过 OpenTelemetry Trace 输出」由 span 承载（AC-6），不经事件总线；事件消费基建的锚位（`deferred-work.md:170`）不因本 Story 触发
- [ ] 事件定义使用标准库（既有口径不变）；本 Story 不触碰事件文件，无需校验

#### 数据模型 (Data Models)

**领域值对象**（`src/domain/value_objects/`，标准库 frozen dataclass，零第三方依赖；查询对象按项目约定定义在端口文件）：

| 值对象 | 模块 | 字段 | 不变量（违例抛 `EntityValidationError`，EXCEPTION_242） |
|--------|------|------|--------------------------------------------------------|
| `HealthStatus` | `health_status.py` | `HEALTHY="healthy"`/`DEGRADED="degraded"`/`UNHEALTHY="unhealthy"`（`str, Enum`；组件与 Agent 条目运行时只取 `healthy`/`unhealthy`——响应 schema 的 `enum` 仍是三值，如实注记） | — |
| `ComponentSpec` | `component_health.py` | `name`、`critical: bool` | `name` 非空小写标识符 |
| `COMPONENTS` | 同上 | 六个 `ComponentSpec` 的元组（组件清单单一真源） | 固定顺序 `(postgresql, redis, qdrant, minio, neo4j, rabbitmq)`；`postgresql`/`redis`/`rabbitmq` 为关键，`qdrant`/`minio`/`neo4j` 非关键；名唯一 |
| `ComponentProbeResult` | 同上 | `name`、`critical`、`status`、`latency_ms: float \| None`、`detail: str \| None` | `latency_ms` 非负；`healthy` 时 `latency_ms` 非 None 且 `detail` 为 None |
| `LatencyWindow` | `latency.py` | `window_seconds: int`、`max_samples: int` | 两者为正 |
| `LatencySnapshot` | 同上 | `operation`、`sample_count`、`p50_ms`/`p95_ms`/`p99_ms`/`max_ms: float \| None`、`window_seconds` | `sample_count` 非负；为 0 时四个分位数为 None，大于 0 时均非 None |
| `TokenUsageRecord` | `token_usage.py` | `consumption: TokenConsumption`（**复用既有值对象** `token_consumption.py`——非负与合计不变量由其守护，不重复定义 tokens 三元组）、`model`（非空）、`route_type`（`local`/`cloud`）、`call_kind`（`generate`/`structured_generate`）、`latency_ms`（非负 int——该次 LLM 调用的端到端耗时）、`cost_cny`（非负 float——按调用时单价计算，写入后不随价目变更改写）、`occurred_at`（带时区 datetime——入账时刻） | `model` 非空、`route_type` 与 `call_kind` 取值域、`latency_ms`/`cost_cny` 非负、`occurred_at` 带时区 |
| `TokenUsageQuery` | `src/domain/ports/token_usage_ledger.py`（查询对象按项目约定定义在端口文件——`DocumentQuery`/`AuditSearchCriteria` 同款） | `start`、`end`（带时区）、`model: str \| None`、`route_type: str \| None` | 带时区；`start > end` 违例抛 `EntityValidationError`（242——`__post_init__` 不变量口径，`IsolationSwitchLogQuery` 先例同款）；`start == end` 是合法空窗 |
| `TokenUsageBucket` | `token_usage.py` | `hour_start`（带时区）、`model`、`route_type`、`calls`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`cost_cny` | 计数非负；`total_tokens == prompt_tokens + completion_tokens`；`hour_start` 带时区 |
| `TokenUsageTotals` | 同上 | `calls`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`cost_cny` | 同上 |
| `TokenUsageSummary` | 同上 | `buckets: tuple[TokenUsageBucket, ...]`、`totals: TokenUsageTotals` | `totals` 等于 `buckets` 逐列合计（`totals` 是**全查询窗口**的合计——月初第一天含上月经细，仪表盘的 `month` 不得直取它；`cost_cny` 用 `math.isclose(abs_tol=1e-9)`——求和以 `Decimal` 进行、最后一步转 float 一次） |

**领域纯函数**：`percentile(values: Sequence[float], q: float) -> float`（`src/domain/services/latency_percentiles.py`）——nearest-rank：升序排序后取第 `ceil(q × n)` 个（下标 `ceil(q × n) − 1`）；`values` 为空或 `q` 不在闭集 {0.5, 0.95, 0.99} 抛 `EntityValidationError`（242）。分位点取闭集是为避开任意 `q` 的浮点误差面（`0.07 × 100` 的浮点积略大于 7，`ceil` 会多进一位）；闭集内全部 `(q, n)`（n ≤ 2048）的位次与整数精确算术一致（单测全量枚举）。自写而不取现成：标准库 `statistics.quantiles` 的切点定义（exclusive/inclusive）不是 nearest-rank，numpy 在领域层禁入。

**应用层读侧 DTO**（`src/application/ports/health_dashboard.py`，frozen dataclass——6-8 高管视图同层同风格）。六个数据段 DTO 的公共不变量：`available=False` 必须 `degraded=True`（违例抛 242）；`degraded=False` 时 `error_code` 为 None（不可用或降级的段必须带异常码——`events` 段允许 `available=True`、`degraded=True` 且 `error_code` 非 None）。**时间与标识类型纪律（显式区别于 6-8 的 `str`）**：所有时间戳字段在 DTO 与 Pydantic 响应模型中一律声明为 UTC 带时区 `datetime`（不预先 `.isoformat()` 转 `str`），由 Pydantic 2 `model_dump(mode="json")` 与 FastAPI 统一序列化为以 `T` 连接、以 `Z` 结尾的 ISO 8601 字符串（`now.isoformat()` 会产出 `+00:00`，与 AC-8 的 `Z` 结尾断言冲突）：

| DTO | 字段 | 不变量 |
|-----|------|--------|
| `AgentHealth` | `agent_id: str`（`str(agent.agent_id)`）、`name: str`、`role: str`（`agent.role.value`）、`status: str`（`agent.status.value`）、`health: HealthStatus`、`failure_reason: str`（空串表示无）、`updated_at: datetime`（UTC 带时区）、`overall_score`/`hallucination_score`/`context_relevance`/`confidence_accuracy: float \| None` | `agent_id` 非空；`updated_at` 带时区 |
| `AgentsSection` | `items`、`active_sessions`、`failed_count`、`max_sessions`、`available`、`degraded`、`error_code: str \| None` | 计数非负；`max_sessions` 为正整数 |
| `ComponentsSection` | `items: tuple[ComponentProbeResult, ...]`、`available`、`degraded`、`error_code` | 哨兵恒为 `available=True`、`degraded=False`（探测失败已转化为条目结果）；`items` 长度随注入的 `probes`——不设 `len == 6` 守卫（全量装配为 6 个，服务级手工装配允许 `probes=()` 产出空元组） |
| `LatencyStat` | `operation`、`sample_count`、`p50_ms`/`p95_ms`/`p99_ms`/`max_ms`、`window_seconds`、`target_p95_ms`、`within_target: bool \| None` | `within_target` 为 None 当且仅当 `p95_ms` 为 None 或 `sample_count < MIN_SAMPLES_FOR_TARGET`（常量住本端口模块——DTO 不能 import services；聚合服务按同一常量施加样本下限——策略不设该旋钮，代码审查 Round 1 订正） |
| `LatencySection` | `items: tuple[LatencyStat, ...]`、`available`、`degraded`、`error_code` | — |
| `TokenTrendPoint` | `hour_start: datetime`（UTC 带时区）、`calls: int`、`total_tokens: int` | 非负；`hour_start` 带时区 |
| `ModelTokenUsage` | `model`、`route_type`、`calls`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`cost_cny` | 非负 |
| `TokenUsageSection` | `today`/`month: TokenUsageTotals`、`trend: tuple[TokenTrendPoint, ...]`、`by_model: tuple[ModelTokenUsage, ...]`（本月窗口）、`today_start`/`month_start`/`trend_start: datetime`（UTC 带时区）、`available: bool`、`degraded: bool`、`error_code: str \| None` | 三个窗口起点均带时区 |
| `CacheSection` | `hit_rate`、`hits`、`misses`、`estimated_tokens_saved`、`available`、`degraded`、`error_code` | `hit_rate` 在 `[0, 1]` |
| `OutboxBacklog` | `counts_by_status: dict[str, int]`（只含实际出现的状态键）、`oldest_pending_age_seconds: float \| None` | 计数非负；年龄非负（服务以 `max(0.0, …)` 钳位） |
| `ExceptionCounts` | `total: int`、`server_errors: int`、`by_code: dict[str, int]`（键为领域异常码；无码异常归 `UNCODED`） | 非负；`total` 等于 `by_code` 之和；`0 <= server_errors <= total`（逐码求和的语义在聚合服务，DTO 不持有码集；集合的派生见 DC-25） |
| `EventsSection` | `outbox: OutboxBacklog \| None`、`dead_letters_pending: int \| None`、`exceptions: ExceptionCounts \| None`、`available`、`degraded`、`error_code: str \| None` | 计数非负 |
| `HealthDashboard` | `generated_at: datetime`（UTC 带时区）、`status: HealthStatus`、`build_degraded: bool`（六段 `degraded` 的逻辑或）、`components`、`agents`、`latency`、`tokens`、`cache`、`events` | `generated_at` 带时区；`status == healthy` 时六段皆 `degraded=False` 且 `build_degraded=False` |

**降级载荷口径**（6-8「键恒在」纪律——`src/application/ports/executive_view.py:44-46`）：非 `events` 段整体降级时键恒在、数据取空态——`components` 随装配的探测集输出条目、不降级（全量装配下恒含六个条目，手工装配取 `probes=()` 时为空元组）；`agents` 降级时 `items=()`、`active_sessions=0`、`failed_count=0`；`latency` 降级时 `items=()`；`tokens` 降级时 `today`/`month` 为零合计、`trend` 为 24 个零桶、`by_model=()`、三个窗口起点照常给出；`cache` 降级时 `hit_rate=0.0`、`hits=0`、`misses=0`、`estimated_tokens_saved=0`——哨兵键 `available=false` 是唯一判读依据，空态数值不得被当作真实计数。响应模型中可空的只有：`events` 段的 `outbox`/`dead_letters_pending`/`exceptions` 三字段、`error_code`、`detail`、`latency_ms`、四个分位数、`within_target`、四个评估分数、`oldest_pending_age_seconds`；其余字段非空

**聚合策略**：`DashboardPolicy`（`src/application/services/health_dashboard_service.py`，frozen dataclass，缺省值即规格，不读环境变量）——`probe_timeout_seconds=DEFAULT_PROBE_TIMEOUT_SECONDS`（`=2.0`；默认超时 `DEFAULT_PROBE_TIMEOUT_SECONDS = 2.0` 与内层比例 `PROBE_INNER_TIMEOUT_RATIO = 0.8` 定义在 `src/domain/ports/component_probe.py`，Task 4B 的探测工厂与 Task 6B 的 `DashboardPolicy` 同源引用，消除 Task 4 对 Task 6 的前向依赖）、`section_timeout_seconds=DEFAULT_PROBE_TIMEOUT_SECONDS`（数据段读取的预算——与探测预算同源；预算耗尽该段按不可用降级、`error_code` 为 `UNCODED:TimeoutError`，见 DC-26——代码审查 Round 1 新增）、`token_trend_hours=24`（须为正整数——`trend` 的槽数与起点由它派生，见 DC-21）、`max_agents=200`、`agent_scan_limit=LIST_ALL_MAX_LIMIT`（=1000——枚举的安全上限；允许域上界取端口常量 `LIST_ALL_MAX_LIMIT`，端口缺省 / 仓储守界 / 策略缺省与上界守卫同引，越界在构造期抛 242——代码审查 Round 5；超过时不保证展示的是全局最新的 200 个）、`max_agent_sessions=10`（architecture.md §1.4 MVP 并发 Agent 会话；须为正——为 0 时 `active_sessions >= 0` 恒降级）、`retrieval_p95_target_ms=800.0`（architecture.md §1.4 MVP 检索延迟 P95）、`outbox_stale_seconds=300.0`（发件箱轮询间隔 1 秒的三百倍——最老待发布行超过该年龄判发布链路停滞）；达标判定的样本下限 `MIN_SAMPLES_FOR_TARGET`（=20）是端口模块常量——聚合服务与 DTO 守卫同读它，策略不设该旋钮（nearest-rank 的 P95 在样本数不足 20 时恒等于最大值——不足以判定超标）。**构造期守卫**（代码审查 Round 1 新增，违例抛 242）：四个计数字段为正整数（bool 排除），三个预算/阈值字段为正的有限实数（`int` / `float`，bool 排除——字符串、None、复数与 `Decimal` 一并拒绝，代码审查 Round 2），`retrieval_p95_target_ms` 为非负有限实数——在装配期即败，非法取值不会到首次请求才静默产出「六组件全 timeout」「趋势为空」或恒降级。「今日/本月」与小时截断的日界时区固定为 UTC（不设参数——DC-10）；延迟窗口 `LatencyWindow(600, 2048)` 归延迟度量实现的工厂。

- [ ] 模型定义位于 `src/domain/value_objects/`（领域值对象）与 `src/application/ports/health_dashboard.py`（读侧 DTO），领域层零第三方依赖
- [ ] ORM 模型 `TokenUsageLogModel`（`src/infrastructure/storage/postgresql/models/token_usage.py`，`Base` 取自 `models/outbox.py`，`models/__init__.py` 导出）：表 `token_usage_log`，**一次 LLM 调用一行**——`usage_id`（UUID 主键）、`occurred_at`（`DateTime(timezone=True)`，非空）、`model`（`String(128)`，非空）、`route_type`（`String(16)`，非空）、`call_kind`（`String(32)`，非空）、`prompt_tokens`/`completion_tokens`/`total_tokens`/`latency_ms`（`BigInteger`，非空）、`cost_cny`（`Numeric(18, 6)`，非空）；索引 `ix_token_usage_log_occurred_at`（窗口聚合的访问路径）；具名 CHECK 约束（`ck_<表>_<列>_<规则>`——`src/infrastructure/storage/postgresql/models/error_case.py` 的命名惯例）：四个整数列非负、`total_tokens = prompt_tokens + completion_tokens`、`cost_cny >= 0`、`length(model) > 0`、`route_type IN ('local', 'cloud')`、`call_kind IN ('generate', 'structured_generate')`。索引与 CHECK 以 ORM 模型声明为准（`__table_args__`），迁移与模型同源——验收环境的建表兜底是 `create_all`，只认模型声明。本表是系统级账本，不带 `tenant_id`（OD-3）
- [ ] 迁移 `019_token_usage_log.py`（`revision = "019"`、`down_revision = "018"`；只增 migration，downgrade 对称删表）
- [ ] Pydantic 响应模型（`src/interfaces/api/health_dashboard.py`，R4 响应格式化）：与 DTO 逐字段对应的 `…Response` 模型族 15 个（名单见 API 契约节），顶层 `HealthDashboardResponse`；JSON 字段名与 DTO 字段名逐一相同（snake_case），`None` 序列化为 `null`；`latency`/`cache`/`events.exceptions` 相关字段的 `description` 标注「本进程」
- [ ] 死信模型迁入共享模型包（文档审查 Round 1 新增；用户裁定 2026-12-08 纳入本 Story 执行）：`DeadLetterQueueModel` 从 `postgres_dead_letter_queue.py` 的独立 `Base` 迁至 `src/infrastructure/storage/postgresql/models/dead_letter_queue.py`（共享 `Base`，`models/__init__.py` 导出），原模块 re-export `DeadLetterQueueModel`（既有 import 零改动）；补具名 CHECK `ck_dead_letter_queue_status_values`（`status IN ('pending', 'processed', 'error')`），`event_id` 索引随模型的 `index=True`
- [ ] 迁移 `020_dead_letter_queue.py`（`revision = "020"`、`down_revision = "019"`；建表 + `event_id` 索引 + 状态 CHECK；downgrade 对称删表）——存量死信表从未入迁移链，全新部署与验收环境都没有这张表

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
| `token_usage_ledger`（新增） | v1.0.0 | `TokenUsageLedgerPort`（`src/domain/ports/token_usage_ledger.py`） | `PostgreSQLTokenUsageLedger`（`src/infrastructure/storage/postgresql/repository/token_usage_ledger_repository.py`；工厂 `build_token_usage_ledger`，`src/infrastructure/config/token_usage.py`） | SINGLETON | monitoring-team | 逐次 LLM 调用的用量与成本明细账本（L2 持久化；仪表盘三个窗口经一次 SQL 聚合派生） |
| `llm_usage_recorder`（新增） | v1.0.0 | `LLMUsageRecorder`（具体类，接口绑定自身类型——`sparse_search_service` 先例） | 同模块 `src/infrastructure/monitoring/llm_usage_recorder.py`；工厂 `build_llm_usage_recorder`（`src/infrastructure/config/token_usage.py`） | SINGLETON | monitoring-team | LLM 响应用量 → 成本计算 → Prometheus 计数器 + 账本（进程内转发在前、IO 在后） |
| `component_health_probes`（新增） | v1.0.0 | `tuple`（内置类型——`PortSpec.interface` 的类型标注是 `Type`，泛型别名不入参；元素契约是 `ComponentProbePort`） | 工厂 `build_component_probes`（`src/infrastructure/config/health_dashboard.py`；`PortSpec.module = "src.infrastructure.monitoring.component_probes"`）返回六个探测适配器（`src/infrastructure/monitoring/component_probes.py`——连接管理器包装、RabbitMQ 短连接、MinIO HTTP 健康端点三类） | SINGLETON | platform | 六个基础设施组件的探测适配器元组（顺序与 `COMPONENTS` 一致） |
| `health_dashboard_service`（新增） | v1.0.0 | `HealthDashboardPort`（`src/application/ports/health_dashboard.py`） | `HealthDashboardService`（`src/application/services/health_dashboard_service.py`） | SINGLETON | platform | 六段编排（含 `events` 段三子源——顺序执行）、段级容错、状态推导、span 发射 |
| `health_dashboard_use_case`（新增） | v1.0.0 | `GetHealthDashboardUseCase`（具体类） | `src/application/use_cases/get_health_dashboard.py` | SINGLETON | platform | REST 与 CLI 的统一消费入口 |
| `agent_repository`（既有，`composition_root.py` 的 `register_port(name="agent_repository")` 段） | v1.0.0 → v1.1.0（追加方法，兼容变更；`compatibility=("v1.0.0",)`） | `AgentRepository`（追加 `list_all`） | `RedisAgentRepository`（追加 `list_all`） | SCOPED（不变） | platform（不变） | Agent 枚举（`SCAN count=1000`；排序、截断与计数归聚合服务） |
| `outbox_repo`（既有，`composition_root.py` 的 `register_port(name="outbox_repo")` 段） | v1.0.0 → v1.1.0（追加两个读方法，兼容变更；`compatibility=("v1.0.0",)`） | `OutboxRepository`（`src/domain/ports/outbox.py`，追加 `count_by_status` 与 `oldest_pending_at`） | `PostgreSQLOutboxRepository`（`count_by_status` 已在 `outbox_repository.py` 的同名方法，补 `oldest_pending_at` 与两方法「工厂优先独立会话、无工厂回退请求 session」的分支）；`InMemoryOutboxRepository`（`inmemory_outbox.py`）同步补两方法 | SINGLETON（不变） | messaging-team（不变） | `events` 段的发件箱读源 |
| `dead_letter_queue`（**新注册**——为既有 Protocol 首次注册） | v1.0.0 | `DeadLetterQueue`（`src/domain/ports/dead_letter_queue.py`，追加 `count_pending`） | `PostgresDeadLetterQueue`（`src/infrastructure/messaging/outbox/postgres_dead_letter_queue.py` 的构造器；`count_pending` 已在同名方法——构造器补可选 `session_factory`——有工厂时该方法走独立只读会话、无工厂时回退请求 session）；`InMemoryDeadLetterQueue` 同步补 `count_pending`（async 签名）；ORM 模型迁入共享模型包并新增迁移 `020`（原模块 re-export） | SINGLETON | messaging-team | `events` 段的死信读源（写侧仍由消费基建专项接线） |
| `exception_metrics`（既有，`register_port(name="exception_metrics")` 段） | v1.0.0 → v1.1.0（追加读方法，兼容变更；`compatibility=("v1.0.0",)`） | `ExceptionMetricsPort`（`src/application/ports/exception_metrics_port.py`，追加 `collect_as_dict`） | `ExceptionMetricsAdapter`（委托——实现类 `ExceptionMetricsImpl.collect_as_dict` 已在 `:73-80`） | SINGLETON（不变） | monitoring-team（不变） | `events` 段的异常计数读源 |
| `hybrid_search_service`（既有，`register_port(name="hybrid_search_service")` 段） | 不变（接口不变，工厂增注 `latency_metrics`） | `HybridSearchService` | 同类，构造器追加可选依赖 | SCOPED（不变） | search-team（不变） | 检索打点接线位 |
| `layered_retrieval_service`（既有，`register_port(name="layered_retrieval_service")` 段） | 不变 | `LayeredRetrievalPort` | `LayeredRetrievalService`，构造器追加可选依赖 | SCOPED（不变） | search-team（不变） | 检索打点接线位 |
| `llm_client`（既有，`register_port(name="llm_client")` 段，v1.1.0） | 不变（接口不变） | `LLMClientPort` | `LitellmLLMClient`，构造器追加可选依赖 `usage_recorder` | SINGLETON（不变） | foundation-team（不变） | 用量捕获接线位 |
| `metrics`（既有，`register_port(name="metrics")` 段） | 不变 | `MetricsPort` | — | SINGLETON | — | 记录器转发 `record_token_usage`/`record_cost` |
| `cost_calculator`（既有，`register_port(name="cost_calculator")` 段） | 不变 | `CostCalculator` | — | SINGLETON | — | 记录器的成本计算 |
| `cache_metrics`（既有，`register_port(name="cache_metrics")` 段） | 不变 | `CacheMetricsPort` | — | SINGLETON | — | 仪表盘 `cache` 段的读源 |
| `snapshot_repository`（既有，`register_port(name="snapshot_repository")` 段） | 不变 | `SnapshotRepositoryProtocol` | — | SCOPED | — | Agent 评估快照的只读通道 |
| `agent_tracing`（既有，`register_port(name="agent_tracing")` 段） | 不变（接口不变；`SpanNames`/`SpanAttributeKeys` 增键） | `AgentTracingPort` | `PhoenixTracer` | SINGLETON | — | span 发射通道 |
| 四个 `*_connection_manager`（既有，`:148-213`） | 不变 | `ConnectionManager` | `RedisManager`/`PostgreSQLManager`/`QdrantManager`/`Neo4jManager` | SINGLETON | — | 四个探测的探活执行者 |

**设计规则 R1–R4 的落点**：R1 领域层统一抽象基础端口——新增三个基础端口 `ComponentProbePort`、`LatencyMetricsPort`、`TokenUsageLedgerPort` 均定义在 `src/domain/ports/`（与 7-3 的 `RateLimiterPort`/`InjectionDetectorPort` 同口径；既有 `MetricsPort` 族位于 application/ports 属存量形态，迁层不在本 Story，登记 OD-13）；R2 具体应用端口组合基础端口——`HealthDashboardPort` 的实现以构造注入组合三个新基础端口与既有的 `AgentRepository`、`CacheMetricsPort`、`SnapshotRepositoryProtocol`、`AgentTracingPort`，以及 `events` 段的三个既有端口 `OutboxRepository`、`DeadLetterQueue`、`ExceptionMetricsPort`（只扩展读面，不新增同义端口；组合不继承：聚合服务只需要各端口的方法面，对外不暴露它们）；R3 基础设施层实现端口——滑动窗口度量、账本仓储、用量记录器、三类探测适配器（六个实例）各为实现类，后端可替换为同类技术的其他实现（账本可换存储、度量可换算法、探测可换探活方式）；R4 接口层适配——REST 路由把 DTO 转为响应模型并施加 admin 门，CLI 命令把 DTO 摊平为三格式输出，二者都不含策略与算法。**`@runtime_checkable` 要求**：本 Story 新增的四个 Protocol（`ComponentProbePort`、`LatencyMetricsPort`、`TokenUsageLedgerPort`、`HealthDashboardPort`）一律标注 `@runtime_checkable`，满足 Task 6E 接线内省锚的 `isinstance` 判定。

**`ComponentProbePort` 方法契约**

| 成员 | 语义 | 约束 |
|------|------|------|
| `component: ComponentSpec`（属性） | 被探测组件的身份与关键性 | 与 `COMPONENTS` 中的同名项相等 |
| `async def probe(self) -> ComponentProbeResult` | 执行一次探活并返回结果 | 三类适配器仅处理自身可识别的确定性失败形态——连接管理器返回 `False` → `UNHEALTHY(latency_ms=测得耗时, detail="check_failed")`；MinIO 非 2xx → `UNHEALTHY(latency_ms=测得耗时, detail="http_<状态码>")`；RabbitMQ 与 MinIO 的内层超时（`TimeoutError`/`httpx.TimeoutException`，预算取 `DEFAULT_PROBE_TIMEOUT_SECONDS * PROBE_INNER_TIMEOUT_RATIO`）→ `UNHEALTHY(latency_ms=None, detail="timeout")`；**其余连接/传输异常一律原样上抛**，由聚合服务统一转为 `UNHEALTHY(latency_ms=测得耗时, detail=type(exc).__name__)`；`detail` 只写失败类别名，不含主机、端口、凭据 |

- 超时权威：`HealthDashboardService` 对每个 `probe()` 施加 `asyncio.wait_for(…, timeout=DashboardPolicy.probe_timeout_seconds)`；超时 → `UNHEALTHY` + `detail="timeout"`。默认探测预算 `DEFAULT_PROBE_TIMEOUT_SECONDS = 2.0` 与内层比例 `PROBE_INNER_TIMEOUT_RATIO = 0.8` 定义在 `src/domain/ports/component_probe.py`（供 Task 4B 工厂与 Task 6B `DashboardPolicy` 同源引用）；两个例外是 RabbitMQ 探测与 MinIO 探测——各自自带**严格小于**该预算的超时（`DEFAULT_PROBE_TIMEOUT_SECONDS × PROBE_INNER_TIMEOUT_RATIO`）并自行失败：aio-pika 的 `timeout` 与 httpx 的请求超时都以 `asyncio.wait_for` 语义生效，与外层预算相等时外层必先触发、内层「自行失败」不可达；取 0.8 倍使超时先于外层取消发生，避免建连阶段被外部取消；两个探测把自身的超时映射为 `UNHEALTHY(latency_ms=None, detail="timeout")`；`RabbitMQComponentProbe.probe()` 以 `asyncio.wait_for(self._connect(…, timeout=内层预算), timeout=内层预算)` 双层施加——单测注入忽略 `timeout` 的挂起连接函数时，直接对 `probe()` 包外层 `wait_for(…, timeout=外层预算)`，断言其正常返回 `detail == "timeout"` 而非抛 `TimeoutError`（「外层未触发」的可观测形态，并收口 `connection.ready()` 的悬空面）。知悉注记：aio-pika 的 `connection.ready()` 在其 `wait_for` 之外——服务端接受 TCP 后停滞握手的形态下，取消不保证关闭已建连接（aio-pika 既有形态，登记不修）
- 适配器三类：`ConnectionManagerComponentProbe`（包装四个连接管理器的 `health_check()`）、`RabbitMQComponentProbe`（以 `aio_pika.connect` 建独立短连接后立即关闭——不复用发布器的长连接；连接函数可注入，缺省 `aio_pika.connect`，供单测注入挂起形态）、`MinioHttpHealthProbe`（DC-19——路径 `/minio/health/cluster`；构造参数暴露 `transport: httpx.AsyncBaseTransport | None = None`（统一注入点——单测传 `httpx.MockTransport`，在 handler 内经 `request.extensions["timeout"]` 校验 0.8 倍请求超时），缺省每次 `probe()` 新建 `httpx.AsyncClient` 并在 `async with` 内用毕即关——SINGLETON 探测实例没有生命周期钩子，不得在工厂期持有长连接；URL 方案随 `secure` 取 `http`/`https`，`verify` 取系统 CA——部署面 MinIO 为单节点明文 HTTP，`.env.example:104` `MINIO_SECURE=false`）

**`LatencyMetricsPort` 方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `def record(self, operation: str, duration_seconds: float) -> None` | 同步记录一次耗时样本 | `duration_seconds` 非负、`operation` 非空（违例抛 242）；线程安全；窗口与样本上限由实现的构造参数 `LatencyWindow` 决定；同时观测到 Prometheus 直方图 `sisys_operation_duration_seconds{operation}`（桶取 `Histogram.DEFAULT_BUCKETS`——含末位 `INF` 的 15 元组）；度量组件自身故障不得影响主链——实现内部吞掉存储类异常并记警告日志（入参校验置 `try` 之外，非法入参仍抛 242 不被吞） |
| `def snapshot(self, operation: str) -> LatencySnapshot` | 返回窗口内的分位数快照 | 只统计 `now − window_seconds` 之内的样本；分位数经领域纯函数 `percentile` 计算（毫秒） |

- 操作名常量住端口模块（`LatencyOperations.HYBRID_RETRIEVAL = "retrieval.hybrid"`、`LAYERED_RETRIEVAL = "retrieval.layered"`）——检索服务（写入方）与聚合服务（读取方）共用同一真源
- 进程级单例：直方图注册到 Prometheus 默认 REGISTRY，重复构造抛 Duplicated timeseries——`build_latency_metrics` 以模块级实例缓存（`build_metrics_port` 同款，`src/infrastructure/config/metrics.py:62-115`）；需要独立实例的单测向构造器传入私有 `CollectorRegistry()`；构造签名钉死为 `SlidingWindowLatencyMetrics(window: LatencyWindow, *, registry: CollectorRegistry | None = None, clock: Callable[[], float] = time.monotonic)`

**`TokenUsageLedgerPort` 方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def record(self, record: TokenUsageRecord) -> None` | 追加一行逐次调用明细 | 纯 `INSERT`（无 Upsert、无热桶竞争）；PG 故障包装 `StorageError`（EXCEPTION_103，`cause` 链保留——捕获集合是 `(SQLAlchemyError, OSError)`：asyncpg 建连阶段被拒会裸穿为 `ConnectionRefusedError` 而非 `OperationalError`（先例 `src/infrastructure/storage/postgresql/repository/isolation_switch_log_repository.py` 捕 `(SQLAlchemyError, OSError)` 的两处先例）；`brand_template` 仓储包装的是子域专属的 495，不是通用 103）。**会话策略——始终经注入的 `session_factory` 走独立短事务**（`session_context`），不并入请求事务：用量在 LLM 调用返回时已实际发生，不得随请求成败回滚。这是与 `brand_template_repository` 双模式先例的刻意差异；`session_factory` 是构造器的必填参数（组合根恒注入），无「无工厂」回退分支 |
| `async def query(self, query: TokenUsageQuery) -> TokenUsageSummary` | 对 `[start, end)` 内的明细做 SQL 聚合，返回小时桶与合计 | 半开区间；`start > end` 抛 `EntityValidationError`（242），`start == end` 返回零桶；单条聚合查询——`GROUP BY` 小时截断（`date_trunc('hour', occurred_at AT TIME ZONE 'UTC')`）× `model` × `route_type`，`calls = COUNT(*)`、tokens 与成本为 `SUM`；合计由仓储对桶逐列求和得出（`TokenUsageSummary` 的合计不变量由构造守卫）；`date_trunc` 的结果是 `timestamp without time zone`——仓储对读回的 `hour_start` 做 `.replace(tzinfo=UTC)` 后再构造值对象（否则触发带时区守卫 242）；成本列以 `Decimal` 求和、最后一步转 float 一次；无数据时 `buckets=()`、`totals` 全 0；结果按 `hour_start` 升序（同小时内实现按 `model`/`route_type` 稳定排序——属实现细节、不构成契约，消费方不得依赖；代码审查 Round 5 收回原「字典序」承诺）；会话策略同 `record`；访问路径走 `ix_token_usage_log_occurred_at` |

**`OutboxRepository` 追加的读方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def count_by_status(self) -> dict[str, int]` | 发件箱各状态的行数 | 只读；PG 实现既有（`PostgreSQLOutboxRepository.count_by_status`，本 Story 上升到端口）；**`session_factory` 优先**：注入了工厂（组合根恒注入）时**始终**经 `session_context(self._session_factory)` 走独立短只读会话、忽略上下文中的请求 session——不并入请求事务（理由见表下注记）；未注入工厂（存量无参构造的测试——`tests/unit/infrastructure/messaging/test_postgresql_outbox_repository.py:28`、`tests/integration/test_integration_outbox_termination.py:117`，后者依赖请求 session 读到未提交行）时回退请求 session——与 `save()` 的优先级相反，存量用例零改动；PG 故障包装 `StorageError`（捕获 `(SQLAlchemyError, OSError)`——口径同账本条目）；`InMemoryOutboxRepository` 同步实现 |
| `async def oldest_pending_at(self) -> datetime \| None` | 最老待发布行的 `created_at`；无待发布行返回 None | 只读；单条 `SELECT MIN(created_at) … WHERE status = 'pending'`（只看 `pending` 的理由见 DC-16）；**只返回时间戳，不算年龄**——年龄由聚合服务以其单时间锚（`clock`）派生，与 `generated_at` 同锚，并以 `max(0.0, …)` 钳位（最老待发布行晚于锚的形态——并发插入或时钟偏斜——不得抛 242）；会话与异常包装同上 |

- 读面不并入请求事务的理由：HTTP 路径下若复用请求 session，任一读的 SQL 级错误（如迁移未应用时的表缺失）会中止共享事务——连坐其余读，并令 `SessionMiddleware` 收尾的 `commit()` 把本应 200 的响应变成 500（`src/interfaces/api/middleware/session.py:69-75` 无捕获）。三个读因此各自走独立短只读会话（与 `token_usage_ledger.query` 同款）；纯连接被拒形态下中间件的 `commit()` 不抛（无连接、无语句——实测），但 SQL 级错误形态不能依赖这一点

**`DeadLetterQueue` 追加的读方法契约**：`async def count_pending(self) -> int`——`status = 'pending'` 的死信条数；PG 实现既有（`PostgresDeadLetterQueue.count_pending`），构造器追加可选 `session_factory`，**仅该方法**在注入了工厂时始终经它走独立短只读会话（组合根注册的实例恒注入工厂；无工厂时回退请求 session——存量无参构造用例零改动，`tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py` 的 `dlq` 夹具（无参构造）与 `test_count_pending_returns_count`（回退请求 session）；`enqueue`/`dequeue` 等既有方法仍取请求 session——它们的消费基建归专项）；`InMemoryDeadLetterQueue` 以 async 签名实现（`return len(self)`——Protocol 全部方法都是 async，同步方法会让 `await dq.count_pending()` 抛 `TypeError`，而 `isinstance` 判定只查方法存在性）；PG 故障包装 `StorageError`（捕获 `(SQLAlchemyError, OSError)`——口径同账本条目）。

**`ExceptionMetricsPort` 追加的读方法契约**：`def collect_as_dict(self) -> dict[str, int]`——进程启动以来按「异常类型」或「异常类型:异常码」为键的累计计数（实现类 `exception_metrics_impl.py:73-80` 既有，适配器补委托）；同步方法；不重置计数、不加时间窗口（窗口化的错误率归可观测性专项）。聚合服务把键拆成异常码（无码归 `UNCODED`）并求和为 `total`；`server_errors` 是其中属于 `server_error_codes` 集合的码之和——该集合由组合根派生后注入聚合服务（DC-25：HTTP 映射表住 interfaces 层，application 不得 import——`.importlinter:45-51` 层序）——计数源只有 REST 入口链的统一异常处理器与网关（`src/interfaces/api/exception_handlers.py` 里网关与处理器两处的 `record_exception(...)` 调用点、`src/interfaces/api/middleware/api_gateway.py:404`），`total` 会被 401/429 这类客户端拒绝主导。

**`HealthDashboardPort` 方法契约**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def build_dashboard(self) -> HealthDashboard` | 构建一次六段聚合快照 | 永不因数据源失败抛出（段级容错：失败段 `available=False`；`events` 段按子源容错——单子源失败只置 `degraded` 并带 `error_code`；`events` 段三子源顺序执行）；`asyncio.CancelledError` 原样上抛（`gather(return_exceptions=True)` 会把子任务的 `CancelledError` 当失败结果收进列表——返回后须扫描结果，遇 `CancelledError` 立即 `raise`；段级 `except` 只捕获 `Exception`）；查询面零副作用——不写业务存储、不发布事件、不代写 Gauge；单次构建对 PostgreSQL 的业务查询有上界：账本聚合 1 次 + 发件箱 2 次 + 死信 1 次；数据段读取受 `DashboardPolicy.section_timeout_seconds` 约束（代码审查 Round 1 新增，DC-26）——预算耗尽按不可用降级（`UNCODED:TimeoutError`），组件段不设段预算（逐探测已有超时权威）、`events` 段的 PostgreSQL 子源读共享同一截止时刻、异常计数子源不占预算；快照在「探测预算与段预算的较大者」加汇总开销内返回 |

**`AgentRepository.list_all` 方法契约**：`async def list_all(self, *, limit: int = 1000) -> list[Agent]`——Redis `scan_iter(match=build_key("agent", "*"), count=1000)` 后以 pipeline 逐键 `hget` 并重建实体；`limit` 是返回的有效 Agent 数上限（取 `1..LIST_ALL_MAX_LIMIT` 的整数、`bool` 排除，越界抛 242——上界是端口模块常量 `LIST_ALL_MAX_LIMIT`（单一真源）：端口缺省、仓储守界与 `DashboardPolicy.agent_scan_limit` 的缺省及上界守卫同引；代码审查 Round 5 订正，原写「单一真源是策略、仓储只守界」而策略并无上界守卫）；单条损坏（JSON 或字段不可解析，或 `name` / `description` / `failure_reason` 类型漂移，或时间戳无时区——代码审查 Round 3 / Round 4）跳过并记警告（日志只含 `agent_id` 与异常类名）；`hget` 返回 None 视为键已过期，静默跳过、不计损坏（Redis 惰性删除，SCAN 可返回已逻辑过期的键）；Redis 故障包装 `StorageError`；返回顺序不约定——排序、200 截断与计数都在聚合服务内完成（计数在截断之前对全部枚举结果求和）。

**`LLMUsageRecorder` 方法契约**：`async def record(self, response: LLMResponse, config: LLMConfig, *, call_kind: str, duration_seconds: float) -> None`——`call_kind` 取 `generate`/`structured_generate`（由客户端的调用路径给出），构造签名 `LLMUsageRecorder(*, ledger: TokenUsageLedgerPort, metrics: MetricsPort, cost_calculator: CostCalculator, cloud_models: frozenset[str], clock: Callable[[], datetime] | None = None)`；`duration_seconds` 为该次调用的端到端耗时（重试块整体，含退避——客户端以 `time.perf_counter` 围绕 `AsyncRetrying` 块测得），入账 `latency_ms = max(0, round(duration_seconds * 1000))`；`response.usage` 缺失、或 `prompt_tokens`/`completion_tokens` 任一缺失或非整数（`bool` 排除）时直接返回（不入账、不告警——解析器已滤除 None 值，缺失形态是键不存在）；模型名取请求侧 `config.model`（DC-24），路由类型 = 该模型名命中 `UDMRConfig.from_env().cloud_configs` 的模型名集合 → `cloud`，否则 `local`（不以 `UDMR_ENABLED` 主开关门控——与默认客户端和价目表同口径）；入参 `config` 是 `_merge_config` 合并后的生效配置；成本 = `CostCalculator.calculate(TokenConsumption(prompt, completion), route_type, model)`（按调用时单价；未知模型回退路由缺省价，不抛异常）；调用顺序为 `metrics.record_token_usage` → `metrics.record_cost` → 账本 `record`；自身任何异常由调用方（LLM 客户端）捕获并记警告——记录器内部不吞异常（单一捕获点在客户端，便于断言）。

#### 领域异常契约 (Domain Exception Contract)

> **原则**：异常是领域契约的一部分。本 Story 新增/修改的领域异常必须在 Task 0 中完成设计，禁止在实现 Task 中临时定义。
> **适用范围：** 本清单仅针对定义在 `src/domain/exceptions/` 下、继承自 `DomainError`（别名 `BaseException`）的**领域异常**。
> **不在本清单范围：** FastAPI/Pydantic 框架原生异常、第三方 SDK 原始异常（由 `ErrorMapper` 映射）。
> **禁止 `raise ValueError`：** 所有验证失败均使用领域异常体系。
> 完整检查清单与全量异常分类详见 [`sisys-uni-exception-design.md §3.12`](../../../docs/architecture/sisys-uni-exception-design.md#312-异常注册检查清单)。

- [ ] 归属模块与基类 — **本 Story 不新增异常类**（「不新增同义异常」纪律——现有类的语义足以覆盖全部失败形态）：

| 场景 | 异常（既有） | code | HTTP | 抛出位置与 `context` |
|------|--------------|------|------|----------------------|
| 值对象不变量违例（负耗时、负 tokens、空操作名、`limit` 越界、naive 时间戳、账本窗口 `start > end`、空样本求分位数、闭集外的分位点） | `EntityValidationError` | EXCEPTION_242 | 400 | 值对象 `__post_init__` 与 `percentile` |
| 账本 PG 读写失败、Agent 枚举的 Redis 故障、发件箱与死信读面的 PG 故障 | `StorageError`（`system_exceptions.py:31`） | EXCEPTION_103 | 500 | 仓储实现包装（捕获 `(SQLAlchemyError, OSError)`，`cause` 链保留——否则断链时裸穿的 `ConnectionRefusedError` 会落 `UNCODED:ConnectionRefusedError`）；聚合服务捕获后只把异常码写入该段 `error_code` |
| 路由级 admin 门 | `PermissionDeniedError`（`business_exceptions.py:38`） | EXCEPTION_204 | 403 | 路由函数体内 |
| 网关认证失败 | `AuthenticationError`（`business_exceptions.py:45`） | EXCEPTION_205 | 401 | 网关共享认证依赖 |
| 网关角色路由拒绝 | `PermissionDeniedError` | EXCEPTION_204 | 403 | 网关服务，`context.stage="role_routing"` |

- [ ] 唯一编码分配 — 零新增编码；`_code_ranges.py`、`src/domain/exceptions/__init__.py`、`EXCEPTION_HTTP_MAP` 零改动（既有 6 类映射不变）
- [ ] 构造器参数设计 — 仓储包装 `StorageError` 时保留 `cause`；聚合服务不把原始异常消息写入响应（`error_code` 口径见 DC-18）
- [ ] 消息安全性审查 — 响应体与 span 属性不含连接串、口令、内部堆栈；探测 `detail` 只含失败类别名（`timeout`、异常类名、`check_failed` 或 `http_<状态码>`）；Prometheus 指标端点的授权不对称见 DC-8
- [ ] 编码注册 — 不适用（零新增类）
- [ ] 导出完整性 — 不适用
- [ ] 测试覆盖 — 既有门禁保持全绿：`poetry run pytest tests/unit/domain/exceptions/ -v`、`poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`
- [ ] BDD 验收场景 — 异常路径纳入 Edge Cases（401、403、数据源不可达的段降级）

#### API 契约 (API Contract)
- [ ] 遵循 OpenAPI 标准的 API 契约定义位于 `docs/api/openapi.yaml`
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_health_dashboard.py`——只做 yaml 与进程内可构造响应的断言，不依赖真实服务：yaml 合法性（`openapi_spec_validator.validate`）、path 的方法集与 `operationId`、`security` 声明、响应引用、yaml 与 `create_app().openapi()` 的结构对账（在本契约文件内照写 7-2 `_structure_diffs` 的形态并自行扩展响应 schema 字段对账——7-2 的对账域只有方法集/参数/查询枚举/请求体，不含响应 schema，且其函数是私有的、只解顶层 `$ref`/`allOf`/`anyOf` 包装、不递归深入 `properties` 与 `array.items`（`:210-225`）；不改其文件；对账域显式排除响应码集合与 `security` 方案名（7-2 口径），递归须穿透 `anyOf` 与 `array.items`）、错误体实例对 `DomainErrorResponse` 的 jsonschema 校验）
- [ ] API 版本管理正确（`/api/v1/system/dashboard`）
- [ ] 新增 path `/system/dashboard`（tag `system`，块首 `# Story 7-4: …` 注释分隔——7-2 写法，`openapi.yaml:1515-1517`）：`operationId: getSystemDashboard`、`summary: 健康度仪表盘`、`security: - OAuth2: []`；200 引用新增的 `components.schemas.HealthDashboardResponse`；401 与 403 **内联 response 对象**并在 `content.application/json.schema` 下引用既有 `DomainErrorResponse`（`openapi.yaml` 的同名 schema）——**禁止**使用 `$ref: '#/components/responses/...'`（7-3 的 `tests/contracts/test_api_contract_api_gateway.py:135-140` 的 `test_component_responses_not_attached_per_operation` 强制全文件零操作级组件响应引用，且 `components.responses` 本就没有 401 组件）；`components.schemas` 新增响应模型族 15 个 schema：`HealthDashboardResponse`、`ComponentsSectionResponse`、`ComponentProbeResultResponse`、`AgentsSectionResponse`、`AgentHealthResponse`、`LatencySectionResponse`、`LatencyStatResponse`、`TokenUsageSectionResponse`、`TokenUsageTotalsResponse`、`TokenTrendPointResponse`、`ModelTokenUsageResponse`、`CacheSectionResponse`、`EventsSectionResponse`、`OutboxBacklogResponse`、`ExceptionCountsResponse`（两个领域值对象各映射一个 schema；不含运行时为 `str, Enum` 字段自动生成的具名枚举组件——Pydantic 对枚举字段生成 `$defs` 组件并以 `$ref` 引用，yaml 按 7-2 惯例内联 `enum`，对账只比 `properties` 键、不受影响），按 Story 分段注释；可空字段一律写 OpenAPI 3.1 形态——`type: [<类型>, "null"]` 或 `anyOf: [{type: <类型>}, {type: "null"}]`（对象引用可空写 `anyOf: [{$ref: …}, {type: "null"}]`），**不用** `nullable: true`（OpenAPI 3.0 关键字，`Draft202012Validator` 会忽略它——验收用 `null` 实例校验必红；7-2 的 `nullable: true` 是存量形态，`openapi.yaml` 里的既有示例等，不在本 Story 清理）；`latency`/`cache`/`events.exceptions` 相关字段的 `description` 标注「本进程」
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

> 本 Story 的落点：值对象、三个基础端口与分位数纯函数在 **domain**；DTO 族与 `HealthDashboardPort`、聚合服务、用例、两个检索服务的打点改动在 **application**（检索服务只 import domain 端口 `LatencyMetricsPort`，`test_arch_hybrid_search.py:203` 的「仅导入 domain + application」守护不受影响）；滑动窗口度量、账本仓储、用量记录器、探测适配器与各自工厂在 **infrastructure**；发件箱、死信与异常计数三个读面是对既有端口的方法扩展（`src/domain/ports/outbox.py`、`src/domain/ports/dead_letter_queue.py`、`src/application/ports/exception_metrics_port.py` 各追加读方法，实现在既有类上补齐）；REST 路由、响应模型、CLI 命令与控制器在 **interfaces**；端口注册、工厂参数与既有六处注册的增注（三处工厂注入 `latency_metrics`/`llm_usage_recorder`、三处版本升注 `agent_repository`/`outbox_repo`/`exception_metrics`）在**组合根**，路由挂载在 `create_app()`。五条落点纪律：①interfaces 层不 import 任何 infrastructure 模块与组合根（`.importlinter:78-84`，类型注解与 `TYPE_CHECKING` 导入都算）；②domain 新增文件的全文（含 docstring 与注释）不得出现 `sqlalchemy`、`import src.infrastructure`、`from src.infrastructure` 字样（`tests/unit/architecture/test_sqlalchemy_architecture.py:15-41` 对 `src/domain/**/*.py` 做不区分大小写的全文子串扫描——docstring 里写「SQLAlchemy 仓储实现」即红）；③探测适配器只 import 各被探测组件的 SDK 与配置的原始值（`aio_pika`、`httpx`），不 import 其他 Web 框架层对象；④服务与用例两模块不得引用名字 `AgentCheckpointPort`、不得解析端口名 `"agent_checkpoint"`（只读通道纪律，AC-3——从同模块按名导入 `CheckpointWithEvaluation` 与 `EVALUATION_SESSION_PREFIX` 是允许且必需的）；⑤CLI 控制器不得把 DTO 实例直接交给格式化器（`default=str` 会把嵌套 dataclass 降维成 repr 字符串，DC-23）。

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
| Token 账本不可达时令牌段降级而仪表盘仍可用 | Edge | AC-1、AC-4 | 先取 admin 令牌，再把 `POSTGRES_PORT` 指向未监听端口并重建应用：200、`tokens.available == false`、`tokens.degraded == true`、`status == "unhealthy"`（PostgreSQL 是关键组件）；`events` 段同降级——`available == true`、`degraded == true`、`outbox` 与 `dead_letters_pending` 为 null、`exceptions` 非 null |
| Agent 状态存储不可达时 Agent 段降级 | Edge | AC-1、AC-3 | `REDIS_PORT` 指向未监听端口并清缓存后**服务级直调**用例：`agents.available == false`、`agents.degraded == true`、`redis` 组件 `unhealthy`——该形态下网关的限流存储不可用，HTTP 面必被 503 挡住（7-3 AC-7），故不走 HTTP |
| 无检索样本时延迟段为空态 | Edge | AC-1、AC-5 | 服务级：以真实的空窗口度量实例手工装配聚合服务 → `latency.items[*].sample_count == 0`、四个分位数与 `within_target` 均为 null |
| 仪表盘探测全部基础设施组件 | Happy Path | AC-2 | `components.items` 的组件名集合 == {postgresql, redis, qdrant, minio, neo4j, rabbitmq}，健康环境下六项皆 `healthy`、`latency_ms >= 0`、`critical` 取值与 `COMPONENTS` 一致；前置对 Neo4j/MinIO/Qdrant/RabbitMQ 做 TCP 探活，任一不可达 `pytest.skip` |
| Neo4j 不可达时该组件判不健康 | Edge | AC-2 | `NEO4J_BOLT_PORT` 指向未监听端口并重建应用后经 HTTP：`neo4j` 为 `unhealthy`、`detail == "check_failed"`、200；不断言 `status == "degraded"` 的翻转（共享库基线下无判别力——见场景推演留痕） |
| RabbitMQ 不可达时系统状态为不健康 | Edge | AC-2 | `RABBITMQ_PORT` 指向未监听端口并重建应用后经 HTTP：`rabbitmq` 为 `unhealthy`、`status == "unhealthy"`、200（探测超时未到即连接被拒，响应仍在性能预算内） |
| 仪表盘显示各 Agent 健康度 | Happy Path | AC-3 | 经真实 `agent_repository.save(agent, ttl=3600)` 写入 `running` 与 `failed`（带失败原因）两个 Agent → 两者 `status`/`health`/`failure_reason` 逐字段相等；按精确键名登记清理 |
| 仪表盘统计活跃会话数与并发上限 | Happy Path | AC-3 | 写入 `running` 与 `waiting` 两个 Agent → `active_sessions` 等于响应 `items` 中状态为 `running` 或 `waiting` 的条目数、`failed_count` 等于 `failed` 条目数（**内部一致性断言**——并行场景可能在同一 Redis 写入其他 Agent，不做跨场景相对计数；前提是有效 Agent 不超过 200 个，超过时退化为「不少于」）、`max_sessions == 10` |
| 仪表盘展示 Agent 最近一次评估分数 | Happy Path | AC-3 | 经真实 `agent_checkpoint.record(agent_id=str(…), evaluation_result=EvaluationResult(四分数取非默认值), predicted=0.x)` 写入一条评估 → 该 Agent 的四个分数逐值相等；无评估的 Agent 四值为 null |
| 仪表盘统计今日与本月 Token 消耗与成本 | Happy Path | AC-4 | 经真实账本写入 3 条记录（本场景唯一的模型名，两条 `cloud` 一条 `local`，成本取二进制可精确表示的值）→ `by_model` 中该模型两个路由类型条目的 `calls`/`prompt_tokens`/`completion_tokens`/`total_tokens`/`cost_cny` 逐值等于写入量；`month` 各列等于响应 `by_model` 全部条目的逐列之和（同一次聚合的内部一致性）；`today` 各列不大于 `month` 对应列；按唯一模型名精确清理 |
| 仪表盘展示最近二十四小时 Token 消耗趋势 | Happy Path | AC-4 | 写入落在当前小时桶的记录后，`trend` 恰 24 个桶、按小时升序、末桶为响应 `generated_at` 所在小时、首桶起点等于当前小时起点减 23 小时、当前小时桶 `total_tokens` 相对增量不少于写入量 |
| LLM 响应的真实用量自动入账 | Happy Path | AC-4 | 先取一次基线（同步预热 PG 连接池——入账有 1 秒等待上限，冷池首连在慢 CI 上可能超时丢写），再经真实 `llm_client` 发起一次最短生成（`max_tokens` 取小值）→ 以生效配置 `cfg.model`（DC-24，非响应回显名）定位 `by_model` 条目，`calls` 相对增量不少于 1；LLM 端点不可达时 `pytest.skip`（`llm` marker） |
| 执行一次真实检索调用后检索延迟样本递增 | Happy Path | AC-5 | 经真实 `layered_retrieval_service.search_top_down(query_text=…, target_level="L3", collection=…)` 发起一次检索（钉死 L3 入口——`L4` 入口先调 embedding，embedding 返回 HTTP 错误时在进入 `HybridSearchService` 之前就抛 `LayeredRetrievalError`，`retrieval.hybrid` 的增量会是 0；不以结果形态为前置——稀疏通道吞异常返回空、Graph 通道不依赖 collection，调用通常以空列表成功结束；成功与异常出口都计样本）→ `retrieval.layered` 的 `sample_count` 恰递增 1、`retrieval.hybrid` 至少递增 1（分层检索内部可多次调用混合检索）；embedding 服务不可达时 `pytest.skip`（`qdrant` marker；Qdrant 门控先例 `tests/acceptance/test_acceptance_hybrid_search.py:126-136`，embedding 的 TCP 探活按 `tests/acceptance/conftest.py:36` 的 `probe_llm_endpoint_reachable` 同构自建，但**不得照搬空串返回 True**——`EMBEDDING_API_URL` 缺省为空串（`src/infrastructure/config/embedding.py:38`），自建探活须显式把空 URL 判为不可达并 `pytest.skip`） |
| 延迟统计反映样本分布 | Happy Path | AC-5 | 服务级：向手工装配的真实窗口实例记入已知样本 [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000] 毫秒 → `p50 == 500`、`p95 == 1000`、`p99 == 1000`、`max == 1000`（nearest-rank） |
| 检索延迟超出目标时系统状态为降级 | Edge | AC-5 | 服务级：向手工装配的真实窗口实例记入 20 个 900 毫秒样本使 `p95` 超目标 → `within_target == false`、`status == "degraded"`（手工装配：延迟窗口取新实例、发件箱与死信取空的内存实现、`probes` 取空元组——真实类，非替身；`probes` 为空则组件段为空，状态不会被「RabbitMQ 不可达 → 关键组件不健康」推成 `unhealthy`；判别力以 `within_target == false` 为主锚） |
| 仪表盘指标经 OpenTelemetry Trace 输出 | Happy Path | AC-6 | 全局 provider 由真实 `PhoenixTracer.initialize()` 注入 InMemory 导出器后经 HTTP 请求 → 根 span 恰 1 个、`health.probe` 恰 6 个、`health.section.*` 恰 6 个，对响应体中可用段的非 null 指标断言 `span.attributes[k]` 与响应字段逐值相等，对响应体为 null 的指标（如空窗口下 `retrieval.*.p95_ms`）与不可用段断言该键**不在** `span.attributes` 中；期望属性由测试侧按「不可用段整体不写入、null 指标不写入」独立构造（与规格同向，不与实现同构——代码审查 Round 1 订正；步骤名与场景表口径随「不可用段不写入」订正——代码审查 Round 3） |
| 追踪未启用时仪表盘构建不受影响 | Edge | AC-6 | 前置双复位使全局 provider 未 set → 先断言 `agent_tracing` 端口的 `create_span` 句柄为 None，再经 HTTP：200、六段齐全 |
| 未携带令牌请求仪表盘被网关拒绝 | Edge | AC-7 | 401 + `EXCEPTION_205` + `WWW-Authenticate`/`X-Error-Code`/`X-Request-ID`（`request_id` 等于错误体的同名字段） |
| 普通用户请求仪表盘被网关拒绝 | Edge | AC-7 | 真实登录的普通用户 → 403 + `EXCEPTION_204` + `context.stage == "role_routing"` |
| 命令行查看系统组件健康 | Happy Path | AC-8 | 进程内直调 `main_cli.main(["system", "health", "--format", "table"])` → 退出 0，输出含六个组件名与状态 |
| 命令行监控支持三种输出格式 | Happy Path | AC-8 | `system monitor` 的 `json`/`table`/`pretty` 各退出 0；`json` 可解析、含 `status` 且 `generated_at` 以 `T` 连接日期与时间、以 `Z` 结尾；`table` 与 `pretty` 含冻结摘要键（`status`、`unhealthy_components`、`today_total_tokens` 等——键表见 AC-8） |
| 命令行监控的预览与模拟模式 | Happy Path | AC-8 | `--dry-run --format json` 输出的 `port` 等于 `health_dashboard_use_case`、`--mock --format json` 输出含 `"mock": true`（零端口解析由单测的 stub 解析器计数承载） |
| 并发查看二十个仪表盘全部成功 | Happy Path | AC-9 | `asyncio.gather` 20 路并发请求 → 20 个 200，响应体均为合法快照 |
| 仪表盘响应符合 OpenAPI 契约 | Happy Path | AC-10 | 读取 `docs/api/openapi.yaml`，以 `jsonschema` 的 `Draft202012Validator` + `referencing`（以文档为根资源递归解全部 15 个 `$ref`）校验真实响应实例符合 `HealthDashboardResponse`（7-3 先例 `tests/contracts/test_api_contract_api_gateway.py:22-59`；该校验器默认不检 `format: date-time`——时间格式由场景「管理员查看健康度仪表盘」的 `fromisoformat` 断言承载） |
| 既有系统端点行为保持不变 | Happy Path | AC-10 | `/api/v1/system/health` 仍为 `{status: ok, version}` 且免认证；`/api/v1/system/metrics` 内网来源 200、非内网来源 403（沿用 7-3 验收的来源地址段） |
| 仪表盘模块不依赖事件发布 | 架构 | AC-11 | AST 扫描四个模块（服务、用例、路由、控制器）：零 `EventPublisher` import、零 `publish`/`subscribe` 调用 |
| 仪表盘查询只读不写存储 | 架构 | AC-11 | AST 扫描服务与用例模块：零写方法调用（按属性名精确匹配 `record`/`save`/`publish`/`enqueue`/`delete`/`set`/`set_nx`/`set_with_ttl`/`hset`——`set_attribute` 不在列） |
| 领域层零第三方依赖 | 架构 | AC-11 | 模板 AC-6 同款：AST 扫描本 Story 新增的 domain 文件，fastapi/pydantic/sqlalchemy/prometheus_client/opentelemetry/redis 等导入零命中 |
| 仪表盘展示事件发件箱积压 | Happy Path | AC-12 | 经真实 `outbox_repo.save` 写入 N 条待发布事件（验收步骤无请求 session——`save` 经其 `session_factory` 回退在独立会话提交；`ASGITransport` 不触发 lifespan，轮询器不在运行，行保持 pending）后：`events.outbox.counts_by_status["pending"]` 相对增量不少于 N、`oldest_pending_age_seconds` 非负；收尾按本场景的 `event_id` 精确删除 |
| 仪表盘展示死信待处理数 | Happy Path | AC-12 | 入队、定位与收尾三处都在 `async with session_context(resolve("session_factory")):` 内执行（`enqueue`/`get_by_status`/`mark_action_taken` 都取 `get_session()`，`session_context` 退出时自动提交；`session_factory` 端口已注册——`composition_root.py:230`；不要写成 `reset_session()`——它必须传 Token，免 Token 复位是 `clear_session()`）。入队后经 HTTP：`events.dead_letters_pending` 相对增量不少于 1；不断言系统状态的翻转（共享库下无判别力——见场景推演）；收尾以 `mark_action_taken` 置为 processed |
| 仪表盘展示进程启动以来的异常计数 | Happy Path | AC-12 | 经真实 `exception_metrics.record_exception("StorageError", "EXCEPTION_103")` 记录 N 次后，`exceptions.by_code["EXCEPTION_103"]` 与 `server_errors` 的相对增量恰为 N；再以 4xx 码（`EXCEPTION_204`）记录 M 次 → `by_code` 增量 M、`server_errors` 不变 |
| 源码完成清单逐项确认 | 收尾 | 全部 | 新增（Task 11） |
| 测试完成清单逐项确认 | 收尾 | 全部 | 新增（Task 11） |

> 场景计数口径：功能与架构场景 33 个 = AC-1 的 5 个 + AC-2 的 3 个 + AC-3 的 3 个 + AC-4 的 3 个 + AC-5 的 3 个 + AC-6 的 2 个 + AC-7 的 2 个 + AC-8 的 3 个 + AC-9 的 1 个 + AC-10 的 2 个 + AC-11 的 3 个 + AC-12 的 3 个；收尾 2 个。三个场景可被动态跳过（「LLM 响应的真实用量自动入账」「执行一次真实检索调用后检索延迟样本递增」——外部 LLM 与 embedding 服务；「仪表盘探测全部基础设施组件」——Neo4j/MinIO/Qdrant/RabbitMQ 任一不可达）——跳过条件是外部服务不可达，不是缺陷。
> 异常路径说明：本 Story 的端点是单例查询，无资源 ID——404 与 409 不适用；401、403 与数据源不可达（段降级）各有端到端场景。探测超时在验收中不可稳定构造（需挂起的真实组件），由单测承载并在 AC-2 注明。

**验收测试编写规范（R6：形式严格对齐 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 与 `.py`）**
- feature 文件：首行 `# language: zh-CN`；`功能: 健康度仪表盘`；三行「作为 / 我想要 / 以便」与 Story 描述逐字一致（模板 `:2-6`）；`背景:` 两步——`假如 基础服务可用`（PG + Redis 双探活——7-3 `_require_services` 形态，`tests/acceptance/test_acceptance_api_gateway.py:171-184`；步内同时执行迁移保障：复用模板 `ensure_alembic_migration` 的形态——子进程 `alembic upgrade head`、失败回退共享模型包的 `create_all`、再失败 `pytest.skip`，`tests/acceptance/test_acceptance_postgresql_relational_layer.py:151-203`——保证 `token_usage_log` 与 `dead_letter_queue` 在位；验收 conftest 不提供迁移保障、CI 交叉回归把目录随机排序，验收可能先于集成运行）、`并且 健康度仪表盘应用已装配完成`（模板 `:8-10` 的 Background 形态）；按 AC 分节，用 `# ====` 横幅注释加 `# AC-n: 标题`（模板 `:12-14`）；场景标题为中文短句、不带 AC 前缀；步骤文本为纯中文业务语言，无引号字面量、无参数化；步骤关键字取 `假如`/`当`/`那么`/`并且`
- 步骤绑定：只用 `@scenario("test_acceptance_health_dashboard.feature", "场景名")` 逐场景显式绑定（模板 `:212-218` 的多行字面量形态），测试函数体 `pass`；禁用 `scenarios()`——同文件两者并存会使每个场景被收集并执行两遍；加一条对账用例「feature 场景名集合 == `@scenario` 绑定集合」（7-3 `test_acceptance_api_gateway.py:1926-1937` 形态）。不使用未注册的 marker（`--strict-markers`）
- 步骤实现：模块 docstring 写明「真实服务声明 / 身份隔离 / 事件循环与清理 / Run with」（模板 `:1-18` 与 7-3 `:1-23` 的 docstring 形态）；路径与常量节、fixture 节、Background 节、按 AC 分节的步骤函数、文件尾 `Shared Fixtures` 节（模板 `:41-51`、`:105-107`、`:778-780`、`:849-851` 的节横幅形态）；步骤函数模块级平铺、按名注入 fixture；跨场景相同中文文本的步骤复用同一定义、禁止同文本重复注册（pytest-bdd 后定义静默覆盖前定义——35 场景约 140 步，同文本步骤只写一次）；跨步状态经 `context` fixture 持有（模板的 `outbox_repo` 同样是 fixture 持有对象、步骤按名注入——同构形态）；**所有 `@then` 写真实断言，禁止 `pass` 占位**（模板 AC-1~AC-5 的空步骤是其瑕疵，只取其形不取其瑕——7-3 同款口径）；新模块在步骤函数体内延迟 import（Task 0 的红形态是运行期 ImportError，不得因模块顶层 import 连坐收集）
- 事件循环：HTTP 级经文件级共享事件循环的 `run_until_complete()`（7-3 `:93-133` 的 `_shared_loop` 形态，照写最小必要子集，不改既有文件）；服务级 async 步骤同样在共享循环上 `run_until_complete()`（模板 `:279-286` 的 `event_loop.run_until_complete` 同构）；禁止 `@pytest.mark.asyncio`、禁止 `asyncio.run()` 承载已绑定共享循环的连接池、不定义 `scope=module` 的 `event_loop` fixture
- 清理：`context` 夹具同时请求 `monkeypatch` 与 `capsys`（存入 `ctx["_capsys_ref"]`——`_invoke_cli` 在 `finally` 经 `readouterr()` 取 stdout/stderr，7-1 先例 `:267-269`），teardown 顺序 = 登记的清理动作（逆序）→ `monkeypatch.undo()` → 在共享循环上依次关闭四个连接管理器（Redis、PostgreSQL 及其引擎、Qdrant、Neo4j——口径见测试隔离约束表「连接池」行）后双清 resolver 缓存（7-3 `:141-168` 的顺序形态）；CLI 三场景在 `context` 上标记「私有循环」——其 teardown 只双清缓存、不关池不 dispose（控制器经 `asyncio.run` 用的是已结束的私有循环；7-1 集成测试同款，`tests/integration/test_integration_unified_cli.py:37-43`）；**清理登记先于断言**；Redis 键按精确键名删除（本场景写入的 `sisys:agent:{agent_id}` 与评估快照键 `sisys:snapshot:agent-evaluation-{agent_id}`）、账本行按本场景唯一的模型名删除、发件箱行按本场景的 `event_id` 删除、死信条目经 `mark_action_taken` 置为 processed——禁止模式删除与全表删除；真实 LLM 场景留下的账本行不清理（与测试套件内其他真实 LLM 调用经同一生产路径留下的行同形态，每次运行一行——如实披露）
- 标记：文件名 `health_dashboard` 不触发验收 conftest 的自动服务标记（`tests/acceptance/conftest.py:110`、`:138`）——文件级 `pytestmark = [pytest.mark.database, pytest.mark.redis, pytest.mark.xdist_group("health-dashboard-acceptance")]`；需要外部服务的场景各自加挂——两个门控场景 `@pytest.mark.llm` 与 `@pytest.mark.qdrant`，「仪表盘探测全部基础设施组件」另挂 `@pytest.mark.neo4j`、`@pytest.mark.minio`、`@pytest.mark.qdrant`
- 身份与数据隔离：admin 令牌取「真实用户行 + 真实 `JWTService` 签发的 `roles=["admin"]` 令牌」（共享库无预置 admin 角色行——7-3 `:398-410` 的 `_admin_token` 先例）；用户名前缀 `dash_acc_{uuid8}`；Agent `name` 前缀、账本模型名 `acc-{uuid8}` 均带场景唯一标识——断言只针对本场景身份数据，共享环境下其他测试遗留的 Agent 与指标样本不做绝对计数（进程内计数器一律断言相对增量）
- 断链构造：`POSTGRES_PORT`/`NEO4J_BOLT_PORT`/`RABBITMQ_PORT`/`REDIS_PORT` 以 `monkeypatch.setenv` 指向 `socket.bind(("127.0.0.1", 0))` 取得的空闲端口，并同步把对应 `*_HOST` 设为 `"127.0.0.1"`（CI 容器的服务主机是 `host.docker.internal`——只改端口时连接可能超时而非被拒；7-3 先例同时设主机，`test_acceptance_api_gateway.py:1146-1147`；MinIO 探活按 `env.minio.endpoint` 拆主机与端口）；teardown 顺序「清理动作 → `monkeypatch.undo()` → 清缓存」保持不变——清理助手（`pg_connect()`/`_redis_client()`）读的是进程级单例缓存的 `get_test_env()`（`tests/environments.py:342-394`，Background 的服务探活已预热），不受断链影响；需要登录的场景先登录再断链，admin 令牌与限流键登记必须在断链之前完成——`get_test_env()` 是进程级单例缓存，只在首次计算时按 `os.environ` 同步端口类变量（`tests/environments.py:342-394`、`:631-680`）：缓存未预热或被 `reset_test_env()` 清除时，首次调用会把断链端口写回配置——Background 的服务探活已预热缓存，断链后不得调用 `reset_test_env()`；重建应用前双清 resolver 缓存
- 真实服务：全程不使用替身——应用经 `create_app()` 全量装配；span 观察用 OTel SDK 自带的 `InMemorySpanExporter`（真实导出器类——5-7 验收同款通道，`tests/acceptance/test_acceptance_phoenix_tracer.py:122-143`）；「干净窗口」场景以真实类手工装配（新 `CollectorRegistry()` + 新 `SlidingWindowLatencyMetrics`），不注入任何替身；服务级手工装配 11 必填依赖清单（场景 5/16/17 复用 `_make_clean_window_service`）：`probes`（场景 5/16 经 `resolve("component_health_probes")`，场景 17 取 `()`）、`latency`（新 `SlidingWindowLatencyMetrics(LatencyWindow(600, 2048), registry=CollectorRegistry())`）、`outbox_repository` 与 `dead_letter_queue`（场景 5/16 经 `resolve(...)`，场景 17 取真实 `InMemoryOutboxRepository()` 与 `InMemoryDeadLetterQueue()`）、`token_ledger`/`agent_repository`/`snapshot_repository`/`cache_metrics`/`exception_metrics`/`tracing` 六项均经 `resolve(...)` 取得、`server_error_codes` 经 `get_server_error_codes()` 取得
- OTel 全局状态：场景级 `TracerProvider + SimpleSpanProcessor + InMemorySpanExporter` 经真实 `PhoenixTracer(config, tracer_provider=…).initialize()`（initialize 履行全局 set——测试不直接调 `trace.set_tracer_provider`）；文件级 function-scope autouse 双复位 `PhoenixTracer.reset_for_testing()`（OTel 1.44.0 的 Once 闩锁下单复位不恢复 re-set 能力）
- 调用计数与计时类断言（PostgreSQL 业务查询计数、刷新延迟 P95）由集成测试承载；验收不含间谍
- 时间边界：Token 的今日/本月与趋势两个场景以响应的 `generated_at` 截断到小时为锚（「LLM 响应的真实用量自动入账」的 `calls` 相对增量同理——LLM 调用耗时数秒，更易跨越月界）；写入与断言之间若跨越整点或 UTC 日界/月界，断言会错位——距下一个整点不足 5 秒时先等待再取基线
- CLI 进程内直调：三个 CLI 场景统一走「直调前双清 → `SystemExit` 兜底捕获退出码 → 直调后再双清」的 `_invoke_cli` 形态（7-1 先例，`tests/acceptance/test_acceptance_unified_cli.py:253-270`）——控制器经 `asyncio.run` 另起私有循环，不得复用绑定共享循环的连接池单例；直调后双清防 SINGLETON 连接池跨循环残留，并以 `asyncio.set_event_loop(ctx["_loop"])` 复位共享循环（`asyncio.run` 结束后主线程没有当前事件循环、`get_event_loop()` 抛 `RuntimeError`——7-1 `tests/acceptance/test_acceptance_unified_cli.py:248` 同款复位）。双清会驱逐被应用工厂在装配期捕获的单例（如 `exception_metrics`，`src/entrypoints/api_app.py:118`）——CLI 场景之后的 HTTP 场景须在双清之后重新 `create_app()`（7-3 `_real_app` 每场景装配形态，`tests/acceptance/test_acceptance_api_gateway.py:192-196`），不得复用直调前构建的应用实例。清缓存辅助分两个：带关池的 `_clear_resolver_caches()`（关闭四个连接管理器后双清——7-3 `:120-133` 形态加 Qdrant/Neo4j，池绑定共享循环）只用于共享循环路径与 `_invoke_cli` **直调前**；直调后的双清与 CLI 场景的 teardown 一律用零 IO 的裸双清（仅 `clear_singleton()` + `clear_scoped()`——7-1 `:135-141` 形态；带关池版本会在已关闭的私有循环上报错；直调后的裸双清只驱逐缓存、不关闭控制器在已关闭私有循环上建出的连接池——无法在已关闭的循环上 `await close()`，依赖 GC/OS 回收，三个 CLI 场景的已知遗留，如实注记；同一场景多次直调时，每次直调前先 `readouterr()` 清空前序残留输出、各次 stdout 分别保存，不共用覆写键）

**BDD 步骤实现约束：**
- 步骤函数用文件级共享事件循环的 `run_until_complete()` 运行 async 测试
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- **Edge Cases 必须包含异常路径** — 401、403 与数据源不可达的段降级各有场景（账本不可达经 HTTP、Agent 存储不可达经服务级直调），响应体验证 `error.code` + `error.message` + `request_id`（本 Story 不新增资源端点：404 与 409 不适用，见场景表下注记）

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕
- [ ] Gherkin 验收测试已编写，运行确认失败（红阶段验证——新场景因行为未实现而红；不得因 ImportError 连坐）
- [ ] 规范文档通过人工评审或自动化校验
- [ ] **链路接线断言清单**已定义（Epic 4 回顾行动项 7.1-1）——逐项列出并在归属 Task 以测试锁定（Epic 4 回顾教训：「定义-登记完备但接线为零」是 dev 后审查的 P0 形态，每条接线必须有不经旁路的端到端证据）：

| 组件 | 接线断言 | 承载 |
|------|----------|------|
| `latency_metrics` | 组合根注册；`resolve()` 返回实现类实例；两个检索服务的工厂源码含 `latency_metrics` 解析（契约测试 `inspect.getsource` 锚）；**真实检索调用后 `retrieval.layered` 样本数 +1、`retrieval.hybrid` 至少 +1**（验收，不经旁路） | Task 1、Task 2 |
| `token_usage_ledger` | 注册；`resolve()` 产物实现端口；迁移 `019` 在 head 链上（集成：测试库中表存在、`occurred_at` 索引与约束在位；往返升级在一次性临时库上手工留痕） | Task 3 |
| `llm_usage_recorder` | `llm_client` 工厂把记录器注入 `LitellmLLMClient`（契约测试 getsource 锚 + 单测断言构造参数透传）；`generate`/`structured_generate` 解析后各调用一次记录器（单测）；记录器 → 真实账本 → 既有 `metrics` 计数器整链（集成） | Task 3 |
| `component_health_probes` | 注册；`resolve()` 返回 6 个探测，组件名与关键性同 `COMPONENTS` 逐一相等（契约测试）；六探测在真实服务上全部 `healthy`（集成——需六服务可达，动态跳过） | Task 4 |
| `agent_repository.list_all` | 注册版本 `v1.1.0` 且 `compatibility` 含 `v1.0.0`；`resolve()` 产物具备 `list_all`；真实 Redis 写入后可枚举（集成 + 验收） | Task 5 |
| `events` 段三个读面 | `outbox_repo` 版本 `v1.1.0` 且 `resolve()` 产物具备 `count_by_status`/`oldest_pending_at`；`dead_letter_queue` 注册可达、产物为 `PostgresDeadLetterQueue` 且具备 `count_pending`；`exception_metrics` 版本 `v1.1.0` 且 `collect_as_dict` 委托到实现；真实待发布事件、死信与异常计数经 HTTP 可见（验收，不经旁路）；三个读面「工厂优先独立只读会话、无工厂回退」（集成）；迁移 `020` 在 head 链上、死信表在测试库中存在（集成） | Task 5 |
| 评估快照只读通道 | 聚合服务持有 `snapshot_repository` 而非 `agent_checkpoint`（契约测试内省锚：私有依赖属性 isinstance）；真实 `record` 后可读出分数（验收） | Task 6 |
| `health_dashboard_service` / `health_dashboard_use_case` | 注册；`resolve()` 可达；服务的私有依赖属性 isinstance 对应端口或实现（`_exception_metrics` 对实现类 `ExceptionMetricsAdapter` 判定——该端口 Protocol 不是 `runtime_checkable`；`_server_error_codes` 是值而非端口——断言其含 `EXCEPTION_103` 与 `EXCEPTION_105`（后者走 `issubclass` 回退）、不含 `EXCEPTION_204` 与占位码；接线内省锚，属性名 = `_` + 构造参数名——本表钉死，防 dev 自创名） | Task 6 |
| REST 端点 | `create_app()` 路由表含 `GET /api/v1/system/dashboard`；`_PROTECTED_OPERATIONS` 同步；网关具名规则 11 + 缺省 1；admin 门双向对账；openapi 运行时对账零差异 | Task 7 |
| CLI 命令组 | `create_cli_app(...)` 的 `--help` 可见 `system`；两条命令 `--help` 退出 0；控制器 `PORT_NAME == "health_dashboard_use_case"`；消费对注册可达 | Task 8 |
| span 键注册 | `SpanNames.HEALTH_DASHBOARD` 等新增常量的字面值锁定；InMemory 导出器的 span 名与属性逐值断言（验收） | Task 5、Task 6 |
| Prometheus 输出 | `/api/v1/system/metrics` 文本含 `sisys_operation_duration_seconds_bucket`、`_count` 与 `sisys_token_prompt_total{model,route_type}` 的 label 组合（集成） | Task 2、Task 3 |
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

**变异实证纪律**（Epic 4 教训与 7-3 Round 1~5 实战口径）：变异体必须语法合法（用 `pass` 顶替被删语句，不靠删行造成语法错误而红）；「X 失败时不得 Y」类用例落码后必做变异；同族多通道的修复逐通道变异（检索打点两个服务、LLM 客户端两条路径、三类探测适配器的六个实例）；变异脚本须磁盘备份 + 自愈还原 + 结束校验（被工具超时杀掉时源文件不得残留变异）。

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
| **TDD 单元测试** | Token 用量值对象 | 负值 242、`start > end` 242、`start == end` 零桶、naive 时间戳拒绝、`call_kind`/`route_type` 取值域；`TokenUsageSummary` 合计一致性 | `tests/unit/domain/value_objects/test_token_usage.py` | Task 3 |
| **TDD 契约测试** | 端口契约 | 七个新注册端口与另三个既有端口方法扩展的注册、interface、版本、生命周期、元数据、resolve 可达、工厂依赖内省；`agent_repository`/`outbox_repo`/`exception_metrics` 的 v1.1.0 兼容判定；CLI 两条消费对 | `tests/contracts/test_port_contract_health_dashboard.py`、`tests/contracts/test_port_contract_agent_repository.py`（扩展）、`tests/contracts/test_port_contract_repositories.py`（扩展——`TestOutboxRepository.REQUIRED_METHODS` 增两读方法） | Task 0、Task 1~6、Task 8 |
| **TDD 单元测试** | 滑动窗口度量 | 记录与快照、窗口滑出、样本上限、时钟注入、线程安全、直方图有限边界锁（`DEFAULT_BUCKETS[:-1]` 对 semconv 14 边界）、度量自身故障隔离 | `tests/unit/infrastructure/monitoring/test_latency_metrics.py` | Task 1 |
| **TDD 单元测试** | 检索服务打点 | 成功与失败路径样本 +1、入参校验失败不记样本、异常透传、未注入端口零行为变化（存量用例零改动） | `tests/unit/application/test_hybrid_search_service.py`（扩展）、`tests/unit/application/services/test_layered_retrieval_service.py`（扩展） | Task 2 |
| **TDD 单元测试** | 账本仓储 | `INSERT` 与聚合查询语句的稳定子串、小时截断表达式、参数绑定、`hour_start` 读回补时区、`start == end` 零桶、异常包装 103、独立会话策略（预置请求 session 后断言其零调用） | `tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py` | Task 3 |
| **TDD 单元测试** | 用量记录器 | `usage` 键缺失直接返回、路由分类（集合不随主开关门控）、生效模型名取 `config.model`、成本计算入参、调用类型与耗时透传、`metrics` 先于账本的调用序列、异常上抛（不吞） | `tests/unit/infrastructure/monitoring/test_llm_usage_recorder.py` | Task 3 |
| **TDD 单元测试** | LLM 客户端用量捕获 | 两条路径各调用一次记录器且入参含各自的调用类型与测得的耗时；`structured_generate` 在 Schema 转换失败时仍调用一次；记录器异常被吞且返回值不变；记录器挂起时返回值不变且耗时有界（超时常量缩小注入）；`usage` 缺失不调用 | `tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py`（扩展） | Task 3 |
| **TDD 单元测试** | 探测适配器 | 连接管理器包装（True/False/异常）、RabbitMQ 独立连接与关闭、RabbitMQ 内层超时先于外层、MinIO 健康端点（200/503/连接异常/超时）、`detail` 不含口令 | `tests/unit/infrastructure/monitoring/test_component_probes.py` | Task 4 |
| **TDD 单元测试** | Agent 枚举 | 键匹配与实体重建、`SCAN count` 参数、`limit` 上界、损坏条目跳过、过期键跳过、Redis 故障包装 | `tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py`（扩展） | Task 5 |
| **TDD 单元测试** | `events` 段读面 | 发件箱 PG 实现的两个读方法与会话双分支（工厂优先 / 无工厂回退）、`InMemoryOutboxRepository` 两读方法、`PostgresDeadLetterQueue.count_pending` 的会话双分支、`InMemoryDeadLetterQueue.count_pending`（async 签名与返回值）、`ExceptionMetricsAdapter.collect_as_dict` 委托——行为断言而非 `hasattr`（`InMemoryOutboxRepository` 两读方法同样以返回值形态断言；`count_pending` 的会话双分支在 `test_outbox_backlog.py` 与 `test_postgres_dead_letter_queue.py` 两处等价用例并存——择一保留归测试整理专项，代码审查 Round 5 加注） | `tests/unit/infrastructure/messaging/test_outbox_backlog.py`、`tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py`（扩展）、`tests/unit/infrastructure/messaging/test_idempotency_retry.py`（回归——`isinstance` 断言保持绿）、`tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py`（扩展） | Task 5 |
| **TDD 单元测试** | DTO 族 | 构造与不变量 242（含段哨兵与顶层 `healthy` 守卫）、空态形态 | `tests/unit/application/ports/test_health_dashboard.py` | Task 6 |
| **TDD 单元测试** | 聚合服务 | `derive_system_health` 规则表全覆盖（Agent 两条、检索超目标、死信与积压超期、段降级、关键组件）；六段编排与探测并发、段级容错逐段、`events` 段三子源容错与串行、`CancelledError` 透传、超时权威、span 发射与 None 降级、UTC 窗口推导（本地时区非 UTC 下验证）、年龄的单时间锚派生、评估读取有界并发、截断前计数、只读（无写调用） | `tests/unit/application/services/test_health_dashboard_service.py` | Task 6 |
| **TDD 单元测试** | 查询用例 | 透传 | `tests/unit/application/use_cases/test_get_health_dashboard.py` | Task 6 |
| **TDD 单元测试** | REST 路由 | 隔离应用下 200 响应形态、admin 门 403、DTO → 响应模型映射、None → null | `tests/unit/interfaces/api/test_health_dashboard_routes.py` | Task 7 |
| **TDD 单元测试**（既有文件增量） | 认证矩阵、路由规则计数与追踪键字面锁 | `test_app.py` 增 `_PROTECTED_OPERATIONS` 一行；`test_gateway_route_policy.py` 规则总数 11 → 12；`test_tracing_decorator.py` 新增键的字面断言 | `tests/unit/interfaces/api/test_app.py`、`tests/unit/domain/services/test_gateway_route_policy.py`、`tests/unit/application/test_tracing_decorator.py` | Task 5、Task 7 |
| **TDD 单元测试** | CLI 命令与控制器 | `--help` 可达、三格式载荷（JSON 与 HTTP 解析后深度相等）、dry-run/mock 短路与零端口解析、`--format` 非法值退出码、`health` 表格列、摘要行字段 | `tests/unit/interfaces/cli/test_system_commands.py` | Task 8 |
| **TDD 验收测试** | Gherkin 场景 | 业务价值验收 | `test_acceptance_health_dashboard.feature` | Task 0 |
| **TDD 验收测试** | BDD 步骤实现 | 步骤函数实现 | `test_acceptance_health_dashboard.py` | Task 0 |
| **TDD 验收测试** | 收尾验收场景 | `src` 与测试目录完成清单最终确认 | `test_acceptance_health_dashboard.feature` | Task 11 |
| **TDD 验收测试** | 收尾 BDD 步骤实现 | 完成清单断言与步骤函数 | `test_acceptance_health_dashboard.py` | Task 11 |
| **TDD 契约测试** | API 契约 / openapi 接口 | yaml 合法性、结构对账、错误体 jsonschema（零服务依赖） | `tests/contracts/test_api_contract_health_dashboard.py` | Task 0、Task 7 |
| **TDD 领域异常测试** | `src/domain/exceptions/` 与 `exception_handlers.py` | 本 Story 零新增异常类——既有门禁保持全绿（基线与收尾各跑一次）；`get_server_error_codes()` 的派生规则单测（DC-25） | `tests/unit/domain/exceptions/`、`tests/unit/interfaces/api/test_exception_handlers.py` | Task 0、Task 6、Task 10 |
| **SDD 架构验证** | 六边形架构约束 | 分层守护（含 domain 全文子串与新路由的认证依赖三写法）、端口对账、接线内省、零事件零写、只读通道名字级守护、判环与判环器自检 | `tests/unit/architecture/test_arch_health_dashboard.py` | Task 9 |
| **集成测试** | 检索打点真实链 | 真实 Qdrant 与 embedding 下的一次检索后样本 +1；`/metrics` 含直方图 | `tests/integration/test_integration_health_dashboard.py`（文件级 `database`/`redis`/`xdist_group("health-dashboard-integration")`，按测试类加挂 `qdrant`/`minio`/`neo4j`） | Task 2 |
| **集成测试** | 账本与记录器真实 PG | 明细落行（两次写入两行）、小时聚合与跨小时分桶、范围查询、聚合耗时上界、迁移在位（表/索引/约束）、记录器整链、独立会话写入（按唯一模型名定向清理，不走事务回滚） | `tests/integration/test_integration_token_usage.py`（文件级 `database`） | Task 3 |
| **集成测试** | 探测真实服务 | 六探测对真实服务全部 `healthy`（需六服务可达，动态跳过）；Neo4j 指向断端口后 `unhealthy` | `tests/integration/test_integration_health_dashboard.py` | Task 4 |
| **集成测试** | Agent 枚举真实 Redis | 写入后 `list_all` 读出；键过期后不再出现 | `tests/integration/test_integration_health_dashboard.py` | Task 5 |
| **集成测试** | `events` 段读面真实 PG | 待发布事件写入后计数与最老时间戳、死信入队后 `count_pending`、三个读面的会话双分支（有工厂：独立只读会话且请求 session 零调用；无工厂：回退）、迁移 `020` 在位 | `tests/integration/test_integration_health_dashboard.py` | Task 5 |
| **集成测试** | 端到端全量装配 | 200 形态、401/403、断链段降级、并发 20、刷新延迟 P95（5 次预热 + 50 次采样）、PG 查询计数、连接无泄漏 | `tests/integration/test_integration_health_dashboard.py` | Task 10 |

> epics 名义测试文件 ↔ 实际落位：`tests/unit/interfaces/test_health_dashboard.py` → 按组件拆入上表单元测试文件（主要面在 `tests/unit/application/services/test_health_dashboard_service.py` 与 `tests/unit/interfaces/api/test_health_dashboard_routes.py`）；`tests/integration/test_health_dashboard_integration.py` → `tests/integration/test_integration_health_dashboard.py`（账本单列 `tests/integration/test_integration_token_usage.py`）；`tests/e2e/test_health_dashboard_e2e.py` → 端到端语义由验收承载（`tests/e2e/` 为空目录，全仓无 `e2e` marker 使用）。文件名一律功能性命名，不含故事编号（登记 OD-2）；epics 点名的实施指南 `docs/developer/sdd-tdd-fusion-guide.md`（接口层测试示例）作为接口层测试的形态参考。
> 既有测试的改动面（全部为增量，不删不改既有用例）：`tests/unit/interfaces/api/test_app.py`（`_PROTECTED_OPERATIONS` 增一行）、`tests/unit/domain/services/test_gateway_route_policy.py`（规则总数 11 → 12、具名 10 → 11；用例改名 `test_default_table_has_twelve_rules` 并同步 docstring——这是「不删不改既有用例」的唯一例外）、`tests/contracts/test_port_contract_agent_repository.py`（`REQUIRED_METHODS` 与版本）、两个检索服务的存量单测（只追加用例）、`test_litellm_llm_client.py` 与 `test_redis_agent_repository.py`（只追加用例）、`tests/unit/interfaces/api/test_exception_handlers.py`（`get_server_error_codes` 的单测）、`tests/contracts/test_port_contract_repositories.py`（`TestOutboxRepository.REQUIRED_METHODS` 增两读方法）、`tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py`（`count_pending` 的「工厂优先独立会话、无工厂回退」双分支与故障包装）、`tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py`（`collect_as_dict` 委托）——四者只追加用例；`tests/unit/application/test_tracing_decorator.py`（新增键的字面断言——落位钉死在此）。

---

### 测试要求与质量门禁

#### 覆盖率要求

根据 epics_v1.0.md CI/CD 质量门禁和 prd.md NFR 测试覆盖计划：

- [ ] **整体覆盖率 ≥80%**（`pytest --cov=src --cov-fail-under=80`）- **P0 阻断门禁**
- [ ] **各层覆盖率达标**——以仓内门禁为准（CI 与 `make test-cov-gates` 调用 `scripts/check_coverage_gates.py`：先生成全量覆盖数据，再 `coverage report --include="src/<层>/*"` 分层判定；不得用 `--cov=src/<层> --cov-fail-under` 形式——`[tool.coverage.run] source=["src"]` 会覆盖 `--cov`，TOTAL 恒为全 `src`，门禁必红）- **P1 阻断门禁**
  - 领域层：≥90%（新增值对象与分位数纯函数）
  - 应用层：≥85%（DTO 族、聚合服务、用例与两个检索服务的打点）
  - 基础设施层：≥75%（度量、账本、记录器、探测适配器与工厂）
  - 本 Story 的自检目标（不入门禁脚本）：epics「接口层覆盖率 ≥85%」以逐文件自检承载——仓内分层门禁脚本只有 domain/application/infrastructure 三档（`scripts/check_coverage_gates.py:66-71`），没有接口层档（OD-25）；接口层新增与改动文件（`health_dashboard.py`、`exception_handlers.py`、`system_commands.py`、`system_controller.py`、`main.py`）与基础设施层改动文件（`litellm_llm_client.py` 的用量捕获分支、`redis_agent_repository.py` 的 `list_all`）各 ≥85%——以 `coverage report --include` 逐文件查看，未达标补用例
- [ ] **关键路径覆盖率 100%**：`derive_system_health` 的全部分支（Agent 两条、检索超目标、死信与积压超期、段降级、关键组件）；`build_dashboard` 六段容错（含 `events` 段三个子源的容错与串行）与超时分支；LLM 客户端的记录器调用与等待上限分支；`percentile`；`LLMUsageRecorder.record`；`SlidingWindowLatencyMetrics` 的窗口与上限分支；`list_all` 的跳过分支；发件箱与死信读面的会话双分支（工厂优先独立会话 / 无工厂回退请求 session）
- [ ] **验收出口覆盖 100%**：系统状态 `unhealthy`（HTTP 级——RabbitMQ 不可达）与 `degraded`（服务级——检索超目标场景，手工装配 `probes` 取空元组）各有场景（`healthy` 由规则表单测承载——共享库里恒有超期待发布行，端到端不可构造）；段降级两种（账本不可达、Agent 存储不可达）与一种空态（空窗口）各有场景，401 与 403 各一个（epics「E2E 测试覆盖率≥80%」的落地口径）；死信与积压超期两条降级规则因共享库下无判别力由规则表单测承载（见场景推演）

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
| 进程级计数器与共享数据 | 断言取三种形态之一：进程内计数器断言「相对增量」（延迟窗口、缓存计数）；带唯一标识的数据断言过滤后的精确值（账本按本场景模型名、Agent 按本场景 `agent_id`）；派生计数断言响应内部一致性（`active_sessions` 等于 `items` 中相应状态的条目数）。禁止对共享数据做全局绝对计数；集成侧对共享表（发件箱、死信）的增量断言同样取「不少于」并以本场景的事件 ID 定位条目——不对共享表断言精确增量（并行回归下其他 worker 会并发写入或清理——代码审查 Round 1） |
| Prometheus 注册表 | 需要 isolated 实例的单测向 `SlidingWindowLatencyMetrics` 传入私有 `CollectorRegistry()`；不得在测试里二次构造绑定默认 REGISTRY 的实例（Duplicated timeseries） |
| OTel 全局状态 | 文件级 function-scope autouse 双复位 `PhoenixTracer.reset_for_testing()`；需要全局 provider 的场景统一经 `PhoenixTracer(...).initialize()`，不直接调 `trace.set_tracer_provider` |
| 断链构造 | 环境变量经 `monkeypatch.setenv`；重建前双清 resolver 缓存；`context` 夹具的 teardown 先 `monkeypatch.undo()` 再清缓存——按断链配置构造的单例不泄漏到同 worker 的后续场景 |
| 账本行清理 | 账本写入走独立会话提交，事务回滚隔离对其无效——验收与集成测试都按本场景唯一的模型名 `DELETE FROM token_usage_log WHERE model = $1` 定向清理（验收先例 `test_acceptance_api_gateway.py:333`） |
| 发件箱与死信清理 | 发件箱行按本场景的 `event_id` 精确删除（`DELETE FROM event_outbox WHERE event_id = ANY($1::uuid[])`——清理走 asyncpg 直连（`tests/utils/side_effect_cleanup.py:56`），占位符是 `$1` 而非 SQLAlchemy 的 `:ids`；6-x 验收 teardown 的定向清理先例）；死信条目经 `mark_action_taken` 置为 processed，不删除 |
| Agent 数据清理 | 按精确键名删除本场景写入的 `sisys:agent:{agent_id}` 与评估快照键；不用 `scan_iter` 做清理 |
| 连接池 | 双清 resolver 缓存前在共享循环上关闭本场景触碰过的连接池——`redis_connection_manager`、`postgresql_connection_manager`（及其引擎）、`qdrant_connection_manager`、`neo4j_connection_manager`（7-3 的 `_clear_resolver_caches` 只关前两者，`:120-133`——本 Story 的探测会实例化 Neo4j/Qdrant 管理器，逐场景驱逐不关闭会泄漏驱动连接；各关闭动作 `try/except` 互不阻断） |
| 集成测试计数 | 手写薄包装与哨兵，`finally` 还原并断言已还原；不引用 `unittest.mock`（用户裁定 2026-12-08）；PG 查询计数以 SQLAlchemy 的 `event.listen(engine.sync_engine, "before_cursor_execute", …)` 事件钩子承载（AsyncEngine 必须挂 `sync_engine`）（官方机制、非替身，同样 `finally` 移除）；「预置请求 session 后断言其零调用」的哨兵同样是手写类（`__getattr__` 返回「记账即抛错」的可调用）——不用 `AsyncMock`（代码审查 Round 1） |
| CLI 进程内直调 | 直调前双清 → `SystemExit` 兜底 → 直调后再双清（7-1 `_invoke_cli` 先例）；标记「私有循环」的场景 teardown 不关池不 dispose——控制器经 `asyncio.run` 用的是已结束的循环；直调后的双清与 teardown 一律用零 IO 的裸双清（仅清缓存），带关池版本只用于直调前与共享循环路径 |
| 真实 LLM 场景的账本行 | 不清理（行与测试套件内其他真实 LLM 调用经同一生产路径留下的行不可区分）；任何断言不对账本做全局绝对计数 |
| 整点与日界竞态 | Token 两个场景以响应 `generated_at` 截断到小时为锚；距下一个整点不足 5 秒时先等待 |
| 数据段预算的慢 CI 偶红窗口 | 数据段读取受 2 秒预算约束（DC-26）——持续回归高负载下 PG/Redis 读取偶发超 2 秒时，验收/集成里 `available == True` 的断言会红（与账本入账 1 秒上限的偶红窗口同款注记）；生产下降级是设计意图，不改代码（代码审查 Round 2） |
| 回归命令 | 沿用 ini 的 `addopts`（含 `--dist loadgroup`），不得以 `-o addopts=…` 整串覆盖——否则 `xdist_group` 失效、文件内场景跨 worker 乱序 |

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
- [ ] 并行测试 `pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6 --no-cov -p no:cacheprovider` 通过（沿用 ini 的 `addopts`——含 `--dist loadgroup`，与 CI 一致）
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
| AC-3 | Agent 枚举、健康映射、评估分数、会话计数、两条 Agent 降级规则 | Task 5、Task 6、Task 9 | 5.1~5.4、6.9~6.12、9.2 | `test_redis_agent_repository.py`、`test_health_dashboard_service.py`、`test_acceptance_health_dashboard.*` |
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

- [x] Subtask 0.1: 冻结领域模型与端口契约——值对象、三个基础端口、`HealthDashboardPort` 与 DTO 族、方法契约（以上各表即规格）；编写端口契约测试 `tests/contracts/test_port_contract_health_dashboard.py`（七个新注册端口与另三个既有端口方法扩展的注册、interface、版本、生命周期、元数据断言——新端口 interface 须按 `tests/contracts/test_port_contract_unified_cli.py:63-68` 形态以 `importlib.import_module` 延迟导入，禁止模块顶层 import 导致收集连坐；后续各 Task 仅增量补对应端口的 `resolve`/工厂 `getsource`/内省/CLI 消费对断言，实施期以 `-k <TestClass>` 逐端口验绿、Task 8 结束整文件全绿，不得以静默 `return` 保留恒绿分支——1-12 幽灵端口教训）；运行确认失败（🔴 红阶段验证）
- [x] Subtask 0.2: 创建/更新 `docs/api/openapi.yaml`（`/system/dashboard` 与 15 个响应 schema——名单见 API 契约节）；编写 `tests/contracts/test_api_contract_health_dashboard.py`；运行确认失败（🔴 红——运行时无该端点）
- [x] Subtask 0.3: 领域异常契约复核——确认零新增异常类；跑既有异常门禁取基线（`poetry run pytest tests/unit/domain/exceptions/ -v` 与 `tests/unit/interfaces/api/test_exception_handlers.py`）
- [x] Subtask 0.4: 编写 Gherkin 验收测试 `tests/acceptance/test_acceptance_health_dashboard.feature`（33 个功能与架构场景——最后 2 个收尾场景留待 Task 11 追加）与 BDD 步骤实现 `tests/acceptance/test_acceptance_health_dashboard.py`（含场景绑定对账用例——Task 0 阶段 33 == 33，Task 11 追加后 35 == 35）；运行确认失败（🔴 红阶段验证——失败原因是行为未实现，不得因 ImportError 连坐）
- [x] Subtask 0.5: 修订架构文档（精确落点见 Dev Notes「文档同步清单」）
- [x] Subtask 0.6: 确认 `.env.example` 零改动（本 Story 不新增环境变量——聚合策略是代码常量；在 File List 留痕说明）
- [x] Subtask 0.7: 链路接线断言清单落档（上方清单表即规格——逐条核对承载测试文件在测试分类表中存在）
- [x] Subtask 0.8: 台账落档——`deferred-work.md` 新增「Story 7-4 Task 0 前置落档」一节（逐条处置见 Dev Notes「台账处置清单」）
- [x] Subtask 0.9: 交付规格冻结——33 个功能与架构验收场景逐个做三轴推演（2 个收尾场景归 Task 11）（前置可达 / 期望唯一可写 / 测试环境可观测），结论写入故事文件「场景推演留痕」
- [x] Subtask 0.10: 迁移与响应 schema 契约冻结——两张表（账本新表、死信表首次入链）的结构、约束、迁移文件名（`019`、`020`）与响应模型字段表定稿（即上方「数据模型」节与 API 契约节；实现期不得改字段名，改名须回到本 Subtask 修订规格）

**完成标准/Definition of Done:**
- [x] 规范项全部定义完毕
- [x] 端口契约测试、API 契约测试、验收测试运行失败（预期行为，红阶段确认）
- [x] 异常门禁基线全绿

---

### Task 1: 延迟度量基础端口

**关联 AC:** AC-5

#### TDD 循环 A：延迟值对象与分位数纯函数

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_latency.py`（`LatencyWindow`/`LatencySnapshot` 不变量：非正窗口、负样本数、0 样本带分位数、非 0 样本缺分位数均抛 242）与 `tests/unit/domain/services/test_latency_percentiles.py`（n=1、n=10、全等样本、闭集内全部 `(q, n)` 的位次全量枚举、空样本、闭集外的 q——如 1 与 0.07） |
| 🟢 绿 | 实现 `src/domain/value_objects/latency.py` 与 `src/domain/services/latency_percentiles.py` 最小代码 |
| 🟡 变异 | 把 nearest-rank 的下标改为 `floor(q × n)` → n=10 的 `p50` 断言必红；去掉空样本守卫 → 必红；还原后绿 |
| 🔄 重构 | 类型注解、中文 docstring，运行 `ruff` + `mypy` |

- [x] Subtask 1.1: 🔴 红 — 编写延迟值对象与分位数失败测试
- [x] Subtask 1.2: 🟢 绿 — 实现值对象与 `percentile`
- [x] Subtask 1.3: 🟡 变异 — 下标取整方向与空样本守卫各做一次突变注入-还原实证
- [x] Subtask 1.4: 🔄 重构 — 优化代码

#### TDD 循环 B：滑动窗口度量与端口契约

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/monitoring/test_latency_metrics.py`（私有 `CollectorRegistry`：记录与快照、样本滑出窗口、样本上限截断、时钟注入、负耗时抛 242、直方图桶边界等于 `Histogram.DEFAULT_BUCKETS`、其有限部分（`[:-1]`）与 semconv 的 14 个边界逐值相等（semconv 边界在测试内以字面量元组镜像并注规范出处）、并发线程记录无丢失、度量自身故障隔离——直方图 `observe` 抛错时被吞并记 WARNING 不中断调用且非法入参仍抛 242）；在端口契约测试中补入 `latency_metrics` 的 `resolve` 维度（resolve 为实现类且重复 resolve 得同一实例），以 `-k` 确认该端口全部契约断言转绿 |
| 🟢 绿 | 实现 `src/domain/ports/latency_metrics.py`、`src/infrastructure/monitoring/latency_metrics.py`、工厂 `src/infrastructure/config/latency_metrics.py`；组合根注册 `latency_metrics` |
| 🟡 变异 | 去掉窗口过滤 → 「滑出样本不计入」必红；去掉样本上限截断 → 上限断言必红；去掉模块级实例缓存 → 契约测试的「重复 resolve 得同一实例」必红；去掉 `record` 内部的异常吞错保护 → 「度量自身故障隔离」用例必红；还原后绿 |
| 🔄 重构 | 线程安全与锁粒度收敛，运行 `ruff` + `mypy` |

- [x] Subtask 1.5: 🔴 红 — 编写滑动窗口度量失败测试并扩展端口契约
- [x] Subtask 1.6: 🟢 绿 — 实现度量、端口与工厂并注册
- [x] Subtask 1.7: 🟡 变异 — 窗口过滤、样本上限、实例缓存三处突变实证
- [x] Subtask 1.8: 🔄 重构 — 优化代码

**完成标准/Definition of Done:**
- [x] 值对象、纯函数、度量实现完成并注册
- [x] TDD 循环全部通过
- [x] 领域层新增文件覆盖率 ≥90%，度量实现 ≥85%

---

### Task 2: 检索入口打点与接线

**关联 AC:** AC-5

#### TDD 循环 A：`HybridSearchService` 计时

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/application/test_hybrid_search_service.py`：注入 `MagicMock(spec=LatencyMetricsPort)` 后一次成功检索 → `record` 恰被调用一次且 `operation == LatencyOperations.HYBRID_RETRIEVAL`、耗时不小于内层延迟；内层抛 `HybridSearchError` → `record` 仍恰一次且异常原样上抛；入参校验失败（`ValidationError`）→ `record` 零调用；不注入端口 → 行为与返回值不变（存量用例零改动） |
| 🟢 绿 | `HybridSearchService.__init__` 追加 keyword-only 可选依赖 `latency: LatencyMetricsPort \| None = None`；`search` 在入参校验之后以 `time.perf_counter` 计时，成功与异常出口都记录（异常原样上抛；校验失败不记）；度量自身异常不得外溢（捕获并记警告） |
| 🟡 变异 | 删掉异常出口的记录 → 「失败路径样本 +1」必红；把操作名换成 `LAYERED_RETRIEVAL` → 断言必红；把计时起点提到入参校验之前 → 「校验失败不记样本」必红；还原后绿 |
| 🔄 重构 | 计时逻辑收敛为私有辅助，运行 `ruff` + `mypy` |

- [x] Subtask 2.1: 🔴 红 — 编写混合检索计时失败测试
- [x] Subtask 2.2: 🟢 绿 — 实现可选依赖与计时
- [x] Subtask 2.3: 🟡 变异 — 异常出口、操作名与计时起点三处突变实证
- [x] Subtask 2.4: 🔄 重构 — 优化代码

#### TDD 循环 B：`LayeredRetrievalService` 计时

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/application/services/test_layered_retrieval_service.py`：`search_top_down` 与 `search_bottom_up` 各一次调用 → `record` 各恰一次且操作名为 `LAYERED_RETRIEVAL`；经 `retrieve` 入口一次 → 只记一次（`retrieve` 委托 `search_top_down`，不得双计）；失败路径同样记样本；入参校验失败不记样本（`_validate_inputs` 抛 `ValidationError` 与 `_validate_level` 抛 `LevelTransitionError` 均不记——计时起点置于两步校验之后） |
| 🟢 绿 | `LayeredRetrievalService.__init__` 追加同款可选依赖，两个入口计时（`retrieve` 不另计） |
| 🟡 变异 | 在 `retrieve` 上也加计时 → 「只记一次」必红；删掉 `search_bottom_up` 的记录 → 必红；还原后绿 |
| 🔄 重构 | 与循环 A 共用的计时形态保持同构（不抽跨服务公共抽象——两个服务各自私有） |

- [x] Subtask 2.5: 🔴 红 — 编写分层检索计时失败测试
- [x] Subtask 2.6: 🟢 绿 — 实现可选依赖与两入口计时
- [x] Subtask 2.7: 🟡 变异 — `retrieve` 双计与漏记两处突变实证
- [x] Subtask 2.8: 🔄 重构 — 优化代码

#### TDD 循环 C：组合根接线与真实链

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展端口契约测试：两个检索服务工厂的 `inspect.getsource` 含 `latency_metrics`；编写 `tests/integration/test_integration_health_dashboard.py` 的打点真实链用例（真实 Qdrant 与 embedding 可达时一次检索后 `retrieval.layered` 样本数 +1、`retrieval.hybrid` 至少 +1——不以调用结果形态为前置；`/api/v1/system/metrics` 文本含 `sisys_operation_duration_seconds_bucket` 与 `_count`；文件级显式 `pytestmark = [pytest.mark.database, pytest.mark.redis, pytest.mark.xdist_group("health-dashboard-integration")]`——集成目录按文件名关键词自动打服务标记，`health_dashboard` 不命中；本文件按测试类分段并按类加挂外部服务 marker（`TestRetrievalLatencyIntegration` 挂 `@pytest.mark.qdrant`、`TestComponentProbesIntegration` 挂 `qdrant`/`minio`/`neo4j`、其余三类仅依赖文件级 `database`/`redis`，避免错挂整文件 marker 误过滤纯 PG/Redis 用例且同组串行防断链与计时互相干扰） |
| 🟢 绿 | 组合根两个工厂增注 `latency=resolver.resolve("latency_metrics")`（版本与生命周期不变） |
| 🟡 变异 | 去掉某一工厂的注入 → 该服务对应的「样本 +1」断言必红（接线内省锚同时红）；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；两个服务的存量单测零改动全绿 |

- [x] Subtask 2.9: 🔴 红 — 编写接线契约与真实链失败测试
- [x] Subtask 2.10: 🟢 绿 — 组合根两个工厂增注
- [x] Subtask 2.11: 🟡 变异 — 逐工厂移除注入的突变实证（两通道）
- [x] Subtask 2.12: 🔄 重构 — 全量回归（检索族验收与集成）

**完成标准/Definition of Done:**
- [x] 两个检索服务完成打点并经组合根接线
- [x] TDD 循环全部通过
- [x] 检索族存量测试零改动全绿

---

### Task 3: Token 用量账本与真实用量捕获

**关联 AC:** AC-4

#### TDD 循环 A：用量值对象与端口

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_token_usage.py`（负 tokens 242——经既有 `TokenConsumption` 守卫传导、非法 `route_type` 与 `call_kind` 242、负 `latency_ms` 242、naive 时间戳 242、`start > end` 242、`start == end` 零桶、`TokenUsageSummary` 合计等于逐桶之和） |
| 🟢 绿 | 实现 `src/domain/value_objects/token_usage.py`（复用 `TokenConsumption`）与 `src/domain/ports/token_usage_ledger.py`（含查询对象 `TokenUsageQuery`） |
| 🟡 变异 | 把 `start > end` 守卫删掉 → 242 断言必红；把 `TokenUsageSummary` 的合计守卫删掉 → 必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 3.1: 🔴 红 — 编写用量值对象失败测试
- [x] Subtask 3.2: 🟢 绿 — 实现值对象与端口
- [x] Subtask 3.3: 🟡 变异 — 时间范围守卫与合计守卫突变实证
- [x] Subtask 3.4: 🔄 重构 — 优化代码

#### TDD 循环 B：迁移、ORM 模型与账本仓储

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py`（`INSERT` 的列集与参数绑定、聚合查询以 `compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})` 编译后含 `date_trunc('hour',` 与 `occurred_at AT TIME ZONE 'UTC'`（兼容 ORM 表前缀 `token_usage_log.occurred_at`）或直接以原生 `text()` 构造、`GROUP BY` 小时 × 模型 × 路由类型与 `COUNT`/`SUM`、`hour_start` 读回补 UTC 时区、PG 异常包装 103 且带 `cause`（替身分别抛 `OperationalError` 与裸穿的 `ConnectionRefusedError`——两者都必须被包装）、独立会话策略——预置请求 session（`set_session`）后断言其零调用、读写都经注入的 `session_factory`（`session_context` 内部同样调用 `get_session()`——不能以「是否调用 `get_session()`」为判据））与 `tests/integration/test_integration_token_usage.py` 的账本用例（迁移在位——表、`occurred_at` 索引、CHECK 约束；两次 `record` 落两行、同一小时的两次调用聚合为同一小时桶且合计翻倍、跨小时分桶、`[start, end)` 半开区间、按模型与路由类型过滤、空结果全 0、千行明细下聚合耗时小于 100ms、独立会话提交后对其他会话可见；文件级显式 `pytestmark = [pytest.mark.database]`） |
| 🟢 绿 | 实现迁移 `019_token_usage_log.py`、`models/token_usage.py`（`TokenUsageLogModel`——`__table_args__` 声明索引与具名 CHECK，`models/__init__.py` 导出）、`repository/token_usage_ledger_repository.py`（`INSERT` + 单条聚合查询；`hour_start` 读回 `.replace(tzinfo=UTC)`；成本以 `Decimal` 求和）、工厂 `build_token_usage_ledger`；组合根注册 `token_usage_ledger` |
| 🟡 变异 | 去掉聚合查询的小时截断 → 「同一小时不同时刻的两次调用合并为同一桶」断言必红；把窗口谓词 `>= :start AND < :end` 改成闭区间 → 半开区间断言必红（边界时刻的行被相邻窗口重复计入）；把捕获集合去掉 `OSError` → 「裸穿也包装」用例必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；迁移往返（`upgrade head` → `downgrade -1` → `upgrade head`）在一次性临时数据库上手工验证并留痕，不对共享测试库执行 downgrade |

- [x] Subtask 3.5: 🔴 红 — 编写账本仓储单测与真实 PG 集成失败测试
- [x] Subtask 3.6: 🟢 绿 — 实现迁移、模型、仓储与工厂并注册
- [x] Subtask 3.7: 🟡 变异 — 小时截断、半开区间与 `OSError` 捕获三处突变实证
- [x] Subtask 3.8: 🔄 重构 — 优化代码

#### TDD 循环 C：用量记录器

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/monitoring/test_llm_usage_recorder.py`（`usage` 缺失或 `prompt_tokens`/`completion_tokens` 任一缺失或非整数 → 账本与 `metrics` 零调用；路由分类：模型命中云端集合 → `cloud`、未命中 → `local`、`UDMR_ENABLED=false` 时工厂仍从 `cloud_configs` 提取集合、命中模型仍判 `cloud`（不门控）；生效模型名取 `config.model`——`response.model` 是带日期的快照名时仍按 `config.model` 判定与定价；成本等于 `CostCalculator` 对同参的返回值；调用类型与耗时原样进入 `TokenUsageRecord`；调用序列为 `record_token_usage` → `record_cost` → 账本；账本抛错时异常上抛且 `metrics` 已转发——基础端口以 `AsyncMock(spec=...)`、`MagicMock(spec=CostCalculator)` 替身） |
| 🟢 绿 | 实现 `src/infrastructure/monitoring/llm_usage_recorder.py` 与工厂 `build_llm_usage_recorder`（云端模型名集合取自 `UDMRConfig.from_env().cloud_configs` 各项的 `model`——不以主开关门控；在工厂内提取原始值注入，记录器不 import 配置对象）；组合根注册 `llm_usage_recorder` |
| 🟡 变异 | 把路由分类取反 → `route_type` 断言必红；把生效模型名改取 `response.model` → 「快照名回显」用例必红；调换账本与 `metrics` 的调用顺序 → 序列断言必红；在记录器内吞掉账本异常 → 「异常上抛」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 3.9: 🔴 红 — 编写记录器失败测试
- [x] Subtask 3.10: 🟢 绿 — 实现记录器与工厂并注册
- [x] Subtask 3.11: 🟡 变异 — 路由分类、生效模型名、调用顺序、异常上抛四处突变实证
- [x] Subtask 3.12: 🔄 重构 — 优化代码

#### TDD 循环 D：LLM 客户端接入与整链

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py`（`generate` 与 `structured_generate` 各调用一次 `usage_recorder.record`，入参为解析后的 `LLMResponse`、生效配置、各自的调用类型与测得的耗时；`structured_generate` 在 Schema 转换失败时记录器仍恰被调用一次；`usage` 缺失不调用；记录器抛出任意异常时返回值不变且记一条警告；记录器挂起时返回值不变且耗时有界（单测以 `monkeypatch.setattr` 把 `USAGE_LEDGER_TIMEOUT_SECONDS` 缩到 0.05 秒、断言耗时增量小于 0.5 秒，并以 `== 1.0` 锁生产缺省值——不实睡 1 秒，防慢 CI 抖红）；外层任务在等待期间被取消 → `CancelledError` 穿透（不被吞、不记警告）；未传记录器零行为变化）；扩展端口契约测试（`llm_client` 工厂源码含 `llm_usage_recorder`）；扩展集成测试（真实 PG + 真实记录器 + 手工构造的 `LLMResponse` → 账本行与 `sisys_token_prompt_total{model,route_type}` 同步增加） |
| 🟢 绿 | `LitellmLLMClient.__init__` 追加 keyword-only 可选依赖 `usage_recorder=None`；两条路径在 `_parse_llm_response` 成功后、`llm_response.usage` 非空时调用记录器（`if self._usage_recorder is not None and llm_response.usage:`——记录器内仍保留缺键与非整数的防御）——`structured_generate` 的调用点在 tool_json 重建之后、Schema 转换之前（用量已实际发生，入账不依赖 Schema 校验结果）；耗时以 `time.perf_counter` 围绕整个 `AsyncRetrying` 块测得（含重试与退避——端到端耗时），调用类型由所在路径给出；整个记录器调用（`metrics` 转发在内——同步零 IO，1 秒预算实际归账本）以 `asyncio.wait_for(…, timeout=USAGE_LEDGER_TIMEOUT_SECONDS)`（模块常量 1.0 秒）包裹，超时与任何异常同等处理（`except Exception` 捕获并记警告——不捕获 `BaseException`，外层任务的取消以 `CancelledError` 穿透）；组合根 `llm_client` 工厂增注 |
| 🟡 变异 | 只在 `generate` 接入 → `structured_generate` 断言必红（反之亦然）；去掉对记录器异常的捕获 → 「返回值不变」必红；去掉等待上限 → 「挂起有界」必红；`except Exception` 改成 `except BaseException` → 「取消穿透」用例必红；把 `structured_generate` 的调用点移到 Schema 转换之后 → 「转换失败仍入账」必红；去掉工厂注入 → 契约 getsource 锚必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；LLM 客户端存量单测零改动全绿 |

- [x] Subtask 3.13: 🔴 红 — 编写客户端捕获、接线契约与整链集成失败测试
- [x] Subtask 3.14: 🟢 绿 — 实现客户端可选依赖与组合根增注
- [x] Subtask 3.15: 🟡 变异 — 两条路径逐一移除接入、移除异常捕获、移除等待上限、吞掉取消、移动调用点、移除工厂注入七处突变实证
- [x] Subtask 3.16: 🔄 重构 — 全量回归（LLM 族单测与集成）

**完成标准/Definition of Done:**
- [x] 账本（迁移 + 模型 + 仓储）、记录器、客户端捕获完成并接线
- [x] TDD 循环全部通过
- [x] 领域新增文件覆盖率 ≥90%，仓储与记录器 ≥85%

---

### Task 4: 组件健康探测

**关联 AC:** AC-2

#### TDD 循环 A：组件健康值对象与探测端口

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_component_health.py`（`ComponentSpec` 空名 242、`COMPONENTS` 恰六项且名唯一、三项关键、`ComponentProbeResult` 负耗时 242、healthy 带 None 耗时 242、healthy 带非 None `detail` 242） |
| 🟢 绿 | 实现 `src/domain/value_objects/health_status.py`（三值枚举）、`component_health.py` 与 `src/domain/ports/component_probe.py`（含 `@runtime_checkable` 与默认超时常量 `DEFAULT_PROBE_TIMEOUT_SECONDS = 2.0`、`PROBE_INNER_TIMEOUT_RATIO = 0.8`） |
| 🟡 变异 | 把 `rabbitmq` 的 `critical` 改为 False → 清单断言必红；去掉 healthy 的耗时守卫 → 必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 4.1: 🔴 红 — 编写组件健康值对象失败测试
- [x] Subtask 4.2: 🟢 绿 — 实现值对象与 `ComponentProbePort`
- [x] Subtask 4.3: 🟡 变异 — 关键性与耗时守卫突变实证
- [x] Subtask 4.4: 🔄 重构 — 优化代码

#### TDD 循环 B：探测适配器与工厂

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/monitoring/test_component_probes.py`（连接管理器包装：True → healthy 带耗时、False → `unhealthy` 且 `detail == "check_failed"`、抛异常 → 原样上抛；RabbitMQ 探测以独立连接连接后关闭、连接失败时原样上抛（`pytest.raises`，由聚合服务转为异常类名）、注入挂起的连接函数时返回 `unhealthy`、`latency_ms is None`、`detail == "timeout"` 且外层超时未触发；MinIO 探测经注入的 `transport` 挂 `httpx.MockTransport`：200 → healthy、503 → `detail == "http_503"`、连接异常 → 原样上抛（`pytest.raises`）、请求超时等于探测预算的 0.8 倍（`httpx.TimeoutException` → `unhealthy`、`latency_ms is None`、`detail == "timeout"`）；各类确定性 `detail` 不含配置口令）；在端口契约中补入 `component_health_probes` 的 `resolve` 维度（返回六项且与 `COMPONENTS` 逐一相等），以 `-k` 确认该端口契约全绿；扩展集成测试（六探测对真实服务全部 healthy——动态跳过；Neo4j 指向断端口后 `unhealthy` 且 `detail == "check_failed"`） |
| 🟢 绿 | 实现 `src/infrastructure/monitoring/component_probes.py`（三类适配器——DC-19）与工厂 `build_component_probes`（`src/infrastructure/config/health_dashboard.py`——MinIO 探测的 URL 与超时、RabbitMQ 探测的连接参数与内层超时都在工厂内自配置提取原始值注入，两处内层超时统一取 `DEFAULT_PROBE_TIMEOUT_SECONDS * PROBE_INNER_TIMEOUT_RATIO`（引自 Task 4A 的 `component_probe.py`，不前向引用 Task 6 的 `DashboardPolicy`））；组合根注册 |
| 🟡 变异 | 把 RabbitMQ 探测改为复用发布器连接状态 → 「独立连接」断言必红；把 RabbitMQ 内层超时放大到外层预算以上 → 「内层先于外层」断言必红；把 MinIO 探测的请求超时改成外层预算 → 「超时为预算的 0.8 倍」断言必红；把 `TimeoutException` 的映射去掉 → 「`detail == timeout`」断言必红；工厂漏掉一个探测 → 契约「恰六项」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 4.5: 🔴 红 — 编写探测适配器失败测试并扩展契约与集成
- [x] Subtask 4.6: 🟢 绿 — 实现三类适配器与工厂并注册
- [x] Subtask 4.7: 🟡 变异 — 独立连接、内层超时、MinIO 请求超时与其超时映射、工厂完整性五处突变实证
- [x] Subtask 4.8: 🔄 重构 — 优化代码

**完成标准/Definition of Done:**
- [x] 六个探测实例（三类适配器）完成并注册
- [x] TDD 循环全部通过
- [x] 领域新增文件覆盖率 ≥90%，适配器 ≥85%

---

### Task 5: Agent 枚举、事件读面与追踪键注册

**关联 AC:** AC-3、AC-6、AC-12

#### TDD 循环 A：`AgentRepository.list_all`

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py`（`scan_iter` 调用参数含 `count=1000`、键匹配 `sisys:agent:*`、pipeline `hget`、实体重建、`limit` 0 与 1001 抛 242、损坏条目跳过且日志不含原始 JSON、`hget` 得 None 的过期键静默跳过、Redis 故障包装 103）；扩展 `tests/contracts/test_port_contract_agent_repository.py`（`REQUIRED_METHODS` 增 `list_all`、版本 `v1.1.0`、`compatibility` 含 `v1.0.0`）；扩展集成测试（真实 Redis 写入三个 Agent → `list_all` 含三者；写后以裸客户端 `EXPIRE key 1` 再等待约 1.1 秒 → 不再出现——`save` 的 TTL 下限是 60 秒，不能直接写短 TTL） |
| 🟢 绿 | `AgentRepository` 追加 `list_all`；`RedisAgentRepository.list_all` 以 `scan_iter(match=…, count=1000)` + pipeline `hget` 实现；`hget` 得 None 视为键已过期、静默跳过；组合根注册版本升 `v1.1.0` 并写 `compatibility=("v1.0.0",)` |
| 🟡 变异 | 把损坏条目改为抛出 → 「跳过」断言必红；把 `limit` 守卫去掉 → 越界断言必红；把版本改回 `v1.0.0` → 契约断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；Agent 族存量测试零改动（除契约文件的两处同步）全绿 |

- [x] Subtask 5.1: 🔴 红 — 编写枚举失败测试并同步端口契约
- [x] Subtask 5.2: 🟢 绿 — 实现端口方法、Redis 实现与注册版本
- [x] Subtask 5.3: 🟡 变异 — 损坏处理、limit 守卫、注册版本三处突变实证
- [x] Subtask 5.4: 🔄 重构 — 全量回归（Agent 族验收）

#### TDD 循环 B：span 名与属性键注册

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写键字面断言（`tests/unit/application/test_tracing_decorator.py` 追加——落位钉死；服务单测文件此时尚未创建）：`SpanNames.HEALTH_DASHBOARD == "health_dashboard"`、`HEALTH_PROBE == "health.probe"`、`HEALTH_SECTION_PREFIX == "health.section."` 与 20 个 `SpanAttributeKeys` 新键的字面值（Python 常量名按属性键将 `.` 转为 `_` 并全大写，如 `health.status` → `HEALTH_STATUS`、`events.outbox_oldest_pending_age_seconds` → `EVENTS_OUTBOX_OLDEST_PENDING_AGE_SECONDS`） |
| 🟢 绿 | 在 `src/application/ports/agent_tracing.py` 的两个常量类追加常量（只增不改既有键） |
| 🟡 变异 | 改任一新键的字面值 → 字面断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；5.7 的追踪族测试零改动全绿——唯一例外是 `test_tracing_decorator.py` 追加的新键字面断言 |

- [x] Subtask 5.5: 🔴 红 — 编写 span 名与键字面断言
- [x] Subtask 5.6: 🟢 绿 — 追加常量
- [x] Subtask 5.7: 🟡 变异 — 键字面值突变实证
- [x] Subtask 5.8: 🔄 重构 — 全量回归（追踪族）

#### TDD 循环 C：`events` 段读面的端口扩展

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/messaging/test_outbox_backlog.py`（PG 发件箱 `count_by_status`/`oldest_pending_at` 的语句稳定子串、三个读的会话双分支（有工厂：预置请求 session 后断言其零调用；无工厂：回退请求 session）、无待发布行返回 None、PG 故障包装 103（`OperationalError` 与裸穿的 `ConnectionRefusedError` 两种形态）；`InMemoryOutboxRepository` 两读方法的行为断言——返回值形态而非 `hasattr`）；扩展 `tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py`（`count_pending` 的会话双分支与故障包装）与 `tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py`（`collect_as_dict` 委托）；扩展 `tests/contracts/test_port_contract_repositories.py` 的 `TestOutboxRepository.REQUIRED_METHODS` 并在本 Story 端口契约中补入三个端口的 `resolve` 维度，以 `-k` 确认其注册/版本/方法集断言全部转绿；扩展集成测试（真实 PG：待发布事件与死信的读数、会话双分支、迁移 `020` 在位——表、`event_id` 索引与状态 CHECK） |
| 🟢 绿 | `OutboxRepository` 追加 `count_by_status`/`oldest_pending_at`（PG 实现补 `oldest_pending_at` 与两方法「工厂优先独立会话、无工厂回退请求 session」的策略，`InMemoryOutboxRepository` 补两方法）；`DeadLetterQueue` 追加 `count_pending`（PG 实现补可选 `session_factory` 与该方法「工厂优先独立会话」的分支，`InMemoryDeadLetterQueue` 以 async 签名实现 `return len(self)`）；`ExceptionMetricsPort` 追加 `collect_as_dict`（适配器补委托）；`DeadLetterQueueModel` 迁入共享模型包（原模块 re-export）与迁移 `020_dead_letter_queue.py`；组合根升两处版本并注册 `dead_letter_queue` |
| 🟡 变异 | 去掉 `oldest_pending_at` 的 `status = 'pending'` 谓词（取到已发布行的时间）→ 「无待发布行返回 None」必红；去掉 `InMemoryDeadLetterQueue.count_pending` → `test_protocol_is_runtime_checkable` 必红（联动点的实证）；把它的签名改为同步 `def` → 「`await` 可用」行为断言必红；让适配器的 `collect_as_dict` 返回空字典 → 委托断言必红；去掉读面的 `OSError` 捕获 → 「裸穿也包装」用例必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；发件箱、死信与异常指标三族的存量测试零改动（契约文件与适配器单测的增量除外）全绿；迁移 `020` 的往返升级同样在一次性临时库上手工留痕 |

- [x] Subtask 5.9: 🔴 红 — 编写事件读面失败测试并同步端口契约
- [x] Subtask 5.10: 🟢 绿 — 扩展三个端口的读面并注册 `dead_letter_queue`
- [x] Subtask 5.11: 🟡 变异 — 待发布谓词、内存死信方法及其同步签名、适配器委托、`OSError` 捕获五处突变实证
- [x] Subtask 5.12: 🔄 重构 — 三族存量测试零回归

**完成标准/Definition of Done:**
- [x] `list_all`、追踪键常量与 `events` 段三个读面完成并接线
- [x] TDD 循环全部通过
- [x] Agent 族、追踪族与消息族存量测试零回归

---

### Task 6: 仪表盘聚合服务与用例

**关联 AC:** AC-1、AC-2、AC-3、AC-4、AC-5、AC-6、AC-12

#### TDD 循环 A：DTO 族与 `HealthDashboardPort`

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/application/ports/test_health_dashboard.py`（各 DTO 构造、负计数 242、`within_target` 与 `p95_ms`/样本数的 None 关系（阈值取 `MIN_SAMPLES_FOR_TARGET` 常量）、`hit_rate` 越界 242、段哨兵不变量——`available=False` 必须 `degraded=True`、顶层守卫——`healthy` 不得带降级段、`ExceptionCounts` 的 `total`/`server_errors` 与 `by_code` 的关系） |
| 🟢 绿 | 实现 `src/application/ports/health_dashboard.py`（DTO 族、`HealthDashboardPort`） |
| 🟡 变异 | 去掉 `within_target` 守卫（`p95_ms` 为 None 或样本不足 20 时必须为 None）→ 必红；去掉 `sample_count < MIN_SAMPLES_FOR_TARGET` 分支 → `sample_count=19` 且 `within_target=False` 的用例抛 242 必红；去掉段哨兵守卫 → 「不可用必降级」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 6.1: 🔴 红 — 编写 DTO 族失败测试
- [x] Subtask 6.2: 🟢 绿 — 实现 DTO 族与端口
- [x] Subtask 6.3: 🟡 变异 — `within_target` 守卫、样本下限与段哨兵守卫三处突变实证
- [x] Subtask 6.4: 🔄 重构 — 优化代码

#### TDD 循环 B：系统状态推导纯函数

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `derive_system_health` 的规则表用例（全健康 → healthy；关键组件不健康 → unhealthy；仅非关键不健康 → degraded；存在 `failed` 的 Agent → degraded；活跃会话达上限 → degraded；任一检索操作 `within_target is False` → degraded——样本不足时 `within_target` 为 None、不降级；死信待处理 → degraded；最老待发布年龄超过 `outbox_stale_seconds` → degraded；`build_degraded=True`（由聚合服务按六段 `degraded` 逻辑或传入，逻辑或计算由 Task 6C 编排测试验证）→ 不得 healthy；多条件并存的短路优先级——unhealthy 规则最先；不可用段与取值为 null 的子源跳过对应的数据型规则，由 `build_degraded` 兜底降级；`within_target` 恰等于目标时为 true） |
| 🟢 绿 | 实现 `src/application/services/health_dashboard_service.py` 的模块级纯函数 `derive_system_health(*, components: ComponentsSection, agents: AgentsSection, latency: LatencySection, events: EventsSection, build_degraded: bool, outbox_stale_seconds: float) -> HealthStatus` 与 `DashboardPolicy`（`probe_timeout_seconds` 引用 `DEFAULT_PROBE_TIMEOUT_SECONDS`） |
| 🟡 变异 | 交换 unhealthy 与 degraded 两条规则的顺序 → 短路优先级断言必红；删掉 `build_degraded` 合取 → 「降级不得报绿」必红；把样本不足判据去掉 → 「19 个超标样本不降级」必红；删掉死信规则 → 「死信待处理判降级」必红；还原后绿 |
| 🔄 重构 | 规则表保持单一短路链，运行 `ruff` + `mypy` |

- [x] Subtask 6.5: 🔴 红 — 编写状态推导失败测试
- [x] Subtask 6.6: 🟢 绿 — 实现纯函数与策略对象
- [x] Subtask 6.7: 🟡 变异 — 规则顺序、降级合取、死信规则、样本不足判据四处突变实证
- [x] Subtask 6.8: 🔄 重构 — 优化代码

#### TDD 循环 C：六段编排与段级容错

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/application/services/test_health_dashboard_service.py` 的编排用例（基础端口以 `AsyncMock(spec=...)`/`MagicMock(spec=...)` 替身，时钟注入；属性型替身成员须显式设定返回值、探测替身须设 `component`）：六段齐全且字段来自各端口；六探测并发（带延迟的替身总耗时约等于最慢者）；探测超时 → `unhealthy` + `timeout`；探测异常 → `unhealthy` + 异常类名；`build_degraded` 等于六段 `degraded` 的逻辑或；五段各注入一种失败 → 只有该段 `available=False` 且 `error_code` 为异常码（非领域异常 → `UNCODED:<类型名>`），`events` 段另测单子源失败与三子源全失败；`events` 段三子源串行（替身在置「进行中」标志后 `await asyncio.sleep(0)` 让出、在 `finally` 复位——无让出点的替身即使被 `gather` 调度也会同步跑完，标志永不重叠、变异体存活）；`CancelledError` 透传（外层任务取消与子任务抛出两种形态——后者以 `side_effect=asyncio.CancelledError()` 构造；六段、六探测与评估快照三类 `gather` 都要覆盖）；全段失败 → `status` 非 healthy；评估读取走 `snapshot_repository.load` + `from_snapshot`，损坏快照按无评估处理，读取并发度不超过 8；Agent 段排序、扫描上限与 200 截断，计数在截断前对全部枚举结果求和（300 个键的用例）；活跃会话与失败计数；UTC 的今日/本月/趋势窗口推导（含月初与跨日边界；用例注入 `TZ` 使本地时区非 UTC）；一次聚合查询派生 `today`/`month`/`trend`/`by_model`，`trend` 补齐 24 个桶（无数据的小时补 0），`by_model` 取本月窗口；四个夹具——「月初第一天」：查询结果含上月经细，`totals` 含之而 `month` 与 Σ`by_model` 不含；「月内 30 桶、仅 3 桶落在末 24 小时」：`trend` 恰 24 桶、首桶起点等于 `trend_start`、不含月初旧桶；「同小时双模型双路由」：四个桶累加进同一 `TokenTrendPoint`；「时钟恰为整点 `10:00:00Z`」：`trend` 末槽 `hour_start == 10:00Z` 且为零填充；最老待发布年龄由 `clock` 单时间锚派生并以 `max(0.0, …)` 钳位（含「最老待发布行晚于锚」用例）、异常键拆码与 `UNCODED`、`server_errors` 按注入的 `server_error_codes` 求和（5xx 码计入、4xx 码不计）、`total` 等于 `by_code` 之和；PostgreSQL 业务查询恰 4 次；**只读**——替身的写方法零调用 |
| 🟢 绿 | 实现 `HealthDashboardService`（keyword-only 构造：`probes`、`latency`、`token_ledger`、`agent_repository`、`snapshot_repository`、`cache_metrics`、`outbox_repository`、`dead_letter_queue`、`exception_metrics`、`server_error_codes: frozenset[str]`、`tracing`、可选 `policy: DashboardPolicy \| None = None` 与 `clock: Callable[[], datetime] \| None = None`，缺省 `lambda: datetime.now(UTC)`）；六段以 `asyncio.gather(return_exceptions=True)` 并发，段级异常 → `error_code`；所有 `gather(return_exceptions=True)`（六段、六探测、评估快照）返回后统一扫描，遇 `CancelledError` 立即 `raise`；`events` 段内三个子源顺序 `await`（三个 PG 读各自走独立短只读会话——顺序执行是为了确定性与短路语义），子源级 `try/except Exception` 容错；评估快照读取以 `asyncio.Semaphore(8)` 有界并发；账本以一次 `query` 取 `[min(本月起点, 趋势起点), now)` 的桶再派生三个窗口 |
| 🟡 变异 | 把探测改为串行 → 并发耗时断言必红；去掉 `wait_for` → 超时断言必红（或超时）；让某段异常外溢 → 「视图不抛」必红；把窗口时区改成本地时区 → UTC 边界断言必红（用例以 `monkeypatch.setenv("TZ", "Asia/Shanghai")` 加 `time.tzset()` 使本地时区非 UTC——CI 容器缺省就是 UTC，不注入则变异体存活；用例 `finally` 在 `monkeypatch.undo()` 之后再调一次 `time.tzset()`——`monkeypatch` 不会复位 C 库时区，否则污染同 worker 的后续测试；时钟锚取 UTC 跨日/跨月的晚间时刻）；在服务里调用 `agent_checkpoint.restore` → 只读通道断言必红；让年龄脱离单时间锚（改用仓储返回后的当前时刻）→ 同锚断言必红；把 `events` 段三子源改回 `gather` 并发 → 「三读串行」断言必红；去掉对 `CancelledError` 结果的扫描 → 「取消透传」断言必红；把一次聚合拆回两次查询 → 「恰 1 次聚合」断言必红；`month` 改取 `summary.totals` → 月初用例必红；`trend` 改取结果列表末 24 项 → 「首桶等于 `trend_start`」断言必红；`server_errors` 改成对全部码求和 → 「仅服务端错误码计入」断言必红；还原后绿 |
| 🟡 变异（审查修订，Round 1） | 去掉段预算 → 段预算用例与黑洞 PG 集成用例必红；组件段也套段预算 → 「组件段豁免」回归锁必红；死信读不走共享截止时刻 / `events` 段预算放大 → 「预算耗尽后死信读不发起」必红；组件段兜底改回空条目 → 「管线失败不报绿」必红；去掉排序的平局决胜 → 必红；闸改回每次构建新建 → 跨构建合计峰值必红；闸改成单一全局（共用登记键或强引用全局两种形态）→ 「两循环并发在途」回归锁必红；闸许可只增不减 → 许可归还用例必红；样本下限改为 1 → 必红；去掉策略的任一构造期守卫 → 对应字段用例必红；还原后绿 |
| 🟡 变异（审查修订，Round 2） | 闸上限改回 8 → 字面锁与时延不变量必红；改为 61 / 19 / 12 → 20 路连接预算 / 单构建连接预算 / 时延不变量各自必红；去掉 `_before` 的短路 → 分辨率内正余量用例必红；短路时不关闭协程 → 「协程已被关闭」断言必红（三条）；守卫去掉实数类型判定 → 非实数入参用例必红；验收期望构造去掉可用性判定 → 期望构造自检必红；清空某接线行的承载对 / 行标识漂移 → 清单形状 / 与故事表对账必红；还原后绿 |
| 🟡 变异（审查修订，Round 3） | `_before` 余量不扣时钟分辨率 → 分辨率内正余量用例必红；`list_all` 去掉自由文本字段的类型判定 → 类型漂移跳过用例必红；`_close_shielded` 去掉放弃等待路径的完成回调 → 「被遗弃的关闭任务失败留痕」用例必红；还原后绿。跨 Task 的审查修订变异集中登记于此 |
| 🟡 变异（审查修订，Round 4） | `list_all` 去掉时间戳的时区判定 → naive 时间戳用例必红；`_remaining_budget` 改回「减一个分辨率」→ 「取满余量」用例必红；CLI 摘要去掉 `agents_failed` 键 → 键清单断言必红；只改一侧的字段说明 → 字段级说明一致性断言必红；还原后绿 |
| 🔄 重构 | 段构建拆分为私有方法，运行 `ruff` + `mypy` |

- [x] Subtask 6.9: 🔴 红 — 编写编排、容错、窗口、事件段与只读失败测试
- [x] Subtask 6.10: 🟢 绿 — 实现聚合服务
- [x] Subtask 6.11: 🟡 变异 — 探测串行化、去超时、异常外溢、时区、只读通道、单时间锚、三读串行、取消透传、单次聚合、`totals` 捷径、`trend` 截取、服务端码集十二处突变实证
- [x] Subtask 6.12: 🔄 重构 — 优化代码

#### TDD 循环 D：span 发射

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展服务单测（`tracing` 以可记录上下文管理器的手写薄替身——记录 span 名与属性）：根 span 名与属性取值；每个探测一个 `health.probe` 子 span；每段一个 `health.section.<段名>` 子 span；`create_span` yield None 时结果与可用分支逐字段相等且零 WARNING 日志（`caplog`）；span 写入抛错不影响返回值且记一条 WARNING；属性不含 None |
| 🟢 绿 | 实现服务内的 span 发射（根 span 包裹整个构建；探测与分段子 span 分别包裹对应调用；None 判空） |
| 🟡 变异 | 去掉根 span 的属性写入 → 属性断言必红；去掉 None 判空 → 降级分支「零 WARNING 日志」断言必红（`None.set_attribute` 抛的 `AttributeError` 会被「span 写入抛错不影响返回值」的容错块吞掉——只比返回值的变异体会存活）；还原后绿 |
| 🟡 变异（审查修订，Round 1） | 降级的 `tokens` / `agents` 段仍写入零态属性 → 「不可用段属性不写入」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 6.13: 🔴 红 — 编写 span 发射失败测试
- [x] Subtask 6.14: 🟢 绿 — 实现 span 发射
- [x] Subtask 6.15: 🟡 变异 — 属性写入与 None 判空两处突变实证
- [x] Subtask 6.16: 🔄 重构 — 优化代码

#### TDD 循环 E：查询用例与组合根注册

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/application/use_cases/test_get_health_dashboard.py`（透传）并在端口契约中补入 `health_dashboard_service`/`health_dashboard_use_case` 的运行态维度（工厂依赖名 getsource 锚、resolve 可达，以 `-k` 确认两端口注册/interface/SINGLETON/运行态全绿；另增 `exception_handlers.get_server_error_codes()` 的单测（含 `EXCEPTION_103`（精确注册）与 `EXCEPTION_105`（`AuditError`——走 `issubclass` 回退）；不含 `EXCEPTION_204`、占位码 `EXCEPTION_1XX`/`3XX` 与未覆写 `code` 的 `EXCEPTION_000`；用例内动态定义、赋专属合法码的未映射子类按 500 计入——落在 `tests/unit/interfaces/api/test_exception_handlers.py`）；私有依赖属性 isinstance 内省锚——`_exception_metrics` 对实现类 `ExceptionMetricsAdapter` 判定，该端口 Protocol 不是 `runtime_checkable`；`_server_error_codes` 含 `EXCEPTION_103` 与 `EXCEPTION_105`、不含 `EXCEPTION_204` 与占位码） |
| 🟢 绿 | 实现 `src/application/use_cases/get_health_dashboard.py`（`async def execute(self) -> HealthDashboard`——6-8 `GetExecutiveViewUseCase.execute` 同形）；在 `src/interfaces/api/exception_handlers.py` 实现公开辅助 `get_server_error_codes()`（DC-25）；组合根注册两个端口并调用该辅助注入 `server_error_codes` |
| 🟡 变异 | 工厂漏注任一依赖 → getsource 锚与内省锚必红；码集派生漏掉 `issubclass` 回退与「未映射按 500」规则 → 派生单测的 `EXCEPTION_105` 用例与内省锚的 `EXCEPTION_105` 断言必红；漏掉占位码过滤 → 「不含 `EXCEPTION_1XX`」断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 6.17: 🔴 红 — 编写用例测试并扩展端口契约
- [x] Subtask 6.18: 🟢 绿 — 实现用例并注册两个端口
- [x] Subtask 6.19: 🟡 变异 — 逐依赖移除注入、码集派生的回退规则与占位码过滤的突变实证
- [x] Subtask 6.20: 🔄 重构 — 优化代码

**完成标准/Definition of Done:**
- [x] 聚合服务与用例完成并注册
- [x] TDD 循环全部通过
- [x] 应用层新增文件覆盖率 ≥90%

---

### Task 7: REST 端点与网关准入

**关联 AC:** AC-7、AC-10

#### TDD 循环 A：路由与响应模型

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_health_dashboard_routes.py`（裸 `FastAPI()` + 异常上下文中间件 + 异常处理器 + 路由工厂注入用例替身，`test_system_routes.py:16-30` 形态；路由函数体内直接调用本地定义的 `_require_admin`——`Depends(_require_admin)` 形态不被 7-3 对账识别）：admin → 200 且响应模型各字段与 DTO 一致、None → null；非 admin → 403 + `EXCEPTION_204`；响应模型校验拒绝缺字段的 payload |
| 🟢 绿 | 实现 `src/interfaces/api/health_dashboard.py`（响应模型族 15 个——含「本进程」字段 description、全部时间字段同 DTO 声明为 `datetime`（由 Pydantic 2 统一序列化为 `Z` 结尾）、`create_health_dashboard_router(dashboard_use_case: GetHealthDashboardUseCase \| None = None, auth_service=None, get_current_user_override=None)`——`plans.py:148-193` 形态：用例参数可缺省、内部经 `_lazy("health_dashboard_use_case", dashboard_use_case)` 取用例，单测直接传用例替身，`create_app()` 零参调用（`api_app.py` 的 `create_app()` 内 `include_router(...)` 段形态）、路由函数体内直接调用的本地 `_require_admin`、DTO → 模型映射——以 `model_validate(dto, from_attributes=True)` 或逐字段映射实现，二者选一，契约测试锁定 JSON 形态；路由函数带 `Depends(get_current_user)` 且不显式声明 `operation_id`） |
| 🟡 变异 | 去掉函数体内的 admin 判定 → 403 断言必红；把映射里任一字段错位 → 逐字段断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 7.1: 🔴 红 — 编写路由失败测试
- [x] Subtask 7.2: 🟢 绿 — 实现路由与响应模型
- [x] Subtask 7.3: 🟡 变异 — admin 判定与字段映射突变实证
- [x] Subtask 7.4: 🔄 重构 — 优化代码

#### TDD 循环 B：网关准入与认证矩阵

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 更新 `tests/unit/domain/services/test_gateway_route_policy.py`（规则总数 11 → 12、具名 10 → 11——两处 `== 11` 断言、用例改名 `test_default_table_has_twelve_rules` 与 docstring；新规则解析为 `admin` + 标准档）与 `tests/unit/interfaces/api/test_app.py`（`_PROTECTED_OPERATIONS` 增一行）；运行确认对账用例红（路由表已有端点而矩阵/规则未同步） |
| 🟢 绿 | `gateway_route_policy.py` 增具名规则 `system-dashboard`（置于 `metrics` 规则之后）并同步 docstring 的规则计数；`create_app()` 挂载路由 |
| 🟡 变异 | 去掉规则的 `required_role` → admin 门双向对账必红；去掉路由函数体判定 → 对账必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；`test_arch_api_gateway.py` 与 `test_arch_rest_api.py` 零改动全绿 |

- [x] Subtask 7.5: 🔴 红 — 更新路由表与认证矩阵期望并确认红
- [x] Subtask 7.6: 🟢 绿 — 增网关规则并挂载路由
- [x] Subtask 7.7: 🟡 变异 — 规则角色要求与路由级判定两处突变实证（双向）
- [x] Subtask 7.8: 🔄 重构 — 既有网关与 REST 架构测试零改动全绿

#### TDD 循环 C：openapi 契约转绿

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 运行 Task 0 的 `tests/contracts/test_api_contract_health_dashboard.py`，确认仍红的原因只剩运行时结构差异（方法集与响应 schema 字段） |
| 🟢 绿 | 对齐 yaml 与运行时（方法集与响应 schema 字段——递归解 15 个引用 schema 的 `$ref`——穿透可空 `anyOf` 与 `array.items`——后比较 `properties` 键；响应码集合与 `security` 方案名不入对账）使其全绿；yaml 侧 `operationId` 只断言存在性与 camelCase（运行时 FastAPI 生成 snake_case，不入对账） |
| 🟡 变异 | 从 yaml 删掉任一响应字段 → 结构对账必红；把 `security` 改为 `[]` → 安全声明断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 7.9: 🔴 红 — 确认契约测试剩余红因
- [x] Subtask 7.10: 🟢 绿 — 对齐 yaml 与运行时
- [x] Subtask 7.11: 🟡 变异 — 删字段与改安全声明两处突变实证
- [x] Subtask 7.12: 🔄 重构 — `test_api_contract_rest_api.py` 零改动全绿

**完成标准/Definition of Done:**
- [x] 端点挂载、网关准入与契约对齐完成
- [x] TDD 循环全部通过
- [x] 接口层新增与改动文件覆盖率 ≥85%

---

### Task 8: CLI system 命令组

**关联 AC:** AC-8

#### TDD 循环 A：命令与控制器

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/cli/test_system_commands.py`（stub resolve 先例 `test_cli_framework.py` 的 `_stub_resolve_factory`）：`system health`/`monitor --help` 退出 0；`health --format table` 输出含六组件名与状态；`monitor` 三格式各退出 0 且 `json` 含 `status`、`generated_at` 以 `T` 连接并以 `Z` 结尾、可被响应模型反向校验，table/pretty 含摘要行字段；`--dry-run --format json` 输出的 `port` 等于 `health_dashboard_use_case`、`--mock --format json` 含 `"mock": true`，二者 stub 解析器零调用；`--format` 非法值退出码 2；DomainError 向上传播由入口统一映射 |
| 🟢 绿 | 实现 `src/interfaces/cli/commands/system_commands.py`（`build_app(resolve)`，两命令声明共享参数注解）与 `controllers/system_controller.py`（`PORT_NAME`、`run_health`、`run_monitor`——JSON 载荷取响应模型 `model_validate(dto, from_attributes=True).model_dump(mode="json")`，与 HTTP 面同形，控制器从 `src.interfaces.api.health_dashboard` 导入该模型——同层内复用；摘要行在控制器内摊平为扁平字典，避免表格格式化器对嵌套值做 `str()` 展平） |
| 🟡 变异 | 把 `PORT_NAME` 改为服务端口名 → 8A 的 `--dry-run --format json` 的 `port` 断言必红（Task 8B 的契约消费对断言同理必红）；去掉摘要摊平 → 表格字段断言必红；把 JSON 载荷改回直接序列化 DTO → 「与 HTTP 解析后相等」断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 8.1: 🔴 红 — 编写命令与控制器失败测试
- [x] Subtask 8.2: 🟢 绿 — 实现命令与控制器
- [x] Subtask 8.3: 🟡 变异 — 端口名、摘要摊平与 JSON 同形三处突变实证
- [x] Subtask 8.4: 🔄 重构 — 优化代码

#### TDD 循环 B：挂载与契约

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展端口契约（两条命令-端口消费对注册可达）与 `tests/unit/interfaces/cli/test_system_commands.py`（`create_cli_app(...)` 的 `--help` 可见 `system`） |
| 🟢 绿 | `src/interfaces/cli/main.py` 挂载 `system` 组并更新 `_APP_HELP` 与模块 docstring（「六模块」→ 列出七模块——`:7`、`:18`、`:20`、`:38` 四处字样；`system` 组是两级命令，与三级结构自述并存） |
| 🟡 变异 | 去掉挂载 → `--help` 断言必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy`；`test_cli_framework.py` 与 7-1 契约文件零改动全绿 |

- [x] Subtask 8.5: 🔴 红 — 扩展端口契约与 CLI 挂载单测
- [x] Subtask 8.6: 🟢 绿 — 挂载命令组
- [x] Subtask 8.7: 🟡 变异 — 移除挂载的突变实证
- [x] Subtask 8.8: 🔄 重构 — CLI 族存量测试零改动全绿

**完成标准/Definition of Done:**
- [x] `sisys system health` 与 `monitor` 可用
- [x] TDD 循环全部通过
- [x] CLI 新增文件覆盖率 ≥85%

---

### Task 9: SDD 架构约束验证测试

**关联 AC:** AC-11

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。
> 它验证前面 Task 创建的代码是否符合六边形架构与「查询面零事件零副作用」规则。

#### 架构验证测试实现

- [x] Subtask 9.1: 创建 `tests/unit/architecture/test_arch_health_dashboard.py`——复用 `test_arch_rest_api.py` 的 `_iter_imports` 形态（AST 全量，含延迟 import）
- [x] Subtask 9.2: 实现分层守护验证器（新增 interfaces 文件零 `composition_root`/`src.infrastructure` import；domain 新增文件第三方 import 零命中且全文零 `sqlalchemy`/`from src.infrastructure`/`import src.infrastructure` 子串；新路由端点挂认证依赖的三写法；服务与用例两模块零 `AgentCheckpointPort` 名字引用与零 `"agent_checkpoint"` 端口解析——按名字不按模块；`_iter_imports` 与三写法检测器 `_has_auth_dependency` 可直接 `from tests.unit.architecture.test_arch_rest_api import …`——7-3 `test_arch_api_gateway.py:36` 先例——并配内存样本自检）
- [x] Subtask 9.3: 实现查询面守护验证器（四个模块零事件发布依赖；服务与用例零写方法调用——按属性名精确匹配）
- [x] Subtask 9.4: 实现循环依赖检测（新增模块级 import 的有向图深度优先判环 + 判环器自检，`test_arch_api_gateway.py:344-383` 形态——AST 判环写在架构测试内，不引入新工具；判环集合 = File List 的 23 个待创建源码模块，`exception_handlers.py` 等既有模块只被组合根单向调用、并入亦无环）与接线断言承载文件复核（`_WIRING_ASSERTION_FILES` 同款）
- [x] Subtask 9.5: 运行完整测试套件并生成报告

**完成标准/Definition of Done:**
- [x] 所有架构/约束测试通过
- [x] 每个验证器配「内存样本自检」（旧写法必被识别、合法写法必放行）
- [x] 任何违规都会导致测试失败
- [x] 循环依赖检测不引入额外工具（AST 判环写在架构测试内，含判别力自检）

---

### Task 10: 性能、并发与集成收口

**关联 AC:** AC-9

#### TDD 循环 A：全量装配下的性能与并发

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/integration/test_integration_health_dashboard.py`：20 路并发全部 2xx 且连接无泄漏（PG 池检出回基线、Redis 池可取满——`test_integration_api_gateway.py:605-624` 形态）；预热 5 次、串行采样 50 次的 P95 < 500ms × 并行因子（`:595-651` 形态，样本数不照搬——每次仪表盘请求含六次网络探测与 Redis/PG 查询）；PG 业务查询恰 4 次（账本聚合 1 + 发件箱 2 + 死信 1——`event.listen(engine.sync_engine, "before_cursor_execute", …)` 事件钩子计数（AsyncEngine 必须挂 `sync_engine`），排除探测的 `SELECT 1`，`finally` 移除监听并断言已移除）；三类断链（PostgreSQL/Neo4j/RabbitMQ）的端到端段降级与状态推导（PostgreSQL 断链场景并断言 `tokens.error_code == "EXCEPTION_103"` 与 `events.error_code == "EXCEPTION_103"`）；401/403；延续 Task 2C 约定的文件级 `pytestmark`（`database`/`redis`/`xdist_group("health-dashboard-integration")`）与类级外部 marker 分层 |
| 🟢 绿 | 修正实现中使断言不成立之处（接线遗漏、查询冗余、串行探测） |
| 🟡 变异 | 给发件箱读面多加一次冗余查询 → 「恰 4 次」必红；还原后绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 10.1: 🔴 红 — 编写并发、时延、查询计数与断链集成失败测试
- [x] Subtask 10.2: 🟢 绿 — 修正实现
- [x] Subtask 10.3: 🟡 变异 — 冗余查询突变实证
- [x] Subtask 10.4: 🔄 重构 — 优化代码

#### 收尾回归

- [x] Subtask 10.5: 四目录并行回归（`pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6 --no-cov -p no:cacheprovider`——沿用 ini 的 `addopts`（含 `--dist loadgroup`））；失败项做「相关面隔离复跑 + 预存环境项排除法」甄别并如实记录
- [x] Subtask 10.6: 门禁自检——`poetry run ruff check src/ tests/`、`poetry run mypy src/` 与改动的测试文件、覆盖率门禁脚本；异常门禁（`tests/unit/domain/exceptions/` 与 `test_exception_handlers.py`）收尾复跑

**完成标准/Definition of Done:**
- [x] 性能与并发断言通过
- [x] 四目录回归通过（或等效证据如实记录）
- [x] 门禁全绿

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

- [x] Subtask 11.1: 场景 1 — 验证 `src` 完成清单的逐项确认
- [x] Subtask 11.2: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认
- [x] Subtask 11.3: 运行开发结束验收测试并确认通过
- [x] Subtask 11.4: 运行 `pytest`、`ruff check`、`mypy` 进行收尾校验

**完成标准/Definition of Done:**
- [x] `src` 完成清单已逐项验证确认
- [x] `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单已逐项验证确认
- [x] 开发结束验收测试通过
- [x] Story 可进入 `done`（待代码审查）

---

## 📝 Dev Notes 开发笔记

### 相关架构模式和约束 Architecture Patterns & Constraints

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md) §1.4 关键架构指标（L166-187）、§14.4 可观测性设计（L2687-2703）、§13 完整目录结构；[`interface-design.md`](../../../docs/architecture/interface-design.md) §8.2.10（L1497-1503）、§4.3（L561-563）、§16 可观测性与监控（L1845-1888）；[`sisys-port-management-design.md`](../../../docs/architecture/sisys-port-management-design.md)（端口注册、解析与契约门禁）；[`sisys-uni-exception-design.md`](../../../docs/architecture/sisys-uni-exception-design.md) §3.12

- **架构模式:** 六边形架构 + 端口适配；读侧聚合视图（6-8 高管视图同款：DTO 投影 + 段级容错 + 模块级纯函数状态推导）；适配器包装（探测适配器包装既有连接管理器，不改其实现）；基础端口在领域层统一抽象（设计规则 R1）
- **设计约束:** 领域层零依赖、依赖方向、仓储模式、依赖倒置；可观测组件故障不得影响主链（5-7 DC-7——度量与入账失败只记日志、入账等待有上限）；查询面零事件零副作用（6-7 至 6-10 口径族）；取不到数据不得报绿（6-8 `derive_health` 判据⑦）
- **接口治理:** 统一端口注册、`PortSpec` 元数据、Registry/Resolver/ContractGate、Composition Root 装配、契约优先、版本化兼容、禁止跨模块直接依赖实现类
- **技术栈:** Python 3.11+、FastAPI 0.111+、Pydantic 2.5+、SQLAlchemy 2.0（既有）、prometheus-client 0.21+、OpenTelemetry SDK 1.44.0（锁定）、Typer 0.24+、PostgreSQL 15+、Redis 7+

### 关键架构决策

**来源:** Story 立项调研（事实 1~38）与下表方案对比；编号 DC-n 供审查轮次引用。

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

- **DC-5 延迟分位数**：进程内滑动窗口（10 分钟、2048 样本）自算 nearest-rank 分位数供仪表盘「实时」展示，同时观测到 Prometheus 直方图供服务器侧长期趋势——Python 客户端的 Summary 不在客户端计算分位数、Histogram 只暴露桶计数，进程内分位数只能自算（来源见「最新技术要点」）。目标判定设样本下限：n ≤ 19 时 nearest-rank 的 P95 恒等于最大值，一次慢检索就足以判超标——样本数不足 20 时 `within_target` 为 null、不参与降级推导
- **DC-6 探测超时权威**：聚合服务以 `asyncio.wait_for` 统一施加 2 秒超时；RabbitMQ 探测自带严格小于该预算的连接超时（0.8 倍）并自行失败——与外层相等时外层必先触发（两个定时器在同一事件循环上、外层先注册），取略小值使建连阶段不被外部取消；MinIO 探测的 HTTP 请求超时同理取 0.8 倍；探测实现自身不设其他超时
- **DC-7 Agent 评估读取走只读通道**：`snapshot_repository.load(agent-evaluation-{agent_id})` + `CheckpointWithEvaluation.from_snapshot`——`AgentCheckpointPort.restore` 是恢复式语义、会把窗口灌回记录器内存（`agent_checkpoint.py:297-300`），查询面不得调用
- **DC-8 访问门为 admin（HTTP 面）**：仪表盘暴露组件名、Agent 身份与成本——系统内唯一特权角色是 `admin`，网关规则与路由级判定双层把守（7-3 的 admin 门对账用例强制两层一致；判定须取对账检测器识别的写法——事实 37）。两处授权不对称如实登记：①CLI 面不经网关、无角色门——信任边界是主机账号与 `.env` 读权限（7-1 既定口径，OD-20）；②Token 与成本计数器随本 Story 有真实写入方并经默认 REGISTRY 出现在免认证、仅来源网段限制的 `/api/v1/system/metrics`——接受该不对称（Prometheus 的安全模型本就假定能访问端点者可读全部指标，靠网络隔离而非端点认证；来源见「最新技术要点」），部署面须复核 `GATEWAY_METRICS_ALLOWED_NETWORKS` 不得覆盖非受信网段（`.env.example:49` 缺省含全部私网段）
- **DC-9 状态推导是应用层模块级纯函数**：`derive_system_health(*, components, agents, latency, events, build_degraded, outbox_stale_seconds) -> HealthStatus` 以显式入参的单条短路链推导（6-8 `derive_health` 同款），不读全局、不散落 if 链、不做配置化规则引擎
- **DC-10 时间窗口按 UTC 日历边界、不设时区参数**：与全系统 UTC 口径一致、测试可确定。业界口径：AWS Cost Explorer 的日桶固定为 UTC（「Daily = 12:00:00 AM to 11:59:59 PM UTC」），OpenAI Usage Dashboard 明示「Dashboard data is displayed in UTC」；Stripe 则因图表用账户时区、导出用 UTC 而同一数据两个视图对不上（反例）。本地时区展示是前端职责，日界换算登记 OD-4
- **DC-11 span 通道复用 `AgentTracingPort`**：不新增同义追踪端口、不引入 OTel MeterProvider（FR-CP-04「自适应采样」不属本 Story）；span 名与属性键登记进 5.7 的键注册表
- **DC-12 既有端口版本**：`agent_repository`、`outbox_repo`、`exception_metrics` 追加方法各升 v1.1.0（三者均声明 `compatibility=("v1.0.0",)`；`DeadLetterQueue` 首次注册即 v1.0.0）；`llm_client` 与两个检索服务的接口未变——版本不动（接口面未变的追加可选构造参数不是端口契约变更；既有契约测试对其版本只断言非空——`hybrid_search_service` 例外，其版本被精确锁在 `v1.1.0`，正因不动版本才不红）
- **DC-13 聚合策略是代码常量**：`DashboardPolicy` 缺省值即规格，不新增环境变量（PRD 与 architecture.md 对探测超时、窗口长度、积压阈值零定义——预设可配置项属臆测，7-3 OD-4 同款论证）
- **DC-14 新基础端口落 domain 层**：按设计规则 R1 与 7-3 的 `RateLimiterPort`/`InjectionDetectorPort` 先例；既有 `MetricsPort` 族留在 application/ports（迁层不在本 Story，OD-13）
- **DC-15 `events` 段纳入（立项裁定改判，原推荐项为不纳入）**：运维看板的最小完备集是 RED 三信号加黄金信号的饱和度——错误与队列积压是事件驱动系统的核心信号（来源见「最新技术要点」）；SISYS 的发件箱读面早有半成品（事实 27），台账也记着「靠 SQL 巡检 pending」的运维痛点（`deferred-work.md:170`）。实现上不新建同义端口：`OutboxRepository` 与 `DeadLetterQueue` 各加读方法、`ExceptionMetricsPort` 加读方法，`dead_letter_queue` 为既有 Protocol 首次注册
- **DC-16 积压的降级口径**：`dead_letters_pending > 0` 即降级（死信需人工处置，系统内没有自动出队者——处置入口归事件消费基建专项，见 OD-6）；最老待发布行年龄超过 `outbox_stale_seconds`（300 秒——轮询间隔 1 秒的三百倍）即降级（发布链路停滞——业界把「最老未发布行的年龄」视为比计数更可操作的指标）。年龄只看 `pending`：`failed` 是轮询器下一轮即恢复重试或归档的瞬态，`archived` 是重试耗尽的终态（按 91-2 语义保留、经 `requeue` 显式重放——纳入降级会让状态在重放或清理前长期停留在 degraded），两者展示计数、不设规则（`archived` 是否转为降级规则——口径复核见代码审查 Round 4 的需决策 D1：用户 2026-12-12 裁定维持本条）。阈值是 Story 自定口径（OD-10）；告警与更细的阈值归定时探测专项（OD-7）。测试环境的共享库恒有超期待发布行（事实 34）——该规则端到端恒触发，判别力由规则表单测承载
- **DC-17 异常计数只做累计、不做窗口**：`ExceptionMetricsImpl` 的计数是进程生命周期的累计值（重启归零），本 Story 如实呈现并在响应字段 description 上标注口径（含计数源只有 REST 入口链——判读以 `server_errors` 为准）；窗口化的错误率归可观测性专项（7-3-OD-11 关联）
- **DC-18 `error_code` 单值口径**：段级 `error_code` 只有一个字符串字段——领域异常写 `exc.code`（如 `EXCEPTION_103`），非领域异常写 `UNCODED:<异常类名>`（与 `exceptions.by_code` 的 `UNCODED` 口径一致）；`events` 段多子源失败时取第一个失败子源的码，其余只进日志；不另设独立的异常类型字段，原始异常消息与堆栈不进响应（非领域异常的类名以 `UNCODED:<类名>` 形态进入 `error_code` 是刻意的——否则无法区分故障类别）
- **DC-19 MinIO 探测走官方健康检查端点**：`MinioManager.health_check()` 是经 `list_buckets()` 的同步调用——minio-py 客户端缺省超时 5 分钟（`from_config` 不应用配置里的超时），放进线程又不可取消：MinIO 成黑洞时每次构建都会留下一个挂 5 分钟的线程，占用的是与文档对象存储 I/O、OCR 共享的默认执行器。MinIO 官方暴露免认证的健康检查端点（`/minio/health/live` 存活、`/minio/health/cluster` 写 quorum——200/503，来源见「最新技术要点」）；探测对 `/minio/health/cluster` 发 HEAD 请求（`live` 永不返回 503，`cluster` 的 503 才是可判别的失败形态；单节点部署健康时为 200），请求超时取探测预算的 0.8 倍（与 RabbitMQ 同理——等于预算时外层必先触发）、可被外层取消、不占线程；探测实例可注入 `transport: httpx.AsyncBaseTransport | None = None`（单测经它挂 `httpx.MockTransport` 并校验请求超时）。代价是不再校验凭据（存活端点免认证）——凭据配置错误在对象存储操作面暴露，不在组件存活语义内。HTTP 客户端以 `trust_env=False` 构造——不读环境变量里的代理配置，与 minio-py 缺省客户端（不读代理环境变量）同口径（代码审查 Round 1）
- **DC-20 账本写入的等待上限与转发顺序**：LLM 主链内联等待账本写入——PG 池上限 15 条、`pool_timeout` 30 秒，发起 LLM 调用的请求已持有一条请求会话连接，账本短事务需要第二条；高负载下每次 LLM 返回可能多等最长 30 秒。客户端以 `asyncio.wait_for(…, 1.0)` 给入账设上限；并把进程内的 `metrics` 转发放在账本之前——用量已实际发生，计数器不应因持久化受阻而漏记
- **DC-21 账本单次聚合查询**：三个窗口（今日、本月、趋势）由一次 `query` 得到——查询窗口取 `[min(本月起点, 趋势起点), now)`，`month`、`today` 与 `by_model`（本月窗口）按 `hour_start` 过滤，`trend` 以 `current_hour = now` 截断到小时、`trend_start = current_hour − (token_trend_hours − 1)h` 生成 `token_trend_hours` 个小时槽（缺省 24——AC-4、降级载荷口径与验收断言里的「24」均指该缺省值，策略字段须为正整数），取 `hour_start >= trend_start` 的桶**先按 `hour_start` 累加合并不同 `(model, route_type)` 的 `calls` 与 `total_tokens`**（桶的粒度是小时 × 模型 × 路由——同小时多模型/多路由若直接以 `hour_start` 建字典会互相覆盖丢用量）再填槽补零——不是结果列表的末 24 项；`now` 恰为整点时末槽是 0 秒的部分桶、由补零产出。`month`/`today`/`by_model` 一律由桶过滤后重算，不得直取 `summary.totals`（非月初两者恰好相等，月初第一天 `totals` 含上月经细）。两次查询的结果有 23 小时重叠且需合并，单次查询更简单、三个视图天然同源（`month` 等于 `by_model` 逐列之和是恒等式）；代价是月初那天多扫最多 23 小时的上月经细
- **DC-22 死信表首次入迁移链（文档审查 Round 1 新增；用户裁定 2026-12-08 纳入本 Story 执行）**：`events` 段的死信读面依赖的表在迁移链、alembic 元数据与验收建表兜底里都不存在（事实 28）——不做则 AC-12 在全新部署与验收环境都不成立。最小闭环是把模型迁入共享模型包（原模块 re-export）并补一条只增不改的迁移；不动死信的写侧（消费基建归专项）。本项由 Round 1 审查新增，已于 2026-12-08 经用户明确裁定纳入本 Story 执行
- **DC-23 CLI JSON 与 HTTP 同形**：`json_formatter` 是 `json.dumps(default=str)`——datetime 输出空格分隔形态、嵌套 dataclass 被降维成 repr 字符串。`monitor --format json` 的载荷取响应模型的 `model_dump(mode="json")`（控制器从同层的 `src.interfaces.api.health_dashboard` 导入——CLI 架构测试只禁 composition_root/infrastructure/entrypoints），两个触点的 JSON 解析后深度相等（不逐字节——`json_formatter` 用缺省分隔符 `", "`/`": "`，FastAPI 的 `JSONResponse` 用紧凑分隔符；7-1 的序列化契约冻结，不改），不另写一套序列化
- **DC-24 生效模型名取请求侧**：路由分类、定价与账本 `model` 列一律取 `config.model`——它是 UDMR 配置名、价目表键，也是既有 `CostMetricsListener` 的口径；供应商回显的 `response.model` 常是带日期的快照名（OpenAI 的别名请求回显带日期的模型名），未命中云端集合会误判 `local` 并回退到本地单价；路由分类的云端集合不随 `UDMR_ENABLED` 门控（既有默认客户端与价目表都不看它——门控会造成「云端价却标 local」的矛盾）

- **DC-25 `server_errors` 的码集由组合根派生注入**：判定「服务端错误」要用统一异常处理器的 HTTP 映射——`EXCEPTION_HTTP_MAP`（`src/interfaces/api/exception_handlers.py` 的同名映射）以异常**类**为键、另有 `isinstance` 回退与「未映射按 500」规则（同模块 `_http_status_of`），而 application 层不得 import interfaces 层（`.importlinter:45-51`）。在 `exception_handlers.py` 增一个公开纯辅助 `get_server_error_codes() -> frozenset[str]`（递归遍历 `DomainError` 的全部子类，只纳入**在类自身定义了具体数字码**的类（`"code" in cls.__dict__` 且码形如 `^EXCEPTION_\d+$`）——排除三个分层基类（`SystemException`/`BusinessException`/`ExternalException` 的占位码 `EXCEPTION_1XX`/`2XX`/`3XX`——`_code_ranges.py:241` 的 `PLACEHOLDER_CODES`）与跨层未覆写 `code` 的子类（如 `src/application/skills/frontmatter.py:46` 的 `FrontmatterParseError`——继承根类占位 `EXCEPTION_000`，`base_exceptions.py:82`，会随 import 顺序漂移）；**禁止**按「无子类」过滤——17 个带真实数字码的具体中间基类（`ConfigurationError`、`ThirdPartyError`、`ExecutionError` 等）本身可抛；按 `_get_http_status` 的同款规则（精确类型 → `issubclass` 回退 → 未映射按 500）判定映射到 5xx 并取其 `code`），由组合根（已有从该模块导入的先例——`build_domain_error_response` 的导入点）在装配 `health_dashboard_service` 时调用并以 `frozenset[str]` 注入；聚合服务只做「`by_code` 的键 ∈ 集合」求和，DTO 不变量降为 `0 <= server_errors <= total`

- **DC-26 数据段读取的时间预算（代码审查 Round 1 新增）**：探测有 2 秒预算（DC-6）而数据段读取原先没有——账本聚合、发件箱两读、死信读、Agent 枚举与评估快照读都无上限（asyncpg 建连缺省 60 秒且无命令超时、`pool_timeout` 30 秒、Redis 未设建连超时）：依赖冻结或网络黑洞时探针已判 `timeout`，仪表盘请求本身却挂到上游超时——降级只对异常生效、对挂起无效，仪表盘恰在故障时失去作用。方案：`DashboardPolicy.section_timeout_seconds = DEFAULT_PROBE_TIMEOUT_SECONDS`（2 秒——同一故障面同一预算，快照最坏时延界 ≈ 探测预算与段预算的较大者再加汇总开销）；`_traced_section` 以 `asyncio.wait_for` 包裹四个数据段，超时按不可用降级（`UNCODED:TimeoutError`，DC-18 口径）；组件段豁免（逐探测已有超时权威——等值预算下外层定时器先注册先触发，会抢在六个探测结果汇总之前取消 gather）；`events` 段按子源计（两个 PostgreSQL 子源读共享同一截止时刻，进程内的异常计数子源不占预算——保住 AC-12「三个子源各自容错」：PG 挂起时错误计数仍在）。对标：Kubernetes 探针 `timeoutSeconds`（缺省 1 秒）、Consul 健康检查 `Timeout`、Prometheus blackbox `module.timeout`——「健康检查自身必须有时间上限」是监控系统的通行前提；Spring Boot Actuator 的 `HealthIndicator` 无内建超时是其在册缺口（spring-projects/spring-boot#4391 以 declined 关闭、后台线程方案另立 #43449），本方案取「按不可用降级」（与「拿不到数据不报绿」同向）。已知权衡：预算只对 `agents` / `tokens` / `events` 三段有观测面（`latency` / `cache` 是进程内同步读）；评估闸上排队的时间计入 `agents` 段预算（有界优于堆积）；PG 池被占满超过 2 秒时（业务请求或仪表盘自身的并发）`tokens` / `events` 两段降级，且 PostgreSQL 探测在预算内取不到连接——关键组件判 `timeout`、系统状态为 `unhealthy`（探测度量的是「本进程能否在预算内取到连接并完成 `SELECT 1`」这一实例级信号：池饱和与服务器不可达同为 `timeout`、不可区分，池饱和度指标见 OD-24——代码审查 Round 3 订正，此前只写「翻为可见的降级」）。评估闸的上限与触发阈值（代码审查 Round 2 补）：闸 16——排队时延下界 ≈ 构建数 × 读取数 × RTT ÷ 闸（真实服务探针的 make-span 比下界高约两成），20 路并发 × 200 Agent × RTT 5ms 约 1.56 秒、在预算内；RTT 超过约 6ms 时 20 路满载开始降级（公式保守值——实测起点在 RTT 7~8ms，代码审查 Round 3）

### 设计要点（实现须遵守）

- **聚合服务的依赖捕获**：`HealthDashboardService` 是 SINGLETON，捕获两个 SCOPED 依赖（`agent_repository`、`snapshot_repository`）——`clear_scoped()` 生产未接线，SCOPED 与 SINGLETON 行为等价（`resolver.py:253`）；注册块上方写明该声明注记（`composition_root.py` 的 6-8 `executive_view_service` 注册块注释先例）
- **工厂住 `src/infrastructure/config/`**：组合根零私有函数纪律——`build_latency_metrics`、`build_token_usage_ledger`、`build_llm_usage_recorder`、`build_component_probes` 四个工厂放配置模块，组合根只装配；`build_*` 签名带 `resolver` 形参（`spec.impl(resolver=self)` 约定）
- **记录器的单一捕获点**：记录器自身不吞异常；`LitellmLLMClient` 在调用记录器处捕获一切异常并记一条警告——捕获点唯一，单测断言才有判别力
- **入账失败不影响主链**：账本写失败 → 警告日志；LLM 调用的返回值与异常不变；等待上限 1 秒（DC-20）——池耗尽时最多多等 1 秒；`wait_for` 超时后内层任务被取消并等待其清理完成——`session_context` 的 `finally` 关会话、池回收连接（对真实测试库实测无泄漏）
- **`error_code` 单值**：口径见 DC-18（响应不含原始消息与堆栈）
- **探测 `detail` 脱敏**：只写 `timeout`、异常类名、`check_failed` 或 `http_<状态码>`；日志同样不得输出连接串与口令；探测失败时聚合服务以 WARNING 记组件名与 `detail`（既有 `health_check()` 失败时不留任何服务端痕迹）
- **探测管线失败的兜底不报绿**（代码审查 Round 1）：单个探测已把超时与一切异常映射为结果条目；探测管线自身失败（适配器违约返回畸形结果）时组件段兜底对全部探测各给一条 `unhealthy` 条目（失败类别取异常类名）——关键组件在列即 `unhealthy`（宁红勿绿）。追踪上下文管理器进入/退出抛错属追踪通道自身故障（`PhoenixTracer.create_span` 的装配段已守卫），不为其加兜底
- **RabbitMQ 探测的连接关闭加屏蔽并显式保活**（代码审查 Round 1）：关闭任务 `ensure_future` 后登记进模块级集合（完成回调移除）再 `await asyncio.shield(task)`——事件循环只持任务的弱引用，裸 `shield` 在外层超时后关闭任务可能被回收（连接未关完）；外层放弃等待后关闭任务的成败不再有调用方接收：失败由完成回调取回并留一条只含类名的 WARNING（代码审查 Round 3）
- **MinIO 探测的 HTTP 客户端以 `trust_env=False` 构造**（代码审查 Round 1）：不读环境变量里的代理配置，与 minio-py 缺省客户端（不读代理环境变量）同口径——探测与被探测的真实路径一致，否则设了 `HTTP_PROXY` 而 MinIO 主机不在 `NO_PROXY` 的环境里会经代理误判
- **`list_all` 不用 `KEYS`**：`scan_iter(match=…, count=1000)`（缺省步进是 10——全库约 1.8 万键时实测数百毫秒，`count=1000` 约 8~16 毫秒）+ pipeline `hget`；`limit` 是有效 Agent 数上限，排序、200 截断与计数在聚合服务——计数在截断之前；`hget` 得 None 是键已过期，静默跳过；`SCAN` 返回的重复键保序去重（Redis 在键空间 rehash 期间可返回重复元素，redis-py 的 `scan_iter` 不去重——不去重会令条目与两个计数重复）
- **账本写入是纯 `INSERT`**：一次调用一行；`cost_cny` 以 `Decimal(str(round(value, 6)))` 绑定，读出转 float（求和以 `Decimal` 进行）；聚合在查询侧——`date_trunc('hour', occurred_at AT TIME ZONE 'UTC')` × `model` × `route_type`，合计由仓储对桶逐列求和（单条聚合查询，访问路径 `ix_token_usage_log_occurred_at`；`date_trunc` 结果是 naive 的 UTC 时刻——仓储读回后 `.replace(tzinfo=UTC)`）
- **窗口补零**：`trend` 的 24 个小时桶中无数据的小时补 0——响应形状恒定，便于前端直接绘图
- **账本恰 1 次聚合查询**（DC-21）：窗口 `[min(month_start, trend_start), now)`；`month` 与 `by_model`（按 `model` × `route_type` 合并小时桶）取 `hour_start >= month_start` 的桶，`today` 取 `hour_start >= today_start` 的桶，`trend` 以 `now` 截断到小时为末槽生成 `token_trend_hours` 个小时槽（缺省 24，槽数与起点由策略派生——DC-21），取 `hour_start >= trend_start` 的桶**先按 `hour_start` 累加合并**（不同模型与路由类型的桶进同一点）再填槽补零（无数据的小时补 0；`now` 恰为整点时末槽由补零产出）——**不是结果列表的末 24 项**（非月初日查询窗口是整月，末 24 项可能早于 `trend_start`）；`month`/`today`/`by_model` 一律由桶过滤后重算，**不得取 `summary.totals`**——非月初两者恰好相等，月初第一天 `totals` 含上月经细。`start == end` 的合法空窗只是 `TokenUsageQuery` 契约：仪表盘路径在默认 `token_trend_hours=24` 下窗口起点恒早于 `now`（≤ `current_hour − 23h`）；仅当 `token_trend_hours == 1` 且 `now` 恰为月初整点 `00:00:00Z` 时 `start == end` 返回零桶，与 `TokenUsageQuery` 契约闭环
- **账本会话独立**：`record` 与 `query` 都走注入的 `session_factory` 的短事务，不并入请求事务（用量不随请求成败回滚）——集成测试因此按唯一模型名定向清理，不能依赖事务回滚
- **发件箱与死信读面走独立会话**：本 Story 新增的三个 PG 读（`count_by_status`/`oldest_pending_at`/`count_pending`）在注入了 `session_factory` 时（组合根恒注入）始终经它走独立短只读会话，不并入请求事务（共享请求 session 时一次 SQL 级错误会连坐其余读、并令会话中间件的 `commit()` 把 200 变 500）；无工厂时回退请求 session——与 `save()` 的优先级相反，保三处存量无参构造用例零改动（其中 `test_integration_outbox_termination.py:106-121` 依赖请求 session 读到未提交行）；只给新增读方法这一形态，`save`/`enqueue`/`dequeue` 等既有方法的会话形态不动
- **年龄只在服务里派生**：`oldest_pending_at()` 返回时间戳，聚合服务以单时间锚（`clock`）计算年龄——与 `generated_at` 同锚，并以 `max(0.0, …)` 钳位（并发插入与时钟偏斜可令最老待发布行晚于锚——不得抛 242）
- **异常键拆码**：`collect_as_dict()` 的键是「异常类型」或「异常类型:异常码」，服务按首个冒号拆分；无码归 `UNCODED`；`total` 由 `by_code` 求和；`server_errors` 是属于注入的 `server_error_codes` 集合的码之和（DC-25）
- **`count_by_status` 是全表分组（O(N)）**：`cleanup_old_published_records` 在 `src/` 内没有调用方，`event_outbox` 无界增长——本 Story 不加过滤或限制，登记 OD-17（触发条件：表行数达十万级或该查询超出性能预算）
- **CLI 载荷**：`monitor --format json` 取响应模型的 `model_dump(mode="json")`（DC-23）；摘要行在控制器内摊平为扁平字典（表格格式化器对嵌套值只做 `str()` 展平）；进程本地的三项不进摘要
- **DTO → 响应模型**：以 `model_validate(dto, from_attributes=True)`（嵌套 frozen dataclass）或逐字段映射实现，二者选一；契约测试锁定 JSON 形态
- **不代写 Gauge**：聚合服务不调用 `metrics.record_sessions` 等 Gauge 写方法（查询面零副作用）；存量 Gauge 无写入方的现状归 7-3-OD-11
- **评估快照读取有界并发**（代码审查 Round 1 订正、Round 2 重标定上限）：至多 200 次 `load`，以进程级并发闸限并发——Redis 池非阻塞，无界 `gather` 在键多时会立即抛 `Too many connections`，而评估读超限会被快照存储吞成 None 分数（段仍可用，静默空分）。并发闸**按事件循环分**：模块级登记表存「事件循环 → 闸的弱引用」，同一循环内在途的构建共享一个闸，无构建在途时闸随最后一个持有者回收（被争用过的 `Semaphore` 强引用其事件循环，值若存强引用则已关闭的循环永不回收）。原口径「跨请求总量由网关限流兜底」不成立——网关是令牌桶，限速率不限并发。**上限 16**（Round 2：原 8 是按「每次构建 8 路」的旧语义取的）随两侧预算双向标定：①被保护资源的预算——单次构建 = 闸 + 组件探测 PING 1 + Agent 枚举 SCAN 1 = 18，落在仓内部署模板的池上限内（`deploy/redis/.env.example` 的 20——该模板当前未被任何 compose 引用，不变量锚的是仓内文档化的最保守池口径，应用的实际池上限以运行环境为准（代码审查 Round 4）；代码缺省池上限为 100）；N 路并发满载须 `2N + 闸 ≤ 池上限`（模板池 20 下 N ≤ 2、池 100 下 N ≤ 42）；②调用方的时延预算——排队时延下界 ≈ 构建数 × 读取数 × RTT ÷ 闸（真实服务替身探针的 make-span 比下界高约两成）。量化表（20 路并发 × 200 Agent，缺省 2 秒段预算；**设计依据·替身探针·乐观下界**——RTT 以 `asyncio.sleep` 模拟，不含连接获取、序列化与 Redis 单线程执行开销，真实链路满载证据不可得）：RTT 1ms → 闸 8 / 16 / 32 / 48 均 0/20 降级（0.71 / 0.44 / 0.28 / 0.22 秒）；RTT 5ms → 6/20、0/20、0/20、0/20（2.06 / 1.46 / 0.79 / 0.59 秒）；RTT 50ms → 19/20、17/20、14/20、11/20（均约 2.02 秒——慢链路上的 20 路满载不因加大闸而得救：200 次 × 50ms × 20 路 ÷ 48 ≈ 4.2 秒 > 预算）。闸 16 的降级起点实测在 RTT 7~8ms（7ms → 0/20、1.95 秒；8ms → 2/20、2.01 秒）——下文的「约 6ms」是公式保守值（2 秒 × 16 ÷ (200 × 20 × 1.25) = 6.4ms）。表为 Round 3 复跑补全的 12 格（Round 2 首测 5 格，同格数字相差 1~2 个请求、0.1 秒量级属抖动）。取 16 而非 32：32 令单次构建在 ≥ 32 个带评估的 Agent 时评估读 32 + PING 1 = 33 超出模板池 20，把「慢 Redis 下的可见降级」换成「小池部署下的静默空分」；取 16 而 8 不取：RTT ≥ 5ms 的 Redis 在 20 路并发满载下 35% 请求的 `agents` 段超时降级。守护：单测的字面锁、两级连接预算不变量与时延侧算术不变量（乘实测放大系数 1.25——系数按闸 16 标定，闸值上调须重标）
- **`gather` 结果扫描**：`return_exceptions=True` 会把子任务的 `CancelledError` 当失败结果收进列表——全部三类 `gather(return_exceptions=True)`（六段、六探测、评估快照）返回后统一扫描，遇 `CancelledError` 立即 `raise`；段级与子源级 `except` 只捕获 `Exception`
- **数据段读取的时间预算**（DC-26，代码审查 Round 1）：`_traced_section` 以 `asyncio.wait_for(build(), section_timeout_seconds)` 包裹 `agents` / `latency` / `tokens` / `cache` 四段，超时落既有段级容错（`error_code` 为 `UNCODED:TimeoutError` 并记一条 WARNING）；组件段豁免（等值预算下外层定时器先注册先触发，会抢在六个探测结果汇总之前取消 gather——评审员复刻实测 20/20 次）；`events` 段自带子源级预算——两个 PostgreSQL 子源读各自 `wait_for` 且共享同一截止时刻（`_before` 把余量不超过一个时钟分辨率取 0、否则取满余量，交给 `wait_for`——预算耗尽后读不发起并抛 `TimeoutError`），异常计数子源是进程内同步读、不占预算。已知权衡：预算只对 `agents` / `tokens` / `events` 三段有观测面；评估闸上排队的时间计入 `agents` 段预算（慢 Redis × 20 路并发 × 满载 Agent 时后到请求的 `agents` 段可能被判超时降级——有界优于堆积）；PG 池被占满超过 2 秒时 `tokens` / `events` 两段降级，且 PostgreSQL 探测在预算内取不到连接——关键组件判 `timeout`、系统状态为 `unhealthy`（实例级信号：池饱和与服务器不可达不可区分，详见 DC-26——代码审查 Round 3）。`_before` 以时钟分辨率为耗尽阈值——事件循环的定时器可提前至多一个分辨率触发，粗时钟平台上极小正余量会令 `wait_for` 先启动读再取消，按阈值钳 0 即不发起读（代码审查 Round 2；Round 3 去掉显式抛内置异常；Round 4 把「余量减一个分辨率」改为阈值钳 0——减了会在粗时钟平台把「先启动再取消」的窗口由 (RES, RES+δ) 扩成 (RES, 2×RES)）
- **`server_error_codes` 由组合根经公开辅助派生**：`exception_handlers.py` 增公开纯辅助 `get_server_error_codes()`（与映射表和 `_get_http_status` 同模块——规则单一真源；过滤规则见 DC-25：占位码与未覆写 `code` 者排除、有子类的具体异常不排除），组合根调用后以 `frozenset[str]` 注入聚合服务；application 层不得 import 该映射表（DC-25）；这是对既有文件 `exception_handlers.py` 的增量改动（File List 已列）

### 范围边界

| 面 | 在本 Story 内 | 不在本 Story 内（归宿） |
|----|---------------|--------------------------|
| 触点 | REST `GET /api/v1/system/dashboard`；CLI `sisys system health` 与 `monitor` | 浏览器页面、Grafana 看板（OD-1）；`sisys system auth/route/audit query`、`sisys system config show` 与 `sisys config` 命令族（interface-design §4.3.7 的其余命令——`7-1-DF2` 剩余部分，顺延） |
| 数据源 | 六个基础设施组件探测；Agent 状态与评估分数；真实 Token 与成本；检索延迟；缓存命中率；发件箱积压、死信待处理数与异常计数 | 云端 LLM 可用性（OD-5）；事件处理成功率与消费者滞后（OD-6）；可用性比率与连续失败计数（OD-7）；缓存命中延迟分位数（OD-8）；请求级 RED 指标（OD-9）；连接池饱和度等 USE 指标（OD-24） |
| 存储 | 一张逐次调用明细表、死信表首次入迁移链（两条迁移 `019`/`020`）；无配置项变更 | 成本明细与发件箱行的保留清理（OD-15、OD-17）、按 Agent/任务/租户的 Token 归因（OD-3）；部署面（compose、k3s、Prometheus 接线——7-3-OD-13） |
| 事件 | 零事件 | 事件消费基建（`deferred-work.md:170` 锚位，不触发） |
| 进程级状态 | 滑动窗口、缓存计数、异常计数如实呈现（本进程） | 跨进程/跨副本聚合（OD-19） |
| Agent 状态 | 枚举、健康映射、评估分数与计数的承载面 | 状态迁移的生产写方（OD-18） |
| 既有代码 | 两个检索服务与 LLM 客户端各加一个可选依赖；`AgentRepository` 加一个方法；`OutboxRepository`、`DeadLetterQueue`、`ExceptionMetricsPort` 各加读方法；网关路由表加一条规则；`exception_handlers.py` 增公开纯辅助 `get_server_error_codes()`（代码审查 Round 5 补录） | `MetricsPort` 迁层与扩面（7-3-OD-11）；独立就绪探针（7-3-OD-13）；`equilibrium_security` 路由挂载（`7-2-DF3`）与 Story 1-12 的安全监控仪表盘（等保接线专项） |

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
| 9 | 超时值 | LLM 调用超时 600 秒、单轮 30 秒等与本 Story 无交集 | 探测超时 2 秒、RabbitMQ/MinIO 探测内层超时 0.8 倍、账本入账等待上限 1 秒、P95 样本下限 20、数据段读取预算 2 秒（代码审查 Round 1，DC-26）（均 Story 自定） | ➕ 架构扩展 | 归 OD-10 |
| 10 | 依赖版本 | OpenTelemetry 追踪（§2.5） | 零新增运行时依赖 | ✅ | |
| 11 | 积压降级阈值 | 无对应条目 | 死信待处理数大于 0 即降级；最老待发布行年龄超过 300 秒即降级（AC-12） | ➕ 架构扩展 | Story 自定口径，归 OD-10 |
| 12 | CLI 命令响应延迟 | CLI 命令响应延迟 P95 <1s（MVP），§1.4 L181；prd NFR-IF-01 限定 document/tool/agent/plan/checkpoint/archive 六模块（`prd.md:2553`） | `sisys system health/monitor` 的框架开销归 7-1 的 NFR-IF-01 口径；真实构建耗时与 REST 同源（AC-9 的 P95 < 500ms）；故障态的探测超时不计入 P95 | ➕ 架构扩展 | 同 7-1 的 OD 注记，不新增指标 |
| 13 | 云端模型路由占比 | ≥60%（MVP），§1.4 L179 | `by_model` 按 `route_type` 拆分——占比是它的原始读面 | ➕ 架构扩展 | 占比计算不在本 Story（前端由 `by_model` 派生），归 OD-21 |
| 14 | Token 成本节省 | ≥30%（MVP），§1.4 L180 | `cache.estimated_tokens_saved` 是原始值 | ➕ 架构扩展 | 比率不在本 Story，归 OD-21 |
| 15 | 运维监控告警阈值 | Token 超预算 20%、LLM 调用延迟 P95 > 10s、检索延迟 P95 > 800ms（`prd.md:1137-1140`、interface-design §16.2） | 检索延迟以 `within_target` 承载；其余不做 | ➕ 架构扩展 | 仪表盘是拉取式、不含告警；归 OD-21 与 OD-7 |
| 16 | 聚合查询延迟 | 成本聚合查询 P95<100ms（1-19 `:27`） | 账本 `query` 单次耗时 < 100ms（AC-4 集成断言） | ✅ | 同口径承接 |

### 最新技术要点（规范依据）

| 要点 | 结论 | 来源 |
|------|------|------|
| Python 客户端的分位数 | `Summary` 不在客户端计算分位数；`Histogram` 只暴露桶计数、`_sum`、`_count`——分位数在 PromQL 查询里算（`histogram_quantile`）。进程内实时分位数必须自算 | [prometheus/client_python Histogram](https://prometheus.github.io/client_python/instrumenting/histogram/)、[Prometheus Histograms and summaries](https://prometheus.io/docs/practices/histograms/)（2026-12-08 查证） |
| `Histogram` 构造与缺省桶 | `Histogram(name, documentation, labelnames=(), namespace='', subsystem='', unit='', registry=REGISTRY, buckets=DEFAULT_BUCKETS)`；锁定版（0.21.1）的 `DEFAULT_BUCKETS` 是 15 元组：`.005, .01, .025, .05, .075, .1, .25, .5, .75, 1.0, 2.5, 5.0, 7.5, 10.0, inf`——`INF` 是元组的末位元素而非构造时追加 | 同上 + 锁定版源码实测（`prometheus_client/metrics.py`） |
| OTel 语义约定 | `http.server.request.duration`（Histogram，单位 `s`，Stable）的 ExplicitBucketBoundaries 为 `[0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10]`——与 Python 客户端缺省桶的有限部分逐值相同（客户端多一个末位 `INF`；锁定版 `opentelemetry-semantic-conventions` 包不含桶边界常量，对账值须在测试内以字面量镜像）；本 Story 的操作级延迟直方图沿用该边界与「秒为单位」的命名惯例（`sisys_operation_duration_seconds`） | [Semantic conventions for HTTP metrics](https://opentelemetry.io/docs/specs/semconv/http/http-metrics/)（2026-12-08 查证） |
| OTel 全局 provider 的 Once 闩锁 | 1.44.0 的 `set_tracer_provider` 经 `_TRACER_PROVIDER_SET_ONCE.do_once`——单复位变量不恢复 re-set 能力，须双复位（`PhoenixTracer.reset_for_testing`） | 仓内实证：`src/infrastructure/monitoring/otel_config.py:315-353`、5-7 R1 批 K2 |
| 健康端点的信息披露分级 | 探针端点匿名只返回顶层状态；组件级细节须授权角色可见（`show-details=when-authorized` + roles） | [Spring Boot Actuator — Endpoints](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html)、[Should the Actuator health endpoint show details?（Safeguard.sh）](https://safeguard.sh/resources/blog/spring-boot-actuator-health-show-details)（2026-12-08 查证） |
| LLM 成本的记账粒度 | LiteLLM 把每次请求的成本、模型、tokens、metadata、request id 逐条写入 PostgreSQL 的 `LiteLLM_SpendLogs`，经 `/spend/logs` 读取；明细默认无限增长，官方另提供保留期配置 | [LiteLLM — Spend Tracking](https://docs.litellm.ai/docs/proxy/cost_tracking)、[LiteLLM — What is stored in the DB](https://docs.litellm.ai/docs/proxy/db_info)、[LiteLLM — Maximum Retention Period for Spend Logs](https://docs.litellm.ai/docs/proxy/spend_logs_deletion)（2026-12-08 查证） |
| 用量看板的日界时区 | AWS Cost Explorer 的日桶固定 UTC；OpenAI Usage Dashboard 固定 UTC；Stripe 的图表用账户时区而导出用 UTC——同一数据两个视图对不上（反例） | [AWS — Explore your data in the Billing and Cost Management console](https://docs.aws.amazon.com/cost-management/latest/userguide/bcm-lite-ce-exploring-data.html)、[OpenAI Help Center — Reviewing API usage and costs](https://help.openai.com/en/articles/10478918-reviewing-api-usage-and-costs)、[Stripe — Analytics](https://docs.stripe.com/billing/subscriptions/analytics)（2026-12-08 查证） |
| 运维看板的必备信号 | RED 方法 = Rate / Errors / Duration；SRE 四大黄金信号 = 延迟 / 流量 / 错误 / 饱和；事件驱动系统的看板须含队列深度、最老消息年龄与死信深度；事务发件箱的对应指标 = 待发布行数与最老未发布行的年龄，年龄比计数更可操作 | [The RED Method（Tom Wilkie，GrafanaCon EU 2018）](https://grafana.com/files/grafanacon_eu_2018/Tom_Wilkie_GrafanaCon_EU_2018.pdf)、[Google SRE Book — Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems)、[Queue Depth as an Early Warning System](https://medium.com/@mark.w.1987/queue-depth-as-an-early-warning-system-reading-message-queues-before-they-become-incidents-fb31bbee4a42)、[WarpStream — Kafka consumer lag is the wrong metric](https://www.warpstream.com/blog/the-kafka-metric-youre-not-using-stop-counting-messages-start-measuring-time)（2026-12-08 查证） |
| aio_pika 短连接 | `aio_pika.connect(host, port, login, password, virtualhost, timeout=…)`；探测用 `connect`（非发布器的 `connect_robust`），用毕即关；`timeout` 以 `asyncio.wait_for` 包裹建连，`connection.ready()` 在其外 | 锁定版 aio-pika 9.6.2 签名与 `aio_pika/abc.py` 的 `connect` 源码实测（依赖库文件）；仓内用法 `src/infrastructure/messaging/rabbitmq_publisher.py:45-51` |
| MinIO 健康检查端点 | MinIO 暴露免认证的健康检查端点：`/minio/health/live`（存活——200 即在线）、`/minio/health/cluster`（写 quorum——200/503）、`/minio/health/cluster/read`（读 quorum）、`?maintenance=true`（维护态检查）；端点只返回状态码、不暴露其他数据；文档注明探针只能证明探测方可达，不能证明节点在线 | [MinIO — Healthcheck API](https://minio.community/community/minio-object-store/operations/monitoring/healthcheck-probe.html)（2026-12-08 查证）；部署镜像 `RELEASE.2025-09-07` |
| `AsyncSession` 不允许并发语句 | SQLAlchemy 的 `AsyncSession` 非并发安全——连接尚未建立时并发 execute 抛 `InvalidRequestError: This session is provisioning a new connection; concurrent operations are not permitted`；共享会话的读必须串行 | 仓内只读探针实测（间歇复现） |
| nearest-rank 分位数的样本下限 | `ceil(0.95 × n) = n` 对一切 n ≤ 19 成立——P95 恒等于最大值；以 P95 作判据须设样本下限（本 Story 取 20） | 定义直接推得（单测全量枚举） |
| Prometheus 的端点安全模型 | Prometheus 假定不可信用户能访问 HTTP 端点、指标不被视为机密，靠网络隔离而非端点认证（「should not be exposed to publicly accessible networks」「metrics are not considered secret」） | [Prometheus — Security model](https://prometheus.io/docs/operating/security/)（2026-12-08 查证） |

### 项目结构说明 Project Structure（本 Story 相关面）

```
src/
├── composition_root.py                       # 端口注册（七个新注册端口 + 六处既有注册增注）
├── domain/
│   ├── ports/
│   │   ├── component_probe.py                # 组件探测基础端口 ⭐（R1）
│   │   ├── latency_metrics.py                # 延迟度量基础端口 + 操作名常量 ⭐（R1）
│   │   ├── token_usage_ledger.py             # Token 用量账本基础端口 ⭐（R1）
│   │   ├── agent_repository.py               # 追加 list_all（v1.1.0）与枚举上限常量 LIST_ALL_MAX_LIMIT（代码审查 Round 5）
│   │   ├── outbox.py                         # 追加 count_by_status / oldest_pending_at（v1.1.0）
│   │   └── dead_letter_queue.py              # 追加 count_pending（为该 Protocol 首次注册端口）
│   ├── entities/agent.py                     # Agent.fail() 的写方契约注记（既有文件——代码审查 Round 3）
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
│   │   ├── component_probes.py               # 三类探测适配器（连接管理器 / RabbitMQ / MinIO HTTP）⭐
│   │   └── exception_metrics_adapter.py      # 补 collect_as_dict 委托
│   ├── messaging/
│   │   ├── inmemory_dead_letter_queue.py     # 补 count_pending（isinstance 联动点）
│   │   └── outbox/
│   │       ├── outbox_repository.py          # 补 oldest_pending_at 与两读方法的独立只读会话（工厂优先）
│   │       ├── inmemory_outbox.py            # 补两读方法
│   │       └── postgres_dead_letter_queue.py # 构造器补可选 session_factory + count_pending 独立会话（工厂优先）；模型迁出后 re-export
│   ├── storage/
│   │   ├── postgresql/
│   │   │   ├── models/token_usage.py         # TokenUsageLogModel ⭐
│   │   │   ├── models/dead_letter_queue.py   # DeadLetterQueueModel 自独立 Base 迁入 ⭐
│   │   │   ├── models/__init__.py               # 导出两个新模型（既有）
│   │   │   └── repository/token_usage_ledger_repository.py   # PostgreSQLTokenUsageLedger ⭐
│   │   └── redis/redis_agent_repository.py   # list_all
│   └── external_services/llm/litellm_llm_client.py   # 可选依赖 usage_recorder + 捕获
├── interfaces/
│   ├── api/health_dashboard.py               # 路由 + 响应模型 + admin 门 ⭐（R4）
│   ├── api/exception_handlers.py             # 新增 get_server_error_codes（既有）
│   └── cli/
│       ├── main.py                           # 挂载 system 组
│       ├── commands/system_commands.py       # health / monitor ⭐
│       └── controllers/system_controller.py  # ⭐
└── entrypoints/api_app.py                    # 挂载仪表盘路由

deploy/postgresql/alembic/versions/019_token_usage_log.py   # ⭐ 逐次调用明细表 + occurred_at 索引
deploy/postgresql/alembic/versions/020_dead_letter_queue.py   # ⭐ 死信表首次入迁移链
docs/api/openapi.yaml                                         # /system/dashboard + 响应 schema 族
docs/architecture/architecture.md                               # 文档同步（Task 0 Subtask 0.5）
docs/architecture/interface-design.md                          # 文档同步（Task 0 Subtask 0.5）
_bmad-output/implementation-artifacts/deferred-work.md          # 台账落档（Task 0 Subtask 0.8）
```

（⭐ 为本 Story 新增；其余为既有文件的增量改动。完整四层目录见 `architecture.md` §13。）

### 回归面清单（必然受影响的既有资产——实现时逐项同步）

| 既有资产 | 影响 | 处置 |
|----------|------|------|
| `tests/unit/interfaces/api/test_app.py`（`:163-224`） | 新端点必须进认证矩阵，否则对账用例红 | `_PROTECTED_OPERATIONS` 增 `("GET", "/api/v1/system/dashboard")`（保持字典序位置） |
| `tests/unit/domain/services/test_gateway_route_policy.py`（`:203-207`） | 具名规则计数被锁 | 规则总数 11 → 12（具名 10 → 11）；用例改名并同步 docstring |
| `tests/contracts/test_port_contract_agent_repository.py`（`:53`、`:69-70`） | 端口方法集与版本被锁 | `REQUIRED_METHODS` 增 `list_all`、版本 `v1.1.0` |
| `tests/contracts/test_port_contract_repositories.py`（`:176-181`） | `TestOutboxRepository.REQUIRED_METHODS` 锁四个方法（`hasattr`） | 增 `count_by_status` 与 `oldest_pending_at` |
| `tests/unit/infrastructure/messaging/test_idempotency_retry.py`（`:245-248`） | `isinstance(InMemoryDeadLetterQueue(), DeadLetterQueue)` 按方法存在性判定 | `InMemoryDeadLetterQueue` 一并实现 `count_pending`（async 签名）——漏了必红（事实 30 的联动点） |
| `test_postgres_dead_letter_queue.py`、`test_exception_metrics_adapter.py` | PG 死信与异常适配器追加读方法 | 只追加用例 |
| `tests/unit/domain/ports/test_outbox_repository.py`、`tests/integration/test_integration_layer_collaboration.py` 的发件箱替身；`test_event_bus_architecture.py:79-88` | 显式继承 `OutboxRepository` 但无 `isinstance` 判定；后者只查 `save` 签名 | 零改动（事实 30） |
| `tests/unit/architecture/test_arch_api_gateway.py`（`:240-272`） | admin 门双向对账自动纳入新端点 | 零改动——新增规则与路由级判定同时到位即绿；只加规则不加判定必红 |
| `tests/unit/architecture/test_arch_rest_api.py` | 7-2 的认证依赖三写法检测器只遍历其冻结的 `_ENDPOINT_MATRIX`（`:26-53`），新路由文件不在矩阵内——不会自动纳入 | 零改动全绿；新路由的认证依赖由本 Story 的架构测试（Subtask 9.2）自带 AST 断言，运行时防线是 `test_app.py` 的认证矩阵 |
| `tests/contracts/test_api_contract_rest_api.py`（`:186-198`、`:430-433`） | `_REST_FAMILY_PREFIXES` 不含新端点 | 零改动——新端点的契约防线由本 Story 的契约测试自带 |
| `tests/contracts/test_api_contract_api_gateway.py`（`:135-140`） | `test_component_responses_not_attached_per_operation` 扫描全文件操作响应，禁止 `$ref: '#/components/responses/...'` | 零改动——`/system/dashboard` 的 401/403 采用内联 response 对象 + `$ref: '#/components/schemas/DomainErrorResponse'` |
| 两个检索服务的存量单测、`test_port_contract_search_services.py`、`test_port_contract_layered_retrieval.py` | 构造器追加可选依赖 | 零改动——关键字构造（尾部追加 keyword-only 可选参数对位置参数构造同样兼容）与契约断言不受影响；只追加用例 |
| `test_litellm_llm_client.py`、`test_port_contract_llm_client.py` | 客户端追加可选依赖 | 零改动——只追加用例；版本不动（`test_port_contract_llm_client.py` 对其版本只断言非空） |
| `tests/contracts/test_port_contract_unified_cli.py` | 7-1 的 12 命令 / 13 消费对口径 | 零改动——其对象是 7-1 的 AC-5 表；本 Story 的消费对在新契约文件守护 |
| `tests/unit/interfaces/cli/test_cli_framework.py` | 六模块可见断言为非排他 | 零改动 |
| `tests/contracts/test_event_channel_mapping_report.py`（`:25`）等事件守护 | `_FROZEN_EVENT_COUNT = 56` | 零改动全绿（零事件证据） |
| 追踪族（5-7/5-8/5-9 的单测、集成、验收） | `SpanNames`/`SpanAttributeKeys` 增键、全局 provider 纪律 | 零改动全绿——唯一例外是 `test_tracing_decorator.py` 追加新键字面断言；只增不改既有键；本 Story 验收文件自带双复位 |
| `docs/architecture/architecture.md`（全文 CRLF） | 文档同步 | Edit 工具保留原换行形态；`git diff --check` 把 CR 报成尾随空白属误报 |
| `architecture.md:155-160`（infrastructure→application 的表述） | 与强制契约不符的存量漂移 | 不随本 Story 清理（事实 26）；本 Story 以 `.importlinter` 为准 |
| `tests/contracts/test_port_contract_application.py` 的 `TestExceptionMetricsPort`（`:301-329`） | 端口升 v1.1.0 并追加读方法 | 零改动——该测试类对版本只断言非空（`:327`） |
| `tests/unit/interfaces/api/test_exception_handlers.py` | 增 `get_server_error_codes()` 的派生单测（DC-25） | 只追加用例 |
| `tests/unit/architecture/test_sqlalchemy_architecture.py`（`:15-25`、`:27-41`） | 对 `src/domain/**/*.py` 做不区分大小写的全文子串扫描（`sqlalchemy`、`from/import src.infrastructure`） | 零改动——新增 domain 文件的 docstring 与注释避开这些字样即绿 |
| `tests/acceptance/test_acceptance_event_messaging_refactor.py`（`:117-133`） | 在测试专用 schema 手写 SQL 建死信表并 `SET search_path` | 零改动——模型迁入共享模型包不改变其建表与查询路径 |
| `test_all_models_have_tests`、`test_alembic_migration_syntax`（`test_sqlalchemy_architecture.py:43-69`） | 算差集无断言、扫描不存在的目录——失效守护 | 零改动（知悉注记：迁移语法实际由集成测试的建表兜底与临时库往返承载） |

### 前一个故事学习经验 Lessons Learned from Previous Story

**来源:** [Story 7-3-api-gateway-unified-entry](./7-3-api-gateway-unified-entry.md)（五轮审查收敛）、[Story 7-2-rest-api-interface](./7-2-rest-api-interface.md)、[Story 7-1-cli-command-interface](./7-1-cli-command-interface.md)

**关键学习/Key Learnings:**
- **「已实现未接线」是 dev 后审查的 P0 形态**（Epic 4 教训，7-3 以链路接线断言清单落实到 Task 11）：登记面完整不等于运行面接线——本 Story 的每条接线都配了不经旁路的端到端证据（真实检索后样本 +1、真实 LLM 调用后 calls +1、InMemory 导出器里的 span）
- **恒真断言的两类新形态**（7-3 Round 2~5）：守护正则自身永不匹配、失败路径在成功路径上不可达——本 Story 的每个守护验证器配内存样本自检；「X 失败时不得 Y」类用例（入账失败不影响返回、span 不可用不影响构建）落码后必做变异
- **验收模板只取其形不取其瑕**：模板 `test_acceptance_postgresql_relational_layer.py` 的 AC-1~AC-5 多数步骤体是 `pass`——本 Story 承其结构（`@scenario` 显式绑定、按 AC 分节、fixture 按名注入）并禁 `then` 占位
- **测试文件命名不带故事编号**（4-1c 裁定）——epics 的名义文件名在「测试分类与归属」注记中映射到功能性命名
- **集成测试的计数断言用手写薄包装与哨兵**（用户裁定 2026-12-08）——其余计数照此办理；PG 业务查询计数改以 SQLAlchemy 的 `event.listen(engine.sync_engine, "before_cursor_execute", …)` 事件钩子承载（AsyncEngine 必须挂 `sync_engine`）（官方机制、非替身，独立短会话天然覆盖），`finally` 移除监听并断言已移除
- **新增受保护端点必同步认证矩阵；admin 门必须网关规则与路由级判定同时到位**（7-3 的对账用例强制）
- **Prometheus 注册表是进程级资源**：`clear_singleton()` 后重建绑定默认 REGISTRY 的实例必抛 Duplicated timeseries（5.x 教训）——延迟度量以模块级实例缓存对齐生命周期
- **OTel 全局 provider 须双复位**（5-7 R1 批 K2）——验收文件自带 function-scope autouse 兜底
- **文档修订精确到行、台账落档逐条处置**（7-3 Task 0 的 0.5~0.8 形态）

**应用到本故事/Applied to This Story:**
- [ ] 链路接线断言清单（Task 0 完成标志表）逐项有承载测试
- [ ] 守护验证器配自检；失败隔离类用例逐一变异实证
- [ ] 验收文件带场景绑定对账用例（35 == 35）
- [ ] PG 查询计数用 `engine.sync_engine` 的 `before_cursor_execute` 事件钩子 + `finally` 移除；其余计数用手写薄包装与哨兵；零 `unittest.mock`（集成与验收）
- [ ] `_PROTECTED_OPERATIONS`、路由表计数、端口契约三处同步列入回归面清单

### Git 情报（近期提交模式）

- 最近 47 个提交（2026-11-25 至 2026-12-08）约一半属 Story 7-3（立项、五轮文档审查、交付与五轮代码审查，每轮一个提交，提交信息形如 `fix(story-7.3): 代码审查 Round N 修正——…（v1.x.y）`），其余为 Story 7-2 的遗留清偿与代码审查、Story 91.3 立项、CI 回归修复与 Bot 自动提交；每个提交只含本 Story 文件，提交信息不含 AI 辅助署名
- 7-3 的改动面集中在 `src/interfaces/api/middleware/`、`src/infrastructure/security/`、`src/domain/services/gateway_route_policy.py`、`docs/api/openapi.yaml`、`docs/architecture/architecture.md` 与 `tests/unit/architecture/test_arch_api_gateway.py`——本 Story 在 `gateway_route_policy.py` 与 `test_arch_api_gateway.py` 上与之相邻：规则新增须遵守其既有形态（`RouteRule` 关键字构造、规则顺序按路径族、docstring 计数同步）
- Bot 提交 `build: automatic update of sisys-app-dev [skip actions]` 会周期性插入 main——提交前 `git fetch` 后 `HEAD..origin/main` 非空则先 `git rebase origin/main`
- 7-3 的 Linux 安装包交付面（`delivery/`、`scripts/entrypoint.sh`）本 Story 不触碰

### 文档同步清单（Task 0 Subtask 0.5）

| 文档 | 落点 | 改动 |
|------|------|------|
| `docs/api/openapi.yaml` | paths 与 `components.schemas` | 新增 `/system/dashboard` 与 15 个响应 schema（Subtask 0.2） |
| `docs/architecture/interface-design.md` | §8.2.10 系统管理（`:1497-1503`） | 端点表增 `/system/dashboard`（GET，健康度仪表盘——优先级 P1，FR-CP-03 本身为 P0）；§13.3 端点汇总清单「系统管理」段（`:2039-2042`）同步补一行 |
| 同上 | §4.3.7 系统管理（`:555-565`） | `sisys system health` 与 `monitor` 标注已实现（Story 7-4）并按 OD-16 改写形态——`monitor` 去掉 `[--metric <name>]`、格式集改为 `json\|table\|pretty`、语义改为仪表盘快照；其余命令（`auth`、`route`、`config show`、`audit query`）保持未实现标注 |
| 同上 | §16 可观测性与监控（`:1845-1888`） | 补「健康度仪表盘」小节：六个数据段（含事件与异常段）、span 名与属性键、延迟度量口径（滑动窗口 + 直方图）、逐次调用明细账本 |
| `docs/architecture/architecture.md` | §13.4 基础设施层目录（`:2092-2097` monitoring 段） | 增 `latency_metrics.py`、`llm_usage_recorder.py`、`component_probes.py`；config 段（`:2076-2078`）增三个工厂模块；存储模型目录段增 `models/token_usage.py` 与 `models/dead_letter_queue.py` |
| 同上 | §13.5 接口层目录（§13.5 自 `:2123` 起；其中 `api/` 子段 `:2158-2203` 是规划态的 `api/v1/routes/` 目录树，没有平铺清单） | 既有 `system_commands.py`（`:2140`）与 `system_controller.py`（`:2150`）条目已存在——在其注释上标注「Story 7-4 交付：health/monitor」；API 侧按 7-2 的处理方式补注 `health_dashboard.py`（实际落点 `src/interfaces/api/` 平铺） |
| 同上 | §14.4 可观测性设计（`:2687-2703`） | 追加「Story 7.4 交付注记」（FR-CP-03 承载面：数据源、span 通道、延迟口径）——与 5.7/5.8 的交付注记同款 |
| 同上 | §13 领域层目录（value_objects、ports、services 三段——`:1817` 起，终点落在应用端口段，按段名定位） | 增四个值对象模块、三个基础端口（查询对象随 `token_usage_ledger.py`）与 `latency_percentiles.py` |
| `docs/api/openapi.yaml` | `info.description`（`:21`） | 「角色路由」一句补健康度仪表盘（新增的 admin 规则）——7-3 契约测试只锁片段存在，不改不红但说明失实 |
| `docs/architecture/architecture.md`、`docs/architecture/interface-design.md` | 规则 2（`architecture.md:212`）与 `interface-design.md:303` 的用例映射 | 规划把 `sisys system` 映射到 `SystemOperationsUseCase`（全仓零命中）；`health`/`monitor` 实际消费 `health_dashboard_use_case`——按 OD-16 补注 |
| `README.md` | — | 条件同步：若存在端点或 CLI 命令清单则同步（触发时计入 File List）；`:136` 的 `sisys system doctor` 属存量漂移，不在本 Story 清理（事实 26） |

### 台账处置清单（Task 0 Subtask 0.8——`deferred-work.md` 逐条落档）

| 台账条目 | 处置 |
|----------|------|
| `7-1-DF2`（`:450`，system/config 辅助命令组缺失，归宿「7-4/后续」） | **部分清偿**：`sisys system health` 与 `monitor` 由本 Story 交付；`sisys system auth`/`route`/`audit query`、`sisys system config show` 与 `sisys config` 族顺延（触发条件改为「后续命令扩展立项」） |
| `7-2-OD-9`（`stories/7-2-rest-api-interface.md:756`，可用性口径，归宿「运维监控专项（7-4 协同）」） | **协同结论落档**：仪表盘以组件级当前状态与并发场景成功率承载运维面的可用性判据输入；可用性比率与连续失败计数归定时探测专项（OD-7），锚位自「7-4 协同」改为「可观测性专项」 |
| `7-3-OD-7`（`:593`，CORS，触发条件点名「Story 7.4、Epic 21/22」） | **不触发**：本 Story 不接入浏览器前端（OD-1）；触发条件保留，点名对象改为「Epic 21/22 前端集成立项」 |
| `7-3-OD-11`（`:597`，`MetricsPort` 无计数器/直方图、`sisys_exception_total` 未入指标端点） | **部分关联**：本 Story 新增独立的延迟直方图（经默认 REGISTRY 自动出现在指标端点）并让 Token/成本计数器有了真实写入方；`MetricsPort` 扩面与异常指标接线维持原归宿 |
| `7-3-OD-13`（`:598`，k3s 运行环境与独立就绪探针） | **不触发**：仪表盘不复用探针语义，就绪探针仍归 k3s 专项 |
| `7-2-DF7`（`:465`，monitoring 端点无 yaml 契约） | **不触发**：`/system/metrics` 仍无 path 条目；本 Story 不扩其口径 |
| 事件消费基建锚位（`:170`，listen loop 零调用等四件） | **不触发，锚位顺延**：本 Story 是纯查询聚合面（零发布零订阅——「双向皆无」先例族第五连）；仪表盘的 Token 数据不依赖该链路（DC-3）。同条记录的「短期 ops 可用 SQL 巡检 pending 数」权宜做法由 `events` 段经端口读面取代——不再直连表巡检，消费基建本身仍归锚位 |
| 本 Story 偏离声明中带外部归宿的条目（OD-1 ~ OD-25） | **新增登记**：「Story 7-4 Task 0 前置落档」一节，按 gap 四要素（描述 / 触发条件 / 归宿 / 承接方）逐条落档 |
| 既有死信表的迁移缺口（事实 28——文档审查 Round 1 发现） | **本 Story 内收口（用户裁定 2026-12-08 纳入）**：迁移 `020` + 模型迁入共享模型包；登记条目注明 Round 1 审查发现并经用户裁定纳入本 Story 执行 |

### 立项裁定（2026-12-08——代理对标业界提出，用户已复核确认）

> 授权原文：「对标业界最佳成功实践，针对SISYS系统自行裁定六项立项」。以下六项由代理对标业界后作出并落档，**用户已于 2026-12-08 逐项复核并明确确认同意（含两项改判）**，现作为本 Story 的冻结用户裁定执行。业界依据的出处统一列在「最新技术要点」。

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
| Neo4j / RabbitMQ 不可达 | 可达：`NEO4J_BOLT_PORT`/`RABBITMQ_PORT` 指向未监听端口后重建应用；`ASGITransport` 不触发 lifespan，发布器不会在启动期连接 RabbitMQ；期望唯一：非关键 → degraded、关键 → unhealthy；`status` 断言的判别力见下方「Neo4j 不可达 / 检索超目标」行 |
| 执行一次真实检索调用后检索延迟样本递增 | 调用钉死 `search_top_down(target_level="L3", …)` 入口——`L4` 入口先调 embedding，embedding 返回 HTTP 错误时在进入 `HybridSearchService` 之前就抛错（证伪留痕）。可达但对 embedding 服务有依赖：**原设计「预期失败」被源码证伪**——稀疏通道吞异常返回空、Graph 通道不依赖 collection，调用以空列表成功结束；成功与异常出口都计样本，断言不依赖结果形态。embedding 端点为黑洞时调用可能长时间挂起——以 TCP 探活门控，不可达即跳过 |
| LLM 响应的真实用量自动入账 | 外部 LLM 端点在 CI 不可达——动态跳过；接线的无条件证据在单测与集成 |
| 延迟统计反映样本分布 / 超目标降级 / 无样本空态 | 进程内窗口跨场景累积——以真实类手工装配的干净窗口构造，期望值可唯一写出；超目标场景记入 20 个样本（样本不足时 `within_target` 为 null） |
| 并发查看二十个仪表盘 | 测试进程的限流环境变量取宽松值（7-3 回归锁）——20 路不触限；每路响应体字段校验保证不是错误页 |
| 仪表盘指标经 OpenTelemetry Trace 输出 | 全局 provider 的 Once 闩锁要求场景前双复位；`PhoenixTracer.initialize()` 履行全局 set；仪表盘经 `agent_tracing` 端口走全局 API 取到同一 provider——span 进入 InMemory 导出器 |
| 命令行三场景 | 进程内直调 `main_cli.main([...])`；conftest 的 `_bootstrap_once` 已完成引导，控制器经全局解析器取到用例 |
| 既有系统端点行为保持不变 | 指标端点的非内网来源 403 需要 `ASGITransport(client=…)` 直设对端——沿用 7-3 的两段样本地址 |
| 仪表盘展示事件发件箱积压 | 可达：`outbox_repo.save` 经其 `session_factory` 回退在独立会话提交；`ASGITransport` 不触发 lifespan、轮询器不运行，行保持 pending。共享表的 `pending` 含其他场景遗留——断言相对增量而非绝对值。原设计的 `gather` 并发形态在共享请求 session 上非确定性抛 `InvalidRequestError`（`outbox` 间歇为 None）——三子源改顺序执行后成立 |
| 仪表盘展示死信待处理数 | 可达：`dead_letter_queue.enqueue` 只取请求 session——须在独立会话上下文内调用。**原设计的「入队后 `status == degraded`」被推演否决**：共享库里其他场景遗留的死信或超期待发布行会让状态在入队前已是 degraded，断言无判别力——验收只断言计数相对增量，规则由规则表单测承载（证伪留痕） |
| 仪表盘展示进程启动以来的异常计数 | 可达：进程内计数器、同一 worker 内场景串行——相对增量可唯一写出；`record_exception(异常类名, 异常码)` 两个字符串入参；键形态「类型:异常码」对应 `by_code` 拆码 |
| Neo4j 不可达场景的 `status` 断言 | **`status == "degraded"` 在共享库基线下无判别力**（事实 34：存量待发布行远超 300 秒，状态恒为 degraded）——该场景走 HTTP、读共享库，改断言 `neo4j` 条目与 `detail`，规则由规则表单测承载（证伪留痕）；`status == "unhealthy"`（RabbitMQ 场景）有判别力——unhealthy 规则在短路链最前 |
| 检索超目标场景的 `status` 断言 | 服务级手工装配、发件箱与死信取空的内存实现且 `probes` 取空元组——脱离共享库基线与真实探测，`status == "degraded"` 的翻转有判别力（与 Neo4j 场景处置不同的理由；原设计带真实探测时 RabbitMQ 不可达会把状态推成 `unhealthy`——证伪留痕） |
| 系统状态 `healthy` 的端到端场景 | **不可构造，否决**：共享库恒有超期待发布行；`healthy` 由规则表单测承载（证伪留痕） |
| 真实 LLM 场景的账本行清理 | **按唯一模型名清理不可行，否决**：该场景的模型名是真实配置名——行不清理、如实披露（每次运行一行） |
| Token 趋势与今日/本月两场景的时间边界 | 以响应 `generated_at` 截断到小时为锚；距下一个整点不足 5 秒时先等待（整点/日界/月界竞态） |

**dev 实施期推演复核（2026-12-10，Task 0 Subtask 0.9——33 个功能与架构场景逐个三轴复核；结论栏 ✔ = 三轴成立、△ = 有实施期订正或特征化锁定）**

| # | 场景 | 三轴复核结论 |
|---|------|--------------|
| 1 | 管理员查看健康度仪表盘 | ✔ 前置可达（Background 探活 + 装配，admin 令牌先取）；期望唯一（六段/两哨兵/UTC 时刻/`no-store`）；HTTP 响应体与头可观测 |
| 2 | 仪表盘展示语义缓存命中率 | ✔ 进程内计数器同 worker 串行；基线取首次响应，记 3 命中 1 未命中后相对增量恰为 3 与 1 |
| 3 | Token 账本不可达时令牌段降级而仪表盘仍可用 | ✔ 先取令牌再断 PG；令牌校验只依赖本地验签与 Redis 黑名单；`error_code == EXCEPTION_103` 可观测 |
| 4 | Agent 状态存储不可达时 Agent 段降级 | ✔ HTTP 面被限流存储依赖挡住——服务级直调；期望唯一（Agent 段降级 + redis 组件不健康） |
| 5 | 无检索样本时延迟段为空态 | ✔ 干净窗口手工装配；两操作 `sample_count == 0`、分位数与达标标志为 null |
| 6 | 仪表盘探测全部基础设施组件 | ✔ 六服务 TCP 探活门控（任一不可达即跳过）；六名集合与顺序、全 healthy |
| 7 | Neo4j 不可达时该组件判不健康 | ✔ 连接被拒不触发 30 秒重试（调研实测毫秒级返回 False）→ `detail == check_failed`；不断言 `status` |
| 8 | RabbitMQ 不可达时系统状态为不健康 | ✔ 连接被拒即时上抛、由聚合服务转异常类名；`status == unhealthy`（短路链最前，有判别力） |
| 9 | 仪表盘显示各 Agent 健康度 | ✔ 真实 `save(agent, ttl=3600)`；按 `agent_id` 定位条目，三字段逐值唯一 |
| 10 | 仪表盘统计活跃会话数与并发上限 | ✔ 内部一致性断言（前提有效 Agent < 200，超过时退化为不少于） |
| 11 | 仪表盘展示 Agent 最近一次评估分数 | ✔ 经 `agent_checkpoint.record` 写快照键；四分数逐值、未评估者为 null |
| 12 | 仪表盘统计今日与本月 Token 消耗与成本 | ✔ 唯一模型名 + 二进制可精确表示的成本；`month == Σby_model` 是同一次聚合的恒等式；避让整点 |
| 13 | 仪表盘展示最近二十四小时 Token 消耗趋势 | △ 相对增量断言需要基线——实施期补前置步骤「已取一次仪表盘基线并预热连接池」（场景表未列该步）；其余 ✔ |
| 14 | LLM 响应的真实用量自动入账 | △ 环境事实更新：本开发机 LLM 端点可达（集成基线 `test_scenario_4_real_llm_smoke` 实跑），该场景大概率真跑而非跳过；入账在 LLM 返回后独立提交（LLM 时延不占 1 秒等待预算），但端点结构化调用实测可达 24 秒级——生成调用的外层等待取 180 秒 |
| 15 | 执行一次真实检索调用后检索延迟样本递增 | ✔ embedding 探活显式把空 URL 判为不可达；钉死 L3 入口；样本基线经 `latency_metrics` 端口读取 |
| 16 | 延迟统计反映样本分布 | ✔ 干净窗口 + 10 个已知样本；p50/p95/p99/max 精确值 |
| 17 | 检索延迟超出目标时系统状态为降级 | ✔ `probes=()` + 真实内存事件存储——`unhealthy` 的唯一出口被关闭，`degraded` 翻转有判别力 |
| 18 | 仪表盘指标经 OpenTelemetry Trace 输出 | ✔ 全局 provider 经 `initialize()` 履行 set；`create_span` 在 `src/` 内无其他生产消费方——导出器中恰 13 个片段，属性键集等于响应非空指标集（**勘误**：不可用段整体不写入、null 指标不写入——代码审查 Round 1 / Round 2 订正，Round 4 加注） |
| 19 | 追踪未启用时仪表盘构建不受影响 | ✔ `create_span` 句柄为 None 可观测（本环境 `PHOENIX_TRACING_ENABLED` 缺省 false） |
| 20 | 未携带令牌请求仪表盘被网关拒绝 | △ 特征化锁定、红阶段即绿——网关缺省规则对任何非豁免路径未认证即 401，与端点是否实现无关；保留（AC-7 的 401 端到端断言） |
| 21 | 普通用户请求仪表盘被网关拒绝 | ✔ 真实登录 → 403 + `context.stage == role_routing` |
| 22 | 命令行查看系统组件健康 | ✔ 进程内直调；`system` 组未交付时 click 报「用法错误」退出码 2（红因可观测） |
| 23 | 命令行监控支持三种输出格式 | ✔ 三次直调各存 stdout（不共用覆写键） |
| 24 | 命令行监控的预览与模拟模式 | ✔ `--dry-run`/`--mock` 短路契约（7-1 既有） |
| 25 | 并发查看二十个仪表盘全部成功 | ✔ 测试进程限流配额取宽松值（7-3 回归锁）——20 路不触限 |
| 26 | 仪表盘响应符合 OpenAPI 契约 | ✔ `Draft202012Validator` 以文档为根资源递归解引用；可空字段写 3.1 形态 |
| 27 | 既有系统端点行为保持不变 | △ 特征化锁定、红阶段即绿——向后兼容锁（实现前后恒绿） |
| 28 | 仪表盘模块不依赖事件发布 | ✔ 源码未交付时运行期 `FileNotFoundError`（红因，不连坐收集）；判别力由架构测试的变异承载 |
| 29 | 仪表盘查询只读不写存储 | ✔ 同上（按属性名精确匹配，`set_attribute` 不在列） |
| 30 | 领域层零第三方依赖 | ✔ 同上（八个新增 domain 模块） |
| 31 | 仪表盘展示事件发件箱积压 | ✔ `outbox_repo.save` 无请求 session → 经 `session_factory` 独立会话提交；`ASGITransport` 不触发 lifespan、轮询器不运行 |
| 32 | 仪表盘展示死信待处理数 | ✔ 入队、定位与收尾三处都在 `session_context` 内；不断言状态翻转 |
| 33 | 仪表盘展示进程启动以来的异常计数 | ✔ 同 worker 串行；`exception_metrics` 单例被应用工厂在装配期捕获——场景内不清缓存则端口写入与仪表盘读取同一实例 |

环境事实两条（2026-12-10 dev 实施期实测）：① 本开发机 Docker 引擎状态于当日被重置、开发栈按仓库编排重建为全新库——故事事实 34 的「共享库恒有超期待发布行」在会话起始不成立；33 个场景均不对共享库基线做状态翻转断言，推演结论不受影响（全量运行中其他场景写入的 pending 行超过 300 秒后基线恢复）。② 集群当前 prod 渲染 3 副本、test 2 副本（`kubectl get deploy -A`）——事实 32 与 OD-19 所述「现因 7-3-OD-17 实际渲染为 1」已过时，台账条目已按实测落档。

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
- [x] AC 一致性校验（五维十六项）执行完毕——见 Dev Notes「AC 一致性校验」
- [x] 终极上下文引擎分析完成——已创建全面的开发者指南（六路并行只读调研 + 关键代码事实逐项独立核验）
- [x] 六项立项裁定落档（2026-12-08，代理对标业界提出、用户已复核确认——见 Dev Notes「立项裁定」；四项维持、两项改判，改判项已同步到 AC、Task、追溯矩阵与偏离声明）
- [x] 文档审查 Round 1（2026-12-08）完成——74 项修复见「文档审查修复」（D1 四路代码调研 + D2 三视角审查 + 主会话逐项独立核实；含一项审查新增范围「死信表入迁移链」，2026-12-08 用户已裁定纳入本 Story）
- [x] 文档审查 Round 2（2026-12-08）完成——37 项修复见「文档审查修复」（组合交互核查 + 回归与传播核查 + 深度推演；含 Round 1 引入的两处 P0 自破口的订正）
- [x] 文档审查 Round 3（2026-12-08）完成——22 项修复见「文档审查修复」（回归与传播核查 + 叠加推演；含 Round 2 引入的一处 P0 自破口的订正）
- [x] 文档审查 Round 4（2026-12-08）完成——纯验证轮，9 项订正见「文档审查修复」（全量锚点核验 + 三轮台账逐条取证）
- [x] 文档审查 Round 5（2026-12-08）完成——独立取证终审 + dev 冷启动走查，17 项清偿（含 1 项 P0、6 项 P1）与五轮收敛评估见「文档审查修复」
- [x] 用户复核与裁定确认（2026-12-08）——确认同意六项立项裁定（含两项改判）、裁定 DC-22 死信表首次入迁移链纳入本 Story 执行、同意 `sprint-status.yaml` 恢复与同步
- [x] dev-story 实施（2026-12-10 开工、2026-12-11 完成）——Task 0~11 全部完成，逐 Task 的 TDD 循环与变异实证见「Dev Story 实施记录」；开发结束验收测试 36 绿；状态置 `review`

### Dev Story 实施记录（dev-story，2026-12-10）

**Dev Agent:** Claude Code（glm-5.4）· 主会话统一实施 · 四路并行代码调研先行（domain + application / infrastructure / interfaces + 组合根 / 测试基建 + 文档契约），关键事实逐项对照源码核实。调研与故事口径的差异（已按源码为准落码，详见各行）：① `get_server_error_codes()` 不能靠实例化调 `_get_http_status`（部分异常构造器有必填位置参数）——须以类为输入复刻同一规则；② `PostgresDeadLetterQueue` 当前无 `__init__`（`_session` 是 property）——「构造器补可选参数」实为新增构造器；③ `HybridSearchService.__init__` 既有参数是位置参数，新增可选依赖须显式加 `*`；④ 集群当前 prod 渲染 3 副本、test 2 副本（事实 32 与 OD-19 的「实际渲染为 1」已过时——台账按实测落档）；⑤ 本开发机 Docker 引擎状态于 2026-12-10 被重置，开发栈按仓库编排（`deploy/app`）重建为全新库后取基线。

**改动前基线（2026-12-10，开发栈 7 容器 healthy、库迁至 `018` 后）：** `tests/unit` 13171 passed / 8 skipped；`tests/contracts` 1857 passed；`tests/integration` 906 passed / 9 skipped / 1 failed（既有的 `test_full_hybrid_search_pipeline` 端到端时延门禁抖动，2030ms > 1500ms——台账 7-3-DF8 在册）；`tests/acceptance` 1367 passed。

| Task / 循环 | 红阶段证据 | 绿阶段结果 | 变异实证 | 重构/门禁 |
|------|-----------|-----------|---------|----------|
| Task 0 | 端口契约 `test_port_contract_health_dashboard.py`：59 红（七端口未注册、三既有端口版本仍 v1.0.0 且无 compatibility）/ 3 绿（三既有端口的生命周期与 owner 不变——特征化锁定）；API 契约 `test_api_contract_health_dashboard.py`：2 红（运行时无 `GET /api/v1/system/dashboard`、system 族路径集合缺 dashboard）/ 26 绿（yaml 合法性、15 个 schema、3.1 可空形态、「本进程」标注、既有 `/system/health` 条目零改动、对账器内存样本自检、401/403 错误体——契约文档侧在 Task 0 即定稿）；验收 `test_acceptance_health_dashboard.py`：31 红 / 3 绿（对账用例 33 == 33 与两个特征化锁定场景——「未携带令牌请求仪表盘被网关拒绝」由网关缺省规则提供同等 401、「既有系统端点行为保持不变」是向后兼容锁）+ 1 teardown error（账本表尚不存在——清理动作如实报错）；红因全部为 404 / 端口未注册 / 模块未交付 / CLI 无 `system` 命令（退出码 2），无收集期连坐 | `docs/api/openapi.yaml`：`/system/dashboard` 路径块（401/403 内联 response + 引用 `DomainErrorResponse`）与 15 个响应 schema、`info.description` 角色路由一句补仪表盘；`docs/architecture/architecture.md` 九处（规则 2 注记、领域层三段、config/monitoring/storage/messaging 四段、接口层三处、§14.4 交付注记）与 `docs/architecture/interface-design.md` 五处（规则 2 注记、§4.3.7 两命令改写与实现状态、§8.2.10、§13.3、新增 §16.4）；台账 `deferred-work.md`：六条就地处置注记 + 「Story 7-4 Task 0 前置落档」区段（OD-1~OD-25、DC-22、7-2-OD-9 协同结论） | —（Task 0 无生产行为；对账器以内存样本自检——方法缺失、顶层/嵌套/数组元素的字段缺失与多出逐项抓出，一致样本零差） | `ruff check`/`ruff format` 对三个新测试文件通过；mypy 对三个新测试文件仅余 7 个预期中间态（六个新模块随后续 Task 落地、`get_server_error_codes` 随 Task 6E 落地）；异常门禁基线 989 passed；`src/` 零改动（`git status` 确认）；`.env.example` 零改动确认 |
| Task 1 循环 A | `test_latency.py` / `test_latency_percentiles.py` 收集期 2 error（`ModuleNotFoundError`——模块不存在） | 新增 `src/domain/value_objects/latency.py`（`LatencyWindow`：窗口长度与样本上限为正；`LatencySnapshot`：样本数非负 + 零样本四分位全 None / 有样本四分位全非 None 的空态一致性）与 `src/domain/services/latency_percentiles.py`（`percentile` nearest-rank：升序第 `ceil(q × n)` 个；分位点闭集常量；空样本与闭集外 q 抛 242）。实施前探针：闭集 {0.5, 0.95, 0.99} 在 n ≤ 2048 内浮点 `ceil` 与整数精确算术零分歧——按故事原文用浮点实现，单测以整数精确算术为 oracle 全量枚举 | M1 下标改 `floor(q × n)` → 6 红；M2 删空样本守卫 → 1 红；M3 删闭集守卫 → 7 红；M4~M7 值对象四处守卫（零样本带分位 / 有样本缺分位 / 窗口非正 / 负样本数）→ 4 / 4 / 2 / 1 红；全部还原后 36 绿（测试辅助函数重写后 M4~M7 重做，仍全红） | `ruff check`/`format`、mypy 零错误；自查发现测试辅助函数里的一处 `# type: ignore`，当即改为正规类型写法（抑制注释零命中）；覆盖率 `latency.py` 100%、`latency_percentiles.py` 100% |
| Task 1 循环 B | `test_latency_metrics.py` 收集期 1 error（端口模块不存在）；契约 `-k TestLatencyMetricsPort` 2 红（端口未注册） | 新增 `src/domain/ports/latency_metrics.py`（`@runtime_checkable` 的 `LatencyMetricsPort`、`LatencyOperations` 操作名常量、入参校验 `ensure_valid_sample`——实现类在故障隔离之外调用）、`src/infrastructure/monitoring/latency_metrics.py`（`SlidingWindowLatencyMetrics`：按操作分的 `(时刻, 耗时)` deque + 线程锁；窗口过滤与样本上限截断；秒入毫秒出；直方图 `sisys_operation_duration_seconds{operation}` 首次记录时延迟构造、桶取 `Histogram.DEFAULT_BUCKETS`；观测失败只记 WARNING）、工厂 `src/infrastructure/config/latency_metrics.py`（`LatencyWindow(600, 2048)` + 模块级实例缓存）；组合根注册 `latency_metrics` v1.0.0 / SINGLETON / monitoring-team | M1 去窗口过滤 → 4 红；M2 去样本上限截断 → 2 红；M3 去模块级实例缓存 → 契约「重复构建得同一实例」1 红；M4 观测失败改为上抛 → 1 红；M5 桶常量改非缺省 → 2 红；M6 入参校验包进吞错 try → 3 红；M7 窗口边界 `<=` 改 `<` → 3 红；M8 去秒转毫秒 → 3 红；M9 样本键写死单操作 → 5 红；M10 直方图标签写死 → 3 红；**M11 `not (x >= 0)` 改 `x < 0` 首次存活**（NaN 守卫无判别力）→ 补「NaN 耗时抛 242 且不入窗」用例后重做 → 1 红；M12 空操作名守卫改 `is None` → 2 红 | `ruff check`/`format`、mypy 零错误；`lint-imports` 5 契约 KEPT；回归 `tests/unit/domain` + `tests/unit/infrastructure/monitoring` + `tests/unit/architecture` 5548 绿；`tests/contracts` 1896 绿 / 53 红——全部为本 Story 两份契约文件的预期红（45 新端口注册 + 6 既有端口升版 + 2 运行时对账），`latency_metrics` 的 10 个契约维度全部转绿；覆盖率：三个 domain 文件与度量实现均 100% |
| Task 2 循环 A | `test_hybrid_search_service.py` 追加 8 用例中 7 红（`unexpected keyword argument 'latency'`）/ 1 绿（keyword-only 守卫——特征化锁定）；既有 24 用例零改动 | `HybridSearchService.__init__` 追加 keyword-only 可选依赖 `latency`；`search` 在入参校验之后以 `time.perf_counter` 起表，编排主体原样移入私有方法 `_search_channels`（既有代码行零改动），`try/finally` 令成功与异常出口都经 `_record_latency`；度量端口自身故障只记 WARNING | M1 去掉异常出口记录 → 1 红；M2 操作名换成 `LAYERED_RETRIEVAL` → 2 红；M3 校验失败也打点 → 1 红；M4 端口故障改为上抛 → 1 红；M5 去掉 None 判空 → 1 红（「未注入零 WARNING」断言——为此给该用例补了零 WARNING 断言，否则 M5 无判别力） | 绿阶段一处测试侧修正：失败路径用例起初只让 Dense 一路失败（不构成三路全失败），改为两路同时失败；`ruff`/mypy 零错误；31 绿 |
| Task 2 循环 B | `test_layered_retrieval_service.py` 追加 13 用例全红（同上红因）；既有 30 用例零改动 | `LayeredRetrievalService.__init__` 追加同款可选依赖；`search_top_down` / `search_bottom_up` 在 `_validate_inputs` 与 `_validate_level` 两步校验之后起表，分发主体分别移入 `_search_top_down_by_level` / `_search_bottom_up_by_level`（分发代码行零改动）；`retrieve` 委托 `search_top_down`、不另计 | M1 在 `retrieve` 上也加计时 → 1 红（只记一次）；M2 去掉 `search_bottom_up` 的记录 → 2 红；M3 操作名互换 → 2 红；M4 端口故障上抛 → 1 红；M5 去 None 判空 → 1 红；M6 校验纳入计时 → 3 红；M7 `search_top_down` 仅成功出口记录 → 1 红（M2/M7 首次因 ruff 格式化后锚点文本变化未写入——施加器按纪律拒写，修正锚点后重做；M7 首版变异体语法非法亦被施加前 compile 校验拦下） | `ruff`/mypy 零错误；43 绿 |
| Task 2 循环 C | 契约 `TestRetrievalLatencyWiring` 6 用例 4 红（两工厂 getsource 无 `latency_metrics`、两服务 `_latency` 为 None）/ 2 绿（两端口版本不变——特征化锁定）；新建集成 `test_integration_health_dashboard.py` 2 红（样本数不增；`/metrics` 无直方图序列） | 组合根两处工厂增注 `latency=resolver.resolve("latency_metrics")`（版本与生命周期不动）。**集成真实链抓出一处实现缺陷**：锁定版 `Histogram.__init__` 的缺省形参即默认 REGISTRY，而显式传 `registry=None` 的语义是「不注册」——循环 B 的实现把 `self._registry` 原样传入，直方图根本没进默认注册表（单测全用私有注册表所以没暴露）；按 TDD 先补「未指定注册表即默认 REGISTRY」锁定用例（红）再修：None 映射到模块级 `REGISTRY` | M1a/M2a 逐工厂移除注入 → 契约各 2 红；M1b/M2b 同一变异下集成真实链各 1 红（`retrieval.hybrid` / `retrieval.layered` 样本不增）；M3a 注册表映射回退为原样传 None → 单测锁定用例 1 红；M3b 同一变异下集成 `/metrics` 用例 1 红 | `ruff`/`format`、mypy（9 文件）零错误；`lint-imports` 5 契约 KEPT；契约接线 6 绿、集成 2 绿；回归 `tests/unit/application` + `tests/unit/architecture` + `tests/contracts` 5736 绿 / 53 红全部为本 Story 两份契约文件的预期红；检索族集成与验收 7 文件 102 绿 / 1 红——既有的 `test_full_hybrid_search_pipeline` 端到端时延门禁抖动（2675ms > 1500ms，改动前基线同样失败；该用例直接构造服务、不经本次改动路径，单独重跑通过） |
| Task 3 循环 A | `test_token_usage.py` 收集期 error（`ModuleNotFoundError`——端口与值对象模块不存在） | 新增 `src/domain/value_objects/token_usage.py`（`ROUTE_TYPES`/`CALL_KINDS` 取值域常量；`TokenUsageRecord`：模型名非空、取值域、耗时非负整数（bool 排除）、成本非负且拒 NaN、入账时刻带时区；`TokenUsageBucket`/`TokenUsageTotals`：计数非负 + 合计守恒；`TokenUsageSummary`：合计等于逐桶逐列之和，成本容差 1e-9）与 `src/domain/ports/token_usage_ledger.py`（`@runtime_checkable` 的 `TokenUsageLedgerPort` + 查询对象 `TokenUsageQuery`：带时区、`start > end` 抛 242、`start == end` 合法空窗）；负 tokens 经既有 `TokenConsumption` 传导 | M1 删 `start > end` 守卫 → 1 红；M2 删合计守卫 → 5 红；M3/M4 删路由与调用类型取值域 → 各 1 红；M5 删耗时类型守卫 → 2 红；M6~M8 删耗时/成本/时区守卫 → 1 / 2 / 1 红；M9 `not (x >= 0)` 改 `x < 0` → 1 红（NaN）；M10 成本容差改 0 → 1 红；M11 删查询端点时区守卫 → 2 红；M12 模型名守卫放宽为「非 str」 → 2 红 | 绿阶段两处测试侧订正：「不一致合计」样本起初自身不自洽（先被 Totals 守卫拦下），改为内部自洽但与桶之和不等；`# type: ignore` 三处自查即改为 `dict[str, Any]` 正规写法；`ruff`/mypy 零错误；41 绿 |
| Task 3 循环 B | `test_token_usage_ledger_repository.py` 收集期 error（模型与仓储模块不存在）；新建集成 `test_integration_token_usage.py` 9 error + 1 failed（仓储未交付、迁移文件缺失） | 新增 ORM 模型 `models/token_usage.py`（`token_usage_log` 十列、`occurred_at` 索引、九条具名 CHECK；`models/__init__.py` 导出）、迁移 `019_token_usage_log.py`（与模型同源；downgrade 对称删索引与表）、仓储 `token_usage_ledger_repository.py`（纯 INSERT；单条聚合 `date_trunc('hour', occurred_at AT TIME ZONE 'UTC')` × 模型 × 路由；半开区间；可选过滤；读回补 UTC；合计 Decimal 求和后转 float 一次；读写都经注入的 `session_factory` 走独立短会话；`(SQLAlchemyError, OSError)` 包装 103 带 cause）、工厂 `build_token_usage_ledger`；组合根注册 `token_usage_ledger` | M1a/M1b 去小时截断 → 单测 1 红 + 集成 2 红；M2a/M2b 上界改闭区间 → 单测 1 红 + 集成 1 红；M3 入账捕获集合去 `OSError` → 1 红；M4 查询捕获集合去 `OSError` → 1 红；M5 读回不补时区 → 3 红；M6 合计不逐桶求和 → 3 红；M7 改用请求 session → 6 红；M8 成本不按列精度取整 → 1 红；M9/M10 去模型/路由过滤 → 各 1 红；M11 删模型 CHECK → 1 红；M12/M13 删迁移里的 CHECK / create_index → 各 1 红；M14 删 downgrade 的 drop_index → 1 红；M15 迁移链改 `017` → 1 红。**三处首次存活全部处置**：M2a 的 `"occurred_at <"` 是 `"occurred_at <="` 的子串（断言补强为严格上界 + `<=` 不出现）；M13 只查索引名而 downgrade 里也出现同名（断言改为 `op.create_index(` / `op.drop_index(` 调用形态）；M3 首版是我构造的等价变异体（追加的 `except OSError` 不可达），改为正确的捕获集合收窄后重做 | **实施期发现并收口一处存量缺口**：`tests/integration/conftest.py` 的迁移夹具把子进程 `cwd` 算成 `<repo>/deploy`（`alembic_ini.parents[2]`），alembic 找不到 `deploy/postgresql/alembic` 而必然失败——集成侧的「alembic 迁移保障」从未生效、表一直由 `create_all` 兜底建出（本 Story 的 `token_usage_log` 首轮即如此，库内版本停在 018）。处置：修正该行 `cwd`（`parents[3]`）；删除今天由兜底建出的空账本表后以真实迁移重建（`018 -> 019`，版本 `019 (head)`）。**迁移往返留痕**（一次性临时库 `sisys_alembic_rt_74_*`，不触碰共享库）：`upgrade head` → 019（表在、索引 1、具名 CHECK 9 条）→ `downgrade -1` → 018（表被删）→ `upgrade head` → 019，临时库已清理。`ruff`/mypy（13 文件）零错误；`lint-imports` 5 契约 KEPT；单测 21 绿、契约 10 绿、集成 11 绿；回归 `tests/unit/infrastructure/storage` + `tests/unit/architecture` + `tests/contracts` 4247 绿 / 45 红全部为本 Story 两份契约文件的预期红；夹具修复后抽样 6 个使用迁移夹具的集成文件 38 绿、无回退告警 |
| Task 3 循环 C | `test_llm_usage_recorder.py` 收集期 error（记录器模块不存在） | 新增 `src/infrastructure/monitoring/llm_usage_recorder.py`（`LLMUsageRecorder`：usage 缺失或 tokens 任一缺失/非整数直接返回；路由类型按生效模型名命中云端集合；成本经 `CostCalculator`；序列 `record_token_usage` → `record_cost` → 账本；`latency_ms = max(0, round(秒 × 1000))`；不吞异常）、工厂 `build_llm_usage_recorder`（云端集合取 `UDMRConfig.from_env().cloud_configs`——不以主开关门控）；组合根注册 `llm_usage_recorder` | M1 路由分类取反 → 6 红；M2 生效模型名改取 `response.model` → 5 红；M3 调换账本与 metrics 顺序 → 3 红；M4 记录器内吞掉账本异常 → 2 红；**M5 删 `usage` 空守卫 → 首次存活**（等价变异——后续 token 整数守卫同样返回）→ 删除实现里的这处冗余分支；M6 去 bool 排除 → 1 红；M7 去负耗时钳位 → 1 红；M8 删 token 整数守卫 → 5 红；M9 成本写死 0 → 3 红；M10 工厂以主开关门控 → 1 红；M11 工厂不注入组合根的成本计算器 → 3 红（含契约内省锚）；M12 usage 为空时补缺省 tokens → 4 红（M4 首版变异体语法非法，被施加前 compile 校验拦下，重写后重做） | 绿阶段一处测试侧订正：`CostCalculator()` 无缺省构造 → 改用既有 `for_pricing()` 工厂方法；`ruff`/mypy 零错误；24 绿、契约 10 绿 |
| Task 3 循环 D | `test_litellm_llm_client.py` 追加 8 用例全红（`unexpected keyword argument 'usage_recorder'`）；契约 2 红（工厂无 `llm_usage_recorder`、客户端 `_usage_recorder` 为 None）；既有 55 用例零改动 | `LitellmLLMClient.__init__` 追加 keyword-only 可选依赖；模块常量 `USAGE_LEDGER_TIMEOUT_SECONDS = 1.0`；捕获点收敛为唯一辅助 `_record_usage`（usage 非空守卫 → `asyncio.wait_for` 包裹整个记录器调用 → `except Exception` 记一条 WARNING，`CancelledError` 穿透）；两条路径以 `time.perf_counter` 围绕整个重试块计时；`structured_generate` 的调用点在 tool_json 重建之后、Schema 转换之前；组合根 `llm_client` 工厂增注 | M1 只去掉 generate 的接入 → 3 红；M2 只去掉 structured_generate 的接入 → 2 红；M3 去掉对记录器异常的捕获 → 2 红；M4 去掉等待上限 → 1 红（挂起用例实测等满 10 秒睡眠）；M5 `except Exception` 改 `except BaseException` → 1 红（取消穿透）；M6 把 structured 的调用点移到 Schema 转换之后 → 1 红；M7 去掉工厂注入 → 契约 2 红；M8 耗时写死 0 → 1 红（首条用例为此补了「acompletion 睡 20ms → 耗时 ≥ 0.02」断言，否则无判别力）；M9 计时起点挪到调用点前 → 1 红；M10 去 usage 判空 → 2 红；M11 等待上限改 30 秒 → 1 红 | `ruff`/mypy（8 文件）零错误；`lint-imports` 5 契约 KEPT；客户端单测 63 绿、契约 2 绿、集成整链 13 绿；LLM 族回归（LLM/监控/config/storage 单测 + 6 个 LLM 集成文件）2091 绿；新增源码文件覆盖率：值对象/端口/模型/仓储/记录器 100%，工厂 90%，客户端新增行全覆盖 |
| Task 4 循环 A | `test_component_health.py` 收集期 error（值对象模块不存在） | 新增 `src/domain/value_objects/health_status.py`（三值 `str` 枚举）、`component_health.py`（`ComponentSpec`：非空小写标识符；`COMPONENTS`：六项固定顺序、三项关键；`ComponentProbeResult`：耗时非负 +「healthy 即有耗时且无失败类别」）与 `src/domain/ports/component_probe.py`（`@runtime_checkable` 的 `ComponentProbePort` + `DEFAULT_PROBE_TIMEOUT_SECONDS = 2.0` / `PROBE_INNER_TIMEOUT_RATIO = 0.8`——R5-02 消除 Task 4→Task 6 前向依赖） | M1 把 `rabbitmq` 改非关键 → 1 红；M2 去 healthy 耗时守卫 → 1 红；M3 去 healthy 的 detail 守卫 → 1 红；M4 去负耗时守卫 → 1 红；M5 组件名形态放宽 → 2 红；M6 交换清单顺序 → 1 红 | 绿阶段一处订正：`COMPONENTS` 初版写在类定义之前（NameError），移到文件尾；`ruff`/mypy 零错误；domain 零依赖守护（sqlalchemy 全文扫描等 8 例）通过；17 绿 |
| Task 4 循环 B | `test_component_probes.py` 收集期 error（适配器模块不存在）；契约 `TestComponentHealthProbesPort` 红（端口未注册）；集成 `TestComponentProbesIntegration` 2 红 | 新增 `src/infrastructure/monitoring/component_probes.py`（`ConnectionManagerComponentProbe`：True → healthy、False → check_failed、异常原样上抛；`RabbitMQComponentProbe`：`aio_pika.connect` 独立短连接用毕即关、连接函数与内层超时可注入、`wait_for` 双层施加、`TimeoutError` → timeout；`MinioHttpHealthProbe`：HEAD `/minio/health/cluster`、2xx 健康、非 2xx → `http_<状态码>`、`httpx.TimeoutException` → timeout、连接异常原样上抛；`transport` 统一注入点）、工厂 `src/infrastructure/config/health_dashboard.py`（按 `COMPONENTS` 顺序装配六探测，两处内层超时统一取预算 × 0.8，连接参数与端点自配置提取原始值注入）；组合根注册 `component_health_probes`（interface 为内置类型 `tuple`） | M1 不关闭连接 → 1 红；M2/M3 RabbitMQ 与 MinIO 的缺省内层超时放大到外层预算 → 各 2 红；M4/M5 去掉两处超时映射 → 各 1 红；M6/M15 工厂漏装一个探测 → 契约红；M7 False 也判健康 → 2 红；M8 连接管理器异常被吞为 check_failed → 1 红；**M9 状态码下界 `200 <=` 去掉 → 首次存活**（非 2xx 样本只有 ≥300）→ 补 3xx / 2xx 全域样本后二做仍存活（差异只在 1xx）→ 按 AC-2「非 2xx 一律 `http_<状态码>`」再补 101 样本后三做 → 1 红；M10 端点改 `/minio/health/live` → 1 红；M11 HEAD 改 GET → 1 红；M12 连接被拒并入 timeout → 1 红；M13/M14 工厂把 RabbitMQ 连接超时 / MinIO 请求超时改成外层预算 → 契约各 1 红（为此补「工厂装配的内层超时统一取 0.8 倍」契约断言） | 绿阶段两处订正：测试辅助函数显式传 `connect=None` 覆盖了缺省值（改为缺省时不传）；`RabbitMQComponentProbe` 构造改 keyword-only。**实施期发现并收口第二处存量缺口**：`tests/environments.py` 的 `_sync_config_to_environ` 只把 Neo4j 的主机与端口同步进进程环境、未同步用户名/口令/库名——pytest 进程里组合根的 `Neo4jConfig.from_env()` 得空口令、驱动无法认证（存量 Neo4j 测试都手工自 `get_test_env()` 构造配置，未暴露；存量检索集成里 graph 通道降级告警即此）；补三键 `setdefault` 后六探测在真实服务上全部 healthy（MinIO 的 HEAD 健康端点实测可用）。`ruff`/mypy（11 文件）零错误；`lint-imports` 5 契约 KEPT；单测 27 绿、契约 10 绿、集成 2 绿；新增源码文件覆盖率 100%；回归 `tests/unit/infrastructure/monitoring` + `tests/unit/domain` + `tests/unit/architecture` + `tests/contracts` 7593 绿 / 29 红全部为本 Story 两份契约文件的预期红；Neo4j / 检索族集成 14 文件 83 绿 |
| Task 5 循环 A | `test_redis_agent_repository.py` 追加 15 用例全红（`list_all` 不存在）；契约 `test_port_contract_agent_repository.py` 的 `REQUIRED_METHODS` 增 `list_all` 与版本 `v1.1.0` 断言红；集成 `TestAgentEnumerationIntegration` 1 红 | `AgentRepository` 追加 `list_all(*, limit=1000)`；`RedisAgentRepository.list_all`：`scan_iter(match=sisys:agent:*, count=1000)` → 单次 pipeline `hget` → 逐条重建，`hget` 得 None（键在扫描后过期）静默跳过，损坏条目跳过并记 WARNING（只含键与异常类名），`limit` 是**有效 Agent 数**上限（非 int/bool/越界抛 242），Redis 故障包装 103 带 cause；组合根 `agent_repository` 升 v1.1.0 + `compatibility=("v1.0.0",)` | M1 损坏条目改抛出 → 1 红；M2 去 limit 守卫 → 2 红；M3 版本改回 v1.0.0 → 契约 2 红；M4 去 `count=_SCAN_COUNT` → 1 红；M5 去 None 跳过 → 1 红；M6 键匹配改 `snapshot:*` → 红；M7 故障改裸上抛 → 红；M8 limit 改按扫描键计 → 1 红（**首次存活**——「有效数」与「扫描数」在只有有效键的样本下等价；补「损坏与过期键不占名额」用例后重做）；M9 WARNING 带原始值 → 1 红；M10 去 compatibility → 契约 2 红（M3/M10 首次因 spec 文件非法 JSON 与锚点随格式化偏移未施加，修正后以定向契约文件重做） | `ruff`/mypy 零错误；单测 53 绿（含契约 13）、集成 1 绿；Agent 族回归 1390 绿 |
| Task 5 循环 B | `test_tracing_decorator.py` 追加 2 用例（3 个 span 名 + 20 个属性键的字面断言）全红（常量不存在） | `SpanAttributeKeys` 增 20 键（根 span 15 + 探测子 span 3 + 分段子 span 2）、`SpanNames` 增 `HEALTH_DASHBOARD` / `HEALTH_PROBE` / `HEALTH_SECTION_PREFIX`（只增不改既有键） | M1 根 span 名、M2 `events.exception_total`、M3 探测子 span 名、M4 分段前缀、M5 `token.month.cost_cny` 五处字面值突变 → 各 1 红 | `ruff`/mypy 零错误；12 绿；追踪族回归 77 绿 |
| Task 5 循环 C | 新建 `test_outbox_backlog.py` 并在两个既有单测文件追加用例：22 红 / 26 绿（绿项为存量已满足的 `count_by_status` 语句形态、无工厂回退分支与端口尚未扩方法时的 `isinstance` 特征化）；契约 `test_port_contract_repositories.py` 1 红（`REQUIRED_METHODS` 缺两读方法）+ 本 Story 端口契约新增 `TestEventsSectionReadFaces` 3 红；集成 `TestEventsSectionReadFacesIntegration` 在迁移 `020` 应用前 4 红 + 1 teardown error（死信表不存在——清理如实报错），发件箱读面 4 绿（判别力由集成层变异实证背书） | `OutboxRepository` 追加 `count_by_status` / `oldest_pending_at`（PG 实现以 `_read_scope` 承载会话策略：注入了工厂走独立短只读会话、无工厂回退请求 session——与 `save` 的优先级相反；`oldest_pending_at` 取 `MIN(created_at) WHERE status='pending'` 只返回时间戳不算年龄）；`DeadLetterQueue` 追加 `count_pending`（PG 实现新增构造器 `__init__(session_factory=None)`，仅该方法工厂优先）；`ExceptionMetricsPort` 追加 `collect_as_dict`（适配器委托）；`InMemoryOutboxRepository` 两读方法与 `InMemoryDeadLetterQueue.count_pending`（async 签名）同步补齐；`DeadLetterQueueModel` 迁入共享模型包（`models/dead_letter_queue.py` + 具名 CHECK `ck_dead_letter_queue_status_values`，原模块 re-export）与迁移 `020_dead_letter_queue.py`；组合根升 `outbox_repo` / `exception_metrics` 至 v1.1.0 + compatibility、首次注册 `dead_letter_queue`（延迟加载的 PG 实现经构造器参数名自动注入 `session_factory`） | 单测与契约 28 条全红：PG 发件箱 8（读面改恒走请求 session 两种形态、去 pending 谓词、去 GROUP BY、两处去 `OSError` 捕获、None 补假时间、MIN 改 MAX、丢 cause）；内存发件箱 2；PG 死信 4（去 pending 谓词、两种会话分支破坏、去 `OSError`）；内存死信 3（同步签名、返回 0、删除方法——既有 `test_idempotency_retry.py::test_protocol_is_runtime_checkable` 联动点 4 红）；适配器 1；端口契约类自身 3（各删读方法声明）；组合根 6（两处版本回退、去 compatibility、owner 漂移、impl 类名错、整块未注册）。集成 8 条全红（读面改恒走请求 session → 「不并入请求事务」与哨兵用例红；死信两种会话分支与去 pending 谓词红；模型删 CHECK → `create_all` 兜底用例红；迁移的 CHECK 名 / 索引 / 列 / revision 链漂移 → 静态同源断言红）。**一处首次存活已处置**：owner 漂移因 `-k` 子集恰好排除守护它的 `test_owner_matches[dead_letter_queue]` 而存活，按正确维度重做 → 1 红。测试侧四处订正：内存发件箱用例起初把事件对象当 `event_id` 传入；独立会话替身未显式设置 `execute.return_value`；`create_all` 兜底用例整包建表撞上存量模型的固定名 RLS 策略（收窄为只建死信表）；清理协程未包成闭包 | `ruff`/mypy 零错误（mypy 仅余验收文件的 3 个预期中间态）；`lint-imports` 5 契约 KEPT；单测 28 绿、契约三端口维度全绿；集成 9 绿且自包含清理零残留。**迁移 `020` 往返留痕**（一次性临时库：`upgrade head` → 020，表、`ix_dead_letter_queue_event_id`、`ck_dead_letter_queue_status_values` 与主键在位 → `downgrade 019` 表被删 → `upgrade head` 回 020；`alembic check` 对本表零差异，报出的均为存量表的既有漂移；临时库已清理）后共享开发库 `019 -> 020 (head)`。回归：`tests/unit` 六目录 + `tests/contracts` 9193 绿 / 16 红全部为本 Story 两份契约文件的预期红（Task 6/7 的两个端口与两项运行时对账）；发件箱 / 死信 / 账本集成 5 文件 45 绿；死信模型迁移波及的验收 3 文件 51 绿；异常门禁与抑制注释 grep 零输出。**端口扩方法的联动面（实施期发现，不在原回归面清单）**：显式继承 `OutboxRepository` 的既有测试替身被 mypy 判为抽象类——`tests/integration/test_integration_layer_collaboration.py`（两处 `FailingOutboxRepository`）与 `tests/unit/domain/ports/test_outbox_repository.py`（`ConcreteOutboxRepository`）各补两个读方法（只追加方法、用例零改动）；循环 A 的 `_make_listing_repo` 形参改协变 `Mapping` 消除字典不变性告警 |
| Task 6 循环 A | `tests/unit/application/ports/test_health_dashboard.py` 收集期 error（模块不存在） | 新增 `src/application/ports/health_dashboard.py`：`MIN_SAMPLES_FOR_TARGET = 20`、`UNCODED_KEY`、13 个 frozen dataclass（条目 `AgentHealth` / `LatencyStat` / `TokenTrendPoint` / `ModelTokenUsage`；六段 `ComponentsSection` / `AgentsSection` / `LatencySection` / `TokenUsageSection` / `CacheSection` / `EventsSection`；子源载荷 `OutboxBacklog` / `ExceptionCounts`；顶层 `HealthDashboard`）与 `@runtime_checkable` 的 `HealthDashboardPort`。构造守卫全部抛 242：计数非负、时间戳带时区、命中率闭区间、`max_sessions` 正整数（bool 排除）、`total == Σby_code`、段哨兵三条（不可用必降级 / 降级必带异常码 / 未降级不得带码）、组件段哨兵恒定、`within_target` 双向（无分位数或样本不足时必须为 None，否则必须给出结论）、顶层 healthy 不得带降级段 | 13 条全红：去「必须为 None」守卫 → 3 红；去样本下限分支 → 2 红；去「不可用必降级」守卫 → **首次存活**（样本带异常码，被「未降级不得带码」代为拦下）→ 补「不带异常码」形态后重做 → 5 红；去顶层守卫 → 6 红；去合计恒等式 / 去命中率守卫 / 样本下限常量改 19 / 去「降级必带异常码」/ 去组件段哨兵守卫 / 去 `max_sessions` 守卫 / 去时区守卫 / 去「样本充足必须给结论」/ 去 `server_errors` 上界 → 各 1~6 红 | `ruff`/mypy 零错误；87 绿；DTO 文件覆盖率 100% |
| Task 6 循环 B | `tests/unit/application/services/test_health_dashboard_service.py` 收集期 error（模块不存在） | 新增 `src/application/services/health_dashboard_service.py` 的 `DashboardPolicy`（八字段，缺省值即规格）与模块级纯函数 `derive_system_health`（七条规则的单一短路链：关键组件不健康 → unhealthy 最先；采集降级 → degraded；非关键组件不健康；Agent 两条；任一检索操作 `within_target is False`；死信待处理或最老待发布年龄超过阈值；其余 healthy——不可用段跳过对应的数据型规则，由 `build_degraded` 兜底） | 18 条全红：交换 unhealthy 与采集降级两条规则的顺序 → 1 红；删采集降级规则 → 2 红；删非关键组件规则 → 4 红；死信规则条件恒假 → 1 红（首版变异体语法非法，被施加前 compile 校验拦下——改写后重做）；Agent 条件三处（去 failed / `>=` 改 `>` / `>= 0`）→ 1 / 1 / 10 红；删检索规则 → 3 红；积压阈值 `>` 改 `>=` → 1 红；去 events / agents / latency 三处 `available` 守卫 → 各 1 红（为此补「三段不可用且带触发数据：`build_degraded=False` → healthy、`=True` → degraded」的判别用例）；`is False` 改 `is not True` → 1 红；阈值写死 → 1 红；三个策略缺省值漂移 → 各 1 红 | `ruff`/mypy 零错误；29 绿 |
| Task 6 循环 C | 服务单测追加编排用例后收集期 ImportError（`HealthDashboardService` 不存在） | `HealthDashboardService`（keyword-only 十三个构造参数）：六段以 `gather(return_exceptions=True)` 并发，统一的 `_traced_section` 通道承载段级容错与分段子 span；六探测并发 + `asyncio.wait_for` 超时权威 + 三类失败形态映射（超时 / 异常类名 / 适配器给出的失败结果）；agents 段「枚举 → 截断前计数 → 按更新时间降序截断 → 评估分数经只读通道有界并发读取（每次构建一个 `Semaphore(8)`）」；tokens 段一次聚合查询派生三窗口（时间锚先 `astimezone(UTC)` 再取日界与月初；`month`/`today`/`by_model` 由桶过滤后重算、不直取合计；趋势按槽对齐补零并合并同小时的多模型多路由桶）；events 段三子源顺序读取、子源级容错、年龄以单时间锚派生并钳位、异常键按首个冒号拆码、服务端错误数按注入码集求和；三处 `gather` 结果统一扫描，遇 `CancelledError` 等立即上抛 | 31 条全红：探测改串行（同时在途峰值断言）→ 1 红；去 `wait_for` → 1 红；段异常外溢 → 12 红；窗口脱离锚取本地当前时间 → 12 红、按本地时区日界 → 7 红（仅注入 `TZ` 的用例红——印证「不注入则变异体存活」）；年龄脱离单时间锚的两种形态 → 6 / 1 红；三子源改 `gather` 并发 → 1 红；去取消扫描 → 3 红；聚合拆两次 → 3 红；`month` 直取合计 → 2 红；趋势改取末 24 项 → **首次存活，判定为等价变异**（趋势按槽对齐取值，窗口外的桶不会被槽命中——实现里「先按趋势起点过滤」是冗余步骤）：删除该冗余过滤、把变异改施加到槽生成逻辑后重做 → 6 红；`server_errors` 全码求和 → 1 红；等于目标判不达标 → 1 红；去样本不足判据 → 1 红；活跃会话漏 waiting → 1 红；计数挪到截断之后 → 1 红；排序升序 → 2 红；异常键不拆码 → 3 红；多子源失败取最后一个 → 1 红；评估键无前缀 → 2 红；评估取最旧 → 1 红；评估无界并发 → 1 红；采集降级只看 events → 11 红；探测 `detail` 写异常消息 → 2 红；超时条目带耗时 → 1 红；`generated_at` 另取锚 → 1 红；三子源全失败仍可用 → 2 红；子源失败不置降级 → 6 红；今日 / 本月窗口不过滤 → 1 / 2 红 | 测试侧订正六处：属性型端口（缓存指标）的失败不能经 `MagicMock` 的 `side_effect` 注入（属性取值返回 mock 对象，被 DTO 守卫以 TypeError 拦下）→ 改为装配前注入失败替身；`AsyncMock` 的同步 `side_effect` 返回的协程不会被等待 → 改 `partial`；月初「今日」窗口期望值、趋势桶位置、成本合计三处期望算错。**一处契约口径的确认**：DTO 的样本下限守卫取常量，策略 `min_samples_for_target` 偏离常量会令延迟段因守卫而降级——用例改为锁定该行为（缺省同源）。`ruff`/mypy 零错误；99 绿 |
| Task 6 循环 D | 服务单测追加 `TestSpanEmission` 10 用例：2 红（组件段缺 `health.section.components`——未包裹分段子 span；另一条为导入被自动清理）/ 8 绿（规格锁定——实现循环 C 时已含 span 发射，判别力由变异背书） | 组件段并入统一的 `_traced_section` 通道（六个分段 span 齐全）；顺带删除 `_build_sections` 里因此重复的 isinstance 兜底，以及重构期删除 `_build_components` 内不可达的「结果类型不符」兜底（单个探测已把一切异常映射为结果条目） | 12 条全红：去根 span 属性写入 → 4 红；去 None 判空 → 1 红（降级分支的「零 WARNING」断言——`None.set_attribute` 的 `AttributeError` 会被容错块吞掉，只比返回值的变异体会存活）；写入失败静默 → 1 红；属性写入不去 None → 2 红；去根 span 包裹 → 4 红；探测 span 名错 → 4 红；分段 span 漏 `degraded` → 2 红；`failed_components` 写死 0 → 1 红；探测 span 漏 `latency_ms` → 3 红；组件段不包 span → 1 红；分段 span 名写死 → 1 红；探测 span 多写一个键 → 2 红 | `ruff`/mypy 零错误；109 绿 |
| Task 6 循环 E | 用例单测收集期 error（用例模块不存在）；端口契约新增 `TestHealthDashboardWiring` 红（两端口未注册）；异常处理器单测新增 `TestGetServerErrorCodes` 收集期 error（`get_server_error_codes` 不存在） | `GetHealthDashboardUseCase`（keyword-only 注入 `service`、无参 `execute` 透传、不包装端口异常）；`exception_handlers.py` 增 `_http_status_of(cls)`（以类为输入复刻同一规则：精确类型 → `issubclass` 回退 → 未映射按 500）与公开纯辅助 `get_server_error_codes()`，`_get_http_status` 改为委托它（规则单一真源）；组合根注册 `health_dashboard_service`（lambda 工厂按名解析十个端口并调用 `get_server_error_codes()` 注入码集；附 SINGLETON 捕获两个 SCOPED 依赖的声明注记）与 `health_dashboard_use_case`。**端口契约文件整文件转绿**（七个端口全部注册） | 23 条全红：逐依赖移除注入 11 条 → 各红（含码集与追踪）；去 `issubclass` 回退（未精确注册者一律 500）→ **首次存活，判定为对码集的等价变异**（探针实测：147 个类中未精确注册的仅 6 个——`AuditError` 回退得 500、5 个 Embedding 族回退得 502，都满足 ≥500）→ 改为「只认精确注册」形态重做 → 4 红，并补「经回退得 502 的码也计入」用例；「未映射按 500」改 400 → 1 红；去占位码过滤 → 2 红；按「无子类」过滤 → 4 红；去掉 ≥500 条件 → 3 红；≥500 改 ==500 → 2 红；去精确匹配优先 → 53 红；`__dict__.get` 改 `getattr` → 1 红；不递归子类 → 8 红；用例透传调两次 → 1 红；用例工厂解析错端口 → 2 红 | 测试侧订正一处：SCOPED 端口（`agent_repository` / `snapshot_repository`）跨上下文解析得到新实例——内省锚对这两项改断言同一实现类。`ruff check`/`format` 全量通过；mypy 全量仅余 1 个预期中间态（验收文件引用 Task 7 才交付的响应模型模块）；`lint-imports` 5 契约 KEPT；回归 `tests/unit/application` + `tests/unit/interfaces` + `tests/unit/architecture` + `tests/contracts` + `tests/unit/domain` 11288 绿 / 2 红全部为 API 契约的 Task 7 预期红；覆盖率：端口与 DTO 文件 100%、用例 100%、服务 99%（未覆盖两行是统一通道要求的兜底载荷）、`exception_handlers.py` 96%（未覆盖四行为存量分支） |
| Task 7 循环 A | `tests/unit/interfaces/api/test_health_dashboard_routes.py` 收集期 error（模块不存在） | 新增 `src/interfaces/api/health_dashboard.py`：响应模型族 15 个（与 yaml 的 `…Response` 同名；公共基类声明 `from_attributes`；全部时间字段声明为 `datetime`；「本进程」字段的 description 标注）、模块级 `_require_admin`（7-3 对账检测器识别的写法）、`create_health_dashboard_router(dashboard_use_case=None, auth_service=None, get_current_user_override=None)`（三级 fallback 认证依赖 + `_lazy` 取用例；路由函数 `get_system_dashboard` 带 `Depends(get_current_user)`、不显式声明 `operation_id`；DTO 经 `model_validate(dto, from_attributes=True)` 一次映射） | 15 条中 13 红：去函数体内的 admin 判定 → 9 红、判定角色改 user → 9 红、判定取反 → 10 红；五处响应模型字段错位（`cache.hits` / `agents.max_sessions` / `latency.within_target` / `events.outbox` / `tokens.trend_start`）→ 各红；`_lazy` 忽略注入、override 分支失效、路径错、响应模型换错、`execute` 不 await → 各红。**两条等价变异**：去掉 `model_validate` 的 `from_attributes=True` 实参与去掉模型配置的 `from_attributes`——Pydantic 2 对 dataclass 实例原生按属性读取，对当前 DTO 形态不改变行为（保留显式声明——与验收调用一致） | 测试侧订正两处：用例替身起初按端口 Protocol 做规格（路由调用的是用例的 `execute`）；样本里四个段漏给 `available=True`（DTO 哨兵缺省不可用，构造即被守卫拦下）。`ruff`/mypy 零错误；15 绿；重构期补三级 fallback 中间级用例（`auth_service` 注入）；模块覆盖率 99%（未覆盖的 1 行是 fallback 依赖在合法令牌路径上的 `return`——需真实 JWT，归验收） |
| Task 7 循环 B | `test_gateway_route_policy.py` 3 红（规则数仍 11、`system-dashboard` 规则缺失、位置断言）；`test_app.py` 认证矩阵 2 红（矩阵有而路由表无） | `gateway_route_policy.py` 增具名规则 `system-dashboard`（紧随 `metrics`：GET、精确路径、需认证、admin、`IP_AND_USER` 与 `STANDARD` 两档）并同步 docstring 的规则计数；`create_app()` 挂载 `create_health_dashboard_router()` | 10 条中 9 红：去 `required_role` → 2 红（含 admin 门双向对账）；去路由函数体判定 → 4 红；方法域放开 → 8 红；路径写错 → 2 红；限流档改 IP → 1 红；规则挪到 `docs` 之后 → 1 红；`create_app()` 不挂载 → 2 红（认证矩阵对账）；`access` 改 public → 2 红；请求体档改 UPLOAD → 1 红。**一条无效变异**：docstring 的规则计数文本改回「10 条」——非可执行行为，不在测试域内 | 路由策略 + 认证矩阵 + `test_arch_api_gateway.py` + `test_arch_rest_api.py`（后两者零改动）+ 路由单测 322 绿 |
| Task 7 循环 C | Task 0 的 API 契约测试 2 项运行时对账红（路由未挂载） | 循环 A/B 落地后 28 项全绿——运行时与 yaml 零结构差异（探针核对：16 个对象节点两侧键集合完全一致；**yaml 零改动**）。运行时 `operationId` 由 FastAPI 自动生成、`security` 方案名为 `OAuth2PasswordBearer`、状态码只声明 200——按 AC-10 口径不入对账域 | 6 条全红：运行时侧删 `events.error_code`、组件段 `items` 改名 → 结构对账红；yaml 侧删 `build_degraded` 字段、`security` 改空、200 引用改指组件段 schema、删 `agents` 属性 → 结构对账与安全声明 / 响应引用断言红（yaml 变异按同等的「备份 → 施加 → 还原 → sha256 校验」纪律以脚本施加，还原校验一致、备份已清理） | `ruff check`/`format` 全量通过；mypy 全量零错误（1995 个文件——验收文件此前的 3 个预期中间态全部转绿）；`lint-imports` 5 契约 KEPT；回归 `tests/unit/interfaces` + `tests/unit/architecture` + `tests/contracts` + `tests/unit/domain` 8547 绿（**契约目录整目录转绿**）；7-2 的 `test_api_contract_rest_api.py` 33 绿零改动；接口层新增模块覆盖率 99%、`gateway_route_policy.py` 99%、`api_app.py` 100% |
| Task 8 循环 A | `tests/unit/interfaces/cli/test_system_commands.py` 收集期 error（命令组模块不存在） | 新增 `src/interfaces/cli/controllers/system_controller.py`（`PORT_NAME`、`run_health`、`run_monitor`：JSON 载荷取响应模型的 `model_validate(dto, from_attributes=True).model_dump(mode="json")`——与 HTTP 面同形；`monitor` 的 table / pretty 给扁平摘要字典，键与 JSON 同源——段或子源不可用时数值取 None；`health` 的 table / pretty 给逐组件的扁平字典列表，键序显式构造）与 `src/interfaces/cli/commands/system_commands.py`（`build_app(resolve)`：两级形态的 `health` / `monitor` 两命令，共享 7-1 的参数注解与短路管线；查询命令退出码恒 0） | 18 条全红：`PORT_NAME` 改服务端口名 → dry-run 的 port 断言红；去摘要摊平 → 7 红；JSON 载荷改回直接序列化 DTO → 3 红（空格分隔的时间与被降维的嵌套对象）；组件行状态给枚举对象 → 1 红（**该变异暴露了一处真实呈现缺陷**——文本格式化器对 str 枚举的 f-string 呈现是 `HealthStatus.HEALTHY`，实现改为取枚举值）；组件行键序互换 → 4 红；health 的 json 改为完整快照 → 2 红、文本格式改为摘要 → 4 红；摘要五处取值（活跃会话去可用守卫 / 空子源冒充 0 / 降级段不带码 / 不健康组件恒空 / 死信数写死 0）→ 各 1~2 红；生成时刻改 `+00:00` → 1 红；命令层的端口名、命令名、`--dry-run` 与 `--mock` 开关丢弃、绕过短路管线 → 各 1~2 红 | 测试侧订正四处：延迟样本同时给了分位数与 `within_target=None`（被 DTO 守卫拦下）；装配起初经总应用调用（挂载归循环 B——改为直接对命令组工厂调用）；表格解析辅助未处理格式化器对空字符串值的行尾修剪（值为空的摘要行只剩键名——按表头列数补空单元格）；`pretty` 对列表是每条一个分组，断言由「行首恰为组件名」改为「六个分组、名称行后紧跟状态行」（验收只对 `table` 断言行首）。`ruff`/mypy 零错误；28 绿 |
| Task 8 循环 B | 端口契约新增 `TestSystemCliConsumption`（两条命令-端口消费对的 dry-run 载荷断言）2 红；单测新增 `TestUnifiedAppMounting` 6 红（`system` 组未挂载） | `src/interfaces/cli/main.py` 挂载 `system` 组并同步帮助文本（模块 docstring、`_APP_HELP`、骨架注册表注记、工厂 docstring 四处「六模块」→ 七模块，注明 `system` 是两级形态、与三级结构自述并存） | 4 条全红：去掉挂载 → 红；挂到别名 `sys` → 红；两命令分别改名 → 各红（合计 12 项失败） | CLI 族全量 395 绿；7-1 的 `test_port_contract_unified_cli.py` 与 `test_cli_framework.py` 零改动全绿（76 绿）。**实施期发现一处存量测试隔离缺口（未收口，登记 `7-4-DF1`）**：入口层 `main_cli.main()` 的 `load_dotenv` 把含数据源 API Key 的 `.env` 载入进程环境且不还原，而 `test_port_contract_data_source.py` 按当前环境判定期望——同进程内先有测试调用真实入口，该契约即假红 18 项（逐文件二分确认存量四个 CLI 测试文件都会触发；此前并行回归未暴露）。处置：本 Story 新增的 CLI 单测不调用真实入口（入口层退出码映射是 7-1 既有契约，两条命令经真实入口的可达性由验收的进程内直调场景覆盖），二分确认其不触发该缺口。`ruff check`/`format` 全量通过；mypy 全量零错误（1998 个文件）；`lint-imports` 5 契约 KEPT；契约目录单跑 1996 绿；CLI 新增两文件覆盖率 100%、`main.py` 92% |
| Task 9（规范验证） | 规范验证测试无红绿循环——落地即对前序 Task 的交付面断言：首次运行 68 绿 / 2 红（均由验证器自检与承载复核抓出，见变异列） | 新增 `tests/unit/architecture/test_arch_health_dashboard.py`（70 例）：分层守护（interfaces 新增三模块零 composition_root / infrastructure / entrypoints import；application 新增三模块零 infrastructure / interfaces / entrypoints import——含 DC-25 的码集派生；domain 新增八模块第三方 import 零命中与全文子串零命中；路由端点挂认证依赖且函数体直接调用本地 admin 门；服务与用例零 `AgentCheckpointPort` 名字引用与零 `"agent_checkpoint"` 端口解析，并正向断言只读通道名字）、查询面守护（四模块零事件发布依赖；服务与用例零写方法调用；聚合服务构造参数不含发布通道）、23 个交付模块的模块级 import 判环（含判环器与收集器自检）、链路接线断言承载文件复核（24 个文件-标识对，覆盖清单 13 行）；复用 7-2 的 `_iter_imports` 与认证依赖三写法检测器（7-3 先例）；七个验证器各配内存样本自检 | **自检先行抓出两处**：①事件依赖检测器首版只看模块名末段——`from … import EventPublisher`（按名导入）识别不出，自检样本红 → 改为「导入名 ∪ 模块路径末段 ∪ 名字与属性引用」并把按名导入、模块别名、`import … as EventPublisher` 三种形态钉进样本；②承载复核的一条标识与验收文件的实际函数名不符（`verify_zero_event_calls` → `verify_zero_event_publishing`）。**违规注入实证 16 条全红**：路由模块级 import infrastructure、服务函数体内延迟 import infrastructure、服务 import interfaces 的 HTTP 映射表、用例 import interfaces / infrastructure、控制器 import entrypoints → 分层守护红；domain 值对象 `import sqlalchemy`、docstring 写入「SQLAlchemy」字样 → domain 守护红；路由去认证依赖、去函数体 admin 判定 → 红；服务导入 `AgentCheckpointPort`、解析 `"agent_checkpoint"` → 只读通道红；服务调用 `record` / `publish`、控制器导入 `EventPublisher` → 查询面守护红；应用端口反向 import 服务（造环）→ 收集期即报循环导入（真实的环比架构测试更早炸掉应用）；首版 docstring 变异体不合法被施加前校验拦下，改写后重做 → 红 | `ruff`/mypy 零错误；架构目录全量 1340 绿；`lint-imports` 5 契约 KEPT（分层守护是它的 AST 白盒化） |
| Task 10 | 集成文件追加 10 个用例（并发 20 路、P95、查询计数、三类断链、访问门 401/403/200）——落地即 10 绿（Task 6~8 的交付已满足全部断言，绿阶段无需修正实现）；验收仪表盘文件单跑 34 绿（Task 0 的 31 个红场景已全部转绿） | 无需修正实现。集成文件新增全量装配下的 HTTP 面辅助（真实用户行 + 真实签发服务签 admin / 非 admin 令牌、两层限流桶键清理、随机对端地址）；夹具收尾顺序调整为「还原环境变量 → 双清 → 登记的清理 → 再双清」（断链用例的清理须在可达配置下执行） | 8 条中 7 红：发件箱读面多一次冗余查询 / 聚合拆两次 → 「恰 4 次」红；PG 读面改回请求 session → 「不并入请求事务」红；网关规则去 admin → 403 用例红；events 段异常码恒取 UNCODED → PG 断链用例红；账本与发件箱两处去掉 `OSError` 捕获 → PG 断链的真实异常形态（裸穿 `ConnectionRefusedError`）不再被包装、异常码断言红。**一条集成层等价变异**：去掉路由函数体内的 admin 判定——网关规则已在外层拦下 403，纵深防御在这一层不可达（判别力在路由单测与 admin 门双向对账，前两个 Task 均已判红） | **四目录并行回归（`-n 6`）发现并修复两处问题**：①本 Story 自己的账本集成用例有隔离缺口——三条用例的聚合查询不带模型名过滤，全目录并行时把同一固定锚窗口内其他 worker 尚未清理的行并入结果（此前只单文件跑过未暴露）→ 补模型名过滤并同步文件头隔离说明，对应的集成侧变异（去小时截断 / 上界闭区间）重做仍红；②**本 Story 引入的 CLI 启动性能回归**——验收的框架开销门禁在并行下超预算（P95 620ms / 预算 500ms），隔离复跑虽通过，但按导入计时归因发现 Task 8A 的控制器在模块级导入了响应模型（连带 Web 框架）与应用层包，而 CLI 工厂在每次启动时装配全部命令组：`system_commands` 的导入成本 305ms（其余六组合计约 35ms），**每一次 CLI 启动**（含 `--help` / `--dry-run` 与其他命令）都为它多付——修复为模块级只留 typer 参数注解与格式化器、响应模型在真正执行命令时延迟导入、类型注解走 `TYPE_CHECKING`；实测启动开销中位数 433ms → 197ms、P95 441ms → 204ms；补守护用例「CLI 工厂装配后的导入面不含本 Story 的重模块」（子进程断言，两条变异各红），Task 8A 的三条关键变异重做仍红。**最终四目录回归**（`-n 6`，两段各带覆盖率）：单元 + 契约 15789 绿；集成 + 验收 2345 绿 / 9 跳过——合计 18134 通过 / 0 失败。门禁：`ruff check`/`format` 全量通过；mypy 全量零错误（1999 个文件）；`lint-imports` 5 契约 KEPT；异常门禁 1001 绿；覆盖率门禁脚本全绿（domain 97% / application 95% / infrastructure 91% / 整体 94%——本 Story 新增文件 99%~100%）；Bandit 对改动面零新增（唯一命中是 `litellm_llm_client.py` 的存量 try/except/pass）；密钥扫描与基线一致；异常红线与抑制注释自查零新增（命中的只有在册的存量项） |
| Task 11 | feature 追加两个收尾场景（「源码完成清单逐项确认」「测试完成清单逐项确认」）与两条绑定：2 红（步骤未定义）；对账用例 33 → 35 即绿 | 步骤实现（7-3 收尾形态）：待创建的 23 个源码模块存在且可导入（子进程外逐模块 `importlib.import_module`）；待修改的 20 个源码文件 + 两条迁移 + `openapi.yaml` 的 28 项可断言标识（AST 身份断言与运行时身份——组合根七个新端口与三个升版端口、两检索工厂与 `llm_client` 工厂及聚合服务工厂的依赖名、应用工厂挂载、网关规则位置与角色、码集派生辅助、CLI 挂载、可选依赖参数、端口方法面、模型 re-export 的类身份、span 常量、迁移链）；文件清单中的测试文件全部存在 + 20 个新增测试文件逐个 `pytest --collect-only` 收集数 > 0（子进程以 `-o addopts=--strict-markers` 覆盖默认选项——不写覆盖率数据）。**清单常量与故事 File List 逐项对账**（单一事实源：待创建源码清单、可断言标识的文件集合、测试清单三向对账，另断言清单无重复条目） | **首次变异暴露收尾场景自身的缺口**：清单漏列一个源码模块时守护仍绿——守护只核对「清单内的项」，清单自身无人对账 → 补「清单常量与故事 File List 逐项对账」后重做 → 红。其余全红：新增测试清单漏列 → 红；删一条可断言标识 → 红；测试清单重复条目 → 红（补无重复断言后）；组合根聚合服务工厂漏注 `exception_metrics` → 红；CLI 不挂载 / 端口方法改名 → 各红（先前两条）；从故事 File List 删一条 → 红（对故事文件的变异按「备份 → 施加 → 还原 → sha256」手工施加——施加器只处理 Python 文件，还原校验一致） | 测试侧订正四处：带类型注解的模块常量是 `AnnAssign` 节点（首版只查 `Assign`）；死信模块里取到的是另一个类的 `__init__`（改为按类取方法）；插入步骤实现时切片误删相邻的 `_parameter_names` 辅助（NameError，当即补回）；一处类型注解应为 `ast.Module`。验收全文件 **36 绿**（33 功能与架构场景 + 2 收尾场景 + 对账 35 == 35）。`ruff`/mypy 零错误。**收尾同步**：`README.md` 的条件同步被触发（存在 CLI 命令清单）——CLI 段补 `system health` / `monitor` 两行示例，安装段的 `sisys system doctor`（存量漂移，恰属本 Story 交付的 `system` 组）订正为 `system health`；台账 27 条 7-4 条目（OD-1~25、DC-22、7-2-OD-9 协同结论）补「Story 7-4 收尾·已落档」注记。**收尾核对时补强一处验证证据**：AC-12 验证标准点名「连接被拒与 SQL 级错误两种失败形态下 HTTP 仍 200」——SQL 级错误此前只有仓储级证据（Task 5C 的空库用例），补 HTTP 级集成用例（应用指向空库模拟迁移未应用：200、tokens 段与 events 的发件箱 / 死信子源降级且异常码 `EXCEPTION_103`、异常计数子源与 PostgreSQL 组件不受影响），空库用后即删 |

### 文件清单 File List

**创建的文件/Created Files（逐文件勾选——全部由 dev-story 创建）:**
- [x] `_bmad-output/implementation-artifacts/stories/7-4-health-dashboard.md`
- [x] `tests/acceptance/test_acceptance_health_dashboard.feature`（Task 0）
- [x] `tests/acceptance/test_acceptance_health_dashboard.py`（Task 0）
- [x] `tests/contracts/test_port_contract_health_dashboard.py`（Task 0；Task 1B 起逐端口增量补运行态断言）
- [x] `tests/contracts/test_api_contract_health_dashboard.py`（Task 0）
- [x] `src/domain/value_objects/latency.py`（Task 1A）
- [x] `src/domain/services/latency_percentiles.py`（Task 1A）
- [x] `tests/unit/domain/value_objects/test_latency.py`（Task 1A）
- [x] `tests/unit/domain/services/test_latency_percentiles.py`（Task 1A）
- [x] `src/domain/ports/latency_metrics.py`（Task 1B）
- [x] `src/infrastructure/monitoring/latency_metrics.py`（Task 1B）
- [x] `src/infrastructure/config/latency_metrics.py`（Task 1B）
- [x] `tests/unit/infrastructure/monitoring/test_latency_metrics.py`（Task 1B）
- [x] `src/domain/value_objects/health_status.py`（Task 4A）
- [x] `src/domain/value_objects/component_health.py`（Task 4A）
- [x] `src/domain/ports/component_probe.py`（Task 4A）
- [x] `src/domain/value_objects/token_usage.py`（Task 3A）
- [x] `src/domain/ports/token_usage_ledger.py`（Task 3A）
- [x] `src/application/ports/health_dashboard.py`（Task 6A）
- [x] `src/application/services/health_dashboard_service.py`（Task 6B）
- [x] `src/application/use_cases/get_health_dashboard.py`（Task 6E）
- [x] `src/infrastructure/config/token_usage.py`（Task 3B）
- [x] `src/infrastructure/config/health_dashboard.py`（Task 4B）
- [x] `src/infrastructure/monitoring/llm_usage_recorder.py`（Task 3C）
- [x] `src/infrastructure/monitoring/component_probes.py`（Task 4B）
- [x] `src/infrastructure/storage/postgresql/models/token_usage.py`（Task 3B）
- [x] `src/infrastructure/storage/postgresql/models/dead_letter_queue.py`（Task 5C——自独立 `Base` 迁入）
- [x] `src/infrastructure/storage/postgresql/repository/token_usage_ledger_repository.py`（Task 3B）
- [x] `src/interfaces/api/health_dashboard.py`（Task 7A）
- [x] `src/interfaces/cli/commands/system_commands.py`（Task 8A）
- [x] `src/interfaces/cli/controllers/system_controller.py`（Task 8A）
- [x] `deploy/postgresql/alembic/versions/019_token_usage_log.py`（Task 3B）
- [x] `deploy/postgresql/alembic/versions/020_dead_letter_queue.py`（Task 5C）
- [x] `tests/unit/domain/value_objects/test_component_health.py`（Task 4A）
- [x] `tests/unit/domain/value_objects/test_token_usage.py`（Task 3A）
- [x] `tests/unit/infrastructure/monitoring/test_llm_usage_recorder.py`（Task 3C）
- [x] `tests/unit/infrastructure/monitoring/test_component_probes.py`（Task 4B）
- [x] `tests/unit/infrastructure/storage/test_token_usage_ledger_repository.py`（Task 3B）
- [x] `tests/unit/infrastructure/messaging/test_outbox_backlog.py`（Task 5C）
- [x] `tests/unit/application/ports/test_health_dashboard.py`（Task 6A）
- [x] `tests/unit/application/services/test_health_dashboard_service.py`（Task 6C）
- [x] `tests/unit/application/use_cases/test_get_health_dashboard.py`（Task 6E）
- [x] `tests/unit/interfaces/api/test_health_dashboard_routes.py`（Task 7A）
- [x] `tests/unit/interfaces/cli/test_system_commands.py`（Task 8A）
- [x] `tests/unit/architecture/test_arch_health_dashboard.py`（Task 9）
- [x] `tests/integration/test_integration_health_dashboard.py`（Task 2C 起创建——检索打点真实链；后续 Task 递增）
- [x] `tests/integration/test_integration_token_usage.py`（Task 3B）

**修改的既有文件（逐文件勾选）:**
- [x] `docs/api/openapi.yaml`（Task 0——`/system/dashboard` 与 15 个响应 schema）
- [x] `docs/architecture/architecture.md`（Task 0——九处）
- [x] `docs/architecture/interface-design.md`（Task 0——五处）
- [x] `_bmad-output/implementation-artifacts/deferred-work.md`（Task 0——六条处置注记 + 7-4 前置落档区段）
- [x] `_bmad-output/implementation-artifacts/sprint-status.yaml`（状态同步）
- [x] `src/composition_root.py`（Task 1B 注册 `latency_metrics`；Task 2C 两处检索服务工厂增注 `latency`；Task 3 注册 `token_usage_ledger`/`llm_usage_recorder` 并在 `llm_client` 工厂增注 `usage_recorder`；Task 4 注册 `component_health_probes`；Task 5 把 `agent_repository` / `outbox_repo` / `exception_metrics` 升 v1.1.0 并写 compatibility、首次注册 `dead_letter_queue`；Task 6 注册 `health_dashboard_service` 与 `health_dashboard_use_case`；后续 Task 递增）
- [x] `src/domain/ports/agent_repository.py`（Task 5A——追加 `list_all`）
- [x] `src/domain/ports/outbox.py`（Task 5C——追加两个读方法）
- [x] `src/domain/ports/dead_letter_queue.py`（Task 5C——追加 `count_pending`）
- [x] `src/domain/services/gateway_route_policy.py`（Task 7B——增具名规则）
- [x] `src/application/ports/agent_tracing.py`（Task 5B——增键）
- [x] `src/application/ports/exception_metrics_port.py`（Task 5C——追加 `collect_as_dict`）
- [x] `src/application/services/hybrid_search_service.py`（Task 2A——可选依赖与计时）
- [x] `src/application/services/layered_retrieval_service.py`（Task 2B——可选依赖与计时）
- [x] `src/interfaces/api/exception_handlers.py`（Task 6E——`get_server_error_codes`）
- [x] `src/infrastructure/storage/redis/redis_agent_repository.py`（Task 5A——`list_all`）
- [x] `src/infrastructure/external_services/llm/litellm_llm_client.py`（Task 3D——`usage_recorder`）
- [x] `src/infrastructure/storage/postgresql/models/__init__.py`（Task 3B / 5C——导出两个新模型）
- [x] `src/infrastructure/messaging/outbox/outbox_repository.py`（Task 5C——`oldest_pending_at` 与独立会话分支）
- [x] `src/infrastructure/messaging/outbox/inmemory_outbox.py`（Task 5C——补两读方法）
- [x] `src/infrastructure/messaging/outbox/postgres_dead_letter_queue.py`（Task 5C——构造器与 `count_pending` 独立会话；模型迁出后 re-export）
- [x] `src/infrastructure/messaging/inmemory_dead_letter_queue.py`（Task 5C——`count_pending`）
- [x] `src/infrastructure/monitoring/exception_metrics_adapter.py`（Task 5C——`collect_as_dict` 委托）
- [x] `src/interfaces/cli/main.py`（Task 8B——挂载 `system` 组）
- [x] `src/entrypoints/api_app.py`（Task 7B——挂载仪表盘路由）
- [x] `tests/environments.py`（Task 4B——**实施期发现的存量缺口**：`_sync_config_to_environ` 未同步 Neo4j 用户名/口令/库名，pytest 进程内组合根 Neo4j 驱动无法认证；补三键 `setdefault`。不在原 File List 内——直接决定「六探测健康」验证是否真实，按最小改动收口）
- [x] `tests/integration/conftest.py`（Task 3B——**实施期发现的存量缺口**：迁移夹具子进程 `cwd` 算成 `<repo>/deploy`，alembic 必然失败、集成侧迁移保障从未生效；修正为仓库根。不在原 File List 内——直接决定本 Story「迁移 019 在 head 链上」的验证是否真实，按最小改动收口）
- [x] `tests/integration/test_integration_layer_collaboration.py`（Task 5C——**实施期发现的联动面**：显式继承 `OutboxRepository` 的两处测试替身 `FailingOutboxRepository` 在端口追加两个读方法后被 mypy 判为抽象类；各补 `count_by_status` / `oldest_pending_at`，用例零改动。不在原 File List 内）
- [x] `tests/unit/domain/ports/test_outbox_repository.py`（Task 5C——同上联动面：`ConcreteOutboxRepository` 同步补两个读方法，用例零改动。不在原 File List 内）
- [x] `tests/unit/interfaces/api/test_app.py`（Task 7B——认证矩阵增一行）
- [x] `tests/unit/domain/services/test_gateway_route_policy.py`（Task 7B——规则总数 11 → 12）
- [x] `tests/contracts/test_port_contract_agent_repository.py`（Task 5A）
- [x] `tests/contracts/test_port_contract_repositories.py`（Task 5C——`REQUIRED_METHODS` 增两读方法）
- [x] `tests/unit/application/test_hybrid_search_service.py`（Task 2A——只追加用例）
- [x] `tests/unit/application/services/test_layered_retrieval_service.py`（Task 2B——只追加用例）
- [x] `tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py`（Task 3D——只追加用例）
- [x] `tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py`（Task 5A——只追加用例）
- [x] `tests/unit/infrastructure/messaging/test_postgres_dead_letter_queue.py`（Task 5C——只追加用例）
- [x] `tests/unit/infrastructure/monitoring/test_exception_metrics_adapter.py`（Task 5C——只追加用例）
- [x] `tests/unit/interfaces/api/test_exception_handlers.py`（Task 6E——只追加用例）
- [x] `tests/unit/application/test_tracing_decorator.py`（Task 5B——新增键字面断言）
- [x] `README.md`（收尾——条件同步被触发：CLI 段补 `system health` / `monitor` 两行示例；安装段的 `sisys system doctor` 存量漂移订正为 `system health`。只动命令示例，不写开发过程内容）

> 零改动确认：`.env.example`（不新增环境变量）、`configs/event_channels.yaml`、`src/domain/events/`、`src/domain/exceptions/`、`.importlinter`、部署面（`deploy/kubernetes/`、`delivery/`、`scripts/`）。

**代码审查 Round 1 修订的文件（2026-12-11；不新增上表条目）：** 源码 10 个（`src/application/services/health_dashboard_service.py`、`src/domain/ports/token_usage_ledger.py`、`src/domain/value_objects/component_health.py`、`src/infrastructure/external_services/llm/litellm_llm_client.py`、`src/infrastructure/monitoring/component_probes.py`、`src/infrastructure/monitoring/latency_metrics.py`、`src/infrastructure/monitoring/llm_usage_recorder.py`、`src/infrastructure/storage/redis/redis_agent_repository.py`、`src/interfaces/api/exception_handlers.py`、`src/interfaces/api/health_dashboard.py`）；测试 13 个（本 Story 的单测 9 个、集成 2 个、验收 1 个、端口契约 1 个）；文档与台账 5 个（`docs/api/openapi.yaml`、`docs/architecture/architecture.md`、`docs/architecture/interface-design.md`、`_bmad-output/implementation-artifacts/deferred-work.md`、本故事文件）。零改动确认同上（`.env.example`、事件通道映射、领域事件与领域异常目录、`.importlinter`、部署面）。
**Round 2 修订的文件（2026-12-11；同样不新增上表条目）：** 源码 3 个（`src/application/services/health_dashboard_service.py`、`src/application/ports/health_dashboard.py`、`src/infrastructure/monitoring/component_probes.py`）；测试 5 个（服务单测、架构测试、CLI 单测、延迟度量单测、验收文件）；文档与台账 3 个（`docs/architecture/interface-design.md`、`_bmad-output/implementation-artifacts/deferred-work.md`、本故事文件）。

**Round 3 修订的文件（2026-12-11；同样不新增上表条目）：** 源码 5 个（`src/application/services/health_dashboard_service.py`——`_before` 改回余量钳 0、模块 docstring 与闸注释；`src/domain/entities/agent.py`——`fail()` 的写方契约注记；`src/infrastructure/monitoring/component_probes.py`——被遗弃关闭任务的异常取回；`src/infrastructure/storage/redis/redis_agent_repository.py`——`list_all` 的类型漂移守卫；`src/interfaces/api/health_dashboard.py`——组件段 `error_code` 描述）；测试 7 个（服务单测、端口单测、架构测试、探针单测、Redis 仓储单测、验收 `.feature` 与 `.py`）；文档与台账 4 个（`docs/api/openapi.yaml`、`docs/architecture/interface-design.md`、`_bmad-output/implementation-artifacts/deferred-work.md`、本故事文件）。

**Round 4 修订的文件（2026-12-11；同样不新增上表条目）：** 源码 6 个（`src/application/services/health_dashboard_service.py`——`_remaining_budget` 阈值钳 0、评估读取的类型注解、闸注释的模板池生效面；`src/infrastructure/storage/redis/redis_agent_repository.py`——损坏判定补时区守卫与 docstring 订正；`src/domain/ports/agent_repository.py`——`list_all` 的端口 docstring；`src/interfaces/cli/controllers/system_controller.py` 与 `src/interfaces/cli/commands/system_commands.py`——摘要增 `agents_failed`、空列表占位 `-`、`--help` 口径；`src/interfaces/api/health_dashboard.py`——字段说明订正）；测试 5 个（Redis 仓储单测、服务单测、CLI 单测、API 契约测试、验收文件的摘要键清单）；文档与台账 3 个（`docs/api/openapi.yaml`、`_bmad-output/implementation-artifacts/deferred-work.md`、本故事文件）。

**Round 5 修订的文件（2026-12-11；同样不新增上表条目）：** 源码 6 个（`src/domain/ports/agent_repository.py`——枚举上限常量 `LIST_ALL_MAX_LIMIT`；`src/infrastructure/storage/redis/redis_agent_repository.py`——改引端口常量；`src/application/services/health_dashboard_service.py`——`agent_scan_limit` 的缺省与上界守卫；`src/infrastructure/storage/postgresql/repository/token_usage_ledger_repository.py`——`query` docstring 的排序承诺收回；`src/interfaces/cli/commands/system_commands.py`——`monitor` 的 `--help` 补降级阈值；`src/composition_root.py`——注册段注释订正）；测试 9 个（服务单测、探针单测、延迟度量单测、三个值对象单测、CLI 单测、Redis 仓储单测、架构测试）；文档与台账 2 个（`_bmad-output/implementation-artifacts/deferred-work.md`、本故事文件）。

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
| **来源** | epics Story 7.4 + Story 1-19 集成承诺 + 台账前置项（见文件头）+ 立项裁定六项（2026-12-08，代理对标业界提出并经用户复核确认——见 Dev Notes「立项裁定」） |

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
| OD-1 | **交付形态不含浏览器页面** — 描述：epics 写「实时可视化」，落地为 JSON API + CLI 表格；仓内无前端工程链，浏览器页面须改 7-3 的 CSP 与静态资源认证契约，Grafana 看板依赖仓内不存在的监控栈。补偿控制：响应模型按 UI 就绪设计（状态枚举、哨兵键、窗口起止、24 桶定长趋势） — 触发条件：浏览器前端接入立项 — 归宿：前端集成专项 — 承接方：Epic 21/22（`epics_v1.0.md:3354` 起） | Epic 21/22 |
| OD-2 | **epics 名义测试文件不落位** — 描述：epics 指定 `tests/unit/interfaces/test_health_dashboard.py`、`tests/integration/test_health_dashboard_integration.py`、`tests/e2e/test_health_dashboard_e2e.py`；按项目四目录规范与功能性命名落位（映射见「测试分类与归属」注记），端到端语义由验收承载 — 触发条件：`tests/e2e/` 目录启用时 — 归宿：测试体系专项 — 承接方：Story 7.7（api-e2e-testing） | Epic 7 |
| OD-3 | **Token 不按 Agent 或任务类型归因** — 描述：1-19 AC 的「按任务类型/Agent/时间范围聚合」中 Agent 维度没有数据来源——`LLMClientPort` 签名无调用者身份、`LLMConfig` 无路由维度（事实 6）。补偿控制：按模型与路由类型拆分，时间范围聚合完整；租户维度同理没有数据来源（`LLMConfig` 无租户上下文——账本是系统级账本，不带 `tenant_id`）；Embedding 与 Reranker 客户端的 token 不入账（账本口径是经 `LitellmLLMClient` 的调用）；逐次调用明细是未来归因的承载面——届时新增可空列前向填充即可，历史不丢（DC-2） — 触发条件：调用上下文贯通到 LLM 客户端时 — 归宿：Epic 11 成本熔断专项 — 承接方：Story 11.3（三级成本熔断器） | Epic 11 |
| OD-4 | **「今日/本月」固定 UTC 日界、不设时区参数** — 描述：与全系统 UTC 口径一致、测试可确定；业界口径同为固定 UTC（AWS Cost Explorer、OpenAI Usage Dashboard），Stripe 的双时区是反例（DC-10）。补偿控制：响应带三个窗口的起始时刻；本地时区展示由前端换算 — 触发条件：出现后端按本地时区出账的需求（如财务对账口径） — 归宿：仪表盘需求专项 — 承接方：届时立项 | V1 |
| OD-5 | **云端 LLM 可用性不入同步探测** — 描述：`CloudHealthChecker.check()` 超时 30 秒且结果缓存 300 秒（`cloud_health_checker.py:31-32`——1-17 AC-5），入同步路径在未命中缓存时必破 500ms 预算。补偿控制：LLM 故障经 Agent 的 FAILED 状态与失败原因间接可见 — 触发条件：可观测性专项立项（异步或缓存探测） — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-6 | **事件处理成功率与消费者滞后不在面板内** — 描述：立项裁定已把发件箱积压、死信待处理数与异常计数纳入 `events` 段（DC-15），但 PRD「事件监听处理成功率 ≥99%」与消费者滞后没有数据源——消费循环尚未拉起（`deferred-work.md:170` 锚位）。补偿控制：待发布行数与最老待发布年龄已覆盖「发布链路停滞」这一主要故障形态；死信的处置入口（CLI 或 API）随该专项一并交付——在此之前「死信待处理 → degraded」规则只在测试数据下触发 — 触发条件：事件消费基建专项立项 — 归宿：事件消费基建专项（与 `deferred-work.md:170` 锚位同锚） — 承接方：届时立项 | 事件消费基建专项 |
| OD-7 | **可用性比率与连续失败计数不做** — 描述：PRD 运维监控表的「服务健康检查连续 3 次失败」与「系统可用性 99%」属定时探测与 Uptime 监控，仪表盘只在被查看时探测。补偿控制：组件级当前状态 + 并发场景成功率口径（AC-9）；承接 7-2-OD-9 的协同结论 — 触发条件：定时探测专项立项 — 归宿：定时探测/Uptime 监控专项 — 承接方：届时立项 | 可观测性专项 |
| OD-8 | **缓存命中延迟分位数不可查询** — 描述：`record_cache_latency` 的样本只进不可查询的 deque。补偿控制：缓存段展示命中率与估算节省 tokens — 触发条件：V1-EV6（真实评估调用延迟遥测）立项 — 归宿：监控域扩展专项 — 承接方：届时立项 | V1 |
| OD-9 | **请求级 RED 指标不做** — 描述：只对检索入口打点，不做每路由延迟；新增中间件会改变 7-3 锁定的中间件层序。补偿控制：检索延迟是 epics AC 点名的指标 — 触发条件：可观测性专项立项 — 归宿：可观测性专项（7-3-OD-11 关联） — 承接方：届时立项 | 可观测性专项 |
| OD-10 | **性能与超时口径属架构扩展** — 描述：epics「仪表盘数据刷新延迟 P95<500ms」无测量对象定义（本 Story 定为 admin 请求的端到端时延）；探测超时 2 秒、RabbitMQ/MinIO 探测内层超时 0.8 倍、账本入账等待上限 1 秒、P95 样本下限 20、数据段读取预算 2 秒（代码审查 Round 1，DC-26）、积压超期 300 秒、窗口 10 分钟、趋势 24 小时在 architecture.md 无对应参数。补偿控制：以代码常量承载并写入架构文档交付注记 — 触发条件：性能基线专项或架构评审 — 归宿：架构评审 — 承接方：同 7-3-OD-10 | 架构评审 |
| OD-11 | **检索延迟窗口是进程内滑动窗口** — 描述：重启归零，只反映最近 10 分钟；长期趋势由 Prometheus 直方图承载，而仓内部署面尚无 Prometheus 栈接线 — 触发条件：部署专项接线 Prometheus（`deploy/kubernetes/metrics/prometheus.yaml` 纳入 ArgoCD 管理） — 归宿：部署专项 — 承接方：届时立项 | 部署专项 |
| OD-12 | **存量 Gauge 不由仪表盘代写** — 描述：`sisys_agent_sessions_active` 等四个 Gauge 仍无生产写入方——查询面零副作用纪律优先 — 触发条件：同 7-3-OD-11 — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-13 | **新基础端口落 domain，既有 MetricsPort 族留在 application** — 描述：按设计规则 R1 落 domain（7-3 的限流与注入检测端口同款）；既有 `MetricsPort`/`CacheMetricsPort`/`ExceptionMetricsPort` 与 5.7 的追踪端口留在 application/ports（5.7 的「追踪非领域概念不设 domain 端口」口径）——同类端口两层分居 — 触发条件：端口治理专项 — 归宿：端口治理专项 — 承接方：届时立项 | 端口治理专项 |
| OD-14 | **不承接 Story 1-12 的安全监控仪表盘 API** — 描述：epics 表写 Story 7.4「依赖 Epic 1 Story 1.12」，而 1-12 的 AC-4 下列有「安全监控仪表盘 API ⚠️ 待实现」（`stories/1-12-equilibrium-level-3-compliance.md:173`）——那是等保入侵防范面的安全仪表盘，其依赖的路由尚未挂载（`7-2-DF3`）。补偿控制：本 Story 的组件健康与 Agent 健康覆盖「系统运行状态」，安全监控面维持 1-12 的登记 — 触发条件：等保接线专项立项 — 归宿：等保接线专项 — 承接方：届时立项 | 等保专项 |
| OD-15 | **成本明细的保留策略不在本 Story 定** — 描述：逐次调用明细默认全量保留（本 Story 不删除任何成本数据）；LiteLLM 的花费日志同样默认无限增长、由使用方另配保留期。量级评估：LLM 调用秒级、日均千级——年百万行量级，`occurred_at` 索引下窗口聚合仍在毫秒级。补偿控制：迁移与索引在位、聚合查询走索引 — 触发条件：明细行数达百万级或窗口聚合查询超出性能预算 — 归宿：Epic 11 成本专项 — 承接方：Story 11.3（与 OD-3 同承接方） | Epic 11 |
| OD-16 | **CLI 触点偏离 interface-design 的规划形态** — 描述：§4.3.7 规划 `sisys system monitor [--metric <name>] [--format json\|table]` 为「监控指标查询」、用例映射为 `SystemOperationsUseCase`（`interface-design.md:303`、`architecture.md:212`——该用例类全仓零命中）；落地为 `monitor [--format json\|table\|pretty]` 输出仪表盘快照（无 `--metric`）、`health` 输出组件健康、两级命令形态、消费 `health_dashboard_use_case`、退出码恒 0。补偿控制：指标文本面仍由 `/system/metrics` 承载；脚本判定解析 JSON 的 `status` — 触发条件：指标结构化读面或 `sisys system auth` 族立项 — 归宿：命令扩展专项 — 承接方：`7-1-DF2` 的顺延清单 | 7-1-DF2 |
| OD-17 | **发件箱行的保留清理没有宿主** — 描述：`cleanup_old_published_records` 在 `src/` 内零调用，`published` 行无界增长，`count_by_status` 是 O(N) 的全表分组——本 Story 不加过滤、不接清理。补偿控制：`oldest_pending_at` 走状态索引、代价只随 pending 行数增长 — 触发条件：`event_outbox` 行数达十万级或该查询超出性能预算 — 归宿：事件消费基建/定时任务专项 — 承接方：与 `deferred-work.md:170` 锚位同锚 | 事件消费基建专项 |
| OD-18 | **Agent 状态迁移在生产链路没有写方** — 描述：`src/` 内唯一的 Agent 持久化是实例化时的 `save`（状态恒 `idle`），`start()`/`complete()`/`fail()` 零调用（事实 31）——仪表盘 Agent 段的 `status`/`health`/`failure_reason` 与两个计数在生产环境恒为缺省值，「Agent FAILED → degraded」规则暂无生产触发面。补偿控制：承载面（枚举、映射、只读评估通道、规则）已就位并有验收；业务价值如实标注；写方接入时须遵守 `Agent.fail()` 的 `failure_reason` 写入契约——只写稳定类别名或脱敏摘要，该字段经仪表盘 REST / CLI 原样输出（代码审查 Round 3） — 触发条件：Agent 工作链接入状态机持久化 — 归宿：Agent 运行时专项 — 承接方：届时立项 | Agent 运行时专项 |
| OD-19 | **进程级状态段只有单进程语义** — 描述：滑动窗口、缓存计数、异常计数都是处理该请求的进程的本地状态；生产副本意图为 3（现实际渲染为 1），多副本下各副本数字不同、无流量副本的窗口恒空。补偿控制：响应字段 description 标注「本进程」；跨进程趋势由 Prometheus 直方图与计数器承载 — 触发条件：多副本部署生效或接入 Prometheus 聚合 — 归宿：可观测性专项 — 承接方：与 `agent_checkpoint.py:262-267` 的同款风险登记同锚 | 可观测性专项 |
| OD-20 | **CLI 面无认证/角色门** — 描述：HTTP 面同一份数据要 admin，CLI 面任何能在主机上执行 `sisys`（持 `.env`）的用户可读——7-1 的既定口径是「CLI = 受信运维进程」。补偿控制：该用户已持数据库凭据与 JWT 密钥，权限本就更大；部署面校验 `.env` 权限 0600、`sisys` 仅运维组可执行 — 触发条件：`sisys system auth` 族立项 — 归宿：命令扩展专项 — 承接方：`7-1-DF2` 的顺延清单 | 命令扩展专项 |
| OD-21 | **告警类指标不在本 Story** — 描述：PRD 运维监控表的「Token 消耗超预算 20%」、interface-design §16.2 的「LLM 调用延迟 P95 > 10s」「Token 成本节省比率」与 §16.2 其余告警指标（Skill 加载延迟、工具调用准确率、单次任务成本、提示注入、CLI 可用性）——仪表盘是拉取式、不含告警，也不持有预算基线。补偿控制：Token 用量与成本、逐次调用耗时（账本 `latency_ms`）、缓存节省的原始值已可读 — 触发条件：Epic 11 成本熔断与可观测性专项立项 — 归宿：Epic 11 / 可观测性专项 — 承接方：Story 11.3（成本）、届时立项（其余） | Epic 11 |
| OD-22 | **安全监控与合规监控两行不在本 Story** — 描述：PRD 运维监控表的「异常登录检测」「审计日志完整性」属安全与审计域，被引为 Story 来源须显式划出。补偿控制：组件健康与 Agent 健康覆盖「系统运行状态」 — 触发条件：等保接线/审计专项立项 — 归宿：等保接线与审计专项 — 承接方：届时立项（与 OD-14 同族） | 等保专项 |
| OD-23 | **追踪缺省关闭——AC-6 只在启用追踪的部署生效** — 描述：`PHOENIX_TRACING_ENABLED` 缺省 false，部署面没有采集端；span 的发射、键注册与验收证据都在，管道接通前不会进入任何后端。补偿控制：InMemory 导出器的验收证据 — 触发条件：部署面接入 Phoenix/OTel Collector — 归宿：部署专项 — 承接方：与 OD-11 同承接方 | 部署专项 |
| OD-24 | **USE 类饱和度指标不做** — 描述：architecture.md §14.4 的 USE 指标里，本 Story 只承接发件箱积压；连接池饱和度（PG 15/Redis 100 的在用数——`engine.pool.checkedout()` 有先例）是最贴近本设计的饱和信号，但不在 epics 点名范围。补偿控制：AC-9 的并发与连接无泄漏断言；探测与业务流量共用连接池——池饱和与组件不可达同为 `timeout`、不可区分，口径见 DC-26（代码审查 Round 3）；分离手段是探测走独立小连接池——须改 `ConnectionManager.health_check()` 的既有端口语义并另管一个池，归本专项；同批处理 PostgreSQL / Qdrant / Neo4j 三个连接管理器的 `health_check()` 吞异常零日志（仅 Redis 记 ERROR）——探测失败无根因日志（代码审查 Round 4） — 触发条件：可观测性专项立项 — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-25 | **接口层覆盖率 ≥85% 以逐文件自检承载** — 描述：epics 要求接口层覆盖率 ≥85%，仓内分层门禁脚本只有 domain/application/infrastructure 三档。补偿控制：接口层新增与改动文件各 ≥85% 的逐文件自检（Task 10 门禁自检） — 触发条件：门禁脚本增设接口层档 — 归宿：测试体系专项 — 承接方：Story 7.6（api-contract-testing-openapi）的姊妹项或届时立项 | Epic 7 |

---

### 🔧 文档审查修复 Docs Review Fixes [文档审查/修订必选]

> 如果本 Story 经过 `bmad-review-adversarial-general` 审查，在此记录所有对故事文件的修复项。
> **编号规则：** `R<n>-<nn>` = 文档审查第 n 轮第 nn 项（与代码审查留项的 `D#`、偏离声明的 `OD-n` 分属三个命名空间）。修复项的承载章节见「修复方案」列。

**Round 1（2026-12-08；v1.2.0）——74 项：P0×7 + P1×25 + P2×37 + P3×5**
取证方式：D1 四视角代码调研（网关/认证/CLI/openapi；Token/LLM/检索延迟；Agent/事件/探测/追踪；测试基建与验收可行性——约 190 组行号锚点机械核对）+ D2 三视角审查（内部一致性；科学性与可行性推演——35 场景三轴 + 状态规则枚举；安全/性能/运维与需求覆盖）+ 业界对标（MinIO Healthcheck API、Prometheus Security model 的一手原文）。七路结论中的关键事实全部经主会话对照源码独立核实后采信；调研员之间的两处事实冲突由主会话读源码定谳。**审查新增范围**一项（R1-01 死信表入迁移链）标注「审查新增·未追认」。**证伪留痕**（被实测或推演推翻的调研/审查结论，不落文，防后续轮重推）：①「对不存在的 collection 检索三路均失败抛 `HybridSearchError`」——稀疏通道自身吞异常返回空列表，调用以空列表成功结束；②「RabbitMQ 探测内外层超时相等即可自行失败」——外层定时器先注册必先触发，内层须严格小于外层；③「`percentile` 对 q∈{0.5, 0.95, 0.99} 有浮点误差」与「闭集内无浮点偏差」——两者都对：闭集内无偏差、任意 q 有误差面，解法是把分位点收敛为闭集；④「LLM 调用耗时取末次尝试」与「取重试块整体端到端」——取后者，与字段语义「端到端」一致；⑤「按时间窗加模型名清理真实 LLM 场景的账本行」——该行与其他测试的真实 LLM 行不可区分，改为不清理并披露；⑥「MinIO 探测用专属 `urllib3` 客户端加专属线程池」——`urllib3` 不是直接依赖，改走官方免认证健康端点（`httpx` 异步、可取消、不占线程）；⑦「账本保留两次聚合查询、结果不合并」——采纳单次聚合查询；⑧「Agent FAILED 增加时间窗」——FAILED 是当前状态，保持规则、如实披露语义；⑨「CLI 非 healthy 退出码 3」——不扩展 7-1 的退出码契约，明确退出码恒 0。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R1-01 | 死信表不在迁移链也不在共享 ORM 元数据——`events` 段死信读面在全新部署与验收环境不可达，系统恒非 healthy | P0 | **审查新增·未追认**：模型迁入共享模型包（原模块 re-export）+ 迁移 `020`；事实 28 重写；AC-12、端口表、方法契约、数据模型、Task 5 循环 C、接线清单、回归面、File List、项目结构、台账处置清单、DC-22（R2 勘误：承载位是数据模型节、端口表与 Task 5 循环 C——「方法契约」一栏当时未改；2026-12-08 用户已裁定纳入本 Story 执行） |
| R1-02 | `events` 段三子源 `gather` 并发却共用请求 session——`AsyncSession` 并发语句非确定性抛 `InvalidRequestError`，`outbox` 间歇为 null | P0 | 三子源顺序执行、仅进程内异常计数可并发；事实 33；AC-12、端口契约表、设计要点、Task 6 循环 C（串行断言与变异）（R2 勘误：端口契约表当时漏改——R2 已在 `HealthDashboardPort` 方法契约补「三子源顺序执行」；「共用请求 session」的论证已被 R2-03 改为三读面各自独立会话） |
| R1-03 | 直方图边界锁照做必红：锁定版 `Histogram.DEFAULT_BUCKETS` 含末位 `INF`（15 元组），semconv 是 14 边界 | P0 | 断言改为「有限部分逐值相等」、semconv 边界在测试内字面量镜像；AC-5、技术要点、Task 1 循环 B |
| R1-04 | Token 验收断言「今日与本月都等于 `by_model` 之和」不可能同时成立（共享库下必红、另一侧恒真）；`by_model` 归属窗口未定义；两次聚合查询结果重叠无合并规则 | P0 | 账本改单次聚合查询、`by_model` 定为本月窗口并补 prompt/completion 列；断言改为「本场景模型逐值相等 + `month == Σby_model` + `today ≤ month`」；AC-4、DTO 表、端口契约、DC-21、设计要点、Task 6、场景表 |
| R1-05 | `--mock` 输出字面量 `mock: true` 在三种格式下都不成立（JSON 是带引号的 `"mock": true`） | P0 | 场景与单测改 `--mock --format json` 断言 `"mock": true`；`--dry-run` 断言载荷 `port` 字段；AC-8、事实 36、Task 8、场景表 |
| R1-06 | Subtask 7.10 把 `operationId` 纳入 yaml↔运行时对账——仓内路由不显式声明 `operation_id`，运行时 operationId 是路由函数名，必红 | P0 | `operationId` 只断言存在性与 camelCase；对账域明确为方法集 + 响应 schema 字段名集合；AC-10、API 契约节、Task 7 循环 C |
| R1-07 | `events` 段 `available` 语义三处矛盾（AC-1「任一数据源失败即 `available=false`」对 AC-12「三子源全失败才 false」） | P0 | AC-1 区分「段整体失败」与「单子源失败」；`components` 段哨兵恒定并退出段级容错用例；AC-1、AC-12、Task 6 循环 C、DTO 表 |
| R1-08 | CLI 进程内直调未写前后双清纪律——控制器经 `asyncio.run` 另起循环，复用绑定共享循环的连接池单例会跨循环出错、直调后不清会残留 | P1 | `_invoke_cli` 形态（前双清 → `SystemExit` 兜底 → 后双清）；CLI 场景 teardown 不关池；R6 规范、隔离表、事实 36 |
| R1-09 | admin 门对账只识别「下划线本地辅助函数 + 路由函数按名直接调用」——`Depends(_require_admin)` 等三种常见写法落码即红 | P1 | AC-7、Task 7 循环 A 钉死判定写法；事实 37 |
| R1-10 | Redis `scan_iter` 未指定 `count`——缺省步进 10，全库约 1.8 万键实测数百毫秒，击穿 AC-9 预算 | P1 | `scan_iter(match=…, count=1000)` + pipeline；单测断言调用参数；事实 34、AC-3、`list_all` 契约、设计要点、Task 5 循环 A |
| R1-11 | `list_all(limit=200)` 在 SCAN 任意顺序上先截断后排序——「最近 200 个」不成立、计数被低估；过期键与损坏条目的处理未分述 | P1 | 仓储只设安全上限 1000，排序/截断/计数归聚合服务（计数在截断前）；`hget` 得 None 视为过期、静默跳过；AC-3、`list_all` 契约、`DashboardPolicy.agent_scan_limit`、Task 5/6 |
| R1-12 | 共享库恒有超期待发布行——`status == "degraded"` 的端到端断言无判别力；「三种系统状态各有端到端场景」失实 | P1 | Neo4j 场景改断言组件条目与 `detail`；检索超目标场景以 `within_target == false` 为主锚；`healthy` 改由规则表单测承载；场景表、覆盖率节、场景推演留痕 |
| R1-13 | 「不得 import `AgentCheckpointPort`」与「必须用 `from_snapshot`」同住一个模块——按模块解读则自相矛盾 | P1 | 守护改为名字级（零名字引用、零端口名解析）；AC-3、AC-11、六边形落点纪律④、Task 9.2 |
| R1-14 | 评估记录形态与验收写法不符——`EvaluationCheckpoint` 七字段含五个分数；`record` 的签名未写；快照键与 TTL 未写 | P1 | 事实 12 重写；AC-3 与场景表补调用形态、`evaluation_history[-1]`、键名与清理条款 |
| R1-15 | 路由分类与定价以 `response.model` 优先——供应商回显的带日期快照名未命中云端集合会误判 `local`、单价差一个量级 | P1 | 生效模型名一律取请求侧 `config.model`；DC-24；AC-4、记录器契约、Task 3 循环 C |
| R1-16 | 场景「对不存在的 collection 检索（预期失败）」机理失实——稀疏通道吞异常，调用以空列表成功结束 | P1 | 场景不以结果形态为前置；AC-5、事实 9、场景表、场景推演留痕 |
| R1-17 | `TokenUsageQuery` 抛 201 且住在值对象模块——违背异常设计口径（`__post_init__` 不变量 → 242）与「查询对象定义在端口文件」约定；`start == end` 被拒 | P1 | 改 242 并移入端口文件；`start == end` 合法空窗；值对象表、端口契约、异常契约、Task 3 循环 A |
| R1-18 | 「两个 tokens 任一为 `None`」与真实形态不符——解析器已滤除 None 值，缺失形态是键不存在 | P1 | AC-4、记录器契约、事实 6、Task 3 循环 C/D 改「键缺失或非整数」 |
| R1-19 | 「具名规则计数 11 → 12」口径不准（现为 10 具名 + 1 缺省，锁的是总数）；联动位点未点全 | P1 | 统一为「规则总数 11 → 12、具名 10 → 11」并列出联动位；AC-7、Task 7 循环 B、回归面、既有测试改动面注记 |
| R1-20 | 场景表「`health.section.*` 恰 5 个」是五段时期残留（AC-6 正文是 6 个） | P1 | 场景表改 6 |
| R1-21 | 验收文件缺迁移保障——新表可能晚于「写入账本记录」场景建出，CI 目录随机排序下必红 | P1 | Background 步骤复用 `ensure_alembic_migration` 形态；事实 35、R6 规范 |
| R1-22 | RabbitMQ 探测「内层超时等于外层预算」时外层必先触发——内层自行失败不可达，`detail` 取值摇摆 | P1 | 内层取 0.8 倍并映射 `TimeoutError` 为 `timeout`；`ComponentProbePort` 契约、DC-6、Task 4 |
| R1-23 | MinIO 同步探测进线程不可取消，且 minio-py 客户端缺省超时 5 分钟——黑洞时每次构建留下挂 5 分钟的线程、占用共享默认执行器 | P1 | 改走官方免认证健康端点（`httpx` 异步 HEAD、超时等于预算）；DC-19、事实 13/38、AC-2、探测契约、Task 4、技术要点（R2 勘误：承载位是事实 13——事实 38 不含 MinIO 内容） |
| R1-24 | LLM 主链内联等待账本写入且无等待上限——池耗尽时每次 LLM 返回最长多等 30 秒；账本失败会连带漏掉 Prometheus 计数 | P1 | `asyncio.wait_for(…, 1.0)` + `metrics` 转发在前；DC-20、AC-4、记录器契约、Task 3 循环 C/D |
| R1-25 | nearest-rank 的 P95 在 n ≤ 19 时恒等于最大值——一次慢检索即令系统降级 10 分钟 | P1 | `min_samples_for_target=20`，样本不足时 `within_target` 为 null；DC-5、AC-5、DTO 表、规则表、Task 6 |
| R1-26 | Agent 状态机在生产链路没有写方——Agent 段在真实环境恒为 `idle`，与「每个数字都有真实数据源」的表述冲突 | P1 | 新增事实 31 与 OD-18；业务价值如实标注承载面；AC-3 补披露 |
| R1-27 | PostgreSQL 断链时 `events` 段（发件箱与死信读面走请求 session）同降级——AC-1「只有对应段降级」在该形态不成立 | P1 | AC-1 改「未依赖该数据源的段照常返回」；AC-1 验证项与场景表补 `events` 段同降级的期望 |
| R1-28 | DTO 可构造「不可用但未降级」的段并推导为 healthy；`build_degraded` 无定义；`failed_components` 类型未定 | P1 | 段哨兵公共不变量与顶层守卫；`build_degraded` = 六段 `degraded` 的逻辑或；`failed_components` 定为 int；AC-1、AC-6、DTO 表、Task 6 循环 A/B |
| R1-29 | `gather(return_exceptions=True)` 会把子任务的 `CancelledError` 当结果吞掉——「`CancelledError` 透传」按原描述实现必红 | P1 | 返回后扫描结果、遇 `CancelledError` 立即 raise；段级 except 只捕获 Exception；端口契约表、设计要点、Task 6 循环 C |
| R1-30 | 「探测全部基础设施组件」等需六服务的场景缺动态跳过守卫与服务 marker——缺服务时是红不是 skip | P1 | TCP 探活门控 + `neo4j`/`minio`/`qdrant` marker；R6 规范、AC-2 验证项、集成测试行 |
| R1-31 | 共享数据上的三处精确增量（死信「恰为 1」、趋势桶「等于」、LLM「递增 1」）在其他 worker 并发写入下偶红 | P1 | 改「不少于」并要求本场景条目可定位；AC-4、AC-12、场景表 |
| R1-32 | 响应形状冲突：组件条目在 AC-2 是扁平、在 DTO 是嵌套；Token 窗口嵌套 `consumption` 而 `trend`/`by_model` 扁平；`display_name` 无消费方 | P1 | 值对象扁平化（`ComponentProbeResult`、`TokenUsageBucket`/`Totals`），去掉 `display_name`；值对象表、DTO 表、AC-2、AC-4 |
| R1-33 | `error_code` 三种口径（异常码 / 类型名 / 两者都写） | P2 | 统一单值口径：领域异常写码、非领域写 `UNCODED:<类型名>`、多子源取第一个；DC-18、设计要点、异常契约 |
| R1-34 | `HealthStatus.UNKNOWN` 无任何产生点 | P2 | 从枚举移除，并写明三值的字面值；值对象表、Task 4 循环 A |
| R1-35 | 规则表有而 AC 无的两条规则（Agent FAILED、活跃会话达上限）；「检索 P95 超目标」未定任一操作还是全部 | P2 | 两条规则写入 AC-3；超目标定为任一操作并写入 AC-5；Task 6 循环 B |
| R1-36 | `test_arch_rest_api.py` 的认证依赖检测器不覆盖新路由文件（原文「自动纳入」失实）；domain 全文子串扫描含 `sqlalchemy`（docstring 写到即红） | P2 | 回归面行重写；AC-11 与 Subtask 9.2 增新路由的认证依赖 AST 断言；六边形落点纪律② |
| R1-37 | 文档同步清单落点不可执行：§13.5 是规划态目录树且 CLI 条目已存在；漏 §13.3 端点汇总、openapi `info.description`、`SystemOperationsUseCase` 映射、`monitor` 语义改写 | P2 | 文档同步清单重写并增两行；OD-16 |
| R1-38 | AC 一致性校验表缺五行（CLI 命令响应延迟、云端模型路由占比、Token 成本节省、运维监控告警阈值、聚合查询延迟） | P2 | 补行并给出处置；账本聚合加耗时断言 |
| R1-39 | 计数与引用口径残留：「事实 1~26」「既有四处注册的增注」「七个新注册端口与四个端口的方法扩展」（同一端口被计入两类） | P2 | 改「事实 1~38」「六处」「七个新注册端口与另三个既有端口方法扩展」；DC 来源、落点注记、AC-11、端口契约、项目结构 |
| R1-40 | `_structure_diffs`「复用形态」口径不清——7-2 的对账域不含响应 schema 且函数私有；「15 个响应 schema」只点名 4 个 | P2 | 明确照写形态并自行扩展响应字段对账；补全 15 个 schema 名单；API 契约节、Task 0.2、AC-10 |
| R1-41 | 记录器插入点未钉死——`structured_generate` 在 Schema 转换失败时用量已发生却会漏记；耗时口径两处冲突（围绕 `acompletion` 与端到端） | P2 | 插入点定在解析成功后、Schema 转换前；耗时定为重试块整体端到端；记录器契约、AC-4、Task 3 循环 D |
| R1-42 | `date_trunc(… AT TIME ZONE 'UTC')` 读回是 naive datetime——值对象带时区守卫会令 `tokens` 段恒降级；float 成本求和的结合序会让「逐值相等」偶红 | P2 | 仓储读回补 UTC；成本以 `Decimal` 求和、守卫用 `math.isclose`；端口契约、设计要点、值对象表、Task 3 循环 B |
| R1-43 | 真实 LLM 场景的账本行无法按唯一模型名清理；账本口径（Embedding/Reranker 不入账）未披露 | P2 | 行不清理并披露；OD-3 补口径边界；AC-4、R6 规范、隔离表 |
| R1-44 | 入参校验失败（亚毫秒）会被记入延迟样本，拉低 p50/p95 | P2 | 计时起点在入参校验之后；AC-5、Task 2 循环 A/B |
| R1-45 | P95 采样口径照搬 7-3（200 次）不适合仪表盘；缺连接无泄漏断言；「PG 往返」未说明不含探测的 `SELECT 1` | P2 | 预热 5 次 + 采样 50 次；补 PG 池检出回基线与 Redis 池可取满；口径改「业务查询」；AC-9、Task 10 |
| R1-46 | PG 往返计数的安装点未写——HTTP 路径下两类会话来源不同 | P2 | 改用 SQLAlchemy `before_cursor_execute` 事件钩子（官方机制、非替身）；AC-9、Task 10 |
| R1-47 | `record_exception` 的入参是两个字符串而非异常对象 | P2 | AC-12 与场景表改写调用形态 |
| R1-48 | `exceptions.total` 的口径风险未披露——计数源只有 REST 入口链、被 401/429 主导 | P2 | 字段 description 披露；增派生字段 `server_errors`；AC-12、DTO 表、方法契约（R2 勘误：事实 33 与异常计数无关，口径披露在 DC-17） |
| R1-49 | 死信降级规则无处置路径——消费基建上线后首条死信即令系统永久 degraded | P2 | DC-16 与 OD-6 补处置入口归宿 |
| R1-50 | 账本表约束不完备（三列未声明非空、无合计 CHECK、无 `length(model) > 0`）；无租户列的含义未说明 | P2 | 约束补全并具名、以模型声明为准；OD-3 补租户维度；数据模型节 |
| R1-51 | CLI JSON 与 HTTP 面序列化不一致（`default=str` 的时间形态、嵌套 dataclass 被 repr）；`health` 的 json/pretty 输出未定义；CLI 摘要列出在 CLI 进程恒为空的进程级三项 | P2 | `monitor --format json` 取响应模型 `model_dump(mode="json")`；定义 `health` 输出；摘要去掉进程级三项；DC-23、AC-8、Task 8、场景表 |
| R1-52 | 「把窗口时区改成本地时区」的变异在 UTC 的 CI 环境不会红 | P2 | 用例注入 `TZ` 加 `time.tzset()`；Task 6 循环 C |
| R1-53 | 「追踪未启用 → 导出器零 span」恒真 | P2 | 改为先断言 `create_span` 句柄为 None；AC-6、场景表 |
| R1-54 | 「追踪族零改动」与同循环「追加键字面断言」自相矛盾；键字面断言「追加或并入服务单测」时序矛盾（服务单测文件此时尚未创建） | P2 | 钉死落位 `test_tracing_decorator.py`；回归面行与 Task 5 循环 B 改写 |
| R1-55 | 接线清单与测试分类表的 Task 归属错标（评估快照通道标 Task 5；端到端集成标 Task 7） | P2 | 改 Task 6 与 Task 10；追溯矩阵 AC-3 行增 Task 9 |
| R1-56 | Git 情报失实（「最近 45 个提交几乎全部属 7-3」）；1-19 引文非逐字；业务价值三处措辞失实（「唯一的系统端点」「没有估算值」「Phoenix 管道」） | P2 | 逐处改写 |
| R1-57 | 回归命令以 `-o addopts=…` 整串覆盖，丢掉 ini 的 `--dist loadgroup`——`xdist_group` 失效 | P2 | 两处命令改为沿用 ini；隔离表增行 |
| R1-58 | 断链会被静默解除——`get_test_env()` 每次调用同步端口类环境变量（测试端口模式下强制覆写）（R3 勘误：「每次调用都会同步」失实——`get_test_env()` 是单例缓存，只在首次计算时同步；处置改为「不清缓存、先登录再断链」） | P2 | R6 规范补「断链后不得调用触发 `get_test_env()` 的助手」（R3 订正处置：`get_test_env()` 是单例缓存，改为「不清缓存（不调 `reset_test_env()`）、先登录再断链」） |
| R1-59 | `InMemoryDeadLetterQueue.count_pending` 写成「同步实现」——Protocol 全 async，`await` 会抛 `TypeError`；两个显式继承 Protocol 的实现的新方法会被 `hasattr` 放过 | P2 | async 签名；行为断言；方法契约、AC-12、Task 5 循环 C、事实 30 |
| R1-60 | 评估快照读取至多 200 次 `load` 的并发度未定——无界 `gather` 会击穿非阻塞的 Redis 池 | P2 | `asyncio.Semaphore(8)` 有界并发；AC-3、设计要点、Task 6 循环 C |
| R1-61 | `count_by_status` 全表分组的代价随 `event_outbox` 无界增长——清理方法没有生产调用方（原文「由 91-2 的清理扩展承担」失实） | P2 | 设计要点改写；OD-17 |
| R1-62 | `oldest_pending_at` 只看 `pending` 的论证缺失（`failed` 瞬态、`archived` 终态） | P2 | AC-12 与 DC-16 补状态机论证；事实 27 补状态机 |
| R1-63 | 进程级状态在多副本部署下的语义未披露 | P2 | OD-19；AC-1/AC-5 字段 description、事实 32、DC-17（R2 勘误：多副本语义在事实 32 与 OD-19，不在 DC-8；DC-17 只披露累计口径与计数源） |
| R1-64 | CLI 面无认证/角色门、真实成本经免认证指标端点暴露两处授权不对称未披露 | P2 | DC-8 补两处不对称与补偿控制；OD-20 |
| R1-65 | 接口层覆盖率 ≥85% 落为自检目标但无 OD 编号 | P2 | 覆盖率节改写；OD-25 |
| R1-66 | `detail` 在 `health_check()` 返回 False 的路径上无定义（真实断链最常见的形态） | P2 | 增 `check_failed`；AC-2、探测契约、Task 4 |
| R1-67 | 用例方法名未定、`health` 命令两级形态未注、`UDMRConfig.enabled` 主开关未说明、`ContractGate` 对原地扩方法恒判兼容未注 | P2 | 逐处补注（`execute()`、两级命令、主开关关闭即空集、兼容判定以契约测试为准） |
| R1-68 | 需求覆盖缺口无 OD：Token 超预算告警、LLM 延迟分位数、成本节省比率、安全/合规监控两行、追踪缺省关闭、USE 饱和度、死信处置入口 | P2 | OD-16 ~ OD-24 逐条登记；台账处置清单范围更新 |
| R1-69 | 判环 DoD 是模板残留（「使用 ruff/isort」） | P2 | 按现实改写；Task 9 |
| R1-70 | CLI 退出码未定；`--dry-run`/`--mock` 的「零端口解析」无验收观测形态 | P3 | 明确退出码恒 0；零端口解析由单测 stub 计数承载 |
| R1-71 | 探测契约里「探测实现自身不设超时」与「唯一例外」表述冲突 | P3 | 契约行改写 |
| R1-72 | 模板 `pass` 步骤的口径（AC-1~AC-5 都有）；门控锚点（Qdrant 门控在 `:126-136`、embedding 门控不是 TCP 探活）；`reset_session` 写法；`test_acceptance_phoenix_tracer.py` 行范围 | P3 | 逐处订正 |
| R1-73 | 行号锚点微偏族：`redis_adapter.py:71-75`、`test_exception_metrics_adapter.py:70-74`、`cost_metrics_handler.py:103-113`、`entity_extraction_llm :2324-2335`、`otel_config.py:167-274`、`hybrid_search_service.py:71-176`、契约测试 `:71-126`、`test_event_bus_architecture.py:79-88`、`architecture.md:166-187` 与 `:2158-2203`、Epic 21 `:3354` | P3 | 逐处订正 |
| R1-74 | 其余措辞：事实 3「`Summary(` 零命中」、事实 9「位置参数构造」、DC-12 论据、台账顺延清单漏 `audit query` 与 `config show`、README 条件同步注记、epics 实施指南引用、PG 包装 103 的先例锚 | P3 | 逐处订正 |

**Round 2（2026-12-08；v1.3.0）——37 项：P0×5 + P1×17 + P2×14 + P3×1**
取证方式：D1 两路（Round 1 修复的组合交互核查；Round 1 新增锚点与机理的回归核查 + 传播完备性——清单外 35 组新增锚点 33 组相符）+ D2 一路（修订后 35 场景三轴推演 + TDD 可满足性 + 状态规则枚举 + 新设计决策科学性）。原计划的四路中有三路被账户 5 小时用量上限中止且无可采信成果——由主会话合并为两路重跑。关键证据全部经主会话独立核实：asyncpg 断链裸穿 `ConnectionRefusedError`（仓内先例捕 `(SQLAlchemyError, OSError)`）、`get_test_env()` 是进程级单例缓存、`reset_session(token)` 必须传 Token、`asyncio.run` 之后主线程无当前事件循环、`nullable: true` 是 OpenAPI 3.0 关键字、7-3 断链先例同时设 `*_HOST`、`UDMR_ENABLED` 不门控默认客户端与价目表、`L4` 入口在 embedding 报错时到不了 `HybridSearchService`。**本轮两处 P0 是 Round 1 修复的自引入破口**（DTO 公共不变量与 `events` 段互斥；`server_errors` 的推导越层引用 interfaces 的 HTTP 映射）。**证伪留痕**：①「断链场景 teardown 先清理后 `monkeypatch.undo()` 必红」——清理助手读的是进程级单例缓存的 `get_test_env()`，Background 探活已预热，不受断链影响（降为说明性注记，R2-36）；②「MinIO 探测路径取 `/minio/health/live`」——`live` 永不返回 503，`cluster` 的 503 才是可判别形态，取 `cluster`；③「检索超目标场景应放弃 `status == "degraded"` 断言」——手工装配 `probes` 取空元组即脱离真实探测，保留断言；④「RabbitMQ 内层超时放大的变异可由聚合服务测试杀死」——内外层都产 `timeout` 无法区分，须直接对 `probe()` 包外层 `wait_for` 观测。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R2-01 | DTO 公共不变量「段可用时 `error_code` 为 None」与 `events` 段「单子源失败 → `available=true` 且带 `error_code`」互斥——照做构造即抛 242（Round 1 自引入） | P0 | 不变量改为「`degraded=False` 时 `error_code` 为 None」；`HealthDashboardPort` 方法契约补「单子源失败置 `degraded` 并带 `error_code`」 |
| R2-02 | `server_errors` 的推导要查 `EXCEPTION_HTTP_MAP`——该表住 interfaces 层（application 不得 import），且以异常类为键、有 `isinstance` 回退与「未映射按 500」，无法由码串直查（Round 1 自引入） | P0 | 新增 DC-25：`exception_handlers.py` 增公开辅助 `get_server_error_codes()`，组合根调用后以 `frozenset[str]` 注入聚合服务；DTO 不变量降为 `0 <= server_errors <= total`；构造参数、接线内省锚、变异清单、验收断言（5xx 码计入、4xx 码不计）同步 |
| R2-03 | 三个 PG 读面共用请求 session：任一读的 SQL 级错误会中止共享事务——连坐其余读，并令 `SessionMiddleware.commit()` 把 200 变 500 | P0 | `count_by_status`/`oldest_pending_at`/`count_pending` 始终经 `session_factory` 走独立短只读会话（与账本 `query` 同款）；方法契约、设计要点、AC-12、Task 5 循环 C、Task 6 循环 C、接线清单与集成测试行同步；三子源仍顺序执行（确定性与短路语义） |
| R2-04 | 死信场景误写 `reset_session`（必须传 Token）；`enqueue`/`get_by_status`/`mark_action_taken` 都取请求 session——只包 `enqueue` 时断言与收尾必抛「No AsyncSession in context」 | P0 | 三处都在 `async with session_context(resolve("session_factory")):` 内执行；免 Token 复位是 `clear_session()`；发件箱场景与清理 SQL 占位符（asyncpg 的 `$1::uuid[]`）一并订正 |
| R2-05 | `_invoke_cli`「直调后再双清」若用带关池的清缓存辅助，会在已关闭的私有循环上报错 | P0 | 清缓存辅助分两个：带关池版只用于共享循环路径与直调前；直调后与 CLI 场景 teardown 用零 IO 的裸双清（7-1 `:135-142` 形态） |
| R2-06 | PG 断链时 asyncpg 裸穿 `ConnectionRefusedError`（`OSError` 子类）——只捕 `SQLAlchemyError` 时 `error_code` 落 `UNCODED:…` 而非 103，规格里的测试测不出 | P1 | 三处读面的包装捕获集合定为 `(SQLAlchemyError, OSError)`（先例 `src/infrastructure/storage/postgresql/repository/isolation_switch_log_repository.py` 捕 `(SQLAlchemyError, OSError)` 的两处先例）；单测增裸穿形态、变异增「去掉 `OSError`」、Task 10 断链场景断言 `error_code == "EXCEPTION_103"`；事实 33 补充 |
| R2-07 | `summary.totals` 是全查询窗口合计（月初第一天含上月经细）——`month = totals` 的捷径在常规日全绿、每月 1 号必红，单测无判别力 | P1 | 明令 `month`/`today`/`by_model` 由桶过滤后重算；单测增「月初第一天」夹具；变异增「`month` 改取 `totals`」 |
| R2-08 | 「`trend` 取末 24 个小时桶」歧义——非月初日查询窗口是整月，取结果末 24 项会选入早于 `trend_start` 的桶 | P1 | 定稿为按 `hour_start >= trend_start` 过滤后补零；单测增「月内 30 桶仅 3 桶在末 24 小时」夹具；变异增「改取末 24 项」 |
| R2-09 | 检索超目标场景的 `status == "degraded"` 依赖手工装配的真实探测——RabbitMQ 不可达时状态被推成 `unhealthy` | P1 | 手工装配的 `probes` 取空元组（真实类，非替身）；覆盖率的 degraded 场景口径、场景推演留痕同步 |
| R2-10 | 验收 `context` 夹具漏注入 `capsys`——三个 CLI 场景无法捕获 stdout | P1 | `context` 同时请求 `monkeypatch` 与 `capsys`（`ctx["_capsys_ref"]`，7-1 先例） |
| R2-11 | 仓内 openapi 用 OpenAPI 3.0 的 `nullable: true`——`Draft202012Validator` 会忽略它，`null` 实例校验必红；对账只解单层 `$ref`；`format: date-time` 默认不检 | P1 | 可空字段写 3.1 形态（`type: [T, "null"]`/`anyOf`）；验收与契约对账递归解 15 个引用 schema；注记 format 不检 |
| R2-12 | 断链只改 `*_PORT`——CI 容器的服务主机是 `host.docker.internal`，连接可能超时而非被拒 | P1 | 同时设对应 `*_HOST="127.0.0.1"`（7-3 先例 `:1146-1147`）；MinIO 探活拆 `endpoint` |
| R2-13 | 清缓存辅助只关 Redis 与 PG 引擎——本 Story 的探测会实例化 Neo4j/Qdrant 管理器，逐场景驱逐不关闭会泄漏驱动连接 | P1 | 清缓存前依次关闭四个连接管理器（各自动作互不阻断） |
| R2-14 | Task 3 循环 D：红阶段「`usage` 缺失不调用」与绿阶段无守卫矛盾；1 秒挂起单测实睡且慢 CI 易抖红 | P1 | 客户端调用点加 `usage` 非空守卫；单测把超时常量缩到 0.05 秒并以 `== 1.0` 锁缺省值 |
| R2-15 | Task 4 循环 B：RabbitMQ「内层先于外层」无外层观测形态（内外层都产 `timeout`）；MinIO 缺传输注入口 | P1 | `probe()` 双层 `wait_for`，单测直接对 `probe()` 包外层 `wait_for` 断言正常返回；MinIO 增 `transport` 注入并在 handler 里校验 `request.extensions["timeout"]` |
| R2-16 | Task 6 循环 C：串行替身无让出点则变异体存活；`TZ` 注入后未复位 `time.tzset()` 污染同 worker；内层 `gather` 漏扫 `CancelledError` | P1 | 替身置位后 `await asyncio.sleep(0)`；`finally` 再调 `tzset()`；三类 `gather` 统一扫描 |
| R2-17 | Task 6 循环 D：「去掉 None 判空」的变异会被「span 写入抛错不影响返回值」的容错块吞掉 | P1 | 降级分支断言零 WARNING、抛错分支断言有 WARNING（`caplog`） |
| R2-18 | DC-24「主开关关闭时云端集合为空」与既有 `build_default_llm_config()`/`build_cost_calculator()` 不看主开关的事实分叉——云端价却标 `local` | P1 | 云端集合不随 `UDMR_ENABLED` 门控；入参取 `_merge_config` 合并后的生效配置 |
| R2-19 | 场景 14：1 秒入账上限下冷池首连在慢 CI 上可能丢写；断言的模型名未明示 | P1 | 先取基线预热 PG 池；以 `cfg.model` 定位 `by_model` 条目 |
| R2-20 | 场景 15：`search_top_down("L4")` 先调 embedding——embedding 返回 HTTP 错误时到不了 `HybridSearchService`，`retrieval.hybrid` 增量为 0 | P1 | 钉死 `search_top_down(target_level="L3", collection=…)` 入口；AC-5 验证项与推演留痕同步 |
| R2-21 | `LatencyStat` 不变量引用 DTO 不可见的 `DashboardPolicy.min_samples_for_target`（ports 不能 import services）；变异文案仍是「同 None 守卫」 | P1 | 常量 `MIN_SAMPLES_FOR_TARGET` 落端口模块、策略引用它；变异文案改为守卫与样本下限（代码审查 Round 1 勘误：策略上的该旋钮已删除——它与 DTO 守卫硬编码的常量重复，样本下限只保留端口模块常量，聚合服务直接引用） |
| R2-22 | 「前一个故事学习经验」两处仍写「账本查询计数用薄包装」——与改用事件钩子的 AC-9/Task 10 不一致 | P1 | 两处同步为 `before_cursor_execute` 事件钩子 + `finally` 移除 |
| R2-23 | 探测 `detail`「只有三种取值」与 MinIO 的 `http_503` 互斥；MinIO 路径、超时（等于预算时外层必先触发）与可注入性未定 | P2 | 取值扩为四类；路径 `/minio/health/cluster`；请求超时取 0.8 倍；`client_factory`/`transport` 可注入；DC-6/DC-19、探测契约、Task 4 同步 |
| R2-24 | 「CLI JSON 与 HTTP 逐字节同形」不成立——分隔符不同 | P2 | 改为「解析后深度相等」；AC-8、DC-23、Task 8 与测试分类表同步 |
| R2-25 | 非 `events` 段降级时的载荷形状未定（零值/空元组还是 null），与响应 schema 可空性悬空 | P2 | 新增「降级载荷口径」（6-8 键恒在纪律）与可空字段清单 |
| R2-26 | `active_sessions == items 内计数` 只在有效 Agent ≤200 时成立；`agent_scan_limit` 与 `list_all` 上界两处同值异义 | P2 | 断言补前提与退化形态；上界语义定为「策略允许域上界，仓储只守界」 |
| R2-27 | 缺「外层任务取消 → `CancelledError` 穿透」用例；`wait_for` 包裹范围两处措辞不一 | P2 | 绿阶段定为整个记录器调用；红阶段与变异清单增取消穿透；注记超时后内层任务清理无泄漏 |
| R2-28 | `oldest_pending_age_seconds` 未钳位——并发插入或时钟偏斜令最老待发布行晚于锚时抛 242，`outbox` 子源误降级 | P2 | 以 `max(0.0, …)` 钳位；值对象、方法契约、设计要点与单测同步 |
| R2-29 | 状态规则三处缺口：`status` 与 `build_degraded` 分工未明示；`within_target` 在等于目标处开闭冲突；不可用段与 null 子源的数据规则无守卫；`max_sessions` 可为 0 | P2 | AC-1 明示分工；`within_target = (p95 <= target)`；规则表补「不可用段跳过、`build_degraded` 兜底」；`max_sessions` 为正 |
| R2-30 | 三个新增常数（样本下限 20、入账等待上限 1 秒、探测内层超时 0.8 倍）的「Story 自定」披露在 AC 一致性校验表与 OD-10 漏列 | P2 | #9 超时值行与 OD-10 补齐 |
| R2-31 | 账本单测「断言不调用 `get_session()`」会误杀合法实现（`session_context` 内部同样调用它）；小时截断变异的描述有误 | P2 | 判据改为「预置请求 session 后断言其零调用」；变异描述改为「同一小时不同时刻合并为同一桶」 |
| R2-32 | 场景 7 标题含「且系统状态为降级」而正文不断言；场景 31 的会话构造表述不统一 | P2 | 标题改为「Neo4j 不可达时该组件判不健康」；场景 31 明确 `save` 的 `session_factory` 回退 |
| R2-33 | CLI `table`/`pretty` 摘要字典键名中英混写未定稿 | P2 | 冻结为与 JSON 同源的 snake_case 键表 |
| R2-34 | 传播漏网一族：事实 9「只锁 interface/module/生命周期」（`hybrid_search_service` 侧还锁 owner 与精确版本）；事实 15 的 Phoenix 行号截断；DC-12 漏 `exception_metrics` 的 compatibility；端口表两处缺 `compatibility`；File List 仍标「（可选）」；既有改动面漏 3 个测试文件；完成清单仍写「五维十一项」；学习经验两处旧口径；`events` 并发表述与 `AC-12` 两处占位符 | P2 | 逐处订正（事实 9/15、DC-12、端口表、File List、改动面、完成清单、回归面、AC-12 验证项与场景行） |
| R2-35 | Round 1 台账 5 处承载章节假声明/错引（R1-01/02/23/48/63） | P2 | 逐条内联「R2 勘误」 |
| R2-36 | 断链场景 teardown 顺序的依据未写（评审疑其必红——实测因 `get_test_env()` 单例缓存而安全） | P2 | 在断链构造条写明依据（清理助手读缓存配置，Background 探活已预热） |
| R2-37 | 零散：`start == end` 的空窗举例错误；运行时为枚举生成的具名组件未注记；CLI 直调后未复位事件循环、应用须在双清后重建；LLM 场景跨月界未纳入等待规则；发件箱子源短路未写；1 秒上限的偶红窗口未注记；`limit`/tokens 未排除 `bool`；Task 4 残留「替身 `component`」句 | P3 | 逐处订正 |

**Round 3（2026-12-08；v1.4.0）——22 项：P0×1 + P1×6 + P2×11 + P3×4**
取证方式：D1 一路（Round 2 新增锚点与机理的回归核查 + 传播完备性——21 组新增锚点 19 组相符，3 个机理点以只读探针实测）+ D2 一路（两轮修订叠加后的组合推演 + 前两轮未覆盖面：Task 7/8/9 细节、结构树与 File List 对照、OpenAPI 对账可实施性、性能预算可达性）。关键证据经主会话独立核实：三处存量测试无参构造仓储并靠请求 session 调 `count_by_status`/`count_pending`；`DomainError` 的三个分层基类持占位码 `EXCEPTION_1XX/2XX/3XX`、`FrontmatterParseError` 未覆写 `code`、17 个有子类的具体异常（9 个映射 5xx、8 个映射 4xx）；`plans.py:171-193` 的用例参数可缺省形态；`test_arch_api_gateway.py:36` 的跨文件导入先例。**本轮 P0 是 Round 2 修复的自引入破口**（「始终走独立会话」与三处无参构造的存量测试冲突——`test_integration_outbox_termination.py` 更依赖请求 session 读到未提交行）。**证伪留痕**：①「独立短只读会话下 `before_cursor_execute` 恰 4 次不成立」——asyncpg 的 BEGIN/COMMIT 不经 cursor 事件，实测 4 次 SELECT 恰触发 4 次；②「`mark_action_taken` 无 flush 不落库」——退出 `session_context` 时 commit 自动 flush 脏对象，实测新会话读回 `processed`；③「PG 断链时 `session_context` 的 rollback 会掩盖原始异常」——实测原样上抛裸 `ConnectionRefusedError`；④「检索超目标场景的相等断言受共享 Redis 遗留 Agent 影响」——`probes=()` 关闭了 `unhealthy` 的唯一出口，遗留 Agent 至多触发 `degraded`；⑤「`before_cursor_execute` 会被认证链的 SQL 击穿」——`verify_token` 只做本地验签与 Redis 黑名单查询。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R3-01 | Round 2「三个读面始终走 `session_factory` 独立会话」与三处无参构造的存量测试冲突——照做必抛 `'NoneType' object is not callable`；其中集成测试依赖请求 session 读到未提交行；另有 6 处残留 Round 1 的「回退」措辞（Round 2 自引入） | P0 | 口径改为「`session_factory` 优先、无工厂回退请求 session」（与 `save()` 的优先级相反）：方法契约、设计要点、端口表、测试分类表、Task 5 循环 C、项目结构树与 AC-9/学习经验的「两类来源」措辞全部对齐 |
| R3-02 | DC-25 的「具体子类」未定义过滤规则——三个分层基类的占位码与跨层未覆写 `code` 的子类（随 import 顺序漂移）会混入码集；按「无子类」过滤又会漏掉 17 个可抛的具体中间基类 | P1 | DC-25 钉死过滤规则（自身定义具体数字码者纳入；占位码与未覆写者排除；禁止按「无子类」过滤）；设计要点同步 |
| R3-03 | Round 2 的码集派生变异「内省锚必红」失实——内省锚只断言两个精确注册码，删掉回退规则仍全绿；Subtask 6.19 漏列该变异 | P1 | 变异改指 `test_exception_handlers.py` 的派生单测；单测补 `issubclass` 回退类（`EXCEPTION_105`）与占位码排除；内省锚同步 |
| R3-04 | `trend` 派生漏「同小时多模型/多路由桶累加合并」——桶的粒度是小时 × 模型 × 路由，以 `hour_start` 建字典会互相覆盖丢用量；整点边界的 24 槽构造未钉死 | P1 | DC-21、设计要点与 AC-4 明示按 `hour_start` 累加后填槽补零；Task 6 循环 C 补「同小时双模型双路由」与「整点时钟」两个夹具 |
| R3-05 | 测试分类表仍写「独立会话策略（断言不调用 `get_session()`）」——会误杀 `session_context` 内部合法调用它的实现（Round 2 传播漏网） | P1 | 改为「预置请求 session 后断言其零调用」 |
| R3-06 | 清缓存辅助的 Round 2 修订漏传播两处（验收规范仍写「关 Redis 池并 PG 引擎」）；直调后裸双清不关闭私有循环上的连接池这一遗留未披露 | P1 | 两处对齐四管理器口径；补注私有循环连接池依赖 GC 回收的已知遗留，以及同场景多次直调的输出捕获纪律 |
| R3-07 | AC-4 验证项仍写「挂起超过 1 秒…小于 1.5 秒」——与 Task 3 循环 D 的「超时常量缩小注入」不一致 | P1 | 同步为「挂起时返回值不变且耗时有界（常量缩小注入，不实睡）」 |
| R3-08 | 断链条目同句自相矛盾：前半句说 `get_test_env()` 是单例缓存不受断链影响，后半句仍留 Round 1 的「每次调用都会同步端口类环境变量」；R1-58 的登记论据同源失实 | P2 | 后半句改写为「只在首次计算时同步；不得清缓存」；R1-58 内联「R3 勘误」 |
| R3-09 | Round 2 的四处清单同步漏网：DTO 表「不变量」列仍写逐码求和语义（DTO 不持有码集）；既有改动面漏 `test_exception_handlers.py`；接口层覆盖率文件清单漏 `exception_handlers.py`；项目结构树漏 `models/__init__.py` 与 `exception_handlers.py` | P2 | 逐处补齐 |
| R3-10 | 设计要点「gather 结果扫描」仍写「六段并发返回后先扫描」——与 Task 6 循环 C 的「三类 gather 统一扫描」不一致 | P2 | 同步为三类 `gather` 统一扫描 |
| R3-11 | `DashboardPolicy` 规格只写 RabbitMQ 探测超时取 0.8 倍，漏 MinIO 的 HTTP 请求超时 | P2 | 补齐 |
| R3-12 | Task 6 循环 A 的变异文案错粘循环 B 的断言名（「19 个超标样本不降级」——此时 `derive_system_health` 尚未实现） | P2 | 改为「去掉样本下限分支 → `sample_count=19` 且 `within_target=False` 的用例抛 242」 |
| R3-13 | Task 3 循环 C 红阶段「未命中 → local」「不在集合中的模型 → local」语义重复，且缺「主开关关闭时集合仍来自 `cloud_configs`」的正向断言 | P2 | 重复项改为不门控的正向断言 |
| R3-14 | 场景表「命令行监控支持三种输出格式」仍写中文标签，未对齐 AC-8 冻结的 snake_case 键 | P2 | 改为冻结键名 |
| R3-15 | Round 2「`components` 恒有六个条目」与「手工装配 `probes=()`」措辞碰撞——dev 若加 `len == 6` 守卫会击穿检索超目标场景 | P2 | DTO 表与降级载荷口径改为「长度随注入的 `probes`，不设长度守卫」 |
| R3-16 | 路由工厂首参 `get_dashboard_use_case` 形似必填零参工厂（`audit.py` 形态），与 `plans.py` 的可缺省用例参数 + `_lazy` 形态冲突 | P2 | 钉死签名为可缺省用例参数 + `_lazy`，`create_app()` 零参调用 |
| R3-17 | OpenAPI 结构对账未显式排除响应码集合与 `security` 方案名（运行时只声明 200/422）；递归解 `$ref` 未说明须穿透 `anyOf` 与 `array.items`（7-2 的解析器只解单层） | P2 | AC-10、API 契约节与 Task 7 循环 C 三处补明 |
| R3-18 | 两处锚点行号截断：`error_case.py` 的具名 CHECK 是 `:39-49`；`collect_as_dict` 是 `:73-80` | P2 | 订正 |
| R3-19 | Task 9 两处边界未明示：三写法检测器与 `_iter_imports` 可直接复用既有测试模块（7-3 先例）；判环集合是否含既有模块 | P3 | Subtask 9.2/9.4 补明 |
| R3-20 | 验收步骤去重指引缺失（同文本重复注册会静默覆盖）；同场景多次直调的输出捕获纪律未写 | P3 | R6 规范与 CLI 直调条补明 |
| R3-21 | `Semaphore(8)` 的作用域口径未披露（单次构建粒度，跨请求总量由网关限流兜底） | P3 | 设计要点补注（代码审查 Round 1 订正：「跨请求总量由网关限流兜底」不成立——网关是令牌桶、限速率不限并发；并发闸已改为进程级、按事件循环分） |
| R3-22 | Round 2 的 R1-63 勘误文案微瑕（多副本语义在事实 32 与 OD-19，不在 DC-17） | P3 | 勘误文案订正 |

**Round 4（2026-12-08；v1.4.1）——9 项：P2×6 + P3×3（纯验证轮）**
取证方式：D1 一路（正文 450 次锚点出现、357 个唯一 `(file, start, end)` 的机械核对——321 个精确、25 个实质性失实、11 个轻微边界瑕疵；另核 22 项全称断言、15 项版本断言、18 项先例断言）+ D2 一路（R3-01~R3-22 逐条取证——15 条完备、7 条有传播漏网；三轮交叉引用与全部计数对账；结构树 ↔ File List ↔ 测试分类表三方对照；旧口径残留终扫；Round 3 新增内容的 5 项源码抽查）。关键证据经主会话独立核实：`redis_manager.py:70-77` 记 error 日志（其余三者不记）、`archive_controller.py` 共 34 行、`resolve_env` 在 `:275-323`、`_invoke_cli` 的直调后双清在 `:270`、`agent_checkpoint.py:39` 是 `__all__` 项、`test_agent.py` 对 `start/complete/fail` 有多处调用、三个测试文件调用事件总线的 `start()`。**证伪留痕**：①「L269/L428/L1083 的『各自走独立短只读会话』是 R3-01 残留」——组合根恒注入工厂，运行期确走独立会话，与「无工厂回退」不冲突；②「L939 变异 6 处 vs Subtask 3.15 写七处」——首条「反之亦然」语义展开为 2 处；③「静态遍历 `DomainError.__subclasses__()` 会漏扫未导入模块」——仅导入 `exception_handlers` 即加载全部 147 个子类；④「DC-25 的码形过滤会误排 `ConfigurationError` 等中间基类」——它们自身定义了具体数字码，全部纳入；⑤「AC-12 的 `UNCODED` 注记与处理器路径不一致」——非领域异常与 400/422 校验异常确以 `code=None` 记入。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R4-01 | 25 个锚点实质性失实：行号范围截断核心逻辑（`_invoke_cli` 的直调后双清在 `:270`、`_admin_token` 的 `roles` 在 `:407`、`get_test_env` 的首次计算延至 `:394`、`test_tracing_decorator` 的键锁用例至 `:230`、`plans.py` 的可缺省签名在 `:148`、`exception_handlers` 的「未映射按 500」在 `:359`、`reset_for_testing` 至 `:353` 等）；内容定性错（「四个 `health_check()` 不记日志」——Redis 记 error）；锚位指错（`environments.py:22-25` 只是枚举声明、`agent_checkpoint.py:39` 是 `__all__` 项、`architecture.md:2158-2203` 只是 `api/` 子段、`:1823` 在 `value_objects/` 中段）；越界（`archive_controller.py:19-35` 而文件只有 34 行） | P2 | 逐处订正行号与断言（事实 13/20/27/28/29/30/34、事实 15、AC-5 验证项、R6 规范、DC-25、技术要点、文档同步清单、回归面清单） |
| R4-02 | 三处全称断言范围过宽：「监听循环全仓无人拉起」「`start()/complete()/fail()` 全仓零调用」——`src/` 内零调用但单测有调用；「`query_cost_summary` 调用方只有其单测」——集成测试也调用 | P2 | 收窄为「`src/` 内零调用（仅单测调用）」与「单测与集成测试（`src/` 生产代码零调用）」 |
| R4-03 | 两处先例锚位范围不完整：评估写入先例只引了装配助手（不含 `.record(` 调用）；路由工厂先例只引了函数体（未覆盖可缺省用例参数的签名）；另三处措辞不精确——`_resolve_schema`「只解单层」（实为解顶层包装、不递归深入 `properties`/`array.items`）、分层检索契约「只锁 interface/module/生命周期」（还锁版本与 owner 非空）、`MinIOManager` 类名大小写（实为 `MinioManager`） | P2 | 先例拆为装配先例与 `record` 调用先例；`plans.py` 锚位扩至 `:148-193`；三处措辞精确化 |
| R4-04 | Round 3 传播漏网 7 处：端口表 `outbox_repo` 行、测试分类表 `events` 读面行、关键路径覆盖率、结构树 `outbox_repository.py` 未带「工厂优先 / 无工厂回退」；Task 6 循环 E 的内省锚尾句与变异格仍是旧口径（与接线清单的内省锚互斥，且写 `isinstance` 实为 `issubclass`）；事实 29 的 `:73-79` 未改 `:73-80` | P2 | 逐处对齐 |
| R4-05 | 计数微瑕四处：Task 6 循环 C 写「两个夹具」实列四个；既有改动面写「三者」实为四个文件；File List 汇总漏计台账 1 个；Round 3 摘要把「17 个有子类的具体异常」误写为「17 个 5xx 异常」（实为 9 个 5xx、8 个 4xx） | P2 | 逐处订正 |
| R4-06 | `trend` 的 24 槽在 AC-4、降级载荷口径、DC-21 与设计要点写死字面量，未声明由 `DashboardPolicy.token_trend_hours` 派生（策略字段也缺正整数守卫） | P2 | DC-21 与设计要点改为按策略派生（`trend_start = current_hour − (token_trend_hours − 1)h`），策略字段补「须为正整数」，其余「24」注明为缺省值 |
| R4-07 | 11 个锚点的轻微边界瑕疵（起止多包 1 个空行、漏 `@property` 或闭合括号——核心逻辑已在范围内） | P3 | 逐处收紧行号 |
| R4-08 | 结构树漏列两份架构文档与台账（File List 已列）；回归面清单与测试分类表未收录 `test_exception_handlers.py`；三个既有增量测试文件只在表下注记 | P3 | 结构树补三行；回归面与测试分类表各补一行 |
| R4-09 | R1-58 的「R3 勘误」只改了问题列、修复方案列仍是旧处置；学习经验仍写「账本查询计数」（现为 PG 业务查询计数） | P3 | 修复方案列补 R3 订正；措辞对齐 |

**Round 5（2026-12-08；v1.5.0）——17 项：P0×1 + P1×6 + P2×5 + P3×5（独立取证终审 + dev 冷启动走查）**
取证方式：D1 一路（独立取证终审：12 项跨轮关键修复的双向取证、结构与计数门禁、17 项历史旧口径终扫、三项未决治理状态核验——判定既定面可收敛，仅发现 4 项 P3）+ D2 一路（dev 视角按 Task 0~11 冷启动干跑，逐 Task 检查导入闭合、既有契约兼容、TDD 门禁时序、DTO/SQL/CLI 实测形态与 35 场景可执行性——新开视角挖出 1 项 P0、6 项 P1、5 项 P2、1 项 P3）。关键证据均经主会话独立实测核验：`tests/contracts/test_api_contract_api_gateway.py:135-140` 强制全文件零操作级 `#/components/responses/` 引用；Pydantic 2.13.4 仅 `datetime` 字段输出 `...Z`（`str` + `.isoformat()` 输出 `+00:00`）；SQLAlchemy PostgreSQL 方言下 `func.date_trunc` 既参数化又带表前缀 `token_usage_log.occurred_at`；SQLAlchemy 2.0 `AsyncEngine` 直挂 `before_cursor_execute` 抛 `NotImplementedError`（必须挂 `engine.sync_engine`）；`probe_llm_endpoint_reachable("")` 返回 `True` 而 `EMBEDDING_API_URL` 缺省空串；`LayeredRetrievalService.search_top_down` 连续做 `_validate_inputs` 与 `_validate_level` 两步校验；`test_xdist_group_unique`（`test_integration_checkpoint_evaluation.py:323`）对新增 `xdist_group` 完全兼容；`MinioManager` 类定义在 `:29`。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R5-01 | OpenAPI 规范（L474）要求 401/403 引用「既有组件级响应」，但 7-3 的 `tests/contracts/test_api_contract_api_gateway.py:135-140` 强制全文件零操作级 `$ref: '#/components/responses/...'` 引用，且 `components.responses` 无 401 组件——照做必击穿 7-3 契约回归；回归面清单亦漏列该文件 | P0 | L474 改为 401/403 内联 response 对象并仅在 `content.application/json.schema` 引用 `DomainErrorResponse`，明文禁止操作级 `#/components/responses/`；回归面清单补录 `test_api_contract_api_gateway.py` |
| R5-02 | 跨 Task 前向引用：Task 4B 的 `build_component_probes` 需读 Task 6B 才创建的 `DashboardPolicy.probe_timeout_seconds` 派生 0.8 倍内层超时——顺序实施必报 `ModuleNotFoundError` | P1 | 将 `DEFAULT_PROBE_TIMEOUT_SECONDS = 2.0` 与 `PROBE_INNER_TIMEOUT_RATIO = 0.8` 下沉至 Task 4A 的 `src/domain/ports/component_probe.py`（纯浮点常量，零外部依赖），Task 4B 工厂与 Task 6B `DashboardPolicy` 同源引用 |
| R5-03 | 探测适配器异常归属两处矛盾：`ComponentProbePort` 契约要求「其他异常原样上抛交聚合服务转异常类名」，而 AC-2 与 Task 4B 要求 RabbitMQ/MinIO 适配器直接返回异常类名；且两处内层超时的 `latency_ms` 取值未明确 | P1 | 统一采用单一职责口径：三类适配器仅处理确定性失败（`False→check_failed`、MinIO 非 2xx`→http_<code>`、RabbitMQ/MinIO 内层超时`→latency_ms=None, detail="timeout"`），其余连接/传输异常一律原样上抛交聚合服务统一转 `type(exc).__name__`；AC-2、端口契约与 Task 4B 单测同步 |
| R5-04 | DTO 时间戳与 `AgentHealth` ID/枚举类型未声明——仿 6-8 写 `str` + `now.isoformat()` 产出 `+00:00`（实测 Pydantic 2.13.4 仅 `datetime` 序列化为 `...Z`），必击穿 AC-8/Task 8A/场景 23 的 `Z` 结尾断言 | P1 | DTO 表与 Task 7A 响应模型明示全部时间字段声明为 UTC 带时区 `datetime`（显式区别于 6-8 的 `str`）；`AgentHealth` 补明 `agent_id: str`、`role: str`、`status: str` 与 `updated_at: datetime` |
| R5-05 | Subtask 0.1 建 `test_port_contract_health_dashboard.py` 时 6 个新 interface 模块尚未创建，缺延迟 `importlib.import_module` 指引会触发收集连坐；且 Task 1B/4B/5C/6E 重复写「注册/版本/生命周期」与 Subtask 0.1 分工冲突 | P1 | Subtask 0.1 补 `test_port_contract_unified_cli.py:63-68` 同款延迟导入指引与按 `-k <TestClass>` 分阶段转绿分工；Task 1B/4B/5C/6E 改为增量补 `resolve`/`getsource`/内省断言 |
| R5-06 | Subtask 0.4/0.9 写「35 场景」，与场景表/测试分类表/Task 11 规定的「Task 0 写 33 个功能与架构场景、Task 11 红阶段追加 2 个收尾场景」冲突 | P1 | Subtask 0.4/0.9 对齐为 33 个功能与架构场景（Task 0 对账 33 == 33），2 个收尾场景归 Task 11（追加后 35 == 35） |
| R5-07 | Task 8 两处时序与落位破口：Task 8B 把 `create_cli_app(...)` 的 `--help` 断言写到 Task 9 才建的架构测试文件（Task 9 未收录）；Task 8A 变异把 `PORT_NAME` 绑定到 Task 8B 才写的契约消费对断言 | P1 | `create_cli_app(...)` 的 `--help` 断言落位 `test_system_commands.py`（Subtask 8.5 同步）；Task 8A 的 `PORT_NAME` 变异绑定 8A 自身的 `--dry-run` 断言并注记 8B 同理必红 |
| R5-08 | 接线内省锚（L590/L1111）对私有依赖做 `isinstance(..., PortProtocol)`，但四个新增 Protocol（`ComponentProbePort`/`LatencyMetricsPort`/`TokenUsageLedgerPort`/`HealthDashboardPort`）未声明须标 `@runtime_checkable` | P2 | 在「统一端口定义注册与管理」显式声明四个新增 Protocol 一律标注 `@runtime_checkable` |
| R5-09 | 五处关键签名与用例未定稿：`derive_system_health` 入参形状（及 `build_degraded` 逻辑或归属）、20 个 `SpanAttributeKeys` 常量名规则、`SlidingWindowLatencyMetrics` 构造签名及度量自身故障隔离用例/变异、`LLMUsageRecorder` 构造签名与 `latency_ms` 取整规则、`HealthDashboardService.clock` 类型与 `component_health_probes` 的 `PortSpec.module` | P2 | 逐处钉死精确签名与命名规则：`derive_system_health(*, components, agents, latency, events, build_degraded, outbox_stale_seconds)`（逻辑或归 Task 6C）；属性键 `.` 转 `_` 全大写；`SlidingWindowLatencyMetrics(window, *, registry=None, clock=time.monotonic)` 并补 Task 1B 故障隔离用例与变异；`latency_ms = max(0, round(duration_seconds * 1000))`；`clock: Callable[[], datetime] \| None = None` 与 `PortSpec.module` |
| R5-10 | Task 3B 聚合 SQL 单测断言的精确字面子串 `date_trunc('hour', occurred_at AT TIME ZONE 'UTC')` 与 SQLAlchemy PostgreSQL 方言编译产物不匹配（ORM 默认既参数化又带表前缀 `token_usage_log.occurred_at`） | P2 | 改为 `compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})` 后断言 `date_trunc('hour',` 与 `occurred_at AT TIME ZONE 'UTC'`（兼容表前缀）或直接以原生 `text()` 构造 |
| R5-11 | CLI `monitor` 摘要行的 `degraded_sections`/`unhealthy_components` 写「列表」，传入 `table_formatter.py:18-22` 会被 `str()` 展平为 `"['neo4j']"`；段降级或子源为 null 时的摘要数值口径未明 | P2 | 明确两字段在控制器内拼为逗号分隔字符串（无项为 `""`）；段降级或 `events` 子源为 `None` 时对应摘要数值键取 `None`（不冒充 `0`） |
| R5-12 | 验收与集成测试 5 处实操缺口：服务级手工装配 11 依赖缺集中清单；场景 18 空窗口 null 指标不能下标直查 `span.attributes`；场景 15 `EMBEDDING_API_URL` 默认空串时照搬 `probe_llm_endpoint_reachable` 返回 `True` 不会跳过；两个集成文件缺具体 `pytestmark` 分层与 `xdist_group`；`AsyncEngine` 直挂 `before_cursor_execute` 抛 `NotImplementedError` | P2 | R6 补 11 依赖手工装配清单；场景 18 补 null 键断言不在 `span.attributes`；场景 15 补空 URL 判不可达跳过；明确两集成文件的 `pytestmark` 与按类分段加挂外部 marker 及 `xdist_group("health-dashboard-integration")`；五处 `before_cursor_execute` 明确挂 `engine.sync_engine` |
| R5-13 | 6 处口径收紧：`LatencyMetricsPort` 替身写 `AsyncMock` 实为同步端口（改 `MagicMock`）；`LayeredRetrievalService` 计时起点明确置于 `_validate_inputs` 与 `_validate_level` 之后；只读通道守护统一覆盖服务与用例两模块；Task 7C `operationId` 明确主语为 yaml 侧；固定 `COMPONENTS` 六项顺序与 `health` 表格列序；`MinioHttpHealthProbe` 统一收敛为 `transport: httpx.AsyncBaseTransport \| None = None` | P3 | 逐处收紧措辞，消除二选一与细节漂移 |
| R5-14 | 事实 13 锚点 `minio_manager.py:30` 偏差 1 行（`class MinioManager:` 在 `:29`）（R5-A） | P3 | 订正为 `minio_manager.py:29` |
| R5-15 | 设计要点「账本恰 1 次聚合查询」首句窗口公式仍写 `当前小时起点 − 23h`（未随 R4-06 改用 `trend_start`），尾句未闭合 `token_trend_hours == 1` 月初整点边界（R5-A） | P3 | 改为 `[min(month_start, trend_start), now)` 并闭合 `token_trend_hours == 1` 月初整点 `start == end` 零桶边界 |
| R5-16 | Round 4 取证摘要写「`test_agent.py` 对 `start/complete/fail` 有 12 处调用」，受统计口径影响（直接调用 vs 辅助方法）（R5-A） | P3 | 改为「有多处调用」，避免脆弱计数留档 |
| R5-17 | R4-01 修复方案列夹杂英文「`fact 15`」（R5-A） | P3 | 统一为中文「`事实 15`」 |

**五轮文档审查收敛评估（2026-12-08）**
- **审查周期**：`31a0e563`（v1.1.0，六项代理立项裁定落档）→ `90f029ba`（R1，v1.2.0，74 项）→ `644adb35`（R2，v1.3.0，37 项）→ `76d828cb`（R3，v1.4.0，22 项）→ `f58e4522`（R4，v1.4.1，9 项）→ R5（v1.5.0，17 项）；五轮合计清偿 **159 项**。
- **各轮 P0 轨迹**：`R1=7 / R2=5 / R3=1 / R4=0 / R5=1`——R5-A 独立取证终审在既有维度上零 P0/P1/P2（仅 4 项 P3），R5-B 新开 dev 冷启动走查视角捕获 1 项既定契约回归雷（R5-01）与 6 项实施时序/类型/分工阻塞（R5-02~07），全部已在本轮对照仓内源码与实测结果完成清偿。
- **质量门禁现状**：结构计数全闭合（12 AC / 121 Subtask / 26 TDD 循环 / 25 DC / 25 OD / 38 事实 / 33+2=35 验收场景 / 标题与表格列数零异常）、历史旧口径正文零残留、跨 Task 生产/测试导入链闭合。按既定 5 轮周期结束；因 R5-B 带来实质修订，R5 改动已由主会话对照源码实测核验与脚本自动化校验，如需对 R5 增量改动再做一次纯验证复核可另起轻量轮。
- **三项治理事项已由用户裁定闭环（2026-12-08）**：① **DC-22 死信表首次入迁移链**——用户裁定纳入本 Story 执行（`DeadLetterQueueModel` 迁入共享模型包 + 迁移 `020_dead_letter_queue.py`）；② **六项立项裁定（Dev Notes「立项裁定」）**——用户复核确认同意（含 Token 账本逐次明细与 `events` 段纳入两项改判）；③ **`sprint-status.yaml` 同步**——用户确认同意按 HEAD 恢复 7-3 注释并同步 7-4 状态。当前零未决治理阻塞，可直接进入 `dev-story` 实施。

---

### 🔍 代码审查发现 Review Findings [代码审查/修正必选]

**审查日期:** 2026-12-11 起（C1~C5 循环五轮）
**审查模式:** full（盲审 + 边界巡检 + 四路领域调研 + 测试质量与隔离 + 回归面与部署兼容 + 验收审计；C3 方案评审门禁——非「优秀」不改码）
**审查范围:** 开发提交 `145ec0c5..741f1818`（90 个文件，+18039/−316）

##### Round 1 调研取证（C1）

**视角执行情况：** 九路并行——四路领域调研（Token 账本与用量捕获链、聚合服务与探测延迟、读面扩展与装配、触点层）、盲审（仅 diff）、边界巡检（diff + 项目只读）、测试质量与隔离、回归面与部署兼容、验收审计。完整回报五路（账本链、聚合服务、读面装配、边界巡检、测试质量），盲审的首答超出单次输出上限、基于已读 diff 补出精简结论；触点层、回归面、验收审计三路被账户速率限制（429）中止——相应取证由主会话亲自完成（下列证据 3~6），并留待 Round 2 以低并发补做独立回归核查。主会话对每条发现独立复核：行号原文逐条对照，关键结论以只读探针或既有守护用例的实跑结果佐证。

**主会话实测证据：**

1. **基线**（改动前）：`tests/unit` + `tests/contracts` 15789 passed；本故事两个集成文件 38 passed；验收文件 35 passed / 1 failed——失败的是「LLM 响应的真实用量自动入账」，真实 LLM 端点返回供应商限流（与同账户的 429 同源），属环境性失败，隔离复跑结论见落码记录；触点层定向 13 个文件 663 passed。
2. **门禁自查**：改动的 81 个 `.py` 文件 `ruff check --no-cache` 与 `ruff format --check` 全过；抑制注释与异常红线三条自查在**新增行**零命中（`tests/integration/conftest.py` 与 `test_exception_handlers.py` 的 5 处 `# noqa` 是存量行）。
3. **触点层（补做）**：OpenAPI 契约 diff 与响应模型族逐字段对照一致（字段名、可空性、枚举、description）；`architecture.md` 九处与 `interface-design.md` 五处交付注记与代码事实相符；CLI 启动导入面的守护用例在位且通过。
4. **回归面（补做）**：被改端口的全部实现与替身（`OutboxRepository` 的 3 处显式继承、`DeadLetterQueue` 的 `isinstance` 联动点、`ExceptionMetricsImpl`/`Adapter`、`RedisAgentRepository`）均已同步新读面；`EXCEPTION_HTTP_MAP` 的既有消费方不受 `_http_status_of` 重构影响；`SpanAttributeKeys` 的两处枚举型断言均为子集式；迁移链单头（`alembic current` → `020 (head)`）；部署面无启动期自动迁移，仓内无 `dead_letter_queue` 的其他建表位点。
5. **黑洞型 PostgreSQL 的取消行为**（只读探针——进程内起只接受不响应的监听器，asyncpg 引擎指向它）：`engine.connect()` 被 `asyncio.wait_for(…, 2.0)` 准时取消（2.00 秒），连续三次后池检出数均为 0、`dispose()` 即时返回——数据段预算方案可行且无连接泄漏。
6. **网关限流不约束并发**：网关是令牌桶（限速率），没有在途并发上限；AC-9 自己的 20 路并发用例即证明至少 20 路可同时在途——设计要点所称「跨请求总量由网关限流兜底」不成立。

#### 需决策 Decision Needed

（无——Round 1 的处置均可由规格文本、用户既定裁定与实现现实直接判定，不涉及需用户裁定的歧义。）

#### 已修复 Patch

- [x] [7-4-P1-01][Review][Patch] **数据段读取无时间上限——挂起型故障下仪表盘被无限拖住** [src/application/services/health_dashboard_service.py:359,463,508,568,650-661] — 只有探测受 2 秒预算约束（DC-6）；账本聚合、发件箱两读、死信读、Agent 枚举与评估快照读都没有预算，`_traced_section` 直接 `await build()`。实测上界由驱动缺省决定（asyncpg 建连 60 秒且无命令超时、`pool_timeout` 30 秒、Redis 未设建连超时）：依赖冻结或网络黑洞时探针已判 `timeout`，而仪表盘请求本身挂到上游超时——降级只对异常生效、对挂起无效，仪表盘恰在故障时失去作用，20 路并发下各请求还各占一条连接
- [x] [7-4-P1-02][Review][Patch] **AC-6「不可用的段其属性不写入」被实现与测试双向偏离** [src/application/services/health_dashboard_service.py:706-725；tests/unit/application/services/test_health_dashboard_service.py:1655-1668；tests/acceptance/test_acceptance_health_dashboard.py:1439-1461] — 根 span 只滤 None：降级的 `agents` / `tokens` / `cache` 段照常写入空态零值（`agents.active=0`、`token.month.cost_cny=0.0`、`cache.hit_rate=0.0`）——账本断链时追踪后端读到「成本 0」；单测 docstring 明写「空态计数照常写入（0）」，验收的期望构造与实现同逻辑——测试锁定的是偏离
- [x] [7-4-P1-03][Review][Patch] **集成测试以 `unittest.mock` 哨兵证明「零调用」** [tests/integration/test_integration_health_dashboard.py:41,514,524] — `mock.AsyncMock(spec=AsyncSession)` 作哨兵请求 session；故事隔离表写明「手写薄包装与哨兵……不引用 `unittest.mock`（用户裁定 2026-12-08）」，文件头同时自述「不用替身」与「唯一的替身是……哨兵」——靠 grep 自查执行的纪律被本文件击穿
- [x] [7-4-P2-04][Review][Patch] **评估读取的并发闸是「每次构建一个」——跨请求总量无界** [src/application/services/health_dashboard_service.py:497] — 每次构建各建 `Semaphore(8)`，20 路并发合计可到 160 路在途，超过 Redis 池上限（100、非阻塞）；`RedisSnapshotStore.load` 把一切异常吞为 None——`Too many connections` 表现为评估分数静默为 null（段仍 `available=true`），同进程的其他 Redis 使用方（网关限流、令牌黑名单）同时受挤占
- [x] [7-4-P2-05][Review][Patch] **集成用例在共享 Redis 的全量枚举上取「第一个 failed Agent」** [tests/integration/test_integration_health_dashboard.py:412-413] — `next(... if agent.status == FAILED)` 未按本用例 `agent_id` 定位；验收文件（另一 xdist 组、可并行）会写入 `failure_reason` 不同的 failed Agent，时间重叠时约半数概率取到他人条目而假红
- [x] [7-4-P2-06][Review][Patch] **集成测试对共享表断言精确增量** [tests/integration/test_integration_health_dashboard.py:542,560,567] — `after["pending"] - before["pending"] == 2`、死信 `== 2` / `== 1`：`-n 6` 交叉回归下其他 worker 并发写入发件箱或死信即偶红（验收同口径用的是「不少于 + 本场景条目可定位」）
- [x] [7-4-P2-07][Review][Patch] **SQL 级错误用例隐含「其余组件健康」却缺六组件门控** [tests/integration/test_integration_health_dashboard.py:1077-1104] — 断言 `status == "degraded"`，RabbitMQ 等组件在环境里不可达时状态为 `unhealthy`——红而非跳过（同族断链用例都有 `_require_six_components()`）
- [x] [7-4-P2-08][Review][Patch] **MinIO 探测会走代理环境变量，与真实客户端路径分叉** [src/infrastructure/monitoring/component_probes.py:241] — `httpx.AsyncClient` 缺省 `trust_env=True`，minio-py 缺省客户端不读代理环境变量：设了 `HTTP_PROXY` 而 MinIO 主机不在 `NO_PROXY` 的环境里，探测经代理、真实对象存储直连——误判健康或不健康
- [x] [7-4-P2-09][Review][Patch] **事件消费基建通电后 Prometheus 计数器双记——台账零登记** [src/infrastructure/monitoring/llm_usage_recorder.py:93-94；src/application/event_handlers/cost_metrics_handler.py:103-113] — 记录器写真实用量，既有 `CostMetricsListener.on_routing_decided` 向同名同标签计数器写静态估算用量；监听器已完成订阅注册，只差监听循环未拉起——通电后计数器 = 真实 + 估算。账本与仪表盘不受影响
- [x] [7-4-P3-10][Review][Patch] **`ComponentProbeResult` 守卫不全 + 组件段兜底恒报「可用」** [src/domain/value_objects/component_health.py:58-75；src/application/services/health_dashboard_service.py:402-411,441] — 值对象不校验 `status` 类型（裸字符串 `"unhealthy"` 被推导里的 `is` 比较放过——`str, Enum` 混入陷阱）、`UNHEALTHY` 不强制带 `detail`；`_empty_components` 兜底返回「零条目 + `available=true`」，探测管线自身失败时六组件健康完全未知而状态可为 `healthy`（违反「取不到数据不得报绿」）；`:441` 的日志兜底取到的是枚举类名 `HealthStatus`
- [x] [7-4-P3-11][Review][Patch] **`DashboardPolicy` 无构造期守卫，且 `min_samples_for_target` 是伪旋钮** [src/application/services/health_dashboard_service.py:81-103,545] — `probe_timeout_seconds=0`（六组件全 timeout）、`token_trend_hours=0`（趋势静默为空）或 `=1.5`（构建期 `range(1.5)` 抛 `TypeError`）、`max_agent_sessions=0`（恒降级）全部被接受；`min_samples_for_target` 与 DTO 守卫硬编码的常量重复，改它只会令延迟段因守卫恒降级（两位调研员与盲审独立命中）
- [x] [7-4-P3-12][Review][Patch] **延迟度量两处线程安全细节** [src/infrastructure/monitoring/latency_metrics.py:78-84,131-140] — 直方图延迟构造在锁外（多线程首次并发 `record` 时败者抛 `Duplicated timeseries` 被吞——丢一次观测并记一条误报告警）；`record` 在锁外读钟、锁内追加——deque 时刻可非单调，窗口逐出依赖单调
- [x] [7-4-P3-13][Review][Patch] **熔断器成功通知排在入账等待之后** [src/infrastructure/external_services/llm/litellm_llm_client.py:654-657,792] — API 调用已成功，但 `_record_usage`（最长等 1 秒）期间被取消时 `on_success()` 被跳过
- [x] [7-4-P3-14][Review][Patch] **RabbitMQ 探测的连接关闭未屏蔽取消** [src/infrastructure/monitoring/component_probes.py:171-174] — `connection.close()` 在内层预算之外；外层预算在关闭阶段触发或关闭被取消时短连接未关即返回
- [x] [7-4-P3-15][Review][Patch] **Agent 排序无平局决胜** [src/application/services/health_dashboard_service.py:466] — 更新时刻相同的 Agent 随 SCAN 顺序进出 200 截断边界
- [x] [7-4-P3-16][Review][Patch] **`list_all` 未对 SCAN 重复键去重** [src/infrastructure/storage/redis/redis_agent_repository.py:172-198] — Redis SCAN 在 rehash 期间可返回重复键（redis-py 5.3.1 的 `scan_iter` 不去重）；重复条目重复计入两个计数
- [x] [7-4-P3-17][Review][Patch] **CLI 验收的 `"healthy" in row` 是子串匹配** [tests/acceptance/test_acceptance_health_dashboard.py:1655] — 同样命中 `unhealthy`（7-3 R1-F07 同型），断言分不出健康与不健康
- [x] [7-4-P3-18][Review][Patch] **账本集成测试三处微瑕** [tests/integration/test_integration_token_usage.py:146-163] — 清理函数 docstring 称「rowcount 断言防静默 0 行假绿」而实现无断言；`engine.dispose()` 不在 `finally`；以 f-string 拼 DSN（口令含特殊字符即裂）
- [x] [7-4-P3-19][Review][Patch] **死信验收的清理登记依赖定位成功** [tests/acceptance/test_acceptance_health_dashboard.py:1921-1949] — 入队提交后才在 `limit=500` 的待处理列表里定位并登记清理；共享库 pending 死信超 500 条时 `StopIteration` 且已提交行成孤儿
- [x] [7-4-P3-20][Review][Patch] **`exception_handlers.py` 注释与正则不符** [src/interfaces/api/exception_handlers.py:375] — 称占位码 `EXCEPTION_000` 不匹配，而 `EXCEPTION_\d+` 对其 `fullmatch` 为真；它被排除靠的是「只取类自身定义的码 + 不遍历根类」
- [x] [7-4-P3-21][Review][Patch] **`TokenUsageQuery` 的异常上下文键写错** [src/domain/ports/token_usage_ledger.py:46] — `context={"field_name": str(value)}` 把时间值塞进固定键 `field_name`，真实字段名丢失
- [x] [7-4-P3-22][Review][Patch] **用例内动态定义的异常子类泄漏进全局类树** [tests/unit/interfaces/api/test_exception_handlers.py:1943-1949] — 函数内定义的 `_UnmappedServerError`（码 996）与描述符成环，GC 前 `get_server_error_codes()` 持续含该码
- [x] [7-4-P3-23][Review][Patch] **契约测试的 `__main__` 块夹在文件中段** [tests/contracts/test_port_contract_health_dashboard.py:415-417] — 其后还有两个测试类；脚本直跑时 `pytest.main` 先于它们的定义执行且返回码被丢弃
- [x] [7-4-P3-24][Review][Patch] **脱敏用例的 docstring 过度声称** [tests/unit/infrastructure/monitoring/test_component_probes.py:271-283] — 写「断言异常对象不在探测结果里」，实际只有 `pytest.raises(RuntimeError)`
- [x] [7-4-P3-25][Review][Patch] **`error_code` 的字段说明写「领域异常码」不精确** [src/interfaces/api/health_dashboard.py:82,107,154,166,194；docs/api/openapi.yaml 同名字段；`openapi.yaml` 路径 description] — DC-18 的口径是「领域异常写其码、非领域写 `UNCODED:<异常类名>`」；路径 description 的「异常计数（本进程）」读作整个 `events` 段都是进程本地（实为仅异常计数子源）
- [x] [7-4-P3-26][Review][Patch] **`_load_latest_evaluations` 的恒不可达兜底分支** [src/application/services/health_dashboard_service.py:502] — `_raise_if_base_exception` 已重抛一切 `BaseException`，其后的 `None if isinstance(result, BaseException)` 永不命中

#### 已推迟 Defer

- [x] [7-4-DF2][Review][Defer] **接线清单「13 行各自有承载」只有下界守卫** [tests/unit/architecture/test_arch_health_dashboard.py:508-511] — `len(...) >= 13` 与文件去重 `>= 10`：删掉任一行的承载对后仍绿（交付时 13 行覆盖完整，逐行核对无缺）。留待 Round 2 改为「清单行 → 承载对」的显式映射
- [x] [7-4-DF3][Review][Defer] **共享集群上的临时库无孤儿清扫** [tests/integration/test_integration_health_dashboard.py:575-577,1085-1087] — `sisys_dlq_probe_*` / `sisys_dash_sqlerr_*` 真库在 worker 被杀时残留且无清扫路径（设计已披露）；归宿：台账登记「按前缀清扫」的运维口径（测试基建专项）
- [x] [7-4-DF4][Review][Defer] **`OutboxModel` 未声明两个索引** [src/infrastructure/storage/postgresql/models/outbox.py；deploy/postgresql/alembic/versions/001_initial.py:46-47] — 存量漂移、非本 Story 引入：迁移 001 建了 `ix_event_outbox_status` / `ix_event_outbox_created_at`，ORM 模型未声明，`create_all` 兜底建出的库缺状态索引（OD-17「走状态索引」只对 alembic 路径成立）；归宿：台账登记，随发件箱保留清理专项（OD-17）一并处理
- [x] [7-4-DF5][Review][Defer] **`+inf` 耗时未被值对象拒绝** [src/domain/ports/latency_metrics.py:40；src/domain/value_objects/component_health.py:60] — 守卫写成 `not (x >= 0)` 拒 NaN 与 `-inf`、接受 `+inf`；`perf_counter` 差值必为有限值，生产不可达；记录不改

##### Round 1 修复方案（C2）

**编号规则：** `R1-F<序号>` 对应上方 Patch 条目；`R1-DF<序号>` 对应 Defer 条目。每项列：方案 → 对标依据 → 验证。本节为吸收两位评审员意见后的**修订稿**（首评意见与吸收情况见下方「Round 1 方案评审记录」）。

1. **R1-F01（P1）数据段读取的时间预算（DC-26）。** 方案：`DashboardPolicy` 增 `section_timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS`（2 秒——与探测预算同源引用：同一故障面同一预算，快照最坏时延界 ≈ 探测预算与段预算的较大者再加汇总开销）。`_traced_section` 以 `asyncio.wait_for(build(), timeout=…)` 包裹 `agents` / `latency` / `tokens` / `cache` 四段；**两段豁免通用包裹**——组件段（逐探测已有超时权威：等值预算下外层定时器先注册先触发，会抢在六个探测结果汇总之前取消 gather，把六个 `timeout` 条目变成空条目——评审员复刻实测 20/20 次）与 `events` 段（见下）。超时落既有 `except Exception` → fallback → `error_code == "UNCODED:TimeoutError"`（DC-18 口径）并记一条 WARNING。`events` 段自带**子源级预算**：`_build_events` 入口取截止时刻 `loop.time() + section_timeout_seconds`，两个 PostgreSQL 子源读（发件箱两读、死信读）各自 `wait_for` 且共享该截止时刻（`remaining = max(0.0, deadline − loop.time())`；预算已耗尽时 `wait_for(…, 0)` 立即超时且内层协程不启动），异常计数子源是进程内同步读、不设预算——保住 AC-12「三个子源各自容错」：PG 挂起时 `outbox` 与 `dead_letters_pending` 为 null、`exceptions` 非 null、`available = true`。段内取消清理由既有 `finally` 承担（`session_context` 关会话归连接、redis-py 释放连接；探针实证取消后池检出归零）。已知权衡（写入 DC-26）：预算只对 `agents` / `tokens` / `events` 三段有观测面（`latency` / `cache` 是进程内同步读）；评估闸上排队的时间计入 `agents` 段预算——慢 Redis × 20 路并发 × 满载 Agent 时后到请求的 `agents` 段可能被判超时降级（有界优于堆积）；PG 池被业务请求占满超过 2 秒时仪表盘翻为可见的降级而非慢响应。对标：Kubernetes 探针的 `timeoutSeconds`（「Number of seconds after which the probe times out. Defaults to 1 second.」）；Spring Boot Actuator 的 `HealthIndicator` 无内建超时是其在册缺口（spring-projects/spring-boot#4391 以 declined 关闭、后台线程方案另立 #43449；社区的补救是装饰器 + `Future.get(timeout)`，超时报 DOWN 还是 UNKNOWN 并不一致——本方案取「按不可用降级」，与「拿不到数据不报绿」同向）；Consul 健康检查的 `Timeout`、Prometheus blackbox 的 `module.timeout`（「How long the probe will wait before giving up.」）——「健康检查自身必须有时间上限」是监控系统的通行前提。取值依据：健康态读取为毫秒级，2 秒相对 asyncpg 建连缺省 60 秒、`command_timeout` 缺省无上限、`pool_timeout` 30 秒把最坏时延缩短一到两个数量级。验证：单测先红——①挂起的账本聚合 / `list_all` + 缩小预算 → 构建在外层 `wait_for(…, 2.0)` 内返回、对应段 `available = false` 且 `error_code == "UNCODED:TimeoutError"`、`build_degraded` 为真、状态 `degraded`、记一条含 `UNCODED:TimeoutError` 的 WARNING、结束后替身的在途标志归零（内层协程确被取消）；②挂起的发件箱读 → `outbox` 与 `dead_letters_pending` 为 null、`exceptions` 非 null、`events.available == true`；③组件段豁免的回归锁——探测预算与段预算等值且六探测挂起 → 仍得六个 `timeout` 条目。集成先红（真实服务）——黑洞型 PostgreSQL（进程内 `asyncio.start_server(…, "127.0.0.1", 0)` 起只接受不响应的监听器，`POSTGRES_HOST/PORT` 指向它；监听器的关闭登记先于断言、收尾显式关各连接后 `wait_closed()`；端口由 `start_server` 分配并全程持有——不落入「绑定后释放再复用」的竞态面；推送前在 CI 同款镜像复现）下服务级直调：构建在 `max(探测预算, 段预算)` 加余量内返回（六段与六探测并发——写和值会放过串行结构）、`tokens` 段与 `events` 的两个 PG 子源降级且异常码 `UNCODED:TimeoutError`、异常计数子源仍在、postgresql 组件 `detail == "timeout"`、构建后 PG 池检出数回到基线。变异——去掉段预算 → 集成用例红（外层 `wait_for(…, 10)` 兜底超时）；把组件段也包进等值预算 → 回归锁红；去掉 `events` 的子源级预算 → 「异常计数子源仍在」用例红。
2. **R1-F02（P1）不可用段的属性不写入。** 方案：`_root_attributes` 对 `available = false` 的段整体不写其属性（`agents.active` / `agents.failed`、`token.*` 三键、`cache.hit_rate`；`retrieval.*` 两键随延迟段可用性、`events.*` 三键按子源 None 滤除——现状保留）；`health.status` / `health.build_degraded` / `health.failed_components` 恒写入。验收 `_expected_root_attributes` 的期望构造同步按 `available` 过滤（与规格同向，不再与实现同构）；单测 `test_root_span_attributes_follow_degraded_sections` 的 docstring 与断言改写，并补 agents / tokens / cache 降级的键缺席断言。对标：Prometheus 的 staleness 语义——序列不再暴露时以 staleness marker 标记、查询不返回值而非落 0（「A time series will go stale when it is no longer exported」）——absence ≠ zero；OTel 的属性规范只规定取值类型（str / bool / int / float），不规定缺省语义，本方案不以其为据。验证：单测先红；变异——去掉 `available` 判定 → 新用例必红。
3. **R1-F03（P1）集成测试哨兵改手写。** 方案：文件内定义 `_UntouchedSession`（`__getattr__` 返回「记账即抛错」的可调用，`calls` 列表），`set_session(cast(AsyncSession, sentinel))`，`finally` 复位后断言 `calls == []`；删除 `from unittest import mock`；文件头「唯一的替身是……哨兵」改为「手写哨兵，不引用替身库」。对标：用户裁定（2026-12-08——集成/验收的计数断言用手写薄包装与哨兵）；7-3 先例 `tests/integration/test_integration_api_gateway.py:421-468`。验证：既有用例语义不变；变异——`count_by_status` 改回恒走请求 session → 哨兵记账非空必红。
4. **R1-F04（P2）评估读取的进程级并发闸。** 方案：闸从「每次构建一个」改为「同一事件循环内在途的构建共享一个」——模块级 `WeakKeyDictionary[AbstractEventLoop, weakref.ref[Semaphore]]`（弱键 + 弱值：被争用过的 `Semaphore` 强引用其事件循环，值若存强引用则表项永不消失——评审员探针实证；构建期间由 `_load_latest_evaluations` 的局部变量持强引用，同时在途的构建取到同一闸，无构建在途时闸随最后一个持有者回收）。`asyncio.Semaphore` 自 3.10 起在首次需要等待时绑定循环，按循环分闸使多循环进程（测试的逐用例循环、CLI 的私有循环）互不串扰；每进程在途的评估读合计不超过 8 路——20 路并发下 Redis 连接需求 ≈ 20 × (SCAN 1 + PING 1) + 8 = 48，低于池上限 100；排队时延 = 构建数 × 读取数 × RTT ÷ 8（20 × 200 × 1ms ÷ 8 = 0.5 秒），RTT 更大时由段预算转为可见降级而非静默 null（写入设计要点）。故事设计要点与 R3-21 的「由网关限流兜底」订正——令牌桶限速率不限并发。对标：舱壁模式（Resilience4j `SemaphoreBulkhead`——「Max amount of parallel executions allowed by the bulkhead」是依赖维度的进程级并发上限，不是每请求一个信号量）。验证：单测先红——①两次并发构建各 100 个 Agent → 合计在途峰值 ≤ 8（现状两构建各 ≤ 8、合计可到 16）；②跨循环回归锁——两个独立事件循环各自做两路并发构建、每路 12 个带 `sleep` 的 Agent（两循环内都发生争用——闸只在争用时绑定循环，单闸变异必须在这里红）；③共享闸的许可不因取消而泄漏——挂起的评估读令一路构建的 `agents` 段超时降级期间，另一路慢评估读的构建保持在途并与它共享同一闸（两路构建分属预算不同的两个服务实例——闸是模块级按循环分的，与实例无关；同一实例的两路构建共享同一预算与截止时刻、会同时超时；挂起构建缩至 0.05 秒、慢构建取缺省预算，峰值只计慢构建的读取）；超时后断言该构建余下的读取仍能占满 8 路（在途峰值恰为 8）且其 `agents` 段不降级（许可泄漏时该构建会卡在剩余许可上；闸随最后一个持有者回收——循环存活期间表里留一个「循环 → 死弱引用」桩，下次取闸即覆盖，解引用为 None 视同无闸）；既有 `test_evaluation_loads_are_bounded` 不变。变异——改回每次构建新建闸 → ①红；改成单一全局闸 → ②红；把 `async with gate` 改成仅在该 Agent 读取成功时释放（许可泄漏形态——慢构建读不到任何许可并超时降级）→ ③红。 **Round 2 勘误（2026-12-11）**：本条的「跨请求合计不超过 8 路」与「连接需求 ≈ 48 < 100」按旧的「每次构建」语义取值——上限已于 Round 2 重标定为 16（单构建落在部署模板池上限 20 内、RTT 5ms 的 20 路满载在段预算内），见 R2-F02 与设计要点「评估快照读取有界并发」。
5. **R1-F05（P2）集成用例按本用例身份定位 failed Agent**：`next(agent for agent in listed if agent.agent_id == agents[2].agent_id)`——不再在共享键空间的枚举结果上取「第一个 failed」。验证：既有用例语义不变（定位对象从「任一 failed」收窄为本用例条目）。
6. **R1-F06（P2）共享表增量断言改「不少于 + 本场景条目可定位」**：发件箱 pending 增量 `>= 2` 且本场景两行 `status = 'pending'`（新增标量查询助手——现文件只有 `_targeted_delete`）；死信入队后 `>= 2`、处理后 `>= 1`，且本场景余量按 `event_id` 过滤恰为 1。验证：实跑通过；人工核对断言形态。
7. **R1-F07（P2）SQL 级错误用例补六组件门控**：用例开头 `_require_six_components()`——其余组件不可达时跳过而非红（同族断链用例已是此形态）。验证：实跑通过；人工核对门控调用位于断言之前。
8. **R1-F08（P2）MinIO 探测不读代理环境变量**：`httpx.AsyncClient(transport=…, trust_env=False)`——minio-py 缺省 `PoolManager` 不读代理环境变量（锁定版 urllib3 2.7.0 的 `poolmanager.py` 零处 `getproxies`），探测与被探测的真实路径须同口径（设了 `HTTP_PROXY` 而 MinIO 主机不在 `NO_PROXY` 的环境里，探测经代理、真实对象存储直连——误判）。对标：httpx 的 `trust_env` 开关决定是否读取环境变量里的代理与证书配置（官方文档 Environment variables 一节；锁定版 0.27.2 在显式 `transport` 下本就不读环境代理——所以验证只能捕获构造实参）。验证：单测以薄包装捕获构造实参断言 `trust_env is False`；变异——去掉该实参 → 红。
9. **R1-F09（P2，台账）计数器双记登记**：`deferred-work.md` 事件消费基建锚位补「激活前须退役或改造 `CostMetricsListener` 的指标转发——账本是成本真相源」；`llm_usage_recorder.py` 模块 docstring 加知悉注记。验证：人工核对（无测试面）。
10. **R1-F10（P3）`ComponentProbeResult` 守卫 + 组件段兜底不报绿。** 方案：值对象加两条守卫（`status` 须为 `HealthStatus` 成员——`str, Enum` 混入陷阱：裸字符串 `"unhealthy"` 与枚举成员相等且同哈希，却被推导里的 `is` 比较放过；`UNHEALTHY` 必带 `detail`——AC-2「失败时为失败类别名」）；`_empty_components` 改为 `_failed_components`——探测管线自身失败时对全部探测各给一条 `UNHEALTHY` 条目（`detail` 取异常类名），不再以「零条目 + 可用」兜底（取不到数据不得报绿；关键组件在列即 `unhealthy`——宁红勿绿；可达面只有追踪上下文管理器抛错或适配器违约）。验证：单测先红（裸字符串状态与无 detail 的 unhealthy 构造抛 242；管线失败的触发形态取「探测替身返回 None」——畸形结果在 `_run_probe` 映射时抛 `AttributeError` → 六条 `unhealthy` 条目、`detail` 为 `AttributeError`、状态 `unhealthy`；不取「追踪替身对所有 span 抛错」——那条路径是分段子 span 自身的上下文管理器失败，`_traced_section` 的 `with` 先于 `try`，会击穿 `build_dashboard`，属追踪通道自身故障（`PhoenixTracer.create_span` 的装配段已守卫），本方案不为其加兜底）；变异——逐通道：去掉类型守卫、去掉 detail 守卫、兜底改回空条目 → 各对应用例红。
11. **R1-F11（P3）`DashboardPolicy` 构造期守卫 + 删除伪旋钮。** 方案：`__post_init__`——`token_trend_hours` / `max_agents` / `agent_scan_limit` / `max_agent_sessions` 为正整数（bool 排除），`probe_timeout_seconds` / `section_timeout_seconds` / `outbox_stale_seconds` 为正的有限数、`retrieval_p95_target_ms` 为非负有限数，违例抛 242（装配期即败，而非首次请求时静默产出「六组件全 timeout」「趋势为空」）；删除 `min_samples_for_target`——它与 DTO 守卫硬编码的常量 `MIN_SAMPLES_FOR_TARGET` 重复（契约、架构、验收与集成测试零引用，只有服务 3 处、单测 2 处与故事 2 处需同步），改它只会令延迟段因守卫恒降级，服务直接引用常量（单一真源）。验证：单测——非法策略逐字段抛 242；`test_default_values` 同步（删该字段一行、增 `section_timeout_seconds`）；`test_sample_threshold_is_shared_by_policy_and_dto_guard` 改写为「服务与 DTO 守卫同读常量」；变异——去掉任一字段守卫 → 对应用例红。
12. **R1-F12（P3）延迟度量两处线程安全细节**：直方图延迟构造移入样本锁内双检（多线程首次并发 `record` 各自构造、败者抛 `Duplicated timeseries` 被吞——丢一次观测并记一条误报告警）；`record` 的时钟读移入锁内（锁外读钟 + 锁内追加可使 deque 时刻非单调，窗口逐出依赖单调）。验证：①以薄包装替换模块内的 `Histogram`（构造时睡 5 毫秒并计数）、8 线程并发首次 `record` → 构造恰 1 次、窗口样本 8 条（现状构造多次）；②确定性构造——时钟替身对首个调用线程阻塞（带超时）直至另一线程完成一次 `record`：现状（锁外读钟）必然乱序，修复后（锁内读钟）必然单调。变异——两处分别改回 → 对应用例红。
13. **R1-F13（P3）熔断器成功通知先于入账等待**：两条路径把 `self._circuit_breaker.on_success()` 挪到 `_record_usage` 之前——API 调用已成功，入账等待（最长 1 秒）期间被取消时不应漏记成功。验证：两条路径（`generate` / `structured_generate`）参数化——入账挂起期间取消 → 记录型熔断器的成功计数恰 +1；变异——逐路径改回原顺序 → 对应参数红。
14. **R1-F14（P3）RabbitMQ 探测的关闭加屏蔽并显式保活**：`task = asyncio.ensure_future(connection.close())` 登记进模块级集合（完成回调移除）后 `await asyncio.shield(task)`——外层预算在关闭阶段触发时关闭仍作为后台任务跑完。强引用须显式登记：Python 官方文档明示事件循环只持任务的弱引用、`shield` 的引用随外层 future 完成而消失，裸 `await asyncio.shield(connection.close())` 在外层超时后关闭任务可能被回收（评审员探针实证）。验证：①`close()` 挂起的连接替身 + 外层 0.02 秒预算 → `probe()` 以 `TimeoutError` 返回，放行后关闭完成标志为真（现状取消吞掉关闭）；②外层超时后丢弃测试侧对连接的强引用（只留弱引用）并 `gc.collect()`、经弱引用取放行事件并放行 → 独立 holder 里的关闭完成标志仍为真（裸 shield 写法下连接与事件一并被回收、无从放行——必红；放行事件若被测试侧强持有，则「事件 → 等待 future → 回调 → 任务」整条链强可达、裸写法同样存活，不起判别作用）；既有 `close.assert_awaited_once()` 用例不变。
15. **R1-F15（P3）Agent 排序的平局决胜**：`key = (agent.updated_at, str(agent.agent_id))`——更新时刻相同的 Agent 不再随 SCAN 顺序漂移出 200 截断边界。验证：201 个 `updated_at` 相同的 Agent、枚举按 `agent_id` 升序返回 → 被截掉的是 `agent_id` 最小的那条（现状按枚举序截掉最大的）；变异——去掉平局决胜 → 红。
16. **R1-F16（P3）`list_all` 对 SCAN 重复键保序去重**：`list(dict.fromkeys(keys))`——Redis SCAN 在键空间 rehash 期间可返回重复键（Redis 官方命令文档：「A given element may be returned multiple times… up to the application to handle」；redis-py 5.3.1 的 `scan_iter` 直接 `yield from data`），重复条目会重复计入两个计数。验证：`scan_iter` 替身产出 `[k1, k2, k1]` → 返回两个 Agent、不重复；变异——去掉去重 → 红。
17. **R1-F17（P3）CLI 验收断言精确化**：`"healthy" in row` 是子串匹配、同样命中 `unhealthy`（7-3 R1-F07 同型）——改为「状态单元格恰为 `healthy` 或 `unhealthy`」。验证：落地后验收实跑；另以一次性探针核对新旧判定对「含 `unhealthy` 的行」的判别（旧判定放行、新判定只接受精确单元格），结果记入落码记录。
18. **R1-F18（P3）账本集成测试三处微瑕**：清理函数 docstring 去掉并不存在的「rowcount 断言」声称；`engine.dispose()` 移入 `finally`；DSN 改 `URL.create`（f-string 拼接口令含特殊字符即裂，同故事另一集成文件已是正确形态）。验证：实跑通过；两处形态为人工核对（无新增断言）。
19. **R1-F19（P3）死信验收的清理登记先于入队**：按 `event_id` 登记定向清理——清理动作先以定向 SQL（`SELECT id … WHERE event_id = …`）取条目 id、再走既有 `mark_action_taken`（保住故事「死信条目置为 processed、不删除」的口径），登记先于入队；清理动作在「入队失败、无行可标」时零行即返回（免得 teardown 报错盖住原始失败）；入队后的「经 `get_by_status` 可定位」断言保留（AC-12 验证项）。验证：实跑通过；人工核对「登记先于入队」。
20. **R1-F20（P3）`exception_handlers.py` 注释订正**：`EXCEPTION_000` 实际匹配码形正则，它被排除靠的是「只取类自身定义的码 + 不遍历根类」。验证：grep 核对注释与正则行为一致（探针：`EXCEPTION_000` 对 `EXCEPTION_\d+` 的 `fullmatch` 为真）。
21. **R1-F21（P3）`TokenUsageQuery` 的异常上下文键**：`context = {field_name: str(value)}`。验证：单测断言 `exc.context == {"start": …}`（现状键恒为 `field_name`）。
22. **R1-F22（P3）测试内动态异常子类**：用例收尾丢弃 `pytest.raises` 捕获的异常对象（traceback 帧引用该类）后 `del` 该类并 `gc.collect()`，并在同一用例断言派生码集不再含该码。验证：该断言在收尾前为假（现状）、收尾后为真。
23. **R1-F23（P3）契约测试的 `__main__` 块移至文件尾**。验证：`pytest --collect-only` 收集数不变、位置人工核对。
24. **R1-F24（P3）脱敏用例 docstring 订正**。验证：人工核对（无测试面）。
25. **R1-F25（P3）`error_code` 字段说明与路径 description**：响应模型 8 处与 yaml 同名字段改「段降级时的异常码（领域异常写其码，其余写 `UNCODED:<异常类名>`；未降级为 null）」，路径 description 的「异常计数（本进程）」限定到异常计数子源。验证：契约测试（yaml 合法性与结构对账）全绿。 **Round 3 勘误（2026-12-11）**：「响应模型 8 处」实为 6 处（5 处统一说明 + events 段另述），yaml 同为 6 处。
26. **R1-F26（P3）删除恒不可达分支**：`_raise_if_base_exception` 之后直接 `return list(results)`。验证：既有取消透传用例不变。

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 本故事 AC-1（预算条款与验证项）、AC-2 验证标准（MinIO 探测不读代理环境变量）、AC-3（进程级并发闸的口径）、AC-6（不可用段的属性整体不写）、AC-12 正文与验证标准（挂起型故障的子源级预算、集成侧增量断言口径）、聚合策略段（`section_timeout_seconds`、守卫、删除 `min_samples_for_target`）、DTO 表 `LatencyStat` 行（策略引用的措辞）、端口契约表 `HealthDashboardPort` 行、DC-19（`trust_env = false`）、DC-26（新增）、设计要点（评估快照读取有界并发、数据段时间预算、探测管线失败的兜底）、AC 一致性校验表 #9 与 OD-10（「Story 自定口径」补数据段预算）、R3-21 注记订正、测试隔离约束表（共享表增量断言口径）、Task 6 循环 B/C 的变异清单补「审查修订」行、场景表第 18 行（断言口径补「不可用段」）、File List；`docs/architecture/interface-design.md` §16.4（时间预算与并发闸两句）；`docs/architecture/architecture.md` §14.4 交付注记（数据段同预算一句）；`docs/api/openapi.yaml`（`error_code` 字段说明与路径 description）；`_bmad-output/implementation-artifacts/deferred-work.md`（R1-F09、DF3、DF4）。

##### Round 1 方案评审记录（C3）

**首评（两位评审员，均「合格·附最小修改清单」）：**

- 评审员甲（方案正确性与组合交互面）的阻断项与吸收：①R1-F04 的弱键语义不成立——被争用过的 `Semaphore` 经 `_loop` 强引用其事件循环，`WeakKeyDictionary` 的值存强引用时表项永不消失 → 改弱键 + 弱值、构建期由局部变量持强引用（已吸收）；②跨循环验证无判别力——同一闸跨循环只在两边都争用时才抛 → 两循环各做两路并发构建并补「单闸」变异（已吸收；评审员乙独立提出同一形态）；③同步清单漏列六处——DTO 表 `LatencyStat` 行、`test_default_values`、AC 一致性校验表 #9 与 OD-10、AC-12 正文、设计要点 R1-F10 注记、DC-19（全部并入清单）。不阻断建议：tarpit 用例收尾显式关连接并 `wait_closed()`、计时断言贴预算、DC-26 写明评估闸排队计入段预算的权衡、R1-F19 以定向 SQL 取 id 后仍走 `mark_action_taken`、R1-F06 需要标量查询助手（均已吸收）。
- 评审员乙（业界对标与可验证性）的阻断项与吸收：①「events 段按段计预算」与 AC-12「三个子源各自容错」冲突——PG 挂起时进程内异常计数子源被一并报不可用，恰在故障期丢失错误计数 → 改子源级预算 + 共享截止时刻，`events` 段豁免通用包裹（已吸收——见下方裁决）；②跨循环回归锁无判别力（与评审员甲②同源，已吸收）；③对标措辞三处失实——Spring Boot 改引 spring-projects/spring-boot#4391 与 #43449 并注明社区做法不一致（DOWN / UNKNOWN）、「不可用段不写入」只引 Prometheus staleness（OTel 规范只规定属性类型）、十二条代码改动项补验证列（已吸收）；④缺漏的验证面——预算取消后闸许可全额释放、超时后的 WARNING 与 `build_degraded`、CLI 摘要行在超时降级下的取值、R1-F13 两条路径参数化与逐路径变异（均已吸收；CLI 摘要行由既有「降级段取 None」用例承载，另补一条非领域码形态的摘要行单测）。
- **主会话裁决（评审员甲②与评审员乙①相左）**：events 段的预算取评审员乙的「子源级 + 共享截止时刻」——AC-12 的「三个子源各自容错」是该段的核心语义，PG 挂起时进程内异常计数恰是故障期最该保留的观测量，代价只是十几行与一次显式的截止时刻传递；总上界、三子源顺序与串行断言都不变。
- **未采纳并说明理由：** 无（两位评审员的阻断项全部吸收）。

**首评的证伪留痕**（评审员探针实证，不落方案、防后续轮重推）：段级 `wait_for` 不会把子任务的 `CancelledError` 改写成 `TimeoutError` 或吞掉外层取消（两形态均原样穿透）；等值预算下组件段的外层先触发、六条目丢失（20/20 次——豁免必要且确定）；R1-F13 对调顺序不击穿客户端单测（既有用例只断言记录器的调用次数）；R1-F10 类型守卫不击穿既有构造点（15 处构造全用枚举成员）；R1-F14 的 shield 不使 `close.assert_awaited_once()` 变红；R1-F11 守卫不击穿既有小值注入、契约/架构/验收/集成对 `DashboardPolicy` 零引用；盲审的「迁移 020 存在性守卫」不成立（19 条既有迁移均无守卫、该表从未经标准路径建出）。

**复评（两位评审员，均「合格·附最小修改清单」——首评阻断项全部闭合，各余一条修订自引入的机理 / 验证项，已吸收）：**

- 评审员甲：R1-F04 验证③「预算耗尽取消后许可全额释放」在弱值形态下恒真——挂起构建被取消后其局部强引用消失、闸随之回收，后续构建取到的是全新闸 → 改为「挂起构建超时期间另一路慢评估读的构建保持在途并共享同一闸；超时后断言该构建余下读取仍能占满 8 路且 `agents` 段不降级」（已吸收）。不阻断建议（闸回收的措辞精度、R1-F12 ② 改确定性构造、R1-F22 一并丢弃捕获的异常对象、同步清单两处可选补充）均已吸收。
- 评审员乙：R1-F14 的机理陈述失实——`shield` 的引用随外层 future 完成而消失，裸 `await asyncio.shield(connection.close())` 在外层超时后关闭任务可能被回收（探针实证）→ 改 `ensure_future` + 模块级集合登记 + `shield`，验证补「丢弃测试侧引用并 GC 后放行仍完成」（已吸收）。不阻断建议（集成时延上界取 `max(…)`、R1-F10 触发形态限定为探测替身返回 None、R1-F04 ③ 断言峰值恰为 8、R1-F19 无行可标时零行返回、R1-F08 引文改述）均已吸收。
- 两位评审员各自以探针复刻实证了 events 子源级预算的四个性质（预算耗尽后 `wait_for(…, 0)` 立即超时且内层协程不启动；挂起形态下期望的降级形状；非超时异常仍走子源级容错；第一个读失败即短路）与「弱键 + 弱值」闸的两点（在途构建共享同一闸、无构建在途时闸被回收）；评审员乙明示认可主会话对 events 段预算的裁决。

**复评的证伪留痕**（不落方案、防重推）：评审员甲首评探针里「单一全局闸在另一循环不抛」是探针把同步函数误标成 `async def`（协程从未运行）所致——订正后单一全局闸在第二个循环争用时抛 `bound to a different event loop`，跨循环回归锁有判别力。

**二次确认（两位评审员）：** 评审员乙「**优秀**」（零阻断项）——九处修订无新的失实，R1-F14 的登记写法与 Python 文档一致，并给出三条落码口径（R1-F14 验证②的放行原语只能经连接的弱引用到达、R1-F04 ③ 须用两个预算不同的服务实例、变异清单补一条许可泄漏形态）；评审员甲「合格·附最小修改清单」——机理与代码改动无失实，余两处验证条款缺构造前提（与评审员乙的落码口径同源：R1-F04 ③ 的两路构建须分属预算不同的实例、R1-F14 验证②的放行句柄须是弱引用），明示「改后无需再复评即可落码」。两处前提与变异补充已写入 R1-F04 / R1-F14——**门禁通过，Round 1 据此落码**。

##### Round 1 落码记录

**与评审稿的差异（三处，如实登记；前两处以新用例锁定、未经 C3 复评）：**

1. **跨循环回归锁的形态**——评审稿为「两个独立事件循环各自做两路并发构建」（先后运行）。变异实证发现它对「闸共用登记键（忽略循环键）」的变异恒绿：弱值形态下循环之间无构建在途时闸已被回收，后一个循环取到的是全新闸。改为「两个事件循环上的构建**并发在途**」——线程 1 的构建持闸挂起（令闸在它的循环上保持存活），线程 2 同时在另一循环上做争用构建，以「线程 2 的四个评估分数逐值在位」判定它确实用上了自己的闸（闸不可用时取许可抛的 `RuntimeError` 会被单 Agent 读取的容错吞为「无评估」——分数落为 None 而段仍可用，只断言 `available` 抓不到）。两种「单一全局闸」形态（共用登记键 / 强引用的模块级全局）在此形态下均转红。
2. **`_traced_section` 的预算开关**——评审稿写 `timeout: float | None`；落码首版把缺省值取成 `None`，四个数据段因此都没套上预算（绿阶段的挂起用例一直挂到外层超时才暴露）。改为语义明确的 `bounded: bool = True`，组件段与 `events` 段传 `False`。
3. **`list_all` 的去重写法**——首版把 async 生成器直接塞进同步的 `dict.fromkeys`（红得正确）；改为先收集键再 `list(dict.fromkeys(keys))`。

**测试面（用例数，HEAD → 落码后）：** `test_health_dashboard_service.py` 109 → 134、`test_component_probes.py` 28 → 31、`test_latency_metrics.py` 24 → 26、`test_component_health.py` 17 → 19、`test_litellm_llm_client.py` 63 → 65、`test_redis_agent_repository.py` 41 → 42、`test_system_commands.py` 34 → 35、`test_integration_health_dashboard.py` 25 → 26；`test_token_usage.py` 的 naive 端点用例补异常上下文键断言（41 不变）；`test_exception_handlers.py` 的动态子类用例补收尾回收断言（用例数不变）；契约测试文件只移动 `__main__` 块（收集数不变）。

**变异实证（28 项——按格计 27 格，首格「去掉数据段预算」并进单测侧与集成侧两个变异体，Round 3 核对脚本条目后加注。逐个改坏 → 对应用例转红 → 还原后逐文件 sha256 一致；脚本带磁盘备份与自愈还原，分三批前台执行）：**

| 变异 | 转红用例数 | 变异 | 转红用例数 |
|------|-----------|------|-----------|
| 去掉数据段预算（单测 + 黑洞 PG 集成） | 3 + 1 | 闸改成单一全局（共用登记键 / 强引用全局） | 各 1 |
| 组件段也套段预算 | 1 | 闸许可只增不减 | 3 |
| 死信读不走共享截止时刻 | 1 | 样本下限改为 1 | 2 |
| `events` 段预算放大为 1 小时 | 1 | 去掉 `status` 类型守卫 / `unhealthy` 必带 `detail` 守卫 | 各 1 |
| 降级 `tokens` / `agents` 段仍写零态属性 | 各 1 | 直方图构造移出锁 / 时钟读移出锁 | 各 1 |
| 组件段兜底改回空条目 | 1 | 去掉 `trust_env=False` | 1 |
| 去掉计数字段 / 预算阈值 / P95 目标守卫 | 6 / 7 / 2 | 关闭任务不登记强引用（裸 `shield`） | 1 |
| 去掉排序平局决胜 | 1 | 去掉 SCAN 去重 | 1 |
| 闸改回每次构建新建 | 1 | `generate` / `structured_generate` 的成功通知排回入账之后 | 各 1 |
| 异常上下文键写回固定键 | 2 | 发件箱读面改回恒走请求 session（集成——手写哨兵） | 1 |

另以一次性探针核对了 CLI 验收断言的新旧判定：`"healthy" in row` 对 `unhealthy_but_malformed`、`not-healthy` 两类畸形状态单元格放行，新判定（状态单元格恰为 `healthy` / `unhealthy`）拒绝。首批变异里的三条因我的变异体字符串语法非法被施加前校验拦下（注释吞掉了续行），修正后重做全部转红——不计入「转红」证据。

**回归：** `tests/unit` + `tests/contracts` 15825 passed（基线 15789）；`tests/integration` 946 passed / 9 skipped / 0 failed（基线 906 passed / 9 skipped / 1 failed——既有的 `test_full_hybrid_search_pipeline` 时延门禁抖动，本轮通过）；`tests/acceptance` 1403 passed（基线 1367；改动前本故事验收单独运行时「LLM 响应的真实用量自动入账」被供应商限流打红一次，隔离复跑与本轮全量均通过）；合计 18174 passed / 9 skipped / 0 failed（基线 18134）。验收目录收尾时的 `InProcessSAPBus._consume`「Task was destroyed but it is pending」是 SAP 验收文件的存量退出期噪声（`src/interfaces/sap/bus.py` 本轮零改动）。

**门禁：** 改动的 23 个 `.py` 文件 `ruff check --no-cache` 与 `ruff format --check` 通过；`mypy --no-incremental`（钩子口径，含测试文件）零问题；`lint-imports` 五契约全部 KEPT；Bandit 对 `src/` 改动文件零报告；`detect-secrets-hook` 以基线核对全部改动文件零报告；异常红线与抑制注释三条自查在新增行零命中；`git diff --check` 零尾随空白（两份 CRLF 架构文档的 CR 属误报，不计）。

**CI 环境复现：** 以 CI 作业同款依赖镜像 `harbor.sisys.local/sisys/dependency:l2-latest` 与同款容器选项（root、`--privileged`、`/tmp` 与 `/var/tmp` 为 noexec tmpfs、`host.docker.internal:host-gateway`、仓库只读挂载、`SISYS_TEST_ENV=ci`）复现：黑洞型 PostgreSQL 等 4 个集成用例通过；本故事全部改动的测试文件与验收文件合计 746 passed / 2 skipped（容器内 LLM 端点不可达的两个场景按设计动态跳过）——进程内监听器形态在该环境可达。

**Round 2 勘误（2026-12-11）：** 本记录声称 R1-F02 的「验收 `_expected_root_attributes` 的期望构造同步按 `available` 过滤」已落码——实际未落（提交 `b5fed883` 未触及该函数，场景表第 18 行的订正先于代码），已于 Round 2 补落（R2-F01）；R1-F04 的闸上限 8 于 Round 2 重标定为 16（R2-F02）。
##### Round 2 调研取证（C1）

**视角执行情况：** 四路并行、两批各两路（低并发——Round 1 有三路被限流中止）——回归核查与传播完备性、组合交互与自引入破口、测试判别力与留项处置、验收审计（补做 Round 1 被限流中止的 AC 逐项审计）。四路均完整回报；主会话对每条发现独立复核：三处源码证据逐行对照，闸上限的量化结论以重跑探针复核（`/tmp/sisys-74-review/r2/probe_b5_gate_limit.py`），策略守卫的入参边界以自写探针复核（`probe_main_policy_guard.py`），`wait_for` 对极小正余量的行为以重跑探针复核（`probe_c_waitfor.py`）。

**主会话实测证据：**

1. **Round 1 的「声明已修、实际未修」**：`git show b5fed883 -- tests/acceptance/test_acceptance_health_dashboard.py | grep -c _expected_root_attributes` → `0`——验收侧的根 span 期望构造没有随 R1-F02 落码，场景表第 18 行却已写「期望属性由测试侧独立构造」。两位调研员（回归核查、验收审计）独立命中。
2. **评估闸上限的量化边界**（真实 `HealthDashboardService` + 内存替身，20 路并发 × 200 Agent，缺省 2 秒段预算）：RTT 5ms 档闸 8 → 7/20 请求的 `agents` 段超时降级（`UNCODED:TimeoutError`）、2.03 秒；闸 16 → 0/20、1.58 秒；闸 32 → 0/20、0.91 秒；闸 48 → 0/20、0.58 秒。Redis 连接需求 = 20 × (SCAN + PING) + 闸 = 48 / 56 / 72 / 88，均低于池上限 100。400 路构建里「段可用但部分分数为 None」的静默半截形态为 0；取消后旧闸许可全额归还（`_value` 回满、挂起任务 0）。
3. **`DashboardPolicy` 守卫的入参边界**：`probe_timeout_seconds="2"` / `None` / `2+0j` → 裸 `TypeError`（非 242）；`section_timeout_seconds=Decimal("2")` 通过守卫；对照 `max_agents="5"` → 242。
4. **`asyncio.wait_for` 对极小正余量**：`timeout=0.0` 不启动内层协程；`timeout=1e-9` / `1e-6` 先启动再取消——定时器在粗时钟粒度的平台上可早于截止时刻触发，`_before` 的 `assert_not_awaited` 断言随之平台敏感（本机 Linux 单调钟分辨率 1 纳秒，3000 次采样余量无正值——CI 与本地不可达）。
5. **回归核查的其余结论**：Round 1 的 26 项修复在源码行为面全部在位；同型写法全仓排查（共享表精确增量、`AsyncMock(spec=AsyncSession)` 哨兵、裸 `shield`、探活类客户端读环境代理）无其它命中；`7-4-DF3`~`DF5` 的登记文本与代码现实一致。

#### Round 2 已修复 Patch

- [x] [7-4-R2-P1-01][Review][Patch] **R1-F02 的验收侧同步「声明已修、实际未修」——根 span 的验收期望构造仍与旧实现同构** [tests/acceptance/test_acceptance_health_dashboard.py:1439-1461,1466] — `_expected_root_attributes` 对 `agents.*` / `token.*` / `cache.*` 无条件取值、只滤 None，函数内零次出现 `available`；场景表第 18 行与 R1-F02 方案却已写「按 `available` 过滤」。当前场景全段可用故绿；段降级形态下正确实现反而转红，验收对「不可用段不写入」零判别力——与 Round 1 的 P1-02 是同一缺口的验收半边
- [x] [7-4-R2-P2-02][Review][Patch] **评估闸上限 8 沿用「每次构建」旧语义——进程级语义下偏保守，且与段预算的联合边界未披露** [src/application/services/health_dashboard_service.py:82；AC-3；设计要点「评估快照读取有界并发」] — 进程级合计后 8 路不再对应「每构建 8 路 < 池上限」：RTT ≥ 5ms 的 Redis（跨可用区）在 20 路并发满载时令 35% 请求的 `agents` 段超时降级；设计要点只有定性披露与排队时延公式，没有触发阈值
- [x] [7-4-R2-P2-03][Review][Patch] **端口模块注释仍引用已删除的 `DashboardPolicy.min_samples_for_target`** [src/application/ports/health_dashboard.py:32] — Round 1 删除了该字段，同步清单列了故事 DTO 表行、漏了源码注释；`grep -rn min_samples_for_target src/` 唯一命中即此行
- [x] [7-4-R2-P3-04][Review][Patch] **`_before` 在定时器早触发时「先启动再取消」读——`assert_not_awaited` 平台敏感** [src/application/services/health_dashboard_service.py:451-454；tests/unit/application/services/test_health_dashboard_service.py:1224] — 余量为极小正数时 `wait_for` 会启动内层协程再取消；时钟粒度粗的平台（Windows 约 15.6ms）上死信读被发起后取消，「预算耗尽后读不发起」的断言随之假红
- [x] [7-4-R2-P3-05][Review][Patch] **CLI 单测残留 `"healthy" in row` 子串断言，且 docstring 声称是「验收断言的形态」** [tests/unit/interfaces/cli/test_system_commands.py:203,213] — R1-F17 改了验收步骤、漏了同族单测（`"healthy"` 是 `"unhealthy"` 的子串）；同文件另有两处精确断言兜底
- [x] [7-4-R2-P3-06][Review][Patch] **`DashboardPolicy` 守卫对非数值入参泄漏裸 `TypeError`、`Decimal` 通过守卫后首用才炸** [src/application/services/health_dashboard_service.py:151-163] — 与守卫 docstring「违例抛 242」不符；静态类型与代码常量下不可达
- [x] [7-4-R2-P3-07][Review][Patch] **`HealthDashboardService` 类 docstring 仍称「评估读取并发闸在调用内产生」** [src/application/services/health_dashboard_service.py:323] — 闸已改为模块级、按事件循环分的共享状态——正是 Round 1 修掉的「每次构建新建」形态
- [x] [7-4-R2-P3-08][Review][Patch] **`_close_shielded` 的 docstring 对 CLI 一次性进程不准确** [src/infrastructure/monitoring/component_probes.py:39-40] — 「关闭仍作为后台任务跑完」只对常驻进程成立；`asyncio.run` 收尾时 `asyncio.runners` 取消全部剩余任务，连接随进程回收
- [x] [7-4-R2-P3-09][Review][Patch] **并发闸口径的三个单测断言写死数字 8、争用构造与闸值耦合** [tests/unit/application/services/test_health_dashboard_service.py:1405,1427,1463,750-769] — 闸值一改三处同时失准；`_contended_builds` 用 12 个 Agent × 两路 = 24 次读取，闸调到 32 后不再发生争用、跨循环回归锁静默失效
- [x] [7-4-R2-P3-10][Review][Patch] **「低于 Redis 池上限」的连接预算无可执行断言** [tests/unit/application/services/test_health_dashboard_service.py] — 闸值若被调到 60 以上，连接预算被击穿不会有任何用例转红
- [x] [7-4-R2-P3-11][Review][Patch] **Round 1 新增用例的三处时序余量与失败形态** [tests/unit/application/services/test_health_dashboard_service.py:1430-1464,1466-1507；tests/unit/infrastructure/monitoring/test_latency_metrics.py:346-380] — 许可归还用例的慢构建用缺省 2 秒预算而负载约 175 毫秒（极端慢 CI 上慢构建自身会超时假红）；跨循环回归锁 `join(timeout=10.0)` 后不检查线程是否结束（超时会在取结果处 `KeyError` 而非清晰断言）；时钟顺序用例在修复后固定多等 1 秒
- [x] [7-4-R2-P3-12][Review][Patch] **接线清单「13 行各自有承载」只有下界守卫（清偿 `7-4-DF2`）** [tests/unit/architecture/test_arch_health_dashboard.py:100-128,508-511] — `len(...) >= 13` 与文件去重 `>= 10`：删掉任一行的承载对后仍绿；现有 24 个承载对恰按故事表行序排列，改为「清单行 → 承载对」显式映射并与故事表首列对账

#### Round 2 已推迟 Defer

（无新增留项——`7-4-DF2` 在本轮清偿；`7-4-DF3`~`7-4-DF5` 维持原登记。）

##### Round 2 修复方案（C2）

**编号规则：** `R2-F<序号>` 对应上方 Patch 条目。每项列：方案 → 对标依据 → 验证。本节为吸收两位评审员意见后的**修订稿**（首评意见与吸收情况见下方「Round 2 方案评审记录」）。

1. **R2-F01（P1）验收期望构造按段可用性过滤。** 方案：`_expected_root_attributes` 对 `agents` / `tokens` / `cache` / `latency` 四段按 `available` 置 None（与规格同向——不照抄实现：只读响应体的哨兵键，不读服务内部状态；`latency` 降级时条目为空、p95 本就取不到）；步骤 docstring 由「服务在传入前滤除 None」改为「不可用段整体不写入、null 指标不写入」；并在同一步骤里加**期望构造自检**（先例：契约对账器的内存样本自检、本文件的场景绑定对账用例）——对真实响应体的一次深拷贝人为置 `tokens.available = false`，断言该副本的 `token.*` 三键不在期望集合中、而真实响应体的期望集合不变。对标：Prometheus staleness（absence ≠ zero，同 Round 1）。验证：验收场景「仪表盘指标经 OpenTelemetry Trace 输出」实跑通过（含自检）；变异——期望构造去掉 `available` 判定 → 自检断言必红（副本的 `token.*` 三键仍在期望集合）。
2. **R2-F02（P2）评估闸上限 8 → 16，并把联合边界写进设计。** 方案：`_EVALUATION_LOAD_CONCURRENCY = 16`。取值须同时满足三个约束——①**单构建落在仓内部署模板的池上限内**：`deploy/redis/.env.example:20` 的 `REDIS_MAX_CONNECTIONS=20`（池非阻塞，超限即抛）、评估读超限会被 `RedisSnapshotStore.load` 吞成 None 分数——16 + 组件探测 PING 1 + Agent 枚举 SCAN 1 = 18 ≤ 20（取 32 不满足：33 > 20，把「慢 Redis 下的可见降级」换成「小池部署下的静默空分」）；②**RTT 5ms 的 20 路并发满载在段预算内**：实测 0/20 降级、1.58 秒（缺省 2 秒预算，余量 0.42 秒——余量同样建立在替身探针的乐观下界上，真实链路再高一成左右；降级形态可见、非静默；闸 8 为 7/20 降级）；③**池 100 下 20 路满载的连接预算**：16 + 20 × 2 = 56，余量 44（不取 48：88 距上限只余 12——网关每个认证请求约 3 次 Redis 命令，按利特尔法则突发十倍时约 10 条，余量偏薄；池超限的后果是网关 503，波及全 API 面）。排队时延公式 `构建数 × 读取数 × RTT ÷ 闸` 是**下界估算**——纯闸模型的 make-span 高 5~12%，真实服务探针（含 SCAN、探测与段编排）在闸 16 下高约两成（1.58 秒对公式 1.25 秒）；按两成的放大系数，RTT 超过约 6ms 时 20 路满载开始降级（可见降级，非静默）。并发构建数有上界：N 路并发满载需 `2N + 闸 ≤ 池上限`——部署模板的池 20 下 N ≤ 2、代码缺省的池 100 下 N ≤ 42；闸 16 的前提是池上限 ≥ 18。单测四件：断言与 docstring 改为引用常量；字面锁 `== 16`；**两级连接预算不变量**（单构建 `闸 + 2 ≤ 部署模板池上限`——从 `deploy/redis/.env.example` 解析（受版本控制、CI 全量检出；解析先例 `test_redis_config_extension.py:125-134`），模板调低时必红、模板缺键给独立断言、失败消息点名闸值与模板值；20 路并发 `闸 + 2 × 20 ≤ 代码缺省池上限`——`monkeypatch.delenv("REDIS_MAX_CONNECTIONS")` 后读 `RedisConfig.from_env()`，先断言读回 100：pytest 进程内该变量被 `tests/environments.py:746` 强制为 256，不删则断言恒真）；**时延侧算术不变量**（`max_agents × 5ms × 20 ÷ 闸 × 1.25 ≤ 段预算`——系数 1.25 取自真实服务替身探针的实测放大，闸 16 → 1.56 秒判绿、闸 12 → 2.08 秒必红；量化表最坏一格的可执行形态，不加计时型回归锁）。`_contended_builds` 改为按闸值取 Agent 数（`_EVALUATION_LOAD_CONCURRENCY * 2`——两路合计远超闸，确保争用发生；闸只在争用时绑定事件循环），持闸挂起的一方放行后也返回评估快照，回归锁对两侧都断言「分数逐值在位」。故事同步：AC-3「至多 8 路」→ 16 路；设计要点补量化表（闸 8 / 16 / 32 / 48 × RTT 1 / 5 / 50ms 的降级数与耗时）、两级前提与触发阈值、证据等级（**设计依据·替身探针·乐观下界**——RTT 以 `asyncio.sleep` 模拟，不含连接获取、序列化与 Redis 单线程执行开销；真实链路满载证据不可得）；DC-26 的「评估闸上排队计入 `agents` 段预算」补触发阈值；`interface-design.md` §16.4 同步；R1-F04 方案与 Round 1 落码记录各加一条「Round 2 勘误」。对标：舱壁模式的并发上限是依赖维度的保护值，须随被保护资源的预算（连接池——Resilience4j `maxConcurrentCalls`「Max amount of parallel executions allowed by the bulkhead」；SQLAlchemy QueuePool「the total number of simultaneous connections the pool will allow is pool_size + max_overflow」——池上限须覆盖并发消费者）与调用方的等待预算（`maxWaitDuration`「Max amount of time a thread should be blocked for when attempting to enter a saturated bulkhead」）双向标定。验证：单测先红——常量调到 16 后写死 8 的三条断言中 `peak == 8` 必红（证明须引用常量）；变异——常量改回 8 → 字面锁与时延不变量必红（8 路 → 2.5 秒 × 1.25 > 2 秒预算）；常量临时改为 61 → 20 路连接预算不变量必红；改为 19 → 单构建连接预算不变量必红（19 + 2 > 20）；改为 12 → 时延不变量必红（2.08 秒 > 2 秒）；跨循环回归锁在「单一全局闸」两种形态下仍必红。
3. **R2-F03（P2）端口模块注释订正**：改为「DTO 守卫与聚合服务同读该常量（策略不设该旋钮）」。验证：`grep -rn min_samples_for_target src/` 零命中。
4. **R2-F04（P3）`_before` 的确定性短路——阈值取时钟分辨率。** 方案：模块级常量 `_CLOCK_RESOLUTION = time.get_clock_info("monotonic").resolution`（与事件循环的 `_clock_resolution` 同源；模块级——供单测放大），`_before` 的入参类型由 `Awaitable` 收窄为 `Coroutine`（`close()` 才合法；三个调用点都传协程）；先算余量，`remaining <= _CLOCK_RESOLUTION` 时直接关闭未启动的协程并抛 `TimeoutError`，否则交给 `wait_for`。理由：`wait_for` 对 `timeout <= 0` 本就不启动内层协程（「余量 ≤ 0 短路」零增益）；会「先启动再取消」的是**极小正余量**——事件循环的定时器可提前至多一个时钟分辨率触发（CPython `base_events.py::_run_once` 的 `end_time = self.time() + self._clock_resolution`），粗时钟平台（Windows 约 15.6ms）上余量是 0 ~ 15.6ms 的正数。放弃的预算至多一个分辨率（Linux 为 1 纳秒——该阈值在 Linux 上等价于「余量 ≤ 0」）。对标：CPython 3.11 `asyncio/tasks.py::wait_for` 与 `asyncio/base_events.py::_run_once` 源码。验证：新增单测——以 `monkeypatch.setattr` 把 `_CLOCK_RESOLUTION` 放大到 0.05 秒并取真实正余量 0.01 秒（Linux 上两次读钟间隔数十纳秒、已大于 1 纳秒分辨率——自然构造不出「小于分辨率的正数」）：修复前读被发起一次、按阈值短路后不发起；余量恰为 0 与负数留作回归锁；「无 never-awaited 告警」只对「抛超时但忘关协程」的实现有判别力——观测须在 `warnings.catch_warnings(record=True)` 内释放协程引用并 `gc.collect()`（告警在析构时发出）。变异——去掉短路 → 放大分辨率的正余量用例红。黑洞 PG 集成用例仍覆盖该路径的终态（不区分「未启动」与「启动后取消」——那是单测层性质）。 **Round 3 勘误（2026-12-11）**：短路分支的显式 `raise TimeoutError` 属应用层以内置异常做控制流（6-8 代码审查 R1-F1 已判同型写法越权）——已于 Round 3 改回「余量先扣一个时钟分辨率再钳 0 交给 `wait_for`」，三性质不变（见 R3-F01）。
5. **R2-F05（P3）CLI 单测断言精确化**：状态单元格 ∈ {`healthy`, `unhealthy`}；docstring 去掉「验收断言的形态」。
6. **R2-F06（P3）策略守卫先判数值类型**：三个时长字段与 P95 目标的校验前加 `isinstance(value, (int, float)) and not isinstance(value, bool)`，否则走 242（`Decimal` 等非 `float` 子类一并拒绝——`asyncio.wait_for` 的算术只接受实数；`numpy.float64` 是 `float` 子类，仍被接受）。验证：单测参数化补 `"2"` / `None` / `2+0j` / `Decimal("2")` 四种形态 → 242。
7. **R2-F07（P3）类 docstring 订正**：「实例无状态；评估读取并发闸是模块级、按事件循环分的共享状态，时间锚与 span 在调用内产生」。
8. **R2-F08（P3）`_close_shielded` docstring 订正**：补「一次性进程（CLI）由 `asyncio.runners` 在循环结束时取消剩余任务，连接随进程回收」。
9. **R2-F09（P3）三处测试时序余量**：许可归还用例的慢构建显式注入 `section_timeout_seconds=10.0`（消除对缺省预算的余量依赖）；跨循环回归锁 `join` 后断言 `not thread.is_alive()`（超时给出清晰失败）；时钟顺序用例的等待超时由 1.0 秒降到 0.2 秒（修复后先读钟的线程持锁等待到超时，用例每次运行固定多花这段时长）。
10. **R2-F10（P3，清偿 `7-4-DF2`）接线清单显式映射**：`_WIRING_ASSERTION_FILES` 改为 `_WIRING_CHECKLIST: tuple[tuple[str, tuple[tuple[str, str], ...]], ...]`——13 行各挂承载对集合（行标识取故事 Task 0 接线清单表首列，去反引号）；断言三层：①参数化遍历「(行, 文件, 标识)」——文件存在且标识在位；②行数恰 13、行标识唯一、每行承载对非空；③与故事表对账——以正则定位表头（`^\|\s*组件\s*\|\s*接线断言\s*\|`，定位失败给清晰断言）后解析首列，断言其集合等于映射的行标识集合（两向防漂移：故事加行须补映射、映射多行须回故事）。补五处缺口（`token_usage_ledger` 行补契约 `TestTokenUsageLedgerPort`、`llm_usage_recorder` 行补契约 `TestLlmUsageRecorderPort`、`events` 段行补验收 `verify_outbox_pending_delta` / `verify_dead_letter_delta` / `verify_server_errors_unchanged`）并把两个弱子串标识换成定义形态（`list_all` → `class TestAgentRepositoryPortContract`、`system-dashboard` → `def test_dashboard_requires_admin_on_standard_tiers`），承载对 24 → 29。验证：删掉任一行的全部承载对 → 「每行承载对非空」必红；从故事表删一行或加一行 → 对账必红。
11. **R2-F11（P3，文档）**：测试隔离约束表登记「数据段预算的慢 CI 偶红窗口」（与账本入账 1 秒上限同款注记——持续回归高负载下 PG/Redis 读取偶发超 2 秒时，验收/集成里 `available == True` 的断言会红；生产下降级是设计意图）。

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 本故事 AC-3（闸上限 16）、AC-6 验证标准（验收期望构造自检）、设计要点「评估快照读取有界并发」（量化表、两级前提、触发阈值与证据等级）与「数据段读取的时间预算」（`_before` 以时钟分辨率为短路阈值一句）、DC-26（闸上限与触发阈值）、测试隔离约束表（段预算的慢 CI 偶红窗口）、Task 6 循环 C 的变异清单补 Round 2 修订行、Round 1 修复方案 R1-F04 与 Round 1 落码记录各加「Round 2 勘误」、台账 `7-4-DF2` 核销注记；`docs/architecture/interface-design.md` §16.4（并发闸一句：8 路 → 16 路）。

##### Round 2 方案评审记录（C3）

**首评（两位评审员，均「合格·附最小修改清单」）：**

- 评审员甲（正确性与组合交互）的阻断项与吸收：①R2-F02 取 32 与仓内部署模板互拆——`deploy/redis/.env.example:20` 与开发机 `.env:26` 都是 `REDIS_MAX_CONNECTIONS=20`、池非阻塞：单次构建在 ≥ 32 个带评估的 Agent 时评估读 32 + PING 1 超池，超出的读被 `RedisSnapshotStore.load` 吞为 None（分数 null 而段仍可用——正是 R1-F04 要消除的静默形态）→ 改取 16 并写两级前提（已吸收）；②连接预算不变量在 pytest 进程内恒真——`tests/environments.py:746` 强制 `REDIS_MAX_CONNECTIONS=256` → 断言前 `monkeypatch.delenv` 并先断言读回 100（已吸收）。不阻断建议（排队公式是下界——实测比公式高 5~12%、跨循环回归锁补持闸一侧的断言、R2-F10 计数订正、表头用正则匹配）均已吸收。
- 评审员乙（业界对标与可验证性）的阻断项与吸收：①R2-F04 的「余量 ≤ 0 短路」相对现实现零增益（`wait_for` 对 `timeout <= 0` 本就不启动内层协程）——会「先启动再取消」的只有极小正余量，阈值应取时钟分辨率；验证须改为「余量为小于分辨率的正数 → 读不发起」（已吸收）；②R2-F02 验证列两处失实（连接预算在闸 60 取等仍绿、61 起才红；「删断言 → 用例红」逻辑不成立）（已吸收）。不阻断建议（补时延侧算术不变量、连接不变量的 100 取代码缺省、「不取 48」补利特尔法则、证据等级标注、R2-F10 补 `verify_server_errors_unchanged`）均已吸收。
- **主会话裁决（评审员甲建议 16、首稿为 32）**：取 16——三个约束同时成立：①单构建落在仓内部署模板的池上限（20）内；②RTT 5ms 的 20 路满载在段预算内（实测 1.58 秒）；③池 100 下 20 路满载的连接预算 56。32 把「慢 Redis 下的可见降级」换成「小池部署下的静默空分」，方向不对。
- **未采纳并说明理由：** 无（两位评审员的阻断项全部吸收）。

**首评的证伪留痕**（评审员探针实证，不落方案、防重推）：「余量 ≤ 0 的读会启动内层协程」不成立（`wait_for` 的 `timeout <= 0` 分支不启动）；「本机 / CI 会出现正余量」不成立（Linux 单调钟分辨率 1 纳秒，两路探针各 3000 次采样余量为正 0 次——失效面只在粗时钟平台）；「`AsyncMock` 的返回不是协程」不成立（三个读面的调用都返回协程，`iscoroutine` + `close()` 后无告警）；「短路与 `wait_for` 超时在口径上有可观测差异」不成立（`error_code` 同为 `UNCODED:TimeoutError`，差异只在 `__cause__`，无测试断言它）；R2-F10 的五处补充标识与两个定义形态标识均已核实存在，现有 24 个承载对确按故事表 13 行的行序排列；量化表经评审员独立复跑一致（闸 8/16/32/48 → 降级 6/0/0/0）。

**复评（两位评审员，均「合格·附最小修改清单」——首评阻断项全部闭合，各余一条修订自引入的措辞 / 构造项，已吸收）：**

- 评审员甲：R2-F04 的「余量为小于分辨率的正数」在 Linux / CI 上无法自然构造（余量取自两次 `loop.time()` 之差，间隔数十纳秒、远大于 1 纳秒分辨率——`deadline = now + resolution/2` 的余量恒为 0）→ 单测以 `monkeypatch.setattr` 把模块级 `_CLOCK_RESOLUTION` 放大到 0.05 秒并取真实正余量 0.01 秒（已吸收）。不阻断建议（部署模板解析的断言消息点名闸值与模板值、模板缺键给独立断言）已吸收；明示「改后无需再复评」。
- 评审员乙：修订稿把两组测量混写（5~12% 属纯闸模型；真实服务探针在闸 16 下高约两成）——新增的时延算术不变量若按公式判绿会留两成盲带（闸 12：公式 1.67 秒判绿、实测约 2.1 秒已超预算）→ 措辞分述两组测量，不变量乘实测放大系数 1.25（已吸收）。不阻断建议（设计要点补「并发构建数上界随池上限」、余量注记、QueuePool 引文归到资源侧、`_before` 入参收窄为 `Coroutine`）均已吸收。
- **复评的证伪留痕**（评审员探针实证，不落方案、防重推）：「余量恰等于分辨率会被 `wait_for` 提前触发」不成立（`_run_once` 的 `end_time = now + resolution` 下恰等于分辨率时不弹出；取 `<=` 多放弃一个分辨率，无害）；「两条算术不变量是字面锁的复写」不成立（时延侧同时锁闸、`max_agents` 与段预算三个方向；连接侧同时锁闸与部署模板两个方向）；部署模板受版本控制、CI 全量检出；闸 16 的三项组合实测自洽（两路 × 32 Agent 的争用 33 毫秒、许可归还用例 `peak == 16`、跨循环回归锁两侧分数皆在位）。

**二次确认（两位评审员）：** 评审员乙「**优秀**」（零阻断项）——两处修订无新的失实：时延不变量复算闸 16 → 1.56 秒判绿、闸 12 → 2.08 秒必红、闸 8 → 3.125 秒必红；并发上界复算池 20 下 N ≤ 2、池 100 下 N ≤ 42；另核实仓内两份模板的池上限不同（根 `.env.example` 与代码缺省同为 100、`deploy/redis/.env.example` 为 20），两级不变量恰好各守一份；落码口径一句（放大系数 1.25 按闸 16 标定——docstring 注明「字面锁钉住闸值，上调须重标」）已吸收。评审员甲明示「改后无需再复评」。**门禁通过，Round 2 据此落码**。
##### Round 2 落码记录

**与评审稿的差异（两处，如实登记；未经 C3 复评）：**

1. **「无 never-awaited 告警」的观测不可靠**——评审稿建议以 `warnings.catch_warnings(record=True)` + 释放协程引用 + `gc.collect()` 观测「协程被关闭」；落码后的变异实证发现「短路时不关闭协程」的变异在该观测下**存活**——告警在协程对象析构时发出、取决于 GC 时机（pytest 的异常捕获链延长了协程的生命周期，告警落进了 pytest 的外层捕获器而没有落进观测块）。改为确定性观测 `inspect.getcoroutinestate(read) == inspect.CORO_CLOSED`，该变异重做后三条用例转红。
2. **跨循环回归锁的构造辅助**——`_contended_builds` 落为带 `held` / `stall` 两个关键字参数的单一辅助（评审稿只要求 Agent 数随闸值取两倍）：持闸挂起与普通争用共用同一构造，放行后都返回评估快照，两侧都断言「分数逐值在位」。

**测试面（用例数，HEAD → 落码后）：** `test_health_dashboard_service.py` 134 → 146（策略守卫的实数类型 5 条、`_before` 短路 3 条、评估闸预算 4 条）；`test_arch_health_dashboard.py` 70 → 76（承载对参数化 24 → 29、清单形状 1 条、与故事表对账 1 条，替换原下界守卫 1 条）；CLI 单测与延迟度量单测只改断言 / 等待形态（用例数不变）；验收的 span 场景内嵌期望构造自检。

**变异实证（11 项，逐个改坏 → 对应用例转红 → 还原后逐文件 sha256 一致）：**

| 变异 | 转红用例数 | 变异 | 转红用例数 |
|------|-----------|------|-----------|
| 评估闸上限改回 8 | 2（字面锁 + 时延不变量） | 验收期望构造不按可用性过滤（真实服务） | 1（span 场景的自检） |
| 评估闸上限改为 61 / 19 / 12 | 各 1（20 路连接预算 / 单构建连接预算 / 时延不变量） | 清空「事件零接线」行的承载对 | 1（每行承载对非空） |
| 去掉 `_before` 的短路 | 1（分辨率内正余量） | 映射行标识漂移 | 1（与故事表对账） |
| 短路时不关闭协程 | 3（协程已被关闭的断言） | 预算 / P95 目标守卫去掉实数类型判定 | 4 / 1（非实数入参用例） |

**回归：** `tests/unit` + `tests/contracts` 15843 passed（Round 1 后 15825）；`tests/integration` 946 passed / 9 skipped / 0 failed；`tests/acceptance` 1403 passed；合计 18192 passed / 9 skipped / 0 failed。

**门禁：** 改动的 8 个 `.py` 文件 `ruff check --no-cache` 与 `ruff format --check` 通过；`mypy --no-incremental`（钩子口径，含测试文件）零问题；Bandit 对 `src/` 改动文件零报告；`detect-secrets-hook` 以基线核对全部改动文件零报告；异常红线与抑制注释三条自查在新增行零命中。




##### Round 3 调研取证（C1）

**视角执行情况：** 四路——两路调研员并行（回归核查与同型传播、安全与信息暴露）加主会话亲自承担的两路（取消安全与资源生命周期、数据与时区正确性，含对 Round 2 源码改动的只看 diff 盲审）。两路调研员均完整回报；主会话对每条发现独立复核：源码与文档证据逐行对照，七条量化结论以复跑探针确认（类型漂移的端到端 422、被遗弃关闭任务的异常去向、`_before` 替代形态的性质、评估闸量化网格与触发阈值、跨循环回归锁的持闸侧余量、评估快照解析的 CPU 成本、Round 1 变异脚本的条目清点）。

**主会话实测证据：**

1. **回归核查**：Round 1 的 26 项与 Round 2 的 12 项在行为面全部在位；同型扫描（`"healthy" in` 子串断言、`spec=AsyncSession` 哨兵、写死的闸值 8、`min_samples_for_target`）在 `src/` 与 `tests/` 零活引用。残留集中在口径与文档同步（见下方 Patch 的 P3 各条）。留痕不动：Task 6 循环 C 的 TDD 红绿行（:1096-1097）、开发记录（:1780）与文档审查发现表（:2019）里对当时实现的记述。
2. **`_before` 的异常口径（Round 2 自引入）**：`src/application/` 内显式 `raise` 内置异常的只剩两处——存量 `document_processing.py:60`（`RuntimeError`）与 Round 2 的 `health_dashboard_service.py:475`（`raise TimeoutError`）。应用层先例把「以内置异常做控制流」判为越权（`executive_view_service.py:172`——6-8 代码审查 R1-F1 的修复注记），超时的先例是包装成领域异常（`sandbox_security_decorator.py:265-271`）。替代形态探针：余量先扣一个时钟分辨率再钳 0 交给 `wait_for`——分辨率内正余量 / 恰为 0 / 为负三种形态均「读不发起、协程 `CORO_CLOSED`、抛 `TimeoutError`」，余量充足时读正常执行，`-W error::RuntimeWarning` 下零告警。
3. **被遗弃的关闭任务**：`connection.close()` 被外层预算遗弃后抛错——探针复现事件循环异常处理器收到「Task exception was never retrieved」（`Task.exception()` 无人取回，任务析构时报 ERROR 级带堆栈——故障期每次探测一条）。修法探针（放弃等待时挂「取回异常并留痕」的完成回调）：被遗弃且失败 → 一条只含类名的 WARNING、循环处理器零消息；正常路径的关闭异常照常上抛；被遗弃且成功 → 不留痕。
4. **类型漂移的 Agent 状态**：`name=None` / `failure_reason=123` 的条目穿过 `list_all` 的损坏跳过（只覆盖反序列化抛错）→ 响应模型在路由内校验失败 → 端到端 HTTP 422（`EXCEPTION_201`，错误体带字段路径与 `input` 原值），全部 admin 都拿不到仪表盘；`status="zombie"` 则在反序列化即抛、被正确跳过。可达性低：唯一生产写方先 `agent.validate()`，需 Redis 篡改或未来写方缺陷。
5. **评估闸量化网格**（复跑，20 路并发 × 200 Agent，缺省 2 秒段预算；替身探针）：RTT 1ms → 闸 8 / 16 / 32 / 48 均 0/20 降级（0.71 / 0.44 / 0.28 / 0.22 秒）；RTT 5ms → 6/20、0/20、0/20、0/20（2.06 / 1.46 / 0.79 / 0.59 秒）；RTT 50ms → 19/20、17/20、14/20、11/20（均约 2.02 秒）。闸 16 的降级起点：RTT 4 / 5 / 6 / 7ms 均 0/20（1.19 / 1.47 / 1.71 / 1.95 秒），8ms → 2/20（2.01 秒）——设计要点的「约 6ms」是公式保守值，实测起点在 7~8ms。RTT 50ms 一行说明闸再大也救不了慢链路上的 20 路满载（200 次 × 50ms × 20 路 ÷ 48 ≈ 4.2 秒 > 预算）。与 Round 2 的同格数字相差 1~2 个请求、0.1 秒量级（抖动）。
6. **跨循环回归锁的余量**：持闸侧走缺省 2 秒段预算、挂起时长等于争用侧耗时（用例却允许争用侧跑到 10 秒）——探针把放行延后到 2.5 秒，持闸侧两路 `agents` 段全部超时降级、`available` 断言会红（与 R2-P3-11 同型，慢 CI 上的偶红窗口）。
7. **R1 变异记录的计数**：三个脚本的条目为 26 + 5 + 1，其中三条是语法非法被拦后的重做、不计重复——共 28 个变异体；落码记录的表格把「去掉数据段预算」的单测侧与集成侧并进首格，按格数是 27（数字正确、表格不可审计）。
8. **取消安全与数据正确性的其余面（无问题）**：redis-py 5.3.1 在发送与读取被取消时先 `disconnect(nowait=True)` 再上抛（`redis/asyncio/connection.py:508-514, 577-580`），段预算取消不会把带残数据的连接还回池；四个连接管理器的 `health_check()` 都经上下文管理器或库自带断连收尾；`occurred_at` / `created_at` 均为 `DateTime(timezone=True)`，`AT TIME ZONE 'UTC'` 后截断的小时桶与仓储的 UTC 补时区一致；异常计数键按首个冒号拆码与 `collect_as_dict` 的「异常类型[:错误码]」口径一致。评估快照整包解析的 CPU 成本实测：200 个满窗（100 条）快照约 60~100 毫秒/次构建（每 Agent 约 0.4 毫秒）——有界，不立案。
9. **PG 连接面**：单次构建同时占至多 3 条 PG 连接（探测、账本聚合、事件读各 1），缺省池 `pool_size=5 + max_overflow=10` 共 15 条（`src/infrastructure/config/postgresql.py:36-38`），探测与业务流量共用同一池；池被占满超过 2 秒时受影响的不只是数据段——PostgreSQL 探测在预算内取不到连接即判 `timeout`，关键组件不健康令系统状态为 `unhealthy`（AC-9 与 DC-26 现只写「只影响时延」「翻为可见的降级」）。
10. **安全面（调研员 + 主会话复核）**：两道 admin 门在位（网关具名规则 + 路由级 `_require_admin`）；`admin` 是平台级单一特权角色（`User` / `Role` / `TokenPayload` 无租户字段）——不存在租户级管理员读全平台的越权形态；`detail` / `error_code` / 日志 / span 不带主机、凭据与异常消息；MinIO 探测不跟随重定向、不读响应体；CLI 表格只输出固定组件名与类别名；读端点不记审计与项目先例一致。

#### Round 3 已修复 Patch

- [x] [7-4-R3-P2-01][Review][Patch] **`_before` 显式抛内置 `TimeoutError`——应用层以内置异常做控制流（Round 2 自引入）** [src/application/services/health_dashboard_service.py:465-476] — R2-F04 的短路分支 `raise TimeoutError` 是 `src/application/` 内仅存的显式内置异常抛出之一；6-8 代码审查 R1-F1 已把同型写法（`raise KeyError` 控制流）判为越权，项目对超时的先例是包装成领域异常。行为无碍（异常即被 `except Exception` 转为降级载荷、不出服务），但违反「所有异常走领域异常体系」的约束口径
- [x] [7-4-R3-P2-02][Review][Patch] **类型漂移的 Agent 自由文本字段穿过「损坏跳过」，令整个仪表盘 422** [src/infrastructure/storage/redis/redis_agent_repository.py:198-201,237-248；src/interfaces/api/health_dashboard.py:294] — `_hash_to_agent` 对 `name` / `description` / `failure_reason` 不校验类型，`list_all` 的损坏判定只覆盖反序列化抛错；漂移条目以违约实体穿出，到响应模型的字符串校验处才在路由内抛错——全部 admin 拿不到仪表盘，违背 AC-3「单条损坏跳过……不因一条坏数据让整段失败」与端口契约「永不因数据源失败抛出」
- [x] [7-4-R3-P3-03][Review][Patch] **被外层预算遗弃的关闭任务若随后抛错，异常无人取回** [src/infrastructure/monitoring/component_probes.py:39-48] — `shield` 的外层结束后任务只剩登记表的强引用，`close()` 失败时 `Task.exception()` 无人调用，任务析构经循环异常处理器输出 ERROR 级「Task exception was never retrieved」带堆栈——RabbitMQ 故障期每次探测一条
- [x] [7-4-R3-P3-04][Review][Patch] **模块 docstring 仍写评估闸「跨请求合计不超过 8 路」** [src/application/services/health_dashboard_service.py:17] — 同文件常量与注释已是 16、类 docstring 已于 R2-P3-07 订正，模块 docstring 漏改
- [x] [7-4-R3-P3-05][Review][Patch] **跨循环回归锁的持闸侧仍用缺省 2 秒段预算** [tests/unit/application/services/test_health_dashboard_service.py:1566,1578-1580,1588] — 持闸一侧的挂起时长等于争用侧耗时，用例却允许争用侧跑到 10 秒；极端慢 CI 上持闸侧先超时降级、`available` 断言假红（R2-P3-11 同型）
- [x] [7-4-R3-P3-06][Review][Patch] **接线清单两行弱于故事表（续清 R2-F10）** [tests/unit/architecture/test_arch_health_dashboard.py:120-121,170-173,197] — 注释称「只有子串可用的两处（路径字面量与 Prometheus 指标名）」，实际三处：「span 键注册」行仍挂子串 `HEALTH_DASHBOARD`，而该行点名的字面值锁定用例 `def test_health_dashboard_span_names_literal` 就在同文件；「评估快照只读通道」行只挂服务单测，故事表该行点名的契约内省锚与验收步骤 `verify_evaluated_agent_scores` 都不在映射里
- [x] [7-4-R3-P3-07][Review][Patch] **验收步骤标题仍按「响应体的非空指标」措辞** [tests/acceptance/test_acceptance_health_dashboard.feature:171；tests/acceptance/test_acceptance_health_dashboard.py:1473；本故事场景表第 18 行] — 降级段的空态零值非 null 却不写入；R2-F01 只订正了步骤 docstring，步骤名与场景表仍过度声称
- [x] [7-4-R3-P3-08][Review][Patch] **用例名沿用已删除的策略旋钮名** [tests/unit/application/ports/test_health_dashboard.py:225] — `test_min_samples_for_target_is_twenty` 断言的是常量 `MIN_SAMPLES_FOR_TARGET`，旋钮 `DashboardPolicy.min_samples_for_target` 已于 Round 1 删除
- [x] [7-4-R3-P3-09][Review][Patch] **「关闭仍作为后台任务跑完」缺「常驻进程」限定** [本故事 AC-2 验证项；tests/unit/infrastructure/monitoring/test_component_probes.py:181] — R2-P3-08 只给 `_close_shielded` 的 docstring 补了限定，同口径的两处没同步
- [x] [7-4-R3-P3-10][Review][Patch] **`failure_reason` 是响应里唯一无内容约束的自由文本，写方契约缺位** [src/domain/entities/agent.py:129-136；本故事 OD-18] — 同一响应里 `detail` 只写类别名、`error_code` 只写码或类名，而 `failure_reason` 原样进 HTTP 与 CLI `monitor --format json`；写方若接入时传 `str(exc)`，原始异常消息（DSN 主机、上游地址、用户内容）可直达响应。现状为潜在面——`Agent.fail()` 在 `src/` 零调用（OD-18 已披露）
- [x] [7-4-R3-P3-11][Review][Patch] **设计要点「`gather` 结果扫描」条目被 Round 2 并进上一条** [本故事设计要点] — R2 改写「评估快照读取有界并发」时删了条目间的换行，两个要点连成一行
- [x] [7-4-R3-P3-12][Review][Patch] **设计要点同一条仍写段预算的旧机制** [本故事设计要点「数据段读取的时间预算」] — 「预算耗尽后 `wait_for(…, 0)` 立即超时且读不发起」与同条尾句的「以时钟分辨率为短路阈值……协程显式关闭」自相矛盾
- [x] [7-4-R3-P3-13][Review][Patch] **聚合策略段的守卫口径没随 R2-F06 同步** [本故事 SDD 规范「聚合策略」段] — 仍写「三个预算/阈值字段为正的有限数」，缺 Round 2 补的实数类型判定
- [x] [7-4-R3-P3-14][Review][Patch] **台账 `7-4-OD-10` 没补数据段预算** [_bmad-output/implementation-artifacts/deferred-work.md] — 故事的 OD-10 行与 AC 一致性校验表已于 Round 1 补「数据段读取预算 2 秒（DC-26）」，台账的描述列与「已落档」括注都漏了
- [x] [7-4-R3-P3-15][Review][Patch] **设计要点量化表只落 5 格，且触发阈值未注实测** [本故事设计要点「评估快照读取有界并发」] — R2-F02 方案列的是闸 8 / 16 / 32 / 48 × RTT 1 / 5 / 50ms 共 12 格；「RTT 超过约 6ms 开始降级」是公式保守值，实测起点在 7~8ms
- [x] [7-4-R3-P3-16][Review][Patch] **PG 池饱和的后果表述不完整，单次构建的 PG 连接占用未标定** [本故事 AC-9、DC-26、设计要点「数据段读取的时间预算」] — AC-9 称「并发下短连接的排队只影响时延，不致失败」（以毫秒级短查询为前提，未写）；DC-26 称「PG 池被占满超过 2 秒时仪表盘翻为可见的降级」——探测自身也取不到连接，关键组件判 `timeout` 令系统状态为 `unhealthy`；Round 2 只标定了 Redis 侧的连接预算
- [x] [7-4-R3-P3-17][Review][Patch] **文档与记录精度四处** [docs/architecture/interface-design.md §16.4；docs/api/openapi.yaml 与 src/interfaces/api/health_dashboard.py:52；本故事 R1-F25 方案与 Round 1 变异表] — 「Redis 枚举（至多 200 条）」把展示截断当成枚举上限（扫描上限 1000）；组件段的 `error_code` 套用「如数据段读取超时」模板而该段恒不降级；R1-F25 称「响应模型 8 处」实为 6 处（5 处统一说明 + events 段另述）；Round 1 变异表首格并进两个变异体（共 28 个变异体、27 格），表格不可审计

#### Round 3 已推迟 Defer

（无新增留项——本轮发现全部在本 Story 内收口；`7-4-DF3`~`DF5` 维持原登记。）

##### Round 3 修复方案（C2）

**编号规则：** `R3-F<序号>` 对应上方 Patch 条目。每项列：方案 → 对标依据 → 验证。本节为吸收两位评审员意见后的**修订稿**（首评意见与吸收情况见下方「Round 3 方案评审记录」）。

1. **R3-F01（P2）`_before` 不显式抛内置异常。** 方案：余量先扣一个时钟分辨率再钳 0，交给 `asyncio.wait_for`——`timeout <= 0` 分支不启动内层协程（任务首步即被取消、协程以 `CORO_CLOSED` 结束）并抛 `TimeoutError`；异常由 asyncio 发出，口径与预算内超时同为 `UNCODED:TimeoutError`（不改契约）。放弃的预算至多一个分辨率，与 Round 2 的「余量不超过一个分辨率即视为耗尽」同义。对标：项目先例——`executive_view_service.py:172`（6-8 代码审查 R1-F1 把 `raise KeyError` 控制流判为内置异常越权）、`sandbox_security_decorator.py:265-271`（asyncio 超时包装为领域异常）；CPython 3.11 `asyncio/tasks.py::wait_for` 的 `timeout <= 0` 分支。验证：既有三条用例（分辨率内正余量 / 余量恰为 0 / 余量为负）不改断言仍绿——`pytest.raises(TimeoutError)`、读不发起、`inspect.getcoroutinestate(read) == CORO_CLOSED`（docstring 与断言消息里「显式关闭」的措辞随实现改写）；探针四形态见证据 2。变异——余量不扣分辨率（Round 1 形态 `max(0.0, deadline − now)`）→ 分辨率用例红（读被发起）。另证伪：`async with asyncio.timeout(0)` 不等价——上下文管理器的超时回调要到下一轮循环才触发，不挂起的读会先执行完并返回结果（探针：读被发起、返回值非超时）。 **Round 4 勘误（2026-12-11）**：「放弃的预算至多一个分辨率」不成立——减一个分辨率的写法在粗时钟平台把「先启动再取消」的窗口由 (RES, RES+δ) 扩成 (RES, 2×RES)；已于 Round 4 改为阈值钳 0（见 R4-F02）。
2. **R3-F02（P2）`list_all` 的损坏判定补自由文本字段的类型守卫。** 方案：枚举循环里的「反序列化 + 追加」抽成 `_decode_agent_state(key, raw)`——反序列化抛错，或 `name` / `description` / `failure_reason` 任一非 `str`，即按损坏跳过并记 WARNING（沿用「只含键与异常类名」的日志口径，类型漂移记 `TypeError`）；不占 `limit` 名额。守卫放在仓储的重建边界而不放响应层或 DTO：响应层校验是现状（整个响应 422），DTO 守卫会让 `agents` 段整体降级（一条坏数据令整段失败）。对标：「parse, don't validate」（King 2020——在数据进入系统的边界一次校验并重建为可信类型，下游得以信任实体声明的类型）；本故事 AC-3「单条损坏跳过……不因一条坏数据让整段失败」与端口契约「永不因数据源失败抛出」。验证：单测先红——参数化 `name=None` / `description=123` / `failure_reason=None`：该条跳过、恰一条含键与 `TypeError` 的 WARNING、不含原始值、同批有效条目照常返回、`limit` 不占名额；既有「JSON 不可解析」用例不变。变异——去掉类型判定 → 新用例红。 **Round 4 勘误（2026-12-11）**：守卫漏了时间戳的时区——无时区的 `updated_at` / `created_at` 条目仍穿出并令 `agents` 整段降级；已于 Round 4 补齐（见 R4-F01）。
3. **R3-F03（P3）被遗弃的关闭任务取回异常。** 方案：`_close_shielded` 的 `await asyncio.shield(task)` 包一层 `except asyncio.CancelledError`——挂上「取回异常并留痕」的完成回调后原样重抛；回调对未取消且失败的任务记一条只含类名的 WARNING 并以 `task.exception()` 取回异常。只在放弃等待的路径挂回调：正常路径的关闭异常仍由调用方处理（探测映射为 `unhealthy` + 类名），不重复留痕。对标：Python 文档对 `asyncio` 任务的「事件循环只持任务的弱引用」与 `Task.exception()`（调用即标记异常已取回）；未取回的异常在任务对象析构时经事件循环异常处理器输出「Task exception was never retrieved」（探针复现——消息与堆栈由缺省处理器以 ERROR 级落日志）。验证：单测先红——`close()` 挂起直到放行、放行后抛错的连接替身 + 外层 0.02 秒预算：`probe()` 以 `TimeoutError` 返回后放行 → 恰一条含 `RuntimeError` 类名的 WARNING、循环异常处理器零消息（以 WARNING 的有无判定，不依赖 GC）；既有「关闭完成标志为真」用例不变。变异——去掉回调 → 新用例红。
4. **R3-F04（P3）模块 docstring 订正**为「跨请求合计不超过 `_EVALUATION_LOAD_CONCURRENCY`（16）路」。验证：`inspect.getdoc` 探针与人工核对。
5. **R3-F05（P3）跨循环回归锁的持闸侧显式放大段预算**：`_contended_builds` 增 `policy` 关键字参数并透传，持闸一侧传 `DashboardPolicy(section_timeout_seconds=30.0)`（与 `join(timeout=10.0)` 同量级）。验证：探针实证（放行延后 2.5 秒——修复前持闸侧 2/2 降级、修复后 0/2）；既有断言不改。
6. **R3-F06（P3）接线清单两行收尾**：「span 键注册」行的子串 `HEALTH_DASHBOARD` 换成定义形态 `def test_health_dashboard_span_names_literal`（故事表该行点名「新增常量的字面值锁定」）；「评估快照只读通道」行按故事表补 `(_CONTRACT, "def test_resolved_service_holds_the_registered_port")` 与 `(_ACCEPTANCE, "def verify_evaluated_agent_scores")`，服务单测保留；承载对 29 → 31，注释「只有子串可用的两处」随之成立。验证：新增承载对与换上的定义形态标识由参数化在位性断言解析——标识不在所指文件即红；承载对集合的完备性**没有可执行断言**（删去一个承载对只是少一组参数，参数化用例照样绿）——判别面由评审与「与故事表逐行对账」承担，如实标注、不虚设变异。
7. **R3-F07（P3）验收步骤标题口径**：「根片段属性与响应体中可用段的指标逐值一致而对空指标与不可用段不写入」——`.feature` 步骤、`@then` 装饰器与故事场景表第 18 行三处同步。验证：验收场景「仪表盘指标经 OpenTelemetry Trace 输出」实跑通过（步骤绑定对账用例核对 `.feature` 与步骤函数一一对应）。
8. **R3-F08（P3）用例改名** `test_sample_threshold_constant_is_twenty`（断言对象是常量 `MIN_SAMPLES_FOR_TARGET`）。验证：实跑通过。
9. **R3-F09（P3）「关闭仍作为后台任务跑完」补「（常驻进程）」限定**：故事 AC-2 验证项与探针单测的类 docstring（与 R2-P3-08 同口径）。验证：人工核对。
10. **R3-F10（P3）`failure_reason` 写方契约**：`Agent.fail()` 的 `reason` 参数说明补「只写稳定类别名或脱敏后的摘要——该字段经健康度仪表盘（REST / CLI）原样输出，不写原始异常文本」；故事 OD-18 的补偿控制补同一句。验证：人工核对（无测试面——写方零调用）。
11. **R3-F11（P3）** 设计要点恢复「`gather` 结果扫描」为独立条目。
12. **R3-F12（P3）** 设计要点同条的机制措辞随 R3-F01：「余量先扣一个时钟分辨率再钳 0 交给 `wait_for`——不发起读并抛 `TimeoutError`」。
13. **R3-F13（P3）** 聚合策略段守卫口径补实数类型（R2-F06 的联动漏项）。
14. **R3-F14（P3）** 台账 `7-4-OD-10` 的描述列与「已落档」括注各补「数据段读取预算 2 秒（DC-26）」。
15. **R3-F15（P3）** 设计要点量化表补全为 R2-F02 列出的 12 格，并补闸 16 的实测降级起点（RTT 7~8ms；公式保守值约 6ms）与 RTT 50ms 一行的读法（闸再大也超预算——200 次 × 50ms × 20 路 ÷ 48 ≈ 4.2 秒）。证据等级标注沿用（替身探针·乐观下界）。
16. **R3-F16（P3）PG 池饱和的口径补全。** 方案：AC-9 第三条 And 补前提与占用——「单次构建同时占至多 3 条 PG 连接（探测、账本聚合、事件读各 1）；『只排队不失败』以毫秒级短查询为前提，单条慢到约 0.5 秒以上时 20 路并发下后到构建开始在预算内取不到连接（估算：20 × 3 × 0.5 ÷ 15 = 2 秒）」；DC-26 与设计要点的「PG 池被占满超过 2 秒时仪表盘翻为可见的降级」订正为「`tokens` / `events` 两段降级，且 PostgreSQL 探测在预算内取不到连接——关键组件判 `timeout`、系统状态 `unhealthy`」，并注明探测度量的是「本进程能否在预算内取到连接并完成 `SELECT 1`」（实例级信号）：池饱和与服务器不可达同为 `timeout`、不可区分。不为本项改代码：探测走独立小连接池可把两种形态分开，但要改 `ConnectionManager.health_check()` 的既有端口语义并另管一个池——与「池饱和度指标」同归可观测性专项，在 OD-24 的补偿控制里登记这一句。对标：SQLAlchemy `QueuePool`「the total number of simultaneous connections the pool will allow is pool_size + max_overflow」；Spring Boot `DataSourceHealthIndicator` 同样经应用连接池取连接（池耗尽报 DOWN）——实例级信号是通行形态，口径如实标注即可。验证：人工核对（文档项）。 **Round 4 勘误（2026-12-11）**：台账侧只登记了「不可区分」、漏了分离手段；已于 Round 4 补齐（见 R4-F09）。
17. **R3-F17（P3）文档与记录精度四处**：`interface-design.md` §16.4 的「Redis 枚举（至多 200 条）」→「Redis 枚举（扫描上限 1000，展示至多 200 条）」；`openapi.yaml` 与 `ComponentsSectionResponse.error_code` 的描述改为「恒为 null（探测失败已转化为条目结果，本段不降级）」（契约对账要求两处一致）；R1-F25 方案加勘误注记（「响应模型 8 处」实为 6 处）；Round 1 变异表加注（首格含单测侧与集成侧两个变异体——共 28 个变异体、27 格）。验证：API 契约测试与架构测试实跑通过。

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 本故事 AC-2 验证项、AC-3 正文与验证标准（「损坏」含自由文本字段类型漂移）、`AgentRepository.list_all` 方法契约（同上）、AC-9、DC-26、聚合策略段、设计要点（评估快照读取有界并发、数据段读取的时间预算两条）、OD-18 与 OD-24 的补偿控制、场景表第 18 行、Task 6 循环 C 的变异清单补「审查修订，Round 3」行、R1-F25 与 R2-F04 的勘误注记、Round 1 变异表注记、File List（Round 3 修订的文件）；`docs/architecture/interface-design.md` §16.4（枚举上限一处）；`docs/api/openapi.yaml`（组件段 `error_code` 一处）；`_bmad-output/implementation-artifacts/deferred-work.md`（`7-4-OD-10` 两处、`7-4-OD-24` 补偿控制一句）。

##### Round 3 方案评审记录（C3）

**评审执行情况（如实登记）：** 两位独立评审员（Round 2 的甲、乙）续评时都被账户的 5 小时使用上限中止（HTTP 429，配额 17:31 重置）——子 Agent 在限流窗口内起不来。本轮首评与复评由**主会话以两个视角亲自完成**（甲：方案正确性与组合交互；乙：业界对标与可验证性），每条判断以行号原文或探针为据；**独立评审员的复评列入 Round 4 的 C1 必做项（限流补做）**，其结论若否定本轮任一裁定，在 Round 4 内修正。

**首评（主会话双视角，「合格·附最小修改清单」——三项，全部吸收）：**

- 甲（正确性与组合交互）：①R3-F01 的替代写法须经证伪排除——`async with asyncio.timeout(0)` 看似等价，探针实证不等价（上下文管理器的超时回调要到下一轮循环才触发，不挂起的读先执行完并返回结果）；`wait_for(…, 0)` 才有「不启动内层协程」的显式分支 → 写入 R3-F01 的验证（已吸收）。②R3-F02 的守卫范围取实体声明的三个自由文本字段（`name` / `description` / `failure_reason`），不扩到 `domain_knowledge` / `responsibilities`（不进响应面；全部字段校验属 `Agent.validate()` 的既有职责面，不在本轮扩）——范围裁定记入方案（已吸收）。③联动点漏列四处：AC-3 正文与验证标准、`AgentRepository.list_all` 方法契约里对「损坏」的定义、Task 6 循环 C 的变异清单、`_before` 相关单测 docstring 的「显式关闭」措辞 → 并入同步清单（已吸收）。
- 乙（业界对标与可验证性）：①R3-F06 的变异声明不成立——「删去新增承载对 → 参数化用例红」是错的：删去一个承载对只是少一组参数，参数化用例照样绿；承载对集合的完备性没有可执行断言 → 改为如实标注判别面（已吸收）。②R3-F03 的对标位点措辞不精确——3.11 的 `Task` 由 C 实现，「`asyncio/tasks.py::_log_traceback`」指不到报告点；改为以探针复现的消息与循环异常处理器为据（已吸收）。③R2-F04 的方案文本须加勘误注记（短路形态于本轮改回余量钳 0）→ 并入同步清单（已吸收）。

**首评的证伪留痕**（探针实证，不落方案、防后续轮重推）：`async with asyncio.timeout(0)` 下不挂起的读被发起并返回结果（`started=1`），`wait_for(…, 0)` 下读不发起并抛 `TimeoutError`；「删去一个承载对会让参数化用例转红」不成立；「Round 1 变异 28 项」数字无误（三个脚本 26 + 5 + 1 条、其中 3 条为重做——共 28 个变异体，表格首格并进两个）。

**复评（主会话双视角，逐条复核修订稿）：** 十七项的方案、对标与验证逐条对照源码与探针——R3-F01 四形态与既有三条用例的断言兼容（仅「显式关闭」措辞需随实现改写）；R3-F02 不触 `get` / `find` 既有读面、`limit` 与日志口径不变；R3-F03 的回调在任务被取消（CLI 一次性进程收尾）时直接返回、正常路径不重复留痕；R3-F05 只放大持闸一侧的预算、不改争用语义；R3-F06 两个新增承载对与定义形态标识经核对真实存在且断言内容与故事表该行相符；R3-F15 的 12 格与触发阈值经复跑一致、公式复算自洽（200 × 5ms × 20 ÷ 16 × 1.25 = 1.56 秒；阈值 2 秒 × 16 ÷ (200 × 20 × 1.25) = 6.4ms）；R3-F16 的估算算术成立（20 × 3 × 0.5 ÷ 15 = 2 秒）。修订稿零阻断项。

**门禁结论：** 修订稿「**优秀**」（零阻断项）——**系主会话双视角自评**，独立评审员的复评待限流窗口恢复后于 Round 4 的 C1 补做。Round 3 据此落码。

##### Round 3 落码记录

**与评审稿的差异：** 无——十七项按修订稿落码（评审稿预告的「`_before` 相关 docstring 与断言消息里『显式关闭』的措辞随实现改写」已随 R3-F01 落地）。

**测试面（用例数，HEAD → 落码后）：** `test_redis_agent_repository.py` 42 → 45（类型漂移三形态：`name=None` / `description=123` / `failure_reason=None`）；`test_component_probes.py` 31 → 32（被遗弃关闭任务的失败留痕与异常取回）；`test_arch_health_dashboard.py` 76 → 78（承载对 29 → 31）；服务单测 146 不变（`_contended_builds` 增 `policy` 透传、三处「显式关闭」措辞随实现改写）；端口单测 87 不变（只改名）；验收的步骤名三处同步（`.feature` / `@then` / 场景表第 18 行）。

**变异实证（4 项，逐个改坏 → 对应用例转红 → 还原后逐文件 sha256 一致）：**

| 变异 | 转红用例数 |
|------|-----------|
| `_before` 余量不扣时钟分辨率 | 1（分辨率内正余量用例——读被发起） |
| `list_all` 去掉自由文本字段的类型判定 | 3（类型漂移三形态） |
| `_close_shielded` 去掉放弃等待路径的完成回调 | 1（被遗弃关闭任务的失败留痕） |
| 新增承载对的标识指向不存在的名字 | 1（参数化在位性用例） |

另以探针实证跨循环回归锁持闸侧预算修复的前后对照：放行延后 2.5 秒——修复前形态（缺省 2 秒段预算）持闸侧 0/2 可用、修复后形态（显式 30 秒段预算）2/2 可用。如实标注：接线清单承载对集合的完备性没有可执行断言（删去一个承载对只是少一组参数，见 R3-F06）。

**回归：** `tests/unit` + `tests/contracts` 15849 passed（Round 2 后 15843）；`tests/integration` 946 passed / 9 skipped / 0 failed；`tests/acceptance` 1403 passed（含步骤名订正后的「仪表盘指标经 OpenTelemetry Trace 输出」场景）；合计 18198 passed / 9 skipped / 0 failed。

**门禁：** 改动的 11 个 `.py` 文件 `ruff check --no-cache` 与 `ruff format --check` 通过；`mypy --no-incremental`（钩子口径，含测试文件）零问题；Bandit 对 `src/` 改动文件零报告；`detect-secrets-hook` 以基线核对全部改动文件零报告；异常红线与抑制注释自查在新增行的唯一命中是单测替身里模拟失败的 `raise RuntimeError`（测试侧失败形态——红线口径限 `src/`）。

**评审执行的事后说明：** 本轮 C3 由主会话双视角自评放行（独立评审员被账户使用上限中止）。Round 4 的 C1 须补做两件事——①对 Round 3 十七项做独立的回归核查（「声明已修、实际未修」视角）；②对 Round 3 的三项裁定（R3-F01 不改 `UNCODED:TimeoutError` 口径、R3-F02 守卫范围取三个自由文本字段、R3-F16 只补口径不改探测的连接池策略）做独立复评，结论若否定则在 Round 4 内修正。
##### Round 4 调研取证（C1）

**视角执行情况：** 三路——两路调研员并行（独立复评与回归核查——补做 Round 3 因账户限流缺失的独立评审；可运维性与配置装配——「值班运维 + 新接手维护者」视角）加主会话亲自承担的 AC 逐项审计（AC-1~AC-12 对照代码与验收场景）。两路调研员均完整回报；主会话对每条发现独立复核，八条以复跑探针或实测确认（`_before` 三形态在模拟粗时钟下的行为对照、无时区时间戳穿过守卫、`monitor --format table` 实跑、真实 MinIO 对双斜杠健康检查路径的响应码、`archived` 的产生语义、部署模板的消费面、`server_errors` 的记录路径、AC 对照）。

**独立复评的结论（补做 Round 3 的 C3）：** 「有保留成立」——Round 3 十七项的代码与文档改动逐条打开核对，全部落地，无「声明已修、实际未修」；三项裁定（R3-F01 / R3-F02 / R3-F16）全部维持。自评门禁漏判两处（均 P3，本轮修）：R3-F02 留了同型缺口（无时区时间戳仍令 `agents` 整段降级）、R3-F01 的「减一个分辨率」写法在粗时钟平台把「先启动再取消」的窗口从 (RES, RES+δ) 扩成 (RES, 2×RES)。Round 2 的 12 项在 Round 3 改动后在位。

**主会话实测证据：**

1. **`_before` 三形态对照**（模拟 15.6ms 分辨率，每档 200 次采样）：现形态 `max(0, 余量 − RES)`——余量 ≤ 1.0×RES 读不发起，1.2 / 1.5 / 1.9×RES 读 200/200 被发起并在约 0.01 毫秒后被取消，2.5×RES 读只跑到 24 毫秒（余量 39 毫秒）；阈值钳 0 形态——≤ 1.0×RES 不发起，≥ 1.2×RES 读跑满余量；Round 1 旧形态（无阈值）——0.5×RES / 1.0×RES 即被发起后取消。Linux 与 CI 的分辨率是 1 纳秒，三形态等价——失效面只在粗时钟平台。
2. **无时区时间戳**：`updated_at="2026-12-10T09:30:00"` 被仓储放行；与正常条目混排 → `agents.available=False`、`UNCODED:TypeError`、条目 0（排序键 naive / aware 不可比）；只有它一条时 `AgentHealth` 的带时区守卫抛 242——同样整段降级。
3. **`monitor --format table` 实跑**（本机开发栈）：`status=degraded` 而 `degraded_sections` 与 `unhealthy_components` 两行只剩键名（表格格式化器剪掉空串值的分隔符，形似截断）、六组件健康、`outbox_oldest_pending_age_seconds=30045.9`——降级原因是「最老待发布年龄超过 300 秒」，阈值既不在输出里、也不在响应契约的字段说明里；「存在 failed Agent → degraded」规则的输入 `failed_count` 同样不在摘要里。
4. **`server_errors` 的口径**：统一异常处理器对非领域异常记 `code=None` → 服务归入 `UNCODED`、不计入 `server_errors`；响应字段说明却写「5xx 口径——判读以此为准」（AC-12 正文写明了限制，契约没写）。
5. **`archived` 的语义**（首评订正——初稿写「归档行按保留窗口清理」不成立）：归档由两条路径自动产生——轮询器的重试预算耗尽（`outbox_processor` 的 `retries exhausted`）与 `get_unpublished` 对 `retry_count >= max_retries` 行的分流（反序列化失败的毒行走这条）；归档后不 `requeue` 不再发布，而 `cleanup_old_published_records`（即 OD-17）与 `requeue` 在 `src/` 内零调用、清理缺省不含归档行——归档行只增不减、没有产品内出口。仪表盘推导不看 `archived`（DC-16）；死信写侧未接线（OD-6）。
6. **部署模板的生效面**：`deploy/redis/.env.example` 的 `REDIS_MAX_CONNECTIONS=20` 未被任何 compose 引用；k8s 基座 ConfigMap 的 `DB_HOST / DB_PORT / DB_NAME` 三键全仓无消费方且 Deployment 未引用该 ConfigMap（清单为占位）。
7. **MinIO endpoint 尾斜杠**：探测会拼出 `http://host:port//minio/health/cluster`、真实 MinIO 对它返回 400（实测）；但端口经 `int()` 解析、endpoint 在配置面不可能带尾斜杠——**撤销不立案**。
8. **AC 逐项审计**：AC-1~AC-12 与代码、验收场景对账——发现一处联动漏项（R3-F03 的行为与单测已落、AC-2 验证标准没补对应条目），其余一致。撤销不立案的另有三条：`--yes` 帮助里的 `--cost-budget`（7-1 共享注解的存量形态）、README 以 `system health` 作安装后检查（示例可运行，实跑退出 0）、空串 `name` 与对象形态的 `responsibilities`（穿出后无响应面后果）。

#### Round 4 需决策 Decision Needed

- [x] **D1 `archived` 事件是否参与降级推导（DC-16 口径复核）** — 现行口径（DC-16）：只看 `pending` 的年龄与 `dead_letters_pending`；`failed` 是瞬态、`archived` 是重试耗尽的终态——展示计数但不设降级规则（理由：纳入会让状态长期停在 degraded）。可运维性调研建议改判：`archived` 是「未送达且不会自动重试」的事件，与 `dead_letters_pending > 0 → degraded` 同类；死信写侧未接线（OD-6）使现行规则对「事件永久未送达」恒不降级。**但不能裸改**：归档行只增不减且没有产品内出口（证据 5）——现状下一条毒行就会把系统钉在 degraded。**代理意见（经独立评审订正）：B 是目标口径，须与处置出口同批落地**（OD-17 的清理宿主对 `archived` 生效，或 `requeue` 重放入口接线）；此前维持 A。**本轮不改代码**（推翻既有决策记录须用户裁定）。选项：A 维持 DC-16（响应字段说明如实标注「`failed` / `archived` 展示计数但不设降级规则」——随本轮文档项 R4-F07 落地）；B `archived > 0 → degraded`（规则表、单测、响应说明与 DC-16 一并修订，并与处置出口同批）。对标：AWS SQS 开发指南把「死信队列非空」作为 CloudWatch 告警的推荐口径（Creating alarms for dead-letter queues）；Apache Camel 的 Dead Letter Channel 文档写明「全部重投失败才移入死信队列、耗尽缺省记 ERROR 级日志、人工移回输入队列才能重放」——重试耗尽的事件是需人工处置的终态，但处置出口是告警能落地的前提。未裁定时按 A 执行并登记台账 `7-4-DF6`。 **用户裁定（2026-12-12）：维持**——DC-16 口径不变（`archived` 展示计数、不设降级规则），台账 `7-4-DF6` 关闭；处置出口（OD-17 清理宿主 / 重放入口）立项时如需重提，按届时口径另议

#### Round 4 已修复 Patch

- [x] [7-4-R4-P2-01][Review][Patch] **无时区时间戳穿过损坏判定，令 `agents` 整段降级（R3-F02 同型缺口）** [src/infrastructure/storage/redis/redis_agent_repository.py:223] — Round 3 的类型漂移守卫只看三个自由文本字段；`updated_at` 无时区的条目被放行，与正常条目混排时排序键不可比（`UNCODED:TypeError`）、单条时 `AgentHealth` 的带时区守卫抛 242——两条路径都令整段降级，与 AC-3「不因一条坏数据让整段失败」相悖
- [x] [7-4-R4-P3-02][Review][Patch] **`_before` 的「减一个分辨率」写法在粗时钟平台重开「先启动再取消」窗口** [src/application/services/health_dashboard_service.py:472-476] — 事件循环的定时器可提前至多一个分辨率触发：相减后落在 (0, RES) 的正超时仍会抢在读任务首步前触发，窗口由 R2 形态的 (RES, RES+δ) 扩成 (RES, 2×RES)、放弃的预算上限成了两个分辨率；docstring 与 R3-F01 的「至多放弃一个分辨率」不成立（Linux / CI 不可达）
- [x] [7-4-R4-P3-03][Review][Patch] **评估读取三处的返回注解是 `Any`** [src/application/services/health_dashboard_service.py:601,617,624] — 实际形态是 `EvaluationCheckpoint | None`；`Any` 让分数字段的属性访问脱离类型检查
- [x] [7-4-R4-P3-04][Review][Patch] **端口 docstring 没跟上「损坏」的定义** [src/domain/ports/agent_repository.py:89] — 同一契约的故事文本与仓储 docstring 已于 Round 3 补「含类型漂移」，端口 Protocol 的方法 docstring 仍只写「单条损坏跳过」
- [x] [7-4-R4-P3-05][Review][Patch] **仓储与单测的 docstring 过度概括** [src/infrastructure/storage/redis/redis_agent_repository.py:209；tests/unit/infrastructure/storage/redis/test_redis_agent_repository.py:593] — 「漂移条目……到响应模型的字符串校验处才令整个仪表盘 422」只对 `name` 成立：`description` 不进响应、`failure_reason=None` 被服务归一成空串
- [x] [7-4-R4-P3-06][Review][Patch·审查新增·已追认] **CLI `monitor` 摘要给不出降级原因，空值行形似截断** [src/interfaces/cli/controllers/system_controller.py:104-120；src/interfaces/cli/commands/system_commands.py:59] — 实跑 `status=degraded` 而摘要无从判读：「存在 failed Agent → degraded」的输入 `failed_count` 不在摘要里，最老待发布年龄的降级阈值（300 秒）不在输出与字段说明里；`degraded_sections` / `unhealthy_components` 的空串占位被表格格式化器剪成只剩键名；`--help` 未注明退出码恒 0 与「进程本地段在独立进程恒为空」
- [x] [7-4-R4-P3-07][Review][Patch] **响应契约的字段说明四处失实或缺提示** [src/interfaces/api/health_dashboard.py；docs/api/openapi.yaml 同名字段] — ①`exceptions.server_errors` 称「5xx 口径——判读以此为准」，而未编码的未预期 500 不计入；②降级段（`tokens.today` / `month` / `trend`、`cache.*`）的空态零值在契约里没有「占位、不是观测量」的提示（只有 `by_model` 写了）——只读契约的抓取方在 PG 断链期间会把成本画成归零；③评估四分数写「无评估记录时为 null」，漏「评估快照读取失败或损坏」这一成因；④`oldest_pending_age_seconds` 没写降级阈值
- [x] [7-4-R4-P3-08][Review][Patch] **R3-F03 的联动漏项：AC-2 验证标准与设计要点没补** [本故事 AC-2 验证标准；设计要点「RabbitMQ 探测的连接关闭加屏蔽并显式保活」] — 被遗弃关闭任务的失败留痕已有行为与单测，验收标准的清单里没有对应条目；设计要点该条仍只写到「登记强引用 + shield」
- [x] [7-4-R4-P3-09][Review][Patch] **OD-24 只落了一半（R3-F16 部分未修）** [_bmad-output/implementation-artifacts/deferred-work.md；本故事 OD-24] — 登记了「池饱和与不可达不可区分」，缺方案点明的分离手段（探测走独立小连接池——归可观测性专项）
- [x] [7-4-R4-P3-10][Review][Patch] **场景推演留痕第 18 行的旧口径无勘误** [本故事「场景推演留痕」表第 18 行] — 「属性键集等于响应非空指标集」已被 Round 1 / Round 2 订正为「不可用段整体不写入、null 指标不写入」，留痕行没有任何标注
- [x] [7-4-R4-P3-11][Review][Patch] **闸标定所锚的「部署模板池」没写生效面** [本故事设计要点「评估快照读取有界并发」；src/application/services/health_dashboard_service.py:86-89] — `deploy/redis/.env.example` 的池上限 20 当前未被任何 compose 引用：不变量锚的是仓内文档化的最保守池口径，应用的实际池上限以运行环境为准——此前的表述读作「部署就是 20」
- [x] [7-4-R4-P3-12][Review][Patch] **Round 3 变异行跨 Task 集中登记而无说明** [本故事 Task 6 循环 C 的变异清单] — 该行混列了 Task 4（关闭任务回调）与 Task 5（`list_all`）的变异

#### Round 4 已推迟 Defer

- [x] [7-4-DF6][Review][Defer·已裁定关闭] **`archived` 事件不参与降级推导（DC-16 口径复核）** — 见上方「需决策 D1」；未裁定时按现行口径（选项 A）执行，响应字段说明如实标注。 **2026-12-12 用户裁定维持现行口径——本条关闭**
- [x] [7-4-R4-N1][Review][Defer·并入既有条目] **连接管理器吞根因不留日志——探测失败无根因可查** [src/infrastructure/storage/postgresql/postgresql_manager.py:119-125；qdrant_manager.py:69-74；neo4j_manager.py:71-77] — 三个管理器的 `health_check()` 是 `except Exception: return False` 且零日志（只有 Redis 记 ERROR）：凭据错、库不存在、DNS 失败、本进程池满同为 `check_failed`，日志只有聚合服务的一条 WARNING。存量管理器面（非本 Story 引入）；并入 `7-4-OD-24` 的台账注记（与「探测走独立小连接池」的分离手段同条），随可观测性专项处理
- [x] [7-4-R4-N2][Review][Defer·并入既有条目] **月窗口聚合的访问路径随当月明细行数线性增长** [src/infrastructure/storage/postgresql/repository/token_usage_ledger_repository.py:117-139] — `occurred_at` 单列索引范围扫描后逐行回表、三列分组，无覆盖索引 / 预聚合 / 保留策略（「保留全部逐次记录」是 AC-4 的既定口径、逐次明细是立项裁定）；行数逼近段预算时 `tokens` 段降级。同表同查询、同触发条件——回写 `7-4-OD-15`（归宿 Epic 11 成本专项、承接 Story 11.3），不新立
- [x] [7-4-R4-N3][Review][Defer·并入既有条目] **k8s 清单占位：ConfigMap 的 `DB_*` 三键无消费方、仪表盘所需配置键未列** [deploy/kubernetes/apps/sisys/base/configmap.yaml:13-17；deployment.yaml] — 代码读 `POSTGRES_*`，`DB_HOST / DB_PORT / DB_NAME` 全仓零消费；Deployment 未引用该 ConfigMap。清单占位是 `7-3-OD-13` 已登记的既定过渡策略（既定策略不是新留项）——回写 `7-3-OD-13` 补两条具体待办，不另立归宿

##### Round 4 修复方案（C2）

**编号规则：** `R4-F<序号>` 对应上方 Patch 条目；`7-4-DF6` 与 `7-4-R4-N1`~`N3` 对应 Defer 条目。每项列：方案 → 对标依据 → 验证。本节为吸收两位评审员意见后的**修订稿**（首评意见与吸收情况见下方「Round 4 方案评审记录」）。

1. **R4-F01（P2）损坏判定补时间戳的时区守卫。** 方案：`_decode_agent_state` 的类型漂移判定增「`created_at` / `updated_at` 须带时区」——判定写 `tzinfo is None`（先例 `tool_execution.py:152`；`fromisoformat` 的带时区产物 `tzinfo` 恒为 `timezone` 实例，无须再守 `utcoffset()`——评审员探针）。仓储的写入口径是带时区时刻的 `isoformat()`，naive 时刻即类型漂移——两条穿出路径都令整段降级（证据 2）。日志口径不变（`error=TypeError`）。对标：同 R3-F02（parse, don't validate；AC-3「不因一条坏数据让整段失败」）。验证：单测先红——参数化补 `updated_at` / `created_at` 两个 naive 形态：该条跳过、恰一条含键与 `TypeError` 的 WARNING、不占 `limit`；变异——去掉时区判定 → 新参数红。联动：AC-3 正文（「两类」→「三类」）与验证标准、`list_all` 方法契约、实现侧 `list_all` docstring。
2. **R4-F02（P3）`_before` 改「阈值钳 0」形态。** 方案：余量大于一个时钟分辨率取满余量、否则取 0，交给 `wait_for`（不扣分辨率、不显式抛内置异常）；取值规则抽成两参纯函数 `_remaining_budget(deadline, now)` 供单测锁定——「余量 ≤ 一个分辨率 → 0；更大 → 满余量」（`_before` 读循环时钟后传入）；`_before` 的形参注解放回 `Awaitable`（不再调用 `.close()`）。理由见证据 1：减去一个分辨率后落在 (0, RES) 的正超时仍会被提前触发的定时器抢在读任务首步之前，阈值钳 0 把「不发起读」的判据收回到「余量不超过一个分辨率」；大于阈值时读至少跑满「余量 − 一个分辨率」（残余的「发起后立刻取消」带只有一次循环迭代的开销、不是常量——评审员探针：RES+50µs 以上 0/60）。对标：CPython `asyncio/base_events.py::_run_once` 的 `end_time = self.time() + self._clock_resolution`（定时器至多提前一个分辨率触发）；独立复评的三形态探针。验证：既有三条用例不改断言仍绿；新增单测（同步、不起循环）——分辨率放大到 0.05 秒、余量 0.08 秒（介于一个与两个分辨率之间）→ 返回值 `pytest.approx(0.08)` 且大于一个分辨率（不用精确相等——浮点误差；改回「减一个分辨率」得 0.03，必红）。联动：设计要点「数据段读取的时间预算」两处措辞、R3-F01 勘误注记。
3. **R4-F03（P3）评估读取的类型注解收紧**：`_load_latest_evaluations` 的返回与 `gather` 结果以 `cast` 收窄为 `list[EvaluationCheckpoint | None]`、`_agent_health` 的 `latest` 同步。验证：类型检查即验证——`mypy --no-incremental` 通过，无运行时行为变化；`cast` 在 `src/` 有 70 处先例，不属抑制。
4. **R4-F04（P3）端口 docstring**（`AgentRepository.list_all`）补「损坏含反序列化抛错、自由文本字段类型漂移与无时区时间戳」。验证：人工核对。
5. **R4-F05（P3）docstring 订正**：仓储 `_decode_agent_state` 与单测的说明改为按字段分述（`name` 非 str 到响应模型校验处才令整个响应失败；`failure_reason=None` 被归一成空串、`description` 不进响应——守卫按实体契约统一处理）。
6. **R4-F06（P3，审查新增——用户 2026-12-12 已追认）CLI `monitor` 摘要的可判读性**：①增键 `agents_failed`（`agents` 段不可用时为 `None`——与 `active_sessions` 同源）；②空列表占位由 `""` 改 `"-"`（表格格式化器会把空串值的分隔符剪掉，行上只剩键名；记号惯例参照 Grafana 面板「No value」选项的缺省值——仓内看板未配置该选项；取值域——组件名与「段名=码」——不可能等于 `-`）；③命令 docstring（即 `--help`）注明「退出码恒 0——系统状态经输出表达，脚本判定解析 `--format json` 的 `status`；延迟 / 缓存 / 异常计数是进程本地状态，独立进程的本命令里恒为空态值（样本 0、分位数 null、计数 0），`available` 仍为 true」。同一张表里 `None` 渲染为字面量 `None`（段或子源不可用）——与 `-`（空列表）的分工在 AC-8 写明。联动：AC-8 的键清单与两处占位口径、CLI 单测的键清单与断言、验收的摘要键清单。验证：单测与验收实跑，另补一条表格级断言（`degraded_sections` 行在列宽填充与行尾修剪之后以 `| -` 结尾——锁住用户可见症状）；变异——去掉 `agents_failed` 键 → 键清单断言红。
7. **R4-F07（P3）响应契约的字段说明订正（响应模型与 `openapi.yaml` 同步；只写行为——过程标识符不进运行时契约）**：①`server_errors` →「服务端错误码集合内的领域异常之和（本进程）——未编码的未预期异常与框架请求校验异常归入 `UNCODED`、不计入；判读以此为准」（领域校验异常带码、入 `by_code`）；②降级段的空态零值：`tokens.today` / `month` / `trend` 与 `cache.*` 的说明补「`available=false` 时为空态零值占位、不是观测量」，并在 `tokens` / `cache` 两段的 `available` 说明里写「为 false 时本段数值均为占位」（嵌套模型当前无说明——两侧都是新增）；③评估四分数 →「无评估记录、或该 Agent 的评估快照读取失败 / 损坏时为 null」；④`oldest_pending_age_seconds` 补「超过 `outbox_stale_seconds`（缺省 300 秒）即令系统状态降级」；⑤`counts_by_status` →「降级推导只看 `pending` 的最老年龄——`failed` / `archived` 展示计数但不设降级规则」。**新增字段级说明一致性断言**（挂进既有契约对账——按属性位逐字段比较 yaml 与运行时的 `description`、不解引用）：两位评审员实测属性位两侧逐字一致（甲：84 字段 0 不一致；乙：92 个共同字段 0 不一致、另 8 个引用位两侧都无说明），无需归一——初稿「不采纳」所依据的「10 处不一致」是主会话探针比错了位置（先解引用再读目标 schema 的说明，混入了 schema 级说明的句末句号与枚举字段）；schema 级说明的句末句号与仅运行时有的枚举组件定义不入对账域。验证：API 契约测试实跑（yaml 与运行时结构对账 + 本进程标注 + 新增的字段级说明一致性）；变异——只改一侧的说明 → 新断言红。
8. **R4-F08（P3）** AC-2 验证标准增「被外层预算遗弃的关闭任务失败：异常被取回并留一条只含类名的 WARNING、循环异常处理器零消息（单测——代码审查 Round 3）」；设计要点该条补「外层放弃等待后关闭任务的失败由完成回调取回并留痕（代码审查 Round 3）」。
9. **R4-F09（P3）** 台账与故事的 OD-24 补分离手段一句（「探测走独立小连接池——须改 `ConnectionManager.health_check()` 的既有端口语义并另管一个池，归可观测性专项」）；管理器吞根因零日志（并入条目 `7-4-R4-N1`）并入同一条注记。月窗口聚合（`7-4-R4-N2`）回写 `7-4-OD-15`、k8s 占位（`7-4-R4-N3`）回写 `7-3-OD-13`。
10. **R4-F10（P3）** 场景推演留痕第 18 行加勘误注记。
11. **R4-F11（P3）** 设计要点与常量注释补「模板池的生效面」一句（见 Patch 条目的表述）。
12. **R4-F12（P3）** Round 3 变异行加注「跨 Task 的审查修订变异集中登记于此」；本轮变异同样并入。

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 本故事 AC-2 验证标准、AC-3 正文与验证标准（「损坏」由两类扩为三类）、`AgentRepository.list_all` 方法契约、AC-8（摘要键清单、空值占位、`None` 与 `-` 的分工、`--help` 口径）、设计要点（RabbitMQ 关闭屏蔽、评估快照读取有界并发、数据段读取的时间预算三条）、OD-24、场景推演留痕第 18 行、Task 6 循环 C 变异清单、R3-F01 与 R3-F02 与 R3-F16 的勘误注记、File List（Round 4 修订的文件）；`docs/api/openapi.yaml`（`/system/dashboard` 的字段说明）；`_bmad-output/implementation-artifacts/deferred-work.md`（`7-4-OD-24` 注记、`7-4-OD-15` 回写、`7-3-OD-13` 回写、`7-4-DF6` 待裁定登记）。

##### Round 4 方案评审记录（C3）

**首评（两位独立评审员，均「合格·附最小修改清单」）：**

- 评审员甲（正确性与组合交互）的阻断项与吸收：R4-F07 ⑤ 把过程标识符写进运行时契约——拟写的 `counts_by_status` 说明带「DC-16；口径复核见需决策 D1」，而 7-4 自有契约文本此前对 `DC-` / `OD-` / `Round` / 需决策 零命中（yaml 里的 `OD-3` / `OD-18` 等是存量债、不是先例）→ 改为只写行为，指向留在故事 AC-12 与 DC-16（已吸收）。不阻断建议：`_remaining_budget` 取 `(deadline, now)` 两参才是纯函数（已吸收）；`_before` 形参注解放回 `Awaitable`（已吸收）；R4-F06 在 AC-8 写明 `None` 与 `-` 的分工、`--help` 用「空态」（已吸收）；R4-F07 ② 两侧是新增而非改写（已注明）；R4-P3-05 的行号锚点在 `:209`（已订正）；「协程被显式关闭」残留——经 grep 零命中（R3 已改），不采纳。落码而非留项成立（R4-F06 在 AC-8 自身交付面内、只影响人类可读输出）。
- 评审员乙（业界对标与可验证性）的阻断项与吸收：①**D1 的裁定材料两处失实**——引文张冠李戴（microservices.io 的 Transactional outbox 条目没有「不再自动投递＝需告警终态」的表述；Camel 的 Dead Letter Channel 文档写的是「全部重投失败才移入死信队列、耗尽缺省记 ERROR 级日志、人工移回输入队列才能重放」，把「死信队列非空即告警」写成官方口径的是 AWS SQS 开发指南）；事实前提不成立（初稿的「归档行按保留窗口清理」——`cleanup_old_published_records` 即 OD-17、与 `requeue` 在 `src/` 内零调用，清理缺省不含归档行）→ D1 改写为「B 是目标口径、须与处置出口同批落地；此前维持 A」，对标换成 AWS 与 Camel 的原文措辞，证据 5 同步订正（已吸收）。②同步清单漏两处——R4-F01 扩「损坏」后的 AC-3 正文 / 验证标准 / 方法契约 / 实现侧 docstring，R4-F02 改机制后的设计要点「数据段读取的时间预算」（已吸收）。③两条留项的台账归宿不恰当——月窗口聚合应回写 `7-4-OD-15`（同表同查询、同触发条件），k8s 占位应回写 `7-3-OD-13`（既定占位策略不是新留项）→ 改为「并入既有条目」`7-4-R4-N2` / `7-4-R4-N3`，待裁定项编号为 `7-4-DF6`（已吸收）。不阻断建议（`.tzinfo is None` 的先例与「`utcoffset` 是方法、`is None` 判别恒假」、R4-F06 三点补强、R4-F07 四处措辞、R4-F03 验证如实标注——均已吸收；「模型↔yaml 说明一致性断言」——主会话探针逐字段比对发现两侧现状有 10 处不一致（嵌套引用位与枚举字段的说明由 Pydantic 自类 docstring 生成），须先归一，不采纳并注明——**该不采纳理由于复评被两位评审员证伪、改判采纳属性位断言**，见下方复评）。

**首评的证伪留痕**（评审员探针实证，不落方案、防重推）：CPython `_run_once` 在就绪队列非空时 `timeout = 0`，并以上述 `end_time` 弹出定时器（`base_events.py:1889-1912`）；阈值钳 0 形态的残余「发起后立刻取消」带只有一次循环迭代的开销（RES+50µs 以上 0/60），「读至少跑满余量 − 一个分辨率」成立；新单测的判别带是余量 ∈ (RES, 2×RES)，0.08 距两侧 0.03 / 0.02、抗时序噪声；`fromisoformat` 的带时区产物 `tzinfo` 恒为 `timezone` 实例，`tzinfo is None` 判定足够；`cast` 在 `src/` 有 70 处先例、`_raise_if_base_exception` 之后收窄类型安全；CLI 摘要键的联动位齐全（控制器、单测键清单与四处断言、验收 `_CLI_SUMMARY_KEYS`、AC-8），`docs/` 与 README 无键清单，取值域不可能等于 `-`；契约对账域只比 properties 键集合（说明一致性靠人工核对）；`server_errors` 的口径属实且与 AC-12 一致。

**复评（两位独立评审员，均「合格·附最小修改清单」——首评阻断项全部闭合；各余一处记录精度，已吸收）：**

- 评审员甲：**「不采纳模型↔yaml 说明一致性断言」的依据失实**——初稿写「逐字段比对 10 处不一致」，实测以 FastAPI `app.openapi()` 与 Pydantic `model_json_schema()` 两路对照 yaml：字段级说明两侧逐字一致（84 字段、0 不一致、0 单侧），差异只在 schema 级（15 个 schema 仅差句末句号——Pydantic 自类 docstring 生成）与仅运行时有的枚举组件定义。明示「改一句即可落码，无需再复评」。不阻断建议：Grafana「No value」是面板字段选项的缺省值、仓内看板未配置（措辞不必暗示已配置）；表格级断言宜取「行以 `| -` 结尾」（均已吸收）。
- 评审员乙：同源发现——主会话探针比错了位置（先解引用再读目标 schema 的说明）：按属性位逐字段比对 92 个共同字段 0 处不一致、8 个引用位两侧都无说明；初稿探针报的 10 处（乙复跑得 11 处）由 3 处假阳性与 8 处 schema 级句末句号构成。**改判：采纳属性位说明一致性断言**（今天就是绿的、零归一，且恰好守住本轮手改的字段——约十行，挂进既有契约对账；已吸收进 R4-F07）。不阻断建议：并入既有条目的三条在台账回写前应保持未勾选（已改回）；证据 5 漏列 `get_unpublished` 对 `retry_count >= max_retries` 行的归档分流（已补）；R4-F02 新单测不用精确相等（浮点误差——改 `pytest.approx`，已吸收）。

**复评的证伪留痕**（不落方案、防重推）：「两侧字段说明现状不一致、一致性断言须先归一」不成立（属性位逐字一致）；D1 的新表述与两份官方文档相符（AWS SQS 开发指南以 `ApproximateNumberOfMessagesVisible` 为死信队列告警指标；Camel 4.22.x Dead Letter Channel 页的三句原文），归档清理与重放零调用、`include_archived=False` 缺省属实；两参纯函数的衔接（`_before` 内读循环时钟后传入）与同步单测（`deadline=100.08, now=100.0`、分辨率 0.05 → 0.08）可执行且有判别力。

**二次确认（评审员乙）：** 「**优秀**」（零阻断项）——复评的三条阻断与三条建议均已如实闭合，未发现新的失实；验证列可执行且有判别力，同步清单无漏项。实证：新断言今天即绿（按既有对账口径——yaml ↔ `create_app().openapi()`，仪表盘族 15 个 schema、92 个属性位字段逐字一致 0 处不同），变异必红（只改运行时一侧 `failed_count` 的说明即被检出）。落码口径两句（已吸收）：新断言的对账域须写明「限 `/system/dashboard` 响应 schema 族」——族外有 94 处属性位说明两侧不同（yaml 手写更全），全量比对会红；记录里「初稿的『11 处』」系乙复跑所得、初稿写的是 10 处（已订正措辞）。评审员甲在复评明示「改一句即可落码，无需再复评」。**门禁通过，Round 4 据此落码。**

##### Round 4 落码记录

**与评审稿的差异：** 无——十二项按修订稿落码。

**测试面（用例数，HEAD → 落码后）：** `test_redis_agent_repository.py` 45 → 47（无时区时间戳两形态：`updated_at` / `created_at`；原用例随之更名并扩参数）；`test_health_dashboard_service.py` 146 → 147（`_remaining_budget` 的取值规则——同步、不起循环）；`test_system_commands.py` 35 → 37（空列表占位的表格级断言、`agents_failed` 取值；键清单与四处取值断言同步）；`test_api_contract_health_dashboard.py` 28 → 30（字段级说明一致性：对账器自检 + 真实对账）；验收文件的摘要键清单同步（用例数不变）。

**变异实证（5 项，逐个改坏 → 对应用例转红 → 还原后逐文件 sha256 一致）：**

| 变异 | 转红用例数 |
|------|-----------|
| `list_all` 去掉时间戳的时区判定 | 2（naive 时间戳两形态） |
| `_remaining_budget` 改回「减一个分辨率」 | 1（「取满余量」用例） |
| CLI 摘要去掉 `agents_failed` 键 | 5（键清单与摘要取值断言） |
| 空列表占位改回空串 | 2（占位取值与表格级断言） |
| 只改模型一侧的字段说明 | 1（字段级说明一致性断言） |

**回归：** `tests/unit` + `tests/contracts` 15856 passed（Round 3 后 15849）；`tests/integration` 946 passed / 9 skipped / 0 failed；`tests/acceptance` 1403 passed（含摘要键变更后的 CLI 场景）；合计 18205 passed / 9 skipped / 0 failed。

**门禁：** 改动的 11 个 `.py` 文件 `ruff check --no-cache` 与 `ruff format --check` 通过；`mypy --no-incremental`（钩子口径，含测试文件）零问题；Bandit 对 `src/` 改动文件零报告；`detect-secrets-hook` 以基线核对全部改动文件零报告；异常红线与抑制注释自查在新增行零命中。

**留项处置：** `7-4-DF6`（`archived` 是否参与降级推导——待用户裁定）已登记台账；三条并入既有条目——`7-4-OD-24`（分离手段与管理器日志）、`7-4-OD-15`（月窗口聚合）、`7-3-OD-13`（k8s 占位期待办）均已回写。

**独立复评的闭环：** Round 3 的 C3 自评漏判两处（无时区时间戳、`_before` 的窗口扩大）已由本轮独立复评抓出并在本轮修复；Round 3 的三项裁定经独立复评全部维持。

**待用户裁定：** D1（见「Round 4 需决策」）——未裁定时系统按现行口径（选项 A）运行，响应字段说明已如实标注。
##### Round 5 调研取证（C1）

**视角执行情况：** 三路——独立终审（「不轻信故事自报」五节取证：周期闭合 / 关键修复双向取证 / 独立快扫 / 门禁实跑 / 状态流转判定）、规范对照的冷启动走查（Task 0 的十张规范表逐条对照最终代码）、独立变异（对前四轮未覆盖的原始交付路径做测试判别力审计——30 个变异体）加主会话的测试隔离约束表抽查。主会话对每条发现独立复核：CI 状态经 Gitea 接口亲自取证、三条 CI 失败用例本地单跑与同口径复测、`agent_scan_limit` 越界链路以真实仓储复现、行号锚漂移以开发交付前的提交 `145ec0c5` 为基线逐个比对、变异存活归因抽样核对。

**主会话实测证据：**

1. **CI 状态（交付门禁）**：`b5fed883`（Round 1）7/7 绿；`ca3f05c9`（Round 2）验收作业红——`test_acceptance_unified_cli.py::test_framework_overhead_p95_within_budget`（P95 529.9 毫秒 > 500 毫秒）；`006f62f2`（Round 3）验收作业红——`test_acceptance_checkpoint_snapshot.py::test_6_2_negative_surface_zero_adaptation`（预置计数 1≠0）；`6d8055c4`（Round 4）集成作业红——`test_integration_route.py::test_route_performance_under_load`（吞吐 68.7/秒 < 100/秒）。三次红之后「构建镜像」作业均被跳过，dev 镜像停在 Round 1。三条失败用例都不在审查周期的改动文件内，本地单跑 3/3 通过；CLI 框架开销门禁同口径本地复测三轮 P95 为 184.5 / 189.3 / 185.2 毫秒（CI 采样 400~530 毫秒——CI 并行环境下余量偏薄）。定性：非本故事因果的性能 / 隔离门禁抖动（未在 CI 同款环境确证）。四轮落码记录都没有核对过 CI——这是审查流程自身的缺口。
2. **周期闭合（git 面）**：`741f1818..HEAD` 共 7 个提交（4 个修正 + 3 个 CI bot 的镜像标签），无游离提交；四轮「修订的文件」四段与提交清单一一对应（R1 28 = 10 + 13 + 5、R2 11、R3 16、R4 14）；工作树干净、main 与 origin 一致。
3. **关键修复双向取证**：独立终审对照 48 处——47 属实、1 部分属实、0 失实（部分属实的是 R4-P3-06：「降级阈值不在输出」只落进了 JSON 面的字段说明，CLI 文本输出与 `--help` 仍无）；12 个测试文件的用例数与四轮增量逐一对账（15789 → 15856）；四轮变异脚本经静态清点与表格一致。
4. **`agent_scan_limit` 越界**：`DashboardPolicy(agent_scan_limit=1001)` 构造通过；真实 `RedisAgentRepository` 下每次构建 `agents.available=False`、`error_code=EXCEPTION_242`（取 1000 时正常）——文档审查 R2-26 定的口径是「策略允许域上界，仓储只守界」，而策略没有上界守卫、上界字面量分住端口缺省 / 仓储常量 / 策略缺省三处。生产不可达（策略不读环境变量、组合根用缺省），但策略是注入点——与 Round 1 给策略加守卫的初衷（装配期即败，而非首次请求才静默恒降级）相悖。
5. **独立变异（30 个，10 被杀 / 20 存活；首评订正后的口径见方案评审记录）**：初读把等价定为 2（规则 1 的 `components.available` 守卫——DTO 守卫恒定其为 True；时间锚的 UTC 归一——组合根不注入时钟）、仅验收层可抓 4、纯缺口 14；方案评审订正为——存活体里的等价体是 `components.available` 守卫与 SQL `ORDER BY` 的组内排序（端口只承诺小时桶升序）两个，时间锚因服务时钟可注入不属等价、转为补测目标。缺口集中三类——数值的量级与单位（探测耗时的毫秒系数、快照的 p95 / p99 位次、成本守恒的容差上界）、边界与顺序（今日 / 本月窗口下界的闭开、查询起点取二者较早者、趋势用未过滤的桶、`by_model` / `by_code` / SQL `ORDER BY` 的排序）、文档明示的空键形态（发件箱无 `pending` 键时 CLI 摘要取 0）。共同根因是夹具取值对称（prompt == completion、四分位同值、两操作同 P95）。另有「保序去重」的变异 `set()` 只被一小组（1~5 条）依赖枚举顺序的用例非确定地杀死（9 次重复全部被杀、转红条数随散列序浮动）——端口文档写明「返回顺序不约定」，按契约属等价，用例应去掉顺序依赖。
6. **行号锚漂移**：规范段与 Dev Notes 里带文件名的「文件:行号」锚共 56 个（审计范围 55 个 + Task 7 正文的 `api_app.py:162-168`）——12 个因本故事自身插行而漂移（组合根 +130 行、异常处理器 +46 行、OpenAPI +46 行等），如 `composition_root.py:3090-3107` → `3218-3237`、`exception_handlers.py:414` → `460`、`openapi.yaml:2826` → `2873`；3 个不可唯一解析（`error_case.py`、`isolation_switch_log_repository.py` 是裸文件名、仓内各有两份同名；`aio_pika/abc.py` 是依赖库路径）；41 个未漂移。另有端口契约表里 10 个承接上一格文件名的裸行号续引（`（既有，`:942-950`）` 形态）漂移（9 个位置移动、1 个起点未变但块尾过期）。
7. **规范表的其余分叉**：接线清单表 `agent_repository.list_all` 行的第二列写「集成 + 验收」，映射里只有契约与集成承载对（验收侧的行为承载是场景「仪表盘显示各 Agent 健康度」的步骤 `verify_agent_items`）；项目结构说明表漏列 `src/domain/entities/agent.py`（Round 3 改过）、范围边界表漏列 `exception_handlers.py`；组合根注释「组合注入十个既有端口」不准（十个依赖里四个是本 Story 首次注册）；测试分类表把 `count_pending` 的会话双分支同时分配给两个测试文件（两套等价用例）。
8. **测试隔离约束表抽查与记录级两条**：集成与验收文件对替身库零引用、清理不用 `scan_iter`——与表内规则一致。记录不改两条：迁移 `020` 无存在性保护（Round 1 证伪留痕维持——仓内既有迁移均无守卫、该表从未经标准路径建出）；DTO 的 `_require_non_negative(**counts)` 在外部键恰为 `total` / `server_errors` 时抛内置 `TypeError`（键域固定，不可达）。

#### Round 5 需决策 Decision Needed

- [x] **D1（沿用 Round 4）`archived` 事件是否参与降级推导（DC-16 口径复核）** — 见「Round 4 需决策」；台账 `7-4-DF6` 在册，未裁定按现行口径运行。独立终审的判定：D1 不阻塞代码收敛，但文档审查轮的先例是「零未决治理阻塞」才流转——转 `done` 时请用户给一句话裁定（「维持 A」即关闭 DF6）。**用户裁定（2026-12-12）：维持**——DF6 关闭。
- [x] **D2 追认 Round 4 的「审查新增·未追认」** — CLI `monitor` 摘要的 `agents_failed` 键、空列表占位 `-`、`--help` 的退出码与进程本地段口径已在 main（`6d8055c4`）。三项都在 AC-8 自身交付面内、只影响人类可读输出，有单测 / 验收两面守护（契约层对摘要键零覆盖）。请用户追认；不追认则回退三处及其联动（CLI 单测 2 条、验收 `_CLI_SUMMARY_KEYS`、AC-8）。**用户裁定（2026-12-12）：追认**——三处保留，标记由「未追认」转「已追认」。

#### Round 5 已修复 Patch

- [x] [7-4-R5-P2-01][Review][Patch] **`DashboardPolicy.agent_scan_limit` 没有「允许域上界」守卫——规范与仓储注释声称有** [src/application/services/health_dashboard_service.py:157-163；src/infrastructure/storage/redis/redis_agent_repository.py:39-40；src/domain/ports/agent_repository.py:86] — 文档审查 R2-26 定的口径是「策略允许域上界，仓储只守界」；实现里上界字面量分住三处、策略只判正数：`agent_scan_limit=1001` 构造通过，每次构建到 `list_all` 才抛 242、`agents` 段恒降级——恰是策略守卫要拦的「首次请求才静默恒降级」
- [x] [7-4-R5-P2-02][Review][Patch] **交付门禁未闭合：Round 2~4 三个推送的 CI 都是红的** [.gitea/workflows 的 CI 流水线；`deploy/kubernetes/apps/sisys/dev/.argocd-source-sisys-app-dev.yaml`] — 三次各挂一条非本故事改动面的用例（CLI 框架开销门禁 / 检查点快照隔离断言 / 路由吞吐门禁），本地单跑通过；构建镜像被跳过、dev 镜像停在 Round 1——四轮的 41 项修正未进 dev；四轮落码记录无一核对过 CI
- [x] [7-4-R5-P3-03][Review][Patch] **独立变异存活暴露的测试判别力缺口（18 处）** [tests/unit 下七个测试文件] — 20 个存活体里 3 个等价（规则 1 的 `components.available` 守卫、SQL `ORDER BY` 的组内排序——端口只承诺小时桶升序、保序去重——端口写明顺序不约定），其余 18 个可补测：纯缺口 13 + 仅验收层可抓 4 + 时间锚 UTC 归一 1——耗时刻度（毫秒系数 ×2）、窗口下界闭开 ×2、查询起点、趋势取桶范围、`by_model` / `by_code` 排序 ×2、快照与统计条的分位位次 ×2、span 的两操作 P95 键与本月成本键 ×2、成本守恒容差上界、NaN 拒绝 ×2、时间锚 UTC 归一、发件箱空 `pending` 键、桶的 prompt / completion 分列；另「保序去重」的用例对枚举顺序有非确定依赖
- [x] [7-4-R5-P3-04][Review][Patch] **R4-P3-06 的症状未清偿完：降级阈值没进 CLI 文本输出** [src/interfaces/cli/commands/system_commands.py] — 摘要给得出 `outbox_oldest_pending_age_seconds`，但「超过多少秒会降级」只在 JSON 面的字段说明里，`table` / `pretty` 与 `--help` 都没有——值班人仍要查文档
- [x] [7-4-R5-P3-05][Review][Patch] **接线清单表 `agent_repository.list_all` 行的验收承载对缺失** [tests/unit/architecture/test_arch_health_dashboard.py:154-158] — 故事表第二列写「真实 Redis 写入后可枚举（集成 + 验收）」，映射只有契约与集成
- [x] [7-4-R5-P3-06][Review][Patch] **组合根注释「组合注入十个既有端口」不准** [src/composition_root.py:1027] — 十个依赖里 `component_health_probes` / `latency_metrics` / `token_usage_ledger` / `dead_letter_queue` 四个是本 Story 首次注册
- [x] [7-4-R5-P3-07][Review][Patch] **规范里的行号锚漂移 12 个、裸行号续引漂移 10 个，另 3 个不可唯一解析** [本故事 SDD 规范定义节的端口契约表与 BDD 约束、DC-25、设计要点、Task 7 正文、Lessons Learned] — 漂移锚因本故事自身插行（组合根 +130 行等）整体过期，冷启动读者按锚会落到别的端口；`error_case.py` 与 `isolation_switch_log_repository.py` 是裸文件名、仓内各有两份同名（`src/domain/entities/` 与 PG 模型、`src/domain/ports/` 与 PG 仓储）；`aio_pika/abc.py` 是依赖库文件；历史记录段落不在其列
- [x] [7-4-R5-P3-08][Review][Patch] **项目结构说明表与范围边界表各漏一行** [本故事「项目结构说明」表与「范围边界」表] — 漏 `src/domain/entities/agent.py`（Round 3 给 `fail()` 补写方契约）与 `exception_handlers.py`（`get_server_error_codes`）
- [x] [7-4-R5-P3-09][Review][Patch] **测试分类表把同一契约双写** [本故事「测试分类与归属」表的 `PostgresDeadLetterQueue.count_pending` 会话双分支行] — 同时分配给 `test_outbox_backlog.py` 与 `test_postgres_dead_letter_queue.py`，两套等价用例并存

#### Round 5 已推迟 Defer

- [x] [7-4-DF7][Review][Defer] **CI 并行环境下性能 / 隔离门禁抖动（存量测试基建）** [tests/acceptance/test_acceptance_unified_cli.py:994；tests/integration/test_integration_route.py；tests/acceptance/test_acceptance_checkpoint_snapshot.py:1441-1445] — Round 2~4 的三次 CI 红各挂其中一条，本地单跑通过、都不在本 Story 改动面。两类：**余量型**——CLI 框架开销门禁（20 轮子进程 wall time、P95 固定 500 毫秒；本地约 185 毫秒对 CI 采样 400~530 毫秒）与路由吞吐门禁（500 次顺序 await、固定阈值）都不乘 `SISYS_TEST_PARALLELISM`、CI 不按 `benchmark` 标记分流；**隔离缺陷型**——检查点 6.2 的预置计数谓词是「近 5 分钟、任意 plan、`phase_identifier LIKE 'market_insight%'`」的全局窗口，并行下其它 worker 的遗留行即令计数非零（`loadgroup` 只保证同组同 worker）。归宿：测试基建专项（余量型先在 CI 同款镜像下复现并取并行度 / 资源限制的证据，再定门禁系数或独立作业；隔离缺陷型须把谓词收窄到本场景身份）
- [x] [7-4-R5-N1][Review][Defer·记录不改] **迁移 `020` 无存在性保护** [deploy/postgresql/alembic/versions/020_dead_letter_queue.py] — 已有 `dead_letter_queue` 表的库 `upgrade head` 会失败；仓内 19 条既有迁移均无守卫、该表从未经标准路径建出（Round 1 证伪留痕维持）
- [x] [7-4-R5-N2][Review][Defer·记录不改] **DTO 把外部键字典展开为关键字参数** [src/application/ports/health_dashboard.py:376,402] — 键恰为 `total` / `server_errors` 时抛内置 `TypeError` 而非 242；键域固定、不可达

##### Round 5 修复方案（C2）

**编号规则：** `R5-F<序号>` 对应上方 Patch 条目。每项列：方案 → 对标依据 → 验证。

1. **R5-F01（P2）`agent_scan_limit` 的允许域上界落到单一真源。** 方案：端口模块 `src/domain/ports/agent_repository.py` 定义 `LIST_ALL_MAX_LIMIT: int = 1000`（端口缺省 `limit` 取它，`__all__` 一并导出）；仓储删去私有常量 `_LIST_ALL_MAX_LIMIT`、改引端口常量；`DashboardPolicy.agent_scan_limit` 缺省取同一常量，`__post_init__` 在正整数判定之后加上界判定（等于上界合法——`list_all(limit=1000)` 合法；越界抛 242，`context` 带上界值）——「策略允许域上界、仓储只守界、数值单一真源是端口常量」。服务模块本就 `from src.domain.ports.agent_repository import AgentRepository`，再取常量不新增依赖边（application → domain 合规）。对标：文档审查 R2-26 的口径；仓内先例 `DEFAULT_PROBE_TIMEOUT_SECONDS` / `MIN_SAMPLES_FOR_TARGET`（常量住端口模块、策略与服务同引）；Round 1 的策略守卫（R1-F11——装配期即败）。验证：单测先红——`agent_scan_limit=1001` 抛 242、`1000` 通过；缺省 `DashboardPolicy().agent_scan_limit == LIST_ALL_MAX_LIMIT`（同源锁）；仓储 `limit` 守卫用例不变（契约测试只断言方法名与版本——不受缺省值写法影响）；变异——去掉上界判定 → 新用例红。
2. **R5-F02（P2）交付门禁。** 方案：①本轮修正提交推送后经 Gitea 接口复查 CI（本轮记录结果）；②三次失败如实登记台账 `7-4-DF7`（按两类分列——余量型：CLI 框架开销与路由吞吐是固定阈值、不乘并行因子、CI 不按标记分流；隔离缺陷型：检查点 6.2 的预置计数谓词是「近 5 分钟、任意 plan」的全局窗口）并在本故事落码记录留痕；③落码记录的「门禁」段自本轮起固定加一项「CI 状态」核对（审查循环的工作流约定同步补上）；④升级路径写明：**若推送后仍红且仍是这三条存量门禁——请用户在 Gitea 重跑该作业一次以甄别抖动与确定性失败（代理无重跑权限）；出现本 Story 改动面的新红才修复后流转；确定性失败且不在本 Story 面——停下请用户裁定，不改他 Story 的用例**。不改三条被测用例与 CI 配置（不在本 Story 面）。对标：Google Testing Blog「Flaky Tests」——抖动的缓解依次是重跑、标记 flaky、隔离出关键路径并提 bug（后两者会掩盖真实竞态，须有专项承接）；仓内先例是性能门禁乘 `SISYS_TEST_PARALLELISM`（`ci.yaml` 未设该因子——DF7 的证据之一）；7-3 的先例（push 后专门修过 CI 失败）。验证：推送后取 CI 状态为证。
3. **R5-F03（P3）补 18 条判别用例并去掉一处顺序依赖。** 等价口径（三个，不补测）：规则 1 的 `components.available` 守卫（DTO 守卫恒定其为 True）、SQL `ORDER BY` 的组内排序（端口只承诺小时桶升序，`_merge_by_model` 自行排序、`_hour_trend` 按槽聚合——无消费方依赖）、保序去重（端口写明顺序不约定）。判等价后把超出端口口径的两处排序承诺收回：仓储 `query` 的 docstring 与本故事 `query` 方法契约行里的「同小时按 model / route_type 字典序」改为「实现按 model / route_type 稳定排序——非契约，消费方不得依赖」。方案（夹具取值互异是共同要诀）：**CLI**——发件箱只有 `published` 键时摘要字典的 `outbox_pending == 0`（表格渲染后为 `"0"`）。**探测耗时**——`time.perf_counter` 打桩（两个模块引用的是同一个 `time` 模块对象，`monkeypatch.setattr(time, "perf_counter", …)` 一处即覆盖两侧）；序列桩 1.0 → 1.012（异常路径恰读钟两次——成功与超时路径各读一次；服务侧只挂一个失败探测）；以 `monkeypatch.context()` 在用例返回前还原——pytest 自身的耗时统计也读 `perf_counter`；断言连接管理器探测与聚合服务异常路径的 `latency_ms == approx(12.0)`。**窗口**——桶恰在 `today_start` / `month_start` 上时计入；`now` 取 10 日时查询起点等于本月起点、取 1 日 05:00 时等于趋势起点（上月末 06 时）；1 日 05:00 时上月末 23 点的桶计入趋势的第 18 槽；时间锚为 +08:00 带时区时刻时日界按 UTC（服务时钟可注入）。**顺序**——`by_model` 按（模型, 路由类型）字典序、`by_code` 按码排序。**位次**——100 个互异样本下 p50 / p95 / p99 / max 各就各位；统计条的四个分位各取自快照的对应字段；根 span 的两操作 P95 键各取本操作、本月成本取本月窗口。**数值**——成本守恒的容差上界（差 1e-3 抛 242）；`LatencyWindow` 与 `ComponentProbeResult.latency_ms` 拒 NaN；桶的 prompt 与 completion 分列。**顺序依赖**——类型漂移用例改为「三条漂移条目 + `limit=1` → 三条含键与 `TypeError` 的 WARNING、返回空列表」：与枚举顺序无关，且保住「漂移条目不占 limit 名额」的断言；「保序」按端口契约不设断言。对标：变异实证是判别力的唯一裁判（本周期 Round 1 教训）；夹具对称性是存活变异的共同根因。验证：补完后重放独立变异的 20 个存活体与保序去重变异体共 21 个——存活体里的两个等价体、加去掉顺序依赖后转为存活的保序去重变异体预期仍存活，其余 18 个转红。
4. **R5-F04（P3）** `monitor` 的 `--help` 补一句：「`outbox_oldest_pending_age_seconds` 超过 300 秒（`outbox_stale_seconds` 的缺省值）即令 status 降级」。验证：`--help` 退出码用例不变；人工核对。
5. **R5-F05（P3）** 接线清单 `agent_repository.list_all` 行补 `(_ACCEPTANCE, "def verify_agent_items")`（承载对 31 → 32）。
6. **R5-F06（P3）** 组合根注释改为「组合注入十个端口（四个为本 Story 首次注册、六个既有）」。
7. **R5-F07（P3）行号锚改符号锚。** 方案：处置集是「带文件名的漂移锚 12 个 + 端口契约表的裸行号续引 10 个 + 不可唯一解析 3 个」——漂移锚不再回填行号（行号会随插行再漂），改为「文件 + 符号名」的稳定锚：组合根的各注册以 `register_port(name="<端口名>")` 段定位、异常处理器以 `_http_status_of` / `record_exception` 调用点定位、`openapi.yaml` 以 schema 名定位、`api_app.py` 以 `create_app()` 内的 `include_router` 段定位，其余以方法名定位；两个裸文件名补全目录前缀（`src/infrastructure/storage/postgresql/models/error_case.py`、`src/infrastructure/storage/postgresql/repository/isolation_switch_log_repository.py`）；`aio_pika/abc.py` 标注「锁定版依赖库文件」。未漂移的 41 个行号锚本轮不动（无一指向本轮改动面）——两种约定并存，自本轮起规范段新写的代码锚一律符号锚。对标：GitHub 文档把行级永久链接定义为「指向特定版本的行」——行号锚只对写下的那个版本成立，符号锚才跨版本可检索。验证：锚点审计脚本以开发交付前提交为基线复跑、按逐行状态判定（脚本的汇总计数修正为按状态字符串精确统计）——处置集内零「漂移 / 不可解析」；符号名逐个 grep 在位。
8. **R5-F08（P3）** 项目结构说明表补 `src/domain/entities/agent.py` 一行；范围边界表的「既有代码」行补 `exception_handlers.py`。
9. **R5-F09（P3）** 测试分类表在该行加注「同一契约两处等价用例并存——择一保留归测试整理专项」，不删用例。

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 本故事聚合策略段（`agent_scan_limit` 的缺省与上界守卫）、`list_all` 方法契约（单一真源改为端口常量）、AC-3 验证标准（策略上界）、`TokenUsageLedgerPort.query` 方法契约行的排序承诺收回（仓储 docstring 同步）、AC-8（`--help` 的降级阈值一句）、接线清单表说明、项目结构说明表、范围边界表、测试分类与归属表、端口契约表 / BDD 约束 / Task 7 正文 / DC-25 / 设计要点 / Lessons Learned 里的漂移锚与不可解析锚（并写明「规范段此后新写的代码锚一律符号锚」）、File List（Round 5 修订的文件）；`_bmad-output/implementation-artifacts/deferred-work.md`（`7-4-DF7` 登记）。

##### Round 5 方案评审记录（C3）

**首评（两位独立评审员，均「合格·附最小修改清单」）：**

- 评审员甲（正确性与组合交互）的阻断项与吸收：**R5-F03「类型漂移用例改用缺省 `limit`」会删掉一条既有守护**——R3-F02 的验证列点名「漂移条目不占 limit 名额」，现有断言正在 `list_all(limit=1)` → `[healthy]` 那条用例上；替身的扫描顺序本就是确定的（字典插入序），顺序依赖只在生产代码改序时暴露 → 用例改为「三条漂移条目 + `limit=1` → 三条含键与 `TypeError` 的 WARNING、返回空列表」——与枚举顺序无关且保住名额断言（已吸收）。不阻断建议：趋势用例里「上月末 23 点的桶」落在第 18 槽而非首槽；摘要字典层的 `outbox_pending` 是整数 0（表格渲染后才是 `"0"`）；`perf_counter` 打桩——两个模块引用同一个 `time` 模块对象、序列桩要求服务侧只挂一个失败探测、以 `monkeypatch.context()` 在用例返回前还原（pytest 自身的耗时统计也读 `perf_counter`）；R5-F02 补升级路径；端口模块的 `__all__` 一并导出常量；独立审计另抓到 Task 7 正文的 `api_app.py:162-168` 漂移（均已吸收）。
- 评审员乙（业界对标与可验证性）的阻断项与吸收：①**R5-F07 的处置集不全**——`error_case.py` 与 `isolation_switch_log_repository.py` 是裸文件名、仓内各有两份同名，`aio_pika/abc.py` 是依赖库路径；审计脚本的汇总按子串「漂移」计数（把「未漂移」也计入）→ 处置集扩为「漂移 16 + 不可唯一解析 3」、验证改按逐行状态判定、补「规范段此后新写锚一律符号锚」的约定（已吸收）。②**R5-F03 的计数与等价口径不自洽**——取证把时间锚 UTC 归一定为等价而补测清单又含它；SQL `ORDER BY` 的组内排序按端口契约（只承诺小时桶升序）其实是等价体、补「全子句断言」是超出契约的结构锁；时间锚的 UTC 归一因服务时钟可注入不该当等价 → 等价口径定为三个（`components.available` 守卫、`ORDER BY` 组内排序、保序去重），补测 18 条对应 18 个存活体，验证句改为「重放 20 个存活体——三个等价体预期仍存活，其余 18 个转红」（已吸收）。③**D2 的「单测 / 验收 / 契约三面守护」失实**——契约层对摘要键零命中 → 改「单测 / 验收两面」（已吸收）。不阻断建议：CI 抖动的业界口径与仓内先例（性能门禁乘 `SISYS_TEST_PARALLELISM` 而 `ci.yaml` 未设；`benchmark` 标记在 CI 不分流）、检查点 6.2 属隔离缺陷而非余量、DF7 按两类分列、升级路径写明「仍是这三条存量门禁则重跑一次」、取证里「漏杀率约 3%」是组合估算而非实测（均已吸收）；F06 / F08 / F09 可合并（不采纳——编号已入 Patch 清单，合并徒增联动）。

**首评的证伪留痕**（评审员探针实证，不落方案、防重推）：R5-F01 可行——服务模块已从 `src.domain.ports.agent_repository` 导入，再取常量不新增依赖边；契约测试对 `list_all` 只断言方法名与版本；补测夹具预演——桶恰在 `month_start` 上时真实现得 3 条、`>=` 改 `>` 的变异体得 2 条，`now` 取 10 日与取 1 日 05:00 分别命中 `min` 的两分支，+08:00 时间锚（UTC 为前一日 22:30）的日界按 UTC，`ORDER BY` 在 `literal_binds` 下编译形态稳定；CI 三例的因果甄别——CLI 门禁量的是 `document upload --dry-run` 子进程、本 Story 增挂的 `system` 组在其余六组已导入后的边际导入耗时中位数 0.18 毫秒（导入面守护用例在位），检查点 6.2 的预置计数查询不按 `plan_id` 过滤、取近 5 分钟全局窗口（本故事不产生 `CheckpointReached` 事件），路由吞吐用例走 `AutoRouteService` + Redis 发布器、与本故事改动面零交集；本故事之前与 Round 1 共 6 次推送 CI 全绿、三次红落在同一天约两小时内——指向运行环境负载（样本小，推送后复查必要）；`build-images` 依赖 `acceptance-tests`、后者依赖单元与集成——镜像滞后的因果属实。

**复评（两位独立评审员，均「合格·附最小修改清单」——首评阻断项全部闭合，各余一至两处口径 / 同步项，已吸收）：**

- 评审员甲：**把 SQL `ORDER BY` 组内排序判为等价后，实现 docstring 与故事方法契约行仍承诺它**——仓储 `query` 的 docstring 与故事 `query` 方法契约行都写「同小时按 model / route_type 字典序」，端口只承诺小时桶升序；不补测就留下「文档承诺有、测试不锁」且不在同步清单 → 两处承诺收回为端口口径（注明「实现稳定排序、非契约，消费方不得依赖」）并列入同步清单（已吸收）。明示「改一句即可落码，无需再复评」。不阻断建议：验证句把保序去重变异体（台账里是被杀体、不在 20 个存活体内）单列；「每条路径恰读钟两次」限定为异常路径（均已吸收）。
- 评审员乙：①锚点数字对不上——带文件名的锚共 56 个：漂移 12（脚本唯一命中 9 + 歧义但确属漂移 2 + Task 7 正文 1）、不可唯一解析 3、未漂移 41（含被脚本标「歧义」但仍在原位的 `openapi.yaml:1515-1517` 与 `test_acceptance_postgresql_relational_layer.py:151-203`）；主会话另核出端口契约表 10 个裸行号续引全部漂移 → 取证、Patch 与方案统一为该口径（已吸收）。②等价体计数不自洽——存活体里的等价体是两个（保序去重变异体是被杀体，去掉顺序依赖后才转为存活）→ 验证句改为「重放 20 个存活体与保序去重变异体共 21 个——三个等价体预期仍存活、其余 18 个转红」（已吸收）。不阻断建议：落码记录列逐条变异体表（脚本在 `/tmp` 会随会话消失）、取证 5 加修订注记、措辞订正（均已吸收）。

**复评的证伪留痕**（评审员探针实证，不落方案、防重推）：「三条漂移条目 + `limit=1`」形态成立——真实现对 6 种扫描排列恒得「返回空、三条含 `TypeError` 的 WARNING」，「漂移条目占名额」与「类型判定去掉」两个变异体均转红；服务侧 `_run_probe` 异常路径恰读钟两次（`[1.0, 1.012]` → `latency_ms ≈ 12.0`）、成功与超时路径各一次；`ci.yaml` 对 `benchmark` 与 `SISYS_TEST_PARALLELISM` 零命中；`tests/contracts/` 对摘要键零命中；`error_case.py` 与 `isolation_switch_log_repository.py` 在 `src/` 下确各有两份同名。

**二次确认（评审员乙）：** 「**优秀**」（零阻断项）——复评两条阻断均已如实闭合；验证列可执行且有判别力，D1 / D2 表述准确，同步清单无漏项。措辞精度一句（已吸收）：端口契约表的 10 个裸行号续引里 9 个位置漂移、1 个（`outbox_repo` 的 `:625-639`）起点未变但块尾过期（块现为 625-641）——同样改符号锚；表内第 11 个裸续引（四个连接管理器的 `:148-213`）未漂移、不在处置集。评审员甲在复评明示「改一句即可落码，无需再复评」。**门禁通过，Round 5 据此落码。**

##### Round 5 落码记录

**与评审稿的差异：** 无——九项按修订稿落码。补测过程中一处夹具期望自纠（窗口下界的用例最初把「昨日 23 点的桶」误算在本月之外——它本就在本月内；订正期望并补一个上月末的桶让本月下界也有判别力），已体现在最终用例里。

**测试面（用例数，HEAD → 落码后）：** `test_health_dashboard_service.py` 147 → 159（枚举上限的同源锁与上界守卫 1、探测异常路径的毫秒刻度 1、统计条的分位 1、Token 窗口 6、异常计数排序 1、根 span 两键 2）；`test_component_probes.py` 32 → 33、`test_latency_metrics.py` 26 → 27、`test_latency.py` 18 → 20、`test_component_health.py` 19 → 20、`test_token_usage.py` 41 → 42（毫秒刻度、分位位次、NaN 拒绝 ×3、成本容差上界）；`test_system_commands.py` 37 → 38（发件箱空 `pending` 键）；`test_arch_health_dashboard.py` 78 → 79（承载对 31 → 32）；`test_redis_agent_repository.py` 47 不变（类型漂移用例改为「三条漂移条目 + `limit=1`」——与枚举顺序无关且保住「不占名额」断言）。

**独立变异（30 个）与补测后的重放：**

| 编号 | 变异 | 首轮（定向 / 全量） | 补测后重放 |
|------|------|--------------------|------------|
| A01 | `_require_admin`：admin 判定取反 | 转红（11） | （首轮被杀，未重放） |
| C01 | `_summary`：发件箱 pending 计数 `.get(…, 0)` → 下标直取 | 存活 / 存活 | 转红（1） |
| D01 | `count_pending`：去掉 `status == pending` 过滤 | 转红（1） | （首轮被杀，未重放） |
| H01 | `_hour_trend`：槽数 `hours` → `hours - 1` | 转红（7） | （首轮被杀，未重放） |
| L01 | `LLMUsageRecorder.record`：路由类型判定反转 | 转红（6） | （首轮被杀，未重放） |
| O01 | `count_by_status`：去掉 `GROUP BY status` | 转红（1） | （首轮被杀，未重放） |
| O02 | `oldest_pending_at`：去掉 pending 过滤 | 转红（1） | （首轮被杀，未重放） |
| P01 | `component_probes`：秒转毫秒常量 1000 → 1 | 存活 / 存活 | 转红（1） |
| P02 | `latency_metrics.snapshot`：p95 与 p99 的分位点互换 | 存活 / 存活 | 转红（1） |
| P03 | `latency_metrics.snapshot`：窗口逐出边界 `<=` → `<` | 转红（3） | （首轮被杀，未重放） |
| R01 | `list_all`：保序去重 → 无序去重 | 转红（3，非确定） | 存活（等价——端口写明顺序不约定） |
| S01 | `_token_windows`：去掉时间锚的 UTC 归一 | 存活 / 存活 | 转红（1） |
| S02 | `_build_tokens`：查询起点恒取趋势起点 | 存活 / 存活 | 转红（1） |
| S03 | `_build_tokens`：本月窗口下界 `>=` → `>` | 存活 / 存活 | 转红（1） |
| S04 | `_build_tokens`：今日窗口下界 `>=` → `>` | 存活 / 存活 | 转红（1） |
| S05 | `_build_tokens`：趋势改用本月过滤后的桶 | 存活 / 存活 | 转红（1） |
| S06 | `_sum_columns`：prompt 与 completion 两列互换 | 存活 / 存活 | 转红（1） |
| S07 | `_merge_by_model`：去掉字典序排序 | 存活 / 存活 | 转红（1） |
| S08 | `_run_probe`：异常路径耗时丢 ×1000 | 存活 / 存活 | 转红（1） |
| S09 | `_latency_stat`：p99 改取 p50 | 存活 / 存活 | 转红（1） |
| S10 | `_read_exceptions`：`by_code` 去掉排序 | 存活 / 存活 | 转红（1） |
| S11 | `_root_attributes`：两操作 P95 键互换 | 存活 / 存活 | 转红（1） |
| S12 | `_root_attributes`：本月成本改取今日 | 存活 / 存活 | 转红（1） |
| S13 | `_root_attributes`：pending 计数下标直取 | 转红（2） | （首轮被杀，未重放） |
| S14 | `derive_system_health`：规则 1 去掉 `components.available` 守卫 | 存活 / 存活 | 存活（等价——DTO 守卫恒定其为 True） |
| S15 | `derive_system_health`：积压超期「大于」→「大于等于」 | 转红（1） | （首轮被杀，未重放） |
| T01 | `_aggregate`：`ORDER BY` 去掉 model 与 route_type | 存活 / 存活 | 存活（等价——端口只承诺小时桶升序；两处排序承诺已收回） |
| V01 | `LatencyWindow`：`not (x > 0)` → `x <= 0`（NaN 漏网） | 存活 / 存活 | 转红（1） |
| V02 | `ComponentProbeResult`：`not (x >= 0)` → `x < 0`（NaN 漏网） | 存活 / 存活 | 转红（1） |
| V03 | `TokenUsageSummary`：成本容差 1e-9 → 1e-2 | 存活 / 存活 | 转红（1） |

首轮 10 被杀 / 20 存活；补测后重放 20 个存活体与保序去重变异体共 21 个——三个等价体预期存活、其余 18 个转红（与方案一致）。另对本轮代码修复做一条变异：去掉 `agent_scan_limit` 的上界判定 → 「越界在构造期抛 242」用例转红。全部变异后逐文件 sha256 一致、备份清理、`git status` 只剩本轮有意改动。

**回归：** `tests/unit` + `tests/contracts` 15876 passed（Round 4 后 15856）；`tests/integration` 946 passed / 9 skipped / 0 failed；`tests/acceptance` 1403 passed；合计 18225 passed / 9 skipped / 0 failed。

**门禁：** 改动的 15 个 `.py` 文件 `ruff check --no-cache` 与 `ruff format --check` 通过；`mypy --no-incremental`（钩子口径，含测试文件）零问题；Bandit 对 `src/` 改动文件零报告；`detect-secrets-hook` 以基线核对全部改动文件零报告；异常红线与抑制注释自查在新增行零命中。

**CI 状态（本轮推送后复查）：** 推送前 main 上 Round 2~4 的三个提交 CI 为红（取证 1）；本轮提交 `cb2b5273` 推送后经 Gitea 接口复查——**七个作业全部成功**（变更检测、安全扫描、代码检查、集成测试、单元测试、验收测试、构建镜像），交付门禁闭合；bot 提交 `d601690d` 随即把 dev 镜像锚点更新到 `dev-main-v0.0.6-cb2b527`——五轮的 76 项修正全部进入 dev。Round 2~4 三次红的定性不变（非本 Story 改动面的门禁抖动，台账 `7-4-DF7`）。

**锚点审计：** 以开发交付前提交 `145ec0c5` 为基线复跑——规范段与 Dev Notes 里带文件名的行号锚剩 41 个，漂移 0、未漂移 39、另 2 个被脚本标「歧义」但经人工核对仍在原位（OpenAPI 的 7-2 块注释横幅与 PostgreSQL 关系层验收的迁移夹具）；处置集（漂移 12 + 裸续引 10 + 不可解析 3）全部改为符号锚或补全目录前缀，符号名逐个 grep 在位。

**留项与待裁定：** `7-4-DF7`（CI 并行环境下的门禁抖动）已登记台账；`7-4-DF6`（D1，`archived` 是否参与降级）与 D2（追认 Round 4 的审查新增）待用户裁定。**（2026-12-12 补记：两项均已裁定——D1 维持、DF6 关闭；D2 追认。见下方「五轮收敛声明」的「裁定落档」。）**

##### 五轮收敛声明（Round 5 独立终审，2026-12-11）

> **周期闭合**：`741f1818..cb2b5273` 共 8 个提交（5 个修正 + 3 个 CI bot 的镜像标签提交），无游离提交；五轮「修订的文件」五段与提交清单一一对应（R1 28、R2 11、R3 16、R4 14、R5 17）；推送后工作树干净、main 与 origin 一致；**CI 7/7 绿**，dev 镜像更新到 `cb2b5273`。
>
> **五轮修复**：R1 26 项（P1×3 / P2×6 / P3×17）、R2 12 项（P1×1 / P2×2 / P3×9）、R3 17 项（P2×2 / P3×15）、R4 12 项（P2×1 / P3×11）、R5 9 项（P2×2 / P3×7），合计 76 项修复 + 6 条审查留项（`7-4-DF2` 已清偿，`7-4-DF3`~`DF7` 在册）；各轮严重度逐轮下探——P1 于 Round 2 后清零，Round 3~5 零 P1。变异实证 28 + 11 + 4 + 5 + 21（独立变异重放）全部按预期转红，等价体逐条对端口契约定谳。
>
> **终审抽验**：Round 5 三路终审——独立终审对照记录与代码 48 处（47 属实、1 部分属实并已补齐、0 失实）；规范对照冷启动走查十张表（行为面一致，1 处守卫口径分叉与 4 处文档精度已修）；独立变异 30 个（存活 20 个里 18 个已补测转红、3 个等价体按契约不补）；Round 3 的 C3 自评漏判两处已由 Round 4 独立复评抓出并修复。
>
> **门禁**：本地 unit + contracts 15876 passed、integration 946 passed / 9 skipped、acceptance 1403 passed；ruff / mypy / import-linter / Bandit / detect-secrets 全清；CI 7/7 绿（Round 2~4 三次红为非本 Story 面的门禁抖动，已登记 `7-4-DF7`）。
>
> **状态流转结论与遗留**：代码修复面已收敛，五轮审查循环完成。Status 保持 `review`——转 `done` 前有**两项待用户裁定**：①**D1**（`archived` 事件是否参与降级推导——现行 DC-16 不参与；代理意见是「与处置出口同批」改判；一句「维持」即关闭 `7-4-DF6`）；②**D2**（追认 Round 4 的审查新增——CLI `monitor` 摘要的 `agents_failed` 键、空列表占位 `-`、`--help` 口径；不追认则回退三处及其联动）。两项裁定后一次窄提交同步 Story Status、版本块与 `sprint-status.yaml` 即可转 `done`。
>
> **裁定落档（2026-12-12）：** 用户裁定 **D1 维持**（DC-16 口径不变——`archived` 展示计数、不设降级规则；台账 `7-4-DF6` 关闭）、**D2 追认**（Round 4 的审查新增转正，三处保留）。零未决治理阻塞——**Status `review` → `done`**，`sprint-status.yaml` 同步。

---

### 下一步 Next Steps

- [x] Story created with `ready-for-dev` status
- [x] 六项立项裁定落档（2026-12-08，代理对标业界提出、用户已复核确认——Dev Notes「立项裁定」）
- [x] 文档审查 Round 1（2026-12-08）完成——74 项修复见「文档审查修复」（D1 四路代码调研 + D2 三视角审查 + 主会话逐项独立核实；含一项审查新增范围 DC-22，2026-12-08 用户已裁定纳入本 Story）
- [x] 文档审查 Round 2（2026-12-08）完成——37 项修复见「文档审查修复」
- [x] 文档审查 Round 3（2026-12-08）完成——22 项修复见「文档审查修复」
- [x] 文档审查 Round 4（2026-12-08）完成——纯验证轮，9 项订正见「文档审查修复」
- [x] 文档审查 Round 5（2026-12-08）完成——独立取证终审 + dev 冷启动走查，17 项清偿与五轮收敛评估见「文档审查修复」
- [x] 用户复核与裁定确认（2026-12-08）——确认六项立项裁定（含两项改判）、裁定 DC-22 死信表迁移纳入本 Story 执行、同意 `sprint-status.yaml` 同步（零未决治理阻塞）
- [x] 运行 `dev-story` 开始实施（2026-12-10 开工，2026-12-11 完成 Task 0–11；逐 Task 的 TDD 循环、变异实证与回归结论见「Dev Story 实施记录」）
- [x] 运行 `code-review` 进行代码审查（五轮完成，2026-12-11——76 项修复落码（R1 26 / R2 12 / R3 17 / R4 12 / R5 9）、`7-4-DF2` 清偿、CI 7/7 绿、dev 镜像更新到 `cb2b5273`；收敛声明见「代码审查发现」节末尾）
- [x] 用户裁定两项后转 `done`（2026-12-12）：**D1 维持**——`archived` 事件不参与降级推导（DC-16 口径不变，台账 `7-4-DF6` 关闭）；**D2 追认**——Round 4 的审查新增转正（CLI `monitor` 摘要的 `agents_failed` 键、空列表占位 `-`、`--help` 口径）。Story Status 置 `done`，`sprint-status.yaml` 同步
- [ ] 运行 `/bmad:tea:automate` 生成测试（可选）

---

**故事版本/Story Version:** v1.12.0
**创建日期/Created:** 2026-12-08
**最后更新/Last Updated:** 2026-12-12
**更新说明/Description:**
- v1.12.0: 用户裁定落档（2026-12-12）——五轮代码审查收敛后的两项待裁定由用户明确裁定：①**D1 维持**——`archived`（发件箱重试耗尽的终态）事件不参与降级推导，DC-16 口径不变，台账 `7-4-DF6` 关闭（处置出口 OD-17 / 重放入口立项时如需重提另议）；②**D2 追认**——Round 4 的审查新增（CLI `monitor` 摘要的 `agents_failed` 键、空列表占位 `-`、`--help` 口径）转正，三处标记由「未追认」改「已追认」。全故事零未决治理阻塞，Status `review` → `done`；`sprint-status.yaml` 同步（`7-4-health-dashboard: done`）
- v1.11.0: 代码审查 Round 5（终审轮，2026-12-11）——三路终审（独立终审不轻信自报 / 规范对照冷启动走查 / 独立变异 30 个）+ 双评审员门禁，9 项修复落码（P2×2 + P3×7），1 条留项登记。P2：①`DashboardPolicy.agent_scan_limit` 无「允许域上界」守卫而规范声称有——`LIST_ALL_MAX_LIMIT` 上提到端口模块作单一真源，端口缺省 / 仓储守界 / 策略缺省与上界守卫同引（`agent_scan_limit=1001` 此前会令 `agents` 段每次构建恒降级）；②**交付门禁**：Round 2~4 三个推送的 CI 均为红（非本 Story 改动面的三条性能 / 隔离门禁，本地单跑通过）——本轮推送 `cb2b5273` 后复查 CI **7/7 绿**、dev 镜像更新；三次红登记台账 `7-4-DF7`，落码记录自本轮起固定核对 CI。P3：独立变异 30 个里 20 个存活——补 18 条判别用例（毫秒刻度、窗口下界闭开、查询起点、趋势取桶、排序、分位位次、span 键、成本容差、NaN 拒绝、UTC 归一、发件箱空 `pending` 键），重放后 18 转红、3 个等价体按端口契约定谳（`query` 的组内排序承诺随之收回为端口口径）；CLI `monitor --help` 补降级阈值；接线清单补验收承载对（31 → 32）；组合根注释订正；规范里 12 个漂移行号锚与 10 个裸续引改符号锚、3 个不可解析锚补全目录前缀（并写明「规范段新写锚一律符号锚」）；结构表 / 范围表 / 测试分类表补行与加注。三目录回归 18225 passed / 9 skipped / 0 failed。**Status 保持 `review`**：代码修复面已收敛，转 `done` 前待用户裁定 D1（`archived` 是否参与降级推导，台账 `7-4-DF6`）与 D2（追认 Round 4 的审查新增）——见「五轮收敛声明」
- v1.10.0: 代码审查 Round 4（2026-12-11）——12 项修复全部落码（P2×1 + P3×11），1 项待用户裁定、3 条并入既有台账条目。**补做了 Round 3 因限流缺失的独立复评**：十七项全部落地、三项裁定维持，但抓出自评漏判两处并在本轮修复——①无时区时间戳的 Agent 条目穿过损坏判定、令 `agents` 整段降级（`list_all` 的损坏判定补时区守卫）；②`_before` 的「余量减一个分辨率」写法在粗时钟平台把「先启动再取消」的窗口由 (RES, RES+δ) 扩成 (RES, 2×RES)（改为阈值钳 0 的两参纯函数 `_remaining_budget`）。其余：评估读取的类型注解收紧；端口与仓储的 docstring 跟上「损坏」的三类定义；CLI `monitor` 摘要增 `agents_failed`、空列表占位改 `-`（原空串会被表格格式化器剪成只剩键名）、`--help` 写明退出码与进程本地段口径（审查新增·未追认）；响应契约的字段说明五处订正（`server_errors` 的口径、降级段零值占位、评估分数为 null 的成因、发件箱年龄的降级阈值、`archived` 不参与推导）并新增字段级说明一致性断言（yaml ↔ 运行时，按属性位对账）；R3-F03 / R3-F16 的联动漏项补齐（AC-2 验证标准、设计要点、OD-24 的分离手段）。可运维性视角的留项：`archived` 事件是否参与降级推导（需决策 D1——代理意见「与处置出口同批」改判，未裁定前沿用现状，台账 `7-4-DF6`）；连接管理器吞根因零日志并入 `7-4-OD-24`；月窗口聚合的增长回写 `7-4-OD-15`；k8s 占位清单回写 `7-3-OD-13`。撤销不立案四条（MinIO endpoint 尾斜杠在配置面不可达等，见取证）。变异实证 5 项全部转红；三目录回归 18205 passed / 9 skipped / 0 failed。联动：AC-2 / AC-3 / AC-8 / `list_all` 方法契约 / DC-16（口径复核指向）/ 设计要点三条 / OD-24 / 场景推演留痕第 18 行勘误 / Task 6 循环 C 变异清单 / R3-F01、R3-F02、R3-F16 勘误；`docs/api/openapi.yaml`；台账三条回写与一条待裁定。Status 保持 `review`（待 Round 5）
- v1.9.0: 代码审查 Round 3（2026-12-11）——17 项修复全部落码（P2×2 + P3×15），无新增留项。P2：①Round 2 自引入的 `_before` 显式 `raise TimeoutError`（应用层以内置异常做控制流，6-8 代码审查 R1-F1 已判同型越权）改回「余量先扣一个时钟分辨率再钳 0 交给 `wait_for`」——三性质不变（读不发起、协程已关闭、抛 `TimeoutError`），`UNCODED:TimeoutError` 口径不动；②类型漂移的 Agent 自由文本字段（`name` / `description` / `failure_reason` 非 str）穿过 `list_all` 的损坏跳过后令整个仪表盘 422——在仓储重建边界按损坏跳过（AC-3「不因一条坏数据让整段失败」）。P3：被外层预算遗弃的连接关闭任务失败时取回异常并留痕（不再落「Task exception was never retrieved」）；模块 docstring 的评估闸旧值 8 订正；跨循环回归锁的持闸侧显式放大段预算；接线清单两行补齐（承载对 29 → 31、「span 键注册」行换定义形态标识）；验收步骤名三处按「不可用段不写入」订正；用例名去旋钮名；`failure_reason` 写方契约（`Agent.fail()` 参数说明 + OD-18）；设计要点条目被并行的结构修复与机制措辞订正；聚合策略段守卫口径补实数类型；台账 `7-4-OD-10` 补数据段预算；评估闸量化表补全 12 格并注实测降级起点（RTT 7~8ms，公式保守值约 6ms）；PG 池饱和的后果口径补全（探测自身取不到连接令系统状态为 `unhealthy`、单次构建占至多 3 条 PG 连接——AC-9 / DC-26 / 设计要点 / OD-24）；文档与记录精度四处（枚举上限、组件段 `error_code` 描述、R1-F25 与 Round 1 变异表的计数注记）。回归核查确认 Round 1 的 26 项与 Round 2 的 12 项在行为面全部在位。变异实证 4 项全部转红；三目录回归 18198 passed / 9 skipped / 0 failed。**评审执行说明：本轮 C3 由主会话双视角自评放行（独立评审员被账户 5 小时使用上限中止），独立复评与回归核查列入 Round 4 的 C1 必做项。**联动：AC-2 / AC-3 / AC-9、`AgentRepository.list_all` 契约、聚合策略、DC-26、设计要点两条、OD-18 / OD-24、场景表第 18 行、Task 6 循环 C 变异清单、R1-F25 与 R2-F04 勘误；`docs/api/openapi.yaml`、`docs/architecture/interface-design.md` §16.4；台账 `7-4-OD-10` / `7-4-OD-24`。Status 保持 `review`（待 Round 4~5）
- v1.8.0: 代码审查 Round 2（2026-12-11）——12 项修复全部落码（P1×1 + P2×2 + P3×9），清偿 `7-4-DF2`。P1：Round 1 的 R1-F02 验收侧同步「声明已修、实际未修」补落——根 span 的验收期望构造按段可用性过滤并带自检（Round 1 落码记录已加勘误）。P2：评估读取并发闸上限由 8 重标定为 16（原取值沿用「每次构建」旧语义——RTT 5ms 的 20 路并发满载有 7/20 请求的 `agents` 段超时降级；16 同时满足单构建落在部署模板池上限 20 内、满载排队时延在段预算内——守护为字面锁 + 两级连接预算不变量 + 时延侧算术不变量）；端口模块注释订正。P3：`_before` 以时钟分辨率为短路阈值（粗时钟平台上定时器早触发会令读「先启动再取消」）、策略守卫先判实数类型、三处 docstring / CLI 单测断言订正、单测断言引用闸常量、三处测试时序余量、接线清单改「清单行 → 承载对」显式映射并与故事表逐行对账（24 → 29 个承载对）。变异实证 11 项全部转红（含一条因观测不可靠而先存活、改确定性观测后转红的记录）；三目录回归 18192 passed / 9 skipped / 0 failed。联动：AC-3 / AC-6 验证标准、设计要点（评估并发与时间预算两条）、DC-26、测试隔离约束表、Task 6 循环 C 变异清单、R1-F04 与 Round 1 落码记录勘误、台账 `7-4-DF2` 核销；`docs/architecture/interface-design.md` §16.4。Status 保持 `review`（待 Round 3~5）
- v1.7.0: 代码审查 Round 1（2026-12-11）——26 项修复全部落码（P1×3 + P2×6 + P3×17）、4 项留项登记台账。P1：①数据段读取新增时间预算（DC-26——缺省 2 秒、与探测预算同源；组件段豁免、`events` 段按子源计，挂起型故障下仪表盘仍在预算内返回；新增黑洞型 PostgreSQL 的集成证据）；②根 span 不再为不可用段写入空态零值（AC-6 的口径落到实现、单测与验收期望构造）；③集成测试的「零调用」哨兵改为手写类，不再引用替身库。P2：评估读取的并发闸改为进程级、按事件循环分（「网关限流兜底」的原口径不成立）；集成用例按本用例身份定位 failed Agent、共享表增量断言改「不少于 + 可定位」、SQL 级错误用例补六组件门控；MinIO 探测的 HTTP 客户端以 `trust_env=False` 构造；事件消费基建通电后的计数器双记登记台账。P3：`ComponentProbeResult` 的状态类型与失败类别守卫、组件段兜底不报绿、`DashboardPolicy` 构造期守卫与删除 `min_samples_for_target` 伪旋钮、延迟度量两处线程安全细节、熔断器成功通知先于入账等待、RabbitMQ 探测关闭任务的屏蔽与显式保活、Agent 排序平局决胜、`list_all` 的 SCAN 去重、CLI 验收断言精确化、账本集成与死信验收的清理细节、注释与 docstring 订正、`error_code` 字段说明与路径 description 订正、恒不可达分支删除。变异实证 28 项全部转红；三目录回归 18174 passed / 9 skipped / 0 failed；CI 同款镜像内本故事测试面 746 passed。联动：AC-1/AC-2/AC-3/AC-6/AC-12、聚合策略、端口契约表、DC-19/DC-26、设计要点、测试隔离约束表、Task 6 变异清单、场景表第 18 行、AC 一致性校验表 #9 与 OD-10；`docs/api/openapi.yaml`、`docs/architecture/interface-design.md` §16.4、`docs/architecture/architecture.md` §14.4；台账 `7-4-DF2`~`7-4-DF5`。审查记录见「代码审查发现」。Status 保持 `review`（待 Round 2~5）
- v1.6.0: dev-story 实施完成（2026-12-10 ~ 2026-12-11）——Task 0~11 全部交付：七个新注册端口与三个既有端口的方法扩展、迁移 `019` / `020`、聚合服务（六段编排 + 状态推导 + span 发射）、REST 端点与网关准入、CLI `system` 命令组、架构验证测试与开发结束验收测试。每个 Task 走「红 → 绿 → 变异 → 重构」并留痕（首次存活的变异逐条处置：补判别用例、识别等价或无效变异、删除冗余实现）。四目录回归 18134 通过 / 0 失败；覆盖率门禁全绿（整体 94%）。实施期发现并处理：三处存量缺口（集成迁移夹具 `cwd`、测试环境未同步 Neo4j 凭据、CLI 入口 `load_dotenv` 的进程级副作用——前两处收口、第三处登记 `7-4-DF1`）、两处本 Story 自身问题（账本集成用例的查询未带模型名过滤、CLI 控制器模块级重导入使每次启动多付约 300ms）均已修复并补守护。`README.md` 同步两条命令示例；台账 27 条收尾注记。Status：`in-progress` → `review`
- v1.5.1: 用户治理裁定落档（2026-12-08）——用户明确裁定：①DC-22 死信表首次入迁移链纳入本 Story 执行（解除「审查新增·未追认」标注）；②复核确认同意六项立项裁定（含 Token 账本逐次明细与 `events` 段纳入两项改判）；③同意 `sprint-status.yaml` 按 HEAD 恢复与同步。全故事零未决治理阻塞，Status 保持 `ready-for-dev`，可直接进入 `dev-story` 实施
- v1.5.0: 文档审查 Round 5（2026-12-08——独立取证终审 + dev 视角 Task 0~11 冷启动走查，17 项清偿：P0×1 + P1×6 + P2×5 + P3×5，附五轮收敛评估）。P0：OpenAPI `/system/dashboard` 的 401/403 改为内联 response + `$ref: '#/components/schemas/DomainErrorResponse'`，禁止操作级 `#/components/responses/`（7-3 `test_api_contract_api_gateway.py:135-140` 强制全文件零引用，并补录回归面）。六项 P1：探测默认超时常量下沉至 `src/domain/ports/component_probe.py` 消除 Task 4→Task 6 前向依赖；统一三类探测适配器异常归属（确定性失败转结果、内层超时 `latency_ms=None`、其余连接/传输异常一律原样上抛交聚合服务）与 MinIO `transport` 单一注入点；DTO 与响应模型全部时间字段明示 UTC `datetime`（显式区别于 6-8 的 `str`，满足 Pydantic 2 `Z` 结尾断言）并补全 `AgentHealth` 字段类型；Subtask 0.1 补延迟 `importlib.import_module` 指引并理清与 Task 1~8 契约分工；Subtask 0.4/0.9 对齐为 Task 0 写 33 场景、Task 11 追加 2 收尾场景；Task 8A/8B 修复 `PORT_NAME` 变异与 `create_cli_app --help` 落位破口。联动：四新增 Protocol 标注 `@runtime_checkable`、五处关键签名/常量名/故障隔离用例定稿、SQL 聚合单测兼容 `literal_binds` 与表前缀、CLI 摘要逗号串摊平与降级 `None` 口径、验收 11 依赖装配表与空串/空窗边界、两集成文件 `pytestmark`/`xdist_group` 分层、`before_cursor_execute` 挂 `engine.sync_engine`、以及 R5-A 的 4 项 P3 微瑕订正。未改动 Status（仍为 `ready-for-dev`）
- v1.4.1: 文档审查 Round 4（2026-12-08——纯验证轮：全量锚点核验（357 个唯一锚点，25 个实质性失实）+ 三轮台账逐条取证，9 项订正：P2×6 + P3×3）。25 个锚点的行号与断言订正（范围截断、定性错、锚位指错、越界）；三处全称断言收窄为「`src/` 内」；两处先例锚位补全；Round 3 的 7 处传播漏网与 4 处计数微瑕对齐；`trend` 的槽数与起点声明由 `DashboardPolicy.token_trend_hours` 派生；结构树、回归面与测试分类表补行。未改动 Status（仍为 `ready-for-dev`）
- v1.4.0: 文档审查 Round 3（2026-12-08——回归与传播核查 + 两轮修订叠加后的深度推演，22 项修复：P0×1 + P1×6 + P2×11 + P3×4）。P0：Round 2「三个读面始终走独立会话」与三处无参构造的存量测试冲突——改为「`session_factory` 优先、无工厂回退请求 session」。主要 P1：DC-25 的码集派生补过滤规则（占位码与未覆写 `code` 者排除、有子类的具体异常不排除）、码集派生变异改指派生单测、`trend` 按小时累加合并不同模型/路由的桶、测试分类表与清缓存辅助及 AC-4 验证项的三处传播漏网。联动：路由工厂签名对齐 `plans.py` 形态、OpenAPI 对账域显式排除响应码与 security、`components` 条目数随探测集、项目结构树补两个既有文件、R1-58 内联勘误。未改动 Status（仍为 `ready-for-dev`）
- v1.3.0: 文档审查 Round 2（2026-12-08——组合交互核查 + 回归与传播核查 + 深度推演，37 项修复：P0×5 + P1×17 + P2×14 + P3×1）。五项 P0：Round 1 引入的 DTO 公共不变量与 `events` 段互斥、`server_errors` 推导越层引用 interfaces 的 HTTP 映射（新增 DC-25：组合根经公开辅助派生码集后注入）、三个 PG 读面共用请求 session 会被 SQL 级错误毒化（改各自独立只读会话）、死信场景误用 `reset_session` 且三处调用都需 `session_context`、CLI 直调后的双清须用零 IO 的裸双清。主要 P1：PG 断链裸穿 `ConnectionRefusedError`（包装捕获 `(SQLAlchemyError, OSError)`）、`month` 不得直取 `summary.totals`、`trend` 按 `trend_start` 过滤、检索超目标场景 `probes` 取空元组、验收 `context` 漏注入 `capsys`、OpenAPI 3.1 可空写法、断链须同设 `*_HOST`、清缓存补关 Neo4j/Qdrant 管理器、Task 3/4/6 的 TDD 可满足性（取消穿透、双层 `wait_for`、串行替身让出点、`TZ` 复位、日志断言、超时常量缩小注入）、DC-24 的云端集合不随主开关门控、场景 14/15 的预热与入口钉死、`MIN_SAMPLES_FOR_TARGET` 常量落端口模块。联动：探测 `detail` 四类取值、CLI JSON「解析后相等」、降级载荷口径、年龄钳位、`status`/`build_degraded` 分工、DC 补 DC-25、修改的既有源码文件 19 → 20（`exception_handlers.py`）、Round 1 台账 5 处承载章节内联勘误。未改动 Status（仍为 `ready-for-dev`）
- v1.2.0: 文档审查 Round 1（2026-12-08——D1 四视角代码调研 + D2 三视角审查 + 主会话逐项独立核实，74 项修复：P0×7 + P1×25 + P2×37 + P3×5）。七项 P0：死信表不在迁移链（迁移 `020` + 模型迁入共享模型包——审查新增·未追认）、`events` 段三子源共用请求 session 并发报错（改顺序执行）、直方图边界锁必红（`DEFAULT_BUCKETS` 含 `INF`）、Token 验收等式不可同时成立（账本改单次聚合查询、`by_model` 定为本月窗口）、`--mock` 输出字面量、`operationId` 入对账、`events` 段 `available` 语义矛盾。主要 P1：CLI 进程内直调前后双清、admin 门对账识别形态、Redis `SCAN count=1000`、`list_all` 截断语义、Agent 状态机无生产写方的披露、路由分类取请求侧模型名、RabbitMQ 探测内层超时取 0.8 倍、MinIO 探测改走官方健康检查端点（`httpx` 异步）、账本写入 1 秒等待上限、P95 样本下限 20、DTO 哨兵不变量、`gather` 对 `CancelledError` 的吞没、响应值对象扁平化。联动：立项调研事实补 31–38、架构决策补 DC-18 ~ DC-24、偏离声明补 OD-16 ~ OD-25、PostgreSQL 业务查询 5 → 4 次、`TokenUsageQuery` 改 242 并移入端口文件、`HealthStatus` 去掉无产生点的 `UNKNOWN`、迁移 1 → 2 条、待创建源码文件 22 → 23。未改动 Status（仍为 `ready-for-dev`）
- v1.1.0: 六项立项裁定落档（2026-12-08，用户授权代理对标业界实践自行裁定——业界依据经官方文档查证）。四项维持推荐项（交付形态 JSON API + CLI、访问门仅 admin、日界 UTC 并收紧为不设时区参数、CLI 仅 health/monitor）；两项改判——①Token 账本由小时预聚合改为 PostgreSQL 逐次调用明细（对标 LiteLLM `LiteLLM_SpendLogs`）：迁移更名 `019_token_usage_log.py`、记录增 `call_kind`/`latency_ms`、仓储改 INSERT + SQL 小时聚合（DC-2 重写）；②事件积压与异常计数面板纳入（对标 RED 方法的 E 与黄金信号的饱和度）：新增 AC-12、`events` 数据段、`OutboxRepository`/`DeadLetterQueue`/`ExceptionMetricsPort` 三个读面扩展与 `dead_letter_queue` 注册（DC-15 ~ DC-17、Task 5 循环 C）。联动：数据段五 → 六、验收场景 32 → 35、Subtask 117 → 121、TDD 循环 25 → 26、AC 11 → 12、span 新键 16 → 20、响应 schema 12 → 15；立项调研事实补 27–30（发件箱读面半成品、死信读面与注册现状、异常计数累计口径、端口扩方法的两类联动点）；回归面清单补 5 行（含 `test_idempotency_retry.py` 的 `isinstance` 联动点）；偏离声明 OD-3/OD-4/OD-6 改写、新增 OD-15；场景推演否决「入队死信后状态翻转」的端到端断言（共享库下无判别力——规则改由规则表单测承载）。未改动 Status（仍为 `ready-for-dev`）
- v1.0.0: 创建故事文件（来源：epics Story 7.4 与 FR-CP-03、Story 1-19 集成承诺、台账前置项 7-1-DF2 / 7-2-OD-9 / 7-3-OD-7 / OD-11 / OD-13 与事件消费基建锚位；六路并行只读调研——健康端点与网关准入、监控基础设施与数据源、端口注册与契约与异常规范、验收模板与测试风格、交付形态与部署与 CLI、前序故事与留项台账——关键代码事实逐项独立核验，两处外部规范经官方文档查证）。11 条 AC、Task 0~11、117 个 Subtask、25 个 TDD 循环、32 个验收场景、14 条架构决策（DC-1 ~ DC-14）、14 条偏离声明（OD-1 ~ OD-14）；六项立项默认待用户裁定
