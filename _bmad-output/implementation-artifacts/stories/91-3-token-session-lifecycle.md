# Story 91.3: 令牌与会话生命周期治理（刷新令牌轮换·重用检测·无操作会话超时·角色变更即时生效）

**Status:** `ready-for-dev`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→重构循环，禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。
> 来源：Story 1.9 审查记录「待实现项」（Refresh token 安全问题——角色撤销后绕过风险、token rotation 缺失，`stories/1-9-rbac-permission-management.md:1008`）、Story 1.12 未勾选的会话超时验收项（`stories/1-12-equilibrium-level-3-compliance.md:97`）、Story 7-2 代码审查留项 `7-2-DF31`/`DF32`/`DF33`（`deferred-work.md:503-505`）。用户裁定（2026-11-29）：现在立项、范围扩大、做真正的轮换。

---

## 📖 Story 描述

**As a** 安全工程师,
**I want** 应用侧认证服务以服务端会话记录统管令牌生命周期——刷新令牌每次使用即轮换、重用即吊销整个会话、30 分钟无操作即失效、角色变更在令牌到期前生效,
**So that** 被窃取的刷新令牌无法在 7 天内持续换发访问令牌、长期闲置的会话不再存活、角色撤销不被「令牌到期才生效」绕过。

### 业务价值

- **收口一个自 Story 1.9 评审起就开放的缺口**：刷新令牌缺失轮换与重用检测（1-9:1008，2026-05-04 登记），经 7-2 审查再次登记后由本 Story 承接
- **让已宣称完成的合规项成真**：「30 分钟无操作会话失效」在 1.9 被勾选完成、1.12 留有验收项，但配置项在生产代码里零消费点——本 Story 使其真正生效并订正两处勾选口径
- **把角色撤销的生效时点从「令牌到期」提前到「下一次请求」**：消除角色撤销后的绕过窗口（访问令牌 24 小时、刷新令牌 7 天）
- **破坏性变更的最低成本窗口**：REST API 目前没有部署编排、没有外部集成方——对集成方可见的契约变更（刷新返回新令牌）现在做代价最低

### 立项调研事实（2026-11-29 实测，Story 编写依据）

1. **刷新令牌是静态的**：`AuthServiceImpl.refresh_token`（`src/infrastructure/security/auth_service_impl.py:250-305`）只签发新访问令牌（L301），刷新令牌本身 7 天内（`jwt_refresh_expiration_days=7`）可反复使用；`/auth/refresh` 响应不含刷新令牌（`src/interfaces/api/auth.py:292-301`）。
2. **轮换骨架是死代码**：认证服务已预留 `refresh_token_store` 协作位与重用检测分支（L270-279），但全仓无该端口的 Protocol、无实现、无注册；组合根只注入到 `token_blacklist`（`src/composition_root.py:515-530`）。
3. **「仅接入存储」不可行**：刷新令牌不轮换时，接入重用检测后合法用户第二次刷新就会被判为重用——必须同改端口签名（`refresh_token(...) -> str`，`src/domain/ports/auth_service.py:70`）、端点响应与 OpenAPI 契约。
4. **现有「令牌族」按用户而非按会话**：`_revoke_user_token_family`（L341-361）只把该用户的刷新令牌 jti 标记为已用，不拉黑访问令牌；访问令牌的声明里没有 jti 与会话标识（`jwt_service.py:95-101`），已签发的访问令牌在到期前仍然有效。
5. **会话超时未生效**：`session_timeout_minutes=30`（`src/infrastructure/config/auth.py:44`，环境变量 L81）在 `src/` 内除定义、文档、repr 与读取外零消费点，`validate()`（L84-103）不校验该项；唯一「实现」是等保测试类内自证的判定函数（`tests/unit/infrastructure/security/test_dengbao_compliance.py:221`）；RBAC 验收的「会话超时验证」场景（`.feature:226`）校验步骤是空操作（`.py:1725-1728`）。
6. **角色只在两个时点进入令牌**：登录（L130）与刷新（L298）；`verify_token`（L232-248）不重载角色。仓内授权判定全部按角色名进行（`current_user.has_any_role(...)`，`src/interfaces/api/` 共 6 处），权限串不参与判定；用户角色分配的写路径是 `PermissionServiceImpl.assign_role/revoke_role`（`src/infrastructure/security/permission_service_impl.py:115`、`:139`），`RoleService` 没有分配/撤销用户角色的方法。
7. **签发在应用侧、网关只验签**：`_bmad-output/planning-artifacts/or.md:72`「接收登录命令，验证用户凭证，加载 RBAC 权限，生成 JWT 令牌」；`docs/architecture/arch-appendix.md:1134` 网关职责为「提取 JWT → 验证 → 注入 X-Tenant-ID」。ADR-010（`docs/architecture/architecture.md:545-555`）对认证只有「统一认证（OAuth 2.1/JWT）」一行，未写签发与校验分层。
8. **休眠的绕过路径**：`src/infrastructure/security/permission_middleware.py:61` 直连 `jwt_service.verify_token`，不经认证服务（当前无路由引用；测试 `tests/unit/infrastructure/security/test_permission_middleware.py` 19 用例）。
9. **存储不可达的错误形态失真**：认证依赖把存储异常包成 401「Invalid or expired token」（`src/interfaces/api/auth.py:196-201`）——行为 fail-closed，但运维会误判为令牌问题；`ServiceUnavailableError → 503` 的映射已存在（`src/interfaces/api/exception_handlers.py:223`）。
10. **业界规范**：OAuth 2.1 草案与 RFC 9700 均要求以「刷新令牌轮换」或「发送方约束」检测重放，检测到重用须吊销有效的刷新令牌及其授权；RFC 9700 建议刷新令牌随客户端不活跃而过期；OWASP 要求空闲超时在服务端强制、权限级别变更后更新会话（来源见 Dev Notes「最新技术要点」）。
11. **合规定位**：令牌轮换在 PRD、`epics_v1.0.md` 与架构文档中零命中——本 Story 是安全加固与技术债清偿，不是合规强制项；会话超时是 Story 1.12 由「等保身份鉴别」派生的验收项。
12. **令牌黑名单以令牌字节的哈希为键，可被非规范编码绕过**：python-jose 容忍同一个令牌的多种非规范写法（签名段补等号、夹带等长杂质、仅改末字符尾位），验签照常通过而字节不同——登出吊销整体可被绕过（7-2-DF35·P1，同日热修：`JWTService._decode` 先做规范编码校验，`jwt_service.py:47-69`）。会话记录以签名载荷内的会话标识为键，不受编码变体影响。

---

## ✅ Acceptance Criteria 验收标准

### AC-1: 刷新令牌每次使用即轮换

**Given** 用户已登录并持有有效的访问令牌与刷新令牌
**When** 以当前刷新令牌调用 `POST /api/v1/auth/refresh`
**Then** 响应 200，同时返回新的访问令牌与**新的刷新令牌**（两者绑定同一会话）
**And** 请求中使用的旧刷新令牌立即失效，不能再用于换发；新刷新令牌的有效期不超过会话绝对到期时间

**验证标准/Validation Criteria:**
- [ ] 连续两次刷新得到三互不相同的刷新令牌；第一个与第二个在各自被使用后，再用于刷新均被拒绝（401）
- [ ] `AuthServicePort.refresh_token` 返回 `AuthTokens`（访问令牌 + 刷新令牌），端点响应的 `refresh_token` 字段必填
- [ ] 轮换为原子操作：两个并发请求携带同一刷新令牌时，恰有一个成功（真实 Redis 集成测试，`asyncio.gather`）
- [ ] 新访问令牌与刷新令牌携带同一会话标识声明；会话记录中的「当前刷新令牌标识」更新为新值
- [ ] `expires_in` 由令牌实际有效期计算（登录与刷新两端点），不再硬编码 86400（`src/interfaces/api/auth.py:263`、`:295`）

### AC-2: 重用检测吊销整个会话

**Given** 某会话的刷新令牌已被轮换（旧令牌已失效）
**When** 旧刷新令牌在宽限窗之外再次用于刷新，或出现一个不属于该会话当前/上一任的刷新令牌标识
**Then** 请求被拒绝（401，错误码 `EXCEPTION_205`，`context.reason = "refresh_token_reuse"`）
**And** 该会话被吊销：会话内的访问令牌与新刷新令牌随即全部失效；写入审计事件 `authentication:refresh_token_reuse`

**And** 旧刷新令牌在宽限窗（缺省 30 秒，`REFRESH_REPLAY_WINDOW_SECONDS`，0 关闭）内被重放时，只拒绝该请求（`context.reason = "refresh_token_rotated"`），**不吊销会话**

**验证标准/Validation Criteria:**
- [ ] 重用检测后：旧刷新令牌 401、新刷新令牌 401、会话内访问令牌访问受保护端点 401
- [ ] 宽限窗内重放：401 且会话仍有效（新刷新令牌可继续刷新）；宽限窗设为 0 时同一重放触发吊销
- [ ] 审计事件经 `event_publisher` 发布，`action_type` 为 `authentication:refresh_token_reuse`，载荷不含令牌明文
- [ ] 不属于任何会话的随机刷新令牌：401，不产生吊销副作用

### AC-3: 无操作会话超时

**Given** 用户已登录，会话最近一次活动在 30 分钟之前（`SESSION_TIMEOUT_MINUTES`）
**When** 以会话内访问令牌访问任一受保护端点，或以会话内刷新令牌请求刷新
**Then** 请求被拒绝（401，`context.reason = "session_idle_timeout"`），会话被删除，写入审计事件 `authentication:session_expired`

**And** 会话在 30 分钟内有活动时不受影响；每次通过校验的请求都会刷新会话的最近活动时间

**验证标准/Validation Criteria:**
- [ ] 集成测试：以可注入的时钟构造「最近活动 = 29 分钟前」可通过、「31 分钟前」被拒；认证服务不得直接读取本机时间做判定（时钟经构造参数注入）
- [ ] 超时后刷新令牌不可用（须重新登录）
- [ ] `AuthConfig.validate()` 校验 `session_timeout_minutes` 为正整数
- [ ] 等保测试 `TestSessionTimeout` 改为验证真实行为，删除测试内自证的 `_is_session_expired`

### AC-4: 角色变更在令牌到期前生效

**Given** 用户已登录且持有含角色 `R` 的有效访问令牌
**When** 管理员撤销该用户的角色 `R`，或角色 `R` 被更名
**Then** 该用户的**下一次请求**即按变更后的角色判定，无需重新登录、无需等令牌到期

**验证标准/Validation Criteria:**
- [ ] 撤销角色后：以原访问令牌访问仅角色 `R` 可用的端点得 403；无需重新登录
- [ ] 角色更名后：原访问令牌按新角色名判定
- [ ] 判定依据是会话记录中的角色（每次校验核对「用户角色版本」），令牌声明中的 `roles` 不再作为授权依据
- [ ] 未发生变更时不产生额外的数据库查询（版本键经 Redis 读取）
- [ ] 范围说明：仓内授权判定全部按角色名进行（`current_user.has_any_role(...)`——`src/interfaces/api/` 共 6 处（`audit.py` 1 处、`auth.py` 5 处）），权限串不参与判定；「角色权限串变更」不在本 AC 范围

