# Story 7.6: API 契约测试（OpenAPI 3.1）

**Status:** `ready-for-dev`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→变异→重构循环，禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。

---

## 📖 Story 描述

**As a** 集成工程师（外部系统对接方、SDK 生成方）及平台研发/运维工程师,
**I want** 系统 API 通过 OpenAPI 3.1 契约测试（静态规范纯净度门禁 + 运行时双向零漂移门禁 + Schemathesis 运行态属性测试 + 向后兼容 1–2 个版本的基线门禁），并把 SAP 消息契约、领域事件契约与数据库（Alembic）契约一并纳入 100% 通过的契约门禁与可执行的 `sisys contract` 工具,
**So that** 确保 API 可用性与向后兼容性——发布前即可机械判定「文档即实现、实现即文档」，任何破坏性变更在 CI 阶段被拦截，并为 Story 7.7（API E2E）与 Epic 21/22（Web 前端）提供单一权威真源（Single Source of Truth）的 API 契约基线。

### 业务价值

- **集成可信度**：覆盖 `epics_v1.0.md` Story 7.6 的 NFR-INT-05（SAP 协议兼容性），并合并承接 PRD 测试方法「契约测试：所有 API 通过 OpenAPI 3.1 契约测试」所对应的 NFR-INT-01（OpenAPI 3.1 规范）与 NFR-IF-05（OpenAPI 3.1 契约测试通过率 100%）（见 OD-4）。
- **清偿跨 Story 指名归宿的存量漂移**：Story 7-2/7-3/7-4/7-5 已把「OpenAPI 3.1 全面治理与系统化契约测试」明确归口本 Story（`7-2-DF7` / `7-2-DF15②` / `7-2-DF28` / `7-3-OD-5` / `7-4-OD-25` / `7-5-OD-6` / `7-5-DF1` / `7-5-DF2`）。立项实测：手工维护的 `docs/api/openapi.yaml`（51 路径 / 59 操作）与运行时 `create_app().openapi()`（61 路径 / 72 操作）仅 44 个操作重合——28 个运行时操作零契约、15 个静态操作无运行时实现、42 行 OpenAPI 3.0 废弃语法 `nullable: true`、71 处遗留 `ErrorResponse`（`{detail}`）引用与真实统一错误体不符、38/59 个操作缺 `operationId`；`schemathesis 3.39.16` 已安装于 dev 组却全仓零调用。
- **在 Epic 7 中的承上启下定位**：7-2（REST）/7-3（网关）/7-4（仪表盘）/7-5（无障碍）已交付全部端点，本 Story 是 Epic 7 收口前的「契约定版」Story——冻结首版 API 基线 `v0.1.0`，使 7-7（API E2E）与 7-8（骨架屏）在确定的契约之上开发。

### 用户裁定（2026-12-14）

> 本 Story 立项前就八项范围分歧摆清实测事实与代价，**2026-12-14 经用户明确裁定：D-1 至 D-8 全部采纳推荐方案执行**（无改判），所有后续 AC、任务、追溯矩阵与偏离声明均严格以此为准。

| 编号 | 裁定项 | 实测事实与代价 | 裁定结论（2026-12-14 用户确认） |
|---|---|---|---|
| **D-1** | 存量 OpenAPI 漂移是否**全量**纳入本 Story 收口 | 28 个运行时操作零契约（战略档案 6 / 文档上传 6 / 领域词典 8 / 爬虫 4 / 检索溯源 2 / 系统指标 1 / 角色撤销权限 1）、15 个静态独有操作、21 个共有 schema 属性漂移、42 行 `nullable: true`、38 个操作缺 `operationId`、3 条路径双 `/api/v1` 前缀、1 条非法路径模板。全量收口意味 `docs/api/openapi.yaml` 由 4,943 行增至约 9,000 行量级，并需同步修订约 12 个既有 `test_api_contract_*.py` | **全量纳入**——本 Story 即 7-2/7-3/7-5 明文指名的「契约治理专项」归宿；「100% 符合 OpenAPI 3.1」在漂移未清前不可能成立 |
| **D-2** | 网关全局错误响应是否**逐操作内联挂载**（取代 7-3 OD-5「不逐操作挂引用」） | Schemathesis `status_code_conformance` 以操作级 `responses` 为准：未声明的 401/400/429/413/411 一旦实际出现即判不符合。7-3 OD-5 当初选择不逐操作挂载的理由是「60 个受保护操作逐一改写收益低且扰动既有对账用例」 | **逐操作内联挂载**——静态侧以 YAML 锚点/别名保持 DRY（加载后即内联对象，不违反 `test_api_contract_api_gateway.py` 的「禁止操作级 `$ref` 指向 `components.responses`」规则），运行时侧由集中生成器按策略注入 |
| **D-3** | 运行时 `/openapi.json` 是否**真实化**（清偿 `7-2-DF15②`） | 运行时默认生成 `title="FastAPI"`、无 `servers`、全部操作自动声明 `422 HTTPValidationError`（真实行为是 400 + `DomainErrorResponse`）、安全方案为 `OAuth2PasswordBearer`（静态为 `OAuth2`/`Bearer`）、运行时缺 `DomainErrorResponse` 模型 | **纳入**——集中生成器 `src/interfaces/api/openapi_schema.py` 统一修正，零漂移门禁才有对账基础 |
| **D-4** | `7-5-DF1`（网关独立 500 兜底缺 `error.context`）与 `7-5-DF2`/`7-3-DF30`（全局中间件未清洗 `X-Request-ID`）是否纳入 | 两条留项的触发条件均明文为「Story 7.6 API 契约治理」；`X-Request-ID` 清洗属**对客户端可见的行为变更**（规范描述由「原样回显」改为「清洗后回显」） | **纳入**——统一错误体与追踪头一致性是 `response_schema_conformance` 与错误体契约闭合的前提；行为变更经 OD-10 显式声明 |
| **D-5** | 数据库契约对账暴露的存量缺口是否纳入（`BrandTemplateModel` 漏导出 / memory 三表无迁移 / `OutboxModel` 索引声明 / `saga_instance` 原生 SQL） | `pg_registry.metadata` 29 表 vs 迁移 28 表：`brand_templates` 模型存在但未导入；`memory_metadata`/`memory_change_history`/`memory_group_members` 有 ORM 无迁移（仅靠 `create_all` 兜底）；`7-4-DF4` 索引声明缺失；`saga_instance` 走原生 SQL | **纳入**——漏导出与索引声明零风险修复；memory 三表**新增**迁移 `022`（禁改已合入迁移）；`saga_instance` 进显式白名单不反向重构 |
| **D-6** | 工具链修复面：pre-commit 三个 push 钩子 / Makefile / `validate_schemas.py` / `check_coverage_gates.py` | `validate-openapi` 钩子与 Makefile 目标指向不存在的 `openapi/openapi.yaml`；`validate-schemas` 脚本 `project_root` 算错导致虚绿且要求领域层含 Pydantic（与硬约束冲突）；`pytest-bdd` 钩子指向不存在的 `tests/features/`；`make validate-contracts` 缺 `--experimental=openapi-3.1`；覆盖率门禁脚本缺 `src/interfaces` 档位 | **纳入钩子与脚本缺陷修复**（属既有工具的纠错，非新增 CI 行为）；覆盖率 `src/interfaces ≥85%` 档位采用「先测后定」；**`.gitea/workflows/*.yaml` 零改动**（CI 已在 integration 阶段执行 `tests/contracts`，见 OD-12） |
| **D-7** | Schemathesis 认证层是否**排除** LLM/沙箱依赖操作 | `plans/generate`、`agents/{id}/run`、`tools/{slug}/execute`、`search/evaluate`、`search/summary`、`search/trace`、`checkpoints/recover`、`documents/{id}/parse` 等会触发 LLM 调用或 Docker 沙箱：CI 无 LLM 凭据必然 5xx，且属性测试会产生不可控调用成本 | **显式冻结排除集 + 陈旧条目守卫**——被排除操作仍由 AC-1/AC-2 静态门禁与匿名层（401/400 契约）覆盖（见 OD-8） |
| **D-8** | 是否新增 CLI 命令组 `sisys contract`（九模块） | FR-IF-01 P1「内部工具 100% 有 CLI 入口」；7-4/7-5 均按 R4 交付 CLI 触点；代价是新增 2 个轻量接口模块并守卫启动 P95 < 500ms | **纳入**——`check` / `compat` / `diff` 三条只读诊断命令，模块顶层零重导入 |

---

## ✅ Acceptance Criteria 验收标准

### AC-1: 静态 OpenAPI 3.1 规范治理与纯净度门禁（`docs/api/openapi.yaml` 单一权威真源）

**Given** 手工维护的 OpenAPI 3.1 规范 `docs/api/openapi.yaml`（`servers[0].url` 含 `/api/v1`，故 `paths:` 键不带 `/api/v1` 前缀）及其拆分出的嵌入微服务规范 `docs/api/openapi-embedding.yaml`
**When** 运行静态规范门禁（`openapi-spec-validator 0.7.2` 的 `validate` + `OpenAPIV31SpecValidator` 结构校验，以及领域层纯标准库 `OpenApiSpecLinter` 纯净度规则）
**Then** 两份规范均通过 OpenAPI **3.1.0** 结构校验（零错误），且纯净度规则 L1–L8 全部通过：零 `nullable: true`、零「路径键以 `servers` URL 路径开头」的双前缀、路径模板参数与 `parameters[in: path]` 双向一致、全部操作具备全局唯一的小驼峰 `operationId`（`^[a-z][a-zA-Z0-9]*$`）、全部 4xx/5xx 响应体引用 `#/components/schemas/DomainErrorResponse`（零遗留 `ErrorResponse` 引用、零操作级 `$ref` 指向 `components.responses`）、零悬空 `$ref`、全部操作具备 `summary` 或 `description`
**And** 治理后主规范操作集合 = 运行时全部 72 个操作 + 待实现白名单 11 个操作（立项推算：71 路径 / 83 操作），其中待实现白名单（`x-implemented: false`）精确冻结为：`/security/*` 10 个操作与 `POST /api/v1/search/layered`；原静态独有的嵌入微服务 2 个操作移入独立规范、CLI 独有死契约 1 个操作删除

**验证标准/Validation Criteria:**
- [ ] `poetry run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml docs/api/baselines/openapi-v0.1.0.yaml` 退出码 0
- [ ] `tests/contracts/test_api_contract_openapi_conformance.py` 断言主规范：路径数 / 操作数 / schema 数与「治理后目标值」精确相等（立项推算 71 路径 / 83 操作，以 Task 4 实测为准并冻结进常量，任何后续增删必须同步更新常量——增删即契约变更）
- [ ] 28 个原零契约运行时操作全部登记：`/archive/{entries,entries/{archive_id},archive,staleness-checks,plans/{plan_id}}`、`/documents`、`/documents/batch`、`/documents/chunked/{init,parts,complete}`、`/documents/{document_id}`、`/documents/dictionary/{entries,entries/{term},refresh,snapshots,rollback/{version}}`、`/crawler/{tasks,tasks/{task_id},formats}`、`/search/trace`、`/search/trace/{document_id}`、`/system/metrics`、`/roles/{role_id}/permissions/{permission}`
- [ ] 15 个原静态独有操作全部有明确处置：10 个 `/security/*` 标 `x-implemented: false`（白名单）；`POST /api/v1/search/layered` 标 `x-implemented: false`（白名单）；`GET /health` 与 `POST /v1/embeddings` 移入 `docs/api/openapi-embedding.yaml`；`POST /documents/{document_id}/versions/snapshot` 死契约删除
- [ ] 21 个共有 schema 漂移逐一对齐运行时真实形态（以运行时 Pydantic 模型为准，含 `AssignPermissionRequest`、`AuditLogResponse`、`DocumentParseResponse`、`DocumentVersionSnapshotResponse`、`ToolVersionCreate` 的 `required` 集合与字段集）
- [ ] 安全方案统一：仅保留 `Bearer`（`http` / `bearer` / `JWT`），受保护操作一律 `security: [{Bearer: []}]`，透传操作（恰 5 个：`POST /auth/login`、`POST /auth/refresh`、`POST /auth/logout`、`GET /system/health`、`GET /system/metrics`）一律 `security: []`；占位 `OAuth2`（`auth.example.com`）方案删除
- [ ] 对账器具备判别力：每条纯净度规则均配正负样本自检（注入违规样本必红、还原必绿）

---

### AC-2: 运行时 Schema 真实化与「运行时 ↔ 静态」双向零漂移门禁

**Given** 真实应用工厂 `create_app()`（`src/entrypoints/api_app.py`）挂接集中式 OpenAPI 生成器 `src/interfaces/api/openapi_schema.py`（`API_TITLE="sisys API"`、`API_VERSION="0.1.0"`、`servers=[{"url": "http://localhost:8000"}]`、单一 `Bearer` 安全方案、去除自动生成的 `422 HTTPValidationError` 并按网关策略逐操作注入 400/401/411/413/429 内联错误响应），全部 72 个路由装饰器显式声明 `operation_id` 与操作专属 `responses=`
**When** 执行零漂移门禁 `tests/contracts/test_api_contract_openapi_runtime_drift.py`（按 `"/api/v1" + yaml_path` 映射，递归对账 `info.title/version`、`openapi` 版本、`servers` 主机、安全方案名、路径集、方法集、`operationId`、`tags`、`parameters(name/in/required/type/enum)`、`requestBody.required` 与媒体类型、2xx 响应 schema 树签名、4xx/5xx 状态集合与错误体引用）
**Then** 运行时与静态规范**双向零漂移**：静态操作集（去除待实现白名单）== 运行时操作集；每个共有操作的上述全部维度逐一相等
**And** 运行时声明的错误契约与真实行为一致：非法请求体 / 非法查询参数实际返回 **400 + `EXCEPTION_201`**（非 FastAPI 默认 422）；未认证访问受保护操作返回 401 + `EXCEPTION_205` 并带 `WWW-Authenticate: Bearer`；超限流返回 429 + `EXCEPTION_501` 并带 `Retry-After` 与 `X-RateLimit-*`；全部错误体通过 `DomainErrorResponse` 的 JSON Schema 2020-12 校验

**验证标准/Validation Criteria:**
- [ ] `create_app().openapi()["info"]["title"] == "sisys API"`、`["version"] == "0.1.0"`、`["openapi"] == "3.1.0"`
- [ ] 运行时 `components.securitySchemes` 的键集合 == `{"Bearer"}`；运行时 `components.schemas` 含 `DomainErrorResponse` 与 `DomainErrorDetail`，不含 `HTTPValidationError`、`ValidationError`、`ErrorResponse`
- [ ] 72 个运行时操作 100% 具备 `operationId` 且与静态逐操作相等；类名碰撞消歧：运行时不再出现 `src__interfaces__api__audit__ArchiveRequest` 等 4 个全限定名 schema
- [ ] 待实现白名单守卫：静态标 `x-implemented: false` 的操作集合 == 冻结白名单，且这些操作在运行时路由表中**不存在**（任一条件不满足即红——防「挂载后忘记移出白名单」）
- [ ] 对账器正负样本自检 ≥ 12 类（改 `operationId`、增删方法、改 `required`、改字段类型、改可空形态、增删参数、换安全方案名、改 `requestBody.required`、改 2xx 状态码、改错误体引用、改 `tags`、改 `info.version`）
- [ ] `tests/unit/interfaces/api/test_app.py` 的 `_PROTECTED_OPERATIONS` 认证矩阵与路由表双向对账零回归；`test_arch_api_gateway.py` 零漂移

---

### AC-3: Schemathesis 运行态契约测试（全量操作、三层覆盖、确定性、可检出）

**Given** 已启用 OpenAPI 3.1 实验开关（`schemathesis.experimental.OPEN_API_3_1.enable()`——实测 3.39.16 默认拒绝加载 OAS 3.1）并以静态规范为契约源（`schemathesis.from_pytest_fixture` 延迟加载真实 `create_app()` 实例，`base_url="http://testserver"`），测试进程经 `GATEWAY_RATE_LIMIT_*` 环境变量放宽三层令牌桶，Hypothesis 采用固定种子与 `SISYS_CONTRACT_MAX_EXAMPLES`（缺省 25）上限
**When** 在真实服务（PostgreSQL + Redis，CI 的 docker-compose 提供；本地不可达时动态 `pytest.skip`）上运行三层契约测试
**Then** **匿名层**（全部 72 个已实现操作）：受保护操作返回 401、透传操作返回声明的 2xx/4xx，`not_a_server_error` / `status_code_conformance` / `content_type_conformance` / `response_schema_conformance` 全部通过；**认证层**（管理员 Bearer 令牌，排除冻结的 LLM/沙箱依赖操作集）：正负数据生成下 2xx/4xx 全部符合契约，`negative_data_rejection` 通过；**行为一致性层**：400/401/429/413/500 五类真实响应体逐一通过 `DomainErrorResponse` 校验
**And** 契约测试具备**检出力**（变异实证）：在内存副本中篡改响应 schema（字段类型 / 必填）、新增未声明状态码、或临时使某端点返回未声明的 5xx，均被对应检查项检出；全量契约套件墙钟耗时 **< 5 分钟**（乘 `SISYS_TEST_PARALLELISM`）

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_api_contract_openapi_runtime.py`（匿名层）与 `tests/contracts/test_api_contract_openapi_runtime_auth.py`（认证层）全绿，操作覆盖数 = 72（匿名层）/ 72 − 排除集基数（认证层）
- [ ] 认证层排除集为冻结常量 `_STATEFUL_EXCLUDED_OPERATIONS`（每项附原因），并断言「排除集 ⊆ 规范操作集」（规范删改后陈旧条目即红）
- [ ] 认证令牌经真实 `JWTService(load_auth_config())` 签发（`sub` 为 admin 角色用户），**零 `unittest.mock`**；令牌经 `case.headers["Authorization"]` 逐例注入（不注册进程级全局 auth provider，避免 xdist 同 worker 串扰）
- [ ] 确定性：`hypothesis.seed` 固定或 `derandomize=True`，连续 5 次运行结果一致
- [ ] `tests/integration/test_integration_api_contract.py` 断言全量契约套件耗时 < 300 秒 × `SISYS_TEST_PARALLELISM`，且 50 路并发（认证态只读端点）100% 返回声明状态码、零 5xx

---

### AC-4: 向后兼容性——基线冻结、领域兼容性判定引擎与 1–2 版本窗口门禁

**Given** 领域层纯标准库兼容性判定引擎 `src/domain/services/openapi_compatibility.py::OpenApiCompatibilityService`（零外部依赖，迭代式遍历 + 显式深度上限 64 + `$ref` 解引用按「文档 + 引用串」记忆化防环与指数展开）与冻结基线目录 `docs/api/baselines/`（文件名 `openapi-v<API 版本>.yaml`，内容为对应版本发布时静态规范的逐字节副本）
**When** 以当前静态规范为 `current`、基线目录中最近 1–2 个（`DEFAULT_BASELINE_WINDOW = 2`，`MAX_BASELINE_WINDOW = 2`）语义化版本降序基线为 `baseline` 逐对执行 `diff(current, baseline)`
**Then** 每一对输出不可变 `CompatibilityReport`（`baseline_version` / `current_version` / `changes` / `breaking_count` / `allowed_removal_count` / `is_compatible`），全部变更按 **3 级严重度**（`BREAKING` / `NON_BREAKING` / `INFO`）与 **25 类变更种类**逐一归级；`is_compatible` 当且仅当 `breaking_count == 0`
**And** 首版基线 `docs/api/baselines/openapi-v0.1.0.yaml` 冻结落盘并由契约测试以 SHA-256 锁定（任何对基线文件的改写即红——基线不可变）；当前规范相对该基线零破坏性变更；经「弃用周期」移除的操作（在基线中已标 `deprecated: true`）被归级为 `DEPRECATED_OPERATION_REMOVED`（`NON_BREAKING`）而非 `OPERATION_REMOVED`（`BREAKING`）

**25 类变更归级表（Task 0 冻结，领域引擎单一真源）：**

| 严重度 | 变更种类（`ApiChangeKind`） | 判定要点 |
|---|---|---|
| `BREAKING` | `PATH_REMOVED` | 基线路径在当前消失（路径下全部操作均已在基线弃用 → 降级为 `DEPRECATED_OPERATION_REMOVED`） |
| `BREAKING` | `OPERATION_REMOVED` | 路径仍在但方法被移除（基线已 `deprecated: true` → 同上降级） |
| `BREAKING` | `OPERATION_ID_CHANGED` | `operationId` 变更破坏 SDK 生成方法名稳定性 |
| `BREAKING` | `REQUEST_BODY_ADDED` | 原无请求体的操作新增（无论是否必填）请求体 |
| `BREAKING` | `REQUEST_BODY_BECAME_REQUIRED` | `requestBody.required` 由 false 变 true |
| `BREAKING` | `PARAMETER_ADDED_REQUIRED` | 新增 `required: true` 参数（query/path/header/cookie） |
| `BREAKING` | `PARAMETER_REMOVED` / `PARAMETER_CONSTRAINT_TIGHTENED` | 必填参数被删；类型收窄、`enum` 缩小、`format` 新增、数值/长度边界收紧、可空→必填、`in` 位置变化 |
| `BREAKING` | `REQUEST_SCHEMA_TIGHTENED` | 请求体 schema：`required` 新增、属性删除、类型收窄、`enum` 缩小、可空→必填、`additionalProperties` 由 true/省略变 false |
| `BREAKING` | `REQUEST_CONTENT_TYPE_REMOVED` | 请求体媒体类型集合缩小 |
| `BREAKING` | `RESPONSE_STATUS_REMOVED` | 已声明的 2xx 或操作专属错误状态码被移除 |
| `BREAKING` | `RESPONSE_SCHEMA_TIGHTENED` | 响应 schema：属性删除、`required` 集合缩小、类型收窄、`enum` 缩小 |
| `BREAKING` | `SECURITY_TIGHTENED` | 由无认证变需认证、安全方案数量增加、方案类型或 `scheme`/`flows` 变化 |
| `NON_BREAKING` | `PATH_ADDED` / `OPERATION_ADDED` | 新增路径或方法 |
| `NON_BREAKING` | `PARAMETER_ADDED_OPTIONAL` / `PARAMETER_CONSTRAINT_LOOSENED` | 新增可选参数；类型放宽、`enum` 扩大、必填→可空、边界放宽 |
| `NON_BREAKING` | `REQUEST_SCHEMA_LOOSENED` / `REQUEST_CONTENT_TYPE_ADDED` | 请求体约束放宽或新增媒体类型 |
| `NON_BREAKING` | `RESPONSE_SCHEMA_EXTENDED` / `RESPONSE_STATUS_ADDED` | 响应新增属性、新增必填字段（宽松读取）、类型放宽、可空放宽、新增状态码 |
| `NON_BREAKING` | `SECURITY_LOOSENED` / `DEPRECATED_OPERATION_REMOVED` | 认证放宽；弃用周期内移除 |
| `INFO` | `OPERATION_DEPRECATED` / `METADATA_CHANGED` | 新标弃用；`summary`/`description`/`tags`/`info` 文本变更（不进入破坏性计数） |

**验证标准/Validation Criteria:**
- [ ] `tests/unit/domain/services/test_openapi_compatibility.py` 对 25 类变更逐类注入正样本并断言归级精确（`kind` 与 `severity` 同时断言），另有 ≥ 8 组「易混淆对照」（如响应新增必填字段 = 非破坏 vs 请求新增必填字段 = 破坏；响应可空放宽 = 非破坏 vs 请求可空→必填 = 破坏）
- [ ] 线性复杂度与有界性守卫：对含 `DomainErrorDetail.cause` 自引用 `$ref` 的真实规范执行 diff 不递归溢出、不指数展开；构造深度 > 64 的嵌套 schema 返回带 `location` 的有界报告而非 `RecursionError`
- [ ] 报告有界：`changes` 条数上限 `MAX_CHANGES_REPORTED = 1000`，超出时按 `location` 字典序截断并置 `truncated=True`
- [ ] `tests/contracts/test_api_contract_compatibility.py`：基线文件存在、SHA-256 等于锁定常量 `_BASELINE_SHA256`、`current` 相对全部窗口内基线 `is_compatible is True`、`APPROVED_BREAKING_CHANGES` 白名单为空
- [ ] 变异实证：对内存副本逐类注入 13 种 `BREAKING` 变更 → 门禁逐项红；注入 `DEPRECATED_OPERATION_REMOVED` → 不计破坏性；还原后绿
- [ ] `sisys contract compat` 在真实基线目录上退出码 0；对注入破坏性变更的临时规范副本退出码 1 且输出全部破坏性明细

---

### AC-5: SAP 消息契约与协议版本兼容（NFR-INT-05）

**Given** `src/interfaces/sap/message.py::SAPMessage`（Pydantic v2）新增字段 `protocol_version: str = SAP_PROTOCOL_VERSION`（当前 `"1.0"`，由 `src/interfaces/sap/types.py` 的单一真源常量 `SAP_PROTOCOL_VERSION` 与受支持版本元组 `SAP_SUPPORTED_PROTOCOL_VERSIONS = ("1.0",)` 供给），`src/interfaces/sap/bus.py::deserialize` 在 Pydantic 模型校验后调用纯函数 `check_protocol_version`
**When** 反序列化任意 SAP wire 报文（JSON）
**Then** 含合法 `protocol_version` 的 16 字段报文反序列化成功；**遗留 15 字段报文（无 `protocol_version`）反序列化成功并归一为 `"1.0"`**（向后兼容 1 个版本的实证）；`protocol_version` 格式非法（非 `^\d+\.\d+$`）或不在受支持集合内时抛 `SAPProtocolVersionError`（`EXCEPTION_463`，`BusinessException` 子类，`context = {"protocol_version": <原始值>, "supported": ["1.0"]}`，HTTP 映射 400）
**And** 兼容窗口规则被数据驱动地守卫：`SAP_SUPPORTED_PROTOCOL_VERSIONS` 末项恒等于 `SAP_PROTOCOL_VERSION`，相邻受支持版本的小版本号之差恒为 1（「向后兼容 1 个版本」的机器可判据），升级协议版本时只需在元组中保留上一版本

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_sap_contract_message.py`：16 字段存在性与类型逐一断言；10 个必填字段名精确；`MessageType` 5 值 / `MessagePriority` 4 值 / `IsolationLevel` 复用领域枚举；默认值（`priority=NORMAL`、`isolation_level=L4_HARD`、`blackboard_visible=False`、`timeout_seconds=300`、`protocol_version="1.0"`）
- [ ] 遗留兼容：以「删去 `protocol_version` 键的 `model_dump_json()` 报文」模拟 1.0 之前的 wire 形态 → `deserialize()` 成功且 `protocol_version == "1.0"`
- [ ] 拒绝面：`"2.0"`、`"0.9"`、`"1"`、`"v1.0"`、`"1.0.0"`、空串均抛 `EXCEPTION_463`；未知键仍按既有 `extra="ignore"` 宽容策略忽略（容忍读者，前向兼容）并有显式断言
- [ ] wire 往返：`deserialize(serialize(msg)) == msg`（含 `protocol_version`）；`serialize()` 输出为 16 字段 JSON
- [ ] 绊线同步：`tests/unit/interfaces/sap/test_message.py` 字段总数绊线 15 → 16（类名 `TestFifteenFields` → `TestSixteenFields`）；`tests/acceptance/test_acceptance_sap_protocol.feature` 与步骤实现中的字段数文案同步
- [ ] 异常四项强制清单全部完成：定义文件（`sap_exceptions.py`）/ `_code_ranges.py` 的 `_CLASS_TO_SUBDOMAIN` 登记 / `__init__.py` 导出 / `EXCEPTION_HTTP_MAP` 注册（`tests/unit/interfaces/api/test_exception_handlers.py::TestExceptionHttpMap.expected_types` 同步）；`tests/unit/architecture/test_arch_sap_protocol.py` 的 SAP 异常定义点参数化列表扩为四类；`docs/architecture/sisys-uni-exception-design.md §3.3.2` 编码分配表与 `§3.7` 映射表补 463

---

### AC-6: 领域事件契约（53 个事件全量注册、规范化往返与通道双登记）

**Given** 领域事件基类 `src/domain/events/base.py::DomainEvent`（标准库 `frozen dataclass`，12 个核心字段，`__init_subclass__` 按 `event_type` 自动注册到 `DomainEvent._registry`，领域层**零 Pydantic**——epics 原文「Pydantic 模型验证领域事件」按 OD-2 映射为标准库契约）
**When** 仅执行 `import src.domain.events` 后遍历 `DomainEvent._registry`，并对每个注册事件类执行规范化往返 `to_dict(from_dict(d))`（`d = to_dict(event)`）
**Then** 注册表恰含 **53** 个 `DomainEvent` 子类（修复前仅 47——`saga_events` / `sandbox_events` / `tool_chain_events` / `tool_schema_events` 四个模块未在包级 `__init__.py` 导入导出）；每个事件满足：`event_type` 非空且等于类名、`schema_version` 匹配 `^\d+\.\d+\.\d+$`、dataclass `frozen`、规范化往返幂等（`to_dict(from_dict(to_dict(e))) == to_dict(e)`）、容器元素类型化还原（`list[T]` / `tuple[T, ...]` / `dict[K, V]` 的元素按注解还原为 `UUID` / `Enum` / `datetime`）
**And** `configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 恒为 **56** 键（53 个领域事件 + 3 个爬虫插件事件）且键值 100% 一致；每个已注册领域事件的 `event_type` 均存在通道映射（零漏登）

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_event_contract_registry.py::test_package_import_registers_all_events`：`len(DomainEvent._registry) == 53`，并逐一断言此前漏注册的 6 个事件在列（`SagaStatusChanged`、`SandboxSessionStarted`、`SandboxSessionTerminated`、`SandboxExecutionFailed`、`ToolChainExecuted`、`ToolSchemaValidationFailed`）
- [ ] `src/domain/events/__init__.py` 补齐 4 个模块的导入与 `__all__` 导出（此前 `BackupCompletedEvent`、`EncryptionKeyRotatedEvent` 亦未进 `__all__`，一并补齐）
- [ ] `DomainEvent._deserialize_value`（`base.py:387-411`）死分支修复：`if origin is not None:` 分支使 `list` / `dict` 分支不可达——重排为「先判 `list` / `dict` 再判 `Union`」；红阶段以 `HeartbeatTriggered.todo_items: tuple[str, ...]` 与含 `list[UUID]` / `dict[str, Enum]` 字段的样本事件实证「还原后元素类型错误」，修复后类型精确
- [ ] 既有事件测试零回归：`tests/unit/domain/events/`（26 文件，含注册表隔离夹具 `_isolate_domain_event_registry`）、`tests/contracts/test_event_contract_*.py`（6 文件）、`tests/contracts/test_event_channel_mapping_*.py`（8 文件）全绿；`tests/unit/architecture/test_arch_accessibility.py` 与 `test_arch_health_dashboard.py` 的 `_FROZEN_EVENT_COUNT == 56` 守卫不变
- [ ] `src/domain/events/` 仍满足：全文（含注释与 docstring）零 `pydantic` / 零 `sqlalchemy` 字串、零 `sap` 字串（`test_arch_sap_protocol.py::test_domain_events_zero_sap_references` 硬锁）、`lint-imports` 契约 5/5

