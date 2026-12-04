# Story 7.3: API Gateway 统一入口（统一认证·令牌桶限流·路径/方法/角色路由·请求校验与注入检测）

**Status:** `ready-for-dev`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→重构循环，禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。
> 来源：`epics_v1.0.md:2693-2733`（Story 7.3，FR-UI-03——`prd.md:1933`）、ADR-010（`docs/architecture/architecture.md:545-553`）、Story 1-12 阻塞项 Subtask 5.24/5.25（`stories/1-12-equilibrium-level-3-compliance.md:714-715`）、Story 7-2 代码审查留项中归宿为 7-3 的条目（`deferred-work.md:461`、`:467`、`:479`）与「7-3 立项前置清单」（`deferred-work.md:515`）。用户裁定（2026-11-30）：交付拓扑在 7-3 内收口（范围、镜像入口形态与证书方案见 Dev Notes「用户裁定」），令牌与密钥加固随本 Story 处理。文档审查 Round 1（2026-11-30）新增的两项范围扩展（安装包数据库迁移、基础设施端口只绑回环）见 Dev Notes「用户裁定」第 9 条（待用户追认）。

---

## 📖 Story 描述

**As a** 安全工程师,
**I want** 全部外部 HTTP 请求经应用进程内的 API 网关统一入口——默认拒绝的路由策略、经认证服务单点的统一认证、三层令牌桶限流、请求校验与注入检测,
**So that** API 安全与流量在一处集中管理：新增路由不再可能「零认证」上线，认证端点与后端不被暴力请求与过载拖垮，恶意载荷在触达业务代码之前被拒。

### 业务价值

- **把「所有 API 路由必须过认证」从逐端点自觉变成入口的结构性保证**：7-2 审查发现 crawler 4 个端点零认证即被挂载激活（P0）——同类问题在默认拒绝的入口下不可能再发生
- **履行 FR-UI-03 与 ADR-010 的四项能力**（统一认证/限流/路由/安全控制），并补齐仓内零实现的入站限流、安全响应头与请求体上限（OWASP API4、API8）
- **解除 Story 1-12 自立项起挂起的阻塞项**：接口安全实现（Subtask 5.24/5.25）被标为「依赖 Epic 13」，而 Epic 13（高级系统管理与合规）并无接口安全故事
- **给集成方稳定的入口语义**：429 携带 `Retry-After` 与配额头，拒绝响应沿用统一错误体与 `request_id`——Story 7.6（契约测试）与后续仪表盘 Story 直接复用
- **消灭一个幽灵端口**：`api_security_service` 注册了从未存在的实现（Story 1-12 组合根重构期遗留），其契约测试因实现缺失而恒绿
- **让一种交付形态真正运行应用**：Linux 安装包成为第一个能实际启动 REST 服务并经 Traefik 可达的交付形态（镜像入口、运行契约、数据库迁移、路由与探针一并收口，内网客户端在网关眼中的身份正确）；镜像入口默认启动 REST，k3s 以显式的占位模式过渡
- **关上「空密钥签发令牌」的口子**：认证配置在组合根接线处 fail-fast；访问令牌补齐签发者、受众与类型声明并严格校验

### 立项调研事实（2026-11-30 实测，Story 编写依据）

1. **入口没有网关**：`create_app()`（`src/entrypoints/api_app.py:54-163`）只挂两个中间件——`ExceptionContextMiddleware`（最外层，写 `request_id`）与 `SessionMiddleware`（事务边界）（`:66-67`）；认证全部在路由级 `Depends(get_current_user)`，没有任何认证、限流或请求校验中间件。
2. **端点认证态势**：`/api/v1` 下 65 个操作，60 个受保护（10 个带 admin 门——5 个角色写操作由端点函数内的 `has_any_role("admin")` 把守（`src/interfaces/api/auth.py:372`、`:490`、`:537`、`:570`、`:628`），5 个审计操作经模块级辅助函数 `_require_admin`（`audit.py:122`，门在其 `:134`，端点在 `:189`、`:231`、`:263`、`:292`、`:316` 调用）；其余 50 个仅认证），透传 5 个（登录、刷新、登出、健康、指标）；`/docs`、`/redoc`、`/openapi.json` 无认证且无开关（`api_app.py:60` 沿用 FastAPI 缺省）。豁免面常量在 `tests/unit/interfaces/api/test_app.py:156-158`。
3. **认证已是单点**：`get_current_user_dependency`（`src/interfaces/api/auth.py:161-206`）→ `AuthServiceImpl.verify_token`（`src/infrastructure/security/auth_service_impl.py:232-248`，先本地验签再查 Redis 黑名单）。Story 91-3 落地后该签名不变，校验内容改为「验签 → 会话 touch → 角色版本核对」，`TokenPayload` 的角色取自会话快照（`stories/91-3-token-session-lifecycle.md:96`、`:204`）。
4. **`JWTService` 引用禁令**：Story 91-3 AC-7 的架构守护要求 `src/` 内除组合根与 `auth_service_impl.py` 外无文件导入或引用 `JWTService`（`91-3:132`、`:645`）。接口层本就受 import-linter `interfaces-no-infrastructure` 禁令约束——网关既不能也不可直连 `JWTService`。
5. **令牌现状**：HS256 共享密钥，解码显式算法白名单（`src/infrastructure/security/jwt_service.py:69`）；访问令牌声明 `sub/username/roles/iat/exp`（`:95-101`），无 `jti`/`iss`/`aud`/租户声明；`User` 实体无租户字段（`src/domain/entities/user.py`）。
6. **端口有定义无实现**：`APISecurityServicePort`（`src/domain/ports/api_security_service.py:28-99`，四方法：限流/认证/注入检测/安全头）与三个值对象（`src/domain/value_objects/api_security_result.py:11-63`）已存在，但 PortSpec（`src/composition_root.py:791-800`）的 impl 字符串指向从未存在过的类，`resolve("api_security_service")` 抛 `RuntimeError`；契约测试 `tests/contracts/test_port_contract_equilibrium.py:187-195` 在实现缺失时静默 `return`（恒绿）；值对象零单测、零消费方。
7. **端口签名的结构问题**：`validate_api_auth(request: Any)` 与 `add_security_headers(response: Any) -> Any` 把 HTTP 对象透传进领域端口（外部请求适配本属接口层职责）；`AuthValidationResult` 只有 `user_id`，撑不起角色路由；`check_rate_limit(client_id, endpoint="")` 没有「原子消费」语义。
8. **消费关系需勘正**：`create_security_router`（`src/interfaces/api/equilibrium_security.py:160-166`）实际不消费 `APISecurityServicePort`（入参为入侵检测、数据完整性、备份恢复与认证服务）——台账 `7-2-DF3`（`deferred-work.md:461`）「3 个 impl 指向不存在类，挂载即 RuntimeError」的论据与路由的实际依赖不符。另两个幽灵端口 `storage_encryption_service`（`composition_root.py:780-789`）、`container_security_service`（`:802-811`）与本 Story 无关。
9. **接管关系**：Story 1-12 把接口安全实现列为「Subtask 5.24/5.25 BLOCKED，依赖 Epic 13」（`stories/1-12-equilibrium-level-3-compliance.md:714-715`、`:904`、`:912`）。
10. **既有入侵检测不能当阻断控制**：`IntrusionDetectionServiceImpl` 的 SQL 与命令注入正则含 `--`、`#`、反引号（`src/infrastructure/security/intrusion_detection_service_impl.py:34-66`）——实测 `# 2026年战略规划`、`` `npm run build` ``、`SWOT--优势` 均被判注入，而 `cat /etc/passwd | grep root` 漏报；状态为进程内 dict（`:99-101`）。
11. **入站限流、安全头、请求体上限零实现**：仓内只有出站数据源限速（`src/infrastructure/external_services/datasources/sec_edgar_adapter.py:78` 滑动窗口）与告警型请求计数（`intrusion_detection_service_impl.py:83-84`）；`src/` 内 `X-Content-Type-Options`、`Strict-Transport-Security`、`X-Frame-Options`、`CORSMiddleware`、请求体大小限制全部零命中。PRD（`prd.md:1050`、`:1579`）与 `interface-design.md:1510` 要求令牌桶与分层限流，但无任何速率/突发数值；NFR-IF-05「API 速率限制准确率 100%」（`prd.md:2557`）无定义口径。
12. **原子原语只有 Lua**：`L1CachePort.eval(script, keys, args)`（`src/domain/ports/l1_cache.py:100-110`）是端口上唯一的原子执行原语（无 `incr`/`pipeline`/`WATCH`）；实现 `redis_adapter` 为 SINGLETON（`composition_root.py:277-286`）；键须走 `build_key`（`src/infrastructure/storage/redis/key_builder.py:11-22`）。
13. **中间件内抛领域异常会落 500**：异常处理器注册在 FastAPI 应用上（`src/interfaces/api/exception_handlers.py:372-377`），位于用户中间件内层——用户中间件内 `raise` 领域异常由兜底处理器接住，返回 500 `EXCEPTION_999`。网关的拒绝响应必须显式构造。
14. **异常码段**：已占用至 `EXCEPTION_495`，`CODE_RANGES` 的最大业务段为 `"report": (490, 499)`（`src/domain/exceptions/_code_ranges.py:219`，其后只有 `:221` 的 `"fallback": (999, 999)`），`5xx` 段全空；429 只映射了出站语义的 `DataSourceRateLimitError`（`exception_handlers.py:280`），无 411、413 映射；`ServiceUnavailableError → 503` 已存在（`external_exceptions.py:48`、`exception_handlers.py:223`）。`Retry-After` 与 `X-RateLimit-*` 全仓零命中。
15. **交付面现状（存量，台账未登记）**：生产镜像入口判断 `/app/src/app` 不存在后启动 8080 占位服务（`scripts/entrypoint.sh:43-60`，镜像入口 `deploy/docker/dockerfile.app:58`、`:72`）——没有任何交付形态启动 REST 进程；安装包的 Traefik（v3.6）对 sisys 只有一条绑定在会被重定向的 `web` 入口的路由，且应用端口 8080 直接映射到宿主（`delivery/sisys-linux-installer/linux/docker-compose.yml:178`、`:209-210`、`:254-259`，`delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml:8-15`）；k3s 侧应用只有 ClusterIP、无 Ingress，探针路径 `/health`、`/ready`、`/metrics` 与实际端点 `/api/v1/system/health`、`/api/v1/system/metrics` 不一致（`deploy/kubernetes/apps/sisys/base/deployment.yaml:39`、`:47`、`service.yaml:14`）。Kong 零落地。
16. **租户头是纯信任形态**：8 个文档族端点必填直读客户端 `X-Tenant-ID`（`document_upload.py:174`、`:220`、`:266`、`:297`、`:329`、`:384`，`documents.py:130`、`:162`）；JWT 无租户声明——PT-03（`arch-appendix.md:2264`）要求的「网关从 JWT 提取租户再注入」当前无来源可提取。
17. **台账四条前置约束**（`deferred-work.md:515`）：①签发在应用侧，网关只做验签；②登录/刷新/登出透传到应用；③网关验签不替代应用侧吊销校验；④密钥形态与 ADR-010 的签发/验签分层须在本 Story 或 91-3 落档——91-3 已认领分层文本（`91-3:133`、`:464`），密钥形态无人承接。
18. **测试隔离现实**：既有 7 个测试文件调用 `create_app()`（`tests/integration/test_integration_rest_api.py` 17 处、`tests/unit/interfaces/api/test_app.py` 15 处等）；httpx ASGI 传输下网关看到的对端地址恒为 `127.0.0.1`——IP 层限流桶在全量并行下必然互撞；`tests/integration/test_session_middleware_wiring.py:37-56` 用 `/openapi.json` 穿中间件链且不依赖 Redis。
19. **业界现状**：OSS Traefik 的 `rateLimit` 基于令牌桶，但来源判据只能是 IP 或请求头；OSS 无角色路由、注入检测与 JWT 插件（属商业版）；Kong OSS 限流只有滑动/固定窗口（来源见 Dev Notes「最新技术要点」）。
20. **交付形态从未运行过真实应用（安装包）**：Linux 安装包 compose 给应用的环境变量名应用零引用（`DATABASE_URL`、`REDIS_URL`、`QDRANT_URL`、`MINIO_ACCESS_KEY`、`NEO4J_URI`、`SISYS_ADMIN_PASSWORD` 等——除 `NEO4J_PASSWORD`（已被应用读取，`neo4j.py:97`）外，`delivery/sisys-linux-installer/linux/docker-compose.yml:211-228` 的键逐名对 `src/infrastructure/config/` grep 零命中；应用读的是 `POSTGRES_HOST`、`REDIS_HOST`、`QDRANT_HOST`、`MINIO_HOST`、`NEO4J_HOST` 等，键清单见 `.env.example`）；compose 没有 RabbitMQ 服务，而应用启动期无保护地连接它（`src/entrypoints/api_app.py:36-37`、`src/infrastructure/messaging/rabbitmq_publisher.py` 的 `connect`）。三个安装包（Linux、Windows、macOS）是互不复用的独立副本，只有 Linux 版带 Traefik。
21. **镜像本身有三处不一致**：`deploy/docker/dockerfile.app:16` 把运行用户设为 `appuser`，而镜像里只有 `sisys`（`deploy/docker/dockerfile.l1:176-177`）——直接 `docker run` 报 `unable to find user appuser`，k3s 靠 Deployment 的 `runAsUser: 1000` 才起得来；`EXPOSE 8000`（`:65`）与交付面统一使用的 8080 不一致；`HEALTHCHECK` 恒退出 0（`:68-69`）。镜像内 `/app/.venv/bin/uvicorn` 在位，但 `src` 未装入虚拟环境——`import src…` 依赖工作目录 `/app`，启动必须用 `python -m`。
22. **k3s 运行态**（只读查询核实）：default、dev、test、prod 四处的应用 Pod 都在跑占位镜像；全集群没有任何供应用使用的 PostgreSQL/RabbitMQ/Qdrant/MinIO/Neo4j，`sisys-dev` 命名空间没有 Secret，Deployment 只注入 5 个环境变量（`deploy/kubernetes/apps/sisys/base/deployment.yaml:67-77`）；dev 自动同步并自愈——push main 到 Pod 滚动约 15–20 分钟。探针打 `/health`、`/ready`，抓取路径写 `/metrics`（`base/service.yaml:14`、`base/prometheus-servicemonitor.yaml:37`）。
23. **Linux 安装包的入口配置**：Traefik 的应用路由绑定在会被重定向的 `web` 入口，`websecure` 无路由无证书，Dashboard 无路由，容器健康检查打的 `/ping` 未启用（`delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml:2-18`、`docker-compose.yml:192`、`:254-259`）；应用端口直接映射到宿主（`:210`）；安装脚本打印直连地址（`install.sh:577`、`:605`），验证脚本探的是应用不存在的根路径（`tests/verify_install.sh:131`）；`docs/delivery/QUICK_SETUP.md` 是开发者环境搭建指南、`LINUX_INSTALLER.md` 是 DEB/RPM/AppImage 原生打包指南，都不含 compose 安装包的访问地址说明；仓内没有任何测试覆盖 `delivery/`。
24. **认证配置从未被强制**：`AuthConfig.validate()`（`src/infrastructure/config/auth.py:84-103`）在 `src/` 内零调用——`AuthConfig.from_env()` 只在组合根 `auth_service` 工厂被调用一次（`src/composition_root.py:519-520`），不校验即构造 `JWTService`；`JWT_SECRET_KEY` 缺省空串；两种交付形态都不注入该变量。
25. **访问令牌声明不满足 RFC 9068 / RFC 8725**：访问令牌只有 `sub/username/roles/iat/exp`，头是 python-jose 缺省的 `typ: JWT`；校验不检查 `iss`、`aud`、`typ`（`jwt_service.py:47-69`、`:95-103`）；仓内没有第二个令牌生产者或校验者。python-jose 3.5.0 的 `decode(audience=…)` 在令牌缺 `aud` 时放行，且不校验 `typ`。
26. **认证改造的回归面很小**：`tests/unit/infrastructure/security/test_jwt_service.py` 没有对 claims 的精确相等断言或头断言；集成与验收中直签令牌都经真实 `JWTService`；测试环境密钥 80 字符（CI 使用检出的 `.env`）——接线后没有既有用例因密钥长度变红。
27. **同族遗留（不在本 Story 修复，登记 OD-17）**：dev 与 prod 两个 overlay 的 `kustomization.yaml` 各有重复的 `patches:` 键，后者覆盖前者（`dev/kustomization.yaml:38`、`:70`，`prod:38`、`:70`；test 只有一个键，其 Deployment 补丁生效）；ServiceMonitor 不在 kustomization 资源列表且 `matchNames` 与实际命名空间不符（`base/kustomization.yaml:15-20`、`prometheus-servicemonitor.yaml:27-29`）；`deploy/kubernetes/argocd/image-updater-config.yaml:30` 的注释里原有明文镜像拉取令牌（2026-11-30 已由用户删除并改存 Kubernetes Secret，不再列入遗留）；`dockerfile.app:43` 构建期类型检查用了 `--ignore-missing-imports` 并以 `|| echo` 吞掉结果；应用没有首个管理员账号的初始化路径（`SISYS_ADMIN_PASSWORD` 零引用，而安装脚本打印 admin 凭据）；`deploy/kubernetes/k8s/` 下另有两份旧清单（探针 `/health/live`、`/ready`、`/startup`，注解 `/metrics`）同样不在本 Story 范围。
28. **内网客户端地址坍缩（文档审查 Round 1 发现）**：Traefik 缺省不信任客户端发来的转发头（`forwardedHeaders.insecure` 缺省 false；官方文档未写明对不受信的转发头是丢弃还是覆盖），到达应用的 `X-Forwarded-For` 含内网客户端的真实地址；若应用的可信代理列表含全部内网段，该地址会被当作可信代理跳过、解析回退为 Traefik 容器地址——所有内网用户共享一个 IP 桶与一个登录桶。uvicorn 0.24 自带的代理头处理缺省只信 `127.0.0.1`、`FORWARDED_ALLOW_IPS=*` 时取最左地址（`uvicorn/middleware/proxy_headers.py`），与网关解析不得叠加。
29. **安装脚本与镜像的缺口（文档审查 Round 1 发现）**：`install.sh:476-520` 的 `pull_images()` 硬编码拉取 `sisys/app:latest` 且失败即硬退出（`:510-511`），与 `.env` 的仓库和标签无关；安装包与镜像都没有 schema 迁移步骤——REST 启动不建表（`ensure_alembic_migration` 只在 `tests/integration/conftest.py:503`），镜像 `/app` 下没有 `deploy/`（`dockerfile.app` 只 COPY `src`、`configs` 与入口脚本）；alembic 全新库链已修复（`deferred-work.md:65`，2026-10-15），镜像内 `.venv/bin/alembic` 在位。`entrypoint.sh:22` 的 `log_error` 写 stdout，占位端口硬编码 8080（`:59`）。
30. **REST 启动的硬依赖与安装包的端口暴露**：`create_app()` 返回前即解析 `auth_service`（`api_app.py:119`，本 Story 后 fail-fast）与 `exception_metrics`（`:112`）等 6 个端口；lifespan 启动期连接 RabbitMQ，首连失败即退出（`:36-37`、`rabbitmq_publisher.py:45`）；PG、Redis、Qdrant、MinIO、Neo4j 为懒连接。应用只有一条健康路由（`system.py:43-51`）。安装包基础设施服务（Redis、PostgreSQL、Qdrant、MinIO 及 Console、Neo4j）的端口全部发布在宿主全部网卡上（`delivery/sisys-linux-installer/linux/docker-compose.yml:49-50`、`:71-72`、`:98-99`、`:120-122`、`:150-151`），Redis 无密码。
31. **请求体相关的既有契约**：单文件上限 20 GB、分片最大 100 MB（`src/domain/value_objects/upload_limits.py:10`、`:26`）、批量上限 20 GB（`:13`）；分片端点以 multipart 接收 `UploadFile` 并整片读入内存（`document_upload.py:288-320`）；归档写操作的 `evidence_blob` 上限 10485760 字符（`strategic_archive.py:59`，`POST /api/v1/archive/archive` 在 `:360`）。
32. **解析器与契约工具的能力边界**：`uvicorn[standard]` 带 httptools 0.8.0（`pyproject.toml:17`），对请求行与请求头没有长度上限；`ContractGate.check_compatibility` 只在接口类对象不同时才比对方法集（`contract_gate.py:63`）——原位改写 Protocol 必判兼容，且没有快照或命令行入口；`sisys_exception_total` 由 `ExceptionMetricsImpl` 产生，但 `metrics` 端口工厂不聚合它，`/api/v1/system/metrics` 端点不暴露该指标。
33. **测试载体的形态约束**：Starlette 0.37.2 的 `TestClient` 没有 `client` 参数、对端恒为非 IP 的 `"testclient"`，其 `raw_path` 含查询串；httpx 0.27.2 的 `ASGITransport` 缺省对端 `127.0.0.1`、支持 `client=` 参数，`raw_path` 不含查询串；`RoleModel.name` 全库唯一（`src/infrastructure/storage/postgresql/models/role.py:38`），共享库无预置 admin 角色行；pytest marker 只注册到 `AC-9`。
34. **业界口径（一手原文，来源见 Dev Notes「最新技术要点」）**：安全用途的客户端地址只能取可信代理添加的值（MDN `X-Forwarded-For`），「默认信任全部内网段」没有出处；分块传输的长度只能边读边得出（RFC 9112 §6.3），411 是「拒绝无 `Content-Length` 请求」的准确语义（RFC 9110 §15.5.12）；OWASP 的对象级授权是 API1:2023（API3:2023 是对象属性级）。

---

## ✅ Acceptance Criteria 验收标准

### AC-1: 统一入口默认拒绝（路径/方法路由）

**Given** 网关已随应用工厂装配（`create_app()`），请求未携带 Bearer 令牌
**When** 请求任一非透传路径——受保护端点、`/api/v1` 下不存在的路径、`/api/v1` 之外的未知路径
**Then** 网关直接拒绝：401，`error.code = "EXCEPTION_205"`，响应头含 `WWW-Authenticate: Bearer`、`X-Error-Code`、`X-Request-ID`
**And** 请求不触达会话中间件与路由——每请求会话工厂与认证服务均未被调用

**And** 透传面恰为 5 个操作：`POST /api/v1/auth/login`、`POST /api/v1/auth/refresh`、`POST /api/v1/auth/logout`、`GET /api/v1/system/health`、`GET /api/v1/system/metrics`（与 7-2 三态口径一致）；文档端点（`GET /docs`、`/redoc`、`/openapi.json`）在文档开关开启时透传

**验证标准/Validation Criteria:**
- [ ] 运行时路由表逐操作对账：网关路由策略为「透传」的 `/api/v1` 操作集合 == `test_app.py` 的 `_AUTH_EXEMPT_PATHS`（单一事实源，经 import 复用，禁止再抄一份常量）；其余操作全部为「需认证」
- [ ] 401 响应体为统一错误体（`error.code`/`error.message`/`request_id`），与路由级认证失败的响应逐字节相等（同一个 `AuthenticationError` 经两条路径渲染的等值断言）
- [ ] 未知路径对已认证请求仍交由应用处理（应用返回 404）——网关不改变应用的 404 语义
- [ ] 不触达：网关拒绝时下游应用的调用计数为 0（单测）；每请求会话工厂与 `AuthServicePort.verify_token` 的调用计数为 0（单测 + 全量装配的集成用例）

### AC-2: 统一认证（经认证服务单点，每请求一次校验）

**Given** 携带有效访问令牌的请求
**When** 访问受保护端点
**Then** 网关经共享认证依赖（`get_current_user_dependency` 的闭包——Story 91-1 的认证守卫单点）完成认证后放行；认证结果经请求级上下文发布，路由级 `get_current_user` 复用该结果
**And** 访问受保护端点的每个请求，认证服务（`AuthServicePort.verify_token`）恰被调用一次（登录与刷新的处理器自身另行调用，不计入）

**And** 令牌无效、过期、被篡改或已登出吊销 → 网关 401（`EXCEPTION_205`）；登出吊销在应用侧生效，网关不把已吊销令牌当有效；网关不导入、不引用 `JWTService`

**验证标准/Validation Criteria:**
- [ ] `src/` 内除组合根与 `auth_service_impl.py` 外无文件导入或引用 `JWTService`（与 Story 91-3 AC-7 守护同口径；本 Story 新增模块零违例）
- [ ] 全量装配：网关放行后路由处理器取到的 `TokenPayload` 与认证服务返回值为同一对象，`verify_token` 调用计数恰为 1（实例级 `wraps` 断言）；网关提取的令牌串与路由级 `oauth2_scheme` 提取的逐字节相同（`Bearer  x` 等边界输入）
- [ ] 单测：路由级依赖在无网关的隔离应用中仍独立校验——`tests/unit/interfaces/api/test_auth_dependency.py` 既有用例零改动全绿；复用只在「已发布且令牌字符串一致」时发生
- [ ] 真实链：登录 → 登出 → 同一令牌访问受保护端点 401；`tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix` 零改动全绿
- [ ] 透传约束：登录、刷新、登出端点即使携带令牌，网关也不做认证判定（交由应用处理）

### AC-3: 角色路由（粗粒度功能级授权）

**Given** 已认证用户
**When** 访问路由策略要求 `admin` 角色的操作——`/api/v1/audit/**` 的 5 个操作与角色管理写操作（`POST /api/v1/roles`、`PUT`/`DELETE /api/v1/roles/{role_id}`、`POST /api/v1/roles/{role_id}/permissions`、`DELETE /api/v1/roles/{role_id}/permissions/{permission}`）
**Then** 用户不具备 `admin` 角色 → 网关 403（`EXCEPTION_204`，响应不包含所需角色清单与规则细节）；具备 → 放行
**And** 应用侧 handler 内的 admin 门原样保留（纵深防御）；角色判定依据是认证服务返回的 `TokenPayload.roles`，不读令牌原始声明

**验证标准/Validation Criteria:**
- [ ] 对账用例（AST + 运行时路由表；对账域限定 `/api/v1`）：admin 门所辖操作集合——`auth.py` 的 5 个端点函数（函数体内 `has_any_role("admin")`）与经模块级辅助函数 `_require_admin`（`audit.py:122`）把门的 5 个审计端点——== 网关路由表中要求 `admin` 的规则覆盖的操作集合（双向相等）
- [ ] 真实链：普通用户访问 5 个审计操作与 5 个角色写操作全部 403 + `EXCEPTION_204` + `context.stage == "role_routing"`；admin 用户访问审计读端点与角色读端点 2xx
- [ ] 变异实证：移除网关角色路由 → 应用侧门仍返回 403（纵深防御独立成立），但对账用例必红
- [ ] 范围说明：对象级授权（OWASP API1:2023）与对象属性级授权（API3:2023）不在网关，属应用层；50 个「仅认证」端点的角色治理不在本 AC

### AC-4: 分层令牌桶限流

**Given** 网关限流已启用，三层桶——IP 层（除健康、指标与登录/刷新外的全部路由，按客户端地址）、认证端点层（登录与刷新，取代 IP 层，按客户端地址）、用户层（全部已认证路由，按用户标识）
**When** 同一客户端或同一用户的请求速率超过配额
**Then** 超出部分被拒：429，`error.code = "EXCEPTION_501"`，`context` 含 `tier`、`limit`、`retry_after`；响应头含 `Retry-After`（秒）、`X-RateLimit-Limit`、`X-RateLimit-Remaining`、`X-RateLimit-Reset`
**And** 放行响应携带同一组 `X-RateLimit-*` 头（不含 `Retry-After`）；该组头只出现在放行响应与 429 上——401、403、400、411、413、503 等其余拒绝出口不带；健康检查与指标端点豁免限流，也不带
**And** 令牌桶的「校验并消费」是原子操作——多协程并发下放行数恰等于可用令牌数，计数跨 worker 共享（Redis）

**验证标准/Validation Criteria:**
- [ ] 真实 Redis 集成：容量 50、补充速率为每分钟 1 个令牌的全新桶上 200 路并发 `acquire` 恰 50 次放行（`asyncio.gather`）；「读状态 → 补充 → 判定 → 扣减 → 写回」在同一脚本内完成
- [ ] 验收：配额为 N 时百次并发请求恰 N 个 2xx、`100 − N` 个 429（epics 验收条目的「限流测试通过」）；紧配额场景同时把该层补充速率钉为每分钟 1 个令牌——否则请求执行期间的补充会使「恰 N」随耗时漂移
- [ ] 令牌桶语义：桶满后连续放行不超过「容量」次；静置后按速率补充且不超过容量；时钟经构造参数注入，不依赖真实等待；时钟回拨时补充量不出现负数
- [ ] `retry_after_seconds = ceil((1 − 当前令牌数) ÷ 补充速率)`，下限 1（到下一个令牌可用所需的秒数）；`Retry-After` 取该值，因而恒不超过桶回满所需秒数；`X-RateLimit-Reset` 为桶回满时刻的 UTC 纪元秒
- [ ] 同一键被不同策略的调用方使用时互不放大：余量以调用方容量封顶、按调用方速率补充（单测：同一键先以大容量写入，再以小容量获取，放行数不超过小容量）
- [ ] 分层隔离：轮换 `X-Tenant-ID`、`User-Agent`、来源地址等客户端可控头不改变用户层限流桶（PT-15）；同一用户自两个来源地址请求，用户层桶键相同
- [ ] 健康检查 `GET /api/v1/system/health` 与指标端点 `GET /api/v1/system/metrics` 豁免限流
- [ ] 配额经配置可调，缺省值以 ADR-010 修订文本为准；出口 NAT 之后多个用户合并计入同一个地址桶——安装包暴露配额调节键（见 Dev Notes「设计要点」）

### AC-5: 请求校验与注入检测

**Given** 任一经网关的非豁免请求
**When** 命中以下任一情形
**Then** 网关在限流与认证之前拒绝，同一请求以第一个命中的阶段定码：
- 路径不规范（含空字节或控制字符、点段穿越、非法百分号编码，或长度超过上限）→ 400，`EXCEPTION_502`，`context.stage = "path_validation"`
- 请求行（路径 + 查询串）或请求头体量超过模块常量上限 → 400，`EXCEPTION_502`，`context.stage = "request_size"`
- `Content-Length` 超过路由层级的请求体上限 → 413，`EXCEPTION_504`（不读取请求体）
- 不带 `Content-Length` 而以 `Transfer-Encoding` 分块发送请求体 → 411，`EXCEPTION_505`（不读取请求体）
- 路径、查询串或请求头的值命中高置信注入特征 → 403，`EXCEPTION_503`，`context.stage = "injection_detection"`

**And** 路径段里的穿越属路径规范性（400），查询串与请求头里的穿越属注入特征（403）；请求体不参与注入检测；拒绝响应的 `context` 只含 `stage`（413 与 411 另含 `limit`），命中规则与证据片段只进结构化日志（含 `request_id`）

**验证标准/Validation Criteria:**
- [ ] 注入特征集为四类高置信形态：SQL 恒真式与联合查询、脚本标签与事件属性及 `javascript:` 伪协议、命令替换 `$(`…`)`、路径穿越。**反引号不是特征**——Markdown 行内代码在本产品的规划文档与检索词中高频出现（立项事实第 10 条），正则无法区分反引号包裹的是命令还是代码片段
- [ ] 待检目标范围：原始路径（不含查询串）、解码路径、查询串的原始形态与解码形态、除 `Authorization` 与 `Cookie` 外全部请求头的值；查询串按表单规则解码（`+` 视为空格），至多连续解码 2 层；`Cookie` 豁免的依据是应用不从 Cookie 读取业务输入（认证走 Bearer）
- [ ] 体量上限（模块常量，不设环境变量）：请求行 ≤ 8 KiB、请求头 ≤ 100 个且合计 ≤ 16 KiB——先做 O(1) 体量判定，正则只在通过上限的目标上运行；线性性行为锁：8 KiB 对抗串（全引号、全空格、全百分号各一）单目标检测耗时 < 200 ms
- [ ] 请求体上限三层，且不改变应用层既有契约：标准路由 2 MiB；上传路由（单文件上传、分片上传、归档）缺省为 `XLARGE_PART_SIZE` + 1 MiB 封装开销；批量上传缺省为 `MAX_BATCH_SIZE` + 1 MiB——跨层断言见 Task 11；超限 413 且下游应用未被调用
- [ ] 良性语料零误拦：合法路径形态（UUID、ISO 时间、中文与 Markdown 符号 `#`/`--`/反引号/下划线、base64url 片段、JWT 样式的 `Authorization`、含撇号的自然语言查询串）全部不被判注入
- [ ] 恶意语料必拦：四类特征各至少 3 个样本，含 URL 编码与双重编码变体、`+` 空格变体、大小写混淆
- [ ] 既有 `IntrusionDetectionServicePort` 及其实现零改动，不作为网关的阻断控制
- [ ] 注入拦截属纵深防御：应用层参数化查询与 Schema 校验不因本 Story 改变

### AC-6: 客户端身份可信与安全响应头