### AC-5: 登出吊销整个会话

**Given** 用户已登录并持有访问令牌与刷新令牌
**When** 调用 `POST /api/v1/auth/logout`（请求体可带刷新令牌）
**Then** 响应 204，该会话被吊销：会话内的访问令牌与刷新令牌随即全部失效

**验证标准/Validation Criteria:**
- [ ] 登出后访问令牌访问受保护端点 401；刷新令牌换发 401；会话记录在 Redis 中不存在
- [ ] 令牌黑名单机制（`token_blacklist` 端口、`RedisTokenBlacklist` 及其注册）随本 Story 移除，全仓零残留（`grep -rn "token_blacklist\|TokenBlacklist\|BLACKLIST_KEY_PREFIX" src/ tests/` 零命中）；**不与令牌撤销名单并存**（用户裁定 2026-11-29，依据见 Dev Notes「关键架构决策」DC-1）
- [ ] 本 Story 部署前签发的令牌（无会话标识声明）一律判为无效，用户须重新登录

### AC-6: 认证存储不可达时的错误形态

**Given** Redis 不可达
**When** 请求携带格式合法的令牌访问受保护端点，或调用登录/刷新/登出
**Then** 响应 503（`ServiceUnavailableError`，经统一异常处理器映射），不返回 401

**验证标准/Validation Criteria:**
- [ ] 认证依赖只把领域异常原样上抛；`ServiceUnavailableError` 不再被包成 `AuthenticationError`（`src/interfaces/api/auth.py:196-201`）
- [ ] 令牌本身无效/过期/会话失效时仍为 401（两类原因可区分）
- [ ] 行为保持 fail-closed：存储不可达时任何令牌都不得被放行
- [ ] 验收层以服务级 BDD 覆盖：真实 `RedisAuthSessionStore` 持有指向不可达端点的真实 Redis 客户端（短连接超时），断言抛 `ServiceUnavailableError`——不使用替身；503 状态码映射由单测 `test_auth_dependency.py` 覆盖

### AC-7: 认证入口单一化与架构落档

**Given** 休眠的 `permission_middleware` 直连 JWT 服务校验令牌
**When** 本 Story 完成
**Then** 仓内除 `auth_service_impl.py` 外没有任何代码直接调用 `JWTService.verify_token`；该中间件改经认证服务校验（已吊销/已超时的令牌被拒绝）

**And** ADR-010 补充「令牌签发与生命周期在应用侧认证服务，网关只做验签，登录/刷新/登出端点透传到应用，网关验签不替代应用的会话校验」的分层决策

**验证标准/Validation Criteria:**
- [ ] 架构守护（import 级，而非按方法名匹配——`auth.py` 对认证服务的调用同样叫 `verify_token`）：`src/` 内除组合根与 `auth_service_impl.py` 外，没有任何文件导入或引用 `JWTService`（现存违规点：`permission_middleware.py:17`）
- [ ] `docs/architecture/architecture.md` ADR-010（L545-555）补充分层决策；附录索引（L3664-3669）同步
- [ ] OpenAPI：`/auth/refresh` 描述改写（现写「当前版本无令牌轮换与重用检测」，L200）、`TokenResponse.refresh_token` 必填（L2210）、`/auth/refresh` 与 `/auth/logout` 补 401/503 响应；契约对账测试通过

---

## 🏗️ SDD+TDD 融合开发

> ⚠️ **关键约束：** 每个 Task 必须独立完成完整的 TDD 循环（红→绿→重构），禁止将测试编写与代码实现分离到不同 Task。

### SDD 规范定义（Task 0 — 必选前置）

> **执行顺序：** Task 0 必须在所有实现 Task 之前完成。SDD 规范是后续 TDD 测试的输入来源。

#### 领域事件 Schema (Domain Events)
- [ ] 事件定义位于 `src/domain/events/`
- [ ] 使用标准库实现领域事件校验（如 dataclass / Enum / 自定义验证），禁止在领域层依赖 Pydantic
- [ ] 事件命名符合规范（`[Aggregate][EventName]`，如 `UserCreated`）
- [ ] 复用既有 `AuditEvent`（`src/domain/events/audit_events.py`），不新增事件类；在 `AuditActionType`（同文件 L31，认证类成员 L38-41）新增两个成员：`AUTHENTICATION_REFRESH_TOKEN_REUSE = "authentication:refresh_token_reuse"`、`AUTHENTICATION_SESSION_EXPIRED = "authentication:session_expired"`；核对既有遍历该枚举的断言并同步（`tests/acceptance/test_acceptance_equilibrium_level_3_compliance.py:464`）

#### 数据模型 (Data Models)
- [ ] 模型定义位于 `src/domain/entities/` 或对应层
- [ ] 新增值对象 `AuthSession`（frozen dataclass，`src/domain/entities/auth_session.py`，仅标准库）：`session_id: UUID`、`user_id: UUID`、`username: str`、`issued_at: datetime`、`last_activity_at: datetime`、`absolute_expires_at: datetime`、`refresh_jti_current: str`、`refresh_jti_previous: str | None`、`refresh_previous_retired_at: datetime | None`、`roles: tuple[str, ...]`、`user_role_version: int`
- [ ] 新增结果类型（定义在端口模块，仅标准库）：`SessionTouchResult`（`ACTIVE` / `MISSING` / `IDLE_EXPIRED` / `ABSOLUTE_EXPIRED`）、`SessionTouchOutcome`（frozen dataclass：`status: SessionTouchResult`、`session: AuthSession | None`——仅 `ACTIVE` 时非 None，携带 `absolute_expires_at` 等快照）、`RefreshRotationResult`（`ROTATED` / `SESSION_MISSING` / `RETIRED_IN_REPLAY_WINDOW` / `REUSE_DETECTED`）
- [ ] `TokenPayload`（`src/domain/value_objects/token_payload.py:17-33`）新增带缺省值的 `session_id: UUID | None = None` 与 `jti: str | None = None`；`from_jwt_claims`（L48）同步映射
- [ ] JWT 声明：访问令牌在现有声明上增加 `jti` 与 `sid`（`src/infrastructure/security/jwt_service.py:95-101`）；刷新令牌增加 `sid`（L125-131，`jti` 已有）；解码统一经 `_decode`（L47-69，含规范编码校验）——新增的声明读取方法不得绕过它直接调用 `jwt.decode`

#### 统一端口定义注册与管理 (Port Contract)
- [ ] 端口契约定义位于 `src/domain/ports` 与 `src/application/ports`
- [ ] 端口注册中心位于 `src/domain/ports/registry.py`，所有端口必须登记为 `PortSpec`
- [ ] 端口实现仅可在 `src/composition_root.py` 统一注册，禁止业务代码直接实例化具体实现
- [ ] 端口解析器位于 `src/domain/ports/resolver.py`，业务代码只通过抽象解析实现
- [ ] 端口契约门禁位于 `src/domain/ports/contract_gate.py`，端口变更必须通过兼容性检查
- [ ] 端口契约测试通过（`tests/contracts/test_port_contract_auth_security.py`）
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
| `auth_session_store`（新增） | v1.0.0 | `AuthSessionStorePort`（`src/domain/ports/auth_session_store.py`） | `RedisAuthSessionStore`（`src/infrastructure/security/auth_session_store.py`） | SINGLETON | security-team | 会话记录：建/读/活跃判定/刷新令牌轮换/角色快照更新/吊销 |
| `user_role_version_store`（新增） | v1.0.0 | `UserRoleVersionStorePort`（`src/domain/ports/user_role_version.py`） | `RedisUserRoleVersionStore`（`src/infrastructure/security/user_role_version_store.py`） | SINGLETON | security-team | 用户角色分配版本的读取/递增 |
| `auth_service`（既有） | 按契约门禁的不兼容变更规则递增 | `AuthServicePort`（`src/domain/ports/auth_service.py`） | `AuthServiceImpl` | SINGLETON | security-team | `refresh_token` 返回类型由 `str` 改为 `AuthTokens`（L70） |
| `token_blacklist`（既有） | — | — | — | — | — | **移除**（会话记录取代逐令牌黑名单） |
| `event_publisher`（既有，`src/composition_root.py:609`） | 不变 | — | — | — | — | 注入 `auth_service`，使认证审计事件真正发布（现为 None，`_publish_audit_event` 直接返回） |

**`AuthSessionStorePort` 方法契约**

| 方法 | 语义 | 原子性要求 |
|------|------|------------|
| `async create(session: AuthSession) -> None` | 写入新会话；`session_id` 已存在即抛 `EntityValidationError` | `SET` 整条记录 + TTL |
| `async get(session_id: UUID) -> AuthSession \| None` | 读取会话 | — |
| `async touch(session_id, *, now, idle_timeout: timedelta) -> SessionTouchOutcome` | 判空闲与绝对到期、更新最近活动时间、续 TTL，一步完成；超时即删除会话键并返回对应状态 | **单次 Redis 往返**（Lua 脚本） |
| `async rotate_refresh(session_id, *, presented_jti, new_jti, now, replay_window: timedelta) -> RefreshRotationResult` | 四态判定（脚本自行从会话键读取当前/上一任标识与退役时刻）：会话不存在→`SESSION_MISSING`；当前令牌→轮换（写入新标识、上一任标识与退役时刻，更新最近活动时间）；上一任且在宽限窗→拒绝不吊销；其余→重用并删除会话 | **单次 Redis 往返**（Lua 脚本，比较与写入不可分割；禁止由调用方先读后传） |
| `async update_roles(session_id, *, roles, user_role_version) -> None` | 角色变更后更新会话快照 | 与 `touch` 同键 |
| `async revoke(session_id: UUID) -> bool` | 删除会话，返回是否存在 | — |

**`UserRoleVersionStorePort` 方法契约**：`async bump_user_role_version(user_id: UUID) -> int`、`async get_user_role_version(user_id: UUID) -> int`。版本键不设过期（值单调递增；键数量与曾登录用户数同阶）。

**Redis 键命名（沿用仓内惯例 `build_key`，`src/infrastructure/storage/redis/key_builder.py:11`——格式 `sisys:{namespace}:{parts}`，不得另起前缀）**：会话键 `build_key("auth_session", str(session_id))`；用户角色版本键 `build_key("auth_user_role_version", str(user_id))`。