---

### AC-7: 数据库契约（Alembic 迁移链全链往返与 ORM ↔ 迁移对账）

**Given** Alembic 迁移链（`deploy/postgresql/alembic/versions/001…021` 单线性链 + 本 Story 新增 `022_memory_tables.py`）与 ORM 共享元数据 `pg_registry.metadata`（`src/infrastructure/storage/postgresql/models/__init__.py`）
**When** 在**独立临时数据库**（`CREATE DATABASE sisys_contract_mig_<uuid8>`，`finally` 中 `DROP DATABASE … WITH (FORCE)`）执行全链往返 `upgrade head → downgrade base → upgrade head`，随后以 `information_schema` / `pg_indexes` / `pg_constraint` 与 ORM 元数据逐层对账
**Then** 全链往返零错误；对账三层全部通过——**表级**：ORM 表集合 ∪ 白名单 `{saga_instance}` == 迁移建表集合（含新增的 `memory_metadata` / `memory_change_history` / `memory_group_members`，`BrandTemplateModel` 经补导入后进入 `pg_registry.metadata`）；**列级**：每表列名集合与可空性逐一相等；**索引/约束级**：具名索引与 CHECK / UNIQUE / FK 约束名集合相等（`OutboxModel.__table_args__` 补声明 `ix_event_outbox_status` 与 `ix_event_outbox_created_at`——迁移 `001` 已建而 ORM 漏声明，清偿 `7-4-DF4`）
**And** 迁移链健康守卫通过：恰一个 head（`022`）、恰一个 base（`001`）、每个迁移脚本均定义 `upgrade()` 与 `downgrade()` 且 `ast.parse` 语法有效（修复 `tests/unit/architecture/test_sqlalchemy_architecture.py::test_alembic_migration_syntax` 指向不存在目录 `alembic/versions` 的虚绿缺陷）

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_database_contract_alembic.py::TestAlembicChainRoundtrip` 在临时库断言 `alembic current` 为 `022`（head）、`downgrade base` 后公共 schema 零业务表、再次 `upgrade head` 幂等
- [ ] `TestOrmMigrationParity` 三层对账零差异（差异只允许出现在 `_ALLOWED_TABLE_DIFFERENCES` 白名单：`{"saga_instance": "原生 SQL 仓储（saga_repository.py），非声明式 ORM——不反向重构"}`）
- [ ] `022_memory_tables.py` 的 DDL 单一真源为 `src/infrastructure/storage/postgresql/models/memory.py` 三个模型（列、可空性、`user_id` / `type` 索引、`name` 唯一约束、`memory_id` 外键 `ON DELETE CASCADE`、`ix_memory_group_members_group_user` 唯一索引），`downgrade()` 精确逆序删除三表；已合入的 `001`–`021` **零改动**（`git diff --stat deploy/postgresql/alembic/versions/` 仅新增 022 一个文件）
- [ ] `src/infrastructure/storage/postgresql/models/__init__.py` 修复：导入并导出 `BrandTemplateModel`；`__all__` 补 `MemoryGroupMemberModel`；删除 `AuditLogModel` / `AuditOutboxModel` 的重复条目
- [ ] 既有迁移测试零回归：`tests/integration/test_integration_accessibility.py::test_alembic_021_roundtrip_on_isolated_temp_database`（020↔021 往返）与其余单迁移静态断言全绿
- [ ] 变异实证：在临时库中重命名一列 / 删除一索引后对账必红；还原后绿

---

### AC-8: 四层端口契约治理能力、`sisys contract` CLI、工具链修复与统一错误体一致性

**Given** 按 R1–R4 落位的契约治理能力——**R1**：`src/domain/ports/openapi_spec_loader.py::OpenApiSpecLoaderPort` 与 `src/domain/ports/openapi_spec_validator.py::OpenApiSpecValidatorPort`（`@runtime_checkable Protocol`，零外部依赖）+ 领域值对象 `src/domain/value_objects/api_contract.py` + 领域服务 `OpenApiCompatibilityService` / `OpenApiSpecLinter`；**R2**：`src/application/ports/api_contract.py::ApiContractServicePort` + `src/application/services/api_contract_service.py`；**R3**：`src/infrastructure/contracts/`（YAML/JSON 规范加载器、`openapi-spec-validator` 适配器）+ 装配工厂 `src/infrastructure/config/api_contract.py`（`build_*(resolver)`）；**R4**：`src/interfaces/cli/commands/contract_commands.py` + `controllers/contract_controller.py`（`sisys contract check / compat / diff`）
**When** 经组合根 `bootstrap()` 解析三端口并执行 CLI，或运行统一错误体一致性探针
**Then** `resolve("openapi_spec_loader")` / `resolve("openapi_spec_validator")` / `resolve("api_contract_service")` 可达且运行态内省持有正确依赖；三条 CLI 命令输出完整结构（`--format json` / `table` / `pretty` / `accessible`）并以退出码表达门禁结论；`ApiGatewayMiddleware` 独立 500 兜底体补齐 `error.context = {}` 与 `X-Request-ID` 头（清偿 `7-5-DF1`）；`ExceptionContextMiddleware` 与 `exception_handlers.py` 共用 `src/interfaces/api/request_id.py::sanitize_request_id`（RFC 9110 可见 ASCII `[\x21-\x7e]{1,128}`），非法客户端 `X-Request-ID` 被替换为服务端生成的 UUID，**响应头与响应体 `request_id` 恒一致**（清偿 `7-5-DF2` / `7-3-DF30`）
**And** 工具链恢复真实性：pre-commit push 钩子 `validate-schemas` / `validate-openapi` / `pytest-bdd` 与 Makefile 目标全部指向真实路径且可执行；`scripts/tools/validate_schemas.py` 改为经 R2 端口的真实校验（对破坏性样本退出码非零）；新增 `make test-contracts`；`src/interfaces/cli/main.py` 挂载九模块且启动路径零重导入（子进程 `sys.modules` 守卫）；六边形架构守卫、端口契约与 CLI 启动 P95 < 500ms 零回归

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_port_contract_api_contract.py`：三端口 8 维 `PortSpec` 元数据（`name` / `interface` / `version="v1.0.0"` / `compatibility=()` / `lifetime=SINGLETON` / `owner` / `module` / `tags`）、工厂参数名 `resolver`、`TestApiContractServiceWiring`（运行态内省持有两个 R1 端口与领域服务）、`ContractGate.check_compatibility` 首版自检
- [ ] `tests/unit/interfaces/cli/test_contract_commands.py`：三条命令的 `execute_command` 契约（6 项共享选项全声明、短路优先级 `--yes`+`--cost-budget` 守卫 → `--dry-run` → `--mock` → `real_runner`）、退出码（有效/兼容 = 0；无效/破坏性/零基线 = 1）、`--window` 越界抛 `ValidationError(201)`、四格式输出；双子进程 `sys.modules` 守卫（零加载 `fastapi` / `pydantic` / `yaml` / `openapi_spec_validator` / `schemathesis` / `src.application.services.api_contract_service` / `src.domain.services.openapi_*`）
- [ ] `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py::test_non_domain_exception_renders_500_shape` 改写存量反断言：500 体内含 `"context": {}`，响应头含 `X-Error-Code: EXCEPTION_999` 与 `X-Request-ID`
- [ ] `tests/unit/interfaces/api/test_request_id.py`：清洗函数对合法值原样返回；空白 / 非 ASCII / 控制字符 / 超长（>128）返回 `None`；中间件对非法值回退生成 UUID；`exception_handlers.py` 两入口复用同一函数（AST 守卫零私有重复实现）
- [ ] `tests/unit/architecture/test_arch_api_contract.py::TestToolchainHooksReachable`：解析 `.pre-commit-config.yaml` 断言三个 push 钩子的 `entry` 命令与目标路径真实存在；解析 `Makefile` 断言 `validate-openapi` / `validate-contracts` / `test-contracts` / `test-bdd` 目标引用的路径真实存在
- [ ] `scripts/check_coverage_gates.py` 的 `src/interfaces ≥85%` 档位「先测后定」（Task 14.5）：实测 ≥85% 则增设档位；<85% 则不增设，并以实测数值在 `deferred-work.md` 续登记 `7-4-OD-25` / `7-5-OD-6`
- [ ] `poetry run lint-imports` 5/5、`test_hexagonal_architecture_constraints.py` 全绿、`tests/acceptance/test_acceptance_unified_cli.py` 的 CLI 框架 P95 < 500ms 零回归

---

### AC-9: 开发结束交付物与完成清单最终确认（收尾验收）

**Given** Task 0 ~ Task 14 全部完成
**When** 执行收尾验收场景
**Then** 本 Story「文件清单 File List」五节（新增源码与迁移 / 修改既有源码与配置 / 修改既有文档 / 新增测试 / 修改既有测试）与磁盘实际状态**双向对账**零差异（清单有、磁盘无 → 红；磁盘有、清单无 → 红）；全部测试文件可被 pytest 正常收集（子进程 `--collect-only` 非零收集且零错误）；`.feature` 全部场景与 `@scenario` 绑定 1:1 相等
**And** 全量门禁通过：`ruff check --no-cache` / `ruff format --check` / `mypy --no-incremental src/ tests/` / `lint-imports` / 分层覆盖率门禁 / 三条异常红线自查零输出 / Bandit 与 `detect-secrets`

**验证标准/Validation Criteria:**
- [ ] `tests/acceptance/test_acceptance_api_contract.py` 的 AC-9 场景以 `ast.parse` 解析本 Story 文件清单五节，逐项核对磁盘存在性（新增）与 git 变更事实（修改），双向零差异
- [ ] `test_feature_scenarios_all_bound()`：`.feature` 场景名集合 == `@scenario` 绑定集合，数量相等且无重复
- [ ] 子进程 `pytest -o addopts= --strict-markers --collect-only -q -p no:cacheprovider <全部新增与修改的 .py 测试文件>` 退出码 0、收集数 > 0（`.feature` 不送入收集）
- [ ] 全量门禁命令全部退出码 0，结果落档到故事「完成清单 Completion Notes List」

---

## 🏗️ SDD+TDD 融合开发

> ⚠️ **关键约束：** 每个 Task 必须独立完成完整的 TDD 循环（红→绿→变异→重构），禁止将测试编写与代码实现分离到不同 Task。

### SDD 规范定义（Task 0 — 必选前置）

> **执行顺序：** Task 0 必须在所有实现 Task 之前完成。SDD 规范是后续 TDD 测试的输入来源。