**Given** 请求经网关
**When** 网关解析客户端地址并返回响应
**Then** 客户端地址按以下规则解析：直连对端不在可信代理列表 → 取直连对端并忽略 `X-Forwarded-For`；在列表内 → 自右向左取第一个非可信地址；链上无非可信地址或解析失败 → 回退直连对端并记 WARNING 日志；IPv4 映射的 IPv6 地址先归一为 IPv4 再判定；IPv6 客户端按 /64 前缀入限流键
**And** 可信代理缺省只含回环地址（`127.0.0.0/8,::1`）——不默认信任任何内网网段；经反向代理到达的部署必须显式配置代理地址，否则内网客户端会被当作可信代理跳过、全部坍缩为代理地址（Linux 安装包见 AC-12）
**And** 每个经网关的响应（含网关自身拒绝的响应）携带 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`；经网关的 `/api/v1/**` 响应（含拒绝响应）未自带 `Cache-Control` 时带 `Cache-Control: no-store`（文档端点除外）；API 响应另带 `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`（文档端点豁免 CSP）；HSTS 仅在开关开启时下发；`X-Request-ID` 由外层 `ExceptionContextMiddleware` 统一追加，网关不自加
**And** 指标端点 `GET /api/v1/system/metrics` 透传但限来源网络（回环与内网地址段，可配置），其余来源 403（`EXCEPTION_204`，`context.stage = "metrics_source_network"`）；网段判定按配置的 CIDR 列表逐项包含判断，不使用 `ipaddress` 的聚合属性
**And** 文档端点随开关（`GATEWAY_DOCS_ENABLED`）启停，关闭时应用工厂不注册文档路由、三个文档路径均 404——网关与应用两层同时生效

**验证标准/Validation Criteria:**
- [ ] 可信代理解析单测（解析函数直测 + `ASGITransport(client=…)` 直设对端）：不可信对端伪造 `X-Forwarded-For` 不生效；可信对端多级链取值正确；链上全部可信回退直连对端；畸形头回退直连对端；非 IP 对端按 `0.0.0.0` 处理且不信任转发头；`::ffff:127.0.0.1` 归一后落在回环网段
- [ ] 伪造 `X-Forwarded-For` 不能产生新的限流桶（不可信对端场景）
- [ ] 安全头断言覆盖放行响应与全部拒绝出口（裸应用单测不断言 `X-Request-ID`）
- [ ] 指标端点：内网来源 200、基准测试保留段（`198.18.0.0/15`）来源 403 + `EXCEPTION_204`；`METRICS_AUTH_ENABLED` 既有配置项零消费的现状不扩大
- [ ] 网关日志与错误响应不含令牌明文、Cookie 与 `Authorization` 值；拒绝日志中的路径与地址截断（路径 ≤ 512 字符）并转义控制字符

### AC-7: 故障语义

**Given** 限流存储（Redis）不可达
**When** 请求到达网关
**Then** 除健康检查与指标端点外的请求返回 503（`ServiceUnavailableError`，`EXCEPTION_303`，`context.component = "rate_limiter_store"`）；行为 fail-closed——无法判定限流的请求不得放行
**And** 健康检查 `GET /api/v1/system/health` 始终 200，指标端点 `GET /api/v1/system/metrics` 仍可抓取——两者都不依赖限流存储

**验证标准/Validation Criteria:**
- [ ] 集成：以环境变量把 Redis 指向本机未监听端口后重建应用（真实客户端，不使用替身）→ 受保护路径 503 + `EXCEPTION_303`，健康检查 200；恢复后自动放行——不重建应用，在原端口起一个转发到真实 Redis 的 TCP 转发器（`asyncio.start_server`）后再次请求得到 200（网关无状态）
- [ ] 认证失败的错误形态由共享认证依赖决定，本 Story 不另行包装
- [ ] 可用性 ≥ 99%（epics）不在单测可证范围——由本 AC 的故障语义（仅限流存储不可达才 fail-closed、健康检查豁免）承载，登记为设计保证

### AC-8: 性能与并发

**Given** 网关已装配，真实 Redis 可用
**When** 测量入口链开销与并发承载
**Then** 200 次已认证请求访问零存储 IO 的端点（`GET /api/v1/auth/me`），入口链（网关 + 会话中间件 + 轻量端点）耗时 P95 < 50 ms（MVP 口径；阈值按 `SISYS_TEST_PARALLELISM` 缩放）；100 路并发已认证请求经完整应用工厂全部得到确定性响应（2xx，无 5xx），连接无泄漏（可观测断言：Redis 连接池的在用连接数回到 0、PG 连接池的检出数回到用例开始前的基线）

**验证标准/Validation Criteria:**
- [ ] 测量对象不含业务存储 IO；采样 `time.monotonic()`，P95 取升序第 ⌈0.95 × N⌉ 个
- [ ] 百并发用例中用户层的容量与每分钟补充量均设为不低于 100，避免与 AC-4 的限流场景互相干扰
- [ ] 时延与并发用例在四目录并行形态下连续 5 次运行无随机失败
- [ ] epics 的「Gateway 路由延迟 P95<50ms」在本 Story 的测量口径为「入口链开销」，与 architecture.md 的 UDMR「路由决策延迟」（NFR-PERF-02）无关

### AC-9: 架构落档、契约与可观测性

**Given** 本 Story 完成
**Then** ADR-010 修订落档：进程内网关与边缘反向代理的职责分层、签发/验签分层、密钥形态、配置字段与缺省值；`docs/api/openapi.yaml` 新增组件级 429/413/411 响应定义与网关说明段（不新增 path/operation）；三个端口的契约测试不再恒真；网关的每次拒绝有一条结构化日志（含 `request_id`、异常码、方法、路径、客户端地址）并计入异常指标

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_port_contract_api_gateway.py`：`api_security_service`（v2.0.0）、`rate_limiter`、`injection_detector` 三端口「已注册 / interface 一致 / lifetime 一致 / 元数据齐备 / resolve 产物公共方法面可调用」五维通过；实现缺失即失败
- [ ] `tests/contracts/test_api_contract_api_gateway.py`：yaml 通过 OpenAPI 3.1 校验；以共享错误响应构造函数对 400/401/403/411/413/429/503 各类异常渲染的响应体符合 `ErrorResponse` schema（零服务依赖）；`Retry-After` 与 `X-RateLimit-*` 响应头逐项断言
- [ ] 异常体系：`poetry run pytest tests/unit/domain/exceptions/ -v` 与 `tests/unit/interfaces/api/test_exception_handlers.py` 全绿；三条红线自查零输出
- [ ] Story 1-12 阻塞项 Subtask 5.24/5.25 就地加注「由 Story 7-3 承接完成」；台账「7-3 立项前置清单」第④条标注密钥形态落档位置
- [ ] 网关拒绝经 `exception_metrics.record_exception` 计数：以替身断言调用时传入新异常类名与码（`sisys_exception_total` 当前未接入 `/api/v1/system/metrics` 端点，经 HTTP 不可见——登记 OD-11）

### AC-10: 令牌与密钥加固

**Given** 应用工厂构造期间解析 `auth_service`（`create_app()` 返回前即触发），且认证配置不完整——密钥缺失、短于 32 字符，签发者或受众为空，或其余既有校验项不过（过期时间、口令策略、锁定时长）
**When** 组合根构造认证服务
**Then** 构造失败并抛 `ConfigurationError`（`EXCEPTION_101`），消息列出全部校验错误项——不再以空密钥签发令牌

**And** 访问令牌携带 `iss`（签发者）与 `aud`（受众），JWT 头 `typ` 为 `at+jwt`；刷新令牌携带 `iss` 与 `aud`（头保持缺省 `typ: JWT`，类型互斥仍由既有的 `type` 声明承担）
**And** 校验从严：`iss` 不符、`aud` 缺失或不符、`typ` 不是 `at+jwt` 的访问令牌一律 401；部署前签发的无 `iss`/`aud` 令牌随之失效

**验证标准/Validation Criteria:**
- [ ] 配置校验只在组合根接线处触发，校验集为 `AuthConfig.validate()` 的全部校验项：`AuthConfig.from_env()` 与 `JWTService` 的直接构造行为不变——既有 22 处 `AuthConfig(…)` 直构与 `test_auth_config.py`「无环境变量返回空密钥缺省」等用例零改动全绿
- [ ] 清空 `JWT_SECRET_KEY` 后 `resolve("auth_service")` 抛 `ConfigurationError`，消息包含全部错误项；配置完整时解析成功
- [ ] `JWT_ISSUER`、`JWT_AUDIENCE` 两个配置键有缺省值（`sisys`、`sisys-api`），空串即校验失败
- [ ] 单测：签发产物的 claims 与头逐一断言；`iss` 不符、`aud` 缺失、`aud` 不符、`typ` 缺失或为其他值四类令牌均被 `verify_token` 拒绝；`aud` 为数组且含配置受众时通过
- [ ] 刷新令牌校验路径（`verify_refresh_token`）行为不变；`verify_token` 恰调用一次 `jwt.decode`、且 `algorithms` 恒为配置的单个算法——两条断言由本 Story 自有用例承载，不依赖 Story 91-3 将删除的 `TestJWTExpiresAt`
- [ ] 范围说明：部分对标 RFC 9068——`client_id` 声明与 RS256 不在本 Story（本仓无 OAuth 客户端概念；密钥形态见 DC-10），`jti` 由 Story 91-3 补（登记 OD-18）

### AC-11: 镜像入口与 k3s 清单口径

**Given** 按本 Story 构建产出的应用镜像
**When** 容器启动
**Then** 入口脚本默认启动 REST 进程（uvicorn 应用工厂，监听 `0.0.0.0:${SISYS_APP_LISTEN_PORT:-8080}`，带 `--no-proxy-headers`——客户端地址解析只在网关实现一处）；带参数时照旧 `exec "$@"`；只有显式设置 `SISYS_ENTRYPOINT_MODE=placeholder` 才启动占位服务（监听同一端口变量）；取值非法时立即以非零退出、在 stderr 说明合法取值——不再依据目录是否存在来猜启动方式
**And** 镜像以数值 UID `1000` 运行（镜像内存在的唯一应用用户），暴露端口与健康检查均为 8080 / `GET /api/v1/system/health`；镜像内带数据库迁移脚本目录（供安装包的一次性迁移服务使用，见 AC-12）
**And** k3s 清单口径对齐：存活与就绪探针、Service 注解、ServiceMonitor 端点、Prometheus 应用任务的指标路径、Deployment 的 `METRICS_PATH` 环境变量全部指向应用真实端点；Deployment 显式设置占位模式——合入后 dev/test/prod 的 Pod 仍保持 Running

**验证标准/Validation Criteria:**
- [ ] 入口脚本行为测试（宿主可直接运行的三条路径）：带参 → 原样执行；占位模式 → 在测试指定的空闲端口起服务、任意 GET 返回 200；非法模式 → 非零退出且 stderr 含合法取值。REST 路径以文本断言锁定命令形态（`python -m uvicorn src.entrypoints.api_app:create_app --factory`、`--no-proxy-headers`、`SISYS_APP_LISTEN_PORT`）；它在最终镜像内是否真正可达，由 AC-12 的实机验收证明（用户裁定：CI 的镜像构建不新增结构冒烟步骤）
- [ ] `bash -n` 覆盖 `scripts/entrypoint.sh` 与安装包的三个 shell 脚本
- [ ] k3s 静态断言（纯 YAML 解析，不依赖 kubectl）：探针路径 == `/api/v1/system/health`、五处指标路径 == `/api/v1/system/metrics`（Service 注解、ServiceMonitor 端点、Prometheus 两个应用任务、Deployment 的 `METRICS_PATH`），均与运行时路由表对账；base Deployment 含占位模式环境变量且 YAML 注释写明移除触发条件；三个 overlay 的 kustomization 无覆盖该环境变量的补丁
- [ ] 三个 overlay（`deploy/kubernetes/apps/sisys/{dev,test,prod}`）的 `kubectl kustomize` 渲染通过且渲染结果保留占位模式环境变量——本机有 kubectl 时执行并留痕（Task 9 的 DoD 证据，不放进四目录回归：CI 工作流不带 kubectl，单元测试里的「无 kubectl 即跳过」等于永不执行的断言）
- [ ] 新清单先于新镜像到达也不会卡滚：占位镜像对任意路径返回 200（`deployment.yaml` 的探针对占位镜像恒通过）
- [ ] 范围说明：应用只有一条健康路由，就绪探针与存活探针打同一端点——限流存储不可达期间 Pod 仍为 Ready 而返回 503，独立的就绪端点归 k3s 运行环境专项（OD-13）；k3s 的 IngressRoute、Secret、依赖服务与内存上限不在本 Story（集群当前没有应用的任何依赖服务——登记 OD-13）

### AC-12: Linux 安装包经 Traefik 可达

**Given** 在一台干净主机上用 Linux 安装包安装，应用镜像取自包含本 Story 改动的 CI 构建
**When** 安装完成
**Then** 全部长驻容器（含新增的 RabbitMQ）健康，一次性迁移容器以退出码 0 结束；`https://<主机名>:<HTTPS 端口>/api/v1/system/health` 返回 200（Traefik 默认自签证书）；以不存在的账号经 Traefik 登录得到 401 + `EXCEPTION_205`（证明数据库链路可用，而非 500）；应用端口不再映射到宿主——`http://<主机>:8080` 不可达
**And** 内网客户端身份正确：Traefik 使用固定网段内的静态地址，应用只信任该地址发来的 `X-Forwarded-For`——两个内网客户端各自独立计数
**And** 安装脚本按 `.env` 的仓库与标签拉取应用镜像，生成不少于 32 字符的 `JWT_SECRET_KEY` 并注入应用；打印的访问地址是经 Traefik 的 HTTPS 地址；文档端点与 Dashboard 缺省关闭
**And** 基础设施端口（Redis、PostgreSQL、Qdrant、MinIO 及其 Console、Neo4j）只绑定宿主回环地址，运维访问经 SSH 隧道——Redis 无密码且持有令牌吊销与限流状态，不得对内网开放；RabbitMQ 不映射宿主端口
**And** 经 Traefik 访问时网关的能力端到端生效（未认证 401、超配额 429 各验证一次）

**验证标准/Validation Criteria:**
- [ ] 运行契约对齐：compose 的应用环境变量逐项使用应用实际读取的键名（映射表见 Dev Notes「设计要点」），取值映射到 compose 内的服务主机名；旧键名（`DATABASE_URL`、`REDIS_URL`、`QDRANT_URL`、`MINIO_ENDPOINT`、`MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY`、`NEO4J_URI`、`NEO4J_USER`、`SISYS_ADMIN_PASSWORD`）零残留
- [ ] 数据库迁移：镜像含 `deploy/postgresql/alembic`；compose 的一次性迁移服务以 `alembic -c deploy/postgresql/alembic/alembic.ini upgrade head` 执行，应用服务在其成功结束后启动；安装脚本以退出码 0 为通过
- [ ] RabbitMQ 服务与应用读取的 `RABBITMQ_HOST`/`PORT`/`USERNAME`/`PASSWORD` 就位；其镜像名与标签、健康检查参数、容器内挂载点与开发 compose 一致；应用 `depends_on` 其健康
- [ ] Traefik：应用路由绑定 `websecure` 并启用 TLS；启用 `ping` 且容器健康检查命令为 `traefik healthcheck --ping`；生产安装包关闭 Dashboard；主机名经 `SISYS_HOST` 可配（缺省 `sisys.local`）
- [ ] 客户端地址：compose 为 `sisys-network` 固定网段（`SISYS_NETWORK_SUBNET`，可配）、Traefik 取静态地址（`SISYS_TRAEFIK_IP`）、网络保持 IPv4；应用环境变量 `GATEWAY_TRUSTED_PROXIES` 恰为该地址；安装脚本在预检阶段核对网段与宿主现有路由不重叠
- [ ] 探针：应用容器健康检查打 `/api/v1/system/health`；安装脚本与验证脚本改探经 Traefik 的健康端点（`curl -k --resolve` 指向宿主地址——`sisys.local` 在多数环境不可解析）；应用健康等待总时长不短于应用容器 `start_period` 加一个 `interval`
- [ ] 镜像拉取：`pull_images()` 的应用镜像名由 `.env` 的 `SISYS_REGISTRY`/`SISYS_IMAGE_PREFIX`/`SISYS_IMAGE_TAG` 组装，清单含 RabbitMQ 镜像；应用镜像拉取失败仍然硬退出
- [ ] 端口暴露：除 Traefik 的 80/443 外，compose 中没有绑定 `0.0.0.0` 的端口映射；`SISYS_APP_PORT` 自安装脚本、compose、`.env.example`、验证脚本全部移除
- [ ] 静态断言（`tests/unit/infrastructure/config/`）：上述每一条都有对应断言，探针路径与运行时路由表对账；三个 shell 脚本 `bash -n` 通过
- [ ] 实机验收（不在四目录回归内）：按 Dev Notes「Linux 安装包实机验收清单」执行并留痕；实机才能确定的取值（启动等待时长、REST 进程内存）以实测为准回写 compose 与脚本

---

## 🏗️ SDD+TDD 融合开发

> ⚠️ **关键约束：** 每个 Task 必须独立完成完整的 TDD 循环（红→绿→重构），禁止将测试编写与代码实现分离到不同 Task。

### SDD 规范定义（Task 0 — 必选前置）

> **执行顺序：** Task 0 必须在所有实现 Task 之前完成。SDD 规范是后续 TDD 测试的输入来源。

#### 领域事件 Schema (Domain Events)
- [ ] 事件定义位于 `src/domain/events/`
- [ ] 使用标准库实现领域事件校验（如 dataclass / Enum / 自定义验证），禁止在领域层依赖 Pydantic
- [ ] 事件命名符合规范（`[Aggregate][EventName]`，如 `UserCreated`）
- [ ] **本 Story 零新增领域事件**：网关拒绝（限流、注入检出等）只落结构化日志与异常指标——限流拒绝是高频事件，事件化会放大 Outbox 与通道压力；既有的 `IntrusionDetectedEvent` 全仓无发布点与消费链路，不在本 Story 接线（登记 OD-11）

#### 数据模型 (Data Models)
- [ ] 模型定义位于 `src/domain/entities/` 或对应层
- [ ] 新增值对象（仅标准库，`frozen dataclass`；包级导出照 `src/domain/value_objects/__init__.py` 既有形态——显式导入并进 `__all__`）：

| 值对象 | 位置 | 字段与校验 |
|--------|------|------------|
| `GatewayRequest` | `src/domain/value_objects/gateway_request.py` | `method`、`raw_path`（未解码，不含查询串）、`path`（已解码，不含查询串）、`client_ip`、`content_length: int \| None`、`chunked: bool`（带 `Transfer-Encoding` 且无 `Content-Length`）、`token: str \| None`、`inspection_targets: tuple[str, ...]`（注入检测目标——由接口层适配器构造并受体量上限约束：原始路径、解码路径、查询串的原始形态与按表单规则解码至多两层的形态、除 `Authorization` 与 `Cookie` 外全部请求头的值）。校验：`method` 属 GET/POST/PUT/PATCH/DELETE/HEAD/OPTIONS，`client_ip` 为合法 IP 地址；违例抛 `EntityValidationError`（242） |
| `GatewayDecision` | `src/domain/value_objects/gateway_decision.py` | `rule_id`、`principal: TokenPayload \| None`、`rate: RateLimitResult \| None`（已认证取用户层结果，未认证取匿名层结果——不存在「取更紧一层」的第二种读法；豁免路由为 None，此时不下发 `X-RateLimit-*`） |
| `TokenBucketPolicy` | `src/domain/value_objects/rate_limit_policy.py` | `refill_tokens_per_second: float`、`capacity: int`；两者必须为正；违例抛 `EntityValidationError` |
| `RateLimitResult`、`InjectionDetectionResult`（既有） | `src/domain/value_objects/api_security_result.py` | 保留并补单测；检出时 `InjectionDetectionResult.severity` 取 `"high"`（既有缺省 `"medium"` 不动）；`AuthValidationResult` 随 `validate_api_auth` 退场而移除（零消费方） |

- [ ] 路由策略模型（纯领域，无 I/O）位于 `src/domain/services/gateway_route_policy.py`：`RouteRule`（规则 ID、方法集、精确路径或路径前缀、访问级别 `PUBLIC`/`AUTHENTICATED`、所需角色、限流层级、请求体上限层级、豁免标记、来源网络限制标记）与 `GatewayRouteTable`（`resolve(method, path)`）。匹配规则：
  - 以**解码后的** `path`（不含查询串）为匹配输入，与应用路由器同源——不得在 `raw_path` 上匹配（`/%61pi/v1/audit/x` 解码后才是审计路径）
  - 前缀以路径段为界：`/api/v1/roles` 命中 `/api/v1/roles` 与 `/api/v1/roles/…`，不命中 `/api/v1/roles-x`
  - 不做尾斜杠与大小写归一：`/api/v1/system/health/`、`/API/V1/…` 落入缺省规则（需认证），属安全方向的偏差
  - 优先级：精确路径 > 更长前缀 > 缺省规则；构造期校验规则 ID 唯一、层级取值合法、同优先级（同为精确路径，或同为前缀且等长）且方法集相交的规则不重叠——缺省规则天然覆盖全域，豁免重叠校验；违例抛 `ConfigurationError`（101）
- [ ] 缺省路由表（唯一事实源，与运行时路由表对账——AC-1、AC-3）：

| 规则 | 匹配 | 访问 | 角色 | 限流层级 | 请求体上限 |
|------|------|------|------|----------|------------|
| `auth-login` | `POST /api/v1/auth/login`、`POST /api/v1/auth/refresh` | 透传 | — | 认证端点层（取代 IP 层） | 标准 |
| `auth-logout` | `POST /api/v1/auth/logout` | 透传 | — | IP 层 | 标准 |
| `health` | `GET /api/v1/system/health` | 透传并豁免全部检查 | — | 豁免 | 豁免 |
| `metrics` | `GET /api/v1/system/metrics` | 透传 + 限来源网络 | — | 豁免（存储故障期间可观测性仍可用） | 豁免 |
| `docs` | `GET /docs`、`/redoc`、`/openapi.json` | 文档开关开启时透传，关闭时 404 | — | IP 层 | 豁免 |
| `admin-audit` | `/api/v1/audit/**`（全部方法） | 需认证 | `admin` | IP 层 + 用户层 | 标准 |
| `admin-roles` | `POST`/`PUT`/`DELETE` 前缀 `/api/v1/roles`（含其自身与子路径，以路径段为界） | 需认证 | `admin` | IP 层 + 用户层 | 标准 |
| `document-upload` | `POST /api/v1/documents`、`PUT /api/v1/documents/chunked/**`（分片上传）、`POST /api/v1/archive/archive`（请求体含最大 10485760 字符的 `evidence_blob`） | 需认证 | — | IP 层 + 用户层 | 上传 |
| `document-batch` | `POST /api/v1/documents/batch` | 需认证 | — | IP 层 + 用户层 | 批量 |
| 缺省 | 其余全部路径与方法（含未知路径） | 需认证 | — | IP 层 + 用户层 | 标准 |

- [ ] 配置（`src/infrastructure/config/gateway.py`，`GatewayConfig`：`frozen dataclass` + `from_env()`，解析失败或取值非正抛 `ConfigurationError`，不带抑制注释；`from_env()` 自带校验，与 `RedisConfig`/`CompressionConfig` 同形态）。环境变量名沿用仓内「大写 + 域前缀」惯例：

| 环境变量 | 缺省值 | 含义 |
|----------|--------|------|
| `GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE` | `600` | IP 层：每分钟补充的令牌数 |
| `GATEWAY_RATE_LIMIT_IP_BURST` | `200` | IP 层：桶容量 |
| `GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE` | `20` | 认证端点层（登录、刷新，按客户端地址）：每分钟补充的令牌数 |
| `GATEWAY_RATE_LIMIT_AUTH_BURST` | `10` | 认证端点层：桶容量 |
| `GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE` | `300` | 用户层（按认证主体）：每分钟补充的令牌数 |
| `GATEWAY_RATE_LIMIT_USER_BURST` | `100` | 用户层：桶容量 |
| `GATEWAY_TRUSTED_PROXIES` | `127.0.0.0/8,::1` | 可信代理的 CIDR 列表（逗号分隔，空串表示不信任任何转发头）——缺省只信回环，不默认信任任何内网网段 |
| `GATEWAY_METRICS_ALLOWED_NETWORKS` | `127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16` | 指标端点允许的来源网络 |
| `GATEWAY_MAX_BODY_BYTES` | `2097152` | 标准路由请求体上限（2 MiB） |
| `GATEWAY_MAX_BODY_BYTES_UPLOAD` | `105906176` | 上传路由请求体上限（`XLARGE_PART_SIZE` 100 MiB + 1 MiB 多部分封装开销） |
| `GATEWAY_MAX_BODY_BYTES_BATCH` | `21475885056` | 批量上传请求体上限（应用层 `MAX_BATCH_SIZE` 20 GiB + 1 MiB） |
| `GATEWAY_MAX_PATH_LENGTH` | `2048` | 路径长度上限 |
| `GATEWAY_HSTS_ENABLED` | `false` | 是否下发 HSTS（TLS 在边缘终止，由部署方显式开启） |
| `GATEWAY_DOCS_ENABLED` | `true` | 文档端点开关（应用工厂与网关两层同时生效） |

- [ ] 认证配置新增两个键（`AuthConfig`）：`JWT_ISSUER`（缺省 `sisys`）、`JWT_AUDIENCE`（缺省 `sisys-api`），空串即校验失败；`.env.example` 认证段同步。新增受校验的加载函数 `load_auth_config()`（`from_env()` → `validate()` → 有错误即抛 `ConfigurationError`），组合根 `auth_service` 工厂改调它
- [ ] 交付面新增运行时变量：`SISYS_ENTRYPOINT_MODE`（镜像入口：缺省启动 REST，`placeholder` 启动占位服务）、`SISYS_APP_LISTEN_PORT`（镜像内 REST 与占位服务的监听端口，缺省 `8080`——不沿用安装包既有的宿主映射端口变量名 `SISYS_APP_PORT`，两者语义不同）、`SISYS_HOST`（Linux 安装包的路由主机名，缺省 `sisys.local`）、`JWT_SECRET_KEY`（安装脚本生成，不少于 32 字符）；安装包另增 `SISYS_NETWORK_SUBNET`、`SISYS_TRAEFIK_IP`（见 Dev Notes「设计要点」）

#### 统一端口定义注册与管理 (Port Contract)
- [ ] 端口契约定义位于 `src/domain/ports` 与 `src/application/ports`
- [ ] 端口注册中心位于 `src/domain/ports/registry.py`，所有端口必须登记为 `PortSpec`
- [ ] 端口实现仅可在 `src/composition_root.py` 统一注册，禁止业务代码直接实例化具体实现
- [ ] 端口解析器位于 `src/domain/ports/resolver.py`，业务代码只通过抽象解析实现
- [ ] 端口契约门禁位于 `src/domain/ports/contract_gate.py`，端口变更必须通过兼容性检查
- [ ] 端口契约测试通过（`tests/contracts/test_port_contract_api_gateway.py`）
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
| `api_security_service`（既有，整改） | v1.0.0 → v2.0.0（方法集整体变更，属不兼容变更，递增主版本——判定由契约测试以冻结的 v1 Protocol 夹具调用 `ContractGate` 完成） | `APISecurityServicePort`（`src/domain/ports/api_security_service.py`） | `APISecurityServiceImpl`（`src/infrastructure/security/api_security_service_impl.py`，新建——即现 PortSpec 已写明的 impl 路径） | SINGLETON | compliance-team（不变） | 网关准入决策：路由策略 → 路径规范性 → 请求体上限 → 注入检测 → 匿名层限流 → 认证 → 用户层限流 → 角色路由 |
| `rate_limiter`（新增） | v1.0.0 | `RateLimiterPort`（`src/domain/ports/rate_limiter.py`） | `RedisTokenBucketRateLimiter`（`src/infrastructure/security/token_bucket_rate_limiter.py`） | SINGLETON | security-team | 令牌桶原子「校验并消费」；经 `redis_adapter` 的 `eval` 执行 |
| `injection_detector`（新增） | v1.0.0 | `InjectionDetectorPort`（`src/domain/ports/injection_detector.py`） | `RegexInjectionDetector`（`src/infrastructure/security/injection_detector_impl.py`） | SINGLETON | security-team | 高置信注入特征检测 |
| `auth_service`（既有，`composition_root.py:515-530`） | 不变（接口不变，实现增强） | `AuthServicePort` | `AuthServiceImpl`（既有；本 Story 改其组合根工厂——经 `load_auth_config()` 受校验加载——与 `JWTService` 的签发、校验） | SINGLETON | security-team | 网关经共享认证依赖消费；Story 91-3 对它的变更（会话记录等）不在本 Story 范围 |
| `redis_adapter`（既有，`:277-286`） | 不变 | `L1CachePort` | — | SINGLETON | — | 令牌桶脚本的执行通道 |
| `exception_metrics`（既有，`:910-918`） | 不变 | `ExceptionMetricsPort` | — | SINGLETON | — | 网关拒绝事件计数（经共享错误响应构造） |

**设计规则 R1–R4 的落点**：R1 领域层统一抽象基础端口——`RateLimiterPort`、`InjectionDetectorPort` 与既有的 `AuthServicePort`、`L1CachePort`；R2 具体应用端口组合基础端口——`APISecurityServicePort` 的实现以构造注入组合两个基础端口（不采用继承：适配器只需要 `evaluate` 一个入口，对外暴露基础端口的方法面没有消费方）；R3 基础设施层实现端口——上表三个实现类，限流后端与检测引擎可替换为同类技术的其他实现；R4 接口层适配——`ApiGatewayMiddleware` 负责 HTTP 与领域值对象的转换、拒绝响应与响应头的格式化，不含策略与算法。

**`APISecurityServicePort` 方法契约（v2.0.0）**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def evaluate(request: GatewayRequest, authenticate: TokenAuthenticator) -> GatewayDecision` | 对一个入口请求做完整准入判定 | `TokenAuthenticator = Callable[[str], Awaitable[TokenPayload]]`——由 `api_gateway_wiring()` 构造：`authenticate(token)` ≡ 以显式实参调用共享认证依赖的闭包 `await get_current_user(token=token)`（`get_current_user_dependency(auth_service)` 的返回值；显式传参即绕过其 `Depends(oauth2_scheme)` 缺省值，闭包体零改动）。仅当路由策略要求认证时调用，且每个请求至多一次；`authenticate` 抛出的领域异常原样上抛（不包装、不吞）；拒绝一律 `raise` 领域异常（见「领域异常契约」）；全部通过返回 `GatewayDecision` |

- 阶段顺序是实现契约（Task 6 以调用顺序断言锁定）：路由策略判定 → 路径规范性 → 请求体上限（声明的长度超限 → 413；分块传输 → 411）→ 注入检测 → 匿名层限流（按路由层级取认证端点层或 IP 层）→ 认证 → 用户层限流 → 角色路由。纯计算的校验与检测先于任何存储往返；匿名层限流先于认证（身份不明的洪峰在认证之前被卸载）
- 健康检查与指标端点规则豁免除「路由策略判定」外的全部阶段（指标端点的来源网络判定除外）
- 透传规则不调用 `authenticate`

**`RateLimiterPort` 方法契约**

| 方法 | 语义 | 原子性要求 |
|------|------|------------|
| `async def acquire(bucket_key: str, policy: TokenBucketPolicy) -> RateLimitResult` | 从桶中消费一个令牌并返回剩余与重置信息 | **单次 Redis 往返**（Lua 脚本：读状态 → 按流逝时间补充 → 判定 → 扣减 → 写回，不可分割；禁止 Python 侧先读后写） |

- 返回值：`allowed`、`remaining`（向下取整）、`limit`（=容量）、`reset_at`（桶回满时刻，ISO 8601 UTC）、`retry_after_seconds`（见 AC-4 的定义式；放行时 0）
- 数值表示：令牌余量是小数，而 Redis 把 Lua number 转成整数回复（小数部分被丢弃）、`redis.call('SET', k, 49.7)` 会存成 `49.700000000000003`——余量与时间戳一律以十进制字符串存储与返回（`string.format('%.17g', …)`），脚本只回复整数与字符串
- 同一键被不同策略的调用方使用时互不放大：余量以调用方容量封顶、按调用方速率补充
- 时间：限流器以构造参数注入时钟（`clock: Callable[[], datetime]`，缺省本机 UTC），脚本内的时间由调用方传入——这是为了时钟可注入、可测试的设计选择（Redis 7.0 起效果复制下脚本内 `TIME` 亦可用），与 Story 91-3 同口径；脚本对流逝时间取 `max(0, now − last)`，保证时钟回拨不产生负补充
- 键：`build_key("gateway_ratelimit", "<层级>:<身份>")`（如 `sisys:gateway_ratelimit:user:<uuid>`、`sisys:gateway_ratelimit:ip:<地址>`、`sisys:gateway_ratelimit:auth:<地址>`；IPv6 地址取 /64 前缀）；过期时间 = `ceil(容量 ÷ 补充速率) + 1` 秒
- 执行通道：`L1CachePort.eval`（EVAL）——端口没有 `evalsha`，脚本随每次请求传输；改用脚本 SHA 缓存属 `L1CachePort` 的扩展，不在本 Story
- 存储不可达：原异常上抛，由 `APISecurityServiceImpl` 转为 `ServiceUnavailableError`

**`InjectionDetectorPort` 方法契约**：`async def inspect(targets: tuple[str, ...]) -> InjectionDetectionResult`——对每个目标串匹配高置信特征，首个命中即返回 `detected=True`、`injection_type`（`sql`/`xss`/`command`/`path_traversal`）与 `severity="high"`；`original_input` 截断至 200 字符（日志注入与体积防护）；检出即拒，不做清洗放行（`sanitized_input` 置空）。解码（查询串按表单规则、至多两层）由适配器在构造 `inspection_targets` 时完成，检测器只做匹配。

#### 领域异常契约 (Domain Exception Contract)

> **原则：** 异常是领域契约的一部分。本 Story 新增/修改的领域异常必须在 Task 0 中完成设计，禁止在实现 Task 中临时定义。
> **适用范围：** 本清单仅针对定义在 `src/domain/exceptions/` 下、继承自 `DomainError`（别名 `BaseException`）的**领域异常**。
> **不在本清单范围：** FastAPI/Pydantic 框架原生异常、第三方 SDK 原始异常（由 `ErrorMapper` 映射）。
> **禁止 `raise ValueError`：** 所有验证失败均使用领域异常体系。
> 完整检查清单与全量异常分类详见 [`sisys-uni-exception-design.md §3.12`](../../../docs/architecture/sisys-uni-exception-design.md#312-异常注册检查清单)。

- [ ] 归属模块与基类 — 新增子域 `gateway`（编码范围 500–509，本 Story 占用 500–505）；基类按语义选 `BusinessException`——网关拒绝是「调用方的请求不被接受」，不是基础设施故障：

| 异常 | code | 父类 | HTTP | 触发场景（本 Story） | `context` |
|------|------|------|------|----------------------|-----------|
| `GatewayError` | `EXCEPTION_500` | `BusinessException` | 400 | 网关拒绝的兜底父类（不直接抛出） | — |
| `GatewayRateLimitedError` | `EXCEPTION_501` | `GatewayError` | 429 | 超出令牌桶配额 | `tier`、`limit`、`retry_after` |
| `GatewayMalformedRequestError` | `EXCEPTION_502` | `GatewayError` | 400 | 路径不规范或超长（`stage="path_validation"`）；请求行或请求头体量超限（`stage="request_size"`） | `stage` |
| `GatewayInjectionDetectedError` | `EXCEPTION_503` | `GatewayError` | 403 | 注入特征命中 | `stage="injection_detection"` |
| `GatewayPayloadTooLargeError` | `EXCEPTION_504` | `GatewayError` | 413 | 声明的请求体长度超过路由层级上限 | `stage="body_size_limit"`、`limit` |
| `GatewayLengthRequiredError` | `EXCEPTION_505` | `GatewayError` | 411 | 分块传输的请求体（带 `Transfer-Encoding`、无 `Content-Length`）——长度只能在读取中得知，无法在读取前判定大小，按 RFC 9110 §15.5.12 拒绝 | `stage="body_size_limit"`、`limit` |

复用的既有异常（不新增同义异常）：

| 场景 | 异常（既有） | HTTP | `context` |
|------|--------------|------|-----------|
| 网关认证失败（由共享认证依赖抛出） | `AuthenticationError`（`EXCEPTION_205`，`business_exceptions.py:45`） | 401 | 由认证依赖决定 |
| 角色路由拒绝、指标端点来源网络拒绝 | `PermissionDeniedError`（`EXCEPTION_204`，`:38`） | 403 | `stage="role_routing"` / `"metrics_source_network"` |
| 限流存储不可达 | `ServiceUnavailableError`（`EXCEPTION_303`，`external_exceptions.py:48`） | 503 | `component="rate_limiter_store"` |
| 文档端点已关闭 | `NotFoundError`（`EXCEPTION_202`，`business_exceptions.py:24`） | 404 | — |
| 配置项非法、路由表非法、认证配置不完整（启动期） | `ConfigurationError`（`EXCEPTION_101`） | — | 全部错误项 |
| 值对象不变量违例 | `EntityValidationError`（`EXCEPTION_242`） | — | — |

- [ ] 唯一编码分配 — `5xx` 段当前全空（已占用至 `EXCEPTION_495`；`_code_ranges.py:219` 的 `"report": (490, 499)` 是最大业务段，其后只有 `:221` 的 `"fallback": (999, 999)`）；开段先例见 `_code_ranges.py:133-135`、`:170-175`；实现后运行 `grep -rn "EXCEPTION_5[0-9][0-9]" src/domain/exceptions/` 确认仅上述六类
- [ ] 构造器参数设计 — `context` 键固定为上表取值；网关异常不携带令牌、凭证或完整请求头
- [ ] 消息安全性审查 — 默认消息面向调用方（"Too many requests"、"Malformed request"、"Request blocked by security policy"、"Request body too large"、"Length required"）；注入检出的命中规则与证据片段只进日志，不进响应
- [ ] 编码注册 — `_code_ranges.py` 的 `CODE_RANGES` 增 `"gateway": (500, 509)`、`_CLASS_TO_SUBDOMAIN` 登记六类；`tests/unit/domain/exceptions/test_code_ranges.py:125-166` 的 `allowed_child_parent_subdomains` 增 `("gateway", "business")`（按该用例算法非必需，为一致性而加）；同步 `sisys-uni-exception-design.md` §3.3.2 的两处（「完整编码分配表」与「子域编码范围约束」）、§3.7 错误码注册表与 §3.12 A1 的模块清单
- [ ] 导出完整性 — 模块 `__all__` + 包 `__init__.py` 导入与归类 + `EXCEPTION_HTTP_MAP` 六条显式映射；`tests/unit/interfaces/api/test_exception_handlers.py:227-394` 的 `expected_types` 精确集合同步（含顶部 import）
- [ ] 测试覆盖 — 构造/`to_dict()`/HTTP 映射/编码唯一性 + 子域范围测试全部通过：
    - `poetry run pytest tests/unit/domain/exceptions/ -v`（含 `test_error_code_uniqueness.py` + `test_code_ranges.py`）
    - `poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`
- [ ] BDD 验收场景 — 异常路径的 Gherkin 场景纳入 Edge Cases（见下方「验收标准 Gherkin」）

#### API 契约 (API Contract)
- [ ] 遵循 OpenAPI 标准的 API 契约定义位于 `docs/api/openapi.yaml`
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_api_gateway.py`——只做 yaml 与进程内可构造响应的断言，不依赖任何真实服务：`tests/contracts/` 既有的 `test_api_contract_*.py` 全部是 yaml 消费型或隔离应用行为型，本 Story 不在该目录引入真实 Redis/PG 依赖）
- [ ] API 版本管理正确（`/api/v1/[resource]`）
- [ ] 不新增 path/operation（遵守 7-2 的约束性声明「7-3 Gateway 不扩契约」，`stories/7-2-rest-api-interface.md:260`）；新增 `components.responses`：`RateLimited`（429）、`PayloadTooLarge`（413）、`LengthRequired`（411）、`GatewayForbidden`（403，注入拦截）、`GatewayBadRequest`（400，路径不规范或请求体量超限），响应体均引用既有的 `ErrorResponse`（`openapi.yaml:2752`）；`info.description` 增「网关统一入口」说明段（四项能力、透传面、请求体三层上限与分块拒绝、429 与 `Retry-After`、`X-RateLimit-*` 的含义）
- [ ] 不逐操作挂 429/413 响应引用——60 个受保护操作逐一改写收益低且扰动既有对账用例，登记 OD-5
- [ ] `Bearer` 安全方案（`openapi.yaml:3454-3458`）的描述补充令牌形态（访问令牌 `typ=at+jwt`，携带并校验签发者与受众）；`OAuth2` 方案不动（授权码流程未实现，归宿 OD-5）
- [ ] 向后兼容（epics「接口兼容性测试」的承载位）：不新增 path/operation，既有 `TestRuntimeOpenApiReconciliation` 的对账域不变；`api_security_service` 以冻结的 v1 Protocol 夹具经 `ContractGate` 判定为不兼容并递增主版本（Task 2）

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
- 禁止导入：包括但不限于 langgraph, prefect, fastapi, pydantic, sqlalchemy, typer, redis, qdrant, minio, neo4j, aio_pika, litellm, instructor, requests, httpx, docker, psycopg2

**依赖方向矩阵**
| 起点 \ 终点 | domain | application | interfaces | infrastructure |
|--------------------|--------|-------------|------------|----------------|
| **domain** | — | ✗ 禁止 | ✗ 禁止 | ✗ 禁止 |
| **application** | ✓ 允许 | — | ✗ 禁止 | ✗ 禁止 |
| **interfaces** | ✓ 允许 | ✓ 允许 | — | ✗ 禁止 |
| **infrastructure** | ✓ 允许 | ✓ 允许 | ✗ 禁止 | — |

> 本 Story 的落点：三个值对象、路由策略模型、三个端口 Protocol 与网关异常族在 **domain**；限流器、注入检测器、网关服务三个实现与配置在 **infrastructure**；网关中间件、认证上下文、认证依赖复用分支与错误响应构造在 **interfaces**；挂载与接线在 **entrypoints** 与组合根。`src/application/` 零改动（网关准入是无业务状态的入口决策，不设用例类）。两条落点纪律：interfaces 层不 import `GatewayConfig`（`interfaces-no-infrastructure` 是传导禁令，类型注解与 `TYPE_CHECKING` 导入都算——`config` 以不透明对象承接）；domain 新增文件的 docstring 与注释不得出现 `import src.infrastructure` 字样（`tests/unit/architecture/test_sqlalchemy_architecture.py:38` 对 `src/domain/**/*.py` 做全文子串扫描）。

#### 验收标准 Gherkin (Acceptance Tests)
- [ ] 功能测试文件：`tests/acceptance/test_acceptance_api_gateway.feature`
- [ ] 步骤实现文件：`tests/acceptance/test_acceptance_api_gateway.py`
- [ ] 业务方评审通过
- [ ] 所有场景覆盖（Happy Path + Edge Cases）

**验收场景（29 个：27 个功能与异常场景 + 2 个收尾场景；场景名为中文，逐字用于绑定）**

| 场景名（中文，逐字用于绑定） | 类型 | 对应 AC | 说明 |
|------------------------------|------|---------|------|
| 未携带令牌请求受保护端点被网关拒绝 | Happy Path | AC-1 | 401 + `EXCEPTION_205` + `WWW-Authenticate`/`X-Error-Code`/`X-Request-ID` |
| 未知路径未认证被拒而已认证交由应用处理 | Edge | AC-1 | `/api/v1/not-exist`：无令牌 401；有令牌 404（应用的 404 语义保留） |
| 登录刷新登出与存活探测经网关透传 | Happy Path | AC-1 | 透传面逐个可达：登录 200、刷新 200、登出 204、健康 200 |
| 登录换取令牌经网关访问受保护端点 | Happy Path | AC-2 | `GET /api/v1/auth/me` 200 且返回当前用户 |
| 伪造与过期令牌被网关拒绝 | Edge | AC-2 | 以另一密钥签发的令牌、过期令牌各一次 → 401（只翻改字符的样本会先被规范编码校验拦下，测不到验签） |
| 登出后令牌经网关同样失效 | Edge | AC-2 | 登出 → 同一令牌 401（应用侧吊销经认证服务生效） |
| 透传端点携带无效令牌仍交由应用处理 | Edge | AC-2 | 登录端点带伪造 Bearer → 仍 200 |
| 普通用户访问管理面被网关拒绝 | Happy Path | AC-3 | 5 个审计操作 + 5 个角色写操作 → 403 + `EXCEPTION_204` + `context.stage == "role_routing"`（应用侧的 admin 门同样给 403 + 204 但不带 `stage`——只有带 `stage` 才证明是网关出口） |
| 管理员用户访问管理面被放行 | Happy Path | AC-3 | 审计读端点与角色读端点 2xx |
| 超出配额的请求被限流并返回重试信息 | Happy Path | AC-4 | 用户层容量 5、每分钟补充 1 个令牌：8 次请求，5 次 2xx、3 次 429；429 带 `Retry-After` 与 `X-RateLimit-*` |
| 并发百次请求恰放行配额数 | Edge | AC-4 | 用户层容量 20、每分钟补充 1 个令牌：`asyncio.gather` 100 路并发，恰 20 个 2xx、80 个 429 |
| 更换客户端可控头不能绕过限流 | Edge | AC-4 | 轮换 `X-Tenant-ID`、`User-Agent`、来源地址 → 用户层配额仍然生效（PT-15） |
| 登录端点按更严配额限流 | Edge | AC-4 | 认证端点层容量 3、每分钟补充 1 个令牌：以无效刷新令牌请求刷新端点 4 次，前三次到达应用（应用的 401 + `EXCEPTION_205`），第四次是网关的 429 + `EXCEPTION_501` |
| 存活探测不受限流影响 | Edge | AC-4 | 同一来源的 IP 桶打满后健康检查与指标端点仍 200 |
| 注入特征请求被网关拦截 | Happy Path | AC-5 | SQL 注入、XSS、查询串中的路径穿越、`$(...)` 命令替换各一 → 403 + `EXCEPTION_503`（穿越样本放在查询串——路径段里的穿越先被路径规范性判 400） |
| 合法业务请求不被注入检测误拦 | Happy Path | AC-5 | 含中文、Markdown 符号（含反引号）、UUID 的查询串与路径正常到达应用 |
| 不规范路径被网关拒绝 | Edge | AC-5 | 编码点段、空字节、超长路径 → 400 + `EXCEPTION_502` |
| 超过上限的请求体被网关拒绝 | Edge | AC-5 | 标准路由 3 MiB 请求体 → 413 + `EXCEPTION_504` |
| 以分块方式发送的请求体被网关拒绝 | Edge | AC-5 | 无 `Content-Length`、带 `Transfer-Encoding` 的请求 → 411 + `EXCEPTION_505`，下游应用未被调用 |
| 可信代理解析决定客户端身份 | Edge | AC-6 | 回环对端 + 两个不同的转发地址：各自独立计数；不可信对端（直设来源地址）带转发头：转发头被忽略、请求落在同一桶 |
| 响应携带安全头与请求标识 | Happy Path | AC-6 | 放行响应与各拒绝响应的安全头逐项断言 |
| 指标端点仅限内网来源 | Edge | AC-6 | 内网来源 200；基准测试保留段来源 403 |
| 文档端点随开关启停 | Edge | AC-6 | 开启时 `/openapi.json` 200；关闭时三个文档路径 404 |
| 限流存储不可达时除存活探测与指标端点外一律拒绝 | Edge | AC-7 | Redis 指向本机未监听端口后重建应用：受保护路径 503 + `EXCEPTION_303`，健康检查 200 |
| 百并发已认证请求全部成功 | Happy Path | AC-8 | 用户层配额不低于 100：100 路并发全部 200 |
| 访问令牌携带签发者与受众且被校验 | Happy Path | AC-10 | 真实登录后读取访问令牌的 claims 与头（`jose.jwt.get_unverified_claims` / `get_unverified_header`——带 `aud` 的令牌不能经不带 `audience` 的 `jwt.decode` 读取）：`iss`、`aud`、`typ=at+jwt` 逐一断言；以另一受众签发的令牌访问受保护端点 → 401 |
| 认证配置不完整时应用拒绝启动 | Edge | AC-10 | 以 `monkeypatch.delenv` 清空 `JWT_SECRET_KEY` 并清 resolver 缓存后 `create_app()` 抛 `ConfigurationError`（`EXCEPTION_101`）；还原并清缓存后正常 |
| 源码交付完成清单确认 | 收尾 | 全部 | 新增（Task 12） |
| 测试交付完成清单确认 | 收尾 | 全部 | 新增（Task 12） |

**验收测试编写规范（R6：形式严格对齐 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 与 `.py`）**
- feature 文件：首行 `# language: zh-CN`；`功能:` + 三行「作为 / 我想要 / 以便」；`背景:`；按 AC 分节，用 `# ====` 横幅注释加 `# AC-n: 标题`；场景标题为中文短句，不带 AC 前缀；步骤文本为纯中文业务语言，无引号字面量、无参数化
- 步骤绑定：只用 `@scenario("test_acceptance_api_gateway.feature", "场景名")` 显式绑定（与模板一致），禁用 `scenarios()`——同文件两者并存会使每个场景被收集并执行两遍；加一条对账用例「feature 场景数 == `@scenario` 绑定数」（模板自身 feature 写了 30 个场景而 `.py` 只绑定 17 个——只取其形，不取其瑕；该对账形态在仓内无先例，属本 Story 新增）。不使用 pytest marker（`AC-10`~`AC-12` 未在 `pyproject.toml` 注册，`--strict-markers` 下使用即报错）
- 步骤实现：所有步骤写真实断言，禁止 `pass` 占位、禁止只把条件字符串写进上下文；状态码写成独立步骤（如 `@then("响应状态码为 429")`），错误体断言 `error` 下的 `code`/`message`/`context` 三字段与 `request_id`
- 事件循环与清理：沿用 7-2 REST 验收的纪律——文件级共享事件循环（`tests/acceptance/test_acceptance_rest_api.py:60-68`）、setup/teardown 双清 resolver 缓存（`:71-89`）、`context` 夹具与「清理登记先于断言」的逆序清理链（`:92-138`）。这些是模块私有函数，照写最小必要子集，不改 7-2 既有文件
- 并发与分组：文件级 `pytestmark = pytest.mark.xdist_group("blm-planning-perf")`（与 7-2 REST 验收同组——该文件 `:50` 的组串行纪律及其 `:45-49` 的入组原因同样适用于本文件：每场景全量重建 `create_app()` 并真实登录）；需要 Redis 的场景挂 `redis` marker（「限流存储不可达」「认证配置不完整」两个场景除外）；Redis 不可达的动态跳过先例见 `tests/acceptance/test_acceptance_pdf_report.py:498`
- HTTP 调用：`httpx.AsyncClient` + `ASGITransport`（`:435-457` 的 `_http` 先例，增加可选的 `client` 参数），不使用 `TestClient`
- 真实服务：应用经 `create_app()` 全量装配（`:460` 的 `_real_app` 先例）；令牌经真实登录取得（直建用户行 → `POST /api/v1/auth/login`）；Redis、PG 不可达时 `pytest.skip()` 动态跳过；全程不使用替身
- 身份隔离：客户端地址一律取基准测试保留段 `198.18.0.0/15`（16 位空间）内每场景随机选取的唯一地址——不可信分支经 `ASGITransport(client=("<地址>", 0))` 直设对端，可信代理分支用回环对端并在 `X-Forwarded-For` 里带该地址；不用 `203.0.113.0/24` 的确定性分配（cr.yaml 双进程锁步时同一场景在两个进程共用同一地址与 Redis 键）。场景 setup 先按精确键名删除本场景的限流键，收尾再删；禁止模式删除
- 配额隔离：紧配额场景以 `monkeypatch.setenv` 同时钉该层的容量与「每分钟 1 个令牌」的补充速率（其余两层取测试宽松值），重建应用前清 resolver 缓存，使网关服务单例按新配置重建
- 测试用户：普通用户建真实用户行并真实登录；admin 用户取「真实用户行 + 真实 `JWTService` 签发的 `roles=["admin"]` 令牌」——共享库无预置 admin 角色行而角色名全库唯一，并行用例各自建、删同名角色会互相干扰（`tests/integration/test_integration_rest_api.py:307-320` 的 `_admin_headers` 先例）；校验链（验签/过期/黑名单/角色路由）全为真实路径。Story 91-3 落地后角色取自会话快照，届时由其回归面承接本文件

