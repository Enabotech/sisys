# Story 7.3: API Gateway 统一入口（统一认证·令牌桶限流·路径/方法/角色路由·请求校验与注入检测）

**Status:** `ready-for-dev`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→重构循环，禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。
> 来源：`epics_v1.0.md:2693-2733`（Story 7.3，FR-UI-03——`prd.md:1933`）、ADR-010（`docs/architecture/architecture.md:545-553`）、Story 1-12 阻塞项 Subtask 5.24/5.25（`stories/1-12-equilibrium-level-3-compliance.md:714-715`）、Story 7-2 代码审查留项中归宿为 7-3 的条目（`deferred-work.md:461`、`:467`、`:479`）与「7-3 立项前置清单」（`deferred-work.md:515`）。用户裁定（2026-11-30）：交付拓扑在 7-3 内收口（范围、镜像入口形态与证书方案见 Dev Notes「用户裁定」），令牌与密钥加固随本 Story 处理。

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
- **让一种交付形态真正运行应用**：Linux 安装包成为第一个能实际启动 REST 服务并经 Traefik 可达的交付形态（镜像入口、运行契约、路由与探针一并收口）；镜像入口默认启动 REST，k3s 以显式的占位模式过渡
- **关上「空密钥签发令牌」的口子**：认证配置在组合根接线处 fail-fast；访问令牌补齐签发者、受众与类型声明并严格校验

### 立项调研事实（2026-11-30 实测，Story 编写依据）

1. **入口没有网关**：`create_app()`（`src/entrypoints/api_app.py:54-163`）只挂两个中间件——`ExceptionContextMiddleware`（最外层，写 `request_id`）与 `SessionMiddleware`（事务边界）（`:66-67`）；认证全部在路由级 `Depends(get_current_user)`，没有任何认证、限流或请求校验中间件。
2. **端点认证态势**：`/api/v1` 下 65 个操作，60 个受保护（10 个带 admin 门——`src/interfaces/api/auth.py:372`、`:490`、`:537`、`:570`、`:628` 与 `audit.py:134` 的 `has_any_role("admin")`；其余 50 个仅认证），透传 5 个（登录、刷新、登出、健康、指标）；`/docs`、`/redoc`、`/openapi.json` 无认证且无开关（`api_app.py:60` 沿用 FastAPI 缺省）。豁免面常量在 `tests/unit/interfaces/api/test_app.py:156-158`。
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
14. **异常码段**：已占用至 `EXCEPTION_495`，`CODE_RANGES` 末段为 `"report": (490, 499)`（`src/domain/exceptions/_code_ranges.py:219`），`5xx` 段全空；429 只映射了出站语义的 `DataSourceRateLimitError`（`exception_handlers.py:280`），无 413 映射；`ServiceUnavailableError → 503` 已存在（`external_exceptions.py:48`、`exception_handlers.py:223`）。`Retry-After` 与 `X-RateLimit-*` 全仓零命中。
15. **交付面现状（存量，台账未登记）**：生产镜像入口判断 `/app/src/app` 不存在后启动 8080 占位服务（`scripts/entrypoint.sh:43-60`，镜像入口 `deploy/docker/dockerfile.app:58`、`:72`）——没有任何交付形态启动 REST 进程；安装包的 Traefik（v3.6）对 sisys 只有一条绑定在会被重定向的 `web` 入口的路由，且应用端口 8080 直接映射到宿主（`delivery/sisys-linux-installer/linux/docker-compose.yml:178`、`:209-210`、`:254-259`，`configs/traefik/traefik.yml:8-15`）；k3s 侧应用只有 ClusterIP、无 Ingress，探针路径 `/health`、`/ready`、`/metrics` 与实际端点 `/api/v1/system/health`、`/api/v1/system/metrics` 不一致（`deploy/kubernetes/apps/sisys/base/deployment.yaml:39`、`:47`、`service.yaml:14`）。Kong 零落地。
16. **租户头是纯信任形态**：8 个文档族端点必填直读客户端 `X-Tenant-ID`（`document_upload.py:174`、`:220`、`:266`、`:297`、`:329`、`:384`，`documents.py:130`、`:162`）；JWT 无租户声明——PT-03（`arch-appendix.md:2264`）要求的「网关从 JWT 提取租户再注入」当前无来源可提取。
17. **台账四条前置约束**（`deferred-work.md:515`）：①签发在应用侧，网关只做验签；②登录/刷新/登出透传到应用；③网关验签不替代应用侧吊销校验；④密钥形态与 ADR-010 的签发/验签分层须在本 Story 或 91-3 落档——91-3 已认领分层文本（`91-3:133`、`:464`），密钥形态无人承接。
18. **测试隔离现实**：既有 7 个测试文件调用 `create_app()`（`tests/integration/test_integration_rest_api.py` 17 处、`tests/unit/interfaces/api/test_app.py` 15 处等）；httpx ASGI 传输下网关看到的对端地址恒为 `127.0.0.1`——IP 层限流桶在全量并行下必然互撞；`tests/integration/test_session_middleware_wiring.py:37-56` 用 `/openapi.json` 穿中间件链且不依赖 Redis。
19. **业界现状**：OSS Traefik 的 `rateLimit` 基于令牌桶，但来源判据只能是 IP 或请求头；OSS 无角色路由、注入检测与 JWT 插件（属商业版）；Kong OSS 限流只有滑动/固定窗口（来源见 Dev Notes「最新技术要点」）。
20. **交付形态从未运行过真实应用（安装包）**：Linux 安装包 compose 给应用的环境变量名应用零引用（`DATABASE_URL`、`REDIS_URL`、`QDRANT_URL`、`MINIO_ACCESS_KEY`、`NEO4J_URI`、`SISYS_ADMIN_PASSWORD` 等——`delivery/sisys-linux-installer/linux/docker-compose.yml:211-228` 逐名对 `src/infrastructure/config/` grep 零命中；应用读的是 `POSTGRES_HOST`、`REDIS_HOST`、`QDRANT_HOST`、`MINIO_HOST`、`NEO4J_HOST` 等，键清单见 `.env.example`）；compose 没有 RabbitMQ 服务，而应用启动期无保护地连接它（`src/entrypoints/api_app.py:36-37`、`src/infrastructure/messaging/rabbitmq_publisher.py` 的 `connect`）。三个安装包（Linux、Windows、macOS）是互不复用的独立副本，只有 Linux 版带 Traefik。
21. **镜像本身有三处不一致**：`deploy/docker/dockerfile.app:16` 把运行用户设为 `appuser`，而镜像里只有 `sisys`（`deploy/docker/dockerfile.l1:176-177`）——直接 `docker run` 报 `unable to find user appuser`，k3s 靠 Deployment 的 `runAsUser: 1000` 才起得来；`EXPOSE 8000`（`:65`）与交付面统一使用的 8080 不一致；`HEALTHCHECK` 恒退出 0（`:68-69`）。镜像内 `/app/.venv/bin/uvicorn` 在位，但 `src` 未装入虚拟环境——`import src…` 依赖工作目录 `/app`，启动必须用 `python -m`。
22. **k3s 运行态**（只读查询核实）：default、dev、test、prod 四处的应用 Pod 都在跑占位镜像；全集群没有任何供应用使用的 PostgreSQL/RabbitMQ/Qdrant/MinIO/Neo4j，`sisys-dev` 命名空间没有 Secret，Deployment 只注入 5 个环境变量（`deploy/kubernetes/apps/sisys/base/deployment.yaml:67-77`）；dev 自动同步并自愈——push main 到 Pod 滚动约 15–20 分钟。探针打 `/health`、`/ready`，抓取路径写 `/metrics`（`base/service.yaml:14`、`base/prometheus-servicemonitor.yaml:37`）。
23. **Linux 安装包的入口配置**：Traefik 的应用路由绑定在会被重定向的 `web` 入口，`websecure` 无路由无证书，Dashboard 无路由，容器健康检查打的 `/ping` 未启用（`configs/traefik/traefik.yml:2-18`、`docker-compose.yml:192`、`:254-259`）；应用端口直接映射到宿主（`:210`）；安装脚本打印直连地址（`install.sh:577`、`:605`），验证脚本探的是应用不存在的根路径（`tests/verify_install.sh:131`）；仓内没有任何测试覆盖 `delivery/`。
24. **认证配置从未被强制**：`AuthConfig.validate()`（`src/infrastructure/config/auth.py:84-103`）在 `src/` 内零调用——`AuthConfig.from_env()` 只在组合根 `auth_service` 工厂被调用一次（`src/composition_root.py:519-520`），不校验即构造 `JWTService`；`JWT_SECRET_KEY` 缺省空串；两种交付形态都不注入该变量。
25. **访问令牌声明不满足 RFC 9068 / RFC 8725**：访问令牌只有 `sub/username/roles/iat/exp`，头是 python-jose 缺省的 `typ: JWT`；校验不检查 `iss`、`aud`、`typ`（`jwt_service.py:47-69`、`:95-103`）；仓内没有第二个令牌生产者或校验者。python-jose 3.5.0 的 `decode(audience=…)` 在令牌缺 `aud` 时放行，且不校验 `typ`。
26. **认证改造的回归面很小**：`tests/unit/infrastructure/security/test_jwt_service.py` 没有对 claims 的精确相等断言或头断言；集成与验收中直签令牌都经真实 `JWTService`；测试环境密钥 80 字符（CI 使用检出的 `.env`）——接线后没有既有用例因密钥长度变红。
27. **同族遗留（不在本 Story 修复，登记 OD-17）**：三个 overlay 的 `kustomization.yaml` 各有重复的 `patches:` 键，Deployment 补丁全部不生效（`dev/kustomization.yaml:38`、`:70`，`test:37`，`prod:38`、`:70`）；ServiceMonitor 不在 kustomization 资源列表且 `matchNames` 与实际命名空间不符（`base/kustomization.yaml:15-20`、`prometheus-servicemonitor.yaml:27-29`）；`deploy/kubernetes/argocd/image-updater-config.yaml:30` 的注释里原有明文镜像拉取令牌（2026-11-30 已由用户删除并改存 Kubernetes Secret，不再列入遗留）；`dockerfile.app:43` 构建期类型检查用了 `--ignore-missing-imports` 并以 `|| echo` 吞掉结果；应用没有首个管理员账号的初始化路径（`SISYS_ADMIN_PASSWORD` 零引用，而安装脚本打印 admin 凭据）。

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
- [ ] 401 响应体为统一错误体（`error.code`/`error.message`/`request_id`），与路由级认证失败的响应形态逐字段一致
- [ ] 未知路径对已认证请求仍交由应用处理（应用返回 404）——网关不改变应用的 404 语义
- [ ] 单测证明「不触达」：网关拒绝时下游应用与 `AuthServicePort.verify_token` 的调用计数均为 0（`AsyncMock`）

### AC-2: 统一认证（经认证服务单点，每请求一次校验）

**Given** 携带有效访问令牌的请求
**When** 访问受保护端点
**Then** 网关经共享认证依赖（`get_current_user_dependency` 的闭包——Story 91-1 的认证守卫单点）完成认证后放行；认证结果经请求级上下文发布，路由级 `get_current_user` 复用该结果
**And** 每个请求认证服务（`AuthServicePort.verify_token`）恰被调用一次

**And** 令牌无效、过期、被篡改或已登出吊销 → 网关 401（`EXCEPTION_205`）；登出吊销在应用侧生效，网关不把已吊销令牌当有效；网关不导入、不引用 `JWTService`

**验证标准/Validation Criteria:**
- [ ] `src/` 内除组合根与 `auth_service_impl.py` 外无文件导入或引用 `JWTService`（与 Story 91-3 AC-7 守护同口径；本 Story 新增模块零违例）
- [ ] 单测：网关放行后路由处理器取到的 `TokenPayload` 与认证服务返回值为同一对象，`verify_token` 调用计数恰为 1
- [ ] 单测：路由级依赖在无网关的隔离应用中仍独立校验——`tests/unit/interfaces/api/test_auth_dependency.py` 既有用例零改动全绿；复用只在「已发布且令牌字符串一致」时发生
- [ ] 真实链：登录 → 登出 → 同一令牌访问受保护端点 401；`tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix` 零改动全绿
- [ ] 透传约束：登录、刷新、登出端点即使携带令牌，网关也不做认证判定（交由应用处理）

### AC-3: 角色路由（粗粒度功能级授权）

**Given** 已认证用户
**When** 访问路由策略要求 `admin` 角色的操作——`/api/v1/audit/**` 的 5 个操作与角色管理写操作（`POST /api/v1/roles`、`PUT`/`DELETE /api/v1/roles/{role_id}`、`POST /api/v1/roles/{role_id}/permissions`、`DELETE /api/v1/roles/{role_id}/permissions/{permission}`）
**Then** 用户不具备 `admin` 角色 → 网关 403（`EXCEPTION_204`，响应不包含所需角色清单与规则细节）；具备 → 放行
**And** 应用侧 handler 内的 admin 门原样保留（纵深防御）；角色判定依据是认证服务返回的 `TokenPayload.roles`，不读令牌原始声明

**验证标准/Validation Criteria:**
- [ ] 对账用例（AST）：`src/interfaces/api/` 中带 `has_any_role("admin")` 门的 6 个端点函数所辖操作集合 == 网关路由表中要求 `admin` 的规则覆盖的操作集合（双向相等）
- [ ] 真实链：普通用户访问 5 个审计操作与 5 个角色写操作全部 403 + `EXCEPTION_204`；admin 用户访问审计读端点与角色读端点 2xx
- [ ] 变异实证：移除网关角色路由 → 应用侧门仍返回 403（纵深防御独立成立），但对账用例必红
- [ ] 范围说明：对象级与属性级授权不在网关（OWASP API3 属应用层）；50 个「仅认证」端点的角色治理不在本 AC

### AC-4: 分层令牌桶限流

**Given** 网关限流已启用，三层桶——IP 层（全部非豁免路由，按客户端地址）、认证端点层（登录与刷新，按客户端地址）、用户层（已认证路由，按用户标识）
**When** 同一客户端或同一用户的请求速率超过配额
**Then** 超出部分被拒：429，`error.code = "EXCEPTION_501"`，`context` 含 `tier`、`limit`、`retry_after`；响应头含 `Retry-After`（秒）、`X-RateLimit-Limit`、`X-RateLimit-Remaining`、`X-RateLimit-Reset`
**And** 放行响应携带同一组 `X-RateLimit-*` 头（不含 `Retry-After`；豁免的健康检查不带）
**And** 令牌桶的「校验并消费」是原子操作——多协程并发下放行数恰等于可用令牌数，计数跨 worker 共享（Redis）

**验证标准/Validation Criteria:**
- [ ] 真实 Redis 集成：容量 50、补充速率近零的全新桶上 200 路并发 `acquire` 恰 50 次放行（`asyncio.gather`）；「读状态 → 补充 → 判定 → 扣减 → 写回」在同一脚本内完成
- [ ] 验收：配额为 N 时百次并发请求恰 N 个 2xx、`100 − N` 个 429（epics 验收条目的「限流测试通过」）
- [ ] 令牌桶语义：桶满后连续放行不超过「容量」次；静置后按速率补充；时钟经构造参数注入，不依赖真实等待；时钟回拨时补充量不出现负数
- [ ] 分层隔离：轮换 `X-Tenant-ID`、`User-Agent`、来源地址等客户端可控头不改变用户层限流桶（PT-15）
- [ ] 健康检查 `GET /api/v1/system/health` 豁免限流
- [ ] 配额经配置可调，缺省值以 ADR-010 修订文本为准；`Retry-After` ≥ 1 且不超过桶回满所需秒数，`X-RateLimit-Reset` 为 UTC 纪元秒

### AC-5: 请求校验与注入检测

**Given** 任一经网关的非豁免请求
**When** 命中以下任一情形
**Then** 网关在限流与认证之前拒绝：
- 路径不规范（含空字节或控制字符、点段穿越、非法百分号编码，或长度超过上限）→ 400，`EXCEPTION_502`
- `Content-Length` 超过路由层级上限 → 413，`EXCEPTION_504`（不读取请求体）
- 路径、查询串或请求头（`Authorization` 除外）命中高置信注入特征（SQL 注入恒真式与联合查询、脚本标签与事件属性、命令替换、路径穿越及其编码变体）→ 403，`EXCEPTION_503`

**And** 请求体不参与注入检测；拒绝响应的 `context` 只含 `stage`，命中规则与证据片段只进结构化日志（含 `request_id`）

**验证标准/Validation Criteria:**
- [ ] 良性语料零误拦：合法路径形态（UUID、ISO 时间、中文与 Markdown 符号 `#`/`--`/反引号/下划线、base64url 片段、JWT 样式的 `Authorization`）全部不被判注入
- [ ] 恶意语料必拦：四类特征各至少 3 个样本，含 URL 编码与双重编码变体、大小写混淆
- [ ] 请求体上限分标准路由与上传路由两级；超限 413 且下游应用未被调用
- [ ] 既有 `IntrusionDetectionServicePort` 及其实现零改动，不作为网关的阻断控制
- [ ] 注入拦截属纵深防御：应用层参数化查询与 Schema 校验不因本 Story 改变

### AC-6: 客户端身份可信与安全响应头

**Given** 请求经网关
**When** 网关解析客户端地址并返回响应
**Then** 客户端地址按以下规则解析：直连对端不在可信代理列表 → 取直连对端并忽略 `X-Forwarded-For`；在列表内 → 自右向左取第一个非可信地址；解析失败回退直连对端
**And** 每个经网关的响应（含网关自身拒绝的响应）携带 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`X-Request-ID`；API 响应另带 `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`（文档端点豁免 CSP）；HSTS 仅在开关开启时下发
**And** 指标端点 `GET /api/v1/system/metrics` 透传但限来源网络（回环与内网地址段，可配置），其余来源 403（`EXCEPTION_204`）
**And** 文档端点随开关（`GATEWAY_DOCS_ENABLED`）启停，关闭时三个文档路径均 404

**验证标准/Validation Criteria:**
- [ ] 可信代理解析单测：不可信对端伪造 `X-Forwarded-For` 不生效；可信对端多级链取值正确；畸形头回退直连对端
- [ ] 伪造 `X-Forwarded-For` 不能产生新的限流桶（不可信对端场景）
- [ ] 安全头断言覆盖放行响应与全部拒绝出口
- [ ] 指标端点：内网来源 200、TEST-NET-3 来源 403；`METRICS_AUTH_ENABLED` 既有配置项零消费的现状不扩大
- [ ] 网关日志与错误响应不含令牌明文、Cookie 与 `Authorization` 值

### AC-7: 故障语义

