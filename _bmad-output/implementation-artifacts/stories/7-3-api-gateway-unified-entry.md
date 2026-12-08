# Story 7.3: API Gateway 统一入口（统一认证·令牌桶限流·路径/方法/角色路由·请求校验与注入检测）

**Status:** `review`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→重构循环，禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。
> 来源：`epics_v1.0.md:2693-2733`（Story 7.3，FR-UI-03——`prd.md:1933`）、ADR-010（`docs/architecture/architecture.md:545-553`）、Story 1-12 阻塞项 Subtask 5.24/5.25（`stories/1-12-equilibrium-level-3-compliance.md:714-715`）、Story 7-2 代码审查留项中与 7-3 相关的条目（`deferred-work.md:461`、`:467`、`:479`——仅 `:467` 的归宿为 7-3，另两条各含与 7-3 交叠的子项）与「7-3 立项前置清单」（`deferred-work.md:515`）。用户裁定（2026-11-30）：交付拓扑在 7-3 内收口（范围、镜像入口形态与证书方案见 Dev Notes「用户裁定」），令牌与密钥加固随本 Story 处理。文档审查新增的四项范围扩展（Round 1：安装包数据库迁移、基础设施端口只绑回环；Round 5：安装脚本端口避让函数的存量修复、安装包连接池上限）见 Dev Notes「用户裁定」第 9 条（审查新增·未追认——用户 2026-12-04 裁定：范围不变、不记为用户裁定）。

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
2. **端点认证态势**：`/api/v1` 下 65 个操作，60 个受保护（10 个带 admin 门——5 个角色写操作由端点函数内的 `has_any_role("admin")` 把守（`src/interfaces/api/auth.py:372`、`:490`、`:537`、`:570`、`:628`），5 个审计操作经模块级辅助函数 `_require_admin`（`audit.py:122`，门在其 `:134`，端点在 `:189`、`:231`、`:263`、`:292`、`:316` 调用）；其余 50 个仅认证），透传 5 个（登录、刷新、登出、健康、指标）；`/docs`、`/docs/oauth2-redirect`、`/redoc`、`/openapi.json` 四条文档路由（`fastapi/applications.py:998-1049` 的 `setup()`，含为 Swagger UI 的 OAuth2 回调页缺省注册的一条）无认证且无开关（`api_app.py:60` 沿用 FastAPI 缺省）。豁免面常量在 `tests/unit/interfaces/api/test_app.py:156-158`。
3. **认证已是单点**：`get_current_user_dependency`（`src/interfaces/api/auth.py:161-206`）→ `AuthServiceImpl.verify_token`（`src/infrastructure/security/auth_service_impl.py:232-248`，先本地验签再查 Redis 黑名单）。Story 91-3 落地后该签名不变，校验内容改为「验签 → 会话 touch → 角色版本核对」，`TokenPayload` 的角色取自会话快照（`stories/91-3-token-session-lifecycle.md:96`、`:204`）。
4. **`JWTService` 引用禁令**：Story 91-3 AC-7 的架构守护要求 `src/` 内除组合根与 `auth_service_impl.py` 外无文件导入或引用 `JWTService`（`91-3:132`、`:645`）。接口层本就受 import-linter `interfaces-no-infrastructure` 禁令约束——网关既不能也不可直连 `JWTService`。
5. **令牌现状**：HS256 共享密钥，解码显式算法白名单（`src/infrastructure/security/jwt_service.py:69`）；访问令牌声明 `sub/username/roles/iat/exp`（`:95-101`），无 `jti`/`iss`/`aud`/租户声明；`User` 实体无租户字段（`src/domain/entities/user.py`）。
6. **端口有定义无实现**：`APISecurityServicePort`（`src/domain/ports/api_security_service.py:28-99`，四方法：限流/认证/注入检测/安全头）与三个值对象（`src/domain/value_objects/api_security_result.py:11-63`）已存在，但 PortSpec（`src/composition_root.py:791-800`）的 impl 字符串指向从未存在过的类，`resolve("api_security_service")` 抛 `RuntimeError`；契约测试 `tests/contracts/test_port_contract_equilibrium.py:187-195` 在实现缺失时静默 `return`（恒绿）；值对象零单测、零消费方。
7. **端口签名的结构问题**：`validate_api_auth(request: Any)` 与 `add_security_headers(response: Any) -> Any` 把 HTTP 对象透传进领域端口（外部请求适配本属接口层职责）；`AuthValidationResult` 只有 `user_id`，撑不起角色路由；`check_rate_limit(client_id, endpoint="")` 没有「原子消费」语义。
8. **消费关系需勘正**：`create_security_router`（`src/interfaces/api/equilibrium_security.py:160-166`）实际不消费 `APISecurityServicePort`（入参为入侵检测、数据完整性、备份恢复与认证服务）——台账 `7-2-DF3`（`deferred-work.md:461`）「3 个 impl 指向不存在类，挂载即 RuntimeError」的论据与路由的实际依赖不符。另两个幽灵端口 `storage_encryption_service`（`composition_root.py:780-789`）、`container_security_service`（`:802-811`）与本 Story 无关。
9. **接管关系**：Story 1-12 把接口安全实现列为「Subtask 5.24/5.25 BLOCKED，依赖 Epic 13」（`stories/1-12-equilibrium-level-3-compliance.md:714-715`、`:904`、`:912`）。
10. **既有入侵检测不能当阻断控制**：`IntrusionDetectionServiceImpl` 的 SQL 与命令注入正则含 `--`、`#`、反引号（`src/infrastructure/security/intrusion_detection_service_impl.py:34-66`）——实测 `# 2026年战略规划`、`` `npm run build` ``、`SWOT--优势` 均被判注入，而 `cat /etc/passwd | grep root` 漏报；状态为进程内 dict（`:99-101`）。
11. **入站限流、安全头、请求体上限零实现**：仓内只有出站数据源限速（`src/infrastructure/external_services/datasources/sec_edgar_adapter.py:78` 滑动窗口）与告警型请求计数（`intrusion_detection_service_impl.py:83-84`）；`src/` 内 `X-Content-Type-Options`、`Strict-Transport-Security`、`X-Frame-Options`、`CORSMiddleware`、请求体大小限制全部零命中。PRD（`prd.md:1050`、`:1579`）与 `interface-design.md:1510` 要求令牌桶与分层限流，但无任何速率/突发数值；NFR-IF-05「API 速率限制准确率 100%」（`prd.md:2557`）无定义口径。
12. **原子原语只有 Lua**：`L1CachePort.eval(script, keys, args)`（`src/domain/ports/l1_cache.py:100-110`）是端口上唯一的原子「读-改-写」原语（`set_nx` 只覆盖单键 SET NX；无 `incr`/`pipeline`/`WATCH`）；实现 `redis_adapter` 为 SINGLETON（`composition_root.py:277-286`）；键须走 `build_key`（`src/infrastructure/storage/redis/key_builder.py:11-22`）。
13. **中间件内抛领域异常会落 500**：异常处理器注册在 FastAPI 应用上（`src/interfaces/api/exception_handlers.py:372-377`），位于用户中间件内层——用户中间件内 `raise` 领域异常由兜底处理器接住，返回 500 `EXCEPTION_999`。网关的拒绝响应必须显式构造。
14. **异常码段**：已占用至 `EXCEPTION_495`，`CODE_RANGES` 的最大业务段为 `"report": (490, 499)`（`src/domain/exceptions/_code_ranges.py:219`，其后只有 `:221` 的 `"fallback": (999, 999)`），`5xx` 段全空；429 只映射了出站语义的 `DataSourceRateLimitError`（`exception_handlers.py:280`），无 411、413 映射；`ServiceUnavailableError → 503` 已存在（`external_exceptions.py:48`、`exception_handlers.py:223`）。`Retry-After` 与 `X-RateLimit-*` 在 `src/`、`tests/`、`deploy/`、`delivery/`、`docs/api/` 零命中。
15. **交付面现状（存量，台账未登记）**：生产镜像入口判断 `/app/src/app` 不存在后启动 8080 占位服务（`scripts/entrypoint.sh:43-60`，镜像入口 `deploy/docker/dockerfile.app:58`、`:72`）——没有任何交付形态启动 REST 进程；安装包的 Traefik（v3.6）对 sisys 只有一条绑定在会被重定向的 `web` 入口的路由，且应用端口 8080 直接映射到宿主（`delivery/sisys-linux-installer/linux/docker-compose.yml:178`、`:209-210`、`:254-259`，`delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml:8-15`）；k3s 侧应用只有 ClusterIP、无 Ingress，探针路径 `/health`、`/ready`、`/metrics` 与实际端点 `/api/v1/system/health`、`/api/v1/system/metrics` 不一致（`deploy/kubernetes/apps/sisys/base/deployment.yaml:39`、`:47`、`service.yaml:14`）。Kong 零落地。
16. **租户头是纯信任形态**：8 个文档族端点必填直读客户端 `X-Tenant-ID`（`document_upload.py:174`、`:220`、`:266`、`:297`、`:329`、`:384`，`documents.py:130`、`:162`）；JWT 无租户声明——PT-03（`arch-appendix.md:2264`）要求的「网关从 JWT 提取租户再注入」当前无来源可提取。
17. **台账四条前置约束**（`deferred-work.md:515`）：①签发在应用侧，网关只做验签；②登录/刷新/登出透传到应用；③网关验签不替代应用侧吊销校验；④密钥形态与 ADR-010 的签发/验签分层须在本 Story 或 91-3 落档——91-3 已认领分层文本（`91-3:133`、`:464`），密钥形态无人承接。
18. **测试隔离现实**：既有 7 个测试文件调用 `create_app()`（`tests/integration/test_integration_rest_api.py` 17 处、`tests/unit/interfaces/api/test_app.py` 15 处等）；httpx ASGI 传输下网关看到的对端地址恒为 `127.0.0.1`——IP 层限流桶在全量并行下必然互撞；`tests/integration/test_session_middleware_wiring.py:37-56` 用 `/openapi.json` 穿中间件链且不依赖 Redis。
19. **业界现状**：OSS Traefik 的 `rateLimit` 基于令牌桶，但来源判据只能是 IP 或请求头；OSS 无角色路由、注入检测与 JWT 插件（属商业版）；Kong OSS 限流只有滑动/固定窗口（来源见 Dev Notes「最新技术要点」）。
20. **交付形态从未运行过真实应用（安装包）**：Linux 安装包 compose 给应用的环境变量名应用零引用（`DATABASE_URL`、`REDIS_URL`、`QDRANT_URL`、`MINIO_ACCESS_KEY`、`NEO4J_URI`、`SISYS_ADMIN_PASSWORD` 等——除 `NEO4J_PASSWORD`（已被应用读取，`neo4j.py:97`）外，`delivery/sisys-linux-installer/linux/docker-compose.yml:211-228` 的键逐名对 `src/infrastructure/config/` grep 零命中；应用读的是 `POSTGRES_HOST`、`REDIS_HOST`、`QDRANT_HOST`、`MINIO_HOST`、`NEO4J_HOST` 等，键清单见 `.env.example`）；compose 没有 RabbitMQ 服务，而应用启动期无保护地连接它（`src/entrypoints/api_app.py:36-37`、`src/infrastructure/messaging/rabbitmq_publisher.py` 的 `connect`）。三个安装包（Linux、Windows、macOS）是互不复用的独立副本，只有 Linux 版带 Traefik。
21. **镜像本身有三处不一致**：`deploy/docker/dockerfile.app:16` 把运行用户设为 `appuser`，而镜像里只有 `sisys`（`deploy/docker/dockerfile.l1:176-177`）——直接 `docker run` 报 `unable to find user appuser`，k3s 靠 Deployment 的 `runAsUser: 1000` 才起得来；`EXPOSE 8000`（`dockerfile.app:65`）与交付面统一使用的 8080 不一致；`HEALTHCHECK` 恒退出 0（`dockerfile.app:68-69`）。镜像内 `/app/.venv/bin/uvicorn` 在位，但 `src` 未装入虚拟环境——`import src…` 依赖工作目录 `/app`，启动必须用 `python -m`。
22. **k3s 运行态**（只读查询核实）：default、dev、test、prod 四处的应用 Pod 都在跑占位镜像；全集群没有任何供应用使用的 PostgreSQL/RabbitMQ/Qdrant/MinIO/Neo4j，`sisys-dev` 命名空间没有 Secret，Deployment 只注入 5 个环境变量（`deploy/kubernetes/apps/sisys/base/deployment.yaml:67-77`）；dev 自动同步并自愈——push main 到 Pod 滚动约 15–20 分钟。探针打 `/health`、`/ready`，抓取路径写 `/metrics`（`base/service.yaml:14`、`base/prometheus-servicemonitor.yaml:37`）。
23. **Linux 安装包的入口配置**：Traefik 的应用路由绑定在会被重定向的 `web` 入口，`websecure` 无路由无证书，Dashboard 无路由，容器健康检查打的 `/ping` 未启用（`delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml:2-18`、`docker-compose.yml:192`、`:254-259`）；应用端口直接映射到宿主（`:210`）；应用容器健康检查探 `/health`（`docker-compose.yml:245`），应用没有该路由；端口避让函数 `detect_and_resolve_ports()`（`install.sh:357-385`）有三处硬伤——`:361` 把字面区间当 nameref 目标（bash 5.1 实测首次调用即报 `invalid variable name for name reference` 并以 1 退出），`:364` 在 nameref 上以 `${!port_ref}` 取值、取到的是变量名而不是端口（被占判定恒不命中），自动避让分支 `:379` 的 `eval "$port_ref=$port"` 展开成 `<旧端口>=<新端口>`——`setup_env_file()` 在 `:414` 首次调用即中止，安装走不到写 `.env`；另有一处潜伏缺陷——`:366`、`:377` 的 `ss -tln` 接 `grep -q` 管道在 `set -o pipefail` 下，`ss` 输出较大时被提前退出打断，端口被误判为空闲（文档审查 Round 5 探针实测）；安装脚本打印直连地址（`install.sh:577`、`:605`），验证脚本探的是应用不存在的根路径（`tests/verify_install.sh:131`）；`docs/delivery/QUICK_SETUP.md` 是开发者环境搭建指南、`LINUX_INSTALLER.md` 是 DEB/RPM/AppImage 原生打包指南，都不含 compose 安装包的访问地址说明；仓内没有任何测试覆盖 `delivery/`。
24. **认证配置从未被强制**：`AuthConfig.validate()`（`src/infrastructure/config/auth.py:84-103`）在 `src/` 内零调用——`AuthConfig.from_env()` 只在组合根 `auth_service` 工厂被调用一次（`src/composition_root.py:519-520`），不校验即构造 `JWTService`；`JWT_SECRET_KEY` 缺省空串；两种交付形态都不注入该变量。
25. **访问令牌声明不满足 RFC 9068 / RFC 8725**：访问令牌只有 `sub/username/roles/iat/exp`，头是 python-jose 缺省的 `typ: JWT`；校验不检查 `iss`、`aud`、`typ`（`jwt_service.py:47-69`、`:95-103`）；仓内没有第二个令牌生产者或校验者。python-jose 3.5.0 的 `decode(audience=…)` 在令牌缺 `aud` 时放行，且不校验 `typ`。
26. **认证改造的回归面很小**：`tests/unit/infrastructure/security/test_jwt_service.py` 没有对 claims 的精确相等断言或头断言；集成与验收中直签令牌都经真实 `JWTService`；测试环境密钥 80 字符（CI 使用检出的 `.env`）——接线后没有既有用例因密钥长度变红。
27. **同族遗留（不在本 Story 修复，登记 OD-17）**：dev 与 prod 两个 overlay 的 `kustomization.yaml` 各有重复的 `patches:` 键，后者覆盖前者（`dev/kustomization.yaml:38`、`:70`，`prod:38`、`:70`；test 只有一个键，其 Deployment 补丁生效）；ServiceMonitor 不在 kustomization 资源列表且 `matchNames` 与实际命名空间不符（`base/kustomization.yaml:15-20`、`prometheus-servicemonitor.yaml:27-29`）；`deploy/kubernetes/argocd/image-updater-config.yaml:30` 的注释里原有明文镜像拉取令牌（2026-11-30 已由用户删除并改存 Kubernetes Secret，不再列入遗留）；`dockerfile.app:43` 构建期类型检查用了 `--ignore-missing-imports` 并以 `|| echo` 吞掉结果；应用没有首个管理员账号的初始化路径（`SISYS_ADMIN_PASSWORD` 零引用，而安装脚本打印 admin 凭据）；`deploy/kubernetes/k8s/` 下另有两份旧清单（探针 `/health/live`、`/ready`、`/startup`，注解 `/metrics`）同样不在本 Story 范围。
28. **内网客户端地址坍缩（文档审查 Round 1 发现）**：Traefik 缺省不信任客户端发来的转发头（`forwardedHeaders.insecure` 缺省 false；官方文档未写明对不受信的转发头是丢弃还是覆盖），到达应用的 `X-Forwarded-For` 含内网客户端的真实地址；若应用的可信代理列表含全部内网段，该地址会被当作可信代理跳过、解析回退为 Traefik 容器地址——所有内网用户共享一个 IP 桶与一个登录桶。uvicorn 0.24 自带的代理头处理缺省只信 `127.0.0.1`、`FORWARDED_ALLOW_IPS=*` 时取最左地址（`uvicorn/middleware/proxy_headers.py`），与网关解析不得叠加。
29. **安装脚本与镜像的缺口（文档审查 Round 1 发现）**：`install.sh:476-520` 的 `pull_images()` 硬编码拉取 `sisys/app:latest` 且失败即硬退出（`:510-511`），与 `.env` 的仓库和标签无关；安装包与镜像都没有 schema 迁移步骤——REST 启动不建表（`ensure_alembic_migration` 只存在于测试基建——`tests/integration/conftest.py:503` 与三个验收文件的同名夹具），镜像 `/app` 下没有 `deploy/`（`dockerfile.app` 只 COPY `src`、`configs` 与入口脚本）；alembic 全新库链已修复（`deferred-work.md:65`，2026-10-15），镜像内 `.venv/bin/alembic` 在位。`entrypoint.sh:22` 的 `log_error` 写 stdout，占位端口硬编码 8080（`:59`）。
30. **REST 启动的硬依赖与安装包的端口暴露**：`create_app()` 返回前即解析 `auth_service`（`api_app.py:119`，本 Story 后 fail-fast）与 `exception_metrics`（`:112`）等 6 个端口；lifespan 启动期连接 RabbitMQ，首连失败即退出（`:36-37`、`rabbitmq_publisher.py:45`）；PG、Redis、Qdrant、MinIO、Neo4j 为懒连接。应用只有一条健康路由（`system.py:43-51`）。安装包基础设施服务（Redis、PostgreSQL、Qdrant、MinIO 及 Console、Neo4j）的端口全部发布在宿主全部网卡上（`delivery/sisys-linux-installer/linux/docker-compose.yml:49-50`、`:71-72`、`:98-99`、`:120-122`、`:150-151`），Redis 无密码。
31. **请求体相关的既有契约**：单文件上限 20 GB、分片最大 100 MB（`src/domain/value_objects/upload_limits.py:10`、`:26`）、批量上限 20 GB（`:13`）；分片端点以 multipart 接收 `UploadFile` 并整片读入内存（`document_upload.py:288-320`）；归档写操作的 `evidence_blob` 上限 10485760 字符（`src/interfaces/api/strategic_archive.py:59`，`POST /api/v1/archive/archive` 在 `:360`）。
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
- [ ] `src/` 内除组合根与 `auth_service_impl.py` 外无文件导入或引用 `JWTService`（与 Story 91-3 AC-7 守护同口径；本 Story 新增模块零违例。存量 `src/infrastructure/security/permission_middleware.py` 的四处引用不在本 Story 清理——归 Story 91-3）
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
- [ ] 变异实证：移除网关角色路由 → 应用侧门仍返回 403（纵深防御独立成立），网关单测与对账用例必红——承载位：Task 2B 与 6A 的变异格（去掉规则的角色要求、跳过角色路由判定）；Task 11.4 的 admin 门对账在去掉规则的 `admin` 要求时必红（随 11.4 手工实证）
- [ ] 范围说明：对象级授权（OWASP API1:2023）与对象属性级授权（API3:2023）不在网关，属应用层；50 个「仅认证」端点的角色治理不在本 AC

### AC-4: 分层令牌桶限流

**Given** 网关限流已启用，三层桶——IP 层（除健康、指标与登录/刷新外的全部路由，按客户端地址）、认证端点层（登录与刷新，取代 IP 层，按客户端地址）、用户层（全部已认证路由，按用户标识）。分片上传路由（`PUT /api/v1/documents/chunked/**`）是唯一的例外：它的匿名层与用户层都取「分片上传档」配额、各用独立的桶（`ip_upload:` 与 `user_upload:`）——分片上传是天然的高请求数操作，标准档会卡住连续的分片；其余路由（含单文件上传、批量上传与归档——都是单请求操作）一律取标准档
**When** 同一客户端或同一用户的请求速率超过配额
**Then** 超出部分被拒：429，`error.code = "EXCEPTION_501"`，`context` 含 `tier`（`ip` / `ip_upload` / `auth` / `user` / `user_upload`，取被拒的那一层或档）、`limit`、`retry_after`、`reset_at`（桶回满时刻，ISO 8601 UTC——中间件据此换算 `X-RateLimit-Reset`）；响应头含 `Retry-After`（秒）、`X-RateLimit-Limit`、`X-RateLimit-Remaining`、`X-RateLimit-Reset`
**And** 放行响应携带同一组 `X-RateLimit-*` 头（不含 `Retry-After`）；该组头只出现在放行响应与 429 上——401、403、400、411、413、503 等其余拒绝出口不带；健康检查与指标端点豁免限流，也不带
**And** 令牌桶的「校验并消费」是原子操作——多协程并发下放行数恰等于可用令牌数，计数跨 worker 共享（Redis）

**验证标准/Validation Criteria:**
- [ ] 真实 Redis 集成：容量 50、补充速率为每分钟 1 个令牌的全新桶上 200 路并发 `acquire` 恰 50 次放行（`asyncio.gather`）；「读状态 → 补充 → 判定 → 扣减 → 写回」在同一脚本内完成
- [ ] 验收：配额为 N 时百次并发请求恰 N 个 2xx、`100 − N` 个 429（epics 验收条目的「限流测试通过」）；紧配额场景同时把该层的补充速率钉为每分钟 1 个令牌——否则请求执行期间的补充会使「恰 N」随耗时漂移。`Retry-After` 只断言 ≥ 1 且与 `context.retry_after` 逐响应相等，不断言单一具体值——它是「到下一个令牌的秒数」，随拒绝时刻在 1 到令牌间隔秒数之间漂移
- [ ] 令牌桶语义：余量不足一个令牌即拒，拒绝不扣减、余量不为负；桶满后连续放行不超过「容量」次；静置后按速率补充且不超过容量；时钟经构造参数注入，不依赖真实等待；时钟回拨时补充量不出现负数。桶回满后补充间隔自当前时刻重新起算——静置期的零头不折成令牌：容量 3、每分钟 1 令牌的桶放空后静置 200 秒（已回满）再连取 3 次，第 4 次须等满 60 秒而非 40 秒，回满时刻以静置结束时刻为基准。整数微秒域实现须与「小数令牌」的教科书令牌桶等价——以精确有理数参考实现做差分回归（固定种子的随机容量、速率与步长序列，含回拨），放行、余量、重试秒数与回满时刻逐步一致
- [ ] 数值定义：`remaining` = 本次判定之后桶内令牌数向下取整（拒绝时恒为 0，`X-RateLimit-Remaining` 随之为 0）；`retry_after_seconds = ceil((1 − 当前令牌数) ÷ 补充速率)`，下限 1（到下一个令牌可用所需的秒数）——`Retry-After` 取该值，因而恒不超过桶回满所需秒数；`reset_at` 为桶回满时刻
- [ ] 浮点边界鲁棒：令牌比较与取整不得因二进制浮点误差出错——容量 5、每 49 秒 1 个令牌（补充速率按 `refill_tokens_per_second=1 / 49` 构造——写成 `(60 / 49) / 60` 时 `49 ×` 该值精确等于 1.0，朴素实现也能通过）的空桶前推 49 秒后恰可再放行 1 次（朴素实现把余量算成 0.999… 而拒绝；取「每分钟 1 个令牌、前推 60 秒」没有判别力——60 × (1/60) 精确等于 1）；每分钟 1 个令牌的桶前推 20 秒时 `retry_after_seconds` 恰为 40（朴素 `ceil` 会算成 41）。以整数微秒域计算或带 `1e-9` 容差实现
- [ ] 同一键被不同策略的调用方使用时互不放大：余量以调用方容量封顶、按调用方速率补充（单测：同一键先以大容量写入，再以小容量获取，放行数不超过小容量）
- [ ] 分层隔离：轮换 `X-Tenant-ID`、`User-Agent`、来源地址等客户端可控头不改变用户层限流桶（PT-15）；同一用户自两个来源地址请求，用户层桶键相同；同一用户访问标准路由与分片上传路由各用各的桶
- [ ] 健康检查 `GET /api/v1/system/health` 与指标端点 `GET /api/v1/system/metrics` 豁免限流
- [ ] 配额经配置可调，缺省值以 ADR-010 修订文本为准；出口 NAT 之后多个用户合并计入同一个地址桶——安装包暴露配额调节键（见 Dev Notes「设计要点」）

### AC-5: 请求校验与注入检测

**Given** 任一经网关的请求（体量上限对全部路由生效，其余检查对非豁免路由生效）
**When** 命中以下任一情形
**Then** 网关在限流与认证之前拒绝，同一请求以第一个命中的阶段定码（按下列顺序）：
- 请求行（路径 + 查询串）或请求头体量超过模块常量上限 → 400，`EXCEPTION_502`，`context.stage = "request_size"`——在中间件适配层、调用网关服务之前判定，先于其余一切阶段
- 路径不规范（含空字节或控制字符、点段穿越、非法百分号编码，或长度超过上限）→ 400，`EXCEPTION_502`，`context.stage = "path_validation"`
- 带 `Transfer-Encoding` 头（分块发送请求体——不论是否同时声明 `Content-Length`：`Transfer-Encoding` 生效时声明长度不可信），或 `Content-Length` 存在但无法解析为非负整数（按分块请求同等处理）→ 411，`EXCEPTION_505`，`context.stage = "body_size_limit"`（不读取请求体）
- `Content-Length` 超过路由层级的请求体上限 → 413，`EXCEPTION_504`，`context.stage = "body_size_limit"`、`limit`（不读取请求体）
- 路径、查询串或请求头的值命中高置信注入特征 → 403，`EXCEPTION_503`，`context.stage = "injection_detection"`

**And** 路径段里的穿越属路径规范性（400），查询串与请求头里的穿越属注入特征（403）；请求体不参与注入检测；拒绝响应的 `context` 只含 `stage`（413 与 411 另含 `limit`），命中规则与证据片段只进结构化日志（含 `request_id`）——`rule` 为特征级标识（如 `sql/time_based`），`evidence` 是以命中起点为锚的证据片段（自其前至多 64 字符处起、至多 200 字符，必含命中起点；命中不超过 200 字符时含完整命中），写入日志前经 URL 敏感参数脱敏（凭据类参数名集合；查询串检视目标没有前导 `?`，行首形态同样覆盖）并转义引号、反斜杠与控制字符。证据窗口的左缘落在凭据类参数的名里或值里时吸附到命中之前的参数边界——脱敏靠「参数名=」识别，残缺的名或值它认不出来。本 AC 的拒绝指网关拒绝；透传端点由应用自答的 4xx（登录失败 401、参数校验 422 等）属放行后的应用响应

**验证标准/Validation Criteria:**
- [ ] 注入特征集为四类十种高置信形态，逐条可辨识（`rule` 取特征级标识）：SQL 五种——恒真式（`' or … = …`，操作数为不含空白的有界多词元）、联合查询（`union [all] select`）、堆叠语句（`;` 后接 `drop table` / `delete from` / `insert into` / `truncate table` / `update … set`）、时间基（`[pg_]sleep(<数值>)`、`benchmark(<数值>,`）、`waitfor delay`；XSS 三种——脚本标签（`<script`、`</script`）、事件属性（`on` + 十个事件名 + `=`）、`javascript:` 伪协议；命令替换 `$(`…`)`；路径穿越 `../`、`..\`。**反引号不是特征**——Markdown 行内代码在本产品的规划文档与检索词中高频出现（立项事实第 10 条），正则无法区分反引号包裹的是命令还是代码片段。特征正则须线性回溯——相邻量词只落在互斥字符集上、重复次数有界：含空白的无界操作数接空白量词对「' or 」重复是二次回溯（实测 16 KiB 462.8 ms，收窄后 0.28 ms）；可选斜杠与其前空白分属两个量词时对「`<` + 空格填充」同样二次（实测 1076.9 ms，并组后 0.16 ms）
- [ ] 待检目标范围：原始路径（不含查询串）、解码路径、查询串的原始形态与解码形态、除 `Authorization` 与 `Cookie` 外全部请求头的值（同名重复的头逐个取值，经 `Headers.items()` 之类保留重复项的接口——不能先转字典）；查询串按表单规则解码（`+` 视为空格），至多连续解码 2 层；`Cookie` 豁免的依据是应用不从 Cookie 读取业务输入（认证走 Bearer）
- [ ] 体量上限（模块常量，不设环境变量）：请求行 ≤ 8 KiB、请求头 ≤ 100 个且合计 ≤ 16 KiB（「合计」= `scope["headers"]` 全部各项头名与头值的字节长度之和，含不参与注入检测的 `Authorization` 与 `Cookie`；头名已由服务器小写化，同名头各自成项；「100 个」按 `scope["headers"]` 的项数计——httpx 客户端自带 5 个头）——在适配器层做 O(1) 判定，对全部经网关的请求生效（含健康检查与指标端点），正则只在通过上限的目标上运行。该上限保护的是限流之前的正则检测与下游，不保护 ASGI 服务器的解析内存（uvicorn 的 httptools 与 h11 两种实现都接受 60 KiB 的头值、20 KiB 的请求行与 300 余个请求头——解析层上限归边缘反向代理，OD-1）
- [ ] 线性性行为锁：单目标上限取 16 KiB；对抗语料按特征标识键控，覆盖每条特征的两种构造——「单元重复」（攻击单元首尾相接铺满）与「单起点长填充」（单元只出现在开头、其后接会触发回溯的长填充，如 `<` 后接全空格、`sleep(` 后接全空格），外加全引号、全空格、全百分号三种通用形态，共 34 种。目标串一律不得命中——检测器首个命中即返回，命中的目标量到的是排在前面特征的扫描、不是本特征（单元写成差一个字符才命中的形态，如 `union select0`、`sleep(5`、`<script0`）。每种在 1 KiB、4 KiB 与 16 KiB 三个尺寸由小到大逐轮交替采样各 15 次（同一段负载同时作用于分子与分母，耗时比不被瞬时机峰单侧抬高），取**最小值**再比：16 KiB 的最小耗时 < 50 ms，且 16 KiB 与 4 KiB 的最小耗时之比 < 8（线性实现约 4~6、二次实现接近 16；阈值取 6 时满载余量偏薄——实测最小值比最高到 5.7）。不得用中位数——并行测试的抢占尖峰抬高的是分子，线性实现也会随机红（实测：取中位数空载约一成、满载约八成五的失败率；取最小值后零越阈）。**任一样本超过 1 秒即判失败**——特征回退成三次方时 16 KiB 的单个样本要跑约 22 分钟（实测 1 KiB 0.40 秒、4 KiB 21 秒），不快速失败则 CI 以作业超时收场；线性实现的 16 KiB 样本重载下不超过 2.4 ms，余量 400 倍。**新增或修改特征必须同步补对抗形态**——「`<script` 重复」一种构造对「`<` + 空格填充」的二次回溯没有判别力（修前 16 KiB 1076.9 ms 仍然通过）；覆盖断言把语料绑定到特征清单（每条特征至少各有一条两种构造），新增特征而不补语料即红
- [ ] 请求体上限三层：标准路由 2 MiB；上传路由缺省为 `SINGLE_UPLOAD_THRESHOLD`（100 MiB）+ 1 MiB 多部分封装开销——非分片的单文件上传本就以 100 MiB 为界（更大的文件走分片接口），分片最大 `XLARGE_PART_SIZE`（100 MiB），归档写操作的请求体含最大 10485760 字符的 `evidence_blob`；批量上传缺省 512 MiB——应用层的批量总量上限是 20 GB（`MAX_BATCH_SIZE`），但批量端点把每个文件整体读入内存（`document_upload.py:230`），容器内存上限 4 GiB，网关按应用实际可处理的量收口（登记 OD-21）。三层上限都是**单请求**上限：不约束并发，也不约束解析后的堆内存（见下一条）。跨层断言见 Task 11；超限 413 且下游应用未被调用
- [ ] 上传与批量端点的 `metadata` 表单字段长度上限 65536 字符（`Form(max_length=65536)`，越限 400 + `EXCEPTION_201`，处理器不被调用——Task 7 循环 E）：该字段原先没有长度上限，请求体的字节上限挡不住它解析后的内存放大（实测 32 MiB 的 JSON 列表放大到 413 MiB）；跨层断言 `GATEWAY_MAX_BODY_BYTES_UPLOAD ≥ SINGLE_UPLOAD_THRESHOLD + 4 × 65536 + 64 KiB`（`max_length` 按字符计，UTF-8 下一个字符最多 4 字节；64 KiB 为多部分封装余量；该下界被上一条的 `+ 1 MiB` 蕴含，写出来是为说明 1 MiB 余量的来由）
- [ ] 411 的判定只看 `Transfer-Encoding` 头是否存在，不解析其取值、不依赖 ASGI 服务器代为拒绝——实测：两头并存时 uvicorn 的 httptools 实现在解析层回 400，h11 实现却把请求连同两个头放行到应用。`Content-Length` 存在但无法解析为非负整数（按 `int(值.strip())` 解析，解析失败或结果为负）→ 按分块请求同等处理（411）——这是不依赖解析器行为的兜底分支（`int('-1')` 解析成功，负值不触发超限判定，须显式置位）；不可解析的声明长度基本在 uvicorn 解析层即被拒绝，实测能到达应用的只有带尾随空白的形态（httptools 实现下原样送达，剥离空白后可解析），网关只保证不因其放行
- [ ] 良性语料零误拦：合法路径形态（UUID、ISO 时间、中文与 Markdown 符号 `#`/`--`/反引号/下划线、base64url 片段、JWT 样式的 `Authorization`、含撇号的自然语言查询串）全部不被判注入；业务与自然语言用词同样放行——`benchmark (2026)`、`benchmark(2026)`、`benchmark(5 家企业)`、`sleep (rem)`、`sleep(8 小时)`（审查前的时间基特征只认「函数名 + 左括号」，这五个样本全部误拦）、`it's … or … board's`（恒真式特征放宽操作数后不得反过来误拦自然语言；操作数收窄过窄时相邻字面量拼接形态 `' or 'a' 'b'='ab'` 会漏报）。语料须以真实空格形态书写——`+` 代替空格等于没测解码形态
- [ ] 恶意语料必拦：四类十种特征逐条至少 1 个样本，含 URL 编码与双重编码变体、`+` 空格变体、大小写混淆；时间基须含 `SLEEP(5)`、`pg_sleep(10.5)`、`sleep('5')`、`BENCHMARK(1000000,MD5('a'))` 四种实参形态。**接受的漏报面**（写明而非隐瞒）：实参带空白、变量、科学计数法或十六进制的 `SLEEP (5)`、`pg_sleep (10)`、`SLEEP(@x)`、`SLEEP(1e3)`、`SLEEP(0x05)` 不拦——补上它们就得放宽「数值实参」的边界，而放宽后误拦的是业务文本；此类变体由应用层参数化查询兜底。**残余误拦**：`benchmark(3, 5 家企业)` 形态（数值 + 逗号 + 非数值第二参）仍被时间基特征命中——与真实攻击形态 `benchmark(N, expr)` 无法在正则层区分，检出即拒属可接受取舍
- [ ] 既有 `IntrusionDetectionServicePort` 及其实现零改动，不作为网关的阻断控制——由架构守护锁定（Task 11.2：网关链路新增的三处模块零该端口引用）
- [ ] 注入拦截属纵深防御：应用层参数化查询与 Schema 校验不因本 Story 改变

### AC-6: 客户端身份可信与安全响应头

**Given** 请求经网关
**When** 网关解析客户端地址并返回响应
**Then** 客户端地址按以下规则解析：直连对端不在可信代理列表 → 取直连对端并忽略 `X-Forwarded-For`；在列表内 → 以 `Headers.getlist("X-Forwarded-For")` 取全部头值、用逗号拼接后切分，先对全部项解析（任一项不可解析即整链不可信），再自右向左取第一个非可信地址；每项先剥离首尾的空格与制表符再解析（多级链的常见形态是「逗号 + 空格」——不剥离则每项都不可解析、整链回退，全部经代理的客户端坍缩）；剥离后为空串的项按不可解析处理；任一项无法解析为 IP 地址 → 整链视为不可信。转发链的非空项超过 32 个同样按整链不可信处理——正常部署只有几跳，超长链只会来自构造请求（体量上限内仍可塞进约 4000 项，逐项解析同步占用事件循环且发生在限流之前）。地址项只接受裸地址形态（IPv4 点分十进制或 IPv6 冒分十六进制）——带端口或方括号的形态、`unknown` 占位一律按不可解析处理，RFC 7239 的 `Forwarded` 头不解析；IPv4 映射的 IPv6 地址（`::ffff:a.b.c.d`）先归一为 IPv4 再判定。信任判定与解析得到的客户端地址都基于跳地址本身——IPv6 不折叠 /64；/64 折叠只发生在拼限流键时（`2001:db8:1:2:abcd::1` → 限流键 `2001:db8:1:2::`），指标端点限源与拒绝日志用的是未折叠的地址（先折叠会让 IPv6 回环 `::1` 变成 `::`、恒 403，缺省白名单里的 `::1` 成为死配置）
**And** 回退分两种：可信对端没有带 `X-Forwarded-For`，或头值全部剥离首尾空白后为空串（「为空」的判定口径——仅含空白的头值视同缺失）→ 静默取直连对端，不告警（这是未经转发的普通直连形态）；头非空但整链不可信（含不可解析项，或链上无非可信地址）→ 客户端地址按 `0.0.0.0` 处理并记 WARNING（含直连对端地址，按直连对端限频，每对端每分钟至多一条）。不取直连对端：对端是代理地址，落在外部不可达的内网段里，会让指标端点被此类请求读取；`0.0.0.0` 不在任何白名单内，且让全部此类请求共用 `ip:0.0.0.0` 一个桶。非 IP 对端（含 `scope["client"]` 为 None）同按 `0.0.0.0` 处理，且不信任转发头
**And** 可信代理缺省只含回环地址（`127.0.0.0/8,::1`）——不默认信任任何内网网段。经反向代理到达的部署必须显式配置代理地址：不配置时转发头被整体忽略、全部客户端坍缩为代理地址（Linux 安装包见 AC-12）；缺省可信回环的前提是回环对端是会清理客户端转发头的反向代理——同机进程直连应用端口、rootless 容器端口转发等会让不可信来源以回环身份到达的形态，须把 `GATEWAY_TRUSTED_PROXIES` 置空；可信代理列表含前缀长度小于 8（IPv4）或 16（IPv6）的网段属非法配置——`0.0.0.0/0`、`::/0`，以及 `0.0.0.0/1` 与 `128.0.0.0/1` 并列这类等价于全信任的写法一并拒绝；IPv4 映射形态书写的网段（如 `::ffff:10.0.0.0/104`）同属非法——地址解析会把映射地址归一为 IPv4，该网段永远匹配不上，配置时须写成 IPv4 CIDR（`10.0.0.0/8`）
**And** 每个经网关的响应（含网关自身拒绝的响应）携带 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`——由网关强制赋值，下游自设的取值（如较弱的 `X-Frame-Options: SAMEORIGIN`）被覆写；经网关的 `/api/v1/**` 响应（含拒绝响应）未自带 `Cache-Control` 时带 `Cache-Control: no-store`（文档端点除外）；除 `docs` 规则的三条路径外的全部经网关响应（含 `/api/v1` 之外的 404 与 `/docs/oauth2-redirect`）另带 `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`（同样强制赋值；文档三路径不盖掉页面自带的 CSP）——CSP 与另三个安全头同域，`Cache-Control: no-store` 只加在 `/api/v1/**`；HSTS 仅在开关开启时下发；`X-Request-ID` 由外层 `ExceptionContextMiddleware` 统一追加（请求自带该头时原样回显——`exception_context.py:18`），网关不自加。例外：未被应用捕获的下游 500 由最外层的 `ServerErrorMiddleware` 渲染，既不经网关也不经 `ExceptionContextMiddleware`，因此不带这些头（既有行为；安全头的边缘兜底归交付加固专项，OD-1）
**And** 指标端点 `GET /api/v1/system/metrics` 透传但限来源网络（回环与内网地址段，可配置），其余来源 403（`EXCEPTION_204`，`context.stage = "metrics_source_network"`）——解析为 `0.0.0.0` 的请求（非 IP 对端、整链不可信）恒 403；网段判定按配置的 CIDR 列表逐项包含判断，不使用 `ipaddress` 的聚合属性
**And** 文档端点随开关（`GATEWAY_DOCS_ENABLED`）启停：应用在文档开启时注册四条文档路由——`/docs`、`/docs/oauth2-redirect`（FastAPI 为 Swagger UI 的 OAuth2 回调页缺省注册）、`/redoc`、`/openapi.json`；网关透传其中三条（`docs` 规则），`/docs/oauth2-redirect` 不列入透传、落入缺省规则（需认证；本仓未实现授权码流程，用不到该回调页）。关闭时应用工厂不注册任何文档路由（`openapi_url=None` 即一并移除四条）：三条 `docs` 规则路径由网关直接 404（在认证之前），`/docs/oauth2-redirect` 走缺省规则——未认证 401、带有效令牌 404（应用未注册该路由）。网关与应用两层同时生效

**验证标准/Validation Criteria:**
- [ ] 可信代理解析单测（解析函数直测 + `ASGITransport(client=…)` 直设对端）：不可信对端伪造 `X-Forwarded-For` 不生效；可信对端多级链取值正确（样本含 `198.51.100.7, 203.0.113.9, 10.0.0.1` 形态的三级链，以及把同一链拆成两个头行发送——两者解析结果一致）；每项带首尾空白的链正常解析；链上全部可信 → `0.0.0.0` 并告警；链中含不可解析项则整链不可信 → `0.0.0.0`；头缺失或为空时静默取对端、不告警；畸形头按 `0.0.0.0` 处理；非 IP 对端按 `0.0.0.0` 处理且不信任转发头；`::ffff:127.0.0.1` 归一后落在回环网段；IPv6 回环对端 `::1` 是可信代理、不带转发头时客户端地址就是 `::1`（小写压缩形态，不折叠 /64）；可信代理条目是 `/128` 的 IPv6 地址时两跳链自右向左照常跳过它（链上地址按整地址判定），可信网段宽于 /64 时客户端地址同样保留完整形态；解析为 `0.0.0.0` 的请求访问指标端点得 403，IPv6 回环经真实解析后访问指标端点放行
- [ ] 伪造 `X-Forwarded-For` 不能产生新的限流桶（不可信对端场景）
- [ ] 安全头断言覆盖放行响应与全部拒绝出口（裸应用单测不断言 `X-Request-ID`）
- [ ] 指标端点：内网来源 200、基准测试保留段（`198.18.0.0/15`）来源 403 + `EXCEPTION_204`；`METRICS_AUTH_ENABLED` 既有配置项零消费的现状不扩大（`MetricsConfig.auth_enabled` 除定义与装配外无读取点——由架构守护锁定，Task 11.2）
- [ ] 网关日志与错误响应不含令牌明文、Cookie 与 `Authorization` 值。拒绝日志里取自请求的三个字段——请求 ID、路径、证据——截断后加引号输出（上限依次为 128 / 512 / 200，引号内转义反斜杠、双引号与控制字符）：只转义控制字符不够，`X-Request-ID` 与解码后的路径都可能带空格，不加引号就能在单行里伪造出别的字段。注入命中另带 `rule` 与 `evidence` 两个字段——`rule` 为特征级标识，`evidence` 为至多 200 字符的证据片段，经 URL 敏感参数脱敏（凭据类参数名集合与共享脱敏正则同源，覆盖行首形态；窗口左缘落在凭据类参数段内时吸附到参数边界，残缺的密钥片段不入证据）；其余拒绝出口不带这两个字段。500 兜底分支的异常日志同样给请求 ID 加引号。日志格式化函数对客户端地址转义控制字符（规范 IP 上是空操作，不加引号）；证据片段与特征标识不出现在响应体
- [ ] 文档开关：关闭时三条文档路径未认证即 404、`/docs/oauth2-redirect` 未认证 401 而已认证 404，四条文档路由都不在 `create_app().routes` 中；开启时三条透传路由可达，`/docs/oauth2-redirect` 未认证得 401
- [ ] 覆盖面说明：可信代理解析的全部规则由单测承载（Task 7 循环 B）；验收场景只覆盖「独立计数」与「不可信对端忽略转发头」两条；日志断言只在单测

### AC-7: 故障语义

**Given** 限流存储（Redis）不可达
**When** 请求到达网关
**Then** 除健康检查与指标端点外的请求返回 503（`ServiceUnavailableError`，`EXCEPTION_303`，`context.component = "rate_limiter_store"`）；行为 fail-closed——无法判定限流的请求不得放行
**And** 健康检查 `GET /api/v1/system/health` 始终 200，指标端点 `GET /api/v1/system/metrics` 仍可抓取——两者都不依赖限流存储

**验证标准/Validation Criteria:**
- [ ] 集成：以环境变量把 Redis 指向本机未监听端口后重建应用（真实客户端，不使用替身）→ 受保护路径 503 + `EXCEPTION_303`，健康检查 200，指标端点 200；恢复后自动放行——不重建应用，在原端口起一个转发到真实 Redis 的 TCP 转发器（`asyncio.start_server`）后再次请求得到 200（网关无状态；redis-py 5.3.1 在连接未建立与连接被服务端切断两种情形下都会在下次请求自动重连——已用探针实测）。该子项只在集成用例承载（Task 7 循环 D），验收场景不含恢复步
- [ ] 认证失败的错误形态由共享认证依赖决定，本 Story 不另行包装
- [ ] 可用性 ≥ 99%（epics）不在单测可证范围——由本 AC 的故障语义（仅限流存储不可达才 fail-closed、健康检查与指标端点豁免）承载，登记为设计保证

---

### AC-8: 性能与并发

**Given** 网关已装配，真实 Redis 可用
**When** 测量入口链开销与并发承载
**Then** 200 次已认证请求访问零存储 IO 的端点（`GET /api/v1/auth/me`），入口链（网关 + 会话中间件 + 轻量端点）耗时 P95 < 50 ms（MVP 口径；阈值按 `SISYS_TEST_PARALLELISM` 缩放）；100 路并发已认证请求经完整应用工厂全部得到确定性响应（2xx，无 5xx），连接无泄漏（可观测断言：从同一 Redis 连接池能连续取满 `max_connections` 个连接——在用数回到 0；PG 连接池的检出数回到用例开始前的基线）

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
- [ ] `tests/contracts/test_api_contract_api_gateway.py`：yaml 通过 OpenAPI 3.1 校验；以共享错误响应构造函数对 400/401/403/411/413/429/503 各类异常渲染的响应体符合新增的 `DomainErrorResponse` schema（见 API 契约；零服务依赖）；`Retry-After` 与 `X-RateLimit-*` 响应头逐项断言
- [ ] 异常体系：`poetry run pytest tests/unit/domain/exceptions/ -v` 与 `tests/unit/interfaces/api/test_exception_handlers.py` 全绿；三条红线自查零输出
- [ ] Story 1-12 阻塞项 Subtask 5.24/5.25 就地加注「由 Story 7-3 承接完成」；台账「7-3 立项前置清单」第④条标注密钥形态落档位置
- [ ] 网关拒绝经 `exception_metrics.record_exception` 计数：以替身断言调用时传入新异常类名与码（`sisys_exception_total` 当前未接入 `/api/v1/system/metrics` 端点，经 HTTP 不可见——登记 OD-11）

### AC-10: 令牌与密钥加固

**Given** 应用工厂构造期间解析 `auth_service`（`create_app()` 返回前即触发），且认证配置不完整——密钥缺失、短于 32 字符，签发者或受众为空，或其余既有校验项不过（过期时间、口令策略、锁定时长）
**When** 组合根构造认证服务
**Then** 构造失败并抛 `ConfigurationError`（`EXCEPTION_101`），消息列出全部校验错误项——不再以空密钥签发令牌

**And** 访问令牌携带 `iss`（签发者）与 `aud`（受众），JWT 头 `typ` 为 `at+jwt`；刷新令牌携带 `iss` 与 `aud`（头保持缺省 `typ: JWT`，类型互斥仍由既有的 `type` 声明承担）
**And** 校验从严：`iss` 不符、`aud` 缺失或不符、`typ` 不是 `at+jwt` 的访问令牌一律 401（RFC 9068 另允许 `application/at+jwt`——本仓唯一签发方固定签发 `at+jwt`，不放宽）；部署前签发的无 `iss`/`aud` 令牌——访问与刷新——随之失效

**验证标准/Validation Criteria:**
- [ ] 配置校验只在组合根接线处触发，校验集为 `AuthConfig.validate()` 的全部校验项：`AuthConfig.from_env()` 与 `JWTService` 的直接构造行为不变——既有 22 处 `AuthConfig(…)` 直构与 `test_auth_config.py`「无环境变量返回空密钥缺省」等用例零改动全绿
- [ ] 清空 `JWT_SECRET_KEY` 后 `resolve("auth_service")` 抛 `ConfigurationError`，消息包含全部错误项；配置完整时解析成功
- [ ] `JWT_ISSUER`、`JWT_AUDIENCE` 两个配置键有缺省值（`sisys`、`sisys-api`），空串即校验失败
- [ ] 单测：签发产物的 claims 与头逐一断言；`iss` 不符、`aud` 缺失、`aud` 不符、`typ` 缺失或为其他值四类令牌均被 `verify_token` 拒绝；`aud` 为数组且含配置受众时通过（验收场景只覆盖「另一受众签发」一类，其余三类由该单测承载）
- [ ] 刷新令牌校验路径对新签发的刷新令牌行为不变（`aud` 存在性校验在 `_decode` 内统一完成，`verify_refresh_token`、`get_refresh_token_jti`、`get_expires_at` 四个调用方一致——python-jose 对缺 `aud` 的令牌放行，校验须自己存在）；`verify_token` 恰调用一次 `jwt.decode`、且 `algorithms` 恒为配置的单个算法——两条断言由本 Story 自有用例承载，不依赖 Story 91-3 将删除的 `TestJWTExpiresAt`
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
**Then** 八个长驻容器（Redis、PostgreSQL、Qdrant、MinIO、Neo4j、RabbitMQ、Traefik、应用）全部在运行且 Docker 健康状态恰为 `healthy`，一次性迁移容器已退出且退出码为 0——安装脚本在等待之后逐个精确核对（`unhealthy` 含 `healthy` 子串，不做子串匹配；停止的容器保留着陈旧的 `healthy`，必须同时看运行状态），有未健康容器即打印其日志末 50 行并以非零码退出，不打印完成信息；重跑 `install.sh` 时的幂等检查同口径——八个容器全部在运行且健康才打印「所有组件已是最新状态」并以 0 退出，否则点名未运行或未健康的容器并以 1 退出；`https://<主机名>:<HTTPS 端口>/api/v1/system/health` 返回 200（Traefik 默认自签证书）；以不存在的账号经 Traefik 登录得到 401 + `EXCEPTION_205`（证明数据库链路可用，而非 500）；应用端口不再映射到宿主（验证脚本以 `docker port sisys-app` 无输出判定）
**And** 内网客户端身份正确：Traefik 使用固定网段内的静态地址，应用只信任该地址发来的 `X-Forwarded-For`——两个内网客户端各自独立计数
**And** 安装脚本按 `.env` 的仓库与标签拉取应用镜像，生成不少于 32 字符的 `JWT_SECRET_KEY` 并注入应用；打印的访问地址是经 Traefik 的 HTTPS 地址；文档端点与 Dashboard 缺省关闭
**And** 基础设施端口（Redis、PostgreSQL、Qdrant、MinIO 及其 Console、Neo4j）只绑定宿主回环地址，运维访问经 SSH 隧道——Redis 无密码且持有令牌吊销与限流状态，不得对内网开放；RabbitMQ 不映射宿主端口
**And** 经 Traefik 访问时网关的能力端到端生效（未认证 401、超配额 429 各验证一次）

**验证标准/Validation Criteria:**
- [ ] 运行契约对齐：compose 的应用环境变量逐项使用应用实际读取的键名（映射表见 Dev Notes「Linux 安装包运行契约」），取值映射到 compose 内的服务主机名；旧键名（`DATABASE_URL`、`REDIS_URL`、`QDRANT_URL`、`MINIO_ENDPOINT`、`MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY`、`NEO4J_URI`、`NEO4J_USER`、`SISYS_ADMIN_PASSWORD`）零残留
- [ ] 数据库迁移：镜像含 `deploy/postgresql/alembic`；compose 的一次性迁移服务以 `/app/.venv/bin/python -m alembic -c deploy/postgresql/alembic/alembic.ini upgrade head` 执行（必须 `python -m`——镜像依赖以 `--no-root` 安装、`PYTHONPATH` 是 `/app/src`，直接调 `alembic` 可执行文件会 `No module named 'src'`），应用服务在其成功结束后启动；安装脚本等迁移容器退出后以退出码 0 为通过，非 0 则打印其日志并以非零码退出
- [ ] RabbitMQ 服务与应用读取的 `RABBITMQ_HOST`/`PORT`/`USERNAME`/`PASSWORD` 就位；其镜像名与标签、健康检查参数、容器内挂载点与开发 compose 一致；应用 `depends_on` 其健康
- [ ] Traefik：应用路由绑定 `websecure` 并启用 TLS；启用 `ping` 且容器健康检查命令为 `traefik healthcheck --ping`；对外端口绑定 IPv4（安装包只提供 IPv4 入口）；生产安装包关闭 Dashboard；主机名经 `SISYS_HOST` 可配（缺省 `sisys.local`）
- [ ] 客户端地址：compose 为 `sisys-network` 固定网段（`SISYS_NETWORK_SUBNET`，可配）、Traefik 取静态地址（`SISYS_TRAEFIK_IP`）、网络保持 IPv4；应用环境变量 `GATEWAY_TRUSTED_PROXIES` 恰为该地址；安装脚本在 `.env` 的值解析之后、`up -d` 之前核对该地址落在网段内，且网段与宿主现有路由不重叠（重叠即中止并提示改网段；本项目自己的残留网络不算重叠）
- [ ] 探针：应用容器健康检查打 `/api/v1/system/health`；验证脚本改探经 Traefik 的健康端点（`curl -k --resolve` 指向宿主地址——`sisys.local` 在多数环境不可解析）；安装脚本不探 HTTP 端点，以八个长驻容器的 Docker 健康状态核对收口——对八个长驻容器统一等待（上限 300 秒），上限覆盖依赖链——基础设施里最慢的就绪时刻（`start_period` 加一个 `interval`）加应用在其依赖与迁移就绪后的就绪时刻，再留迁移余量；收尾逐一精确核对，未健康即中止并打印日志末 50 行（实机验收的启动耗时回写此上限）。验证脚本以 `docker port sisys-app` 判定应用端口未发布（容器存在且未发布端口时退出码 0 且无输出），不用 `curl` 探 8080——宿主上恰好有其他服务监听 8080 时会被误报；`.env` 存在但不可读（权限 600，属主 root）时提示改用 `sudo` 并以非零码退出，不带着缺省端口继续探测
- [ ] 镜像拉取：`pull_images()` 的应用镜像名由 `.env` 的 `SISYS_REGISTRY`/`SISYS_IMAGE_PREFIX`/`SISYS_IMAGE_TAG` 组装，清单含 RabbitMQ 镜像；应用镜像拉取失败仍然硬退出。`.env` 已存在时 `setup_env_file()` 只补缺失键、不覆盖既有值——失败后重跑 `install.sh` 不改变既有密码；端口避让函数 `detect_and_resolve_ports()` 的三处存量硬伤（首次调用即中止）与一处潜伏缺陷（`pipefail` 下端口被误判为空闲）随同一循环修复并有行为断言。端口避让的三条口径：同一趟内先定下的端口对后续组件视为占用（MinIO API 自 9000 避让到 9001 后，缺省取 9001 的 MinIO Console 继而避让到 9002）；`.env` 既有端口先登记、不参与避让（避让结果不会写回 `.env`，不再打印「已自动改用」的假告警）；写入之前核对八个端口两两不同，重复即中止并提示修改 `.env`。凭据只经 `ensure_secret` 生成——`openssl rand` 执行失败或输出为空一律中止，不把空密码写进 `.env`（空密码在下次运行会被补缺逻辑当成「仍缺失」重新生成，与已初始化的数据目录永久失配）；`ss` 与 `openssl` 在资源预检阶段预检，缺失即中止并指名。`.env` 既有端口逐键校验取值（须是 1~65535 的十进制整数，不带前导零与空白——`abc` / `70000` 会拖到 `compose up` 才失败，`0080` 与 `80` 会被当成两个端口）。以字面值写 `.env` 的两条约束：取值须能按形态预检的裸值白名单保存（不含 `$`、`#`、反斜杠与换行，首尾不是空白或引号——`$` 会被 Compose 插值，反斜杠与 `$` 下次会被自身的预检拒绝），不合规在写入之前中止；通过校验的取值把 `&` 与 `|` 转义后再进 sed 的替换串（替换串不是字面通道）。验证脚本在逐项检查之前先 `docker info`——守护进程不可达时指明原因并退出，不把它报成八次「容器未运行」；迁移判断同时看运行状态与退出码（迁移容器仍在运行时退出码就是 0）；Neo4j 端口探测写 `127.0.0.1`（compose 把它绑在 IPv4 回环，bash 的 `/dev/tcp` 不做地址族回退）
- [ ] 端口暴露：除 Traefik 的 80/443 外，compose 中没有绑定 `0.0.0.0` 的端口映射；`SISYS_APP_PORT` 自安装脚本、compose、`.env.example`、验证脚本全部移除
- [ ] `.env.example` 列出网关可调项（`GATEWAY_DOCS_ENABLED` 与四个限流配额键），取值与 compose 的缺省逐字相等；`GATEWAY_TRUSTED_PROXIES` 不在其中——compose 固定取 `${SISYS_TRAEFIK_IP:-…}/32`，在 `SISYS_TRAEFIK_IP` 的注释里说明这层派生
- [ ] 静态断言（`tests/unit/infrastructure/config/`）：上述每一条都有对应断言，探针路径与运行时路由表对账；三个 shell 脚本 `bash -n` 通过
- [x] 实机验收（不在四目录回归内）：按 Dev Notes「Linux 安装包实机验收清单」执行并留痕；实机才能确定的取值（启动等待时长、REST 进程内存）以实测为准回写 compose 与脚本——**已执行（2026-12-06，本开发机 WSL2——用户裁定第 10 条）**：八项全部通过并留痕（Subtask 10.17），三项未验证如实登记；实测应用启动到首次健康探测成功 15.3 秒、空载常驻内存约 362 MiB，`start_period: 30s` 与 `APP_HEALTH_TIMEOUT=120` 无需调整（该变量自代码审查 Round 1 起由八个长驻容器的 300 秒统一上限 `HEALTH_WAIT_TIMEOUT` 取代——同一实测仍是其取值依据）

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
| `GatewayRequest` | `src/domain/value_objects/gateway_request.py` | 必填：`method`、`raw_path`（未解码，不含查询串）、`path`（已解码，不含查询串）、`client_ip`。可选字段一律带缺省并置于必填字段之后（dataclass 不允许无缺省字段跟在有缺省字段后）：`content_length: int \| None = None`、`chunked: bool = False`（请求带 `Transfer-Encoding` 头——不论是否同时带 `Content-Length`；或声明长度存在但无法解析为非负整数——适配器以 `int(值.strip())` 解析，失败或结果为负即置本位）、`token: str \| None = None`、`inspection_targets: tuple[str, ...] = ()`（注入检测目标——由接口层适配器构造并受体量上限约束：原始路径、解码路径、查询串的原始形态与按表单规则解码至多两层的形态、除 `Authorization` 与 `Cookie` 外全部请求头的值）。校验：`client_ip` 为合法 IP 地址，违例抛 `EntityValidationError`（242）；`method` 不设白名单——不在路由表方法域内的请求（含小写等异常方法）由缺省规则接住（需认证），不让外部输入触发值对象异常 |
| `GatewayDecision` | `src/domain/value_objects/gateway_decision.py` | `rule_id`、`principal: TokenPayload \| None`、`rate: RateLimitResult \| None`（已认证取用户层结果，未认证取匿名层结果——不存在「取更紧一层」的第二种读法；豁免路由为 None，此时不下发 `X-RateLimit-*`） |
| `TokenBucketPolicy` | `src/domain/value_objects/rate_limit_policy.py` | `refill_tokens_per_second: float`、`capacity: int`；两者必须为正；违例抛 `EntityValidationError` |
| `RateLimitResult`、`InjectionDetectionResult`（既有） | `src/domain/value_objects/api_security_result.py` | 保留并补单测；检出时 `InjectionDetectionResult.severity` 取 `"high"`（既有缺省 `"medium"` 不动）；`InjectionDetectionResult` 增 `rule` 字段（特征级标识，如 `sql/time_based`，缺省空串），`original_input` 的口径是以命中起点为锚的证据片段（自其前至多 64 字符处起、至多 200 字符，必含命中起点；命中不超过 200 字符时含完整命中）；`AuthValidationResult` 随 `validate_api_auth` 退场而移除（零消费方；移除时点在端口声明改写的同一循环——Task 2 循环 C） |

- [ ] 路由策略模型（纯领域，无 I/O）位于 `src/domain/services/gateway_route_policy.py`：`RouteRule`（规则 ID、方法集、精确路径或路径前缀、访问级别 `PUBLIC`/`AUTHENTICATED`、所需角色、限流层级、请求体上限层级、豁免标记、来源网络限制标记）与 `GatewayRouteTable`（`resolve(method, path)`）。匹配规则：
  - 以**解码后的** `path`（不含查询串）为匹配输入，与应用路由器同源——不得在 `raw_path` 上匹配（`/%61pi/v1/audit/x` 解码后才是审计路径）。路由表只认一个路径参数，匹配输入的取舍发生在网关服务调用路由表处（Task 6）
  - 表中「`<前缀>/**`」是「前缀以路径段为界、含前缀自身」的简写：`/api/v1/roles` 命中 `/api/v1/roles` 与 `/api/v1/roles/…`，不命中 `/api/v1/roles-x`
  - 不做尾斜杠与大小写归一：`/api/v1/system/health/`、`/API/V1/…` 落入缺省规则（需认证），属安全方向的偏差
  - 优先级：精确路径 > 更长前缀 > 缺省规则——前缀之间按**路径实际命中的前缀长度**比较，规则自带的其他更长前缀若未命中不参与比较（规则 a 的前缀集含 `/api/v1` 与 `/api/v1/legacy/x` 时，`/api/v1/items/x` 只命中其 `/api/v1`，应输给命中 `/api/v1/items` 的规则 b）；构造期校验规则 ID 唯一、层级取值合法、同优先级（同为精确路径，或同为前缀且有相同前缀）且方法集相交的规则不重叠——缺省规则天然覆盖全域，豁免重叠校验；违例抛 `ConfigurationError`（101）
  - 构造期校验的又一处一致性约束（违例抛 `ConfigurationError`，101）：层级为 `EXEMPT` 的规则必须同时标 `exempt`——未标时网关服务不走豁免分支，静默落到 IP 层与标准上限
  - 路由表是纯静态规则集：文档开关不在路由表内判定——`docs` 规则常驻，开关关闭时由网关服务在路由策略判定之后抛 `NotFoundError`
  - 路径长度上限按未解码的原始路径（不含查询串）计
- [ ] 缺省路由表（唯一事实源，与运行时路由表对账——AC-1、AC-3）：

| 规则 | 匹配 | 访问 | 角色 | 限流层级 | 请求体上限 |
|------|------|------|------|----------|------------|
| `auth-login` | `POST /api/v1/auth/login`、`POST /api/v1/auth/refresh` | 透传 | — | 认证端点层（取代 IP 层） | 标准 |
| `auth-logout` | `POST /api/v1/auth/logout` | 透传 | — | IP 层 | 标准 |
| `health` | `GET /api/v1/system/health` | 透传并豁免全部检查 | — | 豁免 | 豁免 |
| `metrics` | `GET /api/v1/system/metrics` | 透传 + 限来源网络 | — | 豁免（存储故障期间可观测性仍可用） | 豁免 |
| `docs` | `GET /docs`、`/redoc`、`/openapi.json`（第四条文档路由 `/docs/oauth2-redirect` 不在其中，落入缺省规则） | 文档开关开启时透传，关闭时 404 | — | IP 层 | 标准 |
| `admin-audit` | `/api/v1/audit/**`（全部方法） | 需认证 | `admin` | IP 层 + 用户层 | 标准 |
| `admin-roles` | `POST`/`PUT`/`DELETE` 前缀 `/api/v1/roles`（含其自身与子路径，以路径段为界） | 需认证 | `admin` | IP 层 + 用户层 | 标准 |
| `document-upload` | `POST /api/v1/documents`（非分片单文件上传）、`POST /api/v1/archive/archive`（请求体含最大 10485760 字符的 `evidence_blob`） | 需认证 | — | IP 层 + 用户层（标准档——单请求操作） | 上传 |
| `document-chunked` | `PUT /api/v1/documents/chunked/**`（分片上传） | 需认证 | — | 分片上传档：匿名层 `ip_upload:` 桶 + 用户层 `user_upload:` 桶，均取上传档配额 | 上传 |
| `document-batch` | `POST /api/v1/documents/batch` | 需认证 | — | IP 层 + 用户层（标准档——单请求操作） | 批量 |
| 缺省 | 其余全部路径与方法（含未知路径） | 需认证 | — | IP 层 + 用户层 | 标准 |

- [ ] 配置（`src/infrastructure/config/gateway.py`，`GatewayConfig`：`frozen dataclass` + `from_env()`，解析失败或取值非法抛 `ConfigurationError` 且消息指明键名，不带抑制注释；`from_env()` 自带校验，与 `RedisConfig`/`CompressionConfig` 同形态）。环境变量名沿用仓内「大写 + 域前缀」惯例：

| 环境变量 | 缺省值 | 含义 |
|----------|--------|------|
| `GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE` | `600` | IP 层：每分钟补充的令牌数 |
| `GATEWAY_RATE_LIMIT_IP_BURST` | `200` | IP 层：桶容量 |
| `GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE` | `20` | 认证端点层（登录、刷新，按客户端地址）：每分钟补充的令牌数 |
| `GATEWAY_RATE_LIMIT_AUTH_BURST` | `10` | 认证端点层：桶容量 |
| `GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE` | `300` | 用户层标准档（一般路由，按认证主体）：每分钟补充的令牌数 |
| `GATEWAY_RATE_LIMIT_USER_BURST` | `100` | 用户层标准档：桶容量 |
| `GATEWAY_RATE_LIMIT_USER_UPLOAD_REQUESTS_PER_MINUTE` | `1200` | 分片上传路由的匿名层与用户层（按客户端地址 / 认证主体）：每分钟补充的令牌数——10 MiB 分片在 1 Gbps 链路上约 12 片/秒，IP 层与标准档的缺省值都会卡住它 |
| `GATEWAY_RATE_LIMIT_USER_UPLOAD_BURST` | `400` | 分片上传档：桶容量（匿名层与用户层同值） |
| `GATEWAY_TRUSTED_PROXIES` | `127.0.0.0/8,::1` | 可信代理的 CIDR 列表（逗号分隔，空串表示不信任任何转发头）——缺省只信回环，不默认信任任何内网网段 |
| `GATEWAY_METRICS_ALLOWED_NETWORKS` | `127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16` | 指标端点允许的来源网络 |
| `GATEWAY_MAX_BODY_BYTES` | `2097152` | 标准路由请求体上限（2 MiB） |
| `GATEWAY_MAX_BODY_BYTES_UPLOAD` | `105906176` | 上传路由请求体上限（`SINGLE_UPLOAD_THRESHOLD` 100 MiB + 1 MiB 多部分封装开销） |
| `GATEWAY_MAX_BODY_BYTES_BATCH` | `536870912` | 批量上传请求体上限（512 MiB——应用名义上限 20 GB，但批量端点把每个文件整体读入内存（内存峰值约为最大的单个文件加全部不超过 1 MiB 的小文件之和——Starlette 对不超过 1 MiB 的表单文件不落盘）、每个文件另写一份临时文件（`/tmp` 占用约为请求体中大文件部分的两倍），容器内存上限 4 GiB；OD-21） |
| `GATEWAY_MAX_PATH_LENGTH` | `2048` | 路径长度上限（按未解码的原始路径计） |
| `GATEWAY_HSTS_ENABLED` | `false` | 是否下发 HSTS（TLS 在边缘终止，由部署方显式开启） |
| `GATEWAY_DOCS_ENABLED` | `true` | 文档端点开关（应用工厂与网关两层同时生效） |

- [ ] 配置解析口径：整数须为正整数（两侧空白容忍，不接受小数）；布尔只接受 `true`/`1`/`yes` 与 `false`/`0`/`no`（大小写不敏感）——其余取值即非法，不静默当作假；CIDR 列表以逗号分隔、每项解析前先剥离首尾空白、空项忽略，每项须是主机位为零的合法网段（`ipaddress.ip_network(…)` 严格模式，IPv4 与 IPv6 皆可）；`GATEWAY_TRUSTED_PROXIES` 含前缀长度小于 8（IPv4）或 16（IPv6）的网段即非法——`/0`，以及 `0.0.0.0/1` 与 `128.0.0.0/1` 并列这类等价于全信任的写法一并拒绝（等价于无条件采信转发头）；IPv4 映射形态书写的网段（前缀不小于 96 且网络地址为映射地址，如 `::ffff:10.0.0.0/104`）解析期即拒绝并提示改写为 IPv4 CIDR——地址归一会把映射地址转成 IPv4，该网段永远匹配不上
- [ ] 认证配置新增两个键（`AuthConfig`）：`JWT_ISSUER`（缺省 `sisys`）、`JWT_AUDIENCE`（缺省 `sisys-api`），空串即校验失败；`.env.example` 认证段同步。新增受校验的加载函数 `load_auth_config()`（`from_env()` → `validate()` → 有错误即抛 `ConfigurationError`），组合根 `auth_service` 工厂改调它
- [ ] 交付面新增运行时变量：`SISYS_ENTRYPOINT_MODE`（镜像入口：缺省启动 REST，`placeholder` 启动占位服务）、`SISYS_APP_LISTEN_PORT`（镜像内 REST 与占位服务的监听端口，缺省 `8080`——不沿用安装包既有的宿主映射端口变量名 `SISYS_APP_PORT`，两者语义不同）、`SISYS_HOST`（Linux 安装包的路由主机名，缺省 `sisys.local`）、`JWT_SECRET_KEY`（安装脚本生成，不少于 32 字符）；安装包另增 `SISYS_NETWORK_SUBNET`、`SISYS_TRAEFIK_IP`（见 Dev Notes「安装包网络与端口形态」）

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

- 阶段顺序是实现契约（Task 6 以调用顺序断言锁定）：路由策略判定 → 路径规范性 → 请求体上限（带 `Transfer-Encoding` 或声明长度不可解析 → 411，先于声明长度超限的 413 判定）→ 注入检测 → 匿名层限流（按路由层级取认证端点层、IP 层或分片上传档的匿名桶）→ 认证 → 用户层限流（标准档或分片上传档）→ 角色路由。纯计算的校验与检测先于任何存储往返；匿名层限流先于认证（身份不明的洪峰在认证之前被卸载）。请求行与请求头的体量判定不在这条链上——它在接口层适配器构造 `GatewayRequest` 之前完成，对全部请求生效
- 「透传」只表示路由不要求认证：登录、刷新、登出与文档路由照常经过路径规范性、请求体上限、注入检测与匿名层限流；只有 `health` 与 `metrics` 两条规则豁免除「路由策略判定」外的全部阶段（指标端点另做来源网络判定）——依据是这两个处理器不消费查询串与请求头（`system.py:43-51`、`monitoring.py:36-62`）。指标端点豁免限流后内网可无节制抓取（每次请求全量渲染指标），属已知取舍，来源限制保留
- 文档开关关闭 → 路由策略判定之后抛 `NotFoundError`（404），不进入认证；该判定只覆盖 `docs` 规则的三条路径，第四条文档路由 `/docs/oauth2-redirect` 走缺省规则

**`RateLimiterPort` 方法契约**

| 方法 | 语义 | 原子性要求 |
|------|------|------------|
| `async def acquire(bucket_key: str, policy: TokenBucketPolicy) -> RateLimitResult` | 从桶中消费一个令牌并返回剩余与重置信息；`bucket_key` 原样作为 Redis 键使用，不改写、不附加任何前缀（命名空间与层级前缀都由网关服务经 `build_key` 拼装后传入——形态见下方「键」） | **单次 Redis 往返**（Lua 脚本：读状态 → 按流逝时间补充 → 判定 → 扣减 → 写回，不可分割；禁止 Python 侧先读后写） |

- 返回值：`allowed`、`remaining`（= 本次判定之后余量向下取整；拒绝时恒为 0）、`limit`（=容量）、`reset_at`（桶回满时刻，ISO 8601 UTC）、`retry_after_seconds`（AC-4 的定义式；放行时 0）
- 数值表示：Redis 把脚本以 Lua number 回复的值转成整数回复（小数部分被丢弃）——脚本只回复整数与字符串，小数不回传。桶状态以显式格式化的字符串保存与读回，不依赖隐式转换——令牌余量是整数（`string.format('%d', …)`），上次补充时刻是带微秒的秒数（`string.format('%.17g', …)`——不用 Lua 的 `tostring`，它只保留 14 位有效数字，带微秒的时间戳会丢精度）。令牌与「一个令牌」的比较、`retry_after` 的取整须对浮点边界鲁棒（以整数微秒域计算或带 `1e-9` 容差——朴素实现下 `ceil((1 − 20/60) ÷ (1/60))` 会得 41 而非 40）。拒绝当且仅当余量不足一个令牌，拒绝不扣减、余量不为负——`retry_after ≥ 1` 且不超过桶回满秒数据此成立。实现取整数微秒域：令牌按整补充，不足一个令牌的时间余量留在时间戳里；补充后余量触及容量时时间戳对齐到当前时刻（桶已回满，补充间隔自此重新起算——否则静置期的零头会折成下一次补充）。该实现与「小数令牌」的教科书令牌桶等价，由对照精确有理数参考实现的差分回归锁定（AC-4）
- 同一键被不同策略的调用方使用时互不放大：余量以调用方容量封顶、按调用方速率补充
- 时间：限流器以构造参数注入时钟（`clock: Callable[[], datetime]`，缺省本机 UTC），脚本内的时间由调用方传入——这是为了时钟可注入、可测试的设计选择（Redis 7.0 起效果复制下脚本内 `TIME` 亦可用），与 Story 91-3 同口径；脚本对流逝时间取 `max(0, now − last)`，保证时钟回拨不产生负补充
- 键：`build_key("gateway_ratelimit", "<层级>:<身份>")`（如 `sisys:gateway_ratelimit:user:<uuid>`、`sisys:gateway_ratelimit:user_upload:<uuid>`、`sisys:gateway_ratelimit:ip:<地址>`、`sisys:gateway_ratelimit:ip_upload:<地址>`、`sisys:gateway_ratelimit:auth:<地址>`；IPv6 地址取 /64 网络地址的小写压缩形态）；过期时间 = `ceil(容量 ÷ 补充速率) + 1` 秒
- 执行通道：`L1CachePort.eval`（EVAL）——端口没有 `evalsha`，脚本随每次请求传输；改用脚本 SHA 缓存属 `L1CachePort` 的扩展，不在本 Story
- 存储不可达：原异常上抛，由 `APISecurityServiceImpl` 转为 `ServiceUnavailableError`

**`InjectionDetectorPort` 方法契约**：`async def inspect(targets: tuple[str, ...]) -> InjectionDetectionResult`——对每个目标串匹配高置信特征，首个命中即返回 `detected=True`、`injection_type`（`sql`/`xss`/`command`/`path_traversal`）、`rule`（特征级标识，如 `sql/time_based`——同一类别下的多条特征可辨识）与 `severity="high"`；`original_input` 是证据片段——以命中起点为锚，自其前至多 64 字符处起、至多 200 字符（必含命中起点；命中不超过 200 字符时上文让位、完整命中入窗；左缘落在凭据类参数的名里或值里时吸附到命中之前的参数边界——脱敏靠「参数名=」识别，残缺的名或值它认不出来；日志注入与体积防护由消费方的转义与脱敏承担），`rule` 与证据片段只进拒绝日志、不进响应；检出即拒，不做清洗放行（`sanitized_input` 置空）。解码（查询串按表单规则、至多两层）由适配器在构造 `inspection_targets` 时完成，检测器只做匹配；特征正则须线性回溯（AC-5）。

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
| `GatewayRateLimitedError` | `EXCEPTION_501` | `GatewayError` | 429 | 超出令牌桶配额 | `tier`（`ip`/`ip_upload`/`auth`/`user`/`user_upload`）、`limit`、`retry_after`、`reset_at` |
| `GatewayMalformedRequestError` | `EXCEPTION_502` | `GatewayError` | 400 | 路径不规范或超长（`stage="path_validation"`）；请求行或请求头体量超限（`stage="request_size"`） | `stage` |
| `GatewayInjectionDetectedError` | `EXCEPTION_503` | `GatewayError` | 403 | 注入特征命中。命中特征与证据片段经构造器的关键字参数 `rule`、`evidence` 传入，只作为异常属性供拒绝日志读取——不进 `context`，`to_dict()` 不输出（响应体不含）；检测器未给出特征标识时由网关服务回落为注入类别（异常自身的 `rule` 缺省为空串） | `stage="injection_detection"` |
| `GatewayPayloadTooLargeError` | `EXCEPTION_504` | `GatewayError` | 413 | 声明的请求体长度超过路由层级上限 | `stage="body_size_limit"`、`limit` |
| `GatewayLengthRequiredError` | `EXCEPTION_505` | `GatewayError` | 411 | 分块传输的请求体（请求带 `Transfer-Encoding` 头——不论是否同时声明 `Content-Length`；或 `Content-Length` 存在但无法解析为非负整数——解析失败或为负）——长度只能在读取中得知，无法在读取前判定大小，按 RFC 9110 §15.5.12 拒绝 | `stage="body_size_limit"`、`limit` |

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
- [ ] 构造器参数设计 — `context` 键固定为上表取值（429 的 `reset_at` 是中间件换算 `X-RateLimit-Reset` 的唯一来源——`retry_after` 是到下一个令牌的秒数，不能代替桶回满时刻）；网关异常不携带令牌、凭证或完整请求头
- [ ] 消息安全性审查 — 默认消息面向调用方（"Too many requests"、"Malformed request"、"Request blocked by security policy"、"Request body too large"、"Length required"）；注入检出的命中规则与证据片段只进日志（异常属性 `rule` / `evidence`，证据片段经 URL 敏感参数脱敏并转义），不进响应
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
- [ ] 不新增 path/operation（遵守 7-2 的约束性声明「7-3 Gateway 不扩契约」，`stories/7-2-rest-api-interface.md:260`）；新增 `components.responses`：`RateLimited`（429）、`PayloadTooLarge`（413）、`LengthRequired`（411）、`GatewayForbidden`（403，注入拦截）、`GatewayBadRequest`（400，路径不规范或请求体量超限），响应体均引用**新增的** `components.schemas.DomainErrorResponse`。该 schema 对应领域异常经共享构造渲染的错误体（`exception_handlers.py:443-446`、`base_exceptions.py:73`、`:90-105`）：`required: [error, request_id]`；`error` 恒含 `code`、`message`、`context` 三键——`context` 恒为对象，无上下文时为 `{}`（`__init__` 把缺省归一为空字典，`base_exceptions.py:73`；`to_dict()` 总是输出该键），类型写 `object`；`error` 可带 `cause`（嵌套的领域异常是同形对象，其它异常是 `{type, message}`——以递归的 `oneOf` 声明或保持 `additionalProperties` 开放）；统一处理器与网关的 500 兜底形态（`error` 都只有 `code`、`message`，前者还没有 `request_id`——`exception_handlers.py:538-547`）不在该 schema 的覆盖面内，不挂到 500 响应上。契约测试的样本须含无 `context` 的 `AuthenticationError`（渲染为 `"context": {}`）与带 `cause` 的异常——后者保证 schema 不把可选的 `cause` 写窄。既有的 `ErrorResponse`（`openapi.yaml:2752-2759`，`required: [detail]`）保持不动：它被约 30 处既有操作引用，并被 `tests/contracts/test_api_contract_rbac.py:110-113` 硬锁——它与运行时错误体之间的存量漂移归契约治理专项（OD-5）。`info.description` 增「网关统一入口」说明段（四项能力、透传面、请求体三层上限与分块拒绝、429 与 `Retry-After`、`X-RateLimit-*` 的含义）
- [ ] 不逐操作挂 429/413/411 响应引用——60 个受保护操作逐一改写收益低且扰动既有对账用例，登记 OD-5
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
| 未携带令牌请求受保护端点被网关拒绝 | Happy Path | AC-1 | 401 + `EXCEPTION_205` + `WWW-Authenticate`/`X-Error-Code`/`X-Request-ID`（请求不自带 `X-Request-ID`——外层中间件会原样回显入站头；断言响应头存在且等于错误体的 `request_id`） |
| 未知路径未认证被拒而已认证交由应用处理 | Edge | AC-1 | `/api/v1/not-exist`：无令牌 401；有令牌 404（应用的 404 语义保留） |
| 登录刷新登出与存活探测经网关透传 | Happy Path | AC-1 | 透传面逐个可达：登录 200、刷新 200（刷新所用 refresh token 取自同场景的登录响应）、登出 204、健康 200 |
| 登录换取令牌经网关访问受保护端点 | Happy Path | AC-2 | `GET /api/v1/auth/me` 200 且返回当前用户 |
| 伪造与过期令牌被网关拒绝 | Edge | AC-2 | 以另一密钥签发的令牌、过期令牌各一次 → 401（只翻改字符的样本会先被规范编码校验拦下，测不到验签） |
| 登出后令牌经网关同样失效 | Edge | AC-2 | 登出 → 同一令牌 401（应用侧吊销经认证服务生效） |
| 透传端点携带无效令牌仍交由应用处理 | Edge | AC-2 | 登录端点带伪造 Bearer → 仍 200 |
| 普通用户访问管理面被网关拒绝 | Happy Path | AC-3 | 5 个审计操作 + 5 个角色写操作 → 403 + `EXCEPTION_204` + `context.stage == "role_routing"`（应用侧的 admin 门同样给 403 + 204 但不带 `stage`——只有带 `stage` 才证明是网关出口）；10 个请求都在网关被拒、无副作用（以本场景身份过滤的计数前后不变——本场景唯一角色名前缀的 `roles` 行数、以本场景用户过滤的审计行数；不做全表计数，见「测试隔离约束」；「不触达应用」由 Task 7 循环 C 单测承载） |
| 管理员用户访问管理面被放行 | Happy Path | AC-3 | 审计读端点与角色读端点 2xx |
| 超出配额的请求被限流并返回重试信息 | Happy Path | AC-4 | 用户层容量 5、每分钟补充 1 个令牌：8 次请求，5 次 2xx、3 次 429；放行响应的 `X-RateLimit-Remaining` 依次为 4、3、2、1、0；429 带 `Retry-After` 与 `X-RateLimit-*`——`Retry-After` 逐响应等于 `context.retry_after`、取值在 1~60 之间（它随拒绝时刻漂移，不断言单一值） |
| 并发百次请求恰放行配额数 | Edge | AC-4 | 用户层容量 20、每分钟补充 1 个令牌：`asyncio.gather` 100 路并发，恰 20 个 2xx、80 个 429；`Retry-After` 逐响应等于 `context.retry_after` |
| 更换客户端可控头不能绕过限流 | Edge | AC-4 | 用户层容量 5、每分钟补充 1 个令牌：同一用户的每次请求换一个客户端并轮换 `X-Tenant-ID`、`User-Agent` 与对端地址（每请求新建 `ASGITransport(client=…)`）→ 8 次请求仍为 5 次 2xx、3 次 429（PT-15） |
| 登录端点按更严配额限流 | Edge | AC-4 | 认证端点层容量 3、每分钟补充 1 个令牌：以无效刷新令牌请求刷新端点 4 次，前三次到达应用（应用的 401 + `EXCEPTION_205`），第四次是网关的 429 + `EXCEPTION_501`。登录与刷新使用不同的对端地址（场景 setup 的真实登录本身消耗一个认证层令牌）——刷新请求经 `ASGITransport(client=…)` 以唯一地址发出 |
| 存活探测不受限流影响 | Edge | AC-4 | IP 层容量 3、每分钟补充 1 个令牌：以内网段地址（指标端点才放行）连发 4 次受保护请求（第 4 次 429），再以同一地址请求健康与指标端点各 200，且两者都不带 `X-RateLimit-*` |
| 注入特征请求被网关拦截 | Happy Path | AC-5 | SQL 注入、XSS、查询串中的路径穿越、`$(...)` 命令替换各一 → 403 + `EXCEPTION_503`（穿越样本放在查询串——路径段里的穿越先被路径规范性判 400） |
| 合法业务请求不被注入检测误拦 | Happy Path | AC-5 | 含中文、Markdown 符号（含反引号）、UUID 的查询串与路径正常到达应用 |
| 不规范路径被网关拒绝 | Edge | AC-5 | 编码点段、空字节、超长路径 → 400 + `EXCEPTION_502` + `context.stage == "path_validation"`；请求行体量超限（9001 字节的路径）与请求头体量超限（自定义头加到 96 个，连同 httpx 自带的 5 个恰为 101）→ 400 + `EXCEPTION_502` + `context.stage == "request_size"`（适配器层判定，先于一切阶段——在同一场景内取样，400 的两个 `stage` 都有端到端证据） |
| 超过上限的请求体被网关拒绝 | Edge | AC-5 | 标准路由 3 MiB 请求体 → 413 + `EXCEPTION_504`（「下游未被调用」由 Task 7 循环 C 单测承载） |
| 以分块方式发送的请求体被网关拒绝 | Edge | AC-5 | 带 `Transfer-Encoding` 的请求（并另构造一条同时带 `Content-Length` 的）→ 411 + `EXCEPTION_505`（「下游未被调用」由 Task 7 循环 C 单测承载——验收禁替身，全量装配下不可观测） |
| 可信代理解析决定客户端身份 | Edge | AC-6 | IP 层容量 2、每分钟补充 1 个令牌：回环对端 + `X-Forwarded-For: A` 连发 3 次（第 3 次 429），换 `X-Forwarded-For: B` 再发 2 次（均 2xx）——两地址分属两桶；不可信对端（直设来源地址）带转发头连发 → 落在对端地址的桶（第 3 次 429） |
| 响应携带安全头与请求标识 | Happy Path | AC-6 | 放行响应与各拒绝响应的安全头逐项断言；请求不自带 `X-Request-ID`，断言响应头等于错误体的 `request_id` |
| 指标端点仅限内网来源 | Edge | AC-6 | 内网来源 200；基准测试保留段来源 403 |
| 文档端点随开关启停 | Edge | AC-6 | 开启时 `/openapi.json` 200；关闭时三条文档路径未认证即 404，`/docs/oauth2-redirect` 未认证 401、已认证 404 |
| 限流存储不可达时除存活探测与指标端点外一律拒绝 | Edge | AC-7 | Redis 指向本机未监听端口后重建应用：受保护路径 503 + `EXCEPTION_303`，健康检查 200，指标端点 200（来源取内网段地址；端口取 `socket.bind(("127.0.0.1", 0))` 得到的空闲端口——「恢复后自动放行」由集成用例承载） |
| 百并发已认证请求全部成功 | Happy Path | AC-8 | 用户层配额不低于 100：100 路并发全部 200 |
| 访问令牌携带签发者与受众且被校验 | Happy Path | AC-10 | 真实登录后读取访问令牌的 claims 与头（`jose.jwt.get_unverified_claims` / `get_unverified_header`——带 `aud` 的令牌不能经不带 `audience` 的 `jwt.decode` 读取）：`iss`、`aud`、`typ=at+jwt` 逐一断言；以另一受众签发的令牌访问受保护端点 → 401（「另一受众签发」以真实 `JWTService` 直构——`AuthConfig` 的 `jwt_audience` 字段到 Task 8 才存在，构造写在步骤函数内，Task 0 的红因是该字段缺失） |
| 认证配置不完整时应用拒绝启动 | Edge | AC-10 | 以 `monkeypatch.delenv` 清空 `JWT_SECRET_KEY` 并清 resolver 缓存后 `create_app()` 抛 `ConfigurationError`（`EXCEPTION_101`）；还原并清缓存后正常（「再次清缓存」在夹具 teardown、环境变量自动还原之后执行——结构性保证：清缓存的夹具请求 `monkeypatch` 并在其 teardown 开头显式 `monkeypatch.undo()`，依赖关系使 `monkeypatch` 更晚拆除，清缓存必然发生在环境变量还原之后） |
| 源码完成清单逐项确认 | 收尾 | 全部 | 新增（Task 12） |
| 测试完成清单逐项确认 | 收尾 | 全部 | 新增（Task 12） |

**验收测试编写规范（R6：形式严格对齐 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 与 `.py`）**
- feature 文件：首行 `# language: zh-CN`；`功能:` + 三行「作为 / 我想要 / 以便」；`背景:`；按 AC 分节，用 `# ====` 横幅注释加 `# AC-n: 标题`；场景标题为中文短句，不带 AC 前缀；步骤文本为纯中文业务语言，无引号字面量、无参数化
- 步骤绑定：只用 `@scenario("test_acceptance_api_gateway.feature", "场景名")` 显式绑定（与模板一致），禁用 `scenarios()`——同文件两者并存会使每个场景被收集并执行两遍；加一条对账用例「feature 场景数 == `@scenario` 绑定数」（模板自身 feature 写了 30 个场景而 `.py` 只绑定 17 个——只取其形，不取其瑕；该对账形态在仓内无先例，属本 Story 新增）。不使用 pytest marker（`AC-10`~`AC-12` 未在 `pyproject.toml` 注册，`--strict-markers` 下使用即报错）
- 步骤实现：所有步骤写真实断言，禁止 `pass` 占位、禁止只把条件字符串写进上下文；状态码写成独立步骤（如 `@then("响应状态码为 429")`），错误体断言 `error` 下的 `code`/`message`/`context` 三字段与 `request_id`
- 事件循环与清理：沿用 7-2 REST 验收的纪律——文件级共享事件循环（`tests/acceptance/test_acceptance_rest_api.py:60-68`）、setup/teardown 双清 resolver 缓存（`:71-89`）、`context` 夹具与「清理登记先于断言」的逆序清理链（`:92-138`）。这些是模块私有函数，照写最小必要子集，不改 7-2 既有文件
- 并发与分组：文件级 `pytestmark = pytest.mark.xdist_group("blm-planning-perf")`（与 7-2 REST 验收同组——该文件 `:50` 的组串行纪律及其 `:45-49` 的入组原因同样适用于本文件：每场景全量重建 `create_app()` 并真实登录）；需要 Redis 的场景挂 `redis` marker（「限流存储不可达」「认证配置不完整」两个场景除外）；Redis 不可达的动态跳过先例见 `tests/acceptance/test_acceptance_pdf_report.py:498`
- 缓存与连接池：setup/teardown 双清 resolver 缓存之前，先在共享事件循环上对 `redis_connection_manager` 单例 `await close()`——被 `clear_singleton()` 驱逐的连接池不会随驱逐显式关闭——只靠垃圾回收兜底，每次发一条 `ResourceWarning: unclosed Connection`（实测套接字不累积，但告警随场景数增长）（PG 引擎的 `dispose` 照 7-2 先例）
- 调用计数类断言的载体：验收文件不使用任何间谍——「下游未被调用」「认证恰一次」「会话工厂未被调用」一类断言全部由单测与集成承载（见「测试隔离约束」）
- HTTP 调用：`httpx.AsyncClient` + `ASGITransport`（`:435-457` 的 `_http` 先例，增加可选的 `client` 参数），不使用 `TestClient`
- 真实服务：应用经 `create_app()` 全量装配（`:460` 的 `_real_app` 先例）；令牌经真实登录取得（直建用户行 → `POST /api/v1/auth/login`）；Redis、PG 不可达时 `pytest.skip()` 动态跳过；全程不使用替身
- 身份隔离（两段地址，按场景随机取址）：不可信或非内网的样本取基准测试保留段 `198.18.0.0/15`（17 位地址空间），需要「内网来源」的样本（指标端点放行、存活探测场景）取 `10.255.0.0/16`——前者访问指标端点得 403，用错段落场景不可构造。只有配额敏感的场景需要唯一地址；其余场景直接用回环对端、不带转发头（走静默回退，不产生告警日志）。不可信分支经 `ASGITransport(client=("<地址>", 0))` 直设对端，可信代理分支用回环对端并在 `X-Forwarded-For` 里带该地址；不用确定性分配的 `203.0.113.0/24`（cr.yaml 双进程锁步时同一场景在两个进程共用同一地址与 Redis 键）。场景 setup 先按精确键名删除本场景的限流键，收尾再删；禁止模式删除
- 配额隔离：紧配额场景以 `monkeypatch.setenv` 同时钉该层（档）的容量与「每分钟 1 个令牌」的补充速率（其余各层取测试宽松值），重建应用前清 resolver 缓存，使网关服务单例按新配置重建
- 测试用户：普通用户建真实用户行并真实登录；admin 用户取「真实用户行 + 真实 `JWTService` 签发的 `roles=["admin"]` 令牌」——共享库无预置 admin 角色行而角色名全库唯一，并行用例各自建、删同名角色会互相干扰（`tests/integration/test_integration_rest_api.py:307-320` 的 `_admin_headers` 先例）；校验链（验签/过期/黑名单/角色路由）全为真实路径。Story 91-3 落地后角色取自会话快照，届时由其回归面承接本文件

**BDD 步骤实现约束：**
- 步骤函数用文件级共享事件循环的 `run_until_complete()` 运行 async 测试
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- **Edge Cases 必须包含异常路径** — 每个资源端点的 Gherkin 场景至少覆盖：资源不存在（404）、权限不足（403）、资源冲突（409），响应体验证 `error.code` + `error.message` + `request_id`。本 Story 不新增资源端点：404 语义由「未知路径已认证交由应用」与「文档端点随开关启停」场景覆盖，403 由角色路由、注入拦截与指标来源网络场景覆盖；网关的 12 类出口（按「状态码 + `context.stage`」计：放行一类，拒绝十一类——400 两个 `stage`（适配器层的 `request_size` 与服务层的 `path_validation`，两者都在「不规范路径被网关拒绝」场景内取样）、401、403 三个 `stage`（角色路由、注入拦截、指标来源网络）、404、411、413、429、503 各一个）各有端到端场景

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕
- [ ] Gherkin 验收测试已编写，运行确认失败（红阶段验证——新场景因行为未实现而红；不得因 ImportError 连坐）
- [ ] 规范文档通过人工评审或自动化校验
- [x] **链路接线断言清单**已定义（Epic 4 回顾行动项 7.1-1）——逐项列出并在 Task 11 以测试锁定：

| 组件 | 接线断言 |
|------|----------|
| `rate_limiter`、`injection_detector` | 组合根 `register_port` 注册；`resolve()` 返回实现类实例，限流器持有 SINGLETON `redis_adapter` |
| `api_security_service` | 注册块（`composition_root.py:791-800`）版本 v2.0.0、lambda 工厂注入两个基础端口与 `GatewayConfig`；`resolve()` 成功——幽灵端口清零 |
| 网关中间件 | `api_app.py` 在 `:66` 与 `:67` 之间挂载；`app.user_middleware` 层序 ExceptionContext → ApiGateway → Session；接线函数返回时不触发 resolve（`create_app()` 在 bootstrap 之前可调用——`tests/unit/interfaces/api/test_app_lifespan.py:163-174` 以封闭字典替换 `resolve`，是惰性的现成哨兵） |
| 认证结果复用 | `auth.py` 的 `get_current_user` 复用分支（`auth.py:194-195` 之后）；`authenticate` 以该闭包显式传参构造；Bearer 提取复用 `get_authorization_scheme_param`；`test_auth_dependency.py` 既有用例零改动 |
| 文档开关 | `create_app()` 在 `GATEWAY_DOCS_ENABLED=false` 时不注册四条文档路由（`openapi_url=None`），开启时注册且 `/docs/oauth2-redirect` 落入缺省规则 |
| 错误响应构造 | `build_domain_error_response` 被 `ExceptionHandlers._handle_exception` 与网关中间件共同使用（处理器自身的 `_record` 随之迁入共享函数，不双计；网关中间件对拒绝出口以关键字实参传入 `metrics`——`get_metrics()` 的返回值，未提供时为 None；500 兜底形态自构响应、直接经 `get_metrics()` 计数） |
| 拒绝指标 | 网关拒绝经 `exception_metrics.record_exception` 计数（以 `Mock(spec=ExceptionMetricsPort)` 做行为断言——该方法是同步方法） |
| 测试环境缺省 | pytest 进程内八个限流环境变量取宽松值（回归锁直接断言 `os.environ` 的取值），`GatewayConfig.from_env()` 的各档配额随之为宽松值（从属断言）；`REDIS_MAX_CONNECTIONS` 强制为 256 |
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
- ❌ 跳过红阶段验证（未确认测试失败就直接写实现）——红格里标注「特征化锁定，红阶段即绿」的用例外：它们锁定现状、防止后续改动破坏既有契约
- ❌ 跳过变异实证（新断言未经突变验证即视为不可信——Epic 4 教训：8/13 Story 存在恒真断言）

---

### 测试分类与归属

> **明确区分 TDD 单元测试 与 SDD 架构验证测试，避免混淆。**

| 测试类型 | 归属 | 验证内容 | 测试文件 | 对应 Task |
|---------|------|----------|----------|-----------|
| **TDD 单元测试** | 网关异常族 | 构造/默认消息/`context`/`to_dict()`；HTTP 映射（含 411）；`Retry-After` 通用规则；共享错误响应构造对既有异常逐字段零变化 | `tests/unit/domain/exceptions/test_gateway_exceptions.py`、`tests/unit/interfaces/api/test_exception_handlers.py` | Task 1 |
| **TDD 单元测试** | 值对象与路由策略 | `GatewayRequest`/`TokenBucketPolicy` 校验；既有两个结果值对象；规则优先级、解码路径匹配、段边界、缺省规则、构造期校验 | `tests/unit/domain/value_objects/test_gateway_request.py`、`test_token_bucket_policy.py`、`test_api_security_result.py`、`tests/unit/domain/services/test_gateway_route_policy.py` | Task 2 |
| **TDD 契约测试** | 端口契约变更判定 | 冻结的 v1 夹具经 `ContractGate` 判定为不兼容；v2 方法集；注册表版本 | `tests/contracts/test_port_contract_api_gateway.py` | Task 2 |
| **TDD 单元测试** | 配置 | 16 个环境变量的解析、缺省值与非法取值（含前缀长度过短的可信网段拒绝、列表项剥离空白）；pytest 进程宽松缺省回归锁（含 `REDIS_MAX_CONNECTIONS` 强制覆盖为 256 的回归锁）；入库 `.env` 不含限流键的守护 | `tests/unit/infrastructure/config/test_gateway_config.py` | Task 3 |
| **TDD 单元测试** | 令牌桶限流器 | 令牌桶语义（容量、补充、拒绝时的 `retry_after` 与 `reset_at`）、跨请求状态读回、浮点边界、存储精度、时钟注入与回拨钳制、键原样透传与过期时间、按调用方容量封顶、存储异常上抛；Lua 经 fakeredis（`lupa` 已在依赖中；`decode_responses=True` 与生产一致）执行——脚本的行为分支以用例枚举覆盖（脚本是字符串常量，coverage 测不到） | `tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py` | Task 4 |
| **TDD 单元测试** | 注入检测器 | 良性语料零误报、恶意语料必检、证据窗口（命中起点为锚、命中不超过上限时完整入窗、凭据类参数段吸附）、线性性行为锁 | `tests/unit/infrastructure/security/test_injection_detector.py` | Task 5 |
| **TDD 单元测试** | 网关服务 | 八阶段顺序与各阶段拒绝（含 413/411）、健康与指标端点豁免、透传只免认证、匹配输入取解码路径、`authenticate` 恰一次、领域异常透传、存储不可达转 503、分层键、角色路由（基础端口以 `AsyncMock(spec=...)` 替身） | `tests/unit/infrastructure/security/test_api_security_service.py` | Task 6 |
| **TDD 单元测试** | 认证上下文与认证依赖 | 发布/复用/令牌一致性/还原；复用分支 | `tests/unit/interfaces/api/test_auth_context.py`、`test_auth_dependency.py` | Task 7 |
| **TDD 单元测试** | 网关中间件 | Bearer 提取（复用路由级实现）、可信代理解析、检视目标构造、体量上限、12 类出口的响应与头、拒绝指标计数与拒绝日志字段、429 的限流头换算、`call_next` 异常边界、CSP 豁免、HSTS 开关、非领域异常的 500 形态、不读取请求体（载体：解析函数直测 + `httpx.AsyncClient(transport=ASGITransport(app, client=…))`） | `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` | Task 7 |
| **TDD 单元测试** | 上传端点字段上限 | `POST /api/v1/documents` 与 `POST /api/v1/documents/batch` 的 `metadata` 长度边界（65536 通过；65537 → 400 + `EXCEPTION_201`、处理器未被调用） | `tests/unit/interfaces/api/test_document_upload_routes.py`（扩展） | Task 7 |
| **TDD 验收测试** | Gherkin 场景 | 业务价值验收 | `test_acceptance_api_gateway.feature` | Task 0 |
| **TDD 验收测试** | BDD 步骤实现 | 步骤函数实现 | `test_acceptance_api_gateway.py` | Task 0 |
| **TDD 验收测试** | 收尾验收场景 | `src` 与测试目录完成清单最终确认 | `test_acceptance_api_gateway.feature` | Task 12 |
| **TDD 验收测试** | 收尾 BDD 步骤实现 | 完成清单断言与步骤函数 | `test_acceptance_api_gateway.py` | Task 12 |
| **TDD 契约测试** | API 契约 / openapi 接口 | yaml 校验、组件级响应、共享构造函数渲染的错误体与响应头（零服务依赖） | `tests/contracts/test_api_contract_api_gateway.py` | Task 0、Task 7 |
| **TDD 契约测试** | 端口契约 / 接口抽象 / registry / resolver / contract gate | 三端口的注册与解析维度（Task 0）；接口维度与门禁判定（Task 2）；实现就位后逐端口转绿 | `tests/contracts/test_port_contract_api_gateway.py` | Task 0、Task 2、Task 4、Task 5、Task 6 |
| **TDD 领域异常测试** | `src/domain/exceptions/` | 构造/属性/`to_dict()` 序列化/cause 链 | `tests/unit/domain/exceptions/test_gateway_exceptions.py` | Task 1 |
| **TDD 领域异常测试** | `src/interfaces/api/exception_handlers.py` | HTTP 映射/状态码/响应结构/响应头 | `tests/unit/interfaces/api/test_exception_handlers.py` | Task 1 |
| **TDD 领域异常测试** | 编码唯一性 | 所有异常类 `code` 无碰撞（自动反射扫描） | `tests/unit/domain/exceptions/test_error_code_uniqueness.py` | Task 1 |
| **TDD 领域异常测试** | 编码子域范围 | 子域范围/继承链一致性/预留保护/注册覆盖 | `tests/unit/domain/exceptions/test_code_ranges.py` | Task 1 |
| **TDD 单元测试** | 认证配置与令牌声明 | 受校验加载函数、组合根接线 fail-fast、两个新配置键、签发 claims 与头、四类令牌被拒、decode 恰一次与算法集 | `tests/unit/infrastructure/config/test_auth_config.py`、`tests/unit/infrastructure/security/test_jwt_service.py` | Task 8 |
| **TDD 单元测试** | 镜像入口脚本与 Dockerfile | 三条启动路径的行为断言、`bash -n`、用户/端口/健康检查/迁移脚本目录的文本断言 | `tests/unit/infrastructure/config/test_app_image_entrypoint.py`、`test_app_image_dockerfile.py` | Task 9 |
| **TDD 单元测试（配置断言）** | k3s 清单口径 | 探针与五处指标路径（同运行时路由表对账）、占位模式环境变量、overlay 无覆盖补丁（保留重复键的节点流解析——`yaml.safe_load` 会丢弃 dev、prod 的第一个 `patches:` 块） | `tests/unit/infrastructure/config/test_k8s_config.py`（扩展） | Task 9 |
| **TDD 单元测试（配置断言）** | Linux 安装包 | compose 环境变量映射、RabbitMQ、迁移服务、Traefik 标签与静态配置、固定网段与可信代理、端口暴露、应用容器健康检查路径、安装与验证脚本的文本断言与行为断言、`bash -n` | `tests/unit/infrastructure/config/test_delivery_linux_installer.py` | Task 10 |
| **实机验收（不在四目录回归内）** | Linux 安装包经 Traefik 可达 | AC-12 的实机验收清单 | 实机留痕记入 Story | Task 10 |
| **SDD 架构验证** | 六边形架构约束 | 分层与禁 import、认证入口单一、幽灵端口清零、路由策略对账、请求体上限跨层对账、中间件层序、两条「零改动」守护、新增模块间 import 无环 | `tests/unit/architecture/test_arch_api_gateway.py` | Task 11 |
| **集成测试** | 令牌桶真实 Redis | 并发原子性（200 路恰 50 放行）、键过期、存储不可达 | `tests/integration/test_integration_api_gateway.py` | Task 4 |
| **集成测试** | 网关真实链 | `create_app()` 全量装配下的 400/401/403/411/413/429/503 端到端；每请求认证恰一次（全链）；拒绝时不创建数据库会话；未携带令牌的 401 下认证服务零调用；分片上传档的全量装配对账；恢复后自动放行；入口链时延与百并发 | `tests/integration/test_integration_api_gateway.py` | Task 7、Task 12 |
| **集成测试** | 中间件接线 | 请求经三层中间件链、层序断言 | `tests/integration/test_session_middleware_wiring.py`（既有文件） | Task 7 |

> epics 名义测试文件 ↔ 实际落位：`tests/unit/interfaces/test_api_gateway.py` → 按组件拆入上表单元测试文件（主要面在 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`）；`tests/integration/test_api_gateway_integration.py` → `tests/integration/test_integration_api_gateway.py`；`tests/e2e/test_api_gateway_e2e.py` → 端到端语义由验收承载（`tests/e2e/` 为预留目录）。文件名一律功能性命名，不含故事编号（登记 OD-2）。
> 随实现删除的用例：`tests/contracts/test_port_contract_equilibrium.py:169-202` 的 `TestAPISecurityServicePort`（其 `REQUIRED_METHODS` 四方法在 v2.0.0 中全部不存在）——Task 2 迁入新契约文件并改为硬断言，不得保留静默返回。
> 三类测试形态在仓内没有先例（`bash -n`、子进程起服务、compose/Dockerfile/shell 脚本静态断言）——Task 9 与 Task 10 的断言清单就是规格，不得以「照先例」带过。

---

### 测试要求与质量门禁

#### 覆盖率要求

根据 epics_v1.0.md CI/CD 质量门禁和 prd.md NFR 测试覆盖计划：

- [ ] **整体覆盖率 ≥80%**（`pytest --cov=src --cov-fail-under=80`）- **P0 阻断门禁**
- [ ] **各层覆盖率达标**——以仓内门禁为准（CI 与 `make test-cov-gates` 调用 `scripts/check_coverage_gates.py`：先生成全量覆盖数据，再 `coverage report --include="src/<层>/*"` 分层判定；不得用 `--cov=src/<层> --cov-fail-under` 形式——`[tool.coverage.run] source=["src"]` 会覆盖 `--cov`，TOTAL 恒为全 `src`，门禁必红）- **P1 阻断门禁**
  - 领域层：≥90%（新增值对象与路由策略模型）
  - 应用层：≥85%（本 Story 零改动）
  - 基础设施层：≥75%
  - 本 Story 的自检目标（不入门禁脚本）：接口层新增与改动文件（`middleware/api_gateway.py`、`auth_context.py`、`auth.py`、`exception_handlers.py`）与安全层改动文件（`src/infrastructure/security/` 新增三个实现文件与 `jwt_service.py` 的签发、校验改动）各 ≥85%——以 `coverage report --include` 逐文件查看，未达标补用例
- [ ] **关键路径覆盖率 100%**（`evaluate` 八阶段的全部拒绝与放行分支、`JWTService.verify_token` 的四类拒绝分支；Lua 脚本的行为分支以用例枚举覆盖——脚本是字符串常量，coverage 测不到）
- [ ] **验收出口覆盖 100%**：网关 12 类出口各有端到端场景（epics「E2E 测试覆盖率≥80%」的落地口径）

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
| **BDD async 配合** | BDD 步骤函数不使用 @pytest.mark.asyncio，用文件级共享事件循环的 run_until_complete() 运行 async（见「验收测试编写规范」的「事件循环与清理」，不用 pytest-asyncio 的 `event_loop` 夹具） | 直接用 @pytest.mark.asyncio 会导致 BDD context 数据丢失 |
| **asyncio.run 使用** | 独立脚本用 asyncio.run()；pytest-xdist 并行测试中 BDD 步骤函数用文件级共享事件循环 | asyncio.run() 创建新循环，并行测试时可能关闭错误循环 |
| **并发测试方法** | 单进程测试用 asyncio.run()；pytest-xdist 并行时 BDD 步骤用文件级共享事件循环；真正并发测试在 async 函数内用 asyncio.gather() | 根据场景正确选择否则失败 |
| **外部客户端** | 第三方 API 必须验证方法存在性 | AttributeError |

**本 Story 专项隔离：**
- Redis 限流键按测试自产身份精确删除（`sisys:gateway_ratelimit:<层级>:<身份>`，身份为场景唯一的客户端地址或测试用户 ID）；场景 setup 与收尾各删一次；不使用模式删除。紧配额场景把补充速率钉为每分钟 1 个令牌后，键的 TTL 可达数分钟（容量 50 时 3001 秒）——中断未清理的脏桶会滞留，随机取址加 setup 预清是双重保险
- 测试进程缺省配额宽松（`tests/environments.py`，`os.environ.setdefault`：各档 `*_REQUESTS_PER_MINUTE` 与 `*_BURST` 均为 `1000000`——与生产缺省值明显不同；全量并行与 cr.yaml 双进程下全部既有请求共用 `127.0.0.1` 一个桶也不触发）；入库的根目录 `.env` 不得写入 `GATEWAY_RATE_LIMIT_*` 键（回归锁断言）；网关专项用例以 `monkeypatch.setenv` 设紧配额，重建应用前清 resolver 缓存
- 客户端地址分两段、都按场景随机取址：不可信或非内网的样本取基准测试保留段 `198.18.0.0/15`（17 位地址空间）；需要「内网来源」的样本（指标端点放行、存活探测场景）取 `10.255.0.0/16`。只有配额敏感的场景需要唯一地址（同段内随机碰撞的概率随之可忽略——不足千分之一：配额敏感场景的地址取自 `198.18.0.0/15`（131072 个地址），两个进程各约 6 个这类场景时两两相撞的概率约 66 ÷ 131072 ≈ 5×10⁻⁴）；不需要唯一身份的场景直接用回环对端、不带转发头（走静默回退，不产生告警日志）。不可信分支经 `ASGITransport(client=("<地址>", 0))` 直设对端，可信代理分支用回环对端并在 `X-Forwarded-For` 里带该地址；不用确定性分配的 `203.0.113.0/24`（cr.yaml 双进程锁步时同一场景在两个进程共用同一地址与 Redis 键）
- 网关专项的集成与验收文件都在 setup/teardown 双清 resolver 的 SINGLETON 与 SCOPED 缓存（全局复位 `reset_test_environment` 只清 SCOPED 桶）——紧配额与断链用例重建过的单例不污染同 worker 的后续用例。**双清前先关 Redis 池**：`clear_singleton()` 驱逐 `redis_connection_manager` 单例时，它持有的连接池不随驱逐显式关闭（redis-py 的析构只关单连接、不关池）——只靠垃圾回收兜底，每场景重建应用都会留下一条未关闭连接的告警；照 7-2 验收先例对 PG 引擎 `dispose` 的同一位置，先在共享事件循环上对该单例 `await close()`（`RedisManager.close()`，`redis_manager.py:79`），再清缓存
- 调用计数类断言的载体：集成层以 `wraps` 包裹**真实实例**（`auth_service.verify_token`、会话工厂）——间谍只观测、透传全部调用、不替换任何行为，真实服务照常执行；这是集成层「Mock 仅例外」纪律下的一处明文例外。验收文件不使用任何间谍，「下游未被调用」一类断言全部由单测（Task 7 循环 C）承载
- 时钟经限流器构造参数注入——令牌补充用例不得依赖真实等待；紧配额场景同时钉「每分钟 1 个令牌」的补充速率；浮点边界用例按 AC-4 钉死取值
- 网关专项集成/验收若自建数据库引擎，须在用例的事件循环上 dispose；不对全局计数或全库聚合做等值断言（cr.yaml 交叉并行回归的教训）
- 时延门禁按 `SISYS_TEST_PARALLELISM` 缩放（先例：`tests/integration/test_integration_traceability_tree.py:42-46`）；线性锁用最小耗时之比断言而非中位数或绝对阈值
- 入口脚本的占位模式行为测试在子进程里起服务：端口经 `SISYS_APP_LISTEN_PORT` 传入空闲回环端口，收尾终止并等待退出；占位服务绑定 `0.0.0.0`（k8s 探针需要），测试期间短暂监听该端口属已知形态；模式取值以子进程环境变量传入，不修改进程级环境
- 镜像、k3s 清单与安装包的静态断言只读仓库文件，不触达 Docker 与集群，也不依赖 `kubectl`（渲染验证是 Task 9 的手工留痕项）
- 组合根接线 fail-fast 的用例以 `monkeypatch.delenv` 清空密钥并在用例内清 resolver 缓存；还原后再次清缓存——避免带病单例污染同 worker 的后续用例。验收场景里的「再次清缓存」放在夹具 teardown（`monkeypatch` 自动撤销**之后**）执行——结构性保证：清缓存的夹具请求 `monkeypatch` 并在其 teardown 开头显式 `monkeypatch.undo()`（依赖关系使 `monkeypatch` 更晚拆除），不放进场景内的清理链——场景内执行时环境变量尚未还原，清掉的缓存会被下一个请求按病态配置重建
- domain 新增文件的 docstring 与注释不得出现 `import src.infrastructure` 字样——`tests/unit/architecture/test_sqlalchemy_architecture.py:38` 对 `src/domain/**/*.py` 做全文子串扫描
- 交付实机验收在独立主机或虚拟机上进行，不得在本开发机或 CI 机器上执行安装脚本（会写入 `/opt/sisys` 与 systemd）——**已被用户裁定第 10 条取代**：安装脚本只写 `/opt/sisys` 与 `/var/log/sisys`、不安装 systemd 单元，实机验收在本开发机执行并留痕（Subtask 10.17）

**禁止行为：**
- ❌ 集成测试手动 `delete`/`truncate`（应用 transaction rollback）
- ❌ autouse fixture 删除全局匹配资源（如 `test_*`）
- ❌ Fixture 假设清理顺序（必须显式声明依赖）
- ❌ asyncio.Lock 使用实例变量
- ❌ scope=module 的 event_loop fixture
- ❌ BDD 步骤函数使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- ❌ pytest-xdist 并行时，BDD 步骤函数内使用 asyncio.run()（应使用文件级共享事件循环）
- ❌ 测试内自证（被测函数在测试类里再实现一遍再断言）；`assert … or True` 形态的恒真断言（`tests/deploy/test_argocd_architecture_compliance.py:41` 的反例不可效仿）

**验证要求：**
- [ ] 并行测试 `pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6` 通过（裸 `pytest tests/` 会挂起）
- [ ] 连续5次运行无随机失败
- [ ] `poetry run ruff check` 通过
- [ ] `poetry run mypy src/` 通过（`[tool.mypy]` 未配置 `files`，裸 `poetry run mypy` 无目标不可执行）

---

## 📊 AC → Task → Subtask 追溯矩阵

> **目的：** 确保每个 AC 都有明确的 Task 和 Subtask 对应，避免遗漏或重复。
> Subtask 0.7（27 个功能与异常场景的 Gherkin 与步骤实现）承载 AC-1 ~ AC-8 与 AC-10 的验收面，下表不逐行重复。

| AC | 验收标准描述 | 关联 Task | 负责 Subtask | 测试文件 |
|----|-------------|-----------|-------------|----------|
| AC-1 | 统一入口默认拒绝（路径/方法路由） | Task 0、Task 2、Task 6、Task 7、Task 11 | 0.1-0.3 规范与路由表；2.5-2.8 缺省路由表；6.1-6.4 策略判定（解码路径匹配）；7.13-7.16 中间件挂载与不触达断言；11.4 透传面对账 | `test_gateway_route_policy.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py`、`test_integration_api_gateway.py`、`test_arch_api_gateway.py` |
| AC-2 | 统一认证（单点、每请求一次校验） | Task 0、Task 6、Task 7、Task 11 | 6.1-6.4 认证阶段；7.1-7.4 认证上下文发布与复用；7.5-7.8 Bearer 提取；7.13-7.16 全链恰一次；11.3 认证入口单一守护 | `test_api_security_service.py`、`test_auth_context.py`、`test_auth_dependency.py`、`test_api_gateway_middleware.py`、`test_integration_api_gateway.py`、`test_arch_api_gateway.py` |
| AC-3 | 角色路由（粗粒度功能级授权） | Task 0、Task 2、Task 6、Task 7、Task 11 | 2.5-2.8 角色规则；6.1-6.4 角色判定；7.9-7.12 角色拒绝的响应渲染；11.4 admin 门对账（含辅助函数的间接调用） | `test_gateway_route_policy.py`、`test_api_security_service.py`、`test_arch_api_gateway.py` |
| AC-4 | 分层令牌桶限流 | Task 0、Task 1、Task 2、Task 3、Task 4、Task 6、Task 7 | 0.6 配置键；2.5-2.8 路由表的限流层级（标准档/分片上传档/认证端点层/豁免）；1.1-1.4 限流异常与 `reset_at`；3.1-3.4 各档配额配置；4.1-4.8 Lua 原子令牌桶、状态读回与浮点边界；6.5-6.8 分层键与 429 上下文；7.9-7.12 限流头 | `test_gateway_exceptions.py`、`test_gateway_config.py`、`test_token_bucket_rate_limiter.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py`、`test_integration_api_gateway.py` |
| AC-5 | 请求校验与注入检测 | Task 0、Task 1、Task 2、Task 3、Task 5、Task 6、Task 7、Task 11 | 0.6 请求体三层上限配置键；1.1-1.4 请求校验异常族（400/411/413）与 HTTP 映射；2.5-2.8 路由表的请求体上限层级；3.1-3.4 上限配置；5.1-5.4 特征检测与线性锁；6.1-6.4 校验阶段（411 先于 413）；7.5-7.8 体量上限、Bearer 提取与检视目标构造；7.17-7.20 上传端点 `metadata` 字段上限；11.5 请求体上限跨层对账 | `test_gateway_exceptions.py`、`test_injection_detector.py`、`test_gateway_config.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py`、`test_document_upload_routes.py`、`test_arch_api_gateway.py` |
| AC-6 | 客户端身份可信与安全响应头 | Task 0、Task 3、Task 6、Task 7 | 3.1-3.4 可信代理与文档开关配置；6.5-6.8 指标来源网络与文档开关判定；7.5-7.8 可信代理解析与 Bearer 提取；7.9-7.12 安全头；7.13-7.16 文档路由随开关注册 | `test_gateway_config.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py` |
| AC-7 | 故障语义 | Task 0、Task 1、Task 6、Task 7 | 1.5-1.8 共享错误响应构造；6.5-6.8 fail-closed；7.9-7.12 503 渲染；7.13-7.16 恢复后放行 | `test_api_security_service.py`、`test_exception_handlers.py`、`test_integration_api_gateway.py` |
| AC-8 | 性能与并发 | Task 0、Task 12 | 12.1 入口链时延、百并发与连接无泄漏 | `test_integration_api_gateway.py` |
| AC-9 | 架构落档、契约与可观测性 | Task 0、Task 1、Task 2、Task 4、Task 5、Task 6、Task 7、Task 11、Task 12 | 0.3-0.5 异常/OpenAPI/ADR-010；0.8 台账登记；1.1-1.8 异常族、设计文档同步与共享构造；2.9-2.12 契约门禁判定；4.8、5.4、6.8 三端口契约维度转绿；7.9-7.12 拒绝日志与指标计数；7.13-7.16 错误体契约；11.1-11.7 守护测试；12.5-12.7 台账核销与留痕复核 | `test_port_contract_api_gateway.py`、`test_api_contract_api_gateway.py`、`test_gateway_exceptions.py`、`test_arch_api_gateway.py` |
| AC-10 | 令牌与密钥加固 | Task 0、Task 8、Task 11 | 0.6 配置键规格；8.1-8.4 签发者与受众配置；8.5-8.8 配置校验 fail-fast；8.9-8.12 签发与校验；11.3 `JWTService` 引用守护 | `test_auth_config.py`、`test_jwt_service.py`、`test_acceptance_api_gateway.py` |
| AC-11 | 镜像入口与 k3s 清单口径 | Task 0、Task 9、Task 11 | 0.9 交付收口规格；9.1-9.4 入口脚本；9.5-9.8 Dockerfile；9.9-9.12 k3s 清单；11.5 接线断言复核 | `test_app_image_entrypoint.py`、`test_app_image_dockerfile.py`、`test_k8s_config.py` |
| AC-12 | Linux 安装包经 Traefik 可达 | Task 0、Task 10、Task 11 | 0.9 交付收口规格；10.1-10.4 运行契约；10.5-10.8 Traefik、客户端地址与端口暴露；10.9-10.12 安装与验证脚本；10.13-10.16 数据库迁移；10.17 实机验收；11.5 接线断言复核 | `test_delivery_linux_installer.py`、实机留痕 |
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

- [x] Subtask 0.1: 定义值对象、路由策略模型、缺省路由表与配置字段（见「数据模型」）
- [x] Subtask 0.2: 新建 `tests/contracts/test_port_contract_api_gateway.py` 与 `tests/contracts/test_api_contract_api_gateway.py`，先落注册表维度（红——失败原因为端口未注册、版本仍为 v1.0.0、实现缺失；接口维度与门禁判定的断言随 Task 2 循环 C 补入；测试文件顶部不导入尚不存在的模块，避免收集期 ImportError 连坐）
- [x] Subtask 0.3: 定义网关异常族与 HTTP 映射（见「领域异常契约」）；异常类在 Task 1 实现
- [x] Subtask 0.4: 创建/更新 `docs/api/openapi.yaml`（新增 `DomainErrorResponse` schema 与五个组件级响应，既有 `ErrorResponse` 不动——见「API 契约」）；API 契约测试的 yaml 维度转绿
- [x] Subtask 0.5: 修订 `docs/architecture/architecture.md` ADR-010（L545-553）并同步 §20「架构决策记录 ADR」的 ADR-010 条目（L3664-3669）。落档内容：①进程内网关与边缘反向代理的职责分层；②签发/验签分层（与 Story 91-3 Subtask 0.5 协同：后落地者在前者文本之上追加，不覆盖）；③密钥形态（DC-10）；④`GATEWAY_*` 配置字段与缺省值（含「可信代理缺省只含回环」）；⑤性能口径（入口链开销 P95<50ms，MVP）；⑥交付分层——镜像入口默认启动 REST、k3s 以显式占位模式过渡及其移除触发条件、Linux 安装包经 Traefik 暴露（默认自签证书）。同一文档内两处过期条目一并勘正：规划的四中间件文件（L2143-2148）由单条 `api_gateway.py` 承载、`error_middleware` 的职责已由统一异常处理器承担；`SessionMiddleware` 实际位于 `src/interfaces/api/middleware/session.py`（L2056-2058 条目的文件名已过期，一并勘正）。同步 `docs/architecture/interface-design.md` §8.3（L1505-1512）：「按用户/角色限流」的落地口径是 IP、认证端点、用户三层，不设角色维度（偏离登记 OD-19）
- [x] Subtask 0.6: `.env.example` 补「API 网关」配置段（16 个 `GATEWAY_*` 键）与认证段的 `JWT_ISSUER`、`JWT_AUDIENCE`
- [x] Subtask 0.7: 编写 Gherkin 验收测试的 27 个功能与异常场景及 BDD 步骤实现（见场景表；2 个收尾场景留至 Task 12）；运行验收测试，确认失败（🔴 红阶段验证）
- [x] Subtask 0.8: 前置留项核对与台账落档（`deferred-work.md`）：①`7-2-DF3`（L461）就地勘正——`equilibrium_security` 路由不消费 `APISecurityServicePort`，本 Story 只解除 `api_security_service` 一个幽灵端口（OD-12）；②`7-2-OD-8`（L467）归宿改判（OD-3）；③`7-2-DF15`（L479）的「`/docs` 无认证暴露」与 Story 7-2 `:721` 的「CORS 零配置」两项的处置注记；④交付收口的范围边界登记（OD-6、OD-13、OD-17）；⑤Story 7-2 `:84`「refresh/logout 弱形态收口归 7-3」的归宿改判注记（OD-8）；⑥「7-3 立项前置清单」（L515）逐条标注落档位置；⑦全部带 V1 归宿的偏离（OD-1、OD-3、OD-4、OD-5、OD-6、OD-7、OD-9、OD-10、OD-11、OD-13、OD-14、OD-16、OD-18、OD-19、OD-20、OD-21）按 gap 四要素登记
- [x] Subtask 0.9: 定义交付收口规格（见 Dev Notes「设计要点」的交付分层条目与「Linux 安装包运行契约」「安装包网络与端口形态」两节）：镜像入口的三条启动路径与运行时变量；Linux 安装包运行契约映射表、固定网段与可信代理、一次性迁移服务、端口暴露边界；Traefik 配置集（路由、TLS、`ping`、Dashboard）；k3s 清单改动清单与占位模式的移除触发条件

**完成标准/Definition of Done:**
- [x] 规范项全部定义完毕
- [x] 验收测试运行失败（预期行为，红阶段确认）
- [x] 三个端口的契约测试已编写并处于红（失败原因为端口未注册、版本未递增或实现缺失——不是 ImportError）；`src/` 零改动

---

### Task 1: 网关异常族与共享错误响应构造 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-5、AC-7、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：网关异常族

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/exceptions/test_gateway_exceptions.py`（六类的 code、默认消息、自定义消息、`context`、`to_dict()` 结构；`GatewayRateLimitedError` 的 `context` 含 `tier`、`limit`、`retry_after`、`reset_at`——新模块在红阶段尚不存在，import 写在用例内，让红落在用例上而不是收集期 ImportError 连坐）；`test_code_ranges.py` 补 `("gateway", "business")` 并断言六类落在 500–509；`test_exception_handlers.py` 的 `expected_types` 补六类并断言 429/400/403/413/411 映射（顶部 import 与集合项随绿阶段的实现一并加入） |
| 🟢 绿 | 新增 `src/domain/exceptions/gateway_exceptions.py`；`_code_ranges.py` 两处登记；包级导出；`EXCEPTION_HTTP_MAP` 六条；同步 `docs/architecture/sisys-uni-exception-design.md`（§3.3.2 的两处、§3.7 错误码注册表、§3.12 A1 的模块清单） |
| 🟡 变异 | 把 `GatewayRateLimitedError` 的映射改回随父类的 400 → 429 用例必红；把 `GatewayLengthRequiredError` 映射成 413 → 411 用例必红；从 `_CLASS_TO_SUBDOMAIN` 删去一类 → 子域范围用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy`；三条红线自查零输出 |
| 🧭 审查修订 R1 | `GatewayInjectionDetectedError` 增关键字参数 `rule` 与 `evidence`——只作为异常属性供拒绝日志读取，不进 `context`、`to_dict()` 不输出（响应体不含证据）。红：`test_injection_detected_rule_and_evidence_only_on_attributes`（属性保留、缺省空串、`to_dict()` 无这两个键）；变异：把二者并入 `context` → 「`context` 键固定为契约取值」用例必红 |

- [x] Subtask 1.1: 🔴 红 — 编写网关异常族失败测试
- [x] Subtask 1.2: 🟢 绿 — 实现异常模块与四处登记
- [x] Subtask 1.3: 🟡 变异 — 映射与登记的突变实证
- [x] Subtask 1.4: 🔄 重构 — 导出归类收口

#### TDD 循环 B：共享错误响应构造

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_exception_handlers.py`：直接调用 `build_domain_error_response`（共享函数在红阶段尚不存在——import 写在用例内、绿阶段再提到顶部，否则同文件既有用例在收集期 `ImportError` 连坐）——统一错误体结构、`X-Error-Code`、401 的 `WWW-Authenticate`、`context.retry_after` 为正整数且状态码为 429 时追加 `Retry-After`、`metrics.record_exception` 的调用；以 `Mock(spec=ExceptionMetricsPort)` 打桩，并以透传真实实现的 `wraps` 包住共享函数，断言 `_handle_exception` 经它构造响应、且每个异常只计数一次；既有用例（响应逐字段断言）全部保持绿 |
| 🟢 绿 | 从 `_handle_exception` 的通用段（`exception_handlers.py:422-460`）抽出模块级函数 `build_domain_error_response(exc, request_id, *, metrics=None)`；处理器改为调用它，并删除自身位于 `:448` 的 `self._record(exc)`——计数随构造迁入共享函数，不删即双计；HTTP 423 Locked 分支（`:404-420`，含其 `:408` 的计数）不在抽取范围 |
| 🟡 变异 | 删除 `Retry-After` 通用规则 → 头断言必红；让处理器绕过共享函数自行构造 → 「处理器与网关共用构造」的调用断言必红；恢复处理器内的 `_record` → 「每个异常只计数一次」断言必红 → 还原。Round 3（代码审查）：共享脱敏正则（`base_exceptions.py`）的锚点由 `[?&]` 改为 `(?:^|[?&])`、参数名集合按凭据类名称扩充并分隔符放宽为 `[-_.]?`——`to_dict()` 对 URL 的脱敏自此覆盖行首形态与 `access_token` / 预签名凭据等参数（原先只认 `?` / `&` 之后的五个名字）；名称集合以 `is_sensitive_query_param_name` 暴露为唯一事实源；红：`TestSensitiveQueryParamRedaction`（34 个凭据类名称 × 行首与分隔符两形态、17 个非凭据名称不误伤、URL 形态不变、16 KiB 分隔符洪泛线性）；变异——锚点改回、名称集合收窄 → 必红 |
| 🔄 重构 | HTTP 423 Locked 分支保持原样；运行 `ruff` + `mypy` |

- [x] Subtask 1.5: 🔴 红 — 编写共享错误响应构造失败测试
- [x] Subtask 1.6: 🟢 绿 — 抽取 `build_domain_error_response`
- [x] Subtask 1.7: 🟡 变异 — `Retry-After`、共用构造与单次计数的突变实证
- [x] Subtask 1.8: 🔄 重构 — 处理器收口

**完成标准/Definition of Done:**
- [x] 六个异常类实现完成并经四处登记；共享错误响应构造抽取完成，处理器与网关共用且不双计
- [x] 所有 TDD 循环测试通过
- [x] 覆盖率 ≥90%（`gateway_exceptions.py`）与 ≥85%（`exception_handlers.py`）

---

### Task 2: 领域模型、路由策略表与端口声明层 — 含完整 TDD 循环

**关联 AC:** AC-1、AC-3、AC-4、AC-5、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> **顺序约束：** 循环 C（端口声明层）必须在循环 A（值对象）之后——v2 端口的方法签名引用 `GatewayRequest`、`GatewayDecision`、`TokenBucketPolicy`。`AuthValidationResult` 的移除放在循环 C：循环 A 与循环 C 之间 `src/domain/ports/api_security_service.py:22` 仍在导入它，提前移除会让全仓 `ImportError`。

#### TDD 循环 A：值对象

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_gateway_request.py`（合法构造；非法 IP 抛 `EntityValidationError`；不可变；可选字段的缺省值 `content_length=None`、`chunked=False`、`token=None`、`inspection_targets=()`；异常方法名不触发值对象校验）、`test_token_bucket_policy.py`（补充速率或容量非正即抛）、`test_api_security_result.py`（`RateLimitResult`、`InjectionDetectionResult` 的字段与缺省值——既有类的特征化锁定，红阶段即绿） |
| 🟢 绿 | 实现 `GatewayRequest`、`TokenBucketPolicy`、`GatewayDecision` 并补包级导出 |
| 🟡 变异 | 去掉 `client_ip` 校验 → 非法 IP 用例必红；把容量校验放宽为「非负」→ 容量为 0 的用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | ①`InjectionDetectionResult` 增 `rule` 字段（特征级标识，缺省空串），`original_input` 的口径改为「以命中起点为锚的证据片段」；②`gateway_request.py` 拆出两个归一函数——`normalize_client_address`（只做 IPv4 映射归一，供可信代理判定、指标限源与拒绝日志使用）与在其之上折叠 /64 的 `normalize_client_ip`（只在拼限流键时调用）。红：`test_api_security_result.py` 的 `rule` 缺省与传值断言、`test_gateway_request.py::TestClientAddressNormalization`（地址形态不折叠、限流键形态折叠、不可解析输入由标准库解析器拒绝）；变异：让 `normalize_client_address` 也折叠 /64 → 「IPv6 地址保留完整形态」用例必红。Round 2：`normalize_client_address` 的失败契约改为 `EntityValidationError … from error`（`__cause__` 保留标准库解析器的 `ValueError`——裸 `ValueError` 不逃逸出领域层，先例 `strategic_report.py:86-94`），`GatewayRequest.__post_init__` 改为调用它只做校验、丢弃返回值；红：`TestClientAddressNormalization` 的不可解析输入用例对两个函数都断言领域异常与异常链；变异：`__post_init__` 改为回写归一结果 → 「`::ffff:192.0.2.128` 原样保留」用例必红 |

- [x] Subtask 2.1: 🔴 红 — 编写值对象失败测试
- [x] Subtask 2.2: 🟢 绿 — 实现三个值对象
- [x] Subtask 2.3: 🟡 变异 — 校验分支的突变实证
- [x] Subtask 2.4: 🔄 重构 — 值对象导出收口

#### TDD 循环 B：路由策略表

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/services/test_gateway_route_policy.py`：缺省路由表逐规则命中（登录与刷新 → 透传/认证端点层；登出 → 透传/IP 层；健康 → 豁免；指标 → 透传 + 限来源网络 + 豁免限流；审计与角色写 → `admin`；单文件上传与归档 → 标准档限流 + 上传层上限；分片上传 → 限流层级为分片上传档（Task 6B 据此取桶）+ 上传层上限；批量 → 标准档限流 + 批量层上限；三条文档路径命中 `docs` 规则（限流层级为 IP 层、请求体上限为标准档——文档路由照常经过请求体上限判定）、`/docs/oauth2-redirect` 落入缺省规则；未知路径 → 需认证；角色读端点 → 仅认证；不在任何规则方法域内的方法 → 缺省规则）；段边界（`/api/v1/roles-x` 不命中 `admin-roles`）；尾斜杠变体落入缺省规则；构造期校验（规则 ID 重复、同优先级重叠、非法层级 → `ConfigurationError`；缺省规则不触发重叠校验） |
| 🟢 绿 | 实现 `RouteRule`、`GatewayRouteTable` 与缺省路由表（静态规则集，`docs` 规则常驻） |
| 🟡 变异 | 把缺省规则改为透传 → 「未知路径需认证」必红；把 `admin-roles` 的方法集扩到 GET → 「角色读端点仅认证」必红；把 `document-chunked` 的限流层级改回标准档 → 「分片上传走分片上传档」必红；去掉 `admin-audit` 规则的角色要求 → 「审计写操作要求 admin」必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | `resolve` 的前缀优先级按**路径实际命中的前缀长度**比较——`RouteRule.matched_prefix_length(path)` 取代 `longest_prefix_length()`（未命中返回 -1；旧写法按规则自带的最长前缀比较，规则另有未命中的更长前缀时会遮蔽本应命中的更具体规则）。红：`test_matched_prefix_length_reports_the_prefix_that_matched` 与 `test_the_prefix_that_actively_matched_decides_priority`；变异：改回按规则自身最长前缀比较 → 后者必红。Round 3（代码审查）：构造期校验补「层级为 `EXEMPT` 的规则必须标 `exempt`」——未标时网关服务不走豁免分支、静默落到 IP 层与标准上限；红：两个层级各一条违例样本抛 101 且 context 带 `rule_id`，标了 `exempt` 的组合照常构造；变异——删去校验 → 必红 |

- [x] Subtask 2.5: 🔴 红 — 编写路由策略表失败测试
- [x] Subtask 2.6: 🟢 绿 — 实现路由策略模型与缺省路由表
- [x] Subtask 2.7: 🟡 变异 — 缺省规则、方法集与限流档位的突变实证
- [x] Subtask 2.8: 🔄 重构 — 规则声明收口

#### TDD 循环 C：端口声明层与契约门禁判定

| 阶段 | 动作 |
|------|------|
| 🔴 红 | `tests/contracts/test_port_contract_api_gateway.py` 补接口维度与门禁判定：以冻结的 v1 Protocol 夹具（四方法 `check_rate_limit`/`validate_api_auth`/`detect_injection_attack`/`add_security_headers`，定义在测试文件内）构造 old_spec（`PortSpec` 五个必填项 `name`/`version`/`interface`/`impl`/`module`）、以注册表规格为 new_spec 调 `ContractGate().check_compatibility`，断言 `is_compatible is False`、`breaking_changes` 含四个「Removed method」且 `new_spec.version == "v2.0.0"`；断言三个端口 Protocol 的公共方法面恰为各自契约（`evaluate`；`acquire`；`inspect`）。Task 0 写下的注册表维度用例里，「`rate_limiter` / `injection_detector` 已注册」与「`api_security_service` 实现可解析」三类仍红——它们分别在 Task 4、Task 5、Task 6 转绿，不计入本循环。红阶段的失败面有两种形态、都成立：冻结夹具的方法签名与现注册的 v1 接口完全一致时判「兼容」（`is_compatible is False` 红），有出入时报 `Changed signature` 而非 `Removed method`（断言同样红）。两个新端口模块在红阶段尚不存在——对它们的 import 写在用例内，绿阶段再提到顶部（否则整个文件在收集期 `ImportError`，连坐 Task 0 的注册维度用例） |
| 🟢 绿 | 改写 `src/domain/ports/api_security_service.py`（v2.0.0：单一 `evaluate` 入口）；新增 `src/domain/ports/rate_limiter.py`、`injection_detector.py`；组合根 `api_security_service` 注册块（`composition_root.py:791-800`）版本改 v2.0.0（impl 仍是指向尚不存在类的字符串——Task 6 落实现）；删除 `tests/contracts/test_port_contract_equilibrium.py:169-202` 的 `TestAPISecurityServicePort`（同文件 `:19` 的 `APISecurityServicePort` import 随之成为孤儿，一并删除——否则 ruff F401 让 pre-commit 失败），其注册与元数据断言迁入新契约文件并改为硬断言（`api_security_service` 已注册、版本 v2.0.0、owner 与 module 非空——这几条在本循环即转绿；「实现可调用」仍是 Task 0 的红用例）；移除 `AuthValidationResult` 类及其导出（`src/domain/value_objects/api_security_result.py:30-44`、`__init__.py:8`、`:112`——此时端口文件已不再导入它）。`_get_impl`（`:27-37`）对另两个幽灵端口的静默返回不动 |
| 🟡 变异 | 把注册版本留在 v1.0.0 → 门禁与版本断言必红；在 v2 端口上保留任一旧方法 → 方法面与门禁断言必红；把迁入的元数据断言改回「实现缺失即 return」→ 硬断言用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 2.9: 🔴 红 — 编写接口维度与契约门禁判定失败测试
- [x] Subtask 2.10: 🟢 绿 — 改写与新增三个端口的声明，递增注册版本，迁出恒绿的旧契约用例，移除孤儿值对象
- [x] Subtask 2.11: 🟡 变异 — 版本与方法面的突变实证
- [x] Subtask 2.12: 🔄 重构 — 契约测试文件收口

**完成标准/Definition of Done:**
- [x] 值对象、路由策略模型与三个端口的声明层全部实现；`api_security_service` 的契约变更经门禁判定为不兼容并递增主版本
- [x] 本 Task 各循环新写的断言全部转绿；Task 0 遗留的注册与实现维度用例按计划保持红到 Task 4–6
- [x] 覆盖率 ≥90%（领域层）

---

### Task 3: 网关配置 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-5、AC-6

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：`GatewayConfig`

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_gateway_config.py`（16 个键全部缺省时的取值；逐键覆盖；非正数、非法整数、非法布尔、非法 CIDR（含主机位非零）→ `ConfigurationError` 且消息指明键名，列表空项被忽略；可信代理缺省值恰为 `127.0.0.0/8,::1`，含前缀长度小于 8（IPv4）或 16（IPv6）的网段即非法（`/0`，以及 `0.0.0.0/1` 与 `128.0.0.0/1` 并列这类等价写法）；CIDR 列表项带首尾空白时先剥离再解析；上传层缺省不小于 `SINGLE_UPLOAD_THRESHOLD` + 1 MiB，批量层缺省不小于上传层且不超过 512 MiB（与缺省值相等——该上界是防回潮守卫，不是余量）；pytest 进程内各档配额为宽松值的回归锁——断言的是 `os.environ` 的取值；`REDIS_MAX_CONNECTIONS` 的回归锁——以 `monkeypatch.setenv` 预置 `20`（模拟被加载的根目录 `.env`）后直接调用 `_sync_config_to_environ(get_test_env())`（`get_test_env()` 带缓存，重复调用不会重做环境同步），断言取值为 `256`；入库的根目录 `.env` 不含 `GATEWAY_RATE_LIMIT_*` 键——根目录 `.env` 会在 conftest 的模块导入链里经 litellm 的 `load_dotenv` 进入 pytest 进程环境，写入的限流键会绕过下面的宽松缺省；现状即满足，属特征化锁定，红阶段即绿） |
| 🟢 绿 | 实现 `GatewayConfig` 与 `from_env()`；`tests/environments.py` 的应用配置缺省段（`:718-722`）之后以 `os.environ.setdefault` 补各档配额的宽松缺省（`*_REQUESTS_PER_MINUTE` 与 `*_BURST` 均为 `1000000`）；同处把 `REDIS_MAX_CONNECTIONS` 强制覆盖为 `256`（不用 `setdefault`）——根目录 `.env:26` 的 20 会经 conftest 的模块导入链（litellm 导入触发 `load_dotenv`）进入 pytest 进程环境，实测会话启动时该键已是 20，`setdefault` 是空操作；而网关下每个在途请求占一条 Redis 连接，百并发场景落在 20 连接的池上会以 503 收场（池耗尽时 `get_connection` 立即抛 `Too many connections`，限流器按存储不可达处理） |
| 🟡 变异 | 删除「取值必须为正」的校验 → 非正数用例必红；把可信代理缺省值改回含内网段 → 缺省值断言必红；把前缀长度阈值放宽为只拒 `/0` → `0.0.0.0/1` 与 `128.0.0.0/1` 并列的用例必红；去掉 CIDR 列表项的空白剥离 → 带空白列表项用例必红；去掉测试环境缺省 → 回归锁必红；把 `REDIS_MAX_CONNECTIONS` 的强制覆盖改回 `setdefault` → 预置 20 的回归锁必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | `_networks` 增一条非法形态：IPv4 映射的 IPv6 网段（前缀 ≥ 96 且网络地址为映射地址，如 `::ffff:10.0.0.0/104`）解析期即拒绝并提示改写为 IPv4 CIDR——地址归一会把映射地址转成 IPv4，该网段永远匹配不上。红：`test_ipv4_mapped_cidr_is_rejected`（两个网段键 × 三个样本）；变异：去掉该判定 → 用例必红 |

- [x] Subtask 3.1: 🔴 红 — 编写配置解析与校验失败测试
- [x] Subtask 3.2: 🟢 绿 — 实现 `GatewayConfig` 与测试环境缺省
- [x] Subtask 3.3: 🟡 变异 — 校验、缺省值与测试缺省的突变实证
- [x] Subtask 3.4: 🔄 重构 — 解析收口

**完成标准/Definition of Done:**
- [x] `GatewayConfig` 实现完成
- [x] TDD 循环测试通过
- [x] 覆盖率 ≥90%（`gateway.py`）

---

### Task 4: 令牌桶基础端口与 Redis 实现 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：令牌桶算法与原子脚本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py`（fakeredis + `decode_responses=True` 执行 Lua：新桶连续 `acquire` 恰放行「容量」次；拒绝时 `retry_after_seconds` 按 AC-4 的定义式取值且 ≥ 1；放行时 `remaining` 逐次递减、拒绝时为 0；`limit` 等于容量；`reset_at` 为 ISO 8601 UTC、拒绝时等于桶回满时刻；跨请求读回一致——空桶、每分钟 1 个令牌、两次各前推 30 秒后恰可再放行 1 次；浮点边界——容量 5、每 49 秒 1 个令牌的空桶前推 49 秒后恰可再放行 1 次（朴素实现把余量算成 0.999… 而误拒），每分钟 1 个令牌的桶前推 20 秒时 `retry_after_seconds` 恰为 40（朴素 `ceil` 得 41）；存储精度——一次 `acquire` 后读回存储中的时间戳字段，`float(存回值) == 注入时钟的时间戳`（带微秒基准，如 `.123456`；时间戳按 `%.17g` 保存、往返无损，`tostring` 会把它舍成 `…1235`——两个时间戳的舍入误差相消，「前推后的 `retry_after` 不变」对 `tostring` 变异没有判别力，不作断言）；行为侧另断言：带微秒基准的空桶前推 49 秒后恰可再放行 1 次（基准取会进位的 `.123456`，时间戳取 epoch 秒量级——整数部分 10 位，如 `1767225600.123456`；整数部分不超过 8 位时 `%.14g` 保留全部 6 位小数、不发生舍入（9 位起才舍入）——`tostring` 下存量时间戳被舍大、余量被算成略小于 1 而误拒；舍入方向决定这条断言对变异的判别力，退位样本如 `.123441` 在变异下仍放行，不用）；浮点用例的补充速率按 `refill_tokens_per_second=1 / 49` 构造——写成 `(60 / 49) / 60` 时 `49 ×` 该值精确等于 1.0，朴素实现也能通过）与 `tests/integration/test_integration_api_gateway.py::TestTokenBucketAtomicity`（真实 Redis：同一桶 200 路并发 `acquire` 恰 50 次放行；清理登记先于断言） |
| 🟢 绿 | 实现 `RedisTokenBucketRateLimiter`（`RateLimiterPort` 的声明已在 Task 2）：单条 Lua 脚本经 `L1CachePort.eval` 执行 |
| 🟡 变异 | 把脚本拆成「先读后写」两次 `eval` → 并发集成用例必红；把判定改为「无令牌也放行」→ 单测必红；让脚本丢弃已存余量、每次从头计算 → 「两次各前推 30 秒」用例必红；去掉浮点容差 → 「恰为 40」与「前推 49 秒放行 1 次」用例必红；把时间戳的保存改用 `tostring`（14 位有效数字）→ 「存回值等于注入时钟」与「带微秒基准前推 49 秒放行 1 次」两条断言必红 → 还原 |
| 🔄 重构 | 脚本常量与返回值解析收口；运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | Lua 补「补充后余量触及容量时把时间基准对齐到当前时刻」——桶回满后不携带不足一个令牌的时间信用，与「小数令牌」的教科书令牌桶在全部输入上等价（修前差分 24400 步：放行偏宽 438 步、`retry_after` 不一致 1295 步、`reset_at` 不一致 21812 步）。红：`TestIdleAtCapacity`（放空后静置 200 秒回满、连取 3 次后第 4 次须等满 60 秒而非 40 秒；回满放空后 45 秒内不再放行）与 `TestDifferentialAgainstReference`（固定种子 150 序列 × 40 步，对照测试内的精确有理数参考模型，放行、余量、重试秒数逐步相等、回满时刻相差不超过 1 微秒，含时钟回拨；参考模型的输入取限流器实际读到的整数微秒时刻）；变异：删除新增的三行 → 差分用例与两条静置用例必红。Round 2（代码审查）：差分序列的步长分布调整——容量集合改 `[1, 2, 3, 5, 10, 20]`（百级容量 40 步内放不空），步长池改「间隔附近的小步长 ×2 + 远步长（7 个间隔、`容量 × 间隔 + 间隔 // 3`）+ 两档回拨」，调用次数不变（150 × 40）；真实 Lua 上的覆盖数字：拒绝步 1737 → 2637、回拨拒绝步 252 → 599、零拒绝序列 55 → 11、缺「回满对齐」的缺陷可检出序列 132 → 142 |

- [x] Subtask 4.1: 🔴 红 — 编写令牌桶语义、状态读回、浮点边界、存储精度与并发原子性失败测试（单测 + 真实 Redis 集成）
- [x] Subtask 4.2: 🟢 绿 — 实现限流器与 Lua 脚本
- [x] Subtask 4.3: 🟡 变异 — 「先读后写」、状态读回、浮点边界与存储精度的突变实证
- [x] Subtask 4.4: 🔄 重构 — 脚本收口

#### TDD 循环 B：过期时间、时钟、封顶与存储异常

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写单测（传入经 `build_key("gateway_ratelimit", …)` 构造的完整键，断言 Redis 中出现的键与它逐字相等——限流器不改写、不附加任何前缀；键的拼装是网关服务的职责，Task 6 循环 B 断言；过期时间为 `ceil(容量 ÷ 补充速率) + 1` 秒；时钟前推后令牌按速率补充且不超过容量；时钟回拨时补充量为 0 且已存时间戳不被改小；同一键先以大容量策略写入、再以小容量策略获取，放行数不超过小容量）与集成用例（以指向不可达端点的真实客户端调用 → 连接异常原样上抛） |
| 🟢 绿 | 实现键的读写（`bucket_key` 原样作 Redis 键）、过期时间、时钟注入与按调用方容量封顶 |
| 🟡 变异 | 去掉 `max(0, …)` 钳制 → 回拨用例必红；去掉过期时间 → 键过期用例必红；去掉按调用方容量封顶 → 封顶用例必红 → 还原 |
| 🔄 重构 | 组合根注册 `rate_limiter`（lambda 工厂注入 `redis_adapter`）；端口契约测试中该端口的注册维度转绿 |

- [x] Subtask 4.5: 🔴 红 — 编写过期时间、时钟与封顶失败测试
- [x] Subtask 4.6: 🟢 绿 — 实现键的读写（`bucket_key` 原样作 Redis 键）、过期时间、时钟注入与封顶
- [x] Subtask 4.7: 🟡 变异 — 回拨钳制与封顶的突变实证
- [x] Subtask 4.8: 🔄 重构 — 组合根注册

**完成标准/Definition of Done:**
- [x] `RedisTokenBucketRateLimiter` 实现完成并经组合根注册
- [x] 所有 TDD 循环测试通过
- [x] 覆盖率 ≥85%；Lua 脚本的行为分支（放行、拒绝、新桶、回拨、封顶）各有用例

---

### Task 5: 注入检测基础端口与正则实现 — 含完整 TDD 循环

**关联 AC:** AC-5、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：高置信特征检测

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_injection_detector.py`：良性语料（UUID 路径、ISO 8601 时间、含 `#`/`--`/反引号/下划线/百分号的中文查询串、含撇号的自然语言、base64url 片段、常见浏览器 User-Agent）零检出；恶意语料四类各至少 3 条（`' OR 1=1`、`' OR 'a'='a`、`UNION SELECT`、`<script>`、`onerror=`、`javascript:`、`$(id)`、`$(cat /etc/passwd)`、`../` 及其解码后的等价形态，含大小写混淆）必检出且 `injection_type` 正确、`severity == "high"`；超长输入的证据截断至 200 字符；线性性行为锁——以单目标上限 16 KiB 设防：对抗串（全引号、全空格、全百分号、`$(` 重复、`<script` 重复各一）每个尺寸重复 15 次取**最小值**：16 KiB 的最小耗时 < 50 ms，且 16 KiB 与 4 KiB 的最小耗时之比 < 8（线性约 4~6、二次接近 16；不得用中位数——并行测试的抢占尖峰抬高的是分子，线性实现也会随机红）。编码变体的解码由接口层适配器完成（Task 7 循环 B），检测器只匹配已解码的目标 |
| 🟢 绿 | 实现 `RegexInjectionDetector`（特征集为类常量，逐类可辨识；命令替换只认 `$(`…`)`，反引号不是特征） |
| 🟡 变异 | 把 SQL 特征放宽为「含 `--` 即命中」→ 良性语料必红；把反引号加入命令替换特征 → 含 Markdown 行内代码的良性样本必红；删除路径穿越特征 → 恶意语料必红；把某条特征改成带回溯的二次复杂度形态（如把 `(\\s+\\w+)+\\s*=` 这类嵌套量词接到一条会被对抗串触发的特征上）→ 耗时比断言必红 → 还原 |
| 🔄 重构 | 组合根注册 `injection_detector`；端口契约测试该端口转绿；运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | ①两条二次回溯特征线性化：SQL 恒真式的操作数改有界多词元 `[\w'"]+(?:\s{1,8}[\w'"]+){0,3}`（含空白的无界操作数与紧随的空白量词重叠，`' or ` 重复 16 KiB 463 → 0.28 ms）；脚本标签 `<\s*/?\s*script\b` 改 `<(?:\s*/)?\s*script\b`（`<` + 空格填充 1077 → 0.16 ms）；②时间基特征 `\b(?:sleep|benchmark|pg_sleep)\s*\(` 收紧为 `\b(?:pg_)?sleep\(\s*['"]?\d+(?:\.\d+)?['"]?\s*\)|\bbenchmark\(\s*\d+\s*,`（`benchmark (2026)`、`sleep (rem)` 等五个业务样本不再误拦）；③`rule` 细化到特征、证据改以命中起点为锚（Round 2：命中不超过 200 字符时上文让位、完整命中入窗——红：命中 187 字符与 300 字符两例）；④线性锁的对抗语料按特征逐条列出（34 种形态，每条特征覆盖「单元重复」与「单起点长填充」两种构造；目标串一律不命中，三个尺寸由小到大逐轮交替采样，任一样本超过 1 秒即判失败；Round 2 起语料按特征标识键控，`TestAdversarialCorpusCoverage` 断言每条特征都有两种构造——新增特征而不补语料即红）。红：良性语料五样本、相邻字面量拼接恒真式 `' or 'a' 'b'='ab'`、时间基四实参形态、`TestEvidenceWindow`、34 种对抗形态；变异：两条特征各改回原写法 → 对应线性锁必红；时间基特征改回原写法 → 良性语料必红；恒真式操作数收窄为单词元 → 拼接形态样本必红。Round 3（代码审查）：证据窗口左缘落在凭据类参数（名或值）的段内时吸附到命中之前的下一个分隔符，没有则从命中起点起——脱敏靠「参数名=」识别，切掉半个名或半个值它认不出来；非凭据参数、路径与请求头值的窗口不变；红：名切与值切两形态吸附到 `&`、命中在凭据参数值内时从命中起、非敏感段保留上文；变异——删去吸附、去掉「凭据类参数名」条件 → 必红 |

- [x] Subtask 5.1: 🔴 红 — 编写良性语料与恶意语料失败测试
- [x] Subtask 5.2: 🟢 绿 — 实现 `RegexInjectionDetector`
- [x] Subtask 5.3: 🟡 变异 — 特征集的误报与漏报突变实证
- [x] Subtask 5.4: 🔄 重构 — 组合根注册

**完成标准/Definition of Done:**
- [x] `RegexInjectionDetector` 实现完成并经组合根注册
- [x] TDD 循环测试通过
- [x] 覆盖率 ≥90%（`injection_detector_impl.py`）

---

### Task 6: 网关服务（应用端口实现） — 含完整 TDD 循环

**关联 AC:** AC-1 ~ AC-7、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：阶段编排与拒绝

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_api_security_service.py`（替身：`AsyncMock(spec=RateLimiterPort)`、`AsyncMock(spec=InjectionDetectorPort)`、可编程的 `authenticate`）：①八阶段调用顺序；②透传规则（登录、登出、文档）不调用 `authenticate`，但照常经过路径规范性、请求体上限、注入检测与匿名层限流；③健康与指标规则豁免检查且不触达任何基础端口（指标规则的来源网络判定除外）；④路径不规范 → `GatewayMalformedRequestError`（`stage="path_validation"`），声明的请求体长度超限 → `GatewayPayloadTooLargeError`（`stage="body_size_limit"`），带 `Transfer-Encoding` → `GatewayLengthRequiredError`（`stage="body_size_limit"`；与声明长度超限同时出现时 411 在先）——三者在限流与认证之前，注入命中 → `GatewayInjectionDetectedError`（`stage="injection_detection"`）；⑤要求认证的路由 `authenticate` 恰调用一次，其抛出的 `AuthenticationError` 对象原样上抛（同一性断言）；⑥角色不足 → `PermissionDeniedError`（`context.stage="role_routing"`）；⑦缺省规则对未知路径要求认证；⑧匹配输入：`raw_path` 为百分号编码形态、`path` 为其解码形态的审计路径请求命中 `admin-audit` 规则（要求 `admin`） |
| 🟢 绿 | 实现 `APISecurityServiceImpl.evaluate` |
| 🟡 变异 | 交换「匿名层限流」与「认证」的顺序 → 顺序用例必红；透传规则也调用 `authenticate` → 用例必红；透传规则跳过匿名层限流 → 用例必红；把 `authenticate` 抛出的异常重新包装 → 同一性断言必红；放行带 `Transfer-Encoding` 的请求 → 411 用例必红；把路由匹配的输入换成 `raw_path` → 「编码形态路径命中审计规则」用例必红；跳过角色路由判定（角色不足仍放行）→ ⑥必红 → 还原 |
| 🔄 重构 | 各阶段收口为职责单一的私有方法；运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | `_inspect` 把检测结果的 `rule`（为空时回落为注入类别）与经 `redact_url_sensitive_params` 脱敏的证据随 `GatewayInjectionDetectedError` 抛出（修前二者取出即弃、不进任何日志）。红：`TestInjectionEvidence`——`rule` 取特征标识、证据中的 `api_key` 被脱敏、`context` 仍只有 `stage`、`rule` 缺省回落类别；透传端点自带令牌时不调用认证回调（登录、刷新、登出三例）；IPv6 回环经真实 `resolve_client_ip` 解析后访问指标端点放行；变异：`_inspect` 不带证据抛出 → 证据断言必红。Round 3（代码审查）：证据脱敏闭合——查询串检视目标没有前导 `?`，首个参数的密钥原先原样进拒绝日志；随共享脱敏正则的行首锚点与凭据类名称集合闭合；红：首参数 `api_key`、`access_token`、`refresh_token` 与 `sig` 三例；变异——共享正则的锚点改回 `[?&]` → 必红 |

- [x] Subtask 6.1: 🔴 红 — 编写阶段编排与各阶段拒绝失败测试
- [x] Subtask 6.2: 🟢 绿 — 实现 `evaluate` 的阶段编排
- [x] Subtask 6.3: 🟡 变异 — 阶段顺序、透传语义、异常透传与匹配输入的突变实证
- [x] Subtask 6.4: 🔄 重构 — 阶段方法收口

#### TDD 循环 B：分层限流与故障语义

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件：①五档逻辑桶键（`ip:<地址>`、`ip_upload:<地址>`、`auth:<地址>`、`user:<用户标识>`、`user_upload:<用户标识>`；IPv6 地址取 /64 前缀）——传给限流器之前经 `build_key("gateway_ratelimit", …)` 加命名空间，Redis 键形态见端口契约（`sisys:gateway_ratelimit:<层级>:<身份>`，与验收清理的精确键名一致；单测断言传给 `acquire` 的实参）；配额取自 `GatewayConfig`；登录与刷新只消耗认证端点层桶；分片上传路由的匿名层与用户层都取分片上传档（`ip_upload:` 与 `user_upload:` 桶，配额均为上传档数值）；单文件上传、批量与归档路由取标准档（请求体上限层级不变）；②限流拒绝 → `GatewayRateLimitedError`（`context` 含 `tier`、`limit`、`retry_after`、`reset_at`；`tier` 取 `ip` / `ip_upload` / `auth` / `user` / `user_upload` 之一）；③`GatewayDecision.rate` 已认证取用户层（按路由取标准档或分片上传档）、未认证取匿名层、健康与指标豁免为 None；④同一用户自两个来源地址请求 → 用户层桶键相同（按 `principal.user_id`，与客户端地址及请求头无关）；⑤限流器抛连接异常 → `ServiceUnavailableError`（`context.component="rate_limiter_store"`）；⑥指标端点来源网络拒绝 → `PermissionDeniedError`（`context.stage="metrics_source_network"`）——判定样本含 `198.18.0.0/15` 与三个文档保留段（它们在 `ipaddress` 里同样被判为 private，不得因此误放行）以及 `0.0.0.0`（非 IP 对端与整链不可信的回退地址，恒拒）；⑦文档开关关闭 → `NotFoundError`（仅 `docs` 规则的三条路径） |
| 🟢 绿 | 实现分层限流、故障转换、来源网络与文档开关判定 |
| 🟡 变异 | 吞掉限流器的存储异常并放行 → fail-closed 用例必红；把用户层键改为取自客户端地址 → 「同一用户跨来源共享桶」用例必红；让登录请求同时消耗 IP 层桶 → 「只消耗认证端点层桶」用例必红；让分片上传路由的匿名层取 IP 层标准桶 → 「分片上传走 `ip_upload:` 桶」用例必红；让单文件上传路由取分片上传档 → 「单文件上传取标准档」用例必红 → 还原 |
| 🔄 重构 | 组合根 `api_security_service` 注册改为 lambda 工厂（注入两个基础端口与 `GatewayConfig`——版本已在 Task 2 递增）；端口契约测试中该端口的实现维度转绿 |

- [x] Subtask 6.5: 🔴 红 — 编写分层限流与故障语义失败测试
- [x] Subtask 6.6: 🟢 绿 — 实现分层限流与故障转换
- [x] Subtask 6.7: 🟡 变异 — fail-closed、桶键与限流档位的突变实证
- [x] Subtask 6.8: 🔄 重构 — 组合根注册收口

**完成标准/Definition of Done:**
- [x] `APISecurityServiceImpl` 实现完成并经组合根注册（幽灵端口清零）
- [x] 所有 TDD 循环测试通过
- [x] 覆盖率 ≥90%，`evaluate` 关键路径 100%

---

### Task 7: 接口层中间件、认证结果复用、应用工厂装配与上传端点字段上限 — 含完整 TDD 循环

**关联 AC:** AC-1 ~ AC-7、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：认证上下文与认证依赖复用

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_auth_context.py`（发布后按同一令牌取回同一对象；令牌不一致取不回；未发布取不回；还原后取不回）；扩展 `test_auth_dependency.py`（`auth_context` 模块在红阶段尚不存在——新增用例的 import 写在用例内、绿阶段再提到顶部，既有用例零改动；已发布且令牌一致 → 直接返回、认证服务零调用；令牌不一致 → 走认证服务——既有用例零改动；`get_current_user_dependency` 的返回值仍可调用——`:92` 的既有断言） |
| 🟢 绿 | 新增 `src/interfaces/api/auth_context.py`（请求级 `ContextVar` 与发布/复用/还原三个函数）；`auth.py` 的 `get_current_user` 在空令牌检查（`:194-195`）之后增加复用分支——只在该位置追加，不改其后的认证段（`:196-204` 是 Story 91-3 的改动面） |
| 🟡 变异 | 去掉复用分支的令牌一致性比较 → 「令牌不一致走认证服务」必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 7.1: 🔴 红 — 编写认证上下文失败测试
- [x] Subtask 7.2: 🟢 绿 — 实现认证上下文与复用分支
- [x] Subtask 7.3: 🟡 变异 — 令牌一致性比较的突变实证
- [x] Subtask 7.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：HTTP 适配

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`。中间件构造签名钉死为 `ApiGatewayMiddleware(app, *, get_service, authenticate, config, render_error, get_metrics=None)`：`get_service: Callable[[], APISecurityServicePort]`（零参 getter，请求到来才解析）、`authenticate: TokenAuthenticator`（异步函数，函数体内惰性解析 `auth_service`）、`config: Any`（`GatewayConfig` 实例，构造期即得——中间件只以属性访问 `trusted_proxies` 与 `hsts_enabled`）、`render_error: Callable[..., JSONResponse]`（共享构造函数 `build_domain_error_response` 本身——中间件对十一类拒绝出口以 `render_error(exc, request_id, metrics=m)` 调用，第二参是 `request_id`，`metrics` 是关键字实参；500 兜底形态自构响应、直接经 `get_metrics()` 计数）、`get_metrics: Callable[[], ExceptionMetricsPort] \| None`（零参 getter，请求到来才解析，每请求至多调用一次；为 None 时向 `render_error` 传 `metrics=None`——不计数、不报错）。单测以替身直接构造（`get_service=lambda: AsyncMock(spec=APISecurityServicePort)` 等）；载体为 `httpx.AsyncClient(transport=ASGITransport(app, client=(<对端 IP>, <端口>)))` 加探测路由，不用 `TestClient`（它没有 `client` 参数、对端恒为非 IP 的 `"testclient"`、`raw_path` 含查询串、应用运行在 portal 线程）。断言：<br>• **Bearer 提取复用路由级的同一实现**——`request.headers.get("Authorization")` 加 `fastapi.security.utils.get_authorization_scheme_param`（按首个空格切分、scheme 大小写不敏感、其余原样——不 strip、不截断、不做字符集过滤；规范编码校验由 `JWTService._decode` 承担），不自写解析：`Bearer  x` 这类输入下网关与路由级看到同一个令牌串；无参 `Bearer` → 空令牌 → 401；`BEARER<TAB>abc` 的 scheme 含制表符、不算 Bearer；重复的 `Authorization` 头取第一个（与 Starlette `Headers.get` 同语义；重复头可经头值列表发出）<br>• **体量上限**：请求行 > 8 KiB、请求头 > 100 个或合计 > 16 KiB → `GatewayMalformedRequestError`（`stage="request_size"`）；在调用网关服务之前判定，对健康检查与指标端点同样生效；合计含 `Authorization` 与 `Cookie`；「100 个」按 `scope["headers"]` 的项数计（httpx 自带 5 个头——自定义头加到 95 个恰为边界）<br>• **可信代理解析**：不可信对端忽略转发头；可信对端多级链自右向左取第一个非可信地址——头值经 `Headers.getlist("X-Forwarded-For")` 全部取出、逗号拼接后切分，每项剥离首尾空白再解析（样本：可信表含 `10.0.0.0/8` 时 `198.51.100.7, 203.0.113.9, 10.0.0.1` → 取 `203.0.113.9`——写明可信表与期望值，「取最右一项」的朴素实现才会被判红；以及把它拆成两个头行发送——两者结果一致；坏项样本写明位置：`unknown, 198.51.100.7` 与 `198.51.100.7, unknown` 同为整链不可信——先对全部项解析，再自右向左选取）；链上全部可信 → `0.0.0.0` 并告警（`caplog` 可断言）；含不可解析项 → 整链不可信 → `0.0.0.0`；头缺失，或全部头值剥离首尾空白后为空串 → 静默取对端、不告警（仅含空白的头值视同缺失；值形如 ` , ` 的按不可解析项处理）；非 IP 对端（含 `scope["client"]` 为 None）→ `0.0.0.0` 且不信任转发头；`::ffff:127.0.0.1` 归一后落在回环网段；回退告警按对端限频<br>• **检视目标**：含原始与解码形态（查询串按表单规则解码、至多两层；同名重复的头逐个取值）且不含 `Authorization` 与 `Cookie`（原始路径取 `scope["raw_path"]` 并按首个 `?` 截断，缺失时回退 `scope["path"]`）<br>• **请求体形态**：`Content-Length` 缺省为 None；带 `Transfer-Encoding` 时 `chunked=True`（同时带 `Content-Length` 亦然）；`Content-Length` 存在但 `int(值.strip())` 解析失败或结果为负（`int('-1')` 解析成功，负值不触发超限判定——须显式置位）→ 同样置 `chunked=True`（该判定在适配器——值对象只有 `chunked` 一个布尔位；样本以构造的 `scope["headers"]` 给出，不依赖真实解析器把这类请求放行到应用）<br>• 中间件不调用 `request.body()`/`request.stream()`；认证结果在 `call_next` 之前发布（探测路由内取得到） |
| 🟢 绿 | 实现 `ApiGatewayMiddleware` 的请求适配段（体量判定、Bearer 提取、可信代理解析、检视目标构造、`GatewayRequest` 构造） |
| 🟡 变异 | 可信代理解析改为无条件采信转发头 → 「不可信对端忽略」用例必红；切分后不剥离空白 → 「逗号 + 空格」样本必红；只取第一个头行 → 「拆成两个头行」用例必红；整链不可信时取直连对端 → 「取 `0.0.0.0`」用例必红；Bearer 提取改为 `strip()` 或自写切分 → 「`Bearer  x` 同一令牌串」用例必红；去掉体量上限 → 用例必红；把体量判定挪到网关服务之后 → 「对健康检查同样生效」用例必红；适配器忽略不可解析或为负的声明长度 → 用例必红 → 还原 |
| 🔄 重构 | 可信代理解析与检视目标构造收口为模块级纯函数（便于直测）；运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | 可信代理解析全程不折叠 /64：对端与链上各项经 `normalize_client_address` 归一（只做 IPv4 映射）后按地址本身判可信，返回的客户端地址同样是未折叠的规范形态——/64 折叠只发生在网关服务拼限流键时（修前对端 `::1` 被折成 `::`，缺省可信代理的 `::1` 项永不命中；窄于 /64 的可信网段同样失效）。另：网关提取令牌串的差分断言（与路由级 `OAuth2PasswordBearer(auto_error=False)` 逐字节相同）。红：IPv6 回环对端带转发头取链上地址、不带转发头得 `::1`、`/128` IPv6 可信代理的两跳链、宽于 /64 的可信网段、`Bearer  x` 等边界差分；变异：在返回前改回 /64 折叠 → 回环两例必红。Round 2（代码审查）：守护延伸到适配边界——请求级三例断言传给 `evaluate` 的 `GatewayRequest.client_ip` 是未折叠的完整地址（可信 IPv6 回环对端带转发头、IPv6 回环对端不带转发头、不可信 IPv6 对端带伪造转发头）；变异：`build_gateway_request` 处改回 `normalize_client_ip(resolve_client_ip(...))` → 三例必红（此前该变异下 131 例全绿）；`resolve_client_ip` 的两处捕获随 `normalize_client_address` 的失败契约改为 `EntityValidationError`。Round 3（代码审查）：转发链长上限——非空项超过 32 个按整链不可信处理（`0.0.0.0` 加限频告警）：16 KiB 的请求头上限内仍可塞进约 4000 项，逐项解析同步占用事件循环且发生在限流之前；红：32 项照常解析、33 项回退并告警；变异——去掉上限 → 必红 |

- [x] Subtask 7.5: 🔴 红 — 编写 HTTP 适配失败测试
- [x] Subtask 7.6: 🟢 绿 — 实现请求适配段
- [x] Subtask 7.7: 🟡 变异 — 可信代理解析、Bearer 提取、体量上限与声明长度解析的突变实证
- [x] Subtask 7.8: 🔄 重构 — 解析函数收口

#### TDD 循环 C：响应格式化

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件：①放行响应带 `X-RateLimit-Limit`/`-Remaining`/`-Reset` 与安全头（`rate` 为 None 时不带 `X-RateLimit-*`）；②12 类出口逐类断言状态码、统一错误体（`request_id` 取自 `request.state`，缺失时为 `"unknown"`——与 `_handle_exception:402` 同口径）与 `X-Error-Code`；十一类拒绝出口（含适配器层的 `request_size`——它不经 `evaluate()`，同样经 `render_error` 渲染并计数）下探测路由的调用计数为 0，且每类出口各断言 `record_exception` 对该次拒绝的异常恰调用一次、实参为该异常的类名与码（`get_metrics` 返回 `Mock(spec=ExceptionMetricsPort)`）；`get_metrics` 为 None 时十一类拒绝照常渲染且不抛错；③429 带 `Retry-After` 与完整的 `X-RateLimit-*`（`-Reset` 由 `context.reset_at` 换算为桶回满时刻的 UTC 纪元秒，`-Remaining` 为 0；`Retry-After` 取 `context.retry_after`，≥ 1 且不超过桶回满所需秒数），其余出口不带 `Retry-After`；非 429 的拒绝出口不带 `X-RateLimit-*`；④CSP 对 `docs` 规则的三条路径（`/docs`、`/redoc`、`/openapi.json`）豁免；⑤HSTS 仅在开关开启时下发；`/api/v1/**` 响应未自带 `Cache-Control` 时补 `no-store`；⑥网关服务抛非领域异常 → 500 + `EXCEPTION_999`（体 `{"error": {"code": "EXCEPTION_999", "message": "Internal server error"}, "request_id": …}`、头 `X-Error-Code`——`error` 的 `code`、`message` 与该头同路由级未预期异常；路由级形态不带 `request_id`（`exception_handlers.py:538-547`），网关自构形态照统一错误体补上）、`logger.exception` 记 ERROR、经 `get_metrics()` 返回的指标端口计数（以 `Mock(spec=ExceptionMetricsPort)` 断言——`record_exception` 是同步方法）；⑦拒绝时记一条 WARNING 日志，含 `request_id`、异常码、方法、路径、客户端地址与阶段六个字段（阶段取异常的 `context.stage`；异常不带 `stage` 时按出口取固定值——认证依赖抛出的 `AuthenticationError` 记 `"authentication"`，`GatewayRateLimitedError` 记 `"rate_limit"`，文档关闭的 `NotFoundError` 记 `"docs_disabled"`，`ServiceUnavailableError`（`component="rate_limiter_store"`）记 `"rate_limit_store"`），不含令牌；未认证请求一条长 600 字符的路径（低于路径长度上限）→ 401，拒绝日志中的路径恰为前 512 字符；含控制字符的路径在日志字段中已转义（经日志格式化函数直测——httpx 对 URL 中的非打印 ASCII 字符直接抛 `InvalidURL`，经真实请求构造不出来；客户端地址经解析后恒为规范 IP 或 `0.0.0.0`，不作截断与转义断言）；错误响应体与响应头不含令牌与 Cookie 值；⑧还原义务：以透传真实实现的 call-through 间谍包住 `auth_context` 的还原函数，断言每请求恰调用一次且发生在下游处理之后——直接从测试线程读 ContextVar 是恒真断言（应用跑在另一线程，且下游子任务的上下文快照不回流）；⑨两条路径等值：同一个 `AuthenticationError` 经路由级处理器与经网关渲染的响应体逐字节相等、基础错误头（`X-Error-Code`、`WWW-Authenticate`、`Content-Type`）相等；网关路径多出的恰为 AC-6 的安全响应头（裸路由级处理器不加安全头——不要断言两头集逐字节相等）；⑩异常边界：`call_next()` 抛出的下游异常不被网关捕获、原样上抛（由 `ServerErrorMiddleware` 渲染），认证上下文仍被还原 |
| 🟢 绿 | 实现拒绝渲染（经注入的 `render_error`，以关键字实参传入 `metrics`——取自 `get_metrics()`，未提供时为 None；拒绝路径的计数只在共享构造函数内发生一次）、500 形态自构（`_handle_unexpected_error` 是绑定方法且运行在 `ServerErrorMiddleware`，没有可复用的模块级构造）、响应头与日志（路径截断至 512 字符并转义控制字符）；`try/except` 只包裹请求适配与 `evaluate()`，`call_next()` 独立置于外侧的 `try/finally`（只负责还原认证上下文，不吞下游异常——`CancelledError` 属 `BaseException`，不入 `except Exception`，`finally` 的还原照常执行） |
| 🟡 变异 | 去掉 429 的 `Retry-After` → 必红；把 CSP 加到文档端点 → 豁免用例必红；去掉还原调用 → 间谍断言必红；把 `call_next()` 纳入网关的 `except Exception` → 「下游异常原样上抛」用例必红 → 还原 |
| 🔄 重构 | 响应头常量收口；运行 `ruff` + `mypy` |
| 🧭 审查修订 R1 | ①三个安全头与 CSP 由 `setdefault` 改为强制赋值（下游自设较弱取值时被覆写；CSP 保留文档三路径的豁免，`Cache-Control` 维持「未自带时补」）；②拒绝日志补 `rule` 与 `evidence` 两个字段（仅注入命中：特征标识、至多 200 字符的证据片段——脱敏后转义引号、反斜杠与控制字符），`client=` 一律转义（适配阶段被拒时取的是对端原串，可能是非 IP）；③500 兜底出口显式断言不带 `Retry-After` 与 `X-RateLimit-*`。红：`test_gateway_overrides_weaker_security_headers_set_downstream`、`TestRejectionLogging` 三例、`TestInternalError`；变异：改回 `setdefault` → 覆写用例必红；格式化函数去掉 `client` 转义 → 转义用例必红。Round 2（代码审查）：HSTS 的强制覆写补守护——开关开启且下游自设 `max-age=0` 时响应头等于网关的 `_HSTS`（此前仅 HSTS 改回 `setdefault` 时无断言必红）；`_client_for_log` 的 docstring 订正（未折叠的规范地址——限流键的 /64 折叠由网关服务在拼键时另做）。Round 3（代码审查）：取自请求的三个字段（请求 ID、路径、证据）截断后加引号输出，引号内转义反斜杠、双引号与控制字符——只转义控制字符挡不住含空格的伪造（`X-Request-ID` 取自请求头、路径解码后可含空格）；500 兜底分支的 `logger.exception` 同源同改；红：含空格的伪造字段、含双引号与反斜杠、8 KiB 的 ID 三例；变异——`request_id` 改回不加引号 → 必红 |

- [x] Subtask 7.9: 🔴 红 — 编写响应格式化失败测试
- [x] Subtask 7.10: 🟢 绿 — 实现拒绝渲染、响应头与日志
- [x] Subtask 7.11: 🟡 变异 — `Retry-After`、CSP 豁免、还原调用与异常边界的突变实证
- [x] Subtask 7.12: 🔄 重构 — 响应头常量收口

#### TDD 循环 D：组合根接线、应用工厂装配与全量装配真实链

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写/调整 `tests/integration/test_session_middleware_wiring.py`（层序断言扩展为 ExceptionContext → ApiGateway → Session；两处探测路径由 `/openapi.json` 改为 `/api/v1/system/health`，保持该用例不依赖 Redis）；`tests/contracts/test_api_contract_api_gateway.py` 的运行时形态部分（以 `build_domain_error_response` 对六类网关异常与 `AuthenticationError`、`PermissionDeniedError`、`ServiceUnavailableError` 渲染的响应体对照 `DomainErrorResponse` schema——零服务依赖；样本含无 `context` 的 `AuthenticationError` 与带 `cause` 的异常）；`tests/integration/test_integration_api_gateway.py` 的真实链部分（文件级 `xdist_group("blm-planning-perf")` 与 `redis` marker，真实链用例另加 `database` marker——按文件名不会自动打上；setup/teardown 双清 `clear_singleton()` 与 `clear_scoped()`——照 `test_integration_rest_api.py:66-75` 的 `_clear_resolver_caches`，全局复位 `reset_test_environment` 只清 SCOPED 桶，紧配额与断链用例重建过的 SINGLETON 不清会污染同 worker 的后续用例；双清前在共享事件循环上对 `redis_connection_manager` 单例 `await close()`——它的连接池不随驱逐显式关闭、只靠垃圾回收兜底（见「测试隔离约束」）；`create_app()` 全量装配下 400/401/403/411/413/429/503 的错误体与响应头；**每请求认证恰一次**——以实例级 `wraps` 包住已解析的 `auth_service.verify_token`，一次 `GET /api/v1/auth/me` 后计数恰为 1 且处理器拿到的 `TokenPayload` 与认证服务返回值为同一对象；网关拒绝时会话工厂的调用计数为 0；未携带令牌的 401 下 `auth_service.verify_token` 的调用计数为 0（同一个 `wraps` 间谍——认证依赖在提取不到令牌时不触达认证服务）；「`create_app()` 在 bootstrap 之前可调用」不在本文件承载——集成层的会话夹具已完成 bootstrap，重复断言恒真，由既有 `tests/unit/interfaces/api/test_app_lifespan.py:163-174` 承载（见链路接线断言清单）；**分片上传档的全量装配对账**（上传档在真实链上的唯一证据——2B/6B 只有纯单测）：以 `monkeypatch.setenv` 把上传档钉为突发 2、每分钟 1 个令牌并重建应用后，①同一新地址未认证连发 3 次 `PUT /api/v1/documents/chunked/{upload_id}/parts/{part_number}`（路径参数取任意值即可——限流判定先于路由处理）——前两次 401、第三次 429 且 `error.context.tier == "ip_upload"`；②同一用户自三个新地址各发一次同一路径的已认证请求——前两次经网关放行后由应用按参数校验回 4xx，第三次 429 且 `tier == "user_upload"`；③同一用户自第四个新地址连发 3 次 `GET /api/v1/auth/me`——全部 200（标准档不取上传档配额）；用例按精确键名清理 `ip_upload:` 与 `user_upload:` 桶；存储恢复后自动放行——Redis 指向本机未监听端口得到 503 后，在该端口起一个转发到真实 Redis 的 TCP 转发器（`asyncio.start_server`），不重建应用，再次请求得到 200；文档开关——以 `monkeypatch.setenv("GATEWAY_DOCS_ENABLED", "false")` 重建应用后四条文档路由不在 `create_app().routes` 中，三条文档路径未认证即 404，`/docs/oauth2-redirect` 未认证 401 而已认证 404） |
| 🟢 绿 | 组合根新增 `api_gateway_wiring()`（返回循环 B 钉死的五个键，照 `session_middleware_wiring` 的形态，`composition_root.py:3968-3987`：`get_service` 与 `get_metrics` 返回时只构造 getter、不解析，首次请求才 `resolve`；`authenticate` 以 `get_current_user_dependency(auth_service)` 的返回值显式传参构造，函数体内惰性解析；`config` 在接线函数被调用时即由 `GatewayConfig.from_env()` 构造——不走 resolver，`create_app()` 每次调用都重新读取环境变量，测试以 `monkeypatch.setenv` 设配额后重建应用即生效；`render_error` 即共享构造函数本身，中间件以关键字实参传 `metrics`（拒绝路径的计数只在共享函数内发生一次；500 兜底自构响应并直接计数）。`GatewayConfig` 属 infrastructure，接线函数在组合根内构造它、中间件以不透明对象承接）。`api_app.py` 的装配顺序：在 `FastAPI(...)` 构造点（`:60`）之前先 `wiring = api_gateway_wiring()`——文档开关必须在构造应用时决定：`FastAPI(lifespan=_lifespan, openapi_url=None if not wiring["config"].docs_enabled else "/openapi.json")`（四条文档路由的注册都以 `openapi_url` 为条件，置 None 即一并消失）；再在 `:66` 与 `:67` 之间 `add_middleware(ApiGatewayMiddleware, **wiring)` |
| 🟡 变异 | 把网关挂到 Session 内层（或 ExceptionContext 外层）→ 层序断言必红；让接线函数在返回时触发 resolve → `test_app_lifespan.py:163-174` 与 `test_app.py` 的装配用例必红；把 `authenticate` 换成另一套校验 → 「恰一次」全链断言必红；文档关闭时仍注册文档路由 → 「四条路由不在 `routes` 中」断言必红；让 `/docs/oauth2-redirect` 在文档关闭时未认证得 404 → 「未认证 401」断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 7.13: 🔴 红 — 编写层序、探测路径、错误体契约、文档开关与全量装配真实链失败测试
- [x] Subtask 7.14: 🟢 绿 — 实现 `api_gateway_wiring()` 与应用工厂装配
- [x] Subtask 7.15: 🟡 变异 — 层序、惰性解析、`authenticate` 形态与文档开关的突变实证
- [x] Subtask 7.16: 🔄 重构 — 接线函数收口

#### TDD 循环 E：上传端点 `metadata` 字段长度上限

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/interfaces/api/test_document_upload_routes.py`（沿用该文件既有的 `_make_app()`——裸 `FastAPI()` + 上传路由 + `register_exception_handlers` + 替身服务）：`POST /api/v1/documents` 与 `POST /api/v1/documents/batch` 的 `metadata` 长度恰为 65536 → 正常到达处理器；65537 → 400 + `EXCEPTION_201`（请求校验失败的统一形态）且替身服务未被调用；既有用例零改动 |
| 🟢 绿 | `src/interfaces/api/document_upload.py:173`、`:219` 的 `metadata` 参数补 `max_length=65536`（`Form(default=…, max_length=65536)`）——请求体的字节上限挡不住该字段解析后的内存放大（JSON 列表放大一个数量级），必须在字段上设界 |
| 🟡 变异 | 去掉 `max_length` → 越限用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 7.17: 🔴 红 — 编写上传端点 `metadata` 长度上限失败测试
- [x] Subtask 7.18: 🟢 绿 — 给两个端点的 `metadata` 加长度上限
- [x] Subtask 7.19: 🟡 变异 — 上限缺失的突变实证
- [x] Subtask 7.20: 🔄 重构 — 运行质量门禁

**完成标准/Definition of Done:**
- [x] 网关中间件实现完成并随 `create_app()` 装配；认证结果复用分支实现完成；每请求认证恰一次在全量装配下有断言；上传端点 `metadata` 字段有长度上限
- [x] 所有 TDD 循环测试通过
- [x] 覆盖率 ≥85%（接口层）——实测 `src/interfaces` 94%（unit 接口层 + 集成真实链 + 契约 + 网关验收合并）

---

### Task 8: 令牌与密钥加固 — 含完整 TDD 循环

**关联 AC:** AC-10

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> 顺序约束：循环 A（两个新配置键）先于循环 B（受校验的加载）——循环 B 的红格要断言「签发者或受众为空即校验失败」，字段得先存在。与 Story 91-3 同改 `auth.py`、`jwt_service.py`、`test_jwt_service.py`、`test_auth_config.py`、`.env.example`——只追加键与字段，不改不删对方将新增的内容（行级边界见 Dev Notes「设计要点」）。

#### TDD 循环 A：签发者与受众配置

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_auth_config.py`（`jwt_issuer`、`jwt_audience` 的缺省值 `sisys`、`sisys-api`；逐键覆盖；空串 → `validate()` 报错）；`.env.example` 认证段补 `JWT_ISSUER`、`JWT_AUDIENCE` |
| 🟢 绿 | `AuthConfig` 增两个字段；`from_env`、`validate`、`__repr__` 同步 |
| 🟡 变异 | `validate` 去掉「非空」校验 → 空串用例必红 → 还原 |
| 🔄 重构 | 既有缺省值断言用例（`:17-31`、`:60-100`）逐属性书写、不因新增字段变红——保持零改动；两个新键的缺省值断言留在本循环的新增用例里（不与 Story 91-3 对同一用例的并行修改重叠） |

- [x] Subtask 8.1: 🔴 红 — 编写两个新配置键失败测试
- [x] Subtask 8.2: 🟢 绿 — 实现配置字段
- [x] Subtask 8.3: 🟡 变异 — 非空校验的突变实证
- [x] Subtask 8.4: 🔄 重构 — 新键的缺省值断言落位（既有用例零改动）

#### TDD 循环 B：配置校验 fail-fast

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_config.py`（加载函数在红阶段尚不存在——同文件既有用例要求零改动，新增用例的 import 写在用例内、绿阶段再提到顶部；受校验的加载函数：配置完整时返回 `AuthConfig`；密钥缺失、短于 32 字符、签发者或受众为空，以及 `validate()` 的其余既有校验项不过 → `ConfigurationError` 且消息含全部错误项；`from_env()` 在无环境变量时返回空密钥缺省的既有契约不变）与组合根接线用例（以 `monkeypatch.delenv` 清空 `JWT_SECRET_KEY` 并清 resolver 缓存后 `resolve("auth_service")` 抛 `ConfigurationError`；还原并清缓存后解析成功） |
| 🟢 绿 | `src/infrastructure/config/auth.py` 新增加载函数 `load_auth_config()`（`from_env()` → `validate()` → 有错误即抛）；组合根 `auth_service` 工厂（`composition_root.py:519-520`）改调它 |
| 🟡 变异 | 工厂改回 `AuthConfig.from_env()` 直构 → 接线用例必红；加载函数漏报一项校验错误 → 消息断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 8.5: 🔴 红 — 编写加载函数与组合根接线失败测试
- [x] Subtask 8.6: 🟢 绿 — 实现 `load_auth_config()` 并接线
- [x] Subtask 8.7: 🟡 变异 — 接线与错误清单的突变实证
- [x] Subtask 8.8: 🔄 重构 — 运行质量门禁

#### TDD 循环 C：签发与校验

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_jwt_service.py`（访问令牌 claims 含 `iss`、`aud` 且头 `typ=at+jwt`；刷新令牌 claims 含 `iss`、`aud`；`verify_token` 拒绝四类令牌——`iss` 不符、`aud` 缺失、`aud` 不符、`typ` 缺失或为其他值（含 `application/at+jwt`——RFC 9068 另允许该取值，本仓唯一签发方固定用 `at+jwt`，不放宽），以另一配置签发或手改后重签的方式构造；`aud` 为数组且含配置受众时通过；`aud` 存在性校验对四个调用方一致——`verify_refresh_token`、`get_refresh_token_jti`、`get_expires_at` 对缺 `aud` 的令牌同样拒绝（python-jose 在令牌缺 `aud` 时放行，这条校验须自己活着）；`verify_refresh_token` 对新签发的刷新令牌照常通过、对访问令牌照常拒绝；`verify_token` 恰调用一次 `jwt.decode` 且其 `algorithms` 恒为配置的单个算法——两条断言由本 Story 自有用例承载；既有用例零改动） |
| 🟢 绿 | `_decode`（`jwt_service.py:47-69`）的 `jwt.decode` 补 `issuer=`、`audience=`，并在解码后校验 `aud` 存在；`:103`、`:133` 两处 `encode` 补 `headers` 与 claims（访问令牌头 `typ=at+jwt`）；`verify_token` 在解码之后校验头 `typ` |
| 🟡 变异 | 去掉「`aud` 缺失即拒」判定 → 「缺 `aud`」用例必红；去掉 `typ` 校验 → 必红；把 `algorithms` 改为含两个算法的列表 → 算法集断言必红 → 还原 |
| 🔄 重构 | `docs/api/openapi.yaml` 的 `Bearer` 方案（`:3454-3458`）描述补充令牌形态；运行 `ruff` + `mypy` |

- [x] Subtask 8.9: 🔴 红 — 编写签发与校验失败测试
- [x] Subtask 8.10: 🟢 绿 — 实现签发声明与严格校验
- [x] Subtask 8.11: 🟡 变异 — `aud` 缺失、`typ` 校验与算法集的突变实证
- [x] Subtask 8.12: 🔄 重构 — OpenAPI 描述同步

**完成标准/Definition of Done:**
- [x] 认证配置在组合根接线处 fail-fast；访问令牌携带并严格校验 `iss`/`aud`/`typ`
- [x] 所有 TDD 循环测试通过；`tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix`、集成与验收的登录链零改动全绿
- [x] 覆盖率 ≥90%（`auth.py`、`jwt_service.py`）——实测 100% / 96%
- [x] 「与 Story 91-3 的行级边界」核对清单已执行并在 Story 记录（见「Task 8 实施要点」）

---

### Task 9: 镜像入口与 k3s 清单口径 — 含完整 TDD 循环

**关联 AC:** AC-11

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> ⚠️ **同一次提交约束**：本 Task 的全部文件必须与 Task 10 的安装包改动在同一提交内落地——合入 main 后约 15–20 分钟 dev 集群自动同步（Image Updater 写回 + ArgoCD 自愈），占位模式环境变量与新探针路径必须先于或同时于新镜像到达。

#### TDD 循环 A：镜像入口脚本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_app_image_entrypoint.py`（子进程运行 `scripts/entrypoint.sh` 的三条宿主可达路径：带参 `echo ok` → 原样执行、退出 0 且输出含 `ok`（脚本开头的环境检查日志也写 stdout，不断言输出恰为 `ok`；现状即满足，属特征化锁定，红阶段即绿）；占位模式 → 经 `SISYS_APP_LISTEN_PORT` 在空闲回环端口起服务、任意 GET 返回 200、收尾终止并等待退出；非法模式 → 非零退出且 stderr 含合法取值。另加 `bash -n` 与文本断言：REST 分支含 `python -m uvicorn src.entrypoints.api_app:create_app --factory`、`--no-proxy-headers` 与 `${SISYS_APP_LISTEN_PORT:-8080}`；占位分支读取同一端口变量；不再出现 `/app/src/app` 判定；占位分支受 `SISYS_ENTRYPOINT_MODE` 显式守卫） |
| 🟢 绿 | 改写 `scripts/entrypoint.sh:38-62`：带参 → `exec "$@"`（不变）；`SISYS_ENTRYPOINT_MODE=placeholder` → 占位服务（监听 `${SISYS_APP_LISTEN_PORT:-8080}`）；缺省 → `exec /app/.venv/bin/python -m uvicorn src.entrypoints.api_app:create_app --factory --host 0.0.0.0 --port "${SISYS_APP_LISTEN_PORT:-8080}" --no-proxy-headers`；其他取值 → 报错退出。`log_error`（`:22`）改写 stderr——现有实现写 stdout，按现有写法「stderr 含合法取值」必红 |
| 🟡 变异 | 占位分支改回「目录存在即占位」→ 文本断言必红；去掉非法取值拒绝 → 用例必红；去掉 `--no-proxy-headers` → 文本断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy`（脚本本身以 `bash -n` 为门禁） |

- [x] Subtask 9.1: 🔴 红 — 编写入口脚本行为与文本失败测试
- [x] Subtask 9.2: 🟢 绿 — 改写入口脚本
- [x] Subtask 9.3: 🟡 变异 — 占位守卫、非法取值与代理头开关的突变实证
- [x] Subtask 9.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：Dockerfile

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_app_image_dockerfile.py`（生产阶段的 `USER` 为数值 `1000:1000`；`EXPOSE 8080`；`HEALTHCHECK` 探 `/api/v1/system/health`——镜像内有 `curl`，用 `curl -fsS`；`COPY --chown` 使用数值 UID/GID；全文不再出现 `appuser`；`sisys.app.port` 标签为 `8080`（`:82`）；生产阶段 `COPY` 了 `deploy/postgresql/alembic`） |
| 🟢 绿 | 修改 `deploy/docker/dockerfile.app:16`、`:54-58`、`:62`、`:65`、`:68-69`、`:82`，并在生产阶段新增 `COPY --chown=1000:1000 deploy/postgresql/alembic ./deploy/postgresql/alembic` |
| 🟡 变异 | `USER` 改回用户名 → 断言必红；删除迁移脚本目录的 COPY → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 9.5: 🔴 红 — 编写 Dockerfile 失败测试
- [x] Subtask 9.6: 🟢 绿 — 修改 Dockerfile
- [x] Subtask 9.7: 🟡 变异 — 运行用户与迁移脚本目录的突变实证
- [x] Subtask 9.8: 🔄 重构 — 运行质量门禁

#### TDD 循环 C：k3s 清单口径

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/infrastructure/config/test_k8s_config.py`（存活与就绪探针路径 == `/api/v1/system/health`，并与 `create_app()` 路由表对账；Service 注解、ServiceMonitor 端点、Prometheus `sisys-app` 与 `sisys-app-pods` 任务的指标路径、Deployment 的 `METRICS_PATH` 环境变量 == `/api/v1/system/metrics`，同样与路由表对账；Deployment 环境变量含 `SISYS_ENTRYPOINT_MODE=placeholder` 且 YAML 注释写明移除触发条件；解析三个 overlay 的 `kustomization.yaml`（以 `yaml.compose` 之类保留重复键的节点流解析——dev 与 prod 各有重复的 `patches:` 键，`yaml.safe_load` 会静默丢弃第一个），断言两个 `patches` 块都没有覆盖该环境变量或探针路径——全部为纯 YAML 解析，不依赖 kubectl）；`:62` 的 `/metrics` 断言随改 |
| 🟢 绿 | 修改 `deploy/kubernetes/apps/sisys/base/deployment.yaml:37-52`、`:67-77`（含 `METRICS_PATH`）、`base/service.yaml:14`、`base/prometheus-servicemonitor.yaml:37`、`deploy/kubernetes/metrics/prometheus.yaml` 的两个应用任务（`:172-214`） |
| 🟡 变异 | 探针路径改回 `/health` → 对账用例必红；删除占位模式环境变量 → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 9.9: 🔴 红 — 编写 k3s 清单口径失败测试
- [x] Subtask 9.10: 🟢 绿 — 修改 k3s 清单
- [x] Subtask 9.11: 🟡 变异 — 探针路径与占位模式的突变实证
- [x] Subtask 9.12: 🔄 重构 — 运行质量门禁，并手工留痕：`kubectl kustomize` 渲染 `deploy/kubernetes/apps/sisys/{dev,test,prod}` 三个 overlay，确认渲染结果保留占位模式环境变量与新探针路径（本机 kubectl 可用；dev 与 prod 的 `kustomization.yaml` 各有重复的 `patches:` 键——后者覆盖前者，不致渲染失败，该存量问题登记 OD-17）

**完成标准/Definition of Done:**
- [x] 入口脚本、Dockerfile、k3s base 清单修改完成
- [x] 所有 TDD 循环测试通过（26 + 9 + 7 绿）；三个 overlay 的 `kubectl kustomize` 渲染留痕已完成；**三个环境 Pod 在新清单同步后保持 Running 的留痕**——合入 main 后的只读留痕（`kubectl get pods -A`，2026-12-08，代码审查 Round 4）：`sisys-dev` 一个 Pod 与 `sisys-test` 两个 Pod Running（0 重启），Deployment 已带占位模式环境变量与新指标路径（新清单已同步）；`sisys-prod` 三个 Pod Running，但 Deployment 仍是旧清单（`METRICS_PATH=/metrics`、无占位模式变量）——prod 不在自动同步链路上（手动同步，`deploy/kubernetes/argocd/applications/sisys-app-prod.yaml:3-6`）。**prod 同步后复核（2026-12-08，用户手动同步，只读留痕）**：`sisys-app-prod` Synced / Healthy（rev `1d823df0`，同步于 2026-12-07T23:29:27Z），Deployment 带占位模式环境变量与新指标路径、探针指向 `/api/v1/system/health`，三个 Pod Running、0 重启、3/3 Ready；镜像仍是 `v0.0.6-9d359a6`（旧镜像对探针路径照常应答 200）——三个环境至此均在新清单上 Running（合入前基线见 Task 9 循环 C 记录）
- [x] 静态断言全部进入四目录回归且不依赖 kubectl；本 Task 无 `src/` 代码，覆盖率门禁不适用

---

### Task 10: Linux 安装包收口 — 含完整 TDD 循环

**关联 AC:** AC-12（并使 AC-1 ~ AC-8 的能力在交付形态经 Traefik 端到端可达）

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> 与 Task 9 在同一提交内落地（见 Task 9 的约束）。实机验收必须在独立主机或虚拟机上进行——安装脚本会写入 `/opt/sisys` 与 systemd，不得在本开发机或 CI 机器上执行。（原登记；用户裁定第 10 条更正为「安装脚本只写 `/opt/sisys` 与 `/var/log/sisys`、不安装 systemd 单元」，实机验收在本开发机执行——Subtask 10.17。）
> **范围说明：** 一次性数据库迁移服务（循环 D）与基础设施端口只绑回环（循环 B）是文档审查 Round 1 新发现的存量缺口，超出立项时向用户摆明的清单——属审查新增·未追认（见「用户裁定」第 9 条：用户 2026-12-04 裁定不予追认、范围不变，照本 Story 文本执行，不记为用户裁定）。循环 C 对端口避让函数的修复、循环 A 补的连接池上限是文档审查 Round 5 新发现的存量缺口与配套改动，性质相同。

#### TDD 循环 A：运行契约对齐（compose 应用环境变量与 RabbitMQ）

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_delivery_linux_installer.py`（以 `yaml.safe_load` 解析 `delivery/sisys-linux-installer/linux/docker-compose.yml`；断言口径：读出的字面值与 Dev Notes「Linux 安装包运行契约」映射表「compose 内取值」列逐字相等，含 `${VAR:-default}` 形态）：应用服务环境变量键集合 == 映射表（含容器时区 `TZ` 一行——它是非应用配置键，保留现状），旧键名零残留，取值指向 compose 内的服务主机名；`rabbitmq` 服务存在，镜像名与标签、健康检查参数、容器内挂载点与 `deploy/app/docker-compose.yml:192-212` 一致（仓库前缀与数据卷形态随安装包既有取法，不要求相同），不映射宿主端口；应用服务 `depends_on` 其健康；`JWT_SECRET_KEY` 经 compose 变量注入；应用服务环境变量含 `REDIS_MAX_CONNECTIONS=512`（网关下每个在途请求占一条 Redis 连接，应用缺省上限 100 低于两层突发的配额） |
| 🟢 绿 | 改写 compose 应用环境变量块（`:211-228`）；新增 `rabbitmq` 服务与 `rabbitmq-data` 卷（沿用现有 bind 卷形态）；更新应用服务的 `depends_on`；`install.sh:528` 的数据目录创建清单补 `rabbitmq` |
| 🟡 变异 | 任一环境变量改回旧键名 → 断言必红；删除对 RabbitMQ 的 `depends_on` → 必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 10.1: 🔴 红 — 编写运行契约失败测试
- [x] Subtask 10.2: 🟢 绿 — 改写 compose 环境变量并新增 RabbitMQ
- [x] Subtask 10.3: 🟡 变异 — 键名与依赖关系的突变实证
- [x] Subtask 10.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：Traefik 可达、客户端地址与端口暴露

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件（应用服务无宿主端口映射；Redis、PostgreSQL、Qdrant、MinIO、Neo4j 的端口映射以 `127.0.0.1:` 开头；Traefik 对外端口以 `0.0.0.0:` 开头——安装包只提供 IPv4 入口：双栈宿主上，IPv6 入站经 Docker 用户态代理转入 IPv4-only 的 `sisys-network` 时，来源会被改写成网桥网关地址（全部 IPv6 客户端坍缩进同一个限流桶，且该地址落在指标端点的内网白名单里）；除 Traefik 外没有绑定全部接口的端口映射；应用路由标签 `entrypoints=websecure` 与 `tls=true`，路由 Host 取自 `${SISYS_HOST}`；`traefik.yml` 含 `ping`、`api.dashboard` 为 false、`web` → `websecure` 的重定向保留；Traefik 容器健康检查命令为 `traefik healthcheck --ping`；应用容器 `healthcheck` 探 `http://localhost:8080/api/v1/system/health`（网关豁免面、免认证——现探应用不存在的 `/health`，`docker-compose.yml:245`：经网关落缺省规则得 401，`curl -f` 使容器恒 unhealthy），并与运行时路由表对账；`sisys-network` 声明了 `ipam` 子网 `${SISYS_NETWORK_SUBNET:-172.31.250.0/24}`、`enable_ipv6: false` 与 `name`，Traefik 服务取静态 `ipv4_address` `${SISYS_TRAEFIK_IP:-172.31.250.2}`（实机验收后改为网段高位 `.250`——Subtask 10.18）；应用环境变量 `GATEWAY_TRUSTED_PROXIES` 的字面值为 `${SISYS_TRAEFIK_IP:-172.31.250.2}/32`；`GATEWAY_DOCS_ENABLED` 为 `${GATEWAY_DOCS_ENABLED:-false}`） |
| 🟢 绿 | 修改 compose 的 `networks` 顶层定义（`:6-9`）、Traefik 与应用服务段（`:177-202`、`:205-259`；Traefik 的 `ports` 改 `0.0.0.0:` 前缀；应用服务 `healthcheck.test`（`:245`）改探 `/api/v1/system/health`）、基础设施服务的 `ports`（`:49-50`、`:71-72`、`:98-99`、`:120-122`、`:150-151`）与 `delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml` |
| 🟡 变异 | 恢复 8080 宿主端口映射 → 断言必红；路由改回 `web` → 必红；把 Redis 端口映射改回全网卡 → 断言必红；把 `GATEWAY_TRUSTED_PROXIES` 改回内网网段 → 断言必红；Traefik 端口去掉 `0.0.0.0:` 前缀 → 断言必红；应用健康检查改回 `/health` → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 10.5: 🔴 红 — 编写 Traefik、客户端地址与端口暴露失败测试
- [x] Subtask 10.6: 🟢 绿 — 修改路由标签、Traefik 静态配置、固定网段与端口暴露
- [x] Subtask 10.7: 🟡 变异 — 路由、端口映射与可信代理的突变实证
- [x] Subtask 10.8: 🔄 重构 — 运行质量门禁

#### TDD 循环 C：安装脚本与验证脚本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件，逐项断言 `install.sh` 的文本与行为（行为断言的载体：`install.sh` 不能直接 `source`——顶层除末行 `main "$@"`（`:696`）外还有三处副作用：`:14-17` 的免密 sudo 预检（失败即 `exit 1`）、`:24`-`:26` 三个 `readonly` 路径（`log()` 在 `:72` 对日志目录做无守卫的 `mkdir -p`，`start_services()` 在 `:528` 创建数据目录）、`:116` 的 `trap`。测试不改动原脚本，在临时目录生成加载副本——按行首模式（不按行号）改写：`sed -e '/^if ! sudo -n true/,/^fi$/d' -e '/^main "\$@"$/d' -e '/^trap cleanup /d' -e 's#^readonly LOG_FILE=.*#LOG_FILE="$PWD/install.log"#' -e 's#^readonly DATA_DIR=.*#DATA_DIR="$PWD/data"#' -e 's#^readonly CRED_FILE=.*#CRED_FILE="$PWD/initial-credentials.txt"#' install.sh` 的输出写入临时目录内的 `install.sh`，`cd` 进该目录后在子 shell 内 `source`——`COMPOSE_FILE`（`:27`）与 `.env`（`:391`）由 `BASH_SOURCE[0]` 推出，`.env` 因而落在临时目录；`sudo`、`docker`、`hostname`、`openssl`、`ss`、`ip`、`at`、`sleep` 以 PATH 前置目录里的替身脚本顶替（`sudo` 替身原样执行其后的命令——真实 `sudo` 的 `secure_path` 不继承测试的 PATH，函数体内的 `sudo docker …` 才能打到 `docker` 替身；`sleep` 替身立即返回——`pull_images()` 的失败重试带 `sleep 5`；`at` 替身吞掉凭据文件的删除调度）；加载副本不需要 root——本地开发机与 CI 的单元作业（后者以 root 运行）都只能在临时目录内产生文件，不得写 `/var/log/sisys`、`/opt/sisys`；`show_completion_message()` 另有两处副作用：`:571` 硬编码的 `mkdir -p /opt/sisys` 在绿格改为 `mkdir -p "$(dirname "$CRED_FILE")"`，`:592` 的 `at` 与 `:596` 的后台 `sleep` 以替身顶替（调用该函数的行为断言里 `at` 替身是必需的——没有 `at` 命令的宿主走 `:596` 的后备分支，在立即返回的 `sleep` 替身下会当场删除 `$CRED_FILE`）；`.env.example` 须随加载副本放进临时目录（补缺流程从 `dirname "$COMPOSE_FILE"` 取它）；同文件加一条文本守护——被改写的六处在 `install.sh` 原文中逐字不变，原文改动时提醒同步载体；仓内没有执行安装脚本的先例，这是本 Story 新增的载体，已用探针验证）：<br>• **`.env` 的补缺语义**：`setup_env_file()` 在 `.env` 已存在时逐键回读既有值——键存在且取值非空才算有值（安装包 `.env.example:21-22` 自带空值键，手工加的空 `JWT_SECRET_KEY=` 同样视为缺失；键的存在性以 `^[[:space:]]*(export[[:space:]]+)?KEY=` 判定）；只为缺失键生成或取缺省，不覆盖既有值——重装或失败重跑时不得重新生成密码，否则与已初始化的数据目录永久失配（被手工改过的端口、密码、镜像三元组原样保留）；补写后再次 `chmod 600`（`cp .env.example .env` 得到的副本是 644）；补缺完成后逐键回读 `.env` 再导出、打印与探测，一律用 `.env` 里的值，不使用 `detect_and_resolve_ports` 的局部计算值——否则完成信息打印的地址与 compose、`verify_install.sh` 实际使用的互相矛盾，且重跑路径上未赋值的变量会让 `set -u` 直接中止（存量缺陷：`:468-470` 的导出用的是本函数内刚生成的值）；回读与存在性判定用同一行匹配（`sed -n -E 's/^[[:space:]]*(export[[:space:]]+)?KEY=(.*)$/\2/p' .env \| tail -n 1`，未加引号的值剥离首尾空白、成对引号剥离一层），不用 `source .env`——实测 `set -euo pipefail` 下 `source` 对含空格的值报 `command not found`（rc=127）、对 `${未定义变量}` 报 unbound variable（rc=1），对含 `$`、反引号、`;` 的值会展开或执行；手改的密码或端口含这类字符时安装会中止。Compose（v5.1.0 实测）也不是按字面取值：未加引号与双引号值里的 `$VAR`/`${VAR}` 会被展开（取自进程环境与同文件在前条目），未加引号值的行尾 ` #…` 注释被剥离，`KEY = value` 合法，双引号内的反斜杠转义序列被解释。逐键回读与 Compose 一致的保守白名单只放行四种取值形态（`=` 后紧跟取值，取值之后到行尾不得再有空白或注释）：①不以单引号或双引号开头、不含 `$`、`#`、反斜杠且无首尾空白的裸值；②成对单引号包裹、内部不含单引号与反斜杠的值；③成对双引号包裹、内部不含双引号、`$` 与反斜杠的值；④空值（`KEY=`）。`setup_env_file()` 补缺前先对 `.env` 的全部非空、非 `#` 注释行做形态预检——整行须匹配 `^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*=<上述四种形态之一>$`，否则一律 `error_exit` 并提示改写、不自行猜测取值（等号前有空白、含 `$` 而未加单引号、行尾注释、反斜杠、引号外空白、多行引号值、引号后还跟其它字符、引号内未转义的同类引号以及 `KEY: value` 冒号分隔行都会被拒——其中等号前有空白与冒号分隔这两种 Compose 虽接受，存在性判定却视为缺失，会追加新值而与已初始化的数据目录失配）。安装脚本自身写入的行都在白名单内<br>• 镜像三元组 `SISYS_REGISTRY`/`SISYS_IMAGE_PREFIX`/`SISYS_IMAGE_TAG` 取自既有 `.env` 或同名环境变量，都没有才用缺省值（缺省即 `install.sh:434` 现写的 `docker.io`；与安装包 `.env.example:5` 的不一致是 OD-17 ⑤ 登记的存量，不随本循环改动）；`pull_images()` 的应用镜像名由其组装，清单含 `rabbitmq:3.13-management`，应用镜像拉取失败仍硬退出<br>• `.env` 不存在时生成不少于 32 字符的 `JWT_SECRET_KEY`、数据库密码与 RabbitMQ 凭据并写入 `.env`、经 `export` 供 compose 使用；写入 `SISYS_HOST`、`SISYS_NETWORK_SUBNET`、`SISYS_TRAEFIK_IP`<br>• `SERVER_IP` 取宿主首个 IPv4 地址（`hostname -I` 的输出可能以 IPv6 打头，而对外入口只提供 IPv4——取到 IPv6 会让 `curl --resolve` 必败）——它是宿主事实，每次运行都重新探测并覆写 `.env` 中的该键，不属于「保留既有值」的范围（否则地址变化后打印陈旧地址）；没有 IPv4 则取 `127.0.0.1`；过滤管道无匹配时返回非零，取值须以条件形式书写（`ip="$(… \|\| true)"`，空串再回退），否则 `set -e` 下直接中止<br>• 在 `.env` 的值解析之后、`up -d` 之前核对 `SISYS_TRAEFIK_IP` 落在 `SISYS_NETWORK_SUBNET` 内且不是网关地址（`.1`）或广播地址，并核对该网段与宿主现有路由不重叠（两个值到 `setup_env_file()` 才定——预检不能跑在更早的阶段里核对缺省值；地址非法或网段重叠即 `error_exit`；本项目自己的残留 `sisys-network` 不算重叠——上一次 `up -d` 失败后重跑必须能走通；判定手段与 `default` 等特殊路由行的处置见 Dev Notes「安装包网络与端口形态」；以 `docker`、`ip` 替身构造「自有网络残留」与「他人网段相交」两类样本）<br>• **端口避让函数的三处存量硬伤**：`:361` 的 `local -n range_ref=$2` 把字面区间（如 `"81-90"`）当 nameref 目标——首次调用即报错并在 `set -e` 下中止；`:364` 的 `local original_port="${!port_ref}"` 在 nameref 上取到的是被引用变量的名字而不是端口值——被占判定恒不命中（只修 `:361` 与 `:379` 时「改用首个空闲端口」与「区间占满」两条断言仍红）；自动避让分支 `:379` 的 `eval "$port_ref=$port"` 展开成 `80=82`。修复为区间按值传递（`local range_ref="$2"`——保留变量名、去掉 `-n`，`:373`、`:374`、`:384` 对它的引用不必改）、取值改 `local original_port="$port_ref"`、赋值经 `printf -v "$1" '%s' "$port"`，循环变量 `port` 声明为 `local`；另修一处潜伏缺陷：`:366`、`:377` 的 `ss -tln` 接 `grep -q` 管道在 `set -o pipefail` 下，`ss` 输出较大时 `grep -q` 匹配后提前退出，`ss` 以 SIGPIPE 结束、管道返回 141，被 `!` 取反后误判端口空闲（已实测复现）——改为在函数开头一次性声明并赋值 `local ss_out="$(ss -tln 2>/dev/null \|\| true)"`、两处判定对缓存值 `grep`（缓存变量必须在赋值处声明 `local`——声明写在赋值之后会把已缓存的值清空，已实测）；`.env` 已存在且各端口键均有值时跳过端口避让（取值一律来自 `.env`——否则宿主端口全忙时重跑会被一个用不上的结果中止）；断言（`ss` 替身）：端口空闲 → 变量不变；端口被占 → 变量取区间内首个空闲端口；区间占满 → `error_exit`；`ss` 替身另附一条「输出 4000 行、目标端口在首行」的样本，锁定 SIGPIPE 那一处<br>• `SISYS_ADMIN_PASSWORD` 的生成、写入 `.env` 与完成信息打印保持现状——应用没有首个管理员账号的初始化路径（OD-17 ④ 另案），不从 `.env` 与安装脚本中删除该键；compose 不引用它<br>• `SISYS_APP_PORT` 的全部出现位删除（`:412`、`:422`、`:447`、`:470`、`:577`、`:605`；`:241` 预检端口数组里的 `8080` 一并去掉）——不再把应用端口当作访问端口去检测、导出与打印<br>• 导出必须在函数返回后仍然可见：`:470` 的清单式 `export` 作用在 `setup_env_file` 的 `local` 变量上（`:404-412`），函数一返回就失效——现存代码里 `show_completion_message()` 在 `:577` 就会以 `SISYS_APP_PORT: unbound variable` 中止，`:582`、`:611` 的 `TRAEFIK_HTTP_PORT` 同样未绑定（存量缺陷；只往清单里补名字不解决问题）。注意同名的 `local` 会掩蔽导出——函数内声明过 `local X` 时，清单式 `export X` 与赋值式 `export X="$value"` 都只写局部变量、随函数返回销毁（bash 5.1 实测）。可行写法：端口避让改用小写的局部名（如 `local traefik_http_port`），回读 `.env` 之后再以 `export KEY="$value"` 导出为全局变量（已实测：函数返回后在当前 shell 与子进程均可见）。不要改成「函数输出 `export` 行、调用方 `eval`」——`log` 与 `next_step` 也写标准输出，`eval` 会直接报错；`$(…)` 在子 shell 里运行会丢掉 `STEP` 与 `COMPLETED_STAGES` 的更新；未转义的输出遇到含空格的密码会被静默截断。补导出 `TRAEFIK_HTTPS_PORT`、`MINIO_CONSOLE_PORT` 与 `SISYS_HOST`；行为断言在函数返回之后检查环境变量<br>• 打印的访问地址形如 `https://…`；不打印 Dashboard 地址；基础设施组件地址以回环地址打印并注明经 SSH 隧道访问<br>• 应用健康等待总时长不短于应用容器 `start_period` 加一个 `interval`；等待清单（`:536` 与 `:637`）含 `sisys-rabbitmq`<br>`verify_install.sh`：经 Traefik 以 `curl -k --resolve` 探测健康端点；宿主直连应用端口作为「应当不可达」断言（代码审查 Round 1 起改为 `docker port sisys-app` 无输出判定——见 AC-12）；无 `.env` 时的缺省分支（`:23-30`）补 `TRAEFIK_HTTPS_PORT`、`SISYS_HOST`、`SERVER_IP`；读 `.env` 的方式与安装脚本同一（`:21` 的 `source` 一并换成逐键回读——`set -u` 下含 `${未定义变量}` 的手写值会让验证脚本直接退出）；容器清单（`:66-72`）补 `sisys-rabbitmq` 并核对 `sisys-migrate` 退出码为 0；`SISYS_APP_PORT` 的出现位删除（`:29`、`:131`）。安装包 `.env.example` 的键与 compose、安装脚本的引用一致（口径：compose 里无缺省的 `${VAR}` 引用在 `.env.example` 中都必须有键——带 `:-缺省` 的不强制；安装脚本从 `.env` 回读或写入 `.env` 的键集合同样都必须在 `.env.example` 中有键）；`bash -n` 覆盖 `install.sh`、`uninstall.sh`、`verify_install.sh` |
| 🟢 绿 | 修改 `install.sh:241`（预检端口数组去掉 `8080`）、`:357-385`（端口避让函数）、`:387-471`、`:476-520`、`:525-562`、`:567-619`（含 `:571` 改为 `mkdir -p "$(dirname "$CRED_FILE")"`）、`:637`（幂等检查的服务清单补 `sisys-rabbitmq`）；`delivery/sisys-linux-installer/tests/verify_install.sh`；`delivery/sisys-linux-installer/linux/.env.example` |
| 🟡 变异 | 脚本重新打印 `http://$SERVER_IP:$SISYS_APP_PORT` → 文本断言必红；`pull_images()` 改回硬编码 `sisys/app:latest` → 断言必红；让 `setup_env_file()` 对已存在的 `.env` 重新生成密码 → 「只补缺失键」断言必红；把逐键回读换成 `source .env` → 「未加引号的含空格值（如 `POSTGRES_PASSWORD=Str0ng Pass`，不含 `$`）原样导出、安装不中止」断言必红（含 `$` 的值按预检须写成单引号，单引号值在 `source` 下取值相同，不作该变异的样本）；去掉形态预检 → `KEY = value`、`KEY='abc' # c` 与 `KEY: v` 三种样本必红；删去补缺后的逐键回读 → 「导出与打印用 `.env` 值」断言必红；把「键存在但取值为空」当作已有值 → 空值键补缺断言必红；去掉逐键回读中的既有值（改用本函数生成的值）→ 「既有值原样保留」断言必红；`SERVER_IP` 不重新探测 → 「地址变化后打印新地址」断言必红；`SERVER_IP` 直接取 `hostname -I` 的首个字段 → IPv6 打头样本断言必红；把端口避让函数改回 nameref 写法 → 「首次调用不中止」断言必红；把 `port_ref` 的声明改回 nameref（`local -n`——其上的 `${!port_ref}` 取到的是变量名而不是端口，被占判定恒不命中）→ 「改用首个空闲端口」与「区间占满 `error_exit`」断言必红；去掉避让分支的赋值 → 「改用首个空闲端口」断言必红；把缓存判定改回 `ss` 接 `grep -q` 的管道写法 → 大输出样本必红；去掉对残留自有网络的排除 → 「`up -d` 失败后重跑」样本必红；把网段相交判定改为只比较网络地址 → 「对方是本网段的子网」样本必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 10.9: 🔴 红 — 编写安装与验证脚本失败测试
- [x] Subtask 10.10: 🟢 绿 — 修改安装脚本、验证脚本与安装包环境样例
- [x] Subtask 10.11: 🟡 变异 — 访问地址打印、镜像拉取、`.env` 补缺语义、形态预检、端口避让与网段核对的突变实证
- [x] Subtask 10.12: 🔄 重构 — 运行质量门禁
- [x] Subtask 10.20: 🧭 审查修订 R1（代码审查 Round 1）— 安装脚本：①端口同趟占用——本趟先定下的端口（含 `.env` 既有取值）对后续组件视为占用，`.env` 既有端口不参与避让（避让结果不写回，修前会打印「已自动改用」的假告警），写入前核对八个端口两两不同；②健康判定——`container_health` 取状态后与 `healthy` 精确相等，八个长驻容器统一等待（上限 300 秒，覆盖依赖链）后逐一核对，未健康即打印其日志末 50 行并以非零码退出（修前 `grep -q "healthy"` 把 `unhealthy` 判健康、超时只告警）；③凭据——六个凭据键经 `ensure_secret` 生成，`openssl rand` 执行失败或输出为空一律中止；`ss` 与 `openssl` 在资源预检预检；④幂等检查的容器名改整行相等（缓存 `docker ps` 输出后判定）；⑤预检报告的端口判定改缓存 `ss` 输出；⑥头部用法改 `sudo bash install.sh`。验证脚本：八个容器健康状态精确相等（去掉应用与 Traefik 的「在运行即通过」兜底）、应用端口以 `docker port sisys-app` 无输出判定、`.env` 不可读时提示 `sudo` 并非零退出。`.env.example`：补五个网关可调键（取值与 compose 缺省逐字相等；可信代理不列为键）。红：`test_delivery_linux_installer.py` 101 → 128 用例（替身增按容器名注入 `unhealthy`）；变异——去掉同趟占用登记、「不等于 `healthy`」、`ensure_secret` 的显式中止 → 对应用例必红（逐项实证见 Review Findings「Round 1 落码记录」）
- [x] Subtask 10.21: 🧭 审查修订 R2（代码审查 Round 2，2026-12-07）— `test_delivery_linux_installer.py`：①文本守护的正则自检——Round 1 的一条守护（`ss -tln[^|]*\|(?!)`）因 `(?!)` 恒失败而对任何输入都不命中，改 `(?!\|)`；五条守护正则各加正反样本自检（旧写法必被识别、合法写法必放行）；`ensure_secret` 守护改为「去注释后 `$(openssl` 全文恰一处且为规定写法、不含 `local`」（带引号与不带引号的命令替换一并计入）；②验证脚本补行为用例 `TestVerifyScriptBehaviour`（脚本副本经 `source` 运行、显式给出 `$0`；替身覆盖 `docker ps/inspect/exec/port` 与 `curl`；Neo4j 端口探测由进程内监听器在 IPv4 与 IPv6 回环上承接）六例：全部健康、应用 `unhealthy`、应用发布宿主端口、应用容器不存在、迁移退出码非 0、容器未运行；③「`.env` 不可读」用例在 root 下经 `subprocess.run` 的 `user`/`group`/`extra_groups` 降权到 `nobody` 真实执行（此前在 CI 的 root 容器里恒跳过）——CI 同款容器内实跑 139 passed、零跳过
- [x] Subtask 10.22: 🧭 审查修订 R3（代码审查 Round 3，2026-12-08）— ①健康判定改「在运行且健康」：`container_health` 改为 `container_state`（输出 `运行状态|健康状态`），`services_not_healthy` 以 `running|healthy` 为健康——停止的容器保留着陈旧的 `healthy`，只看健康状态会把被 `docker stop` 掉的实例判成健康；②幂等检查同口径：八个容器逐一列出运行状态，全部在运行时先 `wait_services_healthy`（刚安装完就重跑时容器还在 `starting`），有容器未运行则不等待；全部健康才打印「所有组件已是最新状态」并以 0 退出，否则点名并以 1 退出；`docker --version` 补 `|| echo 未知`；③`.env` 既有端口逐键校验取值（`ensure_port_value`：1~65535 的十进制整数，不带前导零与空白）；④`env_file_set` 写入前按形态预检的裸值白名单校验（不含 `$`、`#`、反斜杠、换行，首尾不是空白或引号），通过后转义 `&` 与 `|` 再进 sed 替换串（`v1&2` 原先被写成 `v1SISYS_IMAGE_TAG=2`）；⑤健康等待与迁移轮询的 `sleep 5 || true`，日志循环保留无尾换行的末行，注释写明两个「最慢」口径；验证脚本：逐项检查之前先 `docker info`（守护进程不可达即指明原因退出 1）、迁移判断改查 `{{.State.Status}}|{{.State.ExitCode}}` 仅 `exited|0` 通过、Neo4j 端口探测写 `127.0.0.1`。替身：`--version` / `info` 分支、`inspect` 的运行状态与 `ps` 清单对齐、`STUB_DOCKER_STARTING_ONCE`（先 starting、一次轮询后健康）与 `STUB_SLEEP_MARKER` / `STUB_SLEEP_RC`——「sleep 被打断不中止」用例原先在成功路径上根本不调用 sleep（对「去掉 `|| true`」无判别力），补前置并改为独立语句调用（`&&` 链里的命令不受 `errexit` 约束）；安装包测试 139 → 169 用例，CI 同款容器内实跑 169 passed、零跳过

#### TDD 循环 D：数据库迁移

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件（`sisys-migrate` 服务：与应用镜像相同；接入 `sisys-network`；`working_dir: /app`——`alembic.ini` 的 `script_location` 是相对当前工作目录的路径，命令能跑通全靠镜像的 `WORKDIR /app`（`deploy/docker/dockerfile.l1:199`），显式声明以免随 compose 的工作目录语义改变；`command` 为 `/app/.venv/bin/python -m alembic -c deploy/postgresql/alembic/alembic.ini upgrade head`——必须用 `python -m`：镜像依赖以 `--no-root` 安装（`deploy/docker/dockerfile.l2:37-39`）、`PYTHONPATH` 是 `/app/src` 而非 `/app`（`:91`），直接调 `alembic` 可执行文件时 `env.py` 的 `from src.…` 必报 `No module named 'src'`；`restart` 为 `no`；`depends_on` PostgreSQL 健康；环境变量含 PostgreSQL 五键且与应用服务取值一致；应用服务 `depends_on` 其 `service_completed_successfully`。`install.sh`：`docker compose … up -d`（`:531`）失败时不得被 `set -e` 静默中止——脚本开头的 `set -euo pipefail`（`:9`）会让迁移失败直接终止流程、后续的退出码核对成为死代码；须显式捕获失败——`up -d` 会阻塞到 `sisys-migrate` 结束才返回（Compose v5.1.0 实测：迁移成功后才启动应用；迁移失败时 `up -d` 返回 1、应用停在 `created`），失败分支内：迁移容器存在（通常已 `exited`；`up -d` 在其启动前失败时可能停在 `created`——此时退出码显示 0、日志为空，照样走失败分支）→ 打印其状态、`State.ExitCode` 与 `docker logs`，再打印 `up -d` 的错误并 `error_exit`；不存在（`up -d` 因端口冲突等失败，容器可能根本没建出来——`docker inspect` 对不存在的容器返回非零）→ 直接打印 `up -d` 的错误并 `error_exit`；`inspect` 放在条件判断内，不得空等 300 秒或在 `set -e` 下无信息中止；成功返回后再核对迁移容器退出码为 0（此时必为 `exited`，轮询只作保护）。红格以替身 `docker` 模拟「迁移退出码为 3、`up -d` 返回 1」——脚本输出含该容器的日志并以非零码退出） |
| 🟢 绿 | compose 新增 `sisys-migrate` 服务（含 `working_dir: /app`）；`install.sh` 的 `start_services()`（`:525-562`）以 `if ! sudo docker compose … up -d …` 捕获失败（`up -d` 阻塞到 `sisys-migrate` 结束才返回）——失败分支内先判断迁移容器是否存在：存在则打印其状态、退出码与日志，随后打印 `up -d` 的错误并 `error_exit`；不存在则直接打印 `up -d` 的错误并 `error_exit`；成功返回后轮询确认其 `State.Status` 为 `exited` 且 `State.ExitCode` 为 0（上限 300 秒，只作保护）；等待清单不含该一次性容器 |
| 🟡 变异 | 把应用对迁移服务的依赖条件改为 `service_started` → 断言必红；迁移命令去掉 `python -m`（改回可执行文件直调）→ 文本断言必红；去掉 `working_dir` → 断言必红；迁移容器不存在时仍进入轮询等待 → 「容器不存在即退出」断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [x] Subtask 10.13: 🔴 红 — 编写数据库迁移失败测试
- [x] Subtask 10.14: 🟢 绿 — 新增一次性迁移服务并在安装脚本中等待其完成
- [x] Subtask 10.15: 🟡 变异 — 依赖条件、迁移命令与工作目录的突变实证
- [x] Subtask 10.16: 🔄 重构 — 运行质量门禁

#### 实机验收（不在四目录回归内）

- [x] Subtask 10.17: **已执行（2026-12-06，本开发机 WSL2——用户裁定，见「用户裁定」第 10 条）**——此前「须在独立主机或虚拟机上运行」的登记不成立：安装脚本只写 `/opt/sisys` 与 `/var/log/sisys`，不安装 systemd 单元；本机具备 Docker 29.3.0、Compose v5.1.0 与构建基础镜像。执行路径：本地构建含本 Story 改动的应用镜像并推送 Harbor（`sisys/app:7-3-acceptance`）；停开发栈并删除其 external 网络后由用户在终端执行 `sudo bash install.sh`。首轮与第二轮各暴露一组缺陷（见 Subtask 10.18、10.19），第三轮以全新数据目录一次装完。**八项实测结果**：① 前置：镜像三元组经预置 `.env` 指向 Harbor，`setup_env_file()` 只补缺失键（预置键原样保留）；② `install.sh` 至完成，8 个长驻容器全部 healthy、`sisys-migrate` 退出码 0；「迁移失败时打印迁移日志并以非零码退出、不静默中止」在本会话真实出现两次（`up -d` 因依赖失败返回时迁移仍在运行；密码失配时迁移退出码 1），脚本两次均打印迁移日志并以非零码退出；③ `curl -k --resolve sisys.local:8443:<SERVER_IP> https://sisys.local:8443/api/v1/system/health` → 200（约 7 ms）；证书 `CN = TRAEFIK DEFAULT CERT`，实测有效期一年（2026-12-06 ~ 2027-12-06）；④ 端口暴露：除 Traefik 外没有 `0.0.0.0` 监听（基础设施只绑 `127.0.0.1`，从非回环地址探测一律不可达）；应用端口 8080 回环与非回环均连接被拒；IPv6 `[::1]:<入口端口>` 连接被拒；「从另一台主机探测」以本机非回环地址替代（本机无第二台主机）；⑤ 经 Traefik：无令牌 → 401 + `EXCEPTION_205`（`WWW-Authenticate`、`X-Request-Id` 与三项安全头齐备，头与体的请求标识一致）；不存在的账号连发登录 → 401×10 后 429（`Retry-After: 1`、`X-Ratelimit-Limit: 10`、`X-Ratelimit-Remaining: 0`）；达到 429 后每次更换伪造 `X-Forwarded-For` 再发 3 次（累计 0.03 秒）→ 仍 429；回环源地址独立计数（401×10 后才 429）；带伪造转发头的无令牌请求仍 401；指标端点对内网来源 200。**未验证（如实登记）**：非内网来源访问指标端点被拒（本机无非内网源地址——该逻辑由验收测试覆盖）、`SISYS_HOST` 的企业客户端 DNS 解析、管理员真实登录链（OD-17 ④）；⑥ 应用容器启动到首次健康探测成功 **15.3 秒**（10 秒处一次失败探测），空载常驻内存 `VmRSS` 约 **362 MiB**（`docker stats` 约 289 MiB——口径不同），容器上限 4 GiB——`start_period: 30s` 与 `APP_HEALTH_TIMEOUT=120` 均无需调整（该变量自代码审查 Round 1 起由 300 秒统一上限 `HEALTH_WAIT_TIMEOUT` 取代）；⑦ `verify_install.sh` 16 项全部通过，退出码 0；⑧ 幂等与重跑：应用运行中重跑 `install.sh` → 识别已安装直接返回（退出码 0），`.env` 摘要（sha256）与 9 个容器 ID 原样不变，幂等分支不写安装日志；`docker compose … up -d` → 退出码 0，`sisys-migrate` 被再次启动、alembic 重跑后退出码 0，应用与 Traefik 未被重建；失败后重跑：以「应用容器停止、`.env` 完整」模拟迁移之后应用未能启动的状态后重跑 `install.sh` → 退出码 0，`.env` 摘要不变（既有密码与镜像三元组保留、数据目录不失配），应用重新启动并健康、经 Traefik 200——清单原文「让首轮安装在迁移之后的任一步失败」以该等价状态模拟，未人为制造脚本中途出错。**本机环境限制（如实登记）**：80/443 被 k3s 以 hostPort 方式占用且 `ss` 看不到监听，验收改用入口端口 8180/8443（经预置 `.env`）；WSL2 NAT 网络下只验本机视角；`at` 未安装，凭据文件的 24 小时删除走后台进程回退分支（实测存在）。`docker compose config` 未单独执行——compose 经 `up -d` 真实渲染并运行
- [x] Subtask 10.18: **实机验收暴露的安装包缺陷修复（用户裁定：本 Story 内收口——「用户裁定」第 10 条）**——首轮与第二轮 `install.sh` 失败暴露 5 处：A–D 为存量（提交 `5fb157053`，2026-04-11）——MinIO 启动参数 `--keep-etag` 不被 `minio server` 识别（该版本 `server --help` 无此参数，容器启动即退出）、Neo4j 环境键 `NEO4J_dbms_startup_timeout`（即 `dbms.startup.timeout`）不是 5.15 声明的设置（`Unrecognized setting`，容器启动即退出）、Qdrant 健康检查用 `curl` 而镜像内没有、Neo4j 健康检查用 `nc` 而镜像内没有（恒 unhealthy）；E 为本 Story 引入（Task 10 循环 B）：Traefik 静态地址缺省 `.2` 是网段内第一个可动态分配的地址，被先启动的容器占用后 Traefik 启动即 `Address already in use`（此前被应用起不来掩盖）。另：MinIO 官方镜像自 2026-09-12 起不再能从 Docker Hub 拉取（`apache/gravitino#13111`），全新主机会在 `compose up` 阶段失败——镜像引用改取 Harbor（与 Qdrant 镜像同一做法，OD-22）。**修复**：compose 四处（去掉 `--keep-etag`、删除无效设置、两处健康检查改为 bash 的 `/dev/tcp` 探测）+ MinIO 镜像引用（compose 与 `install.sh` 拉取清单）+ Traefik 静态地址缺省值 `.2` → `.250`（compose 两处、`install.sh` 补缺值、`.env.example` 四处同步，OD-23）。**TDD**：静态断言（`TestServiceStartupContract` 6 用例 + `TestNetworkShape` 2 用例）修复前 5 红、修复后绿；真实镜像核对（新建 `tests/integration/test_integration_linux_installer_images.py`：每个带健康检查的服务所用工具在其镜像内存在；minio / qdrant / neo4j 以 compose 的环境变量与启动命令在临时 internal 网络上真实启动后探测命令通过）修复前 5 红（MinIO 启动即退出、Neo4j `Unrecognized setting`、Qdrant 的 curl 不存在）→ 修复后 10 绿 1 跳过（应用镜像缺省名不在本机）；变异 11 项全部检出（见实施记录）。**方案取舍**：地址保留的首选方案 `ipam.config.auxiliary_addresses` 经实测被 Compose v5.1.0 拒绝（`additional properties 'auxiliary_addresses' not allowed`），仓库文件未改即改走高位地址
- [x] Subtask 10.19: **实机预演暴露的网关拒绝日志缺陷修复（本 Story 自身代码）**——`api_gateway.py` 的 `_peer_for_log()` 文档字符串称「适配阶段已解析则取解析值」，实现只取直连对端：经 Traefik 部署时全部拒绝日志的 `client=` 都是 Traefik 的地址，审计上查不出是谁触发了限流（限流桶本身按解析后的客户端地址计数——另一真实源独立计数已实证）。修复：网关请求已构建则取解析出的客户端地址（与限流键同口径），构建前即被拒（如请求行超限）回退直连对端；`_reject()` 增加 `gateway_request` 形参。TDD：两条断言（经可信代理被限流 → 日志记转发链解析出的客户端；请求行超限 → 回退对端）修复前 1 红、修复后 105 绿；变异 2 项（日志改回只取对端、拒绝时不传网关请求）各 1 红；镜像重建并重推后实机日志为 `client=172.21.110.12 stage=rate_limit`（修复前为 Traefik 的地址）

**完成标准/Definition of Done:**
- [x] 静态断言全部通过并进入四目录回归（`tests/unit/infrastructure/config/test_delivery_linux_installer.py` 93 → 101 用例；实机验收新增的 `tests/integration/test_integration_linux_installer_images.py` 11 用例——需要本机 docker 与镜像，缺一即动态跳过）；三个 shell 脚本 `bash -n` 通过
- [x] 实机验收清单执行完毕并留痕（或如实登记未验证项）——**已执行**（Subtask 10.17，2026-12-06）：八项全部通过并留痕；三项未验证如实登记（非内网来源访问指标端点被拒、企业客户端 DNS 解析、管理员真实登录链）
- [x] 安装脚本打印的访问地址经 Traefik 可达、应用端口不可直连；以不存在的账号登录得到 401（数据库链路可用）；失败后重跑 `install.sh` 不改变既有密码——**四项均经实机证实**（Subtask 10.17，2026-12-06）：经 Traefik 200、8080 回环与非回环均连接被拒、不存在的账号 401 + `EXCEPTION_205`、失败后重跑后 `.env` 摘要不变（此前已由行为断言覆盖——`.env` 已存在时只补缺失键，变异「重新生成密码」必红）

---

### Task 11: SDD 架构约束验证测试

**关联 AC:** AC-1、AC-2、AC-3、AC-5、AC-9、AC-10、AC-11、AC-12

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。
> 它验证前面 Task 创建的代码是否符合六边形分层、认证入口单一、路由策略一致性与请求体上限跨层一致的规则。

#### 架构验证测试实现

- [x] Subtask 11.1: 创建 `tests/unit/architecture/test_arch_api_gateway.py`
- [x] Subtask 11.2: 实现分层守护（新增的 `src/interfaces/api/middleware/api_gateway.py`、`src/interfaces/api/auth_context.py` 零 `src.infrastructure` / `composition_root` import——AST 断言，照 `tests/unit/architecture/test_arch_rest_api.py:140-166`；`src/domain/` 新增文件仅标准库 import；网关链路新增的三处模块——`api_gateway.py`、`auth_context.py` 与 `src/infrastructure/security/api_security_service_impl.py`——零 `intrusion_detection_service` / `IntrusionDetectionServicePort` 引用，注入检测只经 `InjectionDetectorPort`；`auth_enabled` 属性在 `src/` 内除 `src/infrastructure/config/metrics.py` 的定义与装配外零读取——`METRICS_AUTH_ENABLED` 零消费的现状不扩大）
- [x] Subtask 11.3: 实现认证入口单一守护（本 Story 新增模块零 `JWTService` 引用——与 Story 91-3 AC-7 同口径的 import 级断言；作用域限定「本 Story 新增模块」，`permission_middleware.py` 现有的 4 处引用是 Story 91-3 的清理对象，不在本 Story）与零 websocket 路由绊线（`src/interfaces/api/` 下无 websocket 路由——认证结果的请求级上下文以「每请求一个短生命周期任务」为前提）
- [x] Subtask 11.4: 实现路由策略对账——对账域限定 `/api/v1` 下的操作（`/docs` 等文档路由不在其中）：①透传面：对 `create_app().routes` 逐操作（`APIRoute` 的方法与完整路径）取网关路由表的判定，断言「透传」操作集合等于 `test_app.py` 的 `_AUTH_EXEMPT_PATHS` 所辖操作（经 import 复用该常量——`tests/unit/interfaces/api/` 无 `__init__.py`，以命名空间包路径 `tests.unit.interfaces.api.test_app` 导入）；②角色门：AST 提取 `src/interfaces/api/` 中 admin 门的两种形态——端点函数体内直接的 `has_any_role("admin")`（`auth.py` 的 5 个端点函数）与模块级辅助函数 `_require_admin`（`audit.py:122`，门在其 `:134`）——再把调用该辅助函数的 5 个端点函数并入，经运行时路由表（`APIRoute.endpoint.__name__`）换算成操作集合，与网关 `admin` 规则覆盖的操作集合双向相等。`test_arch_rest_api.py` 的收集助手（`:67` 的 `_endpoint_functions`、`:108` 的 `_decorated_route_functions`）只发现函数名、不解析路由，可复用其函数发现部分，路由换算由本 Story 自写
- [x] Subtask 11.5: 实现请求体上限跨层对账（上传层缺省 ≥ `SINGLE_UPLOAD_THRESHOLD` + 1 MiB；批量层缺省不小于上传层且不超过 512 MiB（与缺省值相等——该上界是防回潮守卫，不是余量）——批量端点把单个文件整体读入内存，容器内存上限 4 GiB；上传层缺省另须不小于 `SINGLE_UPLOAD_THRESHOLD` + 4 × 65536 + 64 KiB（`metadata` 字段上限按字符计，UTF-8 下每字符最多 4 字节；64 KiB 为多部分封装余量——被上一条下界蕴含，作为余量来由的说明性断言）；常量取自 `src/domain/value_objects/upload_limits.py`；归档写操作归入上传层，且该层缺省不小于归档请求模型 `evidence_blob` 字段的 `max_length`（`src/interfaces/api/strategic_archive.py:59`）加 JSON 封装开销）与幽灵端口清零守护（`resolve("api_security_service")`、`resolve("rate_limiter")`、`resolve("injection_detector")` 成功）与「链路接线断言清单」逐项锁定（归属 Task 8、Task 9、Task 10 的三条由对应任务的测试文件承载，本 Subtask 复核其存在）
- [x] Subtask 11.6: 实现新增模块间的循环依赖检测——以 AST 提取本 Story 新增源码模块（两个端口、三个值对象、路由策略、异常族、配置、三个实现、`auth_context.py`、`api_gateway.py`）的模块级 import，限定在这些模块构成的有向图上做深度优先判环（代码审查后清单由 13 个扩至 16 个：补 `api_security_service.py`、`api_security_result.py`、`base_exceptions.py` 三个改动模块——Subtask 11.8）；不引入新工具（ruff 的 `E` 规则与 isort 分别只管空白/行宽与 import 顺序，不具备循环依赖检测能力；既有 import-linter 五条契约只约束层间方向，守卫不到层内成环）
- [x] Subtask 11.7: 运行完整测试套件并生成报告
- [x] Subtask 11.8: 🧭 审查修订 R2（代码审查 Round 2，2026-12-07）— `_NEW_MODULES` 补两个本 Story 改动的模块（`src/domain/ports/api_security_service.py`、`src/domain/value_objects/api_security_result.py`，13 → 15）：标准库依赖、`JWTService` 零引用与循环依赖守护自此覆盖它们（文件 49 → 53 用例）。Round 4（代码审查）：再补 `src/domain/exceptions/base_exceptions.py`（Round 3 改动了共享脱敏正则，清单同样应覆盖改动的模块；15 → 16，文件 55 用例）

**完成标准/Definition of Done:**
- [x] 所有架构/约束测试通过（`test_arch_api_gateway.py` 49 用例；代码审查 Round 2 补两个模块后为 53 用例，Round 4 再补一个后为 55 用例）
- [x] 测试输出清晰的合规报告（按五个验证面分类；每条断言失败即报出漂移集合与违例文件行）
- [x] 任何违规都会导致测试失败（九项变异实证——见实施记录）
- [x] 循环依赖检测不引入额外工具（AST 判环 `_find_cycle` 写在架构测试内，含判别力自检）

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

- [x] Subtask 12.1: 入口链性能与并发集成用例（`tests/integration/test_integration_api_gateway.py`）：200 次已认证请求访问 `GET /api/v1/auth/me` 的入口链耗时 P95 < 50 ms（阈值按 `SISYS_TEST_PARALLELISM` 缩放）；100 路并发全部 200；连接无泄漏的可观测断言（在 teardown 的 `await close()` 之前做）——redis-py 5.3.1 的异步连接池没有公开的在用计数，改用公开接口做行为断言：压测结束后从同一连接池连续取 `max_connections` 个连接全部成功（在用数必为 0——池耗尽时 `get_connection` 立即抛 `Too many connections`），随即全部归还；PG 连接池的检出数回到用例开始前的基线（SQLAlchemy `QueuePool.checkedout()`——本仓 PG 引擎由 `create_async_engine` 创建，`postgresql_manager.py:82`；从组合根解析 `postgresql_async_engine` 单例——即 `postgresql_connection_manager.get_client()`——取其 `.pool`）。Redis 连接池属于 `redis_connection_manager` 单例——用例 teardown 在共享事件循环上对其 `await close()` 后再清缓存（被驱逐的池不会随驱逐显式关闭，见「测试隔离约束」）。先红后绿。（这两个用例是装配完成后的测量门禁，不含新生产行为，放在收尾 Task 不属于「把实现 Task 的测试推迟」）
- [x] Subtask 12.2: 场景 1 — 验证 `src` 完成清单的逐项确认（可断言对象：Dev Notes「文件清单」里「待创建」的源码模块逐项存在且可导入，「待修改」的源码文件各含本 Story 的可断言标识——`composition_root.py` 有 `api_gateway_wiring` 的定义与网关端口的注册块、`api_app.py` 有 `ApiGatewayMiddleware` 的挂载、`interfaces/api/auth.py` 有对 `auth_context` 的 import、`document_upload.py` 有两处 `max_length=65536`、`jwt_service.py` 的 `_decode` 含 `issuer=` 与 `audience=`、`config/auth.py` 有 `load_auth_config`、`exception_handlers.py` 有 `build_domain_error_response`、`_code_ranges.py` 有 `"gateway"` 子域、`src/domain/ports/api_security_service.py` 有 `def evaluate` 且不含旧四方法、`src/domain/value_objects/api_security_result.py` 与 `src/domain/value_objects/__init__.py` 不再含 `AuthValidationResult`（后者另导出三个新值对象）、`src/domain/exceptions/__init__.py` 导出六类网关异常）
- [x] Subtask 12.3: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认（可断言对象：文件清单里的每个测试文件存在，四目录 `pytest --collect-only -q` 对本 Story 新增的测试文件收集数大于 0）
- [x] Subtask 12.4: 运行开发结束验收测试并确认通过；运行四目录全量回归（`pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6`）、`ruff check`、`mypy`、`lint-imports`
- [x] Subtask 12.5: 台账核销——`deferred-work.md` 的「7-3 立项前置清单」（L515）四条标注落档位置；`7-2-OD-8`（L467）、`7-2-DF3`（L461）、`7-2-DF15`（L479）三条就地加注处置结果（`7-2-OD-8` 的归宿即 7-3；另两条只加注与 7-3 交叠子项的处置结果，原归宿不变）；`stories/1-12-equilibrium-level-3-compliance.md:714-715` 就地加注「接口安全验证由 Story 7-3 承接完成」；`stories/7-2-rest-api-interface.md:84` 的「收口归 7-3」加注归宿改判，`:737` 的「多 worker 部署注记」加注承接结果；Task 0 登记的全部偏离条目补「已落档」注记
- [x] Subtask 12.6: 交付收口的范围边界登记复核（OD-6、OD-13、OD-17）——确认 Windows/macOS 安装包、k3s 运行环境、同族遗留各项已带触发条件登记
- [x] Subtask 12.7: 交付实机验收留痕复核——确认 Task 10 的实机验收记录已写入 Story；未验证项如实登记，不得以静态断言通过代替
- [x] Subtask 12.8: **提交门禁修复（2026-12-06，本 Story 交付物的分内修复）**——首次 `git commit` 被 pre-commit 拦下，三项失败：MyPy 43 处（钩子检查全部暂存 `.py`，含 tests——此前各 Task 的口径是 `mypy src/`，未覆盖 tests；43 处全部在本 Story 新增的测试文件）、Bandit B104 六处（`api_gateway.py` 的客户端地址回退哨兵 `"0.0.0.0"` 被按「绑定全部接口」判定——实为限流键与日志取值，非监听地址）、密钥检测七处（测试夹具里的假凭据、`.env` 引号形态样本与样本令牌——非真实凭据）。**修复**：MyPy 43 处逐处以类型收窄或写法调整消除——`re.search` 结果经「断言命中」的辅助函数取匹配对象、路由表遍历按 `APIRoute` 收窄、AST 解析函数返回 `ast.Module`、不可变性断言改仓内既有先例的 `setattr` 形态、中间件测试替身的四段重复 kwargs 替换收敛为可替换的 `get_metrics` 回调、Redis 客户端改仓内既有的 `async with` 写法；哨兵收敛为具名常量 `_UNSPECIFIED_CLIENT_ADDRESS`（`ipaddress.IPv4Address(0)`，取值逐字不变）；密钥检测七处按仓内既有约定（`tests/` 下 42 个文件的先例）加行内标注，其中 jwt.io 示例令牌（105 字符）与标注同行超出 128 列行宽，换成签名自洽的 80 字符样本令牌（经 PyJWT 回验）。**未做**：抑制注释、`nosec`、规则与阈值调整、`.secrets.baseline` 更新（该命令被会话权限策略拒绝，未绕过）。**连带发现**（登记 7-3-DF10，未改动依赖树）：`redis-om 0.3.5` 带入的 `types-redis 4.6.0` 存根按 PEP 561 遮蔽 `redis 5.3.1` 自带的内联类型，mypy 看不到 `Redis.aclose()`；`redis_om` 全仓零 import
- [x] Subtask 12.9: **测试收集告警清理（2026-12-06，合入后用户贴出并行回归的告警汇总）**——`tests/isolation.py:17` 的 `PytestCollectionWarning: cannot collect test class 'TestTenant' because it has a __init__ constructor (from: tests/integration/test_integration_api_gateway.py)`：`TestTenant` 是名字以 `Test` 开头的非测试 dataclass，本 Story 的集成测试文件是全仓唯一直接 `from tests.isolation import TestTenant` 的测试模块（既有测试都经 `tests/fixtures.py` 的夹具使用它）——pytest 按 `python_classes = Test*` 每次收集都尝试把它当测试类，并行回归时主进程与每个 worker 各收集一次，告警按收集次数重复。**修复**：`tests/isolation.py` 的 `TestTenant` 显式声明 `__test__ = False`（pytest 官方的「不参与收集」约定；不带注解的类属性不成为 dataclass 字段）。**验证**：修复前单独收集该文件 1 条告警、对照不直接引入它的既有集成文件 0 条；修复后该文件 0 条、14 用例收集数不变，四目录全量只收集 17003 用例、收集告警 0 条；`TestTenant` 仍为两字段 dataclass、实例可构造；共享基建改动的回归面——四目录全量回归（`-n 6`）17000 passed / 3 skipped / 0 failed（10 分 15 秒，整体覆盖率 94%），告警汇总段消失
- [x] Subtask 12.10: **CI 环境下的测试修复（2026-12-06，合入后 CI 的单元与集成两个作业失败 15 例，用户贴出日志；本地通过）**——两类，均为本 Story 新增测试对运行环境的隐含假设。**① 安装包单元测试 14 例**（`tests/unit/infrastructure/config/test_delivery_linux_installer.py`）：CI 的 job 容器把 `/tmp` 与 `/var/tmp` 挂成 tmpfs（runner 配置 `gitea-actions/gitea-runner-config` 的 `container.options`：`--tmpfs /tmp --tmpfs /var/tmp`；Docker 的 tmpfs 缺省带 `noexec`），行为断言的替身以「PATH 前置目录里的可执行脚本」承载，在 CI 上一律 `Permission denied`——替身全部失效后端口检测认为端口可用、服务器地址回退成容器地址、路由与网络核对不触发。**复现**：本机以 CI 同款镜像（`dependency:l2-latest`）加 `--tmpfs /tmp` 运行该文件 → 同样的 14 例失败（14 failed / 87 passed），不加则 101 绿。**修复**：替身改为 shell 函数（fixture 写 `stubs.sh`，`_source` 先于加载副本 `source`；函数优先于 PATH 查找，命令替换、管道与 `( … ) &` 子 shell 均继承；函数体内的 `exit` / `exec` 改为 `return` / 直接调用）——事先核对安装脚本对这些命令的全部调用形态（`command -v`、`$(…)`、`< <(…)`、管道、子 shell 均认函数；无 `command <名>`、`which`、`bash -c`、`nohup` 包裹）。**② 网关集成 1 例**（`test_store_outage_fails_closed_then_recovers_without_rebuild`）：用例只改写 `REDIS_PORT`，隐含假设「配置里的 Redis 主机是本机地址」——CI 的 Redis 主机是 `host.docker.internal`（宿主网关 `172.17.0.1`），应用去连宿主上的端口，而模拟恢复的 TCP 转发器只能在测试进程内监听 → 恢复后仍 503。**复现**：本地以 `REDIS_HOST=172.17.0.1`（非回环的本机地址）运行 → 同签名失败。**修复**：切换存储地址时显式同时设置 `REDIS_HOST=127.0.0.1`（与验收文件「限流存储指向未监听端口」步骤的既有写法一致）。**同类排查**：本 Story 其余新增测试没有可执行替身、没有 Redis 主机假设（验收文件的对应步骤当时已同时设置两键）。**未改动**：runner 配置、CI 工作流、安装脚本与源码
- [x] Subtask 12.11: **CI 验收作业失败的根因修复（2026-12-06 定位与修复、2026-12-07 提交，推送 `89d63880` 后 CI 的单元与集成作业通过——验收作业配置了 `needs: [unit-tests, integration-tests]`，其得以运行即前两者通过；验收作业失败一例，用户贴出日志）**——失败场景为本 Story 的收尾验收「测试完成清单逐项确认」（`test_test_completion_checklist`）：它另起 pytest 子进程做 `--collect-only`，子进程启动即崩溃 `FileNotFoundError: [Errno 2] No such file or directory: '/dev/null'`（pytest 的 fd 捕获要打开它）。**定位**：单独运行该验收文件不复现（CI 同款容器内 30 场景全绿）→ 在与 CI 验收作业一致的容器里（同款镜像、root + 特权、`/tmp` 与 `/var/tmp` 为 noexec tmpfs、服务经宿主网关、挂 docker.sock 与模型缓存）跑整个 `tests/acceptance` 复现：作业开始约 63 秒后 `/dev/null` 消失，结束时被后续进程重建成 0 字节普通文件；带用例时间线的第二次运行把缺失标记的首次出现定位在 `test_acceptance_document_parse_extended.py::test_ac8_unsupported_mime` 的 teardown；最小复现——只跑该场景，跑完 `/dev/null` 即被删除。**根因（存量，Story 2-2b，提交 `df4e3852`）**：该场景把 `"/dev/null"` 写进 `context["temp_path"]`，context 夹具在 teardown 时以 `_cleanup(temp_path)` 执行 `os.unlink`——本地非 root 删除失败被 `except OSError` 吞掉，CI 的 job 容器是 root + 特权模式，删除成功。此前没有验收用例在 `/dev/null` 缺失后另起 pytest 子进程，故一直未被察觉；本 Story 的收尾场景是第一个（它如实暴露了存量缺陷，自身不改）。**修复**（只改该验收文件）：场景样本改用系统临时目录下的空文件；`_cleanup` 加范围守卫——只清理位于 `tempfile.gettempdir()` 之下的文件（`os.path.commonpath` 判定），使清理函数在构造上不可能删到系统文件。**同类排查**：全仓把 `/dev/null` 当路径的另有 `tests/contracts/test_port_contract_document_parser.py:110`（只读、不清理，无害）；`test_acceptance_document_parse.py:109` 与 `test_acceptance_ocr.py:42` 的同名 `_cleanup` 同样没有范围限制，但两份文件没有把临时目录之外的路径写入 `temp_path` 的步骤——未改动，登记 7-3-DF11。**未改动**：CI 工作流、runner 配置与源码

**完成标准/Definition of Done:**
- [x] `src` 完成清单已逐项验证确认（场景「源码完成清单逐项确认」：13 个待创建模块存在且可导入、12 项待修改源码标识逐项成立）
- [x] `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单已逐项验证确认（场景「测试完成清单逐项确认」：31 个测试文件存在、20 个新增测试模块逐文件收集数 > 0）
- [x] 开发结束验收测试通过（29 场景 + 对账用例；四目录全量回归 16980 passed / 2 skipped——跳过者为外部真实端点与真实 LLM 的环境门控用例）
- [x] Story 可进入 `done`——外部条件已满足：代码审查（C1~C5 循环五轮）于 2026-12-08 收敛，状态由 `review` 流转为 `done`（收敛声明见 Review Findings「Round 5 收敛终审」）；AC-12 的实机验收已完成并留痕（Subtask 10.17，2026-12-06）。开发侧 Task 0–12 已完成，遗留动作见「Dev Story 实施记录」末尾

---

## 📝 Dev Notes 开发笔记

### 相关架构模式和约束 Architecture Patterns & Constraints

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md) - §3.5 决策 5 (ADR-010)、§13.5（规划的四中间件，L2143-2148）；[`interface-design.md`](../../../docs/architecture/interface-design.md) §8.3（L1505-1512）；[`arch-appendix.md`](../../../docs/architecture/arch-appendix.md) §28.6.1（渗透测试清单，L2258-2283）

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
| **DC-4 Redis Lua 令牌桶、三层桶、fail-closed（选中）** | 原子「校验并消费」、跨 worker 一致；IP 层约束单来源总量，认证端点层防暴力尝试，用户层约束单账号（标准档；分片上传路由另取分片上传档）；账号级锁定由应用既有机制承担，地址级限流是补充；存储不可达时不静默放行 | 每个受保护请求增加 2 次 Redis 往返（匿名层一次、用户层一次）；Redis 不可达时除存活探测与指标端点外全部 503；按客户端地址的两层在出口 NAT 之后合并计数 | ✅ 8/10 |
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
| **DC-16 请求体上限三层、分块请求一律 411（选中）** | 上传层对齐非分片单文件上传的既有边界，批量层按应用实际可处理的量收口；网关上限是上传处理器把分片读入内存之前唯一的防线；本仓客户端都发 `Content-Length`，411 的兼容代价近零 | 多两个配置键；批量单请求由名义的 20 GB 收至 512 MiB（OD-21）；必须以分块方式上传的客户端会被拒（届时在边缘缓冲，OD-20） | ✅ 8/10 |
| 备选 A：只查 `Content-Length`，放行分块请求 | 规则最少 | 带 `Transfer-Encoding` 即可绕过上限 | 2/10 |
| 备选 B：读取并计数请求体字节 | 分块请求也能限长 | 须在中间件内消费请求体并自行重放给下游，复杂且易出错 | 3/10 |
| **DC-17 可信代理缺省只含回环、安装包显式信任 Traefik 的固定地址（选中）** | 与业界的「可信代理名单」口径一致；内网客户端身份正确；名单错配时回退并告警 | 经反向代理的部署必须显式配置；安装包需要固定网段与静态地址；可信回环以「回环对端是会清理转发头的反向代理」为前提——不满足的形态须置空名单 | ✅ 9/10 |
| 备选：缺省信任全部内网段 | 部署零配置 | 安装包拓扑下全部内网客户端坍缩为 Traefik 容器地址——IP 层限流与登录限流对全体用户合并计数 | 2/10 |
| **DC-18 安装包以一次性迁移服务初始化数据库 schema（选中，审查 Round 1 新增·未追认）** | 安装后应用真正可用（登录等数据库端点返回业务结果而非 500）；迁移只跑一次、可重入（alembic 版本表）；复用镜像内的 alembic（以 `python -m alembic` 运行）与入口脚本的带参路径 | 镜像多一个目录、compose 多一个服务；迁移失败会阻断应用启动并使安装脚本以可读错误退出（属预期） | ✅ 8/10 |
| 备选 A：登记留项 | 本 Story 不扩面 | 交付形态仍然「健康但不可用」 | 2/10 |
| 备选 B：应用启动时自动迁移 | 不增加服务 | 多副本并发迁移、启动与 schema 演进职责耦合 | 3/10 |
| **DC-19 安装包基础设施端口只绑宿主回环、Traefik 对外端口绑 IPv4（选中，审查 Round 1 新增·未追认）** | 持有令牌吊销与限流状态的 Redis 不再对内网开放；改动只是端口映射前缀；IPv4-only 入口避免 IPv6 入站被改写来源后绕过限流与指标限源 | 运维访问基础设施组件须经 SSH 隧道；IPv6 客户端不可达 | ✅ 8/10 |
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
9. **审查周期新增（文档审查 Round 1 与 Round 5 调研发现，未追认——不构成用户裁定）**：下列四项是交付形态「首次运行真实应用」过程中新发现的存量缺口与配套改动，超出立项时向用户摆明的清单（当时列的是环境变量名、RabbitMQ、运行用户、k3s 合并后崩溃四项）。**用户裁定（2026-12-04）：不予追认，范围保持不变**——四项留在本 Story 内、照本文本执行，但不记为用户裁定；日后如决定移除，撤回对应改动与断言即可——
   - ① 安装包补数据库 schema 迁移（镜像打入 alembic 目录 + compose 一次性迁移服务，Task 10 循环 D，DC-18）：REST 启动不建表，镜像里也没有迁移脚本——不补则安装后除健康检查外全部数据库端点 500。
   - ② 安装包基础设施端口只绑宿主回环、Traefik 对外端口绑 IPv4（Task 10 循环 B，DC-19）：Redis 无密码且持有令牌吊销与限流状态，却发布在全部网卡——内网任意主机删键即可让限流失效、已吊销令牌复活。
   - ③ 安装脚本端口避让函数的三处硬伤与一处潜伏缺陷的修复（Task 10 循环 C，文档审查 Round 5 发现）：`:361` 把字面区间当 nameref 目标、`:364` 在 nameref 上取到变量名、`:379` 的 `eval` 展开成 `80=82`——首次调用即中止，安装走不到写 `.env`；另有一处潜伏缺陷——`pipefail` 下 `ss` 接 `grep -q` 提前退出，端口被误判为空闲。不修则 AC-12 的实机安装无法进行。
   - ④ 安装包应用服务补 `REDIS_MAX_CONNECTIONS=512`（Task 10 循环 A，文档审查 Round 5 发现）：网关下每个在途请求占一条 Redis 连接，应用缺省上限 100 低于 IP 层突发 200 与上传档突发 400——不补则超出 100 路的在途请求以 503 收场。
10. **实机验收与实机暴露缺陷的处置（2026-12-06，用户逐项裁定）**：① 实机验收改在本开发机（WSL2）执行——原「须在独立主机或虚拟机上进行」的约束不再适用（安装脚本并不写 systemd，该表述有误）；应用镜像本地构建并以新标签 `7-3-acceptance` 推送 Harbor；② 安装包 compose 的四处阻塞缺陷（MinIO 非法启动参数、Neo4j 无效设置、两处健康检查用了镜像内没有的工具）在本 Story 内修复并重跑验收；③ MinIO 镜像自 Docker Hub 下架——compose 与拉取清单改引用 Harbor 名；④ 安装脚本失败分支的诊断输出有误导——不动，登记；⑤ 入口端口非 443 时 HTTP→HTTPS 跳转的 Location 不带端口——不修，登记已知限制；⑥ 端口占用检测探测不到 hostPort / iptables 型占用——登记为遗留；⑦ 重跑方式——清理后全新安装。Traefik 静态地址与网关拒绝日志两处为本 Story 自身引入的缺陷，随①–②一并修复（分内之事，未另行裁定）

**设计要点（实现须遵守）：**
- **阶段顺序**：`evaluate` 内「路由策略判定 → 路径规范性 → 请求体上限 → 注入检测 → 匿名层限流 → 认证 → 用户层限流 → 角色路由」；请求行与请求头的体量判定在接口层适配器、先于 `evaluate`；纯计算先于存储往返；顺序以调用断言锁定
- **「透传」的含义**：只表示路由不要求认证。登录、刷新、登出与文档路由照常经过路径规范性、请求体上限、注入检测与匿名层限流；只有 `health` 与 `metrics` 两条规则豁免这些阶段
- **健康检查与指标端点豁免**：只做路由策略判定（指标端点另做来源网络判定），不触达限流器、注入检测器与认证——探活与可观测性永不因依赖故障失败；依据是这两个处理器不消费查询串与请求头。指标端点豁免限流后内网可无节制抓取（每次请求全量渲染指标），属已知取舍
- **认证结果复用**：`authenticate(token)` ≡ 共享闭包 `get_current_user(token=token)` 的显式实参调用（闭包体零改动）。Bearer 提取复用路由级的同一实现（`request.headers.get("Authorization")` + `fastapi.security.utils.get_authorization_scheme_param`），网关与路由级看到的令牌串逐字节相同——否则复用不命中，每请求两次校验
- **认证异常透传**：`authenticate` 抛出的领域异常对象原样上抛并渲染——Redis 不可达时的 401/503 形态由认证依赖决定，随 Story 91-3 自动演进。「每请求恰一次」只对受保护端点成立：登录与刷新的处理器自身各调用一次 `verify_token`（`auth.py:258`、`:291`）
- **客户端地址**：可信代理缺省只含回环地址；解析规则见 AC-6——转发链取全部头值、逗号拼接切分、每项剥离首尾空白再解析（多级链是「逗号 + 空格」形态，不剥离则整链回退、全部经代理的客户端坍缩）；整链不可信时按 `0.0.0.0` 处理而不是取直连对端（对端是代理地址，落在内网白名单里，会让指标端点被此类请求读取）。REST 启动命令带 `--no-proxy-headers`——uvicorn 自带的代理头处理（缺省只信 `127.0.0.1`、按最左地址改写对端；`FORWARDED_ALLOW_IPS=*` 时可伪造）与网关解析不得叠加，解析只在一处实现。可信回环的前提是回环对端是会清理客户端转发头的反向代理——应用端口直接暴露、同机进程可直连或 rootless 端口转发的形态须把 `GATEWAY_TRUSTED_PROXIES` 置空。经反向代理到达而不配置代理地址时，转发头被整体忽略、全部客户端坍缩为代理地址——安装包因此显式配置 Traefik 的固定地址，并把对外端口绑在 IPv4 上（DC-17、DC-19）
- **时间**：限流器的「当前时间」经构造参数注入；脚本内时间由调用方传入；流逝时间钳制为非负，已存时间戳只增不减
- **原子性与数值表示**：令牌桶的「读 → 补 → 判 → 扣 → 写」在一个脚本内完成；脚本只回复整数与字符串（Redis 把 Lua number 回复截成整数）；桶状态以显式格式化的字符串保存与读回——令牌余量为整数（`%d`）、上次补充时刻为带微秒的秒数（`%.17g`），不用 Lua 的 `tostring`（只保留 14 位有效数字，微秒级时间戳会丢精度）；令牌比较与取整在整数微秒域进行（令牌按整补充，不足一个令牌的时间余量留在时间戳里；补充触及容量时时间基准对齐到当前时刻）；禁止 Python 侧「先读后写」
- **往返次数**：匿名请求 1 次（匿名层）、已认证请求 2 次（匿名层 + 用户层）限流往返；登录与刷新 1 次（认证端点层）——可接受；本 Story 不做跨层合并
- **配额口径**：登录与刷新只消耗认证端点层桶（同一客户端地址、配额更严，IP 层对它们是多余的一跳）。用户层分标准档与分片上传档：标准档每分钟 300、突发 100（持续 5 个令牌/秒）；分片上传档每分钟 1200、突发 400（持续 20 个令牌/秒）——**只用于分片上传路由**（`PUT /api/v1/documents/chunked/**`），且该路由的匿名层（`ip_upload:` 桶）也取这组数值：10 MiB 分片在 1 Gbps 链路上约 12 片/秒，IP 层缺省的持续 10 个/秒与标准档的 5 个/秒都会卡住连续的分片；而 IP 层缺省的突发 200 小于上传档的 400，单来源客户端触达不到上传档。单文件上传、批量上传与归档是最重的单请求操作（一个 1 字节的合法文件就会触发对象存储落盘、数据库写入与事件发布），不享受更宽的配额——取标准档。按客户端地址的两层在出口 NAT 之后合并计数（登录风暴：突发 10 次后每 3 秒 1 个）——安装包在 compose 暴露四键调节。账号级锁定由应用既有机制承担（`MAX_LOGIN_ATTEMPTS`），网关的地址级限流是补充而非替代；更快的链路或并发分片的客户端按 `Retry-After` 退避
- **请求体上限**：三层上限只依据 `Content-Length` 判定，不读取请求体；带 `Transfer-Encoding` 头、或声明长度无法解析为非负整数的请求在非豁免路由上一律 411——不论是否同时声明了 `Content-Length`（`Transfer-Encoding` 生效时声明长度不可信；uvicorn 的 h11 实现会把两头并存的请求放行到应用，httptools 实现才在解析层拒绝），判定只看该头是否存在、不解析其取值。长度只能在读取中得知，而上传处理器把整个分片读进内存后才判大小（`document_upload.py` 的 `await part.read()`），网关上限是唯一的读前防线。本仓客户端（CLI、集成脚本、multipart 上传器）都发 `Content-Length`。在边缘把分块请求缓冲成定长（Traefik `buffering` 中间件）归交付加固专项（OD-20）
- **三层上限的取值依据**：上传层对齐非分片单文件上传的既有边界 `SINGLE_UPLOAD_THRESHOLD`（100 MiB，更大的文件走分片接口）加 1 MiB 封装开销；批量层取 512 MiB——应用名义上限是 20 GB，但批量端点把每个文件整体读入内存（`document_upload.py:230`），超过 1 MiB 的表单文件先落盘到 `/tmp` 再被读入，单请求的内存峰值约为最大的单个文件加全部不超过 1 MiB 的小文件之和（Starlette 对不超过 1 MiB 的表单文件不落盘——全由小文件组成的请求，内存峰值约为请求体大小）、`/tmp` 占用约为请求体中大文件部分的两倍（处理器另写一份 `NamedTemporaryFile`，`document_upload.py:238-240`）；容器内存上限 4 GiB，512 MiB 给 4~5 路并发留出余量。三层上限都是**单请求**上限——不约束并发（同一账号并发发送多个大请求的总内存、总 `/tmp` 占用不受网关约束，OD-21），也不约束解析后的堆内存：上传与批量端点的 `metadata` 表单字段没有长度上限时，一个远小于字节上限的 JSON 列表解析后就能放大一个数量级（实测 32 MiB → 413 MiB）——所以除字节上限外，该字段另设 `Form(max_length=65536)`（Task 7 循环 E）。网关按应用实际可处理的量收口（DC-16、OD-21）
- **体量上限**：请求行 ≤ 8 KiB、请求头 ≤ 100 个且合计 ≤ 16 KiB（接口层模块常量）——uvicorn `[standard]` extra 带的 httptools（以及 h11 实现）对请求行与请求头没有长度上限，限流之前的正则检测必须先过这道 O(1) 关口；它保护的是正则与下游，不保护解析内存。线性锁以单目标上限 16 KiB 设防并断言最小耗时之比（见 AC-5）
- **中间件实现纪律**：沿用既有两个中间件的 `BaseHTTPMiddleware` 形态（官方文档列出的限制是 contextvars 变更不能向上传播并建议纯 ASGI——本中间件恰是「在 `call_next` 之前设置、向下游传播」，不受该限制；为与另两个中间件一致不另起形态）。不读取请求体（读尽请求体会使下游拿到空体）；认证结果在 `call_next` 之前经 `ContextVar` 发布（下游在子任务运行，之后设置的值不会向下传播），`finally` 中还原；`try/except` 只包裹请求适配与 `evaluate()`，`call_next()` 放外侧的 `try/finally`——下游未捕获的异常原样上抛，由 `ServerErrorMiddleware` 渲染（该 500 不经网关与 `ExceptionContextMiddleware`，因而不带安全头与 `X-Request-ID`——既有行为）；`request_id` 取自 `request.state`（外层中间件写入，缺失时取 `"unknown"`），`X-Request-ID` 由外层中间件统一追加
- **日志与隐私**：拒绝日志含 `request_id`、异常码、方法、路径、客户端地址与阶段（阶段取 `context.stage`，异常不带时按 401 认证、429 限流、404 文档关闭、503 限流存储四类取固定值——见 Task 7 循环 C）；取自请求的三个字段（请求 ID、路径、证据）截断后加引号输出，引号内转义反斜杠、双引号与控制字符——`X-Request-ID` 与解码后的路径都可能带空格，不加引号就能在单行里伪造出别的字段；注入命中另带 `rule`（特征级标识）与 `evidence`（至多 200 字符的证据片段——经 URL 敏感参数脱敏，凭据类参数名集合与共享脱敏正则同源、覆盖行首形态）；不含令牌、Cookie、`Authorization` 值与完整请求头；客户端地址转义控制字符
- **失败语义**：限流存储不可达 → `ServiceUnavailableError`（fail-closed）——认证本就硬依赖 Redis（吊销校验），网关只是把此时的 401 换成更诚实的 503；网关服务自身的非领域异常 → ERROR 日志 + 统一 500 形态
- **入口脚本**：三条路径互斥——带参 `exec "$@"`（k8s 的 command 覆盖、安装包的迁移服务与调试入口）；`SISYS_ENTRYPOINT_MODE=placeholder` 启动占位服务；缺省启动 REST。REST 必须用 `/app/.venv/bin/python -m uvicorn`——`src` 未装入虚拟环境，只有 `python -m` 才把工作目录 `/app` 放进 `sys.path`。其他取值一律报错退出，不做任何猜测
- **同一次提交**：`scripts/entrypoint.sh`、`deploy/docker/dockerfile.app`、k3s base 清单（占位模式环境变量 + 探针路径）、Linux 安装包的 compose 与脚本必须在同一提交内落地——dev 自动同步约 15–20 分钟。新清单先到不会卡滚（占位镜像对任意路径返回 200）；新镜像先到而清单未到则会崩
- **k3s 占位模式的移除触发条件**：集群具备应用的依赖服务与 Secret 之日（k3s 运行环境专项），删除 `base/deployment.yaml` 的 `SISYS_ENTRYPOINT_MODE=placeholder`——断言锚定该行注释，删除即红，提醒同步更新断言；届时 `GATEWAY_TRUSTED_PROXIES` 须指向入口控制器的地址段（OD-13）
- **令牌校验顺序**：规范编码 → 验签（算法集为配置的单个算法）→ `iss`/`aud`/过期 → 头 `typ` 与 `aud` 存在性 → refresh 类型互斥。后两步排在 `jwt.decode` 之后，不打乱「恰一次 decode」的断言；`typ` 只接受 `at+jwt`（RFC 9068 另允许 `application/at+jwt`——本仓唯一签发方固定签发 `at+jwt`，不放宽）；`aud` 存在性校验在 `_decode` 内统一完成，四个调用方一致
- **配置校验的校验集**：`load_auth_config()` 以 `AuthConfig.validate()` 的全部校验项为准——`auth_service` 工厂本就消费口令策略，因口令策略拒绝构造认证服务不是职责错位（职责错位的是让 `JWTService` 去校验口令策略，见 DC-11 备选 B）
- **安装脚本的 `.env` 语义**：`.env` 已存在时只补缺失键（键不存在或取值为空）、不覆盖既有值，补缺后重新读取再导出与打印——`install.sh` 开头的 `set -euo pipefail` 会让任一步失败立即中止，失败后重跑是常态，重新生成数据库密码会让它与已初始化的数据目录永久失配；`docker compose … up -d` 失败不得被 `set -e` 静默吞掉，须核对迁移容器退出码并给出可读的错误。应用运行中再次执行 `install.sh` 会被幂等检查直接返回——迁移的重跑靠 `docker compose … up -d`
- **多 worker 部署注记（承接 7-2 `:737`）**：网关的限流计数跨 worker 一致（Redis）；应用内的 per-plan 锁仍是进程内有效——多 worker 部署时同一规划并发生成的互斥不跨进程，归宿 BLM 长驻专项（`7-2-DF4`）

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
| `MINIO_HOST` / `MINIO_API_PORT` / `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | `sisys-minio` / `9000` / `${MINIO_ROOT_USER:-sisysadmin}` / `${MINIO_ROOT_PASSWORD}` |
| `NEO4J_HOST` / `NEO4J_BOLT_PORT` / `NEO4J_USERNAME` / `NEO4J_PASSWORD` | `sisys-neo4j` / `7687` / `neo4j` / `${NEO4J_PASSWORD}` |
| `RABBITMQ_HOST` / `RABBITMQ_PORT` / `RABBITMQ_USERNAME` / `RABBITMQ_PASSWORD` | `sisys-rabbitmq` / `5672` / `${RABBITMQ_USERNAME}` / `${RABBITMQ_PASSWORD}`（安装脚本生成） |
| `JWT_SECRET_KEY` / `JWT_ISSUER` / `JWT_AUDIENCE` | `${JWT_SECRET_KEY}`（安装脚本生成，不少于 32 字符）/ `sisys` / `sisys-api` |
| `GATEWAY_TRUSTED_PROXIES` | `${SISYS_TRAEFIK_IP:-172.31.250.250}/32` |
| `GATEWAY_DOCS_ENABLED` | `${GATEWAY_DOCS_ENABLED:-false}` |
| `REDIS_MAX_CONNECTIONS` | `512`（网关下每个在途请求占一条 Redis 连接；应用缺省上限 100 低于 IP 层突发 200 与上传档突发 400——超出的请求会以 `rate_limiter_store` 的 503 收场） |
| `GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE` / `_IP_BURST` / `_AUTH_REQUESTS_PER_MINUTE` / `_AUTH_BURST` | `${GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE:-600}` / `${GATEWAY_RATE_LIMIT_IP_BURST:-200}` / `${GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE:-20}` / `${GATEWAY_RATE_LIMIT_AUTH_BURST:-10}`（出口 NAT 之后多个用户合并计数，运维可调） |
| `TZ`（容器时区——非应用配置键，保留现状） | `Asia/Shanghai` |

映射表以各配置类实际读取的键为准（根目录 `.env.example` 是全量键清单）。未列入映射表的键（`RABBITMQ_VHOST`、`NEO4J_DATABASE`、`REDIS_PASSWORD`/`REDIS_DB`、其余连接池参数、`QDRANT_API_KEY`、`EMBEDDING_API_URL` 等）走应用缺省，其缺省与 compose 内服务一致。REST 启动的硬依赖只有两项：`JWT_SECRET_KEY`（应用工厂构造期即解析 `auth_service`，本 Story 后 fail-fast）与 RabbitMQ（启动期首连失败即退出）——其余存储为懒连接。实机发现缺项时补入本表与静态断言，不在 compose 里靠应用侧缺省值蒙混。

**安装包网络与端口形态**

| 项 | 取值 |
|----|------|
| `sisys-network` | `ipam` 子网 `${SISYS_NETWORK_SUBNET:-172.31.250.0/24}`、`enable_ipv6: false`、`name: sisys-network`——缺省取值避开常见的企业网段（10/8、192.168/16）；Docker 默认地址池的官方口径未取得原文，不作为选段依据，一律以安装脚本的核对结果为准（在 `.env` 的值解析之后、`up -d` 之前执行——两个值到 `setup_env_file()` 才定）：核对该网段与宿主现有路由不重叠——先处理本项目自己的残留网络：以 `sudo docker network inspect` 查 `sisys-network`（沿用脚本既有的 `sudo docker` 惯例——新装 Docker 的同一会话里当前用户尚未生效于 docker 组，裸 `docker` 无权访问套接字，查询失败会被误判为网络不存在）：成功时从 `IPAM.Config[0].Subnet` 取子网，从 `Options` 的 `com.docker.network.bridge.name` 取网桥名（模板写成 `{{with index .Options "com.docker.network.bridge.name"}}{{.}}{{end}}`，缺键时不取值），该项为空时按 Docker 的默认规则拼 `br-<网络 Id 的前 12 位>`（compose 创建的本项目网络就是这一形态）；子网等于 `SISYS_NETWORK_SUBNET` 则记下该网桥名（上一次 `up -d` 失败后网络仍在，重跑不得被自己的旧网络判为重叠），子网不等则 `error_exit` 并提示先执行 `docker compose … down`；再以 `ip -o -4 route show` 列出的 IPv4 路由逐条判定——`default` 行、无前缀长度的单条主机路由与属于上述自有网桥的行跳过，其余路由与本网段做相交判定（本网段网络地址与对方掩码按位与后等于对方网络地址，或对方网络地址与本网段掩码按位与后等于本网段网络地址——任一成立即相交；纯 bash 整数运算）；相交即 `error_exit` 并提示改用其他网段（不告警后继续——`up -d` 会以更难读的错误失败）；`ip` 或 `docker` 命令不可用时跳过该项并告警 |
| Traefik | 静态 `ipv4_address` `${SISYS_TRAEFIK_IP:-172.31.250.250}`（缺省值由 `.2` 改为网段高位——低位静态地址会被先启动的容器动态占用，Subtask 10.18）；对外发布绑定 IPv4——`0.0.0.0:${TRAEFIK_HTTP_PORT:-80}`、`0.0.0.0:${TRAEFIK_HTTPS_PORT:-443}`（不限定地址时 Docker 同时监听 `[::]`，IPv6 入站转入 IPv4-only 网络后来源会被改写成网桥网关地址：全部 IPv6 客户端坍缩进同一个限流桶，且该地址落在指标端点的内网白名单里）；健康检查 `traefik healthcheck --ping` |
| 应用 | 不发布端口；只信任 `${SISYS_TRAEFIK_IP}` 发来的 `X-Forwarded-For` |
| 基础设施 | Redis、PostgreSQL、Qdrant、MinIO 及 Console、Neo4j 的端口映射绑定 `127.0.0.1`；RabbitMQ 不映射——运维访问经 SSH 隧道 |
| 迁移 | `sisys-migrate` 一次性容器（应用镜像 + `/app/.venv/bin/python -m alembic … upgrade head`，经入口脚本的带参路径执行，`working_dir: /app`——与 `python -m uvicorn` 同理，只有 `python -m` 才把当前工作目录 `/app` 放进 `sys.path`，而 `alembic.ini` 里的 `script_location` 也是相对当前工作目录解析的），应用在其成功结束后启动；幂等重装时该容器会再次启动并跑到 `upgrade head`，alembic 版本表保证不重复应用 |
| 地址预检 | `SISYS_TRAEFIK_IP` 须落在 `SISYS_NETWORK_SUBNET` 内且不是网关地址（`.1`）或广播地址——改了网段而忘了改 Traefik 地址时容器起不来；由安装脚本在 `.env` 的值解析之后、`up -d` 之前核对 |

**Linux 安装包实机验收清单（Task 10.17；原定在独立主机或虚拟机上执行，按用户裁定第 10 条在本开发机执行并留痕）**

1. 前置：可拉取包含本 Story 改动的应用镜像（CI 构建的 dev 标签）——`.env` 的 `SISYS_REGISTRY`/`SISYS_IMAGE_PREFIX`/`SISYS_IMAGE_TAG` 指向可达的仓库与标签（`install.sh` 的 `setup_env_file()` 对已存在的 `.env` 只补缺失键、不覆盖既有值）。
2. 执行 `install.sh` 至完成；记录全部长驻容器的健康状态（含 `sisys-rabbitmq`、`sisys-traefik`）与 `sisys-migrate` 的退出码（应为 0）。迁移失败时安装脚本应打印迁移日志并以非零码退出，而不是静默中止。
3. 在安装主机上：`curl -k --resolve "${SISYS_HOST}:${TRAEFIK_HTTPS_PORT}:${SERVER_IP}" "https://${SISYS_HOST}:${TRAEFIK_HTTPS_PORT}/api/v1/system/health"` → 200。证书是 Traefik 在未提供证书时自动生成的默认证书——以实测的 `curl -k` 结果为准（官方文档未写明其有效期，不引用具体天数）。企业客户端访问需要 `SISYS_HOST` 可解析（DNS 或 hosts 记录）。
4. 端口暴露：`sudo docker port sisys-app` → 无输出且退出码 0（应用端口未映射到宿主；代码审查 Round 1 起不用 `curl` 探 8080——宿主上其他服务可能恰好占用）；以 IPv6 地址访问主机的 Traefik 端口 → 连接被拒（只提供 IPv4 入口）；条件允许时从另一台主机探测 Redis、PostgreSQL 等基础设施端口 → 不可达（只绑回环）。
5. 经 Traefik 的网关行为：无令牌访问受保护端点 → 401 + `EXCEPTION_205`；超配额请求 → 429 + `Retry-After`；两个不同内网地址的客户端各自独立计数。**转发头不可被客户端伪造**——以限流桶为判据：经 Traefik 以不存在的账号连发登录请求直到 429（认证端点层缺省突发 10），随后用同一条循环脚本立即每次换一个不同的伪造 `X-Forwarded-For`（如 `10.9.9.1`、`10.9.9.2`……）再发 3 次 → 仍为 429（判别条件是累计间隔：令牌自最后一条被放行的请求起每 3 秒回补 1 个，从该请求到第 3 条伪造请求须不足 3 秒——循环脚本连续发出即可，不要逐条手敲；累计超过 3 秒时即使实现正确也会得到 401，不构成反证）（伪造的地址没有产生新桶，说明 Traefik 没有把客户端自带的转发头传给应用；Traefik 对不受信来源自带转发头的处理方式官方未写明，以实测为准——若在累计间隔不足 3 秒的前提下恢复为 401，须在 Traefik 路由上追加删除该头的中间件后重新验收）。不能用「伪造白名单内网地址后访问指标端点」来判别：测试主机本身就在内网，无论 Traefik 是否覆写该头，结果都是 200。数据库链路：以不存在的账号登录 → 401 + `EXCEPTION_205`。管理员账号的初始化路径当前不存在（OD-17），真实登录链无法验证时如实记录。
6. 记录 REST 进程的启动耗时、空载内存与内存占用，回写应用容器的 `start_period` 与安装脚本的健康等待时长。
7. `verify_install.sh` 退出码为 0。
8. 幂等与重跑：应用运行中再次执行 `install.sh` → 幂等检查按「八个长驻容器在运行且健康」判定，全部健康时打印「已是最新状态」并以 0 退出，`.env` 与容器不变（代码审查 Round 3 起；此前只看应用在运行即返回 0）；随后执行 `sudo docker compose -f … up -d` → `sisys-migrate` 重跑后退出码为 0，应用保持正常。失败后重跑另验一次——让首轮安装在迁移之后的任一步失败，再次执行 `install.sh` → `.env` 中既有的密码与镜像三元组被保留（数据目录密码不失配），应用正常启动。

**范围边界（不在本 Story）**：令牌签发与会话生命周期（Story 91-3——本 Story 只补 `iss`/`aud`/`typ` 声明与配置校验）；OAuth 2.1 授权码流程、API Key 与 `client_id` 声明（PRD 集成认证「OAuth 2.1 + API Key」，`prd.md:1048`——当前无外部集成方；RFC 9068 只部分对标，OD-18）；租户注入（OD-3）；CORS（OD-7）；k3s 运行环境——IngressRoute、Secret、依赖服务、数据库迁移与内存上限（OD-13）；Windows 与 macOS 安装包（OD-6）；客户证书（OD-16）；WAF/ML 检测引擎（OD-9）；网关管理 API 与配置热更新；分块请求的边缘缓冲与 `L1CachePort` 的 `evalsha` 扩展（OD-20）；批量上传的流式化处理、名义上限回调与并发/临时盘治理（OD-21）。

### AC 一致性校验（`docs/developer/story-ac-consistency-check.md` 五维）

| 维度 | 校验结果 | 处置 |
|------|----------|------|
| 默认值 | 限流配额在 PRD 与架构文档中零数值 | 记为架构扩展——缺省值写入 ADR-010 修订文本（OD-4）；可信代理缺省只含回环（业界的「可信代理名单」口径） |
| 性能阈值 | 「Gateway 路由延迟 P95<50ms」仅见于 epics（`:2714`）；architecture.md 的「路由决策延迟」特指 UDMR 模型路由，不可混用 | 标注 MVP 口径，测量对象定义为入口链开销（OD-10） |
| 命名 | 端口 `*Port`、实现 `*Impl`/`*Limiter`/`*Detector`、测试 `test_integration_*`/`test_acceptance_*` 均对齐仓内惯例 | 无偏离 |
| 路由策略 | 透传面与 7-2 三态口径一致；`/api/v1` 版本化不变；不新增 path；前缀规则之间按路径实际命中的前缀长度定优先级 | 无偏离 |
| Config 字段 | 16 个 `GATEWAY_*` 字段，以及 `JWT_ISSUER`/`JWT_AUDIENCE`、`SISYS_ENTRYPOINT_MODE`、`SISYS_APP_LISTEN_PORT`、`SISYS_HOST`、安装包的 `SISYS_NETWORK_SUBNET`/`SISYS_TRAEFIK_IP` 在架构中无定义 | 记为架构扩展，随 ADR-010 修订登记（OD-4） |
| 部署形态 | epics 的 Given「API Gateway 已部署」在仓内没有任何落地——交付形态运行的都是占位服务 | 以镜像入口 + Linux 安装包落档；k3s 登记过渡（DC-13、OD-13） |
| 限流维度 | `docs/architecture/interface-design.md:1510`（§8.3）写「按用户/角色限流」；本 Story 落地为 IP、认证端点、用户三层，不设角色维度 | 登记 OD-19，Subtask 0.5 同步该节 |
| 请求体上限 | 应用层既有上限：非分片单文件上传以 `SINGLE_UPLOAD_THRESHOLD`（100 MB，`upload_limits.py:23`）为界、分片最大 100 MB（`:26`）、批量总量 20 GB（`:13`）、归档证据包 10485760 字符（`src/interfaces/api/strategic_archive.py:59`） | 上传层对齐非分片单文件边界、分片上限与归档证据包三处（跨层断言锁定，Subtask 11.5）；批量层按应用实际可处理的量收口至 512 MiB（登记 OD-21）；上传与批量端点的 `metadata` 字段另设 65536 字符上限（字节上限不约束解析后的堆内存） |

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
| 镜像内启动 | `src` 未装入虚拟环境，`import src…` 依赖工作目录 `/app`——必须以 `/app/.venv/bin/python -m uvicorn …` 启动；镜像内唯一应用用户为 `sisys`（UID 1000）；镜像内有 `curl` 7.81（HEALTHCHECK 与安装包健康检查可用） | `deploy/docker/dockerfile.l1:176-177`（`sisys` 用户）、`dockerfile.l1:35`（`curl`）、`dockerfile.l2:37-39`（依赖以 `--no-root` 安装）；镜像只读探查记录 |

### 项目结构说明 Project Structure（本 Story 相关面）

```
src/
├── composition_root.py                         # 注册 rate_limiter / injection_detector；api_security_service 版本 v2.0.0（Task 2）并改 lambda 工厂（Task 6）（L791-800）；新增 api_gateway_wiring()；auth_service 工厂改调 load_auth_config()（L519-520）
├── entrypoints/api_app.py                     # L66 与 L67 之间挂载 ApiGatewayMiddleware；文档路由随 GATEWAY_DOCS_ENABLED
├── domain/
│   ├── exceptions/
│   │   ├── gateway_exceptions.py               # 新增：网关异常族（500-505）
│   │   ├── base_exceptions.py                  # 扩展：共享脱敏正则补行首锚点与凭据类参数名集合（代码审查 Round 3）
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
│       ├── api_security_result.py              # 移除 AuthValidationResult（L30-44）；InjectionDetectionResult 增 rule、证据以命中起点为锚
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
    ├── middleware/api_gateway.py               # 新增：ApiGatewayMiddleware
    └── document_upload.py                      # 两个端点的 metadata 补 max_length（L173、L219）

tests/
├── contracts/
│   ├── test_port_contract_api_gateway.py       # 新增：三端口注册/解析维度（Task 0）+ 接口维度与门禁判定（Task 2）
│   ├── test_api_contract_api_gateway.py        # 新增：yaml 维度 + 共享构造渲染的错误体（零服务依赖）
│   └── test_port_contract_equilibrium.py       # TestAPISecurityServicePort 迁出（L169-202）
├── unit/
│   ├── architecture/test_arch_api_gateway.py   # 新增
│   ├── domain/
│   │   ├── exceptions/test_gateway_exceptions.py                 # 新增
│   │   ├── exceptions/test_base_exceptions.py                    # 扩展（URL 敏感参数脱敏的唯一事实源，代码审查 Round 3）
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
│       ├── middleware/test_api_gateway_middleware.py             # 新增
│       └── test_document_upload_routes.py                         # 扩展（metadata 长度上限）
├── integration/
│   ├── test_integration_api_gateway.py        # 新增：真实 Redis、全量装配真实链、性能与并发
│   └── test_session_middleware_wiring.py      # 层序断言扩展；探测路径调整（L37-68）
├── environments.py                            # 应用配置缺省段补网关配额与 Redis 连接池宽松上限（L718-722）
└── acceptance/
    ├── test_acceptance_api_gateway.feature    # 新增：29 场景
    └── test_acceptance_api_gateway.py         # 新增

docs/
├── api/openapi.yaml                           # components.responses 五项 + DomainErrorResponse schema + info 说明段 + Bearer 方案描述
├── architecture/architecture.md               # ADR-010 修订（L545-553）；§20 的 ADR-010 条目（L3664-3669）；过期条目勘正（L2056-2058、L2143-2148）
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
├── linux/install.sh                            # 端口避让函数修复、密钥与 RabbitMQ 凭据生成、`.env` 补缺与形态预检、网段核对、镜像拉取、访问地址、迁移退出码、健康等待（L241、L357-385、L387-471、L476-520、L525-562、L567-619、L637）
├── linux/.env.example                          # 键清单同步
└── tests/verify_install.sh                     # 经 Traefik 探测健康端点

.env.example                                    # 「API 网关」配置段（16 键）与认证段两键
```

### 回归面清单（必然受影响的既有资产——实现时逐项同步）

| 既有资产 | 影响 | 处置 |
|----------|------|------|
| `tests/contracts/test_port_contract_equilibrium.py:169-202`（`TestAPISecurityServicePort`） | 端口整改后其 `REQUIRED_METHODS` 四个方法全部不存在；实现缺失即 `return` 的恒绿 | Task 2 迁入新契约文件并改为硬断言；`_get_impl`（`:27-37`）对另两个幽灵端口（等保专项）的静默返回不动 |
| `src/domain/value_objects/__init__.py:8`、`:112`（`AuthValidationResult` 导出） | `validate_api_auth` 退场后成为孤儿 | 移除导出（全仓零消费方） |
| `src/composition_root.py:791-800` | impl 字符串指向不存在的类 | Task 2 版本改 v2.0.0，Task 6 改 lambda 工厂 |
| `src/interfaces/api/auth.py:194-195` 之后 | 新增复用分支 | 与 Story 91-3 对 `:196-204` 的修改相邻不重叠——两 Story 先后落地时逐行复核 |
| `src/entrypoints/api_app.py:60`、`:66-67` | 构造点之前新增 `wiring = api_gateway_wiring()` 并给 `FastAPI(...)` 传 `openapi_url` 实参（Task 7 循环 D）；`:66` 与 `:67` 之间新增一行挂载 | 层序 ExceptionContext → ApiGateway → Session；文档开关在构造应用时决定 |
| `src/interfaces/api/exception_handlers.py:390-460`（`_handle_exception`） | 通用段（`:422-460`）的响应构造抽到共享函数，`:448` 的计数随之迁入 | 既有响应逐字段零变化（`test_exception_handlers.py` 的精确集合与结构断言全绿） |
| `tests/unit/interfaces/api/test_exception_handlers.py:227-394` | `expected_types` 精确集合相等 | 补六个新类（含顶部 import） |
| `tests/unit/domain/exceptions/test_code_ranges.py:125-166` | 子域 → 父域白名单 | 补 `("gateway", "business")` |
| `tests/integration/test_session_middleware_wiring.py:37-56`（两处探测路径）与 `:55-68`（层序断言） | 探测路径 `/openapi.json` 经网关需触达限流存储（Redis）——该用例原本不依赖 Redis | 两处探测路径改 `/api/v1/system/health`（网关豁免面），保持不依赖 Redis；层序断言扩展 |
| `tests/unit/interfaces/api/test_app_lifespan.py:163-174` | 以封闭字典替换 `get_resolver().resolve`，字典不含任何网关端口 | 零改动；它是接线函数必须惰性的现成哨兵——接线函数若在返回时 resolve 新端口，该文件与 `test_app.py` 的 15 处装配用例同时红 |
| `tests/contracts/test_api_contract_rbac.py:110-113` | 硬锁既有 `ErrorResponse` 的 `required` 含 `detail`（该 schema 与运行时统一错误体存在存量漂移） | 既有 schema 不动——新增的网关响应引用 `DomainErrorResponse`；测试零改动 |
| `src/interfaces/api/document_upload.py:173`、`:219` 与 `tests/unit/interfaces/api/test_document_upload_routes.py` | 上传与批量端点的 `metadata` 加 `max_length=65536`（Task 7 循环 E） | 既有用例的 `metadata` 都很短，零改动；新增两个越限用例 |
| `tests/integration/test_integration_rest_api.py` 的上传用例（经 `create_app()` 全量装配） | 经网关后受标准档配额、上传层/批量层请求体上限与 `metadata` 上限约束 | 既有样本远低于各上限，预期零改动全绿；出现差异按回归修复根因 |
| `tests/acceptance/test_acceptance_document_upload.py`（隔离应用——裸 `FastAPI()` + 路由 + 替身，零处 `create_app()`，不经网关；含分片用例） | 只受 Task 7 循环 E 的 `metadata` 上限约束 | 既有样本很短，预期零改动全绿 |
| `tests/environments.py:718-722` | 网关配额没有测试缺省时，既有套件全部共享 `127.0.0.1` 的 IP 桶——全量并行下必然互撞 | 八个限流键以 `os.environ.setdefault` 给宽松缺省；`REDIS_MAX_CONNECTIONS` 强制覆盖为 256（根目录 `.env:26` 的 20 会经 litellm 的 `load_dotenv` 进入 pytest 进程环境，`setdefault` 不生效）；均带回归锁 |
| `tests/integration/test_integration_rest_api.py`（17 处 `create_app()`）、`tests/acceptance/test_acceptance_rest_api.py`（`_real_app`，`:460`） | 全部请求改经网关：真实令牌经共享认证依赖，IP 桶取测试缺省 | 预期零改动全绿；出现差异按回归修复根因（不得以放宽网关或缺省值规避） |
| `tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix`（`:243-304`）、`_AUTH_EXEMPT_PATHS`（`:156-158`） | 矩阵把单条路由装入隔离应用（无网关）——继续证明路由级依赖独立可校验 | 零改动；`_AUTH_EXEMPT_PATHS` 成为网关透传面对账的单一事实源 |
| `tests/contracts/test_api_contract_rest_api.py`、`tests/contracts/test_api_contract_tools.py`（只调用 `create_app().openapi()`） | `openapi.yaml` 新增组件级响应 | 对账域不变（只比 paths 与操作）；零改动。`TestRuntimeOpenApiReconciliation`（`test_api_contract_rest_api.py:312-433`）同理 |
| `tests/unit/architecture/test_arch_rest_api.py:26-53`、`:140-166`、`:180-238` | AST 端点矩阵与禁 import 守护只覆盖 7-2 的 9 个模块 | 零改动；本 Story 新模块的同类守护写在 `test_arch_api_gateway.py` |
| `tests/unit/architecture/test_sqlalchemy_architecture.py:38` | 对 `src/domain/**/*.py` 全文（含 docstring 与注释）子串扫描 `import src.infrastructure` | 新增的 domain 文件不得出现该字样；测试零改动 |
| `tests/integration/test_integration_rest_api.py` 的 `_admin_headers`（`:307-320`，真实 JWT 服务签发的 admin 令牌） | 本 Story 后 `AuthConfig.from_env()` 带缺省 `iss`/`aud`，签发产物自然合规 | 零改动；它也是本 Story 验收构造 admin 令牌的先例 |
| `tests/unit/infrastructure/config/test_k8s_config.py:52-63` | 断言 ServiceMonitor 端点路径等于 `/metrics` | 随改，并在同文件补探针、注解、占位模式断言 |
| `tests/unit/infrastructure/config/test_auth_config.py:17-31`、`:60-100` | `AuthConfig` 新增两个键——两处缺省值断言逐属性书写，不因新增字段变红 | 零改动（两个新键的缺省值断言以新增用例承载） |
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
- [x] 用户裁定（2026-11-30）八项已落档（Dev Notes「用户裁定」）；据此新增 AC-10 ~ AC-12 与 Task 8 ~ Task 10
- [x] 文档审查 Round 1（2026-11-30 起稿、2026-12-04 提交）完成——72 项修复见「文档审查修复」；审查新增的两项范围扩展记入「用户裁定」第 9 条（审查新增·未追认）
- [x] 文档审查 Round 2（2026-12-04）完成——49 项修复见「文档审查修复」
- [x] 文档审查 Round 3（2026-12-04）完成——28 项修复见「文档审查修复」
- [x] 文档审查 Round 4（2026-12-04）完成——51 项修复见「文档审查修复」
- [x] 文档审查 Round 5（2026-12-04）完成——独立终审 + 冷启动走查 + 三轮回归核查，五批共 67 项修复见「文档审查修复」；新增的两项范围扩展（端口避让函数的存量修复、安装包连接池上限）记入「用户裁定」第 9 条（审查新增·未追认）
- [x] dev-story 实施（2026-12-05 开工、2026-12-06 完成 Task 0–12）——逐 Task 的 TDD 循环与变异实证见「Dev Story 实施记录」；遗留动作四条见其末尾；状态置 `review`

### Dev Story 实施记录（dev-story，2026-12-05）

**Dev Agent:** Claude Code（glm-5.4）· 主会话统一实施 · 五路并行代码调研先行（认证链与令牌 / 网关落位面与异常体系 / 测试基建与验收先例 / 路由面与 API 契约 / 交付面），关键行号锚点逐一核实与故事一致（唯一口径差异：AC-2 验证标准第一条「零 `JWTService` 引用」按 Subtask 11.3 的「本 Story 新增模块」口径实现——`permission_middleware.py` 现有 4 处引用归 Story 91-3）。

| Task | 红阶段证据 | 绿阶段结果 | 变异实证 | 重构/门禁 |
|------|-----------|-----------|---------|----------|
| Task 0 | 端口契约 `test_port_contract_api_gateway.py`：18 红（`rate_limiter`/`injection_detector` 未注册、`api_security_service` 版本仍 v1.0.0 且实现 lazy-load 失败、公共方法面为 v1 四方法）/ 3 绿（既有端口注册、SINGLETON、元数据）；验收 `test_acceptance_api_gateway.py`：18 红 / 10 绿（绿者为路由级认证已提供同等行为的透传、401、登出失效、admin 放行、良性语料与对账用例——特征化锁定，Task 7D 后继续绿）；红因全部为状态码/头/声明不符，无 StepDefinition 缺失或解析错误 | API 契约 `test_api_contract_api_gateway.py` 22 绿（yaml 通过 OpenAPI 3.1 校验；`DomainErrorResponse`/`DomainErrorDetail` 与五个组件级响应在位；`RateLimited` 四头逐项；既有 `ErrorResponse` 不动；领域异常 `to_dict()` 七种形态符合 schema，三种畸形样本被拒） | —（Task 0 无生产行为） | `ruff check`/`ruff format --check` 通过；mypy 对三个新测试文件仅余 3 个预期中间态（两个新端口模块随 Task 2C、`jwt_audience` 随 Task 8A 落地消失）；`src/` 零改动（`git status` 确认） |

**Task 0 实施要点：**
- `stubs/jsonschema/__init__.pyi` 按「`import-untyped` 修复须扩展 PEP 561 存根」规范补 `Draft202012Validator`（带 `registry` 关键字——以 OpenAPI 文档为根资源解析文档内 `$ref`）
- 验收文件形态：文件级 `xdist_group("blm-planning-perf")`；25 个需 Redis 的场景挂 `redis` marker（「限流存储不可达」「认证配置不完整」两个除外）；`context` 夹具请求 `monkeypatch`，teardown 在 `monkeypatch.undo()` 之后才关池并清缓存；对账用例「feature 场景数 == `@scenario` 绑定数」
- 台账（`deferred-work.md`）：`7-2-DF3` 就地勘正、`7-2-OD-8` 归宿改判、`7-2-DF15` ② 处置注记、「7-3 立项前置清单」四条逐条标注落档位置、新增「Story 7-3 Task 0 前置落档」区段登记 7-3-OD-1/3/4/5/6/7/8/9/10/11/13/14/16/17/18/19/20/21
| Task 1 循环 A | `test_gateway_exceptions.py` 13 红（模块不存在——import 写在用例内，红落在用例上）；`test_code_ranges.py` 新增 1 红（`gateway` 范围未登记）；`test_exception_handlers.py` 新增 2 红（六类不在映射集合、值级映射缺失）——既有用例全绿 | 新增 `gateway_exceptions.py`（六类，`GatewayError` 继承 `BusinessException`，编码 500–505）；`_code_ranges.py` 两处登记 + 包级导出 + `EXCEPTION_HTTP_MAP` 六条（400/429/400/403/413/411）；`sisys-uni-exception-design.md` 四处同步（§3.3.2 分配表与范围表、§3.7 注册表、§3.12 A1 模块清单） | M1 删 429 映射（随父类落 400）→ 2 红；M2 411→413 → 1 红；M3 从 `_CLASS_TO_SUBDOMAIN` 删 `GatewayRateLimitedError` → 3 红（Rule 1 范围 / Rule 2 继承链 / Rule 4 注册覆盖）；还原 → 全绿 | `ruff check` + `ruff format --check` 通过；`mypy src/` 805 文件零错误；`lint-imports` 5 契约 KEPT；红线自查零输出（六类以外无 `EXCEPTION_5xx`、无抑制注释、无内置异常继承/`HTTPException`） |
| Task 1 循环 B | `test_exception_handlers.py` 新增三组 32 红（直接调用共享构造 18 红 / `wraps` 间谍 4 红 / 既有异常零变化锁定 10 红），红因 28 处为 `ImportError: cannot import name 'build_domain_error_response'`、3 处为间谍取不到 `wraps` 目标、1 处为 429 缺 `Retry-After`；既有 124 用例全绿 | 抽出模块级 `build_domain_error_response(exc, request_id, *, metrics=None)`（错误体 / `X-Error-Code` / 401 `WWW-Authenticate` / 429 且 `context.retry_after` 为正整数时的 `Retry-After` / `metrics` 单次计数）；`_handle_exception` 通用段改为一行委托并删除自身 `_record`；HTTP 423 Locked 分支原样保留；测试侧 import 提到顶部 | M1 删 `Retry-After` 规则 → 2 红（直接调用 + HTTP 路径）；M2 处理器绕过共享函数自构 → 10 红（含「处理器经共享构造」两例，另暴露回退与 401 头规则丢失）；M3 恢复处理器内 `_record` → 1 红（恰为「只计数一次」）；还原 → 156 绿 | `ruff check`/`format` 通过；`mypy` 零错误；消费方回归 `tests/unit/interfaces` + `tests/unit/domain/exceptions` + `tests/unit/architecture` + `tests/contracts`：4752 绿 / 15 红全部为 Task 0 遗留的预期红（端口未注册/v1）；覆盖率 `gateway_exceptions.py` 100%、`exception_handlers.py` 97% |
| Task 2 循环 A | `test_gateway_request.py`/`test_token_bucket_policy.py`/`test_gateway_decision.py` 44 红（三模块不存在——import 写在调用点）；`test_api_security_result.py` 7 绿（既有 `RateLimitResult`/`InjectionDetectionResult` 特征化锁定，红阶段即绿） | 新增 `gateway_request.py`（`client_ip` 经 `ipaddress` 校验，违例 `EntityValidationError` 242；`method`/路径不校验）、`rate_limit_policy.py`（`refill_tokens_per_second` 与 `capacity` 必须为正，`not (x > 0)` 写法连 NaN 一并拒）、`gateway_decision.py`；`value_objects/__init__.py` 显式导入并进 `__all__` | M1 去掉 `client_ip` 校验 → 8 红（非法 IP 全部）；M2 容量校验放宽为非负 → 1 红（恰为容量 0）；还原 → 51 绿 | `ruff`/`mypy src/`（808 文件）/`lint-imports` 5 契约 KEPT；`tests/unit/domain/value_objects` 834 绿；红线零输出 |
| Task 2 循环 B | `test_gateway_route_policy.py` 106 红（`ModuleNotFoundError`——模块不存在，import 写在辅助函数内） | 新增 `src/domain/services/gateway_route_policy.py`：`AccessLevel`/`RateLimitTier`/`BodyLimitTier`/`PathMatch` 四枚举、`RouteRule`（frozen dataclass，`methods=None` 表示全部方法、`paths` 元组承载多精确路径）、`GatewayRouteTable.resolve`（精确 > 最长前缀 > 缺省；段边界、不归一尾斜杠与大小写）与构造期校验（ID 唯一 / 四个枚举字段取值 / 缺省规则恰一条 / 同优先级且方法域相交不重叠——缺省规则豁免）、`build_default_route_table()`（10 条具名 + 1 条缺省） | M1 缺省规则改透传 → 9 红；M2 `admin-roles` 方法集扩 GET → 4 红；M3 `document-chunked` 限流层级改回标准档 → 3 红；M4 `admin-audit` 去角色要求 → 27 红；还原 → 106 绿 | `ruff`/`format`、`mypy src/`（809 文件）、`lint-imports` 5 契约 KEPT；测试文件收口为顶部 import + 枚举成员直接比较；覆盖率 `gateway_route_policy.py` 100%（重构步删除规范未要求且未覆盖的空 ID 分支） |
| Task 2 循环 C | 契约文件补 6 用例：方法面 3 红（两新模块 `ModuleNotFoundError`；`APISecurityServicePort` 仍为 v1 四方法）、门禁 2 红（`breaking_changes` 为 `Changed signature` 而非四个 Removed；版本仍 v1.0.0）、`is_compatible is False` 1 绿（红阶段夹具注解与 v1 有出入被判 Changed signature——故事预告的两种红形态之一）；文件整体 20 红 / 4 绿 | `api_security_service.py` 改写为 v2.0.0（单一 `evaluate(request, authenticate)` + `TokenAuthenticator` 别名）；新增 `rate_limiter.py`（`acquire`）、`injection_detector.py`（`inspect`）；组合根版本 v2.0.0（impl 仍为字符串，Task 6 落实现）；`test_port_contract_equilibrium.py` 删除 `TestAPISecurityServicePort` 与孤儿 import、docstring 改为指向新契约文件；移除 `AuthValidationResult`（类定义 + 两处导出，全仓零消费方经 grep 确认）；测试侧 import 提到顶部 | M1 版本留回 v1.0.0 → 2 红（两处版本断言）；M2 v2 端口保留 `check_rate_limit` → 2 红（方法面 + 门禁 `breaking_changes`）；M3 把 `test_implementation_resolves_with_callable_surface` 改回「实现缺失即 return」→ 该用例由红转绿（14→13），实证硬断言是唯一能暴露幽灵端口的形态；还原 → 本循环新增 6 例全绿，余 14 红为 Task 0 遗留的注册/实现维度（按计划到 Task 4/5/6 转绿） | `ruff`/`format`、`mypy src/`（811 文件）、`lint-imports` 5 契约 KEPT；回归 `tests/unit/domain` + `tests/unit/architecture` + `tests/unit/interfaces` 6091 绿；覆盖率三个端口 100%、三个值对象 100%、`api_security_result.py` 100% |
| Task 3 | `test_gateway_config.py` 113 红 / 1 绿（模块不存在 + 测试环境未设宽松缺省；绿者为根目录 `.env` 不含 `GATEWAY_RATE_LIMIT_*` 键的特征化锁定） | 新增 `src/infrastructure/config/gateway.py`（frozen dataclass，16 键；12 个正整数键与 2 个布尔键表驱动解析；CIDR 列表剥离空白/忽略空项/严格模式；可信代理前缀下限 8/16；错误消息指明键名、上下文携带键与值）；`tests/environments.py` 应用配置段后补八个限流键的 `setdefault` 宽松缺省 `1000000` 并把 `REDIS_MAX_CONNECTIONS` 强制覆盖为 `256` | M1 删「必须为正」→ 24 红；M2 可信代理缺省加内网段 → 1 红；M3 前缀下限放宽为只拒 `/1` 以下 → 2 红（含 `0.0.0.0/1` 与 `128.0.0.0/1` 并列样本）；M4 去掉 CIDR 项空白剥离 → 1 红；M5 删测试环境宽松缺省 → 2 红（回归锁 + 从属断言）；M6 强制覆盖改回 `setdefault` → 1 红；还原 → 114 绿 | `ruff`/`format`、`mypy src/`（812 文件）、`lint-imports` 5 契约 KEPT；回归 `tests/unit/infrastructure/config` + `tests/unit/shared` 441 绿；覆盖率 `gateway.py` 100%；红线零输出 |
| Task 4 循环 A | `test_token_bucket_rate_limiter.py` 17 红 + 集成 `TestTokenBucketAtomicity` 1 红（模块不存在） | 新增 `src/infrastructure/security/token_bucket_rate_limiter.py`：单条 Lua 脚本经 `L1CachePort.eval` 执行（HMGET → 按流逝时间补充 → 判定 → 扣减 → HSET + EXPIRE 一次往返）。**算法口径与故事文本的「小数令牌 + 容差」不同、属故事允许的另一形态（「以整数微秒域计算或带 1e-9 容差实现」）**：令牌按整补充，不足一个令牌的时间余量留在时间戳基准里（`last_us += added × interval_us`，不推进到 now）；`retry_after = ceil((interval_us − (now_us − last_us)) ÷ 1e6)` 全整数运算；时间戳字段仍以秒为单位、`%.17g` 保存与读回（故事的存储精度断言原样成立） | M2「无令牌也放行」→ 14 红；M3 丢弃已存余量 → 15 红（含「两次各前推 30 秒」）；M4a 整令牌补充 `floor`→`ceil` → 7 红（含「恰为 40」）；M4b 丢弃余量（`last_us = now_us`）→ 1 红（为此补写用例「余量留在时间戳」——原用例集对该变异无判别力）；M5 `tostring` 保存 → 恰 2 红（「存回值等于注入时钟」+「带微秒基准前推 49 秒放行 1 次」，与故事预言一致）；M1 拆成「先读后写」两次 `eval` → 真实 Redis 并发用例红（200 放行 vs 50）。**不作**：`+ 0.5` 取整变异——实证 `x × 1e6` 对全部候选微秒基准在双精度下精确，`floor` 与 `round` 无差，没有判别力 | 还原 → 19 绿；`ruff`/`mypy` 零错误 |
| Task 4 循环 B | 新增 10 用例中 3 红：集成「不可达端点原异常上抛」（测试侧误经 `redis.asyncio` 访问 `exceptions`）、回拨用例（断言错位：容量 3 在回拨后仍可放行两次）、封顶用例——**实现缺陷**：封顶 `min(capacity, …)` 只在补充分支内执行，`elapsed = 0` 时余量未按调用方容量封顶（大容量写入后小容量可放行 99 次）；其余 7 例对循环 A 的实现即绿（单条脚本天然涵盖键原样、TTL、回拨钳制） | 封顶改为读取状态后无条件执行；测试侧两处修正；组合根注册 `rate_limiter`（lambda 工厂注入 `redis_adapter`——`_auto_inject` 按接口解析会落到 `L1CachePort` 的任一实现，显式注入才满足「限流器持有 SINGLETON redis_adapter」） | M2 去 `EXPIRE` → 3 红（TTL 三样本）；M3 去封顶 → 2 红（封顶 + 「前推很久只补到容量」）；M1 去 `elapsed > 0` 钳制 → **0 红**（`added > 0` 守卫已隐含钳制负补充，该变异无判别力）→ 改做 M1′ 去 `added > 0` 守卫 → 回拨用例红（恰 +1）；还原 → 27 绿 | `ruff`/`mypy src/`（813 文件）/`lint-imports` 5 契约 KEPT；回归 `tests/unit/infrastructure/security` + `tests/contracts` + 两集成文件 + `test_app_lifespan`：2254 绿 / 8 预期红（injection_detector 6 + api_security_service 实现维度 2）；`rate_limiter` 的 7 个契约用例全部转绿；覆盖率 `token_bucket_rate_limiter.py` 100%；红线零输出 |
| Task 5 | `test_injection_detector.py` 45 红（模块不存在）：良性 16 + 空/空串 2、恶意 19、首个命中 1、嵌入载荷 1、截断 1、线性性 5 | 新增 `src/infrastructure/security/injection_detector_impl.py`：四类特征为类常量（SQL 5 条：`' or/and x=x`、`union select`、堆叠 DDL/DML、`sleep/benchmark/pg_sleep(`、`waitfor delay`；XSS 3 条：`<script`/`</script`、事件处理器 `on…=`、`javascript:`；命令替换 1 条：`$(`…`)` 内容设界 256——无界 `[^)]*` 对「$(` 重复」是二次复杂度；路径穿越 1 条 `../`/`..\`）；按目标顺序、类顺序首个命中即返回，证据截断 200；组合根注册 `injection_detector`（字符串 impl 延迟加载） | M1 SQL 放宽为「含 `--` 即命中」→ 1 红（`range--2025--2026`）；M2 反引号入命令替换 → 1 红（Markdown 行内代码样本）；M3 删路径穿越 → 3 红；M4 命令替换去界 → 线性性用例红「耗时比 15.93」（二次 ≈16，与故事预言一致）；还原 → 45 绿 | `ruff`/`mypy src/`（814 文件）/`lint-imports` 5 契约 KEPT；`injection_detector` 的 7 个契约用例全部转绿（契约文件余 2 红为 `api_security_service` 实现维度，归 Task 6）；覆盖率 `injection_detector_impl.py` 100%；红线零输出 |
| Task 6 循环 A | `test_api_security_service.py` 37 红（模块不存在）：阶段顺序 5、透传 8、豁免 3、校验阶段 12、认证与角色 9 | 新增 `src/infrastructure/security/api_security_service_impl.py`：`evaluate` 八阶段编排（路由策略 → 豁免分支 → 路径规范性 → 请求体上限（411 先于 413）→ 注入检测 → 匿名层限流 → 认证（异常透传）→ 用户层限流 → 角色路由）；`normalize_client_ip`（IPv4 映射归一、IPv6 /64）；存储异常转 `ServiceUnavailableError(component=rate_limiter_store)`；限流键经 `build_key("gateway_ratelimit", "<tier>:<identity>")`。循环 A 的匿名层一律 `ip:` 桶、用户层一律 `user:` 桶——分档留给循环 B | M1 交换匿名层限流与认证 → 2 红；M2 透传也认证 → 4 红；M3 透传跳过匿名层限流 → 5 红；M4 重新包装认证异常 → 同一性断言红；M5 放行分块请求 → 411 用例 3 红；M6 匹配输入换 `raw_path` → 「编码路径命中审计规则」1 红；M7 跳过角色路由 → 7 红；还原 → 37 绿 | `ruff`/`mypy` 零错误 |
| Task 6 循环 B | 新增 37 用例中 14 红：五档桶 2（登录仍走 `ip:`、分片上传仍走标准档）、来源网络 9（外网未拒、配置未生效）、文档开关 3；存储故障 3、跨来源共享桶、429 上下文、`decision.rate` 读法、IPv6 /64 与映射地址归一等对循环 A 实现即绿 | 分档：`_anonymous_bucket`（AUTH_ENDPOINT → `auth:`、UPLOAD → `ip_upload:`、其余 `ip:`）与 `_user_bucket`（UPLOAD → `user_upload:`、其余 `user:`），配额按档取配置；`_check_source_network`（配置 CIDR 逐项包含）；`docs` 规则在路由判定后按 `docs_enabled` 抛 `NotFoundError`；组合根 `api_security_service` 改为 lambda 工厂（注入 `rate_limiter`、`injection_detector` 与 `GatewayConfig.from_env()`） | M1 吞掉存储异常并放行 → 2 红；M2 用户层键取自客户端地址 → 3 红（含目标用例「跨来源共享桶」）；M3 登录改走 `ip:` 桶 → 1 红；M4 分片上传匿名层取标准桶 → 1 红；M5 单文件上传取上传档 → 2 红（单文件上传与归档；批量样本上限层级本就不是 UPLOAD）；还原 → 74 绿 | `ruff`/`mypy src/`（815 文件）/`lint-imports` 5 契约 KEPT；**契约文件 24 用例全部转绿——Task 0 遗留的幽灵端口红清零**；回归 `tests/unit/infrastructure/security` + `tests/contracts` + `test_app_lifespan` + `test_session_middleware_wiring`：2379 绿；覆盖率 `api_security_service_impl.py` 100%（重构步删除不可达的「豁免层级提前返回」分支）；红线零输出 |
| Task 7 循环 A | `test_auth_context.py` 5 红（模块不存在——import 写在用例内）；`test_auth_dependency.py` 新增 2 红（既有 6 用例零改动） | 新增 `src/interfaces/api/auth_context.py`（请求级 `ContextVar`，发布/按令牌复用/还原三函数）；`auth.py` 的 `get_current_user` 在空令牌检查之后追加复用分支，其后认证段零改动 | 去掉复用分支的令牌一致性比较 → 3 红（「令牌不一致取不回」×2 与「再次发布覆盖」）→ 还原 | `ruff`/`mypy` 零错误 |
| Task 7 循环 B | `test_api_gateway_middleware.py` 53 红（模块不存在——中间件与模块级函数均在用例内 import） | 新增 `src/interfaces/api/middleware/api_gateway.py`：`ApiGatewayMiddleware(app, *, get_service, authenticate, config, render_error, get_metrics=None)` 与请求适配段——体量判定（请求行 ≤ 8 KiB、头 ≤ 100 个且合计 ≤ 16 KiB）、Bearer 提取（`Headers.get` + `get_authorization_scheme_param`，不 strip 不截断）、可信代理解析（全部头值逗号拼接切分、每项剥离首尾空白、先全解析再自右向左取第一个非可信、整链不可信 `0.0.0.0` 并按对端限频告警）、检视目标（原始/解码路径、查询串两层解码、除 Authorization 与 Cookie 外全部头值）、请求体形态（`Content-Length` 不可解析或为负、带 `Transfer-Encoding` → `chunked`） | M1 无条件采信转发头 → 2 红；M2 切分后不剥离空白 → 4 红；M3 只取首个头行 → **首次 0 红**（样本把可信地址 `10.0.0.1` 放在被丢掉的头行，朴素实现照样通过——改为把非可信地址放进第二个头行后重做）→ 1 红；M4 整链不可信取直连对端 → 3 红；M5 Bearer 提取改 `strip()` → 1 红；M6 去掉体量上限 → 5 红；M7 体量判定挪到网关服务之后 → **首次放错位置（仍在 evaluate 之前）0 红**，重做 → 5 红；M8 忽略不可解析或为负的声明长度 → 4 红；还原 → 116 绿 | 解析函数收口为模块级纯函数（`resolve_client_ip`/`extract_bearer_token`/`check_request_size`/`parse_content_length`/`build_inspection_targets`/`build_gateway_request`）；`ruff`/`mypy` 零错误 |
| Task 7 循环 C | 同文件新增 50 用例（放行响应头、十二类出口渲染与计数、429 头、CSP 豁免、HSTS、500 兜底、拒绝日志、还原义务、两条路径等值、异常边界）——对循环 B 的实现红（无拒绝渲染、无响应头、无日志） | `dispatch`（`try/except` 只包裹请求适配与 `evaluate()`，`call_next()` 置于外层 `try/finally`——只还原认证上下文、不吞下游异常）；`_reject`（领域异常经注入的 `render_error(exc, request_id, metrics=…)`、500 兜底自构 + `logger.exception` + 直接计数、WARNING 拒绝日志六字段）；`_decorate`（安全头、`/api/v1/**` 补 `no-store`、文档三路径豁免 CSP、HSTS 按开关、`X-RateLimit-*`）；`format_rejection_log`/`_escape`/`_stage_of`。绿阶段三处测试侧修正：路径截断断言由全文计数改为 `path=` 字段精确比对（全文计数会把 `Gateway`/`path`/`stage` 中的同一字母计入）；下游异常用例改经 `ASGITransport(raise_app_exceptions=False)` 断言 500（`ServerErrorMiddleware` 渲染后仍重抛） | M1 去掉 429 的 `Retry-After` → 3 红（中间件 1 + `test_exception_handlers.py` 2）；M2 把 CSP 加到文档端点 → 3 红（三路径各一）；M3 去掉还原调用 → 3 红；M4 把 `call_next()` 纳入网关的 `except Exception` → **首次 0 红**（原断言「500 + `render_calls == []`」区分不了网关渲染与 `ServerErrorMiddleware` 渲染）→ 补三条断言（响应无 `X-Error-Code`、metrics 未计数、无拒绝日志）→ 1 红；还原 → 103 绿 | `_write_rate_headers` 收口放行响应与 429 拒绝两处 `X-RateLimit-*` 写入；`ruff`/`mypy` 零错误；接口层四文件回归 272 绿 |
| Task 7 循环 D | 三处红：`test_session_middleware_wiring.py` 4 红（层序缺 ApiGateway；`api_gateway_wiring` 不存在 ×3），既有探测用例改走豁免路径后绿；契约文件新增 11 用例中 1 红（429 头对账——首轮断言误把 `X-RateLimit-*` 当作共享构造函数所加，实由中间件写入；10 条渲染形态对 Task 1 实现即绿——特征化锁定）；集成真实链 10 用例 9 红 / 1 绿（400→404、411→401、429 与 503 不出现、认证发布不发生、拒绝仍开会话、上传档不生效、文档路由仍在；绿者为「标准档全 200」对账用例——无网关时天然成立，判别力在装配后） | `api_gateway_wiring()`（五键；`get_service`/`get_metrics` 只构造 getter；`authenticate` 以 `get_current_user_dependency` 承接只含 `verify_token` 的惰性代理；`config` 即时 `GatewayConfig.from_env()`；`render_error` 即共享构造函数）；`api_app.py`：接线先于构造、`openapi_url` 随 `docs_enabled`、`ApiGatewayMiddleware` 挂在 Session 与 ExceptionContext 之间。绿阶段三处测试侧修正：登录处理器自身调用 `verify_token`（换取用户信息）→ 间谍在登录之后安装；断链用例的配置切换移到两段协程之间（运行中的循环上不得 `run_until_complete`）；文档三路径豁免 CSP、非 `/api/v1` 路径不补 `no-store`——断言按请求路径推导 | M1a 网关挂到 Session 内层 → 层序 1 红；M1b 挂到 ExceptionContext 外层 → 层序 1 红；M2 接线函数返回时 resolve → 2 红（显式「零解析」断言 + `test_app_lifespan` 的 mock resolver 缺键；`test_app.py` 装配用例在真实 resolver 下未红）；M3 `authenticate` 换成直连 `verify_token`（绕开共享认证依赖）→ 「恰一次」用例红；M4 文档关闭仍注册路由 → 红；M5 `/docs` 前缀一律 404 → 「未认证 401」红；还原 → 89 绿 | `ruff`/`mypy src/`（817 文件）/`lint-imports` 5 契约 KEPT；回归：unit 接口层 + 契约 2951 绿、既有 REST 集成 15 绿、网关验收 28 场景 26 绿（余 2 红为 Task 8 范围） |
| Task 7 循环 E | `test_document_upload_routes.py` 新增 4 用例中 2 红（越限样本仍到达处理器：单文件 201 / 批量 200）/ 2 绿（恰限——特征化）；既有 15 用例零改动 | `document_upload.py` 两处 `Form` 补 `max_length=65536`（单文件与批量） | M1 去掉单文件端点上限 → 1 红；M2 去掉批量端点上限 → 1 红；还原 → 19 绿 | `ruff`/`mypy` 零错误；收口卫生：中间件测试 `_Harness.metrics` 由无 spec 的 `AsyncMock` 改 `Mock(spec=ExceptionMetricsPort)`（`record_exception` 是同步方法——前者产生未 await 的 coroutine 警告，`-W error::RuntimeWarning` 下 259 绿） |
| Task 8 循环 A | `test_auth_config.py` 新增 `TestAuthConfigIssuerAudience` 10 用例中 9 红（字段不存在）/ 1 绿（缺省值下 `validate()` 通过——特征化）；既有 15 用例零改动全绿 | `AuthConfig` 增 `jwt_issuer`（缺省 `sisys`）与 `jwt_audience`（缺省 `sisys-api`）；`from_env` 读 `JWT_ISSUER`/`JWT_AUDIENCE`；`validate` 增「空白即 required」两项；`__repr__` 同步；`.env.example` 两键为 Task 0 已落 | M1 去掉签发者非空校验 → 2 红；M2 去掉受众非空校验 → 2 红；还原 → 25 绿 | 既有缺省值断言用例零改动；`ruff`/`mypy` 零错误 |
| Task 8 循环 B | `test_auth_config.py` 新增 `TestLoadAuthConfig`（11 用例）与 `TestAuthServiceWiringFailFast`（1）：10 红（`load_auth_config` 不存在——import 写在用例内）+ 接线用例红（直构不抛）+ 1 绿（`from_env()` 空密钥缺省的既有契约——特征化） | 新增模块级 `load_auth_config()`（`from_env()` → `validate()` → 有错误即抛 `ConfigurationError`；消息 `Invalid auth config: …; …` 列全部错误项，`context.errors` 为列表）；组合根 `auth_service` 工厂改调它（只动 import 与 `JWTService(...)` 一处） | M1 工厂改回 `AuthConfig.from_env()` 直构 → 接线用例红；M2 加载函数过滤掉 `JWT_ISSUER` 项 → 2 红（单项 + 全清单）；M3 只报第一条 → 全清单用例红；还原 → 37 绿 | `ruff`/`mypy src/`（817 文件）/`lint-imports` 5 契约 KEPT；`AuthConfig.from_env()` 在 `src/` 仅剩 `load_auth_config()` 一处调用；装配与认证回归 611 绿 |
| Task 8 循环 C | `test_jwt_service.py` 新增 `TestTokenIssuerAudienceTyp` 15 用例中 14 红（claims 无 `iss`/`aud`、头无 `typ=at+jwt`、异签发者/受众不拒、缺 `aud` 放行、decode 无 `issuer`/`audience` 实参）/ 1 绿（刷新路径互斥——特征化）；既有 27 用例零改动全绿。**实测核实**：python-jose 3.5.0 对 `iss` 正确但缺 `aud` 的令牌在 `audience=` 给定时放行（存在性校验须自活）；带 `aud` 的令牌经不带 `audience` 的 decode 读取会报 `Invalid audience`（验收步骤用 `get_unverified_claims` 读取）。绿阶段一处测试侧修正（对抛异常的调用方，取返回值的语句误写在 `pytest.raises` 之外） | `_decode` 的 `jwt.decode` 补 `issuer=`/`audience=` 并在解码后判定 `aud` 存在；两处 `encode` 的 claims 补 `iss`/`aud`，访问令牌头 `typ=at+jwt`（刷新令牌头保持缺省）；`verify_token` 在解码后校验头 `typ`（恰一次 decode 不变） | M1 去掉 `aud` 缺失即拒 → 5 红（四调用方 + 旧令牌）；M2 去掉 `typ` 校验 → 3 红（`application/at+jwt`、缺省 `JWT`、`refresh+jwt`）；M3 `algorithms` 含两算法 → 1 红；M4 去掉 `issuer=` → 2 红；M5 去掉 `audience=` → 15 红（含既有用例）；M6 访问令牌不设 `typ` 头 → 6 红；还原 → 41 绿 | `Bearer` 安全方案描述补令牌形态；`ruff`/`mypy`/`lint-imports` 全绿；回归：全量 unit 12684 绿、契约 1857 绿、涉 JWT/登录链的集成与验收 10 文件 175 绿、网关验收 28 场景全绿；覆盖率 `auth.py` 100%、`jwt_service.py` 96% |
| Task 9 循环 A | 新建 `test_app_image_entrypoint.py` 9 用例：7 红（占位分支硬编码 8080 且靠目录探测、无模式守卫、REST 命令为 `poetry run python -m src.app`、`log_error` 写 stdout）/ 2 绿（带参 `exec "$@"`、`bash -n`——特征化） | 改写 `scripts/entrypoint.sh`：三条路径互斥——带参 `exec "$@"`；`SISYS_ENTRYPOINT_MODE=placeholder` 占位服务（监听 `${SISYS_APP_LISTEN_PORT:-8080}`，端口经 argv 传入）；缺省 `exec /app/.venv/bin/python -m uvicorn src.entrypoints.api_app:create_app --factory --host 0.0.0.0 --port "${SISYS_APP_LISTEN_PORT:-8080}" --no-proxy-headers`；其他取值 `log_error`（改写 stderr）+ `exit 1` | M1 占位分支改回目录探测 → 4 红；M2 去掉非法取值拒绝 → 1 红；M3 去掉 `--no-proxy-headers` → **首次 0 红**（断言被脚本顶部注释中的同名字样满足）→ 断言改为剥离注释行后的连续命令形态 → 1 红；M4 占位端口改回硬编码 → 1 红；M5 `log_error` 改回 stdout → 2 红；还原 → 9 绿 | `bash -n` + `ruff`/`mypy` 零错误；可执行位保留 |
| Task 9 循环 B | 新建 `test_app_image_dockerfile.py` 7 用例全红（`USER ${APP_USER}`、`EXPOSE 8000`、HEALTHCHECK 恒真自检、`--chown=appuser:appgroup`、无迁移目录、端口标签 8000） | `deploy/docker/dockerfile.app`：删除 `APP_USER`、`USER 1000:1000`、`EXPOSE 8080`、`HEALTHCHECK CMD curl -fsS "http://127.0.0.1:${SISYS_APP_LISTEN_PORT:-8080}/api/v1/system/health"`、全部 `COPY --chown=1000:1000`、新增 `COPY deploy/postgresql/alembic`、`sisys.app.port="8080"`；核对基础镜像 L1 已建 UID 1000 用户 `sisys`、含 curl，无 `.dockerignore` 排除 | M1 `USER` 改回用户名 → 2 红；M2 删除迁移目录 COPY → 1 红；M3 HEALTHCHECK 改回恒真 → 1 红；M4 `EXPOSE` 改回 8000 → 1 红；还原 → 7 绿 | `ruff`/`mypy` 零错误 |
| Task 9 循环 C | 扩展 `test_k8s_config.py`（`:62` 的 `/metrics` 随改）：新增 11 用例中 7 红（探针 `/health`、`/ready`；`METRICS_PATH`/Service 注解/ServiceMonitor 为 `/metrics`、两个 Prometheus 任务缺 `metrics_path`；占位环境变量缺失）/ 4 绿（三 overlay 不覆盖与「重复键全部看到」——特征化；节点流解析实证 dev/prod 各 2 个 `patches` 块、test 1 个） | `base/deployment.yaml`：探针改 `/api/v1/system/health`、`METRICS_PATH=/api/v1/system/metrics`、新增 `SISYS_ENTRYPOINT_MODE=placeholder` 并注释移除触发条件；`base/service.yaml` 注解、`base/prometheus-servicemonitor.yaml` 端点、`deploy/kubernetes/metrics/prometheus.yaml` 两个应用任务的 `metrics_path` 同改 | M1 探针改回 → 1 红；M2 删除占位变量 → 1 红；M3 删除触发条件注释 → 1 红；M4 Prometheus 去 `metrics_path` → 1 红；M5 dev overlay 首个 `patches` 块覆盖占位模式 → 1 红；M6 Service 注解改回 → 1 红；还原 → 26 绿 | `ruff`/`mypy` 零错误；**`kubectl kustomize` 渲染留痕**（kubectl v1.34.5+k3s1 / Kustomize v5.7.1）：`deploy/kubernetes/apps/sisys/{dev,test,prod}` 三者均渲染成功并保留 `SISYS_ENTRYPOINT_MODE=placeholder` 与两处 `/api/v1/system/health` 探针；渲染印证 OD-17 存量问题——prod 的 Deployment 补丁（`replicas: 3`）被重复的 `patches:` 键覆盖、实际渲染为 `replicas: 1`。**Pod 留痕待合入后**：合入前基线（只读 `kubectl get pods -A`，2026-12-05）：`default`/`sisys-dev`/`sisys-test`×2/`sisys-prod`×3 的 sisys-app 均 Running（旧清单） |
| Task 10 循环 A | 新建 `test_delivery_linux_installer.py`：运行契约 3 用例 + RabbitMQ 7 用例共 10 红（应用环境变量仍是 URL 形态旧键、无 `rabbitmq` 服务、数据目录与拉取清单缺 rabbitmq） | `docker-compose.yml`：应用环境变量块对齐映射表（31 键逐字；`SISYS_ADMIN_PASSWORD` 不再被 compose 引用）、新增 `rabbitmq` 服务（镜像 `rabbitmq:3.13-management`、健康检查与 `deploy/app` 同参、不映射端口）与 `rabbitmq-data` 卷、应用 `depends_on` 其健康；`install.sh` 数据目录清单与拉取清单补 rabbitmq。绿阶段一处测试侧修正：`*_HOST` 对账对象是 `container_name`（Docker DNS 解析容器名）而非 compose 服务键名 | M1 环境变量改回旧键名 → 3 红；M2 删除 `depends_on` → 1 红；M3 RabbitMQ 映射端口 → 1 红；M4 删除 `REDIS_MAX_CONNECTIONS` → 1 红；M5 数据目录清单去掉 rabbitmq → 1 红；还原 → 10 绿 | `ruff`/`mypy` 零错误 |
| Task 10 循环 B | 同文件新增 15 用例全红（应用映射 8080、基础设施端口全网卡、Traefik 端口未限定 IPv4、路由 `entrypoints=web` 无 TLS 且 Host 硬编码 `sisys.local`、traefik.yml 无 `ping` 与 `traefik` 入口点且 dashboard 开、健康检查探不存在的 `/health` 与 curl ping、网络无固定网段与 `enable_ipv6`、Traefik 无静态地址）；「RabbitMQ 与迁移容器不映射端口」对现状即绿（特征化） | compose：`networks` 加 `enable_ipv6: false` 与 `ipam` 子网；Traefik 端口 `0.0.0.0:` 前缀、静态 `ipv4_address`、健康检查 `traefik healthcheck --ping`；应用去掉 `ports`、健康检查探 `/api/v1/system/health`、路由 `Host(`${SISYS_HOST}`)` + `entrypoints=websecure` + `tls=true`；五个基础设施服务端口 `127.0.0.1:` 前缀；`traefik.yml`：`dashboard: false`、新增 `traefik` 入口点（`:8080`）与 `ping.entryPoint=traefik` | M1 恢复 8080 映射 → 2 红；M2 路由改回 `web` → 1 红；M3 Redis 端口改回全网卡 → 2 红；M4 `GATEWAY_TRUSTED_PROXIES` 改回内网段 → 1 红；M5 Traefik 端口去 `0.0.0.0:` → 1 红；M6 应用健康检查改回 `/health` → 1 红；M7 dashboard 改回 true → 1 红；M8 去掉 `ping` → 1 红；M9 Traefik 健康检查改回 curl → 1 红；M10 去掉静态地址 → 1 红；还原 → 25 绿 | `ruff`/`mypy` 零错误 |
| Task 10 循环 C | 同文件追加行为断言载体（sed 按行首模式改写六处副作用生成加载副本、PATH 前置替身）与 37 用例：文本守护 4 绿、`bash -n` 3 绿；其余 30 红（nameref 写法首次调用即报错、`.env` 被整体覆写、`SISYS_APP_PORT` 残留、完成信息硬编码 `/opt/sisys` 与 `http://`、无网段核对等）。红阶段三处测试侧修正：循环 C 的 `.env` 读取辅助与循环 A 的 `_env_of` 同名冲突（改名 `_dotenv_of`）；`sudo` 替身多做了 `shift` 把 `docker` 丢掉、命中了宿主上同名的 mailcap `compose` 命令（去掉 `shift`）；`log` 的终端输出与断言输出同在 stdout（断言取最后一行） | `install.sh`：`detect_and_resolve_ports` 三处硬伤修复（区间按值传递、`${!port_ref}` 间接取值、`printf -v` 赋值、`ss` 输出一次性缓存后判定——pipefail 下 `ss | grep -q` 的 SIGPIPE 误判）；新增 `.env` 逐键读写族（`env_file_has_key/get/preflight/set/ensure_key`，不用 `source`；预检白名单四种形态）与网络预检族（`ipv4_to_int`/`detect_server_ip`/`validate_network_layout`——地址落网段且非网关/广播、宿主路由相交判定、排除自有残留网络）；`setup_env_file` 重写（只补缺失键、空值键补缺、`chmod 600`、镜像三元组取既有/环境/缺省、端口键齐全时跳过避让、`SERVER_IP` 每次重新探测、小写局部名 + 回读后 `export`）；`pull_images` 应用镜像名由三元组组装；`check_ports` 去 8080；`show_completion_message` 以 `$(dirname "$CRED_FILE")` 取目录、打印 `https://$SISYS_HOST:$TRAEFIK_HTTPS_PORT` 与回环地址 + SSH 隧道提示、不打印 Dashboard；`check_idempotency` 清单补 rabbitmq；`verify_install.sh` 重写读 `.env` 与探测（经 Traefik `curl -k --resolve`、应用端口「应当不可达」、缺省分支补三键）；安装包 `.env.example` 键集对齐 compose 与脚本引用、去 `SISYS_APP_PORT` | M1 重新打印 `http://$SERVER_IP:$SISYS_APP_PORT` → 3 红；M2 `pull_images` 改回硬编码 → 1 红；M3 对已存在 `.env` 重新生成密码 → 3 红；M4 回读换成 `source .env` → 3 红（含空格值未原样导出）；M5 去掉形态预检 → 8 红（八种样本全部放行）；M6 删去补缺后的逐键回读 → 2 红；M7 空值键当作已有值 → 2 红；M9 `SERVER_IP` 不重新探测 → 1 红；M10 `SERVER_IP` 取首字段 → 2 红；M11 避让函数改回 nameref → 9 红（首次调用即中止连坐 setup 全链）；M12 取值改为变量名 → 3 红；M13 去掉避让赋值 → 2 红；M14 缓存判定改回管道写法 → 1 红（大输出样本）；M15 去掉自有网络排除 → 1 红；M16 相交判定只比网络地址 → 2 红（含「对方是本网段的子网」）；还原 → 93 绿 | `ruff`/`mypy` 零错误；`bash -n` 三脚本通过。**与故事文本的一处差异**：`:364` 的取值故事写作 `local original_port="$port_ref"`（取到的是变量名而非端口值），实现取 `${!port_ref}`（`port_ref` 改为普通变量后间接展开即为端口值——原缺陷是 nameref 上的 `${!ref}` 返回被引用变量名）。**变异施加器的一次纠偏**：首批批量施加把模式名当成了被替换文本、改坏脚本（38 红且 `bash -n` 失败），修正后全部重跑 |
| Task 10 循环 D | 同文件新增迁移服务 4 用例 + `start_services` 失败形态 4 用例 + 完成信息 1 用例 + 验证脚本 5 用例 + `.env.example` 一致性 3 用例：13 红（无 `sisys-migrate` 服务、`up -d` 失败被 `set -e` 静默中止、验证脚本 `source .env` 且无 `--resolve` 探测、`.env.example` 缺 RabbitMQ/JWT/网络键） | compose 新增 `sisys-migrate`（应用镜像、`working_dir: /app`、`python -m alembic … upgrade head`、`restart: no`、PostgreSQL 五键、依赖 PG 健康；应用 `depends_on` 其 `service_completed_successfully`）；`start_services` 以 `if ! up_output=$(… up -d 2>&1)` 捕获失败——迁移容器存在则打印状态/退出码/末 50 行日志、不存在则直接报错，`error_exit` 非零退出；成功返回后轮询确认 `exited` 且退出码 0（上限 300 秒）；新增 `wait_app_healthy`（`APP_HEALTH_TIMEOUT=120` ≥ start_period 30 + interval 15） | D1 依赖条件改 `service_started` → 1 红；D2 迁移命令去掉 `python -m` → 1 红；D3 去掉 `working_dir` → 1 红；D4 失败分支不退出而进入轮询 → 1 红（「容器不存在即退出」）；D5 去掉 `up -d` 失败捕获 → 2 红；还原 → 93 绿 | `ruff`/`mypy` 零错误；`docker compose config` 渲染校验未执行（本会话命令被拒），compose 仅经 `yaml.safe_load` 静态断言 |
| Task 11 | 新建 `tests/unit/architecture/test_arch_api_gateway.py`（SDD 规范验证，非 TDD 单元测试）：首跑 48 用例 3 红——透传面漂移（网关 `exempt` 仅 health/metrics 两条「跳过全部阶段」的规则，登录/刷新/登出走匿名限流但 `AccessLevel.PUBLIC`——透传口径应为 `exempt or access is PUBLIC`）、两处承载标识选错（`test_auth_dependency.py` 以 `reset_auth_context` 承载复用分支断言；迁移服务的断言在安装包测试而非集成文件）；修正后 49 绿 | 五个验证面：①分层守护（接口层新增模块零 infra/composition_root import、domain 新增 7 文件仅标准库与 domain 内部 import、网关链路三模块零旧注入检测端口引用且经 `InjectionDetectorPort`、`auth_enabled` 与 `METRICS_AUTH_ENABLED` 在 `src/` 内除 metrics 配置外零读取——属性/名字/字符串字面量三种形态全覆盖）；②认证入口单一（13 个新增模块零 `JWTService` 引用；接口层零 websocket 路由）；③路由策略对账（透传面 == `_AUTH_EXEMPT_PATHS` 所辖操作；admin 门——`auth.py` 5 处直接判定 + `audit.py` 的 `_require_admin` 及其 5 个调用方——经运行时路由表换算的操作集合与网关 admin 规则双向相等；`/api/v1` 下每个操作都有规则且缺省规则恰一条）；④请求体上限跨层（上传层 ≥ `SINGLE_UPLOAD_THRESHOLD` + 1 MiB 且 ≥ 阈值 + 4×65536 + 64 KiB；批量层 ≥ 上传层且 == 512 MiB 防回潮；归档写归上传层且 ≥ `evidence_blob` max_length + 1 MiB）、幽灵端口清零（三端口 `resolve` 成功、限流器持有 SINGLETON `redis_adapter`）、链路接线断言清单 12 个承载文件与关键标识复核；⑤新增 13 模块的模块级 import 有向图 DFS 判环（`_find_cycle`，含判别力自检） | A1 接口层模块 import infrastructure → 1 红；A2 domain 模块 import pydantic → 1 红；A3 链路模块引用旧注入检测端口 → 1 红；A4 新增模块引用 `JWTService` → 1 红；A5 roles 规则去 admin → 对账红；A6 批量层改 600 MiB → 红；A7 路由级一个 admin 门改角色名 → 对账红；A8 以 `getattr(x, "auth_enabled")` 字符串形态读取 → **首次 0 红**（守护只认属性/名字节点）→ 把字符串字面量与环境键纳入 → 1 红；A9 在 metrics 配置之外读 `METRICS_AUTH_ENABLED` → 1 红；还原 → 49 绿 | `ruff check`/`ruff format --check`（1955 文件）/`mypy src/`（817 文件）/`lint-imports` 5 契约 KEPT 全绿；全量 unit + 契约 14710 绿 |
| Task 12 | 12.1 入口链测量门禁（`TestEntryChainLoad` 两用例）首跑即绿——装配完成后的测量门禁，不含新生产行为（判别力由变异实证，见右）。12.2/12.3 收尾验收场景：feature 追加「源码完成清单逐项确认」「测试完成清单逐项确认」后对账用例 `test_feature_scenarios_all_bound` 红（两场景未绑定）；步骤实现后首跑 1 红——「端口不含旧四方法」按全文判定，被模块 docstring 的版本沿革行触发（口径过严），改为 AST 函数定义判定 | 12.1：`httpx.AsyncClient(ASGITransport)` 串行 200 次已认证 `GET /api/v1/auth/me`（预热 5 次；`time.monotonic` 采样；P95 取升序第 ⌈0.95×N⌉个）< 50 ms × `SISYS_TEST_PARALLELISM`（本地实测 P95 = 2.8 ms）；100 路 `asyncio.gather` 并发全部 200；泄漏断言——redis-py 5.3.1 的异步连接池无公开在用计数，改为 `await pool.get_connection()` 连续取满 `max_connections`（256）条、再 `await pool.release()` 全部归还（实测核实：取满后再取立即抛 `Too many connections`），PG 取 `postgresql_async_engine` 单例的 `QueuePool.checkedout()` 回到并发前基线，断言先于 fixture teardown 关池。12.2：13 个待创建模块存在且可导入；12 项待修改源码标识以 AST 判定（顶层定义 / `register_port` 的 name 与 version 字面量 / `add_middleware` 首参 / import / 函数参数默认值 `Form(max_length=…)` 恰两处 / `_decode` 内 `jwt.decode` 的 `issuer` 与 `audience` 关键字 / 端口方法集 == {evaluate} 且全文件无旧四方法的函数定义 / 运行时导出六类网关异常与三个新值对象）。12.3：31 个测试文件存在（feature + 20 个新增 .py + 10 个扩展的既有测试）；20 个新增测试模块经子进程 `pytest --collect-only -q -o addopts=--strict-markers -p no:cacheprovider` 逐文件计数 > 0（子进程不带 cov 与 xdist——不污染父进程覆盖数据）。12.5 台账核销：`deferred-work.md` 的 7-3 立项前置清单四条补落地核对、`7-2-DF3`/`7-2-OD-8`/`7-2-DF15` 补处置结果、18 条 `7-3-ODn` 补「已落档」；Story 1-12 `:714-715` 与 Story 7-2 `:84`、`:737` 就地加注；故事偏离表 OD-2、OD-15 补收尾注记。12.6 范围边界复核：OD-6、OD-13、OD-17 均带触发条件与归宿登记，k3s 占位注释含移除触发条件。12.7 实机留痕复核：10.17 已如实登记未执行；Task 9、Task 10 完成标准中依赖实机与合入的项保持未勾选 | 12.1——M1 P95 阈值收紧到 0.001 ms → 1 红；M2 网关放行路径每请求泄漏一条 Redis 连接 → 1 红（`Too many connections`）；M3 认证依赖每请求泄漏 PG 连接 → 红（15 连接的测试池被耗尽、请求 500）；M3' 仅首个请求泄漏一条 PG 连接、只跑并发用例 → 1 红（检出数断言）；M3' 在两用例同进程合跑时零红——仅一次的泄漏落在先跑的 P95 用例里、其 teardown 的 `engine.dispose()` 关闭了该连接（变异设计所限，非断言无判别力）。12.2/12.3——M1 `document_upload.py` 一处 `max_length` 改 65535 → 1 红；M2 待创建清单含缺失模块 → 1 红；M3 新增测试清单含零收集文件 → 1 红；M4 测试文件清单含缺失文件 → 1 红；还原后全绿 | 四目录全量回归（`-n 6`）16980 passed / 2 skipped（外部真实端点与真实 LLM 的环境门控）9 分 07 秒，整体覆盖率 94%；`ruff check`/`ruff format --check`（1955 文件）/`mypy src/`（817 文件）/`lint-imports`（5 契约 KEPT）全绿；集成文件 `-n 6` 并行形态连跑 5 次均 14 绿 |
| Task 10 实机验收（Subtask 10.17–10.19，2026-12-06） | 实机首轮：`install.sh` 在 `up -d` 阶段失败——MinIO 崩溃循环（`flag provided but not defined: --keep-etag`）、Neo4j 崩溃循环（`Unrecognized setting … dbms.startup.timeout`）、Qdrant 恒 unhealthy（镜像内无 curl）。静态断言（`TestServiceStartupContract` 6 用例）首跑 6 红——其中 1 条是测试侧误把应用镜像三元组展开成具体镜像名（修正 `_expand_image`：含 `${SISYS_…}` 即视为安装时才定）；真实镜像核对文件首跑 5 红——Qdrant 用例因 `\|\| exit 1` 把「命令不存在」的退出码 127 改写成 1 而空等 180 秒，改为按 shell 报错文本判定工具缺失（6 秒内报出）；Neo4j 探测容器放在 `--network none` 下启动即退出（`InetAddress.getLocalHost()` 解析不了自身主机名），改用临时 internal 网络。预演（临时 compose 副本 + 临时数据目录）依次暴露：Traefik 静态地址被 Neo4j 占用（`Address already in use`）、本机 80/443 被 k3s 以 hostPort 方式占用——经宿主地址访问落到 k3s 的 Traefik（404）、拒绝日志 `client=` 记成 Traefik 的地址 | 修复见 Subtask 10.18、10.19。方案取舍：地址保留首选 `ipam.config.auxiliary_addresses`——实测被 Compose v5.1.0 拒绝（`additional properties 'auxiliary_addresses' not allowed`），仓库文件未改即改走网段高位。**预演中的一次误判（已撤回）**：把工具输出里被转义渲染的反引号读成「应用路由规则混入反斜杠、Traefik 解析不了」，核对字节后确认 compose 原文无误、未作改动——404 的真因是本机 80/443 被 k3s 占用 | 静态：M1–M4（四处缺陷逐个改回）各 1 红、M5（仅 compose 改回 Docker Hub 名）2 红、M6（仅拉取清单改回）1 红；地址：M7（改回 `.2`）3 红、M8（仅 `install.sh` 改回）5 红、M9（仅 `.env.example` 改回）1 红、M10（仅可信代理缺省改回）2 红、M11（改成 `.100`）3 红；日志：M12（改回只取对端）、M13（不传网关请求）各 1 红；全部还原后绿。施加器两次被自身的锚点断言拦住（锚点命中 0 次或 2 次）——均在写入前中止、文件未变，修正锚点后重跑 | `test_delivery_linux_installer.py` 101 绿；`test_integration_linux_installer_images.py` 10 绿 1 跳过；`test_api_gateway_middleware.py` 105 绿；`ruff check`/`ruff format --check`（1956 文件）/`mypy src/`（817 文件）/`lint-imports`（5 契约 KEPT）全绿；四目录全量回归：首次以 `-n auto`（16 worker）运行 16985 passed / 2 failed / 16 skipped（14 分 54 秒）——失败者为 `tests/integration/test_integration_api_gateway.py::TestFullStackRejections::test_path_auth_and_role_rejections_carry_unified_body` 与 `tests/integration/test_integration_hybrid_search.py::TestHybridSearchEndToEnd::test_full_hybrid_search_pipeline`，两例单独重跑通过、网关集成文件在 `-n auto` 下连跑 3 次均 14 绿（失败签名因日志只留尾部而未留存，且该次回归期间开发栈刚恢复、并行做着清理操作）；随后按 Task 12 同一口径重跑：17000 passed / 3 skipped / 0 failed（15 分 40 秒，整体覆盖率 94%；跳过者为两个既有的环境门控用例——外部真实端点与真实 LLM——与本 Story 新增的 1 个：应用镜像缺省名 `docker.io/sisys/app:latest` 不在本机）；实机第三轮以全新数据目录一次装完，八项验收留痕见 Subtask 10.17 |
| 提交门禁修复（Subtask 12.8，2026-12-06） | 首次 `git commit` 被 pre-commit 拦下：MyPy 43 处（16 个测试文件）、Bandit B104 六处、密钥检测七处；其余 10 项钩子通过。此前各 Task 的 mypy 口径是 `mypy src/`（817 文件），未覆盖 tests——钩子口径更宽 | 修复见 Subtask 12.8。排查中的两次订正：密钥检测的首次输出实为七处（工作记录起初只登记五处，复核钩子完整日志后补齐两处——样本令牌与「密钥过短」用例）；样本令牌的行内标注放不进 128 列行宽，基线更新命令被会话权限策略拒绝、未绕过，改为更换样本令牌 | 无变异项（等价重构）：哨兵常量提取后 `"0.0.0.0"` 的既有断言（`resolve_client_ip` 四类回退分支与拒绝日志的对端缺失分支）原样通过 | `ruff check`/`ruff format --check` 全绿；`mypy` 钩子口径（暂存 56 个 `.py`）与全量 `mypy src tests`（1956 文件）零错误；`lint-imports` 5 契约 KEPT；Bandit 与密钥检测按钩子口径通过。受影响的 16 个测试文件回归 673 passed / 1 skipped（应用镜像缺省名不在本机）。提交前四目录全量回归（`-n 6`）两次：均 16999 passed / 1 failed / 3 skipped（12 分 05 秒与 11 分 56 秒，整体覆盖率 94%）——失败者为既有的 `tests/integration/test_integration_hybrid_search.py::TestHybridSearchEndToEnd::test_full_hybrid_search_pipeline`（Story 3.4 的端到端时延门禁：三次采样取最小值 1579 ms 与 1900 ms，门禁 1500 ms；本地并行回归未设 `SISYS_TEST_PARALLELISM`，门禁不随并行度缩放）；该用例单独重跑 3 次、文件级 `-n 6` 均通过，调用链直接构造服务、不引用本 Story 唯一改动的源码模块，文件本身不在本 Story 改动清单内（见遗留动作 ⑭）。此前同口径一次为 17000 passed / 3 skipped（见上一行）。本 Story 的入口链 P95 门禁三次均通过 |
| 收集告警清理（Subtask 12.9，2026-12-06） | 用户贴出并行回归的告警汇总（8 条同源）：`tests/isolation.py:17` 的 `PytestCollectionWarning`，`from: tests/integration/test_integration_api_gateway.py`。单独收集该文件复现 1 条；对照不直接引入 `TestTenant` 的既有集成文件 0 条；全仓仅该文件直接引入此类 | `TestTenant` 声明 `__test__ = False`（见 Subtask 12.9） | 无变异项（不涉及生产行为） | 该文件收集 14 用例不变、告警 0 条；四目录全量只收集 17003 用例、收集告警 0 条；`ruff check`/`ruff format --check`/`mypy` 对 `tests/isolation.py` 通过；网关集成文件 `-n 6` 14 绿、无告警汇总；四目录全量回归（`-n 6`）17000 passed / 3 skipped / 0 failed（10 分 15 秒，整体覆盖率 94%）——遗留动作 ⑭ 的时延门禁用例本次通过 |
| CI 环境下的测试修复（Subtask 12.10，2026-12-06） | CI 的 unit 作业 14 例失败、integration 作业 1 例失败（本地全绿）：替身 `Permission denied`、端口判定「可用」、服务器地址回退为 `172.17.0.3`；断链恢复后仍 503（`Error 111 connecting to host.docker.internal:49213`，解析为宿主网关 `172.17.0.1`） | 替身改 shell 函数；存储地址显式指向回环（见 Subtask 12.10） | 替身函数：M1（端口检测替身忽略注入）3 红、M2（sudo 替身不执行其后命令）22 红、M3（主机名替身忽略注入）3 红；断链恢复用例：M-B1（网关服务把存储异常改为放行）在缺省环境与模拟 CI 拓扑下各 1 红（`assert 401 == 503`）；全部还原后绿 | 复现：CI 同款镜像 + `--tmpfs /tmp` → 修复前 14 failed / 87 passed；`REDIS_HOST=172.17.0.1` → 修复前 1 failed。修复后：本地安装包测试 101 绿、集成文件 14 绿（缺省环境与 `REDIS_HOST=172.17.0.1` 各一次）；模拟 CI 拓扑的容器（同款镜像、root、`--tmpfs /tmp`、`--add-host=host.docker.internal:host-gateway`、`SISYS_TEST_ENV=ci`、服务经宿主网关访问）内 101 绿 + 14 绿；`ruff check`/`ruff format --check`/`mypy` 对两个文件通过；四目录全量回归（`-n 6`）17000 passed / 3 skipped / 0 failed（10 分 32 秒，整体覆盖率 94%，无告警汇总）。**CI 结果（推送 `89d63880` 后）**：单元与集成作业通过（由验收作业得以运行推得）；验收作业失败一例，见下一行 |
| CI 验收作业失败的根因修复（Subtask 12.11，2026-12-06 至 2026-12-07） | CI 验收作业：`test_test_completion_checklist` 的子进程 pytest 启动即崩溃（`/dev/null` 不存在），该作业唯一失败。本机复现三步：单独运行该验收文件不复现（CI 同款容器内 30 绿）；整目录运行复现（`/dev/null` 在作业开始约 63 秒后消失）；时间线把首次缺失定位到 `test_ac8_unsupported_mime` 的 teardown | 该场景样本改用临时文件；`_cleanup` 限定临时目录范围（见 Subtask 12.11）。排查中的两次环境订正：只读挂载仓库时须设 `PYTHONPYCACHEPREFIX`（否则容器读到宿主 pyc 里的绝对路径，pytest-bdd 找不到 `.feature`）；fanotify 探针的掩码两次被内核拒绝（`EINVAL`），未取得进程级证据——以最小复现与用例时间线替代 | 最小复现即判别力：修复前 CI 同款容器内只跑该场景 → 用例通过但 `/dev/null` 被删除；修复后同容器同场景 → 用例通过且设备节点完好。守卫另以 root 直接调用验证：`_cleanup("/dev/null")` 后设备节点完好、临时目录下的样本被清理、空路径与不存在的路径不抛错（一次性探针，未入库） | 修复后 CI 同款容器内整个 `tests/acceptance`：1359 passed / 1 failed / 7 skipped（5 分 16 秒），`/dev/null` 运行前后均为字符设备、全程无消失记录，`test_test_completion_checklist` 通过；唯一失败为既有的 `test_acceptance_unified_cli.py::test_framework_overhead_p95_within_budget`（`P95=872.4ms 超 500ms 预算`，固定时延门禁的并行抖动，见 7-3-DF8 加注）。本地回归（四目录后台全量两次被中止、非测试失败，改为分三段前台运行）：`tests/unit` 12863 passed；`tests/integration` + `tests/contracts` 2770 passed / 3 skipped；`tests/acceptance` 第一次 1366 passed / 1 skipped（未开 `-rs`，该动态跳过未定位；带 `-rs` 重跑 1367 passed / 0 skipped）。`ruff check`/`ruff format --check`/`mypy` 对改动文件通过。**CI 上的最终结果待推送后确认** |

**Task 8 实施要点（「与 Story 91-3 的行级边界」核对清单执行记录，2026-12-05）：**
- ① 只追加：`AuthConfig` 追加两字段、两环境键、两校验项与两个 `__repr__` 字段；`jwt_service.py` 在两个 payload 字典各追加 `iss`/`aud`、访问令牌 `encode` 追加 `headers`、`_decode` 追加两个实参与一条判定、`verify_token` 追加 `typ` 判定——未删除任何既有键、字段与用例
- ② `aud` 存在性校验放在 `_decode` 内（解码之后），四个调用方一致；本 Story 是 `_decode` 解码调用参数的唯一改动方，91-3「新增读取方法不得绕过 `_decode`」继续成立
- ③ `typ` 校验排在 decode 之后；「decode 恰一次、算法集恒为配置的单个算法」由本 Story 自有用例（自建 `wraps` 间谍）承载，不依赖 91-3 将删除的 `TestJWTExpiresAt`
- ④ 91-3 落地后须把 `tests/acceptance/test_acceptance_api_gateway.py` 列入回归面（管理面场景以真实 `JWTService` 签发 admin 角色令牌）
- ⑤ 对方计划用例尚未落地（`refresh_replay_window_seconds`/`session_id` 在 `src/` 与 `tests/` 零命中）——无可跑用例，以本记录的回归面清单替代
- 影响面核对：`auth_service` 工厂 fail-fast 后全部 `create_app()` 依赖 `JWT_SECRET_KEY` 有效——CI 经 act_runner 共享的根目录 `.env` 取值（`ci.yaml` 缓存键含 `.env`；本地密钥 52 字符），无 `.env` 的环境在装配用例上抛 `ConfigurationError` 属预期
- 发现（存量、不在本 Story 范围、未改动）：`exception_handlers.py:509` 手动 `raise TypeError` 与「禁止抛出内置异常」硬约束相抵（Story 7-2 面），建议归契约治理专项

**遗留动作（如实登记，2026-12-06）：**
- ① **实机验收已完成**（Subtask 10.17–10.19，2026-12-06）：原登记「须在独立主机或虚拟机上执行」不成立，已按用户裁定在本开发机执行并留痕；三项未验证见 Subtask 10.17
- ② **k3s Pod 留痕**（Task 9 完成标准第 2 项）：base Deployment 的占位模式环境变量须与新镜像同一提交到达（DC-13）；合入 main 后 dev 约 15–20 分钟自动同步，届时以只读 `kubectl get pods -A` 留痕（合入前基线：default / sisys-dev / sisys-test×2 / sisys-prod×3 均 Running，旧清单）。**留痕（2026-12-08，代码审查 Round 4，只读）**：dev 与 test 已同步新清单且 Running（0 重启）；prod 三个 Pod Running 但仍是旧清单——不在自动同步链路上。**后续（2026-12-08）**：用户手动同步 prod 后复核——Synced / Healthy，三个 Pod Running、0 重启，占位模式变量与新探针在位，镜像未变（`v0.0.6-9d359a6`）；三个环境的 Pod 留痕至此闭合
- ③ **提交约束**：Task 9（镜像入口与 k3s 清单口径）与 Task 10（Linux 安装包）的全部文件须在同一提交内落地；本 Story 的全部改动在本开发会话内未执行 `git commit`
- ④ **AC-8 验证标准第 3 条的留痕口径**：四目录全量并行形态实跑 1 次（16980 passed，9 分 07 秒）+ 集成文件 `-n 6` 并行形态连跑 5 次（均 14 绿）；未做四目录全量连续 5 次（单次约 9 分钟）
- ⑤ **登记（用户裁定不修）**：入口端口被避让到非 443 时，HTTP→HTTPS 自动跳转的 `Location` 不带端口（指向 443）；实测 Traefik v3.6.25 的入口点重定向不接受 `port` 字段（`field not found, node: port`），修正须引入动态配置（file provider + `redirectRegex`）。标准 80/443 部署不受影响——归宿：安装包治理专项
- ⑥ **登记（用户裁定不修）**：安装脚本的端口占用检测基于监听 socket（`ss`），对 hostPort / iptables 型占用是盲区（本机 80/443 被 k3s 占用却报「可用」）——归宿：安装包治理专项
- ⑦ 安装脚本 `start_services()` 失败分支的诊断输出有误导：`up -d` 因依赖失败返回时迁移仍在运行、最终成功，却把其状态与日志当作错误打印，真正原因只在末行（用户裁定不动）——归宿：安装包治理专项
- ⑧ 数据目录已初始化而 `.env` 被重新生成（密码失配）没有预检，报错为一段 Python 调用栈——本会话真实触发一次（预置 `.env` 被重置而数据目录未清除）；`uninstall.sh --purge` 的确认提示缺省为 N、回车即保留数据——归宿：安装包治理专项
- ⑨ `uninstall.sh` 不取消已安排的凭据删除进程，且每次非幂等安装都新安排一个（实测并存两个，均删除同一路径、无害）——归宿：安装包治理专项
- ⑩ 安装前检查报告在重跑场景提示「端口被占用（将自动避让）」，实际因 `.env` 已含全部端口而跳过避让——结果正确、措辞不符——归宿：安装包治理专项
- ⑪ MinIO 社区版已归档（2026-04-25 起只提供源码）、Docker Hub 镜像已下架，CVE-2026-42600 影响含最终版在内的全部版本且无上游修复；替代方案（RustFS、Garage、SeaweedFS）的评估归存储专项；macOS 安装包（`delivery/sisys-macos-installer/dist/Sisys.app/Contents/Resources/docker-compose.yml:123`）仍引用 `minio/minio:latest`（归 OD-6）、`docs/architecture/sisys-testing-framework.md:891` 的示例同——归宿：存储专项 / 安装包治理专项
- ⑫ 本机留下的验收便利（不影响交付物）：`traefik:v3.6` 是 `ghcr.io/traefik/traefik:v3.6.25` 的本地别名——与 Docker Hub `traefik:v3.6` 的多平台索引 digest 逐字相同（`sha256:31267173a15b…`）；本机加速器对 Docker Hub 的 Traefik 层下载卡死，改自 ghcr.io 拉取
- ⑬ 宿主上的验收残留**已清理**（2026-12-06，用户执行 `sudo bash uninstall.sh --purge` 与 `sudo pkill -f "sleep 86400"` 后核对：`/opt/sisys` 与两个 24 小时后删除凭据文件的后台进程已不存在；`/var/log/sisys/` 留存为空目录——卸载脚本只删日志文件、不删目录）；为验收预置的安装包 `.env` 已删除；开发栈恢复基线（7 个容器 healthy、external 网络与 7 个数据卷如初）
- ⑭ **观察项**：四目录全量回归以 `-n auto`（16 worker）运行时两例集成用例各失败一次（本 Story 的 `test_path_auth_and_role_rejections_carry_unified_body` 与既有的 `test_full_hybrid_search_pipeline`），两例单独重跑通过、网关集成文件在该形态下连跑 3 次均通过；失败签名未留存——再次出现时保留 `--tb=long` 输出并定位。**再现（2026-12-06 提交前回归，`-n 6` 口径，连续两次）**：既有的 `test_full_hybrid_search_pipeline` 两次失败，签名已留存——`tests/integration/test_integration_hybrid_search.py:183`：`AssertionError: 端到端延迟 1579ms 超过 1500ms 门禁`（第二次为 `1900ms`）；该门禁取三次采样的最小值、按 `SISYS_TEST_PARALLELISM` 缩放（本地并行回归未设该变量，即 1500 ms 不缩放）。该用例单独重跑 3 次、文件级 `-n 6` 均通过；调用链直接构造检索服务，不引用本 Story 改动的源码模块，文件本身不在本 Story 改动清单内——同形态归 7-3-DF8。同日随后的全量回归（Subtask 12.9 的回归面验证）该用例通过（17000 passed / 3 skipped）
- ⑮ **登记（存量，实机出现）**：compose 的应用服务挂载 `./configs/app:/etc/sisys:ro`（提交 `5fb157053`），而安装包内没有 `configs/app/` 目录——首次 `up -d` 时由 Docker 守护进程自动创建 root 属主的空目录（实机出现于仓库工作区，已 `rmdir`）；应用完全以环境变量为配置、空挂载不影响启动——归宿：安装包治理专项（放入配置样例，或去掉该挂载）
- ⑯ **登记（实施中发现·未经用户裁定是否立项）**：类型存根遮蔽——`redis-om 0.3.5` 带入的 `types-redis 4.6.0` 按 PEP 561 优先于 `redis 5.3.1` 自带的内联类型，mypy 看不到 `Redis.aclose()`；`redis_om` 在 `src/`、`tests/`、`scripts/` 零 import。本 Story 未改动依赖树（超出范围），测试改用仓内既有的 `async with` 客户端写法——归宿：依赖治理（7-3-DF10）
- ⑰ **登记（实施中发现·未经用户裁定是否立项）**：`tests/acceptance/test_acceptance_document_parse.py:109` 与 `tests/acceptance/test_acceptance_ocr.py:42` 的 `_cleanup(path)` 同样对任意存在的路径执行 `os.unlink`（与 Subtask 12.11 修复的缺陷同形态）；两份文件目前没有把临时目录之外的路径写入 `temp_path` 的步骤，故未触发、未改动——归宿：测试治理（7-3-DF11）

### 代码审查记录 Code Review Record（`/bmad-code-review`，C1~C5 循环五轮，2026-12-07 起）

**Review Agent:** Claude Code（glm-5.4）· 主会话统一实施 · 多视角并行调研（受账户 API 速率限制而中止的视角由主会话亲自取证）· C3 方案评审门禁（非「优秀」不改码）· 每轮 C4 提交并推送。发现、方案与评审意见全文见「🔍 代码审查发现 Review Findings」。

| 轮次 | 调研面与定谳 | 修正 | 验证 | 提交 |
|------|-------------|------|------|------|
| Round 1 | 七视角调研：边界与分支巡检、交付面、验收审计（五个子审计）由独立 Agent 完整回报；盲审、安全攻防、限流算法三个视角与「架构测试盲区」「修改的既有测试」两个子审计因账户 API 速率限制中止，关键结论由主会话实测取证（正则耗时、可信代理解析、令牌桶差分、测试基线）。定谳 P0×1 + P1×8 + P2×4 + P3×5，推迟 15 条（DF12 ~ DF26）；被限流中断的视角留待 Round 2 以低并发补做 | P0-01 ~ P3-18 共 18 条全部落码（落码记录见 Review Findings）；C3 首评双「合格」→ 复评「合格」→ 二次确认「优秀」 | 新增 139 例；23 项变异实证逐项转红；四目录回归 17139 passed / 3 skipped | Change Log v1.4.0 |
| Round 2 | 三视角并行（每路明令不分派子 Agent，未再触发限流）：回归核查与传播完备性、架构测试盲区与硬约束自查、测试改动判别力——Round 1 被中断的两个子审计补做完毕；Round 1 的八项契约变更消费方全部同步、六项硬约束自查干净、无回归。定谳 P1×1 + P2×6 + P3×7，推迟 2 条（DF27、DF28）；主会话逐条独立复核并以变异或探针复现关键结论 | R2-01 ~ R2-14 共 14 条全部落码（落码记录见 Review Findings）；C3 首评双「合格」→ 复评「合格·阻断项为零」→ 二次确认「优秀」 | 新增 24 例；14 项变异实证逐项转红；CI 同款容器内安装包测试 139 passed 零跳过；四目录回归（第二遍）17162 passed / 4 skipped | Change Log v1.4.1 |
| Round 3 | 两路并行深度推演（网关核心的边界与组合交互、交付面与跨修复交互；实验一律在 /tmp 副本或内存替身上）。定谳 P1×1 + P2×4 + P3×5，推迟 5 条（DF29 ~ DF33）；优先级按评审意见调整两处（幂等检查 P1→P2、迁移判断 P1→P3）；主会话逐条独立复现或对上代码位 | R3-01 ~ R3-10 共 10 条全部落码（落码记录见 Review Findings）；C3 首评双「合格」→ 复评「合格·余一条」→ 二次确认「优秀」 | 新增 150 例；15 项变异实证逐项转红（含一条自写恒真用例经补强后才具备判别力）；CI 同款容器内安装包测试 169 passed 零跳过；四目录回归 17312 passed / 4 skipped（验收第二遍） | Change Log v1.4.2 |
| Round 4 | 纯验证：两路独立核验（42 条修复逐条在位 + 用例数实数对账 + 规范正文对实现；旧标识符全仓 grep + 台账与变更日志对账 + 测试载体与文档）。42 条全部在位、数字全部对账；发现十条传播漏网与同型残留（一处代码：`up -d` 失败分支的日志循环漏 `|| [ -n "$line" ]`；其余为清单、文档与注释）并订正——均为已获「优秀」的方案的落码不全，不涉及新方案 | 十条订正全部落位（记录见 Review Findings「Round 4 纯验证」） | 安装包 170 passed；`tests/unit/architecture` 1268 passed | Change Log v1.4.3 |
| Round 5 | 独立收敛终审（全新上下文的终审员，六节取证、不采信自报）：判定收敛——零 P0/P1 残留；10 项关键修复双向取证全部一致；门禁与红线全绿；台账与用例数全部对账 | 七条记录级特权发现清偿（记述订正两处、架构目录树补四个模块、台账字段与标题对齐、吸附去向措辞、DF31 并入新残余面、状态流转）；登记 `7-3-DF34` | 终审实跑 `tests/unit` 13179 passed；`tests/unit/architecture` 1268 passed | Change Log v1.5.0（收敛提交） |
| 裁定清偿 | 用户裁定（2026-12-08）：`7-3-DF34` 采纳「手写薄计数包装」；prod 由用户手动同步，主会话只读复核并留痕 | 网关集成测试三处 `unittest.mock` 用法改为手写包装 / 哨兵（含一处同族位点）；发布链两个缺口登记 `7-3-DF35` | 两份集成测试经真实服务 21 passed；五项变异实证逐项转红；prod Synced / Healthy、3/3 Running | Change Log v1.5.1 |

### 文件清单 File List

**创建的文件/Created Files:**
- `_bmad-output/implementation-artifacts/stories/7-3-api-gateway-unified-entry.md`
- 源码（13）：
  - `src/domain/exceptions/gateway_exceptions.py` - 网关异常族（六类）
  - `src/domain/ports/rate_limiter.py` - 令牌桶基础端口（`RateLimiterPort`）
  - `src/domain/ports/injection_detector.py` - 注入检测基础端口（`InjectionDetectorPort`）
  - `src/domain/services/gateway_route_policy.py` - 路由策略模型（`RouteRule` / `GatewayRouteTable` / `AccessLevel` / `BodyLimitTier`）与缺省路由表
  - `src/domain/value_objects/gateway_request.py` - 网关准入请求值对象
  - `src/domain/value_objects/gateway_decision.py` - 网关准入决策值对象
  - `src/domain/value_objects/rate_limit_policy.py` - 令牌桶策略值对象（`TokenBucketPolicy`）
  - `src/infrastructure/config/gateway.py` - `GatewayConfig`（16 个 `GATEWAY_*` 键）
  - `src/infrastructure/security/api_security_service_impl.py` - 网关服务实现（阶段编排）
  - `src/infrastructure/security/token_bucket_rate_limiter.py` - Redis 令牌桶实现（Lua 原子脚本）
  - `src/infrastructure/security/injection_detector_impl.py` - 正则注入检测实现
  - `src/interfaces/api/auth_context.py` - 请求级认证上下文
  - `src/interfaces/api/middleware/api_gateway.py` - 网关中间件（HTTP 适配与响应格式化）
- 测试（22）：
  - `tests/acceptance/test_acceptance_api_gateway.feature` / `.py` - 29 个验收场景与 BDD 步骤实现
  - `tests/contracts/test_port_contract_api_gateway.py` - 三端口的注册/解析/接口维度与门禁判定
  - `tests/contracts/test_api_contract_api_gateway.py` - OpenAPI 契约维度 + 共享构造渲染的错误体
  - `tests/integration/test_integration_api_gateway.py` - 真实 Redis 原子性、全量装配真实链、入口链性能与并发
  - `tests/integration/test_integration_linux_installer_images.py` - 安装包 compose 与真实镜像的一致性核对（实机验收新增）
  - `tests/unit/architecture/test_arch_api_gateway.py` - SDD 架构约束验证
  - `tests/unit/domain/exceptions/test_gateway_exceptions.py`、`tests/unit/domain/services/test_gateway_route_policy.py`、`tests/unit/domain/value_objects/test_gateway_request.py` / `test_gateway_decision.py` / `test_token_bucket_policy.py` / `test_api_security_result.py` - 领域层单元测试
  - `tests/unit/infrastructure/config/test_gateway_config.py`、`test_app_image_entrypoint.py`、`test_app_image_dockerfile.py`、`test_delivery_linux_installer.py` - 配置与交付面断言
  - `tests/unit/infrastructure/security/test_api_security_service.py`、`test_token_bucket_rate_limiter.py`、`test_injection_detector.py` - 基础设施单元测试
  - `tests/unit/interfaces/api/test_auth_context.py`、`tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` - 接口层单元测试

**修改的文件/Modified Files:**
- 源码：`src/composition_root.py`（网关端口注册、`api_gateway_wiring()`、`auth_service` 工厂改调 `load_auth_config()`）、`src/entrypoints/api_app.py`（挂载 `ApiGatewayMiddleware`、文档开关）、`src/domain/ports/api_security_service.py`（v2.0.0 单一 `evaluate` 入口）、`src/domain/value_objects/api_security_result.py` 与其 `__init__.py`（移除 `AuthValidationResult`、导出三个新值对象）、`src/domain/exceptions/__init__.py` 与 `_code_ranges.py`（六类网关异常、`gateway` 子域）、`src/infrastructure/config/auth.py`（`jwt_issuer`/`jwt_audience`、`load_auth_config()`）、`src/infrastructure/security/jwt_service.py`（`typ=at+jwt`、`iss`/`aud` 的签发与校验）、`src/interfaces/api/auth.py`（认证复用分支）、`src/interfaces/api/exception_handlers.py`（`build_domain_error_response` 与六条映射）、`src/interfaces/api/document_upload.py`（`metadata` 长度上限）、`src/domain/exceptions/base_exceptions.py`（共享脱敏正则补行首锚点与凭据类参数名集合，`is_sensitive_query_param_name` 为名称集合的唯一事实源——代码审查 Round 3）
- 类型存根：`stubs/jsonschema/__init__.pyi`（`Draft202012Validator`——网关契约测试的 `import-untyped` 修复）
- 测试基建与既有测试：`tests/environments.py`、`tests/contracts/test_port_contract_equilibrium.py`、`tests/unit/domain/exceptions/test_base_exceptions.py`（URL 敏感参数脱敏）、`tests/unit/domain/exceptions/test_code_ranges.py`、`tests/unit/infrastructure/config/test_auth_config.py`、`tests/unit/infrastructure/config/test_k8s_config.py`、`tests/unit/infrastructure/security/test_jwt_service.py`、`tests/unit/interfaces/api/test_auth_dependency.py`、`tests/unit/interfaces/api/test_document_upload_routes.py`、`tests/unit/interfaces/api/test_exception_handlers.py`、`tests/integration/test_session_middleware_wiring.py`、`tests/isolation.py`（`TestTenant` 显式声明不参与收集）、`tests/acceptance/test_acceptance_document_parse_extended.py`（收尾清理函数限定临时目录范围）
- 文档：`docs/api/openapi.yaml`、`docs/architecture/architecture.md`、`docs/architecture/interface-design.md`、`docs/architecture/sisys-uni-exception-design.md`、`.env.example`
- 交付面：`scripts/entrypoint.sh`、`deploy/docker/dockerfile.app`、`deploy/kubernetes/apps/sisys/base/deployment.yaml`、`deploy/kubernetes/apps/sisys/base/service.yaml`、`deploy/kubernetes/apps/sisys/base/prometheus-servicemonitor.yaml`、`deploy/kubernetes/metrics/prometheus.yaml`、`delivery/sisys-linux-installer/linux/docker-compose.yml`、`delivery/sisys-linux-installer/linux/install.sh`、`delivery/sisys-linux-installer/linux/.env.example`、`delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml`、`delivery/sisys-linux-installer/tests/verify_install.sh`
- 台账与关联故事：`_bmad-output/implementation-artifacts/deferred-work.md`、`_bmad-output/implementation-artifacts/sprint-status.yaml`、`stories/1-12-equilibrium-level-3-compliance.md`（Subtask 5.24/5.25 的承接注记）、`stories/7-2-rest-api-interface.md`（`:84` 归宿改判注记、`:737` 承接结果注记）

---

## 📊 故事详情 Story Details

| 配置项 | 值 |
|--------|-----|
| **Story ID** | 7.3 |
| **Story Key** | 7-3-api-gateway-unified-entry |
| **File** | `_bmad-output/implementation-artifacts/stories/7-3-api-gateway-unified-entry.md` |
| **Status** | `done` |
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
| OD-1 | **网关形态与 ADR-010 字面不同** — 描述：ADR-010 与 epics 的 Given 写的是外置网关「Kong/Traefik」；本 Story 落地为进程内网关链（`create_app()` 装配），Traefik 只承担传输层入口（Linux 安装包内随本 Story 配置可达）。OSS Traefik 缺角色路由与注入检测，JWT 插件属商业版，Kong OSS 限流无令牌桶 — 触发条件：首次生产部署（届时评估在 Traefik 叠加 IP 级粗粒度限流、请求行与请求头的解析层上限、未被应用捕获的 500 响应的安全头兜底）— 归宿：交付加固专项 — 承接方：届时立项（随 Subtask 0.8 登记 `deferred-work.md`） | 交付加固专项 |
| OD-2 | **epics 名义测试文件不落位** — 描述：epics 指定 `tests/unit/interfaces/test_api_gateway.py`、`tests/integration/test_api_gateway_integration.py`、`tests/e2e/test_api_gateway_e2e.py`；按项目四目录规范与功能性命名落位（映射见「测试分类与归属」注记），端到端语义由验收承载 — 触发条件：`tests/e2e/` 目录启用时 — 归宿：Story 维护期 — 承接方：本 Story 收尾注记 **【收尾注记（2026-12-06）：映射落位——`tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`（名义 `tests/unit/interfaces/test_api_gateway.py`）、`tests/integration/test_integration_api_gateway.py`（名义 `tests/integration/test_api_gateway_integration.py`）、`tests/acceptance/test_acceptance_api_gateway.feature` / `.py` 承载端到端语义（名义 `tests/e2e/test_api_gateway_e2e.py`）；`tests/e2e/` 目录仍未启用，触发条件保留】** | — |
| OD-3 | **PT-03 防伪造 X-Tenant-ID 无法在本 Story 闭环** — 描述：7-2-OD-8（`deferred-work.md:467`）把 PT-03 归到 7-3，但 JWT 无租户声明、`User` 实体无租户字段，网关没有可信租户来源可提取注入。补偿控制：限流键不取 `X-Tenant-ID`（PT-15 闭合）、文档端点与指标端点在入口收口；差距：文档族 8 个端点仍按客户端头选取租户，跨租户读写只能由多租户专项关闭 — 触发条件：多租户专项立项（须在 Story 91-3 之后——租户应进会话快照而非仅令牌声明）— 归宿：多租户专项 — 承接方：届时立项 | 多租户专项 |
| OD-4 | **限流缺省值与 `GATEWAY_*` 配置字段属架构扩展** — 描述：PRD、epics 与 architecture.md 对速率/突发数值零定义，NFR-IF-05「速率限制准确率 100%」无口径；16 个配置字段在架构中无既有定义 — 触发条件：压测基线到位或架构评审 — 归宿：架构评审 — 承接方：ADR-010 修订文本登记缺省值，评审时复核 | 架构评审 |
| OD-5 | **openapi 不逐操作挂 429/413/411 响应引用，存量 `ErrorResponse` 的漂移不随本 Story 清理** — 描述：只在 `components.responses` 定义（引用新增的 `DomainErrorResponse`）并在 `info.description` 说明；既有的 `ErrorResponse`（`openapi.yaml:2752-2759`，`required: [detail]`）与运行时统一错误体不一致——它被约 30 处既有操作引用，并被 `tests/contracts/test_api_contract_rbac.py:110-113` 硬锁，本 Story 不动它；7-2 的约束性声明「7-3 不扩契约」与既有对账用例的稳定面优先 — 触发条件：契约治理专项（Story 7.6 协同）— 归宿：契约治理专项 — 承接方：届时立项 | 契约治理专项 |
| OD-6 | **Windows 与 macOS 安装包不随本 Story 收口** — 描述：两包是与 Linux 版互不复用的独立副本，没有 Traefik，镜像名与文档停留在旧版本，环境变量名同样与应用不符（用户裁定：收口范围为 Linux 安装包 + k3s 清单口径）— 触发条件：安装包治理专项立项 — 归宿：安装包治理专项 — 承接方：届时立项（Task 0 落档 `deferred-work.md`） | 安装包治理专项 |
| OD-7 | **CORS 策略不在本 Story** — 描述：7-2（`:721`）把「CORS 零配置」归到 7-3/部署面；本 Story 没有合法来源清单，预设即臆测 — 触发条件：浏览器前端接入立项（Story 7.4、Epic 21/22）——届时预检请求（OPTIONS）须在路由策略中透传 — 归宿：前端集成专项 — 承接方：届时立项 | 前端集成专项 |
| OD-8 | **refresh/logout 弱形态收口的归宿由 7-3 改判 91-3** — 描述：7-2（`:84`）注记「既有弱形态…收口归 7-3」；应用侧的端点语义改造（登出吊销会话、刷新轮换、补 401/503）已由 Story 91-3 承载，网关侧只负责把它们列入透传面（台账约束②）— 触发条件：Story 91-3 实施 — 归宿：Story 91-3 — 承接方：Story 91-3 | — |
| OD-9 | **注入检测不扫描请求体** — 描述：`interface-design.md:1512` 要求防 SQL/XSS 注入，未限定范围；本 Story 只检路径、查询串与请求头——文档正文天然含代码与 SQL 样例，请求体由应用层 Schema 校验与参数化查询防护 — 触发条件：安全检测引擎专项（WAF 或 ML 分类器）立项 — 归宿：安全检测引擎专项 — 承接方：届时立项（`InjectionDetectorPort` 即替换点） | 安全检测引擎专项 |
| OD-10 | **性能口径与可用性的承载方式属架构扩展** — 描述：epics「Gateway 路由延迟 P95<50ms」无测量对象定义，architecture.md 无对应 NFR（「路由决策延迟」特指 UDMR）；「API 可用性≥99%」不可在测试中证明 — 触发条件：性能基线专项或架构评审 — 归宿：架构评审 — 承接方：同 OD-4 | 架构评审 |
| OD-11 | **网关时延指标与拒绝事件不进指标体系与事件总线** — 描述：`MetricsPort` 无通用计数器与直方图；异常指标 `sisys_exception_total` 也未接入 `/api/v1/system/metrics` 端点（`metrics` 端口工厂不聚合 `exception_metrics`）——网关拒绝事件只经结构化日志与该指标的进程内计数呈现，不发布领域事件 — 触发条件：可观测性专项（7-2 OD-9 关联）或安全事件管道立项 — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-12 | **等保接线遗留不随本 Story 清除** — 描述：`storage_encryption_service`、`container_security_service` 两个幽灵端口与 `equilibrium_security` 路由挂载（该路由以模拟数据作答——`equilibrium_security.py:237-248`，`/intrusions/stats` 被先声明的 `/intrusions/{event_id}` 遮蔽——`:258`、`:325`）仍归等保合规接线专项；`7-2-DF3` 的论据就地勘正 — 触发条件：等保合规接线专项立项 — 归宿：等保合规接线专项 — 承接方：届时立项 | — |
| OD-13 | **k3s 运行环境不在本 Story** — 描述：集群内没有应用的任何依赖服务与 Secret，入口以显式占位模式过渡（`SISYS_ENTRYPOINT_MODE=placeholder` 写入 base Deployment）；IngressRoute、各环境 Secret、依赖服务、REST 进程内存上限、`JWT_SECRET_KEY` 的注入方式与数据库迁移都待专项。应用只有一条健康路由，就绪探针与存活探针打同一端点——限流存储不可达期间 Pod 仍为 Ready 而返回 503，独立的就绪端点同归专项；接入 Ingress 或入口控制器时 `GATEWAY_TRUSTED_PROXIES` 须指向其地址段 — 触发条件：k3s 运行环境专项立项（届时移除占位模式环境变量与对应断言）— 归宿：k3s 运行环境专项 — 承接方：届时立项 | k3s 运行环境专项 |
| OD-14 | **角色路由只做粗粒度功能级** — 描述：`interface-design.md:1511` 要求「精细路由控制」；网关只覆盖 admin 路由族的功能级授权（OWASP API5:2023），对象级授权（API1:2023）与对象属性级授权（API3:2023）留在应用层 — 触发条件：授权深度治理立项 — 归宿：授权深度治理专项 — 承接方：届时立项 | 授权深度治理专项 |
| OD-15 | **实施指南引用悬空** — 描述：epics（`:2732-2733`）指向 `sdd-tdd-fusion-guide.md` 的「接口层测试示例」，该节不存在 — 触发条件：Story 维护期 — 归宿：维护期随手项 — 承接方：本 Story 收尾注记 **【收尾注记（2026-12-06）：`docs/developer/sdd-tdd-fusion-guide.md` 的「接口层测试示例」节在收尾时仍不存在（全文检索零命中）；本 Story 的接口层测试事实先例为 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`（`ASGITransport` 载体）与 `tests/integration/test_integration_api_gateway.py`（全量装配真实链）——补写该节仍为维护期随手项】** | — |
| OD-16 | **Linux 安装包 HTTPS 取 Traefik 默认自签证书** — 描述：路由可达但浏览器告警，未提供客户证书的挂载点（用户裁定）— 触发条件：出现企业证书需求 — 归宿：安装包治理专项 — 承接方：届时立项 | 安装包治理专项 |
| OD-17 | **同族遗留不随本 Story 修复（新发现）** — 描述：①dev 与 prod 两个 overlay 的 `kustomization.yaml` 各有重复的 `patches:` 键，后者覆盖前者（`dev/kustomization.yaml:38`、`:70`，`prod:38`、`:70`；test 只有一个键，其 Deployment 补丁生效）；②ServiceMonitor 不在 kustomization 资源列表且 `matchNames` 与实际命名空间不符，Prometheus `sisys-app` 任务的标签选择器与 Service 实际标签不符；③`dockerfile.app:43` 构建期类型检查用了 `--ignore-missing-imports` 并以 `\|\| echo` 吞掉结果；④应用没有首个管理员账号的初始化路径，而安装脚本打印 admin 凭据；⑤安装包 `.env.example:5` 的仓库地址与 `install.sh:434` 写入的不一致；⑥交付形态没有嵌入服务；⑦`deploy/kubernetes/k8s/` 下两份旧清单（探针 `/health/live`、`/ready`、`/startup`，注解 `/metrics`，镜像 `app:latest`）不在 AC-11 范围；⑧安装包的 Redis 无密码（本 Story 后只绑回环，加密码与安装脚本生成凭据另案）— 触发条件：随各自专项立项 — 归宿：分属 k3s 运行环境、安装包治理、构建链治理专项 — 承接方：届时立项 | —（由 Subtask 0.8 ④ 登记，分属各专项） |
| OD-18 | **访问令牌只部分对标 RFC 9068** — 描述：补齐 `typ=at+jwt` 与 `iss`/`aud` 的签发和校验，但不加 `client_id` 声明（本仓无 OAuth 客户端概念）、不强制 RS256（RFC 9068 §2.1 要求支持 RS256；密钥形态见 DC-10）；`jti` 由 Story 91-3 补 — 触发条件：接入外部资源服务器或授权服务器时 — 归宿：安全加固专项 — 承接方：届时评估 | 安全加固专项 |
| OD-19 | **限流维度不设角色层** — 描述：`interface-design.md:1510`（§8.3）写「按用户/角色限流」；本 Story 落地为 IP、认证端点、用户三层，角色维度没有独立的配额口径 — 触发条件：架构评审 — 归宿：架构评审 — 承接方：Subtask 0.5 同步该节的落地口径，评审时复核 | 架构评审 |
| OD-20 | **分块请求在应用内拒绝、不在边缘缓冲** — 描述：带 `Transfer-Encoding` 的请求一律 411；在边缘把分块请求缓冲成定长（Traefik `buffering` 中间件）可让分块客户端照常工作，但会为大文件上传增加一次落盘；脚本经 EVAL 每次随请求传输（`L1CachePort` 无 `evalsha`）— 触发条件：出现必须支持分块上传的客户端，或入口链的 Redis 往返带宽成为瓶颈 — 归宿：交付加固专项 — 承接方：届时评估 | 交付加固专项 |
| OD-21 | **批量上传的单请求上限由名义 20 GB 收至 512 MiB，且三层上限都只约束单请求** — 描述：应用层 `MAX_BATCH_SIZE` 允许单批 20 GB，但批量端点把每个文件整体读入内存（`document_upload.py:230`——内存峰值约为最大的单个文件加全部不超过 1 MiB 的小文件之和；超过 1 MiB 的表单文件先落盘到 `/tmp`，处理器另写一份临时文件（`:238-240`），`/tmp` 占用约为请求体中大文件部分的两倍），容器内存上限 4 GiB——网关按应用实际可处理的量取 512 MiB（可配，`GATEWAY_MAX_BODY_BYTES_BATCH`），更大的批量须拆成多个请求或走分片接口。三层上限都不约束并发：同一账号并发发送多个大请求的总内存与 `/tmp` 占用不受网关约束（安装包 compose 没有 `/tmp` 的 tmpfs，k3s 的 `/tmp` 是无 `sizeLimit` 的 emptyDir、也没有 ephemeral-storage 限额）；解析后的堆内存靠上传与批量端点 `metadata` 字段的 65536 字符上限兜底 — 触发条件：批量处理器改为流式处理（或容器内存上限显著提高）时回调该缺省值；并发与临时盘的治理归文档上传治理专项 — 归宿：文档上传治理专项 — 承接方：届时评估 | 文档上传治理专项 |
| OD-22 | **MinIO 镜像引用由 Docker Hub 改为 Harbor（实机验收新增）** — 描述：`minio/minio` 自 2026-09-12 起不再能从 Docker Hub 拉取（`apache/gravitino#13111`），安装包 compose 与 `install.sh` 拉取清单改引用 `harbor.sisys.local/sisys/tools/minio:RELEASE.2025-09-07T16-13-09Z`（与 Qdrant 镜像同一做法；Harbor `sisys` 为普通项目、匿名可拉取）；镜像本体未变（digest `sha256:a1a8bd4ac40a…`）。MinIO 社区版已归档、无后续安全更新（CVE-2026-42600）— 触发条件：替换对象存储（RustFS、Garage、SeaweedFS 等）或安装包治理专项立项 — 归宿：安装包治理专项 / 存储专项 — 承接方：届时评估（macOS 安装包仍引用 Docker Hub 名，归 OD-6） | 安装包治理专项 |
| OD-23 | **Traefik 静态地址缺省值由 `.2` 改为 `.250`（实机验收新增）** — 描述：内置 IPAM 从网关后的首个地址起向上动态分配，Task 10 循环 B 给 Traefik 配的低位静态地址会被先启动的容器占用（实机被 Neo4j 占用，Traefik 启动即失败）；Compose v5.1.0 不接受 `ipam.config.auxiliary_addresses`，无法从机制上保留地址，改取网段高位并留注释。隐含前提：同一网络内同时运行的容器数远小于 248（本栈固定 9 个）— 触发条件：compose 服务数量增长到接近 248 个，或 Compose 支持地址保留 — 归宿：Story 维护期 — 承接方：本 Story 收尾（`test_traefik_static_address_stays_above_dynamic_range` 锁定下界） | — |

> **台账补登（代码审查 Round 1，2026-12-07）：** OD-22 与 OD-23 此前只在故事文件内、未进 `deferred-work.md`（偏离声明的归宿须进台账）；已在该文件「Story 7-3 代码审查 Round 1」一节补登。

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

**Round 2（2026-12-04，v1.2.1）——49 项：P0×3 + P1×15 + P2×18 + P3×13**
取证方式：三路 D1（修复台账逐行实证 72/72 / 14 组机制组合推演 / 增量面可实施性走查——逐循环核对红、绿、变异三阶段）+ 两路 D2（安全复审——对 uvicorn 的 httptools 与 h11 两种实现各发 17 条原始报文实测；边界条件猎手因 API 限流在起步时中断，由主会话承接穷举）。关键结论均经主会话对照源码或复跑探针亲手核实。
**Round 1 自引入缺陷的形态**（本轮 15 行台账问题与 3 条 P0 的来源）：误删既有条目（多 worker 部署注记）、把基线正确的矩阵引用改错、修复只做了一半（镜像拉取改为按 `.env` 组装，却漏了安装脚本会覆写 `.env`）、新写的断言不可满足（两条路径的响应头逐字节相等）、规格里的命令在目标环境必然失败（`alembic` 可执行文件）。教训：大批量修订后的下一轮必须包含「相对修订前基线的差集审查」与「在目标环境里把规格的命令真实走一遍」，不能只审新增面。
对 Round 1 台账的勘误（原行保留）：R1-04 的取值依据应为 `SINGLE_UPLOAD_THRESHOLD`（非分片单文件边界）而非 `XLARGE_PART_SIZE`，批量层由 20 GiB 改为 1 GiB（见 R2-17）；R1-41 重写的矩阵把循环 D 错标（见 R2-11）；R1-62「补入一行」实为扩展基线已有的行，其行号 `test_app_lifespan.py:163-172` 实为 `:163-174`（见 R2-45）；R1-05 的 `chunked` 定义与同轮 Task 7、设计要点的口径不一致（见 R2-04）。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R2-01 | 一次性迁移服务的命令写成 `alembic -c … upgrade head`——镜像依赖以 `--no-root` 安装、`PYTHONPATH` 是 `/app/src`，可执行文件的 `sys.path[0]` 是 `.venv/bin`，`env.py` 的 `from src.…` 必报 `No module named 'src'`；迁移容器崩溃，应用因依赖条件永不启动；另漏「迁移容器接入 `sisys-network`」 | P0 | 命令改 `/app/.venv/bin/python -m alembic -c … upgrade head`（与 `python -m uvicorn` 同理）；Task 10 循环 D 补网络接入与命令文本断言；依据写入 AC-12、网络形态表、DC-18 |
| R2-02 | `install.sh` 的 `setup_env_file()` 先于 `pull_images()` 执行并以 heredoc 无条件覆写 `.env`（写死 `docker.io`/`sisys`/`latest`）——Round 1 的「按 `.env` 组装镜像名」修复落空，实机验收仍会在拉取阶段硬退出；失败后重跑还会重新生成 `POSTGRES_PASSWORD`，与已初始化的数据目录永久失配 | P0 | `.env` 已存在时只补缺失键、不覆盖既有值；镜像三元组取自既有 `.env` 或环境变量；Task 10 循环 C 补断言与变异；实机清单增幂等重装一步（AC-12、设计要点） |
| R2-03 | 契约测试要求渲染出的错误体符合既有 `ErrorResponse`（`openapi.yaml:2752-2759`）——该 schema 是 `required: [detail]`，运行时错误体是 `{error, request_id}`，且被 `test_api_contract_rbac.py:110-113` 硬锁：不改必红、改了连坐 | P0 | 新增 `DomainErrorResponse`，五个组件级响应与契约测试改引用它；既有 `ErrorResponse` 不动，存量漂移登记 OD-5（API 契约、AC-9、Task 0.4 与 7D、回归面清单） |
| R2-04 | `chunked` 在数据模型、AC-5 与 Task 7、设计要点中有两种定义；按「带 `Transfer-Encoding` 且无 `Content-Length`」实现时，同时携带两个头的请求可绕过请求体上限——实测 uvicorn 的 h11 实现会把该请求放行到应用（httptools 实现才在解析层拒绝）；`chunked=False` 之后跟无缺省字段，dataclass 无法构造 | P1 | 统一为「请求带 `Transfer-Encoding` 头即拒（不论是否同时声明长度）」，不可解析的声明长度同 411；可选字段一律带缺省并后置（AC-5、数据模型、异常契约、场景表、Task 6A/7B） |
| R2-05 | 429 经异常抛出时丢失桶回满时刻——`GatewayRateLimitedError.context` 只有 `tier`/`limit`/`retry_after`（到下一个令牌的秒数），中间件无法产出 `X-RateLimit-Reset`；`tier` 的取值与 `remaining` 的定义未钉 | P1 | `context` 增 `reset_at`；`tier ∈ {ip, auth, user, user_upload}`；`remaining` 定义与数值不等式的前提写入 AC-4、异常契约、端口契约、Task 1A/6B/7C |
| R2-06 | Task 7 循环 C 的「同一个 `AuthenticationError` 经两条路径渲染，响应体与响应头逐字节相等」不可满足——网关 401 多出安全头，路由级放行响应多出 `X-RateLimit-*` | P1 | 改为「响应体与基础错误头（`X-Error-Code`/`WWW-Authenticate`/`Content-Type`）逐字节相等；网关多出的恰为 AC-6 的安全头」 |
| R2-07 | Task 2 时序撞车：循环 A 删除 `AuthValidationResult`，而端口文件在循环 C 之前仍在导入它——循环之间全仓 `ImportError`；循环 C 的红格断言两个新端口已注册与实现可调用，而注册在 Task 4/5、实现在 Task 6——循环 C 无法转绿、变异方向反转 | P1 | 值对象移除挪到循环 C 绿格；循环 C 只断言 v2 方法面、门禁判定与注册元数据；注册与实现维度明确留在 Task 0 的红用例、分别到 Task 4/5/6 转绿 |
| R2-08 | Task 7 循环 D 的变异「把网关挂到 Session 外层 → 层序断言必红」方向写反——网关本就在 Session 外层 | P1 | 改为「挂到 Session 内层（或 ExceptionContext 外层）」 |
| R2-09 | `api_gateway_wiring()` 的五个键只笼统写作「惰性绑定」——`service`/`metrics` 须是零参 getter（lifespan 单测以封闭字典替换 `resolve`），`config` 构造期即得；先写循环 B/C 再写循环 D 会返工 | P1 | 钉死中间件构造签名与五键的精确类型（Task 7 循环 B/D、设计要点） |
| R2-10 | Task 8 循环 A 的红格提前断言「签发者或受众为空即校验失败」，而两个字段与校验在循环 B 才加入——循环 A 的绿阶段不可达 | P1 | 循环 A/B 换序（先加字段，再加受校验的加载）；矩阵同步 |
| R2-11 | 追溯矩阵把 Task 7 循环 D（7.13–7.16）的全部承载项错标为 7.9–7.12，并把基线正确的 AC-1 引用改错；另漏 0.7–0.9、2.1–2.4、11.3、11.5 与 Task 11 的四条关联 | P1 | 重写矩阵并加 0.7 的总注 |
| R2-12 | AC-5 的阶段定码顺序与中间件实际执行顺序冲突——体量判定在适配器、先于 `evaluate()`（即先于路由策略判定与路径规范性），且对豁免路由同样生效，而 AC-5 把 `path_validation` 排在前、并把体量上限挂在「非豁免请求」下 | P1 | AC-5 改按真实执行顺序陈述：`request_size` 最先、对全部请求生效；端口契约与设计要点同步 |
| R2-13 | Bearer 提取的规则只作了文字描述——自写解析会与 `oauth2_scheme` 偏离（`split` 遇无参 `Bearer` 即异常、把制表符当分隔符、取最后一个重复头），复用失效 | P1 | 钉死为复用 `request.headers.get("Authorization")` 与 `fastapi.security.utils.get_authorization_scheme_param`，三个边界输入进断言清单（AC-6 相关的 Task 7B、设计要点） |
| R2-14 | 组合冲突：验收「存活探测不受限流影响」「存储不可达」要求指标端点 200，而身份隔离一律用 `198.18.0.0/15`——该段访问指标端点必 403，场景不可构造；退回 `127.0.0.1` 则与全量并行共用一个桶；集成文件以紧配额/断链重建的单例不清理会污染同 worker；「头缺失即告警」会让全部回环直连请求刷 WARNING | P1 | 地址分两段（`198.18.0.0/15` 与内网段 `10.255.0.0/16`）；集成与验收文件都双清单例；头缺失或为空时静默回退（AC-6、验收规范、隔离约束、Task 7B/D） |
| R2-15 | `install.sh` 开头 `set -euo pipefail`：迁移失败使 `docker compose up -d` 返回非零，脚本在健康检查之前被静默中止——Task 10 写在「健康检查之后」的退出码核对成为死代码 | P1 | `up -d` 失败即显式捕获：等迁移容器进入 `exited`、核对退出码、打印其日志并 `error_exit`（Task 10 循环 D、AC-12） |
| R2-16 | Traefik 对外端口不限定地址时 Docker 同时监听 `[::]`；`sisys-network` 为 IPv4-only，IPv6 入站经用户态代理转入后来源被改写为网桥网关地址——全部 IPv6 客户端坍缩进同一个限流桶，且该地址落在指标端点的内网白名单里 | P1 | Traefik 对外端口显式绑 `0.0.0.0:`（只提供 IPv4 入口）；机制属推演，实机清单加核对步（Task 10 循环 B、网络形态表、DC-19） |
| R2-17 | 「网关上限不小于单文件 20 GB」失实——非分片单文件上传以 `SINGLE_UPLOAD_THRESHOLD`（100 MiB）为界；批量层放行 20 GiB 留下 OOM 缺口——批量端点把每个文件整体读入内存（`document_upload.py:230`），容器内存上限 4 GiB | P1 | 上传层对齐 `SINGLE_UPLOAD_THRESHOLD` + 1 MiB；批量层缺省 1 GiB（可配）并登记 OD-21；跨层断言与 AC 一致性校验表同步 |
| R2-18 | 用户层单一配额卡住连续的多文件上传——10 MiB 分片档在 1 Gbps 链路上约 12 片/秒，标准档（突发 100、每分钟 300）在第一个文件之后即持续 429 | P1 | 用户层增设上传档配额（`GATEWAY_RATE_LIMIT_USER_UPLOAD_*`，每分钟 1200、突发 400），上传与批量路由取该档；`GATEWAY_*` 增至 16 键（AC-4、路由表、配置表、DC-4、Task 3/4/6） |
| R2-19 | 可信代理解析的边界未定义，失效形态的描述失实——「否则内网客户端会被当作可信代理跳过」在新缺省下不成立（实为转发头被整体忽略）；链中含不可解析项、头为空、带端口的形态、`/0` 网段、IPv6 键的字符串形态均无规定；缺省可信回环的前提未成文 | P2 | 重写 AC-6 的解析规则、回退的两种情形与前提；`/0` 网段列为非法配置；OD-13 补 Ingress 接入要求 |
| R2-20 | Lua 数值表述失实（被截的是脚本回复而非存储；`%.17g` 的作用是无损往返）且 Task 4A 的变异打不中任何断言；`ceil((1 − 令牌数) ÷ 速率)` 在浮点边界多算一秒（得 41 而非 40） | P2 | 改写端口契约的数值表示；Task 4A 改以跨请求状态读回、浮点边界与对应变异设锁（AC-4、Task 4A） |
| R2-21 | Round 1 重写「设计要点」时误删基线已有的「多 worker 部署注记（承接 7-2 `:737`）」——Subtask 12.5 对它的承接动作悬空，且 Round 1 台账无任何记载 | P2 | 恢复该条 |
| R2-22 | compose 环境变量的静态断言存在字面冲突：`TZ`（`docker-compose.yml:228`）不在映射表；`GATEWAY_TRUSTED_PROXIES` 两处写法不一（带不带缺省值）；`MINIO_ROOT_USER` 缺省形态不一；未明示断言口径 | P2 | 映射表补 `TZ` 行、统一三处字面值、写明「`yaml.safe_load` 字面值逐字相等」的口径（映射表、Task 10A/10B） |
| R2-23 | Subtask 0.7 要求 Task 0 写 29 个场景，与「2 个收尾场景在 Task 12 编写」冲突 | P2 | 改为 27 个功能与异常场景，收尾场景留至 Task 12 |
| R2-24 | Task 2 循环 B 的变异「把匹配输入换成 `raw_path`」在 `GatewayRouteTable.resolve(method, path)` 中不可构造；文档开关的判定归属模糊（在路由表内关闭 `docs` 规则会落 401 而非 404） | P2 | 变异挪到 Task 6 循环 A；写明路由表常驻 `docs` 规则、开关由网关服务判定 |
| R2-25 | Round 1 台账三处声称联动位未足额：R1-27 的 `logger.exception`、R1-39 的 `Mock(spec=ExceptionMetricsPort)` 未写进 Task 7；R1-58 的「只接受 `at+jwt`」未写进 AC-10 | P2 | 逐项落位（Task 7 循环 C、AC-10） |
| R2-26 | Round 1 口径变更后的漏网旧表述：AC-7 与场景表未写「指标端点 200」；测试分类注记仍写「四类测试形态…kustomize 渲染」；API 契约与 OD-5 的「不逐操作挂 429/413」漏 411 | P2 | 逐处改齐 |
| R2-27 | Task 7 循环 D 的文档开关只有绿格、没有红格与变异；AC-5 未显式写出 413/411 的 `context.stage` | P2 | 补红格（四条文档路由不在 `routes` 中且均 404）与变异；AC-5 显式写出 |
| R2-28 | 「透传」未显式定义——可被实现成「跳过全部检查」 | P2 | 写明「透传只表示不要求认证」，其余检查照常；仅 `health` 与 `metrics` 豁免（端口契约、设计要点、Task 6A） |
| R2-29 | 测试宽松缺省以 `setdefault` 注入——入库的根目录 `.env` 若写入限流键会绕过它，既有套件共享 `127.0.0.1` 一个桶 | P2 | 守护断言「入库 `.env` 不含 `GATEWAY_RATE_LIMIT_*`」；隔离约束写明（Task 3） |
| R2-30 | 安装脚本预检缺一项、退出码取值时点未定——改了网段而忘了改 Traefik 静态地址时容器起不来；迁移容器仍在运行时读到的退出码恒为 0 | P2 | 预检 `SISYS_TRAEFIK_IP` 落在网段内且非网关/广播地址；等 `exited` 再取退出码，非 0 即 `error_exit`（Task 10 循环 C/D） |
| R2-31 | 文档路由实为四条（FastAPI 另注册 `/docs/oauth2-redirect`），正文写「三个文档路径」；关闭方式未写明 | P2 | 事实、AC-6、场景表改四条；`/docs/oauth2-redirect` 不列入透传；关闭用 `openapi_url=None` 一并移除（Task 7 循环 D） |
| R2-32 | 体量上限与正则线性锁不匹配——单个请求头可达 16 KiB，线性锁只测 8 KiB 且阈值宽至 200 ms（二次复杂度的样本在 8 KiB 下全部通过）；「合计」未说明是否含被排除的头；重名头经字典转换会丢 | P2 | 线性锁改 16 KiB + 耗时比 < 6 + 补两类样本；合计含全部头；检视经保留重复项的接口取值（AC-5、Task 5A/7B） |
| R2-33 | `install.sh` 的存量缺陷未进改动清单：`TRAEFIK_HTTPS_PORT`、`MINIO_CONSOLE_PORT` 是局部变量未导出，`set -u` 下完成信息的打印行必崩；预检端口数组硬编码 8080；两处服务清单缺 `sisys-rabbitmq`；`verify_install.sh` 无 `.env` 时的缺省分支缺三个键 | P2 | 逐项写入 Task 10 循环 C 的断言清单 |
| R2-34 | `198.18.0.0/15` 误写为「16 位空间」（实为 17 位）；紧配额下键的 TTL 可达 50 分钟，脏桶滞留未说明；随机取址的适用范围未定 | P2 | 勘正位数；写明只有配额敏感场景需唯一地址、setup 预清与 TTL 滞留（验收规范、隔离约束） |
| R2-35 | `call_next()` 的异常边界未定——下游未捕获的 500 由最外层 `ServerErrorMiddleware` 渲染，不经网关加安全头；若把 `call_next()` 纳入网关的 `except Exception` 会劫持下游异常 | P2 | `try/except` 只包适配与 `evaluate()`，`call_next()` 置于外侧 `try/finally`；AC-6 注明该 500 的既有行为（Task 7 循环 C、设计要点） |
| R2-36 | `verify_refresh_token` 会接受缺 `aud` 的刷新令牌（python-jose 在令牌缺 `aud` 时放行）——`aud` 存在性校验只写在了 `verify_token`；AC-10「刷新路径行为不变」对部署前的旧令牌不成立 | P2 | `aud` 存在性校验放进 `_decode`（四个调用方一致）；AC-10 改为「对新签发令牌行为不变，旧令牌随之失效」 |
| R2-37 | 配额口径表述失实——把含突发的等效值（约 9.8 片/秒）说成「每分钟 300 个令牌可承受」，持续速率实为 5 片/秒；漏 10 MiB 分片档 | P3 | 改写设计要点的配额口径 |
| R2-38 | 路由匹配的三处空白：「`<前缀>/**`」记法与段边界的关系、路径长度按原始还是解码路径计、不在方法枚举内的请求归宿 | P3 | 数据模型逐条写明；`GatewayRequest` 去掉方法白名单校验 |
| R2-39 | 配置解析口径未定：布尔取值范围、主机位非零的 CIDR、列表空项 | P3 | 数据模型增「配置解析口径」一条（Task 3） |
| R2-40 | 三处未定义的输入形态：`Content-Length` 存在但无法解析；`scope["client"]` 为 None；重复的 `Authorization` 头 | P3 | 分别定为 411、同非 IP 对端、取第一个（AC-5、AC-6、Task 7B） |
| R2-41 | 回退直连对端的 WARNING 无限频——可被外部请求触发形成日志洪峰 | P3 | 按直连对端限频（每对端每分钟至多一条）（AC-6、Task 7B） |
| R2-42 | `retry_after ≥ 1 且 ≤ 回满秒数` 缺前提；健康与指标路由豁免注入检测缺依据 | P3 | 端口契约写入「余量不足一个即拒、拒绝不扣减、余量非负」；豁免依据（处理器不消费查询串与请求头）与取舍入端口契约 |
| R2-43 | 幂等重装时迁移容器的行为未说明 | P3 | 写明再次 `up -d` 会重跑迁移、alembic 版本表保证不重复应用；实机清单增一步 |
| R2-44 | 计数与引用勘正：完成清单「六项已落档」实为八项；AC 一致性校验的 Config 行漏两个安装包变量；DC-16 ~ DC-20 在正文无引用；`sisys-uni-exception-design.md` 的同步无 Subtask 归属；R1-62 措辞 | P3 | 逐处勘正；设计文档同步归 Task 1A |
| R2-45 | 行号勘正：`test_app_lifespan.py:163-172` 实为 `:163-174`（两路调研一致报告，`grep -n` 定谳）；`docker-compose.yml:6-8` 实为 `:6-9` | P3 | 全文改齐 |
| R2-46 | Task 1 循环 A 的红格要求在顶部 import 尚不存在的异常模块——红阶段收集期 `ImportError` 连坐同文件既有用例 | P3 | import 写在用例内，顶部 import 与集合项随绿阶段加入 |
| R2-47 | Task 9 两处操作细节：dev 与 prod 的 `kustomization.yaml` 有重复 `patches:` 键，`yaml.safe_load` 会静默丢弃第一个——「无覆盖补丁」的断言看不到被丢的块；入口脚本带参路径的输出先有数行环境检查日志，「输出等于 `ok`」必红 | P3 | 改用保留重复键的节点流解析；断言改为输出含 `ok` |
| R2-48 | OD-17 的描述列写明分属各专项，「V1 归宿」列却为空 | P3 | 列内注明由 Subtask 0.8 ④ 登记 |
| R2-49 | 实机验收清单缺三项只能在实机确定的核对：客户端伪造的转发头经 Traefik 不生效（Traefik 对不受信转发头的处理方式官方未写明）、IPv6 入口不可达、幂等重装 | P3 | 清单增三步（Task 10.17） |

证伪留痕（Round 2 经推演或实测不成立的疑点）：「有体但无 `Content-Length` 无 `Transfer-Encoding` 可绕过」——两种解析器均自行回 400；「`--no-proxy-headers` 后 `FORWARDED_ALLOW_IPS` 仍生效」——`uvicorn/config.py:503-506` 仅在开启代理头处理时才包中间件；「关闭代理头处理丢失 `X-Forwarded-Proto`」——仓内零消费方；「WebSocket 升级绕过网关」——无 websocket 路由即关闭连接；「运行时翻转文档开关」——构造期只读一次；「刷新换发的访问令牌头不是 `at+jwt`」——同走 `create_access_token`；「`198.18` 被判 private 致误放行」——新旧两段同样，场景必红；「`PUT /chunked/**` 前缀误吞其它路由」——该前缀下只有一条 PUT 路由；「文档关闭后 `create_app().openapi()` 不可用」——实测仍可用；「TCP 转发器恢复方案不可行」——redis-py 5.3.1 两种断连情形下均自动重连；「`create_app()` 调用方为 9 文件 70 处」——另两文件是同名局部函数，实为 7 文件 43 处；「`redis_adapter` 懒加载缺构造参」——`_auto_inject` 按参数名自动注入。

**Round 3（2026-12-04，v1.2.2）——28 项：P1×6 + P2×11 + P3×11**
取证方式：三路独立调研（Round 2 增量面可实施性走查——差集 1113 行逐段读完并逐循环核对红/绿/变异三阶段 / 29 场景三轴推演与验证标准承载位审计 / Round 2 新增机制的安全性与边界——对两种解析器再发探针、实测表单字段的内存放大与线性锁的耗时分布）。epics Story 7.3 逐句对账 21 句全部有承载位，无缺口。关键结论均经主会话对照源码核实。
**Round 2 自引入缺陷的形态**：新写的两条规则按字面互斥（文档关闭时「四条路径均 404」与「第四条走缺省规则需认证」）；只写了「保留 `.env`」却没写「从 `.env` 回读」；实机清单的判别条件把正确行为当失败（测试主机本身在内网，伪造白名单地址访问指标端点恒 200）。另有两项 Round 2 的设计被更细的推演修正：上传档配额被 IP 层架空且覆盖面过宽；批量层 1 GiB 没有计入表单字段的内存放大与临时文件落盘。
对 Round 2 台账的勘误（原行保留）：R2-31 的「四条路径均 404」不成立（见 R3-01）；R2-02 缺既有值回读（见 R3-02）；R2-18 的上传档只应覆盖分片上传路由（见 R3-04）；R2-17 的批量层取值由 1 GiB 改为 512 MiB（见 R3-05）；R2-49 的转发头伪造判别写反、幂等重装一步与幂等检查冲突（见 R3-10、R3-11）。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R3-01 | 「文档关闭时四条路径均 404」与「`/docs/oauth2-redirect` 落入缺省规则（需认证）」按字面互斥——该路径走缺省规则，未认证请求在认证阶段即 401，到不了应用的 404；AC-6、验收场景、Task 7 循环 D 三处断言按文实施不可转绿 | P1 | 改为「关闭时三条 `docs` 规则路径由网关直接 404；`/docs/oauth2-redirect` 未认证 401、带有效令牌 404」，三处同步（端口契约注明该判定只覆盖三条路径） |
| R3-02 | `.env`「只补缺失键、不存在才生成密码」缺配套的「既有值回读」：现脚本导出与打印用的是函数内刚生成的值，改后重跑路径上这些变量未赋值——`set -u` 下直接中止或导出空值；另有三处边界未定——安装包 `.env.example` 自带空值键（「键存在即不补」会让 Postgres 拒绝初始化）、补缺路径没有重设 `chmod 600`、导出与打印用局部计算的端口而 compose 用 `.env` 值 | P1 | Task 10 循环 C 写明补缺语义：键存在且取值非空才算有值、逐键回读既有值、只为缺失键生成、补写后再 `chmod 600`、补缺后 `source .env` 重新取值再导出打印；补断言与变异；`SERVER_IP` 取首个 IPv4 |
| R3-03 | `X-Forwarded-For` 的切分未规定剥离每项空白，也未规定多个头行如何合并——多级链的常见形态是「逗号 + 空格」（`ip_address(' 5.6.7.8')` 抛 `ValueError`），按「只接受裸地址」字面实现则每项都不可解析、整链回退：全部经代理的客户端坍缩，且回退地址（代理的内网地址）落在指标白名单里 | P1 | AC-6 与 Task 7 循环 B 写明：以 `Headers.getlist` 取全部头值、逗号拼接后切分、每项先剥离首尾空白再解析；单测样本含三级链与「拆成两个头行」两种形态；补对应变异 |
| R3-04 | Round 2 增设的上传档被架空且覆盖面过宽：IP 层缺省（持续 10 个/秒、突发 200）对上传路由同样计数，单来源客户端触达不到上传档（持续 20、突发 400）；反向地，单文件上传、批量与归档这类最重的单请求操作（一个 1 字节合法文件即触发对象存储落盘、数据库写入与事件发布）拿到了标准档 4 倍的配额 | P1 | 上传档更名「分片上传档」，只覆盖 `PUT /api/v1/documents/chunked/**`，该路由的匿名层与用户层各用独立桶（`ip_upload:`、`user_upload:`）并同取上传档数值；单文件上传、批量与归档取标准档；路由表拆出 `document-chunked` 规则；`tier` 取值增 `ip_upload`；AC-4、配置表、Task 2B/6B、DC-4、设计要点同步 |
| R3-05 | 上传与批量端点的 `metadata` 表单字段没有长度上限（`document_upload.py:173`、`:219`）——请求体的字节上限挡不住它解析后的内存放大（实测 32 MiB 的 JSON 列表放大到 413 MiB），300 MiB 即可让 4 GiB 的容器 OOM；三层上限都被写成了对内存的保证，却只是单请求上限；批量层 1 GiB 没有计入临时文件落盘与并发 | P1 | `metadata` 加 `Form(max_length=65536)`（越限 400，Task 7 新增循环 E）；AC-5 写明三层上限是单请求上限、不约束并发与解析后的堆内存；批量层缺省由 1 GiB 改为 512 MiB；跨层断言补 `metadata` 上限的两倍；并发、`/tmp` 与 ephemeral-storage 登记 OD-21 |
| R3-06 | 每场景重建应用时 `clear_singleton()` 驱逐 `redis_connection_manager`，它持有的连接池不随驱逐关闭（redis-py 的析构只关单连接；7-2 验收先例的清理函数只 dispose PG 引擎）——每场景泄漏一个池，「Redis 连接池在用连接数回到 0」的断言在池被丢弃后失去意义 | P1 | 验收规范、隔离约束、Task 7 循环 D 与 Task 12.1 写明：双清前在共享事件循环上对 `redis_connection_manager` 单例 `await close()`（`RedisManager.close()`），与 PG 引擎 `dispose` 同一位置 |
| R3-07 | 线性锁「16 KiB 与 4 KiB 的中位耗时比 < 6」在线性实现下也会随机红——并行测试的抢占尖峰抬高的是分子（实测取中位数空载约一成、满载约八成五的失败率） | P2 | 改为每个尺寸重复 15 次取最小值再比（AC-5、Task 5A、隔离约束）；二次复杂度的变异点名嵌套量词形态 |
| R3-08 | 「整链不可信 → 回退直连对端并告警」之后按代理地址判网段——代理地址落在缺省白名单的内网段里，带垃圾转发头的请求能读到指标端点 | P2 | 整链不可信时客户端地址按 `0.0.0.0` 处理（与非 IP 对端同口径：不在任何白名单内、全部此类请求共用一个桶）并告警；仅「头缺失或为空」静默取直连对端；AC-6、Task 6B/7B、设计要点同步 |
| R3-09 | `DomainErrorResponse` 写成「可选 `context`」——运行时错误体恒含 `"context"`（无上下文时为 `null`，`base_exceptions.py:90-94`）且可带 `cause`（`:96-105`）；带 `cause` 的 `AuthenticationError` 经网关渲染即与 schema 不符 | P2 | schema 写明 `context` 类型 `[object, "null"]`、`cause` 的两种形态；契约测试样本须含无 `context` 的 `AuthenticationError` 与带 `cause` 的异常 |
| R3-10 | 实机清单第 8 步「再次执行 `install.sh`」与脚本的幂等检查冲突——应用在运行即打印「无需操作」并退出，到不了迁移重跑 | P2 | 改为「运行中重跑即幂等返回；以 `docker compose … up -d` 重跑使迁移容器重跑；失败后重跑另验 `.env` 保留」 |
| R3-11 | 实机清单第 5 步「伪造白名单内网地址访问指标端点须 403」判别写反——测试主机本身在内网，无论 Traefik 是否覆写该头结果都是 200，会把正确行为当失败 | P2 | 改以限流桶为判据：连发登录请求至 429 后轮换伪造的转发头再发仍 429；清单注明不能用指标端点判别的原因 |
| R3-12 | `openapi_url=None` 必须在 `FastAPI(...)` 构造点（`api_app.py:60`）决定，早于故事指定的挂载点——循环 D 的绿格只写了挂载，按字面会构造两次 `GatewayConfig`或在 `create_app()` 里另行解析布尔 | P2 | 绿格写明装配顺序：构造点之前先 `wiring = api_gateway_wiring()`，`FastAPI(lifespan=…, openapi_url=…)` 按开关取值，再在 `:66` 与 `:67` 之间 `add_middleware(…, **wiring)` |
| R3-13 | Task 2 循环 C 的红格要断言两个新端口 Protocol 的方法面——模块在红阶段尚不存在，顶部 import 会让整个契约文件在收集期 `ImportError`，连坐 Task 0 的注册维度用例；另未写明红态的失败面有两种形态 | P2 | 新模块的 import 写在用例内、绿阶段再提到顶部；补注「夹具签名与现接口一致时判兼容、有出入时报 Changed signature——两种红都成立」 |
| R3-14 | 「`Content-Length` 无法解析 → 411」的断言放在服务层，但该判定在适配器——值对象只有 `chunked` 一个布尔位，表达不了「无法解析」，服务层收到的与分片请求同形 | P2 | 该判定挪到 Task 7 循环 B（适配器以 `int(值.strip())` 解析，失败即置 `chunked=True`）；Task 6 循环 A 删去重复表述；补变异 |
| R3-15 | 紧配额场景的断言精度不足：「容量 N、每分钟 1 个令牌」下 429 的 `Retry-After` 随拒绝时刻在 1~60 漂移，不是唯一值；`X-Request-ID` 会被外层中间件原样回显，「响应头含该头」恒真；场景 setup 的真实登录本身消耗认证层令牌，「前三次到达应用」可能变两次；「IP 桶打满」「各自独立计数」「轮换可控头」三处没钉配额，不可判别；刷新令牌来源与「另一受众签发」在 Task 0 的红因未说明 | P2 | 场景表逐行钉死配额、地址、断言口径与红因（7 行）；`X-Request-ID` 断言改为「请求不自带、响应头等于错误体 `request_id`」 |
| R3-16 | 验收覆盖面未如实区分：「下游应用未被调用」在验收层不可观测（验收禁替身）；集成层 `wraps` 间谍的合规性未明文；`X-RateLimit-Remaining` 的精确值与「豁免路由不带限流头」在验收无断言；AC-6、AC-7、AC-10 的若干子项只在单测或只在集成承载而正文未说明 | P2 | 场景行注明承载层；隔离约束与验收规范写明「集成层的 `wraps` 只观测、真实服务照常执行」与「验收不使用任何间谍」；AC-6/AC-7/AC-10 补覆盖面说明；存活探测场景补「不带 `X-RateLimit-*`」 |
| R3-17 | 两处验收构造细节未定：存储不可达场景的空闲端口取法；认证配置场景「还原并清缓存」的时点（场景内清理链执行时环境变量尚未还原，清掉的缓存会被病态配置重建） | P2 | 场景行写明端口取法；隔离约束写明清缓存放在夹具 teardown（自动撤销之后）执行 |
| R3-18 | AC-4 的「前推 60 秒后恰可再放行 1 次」无判别力——60 × (1/60) 精确等于 1，朴素实现照样通过 | P3 | 改为每 49 秒 1 个令牌、前推 49 秒（朴素实现把余量算成 0.999… 而误拒）；Task 4A 同步 |
| R3-19 | Task 4 循环 B 把 `user:`/`user_upload:` 前缀写进限流器单测——限流器只接收 `bucket_key`，前缀是网关服务的职责；在限流器测试里只能自己传、自己断言，属测试内自证 | P3 | 改为「`bucket_key` 原样作为 Redis 键使用、不改写不附加前缀」；端口契约同步 |
| R3-20 | Task 4A 去掉「余量以字符串存储」断言后，端口契约的「以 `%.17g` 保存」失守护——改用 Lua `tostring`（14 位有效数字）时带微秒的时间戳丢精度而现有用例测不出 | P3 | 补「基准时钟带微秒时前推整秒后 `retry_after` 不变」用例与对应变异 |
| R3-21 | Task 5A 的线性锁变异「把某条特征改成二次复杂度形态」未点名形态——所选形态若不被给定对抗串触发则变异无效 | P3 | 点名嵌套量词形态 |
| R3-22 | `/0` 非法的规则挡不住等价写法（`0.0.0.0/1` 与 `128.0.0.0/1` 并列即全信任）；CIDR 列表项不容忍空白（人写「逗号 + 空格」启动即失败，而整数键写了空白容忍） | P3 | 改为「前缀长度小于 8（IPv4）/ 16（IPv6）即非法」；列表项解析前剥离首尾空白（AC-6、数据模型、Task 3A） |
| R3-23 | 迁移命令能跑通全靠镜像的 `WORKDIR /app`——`alembic.ini` 的 `script_location` 按当前工作目录解析；`SERVER_IP` 取 `hostname -I` 的第一个值，可能是 IPv6，而对外入口只提供 IPv4 | P3 | `sisys-migrate` 显式 `working_dir: /app` 并入断言；`SERVER_IP` 取首个 IPv4，无则 `127.0.0.1` |
| R3-24 | 「不可解析的声明长度在 uvicorn 解析层即被拒绝」不完全成立——带尾随空白的 `Content-Length` 在 httptools 实现下原样到达应用（剥离空白后可解析） | P3 | AC-5 改为「多数在解析层被拒绝，少数会到达应用——网关只保证不因其放行」 |
| R3-25 | 两处安装脚本细节：网段与地址预检写的是「预检阶段」，而两个值到第 5 步才定；轮询迁移退出码时若容器不存在（`up -d` 因端口冲突失败），`docker inspect` 的非零退出会让脚本中止或空等 300 秒 | P3 | 写明预检在 `.env` 值解析之后、`up -d` 之前；容器不存在即打印 `up -d` 错误并 `error_exit`，`inspect` 置于条件判断内 |
| R3-26 | 「请求头恰 100 个」的边界未说明计数口径——httpx 客户端自带 5 个头 | P3 | 注明按 `scope["headers"]` 的项数计（自定义头加到 95 个恰为边界） |
| R3-27 | 批量层 1 GiB × 落盘未说明：超过 1 MiB 的表单文件先落盘到 `/tmp` 再被读入内存——单请求约占等量的内存与磁盘；安装包 compose 没有 `/tmp` 的 tmpfs，k3s 的 `/tmp` 是无 `sizeLimit` 的 emptyDir、也没有 ephemeral-storage 限额 | P3 | 并入 OD-21 与设计要点「取值依据」 |
| R3-28 | 一致性零碎：测试分类表端口契约行漏 Task 5；项目结构的 `openapi.yaml` 注释未提新增的 `DomainErrorResponse` | P3 | 逐处改齐 |

证伪留痕（Round 3 经推演或实测不成立的疑点）：「有请求体但不带 `Transfer-Encoding` 与 `Content-Length` 可绕过」——HTTP/1.0 与 `Connection: keep-alive` 下体长均为 0，尾随字节按下一请求解析为 400；「不读体即拒引入请求走私」——未读体由 uvicorn 按自身分帧丢弃，夹带的后续请求未被执行；「体量上限误伤探针或浏览器请求」——kubelet 探针约 4 个头、浏览器基线 1.2~2 KB 加约 0.7 KB 的 JWT，远低于 16 KiB；「`CancelledError` 跳过 `finally` 还原」——`BaseException` 不入 `except Exception`，`finally` 照常执行；「`openapi_url=None` 后 `create_app().openapi()` 不可用」——实测仍可用（契约测试不受影响）；「`_decode` 加 `aud` 校验破坏既有 `missing-exp` 用例」——实测仍绿；「既有用例经全量应用打指标端点会被来源网络 403 连坐」——这些用例都用隔离应用；「`1/(1/60)` 越界」——实测恰为 60.0，只有 `(1 − 20/60) ÷ (1/60)` 越界。

**Round 4（2026-12-04，v1.2.3）——51 项：P1×2 + P2×10 + P3×39**
取证方式：五路独立核对——前半锚点 181 个事件与后半锚点 313 个事件逐条裁定宿主、行号与语义；Round 3 修复的传播完备性（41 条事实、203 处表述位，另以旧口径关键词回扫）；Round 3 新写机制的机理与 TDD 时序（13 组机制对拍真实代码与依赖库，被改动的 12 个循环逐个核对红/绿/变异三阶段）；Round 3 台账 28 行逐行实证、AC 74 条验证标准的承载位与 epics 21 句对账。`source .env` 与 Compose `up -d` 的行为、令牌桶的舍入误差、线性锁的耗时分布、Redis 连接池的回收、表单字段上限均以探针实测，关键结论由主会话独立复现。负发现：494 个锚点中 483 个三项成立；三张台账的自报锚点全部属实；epics 21/21 句有承载位；TDD 时序各循环红绿可达。
**Round 3 自引入缺陷的形态**：把「`to_dict()` 恒含 `context` 键」推理成「无上下文时为 `null`」而没有实跑（实为 `{}`）；修复 `.env` 回读时钦定了 `source .env`，没有在 `set -euo pipefail` 下用含空格与 `$` 的手写值走一遍；新增的「微秒用例」对它要防的变异没有判别力（两个时间戳的舍入误差相消）；把桶键前缀的职责挪回网关服务之后，没有写明由谁加命名空间。
对 Round 3 台账的勘误（原行保留）：R3-02 钦定的 `source .env` 不成立（见 R4-02）；R3-09 的「无上下文时为 `null`」不成立，实为 `{}`（见 R4-03）；R3-19 的「`bucket_key` 原样作 Redis 键」缺「由网关服务经 `build_key` 加命名空间」（见 R4-04）；R3-20 的微秒用例对 `tostring` 变异无判别力（见 R4-11）；R3-07 的比值阈值 6 余量偏薄，改为 8（见 R4-47）；R3-25 的「等迁移进入 `exited` 再取退出码」未计入 `up -d` 本身阻塞到迁移结束（见 R4-12）；R3-23 的 `SERVER_IP` 取首个 IPv4 未写「每次重新探测并覆写」与 `pipefail` 下的取值写法（见 R4-49）；R3-24 括号里的样本（带尾随空白、剥离后可解析）不属于「到达应用的不可解析形态」（见 R4-36）；R3-27 的「内存与磁盘都约为请求体大小」应为「内存峰值约为最大的单个文件、`/tmp` 约为请求体的两倍」（见 R4-48）；R3-15 的「7 行」实为 11 行、v1.2.2 脚注的「场景表 15 行」实为 16 行（另 2 行属 R3-16、1 行属 R3-01、2 行属 R3-17）。
对 Round 1 / Round 2 台账的补勘误（原行保留）：R1-01 与 R2-41 的「回退对端记 WARNING」已被 R3-08 改为「整链不可信按 `0.0.0.0`、仅头缺失时静默」；R2-05 的 `tier` 四值已增 `ip_upload`（R3-04）；R2-19 的解析规则已被 R3-03、R3-08、R3-22 改写；R2-27 的红格「均 404」与 R2-31 同一失实（R3-01）；R2-32 的「耗时比 < 6」先改为取最小值之比（R3-07）、阈值再改 8（R4-47）。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R4-01 | AC-9、链路接线断言清单与追溯矩阵都声称「网关拒绝计入异常指标」，但 Task 7B 把 `render_error` 钉成两参签名，而计数发生在共享构造函数内部、依赖关键字参数 `metrics`；7D 绿格写「`render_error` 即共享构造函数」，7C 红格只对 500 形态断言计数——按字面实现十类拒绝出口全部不计数，且没有用例会红 | P1 | `render_error` 改为共享构造函数本身、以关键字实参传 `metrics`（`get_metrics()` 的返回值，未提供时为 None）；7C 红格补「每类拒绝出口 `record_exception` 恰调用一次、实参为异常类名与码；`get_metrics` 为 None 时不计数不报错」；7B、7C、7D 与接线断言清单同步 |
| R4-02 | R3-02 钦定「补缺后 `source .env` 重新取值」——实测 `set -euo pipefail` 下 `source` 对含空格的值报 `command not found`（rc=127）、对 `${未定义变量}` 报 unbound variable（rc=1），对含 `$`、反引号、`;` 的值会展开或执行，而 compose 按字面取值：手改的密码或端口含这类字符时安装中止，或脚本与 compose 取值不一致——恰是「保留手改值」要保障的场景 | P1 | 改为逐键回读（与存在性判定同一行匹配，剥离一层成对引号），明文禁用 `source .env`；`verify_install.sh` 的同款写法随 Task 10C 一并改；变异格补「换成 `source` → 含空格与 `$` 的手写值原样导出」 |
| R4-03 | `DomainErrorResponse` 的说明写「`context` 无上下文时为 `null`、类型写 `[object, "null"]`」——`DomainError.__init__` 为 `context or {}`，实跑恒为 `{}` | P2 | 改为「`context` 恒为对象，无上下文时为 `{}`（`base_exceptions.py:73`），类型写 `object`」；契约测试的样本说明同步 |
| R4-04 | 限流键的命名空间归属四处口径不一：R3-19 把 Task 4B 改成「`bucket_key` 原样作 Redis 键」，但 Task 6B 的桶键只写 `ip:<地址>` 等逻辑键、没说经 `build_key` 加命名空间；端口契约与验收清理都写 `sisys:gateway_ratelimit:<层级>:<身份>`——按字面实现真实键缺命名空间，单测全绿而验收的精确键名删除静默失效 | P2 | 统一为「网关服务经 `build_key("gateway_ratelimit", …)` 拼装后传入，限流器原样使用」；Task 4B 红格改为断言 Redis 中的键与传入值逐字相等；端口契约、4B 绿格、测试分类表同步 |
| R4-05 | AC-12 称「应用容器健康检查打 `/api/v1/system/health`」且「每一条都有对应断言」，但 Task 10 三个红格都没有——compose `:245` 现探应用不存在的 `/health`，经网关落缺省规则得 401，`curl -f` 使容器恒 unhealthy | P2 | Task 10B 红格补该路径并与运行时路由表对账，绿格点名 `:245`，变异格补「改回 `/health`」；立项事实补记该存量缺口 |
| R4-06 | AC-3 第 3 条的变异实证「移除网关角色路由 → 对账用例必红」没有落位——2B、6A、6B 三个变异格均无角色路由项，Task 11 非 TDD、无变异步 | P2 | 2B 变异补「去掉 `admin-audit` 的角色要求」，6A 变异补「跳过角色路由判定」；AC-3 第 3 条点名承载位 |
| R4-07 | 追溯矩阵 AC-3 行把「角色判定」标到 6.5-6.8，实际在循环 A 红格 ⑥（6.1-6.4） | P2 | 改为 6.1-6.4，并补 Task 7 的「角色拒绝的响应渲染」 |
| R4-08 | 实机清单第 5 步的判别有时序孔：认证端点层每 3 秒回补 1 个令牌，连发到 429 之后的 3 次请求若间隔超过 3 秒，正确实现也回 401——而清单把「恢复为 401」当作 Traefik 透传了伪造头的证据并要求追加删头中间件 | P2 | 写明用循环脚本在 1 秒内连发；间隔超过 3 秒得到的 401 不构成反证 |
| R4-09 | 路由表 `docs` 行的请求体上限写「豁免」，与「文档路由照常经过…请求体上限」（AC 说明、设计要点、6A ②）互斥 | P2 | 路由表改「标准」，2B 红格补该断言 |
| R4-10 | Round 3 新增的分片上传档（`ip_upload:` 与 `user_upload:` 桶）只有 Task 2B、6B 的纯单测，全量装配下没有任何对账 | P2 | Task 7D 集成红格补三条真实链断言（未认证连发 → `ip_upload` 429；同用户多地址 → `user_upload` 429；标准档不受上传档配额影响） |
| R4-11 | R3-20 补的「微秒用例」对 `tostring` 变异没有判别力——两个时间戳各舍到 14 位有效数字后误差相消，流逝时间仍是整 20 秒，`retry_after` 不变，变异格的「必红」不成立 | P2 | 改为直接断言「存回的时间戳等于注入时钟」，行为侧另加「带微秒基准前推 49 秒恰放行 1 次」 |
| R4-12 | Task 10D 按「`up -d` 立即返回、迁移在后台跑」书写——实测 Compose v5.1.0 下 `up -d` 阻塞到迁移结束，迁移失败时直接返回 1、应用停在 `created`；绿格字面把「打印迁移日志」落在成功路径上 | P2 | 红绿两格按实测语义改写：失败分支内打印迁移容器退出码与日志后 `error_exit`，成功返回后只核对退出码为 0；红格补替身 `docker` 的失败样本 |
| R4-13 | 文件头与 Subtask 12.5 把 `deferred-work.md:461`、`:479` 也称作「归宿为 7-3 的条目」——两条的归宿分别是「等保合规接线专项」与「Story 7-2 审查周期 + OD-5」，只有 `:467` 归 7-3 | P3 | 改为「与 7-3 相关的条目」，12.5 写明另两条只加注交叠子项 |
| R4-14 | 「`L1CachePort.eval` 是端口上唯一的原子执行原语」——同端口的 `set_nx` 自述保证原子性 | P3 | 改为「唯一的原子『读-改-写』原语」 |
| R4-15 | 「`Retry-After` 与 `X-RateLimit-*` 全仓零命中」范围过宽——技能知识库与他 Story 文档有字样 | P3 | 限定到 `src/`、`tests/`、`deploy/`、`delivery/`、`docs/api/` |
| R4-16 | 立项事实第 21 条的 `:65`、`:68-69` 按相对锚规则会读到上一个宿主 `dockerfile.l1`（注释与 WORKDIR 行），内容实际在 `dockerfile.app` | P3 | 写全宿主 |
| R4-17 | `strategic_archive.py:59` 是裸文件名，仓内两个同名文件（domain 实体文件的 `:59` 是 `created_by`）——共 3 处 | P3 | 写全路径 `src/interfaces/api/strategic_archive.py:59` |
| R4-18 | `monitoring.py:36-59` 的区间截在 `Response(...)` 调用中间，处理器止于 `:62` | P3 | 改 `:36-62` |
| R4-19 | 「`ensure_alembic_migration` 只在 `tests/integration/conftest.py:503`」——另有三个验收文件定义同名夹具 | P3 | 改为「只存在于测试基建」并列出 |
| R4-20 | Subtask 0.5 的勘正指令保留了过期文件名（`session_middleware.py`，实际是 `middleware/session.py`），按字面执行会把错误文件名写回架构文档；两处把 `architecture.md:3664-3669` 称作「附录索引」，实在 §20「架构决策记录 ADR」 | P3 | 改为「`SessionMiddleware` 实际位于 `middleware/session.py`，条目文件名一并勘正」；「附录索引」改「§20 的 ADR-010 条目」 |
| R4-21 | 渗透测试清单区间 `L2258-2279` 截断——表格 PT-01~PT-22 占 `:2260-2283` | P3 | 改 `L2258-2283` |
| R4-22 | 「镜像内启动」一行的来源列 `dockerfile.l2:61-64` 是两行 COPY，证明不了 `sisys` 用户、`curl` 与 `src` 未装入虚拟环境 | P3 | 改为 `dockerfile.l1:176-177`、`dockerfile.l1:35`、`dockerfile.l2:37-39` |
| R4-23 | 项目结构树树形符号不连贯——`middleware/api_gateway.py` 与 `document_upload.py` 被画成 `exception_handlers.py` 的子项 | P3 | 改为三条平级 |
| R4-24 | 回归面三处未同步或区间不准：`api_app.py:66-67` 仍写「新增一行挂载」（改动面已扩到构造点 `:60` 之前）；`test_session_middleware_wiring.py:37-56` 只含探测路径而处置写了层序断言（`:55-68`）；`test_arch_rest_api.py:180-209` 止于 `TestAuthCoverage` 第三个用例（全类 `:180-238`） | P3 | 逐处改齐 |
| R4-25 | 批量层上界的跨层断言仍是「不超过 1 GiB」——缺省值已收至 512 MiB，回潮到 1 GiB 时该守卫不红 | P3 | 两处改为「不超过 512 MiB（防回潮守卫，不是余量）」 |
| R4-26 | 回归面把 `tests/acceptance/test_acceptance_document_upload.py` 列为「经网关后受标准档配额约束」——该文件零处 `create_app()`，夹具用裸 `FastAPI()` 加替身，不经网关，且含分片用例 | P3 | 拆成两行：经网关的集成上传用例 / 隔离应用的验收文件（只受 `metadata` 上限约束） |
| R4-27 | AC-12 与网络形态表仍写「预检阶段核对网段」——R3-25 已把时点改为「`.env` 的值解析之后、`up -d` 之前」 | P3 | 两处同步 |
| R4-28 | 追溯矩阵与 Task 头「关联 AC」互不对账：Task 7 对 AC-3、Task 1 对 AC-5、Task 4/5/6 对 AC-9、Task 11 对 AC-12 一侧有另一侧无；AC-6 行未引 6B ⑦（文档开关判定）；Task 2B 已断言各路由的限流层级与上限层级，而 Task 2 头与矩阵 AC-4、AC-5 行没有 Task 2；AC-5 行测试文件列缺两个文件 | P3 | 矩阵六行与 Task 2 头逐处对齐 |
| R4-29 | 场景表「下游未被调用」的承载层指针高估循环 B（7B 无该断言，仅 7C ②）；场景「普通用户访问管理面」写了验收层不可观测的「不触达应用」而无承载层注记 | P3 | 指针改为循环 C（两处）；场景行改为以「无副作用」为可观测判据并注明承载位 |
| R4-30 | 拒绝日志的字段清单（AC-9 列了五个）与「路径截断至 512 字符、转义控制字符」（AC-6 第 5 条）只在绿格的实现说明里，红格 ⑦ 只断言「不含令牌」 | P3 | 红格 ⑦ 补六字段与截断、转义断言（`caplog`） |
| R4-31 | AC-1 第 4 条「`AuthServicePort.verify_token` 调用计数为 0」无显式断言（6A ⑤ 只断言有效令牌下恰一次） | P3 | Task 7D 补「未携带令牌的 401 下 `verify_token` 计数为 0」 |
| R4-32 | 两条「不改动」约束无测试承载也未注明：既有 `IntrusionDetectionServicePort` 不作为网关的阻断控制、`METRICS_AUTH_ENABLED` 零消费的现状不扩大 | P3 | Task 11.2 补两条守护（网关新增三模块零该端口引用；`auth_enabled` 除定义与装配外零读取），AC 两处注明承载位 |
| R4-33 | 四处把 compose 环境变量映射表指向 Dev Notes「设计要点」——映射表与网络形态表是其后的两个独立小节 | P3 | 四处改指「Linux 安装包运行契约」「安装包网络与端口形态」 |
| R4-34 | 「既有用例零改动」（AC-10 第 1 条、8C 红格）与 8A 重构格、回归面的「同步更新缺省值断言用例」相左——实测两处用例逐属性断言，新增带缺省值的字段不会变红 | P3 | 统一为「既有用例零改动，新键的缺省值断言以新增用例承载」 |
| R4-35 | Task 3A 变异格未覆盖 R3-22 新增的两条断言（`/1` 等价写法、CIDR 列表项剥离空白） | P3 | 变异格补两项；测试分类表同步 |
| R4-36 | 「声明长度不可解析 → 411」传播不全：未进 AC-5 的 Then 列表与设计要点；AC-5 第 7 条括号里的样本（带尾随空白、剥离后可解析）不属于「到达应用的不可解析形态」；「解析失败」覆盖不到负的声明长度（`int('-1')` 解析成功，负值不触发超限判定） | P3 | Then 列表与设计要点补该规则；第 7 条改为「不依赖解析器行为的兜底分支」；适配器判定补「或结果为负」，7B 变异同步 |
| R4-37 | AC-6 对非法可信代理列表的判据写窄（「等价于全信任的写法」），规格与测试的口径是「前缀长度小于 8/16 即非法」 | P3 | AC-6 改为同一口径 |
| R4-38 | Round 3 把碰撞概率「不足千分之一」改成「约千分之一」且无台账行——配额敏感地址都取自约 13 万个地址的保留段，量级在万分之一 | P3 | 恢复为「不足千分之一」并写明推算依据 |
| R4-39 | Task 10C、10D 变异格未覆盖 Round 3 新增的断言（空值键补缺、逐键回读、`SERVER_IP` 取 IPv4；迁移容器不存在即退出） | P3 | 两个变异格补齐 |
| R4-40 | 仅含空白的 `X-Forwarded-For` 头值分支未定——「头为空 → 静默取对端」与「剥离后为空串的项按不可解析处理」对同一输入结论相反 | P3 | 钉「为空」= 全部头值剥离首尾空白后为空串（视同缺失）；值形如逗号的按不可解析项处理 |
| R4-41 | 范围边界未随 OD-21 补「并发与临时盘治理」 | P3 | 补齐 |
| R4-42 | 「每 49 秒 1 个令牌」用例的速率构造未钉——写成 `(60 / 49) / 60` 时 `49 ×` 该值精确等于 1.0，朴素实现也能通过 | P3 | 红格写明 `refill_tokens_per_second=1 / 49`（AC-4 同步） |
| R4-43 | 「每场景重建应用泄漏一个池」与实测不符——不关池只是不随驱逐显式关闭，靠垃圾回收兜底，每次发一条 `ResourceWarning`，套接字不累积 | P3 | 三处措辞改准（规定的 `await close()` 保留） |
| R4-44 | 上传层缺省的跨层下界取小了——`max_length` 按字符计，UTF-8 下一个字符最多 4 字节，应为 `4 × 65536` 加封装余量 | P3 | 两处改为 `+ 4 × 65536 + 64 KiB` |
| R4-45 | Task 2B 把桶名（`ip_upload:` 与 `user_upload:`）写进领域层断言——路由表只承载「限流层级」，桶键由网关服务拼装 | P3 | 改为「限流层级为分片上传档（Task 6B 据此取桶）」 |
| R4-46 | 可信代理多级链样本未写可信表与期望值——缺省可信表下「取最右一项」的朴素实现也通过；「任一项」的范围（先对全部项解析再选取）与坏项位置未钉 | P3 | 样本写明「可信表含 `10.0.0.0/8` → 取 `203.0.113.9`」；AC-6 与 7B 补解析顺序与坏项位置 |
| R4-47 | 线性锁的比值阈值 6 余量偏薄——满载 30 轮里最小值比最高到 5.7（线性约 4，二次约 16） | P3 | 阈值改 8（AC-5、Task 5A） |
| R4-48 | 批量端点的资源口径不准：内存峰值约为最大的单个文件而不是整个请求体；处理器另写一份临时文件，`/tmp` 占用约为请求体的两倍 | P3 | 配置表、设计要点、OD-21 三处改准 |
| R4-49 | 两处安装脚本细节：`SERVER_IP` 是宿主事实，走「保留既有值」会在地址变化后打印陈旧地址；「没有 IPv4 则取 `127.0.0.1`」的过滤管道无匹配时返回非零，`set -e` 下取值即中止 | P3 | `SERVER_IP` 每次重新探测并覆写；取值以条件形式书写 |
| R4-50 | 安装脚本「行为断言」的载体未写明——脚本末尾是 `main "$@"`，不能直接 `source`，仓内也没有执行安装脚本的先例 | P3 | 写明载体：去掉末行后在子 shell 内加载函数定义、在临时目录调用，外部命令以 PATH 前置的替身顶替 |
| R4-51 | 「再次清缓存在 `monkeypatch` 撤销之后」只靠文字约定，缺结构性保证 | P3 | 清缓存的夹具请求 `monkeypatch` 并在 teardown 开头显式 `monkeypatch.undo()` |

证伪留痕（Round 4 经复核不成立、降级或不改判的疑点）：「批量层上界守卫 1 GiB 是覆盖缺口」——Task 3A 已精确断言缺省值 512 MiB，回潮在那里必红，跨层断言只是守卫偏松，按 P3 处置；「`kustomization.yaml`、`uninstall.sh` 应列入待修改文件」——Task 9 对前者只做解析断言（重复的 `patches:` 键登记 OD-17），Task 10C 对后者只做 `bash -n`；卸载走 `docker compose down`（完整模式带 `--remove-orphans`），已退出的迁移容器与项目网络随之清除，不需要改；「锚点预筛脚本的宿主推断」——未解析锚点被挂到相邻文件的 60 余处是工具误判，逐条人工定宿主后全部属实；「Task 2A 绿格未点名三个值对象模块」——路径在 SDD 数据模型表（单一事实源），按类名指代不构成歧义。观察项（未改动）：`ipaddress.ip_address` 接受带区域标识的地址（如 `fe80::1%eth0`），归一后区域标识消失、成员判断不抛错；迁移容器挂起时 `up -d` 不返回，安装脚本被中断后可重跑，`--wait-timeout` 是否覆盖该依赖条件未实测。

**Round 5（2026-12-04，五批：v1.2.4 ~ v1.2.8）——67 项：P1×9 + P2×16 + P3×42**
取证方式：三路全新上下文的独立取证——Round 4 增量面回归核查（55 个 hunk 逐 hunk 回读、R4 台账 51 行逐行实证、6 组新写机制实测、R1~R3 修复存续抽验 13 条全部仍成立）；六节取证终审（周期闭合；P0 与 P1 共 47 条逐条落点——成立 44、含未实测子断言 2、部分成立 1；偏离台账 21 行四要素齐备；18 行计数口径全部对上；AC 74 条验证标准承载——已承载 68、口径说明 6、缺口 0；epics 逐句对账按子句切分 25/25）；冷启动可实施性走查（13 个 Task、26 个 TDD 循环 107 格、27 个验收场景逐行推演）。主会话在验证新载体的探针里另发现安装脚本端口避让函数的两处存量硬伤。负发现：TDD 时序逐格可达；没有被迫使违反硬约束的指令；前几轮 P0/P1 的修复没有被后续轮次改坏。
**Round 4 自引入缺陷的形态**：验证轮写进的修复同样会引入破口——三条规定的手段都是写下时没有验证过的：行为断言的载体只去掉了脚本末行（没有读顶层还有什么）；`.env` 回读对 Compose 的语义下了未经实测的结论（「按字面取值」）；为给验收层一个可观测判据写了全表计数（与规格自己的隔离禁令互斥）。另有一处簿记失误：台账记了「已拆两行」，替换清单里却漏了这一条。
对 Round 4 台账的勘误（原行保留）：R4-50 的载体按字面不可用（见 R5-01）；R4-02 的「compose 按字面取值」不实（见 R5-04）；R4-26 的回归面拆行未落正文（见 R5-05）；R4-29 写入的全表计数断言与隔离约束互斥（见 R5-03）；R4-08 的判别条件是累计间隔（见 R5-10）；R4-30 的「阶段」字段缺取值口径、「地址转义」断言不可构造（见 R5-11、R5-18）；R3-09 写入、R4-03 沿用的「`error` 恒含三键」对 500 兜底形态过宽（见 R5-12）；R4-38 的量级约为 5×10⁻⁴（见 R5-13）；R4-43、R4-34、R4-36 各留一处旧口径（见 R5-14）；R4-48 的内存口径只对大文件成立（见 R5-15）；R4-12 的「此时已 `exited`」不恒成立、R4-44 的下界被上一条蕴含（见 R5-16）；R4-11 的行为侧断言依赖舍入方向（见 R5-31）；R4-01 的「每类出口」对适配器层的 400 含糊（见 R5-32）。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R5-01 | Task 10C 的「行为断言载体」（R4-50）按字面不可用：只去掉末行就 `source`——`install.sh` 顶层还有 `:14-17` 的免密 sudo 预检（失败即 `exit 1`）、`:24`-`:26` 三个 `readonly` 路径（`log()` 在 `:72` 对日志目录做无守卫的 `mkdir -p`，`start_services()` 在 `:528` 创建数据目录）与 `:116` 的 `trap`；非 root 的开发机上 10C、10D 的全部行为断言无法执行，以 root 运行则写 `/var/log/sisys` | P1 | 写明按行首模式（不按行号）改写的加载副本：删 sudo 预检块、`main` 行与 `trap` 行，三个路径改指临时目录；在临时目录内 `source`（`.env` 随 `BASH_SOURCE[0]` 落在临时目录）；替身清单补 `sudo`（原样执行其后的命令）、`openssl`、`ss`；加文本守护；已用探针验证 |
| R5-02 | 存量缺陷未登记：`install.sh` 的端口避让函数 `detect_and_resolve_ports()`（`:357-385`）有两处硬伤——`:361` `local -n range_ref=$2` 把字面区间当 nameref 目标（bash 5.1 实测首次调用即报 `invalid variable name for name reference` 并以 1 退出）；`:379` `eval "$port_ref=$port"` 展开成 `80=82`。`setup_env_file()` 在 `:414` 首次调用即中止，安装走不到写 `.env`——AC-12 的实机安装必止于第 5 步，而该函数不在 Task 10 的任何改动区间 | P1 | 立项事实与 AC-12 登记；Task 10C 红格补修复（区间按值传递、赋值经 `printf -v "$1"`）与三条 `ss` 替身断言，绿格改动区间补 `:357-385`，变异格补两项 |
| R5-03 | 验收场景「普通用户访问管理面」被 Round 4 写成「操作前后角色表与审计条目数不变」——全表计数等值断言，与测试隔离约束「不对全局计数或全库聚合做等值断言」互斥（cr.yaml 双进程共用同一套 PG，并发写入方还有 RBAC 与认证验收），随机红 | P1 | 改为以本场景身份过滤的计数（唯一角色名前缀的 `roles` 行数、以本场景用户过滤的审计行数），不做全表计数 |
| R5-04 | R4-02 的论断「compose 按字面取值」不实——Compose v5.1.0 实测（11 种形态不一致）：未加引号与双引号值里的 `$VAR` 被展开、未加引号值的行尾注释被剥离、`KEY = value` 合法、双引号内的反斜杠转义被解释、首尾空白被裁剪。逐键回读与 Compose 的一致范围未交代；`KEY = value` 会被存在性判定视为缺失而追加新值，恰是 R3-02 要防的失配 | P2 | 写明 Compose 的实际语义与逐键回读的一致范围；补缺前加形态预检（四类形态命中即 `error_exit`、提示改写）；回读对未加引号的值剥离首尾空白；变异格补预检样本 |
| R5-05 | 台账 R4-26 记「拆成两行」，正文回归面清单未改——`tests/acceptance/test_acceptance_document_upload.py` 仍被列为「经网关后受标准档配额约束」（该文件零处 `create_app()`，用裸 `FastAPI()` 加替身，不经网关） | P2 | 按 R4-26 的诊断拆成两行 |
| R5-06 | 「测试要求与质量门禁」的分层覆盖率是未适配的模板文本：「各层覆盖率达标（`pytest --cov=src/[layer]`）」——仓内 Makefile 明文禁止该形式（`[tool.coverage.run] source=["src"]` 会覆盖 `--cov`，TOTAL 恒为全 `src`，门禁必红）；「安全层 ≥85%」「架构层 ≥85%」在 `scripts/check_coverage_gates.py` 里不存在（只有 domain 90、application 85、infrastructure 75、整体 80）；「集成测试覆盖率 ≥70%（`pytest --cov=tests/integration`）」测的是测试代码自身 | P2 | 改写为以仓内门禁脚本为准的三行；接口层与安全层目标降为本 Story 的文件级自检；删除「架构层」与「集成测试覆盖率」两条 |
| R5-07 | 「Redis 连接池的在用连接数回到 0」不可按字面观测——redis-py 5.3.1 异步连接池没有公开的在用计数（只有私有的 `_in_use_connections`）；且 teardown 规定先 `await close()` 再清缓存，断言时点未定 | P2 | 改为公开接口的行为断言（压测后从同一连接池连续取满 `max_connections` 个连接全部成功，随即归还；在 `close()` 之前做）；PG 检出数写明算法（`get_size()` 减 `get_idle_size()`） |
| R5-08 | 7D 集成红格列入「`create_app()` 在 bootstrap 之前可调用」——集成层的会话夹具已完成 bootstrap，不 mock 则重复断言恒真，mock 则违反集成禁 mock 的纪律；承载位本就是 `test_app_lifespan.py:163-174` | P2 | 从集成红格删去，注明由既有 lifespan 用例承载 |
| R5-09 | Subtask 11.6「实现循环依赖检测（使用 ruff 的 `E` 规则或 `isort --check-only`）」是未适配的模板文本——ruff 的 `E` 只管空白与行宽、isort 只管 import 顺序，都不检测循环依赖；`.importlinter` 的五条契约只约束层间方向，没有 cycles 契约 | P2 | 改为「本 Story 新增模块之间 import 无环」的 AST 判环（写在架构测试内，不引入工具）；DoD 同步 |
| R5-10 | 实机清单第 5 步的判别仍差一个间隙：令牌自最后一条被放行的请求起每 3 秒回补 1 个，「逐次间隔不超过 1 秒」允许四个间隙累计 4 秒，第 3 条伪造请求可能被放行而误判为 Traefik 透传了伪造头 | P3 | 判别条件改为累计间隔不足 3 秒（循环脚本连续发出） |
| R5-11 | 7C 红格 ⑦ 要求拒绝日志含「阶段」字段，但 401（认证依赖抛出的 `AuthenticationError`，`context` 由认证依赖决定）、429、503（只有 `component`）、文档关闭的 404 都不带 `context.stage`，字段取值无口径 | P3 | 钉取值规则：带 `context.stage` 时取该值，否则按出口取固定值（认证、限流、文档关闭、限流存储）；设计要点同步 |
| R5-12 | `DomainErrorResponse` 的两处 500 措辞过宽：「`error` 恒含三键」对 500 兜底形态不成立（统一处理器与网关自构的 500 都只有 `code`、`message`，前者还没有 `request_id`）；7C ⑥ 称网关自构 500「与路由级未预期异常的形态一致」 | P3 | schema 说明限定为「领域异常经共享构造渲染的错误体」，500 兜底不在覆盖面内；7C ⑥ 写明一致的范围与差异 |
| R5-13 | 配额敏感地址的碰撞概率量级写小——两个进程各约 6 个场景共 12 个地址落在 131072 个地址的保留段，两两相撞约 66 ÷ 131072 ≈ 5×10⁻⁴（万分之五），不是「万分之一量级」 | P3 | 改为算式与量级 |
| R5-14 | Round 4 的三处联动漏网：7D 红格仍写「连接池不随单例驱逐而关闭」；Subtask 8.4 标题仍是「缺省值断言同步」；`GatewayLengthRequiredError` 的触发场景仍是「无法解析」 | P3 | 逐处改成新口径 |
| R5-15 | 批量端点的内存口径只对大文件成立——Starlette 对不超过 1 MiB 的表单文件不落盘，全由小文件组成的请求内存峰值约为请求体大小；`/tmp` 占用约为请求体中大文件部分的两倍 | P3 | 配置表、设计要点、OD-21 三处改准 |
| R5-16 | 两处精度：10D 红格「迁移容器存在（此时已 `exited`）」不恒成立（`up -d` 在其启动前失败时停在 `created`，退出码显示 0、日志为空）；上传层的 `+ 4 × 65536 + 64 KiB` 下界被同句的 `+ 1 MiB` 蕴含 | P3 | 失败分支按状态分写；下界注明是说明性断言 |
| R5-17 | 三处红格调用红阶段尚不存在的符号却没写 import 位置：`build_domain_error_response`（Task 1B，同文件有既有用例）、`auth_context`（Task 7A，扩展的是既有文件）、`load_auth_config`（Task 8B，同文件有既有用例）——顶部 import 会让既有用例在收集期 `ImportError` 连坐，与同格写的「既有用例零改动」相抵 | P3 | 三处补「import 写在用例内，绿阶段再提到顶部」 |
| R5-18 | 7C 红格 ⑦「含控制字符的路径与地址在日志字段中已转义」不可按字面构造——客户端地址经解析后恒为规范 IP 或 `0.0.0.0`；httpx 会把裸控制字符百分号编码，真实请求构造不出含控制字符的路径 | P3 | 改为经日志格式化函数直测路径，地址字段不作转义断言 |
| R5-19 | AC-6 的 CSP 判定域未定——「API 响应另带 CSP」没说 `/api/v1` 之外的非文档路径（已认证访问未知路径的 404、`/docs/oauth2-redirect`）算不算 | P3 | 定为除 `docs` 规则三条路径外的全部经网关响应；`no-store` 只加在 `/api/v1/**` |
| R5-20 | 集成文件的真实链用例要用 PG，但只写了 `redis` marker——`tests/integration/conftest.py:58-66` 按文件名自动打标，`test_integration_api_gateway.py` 匹配不到 `database` | P3 | 真实链用例另加 `database` marker |
| R5-21 | BDD 步骤的事件循环载体两说：工具配置表写「用 `event_loop` fixture」，验收测试设计写「文件级共享事件循环」（7-2 先例是模块级 `_shared_loop()`） | P3 | 表格三处改为文件级共享事件循环 |
| R5-22 | 三处「必须猜测」：网段与宿主路由重叠时是告警继续还是中止、bash 里怎么判定两网段相交；镜像三元组「都没有才用缺省值」有两个候选缺省（`install.sh:434` 的 `docker.io` 与安装包 `.env.example:5` 的阿里云——OD-17 ⑤ 登记的存量） | P3 | 重叠即 `error_exit`，写明判定手段与 `ip` 不可用时的处置；缺省取 `install.sh:434` 现值 |
| R5-23 | `SISYS_ADMIN_PASSWORD` 的处置未定——AC-12 把它列为 compose 的「零残留」旧键，而安装脚本仍生成并打印 admin 凭据、`.env.example:22` 仍有该键 | P3 | Task 10C 写明生成、写入与打印保持现状（OD-17 ④ 另案），不从 `.env` 与安装脚本中删除 |
| R5-24 | 测试环境缺省的回归锁一处写「断言 `GatewayConfig.from_env()` 的各档配额」，一处写「断言的是 `os.environ` 的取值」 | P3 | 统一为直接断言 `os.environ` 八键、`from_env()` 解析值为从属断言 |
| R5-25 | 两个收尾场景只有「完成清单确认」，没有可断言对象，而步骤实现禁止占位 | P3 | 写明断言对象：待创建的源码模块逐项存在且可导入、测试文件存在且四目录收集数大于 0 |
| R5-26 | 质量门禁清单里的裸 `poetry run mypy` 不可执行——`[tool.mypy]` 未配置 `files`，无目标即报错 | P3 | 改为 `poetry run mypy src/` |
| R5-27 | 「安装包 `.env.example` 的键与 compose、安装脚本的引用一致」没有口径 | P3 | 定为「无缺省的 `${VAR}` 引用在 `.env.example` 中都必须有键；带 `:-缺省` 的不强制」 |
| R5-28 | 三处红格含锁定现状的特征化用例（既有结果值对象的字段、`.env` 现无限流键、入口脚本的带参路径），红阶段即绿，与 TDD 约束「未确认测试失败就直接写实现」相抵 | P3 | 约束条注明例外；三处标注「特征化锁定，红阶段即绿」 |
| R5-29 | Task 2C 删除 `TestAPISecurityServicePort` 后，同文件 `:19` 的 `APISecurityServicePort` import 成为孤儿（ruff F401 会让 pre-commit 失败），规格未写 | P3 | 绿格写明一并删除 |
| R5-30 | 百并发场景（AC-4、AC-8）与 Redis 连接池上限零余量——网关下每个请求都要为限流取一次 Redis 连接，`RedisConfig.from_env()` 的缺省上限与 `.env.example:48` 都是 100，测试环境未覆盖；池耗尽时 `get_connection` 立即抛 `Too many connections` | P3 | 测试环境缺省补 `REDIS_MAX_CONNECTIONS=256`；项目结构注释同步 |
| R5-31 | 4A 的行为侧断言「带微秒基准前推 49 秒恰可再放行 1 次」对 `tostring` 变异的判别力依赖舍入方向——基准 `.123456` 进位时变异下误拒，`.123441` 退位时变异下仍放行 | P3 | 钉基准取会进位的 `.123456` 并写明原因（直接断言「存回值等于注入时钟」不受方向影响） |
| R5-32 | 「网关 11 类出口各有端到端场景」对适配器层的 400 不成立——400 含 `request_size`（适配器层）与 `path_validation`（服务层）两个 `stage`，场景表没有一个场景发超限的请求行或请求头；7C ② 的「每类出口」对它是否在列含糊 | P3 | 「不规范路径被网关拒绝」场景补两类 `request_size` 样本（9001 字节路径、101 个请求头）；出口枚举注明 400 的两个 `stage`；7C ② 写明含适配器层出口 |

证伪留痕（Round 5 经复核不成立、降级或不改判的疑点）：「行为断言载体不可用按 P2 计」（两路 Agent 各自的口径）——主会话按 P1 计，非 root 的开发机上 Task 10 的行为断言全部无法执行；「epics 逐句对账 21 句」与「25 子句」——切分口径不同，两种切分都全部有承载位，不改文本；「上传层下界 `+ 4 × 65536 + 64 KiB` 是冗余守卫，应删除」——保留并注明被上一条蕴含，它说明 1 MiB 余量的来由；「12.1 的『先红后绿』对测量门禁不成立」——同格已自行说明，不计；「Compose `up -d` 阻塞语义未复现」（终审的探针因镜像拉取停滞而中止）——主会话已在 Round 4 实测，不改判。

**Round 5 第二批（收尾复判后的清偿，2026-12-04，v1.2.5）——20 项：P1×3 + P2×6 + P3×11**
取证方式：两路全新上下文的独立复判（审查对象为第一批提交 `d72b7636`）。其一：Round 5 差集 40 个 hunk 逐 hunk 回读、第一批台账 32 行逐行落点实证（全部落在正文，无簿记失误）、对 Round 4 的勘误逐条核对、7 组新写机制以只读探针回到真实代码与依赖库实测、联动面 8 处。其二：周期闭合；上轮 7 项待清偿逐项复核（6 项实测清偿，1 项登记清偿而修复规格不足）；第一批台账 32 行；第一批所引代码锚点 113 处；Task 10 循环 C 红格逐句；计数 10 组口径（8 组相符）；AC 74 条承载位无缺口；epics 逐句对账 23 个子句全部有承载位。两路各自判定「未收敛」。两位复判员对一处事实结论相同而与主会话相反——都报 `REDIS_MAX_CONNECTIONS` 未进入 pytest 进程环境；主会话以 pytest 插件在真实会话的 `sessionstart` 时点实测该键已是根目录 `.env` 的 20（conftest 的模块导入链触发 litellm 的 `load_dotenv`），按 P1 处置。
**第一批自引入缺陷的形态**：修存量函数时只读了报错的那一行，没有把函数体逐行读完（第三处硬伤就在报错行下面三行）；给预检写黑名单而不是白名单（Compose 的合法写法比枚举的多）；给测试环境补缺省之前，没有在真实会话里量一下这个键是否已经在环境里；把「重叠」写成与全部路由比较，忘了自己的网络也在其中；写断言时凭印象用了另一个库的接口（asyncpg 的 `get_size()`，本仓的连接池是 SQLAlchemy 的）。
对第一批台账的勘误（原行保留）：R5-02 的「两处硬伤」实为三处（见 R5-33）；R5-04 的四类形态预检不全（见 R5-37）；R5-07 的 PG 检出数取法在本仓不可达（见 R5-38）；R5-22 的重叠判定未排除本项目残留网络（见 R5-34）；R5-30 的 `setdefault` 是空操作（见 R5-35、R5-42）；R5-32 补了 `request_size` 样本后出口计数应为 12 类/十一类（见 R5-43）；R5-25 的可断言对象对多数待修改文件不成立（见 R5-49）；R5-27 的口径对安装脚本不可机械执行（见 R5-50）；R5-31 未钉时间戳整数位数（见 R5-51）；R5-16 的绿格、R5-19 与 R5-21 各留一处联动漏网（见 R5-45、R5-47、R5-48）；R5-01 的载体对完成信息函数不成立（见 R5-36）；第一批取证方式里的「39 个 TDD 循环」实为 26（见 R5-44）；上一段勘误里「R4-03 的恒含三键」实为 R3-09 写入、R4-03 沿用。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R5-33 | 端口避让函数实为三处硬伤，第一批只写了两处：`:364` 的 `local original_port="${!port_ref}"` 在 nameref 上取到的是被引用变量的名字而不是端口值（bash 实测 `${!ref}` 得变量名），被占判定恒不命中——按第一批的修复写法只改 `:361` 与 `:379` 后，「改用首个空闲端口」与「区间占满 `error_exit`」两条断言仍红 | P1 | 修复面补 `:364`（取值改 `local original_port="$port_ref"`）；立项事实、AC-12、红格同步为「三处」；变异格补「改回 `${!port_ref}`」 |
| R5-34 | 网段重叠核对没有排除本项目自己的残留网络：Docker 为用户自定义网络在宿主装路由，上一次 `up -d` 失败后 `sisys-network` 仍在——迁移失败后重跑 `install.sh` 会被自己的旧网络判为重叠并 `error_exit`，与实机清单第 8 步、Task 10 完成标准的「失败后重跑」互斥；`ip -o route show` 里的 `default` 行与无前缀的主机路由也未处置 | P1 | 先 `docker network inspect sisys-network`：子网相等则跳过自有网桥那一条，不等则提示先 `docker compose … down`；改用 `ip -o -4 route show`，`default` 行与无前缀行跳过；替身清单补 `ip`；红格与变异格补「自有网络残留」「他人网段相交」两类样本 |
| R5-35 | `REDIS_MAX_CONNECTIONS` 的 `setdefault` 是空操作：根目录 `.env:26` 为 20，conftest 的模块导入链会触发 litellm 的 `load_dotenv` 把它加载进 pytest 进程环境（主会话在真实会话 `sessionstart` 时点实测为 20）——网关下每个在途请求占一条 Redis 连接，三个百并发用例会落在 20 连接的池上，以 `rate_limiter_store` 的 503 收场 | P1 | 测试环境缺省改为强制覆盖为 256；回归锁以预置 20 的形态书写 |
| R5-36 | 加载副本「不需要 root、只在临时目录产生文件」对 `show_completion_message()` 不成立——`:571` 硬编码 `mkdir -p /opt/sisys`，`:592` 调 `at`、`:596` 起 24 小时后台 `sleep`；`.env.example` 的落位与 `pull_images()` 的 `sleep 5` 重试也不在替身清单内 | P2 | 绿格把 `:571` 改为 `mkdir -p "$(dirname "$CRED_FILE")"`；替身清单补 `at`、`sleep`、`ip`；`.env.example` 随副本放进临时目录 |
| R5-37 | 第一批的形态预检是四类黑名单，漏了 Compose v5.1.0 的合法写法：带引号值后的行尾注释（`KEY='abc' # c`）、`KEY: value` 冒号分隔（存在性判定视为缺失，会追加新值）、多行引号值、引号后跟其它字符、单引号内的 `\'` | P2 | 改为白名单——逐键回读只对四种取值形态与 Compose 一致，其余一律 `error_exit` 并提示改写；变异格补三种样本 |
| R5-38 | 连接无泄漏断言里的 PG 检出数写的是 asyncpg 的接口（`get_size()` 减 `get_idle_size()`），本仓 PG 引擎由 `create_async_engine` 创建，连接池是 SQLAlchemy 的 `QueuePool`——按字面写即 `AttributeError` | P2 | 改为 `QueuePool.checkedout()`，并写明取引擎 `.pool` 的方式 |
| R5-39 | 红格对 `:470` 的诊断与修法不成立：清单式 `export` 作用在 `setup_env_file` 的 `local` 变量上，函数一返回就失效——现存代码里完成信息函数在 `:577` 就会以 `SISYS_APP_PORT: unbound variable` 中止（不是 `:581`、`:610`），只往清单里补两个名字不解决问题 | P2 | 改写为「导出必须在函数返回后仍然可见」：回读 `.env` 后以赋值形式导出或由函数输出 `export` 行、调用方 `eval`；行为断言在函数返回之后检查环境变量 |
| R5-40 | 变异格的样本与形态预检相抵：「换成 `source .env` → 含空格与 `$` 的手写值原样导出」——预检要求含 `$` 的值写成单引号，而单引号值在 `source` 下取值相同，变异不可判别 | P2 | 样本改为未加引号的含空格值（不含 `$`）——`source` 下报 `command not found`、rc=127 |
| R5-41 | 交付形态的连接池同样零余量：安装包 compose 没有设置连接池上限，应用缺省 100 低于 IP 层突发 200 与上传档突发 400——超出 100 路的在途请求会以 503 收场 | P2 | 运行契约映射表补 `REDIS_MAX_CONNECTIONS=512`；Task 10 循环 A 的静态断言同步 |
| R5-42 | `REDIS_MAX_CONNECTIONS` 第一批只写在绿格：红格无回归锁、变异格无对应项、测试分类表与回归面清单未同步；红格里「根目录 `.env` 经 `dotenv_values` 进入测试环境」的机理也不准（`dotenv_values` 不写 `os.environ`，实际路径是 conftest 导入链里的 `load_dotenv`） | P3 | 红格补预置 20 的回归锁；变异格、测试分类表、回归面清单、接线断言清单同步；机理句改准 |
| R5-43 | 出口计数口径不自洽：403 按 `context.stage` 计三类，400 却按状态码计一类——第一批写明 400 含两个 `stage` 后，按正文自己的枚举实为 12 类出口、十一类拒绝出口，六处仍写「11 类」「十类拒绝」 | P3 | 六处统一为 12 类/十一类，并写明计数口径（状态码 + `stage`） |
| R5-44 | 第一批取证方式自报「39 个 TDD 循环」，正文里的 TDD 循环标题实为 26 个（107 格可复现：26×4 加 Task 12 的 3 格） | P3 | 改为 26 |
| R5-45 | Task 7 循环 C 红格 ④ 的 CSP 豁免只列 `/docs`、`/redoc` 两条路径，AC-6 定的是 `docs` 规则的三条路径 | P3 | ④ 补 `/openapi.json` |
| R5-46 | AC-6 与设计要点仍写「路径与地址截断并转义控制字符」，与循环 C 红格 ⑦「地址不作截断与转义断言」冲突；⑦ 把「构造不出含控制字符的路径」归因于 httpx 的百分号编码，实测 httpx 对 URL 中的非打印字符直接抛 `InvalidURL` | P3 | 两处改为只对路径截断与转义；⑦ 的归因改准 |
| R5-47 | 验收测试编写规范仍写 `event_loop.run_until_complete()`，与「不用 `event_loop` 夹具」冲突；工具配置表引用的节名「验收测试设计」在全文不存在 | P3 | 改为文件级共享事件循环；节名改为「验收测试编写规范」的「事件循环与清理」 |
| R5-48 | 联动三处未同步：项目结构里 `install.sh` 的注释缺 `L357-385`；Subtask 10.11 标题未含形态预检、端口避让与网段核对；Task 10 循环 D 的绿格未随红格补「打印其状态」 | P3 | 逐处补齐 |
| R5-49 | 收尾场景 1 的可断言对象「待修改的源码文件含本 Story 新增的函数或类定义」对多数文件不成立（`api_app.py`、`document_upload.py`、`jwt_service.py` 等没有新增函数或类） | P3 | 改为逐文件给出可断言标识 |
| R5-50 | 「`.env.example` 的键与引用一致」的口径对安装脚本不可机械执行——脚本里带花括号的 `${VAR}` 全是 shell 局部变量，`.env` 键以 `$VAR` 与逐键回读出现 | P3 | 口径改为「安装脚本从 `.env` 回读或写入的键集合」 |
| R5-51 | 微秒样本只钉了小数位，没有钉时间戳整数部分的位数——整数部分不超过 4 位时 `%.14g` 保留全部 6 位小数、不发生舍入，对 `tostring` 变异没有判别力 | P3 | 钉 epoch 秒量级（整数部分 10 位） |
| R5-52 | `.env` 已存在且各端口键均有值时，是否仍执行端口避让未定——执行则结果被弃用，宿主端口全忙时重跑还会被一个用不上的结果中止 | P3 | 写明此时跳过端口避让 |

证伪留痕（第二批经复核不成立或不改判的疑点）：「`REDIS_MAX_CONNECTIONS` 未进入 pytest 进程环境」（两位复判员的实测结论）——主会话在真实会话的 `sessionstart` 时点实测为 20，不成立；「交付形态的连接池零余量应登记留项而不修」——映射表补一键即可消除，直接修；「`.env` 已存在时仍执行端口避让」——改为跳过。

**Round 5 第三批（第二批的回归核查之后的清偿，2026-12-04，v1.2.6）——9 项：P1×2 + P2×3 + P3×4**
取证方式：一路全新上下文的独立复核（审查对象为第二批提交 `fb390e20`）：第二批差集 24 个 hunk 逐 hunk 回读（Task 10 循环 C 红格逐句）、全文 15 组旧口径回扫（正文残留 0 处）、第二批台账 20 行逐行落点实证与 13 条勘误核对（全部属实、计数闭合）、7 组机制以只读探针实测、9 处联动面核对。主会话对每条发现亲手复核，并在落笔前以探针验证新写法（同名 `local` 对导出的掩蔽、网桥名的推导、白名单正则的 28 个样本、端口避让函数在 4000 行噪声下的三条断言、`%.14g` 的整数位界限）。探针还抓回一处写法缺陷：缓存变量若在赋值之后才声明 `local`，已缓存的值会被清空——已在措辞里写明。
**第二批自引入缺陷的形态**：修法只说了一半（「以赋值形式导出」没提同名 `local` 会掩蔽它）；给了一个没有推导规则的量（「记下该网桥名」——本项目网络的 `Options` 为空，网桥名要按网络 Id 拼）；白名单的四种形态与拒绝清单互相打架；改名变量没数引用点；写门槛数字凭印象（`%.14g` 的「不超过 4 位」实为 8 位）。
对第二批台账的勘误（原行保留）：R5-39 的赋值式导出在同名 `local` 下仍失效（见 R5-53）；R5-34 的自有网络查询未写 `sudo docker` 与网桥名推导（见 R5-54）；R5-37 的白名单定义自相矛盾（见 R5-55）；R5-49 仍漏四个待修改源码文件（见 R5-56）；R5-33 的修复写法漏了三处 `$range_ref` 引用与一处 `pipefail` 潜伏缺陷（见 R5-57）；R5-36 的绿格改动未写入绿格（见 R5-58）；R5-38 的引擎取法表述不准（见 R5-59）；R5-51 的「不超过 4 位」应为 8 位（见 R5-60）；R5-48 的项目结构注释重复列了一次行号区间（见 R5-61）。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R5-53 | `:470` 导出的修法只说了一半：函数内声明过同名 `local` 时，赋值式 `export KEY="$value"` 同样只写局部变量、随函数返回销毁（bash 5.1 实测）——按第二批的第一种写法照做，行为断言必红 | P1 | 写明同名 `local` 的掩蔽；可行写法二选一：端口避让改用小写的局部名之后再以赋值形式导出，或由函数输出 `export` 行、调用方 `eval` |
| R5-54 | 自有残留网络的查询写成裸 `docker network inspect`——脚本对守护进程命令一律用 `sudo docker`，新装 Docker 的同一会话里裸 `docker` 无权访问套接字，查询失败会被误判为「网络不存在」；「记下该网桥名」没有推导规则——compose 创建的本项目网络 `Options` 为空，网桥名是 `br-<网络 Id 的前 12 位>`，Go 模板缺键时的输出还须防 | P1 | 改为 `sudo docker network inspect`；写明子网与网桥名的推导（`with` 模板取值，为空时按网络 Id 拼） |
| R5-55 | 白名单的四种取值形态与拒绝清单互相矛盾（允许单引号内含非 `\'` 的反斜杠，却又无条件拒绝反斜杠）；裸值没排除引号开头与引号外空白（`KEY='a'b`、`KEY='abc'  ` 与 Compose 取值不一致）；作用面写成 `KEY=…` 行，字面漏了等号前空白、冒号分隔与多行 | P2 | 改为整行匹配的四形态保守白名单（给出正则），预检作用于全部非空非注释行；主会话以 28 个样本验证 |
| R5-56 | 收尾场景 1 的逐文件可断言标识只列了 12 个待修改源码文件中的 8 个 | P2 | 补齐 `api_security_service.py`、`api_security_result.py` 与两个 `__init__.py` |
| R5-57 | 端口避让的修复写法改名了区间变量却没提 `:373`、`:374`、`:384` 三处引用（`set -u` 下首次避让即报未绑定）；另有一处潜伏缺陷——`set -o pipefail` 下 `ss` 输出较大时 `grep -q` 匹配后提前退出，`ss` 以 SIGPIPE 结束，端口被误判为空闲（已实测复现） | P2 | 保留变量名、只去掉 `-n`；两处判定改为对缓存值 `grep`，缓存变量在赋值处声明 `local`；断言与变异格补大输出样本 |
| R5-58 | 第二批把完成信息函数 `:571` 的改动写进了红格的说明，绿格没有；调用该函数时 `at` 替身是必需的（没有 `at` 命令的宿主走后备分支，会当场删除凭据文件） | P3 | 绿格补该改动；红格注明 `at` 替身必需 |
| R5-59 | 「照 `RedisManager` 的取法拿到引擎的 `.pool`」不准——`RedisManager` 没有公开的 `.pool`；组合根本就注册了 `postgresql_async_engine` 单例 | P3 | 改为从组合根解析该单例取 `.pool` |
| R5-60 | `%.14g` 不发生舍入的整数位界限写成「不超过 4 位」，实为 8 位（9 位起才舍入） | P3 | 改为 8 位 |
| R5-61 | 项目结构里 `install.sh` 的注释把 `L357-385` 列了两遍 | P3 | 去掉重复 |

证伪留痕（第三批经复核不成立或已处置的疑点）：「v1.2.5 更新说明末尾的『收敛声明见文末』悬空」——属实；收敛声明在第四批写入文末；其余发现全部成立并已清偿。

**Round 5 第四批（最终清偿与用户裁定落档，2026-12-04，v1.2.7）——4 项：P1×1 + P2×1 + P3×2**
取证方式：一路全新上下文的独立复核（审查对象为第三批提交 `6dcdc79f`）：第三批差集 13 个 hunk 逐 hunk 回读（Task 10 循环 C 红格与「安装包网络与端口形态」被改句逐句）、12 组全文旧口径回扫、6 组机制以只读探针实测（bash 5.1、Docker Compose v5.1.0、本机的 `sisys-network` 与 IPv4 路由、fakeredis 的 Lua 5.1、组合根的 `postgresql_async_engine`）、58 处代码行号锚点全部吻合、五张台账 261 行逐行实数、10 处联动面、AC 74 条验证标准与 epics 逐句对账。第三批的 9 行里 8 行成立，1 行（R5-53）写入的第二种写法不可行。
**第三批自引入缺陷的形态**：给出「二选一」的写法时只实测了第一种；证伪留痕把「将要做的事」写成了「已做」。
对第三批台账的勘误（原行保留）：R5-53 的第二种写法不可行（见 R5-62）；R5-57 的潜伏缺陷未同步到立项事实与 AC-12，绿格与项目结构的改动区间漏列 `:241`、`:637`（见 R5-64、R5-65）；第三批证伪留痕里「收敛声明随本批写入文末」的记述失实（见 R5-63）。
**用户裁定落档（2026-12-04）**：「用户裁定」第 9 条的四项审查新增——安装包数据库迁移、基础设施端口只绑回环与 Traefik 绑 IPv4、安装脚本端口避让函数的存量修复、安装包连接池上限——用户裁定不予追认、范围保持不变：四项留在本 Story 内照本文本执行，标注改为「审查新增·未追认」，不记为用户裁定，不删不改任何改动与断言；是否移出另待裁定。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R5-62 | `:470` 导出的「可行写法二选一」里第二种写法（函数把 `export KEY=value` 行写到标准输出、调用方 `eval`）在 `install.sh` 的上下文里不可行：`log` 与 `next_step` 也写标准输出，`eval` 直接报错；`$(…)` 在子 shell 里运行会丢掉 `STEP` 与 `COMPLETED_STAGES` 的更新；未转义的输出遇到含空格的密码被静默截断 | P1 | 删去第二种写法，只保留已实测可行的「小写局部名 + 回读后赋值式导出」，并写明另一种写法不可行的原因 |
| R5-63 | 第三批的证伪留痕写「收敛声明随本批写入文末，已处置」，而该批并未写入收敛声明；v1.2.5、v1.2.6 两条版本说明末尾的「收敛声明见文末」悬空 | P2 | 订正证伪留痕的记述；收敛声明随本批写入文末 |
| R5-64 | Task 10 循环 C 绿格与项目结构里 `install.sh` 的改动区间漏列红格明示要改的 `:241`（预检端口数组去掉 8080）与 `:637`（幂等检查的服务清单补 `sisys-rabbitmq`） | P3 | 两处补齐 |
| R5-65 | 立项事实、AC-12 与「用户裁定」第 9 条的端口避让条目只写「三处硬伤」，未同步第三批增补的「一处潜伏缺陷」 | P3 | 三处补齐 |

证伪留痕（第四批经复核不成立或已处置的疑点）：无——终审的 4 条发现全部成立并已清偿；本批不含新机制。

**Round 5 收尾订正（2026-12-04，v1.2.8）——2 项：P3×2**
取证方式：续接同一独立终审员复核第四批（12 个 hunk）——第四批 4 项清偿全部落位、与源码一致、未损相邻语句；用户裁定落档 7 处口径统一（正文「待追认」零残留，四项改动与断言零删减）；收敛声明的全部数字与论断逐项核对相符；判定已收敛、可进入 `dev-story`。另报 2 条表述瑕疵，随本批订正。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| R5-66 | 收敛声明的关键定谳第 2 条把「新增模块零 `JWTService` 引用」误挂在 DC-3（DC-3 是端口整改与新增两个基础端口） | P3 | 改挂 DC-2，并补写 DC-3 的本义 |
| R5-67 | 收敛声明的验证面写「前四轮 P0 与 P1 中 1 条被订正、其余 46 条成立」，漏计同样被后续轮次订正了原行表述的 R4-01 等 | P3 | 改为「修复全部在终态落位，其中 R1-01、R2-02、R4-01、R4-02 的原行表述被后续轮次订正」 |

**收敛声明（Story 7.3 文档审查周期，2026-12-04，基于 v1.2.8）**
- **周期概览**：自立项提交 `28ad40a2`（v1.1.1）起五轮审查、九次修订提交——`fd1ad1c4`（Round 1，v1.2.0，72 项：P0×3 + P1×18 + P2×41 + P3×10）、`6ad4c2c2`（Round 2，v1.2.1，49 项：P0×3 + P1×15 + P2×18 + P3×13）、`d441e725`（Round 3，v1.2.2，28 项：P1×6 + P2×11 + P3×11）、`c0b88301`（Round 4，v1.2.3，51 项：P1×2 + P2×10 + P3×39）、`d72b7636`、`fb390e20`、`6dcdc79f`、`4f38ca42` 与本批提交（Round 5，v1.2.4 ~ v1.2.8，67 项：P1×9 + P2×16 + P3×42）；五张台账合计 267 项（P0×6、P1×50、P2×96、P3×115）。每次提交只含本文件，提交信息不含 AI 辅助署名。终态：12 条 AC（74 条验证标准）、13 个 Task、128 个 Subtask、26 个 TDD 循环（107 格）、29 个验收场景、20 条架构决策（DC-1 ~ DC-20）、21 条偏离声明（OD-1 ~ OD-21）、12 类出口（十一类拒绝）。
- **关键定谳**：
  1. 网关是进程内中间件（层序 ExceptionContext → ApiGateway → Session），默认拒绝；Traefik 只承担传输层入口（DC-1）。
  2. 认证只经共享认证依赖的闭包显式传参，每请求恰一次，新增模块零 `JWTService` 引用（DC-2）；既有 `APISecurityServicePort` 整改至 v2.0.0 并新增令牌桶与注入检测两个基础端口（DC-3）。
  3. 可信代理缺省只含回环——缺省含内网段会让经 Traefik 的内网客户端坍缩为代理地址；安装包以固定网段与 Traefik 静态地址显式信任，REST 启动带 `--no-proxy-headers`（DC-7、DC-17）。
  4. `X-Forwarded-For` 取全部头值、逗号拼接切分、逐项剥离空白再解析；整链不可信按 `0.0.0.0` 处理并限频告警。
  5. 限流是 Redis Lua 原子令牌桶，三层五档；分片上传单独成档（`ip_upload:` 与 `user_upload:` 桶）；存储不可达 fail-closed（DC-4）。
  6. 请求行与请求头的体量判定在适配器层、先于 `evaluate()`；三层请求体上限是单请求上限（2 MiB、100 MiB 加 1 MiB、512 MiB），上传与批量端点的 `metadata` 另设 65536 字符上限；分块请求与不可解析的声明长度一律 411（DC-16、OD-21）。
  7. 拒绝响应经共享构造显式渲染，并以关键字实参传入 `metrics` 计数——中间件内 `raise` 领域异常会落 500；新增 `DomainErrorResponse`，既有 `ErrorResponse` 不动（DC-8、OD-5）。
  8. 文档开关在网关与应用两层生效：关闭时三条文档路径 404、`/docs/oauth2-redirect` 未认证 401（DC-20）。
  9. 认证配置在组合根接线处经 `load_auth_config()` fail-fast；访问令牌签发并校验 `iss`、`aud` 与 `typ=at+jwt`（DC-11、DC-12）。
  10. 镜像入口默认启动 REST，k3s 以显式占位模式过渡；Linux 安装包对齐运行契约并补 RabbitMQ，迁移以 `python -m alembic` 在一次性容器内执行（DC-13、DC-14、DC-18）。
  11. 安装脚本：`.env` 只补缺失键、以整行白名单预检并逐键回读（不用 `source`）；端口避让函数的三处硬伤与一处潜伏缺陷随 Task 10 循环 C 修复；行为断言走按行首模式改写的加载副本；网段核对先排除本项目自己的残留网络。
  12. 测试面：验收不做全表计数、不用间谍，调用计数类断言由单测与集成承载；测试环境八个限流键取宽松缺省、`REDIS_MAX_CONNECTIONS` 强制覆盖为 256；出口按「状态码 + `context.stage`」计 12 类。
- **验证面**：多路独立取证、主会话逐条复核关键结论。锚点 494 个事件逐条裁定，其中 483 个三项成立，其余已订正；五张台账 267 行逐行落点实证；前四轮的 P0 与 P1（47 条）逐条落点复核——修复全部在终态落位，其中 R1-01、R2-02、R4-01、R4-02 的原行表述被后续轮次订正（以各批勘误段为准）；AC 74 条验证标准承载缺口 0；epics Story 7.3 段逐句对账（按行 21 句、按子句 23 ~ 25 条）全部有承载位或偏离登记；全文计数（场景 29、AC 12、Subtask 128、TDD 循环 26、DC 20、OD 21、配置键 16、出口 12 类与十一类拒绝）经独立实数核对一致。shell 作用域与管道、Compose 对 `.env` 的取值、Docker 网络与网桥、redis-py 连接池、SQLAlchemy 连接池、python-jose、FastAPI 文档路由、httpx、uvicorn 两种解析实现、Lua 的数值舍入等关键机制均以只读探针实测。
- **遗留**：(1) 只能在实机确定的验证项——Dev Notes「Linux 安装包实机验收清单」8 步与 Task 9.12 的 k3s 渲染留痕；(2) 审查新增·未追认四项（「用户裁定」第 9 条——用户 2026-12-04 裁定：范围不变、不记为用户裁定；是否移出另待裁定）；(3) 登记到其它专项的留项 17 条（OD-1、OD-3 ~ OD-7、OD-9 ~ OD-11、OD-13、OD-14、OD-16 ~ OD-21）；(4) 第四批的清偿、用户裁定落档与本声明经独立复核确认，复核另报的 2 条表述瑕疵已订正。
- **判定**：五轮审查收敛——已知的 P0 与 P1 全部清偿，无遗留；本 Story 可进入 `dev-story`。

---

### 🔍 代码审查发现 Review Findings [代码审查/修正必选]

**审查日期:** 2026-12-07 起（C1~C5 循环五轮）
**审查模式:** full（盲审 + 边界巡检 + 算法与存储 + 安全攻防 + 测试判别力 + 交付面 + 验收审计七视角；C3 方案评审门禁——非「优秀」不改码）
**审查范围:** 开发提交 `a3627421..70b9ed7f`（82 个文件，+13460/−1148）

##### Round 1 调研取证（C1）

**视角执行情况：** 边界与分支巡检、交付面两个视角由独立调研 Agent 完整回报；验收审计的五个子审计完成（AC-1/2/3、AC-4/7、AC-5/6、AC-9/10、行号锚点抽查 24 处）。盲审、安全攻防、限流算法三个调研 Agent 与「架构测试盲区」「修改的既有测试」两个子审计因账户 API 速率限制（429）中止——相应取证由主会话亲自完成并实测（下列证据 1~4），并留待 Round 2 以低并发补做回归核查。

**主会话实测证据：**
1. **正则耗时**（15 次取最小值）：`' or ` 重复在 4 / 8 / 16 KiB 下 28.5 / 115.7 / 462.8 ms（每翻倍约 ×4）；`' and ` 重复 23.5 / 91.5 / 371.1 ms；其余九条特征对十四类对抗串在 16 KiB 下均 < 2 ms。
2. **可信代理解析**：`resolve_client_ip("::1", ["198.51.100.7"], 缺省可信代理)` 得 `::`（应为 `198.51.100.7`）；对端 `127.0.0.1` 与 `::ffff:127.0.0.1` 均正确取转发链；可信代理写成 `/128` 的 IPv6 地址时对端与链上该项同样不命中。
3. **令牌桶差分**（fakeredis / Lua 5.1，对照精确有理数参考实现：400 序列 × 61 步 = 24400 步）：原实现 `allowed` 不一致 438 步、`remaining` 2269 步、`retry_after` 1295 步、`reset_at` 21812 步（偏宽 356 步、其余 82 步为偏宽放行之后的状态漂移）；补「补充触及容量即把时间基准推进到当前」后四项均为 0。
4. **测试面**：网关相关单元测试基线 1536 绿；既有测试差异中被删除的断言仅三处且均为加强（幽灵端口契约类由硬断言文件取代、接线测试改探豁免路径并扩展为三层序、验收清理函数限定临时目录范围）；验收测试零替身——网关集成测试有两处穿透式 `mock.patch` 间谍（`verify_token` 的计数包装与 `publish_auth_result` 的 `wraps`，调真实实现、只计调用；引入于开发提交 `a3627421`，非本周期。原记述「验收与网关集成测试零替身」不准，Round 5 终审订正，登记 `7-3-DF34`）。

#### 需决策 Decision Needed

（无——Round 1 的处置均可由规格文本与实现现实直接判定，不涉及需用户裁定的歧义。）

#### 已修复 Patch

- [x] [7-3-P0-01][Review][Patch] **注入检测 SQL 恒真式正则二次回溯——限流与认证之前的 CPU 拒绝服务** [src/infrastructure/security/injection_detector_impl.py:20] — 左操作数字符类 `[\w'"\s]` 含空白、与紧随的 `\s*` 重叠，`' or ` 重复触发二次回溯（16 KiB 463 ms）；注入检测先于匿名层限流与认证、同步占用事件循环，未认证请求即可用约 16 KB/请求耗尽 worker，既有线性锁的对抗串清单不含该形态
- [x] [7-3-P1-02][Review][Patch] **IPv6 回环与 /65~/128 网段的可信代理永不命中** [src/interfaces/api/middleware/api_gateway.py:131-133,166,182] — 对端与转发链各项先做 /64 归一再判可信，`::1` 被归一成 `::`，缺省可信代理的 `::1` 项是死配置；`GATEWAY_TRUSTED_PROXIES` 接受的 IPv4 映射网段（`::ffff:10.0.0.0/104`）同样永不命中
- [x] [7-3-P1-03][Review][Patch] **注入检出的命中规则与证据片段未进任何日志** [src/infrastructure/security/api_security_service_impl.py:190-192] — 检测结果的 `injection_type` 与 `original_input` 取出即弃，拒绝日志只有六字段；规格（AC-5、异常契约「消息安全性审查」）要求二者只进结构化日志（含 `request_id`）
- [x] [7-3-P1-04][Review][Patch] **令牌桶补充触及容量时未丢弃时间余量** [src/infrastructure/security/token_bucket_rate_limiter.py:44-50] — 桶回满后时间基准仍停在整令牌边界，余量留到之后：下一枚令牌最多提前不到一个间隔到位（放行判定偏宽）、`retry_after` 与 `reset_at` 相应偏早（差分实测见证据 3）
- [x] [7-3-P1-05][Review][Patch] **时间基特征误拦商业词** [src/infrastructure/security/injection_detector_impl.py:23] — `\b(?:sleep|benchmark|pg_sleep)\s*\(` 对 `对标分析 benchmark (2026)`、`sleep (rem) phase` 判注入（403）；「benchmark」是战略平台的高频业务词，且该特征在规格特征集之外、零测试样本
- [x] [7-3-P1-06][Review][Patch] **端口避让同趟分配撞车** [delivery/sisys-linux-installer/linux/install.sh:357-391,607-608] — 每次调用重新拍 `ss` 快照，本趟刚分配的端口尚未监听不在快照里；MinIO 的两个避让区间重叠（`9001-9010` 与 `9002-9011`），API 让到 9001 后 Console 仍判 9001「可用」→ 同端口写入 `.env`，重跑因端口键齐全跳过避让而永久失败
- [x] [7-3-P1-07][Review][Patch] **`unhealthy` 被判健康、应用未健康仍宣告安装成功** [delivery/sisys-linux-installer/linux/install.sh:793,815-828,866；tests/verify_install.sh:93-100] — `grep -q "healthy"` 匹配 `unhealthy`；应用等待超时只 WARN，随后无条件打印「所有服务运行正常」；验证脚本对应用与 Traefik 另有「容器在运行即通过」的兜底
- [x] [7-3-P1-08][Review][Patch] **`openssl` 缺失时凭据被写成空值** [delivery/sisys-linux-installer/linux/install.sh:627-634] — 实参位置的命令替换失败不触发 `set -e`，四个凭据键与 `JWT_SECRET_KEY` 均写空值（本 Story 改写 `setup_env_file` 时引入的回归：改写前以赋值形式生成，失败即中止）
- [x] [7-3-P1-09][Review][Patch] **架构总览图与选型表仍写外置 Kong/Traefik 网关** [docs/architecture/architecture.md:237,1712] — 与同文档 ADR-010 修订文本「四项能力由进程内中间件承载、Kong 零落地」自相矛盾；另：项目树未列入网关新增文件、职责表一行重复列请求头
- [x] [7-3-P2-10][Review][Patch] **三个安全头与 CSP 用 `setdefault`、不强制覆写** [src/interfaces/api/middleware/api_gateway.py:378-384] — 下游自设 `X-Frame-Options: SAMEORIGIN` 等较弱取值时网关原样放行；规格只对 `Cache-Control` 写「未自带时」
- [x] [7-3-P2-11][Review][Patch] **多前缀规则的优先级按「规则自身最长前缀」而非「命中前缀」比较** [src/domain/services/gateway_route_policy.py:110-112,157] — 缺省路由表的前缀规则均为单前缀，现网不受影响；自定义表可复现（规则 X 的另一个前缀更长时遮蔽本应命中的规则 Y）
- [x] [7-3-P2-12][Review][Patch] **故事文本与实现不一致（七处）** — Task 10 循环 C 的变异格写「改回 `${!port_ref}` 必红」而实现正是该写法（`:1225`）；场景表两个收尾场景名与 feature 原名不符（`:486`、`:517-518`）；「31 场景」三处实为 29 场景 + 1 对账（`:1315`、`:1832` 与验收文件头注释）；端口契约「令牌余量以 `%.17g` 保存」与整数域实现不符（`:395`、`:1418`）；AC-2 验证标准首句未注明存量四处 `JWTService` 引用归 91-3（`:94`）；AC-4「其余拒绝出口不带 `X-RateLimit-*`」未写明指网关拒绝、应用自答的 4xx 属放行响应；File List 漏列后加的三个文件
- [x] [7-3-P2-13][Review][Patch] **验收「测试完成清单」元组漏三个后加文件** [tests/acceptance/test_acceptance_api_gateway.py:1449-1484] — `test_integration_linux_installer_images.py`、`test_acceptance_document_parse_extended.py`、`tests/isolation.py` 不在清单内，清单场景对其不设防
- [x] [7-3-P3-14][Review][Patch] **测试判别力补强（三处）** — 500 兜底出口缺「不带 `X-RateLimit-*`」显式断言；刷新与登出带令牌时「不做认证判定」无判别性用例；`Bearer  x` 等边界缺网关提取与 `OAuth2PasswordBearer` 的差分断言
- [x] [7-3-P3-15][Review][Patch] **适配阶段被拒时拒绝日志的 `client=` 未转义** [src/interfaces/api/middleware/api_gateway.py:85-86] — 网关请求尚未构建即被拒时取对端原串，非 IP 对端不经控制字符转义
- [x] [7-3-P3-16][Review][Patch] **安装包 `.env.example` 未列网关可调键** [delivery/sisys-linux-installer/linux/.env.example] — compose 以 `${VAR:-缺省}` 暴露的 `GATEWAY_DOCS_ENABLED` 与四个配额调节键可调不可发现
- [x] [7-3-P3-17][Review][Patch] **安装脚本与验证脚本的四处精度问题** [delivery/sisys-linux-installer/linux/install.sh:6,244；tests/verify_install.sh:38,181] — 头部用法写 `curl … | bash`（`set -u` 下 `${BASH_SOURCE[0]}` 未绑定，必败）；预检报告仍用 `ss | grep -q` 管道写法（`pipefail` 下早退误判）；验证脚本以「宿主 8080 有监听」判端口暴露被破坏（宿主其他服务的误报）；`.env` 为 `root:600` 时非 root 运行验证脚本读不到、静默取缺省端口
- [x] [7-3-P3-18][Review][Patch] **陈旧 docstring** [tests/unit/infrastructure/config/test_k8s_config.py:58] — 仍写 `/metrics`

#### 已推迟 Defer

- [x] [7-3-DF12][Review][Defer] **`root_path` 部署形态下网关路径口径与应用路由器不同源** [src/interfaces/api/middleware/api_gateway.py:268,273,381] — deferred，现网交付面均不使用 `--root-path`（入口脚本未带该参数）；偏差方向安全（全部落缺省规则需认证，登录不可用即被发现）；归宿：首次以 `--root-path` 部署时在适配层按 `root_path` 剥离前缀
- [x] [7-3-DF13][Review][Defer] **`AuthConfig` 取值解析宽松与 `validate()` 缺项** [src/infrastructure/config/auth.py:79-90,93-116] — deferred，`int()` 失败抛裸 `ValueError`、布尔取值 `"true "`/`"on"` 静默为假、刷新天数与会话超时未校验——与 `auto_execute.py`、`minio.py`、`metrics.py` 同为全仓配置模块的既有惯例，DC-11 把校验集限定为 `validate()` 既有项；归宿：配置治理专项（统一严格解析并补校验项）
- [x] [7-3-DF14][Review][Defer] **安装脚本存量（四项）** [delivery/sisys-linux-installer/linux/install.sh:14-17,162-165,25,859] — deferred，非 root 的 sudoer 过预检后即在首条写入处退出；RHEL `VERSION_ID` 为 `9.x` 被版本矩阵拒绝；自定义 `SISYS_DATA_PATH` 未被 `mkdir` 采纳；无 `at` 时凭据删除的后台分支占住 stdout。均非本 Story 改动面且不阻塞 AC-12（实机验收在 Ubuntu 完成）；归宿：安装包治理专项
- [x] [7-3-DF15][Review][Defer] **基础设施镜像硬编码内网 Harbor** [delivery/sisys-linux-installer/linux/docker-compose.yml:109,133；install.sh:700-701] — deferred，Qdrant 与 MinIO 镜像名不含 `SISYS_REGISTRY`，客户站点解析不到 `harbor.sisys.local` 时拉取失败且只告警不退出（MinIO 改引 Harbor 系用户裁定，站点可达性未在其内）；归宿：安装包治理专项
- [x] [7-3-DF16][Review][Defer] **503 错误体含存储连接错误原文** [src/infrastructure/security/api_security_service_impl.py:200-204；src/domain/exceptions/base_exceptions.py:96-104] — deferred，`cause.message`（内网主机名与端口）随统一错误体返回给未认证调用方——统一异常体系「`to_dict()` 输出 cause 链供 SRE 看根因」的既有口径，非本 Story 引入；但网关的 503 是新的未认证出口，触发条件带时限：**异常设计治理立项时，或本部署形态首次对非内网客户端开放之前**，二者先到者处理（对外响应的 cause 脱敏）
- [x] [7-3-DF17][Review][Defer] **`verify_token` 对声明形态缺陷抛 `EntityValidationError`、`get_expires_at` 抛裸异常** [src/infrastructure/security/jwt_service.py:183,253] — deferred，只能用本仓密钥签出的畸形令牌触发，经网关与路由级均被包装为 401；归宿：Story 91-3 的 `jwt_service.py` 回归面
- [x] [7-3-DF18][Review][Defer] **时钟回拨超过一个令牌间隔时 `retry_after` 变大** [src/infrastructure/security/token_bucket_rate_limiter.py:63-67] — deferred，单机回拨下该值与实现自身的令牌到位时刻一致（钳制反而让客户端提前重试）；多主机部署的时钟偏差量级为秒级；归宿：记录不改，多主机部署立项时复核
- [x] [7-3-DF19][Review][Defer] **应用容器无持久卷** [delivery/sisys-linux-installer/linux/docker-compose.yml:318-319] — deferred，L0 文件存储缺省落容器层 `/home/sisys/.sisys/memory`，容器重建即丢；存量交付形态缺口；归宿：交付加固 / 存储专项（增数据卷并设 `MEMORY_L0_PATH`）
- [x] [7-3-DF20][Review][Defer] **不可达或仅自定义输入可达的加固点（五项）** — deferred，路由表构造期校验漏网组合（非根前缀缺省规则、`exempt` 与 `AUTHENTICATED` 并存等，缺省表不触发）；`TokenBucketPolicy` 对布尔、`inf`、非数值的注入契约（经 `GatewayConfig` 不可达）；非 HTTP 作用域绕过网关（接口层零 websocket 路由，由架构测试守护）；后台任务可见已发布的认证结果（无读者）；`_reject` 内指标取用抛错会把原拒绝变成 500（指标端口启动期解析）。归宿：各自触发条件出现时处理
- [x] [7-3-DF21][Review][Defer] **注入拒绝日志不含命中位置** [src/domain/ports/injection_detector.py；src/interfaces/api/middleware/api_gateway.py:241-259] — deferred，检视目标是纯字符串元组，不携带来源（路径 / 查询串 / 哪个请求头）；WAF 日志惯例含命中位置，补齐须把端口入参改为带来源的结构并递增端口版本；归宿：`InjectionDetectorPort` 下次契约变更时一并处理（评审员乙建议，Round 1）
- [x] [7-3-DF22][Review][Defer] **macOS 安装包 `first-run.sh` 以子串匹配健康状态** [delivery/sisys-macos-installer/…/first-run.sh:273] — deferred，与 R1-F07 同型的 `grep -q` 子串匹配（`unhealthy` 被判健康）；该安装包不在本 Story 收口范围（OD-6）；归宿：安装包治理专项（评审员甲建议，Round 1）
- [x] [7-3-DF23][Review][Defer] **架构附录的租户上下文传播链仍写外置网关** [docs/architecture/arch-appendix.md:1133] — 落码期发现：§28.2.2 写「API Gateway (Kong/Traefik) 提取 JWT → 验证 → 注入 X-Tenant-ID」，该链路属未实现的多租户设计（租户注入 OD-3）；Round 1 只同步了 `architecture.md`；归宿：随 OD-3 的租户注入方案一并订正
- [x] [7-3-DF24][Review][Defer] **预检报告对 `.env` 既有端口仍提示「将自动避让」** [delivery/sisys-linux-installer/linux/install.sh — `show_check_report_and_confirm`] — 落码期发现：既有端口键自 Round 1 起不参与避让，报告措辞与之一致性欠佳（`7-3-DF6` 的部分键形态）；归宿：安装包治理专项（与 DF6 一并改措辞）
- [x] [7-3-DF25][Review][Defer] **架构文档目录树列有已不存在的 `src/infrastructure/config/settings.py`** [docs/architecture/architecture.md — §13.4] — 落码期发现：存量失实、非本 Story 引入（该目录现有 41 个配置模块）；Round 1 只在同目录下补列 `gateway.py`；归宿：文档治理专项
- [x] [7-3-DF26][Review][Defer] **验证脚本的两处组件探测仍是 `docker exec … | grep -q` 管道** [delivery/sisys-linux-installer/tests/verify_install.sh:129,139] — 落码期发现：与 P2-13 同型（`pipefail` 下 `grep -q` 提前退出可能让 `docker exec` 以 SIGPIPE 结束）；两处输出都只有一行、实际不触发；归宿：安装包治理专项

##### Round 1 修复方案（C2）

**编号规则：** `R1-F<序号>` 对应上方 Patch 条目 `7-3-P<优先级>-<序号>`；`R1-DF<序号>` 对应 Defer 条目。每项列：方案 → 对标依据 → 验证。本节为吸收两位评审员意见后的**修订稿**（评审意见与吸收情况见下方「Round 1 方案评审记录」）。

1. **R1-F01（P0）线性化两条二次回溯的正则。** 方案：①SQL 恒真式（`injection_detector_impl.py:20`）——两个操作数由 `[\w'"\s]+` / `[\w'"]+` 改为**有界的多词元形态** `[\w'"]+(?:\s{1,8}[\w'"]+){0,3}`：相邻量词只落在互斥的字符集上（词元不含空白、分隔符只含空白）、重复次数有界，每个匹配起点的回溯代价为常数；同时保住 `' or 'a' 'b'='ab'`（相邻字面量拼接的真恒真式）这类操作数含空白的检出面。②脚本标签（`:28`）——`<\s*/?\s*script\b` 的两个 `\s*` 经可选 `/?` 重叠，改为 `<(?:\s*/)?\s*script\b`。③线性锁的对抗语料改为「按特征逐条列对抗形态」，每条特征同时覆盖「单元重复」与「单起点长填充」（种子 + 填充字符）两种构造——评审实测 `<` + 空格填充在旧特征下 16 KiB 1077 ms，单元重复形态测不到。对标：OWASP ReDoS——相邻量词不得覆盖同一字符；Python `re` 无超时，对抗串计时锁是唯一护栏（检测器 docstring 写明「新增特征必补对抗形态」）。验证：主会话与评审探针——恒真式 `' or ` 重复 16 KiB 463 → 0.28 ms、`<` + 空格填充 1077 → 0.16 ms；线性锁新增形态转绿；恶意语料（含新增 `' or 'a' 'b'='ab'`）与良性语料全绿；变异——两条特征各改回原写法 → 对应线性锁必红。
2. **R1-F02（P1）可信判定与限源都用未折叠地址。** 方案：`resolve_client_ip` 返回**未折叠 /64 的客户端地址**（领域层新增 `normalize_client_address`，只做 IPv4 映射归一；拼键用的 `normalize_client_ip` 改为在它之上折叠 /64——映射归一只有一个实现，中间件的 `_normalize` 删除）；可信判定、指标端点限源、拒绝日志都用该地址；/64 折叠只在网关服务拼限流键时做（`evaluate` 本就调 `normalize_client_ip`，键口径不变）。这样指标白名单里窄于 /64 的 IPv6 条目（含缺省 `::1`）恢复可用——否则 IPv6 回环抓指标恒 403，与 P1-02 同根因。`gateway.py` 的 `_networks` 对 IPv4 映射网段（前缀 ≥ 96 且网络地址为映射地址）解析期即拒绝并提示改写为 IPv4 网段。对标：MDN `X-Forwarded-For`、Envoy `xff_trusted_cidrs`、nginx `set_real_ip_from`——信任判定基于收到的跳地址本身，前缀聚合只用于限流键。验证：新增单测——IPv6 回环对端带转发头取链上地址、不带转发头得 `::1`、`/128` IPv6 可信代理的两跳链取客户端、缺省白名单下 IPv6 回环来源访问指标端点放行（全量装配）、映射网段配置被拒；既有 `test_ipv4_mapped_peer_is_normalized_into_loopback_range` 不变，`test_ipv6_client_is_keyed_by_prefix_64` 的期望改为未折叠的规范地址（/64 键由服务层既有用例守护）；变异——返回前改回 /64 折叠 → 新增用例必红。
3. **R1-F03（P1）命中特征与证据进拒绝日志。** 方案：检测器保留 `match`，证据取**命中起点居中**的片段（起点取 `max(0, 命中起点 − 64)`，自该处截取至多 200 字符——必含命中起点）——目标前 200 字符在命中靠后时与命中无关；`InjectionDetectionResult` 增 `rule` 字段（特征级标识，如 `sql/time_based`、`xss/script_tag`——类内多条特征共用 `sql` 时分辨不了误报），`injection_type` 保持四类不变（端口契约不动）；`GatewayInjectionDetectedError` 增两个不进 `context` 的实例属性 `rule` 与 `evidence`，`to_dict()` 不输出（不进响应体）；证据经 `redact_url_sensitive_params` 脱敏（与 `to_dict()` 同一脱敏出口）；`format_rejection_log` 增可选的 `rule`/`evidence` 字段，证据加引号并转义控制字符、引号与反斜杠；`_reject` 从异常读取。命中位置（路径/查询串/哪个请求头）当前检视目标不携带，需扩端口契约——登记 DF21。对标：OWASP Logging Cheat Sheet——记录拒绝原因与关联 ID、不记录凭据；WAF 惯例（命中规则号与匹配片段只进日志）。验证：单测——拒绝日志含 `rule=sql/union_select` 与含命中片段的证据、响应体不含证据、`to_dict()` 无 `rule`/`evidence` 键、命中在第 300 字符处时证据含命中片段、证据中的 `api_key` 被脱敏；既有 `test_original_input_is_truncated_to_200_characters` 改写为「证据含命中片段且不超过 200 字符」；变异——服务不带证据抛出 → 日志断言必红。
4. **R1-F04（P1）回满即丢弃余量。** 方案：Lua 脚本在 `tokens = tokens + added` 之后补「`tokens >= capacity` 时 `last_us = now_us`」——桶满时不携带不足一个令牌的时间信用，实现与教科书模型（小数令牌 + 基准推进到当前）在全部输入上等价。对标：令牌桶的连续补充形态（Stripe《Scaling your API with rate limiters》、GCRA）——满桶无小数信用。验证：新增单测——放空后静置**非整数倍**间隔的时长（200 秒，间隔 60 秒）再取，`retry_after` 与 `reset_at` 以静置结束时刻为基准；回满 45 秒后不得多放一枚；**差分回归用例**（固定种子的随机序列约 6000 步，对照测试内的有理数参考模型，放行、余量、`retry_after`、`reset_at` 四项逐相等，失败信息带种子、序列号与时间戳）；既有 19 例不变；变异——删除新增两行 → 差分用例必红。
5. **R1-F05（P1）收紧时间基特征。** 方案：`\b(?:sleep|benchmark|pg_sleep)\s*\(` 改为 `\b(?:pg_)?sleep\(\s*['"]?\d+(?:\.\d+)?['"]?\s*\)|\bbenchmark\(\s*\d+\s*,`——`sleep` 须以单个数值（可带引号、可带小数）为完整实参，`benchmark` 须是「数值 + 逗号」的双参形态；`benchmark(2026)`、`benchmark(5 家企业)`、`sleep(8 小时)` 不再命中。接受的漏报面（由命中转放行，写入 AC-5）：`SLEEP (5)`、`pg_sleep (10)`、`SLEEP(@x)`、`SLEEP(1e3)`、`SLEEP(0x05)`；残余误拦仅 `benchmark(3, 5 家企业)` 一类。对标：OWASP——拦截模式以零误报为先，特征须贴攻击工具的真实形态（`SLEEP(5)`、`pg_sleep(10.5)`、`BENCHMARK(1000000, …)`）。验证：恶意语料补时间基五样本必检出；良性语料补 `对标分析 benchmark (2026)`、`benchmark(2026)`、`benchmark(5 家企业)`、`sleep (rem) phase`、`sleep(8 小时)`；AC-5 验证标准的特征集写实（SQL 类五条特征逐条列出，含规格未列而实现已有的堆叠语句与时间基两类）。
6. **R1-F06（P1）同趟已分配端口并入占用集。** 方案：`detect_and_resolve_ports` 以顶层初始化的全局变量累计本趟已分配（含未避让的原始）端口，判定时与 `ss` 快照并集；写 `.env` 前另加后置校验「八个端口两两不同」（兜住手改 `.env` 后重跑）。对标：分配即预留（临时端口分配的通行做法）。验证：新增行为用例——9000 被占时 API 让到 9001，Console 须让到 9002；端口键齐全但两键同值的 `.env` 被后置校验拒绝；既有五例不变；变异——去掉并集 → 新用例必红。
7. **R1-F07（P1）健康判定精确匹配并以全量核对收口。** 方案：新增 `container_health`（`docker inspect` 失败时输出空串、返回 0——空串即「未健康」），三处判定改为等于 `healthy`；`wait_app_healthy` 超时与新增的 `verify_long_running_healthy`（八个长驻容器状态全部恰为 `healthy`）**一律直接 `error_exit`** 并打印未健康容器（应用或基础设施容器各自）的日志末 50 行——不依赖 `set -e` 与返回码（`&&` 链里失败会被吞）；`check_idempotency` 的容器名匹配改精确匹配。验证脚本八处改精确匹配、去掉应用与 Traefik 的「在运行即通过」兜底。对标：Docker Compose `up --wait` 的语义（未健康即非零退出）——保留显式核对而不用 `--wait`：一次性迁移容器下 `--wait` 的退出码与挂起行为跨版本多变（docker/compose #10596、#12134、#14521），显式核对能给出可读诊断。验证：替身增按容器名注入 `unhealthy`；新增用例——应用 `unhealthy` 非零退出、Traefik 未健康在全量核对处非零退出；文本守护——`install.sh` 与验证脚本不再出现 `grep -q "healthy"`；既有四例不变。
8. **R1-F08（P1）恢复「生成失败即中止」。** 方案：凭据生成收口为 `ensure_secret 键 字节数 文件`——键缺失或为空才生成；生成走**赋值形式**（不得写成 `local secret=$(…)`——`local` 命令的退出码恒为 0，有部分输出的失败会被放过）并显式 `|| error_exit`、空值再 `error_exit`（实参位置的命令替换失败不触发 `set -e`，命令替换子 shell 也不继承 `errexit`——只做预检堵不住「`openssl` 在位但失败或输出为空」）；六个凭据键改经它写入。另设 `check_required_commands`（`command -v`，含 `openssl` 与 `ss`——`ss` 缺失时端口检测会把全部端口判为空闲），由 `check_resources` 调用。验证：新增用例——语句内把 `openssl` 覆盖为 `return 1`、`echo ""` 与 `echo ab; return 1`（有部分输出的失败）三种替身后 `setup_env_file` 非零退出且 `.env` 不含该凭据键或其值非空；`check_required_commands` 对缺失命令非零退出；文本守护——六个凭据键不再以实参位置 `$(openssl …)` 传值。
9. **R1-F09（P1，文档）架构文档同步。** 方案：架构图节点改为「API 网关（进程内中间件）」并另列边缘反代为可选；选型表该行改为「进程内网关中间件（Starlette）+ Traefik（传输层入口，可选）」；ADR-010 配置表的可信代理与指标白名单两行、职责表「安全控制」行（三个安全头与 CSP 强制覆写、`Cache-Control` 仅未自带时补）、「客户端地址按可信代理链解析」一句（地址本身判定、/64 只入限流键）同步；项目树补网关新增文件；职责表去重。
10. **R1-F10（P2）安全头强制覆写。** 方案：三个安全头与 CSP 由 `setdefault` 改为直接赋值，**CSP 保留 `path not in _DOCS_PATHS` 的豁免**（文档三路径不盖掉页面自带的 CSP）；`Cache-Control` 维持「未自带时补」；HSTS 开关开启时直接赋值。验证：新增用例——下游自设较弱取值被覆写；变异——改回 `setdefault` → 必红。
11. **R1-F11（P2）按命中前缀比较优先级。** 方案：`resolve` 以实际命中的前缀长度比较——`RouteRule.matched_prefix_length(path)` **取代** `longest_prefix_length()`（全仓仅 `resolve` 使用，不留死代码）。验证：新增多前缀规则用例；变异——改回按规则自身最长前缀 → 必红。
12. **R1-F12（P2）故事文本七处订正**（见 Patch 条目）；AC-6 的解析规则（`:162`）、缺省与回退（`:164`）、验证标准（`:170`）按 R1-F02 / R1-F10 的口径改写；AC-4 数值定义补「桶回满时不携带不足一个令牌的时间信用」；AC-5 补「注入检出的命中特征与证据片段进拒绝日志」的验证条；AC-12 验证标准补「安装与验证脚本以八个长驻容器恰为 `healthy` 为成功判据」；AC 一致性校验表「路由策略」行（`:302`）与 Task 2 循环表补多前缀优先级口径。
13. **R1-F13（P2）验收完成清单元组补三文件。**
14. **R1-F14（P3）三条判别性用例。**
15. **R1-F15（P3）拒绝日志的 `client_ip` 统一转义。** 方案：`format_rejection_log` 内对 `client_ip` 一律 `_escape`（对规范 IP 是空操作）——不必只改适配阶段的回退分支。
16. **R1-F16（P3）安装包 `.env.example` 补五个网关可调键**（`GATEWAY_DOCS_ENABLED` 与四个配额键，取 compose 缺省值）；`GATEWAY_TRUSTED_PROXIES` 由 compose 钉为 `${SISYS_TRAEFIK_IP}/32`、应用服务不读 `.env`——不列为键，只在 `SISYS_TRAEFIK_IP` 的注释里说明派生关系；补一致性用例（compose 里带缺省的 `GATEWAY_*` 变量 ⊆ `.env.example` 键）。
17. **R1-F17（P3）脚本精度四处**：用法注释改 `sudo bash install.sh`；预检报告改缓存判定并加文本守护；验证脚本的 8080 断言改 `docker port sisys-app` 无输出且退出码为 0，**同改** `TestVerifyScript.test_direct_app_port_must_be_unreachable` 的字面量断言；`.env` 存在但不可读时提示以 sudo 运行并直接非零退出。
18. **R1-F18（P3）docstring 订正。**

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 本故事 AC-4（`:125`）、AC-5（`:146`、`:149`、`:174`）、AC-6（`:162`、`:164`、`:165`、`:170`）、AC-12 验证标准、AC 一致性校验表（`:302`）、端口契约（`:395`、`:402`）与端口及值对象的注释（`injection_detector.py` 的 Returns、`injection_detector_impl.py` 的 `inspect` Returns、`api_security_result.py` 的字段注释含新增 `rule`）、异常契约（`:419`、`:436`）、Task 2 / 4 / 5 / 6 / 7 / 10 各循环表补「审查修订」行、File List；`docs/architecture/architecture.md`（`:237`、`:1712`、ADR-010 配置表两行、职责表「安全控制」行、可信代理解析一句、项目树）；代码注释（限流器 `:5-7`、`api_gateway.py:9-10/131-133`、`gateway_request.py` 两个归一函数、`gateway.py:6-11`、检测器 `:3-4`、两个测试模块头、异常类 `Attributes:` 段）；`_bmad-output/implementation-artifacts/deferred-work.md`（DF12~DF22）。

##### Round 1 方案评审记录（C3）

**首评（两位评审员，均「合格·附最小修改清单」）：**

- 评审员甲（方案正确性与组合交互面）的阻断项与吸收：①R1-F01「检出不变」不成立——操作数含空白的 `' or 'a' 'b'='ab'` 由命中变漏报 → 操作数改有界多词元形态（已吸收）；②R1-F02 同根因位点——最终地址折叠 /64 后再判指标限源，IPv6 回环抓指标仍 403 → 改为返回未折叠地址、/64 只在拼键时做（已吸收；评审员乙亦提出同一形态）；③R1-F05 收窄不彻底——`benchmark(2026)`、`sleep(8 小时)` 仍命中 → 改为完整实参形态（已吸收）；④R1-F07 依赖 `set -e` 与返回码的写法在 `&&` 链里失效 → 两处一律 `error_exit`，`container_health` 失败时返回 0 并输出空串（已吸收）；⑤R1-F16 的 `GATEWAY_TRUSTED_PROXIES` 是死键 → 只补五键（已吸收）；⑥R1-F17 改 `docker port` 会让既有字面量断言变红 → 同改该用例，`.env` 不可读直接非零退出（已吸收）；⑦R1-F10 须写明保留文档三路径的 CSP 豁免（已吸收）；⑧R1-F11 不留死代码（已吸收）；⑨同步清单补九处（已并入清单）。不阻断建议：`client_ip` 统一转义、证据走 `redact_url_sensitive_params`、差分用例的静置时长取非整数倍间隔、全局变量顶层初始化、`command -v`、macOS `first-run.sh:273` 同类子串匹配登记（均已吸收；末项登记为 DF22）。
- 评审员乙（业界对标与可验证性）的阻断项与吸收：①R1-F01 漏了同一检测器的第二条二次回溯——脚本标签特征对「`<` + 空格填充」16 KiB 1072 ms，线性锁的单元重复形态测不到 → 特征改写、线性锁补「单起点长填充」构造（已吸收，主会话复核：1077 → 0.16 ms）；②R1-F08 只堵症状——`openssl` 在位但失败或输出为空仍写空凭据 → `ensure_secret` 走赋值形式并显式中止，验证改行为断言（已吸收）；③R1-F03 的证据是目标前缀、命中靠后时与命中无关，`rule` 只到类别粒度 → 证据取命中为中心的片段、`rule` 细化到特征（已吸收；命中位置需扩端口契约，登记 DF21）；④同步清单补限流器 docstring、AC-12 成功判据、AC-6 与 ADR 的安全头口径（已吸收）。不阻断建议：差分用例规模降到约一万步以内并带失败上下文、八端口两两不同的后置校验、`wait_app_healthy` 超时打印应用日志、`check_idempotency` 精确匹配、预检独立成函数并含 `ss`、`.env.example` 一致性用例泛化、`docker port` 断言带退出码、DF16 加时限触发（均已吸收）。
- **未采纳并说明理由：** 评审员甲建议 R1-F04 的差分规模保持——评审员乙建议压缩；取约 6000 步（兼顾覆盖面与约 2.5 秒的耗时）。

**复评（评审员甲，带首评上下文）：** 「合格·附最小修改清单」——13 条阻断项中 12 条已闭合；实测三条候选正则对 43 类对抗串的 4 KiB→16 KiB 耗时比最大 4.09、16 KiB ≤ 0.95 ms（旧特征对照 477 ms 与 1140 ms），必测恶意样本全部检出、良性全部放行；bash 探针确认 `ensure_secret` 在 `&&` 链中失败与空输出均退出 1，而 `local secret=$(…)` 形态遇「有部分输出的失败」退出 0；进程内复刻方案后既有单测仅两处按方案所列变红（`test_ipv6_client_is_keyed_by_prefix_64` 的期望、证据截断用例）。未闭合的一条：R1-F03 的证据口径变更会让既有`test_original_input_is_truncated_to_200_characters` 变红，且三处注释未入同步清单 → 已补入方案的验证条与同步清单。不阻断建议五条均已吸收：`normalize_client_ip` 以 `normalize_client_address` 为基础并删除中间件 `_normalize`、证据窗口定义为首起点居中、AC-5 写明接受的漏报面、未健康的基础设施容器也打印其日志、`ensure_secret` 禁用 `local` 形态并补第三替身。

**二次确认（评审员甲）：** 「**优秀**」——阻断项全部闭合，修订稿全文核对未再发现落码即红位点、组合面互拆或同步缺位。一处不阻断的表述精度：证据窗口在目标末尾不足 200 字符时短于 200——落码口径为「不超过 200 字符且必含命中起点」。门禁通过，Round 1 据此落码。

##### Round 1 落码记录

**与评审稿的差异（五处，均以新用例锁定；未经 C3 复评，如实登记）：**

1. **R1-F07 的函数形态**——评审稿为 `wait_app_healthy` 加 `verify_long_running_healthy`；落码合并为 `container_health` / `services_not_healthy` / `wait_services_healthy`（八个长驻容器统一轮询，上限 300 秒）/ `verify_services_healthy`（收尾逐一精确核对并中止）。不以 `unhealthy` 提前中止：Docker 在标记 `unhealthy` 之后仍继续探测、后续探测成功即翻回 `healthy`（Neo4j 首启下载 APOC 插件时会先连续失败再成功），提前中止会把能自愈的启动判死；代价是确实起不来的安装要等到上限才报错。
2. **R1-F06 的既有端口口径**——落码中发现：`.env` 里已有的端口键原先也走避让，日志打印「已自动改用」而 `.env` 并未被改写（只补缺失键），既有取值与前面组件的缺省值相同时两键同值却返回成功（PostgreSQL 手工写成 6379、Redis 取缺省 6379）。收口为与「既有取值原样保留」一致的三条口径：`.env` 既有端口先登记为本趟占用；既有键不走避让；写入前核对八个端口两两不同（此刻八个局部变量就是最终写入值）。
3. **R1-F04 的参考模型**——初版参考模型在时钟回拨时按「流逝时间取 0」计算 `retry_after`，与实现（以下一个令牌相对已存时间基准的时刻计）不一致；实现是对的（既有回拨用例 `test_rollback_neither_refills_nor_moves_timestamp_backwards` 断言回拨 30 秒后 `retry_after` 为 90），订正的是参考模型。另：参考模型的输入取限流器实际读到的整数微秒时刻（时钟经 `timestamp()` 浮点路径读回，与设定值至多差 1 微秒——恰好落在 1 秒边界时 `retry_after` 会差 1）。
4. **R1-F17 的 `docker port` 语义**——本机 Docker 29.3.0 以一次性容器实证：未发布端口的运行中容器退出码 0 且无输出，有发布则有输出，容器不存在退出码 1（探针容器已清理）。
5. **R1-F01 线性锁语料的空转形态**——落码后的余量复核发现：33 种形态里 10 种「单元重复」的单元自身即命中（`<script`、`union select `、`sleep(5)` 等），检测器立即返回，量到的是排在前面特征的扫描、不是本特征——评审员指出的「单元重复形态测不到」正是这个机理，「单起点长填充」才是有判别力的构造。把这 10 种单元改为差一个字符才命中的形态（`<script0`、`union select0 `、`sleep(5` 等，恒真式另补「四词元单元」让每个起点走满有界回溯），并在用例里断言「目标串不得命中」。另：一次并行回归中 `js-spaces` 的耗时比被瞬时机峰单侧抬高（两个尺寸先后采样，16 KiB 一段只有约 6 毫秒窗口），改为两个尺寸逐次交替采样；过订阅负载（12 + 6 个 worker 超 16 核）下连跑两遍通过。余量：33 种形态的耗时比 ≤ 4.0（上限 8）、16 KiB 最小耗时 ≤ 1.8 ms（上限 50）。

**测试面（用例数，HEAD → 落码后）：** `test_injection_detector.py` 45 → 98、`test_api_gateway_middleware.py` 105 → 131、`test_delivery_linux_installer.py` 101 → 128、`test_gateway_request.py` 26 → 41、`test_api_security_service.py` 74 → 80、`test_token_bucket_rate_limiter.py` 25 → 28、`test_gateway_config.py` 114 → 120、`test_gateway_route_policy.py` 106 → 108、`test_gateway_exceptions.py` 19 → 20。

**变异实证（23 项，逐个改坏 → 对应用例转红 → 还原后逐字节一致）：**

| 变异 | 转红的用例数 | 变异 | 转红的用例数 |
|------|-------------|------|-------------|
| 恒真式操作数改回含空白的无界形态 | 3（线性锁三种 `' or `/`' and ` 形态） | 拒绝日志不转义客户端地址 | 1 |
| 恒真式操作数收窄为单词元 | 1（拼接形态恒真式漏报） | 拒绝日志不带特征与证据 | 1 |
| 脚本标签的两个空白量词分属可选斜杠两侧 | 1（`<` + 空格填充的线性锁） | 安全头改回 `setdefault` | 1 |
| 时间基特征改回「函数名 + 左括号」 | 5（良性语料） | 前缀优先级改回按规则自身最长前缀 | 1 |
| 证据改回目标前 200 字符 | 2 | 去掉同趟占用并集 | 1 |
| 检测结果不带特征标识 | 9 | 去掉八端口两两不同核对 | 1 |
| 服务层抛出时不带特征与证据 | 2 | 健康判定改回子串匹配 | 9 |
| 服务层证据不脱敏 | 1 | `ensure_secret` 失败与空输出不中止 | 3 |
| 透传端点带令牌时做认证判定 | 3 | `ensure_secret` 用 `local` 赋值形态 | 1（有部分输出的失败） |
| 删除 Lua 回满对齐三行 | 3（差分与两条静置用例） | `.env` 既有端口仍走避让 | 1 |
| 地址归一也折叠 /64 | 6（值对象、中间件、服务三层） | 不预登记 `.env` 既有端口 | 1 |
| 配置接受 IPv4 映射网段 | 6 | | |

取证脚本对旧恒真式正则跑整个对抗语料时触发三次方回溯（`' or ` 加长空格填充），15 分钟未跑完被杀——改跑定向的三种线性锁形态取证（旧特征 16 KiB 约 0.46 秒/次）；该次被杀的批跑残留了一处未还原的变异（服务层证据脱敏），逐文件校验时发现并还原，此后脚本改为磁盘备份加自愈还原、分三批前台执行。

**回归：** `tests/unit` 13002 passed（线性锁语料加固后整体重跑，同数通过）；`tests/integration` + `tests/contracts` 2770 passed / 3 skipped（外部真实端点与真实 LLM 的环境门控用例）；`tests/acceptance` 第一遍 1366 passed / 1 failed——`test_acceptance_traceability_tree.py::test_performance_sampling` 的固定时延门禁在 `-n 6` 下超限（P95 408 ms > 300 ms，样本多为 20~30 ms、单个尖峰），该文件不依赖本轮任何改动模块、单独重跑 3 次全绿，属 `7-3-DF8` 已登记的同型抖动；第二遍 1367 passed / 0 failed。提交前预检（pre-commit 钩子同一入口）：`ruff check` 与 `ruff format --check` 全仓通过、`mypy` 对 22 个改动的 `.py` 文件无问题、Bandit 零报告、`lint-imports` 五契约全部 KEPT、`detect-secrets` 以基线核对通过（新增的一处测试假凭据按仓内约定加行内标注）。

##### Round 2 调研取证（C1，2026-12-07）

**视角执行情况：** 三路独立 Agent 并行——回归核查与传播完备性、架构测试盲区与硬约束自查、测试改动判别力——均完整回报；本轮起各路明令不分派子 Agent，未再触发限流。主会话对每条发现独立复核：行号原文逐条对照，关键结论以探针或变异复现。Round 1 被限流中断的两个子审计（架构测试盲区、修改的既有测试）在本轮补做完毕。

**Round 1 修复的回归核查结论（无回归）：** 八项契约变更的全仓消费方全部同步（`InjectionDetectionResult` 11 处构造全为关键字形态；`to_dict()` 不含 `rule`/`evidence`；`normalize_client_*` 调用点仅两处；`longest_prefix_length` 仅余历史记录；`wait_app_healthy` / `APP_HEALTH_TIMEOUT` / `grep -q "healthy"` 在 Linux 包零残留）；六项硬约束自查干净（domain 零外部依赖、interfaces 不依赖 infrastructure、异常红线、抑制注释、验收测试零替身、文件名无故事编号；集成测试有两处穿透式 `mock.patch` 间谍——Round 2 的验证员当时注明「为 wraps/直通间谍，未替换被测行为」，但本句把它写成了「零替身」，Round 5 终审订正，见 `7-3-DF34`）；网关相关单测 1034 例与安装包单测 128 例全绿；三处既有断言的有意改动（IPv6 期望形态、证据窗口、`docker port`）守护完整、无「迁就实现」。

**核实后的发现（按严重度）：**

1. **P1 适配边界的「不折叠 /64」无守护**——Round 1 的修复只在 `resolve_client_ip` 与两个归一函数上有断言；把 `build_gateway_request`（`api_gateway.py:298`）改成 `client_ip=normalize_client_ip(resolve_client_ip(...))`（在适配边界折叠），中间件 131 例全绿（主会话变异复现）。届时 IPv6 回环来源访问指标端点重新恒 403——与 Round 1 的 P1-02 同一后果，只是折叠点后移了一处。验收与集成测试没有 IPv6 场景。
2. **P2 HSTS 强制覆写无守护**——三个安全头与 CSP 改回 `setdefault` 有用例必红，仅 HSTS 改回则 131 例全绿（主会话变异复现）。
3. **P2 线性锁语料未绑定特征清单**——`FEATURES` 新增一条带回溯的特征而不补对抗形态，98 例照常全绿；语料键是自由命名，没有「每条特征两种构造各一」的约束。
4. **P2 架构测试模块清单漏两个模块**——`test_arch_api_gateway.py` 的 `_NEW_MODULES` 未列 `src/domain/ports/api_security_service.py` 与 `src/domain/value_objects/api_security_result.py`（均为本 Story 改动的模块），标准库依赖与 `JWTService` 守护不覆盖它们。
5. **P2 故事 AC-12 探针条主语失实**——`:265` 写「安装脚本与验证脚本改探经 Traefik 的健康端点」，`install.sh` 全文没有任何 HTTP 探测（只核对 Docker 健康状态），单测也只断言验证脚本；Round 1 改了该行后半句而留下失实的主语。
6. **P2 故事规范正文四处未随 Round 1 传播**——配置解析口径（`:343`）缺「IPv4 映射形态网段解析期拒绝」；Dev Notes「日志与隐私」（`:1436`）未列注入出口的 `rule`/`evidence` 字段；数据模型表 `InjectionDetectionResult` 行（`:297`）与项目结构注释（`:1562`）未列新增字段 `rule` 与证据口径。
7. **P2 恒真的文本守护正则（Round 1 自引入）**——`test_precheck_report_judges_ports_on_cached_ss_output` 的 `ss -tln[^|]*\|(?!)`：`(?!)` 是对空串的否定先行，恒失败，正则永不匹配——对旧写法 `ss -tln | grep -q` 也不命中，`not any(...)` 恒过（主会话探针复现）。同族：`test_secrets_are_generated_only_through_ensure_secret` 的后行断言 `(?<!=)"\$\(openssl ` 连 `local x="$(openssl` 这个 docstring 点名的反模式也放行，而 `local` 形态的检查只查 `ensure_secret` 函数体。
8. **P3 证据窗口对长命中的覆盖与「居中」措辞**——窗口自命中起点前 64 字符处起、长 200，命中起点并不居中；命中长于 136 字符时证据只含命中的开头（探针：操作数 200 字符的恒真式，证据看不到 `=` 另一侧）。「命中起点居中」的措辞出现在检测器模块头与 `inspect` 的 Returns、端口 docstring、值对象字段注释、测试模块头与用例 docstring、故事 `:143` 与两处 Task 行。
9. **P3 线性锁无快速失败**——先采完全部样本再断言；旧恒真式正则的三次方形态（`' or ` + 空格填充）单样本耗时 1 KiB 0.40 秒、4 KiB 21 秒、16 KiB 约 22 分钟（主会话阶梯实测），特征一旦回退，CI 以作业超时收场而不是断言失败。
10. **P3 差分用例的步长分布偏窄**——150 条序列里 55 条全程不拒绝（容量 100/400 的序列 40 步内放不完）；回拨拒绝步仅 252（主会话按同一随机过程统计）。
11. **P3 验证脚本只有文本守护**——`docker port` 断言与 `check_service` 的精确健康判定没有行为用例（安装脚本侧有 `TestLongRunningHealth` 对照）。
12. **P3 `.env` 不可读用例在 CI 恒跳过**——job 容器是 root，`[ -r ]` 恒真，用例以 `os.geteuid() == 0` 跳过（CI 同款容器实测 `1 skipped`）；`setpriv` 在位、`nobody` 为 65534。
13. **P3 注释与留痕的陈旧表述**——`_client_for_log` 的 docstring 仍写「与限流键同口径」（Round 1 后地址不折叠、限流键折叠 /64）；故事异常契约表 `:420` 的「`rule` 缺省回落为注入类别」读作异常自身的行为（异常缺省是空串，回落在网关服务）；实机留痕 `:270`、`:1260` 的「`APP_HEALTH_TIMEOUT=120` 无需调整」所指的变量已不存在。
14. **P3 `normalize_client_address` 以标准库 `ValueError` 为失败契约**（灰区）——函数自身不 `raise ValueError`，但领域层函数的 docstring 写「Raises: ValueError」与「异常是领域契约」的口径不齐；调用方已妥善处理。

#### Round 2 已修复 Patch

- [x] [7-3-R2-P1-01][Review][Patch] **适配边界的「不折叠 /64」无守护** [src/interfaces/api/middleware/api_gateway.py:298；tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py:345] — 请求级断言缺 IPv6 样本：在构造网关请求处折叠 /64 时 131 例全绿
- [x] [7-3-R2-P2-02][Review][Patch] **HSTS 强制覆写无守护** [src/interfaces/api/middleware/api_gateway.py:416] — 仅 HSTS 改回 `setdefault` 时无断言必红
- [x] [7-3-R2-P2-03][Review][Patch] **线性锁语料未绑定特征清单** [tests/unit/infrastructure/security/test_injection_detector.py:89] — 新增特征不补对抗形态时照常全绿
- [x] [7-3-R2-P2-04][Review][Patch] **架构测试模块清单漏两个模块** [tests/unit/architecture/test_arch_api_gateway.py:48-62] — `api_security_service.py`、`api_security_result.py` 不在标准库依赖与 `JWTService` 守护范围
- [x] [7-3-R2-P2-05][Review][Patch] **故事 AC-12 探针条主语失实** [stories/7-3-api-gateway-unified-entry.md:265]
- [x] [7-3-R2-P2-06][Review][Patch] **故事规范正文四处未随 Round 1 传播** [stories/7-3-api-gateway-unified-entry.md:297,343,1436,1562]
- [x] [7-3-R2-P2-07][Review][Patch] **恒真的文本守护正则** [tests/unit/infrastructure/config/test_delivery_linux_installer.py:885,875-879] — `(?!)` 恒失败；`local x="$(openssl` 反模式被后行断言放行
- [x] [7-3-R2-P3-08][Review][Patch] **证据窗口与「居中」措辞** [src/infrastructure/security/injection_detector_impl.py:13,88,97-104；src/domain/ports/injection_detector.py:27；src/domain/value_objects/api_security_result.py:40；tests/unit/infrastructure/security/test_injection_detector.py:5,203；stories/7-3-api-gateway-unified-entry.md:143] — 长命中只含开头；措辞不准
- [x] [7-3-R2-P3-09][Review][Patch] **线性锁无快速失败** [tests/unit/infrastructure/security/test_injection_detector.py:268-277]
- [x] [7-3-R2-P3-10][Review][Patch] **差分用例步长分布偏窄** [tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py:394-404]
- [x] [7-3-R2-P3-11][Review][Patch] **验证脚本只有文本守护** [tests/unit/infrastructure/config/test_delivery_linux_installer.py:1207-1240]
- [x] [7-3-R2-P3-12][Review][Patch] **`.env` 不可读用例在 CI 恒跳过** [tests/unit/infrastructure/config/test_delivery_linux_installer.py:1217]
- [x] [7-3-R2-P3-13][Review][Patch] **注释与留痕的陈旧表述** [src/interfaces/api/middleware/api_gateway.py:84；stories/7-3-api-gateway-unified-entry.md:270,420,1260]
- [x] [7-3-R2-P3-14][Review][Patch] **`normalize_client_address` 的失败契约** [src/domain/value_objects/gateway_request.py:16-32] — 以标准库 `ValueError` 为失败信号，与「异常是领域契约」及同层先例（`strategic_report.py:86-94`）不齐

#### Round 2 已推迟 Defer

- [x] [7-3-DF27][Review][Defer] **`reset_at` 畸形时 `_write_rate_headers` 以裸 `ValueError` 逃逸** [src/interfaces/api/middleware/api_gateway.py:91-102,396-397] — deferred，`reset_at` 只能由替换的限流器实现给出畸形值；随包实现的 `reset_at` 是 ISO 8601 UTC（`test_reset_at_is_iso8601_utc` 守护），畸形值属编程错误，逃逸为非统一的 500 是 fail-loud 的正确方向（静默丢头反而掩盖）；归宿：`RateLimiterPort` 下次契约变更时在契约测试补 `reset_at` 格式断言
- [x] [7-3-DF28][Review][Defer] **白标报告验收文件在并行回归后于品牌模板表留下 1 行** [tests/acceptance/test_acceptance_white_label_report.py:1038,1625-1633] — 落码期回归发现（非本 Story 交付面）：`-n 6` 整体回归后 `brand_templates` 表残留 1 行——同文件的空态断言按设计跳过，`test_consultant_view_brand_linkage` 在单独运行时因「最新行」取到残留行的字体预设而红（整体回归里被本用例之后插入的行盖过，绿）；该文件与网关改动零 import 交集。归宿：白标报告测试治理——残留行的创建者与其清理的并行次序

##### Round 2 修复方案（C2）

**编号规则：** `R2-F<序号>` 对应上方 Patch 条目 `7-3-R2-P<优先级>-<序号>`。每项列：方案 → 对标依据 → 验证。本节为吸收两位评审员意见后的**修订稿**（评审意见与吸收情况见下方「Round 2 方案评审记录」）。

1. **R2-F01（P1）适配边界加请求级断言。** 方案：`TestTrustedProxyViaRequests` 增三例，全部以 `ASGITransport(client=…)` 直设对端后断言传给 `evaluate` 的 `GatewayRequest.client_ip`——可信 IPv6 回环对端带转发头（`::1` + `X-Forwarded-For: 2001:DB8:1:2:ABCD::1`）得完整地址 `2001:db8:1:2:abcd::1`；IPv6 回环对端不带转发头得 `::1`；不可信 IPv6 对端带伪造转发头得对端完整地址（样本取不在 /64 边界上的 `2001:db8:1:2::9`，折叠后与原值可区分）。对标：MDN `X-Forwarded-For` 与 Envoy `xff_trusted_cidrs`——代理链解析的产物是完整的客户端地址，前缀聚合只是限流键的实现细节；守护理应落在「值离开解析函数、进入准入判定」的边界上，而不只在函数自身。验证：变异——`build_gateway_request` 处改回 `normalize_client_ip(resolve_client_ip(...))` → 三例必红。
2. **R2-F02（P2）HSTS 覆写用例。** 方案：`TestAllowedResponseHeaders` 增一例——`hsts_enabled=True`、下游自设 `Strict-Transport-Security: max-age=0`，断言响应头等于网关的 `_HSTS`。对标：OWASP Secure Headers Project——HSTS 由入口统一下发。验证：变异——仅 HSTS 改回 `setdefault` → 必红。
3. **R2-F03（P2）语料按特征键控并加覆盖断言。** 方案：`_ADVERSARIAL_CASES` 改为「特征标识 → {形态名: (种子, 填充)}」两层结构（另有 `"general"` 承载全引号、全空格、全百分号三种通用填充，不参与双形态校验），用例 id 为 `特征:形态`；路径穿越补一条单起点形态（`("..x", "a")`，不命中）；新增 `TestAdversarialCorpusCoverage`——语料的键集合恰为 `RegexInjectionDetector.FEATURES` 的特征标识集合加 `general`，且每条特征至少有一条「单元重复」（种子为空）与一条「单起点长填充」（种子非空）。对标：OWASP ReDoS——首选线性引擎或静态复杂度分析，Python `re` 两者皆无，对抗样本计时是可用手段；「清单 + 覆盖断言」防「加特征忘补样本」。静态守卫（解析正则树查嵌套量词）不采纳——须用私有模块 `re._parser`，跨版本易碎。验证：变异——向 `FEATURES` 追加一条嵌套量词特征而不补语料 → 覆盖用例必红。
4. **R2-F04（P2）架构测试清单补两个模块。** 方案：`_NEW_MODULES` 增 `src/domain/ports/api_security_service.py` 与 `src/domain/value_objects/api_security_result.py`（13 → 15，docstring 的计数同步）。验证：`tests/unit/architecture` 全绿；变异——在 `api_security_result.py` 顶部加 `import yaml` → 标准库依赖用例必红。
5. **R2-F05（P2）AC-12 探针条主语订正。** 方案：主语改「验证脚本」，并写明安装脚本不探 HTTP 端点、以八个长驻容器的 Docker 健康状态核对收口。
6. **R2-F06（P2）故事四处传播补齐。** 方案：配置解析口径补「IPv4 映射形态书写的网段解析期拒绝」；「日志与隐私」补注入出口的 `rule` 与 `evidence` 字段及客户端地址转义；数据模型表与项目结构注释补 `rule` 字段与证据口径——四处口径照抄已同步的端口契约与 AC-5/AC-6。
7. **R2-F07（P2）守护正则修复并加自检样本。** 方案：`(?!)` 改 `(?!\|)`（单条管道、非 `||`）；`ensure_secret` 守护改为全文断言——去掉注释行后 `$(openssl` 全文恰一处（带引号与不带引号的命令替换一并计入）、该行恰为 `secret="$(openssl rand -hex "$bytes")" || error_exit …`、该行不含 `local`。同文件带先行/后行断言的文本守护各加正反样本自检（旧写法必须被识别、合法写法必须放行）——守护正则自身也要被判别力检验。验证：探针——修复后的正则对 `ss -tln 2>/dev/null | grep -q` 命中、对 `|| true` 放行；变异——预检报告改回管道写法、把凭据生成改成 `local secret=$(openssl …)` 或无引号的实参位置替换 → 必红。
8. **R2-F08（P3）证据窗口以命中起点为锚、命中不超过 200 字符时完整入窗。** 方案：上文长度取 `min(64, max(0, 200 − 命中长度))`——命中不超过 136 字符时与现在相同（64 字符上文）；命中在 137~200 字符之间时上文让位、完整命中入窗；命中超过 200 字符时无上文、只含其开头。全部「居中」措辞改为「以命中起点为锚：自其前至多 64 字符处起、至多 200 字符，必含命中起点；命中不超过 200 字符时含完整命中」。对标：WAF 审计日志的匹配片段以完整匹配为目标、受长度上限约束（截断片段）。验证：新增两例（命中 187 字符 → 证据以上文 13 字符起、以完整命中收尾；命中 300 字符 → 证据以命中起点起）——样本在命中之后接非单词分隔符（如 `&`），免得贪婪的操作数把后缀吞进命中；既有 `TestEvidenceWindow` 全绿。
9. **R2-F09（P3）线性锁快速失败。** 方案：删去采样循环之前那次 16 KiB 预探（它自己就会在回退时卡住约 22 分钟）；采样尺寸由两个增为三个（1 KiB、4 KiB、16 KiB），每轮由小到大交替采样，**每个样本**停表后同时断言「未命中」与「耗时 < 1 秒」（线性实现的 16 KiB 样本重载下不超过 2.4 毫秒，余量 400 倍；旧特征的三次方形态在 4 KiB 样本 21 秒后即中止）。汇总断言仍为 16 KiB 最小耗时 < 50 毫秒、16 KiB 与 4 KiB 的最小耗时之比 < 8。不引入 `pytest.mark.timeout`——信号只能在字节码之间被处理，打断不了单次 C 级正则调用。
10. **R2-F10（P3）差分用例步长分布。** 方案：容量集合由 `[1, 2, 3, 5, 10, 100, 400]` 改为 `[1, 2, 3, 5, 10, 20]`（大容量 40 步内放不空；百级容量的封顶路径由 `TestCapacityCap` 与 `test_refill_follows_rate_and_is_capped_at_capacity` 守护）；步长池改为「间隔附近的小步长 ×2 + 远步长（7 个间隔、`容量 × 间隔 + 间隔 // 3`——保证回满时带余量）+ 两档回拨（间隔的三分之一、两个间隔）」；序列数与步数不变（150 × 40 = 6000 次 `acquire`，成本与现在相同）。验证：带缺陷模型的模拟（对照精确有理数参考，另跑一份缺「回满对齐」的实现）——拒绝步 1737 → 2637、回拨拒绝步 252 → 599、回满带余量步 218 → 446、零拒绝序列 55 → 11、缺陷可检出序列 132 → 142（首版「起手放空」方案会降到 81~125，已弃）；评审员在真实 Lua + fakeredis 上按字面步长池复跑 150 × 40 步零失配（拒绝 2700、回拨拒绝 615、零拒绝 11/150、缺陷可检出 142/150，原池 129）；变异 M10 仍必红。
11. **R2-F11（P3）验证脚本行为用例。** 方案：新增 `TestVerifyScriptBehaviour`——把验证脚本拷进临时目录的 `tests/` 下、`.env` 放 `linux/`；工作目录取该 `tests/` 目录，替身文件也写在该目录，以 `bash -c 'source ./stubs.sh; source ./verify_install.sh' <脚本副本的绝对路径>` 运行（显式给出 `$0`——脚本以 `dirname "$0"` 定位 `.env`，不传时 `$0` 是 `bash`、解析到当前目录的上一级）；替身增 `docker port`（按 `STUB_DOCKER_PORT` 输出，`STUB_DOCKER_PORT_RC` 非零模拟容器不存在）与 `docker exec`（Redis 回 `PONG`、PostgreSQL 回 `accepting connections`）两个分支与 `curl` 替身，全部以 `${VAR:-}` 取环境变量（验证脚本开了 `set -u`）；Neo4j 端口探测由用例在进程内起一个本地监听器承接（`socket.create_server` 绑 `127.0.0.1`——bash 的 `/dev/tcp` 不做地址族回退，脚本写的 `localhost` 在本机先解析到 IPv4；端口写入 `.env`）。六例：全部健康 → 退出码 0 且打印「所有检查通过」；应用 `unhealthy` → 退出码 1 且输出含状态；应用发布了宿主端口 → 退出码 1 且输出「端口暴露边界被破坏」；应用容器不存在（`docker port` 非零退出）→ 退出码 1；迁移退出码非 0 → 退出码 1 且输出退出码；Traefik 未运行 → 退出码 1 且输出「容器未运行」。对标：与安装脚本侧 `TestLongRunningHealth` 同一形态——行为用例跑真实 bash，文本守护只锁写法。
12. **R2-F12（P3）`.env` 不可读用例在 root 下真实执行。** 方案：非 root 直接跑；root 下以 `subprocess.run(…, user=65534, group=65534, extra_groups=[])` 降权到 `nobody` 运行（Python 3.9+ 原生参数，不依赖外部命令）；脚本副本放进用例自建的临时根（`tempfile.mkdtemp` 缺省 0700，显式 `chmod 0755` 根目录与子目录、`0644` 脚本），`.env` 以 root 属主 000；工作目录取该临时根；用例自建自清。验证：本机非 root 通过；CI 同款容器（root）内通过而非跳过。
13. **R2-F13（P3）注释与留痕订正。** 方案：`_client_for_log` 的 docstring 改「未折叠的规范地址；限流键的 /64 折叠由网关服务在拼键时另做」；故事异常契约表的 `rule` 回落改写为「检测器未给出特征标识时由网关服务回落为注入类别（异常自身缺省为空串）」；两处实机留痕加括注「该变量自代码审查 Round 1 起由 300 秒统一上限 `HEALTH_WAIT_TIMEOUT` 取代」。
14. **R2-F14（P3）`normalize_client_address` 的失败契约改为领域异常。** 方案：解析失败时随先例写 `raise EntityValidationError(message=…, context={"entity": "GatewayRequest", "field": "client_ip"}) from error`（`from` 设的是 `__cause__`，与先例同形；不用只设 `.cause` 属性的 `cause=` 关键字）；`normalize_client_ip` 经它继承同一契约；`GatewayRequest.__post_init__` 改为调用它**只做校验、丢弃返回值**（值对象原样保留传入的 `client_ip`——既有的「`::ffff:192.0.2.128` 原样保留」断言不变；映射归一在可信代理解析处完成、/64 折叠在拼限流键时），删去重复的 try/except；中间件 `resolve_client_ip` 的两处 `except ValueError`（对端解析与链上各项解析）随之改为 `except EntityValidationError`，并补导入。理由：领域层函数的失败信号应走领域异常体系（「异常是领域契约」；先例：`src/domain/entities/strategic_report.py:86-94` 把 `uuid.UUID` 的解析失败包为 `EntityValidationError … from error`，注释写明「裸 `ValueError` 逃逸即违例」），与值对象构造期的同一校验同形——此项因此由「灰区」改判为口径对齐。验证：值对象测试对两个函数都断言领域异常与 `__cause__` 链（该文件既有的两处 `raises(ValueError)` 是全仓仅有的两处，随之改写，模块头与用例 docstring 的「标准库解析器抛 `ValueError`」口径同步）；中间件既有「不可解析项整链不可信」用例不变。

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 故事 AC-5（线性锁的尺寸、交替采样与快速失败；证据窗口措辞；对抗形态计数 33 → 34）、AC-12 探针条、端口契约的 `InjectionDetectorPort` 一句、数据模型表、配置解析口径、Dev Notes「日志与隐私」、异常契约表、项目结构注释、两处实机留痕、Task 1A/2A/5A/7B/7C/10.20 各行的证据与语料描述；检测器模块头与 `inspect` 的 Returns、端口 docstring、值对象字段注释、`gateway_request.py` 两个归一函数的 docstring、`_client_for_log` docstring；`test_gateway_request.py` 的模块头与「标准库解析器抛 `ValueError`」用例的名称和 docstring、注入检测测试模块头（语料结构与快速失败）、安装包测试模块头与 `_STUBS` 的注释（增 `port` / `exec` / `curl` 三个替身）；`deferred-work.md`（DF27）。

##### Round 2 方案评审记录（C3）

**首评（两位评审员，均「合格·附最小修改清单」）：**

- 评审员甲（方案正确性与组合交互面）的阻断项与吸收：①R2-F09 漏了采样循环之前那次 16 KiB 预探——它自己就会在回退时卡住约 22 分钟 → 删去预探，每个样本停表后同时断言未命中与耗时（已吸收）；②R2-F11 未处理 `$0`——脚本以 `dirname "$0"` 定位 `.env`，`bash -c 'source …'` 不传时 `$0` 是 `bash`、解析到当前目录的上一级 → 以 `bash -c '…' <脚本副本绝对路径>` 显式给出 `$0`，替身一律 `${VAR:-}`（已吸收）；③R2-F07 的带引号计数放行无引号的 `$(openssl …)` → 去注释后按 `$(openssl` 计数（已吸收）。不阻断建议：R2-F14 的捕获位在 `resolve_client_ip` 的两处而非 `_to_address`（已吸收）、两个归一函数都要测（已吸收）；R2-F12 的 `mkdtemp` 缺省 0700 须显式放权（已吸收）；R2-F03 的双形态校验排除 `"general"`、R2-F08 的长命中样本尾部接非单词分隔符（均已吸收）。
- 评审员乙（业界对标与可验证性）的阻断项与吸收：①R2-F09 同上（预探击穿快速失败），并实测线性 16 KiB 峰值 1.91 毫秒、1 秒阈值余量约 500 倍（已吸收）；②R2-F10 首版「起手放空」方案耗时反增、且「回满带余量」覆盖腰斩（`容量 × 间隔` 的远步长不带余量）→ 弃首版，改「小容量 + 近步加倍 + 远步带余量 + 两档回拨」，并以带缺陷模型的模拟重写全部指标（已吸收）；③R2-F07 同上（已吸收）；④R2-F14 捕获位点同甲，独立判断「建议做」并给出同层先例 → 由灰区改判为口径对齐（已吸收）。不阻断建议：R2-F03 的静态守卫（`re._parser`）不采纳——私有模块、跨版本易碎，理由入方案；R2-F08 的对标措辞由 `MATCHED_VAR` 改为「WAF 审计日志的截断片段」（已吸收）；R2-F12 改用 `subprocess.run` 的 `user` / `group` / `extra_groups` 原生参数（已吸收）；R2-F01 第三例取不在 /64 边界上的地址（已吸收）；R2-F11 补 `docker port` 非零退出例（已吸收）。
- **未采纳并说明理由：** 评审员乙建议的 `re._parser` 静态守卫——见上；「补满后仍余的盲区」类量化目标不设硬指标——差分用例的主指标定为「缺陷可检出序列数」，以模拟结果为证而不追平某一数字。

**复评（评审员甲，带首评上下文）：** 「合格·附最小修改清单」——阻断项为零：首评三条均已闭合（评审员实测：`bash -c 'source …' <绝对路径>` 下 `$0` 即该路径、`.env` 落在 `<tmp>/linux/.env`；`install.sh` 全文 `$(openssl` 仅一处；差分用例按字面步长池在真实 Lua + fakeredis 上 150 × 40 步零失配，缺陷可检出 142/150、原池 129）。四条不阻断建议均已吸收进修订稿：①R2-F14 写明 `__post_init__` 只校验、丢弃返回值（否则「`::ffff:192.0.2.128` 原样保留」的既有断言变红），`cause` 的保留随先例写 `raise … from error`（`from` 设 `__cause__`，`cause=` 关键字只设 `.cause`——两者不是同一属性），测试断言 `__cause__`；②R2-F11 的工作目录与替身文件都落在 `tests/` 目录，监听器绑 `127.0.0.1`（bash 的 `/dev/tcp` 不做地址族回退——仅 `::1` 监听时探测失败）；③R2-F10 的「间隔 ÷ 3」落码用 `//`；④同步清单点名 `test_gateway_request.py` 的模块头与用例名、安装包测试的模块头与 `_STUBS` 注释、AC-5 的形态计数 33 → 34。

**二次确认（评审员甲）：** 「**优秀**」——阻断项：无。四处修订均已准确落文、无新的自相矛盾；「全仓仅有的两处 `raises(ValueError)`」经评审员全仓 grep 核实成立（恰 2 处，均在 `test_gateway_request.py`）。一处措辞微瑕（不阻断）已订正：第 14 项的「归一发生在拼限流键时」改为「映射归一在可信代理解析处完成、/64 折叠在拼限流键时」。门禁通过，Round 2 据此落码。

##### Round 2 落码记录

**与评审稿的差异（一处）：** R2-F11 的监听器在 IPv4 之外同时绑 IPv6 回环（同一端口号）——bash 的 `/dev/tcp` 不做地址族回退，`localhost` 先解析到哪一族随环境而异，只绑一族在别的环境里会让「全部健康」一例假红；IPv6 不可用时退回只绑 IPv4。其余十三项按修订稿落码。

**测试面（用例数，Round 1 提交 → Round 2 落码后）：** `test_injection_detector.py` 98 → 103、`test_api_gateway_middleware.py` 131 → 135、`test_delivery_linux_installer.py` 128 → 139、`test_arch_api_gateway.py` 49 → 53；`test_gateway_request.py` 与 `test_token_bucket_rate_limiter.py` 用例数不变（前者改写一条、后者只调分布）。合计新增 24 例。

**变异实证（14 项，逐个改坏 → 对应用例转红 → 还原后逐字节一致）：**

| 变异 | 转红 | 变异 | 转红 |
|------|------|------|------|
| 适配边界折叠 /64（R2-F01） | 3 | 验证脚本健康判定改回子串匹配（R2-F11） | 1 |
| 仅 HSTS 改回 `setdefault`（R2-F02） | 1 | 验证脚本去掉 `.env` 不可读提示（R2-F12） | 1 |
| 新增特征不补语料（R2-F03） | 1 | 归一函数的失败契约改回标准库 `ValueError`（R2-F14） | 11（值对象与中间件两层） |
| 值对象模块引入 `yaml`（R2-F04） | 1 | 值对象构造期回写归一结果（R2-F14） | 1 |
| 预检报告改回 `ss` 接管道（R2-F07） | 1 | 恒真式特征回退成三次方形态（R2-F09） | 1，**21.8 秒内判失败**（4 KiB 样本 21 秒后中止——不设快速失败时 16 KiB 的单个样本约 22 分钟） |
| 凭据生成改回 `local` 赋值形态（R2-F07） | 1 | 删除 Lua 回满对齐三行（R2-F10） | 3 |
| 凭据生成改成无引号的命令替换（R2-F07） | 1 | 证据窗口改回固定 64 字符上文（R2-F08） | 2 |

**差分用例的覆盖（真实 Lua，fakeredis）：** 6000 次 `acquire`（1.32 秒），拒绝步 1737 → 2637、回拨拒绝步 252 → 599、零拒绝序列 55 → 11、缺「回满对齐」的缺陷可检出序列 132 → 142。

**CI 同款容器实跑：** `test_delivery_linux_installer.py` 在 CI 同款镜像（root + 特权 + `/tmp` 为 tmpfs）内 139 passed、零跳过——「`.env` 不可读」用例经降权真实执行，验证脚本行为用例在容器网络环境下成立。

**回归：** `tests/unit` 13026 passed；`tests/integration` + `tests/contracts` 第一遍 2769 passed / 1 failed / 3 skipped——`test_integration_checkpoint.py::test_scenario2_outbox_checkpoint_reached_row` 的「创建前全通道计数为 0」断言在 `-n 6` 下被别的用例留下的事件计数打破（并行残局；该文件与网关改动零 import 交集；单独重跑两次均 5 passed），第二遍 2770 passed / 3 skipped；`tests/acceptance` 第一遍 1366 passed / 1 failed——`test_acceptance_white_label_report.py::test_consultant_view_brand_linkage` 的 `font_status` 取到了品牌模板表里一行不是本用例建的「最新行」（零 import 交集），第二遍 1366 passed / 1 skipped，跳过的是同文件的空态断言（「品牌模板表存在 1 行背景残留——空态断言免疫跳过」，按设计跳过）。残留行属白标报告测试面，登记 `7-3-DF28`。提交前预检（pre-commit 钩子同一入口）：`ruff check` 与 `ruff format --check` 全仓通过、`mypy` 对 11 个改动的 `.py` 文件无问题、Bandit 零报告、`lint-imports` 五契约全部 KEPT、`detect-secrets` 以基线核对通过。

##### Round 3 调研取证（C1，2026-12-07）

**视角执行情况：** 两路独立 Agent 并行做深度推演（网关核心的边界与组合交互、交付面与跨修复交互），均完整回报；实验一律在 /tmp 副本或内存替身上进行，未改动仓库。主会话对每条 P1/P2 独立复现或对上代码位。推演不出的项如实标「未验证」。

**核实后的发现（按严重度）：**

1. **P1 注入证据的脱敏失效——密钥明文进拒绝日志**（Round 1 引入的日志出口的缺口）——共享脱敏正则（`src/domain/exceptions/base_exceptions.py:14`）锚定 `[?&]`，而查询串检视目标没有前导 `?`（`api_gateway.py` 的 `build_inspection_targets` 直接取 `query_string`），首个参数的密钥原样留在证据里；`access_token=`、`refresh_token=` 不在模式内；证据窗口左缘切在参数值中间时（`…SK-LEFTCUT999&b=…`）泄漏值的前段。主会话复现：`api_key=sk-LIVE-SECRET-777&q=<script>…` 与 `access_token=…&q=' or 1=1` 两种检视目标的证据经 `redact_url_sensitive_params` 后密钥原样保留。仅影响被拒请求的日志，不进响应。
2. **P2 幂等检查掩盖不健康、已停止或缺失的容器**（`install.sh` 的 `check_idempotency`）——应用容器在 `docker ps` 里即打印「所有组件已是最新状态，无需操作」并 `exit 0`；应用 `unhealthy`、其余七个容器全停、Neo4j `unhealthy` 三种情形探针均 `rc=0`，与 Round 1 确立的「未健康即失败」口径矛盾。评审补充：健康判定只看 `Health.Status`，而被 `docker stop` 掉的容器保留陈旧的 `healthy`（moby `SetStopped` 不清 Health）——安装流程的收尾核对有同一缺口。
3. **P3 验证脚本的迁移判断未核对容器已退出**（`verify_install.sh`）——只判 `ExitCode=0`；迁移容器仍在 `running` 时 Docker 的退出码就是 0，探针误报「迁移完成」（安装脚本侧同时核对了 `Status=exited`，验证脚本没有）。评审降级：应用依赖迁移成功完成，迁移还在跑时应用必不在运行清单，验证结论本就是失败，错的只是文案。
4. **P2 端口取值无数值校验**（`install.sh`）——`.env` 里的端口值是 `abc`、`8080abc`、`-1`、`70000`、`0` 时一路写进 `.env`、拖到 `compose up` 才失败；`0080` 与 `80`、`" 9001 "`（引号内空白）与 `9001` 被当成不同值——判重与同趟占用登记双双绕过。主会话复现：`MINIO_API_PORT=" 9001 "` 且 Console 缺失时两个键都拿到 9001、返回 0。
5. **P2 `env_file_set` 的 sed 替换未转义、`ensure_secret` 未验输出形态**（`install.sh`）——替换串里的 `&`（整个匹配）、`\`、分隔符 `|` 未转义：主会话复现 `SISYS_IMAGE_TAG=v1&2` 被写成 `v1SISYS_IMAGE_TAG=2`；`|` 与尾部 `\` 让 sed 直接报错。`ensure_secret` 只查非空，`openssl` 输出非十六进制或截断时照样写入。
6. **P2 验证脚本在 Docker 守护进程不可达时报成「容器未运行」**——`docker ps`/`docker port` 的 stderr 被吞，八次「容器未运行」加一次「端口暴露边界被破坏：容器不存在」，没有一处指明守护进程故障；Neo4j 端口探测写 `/dev/tcp/localhost/…`，`localhost` 先解析到 IPv6 回环的环境里对只绑 `127.0.0.1` 的宿主端口不做地址族回退（compose 把 Neo4j 绑在 `127.0.0.1`）。
7. **P3 拒绝日志的 `request_id` 未转义未截断**——取自请求头 `X-Request-ID`（外部可控、原样回显），含制表符时可在单行内伪造字段（`request_id=x code=FAKE method=POST stage=ok⇥client=9.9.9.9`），8 KiB 的值得到 8118 字符的日志行。
8. **P3 转发链在体量上限内仍可同步占用事件循环**——16 KiB 的请求头上限先于解析生效（10 万项进不来），但上限内约 4000 项实测 27.4 毫秒，发生在限流之前。
9. **P3 路由表构造期未校验 EXEMPT 层级与 `exempt` 一致**——`exempt=False` 配 `RateLimitTier.EXEMPT` / `BodyLimitTier.EXEMPT` 时，网关服务静默落到 IP 层与标准上限（缺省表不受影响：两条豁免规则都是 `exempt=True`）。
10. **P3 健康等待的计时与信号健壮性**——`sleep 5` 被信号打断时在 `set -e` 下直接退出（rc=138），跳过收尾核对；日志循环丢掉无尾换行的末行；注释写「Neo4j 最慢」而实际最慢的是 RabbitMQ（`start_period 30s + interval 30s × retries 5`）。

**已推演、无发现（择要）：** 令牌桶的数值边界（十年跨度一千样本 `%.17g` 往返零偏差；容量 10⁹~10¹² 的 `%d` 无损；六组定向序列含回拨与参考模型零偏差；TTL 溢出只在容量 ÷ 每分钟补充量 ≥ 1.67×10¹² 的不可达配置下出现）；可信代理的极端输入（带端口的映射地址、`unknown`、`0.0.0.0`、`::` 均按既有口径回退；`::ffff:` 网段的五种写法全被拒绝且文案明确）；证据转义叠加（截断先于转义，无半截转义序列，CR/LF/ESC/U+2028 全部转义）；响应头组合（同名多头被整体替换；`/api/v1`、`/api/v1/` 得 `no-store`，`/api/v1x`、`/api/v10` 不得；`/docs/`、`/docs%2F` 落缺省规则需认证）；端口回读（引号、空值、行尾空白与注释的预检；`"9001"` 与 `9001` 判重命中；避让区间被 `.env` 占满时中止且不写文件）；验证脚本的 `APP_PORT_RC=$?` 与多行 `docker port`；`.env.example` 与 compose 的五项网关缺省一致。

#### Round 3 已修复 Patch

- [x] [7-3-R3-P1-01][Review][Patch] **注入证据的脱敏失效** [src/domain/exceptions/base_exceptions.py:14；src/infrastructure/security/injection_detector_impl.py:97-104；src/infrastructure/security/api_security_service_impl.py:195] — 首个参数的密钥、`access_token` / `refresh_token` 原样进拒绝日志；窗口左切泄漏值的前段；参数名集合偏窄
- [x] [7-3-R3-P2-02][Review][Patch] **幂等检查掩盖不健康、已停止或缺失的容器** [delivery/sisys-linux-installer/linux/install.sh:975-1006,868-877] — 应用容器在运行清单里即报「所有组件已是最新状态」；健康判定只看 `Health.Status`，被 `docker stop` 掉的容器保留陈旧的 `healthy`
- [x] [7-3-R3-P2-04][Review][Patch] **端口取值无数值校验** [delivery/sisys-linux-installer/linux/install.sh:433-441,452-465,640-683]
- [x] [7-3-R3-P2-05][Review][Patch] **`.env` 写入的字面安全** [delivery/sisys-linux-installer/linux/install.sh:485-493,504-516] — sed 替换未转义（`v1&2` 被写成 `v1SISYS_IMAGE_TAG=2`）；含 `$` 的取值被 Compose 插值、含反斜杠的取值下次被自身预检拒绝
- [x] [7-3-R3-P2-06][Review][Patch] **验证脚本在 Docker 守护进程不可达时报成「容器未运行」；Neo4j 探测写 `localhost`** [delivery/sisys-linux-installer/tests/verify_install.sh:74-80,131,169]
- [x] [7-3-R3-P3-03][Review][Patch] **验证脚本的迁移判断未核对容器已退出** [delivery/sisys-linux-installer/tests/verify_install.sh:111-121] — 迁移容器仍在运行时退出码就是 0，文案误报「迁移完成」（结论不受影响：此时应用尚未启动）
- [x] [7-3-R3-P3-07][Review][Patch] **拒绝日志的 `request_id` 与路径可在单行内伪造字段** [src/interfaces/api/middleware/api_gateway.py:136-147,383] — 取自外部、未加引号；只转义控制字符挡不住含空格的伪造
- [x] [7-3-R3-P3-08][Review][Patch] **转发链在体量上限内仍可同步占用事件循环** [src/interfaces/api/middleware/api_gateway.py:199-216]
- [x] [7-3-R3-P3-09][Review][Patch] **路由表未校验 EXEMPT 层级与 `exempt` 一致** [src/domain/services/gateway_route_policy.py:185-200]
- [x] [7-3-R3-P3-10][Review][Patch] **健康等待的信号健壮性、日志循环末行与注释** [delivery/sisys-linux-installer/linux/install.sh:880-893,907-909]

#### Round 3 已推迟 Defer

- [x] [7-3-DF29][Review][Defer] **用户层限流存储失败时匿名层令牌已扣** [src/infrastructure/security/api_security_service_impl.py:112-116] — deferred，阶段顺序是规格契约（匿名层限流先于认证）；用户层 acquire 抛连接异常 → 503 时匿名层那一枚不退回。fail-closed 无放大（重试同样受匿名层约束），瞬断期间每次重试多扣一枚匿名令牌是既有取舍；归宿：记录不改，限流存储的多机部署立项时复核
- [x] [7-3-DF30][Review][Defer] **`X-Request-ID` 入口无格式校验** [src/interfaces/api/middleware/exception_context.py:18-22] — deferred，请求自带的追踪 ID 被原样回显到响应头与请求状态（最长受请求头上限约束）；CR/LF 由 ASGI 服务器解析层拒绝，剩余面是单行内膨胀与本轮 R3-F07 处理的日志侧；归宿：接口层加固专项（入口处校验为 UUID 或受限字符集、超长即换新）
- [x] [7-3-DF31][Review][Defer] **证据脱敏的残余面** [src/infrastructure/security/api_security_service_impl.py:195] — deferred，参数名被百分号编码（`%61pi_key=`，原始形态的检视目标先于解码形态命中、证据取原始串）、值里含 `&`（解码后 `api_key=sk&LIVE` 只脱到 `&`）、参数名带集合外的前缀（`user_api_key=`——名称谓词为 False，吸附与脱敏双双不触发；Round 5 终审实测）三种形态仍会泄漏；只有刻意构造的请求或自家接口恰好这么命名时才会出现，泄漏的是请求方自己的凭据、且只进被拒请求的日志；归宿：`InjectionDetectorPort` 携带命中位置与目标来源时（`7-3-DF21`）一并改为「按解码形态脱敏」，或名称集合改为后缀匹配
- [x] [7-3-DF32][Review][Defer] **`to_dict()` 的 message 与 cause.message 不做脱敏** [src/domain/exceptions/base_exceptions.py:91-104] — deferred，统一异常体系只在 `context` 的 URL 值上脱敏；消息文本由代码拼装、可能带入调用方输入（如不可解析的客户端地址原串），随错误体返回并进日志；归宿：异常设计治理专项（消息模板与自由文本通道的脱敏策略，与 `7-3-DF16` 同批）
- [x] [7-3-DF33][Review][Defer] **Traefik 与 uvicorn 的访问日志记录整条请求行** [delivery/sisys-linux-installer/linux/configs/traefik/traefik.yml:37] — deferred，访问日志的请求行含查询串，查询串里的凭据同属「凭据进日志」一类（比注入证据的出口更持续）；安装包的 Traefik 访问日志与 uvicorn 访问日志的开关与字段裁剪归交付加固专项；归宿：交付加固专项

##### Round 3 修复方案（C2）

**编号规则：** `R3-F<序号>` 对应上方 Patch 条目 `7-3-R3-P<优先级>-<序号>`。每项列：方案 → 对标依据 → 验证。本节为吸收两位评审员意见后的**修订稿**（评审意见与吸收情况见下方「Round 3 方案评审记录」）；优先级按评审意见调整：幂等检查由 P1 降 P2（安装器的口径一致性，不是运行面），迁移判断由 P1 降 P3（应用依赖迁移成功完成——迁移还在跑时应用必不在运行清单，验证结论本就是失败，错的只是文案）。

1. **R3-F01（P1）证据脱敏闭合（三处）。** 方案：①共享脱敏正则（`base_exceptions.py`）的锚点由 `[?&]` 改为 `(?:^|[?&])`——证据串以 `api_key=…` 开头时命中行首；参数名集合按「凭据类名称」扩充，分隔符放宽为 `[-_.]?`：`(?:api|access|secret|private|client|signing)[-_.]?key`、`api[-_.]?secret`、`(?:access|refresh|id|auth|session|api|bearer)?[-_.]?token`、`(?:client[-_.]?)?secret`、`(?:password|passwd|pwd)`、`(?:sig|signature)`、`jwt`、`bearer`、`authorization`，以及预签名 URL 的凭据参数 `x[-_.]?amz[-_.]?(?:signature|credential|security[-_.]?token)` 与 `aws[-_.]?access[-_.]?key(?:[-_.]?id)?`（本仓用 MinIO，错误上下文里的预签名地址与证据同样会带上它们；`id` 可选——`aws-access-key=` 是密钥本体）。不带前缀的 `key=` 不收——它是常见的对象标识参数（如 `?key=reports/2026.pdf`），`to_dict()` 对 URL 的脱敏会把错误上下文里的非凭据参数一并抹掉。URL 形态的输入（`to_dict()` 与数据源错误消息）以 `http` 开头，行为不变、只会多脱敏。参数名集合以一个具名谓词 `is_sensitive_query_param_name` 暴露给检测器复用（唯一事实源）。②证据窗口的左缘按「段」判定：窗口起点不在段界（上一个 `&`/`?` 之后）且所在段是「名=值」形态、**参数名属于凭据类名称**时——不论切在名里还是切在值里——退到命中之前的下一个 `&`（查询串里 `?` 只出现在开头，段界判定才看 `?`），没有则从命中起点起；参数名取「段起点到首个 `=`」之间的文本，不是窗口起点之后的那一截；其余情形窗口不变。只对凭据类参数吸附，是因为对一切含 `=` 的段吸附会丢掉路径、请求头值与非敏感查询参数的上文（既有精确窗口用例会红），而对非敏感参数保留残缺片段并无风险（脱敏本就不处理它们）。③服务层脱敏调用不变。对标：OWASP Logging Cheat Sheet「Strip userinfo and redact sensitive query values」；名称集合参照 Django 的 hidden_settings 口径（API / TOKEN / KEY / SECRET / PASS / SIGNATURE）。验证：领域异常单测增行首形态与新增名称类别的正样本、`tokenizer=` / `secretary=` / `passwords=` / `monkey=` 这类不误伤的反样本、URL 形态不变的对照；检测器单测增窗口吸附四例（切在凭据参数名里、切在凭据参数值里、命中在凭据参数段内、非敏感段不吸附）并逐个核对既有七个窗口用例的窗口不变；服务层 `TestInjectionEvidence` 增「首参数密钥」一例；变异——锚点改回 `[?&]`、名称集合删去新增项、删去吸附 → 对应用例必红。残余面（参数名百分号编码、值里含 `&`）登记 `7-3-DF31`；`to_dict()` 的 message 与 cause.message 不脱敏登记 `7-3-DF32`。
2. **R3-F02（P2）幂等检查与「未健康即失败」同口径。** 方案：①健康判定改为「在运行且健康」——`container_health` 改为 `container_state`，输出 `{{.State.Status}}|{{.State.Health.Status}}`，`services_not_healthy` 以 `running|healthy` 为健康。停止的容器会保留陈旧的 `healthy`（moby `SetStopped` 不清 Health），只看健康状态会让「被 `docker stop` 掉」的实例通过——安装流程收尾核对与幂等检查共用这一判定，一处闭合两处。②`check_idempotency` 保留八容器逐一列出运行状态；八个容器都在运行时先 `wait_services_healthy`（刚安装完就重跑时容器还在 `starting`，等到健康或超时），有容器未运行则不等待（停止的容器不会自己变健康，空等 300 秒只会拖慢一次注定失败的检查）；随后以 `services_not_healthy` 判定：全部健康才打印「所有组件已是最新状态，无需操作」并 `exit 0`；否则列出未运行或未健康的容器，提示以验证脚本复核、看容器日志，并 `exit 1`（不自动重建——修复涉及数据面，超出幂等检查的职责）。③`docker --version` 那行补 `|| echo 未知`（与检查报告同款；替身不应答 `--version` 时 `pipefail` 加 `set -e` 会让脚本以 1 退出）。④改名的连锁（复评补全）：替身的新格式分支（`{{.State.Status}}|{{.State.Health.Status}}`）排在只含 `{{.State.Health.Status}}` 的分支之前——否则新格式串落进旧分支、应答 `healthy` 而非 `running|healthy`，八个容器全判未健康；替身 `inspect` 的运行状态与 `docker ps` 清单对齐（清单里没有的容器按 `exited` 应答，不再对任何容器恒回 healthy）；覆写 `container_health() { :; }` 的那条用例改为覆写 `container_state`；未健康时的状态文案输出完整的 `运行状态|健康状态`（如 `running|unhealthy`），相关断言与守护自检样本同步；收尾核对的括注补「或未运行」。对标：Docker Compose `up --wait` 的语义；`exit 1` 与之同口径。验证：替身行为用例五例（全部健康 → 0；Neo4j `unhealthy` → 1 且点名；七个容器已停止 → 1 且点名；应用 `exited` 但健康状态仍是 `healthy` → 1；应用未运行 → 不进入已安装分支）；安装流程侧增「应用容器已退出但健康状态为 healthy → 收尾核对非零」一例；既有清单类文本用例不变。
3. **R3-F03（P3）迁移判断核对已退出。** 方案：验证脚本改查 `{{.State.Status}}|{{.State.ExitCode}}`，仅 `exited|0` 通过，失败消息带状态与退出码。验证：替身增该格式的分支（排在只含 `ExitCode` 的分支之前）；行为用例增「迁移容器仍在运行、退出码 0 → 1」一例。
4. **R3-F04（P2）端口取值校验。** 方案：新增 `ensure_port_value 键 取值`——须匹配 `^[1-9][0-9]{0,4}$` 且不大于 65535，否则中止并指明键、取值与修改方法；在 `setup_env_file` 读入 `.env` 既有端口时逐键调用（缺省值与避让结果由脚本自己生成，恒为合法）。验证：参数化用例覆盖 `abc`、`8080abc`、`-1`、`70000`、`0`、`0080`、引号内空白七种形态 → 非零且不写文件；`"9001"` 合法。
5. **R3-F05（P2）`.env` 写入的字面安全。** 方案：`env_file_set` 写入前先按形态预检的裸值白名单校验取值——不得含 `$`、`#`、反斜杠与换行，首尾不得是空白或成对引号的边界；不合规即中止并说明原因（`$` 会被 Compose 插值、反斜杠与 `$` 会被下次运行自己的预检拒绝——写进去的就是一个下次读不回来的值）。通过校验的取值再把 `&` 与 `|` 转义为 sed 替换串的字面形态。`ensure_secret` 不加十六进制校验——`openssl rand -hex` 的输出形态是工具契约，失败与空输出已由 Round 1 的两道显式中止覆盖（评审员乙：不可能场景）。对标：Docker Compose 对 `.env` 的插值语义（未加引号与双引号的值做插值，单引号不做）；以字面值写配置文件时 sed 的替换串不是字面通道。验证：`v1&2`、`a|b`、`a/b` 三种取值往返原样；`v1${HOME}`、`a#b`、`a\b`、含换行、首尾空白五种取值 → 非零且 `.env` 不被改动。
6. **R3-F06（P2）验证脚本入口预检与回环地址。** 方案：读完 `.env` 后先 `docker info`，失败即指明「无法连接 Docker 守护进程」并退出 1；Neo4j 端口探测改 `/dev/tcp/127.0.0.1/…`（compose 把它绑在 `127.0.0.1`）。验证：替身增 `docker info` 的失败分支；行为用例增「守护进程不可达 → 1 且输出指明原因、不进入逐项检查」；文本断言 `127.0.0.1`；监听器相应只绑 IPv4。
7. **R3-F07（P3）拒绝日志的外部取值字段加引号转义。** 方案：`request_id`、`path` 与证据三者统一为「截断 → 转义反斜杠、双引号与控制字符 → 加双引号」的取值字段（`client=` 仍是规范 IP、不加引号）——只转义控制字符不够：`_escape` 保留空格，`request_id="a code=FAKE"` 与解码后含空格的路径仍能在单行里伪造字段，加引号后字段边界不再有歧义。上限：`request_id` 128、路径 512、证据 200。`dispatch` 兜底分支的 `logger.exception("… (request_id=%s)")` 同源同改。验证：`TestRejectionLogging` 增「含空格的伪造字段」「含双引号与反斜杠」「8 KiB 的 ID」三例；既有日志断言随字段格式同步（`request_id="…"`、`path="…"`）。
8. **R3-F08（P3）转发链长上限。** 方案：`resolve_client_ip` 在切分后对非空项计数，超过 32 项按整链不可信处理（`0.0.0.0` 加限频告警）。对标：ASP.NET Core 的 `ForwardLimit`（只处理链右侧有限项）是通行例——Envoy 与 nginx 没有链长上限，把超长链判为不可信是其保守形态；16 KiB 上限内约 4000 项实测 27 毫秒同步占用。验证：32 项正常解析、33 项回退并告警。
9. **R3-F09（P3）路由表构造期校验。** 方案：层级为 `EXEMPT` 而规则未标 `exempt` → `ConfigurationError`（两个层级各一条）。验证：两条违例样本抛 101；缺省表照常构造；变异——删去校验 → 必红。
10. **R3-F10（P3）健康等待的信号健壮性、日志循环与注释。** 方案：健康等待与迁移轮询两处 `sleep 5` 改 `sleep 5 || true`（被信号打断不触发 `set -e`）；日志循环改 `while IFS= read -r line || [ -n "$line" ]`；注释写明两个口径——就绪时刻（`start_period` 加一个 `interval`）最慢的是 Neo4j（75 秒），失败判定时刻（`start_period` 加 `interval × retries`）最长的是 RabbitMQ（180 秒）。计时仍按迭代累加（每轮 5 秒）——改墙钟会让替身下的失败路径真等 300 秒；`docker inspect` 的耗时不计入属可接受偏差，注释写明。验证：替身 `sleep` 返回非零时 `start_services` 照常走完；日志末行无换行时仍被打印。

**规范、设计文档与注释同步清单（随修复落同一次提交）：** 故事 AC-5（证据脱敏的行首形态、凭据类参数名集合与按段吸附）、AC-6（转发链长上限、拒绝日志的取值字段加引号）、AC-12（幂等检查口径、「在运行且健康」判定、端口取值校验、`.env` 写入的字面安全、验证脚本预检与迁移判断）、Dev Notes「日志与隐私」的字段格式、端口契约的 `InjectionDetectorPort` 一句、SDD 节路由策略的构造期校验；`base_exceptions.py` 的函数 docstring；`injection_detector_impl.py` 模块头的证据口径；`api_gateway.py` 的 `resolve_client_ip` docstring；安装脚本与验证脚本的注释；Task 1B/2B/5A/6A/7B/7C/10 各行的 Round 3 记录；`deferred-work.md`（DF29 ~ DF33）。

##### Round 3 方案评审记录（C3）

**首评（两位评审员，均「合格·附最小修改清单」）：**

- 评审员甲（方案正确性与组合交互面）的阻断项与吸收：①窗口吸附的判据不闭合且误伤上文——左缘切在参数**名**里（`…_key=SK-LEFTCUT…`）时「含 `=`」判据不触发仍泄漏，而「含 `=` 即吸附」会把 `q=` 开头的目标与含 `=` 的请求头值的上文全部丢掉、既有精确窗口用例变红 → 改为「按段 + 凭据类参数名」判据（已吸收；主会话以内存探针在既有七个窗口用例与四类泄漏样本上验证：窗口不变、名切与值切均吸附到下一个分隔符）；②幂等检查的行为用例在替身下会因 `docker --version` 无应答、`pipefail` 加 `set -e` 而落码即红 → 脚本补 `|| echo 未知`、替身增 `--version` 分支（已吸收）。不阻断建议：正则 15 个正样本与 22 个反样本实测通过（`tokenizer=` / `secretary=` / `passwords=` 不误伤，`^` 对 http 形态零影响，16 KiB 线性）；残余面（参数名百分号编码、值含 `&`）→ 登记 DF31（已吸收）；`env_file_set` 写入含反斜杠或 `$` 的值下次会被自身预检拒绝 → 与换行同列中止（已吸收，并按评审员乙的意见改为写入前按裸值白名单校验）；迁移轮询的 `sleep 5` 同类未覆盖 → 一并改（已吸收）；「最慢」注释须写明口径（已吸收）。
- 评审员乙（业界对标与可验证性）的阻断项与吸收：①吸附条件漏「切在参数名中间」→ 同甲（已吸收）；②参数名集合偏窄、对标出处不准（应引 OWASP Logging「Strip userinfo and redact sensitive query values」与 Django hidden_settings 的名称口径，而非 AppSensor）→ 分隔符放宽为 `[-_.]?`、补 `api_secret`、`access/refresh/id/auth/session token`、`sig`、`signature`、`jwt`、`bearer`、`authorization`、`passwd`、`pwd`、带前缀的 `*_key`（已吸收；不带前缀的 `key=` 不收，理由入方案）；`to_dict()` 的 message 与 cause.message 不脱敏 → 登记 DF32（已吸收）；③幂等检查只看健康状态不够——停止的容器保留陈旧 `healthy`，替身对未列容器恒回 healthy 会使用例假绿 → 健康判定改「在运行且健康」、替身 `inspect` 与 `ps` 对齐（已吸收）；④R3-F07 只转义控制字符不闭合——`_escape` 保留空格，含空格的 `request_id` 与解码后含空格的路径仍可伪造字段，`logger.exception` 那行同源 → 三个取值字段统一「加引号 + 转义双引号、反斜杠与控制字符 + 截断」，兜底分支同改（已吸收）；⑤R3-F05 只治 sed 不够——`SISYS_IMAGE_TAG='v1${HOME}'` 写进去即被 Compose 插值 → 写入前按预检裸值白名单校验；`ensure_secret` 的十六进制校验属不可能场景 → 删（已吸收）。不阻断建议：幂等检查降 P2、迁移判断降 P3（已吸收）；`starting` 态会被判失败 → 幂等检查先 `wait_services_healthy`（已吸收）；转发链对标的通行例是 ASP.NET Core `ForwardLimit`（已吸收，方案改引）；路由表校验可降为登记（未采纳——构造期守卫四行加两例，缺省表不受影响，保留）；Traefik 与 uvicorn 的访问日志记录整条请求行 → 登记 DF33（已吸收）。
- **未采纳并说明理由：** 评审员乙「含 `=` 的段即丢弃残缺前导段」——会丢掉非敏感查询参数、请求头值与路径的上文，使既有精确窗口用例变红；只对凭据类参数吸附即可闭合泄漏面，非敏感参数的残缺片段不在脱敏范围内、无风险。

**复评（评审员甲，带首评上下文）：** 「合格·附最小修改清单」——首评两条阻断项均已闭合（评审员实测：既有七个窗口用例、路径、含 `=` 的头值窗口全部不变；`|| echo 未知` 加替身 `--version` 分支成立；实机组合格式输出 `running|healthy`；全仓没有按旧格式解析拒绝日志的消费方）。余一条阻断项：`container_health` 改 `container_state` 的连锁用例未列全——新格式串落进既有替身的 `Health.Status` 分支会应答 `healthy` 而非 `running|healthy`（八个容器全判未健康，成功路径、点名报告、完成信息三组用例落码即红）、覆写 `container_health() { :; }` 的用例在改名后失效、`状态: unhealthy` 的断言与新输出不符 → 方案第 2 项④补全四点（已吸收）。不阻断建议均已吸收：参数名补 `bearer_token`、`api_token` 与预签名 URL 的 `X-Amz-Signature` 一类（评审员实测点名的 9 个样本与 14 个反例零误伤；566 个名切与值切样本的 30 处泄漏全在 `X-Amz-Signature`，属名称集合缺口而非判据缺口）；吸附判据写明「参数名取段起点到首个 `=`」；有容器未运行时不等待；收尾核对的括注补「或未运行」。

**二次确认（评审员甲）：** 「**优秀**」——阻断项：无。评审员实测：预签名参数名加入后 `to_dict()` 的 http 形态只多脱敏无误伤（MinIO 预签名地址里仅 `X-Amz-Credential` / `X-Amz-Security-Token` / `X-Amz-Signature` 被抹，`X-Amz-Expires` / `X-Amz-Algorithm` / `X-Amz-Date` / `X-Amz-SignedHeaders` / `x-amz-date` / `x-amz-signatures` 保留）；`bearer_token=` / `api_token=` 的行首形态已脱敏；16 KiB 对抗串线性；仓内无既有样本受影响。一处非阻断提示已采纳：`aws[-_.]?access[-_.]?key[-_.]?id` 的 `id` 改为可选（`aws-access-key=` 是密钥本体）。门禁通过，Round 3 据此落码。

##### Round 3 落码记录

**与评审稿的差异（一处，落码期发现）：** 变异实证抓到一条我自写的恒真用例——「`sleep` 被打断不中止」在成功路径上根本不调用 `sleep`，把 `|| true` 改掉也照绿。补了两处前置才具备判别力：替身支持「指定容器先 `starting`、一次轮询之后才健康」（`STUB_DOCKER_STARTING_ONCE` 配 `STUB_SLEEP_MARKER`），健康等待确实走到 `sleep`；被测函数改以独立语句调用、不放进 `&&` 链（`&&` 链里的命令不受 `errexit` 约束，脚本的真实行为在测试里观察不到——评审员甲在 Round 1 即指出过同一语义）。另顺带确认：`starting` 不是失败，等到健康后照常完成（补一例）。

**测试面（用例数，Round 2 提交 → Round 3 落码后）：** `test_base_exceptions.py` 16 → 121、`test_delivery_linux_installer.py` 139 → 169、`test_api_gateway_middleware.py` 135 → 141、`test_injection_detector.py` 103 → 106、`test_api_security_service.py` 80 → 83、`test_gateway_route_policy.py` 108 → 111。合计新增 150 例。

**变异实证（15 项，逐个改坏 → 对应用例转红 → 还原后逐字节一致）：**

| 变异 | 转红 | 变异 | 转红 |
|------|------|------|------|
| 脱敏锚点改回 `[?&]`（R3-F01） | 34 | 去掉守护进程预检（R3-F06） | 1 |
| 参数名集合收窄回原有五项（R3-F01） | 57 | `request_id` 不加引号（R3-F07） | 3 |
| 删去窗口吸附（R3-F01） | 2 | 转发链不设上限（R3-F08） | 1 |
| 吸附判据去掉「凭据类参数名」条件（R3-F01） | 2 | 路由表不校验 EXEMPT 与 `exempt` 一致（R3-F09） | 2 |
| 健康判定只看健康状态（R3-F02） | 1 | `sleep` 被打断即中止（R3-F10） | 1（补前置后；补前恒绿） |
| 幂等检查只看应用在运行（R3-F02） | 2 | 日志循环丢无尾换行的末行（R3-F10） | 1 |
| 迁移判断只看退出码（R3-F03） | 2 | 端口取值不校验（R3-F04） | 8 |
| `env_file_set` 不校验也不转义（R3-F05） | 8 | | |

**CI 同款容器实跑：** `test_delivery_linux_installer.py` 在 CI 同款镜像（root + 特权 + `/tmp` 为 tmpfs）内 169 passed、零跳过。

**回归：** `tests/unit` 13176 passed；`tests/integration` + `tests/contracts` 2770 passed / 3 skipped；`tests/acceptance` 第一遍 1365 passed / 2 failed——`test_acceptance_traceability_tree.py::test_performance_sampling` 的固定时延门禁在 `-n 6` 下超限（P95 390.8 ms > 300 ms，`7-3-DF8` 同型，单独重跑两次均 12 passed），`test_acceptance_white_label_report.py::test_list_empty_state` 读到了同文件并行场景留下的品牌模板行（「品牌模板: 共 1 个 …test-cb034506-…」，`7-3-DF28` 同根；第二遍整体回归 1366 passed / 1 skipped，残留计数回到 1 行——残留是同文件并行场景之间的瞬时行，不是持久垃圾）。两个文件与网关改动零 import 交集。提交前预检（pre-commit 钩子同一入口）：`ruff check` 与 `ruff format --check` 全仓通过、`mypy` 对 11 个改动的 `.py` 文件无问题、Bandit 零报告、`lint-imports` 五契约全部 KEPT、`detect-secrets` 以基线核对通过。

##### Round 4 纯验证（2026-12-08）

**视角执行情况：** 两路独立验证 Agent 并行——三轮修复存续与记录对账（42 条 Patch 逐条在位核验 + 用例数实数对账 + 规范正文对实现）、传播完备性与陈旧表述（旧标识符全仓 grep、故事规范正文自洽、台账与变更日志对账、测试载体与文档）——均完整回报；主会话逐条复核后订正。

**结论：** 42 条修复全部在位；六个测试文件的用例数与三轮「新增例数」逐一对账相符（Round 3 的 150 = 各文件增量之和）；规范正文与实现逐条相符；台账 DF12 ~ DF33 与故事一致；全仓旧标识符零残留（除测试载体注释里的两处）。本轮有发现，故有提交。

**发现并订正（十条，均为前三轮的传播漏网或同型残留，不涉及新方案）：**

1. **（代码）`install.sh` 的 `up -d` 失败分支的迁移日志循环**仍是 `while IFS= read -r line`——R3-F10 只改了收尾核对那一处，落码不全；补 `|| [ -n "$line" ]` 并加一例（红 → 绿）。
2. **（架构文档）** ADR-010 的可信代理解析一句补链长上限（Round 3 的同步清单漏列该文档）；安全控制一行与项目树注释补「命中特征与证据片段经凭据类参数脱敏后只进拒绝日志」。
3. **（清单）** Round 3 触及的 `src/domain/exceptions/base_exceptions.py` 与 `tests/unit/domain/exceptions/test_base_exceptions.py` 没进任何清单——架构测试的模块清单补前者（15 → 16，文件 53 → 55 用例；与 R2-F04「改动的模块也进清单」同理），验收完成清单补后者，故事 File List 与项目结构补列两处。
4. **（规范正文）** 实机验收地点三处仍是裁定前的旧口径（「须在独立主机或虚拟机上、不得在本开发机」）——与用户裁定第 10 条及 Subtask 10.17 的「不安装 systemd 单元」矛盾，三处加注「已被裁定第 10 条取代」。
5. **（实机清单）** 步骤 4 改为 `docker port sisys-app` 判定（AC-12 已弃 `curl` 探 8080），步骤 8 写明幂等检查的现行口径（在运行且健康才以 0 退出）。
6. **（红格括注）** Task 10 两处红格（Traefik 静态地址 `.2`、「宿主直连 8080 应不可达」）、Task 5 测试矩阵行（「证据截断」）与 Subtask 11.6（「13 个模块」）加注现行值——红格记述的是当时的事实，括注免得被当成现行口径。
7. **（测试载体）** `TestRejectionLogging` 的类 docstring、`_STUBS` 的注释（`STUB_SLEEP_MARKER` / `STUB_DOCKER_STARTING_ONCE`）、守护自检样本（`container_health` → `container_state`）、注入检测测试模块头（证据窗口吸附）同步。
8. **（变更日志）** v1.4.1 与 v1.4.2 的文件计数订正：实为 5 个源码模块 + 6 个测试文件（Round 2）、5 个源码模块 + 安装脚本与验证脚本 + 6 个测试文件（Round 3）。
9. **（状态）** k3s Pod 留痕以只读 `kubectl get pods -A` 执行（2026-12-08）：`sisys-dev` 与 `sisys-test` 已同步新清单（占位模式环境变量与新指标路径在位）且 Running、0 重启；`sisys-prod` 三个 Pod Running 但仍是旧清单——不在自动同步链路上（后续：用户手动同步后复核通过，见下方「用户裁定清偿」）。
10. **（用法一致性）** 验证脚本头注释改为与安装脚本打印一致的 `sudo bash tests/verify_install.sh`。

**验证：** 安装包测试 170 passed；`tests/unit/architecture` 1268 passed（模块清单补一个后多 2 例）。四目录回归：`tests/unit` 13179 passed；`tests/integration` + `tests/contracts` 第一遍 2769 passed / 4 skipped（跳过者：安装包镜像 `docker.io/sisys/app:latest` 不在本机、顾问视图背景行数超阈值、GCP 凭据未齐备、红蓝辩论端点延迟超预算——均为既有的环境门控），带跳过原因的第二遍 2768 passed / 1 failed / 4 skipped——失败者为 `test_integration_checkpoint.py::test_scenario2_outbox_checkpoint_reached_row` 的「创建前全通道计数为 0」断言被并行场景的事件计数打破（Round 2 首遍同型，`7-3-DF8` 同根；该文件与网关改动零 import 交集）；`tests/acceptance` 1365 passed / 2 skipped（顾问视图背景行数超阈值、白标报告空态的背景残留免疫跳过——均为既有的动态跳过）。

##### Round 5 收敛终审（2026-12-08）

**执行：** 一位全新上下文的独立终审员，六节取证（周期闭合 / 关键修复双向取证 / 门禁实跑 / 留项台账完整性 / 文档-仓库事实一致 / 独立快扫），不采信故事与前几轮记录的自报；主会话逐条复核其特权发现并清偿。

**判定：收敛**——零 P0/P1 残留。周期提交 `da2d833b..c30e093c` 共 6 个（Story 4 个 + CI bot 2 个，后者只动 `.argocd-source-sisys-app-dev.yaml`），无游离提交，提交信息无 AI 辅助署名；四个 Story 提交的文件面全部在交付面内。

**终审实跑：** `tests/unit` 13179 passed；`ruff check` / `ruff format --check` / `lint-imports`（五契约）/ `mypy`（周期内改动的 26 个 `.py`）全绿；红线终扫零输出；10 项关键修复双向取证全部一致（含四项探针实测：16 KiB 对抗串 3.59 / 1.38 ms——绝对值随机器负载浮动于本故事记录的 0.28 / 0.16 ms 之上，结论不变；证据吸附后不含密钥片段；三类脱敏样本；IPv6 未折叠与 33 项链回退）；11 个测试文件的用例实数与四轮自报终值全部相符；台账 22 条推迟项仍在代码中未修、42 条修复条目无「登记修复实则推迟」。

**终审特权发现（七条 P3）与处置：**
1. 故事两处写「验收与集成零替身」，而网关集成测试有两处穿透式 `mock.patch` 间谍（`verify_token` 的计数包装、`publish_auth_result` 的 `wraps`——调真实实现、只计调用；引入于开发提交 `a3627421`，非本周期）→ 两处记述订正，登记 `7-3-DF34`（是否改为不经 `unittest.mock` 的计数包装，待用户裁定）。
2. 架构文档目录树漏列四个网关领域模块（两个基础端口、准入决策应用端口、API 安全结果值对象）→ 补列。
3. 台账 DF24 / DF25 / DF26 缺显式的「归宿 / 承接方」字段，DF23 / DF24 / DF25 / DF27 的标题与故事不逐字一致 → 补齐并统一标题。
4. R3-F01 的吸附去向写作「下一个 `&`/`?`」，代码与自身 docstring 只找 `&`（`?` 只参与段界判定）→ 订正。
5. 凭据类参数名带集合外前缀（`user_api_key=`）时证据整段泄漏——名称谓词为 False，吸附与脱敏双双不触发；`to_dict()` 的 URL 同样不脱敏，属名称集合的唯一事实源口径 → 并入 `7-3-DF31`（新增第三种残余面与「后缀匹配」的归宿）。
6. 线性锁耗时的绝对值因机器而异 → 在本节如实记录两组数字，不改 Round 1 的实测记录。
7. `Next Steps` 的「运行 code-review」复选框与 Status 待流转 → 随本轮清偿。

**收敛声明：** 代码审查周期 `da2d833b..c30e093c`（含本轮收敛提交）闭环。C1~C5 循环五轮：Round 1 四视角调研 + 双评审员评审与复评，Round 2 三视角回归核查与补做被限流中断的子审计，Round 3 两路深度推演，Round 4 两路纯验证，Round 5 独立收敛终审。四轮定谳并落码 42 条（P0×1、P1×10、P2×14、P3×17——Round 1/2/3 各 18/14/10 条），Round 4 纯验证订正 10 条传播漏网与同型残留，Round 5 清偿 7 条记录级特权发现；推迟 23 条（`7-3-DF12` ~ `7-3-DF34`）入台账且带触发条件。测试面：周期内新增 316 例（139 + 24 + 150 + 3），52 项变异实证逐项转红（23 + 14 + 15），CI 同款容器内安装包测试零跳过；四目录回归通过（跳过者均为既有的环境门控、背景残留免疫与并行残局同型抖动，与改动零交集）。C3 门禁四轮均经「合格」→ 复评 → 「优秀」后落码。未闭合项：无 P0/P1；记录级未闭合两条待用户裁定——`7-3-DF34`（集成测试的穿透式间谍是否属允许形态）与 prod 环境的新清单同步（不在自动链路上）（两条均已于 2026-12-08 由用户裁定清偿，见下方「用户裁定清偿」）。状态 `review` → `done`。

##### 用户裁定清偿（2026-12-08）

**一、`7-3-DF34` 按用户裁定落码——集成测试的计数改为手写薄包装，网关集成面不再引用 `unittest.mock`.**
处置依据（对标）：穿透式间谍本身是业界通行形态（Jest `spyOn` 默认调原方法、Mockito `spy()`、xUnit Test Patterns 的 Test Spy——转发到真实组件并记录），但 SISYS 的硬约束靠 grep 自查执行，且仓内已有同款先例（同一测试类给 `session_factory` 用的手写计数包装、验收测试的 recording 真实类）——改为手写包装后规则保持可机械校验、全仓一致。
- `tests/integration/test_integration_api_gateway.py`：`verify_token` 与 `publish_auth_result` 的两处 `mock.patch` 间谍改为「转发调用、只做记录」的薄包装；认证服务是组合根里的单例、发布函数是中间件模块的全局名——两处替换都在 `finally` 里还原，并断言已还原。
- 同族位点（主会话自查发现，一并处理）：`tests/integration/test_session_middleware_wiring.py` 的「装配期零解析」用例原以 `patch("…get_resolver")` 替换 resolver 入口（替换式替身，比穿透式间谍更直接地触碰硬约束）——改为「一调用即记一笔并抛错」的哨兵 + `finally` 还原 + 断言已还原。
- 验证：两份集成测试经真实 PostgreSQL / Redis 运行 21 passed；网关集成与验收文件对 `mock` 的检索零命中（整个 `tests/integration` 目录其余 68 个含替身的文件属他 Story 范围，未动）。
- 变异实证（五项，逐个改坏 → 用例转红 → 还原后逐字节一致）：网关对已认证请求多认证一次（Q01）、不发布认证结果（Q02）、发布的不是认证服务返回的同一对象（Q03）、计数包装的还原路径被去掉（Q04）、装配期就解析端口（Q05，哨兵被触发）。Q02 与 Q04 的首轮变异因删行造成语法错误而红——证据不干净，改为语法合法的变异（`pass`）后重跑，仍红。
- 台账：`7-3-DF34` 核销。

**二、prod 手动同步后的只读复核（由用户在 ArgoCD 执行同步，主会话只读留痕）.**
- `sisys-app-prod`：Synced / Healthy，rev `1d823df0`，同步操作 Succeeded（2026-12-07T23:29:27Z）；此前的 `OutOfSync` 资源恰是 Service 与 Deployment 两个——即本 Story 的清单改动。
- `prod-sisys-app` Deployment：`SISYS_ENTRYPOINT_MODE=placeholder`、`METRICS_PATH=/api/v1/system/metrics`，存活与就绪探针指向 `/api/v1/system/health`；replicas 3 / ready 3 / available 3，三个 Pod Running、0 重启（核对时 Pod 年龄 2~3 分钟）；镜像仍是 `harbor.sisys.local/sisys/app:v0.0.6-9d359a6`（同步未改镜像；旧镜像对探针路径照常应答 200，故未出现 Rolling 卡住）。
- 至此三个环境（dev / test / prod）均在新清单上 Running，Task 9 完成标准的 Pod 留痕闭合。
- **发布链的两个缺口（同步前主会话只读取证所得，如实登记为 `7-3-DF35`）**：① Harbor 的 `sisys/app` 仓库只有 `dev-main-*`、`test-*` 与 `7-3-acceptance` 标签，prod 的允许规则 `^v\d+\.\d+\.\d+.*` 一个都匹配不上——Image Updater 从未给 prod 写回过可用镜像，本次同步前的期望镜像 `v0.0.0-0000000` 在 Harbor 里不存在（若同步按字面生效会是 `ImagePullBackOff`；实际同步后镜像未变）；② prod 应用当前 `targetRevision: HEAD`（实测解析到 main），而用户的设计口径是 **prod 以 `release` 分支为准**（Image Updater 的写回分支也是 `release`，用户 2026-12-08 确认）。切到 `release` 之前须先把 main 上的清单改动合入 `release`——实测 `release` 落后 main 1312 个提交（领先的 29 个是 Image Updater 给 test 的镜像回写），Story 7-3 的清单改动不在其上（`base/deployment.yaml` 仍是旧探针 `/health`、无占位模式变量），现在切过去再同步会把 prod 滚回旧清单。这两项属发布/交付面，不在本 Story 范围，未改动。

**回归（提交前）：** `tests/unit` + `tests/contracts` 15036 passed；`tests/integration` 912 passed / 4 skipped（既有的环境门控）；`tests/acceptance` 1364 passed / 2 failed——失败者为两处已登记的同型：`test_acceptance_traceability_tree.py::test_performance_sampling`的固定时延门禁（单独重跑 12 passed，`7-3-DF8` 同型）与 `test_acceptance_white_label_report.py::test_list_empty_state`（`-n 4` 下读到并行场景的品牌模板行而红、串行 `-n 0` 14 passed 且零跳过——`7-3-DF28` 的根因正是并行场景互相读到对方的行，不是持久残留；两文件与本次改动零交集）。

**Round 5 已推迟 / 已清偿：**
- [x] [7-3-DF34][Review][Defer→已清偿] **网关集成测试的替身库用法** [tests/integration/test_integration_api_gateway.py:439-440；tests/integration/test_session_middleware_wiring.py:97] — 用户裁定（2026-12-08）：改为手写薄包装与哨兵，不放开 `unittest.mock`；已落码（见上）
- [x] [7-3-DF35][Review][Defer] **prod 发布链的两个缺口** [deploy/kubernetes/argocd/applications/sisys-app-prod.yaml:22-44,56；deploy/kubernetes/apps/sisys/prod/kustomization.yaml:20-22] — deferred（审查新增·未追认）：没有符合 prod 允许规则的应用镜像标签；prod 应用当前跟踪 `HEAD`，用户的设计是以 `release` 为准——切换前须先把 main 的清单改动合入 `release`（实测落后 1312 个提交、不含本 Story 的清单）；归宿：发布链 / CI 治理专项（按序：清单合入 `release` → `targetRevision` 改 `release` → 发布正式标签镜像 → 手动同步）；承接方：用户裁定

---

### 下一步 Next Steps

- [x] Story created with `ready-for-dev` status
- [x] 运行 `dev-story` 开始实施（2026-12-05 开工，2026-12-06 完成 Task 0–12；遗留动作见「Dev Story 实施记录」末尾的「遗留动作」）
- [x] 运行 `code-review` 进行代码审查（2026-12-07 至 2026-12-08，C1~C5 循环五轮收敛——记录见「🔍 代码审查发现 Review Findings」）
- [ ] 运行 `/bmad:tea:automate` 生成测试（可选）

---

**故事版本/Story Version:** v1.5.1
**创建日期/Created:** 2026-11-30
**最后更新/Last Updated:** 2026-12-08
**更新说明/Description:**
- v1.5.1: 用户裁定清偿（2026-12-08）——①`7-3-DF34` 落码：网关集成测试的两处穿透式 `mock.patch` 间谍与一处替换式 `patch` 改为手写薄包装 / 哨兵（`finally` 还原并断言），网关集成面对 `mock` 的检索零命中；两份集成测试经真实服务 21 passed，五项变异实证逐项转红。②prod 手动同步后的只读复核：Synced / Healthy，三个 Pod Running、0 重启，新清单在位、镜像未变——三个环境的 Pod 留痕闭合，Task 9 完成标志勾选。同步前取证的发布链两个缺口登记 `7-3-DF35`（无符合 prod 允许规则的镜像标签；prod 应用当前跟踪 `HEAD`，按用户设计应以 `release` 为准——切换前须先把 main 的清单改动合入 `release`）。用户确认设计口径（同日）：prod 以 `release` 分支为准——实测 `release` 落后 main 1312 个提交、不含本 Story 的清单改动，切换顺序已写入 `7-3-DF35`。
- v1.5.0: 代码审查收敛（Round 5 独立终审，2026-12-08）——全新上下文的终审员六节取证，判定收敛：零 P0/P1 残留，10 项关键修复双向取证全部一致，门禁与红线全绿，台账与用例数全部对账。七条记录级特权发现清偿：故事两处「验收与集成零替身」订正为「验收零替身、集成测试有两处穿透式 mock.patch 间谍」（登记 7-3-DF34，待用户裁定）；架构文档目录树补四个网关领域模块；台账 DF24~26 补显式归宿与承接方、四条标题对齐；R3-F01 的吸附去向措辞订正；凭据参数名带集合外前缀的残余面并入 7-3-DF31；Next Steps 勾选与状态流转。C1~C5 循环五轮闭环：42 条修复落码（P0×1、P1×10、P2×14、P3×17）、Round 4 订正 10 条、推迟 23 条入台账、周期内新增 316 例、52 项变异实证逐项转红。状态 `review` → `done`。
- v1.4.3: 代码审查 Round 4（纯验证，2026-12-08）——两路独立核验：三轮共 42 条修复逐条在位、六个测试文件的用例数与「新增例数」逐一对账、规范正文对实现、旧标识符全仓检索、台账与变更日志对账。发现十条传播漏网与同型残留并订正：`install.sh` 的 `up -d` 失败分支日志循环补 `|| [ -n "$line" ]`（R3-F10 落码不全）；架构文档补链长上限与证据脱敏的表述；Round 3 触及的 `base_exceptions.py` 与其测试文件补进架构测试模块清单（15 → 16）、验收完成清单、File List 与项目结构；实机验收地点三处加注「已被裁定第 10 条取代」；实机清单两步、四处红格括注、测试载体注释、变更日志的文件计数同步；k3s Pod 留痕以只读 `kubectl` 执行（dev 与 test 已同步新清单且 Running；prod 仍是旧清单）。新增 3 例（安装包 +1、架构 +2）；四目录回归首遍 13179 + 2769 + 1365 passed（跳过者均为既有的环境门控与背景残留免疫）。
- v1.4.2: 代码审查 Round 3（C1~C5 循环，2026-12-07 至 2026-12-08）——两路并行深度推演（网关核心的边界与组合交互、交付面与跨修复交互）。定谳 P1×1 + P2×4 + P3×5（评审调整：幂等检查 P1→P2、迁移判断 P1→P3）；C3 首评双「合格」→ 复评「合格·余一条」→ 二次确认「优秀」后落码。修正 5 个源码模块、安装脚本与验证脚本、6 个测试文件：注入证据的脱敏闭合（共享脱敏正则补行首锚点与凭据类参数名集合，证据窗口左缘落在凭据类参数段内时吸附到参数边界——首个参数的密钥原先原样进拒绝日志）；健康判定改「在运行且健康」并让幂等检查与安装流程同口径（停止的容器保留陈旧 `healthy`）；验证脚本补守护进程预检、迁移判断同时看运行状态、Neo4j 探测写 `127.0.0.1`；安装脚本的端口取值校验与 `.env` 写入的字面安全；拒绝日志的三个取值字段加引号；转发链长上限；路由表构造期校验 EXEMPT 与 `exempt` 一致；健康等待的信号健壮性。新增 150 例，15 项变异实证逐项转红（含一条自写恒真用例经补强后才具备判别力）；CI 同款容器内安装包测试 169 passed、零跳过；四目录回归 17312 passed / 4 skipped。新增 `7-3-DF29` ~ `7-3-DF33`。
- v1.4.1: 代码审查 Round 2（C1~C5 循环，2026-12-07）——三视角并行调研（回归核查与传播完备性 / 架构测试盲区与硬约束自查 / 测试改动判别力；Round 1 被限流中断的两个子审计补做完毕）。Round 1 的修复无回归：八项契约变更的消费方全部同步、六项硬约束自查干净。定谳 P1×1 + P2×6 + P3×7；C3 首评双「合格」→ 复评「阻断项为零」→ 二次确认「优秀」后落码。修正 5 个源码模块与 6 个测试文件：适配边界的「不折叠 /64」补请求级断言（此前在构造网关请求处改回折叠时 131 例全绿）；HSTS 强制覆写补守护；线性锁语料按特征标识键控并加覆盖断言、三个尺寸由小到大交替采样且任一样本超过 1 秒即判失败，证据窗口在命中不超过 200 字符时完整入窗；架构测试模块清单补两个本 Story 改动的模块；领域归一函数的失败契约改为领域异常（标准库 `ValueError` 不逃逸出领域层）；差分用例步长分布调整（缺陷可检出序列 132 → 142）；安装包文本守护的恒真正则修复并加样本自检、验证脚本补六例行为用例、「.env 不可读」用例在 root 下降权真实执行；故事规范正文的传播缺口与陈旧表述订正。新增 24 例，14 项变异实证逐项转红；CI 同款容器内安装包测试 139 passed、零跳过；四目录回归 17162 passed / 4 skipped。新增 `7-3-DF27`、`7-3-DF28`。
- v1.4.0: 代码审查 Round 1（C1~C5 循环，2026-12-07）——C1 调研取证定谳一条 P0 与八条 P1（注入检测正则二次回溯、IPv6 可信代理解析、注入证据不进日志、令牌桶回满余量、时间基特征误拦业务词、端口避让同趟撞车、`unhealthy` 被判健康、空凭据、架构文档自相矛盾）与九条 P2/P3；C3 方案评审首评双「合格」→ 复评「合格」→ 二次确认「优秀」后落码。修正 10 个源码模块、安装包三个文件与架构文档：注入检测两条特征线性化并补「单元重复 + 单起点长填充」33 种对抗形态的线性锁、时间基特征收紧为完整数值实参、命中特征与脱敏证据随拒绝日志带出；可信代理解析全程不折叠 /64（/64 只在拼限流键时）；Lua 补「回满即对齐时间基准」并以对照精确有理数参考模型的差分回归锁定；安全头与 CSP 强制覆写；前缀优先级按命中前缀长度比较；安装脚本的同趟端口占用、健康精确判定与全量核对收口、`ensure_secret`、必需命令预检，验证脚本的精确健康判定、`docker port` 断言与 `.env` 不可读提示。测试面新增 139 例（逐文件数字见 Review Findings「Round 1 落码记录」），23 项变异实证逐项转红；规范正文同步 AC-2/4/5/6/12、契约表与九处 Task 循环表（另在 Task 10 登记 Subtask 10.20），订正七处文本不一致。四目录回归 17139 passed / 3 skipped（验收目录首遍一例固定时延门禁在并行下超限、单独与第二遍整体重跑均通过，`7-3-DF8` 同型）。新增 `7-3-DF12` ~ `7-3-DF26`，补登 `7-3-OD-22`、`7-3-OD-23`。
- v1.3.5: CI 验收作业失败的根因修复（2026-12-06 至 2026-12-07，推送 `89d63880` 之后）——单元与集成作业已在 CI 通过，验收作业失败一例：收尾场景另起的 pytest 子进程打不开 `/dev/null`。根因为存量验收测试（Story 2-2b）在 CI 的 root + 特权 job 容器里删除了 `/dev/null`（场景把 `/dev/null` 当样本放进 `temp_path`，夹具 teardown 执行 `os.unlink`）；本机以 CI 同款容器复现并定位到单个用例。修复只改该验收文件：样本改用临时文件、清理函数限定临时目录范围；本 Story 的收尾场景不改（它是如实暴露存量缺陷的一方）。修复后 CI 同款容器内整个验收目录 `/dev/null` 全程完好、该场景通过；本地四目录回归（分三段前台运行）无失败。新增 7-3-DF11。本版本只动 Tasks 复选框、Dev Agent Record、Change Log，规范正文未改。
- v1.3.4: CI 环境下的测试修复（2026-12-06，合入 `3921e8cd` 之后）——CI 的单元与集成两个作业失败 15 例、本地通过，均为本 Story 新增测试对运行环境的隐含假设：安装包测试的外部命令替身由「PATH 前置目录里的可执行脚本」改为 shell 函数（CI 的 job 容器 `/tmp` 为 noexec 的 tmpfs）；网关集成的断链恢复用例在切换存储地址时显式把 Redis 主机指向回环（CI 的 Redis 主机是宿主网关地址）。本机以 CI 同款镜像复现两类失败、修复后通过；四目录全量回归（`-n 6`）17000 passed / 3 skipped / 0 failed。未改动 runner 配置、CI 工作流、安装脚本与源码。本版本只动 Tasks 复选框、Dev Agent Record、Change Log，规范正文未改。
- v1.3.3: 测试收集告警清理（2026-12-06，合入 `a3627421` 之后）——pytest 收集告警 `cannot collect test class 'TestTenant'`（来源为本 Story 集成测试文件直接 import 名字以 `Test` 开头的非测试 dataclass；并行回归时按收集次数重复）：`tests/isolation.py` 的 `TestTenant` 声明 `__test__ = False`。四目录全量只收集 17003 用例、收集告警归零；全量回归（`-n 6`）17000 passed / 3 skipped / 0 failed，遗留动作 ⑭ 的时延门禁用例本次通过。本版本只动 Tasks 复选框、Dev Agent Record、Change Log，规范正文未改。
- v1.3.2: 提交门禁修复（2026-12-06）——首次提交被 pre-commit 拦下（MyPy 钩子口径含 tests：43 处；Bandit B104 六处；密钥检测七处），全部从代码侧消除，未用抑制注释、未改规则与基线：测试的类型收窄与写法调整、网关客户端地址回退哨兵收敛为具名常量（取值不变）、测试夹具假凭据按仓内约定加行内标注并更换样本令牌；连带登记类型存根遮蔽（7-3-DF10）。提交前四目录全量回归（`-n 6`）两次均 16999 passed / 1 failed / 3 skipped——失败者为既有的混合检索端到端时延门禁用例（并行回归下超限，与本 Story 改动无调用关系，单独重跑通过），如实登记于遗留动作 ⑭。本版本只动 Tasks 复选框、Dev Agent Record、Change Log，规范正文未改。
- v1.3.1: 实机验收与实机暴露缺陷的修复（2026-12-06）——AC-12 的实机验收在本开发机执行并留痕（Subtask 10.17：八项全部通过，三项未验证如实登记）；实机暴露并修复 5 处安装包缺陷（MinIO 非法启动参数、Neo4j 无效设置、两处健康检查工具缺失、Traefik 静态地址被动态占用）与 1 处本 Story 代码缺陷（网关拒绝日志的客户端地址）；MinIO 镜像引用改取 Harbor；新增 OD-22、OD-23 与用户裁定第 10 条；`test_delivery_linux_installer.py` 93 → 101 用例、新建真实镜像核对集成测试（11 用例）、中间件单元测试 103 → 105 用例
- v1.3.0: dev-story 实施完成（2026-12-05 ~ 2026-12-06）——Task 0–12 全部执行：每个 Task 内含 TDD 红/绿/变异/重构循环（逐 Task 记录见「Dev Story 实施记录」）；交付 13 个源码模块、21 个测试文件（验收 27 → 29 场景，新增收尾两个场景）、源码/测试/文档/交付面/台账五组修改（File List 由计划态转为实际清单）；四目录全量回归 16980 passed / 2 skipped，四项代码质量门禁全绿；台账核销（18 条偏离补「已落档」、4 条留项补处置结果、Story 1-12 与 7-2 就地加注）；状态 `in-progress` → `review`；遗留动作四条如实登记（实机验收未执行、k3s Pod 留痕待合入后、提交约束、AC-8 留痕口径）。本版本只动 Tasks 复选框、Dev Agent Record、File List、Change Log、Status 与两处收尾注记（OD-2、OD-15），规范正文未改。
- v1.2.8: 收敛声明订正（2026-12-04）——独立复核确认第四批的清偿、用户裁定落档与收敛声明的数字全部相符，判定收敛；另报 2 条 P3：关键定谳第 2 条的决策编号误引（零 `JWTService` 引用改挂 DC-2，并补写 DC-3 的本义）、验证面漏计被后续轮次订正原行表述的 P0/P1 行——已订正。
- v1.2.7: 文档审查 Round 5 第四批（最终清偿）与用户裁定落档（2026-12-04）——4 项：P1×1 + P2×1 + P3×2，无 P0。P1：`:470` 导出的「可行写法二选一」里第二种写法（函数输出 `export` 行、调用方 `eval`）在脚本上下文里不可行，删去并只保留已实测可行的写法。P2：第三批证伪留痕里「收敛声明随本批写入文末」的记述失实，订正后收敛声明随本批写入文末。P3：`install.sh` 改动区间补 `:241`、`:637`；「一处潜伏缺陷」同步到立项事实与 AC-12。用户裁定：「用户裁定」第 9 条的四项审查新增不予追认、范围保持不变——标注改为「审查新增·未追认」，不记为用户裁定，不删不改任何改动与断言。
- v1.2.6: 文档审查 Round 5 第三批（2026-12-04；第二批的回归核查之后的清偿——一路全新上下文的独立复核）——9 项：P1×2 + P2×3 + P3×4，无 P0。P1：`:470` 导出的修法只说了一半——同名 `local` 会掩蔽赋值式导出，写明掩蔽与两种可行写法；自有残留网络的查询改为 `sudo docker` 并写明网桥名的推导（本项目网络 `Options` 为空，网桥名按网络 Id 拼）。P2：`.env` 白名单改为整行匹配的四形态保守定义；端口避让的修复保留变量名并补 `pipefail` 下 `ss` 接 `grep -q` 早退误判的修复（缓存变量须在赋值处声明 `local`）；收尾场景 1 补齐四个待修改源码文件。P3：绿格补完成信息函数的改动、`at` 替身必需、PG 引擎取法、`%.14g` 整数位界限、项目结构注释去重。「用户裁定」第 9 条补两项待追认（端口避让函数的存量修复、安装包连接池上限）。收敛声明见文末。
- v1.2.5: 文档审查 Round 5 第二批（2026-12-04；收尾复判后的清偿——两路全新上下文的独立复判：Round 5 差集回归核查 + 收敛复判）——20 项：P1×3 + P2×6 + P3×11，无 P0。P1：①端口避让函数实为三处硬伤（`:364` 在 nameref 上取到的是变量名），第一批的修复写法只覆盖两处、按字面实现后两条断言仍红；②网段重叠核对未排除本项目自己的残留网络，与「`up -d` 失败后重跑」互斥；③`REDIS_MAX_CONNECTIONS` 的 `setdefault` 是空操作——根目录 `.env` 的 20 经 conftest 导入链里的 litellm `load_dotenv` 进入 pytest 进程环境（真实会话实测），百并发用例会落在 20 连接的池上，改为强制覆盖并补回归锁。P2：完成信息函数的两处副作用；形态预检四类不全（改白名单）；PG 检出数误用 asyncpg 接口；`:470` 导出清单的诊断与修法不成立；变异样本与预检相抵；交付形态的连接池零余量（映射表补 `REDIS_MAX_CONNECTIONS=512`）。P3：出口计数口径改为 12 类/十一类、联动漏网、自报计数与勘误归属的订正等。收敛声明见文末。
- v1.2.4: 文档审查 Round 5（2026-12-04；三路全新上下文的独立取证——Round 4 增量面回归核查 + 六节取证终审 + 冷启动可实施性走查）——32 项：P1×3 + P2×6 + P3×23，无 P0。P1：①Round 4 写入的「安装脚本行为断言载体」按字面不可用——脚本顶层还有 sudo 预检与三个 `readonly` 路径，改为按行首模式改写的加载副本（已用探针验证）；②存量缺陷登记——`install.sh` 端口避让函数两处硬伤（nameref 指向字面区间、`eval` 展开成 `80=82`），安装走不到写 `.env`，Task 10C 补修复与断言；③Round 4 写入的验收断言「角色表与审计条目数不变」是全表计数，与隔离约束互斥，改为按场景身份过滤。P2：「compose 按字面取值」不实（11 种形态不一致），补形态预检；台账 R4-26 的回归面拆行未落正文；分层覆盖率门禁是被 Makefile 明文禁止的形式且含仓内不存在的门禁（模板残留）；Redis 连接池在用数无公开可观测接口；「bootstrap 之前可调用」在集成层不可构造；循环依赖检测指定的工具不具备该能力（模板残留）。P3：三处红格的 import 位置、四条模板残留与口径未定项、三处联动漏网、四条口径修正、端口避让以外的安装脚本细节等。
- v1.2.3: 文档审查 Round 4（2026-12-04；锚点存续核对 + 传播完备性 + 机理与 TDD 时序 + 台账与覆盖面对账）——51 项：P1×2 + P2×10 + P3×39，无 P0。P1：①AC-9「拒绝计入异常指标」与 Task 7B 钉死的 `render_error` 两参签名对不上——计数只在共享构造函数内按关键字参数 `metrics` 发生，改为以关键字实参传 `metrics` 并补十类出口的计数断言；②Round 3 钦定的 `source .env` 在 `set -euo pipefail` 下对含空格或 `$` 的手写值会中止、展开或执行——改为逐键回读。P2：`context` 无上下文时为 `{}` 而非 `null`；限流键命名空间归属；应用容器健康检查路径无断言；角色路由变异实证；矩阵 AC-3 行循环标错；实机清单第 5 步的令牌回补时序孔；文档路由请求体上限互斥；分片上传档真实链零测试；微秒用例无判别力；`up -d` 阻塞语义。P3：锚点宿主与区间 10 处、回归面与矩阵同步、变异格补齐、口径修正 20 余处。
- v1.2.2: 文档审查 Round 3（2026-12-04；增量面走查 + 29 场景三轴推演 + 新机制安全边界）——28 项：P1×6 + P2×11 + P3×11，无 P0。P1：①文档关闭时「四条路径均 404」与第四条走缺省规则需认证互斥——改为三条 404、`/docs/oauth2-redirect` 未认证 401；②`.env`「只补缺失键」补既有值回读与三处边界；③`X-Forwarded-For` 切分剥离空白并合并多个头行（否则多级链整链回退、全部坍缩）；④分片上传档只覆盖分片上传路由（`ip_upload:` 与 `user_upload:` 桶），单文件、批量与归档取标准档；⑤上传与批量端点的 `metadata` 加 65536 字符上限（Task 7 新增循环 E），三层上限明确为单请求上限，批量层缺省由 1 GiB 收至 512 MiB；⑥清单例缓存前先关 Redis 连接池。P2：线性锁取最小耗时之比；整链不可信按 `0.0.0.0` 处理；`DomainErrorResponse` 补 `context: null` 与 `cause`；实机清单两处判别修正；接线函数调用前移到 `FastAPI(...)` 构造点之前；Task 2C/6A/7B 的红格与判定层修正；场景表 15 行钉死配额、地址与断言口径。
- v1.2.1: 文档审查 Round 2（2026-12-04；回归核查 + 组合交互面 + 增量面走查 + 安全复审 + 边界枚举）——49 项：P0×3 + P1×15 + P2×18 + P3×13。P0：①一次性迁移服务的命令改为 `python -m alembic`——镜像依赖以 `--no-root` 安装，直接调可执行文件必报 `No module named 'src'`；②`setup_env_file()` 不再覆写已存在的 `.env`——否则 Round 1 的镜像拉取修复落空、失败重跑会重置数据库密码；③新增 `DomainErrorResponse`——既有 `ErrorResponse` 是 `detail` 形态且被 RBAC 契约测试硬锁。P1：`chunked` 统一为「带 `Transfer-Encoding` 头即拒」（h11 实现会把两头并存的请求放行到应用）；429 的 `context` 增 `reset_at`；用户层增设上传档配额（`GATEWAY_*` 16 键）；批量层缺省由 20 GiB 收至 1 GiB（OD-21）；Task 2/7/8 的时序、变异方向与断言可满足性修复；追溯矩阵重写；Traefik 对外端口绑 IPv4；验收地址分两段。范围扩展两项仍为「待追认」。
- v1.2.0: 文档审查 Round 1（2026-11-30 起稿、2026-12-04 提交；D1 四视角代码调研 + D2 三视角审查 + 业界对标）——72 项：P0×3 + P1×18 + P2×41 + P3×10。P0：①可信代理缺省含全部内网段，安装包拓扑下内网客户端坍缩为代理地址——缺省改仅回环，安装包固定网段 + Traefik 静态地址 + 显式可信代理，REST 启动加 `--no-proxy-headers`；②安装脚本硬编码拉取 `sisys/app:latest`——改按 `.env` 组装并补 RabbitMQ 镜像；③安装包无 schema 迁移——镜像打入 alembic 目录 + 一次性迁移服务。P1：请求体上限三层对齐应用契约并新增 411 拒绝分块请求（异常族六类、`GATEWAY_*` 14 键）；限流前体量上限；注入特征集可满足化；admin 门对账、端口声明层时序、契约门禁判定、契约目录零服务依赖等可实施性修复；验收判别力修复（紧配额钉补充速率、`context.stage` 判别、全链恰一次、`ASGITransport(client=…)` 载体、admin 令牌先例、`198.18.0.0/15` 地址隔离）。范围扩展两项（数据库迁移、基础设施端口只绑回环）在「用户裁定」第 9 条标「待追认」。验收场景 28 → 29；Task 0 收窄为纯规范与契约测试，Task 2 新增循环 C（端口声明层）。
- v1.1.1: 用户补充裁定落档（2026-11-30）——①CI 的镜像构建不新增镜像结构冒烟：删除 Task 9 的循环 D 与 Subtask 9.13–9.16，AC-11、链路接线断言清单、追溯矩阵、项目结构与文件清单同步，REST 入口在最终镜像内的可达性改由 AC-12 的实机验收证明；②`deploy/kubernetes/argocd/image-updater-config.yaml:30` 的明文镜像拉取令牌已由用户删除（改存 Kubernetes Secret）：从 OD-17 及 Subtask 0.8、12.6 的登记项中移除，立项事实第 27 条改记为已解决；③其余代定默认项经用户确认，记入「用户裁定」第 8 条。
- v1.1.0: 用户裁定落档（2026-11-30）——①交付拓扑在 7-3 内收口：镜像入口默认启动 REST 并保留显式占位开关、k3s 清单口径对齐并以占位模式过渡、Linux 安装包做运行契约对齐与补 RabbitMQ、生成密钥、Traefik 可达、关闭 8080 直连（新增 AC-11、AC-12 与 Task 9、Task 10，DC-13 ~ DC-15）；②`AuthConfig.validate()` 在组合根接线处 fail-fast，访问令牌补 `iss`/`aud`/`typ` 并严格校验（新增 AC-10 与 Task 8，DC-11、DC-12）；③PT-03 归宿、与 91-3 的先后、限流缺省值、C5 四项按原裁定确认。原 Task 8、Task 9 顺延为 Task 11、Task 12；立项调研事实补第 20–27 条（交付形态从未运行真实应用、镜像运行用户不存在、k3s 无依赖服务、认证配置未强制等）；偏离声明表重排（OD-6、OD-13 改写，新增 OD-16 ~ OD-18）。
- v1.0.0: 创建故事文件（来源：epics Story 7.3 与 ADR-010、Story 1-12 阻塞项 Subtask 5.24/5.25、Story 7-2 代码审查留项与「7-3 立项前置清单」；七路并行调研——部署边缘、认证现状、可复用端口、故事模式与测试基建、组合根与异常、设计文档、外部资料——关键代码事实经主会话独立复核）