**BDD 步骤实现约束：**
- 步骤函数使用 `event_loop.run_until_complete()` 运行 async 测试
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- **Edge Cases 必须包含异常路径** — 每个资源端点的 Gherkin 场景至少覆盖：资源不存在（404）、权限不足（403）、资源冲突（409），响应体验证 `error.code` + `error.message` + `request_id`。本 Story 不新增资源端点：404 语义由「未知路径已认证交由应用」与「文档端点随开关启停」场景覆盖，403 由角色路由、注入拦截与指标来源网络场景覆盖；网关的 11 类出口（放行、400、401、403、404、411、413、429、503，其中 403 以 `context.stage` 区分角色路由、注入拦截与指标来源网络三种来源）各有端到端场景

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕
- [ ] Gherkin 验收测试已编写，运行确认失败（红阶段验证——新场景因行为未实现而红；不得因 ImportError 连坐）
- [ ] 规范文档通过人工评审或自动化校验
- [ ] **链路接线断言清单**已定义（Epic 4 回顾行动项 7.1-1）——逐项列出并在 Task 11 以测试锁定：

| 组件 | 接线断言 |
|------|----------|
| `rate_limiter`、`injection_detector` | 组合根 `register_port` 注册；`resolve()` 返回实现类实例，限流器持有 SINGLETON `redis_adapter` |
| `api_security_service` | 注册块（`composition_root.py:791-800`）版本 v2.0.0、lambda 工厂注入两个基础端口与 `GatewayConfig`；`resolve()` 成功——幽灵端口清零 |
| 网关中间件 | `api_app.py` 在 `:66` 与 `:67` 之间挂载；`app.user_middleware` 层序 ExceptionContext → ApiGateway → Session；接线函数返回时不触发 resolve（`create_app()` 在 bootstrap 之前可调用——`tests/unit/interfaces/api/test_app_lifespan.py:163-172` 以封闭字典替换 `resolve`，是惰性的现成哨兵） |
| 认证结果复用 | `auth.py` 的 `get_current_user` 复用分支（`auth.py:194-195` 之后）；`authenticate` 以该闭包显式传参构造；`test_auth_dependency.py` 既有用例零改动 |
| 错误响应构造 | `build_domain_error_response` 被 `ExceptionHandlers._handle_exception` 与网关中间件共同使用（处理器自身的 `_record` 随之迁入共享函数，不双计） |
| 拒绝指标 | 网关拒绝经 `exception_metrics.record_exception` 计数（以 `Mock(spec=ExceptionMetricsPort)` 做行为断言——该方法是同步方法） |
| 测试环境缺省 | pytest 进程内 `GatewayConfig.from_env()` 的三层配额为宽松值（回归锁） |
| `auth_service` 配置校验 | 组合根工厂经 `load_auth_config()` 构造（不再直接 `AuthConfig.from_env()`）；清空密钥后解析即抛 `ConfigurationError`（Task 8、Task 11） |
| 镜像入口与 k3s 过渡 | `scripts/entrypoint.sh` 三条启动路径；`base/deployment.yaml` 含 `SISYS_ENTRYPOINT_MODE=placeholder` 与移除触发条件注释（Task 9） |
| Linux 安装包运行契约 | compose 应用环境变量键集合 == 映射表；RabbitMQ 服务与 `depends_on`；一次性迁移服务；路由标签 `websecure` + `tls`；应用服务无宿主端口映射；基础设施端口只绑回环（Task 10） |

---

### TDD 循环约束（适用于每个 Task）

> **每个 Task 必须依次执行以下步骤，禁止跳过或颠倒顺序：**

| 阶段 | 动作 | 完成标志 |
|------|------|----------|
| **🔴 红** | 根据 SDD 规范编写失败测试 | `pytest` 运行失败，且失败原因符合预期 |
| **🟢 绿** | 编写最小实现让测试通过 | `pytest` 全部通过 |
| **🟡 变异** | 对新行为契约的断言做突变注入-还原实证（Epic 4 回顾行动项 7.1-2） | 改坏生产代码 → 测试红 → 还原 → 绿（证明断言活着） |
| **🔄 重构** | 优化代码（保持测试通过） | `ruff check` + `mypy` + `pytest` 全部通过 |

**禁止行为：**
- ❌ 先写代码后写测试（违反 TDD 测试先行原则）
- ❌ 将测试编写集中到最后一个 Task（违反 TDD 小步快跑原则）
- ❌ 跳过红阶段验证（未确认测试失败就直接写实现）
- ❌ 跳过变异实证（新断言未经突变验证即视为不可信——Epic 4 教训：8/13 Story 存在恒真断言）

---

### 测试分类与归属

> **明确区分 TDD 单元测试 与 SDD 架构验证测试，避免混淆。**

| 测试类型 | 归属 | 验证内容 | 测试文件 | 对应 Task |
|---------|------|----------|----------|-----------|
| **TDD 单元测试** | 网关异常族 | 构造/默认消息/`context`/`to_dict()`；HTTP 映射（含 411）；`Retry-After` 通用规则；共享错误响应构造对既有异常逐字段零变化 | `tests/unit/domain/exceptions/test_gateway_exceptions.py`、`tests/unit/interfaces/api/test_exception_handlers.py` | Task 1 |
| **TDD 单元测试** | 值对象与路由策略 | `GatewayRequest`/`TokenBucketPolicy` 校验；既有两个结果值对象；规则优先级、解码路径匹配、段边界、缺省规则、构造期校验 | `tests/unit/domain/value_objects/test_gateway_request.py`、`test_token_bucket_policy.py`、`test_api_security_result.py`、`tests/unit/domain/services/test_gateway_route_policy.py` | Task 2 |
| **TDD 契约测试** | 端口契约变更判定 | 冻结的 v1 夹具经 `ContractGate` 判定为不兼容；v2 方法集；注册表版本 | `tests/contracts/test_port_contract_api_gateway.py` | Task 2 |
| **TDD 单元测试** | 配置 | 14 个环境变量的解析、缺省值与非法取值；pytest 进程宽松缺省回归锁 | `tests/unit/infrastructure/config/test_gateway_config.py` | Task 3 |
| **TDD 单元测试** | 令牌桶限流器 | 令牌桶语义（容量、补充、拒绝时的 `retry_after`）、时钟注入与回拨钳制、键名与过期时间、数值以字符串往返、按调用方容量封顶、存储异常上抛；Lua 经 fakeredis（`lupa` 已在依赖中；`decode_responses=True` 与生产一致）执行——脚本的行为分支以用例枚举覆盖（脚本是字符串常量，coverage 测不到） | `tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py` | Task 4 |
| **TDD 单元测试** | 注入检测器 | 良性语料零误报、恶意语料必检、证据截断、线性性行为锁 | `tests/unit/infrastructure/security/test_injection_detector.py` | Task 5 |
| **TDD 单元测试** | 网关服务 | 八阶段顺序与各阶段拒绝（含 413/411）、健康豁免、透传不认证、`authenticate` 恰一次、领域异常透传、存储不可达转 503、分层键、角色路由（基础端口以 `AsyncMock(spec=...)` 替身） | `tests/unit/infrastructure/security/test_api_security_service.py` | Task 6 |
| **TDD 单元测试** | 认证上下文与认证依赖 | 发布/复用/令牌一致性/还原；复用分支 | `tests/unit/interfaces/api/test_auth_context.py`、`test_auth_dependency.py` | Task 7 |
| **TDD 单元测试** | 网关中间件 | Bearer 提取、可信代理解析、检视目标构造、体量上限、11 类出口的响应与头、CSP 豁免、HSTS 开关、非领域异常的 500 形态、不读取请求体（载体：解析函数直测 + `httpx.AsyncClient(transport=ASGITransport(app, client=…))`） | `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` | Task 7 |
| **TDD 验收测试** | Gherkin 场景 | 业务价值验收 | `test_acceptance_api_gateway.feature` | Task 0 |
| **TDD 验收测试** | BDD 步骤实现 | 步骤函数实现 | `test_acceptance_api_gateway.py` | Task 0 |
| **TDD 验收测试** | 收尾验收场景 | `src` 与测试目录完成清单最终确认 | `test_acceptance_api_gateway.feature` | Task 12 |
| **TDD 验收测试** | 收尾 BDD 步骤实现 | 完成清单断言与步骤函数 | `test_acceptance_api_gateway.py` | Task 12 |
| **TDD 契约测试** | API 契约 / openapi 接口 | yaml 校验、组件级响应、共享构造函数渲染的错误体与响应头（零服务依赖） | `tests/contracts/test_api_contract_api_gateway.py` | Task 0、Task 7 |
| **TDD 契约测试** | 端口契约 / 接口抽象 / registry / resolver / contract gate | 三端口的注册与解析维度（Task 0）；接口维度与门禁判定（Task 2）；实现就位后逐端口转绿 | `tests/contracts/test_port_contract_api_gateway.py` | Task 0、Task 2、Task 4、Task 6 |
| **TDD 领域异常测试** | `src/domain/exceptions/` | 构造/属性/`to_dict()` 序列化/cause 链 | `tests/unit/domain/exceptions/test_gateway_exceptions.py` | Task 1 |
| **TDD 领域异常测试** | `src/interfaces/api/exception_handlers.py` | HTTP 映射/状态码/响应结构/响应头 | `tests/unit/interfaces/api/test_exception_handlers.py` | Task 1 |
| **TDD 领域异常测试** | 编码唯一性 | 所有异常类 `code` 无碰撞（自动反射扫描） | `tests/unit/domain/exceptions/test_error_code_uniqueness.py` | Task 1 |
| **TDD 领域异常测试** | 编码子域范围 | 子域范围/继承链一致性/预留保护/注册覆盖 | `tests/unit/domain/exceptions/test_code_ranges.py` | Task 1 |
| **TDD 单元测试** | 认证配置与令牌声明 | 受校验加载函数、组合根接线 fail-fast、两个新配置键、签发 claims 与头、四类令牌被拒、decode 恰一次与算法集 | `tests/unit/infrastructure/config/test_auth_config.py`、`tests/unit/infrastructure/security/test_jwt_service.py` | Task 8 |
| **TDD 单元测试** | 镜像入口脚本与 Dockerfile | 三条启动路径的行为断言、`bash -n`、用户/端口/健康检查/迁移脚本目录的文本断言 | `tests/unit/infrastructure/config/test_app_image_entrypoint.py`、`test_app_image_dockerfile.py` | Task 9 |
| **TDD 单元测试（配置断言）** | k3s 清单口径 | 探针与五处指标路径（同运行时路由表对账）、占位模式环境变量、overlay 无覆盖补丁（纯 YAML 解析） | `tests/unit/infrastructure/config/test_k8s_config.py`（扩展） | Task 9 |
| **TDD 单元测试（配置断言）** | Linux 安装包 | compose 环境变量映射、RabbitMQ、迁移服务、Traefik 标签与静态配置、固定网段与可信代理、端口暴露、安装与验证脚本的文本断言、`bash -n` | `tests/unit/infrastructure/config/test_delivery_linux_installer.py` | Task 10 |
| **实机验收（不在四目录回归内）** | Linux 安装包经 Traefik 可达 | AC-12 的实机验收清单 | 实机留痕记入 Story | Task 10 |
| **SDD 架构验证** | 六边形架构约束 | 分层与禁 import、认证入口单一、幽灵端口清零、路由策略对账、请求体上限跨层对账、中间件层序 | `tests/unit/architecture/test_arch_api_gateway.py` | Task 11 |
| **集成测试** | 令牌桶真实 Redis | 并发原子性（200 路恰 50 放行）、键过期、存储不可达 | `tests/integration/test_integration_api_gateway.py` | Task 4 |
| **集成测试** | 网关真实链 | `create_app()` 全量装配下的 400/401/403/411/413/429/503 端到端；每请求认证恰一次（全链）；拒绝时不创建数据库会话；恢复后自动放行；入口链时延与百并发 | `tests/integration/test_integration_api_gateway.py` | Task 7、Task 12 |
| **集成测试** | 中间件接线 | 请求经三层中间件链、层序断言 | `tests/integration/test_session_middleware_wiring.py`（既有文件） | Task 7 |