**Given** 限流存储（Redis）不可达
**When** 请求到达网关
**Then** 除健康检查外的请求返回 503（`ServiceUnavailableError`，`EXCEPTION_303`，`context.component = "rate_limiter_store"`）；行为 fail-closed——无法判定限流的请求不得放行
**And** 健康检查 `GET /api/v1/system/health` 始终 200，不依赖限流存储

**验证标准/Validation Criteria:**
- [ ] 集成：以环境变量把 Redis 指向本机未监听端口后重建应用（真实客户端，不使用替身）→ 受保护路径 503 + `EXCEPTION_303`，健康检查 200；恢复后自动放行（网关无状态）
- [ ] 认证失败的错误形态由共享认证依赖决定，本 Story 不另行包装
- [ ] 可用性 ≥ 99%（epics）不在单测可证范围——由本 AC 的故障语义（仅限流存储不可达才 fail-closed、健康检查豁免）承载，登记为设计保证

### AC-8: 性能与并发

**Given** 网关已装配，真实 Redis 可用
**When** 测量入口链开销与并发承载
**Then** 200 次已认证请求访问零存储 IO 的端点（`GET /api/v1/auth/me`），入口链（网关 + 会话中间件 + 轻量端点）耗时 P95 < 50 ms（MVP 口径；阈值按 `SISYS_TEST_PARALLELISM` 缩放）；100 路并发已认证请求经完整应用工厂全部得到确定性响应（2xx，无 5xx），连接无泄漏

**验证标准/Validation Criteria:**
- [ ] 测量对象不含业务存储 IO；采样 `time.monotonic()`，P95 取升序第 ⌈0.95 × N⌉ 个
- [ ] 百并发用例中用户层配额设为不低于 100，避免与 AC-4 的限流场景互相干扰
- [ ] 时延与并发用例在四目录并行形态下连续 5 次运行无随机失败
- [ ] epics 的「Gateway 路由延迟 P95<50ms」在本 Story 的测量口径为「入口链开销」，与 architecture.md 的 UDMR「路由决策延迟」（NFR-PERF-02）无关

### AC-9: 架构落档、契约与可观测性

**Given** 本 Story 完成
**Then** ADR-010 修订落档：进程内网关与边缘反向代理的职责分层、签发/验签分层、密钥形态、配置字段与缺省值；`docs/api/openapi.yaml` 新增组件级 429/413 响应定义与网关说明段（不新增 path/operation）；三个端口的契约测试不再恒真；网关的每次拒绝有一条结构化日志（含 `request_id`、异常码、方法、路径、客户端地址）并计入异常指标

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_port_contract_api_gateway.py`：`api_security_service`（v2.0.0）、`rate_limiter`、`injection_detector` 三端口「已注册 / interface 一致 / lifetime 一致 / 元数据齐备 / resolve 产物公共方法面可调用」五维通过；实现缺失即失败
- [ ] `tests/contracts/test_api_contract_api_gateway.py`：yaml 通过 OpenAPI 3.1 校验；运行时 400/401/403/413/429 与单测构造的 503 响应体符合 `ErrorResponse` schema；`Retry-After` 与 `X-RateLimit-*` 响应头逐项断言
- [ ] 异常体系：`poetry run pytest tests/unit/domain/exceptions/ -v` 与 `tests/unit/interfaces/api/test_exception_handlers.py` 全绿；三条红线自查零输出
- [ ] Story 1-12 阻塞项 Subtask 5.24/5.25 就地加注「由 Story 7-3 承接完成」；台账「7-3 立项前置清单」第④条标注密钥形态落档位置
- [ ] `sisys_exception_total` 可见 `GatewayRateLimitedError` 等新类型

### AC-10: 令牌与密钥加固

**Given** 应用启动（应用工厂解析 `auth_service`）且认证配置不完整——密钥缺失、短于 32 字符，或签发者、受众为空
**When** 组合根构造认证服务
**Then** 启动失败并抛 `ConfigurationError`（`EXCEPTION_101`），消息列出全部校验错误项——不再以空密钥签发令牌

**And** 访问令牌携带 `iss`（签发者）与 `aud`（受众），JWT 头 `typ` 为 `at+jwt`；刷新令牌携带 `iss` 与 `aud`
**And** 校验从严：`iss` 不符、`aud` 缺失或不符、`typ` 不是 `at+jwt` 的令牌一律 401；部署前签发的无 `iss`/`aud` 令牌随之失效

**验证标准/Validation Criteria:**
- [ ] 配置校验只在组合根接线处触发：`AuthConfig.from_env()` 与 `JWTService` 的直接构造行为不变——`tests/unit/infrastructure/config/test_auth_config.py` 既有「无环境变量返回空密钥缺省」等用例零改动全绿
- [ ] 清空 `JWT_SECRET_KEY` 后 `resolve("auth_service")` 抛 `ConfigurationError`，消息包含全部错误项；配置完整时解析成功
- [ ] `JWT_ISSUER`、`JWT_AUDIENCE` 两个配置键有缺省值（`sisys`、`sisys-api`），空串即校验失败
- [ ] 单测：签发产物的 claims 与头逐一断言；`iss` 不符、`aud` 缺失、`aud` 不符、`typ` 缺失或为其他值四类令牌均被 `verify_token` 拒绝
- [ ] 刷新令牌校验路径（`verify_refresh_token`）行为不变；`jwt.decode` 的调用次数不增（既有打桩断言恰一次的用例保持绿）；算法集仍显式为配置的单个算法
- [ ] 范围说明：部分对标 RFC 9068——`client_id` 声明与 RS256 不在本 Story（本仓无 OAuth 客户端概念；密钥形态见 DC-10），`jti` 由 Story 91-3 补（登记 OD-18）

### AC-11: 镜像入口与 k3s 清单口径

**Given** 按本 Story 构建产出的应用镜像
**When** 容器启动
**Then** 入口脚本默认启动 REST 进程（uvicorn 应用工厂，监听 `0.0.0.0:8080`）；带参数时照旧 `exec "$@"`；只有显式设置 `SISYS_ENTRYPOINT_MODE=placeholder` 才启动占位服务；取值非法时立即以非零退出并说明合法取值——不再依据目录是否存在来猜启动方式
**And** 镜像以数值 UID `1000` 运行（镜像内存在的唯一应用用户），暴露端口与健康检查均为 8080 / `GET /api/v1/system/health`

**And** k3s 清单口径对齐：存活与就绪探针、Service 注解、ServiceMonitor 端点、Prometheus 应用任务的指标路径全部指向应用真实端点；Deployment 显式设置占位模式——合入后 dev/test/prod 的 Pod 仍保持 Running

**验证标准/Validation Criteria:**
- [ ] 入口脚本行为测试（宿主可直接运行的三条路径）：带参 → 原样执行；占位模式 → 任意 GET 返回 200；非法模式 → 非零退出且消息含合法取值。REST 路径以文本断言锁定命令形态（`python -m uvicorn src.entrypoints.api_app:create_app --factory`）；它在最终镜像内是否真正可达，由 AC-12 的实机验收证明（用户裁定：CI 的镜像构建不新增结构冒烟步骤）
- [ ] `bash -n` 覆盖 `scripts/entrypoint.sh` 与安装包的三个 shell 脚本
- [ ] k3s 静态断言：探针路径 == `/api/v1/system/health`、四处指标路径 == `/api/v1/system/metrics`，均与运行时路由表对账；Deployment 含占位模式环境变量（断言锚定写明移除触发条件的注释）
- [ ] 新清单先于新镜像到达也不会卡滚：占位镜像对任意路径返回 200（`deployment.yaml` 的探针对占位镜像恒通过）
- [ ] 范围说明：k3s 的 IngressRoute、Secret、依赖服务与内存上限不在本 Story（集群当前没有应用的任何依赖服务——登记 OD-13）

### AC-12: Linux 安装包经 Traefik 可达

**Given** 在一台干净主机上用 Linux 安装包安装，应用镜像取自包含本 Story 改动的 CI 构建
**When** 安装完成
**Then** 全部容器（含新增的 RabbitMQ）健康；`https://<主机名>:<HTTPS 端口>/api/v1/system/health` 返回 200（Traefik 默认自签证书）；应用端口不再映射到宿主——`http://<主机>:8080` 不可达
**And** 安装脚本生成不少于 32 字符的 `JWT_SECRET_KEY` 并注入应用；打印的访问地址是经 Traefik 的 HTTPS 地址
**And** 经 Traefik 访问时网关的能力端到端生效（未认证 401、超配额 429 各验证一次）

**验证标准/Validation Criteria:**
- [ ] 运行契约对齐：compose 的应用环境变量逐项使用应用实际读取的键名（映射表见 Dev Notes「设计要点」），取值映射到 compose 内的服务主机名；旧键名零残留
- [ ] RabbitMQ 服务定义与开发 compose 一致（镜像、健康检查、数据卷），不映射宿主端口；应用 `depends_on` 其健康
- [ ] Traefik：应用路由绑定 `websecure` 并启用 TLS；启用 `ping`（容器健康检查才能通过）；生产安装包关闭 Dashboard；主机名经 `SISYS_HOST` 可配（缺省 `sisys.local`）
- [ ] 探针：应用容器健康检查打 `/api/v1/system/health`；安装脚本与验证脚本改探经 Traefik 的健康端点；应用健康等待时长覆盖 REST 进程的启动时间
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
- [ ] 新增值对象（仅标准库，`frozen dataclass`）：

| 值对象 | 位置 | 字段与校验 |
|--------|------|------------|
| `GatewayRequest` | `src/domain/value_objects/gateway_request.py` | `method`、`raw_path`（未解码）、`path`（已解码，不含查询串）、`client_ip`、`content_length: int \| None`、`token: str \| None`、`inspection_targets: tuple[str, ...]`（注入检测目标：原始与解码形态的路径、查询串及待检请求头的值）。校验：`method` 属 GET/POST/PUT/PATCH/DELETE/HEAD/OPTIONS，`client_ip` 为合法 IP 地址；违例抛 `EntityValidationError`（242） |
| `GatewayDecision` | `src/domain/value_objects/gateway_decision.py` | `rule_id`、`principal: TokenPayload \| None`、`rate: RateLimitResult \| None`（约束最紧的那一层桶——已认证取用户层，否则取匿名层；豁免路由为 None，此时不下发 `X-RateLimit-*`） |
| `TokenBucketPolicy` | `src/domain/value_objects/rate_limit_policy.py` | `refill_tokens_per_second: float`、`capacity: int`；两者必须为正；违例抛 `EntityValidationError` |
| `RateLimitResult`、`InjectionDetectionResult`（既有） | `src/domain/value_objects/api_security_result.py` | 保留并补单测；`AuthValidationResult` 随 `validate_api_auth` 退场而移除（零消费方） |

- [ ] 路由策略模型（纯领域，无 I/O）位于 `src/domain/services/gateway_route_policy.py`：`RouteRule`（规则 ID、方法集、精确路径或路径前缀、访问级别 `PUBLIC`/`AUTHENTICATED`、所需角色、限流层级、请求体上限层级、豁免标记、来源网络限制标记）与 `GatewayRouteTable`（`resolve(method, path)`）。匹配优先级：精确路径 > 更长前缀 > 缺省规则；构造期校验规则 ID 唯一、无同优先级重叠、层级取值合法，违例抛 `ConfigurationError`（101）
- [ ] 缺省路由表（唯一事实源，与运行时路由表对账——AC-1、AC-3）：

| 规则 | 匹配 | 访问 | 角色 | 限流层级 | 请求体上限 |
|------|------|------|------|----------|------------|
| `auth-login` | `POST /api/v1/auth/login`、`POST /api/v1/auth/refresh` | 透传 | — | 认证端点层 | 标准 |
| `auth-logout` | `POST /api/v1/auth/logout` | 透传 | — | IP 层 | 标准 |
| `health` | `GET /api/v1/system/health` | 透传并豁免全部检查 | — | 豁免 | 豁免 |
| `metrics` | `GET /api/v1/system/metrics` | 透传 + 限来源网络 | — | IP 层 | 豁免 |
| `docs` | `GET /docs`、`/redoc`、`/openapi.json` | 文档开关开启时透传，关闭时 404 | — | IP 层 | 豁免 |
| `admin-audit` | `/api/v1/audit/**`（全部方法） | 需认证 | `admin` | IP 层 + 用户层 | 标准 |
| `admin-roles` | `POST`/`PUT`/`DELETE` 前缀 `/api/v1/roles`（含其自身与子路径） | 需认证 | `admin` | IP 层 + 用户层 | 标准 |
| `upload` | `POST /api/v1/documents`、`POST /api/v1/documents/batch`、`/api/v1/documents/chunked/**`（POST、PUT） | 需认证 | — | IP 层 + 用户层 | 上传 |
| 缺省 | 其余全部路径与方法（含未知路径） | 需认证 | — | IP 层 + 用户层 | 标准 |

- [ ] 配置（`src/infrastructure/config/gateway.py`，`GatewayConfig`：`frozen dataclass` + `from_env()`，照 `RedisConfig`/`CompressionConfig` 的写法——解析失败或取值非正抛 `ConfigurationError`，不带抑制注释）。环境变量名沿用仓内「大写 + 域前缀」惯例：

| 环境变量 | 缺省值 | 含义 |
|----------|--------|------|
| `GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE` | `600` | IP 层：每分钟补充的令牌数 |
| `GATEWAY_RATE_LIMIT_IP_BURST` | `200` | IP 层：桶容量 |
| `GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE` | `20` | 认证端点层（登录、刷新，按客户端地址） |
| `GATEWAY_RATE_LIMIT_AUTH_BURST` | `10` | 认证端点层：桶容量 |
| `GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE` | `300` | 用户层（按认证主体） |
| `GATEWAY_RATE_LIMIT_USER_BURST` | `100` | 用户层：桶容量 |
| `GATEWAY_TRUSTED_PROXIES` | `127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16` | 可信代理的 CIDR 列表（逗号分隔，空串表示不信任任何转发头） |
| `GATEWAY_METRICS_ALLOWED_NETWORKS` | 同上 | 指标端点允许的来源网络 |
| `GATEWAY_MAX_BODY_BYTES` | `2097152` | 标准路由请求体上限 |
| `GATEWAY_MAX_BODY_BYTES_UPLOAD` | `104857600` | 上传路由请求体上限 |
| `GATEWAY_MAX_PATH_LENGTH` | `2048` | 路径长度上限 |
| `GATEWAY_HSTS_ENABLED` | `false` | 是否下发 HSTS（TLS 在边缘终止，由部署方显式开启） |
| `GATEWAY_DOCS_ENABLED` | `true` | 文档端点开关 |

- [ ] 认证配置新增两个键（`AuthConfig`）：`JWT_ISSUER`（缺省 `sisys`）、`JWT_AUDIENCE`（缺省 `sisys-api`），空串即校验失败；`.env.example` 认证段同步。新增受校验的加载函数 `load_auth_config()`（`from_env()` → `validate()` → 有错误即抛 `ConfigurationError`），组合根 `auth_service` 工厂改调它
- [ ] 交付面新增三个运行时变量：`SISYS_ENTRYPOINT_MODE`（镜像入口：缺省启动 REST，`placeholder` 启动占位服务）、`SISYS_HOST`（Linux 安装包的路由主机名，缺省 `sisys.local`）、`JWT_SECRET_KEY`（安装脚本生成，不少于 32 字符）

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
| `api_security_service`（既有，整改） | v1.0.0 → v2.0.0（方法集整体变更，按契约门禁的不兼容变更规则递增主版本） | `APISecurityServicePort`（`src/domain/ports/api_security_service.py`） | `APISecurityServiceImpl`（`src/infrastructure/security/api_security_service_impl.py`，新建——即现 PortSpec 已写明的 impl 路径） | SINGLETON | compliance-team（不变） | 网关准入决策：路由策略 → 路径校验 → 请求体上限 → 注入检测 → 匿名层限流 → 认证 → 用户层限流 → 角色路由 |
| `rate_limiter`（新增） | v1.0.0 | `RateLimiterPort`（`src/domain/ports/rate_limiter.py`） | `RedisTokenBucketRateLimiter`（`src/infrastructure/security/token_bucket_rate_limiter.py`） | SINGLETON | security-team | 令牌桶原子「校验并消费」；经 `redis_adapter` 的 `eval` 执行 |
| `injection_detector`（新增） | v1.0.0 | `InjectionDetectorPort`（`src/domain/ports/injection_detector.py`） | `RegexInjectionDetector`（`src/infrastructure/security/injection_detector_impl.py`） | SINGLETON | security-team | 高置信注入特征检测 |
| `auth_service`（既有，`composition_root.py:515-530`） | 不变（接口不变，实现增强） | `AuthServicePort` | `AuthServiceImpl`（既有；本 Story 改其组合根工厂——经 `load_auth_config()` 受校验加载——与 `JWTService` 的签发、校验） | SINGLETON | security-team | 网关经共享认证依赖消费；Story 91-3 对它的变更（会话记录等）不在本 Story 范围 |
| `redis_adapter`（既有，`:277-286`） | 不变 | `L1CachePort` | — | SINGLETON | — | 令牌桶脚本的执行通道 |
| `exception_metrics`（既有，`:911`） | 不变 | `ExceptionMetricsPort` | — | — | — | 网关拒绝事件计数（经共享错误响应构造） |

**设计规则 R1–R4 的落点**：R1 领域层统一抽象基础端口——`RateLimiterPort`、`InjectionDetectorPort` 与既有的 `AuthServicePort`、`L1CachePort`；R2 具体应用端口组合基础端口——`APISecurityServicePort` 的实现以构造注入组合两个基础端口（不采用继承：适配器只需 `evaluate` 一个入口，对外暴露基础端口的方法面没有消费方）；R3 基础设施层实现端口——上表三个实现类，限流后端与检测引擎可替换为同类技术的其他实现；R4 接口层适配——`ApiGatewayMiddleware` 负责 HTTP 与领域值对象的转换、拒绝响应与响应头的格式化，不含策略与算法。

**`APISecurityServicePort` 方法契约（v2.0.0）**

| 方法 | 语义 | 约束 |
|------|------|------|
| `async def evaluate(request: GatewayRequest, authenticate: TokenAuthenticator) -> GatewayDecision` | 对一个入口请求做完整准入判定 | `TokenAuthenticator = Callable[[str], Awaitable[TokenPayload]]`——由适配器从共享认证依赖的闭包提供；仅当路由策略要求认证时调用，且每个请求至多一次；`authenticate` 抛出的领域异常原样上抛（不包装、不吞）；拒绝一律 `raise` 领域异常（见「领域异常契约」）；全部通过返回 `GatewayDecision` |