**调用序列（认证服务内部，实现须遵守）：**
- 校验 `verify_token(token)`：验签与过期 → `touch`（取回会话快照）→ 核对会话快照的 `user_role_version` 与 `get_user_role_version`，不一致则从用户角色仓储重载角色并 `update_roles` → 以会话快照中的用户名与角色构造 `TokenPayload`
- 刷新 `refresh_token(token)`：验签与过期 → `touch`（空闲或绝对到期的刷新令牌在此被拒；取回 `absolute_expires_at`）→ `rotate_refresh` → 新访问令牌与新刷新令牌的有效期均取 `min(标准有效期, absolute_expires_at)`——登录签发同理（会话刚建立时即标准有效期）
- 登出 `logout(token, refresh_token)`：取访问令牌（缺省时取刷新令牌）的会话标识 → `revoke` → 审计事件

**Lua 脚本注意**：Redis 对不存在的字段返回空回复，在 Lua 中是 `false` 而不是 `nil`——判空统一写 `if not value`。

#### 领域异常契约 (Domain Exception Contract)

> **原则**：异常是领域契约的一部分。本 Story 新增/修改的领域异常必须在 Task 0 中完成设计，禁止在实现 Task 中临时定义。
> **适用范围：** 本清单仅针对定义在 `src/domain/exceptions/` 下、继承自 `DomainError`（别名 `BaseException`）的**领域异常**。
> **不在本清单范围：** FastAPI/Pydantic 框架原生异常、第三方 SDK 原始异常（由 `ErrorMapper` 映射）。
> **禁止 `raise ValueError`：** 所有验证失败均使用领域异常体系。
> 完整检查清单与全量异常分类详见 [`sisys-uni-exception-design.md §3.12`](../architecture/sisys-uni-exception-design.md#312-异常注册检查清单)。

- [ ] 归属模块与基类 — **本 Story 零新增异常类**，全部复用既有异常：

| 场景 | 异常（既有） | HTTP | `context` |
|------|--------------|------|-----------|
| 令牌无效/过期、会话不存在或已吊销 | `AuthenticationError`（`EXCEPTION_205`，`business_exceptions.py:45`） | 401 | `reason="invalid_token"` / `"session_revoked"` |
| 会话空闲超时 | 同上 | 401 | `reason="session_idle_timeout"` |
| 会话绝对到期 | 同上 | 401 | `reason="session_expired"` |
| 刷新令牌已轮换（宽限窗内重放） | 同上 | 401 | `reason="refresh_token_rotated"` |
| 刷新令牌重用 | 同上 | 401 | `reason="refresh_token_reuse"` |
| 认证存储不可达 | `ServiceUnavailableError`（`external_exceptions.py:48`，映射见 `exception_handlers.py:223`） | 503 | `component="auth_session_store"` |
| `create` 时会话标识冲突、配置项非法 | `EntityValidationError`（242）/ `ConfigurationError`（101） | — | — |

- [ ] 唯一编码分配 — 不涉及（无新增编码）
- [ ] 构造器参数设计 — `context` 键固定为上表取值；消息不包含令牌或其片段
- [ ] 消息安全性审查 — 错误消息面向调用方可理解，不泄露 Redis 地址、键名、SQL/堆栈等内部实现细节
- [ ] 编码注册 — 不涉及
- [ ] 导出完整性 — 不涉及
- [ ] 测试覆盖 — `poetry run pytest tests/unit/domain/exceptions/ -v` 与 `tests/unit/interfaces/api/test_exception_handlers.py` 保持通过
- [ ] BDD 验收场景 — 异常路径的 Gherkin 场景纳入 Edge Cases（见下方「验收标准 Gherkin」）

#### API 契约 (API Contract)
- [ ] 遵循 OpenAPI 标准的 API 契约定义位于 `docs/api/openapi.yaml`
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_rbac.py`、`tests/contracts/test_api_contract_rest_api.py`——`/auth/refresh` 与 `/auth/logout` 已在对账域，`_AUTH_PATHS` L180）
- [ ] API 版本管理正确（`/api/v1/[resource]`）
- [ ] `/auth/refresh`（L195-219）：响应 `TokenResponse` 的 `refresh_token` 必填；描述改写为轮换语义并写明「客户端必须在每次刷新后保存新的刷新令牌，旧令牌立即失效」；补 401（四类原因）与 503
- [ ] `/auth/logout`（L221-241）：描述改为「吊销当前会话（会话内全部令牌失效）」；补 401 与 503
- [ ] `TokenResponse`（L2210）：`refresh_token` 由可选改为必填
- [ ] 破坏性变更不做弃用期：REST API 当前无部署编排、无外部集成方（登记为 OD-1）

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

> 本 Story 的落点：`AuthSession`、两个端口 Protocol 与结果枚举在 **domain**；`RoleService` 的版本递增调用在 **application**（只依赖端口抽象）；Redis 实现与认证服务实现在 **infrastructure**；端点与认证依赖在 **interfaces**。

#### 验收标准 Gherkin (Acceptance Tests)
- [ ] 功能测试文件：`tests/acceptance/test_acceptance_rbac_permission_management.feature`（**沿用既有文件，不新建**——本 Story 的场景与登录/刷新/登出/会话超时同族）
- [ ] 步骤实现文件：`tests/acceptance/test_acceptance_rbac_permission_management.py`
- [ ] 业务方评审通过
- [ ] 所有场景覆盖（Happy Path + Edge Cases）

**Task 0 新增/改写的场景（功能文件现有 37 场景；新增 8、改写 3、收尾 2）：**

| 场景名（中文，逐字用于绑定） | 类型 | 对应 AC | 说明 |
|------------------------------|------|---------|------|
| 刷新令牌每次使用后即轮换 | Happy Path | AC-1 | 新增 |
| 并发刷新同一令牌恰有一个成功 | Edge | AC-1 | 新增 |
| 宽限窗内重放旧刷新令牌被拒绝且不吊销会话 | Edge | AC-2 | 新增 |
| 刷新令牌重用导致整个会话被吊销 | Edge | AC-2 | 新增 |
| 会话空闲超过三十分钟后访问令牌失效 | Edge | AC-3 | 新增（时间推进方式：以测试自有的真实 Redis 客户端把该会话的最近活动时间直写为 31 分钟前，再以真实认证服务校验） |
| 会话空闲超时后刷新令牌不可用 | Edge | AC-3 | 新增（同上） |
| 角色撤销后在用访问令牌即时失去对应权限 | Edge | AC-4 | 新增 |
| 认证存储不可达时抛出服务不可用异常 | Edge | AC-6 | 新增（服务级 BDD：真实 `RedisAuthSessionStore` 持指向不可达端点的真实 Redis 客户端，断言抛 `ServiceUnavailableError`——不使用替身；503 状态码映射由单测 `test_auth_dependency.py` 覆盖） |
| 刷新令牌获取新 access token（既有，`.feature:62`） | 改写 | AC-1 | 步骤 `.py:533-550` 与断言 `:744`（现断言返回值为 str）改为断言得到访问令牌**与新的刷新令牌** |
| 登出使 token 失效（既有，`.feature:73`） | 改写 | AC-5 | 两个 Then 改为「该会话被吊销」「会话内访问令牌与刷新令牌均被拒绝」；步骤 `.py:762`、`:774` 改断会话记录不存在与校验被拒；「提交登出请求」步骤（`.py:553-575`）移除对令牌黑名单键前缀的引用（L558）；第三个 Then「该 token 的非规范编码变体同样被拒绝」（`.feature:78`，步骤 `.py:786`）**保留**——规范编码校验不随黑名单移除 |
| 会话超时验证（既有，`.feature:226`） | 改写 | AC-3 | `.py:1586-1589`、`:1665-1678`、`:1725-1728`、`:1762-1766` 四个空操作/弱断言步骤补实为真实行为断言 |
| 源码交付完成清单确认 / 测试交付完成清单确认 | 收尾 | 全部 | 新增（Task 6） |

**BDD 步骤实现约束：**
- 步骤函数使用 `event_loop.run_until_complete()` 运行 async 测试
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- **Edge Cases 必须包含异常路径** — 每个资源端点的 Gherkin 场景至少覆盖：资源不存在（404）、权限不足（403）、资源冲突（409），响应体验证 `error.code` + `error.message` + `request_id`
- 验收用真实服务：`resolver` 夹具为每个场景返回独立的 `Resolver()`（`tests/fixtures.py:369-370`），认证服务经 `resolver.resolve("auth_service")` 取真实实例（组合根 SINGLETON，使用缺省时钟——验收层不用时钟注入）；Redis 键按测试自产会话标识清理，清理登记先于断言

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕
- [ ] Gherkin 验收测试已编写，运行确认失败（红阶段验证）
- [ ] 规范文档通过人工评审或自动化校验
- [ ] **链路接线断言清单**已定义——逐项列出并在 Task 5 以测试锁定：

| 组件 | 接线断言 |
|------|----------|
| `auth_session_store` | 组合根 `register_port` 注册；`resolve("auth_session_store")` 返回 `RedisAuthSessionStore` 且持有 SINGLETON `redis_client`（L154-163） |
| `user_role_version_store` | 同上 |
| `auth_service` | 注册块（L515-530）注入两个新端口与 `event_publisher`（注入形态对齐 `audit_service` 的注册块） |
| 认证审计事件 | 发布点 `_publish_audit_event`（`auth_service_impl.py:153`）经 `event_publisher` 发布；`AuditEvent` 通道已登记（`configs/event_channels.yaml:79`）——以集成测试断言审计日志可按 `action_type` 检索；若事件到审计日志的落库链路在测试环境不可达，登记 deferred-work 并注明接线条件 |
| 用户角色版本递增 | `PermissionServiceImpl.assign_role/revoke_role`（`permission_service_impl.py:115`、`:139`）成功写入后调用 `bump_user_role_version`；`RoleService.update_role` 的更名分支对该角色全部持有者调用 `bump_user_role_version`（`role_management.py:129`）——AST 守护测试锁定。**注入点**：`PermissionServiceImpl` 为字符串 impl，解析器按构造参数名自动注入（`src/domain/ports/resolver.py:221-237`）——新增构造参数须命名为 `user_role_version_store` 且带类型注解；`RoleService` 不在组合根注册，由应用工厂手工构造（`src/entrypoints/api_app.py:120`，现仅注入 role_repo 与 user_role_repo）——须在此处显式注入 `resolver.resolve("user_role_version_store")` |
| `token_blacklist` | 移除后零残留 |

---

### TDD 循环约束（适用于每个 Task）

> **每个 Task 必须依次执行以下步骤，禁止跳过或颠倒顺序：**

| 阶段 | 动作 | 完成标志 |
|------|------|----------|
| **🔴 红** | 根据 SDD 规范编写失败测试 | `pytest` 运行失败，且失败原因符合预期 |
| **🟢 绿** | 编写最小实现让测试通过 | `pytest` 全部通过 |
| **🟡 变异** | 对新行为契约的断言做突变注入-还原实证 | 改坏生产代码 → 测试红 → 还原 → 绿（证明断言活着） |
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
| **TDD 单元测试** | 会话存储（Redis 实现） | 建会话冲突、读取、`touch` 四态与续期、`rotate_refresh` 四态、`update_roles`、`revoke`；Lua 脚本经 fakeredis（`lupa` 已在依赖中）执行 | `tests/unit/infrastructure/security/test_auth_session_store.py` | Task 1 |
| **TDD 单元测试** | 用户角色版本存储 | 递增单调、读取缺省值 | `tests/unit/infrastructure/security/test_user_role_version_store.py` | Task 3 |
| **TDD 单元测试** | 认证服务 | 登录建会话、校验查会话、轮换、重用四态、空闲超时、登出吊销、存储异常转 `ServiceUnavailableError`、用户角色版本核对 | `tests/unit/infrastructure/security/test_auth_service_impl.py` | Task 2、Task 3 |
| **TDD 单元测试** | JWT 服务 | 访问令牌含 `jti`/`sid`、刷新令牌含 `sid`、读取会话标识 | `tests/unit/infrastructure/security/test_jwt_service.py` | Task 2 |
| **TDD 单元测试** | 端点与认证依赖 | 刷新响应含新令牌、`expires_in`、503 透传、401 各原因 | `tests/unit/interfaces/api/test_auth_endpoint_exceptions.py`、`test_auth_dependency.py` | Task 4 |
| **TDD 单元测试** | 休眠中间件 | 经认证服务校验；已吊销令牌被拒 | `tests/unit/infrastructure/security/test_permission_middleware.py` | Task 4 |
| **TDD 单元测试** | 配置 | `session_timeout_minutes`、`refresh_replay_window_seconds` 校验 | `tests/unit/infrastructure/config/test_auth_config.py` | Task 2 |
| **TDD 单元测试** | 用户角色分配与角色更名 | `assign_role`/`revoke_role` 成功后递增版本、失败不递增；`update_role` 更名后对全部持有者递增 | `tests/unit/infrastructure/security/test_permission_service_impl.py`、`tests/unit/application/use_cases/test_role_service.py` | Task 3 |
| **TDD 单元测试** | 等保会话超时 | `TestSessionTimeout` 改为验证真实行为，删除测试内自证的 `_is_session_expired` | `tests/unit/infrastructure/security/test_dengbao_compliance.py` | Task 2 |
| **TDD 验收测试** | Gherkin 场景 | 业务价值验收 | `test_acceptance_rbac_permission_management.feature` | Task 0 |
| **TDD 验收测试** | BDD 步骤实现 | 步骤函数实现 | `test_acceptance_rbac_permission_management.py` | Task 0 |
| **TDD 验收测试** | 收尾验收场景 | `src` 与测试目录完成清单最终确认 | `test_acceptance_rbac_permission_management.feature` | Task 6 |
| **TDD 验收测试** | 收尾 BDD 步骤实现 | 完成清单断言与步骤函数 | `test_acceptance_rbac_permission_management.py` | Task 6 |
| **TDD 契约测试** | API 契约 / openapi 接口 | 刷新响应必填字段、401/503 响应、`/auth/*` 对账 | `tests/contracts/test_api_contract_rbac.py`、`test_api_contract_rest_api.py` | Task 0、Task 4 |
| **TDD 契约测试** | 端口契约 / 接口抽象 / registry / resolver / contract gate | 两个新端口注册与解析；`auth_service` 契约变更经契约门禁 | `tests/contracts/test_port_contract_auth_security.py` | Task 0 |
| **TDD 领域异常测试** | 编码唯一性 | 所有异常类 `code` 无碰撞 | `tests/unit/domain/exceptions/test_error_code_uniqueness.py` | 回归 |
| **TDD 领域异常测试** | 编码子域范围 | 子域范围/继承链一致性 | `tests/unit/domain/exceptions/test_code_ranges.py` | 回归 |
| **SDD 架构验证** | 认证入口单一化、版本递增接线、`token_blacklist` 零残留、新端口只经组合根装配 | import 级与 AST 守护 | `tests/unit/architecture/test_arch_auth_session.py` | Task 5 |
| **集成测试** | 会话存储真实 Redis | Lua 原子性（并发轮换恰一成功）、TTL、宽限窗 | `tests/integration/test_integration_auth_session.py` | Task 1、Task 2 |
| **集成测试** | 认证真实链 | 登录→刷新轮换→登出→会话吊销；角色撤销即时生效 | `tests/integration/test_integration_rest_api.py`（`TestLoginTokenRealChain`，既有 `_login_headers` L296-304） | Task 2、Task 3、Task 4 |

> `tests/unit/infrastructure/security/test_token_blacklist.py`、`test_dengbao_compliance.py::TestSessionTimeout`（L193，含 `_is_session_expired` L221）随对应实现移除或改写，不得保留自证用例。

---

### 测试要求与质量门禁

#### 覆盖率要求

- [ ] **整体覆盖率 ≥80%**（`pytest --cov=src --cov-fail-under=80`）- **P0 阻断门禁**
- [ ] **安全层覆盖率 ≥85%**（`src/infrastructure/security/`——认证授权）- **P1 阻断门禁**
- [ ] **基础设施层覆盖率 ≥75%** - **P1 阻断门禁**
- [ ] **领域层覆盖率 ≥90%**（`AuthSession`、`TokenPayload`、两个端口模块）
- [ ] **接口层覆盖率 ≥85%**（`src/interfaces/api/auth.py`）
- [ ] **集成测试覆盖率 ≥70%**（`pytest --cov=tests/integration`）
- [ ] **关键路径覆盖率 100%**（`touch` 与 `rotate_refresh` 的全部分支）

#### 代码质量门禁
- [ ] **Ruff 检查通过**（`ruff check src/`）
- [ ] **MyPy 类型检查通过**（`mypy src/`）
- [ ] **无 P0/P1 级别问题**（代码审查）
- [ ] **预提交 Hooks 通过**（`pre-commit run --all-files`）

#### 测试隔离约束

> ⚠️ **核心原则：测试必须自包含（Self-contained），不污染共享状态，不依赖执行顺序。**

**约束规则：**

| 约束类型 | 规则 | 违反后果 |
|---------|------|---------|
| **事务隔离** | 集成测试使用 transaction rollback | 数据泄漏导致随机失败 |
| **Schema 自创建** | fixture 内完成 Schema 初始化 | 依赖外部迁移，环境不一致 |
| **资源唯一性** | 测试数据使用 UUID 等唯一标识符 | ID 冲突或状态污染 |
| **外部服务隔离** | Redis/Neo4j/Qdrant 测试前清理或用 mock | 真实数据被污染 |
| **并行隔离** | 并行测试使用 UUID 前缀隔离资源 | 资源冲突导致并行失败 |
| **清理粒度** | 每个测试只清理自己创建的资源 | 误删其他测试资源 |
| **依赖声明** | Fixture 必须显式声明依赖 | 并行时清理顺序不确定 |
| **asyncio 上下文** | asyncio.Lock 类变量；处理 thread.ident 为 None | 锁失效或类型错误 |
| **pytest-asyncio** | 删除 scope=module 的 event_loop fixture | 与 auto mode 冲突 |
| **BDD async 配合** | BDD 步骤函数不使用 @pytest.mark.asyncio，用 event_loop.run_until_complete() 运行 async | 直接用 @pytest.mark.asyncio 会导致 BDD context 数据丢失 |
| **asyncio.run 使用** | 独立脚本用 asyncio.run()；pytest-xdist 并行测试中 BDD 步骤函数用 event_loop.run_until_complete() | asyncio.run() 创建新循环，并行测试时可能关闭错误循环 |
| **并发测试方法** | 单进程测试用 asyncio.run()；pytest-xdist 并行时 BDD 步骤用 event_loop fixture；真正并发测试在 async 函数内用 asyncio.gather() | 根据场景正确选择否则失败 |
| **外部客户端** | 第三方 API 必须验证方法存在性 | AttributeError |

**本 Story 专项隔离：**
- Redis 会话键按测试自产会话标识精确删除（键前缀含完整 UUID，不使用模式删除）；清理登记先于断言
- 版本键（`sisys:auth_user_role_version:*`）按测试自建的用户 ID 构造并在收尾删除
- 时钟经认证服务的构造参数注入（缺省取本机时间）——单元与集成测试的空闲超时用例不得依赖真实等待；验收层使用的组合根实例为缺省时钟，时间推进用「直写该会话的最近活动时间」实现

**禁止行为：**
- ❌ 集成测试手动 `delete`/`truncate`（应用 transaction rollback；按测试自产键的定向清理除外）
- ❌ autouse fixture 删除全局匹配资源（如 `test_*`）
- ❌ Fixture 假设清理顺序（必须显式声明依赖）
- ❌ asyncio.Lock 使用实例变量
- ❌ scope=module 的 event_loop fixture
- ❌ BDD 步骤函数使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- ❌ pytest-xdist 并行测试时，BDD 步骤函数内使用 asyncio.run()（应使用 event_loop fixture）
- ❌ 测试内自证（被测函数在测试类里再实现一遍再断言——`_is_session_expired` 先例）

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
| AC-1 | 刷新令牌每次使用即轮换 | Task 1、Task 2、Task 4 | 1.5-1.8 原子轮换；2.5-2.8 轮换签发；4.1-4.4 端点响应与 `expires_in` | `test_auth_session_store.py`、`test_auth_service_impl.py`、`test_auth_endpoint_exceptions.py` |
| AC-2 | 重用检测吊销整个会话 | Task 1、Task 2、Task 4 | 1.5-1.8 四态判定；2.5-2.8 重用与宽限；4.5-4.8 审计事件发布接线 | `test_auth_session_store.py`、`test_auth_service_impl.py`、`test_integration_auth_session.py` |
| AC-3 | 无操作会话超时 | Task 2 | 2.1-2.4 `touch` 判定接线、时钟注入、配置校验、等保测试自证用例替换 | `test_auth_service_impl.py`、`test_auth_config.py`、`test_dengbao_compliance.py` |
| AC-4 | 角色变更在令牌到期前生效 | Task 3 | 3.1-3.8 | `test_user_role_version_store.py`、`test_permission_service_impl.py`、`test_role_service.py`、`test_auth_service_impl.py` |
| AC-5 | 登出吊销整个会话 | Task 2、Task 4 | 2.5-2.8 登出吊销会话；4.5-4.8 移除令牌黑名单 | `test_auth_service_impl.py`、`test_integration_rest_api.py` |
| AC-6 | 认证存储不可达时的错误形态 | Task 2、Task 4 | 2.5-2.8 存储异常转领域异常；4.1-4.4 认证依赖透传 | `test_auth_service_impl.py`、`test_auth_dependency.py` |
| AC-7 | 认证入口单一化与架构落档 | Task 0、Task 4、Task 5 | 0.3 与 0.5 OpenAPI/ADR-010；4.5-4.8 休眠中间件；5.1-5.4 守护测试 | `test_permission_middleware.py`、`test_arch_auth_session.py`、`test_api_contract_*.py` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个 Task 必须独立完成 红→绿→重构 循环，禁止将测试编写推迟到单独 Task。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** AC-1 ~ AC-7

> **目的：** 在进入代码实现前，明确 Schema、API 契约、端口契约、验收标准与六边形架构边界。这是 SDD 规范驱动的基础。

- [ ] Subtask 0.1: 定义 `AuditActionType` 新成员与 `AuthSession`、结果枚举、`TokenPayload` 新字段（见「数据模型」）
- [ ] Subtask 0.2: 定义两个新端口的 Protocol 与方法契约；`AuthServicePort.refresh_token` 返回类型变更；确定 `auth_service` 端口版本并经契约门禁
- [ ] Subtask 0.3: 创建/更新 `docs/api/openapi.yaml`（见「API 契约」）
- [ ] Subtask 0.4: 编写 Gherkin 验收测试（新增与改写场景，见场景表）及 BDD 步骤实现；运行验收测试，确认失败（🔴 红阶段验证——新场景因行为未实现而红；不得因 ImportError 连坐）
- [ ] Subtask 0.5: 修订 `docs/architecture/architecture.md` ADR-010（签发/校验分层决策）并同步附录索引
- [ ] Subtask 0.6: `.env.example` 补 `REFRESH_REPLAY_WINDOW_SECONDS`，核对 `SESSION_TIMEOUT_MINUTES`（L20）

**完成标准/Definition of Done:**
- [ ] 规范项全部定义完毕
- [ ] 验收测试运行失败（预期行为，红阶段确认）
- [ ] 端口契约测试对两个新端口通过、对 `auth_service` 的契约变更经门禁

---

### Task 1: 会话存储端口与 Redis 实现 — 含完整 TDD 循环

**关联 AC:** AC-1、AC-2、AC-3、AC-5

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**

#### TDD 循环 A：会话记录的建立、读取与吊销

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_session_store.py`（建会话后可读回全部字段；重复 `create` 抛 `EntityValidationError`；`revoke` 返回 True 后 `get` 为 None；TTL 等于至绝对到期的时间） |
| 🟢 绿 | 实现 `RedisAuthSessionStore.create/get/revoke` 最小代码 |
| 🟡 变异 | 把 `create` 改为无条件覆盖 → 重复建会话用例必红 → 还原 |
| 🔄 重构 | 序列化集中在模块内一对函数；运行 `ruff` + `mypy` |

- [ ] Subtask 1.1: 🔴 红 — 编写会话建立/读取/吊销失败测试
- [ ] Subtask 1.2: 🟢 绿 — 实现会话建立/读取/吊销
- [ ] Subtask 1.3: 🟡 变异 — 突变注入-还原实证
- [ ] Subtask 1.4: 🔄 重构 — 序列化收口

#### TDD 循环 B：活跃判定与刷新令牌轮换的原子操作

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_session_store.py`（`touch` 四态：活跃、不存在、空闲超时、绝对到期；`rotate_refresh` 四态；宽限窗为 0 时上一任令牌即判重用）与 `tests/integration/test_integration_auth_session.py`（真实 Redis：同一会话 20 个并发轮换恰一个 `ROTATED`、其余为 `RETIRED_IN_REPLAY_WINDOW`；最终会话的当前令牌标识唯一） |
| 🟢 绿 | 实现两个 Lua 脚本（比较与写入在同一次执行内完成）与对应方法 |
| 🟡 变异 | 把 `rotate_refresh` 改成「先读后写」两步 → 并发集成用例必红 → 还原 |
| 🔄 重构 | 脚本经 `register_script` 注册；运行 `ruff` + `mypy` |

- [ ] Subtask 1.5: 🔴 红 — 编写活跃判定与轮换失败测试（单测 + 真实 Redis 集成）
- [ ] Subtask 1.6: 🟢 绿 — 实现 Lua 脚本与 `touch`/`rotate_refresh`/`update_roles`
- [ ] Subtask 1.7: 🟡 变异 — 「先读后写」突变实证
- [ ] Subtask 1.8: 🔄 重构 — 脚本注册与命名收口

**完成标准/Definition of Done:**
- [ ] `RedisAuthSessionStore` 六个方法实现完成并经组合根注册
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥85%（`src/infrastructure/security/auth_session_store.py`）

---

### Task 2: 认证服务接入会话记录（轮换·重用·超时·登出·错误形态） — 含完整 TDD 循环

**关联 AC:** AC-1、AC-2、AC-3、AC-5、AC-6

> ⚠️ **本 Task 包含自己的 TDD 循环，禁止将测试推迟到其他 Task。**
> 顺序依赖：先完成循环 A（登录与校验），再做循环 B（刷新与登出）——后者依赖会话已建立。

#### TDD 循环 A：登录建会话与校验查会话

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_service_impl.py`（登录后 `session_store.create` 被调用且访问令牌/刷新令牌声明含同一会话标识；校验时调用 `touch`：`MISSING`→401 `session_revoked`、`IDLE_EXPIRED`→401 `session_idle_timeout` 并发审计事件、`ABSOLUTE_EXPIRED`→401 `session_expired`；返回的 `TokenPayload.roles` 取自会话记录；无会话标识声明的旧令牌→401）与 `test_jwt_service.py`（新声明）；`test_dengbao_compliance.py`（`TestSessionTimeout` 改为经认证服务验证空闲超时，删除自证的 `_is_session_expired`） |
| 🟢 绿 | 实现登录建会话、校验查会话；`JWTService` 增加 `jti`/`sid` 声明与读取会话标识的方法；`AuthConfig` 增加宽限窗配置并把会话超时纳入 `validate()` |
| 🟡 变异 | 去掉校验路径上的会话查询 → 已登出令牌仍可通过的用例必红 → 还原 |
| 🔄 重构 | 时钟经构造参数注入（缺省本机时间）；运行 `ruff` + `mypy` |

- [ ] Subtask 2.1: 🔴 红 — 编写登录建会话与校验查会话失败测试
- [ ] Subtask 2.2: 🟢 绿 — 实现；接入 `touch`（空闲超时 AC-3）
- [ ] Subtask 2.3: 🟡 变异 — 去会话查询突变实证
- [ ] Subtask 2.4: 🔄 重构 — 时钟注入收口

#### TDD 循环 B：刷新轮换、重用检测、登出与存储异常

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_service_impl.py`（`refresh_token` 返回 `AuthTokens` 且新刷新令牌标识与旧不同；`REUSE_DETECTED`→401 `refresh_token_reuse` 并发审计事件；`RETIRED_IN_REPLAY_WINDOW`→401 `refresh_token_rotated` 不吊销；`logout` 调用 `revoke`；会话存储抛连接异常→`ServiceUnavailableError`）与 `test_integration_rest_api.py::TestLoginTokenRealChain`（真实链：登录→刷新得新令牌→旧刷新令牌 401→登出→新令牌亦 401；既有登出用例改写为会话语义） |
| 🟢 绿 | 实现 `refresh_token` 新契约、`logout` 吊销会话、存储异常转领域异常 |
| 🟡 变异 | 把重用分支改为不吊销会话 → 「重用后会话内令牌失效」用例必红 → 还原 |
| 🔄 重构 | 删除旧的重用检测分支与 `_revoke_user_token_family`、令牌黑名单调用；运行 `ruff` + `mypy` |

- [ ] Subtask 2.5: 🔴 红 — 编写刷新/重用/登出/存储异常失败测试
- [ ] Subtask 2.6: 🟢 绿 — 实现轮换签发与登出吊销会话
- [ ] Subtask 2.7: 🟡 变异 — 重用不吊销突变实证
- [ ] Subtask 2.8: 🔄 重构 — 移除被取代的旧逻辑

**完成标准/Definition of Done:**
- [ ] 认证服务五项行为实现完成
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥85%（`src/infrastructure/security/`）

---

### Task 3: 角色变更即时生效 — 含完整 TDD 循环

**关联 AC:** AC-4

> **落点提示：** 用户角色分配的写路径是 `PermissionServiceImpl.assign_role/revoke_role`（`src/infrastructure/security/permission_service_impl.py:115`、`:139`）——`RoleService` 没有分配/撤销用户角色的方法；角色更名的写路径是 `RoleService.update_role`（`src/application/use_cases/role_management.py:129`）。两处都经端口抽象调用递增。

#### TDD 循环 A：用户角色版本存储与递增接线

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_user_role_version_store.py`（递增单调、缺省 0）；`test_permission_service_impl.py`（`assign_role`/`revoke_role` 写入成功后调用 `bump_user_role_version`，写入失败不调用）；`tests/unit/application/use_cases/test_role_service.py`（`update_role` 更名后对该角色全部持有者调用递增；未更名不调用） |
| 🟢 绿 | 实现 `RedisUserRoleVersionStore`；在上述三处调用递增；`PermissionServiceImpl` 增加带注解的同名构造参数（解析器自动注入），`RoleService` 增加该构造参数并在 `api_app.py:120` 注入 |
| 🟡 变异 | 去掉 `revoke_role` 的递增调用 → 对应用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

#### TDD 循环 B：校验时核对版本

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_service_impl.py`（会话快照的 `user_role_version` 与当前值不一致→从用户角色仓储重载角色、更新会话快照、返回新角色；一致→不查询角色仓储）与 `test_integration_rest_api.py`（真实链：测试自建角色行与用户角色关联并按主键登记清理→用户登录→经真实 `PermissionServiceImpl.revoke_role` 撤销→原令牌访问仅该角色可用的端点 403、无需重登） |
| 🟢 绿 | 实现校验路径的版本核对与角色重载 |
| 🟡 变异 | 去掉版本核对 → 「撤销后仍放行」用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy` |

- [ ] Subtask 3.1: 🔴 红 — 编写版本存储与递增接线失败测试
- [ ] Subtask 3.2: 🟢 绿 — 实现版本存储与三处递增接线
- [ ] Subtask 3.3: 🟡 变异 — 去 `revoke_role` 递增突变实证
- [ ] Subtask 3.4: 🔄 重构 — 接线收口
- [ ] Subtask 3.5: 🔴 红 — 编写版本核对失败测试
- [ ] Subtask 3.6: 🟢 绿 — 实现版本核对与角色重载
- [ ] Subtask 3.7: 🟡 变异 — 去核对突变实证
- [ ] Subtask 3.8: 🔄 重构 — 质量门禁

**完成标准/Definition of Done:**
- [ ] 角色撤销与角色更名在下一次请求生效
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥85%（安全层）、≥85%（`RoleService` 所在应用层）

---

### Task 4: HTTP 面、认证依赖与收口 — 含完整 TDD 循环

**关联 AC:** AC-1、AC-2、AC-5、AC-6、AC-7

#### TDD 循环 A：刷新端点与认证依赖

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_auth_endpoint_exceptions.py`（刷新响应含新的 `refresh_token`；`expires_in` 与配置一致；宽限窗内重放与重用两类的 `context.reason`）与 `test_auth_dependency.py`（存储抛 `ServiceUnavailableError` → 503 且异常对象原样上抛；令牌无效仍 401） |
| 🟢 绿 | 修改 `/auth/refresh`（`src/interfaces/api/auth.py:271-301`）与认证依赖（L161-206：在通用包装之前放行领域异常） |
| 🟡 变异 | 恢复「所有异常包成 401」→ 503 用例必红 → 还原 |
| 🔄 重构 | `expires_in` 计算收口为一处；运行 `ruff` + `mypy` |

#### TDD 循环 B：休眠中间件、令牌黑名单移除与组合根接线

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_permission_middleware.py`（已吊销会话的令牌被拒绝——断言中间件经认证服务校验）；更新 `test_port_contract_auth_security.py`（两个新端口；删除令牌黑名单用例） |
| 🟢 绿 | 中间件改经认证服务校验；组合根注册两个新端口并向 `auth_service` 注入（含 `event_publisher`）；移除令牌黑名单端口（`src/domain/ports/token_blacklist.py`）、实现（`src/infrastructure/security/token_blacklist.py`）、注册与测试（`tests/unit/infrastructure/security/test_token_blacklist.py`、契约用例 `TestTokenBlacklistPort`）；删除随黑名单失去唯一消费点的 `JWTService.get_expires_at`（`jwt_service.py:208`）及其用例 `TestJWTExpiresAt`——**保留** `_decode` 的规范编码校验与 `TestJWTCanonicalEncoding`（仅删其中对 `get_expires_at` 的两处断言，L238、L250） |
| 🟡 变异 | 让中间件重新直连 JWT 服务 → 已吊销令牌被拒的用例必红 → 还原 |
| 🔄 重构 | 运行 `ruff` + `mypy`；全仓 grep 令牌黑名单零残留 |

- [ ] Subtask 4.1: 🔴 红 — 编写刷新端点与认证依赖失败测试
- [ ] Subtask 4.2: 🟢 绿 — 实现刷新端点与认证依赖修改
- [ ] Subtask 4.3: 🟡 变异 — 恢复通用包装突变实证
- [ ] Subtask 4.4: 🔄 重构 — `expires_in` 收口
- [ ] Subtask 4.5: 🔴 红 — 编写中间件与端口契约失败测试
- [ ] Subtask 4.6: 🟢 绿 — 中间件改造、组合根接线、黑名单移除
- [ ] Subtask 4.7: 🟡 变异 — 中间件直连突变实证
- [ ] Subtask 4.8: 🔄 重构 — 残留清扫

**完成标准/Definition of Done:**
- [ ] HTTP 契约与 OpenAPI 一致，契约对账测试通过
- [ ] 所有 TDD 循环测试通过
- [ ] 覆盖率 ≥85%（接口层）

---

### Task 5: SDD 架构约束验证测试

**关联 AC:** AC-5、AC-7

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。
> 它验证前面 Task 创建的代码是否符合认证入口单一化与端口装配规则。

#### 架构验证测试实现

- [ ] Subtask 5.1: 创建 `tests/unit/architecture/test_arch_auth_session.py`
- [ ] Subtask 5.2: 实现认证入口守护（import 级：`src/` 内除组合根与 `auth_service_impl.py` 外，无文件导入或引用 `JWTService`——不按 `verify_token` 方法名匹配，`auth.py` 对认证服务的调用同名）
- [ ] Subtask 5.3: 实现端口装配守护（两个新端口在组合根以 `PortSpec` 注册；`src/` 内除组合根外不实例化两个 Redis 实现）与版本递增接线守护（`PermissionServiceImpl.assign_role/revoke_role` 与 `RoleService.update_role` 更名分支必调 `bump_user_role_version`）
- [ ] Subtask 5.4: 实现 `token_blacklist` 零残留守护（`src/` 与 `tests/` 文本检索零命中）；循环依赖检测使用 ruff/isort（不引入 pylint）
- [ ] Subtask 5.5: 运行完整测试套件并生成报告

**完成标准/Definition of Done:**
- [ ] 所有架构/约束测试通过
- [ ] 测试输出清晰的合规报告
- [ ] 任何违规都会导致测试失败
- [ ] 循环依赖检测使用 ruff/isort（不引入额外工具）

---

### Task 6: 开发结束验收测试

**关联 AC:** AC-1 ~ AC-7

> **性质说明：** 本 Task 不是功能实现，而是对 Story 收尾阶段的交付物与完成清单进行最终验收。

#### 开发结束验收测试实现

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_acceptance_rbac_permission_management.feature` 中的收尾验收场景（源码交付完成清单、测试交付完成清单） |
| 🟢 绿 | 编写 `test_acceptance_rbac_permission_management.py` 的 BDD 步骤实现 |
| 🔄 重构 | 收敛场景命名、统一断言表达、保持步骤函数可维护性 |

- [ ] Subtask 6.1: 场景 1 — 验证 `src` 完成清单的逐项确认
- [ ] Subtask 6.2: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认
- [ ] Subtask 6.3: 运行开发结束验收测试并确认通过
- [ ] Subtask 6.4: 运行四目录全量回归（`pytest tests/unit tests/integration tests/acceptance tests/contracts -n 6`）、`ruff check`、`mypy`
- [ ] Subtask 6.5: 台账核销——`deferred-work.md` 的 `7-2-DF31`/`DF32`/`DF33` 标注已清偿；`stories/1-9-*.md:188` 与 `:1008`、`stories/1-12-*.md:97` 就地加注承接结果（1.9 的会话超时勾选自本 Story 起才成立）；`7-3 立项前置清单`（`deferred-work.md:515`）第④条标注「分层决策已落档」；`7-2-DF35`（`deferred-work.md:507`）标注「未了结部分随黑名单移除了结」

**完成标准/Definition of Done:**
- [ ] `src` 完成清单已逐项验证确认
- [ ] `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单已逐项验证确认
- [ ] 开发结束验收测试通过
- [ ] Story 可进入 `done`

---

## 📝 Dev Notes 开发笔记

### 相关架构模式和约束 Architecture Patterns & Constraints

**来源:** [`architecture.md`](../../planning-artifacts/architecture.md) - §3.5 决策 5 (ADR-010)、附录 A（网关请求处理链）

- **架构模式:** 六边形（Ports & Adapters）；认证服务是令牌签发与生命周期管理的唯一归属（`_bmad-output/planning-artifacts/or.md:72`）
- **设计约束:** 领域层零依赖；端口定义在 `src/domain/ports`，实现只在 `src/composition_root.py` 注册；Redis 一级缓存经 `redis_client` 端口（SINGLETON，L154-163）使用
- **接口治理:** 统一端口注册、PortSpec 元数据、Registry/Resolver/ContractGate、Composition Root 装配、契约优先、版本化兼容、禁止跨模块直接依赖实现类；组合根「零私有函数纪律」——需要工厂时放 `src/infrastructure/config/`
- **异常体系:** 全部走 `src/domain/exceptions/`；禁止 `raise ValueError`、手动 `HTTPException`、继承内置异常；禁止 `# noqa` / `# type: ignore`
- **技术栈:** Python 3.11、FastAPI 0.111、redis-py 5.3.1、python-jose 3.5（`from jose import jwt`——**不是 PyJWT**，不要替换）、SQLAlchemy 2.0（异步）、pytest 8.4 + pytest-xdist（`--dist loadgroup`）、fakeredis 2.37 + lupa 2.8

### 关键架构决策

**依据:** [`architecture.md`](../../planning-artifacts/architecture.md) - 决策 5 (ADR-010)；下表为本 Story 的实施决策（DC-n）

| 方案 | 优点 | 缺点 | 评分 |
|------|------|------|------|
| **DC-1 服务端会话记录（选中）**：每次登录建会话，访问令牌与刷新令牌携带会话标识；校验、空闲超时、轮换、重用检测、族吊销、角色快照统一落在会话记录上 | 一处状态解决全部五项缺口；族吊销天然闭合（删会话即全部令牌失效）；可移除逐令牌黑名单 | 每个受保护请求增加一次 Redis 往返；Redis 成为全部受保护端点的硬依赖（fail-closed，不可达即 503） | ✅ 9/10 |
| 备选 A：在现有令牌黑名单上扩展（给访问令牌加 jti，逐个拉黑），或与 DC-1 并存（会话记录管会话、名单管单个令牌） | 复用既有黑名单；并存时可在不终止会话的前提下作废单个访问令牌 | 族吊销须枚举会话内全部已签发访问令牌；空闲超时与角色快照仍需另一份状态——两套状态、两条故障路径；现有黑名单以令牌字节哈希为键，实测可被非规范编码绕过（7-2-DF35）；并存的唯一独立用途在本仓由 DC-3 的角色版本号覆盖 | 5/10 |
| 备选 B：仅刷新令牌轮换 + jti 登记，访问令牌保持无状态 | 改动最小 | 族吊销对访问令牌无效（24 小时窗口仍在）；空闲超时与角色撤销无法实现 | 4/10 |
| **DC-2 宽限窗内重放只拒绝不吊销（选中）**：上一任刷新令牌在宽限窗（缺省 30 秒）内重放→401 且会话保留 | 消除「两个并发刷新请求把合法用户踢下线」的竞态；实现简单（不缓存令牌明文） | 窗口内 stolen-previous-token 的重放不触发告警 | ✅ 8/10 |
| 备选：严格模式（任何重放即吊销）+ 可配置 | 安全性最高 | 并发刷新即误吊销；第三方集成方普遍多 worker 共享令牌 | 5/10 |
| **DC-3 用户角色版本键（选中）**：每个用户一个单调递增版本，角色分配变更或角色更名时递增；校验时与会话快照比对，不一致即重载 | 无变更时零额外数据库查询；变更下一次请求即生效 | 每个受保护请求多一次 Redis 读；版本键不设过期（数量与曾登录用户数同阶） | ✅ 8/10 |
| 备选：每次请求从数据库重载角色 | 实现最简 | 每个受保护请求一次数据库查询 | 4/10 |
| 备选：角色与用户各设版本键 | 可区分「角色权限串变更」 | 仓内授权判定只看角色名（权限串不参与），角色版本无判定路径——纯多余状态 | 3/10 |
| **DC-4 Lua 脚本保证原子性（选中）**：`touch` 与 `rotate_refresh` 各一个脚本，比较与写入同次执行 | 并发刷新恰一成功；单次往返 | 脚本需经真实 Redis 集成测试覆盖（fakeredis 经 lupa 可执行 Lua，单测可用） | ✅ 9/10 |
| 备选：`WATCH/MULTI/EXEC` 事务重试 | 无脚本 | 并发竞争下重试循环；仓内先例是 `pipeline(transaction=True)` 与 Lua 并存 | 6/10 |

**用户裁定（2026-11-29）**：令牌黑名单不保留、不与会话记录并存——DC-1 按「会话记录为唯一权威」实施，登出吊销的失效传导靠会话不存在，不逐个写名单。业界并存的形态是「令牌级撤销名单管单个令牌、会话级状态管整个登录」并配以级联规则（见「最新技术要点」）；它面向的是授权服务器与资源服务器分离（自包含令牌的即时撤销只能靠后端交互）、或需要单独作废访问令牌的场景，本仓签发方与资源方同进程，角色变更又由版本号覆盖。若日后出现「不终止会话、只作废某个访问令牌」的业务需求，另立故事按 OWASP 以 `jti`＋`iss` 为键实现，不复活哈希键实现。

**设计要点（实现须遵守）：**
- **时间**：认证服务的「当前时间」经构造参数注入（`clock: Callable[[], datetime]`，缺省本机 UTC 时间）；Redis 脚本内的时间由调用方传入，不使用 Redis 服务器时间——保证判定可测且与应用时钟一致
- **TTL 截断**：redis-py 把 `timedelta` 截断为整秒；写入 TTL 时加 1 秒裕量（会话记录不得早于其绝对到期时间消失）
- **会话绝对寿命**：登录时刻 + `jwt_refresh_expiration_days`，不随刷新滑动（刷新只延续「活跃」，不延长绝对到期）；需要更长会话须重新登录
- **原子性**：`rotate_refresh` 的「比较当前/上一任标识 → 写入新标识或吊销」必须在一个脚本内完成；禁止 Python 侧「先读后写」
- **往返次数**：每个受保护请求两次 Redis 往返（会话校验一次、版本读取一次）——可接受；本 Story 不做合并优化（合并会让会话存储的脚本去读另一个端口的键，破坏端口的单一职责）
- **审计事件**：重用检测与会话超时属安全事件，必须发布；载荷只含用户标识、会话标识的盐值哈希与原因，**不含令牌明文或其哈希**
- **旧令牌**：无会话标识声明的访问/刷新令牌一律判无效（部署即强制重新登录）

### 最新技术要点（规范依据）

| 主题 | 结论 | 来源 |
|------|------|------|
| 轮换要求 | 授权服务器须以「发送方约束」或「刷新令牌轮换」检测公共客户端的重放；检测到重用须吊销有效刷新令牌及其授权 | OAuth 2.1 草案 §4.3.1，https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-16 |
| 客户端义务 | 客户端每次刷新后必须丢弃旧刷新令牌并保存新令牌 | OAuth 2.1 草案 §4.3.2（同上） |
| 轮换与不活跃过期 | 公共客户端的刷新令牌须发送方约束或轮换；刷新令牌应随客户端不活跃而过期 | RFC 9700 §2.2.2、§4.14.2，https://www.rfc-editor.org/rfc/rfc9700.txt |
| 族标识 | 刷新令牌所属的授权可编码进令牌本身（须签名保护完整性）——本 Story 以会话标识声明承载 | RFC 9700 §4.14.2（同上） |
| 会话管理 | 空闲超时须在服务端强制；权限级别变更后须更新会话；同一逻辑会话的全部会话标识须一并吊销 | OWASP Session Management Cheat Sheet，https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html |
| Redis 原子性 | 脚本执行是原子的；pipeline 只省往返、不保证读-算-写原子 | https://redis.io/docs/latest/develop/programmability/eval-intro/ 、https://redis.io/docs/latest/develop/using-commands/pipelining/ |
| redis-py 5.3.1 | `pipeline(transaction=True)` 即 MULTI/EXEC；`register_script` 返回的 `Script` 对象在 NOSCRIPT 时自动加载；`set(ex=timedelta)` 内部按 `int(total_seconds())` 截断 | https://github.com/redis/redis-py/blob/v5.3.1/redis/client.py 、https://github.com/redis/redis-py/blob/v5.3.1/redis/commands/core.py |
| 破坏性变更告知 | 业界机制为 `Deprecation`（RFC 9745）与 `Sunset`（RFC 8594）头——本 Story 因无外部集成方不做弃用期，登记 OD-1 | https://www.rfc-editor.org/rfc/rfc9745.txt 、https://www.rfc-editor.org/rfc/rfc8594.txt |
| 角色/权限变更时效 | 大型身份平台的连续访问评估存在事件传播延迟（可达 15 分钟）；把权限放进令牌是「少查库」与「时效」之间的权衡——本 Story 取「版本键 + 下一次请求生效」 | https://learn.microsoft.com/en-us/entra/identity/conditional-access/concept-continuous-access-evaluation |
| 撤销的两个粒度 | 撤销刷新令牌应连带撤销同一授权下的访问令牌，撤销访问令牌可级联到刷新令牌；自包含访问令牌的即时撤销可经授权服务器与资源服务器之间的后端交互实现，另一设计选择是签发短寿访问令牌——撤销所需的状态与通信开销最终取决于所要的安全属性 | RFC 7009 §2.1、§3，https://www.rfc-editor.org/rfc/rfc7009.txt |
| 业界并存的形态 | 撤销访问令牌不撤销关联的刷新令牌，撤销刷新令牌则连带撤销关联的访问令牌；撤销访问令牌可强制客户端换发新令牌以反映用户资料变更——即「令牌级名单管单个令牌、会话级状态管整个登录」 | Okta「Revoke Tokens」指南，https://developer.okta.com/docs/guides/revoke-tokens/main/ |
| 撤销名单的键 | 名单不得以令牌原文或其哈希为键（同一令牌可有多种通过验签的字节表示），应以签名载荷内的 `jti`＋`iss` 为键，条目随令牌过期清除 | OWASP JWT Cheat Sheet，https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_for_Java_Cheat_Sheet.html |

### 项目结构说明 Project Structure（本 Story 相关面）

```
src/
├── composition_root.py                         # 注册 auth_session_store / user_role_version_store；
│                                               # auth_service 注入新端口与 event_publisher；移除 token_blacklist（L542-550）
├── entrypoints/api_app.py                     # RoleService 构造处（L120）注入 user_role_version_store
├── domain/
│   ├── entities/auth_session.py                # 新增：AuthSession 值对象
│   ├── events/audit_events.py                  # AuditActionType 新增两个成员（L31）
│   ├── ports/
│   │   ├── auth_service.py                     # refresh_token 返回 AuthTokens（L70）
│   │   ├── auth_session_store.py               # 新增：端口 + SessionTouchResult + SessionTouchOutcome + RefreshRotationResult
│   │   ├── user_role_version.py                 # 新增：端口
│   │   └── token_blacklist.py                  # 移除
│   └── value_objects/token_payload.py          # session_id / jti 新字段（L17-33、L48）
├── application/
│   └── use_cases/role_management.py            # update_role 更名分支对全部持有者递增版本（L129）
├── infrastructure/
│   ├── config/auth.py                          # refresh_replay_window_seconds；validate 纳入 session_timeout（L44、L84-103）
│   └── security/
│       ├── auth_service_impl.py                # 会话化改造（L63-151、L232-361）
│       ├── jwt_service.py                      # jti / sid 声明（L71-133）；解码统一经 _decode（L47-69，规范编码校验——保留）；get_expires_at 移除（L208）
│       ├── auth_session_store.py               # 新增：Redis 实现 + Lua 脚本
│       ├── user_role_version_store.py           # 新增：Redis 实现
│       ├── permission_middleware.py            # 改经认证服务校验（L61）
│       ├── permission_service_impl.py         # assign_role/revoke_role 递增版本（L115、L139）
│       └── token_blacklist.py                  # 移除
└── interfaces/
    └── api/
        ├── auth.py                             # 刷新端点、认证依赖、expires_in（L161-206、L263、L271-301、L295）
        └── exception_handlers.py               # 不改（503 映射已存在，L223）

tests/
├── contracts/
│   ├── test_port_contract_auth_security.py     # 新端口 + auth_service 契约变更
│   ├── test_api_contract_rbac.py               # 刷新响应必填字段
│   └── test_api_contract_rest_api.py           # /auth/refresh、/auth/logout 对账（_AUTH_PATHS L180）
├── unit/
│   ├── architecture/test_arch_auth_session.py  # 新增
│   ├── infrastructure/config/test_auth_config.py
│   ├── application/use_cases/test_role_service.py  # 扩展（更名递增）
│   └── infrastructure/security/
│       ├── test_auth_session_store.py          # 新增
│       ├── test_user_role_version_store.py     # 新增
│       ├── test_auth_service_impl.py           # 扩展
│       ├── test_jwt_service.py                 # 扩展；移除 TestJWTExpiresAt，保留 TestJWTCanonicalEncoding
│       ├── test_permission_middleware.py       # 改写
│       ├── test_permission_service_impl.py     # 扩展（版本递增接线）
│       ├── test_identity_compliance.py         # 去除令牌黑名单替身（L41、L53）
│       ├── test_dengbao_compliance.py          # TestSessionTimeout 改为真实行为（L193、L221）
│       └── test_token_blacklist.py             # 移除
│   └── interfaces/api/
│       ├── test_auth_endpoint_exceptions.py    # 扩展
│       └── test_auth_dependency.py             # 扩展
├── integration/
│   ├── test_integration_auth_session.py        # 新增：真实 Redis
│   └── test_integration_rest_api.py            # TestLoginTokenRealChain 扩展/改写（L377 起）
├── utils/token_variants.py                     # 保留：非规范编码变体构造（规范编码校验的测试资产）
└── acceptance/
    ├── test_acceptance_rbac_permission_management.feature   # 新增 8 场景、改写 3 场景、收尾 2 场景
    └── test_acceptance_rbac_permission_management.py
```

### 回归面清单（必然受影响的既有资产——实现时逐项同步）

| 既有资产 | 影响 | 处置 |
|----------|------|------|
| `AuthServicePort.refresh_token -> str`（`auth_service.py:70`） | 契约变更 | 改返回 `AuthTokens`；`MagicMock(spec=AuthServicePort)` 的消费方（`tests/integration/test_integration_auth_api_endpoints.py:59-63`）与 `refresh_token` 返回 str 的替身（同文件 L94）同步返回值 |
| `auth_service_impl.py` L270-279、L341-361 | 旧重用检测与族吊销被取代 | 删除 |
| `auth.py:196-201` 通用异常包装 | 把 503 包成 401 | 先放行领域异常 |
| `auth.py:263`、`:295` `expires_in=86400` | 与配置分叉 | 按令牌有效期计算 |
| 组合根 L515-530、L542-550 | 注入面变化 | 见「端口契约清单」 |
| `test_auth_service_impl.py`（17 用例）、`test_identity_compliance.py`（L41、L53） | 令牌黑名单替身 | 改为会话存储替身 |
| `test_integration_rest_api.py::test_logout_revokes_access_and_refresh_tokens`（L425 起；黑名单键构造 L452-454、存活时间断言与键清理 L479-485） | 黑名单不复存在 | 改写为会话语义；非规范编码变体断言（L460、L473-477）保留 |
| `JWTService.get_expires_at`（`jwt_service.py:208`）与 `TestJWTExpiresAt`（`test_jwt_service.py:152`） | 唯一消费点是登出时为黑名单条目计算存活时间，黑名单移除后成为死代码 | 删除 |
| `tests/utils/token_variants.py`（三类非规范编码变体）及其消费方：`TestJWTCanonicalEncoding`（`test_jwt_service.py:208`）、集成用例的变体断言、验收步骤「该 token 的非规范编码变体同样被拒绝」（`.py:786`、`.feature:78`） | 与黑名单无关——`JWTService._decode` 的规范编码校验是独立于吊销机制的防线（7-2-DF35） | 保留；删去 `TestJWTCanonicalEncoding` 中对 `get_expires_at` 的断言（L238、L250），`JWTService._decode` 的文档串与上述三处测试的注释均以「黑名单」为动机——改写为不依赖黑名单的表述 |
| 验收 `.py:762`、`:774`（登出场景两步骤） | 断言黑名单端口 | 改写（场景表） |
| RBAC 验收 `.py:1586-1589`、`:1665-1678`、`:1725-1728`、`:1762-1766` | 空操作/弱断言 | 补实（场景表） |
| RBAC 验收 `.py:533-550`（刷新步骤把返回值存为 `new_access_token`）与断言 `:744`（断言返回值为 str） | `refresh_token` 改返回 `AuthTokens` 后断言必红 | 改写（场景表「刷新令牌获取新 access token」） |
| RBAC 验收 `.py:553-575`（「提交登出请求」步骤，L558 导入令牌黑名单键前缀） | 黑名单模块移除后 ImportError | 改写（场景表「登出使 token 失效」） |
| `docs/api/openapi.yaml` L195-241、L2210 | 契约描述与必填性 | 见「API 契约」 |
| `_admin_headers`（`test_integration_rest_api.py:307` 起）以真实 JWT 服务签发 admin 令牌、不建会话 | 令牌无会话声明→新实现下 401 | 改为经认证服务建会话后签发（或登录后写入会话记录），保持「不落角色行」的既有取舍 |
| `src/entrypoints/api_app.py:120` 手工构造 `RoleService`（现仅注入 role_repo 与 user_role_repo） | 新增构造参数后缺参即 TypeError | 注入 `user_role_version_store`（见「链路接线断言清单」） |

### 前一个故事学习经验 Lessons Learned from Previous Story

**来源:** [Story 91-1-api-auth-unification](./91-1-api-auth-unification.md)、[Story 91-2](./91-2-outbox-dead-letter-termination.md)、Story 7-2 遗留项清偿（提交 `71f91b09`、`38ea7de5`）

**关键学习/Key Learnings:**
- 认证类修复的有效期必须互相覆盖：吊销条目的存活时间短于令牌寿命会留下「复活」窗口（7-2 清偿中黑名单缺省 24 小时短于刷新令牌 7 天）
- 「仅接线不验行为」会产生恒绿：等保测试类里的 `_is_session_expired` 自写自测、验收里的空操作步骤，都让「会话超时」在纸面完成
- 认证服务的审计事件从未真正发布：组合根未注入 `event_publisher`，`_publish_audit_event` 直接返回
- 真实链集成测试的形态已成熟：`tests/integration/test_integration_rest_api.py::TestLoginTokenRealChain`（`create_app()` 全量装配 + 真实登录 + 真实 Redis），Redis 键按测试自产标识清理并登记为用例收尾（失败同样执行）
- 9 个路由文件的认证依赖已单点化（91-1，`get_current_user_dependency`）——本 Story 只改这一处

**应用到本故事/Applied to This Story:**
- [ ] 会话记录的 TTL 不得早于其绝对到期时间（整秒截断加裕量）
- [ ] 删除全部自证与空操作用例，以真实行为断言替代
- [ ] 组合根向 `auth_service` 注入 `event_publisher`，并以测试锁定审计事件发布
- [ ] 新增集成用例沿用 `TestLoginTokenRealChain` 与「清理登记先于断言」的写法

### Git 情报（近期提交模式）

- `38ea7de5`、`1b22505d`（7-2 遗留项清偿评审修订）：认证服务改动均「先红后绿」+ 独立评审；端口协议签名随实现同步（`TokenBlacklistPort.add` 补 `ttl` 的教训——本 Story 的端口契约在 Task 0 一次定清）
- `71f91b09`：组合根「零私有函数纪律」——需要工厂时放 `src/infrastructure/config/`；本 Story 的 Redis 实现以 `register_port(impl=lambda resolver: ...)` 形式注册即可
- 测试文件命名不含故事编号；新增文件一律功能性命名

---

## 🤖 开发代理记录 Dev Agent Record

### 使用模型 Agent Model Used

| 配置项 | 值 |
|--------|-----|
| **Model** | Claude Code (glm-5.4) |
| **Version** | create-story workflow（`bmad-create-story` skill） |
| **Execution Date** | 2026-11-29 |

### 调试日志引用 Debug Log References

| 配置项 | 路径 |
|--------|------|
| **Workflow Config** | `.claude/skills/bmad-create-story/workflow.md` |
| **Template** | `.claude/skills/bmad-create-story/template.md` |
| **Epic 配置** | `_bmad-output/planning-artifacts/epics_v1.0.md`（Epic 91 不在其中追踪——见 `sprint-status.yaml` Epic 91 段与 Story 91-1/91-2） |
| **架构文档** | `docs/architecture/architecture.md`、`docs/architecture/arch-appendix.md` |
| **前一个 Story** | `_bmad-output/implementation-artifacts/stories/91-2-outbox-dead-letter-termination.md` |
| **Sprint 状态** | `_bmad-output/implementation-artifacts/sprint-status.yaml` |

### 完成清单 Completion Notes List

- [x] 故事需求来源已核对（Story 1.9 审查待实现项、Story 1.12 会话超时验收项、7-2 代码审查留项——Epic 91 为技术债清偿专项，不在 `epics_v1.0.md` 追踪）
- [x] 架构约束从 `architecture.md` 提取
- [x] 前一个故事学习经验整合
- [x] 状态设置为 `ready-for-dev`
- [x] SDD+TDD 融合开发要求定义完成
- [x] 项目结构对齐统一规范
- [x] 终极上下文引擎分析完成——已创建全面的开发者指南

### 文件清单 File List

**创建的文件/Created Files:**
- `_bmad-output/implementation-artifacts/stories/91-3-token-session-lifecycle.md`

**待创建的文件/To Be Created (Dev Story 实施):**
- `src/domain/entities/auth_session.py` - 会话值对象
- `src/domain/ports/auth_session_store.py` - 会话存储端口与结果枚举
- `src/domain/ports/user_role_version.py` - 用户角色版本端口
- `src/infrastructure/security/auth_session_store.py` - Redis 实现（含 Lua 脚本）
- `src/infrastructure/security/user_role_version_store.py` - Redis 实现
- `tests/unit/infrastructure/security/test_auth_session_store.py` - 单元测试
- `tests/unit/infrastructure/security/test_user_role_version_store.py` - 单元测试
- `tests/unit/architecture/test_arch_auth_session.py` - SDD 架构验证
- `tests/integration/test_integration_auth_session.py` - 集成测试（真实 Redis）
- `tests/acceptance/test_acceptance_rbac_permission_management.feature` / `.py` - 既有文件内新增与改写场景

**待修改的文件/To Be Modified (Dev Story 实施):** 见「项目结构说明」与「回归面清单」；移除 `src/domain/ports/token_blacklist.py`、`src/infrastructure/security/token_blacklist.py`、`tests/unit/infrastructure/security/test_token_blacklist.py`。

---

## 📊 故事详情 Story Details

| 配置项 | 值 |
|--------|-----|
| **Story ID** | 91.3 |
| **Story Key** | 91-3-token-session-lifecycle |
| **File** | `_bmad-output/implementation-artifacts/stories/91-3-token-session-lifecycle.md` |
| **Status** | `ready-for-dev` |
| **Epic** | Epic 91: 技术债清偿专项（2026-11-29 重开） |
| **价值组** | 安全与合规——认证会话生命周期 |
| **优先级** | P2（安全加固 + 技术债；无合规条目覆盖；趁 REST API 无外部集成方完成破坏性变更） |
| **覆盖 FR** | 无直接 FR。需求来源：Story 1.9 审查待实现项（:1008）、Story 1.12 会话超时验收项（:97，由「等保身份鉴别」派生）、7-2 代码审查留项 DF31~DF33；关联 FR-SC-01（认证与 RBAC）、FR-UI-03（统一认证）、COMP-02 |
| **来源** | 代码审查留项（三处，见文件头） |

### 完成总结 Completion Summary

1. [x] All tasks defined 所有任务定义完成
2. [x] All acceptance criteria specified 所有验收标准已定义
3. [x] Architecture constraints extracted 架构约束已提取
4. [x] Previous story learnings integrated 前一个故事学习经验已整合
5. [x] Sprint status synced to `ready-for-dev`

### 偏离声明（OD-n 前缀）

| OD | Gap（四要素：描述 / 触发条件 / 归宿 / 承接方） | V1 归宿 |
|----|-----------------------------------------------|--------|
| OD-1 | **破坏性契约变更不做弃用期** — 描述：`/auth/refresh` 响应新增必填的 `refresh_token`、旧刷新令牌即时失效、部署前签发的令牌全部作废；业界做法为 `Deprecation`/`Sunset` 头或版本化端点 — 触发条件：出现外部集成方时，其后续的破坏性变更须带弃用期 — 归宿：REST API 部署编排与集成方接入专项 — 承接方：该专项立项时复核（本条随 Story 实施登记 `deferred-work.md`） | 外部集成方接入专项 |
| OD-2 | **在已完成 Epic 下追加故事** — 描述：Epic 91 于 2026-10-15 关闭（2/2），本 Story 经用户裁定重开该 Epic 立项（`epic-91: in-progress`，汇总分母同步）— 触发条件：Story 91-3 完成后 Epic 91 重新关闭 — 归宿：Epic 91 收尾 — 承接方：Epic 91 收尾时复核汇总统计 | 本 Story 收尾 |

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

**故事版本/Story Version:** v1.0.1
**创建日期/Created:** 2026-11-29
**最后更新/Last Updated:** 2026-11-29
**更新说明/Description:**
- v1.0.1: 设计裁定落档（用户裁定 2026-11-29）——令牌黑名单随本 Story 移除、不与会话记录并存（Dev Notes「关键架构决策」DC-1）；立项事实补第 12 条（7-2-DF35：哈希键黑名单可被非规范编码绕过）与三条业界依据（RFC 7009、Okta「Revoke Tokens」、OWASP JWT Cheat Sheet）；同日热修（`JWTService._decode` 规范编码校验）与台账插入后勘正行号引用 8 处（立项事实第 4、5 条，JWT 声明规范项，测试分类表集成测试行，场景表「会话超时验证」行，结构树 2 行，回归面清单 1 行）及 Subtask 6.5 的台账行号，登记随黑名单移除的 `get_expires_at` 与保留的规范编码校验资产；Subtask 6.5 补 DF35 核销。
- v1.0.0: 创建故事文件（来源：Story 1.9 审查待实现项、Story 1.12 会话超时验收项、7-2 代码审查留项 7-2-DF31~DF33；用户裁定 2026-11-29：现在立项、范围扩大、做真正的轮换）