> epics 名义测试文件 ↔ 实际落位：`tests/unit/interfaces/test_api_gateway.py` → 按组件拆入上表单元测试文件（主要面在 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`）；`tests/integration/test_api_gateway_integration.py` → `tests/integration/test_integration_api_gateway.py`；`tests/e2e/test_api_gateway_e2e.py` → 端到端语义由验收承载（`tests/e2e/` 为预留目录）。文件名一律功能性命名，不含故事编号（登记 OD-2）。
> 随实现删除的用例：`tests/contracts/test_port_contract_equilibrium.py:169-202` 的 `TestAPISecurityServicePort`（其 `REQUIRED_METHODS` 四方法在 v2.0.0 中全部不存在）——Task 2 迁入新契约文件并改为硬断言，不得保留静默返回。
> 四类测试形态在仓内没有先例（`bash -n`、子进程起服务、compose/Dockerfile/shell 脚本静态断言、kustomize 渲染）——Task 9 与 Task 10 的断言清单就是规格，不得以「照先例」带过。

---

### 测试要求与质量门禁

#### 覆盖率要求

根据 epics_v1.0.md CI/CD 质量门禁和 prd.md NFR 测试覆盖计划：

- [ ] **整体覆盖率 ≥80%**（`pytest --cov=src --cov-fail-under=80`）- **P0 阻断门禁**
- [ ] **各层覆盖率达标**（`pytest --cov=src/[layer]`）- **P1 阻断门禁**
  - 领域层：≥90%（新增值对象与路由策略模型）
  - 应用层：≥85%（本 Story 零改动）
  - 接口层：≥85%（`middleware/api_gateway.py`、`auth_context.py`、`auth.py`、`exception_handlers.py`）
  - 基础设施层：≥75%
  - 安全层：≥85%（`src/infrastructure/security/` 新增三个实现文件与 `jwt_service.py` 的签发、校验改动）
  - 架构层：≥85%（核心机制，路由决策）
- [ ] **集成测试覆盖率 ≥70%**（`pytest --cov=tests/integration`）
- [ ] **关键路径覆盖率 100%**（`evaluate` 八阶段的全部拒绝与放行分支、`JWTService.verify_token` 的四类拒绝分支；Lua 脚本的行为分支以用例枚举覆盖——脚本是字符串常量，coverage 测不到）
- [ ] **验收出口覆盖 100%**：网关 11 类出口各有端到端场景（epics「E2E 测试覆盖率≥80%」的落地口径）

#### 代码质量门禁
- [ ] **Ruff 检查通过**（`ruff check src/`）
- [ ] **MyPy 类型检查通过**（`mypy src/`）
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

**本 Story 专项隔离：**
- Redis 限流键按测试自产身份精确删除（`sisys:gateway_ratelimit:<层级>:<身份>`，身份为场景唯一的客户端地址或测试用户 ID）；场景 setup 与收尾各删一次；不使用模式删除
- 测试进程缺省配额宽松（`tests/environments.py`，`os.environ.setdefault`：三层 `*_REQUESTS_PER_MINUTE` 与 `*_BURST` 均为 `1000000`——与生产缺省值明显不同；全量并行与 cr.yaml 双进程下全部既有请求共用 `127.0.0.1` 一个桶也不触发）；网关专项用例以 `monkeypatch.setenv` 设紧配额，重建应用前清 resolver 缓存
- 客户端地址隔离：每场景在 `198.18.0.0/15` 内随机取唯一地址，经 `ASGITransport(client=…)` 直设对端或写入 `X-Forwarded-For`；不用确定性分配的 `203.0.113.0/24`
- 时钟经限流器构造参数注入——令牌补充用例不得依赖真实等待；紧配额场景同时钉「每分钟 1 个令牌」的补充速率
- 网关专项集成/验收若自建数据库引擎，须在用例的事件循环上 dispose；不对全局计数或全库聚合做等值断言（cr.yaml 交叉并行回归的教训）
- 时延门禁按 `SISYS_TEST_PARALLELISM` 缩放（先例：`tests/integration/test_integration_traceability_tree.py:42-46`）
- 入口脚本的占位模式行为测试在子进程里起服务：端口经 `SISYS_APP_LISTEN_PORT` 传入空闲回环端口，收尾终止并等待退出；占位服务绑定 `0.0.0.0`（k8s 探针需要），测试期间短暂监听该端口属已知形态；模式取值以子进程环境变量传入，不修改进程级环境
- 镜像、k3s 清单与安装包的静态断言只读仓库文件，不触达 Docker 与集群，也不依赖 `kubectl`（渲染验证是 Task 9 的手工留痕项）
- 组合根接线 fail-fast 的用例以 `monkeypatch.delenv` 清空密钥并在用例内清 resolver 缓存；还原后再次清缓存——避免带病单例污染同 worker 的后续用例
- domain 新增文件的 docstring 与注释不得出现 `import src.infrastructure` 字样——`tests/unit/architecture/test_sqlalchemy_architecture.py:38` 对 `src/domain/**/*.py` 做全文子串扫描
- 交付实机验收在独立主机或虚拟机上进行，不得在本开发机或 CI 机器上执行安装脚本（会写入 `/opt/sisys` 与 systemd）

**禁止行为：**
- ❌ 集成测试手动 `delete`/`truncate`（应用 transaction rollback）
- ❌ autouse fixture 删除全局匹配资源（如 `test_*`）
- ❌ Fixture 假设清理顺序（必须显式声明依赖）
- ❌ asyncio.Lock 使用实例变量
- ❌ scope=module 的 event_loop fixture
- ❌ BDD 步骤函数使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- ❌ pytest-xdist 并行时，BDD 步骤函数内使用 asyncio.run()（应使用 event_loop fixture）
- ❌ 测试内自证（被测函数在测试类里再实现一遍再断言）；`assert … or True` 形态的恒真断言（`tests/deploy/test_argocd_architecture_compliance.py:41` 的反例不可效仿）

**验证要求：**
- [ ] 并行测试 `pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6` 通过（裸 `pytest tests/` 会挂起）
- [ ] 连续5次运行无随机失败
- [ ] `poetry run ruff check` 通过
- [ ] `poetry run mypy` 通过

---

## 📊 AC → Task → Subtask 追溯矩阵

> **目的：** 确保每个 AC 都有明确的 Task 和 Subtask 对应，避免遗漏或重复。

| AC | 验收标准描述 | 关联 Task | 负责 Subtask | 测试文件 |
|----|-------------|-----------|-------------|----------|
| AC-1 | 统一入口默认拒绝（路径/方法路由） | Task 0、Task 2、Task 6、Task 7、Task 11 | 0.1-0.3 规范与路由表；2.5-2.8 缺省路由表；6.1-6.4 策略判定；7.9-7.12 中间件挂载与不触达断言；11.4 透传面对账 | `test_gateway_route_policy.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py`、`test_integration_api_gateway.py`、`test_arch_api_gateway.py` |
| AC-2 | 统一认证（单点、每请求一次校验） | Task 6、Task 7 | 6.1-6.4 认证阶段；7.1-7.4 认证上下文发布与复用；7.9-7.12 全链恰一次 | `test_api_security_service.py`、`test_auth_context.py`、`test_auth_dependency.py`、`test_integration_api_gateway.py` |
| AC-3 | 角色路由（粗粒度功能级授权） | Task 2、Task 6、Task 11 | 2.5-2.8 角色规则；6.5-6.8 角色判定；11.4 admin 门对账（含辅助函数的间接调用） | `test_gateway_route_policy.py`、`test_api_security_service.py`、`test_arch_api_gateway.py` |
| AC-4 | 分层令牌桶限流 | Task 0、Task 3、Task 4、Task 6、Task 7 | 0.6 配置键；3.1-3.4 配额配置；4.1-4.8 Lua 原子令牌桶；6.5-6.8 分层键与 429 上下文；7.9-7.12 限流头 | `test_token_bucket_rate_limiter.py`、`test_integration_api_gateway.py`、`test_api_gateway_middleware.py` |
| AC-5 | 请求校验与注入检测 | Task 3、Task 5、Task 6、Task 7 | 3.1-3.4 请求体三层上限与路径长度；5.1-5.4 特征检测；6.1-6.4 校验阶段（含 413/411）；7.5-7.8 检视目标构造与体量上限 | `test_injection_detector.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py` |
| AC-6 | 客户端身份可信与安全响应头 | Task 3、Task 6、Task 7 | 3.1-3.4 可信代理与文档开关配置；6.5-6.8 指标来源网络；7.5-7.8 可信代理解析；7.9-7.12 安全头 | `test_gateway_config.py`、`test_api_gateway_middleware.py` |
| AC-7 | 故障语义 | Task 1、Task 6、Task 7 | 1.5-1.8 共享错误响应构造；6.5-6.8 fail-closed；7.9-7.12 503 渲染与恢复后放行 | `test_api_security_service.py`、`test_integration_api_gateway.py` |
| AC-8 | 性能与并发 | Task 12 | 12.1 入口链时延与百并发集成用例 | `test_integration_api_gateway.py` |
| AC-9 | 架构落档、契约与可观测性 | Task 0、Task 1、Task 2、Task 7、Task 11、Task 12 | 0.3-0.5 异常/OpenAPI/ADR-010；1.1-1.8 异常族与共享构造；2.9-2.12 契约门禁判定；7.9-7.12 拒绝日志与指标计数、错误体契约；11.1-11.7 守护测试；12.5-12.7 台账核销与留痕复核 | `test_port_contract_api_gateway.py`、`test_api_contract_api_gateway.py`、`test_gateway_exceptions.py`、`test_arch_api_gateway.py` |
| AC-10 | 令牌与密钥加固 | Task 0、Task 8 | 0.6 配置键规格；8.1-8.4 配置校验 fail-fast；8.5-8.8 签发者与受众配置；8.9-8.12 签发与校验 | `test_auth_config.py`、`test_jwt_service.py`、`test_acceptance_api_gateway.py` |
| AC-11 | 镜像入口与 k3s 清单口径 | Task 9、Task 11 | 9.1-9.4 入口脚本；9.5-9.8 Dockerfile；9.9-9.12 k3s 清单；11.5 接线断言复核 | `test_app_image_entrypoint.py`、`test_app_image_dockerfile.py`、`test_k8s_config.py` |
| AC-12 | Linux 安装包经 Traefik 可达 | Task 10 | 10.1-10.4 运行契约；10.5-10.8 Traefik 与端口暴露；10.9-10.12 安装与验证脚本；10.13-10.16 数据库迁移；10.17 实机验收 | `test_delivery_linux_installer.py`、实机留痕 |
| 全 AC | 收尾 | Task 12 | 12.2-12.4 收尾场景与全量回归 | `test_acceptance_api_gateway.py` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个 Task 必须独立完成 红→绿→重构 循环，禁止将测试编写推迟到单独 Task。
> 每个 Subtask 组内的 TDD 循环按领域粒度拆分。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** AC-1 ~ AC-12

> **目的：** 在进入代码实现前，明确 Schema、API 契约、端口契约、验收标准与六边形架构边界。这是 SDD 规范驱动的基础。
> **边界：** 本 Task 只落规范文本、文档与测试（契约测试、验收测试），**不改 `src/` 的任何声明**——`APISecurityServicePort` v2 与两个新端口的声明依赖 Task 2 才实现的值对象，提前改写会让契约测试因 ImportError 而红、并让 mypy 钩子在提交时失败；声明层落在 Task 2 循环 C。

- [ ] Subtask 0.1: 定义值对象、路由策略模型、缺省路由表与配置字段（见「数据模型」）
- [ ] Subtask 0.2: 新建 `tests/contracts/test_port_contract_api_gateway.py` 与 `tests/contracts/test_api_contract_api_gateway.py`，先落注册表维度（红——失败原因为端口未注册、版本仍为 v1.0.0、实现缺失；接口维度与门禁判定的断言随 Task 2 循环 C 补入；测试文件顶部不导入尚不存在的模块，避免收集期 ImportError 连坐）
- [ ] Subtask 0.3: 定义网关异常族与 HTTP 映射（见「领域异常契约」）；异常类在 Task 1 实现
- [ ] Subtask 0.4: 创建/更新 `docs/api/openapi.yaml`（见「API 契约」）；API 契约测试的 yaml 维度转绿
- [ ] Subtask 0.5: 修订 `docs/architecture/architecture.md` ADR-010（L545-553）并同步附录索引（L3664-3669）。落档内容：①进程内网关与边缘反向代理的职责分层；②签发/验签分层（与 Story 91-3 Subtask 0.5 协同：后落地者在前者文本之上追加，不覆盖）；③密钥形态（DC-10）；④`GATEWAY_*` 配置字段与缺省值（含「可信代理缺省只含回环」）；⑤性能口径（入口链开销 P95<50ms，MVP）；⑥交付分层——镜像入口默认启动 REST、k3s 以显式占位模式过渡及其移除触发条件、Linux 安装包经 Traefik 暴露（默认自签证书）。同一文档内两处过期条目一并勘正：规划的四中间件文件（L2143-2148）由单条 `api_gateway.py` 承载、`error_middleware` 的职责已由统一异常处理器承担；`session_middleware.py` 实际位于 `src/interfaces/api/middleware/`（L2056-2058）。同步 `docs/architecture/interface-design.md` §8.3（L1505-1512）：「按用户/角色限流」的落地口径是 IP、认证端点、用户三层，不设角色维度（偏离登记 OD-19）
- [ ] Subtask 0.6: `.env.example` 补「API 网关」配置段（14 个 `GATEWAY_*` 键）与认证段的 `JWT_ISSUER`、`JWT_AUDIENCE`
- [ ] Subtask 0.7: 编写 Gherkin 验收测试（29 场景，见场景表）及 BDD 步骤实现；运行验收测试，确认失败（🔴 红阶段验证）
- [ ] Subtask 0.8: 前置留项核对与台账落档（`deferred-work.md`）：①`7-2-DF3`（L461）就地勘正——`equilibrium_security` 路由不消费 `APISecurityServicePort`，本 Story 只解除 `api_security_service` 一个幽灵端口（OD-12）；②`7-2-OD-8`（L467）归宿改判（OD-3）；③`7-2-DF15`（L479）的「`/docs` 无认证暴露」与 Story 7-2 `:721` 的「CORS 零配置」两项的处置注记；④交付收口的范围边界登记（OD-6、OD-13、OD-17）；⑤Story 7-2 `:84`「refresh/logout 弱形态收口归 7-3」的归宿改判注记（OD-8）；⑥「7-3 立项前置清单」（L515）逐条标注落档位置；⑦全部带 V1 归宿的偏离（OD-1、OD-3、OD-4、OD-5、OD-6、OD-7、OD-9、OD-10、OD-11、OD-13、OD-14、OD-16、OD-18、OD-19、OD-20）按 gap 四要素登记
- [ ] Subtask 0.9: 定义交付收口规格（见 Dev Notes「设计要点」）：镜像入口的三条启动路径与运行时变量；Linux 安装包运行契约映射表、固定网段与可信代理、一次性迁移服务、端口暴露边界；Traefik 配置集（路由、TLS、`ping`、Dashboard）；k3s 清单改动清单与占位模式的移除触发条件

**完成标准/Definition of Done:**
- [ ] 规范项全部定义完毕
- [ ] 验收测试运行失败（预期行为，红阶段确认）
- [ ] 三个端口的契约测试已编写并处于红（失败原因为端口未注册、版本未递增或实现缺失——不是 ImportError）；`src/` 零改动

---

### Task 1: 网关异常族与共享错误响应构造 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-5、AC-7、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：网关异常族

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/exceptions/test_gateway_exceptions.py`（六类的 code、默认消息、自定义消息、`context`、`to_dict()` 结构）；`test_code_ranges.py` 补 `("gateway", "business")` 并断言六类落在 500–509；`test_exception_handlers.py` 的 `expected_types` 补六类（含顶部 import）并断言 429/400/403/413/411 映射 |
| 🟢 绿 | 新增 `src/domain/exceptions/gateway_exceptions.py`；`_code_ranges.py` 两处登记；包级导出；`EXCEPTION_HTTP_MAP` 六条 |
| 🟡 变异 | 把 `GatewayRateLimitedError` 的映射改回随父类的 400 → 429 用例必红；把 `GatewayLengthRequiredError` 映射成 413 → 411 用例必红；从 `_CLASS_TO_SUBDOMAIN` 删去一类 → 子域范围用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy`；三条红线自查零输出 |

- [ ] Subtask 1.1: 🔴 红 — 编写网关异常族失败测试
- [ ] Subtask 1.2: 🟢 绿 — 实现异常模块与四处登记
- [ ] Subtask 1.3: 🟡 变异 — 映射与登记的突变实证
- [ ] Subtask 1.4: 🔄 重构 — 导出归类收口

#### TDD 循环 B：共享错误响应构造

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_exception_handlers.py`：直接调用 `build_domain_error_response`——统一错误体结构、`X-Error-Code`、401 的 `WWW-Authenticate`、`context.retry_after` 为正整数且状态码为 429 时追加 `Retry-After`、`metrics.record_exception` 的调用；以 `Mock(spec=ExceptionMetricsPort)` 打桩，并以透传真实实现的 `wraps` 包住共享函数，断言 `_handle_exception` 经它构造响应、且每个异常只计数一次；既有用例（响应逐字段断言）全部保持绿 |
| 🟢 绿 | 从 `_handle_exception` 的通用段（`exception_handlers.py:422-460`）抽出模块级函数 `build_domain_error_response(exc, request_id, *, metrics=None)`；处理器改为调用它，并删除自身位于 `:448` 的 `self._record(exc)`——计数随构造迁入共享函数，不删即双计；HTTP 423 Locked 分支（`:404-420`，含其 `:408` 的计数）不在抽取范围 |
| 🟡 变异 | 删除 `Retry-After` 通用规则 → 头断言必红；让处理器绕过共享函数自行构造 → 「处理器与网关共用构造」的调用断言必红；恢复处理器内的 `_record` → 「每个异常只计数一次」断言必红 → 还原 |
| 🔄 重构 | HTTP 423 Locked 分支保持原样；运行 `ruff` + `mypy` |

- [ ] Subtask 1.5: 🔴 红 — 编写共享错误响应构造失败测试
- [ ] Subtask 1.6: 🟢 绿 — 抽取 `build_domain_error_response`
- [ ] Subtask 1.7: 🟡 变异 — `Retry-After`、共用构造与单次计数的突变实证
- [ ] Subtask 1.8: 🔄 重构 — 处理器收口

**完成标准/Definition of Done:**
- [ ] 六个异常类实现完成并经四处登记；共享错误响应构造抽取完成，处理器与网关共用且不双计
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥90%（`gateway_exceptions.py`）与 ≥85%（`exception_handlers.py`）

---

### Task 2: 领域模型、路由策略表与端口声明层 — 含完整 TDD 循环

**关联 AC:** AC-1、AC-3、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> **顺序约束：** 循环 C（端口声明层）必须在循环 A（值对象）之后——v2 端口的方法签名引用 `GatewayRequest`、`GatewayDecision`、`TokenBucketPolicy`。

#### TDD 循环 A：值对象

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_gateway_request.py`（合法构造；非法方法与非法 IP 抛 `EntityValidationError`；不可变；`chunked` 缺省 False）、`test_token_bucket_policy.py`（补充速率或容量非正即抛）、`test_api_security_result.py`（`RateLimitResult`、`InjectionDetectionResult` 的字段与缺省值） |
| 🟢 绿 | 实现 `GatewayRequest`、`TokenBucketPolicy`、`GatewayDecision` 并补包级导出；移除 `AuthValidationResult` 及其导出（`src/domain/value_objects/__init__.py:8`、`:112`） |
| 🟡 变异 | 去掉 `client_ip` 校验 → 非法 IP 用例必红；把容量校验放宽为「非负」→ 容量为 0 的用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 2.1: 🔴 红 — 编写值对象失败测试
- [ ] Subtask 2.2: 🟢 绿 — 实现三个值对象
- [ ] Subtask 2.3: 🟡 变异 — 校验分支的突变实证
- [ ] Subtask 2.4: 🔄 重构 — 孤儿导出清理

#### TDD 循环 B：路由策略表

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/services/test_gateway_route_policy.py`：缺省路由表逐规则命中（登录与刷新 → 透传/认证端点层；登出 → 透传/IP 层；健康 → 豁免；指标 → 透传 + 限来源网络 + 豁免限流；审计与角色写 → `admin`；上传、批量与归档 → 各自的请求体上限层级；文档三路径随开关；未知路径 → 需认证；角色读端点 → 仅认证）；匹配输入（解码路径命中、原始路径上的匹配不作为豁免依据）；段边界（`/api/v1/roles-x` 不命中 `admin-roles`）；尾斜杠变体落入缺省规则；构造期校验（规则 ID 重复、同优先级重叠、非法层级 → `ConfigurationError`；缺省规则不触发重叠校验） |
| 🟢 绿 | 实现 `RouteRule`、`GatewayRouteTable` 与缺省路由表 |
| 🟡 变异 | 把缺省规则改为透传 → 「未知路径需认证」必红；把 `admin-roles` 的方法集扩到 GET → 「角色读端点仅认证」必红；把匹配输入换成 `raw_path` → 「解码路径命中」用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 2.5: 🔴 红 — 编写路由策略表失败测试
- [ ] Subtask 2.6: 🟢 绿 — 实现路由策略模型与缺省路由表
- [ ] Subtask 2.7: 🟡 变异 — 缺省规则、方法集与匹配输入的突变实证
- [ ] Subtask 2.8: 🔄 重构 — 规则声明收口

#### TDD 循环 C：端口声明层与契约门禁判定

| 阶段 | 动作 |
|------|------|
| 🔴 红 | `tests/contracts/test_port_contract_api_gateway.py` 补接口维度与门禁判定：以冻结的 v1 Protocol 夹具（四方法 `check_rate_limit`/`validate_api_auth`/`detect_injection_attack`/`add_security_headers`，定义在测试文件内）构造 old_spec、以注册表规格为 new_spec 调 `ContractGate().check_compatibility`，断言 `is_compatible is False`、`breaking_changes` 含四个「Removed method」且 `new_spec.version == "v2.0.0"`；断言 `APISecurityServicePort` 的公共方法面恰为 `evaluate`、两个新端口已注册且接口类型一致 |
| 🟢 绿 | 改写 `src/domain/ports/api_security_service.py`（v2.0.0：单一 `evaluate` 入口）；新增 `src/domain/ports/rate_limiter.py`、`injection_detector.py`；组合根 `api_security_service` 注册块（`composition_root.py:791-800`）版本改 v2.0.0（impl 仍是指向尚不存在类的字符串——Task 6 落实现）；从 `tests/contracts/test_port_contract_equilibrium.py:169-202` 删除 `TestAPISecurityServicePort`，其注册与元数据断言迁入新契约文件并改为硬断言（`_get_impl`（`:27-37`）对另两个幽灵端口的静默返回不动） |
| 🟡 变异 | 把注册版本留在 v1.0.0 → 门禁断言必红；在 v2 端口上保留任一旧方法 → 方法面断言与门禁断言必红；把迁入的断言改回「实现缺失即 return」→ 新契约文件的硬断言用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 2.9: 🔴 红 — 编写接口维度与契约门禁判定失败测试
- [ ] Subtask 2.10: 🟢 绿 — 改写与新增三个端口的声明，递增注册版本，迁出恒绿的旧契约用例
- [ ] Subtask 2.11: 🟡 变异 — 版本与方法面的突变实证
- [ ] Subtask 2.12: 🔄 重构 — 契约测试文件收口

**完成标准/Definition of Done:**
- [ ] 值对象、路由策略模型与三个端口的声明层全部实现；`api_security_service` 的契约变更经门禁判定为不兼容并递增主版本
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥90%（领域层）

---

### Task 3: 网关配置 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-5、AC-6

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：`GatewayConfig`

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_gateway_config.py`（14 个键全部缺省时的取值；逐键覆盖；非正数、非法 CIDR、非法整数、非法布尔 → `ConfigurationError` 且消息指明键名；可信代理缺省值恰为 `127.0.0.0/8,::1`；上传层与批量层请求体上限的缺省值分别不小于 `XLARGE_PART_SIZE` + 1 MiB 与 `MAX_BATCH_SIZE`；pytest 进程内三层配额为宽松值的回归锁——断言的是 `os.environ` 的取值） |
| 🟢 绿 | 实现 `GatewayConfig` 与 `from_env()`；`tests/environments.py` 的应用配置缺省段（`:718-722`）之后以 `os.environ.setdefault` 补三层配额的宽松缺省（`*_REQUESTS_PER_MINUTE` 与 `*_BURST` 均为 `1000000`） |
| 🟡 变异 | 删除「取值必须为正」的校验 → 非正数用例必红；把可信代理缺省值改回含内网段 → 缺省值断言必红；去掉测试环境缺省 → 回归锁必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 3.1: 🔴 红 — 编写配置解析与校验失败测试
- [ ] Subtask 3.2: 🟢 绿 — 实现 `GatewayConfig` 与测试环境缺省
- [ ] Subtask 3.3: 🟡 变异 — 校验、缺省值与测试缺省的突变实证
- [ ] Subtask 3.4: 🔄 重构 — 解析收口

**完成标准/Definition of Done:**
- [ ] `GatewayConfig` 实现完成
- [ ] TDD 循环测试通过
- [ ] 覆盖率 ≥90%（`gateway.py`）

---

### Task 4: 令牌桶基础端口与 Redis 实现 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：令牌桶算法与原子脚本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py`（fakeredis + `decode_responses=True` 执行 Lua：新桶连续 `acquire` 恰放行「容量」次；拒绝时 `retry_after_seconds` 按 AC-4 的定义式取值且 ≥ 1；放行时 `remaining` 逐次递减；`limit` 等于容量；`reset_at` 为 ISO 8601 UTC；余量以字符串存储，读回无浮点漂移）与 `tests/integration/test_integration_api_gateway.py::TestTokenBucketAtomicity`（真实 Redis：同一桶 200 路并发 `acquire` 恰 50 次放行；清理登记先于断言） |
| 🟢 绿 | 实现 `RedisTokenBucketRateLimiter`（`RateLimiterPort` 的声明已在 Task 2）：单条 Lua 脚本经 `L1CachePort.eval` 执行 |
| 🟡 变异 | 把脚本拆成「先读后写」两次 `eval` → 并发集成用例必红；把判定改为「无令牌也放行」→ 单测必红；把余量改以 Lua number 回复 → 「读回无浮点漂移」用例必红 → 还原 |
| 🔄 重构 | 脚本常量与返回值解析收口；运行 `ruff` + `mypy` |

- [ ] Subtask 4.1: 🔴 红 — 编写令牌桶语义与并发原子性失败测试（单测 + 真实 Redis 集成）
- [ ] Subtask 4.2: 🟢 绿 — 实现限流器与 Lua 脚本
- [ ] Subtask 4.3: 🟡 变异 — 「先读后写」与数值表示的突变实证
- [ ] Subtask 4.4: 🔄 重构 — 脚本收口

#### TDD 循环 B：过期时间、时钟、封顶与存储异常

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写单测（键名经 `build_key` 构造；过期时间为 `ceil(容量 ÷ 补充速率) + 1` 秒；时钟前推后令牌按速率补充且不超过容量；时钟回拨时补充量为 0 且已存时间戳不被改小；同一键先以大容量策略写入、再以小容量策略获取，放行数不超过小容量）与集成用例（以指向不可达端点的真实客户端调用 → 连接异常原样上抛） |
| 🟢 绿 | 实现键名、过期时间、时钟注入与按调用方容量封顶 |
| 🟡 变异 | 去掉 `max(0, …)` 钳制 → 回拨用例必红；去掉过期时间 → 键过期用例必红；去掉按调用方容量封顶 → 封顶用例必红 → 还原 |
| 🔄 重构 | 组合根注册 `rate_limiter`（lambda 工厂注入 `redis_adapter`）；端口契约测试该端口转绿 |

- [ ] Subtask 4.5: 🔴 红 — 编写过期时间、时钟与封顶失败测试
- [ ] Subtask 4.6: 🟢 绿 — 实现键名、过期时间、时钟注入与封顶
- [ ] Subtask 4.7: 🟡 变异 — 回拨钳制与封顶的突变实证
- [ ] Subtask 4.8: 🔄 重构 — 组合根注册

**完成标准/Definition of Done:**
- [ ] `RedisTokenBucketRateLimiter` 实现完成并经组合根注册
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥85%；Lua 脚本的行为分支（放行、拒绝、新桶、回拨、封顶）各有用例

---

### Task 5: 注入检测基础端口与正则实现 — 含完整 TDD 循环

**关联 AC:** AC-5、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：高置信特征检测

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_injection_detector.py`：良性语料（UUID 路径、ISO 8601 时间、含 `#`/`--`/反引号/下划线/百分号的中文查询串、含撇号的自然语言、base64url 片段、常见浏览器 User-Agent）零检出；恶意语料四类各至少 3 条（`' OR 1=1`、`' OR 'a'='a`、`UNION SELECT`、`<script>`、`onerror=`、`javascript:`、`$(id)`、`$(cat /etc/passwd)`、`../` 及其解码后的等价形态，含大小写混淆）必检出且 `injection_type` 正确、`severity == "high"`；超长输入的证据截断至 200 字符；线性性行为锁——8 KiB 对抗串（全引号、全空格、全百分号各一）单目标检测耗时 < 200 ms。编码变体的解码由接口层适配器完成（Task 7 循环 B），检测器只匹配已解码的目标 |
| 🟢 绿 | 实现 `RegexInjectionDetector`（特征集为类常量，逐类可辨识；命令替换只认 `$(`…`)`，反引号不是特征） |
| 🟡 变异 | 把 SQL 特征放宽为「含 `--` 即命中」→ 良性语料必红；把反引号加入命令替换特征 → 含 Markdown 行内代码的良性样本必红；删除路径穿越特征 → 恶意语料必红 → 还原 |
| 🔄 重构 | 组合根注册 `injection_detector`；端口契约测试该端口转绿；运行 `ruff` + `mypy` |

- [ ] Subtask 5.1: 🔴 红 — 编写良性语料与恶意语料失败测试
- [ ] Subtask 5.2: 🟢 绿 — 实现 `RegexInjectionDetector`
- [ ] Subtask 5.3: 🟡 变异 — 特征集的误报与漏报突变实证
- [ ] Subtask 5.4: 🔄 重构 — 组合根注册

**完成标准/Definition of Done:**
- [ ] `RegexInjectionDetector` 实现完成并经组合根注册
- [ ] TDD 循环测试通过
- [ ] 覆盖率 ≥90%（`injection_detector_impl.py`）

---

### Task 6: 网关服务（应用端口实现） — 含完整 TDD 循环