- 阶段顺序是实现契约（Task 6 以调用顺序断言锁定）：路由策略判定 → 路径规范性 → 请求体上限 → 注入检测 → 匿名层限流（按路由层级取认证端点层或 IP 层）→ 认证 → 用户层限流 → 角色路由。纯计算的校验与检测先于任何存储往返；匿名层限流先于认证（身份不明的洪峰在认证之前被卸载）
- 健康检查规则豁免除「路由策略判定」外的全部阶段
- 透传规则不调用 `authenticate`

**`RateLimiterPort` 方法契约**

| 方法 | 语义 | 原子性要求 |
|------|------|------------|
| `async def acquire(bucket_key: str, policy: TokenBucketPolicy) -> RateLimitResult` | 从桶中消费一个令牌并返回剩余与重置信息 | **单次 Redis 往返**（Lua 脚本：读状态 → 按流逝时间补充 → 判定 → 扣减 → 写回，不可分割；禁止 Python 侧先读后写） |

- 返回值：`allowed`、`remaining`（向下取整）、`limit`（=容量）、`reset_at`（桶回满时刻，ISO 8601 UTC）、`retry_after_seconds`（拒绝时 ≥ 1，放行时 0）
- 时间：限流器以构造参数注入时钟（`clock: Callable[[], datetime]`，缺省本机 UTC），脚本内的时间由调用方传入——与 Story 91-3「脚本内时间由调用方传入」同口径；脚本对流逝时间取 `max(0, now − last)`，保证时钟回拨不产生负补充
- 键：`build_key("gateway_ratelimit", "<层级>:<身份>")`（如 `sisys:gateway_ratelimit:user:<uuid>`、`sisys:gateway_ratelimit:ip:<地址>`、`sisys:gateway_ratelimit:auth:<地址>`）；过期时间 = `ceil(容量 ÷ 补充速率) + 1` 秒
- 存储不可达：原异常上抛，由 `APISecurityServiceImpl` 转为 `ServiceUnavailableError`

**`InjectionDetectorPort` 方法契约**：`async def inspect(targets: tuple[str, ...]) -> InjectionDetectionResult`——对每个目标串匹配高置信特征，首个命中即返回 `detected=True` 与 `injection_type`（`sql`/`xss`/`command`/`path_traversal`）；`original_input` 截断至 200 字符（日志注入与体积防护）；检出即拒，不做清洗放行（`sanitized_input` 置空）。

#### 领域异常契约 (Domain Exception Contract)