#### 领域事件 Schema (Domain Events)
- [ ] **零新增领域事件**：本 Story 不新增任何 `DomainEvent` 子类，`configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 恒为 56 键（`tests/unit/architecture/test_arch_accessibility.py::_FROZEN_EVENT_COUNT` 守卫不变）
- [ ] 使用标准库实现领域事件校验（`frozen dataclass` + `__post_init__` 守卫 + `_deserialize_value` 类型化还原），禁止在领域层依赖 Pydantic
- [ ] 事件命名符合规范（`[Aggregate][EventName]`，如 `DocumentProcessed`）；事件契约 = 「包级导入即注册（53）+ 规范化往返幂等 + 容器元素类型化还原 + 通道双登记」（定义见 AC-6，**不采用** `restored == orig` 的裸实例等值——`from_dict` 会把业务字段回填进 `payload`，该既有语义不在本 Story 变更）

#### 数据模型 (Data Models)
- [ ] 领域值对象定义位于 `src/domain/value_objects/api_contract.py`（全部 `@dataclass(frozen=True)`，零外部依赖）：

| 值对象 / 常量 | 关键字段与语义 |
|---|---|
| `ChangeSeverity(str, Enum)` | `BREAKING` / `NON_BREAKING` / `INFO` |
| `ApiChangeKind(str, Enum)` | 25 个成员（13 `BREAKING` + 10 `NON_BREAKING` + 2 `INFO`，逐一对应 AC-4 归级表） |
| `ApiChange` | `kind: ApiChangeKind`、`severity: ChangeSeverity`、`location: str`（JSON Pointer 风格，如 `/paths/~1roles/get/operationId`）、`baseline_value: Any`、`current_value: Any`、`detail: str` |
| `CompatibilityReport` | `baseline_version: str`、`current_version: str`、`changes: tuple[ApiChange, ...]`、`truncated: bool = False`；派生属性 `breaking_count` / `allowed_removal_count` / `is_compatible` |
| `SpecValidationResult` | `is_valid: bool`、`issues: tuple[str, ...]`（上限 50 条）、`openapi_version: str`、`title: str`、`api_version: str` |
| `SpecIdentity` | `openapi_version`、`title`、`api_version`、`path_count`、`operation_count`、`pending_operations: tuple[str, ...]`（`METHOD path`，升序） |
| `LoadedSpec` | `version: str`（语义化版本串）、`document: Mapping[str, Any]`（解析后的规范文档；映射本身不复制，调用方不得变更） |
| 常量 | `SUPPORTED_OPENAPI_VERSION = "3.1.0"`、`DEFAULT_BASELINE_WINDOW = 2`、`MAX_BASELINE_WINDOW = 2`、`MAX_SCHEMA_DEPTH = 64`、`MAX_CHANGES_REPORTED = 1000`、`MAX_VALIDATION_ISSUES = 50`、`OPERATION_ID_PATTERN = r"^[a-z][a-zA-Z0-9]*$"`、`SEMVER_PATTERN = r"^\d+\.\d+\.\d+$"`、`MAX_SPEC_FILE_BYTES = 8 * 1024 * 1024` |
| `parse_api_version(value: str) -> tuple[int, int, int]` | 严格 `SEMVER_PATTERN`（非法抛 `ValidationError(201)`，`context={"field": "api_version", "reason": ...}`） |

- [ ] 领域服务 `src/domain/services/openapi_compatibility.py::OpenApiCompatibilityService.diff(current, baseline) -> CompatibilityReport`：迭代式（显式栈）遍历，`$ref` 解引用以 `(id(document), ref)` 记忆化，深度上限 `MAX_SCHEMA_DEPTH`，报告上限 `MAX_CHANGES_REPORTED`
- [ ] 领域服务 `src/domain/services/openapi_spec_linter.py::OpenApiSpecLinter.lint(document) -> tuple[str, ...]` 与 `.pending_operations(document) -> tuple[str, ...]`：纯净度规则 L1–L8（见「API 契约」节），迭代式遍历同款有界性保证
- [ ] 接口层模型（R4）：`src/interfaces/api/shared_models.py` 新增 Pydantic v2 响应模型 `DomainErrorDetail`（`code: str`、`message: str`、`context: dict[str, Any]`、`cause: DomainErrorCause | None = None`）与 `DomainErrorResponse`（`error: DomainErrorDetail`、`request_id: str`）；遗留 `ErrorResponse(detail: str)` **退役删除**
- [ ] SAP 模型：`SAPMessage` 新增 `protocol_version: str = SAP_PROTOCOL_VERSION`（第 16 个字段，`SAP_PROTOCOL_VERSION` 经 `src/interfaces/sap/types.py` 单一真源常量默认值注入）
- [ ] 迁移规格：Alembic `022_memory_tables.py`（`down_revision = "021"`），三表 DDL 单一真源为 `models/memory.py`

#### 统一端口定义注册与管理 (Port Contract)
- [ ] 端口契约定义位于 `src/domain/ports`（R1 基础端口）与 `src/application/ports`（R2 具体应用端口）
- [ ] 端口注册中心位于 `src/domain/ports/registry.py`，所有新增端口登记为 `PortSpec`（全部加 `@runtime_checkable`）
- [ ] 端口实现仅在 `src/composition_root.py` 统一注册，工厂函数统一落位在 `src/infrastructure/config/api_contract.py`（组合根零私有工厂函数纪律；**参数名必须为 `resolver`** 以匹配 `resolver.py` 的 `spec.impl(resolver=self)` 契约），禁止业务代码直接实例化具体实现
- [ ] 端口解析器位于 `src/domain/ports/resolver.py`，CLI 仅通过抽象端口名解析
- [ ] 端口契约门禁位于 `src/domain/ports/contract_gate.py`，端口变更必须通过兼容性检查（`ContractGate` 仅管 Python `Protocol` 方法签名与生命周期，**不得**塞入 OpenAPI/HTTP 语义——HTTP 契约由本 Story 的领域兼容性引擎承载）
- [ ] 端口契约测试通过（`tests/contracts/test_port_contract_api_contract.py`）
- [ ] 接口命名符合单一职责，禁止同义接口重复定义；禁止在服务文件中本地定义 Protocol / Port 抽象
- [ ] 跨模块调用仅依赖抽象接口，不直接依赖实现类

**本 Story 端口清单（Single Source of Truth）：**

| 端口名 (`name`) | 架构角色 | 契约接口 (`interface`) | 版本 / 兼容策略 | 生命周期 (`lifetime`) | 责任归属 (`owner`) | 实现 / 工厂 (`impl`) | 模块 (`module`) | Tags |
|---|---|---|---|---|---|---|---|---|
| `openapi_spec_loader` | **R1 领域基础端口** | `src.domain.ports.openapi_spec_loader.OpenApiSpecLoaderPort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-contract` | `src.infrastructure.config.api_contract.build_openapi_spec_loader` → `YamlOpenApiSpecLoader` | `src.infrastructure.contracts.yaml_spec_loader` | `("api-contract", "openapi", "file-io")` |
| `openapi_spec_validator` | **R1 领域基础端口** | `src.domain.ports.openapi_spec_validator.OpenApiSpecValidatorPort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-contract` | `src.infrastructure.config.api_contract.build_openapi_spec_validator` → `OpenApiSpecValidatorAdapter` | `src.infrastructure.contracts.openapi_spec_validator_adapter` | `("api-contract", "openapi", "validation")` |
| `api_contract_service` | **R2 具体应用端口**（组合注入上述两项 R1 端口 + `OpenApiSpecLinter` + `OpenApiCompatibilityService`） | `src.application.ports.api_contract.ApiContractServicePort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-contract` | `src.infrastructure.config.api_contract.build_api_contract_service` → `ApiContractService` | `src.application.services.api_contract_service` | `("api-contract", "openapi", "application")` |

> **端口设计注记**：
> 1. **R1/R2/R3/R4 严格分层**：两个 R1 领域基础端口屏蔽「YAML/JSON 文件解析」与「OpenAPI 3.1 结构校验」的技术细节（支持未来替换为 Redocly/Spectral 等同类实现而不动上层）；`api_contract_service` 为 R2 具体应用端口，通过构造注入组合两个 R1 端口与两个纯领域服务；`src/infrastructure/contracts/` 提供 R3 实现与工厂；`src/interfaces/cli/` 承担 R4 适配。
> 2. **Schemathesis 不进入生产端口体系**：`schemathesis` 属测试期工具（dev 依赖组），仅在 `tests/contracts/` 内直接消费，**不为纯测试工具强造生产端口**（最小必要原则；运行态契约测试的契约源是静态规范，经本 Story 的 R1/R2 门禁保证与运行时零漂移）。
> 3. **既有端口零破坏**：不修改任何既有端口的 `PortSpec`、Protocol 签名与版本；`SchemaValidatorPort`（Tool IO JSON Schema Draft 7 兼容性，Story 4.3）与本 Story 的 OpenAPI 3.1 兼容性引擎职责正交、互不复用。

**核心类与端口方法契约表（Task 0 冻结）：**

| 所属组件 | 方法签名 | 同步/异步 | 返回类型与关键语义 | 抛出领域异常 |
|---|---|---|---|---|
| `OpenApiSpecLoaderPort` | `load(source: str) -> Mapping[str, Any]` | `async` | 读取本地规范文件并解析为映射（按扩展名 `.yaml`/`.yml`/`.json`；无扩展名时首非空白字符 `{` 判 JSON 否则 YAML）；拒绝目录与非常规文件、大小 > `MAX_SPEC_FILE_BYTES`、非 UTF-8、根节点非映射 | `NotFoundError(202)` / `PermissionDeniedError(204)` / `ValidationError(201)` |
| `OpenApiSpecLoaderPort` | `load_baselines(directory: str) -> tuple[LoadedSpec, ...]` | `async` | 读取目录下 `openapi-v*.yaml`，返回 `(version, document)` 元组并按语义化版本**降序**；空目录返回空元组 | `NotFoundError(202)` / `ValidationError(201)`（版本不可解析） |
| `OpenApiSpecValidatorPort` | `validate(document: Mapping[str, Any]) -> SpecValidationResult` | `async` | 强制 `openapi == "3.1.0"`（不符 → 201），经 `openapi-spec-validator` 的 `OpenAPIV31SpecValidator` 结构校验并归一为问题清单（上限 50 条，消息不含整份文档） | `ValidationError(201)` |
| `ApiContractServicePort` | `check_spec(source: str) -> SpecCheckReport` | `async` | `load → validate → lint` 汇总：`identity`、`structural_issues`、`purity_issues`、`is_valid`（报告态——结构/纯净度问题不抛异常，仅加载失败抛） | `NotFoundError(202)` / `PermissionDeniedError(204)` / `ValidationError(201)` |
| `ApiContractServicePort` | `check_compatibility(current_source: str, baselines_dir: str, *, window: int = DEFAULT_BASELINE_WINDOW) -> BatchCompatibilityReport` | `async` | `1 <= window <= MAX_BASELINE_WINDOW`；基线按降序取前 `window` 个逐对 `diff`；零基线 → `baselines=()` 且 `is_compatible=False`（无法证明兼容即不通过） | `ValidationError(201)`（`window` 越界）及加载类异常 |
| `ApiContractServicePort` | `diff(current: Mapping[str, Any], baseline: Mapping[str, Any]) -> CompatibilityReport` | 同步 | 纯函数委派 `OpenApiCompatibilityService`（契约测试与 CLI `diff` 共用同一实现） | `ValidationError(201)`（入参非映射 / `info.version` 非法 / `openapi` 非 3.1.0） |
| `OpenApiCompatibilityService` | `diff(current, baseline) -> CompatibilityReport` | 同步 | 25 类变更逐项归级（AC-4 表） | `ValidationError(201)` |
| `OpenApiSpecLinter` | `lint(document) -> tuple[str, ...]` / `pending_operations(document) -> tuple[str, ...]` | 同步 | L1–L8 纯净度问题（升序去重） / `x-implemented: false` 操作清单（`METHOD path`） | `ValidationError(201)`（入参非映射） |
| `sanitize_request_id` | `sanitize_request_id(raw: object) -> str \| None` | 同步 | `str` 且 `re.fullmatch(r"[\x21-\x7e]{1,128}", raw)` 命中则原样返回，否则 `None`（调用方决定回退：中间件生成 UUID，异常处理器回退 `"unknown"`） | 无 |
| `check_protocol_version` | `check_protocol_version(version: str, *, supported: Sequence[str] = SAP_SUPPORTED_PROTOCOL_VERSIONS) -> str` | 同步 | 格式合法且在受支持集合内 → 归一返回；否则抛 463 | `SAPProtocolVersionError(463)` |
| `InProcessSAPBus` / `deserialize` | `deserialize(payload: str) -> SAPMessage` | 同步 | `SAPMessage.model_validate_json(payload)` 后调用 `check_protocol_version(message.protocol_version)` | `pydantic.ValidationError`（Schema 层，原样透传——既有契约不变）/ `SAPProtocolVersionError(463)` |

#### 端口契约清单执行约束（强制）
- [ ] 本模板中的端口清单是唯一事实源（Single Source of Truth）
- [ ] 禁止新增未登记端口，禁止语义重复端口，禁止未同步更新 registry / resolver / contract test
- [ ] 每个端口必须同时具备 contract、registry、resolver、contract test、owner、version
- [ ] 未通过 Contract Gate 的端口变更不得进入实现 Task

#### 领域异常契约 (Domain Exception Contract)

> **原则**：异常是领域契约的一部分。本 Story 新增/修改的领域异常必须在 Task 0 中完成设计，禁止在实现 Task 中临时定义。
> **适用范围**：本清单仅针对定义在 `src/domain/exceptions/` 下、继承自 `DomainError`（别名 `BaseException`）的**领域异常**。
> **不在本清单范围：** FastAPI/Pydantic 框架原生异常、第三方 SDK 原始异常（由 `ErrorMapper` 映射）。
> **禁止 `raise ValueError`：** 所有验证失败均使用领域异常体系。
> 完整检查清单与全量异常分类详见 [`sisys-uni-exception-design.md §3.12`](../../../docs/architecture/sisys-uni-exception-design.md)。
> 编码分配策略详见 [`sisys-uni-exception-design.md §3.3`](../../../docs/architecture/sisys-uni-exception-design.md)。

> **编码策略**：沿用 Story 7-4/7-5 的「**零新码优先、精准复用既有标准异常**」——API 契约治理工具链的全部失败场景语义无损地复用 `ValidationError(201)` / `NotFoundError(202)` / `PermissionDeniedError(204)` / `ConfigurationError(101)`，**不新开 `api_contract` 子域**（注：`510–519` 已由 Story 7-5 预留给 `accessibility`，不得侵占）。唯一新增异常为 SAP 协议版本不兼容——该语义（对端协议版本不受支持）无法由既有三个 SAP 异常（460 超时 / 461 总线状态 / 462 黑板写失败）表达，落在 `sap` 子域预留段 `463–469`。

| 异常类 | Error Code | 直接父类（继承链） | HTTP 状态码 | 触发场景 | `context` 必填字段 |
|---|---|---|---|---|---|
| `SAPProtocolVersionError`（**新增**） | `EXCEPTION_463` | `BusinessException` | `400` | `deserialize()` 收到格式非法或不在 `SAP_SUPPORTED_PROTOCOL_VERSIONS` 内的 `protocol_version`（对端版本不兼容是调用方可处理结果——与 `ToolInputSchemaValidationError 395 → 400`、`GatewayMalformedRequestError 502 → 400` 同口径） | `{"protocol_version": "<原始值>", "supported": ["1.0"]}` |
| `ValidationError` | `EXCEPTION_201` | `BusinessException` | `400` | 规范文件 YAML/JSON 解析失败、根节点非映射、大小超限、非 UTF-8；`openapi` 版本非 3.1.0 或结构校验失败；`info.version` 非语义化版本；`window` 越界；基线文件名版本不可解析；`diff` 入参非映射 | `{"field": "...", "reason": "..."}` |
| `NotFoundError` | `EXCEPTION_202` | `BusinessException` | `404`（CLI exit 1） | 规范文件或基线目录不存在、传入路径是目录（对齐 7-5 `audit-html --file` 先例） | `{"resource": "openapi_spec", "identifier": "<路径>"}` |
| `PermissionDeniedError` | `EXCEPTION_204` | `BusinessException` | `403`（CLI exit 1） | 规范文件 / 基线目录无读权限（`PermissionError` 映射） | `{"resource": "openapi_spec", "identifier": "<路径>"}` |
| `ConfigurationError` | `EXCEPTION_101` | `SystemException` | `500`（CLI exit 1） | 运行环境缺少 `openapi-spec-validator` 依赖（`ImportError` 包装，镜像依赖组被裁剪时的 fail-loud） | `{"component": "openapi_spec_validator"}` |

- [ ] 归属模块与基类 — `SAPProtocolVersionError` 定义于 `src/domain/exceptions/sap_exceptions.py`（SAP 异常唯一定义点，`test_arch_sap_protocol.py::test_sap_exception_defined_only_in_registry` 守卫），继承 `BusinessException`
- [ ] 唯一编码分配 — `EXCEPTION_463` 取自 `sap: (460, 469)` 预留段；运行 `grep -r "EXCEPTION_463" src/domain/exceptions/` 验证无碰撞
- [ ] 构造器参数设计 — `protocol_version: str`、`supported: Sequence[str]`、`message: str | None = None`、`cause: Exception | None = None`（对齐 `SAPTimeoutError` 形态）；`context` 暴露原始值与受支持列表（原始值经 `repr()` 截断至 64 字符，防超长载荷注入日志）
- [ ] 消息安全性审查 — 错误消息面向调用方可理解，不泄露堆栈与内部路径
- [ ] 编码注册 — `_code_ranges.py` 的 `_CLASS_TO_SUBDOMAIN` 登记 `"SAPProtocolVersionError": "sap"`；更新 `sisys-uni-exception-design.md §3.3.2` 编码分配表与 `§3.7` HTTP 映射表（**CRLF 行尾保持**）
- [ ] 导出完整性 — 模块 `__all__` + 包 `src/domain/exceptions/__init__.py` 导入与 `__all__` + `EXCEPTION_HTTP_MAP` 注册 `SAPProtocolVersionError: status.HTTP_400_BAD_REQUEST`（`_http_status_of()` 精确命中，禁止依赖 `issubclass` 回退）
- [ ] 测试覆盖 — 构造/`to_dict()`/HTTP 映射/编码唯一性 + 子域范围测试全部通过：
    - `poetry run pytest tests/unit/domain/exceptions/ -v`（含 `test_error_code_uniqueness.py` + `test_code_ranges.py`）
    - `poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`（`TestExceptionHttpMap.expected_types` 同步新增一项）
- [ ] BDD 验收场景 — 异常路径的 Gherkin 场景纳入 Edge Cases（见下方「验收标准 Gherkin」）

#### API 契约 (API Contract)
- [ ] 遵循 OpenAPI 标准的 API 契约定义位于 `docs/api/openapi.yaml`（主应用，`servers[0].url = http://localhost:8000/api/v1`，**`paths:` 键不带 `/api/v1` 前缀**）与 `docs/api/openapi-embedding.yaml`（嵌入微服务，`GET /health`、`POST /v1/embeddings`，`servers[0].url = http://localhost:8000`）
- [ ] **不新增任何 REST 端点**（本 Story 为契约治理 Story；既有 72 个操作的请求/响应形态零变更——治理只对齐文档与实现，不改业务行为；唯一行为变更为 OD-10 的 `X-Request-ID` 清洗与 D-4 的网关 500 兜底补全）
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_openapi_conformance.py`、`test_api_contract_openapi_runtime_drift.py`、`test_api_contract_openapi_runtime.py`、`test_api_contract_openapi_runtime_auth.py`、`test_api_contract_compatibility.py`）
- [ ] API 版本管理正确（`/api/v1/[resource]`；`info.version == API_VERSION == "0.1.0"`，运行时常量与静态规范由零漂移门禁锁定）

**规范纯净度规则（`OpenApiSpecLinter` L1–L8，领域层单一真源）：**

| 规则 | 判定 | 问题文案前缀 |
|---|---|---|
| L1 | 任意节点出现 `nullable: true`（OpenAPI 3.0 关键字，3.1 下无效——实测 `Draft202012Validator({"type": "string", "nullable": True}).is_valid(None) is False`）；可空须写 `type: [T, "null"]` 或 `anyOf` 含 `{type: null}` | `L1 nullable` |
| L2 | 路径键以任一 `servers[*].url` 的路径部分开头（双前缀，如 `/api/v1/search/summary`） | `L2 double-prefix` |
| L3 | 路径模板 `{param}` 集合与该操作 `parameters[in: path]` 的 `name` 集合不相等（路径级与操作级参数合并后判定） | `L3 path-param` |
| L4 | 操作缺 `operationId`、不匹配 `OPERATION_ID_PATTERN`、或全文重复 | `L4 operationId` |
| L5 | 4xx/5xx 响应的 `application/json.schema` 非 `$ref: '#/components/schemas/DomainErrorResponse'`；出现 `$ref` 指向 `#/components/schemas/ErrorResponse`；出现操作级 `$ref: '#/components/responses/...'` | `L5 error-response` |
| L6 | 路径键不以 `/` 开头、含 `//`、`?`、`#` | `L6 path-key` |
| L7 | 任意 `$ref` 指向文档内不存在的位置（悬空引用） | `L7 dangling-ref` |
| L8 | 操作同时缺 `summary` 与 `description` | `L8 no-doc` |

**网关全局错误响应逐操作挂载策略（Task 0 冻结；静态 YAML 锚点与运行时生成器同口径）：**

| 操作类别 | 必须声明的错误响应 | 说明 |
|---|---|---|
| 全部 `/api/v1` 操作（含透传 5 个） | `400`、`411`、`413`、`429` | 400 = 请求校验失败（`EXCEPTION_201`/`EXCEPTION_242`）或网关请求行/路径不规范（`EXCEPTION_502`）；411 = `EXCEPTION_505`；413 = `EXCEPTION_504`；429 = `EXCEPTION_501`（响应头 `Retry-After` + `X-RateLimit-*`） |
| 受保护操作（67 个，`security: [{Bearer: []}]`） | 另加 `401` | `EXCEPTION_205`，响应头 `WWW-Authenticate: Bearer` |
| admin 角色路由（`/audit/**` 5 个、角色管理写操作、`GET /system/dashboard`） | 另加 `403` | `EXCEPTION_204`（`context.stage = "role_routing"`） |
| 存在资源缺失语义的操作 | 操作专属 `404` / `409` / `423` / `502` 等 | 保留各操作既有声明，对齐运行时 `responses=` |

> **静态侧 DRY 写法**：在 `servers:` 之后、`paths:` 之前新增顶层扩展块 `x-response-templates:`，以 YAML 锚点定义 `&sisys_bad_request` / `&sisys_unauthorized` / `&sisys_forbidden` / `&sisys_length_required` / `&sisys_payload_too_large` / `&sisys_rate_limited` 六个内联响应对象；`components.responses` 既有五项与各操作以别名（`*sisys_rate_limited`）引用——**加载后即为操作级内联对象**（不产生 `$ref`），满足 `test_api_contract_api_gateway.py::test_component_responses_not_attached_per_operation`。`x-response-templates` 为 `x-` 扩展，`openapi-spec-validator` 与 Schemathesis 均忽略；对账器与 linter 跳过该顶层键。**契约以加载后的字典结构为唯一判据**——等价的纯内联展开写法亦被接受。

#### CLI 契约 (CLI Contract — `sisys contract`)
- [ ] 三条只读诊断命令统一走 `src/interfaces/cli/controllers/base.py::execute_command(ctx, resolve, real_runner)`，控制器模块定义静态常量 `PORT_NAME = "api_contract_service"`；**3 条命令签名均须显式声明完整 6 项共享选项**（`yes: _params.YesOption = False`、`cost_budget: _params.CostBudgetOption = None`、`session: _params.SessionOption = ""`、`dry_run: _params.DryRunOption = False`、`mock: _params.MockOption = False`、`fmt: _params.FormatOption = _params.OutputFormat.TABLE`），与 Story 7-1/7-4/7-5 短路优先级（`--yes`+`--cost-budget` 守卫 → `--dry-run` → `--mock` → `real_runner`）100% 一致
- [ ] **退出码语义（门禁型命令）**：命令签名统一返回 `-> int`；`check`：规范有效 = 0，存在结构或纯净度问题 = 1；`compat`：窗口内全部基线兼容 = 0，存在破坏性变更或**零基线** = 1；`diff`：零破坏性 = 0，有破坏性 = 1。结论先以所选格式完整输出到 stdout，再以返回码表达门禁结果；`DomainError` 向上冒泡由 `main_cli.main()` 统一映射 stderr + exit 1
- [ ] **轻量启动硬约束**：`commands/contract_commands.py` 与 `controllers/contract_controller.py` 模块顶层仅导入标准库、`_params`、`controllers/base.py` 与 `formatters`；`yaml`、`openapi_spec_validator`、`pydantic`、`fastapi`、`schemathesis`、`src.application.*`、`src.domain.value_objects.*`、`src.domain.services.*` 全部延迟到 `real_runner` 函数体内（经端口解析后调用，控制器本身不直接导入领域模块）
- [ ] 文件读取的有界安全守卫（对齐 7-5 `audit-html` 先例）：`--spec` / `--baselines` / `--current` / `--baseline` 的存在性、体量与编码校验落位于 R3 加载器（经端口），`real_runner` 仅拦截空路径与含 NUL 字节路径（`ValidationError(201)`），使 `--dry-run` 与 `--mock` 零磁盘 IO

| 命令 | 选项与默认值 | 共享选项（6 项全声明） | 正常输出核心字段 | 退出码 |
|---|---|---|---|---|
| `sisys contract check` | `--spec PATH`（默认 `"docs/api/openapi.yaml"`） | `--yes` / `--cost-budget` / `--session` / `--dry-run` / `--mock` / `--format`（默认 `table`） | `valid`, `openapi_version`, `title`, `api_version`, `path_count`, `operation_count`, `structural_issues`, `purity_issues`, `pending_operations`, `verdict`（`[通过] PASS` / `[未通过] FAIL`） | 0 / 1 |
| `sisys contract compat` | `--spec PATH`（同上）, `--baselines DIR`（默认 `"docs/api/baselines"`）, `--window INT`（默认 `2`，合法范围 1–2） | 同上 | `current_version`, `window`, `baselines`（每项含 `version`, `breaking_count`, `non_breaking_count`, `is_compatible`）, `breaking_changes`, `verdict` | 0 / 1 |
| `sisys contract diff` | `--current PATH`（必填）, `--baseline PATH`（必填） | 同上 | `baseline_version`, `current_version`, `breaking_count`, `non_breaking_count`, `info_count`, `changes`（`kind` / `severity` / `location` / `detail`）, `verdict` | 0 / 1 |

#### 六边形架构约束（必须遵守）
> **执行顺序：** 所有实现 Task 仅可依赖下述层间方向。领域层不得引入任何第三方依赖。

**四层架构定义**
| 层次 | 目录 | 职责 |
|------|------|------|
| domain | `src/domain/` | 核心业务逻辑，零外部依赖（仅 Python 标准库） |
| application | `src/application/` | 用例编排、应用服务、应用层端口 |
| interfaces | `src/interfaces/` | 外部适配器（`api/`、`cli/`、`sap/`），零 `infrastructure` / `composition_root` / `entrypoints` 依赖 |
| infrastructure | `src/infrastructure/` | 技术实现（YAML 加载、OpenAPI 校验适配器、配置工厂） |

**领域层零依赖原则**
- 领域层（`src/domain/`）仅使用 Python 标准库
- 禁止导入：包括且不限于 langgraph, prefect, fastapi, pydantic, sqlalchemy, typer, redis, qdrant, minio, neo4j, aio_pika, litellm, instructor, requests, httpx, docker, psycopg2, bs4, lxml, reportlab, yaml, jsonschema, openapi_spec_validator, schemathesis, hypothesis, referencing

**依赖方向矩阵**
| 起点 \ 终点 | domain | application | interfaces | infrastructure |
|---|---|---|---|---|
| **domain** | — | ✗ 禁止 | ✗ 禁止 | ✗ 禁止 |
| **application** | ✓ 允许 | — | ✗ 禁止 | ✗ 禁止 |
| **interfaces** | ✓ 允许 | ✓ 允许 | — | ✗ 禁止 |
| **infrastructure** | ✓ 允许 | ✓ 允许 | ✗ 禁止 | — |

> **组装层注记**：`src/entrypoints/api_app.py` 与 `src/composition_root.py` 属架构圈外组装层——运行时 OpenAPI 生成器 `build_openapi_schema(app)` 定义于 R4 `src/interfaces/api/openapi_schema.py`，由 `api_app.py::create_app` 挂接为 `app.openapi`（`interfaces` 层零 `entrypoints` / `composition_root` / `infrastructure` 导入）。

#### 验收标准 Gherkin (Acceptance Tests)
- [ ] 功能测试文件：`tests/acceptance/test_acceptance_api_contract.feature`（首行 `# language: zh-CN`，按 AC-1~AC-9 分段加 73 位等号横幅，严格参考用户指定模板 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 的**形**：三行用户故事、`背景:`、`# ====` + `# AC-n:` 分节、纯中文步骤）
- [ ] 步骤实现文件：`tests/acceptance/test_acceptance_api_contract.py`（严格参考 `tests/acceptance/test_acceptance_postgresql_relational_layer.py` 的**形**：显式 `@scenario(文件名, 场景名)` 绑定、fixture 按名注入、步骤模块级平铺、`# ====` 分节、文件尾 `Shared Fixtures` 节；**不取其瑕**——禁止 `then` 步骤 `pass` 占位，全部步骤真实断言）
- [ ] 业务方评审通过
- [ ] 所有场景覆盖（Happy Path + Edge Cases + 异常路径 + 收尾清单双向对账）

**BDD 步骤实现约束：**
- 步骤函数使用文件级共享事件循环 `_shared_loop().run_until_complete()` 运行 async 测试（避免跨场景 `Event loop is closed`）
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- **取消全局 `Background` 探活**：文件级 `pytestmark` 仅挂 `pytest.mark.xdist_group("api-contract-acceptance")`；`@pytest.mark.database` / `@pytest.mark.redis` / `@pytest.mark.minio` 按场景精准标在对应 `@scenario` 函数上；所需服务不可达时在按需 `Given` 步骤中动态 `pytest.skip(...)`（禁止 `@pytest.mark.skip` 写死）
- **严禁 `scenarios()` 自动发现**（与 `@scenario` 并存会双执行）；文末独立 `test_feature_scenarios_all_bound()` 做「feature 场景数 == `@scenario` 绑定数」双向对账
- **全程禁用 `unittest.mock`**（哨兵/故障注入用手写薄包装）；HTTP 一律 `httpx.AsyncClient(transport=ASGITransport(app=app, client=(peer, 40000)), base_url="http://testserver")`；测试 500 探针时显式 `raise_app_exceptions=False`
- **`create_app()` 前置纪律**（沿用 7-5）：`create_app()` 装配期即 `resolve("auth_service")` 校验 `JWT_SECRET_KEY`（≥32 字符）——所有调用场景先注入测试密钥（行尾加 `# pragma: allowlist secret`）并**定向**暂存/恢复受影响 SINGLETON（严禁 `clear_singleton()` / `clear_scoped()` 全量清空）；限流键经 `build_key("gateway_ratelimit", f"{tier}:{identity}")` 清理
- **CLI 场景严禁调用 `main_cli.main()`**（规避 `7-4-DF1` 的 `load_dotenv` 环境污染），统一经 `create_cli_app(resolve)` + `CliRunner`，并在 `finally` 显式 `asyncio.set_event_loop(_shared_loop())`
- **Edge Cases 必须包含异常路径** — 覆盖：规范结构非法 / 纯净度违规 / 破坏性变更（463 之外的契约失败均为 201 类）；SAP 不支持版本（`EXCEPTION_463`）；HTTP 真实端点 400（`EXCEPTION_201`）、401（`EXCEPTION_205`）、429（`EXCEPTION_501`）、500 探针（`EXCEPTION_999`），响应体验证 `error.code` + `error.message` + `error.context` + `request_id` + `X-Error-Code`

#### 链路接线断言清单（Task 0 必选交付）

> Epic 4 回顾行动项 7.1-1 + Story 7-4/7-5 审查强化要求：每行唯一编号 `W-01`~`W-14`，`tests/unit/architecture/test_arch_api_contract.py` 对本表首列编号与第 5 列承载文件/符号做**逐行显式双向对账**（按 AST 验证真实 `ClassDef` / `FunctionDef` 定义存在；配置类锚点按 YAML / Makefile 解析验证，杜绝注释子串误命中；**严禁行号锚**）。

| 编号 | 接线组件 / 路径 | 接线位置（符号锚） | 验证内容 | 承载测试文件与 AST 定义标识 |
|---|---|---|---|---|
| `W-01` | R1 规范加载端口注册 | `src/composition_root.py::bootstrap` → `openapi_spec_loader` | `PortRegistry` 注册可达、8 维元数据一致、`build_openapi_spec_loader(resolver)` 落位且 `spy_resolver` 验证构造期零调 `resolve` | `tests/contracts/test_port_contract_api_contract.py::def test_spec_loader_port_registered` |
| `W-02` | R1 规范校验端口注册 | `src/composition_root.py::bootstrap` → `openapi_spec_validator` | 注册可达、8 维元数据一致、`build_openapi_spec_validator(resolver)` 落位 | `tests/contracts/test_port_contract_api_contract.py::def test_spec_validator_port_registered` |
| `W-03` | R2 契约服务端口注册 | `src/composition_root.py::bootstrap` → `api_contract_service` | `resolve("api_contract_service")` 可达且运行态内省持有 `openapi_spec_loader` 与 `openapi_spec_validator` | `tests/contracts/test_port_contract_api_contract.py::class TestApiContractServiceWiring` |
| `W-04` | CLI `contract` 命令组挂载 | `src/interfaces/cli/main.py::create_cli_app` → `build_app`（`as build_contract_app`） | `sisys contract check/compat/diff` 挂载可达，`--dry-run` 零 resolve、模块级零重导入 | `tests/unit/interfaces/cli/test_contract_commands.py::class TestContractCliStartupLightweight` |
| `W-05` | 运行时 OpenAPI 生成器接线 | `src/entrypoints/api_app.py::create_app` → `build_openapi_schema` | `create_app().openapi()` 产出 `title` / `version` / 单一 `Bearer` / 零 422 / 含 `DomainErrorResponse` | `tests/unit/interfaces/api/test_openapi_schema.py::class TestRuntimeOpenApiSchema` |
| `W-06` | 静态规范单一真源 | `docs/api/openapi.yaml` | 结构校验通过、L1–L8 零问题、操作/路径计数等于冻结常量 | `tests/contracts/test_api_contract_openapi_conformance.py::class TestStaticSpecPurity` |
| `W-07` | 嵌入微服务规范拆分 | `docs/api/openapi-embedding.yaml` ↔ `src/infrastructure/external_services/embedding/embedding_api_server.py` | 两路径契约保留且不再混入主规范；真实 `TestClient` 响应符合 schema | `tests/contracts/test_api_contract_embedding.py::class TestEmbeddingContract` |
| `W-08` | 网关 500 兜底一致性 | `src/interfaces/api/middleware/api_gateway.py::ApiGatewayMiddleware._reject` | 非领域异常兜底体含 `error.context = {}` 与 `request_id`，响应头含 `X-Error-Code` 与 `X-Request-ID` | `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py::TestGatewayRejectionRendering` |
| `W-09` | `X-Request-ID` 清洗接线 | `src/interfaces/api/request_id.py::sanitize_request_id` + `ExceptionContextMiddleware.dispatch` + `ExceptionHandlers._extract_request_id` | 三处共用同一清洗函数；非法入参时响应头与响应体 `request_id` 一致 | `tests/unit/interfaces/api/test_request_id.py::class TestRequestIdSanitization` |
| `W-10` | SAP 协议版本校验接线 | `src/interfaces/sap/bus.py::deserialize` → `check_protocol_version` | 15 字段遗留报文归一 1.0；不支持版本抛 463 | `tests/contracts/test_sap_contract_message.py::class TestProtocolVersion` |
| `W-11` | 领域事件包级注册完整性 | `src/domain/events/__init__.py`（4 模块导入导出） | 包级导入后注册表恰 53；规范化往返幂等 | `tests/contracts/test_event_contract_registry.py::def test_package_import_registers_all_events` |
| `W-12` | ORM 共享元数据导出 | `src/infrastructure/storage/postgresql/models/__init__.py::BrandTemplateModel` | `BrandTemplateModel` 挂共享 `Base.metadata`；表/列/索引三层与迁移对账 | `tests/contracts/test_database_contract_alembic.py::class TestOrmMigrationParity` |
| `W-13` | Alembic 022 迁移接线 | `deploy/postgresql/alembic/versions/022_memory_tables.py` | 全链往返；单 head；三表列/索引/外键与 ORM 镜像 | `tests/contracts/test_database_contract_alembic.py::class TestAlembicChainRoundtrip` |
| `W-14` | SDD 工具链钩子与 Makefile 路径真实性 | `.pre-commit-config.yaml`（三 push 钩子）/ `Makefile`（`validate-openapi` / `validate-contracts` / `test-contracts` / `test-bdd`） | 钩子 `entry` 与目标引用路径真实存在；`validate_schemas.py` 对破坏性样本退出码非零 | `tests/unit/architecture/test_arch_api_contract.py::class TestToolchainHooksReachable` |

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕（含值对象、25 类变更归级表、L1–L8、端口与方法契约、异常契约、API/CLI 契约、链路接线断言清单）
- [ ] `docs/architecture/architecture.md`、`docs/architecture/interface-design.md`、`docs/architecture/sisys-uni-exception-design.md` 同步完成
- [ ] Gherkin 验收测试与全部契约测试骨架已编写，运行确认失败（🔴 红阶段验证）
- [ ] **SDD 工具链实证探针**完成并落档（Task 0.4）：① `schemathesis.experimental.OPEN_API_3_1.enable()` 后 `from_path("docs/api/openapi.yaml", validate_schema=True)` 与 `from_asgi("/openapi.json", app=create_app(), validate_schema=True)` 均加载成功（立项实测 59 / 72 操作）；② `from_pytest_fixture("<fixture>")` + `@schema.parametrize()` 延迟加载在 pytest 收集期零 `create_app()` 副作用（`--collect-only` 子进程实证）；③ `schema.exclude(path=[...])`、`schema.parametrize(data_generation_methods=[...])`、`case.headers` 逐例注入、`case.call_and_validate(checks=..., excluded_checks=...)` 可用；④ multipart/form-data 三端点的请求体生成可用性（不可用则进排除集并注明实测结论）
- [ ] 前置留项核对（`deferred-work.md` 关联条目）与本 Story 新增 OD 条目已落档

---

### TDD 循环约束（适用于每个 Task）

> **每个 Task 必须依次执行以下步骤，禁止跳过或颠倒顺序：**

| 阶段 | 动作 | 完成标志 |
|------|------|----------|
| **🔴 红** | 根据 SDD 规范编写失败测试 | `pytest` 运行失败，且失败原因符合预期 |
| **🟢 绿** | 编写最小实现让测试通过 | `pytest` 全部通过 |
| **🟡 变异** | 对新行为契约的断言做突变注入-还原实证（Epic 4 回顾行动项 7.1-2） | 改坏生产代码 / 规范 / 迁移 → 测试红 → 还原 → 绿（证明断言活着） |
| **🔄 重构** | 优化代码（保持测试通过） | `ruff check` + `mypy` + `pytest` 全部通过 |

**禁止行为：**
- ❌ 先写代码后写测试（违反 TDD 测试先行原则）
- ❌ 将测试编写集中到最后一个 Task（违反 TDD 小步快跑原则）
- ❌ 跳过红阶段验证（未确认测试失败就直接写实现）
- ❌ 跳过变异实证（新断言未经突变验证即视为不可信——Epic 4 教训：8/13 Story 存在恒真断言）

**变异实证纪律（Story 7-5 教训）：** 规范类变异一律作用于**内存副本**或磁盘备份 + `try/finally` 自愈还原的临时副本（`docs/api/openapi.yaml`、基线文件与已合入迁移脚本在变异后必须逐字节还原，并以 `git diff --stat` 零输出为准）；变异体须保持语法合法（让断言而非解析器来抓）。

---

### 测试分类与归属

> **明确区分 TDD 单元测试、契约测试、集成测试、SDD 架构验证测试与验收测试，避免混淆。**

| 测试类型 | 归属 | 验证内容 | 测试文件 | 对应 Task |
|---|---|---|---|---|
| **TDD 验收测试** | Gherkin 场景 | AC-1~AC-9 端到端契约验收 + 收尾清单核对 | `tests/acceptance/test_acceptance_api_contract.feature` | Task 0 / Task 14 |
| **TDD 验收测试** | BDD 步骤实现 | `@scenario` 显式绑定 + 真实 PG/Redis/HTTP/CLI 验收 | `tests/acceptance/test_acceptance_api_contract.py` | Task 0 / Task 14 |
| **TDD 契约测试** | 端口契约 / Registry / Resolver / ContractGate | 3 个新增端口 8 维元数据、工厂参数名 `resolver`、源码与运行态接线（分 Task 0/2/3 三段演进） | `tests/contracts/test_port_contract_api_contract.py` | Task 0 / Task 2 / Task 3 |
| **TDD 契约测试** | API 契约 / 静态规范纯净度 | 结构校验、L1–L8、计数冻结、待实现白名单、安全方案统一 | `tests/contracts/test_api_contract_openapi_conformance.py` | Task 0 / Task 4 |
| **TDD 契约测试** | API 契约 / 运行时零漂移 | yaml ↔ `create_app().openapi()` 全维度递归对账 + 对账器正负样本自检 + 行为一致性（400/401/429） | `tests/contracts/test_api_contract_openapi_runtime_drift.py` | Task 0 / Task 5 |
| **TDD 契约测试** | API 契约 / Schemathesis 运行态 | 匿名层全量操作、认证层（排除集外）正负数据生成、五类真实错误体校验、检出力自检 | `tests/contracts/test_api_contract_openapi_runtime.py`, `tests/contracts/test_api_contract_openapi_runtime_auth.py` | Task 0 / Task 6 |
| **TDD 契约测试** | 向后兼容性 | 基线存在与哈希锁定、零破坏性变更、白名单为空、弃用周期 | `tests/contracts/test_api_contract_compatibility.py` | Task 0 / Task 7 |
| **TDD 契约测试** | SAP 消息契约 | 16 字段、遗留 15 字段兼容、463 拒绝面、wire 往返、兼容窗口数据驱动守卫 | `tests/contracts/test_sap_contract_message.py` | Task 0 / Task 8 |
| **TDD 契约测试** | 领域事件契约 | 53 事件注册、规范化往返、类型化还原、56 键通道双登记 | `tests/contracts/test_event_contract_registry.py` | Task 0 / Task 9 |
| **TDD 契约测试** | 数据库契约 | Alembic 全链往返、ORM ↔ 迁移三层对账、单 head、脚本语法 | `tests/contracts/test_database_contract_alembic.py` | Task 0 / Task 10 |
| **TDD 单元测试** | 领域层值对象与兼容性引擎 | 25 类归级、易混淆对照、有界性、`$ref` 记忆化、报告截断 | `tests/unit/domain/value_objects/test_api_contract.py`, `tests/unit/domain/services/test_openapi_compatibility.py` | Task 1 |
| **TDD 单元测试** | 领域层规范纯净度 linter | L1–L8 正负样本、`pending_operations` | `tests/unit/domain/services/test_openapi_spec_linter.py` | Task 1 |
| **TDD 单元测试** | 领域层 R1 端口 Protocol | `@runtime_checkable`、方法集、异步签名 | `tests/unit/domain/ports/test_openapi_spec_ports.py` | Task 1 |
| **TDD 领域异常测试** | `sap_exceptions.py` 463 | 构造/属性/`to_dict()`/`context` 截断；编码唯一性与子域范围回归 | `tests/unit/domain/exceptions/test_sap_exceptions.py`（修改）及 `tests/unit/domain/exceptions/`（回归） | Task 1 |
| **TDD 单元测试** | 基础设施层加载器与校验适配器 | 扩展名分派、体量/编码/类型守卫、基线降序、校验错误归一与上限 | `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py` | Task 2 |
| **TDD 单元测试** | 应用层契约服务 | `check_spec` / `check_compatibility` / `diff` 编排、零基线、`window` 守卫 | `tests/unit/application/services/test_api_contract_service.py` | Task 3 |
| **TDD 单元测试** | 接口层运行时 OpenAPI 生成器 | 元信息、单一 `Bearer`、零 422、网关错误响应策略、`DomainErrorResponse` 模型、碰撞消歧 | `tests/unit/interfaces/api/test_openapi_schema.py` | Task 5 |
| **TDD 领域异常测试** | 网关 500 兜底一致性 / `X-Request-ID` 清洗 | 改写存量反断言；清洗函数与三处接线 | `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`（修改）, `tests/unit/interfaces/api/test_request_id.py`, `tests/unit/interfaces/api/test_exception_handlers.py`（修改） | Task 1 / Task 6 |
| **TDD 单元测试** | 接口层 SAP 协议版本 | 常量、`check_protocol_version`、`deserialize` 集成、字段绊线 16 | `tests/unit/interfaces/sap/test_protocol_version.py`, `tests/unit/interfaces/sap/test_message.py`（修改）, `tests/unit/interfaces/sap/test_bus.py`（修改） | Task 8 |
| **TDD 单元测试** | 接口层 CLI 命令 | `execute_command` 契约、退出码、四格式、双子进程 `sys.modules` 守卫 | `tests/unit/interfaces/cli/test_contract_commands.py` | Task 11 |
| **SDD 架构验证** | 六边形架构、零事件与接线对账 | 分层白盒、domain 零依赖、判环、验证器自检、`W-01`~`W-14` 双向对账、工具链钩子路径真实性 | `tests/unit/architecture/test_arch_api_contract.py` | Task 13 |
| **集成测试** | 真实 PG + Redis + ASGI | Alembic 全链往返（临时库）、认证层全量运行、契约套件耗时预算、50 并发、5 轮稳定性 | `tests/integration/test_integration_api_contract.py` | Task 12 |

---

### 测试要求与质量门禁

#### 覆盖率要求

根据 epics_v1.0.md CI/CD 质量门禁和 prd.md NFR 测试覆盖计划：

- [ ] **整体覆盖率 ≥80%**（`poetry run pytest tests/unit -rs --cov=src && poetry run coverage report --fail-under=80`）- **P0 阻断门禁**
- [ ] **分层硬门禁**（`poetry run python scripts/check_coverage_gates.py`）- **P1 阻断门禁**
  - 领域层（`src/domain`）：≥90%（本 Story 新增领域文件目标 ≥95%）
  - 应用层（`src/application`）：≥85%
  - 基础设施层（`src/infrastructure`）：≥75%
- [ ] **接口层逐文件覆盖率 ≥85%**（`coverage report --include="src/interfaces/api/openapi_schema.py,src/interfaces/api/request_id.py,src/interfaces/cli/commands/contract_commands.py,src/interfaces/cli/controllers/contract_controller.py,src/interfaces/sap/types.py"`，逐文件自检承载；`scripts/check_coverage_gates.py` 的 `src/interfaces` 独立档位按 Task 14.5「先测后定」）
- [ ] **集成测试覆盖率 ≥70%**（`pytest --cov=tests/integration`）
- [ ] **关键路径覆盖率 100%**（全部分支覆盖：25 类变更归级、L1–L8、`sanitize_request_id` 合法/非法边界、`check_protocol_version` 格式/支持集合、`_deserialize_value` 的 `Union`/`list`/`dict` 分支、加载器四类守卫、运行时生成器 411/413/429/401/403 策略分支）

> ⚠️ **骨架 Story 覆盖率豁免：** 本 Story 非骨架 Story，不适用豁免。
> **注意**：`pyproject.toml` 已配置 `source = ["src"]`，局部覆盖率核对务必用 `coverage report --include=...`，禁止使用 `--cov=src.<layer> --cov-fail-under`。

#### 代码质量门禁
- [ ] **Ruff 检查通过**（`poetry run ruff check --no-cache src/ tests/`）
- [ ] **Ruff Format 检查通过**（`poetry run ruff format --check src/ tests/`）
- [ ] **MyPy 类型检查通过（含 `tests/`）**（`poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes`）
- [ ] **Import Linter 架构门禁通过**（`poetry run lint-imports`，5 契约）
- [ ] **无 P0/P1 级别问题**（代码审查）
- [ ] **预提交 Hooks 通过**（`pre-commit run --all-files`）
- [ ] **三条异常红线自查零输出**（无 `raise ValueError` / 手动 `raise HTTPException` / 继承内置 `Exception`；零 `# noqa` / `# type: ignore` / `# pylint: disable`）
- [ ] **安全扫描通过**（Bandit 与 `detect-secrets`——测试假凭据加 `# pragma: allowlist secret`，禁止修改 `.secrets.baseline` 绕过）
- [ ] **类型存根纪律**：`openapi-spec-validator 0.7.2` 与 `referencing 0.36.2` 自带 `py.typed`（实测 `mypy -c` 零错误），**无需新增存根**；`jsonschema 4.26.0` 无 `py.typed`，R3 适配器**不直接依赖** `jsonschema`（结构校验经 `openapi-spec-validator` 完成）——若实施中确需调用 `stubs/jsonschema/__init__.pyi` 未覆盖的 API（如 `Draft202012Validator.check_schema` / `validate`、`jsonschema.exceptions` 子模块），必须按 PEP 561 在 `stubs/jsonschema/` 扩展存根，**禁止** `ignore_missing_imports`

#### 测试隔离约束

> ⚠️ **核心原则：测试必须自包含（Self-contained），不污染共享状态，不依赖执行顺序。**

| 约束类型 | 规则 | 违反后果 |
|---------|------|---------|
| **临时库隔离** | Alembic 全链往返在 `CREATE DATABASE sisys_contract_mig_<uuid8>` 独立临时库执行，子进程经 `POSTGRES_DATABASE` 环境变量覆写目标库；`finally` 中先 `dispose()` 再 `DROP DATABASE … WITH (FORCE)`（沿用 `test_integration_accessibility.py` 021 往返先例） | 误降级共享库 `sqlalchemy.url`、残留临时库 |
| **Schema 自创建** | 契约/集成场景依赖 CI compose 服务；本地不可达时动态 `pytest.skip` | 环境不一致 |
| **资源唯一性** | HTTP 场景配独立 `_fresh_peer()`（`198.18.x.y`，`uuid4().int` 生成防多进程碰撞）与随机 `user_id`；临时库名含 `uuid` 前缀 | 限流桶碰撞 / 库名冲突 |
| **并行隔离** | 集成测试加 `pytest.mark.xdist_group("api-contract-integration")`，验收测试加 `pytest.mark.xdist_group("api-contract-acceptance")`，Schemathesis 两模块各自 `xdist_group`；耗时/性能阈值乘 `SISYS_TEST_PARALLELISM` | 跨 worker 干扰或性能门禁抖动 |
| **进程级状态隔离** | `schemathesis.experimental.OPEN_API_3_1.enable()` 仅在 Schemathesis 测试模块顶层调用；**不注册进程级全局 auth provider**（逐例 `case.headers` 注入）；Hypothesis profile 以 `settings.register_profile` + 独立命名并在模块内 `load_profile`，不修改全局默认 profile | 同 worker 其他测试被串扰 |
| **环境变量隔离** | `JWT_SECRET_KEY`、`GATEWAY_RATE_LIMIT_*` 等仅经 `MonkeyPatch`（类/模块级夹具手工 `pytest.MonkeyPatch()` + `try/yield/finally: mp.undo()`）注入 | 泄漏到同 worker 后续用例 |
| **CLI 入口隔离** | CLI 单测与验收只调 `create_cli_app(resolve)` + `CliRunner`，**禁止直调 `main_cli.main()`**（`7-4-DF1`） | `load_dotenv` 污染进程环境 |
| **清理粒度** | teardown 逆序执行清理登记（清理登记先于断言），单步失败收集不阻断后续清理 | 连接泄漏或状态残留 |
| **asyncio 上下文** | `asyncio.Lock` 声明为类变量；不建 `scope=module` 的 `event_loop` fixture | 与 `asyncio_mode="auto"` 冲突 |
| **BDD async 配合** | BDD 步骤函数禁用 `@pytest.mark.asyncio`，统一用文件级 `_shared_loop().run_until_complete()` | context 数据丢失 |
| **验收/集成禁 mock** | 验收与集成测试禁用 `unittest.mock`（故障注入用手写薄包装：抛 `RuntimeError` 的网关服务替身等） | 掩盖真实接线缺陷 |
| **变异自愈还原** | 规范/基线/迁移的磁盘变异须先备份、`finally` 自愈还原并以 `git diff --stat` 零输出验证 | 变异体残留污染仓库 |

**验证要求：**
- [ ] 并行测试 `poetry run pytest tests/unit/ tests/contracts/ -n auto` 通过
- [ ] 新增集成与验收测试连续 5 次运行无随机失败
- [ ] `poetry run ruff check --no-cache src/ tests/` 通过
- [ ] `poetry run mypy --no-incremental src/ tests/` 通过

---

## 📊 AC → Task → Subtask 追溯矩阵

> **目的：** 确保每个 AC 与全部 90 个 Subtask（`0.1`–`0.9`, `1.1`–`1.8`, `2.1`–`2.6`, `3.1`–`3.4`, `4.1`–`4.7`, `5.1`–`5.6`, `6.1`–`6.7`, `7.1`–`7.5`, `8.1`–`8.5`, `9.1`–`9.5`, `10.1`–`10.6`, `11.1`–`11.8`, `12.1`–`12.5`, `13.1`–`13.4`, `14.1`–`14.5`）100% 双向闭合，零遗漏、零孤立任务。

| AC | 验收标准描述 | 关联 Task | 负责 Subtask | 测试文件 |
|---|---|---|---|---|
| AC-1 | 静态 OpenAPI 3.1 规范治理与纯净度门禁 | Task 0 / Task 1 / Task 4 / Task 14 | Subtask 0.1, 0.3, 0.7, 1.5–1.6, 4.1–4.7, 14.1–14.3 | `tests/contracts/test_api_contract_openapi_conformance.py`, `tests/unit/domain/services/test_openapi_spec_linter.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-2 | 运行时 Schema 真实化与双向零漂移门禁 | Task 0 / Task 4 / Task 5 / Task 14 | Subtask 0.4, 0.7, 4.4–4.5, 5.1–5.6, 14.1–14.3 | `tests/contracts/test_api_contract_openapi_runtime_drift.py`, `tests/unit/interfaces/api/test_openapi_schema.py`, `tests/unit/interfaces/api/test_app.py`（修改）, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-3 | Schemathesis 运行态契约测试（三层、确定性、可检出、<5 分钟） | Task 0 / Task 4 / Task 6 / Task 12 / Task 14 | Subtask 0.4, 0.7, 4.5, 6.3–6.7, 12.2–12.4, 14.1–14.3 | `tests/contracts/test_api_contract_openapi_runtime.py`, `tests/contracts/test_api_contract_openapi_runtime_auth.py`, `tests/integration/test_integration_api_contract.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-4 | 向后兼容性：基线冻结 + 领域兼容性引擎 + 1–2 版本窗口门禁 | Task 0 / Task 1 / Task 3 / Task 7 / Task 14 | Subtask 0.1–0.2, 0.7, 1.1–1.4, 3.1–3.3, 7.1–7.5, 14.1–14.3 | `tests/unit/domain/services/test_openapi_compatibility.py`, `tests/unit/domain/value_objects/test_api_contract.py`, `tests/contracts/test_api_contract_compatibility.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-5 | SAP 消息契约与协议版本兼容 | Task 0 / Task 1 / Task 8 / Task 14 | Subtask 0.1–0.2, 0.6, 0.9, 1.7–1.8, 8.1–8.5, 14.1–14.3 | `tests/contracts/test_sap_contract_message.py`, `tests/unit/interfaces/sap/test_protocol_version.py`, `tests/unit/domain/exceptions/test_sap_exceptions.py`（修改）, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-6 | 领域事件契约（53 事件全量） | Task 0 / Task 9 / Task 14 | Subtask 0.1, 0.6–0.7, 9.1–9.5, 14.1–14.3 | `tests/contracts/test_event_contract_registry.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-7 | 数据库契约（Alembic 全链往返 + ORM 对账） | Task 0 / Task 10 / Task 12 / Task 14 | Subtask 0.1, 0.6–0.7, 10.1–10.6, 12.1, 14.1–14.3 | `tests/contracts/test_database_contract_alembic.py`, `tests/integration/test_integration_api_contract.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-8 | 四层端口治理能力、CLI、工具链修复与统一错误体一致性 | Task 0 / Task 2 / Task 3 / Task 6 / Task 11 / Task 13 / Task 14 | Subtask 0.5, 0.7–0.9, 2.1–2.6, 3.4, 6.1–6.2, 11.1–11.8, 13.1–13.4, 14.5 | `tests/contracts/test_port_contract_api_contract.py`, `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py`, `tests/unit/interfaces/cli/test_contract_commands.py`, `tests/unit/interfaces/api/test_request_id.py`, `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`（修改）, `tests/unit/architecture/test_arch_api_contract.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-9 | 交付物与完成清单双向对账及收尾验收 | Task 0 / Task 12 / Task 14 | Subtask 0.7–0.8, 12.5, 14.1–14.5 | `tests/acceptance/test_acceptance_api_contract.feature`, `tests/acceptance/test_acceptance_api_contract.py` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个 Task 必须独立完成 🔴红 → 🟢绿 → 🟡变异 → 🔄重构 循环，禁止将测试推迟到单独 Task。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** AC-1 ~ AC-9

> **目的：** 在编写任何生产实现代码之前，冻结契约真源（值对象、25 类变更归级表、L1–L8、端口与异常契约、网关错误响应挂载策略、CLI 契约）、编写全部契约/验收红阶段测试骨架、完成 SDD 工具链实证探针，并同步架构文档与留项台账。

- [ ] Subtask 0.1: 冻结范围与真源常量——零新增领域事件（56 通道键不变）、53 事件清单、唯一新异常码 `EXCEPTION_463`、`API_VERSION = "0.1.0"`、`DEFAULT_BASELINE_WINDOW = 2`、待实现白名单（`/security/*` 10 操作 + `POST /api/v1/search/layered`）、认证层排除集初版（逐项附原因）
- [ ] Subtask 0.2: 冻结数据模型（值对象字段表、`SpecValidationResult` / `SpecCheckReport` / `BatchCompatibilityReport` 形态）、核心方法契约表、25 类变更归级表、L1–L8 规则表、网关全局错误响应挂载策略表、Alembic 022 规格（三表 DDL 单一真源为 `models/memory.py`）
- [ ] Subtask 0.3: 编写 AC-1 门禁契约测试 `tests/contracts/test_api_contract_openapi_conformance.py`（`openapi-spec-validator` 的 `validate` + `OpenAPIV31SpecValidator`；对未建领域 linter 以 `importlib.import_module()` 字符串延迟加载，**零静态 `from src.<未建模块>`**；含 L1–L8 正负样本自检、路径/操作/`operationId` 冻结计数、待实现白名单守卫、安全方案统一断言），运行确认红阶段失败
- [ ] Subtask 0.4: 编写 AC-2/AC-3 骨架并执行 **SDD 工具链实证探针**——① `tests/contracts/test_api_contract_openapi_runtime_drift.py`（共享对账器落位 `tests/contracts/_openapi_reconcile.py`，正负样本 ≥ 12 类）；② `tests/contracts/test_api_contract_openapi_runtime.py` 与 `test_api_contract_openapi_runtime_auth.py`（`from_pytest_fixture` 延迟加载骨架）；③ 探针四项（见 Task 0 完成标志）以 `poetry run python -c` 实测并把输出摘要落档到本 Story「调试记录」；运行确认红阶段失败
- [ ] Subtask 0.5: 编写端口契约测试骨架 `tests/contracts/test_port_contract_api_contract.py`（`importlib` 延迟加载 3 个待建端口接口；先写 8 维元数据表驱动、工厂参数名 `resolver` 与模块落位、`def test_spec_loader_port_registered`[`W-01`]、`def test_spec_validator_port_registered`[`W-02`]；`TestApiContractServiceWiring`[`W-03`] 在 Task 3.1 红补、3.4 转绿——彻底消除跨 Task 实施死锁），运行确认红阶段失败
- [ ] Subtask 0.6: 编写其余契约测试骨架（均以延迟加载访问未建符号，收集期零错误）——`tests/contracts/test_api_contract_compatibility.py`、`test_sap_contract_message.py`、`test_event_contract_registry.py`、`test_database_contract_alembic.py`，运行确认红阶段失败
- [ ] Subtask 0.7: 编写 Gherkin 验收测试 `tests/acceptance/test_acceptance_api_contract.feature` 与步骤文件 `tests/acceptance/test_acceptance_api_contract.py`（**文件顶层零新增 `src.*` 未建模块导入**，未建符号经 `importlib.import_module()` 或 `pytest.fail` 红态占位；覆盖 AC-1~AC-9 规划的 **33 条场景** + `test_feature_scenarios_all_bound`；文件级标 `pytest.mark.xdist_group("api-contract-acceptance")`），运行确认红阶段失败
- [ ] Subtask 0.8: 复核前置留项处置（`7-2-DF7` / `7-2-DF15②` / `7-2-DF28` / `7-3-OD-5` / `7-3-DF30` / `7-4-OD-25` / `7-4-DF4` / `7-5-OD-6` / `7-5-DF1` / `7-5-DF2`）与偏离声明 `OD-1`~`OD-12`，在 `_bmad-output/implementation-artifacts/deferred-work.md` 的 `7-5` 节为上述留项追加「归宿触发：Story 7-6 立项承接」注记，并新增 `Deferred from: 7-6-api-contract-testing-openapi` 节登记带外部归宿的 OD 条目
- [ ] Subtask 0.9: 同步架构文档（**三份文档全文 CRLF 行尾，编辑后须保持并以 `git diff --stat` 确认无全文件行尾改写**）——`docs/architecture/interface-design.md`（**§4.3** 补 `4.3.10 API 契约工具（sisys contract，Story 7-6）`、**§7.4** 补 `protocol_version` 字段与兼容窗口、**§14.3** 契约测试表补「向后兼容性 / 事件契约 / 数据库契约」实现口径、**§8.2** 勘正 `/security/*` 为待实现声明态）；`docs/architecture/architecture.md`（项目结构树补 `src/infrastructure/contracts/`、`src/interfaces/api/openapi_schema.py`、`request_id.py`、`contract_commands.py` / `contract_controller.py`）；`docs/architecture/sisys-uni-exception-design.md`（§3.3.2 编码分配表与 §3.7 映射表登记 `EXCEPTION_463`）

**完成标准/Definition of Done:**
- [ ] 全部规范项冻结完毕（值对象 / 25 类归级 / L1–L8 / 端口与异常契约 / 错误响应挂载策略 / CLI 契约 / 接线清单 `W-01`~`W-14`）
- [ ] 三份架构文档同步完成且 `openapi-spec-validator docs/api/openapi.yaml` 仍通过（Task 0 不修改规范本体）
- [ ] 全部契约测试、端口契约测试与 Gherkin 验收测试运行失败（🔴 红阶段确认），且 `pytest --collect-only` 零收集错误
- [ ] SDD 工具链实证探针四项结论落档

---

### Task 1: 领域层值对象、兼容性判定引擎、规范纯净度 linter、SAP 协议异常与 R1 基础端口 — 含完整 TDD 循环

**关联 AC:** AC-1, AC-4, AC-5

> ⚠️ **硬约束：** `src/domain/` 严格零第三方依赖（仅 Python 标准库与 `src.domain.*`），全中文 Google 风格 docstring，禁用 `raise ValueError`。**防呆提醒**：`tests/unit/architecture/test_hexagonal_architecture_constraints.py::test_domain_uses_only_stdlib` 对 `src/domain/` 全量动态探测 `site-packages`；`test_sqlalchemy_architecture.py` 对 `src/domain/**/*.py` 全文（含注释与 docstring）扫描 `sqlalchemy` 字串。

#### TDD 循环 A：值对象与 `OpenApiCompatibilityService`

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_api_contract.py`（枚举成员数 25/13/10/2、`ApiChange` / `CompatibilityReport` 冻结不可变、`is_compatible` / `breaking_count` / `allowed_removal_count` 派生、`parse_api_version` 合法与非法样本抛 `EXCEPTION_201`）与 `tests/unit/domain/services/test_openapi_compatibility.py`（**25 类变更逐类正样本**：以最小基线规范为夹具，对内存副本逐类注入并断言 `kind` 与 `severity`；**≥ 8 组易混淆对照**；`$ref` 自引用（`DomainErrorDetail.cause`）不溢出；深度 > 64 有界；报告 > 1000 条截断且 `truncated=True`；同文档 diff 零变更；`openapi` 非 3.1.0 或 `info.version` 非法抛 201） |
| 🟢 绿 | 实现 `src/domain/value_objects/api_contract.py` 与 `src/domain/services/openapi_compatibility.py`（显式栈迭代遍历；`$ref` 以 `(id(document), ref)` 记忆化并设展开上限） |
| 🟡 变异 | ① 把「响应新增必填字段」误归为 `BREAKING`、把「请求可空→必填」误归为 `NON_BREAKING` → 确认红；② 移除深度上限或把记忆化键改为仅 `ref` 串（跨文档串扰）→ 确认红；③ 把 `OPERATION_REMOVED` 的弃用降级判定反转为恒降级 → 确认红；④ 立即还原确认绿 |
| 🔄 重构 | 收敛归级判定为表驱动、补齐类型注解与中文 docstring，运行 `ruff` + `mypy` |

- [ ] Subtask 1.1: 🔴 红 — 编写值对象与兼容性引擎单测并运行确认失败
- [ ] Subtask 1.2: 🟢 绿 — 实现值对象与 `OpenApiCompatibilityService`
- [ ] Subtask 1.3: 🟡 变异 — 对归级、有界性与记忆化执行突变注入-还原验证
- [ ] Subtask 1.4: 🔄 重构 — 优化代码并通过 `ruff` + `mypy`

#### TDD 循环 B：`OpenApiSpecLinter`（L1–L8）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/services/test_openapi_spec_linter.py`（L1–L8 每条规则至少 1 正样本 + 1 负样本；`pending_operations` 输出 `METHOD path` 升序；`x-response-templates` 顶层键不产生误报；问题文案带规则前缀且去重升序） |
| 🟢 绿 | 实现 `src/domain/services/openapi_spec_linter.py`（迭代式遍历，深度上限与节点总数上限） |
| 🟡 变异 | 关闭 L1 判定 / 放行 `ErrorResponse` 引用 / 漏判路径参数反向一致性 → 逐项确认红 → 还原绿 |
| 🔄 重构 | 规则表驱动、统一问题文案，运行 `ruff` + `mypy` |

- [ ] Subtask 1.5: 🔴 红 — 编写 linter 单测并运行确认失败
- [ ] Subtask 1.6: 🟢 绿 + 🟡 变异 — 实现 linter 并执行规则突变实证

#### TDD 循环 C：`SAPProtocolVersionError` 与 R1 基础端口契约

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写/扩写 `tests/unit/domain/exceptions/test_sap_exceptions.py`（463 构造参数、`code`、`context.protocol_version` 超长截断 64 字符、`context.supported` 保真、`to_dict()`、HTTP 400；**mypy 防坑**：负向非法类型入参经 `cast(Any, ...)` 传参，零 `# type: ignore`）与 `tests/unit/domain/ports/test_openapi_spec_ports.py`（两个 Protocol 的 `@runtime_checkable`、方法集、`iscoroutinefunction` 校验）；同步在 `tests/unit/interfaces/api/test_exception_handlers.py::TestExceptionHttpMap.expected_types` 增补一项（延迟 import——类未落地时红=运行期 ImportError，收集期零错误） |
| 🟢 绿 | 实现 `SAPProtocolVersionError`（`sap_exceptions.py`）、`_code_ranges.py` 登记、`src/domain/exceptions/__init__.py` 导出、`exception_handlers.py::EXCEPTION_HTTP_MAP` 注册 400；实现 `src/domain/ports/openapi_spec_loader.py` 与 `src/domain/ports/openapi_spec_validator.py` |
| 🟡 变异 | 把 463 改到 `gateway` 段 / 删除 `_CLASS_TO_SUBDOMAIN` 登记 / 把 HTTP 映射改为 500 → `test_error_code_uniqueness.py` / `test_code_ranges.py` / `test_exception_handlers.py` 逐项红 → 还原绿 |
| 🔄 重构 | 统一 `__all__`，运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 1.7: 🔴 红 — 编写 463 异常测试与 R1 端口契约单测并运行确认失败
- [ ] Subtask 1.8: 🟢 绿 + 🟡 变异 + 🔄 重构 — 实现异常与两个 R1 端口，完成编码/映射突变实证并验证 `src/domain` 零外部依赖与新增领域文件覆盖率 ≥95%

**完成标准/Definition of Done:**
- [ ] 值对象、兼容性引擎、linter、`SAPProtocolVersionError` 与两个 R1 端口全部实现
- [ ] 领域层零外部依赖通过 `lint-imports` 与 `test_hexagonal_architecture_constraints.py`
- [ ] 新增领域文件行覆盖率 ≥95%，关键分支 100%

---

### Task 2: 基础设施层规范加载器、OpenAPI 3.1 校验适配器、装配工厂与组合根注册 — 含完整 TDD 循环

**关联 AC:** AC-8

> ⚠️ **技术实证约束：**
> - **依赖组迁移**：`openapi-spec-validator` 自 `[tool.poetry.group.dev.dependencies]`（`pyproject.toml:141`）迁入 `[tool.poetry.dependencies]` 主依赖组（版本约束 `^0.7.2` 不变），对齐 Story 6-5b 的 `reportlab` 先例（`pyproject.toml:78`——`src` 面首次消费即迁主依赖组）；迁移后执行 `poetry lock --no-update`，`git diff poetry.lock` 仅允许 `openapi-spec-validator` 及其传递依赖的 `groups` 字段变化。`schemathesis`、`jsonschema` 维持 dev 组（仅测试期消费）。
> - **R3 适配器零重库顶层导入**：`yaml`、`openapi_spec_validator` 在适配器方法体内延迟导入；`ImportError` 包装为 `ConfigurationError(101)`（`context={"component": "openapi_spec_validator"}`）。
> - **组合根纪律**：三工厂 `build_openapi_spec_loader(resolver)` / `build_openapi_spec_validator(resolver)` / `build_api_contract_service(resolver)` 统一落位 `src/infrastructure/config/api_contract.py`（函数对象引用注册，天然幂等——不重蹈 `lambda` 工厂二次 `bootstrap()` 抛 `ConflictError` 的历史陷阱），`src/composition_root.py` 零私有工厂函数。

#### TDD 循环 A：YAML/JSON 规范加载器与校验适配器

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py`（`tmp_path` 真实文件：`.yaml` / `.yml` / `.json` / 无扩展名四类分派；目录 → 202、无读权限（`chmod 000`，非 root 前提下）→ 204、体量超限 → 201、非 UTF-8 → 201、根节点为列表 → 201；`load_baselines` 按 `info.version` 语义化降序、空目录返回空元组、版本不可解析 → 201；校验器：3.1.0 合法文档通过、`openapi: "3.0.3"` → 201、结构非法 → 201 且 `issues` ≤ 50 条且不含整份文档文本） |
| 🟢 绿 | 实现 `src/infrastructure/contracts/__init__.py`、`yaml_spec_loader.py`（`YamlOpenApiSpecLoader`，`yaml.safe_load` **禁 `unsafe_load`**；有界读 `MAX_SPEC_FILE_BYTES + 1` 判超限；`os.open` + `fstat` 验常规文件后 `os.fdopen`，消除 FIFO 阻塞与 TOCTOU——沿用 7-5 `audit-html` 先例）、`openapi_spec_validator_adapter.py`（`OpenApiSpecValidatorAdapter`，`validate(document, cls=OpenAPIV31SpecValidator)` + `OpenAPIValidationError` 归一） |
| 🟡 变异 | 把 `safe_load` 改为逐字符读取（去掉体量守卫）/ 把 `OpenAPIV31SpecValidator` 换成自动探测并放行 3.0 / 把 issues 上限改为无限 → 逐项红 → 还原绿 |
| 🔄 重构 | 统一异常包装与 docstring，运行 `ruff` + `mypy` |

- [ ] Subtask 2.1: 🔴 红 — 编写加载器与校验适配器单测并运行确认失败
- [ ] Subtask 2.2: 🟢 绿 — 实现 R3 加载器与校验适配器
- [ ] Subtask 2.3: 🟡 变异 — 对体量/编码/类型守卫与版本强制执行突变实证

#### TDD 循环 B：装配工厂、依赖组迁移与组合根注册

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_port_contract_api_contract.py` 的 `W-01` / `W-02` 段为红（端口未注册）；补写 `tests/unit/infrastructure/config/test_api_contract_wiring.py`（三工厂参数名 `resolver`、落位模块、`spec.impl` 为函数对象且可重复 `bootstrap()` 幂等） |
| 🟢 绿 | 实现 `src/infrastructure/config/api_contract.py` 三工厂（`ApiContractService` 工厂在 Task 3 补齐实现，本 Task 先注册两个 R1 端口）；`src/composition_root.py::bootstrap` 注册 `openapi_spec_loader` 与 `openapi_spec_validator`（`version="v1.0.0"`、`compatibility=()`、`Lifetime.SINGLETON`、`owner="interfaces-contract"`、`tags` 按端口清单）；执行 `pyproject.toml` 依赖组迁移与 `poetry lock --no-update` |
| 🟡 变异 | 把工厂参数改名 `r`（违反 `resolver` 契约）→ `resolve` 抛 `TypeError` → 红；改 `lifetime` 为 `SCOPED` / 改 `owner` → 端口契约测试红 → 还原绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` + `lint-imports`，`W-01` / `W-02` 转绿 |

- [ ] Subtask 2.4: 🔴 红 — 确认端口契约 `W-01`/`W-02` 红并补写装配工厂单测
- [ ] Subtask 2.5: 🟢 绿 — 实现装配工厂、组合根注册与依赖组迁移
- [ ] Subtask 2.6: 🟡 变异 + 🔄 重构 — 工厂契约突变实证，端口契约测试 `W-01`/`W-02` 转绿

**完成标准/Definition of Done:**
- [ ] 加载器、校验适配器与工厂全部实现，两个 R1 端口可经 `resolve()` 解析
- [ ] `poetry run pytest tests/unit/infrastructure/contracts/ tests/contracts/test_port_contract_api_contract.py -v` 全绿
- [ ] `git diff poetry.lock` 仅含预期 `groups` 变化

---

### Task 3: 应用层 R2 端口、`ApiContractService` 编排与组合根注册 — 含完整 TDD 循环

**关联 AC:** AC-4, AC-8

#### TDD 循环 A：R2 应用端口与服务编排

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/application/services/test_api_contract_service.py`（以手写 Fake 加载器/校验器替代端口——**单元测试允许测试替身，但须 `spec=Protocol` 约束或手写薄实现**：`check_spec` 聚合结构/纯净度问题；`check_compatibility` 取前 `window` 个基线、零基线 → `is_compatible=False`、`window` 0/3 → 201、多基线逐对聚合 `breaking_count` 取和；`diff` 透传领域引擎）；在端口契约测试红补 `TestApiContractServiceWiring`[`W-03`] |
| 🟢 绿 | 实现 `src/application/ports/api_contract.py`（`ApiContractServicePort` + 冻结 DTO `SpecCheckReport` / `BaselineCompatibilitySummary` / `BatchCompatibilityReport` + 常量再导出）与 `src/application/services/api_contract_service.py`；补齐 `build_api_contract_service(resolver)` 与组合根注册 |
| 🟡 变异 | 把零基线分支改为 `is_compatible=True` / `window` 守卫上界改为 3 / 聚合时只取第一个基线 → 逐项红 → 还原绿 |
| 🔄 重构 | 统一 DTO 命名与 docstring，`W-03` 转绿，运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 3.1: 🔴 红 — 编写应用服务单测并红补端口契约 `W-03`
- [ ] Subtask 3.2: 🟢 绿 — 实现 R2 端口、应用服务、工厂与组合根注册
- [ ] Subtask 3.3: 🟡 变异 — 对报告聚合、零基线与窗口守卫执行突变实证
- [ ] Subtask 3.4: 🔄 重构 — 优化代码，端口契约测试 `W-03` 转绿

**完成标准/Definition of Done:**
- [ ] `resolve("api_contract_service")` 可达，运行态内省持有两个 R1 端口
- [ ] 应用层新增文件覆盖率 ≥90%，`src/application` 零 `infrastructure` 依赖

---

### Task 4: 静态 OpenAPI 3.1 规范全量治理（`docs/api/openapi.yaml` 单一权威真源）— 含完整 TDD 循环

**关联 AC:** AC-1, AC-2, AC-3

> ⚠️ **治理纪律：**
> - **只对齐文档与既有实现，不改任何端点的业务行为**。21 个 schema 漂移以运行时 Pydantic 模型为事实修正 yaml；若实测发现**运行时本身**与 `epics`/设计意图相悖的实现缺陷，不在本 Task 顺手改实现——记录到故事「调试记录」并按「范围边界表」处置。
> - **路径键不带 `/api/v1` 前缀**；**不新增顶层 `tags:` 块**（仅 operation 写 `tags`）；**严格禁 `nullable: true`**（可空一律 `type: [T, "null"]` 或 `anyOf` 含 `{type: null}`，与运行时 Pydantic 2.13.4 生成的 `anyOf` 形态等价）。
> - 大体量编辑建议以一次性脚本机械插入错误响应块（脚本可不入库；入库则置 `scripts/tools/` 并配单测），**最终以加载后的字典结构为唯一判据**。

#### TDD 循环 A：纯净度修复、规范拆分与死契约清理

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 运行 `tests/contracts/test_api_contract_openapi_conformance.py`，把失败清单（L1–L8 逐条、计数差异）落档为「治理前基线」 |
| 🟢 绿 | ① 42 行 `nullable: true` 全部改写为 3.1 可空形态；② `/api/v1/search/{layered,summary,evaluate}` 三条路径键去前缀；③ `DELETE /roles/{role_id}/permissions` 修正为 `/roles/{role_id}/permissions/{permission}`；④ `/security/integrity/verify` 对审计域 `IntegrityVerifyRequest`/`IntegrityVerifyResponse` 的误引修正为等保域 `SecurityIntegrityVerify{Request,Response}`（消除 2 个孤立 schema）；⑤ 拆出 `docs/api/openapi-embedding.yaml`（`GET /health`、`POST /v1/embeddings` 及 3 个 schema）并从主规范删除；⑥ 删除死契约 `POST /documents/{document_id}/versions/snapshot`；⑦ `/security/*` 10 操作与 `POST /api/v1/search/layered` 标 `x-implemented: false`；⑧ 安全方案统一为单一 `Bearer`，操作级引用同步 |
| 🟡 变异 | 在内存副本逐一注入：`nullable: true`、双前缀路径、`ErrorResponse` 引用、缺 `operationId`、白名单外的 `x-implemented: false` 操作 → 门禁逐项红 → 还原绿 |
| 🔄 重构 | 收敛 `info.description`（补「兼容策略与弃用周期」段、移除已失效表述），运行 `poetry run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml` |

- [ ] Subtask 4.1: 🔴 红 — 确认 AC-1 门禁红并落档治理前基线
- [ ] Subtask 4.2: 🟢 绿 — 纯净度修复（`nullable`、双前缀、路径模板、误引 schema）
- [ ] Subtask 4.3: 🟢 绿 — 拆分嵌入微服务规范、删除死契约、标注待实现白名单

#### TDD 循环 B：补齐 28 个零契约操作、schema 漂移对齐、`operationId` 全量与错误响应治理

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 AC-1 门禁仍红（操作计数、`operationId`、L5、L8） |
| 🟢 绿 | ① 依运行时 `create_app().openapi()` 为事实补齐 28 个操作（请求/响应 schema 以运行时 Pydantic 模型字段、`required`、可空形态为准；3 个 multipart 上传端点声明 `multipart/form-data`；`GET /system/metrics` 声明 `text/plain` 字符串响应）；② 21 个共有 schema 漂移逐一对齐；③ 全量 `operationId` 小驼峰唯一（动词 + 资源，如 `listRoles` / `getRole` / `revokeRolePermission`）；④ **错误响应治理**：71 处 `ErrorResponse` 引用全部替换为内联 `DomainErrorResponse`；退役 `ErrorResponse` schema；按「网关全局错误响应挂载策略」逐操作挂载 400/401/403/411/413/429（`x-response-templates` 锚点 + 别名）；⑤ `tags` 与运行时路由 `tags` 逐操作对齐（`/roles` 族独立为 `roles`，运行时装饰器同步显式 `tags=["roles"]`） |
| 🟡 变异 | 删除任一新增操作 / 把任一 `operationId` 改为重复或蛇形 / 把任一 4xx 响应体引用改回 `ErrorResponse` / 去掉某操作的 429 → 门禁逐项红 → 还原绿 |
| 🔄 重构 | 同步既有 API 契约测试（清单见「全仓回归面清单」），`poetry run pytest tests/contracts/ -k "api_contract" -v` 全绿 |

- [ ] Subtask 4.4: 🟢 绿 — 补齐 28 个零契约操作并对齐 21 个 schema 漂移与全量 `operationId`
- [ ] Subtask 4.5: 🟢 绿 — 错误响应治理（`ErrorResponse` 退役 + 逐操作挂载）与安全方案 / `tags` 对齐
- [ ] Subtask 4.6: 🟡 变异 — 逐类注入纯净度与结构违规样本，确认门禁判别力
- [ ] Subtask 4.7: 🔄 重构 — 同步既有契约测试，冻结治理后计数常量（立项推算：71 路径 / 83 操作，以实测为准）

**完成标准/Definition of Done:**
- [ ] `tests/contracts/test_api_contract_openapi_conformance.py` 全绿
- [ ] 全部既有 `test_api_contract_*.py` 零回归
- [ ] `openapi-spec-validator` 对两份规范退出码 0

---

### Task 5: 运行时 Schema 真实化与「运行时 ↔ 静态」零漂移门禁 — 含完整 TDD 循环

**关联 AC:** AC-2

> ⚠️ **技术实证约束：**
> - FastAPI `0.111.1` 的 `create_app()` 当前裸构造（`api_app.py:63`），默认 `title="FastAPI"`、自动生成 `422 HTTPValidationError` 与 `OAuth2PasswordBearer` 方案。运行时生成器经 `fastapi.openapi.utils.get_openapi(...)` 取基础文档后**集中后处理**，并挂接为 `app.openapi = functools.partial(build_openapi_schema, app)` 形态的缓存函数（保持 FastAPI 的 `setup()` 对 `/openapi.json` 的惰性调用契约；`GATEWAY_DOCS_ENABLED=false` 时文档路由仍不注册——既有开关语义不变）。
> - 路由装饰器须显式 `operation_id=`（FastAPI 缺省用函数名生成），操作专属错误码经 `responses=` 声明（如 `404: {"model": DomainErrorResponse, "description": "..."}`）；`auth.py` 中 12 处 `ErrorResponse` 引用全部迁移。
> - 类名碰撞（`audit.py` 与 `strategic_archive.py` 均定义 `ArchiveRequest` / `ArchiveResponse`）在生成器后处理中按路由模块命名空间重命名为 `AuditArchiveRequest` / `AuditArchiveResponse` / `StrategicArchiveRequest` / `StrategicArchiveResponse`，静态规范同名对齐。
> - **`interfaces` 层禁令**：`openapi_schema.py` 零 `composition_root` / `infrastructure` / `entrypoints` 导入（含 `TYPE_CHECKING`）。

#### TDD 循环 A：集中式 OpenAPI 生成器与共享错误模型

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_openapi_schema.py`（以最小真实 `FastAPI` + 含受保护/透传/带请求体/无请求体四类路由的探针应用：`title` / `version` / `openapi` / `servers`；安全方案键集合 == `{"Bearer"}`；零 `422` / `HTTPValidationError` / `ValidationError`；受保护操作含 401；全部操作含 400/411/413/429；admin 路由含 403；错误响应 schema 引用 `DomainErrorResponse`；碰撞类名重命名；`DomainErrorResponse` 实例序列化通过 yaml `DomainErrorResponse` 的 JSON Schema 校验） |
| 🟢 绿 | 实现 `src/interfaces/api/openapi_schema.py`（`API_TITLE` / `API_VERSION` / `build_openapi_schema(app)` / 网关错误响应策略表 / 后处理函数）与 `src/interfaces/api/shared_models.py` 的 `DomainErrorDetail` / `DomainErrorCause` / `DomainErrorResponse`；`src/entrypoints/api_app.py::create_app` 挂接 |
| 🟡 变异 | 恢复自动 422 / 漏注入 429 / 把 `Bearer` 换回 `OAuth2PasswordBearer` / 把 `API_VERSION` 改为其他版本串 → 单测红 → 还原绿 |
| 🔄 重构 | 策略表驱动，运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 5.1: 🔴 红 — 确认零漂移门禁红清单并编写生成器单测
- [ ] Subtask 5.2: 🟢 绿 — 实现集中式 OpenAPI 生成器与共享错误模型并在 `create_app` 挂接

#### TDD 循环 B：全路由 `operation_id` / `responses=` 与零漂移转绿

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_api_contract_openapi_runtime_drift.py` 仍红（`operationId`、错误响应、碰撞 schema） |
| 🟢 绿 | 72 个路由装饰器显式 `operation_id`（与静态逐操作相等）；操作专属 `responses=` 迁移为 `DomainErrorResponse`；`/roles` 族路由显式 `tags=["roles"]`；`tests/unit/interfaces/api/test_app.py` 认证矩阵与挂载契约同步（零新增端点则零增删，仅复核） |
| 🟡 变异 | 改坏一个 `operation_id` / 删除一个路由的 `responses` 404 / 把某响应模型字段改为可选 → 零漂移门禁逐项红 → 还原绿 |
| 🔄 重构 | 共享对账器 `_openapi_reconcile.py` 收敛，门禁全绿；实测落档「非法请求体 → 400 + `EXCEPTION_201`」「未认证 → 401 + `WWW-Authenticate`」 |

- [ ] Subtask 5.3: 🟢 绿 — 全路由 `operation_id` 与 `responses=` 迁移、类名碰撞消歧、`tags` 对齐
- [ ] Subtask 5.4: 🟢 绿 — `test_app.py` 认证矩阵与 `test_arch_api_gateway.py` 零回归同步
- [ ] Subtask 5.5: 🟡 变异 — 运行时声明突变实证（`operationId` / 字段 / 错误码）
- [ ] Subtask 5.6: 🔄 重构 — 零漂移门禁转绿并落档行为一致性实测

**完成标准/Definition of Done:**
- [ ] `tests/contracts/test_api_contract_openapi_runtime_drift.py` 全绿（双向零漂移）
- [ ] `tests/unit/interfaces/api/test_openapi_schema.py` 全绿，`src/interfaces/api/openapi_schema.py` 覆盖率 ≥90%
- [ ] `create_app()` 多次调用幂等、`lint-imports` 5/5

---

### Task 6: 统一错误体一致性修复与 Schemathesis 运行态契约测试 — 含完整 TDD 循环

**关联 AC:** AC-3, AC-8

> ⚠️ **SDD 工具链实证约束（Task 0.4 探针结论为准）：**
> - `schemathesis 3.39.16` 默认拒绝加载 OAS 3.1（`SchemaError: The provided schema uses Open API 3.1.0, which is currently not fully supported.`）——两个 Schemathesis 测试模块顶层调用 `schemathesis.experimental.OPEN_API_3_1.enable()`（等价环境变量 `SCHEMATHESIS_EXPERIMENTAL_OPENAPI_3_1=true`）。
> - **导入期零副作用**：模块顶层不得调用 `create_app()`；以 `schemathesis.from_pytest_fixture("<fixture 名>")` + `@schema.parametrize()` 延迟加载，fixture（模块/会话级）内构造 `schemathesis.from_path(<静态规范路径>, base_url="http://testserver/api/v1", validate_schema=True)`，并对加载后的字典**先剔除待实现白名单操作**（`schema.exclude(path=_PENDING_PATHS)`）。
> - **契约源为静态规范**（契约优先）：受保护操作的请求路径 = `base_url + yaml_path`。
> - **认证注入**：认证层在测试函数体内 `case.headers["Authorization"] = f"Bearer {token}"` 后再 `case.call_and_validate(...)`（**不注册** `@schemathesis.auth()` 进程级提供者——`GLOBAL_AUTH_STORAGE` 会波及同 worker 的匿名层测试）。管理员令牌经真实 `JWTService(load_auth_config())` 签发。
> - **确定性**：`hypothesis.settings.register_profile("sisys_contract", max_examples=int(os.getenv("SISYS_CONTRACT_MAX_EXAMPLES", "25")), deadline=None, derandomize=True, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much])` 并在模块内 `load_profile`。
> - **限流**：夹具经 `GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE` / `_BURST`、`GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE` / `_BURST`、`GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE` / `_BURST`（`src/infrastructure/config/gateway.py` 实测键名）把三层令牌桶放宽至 ≥ 测试总请求数；**独立一条用例**以默认小桶配置的独立 app 实例验证 429 契约。
> - 若实测 multipart 生成异常，启用官方 `fast_api` fixup（Python API 入口以 `poetry run python -c "import schemathesis.fixups; help(schemathesis.fixups.load)"` 实测为准）；确不支持则 3 个上传端点进认证层排除集并注明实测结论。

#### TDD 循环 A：网关 500 兜底体与 `X-Request-ID` 清洗一致性（清偿 `7-5-DF1` / `7-5-DF2` / `7-3-DF30`）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 改写 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py::test_non_domain_exception_renders_500_shape` 存量反断言（500 体增 `"context": {}`；响应头含 `X-Error-Code: EXCEPTION_999` 与 `X-Request-ID`）并新建承载类 `TestGatewayRejectionRendering`[`W-08`]；编写 `tests/unit/interfaces/api/test_request_id.py`（合法值原样返回；空白 / 非 ASCII / 控制字符 / 长度 129 → `None`；`ExceptionContextMiddleware` 对非法值回退生成 UUID 且响应头 == `request.state.request_id`；`exception_handlers.py` 两入口经 AST 守卫复用同一函数、零私有重复实现） |
| 🟢 绿 | 新建 `src/interfaces/api/request_id.py::sanitize_request_id`（`re.fullmatch(r"[\x21-\x7e]{1,128}", raw)`；`exception_handlers.py::_sanitize_request_id` / `_extract_request_id` 迁移为复用）；`exception_context.py` 清洗并回退生成 UUID；`api_gateway.py::_reject` 500 兜底体补 `"context": {}` 与 `X-Request-ID` 头（`request_id` 与外层中间件同源） |
| 🟡 变异 | 去掉中间件清洗 / 把正则放宽为 `.*` / 删除网关 500 体的 `context` 或 `X-Request-ID` → 逐项红 → 还原绿 |
| 🔄 重构 | 同步 `docs/api/openapi.yaml` 的 `components.headers.XRequestId` 描述为「清洗后回显」语义（OD-10），运行 `ruff` + `mypy` |

- [ ] Subtask 6.1: 🔴 红 — 改写网关 500 兜底存量反断言并编写 `X-Request-ID` 清洗测试
- [ ] Subtask 6.2: 🟢 绿 + 🟡 变异 + 🔄 重构 — 实现共享清洗函数、中间件清洗与网关 500 兜底补全

#### TDD 循环 B：Schemathesis 匿名层（全部已实现操作）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | `tests/contracts/test_api_contract_openapi_runtime.py`：按需探活 Redis / PG（不可达动态 skip）→ 构造真实 `create_app()`（JWT 密钥注入 + 定向端口隔离）→ `from_pytest_fixture` 延迟加载 → `@schema.parametrize()` + `case.call_and_validate()`；附「操作覆盖数 == 72 − 0」与「白名单操作已剔除」守卫 |
| 🟢 绿 | 首轮运行暴露的契约不符逐项处置：**文档与实现不一致且实现合理 → 修静态规范**（回 Task 4 同步既有契约测试）；**实现缺陷 → 记录并按「范围边界表」判定是否本 Story 修复**。直至匿名层全绿 |
| 🟡 变异 | 在内存副本规范中：把 `GET /system/health` 的 200 响应字段类型改错 → `response_schema_conformance` 红；给某操作增声明一个永不返回的状态码并移除 401 → `status_code_conformance` 红；临时让探针路由返回未声明 503 → `not_a_server_error` 红；还原绿 |
| 🔄 重构 | 固化探活/隔离夹具为模块内 `Shared Fixtures`，落档耗时实测 |

- [ ] Subtask 6.3: 🔴 红 — 编写 Schemathesis 匿名层测试并运行确认失败
- [ ] Subtask 6.4: 🟢 绿 — 匿名层转绿（逐项处置契约不符）

#### TDD 循环 C：Schemathesis 认证层与行为一致性层

| 阶段 | 动作 |
|---|---|
| 🔴 红 | `tests/contracts/test_api_contract_openapi_runtime_auth.py`：管理员令牌逐例注入；`data_generation_methods=[DataGenerationMethod.positive, DataGenerationMethod.negative]`；冻结排除集 `_STATEFUL_EXCLUDED_OPERATIONS`（每项附原因）并断言「排除集 ⊆ 规范操作集」；行为一致性：对真实端点构造 400 / 401 / 429 / 413 / 500（探针 app，`raise_app_exceptions=False`）五类响应体逐一过 `DomainErrorResponse` 校验 |
| 🟢 绿 | 逐项处置至全绿；落档「认证层覆盖数 = 72 − 排除集基数」 |
| 🟡 变异 | 把排除集中某 LLM 依赖操作移回 → 运行期 5xx / 超时暴露 → 红（还原）；去掉 `case.headers` 令牌注入 → 受保护操作全部 401，「认证层成功率守卫」（断言非排除操作中至少半数出现过 2xx——证明令牌生效而非全程 401/403）红 → 还原绿 |
| 🔄 重构 | 确定性与耗时复核（连续 5 次一致、全量套件 < 5 分钟），运行 `ruff` + `mypy` |

- [ ] Subtask 6.5: 🔴 红 → 🟢 绿 — 编写认证层与行为一致性测试并转绿
- [ ] Subtask 6.6: 🟡 变异 — 检出力实证（规范篡改 / 未声明状态码 / 未声明 5xx / 排除集守卫）
- [ ] Subtask 6.7: 🔄 重构 — 固化确定性配置与耗时预算实测

**完成标准/Definition of Done:**
- [ ] 匿名层与认证层全绿；行为一致性五类响应体全部通过 `DomainErrorResponse` 校验
- [ ] 网关 500 兜底与 `X-Request-ID` 一致性单测全绿，`W-08` / `W-09` 承载到位
- [ ] 全量 Schemathesis 套件墙钟耗时 < 5 分钟（乘 `SISYS_TEST_PARALLELISM`），连续 5 次结果一致

---

### Task 7: 向后兼容性基线冻结与兼容门禁 — 含完整 TDD 循环

**关联 AC:** AC-4

#### TDD 循环 A：基线冻结与兼容门禁

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写/确认 `tests/contracts/test_api_contract_compatibility.py`：基线文件 `docs/api/baselines/openapi-v0.1.0.yaml` 存在；SHA-256 等于锁定常量 `_BASELINE_SHA256`；`current` 相对窗口内全部基线 `is_compatible is True`；`APPROVED_BREAKING_CHANGES == ()`；对账器/引擎判别力自检 |
| 🟢 绿 | 冻结首版基线：以 Task 4 完成后的 `docs/api/openapi.yaml` 逐字节复制为 `docs/api/baselines/openapi-v0.1.0.yaml`（`info.version == "0.1.0"`），计算 SHA-256 写入测试常量；在 `info.description` 增补「兼容策略与弃用周期」段（破坏性变更须升 API 次/主版本号并在基线目录冻结上一版本；移除操作前须至少一个基线版本标 `deprecated: true`）——**注意**：description 变更须在冻结基线**之前**完成，使基线与当前规范逐字节一致 |
| 🟡 变异 | 对内存副本逐类注入 13 种 `BREAKING` 变更 → 门禁逐项红；注入 `DEPRECATED_OPERATION_REMOVED`（基线标弃用后移除）→ 不计破坏性；篡改磁盘基线 1 字节（备份 + `finally` 自愈还原）→ 哈希红 → 还原绿 |
| 🔄 重构 | `sisys contract compat` 服务层联调（退出码 0 / 注入破坏性临时副本退出码 1），运行 `ruff` + `mypy` |

- [ ] Subtask 7.1: 🔴 红 — 确认兼容门禁红（基线缺失）
- [ ] Subtask 7.2: 🟢 绿 — 冻结首版基线并锁定哈希
- [ ] Subtask 7.3: 🟡 变异 — 破坏性变更逐类检出、弃用放行与基线不可变实证
- [ ] Subtask 7.4: 🔄 重构 — 兼容策略与弃用周期文档化（`info.description`）
- [ ] Subtask 7.5: 🟢 绿 — `compat` 门禁语义在真实基线目录上联调通过

**完成标准/Definition of Done:**
- [ ] 基线冻结、哈希锁定、当前规范零破坏性变更
- [ ] `tests/contracts/test_api_contract_compatibility.py` 全绿

---

### Task 8: SAP 消息契约与协议版本兼容 — 含完整 TDD 循环

**关联 AC:** AC-5

> ⚠️ **绊线同步约束（改 `SAPMessage` 必须同步，否则存量测试假红）：** `tests/unit/interfaces/sap/test_message.py::TestFifteenFields`（字段总数 15 绊线与「5 个补充字段」命名断言）、`tests/unit/interfaces/sap/test_bus.py`（wire format 往返）、`tests/acceptance/test_acceptance_sap_protocol.feature` 与步骤实现（字段数文案）。**架构守卫**：`bus.py` 顶层保持纯标准库 + 本仓导入（`test_arch_sap_protocol.py::test_stdlib_only_baseline`）；`src/domain/events/` 与事件通道配置零 `sap` 字串。

#### TDD 循环 A：`protocol_version` 与兼容窗口

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/sap/test_protocol_version.py`（常量存在性；`check_protocol_version` 对 `"1.0"` 归一返回、对 `"2.0"` / `"0.9"` / `"1"` / `"v1.0"` / `"1.0.0"` / `""` 抛 `EXCEPTION_463` 且 `context` 保真；`SAP_SUPPORTED_PROTOCOL_VERSIONS[-1] == SAP_PROTOCOL_VERSION` 且相邻小版本差恒为 1；`deserialize` 集成：16 字段往返相等、遗留 15 字段报文归一 `"1.0"`、不支持版本抛 463；未知键宽容忽略）；同步把 `TestFifteenFields` 改写为 `TestSixteenFields`（字段总数 16、补充字段 6 个含 `protocol_version`、类型 `str`、默认 `"1.0"`） |
| 🟢 绿 | 实现 `src/interfaces/sap/types.py`（`SAP_PROTOCOL_VERSION`、`SAP_SUPPORTED_PROTOCOL_VERSIONS`、`check_protocol_version`——纯标准库）、`message.py`（新增 `protocol_version` 字段与 docstring）、`bus.py::deserialize`（模型校验后调用版本校验）、`src/interfaces/sap/__init__.py` 导出新符号 |
| 🟡 变异 | 删除 `deserialize` 的版本校验调用 → 不支持版本用例红；把默认值改为 `"1.1"` 而受支持集合不变 → 兼容窗口守卫红；还原绿 |
| 🔄 重构 | 同步 `test_bus.py` / 验收 SAP 文案 / `test_arch_sap_protocol.py` 异常定义点参数化（四类），运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 8.1: 🔴 红 — 编写协议版本单测并改写字段绊线（15 → 16）
- [ ] Subtask 8.2: 🟢 绿 — 实现 `protocol_version`、兼容窗口常量与 `deserialize` 校验
- [ ] Subtask 8.3: 🟢 绿 — 存量绊线同步（`test_message.py` / `test_bus.py` / SAP 验收文案 / 架构守卫参数化）
- [ ] Subtask 8.4: 🟡 变异 — 版本校验与兼容窗口突变实证
- [ ] Subtask 8.5: 🔄 重构 — `tests/contracts/test_sap_contract_message.py` 全绿，`W-10` 承载到位

**完成标准/Definition of Done:**
- [ ] SAP 消息契约测试全绿（16 字段 / 遗留兼容 / 463 拒绝面 / wire 往返 / 兼容窗口）
- [ ] `tests/unit/interfaces/sap/`、`tests/integration/test_integration_sap_protocol.py`、`tests/acceptance/test_acceptance_sap_protocol.py` 零回归

---

### Task 9: 领域事件契约（53 事件全量注册、规范化往返与类型化还原）— 含完整 TDD 循环

**关联 AC:** AC-6

#### TDD 循环 A：包级注册完整性与类型化还原

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_event_contract_registry.py` 红：包级导入后 `len(DomainEvent._registry) == 47`（期望 53）；`HeartbeatTriggered.todo_items` 往返后由 `tuple` 退化为 `list`；`list[UUID]` / `dict[str, Enum]` 样本字段元素未类型化还原；逐事件规范化往返幂等（53 个样本实例的构造参数以 `_SAMPLE_FACTORIES` 表驱动，全部真实事件类） |
| 🟢 绿 | ① `src/domain/events/__init__.py` 补 `saga_events` / `sandbox_events` / `tool_chain_events` / `tool_schema_events` 四模块导入与 `__all__` 导出（并补 `BackupCompletedEvent` / `EncryptionKeyRotatedEvent` 的 `__all__`）；② `base.py::_deserialize_value` 分支重排：先判 `origin in (list, dict, tuple)` 再处理 `Union` / `Optional`，`tuple[T, ...]` 还原为 `tuple` |
| 🟡 变异 | 还原死分支（把 `Union` 判定前移）→ 类型化还原用例红；删除 `__init__.py` 中任一补导入 → 注册计数红；把 `tuple` 还原回 `list` → 红；还原绿 |
| 🔄 重构 | 同步既有事件测试中的注册计数类断言（全仓 grep `len(DomainEvent._registry)` / `_registry`），运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 9.1: 🔴 红 — 确认事件契约测试红并落档缺口清单（6 漏注册事件、类型化还原样本）
- [ ] Subtask 9.2: 🟢 绿 — 补齐包级注册并修复 `_deserialize_value` 死分支
- [ ] Subtask 9.3: 🟢 绿 — 既有事件测试与通道映射守卫同步（56 键不变）
- [ ] Subtask 9.4: 🟡 变异 — 注册与类型化还原突变实证
- [ ] Subtask 9.5: 🔄 重构 — 事件契约测试全绿，`W-11` 承载到位

**完成标准/Definition of Done:**
- [ ] 包级导入注册 53 事件；规范化往返幂等与类型化还原全绿；56 键通道双登记全量一致
- [ ] `tests/unit/domain/events/` 与既有事件契约测试零回归；`_FROZEN_EVENT_COUNT == 56` 守卫不变

---

### Task 10: 数据库契约（Alembic 全链往返、ORM ↔ 迁移对账与迁移 022）— 含完整 TDD 循环

**关联 AC:** AC-7

> ⚠️ **迁移纪律：** 已合入的 `001`–`021` **禁止修改**（`git diff --stat deploy/postgresql/alembic/versions/` 仅新增 `022_memory_tables.py`）；`022` 的 DDL 单一真源为 `src/infrastructure/storage/postgresql/models/memory.py`；`downgrade()` 精确逆序删除三表。**共享表断言纪律**：对账查询一律限定 `table_schema = 'public'` 并以临时库承载（零共享库写入）。

#### TDD 循环 A：ORM 元数据修复与迁移 022

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_database_contract_alembic.py::TestOrmMigrationParity` 红（静态层即可红：`"brand_templates" in pg_registry.metadata.tables` 为假；`OutboxModel` 索引名集合缺两项；三张 memory 表无迁移脚本引用） |
| 🟢 绿 | ① `models/__init__.py`：导入并导出 `BrandTemplateModel`、`__all__` 补 `MemoryGroupMemberModel`、删除 `AuditLogModel` / `AuditOutboxModel` 重复条目；② `models/outbox.py::__table_args__` 补 `Index("ix_event_outbox_status", "status")` 与 `Index("ix_event_outbox_created_at", "created_at")`；③ 新增 `deploy/postgresql/alembic/versions/022_memory_tables.py`（`revision = "022"`、`down_revision = "021"`） |
| 🟡 变异 | 从 `022` 删除 `ix_memory_group_members_group_user` 唯一索引 / 把 `memory_change_history.memory_id` 外键 `ondelete` 改为 `RESTRICT` / 删除 `OutboxModel` 的一个索引声明 → 对账逐项红 → 还原绿 |
| 🔄 重构 | 同步 `tests/integration/conftest.py::ensure_alembic_migration` 与相关夹具的 head 预期（如有硬编码 `021`），运行 `ruff` + `mypy` |

- [ ] Subtask 10.1: 🔴 红 — 确认 ORM ↔ 迁移对账红并落档差异清单
- [ ] Subtask 10.2: 🟢 绿 — 修复 ORM 共享元数据导出与 `OutboxModel` 索引声明
- [ ] Subtask 10.3: 🟢 绿 — 新增 Alembic 迁移 `022_memory_tables.py`

#### TDD 循环 B：全链往返、三层对账与迁移链健康守卫

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `TestAlembicChainRoundtrip`（临时库 `upgrade head → downgrade base → upgrade head`）与迁移链健康守卫（单 head / 单 base / `upgrade`+`downgrade` 齐备 / `ast.parse`）红；修复 `tests/unit/architecture/test_sqlalchemy_architecture.py::test_alembic_migration_syntax` 的路径缺陷（`Path(__file__).parents[3] / "alembic" / "versions"` 不存在导致恒通过 → 改为 `deploy/postgresql/alembic/versions` 并断言脚本数 ≥ 22） |
| 🟢 绿 | 三层对账转绿（表级含白名单 `{"saga_instance"}`、列级、索引/约束级）；既有 `021` 往返测试零回归 |
| 🟡 变异 | 在临时库中 `ALTER TABLE ... RENAME COLUMN` / `DROP INDEX` 后对账必红 → 还原（临时库随 `finally` 销毁）；把 `022` 的 `downgrade` 改为空实现 → 往返守卫红 → 还原 |
| 🔄 重构 | 固化临时库夹具（`uuid8` 库名、子进程 `POSTGRES_DATABASE` 覆写、`finally` `DROP DATABASE … WITH (FORCE)`），运行 `ruff` + `mypy` |

- [ ] Subtask 10.4: 🟢 绿 — 修复虚绿语法测试路径并落地迁移链健康守卫（单 head）
- [ ] Subtask 10.5: 🟡 变异 — 临时库列/索引篡改与 `downgrade` 空实现突变实证
- [ ] Subtask 10.6: 🔄 重构 — 全链往返与三层对账全绿，`W-12` / `W-13` 承载到位

**完成标准/Definition of Done:**
- [ ] Alembic 全链往返在独立临时库通过；三层对账零差异（白名单外）
- [ ] `001`–`021` 零改动；既有迁移相关测试零回归

---

### Task 11: 接口层 CLI `sisys contract` 命令组与 SDD 工具链修复 — 含完整 TDD 循环

**关联 AC:** AC-8

> ⚠️ **CLI 轻量启动硬约束（Story 7-4 教训 `+300ms` 回归）：** `create_cli_app()` 每次启动装配**全部**命令组（`src/interfaces/cli/main.py:39-85`，现八模块 → 九模块）。`commands/contract_commands.py` 与 `controllers/contract_controller.py` 模块顶层仅导入标准库、`_params`、`controllers/base.py` 与 `formatters`；类型注解经 `if TYPE_CHECKING:` 隔离；`yaml` / `openapi_spec_validator` / `pydantic` / `fastapi` / `schemathesis` / 应用层重模块全部延迟到 `real_runner` 函数体内经端口解析后使用（控制器只依赖 `ApiContractServicePort` 的返回 DTO，不直接导入领域模块）。**存量反例勿效仿**：`tool_controller.py` 顶层导入了领域值对象。
> **`main.py` 同步**：`_APP_HELP` 文案「八模块」→「九模块」（追加 `contract`），docstring 同步；在 `create_cli_app` 内 `from src.interfaces.cli.commands.contract_commands import build_app as build_contract_app` 并 `app.add_typer(..., name="contract")`。

#### TDD 循环 A：CLI 命令组与启动轻量守卫

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/cli/test_contract_commands.py`（三条命令 `execute_command` 契约：6 项共享选项全声明、`CommandContext.command == "contract <subcmd>"`、`--dry-run` 零 resolve、`--mock` 输出内置样例报告并标注 `mock=True`；`real_runner` 以手写 Fake 服务（返回冻结 DTO）验证四格式输出与退出码；`--window 0/3` → `ValidationError(201)` 且 `CliRunner` 断言 `exit_code == 1`；空路径 / 含 NUL 路径 → 201；双子进程 `sys.modules` 守卫） |
| 🟢 绿 | 实现 `src/interfaces/cli/controllers/contract_controller.py`（`PORT_NAME = "api_contract_service"`、`run_check` / `run_compat` / `run_diff`，签名统一 `-> int`）与 `src/interfaces/cli/commands/contract_commands.py`（`build_app(resolve)`，typer 两级形态 `service + action`）；`src/interfaces/cli/main.py` 挂载第九模块 |
| 🟡 变异 | 把门禁型退出码恒改 0 / 删掉 `--window` 守卫 / 在控制器顶层加 `import yaml` → 对应单测与 `sys.modules` 守卫逐项红 → 还原绿 |
| 🔄 重构 | 收敛报告到四种格式化器的字段映射（`table` / `pretty` 为扁平摘要，`json` / `accessible` 保留完整结构），运行 `ruff` + `mypy` |

- [ ] Subtask 11.1: 🔴 红 — 编写 CLI 命令单测与双子进程启动轻量守卫
- [ ] Subtask 11.2: 🟢 绿 — 实现 `sisys contract` 命令组、控制器与 `main.py` 九模块挂载
- [ ] Subtask 11.3: 🟡 变异 + 🔄 重构 — 退出码与轻量导入突变实证，优化格式化映射

#### TDD 循环 B：SDD 工具链真实性修复

| 阶段 | 功作 |
|---|---|
| 🔴 红 | 在 `tests/unit/architecture/test_arch_api_contract.py` 红补 `TestToolchainHooksReachable`[`W-14`]：解析 `.pre-commit-config.yaml` 断言 `validate-schemas` / `validate-openapi` / `pytest-bdd` 三个 push 钩子 `entry` 的可执行命令与目标路径真实存在；解析 `Makefile` 断言 `validate-openapi` / `validate-contracts` / `test-contracts` / `test-bdd` 目标引用路径真实存在；以 `tmp_path` 破坏性规范样本调用 `scripts/tools/validate_schemas.py::main` 断言退出码非零 |
| 🟢 绿 | ① `.pre-commit-config.yaml`：`validate-openapi` → `poetry run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml`；`validate-schemas` → `poetry run sisys contract check`（经 R2 端口的真实校验，取代虚绿脚本）；`pytest-bdd` → `poetry run pytest tests/acceptance --collect-only -q -p no:cacheprovider`（原 `tests/features/` 不存在；push 阶段只做收集与步骤绑定校验，全量 BDD 由 CI 承载）；② `Makefile`：`validate-openapi` 路径修正并统一经 `$(POETRY) run`；`validate-contracts` → `$(POETRY) run pytest tests/contracts/test_api_contract_*.py`（进程内 ASGI，不再依赖 `localhost:8000`）并保留注释说明 Schemathesis CLI 等价命令须带 `--experimental openapi-3.1 --fixups fast_api`；新增 `test-contracts` 目标；`test-bdd` 路径修正为 `tests/acceptance/`；③ `scripts/tools/validate_schemas.py` 重写为薄入口：委托 `ApiContractServicePort.check_spec` + 调用事件契约校验，删除「领域事件须含 Pydantic」的错误规则与失效的 `project_root` 计算 |
| 🟡 变异 | 把任一钩子路径改回 `openapi/openapi.yaml` → `TestToolchainHooksReachable` 红；还原绿 |
| 🔄 重构 | 实际执行验证：`poetry run python scripts/tools/validate_schemas.py` 退出码 0；`make validate-openapi` / `make test-contracts` / `make validate-contracts` 可达 |

- [ ] Subtask 11.4: 🔴 红 → 🟢 绿 — pre-commit 三 push 钩子路径与语义修复
- [ ] Subtask 11.5: 🟢 绿 — Makefile 目标修复与 `test-contracts` 新增
- [ ] Subtask 11.6: 🟢 绿 — `validate_schemas.py` 重写为经 R2 端口的真实校验
- [ ] Subtask 11.7: 🟢 绿（先测后定）— `scripts/check_coverage_gates.py`：先以 `coverage report --include="src/interfaces/*"` 实测；≥85% 则新增 `("src/interfaces", 85, "接口适配")` 档位并补脚本单测；<85% 则不增设，并以实测值在 `deferred-work.md` 续登记 `7-4-OD-25` / `7-5-OD-6`
- [ ] Subtask 11.8: 🟡 变异 + 🔄 重构 — 工具链钩子路径突变实证与三条 Makefile 目标实跑验证

**完成标准/Definition of Done:**
- [ ] `sisys contract check/compat/diff` 三命令全绿，CLI 框架启动 P95 < 500ms 零回归
- [ ] pre-commit 三 push 钩子与 Makefile 目标全部指向真实路径且可执行；`W-04` / `W-14` 承载到位
- [ ] `.gitea/workflows/*.yaml` 零改动（OD-12）

---

### Task 12: 真实服务集成测试与性能/并发验证 — 含完整验证循环

**关联 AC:** AC-3, AC-7, AC-9

> **性质说明：** 本 Task 在真实 PostgreSQL + Redis + 进程内 ASGI 应用上验证契约门禁的端到端有效性、耗时预算与并发契约一致性。**禁用 `unittest.mock`**；服务不可达时动态 `pytest.skip`；文件级 `pytest.mark.xdist_group("api-contract-integration")`。

- [ ] Subtask 12.1: 编写 `tests/integration/test_integration_api_contract.py::TestAlembicFullChainIntegration`——复用 Task 10 临时库夹具，在 CI compose 的真实 PostgreSQL 上执行全链往返并核对 `alembic_version` 表内容（`022` → 空 → `022`）
- [ ] Subtask 12.2: 编写 `TestAuthenticatedContractUnderRealServices`——真实 `create_app()` + 真实 JWT + 真实 PG/Redis：认证层全量非排除操作契约通过；**50 路并发**（`httpx.AsyncClient` + `asyncio.gather`，各用例独立 `_fresh_peer()`）访问认证态只读端点，100% 返回声明状态码且零 5xx
- [ ] Subtask 12.3: 编写 `TestContractSuiteBudget`——以 `SISYS_CONTRACT_MAX_EXAMPLES` 缺省值执行全量契约套件，墙钟耗时 < 300 秒 × `SISYS_TEST_PARALLELISM`
- [ ] Subtask 12.4: 稳定性验证——新增集成与验收测试连续 5 次运行无随机失败（结果落档到故事「完成清单」）
- [ ] Subtask 12.5: 覆盖率与性能报告落档——整体 ≥80%、domain ≥90%、application ≥85%、infrastructure ≥75%、接口层新增文件逐文件 ≥85%、CLI 启动 P95 实测值

**完成标准/Definition of Done:**
- [ ] 集成测试全绿且连续 5 次稳定
- [ ] 契约套件耗时预算与 50 并发断言通过并落档实测值

---

### Task 13: SDD 架构约束验证测试

**关联 AC:** AC-8

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。它验证前面 Task 创建的代码是否符合六边形架构、CLI 轻量启动与接线清单规则。

#### 架构验证测试实现

- [ ] Subtask 13.1: 创建 `tests/unit/architecture/test_arch_api_contract.py`（参照 `test_arch_accessibility.py` 范式：分层白盒 import 检验含函数体内延迟导入与相对导入、顶层 import DFS 判环、验证器自检）
- [ ] Subtask 13.2: 实现验证器 A（新增模块分层落位：`src/domain/` 新文件零第三方依赖；`src/infrastructure/contracts/` 不导入 `interfaces`；`src/interfaces/api/openapi_schema.py`、`request_id.py`、CLI 两模块零 `infrastructure` / `composition_root` / `entrypoints` 导入）与验证器 B（CLI 两模块顶层零重导入；`W-09` 的 `sanitize_request_id` 在 `src/` 内仅一处 `def`，AST 精确计数）
- [ ] Subtask 13.3: 实现 `W-01`~`W-14` 接线清单逐行显式双向对账（解析本 Story 表格首列编号与第 5 列承载文件/符号，按 AST / YAML / Makefile 解析验证定义存在；清单行 → 承载对集合一一映射；删行或删承载均红）
- [ ] Subtask 13.4: 运行完整测试套件并生成报告（`poetry run pytest tests/unit/architecture -v`）

**完成标准/Definition of Done:**
- [ ] 所有架构/约束测试通过
- [ ] 测试输出清晰的合规报告
- [ ] 任何违规都会导致测试失败
- [ ] 循环依赖检测使用 ruff/isort（不引入额外工具）

---

### Task 14: 开发结束验收测试与全量门禁收尾

**关联 AC:** AC-1 ~ AC-9

> **性质说明：** 本 Task 不是功能实现，而是对 Story 收尾阶段的交付物与完成清单进行最终验收，验证 `src` 以及 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 的完成清单是否已逐项确认。

#### 开发结束验收测试实现

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `tests/acceptance/test_acceptance_api_contract.feature` 中的收尾验收场景（AC-9） |
| 🟢 绿 | 编写 `tests/acceptance/test_acceptance_api_contract.py` 的 BDD 步骤实现（清单常量元组与 File List 五节逐项对齐） |
| 🔄 重构 | 收敛场景命名、统一断言表达、保持步骤函数可维护性 |

- [ ] Subtask 14.1: 场景 1 — 验证 `src` 完成清单的逐项确认（新增源码/迁移/配置、修改既有源码、修改既有文档三节双向对账）
- [ ] Subtask 14.2: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认（新增测试与修改既有测试两节双向对账）
- [ ] Subtask 14.3: 运行开发结束验收测试并确认通过（含 `test_feature_scenarios_all_bound()` 与子进程 `--collect-only` 非零收集校验）
- [ ] Subtask 14.4: 运行 `pytest`、`ruff check --no-cache`、`ruff format --check`、`mypy --no-incremental src/ tests/`、`lint-imports`、三条异常红线 grep、Bandit / `detect-secrets` 进行收尾校验
- [ ] Subtask 14.5: 覆盖率档位结论落档（Task 11.7「先测后定」结果写入故事与 `deferred-work.md`），Story 可进入 `review`

**完成标准/Definition of Done:**
- [ ] `src` 完成清单已逐项验证确认
- [ ] `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单已逐项验证确认
- [ ] 开发结束验收测试通过
- [ ] Story 可进入 `review`（经 `code-review` 收敛后转 `done`）

---

## 📝 Dev Notes 开发笔记

### 相关架构模式和约束 Architecture Patterns & Constraints

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md)（注：`_bmad-output/planning-artifacts/` 下无 `architecture.md`，架构文档以仓库内 `docs/architecture/` 为准）、[`interface-design.md`](../../../docs/architecture/interface-design.md)、[`sisys-test-system-design.md`](../../../docs/architecture/sisys-test-system-design.md)、[`sisys-port-management-design.md`](../../../docs/architecture/sisys-port-management-design.md)、[`sisys-uni-exception-design.md`](../../../docs/architecture/sisys-uni-exception-design.md)

- **架构模式:** 严格六边形架构（Ports & Adapters）+ 组合根统一装配 + 契约优先（Contract-First：静态规范为契约源，运行时须零漂移）+ 不可变值对象 + 纯领域规则引擎
- **设计约束:** 领域层零依赖、依赖方向矩阵、R1–R4 四层落位、`asyncio.Lock` 类变量、测试自包含与租户隔离
- **接口治理:** 统一端口注册、`PortSpec` 元数据（10 字段：`name` / `version` / `interface` / `impl` / `module` / `lifetime` / `owner` / `compatibility` / `tags` / `deprecated`——**无 `compat_policy` 字段**）、Registry/Resolver/ContractGate、Composition Root 装配、禁止跨模块直接依赖实现类
- **技术栈（`poetry.lock` 实测版本，本 Story 不升级任何依赖）:** Python 3.11+ / FastAPI 0.111.1 / Starlette 0.37.2 / Pydantic 2.13.4 / SQLAlchemy 2.0.51 / Alembic 1.18.5 / Typer 0.24.2 / pytest 8.4.2 / pytest-bdd 8.1.0 / httpx 0.27.2 / PyYAML 6.0.2 / Schemathesis 3.39.16 / Hypothesis 6.161.6 / openapi-spec-validator 0.7.2（依赖 openapi-schema-validator 0.6.3、jsonschema 4.26.0、referencing 0.36.2）/ mypy 1.20.2

### 关键架构决策

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md) - 接口版本管理与兼容性（`interface-design.md §14`）、契约测试（`interface-design.md §14.3`）、测试体系（`sisys-test-system-design.md §6.3`）

| # | 决策 | 方案与理由 | 评分 |
|---|---|---|---|
| **DC-1** | 契约源：静态规范 SSOT + 零漂移门禁（契约优先） | **选中**：沿用 7-2 起既定「手工维护 `docs/api/openapi.yaml` 为 SSOT + 运行时对账」治理，17 个既有 `test_api_contract_*.py` 零治理范式翻转；Schemathesis 以静态规范为契约源验证实现。备选 A「代码优先（运行时生成并提交快照）」需把 100 个 schema 的中文描述迁入代码并改写 17 个契约测试，爆炸半径过大；备选 B「双源各管一段」是当前漂移的根因 | ✅ 9/10 |
| **DC-2** | 契约测试分层（静态纯净度 → 运行时零漂移 → 运行态属性测试 → 跨版本兼容） | 四层由廉到贵、逐层收紧：静态层毫秒级零服务依赖；零漂移层仅需 `create_app()`；属性测试需真实服务；跨版本门禁只依赖基线文件。任一层红即阻断，定位成本最低 | ✅ 9/10 |
| **DC-3** | 向后兼容判定落位**领域层纯标准库引擎**（非 Schemathesis / 非 oasdiff） | `epics` 原文「向后兼容性 — Schemathesis」不成立（Schemathesis 不做跨版本 diff）；业界口径以 `oasdiff` 类规则集为准，但其为 Go 二进制/独立工具。纯领域引擎零外部依赖、R1 层可被 CLI / 契约测试 / 未来 CI 复用，并以 25 类归级表为单一真源 | ✅ 8/10 |
| **DC-4** | 契约治理能力按 R1/R2/R3/R4 落位；Schemathesis 留在测试期 | 加载与结构校验是可替换的技术能力 → R1 端口 + R3 适配器；编排 → R2；CLI → R4。`schemathesis` 拉入 `hypothesis` 等重依赖且仅测试期消费 → 不进入生产端口体系（最小必要原则） | ✅ 9/10 |
| **DC-5** | 网关全局错误响应逐操作内联挂载（YAML 锚点别名 + 运行时集中注入） | 见 D-2；加载后结构即标准内联对象，SDK 生成器与 Schemathesis 均可直接消费；锚点使静态文件保持 DRY | ✅ 8/10 |
| **DC-6** | 运行时 OpenAPI 集中后处理（`openapi_schema.py`）而非逐路由手工 `responses=` 全量声明 | 72 个路由逐一手写 5–7 个错误块不可维护；集中策略表单点定义「受保护加 401 / admin 加 403 / 全部加 400·411·413·429」，静态规范以同一策略表的对账结果校验 | ✅ 9/10 |
| **DC-7** | Schemathesis 认证层排除 LLM/沙箱依赖操作 | 见 D-7；排除集为带原因的冻结常量并受「⊆ 规范操作集」守卫；被排除操作仍有匿名层 401 契约与静态/零漂移全覆盖 | ✅ 8/10 |
| **DC-8** | 异常编码策略：零新码复用 + 仅新增 `SAPProtocolVersionError(463)` | 沿用 7-4/7-5「零新码优先」；`510–519` 已预留 `accessibility`；SAP 版本不兼容语义无法由 460–462 表达 | ✅ 9/10 |
| **DC-9** | 数据库契约以「全链往返 + 三层对账 + 白名单」承载，不反向重构 `saga_instance` | 全链往返证明迁移可逆；三层对账把 ORM 与迁移的漂移变成可机械检测的缺陷；`saga_instance` 原生 SQL 属既有设计（`saga_repository.py`），以白名单显式登记而非强改 | ✅ 8/10 |
| **DC-10** | 事件契约定义为「规范化往返幂等 + 类型化还原」而非裸实例等值 | `from_dict(to_dict(e))` 会把业务字段回填进 `payload`（既有语义，消费方依赖），裸等值不是正确契约；规范化形态 `to_dict(from_dict(d)) == d` 才是消费方可观察的稳定契约 | ✅ 9/10 |
| **DC-11** | 工具链修复限于 pre-commit / Makefile / 脚本；`.gitea/workflows` 零改动 | 见 D-6；CI 已在 integration 阶段执行 `tests/contracts`，新增契约测试自动纳入，无需改工作流 | ✅ 9/10 |
| **DC-12** | CLI 为门禁型命令：先输出完整报告再以返回码表达结论 | 与 7-5 诊断型命令（结论恒 exit 0）不同，`check` / `compat` / `diff` 的主要消费方是 `make` / pre-commit / 工程师脚本，非零退出码是门禁语义；报告完整输出保证可诊断性 | ✅ 8/10 |

### 设计文档偏离声明（OD-1 ~ OD-12）

> 按项目 `deviation-declaration-od-numbering` 规范，统一使用 `OD-n` 前缀；每项外部归宿偏离均满足 **gap 四要素（描述 / 触发条件 / 归宿 / 承接方）** 及 **补偿控制**，归宿在外部的条目（`OD-1` / `OD-5` / `OD-6`[未增设时] / `OD-8` / `OD-10`[`7-2-OD-18` 维持移交] / `OD-11` / `OD-12`）同步登记于 `_bmad-output/implementation-artifacts/deferred-work.md`。

| 编号 | 偏离项 | 描述（规划原文 vs 落地形态） | 补偿控制与差距 | 触发条件 | 归宿与承接方 |
|---|---|---|---|---|---|
| **OD-1** | 名义测试文件路径与 `tests/e2e/` 映射 | `epics_v1.0.md:2899-2901` 名义路径为 `tests/unit/interfaces/test_api_contract.py`、`tests/integration/test_api_contract_integration.py`、`tests/e2e/test_api_contract_e2e.py`，并指向 `sdd-tdd-fusion-guide.md` 中不存在的「接口层测试示例」小节（7-3 OD-15 / 7-4 OD-2 / 7-5 OD-5 同款） | 按项目四目录功能性命名规范落位至 `tests/contracts/test_api_contract_openapi_*.py` 等契约测试、`tests/unit/{domain,application,infrastructure,interfaces}/`、`tests/integration/test_integration_api_contract.py`、`tests/acceptance/test_acceptance_api_contract.{feature,py}` 及 `tests/unit/architecture/test_arch_api_contract.py`；端到端业务流 E2E 由 Story 7.7 承载 | `tests/e2e/` 目录正式启用时 | 外部归宿：API E2E 测试专项 → 承接方：**Story 7.7**（同步登记 `deferred-work.md`） |
| **OD-2** | 事件契约工具「Pydantic 模型」→ 标准库契约 | `epics_v1.0.md:2859,2865,2873` 写「事件契约 — Pydantic 模型验证领域事件」；项目硬约束禁止领域层依赖 Pydantic（`.importlinter` `domain-no-external-dependencies` + `test_hexagonal_architecture_constraints.py`） | 事件契约以标准库承载：包级导入注册完整性（53）+ 规范化往返幂等 + 容器元素类型化还原 + 56 键通道双登记（AC-6）；`scripts/tools/validate_schemas.py` 中「领域事件须含 Pydantic」的错误规则一并移除 | Task 9 / Task 11.6 落地时 | 内部闭环（无独立外部 Story） |
| **OD-3** | 向后兼容性工具由 Schemathesis → 领域兼容性引擎 + 基线 | `epics_v1.0.md:2857,2875` 写「向后兼容性 — Schemathesis — 1-2 个版本兼容」；Schemathesis 是单版本运行态符合性工具，不做跨版本 diff | 领域层 `OpenApiCompatibilityService`（25 类归级）+ `docs/api/baselines/` 基线冻结（哈希锁定）+ 1–2 版本窗口门禁（AC-4）；Schemathesis 承载单版本运行态符合性（AC-3） | Task 1 / Task 7 落地时 | 内部闭环（DC-3，无独立外部 Story） |
| **OD-4** | NFR 覆盖口径合并 | `epics_v1.0.md:2593` 写「Story 7.6 覆盖 NFR-INT-05（SAP 协议兼容性）」，Epic 表格写「确保 API 可用性和兼容性」；`prd.md:2518` NFR-INT-01 与 `prd.md:2557` NFR-IF-05 另要求「OpenAPI 3.1 契约测试通过率 100%」 | 本 Story 合并覆盖 NFR-INT-05 + NFR-INT-01 + NFR-IF-05 的契约测试维度（API 可用性 SLO 的生产压测维度不在此列，见 OD-11） | 本 Story 立项落档时 | 内部闭环（范围合并声明，无独立外部 Story） |
| **OD-5** | `/security/*` 10 个操作保持「待实现声明态」，不在本 Story 挂载 | `docs/api/openapi.yaml` 声明 `/security/*` 9 路径 10 操作，对应路由文件 `src/interfaces/api/equilibrium_security.py`（`prefix="/security"`，无 `/api/v1`）在 `api_app.py:149` 显式不挂载（`OD-6` / `7-2-DF3` 等保接线专项） | 本 Story 将其规范路径语义钉在 `/api/v1/security/*`（`servers` 基址拼接）、修正误引 schema、标 `x-implemented: false` 并入冻结白名单；挂载时须同步：路由前缀改 `/api/v1/security`、`gateway_route_policy.py` admin 规则、`test_app.py::_PROTECTED_OPERATIONS`、移出白名单。顺带发现未处置：该路由内静态路径 `/security/intrusions/stats` 注册于参数路径 `{event_id}` 之后（挂载后会被遮蔽） | 等保 3.0 级安全 API 接线专项立项时 | 外部归宿：等保安全 API 接线专项 → 承接方：**`7-2-DF3` 既有锚位**（同步登记 `deferred-work.md`） |
| **OD-6** | 接口层覆盖率 ≥85% 门禁档位「先测后定」 | CI `scripts/check_coverage_gates.py:67-72` 仅校验 domain / application / infrastructure / 整体四档，无 `src/interfaces` 85% 独立档位（`7-4-OD-25` / `7-5-OD-6` 指名本 Story 姊妹项） | Task 11.7 先实测：≥85% 则增设档位并补脚本单测；<85% 则不增设（避免 CI 立即转红），以实测值续登记留项；本 Story 新增接口文件逐文件 ≥85% 自检承载 | 门禁脚本增设档位（实测达标）或测试基建专项立项时 | 条件归宿：测试体系专项 → 承接方：**本 Story Task 11.7 或测试基建专项**（未增设时同步登记 `deferred-work.md`） |
| **OD-7** | 网关错误响应由「不逐操作挂引用」改为「逐操作内联挂载」 | `7-3-OD-5` 与 `test_api_contract_api_gateway.py::test_component_responses_not_attached_per_operation` 确立「组件级响应不逐操作挂引用（收益低且扰动既有对账）」；Schemathesis `status_code_conformance` 以操作级 `responses` 为准，二者不可兼得 | 逐操作内联挂载（YAML 锚点别名保持 DRY，加载后为内联对象）；既有断言保留（仍禁操作级 `$ref` 指向 `components.responses`）并新增「逐操作错误响应完备性」断言；`test_existing_error_response_schema_untouched` 随 `ErrorResponse` 退役改写 | Task 4.5 落地时（已获用户裁定 D-2） | 内部闭环（修订 `7-3-OD-5` 既有偏离，无独立外部 Story） |
| **OD-8** | Schemathesis 认证层排除 LLM/沙箱依赖操作 | `epics_v1.0.md:2857` 写「Schemathesis 验证所有 API 端点」；LLM 依赖操作在 CI 无凭据时必然 5xx 且属性测试会产生不可控调用成本 | 排除集为带原因的冻结常量并受「⊆ 规范操作集」守卫；被排除操作仍有：静态纯净度 + 运行时零漂移 + 匿名层 401/400 契约 + 既有真实服务集成/验收测试（如 `test_integration_route.py`、7-2/7-5 验收）覆盖；LLM 真实调用链路由 Story 7.7（API E2E，`llm` 标记）承载 | Story 7.7 启用 `llm` 标记的端到端契约运行时 | 外部归宿：API E2E 测试专项 → 承接方：**Story 7.7**（同步登记 `deferred-work.md`） |
| **OD-9** | `X-Request-ID` 语义由「原样回显」改为「清洗后回显」 | `docs/api/openapi.yaml` `components.headers.XRequestId` 描述为「请求自带 X-Request-ID 时原样回显」；`7-5-DF2` / `7-3-DF30` 指明中间件入口未按 RFC 9110 清洗会导致响应头与响应体 `request_id` 分裂 | 清洗规则 `[\x21-\x7e]{1,128}`（与 `exception_handlers.py` 既有口径一致）：合法值行为不变；非法值（空白 / 非 ASCII / 控制字符 / 超长）由服务端生成 UUID 并保证头体一致；规范描述同步修订；属对客户端可见的行为变更，依赖非法 ID 的调用方（极少数）将收到替代 ID | Task 6.2 落地时（已获用户裁定 D-4） | 内部闭环（修订 `7-5-DF2` / `7-3-DF30` 留项，无独立外部 Story） |
| **OD-10** | 嵌入微服务规范从主规范拆分 + REST 死契约删除 | `GET /health` 与 `POST /v1/embeddings` 属独立进程 `embedding_api_server.py`（不在 `create_app()`），混入主规范造成「主规范 ≠ 主应用」；`POST /documents/{document_id}/versions/snapshot` 仅 CLI 实现、无 REST 路由（7-2 OD-5 同类死契约）；`7-2-OD-18`（`POST /plans/{plan_id}/export` 文件下载端点零承载）维持移交 | 拆分出 `docs/api/openapi-embedding.yaml`（契约保留，`test_api_contract_embedding.py` 改读新文件）；删除死契约；export 文件下载端点不在本 Story 新增（本 Story 零新增端点） | export 文件下载端点专项立项时 | 外部归宿：`7-2-OD-18` 既有锚位（维持登记 `deferred-work.md`） |
| **OD-11** | `epics`「API 可用性≥99%」「并发请求≥50」「E2E 测试覆盖率≥80%」口径映射 | `epics_v1.0.md:2886-2891` 列出生产级 SLO「API 可用性≥99%」、并发「≥50」与「E2E 测试覆盖率≥80%」；当前无生产长期压测集群与浏览器 E2E | API 可用性以「全量契约层通过 + 50 路并发 100% 声明状态码零 5xx + 契约套件 <5 分钟」承载；E2E 覆盖率以全链路真实服务 BDD 验收（33 条场景）+ 整体/分层覆盖率门禁承载 | `tests/e2e/` 启用或线上 SLO 告警基建落地时 | 外部归宿：API E2E 与可观测性专项 → 承接方：**Story 7.7 / 运维可观测专项**（同步登记 `deferred-work.md`） |
| **OD-12** | 不新增独立 OpenAPI / Schemathesis / Alembic CI 步骤 | `sisys-test-system-design.md §9.4` 规划 push 钩子 `validate-openapi`；CI 现状无独立契约步骤，但 `.gitea/workflows/ci.yaml:375` 已在 integration 阶段执行 `pytest tests/integration tests/contracts` | 本 Story 全部契约测试落位 `tests/contracts/`（自动纳入既有 CI 阶段）；钩子与 Makefile 修复在开发侧承载；`.gitea/workflows/*.yaml` 零改动（项目既定策略：Story 不默认纳入 CI 工作流改动） | 用户明确要求独立 CI 契约阶段（如 `schemathesis run --experimental openapi-3.1` 独立作业 / `alembic check` 步骤）时 | 外部归宿：CI 工作流演进专项 → 承接方：**届时经用户同意单列**（同步登记 `deferred-work.md`） |

### 前置留项核对（`deferred-work.md` 关联条目处置）

| 留项编号 | 摘要 | 与 Story 7-6 关系 | 本 Story 处置结论 |
|---|---|---|---|
| `7-2-DF7` | 激活面 OpenAPI 契约缺口（crawler 4 端点 / `GET /system/metrics` / `GET /documents/{id}`） | **直接清偿**（归宿明文本 Story 协同） | Task 4.4 补齐 |
| `7-2-DF15②` | 运行时 `/openapi.json` 声明分叉（`[200, 422]` + `OAuth2PasswordBearer`） | **直接清偿** | Task 5（DC-6） |
| `7-2-DF28` | OpenAPI 存量漂移 20 项（死契约 / 参数形态 / 方法集 / `/security/*`） | **直接清偿**（`/security/*` 部分转待实现声明态） | Task 4；`/security/*` 挂载归 `7-2-DF3`（OD-5） |
| `7-3-OD-5` | `ErrorResponse` 漂移 & 不逐操作挂 429/413/411 | **直接清偿**（用户裁定 D-2） | Task 4.5（OD-7） |
| `7-3-DF30` / `7-5-DF2` | 全局中间件未清洗 `X-Request-ID` | **直接清偿**（用户裁定 D-4） | Task 6.2（OD-9） |
| `7-5-DF1` | 网关独立 500 兜底缺 `error.context` | **直接清偿**（用户裁定 D-4） | Task 6.2 |
| `7-4-OD-25` / `7-5-OD-6` | 接口层 ≥85% 覆盖率脚本档位缺失 | **先测后定** | Task 11.7（OD-6） |
| `7-4-DF4` | `OutboxModel` 未声明两个索引 | **顺带清偿**（索引级对账红） | Task 10.2 |
| `7-3-DF16` / `7-3-DF32` / `7-2-OD-17` | `DomainError.to_dict()` 的 `message` 对外脱敏 | 关联（错误体契约闭合但不涉脱敏策略） | 不触发，归异常设计治理专项 |
| `7-2-DF31` | 刷新令牌轮换（涉 `/auth/refresh` 契约变更） | 关联（属破坏性变更，将经 AC-4 门禁显式检出并需升版本） | 不触发，归 Story 91-3；本 Story 兼容门禁为其提供拦截能力 |
| `7-2-DF3` | `equilibrium_security` 路由未挂载 | 关联（OD-5） | 不触发，白名单声明态承载 |
| `7-2-OD-18` | export 文件下载端点零承载 | 关联（OD-10） | 不触发，维持移交 |
| `7-4-DF1` | `main_cli.main()` 的 `load_dotenv` 污染进程环境 | **立项必避坑** | 全部 CLI 单测/验收仅经 `create_cli_app` + `CliRunner` |
| `7-4-DF7` | CI 并行环境下性能门禁抖动（余量型 2 条仍 OPEN） | **立项必避坑** | 耗时与并发阈值乘 `SISYS_TEST_PARALLELISM`；集成/验收独立 `xdist_group` |
| `7-5`（R2-12 等） | OpenAPI 对账防坑：路径键去 `/api/v1`、禁顶层 `tags:`、禁 `nullable: true`、`create_app()` 前置 JWT | **立项必避坑** | 已固化进 AC-1 / AC-2 与 BDD 实现约束 |

### AC 与架构/规划一致性五维校验表（依据 `docs/developer/story-ac-consistency-check.md`）

| 校验维度 | 校验项 | 规划/架构真源值（版本口径） | Story 7-6 落地值 | 一致性判定 |
|---|---|---|---|---|
| **默认值** | API 版本、版本前缀、兼容窗口、SAP 协议版本 | `architecture.md`/`interface-design.md §14.1`：REST `/api/v1/`、SAP 消息头 `protocol_version` 向后兼容 1 个版本；`docs/api/openapi.yaml`：`info.version "0.1.0"`；`epics`：向后兼容 1–2 个版本 | `API_VERSION = "0.1.0"`（运行时与静态锁定）、`/api/v1` 前缀不变、`DEFAULT_BASELINE_WINDOW = 2`（上限 2，下限 1）、`SAP_PROTOCOL_VERSION = "1.0"` 且受支持集合相邻小版本差恒为 1 | ✅ 一致 |
| **性能阈值** | 契约测试执行时间、并发请求 | `epics 7.6`：契约测试执行时间 <5 分钟、并发请求 ≥50、API 可用性 ≥99% | 全量契约套件 <300 秒 × `SISYS_TEST_PARALLELISM`；50 路并发 100% 声明状态码零 5xx；可用性 SLO 经 OD-11 映射 | ✅ 一致（已立 OD-11） |
| **命名一致性** | 模块路径、端口名、CLI 命令组、测试文件 | `.importlinter` 四层目录；既有端口命名 `<资源>_<角色>`；CLI `sisys <service>` 两级/三级形态；测试文件功能性命名（禁故事编号后缀） | `src/domain/{value_objects/api_contract.py, services/openapi_compatibility.py, services/openapi_spec_linter.py, ports/openapi_spec_loader.py, ports/openapi_spec_validator.py}`、`src/application/{ports/api_contract.py, services/api_contract_service.py}`、`src/infrastructure/{contracts/*, config/api_contract.py}`、`src/interfaces/{api/openapi_schema.py, api/request_id.py, cli/commands/contract_commands.py, cli/controllers/contract_controller.py}`；端口 `openapi_spec_loader` / `openapi_spec_validator` / `api_contract_service`；CLI `sisys contract check/compat/diff` | ✅ 一致 |
| **架构与安全策略** | 六边形分层、网关规则、认证隔离、零新事件 | `.importlinter` 5 契约；`gateway_route_policy.py` 透传 5 操作 + admin 规则；零新事件优先 | 严格 R1–R4；domain 零外部依赖；零新增端点、零网关规则变更；零新事件（56 通道键不变）；唯一新异常 463 | ✅ 一致 |
| **合规标准口径** | OpenAPI 3.1.0 / JSON Schema 2020-12 / RFC 9110 / semver / NFR-IF-05 | `prd.md:2557` OpenAPI 3.1 契约测试通过率 100%；`interface-design.md §14.3` 通过率 100%；OpenAPI 3.1.0（2021-02）移除 `nullable`；RFC 9110 字段值为可见 ASCII | `openapi: "3.1.0"` 强制；零 `nullable: true`；`X-Request-ID` 按 `[\x21-\x7e]{1,128}` 清洗；`info.version` 严格 semver；契约门禁 100% 通过方可绿 | ✅ 一致 |

### 范围边界表（本 Story 交付 vs 明确移交）

| 维度 | 本 Story（7-6）明确交付 | 明确不在本 Story 范围（归宿锚点） |
|---|---|---|
| **OpenAPI 规范治理** | 静态规范纯净度与结构合规（L1–L8）、28 个零契约操作补齐、21 个 schema 漂移对齐、`operationId` 全量、错误响应治理、嵌入规范拆分、待实现白名单 | `/security/*` 路由挂载与 admin 门（OD-5 → `7-2-DF3`）；export 文件下载端点（OD-10 → `7-2-OD-18`）；分页模型统一（四种分页风格并存属既有 API 形态，本 Story 零行为变更 → API 演进专项）；`Deprecation`（RFC 9745）/ `Sunset` 响应头下发（规范仅以 `deprecated: true` 标记，头部下发随首个真实弃用操作落地 → API 演进专项）；企业 IdP `OAuth 2.1` 授权码方案（占位方案删除，接入时按 RFC 8252 重新声明） |
| **运行态契约测试** | Schemathesis 匿名层（72 操作）+ 认证层（排除集外）+ 行为一致性 + 检出力 + 耗时预算 | LLM/沙箱依赖操作的真实调用链（OD-8 → Story 7.7）；有状态（`--stateful links`）测试（规范未声明 `links` → API 演进专项） |
| **跨版本兼容** | 领域兼容性引擎（25 类）、首版基线冻结与哈希锁定、1–2 版本窗口门禁、弃用周期规则 | 刷新令牌轮换等破坏性变更本体（→ Story 91-3，本门禁负责拦截并要求升版本） |
| **SAP / 事件 / 数据库契约** | `protocol_version` + 兼容窗口 + 463；53 事件全量契约 + 注册与类型化还原修复；Alembic 全链往返 + 三层对账 + 迁移 022 | SAP 消息签名/审计中间件（V2）；`saga_instance` 声明式 ORM 化（白名单登记）；已合入迁移的任何修改 |
| **工具与治理能力** | R1/R2/R3/R4 四层契约治理能力、`sisys contract` 三命令、pre-commit / Makefile / `validate_schemas.py` 修复、覆盖率档位先测后定 | `.gitea/workflows/*.yaml` 改动（OD-12）；独立 CI 契约阶段；Schemathesis CI（云上报）；`oasdiff`/Redocly/Spectral 引入 |

### 全仓回归面清单（既有守护测试影响评估）

| 既有守护测试 / 资产 | 影响判定 | 联动动作 / 零影响前提 |
|---|---|---|
| `tests/contracts/test_api_contract_api_gateway.py` | **须同步修改** | `test_existing_error_response_schema_untouched` 随 `ErrorResponse` 退役改写为「`ErrorResponse` 不存在且全部 4xx/5xx 引用 `DomainErrorResponse`」；`test_component_responses_not_attached_per_operation` 保留并更新 docstring；`test_info_description_declares_gateway_section` 随 `info.description` 修订复核；`_spec()` 若读取 `x-response-templates` 需跳过 |
| `tests/contracts/test_api_contract_rbac.py` | **须同步修改** | `test_error_response_schema_exists` 改为断言 `DomainErrorResponse`；`test_delete_permission_endpoint_*` 路径改为 `/roles/{role_id}/permissions/{permission}`；`test_security_schemes_defined` 改为单一 `Bearer`；`/roles` 族 `tags` 断言同步 |
| `tests/contracts/test_api_contract_embedding.py` | **须同步修改** | 改读 `docs/api/openapi-embedding.yaml`；`validate_spec` → `validate`（弃用接口）；重组为 `TestEmbeddingContract`[`W-07`] |
| `tests/contracts/test_api_contract_relevance_evaluation.py` / `test_api_contract_layered_retrieval.py` / `test_api_contract_summary.py` | **须同步修改** | 路径键去 `/api/v1` 前缀；`validate_spec` → `validate` |
| `tests/contracts/test_api_contract_health_dashboard.py` | **须同步修改** | `_UNDOCUMENTED_RUNTIME_PATHS`（`/api/v1/system/metrics` 无契约）清空并改为「运行时 `/api/v1/system` 族全部有契约」；`OAuth2` 安全方案断言改 `Bearer` |
| `tests/contracts/test_api_contract_rest_api.py` | **须同步修改** | `test_health_embedding_contract_preserved` 改为「主规范不含 `/health`、嵌入规范含」；`_RECONCILED_PATHS` 与 OD-5 注释同步；`test_exempt_endpoints_declare_empty_security` / `test_protected_paths_require_oauth2` 按 `Bearer` 口径更新 |
| `tests/contracts/test_api_contract_equilibrium.py` | **须同步修改** | 保留 9 路径存在性断言，增补 `x-implemented: false` 白名单断言；误引 schema 断言同步 |
| `tests/contracts/test_api_contract_document_version.py` / `test_api_contract_tools.py` / `test_api_contract_audit.py` / `test_api_contract_document_upload.py` / `test_api_contract_strategic_archive.py` / `test_api_contract_archive_validity.py` / `test_api_contract_traceability.py` | **回归验证（按需同步）** | 死契约删除、`operationId` 新增、错误响应内联化后全绿；局部 `TestClient` 行为断言不受影响（零业务行为变更） |
| `tests/contracts/test_api_contract_accessibility.py` | **零改动前提守卫** | 6 个操作的方法集、`operationId`、请求/响应 schema、`error_statuses`（400/401/403/413）保持；新增 411/429 不破坏「内联 `DomainErrorResponse`」断言；若其递归对账器读取 `x-response-templates` 需跳过 |
| `tests/unit/interfaces/api/test_app.py` (`_PROTECTED_OPERATIONS`) | **回归验证（零新增端点）** | 受保护操作集合不变；`TestRuntimeAuthMatrix` 双向对账全绿 |
| `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` | **须同步修改** | `test_non_domain_exception_renders_500_shape` 精确字典断言增补 `"context": {}` 与 `X-Request-ID`；`X-Request-ID` 回显类用例中若存在「非法值原样回显」断言须改写 |
| `tests/unit/interfaces/api/test_exception_handlers.py` | **须同步修改** | `TestExceptionHttpMap.expected_types` 增补 `SAPProtocolVersionError`；清洗函数迁移后既有 `_sanitize_request_id` 相关用例改引 `request_id.py` |
| `tests/unit/interfaces/api/*_routes.py`（`test_accessibility_routes.py` 等 20 余个路由单测） | **回归验证** | 路由装饰器新增 `operation_id` / `responses=` 与 `tags=["roles"]` 不改变请求处理行为；`ErrorResponse` 引用迁移后 `test_equilibrium_security.py` 按需同步 |
| `tests/unit/interfaces/sap/test_message.py` / `test_bus.py`、`tests/acceptance/test_acceptance_sap_protocol.{feature,py}`、`tests/integration/test_integration_sap_protocol.py` | **须同步修改 / 回归验证** | 字段绊线 15 → 16；wire 往返含 `protocol_version`；验收文案同步 |
| `tests/unit/architecture/test_arch_sap_protocol.py` | **须同步修改** | SAP 异常定义点参数化扩为四类；`bus.py` 零第三方顶层导入守卫保持（`check_protocol_version` 位于 `types.py`） |
| `tests/unit/domain/events/`、`tests/contracts/test_event_contract_*.py`、`tests/contracts/test_event_channel_mapping_*.py` | **回归验证（按需同步注册计数类断言）** | 包级注册 47 → 53；`_deserialize_value` 修复后类型化还原更精确；56 键通道守卫不变 |
| `tests/unit/domain/exceptions/test_code_ranges.py` / `test_error_code_uniqueness.py` | **须同步修改 / 回归验证** | `sap` 子域范围与登记测试扩为四类；编码唯一性自动反射覆盖 463 |
| `tests/unit/architecture/test_sqlalchemy_architecture.py` | **须同步修改** | `test_alembic_migration_syntax` 路径修正为 `deploy/postgresql/alembic/versions`（消除虚绿） |
| `tests/integration/test_integration_accessibility.py`（021 往返）及其余单迁移静态断言 | **回归验证** | `001`–`021` 零改动；head 变为 `022` 后如存在硬编码 head 断言须同步 |
| `tests/acceptance/test_acceptance_unified_cli.py`、`tests/unit/interfaces/cli/test_system_commands.py` / `test_accessibility_commands.py` | **零改动性能/轻量回归** | 新增 CLI 模块零顶层重导入，守住 500ms P95 预算；既有双子进程 `sys.modules` 守卫的 forbidden 列表不含新模块（按需增补 `src.interfaces.cli.commands.contract_commands` 的断言属本 Story 新测试） |
| `tests/unit/infrastructure/config/test_app_image_dockerfile.py` | **零改动前提守卫** | `pyproject.toml` 依赖组迁移不改变 `dockerfile.app:39` 的全组安装行为；镜像内容不变 |
| `tests/acceptance/test_acceptance_accessibility.py`（AC-9 清单锁定） | **零改动前提守卫** | 不修改 7-5 故事文件与 File List；本 Story 新增文件不在其清单内 |
| `tests/unit/architecture/test_hexagonal_architecture_constraints.py`、`.importlinter`、`test_arch_rest_api.py`、`test_arch_api_gateway.py` | **零改动前提守卫** | 新增模块严格分层落位；零新增端点、零网关规则变更 |

### 文档同步清单（Task 0.9 / Task 4.7 / Task 7.4 / Task 11）

| 目标文档 | 同步章节 / 内容 | 负责 Subtask |
|---|---|---|
| `docs/architecture/interface-design.md`（CRLF） | §4.3 新增 `4.3.10 API 契约工具（sisys contract，Story 7-6 已实现）`；§7.4 补 `protocol_version` 字段与兼容窗口；§8.2 勘正 `/security/*` 为待实现声明态、移除 `GET /health` 与 `POST /v1/embeddings`（归嵌入微服务规范）；§14.1 版本策略表补「REST API 基线目录与弃用周期」；§14.3 契约测试表补实现口径（API 契约 = Schemathesis + openapi-spec-validator；向后兼容 = 领域兼容性引擎 + 基线；SAP/事件/数据库契约） | 0.9 |
| `docs/architecture/architecture.md`（CRLF） | 项目结构树补 `src/infrastructure/contracts/`、`src/infrastructure/config/api_contract.py`、`src/interfaces/api/openapi_schema.py`、`src/interfaces/api/request_id.py`、`src/interfaces/cli/commands/contract_commands.py`、`src/interfaces/cli/controllers/contract_controller.py`；CLI/API 模块注记（九模块） | 0.9 |
| `docs/architecture/sisys-uni-exception-design.md`（CRLF） | §3.3.2 编码分配表补 `EXCEPTION_463 SAPProtocolVersionError`；§3.7 HTTP 映射表补 463 → 400 | 0.9 |
| `docs/api/openapi.yaml` | `info.description` 增补「兼容策略与弃用周期」与「契约测试」说明段；`components.headers.XRequestId` 描述修订为清洗语义（OD-9） | 4.7 / 6.2 / 7.4 |
| `docs/architecture/sisys-test-system-design.md` | §6.3 契约测试覆盖范围表补 5 个新契约文件；§9.4 钩子表修正 `validate-openapi` / `pytest-bdd` 实际路径与语义 | 11.8 |
| `_bmad-output/implementation-artifacts/deferred-work.md` | 新增 `7-6` 节：带外部归宿的 OD 条目（`OD-1` / `OD-5` / `OD-6`[未增设时] / `OD-8` / `OD-11` / `OD-12`）与「顺带发现·未处置」（`/security/intrusions/stats` 路由遮蔽）按 gap 四要素登记；`7-2-DF7` / `7-2-DF15②` / `7-2-DF28` / `7-3-OD-5` / `7-3-DF30` / `7-4-DF4` / `7-5-DF1` / `7-5-DF2` 标注清偿 | 0.8 / 14.5 |
| `README.md` / `docs/developer/` | **不修改**（README 面向用户，不写开发过程内容） | — |

### BDD 验收场景规划清单（`test_acceptance_api_contract.feature` — 33 条场景）

> 命名规则：`场景: <编号> <业务语义标题>`；全部纯内存/静态场景零外部 IO（不连坐 skip）；需真实服务的场景按需 `Given` 探活并精准标注服务 marker（文件名 `test_acceptance_api_contract` 不含服务关键词，`tests/acceptance/conftest.py` 不会自动加标——**必须手工标注**）。

| 编号 | 场景 | AC | 外部依赖 / marker | 承载步骤要点 |
|---|---|---|---|---|
| S-01 | 静态规范通过 OpenAPI 3.1 结构校验 | AC-1 | 无 | 经 R2 端口 `check_spec` 对主规范与嵌入规范执行；`is_valid` 为真 |
| S-02 | 规范纯净度零违规 | AC-1 | 无 | L1–L8 问题列表为空；计数等于冻结常量（71 路径 / 83 操作） |
| S-03 | 全部操作错误响应内联且引用统一错误体 | AC-1 | 无 | 逐操作断言 400/411/413/429（+受保护 401、admin 403）为内联对象且 schema 引用 `DomainErrorResponse`；零 `ErrorResponse` |
| S-04 | 运行时与静态规范路径与方法集双向一致 | AC-2 | `create_app()`（JWT 注入） | 差集双向为空（白名单操作剔除后） |
| S-05 | operationId、请求体、响应与安全方案零漂移 | AC-2 | 同上 | 共享对账器全维度差集为空；`title` / `version` / `Bearer` 一致 |
| S-06 | 待实现白名单冻结且运行时不存在 | AC-2 | 同上 | 白名单 == 声明集合；运行时路由表零命中 |
| S-07 | 运行时声明与真实行为一致 | AC-2 | Redis、PG（`@pytest.mark.redis` / `@pytest.mark.database`） | 非法请求体 → 400 `EXCEPTION_201`；未认证 → 401 `EXCEPTION_205` + `WWW-Authenticate`；小桶实例超限 → 429 `EXCEPTION_501` + `Retry-After`；超体量 → 413 `EXCEPTION_504`；五类响应体过 `DomainErrorResponse` |
| S-08 | 匿名层全量操作契约通过 | AC-3 | Redis、PG（`@redis` / `@database`） | 真实 `create_app()` + `from_pytest_fixture` + `@schema.parametrize()`；覆盖 72 操作 |
| S-09 | 认证层非排除操作契约通过 | AC-3 | Redis、PG、MinIO（`@redis` / `@database` / `@minio`） | 管理员令牌逐例注入；正负数据生成；排除集守卫；成功率守卫 |
| S-10 | 契约测试检出契约违背 | AC-3 | Redis（`@redis`） | 内存篡改规范 / 未声明状态码 / 探针 5xx → 对应检查项红；还原绿 |
| S-11 | 契约套件执行时间低于五分钟 | AC-3 | 同 S-09 | 全量套件墙钟 < 300 秒 × `SISYS_TEST_PARALLELISM` |
| S-12 | 首版基线冻结且哈希锁定 | AC-4 | 无 | 基线存在、SHA-256 等于锁定常量、`info.version == "0.1.0"` |
| S-13 | 当前规范相对基线零破坏性变更 | AC-4 | 无 | `check_compatibility` 全部 `is_compatible`；白名单为空 |
| S-14 | 破坏性变更被逐类检出 | AC-4 | 无 | 内存副本注入 13 类破坏性变更 → 全部 `BREAKING`；非破坏性对照全部 `NON_BREAKING` / `INFO` |
| S-15 | 弃用周期内移除被放行 | AC-4 | 无 | 基线标 `deprecated: true` 后移除 → `DEPRECATED_OPERATION_REMOVED` 不计破坏性 |
| S-16 | SAP 消息含协议版本且共十六字段 | AC-5 | 无 | 16 字段存在性与类型；`protocol_version` 默认 `"1.0"` |
| S-17 | 遗留十五字段报文可反序列化并归一 | AC-5 | 无 | 删键报文 → `deserialize` 成功且版本归一；wire 往返相等 |
| S-18 | 不支持的协议版本被拒绝 | AC-5 | 无 | 6 类非法/不支持值 → `EXCEPTION_463`，`context` 保真 |
| S-19 | 兼容窗口相邻版本间隔恒为一 | AC-5 | 无 | 受支持集合末项 == 当前版本；相邻小版本差为 1 |
| S-20 | 包级导入注册全部五十三个领域事件 | AC-6 | 无 | 注册表计数 53；6 个原漏注册事件在列 |
| S-21 | 每个事件规范化往返幂等 | AC-6 | 无 | 53 样本逐事件 `to_dict(from_dict(d)) == d` |
| S-22 | 容器元素类型化还原 | AC-6 | 无 | `tuple` / `list[UUID]` / `dict[str, Enum]` / 嵌套样本类型精确 |
| S-23 | 事件通道双登记五十六键全量一致 | AC-6 | 无 | yaml 与 `DEFAULT_MAPPINGS` 键值全等；零漏登 |
| S-24 | Alembic 全链往返 | AC-7 | PG（`@database`） | 临时库 `upgrade head → downgrade base → upgrade head`；`alembic_version` 三态核对；临时库销毁 |
| S-25 | ORM 与迁移三层对账 | AC-7 | PG（`@database`） | 表/列/索引约束零差异（白名单外） |
| S-26 | 迁移链单 head 且脚本语法有效 | AC-7 | 无 | 单 head `022`、单 base、22 个脚本 `ast.parse` 通过且 `upgrade`/`downgrade` 齐备 |
| S-27 | 三端口组合根接线可达 | AC-8 | 无 | `resolve` 三端口；运行态内省依赖 |
| S-28 | CLI check/compat/diff 输出与退出码 | AC-8 | 无 | `CliRunner` + 四格式；门禁退出码 0/1；`--dry-run` 零 resolve |
| S-29 | CLI 启动轻量 | AC-8 | 无 | 子进程 `sys.modules` 零重模块 |
| S-30 | 网关五百兜底与 X-Request-ID 清洗一致性 | AC-8 | Redis（`@redis`） | 真实 `create_app()` + 非法 `X-Request-ID` → 头体一致；手写故障服务探针 → 500 兜底体含 `context`；`raise_app_exceptions=False` |
| S-31 | 工具链钩子与 Makefile 路径真实可达 | AC-8 | 无 | 解析钩子与目标；`validate_schemas.py` 对破坏性样本退出码非零 |
| S-32 | 源码文档测试交付清单双向对账 | AC-9 | 无 | File List 五节 ↔ 磁盘双向零差异 |
| S-33 | 测试清单可收集 | AC-9 | 无 | 子进程 `--collect-only` 非零收集零错误；feature 场景全量绑定 |

### 最新技术与业界标准参考（Sources）

> 以下版本与 API 行为均为**立项当日（2026-12-14）于本仓库 poetry 环境实测**；标准口径以官方规范为准。**本 Story 不升级任何依赖**。

| 主题 | 实测 / 标准结论 | 参考 |
|---|---|---|
| Schemathesis OpenAPI 3.1 支持 | `3.39.16` 默认拒绝加载 OAS 3.1（`SchemaError`）；须 `schemathesis.experimental.OPEN_API_3_1.enable()`（实验名 `openapi-3.1`，环境变量 `SCHEMATHESIS_EXPERIMENTAL_OPENAPI_3_1`，CLI `--experimental openapi-3.1`）；启用后 `from_path(docs/api/openapi.yaml, validate_schema=True)` 加载 59 操作、`from_asgi("/openapi.json", app=create_app())` 加载 72 操作 | Schemathesis 官方文档（OpenAPI 3.1 experimental、Pytest integration、Custom auth）：https://schemathesis.readthedocs.io/ |
| Schemathesis Python API（实测签名） | `from_asgi(schema_path, app, *, base_url=None, validate_schema=False, data_generation_methods=(positive,), **kwargs)`；`from_path(path, *, app=None, base_url=None, validate_schema=False, ...)`；`from_pytest_fixture(fixture_name)`（fixture 须返回 `BaseSchema`）；`schema.parametrize(...)`、`schema.exclude(*, path=..., path_regex=..., operation_id=..., ...)`、`schema.override(*, query=None, headers=None, cookies=None, path_parameters=None)`（装饰器）；`Case.headers` / `case.path` / `case.method`；`case.call_and_validate(*, checks=(), additional_checks=(), excluded_checks=(), **kwargs)`；`schemathesis.checks.ALL_CHECKS` 共 7 项；`DataGenerationMethod.positive` / `.negative`；`schemathesis.auths.register` / `FilterableRegisterAuth.apply_to` / `.skip_for`（本 Story 不使用进程级 auth provider） | `poetry run python -c "import inspect, schemathesis; ..."` |
| Schemathesis CLI（实测选项） | `schemathesis run --experimental openapi-3.1 --fixups fast_api --checks all --hypothesis-derandomize --hypothesis-seed N --hypothesis-max-examples N --junit-xml FILE --app <importable.path> --base-url URL --header 'Authorization: Bearer …' --exclude-path-regex …`（Makefile 等价命令注释引用） | `poetry run schemathesis run --help` |
| openapi-spec-validator | `0.7.2`：推荐 `validate(spec, base_uri='', cls=None)` 与 `OpenAPIV31SpecValidator`、`readers.read_from_filename`；旧接口 `validate_spec` 触发 `DeprecationWarning`（仓内 4 个契约测试与 `validate_schemas.py` 仍使用）；`docs/api/openapi.yaml` 实测 `OK`（EXIT=0）；自带 `py.typed` | https://pypi.org/project/openapi-spec-validator/ |
| JSON Schema 2020-12 可空语义 | `Draft202012Validator({"type": "string", "nullable": True}).is_valid(None)` 实测为 `False`——`nullable` 在 OAS 3.1 下无效，可空须 `type: [T, "null"]` 或 `anyOf` 含 `{type: null}`；`jsonschema 4.26.0` 无 `py.typed`（仓内 `stubs/jsonschema/__init__.pyi` 仅覆盖 `Draft202012Validator.__init__/iter_errors/is_valid` 等） | OpenAPI 3.1.0 规范（Schema Object / 2020-12 dialect）：https://spec.openapis.org/oas/v3.1.0 |
| FastAPI OpenAPI 生成 | `0.111.1` 默认生成 `openapi: "3.1.0"`；可选字段为 `anyOf: [{"type": …}, {"type": "null"}]`；缺省 `title="FastAPI"`、自动 `422 HTTPValidationError`、`OAuth2PasswordBearer` 安全方案；`operationId` 缺省取函数名；同名 Pydantic 模型碰撞时生成 `module__path__Model` 全限定名 | https://fastapi.tiangolo.com/advanced/extending-openapi/ |
| 向后兼容判定口径 | 25 类归级表参照业界 OpenAPI 破坏性变更规则集的通行口径（请求侧收紧 = 破坏；响应侧扩展 = 非破坏；移除操作须先弃用）并以单测逐类自证；弃用周期对齐 OpenAPI `deprecated` 标记与 RFC 9745 `Deprecation` 头部语义（本 Story 仅落规范标记） | oasdiff 破坏性变更规则集：https://github.com/Tufuz/oasdiff ；RFC 9745：https://www.rfc-editor.org/rfc/rfc9745 |
| HTTP 头部字段值约束 | RFC 9110 §5.5：字段值为可见 ASCII（`field-vchar`）；`X-Request-ID` 清洗口径 `[\x21-\x7e]{1,128}` 与 `exception_handlers.py` 既有实现一致 | https://www.rfc-editor.org/rfc/rfc9110 |
| 语义化版本 | API `info.version` 严格 semver 2.0.0（`^\d+\.\d+\.\d+$`）；基线按元组比较排序 | https://semver.org/ |
| Alembic | `1.18.5`；`env.py` 以 `pg_registry.metadata` 为 `target_metadata` 并从 `.env` 拼装 `postgresql+asyncpg://` URL；独立临时库经子进程 `POSTGRES_DATABASE` 覆写 | https://alembic.sqlalchemy.org/ |

### 项目结构说明 Project Structure

```
.\
|
├── docs/api/
|   ├── openapi.yaml                              # 主应用 OpenAPI 3.1 规范（SSOT，Story 7-6 治理）
|   ├── openapi-embedding.yaml                    # 嵌入微服务规范（自主规范拆分，Story 7-6）
|   └── baselines/
|       └── openapi-v0.1.0.yaml                   # 首版冻结基线（SHA-256 锁定，Story 7-6）
|
├── deploy/postgresql/alembic/versions/
|   └── 022_memory_tables.py                      # memory 三表迁移（Story 7-6 新增）
|
├── src/
|   ├── composition_root.py                       # 组合根（注册 3 个契约治理端口）
|   ├── domain/
|   |   ├── events/
|   |   |   ├── __init__.py                       # 补 4 模块导入导出（53 事件全量注册）
|   |   |   └── base.py                           # _deserialize_value 分支修正
|   |   ├── exceptions/
|   |   |   ├── sap_exceptions.py                 # 新增 SAPProtocolVersionError（EXCEPTION_463）
|   |   |   ├── _code_ranges.py                   # 登记子域归属
|   |   |   └── __init__.py                       # 导出
|   |   ├── value_objects/
|   |   |   └── api_contract.py                   # 契约值对象与单一真源常量（R1）
|   |   ├── services/
|   |   |   ├── openapi_compatibility.py          # 向后兼容判定引擎（R1，纯标准库）
|   |   |   └── openapi_spec_linter.py            # 规范纯净度 linter L1–L8（R1）
|   |   └── ports/
|   |       ├── openapi_spec_loader.py            # R1 规范加载端口
|   |       └── openapi_spec_validator.py         # R1 规范校验端口
|   ├── application/
|   |   ├── ports/
|   |   |   └── api_contract.py                   # R2 契约服务端口与冻结 DTO
|   |   └── services/
|   |       └── api_contract_service.py           # 契约治理编排（R2）
|   ├── infrastructure/
|   |   ├── contracts/
|   |   |   ├── __init__.py
|   |   |   ├── yaml_spec_loader.py               # R3 YAML/JSON 规范加载器
|   |   |   └── openapi_spec_validator_adapter.py # R3 OpenAPI 3.1 结构校验适配器
|   |   ├── config/
|   |   |   └── api_contract.py                   # 3 个 build_*(resolver) 装配工厂（R3）
|   |   └── storage/postgresql/models/
|   |       ├── __init__.py                       # 修复导出（BrandTemplateModel 等）
|   |       └── outbox.py                         # 补两个索引声明
|   ├── interfaces/
|   |   ├── api/
|   |   |   ├── openapi_schema.py                 # 运行时 OpenAPI 集中生成器（R4）
|   |   |   ├── request_id.py                    # X-Request-ID 共享清洗函数（R4）
|   |   |   ├── shared_models.py                  # DomainErrorResponse 模型
|   |   |   ├── exception_handlers.py             # 复用清洗函数；463 映射
|   |   |   ├── middleware/
|   |   |   |   ├── api_gateway.py                # 500 兜底体补全
|   |   |   |   └── exception_context.py         # X-Request-ID 清洗
|   |   |   └── （20 个路由文件）                 # operation_id / responses / tags 对齐
|   |   ├── sap/
|   |   |   ├── types.py                          # SAP 协议版本常量与 check_protocol_version
|   |   |   ├── message.py                        # protocol_version 字段
|   |   |   └── bus.py                            # deserialize 版本校验
|   |   └── cli/
|   |       ├── main.py                           # 九模块挂载
|   |       ├── commands/contract_commands.py     # sisys contract 命令组（R4）
|   |       └── controllers/contract_controller.py# 轻量控制器（R4）
|   └── entrypoints/
|       └── api_app.py                            # 挂接 build_openapi_schema
|
├── tests/
|   ├── contracts/
|   |   ├── _openapi_reconcile.py                 # yaml ↔ runtime 共享对账器
|   |   ├── test_port_contract_api_contract.py    # 端口契约测试
|   |   ├── test_api_contract_openapi_conformance.py       # AC-1 静态规范门禁
|   |   ├── test_api_contract_openapi_runtime_drift.py     # AC-2 零漂移门禁
|   |   ├── test_api_contract_openapi_runtime.py           # AC-3 Schemathesis 匿名层
|   |   ├── test_api_contract_openapi_runtime_auth.py      # AC-3 Schemathesis 认证层 + 行为一致性
|   |   ├── test_api_contract_compatibility.py             # AC-4 兼容门禁
|   |   ├── test_sap_contract_message.py                   # AC-5 SAP 消息契约
|   |   ├── test_event_contract_registry.py                # AC-6 领域事件契约
|   |   └── test_database_contract_alembic.py              # AC-7 数据库契约
|   ├── unit/
|   |   ├── domain/{value_objects, services, ports, exceptions}/   # 领域层单测
|   |   ├── application/services/test_api_contract_service.py
|   |   ├── infrastructure/{contracts, config}/               # R3 单测
|   |   ├── interfaces/{api, cli, sap}/                        # R4 单测
|   |   └── architecture/test_arch_api_contract.py            # SDD 架构验证
|   ├── integration/test_integration_api_contract.py          # 真实服务集成与性能/并发
|   └── acceptance/
|       ├── test_acceptance_api_contract.feature              # Gherkin 场景（33 条）
|       └── test_acceptance_api_contract.py                   # BDD 步骤实现
|
└── （配置与工具）pyproject.toml / poetry.lock / .pre-commit-config.yaml / Makefile / scripts/tools/validate_schemas.py / scripts/check_coverage_gates.py
```

### 前一个故事学习经验 Lessons Learned from Previous Story

**来源:** [Story 7-5 无障碍设计（WCAG 2.1 AA）](./7-5-accessibility-design-wcag.md)（并综合 Story 7-2 / 7-3 / 7-4）

**关键学习/Key Learnings:**
- **OpenAPI 对账防坑（R1-07 / R2-12 / R4-01 / R4-11 / CR1-13 / CR1-30）**：`servers[0].url` 已含 `/api/v1` 故 `paths:` 键不带前缀；不增顶层 `tags:` 块；禁 `nullable: true`；错误响应为内联对象仅 schema `$ref` 指向 `DomainErrorResponse`；`create_app()` 装配期急切 `resolve("auth_service")`（`JWT_SECRET_KEY` ≥32 字符）；类/模块级夹具禁注入 function-scope `monkeypatch`（`ScopeMismatch`），须手工 `pytest.MonkeyPatch()` + `try/yield/finally: mp.undo()`；严禁 `clear_singleton()` 全量清空。
- **Task 0 防死锁写法**：Task 0 编写的契约/验收测试对未建模块一律 `importlib.import_module()` 字符串延迟加载，文件顶层零 `from src.<未建模块>`（防 pre-commit `mypy` 与收集崩溃）；跨 Task 契约按 Task 分段「红补 → 转绿」；装配工厂仅在依赖落地后追加。
- **Pydantic 2 请求模型四原则**：`extra="forbid"`、字段级 `Strict*`、禁模型级 `strict=True`、不在请求模型上抢跑领域校验、提取数据用默认 `mode="python"`（本 Story 零新增请求模型，仅在 schema 漂移对齐时作为「运行时形态即事实」的依据）。
- **验收测试范式**：显式 `@scenario` 绑定 + `test_feature_scenarios_all_bound()`；取消全局 `Background` 探活；精准服务 marker；禁 `unittest.mock`；`httpx.AsyncClient(transport=ASGITransport(...))`；500 探针 `raise_app_exceptions=False`；CLI 仅经 `create_cli_app` + `CliRunner` 并在 `finally` 恢复事件循环；收尾清单双向对账 + 子进程 `--collect-only`。
- **定向端口隔离与限流键清理**：16 个受 env/连接池/计数影响的 SINGLETON 定向暂存/恢复（`resolver._instances.pop`），仅关闭本场景新建的连接池；限流键经 `build_key("gateway_ratelimit", f"{tier}:{identity}")` 清理；`_fresh_peer()` 用 `uuid4().int` 生成 `198.18.x.y`。
- **CLI 启动路径零重导入**：控制器/命令模块顶层纯标准库 + `TYPE_CHECKING`；双子进程 `sys.modules` 守卫；禁调 `main_cli.main()`（`7-4-DF1`）。
- **门禁复核口径**：`ruff check --no-cache` 与 `mypy --no-incremental src/ tests/` 复核，防本地增量缓存假绿；变异实证须磁盘备份 + `try/finally` 自愈还原。
- **共享表断言带场景身份**：零/负向计数断言必须带归属键（`7-4-DF7` 教训）；性能阈值乘 `SISYS_TEST_PARALLELISM`。

**应用到本故事/Applied to This Story:**
- [ ] 全部 OpenAPI 规范编辑与对账器严格遵循上述路径键 / `tags` / `nullable` / 错误响应 / JWT / 夹具作用域口径（AC-1 / AC-2 / BDD 实现约束）
- [ ] Task 0 全部测试骨架采用 `importlib` 延迟加载与分段红补转绿（Subtask 0.3–0.7）
- [ ] 验收 `.feature` / `.py` 严格取用户指定模板之形、弃其瑕（`pass` 占位、漏绑场景、全局 `Background`），采用 7-5 最新范式（33 场景 + 全量绑定对账）
- [ ] Schemathesis 夹具沿用定向端口隔离 + 限流放宽 + `uuid4` 对端地址；CLI 两模块执行轻量导入纪律

---

## 🤖 开发代理记录 Dev Agent Record

### 使用模型 Agent Model Used

| 配置项 | 值 |
|--------|-----|
| **Model** | Claude Fable 5 (glm-5.4[1m]) |
| **Version** | create-story workflow v6.3.0（BMM Module Version 6.3.0，template v2.9.0） |
| **Execution Date** | 2026-12-14（立项：5 路并行多视角调研 + 关键事实独立核验 + 实证探针） |

### 调试日志引用 Debug Log References

| 配置项 | 路径 |
|--------|------|
| **Workflow Config** | `_bmad/bmm/config.yaml` |
| **Workflow** | `.claude/skills/bmad-create-story/workflow.md` |
| **Instructions** | `.claude/skills/bmad-create-story/discover-inputs.md`, `.claude/skills/bmad-create-story/checklist.md` |
| **Template** | `.claude/skills/bmad-create-story/template.md`（→ `docs/developer/story-template.md`） |
| **Epic 配置** | `_bmad-output/planning-artifacts/epics_v1.0.md`（Story 7.6：`epics_v1.0.md:2843-2904`） |
| **PRD** | `_bmad-output/planning-artifacts/prd.md`（`NFR-INT-01` `:2518`、`NFR-INT-05` `:2522`、契约测试方法 `:2526`、`NFR-IF-05` `:2557`） |
| **架构文档** | `docs/architecture/architecture.md`、`docs/architecture/interface-design.md`（§14 `:1773-1805`）、`docs/architecture/sisys-test-system-design.md`（§6.3 / §9.4）、`docs/architecture/sisys-port-management-design.md`、`docs/architecture/sisys-uni-exception-design.md` |
| **前一个 Story** | `_bmad-output/implementation-artifacts/stories/7-5-accessibility-design-wcag.md` |
| **Sprint 状态与留项台账** | `_bmad-output/implementation-artifacts/sprint-status.yaml`, `_bmad-output/implementation-artifacts/deferred-work.md` |

**立项实证记录（2026-12-14，`poetry run python -c` / 只读命令实测）：**

| 实证项 | 结论 |
|---|---|
| 运行时规范规模 | `create_app().openapi()`：61 路径 / 72 操作（20 个已挂载路由文件）/ 110 schema；`title` 缺省 `"FastAPI"`；安全方案 `OAuth2PasswordBearer`；60 处自动 `422` |
| 静态规范规模 | `docs/api/openapi.yaml`：4,943 行，51 路径 / 59 操作 / 100 schema；`grep -c "nullable: true"` = 42；`ErrorResponse` 引用 71 处；`DomainErrorResponse` 引用 24 处；无顶层 `tags:` |
| 双向差异 | 共有操作 44；运行时独有 28；静态独有 15；共有 schema 77 个中 21 个属性或 `required` 漂移 |
| `openapi-spec-validator 0.7.2` | 对静态与运行时文档 `validate()` 均 0 错误（结构校验不覆盖 `nullable` 语义与路径模板一致性——故须 L1–L8） |
| `schemathesis 3.39.16` | 默认加载 OAS 3.1 → `SchemaError`；`OPEN_API_3_1.enable()` 后 `from_path(docs/api/openapi.yaml, validate_schema=True)` 59 操作、`from_asgi("/openapi.json", app=create_app(), validate_schema=True)` 72 操作均成功；仓内零 import |
| 类型支持 | `schemathesis` / `openapi_spec_validator` / `referencing` / `hypothesis` 自带 `py.typed`；`jsonschema 4.26.0` 无 `py.typed`（仓内存根 `stubs/jsonschema/__init__.pyi` 88 行） |
| 依赖安装边界 | `deploy/docker/dockerfile.app:39` 为全组安装（`poetry install --no-interaction --no-ansi`）；`schemathesis` / `openapi-spec-validator` / `jsonschema` 现位于 dev 组（`pyproject.toml:140-142`） |
| 工具链缺陷 | `.pre-commit-config.yaml:159` 与 `Makefile:105` 指向不存在的 `openapi/openapi.yaml`；`.pre-commit-config.yaml:168` 与 `Makefile:318` 指向不存在的 `tests/features/`；`Makefile:110` 的 `schemathesis run` 缺 `--experimental=openapi-3.1`；`scripts/tools/validate_schemas.py:17` `project_root` 指向 `scripts/`（虚绿）且 `:53` 要求领域事件含 Pydantic；`tests/unit/architecture/test_sqlalchemy_architecture.py:62` 路径不存在（虚绿） |
| 领域事件 | 53 个 `DomainEvent` 子类；仅 `import src.domain.events` 时注册 47（缺 `saga_events` / `sandbox_events` / `tool_chain_events` / `tool_schema_events`）；`base.py:387-411` `list`/`dict` 分支不可达；通道映射 56 键两侧全等 |
| SAP | `SAPMessage` 15 字段、无 `protocol_version`；`interface-design.md:1783` 要求消息头 `protocol_version` 向后兼容 1 个版本；绊线 `test_message.py:63-68` |
| Alembic / ORM | 迁移 21 版本（`001`–`021`）单线性链；ORM 元数据 29 表 vs 迁移 28 表；`BrandTemplateModel` 未导入；memory 三表无迁移；`OutboxModel` 缺两索引声明 |
| 异常码位 | 148 个异常类；`sap: (460, 469)` 已占 460–462；`510–519` 已由 Story 7-5 预留 `accessibility`（未登记于 `_code_ranges.py`） |

### 完成清单 Completion Notes List

- [x] 故事需求从 `epics_v1.0.md` 提取并交叉核验 `prd.md`（NFR-INT-01 / NFR-INT-05 / NFR-IF-05）
- [x] 架构约束从 `architecture.md` / `interface-design.md` / `sisys-test-system-design.md` / `sisys-port-management-design.md` / `.importlinter` 与现有代码（5 路并行多视角调研 + 关键事实独立复核）提取
- [x] AC 与架构/规划五维一致性校验表（依据 `docs/developer/story-ac-consistency-check.md`）已完成并落表
- [x] 关键技术事实（Schemathesis 3.1 开关与 API 签名、`openapi-spec-validator` 校验行为、`nullable` 在 2020-12 下失效、FastAPI 默认 OpenAPI 形态、Alembic 版本链与 ORM 漂移、事件注册缺口、SAP 绊线、工具链缺陷）均经独立运行与源码核验
- [x] 八项立项分歧（D-1 ~ D-8）已于 2026-12-14 经用户明确裁定全部按推荐方案执行并落档「用户裁定」（升版 v1.1.0）
- [x] 前一个故事（Story 7-5）与 Epic 7 学习经验整合完成
- [x] SDD+TDD 融合开发要求、R1–R4 端口清单与方法契约、25 类变更归级表、L1–L8、网关错误响应挂载策略、异常契约、API/CLI 契约、链路接线断言清单、治理表（OD-1~OD-12 + 留项核对 + 五维校验 + 范围边界 + 回归面 + 文档同步 + 33 场景 BDD 规划）定义完成
- [x] 状态设置为 `ready-for-dev`

### 文件清单 File List

> **收尾对账规则（AC-9）**：新增项须存在于磁盘且不在立项基线提交（`6d30034a`）中；修改项须存在于磁盘且出现在 `git diff --name-only 6d30034a..HEAD` 中——**最终零改动的文件须在收尾时从清单移除**，保证清单与实际变更双向一致。

**创建的文件/Created Files (Create Story):**
- `_bmad-output/implementation-artifacts/stories/7-6-api-contract-testing-openapi.md`

**同步更新的台账/Updated Tracking Files (Create Story / Docs Review):**
- `_bmad-output/implementation-artifacts/sprint-status.yaml`
- `_bmad-output/implementation-artifacts/deferred-work.md`

**待创建源码、迁移与规范基线/To Be Created Source, Migration & Spec (Dev Story 实施 — 18 项):**
- `deploy/postgresql/alembic/versions/022_memory_tables.py` - memory 三表迁移
- `docs/api/openapi-embedding.yaml` - 嵌入微服务 OpenAPI 3.1 规范（自主规范拆分）
- `docs/api/baselines/openapi-v0.1.0.yaml` - 首版冻结基线
- `src/domain/value_objects/api_contract.py` - 契约值对象与单一真源常量
- `src/domain/services/openapi_compatibility.py` - 向后兼容判定引擎（25 类归级）
- `src/domain/services/openapi_spec_linter.py` - 规范纯净度 linter（L1–L8）
- `src/domain/ports/openapi_spec_loader.py` - R1 规范加载端口
- `src/domain/ports/openapi_spec_validator.py` - R1 规范校验端口
- `src/application/ports/api_contract.py` - R2 契约服务端口与冻结 DTO
- `src/application/services/api_contract_service.py` - 契约治理编排
- `src/infrastructure/contracts/__init__.py` - 基础设施契约包导出
- `src/infrastructure/contracts/yaml_spec_loader.py` - R3 YAML/JSON 规范加载器
- `src/infrastructure/contracts/openapi_spec_validator_adapter.py` - R3 OpenAPI 3.1 结构校验适配器
- `src/infrastructure/config/api_contract.py` - 3 个端口 `build_*(resolver)` 装配工厂
- `src/interfaces/api/openapi_schema.py` - 运行时 OpenAPI 集中生成器
- `src/interfaces/api/request_id.py` - `X-Request-ID` 共享清洗函数
- `src/interfaces/cli/controllers/contract_controller.py` - CLI 契约治理轻量控制器
- `src/interfaces/cli/commands/contract_commands.py` - CLI `sisys contract` 命令组

**待修改既有源码、配置与工具脚本/To Be Modified Source, Config & Tooling (Dev Story 实施 — 45 项):**
- `src/composition_root.py` - 注册 3 个契约治理端口
- `src/domain/events/__init__.py` - 补 4 个事件模块导入与 `__all__` 导出
- `src/domain/events/base.py` - `_deserialize_value` 分支修正
- `src/domain/exceptions/sap_exceptions.py` - 新增 `SAPProtocolVersionError`（EXCEPTION_463）
- `src/domain/exceptions/_code_ranges.py` - 登记子域归属
- `src/domain/exceptions/__init__.py` - 导出新异常
- `src/infrastructure/storage/postgresql/models/__init__.py` - 修复导出与重复条目
- `src/infrastructure/storage/postgresql/models/outbox.py` - 补两个索引声明
- `src/interfaces/sap/types.py` - 协议版本常量与 `check_protocol_version`
- `src/interfaces/sap/message.py` - `protocol_version` 字段
- `src/interfaces/sap/bus.py` - `deserialize` 协议版本校验
- `src/interfaces/sap/__init__.py` - 导出新符号
- `src/interfaces/api/shared_models.py` - `DomainErrorResponse` 模型族；`ErrorResponse` 退役
- `src/interfaces/api/exception_handlers.py` - 复用共享清洗函数；注册 463 映射
- `src/interfaces/api/middleware/api_gateway.py` - 500 兜底体与头补全
- `src/interfaces/api/middleware/exception_context.py` - `X-Request-ID` 清洗
- `src/interfaces/api/accessibility.py` - 路由契约对齐（`operation_id` 已声明；按零漂移门禁结果复核）
- `src/interfaces/api/agents.py` - 路由契约对齐（`operation_id` / `responses=`）
- `src/interfaces/api/archive_query.py` - 路由契约对齐
- `src/interfaces/api/audit.py` - 路由契约对齐；类名碰撞消歧
- `src/interfaces/api/auth.py` - 路由契约对齐；`ErrorResponse` 引用迁移；`/roles` 族 `tags`
- `src/interfaces/api/checkpoints.py` - 路由契约对齐
- `src/interfaces/api/crawler.py` - 路由契约对齐
- `src/interfaces/api/document_upload.py` - 路由契约对齐
- `src/interfaces/api/documents.py` - 路由契约对齐
- `src/interfaces/api/domain_dictionary.py` - 路由契约对齐
- `src/interfaces/api/equilibrium_security.py` - `ErrorResponse` 引用迁移（未挂载路由，仅模型引用同步）
- `src/interfaces/api/health_dashboard.py` - 路由契约对齐
- `src/interfaces/api/monitoring.py` - 路由契约对齐（`text/plain`）
- `src/interfaces/api/plans.py` - 路由契约对齐
- `src/interfaces/api/relevance_evaluation.py` - 路由契约对齐
- `src/interfaces/api/strategic_archive.py` - 路由契约对齐；类名碰撞消歧
- `src/interfaces/api/summary.py` - 路由契约对齐
- `src/interfaces/api/system.py` - 路由契约对齐
- `src/interfaces/api/tool_execution.py` - 路由契约对齐
- `src/interfaces/api/tools.py` - 路由契约对齐
- `src/interfaces/api/traceability.py` - 路由契约对齐
- `src/entrypoints/api_app.py` - 挂接 `build_openapi_schema`
- `src/interfaces/cli/main.py` - 九模块挂载与 `_APP_HELP` 文案
- `pyproject.toml` - `openapi-spec-validator` 迁入主依赖组
- `poetry.lock` - 依赖组迁移后的锁文件
- `.pre-commit-config.yaml` - 三个 push 钩子路径与语义修复
- `Makefile` - `validate-openapi` / `validate-contracts` / `test-bdd` 修复与 `test-contracts` 新增
- `scripts/tools/validate_schemas.py` - 重写为经 R2 端口的真实校验
- `scripts/check_coverage_gates.py` - `src/interfaces` 档位（先测后定）

**待修改既有文档/To Be Modified Docs (Dev Story 实施 — 5 项):**
- `docs/api/openapi.yaml` - 全量治理（纯净度 / 28 操作补齐 / schema 对齐 / `operationId` / 错误响应 / 兼容策略段）
- `docs/architecture/architecture.md` - 项目结构树与模块注记（CRLF）
- `docs/architecture/interface-design.md` - §4.3 / §7.4 / §8.2 / §14.1 / §14.3（CRLF）
- `docs/architecture/sisys-uni-exception-design.md` - §3.3.2 / §3.7 登记 463（CRLF）
- `docs/architecture/sisys-test-system-design.md` - §6.3 / §9.4 契约测试与钩子口径

**待创建测试文件/To Be Created Tests (Dev Story 实施 — 25 项：23 个 `.py` + 1 个 `.py` 辅助 + 1 个 `.feature`):**
- `tests/contracts/_openapi_reconcile.py` - yaml ↔ runtime 共享对账器（非测试辅助模块）
- `tests/contracts/test_port_contract_api_contract.py` - 端口契约与接线测试
- `tests/contracts/test_api_contract_openapi_conformance.py` - AC-1 静态规范纯净度与结构门禁
- `tests/contracts/test_api_contract_openapi_runtime_drift.py` - AC-2 运行时零漂移门禁
- `tests/contracts/test_api_contract_openapi_runtime.py` - AC-3 Schemathesis 匿名层
- `tests/contracts/test_api_contract_openapi_runtime_auth.py` - AC-3 Schemathesis 认证层与行为一致性
- `tests/contracts/test_api_contract_compatibility.py` - AC-4 向后兼容门禁
- `tests/contracts/test_sap_contract_message.py` - AC-5 SAP 消息契约
- `tests/contracts/test_event_contract_registry.py` - AC-6 领域事件契约
- `tests/contracts/test_database_contract_alembic.py` - AC-7 数据库契约
- `tests/unit/domain/value_objects/test_api_contract.py` - 契约值对象单测
- `tests/unit/domain/services/test_openapi_compatibility.py` - 兼容性引擎单测
- `tests/unit/domain/services/test_openapi_spec_linter.py` - linter 单测
- `tests/unit/domain/ports/test_openapi_spec_ports.py` - R1 端口契约单测
- `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py` - R3 加载器与适配器单测
- `tests/unit/infrastructure/config/test_api_contract_wiring.py` - 装配工厂单测
- `tests/unit/application/services/test_api_contract_service.py` - 应用服务单测
- `tests/unit/interfaces/api/test_openapi_schema.py` - 运行时 OpenAPI 生成器单测
- `tests/unit/interfaces/api/test_request_id.py` - `X-Request-ID` 清洗单测
- `tests/unit/interfaces/sap/test_protocol_version.py` - SAP 协议版本单测
- `tests/unit/interfaces/cli/test_contract_commands.py` - CLI 命令与启动轻量守卫单测
- `tests/integration/test_integration_api_contract.py` - 真实服务集成与性能/并发测试
- `tests/unit/architecture/test_arch_api_contract.py` - SDD 架构、接线清单与工具链真实性验证
- `tests/acceptance/test_acceptance_api_contract.feature` - Gherkin 中文验收场景（33 条）
- `tests/acceptance/test_acceptance_api_contract.py` - 显式 `@scenario` BDD 步骤实现与收尾清单对账

**待修改既有测试文件/To Be Modified Tests (Dev Story 实施 — 21 项):**
- `tests/contracts/test_api_contract_api_gateway.py` - `ErrorResponse` 退役改写与逐操作错误响应完备性
- `tests/contracts/test_api_contract_rbac.py` - 路径模板修正、`DomainErrorResponse`、单一 `Bearer`、`tags`
- `tests/contracts/test_api_contract_embedding.py` - 改读嵌入规范；`validate` 接口；重组承载类
- `tests/contracts/test_api_contract_relevance_evaluation.py` - 路径键去前缀；`validate` 接口
- `tests/contracts/test_api_contract_layered_retrieval.py` - 路径键去前缀；`validate` 接口；待实现标记
- `tests/contracts/test_api_contract_summary.py` - 路径键去前缀；`validate` 接口
- `tests/contracts/test_api_contract_health_dashboard.py` - 未文档化路径集合清空；`Bearer`
- `tests/contracts/test_api_contract_rest_api.py` - 嵌入契约迁移、对账域与安全方案口径
- `tests/contracts/test_api_contract_equilibrium.py` - 待实现标记断言与误引 schema 同步
- `tests/contracts/test_api_contract_document_version.py` - 死契约删除同步
- `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` - 500 兜底体断言改写
- `tests/unit/interfaces/api/test_exception_handlers.py` - `expected_types` 增补；清洗函数引用迁移
- `tests/unit/interfaces/api/test_equilibrium_security.py` - `ErrorResponse` 引用迁移同步
- `tests/unit/interfaces/sap/test_message.py` - 字段绊线 15 → 16
- `tests/unit/interfaces/sap/test_bus.py` - wire 往返含 `protocol_version`
- `tests/acceptance/test_acceptance_sap_protocol.py` - 字段数文案同步
- `tests/acceptance/test_acceptance_sap_protocol.feature` - 字段数文案同步
- `tests/unit/architecture/test_arch_sap_protocol.py` - SAP 异常定义点参数化扩为四类
- `tests/unit/architecture/test_sqlalchemy_architecture.py` - 迁移脚本语法测试路径修正
- `tests/unit/domain/exceptions/test_sap_exceptions.py` - 463 构造 / `to_dict` / `context` 测试
- `tests/unit/domain/exceptions/test_code_ranges.py` - `sap` 子域范围与登记扩为四类

---

## 📊 故事详情 Story Details

| 配置项 | 值 |
|--------|-----|
| **Story ID** | 7.6 |
| **Story Key** | 7-6-api-contract-testing-openapi |
| **File** | `_bmad-output/implementation-artifacts/stories/7-6-api-contract-testing-openapi.md` |
| **Status** | `backlog` → `ready-for-dev` → `in-progress` → `done` |
| **Epic** | Epic 7: 多触点用户界面与 API 集成 |
| **价值组** | 多触点操作与监控能力 |
| **优先级** | P1-6（NFR Story，依赖 Story 7.2） |
| **覆盖 FR** | NFR-INT-05（SAP 协议兼容性）+ NFR-INT-01（OpenAPI 3.1 规范）+ NFR-IF-05（OpenAPI 3.1 契约测试通过率 100%） |

### 完成总结 Completion Summary

1. [x] All tasks defined 所有任务定义完成（Task 0 ~ Task 14，90 个 Subtask）
2. [x] All acceptance criteria specified 所有验收标准已定义（AC-1 ~ AC-9）
3. [x] Architecture constraints extracted 架构约束已提取
4. [x] Previous story learnings integrated 前一个故事学习经验已整合
5. [x] Sprint status synced to `ready-for-dev`（已同步 `_bmad-output/implementation-artifacts/sprint-status.yaml`）

### 🔧 文档审查修复 Docs Review Fixes [文档审查/修订必选]

> 如本 Story 经过 `bmad-review-adversarial-general` 审查，在此记录所有对故事文件的修复项。

| # | 问题 | 严重度 | 修复方案 |
|---|------|--------|----------|
| — | （待文档审查） | — | — |

---

### 🔍 代码审查发现 Review Findings [代码审查/修正必选]

**审查日期:** （待代码审查）

**审查模式:** full（Blind Hunter + Edge Case Hunter + Acceptance Auditor）

#### 需决策 Decision Needed

- [ ] （待代码审查）

#### 已修复 Patch

- [ ] （待代码审查）

#### 已推迟 Defer

- [ ] （待代码审查）

---

### 下一步 Next Steps

- [x] 用户裁定 D-1 ~ D-8 并落档（2026-12-14 全部采纳推荐方案，升版 v1.1.0）
- [ ] 运行文档审查（建议五轮收敛：对抗审查 + 边界审查 + 验收审计）
- [x] Story created with `ready-for-dev` status
- [ ] 运行 `dev-story` 开始实施
- [ ] 运行 `code-review` 进行代码审查
- [ ] 运行 `/bmad:tea:automate` 生成测试（可选）

---

## 📚 模板使用说明 Template Usage Guide

### 快速开始

1. 复制本模板到新文件
2. 替换所有 `[占位符]` 为实际内容
3. 根据 Story 类型调整覆盖率要求（见下表）
4. 确保 Task 0（SDD 规范定义）为必选前置
5. 每个 Task 包含自己的 TDD 循环（🔴红/🟢绿/🔄重构）
6. 填写 AC→Task→Subtask 追溯矩阵

### 适用场景与层类型对应关系

本模板适用于所有 Story 创建。根据六边形架构约束和 prd.md NFR 测试覆盖计划，Story 按层类型分类，每层有不同的测试要求：

| 层类型 | Story 类型 | 覆盖率要求 | 测试重点 | 示例 |
|--------|-----------|-----------|---------|------|
| **领域层 (Domain)** | 领域层 Story | ≥90% | 实体创建/状态转换/领域事件/不变量验证 | Story 1.1: 六边形架构骨架 |
| **应用层 (Application)** | 应用层 Story | ≥85% | 用例逻辑/命令处理/查询处理/事务管理 | Story 2.1: 用户注册用例 |
| **接口层 (Interfaces)** | 接口层 Story | ≥85% | API 路由/请求响应验证/事件监听/错误处理 | Story 3.1: REST API |
| **基础设施层 (Infrastructure)** | 基础设施层 Story | ≥75% | 连接测试/CRUD 操作/外部适配器/性能基准 | Story 1.4: Redis 缓存层 |
| **安全层 (Security)** | 安全层 Story | ≥85% | 认证/授权/RBAC/审计日志/渗透测试 | Story 1.9: RBAC 权限控制 |
| **架构层 (Architecture)** | 架构层 Story | ≥85% | 核心机制 (UDMR/EIP)/路由决策/多 Agent 协作 | Story 1.13: 统一动态模型路由 |
| **契约层 (Contract，本 Story)** | 契约治理 Story | ≥90%（domain）/ ≥85%（application、interfaces）/ ≥75%（infrastructure） | 规范纯净度/运行时零漂移/属性测试/跨版本兼容/四类契约（API、SAP、事件、数据库） | Story 7.6: API 契约测试（OpenAPI 3.1） |

> **注意：**
> 1. **层编号规则** — Story 0.x 为基础设施准备，Story 1.x 为领域层与安全/架构机制，Story 2.x 为应用层，Story 3.x 为接口层
> 2. **覆盖率要求** 源自 epics_v1.0.md CI/CD 质量门禁：整体≥80%，领域层≥90%，应用层≥85%，基础设施层≥75%
> 3. **骨架 Story 覆盖率豁免** — 架构骨架 Story 临时降低覆盖率要求（整体≥30%，对应层≥50%），从下一个非骨架 Story 恢复（本 Story 不适用）
> 4. **循环依赖检测** — 统一使用 ruff/isort，不引入 pylint 等额外工具

### TDD 循环编写指南

每个 Task 的 TDD 循环应按以下模式编写：

```markdown
#### TDD 循环 [A]：[组件名称]

| 阶段 | 动作 |
|------|------|
| 🔴 红 | 编写 `test_[component].py`（[具体测试场景]） |
| 🟢 绿 | 实现 `[Component]` 类/函数最小代码 |
| 🟡 变异 | 突变注入-还原实证 |
| 🔄 重构 | 优化代码，运行 `ruff` + `mypy` |
```

**红阶段检查点：**
- 测试在实现之前编写
- 运行 `pytest` 确认测试失败
- 失败原因符合预期（如 `ModuleNotFoundError` 因为类还不存在）

**绿阶段检查点：**
- 只编写让测试通过的代码
- 不追求完美，先跑通流程

**重构阶段检查点：**
- 保持测试通过的前提下优化
- 应用设计模式/架构原则
- 运行 `ruff check` + `mypy` 确认代码质量

### 相关文档 Related Documents

| 文档 | 说明 |
|------|------|
| [SDD+TDD 融合开发模式指南](./sdd-tdd-fusion-guide.md) | 开发模式详细说明与各层测试模板 |
| [预提交 Hooks 规范](./pre-commit-hooks.md) | 代码质量保障 |
| [架构设计文档](../../../docs/architecture/architecture.md) | 六边形架构详细说明 |
| [接口设计文档](../../../docs/architecture/interface-design.md) | §14 接口版本管理与兼容性、§14.3 契约测试 |
| [测试体系设计](../../../docs/architecture/sisys-test-system-design.md) | §6.3 契约测试、§9.4 预提交钩子、§10 质量门禁 |
| [统一异常设计](../../../docs/architecture/sisys-uni-exception-design.md) | §3.3 编码分配、§3.12 异常注册检查清单 |

---

**故事版本/Story Version:** v1.1.0
**创建日期/Created:** 2026-12-14
**最后更新/Last Updated:** 2026-12-14
**更新说明/Description:**
- v1.1.0: 落档 2026-12-14 用户裁定（D-1 ~ D-8 全部采纳推荐方案执行），同步更新 OD-7/OD-9、完成清单、sprint-status.yaml 与 deferred-work.md
- v0.1.0: 创建故事文件（立项摆清八项分歧 D-1 ~ D-8，状态流转 ready-for-dev）