**关联 AC:** AC-1 ~ AC-7、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：阶段编排与拒绝

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_api_security_service.py`（替身：`AsyncMock(spec=RateLimiterPort)`、`AsyncMock(spec=InjectionDetectorPort)`、可编程的 `authenticate`）：①八阶段调用顺序；②透传规则不调用 `authenticate`；③健康与指标规则豁免检查且不触达任何基础端口（指标规则的来源网络判定除外）；④路径不规范 → `GatewayMalformedRequestError`，声明的请求体长度超限 → `GatewayPayloadTooLargeError`，分块请求 → `GatewayLengthRequiredError`（三者先于限流与认证），注入命中 → `GatewayInjectionDetectedError`；⑤要求认证的路由 `authenticate` 恰调用一次，其抛出的 `AuthenticationError` 对象原样上抛（同一性断言）；⑥角色不足 → `PermissionDeniedError`（`context.stage="role_routing"`）；⑦缺省规则对未知路径要求认证 |
| 🟢 绿 | 实现 `APISecurityServiceImpl.evaluate` |
| 🟡 变异 | 交换「匿名层限流」与「认证」的顺序 → 顺序用例必红；透传规则也调用 `authenticate` → 用例必红；把 `authenticate` 抛出的异常重新包装 → 同一性断言必红；放行分块请求 → 411 用例必红 → 还原 |
| 🔄 重构 | 各阶段收口为职责单一的私有方法；运行 `ruff` + `mypy` |

- [ ] Subtask 6.1: 🔴 红 — 编写阶段编排与各阶段拒绝失败测试
- [ ] Subtask 6.2: 🟢 绿 — 实现 `evaluate` 的阶段编排
- [ ] Subtask 6.3: 🟡 变异 — 阶段顺序与异常透传的突变实证
- [ ] Subtask 6.4: 🔄 重构 — 阶段方法收口

#### TDD 循环 B：分层限流与故障语义

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件：①三层桶键（`ip:<地址>`、`auth:<地址>`、`user:<用户标识>`；IPv6 地址取 /64 前缀）与配额取自 `GatewayConfig`；登录与刷新只消耗认证端点层桶；②限流拒绝 → `GatewayRateLimitedError`（`context` 含 `tier`、`limit`、`retry_after`）；③`GatewayDecision.rate` 已认证取用户层、未认证取匿名层、健康与指标豁免为 None；④同一用户自两个来源地址请求 → 用户层桶键相同（按 `principal.user_id`，与客户端地址及请求头无关）；⑤限流器抛连接异常 → `ServiceUnavailableError`（`context.component="rate_limiter_store"`）；⑥指标端点来源网络拒绝 → `PermissionDeniedError`（`context.stage="metrics_source_network"`）；⑦文档开关关闭 → `NotFoundError` |
| 🟢 绿 | 实现分层限流、故障转换、来源网络与文档开关判定 |
| 🟡 变异 | 吞掉限流器的存储异常并放行 → fail-closed 用例必红；把用户层键改为取自客户端地址 → 「同一用户跨来源共享桶」用例必红；让登录请求同时消耗 IP 层桶 → 「只消耗认证端点层桶」用例必红 → 还原 |
| 🔄 重构 | 组合根 `api_security_service` 注册改为 lambda 工厂（注入两个基础端口与 `GatewayConfig`——版本已在 Task 2 递增）；端口契约测试该端口转绿 |

- [ ] Subtask 6.5: 🔴 红 — 编写分层限流与故障语义失败测试
- [ ] Subtask 6.6: 🟢 绿 — 实现分层限流与故障转换
- [ ] Subtask 6.7: 🟡 变异 — fail-closed 与桶键的突变实证
- [ ] Subtask 6.8: 🔄 重构 — 组合根注册收口

**完成标准/Definition of Done:**
- [ ] `APISecurityServiceImpl` 实现完成并经组合根注册（幽灵端口清零）
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥90%，`evaluate` 关键路径 100%

---

### Task 7: 接口层中间件、认证结果复用与应用工厂装配 — 含完整 TDD 循环

**关联 AC:** AC-1 ~ AC-7、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：认证上下文与认证依赖复用

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_auth_context.py`（发布后按同一令牌取回同一对象；令牌不一致取不回；未发布取不回；还原后取不回）；扩展 `test_auth_dependency.py`（已发布且令牌一致 → 直接返回、认证服务零调用；令牌不一致 → 走认证服务——既有用例零改动；`get_current_user_dependency` 的返回值仍可调用——`:92` 的既有断言） |
| 🟢 绿 | 新增 `src/interfaces/api/auth_context.py`（请求级 `ContextVar` 与发布/复用/还原三个函数）；`auth.py` 的 `get_current_user` 在空令牌检查（`:194-195`）之后增加复用分支——只在该位置追加，不改其后的认证段（`:196-204` 是 Story 91-3 的改动面） |
| 🟡 变异 | 去掉复用分支的令牌一致性比较 → 「令牌不一致走认证服务」必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 7.1: 🔴 红 — 编写认证上下文失败测试
- [ ] Subtask 7.2: 🟢 绿 — 实现认证上下文与复用分支
- [ ] Subtask 7.3: 🟡 变异 — 令牌一致性比较的突变实证
- [ ] Subtask 7.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：HTTP 适配

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`——载体为 `httpx.AsyncClient(transport=ASGITransport(app, client=(<对端 IP>, <端口>)))` 加探测路由，不用 `TestClient`（它没有 `client` 参数、对端恒为非 IP 的 `"testclient"`、`raw_path` 含查询串、应用运行在 portal 线程）。断言：Bearer 提取与 `oauth2_scheme` 同规则（首个空格切分、scheme 大小写不敏感、其余原样——不 strip、不截断、不做字符集过滤；`Bearer  x` 这类输入下网关与路由级看到同一个令牌串）；可信代理解析（不可信对端忽略转发头；可信对端多级链自右向左取第一个非可信地址；链上全部可信回退对端并记 WARNING；畸形头回退；非 IP 对端按 `0.0.0.0` 处理且不信任转发头；`::ffff:127.0.0.1` 归一后落在回环网段）；检视目标含原始与解码形态（查询串按表单规则解码、至多两层）且不含 `Authorization` 与 `Cookie`（原始路径取 `scope["raw_path"]` 并按首个 `?` 截断，缺失时回退 `scope["path"]`）；体量上限（请求行 > 8 KiB、请求头 > 100 个或合计 > 16 KiB → `GatewayMalformedRequestError`，`stage="request_size"`）；`Content-Length` 缺省为 None、带 `Transfer-Encoding` 时 `chunked=True`；中间件不调用 `request.body()`/`request.stream()`；认证结果在 `call_next` 之前发布（探测路由内取得到） |
| 🟢 绿 | 实现 `ApiGatewayMiddleware` 的请求适配段 |
| 🟡 变异 | 可信代理解析改为无条件采信转发头 → 「不可信对端忽略」用例必红；Bearer 提取改为 `strip()` → 「`Bearer  x` 同一令牌串」用例必红；去掉体量上限 → 上限用例必红 → 还原 |
| 🔄 重构 | 可信代理解析、Bearer 提取与检视目标构造收口为模块级纯函数（便于直测）；运行 `ruff` + `mypy` |

- [ ] Subtask 7.5: 🔴 红 — 编写 HTTP 适配失败测试
- [ ] Subtask 7.6: 🟢 绿 — 实现请求适配段
- [ ] Subtask 7.7: 🟡 变异 — 可信代理解析与 Bearer 提取的突变实证
- [ ] Subtask 7.8: 🔄 重构 — 解析函数收口

#### TDD 循环 C：响应格式化

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件：①放行响应带 `X-RateLimit-Limit`/`-Remaining`/`-Reset` 与安全头（`rate` 为 None 时不带 `X-RateLimit-*`）；②11 类出口逐类断言状态码、统一错误体（`request_id` 取自 `request.state`，缺失时为 `"unknown"`——与 `_handle_exception:402` 同口径）与 `X-Error-Code`；十类拒绝出口下探测路由的调用计数为 0；③429 带 `Retry-After`，其余出口不带；非 429 的拒绝出口不带 `X-RateLimit-*`；④CSP 对 `/docs`、`/redoc` 豁免；⑤HSTS 仅在开关开启时下发；`/api/v1/**` 响应未自带 `Cache-Control` 时补 `no-store`；⑥网关服务抛非领域异常 → 500 + `EXCEPTION_999`、记 ERROR 日志、经注入的指标端口计数；⑦拒绝时记一条 WARNING 日志，字段不含令牌；错误响应体与响应头不含令牌与 Cookie 值；⑧还原义务：以透传真实实现的 call-through 间谍包住 `auth_context` 的还原函数，断言每请求恰调用一次且发生在下游处理之后——直接从测试线程读 ContextVar 是恒真断言（应用跑在另一线程，且下游子任务的上下文快照不回流）；⑨两条路径等值：同一个 `AuthenticationError` 经路由级处理器与经网关渲染的响应体与响应头逐字节相等 |
| 🟢 绿 | 实现拒绝渲染（经注入的 `render_error`）、500 形态自构（`_handle_unexpected_error` 是绑定方法且运行在 `ServerErrorMiddleware`，没有可复用的模块级构造：体 `{"error": {"code": "EXCEPTION_999", "message": "Internal server error"}, "request_id": …}`、头 `X-Error-Code`）、响应头与日志（路径截断至 512 字符并转义控制字符） |
| 🟡 变异 | 去掉 429 的 `Retry-After` → 必红；把 CSP 加到文档端点 → 豁免用例必红；去掉还原调用 → 间谍断言必红 → 还原 |
| 🔄 重构 | 响应头常量收口；运行 `ruff` + `mypy` |

- [ ] Subtask 7.9: 🔴 红 — 编写响应格式化失败测试
- [ ] Subtask 7.10: 🟢 绿 — 实现拒绝渲染、响应头与日志
- [ ] Subtask 7.11: 🟡 变异 — `Retry-After`、CSP 豁免与还原调用的突变实证
- [ ] Subtask 7.12: 🔄 重构 — 响应头常量收口

#### TDD 循环 D：组合根接线、应用工厂装配与全量装配真实链

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写/调整 `tests/integration/test_session_middleware_wiring.py`（层序断言扩展为 ExceptionContext → ApiGateway → Session；两处探测路径由 `/openapi.json` 改为 `/api/v1/system/health`，保持该用例不依赖 Redis）；`tests/contracts/test_api_contract_api_gateway.py` 的运行时形态部分（以 `build_domain_error_response` 对六类网关异常与 `AuthenticationError`、`PermissionDeniedError`、`ServiceUnavailableError` 渲染的响应体与响应头对照 `ErrorResponse` schema——零服务依赖）；`tests/integration/test_integration_api_gateway.py` 的真实链部分（`create_app()` 全量装配下 400/401/403/411/413/429/503 的错误体与响应头；**每请求认证恰一次**——以实例级 `wraps` 包住已解析的 `auth_service.verify_token`，一次 `GET /api/v1/auth/me` 后计数恰为 1 且处理器拿到的 `TokenPayload` 与认证服务返回值为同一对象；网关拒绝时会话工厂的调用计数为 0；`create_app()` 在 bootstrap 之前可调用；存储恢复后自动放行——Redis 指向本机未监听端口得到 503 后，在该端口起一个转发到真实 Redis 的 TCP 转发器（`asyncio.start_server`），不重建应用，再次请求得到 200） |
| 🟢 绿 | 组合根新增 `api_gateway_wiring()`（返回 `service`、`authenticate`、`config`、`render_error`、`metrics` 的惰性绑定——照 `session_middleware_wiring` 的形态，`composition_root.py:3968-3987`；`authenticate` 以 `get_current_user_dependency(auth_service)` 的返回值显式传参构造；`config` 在 interfaces 层以不透明对象承接——`interfaces-no-infrastructure` 是传导禁令，中间件连类型注解都不能 import `GatewayConfig`，只以属性访问所需字段、注解用 `Any`）；`api_app.py` 在 `:66` 与 `:67` 之间挂载，并按 `GATEWAY_DOCS_ENABLED` 决定是否注册文档路由 |
| 🟡 变异 | 把网关挂到 Session 外层 → 层序断言必红；让接线函数在返回时触发 resolve → `test_app_lifespan.py:163-172` 与 `test_app.py` 的装配用例必红；把 `authenticate` 换成另一套校验 → 「恰一次」全链断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 7.13: 🔴 红 — 编写层序、探测路径、错误体契约与全量装配真实链失败测试
- [ ] Subtask 7.14: 🟢 绿 — 实现 `api_gateway_wiring()` 与应用工厂挂载
- [ ] Subtask 7.15: 🟡 变异 — 层序、惰性解析与 `authenticate` 形态的突变实证
- [ ] Subtask 7.16: 🔄 重构 — 接线函数收口

**完成标准/Definition of Done:**
- [ ] 网关中间件实现完成并随 `create_app()` 装配；认证结果复用分支实现完成；每请求认证恰一次在全量装配下有断言
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥85%（接口层）

---

### Task 8: 令牌与密钥加固 — 含完整 TDD 循环

**关联 AC:** AC-10

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> 顺序约束：与 Story 91-3 同改 `auth.py`、`jwt_service.py`、`test_jwt_service.py`、`test_auth_config.py`、`.env.example`——只追加键与字段，不改不删对方将新增的内容（行级边界见 Dev Notes「设计要点」）。

#### TDD 循环 A：配置校验 fail-fast

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_auth_config.py`（受校验的加载函数：配置完整时返回 `AuthConfig`；密钥缺失、短于 32 字符、签发者或受众为空，以及 `validate()` 的其余既有校验项不过 → `ConfigurationError` 且消息含全部错误项；`from_env()` 在无环境变量时返回空密钥缺省的既有契约不变）与组合根接线用例（以 `monkeypatch.delenv` 清空 `JWT_SECRET_KEY` 并清 resolver 缓存后 `resolve("auth_service")` 抛 `ConfigurationError`；还原并清缓存后解析成功） |
| 🟢 绿 | `src/infrastructure/config/auth.py` 新增加载函数 `load_auth_config()`（`from_env()` → `validate()` → 有错误即抛）；组合根 `auth_service` 工厂（`composition_root.py:519-520`）改调它 |
| 🟡 变异 | 工厂改回 `AuthConfig.from_env()` 直构 → 接线用例必红；加载函数漏报一项校验错误 → 消息断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 8.1: 🔴 红 — 编写加载函数与组合根接线失败测试
- [ ] Subtask 8.2: 🟢 绿 — 实现 `load_auth_config()` 并接线
- [ ] Subtask 8.3: 🟡 变异 — 接线与错误清单的突变实证
- [ ] Subtask 8.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：签发者与受众配置

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_config.py`（`jwt_issuer`、`jwt_audience` 的缺省值 `sisys`、`sisys-api`；逐键覆盖；空串 → 校验失败）；`.env.example` 认证段补 `JWT_ISSUER`、`JWT_AUDIENCE` |
| 🟢 绿 | `AuthConfig` 增两个字段；`from_env`、`validate`、`__repr__` 同步 |
| 🟡 变异 | `validate` 去掉「非空」校验 → 空串用例必红 → 还原 |
| 🔄 重构 | 同步更新缺省值断言用例（`:17-31`、`:60-100`） |

- [ ] Subtask 8.5: 🔴 红 — 编写两个新配置键失败测试
- [ ] Subtask 8.6: 🟢 绿 — 实现配置字段
- [ ] Subtask 8.7: 🟡 变异 — 非空校验的突变实证
- [ ] Subtask 8.8: 🔄 重构 — 缺省值断言同步

#### TDD 循环 C：签发与校验

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_jwt_service.py`（访问令牌 claims 含 `iss`、`aud` 且头 `typ=at+jwt`；刷新令牌 claims 含 `iss`、`aud`；`verify_token` 拒绝四类令牌——`iss` 不符、`aud` 缺失、`aud` 不符、`typ` 缺失或为其他值，以另一配置签发或手改后重签的方式构造；`typ` 只接受 `at+jwt`——RFC 9068 另允许 `application/at+jwt`，本仓唯一签发方固定用 `at+jwt`，不放宽；`aud` 为数组且含配置受众时通过；`verify_refresh_token` 对刷新令牌照常通过、对访问令牌照常拒绝；`verify_token` 恰调用一次 `jwt.decode` 且其 `algorithms` 恒为配置的单个算法——两条断言由本 Story 自有用例承载；既有用例零改动） |
| 🟢 绿 | `_decode`（`jwt_service.py:47-69`）的 `jwt.decode` 补 `issuer=`、`audience=`；`:103`、`:133` 两处 `encode` 补 `headers` 与 claims（访问令牌头 `typ=at+jwt`）；`verify_token` 在解码之后校验头 `typ` 与 `aud` 存在 |
| 🟡 变异 | 去掉「`aud` 缺失即拒」判定 → 「缺 `aud`」用例必红（python-jose 在令牌缺 `aud` 时放行——这条断言必须自己活着）；去掉 `typ` 校验 → 必红；把 `algorithms` 改为含两个算法的列表 → 算法集断言必红 → 还原 |
| 🔄 重构 | `docs/api/openapi.yaml` 的 `Bearer` 方案（`:3454-3458`）描述补充令牌形态；运行 `ruff` + `mypy` |

- [ ] Subtask 8.9: 🔴 红 — 编写签发与校验失败测试
- [ ] Subtask 8.10: 🟢 绿 — 实现签发声明与严格校验
- [ ] Subtask 8.11: 🟡 变异 — `aud` 缺失、`typ` 校验与算法集的突变实证
- [ ] Subtask 8.12: 🔄 重构 — OpenAPI 描述同步

**完成标准/Definition of Done:**
- [ ] 认证配置在组合根接线处 fail-fast；访问令牌携带并严格校验 `iss`/`aud`/`typ`
- [ ] 所有 TDD 循环测试通过；`tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix`、集成与验收的登录链零改动全绿
- [ ] 覆盖率 ≥90%（`auth.py`、`jwt_service.py`）
- [ ] 「与 Story 91-3 的行级边界」核对清单已执行并在 Story 记录

---

### Task 9: 镜像入口与 k3s 清单口径 — 含完整 TDD 循环

**关联 AC:** AC-11

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> ⚠️ **同一次提交约束**：本 Task 的全部文件必须与 Task 10 的安装包改动在同一提交内落地——合入 main 后约 15–20 分钟 dev 集群自动同步（Image Updater 写回 + ArgoCD 自愈），占位模式环境变量与新探针路径必须先于或同时于新镜像到达。

#### TDD 循环 A：镜像入口脚本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_app_image_entrypoint.py`（子进程运行 `scripts/entrypoint.sh` 的三条宿主可达路径：带参 `echo ok` → 原样执行并退出 0；占位模式 → 经 `SISYS_APP_LISTEN_PORT` 在空闲回环端口起服务、任意 GET 返回 200、收尾终止并等待退出；非法模式 → 非零退出且 stderr 含合法取值。另加 `bash -n` 与文本断言：REST 分支含 `python -m uvicorn src.entrypoints.api_app:create_app --factory`、`--no-proxy-headers` 与 `${SISYS_APP_LISTEN_PORT:-8080}`；占位分支读取同一端口变量；不再出现 `/app/src/app` 判定；占位分支受 `SISYS_ENTRYPOINT_MODE` 显式守卫） |
| 🟢 绿 | 改写 `scripts/entrypoint.sh:38-62`：带参 → `exec "$@"`（不变）；`SISYS_ENTRYPOINT_MODE=placeholder` → 占位服务（监听 `${SISYS_APP_LISTEN_PORT:-8080}`）；缺省 → `exec /app/.venv/bin/python -m uvicorn src.entrypoints.api_app:create_app --factory --host 0.0.0.0 --port "${SISYS_APP_LISTEN_PORT:-8080}" --no-proxy-headers`；其他取值 → 报错退出。`log_error`（`:22`）改写 stderr——现有实现写 stdout，按现有写法「stderr 含合法取值」必红 |
| 🟡 变异 | 占位分支改回「目录存在即占位」→ 文本断言必红；去掉非法取值拒绝 → 用例必红；去掉 `--no-proxy-headers` → 文本断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy`（脚本本身以 `bash -n` 为门禁） |

- [ ] Subtask 9.1: 🔴 红 — 编写入口脚本行为与文本失败测试
- [ ] Subtask 9.2: 🟢 绿 — 改写入口脚本
- [ ] Subtask 9.3: 🟡 变异 — 占位守卫、非法取值与代理头开关的突变实证
- [ ] Subtask 9.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：Dockerfile

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_app_image_dockerfile.py`（生产阶段的 `USER` 为数值 `1000:1000`；`EXPOSE 8080`；`HEALTHCHECK` 探 `/api/v1/system/health`——镜像内有 `curl`，用 `curl -fsS`；`COPY --chown` 使用数值 UID/GID；全文不再出现 `appuser`；`sisys.app.port` 标签为 `8080`（`:82`）；生产阶段 `COPY` 了 `deploy/postgresql/alembic`） |
| 🟢 绿 | 修改 `deploy/docker/dockerfile.app:16`、`:54-58`、`:62`、`:65`、`:68-69`、`:82`，并在生产阶段新增 `COPY --chown=1000:1000 deploy/postgresql/alembic ./deploy/postgresql/alembic` |
| 🟡 变异 | `USER` 改回用户名 → 断言必红；删除迁移脚本目录的 COPY → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 9.5: 🔴 红 — 编写 Dockerfile 失败测试
- [ ] Subtask 9.6: 🟢 绿 — 修改 Dockerfile
- [ ] Subtask 9.7: 🟡 变异 — 运行用户与迁移脚本目录的突变实证
- [ ] Subtask 9.8: 🔄 重构 — 运行质量门禁

#### TDD 循环 C：k3s 清单口径

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/infrastructure/config/test_k8s_config.py`（存活与就绪探针路径 == `/api/v1/system/health`，并与 `create_app()` 路由表对账；Service 注解、ServiceMonitor 端点、Prometheus `sisys-app` 与 `sisys-app-pods` 任务的指标路径、Deployment 的 `METRICS_PATH` 环境变量 == `/api/v1/system/metrics`，同样与路由表对账；Deployment 环境变量含 `SISYS_ENTRYPOINT_MODE=placeholder` 且 YAML 注释写明移除触发条件；解析三个 overlay 的 `kustomization.yaml`，断言没有覆盖该环境变量或探针路径的补丁——全部为纯 YAML 解析，不依赖 kubectl）；`:62` 的 `/metrics` 断言随改 |
| 🟢 绿 | 修改 `deploy/kubernetes/apps/sisys/base/deployment.yaml:37-52`、`:67-77`（含 `METRICS_PATH`）、`base/service.yaml:14`、`base/prometheus-servicemonitor.yaml:37`、`deploy/kubernetes/metrics/prometheus.yaml` 的两个应用任务（`:172-214`） |
| 🟡 变异 | 探针路径改回 `/health` → 对账用例必红；删除占位模式环境变量 → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 9.9: 🔴 红 — 编写 k3s 清单口径失败测试
- [ ] Subtask 9.10: 🟢 绿 — 修改 k3s 清单
- [ ] Subtask 9.11: 🟡 变异 — 探针路径与占位模式的突变实证
- [ ] Subtask 9.12: 🔄 重构 — 运行质量门禁，并手工留痕：`kubectl kustomize` 渲染 `deploy/kubernetes/apps/sisys/{dev,test,prod}` 三个 overlay，确认渲染结果保留占位模式环境变量与新探针路径（本机 kubectl 可用；dev 与 prod 的 `kustomization.yaml` 各有重复的 `patches:` 键——后者覆盖前者，不致渲染失败，该存量问题登记 OD-17）

**完成标准/Definition of Done:**
- [ ] 入口脚本、Dockerfile、k3s base 清单修改完成
- [ ] 所有 TDD 循环测试通过；三个环境 Pod 在新清单同步后保持 Running（以只读 `kubectl get pods -A` 为证并留痕）；三个 overlay 的 `kubectl kustomize` 渲染留痕
- [ ] 静态断言全部进入四目录回归且不依赖 kubectl；本 Task 无 `src/` 代码，覆盖率门禁不适用

---

### Task 10: Linux 安装包收口 — 含完整 TDD 循环

**关联 AC:** AC-12（并使 AC-1 ~ AC-8 的能力在交付形态经 Traefik 端到端可达）

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> 与 Task 9 在同一提交内落地（见 Task 9 的约束）。实机验收必须在独立主机或虚拟机上进行——安装脚本会写入 `/opt/sisys` 与 systemd，不得在本开发机或 CI 机器上执行。
> **范围说明：** 一次性数据库迁移服务（循环 D）与基础设施端口只绑回环（循环 B）是文档审查 Round 1 新发现的存量缺口，超出立项时向用户摆明的清单——按「用户裁定」第 9 条执行，待用户追认；用户如不同意，移除对应断言与改动即可，不影响其余交付。

#### TDD 循环 A：运行契约对齐（compose 应用环境变量与 RabbitMQ）

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_delivery_linux_installer.py`（解析 `delivery/sisys-linux-installer/linux/docker-compose.yml`：应用服务环境变量键集合 == Dev Notes「设计要点」的映射表，旧键名零残留，取值指向 compose 内的服务主机名；`rabbitmq` 服务存在，镜像名与标签、健康检查参数、容器内挂载点与 `deploy/app/docker-compose.yml:192-212` 一致（仓库前缀与数据卷形态随安装包既有取法，不要求相同），不映射宿主端口；应用服务 `depends_on` 其健康；`JWT_SECRET_KEY` 经 compose 变量注入） |
| 🟢 绿 | 改写 compose 应用环境变量块（`:211-228`）；新增 `rabbitmq` 服务与 `rabbitmq-data` 卷（沿用现有 bind 卷形态）；更新应用服务的 `depends_on`；`install.sh:528` 的数据目录创建清单补 `rabbitmq` |
| 🟡 变异 | 任一环境变量改回旧键名 → 断言必红；删除对 RabbitMQ 的 `depends_on` → 必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 10.1: 🔴 红 — 编写运行契约失败测试
- [ ] Subtask 10.2: 🟢 绿 — 改写 compose 环境变量并新增 RabbitMQ
- [ ] Subtask 10.3: 🟡 变异 — 键名与依赖关系的突变实证
- [ ] Subtask 10.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：Traefik 可达、客户端地址与端口暴露

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件（应用服务无宿主端口映射；Redis、PostgreSQL、Qdrant、MinIO、Neo4j 的端口映射以 `127.0.0.1:` 开头；除 Traefik 外没有绑定全部接口的端口映射；应用路由标签 `entrypoints=websecure` 与 `tls=true`，路由 Host 取自 `${SISYS_HOST}`；`traefik.yml` 含 `ping`、`api.dashboard` 为 false、`web` → `websecure` 的重定向保留；Traefik 容器健康检查命令为 `traefik healthcheck --ping`；`sisys-network` 声明了 `ipam` 子网 `${SISYS_NETWORK_SUBNET:-…}` 与 `enable_ipv6: false`，Traefik 服务取静态 `ipv4_address` `${SISYS_TRAEFIK_IP:-…}`；应用环境变量 `GATEWAY_TRUSTED_PROXIES` 恰为 `${SISYS_TRAEFIK_IP:-…}/32`；`GATEWAY_DOCS_ENABLED` 缺省 false） |
| 🟢 绿 | 修改 compose 的 `networks` 顶层定义（`:6-8`）、Traefik 与应用服务段（`:177-202`、`:205-259`）、基础设施服务的 `ports`（`:49-50`、`:71-72`、`:98-99`、`:120-122`、`:150-151`）与 `delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml` |
| 🟡 变异 | 恢复 8080 宿主端口映射 → 断言必红；路由改回 `web` → 必红；把 Redis 端口映射改回全网卡 → 断言必红；把 `GATEWAY_TRUSTED_PROXIES` 改回内网网段 → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 10.5: 🔴 红 — 编写 Traefik、客户端地址与端口暴露失败测试
- [ ] Subtask 10.6: 🟢 绿 — 修改路由标签、Traefik 静态配置、固定网段与端口暴露
- [ ] Subtask 10.7: 🟡 变异 — 路由、端口映射与可信代理的突变实证
- [ ] Subtask 10.8: 🔄 重构 — 运行质量门禁

#### TDD 循环 C：安装脚本与验证脚本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件（`install.sh`：生成不少于 32 字符的 `JWT_SECRET_KEY` 与 RabbitMQ 凭据并写入 `.env`、经 `export` 供 compose 使用；写入 `SISYS_HOST`、`SISYS_NETWORK_SUBNET`、`SISYS_TRAEFIK_IP`；预检阶段核对 `SISYS_NETWORK_SUBNET` 与宿主现有路由不重叠；`pull_images()` 的应用镜像名由 `.env` 的 `SISYS_REGISTRY`/`SISYS_IMAGE_PREFIX`/`SISYS_IMAGE_TAG` 组装，清单含 `rabbitmq:3.13-management`，应用镜像拉取失败仍硬退出；`SISYS_APP_PORT` 的全部出现位删除（`:412`、`:422`、`:447`、`:470`、`:577`、`:605`）——不再把应用端口当作访问端口去检测、导出与打印；导出 `TRAEFIK_HTTPS_PORT` 与 `SISYS_HOST`；打印的访问地址形如 `https://…`；不打印 Dashboard 地址；基础设施组件地址以回环地址打印并注明经 SSH 隧道访问；应用健康等待总时长不短于应用容器 `start_period` 加一个 `interval`，等待清单含 `sisys-rabbitmq`。`verify_install.sh`：经 Traefik 以 `curl -k --resolve` 探测健康端点；宿主直连应用端口作为「应当不可达」断言；`SISYS_APP_PORT` 的出现位删除（`:29`、`:131`）。安装包 `.env.example` 的键与 compose、安装脚本的引用一致；`bash -n` 覆盖 `install.sh`、`uninstall.sh`、`verify_install.sh`） |
| 🟢 绿 | 修改 `install.sh:387-471`、`:476-520`、`:525-562`、`:567-619`；`delivery/sisys-linux-installer/tests/verify_install.sh`；`delivery/sisys-linux-installer/linux/.env.example` |
| 🟡 变异 | 脚本重新打印 `http://$SERVER_IP:$SISYS_APP_PORT` → 文本断言必红；`pull_images()` 改回硬编码 `sisys/app:latest` → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 10.9: 🔴 红 — 编写安装与验证脚本失败测试
- [ ] Subtask 10.10: 🟢 绿 — 修改安装脚本、验证脚本与安装包环境样例
- [ ] Subtask 10.11: 🟡 变异 — 访问地址打印与镜像拉取的突变实证
- [ ] Subtask 10.12: 🔄 重构 — 运行质量门禁

#### TDD 循环 D：数据库迁移

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件（`sisys-migrate` 服务：与应用镜像相同；`command` 为 `alembic -c deploy/postgresql/alembic/alembic.ini upgrade head`；`restart` 为 `no`；`depends_on` PostgreSQL 健康；环境变量含 PostgreSQL 五键且与应用服务取值一致；应用服务 `depends_on` 其 `service_completed_successfully`；`install.sh` 在 `start_services()` 的健康检查之后核对 `sisys-migrate` 的退出码为 0） |
| 🟢 绿 | compose 新增 `sisys-migrate` 服务；`install.sh` 的 `start_services()`（`:525-562`）补迁移退出码核对，等待清单不含该一次性容器 |
| 🟡 变异 | 把应用对迁移服务的依赖条件改为 `service_started` → 断言必红；迁移命令改回 `upgrade -1` 之类 → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 10.13: 🔴 红 — 编写数据库迁移失败测试
- [ ] Subtask 10.14: 🟢 绿 — 新增一次性迁移服务并核对退出码
- [ ] Subtask 10.15: 🟡 变异 — 依赖条件与迁移命令的突变实证
- [ ] Subtask 10.16: 🔄 重构 — 运行质量门禁

#### 实机验收（不在四目录回归内）

- [ ] Subtask 10.17: 按 Dev Notes「Linux 安装包实机验收清单」执行并留痕；实测值（REST 进程启动等待时长、应用容器 `start_period`、REST 进程内存、Traefik `healthcheck --ping` 命令形态与默认证书行为）回写 compose 与脚本；未能实机验证时如实登记，不得以静态断言通过代替

**完成标准/Definition of Done:**
- [ ] 静态断言全部通过并进入四目录回归；三个 shell 脚本 `bash -n` 通过
- [ ] 实机验收清单执行完毕并留痕（或如实登记未验证项）
- [ ] 安装脚本打印的访问地址经 Traefik 可达、应用端口不可直连；以不存在的账号登录得到 401（数据库链路可用）

---

### Task 11: SDD 架构约束验证测试

**关联 AC:** AC-1、AC-2、AC-3、AC-5、AC-9、AC-10、AC-11、AC-12

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。
> 它验证前面 Task 创建的代码是否符合六边形分层、认证入口单一、路由策略一致性与请求体上限跨层一致的规则。

#### 架构验证测试实现

- [ ] Subtask 11.1: 创建 `tests/unit/architecture/test_arch_api_gateway.py`
- [ ] Subtask 11.2: 实现分层守护（新增的 `src/interfaces/api/middleware/api_gateway.py`、`src/interfaces/api/auth_context.py` 零 `src.infrastructure` / `composition_root` import——AST 断言，照 `tests/unit/architecture/test_arch_rest_api.py:140-166`；`src/domain/` 新增文件仅标准库 import）
- [ ] Subtask 11.3: 实现认证入口单一守护（本 Story 新增模块零 `JWTService` 引用——与 Story 91-3 AC-7 同口径的 import 级断言；作用域限定「本 Story 新增模块」，`permission_middleware.py` 现有的 4 处引用是 Story 91-3 的清理对象，不在本 Story）与零 websocket 路由绊线（`src/interfaces/api/` 下无 websocket 路由——认证结果的请求级上下文以「每请求一个短生命周期任务」为前提）
- [ ] Subtask 11.4: 实现路由策略对账——对账域限定 `/api/v1` 下的操作（`/docs` 等文档路由不在其中）：①透传面：对 `create_app().routes` 逐操作（`APIRoute` 的方法与完整路径）取网关路由表的判定，断言「透传」操作集合等于 `test_app.py` 的 `_AUTH_EXEMPT_PATHS` 所辖操作（经 import 复用该常量——`tests/unit/interfaces/api/` 无 `__init__.py`，以命名空间包路径 `tests.unit.interfaces.api.test_app` 导入）；②角色门：AST 提取 `src/interfaces/api/` 中 admin 门的两种形态——端点函数体内直接的 `has_any_role("admin")`（`auth.py` 的 5 个端点函数）与模块级辅助函数 `_require_admin`（`audit.py:122`，门在其 `:134`）——再把调用该辅助函数的 5 个端点函数并入，经运行时路由表（`APIRoute.endpoint.__name__`）换算成操作集合，与网关 `admin` 规则覆盖的操作集合双向相等。`test_arch_rest_api.py` 的收集助手（`:67` 的 `_endpoint_functions`、`:108` 的 `_decorated_route_functions`）只发现函数名、不解析路由，可复用其函数发现部分，路由换算由本 Story 自写
- [ ] Subtask 11.5: 实现请求体上限跨层对账（上传层缺省 ≥ `XLARGE_PART_SIZE` + 1 MiB；批量层缺省 ≥ `MAX_BATCH_SIZE`——常量取自 `src/domain/value_objects/upload_limits.py`；归档写操作归入上传层，且该层缺省不小于归档请求模型 `evidence_blob` 字段的 `max_length`（`strategic_archive.py:59`）加 JSON 封装开销）与幽灵端口清零守护（`resolve("api_security_service")`、`resolve("rate_limiter")`、`resolve("injection_detector")` 成功）与「链路接线断言清单」逐项锁定（归属 Task 8、Task 9、Task 10 的三条由对应任务的测试文件承载，本 Subtask 复核其存在）
- [ ] Subtask 11.6: 实现循环依赖检测（**使用 ruff 的 `E` 规则或 `isort --check-only`，不引入 pylint**）
- [ ] Subtask 11.7: 运行完整测试套件并生成报告

**完成标准/Definition of Done:**
- [ ] 所有架构/约束测试通过
- [ ] 测试输出清晰的合规报告
- [ ] 任何违规都会导致测试失败
- [ ] 循环依赖检测使用 ruff/isort（不引入额外工具）

---

### Task 12: 开发结束验收测试

**关联 AC:** AC-1 ~ AC-12

> **性质说明：** 本 Task 不是功能实现，而是对 Story 收尾阶段的交付物与完成清单进行最终验收。
> 它验证 `src` 以及 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 的完成清单是否已逐项确认，确保 Story 进入 `done` 之前没有遗漏。

#### 开发结束验收测试实现

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/acceptance/test_acceptance_api_gateway.feature` 中的收尾验收场景 |
| 🟢 绿 | 编写 `tests/acceptance/test_acceptance_api_gateway.py` 的 BDD 步骤实现 |
| 🔄 重构 | 收敛场景命名、统一断言表达、保持步骤函数可维护性 |

- [ ] Subtask 12.1: 入口链性能与并发集成用例（`tests/integration/test_integration_api_gateway.py`）：200 次已认证请求访问 `GET /api/v1/auth/me` 的入口链耗时 P95 < 50 ms（阈值按 `SISYS_TEST_PARALLELISM` 缩放）；100 路并发全部 200；连接无泄漏的可观测断言——Redis 连接池的在用连接数回到 0、PG 连接池的检出数回到用例开始前的基线。先红后绿。（这两个用例是装配完成后的测量门禁，不含新生产行为，放在收尾 Task 不属于「把实现 Task 的测试推迟」）
- [ ] Subtask 12.2: 场景 1 — 验证 `src` 完成清单的逐项确认
- [ ] Subtask 12.3: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认
- [ ] Subtask 12.4: 运行开发结束验收测试并确认通过；运行四目录全量回归（`pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6`）、`ruff check`、`mypy`、`lint-imports`
- [ ] Subtask 12.5: 台账核销——`deferred-work.md` 的「7-3 立项前置清单」（L515）四条标注落档位置；`7-2-OD-8`（L467）、`7-2-DF3`（L461）、`7-2-DF15`（L479）中归宿为 7-3 的条目就地加注处置结果；`stories/1-12-equilibrium-level-3-compliance.md:714-715` 就地加注「接口安全验证由 Story 7-3 承接完成」；`stories/7-2-rest-api-interface.md:84` 的「收口归 7-3」加注归宿改判，`:737` 的「多 worker 部署注记」加注承接结果；Task 0 登记的全部偏离条目补「已落档」注记
- [ ] Subtask 12.6: 交付收口的范围边界登记复核（OD-6、OD-13、OD-17）——确认 Windows/macOS 安装包、k3s 运行环境、同族遗留各项已带触发条件登记
- [ ] Subtask 12.7: 交付实机验收留痕复核——确认 Task 10 的实机验收记录已写入 Story；未验证项如实登记，不得以静态断言通过代替

**完成标准/Definition of Done:**
- [ ] `src` 完成清单已逐项验证确认
- [ ] `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单已逐项验证确认
- [ ] 开发结束验收测试通过
- [ ] Story 可进入 `done`

---

## 📝 Dev Notes 开发笔记

### 相关架构模式和约束 Architecture Patterns & Constraints

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md) - §3.5 决策 5 (ADR-010)、§13.5（规划的四中间件，L2143-2148）；[`interface-design.md`](../../../docs/architecture/interface-design.md) §8.3（L1505-1512）；[`arch-appendix.md`](../../../docs/architecture/arch-appendix.md) §28.6.1（渗透测试清单，L2258-2279）

- **架构模式:** 六边形（Ports & Adapters）+ D1 方案 A 组装层：REST 属接口层适配器，应用工厂住 `src/entrypoints/`；网关同样是接口层的入口适配器——HTTP 与领域值对象的转换、响应格式化在此，策略与算法经端口下沉
- **设计约束:** 领域层零依赖；interfaces 禁 import composition_root/infrastructure（importlinter 传导禁令，`.importlinter:78-84`——类型注解与 `TYPE_CHECKING` 导入都算）；端口定义在 `src/domain/ports`，实现只在 `src/composition_root.py` 注册；交付面文件（Dockerfile、compose、k8s 清单、安装脚本）不属于六边形四层，其断言测试放 `tests/unit/infrastructure/config/`（`test_k8s_config.py` 先例）
- **接口治理:** 统一端口注册、PortSpec 元数据、Registry/Resolver/ContractGate、Composition Root 装配、契约优先、版本化兼容、禁止跨模块直接依赖实现类；组合根「零私有函数纪律」——需要工厂时放 `src/infrastructure/config/`
- **异常体系:** 全部走 `src/domain/exceptions/`；禁止 `raise ValueError`、手动 `HTTPException`、继承内置异常；禁止 `# noqa` / `# type: ignore`；网关拒绝在中间件内显式渲染，不靠 `raise` 传递到异常处理器
- **设计规则（用户钦定）:** R1 领域层统一抽象各类基础端口；R2 具体应用端口可组合注入或继承基础端口；R3 基础设施层实现具体应用端口（支持扩展同类技术实现）；R4 接口层适配外部请求、格式化响应。落点见「端口契约清单」
- **技术栈:** Python 3.11、FastAPI 0.111.1、Starlette 0.37.2、uvicorn 0.24（镜像入口以 `python -m uvicorn` 启动并带 `--no-proxy-headers`；`[standard]` extra 带的 httptools 对请求行与请求头没有长度上限）、redis-py 5.3.1、httpx ^0.27、pytest 8.4 + pytest-xdist（`--dist loadgroup`）、fakeredis 2.37 + lupa 2.8；python-jose 3.5（`from jose import jwt`，不要替换——本 Story 用其 `headers`、`issuer`、`audience` 参数与 `get_unverified_header`）

### 关键架构决策

**依据:** [`architecture.md`](../../../docs/architecture/architecture.md) - 决策 5 (ADR-010)；下表为本 Story 的实施决策（DC-n）

| 方案 | 优点 | 缺点 | 评分 |
|------|------|------|------|
| **DC-1 进程内网关承载四项能力（选中）**：`create_app()` 装配一条网关中间件，策略与算法住六边形四层；Traefik 只做传输层入口 | 四项能力可 TDD、可复用认证服务单点（吊销与会话校验自动生效）；无额外进程、无验签密钥分发；OSS Traefik 缺角色路由与注入检测 | 网关与业务同进程，无法在业务进程过载之前独立卸载流量 | ✅ 9/10 |
| 备选 A：Traefik 外置网关（`rateLimit` + `forwardAuth` + 路由规则） | 流量先于业务进程被限；厂商支持 | OSS 无角色路由、注入检测与 JWT 插件（属商业版）；`forwardAuth` 需另建内省服务；限流来源只能是 IP 或可伪造的请求头；需向网关分发验签密钥 | 4/10 |
| 备选 B：Kong | 插件生态 | OSS 限流无令牌桶；JWT 插件只验签、不感知吊销；新增运行时组件 | 3/10 |
| **DC-2 网关经共享认证依赖认证、每请求一次校验（选中）** | 认证守卫保持单点（91-1）；吊销校验、会话校验与 Redis 故障形态随认证服务自动演进（91-3 改一处即全网关生效）；不新增 Redis 往返 | 网关与路由级依赖共享一次校验结果——二者不再是相互独立的两道认证防线 | ✅ 9/10 |
| 备选 A：网关直连 `JWTService` 本地验签 | 无状态、零 Redis | 违反 import-linter 与 91-3 的 `JWTService` 引用禁令；已吊销令牌被当有效（台账约束③） | 2/10 |
| 备选 B：网关与路由依赖各校验一次 | 两层相互独立 | 同一令牌在同一请求内校验两次，每次 1~2 次 Redis 往返（91-3 落地后翻倍） | 5/10 |
| 备选 C：移除路由级依赖，认证全部上移网关 | 单一校验点 | 7-2 运行时认证矩阵与 AST 守护失去证明力；隔离应用（无网关）下的路由失去保护 | 3/10 |
| **DC-3 整改既有 `APISecurityServicePort` 至 v2.0.0 并新增两个基础端口（选中）** | 消灭幽灵端口（Story 1-12 阻塞项随之解除）；HTTP 对象不再透传领域端口；限流与注入检测各自成为可替换的基础端口 | 不兼容变更须主版本递增 | ✅ 9/10 |
| 备选：保留 v1 四方法端口不动、另建网关端口 | 既有声明零改动 | 留下一个永不接线的幽灵端口与语义重复的 `validate_api_auth`（违「禁止语义重复端口」）；`Any` 透传问题带入新实现 | 3/10 |
| **DC-4 Redis Lua 令牌桶、三层桶、fail-closed（选中）** | 原子「校验并消费」、跨 worker 一致；IP 层约束单来源总量，认证端点层防暴力尝试，用户层约束单账号；账号级锁定由应用既有机制承担，地址级限流是补充；存储不可达时不静默放行 | 每个受保护请求增加 2 次 Redis 往返（匿名层一次、用户层一次）；Redis 不可达时除存活探测与指标端点外全部 503；按客户端地址的两层在出口 NAT 之后合并计数 | ✅ 8/10 |
| 备选 A：进程内令牌桶（类级 `asyncio.Lock`） | 零 Redis 依赖 | 多 worker 各自计数，实际配额 = 配额 × worker 数（7-2 已指出进程内状态在多 worker 下失效） | 4/10 |
| 备选 B：固定窗口计数 | 实现简单 | 不是 PRD 要求的令牌桶；窗口边界突发可达两倍配额 | 4/10 |
| 备选 C：限流存储不可达时 fail-open | 可用性最高 | 打挂 Redis 即关闭限流（PT-15 的绕过面）；与 91-3「存储不可达不放行」的裁定不一致 | 4/10 |
| **DC-5 声明式路由策略表、默认拒绝、角色路由只做粗粒度功能级（选中）** | 新增路由默认受保护；规则集中可读、可对账 | 角色要求在网关与应用侧各写一份——须由对账用例锁住 | ✅ 8/10 |
| 备选：从路由的 `Depends` 树自动推导访问策略 | 无重复声明 | 透传面、角色门、限流层级与请求体上限无法从依赖树完整推导；耦合框架内部结构 | 4/10 |
| **DC-6 注入检测限路径/查询串/请求头、高置信特征、检出即拒（选中）** | 误拦风险可控（请求体不参与）；纵深防御 | 检出率有限（编码混淆与新型特征）；反引号不作为特征（与 Markdown 行内代码不可区分）；不替代应用层参数化查询 | ✅ 8/10 |
| 备选 A：复用既有 `IntrusionDetectionServicePort.detect_attack` | 零新建 | 对 `#`、`--`、反引号即判注入（立项事实第 10 条）——按路径与查询串调用同样会误拦正常检索 | 2/10 |
| 备选 B：扫描请求体 | 覆盖更广 | 文档正文天然含代码与 SQL 样例，误拦不可避免；大请求体的 CPU 代价 | 2/10 |
| **DC-7 客户端身份按可信代理链解析，限流键不取任何客户端可控头（选中）** | 伪造 `X-Forwarded-For` 不能制造新桶；闭合 PT-15；可信代理缺省只含回环，与业界「可信代理名单」口径一致 | 经反向代理的部署必须显式配置代理地址——名单含内网段时内网客户端会被当作代理跳过、全部坍缩为代理地址；回退时记 WARNING | ✅ 8/10 |
| 备选：无条件采信 `X-Forwarded-For` | 实现简单 | 任意客户端可伪造来源，IP 层限流失效 | 2/10 |
| **DC-8 网关拒绝响应显式渲染，共用统一异常处理器的构造逻辑（选中）** | 网关错误体与路由级错误体逐字段一致；指标计数同一出口 | 须重构 `exception_handlers.py`（抽函数） | ✅ 8/10 |
| 备选：中间件内直接 `raise` 领域异常 | 代码最少 | 落 500 `EXCEPTION_999`（处理器在用户中间件内层） | 1/10 |
| **DC-9 网关位于 ExceptionContext 与 Session 之间（选中）** | 可取 `request_id` 写入拒绝响应；被拒请求不创建数据库会话 | 每请求多一层 `BaseHTTPMiddleware` 包装 | ✅ 9/10 |
| 备选：位于 Session 内层 | — | 被拒请求仍付出会话创建与关闭成本 | 4/10 |
| **DC-10 密钥形态沿用 HS256 共享密钥（选中）** | 网关与应用同进程、经认证服务验签——不存在验签密钥分发；对称场景不触及算法混淆类告警（CVE-2024-33663），另一条 JWE 解压炸弹告警（CVE-2024-33664）与算法族无关、项目锁定的 3.5.0 已含修复 | 持有签发密钥的进程即有能力签发；出现外部验签方时须改非对称 | ✅ 8/10 |
| 备选：改 RS256/JWKS | 验签方可只持公钥 | 现阶段无外部验签方；python-jose 3.3.0 及更早版本对非对称密钥有算法混淆告警（3.5.0 已修复）——迁移前宜评估换 PyJWT；属令牌体系变更（Story 91-3 范围） | 4/10 |
| **DC-11 认证配置在组合根接线处 fail-fast（选中）** | 启动即失败且消息列出全部错误项；校验集为 `validate()` 的全部校验项（`auth_service` 工厂本就消费口令策略）；`from_env()` 与 `JWTService` 的直接构造行为不变——既有测试零改动 | 只在解析 `auth_service` 的入口生效：REST 启动即触发，CLI 入口不触发 | ✅ 9/10 |
| 备选 A：校验放进 `AuthConfig.from_env()` | 所有调用点强制 | 破坏「无环境变量返回空密钥缺省」的既有契约及其 5 处调用（`test_auth_config.py:63`、`:88`、`:106`、`:111`、`test_integration_rest_api.py:319`） | 4/10 |
| 备选 B：校验放进 `JWTService.__init__` | 构造即校验 | 连带校验口令策略字段，令牌服务因口令策略拒绝构造属职责错位 | 4/10 |
| **DC-12 令牌声明「签发即带、校验即严」（选中）**：`iss`/`aud` 有缺省值（`sisys`、`sisys-api`）；校验侧 `aud` 缺失即拒、`typ` 须为 `at+jwt` | 标识不是秘密——单服务部署下缺省值不削弱安全，各环境零配置即生效；补上 python-jose 放行的缺口 | 部署前签发的令牌全部失效（与 91-3 一致）；只部分对标 RFC 9068 | ✅ 8/10 |
| 备选 A：强制显式配置签发者与受众 | 各环境标识可区分 | `.env`、CI、安装包、k3s 都须补两键，收益有限 | 4/10 |
| 备选 B：只加声明不校验 | 改动最小 | 没有安全收益 | 2/10 |
| **DC-13 镜像入口默认启动 REST、占位模式显式化（选中，用户裁定）** | 镜像与安装包共用单一启动路径；k3s 以显式环境变量过渡，合入不影响集群；移除触发条件可登记、可断言 | 占位服务作为显式的过渡形态继续存在于镜像内 | ✅ 8/10 |
| 备选 A：删除占位服务，入口只启动 REST | 架构最干净 | dev 与 test 在合并后约 20 分钟进入崩溃循环（集群没有依赖服务与密钥） | 3/10 |
| 备选 B：7-3 不动镜像入口，安装包用 `command:` 另起 | 集群零风险 | 镜像与安装包的启动方式分成两处，镜像继续交付占位服务 | 3/10 |
| **DC-14 Linux 安装包作为首个真实运行的交付形态（选中，用户裁定）**：运行契约对齐、补 RabbitMQ、生成密钥、Traefik 可达、关 8080；k3s 只做清单口径对齐 | 安装包自带全部依赖服务，可在单机实机闭环验证 | 实机验收不在四目录回归内；Windows/macOS 两包另案 | ✅ 8/10 |
| 备选 A：三个安装包同批改造 | 一次到位 | 体量约翻倍；两包更旧（无 Traefik、镜像名停在 0.15）且需各自实机验证 | 4/10 |
| 备选 B：仅镜像与 k3s 清单 | 改动最小 | 仍然没有任何交付形态能运行应用 | 2/10 |
| **DC-15 HTTPS 取 Traefik 默认自签证书（选中，用户裁定）** | 零脚本改动，路由可达即可验收 | 浏览器告警；企业证书另案 | ✅ 7/10 |
| 备选 A：同时支持客户证书 | 贴近企业交付 | 需增加证书目录挂载与安装脚本变量，并实机验证两种情况 | 5/10 |
| 备选 B：ACME 自动签发 | 证书受信 | 需要公网域名，内网主机名不适用 | 2/10 |
| **DC-16 请求体上限三层对齐应用契约、分块请求一律 411（选中）** | 不改变应用层既有上限；网关上限是上传处理器把分片读入内存之前唯一的防线；本仓客户端都发 `Content-Length`，411 的兼容代价近零 | 多两个配置键；必须以分块方式上传的客户端会被拒（届时在边缘缓冲，OD-20） | ✅ 8/10 |
| 备选 A：只查 `Content-Length`，放行分块请求 | 规则最少 | 带 `Transfer-Encoding` 即可绕过上限 | 2/10 |
| 备选 B：读取并计数请求体字节 | 分块请求也能限长 | 须在中间件内消费请求体并自行重放给下游，复杂且易出错 | 3/10 |
| **DC-17 可信代理缺省只含回环、安装包显式信任 Traefik 的固定地址（选中）** | 与业界的「可信代理名单」口径一致；内网客户端身份正确；名单错配时回退并告警 | 经反向代理的部署必须显式配置；安装包需要固定网段与静态地址 | ✅ 9/10 |
| 备选：缺省信任全部内网段 | 部署零配置 | 安装包拓扑下全部内网客户端坍缩为 Traefik 容器地址——IP 层限流与登录限流对全体用户合并计数 | 2/10 |
| **DC-18 安装包以一次性迁移服务初始化数据库 schema（选中，审查 Round 1 新增·待追认）** | 安装后应用真正可用（登录等数据库端点返回业务结果而非 500）；迁移只跑一次、可重入（alembic 版本表）；复用镜像内的 alembic 与入口脚本的带参路径 | 镜像多一个目录、compose 多一个服务；迁移失败会阻断应用启动（属预期） | ✅ 8/10 |
| 备选 A：登记留项 | 本 Story 不扩面 | 交付形态仍然「健康但不可用」 | 2/10 |
| 备选 B：应用启动时自动迁移 | 不增加服务 | 多副本并发迁移、启动与 schema 演进职责耦合 | 3/10 |
| **DC-19 安装包基础设施端口只绑宿主回环（选中，审查 Round 1 新增·待追认）** | 持有令牌吊销与限流状态的 Redis 不再对内网开放；改动只是端口映射前缀 | 运维访问基础设施组件须经 SSH 隧道 | ✅ 8/10 |
| 备选 A：保持全网卡发布，给 Redis 加密码 | 运维访问方式不变 | 其余服务仍对内网暴露；密码注入与健康检查都要改造 | 4/10 |
| 备选 B：保持现状 | 零改动 | 内网任意主机可删限流键与吊销键 | 1/10 |
| **DC-20 文档端点开关在网关与应用两层生效、安装包缺省关闭（选中）** | 关闭时不依赖网关在位；与用户已裁定的「生产安装包关闭 Dashboard」同口径；配置层缺省不变，开发环境与既有测试不受影响 | 应用工厂在构造期读取环境变量——切换开关须重建应用 | ✅ 8/10 |
| 备选：只在网关层拦截 | 应用工厂零改动 | 网关缺席（隔离应用、误拆中间件）时文档路由照旧暴露 | 4/10 |

**用户裁定（2026-11-30）**：
1. 交付拓扑存量缺口在 7-3 内收口；镜像入口带显式占位开关（DC-13）——既不接受「合并后 dev/test 起来即崩」，也不采用「7-3 不动镜像入口」。
2. 收口范围为 Linux 安装包 + k3s 清单口径（DC-14）；Windows 与 macOS 安装包登记留项（OD-6）。
3. HTTPS 证书取 Traefik 默认自签证书（DC-15）；客户证书另案（OD-16）。
4. `AuthConfig.validate()` 接线与访问令牌 `iss`/`aud`/`typ` 声明随 7-3 处理（DC-11、DC-12）。
5. PT-03 无法闭环、归宿改判多租户专项——同意（OD-3）。
6. 与 Story 91-3 的先后：后落地者在前者文本之上追加，不覆盖。
7. 限流缺省值按本 Story 所定（OD-4）；设计文档 §3.12 C5「同步 story-template.md」按先例不执行。
8. 其余由故事作者代定的默认项（签发者与受众取缺省值、`SISYS_HOST` 缺省 `sisys.local`、关闭 Dashboard 并启用 `ping`、不做 `client_id` 与 RS256）予以确认；例外：CI 的镜像构建**不新增**镜像结构冒烟步骤——REST 入口在最终镜像内是否可达，改由 AC-12 的实机验收证明。
9. **审查周期新增（文档审查 Round 1 调研发现，待用户追认）**：下列两项是交付形态「首次运行真实应用」过程中新发现的存量缺口，超出立项时向用户摆明的清单（当时列的是环境变量名、RabbitMQ、运行用户、k3s 合并后崩溃四项）。未追认前按本 Story 文本执行；用户如不同意，移除对应改动与断言即可，不影响其余交付——
   - ① 安装包补数据库 schema 迁移（镜像打入 alembic 目录 + compose 一次性迁移服务，Task 10 循环 D）：REST 启动不建表，镜像里也没有迁移脚本——不补则安装后除健康检查外全部数据库端点 500。
   - ② 安装包基础设施端口只绑宿主回环（Task 10 循环 B）：Redis 无密码且持有令牌吊销与限流状态，却发布在全部网卡——内网任意主机删键即可让限流失效、已吊销令牌复活。

**设计要点（实现须遵守）：**
- **阶段顺序**：`evaluate` 内「路由策略判定 → 路径规范性 → 请求体上限 → 注入检测 → 匿名层限流 → 认证 → 用户层限流 → 角色路由」；纯计算先于存储往返；顺序以调用断言锁定
- **健康检查与指标端点豁免**：只做路由策略判定（指标端点另做来源网络判定），不触达限流器、注入检测器与认证——探活与可观测性永不因依赖故障失败
- **透传不认证**：登录、刷新、登出、指标、文档端点即使携带令牌也不调用 `authenticate`（台账约束②）
- **认证结果复用**：`authenticate(token)` ≡ 共享闭包 `get_current_user(token=token)` 的显式实参调用（闭包体零改动）。网关提取的令牌串必须与路由级 `oauth2_scheme` 提取的逐字节相同——按首个空格切分、scheme 大小写不敏感、其余原样（不 strip、不截断、不过滤字符集；规范编码校验由 `JWTService._decode` 承担）——否则复用不命中，每请求两次校验
- **认证异常透传**：`authenticate` 抛出的领域异常对象原样上抛并渲染——Redis 不可达时的 401/503 形态由认证依赖决定，随 Story 91-3 自动演进。「每请求恰一次」只对受保护端点成立：登录与刷新的处理器自身各调用一次 `verify_token`（`auth.py:258`、`:291`）
- **客户端地址**：可信代理缺省只含回环地址；解析规则见 AC-6。REST 启动命令带 `--no-proxy-headers`——uvicorn 自带的代理头处理（缺省只信 `127.0.0.1`、按最左地址改写对端；`FORWARDED_ALLOW_IPS=*` 时可伪造）与网关解析不得叠加，解析只在一处实现。缺省值若含内网网段，经反向代理到达的内网客户端会被当作可信代理跳过、全部坍缩为代理地址——安装包因此显式配置 Traefik 的固定地址
- **时间**：限流器的「当前时间」经构造参数注入；脚本内时间由调用方传入；流逝时间钳制为非负，已存时间戳只增不减
- **原子性与数值表示**：令牌桶的「读 → 补 → 判 → 扣 → 写」在一个脚本内完成；余量与时间戳以十进制字符串存储与返回（Redis 把 Lua number 转成整数回复）；禁止 Python 侧「先读后写」
- **往返次数**：匿名请求 1 次（匿名层）、已认证请求 2 次（匿名层 + 用户层）限流往返；登录与刷新 1 次（认证端点层）——可接受；本 Story 不做跨层合并
- **配额口径**：登录与刷新只消耗认证端点层桶（同一客户端地址、配额更严，IP 层对它们是多余的一跳）。按客户端地址的两层在出口 NAT 之后合并计数（登录风暴：突发 10 次后每 3 秒 1 个）——安装包在 compose 暴露四键调节。账号级锁定由应用既有机制承担（`MAX_LOGIN_ATTEMPTS`），网关的地址级限流是补充而非替代。上传路由沿用用户层配额：按 1 Gbps 链路估算，分片数最多的单文件顺序上传（20 GB 按 100 MB 分片共 205 片）不触发 429（每分钟 300 个令牌可承受约 9.8 片/秒）；更快的链路或并发分片的客户端按 `Retry-After` 退避
- **请求体上限**：三层上限只依据 `Content-Length` 判定，不读取请求体；带 `Transfer-Encoding` 的分块请求在非豁免路由上一律 411——长度只能在读取中得知，而上传处理器把整个分片读进内存后才判大小（`document_upload.py` 的 `await part.read()`），网关上限是唯一的读前防线。本仓客户端（CLI、集成脚本、multipart 上传器）都发 `Content-Length`；uvicorn 0.24 只支持 HTTP/1.1，「无长度而有体」等价于带 `Transfer-Encoding`。在边缘把分块请求缓冲成定长（Traefik `buffering` 中间件）归交付加固专项（OD-20）
- **体量上限**：请求行 ≤ 8 KiB、请求头 ≤ 100 个且合计 ≤ 16 KiB（接口层模块常量）——uvicorn `[standard]` extra 带的 httptools 对请求行与请求头没有长度上限，限流之前的正则检测必须先过这道 O(1) 关口
- **中间件实现纪律**：沿用既有两个中间件的 `BaseHTTPMiddleware` 形态（官方文档列出的限制是 contextvars 变更不能向上传播并建议纯 ASGI——本中间件恰是「在 `call_next` 之前设置、向下游传播」，不受该限制；为与另两个中间件一致不另起形态）。不读取请求体（读尽请求体会使下游拿到空体）；认证结果在 `call_next` 之前经 `ContextVar` 发布（下游在子任务运行，之后设置的值不会向下传播），`finally` 中还原；`request_id` 取自 `request.state`（外层中间件写入，缺失时取 `"unknown"`），`X-Request-ID` 由外层中间件统一追加
- **日志与隐私**：拒绝日志含 `request_id`、异常码、方法、路径、客户端地址与阶段；不含令牌、Cookie、`Authorization` 值与完整请求头；路径与地址截断并转义控制字符
- **失败语义**：限流存储不可达 → `ServiceUnavailableError`（fail-closed）——认证本就硬依赖 Redis（吊销校验），网关只是把此时的 401 换成更诚实的 503；网关服务自身的非领域异常 → ERROR 日志 + 统一 500 形态
- **入口脚本**：三条路径互斥——带参 `exec "$@"`（k8s 的 command 覆盖、安装包的迁移服务与调试入口）；`SISYS_ENTRYPOINT_MODE=placeholder` 启动占位服务；缺省启动 REST。REST 必须用 `/app/.venv/bin/python -m uvicorn`——`src` 未装入虚拟环境，只有 `python -m` 才把工作目录 `/app` 放进 `sys.path`。其他取值一律报错退出，不做任何猜测
- **同一次提交**：`scripts/entrypoint.sh`、`deploy/docker/dockerfile.app`、k3s base 清单（占位模式环境变量 + 探针路径）、Linux 安装包的 compose 与脚本必须在同一提交内落地——dev 自动同步约 15–20 分钟。新清单先到不会卡滚（占位镜像对任意路径返回 200）；新镜像先到而清单未到则会崩
- **k3s 占位模式的移除触发条件**：集群具备应用的依赖服务与 Secret 之日（k3s 运行环境专项），删除 `base/deployment.yaml` 的 `SISYS_ENTRYPOINT_MODE=placeholder`——断言锚定该行注释，删除即红，提醒同步更新断言
- **令牌校验顺序**：规范编码 → 验签（算法集为配置的单个算法）→ `iss`/`aud`/过期 → 头 `typ` 与 `aud` 存在性 → refresh 类型互斥。后两步排在 `jwt.decode` 之后，不打乱「恰一次 decode」的断言；`typ` 只接受 `at+jwt`
- **配置校验的校验集**：`load_auth_config()` 以 `AuthConfig.validate()` 的全部校验项为准——`auth_service` 工厂本就消费口令策略，因口令策略拒绝构造认证服务不是职责错位（职责错位的是让 `JWTService` 去校验口令策略，见 DC-11 备选 B）

**与 Story 91-3 的行级边界（后落地者追加不覆盖）**

| 文件 | 91-3 改 | 本 Story 改 |
|------|---------|-------------|
| `jwt_service.py` | 访问令牌 claims 增 `jti`、`sid`（`:95-101`）；刷新令牌 claims 增 `sid`（`:125-131`，`jti` 已有）；增读会话标识的方法；删 `get_expires_at`（`:208`） | `:69` 解码补 `issuer=`、`audience=`；`:103`、`:133` 补 `headers` 与 `iss`/`aud`；`verify_token`（`:135-159`）增 `typ` 与 `aud` 存在性校验 |
| `src/infrastructure/config/auth.py` | 增 `refresh_replay_window_seconds`，`validate` 增会话超时校验 | 增 `jwt_issuer`、`jwt_audience` 与 `load_auth_config()` |
| `src/interfaces/api/auth.py` | 认证依赖只把领域异常原样上抛——改 `get_current_user` 的认证段（`:196-204`）并扩展 `test_auth_dependency.py` | 只在空令牌检查（`:194-195`）之后插入复用分支；不改认证段 |
| `token_payload.py` | 增 `session_id`、`jti` | 不动 |
| `test_jwt_service.py` | 增 `jti`/`sid` 用例；删 `TestJWTExpiresAt`（`:152`，含 `:179-186` 打桩 decode 的用例） | 增 `iss`/`aud`/`typ` 用例与「decode 恰一次、算法集」断言（自有用例，不依赖对方将删的用例） |
| `test_auth_config.py`、`.env.example` | 增宽限窗项 | 增签发者、受众项 |
| `src/composition_root.py` | `auth_service` 注册块注入会话存储等端口 | 同一注册块改调 `load_auth_config()`（只动 `:519-520`） |

核对清单：①后落地者只追加键与字段，不删不改先落地者的键；②`_decode` 的解码调用参数只由本 Story 改动，91-3「新增读取方法不得绕过 `_decode`」继续成立；③91-3 删除 `TestJWTExpiresAt` 不影响本 Story「`typ` 校验排在 decode 之后」的约束与断言；④本 Story 的验收文件用「真实 `JWTService` 签发的 admin 角色令牌」构造管理面场景——91-3 落地后角色取自会话快照，91-3 须把 `tests/acceptance/test_acceptance_api_gateway.py` 列入回归面；⑤先落地者交付前跑一遍对方的计划用例。

**Linux 安装包运行契约（compose 应用环境变量映射表——静态断言的期望源）**

| 应用读取的键 | compose 内取值 |
|-------------|----------------|
| `POSTGRES_HOST` / `POSTGRES_PORT` / `POSTGRES_DATABASE` / `POSTGRES_USERNAME` / `POSTGRES_PASSWORD` | `sisys-postgres` / `5432` / `sisys` / `sisys` / `${POSTGRES_PASSWORD}` |
| `REDIS_HOST` / `REDIS_PORT` | `sisys-redis` / `6379` |
| `QDRANT_HOST` / `QDRANT_PORT` | `sisys-qdrant` / `6333` |
| `MINIO_HOST` / `MINIO_API_PORT` / `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | `sisys-minio` / `9000` / `${MINIO_ROOT_USER}` / `${MINIO_ROOT_PASSWORD}` |
| `NEO4J_HOST` / `NEO4J_BOLT_PORT` / `NEO4J_USERNAME` / `NEO4J_PASSWORD` | `sisys-neo4j` / `7687` / `neo4j` / `${NEO4J_PASSWORD}` |
| `RABBITMQ_HOST` / `RABBITMQ_PORT` / `RABBITMQ_USERNAME` / `RABBITMQ_PASSWORD` | `sisys-rabbitmq` / `5672` / `${RABBITMQ_USERNAME}` / `${RABBITMQ_PASSWORD}`（安装脚本生成） |
| `JWT_SECRET_KEY` / `JWT_ISSUER` / `JWT_AUDIENCE` | `${JWT_SECRET_KEY}`（安装脚本生成，不少于 32 字符）/ `sisys` / `sisys-api` |
| `GATEWAY_TRUSTED_PROXIES` | `${SISYS_TRAEFIK_IP}/32` |
| `GATEWAY_DOCS_ENABLED` | `${GATEWAY_DOCS_ENABLED:-false}` |
| `GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE` / `_IP_BURST` / `_AUTH_REQUESTS_PER_MINUTE` / `_AUTH_BURST` | `${…:-600}` / `${…:-200}` / `${…:-20}` / `${…:-10}`（出口 NAT 之后多个用户合并计数，运维可调） |

映射表以各配置类实际读取的键为准（根目录 `.env.example` 是全量键清单）。未列入映射表的键（`RABBITMQ_VHOST`、`NEO4J_DATABASE`、`REDIS_PASSWORD`/`REDIS_DB`、连接池参数、`QDRANT_API_KEY`、`EMBEDDING_API_URL` 等）走应用缺省，其缺省与 compose 内服务一致。REST 启动的硬依赖只有两项：`JWT_SECRET_KEY`（应用工厂构造期即解析 `auth_service`，本 Story 后 fail-fast）与 RabbitMQ（启动期首连失败即退出）——其余存储为懒连接。实机发现缺项时补入本表与静态断言，不在 compose 里靠应用侧缺省值蒙混。

**安装包网络与端口形态**

| 项 | 取值 |
|----|------|
| `sisys-network` | `ipam` 子网 `${SISYS_NETWORK_SUBNET:-172.31.250.0/24}`、`enable_ipv6: false`——缺省取值避开常见的企业网段（10/8、192.168/16）；Docker 默认地址池的官方口径未取得原文，不作为选段依据，一律以安装脚本的预检为准：核对该网段与宿主现有路由不重叠，重叠时提示改用其他网段 |
| Traefik | 静态 `ipv4_address` `${SISYS_TRAEFIK_IP:-172.31.250.2}`；对外发布 `${TRAEFIK_HTTP_PORT:-80}`、`${TRAEFIK_HTTPS_PORT:-443}`；健康检查 `traefik healthcheck --ping` |
| 应用 | 不发布端口；只信任 `${SISYS_TRAEFIK_IP}` 发来的 `X-Forwarded-For` |
| 基础设施 | Redis、PostgreSQL、Qdrant、MinIO 及 Console、Neo4j 的端口映射绑定 `127.0.0.1`；RabbitMQ 不映射——运维访问经 SSH 隧道 |
| 迁移 | `sisys-migrate` 一次性容器（应用镜像 + `alembic … upgrade head`，经入口脚本的带参路径执行），应用在其成功结束后启动 |

**Linux 安装包实机验收清单（Task 10.17，在独立主机或虚拟机上执行）**

1. 前置：可拉取包含本 Story 改动的应用镜像（CI 构建的 dev 标签）——`.env` 的 `SISYS_REGISTRY`/`SISYS_IMAGE_PREFIX`/`SISYS_IMAGE_TAG` 指向可达的仓库与标签。
2. 执行 `install.sh` 至完成；记录全部长驻容器的健康状态（含 `sisys-rabbitmq`、`sisys-traefik`）与 `sisys-migrate` 的退出码（应为 0）。
3. 在安装主机上：`curl -k --resolve "${SISYS_HOST}:${TRAEFIK_HTTPS_PORT}:${SERVER_IP}" "https://${SISYS_HOST}:${TRAEFIK_HTTPS_PORT}/api/v1/system/health"` → 200。证书是 Traefik 在未提供证书时自动生成的默认证书——以实测的 `curl -k` 结果为准（官方文档未写明其有效期，不引用具体天数）。企业客户端访问需要 `SISYS_HOST` 可解析（DNS 或 hosts 记录）。
4. `curl -sf http://<主机>:8080/` → 连接被拒（应用端口未映射到宿主）；条件允许时从另一台主机探测 Redis、PostgreSQL 等基础设施端口 → 不可达（只绑回环）。
5. 经 Traefik 的网关行为：无令牌访问受保护端点 → 401 + `EXCEPTION_205`；超配额请求 → 429 + `Retry-After`；两个不同内网地址的客户端各自独立计数。数据库链路：以不存在的账号登录 → 401 + `EXCEPTION_205`。管理员账号的初始化路径当前不存在（OD-17），真实登录链无法验证时如实记录。
6. 记录 REST 进程的启动耗时与内存占用，回写应用容器的 `start_period` 与安装脚本的健康等待时长。
7. `verify_install.sh` 退出码为 0。

**范围边界（不在本 Story）**：令牌签发与会话生命周期（Story 91-3——本 Story 只补 `iss`/`aud`/`typ` 声明与配置校验）；OAuth 2.1 授权码流程、API Key 与 `client_id` 声明（PRD 集成认证「OAuth 2.1 + API Key」，`prd.md:1048`——当前无外部集成方；RFC 9068 只部分对标，OD-18）；租户注入（OD-3）；CORS（OD-7）；k3s 运行环境——IngressRoute、Secret、依赖服务、数据库迁移与内存上限（OD-13）；Windows 与 macOS 安装包（OD-6）；客户证书（OD-16）；WAF/ML 检测引擎（OD-9）；网关管理 API 与配置热更新；分块请求的边缘缓冲与 `L1CachePort` 的 `evalsha` 扩展（OD-20）。

### AC 一致性校验（`docs/developer/story-ac-consistency-check.md` 五维）

| 维度 | 校验结果 | 处置 |
|------|----------|------|
| 默认值 | 限流配额在 PRD 与架构文档中零数值 | 记为架构扩展——缺省值写入 ADR-010 修订文本（OD-4）；可信代理缺省只含回环（业界的「可信代理名单」口径） |
| 性能阈值 | 「Gateway 路由延迟 P95<50ms」仅见于 epics（`:2714`）；architecture.md 的「路由决策延迟」特指 UDMR 模型路由，不可混用 | 标注 MVP 口径，测量对象定义为入口链开销（OD-10） |
| 命名 | 端口 `*Port`、实现 `*Impl`/`*Limiter`/`*Detector`、测试 `test_integration_*`/`test_acceptance_*` 均对齐仓内惯例 | 无偏离 |
| 路由策略 | 透传面与 7-2 三态口径一致；`/api/v1` 版本化不变；不新增 path | 无偏离 |
| Config 字段 | 14 个 `GATEWAY_*` 字段，以及 `JWT_ISSUER`/`JWT_AUDIENCE`、`SISYS_ENTRYPOINT_MODE`、`SISYS_APP_LISTEN_PORT`、`SISYS_HOST` 在架构中无定义 | 记为架构扩展，随 ADR-010 修订登记（OD-4） |
| 部署形态 | epics 的 Given「API Gateway 已部署」在仓内没有任何落地——交付形态运行的都是占位服务 | 以镜像入口 + Linux 安装包落档；k3s 登记过渡（DC-13、OD-13） |
| 限流维度 | `docs/architecture/interface-design.md:1510`（§8.3）写「按用户/角色限流」；本 Story 落地为 IP、认证端点、用户三层，不设角色维度 | 登记 OD-19，Subtask 0.5 同步该节 |
| 请求体上限 | 应用层既有上限：单文件 20 GB（`upload_limits.py:10`）、分片最大 100 MB（`:26`）、批量 20 GB（`:13`）、归档证据包 10485760 字符（`strategic_archive.py:59`）——网关三层上限不得小于这些值 | 跨层断言锁定（Subtask 11.5）；网关不改变应用层既有契约 |

### 最新技术要点（规范依据）

| 主题 | 结论 | 来源 |
|------|------|------|
| Traefik 限流语义 | OSS `rateLimit` 基于令牌桶（`average`/`period` 定补充速率、`burst` 为容量）；来源判据缺省为请求的直连对端地址；文档提供 `redis` 选项共享计数 | https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/ratelimit/ |
| Traefik 认证与检测能力 | `forwardAuth` 把请求转交认证服务；`jwt`/`oidc`/`waf`/`opa` 等插件标注「available exclusively in Traefik Hub」 | https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/forwardauth/ 、https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/jwt/ |
| Traefik 默认证书与分块缓冲 | 未提供 `defaultCertificate` 时使用自动生成的默认证书（有效期官方未写明）；`buffering` 中间件先整体缓冲请求体（含分块）再以定长转发，超过 `maxRequestBodyBytes` 返回 413 | https://doc.traefik.io/traefik/reference/routing-configuration/http/tls/tls-certificates/ 、https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/buffering/ |
| Kong OSS 限流 | `rate-limiting` 插件只有滑动/固定窗口 | https://docs.konghq.com/hub/kong-inc/rate-limiting/ |
| 429 与 `Retry-After` | 429 定义于 RFC 6585 §4（SHOULD 附说明，MAY 带 `Retry-After`；429 响应 MUST NOT 被缓存存储）；`Retry-After = HTTP-date / delay-seconds`（RFC 9110 §10.2.3） | https://www.rfc-editor.org/rfc/rfc6585.txt 、https://www.rfc-editor.org/rfc/rfc9110.txt |
| 限流头字段 | IETF `RateLimit` 头字段草案至 -12（2026-11-20），仍在工作组、未成 RFC，-12 的字段形态为 `RateLimit-Policy` + `RateLimit`，对每响应下发仅为 MAY；GitHub 的事实标准在每个响应下发 `x-ratelimit-limit/remaining/reset`，`reset` 为 UTC 纪元秒——本 Story 取事实标准头 + `Retry-After` | https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/ 、https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api |
| 资源消耗与授权分层 | 对入口参数与载荷强制大小上限并实施限流（API4:2023）；功能级授权可由应用外组件提供且应默认拒绝（API5:2023）；对象级授权必须在应用的每个取记录函数里检查（API1:2023），对象属性级授权同属应用（API3:2023）；CORS 缺失或不当、多余功能均属配置缺陷（API8:2023） | https://owasp.org/API-Security/editions/2023/en/0xa4-unrestricted-resource-consumption/ 等 |
| 客户端地址解析 | 安全用途（限流、访问控制）只能使用可信代理添加的地址；可信代理名单法——自右向左跳过名单内地址、取第一个不在名单的地址（MDN `X-Forwarded-For`）；Envoy `xff_trusted_cidrs` 同算法，并明示私网段不会自动跳过；nginx `real_ip_recursive on` 取最后一个非可信地址。uvicorn 0.24.0.post1 的可信主机是精确 IP 集合（不解析 CIDR）、缺省 `127.0.0.1`，`*` 时取最左地址 | https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/X-Forwarded-For 、https://www.envoyproxy.io/docs/envoy/latest/api-v3/extensions/http/original_ip_detection/xff/v3/xff.proto.html 、https://nginx.org/en/docs/http/ngx_http_realip_module.html |
| 请求长度与分块传输 | 同时带 `Transfer-Encoding` 与 `Content-Length` 时前者生效；分块编码的长度只能边读边解码得出（RFC 9112 §6.3）——只看 `Content-Length` 的上限留下绕过；411 Length Required = 拒绝未定义 `Content-Length` 的请求（RFC 9110 §15.5.12），413 Content Too Large（§15.5.14）；ASGI 服务器把分块请求解码成多条 `http.request` 事件 | https://www.rfc-editor.org/rfc/rfc9112.txt 、https://www.rfc-editor.org/rfc/rfc9110.txt 、https://asgi.readthedocs.io/en/latest/specs/www.html |
| 注入防护定位 | 白名单校验「不是完整防御」；三规则为安全 API（参数化）、白名单校验、上下文转义——网关特征拦截只能作纵深 | https://cheatsheetseries.owasp.org/cheatsheets/Injection_Prevention_Cheat_Sheet.html |
| JWT | 无状态令牌仍需失效方案（黑名单意味着不再完全无状态）；密钥不得跨签发者或受众复用；验签须按调用方给定的算法集（RFC 8725）。python-jose 两条在册告警——CVE-2024-33663（OpenSSH ECDSA 密钥算法混淆）与 CVE-2024-33664（JWE 解压炸弹，走解码路径、与算法族无关）——影响 3.3.0 及更早版本，项目锁定的 3.5.0 已含修复 | https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_Cheat_Sheet.html 、https://www.rfc-editor.org/rfc/rfc8725.txt 、https://nvd.nist.gov/vuln/detail/CVE-2024-33663 、https://nvd.nist.gov/vuln/detail/CVE-2024-33664 |
| OAuth 2.1 | 仍为草案（-17，2026-10-30）——「OAuth 2.1/JWT」在本仓的落地形态是 Bearer JWT 访问令牌 + 刷新令牌轮换（Story 91-3） | https://datatracker.ietf.org/doc/draft-ietf-oauth-v2-1/ |
| Redis 脚本 | 脚本原子执行；7.0 起只支持效果复制（逐字复制不再支持），效果复制下脚本内可用 `TIME` 等非确定性命令；Lua number 转为整数回复时丢弃小数部分，浮点须以字符串返回；集群下键须同槽 | https://redis.io/docs/latest/develop/programmability/eval-intro/ 、https://redis.io/docs/latest/develop/programmability/lua-api/ |
| 限流故障语义与登录防护 | Envoy 的限流服务故障缺省放行（`failure_mode_deny=false`），置 true 则返 500；OWASP：登录失败计数应绑定账号而非来源 IP，IP 封禁不应作为唯一手段；API4 要求按业务需要细调各端点的限流 | https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/rate_limit_filter.html 、https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html |
| API 安全响应头 | 可能被浏览器消费的 API 响应应带 `Cache-Control: no-store`、`Content-Security-Policy: frame-ancestors 'none'`、HSTS、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`；`default-src 'none'` 与 `Referrer-Policy: no-referrer` 列在纵深防御组；HSTS 只能经安全传输下发（RFC 6797 §7.2） | https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html 、https://www.rfc-editor.org/rfc/rfc6797.txt |
| Starlette 中间件 | `add_middleware` 为 `insert(0)`；栈为 ServerErrorMiddleware → 用户中间件 → ExceptionMiddleware → router；`BaseHTTPMiddleware` 的下游在子任务运行（之后设置的 contextvars 不回流）、只捕获 `Exception`、dispatch 内读尽请求体会使下游拿到空体；官方 Limitations 只列 contextvars 上行传播一条并建议纯 ASGI | 本机已装源码 starlette 0.37.2（`starlette/middleware/base.py`、`docs/middleware.md`） |
| Traefik 运维端点 | `/ping` 须在静态配置声明 `ping: {}` 才启用，默认挂在 traefik 入口（端口 8080）；API 与 Dashboard 在非 insecure 模式下须有指向 `api@internal` 的路由，官方明确「生产环境不建议开启」；`forwardedHeaders.insecure` 缺省 false（官方文档未写明对不受信转发头是丢弃还是覆盖） | https://doc.traefik.io/traefik/reference/install-configuration/observability/healthcheck/ 、https://doc.traefik.io/traefik/reference/install-configuration/api-dashboard/ 、https://doc.traefik.io/traefik/reference/install-configuration/entrypoints/ |
| RFC 9068 | 访问令牌须在 `typ` 头声明 `at+jwt` 或 `application/at+jwt`；`iss/exp/aud/sub/client_id/iat/jti` 全部 REQUIRED；资源服务器 MUST 校验 `typ`、`iss` 精确匹配、`aud` 含自身标识；符合本规范者 MUST 支持 RS256；只约束访问令牌 | https://www.rfc-editor.org/rfc/rfc9068.txt |
| RFC 8725 | §3.9 依赖方 MUST 校验 `aud`，缺失即拒；§3.1 按调用方给定的算法集验签；§3.12 不同类型令牌的校验规则 MUST 互斥 | https://www.rfc-editor.org/rfc/rfc8725.txt |
| python-jose 3.5.0 | `encode` 支持附加头（缺省 `typ: JWT`，`jose/jws.py:132-136`）；`decode(issuer=…)` 在缺 `iss` 或不符时拒绝；`decode(audience=…)` 值不符即拒，但令牌缺 `aud` 时放行（`jose/jwt.py:354-357`）；不校验 `typ`，须以 `get_unverified_header`（`:187`）手工比对；`options={"require": …}` 不生效 | 本机已装源码 python-jose 3.5.0 |
| 镜像内启动 | `src` 未装入虚拟环境，`import src…` 依赖工作目录 `/app`——必须以 `/app/.venv/bin/python -m uvicorn …` 启动；镜像内唯一应用用户为 `sisys`（UID 1000）；镜像内有 `curl` 7.81（HEALTHCHECK 与安装包健康检查可用） | `deploy/docker/dockerfile.l1:176-177`、`dockerfile.l2:61-64`；镜像只读探查记录 |

### 项目结构说明 Project Structure（本 Story 相关面）

```
src/
├── composition_root.py                         # 注册 rate_limiter / injection_detector；api_security_service 版本 v2.0.0（Task 2）并改 lambda 工厂（Task 6）（L791-800）；新增 api_gateway_wiring()；auth_service 工厂改调 load_auth_config()（L519-520）
├── entrypoints/api_app.py                     # L66 与 L67 之间挂载 ApiGatewayMiddleware；文档路由随 GATEWAY_DOCS_ENABLED
├── domain/
│   ├── exceptions/
│   │   ├── gateway_exceptions.py               # 新增：网关异常族（500-505）
│   │   ├── _code_ranges.py                     # gateway 子域两处登记（L18-222、L233-412）
│   │   └── __init__.py                         # 导出六类
│   ├── ports/
│   │   ├── api_security_service.py             # v2.0.0：单一 evaluate 入口（L28-99）
│   │   ├── rate_limiter.py                     # 新增：RateLimiterPort
│   │   └── injection_detector.py               # 新增：InjectionDetectorPort
│   ├── services/gateway_route_policy.py        # 新增：RouteRule / GatewayRouteTable / 缺省路由表
│   └── value_objects/
│       ├── gateway_request.py                  # 新增
│       ├── gateway_decision.py                 # 新增
│       ├── rate_limit_policy.py                # 新增：TokenBucketPolicy
│       ├── api_security_result.py              # 移除 AuthValidationResult（L30-44）
│       └── __init__.py                         # 同步导出（L8、L112）
├── infrastructure/
│   ├── config/
│   │   ├── gateway.py                          # 新增：GatewayConfig
│   │   └── auth.py                             # jwt_issuer / jwt_audience / load_auth_config()（L33-44、L69-103）
│   └── security/
│       ├── api_security_service_impl.py        # 新增：APISecurityServiceImpl
│       ├── token_bucket_rate_limiter.py        # 新增：RedisTokenBucketRateLimiter + Lua 脚本
│       ├── injection_detector_impl.py          # 新增：RegexInjectionDetector
│       └── jwt_service.py                      # _decode 补 issuer/audience；encode 补 typ 与 iss/aud；verify_token 校验 typ（L47-69、L95-159）
└── interfaces/api/
    ├── auth.py                                 # get_current_user 复用分支（L194-195 之后）
    ├── auth_context.py                         # 新增：请求级认证上下文
    ├── exception_handlers.py                   # 抽出 build_domain_error_response（L422-460）；映射补六条
    └── middleware/api_gateway.py               # 新增：ApiGatewayMiddleware

tests/
├── contracts/
│   ├── test_port_contract_api_gateway.py       # 新增：三端口注册/解析维度（Task 0）+ 接口维度与门禁判定（Task 2）
│   ├── test_api_contract_api_gateway.py        # 新增：yaml 维度 + 共享构造渲染的错误体（零服务依赖）
│   └── test_port_contract_equilibrium.py       # TestAPISecurityServicePort 迁出（L169-202）
├── unit/
│   ├── architecture/test_arch_api_gateway.py   # 新增
│   ├── domain/
│   │   ├── exceptions/test_gateway_exceptions.py                 # 新增
│   │   ├── exceptions/test_code_ranges.py                         # 扩展（gateway 子域）
│   │   ├── services/test_gateway_route_policy.py                 # 新增
│   │   └── value_objects/test_gateway_request.py 等              # 新增
│   ├── infrastructure/
│   │   ├── config/
│   │   │   ├── test_gateway_config.py                           # 新增
│   │   │   ├── test_auth_config.py                              # 扩展（加载函数、两个新键）
│   │   │   ├── test_app_image_entrypoint.py、test_app_image_dockerfile.py   # 新增：镜像入口与 Dockerfile
│   │   │   ├── test_k8s_config.py                               # 扩展（探针、五处指标路径、占位模式）
│   │   │   └── test_delivery_linux_installer.py                 # 新增：Linux 安装包
│   │   └── security/
│   │       ├── test_token_bucket_rate_limiter.py 等             # 新增（三个）
│   │       └── test_jwt_service.py                              # 扩展（iss/aud/typ）
│   └── interfaces/api/
│       ├── test_auth_context.py                                  # 新增
│       ├── test_auth_dependency.py                               # 扩展
│       ├── test_exception_handlers.py                            # 扩展
│       └── middleware/test_api_gateway_middleware.py             # 新增
├── integration/
│   ├── test_integration_api_gateway.py        # 新增：真实 Redis、全量装配真实链、性能与并发
│   └── test_session_middleware_wiring.py      # 层序断言扩展；探测路径调整（L37-68）
├── environments.py                            # 应用配置缺省段补网关配额（L718-722）
└── acceptance/
    ├── test_acceptance_api_gateway.feature    # 新增：29 场景
    └── test_acceptance_api_gateway.py         # 新增

docs/
├── api/openapi.yaml                           # components.responses 五项 + info 说明段 + Bearer 方案描述
├── architecture/architecture.md               # ADR-010 修订（L545-553）；附录索引（L3664-3669）；过期条目勘正（L2056-2058、L2143-2148）
├── architecture/interface-design.md           # §8.3 限流维度口径同步（L1505-1512）
└── architecture/sisys-uni-exception-design.md # §3.3.2（两处）/ §3.7 / §3.12 A1

_bmad-output/implementation-artifacts/
├── deferred-work.md                           # 前置留项勘正、归宿改判注记、偏离登记（Subtask 0.8、12.5）
└── stories/1-12-equilibrium-level-3-compliance.md、7-2-rest-api-interface.md   # 阻塞项与归宿注记（Subtask 12.5）

scripts/entrypoint.sh                           # 三条启动路径（L22、L38-62）

deploy/
├── docker/dockerfile.app                       # 运行用户改数值 UID、EXPOSE 8080、真实 HEALTHCHECK、COPY alembic 目录（L16、L54-58、L62、L65、L68-69、L82）
└── kubernetes/
    ├── apps/sisys/base/deployment.yaml         # 探针路径、METRICS_PATH、占位模式环境变量（L37-52、L67-77）
    ├── apps/sisys/base/service.yaml            # 抓取注解路径（L14）
    ├── apps/sisys/base/prometheus-servicemonitor.yaml   # 端点路径（L37）
    └── metrics/prometheus.yaml                 # 两个应用任务的指标路径（L172-214）

delivery/sisys-linux-installer/
├── linux/docker-compose.yml                    # 应用环境变量映射、RabbitMQ 服务与数据卷、sisys-migrate、固定网段与 Traefik 静态地址、回环端口绑定、关闭 8080 映射、路由标签、健康检查
├── linux/configs/traefik/traefik.yml           # 启用 ping、关闭 Dashboard
├── linux/install.sh                            # 密钥与 RabbitMQ 凭据生成、网段预检、镜像拉取、访问地址、迁移退出码、健康等待（L387-471、L476-520、L525-562、L567-619）
├── linux/.env.example                          # 键清单同步
└── tests/verify_install.sh                     # 经 Traefik 探测健康端点

.env.example                                    # 「API 网关」配置段（14 键）与认证段两键
```

### 回归面清单（必然受影响的既有资产——实现时逐项同步）

| 既有资产 | 影响 | 处置 |
|----------|------|------|
| `tests/contracts/test_port_contract_equilibrium.py:169-202`（`TestAPISecurityServicePort`） | 端口整改后其 `REQUIRED_METHODS` 四个方法全部不存在；实现缺失即 `return` 的恒绿 | Task 2 迁入新契约文件并改为硬断言；`_get_impl`（`:27-37`）对另两个幽灵端口（等保专项）的静默返回不动 |
| `src/domain/value_objects/__init__.py:8`、`:112`（`AuthValidationResult` 导出） | `validate_api_auth` 退场后成为孤儿 | 移除导出（全仓零消费方） |
| `src/composition_root.py:791-800` | impl 字符串指向不存在的类 | Task 2 版本改 v2.0.0，Task 6 改 lambda 工厂 |
| `src/interfaces/api/auth.py:194-195` 之后 | 新增复用分支 | 与 Story 91-3 对 `:196-204` 的修改相邻不重叠——两 Story 先后落地时逐行复核 |
| `src/entrypoints/api_app.py:66-67` | 新增一行挂载 | 层序 ExceptionContext → ApiGateway → Session |
| `src/interfaces/api/exception_handlers.py:390-460`（`_handle_exception`） | 通用段（`:422-460`）的响应构造抽到共享函数，`:448` 的计数随之迁入 | 既有响应逐字段零变化（`test_exception_handlers.py` 的精确集合与结构断言全绿） |
| `tests/unit/interfaces/api/test_exception_handlers.py:227-394` | `expected_types` 精确集合相等 | 补六个新类（含顶部 import） |
| `tests/unit/domain/exceptions/test_code_ranges.py:125-166` | 子域 → 父域白名单 | 补 `("gateway", "business")` |
| `tests/integration/test_session_middleware_wiring.py:37-56` | 探测路径 `/openapi.json` 经网关需触达限流存储（Redis）——该用例原本不依赖 Redis | 两处探测路径改 `/api/v1/system/health`（网关豁免面），保持不依赖 Redis；层序断言扩展 |
| `tests/unit/interfaces/api/test_app_lifespan.py:163-172` | 以封闭字典替换 `get_resolver().resolve`，字典不含任何网关端口 | 零改动；它是接线函数必须惰性的现成哨兵——接线函数若在返回时 resolve 新端口，该文件与 `test_app.py` 的 15 处装配用例同时红 |
| `tests/environments.py:718-722` | 网关配额没有测试缺省时，既有套件全部共享 `127.0.0.1` 的 IP 桶——全量并行下必然互撞 | `os.environ.setdefault` 宽松缺省 + 回归锁 |
| `tests/integration/test_integration_rest_api.py`（17 处 `create_app()`）、`tests/acceptance/test_acceptance_rest_api.py`（`_real_app`，`:460`） | 全部请求改经网关：真实令牌经共享认证依赖，IP 桶取测试缺省 | 预期零改动全绿；出现差异按回归修复根因（不得以放宽网关或缺省值规避） |
| `tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix`（`:243-304`）、`_AUTH_EXEMPT_PATHS`（`:156-158`） | 矩阵把单条路由装入隔离应用（无网关）——继续证明路由级依赖独立可校验 | 零改动；`_AUTH_EXEMPT_PATHS` 成为网关透传面对账的单一事实源 |
| `tests/contracts/test_api_contract_rest_api.py`、`tests/contracts/test_api_contract_tools.py`（只调用 `create_app().openapi()`） | `openapi.yaml` 新增组件级响应 | 对账域不变（只比 paths 与操作）；零改动。`TestRuntimeOpenApiReconciliation`（`test_api_contract_rest_api.py:312-433`）同理 |
| `tests/unit/architecture/test_arch_rest_api.py:26-53`、`:140-166`、`:180-209` | AST 端点矩阵与禁 import 守护只覆盖 7-2 的 9 个模块 | 零改动；本 Story 新模块的同类守护写在 `test_arch_api_gateway.py` |
| `tests/unit/architecture/test_sqlalchemy_architecture.py:38` | 对 `src/domain/**/*.py` 全文（含 docstring 与注释）子串扫描 `import src.infrastructure` | 新增的 domain 文件不得出现该字样；测试零改动 |
| `tests/integration/test_integration_rest_api.py` 的 `_admin_headers`（`:307-320`，真实 JWT 服务签发的 admin 令牌） | 本 Story 后 `AuthConfig.from_env()` 带缺省 `iss`/`aud`，签发产物自然合规 | 零改动；它也是本 Story 验收构造 admin 令牌的先例 |
| `tests/unit/infrastructure/config/test_k8s_config.py:52-63` | 断言 ServiceMonitor 端点路径等于 `/metrics` | 随改，并在同文件补探针、注解、占位模式断言 |
| `tests/unit/infrastructure/config/test_auth_config.py:17-31`、`:60-100` | `AuthConfig` 新增两个键后的缺省值断言 | 同步 |
| `.env.example:14-17` | 认证段新增两键 | 追加 |
| `src/composition_root.py:515-530`（`auth_service` 工厂） | 直构改为经 `load_auth_config()`；全部 43 处 `create_app()`（7 个文件）因此依赖 `JWT_SECRET_KEY` 有效——`.env` 已入库且密钥 80 字符，无 `.env` 的环境会在装配用例上抛 `ConfigurationError` | 只动 `:519-520`；与 Story 91-3 对同一注册块的注入改动叠加，后落地者追加 |
| `src/infrastructure/security/jwt_service.py:47-69`、`:95-133`、`:135-159` | `_decode`、两处 `encode`、`verify_token` | 与 91-3 的行级边界见 Dev Notes「设计要点」 |
| k3s dev/test/prod（自动同步，约 15–20 分钟） | 入口默认启动 REST，而集群没有依赖服务与密钥——Pod 会起来即崩 | base Deployment 的占位模式环境变量必须与新镜像同一提交到达（DC-13）；同步后以只读 `kubectl get pods -A` 留痕 |
| `deploy/kubernetes/metrics/prometheus.yaml:172-214` | 两个应用任务的抓取路径为缺省的 `/metrics` | 改为 `/api/v1/system/metrics` |
| `deploy/app/docker-compose.yml` 的 `embedding-api`（`:440-452`）与 `embedding-api-gpu`（`:482`） | 与应用镜像共用入口脚本，但带 `command:`——走入口脚本「带参 `exec "$@"`」路径 | 零改动、不受入口改动影响；CI 的 ci.yaml/cr.yaml 起开发栈只用到这两个服务，工作流中没有 `docker run` 应用镜像的冒烟步骤 |
| `tests/deploy/test_ci_cd_pipeline.py:391-404` | 只断言入口脚本存在且可执行 | 不受影响；不在四目录回归内 |
| `docs/delivery/QUICK_SETUP.md`、`LINUX_INSTALLER.md` | 前者是开发者环境搭建指南，后者是 DEB/RPM/AppImage 原生打包指南——都不含 compose 安装包的访问地址说明 | 零改动（访问地址只存在于 `install.sh` 的输出） |

### 前一个故事学习经验 Lessons Learned from Previous Story

**来源:** [Story 7-2-rest-api-interface](./7-2-rest-api-interface.md)（含五轮审查周期与遗留项清偿）、[Story 91-3-token-session-lifecycle](./91-3-token-session-lifecycle.md)、[Story 91-1-api-auth-unification](./91-1-api-auth-unification.md)

**关键学习/Key Learnings:**
- 「挂载即激活」会把未认证端点直接暴露：7-2 Round 2 发现 crawler 4 个端点零认证即上线（P0）——逐端点挂依赖靠自觉，结构性保证要靠入口默认拒绝
- 认证守卫单点化（91-1）之后，任何新的校验入口都必须复用 `get_current_user_dependency`——再写一套令牌校验就是新的绕过面
- 中间件接线三要点：惰性解析（挂载早于 bootstrap）、中间件只依赖注入的 Callable、三层测试（真实链冒烟 / 层序断言 / 单测）
- 「仅接线不验行为」会产生恒绿：等保契约测试在实现缺失时静默返回、验收里的空操作步骤——本 Story 的契约测试必须 fail-loud，验收步骤必须写真实断言
- 跨事件循环死实例是全量并行的头号假失败源：REST 验收用文件级共享循环 + setup/teardown 双清 resolver 缓存才稳定
- 端口协议签名随实现同步的教训（7-2 清偿中 `TokenBlacklistPort.add` 补 `ttl`）——端口契约在 Task 0 一次定清

**应用到本故事/Applied to This Story:**
- [ ] 网关是默认拒绝的入口：新增路由不登记即受保护，透传面与运行时路由表对账
- [ ] 认证只经共享认证依赖，不直连 `JWTService`；每请求一次校验由调用计数断言锁定
- [ ] `api_gateway_wiring()` 照 `session_middleware_wiring` 的惰性形态；三层测试齐备
- [ ] 契约测试删除静默返回；验收照 7-2 的事件循环与清理纪律
- [ ] 变异实证逐循环执行——默认规则、fail-closed、原子脚本三处是恒真断言的高危点

### Git 情报（近期提交模式）

- `1e62f66e`（7-2 交付）：路由工厂与中间件的接线形态——网关中间件沿用「组合根提供接线参数、入口层只负责挂载」的结构
- `71f91b09`、`38ea7de5`、`6a9623a5`、`1b22505d`（7-2 遗留项清偿）：认证类改动一律「先红后绿」+ 独立评审；组合根「零私有函数纪律」——新增端口以 `register_port(impl=lambda resolver: ...)` 形式注册
- `aee88f50`（7-2-DF35 热修）：令牌校验的绕过面由对抗性测试暴露——网关的「伪造转发头」「轮换可控头」场景同属此类，须有端到端断言
- `bcce43b2`（cr.yaml 交叉并行回归）：PG 连接泄漏按压力回收、全局聚合出并发对照——本 Story 的并发与性能用例不对全局计数做等值断言，自建引擎在用例循环上 dispose
- 测试文件命名不含故事编号；新增文件一律功能性命名

---

## 🤖 开发代理记录 Dev Agent Record

### 使用模型 Agent Model Used

| 配置项 | 值 |
|--------|-----|
| **Model** | Claude Code (glm-5.4) |
| **Version** | create-story workflow（`bmad-create-story` skill） |
| **Execution Date** | 2026-11-30 |

### 调试日志引用 Debug Log References

| 配置项 | 路径 |
|--------|------|
| **Workflow Config** | `.claude/skills/bmad-create-story/workflow.md` |
| **Template** | `.claude/skills/bmad-create-story/template.md` |
| **Epic 配置** | `_bmad-output/planning-artifacts/epics_v1.0.md`（Epic 7，L2565-2995；Story 7.3，L2693-2733） |
| **架构文档** | `docs/architecture/architecture.md`、`docs/architecture/interface-design.md`、`docs/architecture/arch-appendix.md` |
| **前一个 Story** | `_bmad-output/implementation-artifacts/stories/7-2-rest-api-interface.md` |
| **Sprint 状态** | `_bmad-output/implementation-artifacts/sprint-status.yaml` |
| **Checklist** | `.claude/skills/bmad-create-story/checklist.md` |
| **前置留项源** | `_bmad-output/implementation-artifacts/deferred-work.md`（L461、L467、L479、L515） |

### 完成清单 Completion Notes List

- [x] 故事需求从 `epics_v1.0.md` 提取（Story 7.3，L2693-2733）
- [x] 架构约束从 `architecture.md` 提取（ADR-010、§13.5、依赖方向矩阵）
- [x] 前一个故事学习经验整合（Story 7-2、91-1、91-3）
- [x] 状态设置为 `ready-for-dev`
- [x] SDD+TDD 融合开发要求定义完成
- [x] 项目结构对齐统一规范
- [x] 终极上下文引擎分析完成——已创建全面的开发者指南
- [x] AC 一致性校验完成（五维结果见 Dev Notes「AC 一致性校验」）
- [x] 用户裁定（2026-11-30）六项已落档（Dev Notes「用户裁定」）；据此新增 AC-10 ~ AC-12 与 Task 8 ~ Task 10
- [x] 文档审查 Round 1（2026-11-30）完成——72 项修复见「文档审查修复」；审查新增的两项范围扩展记入「用户裁定」第 9 条（待追认）

### 文件清单 File List

**创建的文件/Created Files:**
- `_bmad-output/implementation-artifacts/stories/7-3-api-gateway-unified-entry.md`

**待创建的文件/To Be Created (Dev Story 实施):**
- `src/domain/ports/rate_limiter.py` - 令牌桶基础端口
- `src/domain/ports/injection_detector.py` - 注入检测基础端口
- `src/domain/value_objects/gateway_request.py`、`gateway_decision.py`、`rate_limit_policy.py` - 网关值对象
- `src/domain/services/gateway_route_policy.py` - 路由策略模型与缺省路由表
- `src/domain/exceptions/gateway_exceptions.py` - 网关异常族
- `src/infrastructure/config/gateway.py` - 网关配置
- `src/infrastructure/security/api_security_service_impl.py` - 网关服务实现
- `src/infrastructure/security/token_bucket_rate_limiter.py` - Redis 令牌桶实现（含 Lua 脚本）
- `src/infrastructure/security/injection_detector_impl.py` - 正则注入检测实现
- `src/interfaces/api/auth_context.py` - 请求级认证上下文
- `src/interfaces/api/middleware/api_gateway.py` - 网关中间件
- `tests/contracts/test_port_contract_api_gateway.py`、`tests/contracts/test_api_contract_api_gateway.py` - 契约测试
- `tests/unit/` 下的单元测试（见「项目结构说明」），其中交付面断言为 `tests/unit/infrastructure/config/test_app_image_entrypoint.py`、`test_app_image_dockerfile.py`、`test_delivery_linux_installer.py`
- `tests/unit/architecture/test_arch_api_gateway.py` - SDD 架构验证
- `tests/integration/test_integration_api_gateway.py` - 集成测试（真实 Redis）
- `tests/acceptance/test_acceptance_api_gateway.feature` / `.py` - Gherkin 场景与 BDD 步骤实现

**待修改的文件/To Be Modified (Dev Story 实施):** 见「项目结构说明」与「回归面清单」，分四组——
- 源码：`src/composition_root.py`、`src/entrypoints/api_app.py`、`src/domain/ports/api_security_service.py`、`src/domain/value_objects/api_security_result.py` 与其 `__init__.py`（移除 `AuthValidationResult`）、`src/domain/exceptions/_code_ranges.py` 与其 `__init__.py`、`src/infrastructure/config/auth.py`、`src/infrastructure/security/jwt_service.py`、`src/interfaces/api/auth.py`、`src/interfaces/api/exception_handlers.py`
- 测试基建与既有测试：`tests/environments.py`、`tests/contracts/test_port_contract_equilibrium.py`、`tests/unit/domain/exceptions/test_code_ranges.py`、`tests/unit/interfaces/api/test_exception_handlers.py`、`tests/unit/interfaces/api/test_auth_dependency.py`、`tests/unit/infrastructure/config/test_auth_config.py`、`tests/unit/infrastructure/security/test_jwt_service.py`、`tests/unit/infrastructure/config/test_k8s_config.py`、`tests/integration/test_session_middleware_wiring.py`
- 文档与台账：`docs/api/openapi.yaml`、`docs/architecture/architecture.md`、`docs/architecture/interface-design.md`、`docs/architecture/sisys-uni-exception-design.md`、`.env.example`、`_bmad-output/implementation-artifacts/deferred-work.md`、`stories/1-12-equilibrium-level-3-compliance.md`、`stories/7-2-rest-api-interface.md`
- 交付面：`scripts/entrypoint.sh`、`deploy/docker/dockerfile.app`、`deploy/kubernetes/apps/sisys/base/` 下的 `deployment.yaml`、`service.yaml`、`prometheus-servicemonitor.yaml`、`deploy/kubernetes/metrics/prometheus.yaml`、`delivery/sisys-linux-installer/linux/` 下的 `docker-compose.yml`、`install.sh`、`.env.example`、`configs/traefik/traefik.yml`、`delivery/sisys-linux-installer/tests/verify_install.sh`

---

## 📊 故事详情 Story Details

| 配置项 | 值 |
|--------|-----|
| **Story ID** | 7.3 |
| **Story Key** | 7-3-api-gateway-unified-entry |
| **File** | `_bmad-output/implementation-artifacts/stories/7-3-api-gateway-unified-entry.md` |
| **Status** | `ready-for-dev` |
| **Epic** | Epic 7: 多触点用户界面与 API 集成 |
| **价值组** | 多触点操作与监控能力——API 统一入口与安全 |
| **优先级** | P0-3（`epics_v1.0.md:2578`；执行优先级与关键路径「7.1 ∥ 7.2 → 7.3」见 `epics_v1.0.md:4094`） |
| **覆盖 FR** | FR-UI-03（P0，`prd.md:1933`）；关联 NFR-IF-05（`prd.md:2557`）、FR-SC-01（认证与 RBAC）、COMP-02；交付面回头修复关联 Story 0-16（Linux 安装包）与 Story 1-13（K8s 清单） |
| **来源** | epics Story 7.3 + ADR-010 + Story 1-12 阻塞项 + 7-2 代码审查留项（见文件头）+ 用户裁定（2026-11-30，见 Dev Notes「用户裁定」） |

### 完成总结 Completion Summary

1. [x] All tasks defined 所有任务定义完成
2. [x] All acceptance criteria specified 所有验收标准已定义
3. [x] Architecture constraints extracted 架构约束已提取
4. [x] Previous story learnings integrated 前一个故事学习经验已整合
5. [x] Sprint status synced to `ready-for-dev`

### 偏离声明（OD-n 前缀）

| OD | Gap（四要素：描述 / 触发条件 / 归宿 / 承接方） | V1 归宿 |
|----|-----------------------------------------------|--------|
| OD-1 | **网关形态与 ADR-010 字面不同** — 描述：ADR-010 与 epics 的 Given 写的是外置网关「Kong/Traefik」；本 Story 落地为进程内网关链（`create_app()` 装配），Traefik 只承担传输层入口（Linux 安装包内随本 Story 配置可达）。OSS Traefik 缺角色路由与注入检测，JWT 插件属商业版，Kong OSS 限流无令牌桶 — 触发条件：首次生产部署（届时评估在 Traefik 叠加 IP 级粗粒度限流与安全头作为第一道防线）— 归宿：交付加固专项 — 承接方：届时立项（随 Subtask 0.8 登记 `deferred-work.md`） | 交付加固专项 |
| OD-2 | **epics 名义测试文件不落位** — 描述：epics 指定 `tests/unit/interfaces/test_api_gateway.py`、`tests/integration/test_api_gateway_integration.py`、`tests/e2e/test_api_gateway_e2e.py`；按项目四目录规范与功能性命名落位（映射见「测试分类与归属」注记），端到端语义由验收承载 — 触发条件：`tests/e2e/` 目录启用时 — 归宿：Story 维护期 — 承接方：本 Story 收尾注记 | — |
| OD-3 | **PT-03 防伪造 X-Tenant-ID 无法在本 Story 闭环** — 描述：7-2-OD-8（`deferred-work.md:467`）把 PT-03 归到 7-3，但 JWT 无租户声明、`User` 实体无租户字段，网关没有可信租户来源可提取注入。补偿控制：限流键不取 `X-Tenant-ID`（PT-15 闭合）、文档端点与指标端点在入口收口；差距：文档族 8 个端点仍按客户端头选取租户，跨租户读写只能由多租户专项关闭 — 触发条件：多租户专项立项（须在 Story 91-3 之后——租户应进会话快照而非仅令牌声明）— 归宿：多租户专项 — 承接方：届时立项 | 多租户专项 |
| OD-4 | **限流缺省值与 `GATEWAY_*` 配置字段属架构扩展** — 描述：PRD、epics 与 architecture.md 对速率/突发数值零定义，NFR-IF-05「速率限制准确率 100%」无口径；14 个配置字段在架构中无既有定义 — 触发条件：压测基线到位或架构评审 — 归宿：架构评审 — 承接方：ADR-010 修订文本登记缺省值，评审时复核 | 架构评审 |
| OD-5 | **openapi 不逐操作挂 429/413 响应引用** — 描述：只在 `components.responses` 定义并在 `info.description` 说明；7-2 的约束性声明「7-3 不扩契约」与既有对账用例的稳定面优先 — 触发条件：契约治理专项（Story 7.6 协同）— 归宿：契约治理专项 — 承接方：届时立项 | 契约治理专项 |
| OD-6 | **Windows 与 macOS 安装包不随本 Story 收口** — 描述：两包是与 Linux 版互不复用的独立副本，没有 Traefik，镜像名与文档停留在旧版本，环境变量名同样与应用不符（用户裁定：收口范围为 Linux 安装包 + k3s 清单口径）— 触发条件：安装包治理专项立项 — 归宿：安装包治理专项 — 承接方：届时立项（Task 0 落档 `deferred-work.md`） | 安装包治理专项 |
| OD-7 | **CORS 策略不在本 Story** — 描述：7-2（`:721`）把「CORS 零配置」归到 7-3/部署面；本 Story 没有合法来源清单，预设即臆测 — 触发条件：浏览器前端接入立项（Story 7.4、Epic 21/22）——届时预检请求（OPTIONS）须在路由策略中透传 — 归宿：前端集成专项 — 承接方：届时立项 | 前端集成专项 |
| OD-8 | **refresh/logout 弱形态收口的归宿由 7-3 改判 91-3** — 描述：7-2（`:84`）注记「既有弱形态…收口归 7-3」；应用侧的端点语义改造（登出吊销会话、刷新轮换、补 401/503）已由 Story 91-3 承载，网关侧只负责把它们列入透传面（台账约束②）— 触发条件：Story 91-3 实施 — 归宿：Story 91-3 — 承接方：Story 91-3 | — |
| OD-9 | **注入检测不扫描请求体** — 描述：`interface-design.md:1512` 要求防 SQL/XSS 注入，未限定范围；本 Story 只检路径、查询串与请求头——文档正文天然含代码与 SQL 样例，请求体由应用层 Schema 校验与参数化查询防护 — 触发条件：安全检测引擎专项（WAF 或 ML 分类器）立项 — 归宿：安全检测引擎专项 — 承接方：届时立项（`InjectionDetectorPort` 即替换点） | 安全检测引擎专项 |
| OD-10 | **性能口径与可用性的承载方式属架构扩展** — 描述：epics「Gateway 路由延迟 P95<50ms」无测量对象定义，architecture.md 无对应 NFR（「路由决策延迟」特指 UDMR）；「API 可用性≥99%」不可在测试中证明 — 触发条件：性能基线专项或架构评审 — 归宿：架构评审 — 承接方：同 OD-4 | 架构评审 |
| OD-11 | **网关时延指标与拒绝事件不进指标体系与事件总线** — 描述：`MetricsPort` 无通用计数器与直方图；异常指标 `sisys_exception_total` 也未接入 `/api/v1/system/metrics` 端点（`metrics` 端口工厂不聚合 `exception_metrics`）——网关拒绝事件只经结构化日志与该指标的进程内计数呈现，不发布领域事件 — 触发条件：可观测性专项（7-2 OD-9 关联）或安全事件管道立项 — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-12 | **等保接线遗留不随本 Story 清除** — 描述：`storage_encryption_service`、`container_security_service` 两个幽灵端口与 `equilibrium_security` 路由挂载（该路由以模拟数据作答——`equilibrium_security.py:237-248`，`/intrusions/stats` 被先声明的 `/intrusions/{event_id}` 遮蔽——`:258`、`:325`）仍归等保合规接线专项；`7-2-DF3` 的论据就地勘正 — 触发条件：等保合规接线专项立项 — 归宿：等保合规接线专项 — 承接方：届时立项 | — |
| OD-13 | **k3s 运行环境不在本 Story** — 描述：集群内没有应用的任何依赖服务与 Secret，入口以显式占位模式过渡（`SISYS_ENTRYPOINT_MODE=placeholder` 写入 base Deployment）；IngressRoute、各环境 Secret、依赖服务、REST 进程内存上限、`JWT_SECRET_KEY` 的注入方式与数据库迁移都待专项。应用只有一条健康路由，就绪探针与存活探针打同一端点——限流存储不可达期间 Pod 仍为 Ready 而返回 503，独立的就绪端点同归专项 — 触发条件：k3s 运行环境专项立项（届时移除占位模式环境变量与对应断言）— 归宿：k3s 运行环境专项 — 承接方：届时立项 | k3s 运行环境专项 |
| OD-14 | **角色路由只做粗粒度功能级** — 描述：`interface-design.md:1511` 要求「精细路由控制」；网关只覆盖 admin 路由族的功能级授权（OWASP API5:2023），对象级授权（API1:2023）与对象属性级授权（API3:2023）留在应用层 — 触发条件：授权深度治理立项 — 归宿：授权深度治理专项 — 承接方：届时立项 | 授权深度治理专项 |
| OD-15 | **实施指南引用悬空** — 描述：epics（`:2732-2733`）指向 `sdd-tdd-fusion-guide.md` 的「接口层测试示例」，该节不存在 — 触发条件：Story 维护期 — 归宿：维护期随手项 — 承接方：本 Story 收尾注记 | — |
| OD-16 | **Linux 安装包 HTTPS 取 Traefik 默认自签证书** — 描述：路由可达但浏览器告警，未提供客户证书的挂载点（用户裁定）— 触发条件：出现企业证书需求 — 归宿：安装包治理专项 — 承接方：届时立项 | 安装包治理专项 |
| OD-17 | **同族遗留不随本 Story 修复（新发现）** — 描述：①dev 与 prod 两个 overlay 的 `kustomization.yaml` 各有重复的 `patches:` 键，后者覆盖前者（`dev/kustomization.yaml:38`、`:70`，`prod:38`、`:70`；test 只有一个键，其 Deployment 补丁生效）；②ServiceMonitor 不在 kustomization 资源列表且 `matchNames` 与实际命名空间不符，Prometheus `sisys-app` 任务的标签选择器与 Service 实际标签不符；③`dockerfile.app:43` 构建期类型检查用了 `--ignore-missing-imports` 并以 `\|\| echo` 吞掉结果；④应用没有首个管理员账号的初始化路径，而安装脚本打印 admin 凭据；⑤安装包 `.env.example:5` 的仓库地址与 `install.sh:434` 写入的不一致；⑥交付形态没有嵌入服务；⑦`deploy/kubernetes/k8s/` 下两份旧清单（探针 `/health/live`、`/ready`、`/startup`，注解 `/metrics`，镜像 `app:latest`）不在 AC-11 范围；⑧安装包的 Redis 无密码（本 Story 后只绑回环，加密码与安装脚本生成凭据另案）— 触发条件：随各自专项立项 — 归宿：分属 k3s 运行环境、安装包治理、构建链治理专项 — 承接方：届时立项 | — |
| OD-18 | **访问令牌只部分对标 RFC 9068** — 描述：补齐 `typ=at+jwt` 与 `iss`/`aud` 的签发和校验，但不加 `client_id` 声明（本仓无 OAuth 客户端概念）、不强制 RS256（RFC 9068 §2.1 要求支持 RS256；密钥形态见 DC-10）；`jti` 由 Story 91-3 补 — 触发条件：接入外部资源服务器或授权服务器时 — 归宿：安全加固专项 — 承接方：届时评估 | 安全加固专项 |
| OD-19 | **限流维度不设角色层** — 描述：`interface-design.md:1510`（§8.3）写「按用户/角色限流」；本 Story 落地为 IP、认证端点、用户三层，角色维度没有独立的配额口径 — 触发条件：架构评审 — 归宿：架构评审 — 承接方：Subtask 0.5 同步该节的落地口径，评审时复核 | 架构评审 |
| OD-20 | **分块请求在应用内拒绝、不在边缘缓冲** — 描述：带 `Transfer-Encoding` 的请求一律 411；在边缘把分块请求缓冲成定长（Traefik `buffering` 中间件）可让分块客户端照常工作，但会为大文件上传增加一次落盘；脚本经 EVAL 每次随请求传输（`L1CachePort` 无 `evalsha`）— 触发条件：出现必须支持分块上传的客户端，或入口链的 Redis 往返带宽成为瓶颈 — 归宿：交付加固专项 — 承接方：届时评估 | 交付加固专项 |

### 🔧 文档审查修复 Docs Review Fixes [文档审查/修订必选]

> 如果本 Story 经过 `bmad-review-adversarial-general` 审查，在此记录所有对故事文件的修复项。
> **编号规则：** `R<n>-<nn>` = 文档审查第 n 轮第 nn 项（与代码审查留项的 `D#`、偏离声明的 `OD-n` 分属三个命名空间）。修复项的承载章节见「修复方案」列。