> **原则**：异常是领域契约的一部分。本 Story 新增/修改的领域异常必须在 Task 0 中完成设计，禁止在实现 Task 中临时定义。
> **适用范围：** 本清单仅针对定义在 `src/domain/exceptions/` 下、继承自 `DomainError`（别名 `BaseException`）的**领域异常**。
> **不在本清单范围：** FastAPI/Pydantic 框架原生异常、第三方 SDK 原始异常（由 `ErrorMapper` 映射）。
> **禁止 `raise ValueError`：** 所有验证失败均使用领域异常体系。
> 完整检查清单与全量异常分类详见 [`sisys-uni-exception-design.md §3.12`](../../../docs/architecture/sisys-uni-exception-design.md#312-异常注册检查清单)。

- [ ] 归属模块与基类 — 新增子域 `gateway`（编码范围 500–509）；基类按语义选 `BusinessException`——网关拒绝是「调用方的请求不被接受」，不是基础设施故障：

| 异常 | code | 父类 | HTTP | 触发场景（本 Story） | `context` |
|------|------|------|------|----------------------|-----------|
| `GatewayError` | `EXCEPTION_500` | `BusinessException` | 400 | 网关拒绝的兜底父类（不直接抛出） | — |
| `GatewayRateLimitedError` | `EXCEPTION_501` | `GatewayError` | 429 | 超出令牌桶配额 | `tier`、`limit`、`retry_after` |
| `GatewayMalformedRequestError` | `EXCEPTION_502` | `GatewayError` | 400 | 路径不规范或超长 | `stage="path_validation"` |
| `GatewayInjectionDetectedError` | `EXCEPTION_503` | `GatewayError` | 403 | 注入特征命中 | `stage="injection_detection"` |
| `GatewayPayloadTooLargeError` | `EXCEPTION_504` | `GatewayError` | 413 | 请求体超过路由层级上限 | `stage="body_size_limit"`、`limit` |

复用的既有异常（不新增同义异常）：

| 场景 | 异常（既有） | HTTP | `context` |
|------|--------------|------|-----------|
| 网关认证失败（由共享认证依赖抛出） | `AuthenticationError`（`EXCEPTION_205`，`business_exceptions.py:45`） | 401 | 由认证依赖决定 |
| 角色路由拒绝、指标端点来源网络拒绝 | `PermissionDeniedError`（`EXCEPTION_204`，`:38`） | 403 | `stage="role_routing"` / `"metrics_source_network"` |
| 限流存储不可达 | `ServiceUnavailableError`（`EXCEPTION_303`，`external_exceptions.py:48`） | 503 | `component="rate_limiter_store"` |
| 文档端点已关闭 | `NotFoundError`（`EXCEPTION_202`，`business_exceptions.py:24`） | 404 | — |
| 配置项非法、路由表非法、认证配置不完整（启动期） | `ConfigurationError`（`EXCEPTION_101`） | — | 全部错误项 |
| 值对象不变量违例 | `EntityValidationError`（`EXCEPTION_242`） | — | — |

- [ ] 唯一编码分配 — `5xx` 段当前全空（已占用至 `EXCEPTION_495`，`_code_ranges.py:219` 之前无 500 段条目）；开段先例见 `_code_ranges.py:133-135`、`:170-175`；实现后运行 `grep -rn "EXCEPTION_5[0-9][0-9]" src/domain/exceptions/` 确认仅上述五类
- [ ] 构造器参数设计 — `context` 键固定为上表取值；网关异常不携带令牌、凭证或完整请求头
- [ ] 消息安全性审查 — 默认消息面向调用方（"Too many requests"、"Malformed request path"、"Request blocked by security policy"、"Request body too large"）；注入检出的命中规则与证据片段只进日志，不进响应
- [ ] 编码注册 — `_code_ranges.py` 的 `CODE_RANGES` 增 `"gateway": (500, 509)`、`_CLASS_TO_SUBDOMAIN` 登记五类；`tests/unit/domain/exceptions/test_code_ranges.py:125-166` 的 `allowed_child_parent_subdomains` 增 `("gateway", "business")`；同步 `sisys-uni-exception-design.md` §3.3.2 编码分配表、§3.7 错误码注册表与 §3.12 A1 的模块清单
- [ ] 导出完整性 — 模块 `__all__` + 包 `__init__.py` 导入与归类 + `EXCEPTION_HTTP_MAP` 五条显式映射；`tests/unit/interfaces/api/test_exception_handlers.py:227-394` 的 `expected_types` 精确集合同步
- [ ] 测试覆盖 — 构造/`to_dict()`/HTTP 映射/编码唯一性 + 子域范围测试全部通过：
    - `poetry run pytest tests/unit/domain/exceptions/ -v`（含 `test_error_code_uniqueness.py` + `test_code_ranges.py`）
    - `poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`
- [ ] BDD 验收场景 — 异常路径的 Gherkin 场景纳入 Edge Cases（见下方「验收标准 Gherkin」）

#### API 契约 (API Contract)
- [ ] 遵循 OpenAPI 标准的 API 契约定义位于 `docs/api/openapi.yaml`
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_api_gateway.py`）
- [ ] API 版本管理正确（`/api/v1/[resource]`）
- [ ] 不新增 path/operation（遵守 7-2 的约束性声明「7-3 Gateway 不扩契约」，`stories/7-2-rest-api-interface.md:260`）；新增 `components.responses`：`RateLimited`（429）、`PayloadTooLarge`（413）、`GatewayForbidden`（403，注入拦截）、`GatewayBadRequest`（400，路径不规范），响应体均引用既有的 `ErrorResponse`（`openapi.yaml:2752`）；`info.description` 增「网关统一入口」说明段（四项能力、透传面、429 与 `Retry-After`、`X-RateLimit-*` 的含义）
- [ ] 不逐操作挂 429/413 响应引用——60 个受保护操作逐一改写收益低且扰动既有对账用例，登记 OD-5
- [ ] `Bearer` 安全方案（`openapi.yaml:3454-3458`）的描述补充令牌形态（访问令牌 `typ=at+jwt`，携带并校验签发者与受众）；`OAuth2` 方案不动（授权码流程未实现，归宿 OD-5）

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

> 本 Story 的落点：三个值对象、路由策略模型、三个端口 Protocol 与网关异常族在 **domain**；限流器、注入检测器、网关服务三个实现与配置在 **infrastructure**；网关中间件、认证上下文、认证依赖复用分支与错误响应构造在 **interfaces**；挂载与接线在 **entrypoints** 与组合根。`src/application/` 零改动（网关准入是无业务状态的入口决策，不设用例类）。

#### 验收标准 Gherkin (Acceptance Tests)
- [ ] 功能测试文件：`tests/acceptance/test_acceptance_api_gateway.feature`
- [ ] 步骤实现文件：`tests/acceptance/test_acceptance_api_gateway.py`
- [ ] 业务方评审通过
- [ ] 所有场景覆盖（Happy Path + Edge Cases）

**验收场景（28 个：26 个功能与异常场景 + 2 个收尾场景；场景名为中文，逐字用于绑定）**

| 场景名（中文，逐字用于绑定） | 类型 | 对应 AC | 说明 |
|------------------------------|------|---------|------|
| 未携带令牌请求受保护端点被网关拒绝 | Happy Path | AC-1 | 401 + `EXCEPTION_205` + `WWW-Authenticate`/`X-Error-Code`/`X-Request-ID` |
| 未知路径未认证被拒而已认证交由应用处理 | Edge | AC-1 | `/api/v1/not-exist`：无令牌 401；有令牌 404（应用的 404 语义保留） |
| 登录刷新登出与存活探测经网关透传 | Happy Path | AC-1 | 透传面逐个可达：登录 200、刷新 200、登出 204、健康 200 |
| 登录换取令牌经网关访问受保护端点 | Happy Path | AC-2 | `GET /api/v1/auth/me` 200 且返回当前用户 |
| 伪造与过期令牌被网关拒绝 | Edge | AC-2 | 篡改签名、过期令牌各一次 → 401 |
| 登出后令牌经网关同样失效 | Edge | AC-2 | 登出 → 同一令牌 401（应用侧吊销经认证服务生效） |
| 透传端点携带无效令牌仍交由应用处理 | Edge | AC-2 | 登录端点带伪造 Bearer → 仍 200 |
| 普通用户访问管理面被网关拒绝 | Happy Path | AC-3 | 5 个审计操作 + 5 个角色写操作 → 403 + `EXCEPTION_204` |
| 管理员用户访问管理面被放行 | Happy Path | AC-3 | 审计读端点与角色读端点 2xx |
| 超出配额的请求被限流并返回重试信息 | Happy Path | AC-4 | 用户层配额 5：8 次请求，5 次 2xx、3 次 429；429 带 `Retry-After` 与 `X-RateLimit-*` |
| 并发百次请求恰放行配额数 | Edge | AC-4 | 用户层配额 20：`asyncio.gather` 100 路并发，恰 20 个 2xx、80 个 429 |
| 更换客户端可控头不能绕过限流 | Edge | AC-4 | 轮换 `X-Tenant-ID`、`User-Agent`、来源地址 → 用户层配额仍然生效（PT-15） |
| 登录端点按更严配额限流 | Edge | AC-4 | 认证端点层配额 3：以无效刷新令牌请求刷新端点 4 次，前 3 次到达应用、第 4 次 429（不产生登录失败审计行、不触发账户锁定） |
| 存活探测不受限流影响 | Edge | AC-4 | 同一来源的 IP 桶打满后健康检查仍 200 |
| 注入特征请求被网关拦截 | Happy Path | AC-5 | SQL 注入、XSS、路径穿越、命令替换各一 → 403 + `EXCEPTION_503` |
| 合法业务请求不被注入检测误拦 | Happy Path | AC-5 | 含中文、Markdown 符号、UUID 的查询串与路径正常到达应用 |
| 不规范路径被网关拒绝 | Edge | AC-5 | 编码点段、空字节、超长路径 → 400 + `EXCEPTION_502` |
| 超过上限的请求体被网关拒绝 | Edge | AC-5 | 标准路由 3 MiB 请求体 → 413 + `EXCEPTION_504` |
| 可信代理解析决定客户端身份 | Edge | AC-6 | 缺省可信网段：不同来源地址各自独立计数；可信网段置空：转发头被忽略、请求落在同一桶 |
| 响应携带安全头与请求标识 | Happy Path | AC-6 | 放行响应与各拒绝响应的安全头逐项断言 |
| 指标端点仅限内网来源 | Edge | AC-6 | 内网来源 200；TEST-NET-3 来源 403 |
| 文档端点随开关启停 | Edge | AC-6 | 开启时 `/openapi.json` 200；关闭时三个文档路径 404 |
| 限流存储不可达时除存活探测外一律拒绝 | Edge | AC-7 | Redis 指向本机未监听端口后重建应用：受保护路径 503 + `EXCEPTION_303`，健康检查 200 |
| 百并发已认证请求全部成功 | Happy Path | AC-8 | 用户层配额不低于 100：100 路并发全部 200 |
| 访问令牌携带签发者与受众且被校验 | Happy Path | AC-10 | 真实登录后解码访问令牌（不验签解码，仅读 claims 与头）：`iss`、`aud`、`typ=at+jwt` 逐一断言；以另一受众签发的令牌访问受保护端点 → 401 |
| 认证配置不完整时应用拒绝启动 | Edge | AC-10 | 以 `monkeypatch.delenv` 清空 `JWT_SECRET_KEY` 并清 resolver 缓存后 `create_app()` 抛 `ConfigurationError`（`EXCEPTION_101`）；还原并清缓存后正常 |
| 源码交付完成清单确认 | 收尾 | 全部 | 新增（Task 12） |
| 测试交付完成清单确认 | 收尾 | 全部 | 新增（Task 12） |

**验收测试编写规范（R6：形式严格对齐 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 与 `.py`）**
- feature 文件：首行 `# language: zh-CN`；`功能:` + 三行「作为 / 我想要 / 以便」；`背景:`；按 AC 分节，用 `# ====` 横幅注释加 `# AC-n: 标题`；场景标题为中文短句，不带 AC 前缀；步骤文本为纯中文业务语言，无引号字面量、无参数化
- 步骤绑定：只用 `@scenario("test_acceptance_api_gateway.feature", "场景名")` 显式绑定（与模板一致），禁用 `scenarios()`——同文件两者并存会使每个场景被收集并执行两遍；加一条对账用例「feature 场景数 == `@scenario` 绑定数」（模板自身 feature 写了 30 个场景而 `.py` 只绑定 17 个——只取其形，不取其瑕）
- 步骤实现：所有步骤写真实断言，禁止 `pass` 占位、禁止只把条件字符串写进上下文；状态码写成独立步骤（如 `@then("响应状态码为 429")`），错误体断言 `error` 下的 `code`/`message`/`context` 三字段与 `request_id`
- 事件循环与清理：沿用 7-2 REST 验收的纪律——文件级共享事件循环（`tests/acceptance/test_acceptance_rest_api.py:60-68`）、setup/teardown 双清 resolver 缓存（`:71-89`）、`context` 夹具与「清理登记先于断言」的逆序清理链（`:92-138`）。这些是模块私有函数，照写最小必要子集，不改 7-2 既有文件
- HTTP 调用：`httpx.AsyncClient` + `ASGITransport`（`:435-457` 的 `_http` 先例），不使用 `TestClient`
- 真实服务：应用经 `create_app()` 全量装配（`:460` 的 `_real_app` 先例）；令牌经真实登录取得（直建用户行 → `POST /api/v1/auth/login`）；Redis、PG 不可达时 `pytest.skip()` 动态跳过；全程不使用替身
- 配额与身份隔离：以 `monkeypatch.setenv` 设紧配额后重建应用（重建前清 resolver 缓存，使网关服务单例按新配置重建）；每个场景在 `X-Forwarded-For` 里带一个 `203.0.113.0/24`（TEST-NET-3）内的唯一地址（回环对端属可信代理缺省，转发头被采信）——各场景的 IP 桶互不相干，全量并行与 cr.yaml 双进程形态下不互撞；收尾按精确键名删除本场景的限流键，禁止模式删除
- 测试用户：普通用户与 admin 用户均建真实用户行与角色分配，收尾定向删除；不使用「直签令牌」形态（Story 91-3 落地后无会话的直签令牌会 401）

**BDD 步骤实现约束：**
- 步骤函数使用 `event_loop.run_until_complete()` 运行 async 测试
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- **Edge Cases 必须包含异常路径** — 每个资源端点的 Gherkin 场景至少覆盖：资源不存在（404）、权限不足（403）、资源冲突（409），响应体验证 `error.code` + `error.message` + `request_id`。本 Story 不新增资源端点：404 语义由「未知路径已认证交由应用」场景覆盖，403 由角色路由与注入拦截场景覆盖；网关的 8 类出口（放行、401、403 角色、403 注入、400、413、429、503）各有端到端场景

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕
- [ ] Gherkin 验收测试已编写，运行确认失败（红阶段验证——新场景因行为未实现而红；不得因 ImportError 连坐）
- [ ] 规范文档通过人工评审或自动化校验
- [ ] **链路接线断言清单**已定义（Epic 4 回顾行动项 7.1-1）——逐项列出并在 Task 11 以测试锁定：

| 组件 | 接线断言 |
|------|----------|
| `rate_limiter`、`injection_detector` | 组合根 `register_port` 注册；`resolve()` 返回实现类实例，限流器持有 SINGLETON `redis_adapter` |
| `api_security_service` | 注册块（`composition_root.py:791-800`）版本 v2.0.0、lambda 工厂注入两个基础端口与 `GatewayConfig`；`resolve()` 成功——幽灵端口清零 |
| 网关中间件 | `api_app.py` 在 `:66` 与 `:67` 之间挂载；`app.user_middleware` 层序 ExceptionContext → ApiGateway → Session；接线函数返回时不触发 resolve（`create_app()` 在 bootstrap 之前可调用） |
| 认证结果复用 | `auth.py` 的 `get_current_user` 复用分支（`auth.py:194-195` 之后）；`test_auth_dependency.py` 既有用例零改动 |
| 错误响应构造 | `build_domain_error_response` 被 `ExceptionHandlers._handle_exception` 与网关中间件共同使用 |
| 拒绝指标 | 网关拒绝经 `exception_metrics.record_exception` 计数（以 `AsyncMock(spec=ExceptionMetricsPort)` 做行为断言） |
| 测试环境缺省 | pytest 进程内 `GatewayConfig.from_env()` 的三层配额为宽松值（回归锁） |
| `auth_service` 配置校验 | 组合根工厂经 `load_auth_config()` 构造（不再直接 `AuthConfig.from_env()`）；清空密钥后解析即抛 `ConfigurationError`（Task 8、Task 11） |
| 镜像入口与 k3s 过渡 | `scripts/entrypoint.sh` 三条启动路径；`base/deployment.yaml` 含 `SISYS_ENTRYPOINT_MODE=placeholder` 与移除触发条件注释（Task 9） |
| Linux 安装包运行契约 | compose 应用环境变量键集合 == 映射表；RabbitMQ 服务与 `depends_on`；路由标签 `websecure` + `tls`；应用服务无宿主端口映射（Task 10） |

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
| **TDD 单元测试** | 网关异常族 | 构造/默认消息/`context`/`to_dict()`；HTTP 映射；`Retry-After` 通用规则；共享错误响应构造对既有异常逐字段零变化 | `tests/unit/domain/exceptions/test_gateway_exceptions.py`、`tests/unit/interfaces/api/test_exception_handlers.py` | Task 1 |
| **TDD 单元测试** | 值对象与路由策略 | `GatewayRequest`/`TokenBucketPolicy` 校验；既有两个结果值对象；规则优先级、缺省规则、构造期校验 | `tests/unit/domain/value_objects/test_gateway_request.py`、`test_token_bucket_policy.py`、`test_api_security_result.py`、`tests/unit/domain/services/test_gateway_route_policy.py` | Task 2 |
| **TDD 单元测试** | 配置 | 13 个环境变量的解析、缺省值与非法取值；pytest 进程宽松缺省回归锁 | `tests/unit/infrastructure/config/test_gateway_config.py` | Task 3 |
| **TDD 单元测试** | 令牌桶限流器 | 令牌桶语义（容量、补充、拒绝时的 `retry_after`）、时钟注入与回拨钳制、键名与过期时间、存储异常上抛；Lua 经 fakeredis（`lupa` 已在依赖中）执行 | `tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py` | Task 4 |
| **TDD 单元测试** | 注入检测器 | 良性语料零误报、恶意语料必检、证据截断 | `tests/unit/infrastructure/security/test_injection_detector.py` | Task 5 |
| **TDD 单元测试** | 网关服务 | 八阶段顺序与各阶段拒绝、健康豁免、透传不认证、`authenticate` 恰一次、领域异常透传、存储不可达转 503、分层键、角色路由（基础端口以 `AsyncMock(spec=...)` 替身） | `tests/unit/infrastructure/security/test_api_security_service.py` | Task 6 |
| **TDD 单元测试** | 认证上下文与认证依赖 | 发布/复用/令牌一致性/请求结束还原；复用分支 | `tests/unit/interfaces/api/test_auth_context.py`、`test_auth_dependency.py` | Task 7 |
| **TDD 单元测试** | 网关中间件 | Bearer 提取、可信代理解析、检视目标构造、八类出口的响应与头、CSP 豁免、HSTS 开关、非领域异常的 500 形态、不读取请求体 | `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` | Task 7 |
| **TDD 验收测试** | Gherkin 场景 | 业务价值验收 | `test_acceptance_api_gateway.feature` | Task 0 |
| **TDD 验收测试** | BDD 步骤实现 | 步骤函数实现 | `test_acceptance_api_gateway.py` | Task 0 |
| **TDD 验收测试** | 收尾验收场景 | `src` 与测试目录完成清单最终确认 | `test_acceptance_api_gateway.feature` | Task 12 |
| **TDD 验收测试** | 收尾 BDD 步骤实现 | 完成清单断言与步骤函数 | `test_acceptance_api_gateway.py` | Task 12 |
| **TDD 契约测试** | API 契约 / openapi 接口 | yaml 校验、组件级响应、运行时错误体与响应头 | `tests/contracts/test_api_contract_api_gateway.py` | Task 0、Task 7 |
| **TDD 契约测试** | 端口契约 / 接口抽象 / registry / resolver / contract gate | 三端口五维断言；`api_security_service` 契约变更经契约门禁 | `tests/contracts/test_port_contract_api_gateway.py` | Task 0、Task 4、Task 6 |
| **TDD 领域异常测试** | `src/domain/exceptions/` | 构造/属性/`to_dict()` 序列化/cause 链 | `tests/unit/domain/exceptions/test_gateway_exceptions.py` | Task 1 |
| **TDD 领域异常测试** | `src/interfaces/api/exception_handlers.py` | HTTP 映射/状态码/响应结构/响应头 | `tests/unit/interfaces/api/test_exception_handlers.py` | Task 1 |
| **TDD 领域异常测试** | 编码唯一性 | 所有异常类 `code` 无碰撞（自动反射扫描） | `tests/unit/domain/exceptions/test_error_code_uniqueness.py` | Task 1 |
| **TDD 领域异常测试** | 编码子域范围 | 子域范围/继承链一致性/预留保护/注册覆盖 | `tests/unit/domain/exceptions/test_code_ranges.py` | Task 1 |
| **TDD 单元测试** | 认证配置与令牌声明 | 受校验加载函数、组合根接线 fail-fast、两个新配置键、签发 claims 与头、四类令牌被拒 | `tests/unit/infrastructure/config/test_auth_config.py`、`tests/unit/infrastructure/security/test_jwt_service.py` | Task 8 |
| **TDD 单元测试** | 镜像入口脚本与 Dockerfile | 三条启动路径的行为断言、`bash -n`、用户/端口/健康检查的文本断言 | `tests/unit/infrastructure/config/test_app_image_entrypoint.py`、`test_app_image_dockerfile.py` | Task 9 |
| **TDD 单元测试（配置断言）** | k3s 清单口径 | 探针与指标路径（同运行时路由表对账）、占位模式环境变量、overlay 渲染 | `tests/unit/infrastructure/config/test_k8s_config.py`（扩展） | Task 9 |
| **TDD 单元测试（配置断言）** | Linux 安装包 | compose 环境变量映射、RabbitMQ、Traefik 标签与静态配置、安装与验证脚本的文本断言、`bash -n` | `tests/unit/infrastructure/config/test_delivery_linux_installer.py` | Task 10 |
| **实机验收（不在四目录回归内）** | Linux 安装包经 Traefik 可达 | AC-12 的实机验收清单 | 实机留痕记入 Story | Task 10 |
| **SDD 架构验证** | 六边形架构约束 | 分层与禁 import、认证入口单一、幽灵端口清零、路由策略对账、中间件层序 | `tests/unit/architecture/test_arch_api_gateway.py` | Task 11 |
| **集成测试** | 令牌桶真实 Redis | 并发原子性（200 路恰 50 放行）、键过期、存储不可达 | `tests/integration/test_integration_api_gateway.py` | Task 4 |
| **集成测试** | 网关真实链 | `create_app()` 全量装配下的 429/503 端到端；入口链时延与百并发 | `tests/integration/test_integration_api_gateway.py` | Task 7、Task 12 |
| **集成测试** | 中间件接线 | 请求经三层中间件链、层序断言 | `tests/integration/test_session_middleware_wiring.py`（既有文件） | Task 7 |

> epics 名义测试文件 ↔ 实际落位：`tests/unit/interfaces/test_api_gateway.py` → 按组件拆入上表单元测试文件（主要面在 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`）；`tests/integration/test_api_gateway_integration.py` → `tests/integration/test_integration_api_gateway.py`；`tests/e2e/test_api_gateway_e2e.py` → 端到端语义由验收承载（`tests/e2e/` 为预留目录）。文件名一律功能性命名，不含故事编号（登记 OD-2）。
> 随实现删除的用例：`tests/contracts/test_port_contract_equilibrium.py:169-202` 的 `TestAPISecurityServicePort`（其 `REQUIRED_METHODS` 四方法在 v2.0.0 中全部不存在）——迁入新契约文件并改为硬断言，不得保留静默返回。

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
- [ ] **关键路径覆盖率 100%**（`evaluate` 八阶段的全部拒绝与放行分支、Lua 脚本的全部返回分支、`JWTService.verify_token` 的四类拒绝分支）
- [ ] **验收出口覆盖 100%**：网关 8 类出口各有端到端场景（epics「E2E 测试覆盖率≥80%」的落地口径）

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
- Redis 限流键按测试自产身份精确删除（`sisys:gateway_ratelimit:<层级>:<身份>`，身份为场景唯一的 TEST-NET-3 地址或测试用户 ID）；不使用模式删除
- 测试进程缺省配额宽松（`tests/environments.py`，`os.environ.setdefault`）；网关专项用例以 `monkeypatch.setenv` 设紧配额，重建应用前清 resolver 缓存
- 客户端地址隔离：`X-Forwarded-For` 取 `203.0.113.0/24`（TEST-NET-3）内每场景唯一地址——httpx ASGI 传输的对端 `127.0.0.1` 属可信代理缺省，转发头被采信
- 时钟经限流器构造参数注入——令牌补充用例不得依赖真实等待
- 网关专项集成/验收若自建数据库引擎，须在用例的事件循环上 dispose；不对全局计数或全库聚合做等值断言（cr.yaml 交叉并行回归的教训）
- 时延门禁按 `SISYS_TEST_PARALLELISM` 缩放（先例：`tests/integration/test_integration_traceability_tree.py:42-46`）
- 入口脚本的占位模式行为测试在空闲回环端口上起子进程，收尾终止并等待退出；模式取值以子进程环境变量传入，不修改进程级环境
- 镜像、k3s 清单与安装包的静态断言只读仓库文件，不触达 Docker 与集群；`kubectl kustomize` 渲染在本机无 `kubectl` 时 `pytest.skip()`
- 组合根接线 fail-fast 的用例以 `monkeypatch.delenv` 清空密钥并在用例内清 resolver 缓存；还原后再次清缓存——避免带病单例污染同 worker 的后续用例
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
| AC-1 | 统一入口默认拒绝（路径/方法路由） | Task 0、Task 2、Task 6、Task 7、Task 11 | 0.1-0.2 规范与路由表；2.5-2.8 缺省路由表；6.1-6.4 策略判定；7.13-7.16 中间件挂载；11.4 透传面对账 | `test_gateway_route_policy.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py`、`test_arch_api_gateway.py` |
| AC-2 | 统一认证（单点、每请求一次校验） | Task 6、Task 7 | 6.1-6.4 认证阶段；7.1-7.4 认证上下文发布与复用 | `test_api_security_service.py`、`test_auth_context.py`、`test_auth_dependency.py` |
| AC-3 | 角色路由（粗粒度功能级授权） | Task 2、Task 6、Task 11 | 2.5-2.8 角色规则；6.5-6.8 角色判定；11.4 admin 门对账 | `test_gateway_route_policy.py`、`test_api_security_service.py`、`test_arch_api_gateway.py` |
| AC-4 | 分层令牌桶限流 | Task 0、Task 3、Task 4、Task 6、Task 7 | 0.6 配置键；3.1-3.4 配额配置；4.1-4.8 Lua 原子令牌桶；6.5-6.8 分层键与 429 上下文；7.9-7.12 限流头 | `test_token_bucket_rate_limiter.py`、`test_integration_api_gateway.py`、`test_api_gateway_middleware.py` |
| AC-5 | 请求校验与注入检测 | Task 5、Task 6、Task 7 | 5.1-5.4 特征检测；6.1-6.4 校验阶段；7.5-7.8 检视目标构造 | `test_injection_detector.py`、`test_api_security_service.py`、`test_api_gateway_middleware.py` |
| AC-6 | 客户端身份可信与安全响应头 | Task 3、Task 6、Task 7 | 3.1-3.4 可信代理配置；6.5-6.8 指标来源网络；7.5-7.8 可信代理解析；7.9-7.12 安全头 | `test_gateway_config.py`、`test_api_gateway_middleware.py` |
| AC-7 | 故障语义 | Task 1、Task 6、Task 7 | 1.5-1.8 共享错误响应构造；6.5-6.8 fail-closed；7.9-7.12 503 渲染 | `test_api_security_service.py`、`test_integration_api_gateway.py` |
| AC-8 | 性能与并发 | Task 12 | 12.1 入口链时延与百并发集成用例 | `test_integration_api_gateway.py` |
| AC-9 | 架构落档、契约与可观测性 | Task 0、Task 1、Task 11、Task 12 | 0.3-0.5 异常/OpenAPI/ADR-010；1.1-1.8 异常族与共享构造；11.1-11.7 守护测试；12.5-12.7 台账核销与留痕复核 | `test_port_contract_api_gateway.py`、`test_api_contract_api_gateway.py`、`test_gateway_exceptions.py`、`test_arch_api_gateway.py` |
| AC-10 | 令牌与密钥加固 | Task 0、Task 8 | 0.9 配置键规格；8.1-8.4 配置校验 fail-fast；8.5-8.8 签发者与受众配置；8.9-8.12 签发与校验 | `test_auth_config.py`、`test_jwt_service.py`、`test_acceptance_api_gateway.py` |
| AC-11 | 镜像入口与 k3s 清单口径 | Task 9、Task 11 | 9.1-9.4 入口脚本；9.5-9.8 Dockerfile；9.9-9.12 k3s 清单；11.5 接线断言复核 | `test_app_image_entrypoint.py`、`test_app_image_dockerfile.py`、`test_k8s_config.py` |
| AC-12 | Linux 安装包经 Traefik 可达 | Task 10 | 10.1-10.4 运行契约；10.5-10.8 Traefik 与 8080 收口；10.9-10.12 安装与验证脚本；10.13 实机验收 | `test_delivery_linux_installer.py`、实机留痕 |
| 全 AC | 收尾 | Task 12 | 12.2-12.4 收尾场景与全量回归 | `test_acceptance_api_gateway.py` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个 Task 必须独立完成 红→绿→重构 循环，禁止将测试编写推迟到单独 Task。
> 每个 Subtask 组内的 TDD 循环按领域粒度拆分。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** AC-1 ~ AC-12

> **目的：** 在进入代码实现前，明确 Schema、API 契约、端口契约、验收标准与六边形架构边界。这是 SDD 规范驱动的基础。

- [ ] Subtask 0.1: 定义值对象、路由策略模型、缺省路由表与配置字段（见「数据模型」）
- [ ] Subtask 0.2: 改写 `APISecurityServicePort`（v2.0.0，声明层）并新增 `RateLimiterPort`、`InjectionDetectorPort` 的 Protocol 与方法契约；经契约门禁判定 `api_security_service` 为不兼容变更并递增主版本；新建 `tests/contracts/test_port_contract_api_gateway.py`（红——失败原因为实现缺失）
- [ ] Subtask 0.3: 定义网关异常族与 HTTP 映射（见「领域异常契约」）；异常类在 Task 1 实现
- [ ] Subtask 0.4: 创建/更新 `docs/api/openapi.yaml`（见「API 契约」）；新建 `tests/contracts/test_api_contract_api_gateway.py`（红）
- [ ] Subtask 0.5: 修订 `docs/architecture/architecture.md` ADR-010（L545-553）并同步附录索引（L3664-3669）。落档内容：①进程内网关与边缘反向代理的职责分层；②签发/验签分层（与 Story 91-3 Subtask 0.5 协同：后落地者在前者文本之上追加，不覆盖）；③密钥形态（DC-10）；④`GATEWAY_*` 配置字段与缺省值；⑤性能口径（入口链开销 P95<50ms，MVP）；⑥交付分层——镜像入口默认启动 REST、k3s 以显式占位模式过渡及其移除触发条件、Linux 安装包经 Traefik 暴露（默认自签证书）。同一文档内两处过期条目一并勘正：规划的四中间件文件（L2143-2148）由单条 `api_gateway.py` 承载、`error_middleware` 的职责已由统一异常处理器承担；`session_middleware.py` 实际位于 `src/interfaces/api/middleware/`（L2056-2058）
- [ ] Subtask 0.6: `.env.example` 补「API 网关」配置段（13 个 `GATEWAY_*` 键）与认证段的 `JWT_ISSUER`、`JWT_AUDIENCE`
- [ ] Subtask 0.7: 编写 Gherkin 验收测试（28 场景，见场景表）及 BDD 步骤实现；运行验收测试，确认失败（🔴 红阶段验证）
- [ ] Subtask 0.8: 前置留项核对与台账落档（`deferred-work.md`）：①`7-2-DF3`（L461）就地勘正——`equilibrium_security` 路由不消费 `APISecurityServicePort`，本 Story 只解除 `api_security_service` 一个幽灵端口（OD-12）；②`7-2-OD-8`（L467）归宿改判（OD-3）；③`7-2-DF15`（L479）中「`/docs` 无认证暴露」「CORS 零配置」两项的处置注记；④交付收口的范围边界登记（OD-6：Windows/macOS 安装包；OD-13：k3s 运行环境；OD-17：同族遗留）；⑤Story 7-2 `:84`「refresh/logout 弱形态收口归 7-3」的归宿改判注记（OD-8）；⑥「7-3 立项前置清单」（L515）逐条标注落档位置
- [ ] Subtask 0.9: 定义交付收口规格（见 Dev Notes「设计要点」）：镜像入口的三条启动路径与 `SISYS_ENTRYPOINT_MODE` 取值；Linux 安装包运行契约映射表；Traefik 配置集（路由、TLS、`ping`、Dashboard）；k3s 清单改动清单与占位模式的移除触发条件

**完成标准/Definition of Done:**
- [ ] 规范项全部定义完毕
- [ ] 验收测试运行失败（预期行为，红阶段确认）
- [ ] 三个端口的契约测试已编写并处于红（失败原因为实现缺失）；`api_security_service` 的契约变更经门禁判定并递增主版本

---

### Task 1: 网关异常族与共享错误响应构造 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-5、AC-7、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：网关异常族

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/exceptions/test_gateway_exceptions.py`（五类的 code、默认消息、自定义消息、`context`、`to_dict()` 结构）；`test_code_ranges.py` 补 `("gateway", "business")` 并断言五类落在 500–509；`test_exception_handlers.py` 的 `expected_types` 补五类并断言 429/400/403/413 映射 |
| 🟢 绿 | 新增 `src/domain/exceptions/gateway_exceptions.py`；`_code_ranges.py` 两处登记；包级导出；`EXCEPTION_HTTP_MAP` 五条 |
| 🟡 变异 | 把 `GatewayRateLimitedError` 的映射改回随父类的 400 → 429 用例必红；从 `_CLASS_TO_SUBDOMAIN` 删去一类 → 子域范围用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy`；三条红线自查零输出 |

- [ ] Subtask 1.1: 🔴 红 — 编写网关异常族失败测试
- [ ] Subtask 1.2: 🟢 绿 — 实现异常模块与四处登记
- [ ] Subtask 1.3: 🟡 变异 — 映射与登记的突变实证
- [ ] Subtask 1.4: 🔄 重构 — 导出归类收口

#### TDD 循环 B：共享错误响应构造

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_exception_handlers.py`：直接调用 `build_domain_error_response`——统一错误体结构、`X-Error-Code`、401 的 `WWW-Authenticate`、`context.retry_after` 为正整数且状态码为 429 时追加 `Retry-After`、`metrics.record_exception` 的调用；既有用例（响应逐字段断言）全部保持绿 |
| 🟢 绿 | 从 `_handle_exception`（`exception_handlers.py:390-460`）抽出模块级函数 `build_domain_error_response(exc, request_id, *, metrics=None)`，处理器改为调用它 |
| 🟡 变异 | 删除 `Retry-After` 通用规则 → 头断言必红；让处理器绕过共享函数自行构造 → 「处理器与网关共用构造」的调用断言必红 → 还原 |
| 🔄 重构 | 423 locked 分支保持原样（不在抽取范围）；运行 `ruff` + `mypy` |

- [ ] Subtask 1.5: 🔴 红 — 编写共享错误响应构造失败测试
- [ ] Subtask 1.6: 🟢 绿 — 抽取 `build_domain_error_response`
- [ ] Subtask 1.7: 🟡 变异 — `Retry-After` 与共用构造的突变实证
- [ ] Subtask 1.8: 🔄 重构 — 处理器收口

**完成标准/Definition of Done:**
- [ ] 五个异常类实现完成并经四处登记；共享错误响应构造抽取完成
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥90%（`gateway_exceptions.py`）与 ≥85%（`exception_handlers.py`）

---

### Task 2: 领域模型与路由策略表 — 含完整 TDD 循环

**关联 AC:** AC-1、AC-3

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：值对象

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_gateway_request.py`（合法构造；非法方法与非法 IP 抛 `EntityValidationError`；不可变）、`test_token_bucket_policy.py`（补充速率或容量非正即抛）、`test_api_security_result.py`（`RateLimitResult`、`InjectionDetectionResult` 的字段与缺省值） |
| 🟢 绿 | 实现 `GatewayRequest`、`TokenBucketPolicy`、`GatewayDecision`；移除 `AuthValidationResult` 及其导出（`src/domain/value_objects/__init__.py:8`、`:112`） |
| 🟡 变异 | 去掉 `client_ip` 校验 → 非法 IP 用例必红；把容量校验放宽为「非负」→ 容量为 0 的用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 2.1: 🔴 红 — 编写值对象失败测试
- [ ] Subtask 2.2: 🟢 绿 — 实现三个值对象
- [ ] Subtask 2.3: 🟡 变异 — 校验分支的突变实证
- [ ] Subtask 2.4: 🔄 重构 — 孤儿导出清理

#### TDD 循环 B：路由策略表

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/domain/services/test_gateway_route_policy.py`：缺省路由表逐规则命中（登录与刷新 → 透传/认证端点层；登出 → 透传/IP 层；健康 → 豁免；指标 → 透传 + 限来源网络；审计与角色写 → `admin`；上传路由 → 上传上限；文档三路径随开关；未知路径 → 需认证；角色读端点 → 仅认证；精确路径优先于前缀）与构造期校验（规则 ID 重复、同优先级重叠、非法层级 → `ConfigurationError`） |
| 🟢 绿 | 实现 `RouteRule`、`GatewayRouteTable` 与缺省路由表 |
| 🟡 变异 | 把缺省规则改为透传 → 「未知路径需认证」必红；把 `admin-roles` 的方法集扩到 GET → 「角色读端点仅认证」必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 2.5: 🔴 红 — 编写路由策略表失败测试
- [ ] Subtask 2.6: 🟢 绿 — 实现路由策略模型与缺省路由表
- [ ] Subtask 2.7: 🟡 变异 — 缺省规则与方法集的突变实证
- [ ] Subtask 2.8: 🔄 重构 — 规则声明收口

**完成标准/Definition of Done:**
- [ ] 值对象与路由策略模型全部实现
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥90%（领域层）

---

### Task 3: 网关配置 — 含完整 TDD 循环

**关联 AC:** AC-4、AC-6

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：`GatewayConfig`

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_gateway_config.py`（13 个键全部缺省时的取值；逐键覆盖；非正数、非法 CIDR、非法整数、非法布尔 → `ConfigurationError` 且消息指明键名；pytest 进程内三层配额为宽松值的回归锁） |
| 🟢 绿 | 实现 `GatewayConfig` 与 `from_env()`；`tests/environments.py` 的应用配置缺省段（`:718-721`）之后以 `os.environ.setdefault` 补三层配额的宽松缺省 |
| 🟡 变异 | 删除「取值必须为正」的校验 → 非正数用例必红；去掉测试环境缺省 → 回归锁必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 3.1: 🔴 红 — 编写配置解析与校验失败测试
- [ ] Subtask 3.2: 🟢 绿 — 实现 `GatewayConfig` 与测试环境缺省
- [ ] Subtask 3.3: 🟡 变异 — 校验与测试缺省的突变实证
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
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_token_bucket_rate_limiter.py`（fakeredis 执行 Lua：新桶连续 `acquire` 恰放行「容量」次；拒绝时 `retry_after_seconds ≥ 1`；放行时 `remaining` 逐次递减；`limit` 等于容量；`reset_at` 为 ISO 8601 UTC）与 `tests/integration/test_integration_api_gateway.py::TestTokenBucketAtomicity`（真实 Redis：同一桶 200 路并发 `acquire` 恰 50 次放行；清理登记先于断言） |
| 🟢 绿 | 实现 `RedisTokenBucketRateLimiter`（`RateLimiterPort` 的声明已在 Task 0）：单条 Lua 脚本经 `L1CachePort.eval` 执行 |
| 🟡 变异 | 把脚本拆成「先读后写」两次 `eval` → 并发集成用例必红；把判定改为「无令牌也放行」→ 单测必红 → 还原 |
| 🔄 重构 | 脚本常量与返回值解析收口；运行 `ruff` + `mypy` |

- [ ] Subtask 4.1: 🔴 红 — 编写令牌桶语义与并发原子性失败测试（单测 + 真实 Redis 集成）
- [ ] Subtask 4.2: 🟢 绿 — 实现限流器与 Lua 脚本
- [ ] Subtask 4.3: 🟡 变异 — 「先读后写」突变实证
- [ ] Subtask 4.4: 🔄 重构 — 脚本收口

#### TDD 循环 B：过期时间、时钟与存储异常

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写单测（键名经 `build_key` 构造；过期时间为 `ceil(容量 ÷ 补充速率) + 1` 秒；时钟前推后令牌按速率补充且不超过容量；时钟回拨时补充量为 0 且已存时间戳不被改小）与集成用例（以指向不可达端点的真实客户端调用 → 连接异常原样上抛） |
| 🟢 绿 | 实现键名、过期时间与时钟注入 |
| 🟡 变异 | 去掉 `max(0, …)` 钳制 → 回拨用例必红；去掉过期时间 → 键过期用例必红 → 还原 |
| 🔄 重构 | 组合根注册 `rate_limiter`（lambda 工厂注入 `redis_adapter`）；端口契约测试该端口转绿 |

- [ ] Subtask 4.5: 🔴 红 — 编写过期时间与时钟失败测试
- [ ] Subtask 4.6: 🟢 绿 — 实现键名、过期时间与时钟注入
- [ ] Subtask 4.7: 🟡 变异 — 回拨钳制突变实证
- [ ] Subtask 4.8: 🔄 重构 — 组合根注册

**完成标准/Definition of Done:**
- [ ] `RedisTokenBucketRateLimiter` 实现完成并经组合根注册
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥85%（Lua 脚本的全部返回分支）

---

### Task 5: 注入检测基础端口与正则实现 — 含完整 TDD 循环

**关联 AC:** AC-5、AC-9

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：高置信特征检测

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_injection_detector.py`：良性语料（UUID 路径、ISO 8601 时间、含 `#`/`--`/反引号/下划线/百分号的中文查询串、base64url 片段、常见浏览器 User-Agent）零检出；恶意语料四类各至少 3 条（`' OR 1=1`、`UNION SELECT`、`<script>`、`onerror=`、`javascript:`、`$(...)`、反引号命令、`../` 及其单/双重编码变体，含大小写混淆）必检出且 `injection_type` 正确；超长输入的证据截断至 200 字符 |
| 🟢 绿 | 实现 `RegexInjectionDetector`（特征集为类常量，逐类可辨识） |
| 🟡 变异 | 把 SQL 特征放宽为「含 `--` 即命中」→ 良性语料必红；删除路径穿越的编码变体特征 → 恶意语料必红 → 还原 |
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
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_api_security_service.py`（替身：`AsyncMock(spec=RateLimiterPort)`、`AsyncMock(spec=InjectionDetectorPort)`、可编程的 `authenticate`）：①八阶段调用顺序；②透传规则不调用 `authenticate`；③健康规则豁免全部检查且不触达任何基础端口；④路径不规范 → `GatewayMalformedRequestError`，请求体超限 → `GatewayPayloadTooLargeError`（两者先于限流与认证），注入命中 → `GatewayInjectionDetectedError`；⑤要求认证的路由 `authenticate` 恰调用一次，其抛出的 `AuthenticationError` 对象原样上抛（同一性断言）；⑥角色不足 → `PermissionDeniedError`（`context.stage="role_routing"`）；⑦缺省规则对未知路径要求认证 |
| 🟢 绿 | 实现 `APISecurityServiceImpl.evaluate` |
| 🟡 变异 | 交换「匿名层限流」与「认证」的顺序 → 顺序用例必红；透传规则也调用 `authenticate` → 用例必红；把 `authenticate` 抛出的异常重新包装 → 同一性断言必红 → 还原 |
| 🔄 重构 | 各阶段收口为职责单一的私有方法；运行 `ruff` + `mypy` |

- [ ] Subtask 6.1: 🔴 红 — 编写阶段编排与各阶段拒绝失败测试
- [ ] Subtask 6.2: 🟢 绿 — 实现 `evaluate` 的阶段编排
- [ ] Subtask 6.3: 🟡 变异 — 阶段顺序与异常透传的突变实证
- [ ] Subtask 6.4: 🔄 重构 — 阶段方法收口

#### TDD 循环 B：分层限流与故障语义

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件：①三层桶键（`ip:<地址>`、`auth:<地址>`、`user:<用户标识>`）与配额取自 `GatewayConfig`；②限流拒绝 → `GatewayRateLimitedError`（`context` 含 `tier`、`limit`、`retry_after`）；③`GatewayDecision.rate` 已认证取用户层、匿名取匿名层、健康豁免为 None；④同一用户自两个来源地址请求 → 用户层桶键相同（按 `principal.user_id`，与客户端地址及请求头无关）；⑤限流器抛连接异常 → `ServiceUnavailableError`（`context.component="rate_limiter_store"`）；⑥指标端点来源网络拒绝 → `PermissionDeniedError`（`context.stage="metrics_source_network"`）；⑦文档开关关闭 → `NotFoundError` |
| 🟢 绿 | 实现分层限流、故障转换、来源网络与文档开关判定 |
| 🟡 变异 | 吞掉限流器的存储异常并放行 → fail-closed 用例必红；把用户层键改为取自客户端地址 → 「同一用户跨来源共享桶」用例必红 → 还原 |
| 🔄 重构 | 组合根 `api_security_service` 注册改 lambda 工厂（注入两个基础端口与 `GatewayConfig`）、版本 v2.0.0；端口契约测试转绿 |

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
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_auth_context.py`（发布后按同一令牌取回同一对象；令牌不一致取不回；未发布取不回；还原后取不回）；扩展 `test_auth_dependency.py`（已发布且令牌一致 → 直接返回、认证服务零调用；令牌不一致 → 走认证服务——既有用例零改动） |
| 🟢 绿 | 新增 `src/interfaces/api/auth_context.py`（请求级 `ContextVar` 与发布/复用/还原三个函数）；`auth.py` 的 `get_current_user` 在空令牌检查（`:194-195`）之后增加复用分支 |
| 🟡 变异 | 去掉复用分支的令牌一致性比较 → 「令牌不一致走认证服务」必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 7.1: 🔴 红 — 编写认证上下文失败测试
- [ ] Subtask 7.2: 🟢 绿 — 实现认证上下文与复用分支
- [ ] Subtask 7.3: 🟡 变异 — 令牌一致性比较的突变实证
- [ ] Subtask 7.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：HTTP 适配

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`（网关服务用 `AsyncMock(spec=APISecurityServicePort)`；以 `Starlette()` 裸应用 + 探测路由 + `TestClient` 组装，照 `tests/unit/interfaces/api/middleware/test_session_middleware.py:37-41` 的先例）：Bearer 提取（scheme 大小写不敏感；缺失或字符集非法视为无令牌；长度上限）；可信代理解析（不可信对端忽略转发头；可信对端多级链自右向左取第一个非可信地址；畸形头回退；非 IP 对端按 `0.0.0.0` 处理且不信任转发头）；检视目标含原始与解码形态且不含 `Authorization`（原始路径取 `scope["raw_path"]`，缺失时回退 `scope["path"]`）；`Content-Length` 缺省为 None；中间件不调用 `request.body()`/`request.stream()`；认证结果在 `call_next` 之前发布、响应返回后还原 |
| 🟢 绿 | 实现 `ApiGatewayMiddleware` 的请求适配段 |
| 🟡 变异 | 可信代理解析改为无条件采信转发头 → 「不可信对端忽略」用例必红 → 还原 |
| 🔄 重构 | 解析函数收口为模块级纯函数（便于单测直接覆盖）；运行 `ruff` + `mypy` |

- [ ] Subtask 7.5: 🔴 红 — 编写 HTTP 适配失败测试
- [ ] Subtask 7.6: 🟢 绿 — 实现请求适配段
- [ ] Subtask 7.7: 🟡 变异 — 可信代理解析的突变实证
- [ ] Subtask 7.8: 🔄 重构 — 解析函数收口

#### TDD 循环 C：响应格式化

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件：①放行响应带 `X-RateLimit-Limit`/`-Remaining`/`-Reset` 与安全头（`rate` 为 None 时不带 `X-RateLimit-*`）；②八类出口（放行、401、403 角色、403 注入、400、413、429、503）逐类断言状态码、统一错误体与 `X-Error-Code`；③429 带 `Retry-After`，其余出口不带；④CSP 对 `/docs`、`/redoc` 豁免；⑤HSTS 仅在开关开启时下发；⑥网关服务抛非领域异常 → 500 + `EXCEPTION_999` 且记 ERROR 日志；⑦拒绝时记一条 WARNING 日志，字段不含令牌 |
| 🟢 绿 | 实现拒绝渲染（经注入的 `render_error`）、响应头与日志 |
| 🟡 变异 | 去掉 429 的 `Retry-After` → 必红；把 CSP 加到文档端点 → 豁免用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 7.9: 🔴 红 — 编写响应格式化失败测试
- [ ] Subtask 7.10: 🟢 绿 — 实现拒绝渲染、响应头与日志
- [ ] Subtask 7.11: 🟡 变异 — `Retry-After` 与 CSP 豁免的突变实证
- [ ] Subtask 7.12: 🔄 重构 — 响应头常量收口

#### TDD 循环 D：组合根接线与应用工厂装配

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写/调整 `tests/integration/test_session_middleware_wiring.py`（层序断言扩展为 ExceptionContext → ApiGateway → Session；两处探测路径由 `/openapi.json` 改为 `/api/v1/system/health`，保持该用例不依赖 Redis）与 `tests/contracts/test_api_contract_api_gateway.py` 的运行时部分（`create_app()` 全量装配下 400/401/403/413/429 的错误体与响应头；503 的形态由单测与集成用例覆盖） |
| 🟢 绿 | 组合根新增 `api_gateway_wiring()`（返回 `service`、`authenticate`、`config`、`render_error` 四个惰性绑定——照 `session_middleware_wiring` 的形态，`composition_root.py:3968-3987`）；`api_app.py` 在 `:66` 与 `:67` 之间挂载 |
| 🟡 变异 | 把网关挂到 Session 外层 → 层序断言必红；让接线函数在返回时触发 resolve → `create_app()` 在 bootstrap 之前调用的用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 7.13: 🔴 红 — 编写层序、探测路径与运行时契约失败测试
- [ ] Subtask 7.14: 🟢 绿 — 实现 `api_gateway_wiring()` 与应用工厂挂载
- [ ] Subtask 7.15: 🟡 变异 — 层序与惰性解析的突变实证
- [ ] Subtask 7.16: 🔄 重构 — 接线函数收口

**完成标准/Definition of Done:**
- [ ] 网关中间件实现完成并随 `create_app()` 装配；认证结果复用分支实现完成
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
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_auth_config.py`（受校验的加载函数：配置完整时返回 `AuthConfig`；密钥缺失、短于 32 字符、签发者或受众为空 → `ConfigurationError` 且消息含全部错误项；`from_env()` 在无环境变量时返回空密钥缺省的既有契约不变）与组合根接线用例（以 `monkeypatch.delenv` 清空 `JWT_SECRET_KEY` 并清 resolver 缓存后 `resolve("auth_service")` 抛 `ConfigurationError`；还原并清缓存后解析成功） |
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
| 🔴 红 | 编写 `tests/unit/infrastructure/security/test_jwt_service.py`（访问令牌 claims 含 `iss`、`aud` 且头 `typ=at+jwt`；刷新令牌 claims 含 `iss`、`aud`；`verify_token` 拒绝四类令牌——`iss` 不符、`aud` 缺失、`aud` 不符、`typ` 缺失或为其他值，以另一配置签发或手改后重签的方式构造；`verify_refresh_token` 对刷新令牌照常通过、对访问令牌照常拒绝；既有用例零改动，含 `:179-186` 打桩 `jwt.decode` 并断言恰调用一次的用例） |
| 🟢 绿 | `_decode`（`jwt_service.py:47-69`）的 `jwt.decode` 补 `issuer=`、`audience=`；`:103`、`:133` 两处 `encode` 补 `headers` 与 claims；`verify_token` 在解码之后校验头 `typ` 与 `aud` 存在 |
| 🟡 变异 | 去掉「`aud` 缺失即拒」判定 → 「缺 `aud`」用例必红（python-jose 在令牌缺 `aud` 时放行——这条断言必须自己活着）；去掉 `typ` 校验 → 必红 → 还原 |
| 🔄 重构 | `docs/api/openapi.yaml` 的 `Bearer` 方案（`:3454-3458`）描述补充令牌形态；运行 `ruff` + `mypy` |

- [ ] Subtask 8.9: 🔴 红 — 编写签发与校验失败测试
- [ ] Subtask 8.10: 🟢 绿 — 实现签发声明与严格校验
- [ ] Subtask 8.11: 🟡 变异 — `aud` 缺失与 `typ` 校验的突变实证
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
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_app_image_entrypoint.py`（子进程运行 `scripts/entrypoint.sh` 的三条宿主可达路径：带参 `echo ok` → 原样执行并退出 0；占位模式 → 在空闲回环端口起服务、任意 GET 返回 200、收尾终止并等待退出；非法模式 → 非零退出且 stderr 含合法取值。另加 `bash -n` 与文本断言：含 `python -m uvicorn src.entrypoints.api_app:create_app --factory`、不再出现 `/app/src/app` 判定、占位分支受 `SISYS_ENTRYPOINT_MODE` 显式守卫） |
| 🟢 绿 | 改写 `scripts/entrypoint.sh:38-62`：带参 → `exec "$@"`（不变）；`SISYS_ENTRYPOINT_MODE=placeholder` → 占位服务；缺省 → `exec /app/.venv/bin/python -m uvicorn src.entrypoints.api_app:create_app --factory --host 0.0.0.0 --port "${SISYS_APP_PORT:-8080}"`；其他取值 → 报错退出 |
| 🟡 变异 | 占位分支改回「目录存在即占位」→ 文本断言必红；去掉非法取值拒绝 → 用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy`（脚本本身以 `bash -n` 为门禁） |

- [ ] Subtask 9.1: 🔴 红 — 编写入口脚本行为与文本失败测试
- [ ] Subtask 9.2: 🟢 绿 — 改写入口脚本
- [ ] Subtask 9.3: 🟡 变异 — 占位守卫与非法取值的突变实证
- [ ] Subtask 9.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：Dockerfile

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_app_image_dockerfile.py`（生产阶段的 `USER` 为数值 `1000`；`EXPOSE 8080`；`HEALTHCHECK` 探 `/api/v1/system/health`；`COPY --chown` 使用数值 UID/GID；全文不再出现 `appuser`；`sisys.app.port` 标签为 `8080`） |
| 🟢 绿 | 修改 `deploy/docker/dockerfile.app:16`、`:54-58`、`:62`、`:65`、`:68-69`、`:81` |
| 🟡 变异 | `USER` 改回用户名 → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 9.5: 🔴 红 — 编写 Dockerfile 失败测试
- [ ] Subtask 9.6: 🟢 绿 — 修改 Dockerfile
- [ ] Subtask 9.7: 🟡 变异 — 运行用户突变实证
- [ ] Subtask 9.8: 🔄 重构 — 运行质量门禁

#### TDD 循环 C：k3s 清单口径

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 扩展 `tests/unit/infrastructure/config/test_k8s_config.py`（存活与就绪探针路径 == `/api/v1/system/health`，并与 `create_app()` 路由表对账；Service 注解、ServiceMonitor 端点、Prometheus `sisys-app` 与 `sisys-app-pods` 任务的指标路径 == `/api/v1/system/metrics`，同样与路由表对账；Deployment 环境变量含 `SISYS_ENTRYPOINT_MODE=placeholder` 且 YAML 注释写明移除触发条件；三个 overlay `kubectl kustomize` 渲染通过——本机无 `kubectl` 时 `pytest.skip()`）；`:62` 的 `/metrics` 断言随改 |
| 🟢 绿 | 修改 `deploy/kubernetes/apps/sisys/base/deployment.yaml:37-52`、`:67-77`、`base/service.yaml:14`、`base/prometheus-servicemonitor.yaml:37`、`deploy/kubernetes/metrics/prometheus.yaml` 的两个应用任务 |
| 🟡 变异 | 探针路径改回 `/health` → 对账用例必红；删除占位模式环境变量 → 断言必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 9.9: 🔴 红 — 编写 k3s 清单口径失败测试
- [ ] Subtask 9.10: 🟢 绿 — 修改 k3s 清单
- [ ] Subtask 9.11: 🟡 变异 — 探针路径与占位模式的突变实证
- [ ] Subtask 9.12: 🔄 重构 — 运行质量门禁

**完成标准/Definition of Done:**
- [ ] 入口脚本、Dockerfile、k3s base 清单修改完成
- [ ] 所有 TDD 循环测试通过；三个环境 Pod 在新清单同步后保持 Running（以只读 `kubectl get pods -A` 为证并留痕）
- [ ] 静态断言全部进入四目录回归；本 Task 无 `src/` 代码，覆盖率门禁不适用

---

### Task 10: Linux 安装包收口 — 含完整 TDD 循环

**关联 AC:** AC-12（并使 AC-1 ~ AC-8 的能力在交付形态经 Traefik 端到端可达）

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> 与 Task 9 在同一提交内落地（见 Task 9 的约束）。实机验收必须在独立主机或虚拟机上进行——安装脚本会写入 `/opt/sisys` 与 systemd，不得在本开发机或 CI 机器上执行。

#### TDD 循环 A：运行契约对齐（compose 应用环境变量与 RabbitMQ）

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/unit/infrastructure/config/test_delivery_linux_installer.py`（解析 `delivery/sisys-linux-installer/linux/docker-compose.yml`：应用服务环境变量键集合 == Dev Notes「设计要点」的映射表，旧键名零残留，取值指向 compose 内的服务主机名；`rabbitmq` 服务存在，镜像、健康检查与数据卷与 `deploy/app/docker-compose.yml:192-212` 一致，且不映射宿主端口；应用服务 `depends_on` 其健康；`JWT_SECRET_KEY` 经 compose 变量注入） |
| 🟢 绿 | 改写 compose 应用环境变量块（`:211-228`）；新增 `rabbitmq` 服务与 `rabbitmq-data` 卷（沿用现有 bind 卷形态）；更新应用服务的 `depends_on`；`install.sh:529` 的数据目录创建清单补 `rabbitmq` |
| 🟡 变异 | 任一环境变量改回旧键名 → 断言必红；删除对 RabbitMQ 的 `depends_on` → 必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 10.1: 🔴 红 — 编写运行契约失败测试
- [ ] Subtask 10.2: 🟢 绿 — 改写 compose 环境变量并新增 RabbitMQ
- [ ] Subtask 10.3: 🟡 变异 — 键名与依赖关系的突变实证
- [ ] Subtask 10.4: 🔄 重构 — 运行质量门禁

#### TDD 循环 B：Traefik 可达与 8080 收口

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件（应用服务无宿主端口映射；应用路由标签 `entrypoints=websecure` 与 `tls=true`；路由 Host 取自 `${SISYS_HOST}`；`traefik.yml` 含 `ping`、`api.dashboard` 为 false、`web` → `websecure` 的重定向保留；Traefik 容器健康检查命令与 `ping` 启用状态一致） |
| 🟢 绿 | 修改 compose `:209-210`、`:254-259` 与 `configs/traefik/traefik.yml` |
| 🟡 变异 | 恢复 8080 宿主端口映射 → 断言必红；路由改回 `web` → 必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 10.5: 🔴 红 — 编写 Traefik 与端口暴露失败测试
- [ ] Subtask 10.6: 🟢 绿 — 修改路由标签与 Traefik 静态配置、关闭 8080 直连
- [ ] Subtask 10.7: 🟡 变异 — 路由与端口映射的突变实证
- [ ] Subtask 10.8: 🔄 重构 — 运行质量门禁

#### TDD 循环 C：安装脚本与验证脚本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写同文件（`install.sh`：生成不少于 32 字符的 `JWT_SECRET_KEY` 与 RabbitMQ 凭据并写入 `.env`、经 `export` 供 compose 使用；不再把应用端口当作访问端口去检测、导出与打印；导出 `TRAEFIK_HTTPS_PORT` 与 `SISYS_HOST`；打印的访问地址形如 `https://…`；不打印 Dashboard 地址；应用健康等待总时长不短于应用容器 `start_period` 加一个 `interval`。`verify_install.sh`：经 Traefik 以 `curl -k` 探测健康端点；宿主直连应用端口作为「应当不可达」断言。`.env.example` 的键与 compose、安装脚本的引用一致；`bash -n` 覆盖 `install.sh`、`uninstall.sh`、`verify_install.sh`） |
| 🟢 绿 | 修改 `install.sh:404-470`、`:525-562`、`:567-619`；`delivery/sisys-linux-installer/tests/verify_install.sh`；`.env.example` |
| 🟡 变异 | 脚本重新打印 `http://$SERVER_IP:$SISYS_APP_PORT` → 文本断言必红 → 还原 |
| 🔄 重构 | 同步 `docs/delivery/QUICK_SETUP.md`、`LINUX_INSTALLER.md` 中的访问地址与端口说明 |

- [ ] Subtask 10.9: 🔴 红 — 编写安装与验证脚本失败测试
- [ ] Subtask 10.10: 🟢 绿 — 修改安装脚本、验证脚本与环境样例
- [ ] Subtask 10.11: 🟡 变异 — 访问地址打印的突变实证
- [ ] Subtask 10.12: 🔄 重构 — 交付文档同步

#### 实机验收（不在四目录回归内）

- [ ] Subtask 10.13: 按 Dev Notes「Linux 安装包实机验收清单」执行并留痕；实测值（REST 进程启动等待时长、应用容器 `start_period`、REST 进程内存）回写 compose 与安装脚本；未能实机验证时如实登记，不得以静态断言通过代替

**完成标准/Definition of Done:**
- [ ] 静态断言全部通过并进入四目录回归；三个 shell 脚本 `bash -n` 通过
- [ ] 实机验收清单执行完毕并留痕（或如实登记未验证项）
- [ ] 安装脚本打印的访问地址经 Traefik 可达、应用端口不可直连

---

### Task 11: SDD 架构约束验证测试

**关联 AC:** AC-1、AC-2、AC-3、AC-9、AC-10、AC-11、AC-12

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。
> 它验证前面 Task 创建的代码是否符合六边形分层、认证入口单一与路由策略一致性规则。

#### 架构验证测试实现

- [ ] Subtask 11.1: 创建 `tests/unit/architecture/test_arch_api_gateway.py`
- [ ] Subtask 11.2: 实现分层守护（新增的 `src/interfaces/api/middleware/api_gateway.py`、`src/interfaces/api/auth_context.py` 零 `src.infrastructure` / `composition_root` import——AST 断言，照 `tests/unit/architecture/test_arch_rest_api.py:140-166`；`src/domain/` 新增文件仅标准库 import）
- [ ] Subtask 11.3: 实现认证入口单一守护（本 Story 新增模块零 `JWTService` 引用——与 Story 91-3 AC-7 同口径的 import 级断言）
- [ ] Subtask 11.4: 实现路由策略对账（①透传面：对 `create_app().routes` 逐操作取网关路由表的判定，断言「透传」操作集合等于 `test_app.py` 的 `_AUTH_EXEMPT_PATHS` 所辖操作（经 import 复用该常量）；②角色门：AST 提取 `src/interfaces/api/` 中带 `has_any_role("admin")` 的端点函数所辖操作集合，与网关 `admin` 规则覆盖的操作集合双向相等——AST 收集助手复用 `test_arch_rest_api.py` 的实现，不复制）
- [ ] Subtask 11.5: 实现幽灵端口清零守护（`resolve("api_security_service")`、`resolve("rate_limiter")`、`resolve("injection_detector")` 成功）与「链路接线断言清单」逐项锁定（归属 Task 8、Task 9、Task 10 的三条由对应任务的测试文件承载，本 Subtask 复核其存在）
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

- [ ] Subtask 12.1: 入口链性能与并发集成用例（`tests/integration/test_integration_api_gateway.py`）：200 次已认证请求访问 `GET /api/v1/auth/me` 的入口链耗时 P95 < 50 ms（阈值按 `SISYS_TEST_PARALLELISM` 缩放）；100 路并发全部 200；先红后绿
- [ ] Subtask 12.2: 场景 1 — 验证 `src` 完成清单的逐项确认
- [ ] Subtask 12.3: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认
- [ ] Subtask 12.4: 运行开发结束验收测试并确认通过；运行四目录全量回归（`pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6`）、`ruff check`、`mypy`、`lint-imports`
- [ ] Subtask 12.5: 台账核销——`deferred-work.md` 的「7-3 立项前置清单」（L515）四条标注落档位置；`7-2-OD-8`（L467）、`7-2-DF3`（L461）、`7-2-DF15`（L479）中归宿为 7-3 的条目就地加注处置结果；`stories/1-12-equilibrium-level-3-compliance.md:714-715` 就地加注「接口安全验证由 Story 7-3 承接完成」；`stories/7-2-rest-api-interface.md:84` 的「收口归 7-3」加注归宿改判，`:737` 的「多 worker 部署注记」加注承接结果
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
- **设计约束:** 领域层零依赖；interfaces 禁 import composition_root/infrastructure（importlinter 传导禁令，`.importlinter:78-84`）；端口定义在 `src/domain/ports`，实现只在 `src/composition_root.py` 注册；交付面文件（Dockerfile、compose、k8s 清单、安装脚本）不属于六边形四层，其断言测试放 `tests/unit/infrastructure/config/`（`test_k8s_config.py` 先例）
- **接口治理:** 统一端口注册、PortSpec 元数据、Registry/Resolver/ContractGate、Composition Root 装配、契约优先、版本化兼容、禁止跨模块直接依赖实现类；组合根「零私有函数纪律」——需要工厂时放 `src/infrastructure/config/`
- **异常体系:** 全部走 `src/domain/exceptions/`；禁止 `raise ValueError`、手动 `HTTPException`、继承内置异常；禁止 `# noqa` / `# type: ignore`；网关拒绝在中间件内显式渲染，不靠 `raise` 传递到异常处理器
- **设计规则（用户钦定）:** R1 领域层统一抽象各类基础端口；R2 具体应用端口可组合注入或继承基础端口；R3 基础设施层实现具体应用端口（支持扩展同类技术实现）；R4 接口层适配外部请求、格式化响应。落点见「端口契约清单」
- **技术栈:** Python 3.11、FastAPI 0.111.1、Starlette 0.37.2、uvicorn 0.24（镜像入口以 `python -m uvicorn` 启动）、redis-py 5.3.1、httpx ^0.27、pytest 8.4 + pytest-xdist（`--dist loadgroup`）、fakeredis 2.37 + lupa 2.8；python-jose 3.5（`from jose import jwt`，不要替换——本 Story 用其 `headers`、`issuer`、`audience` 参数与 `get_unverified_header`）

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
| **DC-4 Redis Lua 令牌桶、三层桶、fail-closed（选中）** | 原子「校验并消费」、跨 worker 一致；IP 层约束单来源总量，认证端点层防暴力尝试，用户层约束单账号；存储不可达时不静默放行 | 每个受保护请求增加 2 次 Redis 往返（匿名层一次、用户层一次）；Redis 不可达时除存活探测外全部 503 | ✅ 8/10 |
| 备选 A：进程内令牌桶（类级 `asyncio.Lock`） | 零 Redis 依赖 | 多 worker 各自计数，实际配额 = 配额 × worker 数（7-2 已指出进程内状态在多 worker 下失效） | 4/10 |
| 备选 B：固定窗口计数 | 实现简单 | 不是 PRD 要求的令牌桶；窗口边界突发可达两倍配额 | 4/10 |
| 备选 C：限流存储不可达时 fail-open | 可用性最高 | 打挂 Redis 即关闭限流（PT-15 的绕过面）；与 91-3「存储不可达不放行」的裁定不一致 | 4/10 |
| **DC-5 声明式路由策略表、默认拒绝、角色路由只做粗粒度功能级（选中）** | 新增路由默认受保护；规则集中可读、可对账 | 角色要求在网关与应用侧各写一份——须由对账用例锁住 | ✅ 8/10 |
| 备选：从路由的 `Depends` 树自动推导访问策略 | 无重复声明 | 透传面、角色门、限流层级与请求体上限无法从依赖树完整推导；耦合框架内部结构 | 4/10 |
| **DC-6 注入检测限路径/查询串/请求头、高置信特征、检出即拒（选中）** | 误拦风险可控（请求体不参与）；纵深防御 | 检出率有限（编码混淆与新型特征）；不替代应用层参数化查询 | ✅ 8/10 |
| 备选 A：复用既有 `IntrusionDetectionServicePort.detect_attack` | 零新建 | 对 `#`、`--`、反引号即判注入（立项事实第 10 条）——按路径与查询串调用同样会误拦正常检索 | 2/10 |
| 备选 B：扫描请求体 | 覆盖更广 | 文档正文天然含代码与 SQL 样例，误拦不可避免；大请求体的 CPU 代价 | 2/10 |
| **DC-7 客户端身份按可信代理链解析，限流键不取任何客户端可控头（选中）** | 伪造 `X-Forwarded-For` 不能制造新桶；闭合 PT-15 | 缺省可信网段含内网——应用端口不得直接暴露给不可信网络（交付拓扑留项） | ✅ 8/10 |
| 备选：无条件采信 `X-Forwarded-For` | 实现简单 | 任意客户端可伪造来源，IP 层限流失效 | 2/10 |
| **DC-8 网关拒绝响应显式渲染，共用统一异常处理器的构造逻辑（选中）** | 网关错误体与路由级错误体逐字段一致；指标计数同一出口 | 须重构 `exception_handlers.py`（抽函数） | ✅ 8/10 |
| 备选：中间件内直接 `raise` 领域异常 | 代码最少 | 落 500 `EXCEPTION_999`（处理器在用户中间件内层） | 1/10 |
| **DC-9 网关位于 ExceptionContext 与 Session 之间（选中）** | 可取 `request_id` 写入拒绝响应；被拒请求不创建数据库会话 | 每请求多一层 `BaseHTTPMiddleware` 包装 | ✅ 9/10 |
| 备选：位于 Session 内层 | — | 被拒请求仍付出会话创建与关闭成本 | 4/10 |
| **DC-10 密钥形态沿用 HS256 共享密钥（选中）** | 网关与应用同进程、经认证服务验签——不存在验签密钥分发；对称场景不受 python-jose 在册告警影响 | 持有签发密钥的进程即有能力签发；出现外部验签方时须改非对称 | ✅ 8/10 |
| 备选：改 RS256/JWKS | 验签方可只持公钥 | 现阶段无外部验签方；python-jose 3.5.0 对非对称验签有在册告警——迁移前宜先换 PyJWT；属令牌体系变更（Story 91-3 范围） | 4/10 |
| **DC-11 认证配置在组合根接线处 fail-fast（选中）** | 启动即失败且消息列出全部错误项；只校验认证相关配置；`from_env()` 与 `JWTService` 的直接构造行为不变——既有测试零改动 | 只在解析 `auth_service` 的入口生效：REST 启动即触发，CLI 入口不触发 | ✅ 9/10 |
| 备选 A：校验放进 `AuthConfig.from_env()` | 所有调用点强制 | 破坏「无环境变量返回空密钥缺省」的既有契约与 6 处测试直构 | 4/10 |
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

**用户裁定（2026-11-30）**：
1. 交付拓扑存量缺口在 7-3 内收口；镜像入口带显式占位开关（DC-13）——既不接受「合并后 dev/test 起来即崩」，也不采用「7-3 不动镜像入口」。
2. 收口范围为 Linux 安装包 + k3s 清单口径（DC-14）；Windows 与 macOS 安装包登记留项（OD-6）。
3. HTTPS 证书取 Traefik 默认自签证书（DC-15）；客户证书另案（OD-16）。
4. `AuthConfig.validate()` 接线与访问令牌 `iss`/`aud`/`typ` 声明随 7-3 处理（DC-11、DC-12）。
5. PT-03 无法闭环、归宿改判多租户专项——同意（OD-3）。
6. 与 Story 91-3 的先后：后落地者在前者文本之上追加，不覆盖。
7. 限流缺省值按本 Story 所定（OD-4）；设计文档 §3.12 C5「同步 story-template.md」按先例不执行。
8. 其余由故事作者代定的默认项（签发者与受众取缺省值、`SISYS_HOST` 缺省 `sisys.local`、关闭 Dashboard 并启用 `ping`、不做 `client_id` 与 RS256）予以确认；例外：CI 的镜像构建**不新增**镜像结构冒烟步骤——REST 入口在最终镜像内是否可达，改由 AC-12 的实机验收证明。

**设计要点（实现须遵守）：**
- **阶段顺序**：`evaluate` 内「路由策略判定 → 路径规范性 → 请求体上限 → 注入检测 → 匿名层限流 → 认证 → 用户层限流 → 角色路由」；纯计算先于存储往返；顺序以调用断言锁定
- **健康检查豁免**：只做路由策略判定，不触达限流器、注入检测器与认证——探活永不因依赖故障失败
- **透传不认证**：登录、刷新、登出、指标、文档端点即使携带令牌也不调用 `authenticate`（台账约束②）
- **认证异常透传**：`authenticate` 抛出的领域异常对象原样上抛并渲染——Redis 不可达时的 401/503 形态由认证依赖决定，随 Story 91-3 自动演进
- **时间**：限流器的「当前时间」经构造参数注入；脚本内时间由调用方传入；流逝时间钳制为非负，已存时间戳只增不减
- **原子性**：令牌桶的「读 → 补 → 判 → 扣 → 写」在一个脚本内完成；禁止 Python 侧「先读后写」
- **往返次数**：匿名请求 1 次（匿名层）、已认证请求 2 次（匿名层 + 用户层）限流往返——可接受；本 Story 不做跨层合并
- **请求体上限**：只依据 `Content-Length` 头判定，不读取请求体；不带该头的分块请求不判定（已知边界，随交付拓扑专项评估是否在边缘启用请求缓冲）
- **多 worker 部署注记（承接 7-2 `:737`）**：网关的限流计数跨 worker 一致（Redis）；应用内的 per-plan 锁仍是进程内有效——多 worker 部署时同一规划并发生成的互斥不跨进程，归宿 BLM 长驻专项（`7-2-DF4`）
- **中间件实现纪律**：沿用既有两个中间件的 `BaseHTTPMiddleware` 形态；不读取请求体（读尽请求体会使下游拿到空体）；认证结果在 `call_next` 之前经 `ContextVar` 发布（下游在子任务运行，之后设置的值不会向下传播），`finally` 中还原
- **日志与隐私**：拒绝日志含 `request_id`、异常码、方法、路径、客户端地址与阶段；不含令牌、Cookie、`Authorization` 值与完整请求头
- **失败语义**：限流存储不可达 → `ServiceUnavailableError`（fail-closed）；网关服务自身的非领域异常 → ERROR 日志 + 统一 500 形态
- **入口脚本**：三条路径互斥——带参 `exec "$@"`（k8s 的 command 覆盖与调试入口）；`SISYS_ENTRYPOINT_MODE=placeholder` 启动占位服务；缺省启动 REST。REST 必须用 `/app/.venv/bin/python -m uvicorn`——`src` 未装入虚拟环境，只有 `python -m` 才把工作目录 `/app` 放进 `sys.path`。其他取值一律报错退出，不做任何猜测
- **同一次提交**：`scripts/entrypoint.sh`、`deploy/docker/dockerfile.app`、k3s base 清单（占位模式环境变量 + 探针路径）、Linux 安装包的 compose 与脚本必须在同一提交内落地——dev 自动同步约 15–20 分钟。新清单先到不会卡滚（占位镜像对任意路径返回 200）；新镜像先到而清单未到则会崩
- **k3s 占位模式的移除触发条件**：集群具备应用的依赖服务与 Secret 之日（k3s 运行环境专项），删除 `base/deployment.yaml` 的 `SISYS_ENTRYPOINT_MODE=placeholder`——断言锚定该行注释，删除即红，提醒同步更新断言
- **令牌校验顺序**：规范编码 → 验签（算法集为配置的单个算法）→ `iss`/`aud`/过期 → 头 `typ` 与 `aud` 存在性 → refresh 类型互斥。后两步排在 `jwt.decode` 之后，不打乱既有「恰一次 decode」的打桩断言

**与 Story 91-3 的行级边界（后落地者追加不覆盖）**

| 文件 | 91-3 改 | 本 Story 改 |
|------|---------|-------------|
| `jwt_service.py` | claims 字典增 `jti`、`sid`（`:95-101`、`:125-131`）；增读会话标识的方法；删 `get_expires_at`（`:208`） | `:69` 解码补 `issuer=`、`audience=`；`:103`、`:133` 补 `headers` 与 `iss`/`aud`；`verify_token`（`:135-159`）增 `typ` 与 `aud` 存在性校验 |
| `src/infrastructure/config/auth.py` | 增 `refresh_replay_window_seconds`，`validate` 增会话超时校验 | 增 `jwt_issuer`、`jwt_audience` 与 `load_auth_config()` |
| `token_payload.py` | 增 `session_id`、`jti` | 不动 |
| `test_jwt_service.py` | 增 `jti`/`sid` 用例；删 `TestJWTExpiresAt`（`:152`） | 增 `iss`/`aud`/`typ` 用例 |
| `test_auth_config.py`、`.env.example` | 增宽限窗项 | 增签发者、受众项 |
| `src/composition_root.py` | `auth_service` 注册块注入会话存储等端口 | 同一注册块改调 `load_auth_config()`（只动 `:519-520`） |

核对清单：①后落地者只追加键与字段，不删不改先落地者的键；②`_decode` 的解码调用参数只由本 Story 改动，91-3「新增读取方法不得绕过 `_decode`」继续成立；③91-3 删除 `TestJWTExpiresAt` 后，本 Story「`typ` 校验排在 decode 之后」的约束不受影响；④先落地者交付前跑一遍对方的计划用例。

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

映射表以各配置类实际读取的键为准（`.env.example` 是全量键清单）；REST 启动的最小集合以实机验收为准——实机发现缺项时补入本表与静态断言，不在 compose 里靠应用侧缺省值蒙混。

**Linux 安装包实机验收清单（Task 10.13，在独立主机或虚拟机上执行）**

1. 前置：可拉取包含本 Story 改动的应用镜像（CI 构建的 dev 标签）；`SISYS_REGISTRY` 等镜像变量指向可达的仓库。
2. 执行 `install.sh` 至完成；记录全部容器的健康状态（含 `sisys-rabbitmq`、`sisys-traefik`）。
3. `curl -k https://<SISYS_HOST>:<TRAEFIK_HTTPS_PORT>/api/v1/system/health` → 200。证书为 Traefik 自带默认证书——此项以实测的 `curl -k` 结果为准。
4. `curl -sf http://<主机>:8080/` → 连接被拒（应用端口未映射到宿主）。
5. 经 Traefik 的网关行为：无令牌访问受保护端点 → 401 + `EXCEPTION_205`；超配额请求 → 429 + `Retry-After`。登录链以安装生成的凭据验证——应用当前没有管理员初始化路径（OD-17），无法登录时如实记录。
6. 记录 REST 进程的启动耗时与内存占用，回写应用容器的 `start_period` 与安装脚本的健康等待时长。
7. `verify_install.sh` 退出码为 0。

**范围边界（不在本 Story）**：令牌签发与会话生命周期（Story 91-3——本 Story 只补 `iss`/`aud`/`typ` 声明与配置校验）；OAuth 2.1 授权码流程、API Key 与 `client_id` 声明（PRD 集成认证「OAuth 2.1 + API Key」，`prd.md:1048`——当前无外部集成方；RFC 9068 只部分对标，OD-18）；租户注入（OD-3）；CORS（OD-7）；k3s 运行环境——IngressRoute、Secret、依赖服务与内存上限（OD-13）；Windows 与 macOS 安装包（OD-6）；客户证书（OD-16）；WAF/ML 检测引擎（OD-9）；网关管理 API 与配置热更新。

### AC 一致性校验（`docs/developer/story-ac-consistency-check.md` 五维）

| 维度 | 校验结果 | 处置 |
|------|----------|------|
| 默认值 | 限流配额在 PRD 与架构文档中零数值 | 记为架构扩展——缺省值写入 ADR-010 修订文本（OD-4） |
| 性能阈值 | 「Gateway 路由延迟 P95<50ms」仅见于 epics（`:2714`）；architecture.md 的「路由决策延迟」特指 UDMR 模型路由，不可混用 | 标注 MVP 口径，测量对象定义为入口链开销（OD-10） |
| 命名 | 端口 `*Port`、实现 `*Impl`/`*Limiter`/`*Detector`、测试 `test_integration_*`/`test_acceptance_*` 均对齐仓内惯例 | 无偏离 |
| 路由策略 | 透传面与 7-2 三态口径一致；`/api/v1` 版本化不变；不新增 path | 无偏离 |
| Config 字段 | 13 个 `GATEWAY_*` 字段，以及 `JWT_ISSUER`/`JWT_AUDIENCE`、`SISYS_ENTRYPOINT_MODE`、`SISYS_HOST` 在架构中无定义 | 记为架构扩展，随 ADR-010 修订登记（OD-4） |
| 部署形态 | epics 的 Given「API Gateway 已部署」在仓内没有任何落地——交付形态运行的都是占位服务 | 以镜像入口 + Linux 安装包落档；k3s 登记过渡（DC-13、OD-13） |

### 最新技术要点（规范依据）

| 主题 | 结论 | 来源 |
|------|------|------|
| Traefik 限流语义 | OSS `rateLimit` 基于令牌桶（`average`/`period` 定补充速率、`burst` 为容量）；来源判据只能是 IP 或请求头；文档提供 `redis` 选项共享计数 | https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/ratelimit/ |
| Traefik 认证与检测能力 | `forwardAuth` 把请求转交认证服务；`jwt`/`oidc`/`waf`/`opa` 等插件标注「available exclusively in Traefik Hub」 | https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/forwardauth/ 、https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/jwt/ |
| Kong OSS 限流 | `rate-limiting` 插件只有滑动/固定窗口 | https://docs.konghq.com/hub/kong-inc/rate-limiting/ |
| 429 与 `Retry-After` | 429 定义于 RFC 6585 §4（SHOULD 附说明，MAY 带 `Retry-After`）；`Retry-After = HTTP-date / delay-seconds`（RFC 9110 §10.2.3） | https://www.rfc-editor.org/rfc/rfc6585.txt 、https://www.rfc-editor.org/rfc/rfc9110.txt |
| 限流头字段 | IETF `RateLimit` 头字段草案至 -12，仍在 IESG 流程、未成 RFC，字段形态为结构化 `RateLimit`/`RateLimit-Policy`；`X-RateLimit-*` 属现网事实标准——本 Story 取事实标准头 + `Retry-After` | https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/ |
| 资源消耗与授权分层 | 对入口参数与载荷强制大小上限并实施限流（API4:2023）；功能级授权可由应用外组件提供且应默认拒绝（API5:2023）；对象与属性级授权必须在应用（API3:2023）；CORS 缺失或不当、多余功能均属配置缺陷（API8:2023） | https://owasp.org/API-Security/editions/2023/en/0xa4-unrestricted-resource-consumption/ 等 |
| 注入防护定位 | 白名单校验「不是完整防御」；三规则为安全 API（参数化）、白名单校验、上下文转义——网关特征拦截只能作纵深 | https://cheatsheetseries.owasp.org/cheatsheets/Injection_Prevention_Cheat_Sheet.html |
| JWT | 无状态令牌仍需失效方案；密钥不得跨签发者或受众复用；接入令牌应用显式 `typ`（RFC 9068：`at+jwt`，`iss`/`aud`/`jti` 必备）；验签须按调用方给定的算法集（RFC 8725）；python-jose 3.5.0 有在册告警（仅涉非对称验签） | https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_Cheat_Sheet.html 、https://www.rfc-editor.org/rfc/rfc9068.txt 、https://www.rfc-editor.org/rfc/rfc8725.txt |
| OAuth 2.1 | 仍为草案（-17，2026-10-30）——「OAuth 2.1/JWT」在本仓的落地形态是 Bearer JWT 访问令牌 + 刷新令牌轮换（Story 91-3） | https://datatracker.ietf.org/doc/draft-ietf-oauth-v2-1/ |
| Redis 脚本 | 脚本原子执行；7.0 起只支持效果复制；集群下键须同槽 | https://redis.io/docs/latest/develop/programmability/eval-intro/ |
| Starlette 中间件 | `add_middleware` 为 `insert(0)`；栈为 ServerErrorMiddleware → 用户中间件 → ExceptionMiddleware → router；`BaseHTTPMiddleware` 的下游在子任务运行（之后设置的 contextvars 不回流）、只捕获 `Exception`、dispatch 内读尽请求体会使下游拿到空体 | 本机已装源码 starlette 0.37.2（`starlette/middleware/base.py`） |
| Traefik 运维端点 | `/ping` 须在静态配置声明 `ping: {}` 才启用，默认挂在 traefik 入口（端口 8080）；API 与 Dashboard 在非 insecure 模式下须有指向 `api@internal` 的路由，官方明确「生产环境不建议开启」 | https://doc.traefik.io/traefik/reference/install-configuration/observability/healthcheck/ 、https://doc.traefik.io/traefik/reference/install-configuration/api-dashboard/ |
| RFC 9068 | 访问令牌须在 `typ` 头声明 `at+jwt`；`iss/exp/aud/sub/client_id/iat/jti` 全部 REQUIRED；资源服务器 MUST 校验 `typ`、`iss` 精确匹配、`aud` 含自身标识；只约束访问令牌 | https://www.rfc-editor.org/rfc/rfc9068.txt |
| RFC 8725 | §3.9 依赖方 MUST 校验 `aud`，缺失即拒；§3.1 按调用方给定的算法集验签；§3.12 不同类型令牌的校验规则 MUST 互斥 | https://www.rfc-editor.org/rfc/rfc8725.txt |
| python-jose 3.5.0 | `encode` 支持附加头（缺省 `typ: JWT`，`jose/jws.py:132-136`）；`decode(issuer=…)` 在缺 `iss` 或不符时拒绝；`decode(audience=…)` 值不符即拒，但令牌缺 `aud` 时放行（`jose/jwt.py:354-357`）；不校验 `typ`，须以 `get_unverified_header`（`:187`）手工比对 | 本机已装源码 python-jose 3.5.0 |
| 镜像内启动 | `src` 未装入虚拟环境，`import src…` 依赖工作目录 `/app`——必须以 `/app/.venv/bin/python -m uvicorn …` 启动；镜像内唯一应用用户为 `sisys`（UID 1000） | `deploy/docker/dockerfile.l1:176-177`、`dockerfile.l2:61-64`；镜像只读探查记录 |

### 项目结构说明 Project Structure（本 Story 相关面）

```
src/
├── composition_root.py                         # 注册 rate_limiter / injection_detector；api_security_service 改 lambda 工厂与 v2.0.0（L791-800）；新增 api_gateway_wiring()；auth_service 工厂改调 load_auth_config()（L519-520）
├── entrypoints/api_app.py                     # L66 与 L67 之间挂载 ApiGatewayMiddleware
├── domain/
│   ├── exceptions/
│   │   ├── gateway_exceptions.py               # 新增：网关异常族（500-504）
│   │   ├── _code_ranges.py                     # gateway 子域两处登记（L18-222、L233-412）
│   │   └── __init__.py                         # 导出五类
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
    ├── exception_handlers.py                   # 抽出 build_domain_error_response（L390-460）；映射补五条
    └── middleware/api_gateway.py               # 新增：ApiGatewayMiddleware

tests/
├── contracts/
│   ├── test_port_contract_api_gateway.py       # 新增：三端口五维
│   ├── test_api_contract_api_gateway.py        # 新增
│   └── test_port_contract_equilibrium.py       # TestAPISecurityServicePort 迁出（L169-202）
├── unit/
│   ├── architecture/test_arch_api_gateway.py   # 新增
│   ├── domain/
│   │   ├── exceptions/test_gateway_exceptions.py                 # 新增
│   │   ├── services/test_gateway_route_policy.py                 # 新增
│   │   └── value_objects/test_gateway_request.py 等              # 新增
│   ├── infrastructure/
│   │   ├── config/
│   │   │   ├── test_gateway_config.py                           # 新增
│   │   │   ├── test_auth_config.py                              # 扩展（加载函数、两个新键）
│   │   │   ├── test_app_image_entrypoint.py、test_app_image_dockerfile.py   # 新增：镜像入口与 Dockerfile
│   │   │   ├── test_k8s_config.py                               # 扩展（探针、指标路径、占位模式）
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
├── environments.py                            # 应用配置缺省段补网关配额（L718-721）
└── acceptance/
    ├── test_acceptance_api_gateway.feature    # 新增：28 场景
    └── test_acceptance_api_gateway.py         # 新增

docs/
├── api/openapi.yaml                           # components.responses 四项 + info 说明段
├── architecture/architecture.md               # ADR-010 修订（L545-553）；附录索引（L3664-3669）；过期条目勘正（L2056-2058、L2143-2148）
└── architecture/sisys-uni-exception-design.md # §3.3.2 / §3.7 / §3.12 A1

docs/delivery/QUICK_SETUP.md、LINUX_INSTALLER.md   # 访问地址与端口说明同步

scripts/entrypoint.sh                           # 三条启动路径（L38-62）

deploy/
├── docker/dockerfile.app                       # 运行用户改数值 UID、EXPOSE 8080、真实 HEALTHCHECK（L16、L54-58、L62、L65、L68-69、L81）
└── kubernetes/
    ├── apps/sisys/base/deployment.yaml         # 探针路径、占位模式环境变量（L37-52、L67-77）
    ├── apps/sisys/base/service.yaml            # 抓取注解路径（L14）
    ├── apps/sisys/base/prometheus-servicemonitor.yaml   # 端点路径（L37）
    └── metrics/prometheus.yaml                 # 两个应用任务的指标路径（L172-213）

delivery/sisys-linux-installer/
├── linux/docker-compose.yml                    # 应用环境变量映射、RabbitMQ 服务与数据卷、关闭 8080 映射、路由标签、健康检查
├── linux/configs/traefik/traefik.yml           # 启用 ping、关闭 Dashboard
├── linux/install.sh                            # 密钥与 RabbitMQ 凭据生成、访问地址、健康等待（L404-470、L525-619）
├── linux/.env.example                          # 键清单同步
└── tests/verify_install.sh                     # 经 Traefik 探测健康端点

.env.example                                    # 「API 网关」配置段（13 键）与认证段两键
```

### 回归面清单（必然受影响的既有资产——实现时逐项同步）

| 既有资产 | 影响 | 处置 |
|----------|------|------|
| `tests/contracts/test_port_contract_equilibrium.py:169-202`（`TestAPISecurityServicePort`） | 端口整改后其 `REQUIRED_METHODS` 四个方法全部不存在；实现缺失即 `return` 的恒绿 | 迁入新契约文件并改为硬断言；`_get_impl`（`:27-40`）对另两个幽灵端口（等保专项）的静默返回不动 |
| `src/domain/value_objects/__init__.py:8`、`:112`（`AuthValidationResult` 导出） | `validate_api_auth` 退场后成为孤儿 | 移除导出（全仓零消费方） |
| `src/composition_root.py:791-800` | impl 字符串指向不存在的类 | 改 lambda 工厂、版本 v2.0.0 |
| `src/interfaces/api/auth.py:194-195` 之后 | 新增复用分支 | 与 Story 91-3 对 L196-201 的修改不重叠——两 Story 先后落地时逐行复核 |
| `src/entrypoints/api_app.py:66-67` | 新增一行挂载 | 层序 ExceptionContext → ApiGateway → Session |
| `src/interfaces/api/exception_handlers.py:390-460`（`_handle_exception`） | 响应构造抽到共享函数 | 既有响应逐字段零变化（`test_exception_handlers.py` 的精确集合与结构断言全绿） |
| `tests/unit/interfaces/api/test_exception_handlers.py:227-394` | `expected_types` 精确集合相等 | 补五个新类 |
| `tests/unit/domain/exceptions/test_code_ranges.py:125-166` | 子域 → 父域白名单 | 补 `("gateway", "business")` |
| `tests/integration/test_session_middleware_wiring.py:37-56` | 探测路径 `/openapi.json` 经网关需触达限流存储（Redis）——该用例原本不依赖 Redis | 两处探测路径改 `/api/v1/system/health`（网关豁免面），保持不依赖 Redis；层序断言扩展 |
| `tests/environments.py:718-721` | 网关配额没有测试缺省时，既有套件全部共享 `127.0.0.1` 的 IP 桶——全量并行下必然互撞 | `os.environ.setdefault` 宽松缺省 + 回归锁 |
| `tests/integration/test_integration_rest_api.py`（17 处 `create_app()`）、`tests/acceptance/test_acceptance_rest_api.py`（`_real_app`，`:460`） | 全部请求改经网关：真实令牌经共享认证依赖，IP 桶取测试缺省 | 预期零改动全绿；出现差异按回归修复根因（不得以放宽网关或缺省值规避） |
| `tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix`（`:243-304`）、`_AUTH_EXEMPT_PATHS`（`:156-158`） | 矩阵把单条路由装入隔离应用（无网关）——继续证明路由级依赖独立可校验 | 零改动；`_AUTH_EXEMPT_PATHS` 成为网关透传面对账的单一事实源 |
| `tests/unit/architecture/test_arch_rest_api.py:26-53`、`:140-166`、`:180-209` | AST 端点矩阵与禁 import 守护只覆盖 7-2 的 9 个模块 | 零改动；本 Story 新模块的同类守护写在 `test_arch_api_gateway.py` |
| `tests/integration/test_integration_rest_api.py` 的 `_admin_headers`（直签 admin 令牌） | 现状经网关可通过（验签通过、黑名单未命中）；Story 91-3 落地后 401 | 本 Story 不动（91-3 回归面已点名） |
| `docs/architecture/architecture.md:545-553`、`:3664-3669` | ADR-010 修订；Story 91-3 Subtask 0.5 认领签发/验签分层句 | 后落地者在前者文本之上追加，不覆盖 |
| `docs/api/openapi.yaml` | 新增组件级响应与 info 说明段 | 不新增 path/operation；`TestRuntimeOpenApiReconciliation`（`tests/contracts/test_api_contract_rest_api.py:312-433`）的对账域不变 |
| Story 1-12（`stories/1-12-equilibrium-level-3-compliance.md:714-715`、`:904`、`:912`） | 阻塞项 Subtask 5.24/5.25 | 就地加注「由 Story 7-3 承接完成」 |
| `tests/unit/infrastructure/config/test_k8s_config.py:52-63` | 断言 ServiceMonitor 端点路径等于 `/metrics` | 随改，并在同文件补探针、注解、占位模式断言 |
| `tests/unit/infrastructure/config/test_auth_config.py:17-31`、`:60-100` | `AuthConfig` 新增两个键后的缺省值断言 | 同步 |
| `.env.example:14-17` | 认证段新增两键 | 追加 |
| `src/composition_root.py:515-530`（`auth_service` 工厂） | 直构改为经 `load_auth_config()`；与 Story 91-3 对同一注册块的注入改动叠加 | 只动 `:519-520`；后落地者追加 |
| `src/infrastructure/security/jwt_service.py:47-69`、`:95-133`、`:135-159` | `_decode`、两处 `encode`、`verify_token` | 与 91-3 的行级边界见 Dev Notes「设计要点」 |
| k3s dev/test/prod（自动同步，约 15–20 分钟） | 入口默认启动 REST，而集群没有依赖服务与密钥——Pod 会起来即崩 | base Deployment 的占位模式环境变量必须与新镜像同一提交到达（DC-13）；同步后以只读 `kubectl get pods -A` 留痕 |
| `deploy/kubernetes/metrics/prometheus.yaml:172-213` | 两个应用任务的抓取路径为缺省的 `/metrics` | 改为 `/api/v1/system/metrics` |
| `tests/deploy/test_ci_cd_pipeline.py:391-403` | 只断言入口脚本存在且可执行 | 不受影响；不在四目录回归内 |
| `docs/delivery/QUICK_SETUP.md`、`LINUX_INSTALLER.md` | 访问地址与端口说明 | 随安装脚本同步 |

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

**待修改的文件/To Be Modified (Dev Story 实施):** 见「项目结构说明」与「回归面清单」；移除 `AuthValidationResult`（`src/domain/value_objects/api_security_result.py` 及包导出）与 `tests/contracts/test_port_contract_equilibrium.py` 的 `TestAPISecurityServicePort`。交付面修改：`scripts/entrypoint.sh`、`deploy/docker/dockerfile.app`、`deploy/kubernetes/apps/sisys/base/` 下的 `deployment.yaml`、`service.yaml`、`prometheus-servicemonitor.yaml`、`deploy/kubernetes/metrics/prometheus.yaml`、`delivery/sisys-linux-installer/linux/` 下的 `docker-compose.yml`、`install.sh`、`.env.example`、`configs/traefik/traefik.yml`、`delivery/sisys-linux-installer/tests/verify_install.sh`。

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
| **优先级** | P0-3（epics 执行优先级；关键路径「7.1 ∥ 7.2 → 7.3」，`epics_v1.0.md:4094`） |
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
| OD-1 | **网关形态与 ADR-010 字面不同** — 描述：ADR-010 与 epics 的 Given 写的是外置网关「Kong/Traefik」；本 Story 落地为进程内网关链（`create_app()` 装配），Traefik 只承担传输层入口（Linux 安装包内随本 Story 配置可达）。OSS Traefik 缺角色路由与注入检测，JWT 插件属商业版，Kong OSS 限流无令牌桶 — 触发条件：首次生产部署（届时评估在 Traefik 叠加 IP 级粗粒度限流与安全头作为第一道防线）— 归宿：交付加固专项 — 承接方：届时立项（本条随 Story 实施登记 `deferred-work.md`） | 交付加固专项 |
| OD-2 | **epics 名义测试文件不落位** — 描述：epics 指定 `tests/unit/interfaces/test_api_gateway.py`、`tests/integration/test_api_gateway_integration.py`、`tests/e2e/test_api_gateway_e2e.py`；按项目四目录规范与功能性命名落位（映射见「测试分类与归属」注记），端到端语义由验收承载 — 触发条件：`tests/e2e/` 目录启用时 — 归宿：Story 维护期 — 承接方：本 Story 收尾注记 | — |
| OD-3 | **PT-03 防伪造 X-Tenant-ID 无法在本 Story 闭环** — 描述：7-2-OD-8（`deferred-work.md:467`）把 PT-03 归到 7-3，但 JWT 无租户声明、`User` 实体无租户字段，网关没有可信租户来源可提取注入。补偿控制：限流键不取 `X-Tenant-ID`（PT-15 闭合）、文档端点与指标端点在入口收口；差距：文档族 8 个端点仍按客户端头选取租户，跨租户读写只能由多租户专项关闭 — 触发条件：多租户专项立项（须在 Story 91-3 之后——租户应进会话快照而非仅令牌声明）— 归宿：多租户专项 — 承接方：届时立项 | 多租户专项 |
| OD-4 | **限流缺省值与 `GATEWAY_*` 配置字段属架构扩展** — 描述：PRD、epics 与 architecture.md 对速率/突发数值零定义，NFR-IF-05「速率限制准确率 100%」无口径；13 个配置字段在架构中无既有定义 — 触发条件：压测基线到位或架构评审 — 归宿：架构评审 — 承接方：ADR-010 修订文本登记缺省值，评审时复核 | 架构评审 |
| OD-5 | **openapi 不逐操作挂 429/413 响应引用** — 描述：只在 `components.responses` 定义并在 `info.description` 说明；7-2 的约束性声明「7-3 不扩契约」与既有对账用例的稳定面优先 — 触发条件：契约治理专项（Story 7.6 协同）— 归宿：契约治理专项 — 承接方：届时立项 | 契约治理专项 |
| OD-6 | **Windows 与 macOS 安装包不随本 Story 收口** — 描述：两包是与 Linux 版互不复用的独立副本，没有 Traefik，镜像名与文档停留在旧版本，环境变量名同样与应用不符（用户裁定：收口范围为 Linux 安装包 + k3s 清单口径）— 触发条件：安装包治理专项立项 — 归宿：安装包治理专项 — 承接方：届时立项（Task 0 落档 `deferred-work.md`） | 安装包治理专项 |
| OD-7 | **CORS 策略不在本 Story** — 描述：7-2（`:721`）把「CORS 零配置」归到 7-3/部署面；本 Story 没有合法来源清单，预设即臆测 — 触发条件：浏览器前端接入立项（Story 7.4、Epic 21/22）——届时预检请求（OPTIONS）须在路由策略中透传 — 归宿：前端集成专项 — 承接方：届时立项 | 前端集成专项 |
| OD-8 | **refresh/logout 弱形态收口的归宿由 7-3 改判 91-3** — 描述：7-2（`:84`）注记「既有弱形态…收口归 7-3」；应用侧的端点语义改造（登出吊销会话、刷新轮换、补 401/503）已由 Story 91-3 承载，网关侧只负责把它们列入透传面（台账约束②）— 触发条件：Story 91-3 实施 — 归宿：Story 91-3 — 承接方：Story 91-3 | — |
| OD-9 | **注入检测不扫描请求体** — 描述：`interface-design.md:1512` 要求防 SQL/XSS 注入，未限定范围；本 Story 只检路径、查询串与请求头——文档正文天然含代码与 SQL 样例，请求体由应用层 Schema 校验与参数化查询防护 — 触发条件：安全检测引擎专项（WAF 或 ML 分类器）立项 — 归宿：安全检测引擎专项 — 承接方：届时立项（`InjectionDetectorPort` 即替换点） | 安全检测引擎专项 |
| OD-10 | **性能口径与可用性的承载方式属架构扩展** — 描述：epics「Gateway 路由延迟 P95<50ms」无测量对象定义，architecture.md 无对应 NFR（「路由决策延迟」特指 UDMR）；「API 可用性≥99%」不可在测试中证明 — 触发条件：性能基线专项或架构评审 — 归宿：架构评审 — 承接方：同 OD-4 | 架构评审 |
| OD-11 | **网关时延指标与拒绝事件不进指标体系与事件总线** — 描述：`MetricsPort` 无通用计数器与直方图，拒绝事件只经异常指标与结构化日志呈现；拒绝不发布领域事件 — 触发条件：可观测性专项（7-2 OD-9 关联）或安全事件管道立项 — 归宿：可观测性专项 — 承接方：届时立项 | 可观测性专项 |
| OD-12 | **等保接线遗留不随本 Story 清除** — 描述：`storage_encryption_service`、`container_security_service` 两个幽灵端口与 `equilibrium_security` 路由挂载（该路由以模拟数据作答——`equilibrium_security.py:237-248`，`/intrusions/stats` 被先声明的 `/intrusions/{event_id}` 遮蔽——`:258`、`:325`）仍归等保合规接线专项；`7-2-DF3` 的论据就地勘正 — 触发条件：等保合规接线专项立项 — 归宿：等保合规接线专项 — 承接方：届时立项 | — |
| OD-13 | **k3s 运行环境不在本 Story** — 描述：集群内没有应用的任何依赖服务与 Secret，入口以显式占位模式过渡（`SISYS_ENTRYPOINT_MODE=placeholder` 写入 base Deployment）；IngressRoute、各环境 Secret、依赖服务、REST 进程内存上限与 `JWT_SECRET_KEY` 的注入方式都待专项 — 触发条件：k3s 运行环境专项立项（届时移除占位模式环境变量与对应断言）— 归宿：k3s 运行环境专项 — 承接方：届时立项 | k3s 运行环境专项 |
| OD-14 | **角色路由只做粗粒度功能级** — 描述：`interface-design.md:1511` 要求「精细路由控制」；网关只覆盖 admin 路由族的功能级授权（OWASP API5），对象级与属性级授权（API3）留在应用层 — 触发条件：授权深度治理立项 — 归宿：授权深度治理专项 — 承接方：届时立项 | 授权深度治理专项 |
| OD-15 | **实施指南引用悬空** — 描述：epics（`:2732-2733`）指向 `sdd-tdd-fusion-guide.md` 的「接口层测试示例」，该节不存在 — 触发条件：Story 维护期 — 归宿：维护期随手项 — 承接方：本 Story 收尾注记 | — |
| OD-16 | **Linux 安装包 HTTPS 取 Traefik 默认自签证书** — 描述：路由可达但浏览器告警，未提供客户证书的挂载点（用户裁定）— 触发条件：出现企业证书需求 — 归宿：安装包治理专项 — 承接方：届时立项 | 安装包治理专项 |
| OD-17 | **同族遗留不随本 Story 修复（新发现）** — 描述：①三个 overlay 的 `kustomization.yaml` 重复 `patches:` 键，Deployment 补丁全部不生效；②ServiceMonitor 不在 kustomization 资源列表且 `matchNames` 与实际命名空间不符，Prometheus `sisys-app` 任务的标签选择器与 Service 实际标签不符；③`dockerfile.app:43` 构建期类型检查用了 `--ignore-missing-imports` 并以 `\|\| echo` 吞掉结果；④应用没有首个管理员账号的初始化路径，而安装脚本打印 admin 凭据；⑤安装包 `.env.example:5` 的仓库地址与 `install.sh:434` 写入的不一致；⑥交付形态没有嵌入服务 — 触发条件：随各自专项立项 — 归宿：分属 k3s 运行环境、安装包治理、构建链治理专项 — 承接方：届时立项 | — |
| OD-18 | **访问令牌只部分对标 RFC 9068** — 描述：补齐 `typ=at+jwt` 与 `iss`/`aud` 的签发和校验，但不加 `client_id` 声明（本仓无 OAuth 客户端概念）、不强制 RS256（密钥形态见 DC-10）；`jti` 由 Story 91-3 补 — 触发条件：接入外部资源服务器或授权服务器时 — 归宿：安全加固专项 — 承接方：届时评估 | 安全加固专项 |

### 🔧 文档审查修复 Docs Review Fixes [文档审查/修订必选]

> 如果本 Story 经过 `bmad-review-adversarial-general` 审查，在此记录所有对故事文件的修复项。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| — | （尚未经文档审查） | — | — |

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

**故事版本/Story Version:** v1.1.1
**创建日期/Created:** 2026-11-30
**最后更新/Last Updated:** 2026-11-30
**更新说明/Description:**
- v1.1.1: 用户补充裁定落档（2026-11-30）——①CI 的镜像构建不新增镜像结构冒烟：删除 Task 9 的循环 D 与 Subtask 9.13–9.16，AC-11、链路接线断言清单、追溯矩阵、项目结构与文件清单同步，REST 入口在最终镜像内的可达性改由 AC-12 的实机验收证明；②`deploy/kubernetes/argocd/image-updater-config.yaml:30` 的明文镜像拉取令牌已由用户删除（改存 Kubernetes Secret）：从 OD-17 及 Subtask 0.8、12.6 的登记项中移除，立项事实第 27 条改记为已解决；③其余代定默认项经用户确认，记入「用户裁定」第 8 条。
- v1.1.0: 用户裁定落档（2026-11-30）——①交付拓扑在 7-3 内收口：镜像入口默认启动 REST 并保留显式占位开关、k3s 清单口径对齐并以占位模式过渡、Linux 安装包做运行契约对齐与补 RabbitMQ、生成密钥、Traefik 可达、关闭 8080 直连（新增 AC-11、AC-12 与 Task 9、Task 10，DC-13 ~ DC-15）；②`AuthConfig.validate()` 在组合根接线处 fail-fast，访问令牌补 `iss`/`aud`/`typ` 并严格校验（新增 AC-10 与 Task 8，DC-11、DC-12）；③PT-03 归宿、与 91-3 的先后、限流缺省值、C5 四项按原裁定确认。原 Task 8、Task 9 顺延为 Task 11、Task 12；立项调研事实补第 20–27 条（交付形态从未运行真实应用、镜像运行用户不存在、k3s 无依赖服务、认证配置未强制等）；偏离声明表重排（OD-6、OD-13 改写，新增 OD-16 ~ OD-18）。
- v1.0.0: 创建故事文件（来源：epics Story 7.3 与 ADR-010、Story 1-12 阻塞项 Subtask 5.24/5.25、Story 7-2 代码审查留项与「7-3 立项前置清单」；七路并行调研——部署边缘、认证现状、可复用端口、故事模式与测试基建、组合根与异常、设计文档、外部资料——关键代码事实经主会话独立复核）