**Round 1（2026-11-30 起稿、2026-12-04 提交；v1.2.0）——72 项：P0×3 + P1×18 + P2×41 + P3×10**
取证方式：D1 四视角代码调研（认证链与令牌 / 网关落位面 / 交付面 / 测试基建与锚点，193 条行号锚点机械核对）+ D2 三视角审查（安全与科学性 / 一致性与可实施性 / 测试判别力与验收审计，含对 D1 结论的反向质证）+ 业界对标（MDN、Envoy、nginx、Redis、Traefik、RFC、OWASP 一手原文）。调研结论中的关键事实经主会话对照源码独立核实后采信。**证伪留痕**（被实测或推演推翻的调研/审查结论，不落文，防后续轮重推）：①调研员建议把 `auth.py:196-203` 抽成 `authenticate` 函数——与 Story 91-3 对同段的改动冲突，改为「共享闭包显式传参、闭包体零改动」；②「`session_middleware_wiring` 止于 `:3984`」——实为 `:3968-3987`，原文正确；③对 `jose/jwt.py` 两处行号的「勘正」（`:354-357`→`:353-356`、`:187`→`:186`）——`grep -n` 实测反向，原文正确；④「带 `has_any_role("admin")` 的端点函数 6 个」——实为 5 个端点函数 + 1 个辅助函数；⑤审查员建议用「外层探针中间件在 `call_next` 返回后读上下文」验证还原——外层读到的是自身任务的上下文，机理不成立，改为 call-through 间谍；⑥「overlay 重复 `patches:` 键致 `kubectl kustomize` 渲染失败」——实测渲染通过；⑦「fail-fast 使无密钥环境的既有用例大面积变红」——`.env` 已入库，属假想面。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R1-01 | 可信代理缺省含全部内网段——安装包拓扑（内网客户端 → Traefik → 应用）下内网客户端被当作可信代理跳过、全部坍缩为 Traefik 容器地址，共享一个 IP 桶与一个登录桶（AC-4、AC-6、AC-12 在指定交付形态下不成立） | P0 | 缺省改仅回环 `127.0.0.0/8,::1`；安装包为 `sisys-network` 固定网段、Traefik 取静态地址、应用显式 `GATEWAY_TRUSTED_PROXIES`；REST 启动加 `--no-proxy-headers`；IPv4 映射地址归一、IPv6 按 /64 入键、回退对端记 WARNING（AC-6、AC-12、DC-7、设计要点、安装包网络形态、Task 7、Task 10 循环 B） |
| R1-02 | 安装脚本 `pull_images()` 硬编码拉取 `sisys/app:latest` 且失败即硬退出（`install.sh:476-520`），与 `SISYS_REGISTRY`/`SISYS_IMAGE_TAG` 无关——实机验收必在拉取阶段中止，而 Task 10 未覆盖该段 | P0 | 按 `.env` 组装应用镜像名、清单补 RabbitMQ 镜像、应用镜像拉取失败仍硬退出（AC-12、Task 10 循环 C） |
| R1-03 | 安装包无 schema 迁移步骤、镜像内无迁移脚本——安装后除健康检查外全部数据库端点 500，原五条验收恰好看不出 | P0 | 镜像生产阶段 COPY `deploy/postgresql/alembic`；compose 增一次性 `sisys-migrate` 服务，应用在其成功结束后启动；AC-12 增「不存在的账号登录得 401」探针（AC-11、AC-12、Task 9 循环 B、Task 10 循环 D；用户裁定第 9 条，待追认） |
| R1-04 | 请求体上限与既有端点契约不相容：上传层 100 MiB 恰等于 `XLARGE_PART_SIZE`，分片端点的 multipart 封装开销必超限；标准层 2 MiB 小于归档 `evidence_blob` 上限 10485760 字符；批量层把应用允许的 20 GB/批静默收紧 | P1 | 三层上限对齐应用契约：上传层 `XLARGE_PART_SIZE` + 1 MiB、批量层 `MAX_BATCH_SIZE` + 1 MiB（新键 `GATEWAY_MAX_BODY_BYTES_BATCH`）、归档 POST 归上传层；Task 11 增跨层对账（AC-5、路由表、配置表、Task 3、Subtask 11.5） |
| R1-05 | 只查 `Content-Length` 留下分块请求绕过——上传处理器把整个分片读进内存后才判大小，网关上限是唯一的读前防线 | P1 | 新增 `GatewayLengthRequiredError`（`EXCEPTION_505` → 411，RFC 9110 §15.5.12），非豁免路由带 `Transfer-Encoding` 即拒；异常族六类、验收增 1 场景（AC-5、异常契约、Task 1/6/7、场景表） |
| R1-06 | 限流之前的正则检测面对无界输入——uvicorn `[standard]` 的 httptools 对请求行与请求头没有长度上限 | P1 | 体量上限模块常量（请求行 ≤ 8 KiB、请求头 ≤ 100 个且 ≤ 16 KiB）与 `stage="request_size"`；线性性行为锁（AC-5、Task 5、Task 7 循环 B） |
| R1-07 | 注入特征集不可满足：反引号既是恶意语料（「反引号命令」）又是良性语料（Markdown 行内代码）；待检请求头范围未定义；解码层数与 `+` 语义未定；穿越样本在路径段时期望码二义 | P1 | 命令替换只认 `$(`…`)`；待检头为除 `Authorization`、`Cookie` 外全部；查询串按表单规则解码至多两层；路径段穿越 400、查询串与请求头穿越 403（AC-5、Task 5、Task 7、场景表） |
| R1-08 | admin 门的计数与形态失准：`audit.py:134` 的门在辅助函数 `_require_admin`（`:122`）内、被 5 个端点调用——不是「6 个端点函数」，Subtask 11.4 的 AST 对账按字面必红 | P1 | AST 同时收集直接的 `has_any_role("admin")` 与经模块级辅助函数的间接调用，经运行时路由表换算操作集合（AC-3、Subtask 11.4） |
| R1-09 | Task 0 改写端口声明层，但 v2 端口签名引用 Task 2 才实现的值对象——提交时 mypy 钩子红、契约测试红因是 ImportError，不满足「失败原因为实现缺失」 | P1 | 声明层挪到 Task 2 循环 C（Subtask 2.9–2.12）；Task 0 只落契约测试（注册表维度）与规范，`src/` 零改动；消除 v2.0.0 在 Subtask 0.2 与 Task 6 的双写（Subtask 0.2、Task 2） |
| R1-10 | 「经契约门禁判定为不兼容变更并递增主版本」不可执行——`ContractGate.check_compatibility` 在原位改写 Protocol（同一类对象）时整体跳过方法集比对，必判兼容 | P1 | 契约测试内以冻结的 v1 Protocol 夹具为 old_spec 调 `ContractGate`，断言不兼容、四个「Removed method」与 `version == "v2.0.0"`（端口契约清单、Task 2 循环 C） |
| R1-11 | `tests/contracts/` 首次出现真实服务依赖——运行时 400/401/403/413/429 断言需要真实 Redis 与登录链，该目录零 `redis` marker、零 skip | P1 | 契约文件只留 yaml 与「共享构造函数渲染的错误体」（零服务）；全量装配真实链归集成文件（API 契约、Task 7 循环 D） |
| R1-12 | Subtask 11.4 的对账域未限定 `/api/v1`——`/docs` 等文档路由是透传路由，全域必不等；「AST 收集助手复用」名实不符（既有助手只发现函数名、不解析路由） | P1 | 对账域限定 `/api/v1`；路由换算经 `APIRoute.endpoint.__name__` 自写（Subtask 11.4） |
| R1-13 | 紧配额场景只钉容量、没钉补充速率——用户层缺省每秒 5 个令牌，「8 次请求恰 5 个 2xx」对正确实现也会漂移成 6~7 个 | P1 | 紧配额场景同时钉该层每分钟 1 个令牌（AC-4、场景表、验收规范） |
| R1-14 | 「被网关拒绝」不可判别——应用侧 admin 门同样返回 403 + `EXCEPTION_204`，摘除网关角色路由后场景仍绿 | P1 | 场景与验证标准断言 `context.stage == "role_routing"`（AC-3、场景表） |
| R1-15 | 「每请求恰一次」缺全链组合面测试（Task 6 只测服务层、Task 7A 只测路由级）；`authenticate` 的形态与归属二义，调研建议的抽函数方案会与 Story 91-3 对 `auth.py:196-201` 的改动重叠 | P1 | 钉死「`authenticate(token)` ≡ 共享闭包显式实参调用、闭包体零改动」与 Bearer 提取规则；Task 7 循环 D 增全链 `wraps` 断言（AC-2、端口契约、设计要点、Task 7） |
| R1-16 | 钦定的 `TestClient` 载体构造不出三个关键断言：无 `client` 参数、对端恒为非 IP 的 `"testclient"`；`raw_path` 含查询串；应用运行在 portal 线程使「响应返回后还原」恒真 | P1 | 中间件单测改 `httpx.AsyncClient(transport=ASGITransport(app, client=…))` + 解析函数直测；还原义务以 call-through 间谍锁定（Task 7 循环 B/C、测试分类） |
| R1-17 | admin 用户「建真实角色分配」在角色名全库唯一（`RoleModel.name unique`）与 xdist 多 worker、cr.yaml 双进程下随机红 | P1 | 照 7-2 先例取「真实用户行 + 真实 `JWTService` 签发的 admin 令牌」，不落角色行；注明 91-3 落地后由其回归面承接（验收规范、行级边界核对清单④） |
| R1-18 | `203.0.113.0/24` 的确定性地址分配在 cr.yaml 双进程锁步时同一场景共桶；「可信表置空」场景落在 `ip:127.0.0.1` 共享桶 | P1 | 客户端地址改 `198.18.0.0/15` 内每场景随机唯一地址，经 `ASGITransport(client=…)` 直设对端（验收规范、隔离约束） |
| R1-19 | 安装包基础设施端口发布在全部网卡，Redis 无密码且持有令牌吊销与限流状态——内网任意主机删键即可让限流失效、已吊销令牌复活；故事只关了 8080 | P1 | 基础设施端口只绑 `127.0.0.1`，运维访问经 SSH 隧道（AC-12、Task 10 循环 B；用户裁定第 9 条，待追认） |
| R1-20 | 抽取共享构造后处理器若保留 `_record` 即指标双计；「423 locked 分支」指代不明（`:423` 是 `to_dict()` 行） | P1 | 写明 `:448` 的计数随构造迁入并删除；消歧为「HTTP 423 Locked 分支（`:404-420`）」；增单次计数断言与变异（Task 1 循环 B） |
| R1-21 | AC-9「`sisys_exception_total` 可见新类型」不可经 HTTP 验证——该指标未接入 `/api/v1/system/metrics` | P1 | 改为替身行为断言，并把缺口并入 OD-11（AC-9、OD-11） |
| R1-22 | 限流层级包含关系自相矛盾：AC-4 写「IP 层=全部非豁免路由」，路由表里登录与刷新只走认证端点层 | P2 | 统一为「认证端点层取代 IP 层」并补单测与变异（AC-4、路由表、Task 6） |
| R1-23 | 三处二义：`GatewayDecision.rate`「约束最紧的那一层」与「已认证取用户层」并存；非 429 的拒绝响应是否带 `X-RateLimit-*` 未说明；`retry_after_seconds` 无定义式 | P2 | 钉死为「已认证取用户层、未认证取匿名层」；该组头只在放行响应与 429 上；`retry_after = ceil((1 − 当前令牌数) ÷ 补充速率)`，下限 1（数据模型、AC-4） |
| R1-24 | 同一键被不同策略的调用方共享时，对侧写入的大余量会放大本侧配额 | P2 | 端口契约增「余量按调用方容量封顶、按调用方速率补充」与单测、变异（AC-4、端口契约、Task 4） |
| R1-25 | Lua 数值语义未交代：Lua number 被截断为整数回复、`SET` 浮点漂移、fakeredis 缺省返回 `bytes` 与生产 `str` 不一致 | P2 | 余量与时间戳以十进制字符串存储与返回；单测用 `decode_responses=True`（端口契约、Task 4） |
| R1-26 | interfaces 层不能 import `GatewayConfig`——`interfaces-no-infrastructure` 是传导禁令，类型注解与 `TYPE_CHECKING` 导入都算 | P2 | `config` 以不透明对象承接、注解用 `Any`（Task 7 循环 D） |
| R1-27 | 500 形态没有可复用的构造——`_handle_unexpected_error` 是绑定方法且运行在 `ServerErrorMiddleware`（无 `request_id`） | P2 | 中间件自构并写明体与头；`logger.exception` 留在中间件的 except 内（Task 7 循环 C） |
| R1-28 | 行级边界表漏 `auth.py`；91-3「刷新令牌增 `jti`」不准（`jti` 已有，只增 `sid`） | P2 | 补 `auth.py` 行并勘正；核对清单增第④条（91-3 承接本 Story 验收文件）（行级边界表） |
| R1-29 | DC-11 备选 A「破坏 6 处测试直构」失实——`AuthConfig(…)` 直构 22 处且不受影响，真破坏面是 `from_env()` 的 5 处调用与「空密钥缺省」契约 | P2 | 勘正论据（DC-11） |
| R1-30 | `load_auth_config()` 连带校验口令策略，与 DC-11 备选 B 的论据相左 | P2 | 写明校验集为 `validate()` 全集并给出理由（职责错位的是让 `JWTService` 校验口令策略）（AC-10、设计要点） |
| R1-31 | 91-3 删除 `TestJWTExpiresAt` 后「decode 调用次数不增」失去守护；「算法集仍显式」没有断言 | P2 | 本 Story 自有「decode 恰一次、`algorithms` 恒为单个算法」两条断言与变异（AC-10、Task 8 循环 C） |
| R1-32 | AC-2「每请求认证服务恰被调用一次」未限定受保护端点——登录与刷新的处理器自身各调用一次 `verify_token`（`auth.py:258`、`:291`） | P2 | 限定为受保护端点并注明（AC-2、设计要点） |
| R1-33 | 验收「不验签解码读 claims」未钉方法——带 `aud` 的令牌经不带 `audience` 的 `jwt.decode` 必被拒 | P2 | 钉 `jose.jwt.get_unverified_claims` / `get_unverified_header`（场景表） |
| R1-34 | 场景「篡改签名」以翻改字符构造，只会命中规范编码校验，测不到验签 | P2 | 改为以另一密钥签发的令牌（场景表） |
| R1-35 | 场景「不产生登录失败审计行、不触发账户锁定」不可构造（无效刷新令牌无可归属账号，刷新路径无锁定逻辑；共享库上的绝对零行断言是假红源） | P2 | 改断言响应（前三次应用 401 + 205，第四次网关 429 + 501）（场景表） |
| R1-36 | 网关验收未指定 `xdist_group` 与 `redis` marker——每场景全量重建应用并真实登录，不入组会被 loadgroup 拆到多 worker 叠加 PG 池 | P2 | 文件级 `xdist_group("blm-planning-perf")`、场景级 `redis` marker（验收规范） |
| R1-37 | `kubectl kustomize` 渲染断言写成「无 kubectl 即 `pytest.skip`」放在单元目录——CI 工作流不带 kubectl，等于永不执行的断言，触「单元测试 CI 零 skip」红线 | P2 | 渲染移出四目录，作为 Task 9 的 DoD 手工留痕；单元测试只做纯 YAML 解析（AC-11、Task 9 循环 C） |
| R1-38 | 「四处指标路径」漏了 `base/deployment.yaml` 的 `METRICS_PATH=/metrics`（死配置但口径须一致） | P2 | 改五处并纳入断言与修改清单（AC-11、Task 9 循环 C） |
| R1-39 | `AsyncMock(spec=ExceptionMetricsPort)` 类型选错——`record_exception` 是同步方法，`AsyncMock` 的子属性全是协程 | P2 | 改 `Mock(spec=ExceptionMetricsPort)`（链路接线断言清单、Task 1/7） |
| R1-40 | 测试环境的宽松缺省值只有定性描述，回归锁无法断言具体数值 | P2 | 三层 `*_REQUESTS_PER_MINUTE` 与 `*_BURST` 均为 `1000000`，回归锁断言 `os.environ` 取值（Task 3、隔离约束） |
| R1-41 | 追溯矩阵三处失实：AC-10 行引「0.9 配置键规格」（0.9 实为交付收口规格，应为 0.6）；AC-9 行缺 Task 2 与 Task 7；AC-5 行缺 Task 3 | P2 | 重写追溯矩阵并随 Task 2 循环 C、Task 7 循环 D 同步 |
| R1-42 | File List 与项目结构漏列待改文件：`deferred-work.md`、Story 1-12、Story 7-2、`test_code_ranges.py`、`interface-design.md` | P2 | 补全并按「源码 / 测试基建 / 文档与台账 / 交付面」分组（File List、项目结构） |
| R1-43 | 带 V1 归宿的偏离只有 6 条在 Subtask 0.8 有登记动作，OD-1 自述「随实施登记」却不在其中 | P2 | Subtask 0.8 增第⑦项：全部带 V1 归宿的偏离按 gap 四要素登记（Subtask 0.8） |
| R1-44 | 「同步 `docs/delivery/QUICK_SETUP.md`、`LINUX_INSTALLER.md` 的访问地址与端口说明」指向失实——前者是开发者环境搭建指南，后者是 DEB/RPM/AppImage 原生打包指南，都与 compose 安装包无关 | P2 | 删除该项（三处）；回归面清单如实登记两文档零改动 |
| R1-45 | 行号与事实勘正：`dockerfile.app:81`→`:82`；`install.sh:529`→`:528`；`epics_v1.0.md:4094` 是执行优先级行（P0-3 的出处是 `:2578`）；`7-2-DF15` 只含 `/docs`（CORS 在 Story 7-2 `:721`）；`_get_impl` `:27-40`→`:27-37`；`environments.py:718-721`→`:718-722`；`prometheus.yaml:172-213`→`:172-214`；`configs/traefik/traefik.yml` 补目录前缀；`NEO4J_PASSWORD` 已被应用读取，不算旧键 | P2 | 全文勘正；旧键名改为显式枚举（9 个） |
| R1-46 | 「三个 overlay 各有重复 `patches:` 键」失实——只有 dev 与 prod 重复，test 单键且其 Deployment 补丁生效；`kubectl kustomize` 对重复键不报错 | P2 | 勘正（立项事实、OD-17、Task 9） |
| R1-47 | `SISYS_APP_PORT` 语义冲突——安装包里是可避让的宿主映射端口，入口脚本却当容器监听端口；若 compose 注入该变量，Traefik 按 8080 转发即 502 | P2 | 镜像侧改名 `SISYS_APP_LISTEN_PORT`；安装包随 8080 收口整体删除 `SISYS_APP_PORT`（AC-11、AC-12、Task 9、Task 10） |
| R1-48 | Traefik 容器健康检查用 `curl`——官方镜像是否含 curl 未取得原文，仅启用 `ping` 仍可能不健康 | P2 | 钉 `traefik healthcheck --ping` 并在实机核对命令形态（AC-12、Task 10 循环 B） |
| R1-49 | `sisys.local` 在多数环境不可解析——实机清单与验证脚本从主机 `curl` 会 DNS 失败；企业客户端需要 DNS 或 hosts 记录 | P2 | 改 `curl -k --resolve`，清单注明解析前提（AC-12、实机验收清单） |
| R1-50 | `entrypoint.sh` 的 `log_error` 写 stdout 而测试要求 stderr；占位端口硬编码 8080 而测试要求在空闲端口起服务——按文实施必红 | P2 | `log_error` 改写 stderr；占位分支读 `SISYS_APP_LISTEN_PORT`（AC-11、Task 9 循环 A） |
| R1-51 | 文档开关只在网关层生效；安装包缺省即暴露 `/docs`——与 7-2-DF15 的处置、「生产安装包关闭 Dashboard」的口径不自洽 | P2 | 关闭时应用工厂不注册文档路由（两层生效）；安装包 `GATEWAY_DOCS_ENABLED` 缺省 false；配置层缺省保持 true（AC-6、AC-12、Task 7 循环 D） |
| R1-52 | 路由匹配输入与前缀边界未钉——在 `raw_path` 上匹配时 `/%61pi/v1/audit/x` 可绕过角色路由 | P2 | 解码路径匹配、以路径段为界、不做尾斜杠与大小写归一；缺省规则豁免重叠校验（数据模型、Task 2 循环 B） |
| R1-53 | 「八类出口」少计指标来源网络 403 与文档关闭 404，且未含新增的 411 | P2 | 统一为 11 类出口，并逐类断言（Gherkin 约束、Task 7 循环 C） |
| R1-54 | 「Lua 脚本的全部返回分支」coverage 测不到（脚本是字符串常量） | P2 | 改为行为分支以用例枚举覆盖（Task 4、测试分类） |
| R1-55 | 验证标准的承载位缺口：两条路径等值、拒绝时会话工厂未被调用、拒绝出口下探测路由计数为 0、`Retry-After` 上界与 `Reset` 纪元秒、错误响应不含令牌、恢复后自动放行、连接无泄漏的可观测量 | P2 | 逐项落位到 Task 1、Task 4、Task 7、Task 12 的红格 |
| R1-56 | python-jose 两条在册告警的表述失实——CVE-2024-33664 是 JWE 解压炸弹（走解码路径，与算法族无关）；两条均影响 3.3.0 及更早版本，3.5.0 已含修复 | P2 | 勘正（DC-10、最新技术要点） |
| R1-57 | OWASP 编号错位——对象级授权是 API1:2023，API3:2023 是对象属性级 | P2 | 勘正（AC-3、OD-14、最新技术要点） |
| R1-58 | `typ` 校验未说明 RFC 9068 另允许 `application/at+jwt` | P2 | 写明只接受 `at+jwt` 且不放宽的理由（AC-10、Task 8 循环 C） |
| R1-59 | `interface-design.md` §8.3「按用户/角色限流」无角色维度，未登记偏离、Subtask 0.5 也不同步该节 | P2 | 登记 OD-19；Subtask 0.5 同步；AC 一致性校验表增两行（限流维度、请求体上限） |
| R1-60 | 应用只有一条健康路由，就绪探针与存活探针同打该端点——限流存储不可达期间 Pod 仍 Ready 而返回 503 | P2 | AC-11 注明并并入 OD-13（AC-11、OD-13） |
| R1-61 | 未落位的业界口径：`Cache-Control: no-store`（OWASP REST Security Cheat Sheet）；指标端点豁免限流（存储故障期间可观测性仍可用）；账号级锁定与地址级限流的关系（OWASP） | P2 | AC-6 增 `no-store`；`metrics` 规则豁免限流；DC-4 与设计要点写明 NAT 合并计数与账号级锁定（AC-4、AC-6、路由表、设计要点） |
| R1-62 | fail-fast 接线后全部 43 处 `create_app()`（7 个文件）依赖 `JWT_SECRET_KEY` 有效——回归面清单未列 | P2 | 回归面清单补入 `auth_service` 工厂一行；`test_app_lifespan.py:163-172` 的惰性哨兵同步入表 |
| R1-63 | Task 1 循环 B 的变异引用「调用断言」，但该断言不在本循环的红格 | P3 | 红格补「`wraps` 打桩共享函数，`_handle_exception` 经它构造」（Task 1 循环 B） |
| R1-64 | 隔离应用里 `request_id` 的回退值与 `X-Request-ID` 的归属未说明 | P3 | 回退 `"unknown"`（同 `_handle_exception:402`）；该头由外层 `ExceptionContextMiddleware` 追加，裸应用单测不断言（AC-6、Task 7 循环 C） |
| R1-65 | RabbitMQ「与开发 compose 一致」不可直接断言——开发 compose 用 Harbor 路径与 named volume | P3 | 口径改为镜像名与标签、健康检查参数、容器内挂载点（AC-12、Task 10 循环 A） |
| R1-66 | 新值对象的包级导出未交代；`InjectionDetectionResult.severity` 检出时的取值未定 | P3 | 补包级导出要求；检出取 `"high"`（数据模型） |
| R1-67 | AC-8 的集成用例落在收尾 Task，与模板「禁止把测试推迟到最后一个 Task」字面冲突 | P3 | 写明例外理由（Subtask 12.1） |
| R1-68 | `AC-10`~`AC-12` marker 未注册（`--strict-markers`）；「feature 场景数 == `@scenario` 绑定数」对账在仓内无先例 | P3 | 验收规范注明不使用 marker、该对账属新增（验收规范） |
| R1-69 | epics「接口兼容性测试 - 向后兼容」没有显式承载位 | P3 | API 契约补「向后兼容」一条（API 契约） |
| R1-70 | `deploy/kubernetes/k8s/` 下两份旧清单不在 AC-11 范围，无处登记 | P3 | 并入 OD-17（第⑦项） |
| R1-71 | 「`_AUTH_EXEMPT_PATHS` 经 import 复用」未写导入路径（`tests/unit/interfaces/api/` 无 `__init__.py`） | P3 | 写明命名空间包路径 `tests.unit.interfaces.api.test_app`（Subtask 11.4） |
| R1-72 | 若干未成文的设计注记：EVAL 随请求传输脚本、脚本内时间由调用方传入属设计选择、`BaseHTTPMiddleware` 官方限制、Redis 无密码 | P3 | 分别补入端口契约、设计要点与 OD-17 第⑧项 |

---

### 🔍 代码审查发现 Review Findings [代码审查/修正必选]

**审查日期:** （待代码审查）
**审查模式:** full（Blind Hunter + Edge Case Hunter + Acceptance Auditor）

#### 需决策 Decision Needed

- [ ] [{故事编号n-m}-{优先级P0~2}-{问题编号}][Review][Patch | Defer] **[问题精准描述]** — 决策：[决策精准描述] [blind | edge | audit] `[相对路径]:[行号范围]`

#### 已修复 Patch

- [ ] [{故事编号n-m}-{优先级P0~2}-{问题编号}][Review][Patch] [问题精准描述] [相对路径:行号] — [解决方案精准描述]

#### 已推迟 Defer

- [ ] [{故事编号n-m}-{优先级P0~2}-{问题编号}][Review][Defer] [问题精准描述] — deferred，[原因精准描述]

---

### 下一步 Next Steps

- [x] Story created with `ready-for-dev` status
- [ ] 运行 `dev-story` 开始实施
- [ ] 运行 `code-review` 进行代码审查
- [ ] 运行 `/bmad:tea:automate` 生成测试（可选）

---

**故事版本/Story Version:** v1.2.0
**创建日期/Created:** 2026-11-30
**最后更新/Last Updated:** 2026-12-04
**更新说明/Description:**
- v1.2.0: 文档审查 Round 1（2026-11-30 起稿、2026-12-04 提交；D1 四视角代码调研 + D2 三视角审查 + 业界对标）——72 项：P0×3 + P1×18 + P2×41 + P3×10。P0：①可信代理缺省含全部内网段，安装包拓扑下内网客户端坍缩为代理地址——缺省改仅回环，安装包固定网段 + Traefik 静态地址 + 显式可信代理，REST 启动加 `--no-proxy-headers`；②安装脚本硬编码拉取 `sisys/app:latest`——改按 `.env` 组装并补 RabbitMQ 镜像；③安装包无 schema 迁移——镜像打入 alembic 目录 + 一次性迁移服务。P1：请求体上限三层对齐应用契约并新增 411 拒绝分块请求（异常族六类、`GATEWAY_*` 14 键）；限流前体量上限；注入特征集可满足化；admin 门对账、端口声明层时序、契约门禁判定、契约目录零服务依赖等可实施性修复；验收判别力修复（紧配额钉补充速率、`context.stage` 判别、全链恰一次、`ASGITransport(client=…)` 载体、admin 令牌先例、`198.18.0.0/15` 地址隔离）。范围扩展两项（数据库迁移、基础设施端口只绑回环）在「用户裁定」第 9 条标「待追认」。验收场景 28 → 29；Task 0 收窄为纯规范与契约测试，Task 2 新增循环 C（端口声明层）。
- v1.1.1: 用户补充裁定落档（2026-11-30）——①CI 的镜像构建不新增镜像结构冒烟：删除 Task 9 的循环 D 与 Subtask 9.13–9.16，AC-11、链路接线断言清单、追溯矩阵、项目结构与文件清单同步，REST 入口在最终镜像内的可达性改由 AC-12 的实机验收证明；②`deploy/kubernetes/argocd/image-updater-config.yaml:30` 的明文镜像拉取令牌已由用户删除（改存 Kubernetes Secret）：从 OD-17 及 Subtask 0.8、12.6 的登记项中移除，立项事实第 27 条改记为已解决；③其余代定默认项经用户确认，记入「用户裁定」第 8 条。
- v1.1.0: 用户裁定落档（2026-11-30）——①交付拓扑在 7-3 内收口：镜像入口默认启动 REST 并保留显式占位开关、k3s 清单口径对齐并以占位模式过渡、Linux 安装包做运行契约对齐与补 RabbitMQ、生成密钥、Traefik 可达、关闭 8080 直连（新增 AC-11、AC-12 与 Task 9、Task 10，DC-13 ~ DC-15）；②`AuthConfig.validate()` 在组合根接线处 fail-fast，访问令牌补 `iss`/`aud`/`typ` 并严格校验（新增 AC-10 与 Task 8，DC-11、DC-12）；③PT-03 归宿、与 91-3 的先后、限流缺省值、C5 四项按原裁定确认。原 Task 8、Task 9 顺延为 Task 11、Task 12；立项调研事实补第 20–27 条（交付形态从未运行真实应用、镜像运行用户不存在、k3s 无依赖服务、认证配置未强制等）；偏离声明表重排（OD-6、OD-13 改写，新增 OD-16 ~ OD-18）。
- v1.0.0: 创建故事文件（来源：epics Story 7.3 与 ADR-010、Story 1-12 阻塞项 Subtask 5.24/5.25、Story 7-2 代码审查留项与「7-3 立项前置清单」；七路并行调研——部署边缘、认证现状、可复用端口、故事模式与测试基建、组合根与异常、设计文档、外部资料——关键代码事实经主会话独立复核）
