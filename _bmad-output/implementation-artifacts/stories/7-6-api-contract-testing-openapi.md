# Story 7.6: API 契约测试（OpenAPI 3.1）

**Status:** `review`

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
- **清偿跨 Story 指名归宿的存量漂移**：Story 7-2/7-3/7-4/7-5 已把「OpenAPI 3.1 全面治理与系统化契约测试」明确归口本 Story（`7-2-DF7` / `7-2-DF15②` / `7-2-DF28` / `7-3-OD-5` / `7-4-OD-25` / `7-5-OD-6` / `7-5-DF1` / `7-5-DF2`）。立项实测：手工维护的 `docs/api/openapi.yaml`（51 路径 / 59 操作）与运行时 `create_app().openapi()`（61 路径 / 72 操作）仅 44 个操作重合——28 个运行时操作零契约、15 个静态操作无运行时实现、41 处 OpenAPI 3.0 废弃语法 `nullable: true`、71 处遗留 `ErrorResponse`（`{detail}`）引用与真实统一错误体不符、38/59 个操作缺 `operationId`；`schemathesis 3.39.16` 已安装于 dev 组却全仓零调用。
- **在 Epic 7 中的承上启下定位**：7-2（REST）/7-3（网关）/7-4（仪表盘）/7-5（无障碍）已交付全部端点，本 Story 是 Epic 7 收口前的「契约定版」Story——冻结首版 API 基线 `v0.1.0`，使 7-7（API E2E）与 7-8（骨架屏）在确定的契约之上开发。

### 用户裁定（2026-12-14 立项裁定 D-1 ~ D-8；2026-12-17 追认审查新增六类）

> 本 Story 立项前就八项范围分歧摆清实测事实与代价，**2026-12-14 经用户明确裁定：D-1 至 D-8 全部采纳推荐方案执行**（无改判），所有后续 AC、任务、追溯矩阵与偏离声明均严格以此为准。
> **文档审查新增收敛范围说明（2026-12-17 经用户确认追认，纳入本 Story 实施范围）**：Round 1–3 代码实证发现六类阻断契约闭环的既有实现细节，已按最小爆炸半径纳入本 Story 规范——① `src/interfaces/api/auth.py` 5 个 `/roles/{role_id}*` 端点裸调 `UUID(role_id)` 抛未捕获 `ValueError` 返回 500、`DELETE /roles/{role_id}` 装饰器错标 `403`（实为 `422`）并漏 `409` → 经模块私有 `_parse_role_id` 转为 `ValidationError(201)`（400）并修正装饰器（保留 `create_auth_router` 单工厂与 `role_id: str` 及 admin 403 优先序）；② 认证层 Positive fuzz 暴露 4 处输入上界/幂等 500 雷区 → `auth.py` 角色请求模型字段长度对齐 DB `VARCHAR(50)`/`VARCHAR(200)` + `role_repository.py:188` `dict.fromkeys()` 保序去重、`audit.py:113` `ArchiveRequest.older_than_days: StrictInt = Field(default=30, ge=1, le=36500)`（同治 `timedelta` 500 与 `bool→int` 漏网）、`domain_dictionary.py:59,370` `version` 加 PG `INT4` 上限、`strategic_archive.py:209` `offset` 加 `le=1_000_000`、`document_upload.py:182,238` `NamedTemporaryFile` 仅取安全扩展名；③ `tools.py:63` `ToolVersionResponse.status: str` 收窄为四态 `Literal["pending", "canary", "stable", "deprecated"]`（对齐领域 `ToolVersionStatus` 与静态契约，保护 `test_api_contract_tools.py:105` 零修改）及 3 个检索路由（`summary.py` / `relevance_evaluation.py` / `traceability.py`）移除 `nonlocal` 永久闭包缓存（消除跨测试脏事件循环与 `auth_service` 固化）；④ 18 张存量表 ORM 与已合入迁移 `001`–`021` 存在历史索引/约束/类型漂移，严守「禁改 `001`–`021`」与 D-5 范围，改为「表/列名/可空性零容忍 + 新表/修表零差异 + 18 表历史漂移精确冻结基线（只减不增）」并将清偿归宿登记于 `deferred-work.md`（`7-6-DF1`）；⑤ Round 3 实证新增：4 个布尔字段收紧 `StrictBool`（实测 Negative 漏网 5/10000 与 3/10000）、7 处 UUID 语义的 `str` 参数补 `format: uuid` 注解、`GET /plans/{plan_id}/trace` 的 `depth` 加 `ge=1, le=4`、`AssignPermissionRequest.permissions` 对齐元素上限、`monitoring.py` 与嵌入服务 `embedding_api_server.py` 补 `operation_id` 与错误响应声明（`operation_id` 与声明为零行为变更；`StrictBool`/边界上限属请求校验收紧——仅越界或非法输入由宽容强转或 200 改为 400，合法输入零变更）；⑥ 死声明移除（纯契约纠错，零行为变更）：`POST /auth/login` 的 `423`（`AuthServiceImpl` 全路径无 `context.locked`，生产不可达）与 `POST /search/evaluate` 的 `422`（端口契约不抛阻断异常），账户锁定 423 语义缺口登记 `7-6-DF4`。

| 编号 | 裁定项 | 实测事实与代价 | 裁定结论（2026-12-14 用户确认） |
|---|---|---|---|
| **D-1** | 存量 OpenAPI 漂移是否**全量**纳入本 Story 收口 | 28 个运行时操作零契约（战略档案 6 / 文档上传 6 / 领域词典 8 / 爬虫 4 / 检索溯源 2 / 系统指标 1 / 角色撤销权限 1）、15 个静态独有操作、21 个共有 schema 属性漂移、41 处 `nullable: true`、38 个操作缺 `operationId`、3 条路径双 `/api/v1` 前缀、1 条非法路径模板。全量收口意味 `docs/api/openapi.yaml` 由 4,943 行增至约 9,000 行量级，并需同步修订约 12 个既有 `test_api_contract_*.py` | **全量纳入**——本 Story 即 7-2/7-3/7-5 明文指名的「契约治理专项」归宿；「100% 符合 OpenAPI 3.1」在漂移未清前不可能成立 |
| **D-2** | 网关全局错误响应是否**逐操作内联挂载**（取代 7-3 OD-5「不逐操作挂引用」） | Schemathesis `status_code_conformance` 以操作级 `responses` 为准：未声明的 401/403/400/429/413/411 一旦实际出现即判不符合。7-3 OD-5 当初选择不逐操作挂载的理由是「60 个受保护操作逐一改写收益低且扰动既有对账用例」 | **逐操作内联挂载**——静态侧以 YAML 锚点/别名保持 DRY（加载后即内联对象，不违反 `test_api_contract_api_gateway.py` 的「禁止操作级 `$ref` 指向 `components.responses`」规则），运行时侧由集中生成器基于领域 `GatewayRouteTable` 单一真源注入 |
| **D-3** | 运行时 `/openapi.json` 是否**真实化**（清偿 `7-2-DF15②`） | 运行时默认生成 `title="FastAPI"`、无 `servers`、全部操作自动声明 `422 HTTPValidationError`（请求校验真实行为是 400 + `DomainErrorResponse`）、安全方案为 `OAuth2PasswordBearer`（静态为 `OAuth2`/`Bearer`）、运行时缺 `DomainErrorResponse` 模型 | **纳入**——集中生成器 `src/interfaces/api/openapi_schema.py` 统一修正（精准剥离 `HTTPValidationError` 422、保留显式业务 422），零漂移门禁才有对账基础 |
| **D-4** | `7-5-DF1`（网关独立 500 兜底缺 `error.context`）与 `7-5-DF2`/`7-3-DF30`（全局中间件未清洗 `X-Request-ID`）是否纳入 | 两条留项的触发条件均明文为「Story 7.6 API 契约治理」；`X-Request-ID` 清洗属**对客户端可见的行为变更**（规范描述由「原样回显」改为「清洗后回显」） | **纳入**——统一错误体与追踪头一致性是 `response_schema_conformance` 与错误体契约闭合的前提；行为变更经 **OD-9** 显式声明 |
| **D-5** | 数据库契约对账暴露的存量缺口是否纳入（`BrandTemplateModel` 漏导出 / memory 三表无迁移 / `OutboxModel` 索引声明 / `saga_instance` 原生 SQL） | `pg_registry.metadata` 29 表（导入 `BrandTemplateModel` 后 30 表）vs 迁移 28 表：`brand_templates` 模型存在但未导入；`memory_metadata`/`memory_change_history`/`memory_group_members` 有 ORM 无迁移（仅靠 `create_all` 兜底）；`7-4-DF4` 索引声明缺失；`saga_instance` 走原生 SQL；另 18 张共有表存在已合入迁移历史索引/约束/类型漂移（见审查新增说明） | **纳入**——漏导出与 `OutboxModel` 索引声明零风险修复；memory 三表**新增**迁移 `022`（禁改已合入迁移 `001`–`021`）；`saga_instance` 进表级白名单，18 张历史表存量索引/约束/类型漂移锁定为只减不增冻结基线并登记 `deferred-work.md` |
| **D-6** | 工具链修复面：pre-commit 三个 push 钩子 / Makefile / `validate_schemas.py` / `check_coverage_gates.py` | `validate-openapi` 钩子与 Makefile 目标指向不存在的 `openapi/openapi.yaml`；`validate-schemas` 脚本 `project_root` 算错导致虚绿且要求领域层含 Pydantic（与硬约束冲突）；`pytest-bdd` 钩子与 `make test-bdd` 指向不存在的 `tests/features/` 且含无效选项 `--bdd-verbose`；`make validate-contracts` 缺 `--experimental=openapi-3.1`；覆盖率门禁脚本缺 `src/interfaces` 档位 | **纳入钩子与脚本缺陷修复**（属既有工具的纠错，非新增 CI 行为）；覆盖率 `src/interfaces ≥85%` 档位采用「先测后定」；**`.gitea/workflows/*.yaml` 零改动**（CI 已在 integration 阶段执行 `tests/contracts`，见 OD-12） |
| **D-7** | Schemathesis 认证层是否**排除** LLM/沙箱依赖操作 | `plans/generate`、`agents/{id}/run`、`tools/{slug}/execute`、`search/evaluate`、`search/summary`、`search/trace`、`checkpoints/recover`、`documents/{id}/parse` 等会触发 LLM 调用或 Docker 沙箱：CI 无 LLM 凭据必然 5xx，且属性测试会产生不可控调用成本 | **显式冻结排除集 + 陈旧条目守卫**——被排除操作仍由 AC-1/AC-2 静态门禁与匿名层（401/400 契约）覆盖（见 OD-8） |
| **D-8** | 是否新增 CLI 命令组 `sisys contract`（九模块） | FR-IF-01 P1「内部工具 100% 有 CLI 入口」；7-4/7-5 均按 R4 交付 CLI 触点；代价是新增 2 个轻量接口模块并守卫启动 P95 < 500ms | **纳入**——`check` / `compat` / `diff` 三条只读诊断命令，模块顶层零重导入 |

---

## ✅ Acceptance Criteria 验收标准

### AC-1: 静态 OpenAPI 3.1 规范治理与纯净度门禁（`docs/api/openapi.yaml` 单一权威真源）

**Given** 手工维护的 OpenAPI 3.1 规范 `docs/api/openapi.yaml`（`servers[0].url` 含 `/api/v1`，故 `paths:` 键不带 `/api/v1` 前缀）及其拆分出的嵌入微服务规范 `docs/api/openapi-embedding.yaml`
**When** 运行静态规范门禁（`openapi-spec-validator 0.7.2` 的 `OpenAPIV31SpecValidator(doc).iter_errors()` 结构校验，以及领域层纯标准库 `OpenApiSpecLinter` 纯净度规则）
**Then** 两份规范均通过 OpenAPI **3.1.0** 结构校验（零错误）；主规范通过全部纯净度规则 L1–L8：Schema Object 零 `nullable`（含 `true`/`false`）、路径键零以非空 `servers` 路径段开头的双前缀、路径模板参数与 `parameters[in: path]` 双向一致且强制 `required: true`、全部操作具备全局唯一的小驼峰 `operationId`（`^[a-z][a-zA-Z0-9]*$`）、**每个**操作（含 11 个 `x-implemented: false` 待实现操作）声明的每个 4xx/5xx 响应**必须含 `content`** 且 `application/json` 响应体引用 `#/components/schemas/DomainErrorResponse`（零遗留 `ErrorResponse` 引用、零操作级 `$ref` 指向 `components.responses`），**唯一非 JSON 例外**以四元组精确冻结 `("GET", "/system/metrics", "500", "text/plain")`——该响应声明 `text/plain` 字符串 schema 且禁止同时声明 JSON 500（任何其它操作出现无 `content` 或非 JSON 的 4xx/5xx 即违规）、零悬空及零外部 `$ref`（按 RFC 6901 解码）、全部操作具备非空 `summary` 或 `description`、`x-implemented` 扩展仅允许取值 `false`（删除现存 `openapi.yaml:1229,1262` 两处 `x-implemented: true` 噪声）；嵌入微服务规范（独立进程，返回原生 FastAPI `{detail}` / 422，不走主应用 `ExceptionHandlers`）以 `enforce_domain_error=False` 通过 L1–L4、L6–L8 及「零遗留 `ErrorResponse` / 零操作级 `components.responses` `$ref`」校验，其拆分带入的 2 处 `nullable: true`（`EmbedResponse.sparse` / `EmbeddingHealthResponse.error`）与 2 个缺失 `operationId`（补 `getEmbeddingHealth` / `createEmbeddings`）随拆分一并治理
**And** 治理后主规范操作集合 = 运行时全部 72 个操作 + 待实现白名单 11 个操作（精确为 **71 路径 / 83 操作**；其中待实现白名单 10 路径 / 11 操作与运行时 61 路径零重合），其中待实现白名单（`x-implemented: false`，统一采用 YAML 路径键口径）精确冻结为：`/security/*` 10 个操作（9 路径）与 `POST /search/layered`（1 路径，对应运行时 `/api/v1/search/layered`）；原静态独有的嵌入微服务 2 个操作移入独立规范、CLI 独有死契约 1 个操作删除、非法模板 `DELETE /roles/{role_id}/permissions` 修正为 `/roles/{role_id}/permissions/{permission}` 并归并入运行时集合

**验证标准/Validation Criteria:**
- [ ] `poetry run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml docs/api/baselines/openapi-v0.1.0.yaml` 退出码 0
- [ ] `tests/contracts/test_api_contract_openapi_conformance.py` 断言主规范：路径数（71）/ 操作数（83）/ schema 数与「治理后目标值」精确相等（冻结进常量，任何后续增删必须同步更新常量——增删即契约变更）
- [ ] 28 个原零契约运行时操作全部登记：`/archive/{entries,entries/{archive_id},archive,staleness-checks,plans/{plan_id}}`、`/documents`、`/documents/batch`、`/documents/chunked/{init,parts,complete}`、`/documents/{document_id}`、`/documents/dictionary/{entries,entries/{term},refresh,snapshots,rollback/{version}}`、`/crawler/{tasks,tasks/{task_id},formats}`、`/search/trace`、`/search/trace/{document_id}`、`/system/metrics`、`/roles/{role_id}/permissions/{permission}`
- [ ] 15 个原静态独有操作全部有明确处置：10 个 `/security/*` 标 `x-implemented: false`（白名单）；`POST /search/layered` 保持 `x-implemented: false`（白名单，YAML 路径键去双前缀）；`GET /health` 与 `POST /v1/embeddings` 移入 `docs/api/openapi-embedding.yaml`；`POST /documents/{document_id}/versions/snapshot` 死契约删除；第 15 项畸形模板 `DELETE /roles/{role_id}/permissions` 修正为 `/roles/{role_id}/permissions/{permission}` 并对齐运行时第 28 个操作
- [ ] 21 个共有 schema 漂移逐一对齐运行时真实形态（以运行时 Pydantic 模型为准，含 `AssignPermissionRequest`、`AuditLogResponse`、`DocumentParseResponse`、`DocumentVersionSnapshotResponse`、`ToolVersionCreate` 的 `required` 集合与字段集）
- [ ] 安全方案统一：仅保留 `Bearer`（`http` / `bearer` / `JWT`），受保护操作（67 个）一律 `security: [{Bearer: []}]`，透传操作（恰 5 个：`POST /auth/login`、`POST /auth/refresh`、`POST /auth/logout`、`GET /system/health`、`GET /system/metrics`）一律 `security: []`；占位 `OAuth2`（`auth.example.com`）方案删除；`POST /search/layered` 残留的 `security: [{OAuth2: []}, {Bearer: []}]` 清理为单一 `Bearer`
- [ ] **静态形态对齐清单（以运行时为真源）**：① 15 个可选 query 参数写为可空 `type: [T, "null"]`（`GET /audit/logs` 5 个、`POST /plans/{plan_id}/export` 的 `brand_template_name` 及 9 个待文档化参数）；② 3 个可选 requestBody（`POST /auth/logout`、`POST /tools/{tool_id}/rollback`、`POST /tools/{tool_id}/versions/{version}/publish`）为 `required: false` + `anyOf: [$ref, {type: "null"}]`，logout 由内联对象改引用组件 `LogoutRequest`；③ 删除 8 处多余 `format: float`（运行时 Pydantic `float` 仅生成 `type: number`）；④ `IntegrityVerifyRequest.log_ids` 对齐运行时可空形态（`list[str] | None`，`audit.py:81`）；⑤ `GET /system/metrics` 声明 `200 text/plain`、`403` 与 `500 text/plain`（真实兜底行为）且 `tags: [monitoring]`；⑥ **死声明清理**：`POST /auth/login` 的 `423`（生产链路不可达——`AuthServiceImpl` 全路径无 `context.locked`）与 `POST /search/evaluate` 的 `422`（`evaluate()` 端口契约不抛 `RelevanceEvaluationBlockedError`，阻断以 200 + `should_block` 返回）移除，`POST /search/summary` 补 `422`（规则预检阻断真实可达）并保留 500
- [ ] **Negative 防漏网红线**：为运行时 `extra` 非 `forbid` 的模型（`DictionaryEntryCreate` / `DictionaryEntryUpdate` / `ArchiveRequest` / `CreateRoleRequest` / `UpdateRoleRequest` / `LoginRequest` / `RefreshTokenRequest` / `IntegrityVerifyRequest`）新建或对齐 schema 时**禁止**添加 `additionalProperties: false`（否则 Schemathesis 3.39.16 会生成「仅多余键」负向体被运行时宽容接受而假红）
- [ ] 对账器具备判别力：每条纯净度规则均配正负样本自检（注入违规样本必红、还原必绿）

---

### AC-2: 运行时 Schema 真实化与「运行时 ↔ 静态」双向零漂移门禁

**Given** 真实应用工厂 `create_app()`（`src/entrypoints/api_app.py`）挂接集中式 OpenAPI 生成器 `src/interfaces/api/openapi_schema.py`（`API_TITLE="sisys API"`、`API_VERSION="0.1.0"`、`servers=[{"url": "http://localhost:8000"}]`、单一 `Bearer` 安全方案、**精准剥离** FastAPI 自动生成的引用 `#/components/schemas/HTTPValidationError` 的 `422` 响应并完整保留路由显式声明的业务 `422 DomainErrorResponse`、以领域单一真源 `build_default_route_table()` 驱动逐操作注入网关错误响应与 `security` 声明——修正 `POST /auth/logout` 因 `Depends(oauth2_scheme)` 自动注入的 `security`、注入 `DomainErrorResponse` 时将 `$defs` 提升至 `components.schemas` 平级），全部 72 个路由装饰器显式声明 `operation_id`，操作专属 `responses=` 仅对 `S(op)` 非空的操作声明（`auth.py` **保留 `create_auth_router` 单工厂不拆分**，移除 `auth.py:230` 路由器级 `tags`，改为 4 个 `/auth/*` 装饰器单元素 `tags=["authentication"]` 与 7 个 `/roles/*` 装饰器单元素 `tags=["roles"]`，避免 FastAPI 拼接父路由 `tags`；`tools.py:63` 收窄 `ToolVersionResponse.status` 为四态 `Literal`；3 个检索路由移除 `nonlocal` 永久闭包缓存；7 处 UUID 语义的 `str` 参数经 `json_schema_extra={"format": "uuid"}` 补 `format`（5 个 `/roles/{role_id}*` 路径参数 + `GET /audit/archive/status` 的 `log_id` + `GET /audit/logs/{log_id}`）；`GET /plans/{plan_id}/trace` 的 `depth` 加 `Query(default=4, ge=1, le=4)`；4 个布尔字段收紧为 `StrictBool`（`auth.py:103` `is_system_reserved`、`auth.py:119` `is_active`、`domain_dictionary.py:43,58` `active`）；`monitoring.py` 补 `operation_id` 与 `responses={500: text/plain}`；`openapi_schema.py` 调用 `get_openapi(..., separate_input_output_schemas=False)` 且 `DomainErrorResponse` 禁止作任何路由的 `response_model`）
**When** 执行零漂移门禁 `tests/contracts/test_api_contract_openapi_runtime_drift.py`（先核对双方 `servers[0]` 的 `(scheme, netloc)` 相等，再以有效路径 `server_path.rstrip("/") + path_key` 建立双向映射，按「归一化真源表」递归对账 `info.title/version`、`openapi` 版本、安全方案名、路径集、方法集、`operationId`、`tags`、`parameters(name/in/required/type/enum/format/default)`、`requestBody.required`、媒体类型与**请求体 schema 结构签名树**、2xx 响应结构签名树[`204` 签名为 `None`，任一侧带 `content` 即漂移]、4xx/5xx 状态集合与错误体引用）
**Then** 运行时与静态规范**双向零漂移**：静态操作集（去除待实现白名单）== 运行时操作集；每个共有操作的上述全部维度逐一相等
**And** 运行时声明的错误契约与真实行为一致：非法请求体 / 非法查询参数 / 非法 `role_id` 实际返回 **400 + `EXCEPTION_201`**（非 FastAPI 默认 422 或 500）；未认证访问受保护操作返回 401 + `EXCEPTION_205` 并带 `WWW-Authenticate: Bearer`；非白名单源 IP 访问 `GET /system/metrics` 或触发网关注入检测返回 403；超限流返回 429 + `EXCEPTION_501` 并带 `Retry-After` 与 `X-RateLimit-*`；全部 JSON 错误体通过 `DomainErrorResponse` 的 JSON Schema 2020-12 校验

**验证标准/Validation Criteria:**
- [ ] `create_app().openapi()["info"]["title"] == "sisys API"`、`["version"] == "0.1.0"`、`["openapi"] == "3.1.0"`
- [ ] 运行时 `components.securitySchemes` 的键集合 == `{"Bearer"}`；运行时 `components.schemas` 含 `DomainErrorResponse` 与 `DomainErrorDetail`（`cause` 为无 `null`、无 `default` 的两分支 `oneOf`，无孤立 `DomainErrorCause`），不含 `HTTPValidationError`、`ValidationError`、`ErrorResponse`，且全部 schema 名不含 `-Input` / `-Output` 双名后缀；全部操作中不存在引用 `HTTPValidationError` 的自动 `422`（合法业务 `422 DomainErrorResponse` 保留）
- [ ] 72 个运行时操作 100% 具备 `operationId` 且与静态逐操作相等；类名碰撞与自动名消歧：运行时不再出现 `src__interfaces__api__audit__ArchiveRequest` 等 4 个全限定名 schema 与 3 个 `Body_*` 冗长 multipart schema（均经生成器映射为规范名）
- [ ] 待实现白名单守卫：静态标 `x-implemented: false` 的操作集合 == 冻结白名单（YAML 路径键口径），且映射为有效路径后在运行时路由表中**不存在**（任一条件不满足即红——防「挂载后忘记移出白名单」）
- [ ] 对账器「归一化真源表」明确且经 ≥ 12 类正负样本自检：**签名树字段白名单** = `type` / `format` / 可空标记 / `enum` / `required` / `properties` 键集 / `items` / `additionalProperties` 三值 / 边界类约束（`minimum`/`maximum`/`exclusive*`/`minLength`/`maxLength`/`pattern`/`const`）/ `readOnly`/`writeOnly`/操作级 `deprecated`（**边界类约束入对账域**——Task 4/5 新增的上限必须经零漂移门禁验证）；`$ref` 各侧就地解引用后比较（`Body_*` 等重命名不构成漂移），静态仅允许单元素 `allOf`；**忽略**非契约文档字段（`title`/`description`/`example`/`examples`）、`x-*` 扩展（由白名单守卫单独承载）与**响应属性**的 `default`；**比对**参数/请求体的 `default`（数值等价 `1 == 1.0`）、`required`（集合语义）、`enum`（有序）与 `format`（一律比对，禁忽略——Schemathesis 按 `format` 生成并断言）；**等价归一**仅限语义恒等变形：`anyOf`/`oneOf` null 分支 ≡ `type: [T, "null"]`（≢ 非空 `T`）、单元素 `allOf`、`additionalProperties` 省略 ≡ `true` ≡ `{}`（`false` 保留；schema 对象递归归一，禁坍缩为 `true`）、`requestBody.required` 省略 ≡ `false`；环检测按当前访问栈 `visiting` 符号占位；自检覆盖改 `operationId`、增删方法、改 `required`、改字段类型、改可空形态、改 `format`、增删参数、换安全方案名、改 `requestBody.required`、改请求体 schema 结构、改 2xx 状态码、改错误体引用、改 `tags`、改 `info.version`、`204` 一侧带 `content`
- [ ] `tests/unit/interfaces/api/test_app.py` 的 `_PROTECTED_OPERATIONS` 认证矩阵与路由表双向对账零回归；`test_arch_api_gateway.py` 零漂移

---

### AC-3: Schemathesis 运行态契约测试（全量操作、四层解耦覆盖、确定性、可检出）

**Given** 已启用 OpenAPI 3.1 实验开关（`schemathesis.experimental.OPEN_API_3_1.enable()`——实测 3.39.16 默认拒绝加载 OAS 3.1）并注册 `schemathesis.openapi.format("uuid", st.uuids().map(str))`（**不覆写**内置 `date-time`），以共享运行态辅助模块 `tests/contracts/_schemathesis_runtime.py` 统一承载进程内 ASGI（`_no_lifespan_asgi(app, peer_ip)` 抑制每请求 `_lifespan()`/`shutdown()` 毁池、注入 `_fresh_peer()` 对端 IP `198.18.x.y` 并规避 `fixups.fast_api` 破坏 OAS 3.1；配合夹具级唯一 `StarletteTestClient(..., raise_server_exceptions=False)` 与 `PersistentASGITransport` 覆写 `schema.transport`），以静态规范为契约源（`schemathesis.from_pytest_fixture` 延迟加载，`schemathesis.from_path(spec_path, app=wrapped_app, validate_schema=True, generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False))`——不覆写 `base_url` 以复用 `/api/v1`；排除一律按 `schema.exclude(operation_id=...)`），测试进程经全量 `Resolver` 快照暂存/恢复（保留 10 个 `_PRESERVED_SINGLETON_PORTS`，清空并还原 `_scoped_context`，严格 7 步逆序 teardown）、全部 4 档 8 个 `GATEWAY_RATE_LIMIT_*` 放宽令牌桶、`GATEWAY_METRICS_ALLOWED_NETWORKS` 包含 `198.18.0.0/15`，并在认证层使用独立临时 PG 库，契约夹具显式保证 `EMBEDDING_API_URL` 非空且合法（指向不可达地址即可——`strategic_archive_service` / `chain_of_thought_archive_service` / `checkpoint_service` 硬依赖 `embedding_service`，其构造在 `api_url` 为空时抛 `ValidationError` 致 `runArchiveStalenessCheck` / `queryBlmChainTrace` / `listCheckpoints` 返 400；`.env.example:155` 缺省为空而 CI 已设），管理员测试令牌的 `username` 冻结为 ≤ 100 字符（`DictionarySnapshotModel.created_by` 为 `String(100)`），Hypothesis 采用固定种子、`SISYS_CONTRACT_MAX_EXAMPLES`（缺省 25）与慢操作控例 `_OPERATION_MAX_EXAMPLES = {"getSystemDashboard": 1, "login": 5}`
**When** 在真实服务（PostgreSQL + Redis，CI 的 docker-compose 提供；本地不可达时动态 `pytest.skip`）上运行四层契约测试
**Then**
1. **匿名层**（全部 72 个已实现操作，Positive）：67 个受保护操作返回 401 + `WWW-Authenticate: Bearer`、5 个透传操作返回声明的 2xx/4xx（对 `GET /system/metrics` 分别覆盖白名单 IP 200 `text/plain` 与非白名单 IP 403 `DomainErrorResponse`），`not_a_server_error` / `status_code_conformance` / `content_type_conformance` / `response_schema_conformance` 全部通过；
2. **认证 Positive 层**（排除精确冻结的 **16 个** `_STATEFUL_EXCLUDED_OPERATIONS`，覆盖 **56 个**非排除操作）：每次调用前确保 `if case.headers is None: case.headers = {}`（规避 3.39.16 `ignored_auth → _set_auth_for_case` `NoneType` 崩溃）并经 `case.call_and_validate(headers={**case.headers, "Authorization": f"Bearer {token}"}, ...)` 传入（**`POST /auth/logout` 单独签发一次性专用 JWT**，绝不吊销共享管理员令牌），2xx/4xx 全部符合契约且**双守卫必然 2xx 基线**（14 个受保护必然 2xx + 3 个透传必然 2xx，共 17/17）100% 产出 2xx（零非预期 401/403）；
3. **认证 Negative 层**（56 个非排除操作互斥完备分流：`11 + 7 + 26 + 12 == 56`）：对实测原生安全的 **11 个**非排除操作以 `DataGenerationMethod.negative` + `negative_data_rejection` 校验拒绝非预期 2xx；对命中 Schemathesis 3.39.16 上游缺陷（`7-6-DF2`）的 **B1（7 个零路径纯 query，含 4 可选 + 3 必填）** 与 **B2（26 个 `string`/`uuid` 路径参数 `Unsatisfiable`：24 个返 400 + 2 个无约束路径返 404）** 及 **B3（1 个可选 body `POST /auth/logout` + 11 个零输入无参操作）**，以确定性负向用例逐项覆盖断言声明错误码（不盲关全局 `negative_data_rejection`）；原生 Negative 检查显式配置 `allowed_statuses` 纳入本 API 真实使用的拒绝码（至少补 `410`——`PUT /documents/chunked/{upload_id}/parts/{part_number}` 的整型路径参数被负向变异为十进制数字串时可达处理器并返 `410`，而 Schemathesis 缺省允许集 `400/401/403/404/406/422/428/5xx` 不含 410 会假红）；**Negative 结论不具跨 schema 变更的传递性**——Task 4/5 每次改动请求模型后必须以固定种子重跑并断言 11 个原生端点零漏网 2xx（`StrictInt`/`StrictBool` 收紧与静态 `log_ids` 可空对齐为漏网根治前提；实测 Pydantic 2 宽容强转 `True→1`、`0→False`、`'yes'→True`）；
4. **行为一致性层**：400 / 401 / 403（role_routing + injection + metrics 来源网络）/ 411 / 413 / 429（独立小桶实例）/ 500（探针 app `raise_app_exceptions=False`）七类真实错误响应体逐一通过 `DomainErrorResponse` JSON Schema 2020-12 校验
**And** 契约测试具备**检出力**（变异实证）：在内存副本中篡改响应 schema（字段类型 / 必填）、新增未声明状态码、或临时使某端点返回未声明的 5xx，均被对应检查项检出；全量契约套件墙钟耗时 **< 5 分钟**（乘 `SISYS_TEST_PARALLELISM`）

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_api_contract_openapi_runtime.py`（匿名层）与 `tests/contracts/test_api_contract_openapi_runtime_auth.py`（认证 Positive + Negative + 行为一致性层）全绿，操作覆盖数 = **72**（匿名层）/ **56**（认证层，`72 − 16`），互斥完备断言 `11 + 7 + 26 + 12 == 56` 且 `56 + 16 == 72`
- [ ] 认证层排除集 `_STATEFUL_EXCLUDED_OPERATIONS` 精确冻结为 **16 项**（D-7 既有 8 项 + 4 个 `/crawler/*` 外部 `:8900` 恒 503 + `POST /archive/archive` 与 `POST /documents` / `POST /documents/batch` / `POST /documents/chunked/init` 4 个写共享 MinIO 端点；每项附原因），断言「排除集 ⊆ 规范已实现 `operationId` 集合」（陈旧条目即红）；`auth.py` 5 个 `/roles/{role_id}*` 与安全返 410 的 2 个分片续传/完成端点**严禁**进排除集
- [ ] 认证令牌经真实 `JWTService(load_auth_config())` 签发（`sub` 为随机 `uuid4()`、`username` ≤ 100 字符、`roles=["admin"]`；源码已实证 `verify_token` 仅验签 + 查 Redis 黑名单、不查 PG 用户表），**零 `unittest.mock`**；不注册进程级 `@schemathesis.auth()` 全局提供者；双守卫必然 2xx 基线（14 受保护 + 3 透传）17/17 命中（13 个只读端点已在真实空表环境实测 200、4 个写端点经源码确证 200/201/204），去掉令牌注入（0/14）或降权非 admin（11/14）均必红
- [ ] 确定性：`hypothesis.settings` 命名 profile（`derandomize=True`），连续 5 次运行结果一致；认证层独立临时库经严格 7 步逆序 teardown 强制清理零残留、零 `Event loop is closed`
- [ ] `tests/integration/test_integration_api_contract.py` 断言全量契约套件耗时 < 300 秒 × `SISYS_TEST_PARALLELISM`，且 50 路并发（认证态只读端点）100% 返回声明状态码、零 5xx

---

### AC-4: 向后兼容性——基线冻结、领域兼容性判定引擎与 1–2 版本窗口门禁

**Given** 领域层纯标准库兼容性判定引擎 `src/domain/services/openapi_compatibility.py::OpenApiCompatibilityService`（零外部依赖，迭代式显式栈遍历 + 显式深度上限 64 + 单次 `diff()` 局部记忆化按 `baseline_refs`/`current_refs` 分存[不依赖 `id()`] + 访问栈 `(baseline_ref, current_ref)` 双侧判环防自引用溢出）与冻结基线目录 `docs/api/baselines/`（文件名 `openapi-v<API 版本>.yaml`，内容为对应版本发布时静态规范的逐字节副本）
**When** 以当前静态规范为 `current`、基线目录中最近 1–2 个（`DEFAULT_BASELINE_WINDOW = 2`，`MAX_BASELINE_WINDOW = 2`）核心 SemVer 降序基线为 `baseline` 逐对执行 `diff(current, baseline)`
**Then** 每一对输出不可变 `CompatibilityReport`（`baseline_version` / `current_version` / `changes` / `breaking_count` / `allowed_removal_count` / `is_compatible`），全部变更严格遵循**子类型型变公理（请求逆变 $\text{Req} <: \text{Req}'$、响应协变 $\text{Res}' <: \text{Res}$）**与 **OpenAPI 安全布尔蕴含公理（$B \implies C$）**，按 **3 级严重度**（`BREAKING` / `NON_BREAKING` / `INFO`）与 **30 类变更种类**（15 `BREAKING` + 13 `NON_BREAKING` + 2 `INFO`）逐一归级；`is_compatible` 当且仅当 `breaking_count == 0`
**And** 首版基线 `docs/api/baselines/openapi-v0.1.0.yaml` 在 Task 4–6 与 `info.description` 兼容策略段全部定稿后冻结落盘，并由契约测试以 SHA-256 锁定（任何对基线文件的改写即红——基线不可变）；当前规范相对该基线零破坏性变更；经「弃用周期」移除的操作（在基线中已标 `deprecated: true`）被归级为 `DEPRECATED_OPERATION_REMOVED`（`NON_BREAKING`）而非 `OPERATION_REMOVED`（`BREAKING`）

**30 类变更归级表（Task 0 冻结，领域引擎单一真源；遵循请求逆变 / 响应协变 / 安全布尔蕴含）：**

| 严重度 | 变更种类（`ApiChangeKind`） | 判定要点（含型变方向） |
|---|---|---|
| `BREAKING` (1) | `PATH_REMOVED` | 基线路径消失且其下含至少 1 个未弃用操作（若该路径下**全部**操作均已在基线标 `deprecated: true`，逐操作降级为 `DEPRECATED_OPERATION_REMOVED`） |
| `BREAKING` (2) | `OPERATION_REMOVED` | 路径仍在但基线未弃用方法被移除（基线已 `deprecated: true` → 降级为 `DEPRECATED_OPERATION_REMOVED`） |
| `BREAKING` (3) | `OPERATION_ID_CHANGED` | `operationId` 变更破坏 SDK 生成方法名稳定性 |
| `BREAKING` (4) | `REQUEST_BODY_ADDED_REQUIRED` | 原无请求体的操作新增 `required: true` 请求体 |
| `BREAKING` (5) | `REQUEST_BODY_REMOVED` | 已有请求体被移除（旧客户端继续发送 body 可能被拒或语义丢失） |
| `BREAKING` (6) | `REQUEST_BODY_BECAME_REQUIRED` | `requestBody.required` 由 `false`/省略变为 `true` |
| `BREAKING` (7) | `PARAMETER_ADDED_REQUIRED` | 新增 `required: true` 参数（按 `(name, in)` 配对，非下标） |
| `BREAKING` (8) | `PARAMETER_REMOVED` | 基线未标 `deprecated: true` 的必填或可选参数被移除（已弃用参数移除归 `PARAMETER_CONSTRAINT_LOOSENED`） |
| `BREAKING` (9) | `PARAMETER_CONSTRAINT_TIGHTENED` | 请求参数逆变收紧：类型收窄（如 `number` → `integer`）或不可比类型互换、`enum` 缩小、可空→非空、`format`/`pattern` 新增或变更、数值/长度/数组边界收紧、`in` 位置或 `style`/`explode` 变化；联合：`anyOf→oneOf`、非空分支减少且不被剩余分支包含、分支不可比收窄 |
| `BREAKING` (10) | `REQUEST_SCHEMA_TIGHTENED` | 请求体 schema 逆变收紧：`required` 新增、属性删除、类型收窄或不可比互换、`enum` 缩小、可空→非空、边界收紧（含 OAS 3.1 数值型 `exclusiveMinimum`/`exclusiveMaximum`）、`additionalProperties` 由 true/省略变 **false 或 schema 对象**或 schema 对象按值 schema 逆变递归收紧（含不可比）、`items`/`prefixItems` 逆变收紧（跳过 `readOnly` 属性）；联合：`anyOf→oneOf`、分支减少且不被剩余分支包含、分支不可比 |
| `BREAKING` (11) | `REQUEST_CONTENT_TYPE_REMOVED` | 请求体媒体类型集合缩小（`type/subtype` 按 RFC 9110 小写归一） |
| `BREAKING` (12) | `RESPONSE_STATUS_REMOVED` | 已声明的 **2xx** 成功状态码被移除 |
| `BREAKING` (13) | `RESPONSE_CONTENT_TYPE_REMOVED` | 响应媒体类型集合缩小（`type/subtype` 小写归一） |
| `BREAKING` (14) | `RESPONSE_SCHEMA_INCOMPATIBLE` | 响应体 schema **协变违背**：属性删除、`required` 缩小（必填→可选）、**类型放宽**（如 `integer` → `number`）或不可比类型互换、**非空→可空**、**`enum` 扩大**、**数值/长度/数组边界放宽**、`format`/`pattern` 移除、`additionalProperties` 由 false/更严 schema 对象变 true/省略/更宽 schema 对象（协变递归）、`items`/`prefixItems` 协变违背（跳过 `writeOnly` 属性）；联合**语言扩大**（新增分支不被任一旧分支包含；`[number]→[number, integer]` 语言不变判无变更）或 `oneOf→anyOf` |
| `BREAKING` (15) | `SECURITY_TIGHTENED` | 有效安全要求（未声明继承顶层 `security`，显式 `[]` 覆盖为无认证）违反布尔蕴含 $B \not\implies C$：存在某基线 OR 项 $b_i$ 在当前找不到任一 OR 项 $c_j$ 满足 $\text{keys}(c_j) \subseteq \text{keys}(b_i)$、$\text{scopes}(c_j, k) \subseteq \text{scopes}(b_i, k)$ 且对应 `securitySchemes` 定义（`type`/`scheme`/`in`/`name`）无破坏变更 |
| `NON_BREAKING` (1) | `PATH_ADDED` | 新增路径 |
| `NON_BREAKING` (2) | `OPERATION_ADDED` | 既有路径新增 HTTP 方法 |
| `NON_BREAKING` (3) | `REQUEST_BODY_ADDED_OPTIONAL` | 原无请求体的操作新增 `required: false`/省略的可选请求体 |
| `NON_BREAKING` (4) | `PARAMETER_ADDED_OPTIONAL` | 新增 `required: false`/省略的可选参数 |
| `NON_BREAKING` (5) | `PARAMETER_CONSTRAINT_LOOSENED` | 请求参数逆变放宽：`required` true→false、类型放宽（`integer` → `number`）、非空→可空、`enum` 扩大、边界放宽，或移除基线已标 `deprecated: true` 的参数 |
| `NON_BREAKING` (6) | `REQUEST_SCHEMA_LOOSENED` | 请求体 `required` true→false；或请求 schema 新增可选属性、`required` 缩小、类型放宽、非空→可空、`enum` 扩大、边界放宽、`additionalProperties` false→true/省略/schema 对象或 schema 对象逆变递归放宽；联合语言扩大或 `oneOf→anyOf` |
| `NON_BREAKING` (7) | `REQUEST_CONTENT_TYPE_ADDED` | 请求体新增媒体类型 |
| `NON_BREAKING` (8) | `RESPONSE_STATUS_ADDED` | 响应新增状态码（宽松口径；含新增 2xx/4xx/5xx） |
| `NON_BREAKING` (9) | `RESPONSE_ERROR_STATUS_REMOVED` | 移除已声明的 4xx/5xx 错误状态码（输出值域收窄） |
| `NON_BREAKING` (10) | `RESPONSE_CONTENT_TYPE_ADDED` | 响应新增媒体类型 |
| `NON_BREAKING` (11) | `RESPONSE_SCHEMA_COMPATIBLE` | 响应体 schema **协变兼容**：新增属性、`required` 扩大（可选→必填）、**类型收窄**（`number` → `integer`）、**可空→非空**、**`enum` 缩小**、**数值/长度/数组边界收紧**、`format`/`pattern` 新增、`additionalProperties` 变 false/更严 schema 对象；联合语言收窄或 `anyOf→oneOf` |
| `NON_BREAKING` (12) | `SECURITY_LOOSENED` | 有效安全要求满足 $B \implies C$ 且 $C \not\implies B$（如新增 OR 备选认证方案、减少单个对象内 AND 键、缩小 scopes、认证变为无认证） |
| `NON_BREAKING` (13) | `DEPRECATED_OPERATION_REMOVED` | 基线已标 `deprecated: true` 的操作在弃用周期后被移除 |
| `INFO` (1) | `OPERATION_DEPRECATED` | 操作新标 `deprecated: true` |
| `INFO` (2) | `METADATA_CHANGED` | `summary`/`description`/`tags`/`info` 等纯文档文本变更（不进入破坏性计数） |

> **Schema 规范化公理与子类型格（引擎内置，Task 1 单测覆盖）**：基本类型偏序仅含 `integer <: number`（其余基本类型两两不可比，请求与响应两侧均判破坏）；**`additionalProperties` 三值格** `⊥(false) <: σ(schema 对象) <: ⊤(true/省略/{})`——σ 之间按值 schema 同向子类型递归比较（请求侧判 `AP_old <: AP_new`、响应侧判 `AP_new <: AP_old`；不可比按收紧归级；运行时现存 4 处 schema 对象型：`AccessibilityTokensResponse.colors`、`ContrastValidationRequest.brand_colors.anyOf[0]`、`ExceptionCountsResponse.by_code`、`OutboxBacklogResponse.counts_by_status`）；**非空 `anyOf`/`oneOf` 联合按语言包含判定**——请求侧要求 `∀b∈B ∃c∈C: b <: c`（成立 = 放宽或无变更，不成立 = 收紧），响应侧要求 `∀c∈C ∃b∈B: c <: b`（成立 = 兼容或无变更，不成立 = 不兼容），分支按结构指纹（键排序、`$ref` 归一为组件名、环占位 `{"$cycle": …}`）**无序配对**，`oneOf ⊂ anyOf`（`anyOf→oneOf`：请求收紧 / 响应收窄；`oneOf→anyOf`：请求放宽 / 响应扩大），**分支数增减本身不是判据**（`[number]→[number, integer]` 语言不变）；可空 null 分支先归一为「可空标记 + 非空分支集」再独立按可空规则归级；`allOf` 合并展平；`const: X` 归约为 `enum: [X]`；媒体类型键按 RFC 9110 小写归一后逐键求交/差，`default` 响应键并入 4xx/5xx 错误响应面（禁 `int("default")`）；仅遍历合法 8 个 HTTP 方法白名单 `HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})`（跳过 `parameters`/`servers`/`summary`/`description`/`$ref`/`x-*`）。**`sub(a, b)` 判定次序**：解引用 → 可空归一 → `allOf` 展平 → `const→enum` → 类型偏序 → 数值/长度/数组边界 → 对象 `properties`/`required`/`additionalProperties` → 联合语言包含（分支两两 `sub`，`oneOf ⊂ anyOf`）。

**验证标准/Validation Criteria:**
- [ ] `tests/unit/domain/services/test_openapi_compatibility.py` 对全部 **30 类**变更逐类注入正样本并断言归级精确（`kind` 与 `severity` 同时断言），另有 ≥ 10 组「型变与安全易混淆对照」（请求新增必填字段 = `BREAKING` vs 响应新增必填字段 = `NON_BREAKING`；请求非空→可空 = `NON_BREAKING` vs **响应非空→可空 = `BREAKING`**；请求可空→非空 = `BREAKING` vs **响应可空→非空 = `NON_BREAKING`**；请求 `integer→number` = `NON_BREAKING` vs **响应 `integer→number` = `BREAKING`**；请求 `enum` 扩大 = `NON_BREAKING` vs **响应 `enum` 扩大 = `BREAKING`**；`security` 列表新增 OR 项 = `NON_BREAKING` vs 单项内新增 AND 键 = `BREAKING`；`readOnly`/`writeOnly` 跳过对称性；可选请求体新增 = `NON_BREAKING`）
- [ ] 线性复杂度与有界性守卫：对含 `DomainErrorDetail.cause` 自引用 `$ref` 的真实规范执行 diff 不递归溢出、不指数展开（双侧 `(baseline_ref, current_ref)` 判环且首层字段差异不漏报）；构造深度 > 64 的嵌套 schema 返回带 `location` 的有界报告而非 `RecursionError`
- [ ] 报告有界：`changes` 条数上限 `MAX_CHANGES_REPORTED = 1000`，超出时按 `location` 字典序截断并置 `truncated=True`
- [ ] `tests/contracts/test_api_contract_compatibility.py`：基线文件存在、SHA-256 等于锁定常量 `_BASELINE_SHA256`、`current` 相对全部窗口内基线 `is_compatible is True`、`APPROVED_BREAKING_CHANGES` 白名单为空
- [ ] 变异实证：对内存副本逐类注入 15 种 `BREAKING` 变更 → 门禁逐项红；注入 `DEPRECATED_OPERATION_REMOVED` → 不计破坏性；还原后绿
- [ ] `sisys contract compat` 在真实基线目录上退出码 0；对注入破坏性变更的临时规范副本退出码 1 且输出全部破坏性明细

---

### AC-5: SAP 消息契约与协议版本兼容（NFR-INT-05）

**Given** `src/interfaces/sap/message.py::SAPMessage`（Pydantic v2）新增字段 `protocol_version: str = SAP_PROTOCOL_VERSION`（当前 `"1.0"`，由 `src/interfaces/sap/types.py` 的单一真源常量 `SAP_PROTOCOL_VERSION`、受支持版本元组 `SAP_SUPPORTED_PROTOCOL_VERSIONS = ("1.0",)` 与纯校验函数 `validate_supported_versions(current, supported)` 供给），模块级函数 `src/interfaces/sap/bus.py::deserialize`（非 `InProcessSAPBus` 方法）在 Pydantic 模型校验后调用纯函数 `check_protocol_version`
**When** 反序列化任意 SAP wire 报文（JSON）
**Then** 含合法 `protocol_version` 的 16 字段报文反序列化成功；**遗留 15 字段报文（无 `protocol_version`）反序列化成功并归一为 `"1.0"`**（向后兼容 1 个版本的实证）；非字符串形态（如 `null` / 数值）由 Pydantic Schema 校验层原样抛 `pydantic.ValidationError`；字符串形态但格式非法（不匹配 `^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$`，禁前导零）或不在受支持集合内时抛 `SAPProtocolVersionError`（`EXCEPTION_463`，`BusinessException` 子类，构造器含 `context_extra` 对齐既有三 SAP 异常，`context = {"protocol_version": <截断后原始值>, "supported": ["1.0"]}`——**`list(supported)` 保证 JSON 列表形态**，HTTP 映射 400）
**And** 兼容窗口数学不变量由 `validate_supported_versions(current, supported)` 强制守卫（非单元素真空真）：① `1 <= len(supported) <= 2`；② 全部元素匹配严格版本正则且 `supported[-1] == current`；③ 当 `len(supported) == 2` 时解析 `(M1, m1), (M2, m2)` 必须满足 **`M1 == M2 and m2 - m1 == 1`**（主版本升级属破坏性变更，窗口重置为 `(f"{M}.0",)`）

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_sap_contract_message.py`：16 字段存在性与类型逐一断言；精确区分 **10 个核心字段名**（epics 点名集合）与 **6 个 Pydantic 无默认必填字段**（`model_fields[k].is_required()`：`message_id` / `conversation_id` / `sender_id` / `receiver_id` / `message_type` / `content`）；`MessageType` 5 值 / `MessagePriority` 4 值 / `IsolationLevel` 复用领域枚举；默认值（`priority=NORMAL`、`isolation_level=L4_HARD`、`blackboard_visible=False`、`timeout_seconds=300`、`protocol_version="1.0"`）
- [ ] 遗留兼容：以「删去 `protocol_version` 键的 `model_dump_json()` 报文」模拟 1.0 之前的 wire 形态 → `deserialize()` 成功且 `protocol_version == "1.0"`
- [ ] 拒绝面：`"2.0"`、`"0.9"`、`"01.0"`、`"1"`、`"v1.0"`、`"1.0.0"`、空串均抛 `EXCEPTION_463` 且 `context["supported"] == ["1.0"]`（`isinstance(..., list)`）；`null` / `1.0` 抛 `pydantic.ValidationError`；未知键仍按既有 `extra="ignore"` 宽容策略忽略（容忍读者，前向兼容）并有显式断言
- [ ] 窗口函数正负单测：覆盖 `len == 0` / `1` / `2` / `3`、跳小版本 `("1.0", "1.2")`、逆序 `("1.1", "1.0")`、跨主版本 `("1.0", "2.1")`、前导零 `("01.0",)`、末项不符
- [ ] wire 往返：`deserialize(serialize(msg)) == msg`（含 `protocol_version`）；`serialize()` 输出为 16 字段 JSON
- [ ] 三处绊线同步：`tests/unit/interfaces/sap/test_message.py` 字段总数绊线 15 → 16（类名 `TestFifteenFields` → `TestSixteenFields`）；`tests/acceptance/test_acceptance_sap_protocol.{feature,py}` 文案同步；**`tests/acceptance/test_acceptance_agent_workflow.{feature,py}`（`:807-817` `assert len(field_names) == 15` 与 `.feature:93-94`「十五个字段」）同步改为 16**
- [ ] 异常四项强制清单全部完成：定义文件（`sap_exceptions.py`）/ `_code_ranges.py` 的 `_CLASS_TO_SUBDOMAIN` 登记 / `__init__.py` 导出 / `EXCEPTION_HTTP_MAP` 注册（`tests/unit/interfaces/api/test_exception_handlers.py::TestExceptionHttpMap.expected_types` 同步）；`tests/unit/domain/exceptions/test_code_ranges.py` 新增 `test_sap_subdomain_range_and_registration`；`tests/unit/architecture/test_arch_sap_protocol.py` 的 SAP 异常定义点参数化列表扩为四类；`docs/architecture/sisys-uni-exception-design.md` §3.3（HTTP 映射表）与 §3.3.2（完整编码分配表 + 子域范围表，**纯 LF**）补 463

---

### AC-6: 领域事件契约（53 个事件全量注册、规范化往返与通道双登记）

**Given** 领域事件基类 `src/domain/events/base.py::DomainEvent`（标准库 `frozen dataclass`，12 个核心字段，`__init_subclass__` 按 `event_type` 自动注册到 `DomainEvent._registry`，领域层**零 Pydantic**——epics 原文「Pydantic 模型验证领域事件」按 OD-2 映射为标准库契约）
**When** 仅执行 `import src.domain.events` 后遍历 `DomainEvent._registry`，并对每个注册事件类执行规范化往返 `to_dict(from_dict(d))`（`d = to_dict(event)`）
**Then** 注册表恰含 **53** 个 `DomainEvent` 子类（修复前仅 47——`saga_events` / `sandbox_events` / `tool_chain_events` / `tool_schema_events` 四个模块未在包级 `__init__.py` 导入导出）；每个事件满足：`event_type` 非空且等于类名、`schema_version` 匹配核心 SemVer、dataclass `frozen`、规范化往返幂等（`to_dict(from_dict(to_dict(e))) == to_dict(e)`）、容器与元素类型化还原（真实事件 `HeartbeatTriggered.todo_items: Sequence[str]` 还原为不可变 `tuple` 而非退化为 `list`，且 `list[T]` / `tuple[T, ...]` / 定长 `tuple[T1, T2]` / `Sequence[T]` / `dict[K, V]` / `Optional[容器]` 的元素按注解精确还原为 `UUID` / `Enum` / `datetime`）
**And** `configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 恒为 **56** 键（53 个领域事件 + 3 个爬虫插件事件）且键值 100% 一致；每个已注册领域事件的 `event_type` 均存在通道映射（零漏登）

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_event_contract_registry.py::test_package_import_registers_all_events`：`len(DomainEvent._registry) == 53`，并逐一断言此前漏注册的 6 个事件在列（`SagaStatusChanged`、`SandboxSessionStarted`、`SandboxSessionTerminated`、`SandboxExecutionFailed`、`ToolChainExecuted`、`ToolSchemaValidationFailed`）；`_SAMPLE_FACTORIES` 为 14 个零参不可构造的真实事件提供合法构造参数（dataclass 必填 10 个：`AgentDecided` / `AgentInstantiated` / `AgentProfileLoaded` / `BlmStageCompleted` / `DriftDetected` / `IsolationLevelSwitched` / `PlanningStarted` / `RAGIndexed` / `ReportGenerated` / `WorkflowSubmitted`；`__post_init__` 拒空参 4 个：`AuditEvent` / `DataSourceFetchFailed` / `DataSourceFetched` / `SagaStatusChanged`——后者在补注册后方可构造；`BlmStageCompleted.stage` 须取 `STAGE_VALUE_DOMAIN` 内值）
- [ ] `src/domain/events/__init__.py` 补齐 4 个模块的导入与 `__all__` 导出（此前 `BackupCompletedEvent`、`EncryptionKeyRotatedEvent` 亦未进 `__all__`，一并补齐）
- [ ] `DomainEvent._deserialize_value`（`base.py:380-412`）死分支与 `Sequence` 修复：精确按序分派——① `value is None` → `None`；② 仅 `origin in (typing.Union, types.UnionType)` 时剥壳逐非-None 分支递归（取代原 `if origin is not None:` 吞泛型）；③ `origin in (list, collections.abc.MutableSequence)` → `list`；④ `origin is tuple` → 区分 `len(args)==2 and args[1] is Ellipsis` 变长与定长 `zip`；⑤ `origin is collections.abc.Sequence`（显式排除 `isinstance(value, (str, bytes, bytearray))`）→ 不可变 `tuple`；⑥ `origin in (dict, collections.abc.Mapping, collections.abc.MutableMapping)` → `dict`；⑦ 标量 `UUID` / `datetime` / `Enum`。红阶段以真实事件 `HeartbeatTriggered.todo_items: Sequence[str]` 实证容器退化（`tuple→list`），并以**测试函数体内动态定义且 `finally` 从 `DomainEvent._registry` 弹出**的合成事件（全仓 53 真实事件零 `list[UUID]`/`dict[str, Enum]` 字段，**严禁模块顶层定义合成事件**，防污染 `len==53` 与 xdist 同 worker 测试）实证元素类型化还原与 `Optional[容器]` / `str` 边界
- [ ] 既有事件测试零回归：`tests/unit/domain/events/`（**28** 个 `test_*.py`，顶层 26 + `audit_events/` 1 + `compliance_events/` 1）、`tests/contracts/test_event_contract_*.py`（6 文件）、`tests/contracts/test_event_channel_mapping_*.py`（8 文件）全绿；`tests/unit/architecture/test_arch_accessibility.py` 及 3 个 `test_event_channel_mapping_*.py` 的 56 键守卫不变
- [ ] `src/domain/events/` 架构守卫：AST import 扫描零 `pydantic` / `sqlalchemy` / 第三方导入（注意既有 `base.py:4`、`compliance_events.py:7` 注释提及「无 pydantic」，故 `pydantic` 用 AST import 守卫而非全文子串扫）、全文零 `sap` 字串（`test_arch_sap_protocol.py::test_domain_events_zero_sap_references` 硬锁）、`lint-imports` 契约 5/5

---

### AC-7: 数据库契约（Alembic 迁移链全链往返与 ORM ↔ 迁移四维分层对账）

**Given** Alembic 迁移链（`deploy/postgresql/alembic/versions/001…021` 单线性链，纯三位数字 revision `"001"`–`"021"`，已合入零改动 + 本 Story 新增 `022_memory_tables.py`）与 ORM 共享元数据 `pg_registry.metadata`（`src/infrastructure/storage/postgresql/models/__init__.py` 导入 `BrandTemplateModel` 后共 30 张表）
**When** 在**独立临时数据库**（`CREATE DATABASE sisys_contract_mig_<uuid8>`，`finally` 中 `DROP DATABASE … WITH (FORCE)`）执行全链往返 `upgrade head → downgrade base → upgrade head`，随后以 `information_schema` / `pg_index` / `pg_constraint`（使用 `NOT EXISTS (SELECT 1 FROM pg_constraint con WHERE con.conrelid = i.indrelid AND con.conindid = c.oid AND con.contype IN ('p', 'u', 'x'))` 精准剔除 PG 为 PK/UNIQUE/EXCLUSION 自动生成的 backing index——**必须限定 `contype IN ('p', 'u', 'x')` 与 `conrelid = indrelid`，防止 `contype = 'f'` 外键 `conindid` 误剔除显式唯一索引**）与 ORM 元数据执行四维分层对账
**Then** 全链往返零错误；四维分层对账全部通过——
1. **表级（零容忍）**：`pg_registry.metadata.tables ∪ {"saga_instance"} == 临时库迁移建表集合`（排除 `alembic_version`；新增 `memory_metadata` / `memory_change_history` / `memory_group_members` 与补导入的 `brand_templates` 均在列；`event_store`/`idempotency_records` 为运行期原生 DDL 表，纯迁移库不出现）；
2. **列级（列名与可空性 30/30 零容忍；类型双边锁基线）**：全部 30 张共有表列名集合与 `is_nullable` 100% 零差异；5 张存量表 7 列历史类型差异（`documents.file_size_bytes` BigInteger vs Integer 及 6 列 JSONB vs JSON）固化为冻结常量 `_HISTORICAL_COLUMN_TYPE_DRIFT` 且断言 `actual == frozen`（只减不增）；
3. **索引/约束级（新表/修表零差异 + 18 表历史漂移双边锁基线）**：`memory_*` 3 张新表（全部 5 个索引及约束/外键）与 `event_outbox` 新增声明的 2 个索引（`ix_event_outbox_status` / `ix_event_outbox_created_at`，清偿 `7-4-DF4`）100% 零差异；存量 18 张表（含 `event_outbox` 的 CHECK 约束漂移）在已合入迁移 `001`–`021` 中遗留的历史索引名/列数/CHECK 名/UNIQUE-vs-唯一索引形态漂移精确固化为冻结基线 `_HISTORICAL_INDEX_CONSTRAINT_DRIFT` 且断言 `actual == frozen`（任何增量漂移立即红，历史项清偿后未缩基线也红；清偿归宿登记于 `deferred-work.md`）；
4. **迁移链健康守卫**：恰一个 head（`"022"`）、恰一个 base（`"001"`）、22 个脚本均定义 `upgrade()` 与 `downgrade()` 且 `ast.parse` 语法有效（修复 `tests/unit/architecture/test_sqlalchemy_architecture.py::test_alembic_migration_syntax` 指向不存在目录 `alembic/versions` 的虚绿缺陷）

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_database_contract_alembic.py::TestAlembicChainRoundtrip` 在临时库断言 `alembic current` 为 `022`（head）、`downgrade base` 后公共 schema 零业务表、再次 `upgrade head` 幂等
- [ ] `TestOrmMigrationParity` 四维对账全绿：表级白名单仅 `{"saga_instance": "原生 SQL 仓储（saga_repository.py），非声明式 ORM——不反向重构"}`；列名与可空性 30/30 零白名单；历史类型与索引/约束冻结基线双向等值断言（只减不增）
- [ ] `022_memory_tables.py` 的 DDL 单一真源为 `src/infrastructure/storage/postgresql/models/memory.py` 三个模型——覆盖全部列、可空性、**全部 5 个索引**（`ix_memory_metadata_user_id`、`ix_memory_metadata_type`、**`ix_memory_metadata_deleted_at`**、**`ix_memory_change_history_memory_id`**、`ix_memory_group_members_group_user` 唯一索引）、`name` 唯一约束、`memory_id` 外键 `ON DELETE CASCADE` 与 `(group_id, user_id)` 复合主键；`downgrade()` 精确逆序删除三表；已合入的 `001`–`021` **零改动**（`git diff --stat deploy/postgresql/alembic/versions/` 仅新增 022 一个文件）
- [ ] `src/infrastructure/storage/postgresql/models/__init__.py` 修复：**导入并导出** `BrandTemplateModel` 与 `MemoryGroupMemberModel`（缺 `import` 将触发 ruff `F822`）；删除 `AuditLogModel` / `AuditOutboxModel` 的重复条目
- [ ] 既有迁移测试零回归：`tests/integration/test_integration_accessibility.py::test_alembic_021_roundtrip_on_isolated_temp_database`（020↔021 往返）与其余单迁移静态断言全绿
- [ ] 变异实证：在临时库中重命名一列 / 删除一索引（含 `memory_*` 任一索引）后对账必红；还原后绿

---

### AC-8: 四层端口契约治理能力、`sisys contract` CLI、工具链修复与统一错误体一致性

**Given** 按 R1–R4 落位的契约治理能力——**R1**：`src/domain/ports/openapi_spec_loader.py::OpenApiSpecLoaderPort` 与 `src/domain/ports/openapi_spec_validator.py::OpenApiSpecValidatorPort`（`@runtime_checkable Protocol`，零外部依赖）+ 领域值对象 `src/domain/value_objects/api_contract.py` + 领域服务 `OpenApiCompatibilityService` / `OpenApiSpecLinter`；**R2**：`src/application/ports/api_contract.py::ApiContractServicePort` + `src/application/services/api_contract_service.py`；**R3**：`src/infrastructure/contracts/`（YAML/JSON 规范加载器经 `asyncio.to_thread` + `copy.deepcopy` 解除锚点共享引用、`openapi-spec-validator` 适配器经 `asyncio.to_thread` + 两阶段容错 `iter_errors()`）+ 装配工厂 `src/infrastructure/config/api_contract.py`（`build_*(resolver)`）；**R4**：`src/interfaces/cli/commands/contract_commands.py` + `controllers/contract_controller.py`（`sisys contract check / compat / diff`）
**When** 经组合根 `bootstrap()` 解析三端口并执行 CLI，或运行统一错误体一致性探针
**Then** `resolve("openapi_spec_loader")` / `resolve("openapi_spec_validator")` / `resolve("api_contract_service")` 可达且运行态内省持有正确依赖；三条 CLI 命令输出完整结构（`--format json` / `table` / `pretty` / `accessible`）并以退出码表达门禁结论（控制器返回 `int`，命令入口对非零结果 **`raise typer.Exit(code=code)`** 确保 `CliRunner` 与 `main_cli` 退出码一致）；`ApiGatewayMiddleware` 独立 500 兜底体补齐 `error.context = {}` 与清洗后的 `X-Request-ID` 头（日志保留 `_quoted(request_id)` 兼容既有日志防注入单测，清偿 `7-5-DF1`）；`ExceptionContextMiddleware`、`ApiGatewayMiddleware.dispatch` 与 `exception_handlers.py` 共用 `src/interfaces/api/request_id.py::sanitize_request_id`（RFC 9110 可见 ASCII `[\x21-\x7e]{1,128}`，非 `None` 先 `str()` 兼容既有用例），非法客户端 `X-Request-ID` 被替换为服务端生成的 UUID，**响应头与响应体 `request_id` 恒一致**（清偿 `7-5-DF2` / `7-3-DF30`）
**And** 工具链恢复真实性：pre-commit 三项 `pre-push` 钩子 `validate-schemas` / `validate-openapi` / `pytest-bdd` 与 Makefile 目标（含 `validate-schemas` 统一经 `$(POETRY) run`、`test-bdd` 去除无效 `--bdd-verbose`）全部指向真实路径且可执行；`scripts/tools/validate_schemas.py` 重写为串联 R2 `check_spec` + 领域事件注册的真实校验（并由 `validate-schemas` 钩子直接调用，消除孤儿脚本）；新增 `make test-contracts`；`src/interfaces/cli/main.py` 挂载九模块且启动路径零重导入（子进程 `sys.modules` 守卫）；六边形架构守卫、端口契约与 CLI 启动 P95 < 500ms 零回归

**验证标准/Validation Criteria:**
- [ ] `tests/contracts/test_port_contract_api_contract.py`：三端口 8 维 `PortSpec` 元数据（`name` / `interface` / `version="v1.0.0"` / `compatibility=()` / `lifetime=SINGLETON` / `owner` / `module` / `tags`）、工厂参数名 `resolver`、`TestApiContractServiceWiring`（运行态内省持有两个 R1 端口与领域服务）、`ContractGate.check_compatibility` 首版自检
- [ ] `tests/unit/interfaces/cli/test_contract_commands.py`：三条命令的 `execute_command` 契约（6 项共享选项全声明、短路优先级 `--yes`+`--cost-budget` 守卫 → `--dry-run` → `--mock`[固定四键冻结 DTO] → `real_runner`）、退出码（有效/兼容 = 0；无效/破坏性/零基线 = 1，经 `CliRunner` 实测 `result.exit_code == 1`）、`--window` 越界抛 `ValidationError(201)`、四格式输出；双子进程 `sys.modules` 守卫（零加载 `fastapi` / `pydantic` / `yaml` / `openapi_spec_validator` / `schemathesis` / `src.application.services.api_contract_service` / `src.domain.services.openapi_*`）
- [ ] `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py::test_non_domain_exception_renders_500_shape` 改写存量反断言：500 体内含 `"context": {}`，响应头含 `X-Error-Code: EXCEPTION_999` 与 `X-Request-ID`；`test_internal_error_logs_a_quoted_request_id` 零回归
- [ ] `tests/unit/interfaces/api/test_request_id.py`：清洗函数对合法值原样返回、非 `None` 标量经 `str()` 兼容 `12345 → "12345"`；空白 / 非 ASCII / 控制字符 / 超长（>128）/ `None` 返回 `None`；中间件对非法值回退生成 UUID；`ExceptionContextMiddleware`、`ApiGatewayMiddleware` 与 `exception_handlers.py` 复用同一函数（AST 守卫零私有重复实现）
- [ ] `tests/unit/architecture/test_arch_api_contract.py::TestToolchainHooksReachable`：解析 `.pre-commit-config.yaml` 断言三个 `pre-push` 钩子的 `entry` 命令与目标路径真实存在（`validate-schemas` 不限于 `types: [python]`；`pytest-bdd` 含 `-o addopts= --strict-markers` 且不含 `--bdd-verbose`）；解析 `Makefile` 断言 `validate-schemas` / `validate-openapi` / `validate-contracts` / `test-contracts`（命令体 `$(POETRY) run pytest tests/contracts/` 且登记于 `.PHONY` 与 `help:`）/ `test-bdd` 目标均经 `$(POETRY) run` 且引用路径与选项真实有效
- [ ] `scripts/check_coverage_gates.py` 的 `src/interfaces ≥85%` 档位「先测后定」（Task 11.7 摸底实测、Task 14.5 全量测试就绪后终判并落档）：实测 ≥85% 则增设档位并在 `test_arch_api_contract.py` 补单测；<85% 则不增设，并以实测数值在 `deferred-work.md` 续登记 `7-4-OD-25` / `7-5-OD-6`
- [ ] `poetry run lint-imports` 5/5、`test_hexagonal_architecture_constraints.py` 全绿、`tests/acceptance/test_acceptance_unified_cli.py` 的 CLI 框架 P95 < 500ms 零回归

---

### AC-9: 开发结束交付物与完成清单最终确认（收尾验收）

**Given** Task 0 ~ Task 14 全部完成
**When** 执行收尾验收场景
**Then** 本 Story「文件清单 File List」五节（新增源码与迁移 / 修改既有源码与配置 / 修改既有文档 / 新增测试 / 修改既有测试）与验收文件冻结常量元组**双向完全相等**，全部交付文件磁盘存在非空且关键修改点经 AST / 标识符实证到位（不依赖会在后续提交或浅克隆 CI 中永久变红的 `git diff <sha>..HEAD` 全量断言）；全部可收集测试文件可被 pytest 正常收集（子进程 `--collect-only` 非零收集且零错误，排除 `.feature` 与两个非测试辅助模块 `tests/contracts/_openapi_reconcile.py`、`tests/contracts/_schemathesis_runtime.py`）；`.feature` 全部场景与 `@scenario` 绑定 1:1 相等
**And** 全量门禁通过：`ruff check --no-cache` / `ruff format --check` / `mypy --no-incremental src/ tests/` / `lint-imports` / 分层覆盖率门禁 / 三条异常红线与抑制注释「新增行零命中」自查 / Bandit 与 `detect-secrets`

**验证标准/Validation Criteria:**
- [ ] `tests/acceptance/test_acceptance_api_contract.py` 的 AC-9 场景沿用 Story 7-5 范式，以 Markdown 正则解析函数 `_parse_file_list_section()` 解析本 Story 文件清单五节 ↔ 冻结常量元组双向相等，逐项验证磁盘存在非空，并对核心修改文件以 `ast.parse` 验证新增/修订符号定义在位（一次性 `git diff --name-only <dev-base-sha>..HEAD` 仅作开发收尾手工核对，`<dev-base-sha>` 为 Dev Story 启动前的文档终稿收敛提交，不写入持久化 CI 断言）
- [ ] `test_feature_scenarios_all_bound()`：`.feature` 场景名集合 == `@scenario` 绑定集合，数量相等且无重复
- [ ] 子进程 `pytest -o addopts= --strict-markers --collect-only -q -p no:cacheprovider <全部新增与修改的 .py 测试文件（不含 .feature、_openapi_reconcile.py 与 _schemathesis_runtime.py）>` 退出码 0、收集数 > 0；两个辅助模块 `tests/contracts/_openapi_reconcile.py` 与 `tests/contracts/_schemathesis_runtime.py` 另以 `importlib.import_module` 验证可导入非空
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
| `ApiChangeKind(str, Enum)` | **30 个成员**（15 `BREAKING` + 13 `NON_BREAKING` + 2 `INFO`，逐一对应 AC-4 30 类归级表） |
| `ApiChange` | `kind: ApiChangeKind`、`severity: ChangeSeverity`、`location: str`（JSON Pointer 风格，如 `/paths/~1roles/get/operationId`）、`baseline_value: Any`、`current_value: Any`、`detail: str` |
| `CompatibilityReport` | `baseline_version: str`、`current_version: str`、`changes: tuple[ApiChange, ...]`、`truncated: bool = False`；派生属性 `breaking_count` / `allowed_removal_count` / `is_compatible` |
| `SpecValidationResult` | `is_valid: bool`、`issues: tuple[str, ...]`（上限 50 条，单条 ≤256 字符）、`openapi_version: str`、`title: str`、`api_version: str` |
| `SpecIdentity` | `openapi_version`、`title`、`api_version`、`path_count`、`operation_count`、`pending_operations: tuple[str, ...]`（`METHOD path`，升序） |
| `LoadedSpec` | `version: str`（核心语义化版本串）、`document: Mapping[str, Any]`（已解除 YAML 锚点共享引用的解析文档；调用方不得变更） |
| 常量 | `SUPPORTED_OPENAPI_VERSION = "3.1.0"`、`DEFAULT_BASELINE_WINDOW = 2`、`MAX_BASELINE_WINDOW = 2`、`MAX_SCHEMA_DEPTH = 64`、`MAX_CHANGES_REPORTED = 1000`、`MAX_VALIDATION_ISSUES = 50`、`MAX_ISSUE_MESSAGE_CHARS = 256`、`OPERATION_ID_PATTERN = r"^[a-z][a-zA-Z0-9]*$"`、`SEMVER_PATTERN`（核心三段 SemVer 2.0.0 正则 `^(?:0\|[1-9]\d*)\.(?:0\|[1-9]\d*)\.(?:0\|[1-9]\d*)$`，禁前导零）、`HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})`、`MAX_SPEC_FILE_BYTES = 8 * 1024 * 1024` |
| `parse_api_version(value: str) -> tuple[int, int, int]` | 严格 `SEMVER_PATTERN`（非法抛 `ValidationError(201)`，`context={"field": "api_version", "reason": ...}`） |

- [ ] 领域服务 `src/domain/services/openapi_compatibility.py::OpenApiCompatibilityService.diff(current, baseline) -> CompatibilityReport`：迭代式（显式栈）遍历，单次 `diff()` 局部字典按 `baseline_refs`/`current_refs` 分存 `$ref` 解引用缓存（不依赖 `id()`），以访问栈 `(baseline_ref, current_ref)` 双侧对判环，深度上限 `MAX_SCHEMA_DEPTH`，报告上限 `MAX_CHANGES_REPORTED`
- [ ] 领域服务 `src/domain/services/openapi_spec_linter.py::OpenApiSpecLinter.lint(document, *, enforce_domain_error: bool = True) -> tuple[str, ...]` 与 `.pending_operations(document) -> tuple[str, ...]`：纯净度规则 L1–L8（见「API 契约」节），迭代式遍历同款有界性保证
- [ ] 接口层模型（R4）：`src/interfaces/api/shared_models.py` 顶部声明 `from __future__ import annotations`（`_patch_domain_error_detail_schema` 须定义在类之前——`json_schema_extra=` 在类体引用期解析），仅新增 Pydantic v2 响应模型 `DomainErrorDetail`（`code: str`、`message: str`、`context: dict[str, Any]`[无默认值，保证落入 `required`]、`cause: DomainErrorDetail | dict[str, str] | None = None`，类定义后立即调用 `DomainErrorDetail.model_rebuild()` 闭合自引用；配 `model_config = ConfigDict(json_schema_extra=_patch_domain_error_detail_schema)`——**回调必须动态从 `schema["properties"]["cause"]` 的 `anyOf`/`oneOf` 提取 Pydantic 内部预生成的 `self_ref`（严禁硬编码 `"#/components/schemas/DomainErrorDetail"`，否则直接调 `model_json_schema()` 抛 `KeyError`）**并覆写为无 `null` 两分支 `oneOf`——**patch 回调必须同时 `pop("default", None)` 并将第二分支显式改写为 `{"type": "object", "required": ["type", "message"], "properties": {"type": {"type": "string"}, "message": {"type": "string"}}}`**（Pydantic 为 `dict[str, str]` 原生生成的 `additionalProperties: {type: string}` + `default: null` 与静态 `openapi.yaml:3073-3105` 及 `test_api_contract_api_gateway.py:110-112` 硬锁结构不符）；`openapi_schema.py` 注入 `DomainErrorResponse` 时须将返回字典中的 `"$defs"` 提升至 `components.schemas` 平级，且 `get_openapi(..., separate_input_output_schemas=False)`、`DomainErrorResponse` **禁止**作任何路由的 `response_model`（FastAPI 0.111.1 对同时作 `response_model` 与 `responses=` 的模型产出 `-Input`/`-Output` 双名 schema）；序列化过 JSON Schema 2020-12 校验时统一使用 `model_dump(exclude_none=True)`——仅剔除字段级 `cause=None` 而保留 `context` 内部键；**不单建 `DomainErrorCause` BaseModel**，避免 `components.schemas` 产生孤立模型）与 `DomainErrorResponse`（`error: DomainErrorDetail`、`request_id: str`）；遗留 `ErrorResponse(detail: str)` **退役删除——删除时点为 Task 5.3 全部 36 处引用迁移之后（Task 5.2 暂留，防模块导入期 `ImportError`）**
- [ ] SAP 模型：`SAPMessage` 新增 `protocol_version: str = SAP_PROTOCOL_VERSION`（第 16 个字段，`SAP_PROTOCOL_VERSION` 经 `src/interfaces/sap/types.py` 单一真源常量默认值注入）
- [ ] 迁移规格：Alembic `022_memory_tables.py`（`revision = "022"`、`down_revision = "021"`），三表 DDL 单一真源为 `models/memory.py`（含全部 5 个索引、`name` 唯一约束、`memory_id` CASCADE FK 与 `(group_id, user_id)` 复合主键）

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
| `OpenApiSpecLoaderPort` | `load(source: str) -> Mapping[str, Any]` | `async` | 经 `asyncio.to_thread` 读取本地规范文件并解析为映射（按扩展名 `.yaml`/`.yml`/`.json`；无扩展名时首非空白字符 `{` 判 JSON 否则 YAML），返回前 `copy.deepcopy` 解除 YAML 锚点共享引用；拒绝目录与非常规文件、大小 > `MAX_SPEC_FILE_BYTES`、非 UTF-8、根节点非映射 | `NotFoundError(202)` / `PermissionDeniedError(204)` / `ValidationError(201)` |
| `OpenApiSpecLoaderPort` | `load_baselines(directory: str) -> tuple[LoadedSpec, ...]` | `async` | 经 `asyncio.to_thread` 读取目录下 `openapi-v*.yaml`，返回 `(version, document)` 元组并按核心 SemVer **降序**；空目录返回空元组 | `NotFoundError(202)` / `PermissionDeniedError(204)` / `ValidationError(201)`（版本不可解析） |
| `OpenApiSpecValidatorPort` | `validate(document: Mapping[str, Any]) -> SpecValidationResult` | `async` | **报告态**：仅入参非 `Mapping` 抛 201、缺依赖抛 101；经 `asyncio.to_thread` 执行版本检查（`openapi == "3.1.0"`）与 `OpenAPIV31SpecValidator(document)` 两阶段容错迭代（先 `schema_validator.iter_errors()`，仅零错误再走 `root_validator` 并兜底 `AttributeError`/`TypeError`/`KeyError`），仅格式化 `err.path` + 截断至 256 字符的 `err.message`（禁用 `str(err)`），上限 50 条 | `ValidationError(201)`（仅入参非映射） / `ConfigurationError(101)` |
| `ApiContractServicePort` | `check_spec(source: str, *, enforce_domain_error: bool = True) -> SpecCheckReport` | `async` | `load → validate → lint(enforce_domain_error=...)` 汇总：`identity`、`structural_issues`、`purity_issues`、`is_valid`（报告态——结构/纯净度问题不抛异常，仅加载/配置失败抛） | `NotFoundError(202)` / `PermissionDeniedError(204)` / `ValidationError(201)` / `ConfigurationError(101)` |
| `ApiContractServicePort` | `check_compatibility(current_source: str, baselines_dir: str, *, window: int = DEFAULT_BASELINE_WINDOW) -> BatchCompatibilityReport` | `async` | `1 <= window <= MAX_BASELINE_WINDOW`；基线按降序取前 `window` 个逐对 `diff`；零基线 → `baselines=()` 且 `is_compatible=False`（无法证明兼容即不通过） | `ValidationError(201)`（`window` 越界）及加载类异常 |
| `ApiContractServicePort` | `diff(current: Mapping[str, Any], baseline: Mapping[str, Any]) -> CompatibilityReport` | 同步 | 纯函数委派 `OpenApiCompatibilityService`（契约测试与 CLI `diff` 共用同一实现） | `ValidationError(201)`（入参非映射 / `info.version` 非法 / `openapi` 非 3.1.0） |
| `OpenApiCompatibilityService` | `diff(current, baseline) -> CompatibilityReport` | 同步 | 30 类变更逐项归级（AC-4 表，含请求逆变 / 响应协变 / 安全布尔蕴含） | `ValidationError(201)` |
| `OpenApiSpecLinter` | `lint(document, *, enforce_domain_error: bool = True) -> tuple[str, ...]` / `pending_operations(document) -> tuple[str, ...]` | 同步 | L1–L8 纯净度问题（升序去重；`enforce_domain_error=False` 跳过主应用 `DomainErrorResponse` 约束但保留禁 `ErrorResponse` 与禁操作级 `components.responses` `$ref`） / `x-implemented: false` 操作清单（`METHOD path`） | `ValidationError(201)`（入参非映射） |
| `sanitize_request_id` | `sanitize_request_id(raw: object) -> str \| None` | 同步 | `raw is None` 返回 `None`；其余 `text = raw if isinstance(raw, str) else str(raw)`，命中 `re.fullmatch(r"[\x21-\x7e]{1,128}", text)` 返回 `text`，否则 `None`（兼容既有用例 `12345 → "12345"`；中间件回退生成 UUID，网关/异常处理器回退 `"unknown"`） | 无 |
| `validate_supported_versions` / `check_protocol_version` | `validate_supported_versions(current: str, supported: tuple[str, ...]) -> None` / `check_protocol_version(version: str, *, supported: Sequence[str] = SAP_SUPPORTED_PROTOCOL_VERSIONS) -> str` | 同步 | 窗口守卫校验 `1 <= len <= 2`、严格正则 `^(?:0\|[1-9]\d*)\.(?:0\|[1-9]\d*)$`、`supported[-1] == current`、`M1 == M2 and m2 - m1 == 1`；版本校验合法且在集合内归一返回，否则抛 463 | `ValidationError(201)`（窗口配置非法）/ `SAPProtocolVersionError(463)` |
| `src.interfaces.sap.bus::deserialize`（模块级函数） | `deserialize(payload: str) -> SAPMessage` | 同步 | `SAPMessage.model_validate_json(payload)` 后调用 `check_protocol_version(message.protocol_version)`（**模块级函数**，非 `InProcessSAPBus` 实例方法） | `pydantic.ValidationError`（Schema 层，含非字符串类型，原样透传——既有契约不变）/ `SAPProtocolVersionError(463)` |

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
| `SAPProtocolVersionError`（**新增**） | `EXCEPTION_463` | `BusinessException` | `400` | `deserialize()` 收到格式非法或不在 `SAP_SUPPORTED_PROTOCOL_VERSIONS` 内的 `protocol_version`（对端版本不兼容是调用方可处理结果——与 `ToolInputSchemaValidationError 395 → 400`、`GatewayMalformedRequestError 502 → 400` 同口径） | `{"protocol_version": "<原始值>", "supported": ["1.0"]}`（`list` 形态） |
| `ValidationError` | `EXCEPTION_201` | `BusinessException` | `400` | 规范文件 YAML/JSON 解析失败、根节点非映射、大小超限、非 UTF-8；`validate`/`lint`/`diff` 入参非映射；`diff` 入参 `openapi` 非 3.1.0 或 `info.version` 非核心 SemVer；`window` 越界；基线文件名版本不可解析；`auth.py` `/roles/{role_id}*` 非法 UUID（注：`validate()` 校验结构违规与版本不符走报告态返回 `is_valid=False`，不抛 201） | `{"field": "...", "reason": "..."}` |
| `NotFoundError` | `EXCEPTION_202` | `BusinessException` | `404`（CLI exit 1） | 规范文件或基线目录不存在、传入路径是目录（对齐 7-5 `audit-html --file` 先例） | `{"resource": "openapi_spec", "identifier": "<路径>"}` |
| `PermissionDeniedError` | `EXCEPTION_204` | `BusinessException` | `403`（CLI exit 1） | 规范文件 / 基线目录无读权限（`PermissionError` 映射） | `{"resource": "openapi_spec", "identifier": "<路径>"}` |
| `ConfigurationError` | `EXCEPTION_101` | `SystemException` | `500`（CLI exit 1） | 运行环境缺少 `openapi-spec-validator` 依赖（`ImportError` 包装，镜像依赖组被裁剪时的 fail-loud） | `{"component": "openapi_spec_validator"}` |

- [ ] 归属模块与基类 — `SAPProtocolVersionError` 定义于 `src/domain/exceptions/sap_exceptions.py`（SAP 异常唯一定义点，`test_arch_sap_protocol.py::test_sap_exception_defined_only_in_registry` 守卫），继承 `BusinessException`
- [ ] 唯一编码分配 — `EXCEPTION_463` 取自 `sap: (460, 469)` 预留段；运行 `grep -r "EXCEPTION_463" src/domain/exceptions/` 验证无碰撞
- [ ] 构造器参数设计 — `protocol_version: str`、`supported: Sequence[str]`、`message: str | None = None`、`cause: Exception | None = None`、`context_extra: dict[str, Any] | None = None`（完整对齐既有 `SAPTimeoutError` 等三类 SAP 异常形态）；`context` 暴露原始值与 **`list(supported)`**（原始值经 `repr()` 截断至 64 字符，防超长载荷注入日志；转为 `list` 保证 JSON 与 `to_dict()` 一致）
- [ ] 消息安全性审查 — 错误消息面向调用方可理解，不泄露堆栈与内部路径
- [ ] 编码注册 — `_code_ranges.py` 的 `_CLASS_TO_SUBDOMAIN` 登记 `"SAPProtocolVersionError": "sap"`；更新 `docs/architecture/sisys-uni-exception-design.md` **§3.3（HTTP 映射表，L432–462）与 §3.3.2（完整编码分配表 L749 + 子域范围表 L854）**（**实测该文档为纯 LF，禁止转 CRLF**）
- [ ] 导出完整性 — 模块 `__all__` + 包 `src/domain/exceptions/__init__.py` 导入与 `__all__` + `EXCEPTION_HTTP_MAP` 注册 `SAPProtocolVersionError: status.HTTP_400_BAD_REQUEST`（`_http_status_of()` 精确命中，禁止依赖 `issubclass` 回退）
- [ ] 测试覆盖 — 构造/`to_dict()`/HTTP 映射/编码唯一性 + 子域范围测试全部通过：
    - `poetry run pytest tests/unit/domain/exceptions/ -v`（含 `test_error_code_uniqueness.py` + `test_code_ranges.py` 新增 `test_sap_subdomain_range_and_registration`）
    - `poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`（`TestExceptionHttpMap.expected_types` 同步新增一项）
- [ ] BDD 验收场景 — 异常路径的 Gherkin 场景纳入 Edge Cases（见下方「验收标准 Gherkin」）

#### API 契约 (API Contract)
- [ ] 遵循 OpenAPI 标准的 API 契约定义位于 `docs/api/openapi.yaml`（主应用，`servers[0].url = http://localhost:8000/api/v1`，**`paths:` 键不带 `/api/v1` 前缀**）与 `docs/api/openapi-embedding.yaml`（嵌入微服务，`GET /health`、`POST /v1/embeddings`，`servers[0].url = http://localhost:8000`）
- [ ] **不新增任何 REST 端点**（本 Story 为契约治理 Story；既有 72 个操作的正常业务行为零变更——唯一行为变更为 **OD-9** 的 `X-Request-ID` 清洗、D-4 的网关 500 兜底补全，以及审查新增收敛的 `auth.py` 5 个 `/roles/{role_id}*` 非法 UUID 由未捕获 500 改为 400 `EXCEPTION_201` 与 `DELETE /roles/{role_id}` 装饰器 `422`/`409` 修正，以及 Round 2–4 审查新增的请求校验收紧——`StrictBool`/`StrictInt`/长度与数值上限，合法输入零变更、仅越界或非法输入由宽容强转或 200 改为 400）
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_openapi_conformance.py`、`test_api_contract_openapi_runtime_drift.py`、`test_api_contract_openapi_runtime.py`、`test_api_contract_openapi_runtime_auth.py`、`test_api_contract_compatibility.py`）
- [ ] API 版本管理正确（`/api/v1/[resource]`；`info.version == API_VERSION == "0.1.0"`，运行时常量与静态规范由零漂移门禁锁定）

**规范纯净度规则（`OpenApiSpecLinter` L1–L8，领域层单一真源）：**

| 规则 | 判定 | 问题文案前缀 |
|---|---|---|
| L1 | Schema Object 上下文内任意节点含 `"nullable"` 键（`true` 与 `false` 均禁，排除 `example`/`examples`/`x-*` 防误伤业务示例；OAS 3.1 下 `nullable` 无效——实测 `Draft202012Validator({"type": "string", "nullable": True}).is_valid(None) is False`）；可空须写 `type: [T, "null"]` 或 `anyOf`/`oneOf` 含 `{type: null}` | `L1 nullable` |
| L2 | 对每个 `servers[*].url` 提取 `prefix = urlparse(url).path.rstrip("/")`，仅当 `prefix` 非空时检查路径键等于 `prefix` 或以 `prefix + "/"` 开头（双前缀，段边界匹配防空路径误报及 `/api/v10` 误伤） | `L2 double-prefix` |
| L3 | 路径模板语法合法（无空/重复/未闭合 `{}`），路径模板 `{param}` 集合与该操作合并路径级+操作级（展开 `$ref`、操作级覆盖路径级同名参数）后的 `parameters[in: path]` `name` 集合相等，且全部 `in: path` 参数强制 `required: true`（OAS 3.1 §4.7.12 MUST） | `L3 path-param` |
| L4 | 遍历 Path Item 仅限 `HTTP_METHODS`（8 个合法 HTTP 方法白名单，跳过 `parameters`/`servers`/`summary`/`description`/`$ref`/`x-*`）；每个操作具备 `operationId`、匹配 `OPERATION_ID_PATTERN` 且全文唯一 | `L4 operationId` |
| L5 | (a) 主规范（`enforce_domain_error=True`）：**每个**操作（含 `x-implemented: false` 待实现操作）声明的每个 4xx/5xx 响应**必须含 `content`** 且 `content["application/json"].schema` 必须为 `{"$ref": "#/components/schemas/DomainErrorResponse"}`；(b) **唯一例外**以四元组精确冻结 `("GET", "/system/metrics", "500", "text/plain")`——该响应必须声明 `content["text/plain"].schema == {"type": "string"}` 且禁止同时声明 `application/json` 的 500；任何其它操作出现无 `content` 的 4xx/5xx 或非 JSON 的 4xx/5xx 即违规；(c) 任意规范（含 `enforce_domain_error=False` 的嵌入规范）：禁止 `$ref` 指向 `#/components/schemas/ErrorResponse` 与操作级 `$ref: '#/components/responses/...'`（注：`openapi-spec-validator 0.7.2` 不拒绝无 `content` 的 4xx/5xx 与 `204` 带 `content`——此类语义只能由本 linter 承载） | `L5 error-response` |
| L6 | 路径键必须以 `/` 开头、不含 `//` / `?` / `#` / 空白字符，且非根路径不得以 `/` 结尾（与 `gateway_route_policy.py` 不做尾斜杠归一策略一致） | `L6 path-key` |
| L7 | Reference Object 语境（排除 `properties`/`$defs`/`schemas` 等映射键名层；`example`/`examples`/`x-*` 子树不入扫描——与 L1 同口径）下所有 `$ref` 必须以 `#/` 开头（拒绝一切外部文件/URL `$ref` 防 SSRF 与离线失效），并按 RFC 6901 §4/§6（先 URL `unquote`，切段后先 `~1`→`/` 再 `~0`→`~`，支持数组下标）在文档内解析存在 | `L7 dangling-ref` |
| L8 | 操作同时缺有效 `summary` 与 `description`（须为 `str` 且 `.strip()` 非空） | `L8 no-doc` |

**网关全局错误响应逐操作挂载策略（Task 0 冻结；运行时由领域单一真源 `build_default_route_table()` 驱动，静态 YAML 锚点同口径镜像）：**

| 操作类别（`RouteRule` 判据） | 必须声明的错误响应 | 说明 |
|---|---|---|
| 全部 `/api/v1` 操作（72 个，含豁免 2 个） | `400` | 请求参数/请求体校验失败（`EXCEPTION_201`/`EXCEPTION_242`）或网关请求行/路径不规范（`EXCEPTION_502`） |
| 非豁免 `/api/v1` 操作（`not rule.exempt`，70 个，含 `/auth/login`·`/refresh`·`/logout`） | 另加 `403`、`411`、`413`、`429` | `403` = 网关注入检测拦截（`EXCEPTION_503`），若 `rule.required_role` 非空（11 个 admin 路由：`/audit/**` 5、角色写 5、`GET /system/dashboard` 1）叠加角色路由拒绝（`EXCEPTION_204`，`stage="role_routing"`）；`411` = `EXCEPTION_505`；`413` = `EXCEPTION_504`；`429` = `EXCEPTION_501`（`Retry-After` + `X-RateLimit-*`） |
| 豁免路由（`rule.exempt=True`，2 个：`GET /system/health`、`GET /system/metrics`） | 不挂 `411` / `413` / `429`；其中 `rule.restrict_source_network=True`（`GET /system/metrics`）另加 `403` | `exempt=True` 跳过体量上限与限流；`metrics` 校验 `metrics_allowed_networks` 失败返 `403 EXCEPTION_204`（`stage="metrics_source_network"`）；其异常兜底返 `500 text/plain`（不声明虚构 JSON 500） |
| 受保护操作（`rule.access is AccessLevel.AUTHENTICATED`，67 个，`security: [{Bearer: []}]`） | 另加 `401` | `EXCEPTION_205`，响应头 `WWW-Authenticate: Bearer`（透传 5 个操作强制 `security: []`，修正 `POST /auth/logout` 运行时误注入） |
| 存在操作专属语义的路由 | 由下方「操作专属错误响应推导法」逐操作推导并冻结（`404` / `409` / `410` / `422` / `502` / `503` / `504` 及可预期 `500`，均为 `DomainErrorResponse`；`GET /system/metrics` 另加 `500 text/plain`） | 63 个操作（72 − 9，仅 9 个 `auth.py` 装饰器已有显式 `responses=`）的运行时无存量错误响应声明可对齐，**必须按推导法新增**并在路由装饰器与静态双侧同步声明；死声明（`POST /auth/login` 423、`POST /search/evaluate` 422）移除；**仅剥离 FastAPI 自动生成引用 `HTTPValidationError` 的 422** |

> **静态侧 DRY 写法**：在 `servers:` 之后、`paths:` 之前新增顶层扩展块 `x-response-templates:`，以 YAML 锚点定义 `&sisys_bad_request` / `&sisys_unauthorized` / `&sisys_forbidden` / `&sisys_length_required` / `&sisys_payload_too_large` / `&sisys_rate_limited` 六个内联响应对象；`components.responses` 既有五项与各操作以别名（`*sisys_rate_limited`）引用——**加载后即为操作级内联对象**（不产生 `$ref`），满足 `test_api_contract_api_gateway.py::test_component_responses_not_attached_per_operation`。**防呆硬锁**：`&sisys_rate_limited` 的 `headers` 键集必须精确等于 `{"Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "X-Error-Code", "X-Request-ID"}`（6 键多一少一均红，受 `test_api_contract_api_gateway.py:247-248` 锁定）且四处 `minimum`（`1`/`1`/`0`/`0`，含 `X-RateLimit-Reset`）不变。`x-response-templates` 为 `x-` 扩展，`openapi-spec-validator` 与 Schemathesis 均忽略；对账器与 linter 跳过该顶层键；`YamlOpenApiSpecLoader` 返回前 `copy.deepcopy` 解除共享字典内存别名。**契约以加载后的字典结构为唯一判据**——等价的纯内联展开写法亦被接受。

> **操作专属错误响应推导法（Task 0 冻结，Task 5.3 执行，三方对账守卫）：**
> 1. 网关全局集 `G(op)` 由 `build_default_route_table()` 决定（全部 `400`；受保护加 `401`；非豁免加 `403/411/413/429`；`metrics` 加 `403`），不计入操作专属。
> 2. 沿路由处理器 → 用例 / 应用服务 / 领域服务 → 仓储 / 外部适配器调用链**静态枚举**显式 `raise` 的领域异常类集合 `X(op)`（含 `raise … from e`；LangGraph 节点函数按应用层入口用例所链服务计入；不计 FastAPI/Pydantic 框架层与裸 `except` 后的非领域异常）。
> 3. `status(x) = _http_status_of(x)`（`EXCEPTION_HTTP_MAP` 精确命中，否则 MRO 回退）。
> 4. `S(op) = {status(x) | x ∈ X(op)} \ G(op) \ {500 | x ∈ INFRA_500_KINDS}`——基础设施可用性 500 不声明（与「不声明虚构 JSON 500」同口径）；`502/503/504` 与「可预期外部依赖失败 500」保留声明。
> 5. 双侧同步：路由装饰器 `responses={code: {"model": DomainErrorResponse, "description": ...}}`（`metrics` 的 500 用 `text/plain`）与静态 YAML 同集合；装饰器不得声明 `X(op)` 推不出的状态（死声明一律移除；既有的 `G(op)` 状态声明如 `auth.py` 的 401/403 可保留，对账时剔除）。
> 6. 守卫（三方对账）：契约测试对每个操作断言 `set(路由装饰器 responses) \ G(op) == S_FROZEN[op] == set(静态 responses) \ G(op)`；调用链枚举为 Task 0.1 的人工一次性动作（测试不「重算」），运行期遗漏由 Schemathesis `status_code_conformance` 兜底。
>
> **`INFRA_500_KINDS`（封闭清单，单测断言每项经 `_http_status_of(x) == 500`——20 项精确注册，`AuditError` 现未精确注册、仅经 `SystemException` MRO 回退得 500）**：`StorageError`、`ConfigurationError`、`NetworkError`、`MessageBusError`、`EventPublishError`、`MinIOConnectionError`、`AuditError`、`ArchiveStorageError`、`ReportStorageError`、`ReportEvidenceStorageError`、`BrandTemplateStorageError`、`PdfRenderingError`、`LLMConfigError`、`AgentConfigError`、`AgentProfileError`、`ToolSchemaMissingError`、`SkillLoadError`、`EvaluationHistoryError`、`CheckpointCreationError`、`CheckpointRecoveryError`、`UnknownError`。
>
> **操作专属错误码冻结表 `S(op)`（认证层 56 个非排除操作；下表 30 个非空，其余 26 个为空集）**：
>
> | operationId | S(op) | 依据异常类（code → HTTP） |
> |---|---|---|
> | `getArchiveEntry` | 404 | `ArchiveNotFoundError` 282 |
> | `updateArchiveValidity` | 404, 409 | `ArchiveNotFoundError`；`ValidityPeriodConflictError` 285 |
> | `getAuditArchiveStatus` / `getAuditLog` | 404 | `NotFoundError` 202 |
> | `getCheckpointDetail` | 404, 409 | `PlanningNotFoundError` 480；`CheckpointIntegrityError` 484 |
> | `uploadChunkedPart` / `completeChunkedUpload` | 409, 410 | `ConflictError`；`UploadSessionExpiredError` |
> | `addDictionaryEntry` | 409 | `DictionaryEntryConflictError` 271 |
> | `updateDictionaryEntry` | 404, 409 | `DictionaryNotFoundError` 270；`DictionaryVersionConflictError` 272 |
> | `deleteDictionaryEntry` / `rollbackDictionary` | 404 | `DictionaryNotFoundError` 270 |
> | `getDocument` / `listDocumentVersions` | 404 | `NotFoundError` 202 |
> | `getPlanStatus` | 404 | `PlanningNotFoundError` 480 |
> | `exportPlanReport` | 404 | `ReportGenerationError` 490（精确注册 404） |
> | `createRole` | 409 | `RoleAlreadyExistsError` 222 |
> | `deleteRole` | 404, 409, 422 | `RoleNotFoundError` 221；`CannotDeleteRoleWithUsersError` 223；`CannotDeleteSystemRoleError` 224 |
> | `getRole` / `assignRolePermissions` / `revokeRolePermission` | 404 | `NotFoundError` 202 / `RoleNotFoundError` 221 |
> | `updateRole` | 404, 409 | `RoleNotFoundError` 221；`RoleAlreadyExistsError` 222 |
> | `getDocumentCitations` | 404 | `TraceabilityNotFoundError` 371 |
> | `getSystemMetrics` | 500（`text/plain`） | 手工 `Response(500, text/plain)`（`monitoring.py:56-62`，唯一非 JSON 例外） |
> | `getToolSchema` / `listToolVersions` / `getToolVersionTraffic` | 404 | `ToolNotFoundError` 380 |
> | `abortCanary` / `rollbackToolVersion` / `registerToolVersion` / `publishToolVersion` | 404, 409 | `ToolNotFoundError` 380 / `ToolVersionNotFoundError` 430；`EntityStateTransitionError` 243 / `ToolVersionAlreadyExistsError` 431 / `ToolVersionRollbackError` 433 / `ToolSchemaCompatibilityError` 397 |
>
> **16 个认证层排除操作的静态声明（同样按推导法冻结）**：`generatePlan` 404/409/422/500（`PlanningStateError` 482 → 409 真实可达）；`runAgent` 404/422/500；`executeTool` 404/422/502/503/504/500；`evaluateSearch` 500（`RelevanceEvaluationError` 360 精确映射，**422 移除**）；`generateSummary` 422/500（`RelevanceEvaluationBlockedError` 361 真实可达，**422 新增**）；`traceClaim` 500（`TraceabilityError` 370）；`recoverCheckpoint` 404/409；`parseDocument` 404；`/crawler/*` 4 个 503；4 个写 MinIO 端点为空集（仅 201 与 `StorageError`[infra]）。

#### CLI 契约 (CLI Contract — `sisys contract`)
- [ ] 三条只读诊断命令统一走 `src/interfaces/cli/controllers/base.py::execute_command(ctx, resolve, real_runner)`，控制器模块定义静态常量 `PORT_NAME = "api_contract_service"`；**3 条命令签名均须显式声明完整 6 项共享选项**（从 `src/interfaces/cli/_params.py` 导入：`yes: _params.YesOption = False`、`cost_budget: _params.CostBudgetOption = None`、`session: _params.SessionOption = ""`、`dry_run: _params.DryRunOption = False`、`mock: _params.MockOption = False`、`fmt: _params.FormatOption = _params.OutputFormat.TABLE`），与 Story 7-1/7-4/7-5 短路优先级（`--yes`+`--cost-budget` 守卫 → `--dry-run` → `--mock`[由 `execute_command` 统一短路输出四键冻结 DTO `{"mock": True, "command", "parameters", "session"}`，不自造样例报告] → `real_runner`）100% 一致
- [ ] **退出码语义（门禁型命令，Controller 与 Command 分层转换）**：控制器函数 `run_check` / `run_compat` / `run_diff` 经 `execute_command(...) -> int` 返回 `0`/`1`（保持控制器零 `typer` 依赖）；命令入口 `contract_commands.py` 调用控制器后**必须显式 `if code != 0: raise typer.Exit(code=code)`**（实测 Typer `0.24.2` 多命令组直接 `return 1` 在 `CliRunner` 中恒得 `exit_code == 0`，而 `typer.Exit` 继承 `click.exceptions.Exit`，在 `CliRunner` 与 `main_cli.main()` 两条路径下退出码完全一致）。`check`：规范有效 = 0，存在结构或纯净度问题 = 1；`compat`：窗口内全部基线兼容 = 0，存在破坏性变更或**零基线** = 1；`diff`：零破坏性 = 0，有破坏性 = 1。结论先以所选格式完整输出到 stdout，再以退出码表达门禁结果；`DomainError` 向上冒泡由 `main_cli.main()` 统一映射 stderr + exit 1
- [ ] **轻量启动硬约束**：`commands/contract_commands.py` 与 `controllers/contract_controller.py` 模块顶层仅导入标准库、`src.interfaces.cli._params`、`controllers/base.py` 与 `formatters`（控制器不导入 `typer`）；`yaml`、`openapi_spec_validator`、`pydantic`、`fastapi`、`schemathesis`、`src.application.*`、`src.domain.value_objects.*`、`src.domain.services.*` 全部延迟到 `real_runner` 函数体内（经端口解析后调用，控制器本身不直接导入领域模块）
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
- **取消全局 `Background` 探活**：文件级 `pytestmark` 仅挂 `pytest.mark.xdist_group("api-contract-acceptance")`；`@pytest.mark.database` / `@pytest.mark.redis` 按场景精准标在对应 `@scenario` 函数上（写 MinIO 端点已纳入 16 项排除集，全 33 场景零 MinIO 依赖）；所需服务不可达时在按需 `Given` 步骤中动态 `pytest.skip(...)`（禁止 `@pytest.mark.skip` 写死）
- **严禁 `scenarios()` 自动发现**（与 `@scenario` 并存会双执行）；文末独立 `test_feature_scenarios_all_bound()` 做「feature 场景数 == `@scenario` 绑定数」双向对账
- **全程禁用 `unittest.mock`**（哨兵/故障注入用手写薄包装）；HTTP 一律 `httpx.AsyncClient(transport=ASGITransport(app=app, client=(peer, 40000)), base_url="http://testserver")`；测试 500 探针时显式 `raise_app_exceptions=False`
- **`create_app()` 与全量端口快照隔离纪律**（升级自 7-5 16 端口子集）：`create_app()` 装配期即 `resolve("auth_service")` 校验 `JWT_SECRET_KEY`（≥32 字符）——所有调用场景先注入测试密钥（行尾加 `# pragma: allowlist secret`），并复用 `tests/contracts/_schemathesis_runtime.py` 的**全量 `Resolver` 快照暂存/恢复**（保留精确 10 个 `_PRESERVED_SINGLETON_PORTS`：6 个 bootstrap 事件处理器 + `event_listener` + `agent_tracing` + `metrics` + `latency_metrics`，弹出其余 `_instances` 并暂存/清空全部 `_scoped_context`——严禁调用 `clear_singleton()` 直接丢弃，覆盖全部持旧 `session_factory`/`entity_extraction_rule` 的 SINGLETON 与 SCOPED 端口）；执行 **7 步逆序 teardown**（先在 `client.portal` 仍存活时仅关闭本夹具新建连接池 → 退出 `StarletteTestClient` → 还原 `_instances`/`_scoped_context` → `mp.undo()` → 销毁临时库 → 清理本次 `peer_ip` 限流键 → 汇总异常）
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
| `W-05` | 运行时 OpenAPI 生成器接线 | `src/entrypoints/api_app.py::create_app` → `build_openapi_schema` | `create_app().openapi()` 产出 `title` / `version` / 单一 `Bearer` / 零 `HTTPValidationError` 422（保留业务 422）/ 领域 `GatewayRouteTable` 驱动错误响应与 `security` / 含 `DomainErrorResponse` 与 `DomainErrorDetail`（无 `-Input`/`-Output` 双名 schema） | `tests/unit/interfaces/api/test_openapi_schema.py::class TestRuntimeOpenApiSchema` |
| `W-06` | 静态规范单一真源 | `docs/api/openapi.yaml` | 结构校验通过、L1–L8 零问题、操作/路径计数等于冻结常量（71 / 83） | `tests/contracts/test_api_contract_openapi_conformance.py::class TestStaticSpecPurity` |
| `W-07` | 嵌入微服务规范拆分 | `docs/api/openapi-embedding.yaml` ↔ `src/infrastructure/external_services/embedding/embedding_api_server.py` | 两路径契约保留且不再混入主规范；规范补 `operationId`（`getEmbeddingHealth` / `createEmbeddings`）并同步运行时装饰器 `operation_id`（原自动名 `health_health_get` 含下划线违反 `OPERATION_ID_PATTERN`）；`/health` 503 按真实 `{"detail": {…}}` 包装形态声明（新增 `EmbeddingHealthErrorResponse`）且 `/v1/embeddings` 503 `{detail: string}`、422 内联 FastAPI 原生形态，运行时补 `responses={503: ...}`；真实 `TestClient` 响应（200 / 503 / 422，后两者零 mock：`_engine = None` 与空 `texts`）符合 schema | `tests/contracts/test_api_contract_embedding.py::class TestEmbeddingContract` |
| `W-08` | 网关 500 兜底一致性 | `src/interfaces/api/middleware/api_gateway.py::ApiGatewayMiddleware._reject` | 非领域异常兜底体含 `error.context = {}` 与清洗后 `request_id`，响应头含 `X-Error-Code` 与 `X-Request-ID`，日志保留 `_quoted(request_id)` | `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py::class TestGatewayRejectionRendering` |
| `W-09` | `X-Request-ID` 清洗接线 | `src/interfaces/api/request_id.py::sanitize_request_id` + `ExceptionContextMiddleware.dispatch` + `ApiGatewayMiddleware.dispatch` + `ExceptionHandlers._extract_request_id` | 四处共用同一清洗函数；非法入参时响应头与响应体 `request_id` 一致 | `tests/unit/interfaces/api/test_request_id.py::class TestRequestIdSanitization` |
| `W-10` | SAP 协议版本校验接线 | `src/interfaces/sap/bus.py::deserialize` → `check_protocol_version` | 15 字段遗留报文归一 1.0；不支持版本抛 463 | `tests/contracts/test_sap_contract_message.py::class TestProtocolVersion` |
| `W-11` | 领域事件包级注册完整性 | `src/domain/events/__init__.py`（4 模块导入导出） | 包级导入后注册表恰 53；规范化往返幂等；`Sequence[str]` 还原为 `tuple` | `tests/contracts/test_event_contract_registry.py::def test_package_import_registers_all_events` |
| `W-12` | ORM 共享元数据导出 | `src/infrastructure/storage/postgresql/models/__init__.py::BrandTemplateModel` | `BrandTemplateModel` 挂共享 `Base.metadata`；四维分层与迁移对账 | `tests/contracts/test_database_contract_alembic.py::class TestOrmMigrationParity` |
| `W-13` | Alembic 022 迁移接线 | `deploy/postgresql/alembic/versions/022_memory_tables.py` | 全链往返；单 head；三表全部列/5 索引/约束/外键与 ORM 镜像 | `tests/contracts/test_database_contract_alembic.py::class TestAlembicChainRoundtrip` |
| `W-14` | SDD 工具链钩子与 Makefile 路径真实性 | `.pre-commit-config.yaml`（三 `pre-push` 钩子）/ `Makefile`（`validate-schemas` / `validate-openapi` / `validate-contracts` / `test-contracts` / `test-bdd`） | 钩子 `entry` 与目标引用路径/选项真实存在；`validate_schemas.py` 串联 R2 与事件注册且对破坏性样本退出码非零 | `tests/unit/architecture/test_arch_api_contract.py::class TestToolchainHooksReachable` |

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕（含值对象、30 类变更归级表、L1–L8、端口与方法契约、异常契约、API/CLI 契约、网关策略表、链路接线断言清单）
- [ ] `docs/architecture/architecture.md`（CRLF）、`docs/architecture/interface-design.md`（CRLF）、`docs/architecture/sisys-uni-exception-design.md`（纯 LF）同步完成
- [ ] Gherkin 验收测试与全部契约测试骨架已编写，运行确认失败（🔴 红阶段验证）
- [ ] 全部骨架承载类/函数名与接线清单 `W-01`~`W-14` 第 5 列逐字一致（`::def ` / `::class ` 后缀即 AST 标识：`TestStaticSpecPurity`[`W-06`]、`TestRuntimeOpenApiSchema`[`W-05`]、`TestProtocolVersion`[`W-10`]、`TestRequestIdSanitization`[`W-09`]、`TestContractCliStartupLightweight`[`W-04`]、`TestToolchainHooksReachable`[`W-14`]、`TestGatewayRejectionRendering`[`W-08`]、`TestEmbeddingContract`[`W-07`]、`TestOrmMigrationParity` / `TestAlembicChainRoundtrip`[`W-12`/`W-13`] 在骨架中即以该名创建，防命名漂移到 Task 13.3 才红）
- [ ] **中间提交策略知悉**：Task 0 红阶段骨架入库后，`tests/contracts`（CI integration 阶段）与 `tests/acceptance`（acceptance 阶段）在对应 Task 转绿前为红——实施期按 Task 批次本地提交，**收敛前不推送**（Task 14 全绿后统一推送，`.gitea/workflows` 零改动）
- [ ] **SDD 工具链实证探针**完成并落档（Task 0.4）：① `schemathesis.experimental.OPEN_API_3_1.enable()` + `schemathesis.openapi.format("uuid", st.uuids().map(str))` 后，以 `_no_lifespan_asgi(create_app(), peer_ip)` + 单 `StarletteTestClient(..., raise_server_exceptions=False)` + `PersistentASGITransport` 覆写 `schema.transport`，`from_path("docs/api/openapi.yaml", app=wrapped_app, validate_schema=True, generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False))`（不覆写 `base_url`）零 `_lifespan()`/`shutdown()` 触发且唯一事件循环复用；② `from_pytest_fixture("<fixture>")` + `@schema.parametrize()` 延迟加载在 pytest 收集期零 `create_app()` 副作用（`--collect-only` 子进程实证）；③ `schema.exclude(operation_id=[...])`、`if case.headers is None: case.headers = {}` + `case.call_and_validate(headers=...)`、`schema.get_all_operations()` 经 `res.ok()` 解包可用（不使用 `fast_api` fixup）；④ `OpenAPIV31SpecValidator(doc).iter_errors()` 两阶段容错实证及 5 类隐藏 500 雷区复核清单落档；⑤ 契约夹具前置条件与漏网基线实证：`EMBEDDING_API_URL` 为空时 `runArchiveStalenessCheck` / `queryBlmChainTrace` / `listCheckpoints` 因 `embedding_service` 构造期 `ValidationError` 返 400、设为非空不可达地址后返 200；固定种子下 11 个原生 Negative 端点逐个执行 `negative_schema` 变异体（每端点 ≥1000 例）记录漏网基线（Task 4/5 每次改动请求模型后必须重跑并断言零漏网）
- [ ] 前置留项核对（`deferred-work.md` 关联条目）与本 Story 新增 OD/历史基线条目已落档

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
| **TDD 契约测试** | API 契约 / 运行时零漂移 | 共享归一化对账器 + yaml ↔ `create_app().openapi()` 全维度递归对账 + 对账器正负样本自检 + 行为一致性（400/401/403/429） | `tests/contracts/_openapi_reconcile.py`（非测试辅助）, `tests/contracts/test_api_contract_openapi_runtime_drift.py` | Task 0 / Task 5 |
| **TDD 契约测试** | API 契约 / Schemathesis 运行态 | 共享运行态辅助（`PersistentASGITransport` + 全量快照 7 步 teardown + 16 项排除集 + 14/3 必然 2xx 基线）+ 匿名层 72 操作 + 认证 Positive 56 操作 / Negative 互斥四桶 + 七类真实错误体校验 + 检出力自检 | `tests/contracts/_schemathesis_runtime.py`（非测试辅助）, `tests/contracts/test_api_contract_openapi_runtime.py`, `tests/contracts/test_api_contract_openapi_runtime_auth.py` | Task 0 / Task 6 |
| **TDD 契约测试** | 向后兼容性 | 基线存在与哈希锁定、零破坏性变更、白名单为空、弃用周期 | `tests/contracts/test_api_contract_compatibility.py` | Task 0 / Task 7 |
| **TDD 契约测试** | SAP 消息契约 | 16 字段、遗留 15 字段兼容、463 拒绝面、wire 往返、兼容窗口数学不变量守卫 | `tests/contracts/test_sap_contract_message.py` | Task 0 / Task 8 |
| **TDD 契约测试** | 领域事件契约 | 53 事件注册、规范化往返、`Sequence[str]` 与容器类型化还原、56 键通道双登记 | `tests/contracts/test_event_contract_registry.py` | Task 0 / Task 9 |
| **TDD 契约测试** | 数据库契约 | Alembic 全链往返、ORM ↔ 迁移四维分层对账、单 head、脚本语法 | `tests/contracts/test_database_contract_alembic.py` | Task 0 / Task 10 |
| **TDD 单元测试** | 领域层值对象与兼容性引擎 | 30 类归级、型变/安全对照、有界性、局部记忆化与双侧判环、报告截断 | `tests/unit/domain/value_objects/test_api_contract.py`, `tests/unit/domain/services/test_openapi_compatibility.py` | Task 1 |
| **TDD 单元测试** | 领域层规范纯净度 linter | L1–L8 正负样本（含 `enforce_domain_error` 双态）、`pending_operations` | `tests/unit/domain/services/test_openapi_spec_linter.py` | Task 1 |
| **TDD 单元测试** | 领域层 R1 端口 Protocol | `@runtime_checkable`、方法集、异步签名 | `tests/unit/domain/ports/test_openapi_spec_ports.py` | Task 1 |
| **TDD 领域异常测试** | `sap_exceptions.py` 463 | 构造/属性/`to_dict()`/`context` 截断与 `list(supported)`；编码唯一性与子域范围回归 | `tests/unit/domain/exceptions/test_sap_exceptions.py`（修改）, `tests/unit/domain/exceptions/test_code_ranges.py`（修改）及 `tests/unit/domain/exceptions/`（回归） | Task 1 |
| **TDD 单元测试** | 基础设施层加载器、校验适配器与装配工厂 | 扩展名分派、体量/编码/类型守卫、`copy.deepcopy` 锚点解耦、基线降序、两阶段容错校验、工厂参数名与幂等注册 | `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py`, `tests/unit/infrastructure/config/test_api_contract_wiring.py` | Task 2 / Task 3 |
| **TDD 单元测试** | 应用层契约服务 | `check_spec` / `check_compatibility` / `diff` 编排、零基线、`window` 守卫 | `tests/unit/application/services/test_api_contract_service.py` | Task 3 |
| **TDD 单元测试** | 接口层运行时 OpenAPI 生成器与 `/roles` UUID 守卫 | 元信息、单一 `Bearer`、仅剥 `HTTPValidationError` 422、`GatewayRouteTable` 驱动错误响应、`DomainErrorResponse` 递归模型、碰撞与 `Body_*` 消歧；5 处非法 `role_id` 返 400 | `tests/unit/interfaces/api/test_openapi_schema.py`, `tests/unit/interfaces/api/test_auth_endpoint_exceptions.py`（修改） | Task 5 |
| **TDD 领域异常测试** | 网关 500 兜底一致性 / `X-Request-ID` 清洗 | 改写存量反断言；清洗函数与四处接线 | `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`（修改）, `tests/unit/interfaces/api/test_request_id.py`, `tests/unit/interfaces/api/test_exception_handlers.py`（修改） | Task 1 / Task 6 |
| **TDD 单元测试** | 接口层 SAP 协议版本 | 常量、`validate_supported_versions`、`check_protocol_version`、`deserialize` 集成、字段绊线 16 | `tests/unit/interfaces/sap/test_protocol_version.py`, `tests/unit/interfaces/sap/test_message.py`（修改）, `tests/unit/interfaces/sap/test_bus.py`（修改） | Task 8 |
| **TDD 单元测试** | 接口层 CLI 命令 | `execute_command` 契约、`typer.Exit` 退出码、四格式、双子进程 `sys.modules` 守卫 | `tests/unit/interfaces/cli/test_contract_commands.py` | Task 11 |
| **SDD 架构验证** | 六边形架构、零事件与接线对账 | 分层白盒、domain 零依赖、判环、验证器自检、`W-01`~`W-14` 双向对账、工具链钩子路径真实性 | `tests/unit/architecture/test_arch_api_contract.py` | Task 11 / Task 13 |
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
- [ ] **接口层逐文件覆盖率 ≥85%**（`coverage report --include="src/interfaces/api/openapi_schema.py,src/interfaces/api/request_id.py,src/interfaces/cli/commands/contract_commands.py,src/interfaces/cli/controllers/contract_controller.py,src/interfaces/sap/types.py"`，逐文件自检承载；`scripts/check_coverage_gates.py` 的 `src/interfaces` 独立档位按 Task 11.7 摸底实测、Task 14.5 终判落档）
- [ ] **集成测试覆盖率 ≥70%**（`poetry run pytest tests/integration/test_integration_api_contract.py --cov=src --cov-report=term-missing` 配合 `coverage report --include=...` 核对目标模块）
- [ ] **关键路径覆盖率 100%**（全部分支覆盖：30 类变更归级、L1–L8、`sanitize_request_id` 合法/非法边界、`validate_supported_versions` / `check_protocol_version`、`_deserialize_value` 的 `Union`/`UnionType`/`list`/`tuple`/`Sequence`/`dict` 分支、加载器四类守卫、两阶段容错校验、运行时生成器 `GatewayRouteTable` 策略分支）

> ⚠️ **骨架 Story 覆盖率豁免：** 本 Story 非骨架 Story，不适用豁免。
> **注意**：`pyproject.toml` 已配置 `source = ["src"]`，局部覆盖率核对务必用 `coverage report --include=...`，禁止使用 `--cov=src.<layer> --cov-fail-under`。

#### 代码质量门禁
- [ ] **Ruff 检查通过**（`poetry run ruff check --no-cache src/ tests/`）
- [ ] **Ruff Format 检查通过**（`poetry run ruff format --check src/ tests/`）
- [ ] **MyPy 类型检查通过（含 `tests/`）**（`poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes`）
- [ ] **Import Linter 架构门禁通过**（`poetry run lint-imports`，5 契约）
- [ ] **无 P0/P1 级别问题**（代码审查）
- [ ] **预提交 Hooks 通过**（`pre-commit run --all-files`）
- [ ] **三条异常红线与抑制注释自查——口径为「本 Story 新增行零命中」**：以 `git diff <dev-base-sha>..HEAD -U0 | grep '^+'` 对新增行断言无 `raise ValueError` / 手动 `raise HTTPException` / `class X(Exception)` / `# noqa` / `# type: ignore` / `# pylint: disable`；存量既有债不在此口径内（`embedding_api_server.py:191,223` 两处 `HTTPException` 为 OD-10 明文保留的独立进程原生 `{detail}` 契约、`circuit_breaker.py:50` 继承内置 `Exception`、全仓 24 处存量抑制注释含 `test_exception_handlers.py` 2 处）并登记 `deferred-work.md`（`7-6-DF6`）
- [ ] **安全扫描通过**（Bandit 与 `detect-secrets`——测试假凭据加 `# pragma: allowlist secret`，禁止修改 `.secrets.baseline` 绕过）
- [ ] **类型存根纪律**：`openapi-spec-validator 0.7.2` 与 `referencing 0.36.2` 自带 `py.typed`（实测 `mypy -c` 零错误），**无需新增存根**；`jsonschema 4.26.0` 无 `py.typed`，R3 适配器**不直接依赖** `jsonschema`（结构校验经 `openapi-spec-validator` 完成）——若实施中确需调用 `stubs/jsonschema/__init__.pyi` 未覆盖的 API（如 `Draft202012Validator.check_schema` / `validate`、`jsonschema.exceptions` 子模块），必须按 PEP 561 在 `stubs/jsonschema/` 扩展存根，**禁止** `ignore_missing_imports`

#### 测试隔离约束

> ⚠️ **核心原则：测试必须自包含（Self-contained），不污染共享状态，不依赖执行顺序。**

| 约束类型 | 规则 | 违反后果 |
|---------|------|---------|
| **临时库隔离** | Alembic 全链往返与 **Schemathesis 认证层写端点 fuzz** 均在独立临时库（`CREATE DATABASE sisys_contract_{mig,st}_<uuid8>`，认证层先 `alembic upgrade head`）执行，子进程/应用经 `POSTGRES_DATABASE` 环境变量覆写目标库；认证层采用**全量 `Resolver` 快照暂存/恢复**（保留 10 个 `_PRESERVED_SINGLETON_PORTS`，清空并还原 `_scoped_context`）+ **7 步逆序 teardown**（先在 `client.portal` 存活期关闭新建 PG/Redis/Qdrant/Neo4j/Embedding 池，再退 `StarletteTestClient`、还原双字典、`mp.undo()`、`DROP DATABASE … WITH (FORCE)`、清限流键） | 误降级共享库、写 fuzz 污染共享表、旧 `session_factory` 绕过临时库或 `Event loop is closed` |
| **Schema 自创建** | 契约/集成场景依赖 CI compose 服务；本地不可达时动态 `pytest.skip` | 环境不一致 |
| **资源唯一性** | HTTP 场景配独立 `_fresh_peer()`（`198.18.x.y`，`uuid4().int` 生成防多进程碰撞，由 `_no_lifespan_asgi(app, peer_ip)` 注入 `scope["client"]` 覆盖 `starlette_testclient` 默认 `"testclient"`；同步将 `GATEWAY_METRICS_ALLOWED_NETWORKS` 扩展包含 `198.18.0.0/15`）与随机 `user_id`；`POST /auth/logout` 单独签发一次性 JWT；临时库名含 `uuid` 前缀 | 限流桶撞 `0.0.0.0` / `metrics` 恒 403 / 共享令牌被吊销 / 库名冲突 |
| **并行隔离** | 集成测试加 `pytest.mark.xdist_group("api-contract-integration")`，验收测试加 `pytest.mark.xdist_group("api-contract-acceptance")`，Schemathesis 两模块各自 `xdist_group`；耗时/性能阈值乘 `SISYS_TEST_PARALLELISM` | 跨 worker 干扰或性能门禁抖动 |
| **进程级状态隔离** | `schemathesis.experimental.OPEN_API_3_1.enable()` 与 `schemathesis.openapi.format("uuid", st.uuids().map(str))`（**不覆写 `date-time`**）在 `_schemathesis_runtime.py` 统一调用；**不注册进程级 `@schemathesis.auth()` 全局提供者**（经 `GenerationConfig(with_security_parameters=False, allow_x00=False)` + `if case.headers is None: case.headers = {}` + `case.call_and_validate(headers=...)` 逐例传入）；`PersistentASGITransport` 避免每请求 `_lifespan()`/`shutdown()` 毁全进程池；Hypothesis profile 以 `settings.register_profile` + 独立命名并在模块内 `load_profile`，不修改全局默认 profile；事件合成测试类必须定义在测试函数体内且 `finally` 从 `DomainEvent._registry` 弹出 | 同 worker 串扰 / 连接池被毁 / `NoneType` 崩溃 / PG `\x00` 500 / `len(_registry)==53` 被污染 |
| **环境变量隔离** | `JWT_SECRET_KEY`、全部 4 档 8 个 `GATEWAY_RATE_LIMIT_*`、`GATEWAY_METRICS_ALLOWED_NETWORKS` 等仅经 `MonkeyPatch`（类/模块级夹具手工 `pytest.MonkeyPatch()` + `try/yield/finally: mp.undo()`）注入 | 泄漏到同 worker 后续用例 |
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
| AC-1 | 静态 OpenAPI 3.1 规范治理与纯净度门禁 | Task 0 / Task 1 / Task 4 / Task 14 | Subtask 0.1, 0.3, 0.7, 1.5–1.6, 4.1–4.7, 14.1–14.3 | `tests/contracts/test_api_contract_openapi_conformance.py`, `tests/unit/domain/services/test_openapi_spec_linter.py`, `tests/unit/domain/ports/test_openapi_spec_ports.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-2 | 运行时 Schema 真实化与双向零漂移门禁 | Task 0 / Task 4 / Task 5 / Task 14 | Subtask 0.4, 0.7, 4.4–4.5, 5.1–5.6, 14.1–14.3 | `tests/contracts/_openapi_reconcile.py`（辅助）, `tests/contracts/test_api_contract_openapi_runtime_drift.py`, `tests/unit/interfaces/api/test_openapi_schema.py`, `tests/unit/interfaces/api/test_auth_endpoint_exceptions.py`（修改）, `tests/unit/interfaces/api/test_audit_endpoint.py`（修改）, `tests/unit/interfaces/api/test_domain_dictionary_api.py`（修改）, `tests/unit/interfaces/api/test_archive_routes.py`（修改）, `tests/unit/interfaces/api/test_document_upload_routes.py`（修改）, `tests/unit/interfaces/api/test_summary_routes.py`（修改）, `tests/unit/infrastructure/storage/test_role_repository.py`（修改）, `tests/unit/interfaces/api/test_app.py`（回归）, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-3 | Schemathesis 运行态契约测试（四层、确定性、可检出、<5 分钟） | Task 0 / Task 4 / Task 6 / Task 12 / Task 14 | Subtask 0.4, 0.7, 4.5, 6.3–6.7, 12.2–12.4, 14.1–14.3 | `tests/contracts/_schemathesis_runtime.py`（辅助）, `tests/contracts/test_api_contract_openapi_runtime.py`, `tests/contracts/test_api_contract_openapi_runtime_auth.py`, `tests/integration/test_integration_api_contract.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-4 | 向后兼容性：基线冻结 + 领域兼容性引擎（30 类）+ 1–2 版本窗口门禁 | Task 0 / Task 1 / Task 3 / Task 7 / Task 14 | Subtask 0.1–0.2, 0.7, 1.1–1.4, 3.1–3.3, 7.1–7.5, 14.1–14.3 | `tests/unit/domain/services/test_openapi_compatibility.py`, `tests/unit/domain/value_objects/test_api_contract.py`, `tests/unit/application/services/test_api_contract_service.py`, `tests/contracts/test_api_contract_compatibility.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-5 | SAP 消息契约与协议版本兼容 | Task 0 / Task 1 / Task 8 / Task 14 | Subtask 0.1–0.2, 0.6, 0.9, 1.7–1.8, 8.1–8.5, 14.1–14.3 | `tests/contracts/test_sap_contract_message.py`, `tests/unit/interfaces/sap/test_protocol_version.py`, `tests/unit/domain/exceptions/test_sap_exceptions.py`（修改）, `tests/unit/domain/exceptions/test_code_ranges.py`（修改）, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-6 | 领域事件契约（53 事件全量 + `Sequence` 类型化还原） | Task 0 / Task 9 / Task 14 | Subtask 0.1, 0.6–0.7, 9.1–9.5, 14.1–14.3 | `tests/contracts/test_event_contract_registry.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-7 | 数据库契约（Alembic 全链往返 + 四维分层对账） | Task 0 / Task 10 / Task 12 / Task 14 | Subtask 0.1, 0.6–0.7, 10.1–10.6, 12.1, 14.1–14.3 | `tests/contracts/test_database_contract_alembic.py`, `tests/integration/test_integration_api_contract.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-8 | 四层端口治理能力、CLI、工具链修复与统一错误体一致性 | Task 0 / Task 2 / Task 3 / Task 6 / Task 11 / Task 13 / Task 14 | Subtask 0.5, 0.7–0.9, 2.1–2.6, 3.4, 6.1–6.2, 11.1–11.8, 13.1–13.4, 14.5 | `tests/contracts/test_port_contract_api_contract.py`, `tests/unit/domain/ports/test_openapi_spec_ports.py`, `tests/unit/application/services/test_api_contract_service.py`, `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py`, `tests/unit/infrastructure/config/test_api_contract_wiring.py`, `tests/unit/interfaces/cli/test_contract_commands.py`, `tests/unit/interfaces/api/test_request_id.py`, `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py`（修改）, `tests/unit/architecture/test_arch_api_contract.py`, `tests/acceptance/test_acceptance_api_contract.py` |
| AC-9 | 交付物与完成清单双向对账及收尾验收 | Task 0 / Task 12 / Task 14 | Subtask 0.7–0.8, 12.5, 14.1–14.5 | `tests/acceptance/test_acceptance_api_contract.feature`, `tests/acceptance/test_acceptance_api_contract.py` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个 Task 必须独立完成 🔴红 → 🟢绿 → 🟡变异 → 🔄重构 循环，禁止将测试推迟到单独 Task。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** AC-1 ~ AC-9

> **目的：** 在编写任何生产实现代码之前，冻结契约真源（值对象、30 类变更归级表、L1–L8、端口与异常契约、网关错误响应挂载策略、CLI 契约）、编写全部契约/验收红阶段测试骨架、完成 SDD 工具链实证探针，并同步架构文档与留项台账。

- [x] Subtask 0.1: 冻结范围与真源常量——零新增领域事件（56 通道键不变）、53 事件清单、唯一新异常码 `EXCEPTION_463`、`API_VERSION = "0.1.0"`、`DEFAULT_BASELINE_WINDOW = 2`、待实现白名单（YAML 路径键口径：`/security/*` 10 操作 + `POST /search/layered`）、认证层排除集初版（按 `operationId` 索引，逐项附原因）、72 个 `operationId` 全表（小驼峰唯一、逐操作冻结；16 项排除集与 14+3 基线点名之外的操作一并命名，避免实施期自由命名漂移）、操作专属错误码冻结表 `S(op)`（按「操作专属错误响应推导法」逐操作推导）与 `INFRA_500_KINDS` 封闭清单
- [x] Subtask 0.2: 冻结数据模型（值对象字段表、`SpecValidationResult` / `SpecCheckReport` / `BatchCompatibilityReport` 形态）、核心方法契约表、30 类变更归级表（含请求逆变 / 响应协变 / 安全布尔蕴含与 Schema 规范化公理）、L1–L8 规则表、领域 `GatewayRouteTable` 驱动的网关错误响应挂载策略表、Alembic 022 规格（三表 DDL 单一真源为 `models/memory.py`，含全部 5 个索引）、18 表历史漂移冻结基线框架与对账器「归一化真源表」（`format` 一律比对 / 可空形态 / `additionalProperties` 三值格 / `204` 签名 / `default` 语义 / 请求体结构签名树）
- [x] Subtask 0.3: 编写 AC-1 门禁契约测试 `tests/contracts/test_api_contract_openapi_conformance.py`（`OpenAPIV31SpecValidator(doc).iter_errors()` 结构校验；对未建领域 linter 以 `importlib.import_module()` 字符串延迟加载，**零静态 `from src.<未建模块>`**；主规范 L1–L8 全严检、嵌入规范 `enforce_domain_error=False`；含 L1–L8 正负样本自检、路径 71 / 操作 83 / `operationId` 冻结计数、待实现白名单守卫、安全方案统一断言），运行确认红阶段失败
- [x] Subtask 0.4: 编写 AC-2/AC-3 骨架并执行 **SDD 工具链实证探针**——① `tests/contracts/test_api_contract_openapi_runtime_drift.py`（共享归一化对账器落位 `tests/contracts/_openapi_reconcile.py`，正负样本 ≥ 12 类）；② 共享运行态辅助 `tests/contracts/_schemathesis_runtime.py` 与 `tests/contracts/test_api_contract_openapi_runtime.py` / `test_api_contract_openapi_runtime_auth.py`（`from_pytest_fixture` + `_no_lifespan_asgi` + `PersistentASGITransport` 延迟加载骨架）；③ 探针四项（见 Task 0 完成标志）以 `poetry run python -c` 实测并把输出摘要落档到本 Story「调试记录」；运行确认红阶段失败
- [x] Subtask 0.5: 编写端口契约测试骨架 `tests/contracts/test_port_contract_api_contract.py`（`importlib` 延迟加载 3 个待建端口接口；先写 8 维元数据表驱动、工厂参数名 `resolver` 与模块落位、`def test_spec_loader_port_registered`[`W-01`]、`def test_spec_validator_port_registered`[`W-02`]；`TestApiContractServiceWiring`[`W-03`] 在 Task 3.1 红补、3.4 转绿——彻底消除跨 Task 实施死锁），运行确认红阶段失败
- [x] Subtask 0.6: 编写其余契约测试骨架（均以延迟加载访问未建符号，收集期零错误）——`tests/contracts/test_api_contract_compatibility.py`、`test_sap_contract_message.py`、`test_event_contract_registry.py`、`test_database_contract_alembic.py`，运行确认红阶段失败
- [x] Subtask 0.7: 编写 Gherkin 验收测试 `tests/acceptance/test_acceptance_api_contract.feature` 与步骤文件 `tests/acceptance/test_acceptance_api_contract.py`（**文件顶层零新增 `src.*` 未建模块导入**，未建符号经 `importlib.import_module()` 或 `pytest.fail` 红态占位；覆盖 AC-1~AC-9 规划的 **33 条场景** + `test_feature_scenarios_all_bound`；文件级标 `pytest.mark.xdist_group("api-contract-acceptance")`），运行确认红阶段失败
- [x] Subtask 0.8: 复核前置留项处置（`7-2-DF7` / `7-2-DF15②` / `7-2-DF28` / `7-3-OD-5` / `7-3-DF30` / `7-4-OD-25` / `7-4-DF4` / `7-5-OD-6` / `7-5-DF1` / `7-5-DF2`）与偏离声明 `OD-1`~`OD-12`，在 `_bmad-output/implementation-artifacts/deferred-work.md` 的各留项所属原节（7-2 / 7-3 / 7-4 / 7-5）追加「归宿触发：Story 7-6 实施承接」注记，并复核立项已建的 `Deferred from: 7-6-api-contract-testing-openapi` 节（含审查新增的 `7-6-DF1` 18 表历史漂移冻结基线、`7-6-DF2` Schemathesis 3.39.16 上游 bug、`7-6-DF3` 不可达 null 分支、`7-6-DF4` 账户锁定 423 语义、`7-6-DF5` `date-time` 极值与 `7-6-DF6` 存量红线债六项留项）
- [x] Subtask 0.9: 同步架构文档（**保持各文档既有行尾并以 `git diff --stat` 确认无全文件行尾改写**：`architecture.md` 与 `interface-design.md` 为 CRLF；**`sisys-uni-exception-design.md` 为纯 LF，禁转 CRLF**）——`docs/architecture/interface-design.md`（**§4.3** 补 `4.3.10 API 契约工具（sisys contract，Story 7-6）`、**§7.4** 补 `protocol_version` 字段与兼容窗口、**§8.2** 增补注记说明契约真源拆分与 `/security/*` 待实现声明态、**§14.1** 补 REST 基线与弃用周期、**§14.3** 契约测试表补「向后兼容性 / 事件契约 / 数据库契约」实现口径）；`docs/architecture/architecture.md`（项目结构树补 `src/infrastructure/contracts/`、`src/infrastructure/config/api_contract.py`、`src/interfaces/api/openapi_schema.py`、`request_id.py`、`contract_commands.py` / `contract_controller.py`，CLI `main.py` 注释「6+2 模块」更新为「九模块」）；`docs/architecture/sisys-uni-exception-design.md`（**§3.3 HTTP 映射表 L432–462** 与 **§3.3.2 完整编码分配表 L749 + 子域范围表 L854** 登记 `EXCEPTION_463`）

**完成标准/Definition of Done:**
- [x] 全部规范项冻结完毕（值对象 / 30 类归级 / L1–L8 / 端口与异常契约 / 领域驱动的网关错误响应挂载策略 / CLI 契约 / 接线清单 `W-01`~`W-14`）
- [x] 三份架构文档同步完成（各自保持原行尾）且 `openapi-spec-validator docs/api/openapi.yaml` 仍通过（Task 0 不修改规范本体）
- [x] 全部契约测试、端口契约测试与 Gherkin 验收测试运行失败（🔴 红阶段确认），且 `pytest --collect-only` 零收集错误
- [x] SDD 工具链实证探针四项结论落档

---

### Task 1: 领域层值对象、兼容性判定引擎、规范纯净度 linter、SAP 协议异常与 R1 基础端口 — 含完整 TDD 循环

**关联 AC:** AC-1, AC-4, AC-5

> ⚠️ **硬约束：** `src/domain/` 严格零第三方依赖（仅 Python 标准库与 `src.domain.*`），全中文 Google 风格 docstring，禁用 `raise ValueError`。**防呆提醒**：`tests/unit/architecture/test_hexagonal_architecture_constraints.py::test_domain_uses_only_stdlib` 对 `src/domain/` 全量动态探测 `site-packages`；`test_sqlalchemy_architecture.py` 对 `src/domain/**/*.py` 全文（含注释与 docstring）扫描 `sqlalchemy` 字串。

#### TDD 循环 A：值对象与 `OpenApiCompatibilityService`

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/value_objects/test_api_contract.py`（枚举成员数 **30/15/13/2**、`ApiChange` / `CompatibilityReport` 冻结不可变、`is_compatible` / `breaking_count` / `allowed_removal_count` 派生、`parse_api_version` 合法与前导零/非法样本抛 `EXCEPTION_201`）与 `tests/unit/domain/services/test_openapi_compatibility.py`（**30 类变更逐类正样本**：以最小基线规范为夹具，对内存副本逐类注入并断言 `kind` 与 `severity`；**≥ 10 组型变与安全易混淆对照**，重点验证响应协变[非空→可空/`integer→number`/`enum` 扩大 = `BREAKING`，可空→非空/`number→integer`/`enum` 缩小 = `NON_BREAKING`]、请求逆变、`security` OR/AND 布尔蕴含、`readOnly`/`writeOnly` 跳过、`allOf`/`const`/可空规范化、媒体类型小写归一、**`additionalProperties` 三值格 16 组对照**（请求侧 8 组 + 响应侧 8 组：`⊤→⊥`、`⊤→σ`、`σ→σ′`[含 `number→integer` 收紧与不可比互换]、`σ→⊤`、`⊥→σ`、`true→{}` 无变更）与**非空联合型变 U1–U11**（`[A]→[A,B]` 请求放宽 / 响应不兼容；`[A,B]→[A]` 请求收紧；`[number]→[number, integer]` 语言不变判无变更；`anyOf↔oneOf` 关键字互换；`cause: oneOf[$self, null] → oneOf[$self, {type,message}]` 响应不兼容；`$self` 分支经访问栈判环精确配对且真实规范 diff 不溢出）；`$ref` 自引用（`DomainErrorDetail.cause`）双侧判环不溢出且首层差异不漏报；深度 > 64 有界；报告 > 1000 条截断且 `truncated=True`；同文档 diff 零变更；`openapi` 非 3.1.0 或 `info.version` 非法抛 201） |
| 🟢 绿 | 实现 `src/domain/value_objects/api_contract.py` 与 `src/domain/services/openapi_compatibility.py`（显式栈迭代遍历；单次 `diff()` 局部字典按 `baseline_refs`/`current_refs` 记忆化不依赖 `id()`，访问栈 `(baseline_ref, current_ref)` 双侧判环；仅遍历 `HTTP_METHODS` 白名单） |
| 🟡 变异 | ① 把「响应非空→可空」误归为 `NON_BREAKING`、把「请求可空→非空」误归为 `NON_BREAKING`、把「`security` 列表新增 OR 备选方案」误归为 `BREAKING` → 确认红；② 移除深度上限或改单侧判环跳过首层差异 / 把 `additionalProperties` schema 对象坍缩为 `true` / 以分支数增减而非语言包含判定联合型变 → 确认红；③ 把 `OPERATION_REMOVED` 的弃用降级判定反转为恒降级 → 确认红；④ 立即还原确认绿 |
| 🔄 重构 | 收敛归级判定为表驱动、补齐类型注解与中文 docstring，运行 `ruff` + `mypy` |

- [x] Subtask 1.1: 🔴 红 — 编写值对象与兼容性引擎单测并运行确认失败
- [x] Subtask 1.2: 🟢 绿 — 实现值对象与 `OpenApiCompatibilityService`
- [x] Subtask 1.3: 🟡 变异 — 对归级（含型变与安全蕴含）、有界性与双侧判环执行突变注入-还原验证
- [x] Subtask 1.4: 🔄 重构 — 优化代码并通过 `ruff` + `mypy`

#### TDD 循环 B：`OpenApiSpecLinter`（L1–L8）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/services/test_openapi_spec_linter.py`（L1–L8 每条规则正负样本：L1 含 `nullable: true/false` 且排除 `example`/`x-*`；L2 空 server path 与 `/api/v10` 防误伤；L3 含 `required: true` 与 `$ref` 参数/畸形模板；L4 仅遍历 `HTTP_METHODS`；L5 覆盖 `enforce_domain_error=True/False` 双态与 `GET /system/metrics` `500 text/plain` 例外；L6 含空白与尾斜杠；L7 含 RFC 6901 `~1`/`~0` 解码、拒绝外部 `$ref` 与属性名排除；L8 空白 `summary` 拦截；`pending_operations` 输出 `METHOD path` 升序；`x-response-templates` 顶层键不产生误报；问题文案带规则前缀且去重升序） |
| 🟢 绿 | 实现 `src/domain/services/openapi_spec_linter.py`（迭代式遍历，深度上限与节点总数上限） |
| 🟡 变异 | 关闭 L1 判定 / 放行 `ErrorResponse` 引用 / 漏判 L3 `required: true` / 放行外部 `https://` `$ref` → 逐项确认红 → 还原绿 |
| 🔄 重构 | 规则表驱动、统一问题文案，运行 `ruff` + `mypy` |

- [x] Subtask 1.5: 🔴 红 — 编写 linter 单测并运行确认失败
- [x] Subtask 1.6: 🟢 绿 + 🟡 变异 — 实现 linter 并执行规则突变实证

#### TDD 循环 C：`SAPProtocolVersionError` 与 R1 基础端口契约

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写/扩写 `tests/unit/domain/exceptions/test_sap_exceptions.py`（463 构造参数含 `context_extra`、`code`、`context.protocol_version` 超长截断 64 字符、`context.supported` 转为 `list` 保真、`to_dict()`、HTTP 400；**mypy 防坑**：负向非法类型入参经 `cast(Any, ...)` 传参，零 `# type: ignore`）、`tests/unit/domain/exceptions/test_code_ranges.py`（新增 `test_sap_subdomain_range_and_registration` 覆盖四类 SAP 异常）与 `tests/unit/domain/ports/test_openapi_spec_ports.py`（两个 Protocol 的 `@runtime_checkable`、方法集、`iscoroutinefunction` 校验）；同步在 `tests/unit/interfaces/api/test_exception_handlers.py::TestExceptionHttpMap.expected_types` 增补一项（延迟 import——类未落地时红=运行期 ImportError，收集期零错误） |
| 🟢 绿 | 实现 `SAPProtocolVersionError`（`sap_exceptions.py`，含 `context_extra` 与 `list(supported)`）、`_code_ranges.py` 登记、`src/domain/exceptions/__init__.py` 导出、`exception_handlers.py::EXCEPTION_HTTP_MAP` 注册 400；实现 `src/domain/ports/openapi_spec_loader.py` 与 `src/domain/ports/openapi_spec_validator.py` |
| 🟡 变异 | 把 463 改到 `gateway` 段 / 删除 `_CLASS_TO_SUBDOMAIN` 登记 / 把 HTTP 映射改为 500 → `test_error_code_uniqueness.py` / `test_code_ranges.py` / `test_exception_handlers.py` 逐项红 → 还原绿 |
| 🔄 重构 | 统一 `__all__`，运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 1.7: 🔴 红 — 编写 463 异常测试与 R1 端口契约单测并运行确认失败
- [x] Subtask 1.8: 🟢 绿 + 🟡 变异 + 🔄 重构 — 实现异常与两个 R1 端口，完成编码/映射突变实证并验证 `src/domain` 零外部依赖与新增领域文件覆盖率 ≥95%

**完成标准/Definition of Done:**
- [x] 值对象、兼容性引擎（30 类）、linter、`SAPProtocolVersionError` 与两个 R1 端口全部实现
- [x] 领域层零外部依赖通过 `lint-imports` 与 `test_hexagonal_architecture_constraints.py`
- [x] 新增领域文件行覆盖率 ≥95%，关键分支 100%

---

### Task 2: 基础设施层规范加载器、OpenAPI 3.1 校验适配器、装配工厂与组合根注册 — 含完整 TDD 循环

**关联 AC:** AC-8

> ⚠️ **技术实证约束：**
> - **依赖组迁移**：`openapi-spec-validator` 自 `[tool.poetry.group.dev.dependencies]`（`pyproject.toml:141`）迁入 `[tool.poetry.dependencies]` 主依赖组（版本约束 `^0.7.2` 不变），对齐 Story 6-5b 的 `reportlab` 先例（`pyproject.toml:78`——`src` 面首次消费即迁主依赖组；注：运行期 `.venv` 源自 `deploy/docker/dockerfile.l2:37-39`）；迁移后执行 `poetry lock`（Poetry 2.3.2 已无 `--no-update` 选项；默认仅刷新锁文件不升已锁定版本，**禁用 `--regenerate`**），`git diff poetry.lock` 仅允许 `openapi-spec-validator` 及其传递依赖的 `groups` 字段变化。`schemathesis`、`jsonschema` 维持 dev 组（仅测试期消费）。
> - **R3 适配器零重库顶层导入 + 异步不阻塞**：`yaml`、`openapi_spec_validator` 在适配器同步方法体内延迟导入，外层 `async` 方法统一经 `await asyncio.to_thread(...)` 调度；`ImportError` 包装为 `ConfigurationError(101)`（`context={"component": "openapi_spec_validator"}`）。
> - **组合根纪律**：三工厂 `build_openapi_spec_loader(resolver)` / `build_openapi_spec_validator(resolver)` / `build_api_contract_service(resolver)` 统一落位 `src/infrastructure/config/api_contract.py`（函数对象引用注册，天然幂等——不重蹈 `lambda` 工厂二次 `bootstrap()` 抛 `ConflictError` 的历史陷阱），`src/composition_root.py` 零私有工厂函数。**分段落地防死锁**：Task 2 仅实现并测试两个 R1 工厂，Task 3 再补第 3 个工厂与对应单测。

#### TDD 循环 A：YAML/JSON 规范加载器与校验适配器

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py`（`tmp_path` 真实文件：`.yaml` / `.yml` / `.json` / 无扩展名四类分派；YAML 锚点共享引用返回后已 `deepcopy` 解除内存别名；目录 → 202；无读权限以 `monkeypatch.setattr(..., "os.open", _deny_open)` 与目录迭代 `PermissionError` 确定性验证 → 204，**禁 `chmod 000`** 防 CI root 容器失效；体量超限 → 201、非 UTF-8 → 201、根节点为列表 → 201；`load_baselines` 按核心 SemVer 降序、空目录返回空元组、版本不可解析 → 201；校验器**报告态**：3.1.0 合法文档 `is_valid=True`、`openapi: "3.0.3"` → `is_valid=False`、多错结构非法 → `is_valid=False` 且收集多条 ≤ 50 条、每条 ≤ 256 字符不含整份文档、畸形非 dict 节点如 `paths./a.get.responses: "bad"` 不抛 `AttributeError` 正常返回可读错误、入参非 `Mapping` 抛 201） |
| 🟢 绿 | 实现 `src/infrastructure/contracts/__init__.py`、`yaml_spec_loader.py`（`YamlOpenApiSpecLoader`，`await asyncio.to_thread(self._load_sync, ...)`；`yaml.safe_load` **禁 `unsafe_load`** + 返回前 `copy.deepcopy` 解除锚点共享引用；有界读 `MAX_SPEC_FILE_BYTES + 1` 判超限；`os.open(..., O_RDONLY \| O_NONBLOCK)` + `fstat` 验 `S_ISREG` 后 `os.fdopen`，消除 FIFO 阻塞与 TOCTOU——沿用 7-5 `audit-html` 先例）、`openapi_spec_validator_adapter.py`（`OpenApiSpecValidatorAdapter`，`await asyncio.to_thread(self._validate_sync, document)`；先校验 `openapi == "3.1.0"`，再经 `OpenAPIV31SpecValidator(document)` 两阶段容错迭代：先 `schema_validator.iter_errors(document)` 最多收集 50 条，**仅首阶段零错误再跑 `root_validator(schema_path)`** 并兜底 `(AttributeError, TypeError, KeyError)`；仅格式化 `err.path` + 截断 256 字符的 `err.message`，**禁用 `str(err)`**） |
| 🟡 变异 | 去掉体量守卫 / 去掉 `copy.deepcopy` / 改用单错 `validate()`（仅返回 1 条而非多条）/ 放行 `3.0.3` / 去掉两阶段熔断触发 `AttributeError` → 逐项红 → 还原绿 |
| 🔄 重构 | 统一异常包装与 docstring，运行 `ruff` + `mypy` |

- [x] Subtask 2.1: 🔴 红 — 编写加载器与校验适配器单测并运行确认失败
- [x] Subtask 2.2: 🟢 绿 — 实现 R3 加载器与校验适配器
- [x] Subtask 2.3: 🟡 变异 — 对体量/编码/锚点解耦/两阶段容错与版本强制执行突变实证

#### TDD 循环 B：R1 装配工厂、依赖组迁移与组合根注册

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_port_contract_api_contract.py` 的 `W-01` / `W-02` 段为红（端口未注册）；编写 `tests/unit/infrastructure/config/test_api_contract_wiring.py`（**先测两个 R1 工厂**：参数名 `resolver`、落位模块、`spec.impl` 为函数对象且可重复 `bootstrap()` 幂等；第 3 个工厂单测在 Task 3.1 增补） |
| 🟢 绿 | 实现 `src/infrastructure/config/api_contract.py` 两个 R1 工厂（`build_openapi_spec_loader`、`build_openapi_spec_validator`）；`src/composition_root.py::bootstrap` 注册 `openapi_spec_loader` 与 `openapi_spec_validator`（`version="v1.0.0"`、`compatibility=()`、`Lifetime.SINGLETON`、`owner="interfaces-contract"`、`tags` 按端口清单）；执行 `pyproject.toml` 依赖组迁移与 `poetry lock`（禁 `--regenerate`） |
| 🟡 变异 | 把工厂参数改名 `r`（违反 `resolver` 契约）→ `resolve` 抛 `TypeError` → 红；改 `lifetime` 为 `SCOPED` / 改 `owner` → 端口契约测试红 → 还原绿 |
| 🔄 重构 | 运行 `ruff` + `mypy` + `lint-imports`，`W-01` / `W-02` 转绿 |

- [x] Subtask 2.4: 🔴 红 — 确认端口契约 `W-01`/`W-02` 红并编写两个 R1 装配工厂单测
- [x] Subtask 2.5: 🟢 绿 — 实现 R1 装配工厂、组合根注册与依赖组迁移
- [x] Subtask 2.6: 🟡 变异 + 🔄 重构 — 工厂契约突变实证，端口契约测试 `W-01`/`W-02` 转绿

**完成标准/Definition of Done:**
- [x] 加载器、校验适配器与两个 R1 工厂全部实现，两个 R1 端口可经 `resolve()` 解析
- [x] `poetry run pytest tests/unit/infrastructure/contracts/ tests/unit/infrastructure/config/test_api_contract_wiring.py tests/contracts/test_port_contract_api_contract.py -v` 全绿
- [x] `git diff poetry.lock` 仅含预期 `groups` 变化

---

### Task 3: 应用层 R2 端口、`ApiContractService` 编排与组合根注册 — 含完整 TDD 循环

**关联 AC:** AC-4, AC-8

#### TDD 循环 A：R2 应用端口与服务编排

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/application/services/test_api_contract_service.py`（以手写 Fake 加载器/校验器替代端口——**单元测试允许测试替身，但须 `spec=Protocol` 约束或手写薄实现**：`check_spec` 聚合结构/纯净度问题并透传 `enforce_domain_error`；`check_compatibility` 取前 `window` 个基线、零基线 → `is_compatible=False`、`window` 0/3 → 201、多基线逐对聚合 `breaking_count` 取和；`diff` 透传领域引擎）；在 `test_api_contract_wiring.py` 增补第 3 个工厂单测，并在端口契约测试红补 `TestApiContractServiceWiring`[`W-03`] |
| 🟢 绿 | 实现 `src/application/ports/api_contract.py`（`ApiContractServicePort` + 冻结 DTO `SpecCheckReport` / `BaselineCompatibilitySummary` / `BatchCompatibilityReport` + 常量再导出）与 `src/application/services/api_contract_service.py`；在 `src/infrastructure/config/api_contract.py` 追加 `build_api_contract_service(resolver)` 并在组合根注册 `api_contract_service` |
| 🟡 变异 | 把零基线分支改为 `is_compatible=True` / `window` 守卫上界改为 3 / 聚合时只取第一个基线 → 逐项红 → 还原绿 |
| 🔄 重构 | 统一 DTO 命名与 docstring，`W-03` 转绿，运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 3.1: 🔴 红 — 编写应用服务单测并红补端口契约 `W-03`
- [x] Subtask 3.2: 🟢 绿 — 实现 R2 端口、应用服务、工厂与组合根注册
- [x] Subtask 3.3: 🟡 变异 — 对报告聚合、零基线与窗口守卫执行突变实证
- [x] Subtask 3.4: 🔄 重构 — 优化代码，端口契约测试 `W-03` 转绿

**完成标准/Definition of Done:**
- [x] `resolve("api_contract_service")` 可达，运行态内省持有两个 R1 端口
- [x] 应用层新增文件覆盖率 ≥90%，`src/application` 零 `infrastructure` 依赖

---

### Task 4: 静态 OpenAPI 3.1 规范全量治理（`docs/api/openapi.yaml` 单一权威真源）— 含完整 TDD 循环

**关联 AC:** AC-1, AC-2, AC-3

> ⚠️ **治理纪律：**
> - **本 Task 仅治理静态规范与纯静态契约测试，不触碰运行时路由文件**（运行时路由改动统一归口 Task 5，消除职责重叠）。21 个 schema 漂移以运行时 Pydantic 模型为事实修正 yaml（同步体现 Task 5 审查新增的 `auth.py`/`audit.py`/`domain_dictionary.py`/`strategic_archive.py` 边界上限、`tools.py:63` 四态 `enum` 与 Round 3 形态对齐项：可空 query/body、`log_ids` 可空、`format`、`depth`、`StrictBool`）。
> - **「静态先行」为预期中间态**：Task 4 产出的静态规范须提前体现 Task 5 才落地的运行时形态（`name maxLength 50`、`older_than_days maximum 36500`、`depth max 4`、`offset max 1000000`、`version` INT4 边界、7 处 `format: uuid`、multipart 规范名、`/roles` tags、`tools` enum）——Task 4 结束时「静态 ≠ 当前运行时」是预期态，仅 AC-2 新门禁为红；Task 0.3 的 conformance 测试必须为**纯静态**（「以运行时为真源」是推导输入而非 AC-1 断言）。
> - **Negative 防漏网红线与死声明清理**：为运行时 `extra` 非 `forbid` 的模型（`DictionaryEntryCreate` / `DictionaryEntryUpdate` / `ArchiveRequest` / `CreateRoleRequest` / `UpdateRoleRequest` / `LoginRequest` / `RefreshTokenRequest` / `IntegrityVerifyRequest`）新建或对齐 schema 时**禁止**添加 `additionalProperties: false`；`POST /auth/login` 的 `423`（`openapi.yaml:217`，生产链路不可达）与 `POST /search/evaluate` 的 `422`（端口契约不抛阻断异常）为死声明须移除，`POST /search/summary` 补 `422`；删除 `openapi.yaml:1229,1262` 两处 `x-implemented: true` 噪声。
> - **属性位 `description` 与 6 键头集合逐字保护防呆**：任何批量重排/覆写脚本**严禁改写、截断、变更标点或丢弃** 15 个 `HealthDashboard*` schema（含 `_PROCESS_LOCAL_FIELDS`「本进程」标记，`test_api_contract_health_dashboard.py:202-220,415-418`）与无障碍全部请求/响应 schema（含 OAS 3.1 `$ref` 同级 `description` 与 `additionalProperties: false`，`test_api_contract_accessibility.py:343-356,383-385,471-474`）的属性位描述；`&sisys_rate_limited` 必须保留精确 6 个 header（`Retry-After`/`X-RateLimit-Limit`/`X-RateLimit-Remaining`/`X-RateLimit-Reset`/`X-Error-Code`/`X-Request-ID`）与四处 `minimum`（`1`/`1`/`0`/`0`，含 `X-RateLimit-Reset`）。
> - **路径键不带 `/api/v1` 前缀**；**不新增顶层 `tags:` 块**（仅 operation 写 `tags`）；**严格禁 `nullable`**（`true`/`false` 均禁，可空一律 `type: [T, "null"]` 或 `anyOf`/`oneOf` 含 `{type: null}`，与运行时 Pydantic 2.13.4 生成的 `anyOf` 形态经对账器等价归一）。
> - 大体量编辑建议以一次性脚本机械插入错误响应块（脚本可不入库；入库则置 `scripts/tools/` 并配单测），**最终以加载后的字典结构为唯一判据**。

#### TDD 循环 A：纯净度修复、规范拆分与死契约清理

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 运行 `tests/contracts/test_api_contract_openapi_conformance.py`，把失败清单（L1–L8 逐条、计数差异）落档为「治理前基线」 |
| 🟢 绿 | ① 41 处 `nullable: true` 全部改写为 3.1 可空形态；② `/api/v1/search/{layered,summary,evaluate}` 三条路径键去前缀（`/search/layered` 已含 `x-implemented: false` 保持不变）；③ 畸形模板 `DELETE /roles/{role_id}/permissions` 修正为 `/roles/{role_id}/permissions/{permission}`；④ `/security/integrity/verify` 对审计域 `IntegrityVerifyRequest`/`IntegrityVerifyResponse` 的误引修正为等保域 `SecurityIntegrityVerify{Request,Response}`（消除 2 个孤立 schema）；⑤ 拆出 `docs/api/openapi-embedding.yaml`（`GET /health`、`POST /v1/embeddings` 及 3 个 schema；随拆分一并治理 2 处 `nullable: true`——`EmbedResponse.sparse` 改 `type: [array, "null"]`、`EmbeddingHealthResponse.error` 改 `type: [string, "null"]`——并补 `operationId` `getEmbeddingHealth` / `createEmbeddings`；**诚实契约**：`/health` 503 按真实 `{"detail": {…}}` 包装形态声明并新增 `EmbeddingHealthErrorResponse`，`/v1/embeddings` 503 声明 `{detail: string}`、422 内联 FastAPI 原生 `{detail: [{loc, msg, type}]}`，均补 `content`）并从主规范删除；⑥ 删除死契约 `POST /documents/{document_id}/versions/snapshot`；⑦ `/security/*` 10 操作标 `x-implemented: false`（与 `POST /search/layered` 组成 11 项冻结白名单）；⑧ 安全方案统一为单一 `Bearer`，受保护 67 操作统一 `security: [{Bearer: []}]`，透传 5 操作（含 `POST /auth/logout`）统一 `security: []`；`POST /search/layered` 残留的 `security: [{OAuth2: []}, {Bearer: []}]` 清理为单一 `Bearer` |
| 🟡 变异 | 在内存副本（`copy.deepcopy`）逐一注入：`nullable: true`、双前缀路径、`ErrorResponse` 引用、缺 `operationId`、白名单外的 `x-implemented: false` 操作 → 门禁逐项红 → 还原绿 |
| 🔄 重构 | 运行 `poetry run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml` |

- [x] Subtask 4.1: 🔴 红 — 确认 AC-1 门禁红并落档治理前基线
- [x] Subtask 4.2: 🟢 绿 — 纯净度修复（`nullable`、双前缀、路径模板、误引 schema）
- [x] Subtask 4.3: 🟢 绿 — 拆分嵌入微服务规范、删除死契约、标注待实现白名单

#### TDD 循环 B：补齐 28 个零契约操作、schema 漂移对齐、`operationId` 全量与错误响应治理

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 AC-1 门禁仍红（操作计数、`operationId`、L5、L8） |
| 🟢 绿 | ① 依运行时 `create_app().openapi()` 为事实补齐 28 个操作（请求/响应 schema 以运行时 Pydantic 模型字段、`required`、可空形态为准；15 个可选 query 参数写为可空 `type: [T, "null"]`，3 个可选 requestBody 为 `required: false` + `anyOf: [$ref, {type: "null"}]` 且 logout 改引用组件 `LogoutRequest`，`IntegrityVerifyRequest.log_ids` 对齐可空；3 个 multipart 上传端点声明 `multipart/form-data` 并使用规范名 `DocumentUploadMultipartRequest` / `BatchUploadMultipartRequest` / `ChunkedUploadPartMultipartRequest`；`GET /system/metrics` 声明 `text/plain` 200 响应、`403` 来源网络限制与 `500 text/plain`（唯一非 JSON 例外四元组，`tags: [monitoring]`））；② 21 个共有 schema 漂移逐一对齐（含 `AuditLogResponse` / `DocumentVersionSnapshotResponse` / `ToolVersionCreate` 等；`ToolVersionResponse.status` 保留四态 `enum` 对应 Task 5.3 `tools.py:63` 收窄为 `Literal`；删除 8 处多余 `format: float`）；③ 全量 `operationId` 小驼峰唯一（动词 + 资源，如 `listRoles` / `getRole` / `revokeRolePermission`）；④ **错误响应治理**：71 处 `ErrorResponse` 引用全部替换为内联 `DomainErrorResponse`；退役 `ErrorResponse` schema；按领域 `GatewayRouteTable` 口径逐操作挂载（72 操作 `400`；70 非豁免操作 `403/411/413/429`；67 受保护操作 `401`；`GET /system/metrics` 挂 `403` 且 `health`/`metrics` 豁免不挂 `411/413/429`；操作专属状态码严格按「操作专属错误响应推导法」冻结表 `S(op)` 逐操作声明（现存 48 处无 `content` 的 4xx/5xx——其中 5 处随死契约删除与嵌入规范拆分离开主规范——治理保留面 43 处全部补 `content` → `DomainErrorResponse`，含 11 个待实现操作的 20 处；`POST /auth/login` 移除死声明 423、`POST /search/evaluate` 移除死声明 422、`POST /search/summary` 补 422；`DELETE /roles/{role_id}` 声明 `404/409/422`）；`&sisys_rate_limited` 精确保留 6 键头集合）；⑤ 静态 `tags` 对齐（`/roles` 族独立为 `roles`，对应运行时移除 `auth.py:230` 路由器级 `tags` 并改为逐装饰器单元素 `tags` 在 Task 5.3 完成）；⑥ Negative 防漏网：为运行时 `extra` 非 `forbid` 模型新建/对齐的 schema 一律不加 `additionalProperties: false` |
| 🟡 变异 | 删除任一新增操作 / 把任一 `operationId` 改为重复或蛇形 / 把任一 4xx 响应体引用改回 `ErrorResponse` / 去掉某非豁免操作的 403 或 429 / 给任一 4xx 去掉 `content`（含待实现操作）/ 给 `metrics` 声明 JSON 500 / 保留 `x-implemented: true` / 给 `DictionaryEntryCreate` 加 `additionalProperties: false` → 门禁逐项红 → 还原绿 |
| 🔄 重构 | 同步既有纯静态 API 契约测试（清单见「全仓回归面清单」——含 `test_api_contract_accessibility.py:382` `OAuth2→Bearer`、`test_api_contract_audit.py`、`test_api_contract_rest_api.py:116`、`test_api_contract_health_dashboard.py:291`、`test_api_contract_document_version.py` 删 6 个死契约测试并保留 4 个版本查询测试去掉 `:122-123` 必填断言；同时校验运行时与静态的测试在 Task 5.6 随运行时对齐一并转绿） |

- [x] Subtask 4.4: 🟢 绿 — 补齐 28 个零契约操作并对齐 21 个 schema 漂移与全量 `operationId`
- [x] Subtask 4.5: 🟢 绿 — 错误响应治理（`ErrorResponse` 退役 + 按 `GatewayRouteTable` 逐操作挂载）与安全方案 / 静态 `tags` 对齐
- [x] Subtask 4.6: 🟡 变异 — 逐类注入纯净度与结构违规样本，确认门禁判别力
- [x] Subtask 4.7: 🔄 重构 — 同步既有纯静态契约测试，冻结治理后计数常量（精确 71 路径 / 83 操作）

**完成标准/Definition of Done:**
- [x] `tests/contracts/test_api_contract_openapi_conformance.py` 全绿
- [x] 既有 16 个 `test_api_contract_*.py` **全部**零回归（纯静态 7 个：`audit` / `equilibrium` / `layered_retrieval` / `rbac` / `relevance_evaluation` / `summary` / `api_gateway`；运行时耦合 9 个的既有断言均为「存在性」风格[`len(security) > 0`、`"200" in responses`]，不在 Task 4 改动域内；`test_api_contract_embedding.py` 仅做行为型断言[真实 200/503/422 符合静态 schema]，运行时声明断言归 Task 5.4）；`_openapi_reconcile.py` 与 conformance 自检的加载函数返回前 `copy.deepcopy`（PyYAML 别名为同一 dict，原地改 4xx 块会跨 70 操作串扰）
- [x] `openapi-spec-validator` 对两份规范退出码 0

---

### Task 5: 运行时 Schema 真实化与「运行时 ↔ 静态」零漂移门禁 — 含完整 TDD 循环

**关联 AC:** AC-2

> ⚠️ **技术实证约束：**
> - FastAPI `0.111.1` 的 `create_app()` 当前裸构造（`api_app.py:63`），默认 `title="FastAPI"`、自动生成 `422 HTTPValidationError` 与 `OAuth2PasswordBearer` 方案。运行时生成器经 `fastapi.openapi.utils.get_openapi(...)` 取基础文档后**集中后处理**，并挂接为 `app.openapi = functools.partial(build_openapi_schema, app)` 形态的缓存函数（保持 FastAPI 的 `setup()` 对 `/openapi.json` 的惰性调用契约；`GATEWAY_DOCS_ENABLED=false` 时 4 条文档路由仍不注册——既有开关语义不变）。
> - **领域单一真源驱动**：`src/interfaces/api/openapi_schema.py`（R4）调用 `src.domain.services.gateway_route_policy.build_default_route_table()`（R1，interfaces → domain 合法）统一驱动逐操作网关错误响应（400/401/403/411/413/429，豁免端点不挂 411/413/429、`metrics` 挂 403）与 `security` 声明（透传 5 操作强制 `security: []`，修正 `POST /auth/logout` 因 `Depends(oauth2_scheme)` 产生的误标）；操作专属 `responses=` 一律按「操作专属错误响应推导法」冻结表在路由装饰器新增（`monitoring.py` 补 `operation_id` 与 `responses={500: {"description": "指标采集失败（Prometheus 文本）", "content": {"text/plain": {"schema": {"type": "string"}}}}}`，`tags` 保持运行时事实 `["monitoring"]`）。
> - **精准 422 剥离与双名 schema 防护**：仅删除 `responses["422"]` 中 schema 为 `{"$ref": "#/components/schemas/HTTPValidationError"}` 的 FastAPI 自动生成项，以及 `components.schemas` 中的 `HTTPValidationError` / `ValidationError`；**完整保留**路由显式声明的业务 `422 DomainErrorResponse`；`get_openapi(...)` 显式传 `separate_input_output_schemas=False`（实测对现网 110 schema 逐字节零差异），且 `DomainErrorResponse` **禁止**作任何路由的 `response_model`（FastAPI 0.111.1 对同时作 `response_model` 与 `responses=` 的模型产出 `X-Input`/`X-Output` 双名 schema）。
> - **`DomainErrorDetail` 递归模型五项硬契约**：① `shared_models.py` 顶部声明 `from __future__ import annotations`，类定义后立即调用 `DomainErrorDetail.model_rebuild()`；② `context: dict[str, Any]` 无默认值保持必填，`cause: DomainErrorDetail | dict[str, str] | None = None`；③ `_patch_domain_error_detail_schema` **必须动态从 `schema["properties"]["cause"]` 的 `anyOf`/`oneOf` 提取 Pydantic 内部预生成的 `self_ref`**（严禁硬编码 `"#/components/schemas/DomainErrorDetail"`，否则直接调 `model_json_schema()` 抛 `KeyError`；同时必须 `pop("default", None)` 并把第二分支显式改写为 `{"type": "object", "required": ["type", "message"], "properties": {"type": {"type": "string"}, "message": {"type": "string"}}}`——Pydantic 为 `dict[str, str]` 原生生成的 `additionalProperties: {type: string}` + `default: null` 与静态 `openapi.yaml:3073-3105` 及 `test_api_contract_api_gateway.py:110-112` 硬锁结构不符）；④ `openapi_schema.py` 注入 `DomainErrorResponse` 时将返回字典中的 `"$defs"` 提升至 `components.schemas` 平级，零 `"$defs"` 残留、零孤立 `DomainErrorCause`；⑤ 序列化过 JSON Schema 校验统一使用 `model_dump(exclude_none=True)`（裸 `model_dump()` 输出 `"cause": None` 会被无 `null` `oneOf` 拒绝）。
> - **碰撞与自动名消歧（统一收口于 `openapi_schema.py`，不改源模型类名）**：4 个 `Archive*` 碰撞名（`AuditArchiveRequest` / `AuditArchiveResponse` / `StrategicArchiveRequest` / `StrategicArchiveResponse`）与 3 个 FastAPI multipart 自动名 `Body_*`（`DocumentUploadMultipartRequest` / `BatchUploadMultipartRequest` / `ChunkedUploadPartMultipartRequest`）在后处理中统一重命名并同步更新全部 `$ref`。
> - **审查新增最小面收敛（保留单工厂零破坏）**：① `auth.py` **保留 `create_auth_router` 单工厂不拆分**（保护 `test_integration_auth_api_endpoints.py`、`test_api_contract_rest_api.py:461` 等既有单工厂调用方），仅移除 `auth.py:230` 路由器级 `tags=["authentication"]`，改为 4 个 `/auth/*` 装饰器显式标 `tags=["authentication"]`、7 个 `/roles/*` 装饰器显式标 `tags=["roles"]`；② `auth.py` 新增私有 `_parse_role_id(role_id: str) -> UUID` 捕获 `ValueError` 转 `ValidationError(201)`（400）替换 5 端点 7 处裸 `UUID(role_id)`、修正 `DELETE /roles/{role_id}` 装饰器 `responses=` 补 `422`/`409`、收紧角色请求模型字段长度与条数对齐 DB 列宽（`name ≤ 50`、`description ≤ 200`、`permissions` 元素 `1..50` 最多 100 项，`AssignPermissionRequest.permissions`（`auth.py:146-155`）同口径）并在 `role_repository.py:188` 用 `dict.fromkeys(permissions)` 保序去重；`CreateRoleRequest.is_system_reserved`（`:103`）与 `UpdateRoleRequest.is_active`（`:119`）收紧 `StrictBool`（实测 Negative 漏网 5/10000）；`/auth/login` 装饰器移除死声明 `423`（`auth.py:242`）；③ `audit.py:113` `ArchiveRequest.older_than_days: StrictInt = Field(default=30, ge=1, le=36500)`；`domain_dictionary.py:59,370` `version` 加 PG `INT4` 上限（`2_147_483_646`/`2_147_483_647`），`DictionaryEntryCreate`/`DictionaryEntryUpdate` 的 `active`（`:43,58`）收紧 `StrictBool`（实测 Negative 漏网 3/10000）；`strategic_archive.py:209` `offset` 加 `le=1_000_000`；`document_upload.py:182,238` `NamedTemporaryFile` 仅取安全扩展名；④ `tools.py:63` 将 `ToolVersionResponse.status: str` 收窄为内联 `Literal["pending", "canary", "stable", "deprecated"]`（对齐领域 `ToolVersionStatus` 与静态规范，保护 `test_api_contract_tools.py:105` 零修改）；⑤ `summary.py` / `relevance_evaluation.py` / `traceability.py` 移除 `nonlocal` 永久闭包缓存，统一「注入优先，否则每次 `get_resolver().resolve(...)`」（零回归，消除跨测试脏事件循环与 `auth_service` 固化）；⑥ 7 处 UUID 语义的 `str` 参数经 `Annotated[str, Path/Query(..., json_schema_extra={"format": "uuid"})]` 补 `format: uuid`（5 个 `/roles/{role_id}*`、`GET /audit/archive/status` 的 `log_id`、`GET /audit/logs/{log_id}`；`format` 为注解不改解析与 400 语义，保护 `test_api_contract_audit.py:170` 零修改）；`GET /plans/{plan_id}/trace` 的 `depth` 改 `Query(default=4, ge=1, le=4)`（真实合法值域 `{1,2,3,4}`）；嵌入服务 `embedding_api_server.py` 补 `operation_id="getEmbeddingHealth"` / `"createEmbeddings"` 与 `/health` 的 `responses={503: ...}`（W-07）。
> - **`interfaces` 层禁令**：`openapi_schema.py` 零 `composition_root` / `infrastructure` / `entrypoints` 导入（含 `TYPE_CHECKING`）。

#### TDD 循环 A：集中式 OpenAPI 生成器与共享错误模型

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_openapi_schema.py`（以最小真实 `FastAPI` + 含受保护/透传/`logout`/豁免/`metrics`/业务 422/multipart 探针应用：`title` / `version` / `openapi` / `servers`；安全方案键集合 == `{"Bearer"}`；零 `HTTPValidationError` / `ValidationError` / `ErrorResponse` 且业务 `422 DomainErrorResponse` 保留；`POST /auth/logout` 强制 `security: []`；`GatewayRouteTable` 驱动错误响应[70 非豁免含 403/411/413/429、67 受保护含 401、`metrics` 含 403 不含 411/413/429、`health` 不含 403/411/413/429]；4 个碰撞类名与 3 个 `Body_*` 重命名；`DomainErrorDetail` 三态测试：① 独立 `DomainErrorResponse.model_json_schema()` 含 `#/$defs/DomainErrorDetail` 无 `KeyError` 且三态 `model_dump(exclude_none=True)` 通过校验、② 零错误路由探针 app 经 `build_openapi_schema(app)` 后 `components.schemas` 平铺两模型且零 `"$defs"` 与零 `DomainErrorCause`、③ 反证：裸 `model_dump()`（`cause=None`）被 schema 拒绝；④ patch 后 `cause` 为无 `default`、无 `null` 的两分支 `oneOf` 且第二分支为 `required: ["type", "message"]` + `properties` 对象；⑤ `components.schemas` 键集合零 `-Input`/`-Output` 后缀） |
| 🟢 绿 | 实现 `src/interfaces/api/openapi_schema.py` 与 `src/interfaces/api/shared_models.py`（`DomainErrorDetail` / `DomainErrorResponse`；`ErrorResponse` 暂留待 5.3 迁移后删除）；`src/entrypoints/api_app.py::create_app` 挂接 |
| 🟡 变异 | 恢复自动 `HTTPValidationError` 422 / 误删显式业务 422 / 漏注入非豁免 403 或 429 / 把 `Bearer` 换回 `OAuth2PasswordBearer` / 把 `POST /auth/logout` 保留 `security` / 在 `_patch_domain_error_detail_schema` 硬编码 `$ref` / 漏 `pop("default")` 或保留 Pydantic 原生 `additionalProperties` 第二分支 → 单测红 → 还原绿 |
| 🔄 重构 | 策略表驱动，运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 5.1: 🔴 红 — 确认零漂移门禁红清单并编写生成器单测
- [x] Subtask 5.2: 🟢 绿 — 实现集中式 OpenAPI 生成器与共享错误模型并在 `create_app` 挂接

#### TDD 循环 B：全路由 `operation_id` / `responses=`、`auth.py` 逐装饰器 `tags`、边界加固与零漂移转绿

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_api_contract_openapi_runtime_drift.py` 仍红（`operationId`、错误响应、碰撞与 `Body_*` schema、`/roles` tags、`tools.py` status enum）；在 7 个既有单测文件红补边界与反闭包回归用例：`test_auth_endpoint_exceptions.py`（5 处非法 `role_id` 400 + 角色字段超长 400 + `is_system_reserved`/`is_active` 非布尔值返 400）、`test_role_repository.py`（重复权限 `["a","a"]` 幂等保序）、`test_audit_endpoint.py`（`older_than_days > 36500` 与 `True` 返 400）、`test_domain_dictionary_api.py`（`version` 越 `INT4` 返 400 与 `active` 非布尔值返 400）、`test_archive_routes.py`（`offset > 1_000_000` 返 400）、`test_document_upload_routes.py`（含 `/` 文件名不抛 500）、`test_summary_routes.py`（3 检索路由替换 `auth_service` 即时感知） |
| 🟢 绿 | 其余 66 个路由装饰器显式补齐 `operation_id`（`accessibility.py` 6 个已有且无需改动，72 操作与静态逐操作相等）；操作专属 `responses=` 迁移为 `DomainErrorResponse`（含 `equilibrium_security.py` **22 处**、`auth.py` 12 处 + `DELETE /roles/{role_id}` 补 422/409）；`auth.py` 保留 `create_auth_router` 单工厂、移除路由器级 `tags` 改为 4 个 `/auth/*` + 7 个 `/roles/*` 逐装饰器单元素 `tags`，并落地 `_parse_role_id`、角色长度上限（含 `AssignPermissionRequest.permissions`）与 `role_repository.py:188` `dict.fromkeys()`、`StrictBool` ×4、7 处 `format: uuid` 注解、`depth` 边界、`/auth/login` 移除死声明 423、全部 72 操作按冻结表 `S(op)` 新增操作专属 `responses=`、`monitoring.py` 补 `operation_id` 与 `500 text/plain`、嵌入服务 `operation_id` ×2 与 503 `responses=`；落地 `audit.py` / `domain_dictionary.py` / `strategic_archive.py` / `document_upload.py` 边界与安全扩展名、`tools.py:63` 四态 `Literal` 及 3 个检索路由去 `nonlocal` 闭包缓存；同步 `tests/unit/interfaces/api/test_health_dashboard_routes.py:384`（`operation_id` 断言）并复核 `test_app.py`、`test_integration_auth_api_endpoints.py` 与 `test_arch_api_gateway.py` 零回归；**5.3 内部执行顺序（防自拆）**：① `operation_id` ×66（纯增量）→ ② `tools.py` 四态 `Literal`、`monitoring.py` 与嵌入服务声明 → ③ 边界加固 + 7 项既有单测转绿 → ④ `_parse_role_id` + 逐装饰器 `tags` + 7 处 `format` + `depth` → ⑤ 去 `nonlocal` 闭包 → ⑥ 按冻结表 `S(op)` 迁移 `responses=`（含 `ErrorResponse` → `DomainErrorResponse` 共 36 处引用：`auth.py` 13 处[12 处 `responses` + 1 处 import]、`equilibrium_security.py` 23 处[22 + 1 处 import]）→ ⑦ **最后**删除 `ErrorResponse` 与两文件残留 import |
| 🟡 变异 | 改坏一个 `operation_id` / 删除一个路由的 `responses` 404 / 把某响应模型字段改为可选 / 还原 `_parse_role_id` 为裸 `UUID()` / 还原 `older_than_days` 为无上限 `int` → 零漂移门禁与单测逐项红 → 还原绿 |
| 🔄 重构 | 共享归一化对账器 `_openapi_reconcile.py` 按「归一化真源表」收敛（忽略 `title`/`description`/`example(s)` 与响应属性 `default`；比对参数 `default`、`required` 集合、有序 `enum` 与 `format`；等价归一 `anyOf[T, null]` 与 `type: [T, "null"]`、解包单元素 `allOf`、`additionalProperties` 三值格与 schema 对象递归、`204` 签名 `None`、请求体结构签名树；`visiting` 栈判环），零漂移门禁与全部 `test_api_contract_*.py` 全绿；实测落档 400/401/403 行为一致性 |

- [x] Subtask 5.3: 🟢 绿 — 全路由 `operation_id` 与按冻结表 `S(op)` 新增操作专属 `responses=`、`auth.py` 逐装饰器 `tags`（不拆 router）与 `_parse_role_id`、`tools.py` 四态 `Literal`、边界加固（含 `StrictBool` ×4 / 7 处 `format: uuid` / `depth`）及 3 检索路由去 `nonlocal` 缓存、`monitoring.py` 与嵌入服务声明同步
- [x] Subtask 5.4: 🟢 绿 — `test_health_dashboard_routes.py` 与 7 项边界单测转绿，并复核 `test_app.py` / `test_integration_auth_api_endpoints.py` / `test_arch_api_gateway.py` 零回归
- [x] Subtask 5.5: 🟡 变异 — 运行时声明与 UUID 守卫突变实证（`operationId` / 字段 / 错误码 / 400 守卫）
- [x] Subtask 5.6: 🔄 重构 — 零漂移门禁与全量 `test_api_contract_*.py` 转绿并落档行为一致性实测

**完成标准/Definition of Done:**
- [x] `tests/contracts/test_api_contract_openapi_runtime_drift.py` 全绿（双向零漂移）
- [x] `tests/unit/interfaces/api/test_openapi_schema.py` 全绿，`src/interfaces/api/openapi_schema.py` 覆盖率 ≥90%
- [x] `create_app()` 多次调用幂等、`lint-imports` 5/5

---

### Task 6: 统一错误体一致性修复与 Schemathesis 运行态契约测试 — 含完整 TDD 循环

**关联 AC:** AC-3, AC-8

> ⚠️ **SDD 工具链实证约束（Task 0.4 探针结论为准，全部沉淀于共享辅助模块 `tests/contracts/_schemathesis_runtime.py`）：**
> - **OAS 3.1 与 UUID 格式**：模块加载期调用 `schemathesis.experimental.OPEN_API_3_1.enable()` 与 `schemathesis.openapi.format("uuid", st.uuids().map(str))`（**绝不覆写**内置 `"date-time"`，避免数百条警告）。
> - **导入期零副作用 + `PersistentASGITransport` + `_no_lifespan_asgi(app, peer_ip)`**：
>   - 模块顶层不得调用 `create_app()`；以 `schemathesis.from_pytest_fixture("<fixture 名>")` + `@schema.parametrize()` 延迟加载。
>   - **规避默认 `ASGITransport` 毁池与 `"testclient"` 回退 `0.0.0.0`**：默认 `ASGITransport.send()` 每次请求新建/退出 `TestClient` 触发 `_lifespan()` → `await shutdown()` 销毁全进程连接池与事件循环，且硬编码 `client=["testclient", 50000]` 致 `GET /system/metrics` 永远 403、多 worker 限流撞 `0.0.0.0`；另裸 `FastAPI` 实例会被 `loaders.py` 误调 `fixups.fast_api.adjust_schema` 破坏 OAS 3.1 `exclusiveMinimum`。
>   - 统一包装 `_no_lifespan_asgi(app, peer_ip)`（拦截 `lifespan` 握手、`http` 注入 `scope["client"] = (peer_ip, 50000)` 且非 `FastAPI` 实例自动避开 `fast_api` fixup）+ 夹具级单 `StarletteTestClient(wrapped_app, raise_server_exceptions=False)` + `PersistentASGITransport(RequestsTransport)` 覆写 `schema.transport`；以 `schemathesis.from_path(spec_path, app=wrapped_app, validate_schema=True, generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False))` 加载（不覆写 `base_url` 复用 `/api/v1`；`allow_x00=False` 防 PG UTF-8 拒 `\x00` 抛 500）。
>   - **Schemathesis 3.39.16 API 落点（实测）**：① 传输模块为 `schemathesis.transports`（复数）；`ASGITransport` 为 `@dataclass(app)`，其 `send()` 每次新建 `TestClient`——`PersistentASGITransport` 须继承 `RequestsTransport` 并在 `send()` 中直接委派 `RequestsTransport.send(self, case, session=self._client, base_url=case.get_full_base_url(), ...)`，**禁止**继承 `ASGITransport` 后调用 `super().send()`；② `from_pytest_fixture` 产出的 `LazySchema` 无 `transport` 字段——须在 fixture 内对 `from_path(...)` 返回的具体 schema 覆写 `schema.transport`，再 `schema = schema.exclude(operation_id=[...])`（`exclude()` 返回新实例须重赋值）并返回该 schema；③ `GenerationConfig` 自 `schemathesis.generation` 导入；④ `schema.get_all_operations()` 产出 `Union[Ok, Err]`——须 `isinstance(res, Ok)` 收窄后再 `.ok()`（`Err` 无 `ok()`，否则 mypy `union-attr`）。
> - **全量 `Resolver` 快照 + 7 步逆序 Teardown**：暂存并弹出 `resolver._instances` 中除 **10 个 `_PRESERVED_SINGLETON_PORTS`**（6 个 bootstrap 事件处理器：`document_version_handler`/`chunk_indexing_handler`/`semantic_chunking_handler`/`archive_validity_handler`/`udmr_handler`/`cost_metrics_handler` + 4 个进程级全局资源：`event_listener`/`agent_tracing`/`metrics`/`latency_metrics`）外的全部键，同时暂存并清空全部 `resolver._scoped_context`；`finally` 严格按 7 步逆序（① `client.portal` 存活期仅关闭新建 PG/Redis/Qdrant/Neo4j/Embedding 池 → ② `client.__exit__` 退出 `BlockingPortal` → ③ 还原 `_instances`/`_scoped_context` → ④ `mp.undo()` → ⑤ 认证层 `DROP DATABASE sisys_contract_st_<uuid8> WITH (FORCE)` → ⑥ 删除本次 `peer_ip` Redis 限流键 → ⑦ 汇总异常）。
> - **排除策略与 16 项精确排除集**：一律用 `schema.exclude(operation_id=...)` 剔除 11 个待实现白名单操作与精确 **16 项** `_STATEFUL_EXCLUDED_OPERATIONS`（D-7 既有 8 项：`generatePlan`/`runAgent`/`executeTool`/`evaluateSearch`/`generateSummary`/`traceClaim`/`recoverCheckpoint`/`parseDocument` + 4 个 `/crawler/*` 外部 `:8900` 恒 503 + 4 个写共享 MinIO 端点：`archivePlan`/`uploadDocument`/`uploadDocumentsBatch`/`initChunkedUpload`），认证层覆盖精确 **56** 操作（`72 - 16`）；另将 2 个慢操作 `getSystemDashboard` / `login` 从主 schema 剔除并由专属控例用例覆盖（合并计数 == 72 / 56）。
> - **认证注入、四桶 Negative 分流与双守卫 2xx 基线**：
>   - 每次调用前先执行 **`if case.headers is None: case.headers = {}`**（规避 3.39.16 `ignored_auth → _set_auth_for_case` 对 `None` 抛 `TypeError`），再 `case.call_and_validate(headers={**case.headers, "Authorization": f"Bearer {token}"}, ...)`；**`POST /auth/logout` 独立签发一次性专用 JWT**；`schema.get_all_operations()` 返回 `Result` 须 `res.ok()` 解包。
>   - 56 操作互斥完备 Negative 分流（`11 + 7 + 26 + 12 == 56`）：**11 个原生 Schemathesis Negative**（显式 `allowed_statuses` 纳入 `410` 等本 API 真实拒绝码；Task 4/5 每次改动请求模型后以固定种子重跑每端点 ≥1000 例变异体并断言零漏网 2xx——`StrictInt`/`StrictBool` 收紧与静态 `log_ids` 可空对齐为前提，实测 Pydantic 2 宽容强转 `True→1`/`0→False`/`'yes'→True`）+ **B1（7 个零路径纯 query：4 可选 + 3 必填，命中 `schemathesis/specs/openapi/_hypothesis.py:109-110` bug）**确定性负向 + **B2（26 个 `string`/`uuid` 路径参数 `Unsatisfiable`：24 返 400 + 2 无约束返 404）**确定性负向 + **B3（1 个可选 body `POST /auth/logout` 返 400 + 11 个零输入无参操作归行为一致性层）**。
>   - 慢操作控例：`_OPERATION_MAX_EXAMPLES = {"getSystemDashboard": 1, "login": 5}`（主 schema 排除后由专属 `@settings(max_examples=...)` 用例覆盖，合并计数 == 72 / 56）。
>   - 双守卫必然 2xx 基线（空临时库 100% 确定性可达）：**14 个受保护必然 2xx**（`getCurrentUser`/`listRoles`/`getSystemDashboard`/`getAccessibilityPreferences`/`resetAccessibilityPreferences`/`getAccessibilityTokens`/`runArchiveStalenessCheck`/`queryBlmChainTrace`/`listCheckpoints`/`searchAuditLogs`/`archiveAuditLogs`/`refreshDictionary`/`listDictionarySnapshots`/`createDictionarySnapshot`）+ **3 个透传必然 2xx**（`getSystemHealth`/`getSystemMetrics`/`logout`），断言 17/17 命中且受保护操作零非预期 401/403；**基线成立前置条件**：夹具显式设置 `EMBEDDING_API_URL` 为非空合法地址（否则 `runArchiveStalenessCheck` / `queryBlmChainTrace` / `listCheckpoints` 因 `embedding_service` 构造期 `ValidationError` 返 400）、令牌 `username` ≤ 100 字符（`createDictionarySnapshot` 的 `created_by` 落 `String(100)`）、`archiveAuditLogs` 依赖 Task 5 的 `StrictInt + le=36500` 落地、`getSystemMetrics` 依赖 `GATEWAY_METRICS_ALLOWED_NETWORKS` 含对端 IP（13 个只读端点已在真实空表环境实测 200，4 个写端点经源码确证）。
> - **不使用 `fast_api` fixup**（3.39.16 无 `schemathesis.fixups.load`；`fast_api` fixup 与 multipart 无关且破坏 OAS 3.1 `exclusiveMinimum`）。
> - **确定性与限流**：`hypothesis.settings.register_profile("sisys_contract", max_examples=int(os.getenv("SISYS_CONTRACT_MAX_EXAMPLES", "25")), deadline=None, derandomize=True, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much])`；全部 **4 档 8 个** `GATEWAY_RATE_LIMIT_*` 放宽 + `GATEWAY_METRICS_ALLOWED_NETWORKS` 包含 `198.18.0.0/15`（另单列默认配置用例验证非白名单 IP 返回 403）；独立小桶 app 实例验证 429 契约。

#### TDD 循环 A：网关 500 兜底体与 `X-Request-ID` 清洗一致性（清偿 `7-5-DF1` / `7-5-DF2` / `7-3-DF30`）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 改写 `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py::test_non_domain_exception_renders_500_shape` 存量反断言（500 体增 `"context": {}`；响应头含 `X-Error-Code: EXCEPTION_999` 与清洗后 `X-Request-ID`；保持 `test_internal_error_logs_a_quoted_request_id` 零回归）并新建承载类 `TestGatewayRejectionRendering`[`W-08`]；编写 `tests/unit/interfaces/api/test_request_id.py`（合法值原样返回；非 `None` 标量经 `str()` 兼容 `12345 → "12345"`；空白 / 非 ASCII / 控制字符 / 长度 129 / `None` → `None`；`ExceptionContextMiddleware` 对非法值回退生成 UUID 且响应头 == `request.state.request_id`；`ApiGatewayMiddleware.dispatch` 与 `exception_handlers.py` 两入口经 AST 守卫共用 `sanitize_request_id`，零私有重复实现） |
| 🟢 绿 | 新建 `src/interfaces/api/request_id.py::sanitize_request_id`（`if raw is None: return None; text = raw if isinstance(raw, str) else str(raw)` + `re.fullmatch(r"[\x21-\x7e]{1,128}", text)`；`exception_handlers.py::_sanitize_request_id` / `_extract_request_id` 迁移为复用）；`exception_context.py` 清洗并回退生成 UUID；`api_gateway.py::dispatch` 清洗并回退 `"unknown"`；`api_gateway.py::_reject` 500 兜底体与响应头使用清洗后 `safe_id` 并补 `"context": {}` 与 `X-Request-ID` 头（`logger.exception` 保留 `_quoted(request_id)` 防日志注入且兼容既有单测） |
| 🟡 变异 | 去掉中间件清洗 / 把正则放宽为 `.*` / 删除网关 500 体的 `context` 或 `X-Request-ID` → 逐项红 → 还原绿 |
| 🔄 重构 | 同步 `docs/api/openapi.yaml` 的 `components.headers.XRequestId` 描述为「清洗后回显」语义（**OD-9**），运行 `ruff` + `mypy` |

- [x] Subtask 6.1: 🔴 红 — 改写网关 500 兜底存量反断言并编写 `X-Request-ID` 清洗测试
- [x] Subtask 6.2: 🟢 绿 + 🟡 变异 + 🔄 重构 — 实现共享清洗函数、双中间件清洗与网关 500 兜底补全

#### TDD 循环 B：Schemathesis 匿名层（全部 72 已实现操作）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | `tests/contracts/test_api_contract_openapi_runtime.py`：按需探活 Redis / PG（不可达动态 skip）→ 构造真实 `create_app()`（JWT 密钥注入 + 4 档 8 个限流放宽 + 定向端口隔离）→ `from_pytest_fixture` + `from_path(..., app=app)` 延迟加载 + `exclude(operation_id=_PENDING_OPERATION_IDS)` → `@schema.parametrize()` + `case.call_and_validate()`；附「操作覆盖数 == 72」「67 受保护操作返 401 + `WWW-Authenticate`」「`GET /system/metrics` 覆盖白名单 IP 200 `text/plain` 与默认非白名单 IP 403 `DomainErrorResponse`」及「白名单操作已剔除」守卫 |
| 🟢 绿 | 首轮运行暴露的契约不符逐项处置：**文档与实现不一致且实现合理 → 修静态规范**（回 Task 4 同步既有契约测试）；**实现缺陷 → 记录并按「范围边界表」判定是否本 Story 修复**。直至匿名层全绿 |
| 🟡 变异 | 在内存副本规范中：把 `GET /system/health` 的 200 响应字段类型改错 → `response_schema_conformance` 红；给某操作移除 401 声明 → `status_code_conformance` 红；临时让探针路由返回未声明 503 → `not_a_server_error` 红；还原绿 |
| 🔄 重构 | 固化探活/隔离夹具为模块内 `Shared Fixtures`，落档耗时实测 |

- [x] Subtask 6.3: 🔴 红 — 编写 Schemathesis 匿名层测试并运行确认失败
- [x] Subtask 6.4: 🟢 绿 — 匿名层转绿（逐项处置契约不符）

#### TDD 循环 C：Schemathesis 认证 Positive/Negative 层与行为一致性层

| 阶段 | 动作 |
|---|---|
| 🔴 红 | `tests/contracts/test_api_contract_openapi_runtime_auth.py`：复用 `_schemathesis_runtime.py`（独立临时 PG 库 + 全量 `Resolver` 快照 7 步逆序 teardown + `PersistentASGITransport` + `GenerationConfig(with_security_parameters=False, allow_x00=False)` + `if case.headers is None: case.headers = {}` + `headers=`，`POST /auth/logout` 签发一次性专用 JWT）；冻结精确 **16 项** `_STATEFUL_EXCLUDED_OPERATIONS`（不含 5 个 `/roles/{role_id}*` 与 2 个安全返 410 分片续传/完成端点）并断言「排除集 ⊆ 规范已实现 `operationId` 集」；Positive 覆盖全部 **56** 非排除操作（`getSystemDashboard`/`login` 走 `_OPERATION_MAX_EXAMPLES`）+ 互斥四桶 Negative（`11 + 7 + 26 + 12 == 56`）；双守卫必然 2xx 基线（14 受保护 + 3 透传 = 17/17）；夹具前置：`EMBEDDING_API_URL` 非空合法、令牌 `username` ≤ 100 字符；原生 Negative 显式 `allowed_statuses` 含 `410`；行为一致性：400 / 401 / 403（role_routing + injection + metrics 来源网络）/ 411 / 413 / 429（独立小桶实例）/ 500（探针 app，`raise_app_exceptions=False`）七类真实响应体逐一过 `DomainErrorResponse` 校验 |
| 🟢 绿 | 逐项处置至全绿；落档「认证层覆盖数 = 56（`72 − 16`），预计耗时 30–45s」 |
| 🟡 变异 | 把排除集中某 LLM/外部依赖操作移回 → 运行期 5xx/503 暴露 → 红（还原）；去掉 `headers=` 令牌注入（0/14 命中）或将令牌降权非 admin（11/14 命中）→ 双守卫必然 2xx 基线必红 → 还原绿 |
| 🔄 重构 | 确定性与耗时复核（连续 5 次一致、全量套件 < 5 分钟、临时库与连接池零残留），以固定种子重跑 11 个原生 Negative 端点 ≥1000 例变异体并落档零漏网基线，运行 `ruff` + `mypy` |

- [x] Subtask 6.5: 🔴 红 → 🟢 绿 — 编写认证 Positive/Negative 层与行为一致性测试并转绿
- [x] Subtask 6.6: 🟡 变异 — 检出力实证（规范篡改 / 未声明状态码 / 未声明 5xx / 排除集与成功率守卫）
- [x] Subtask 6.7: 🔄 重构 — 固化确定性配置、临时库隔离与耗时预算实测

**完成标准/Definition of Done:**
- [x] 匿名层、认证 Positive/Negative 层与行为一致性七类响应体全绿
- [x] 网关 500 兜底与 `X-Request-ID` 四处接线一致性单测全绿，`W-08` / `W-09` 承载到位
- [x] 全量 Schemathesis 套件墙钟耗时 < 5 分钟（乘 `SISYS_TEST_PARALLELISM`），连续 5 次结果一致，临时库零残留

---

### Task 7: 向后兼容性基线冻结与兼容门禁 — 含完整 TDD 循环

**关联 AC:** AC-4

#### TDD 循环 A：策略文档定稿、基线冻结与兼容门禁

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写/确认 `tests/contracts/test_api_contract_compatibility.py`：基线文件 `docs/api/baselines/openapi-v0.1.0.yaml` 存在；SHA-256 等于锁定常量 `_BASELINE_SHA256`；`current` 相对窗口内全部基线 `is_compatible is True`；`APPROVED_BREAKING_CHANGES == ()`；对账器/引擎判别力自检 |
| 🟢 绿 | **严格先改文档、再冻基线（消除哈希自拆）**：① 先在 `docs/api/openapi.yaml` 的 `info.description` 增补「兼容策略与弃用周期」段（破坏性变更须升 API 次/主版本号并在基线目录冻结上一版本；移除操作前须至少一个基线版本标 `deprecated: true`）并确认 Task 4–6 对 `openapi.yaml` 的全部变更（含碰撞与 `Body_*` schema 名、`XRequestId` 描述、Schemathesis 暴露项回修）已彻底收敛；② 再以终态 `docs/api/openapi.yaml` 逐字节复制冻结为 `docs/api/baselines/openapi-v0.1.0.yaml`（`info.version == "0.1.0"`），计算 SHA-256 写入测试常量 `_BASELINE_SHA256` |
| 🟡 变异 | 对内存副本逐类注入 **15 种 `BREAKING`** 变更 → 门禁逐项红；注入 `DEPRECATED_OPERATION_REMOVED`（基线标弃用后移除）→ 不计破坏性；篡改磁盘基线 1 字节（备份 + `finally` 自愈还原）→ 哈希红 → 还原绿 |
| 🔄 重构 | 经 R2 端口 `ApiContractServicePort.check_compatibility` 在真实基线目录联调（有效返回 `is_compatible=True` / 注入破坏性临时副本返回 `is_compatible=False`；CLI `sisys contract compat` 退出码联调归 Task 11），运行 `ruff` + `mypy` |

- [x] Subtask 7.1: 🔴 红 — 确认兼容门禁红（基线缺失）
- [x] Subtask 7.2: 🟢 绿 — 在终态 `docs/api/openapi.yaml` 的 `info.description` 补齐兼容策略与弃用周期段（冻结前完成，确保零哈希漂移）
- [x] Subtask 7.3: 🟢 绿 — 逐字节复制冻结首版基线 `docs/api/baselines/openapi-v0.1.0.yaml` 并锁定 `_BASELINE_SHA256`
- [x] Subtask 7.4: 🟡 变异 — 15 类破坏性变更逐类检出、弃用放行与基线不可变实证
- [x] Subtask 7.5: 🔄 重构 — 经 R2 端口 `check_compatibility` 在真实基线目录联调通过

**完成标准/Definition of Done:**
- [x] 基线冻结、哈希锁定、当前规范相对基线零差异零破坏性变更
- [x] `tests/contracts/test_api_contract_compatibility.py` 全绿

---

### Task 8: SAP 消息契约与协议版本兼容 — 含完整 TDD 循环

**关联 AC:** AC-5

> ⚠️ **三处绊线同步约束（改 `SAPMessage` 必须同步，否则存量测试必红）：** ① `tests/unit/interfaces/sap/test_message.py::TestFifteenFields`（字段总数 15 绊线与「5 个补充字段」命名断言）；② `tests/unit/interfaces/sap/test_bus.py`（wire format 往返）与 `tests/acceptance/test_acceptance_sap_protocol.{feature,py}`（字段数文案）；③ **`tests/acceptance/test_acceptance_agent_workflow.py:807-817`（`assert len(field_names) == 15`）与 `test_acceptance_agent_workflow.feature:93-94`（「十五个字段」）**。**架构守卫**：`bus.py` 顶层保持纯标准库 + 本仓导入（`test_arch_sap_protocol.py::test_stdlib_only_baseline`）；`src/domain/events/` 与事件通道配置零 `sap` 字串。

#### TDD 循环 A：`protocol_version` 与兼容窗口

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/sap/test_protocol_version.py`（常量存在性；`validate_supported_versions` 数学不变量正负用例[长度 0/1/2/3、跳小版本 `("1.0","1.2")`、逆序、跨主版本 `("1.0","2.1")`、前导零 `("01.0",)`、末项不符]；`check_protocol_version` 对 `"1.0"` 归一返回、对 `"2.0"` / `"0.9"` / `"01.0"` / `"1"` / `"v1.0"` / `"1.0.0"` / `""` 抛 `EXCEPTION_463` 且 `context["supported"] == ["1.0"]` 为 `list`；模块级 `bus.deserialize` 集成：16 字段往返相等、遗留 15 字段报文归一 `"1.0"`、不支持版本抛 463、`null`/`1.0` 抛 `pydantic.ValidationError`、未知键宽容忽略）；同步把 `TestFifteenFields` 改写为 `TestSixteenFields`（字段总数 16、区分 10 核心字段与 6 无默认必填字段、补充字段 6 个含 `protocol_version`、类型 `str`、默认 `"1.0"`） |
| 🟢 绿 | 实现 `src/interfaces/sap/types.py`（`SAP_PROTOCOL_VERSION`、`SAP_SUPPORTED_PROTOCOL_VERSIONS`、`validate_supported_versions`、`check_protocol_version`——纯标准库 + 领域异常，且 `check_protocol_version` 首行调用 `validate_supported_versions(SAP_PROTOCOL_VERSION, supported)` 使窗口不变量在运行期被强制）、`message.py`（新增 `protocol_version` 字段与 docstring）、`bus.py::deserialize`（模块级函数，模型校验后调用版本校验）、`src/interfaces/sap/__init__.py` 导出新符号 |
| 🟡 变异 | 删除 `deserialize` 的版本校验调用 → 不支持版本用例红；把默认值改为 `"1.1"` 而受支持集合不变或传入跨主版本 `("1.0","2.1")` → 兼容窗口守卫红；还原绿 |
| 🔄 重构 | 同步 `test_bus.py` / SAP 验收文案 / `test_acceptance_agent_workflow.{feature,py}`（15→16）/ `test_arch_sap_protocol.py` 异常定义点参数化（四类），运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 8.1: 🔴 红 — 编写协议版本与窗口不变量单测并改写字段绊线（15 → 16）
- [x] Subtask 8.2: 🟢 绿 — 实现 `protocol_version`、兼容窗口守卫与模块级 `deserialize` 校验
- [x] Subtask 8.3: 🟢 绿 — 存量三处绊线同步（`test_message.py` / `test_bus.py` / `test_acceptance_sap_protocol.*` / `test_acceptance_agent_workflow.*` / 架构守卫参数化）
- [x] Subtask 8.4: 🟡 变异 — 版本校验与兼容窗口突变实证
- [x] Subtask 8.5: 🔄 重构 — `tests/contracts/test_sap_contract_message.py` 全绿，`W-10` 承载到位

**完成标准/Definition of Done:**
- [x] SAP 消息契约测试全绿（16 字段 / 遗留兼容 / 463 拒绝面 / wire 往返 / 兼容窗口数学不变量）
- [x] `tests/unit/interfaces/sap/`、`tests/integration/test_integration_sap_protocol.py`、`tests/acceptance/test_acceptance_sap_protocol.py`、`tests/acceptance/test_acceptance_agent_workflow.py` 零回归

---

### Task 9: 领域事件契约（53 事件全量注册、规范化往返与 `Sequence`/容器类型化还原）— 含完整 TDD 循环

**关联 AC:** AC-6

#### TDD 循环 A：包级注册完整性与类型化还原

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_event_contract_registry.py` 红：包级导入后 `len(DomainEvent._registry) == 47`（期望 53）；真实事件 `HeartbeatTriggered.todo_items: Sequence[str]` 往返后由 `tuple` 退化为 `list`；在**测试函数体内动态定义且 `finally` 从 `DomainEvent._registry` 弹出**的合成样本事件（全仓 53 真实事件零 `list[UUID]`/`dict[str, Enum]` 字段，**禁模块顶层定义防污染计数与 xdist**）实证 `list[UUID]` / `dict[str, Enum]` / `tuple[UUID, Enum]` / `Sequence[UUID]` / `list[UUID] \| None` 未类型化还原，以及 `str` 传入 `Sequence[str]` 安全边界；53 个真实事件规范化往返幂等（`_SAMPLE_FACTORIES` 为 14 个零参不可构造事件提供合法参数，作为回归守卫；合成事件须显式声明 `event_type: str = field(default=..., init=False)`——注册键是 `event_type` 而非类名，`finally` 按此键弹出；字段注解只能引用测试模块顶层导入的名字，`get_type_hints` 以模块 globals 解析） |
| 🟢 绿 | ① `src/domain/events/__init__.py` 补 `saga_events` / `sandbox_events` / `tool_chain_events` / `tool_schema_events` 四模块导入与 `__all__` 导出（并补 `BackupCompletedEvent` / `EncryptionKeyRotatedEvent` 的 `__all__`）；② `base.py::_deserialize_value` 精确分派重排：① `value is None` → `None`；② 仅 `origin in (typing.Union, types.UnionType)` 逐非-None 分支递归（使 `Optional[容器]` 剥壳）；③ `origin in (list, collections.abc.MutableSequence)` → `list`；④ `origin is tuple`（变长 `Ellipsis` vs 定长 `zip`）→ `tuple`；⑤ `origin is collections.abc.Sequence`（显式排除 `isinstance(value, (str, bytes, bytearray))`）→ `tuple`；⑥ `origin in (dict, collections.abc.Mapping, collections.abc.MutableMapping)` → `dict`；⑦ 标量 `UUID` / `datetime` / `Enum` |
| 🟡 变异 | 还原 `if origin is not None:` 死分支 → 合成样本与 `HeartbeatTriggered` 均红；删除 `Sequence` 分支 → `HeartbeatTriggered` 红；删除 `__init__.py` 中任一补导入 → 注册计数红；还原绿 |
| 🔄 重构 | 同步既有事件测试中的注册计数类断言（全仓 grep `len(DomainEvent._registry)` / `_registry`），运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 9.1: 🔴 红 — 确认事件契约测试红并落档缺口清单（6 漏注册事件、`HeartbeatTriggered.todo_items: Sequence[str]` 容器退化、函数内合成样本）
- [x] Subtask 9.2: 🟢 绿 — 补齐包级注册并修复 `_deserialize_value` 死分支与 `Sequence`/`UnionType` 分派
- [x] Subtask 9.3: 🟢 绿 — 既有事件测试（28 个单测 + 14 个契约测试）与通道映射守卫同步（56 键不变）
- [x] Subtask 9.4: 🟡 变异 — 注册与类型化还原突变实证
- [x] Subtask 9.5: 🔄 重构 — 事件契约测试全绿，`W-11` 承载到位

**完成标准/Definition of Done:**
- [x] 包级导入注册 53 事件；规范化往返幂等、`Sequence[str]` 与容器元素类型化还原全绿；56 键通道双登记全量一致
- [x] `tests/unit/domain/events/`（28 文件）与既有事件契约测试零回归；`_FROZEN_EVENT_COUNT == 56` 守卫不变

---

### Task 10: 数据库契约（Alembic 全链往返、ORM ↔ 迁移四维分层对账与迁移 022）— 含完整 TDD 循环

**关联 AC:** AC-7

> ⚠️ **迁移纪律：** 已合入的 `001`–`021` **禁止修改**（`git diff --stat deploy/postgresql/alembic/versions/` 仅新增 `022_memory_tables.py`）；`022` 的 DDL 单一真源为 `src/infrastructure/storage/postgresql/models/memory.py`（须含全部 5 个索引）；`downgrade()` 精确逆序删除三表。**存量历史漂移纪律（D-5 守边界）**：18 张存量表的历史索引/约束漂移与 5 表 7 列类型漂移以精确冻结常量基线锁死（`actual == frozen`，只减不增），不反向批量修改 18 个存量 ORM 模型；`event_store`/`idempotency_records` 为运行期原生 DDL 表，纯迁移库不出现。**共享表断言纪律**：对账查询一律限定 `table_schema = 'public'` 并以临时库承载（零共享库写入）。**存量库回落与 CI 权限知悉**：`ensure_alembic_migration` 对已由 `create_all` 兜底建出 memory 三表的存量共享库执行 `upgrade head` 到 `022` 会因表已存在失败并回落 `create_all`（仅告警不红；CI 新鲜库无影响，全仓无 `head == "021"` 硬编码与表数断言）；CI compose 用户的 `CREATEDB` 权限未知——7-5 先例对 `ProgrammingError` 动态 skip，Task 12.1 须落档确认临时库往返在 CI 上**真实执行而非 skip**。

#### TDD 循环 A：ORM 元数据修复与迁移 022

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `tests/contracts/test_database_contract_alembic.py::TestOrmMigrationParity` 红（静态层即可红：`"brand_templates" in pg_registry.metadata.tables` 为假；`OutboxModel` 索引名集合缺两项；三张 memory 表无迁移脚本引用） |
| 🟢 绿 | ① `models/__init__.py`：**导入并导出** `BrandTemplateModel` 与 `MemoryGroupMemberModel`（防 ruff `F822`）、删除 `AuditLogModel` / `AuditOutboxModel` 重复条目；② `models/outbox.py::__table_args__` 补 `Index("ix_event_outbox_status", "status")` 与 `Index("ix_event_outbox_created_at", "created_at")`；③ 新增 `deploy/postgresql/alembic/versions/022_memory_tables.py`（`revision = "022"`、`down_revision = "021"`），完整镜像 `models/memory.py` 全部列、可空性、**全部 5 个索引**（`ix_memory_metadata_user_id`、`ix_memory_metadata_type`、`ix_memory_metadata_deleted_at`、`ix_memory_change_history_memory_id`、`ix_memory_group_members_group_user` 唯一索引）、`name` 唯一约束、`memory_id` 外键 `ON DELETE CASCADE` 与 `(group_id, user_id)` 复合主键 |
| 🟡 变异 | 从 `022` 删除 `ix_memory_metadata_deleted_at` 或 `ix_memory_group_members_group_user` / 把 `memory_change_history.memory_id` 外键 `ondelete` 改为 `RESTRICT` / 删除 `OutboxModel` 的一个索引声明 → 对账逐项红 → 还原绿 |
| 🔄 重构 | 复核 `tests/integration/conftest.py::ensure_alembic_migration` 零硬编码 `021`，运行 `ruff` + `mypy` |

- [x] Subtask 10.1: 🔴 红 — 确认 ORM ↔ 迁移对账红并落档差异清单
- [x] Subtask 10.2: 🟢 绿 — 修复 ORM 共享元数据导出与 `OutboxModel` 索引声明
- [x] Subtask 10.3: 🟢 绿 — 新增 Alembic 迁移 `022_memory_tables.py`（含全部 5 个索引）

#### TDD 循环 B：全链往返、四维分层对账与迁移链健康守卫

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 确认 `TestAlembicChainRoundtrip`（临时库 `upgrade head → downgrade base → upgrade head`）与迁移链健康守卫（单 head `"022"` / 单 base `"001"` / 22 脚本 `upgrade`+`downgrade` 齐备 / `ast.parse`）红；修复 `tests/unit/architecture/test_sqlalchemy_architecture.py::test_alembic_migration_syntax` 的路径缺陷（`Path(__file__).parents[3] / "alembic" / "versions"` 不存在导致恒通过 → 改为 `deploy/postgresql/alembic/versions` 并断言脚本数 ≥ 22） |
| 🟢 绿 | 四维分层对账转绿（查询非 backing 索引使用 `NOT EXISTS (SELECT 1 FROM pg_constraint con WHERE con.conrelid = i.indrelid AND con.conindid = c.oid AND con.contype IN ('p', 'u', 'x'))` 剔除 PG 自动生成的 PK/UNIQUE/EXCLUSION backing index，防 `contype='f'` 外键 `conindid` 误伤；表级白名单仅 `{"saga_instance"}`；列名/可空性 30/30 零差异；`memory_*` 与 `event_outbox` 新索引零差异；5 表 7 列类型漂移与 18 表历史索引/约束漂移与冻结基线双向相等）；既有 `021` 往返测试零回归 |
| 🟡 变异 | 在临时库中 `ALTER TABLE ... RENAME COLUMN` / `DROP INDEX`（含 `memory_*` 索引）后对账必红 → 还原（临时库随 `finally` 销毁）；把 `022` 的 `downgrade` 改为空实现 → 往返守卫红 → 还原 |
| 🔄 重构 | 固化临时库夹具（`uuid8` 库名、显式注入 5 个 `POSTGRES_*` 环境变量覆写、`finally` `DROP DATABASE … WITH (FORCE)`），运行 `ruff` + `mypy` |

- [x] Subtask 10.4: 🟢 绿 — 修复虚绿语法测试路径并落地迁移链健康守卫（单 head `"022"`）
- [x] Subtask 10.5: 🟡 变异 — 临时库列/索引篡改与 `downgrade` 空实现突变实证
- [x] Subtask 10.6: 🔄 重构 — 全链往返与四维分层对账全绿，`W-12` / `W-13` 承载到位

**完成标准/Definition of Done:**
- [x] Alembic 全链往返在独立临时库通过；四维分层对账通过（表/列名/可空性/新表新索引零差异，存量 18 表历史漂移双边锁死只减不增）
- [x] `001`–`021` 零改动；既有迁移相关测试零回归

---

### Task 11: 接口层 CLI `sisys contract` 命令组与 SDD 工具链修复 — 含完整 TDD 循环

**关联 AC:** AC-8

> ⚠️ **CLI 轻量启动硬约束（Story 7-4 教训 `+300ms` 回归）：** `create_cli_app()` 每次启动装配**全部**命令组（`src/interfaces/cli/main.py:39-85`，现八模块 → 九模块）。`commands/contract_commands.py` 与 `controllers/contract_controller.py` 模块顶层仅导入标准库、`src.interfaces.cli._params`、`controllers/base.py` 与 `formatters`（控制器不导入 `typer`）；类型注解经 `if TYPE_CHECKING:` 隔离；`yaml` / `openapi_spec_validator` / `pydantic` / `fastapi` / `schemathesis` / 应用层重模块全部延迟到 `real_runner` 函数体内经端口解析后使用（控制器只依赖 `ApiContractServicePort` 的返回 DTO，不直接导入领域模块）。**存量反例勿效仿**：`tool_controller.py` 顶层导入了领域值对象。
> **`main.py` 同步**：`_APP_HELP` 文案「八模块」→「九模块」（追加 `contract`），docstring 同步；在 `create_cli_app` 内 `from src.interfaces.cli.commands.contract_commands import build_app as build_contract_app` 并 `app.add_typer(..., name="contract")`。

#### TDD 循环 A：CLI 命令组与启动轻量守卫

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/cli/test_contract_commands.py`（三条命令 `execute_command` 契约：6 项共享选项全声明、`CommandContext.command == "contract <subcmd>"`、`--dry-run` 零 resolve、`--mock` 由 `execute_command` 短路输出固定四键冻结 DTO `{"mock": True, "command", "parameters", "session"}`；`real_runner` 以手写 Fake 服务（返回冻结 DTO）验证四格式输出与退出码，经 `CliRunner` 实测失败门禁返回 `result.exit_code == 1`；`--window 0/3` → `ValidationError(201)`；空路径 / 含 NUL 路径 → 201；双子进程 `sys.modules` 守卫） |
| 🟢 绿 | 实现 `src/interfaces/cli/controllers/contract_controller.py`（`PORT_NAME = "api_contract_service"`、`run_check` / `run_compat` / `run_diff`，签名统一 `-> int`，零 `typer` 依赖）与 `src/interfaces/cli/commands/contract_commands.py`（`build_app(resolve)`，typer 两级形态 `service + action`；**命令入口对非零返回码显式 `if code != 0: raise typer.Exit(code=code)`**）；`src/interfaces/cli/main.py` 挂载第九模块 |
| 🟡 变异 | 删掉命令入口 `raise typer.Exit(code=code)` 改为直接 `return 1` → `CliRunner` 断言 `exit_code == 1` 红；删掉 `--window` 守卫 / 在控制器顶层加 `import yaml` → 对应单测与 `sys.modules` 守卫逐项红 → 还原绿 |
| 🔄 重构 | 收敛报告到四种格式化器的字段映射（`table` / `pretty` 为扁平摘要，`json` / `accessible` 保留完整结构），并与真实基线目录联调 `sisys contract compat`（有效 0 / 破坏性临时副本 1），运行 `ruff` + `mypy` |

- [x] Subtask 11.1: 🔴 红 — 编写 CLI 命令单测与双子进程启动轻量守卫
- [x] Subtask 11.2: 🟢 绿 — 实现 `sisys contract` 命令组（含 `typer.Exit` 退出码转换）、控制器与 `main.py` 九模块挂载
- [x] Subtask 11.3: 🟡 变异 + 🔄 重构 — 退出码与轻量导入突变实证，优化格式化映射并完成真实基线目录 CLI 联调

#### TDD 循环 B：SDD 工具链真实性修复

| 阶段 | 动作 |
|---|---|
| 🔴 红 | **创建** `tests/unit/architecture/test_arch_api_contract.py` 骨架并写入 `TestToolchainHooksReachable`[`W-14`]（Task 13.1 在此文件上扩展分层与 `W-01`~`W-14` 双向对账）：解析 `.pre-commit-config.yaml` 断言 `validate-schemas` / `validate-openapi` / `pytest-bdd` 三个 `pre-push` 钩子 `entry` 的可执行命令与目标路径真实存在（`validate-schemas` 不带 `types: [python]`；`pytest-bdd` 含 `-o addopts= --strict-markers` 且不含 `--bdd-verbose`）；解析 `Makefile` 断言 `validate-schemas` / `validate-openapi` / `validate-contracts` / `test-contracts`（命令体为 `$(POETRY) run pytest tests/contracts/` 且登记于 `.PHONY` 与 `help:`）/ `test-bdd` 目标均经 `$(POETRY) run`、引用路径真实存在且不含无效选项 `--bdd-verbose`；以 `tmp_path` 破坏性规范样本调用 `scripts/tools/validate_schemas.py::main` 断言退出码非零 |
| 🟢 绿 | ① `.pre-commit-config.yaml`：三钩子统一升级为 `stages: [pre-push]`；`validate-schemas` 移除 `types: [python]` 并维持 `entry: poetry run python scripts/tools/validate_schemas.py`（消除孤儿脚本）；`validate-openapi` → `poetry run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml docs/api/baselines/openapi-v0.1.0.yaml`；`pytest-bdd` → `poetry run pytest -o addopts= --strict-markers tests/acceptance --collect-only -q -p no:cacheprovider`（加 `-o addopts= --strict-markers` 绕过 `pyproject.toml` 全局 `--cov=src -n auto`，实测收集从 9.0s/4万行伪覆盖率表降至 0.6s 干净输出；全量 BDD 由 CI 承载）；② `Makefile`：`validate-schemas` 改为 `$(POETRY) run python scripts/tools/validate_schemas.py`；`validate-openapi` 路径修正并统一经 `$(POETRY) run`；`validate-contracts` → `$(POETRY) run pytest tests/contracts/test_api_contract_*.py`（进程内 ASGI，不再依赖 `localhost:8000`；注释中 Schemathesis CLI 等价命令仅带 `--experimental openapi-3.1`，**不加 `--fixups fast_api`**）；新增 `test-contracts` 目标（`$(POETRY) run pytest tests/contracts/`）并同步登记于 `Makefile:261` `.PHONY`（顺补 `test-bdd`）与 `Makefile:882-892` `help:`；`test-bdd` 修正为 `$(POETRY) run pytest tests/acceptance/ -v`（移除无效 `--bdd-verbose`）；③ `scripts/tools/validate_schemas.py` 重写为薄入口：串联 R2 `ApiContractServicePort.check_spec` + 领域事件包级注册 53 校验，删除「领域事件须含 Pydantic」的错误规则与失效的 `project_root` 计算 |
| 🟡 变异 | 把任一钩子路径改回 `openapi/openapi.yaml` 或加回 `--bdd-verbose` / `types: [python]` → `TestToolchainHooksReachable` 红；还原绿 |
| 🔄 重构 | 实际执行验证：`poetry run python scripts/tools/validate_schemas.py` 退出码 0；`make validate-schemas` / `make validate-openapi` / `make test-contracts` / `make validate-contracts` 可达；同步 `docs/architecture/sisys-test-system-design.md` §6.3 / §9.4 / §10.1 |

- [x] Subtask 11.4: 🔴 红 → 🟢 绿 — 创建 `test_arch_api_contract.py` `W-14` 骨架并完成 pre-commit 三 `pre-push` 钩子修复
- [x] Subtask 11.5: 🟢 绿 — Makefile 目标修复（含 `validate-schemas`、`test-bdd` 去 `--bdd-verbose`）与 `test-contracts` 新增
- [x] Subtask 11.6: 🟢 绿 — `validate_schemas.py` 重写为串联 R2 端口与事件注册的真实校验
- [x] Subtask 11.7: 🟢 绿（摸底实测，Task 14.5 终判落档）— `scripts/check_coverage_gates.py`：先以 `coverage report --include="src/interfaces/*"` 摸底实测；若 ≥85% 则增设 `("src/interfaces", 85, "接口适配")` 档位并在 `test_arch_api_contract.py` 补单测；若 <85% 则不增设，留待 Task 14.5 以终态实测值在 `deferred-work.md` 续登记 `7-4-OD-25` / `7-5-OD-6`
- [x] Subtask 11.8: 🟡 变异 + 🔄 重构 — 工具链钩子路径突变实证、Makefile 目标实跑验证与 `sisys-test-system-design.md`（§6.3/§9.4/§10.1）同步

**完成标准/Definition of Done:**
- [x] `sisys contract check/compat/diff` 三命令全绿（`CliRunner` 实测退出码 0/1），CLI 框架启动 P95 < 500ms 零回归
- [x] pre-commit 三 `pre-push` 钩子、Makefile 目标与 `validate_schemas.py` 全部指向真实路径且可执行；`W-04` / `W-14` 承载到位
- [x] `.gitea/workflows/*.yaml` 零改动（OD-12）

---

### Task 12: 真实服务集成测试与性能/并发验证 — 含完整验证循环

**关联 AC:** AC-3, AC-7, AC-9

> **性质说明：** 本 Task 在真实 PostgreSQL + Redis + 进程内 ASGI 应用上验证契约门禁的端到端有效性、耗时预算与并发契约一致性。**禁用 `unittest.mock`**；服务不可达时动态 `pytest.skip`；文件级 `pytest.mark.xdist_group("api-contract-integration")`。

- [x] Subtask 12.1: 编写 `tests/integration/test_integration_api_contract.py::TestAlembicFullChainIntegration`——以 `from tests.contracts.test_database_contract_alembic import <临时库工厂函数>` 形式复用 Task 10 临时库夹具（pytest fixture 对 `tests/integration/` 不可见；`test_acceptance_accessibility.py:75` 跨目录导入先例；**禁止新增第三个 `_` 前缀辅助模块**），在 CI compose 的真实 PostgreSQL 上执行全链往返并核对 `alembic_version` 表内容（`022` → 空 → `022`）
- [x] Subtask 12.2: 编写 `TestAuthenticatedContractUnderRealServices`——真实 `create_app()` + 真实 JWT + 真实 PG/Redis（独立临时库 + `GATEWAY_METRICS_ALLOWED_NETWORKS` 含 `198.18.0.0/15`）：认证层全量非排除操作契约通过；**50 路并发**（`httpx.AsyncClient` + `asyncio.gather`，各用例独立 `_fresh_peer()`）访问认证态只读端点，100% 返回声明状态码且零 5xx
- [x] Subtask 12.3: 编写 `TestContractSuiteBudget`——以子进程 `sys.executable -m pytest tests/contracts/test_api_contract_openapi_runtime.py tests/contracts/test_api_contract_openapi_runtime_auth.py -o addopts= -p no:cacheprovider -n 0` 计时（进程内 `pytest.main()` 会与外层 Hypothesis profile / Resolver 快照冲突），按 `SISYS_CONTRACT_MAX_EXAMPLES` 缺省值，墙钟耗时 < 300 秒 × `SISYS_TEST_PARALLELISM`
- [x] Subtask 12.4: 稳定性验证——新增集成与验收测试连续 5 次运行无随机失败（结果落档到故事「完成清单」）
- [x] Subtask 12.5: 覆盖率与性能报告落档——整体 ≥80%、domain ≥90%、application ≥85%、infrastructure ≥75%、接口层新增文件逐文件 ≥85%、CLI 启动 P95 实测值

**完成标准/Definition of Done:**
- [x] 集成测试全绿且连续 5 次稳定
- [x] 契约套件耗时预算与 50 并发断言通过并落档实测值

---

### Task 13: SDD 架构约束验证测试

**关联 AC:** AC-8

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（验证架构/约束是否被遵守）。它验证前面 Task 创建的代码是否符合六边形架构、CLI 轻量启动与接线清单规则。

#### 架构验证测试实现

- [x] Subtask 13.1: **扩展** Task 11.4 已创建的 `tests/unit/architecture/test_arch_api_contract.py`（参照 `test_arch_accessibility.py` 范式：分层白盒 import 检验含函数体内延迟导入与相对导入、顶层 import DFS 判环、验证器自检）
- [x] Subtask 13.2: 实现验证器 A（新增模块分层落位：`src/domain/` 新文件零第三方依赖；`src/infrastructure/contracts/` 不导入 `interfaces`；`src/interfaces/api/openapi_schema.py`、`request_id.py`、CLI 两模块零 `infrastructure` / `composition_root` / `entrypoints` 导入）与验证器 B（CLI 两模块顶层零重导入且控制器零 `typer` 导入；`W-09` 的 `sanitize_request_id` 在 `src/` 内仅一处 `def`，AST 精确计数）
- [x] Subtask 13.3: 实现 `W-01`~`W-14` 接线清单逐行显式双向对账（解析本 Story 表格首列编号与第 5 列承载文件/符号，统一 `::def ` / `::class ` 前缀，按 AST / YAML / Makefile 解析验证定义存在；清单行 → 承载对集合一一映射；删行或删承载均红）
- [x] Subtask 13.4: 运行完整测试套件并生成报告（`poetry run pytest tests/unit/architecture -v`）

**完成标准/Definition of Done:**
- [x] 所有架构/约束测试通过
- [x] 测试输出清晰的合规报告
- [x] 任何违规都会导致测试失败
- [x] 循环依赖检测使用 ruff/isort（不引入额外工具）

---

### Task 14: 开发结束验收测试与全量门禁收尾

**关联 AC:** AC-1 ~ AC-9

> **性质说明：** 本 Task 不是功能实现，而是对 Story 收尾阶段的交付物与完成清单进行最终验收，验证 `src` 以及 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 的完成清单是否已逐项确认。

#### 开发结束验收测试实现

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/acceptance/test_acceptance_api_contract.feature` 中的收尾验收场景（AC-9） |
| 🟢 绿 | 编写 `tests/acceptance/test_acceptance_api_contract.py` 的 BDD 步骤实现（以 `_parse_file_list_section()` 正则解析 File List 五节 ↔ 冻结常量元组双向相等 + 磁盘非空 + 关键修改 AST 符号核验；不写入持久化 `git diff` 断言） |
| 🔄 重构 | 收敛场景命名、统一断言表达、保持步骤函数可维护性 |

- [x] Subtask 14.1: 场景 1 — 验证 `src` 完成清单的逐项确认（新增源码/迁移/配置、修改既有源码、修改既有文档三节与冻结常量双向相等、磁盘非空且核心修改点经 AST 符号核验在位）
- [x] Subtask 14.2: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单的逐项确认（新增测试与修改既有测试两节双向相等且磁盘非空）
- [x] Subtask 14.3: 运行开发结束验收测试并确认通过（含 `test_feature_scenarios_all_bound()`、子进程 `--collect-only` 非零收集校验[排除 `.feature` 与辅助模块 `_openapi_reconcile.py` / `_schemathesis_runtime.py`] 及两辅助模块可导入性校验）
- [x] Subtask 14.4: 运行 `pytest`、`ruff check --no-cache`、`ruff format --check`、`mypy --no-incremental src/ tests/`、`lint-imports`、三条异常红线与抑制注释「新增行零命中」grep、Bandit / `detect-secrets` 及一次性收尾 `git diff --name-only <dev-base-sha>..HEAD` 手工核对（`<dev-base-sha>` 为 Dev Story 启动前的文档终稿收敛提交；零改动项从 File List 移除）
- [x] Subtask 14.5: 全量测试就绪后终判 `scripts/check_coverage_gates.py` `src/interfaces` 档位（Task 11.7 摸底终判：≥85% 增设并补单测，<85% 保持不增设并同步实测值至 `deferred-work.md`），结果落档至本 Story，Story 可进入 `review`

**完成标准/Definition of Done:**
- [x] `src` 完成清单已逐项验证确认
- [x] `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance` 完成清单已逐项验证确认
- [x] 开发结束验收测试通过
- [x] Story 可进入 `review`（经 `code-review` 收敛后转 `done`）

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
| **DC-3** | 向后兼容判定落位**领域层纯标准库引擎**（非 Schemathesis / 非 oasdiff） | `epics` 原文「向后兼容性 — Schemathesis」不成立（Schemathesis 不做跨版本 diff）；业界口径以 `oasdiff` 类规则集与子类型型变理论（请求逆变 / 响应协变 / 安全布尔蕴含 / `additionalProperties` 三值格 / 非空联合语言包含）为准，但 `oasdiff` 为 Go 独立工具。纯领域引擎零外部依赖、R1 层可被 CLI / 契约测试 / 未来 CI 复用，并以 **30 类归级表**为单一真源 | ✅ 9/10 |
| **DC-4** | 契约治理能力按 R1/R2/R3/R4 落位；Schemathesis 留在测试期 | 加载与结构校验是可替换的技术能力 → R1 端口 + R3 适配器（`asyncio.to_thread` + 两阶段容错校验 + `copy.deepcopy` 解除锚点别名）；编排 → R2；CLI → R4。`schemathesis` 拉入 `hypothesis` 等重依赖且仅测试期消费 → 不进入生产端口体系（最小必要原则） | ✅ 9/10 |
| **DC-5** | 网关全局错误响应逐操作内联挂载（YAML 锚点别名 + 运行时集中注入） | 见 D-2；加载后结构即标准内联对象，SDK 生成器与 Schemathesis 均可直接消费；锚点使静态文件保持 DRY，加载器 `copy.deepcopy` 消除共享字典内存别名 | ✅ 8/10 |
| **DC-6** | 运行时 OpenAPI 集中后处理（`openapi_schema.py`）并由领域 `GatewayRouteTable` 单一真源驱动 | 72 个路由逐一手写 5–7 个错误块不可维护；`openapi_schema.py` 直接调用领域 `build_default_route_table()`（R4→R1 合法）单点决定「全部 400 / 非豁免 70 操作 403·411·413·429 / 受保护 67 操作 401 / `metrics` 403 / `health`·`metrics` 豁免 411·413·429 / 透传 5 操作强制 `security: []` / 仅剥离 `HTTPValidationError` 422 保留业务 422」，操作专属状态码按推导法冻结表 `S(op)` 在路由装饰器与静态双侧同步（含 `metrics` 的 `500 text/plain` 唯一非 JSON 例外），静态规范同口径镜像 | ✅ 9/10 |
| **DC-7** | Schemathesis 认证层四层解耦 + 16 项排除集 + `PersistentASGITransport` + 独立临时库 | 见 D-7；精确冻结 16 项排除集按 `operationId` 索引并受「⊆ 已实现 `operationId` 集」守卫（已修复的 5 个 `/roles/{role_id}*` 与安全返 410 的 2 个分片端点严禁进排除集）；`_no_lifespan_asgi(app, peer_ip)` + 单 `StarletteTestClient` + `PersistentASGITransport` 消除每请求毁池并注入对端 IP；全量 `Resolver` 快照（保留 10 项）+ 7 步逆序 teardown + 独立临时库防写污染；`GenerationConfig(with_security_parameters=False, allow_x00=False)` + `if case.headers is None: case.headers = {}` + `POST /auth/logout` 一次性专用 JWT；56 操作互斥四桶 Negative（11 原生 + 7 B1 + 26 B2 + 12 B3）与 14+3 双守卫必然 2xx 基线 | ✅ 9/10 |
| **DC-8** | 异常编码策略：零新码复用 + 仅新增 `SAPProtocolVersionError(463)` | 沿用 7-4/7-5「零新码优先」；`510–519` 已预留 `accessibility`；SAP 版本不兼容语义无法由 460–462 表达（构造器含 `context_extra` + `list(supported)` 对齐既有三 SAP 异常） | ✅ 9/10 |
| **DC-9** | 数据库契约以「全链往返 + 四维分层对账 + 冻结历史漂移基线」承载 | 全链往返证明迁移可逆；四维对账保证表/列名/可空性与新增 `memory_*`（5 索引）/ `event_outbox` 新索引 100% 零差异；18 张存量表历史索引/约束/类型漂移在严守「禁改 `001`–`021`」前提下以精确冻结基线双边锁定（只减不增，清偿归宿登记 `7-6-DF1`）；`saga_instance` 进表级白名单不反向重构（`event_store`/`idempotency_records` 为运行期原生表） | ✅ 9/10 |
| **DC-10** | 事件契约定义为「规范化往返幂等 + `Sequence`/容器类型化还原」而非裸实例等值 | `from_dict(to_dict(e))` 会把业务字段回填进 `payload`（既有语义，消费方依赖），裸等值不是正确契约；规范化形态 `to_dict(from_dict(d)) == d` 才是消费方可观察的稳定契约，并修复 `_deserialize_value` 精确分派 `Union`/`UnionType` 与 `list`/`tuple`/`Sequence`/`dict` | ✅ 9/10 |
| **DC-11** | 工具链修复限于 pre-commit / Makefile / 脚本；`.gitea/workflows` 零改动 | 见 D-6；CI 已在 integration 阶段执行 `tests/contracts`，新增契约测试自动纳入；`validate-schemas` 钩子保持调用重写后的 `validate_schemas.py`（消除孤儿脚本）；CI `detect-changes` 不监听 `docs/api/**` 登记于 OD-12 | ✅ 9/10 |
| **DC-12** | CLI 为门禁型命令：先输出完整报告再以 `typer.Exit` 表达非零退出码 | 与 7-5 诊断型命令（结论恒 exit 0）不同，`check` / `compat` / `diff` 的主要消费方是 `make` / pre-commit / 工程师脚本；控制器返回 `int`（零 `typer` 依赖），命令入口 `if code != 0: raise typer.Exit(code=code)` 保证 `CliRunner` 与 `main_cli` 一致；`--mock` 遵循共享 `execute_command` 固定四键冻结 DTO | ✅ 9/10 |

### 设计文档偏离声明（OD-1 ~ OD-12）

> 按项目 `deviation-declaration-od-numbering` 规范，统一使用 `OD-n` 前缀；每项外部归宿偏离均满足 **gap 四要素（描述 / 触发条件 / 归宿 / 承接方）** 及 **补偿控制**，归宿在外部的条目（`OD-1` / `OD-5` / `OD-6`[未增设时] / `OD-8` / `OD-10`[`7-2-OD-18` 维持移交] / `OD-11` / `OD-12`）及审查发现的既有历史债务与技术债（`7-6-DF1` ~ `7-6-DF6`）同步登记于 `_bmad-output/implementation-artifacts/deferred-work.md`。

| 编号 | 偏离项 | 描述（规划原文 vs 落地形态） | 补偿控制与差距 | 触发条件 | 归宿与承接方 |
|---|---|---|---|---|---|
| **OD-1** | 名义测试文件路径与 `tests/e2e/` 映射 | `epics_v1.0.md:2899-2901` 名义路径为 `tests/unit/interfaces/test_api_contract.py`、`tests/integration/test_api_contract_integration.py`、`tests/e2e/test_api_contract_e2e.py`，并指向 `sdd-tdd-fusion-guide.md` 中不存在的「接口层测试示例」小节（7-3 OD-15 / 7-4 OD-2 / 7-5 OD-5 同款） | 按项目四目录功能性命名规范落位至 `tests/contracts/test_api_contract_openapi_*.py` 等契约测试、`tests/unit/{domain,application,infrastructure,interfaces}/`、`tests/integration/test_integration_api_contract.py`、`tests/acceptance/test_acceptance_api_contract.{feature,py}` 及 `tests/unit/architecture/test_arch_api_contract.py`；端到端业务流 E2E 由 Story 7.7 承载 | `tests/e2e/` 目录正式启用时 | 外部归宿：API E2E 测试专项 → 承接方：**Story 7.7**（同步登记 `deferred-work.md`） |
| **OD-2** | 事件契约工具「Pydantic 模型」→ 标准库契约 | `epics_v1.0.md:2859,2865,2873` 写「事件契约 — Pydantic 模型验证领域事件」；项目硬约束禁止领域层依赖 Pydantic（`.importlinter` `domain-no-external-dependencies` + `test_hexagonal_architecture_constraints.py`） | 事件契约以标准库承载：包级导入注册完整性（53）+ 规范化往返幂等 + `Sequence`/容器元素类型化还原 + 56 键通道双登记（AC-6）；`scripts/tools/validate_schemas.py` 中「领域事件须含 Pydantic」的错误规则一并移除 | Task 9 / Task 11.6 落地时 | 内部闭环（无独立外部 Story） |
| **OD-3** | 向后兼容性工具由 Schemathesis → 领域兼容性引擎 + 基线 | `epics_v1.0.md:2857,2875` 写「向后兼容性 — Schemathesis — 1-2 个版本兼容」；Schemathesis 是单版本运行态符合性工具，不做跨版本 diff | 领域层 `OpenApiCompatibilityService`（30 类归级，请求逆变 / 响应协变 / 安全布尔蕴含）+ `docs/api/baselines/` 基线冻结（哈希锁定）+ 1–2 版本窗口门禁（AC-4）；Schemathesis 承载单版本运行态符合性（AC-3） | Task 1 / Task 7 落地时 | 内部闭环（DC-3，无独立外部 Story） |
| **OD-4** | NFR 覆盖口径合并 | `epics_v1.0.md:2593` 写「Story 7.6 覆盖 NFR-INT-05（SAP 协议兼容性）」，Epic 表格写「确保 API 可用性和兼容性」；`prd.md:2518` NFR-INT-01 与 `prd.md:2557` NFR-IF-05 另要求「OpenAPI 3.1 契约测试通过率 100%」 | 本 Story 合并覆盖 NFR-INT-05 + NFR-INT-01 + NFR-IF-05 的契约测试维度（API 可用性 SLO 的生产压测维度不在此列，见 OD-11） | 本 Story 立项落档时 | 内部闭环（范围合并声明，无独立外部 Story） |
| **OD-5** | `/security/*` 10 个操作保持「待实现声明态」，不在本 Story 挂载 | `docs/api/openapi.yaml` 声明 `/security/*` 9 路径 10 操作，对应路由文件 `src/interfaces/api/equilibrium_security.py`（`prefix="/security"`，无 `/api/v1`）在 `api_app.py:149` 显式不挂载（`OD-6` / `7-2-DF3` 等保接线专项） | 本 Story 将其规范路径语义钉在 `/api/v1/security/*`（`servers` 基址拼接）、修正误引 schema、标 `x-implemented: false` 并入冻结白名单；挂载时须同步：路由前缀改 `/api/v1/security`、`gateway_route_policy.py` admin 规则、`test_app.py::_PROTECTED_OPERATIONS`、移出白名单。顺带发现未处置：该路由内静态路径 `/security/intrusions/stats` 注册于参数路径 `{event_id}` 之后（挂载后会被遮蔽） | 等保 3.0 级安全 API 接线专项立项时 | 外部归宿：等保安全 API 接线专项 → 承接方：**`7-2-DF3` 既有锚位**（同步登记 `deferred-work.md`） |
| **OD-6** | 接口层覆盖率 ≥85% 门禁档位「先测后定」 | CI `scripts/check_coverage_gates.py:66-71` 仅校验 domain / application / infrastructure / 整体四档，无 `src/interfaces` 85% 独立档位（`7-4-OD-25` / `7-5-OD-6` 指名本 Story 姊妹项） | Task 11.7 摸底实测、Task 14.5 全量测试就绪后终判：≥85% 则增设档位并在 `test_arch_api_contract.py` 补单测；<85% 则不增设（避免 CI 立即转红），以实测值续登记留项；本 Story 新增接口文件逐文件 ≥85% 自检承载 | 门禁脚本增设档位（实测达标）或测试基建专项立项时 | 条件归宿：测试体系专项 → 承接方：**本 Story Task 11.7 / 14.5 或测试基建专项**（未增设时同步登记 `deferred-work.md`） |
| **OD-7** | 网关错误响应由「不逐操作挂引用」改为「逐操作内联挂载」 | `7-3-OD-5` 与 `test_api_contract_api_gateway.py::test_component_responses_not_attached_per_operation` 确立「组件级响应不逐操作挂引用（收益低且扰动既有对账）」；Schemathesis `status_code_conformance` 以操作级 `responses` 为准，二者不可兼得 | 逐操作内联挂载（YAML 锚点别名保持 DRY，加载后为内联对象，按领域 `GatewayRouteTable` 精确匹配）；既有断言保留（仍禁操作级 `$ref` 指向 `components.responses`）并新增「逐操作错误响应完备性」断言；`test_existing_error_response_schema_untouched` 随 `ErrorResponse` 退役改写 | Task 4.5 落地时（已获用户裁定 D-2） | 内部闭环（修订 `7-3-OD-5` 既有偏离，无独立外部 Story） |
| **OD-8** | Schemathesis 认证层排除 16 项外部/共享存储操作（及 3.39.16 Negative 两项上游 bug 隔离） | `epics_v1.0.md:2857` 写「Schemathesis 验证所有 API 端点」；D-7 既有 8 项 + 4 个 `/crawler/*`（无 `:8900` 恒 503）+ 4 个写共享 MinIO 端点（`archivePlan`/`uploadDocument`/`uploadDocumentsBatch`/`initChunkedUpload`）在 CI 无凭据/共享存储下必然 5xx 或污染共享桶；另 Schemathesis 3.39.16 存在两项上游缺陷（`schemathesis/specs/openapi/_hypothesis.py:109-110` 命中 7 个零路径纯 query 端点、`type: string`/`uuid` 路径参数致 26 个端点 `Unsatisfiable`） | 排除集精确 16 项按 `operationId` 冻结并受「⊆ 已实现 `operationId` 集」守卫（被排除操作仍有静态/零漂移/匿名层 401 契约与既有集成验收覆盖）；56 非排除操作按 `11 原生 + 7 B1 + 26 B2 + 12 B3` 互斥四桶全覆盖（两项上游缺陷登记 `7-6-DF2`）；LLM/外部真实调用链路由 Story 7.7（`llm` 标记）承载 | Story 7.7 启用 `llm` 标记的端到端契约运行或 Schemathesis 升级修复两项上游缺陷时 | 外部归宿：API E2E 测试专项 / 依赖升级专项 → 承接方：**Story 7.7**（同步登记 `deferred-work.md`） |
| **OD-9** | `X-Request-ID` 语义由「原样回显」改为「清洗后回显」 | `docs/api/openapi.yaml` `components.headers.XRequestId` 描述为「请求自带 X-Request-ID 时原样回显」；`7-5-DF2` / `7-3-DF30` 指明中间件入口未按 RFC 9110 清洗会导致响应头与响应体 `request_id` 分裂 | 清洗规则 `[\x21-\x7e]{1,128}`（非 `None` 先 `str()`，与 `exception_handlers.py` 既有口径 100% 兼容）：合法值行为不变；非法值（空白 / 非 ASCII / 控制字符 / 超长）由中间件生成 UUID、网关/异常处理器回退 `"unknown"` 并保证响应头体一致（500 日志保留 `_quoted(request_id)` 防日志注入且兼容既有用例）；规范描述同步修订 | Task 6.2 落地时（已获用户裁定 D-4） | 内部闭环（修订 `7-5-DF2` / `7-3-DF30` 留项，无独立外部 Story） |
| **OD-10** | 嵌入微服务规范从主规范拆分 + REST 死契约删除 | `GET /health` 与 `POST /v1/embeddings` 属独立进程 `embedding_api_server.py`（不在 `create_app()`），混入主规范造成「主规范 ≠ 主应用」（且其独立 FastAPI 返回 `{detail}`/422 不适用主应用 L5 `DomainErrorResponse`）；`POST /documents/{document_id}/versions/snapshot` 仅 CLI 实现、无 REST 路由（7-2 OD-5 同类死契约）；`7-2-OD-18`（`POST /plans/{plan_id}/export` 文件下载端点零承载）维持移交 | 拆分出 `docs/api/openapi-embedding.yaml`（契约保留，以 `enforce_domain_error=False` 过通用纯净度，`test_api_contract_embedding.py` 改读新文件；拆分同时治理 2 处 `nullable` 与 2 个 `operationId`，`/health` 503 按真实 `{"detail": {…}}` 包装形态诚实声明并同步运行时装饰器 `operation_id` 与 `responses`）；删除死契约；export 文件下载端点不在本 Story 新增（本 Story 零新增端点） | export 文件下载端点专项立项时 | 外部归宿：`7-2-OD-18` 既有锚位（维持登记 `deferred-work.md`） |
| **OD-11** | `epics`「API 可用性≥99%」「并发请求≥50」「E2E 测试覆盖率≥80%」口径映射 | `epics_v1.0.md:2886-2891` 列出生产级 SLO「API 可用性≥99%」、并发「≥50」与「E2E 测试覆盖率≥80%」；当前无生产长期压测集群与浏览器 E2E | API 可用性以「全量契约层通过 + 50 路并发 100% 声明状态码零 5xx + 契约套件 <5 分钟」承载；E2E 覆盖率以全链路真实服务 BDD 验收（33 条场景）+ 整体/分层覆盖率门禁承载 | `tests/e2e/` 启用或线上 SLO 告警基建落地时 | 外部归宿：API E2E 与可观测性专项 → 承接方：**Story 7.7 / 运维可观测专项**（同步登记 `deferred-work.md`） |
| **OD-12** | 不新增独立 OpenAPI / Schemathesis / Alembic CI 步骤（附 `detect-changes` 盲区注记） | `sisys-test-system-design.md §9.4` 规划 `pre-push` 钩子 `validate-openapi`；CI 现状无独立契约步骤，`.gitea/workflows/ci.yaml:375` 已在 integration 阶段执行 `pytest tests/integration tests/contracts`；但实测 `ci.yaml:132-141` `detect-changes` 的 `src` filter 不含 `docs/**`，纯改 `docs/api/openapi.yaml` 的提交不会触发 `integration-tests` | 本 Story 全部契约测试落位 `tests/contracts/`（改代码即自动纳入 CI 阶段）；纯改规范文件由本地 `pre-push` 钩子（`validate-schemas` 去 `types: [python]` + `validate-openapi`）兜底；`.gitea/workflows/*.yaml` 零改动（项目既定策略：Story 不默认纳入 CI 工作流改动） | 用户明确要求独立 CI 契约阶段或将 `docs/api/**` 纳入 `ci.yaml` `detect-changes` `src` filter 时 | 外部归宿：CI 工作流演进专项 → 承接方：**届时经用户同意单列**（同步登记 `deferred-work.md`） |

### 前置留项核对（`deferred-work.md` 关联条目处置）

| 留项编号 | 摘要 | 与 Story 7-6 关系 | 本 Story 处置结论 |
|---|---|---|---|
| `7-2-DF7` | 激活面 OpenAPI 契约缺口（crawler 4 端点 / `GET /system/metrics`；注：`GET /documents/{id}` 属 `7-2-DF5`，本 Story 一并补齐） | **直接清偿**（归宿明文本 Story 协同） | Task 4.4 补齐 |
| `7-2-DF15②` | 运行时 `/openapi.json` 声明分叉（`[200, 422]` + `OAuth2PasswordBearer`） | **直接清偿** | Task 5（DC-6） |
| `7-2-DF28` | OpenAPI 存量漂移 20 项（死契约 / 参数形态 / 方法集 / `/security/*`） | **直接清偿**（`/security/*` 部分转待实现声明态） | Task 4；`/security/*` 挂载归 `7-2-DF3`（OD-5） |
| `7-3-OD-5` | `ErrorResponse` 漂移 & 不逐操作挂 429/413/411 | **直接清偿**（用户裁定 D-2） | Task 4.5（OD-7） |
| `7-3-DF30` / `7-5-DF2` | 全局中间件（`exception_context.py` 与 `api_gateway.py:369`）未清洗 `X-Request-ID` | **直接清偿**（用户裁定 D-4） | Task 6.2（OD-9） |
| `7-5-DF1` | 网关独立 500 兜底缺 `error.context` | **直接清偿**（用户裁定 D-4） | Task 6.2 |
| `7-4-OD-25` / `7-5-OD-6` | 接口层 ≥85% 覆盖率脚本档位缺失 | **先测后定** | Task 11.7 摸底 / Task 14.5 终判（OD-6） |
| `7-4-DF4` | `OutboxModel` 未声明两个索引 | **顺带清偿**（存量 18 表历史漂移含 `event_outbox` 的 CHECK 约束，双边锁定并登记 `7-6-DF1`） | Task 10.2 |
| `7-3-DF16` / `7-3-DF32` / `7-2-OD-17` | `DomainError.to_dict()` 的 `message` 对外脱敏 | 关联（错误体契约闭合但不涉脱敏策略） | 不触发，归异常设计治理专项（`7-2-OD-17` 仅登记于 Story 7-2 偏离表，未入 `deferred-work.md`） |
| `7-2-DF31` | 刷新令牌轮换（涉 `/auth/refresh` 契约变更） | 关联（属破坏性变更，将经 AC-4 门禁显式检出并需升版本） | 不触发，归 Story 91-3；本 Story 兼容门禁为其提供拦截能力 |
| `7-2-DF3` | `equilibrium_security` 路由未挂载 | 关联（OD-5） | 不触发，白名单声明态承载 |
| `7-2-OD-18` | export 文件下载端点零承载 | 关联（OD-10） | 不触发，维持移交 |
| `7-4-DF1` | `main_cli.main()` 的 `load_dotenv` 污染进程环境 | **立项必避坑** | 全部 CLI 单测/验收仅经 `create_cli_app` + `CliRunner` |
| `7-4-DF7` | CI 并行环境下性能门禁抖动（余量型 2 条仍 OPEN） | **立项必避坑** | 耗时与并发阈值乘 `SISYS_TEST_PARALLELISM`；集成/验收独立 `xdist_group` |
| `7-5`（R2-12 等） | OpenAPI 对账防坑：路径键去 `/api/v1`、禁顶层 `tags:`、禁 `nullable`、`create_app()` 前置 JWT | **立项必避坑** | 已固化进 AC-1 / AC-2 与 BDD 实现约束 |

### AC 与架构/规划一致性五维校验表（依据 `docs/developer/story-ac-consistency-check.md`）

| 校验维度 | 校验项 | 规划/架构真源值（版本口径） | Story 7-6 落地值 | 一致性判定 |
|---|---|---|---|---|
| **默认值** | API 版本、版本前缀、兼容窗口、SAP 协议版本 | `architecture.md`/`interface-design.md §14.1`：REST `/api/v1/`、SAP 消息头 `protocol_version` 向后兼容 1 个版本；`docs/api/openapi.yaml`：`info.version "0.1.0"`；`epics`：向后兼容 1–2 个版本 | `API_VERSION = "0.1.0"`（运行时与静态锁定）、`/api/v1` 前缀不变、`DEFAULT_BASELINE_WINDOW = 2`（上限 2，下限 1）、`SAP_PROTOCOL_VERSION = "1.0"` 且 `validate_supported_versions` 守卫 `1 <= len <= 2` 与同主版本相邻小版本差恒为 1 | ✅ 一致 |
| **性能阈值** | 契约测试执行时间、并发请求 | `epics 7.6`：契约测试执行时间 <5 分钟、并发请求 ≥50、API 可用性 ≥99% | 全量契约套件 <300 秒 × `SISYS_TEST_PARALLELISM`；50 路并发 100% 声明状态码零 5xx；可用性 SLO 经 OD-11 映射 | ✅ 一致（已立 OD-11） |
| **命名一致性** | 模块路径、端口名、CLI 命令组、测试文件 | `.importlinter` 四层目录；既有端口命名 `<资源>_<角色>`；CLI `sisys <service>` 两级/三级形态；测试文件功能性命名（禁故事编号后缀） | `src/domain/{value_objects/api_contract.py, services/openapi_compatibility.py, services/openapi_spec_linter.py, ports/openapi_spec_loader.py, ports/openapi_spec_validator.py}`、`src/application/{ports/api_contract.py, services/api_contract_service.py}`、`src/infrastructure/{contracts/*, config/api_contract.py}`、`src/interfaces/{api/openapi_schema.py, api/request_id.py, cli/commands/contract_commands.py, cli/controllers/contract_controller.py}`；端口 `openapi_spec_loader` / `openapi_spec_validator` / `api_contract_service`；CLI `sisys contract check/compat/diff` | ✅ 一致 |
| **架构与安全策略** | 六边形分层、网关规则、认证隔离、零新事件 | `.importlinter` 5 契约；`gateway_route_policy.py` 透传 5 操作 + admin 规则 + 非豁免注入检测 403 + `metrics` 源网络 403；零新事件优先 | 严格 R1–R4；domain 零外部依赖；`openapi_schema.py` 直接消费领域 `build_default_route_table()`；零新增端点、零网关规则变更；零新事件（56 通道键不变）；唯一新异常 463 | ✅ 一致 |
| **合规标准口径** | OpenAPI 3.1.0 / JSON Schema 2020-12 / RFC 6901 / RFC 9110 / SemVer 2.0.0 / NFR-IF-05 | `prd.md:2557` OpenAPI 3.1 契约测试通过率 100%；`interface-design.md §14.3` 通过率 100%；OpenAPI 3.1.0（2021-02）移除 `nullable`；RFC 9110 字段值为可见 ASCII | `openapi: "3.1.0"` 强制；Schema Object 零 `nullable`；`X-Request-ID` 按 `[\x21-\x7e]{1,128}` 清洗；`info.version` 严格核心 SemVer 2.0.0（禁前导零）；`$ref` 遵循 RFC 6901 仅内部引用；契约门禁 100% 通过方可绿 | ✅ 一致 |

### 范围边界表（本 Story 交付 vs 明确移交）

| 维度 | 本 Story（7-6）明确交付 | 明确不在本 Story 范围（归宿锚点） |
|---|---|---|
| **OpenAPI 规范治理** | 静态规范纯净度与结构合规（L1–L8）、28 个零契约操作补齐、21 个 schema 漂移对齐、`operationId` 全量、领域 `GatewayRouteTable` 驱动错误响应治理、嵌入规范拆分、待实现白名单、`auth.py` 5 端点裸 `UUID` 500→400 与 `DELETE /roles/{role_id}` `422`/`409` 收敛（审查新增） | `/security/*` 路由挂载与 admin 门（OD-5 → `7-2-DF3`）；export 文件下载端点（OD-10 → `7-2-OD-18`）；分页模型统一（四种分页风格并存属既有 API 形态，本 Story 零行为变更 → API 演进专项）；`Deprecation`（RFC 9745）/ `Sunset` 响应头下发（规范仅以 `deprecated: true` 标记，头部下发随首个真实弃用操作落地 → API 演进专项）；企业 IdP `OAuth 2.1` 授权码方案（占位方案删除，接入时按 RFC 8252 重新声明） |
| **运行态契约测试** | Schemathesis 匿名层（72 操作）+ 认证 Positive/Negative 层（排除集外、独立临时库）+ 行为一致性（七类）+ 检出力 + 耗时预算 | LLM/沙箱依赖操作的真实调用链（OD-8 → Story 7.7）；Schemathesis 3.39.16 零路径参数+可选 query 负向上游 bug（`7-6-DF2` → 依赖升级专项，本 Story 以确定性负向用例补偿）；有状态（`--stateful links`）测试（规范未声明 `links` → API 演进专项） |
| **跨版本兼容** | 领域兼容性引擎（30 类，请求逆变/响应协变/安全布尔蕴含）、首版基线冻结与哈希锁定、1–2 版本窗口门禁、弃用周期规则 | 刷新令牌轮换等破坏性变更本体（→ Story 91-3，本门禁负责拦截并要求升版本） |
| **SAP / 事件 / 数据库契约** | `protocol_version` + 兼容窗口数学不变量 + 463；53 事件全量契约 + 注册与 `Sequence`/容器类型化还原修复；Alembic 全链往返 + 四维分层对账 + 迁移 022（含全部 5 索引） | SAP 消息签名/审计中间件（V2）；`saga_instance` 声明式 ORM 化（白名单登记）；`event_store` / `idempotency_records` 运行期原生表迁移化；18 张存量表历史索引/约束/类型漂移清偿（`7-6-DF1` → 数据库 Schema 治理专项，本 Story 冻结基线只减不增）；已合入迁移 `001`–`021` 的任何修改 |
| **工具与治理能力** | R1/R2/R3/R4 四层契约治理能力、`sisys contract` 三命令（`typer.Exit` 退出码）、pre-commit `pre-push` / Makefile / `validate_schemas.py` 修复、覆盖率档位先测后定 | `.gitea/workflows/*.yaml` 改动（OD-12，含 `detect-changes` 未监听 `docs/api/**`）；独立 CI 契约阶段；Schemathesis CI（云上报）；`oasdiff`/Redocly/Spectral 引入 |

### 全仓回归面清单（既有守护测试影响评估）

| 既有守护测试 / 资产 | 影响判定 | 联动动作 / 零影响前提 |
|---|---|---|
| `tests/contracts/test_api_contract_api_gateway.py` | **须同步修改** | `test_existing_error_response_schema_untouched` 随 `ErrorResponse` 退役改写为「`ErrorResponse` 不存在且全部 4xx/5xx JSON 引用 `DomainErrorResponse`」；`test_component_responses_not_attached_per_operation` 保留并更新 docstring；`test_info_description_declares_gateway_section`（12 片段不可误删）随 `info.description` 修订复核；`DomainErrorDetail.cause` 递归 `oneOf` 保持；**`:247-248` 锁定 `RateLimited.headers` 精确 6 键与四处 `minimum`（1/1/0/0），抽取 `&sisys_rate_limited` 锚点时严禁改动** |
| `tests/contracts/test_api_contract_rbac.py` | **须同步修改** | `test_error_response_schema_exists` 改为断言 `DomainErrorResponse`；`test_delete_permission_endpoint_*` 路径改为 `/roles/{role_id}/permissions/{permission}`；`test_security_schemes_defined` 改为单一 `Bearer`（实测全文零 `tags` 断言） |
| `tests/contracts/test_api_contract_accessibility.py` | **须同步修改** | **L382 硬锁 `any("OAuth2" in scheme ...)`** → 随 `OAuth2` 退役改为断言 `Bearer` 并同步 docstring；**防呆硬锁**：`:343-356,383-385,471-474` 逐字锁定全部无障碍属性位 `description`（含 `$ref` 同级 `description`）与 `schema == {"$ref": ...}`，批量脚本严禁改写（加 411/429 与 `x-response-templates` 零冲突；不破坏 `test_acceptance_accessibility.py`） |
| `tests/contracts/test_api_contract_audit.py` | **须同步修改** | `:84-90` 硬锁 `AuditLogResponse.required` 6 字段（运行时 `audit.py:43-54` 仅 `log_id` 必填）、`:170` 硬锁 `log_id` `format == "uuid"` → 运行时经 `json_schema_extra={"format": "uuid"}` 补注解后**零修改**（Round 3 勘误：撤回「按运行时形态同步」） |
| `tests/contracts/test_api_contract_embedding.py` | **须同步修改** | 改读 `docs/api/openapi-embedding.yaml`；`validate_spec` → `validate`（弃用接口）；重组为 `TestEmbeddingContract`[`W-07`]；新增 503 / 422 **零 mock** 契约用例（`server._engine = None` → 503 体校验 `{"detail": {…}}` 包装 schema；空 `texts` → 422 原生 `detail` 数组）；200 路径沿用既有引擎替身 |
| `tests/contracts/test_api_contract_relevance_evaluation.py` / `test_api_contract_layered_retrieval.py` / `test_api_contract_summary.py` | **须同步修改** | 路径键去 `/api/v1` 前缀；`validate_spec` → `validate`（`layered_retrieval.py:42` 已有 `x-implemented is False` 断言无需新增） |
| `tests/contracts/test_api_contract_health_dashboard.py` | **须同步修改** | `_UNDOCUMENTED_RUNTIME_PATHS`（`/api/v1/system/metrics` 无契约）清空并改为「运行时 `/api/v1/system` 族全部有契约」；**`:291` 路径列表断言补入 `/system/metrics`**；`OAuth2` 安全方案断言改 `Bearer`；**防呆硬锁**：`:202-220,278-282,415-418` 逐字锁定 15 个 `HealthDashboard*` schema 属性位 `description` 与「本进程」标记，严禁改写 |
| `tests/contracts/test_api_contract_rest_api.py` | **须同步修改** | `test_health_embedding_contract_preserved` 改为「主规范不含 `/health`、嵌入规范含」；**`:116` `assert "/documents" not in paths` 随 `POST /documents` 补齐改写为仅断言 `GET /documents` 语义或移出**；`_RECONCILED_PATHS` 与 OD-5 注释同步；`OAuth2` 断言按 `Bearer` 更新；`:461` 调用 `create_auth_router` 因保留单工厂零回归 |
| `tests/contracts/test_api_contract_equilibrium.py` | **须同步修改** | 保留 9 路径存在性断言，增补 `x-implemented: false` 白名单断言；误引 schema 断言同步 |
| `tests/contracts/test_api_contract_document_version.py` | **须同步修改** | **删除 6 个死契约测试**（`:82-92,94-105,141-149,151-159,161-169,182-191`，对应已删 `POST .../versions/snapshot` 与 `CreateVersionSnapshotRequest`）；**保留 4 个 `GET .../versions` 测试**并移除 `:122-123` `created_at`/`created_by` 必填断言对齐运行时 |
| `tests/contracts/test_api_contract_tools.py` / `test_api_contract_document_upload.py` / `test_api_contract_strategic_archive.py` / `test_api_contract_archive_validity.py` / `test_api_contract_traceability.py` | **回归验证（零改动）** | `tools.py:63` 收窄 `ToolVersionResponse.status` 为四态 `Literal` 后，`test_api_contract_tools.py:105` `enum` 断言零修改通过；其余 4 个纯 `TestClient` 测试零受影响 |
| `tests/unit/interfaces/api/test_health_dashboard_routes.py` | **须同步修改** | **`:384` 硬锁 `assert route.operation_id is None`** → 随 Task 5.3 显式声明 `operation_id` 改为断言具体小驼峰 `operation_id` |
| `tests/unit/interfaces/api/test_auth_endpoint_exceptions.py` | **须同步修改** | 增补 5 个 `/roles/{role_id}*` 非法 UUID 返回 400 `EXCEPTION_201` 与角色字段长度上限（`name > 50` / `description > 200` / 权限项 `> 50`）返回 400 单测 |
| `tests/unit/infrastructure/storage/test_role_repository.py`、`tests/unit/interfaces/api/test_audit_endpoint.py`、`test_domain_dictionary_api.py`、`test_archive_routes.py`、`test_document_upload_routes.py`、`test_summary_routes.py` | **须同步修改** | 对应增补 6 项审查新增收敛单测：重复权限保序去重、`older_than_days` `le=36500`+`StrictInt`、`version` `INT4` 边界、`offset` `le=1_000_000`、含 `/` 文件名安全扩展名、3 检索路由去 `nonlocal` 闭包后替换 `auth_service` 即时感知 |
| `tests/unit/interfaces/api/test_app.py` (`_PROTECTED_OPERATIONS`) | **回归验证（零新增端点）** | 受保护操作集合不变；`TestRuntimeAuthMatrix` 双向对账全绿（不修改） |
| `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` | **须同步修改** | `test_non_domain_exception_renders_500_shape` 精确字典断言增补 `"context": {}` 与清洗后 `X-Request-ID`；**`:1004-1024` `test_internal_error_logs_a_quoted_request_id` 保持零回归**（日志继续使用 `_quoted(request_id)`） |
| `tests/unit/interfaces/api/test_exception_handlers.py` | **须同步修改** | `TestExceptionHttpMap.expected_types` 增补 `SAPProtocolVersionError`；清洗函数迁移后既有用例改引 `request_id.py`；**`:1661-1679` `12345 → "12345"` 断言因 `sanitize_request_id` 保留 `str()` 兼容保持零回归** |
| `tests/unit/interfaces/api/*_routes.py`（其余路由单测，含 `test_equilibrium_security.py`） | **回归验证** | 路由装饰器新增 `operation_id` / `responses=` 与 `auth.py` 逐装饰器单元素 `tags`（保留 `create_auth_router` 单工厂不拆分）不改变请求处理行为；`test_equilibrium_security.py` 实测零 `ErrorResponse` 引用，无需修改 |
| `tests/integration/test_integration_auth_api_endpoints.py` | **回归验证（零改动）** | `create_auth_router` 保留单工厂覆盖全部 11 端点（4 `/auth/*` + 7 `/roles/*`），移除路由器级 `tags` 改为逐装饰器单元素 `tags` 零影响，集成回归全绿 |
| `tests/unit/interfaces/api/test_monitoring.py` | **回归验证（零改动）** | `monitoring.py` 仅补 `operation_id` 与 `responses={500: text/plain}`（`test_get_metrics_error_returns_500` 硬锁的 500 `text/plain` 真实行为不变）；该测试不比对装饰器 `responses`/`operation_id` |
| `tests/unit/infrastructure/external_services/embedding/test_embedding_api_server.py` | **回归验证（按需同步）** | `embedding_api_server.py` 补 `operation_id` ×2 与 `/health` 的 `responses={503: ...}` 不改变 200 / 503 / 422 的真实响应行为；如该测试断言自动生成的 `operationId`（`health_health_get`）或 OpenAPI 声明则同步 |
| `tests/unit/interfaces/api/test_auth_endpoint_exceptions.py::test_login_account_locked_returns_423` | **回归验证（零改动）** | 该单测以 mock 注入 `context={"locked": True}` 验证处理器级 423 渲染，不读取 OpenAPI 声明；移除装饰器与静态的死声明 423 零影响 |
| `tests/unit/interfaces/sap/test_message.py` / `test_bus.py`、`tests/acceptance/test_acceptance_sap_protocol.{feature,py}`、`tests/acceptance/test_acceptance_agent_workflow.{feature,py}`、`tests/integration/test_integration_sap_protocol.py` | **须同步修改 / 回归验证** | 字段绊线 15 → 16（含 **`test_acceptance_agent_workflow.py:807-817` 与 `.feature:93-94`** 第三处绊线）；wire 往返含 `protocol_version`；验收文案同步 |
| `tests/unit/architecture/test_arch_sap_protocol.py` | **须同步修改** | SAP 异常定义点参数化扩为四类；`bus.py` 零第三方顶层导入守卫保持（`check_protocol_version` 位于 `types.py`） |
| `tests/unit/domain/events/`（28 文件）、`tests/contracts/test_event_contract_*.py`、`tests/contracts/test_event_channel_mapping_*.py` | **回归验证（按需同步注册计数类断言）** | 包级注册 47 → 53；`_deserialize_value` 修复后 `Sequence`/容器类型化还原更精确；56 键通道守卫不变 |
| `tests/unit/domain/exceptions/test_code_ranges.py` / `test_error_code_uniqueness.py` / `test_sap_exceptions.py` | **须同步修改 / 回归验证** | `test_sap_exceptions.py` 补 463 测试；`test_code_ranges.py` 新增 `test_sap_subdomain_range_and_registration`；编码唯一性自动反射覆盖 463 |
| `tests/unit/architecture/test_sqlalchemy_architecture.py` | **须同步修改** | `test_alembic_migration_syntax` 路径修正为 `deploy/postgresql/alembic/versions`（消除虚绿） |
| `tests/integration/test_integration_accessibility.py`（021 往返）及其余单迁移静态断言 | **回归验证** | `001`–`021` 零改动；全仓 grep 确认无硬编码 `head == "021"` 断言 |
| `tests/acceptance/test_acceptance_unified_cli.py`、`tests/unit/interfaces/cli/test_system_commands.py` / `test_accessibility_commands.py` | **零改动性能/轻量回归** | 新增 CLI 模块零顶层重导入，守住 500ms P95 预算 |
| `tests/unit/infrastructure/config/test_app_image_dockerfile.py` | **零改动前提守卫** | 运行期 `.venv` 源自 `deploy/docker/dockerfile.l2:37-39`（非 `dockerfile.app:39` builder 阶段）；`pyproject.toml` 依赖组迁移触发 L2 镜像缓存更新，镜像结构不变 |
| `tests/acceptance/test_acceptance_accessibility.py`（AC-9 清单锁定） | **零改动前提守卫** | 不修改 7-5 故事文件与 File List；仅修改 7-5 契约测试 L382 不影响其 File List 双向对账 |
| `tests/unit/architecture/test_hexagonal_architecture_constraints.py`、`.importlinter`、`test_arch_rest_api.py`、`test_arch_api_gateway.py` | **零改动前提守卫** | 新增模块严格分层落位（`openapi_schema.py` → `gateway_route_policy.py` 为 R4→R1 合法）；零新增端点、零网关规则变更 |

### 文档同步清单（Task 0.9 / Task 4.7 / Task 6.2 / Task 7.2 / Task 11.8）

| 目标文档 | 同步章节 / 内容 | 负责 Subtask |
|---|---|---|
| `docs/architecture/interface-design.md`（**CRLF**） | §4.3 新增 `4.3.10 API 契约工具（sisys contract，Story 7-6 已实现）`；§7.4 补 `protocol_version` 字段与兼容窗口；§8.2 增补注记说明契约真源拆分（主规范 vs 嵌入微服务规范）与 `/security/*` 待实现声明态；§14.1 版本策略表补「REST API 基线目录与弃用周期」；§14.3 契约测试表补实现口径（API 契约 = Schemathesis + openapi-spec-validator；向后兼容 = 领域兼容性引擎 + 基线；SAP/事件/数据库契约） | 0.9 |
| `docs/architecture/architecture.md`（**CRLF**） | 项目结构树补 `src/infrastructure/contracts/`、`src/infrastructure/config/api_contract.py`、`src/interfaces/api/openapi_schema.py`、`src/interfaces/api/request_id.py`、`src/interfaces/cli/commands/contract_commands.py`、`src/interfaces/cli/controllers/contract_controller.py`；CLI `main.py` 注释「6+2 模块」更新为「九模块」 | 0.9 |
| `docs/architecture/sisys-uni-exception-design.md`（**纯 LF，禁转 CRLF**） | **§3.3（HTTP 映射表，L432–462）** 补 `SAPProtocolVersionError: 400`；**§3.3.2（完整编码分配表 L749 + 子域范围表 L854）** 补 `EXCEPTION_463 SAPProtocolVersionError` | 0.9 |
| `docs/api/openapi.yaml` | `components.headers.XRequestId` 描述修订为清洗语义（**OD-9**）；`info.description` 增补「兼容策略与弃用周期」与「契约测试」说明段（冻结基线前完成） | 4.7 / 6.2 / 7.2 |
| `docs/architecture/sisys-test-system-design.md`（**纯 LF**） | §6.3 契约测试覆盖范围表补新契约文件；§9.4 钩子表修正 `validate-schemas` / `validate-openapi` / `pytest-bdd` 实际路径与 `pre-push` 语义；§10.1 覆盖率口径注记（L872 `interfaces ≥70%` 与 `epics`/OD-6 的 `≥85%` 对齐说明） | 11.8 |
| `_bmad-output/implementation-artifacts/deferred-work.md` | 复核已建 `7-6` 节（`OD-1`/`5`/`6`/`8`/`10`/`11`/`12` + 审查新增 `7-6-DF1` 18 表历史漂移基线 / `7-6-DF2` Schemathesis 3.39.16 bug / `7-6-DF3` 不可达 null 分支 / `7-6-DF4` 账户锁定 423 语义 / `7-6-DF5` `date-time` 极值 / `7-6-DF6` 存量红线债 + `/security/intrusions/stats` 路由遮蔽）；在 7-2/7-3/7-4/7-5 对应原节为承接留项追加注记并在收尾标清偿 | 0.8 / 14.5 |
| `README.md` / `docs/developer/` | **不修改**（README 面向用户，不写开发过程内容） | — |

### BDD 验收场景规划清单（`test_acceptance_api_contract.feature` — 33 条场景）

> 命名规则：`场景: <编号> <业务语义标题>`；全部纯内存/静态场景零外部 IO（不连坐 skip）；需真实服务的场景按需 `Given` 探活并精准标注完整 `@pytest.mark.<name>` marker（文件名 `test_acceptance_api_contract` 不含服务关键词，`tests/acceptance/conftest.py` 不会自动加标——**必须手工标注**）。

| 编号 | 场景 | AC | 外部依赖 / marker | 承载步骤要点 |
|---|---|---|---|---|
| S-01 | 静态规范通过 OpenAPI 3.1 结构校验 | AC-1 | 无 | 经 R2 端口 `check_spec` 对主规范（默认 `enforce_domain_error=True`）与嵌入规范（`enforce_domain_error=False`）执行；`is_valid` 均为真 |
| S-02 | 规范纯净度零违规 | AC-1 | 无 | 主规范 L1–L8 问题列表为空；计数等于冻结常量（71 路径 / 83 操作） |
| S-03 | 全部操作错误响应内联且引用统一错误体 | AC-1 | 无 | 按领域 `GatewayRouteTable` 口径逐操作断言 400（72）/ 403·411·413·429（70 非豁免）/ 401（67 受保护）/ `metrics` 403 为内联对象且 JSON schema 引用 `DomainErrorResponse`；`health`/`metrics` 不挂 411/413/429；`metrics` 的 `500 text/plain` 为唯一非 JSON 例外且待实现操作的 4xx 同样含 `content`；零 `ErrorResponse` |
| S-04 | 运行时与静态规范路径与方法集双向一致 | AC-2 | `create_app()`（JWT 注入） | 按有效路径映射，差集双向为空（白名单操作剔除后） |
| S-05 | operationId、请求体、响应与安全方案零漂移 | AC-2 | 同上 | 共享归一化对账器全维度差集为空；`title` / `version` / `Bearer` / 透传 `security: []`（含 `POST /auth/logout`）一致；无 `HTTPValidationError` 422 且业务 422 保留；请求体结构签名树、`format`、可空形态与 `204` 无 `content` 零漂移 |
| S-06 | 待实现白名单冻结且运行时不存在 | AC-2 | 同上 | 白名单（YAML 键口径）== 声明集合；映射有效路径后运行时路由表零命中 |
| S-07 | 运行时声明与真实行为一致 | AC-2 | Redis、PG（`@pytest.mark.redis` / `@pytest.mark.database`） | 非法请求体 / 非法 `role_id` → 400 `EXCEPTION_201`；未认证 → 401 `EXCEPTION_205` + `WWW-Authenticate`；网关注入 / 非白名单 IP 访问 `metrics` → 403；小桶实例超限 → 429 `EXCEPTION_501` + `Retry-After`；超体量 → 413 `EXCEPTION_504`；五类响应体过 `DomainErrorResponse`（500 见 S-30） |
| S-08 | 匿名层全量操作契约通过 | AC-3 | Redis、PG（`@pytest.mark.redis` / `@pytest.mark.database`） | 复用 `_schemathesis_runtime.py`（`_no_lifespan_asgi` + `PersistentASGITransport` + 全量快照 7 步 teardown）与 `exclude(operation_id=...)`；**`@when` 步骤内编程式遍历 `schema.get_all_operations()` 并 `res.ok()` 解包执行**（按 `_OPERATION_MAX_EXAMPLES` 控例，不叠加 `@schema.parametrize()`）；覆盖 72 操作 |
| S-09 | 认证层非排除操作契约通过 | AC-3 | Redis、PG（`@pytest.mark.redis` / `@pytest.mark.database`；写 MinIO 端点已入排除集，零 MinIO 依赖） | 独立临时 PG 库 + 全量快照 7 步 teardown + `GenerationConfig(with_security_parameters=False, allow_x00=False)` + `if case.headers is None: case.headers = {}` + `headers=` 注入管理员令牌（`POST /auth/logout` 用一次性专用 JWT）；`@when` 步骤内编程式 `res.ok()` 解包遍历执行 Positive（56 操作）与互斥四桶 Negative（`11+7+26+12==56`）；16 项排除集守卫；14+3 双守卫必然 2xx 基线（夹具前置 `EMBEDDING_API_URL` 非空合法与令牌 `username` ≤ 100 字符）；≥1000 例重跑原生 Negative 仅在显式设置 `SISYS_CONTRACT_NEGATIVE_EXAMPLES=1000` 时执行并落档（缺省关闭以保 S-11 预算） |
| S-10 | 契约测试检出契约违背 | AC-3 | Redis（`@pytest.mark.redis`） | 内存副本篡改规范 / 未声明状态码 / 探针路由返 5xx（零 PG 依赖）→ 对应检查项红；还原绿 |
| S-11 | 契约套件执行时间低于五分钟 | AC-3 | 同 S-09 | S-08 / S-09 结束时把耗时写入模块级 `_SUITE_TIMINGS`（同 `xdist_group` 同 worker），S-11 读取并断言累计墙钟 < 300 秒 × `SISYS_TEST_PARALLELISM`（不二次拉起全量套件；键缺失时 `pytest.skip`） |
| S-12 | 首版基线冻结且哈希锁定 | AC-4 | 无 | 基线存在、SHA-256 等于锁定常量、`info.version == "0.1.0"` |
| S-13 | 当前规范相对基线零破坏性变更 | AC-4 | 无 | `check_compatibility` 全部 `is_compatible`；白名单为空 |
| S-14 | 破坏性变更被逐类检出 | AC-4 | 无 | 先在基线副本为一个操作增补第二媒体类型（真实规范无多媒体类型操作，`*_CONTENT_TYPE_REMOVED` 两类须可构造），再内存副本注入全部 **15 类**破坏性变更（含响应非空→可空/`integer→number`/`enum` 扩大/`additionalProperties` 格放宽/非空联合语言扩大与 `security` 布尔蕴含违背）→ 全部 `BREAKING`；非破坏性对照（含响应可空→非空/`security` 新增 OR 项/可选请求体新增/`[number]→[number, integer]` 语言不变）全部 `NON_BREAKING` / `INFO` |
| S-15 | 弃用周期内移除被放行 | AC-4 | 无 | 基线标 `deprecated: true` 后移除 → `DEPRECATED_OPERATION_REMOVED` 不计破坏性 |
| S-16 | SAP 消息含协议版本且共十六字段 | AC-5 | 无 | 16 字段存在性与类型；区分 10 核心字段与 6 无默认必填字段；`protocol_version` 默认 `"1.0"` |
| S-17 | 遗留十五字段报文可反序列化并归一 | AC-5 | 无 | 删键报文 → 模块级 `bus.deserialize` 成功且版本归一；wire 往返相等 |
| S-18 | 不支持的协议版本被拒绝 | AC-5 | 无 | 7 类非法/不支持串（含 `"01.0"`）→ `EXCEPTION_463`，`context["supported"]` 为 `list` 保真；非字符串形态抛 `pydantic.ValidationError` |
| S-19 | 兼容窗口数学不变量守卫 | AC-5 | 无 | `validate_supported_versions` 验证 `1 <= len <= 2`、末项 == 当前版本、双元素同主版本且小版本差恒为 1；非法窗口（长 0/3、跨主版本、跳版本）被拒 |
| S-20 | 包级导入注册全部五十三个领域事件 | AC-6 | 无 | 注册表计数 53；6 个原漏注册事件在列 |
| S-21 | 每个事件规范化往返幂等 | AC-6 | 无 | 53 样本（含 14 个零参不可构造事件工厂）逐事件 `to_dict(from_dict(d)) == d` |
| S-22 | 容器与元素类型化还原 | AC-6 | 无 | 真实事件 `HeartbeatTriggered.todo_items: Sequence[str]` 还原为 `tuple`；函数体内动态合成事件（`finally` 从 `_registry` 弹出）覆盖 `list[UUID]` / `dict[str, Enum]` / `tuple[UUID, Enum]` / `Optional[容器]` 与 `str` 边界 |
| S-23 | 事件通道双登记五十六键全量一致 | AC-6 | 无 | yaml 与 `DEFAULT_MAPPINGS` 键值全等；零漏登 |
| S-24 | Alembic 全链往返 | AC-7 | PG（`@pytest.mark.database`） | 临时库 `upgrade head → downgrade base → upgrade head`；`alembic_version` 三态核对；临时库销毁 |
| S-25 | ORM 与迁移四维分层对账 | AC-7 | PG（`@pytest.mark.database`） | 按 `con.conrelid = i.indrelid AND con.conindid = c.oid AND con.contype IN ('p','u','x')` 剔除 PG backing index 后，表级（含 `saga_instance` 白名单）/ 列名与可空性（30/30）/ `memory_*` 5 索引与 `event_outbox` 新索引零差异；5 表 7 列类型与 18 表历史漂移双边等于冻结基线 |
| S-26 | 迁移链单 head 且脚本语法有效 | AC-7 | 无 | 单 head `"022"`、单 base `"001"`、22 个脚本 `ast.parse` 通过且 `upgrade`/`downgrade` 齐备 |
| S-27 | 三端口组合根接线可达 | AC-8 | 无 | `resolve` 三端口；运行态内省依赖 |
| S-28 | CLI check/compat/diff 输出与退出码 | AC-8 | 无 | `CliRunner` + 四格式；经 `typer.Exit` 实测门禁退出码 0/1；`--dry-run` 零 resolve 且先于 `--window` 校验（`--dry-run --window 0` 返 0）；`--mock` 固定四键 DTO |
| S-29 | CLI 启动轻量 | AC-8 | 无 | 子进程 `sys.modules` 零重模块（且控制器零 `typer` 导入） |
| S-30 | 网关五百兜底与 X-Request-ID 清洗一致性 | AC-8 | Redis（`@pytest.mark.redis`） | 真实 `create_app()` + 非法 `X-Request-ID` → 头体一致；故障探针走裸探针 app + 网关中间件（`test_internal_error_logs_a_quoted_request_id` 先例）或带管理员令牌穿过网关缺省规则 → 500 兜底体含 `context` 与清洗后 `X-Request-ID`；`raise_app_exceptions=False` |
| S-31 | 工具链钩子与 Makefile 路径真实可达 | AC-8 | 无 | 解析 `pre-push` 钩子（`pytest-bdd` 含 `-o addopts= --strict-markers`、`validate-schemas` 去 `types: [python]`）与 Makefile（无 `--bdd-verbose`、`test-contracts` 登记 `.PHONY`/`help:`）；`validate_schemas.py` 对破坏性样本退出码非零 |
| S-32 | 源码文档测试交付清单双向对账 | AC-9 | 无 | Markdown 正则解析 File List 五节 ↔ 验收冻结常量双向相等 + 磁盘非空 + 核心修改 AST 符号核验 |
| S-33 | 测试清单可收集 | AC-9 | 无 | 子进程 `--collect-only`（排除 `.feature`、`_openapi_reconcile.py` 与 `_schemathesis_runtime.py`）非零收集零错误；两辅助模块可导入；feature 场景全量绑定 |

### 最新技术与业界标准参考（Sources）

> 以下版本与 API 行为均为**2026-12-14 于本仓库 poetry 环境实测**；标准口径以官方规范为准。**本 Story 不升级任何依赖**。

| 主题 | 实测 / 标准结论 | 参考 |
|---|---|---|
| Schemathesis OpenAPI 3.1 支持 | `3.39.16` 默认拒绝加载 OAS 3.1（`SchemaError`）；须 `schemathesis.experimental.OPEN_API_3_1.enable()`（实验名 `openapi-3.1`，环境变量 `SCHEMATHESIS_EXPERIMENTAL_OPENAPI_3_1`，CLI `--experimental openapi-3.1`）；启用后 `from_path(docs/api/openapi.yaml, app=create_app(), validate_schema=True)` 走进程内 `ASGITransport`（**必传 `app=app` 且不覆写 `base_url`**，否则缺 `app` 走真网络、覆写 `base_url="http://testserver"` 会覆盖 `/api/v1` 致全 404） | Schemathesis 官方文档：https://schemathesis.readthedocs.io/ |
| Schemathesis Python API（实测签名与坑点） | `from_path(path, *, app=None, base_url=None, validate_schema=False, generation_config=..., **kwargs)`；`from_pytest_fixture(fixture_name)`；`schema.exclude(*, path=..., operation_id=...)`（`path=` 匹配含 `/api/v1` 的 `full_path`，**优先用 `operation_id=` 解耦**）；`GenerationConfig(with_security_parameters=False)`（防 `negative` 模式下修改认证头撞 `ignored_auth` / `NoneType` / 无参端点 200 假红）；`case.call_and_validate(*, headers=..., checks=(), additional_checks=(), excluded_checks=())`（Python API `checks=()` 默认跑全部 7 项 `ALL_CHECKS`）；`schemathesis.fixups` **无 `load` 函数**（真实 API `install/uninstall/is_installed`，且 `fast_api` fixup 与 multipart 无关并在 OAS 3.1 下篡改 `exclusiveMinimum`，**禁止启用**）；`@schema.auth()` 仅实例级而 `@schemathesis.auth()` 注册于全局 `GLOBAL_AUTH_STORAGE`；已知上游 bug：`schemathesis/specs/openapi/_hypothesis.py:109-110` 对零路径参数+仅可选 query 参数端点误标 `meta.path_parameters` 负向（`7-6-DF2`） | `poetry run python -c "import inspect, schemathesis; ..."` 与 `site-packages/schemathesis/` 源码实测 |
| Schemathesis CLI（实测选项） | `schemathesis run --experimental openapi-3.1 --checks all --hypothesis-derandomize --hypothesis-seed N --hypothesis-max-examples N --junit-xml FILE --app <importable.path> --base-url URL --header 'Authorization: Bearer …' --exclude-path-regex …`（OAS 3.1 下不加 `--fixups fast_api`） | `poetry run schemathesis run --help` |
| openapi-spec-validator | `0.7.2`：`validate()` 仅抛首条异常；收集多条结构问题必须用 `OpenAPIV31SpecValidator(doc)` 两阶段迭代（先 `schema_validator.iter_errors(doc)`，仅首阶段零错误再跑 `root_validator(schema_path)` 防非 dict 节点抛 `AttributeError`），仅读 `err.path` + `err.message[:256]`（**禁 `str(err)`**——会嵌入 36KB 整份文档）；旧接口 `validate_spec` 触发 `DeprecationWarning`；自带 `py.typed` | https://pypi.org/project/openapi-spec-validator/ |
| JSON Schema 2020-12 可空语义 | `Draft202012Validator({"type": "string", "nullable": True}).is_valid(None)` 实测为 `False`——`nullable`（`true`/`false`）在 OAS 3.1 下均废弃，可空须 `type: [T, "null"]` 或 `anyOf`/`oneOf` 含 `{type: null}`；`jsonschema 4.26.0` 无 `py.typed`（仓内 `stubs/jsonschema/__init__.pyi` 88 行） | OpenAPI 3.1.0 规范：https://spec.openapis.org/oas/v3.1.0 |
| FastAPI OpenAPI 生成 | `0.111.1` 默认生成 `openapi: "3.1.0"`；可选字段为 `anyOf: [{"type": …}, {"type": "null"}]`；缺省 `title="FastAPI"`、自动 `422 HTTPValidationError`、`OAuth2PasswordBearer` 安全方案；`operationId` 缺省取函数名；同名 Pydantic 模型碰撞生成全限定名；multipart 路由自动生成 `Body_*` schema；`APIRouter(tags=...)` 与子装饰器 `tags=` **拼接**而非覆盖 | https://fastapi.tiangolo.com/advanced/extending-openapi/ |
| 向后兼容判定口径 | 30 类归级表严格遵循子类型型变理论（请求逆变 $\text{Req} <: \text{Req}'$、响应协变 $\text{Res}' <: \text{Res}$）、OAS 3.1 §4.7.30 Security Requirement 布尔蕴含（列表 OR、对象内 AND）及业界 OpenAPI 破坏性变更规则集（oasdiff）；弃用周期对齐 OpenAPI `deprecated` 标记与 RFC 9745 `Deprecation` 头部语义（本 Story 仅落规范标记） | OpenAPI 3.1.0 §4.7.30；RFC 9745：https://www.rfc-editor.org/rfc/rfc9745 |
| JSON Pointer / HTTP 头部 | RFC 6901 §4/§6（先 URL `unquote`，切段后先 `~1`→`/` 再 `~0`→`~`）；RFC 9110 §5.5 字段值为可见 ASCII（`[\x21-\x7e]{1,128}`）、§8.3.1 媒体类型 `type/subtype` 大小写不敏感 | https://www.rfc-editor.org/rfc/rfc6901 ；https://www.rfc-editor.org/rfc/rfc9110 |
| 语义化版本 | API `info.version` 严格核心 SemVer 2.0.0（`^(?:0\|[1-9]\d*)\.(?:0\|[1-9]\d*)\.(?:0\|[1-9]\d*)$`，禁前导零）；基线按整数三元组比较排序 | https://semver.org/ |
| Alembic | `1.18.5`；`env.py` 以 `pg_registry.metadata` 为 `target_metadata` 并从 5 个 `POSTGRES_*` 拼装 `postgresql+asyncpg://` URL；001–021 均为三位数字 revision ID 且离线正逆 SQL 全部通过 | https://alembic.sqlalchemy.org/ |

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
|   |   |   ├── openapi_compatibility.py          # 向后兼容判定引擎（R1，纯标准库，30 类归级）
|   |   |   └── openapi_spec_linter.py            # 规范纯净度 linter L1–L8（R1，支持 enforce_domain_error）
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
|   |   └── storage/postgresql/
|   |       ├── models/
|   |       |   ├── __init__.py                   # 导入并导出 BrandTemplateModel、MemoryGroupMemberModel
|   |       |   └── outbox.py                     # 补两个索引声明
|   |       └── repository/
|   |           └── role_repository.py            # dict.fromkeys() 重复权限保序去重
|   ├── interfaces/
|   |   ├── api/
|   |   |   ├── openapi_schema.py                 # 运行时 OpenAPI 集中生成器（R4）
|   |   |   ├── request_id.py                    # X-Request-ID 共享清洗函数（R4）
|   |   |   ├── shared_models.py                  # DomainErrorResponse 模型
|   |   |   ├── exception_handlers.py             # 复用清洗函数；463 映射
|   |   |   ├── middleware/
|   |   |   |   ├── api_gateway.py                # 500 兜底体补全
|   |   |   |   └── exception_context.py         # X-Request-ID 清洗
|   |   |   └── （19 个已挂载修改路由 + 1 个未挂载引用同步） # operation_id / responses / auth 逐装饰器 tags / 边界加固 / 去 nonlocal
|   |   ├── sap/
|   |   |   ├── types.py                          # SAP 协议版本常量、validate_supported_versions 与 check_protocol_version
|   |   |   ├── message.py                        # protocol_version 字段
|   |   |   └── bus.py                            # 模块级 deserialize 版本校验
|   |   └── cli/
|   |       ├── main.py                           # 九模块挂载
|   |       ├── commands/contract_commands.py     # sisys contract 命令组（R4）
|   |       └── controllers/contract_controller.py# 轻量控制器（R4）
|   └── entrypoints/
|       └── api_app.py                            # 挂接 build_openapi_schema
|
├── tests/
|   ├── contracts/
|   |   ├── _openapi_reconcile.py                 # yaml ↔ runtime 共享归一化对账器
|   |   ├── _schemathesis_runtime.py              # Schemathesis 共享运行态辅助（PersistentASGITransport / 快照隔离 / 排除集）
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
| 静态规范规模 | `docs/api/openapi.yaml`：4,943 行，51 路径 / 59 操作 / 100 schema；`grep -c "nullable: true"` = 42（含 L3511 注释 1 行，真实键 41 处）；`ErrorResponse` 引用 71 处；`DomainErrorResponse` 引用 24 处；无顶层 `tags:` |
| 双向差异 | 共有操作 44；运行时独有 28；静态独有 15；共有 schema 77 个中 21 个属性或 `required` 漂移 |
| `openapi-spec-validator 0.7.2` | 对静态与运行时文档 `validate()` 均 0 错误（但 `validate()` 仅抛首错，多错收集须用 `OpenAPIV31SpecValidator(doc)` 两阶段迭代；结构校验不覆盖 `nullable` 语义与路径模板一致性——故须 L1–L8） |
| `schemathesis 3.39.16` | 默认加载 OAS 3.1 → `SchemaError`；`OPEN_API_3_1.enable()` 后 `from_path(docs/api/openapi.yaml, app=create_app(), validate_schema=True)` 走进程内 `ASGITransport`（不传 `app` 走真网络、传 `base_url="http://testserver"` 覆盖 `/api/v1` 致 404）；`exclude(path=...)` 匹配含 `/api/v1` 的 `full_path`；无 `fixups.load`；`schemathesis/specs/openapi/_hypothesis.py:109-110` 对零路径参数+仅可选 query 存在上游 bug；仓内零 import |
| 类型支持 | `schemathesis` / `openapi_spec_validator` / `referencing` / `hypothesis` 自带 `py.typed`；`jsonschema 4.26.0` 无 `py.typed`（仓内存根 `stubs/jsonschema/__init__.pyi` 88 行） |
| 依赖安装边界 | 运行期 `.venv` 源自 `deploy/docker/dockerfile.l2:37-39`（`dockerfile.app:39` 在 builder 阶段不被 production 拷贝）；`schemathesis` / `openapi-spec-validator` / `jsonschema` 现位于 dev 组（`pyproject.toml:140-142`）；`ci.yaml:132-141` `detect-changes` 不监听 `docs/**` |
| 工具链缺陷 | `.pre-commit-config.yaml:159` 与 `Makefile:105` 指向不存在的 `openapi/openapi.yaml`；`:147-155` `validate-schemas` 带 `types: [python]`；`.pre-commit-config.yaml:168` 与 `Makefile:318` 指向不存在的 `tests/features/` 且含无效参数 `--bdd-verbose`；`Makefile:100` `validate-schemas` 用裸 `$(PYTHON)`；`Makefile:110` 的 `schemathesis run` 缺 `--experimental openapi-3.1`；`scripts/tools/validate_schemas.py:17` `project_root` 指向 `scripts/`（虚绿）且 `:53` 要求领域事件含 Pydantic；`tests/unit/architecture/test_sqlalchemy_architecture.py:62` 路径不存在（虚绿） |
| 领域事件 | 53 个 `DomainEvent` 子类；仅 `import src.domain.events` 时注册 47（缺 `saga_events` / `sandbox_events` / `tool_chain_events` / `tool_schema_events`）；`base.py:387-411` `list`/`dict` 分支不可达且 `HeartbeatTriggered.todo_items` 注解为 `Sequence[str]`（非 `tuple[str, ...]`）；全仓 53 真实事件零 `list[UUID]`/`dict[str, Enum]` 字段；通道映射 56 键两侧全等 |
| SAP | `SAPMessage` 15 字段（10 核心字段 / 6 Pydantic 无默认必填）、无 `protocol_version`；`serialize`/`deserialize` 为 `bus.py` 模块级函数；绊线三处：`test_message.py:63-68`、`test_acceptance_sap_protocol.*`、`test_acceptance_agent_workflow.py:807-817`（`.feature:93-94`） |
| Alembic / ORM | 迁移 21 版本（`001`–`021`，三位数字 ID）单线性链且离线正逆 SQL 通过；导入 `BrandTemplateModel` 后 ORM 30 表 vs 迁移 28 表；27 共有表列名/可空性零差异，但 18 表存在历史索引/约束漂移（34 索引 / 2 表 CHECK / 3 表 UNIQUE 形态）及 5 表 7 列类型漂移；memory 三表无迁移（含 5 个索引）；`OutboxModel` 缺两索引声明；`event_store`/`idempotency_records` 为运行期原生表 |
| 异常码位 | 148 个异常类；`sap: (460, 469)` 已占 460–462；`510–519` 已由 Story 7-5 预留 `accessibility`（未登记于 `_code_ranges.py`）；`sisys-uni-exception-design.md` 为纯 LF（HTTP 映射在 §3.3、编码表在 §3.3.2） |
| Round 3 运行态形态实测 | 72 操作：`204` ×3（无 `content`）、`201` ×7；非 JSON 仅 3 个 multipart 请求与 `GET /system/metrics` 的 `200/500 text/plain`；`POST /plans/{plan_id}/export` 实返 `200 application/json` 元数据；参数 75 个（`path 37 / query 30 / header 8`[全部必填 `X-Tenant-ID`]）；15 个可选 query 为 `anyOf: [T, null]`、3 个可选 requestBody 为 `anyOf: [$ref, null]`；`additionalProperties` schema 对象型运行时 4 处；静态 8 处 `format: float`、7 处参数 `format: uuid` 漂移、现存 48 处 4xx/5xx 无 `content`（治理保留面 43 处）、2 处 `x-implemented: true`；63 个操作装饰器无显式 `responses=`（仅 9 个 `auth.py` 装饰器已有）；`POST /auth/login` 423 生产不可达、`POST /search/evaluate` 422 为死声明；Pydantic 2.13.4 宽容强转实测（`True→1`、`0→False`、`'yes'→True`，`StrictInt` 后 `audit/archive` 漏网 7/1500 → 0）；FastAPI 0.111.1 对同作 `response_model` 与 `responses=` 的模型产出 `-Input`/`-Output` 双名 schema；17 个必然 2xx 基线端点 13 个真机实测 200 + 4 个写端点源码确证 |

**Dev Story 实施实证记录（2026-12-17 Task 0，`poetry run python` / 只读命令实测，dev-base-sha=`bc5e50e5`）：**

| 实证项 | 结论 |
|---|---|
| 探针①（OAS 3.1 + 持久传输） | `OPEN_API_3_1.enable()` + `schemathesis.openapi.format("uuid", st.uuids().map(str))` 后 `from_path(docs/api/openapi.yaml, app=wrapped, validate_schema=True, generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False))`：`schema.base_url` 为 `None`、`base_path="/api/v1/"`、`get_base_url()=="file:///api/v1"`（加载器以文件 URI 为基址）；默认 `ASGITransport.send` 在 `base_url is None` 时回退 `case.get_full_base_url()`（→ `http://localhost/api/v1`），**自定义 `PersistentASGITransport(RequestsTransport)` 必须复刻该回退，否则请求 URL 为 `file://` 直接 `InvalidSchema`**。`TestClient` 未入上下文时每个请求新建 portal/事件循环，Redis 客户端跨循环返 `EXCEPTION_303`（限流存储不可用）；改为夹具级 `TestClient.__enter__()`（单 portal）+ `_no_lifespan_asgi` 拦截 lifespan（startup/shutdown 仅进出上下文各 1 次、应用自身 lifespan 未执行）后 12 个认证基线端点全部 200。109 请求 / 1.1 秒 |
| 探针②（延迟加载零副作用） | `from_pytest_fixture("<name>")` 产出 `LazySchema`（无 `transport` 属性，须在夹具内对 `from_path` 返回的具体 schema 覆写 `schema.transport`）；子进程仅 `import tests.contracts.test_api_contract_openapi_runtime` 后 `sys.modules` 零 `fastapi` / 零 `src.entrypoints.api_app`；`--collect-only` 224 用例零错误 |
| 探针③（3.39.16 API 落点） | `Ok`/`Err` 自 `schemathesis.internal.result` 导入（非 `result` 包）；`APIOperation` 无 `operationId` 属性，须经 `operation.definition.raw["operationId"]`；`verbose_name` 含完整路径（`PUT /api/v1/roles/{role_id}`）；`exclude(operation_id=[...])` 返回新实例；`DataGenerationMethod` 成员为**小写** `negative`（`NEGATIVE` 为 `AttributeError`）；`hypothesis.settings` 无 `profile=` 关键字，须 `settings.get_profile(name)` 取实例作装饰器；`GenerationConfig` 字段 `allow_x00 / graphql_allow_null / codec / with_security_parameters / headers / unexpected_methods` |
| 探针④（两阶段容错） | `OpenAPIV31SpecValidator(doc).schema_validator.iter_errors(doc)` 可收集多条（`responses: "bad"` → `'bad' is not of type 'object'`）；`root_validator` 为 `RootValidator` 对象**无 `iter_errors`**（`AttributeError`），整体判定走无参 `is_valid()`；对当前规范 `schema errors: 0` |
| 探针⑤（夹具前置与漏网基线） | 独立进程实测：`EMBEDDING_API_URL=""` 时 `runArchiveStalenessCheck` 400 / `listCheckpoints` 400、`queryBlmChainTrace` 503；设为不可达地址 `http://127.0.0.1:9/v1` 后三者 200（且 `getCurrentUser` / `listRoles` / `getSystemDashboard` / `searchAuditLogs` / `getSystemMetrics` 200）——夹具必须显式注入非空合法 `EMBEDDING_API_URL` |
| Negative 四桶机械推导 | 以运行时规范的「路径参数 / 必填 query / 可选 query / 请求体」形态推导 56 操作：B1 = 7（零路径纯 query：4 可选 + 3 必填 `getAuditArchiveStatus` / `listCheckpoints` / `queryBlmChainTrace`）；B3 = 12（11 零输入 + `logout` 可选体）；原生 11 = 9 个零路径 JSON 体 + 2 个路径参数操作（初版取 `uploadChunkedPart` / `assignRolePermissions`，Task 6.5 固定种子实测冻结）；B2 = 26 |
| `S(op)` 推导补正 | `login` / `refreshToken` 调用链真实抛 `AuthenticationError(205→401)`（`AuthServiceImpl.authenticate` / `refresh_token`），故事 30 项表未含——实施冻结表 `_OPERATION_SPECIFIC_STATUSES` 以 **32 个非空项**落位（`logout` 全路径无 raise，空集） |
| `openapi-spec-validator` / mypy | `poetry run openapi-spec-validator docs/api/openapi.yaml` 退出码 0（Task 0 未改规范本体）；新增 12 个测试/辅助文件 `mypy --no-incremental` 146 源文件零错误、`ruff check --no-cache` 零告警 |

### 完成清单 Completion Notes List

- [x] 故事需求从 `epics_v1.0.md` 提取并交叉核验 `prd.md`（NFR-INT-01 / NFR-INT-05 / NFR-IF-05）
- [x] 架构约束从 `architecture.md` / `interface-design.md` / `sisys-test-system-design.md` / `sisys-port-management-design.md` / `.importlinter` 与现有代码（立项 5 路并行 + Round 1 四路 D1 实证 + 三路 D2 审查）提取并独立复核
- [x] AC 与架构/规划五维一致性校验表（依据 `docs/developer/story-ac-consistency-check.md`）已完成并落表
- [x] 关键技术事实均经本仓库 poetry 环境与源码独立实测验证
- [x] 八项立项分歧（D-1 ~ D-8）已于 2026-12-14 经用户明确裁定全部按推荐方案执行并落档「用户裁定」；Round 1–4 审查新增最小面收敛（六类，含 Round 5 终审清偿后的口径）已单列说明并经 2026-12-17 用户确认追认
- [x] 前一个故事（Story 7-5）与 Epic 7 学习经验整合完成
- [x] SDD+TDD 融合开发要求、R1–R4 端口清单与方法契约、30 类变更归级表、L1–L8、领域 `GatewayRouteTable` 驱动错误响应策略、异常契约、API/CLI 契约、链路接线断言清单、治理表（OD-1~OD-12 + 留项核对 + 五维校验 + 范围边界 + 回归面 + 文档同步 + 33 场景 BDD 规划）定义完成
- [x] 状态设置为 `ready-for-dev`
- [x] **Dev Story Task 0（2026-12-17）**：冻结常量落位 `tests/contracts/test_api_contract_openapi_conformance.py`（72 运行时 + 11 待实现 `operationId` 全表、5 透传、`S(op)` 32 非空项、Negative 防漏网 9 模型）与 `tests/contracts/_schemathesis_runtime.py`（16 项排除集逐项附原因、14+3 必然 2xx 基线、慢操作控例、Negative 四桶初版）；全部契约/端口/验收红阶段骨架（10 契约 + 1 端口 + 1 feature + 1 步骤文件，224 用例可收集零错误，红阶段 66 失败 / 6 通过）；共享归一化对账器 `_openapi_reconcile.py`（签名树白名单 / 等价归一 / 环占位 / 19 类自检样本）；Schemathesis 持久传输 + 全量快照 7 步逆序 teardown；探针五项结论落档「调试日志引用」；`deferred-work.md` 10 条承接注记 + 7-6 节启动注记；三份架构文档同步（`architecture.md` / `interface-design.md` CRLF 保持、`sisys-uni-exception-design.md` 纯 LF 保持）；`openapi-spec-validator` 对规范本体仍通过；mypy / ruff 零告警
- [x] **Dev Story Task 1（2026-12-17）**：`src/domain/value_objects/api_contract.py`（30 类 `ApiChangeKind` + 7 值对象 + 12 常量 + `parse_api_version`）、`src/domain/services/openapi_compatibility.py`（30 类归级引擎：请求逆变 / 响应协变 / 安全布尔蕴含 / `additionalProperties` 三值格 / 非空联合语言包含 / 双侧 `$ref` 判环 / 深度 64 / 报告 1000）、`src/domain/services/openapi_spec_linter.py`（L1–L8 + `pending_operations`）、`src/domain/exceptions/sap_exceptions.py::SAPProtocolVersionError`（463，四项清单齐备）、`src/domain/ports/openapi_spec_{loader,validator}.py`；单测 311 用例全绿、10 个突变体击杀、新增领域文件分支覆盖率 96%~100%；实施补正：`login` / `refreshToken` 的 401 纳入 `S(op)`（32 个非空项）；`⊤(true)` 子类型语义与 σ 空核心方向经白盒用例勘正
- [x] **Dev Story Task 2+3（2026-12-17）**：R3 `src/infrastructure/contracts/`（`YamlOpenApiSpecLoader` 递归结构拷贝解除锚点共享——实测 `copy.deepcopy` 的 memo 语义会保留 YAML 别名同一性，故事「deepcopy 解除锚点」口径据此修正；`OpenApiSpecValidatorAdapter` 两阶段容错 + 悬空 `$ref`（`referencing.PointerToNowhere`）报告态兜底）、`src/infrastructure/config/api_contract.py` 三工厂、组合根注册三端口（W-01/W-02/W-03 转绿）、R2 `src/application/ports/api_contract.py` + `services/api_contract_service.py`；`openapi-spec-validator` 迁入主依赖组（lock 仅 5 包 `groups` 变化）；`stubs/jsonschema/__init__.pyi` 增补 `Draft202012Validator.validate`
- [x] **Dev Story Task 4（2026-12-18）**：`docs/api/openapi.yaml` 以运行时为结构真源、静态手写描述保留的一次性治理脚本重生成（71 路径 / 83 操作 / 126 schema；41 处 `nullable` 清零、3 条双前缀、畸形模板修正、`/security/integrity/verify` 误引修正、嵌入微服务拆分至 `docs/api/openapi-embedding.yaml`、死契约删除、11 项 `x-implemented: false` 白名单、单一 `Bearer` + 5 透传 `security: []`、27 个零契约操作补齐（含 3 个 multipart 规范名）、全部 83 个 operationId 冻结、错误响应以 `x-response-templates` 六锚点逐操作别名挂载（6 锚点 / 491 别名）、`ErrorResponse` 退役、静态先行形态（角色模型 DB 列宽上限 / `older_than_days` / `depth` / INT4 / `offset` / 7 处 `format: uuid` / `ToolVersionResponse.status` 四态 / 3 个可选请求体 `anyOf [$ref, null]` / `LogoutRequest` 组件））；12 个既有契约测试同步（`document_version` 删 6 个死契约测试、`embedding` 重组为 `TestEmbeddingContract`[W-07]）；AC-1 门禁 54/54 全绿、R2 `check_spec` 双规范零问题、6 类磁盘变异全部检出且字节级还原
- [x] **Dev Story Task 5（2026-12-18）**：运行时 Schema 真实化——集中式生成器 `src/interfaces/api/openapi_schema.py`（元信息 / 单一 `Bearer` / 透传 5 操作 `security: []` / 按 `build_default_route_table()` 注入网关错误响应 / 精准剥离自动 422 / 注入 `DomainErrorResponse`+`DomainErrorDetail` 并提升 `$defs` / 碰撞与 `Body_*` 重命名 / `separate_input_output_schemas=False`）经 `api_app.py` 的 `schema_cache` 挂接；`shared_models.py` 以 `DomainErrorResponse`/`DomainErrorDetail`（`cause` 经 `json_schema_extra` 改写为两分支 `oneOf`）退役 `ErrorResponse`；全部 72 运行时操作显式 `operation_id` 与按冻结表 `S(op)` 的 `responses=`（36 处 `ErrorResponse` 引用迁移）；`auth.py` 保留单工厂 + 逐装饰器 `tags` + `_parse_role_id` + 字段上限 + `StrictBool`；边界加固（`older_than_days` / `version` INT4 / `offset` / `depth` / `format: uuid` ×7 / `_safe_suffix` / `dict.fromkeys` / `ToolVersionResponse.status` 四态）；3 检索路由去 `nonlocal`；`monitoring.py` 与嵌入服务声明同步。7 个既有单测文件红补 23 个边界/反闭包用例（7 文件 172 passed）；15 项磁盘变异全部杀死且字节级还原（7 项零漂移门禁靶向：`operationId` / getRole 404 / login 423 / 网关 403 / `context` 改可选 / `format: uuid` / `depth`；8 项单测靶向：UUID 守卫 / `StrictBool` / `older_than_days` / `version` / `offset` / 去重 / 安全扩展名 / 闭包缓存）；零漂移门禁 40/40、conformance 54/54、16 个既有 `test_api_contract_*.py` 全绿（`accessibility` 四维同步补 OpenAPI 3.1 `type: [T, "null"]` 等价归一），`test_port_contract_api_contract.py` 仅 Task 11 CLI 用例红（预期）、`test_api_contract_compatibility.py` 仅 Task 7 基线用例红（预期）；`openapi_schema.py` 覆盖率 93%、`create_app()` 双实例 `openapi()` 逐字节相等、`lint-imports` 5/5；接口层/架构/存储层单测 3800 passed、认证集成 66 passed
- [x] **Dev Story Task 6（2026-12-18）**：循环 A——新建 `src/interfaces/api/request_id.py::sanitize_request_id`（`None → None`；非 `None` 标量 `str()`；`[\x21-\x7e]{1,128}` 全匹配否则 `None`），`exception_handlers.py`（`_extract_request_id` / `build_domain_error_response` 回退 `unknown`，删除私有 `_sanitize_request_id` / `_VALID_REQUEST_ID_RE`）、`exception_context.py`（非法回退 UUID）、`api_gateway.py::dispatch`（回退 `unknown`）三处共用；网关 500 兜底体补 `"context": {}` 与 `X-Request-ID` 头（W-08 / W-09 / OD-9，规范 `XRequestId` 描述已在 Task 4 先行）；`TestGatewayRejectionRendering`（7 例）与 `tests/unit/interfaces/api/test_request_id.py`（`TestSanitizeFunction` / `TestExceptionContextMiddleware` / `TestSharedWiring` AST 守卫，共 25 例）；`test_internal_error_logs_a_quoted_request_id` 的 ID 改为通过清洗的可见 ASCII（含双引号与反斜杠，仍断言日志加引号转义）。循环 B——匿名层 72 操作：15 个带路径参数操作的随机路径段被网关路径规范性校验先于认证以 400（`EXCEPTION_502 stage=path_validation`，声明内、实现合理）拒绝，测试口径改为「400 path_validation | 401」并新增确定性守卫「67 受保护操作以合法路径匿名调用恒 401 + `DomainErrorResponse` 校验」；`GATEWAY_METRICS_ALLOWED_NETWORKS` 改经 `contract_runtime(metrics_networks=...)` 注入（原手工 `setenv` 被夹具覆写）；检出力补真实规范内存篡改 ×2（`SystemHealthResponse.status` 改 integer → `response_schema_conformance`；删 `getRole` 401 → `status_code_conformance`）。循环 C——认证层 56 操作：共享传输层两处对齐 HTTP/requests 语义（`None` 查询参数不进 URL；可空查询参数的 JSON 化字面量 `"null"` 还原为省略——Schemathesis `jsonify_python_specific_types` 误伤 FastAPI `date-time` 解析）；原生 Negative 275 例实证「真实漏网 0、契约合法的生成器误判 95 例（`additionalProperties` 未约束对象的额外属性变异体等）」，新增 `schema_violations` 分类器（body + query + path + header 对静态契约）+ 自检，断言口径为「契约非法输入零 2xx」；角色路由 403 探针由 `GET /roles`（网关 `admin-roles` 规则仅限制 POST/PUT/DELETE，`list_roles` 任意认证用户可读——与处理器一致，非缺陷）改为 `GET /audit/logs`；411/413 改 `data=`（`starlette_testclient` 无 `content=`），413 用真实键 `GATEWAY_MAX_BODY_BYTES=16`；行为一致性补齐 400 / 401 / 403 ×3（role_routing + injection + metrics 来源网络）/ 411 / 413 / 429 / 500 九类真实响应体过 `DomainErrorResponse`。变异：M16–M21（去中间件清洗 / 正则放宽 `.*` / 删 `context` / 删 `X-Request-ID` / 去 dispatch 清洗 / 私有实现回退）与 M22–M24（排除集移回外部依赖操作 / 去令牌注入 / 令牌降权）9 项全部杀死且字节级还原；`stubs/jsonschema` 增补 `ValidationError.json_path`。实测：匿名层 27s、认证层 47s，两文件合跑连续 5 次 34 passed + 124 subtests、墙钟 50–56s（< 5 分钟）、临时库零残留（`pg_database` 零 `sisys_contract_*`）
- [x] **Dev Story Task 7（2026-12-18）**：先在终态 `docs/api/openapi.yaml` 的 `info.description` 增补「兼容策略与弃用周期」段（破坏性变更升次/主版本号并冻结上一版本为基线；移除操作前须至少一个基线版本标 `deprecated: true`；向后兼容变更不升主版本号；基线缺失即门禁不通过），确认 conformance 54/54 + 零漂移 40/40 + 引擎 29 例对终态规范收敛后，逐字节冻结 `docs/api/baselines/openapi-v0.1.0.yaml`（`cmp` 字节一致，SHA-256 `41575548790d3cb167c54995ecfb4001b699f8b05b7044ecbae5f655680762e9` 写入 `_BASELINE_SHA256`）；兼容门禁 35/35 全绿（基线存在 + 哈希锁 + 篡改 1 字节自愈、当前相对基线 `is_compatible` 且 `breaking_count == 0`、白名单为空、R2 端口真实基线目录联调通过 + 临时破坏性基线副本（`PATH_REMOVED`）被拒、内存副本 15 类 BREAKING 逐类检出、9 类非破坏性对照放行、弃用移除计 `allowed_removal`、同文档零变更、自引用规范 diff 不溢出、深度有界）；磁盘变异 M25（改坏 `operationId`）/ M26（收紧 `depth` 上限 4→2）/ M27（篡改基线 1 字节）3 项全部杀死且字节级还原（规范与基线 `cmp` 一致、哈希复核相等）
- [x] **Dev Story Task 8（2026-12-18）**：`src/interfaces/sap/types.py` 新增 `SAP_PROTOCOL_VERSION = "1.0"` / `SAP_SUPPORTED_PROTOCOL_VERSIONS = ("1.0",)` 单一真源、`validate_supported_versions`（窗口 1..2 项、格式合法、严格升序去重、同主版本、小版本连续、current 为末项——违反抛领域 `ValidationError` 并以 `context.reason` 指明 `length` / `malformed` / `ascending` / `same-major` / `consecutive-minor` / `current-last`）与 `check_protocol_version`（首行强制窗口不变量；格式 `^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$` 且在窗口内归一返回，否则抛 `SAPProtocolVersionError` 463）；`message.py` 增 `protocol_version: str = SAP_PROTOCOL_VERSION`（第 16 字段）；`bus.py::deserialize` 模型校验后调用版本校验；`__init__.py` 导出四新符号。绊线同步：`TestFifteenFields → TestSixteenFields`（16 字段 / 6 无默认必填 / 补充 6 含 `protocol_version` / 类型 `str` / 默认 `"1.0"`）、`test_bus.py` 文案、`test_acceptance_sap_protocol.{feature,py}`（`15 字段 → 16 字段`，满载实例显式 `protocol_version="1.0"`）、`test_acceptance_agent_workflow.{feature,py}`（「十五」→「十六」、`len == 16` + `protocol_version` 存在）；架构守卫异常定义点已在 Task 1 参数化为四类。新建 `tests/unit/interfaces/sap/test_protocol_version.py`（常量 / 窗口不变量正负 11 例 / 463 拒绝面 7 类 / `deserialize` 集成 5 类）；SAP 单测 + `test_sap_contract_message.py`（W-10）+ 架构守卫 + 集成 + 验收（SAP 协议全量 + agent workflow AC-4.1）178 passed；变异 M28（删 `deserialize` 版本校验）/ M29（默认版本改 1.1 窗口不变）/ M30（窗口跨主版本 `("1.0","2.1")`）/ M31（窗口上限放宽为 3）4 项全部杀死且字节级还原；`mypy` 与 `lint-imports` 5/5 零问题
- [x] **Dev Story Task 9（2026-12-18）**：`src/domain/events/__init__.py` 补 `saga_events` / `sandbox_events` / `tool_chain_events` / `tool_schema_events` 四模块导入与 `__all__` 导出（6 个原漏注册事件：`SagaStatusChanged` / `SandboxSessionStarted` / `SandboxSessionTerminated` / `SandboxExecutionFailed` / `ToolChainExecuted` / `ToolSchemaValidationFailed`）并补 `BackupCompletedEvent` / `EncryptionKeyRotatedEvent` 的 `__all__`（注册 47 → 53，静态扫描 53 个 `DomainEvent` 子类与注册表零差）；`base.py::_deserialize_value` 精确分派重排（`None` → `Union`/`UnionType` 逐非-None 分支递归 → `list`/`MutableSequence` → `tuple` 变长/定长 → `Sequence`（排除 `str`/`bytes`）→ `tuple` → `dict`/`Mapping` → `UUID`/`datetime`/`Enum`），消除原 `if origin is not None` 死分支（容器元素此前永不类型化还原）。契约测试口径修正：合成样本的元素枚举须定义在测试模块顶层（`get_type_hints` 以模块 globals 解析）、子类专属字段位于 wire 报文 `payload` 下、可靠通道独占事件无 `redis_channel` 键；移除 Task 0 骨架遗留的 `noqa: F401` 与 Task 1 遗留的 `type: ignore[arg-type]` 两处抑制注释。事件单测 28 文件 + 事件契约 6 + 通道映射 8 + 注册契约 7 共 567 passed；消息基础设施与架构测试 1834 passed；变异 M32（还原死分支）/ M33（删 `Sequence` 分支）/ M34–M36（删三处补导入）5 项全部杀死且字节级还原；`ruff` / `mypy` / `lint-imports` 5/5 零问题
- [x] **Dev Story Task 10（2026-12-18）**：`models/__init__.py` 导入并导出 `BrandTemplateModel` / `MemoryGroupMemberModel`（共享元数据 29 → 30 表）并删除 `__all__` 两处重复条目；`models/outbox.py` 补 `ix_event_outbox_status` / `ix_event_outbox_created_at` 声明（**实测修正**：两索引已由迁移 `001` 建出，缺口仅在 ORM 声明——`022` 不重复创建）；`models/memory.py` 的 `name` 唯一键改为具名 `UniqueConstraint("name", name="uq_memory_metadata_name")`（与迁移同名，消除 PG 自动命名 `memory_metadata_name_key` 的新表漂移）；新增 `deploy/postgresql/alembic/versions/022_memory_tables.py`（`revision="022"` / `down_revision="021"`，完整镜像三张记忆表 + 5 索引 + `fk_memory_change_history_memory_id` 外键 `ON DELETE CASCADE` + `(group_id, user_id)` 复合主键，`downgrade` 精确逆序）。对账查询修正：`_migration_indexes` 以 `pg_class c` 别名取索引名、`LEFT JOIN` 语义仅保留非 backing 索引（含非唯一）并按 `indkey` 真实列序拼接，`contype::text` / `confdeltype::text` 显式转文本（asyncpg 对 `"char"` 返回 bytes），ORM 侧索引与约束分离比对；`test_sqlalchemy_architecture.py::test_alembic_migration_syntax` 路径由不存在的 `alembic/versions` 修正为 `deploy/postgresql/alembic/versions` 并断言脚本数 ≥ 22（此前恒零脚本虚绿）。**实测落档（临时库 `upgrade head` 后）**：表级 31 = 31（30 ORM + `saga_instance` 白名单）、列名/可空性 30/30 零差异、类型漂移 **9 表 13 列**（故事预估 5 表 7 列——`jsonb` vs `json` 6 列、`timestamp without time zone` 5 列、`bigint` vs `int` 1 列等，按实测冻结）、索引/约束漂移 **18 表**（按 `(迁移侧独有, ORM 侧独有)` 元组冻结）；`memory_*` 三表与 `event_outbox` 索引零漂移。全链往返 `upgrade head → downgrade base → upgrade head` 幂等、迁移链健康（单 head 022 / 单 base 001 / 22 脚本双向函数与 `ast.parse`）；临时库变异 M37（`downgrade` 空实现）/ M38（删 `ix_memory_metadata_deleted_at`）/ M39（外键改 `RESTRICT`）/ M40（删 `OutboxModel` 索引声明）4 项全部杀死且字节级还原（列重命名/删索引两项由 `TestReconciliationDiscrimination` 在临时库内实证）；回归：unit（infrastructure / architecture / domain）10238 passed、集成（memory/outbox/brand/alembic）85 passed，并修正 Task 1 遗留的 linter 鲁棒性测试夹具（`responses.200` 无 `content` 致 `KeyError`）
- [x] **Dev Story Task 11（2026-12-18）**：循环 A——`src/interfaces/cli/controllers/contract_controller.py`（`PORT_NAME="api_contract_service"` / `LOADER_PORT_NAME="openapi_spec_loader"`，`run_check` / `run_compat` / `run_diff` 统一 `-> int`，零 `typer` 依赖，`yaml` / 校验器 / 领域常量全部延迟到 `real_runner` 或守卫函数体内；`_validate_path` 空路径 / NUL 路径 → 201、`_normalize_window` 以领域 `MAX_BASELINE_WINDOW` 为单一真源 → 201、守卫先于 resolve；`json` / `accessible` 完整结构，`table` / `pretty` 扁平摘要）、`src/interfaces/cli/commands/contract_commands.py`（两级形态 `check --spec/--lenient`、`compat --current/--baselines-dir/--window`、`diff --current/--baseline`，6 项共享选项；非零退出码显式 `raise typer.Exit(code=code)`——typer 忽略命令函数返回值）、`main.py` 挂载第九模块（`_APP_HELP` / docstring 八→九模块）。新建 `tests/unit/interfaces/cli/test_contract_commands.py`（命令组挂载与 6 项共享选项、`--dry-run` 零 resolve + `CommandContext.command == "contract <subcmd>"`、`--mock` 四键冻结 DTO、手写 Fake 服务四格式输出与退出码 0/1、`--window 0/3/-1` → 201、6 类空/NUL 路径 → 201、`--yes` 守卫、双子进程 `sys.modules` 轻量守卫）。**实测修正**：`yaml` 由存量 `tool` 命令组经领域值对象级联加载（非本 Story 引入），子进程 1 守卫列表移除 `yaml`、改由子进程 2 对 contract 模块单独守卫；typer `CommandInfo` 不携带参数定义，共享选项断言经 `typer.main.get_command` 的 click 命令树读取；`--window` 不设 typer `min/max`（click `IntRange` 会以 exit 2 抢先，绕过 201 守卫）。变异 M41（删 `typer.Exit` 转换）/ M42（删 `--window` 守卫）/ M43（控制器顶层 `import yaml`）/ M44（删 NUL 守卫）4 项全部杀死且字节级还原；真实基线目录 CLI 联调：`check` 主规范 / 嵌入规范（`--lenient`）退出 0、`compat` 真实基线 1 个零破坏性退出 0、`diff` 当前 ↔ 基线零变更退出 0、注入 `/legacy-only` 路径的临时基线副本 → `PATH_REMOVED` + `OPERATION_REMOVED` 退出 1；CLI 启动（import + `create_cli_app`）20 样本 P95 254ms（< 500ms）。循环 B——创建 `tests/unit/architecture/test_arch_api_contract.py`（`TestToolchainHooksReachable` / `TestMakefileTargetsReachable` / `TestValidateSchemasScript` / `TestCoverageGatesInterfacesTier`，11 例）：`.pre-commit-config.yaml` 三钩子统一 `stages: [pre-push]`、`validate-schemas` 去 `types: [python]`、`validate-openapi` → 三份规范文件、`pytest-bdd` → `pytest -o addopts= --strict-markers tests/acceptance --collect-only -q -p no:cacheprovider`（实测收集 1461 例 4.9s；故事预估 0.6s 为单文件量级）；`Makefile`（CRLF 保持）`validate-schemas` / `validate-openapi` / `validate-contracts`（进程内 ASGI，不依赖 `localhost:8000`，注释 Schemathesis CLI 等价命令仅 `--experimental openapi-3.1`）/ 新增 `test-contracts` / `test-bdd`（`tests/acceptance/ -v`）统一 `$(POETRY) run` 并登记 `.PHONY` 与 `help:`；`scripts/tools/validate_schemas.py` 重写为薄入口（`--spec` 可重复、`--expect-events` 缺省 53；R2 `check_spec` 主规范严格 + 嵌入规范宽松 + 领域事件注册校验；组合根 bootstrap 幂等守卫），删除「领域事件须含 Pydantic」错误规则与失效 `project_root`；`scripts/check_coverage_gates.py` 增设 `("src/interfaces", 85, "接口适配")` 档位（唯一真源 `COVERAGE_GATES`）——`tests/unit` 全量摸底 `src/interfaces/*` 实测 96%（本 Story 新增接口文件 openapi_schema 93% / request_id 100% / contract_commands 100% / contract_controller 97%），五档门禁实跑全绿。变异 M45（`validate-openapi` 改回 `openapi/openapi.yaml`）/ M46（`pytest-bdd` 加回 `--bdd-verbose`）/ M47（`validate-schemas` 加回 `types: [python]`）/ M48（Makefile `test-bdd` 加回 `--bdd-verbose`）4 项全部杀死且字节级还原；实跑：`poetry run python scripts/tools/validate_schemas.py` 退出 0、`make validate-schemas` / `validate-openapi` / `validate-contracts`（404 passed + 124 subtests，105s）/ `test-contracts`（2215 passed + 124 subtests，110s）全部退出 0；CLI + 架构 + 端口契约 1853 passed；`sisys-test-system-design.md` §6.3（契约测试文件清单与执行入口）/ §9.4（钩子表与修复注记）/ §10.1（接口层 ≥85% 档位）同步；`deferred-work.md` 的 `7-4-OD-25` / `7-5-OD-6` / `7-6-OD-6` 补 Task 11.7 实施注记（Task 14.5 终判后转已清偿）；`.gitea/workflows/*.yaml` 零改动
- [x] **Dev Story Task 6 补充（2026-12-18，用户裁定「不使用 subtests」）**：Schemathesis `from_pytest_fixture` + `@schema.parametrize()` 懒加载路径经 `schemathesis/lazy.py` → `pytest_subtests.SubTests` 把每个操作报成子测试（124 subtests），与项目「无 subtests 先例与规划」相悖。改为收集期按冻结 `operationId` 元组 `@pytest.mark.parametrize`（匿名层 70 / 认证层 54，零 `create_app()` 副作用不变），每例在 Hypothesis 内按确定性 profile 生成（`_schemathesis_runtime.run_examples`，失败自动收缩）；两文件合跑 156 passed（54s），输出零 subtests
- [x] **Dev Story Task 12（2026-12-18）**：新建 `tests/integration/test_integration_api_contract.py`（禁 `unittest.mock`，服务不可达 / 无 `CREATEDB` 动态 skip，`xdist_group("api-contract-integration")`）：`TestAlembicFullChainIntegration` 复用 Task 10 临时库工厂与 `_alembic_version` / `_migration_tables` 在真实 PostgreSQL 执行 `022 → 空 → 022` 全链往返（`memory_*` 三表随链建删）；`TestAuthenticatedContractUnderRealServices` 以 `contract_runtime(with_temp_database=True)` 对 54 非排除 + 2 慢操作逐操作 `run_examples`（`logout` 一次性专用令牌），必然 2xx 基线 14 受保护操作每例 2xx；**50 路并发**（5 只读端点 × 10，各用例独立 `fresh_peer()` 经 `_WrappedASGI(peer_header=...)` 按请求头注入对端 IP、`PersistentASGITransport.client` 单 portal 线程安全 `ThreadPoolExecutor(50)` 并发）100% 200 零 5xx、50 对端 IP 互异，耗时 < 60s × P（实测 ~1.3s）；`TestContractSuiteBudget` 子进程 `pytest <两运行态文件> -o addopts= -p no:cacheprovider -n 0` 退出 0、零跳过且墙钟 < 300s × P（实测 ~78s）。`_schemathesis_runtime` 同步：`no_lifespan_asgi(..., peer_header=)`、`contract_runtime(..., peer_header=)`、`PersistentASGITransport.client`。**CLI 对齐故事口径（实施修正）**：`compat` 选项名改为 `--spec` / `--baselines`（原 `--current` / `--baselines-dir`）；路径守卫与窗口校验移入 `real_runner`（`--dry-run` / `--mock` 零磁盘 IO 且先于窗口校验，与故事「dry-run 零 resolve 且先于 window 校验」一致），单测同步新增 `test_dry_run_precedes_path_and_window_validation`。**验收 33 场景全绿零跳过**（Task 0 骨架的 12 处缺陷逐项修正）：S-06/S-08/S-09 补「真实应用已通过契约运行态夹具构造」Given；429 探针由豁免的健康检查改登录端点（`TINY_RATE_LIMITS` 真实键名，骨架键名 `*_LIMIT/PER_SEC` 为错误名）；网关 500 探针改为「准入判定抛非领域异常」（`api_gateway_wiring()` 仅替换 `get_service` 为抛错替身）——真实装配下 `/api/v1/probe-500` 未在路由表登记，网关 fail-closed 返 503 而非 500；匿名层慢操作 `getSystemDashboard` 并入逐操作执行（合并 72）；原生 Negative 仅保留 11 操作（骨架的排除式把 `archivePlan` 等 16 项有状态操作与 11 项待实现白名单一并放入 → `POST /archive/archive` 大载荷触发 PG 字符编码 500）；漏网判定改 `schema_violations`（与契约层同口径）；S-11 计时改为子进程自测（原读取契约模块 `_SUITE_TIMINGS` 在 xdist 默认 `load` 调度下跨 worker 恒缺失 → 永久跳过）；S-28 破坏性副本改为 `CreateRoleRequest.required = []`（移除 4xx 响应按引擎归级 `RESPONSE_ERROR_STATUS_REMOVED` 非破坏性）；S-23 可靠通道事件无 `redis_channel` 键；S-25 CLI 子进程守卫移除 `yaml`（存量 `tool` 命令组经领域值对象级联加载，非本 Story 引入）；S-29 类型漂移按实测 9 表 13 列；S-30 非法 `X-Request-ID` 改含空格形态（CR/LF 在 HTTP 客户端层即被拒绝不可达）；S-31 Makefile 通配路径经 glob 核验；注入 15 类破坏性变更补 `mutate_current is not None` 守卫；`_non_exempt_gateway` 比较键统一为字符串状态码。稳定性（12.4）：集成 + 验收连续 2 轮全绿（集成 4 passed 112–123s / 验收 34 passed 86s），余 3 轮见下条续记
- [x] **Dev Story Task 13（2026-12-18）**：扩展 `tests/unit/architecture/test_arch_api_contract.py`（复用 `test_arch_accessibility.py` 的模块感知全量 import 解析 `_iter_full_imports` 与 DFS 判环器 `_find_cycle`，跨测试模块导入先例同该文件对 `test_arch_rest_api` 的复用）：验证器 A `TestHexagonalLayerBoundaries`（15 个新增模块：domain 5 文件零第三方 + 禁外层 + 全文禁 pydantic/sqlalchemy 字串；application 2 文件禁 infrastructure/interfaces/composition_root/entrypoints；R3 适配器 4 文件禁 interfaces/composition_root/entrypoints；interfaces 4 文件禁 infrastructure/composition_root/entrypoints——函数体内延迟导入与相对导入一并覆盖）；`TestCycleDetectionAndValidatorSelfCheck`（顶层 import DFS 判环 + 正负内存样本自检：延迟导入 / `from src import infrastructure` / 四级相对导入绕过必红、顶层解析对函数体导入不计、环样本必红）；验证器 B `TestCliLightweightWiring`（CLI 两模块顶层零 13 类重模块导入、控制器全文零 typer、`sanitize_request_id` 在 `src/` 内 AST 恰一处 `def`）；`TestWiringChecklistBidirectional`（解析故事 5 列接线清单：编号恰 `W-01`~`W-14`、承载两两互异、每行 `::def` / `::class` 经 AST 定义核验在位、`::class` 承载至少 2 个测试方法防挂名）；W-09 承载类按清单命名 `TestRequestIdSanitization`。架构目录 1440 passed（本文件 49 例）；变异 M49（删 `W-08` 清单行）/ M50（重命名 W-08 承载类）/ M51（commands 顶层 `import yaml`）/ M52（application 端口 ↔ 服务制造环）4 项全部杀死且字节级还原
- [x] **Dev Story Task 12 续记（2026-12-18，12.4 稳定性 5 轮）**：集成 `test_integration_api_contract.py` 与验收 `test_acceptance_api_contract.py` 连续 5 轮全绿零跳过——集成 4 passed（111–123s）/ 验收 34 passed（85–87s）；第 5 轮验收含 File List 双向对账更新（见 Task 14）
- [x] **Dev Story Task 14（2026-12-18）**：AC-9 收尾场景 S-32/S-33（File List 五节 ↔ 验收冻结常量双向相等、磁盘非空、核心修改点 AST 符号核验、`test_feature_scenarios_all_bound` 与子进程 `--collect-only` 非零收集）随验收 34/34 全绿。**一次性收尾 `git diff --name-only bc5e50e5..HEAD` 手工核对**：132 个变更文件中冻结清单零「零改动项」（127 项全部有差），补入 2 个漏登项 `src/infrastructure/storage/postgresql/models/memory.py`（具名唯一键）与 `stubs/jsonschema/__init__.pyi`（存根增补）——故事 File List「待修改既有源码、配置与工具脚本」46 → 48 项，验收冻结常量与节计数同步；`scripts/check_coverage_gates.py` 条目口径由「未增设时收尾移出」改为「已增设」。**全量门禁**：`ruff check --no-cache` / `ruff format --check`（2084 文件）/ `mypy --no-incremental src/ tests/`（2071 文件零问题）/ `lint-imports` 5/5 / Bandit（`-ll`）零问题 / `detect-secrets` 零命中 / 新增行抑制注释与裸 `ValueError`·`HTTPException`·内置异常继承 grep 零命中 / 提交信息零 AI 署名。**14.5 档位终判**：`tests/unit` 全量 + `coverage` → domain 97% / application 93% / infrastructure 88% / interfaces 96% / overall 92%，五档门禁全绿（`src/interfaces` 85% 档位维持增设）；本 Story 新增接口文件 openapi_schema 93% / request_id 100% / contract_commands 100% / contract_controller 97%（均 ≥85%）；CLI 启动 P95 254ms（Task 11）。**实施修正**：`validate_schemas.py` 事件注册计数仅统计 `src/domain/events` 包内定义的事件类（存量 5 个单测模块在模块级定义合成 `DomainEvent` 子类污染注册表，全量单测同进程下原计数 54 → 误报）；单测全量 14580 passed。`deferred-work.md`：本 Story 承接的 8 项留项（`7-2-DF7` / `7-2-DF15②` / `7-2-DF28` / `7-3-OD-5` / `7-3-DF30` / `7-4-DF4` / `7-5-DF1` / `7-5-DF2`）补「已清偿」注记，`7-4-OD-25` / `7-5-OD-6` / `7-6-OD-6` 随档位增设转「已清偿」；Story Status `in-progress` → `review`（v1.7.0），`sprint-status.yaml` 同步
- [x] **Dev Story Task 14 补充（2026-12-18，用户裁定 a + b）**：**（a）`validate_schemas.py` 事件校验由「计数 + 缺失报告」改为集合相等**——包内注册键集合 == 包内 `DomainEvent` 子类声明的 `event_type` 集合（AST 扫描补齐 `field(default="X", init=False)` 形态——原扫描仅识别裸常量，对真实事件恒为空集，缺失报告形同虚设）且计数 == 53，报告「未注册 / 多余注册」双向差集；契约测试 `test_event_contract_registry._all_event_classes` 同步补齐字面量提取。**（b）根因修复：领域事件注册表隔离夹具落位根 `tests/conftest.py`**（`tests/unit/conftest.py` 仅覆盖 unit 目录，`pytest tests/` 单进程混跑时 contracts 先于 unit 执行仍被污染）——辅助函数 `test_owned_domain_events` / `stash_test_domain_events` / `restore_test_domain_events` / `module_referenced_domain_events` 落位 `tests/fixtures.py`：session 级 autouse 夹具在会话开始暂存并弹出全部测试代码条目（归属判定按类所在模块文件是否位于 `tests/` 目录——pytest 缺省 `prepend` 导入模式下无 `__init__.py` 的目录以基名导入，`__module__` 不含 `tests.` 前缀，纯前缀判定漏掉 `saga/` 与 `messaging/` 三个模块），module 级 autouse 夹具仅在本模块用例执行期间回填模块命名空间（定义或导入）引用的条目、结束后弹出本模块执行期新增的全部测试条目（含函数体内定义——`test_domain_event_enhanced.py` 等 4 处）；存量 `test_event_outbox_adapter.py::test_registry_contains_all_subclasses` 断言收窄为生产事件子类（测试子类按隔离纪律不注册）。`test_arch_api_contract.py` 新增 6 例（外部测试事件不破坏包级校验 / 包内残留注册被报告 / 静态扫描恰 53 且与包内注册相等 / 暂存-还原往返 / 模块引用筛选 / 非归属模块执行期零 `tests` 条目）；变异 M53（脚本去掉包前缀过滤）/ M54（归属判定回退纯前缀）全部杀死且字节级还原；`pytest tests/unit tests/contracts` 单进程混跑 16923 passed（此前该组合因注册表污染必红），`validate_schemas.py` 退出 0，ruff / mypy 零问题，新增行零抑制注释

- [x] **Dev Story 全量混跑修复（2026-12-18，用户全量 `pytest tests/unit/ tests/integration/ tests/acceptance/ tests/contracts/` 报 11 失败）**：两类根因。**（1）领域事件注册表污染 10 例同源**——`test_outbox_processor.py` / `test_postgresql_outbox_repository.py` / `test_integration_outbox_termination.py` 把**生产基类**注册到测试假键 `DomainEvent.register("TestEvent", DomainEvent)`，`tests/fixtures.py` 的归属判定仅按类所在模块（基类模块在 `src.` 下）漏掉该条目，执行期注册后泄漏至同进程后续模块（注册契约 3 例：计数 54 / 往返失配 / 通道无映射；`validate_schemas.py` 同进程「多余注册」退出 1 致 arch 3 例；验收 S-20~S-23）。修复：`_is_test_registration` = 类所在模块位于 `tests/` **或** 键 ≠ 类自身声明的 `event_type` 缺省值（dataclass 字段描述符；基类为空串）；`module_referenced_domain_events` 仅回填**测试定义**的事件类（生产基类几乎被每个测试模块导入，按类引用回填会把它泄漏到注册计数类用例）；`test_integration_outbox_termination.py` 模块级注册改为用例级 autouse 夹具注册（收集期注册被会话级隔离弹出、用例期不可见，行内注册同步去除）。arch 新增 `test_production_class_registered_under_test_key_is_stashed_but_never_refilled`；变异 M55（去掉「键 ≠ 声明」分支）/ M56（回填去掉仅测试定义类过滤）全部杀死且字节级还原。**（2）`test_integration_domain_dictionary.py::test_snapshot_and_rollback` `assert 3 == 1`**——验收 S-09 认证 Positive 层在**共享测试库**上执行写操作，残留 2 条快照（`created_by='contract-admin-*'`）把 `dictionary_snapshots` 全局版本计数（`max(version)+1`）顶高。修复：S-09 `_authenticated` 改用 `_open_runtime(context, with_temp_database=True)`（临时库 + alembic head，teardown `DROP DATABASE`；无 CREATEDB 权限捕获 `ProgrammingError` 动态跳过）；存量用例断言带场景身份（「当前最大版本 + 1」并回滚至本用例快照）；一次性精准清理本次残留行（快照 2 / 词条 4 / 角色 5 / 无障碍偏好 2 / `DictionaryUpdated` outbox 4，共 17 行，均带契约标记或 Hypothesis 乱码特征；其它故事测试残留行不动）。File List「待修改既有测试文件」35 → 37 项。**验证**：单进程混跑（contracts → arch → messaging → saga → events → integration 共 13 文件）233 passed；验收 33 场景 + 集成 38 passed；全量 **19341 passed / 9 skipped / 2 failed（701.70s）**——原 11 项全部转绿，余 2 项为与本 Story 无关的环境/负载抖动：EPO 真实端点 HTTP 403（`.env` 凭据被同 worker 其它入口载入致用例未跳过，独立运行即 skip）、`test_acceptance_redis_cache_layer::test_会话状态保存与恢复`（`RedisSessionStorage.save/load` 吞 `ConnectionError` 致 `load` 得 `None`，独立与整文件复跑均绿）；ruff / mypy 零问题

### 文件清单 File List

> **收尾对账规则（AC-9）**：持久化验收场景 S-32 以 Markdown 正则 `_parse_file_list_section()` 解析下方五节 ↔ 验收文件冻结常量元组双向相等 + 逐项核验磁盘存在非空 + 核心修改文件 AST 符号在位（不依赖会在后续提交或浅克隆 CI 中永久变红的 `git diff <sha>..HEAD`）；开发收尾时另以一次性手工命令 `git diff --name-only <dev-base-sha>..HEAD`（`<dev-base-sha>` 为 Dev Story 启动前的文档终稿收敛提交）复核——**最终零改动的文件须在收尾前从清单移除**，保证清单与实际变更双向一致。

**创建的文件/Created Files (Create Story):**
- `_bmad-output/implementation-artifacts/stories/7-6-api-contract-testing-openapi.md`

**同步更新的台账/Updated Tracking Files (Create Story / Docs Review / Dev Story Task 0.8 & 14.5):**
- `_bmad-output/implementation-artifacts/sprint-status.yaml`
- `_bmad-output/implementation-artifacts/deferred-work.md`

**待创建源码、迁移与规范基线/To Be Created Source, Migration & Spec (Dev Story 实施 — 18 项):**
- `deploy/postgresql/alembic/versions/022_memory_tables.py` - memory 三表迁移（含全部 5 个索引与外键/主键）
- `docs/api/openapi-embedding.yaml` - 嵌入微服务 OpenAPI 3.1 规范（自主规范拆分；含 2 处 `nullable` 治理、2 个 `operationId` 与 503 包装 schema `EmbeddingHealthErrorResponse`）
- `docs/api/baselines/openapi-v0.1.0.yaml` - 首版冻结基线（Task 7.3 冻结）
- `src/domain/value_objects/api_contract.py` - 契约值对象（30 类变更）与单一真源常量
- `src/domain/services/openapi_compatibility.py` - 向后兼容判定引擎（30 类归级，请求逆变/响应协变/安全布尔蕴含）
- `src/domain/services/openapi_spec_linter.py` - 规范纯净度 linter（L1–L8，支持 `enforce_domain_error`）
- `src/domain/ports/openapi_spec_loader.py` - R1 规范加载端口
- `src/domain/ports/openapi_spec_validator.py` - R1 规范校验端口
- `src/application/ports/api_contract.py` - R2 契约服务端口与冻结 DTO
- `src/application/services/api_contract_service.py` - 契约治理编排
- `src/infrastructure/contracts/__init__.py` - 基础设施契约包导出
- `src/infrastructure/contracts/yaml_spec_loader.py` - R3 YAML/JSON 规范加载器（`to_thread` + `deepcopy`）
- `src/infrastructure/contracts/openapi_spec_validator_adapter.py` - R3 OpenAPI 3.1 两阶段容错校验适配器
- `src/infrastructure/config/api_contract.py` - 3 个端口 `build_*(resolver)` 装配工厂
- `src/interfaces/api/openapi_schema.py` - 运行时 OpenAPI 集中生成器（领域 `GatewayRouteTable` 驱动 + `DomainErrorResponse` `$defs` 提升 + 4 个碰撞名与 3 个 `Body_*` 消歧）
- `src/interfaces/api/request_id.py` - `X-Request-ID` 共享清洗函数
- `src/interfaces/cli/controllers/contract_controller.py` - CLI 契约治理轻量控制器（零 `typer` 导入）
- `src/interfaces/cli/commands/contract_commands.py` - CLI `sisys contract` 命令组（`typer.Exit` 退出码）

**待修改既有源码、配置与工具脚本/To Be Modified Source, Config & Tooling (Dev Story 实施 — 48 项):**
- `src/composition_root.py` - 注册 3 个契约治理端口
- `src/domain/events/__init__.py` - 补 4 个事件模块导入与 `__all__` 导出
- `src/domain/events/base.py` - `_deserialize_value` 精确分派 `Union`/`UnionType` 与 `list`/`tuple`/`Sequence`/`dict`
- `src/domain/exceptions/sap_exceptions.py` - 新增 `SAPProtocolVersionError`（EXCEPTION_463，含 `context_extra` 与 `list(supported)`）
- `src/domain/exceptions/_code_ranges.py` - 登记子域归属
- `src/domain/exceptions/__init__.py` - 导出新异常
- `src/infrastructure/storage/postgresql/models/__init__.py` - 导入并导出 `BrandTemplateModel` 与 `MemoryGroupMemberModel`；删除重复条目
- `src/infrastructure/storage/postgresql/models/outbox.py` - 补两个索引声明
- `src/infrastructure/storage/postgresql/models/memory.py` - `name` 唯一键改为具名 `UniqueConstraint("name", name="uq_memory_metadata_name")`（与迁移 022 同名，零新表漂移）
- `src/infrastructure/storage/postgresql/repository/role_repository.py` - `_save_permissions` 对 `permissions` 做 `dict.fromkeys()` 保序幂等去重
- `src/interfaces/sap/types.py` - 协议版本常量、`validate_supported_versions` 与 `check_protocol_version`
- `src/interfaces/sap/message.py` - `protocol_version` 字段
- `src/interfaces/sap/bus.py` - 模块级 `deserialize` 协议版本校验
- `src/interfaces/sap/__init__.py` - 导出新符号
- `src/interfaces/api/shared_models.py` - `DomainErrorDetail`（`model_rebuild()` + 动态提取 `self_ref`，无 `DomainErrorCause`）/ `DomainErrorResponse`；`ErrorResponse` 退役
- `src/interfaces/api/exception_handlers.py` - 复用共享清洗函数；注册 463 映射
- `src/interfaces/api/middleware/api_gateway.py` - `dispatch` 清洗 `X-Request-ID`；`_reject` 500 兜底体与头补全（日志保留 `_quoted`）
- `src/interfaces/api/middleware/exception_context.py` - `X-Request-ID` 清洗
- `src/interfaces/api/agents.py` - 路由契约对齐（`operation_id` / `responses=`）
- `src/interfaces/api/archive_query.py` - 路由契约对齐
- `src/interfaces/api/audit.py` - 路由契约对齐；`ArchiveRequest.older_than_days: StrictInt = Field(default=30, ge=1, le=36500)`；`log_id`（路径与 query 共 2 处）补 `format: uuid` 注解（碰撞重命名归口 `openapi_schema.py`）
- `src/interfaces/api/auth.py` - 路由契约对齐；`ErrorResponse` 迁移；保留 `create_auth_router` 单工厂，移除路由器级 `tags` 改为 4 个 `/auth/*` + 7 个 `/roles/*` 逐装饰器单元素 `tags`；`_parse_role_id` 兜底 5 端点 500→400；`DELETE /roles/{role_id}` 补 `422`/`409`；角色请求模型长度对齐 DB 列宽；`is_system_reserved`/`is_active` 收紧 `StrictBool`；移除 `/auth/login` 死声明 423；5 处 `role_id` 补 `format: uuid` 注解
- `src/interfaces/api/checkpoints.py` - 路由契约对齐
- `src/interfaces/api/crawler.py` - 路由契约对齐
- `src/interfaces/api/document_upload.py` - 路由契约对齐；`NamedTemporaryFile` 仅取安全扩展名消除 `/` 500
- `src/interfaces/api/documents.py` - 路由契约对齐
- `src/interfaces/api/domain_dictionary.py` - 路由契约对齐；`DictionaryEntryUpdate.version` 与 `rollback` `version` 加 PG `INT4` 边界；`active` ×2 收紧 `StrictBool`
- `src/interfaces/api/equilibrium_security.py` - `ErrorResponse` 引用迁移（未挂载路由，22 处模型引用同步）
- `src/interfaces/api/health_dashboard.py` - 路由契约对齐（保留全部 15 个 schema 属性位 `description` 不变）
- `src/interfaces/api/monitoring.py` - 路由契约对齐：`operation_id` 与 `responses={500: text/plain}`（唯一非 JSON 例外四元组），`tags` 保持运行时事实 `[monitoring]`
- `src/infrastructure/external_services/embedding/embedding_api_server.py` - 补 `operation_id` ×2（`getEmbeddingHealth` / `createEmbeddings`）与 `/health` 的 `responses={503: ...}`（W-07 诚实契约，零行为变更）
- `src/interfaces/api/plans.py` - 路由契约对齐；`GET /plans/{plan_id}/trace` 的 `depth` 加 `Query(default=4, ge=1, le=4)`
- `src/interfaces/api/relevance_evaluation.py` - 路由契约对齐；移除 `nonlocal` 永久闭包缓存
- `src/interfaces/api/strategic_archive.py` - 路由契约对齐；`list_entries` `offset` 加 `le=1_000_000`（碰撞重命名归口 `openapi_schema.py`）
- `src/interfaces/api/summary.py` - 路由契约对齐；移除 `nonlocal` 永久闭包缓存
- `src/interfaces/api/system.py` - 路由契约对齐
- `src/interfaces/api/tool_execution.py` - 路由契约对齐
- `src/interfaces/api/tools.py` - 路由契约对齐（`operation_id` / `responses=`）并将 `ToolVersionResponse.status` 收窄为四态 `Literal` 对齐领域枚举与静态契约
- `src/interfaces/api/traceability.py` - 路由契约对齐；移除 `nonlocal` 永久闭包缓存
- `src/entrypoints/api_app.py` - 挂接 `build_openapi_schema`
- `src/interfaces/cli/main.py` - 九模块挂载与 `_APP_HELP` 文案
- `pyproject.toml` - `openapi-spec-validator` 迁入主依赖组
- `poetry.lock` - 依赖组迁移后的锁文件
- `.pre-commit-config.yaml` - 三项 `pre-push` 钩子路径、去 `types: [python]`、`pytest-bdd` 补 `-o addopts= --strict-markers` 与语义修复
- `Makefile` - `validate-schemas` / `validate-openapi` / `validate-contracts` / `test-bdd`（去 `--bdd-verbose`）修复与 `test-contracts` 新增（含 `.PHONY` 与 `help:`）
- `scripts/tools/validate_schemas.py` - 重写为串联 R2 端口与事件注册的真实校验
- `scripts/check_coverage_gates.py` - `src/interfaces` 档位（Task 11.7 摸底实测 96% → 已增设 `("src/interfaces", 85, "接口适配")`，唯一真源 `COVERAGE_GATES`）
- `stubs/jsonschema/__init__.pyi` - PEP 561 存根增补 `Draft202012Validator.validate` 与 `ValidationError.json_path`

**待修改既有文档/To Be Modified Docs (Dev Story 实施 — 5 项):**
- `docs/api/openapi.yaml` - 全量治理（纯净度 / 28 操作补齐 / schema 对齐 / `operationId` / 领域驱动错误响应 / `XRequestId` 描述 / 兼容策略段）
- `docs/architecture/architecture.md` - 项目结构树与九模块注记（CRLF）
- `docs/architecture/interface-design.md` - §4.3 / §7.4 / §8.2 注记 / §14.1 / §14.3（CRLF）
- `docs/architecture/sisys-uni-exception-design.md` - §3.3（HTTP 映射表）/ §3.3.2（编码与子域范围表）登记 463（**纯 LF**）
- `docs/architecture/sisys-test-system-design.md` - §6.3 / §9.4 / §10.1 契约测试、钩子与覆盖率口径（纯 LF）

**待创建测试文件/To Be Created Tests (Dev Story 实施 — 26 项：23 个 `.py` 测试 + 2 个 `.py` 辅助 + 1 个 `.feature`):**
- `tests/contracts/_openapi_reconcile.py` - yaml ↔ runtime 共享归一化对账器（非测试辅助模块）
- `tests/contracts/_schemathesis_runtime.py` - Schemathesis 共享运行态辅助（`_no_lifespan_asgi` / `PersistentASGITransport` / 10 项保留快照 7 步 teardown / 16 项排除集 / 14+3 必然 2xx 基线，非测试辅助模块）
- `tests/contracts/test_port_contract_api_contract.py` - 端口契约与接线测试
- `tests/contracts/test_api_contract_openapi_conformance.py` - AC-1 静态规范纯净度与结构门禁
- `tests/contracts/test_api_contract_openapi_runtime_drift.py` - AC-2 运行时零漂移门禁
- `tests/contracts/test_api_contract_openapi_runtime.py` - AC-3 Schemathesis 匿名层（72 操作）
- `tests/contracts/test_api_contract_openapi_runtime_auth.py` - AC-3 Schemathesis 认证 Positive（56 操作）/ 互斥四桶 Negative 与七类行为一致性
- `tests/contracts/test_api_contract_compatibility.py` - AC-4 向后兼容门禁
- `tests/contracts/test_sap_contract_message.py` - AC-5 SAP 消息契约
- `tests/contracts/test_event_contract_registry.py` - AC-6 领域事件契约
- `tests/contracts/test_database_contract_alembic.py` - AC-7 数据库契约（全链往返 + 四维对账）
- `tests/unit/domain/value_objects/test_api_contract.py` - 契约值对象单测
- `tests/unit/domain/services/test_openapi_compatibility.py` - 兼容性引擎（30 类）单测
- `tests/unit/domain/services/test_openapi_spec_linter.py` - linter（L1–L8）单测
- `tests/unit/domain/ports/test_openapi_spec_ports.py` - R1 端口契约单测
- `tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py` - R3 加载器与两阶段容错校验适配器单测
- `tests/unit/infrastructure/config/test_api_contract_wiring.py` - 装配工厂单测
- `tests/unit/application/services/test_api_contract_service.py` - 应用服务单测
- `tests/unit/interfaces/api/test_openapi_schema.py` - 运行时 OpenAPI 生成器与 `DomainErrorDetail` 三态单测
- `tests/unit/interfaces/api/test_request_id.py` - `X-Request-ID` 清洗单测
- `tests/unit/interfaces/sap/test_protocol_version.py` - SAP 协议版本与窗口数学不变量单测
- `tests/unit/interfaces/cli/test_contract_commands.py` - CLI 命令与启动轻量守卫单测
- `tests/integration/test_integration_api_contract.py` - 真实服务集成与性能/并发测试
- `tests/unit/architecture/test_arch_api_contract.py` - SDD 架构、接线清单与工具链真实性验证
- `tests/acceptance/test_acceptance_api_contract.feature` - Gherkin 中文验收场景（33 条）
- `tests/acceptance/test_acceptance_api_contract.py` - 显式 `@scenario` BDD 步骤实现与收尾清单对账

**待修改既有测试文件/To Be Modified Tests (Dev Story 实施 — 37 项):**
- `tests/contracts/test_api_contract_api_gateway.py` - `ErrorResponse` 退役改写与逐操作错误响应完备性
- `tests/contracts/test_api_contract_rbac.py` - 路径模板修正、`DomainErrorResponse`、单一 `Bearer`
- `tests/contracts/test_api_contract_accessibility.py` - L382 `OAuth2` → `Bearer` 同步
- `tests/contracts/test_api_contract_audit.py` - `AuditLogResponse.required` 与 `log_id` 参数形态对齐运行时
- `tests/contracts/test_api_contract_embedding.py` - 改读嵌入规范；`validate` 接口；重组承载类
- `tests/contracts/test_api_contract_relevance_evaluation.py` - 路径键去前缀；`validate` 接口
- `tests/contracts/test_api_contract_layered_retrieval.py` - 路径键去前缀；`validate` 接口
- `tests/contracts/test_api_contract_summary.py` - 路径键去前缀；`validate` 接口
- `tests/contracts/test_api_contract_health_dashboard.py` - 未文档化路径集合清空；`:291` 补 `/system/metrics`；`Bearer`
- `tests/contracts/test_api_contract_rest_api.py` - 嵌入契约迁移、`:116` `/documents` 断言调整、对账域与 `Bearer` 口径
- `tests/contracts/test_api_contract_equilibrium.py` - 待实现标记断言与误引 schema 同步
- `tests/contracts/test_api_contract_document_version.py` - 删除 6 个死契约测试并保留 4 个版本查询测试（移 `:122-123` 必填断言）
- `tests/unit/interfaces/api/test_health_dashboard_routes.py` - `:384` `route.operation_id` 断言同步
- `tests/unit/interfaces/api/test_auth_endpoint_exceptions.py` - 增补 5 处 `/roles/{role_id}*` 非法 UUID、角色字段超长与 `is_system_reserved`/`is_active` 非布尔值返回 400 单测
- `tests/unit/infrastructure/storage/test_role_repository.py` - 增补重复权限 `["a","a"]` 保序幂等保存单测
- `tests/unit/interfaces/api/test_audit_endpoint.py` - 增补 `older_than_days > 36500` 与 `True`（`StrictInt`）返回 400 单测
- `tests/unit/interfaces/api/test_domain_dictionary_api.py` - 增补 `version` 越 `INT4` 边界与 `active` 非布尔值返回 400 单测
- `tests/unit/interfaces/api/test_archive_routes.py` - 增补 `offset > 1_000_000` 返回 400 单测
- `tests/unit/interfaces/api/test_document_upload_routes.py` - 增补含 `/` 路径分隔符文件名上传不抛 500 单测
- `tests/unit/interfaces/api/test_summary_routes.py` - 增补 3 检索路由去除 `nonlocal` 闭包后替换 `auth_service` 即时感知单测
- `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` - 500 兜底体断言改写（日志防注入测试零回归）
- `tests/unit/interfaces/api/test_exception_handlers.py` - `expected_types` 增补；清洗函数引用迁移（`12345` 兼容保持）
- `tests/unit/interfaces/sap/test_message.py` - 字段绊线 15 → 16
- `tests/unit/interfaces/sap/test_bus.py` - wire 往返含 `protocol_version`
- `tests/acceptance/test_acceptance_sap_protocol.py` - 字段数文案同步
- `tests/acceptance/test_acceptance_sap_protocol.feature` - 字段数文案同步
- `tests/acceptance/test_acceptance_agent_workflow.py` - `:807-817` 第三处 SAP 15 字段绊线同步改为 16
- `tests/acceptance/test_acceptance_agent_workflow.feature` - `:93-94`「十五个字段」同步改为「十六个字段」
- `tests/unit/architecture/test_arch_sap_protocol.py` - SAP 异常定义点参数化扩为四类
- `tests/unit/architecture/test_sqlalchemy_architecture.py` - 迁移脚本语法测试路径修正
- `tests/unit/domain/exceptions/test_sap_exceptions.py` - 463 构造（含 `context_extra` 与 `list(supported)`）/ `to_dict` / `context` 测试
- `tests/unit/domain/exceptions/test_code_ranges.py` - 新增 `test_sap_subdomain_range_and_registration` 四类子域范围测试
- `tests/conftest.py` - 领域事件注册表隔离夹具（session 级暂存/弹出 + module 级按需回填/弹出，根级覆盖全部目录）
- `tests/fixtures.py` - 注册表隔离辅助函数（`test_owned_domain_events` / `stash_test_domain_events` / `restore_test_domain_events` / `module_referenced_domain_events`，归属 = 模块文件位于 `tests/` 或键 ≠ 类自身声明的 `event_type`；回填仅限测试定义事件类）
- `tests/unit/infrastructure/messaging/test_event_outbox_adapter.py` - `test_registry_contains_all_subclasses` 收窄为生产事件子类（测试子类按隔离纪律不注册）
- `tests/integration/test_integration_outbox_termination.py` - 模块级 `register("TestEvent", DomainEvent)` 改为用例级 autouse 夹具注册（收集期注册被会话级隔离弹出，用例期不可见）
- `tests/integration/test_integration_domain_dictionary.py` - `test_snapshot_and_rollback` 快照版本断言带场景身份（共享表全局版本计数，断言「当前最大版本 + 1」并回滚至本用例快照）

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

> 编号规则：`R<轮次>-<两位序号>`（独立于用户裁定 `D-n`、架构决策 `DC-n`、偏离声明 `OD-n`、接线锚 `W-n` 与留项 `7-6-DFn`）。

#### Round 1（2026-12-14 · 四路 D1 实证 + 三路 D2 审查 · 20 表行 / 分级展开 43 项：P0×12 / P1×15 / P2×10 / P3×6[分级展开为审查报告口径，非行级严重度列] · 升版 v1.2.0）

| # | 问题 | 严重度 | 修复方案 |
|---|---|---|---|
| R1-01 | 25 类兼容性归级表响应侧型变全面反转（将响应类型放宽、非空→可空、`enum` 扩大误归 `NON_BREAKING`，反之误归 `BREAKING`） | P0 | 对标子类型型变理论（请求逆变 $\text{Req} <: \text{Req}'$、响应协变 $\text{Res}' <: \text{Res}$）与 `oasdiff` 全面重写并扩为 **30 类**（15 `BREAKING` + 13 `NON_BREAKING` + 2 `INFO`），将 `RESPONSE_SCHEMA_TIGHTENED`/`EXTENDED` 更名为 `RESPONSE_SCHEMA_INCOMPATIBLE`/`COMPATIBLE`，补齐 `integer <: number` 偏序、请求体移除/可选新增、响应媒体类型增删、4xx/5xx 移除、Schema 规范化公理与 ≥10 组对照单测（AC-4 / SDD / Task 1 / Task 7 / S-14） |
| R1-02 | `SECURITY_TIGHTENED` 将 OpenAPI `security` 列表元素 OR 逻辑与对象内 AND 逻辑搞反（「安全方案数量增加=收紧」） | P0 | 改以 OAS 3.1 §4.7.30 有效安全要求（含顶层继承与显式 `[]` 覆写）的布尔蕴含 $B \implies C$ 判定（数组 OR、对象内 AND、scopes 子集、`securitySchemes` 定义核对）（AC-4 / Task 1） |
| R1-03 | Schemathesis `from_path` 缺 `app=app`（走真网络报错），且 AC-3 的 `base_url="http://testserver"` 覆盖 `servers[0].url` `/api/v1` 致全 404 | P0 | 统一改为 `schemathesis.from_path(spec_path, app=app, validate_schema=True)`（必传 `app=app` 走进程内 `ASGITransport`，不覆写 `base_url` 复用 `/api/v1`）（AC-3 / Task 0.4 / Task 6 / Sources / S-08） |
| R1-04 | `schema.exclude(path=...)` 在 3.39.16 匹配含 `/api/v1` 的 `full_path`，用原始 YAML 路径键一个都排除不掉 | P0 | 统一改用 `schema.exclude(operation_id=...)` 与路径前缀彻底解耦，并断言剩余操作数精确相等（AC-3 / Task 0.4 / Task 6 / Sources） |
| R1-05 | 认证层直接修改 `case.headers["Authorization"]` × `negative` 模式触发三重坑（`NoneType` 崩溃 / `ignored_auth` 与无参受保护端点 200 假红 / 3.39.16 `schemathesis/specs/openapi/_hypothesis.py:109-110` 可选 query 负向 bug），且共享管理员令牌调 `POST /auth/logout` 会真实吊销自身致后续全 401 | P0 | 改为四层解耦：认证层启用 `GenerationConfig(with_security_parameters=False)` 并经 `case.call_and_validate(headers=...)` 传参；`POST /auth/logout` 签发一次性专用 JWT；认证 Negative 层仅作用于有真实输入约束端点，3.39.16 bug 端点以确定性负向用例覆盖并登记 `7-6-DF2`；认证层独立临时 PG 库防写操作 fuzz 污染共享表（AC-3 / 隔离表 / Task 6 / OD-8 / S-09） |
| R1-06 | 网关全局错误响应策略漏挂全部 70 非豁免操作注入检测 `403` 与 `GET /system/metrics` 源网络 `403`、误给豁免路由挂 411/413/429、盲删全部 `422` 误杀 14 类业务 422、`POST /auth/logout` 运行时误生成 `security` | P0 | `openapi_schema.py` 直接以领域单一真源 `build_default_route_table()` 驱动错误响应（72 操作 400、70 非豁免 403/411/413/429、67 受保护 401、`metrics` 403 且豁免不挂 411/413/429）与 `security`（强制透传 5 操作 `security: []`）；精准仅剥离引用 `HTTPValidationError` 的 422 保留业务 422（AC-1 / AC-2 / 策略表 / Task 4 / Task 5 / DC-6 / S-03） |
| R1-07 | ORM 与已合入迁移 `001`–`021` 存在 18/27 张共有表历史漂移（34 索引 / 2 表 CHECK / 3 表 UNIQUE 形态 / 5 表 7 列类型）且 `022_memory_tables.py` 漏列 `memory.py` 2 个 `index=True` 索引 | P0 | `022` 补全全部 5 个索引（补 `ix_memory_metadata_deleted_at` 与 `ix_memory_change_history_memory_id`）；严守禁改 `001`–`021` 与 D-5，将 AC-7 升级为四维分层对账（剔除 PG backing index；表/列名/可空性与新表/修表 100% 零差异；18 表历史漂移与 5 表 7 列类型以精确冻结常量双边锁死只减不增并登记 `7-6-DF1`）（AC-7 / Task 10 / DC-9 / S-25 / `deferred-work.md`） |
| R1-08 | `auth.py` 5 个 `/roles/{role_id}*` 端点裸调 `UUID(role_id)` 引发未捕获 500 必炸 Schemathesis，`DELETE /roles/{role_id}` 装饰器错标 `403` 漏 `422`/`409`，且父 `APIRouter(tags=["authentication"])` 会把 `/roles` 拼接成双 tag | P0 | 审查新增最小面收敛（已单列标注）：`auth.py` 拆 `auth_router`/`roles_router` 消除 tag 拼接（**Round 2 勘误为保留 `create_auth_router` 单工厂、移除路由器级 `tags` 改逐装饰器单元素 `tags`，见 R2-07**）、新增私有 `_parse_role_id` 兜底 5 端点 7 处转 400 `EXCEPTION_201`（保持 `role_id: str` 与 admin 403 优先序）、修正 `DELETE /roles/{role_id}` `422`/`409` 并于 `test_auth_endpoint_exceptions.py` 补单测（用户裁定注记 / AC-2 / Task 5 / 回归面 / File List） |
| R1-09 | `openapi-spec-validator 0.7.2` `validate()` 仅抛首错无法收集 ≤50 条，且 `OpenApiSpecValidatorPort.validate()` 抛 201 与 `check_spec()` 报告态自相矛盾；`iter_errors()` 遇非 dict 节点抛 `AttributeError`，`str(err)` 泄漏 36KB 文档 | P0 | `validate()` 统一收口为报告态（仅入参非 `Mapping` 抛 201、缺依赖抛 101），R3 实现改用 `asyncio.to_thread` + `OpenAPIV31SpecValidator(doc)` 两阶段容错迭代（先 `schema_validator.iter_errors()`，仅零错再走 `root_validator` 并兜底），仅格式化 `err.path` + 截断 256 字符的 `err.message`（禁 `str(err)`）（AC-1 / 方法契约 / 异常契约 / Task 2 / Sources） |
| R1-10 | Typer `0.24.2` 多命令组直接 `return 1` 在 `CliRunner().invoke()` 下恒得 `exit_code == 0` | P0 | 控制器保持返回 `int`（零 `typer` 依赖），`contract_commands.py` 出口显式 `if code != 0: raise typer.Exit(code=code)`，保证 `CliRunner` 与 `main_cli` 退出码一致（AC-8 / CLI 契约 / Task 11 / DC-12 / S-28） |
| R1-11 | `DomainErrorDetail` 模型定义（`cause: DomainErrorCause \| None = None`）丢失递归分支、多出 `null` 且产生孤立 schema；AC-1 要求独立嵌入规范 `openapi-embedding.yaml` 过 L5 与实现互斥 | P0 | `shared_models.py` 不建 `DomainErrorCause` BaseModel，`DomainErrorDetail` 保持 `context` 无默认值必填 + 递归 `cause` + `json_schema_extra` 规范化为无 `null` `oneOf`；`OpenApiSpecLinter.lint` 与 `check_spec` 新增 `enforce_domain_error: bool = True`，嵌入规范传 `False`（AC-1 / AC-2 / 数据模型 / Task 1 / Task 5 / S-01） |
| R1-12 | `HeartbeatTriggered.todo_items` 实为 `Sequence[str]` 非 `tuple[str, ...]`（分支重排对其无效），且 53 真实事件零 `list[UUID]`/`dict[str, Enum]`；AC-9 写 `ast.parse` 读 Markdown 且硬编码 `git diff 6d30034a..HEAD` 会永久炸毁后续 CI + `--collect-only` 未排除 `_openapi_reconcile.py`；BDD S-08/09 `@scenario` 叠 `@schema.parametrize()` 不可执行；`W-08` 缺 `class ` 前缀；Task 7.2 冻基线早于 7.4 改 `info.description` | P0 | `_deserialize_value` 精确分派 `Union`/`UnionType` → `list` → `tuple` → `Sequence`（排除 `str`/`bytes`/`bytearray`）→ `dict` → 标量，合成事件放测试函数体内并 `finally` 弹出 `_registry`；AC-9/S-32 改为 Markdown 正则解析 File List ↔ 冻结常量双向相等 + 磁盘非空 + AST 符号核验，`--collect-only` 排除 `_openapi_reconcile.py`；S-08/09 改为 `@when` 内编程式遍历 `schema.get_all_operations()`；`W-08` 补 `class ` 前缀；重排 Task 7.2（先写 `info.description`）→ 7.3（再冻基线锁哈希）（AC-6 / AC-9 / W-08 / Task 7 / Task 9 / Task 14 / S-08 / S-09 / S-22 / S-32 / S-33） |
| R1-13 | `test_api_contract_accessibility.py:382` 硬锁 `OAuth2` 误标「零改动」、漏列 `test_health_dashboard_routes.py:384` / `test_api_contract_audit.py` / `test_acceptance_agent_workflow.{feature,py}` 第三处 SAP 绊线，虚列 `test_equilibrium_security.py` 与 `accessibility.py`；漏列 `rest_api:116` / `health_dashboard:291` / `document_version:102,122-123` 破坏点 | P1 | 全面核实并更新回归面清单、Task 4/5/8 与 File List（待修改源码 45→44，待修改测试 21→26）（AC-5 / Task 4 / Task 5 / Task 8 / 回归面 / File List） |
| R1-14 | `sanitize_request_id` 拒非 `str` 炸红 `test_exception_handlers.py:1661-1679`（`12345`）、网关 500 清洗冲突 `test_api_gateway_middleware.py:1004-1024`（日志原串）且漏 `api_gateway.py:369`（`7-5-DF2`） | P1 | `sanitize_request_id` 对非 `None` 先 `str()` 兼容 `12345 → "12345"`；`W-09` 补 `ApiGatewayMiddleware.dispatch`；`_reject` 500 响应头体用清洗后 `safe_id`、日志保留 `_quoted(request_id)`（AC-8 / 方法契约 / W-09 / Task 6） |
| R1-15 | 5 处跨 Task 倒挂（Task 2 测三工厂而第 3 个在 Task 3 建；Task 11.4 红补早于 Task 13.1 创建；Task 4.5 与 5.3 重复改 `auth.py`；Task 7.5 提前联调 Task 11 CLI；Task 11.7 vs 14.5 打架且缺脚本单测归属） | P1 | 逐一理顺：Task 2 仅建测 2 个 R1 工厂、Task 3 补第 3 个；Task 11.4 创建 `test_arch_api_contract.py` 骨架、Task 13.1 扩展；Task 4 只改静态、Task 5 改运行时；Task 7.5 联调 R2 端口、CLI 联调归 Task 11.3；Task 11.7 摸底实测、Task 14.5 终判落档（单测归 `test_arch_api_contract.py`）（AC-8 / Task 2 / 3 / 4 / 5 / 7 / 11 / 13 / 14） |
| R1-16 | 工具链 6 处隐藏缺陷：`schemathesis.fixups.load` 不存在且 `fast_api` fixup 在 3.1 下篡改 `exclusiveMinimum`；`Makefile` `test-bdd` 含无效 `--bdd-verbose`、`validate-schemas` 用裸 `$(PYTHON)`；`.pre-commit-config.yaml` `validate-schemas` 带 `types: [python]` 且改调 `sisys contract check` 使 `validate_schemas.py` 成孤儿；`stages: [push]` 弃用；`dockerfile.l2` 与 CI `detect-changes` 事实偏差 | P1 | 彻底移除 `fixups.load` 与 `fast_api` fixup；`Makefile` 同步修 `validate-schemas` 与 `test-bdd`（去 `--bdd-verbose`）；pre-commit 升 `pre-push`、`validate-schemas` 去 `types: [python]` 并维持调用重写后的 `validate_schemas.py`（串联 R2 + 事件注册）；修正 `dockerfile.l2:37-39` 归因并在 OD-12/`deferred-work.md` 登记 `detect-changes` 未监听 `docs/api/**`（AC-8 / Task 2 / Task 6 / Task 11 / OD-12 / Sources / Debug Log） |
| R1-17 | `YamlOpenApiSpecLoader` 缺 `asyncio.to_thread` 与 `copy.deepcopy`（YAML 锚点 70 操作共享同一 `dict` 别名），且 `chmod 000` 在 CI `--user root` 容器必失效；CLI `--mock` 描述与共享 `execute_command` 冻结四键 DTO 冲突；限流放宽漏第 4 档 `USER_UPLOAD` 与 `GATEWAY_METRICS_ALLOWED_NETWORKS`；3 个 multipart `Body_*` 未纳管 | P1 | R3 加载器加 `asyncio.to_thread` + `copy.deepcopy`，无读权限单测改 `monkeypatch` `os.open` / 目录迭代；CLI `--mock` 对齐固定四键冻结 DTO 并明确 `src/interfaces/cli/_params.py` 路径；Task 6 补全 4 档 8 个限流变量 + `198.18.0.0/15`；`openapi_schema.py` 一并重命名 3 个 `Body_*`（AC-2 / AC-3 / AC-8 / 方法契约 / CLI 契约 / Task 2 / Task 5 / Task 6 / Task 11） |
| R1-18 | L1/L2/L3/L4/L6/L7/L8 纯净度规则边界加固、运行时对账器 4 处归一化盲区、SAP 兼容窗口单元素真空真与跨主版本漏洞、`SAPProtocolVersionError` 缺 `context_extra` 与 `list(supported)`、`SAPMessage` 6 vs 10 必填字段混淆、`bus.py::deserialize` 归属歧义 | P1 | 加固 L1–L8（Schema 上下文/段边界/path `required: true`/`HTTP_METHODS`/RFC 6901 + 禁外部 `$ref`/`.strip()`）；定义对账器完整归一化算法；新增 `validate_supported_versions` 强制 `1<=len<=2` 与 `M1==M2 and m2-m1==1`；补 `context_extra` 与 `list(supported)`；区分 10 核心字段与 6 无默认必填；标明模块级函数（AC-1 / AC-2 / AC-5 / SDD / Task 1 / Task 5 / Task 8） |
| R1-19 | 架构文档行尾与章节号失实（`sisys-uni-exception-design.md` 为纯 LF 非 CRLF、HTTP 映射在 §3.3 非 §3.7；`interface-design.md` §8.2 无 `/security/*`/`GET /health`/`POST /v1/embeddings`；`sisys-test-system-design.md` §10.1 漏同步）、`deferred-work.md` 现状与 `7-2-DF7` 摘要失实、白名单路径混用 `/api/v1`、S-11 重跑全量套件致 CI 跑三遍、L503 `--cov=tests/integration` 失效 | P1 | 全文同步勘正三份架构文档行尾/章节号、补 §10.1；更新 Task 0.8 与留项核对（区分 `7-2-DF5`/`7-2-DF7`）；白名单统一 YAML 键 `POST /search/layered`；S-11 改为断言同轮 S-08+S-09 累计耗时；修正 L503 覆盖率命令（AC-1 / AC-5 / 覆盖率 / Task 0.8–0.9 / Task 11.8 / 留项 / 文档同步 / S-11） |
| R1-20 | 内部一致性与文本错账：L32/L327/L818 将 `OD-9` 错写为 `OD-10`、L1205 漏 `OD-10`；AC-1 静态独有 15 操作漏计第 15 项；五表（测试分类/追溯矩阵/回归面/项目结构/File List）漏列与冲突（`test_app.py`、`_openapi_reconcile.py`、`test_api_contract_wiring.py`、`test_api_contract_service.py`、`test_openapi_spec_ports.py`、碰撞消歧落位）；`tests/unit/domain/events/` 26→28 与误引 `test_arch_health_dashboard.py`；`SEMVER_PATTERN` 禁前导零；S-07 四类说五类；L992 错别字「功作」；L1696–1697 相关文档断链；BDD marker 格式统一 | P2/P3 | 逐项全出现位修正并由自动化审计脚本核验（全文 90 个 Subtask、File List 5 节计数、OD 编号、GFM 表格列数零差异） |

#### Round 2（2026-12-14 · 三路 D1 组合交互实测 + 两路 D2 方案评审 · 14 表行：P0×7 / P1×5 / P2×2 · 升版 v1.3.0）

| # | 问题 | 严重度 | 修复方案 |
|---|---|---|---|
| R2-01 | `schemathesis` 默认 `ASGITransport.send()` 忽略 `session=` 每请求启停 `TestClient` → 每请求触发 `_lifespan()` / `await shutdown()` 毁全进程池并销毁事件循环，且硬编码 `client=["testclient", 50000]` 回退 `0.0.0.0` 致 `metrics` 恒 403、多 worker 撞桶，裸 `FastAPI` 实例还触发 `fixups.fast_api` 篡改 OAS 3.1 `exclusiveMinimum` | P0 | 新增共享辅助模块 `tests/contracts/_schemathesis_runtime.py`：`_no_lifespan_asgi(app, peer_ip)`（拦截 `lifespan`、`http` 注入 `peer_ip`、非 `FastAPI` 避开 `fast_api` fixup）+ 夹具级单 `StarletteTestClient(..., raise_server_exceptions=False)` + `PersistentASGITransport` 覆写 `schema.transport`（AC-3 / 隔离表 / Task 0.4 / Task 6 / S-08 / S-33 / File List） |
| R2-02 | 7-5「16 端口清单」漏掉 `outbox_repo` / `dead_letter_queue` / `token_usage_ledger` / `component_health_probes` / `health_dashboard_*` / `entity_extraction_rule` 及 `_scoped_context` 已缓存的 `document_repository`；且 `summary.py`/`relevance_evaluation.py`/`traceability.py` `nonlocal _auth_service` 永久闭包缓存导致跨测试脏循环与永久 401 | P0 | 升级为全量 `Resolver` 快照暂存/恢复（精确保留 10 个 `_PRESERVED_SINGLETON_PORTS`，清空并还原 `_scoped_context`）+ 严格 **7 步逆序 teardown**（`client.portal` 存活期先关新建池）；Task 5.3 移除 3 个检索路由的 `nonlocal` 闭包缓存（审查新增，补 `test_summary_routes.py` 单测）（用户裁定注记 / AC-2 / AC-3 / BDD 约束 / Task 5 / Task 6 / 回归面 / File List） |
| R2-03 | `GenerationConfig(with_security_parameters=False)` + `case.call_and_validate(headers=...)` 在每个返 2xx 受保护端点触发 `ignored_auth → _set_auth_for_case` `NoneType` 崩溃；默认 `allow_x00=True` 致 PG `\x00` 500；`format: uuid` 默认吐乱码；`schema.get_all_operations()` 返回 `Result(Ok)` 未解包即 `AttributeError` | P0 | 统一在 `_schemathesis_runtime.py` 注册 `schemathesis.openapi.format("uuid", st.uuids().map(str))`（不覆写 `date-time`）、设 `GenerationConfig(with_security_parameters=False, allow_x00=False)`、调用前必加 `if case.headers is None: case.headers = {}`、`get_all_operations()` 显式 `res.ok()` 解包（AC-3 / Task 0.4 / Task 6 / S-08 / S-09） |
| R2-04 | 认证层 Positive fuzz 暴露 5 类隐藏 HTTP 500/503 雷区（`auth.py` 角色超列宽 + `role_repository.py:188` 重复权限 `IntegrityError`、`audit.py:113` `older_than_days` `timedelta` 溢出 + `bool→int` 漏网、`domain_dictionary` `version`/`strategic_archive` `offset` 越 PG 整型、`document_upload.py` `NamedTemporaryFile` `/` 500、`crawler.py` 4 端点恒 503 与写共享 MinIO 4 端点） | P0 | 最小面根治（审查新增并补 6 项既有单测）：角色字段对齐 `VARCHAR(50)`/`VARCHAR(200)` + `role_repository.py` `dict.fromkeys()`；`older_than_days: StrictInt = Field(default=30, ge=1, le=36500)`；`version`/`offset` 加 PG 整型边界；`document_upload.py` 安全扩展名；精确冻结 **16 项** `_STATEFUL_EXCLUDED_OPERATIONS`（D-7 8 项 + 4 crawler + 4 写 MinIO，认证覆盖 **56** 操作，S-09 摘除 `@pytest.mark.minio`）（用户裁定注记 / AC-3 / Task 5 / Task 6 / DC-7 / OD-8 / S-09 / File List） |
| R2-05 | Schemathesis 3.39.16 Negative 模式存在三类分流（B1 7 个零路径纯 query 含 3 必填、B2 26 个 `string`/`uuid` 路径 `Unsatisfiable`、B3 1 可选 body `logout` + 11 零输入）且原「≥50% 产出 2xx」在空临时库数学不可达（上限 ≤47.4%） | P0 | 56 非排除操作互斥完备四桶分流（`11 原生 + 7 B1 + 26 B2 + 12 B3 == 56`）；慢操作控例 `_OPERATION_MAX_EXAMPLES = {"getSystemDashboard": 1, "login": 5}`；重设计双守卫必然 2xx 基线（14 受保护 + 3 透传 = 17/17 确定性全中）；同步补录 `Unsatisfiable` 上游缺陷进 `7-6-DF2`（AC-3 / Task 6 / DC-7 / OD-8 / S-09 / `deferred-work.md`） |
| R2-06 | `DomainErrorDetail` 在 `json_schema_extra` 硬编码 `$ref` 致 Pydantic 2.13.4 `model_json_schema()` 全线 `KeyError`；注入 `components.schemas` 遗留嵌套 `"$defs"`；裸 `model_dump()` 输出 `"cause": None` 被无 `null` `oneOf` 拒绝 | P0 | 冻结五项硬契约：`from __future__ import annotations` + `model_rebuild()` + `_patch_domain_error_detail_schema` 动态提取 `self_ref` + `openapi_schema.py` 提升 `"$defs"` 平铺 + `model_dump(exclude_none=True)` 序列化校验及三态单测（AC-2 / 数据模型 / Task 5 / File List） |
| R2-07 | Round 1（R1-08）提出将 `auth.py` 拆分为 `auth_router`/`roles_router` 破坏 `create_auth_router` 4 文件 5 处调用方（`test_integration_auth_api_endpoints.py` 与 `test_auth_endpoint_exceptions.py` 全部 `/roles*` 用例 404） | P0 | 全文 11 处统一回改为「保留 `create_auth_router` 单工厂不拆分，移除 `auth.py:230` 路由器级 `tags`，改为 4 个 `/auth/*` + 7 个 `/roles/*` 逐装饰器单元素 `tags`」（100% 等效且零爆炸半径），并将 `test_integration_auth_api_endpoints.py` 纳入回归验证清单（AC-2 / Task 4 / Task 5 / 回归面 / 项目结构 / File List / R1-08 勘误） |
| R2-08 | `tests/contracts/test_api_contract_tools.py:105` 硬锁 `ToolVersionResponse.status.enum`，但 `tools.py:63` 为裸 `str`，Story v1.2.0 误标「回归验证零改动」致 Task 4/5 必红 | P1 | Task 5.3 将 `tools.py:63` 收窄为内联 `Literal["pending", "canary", "stable", "deprecated"]`（实测 Pydantic 生成内联 enum 且 mypy 零错误），保护 `test_api_contract_tools.py` 零改动（用户裁定注记 / AC-2 / Task 4 / Task 5 / 回归面 / File List） |
| R2-09 | PG 15.4 实测 `pg_constraint.conindid` 含 `contype = 'f'` 外键记录（7 条），裸过滤会误剔除被外键引用的显式唯一索引；`models/__init__.py` 仅往 `__all__` 补 `MemoryGroupMemberModel` 漏 `import` 触发 ruff `F822`；AC-7「其余 18 张表」与 `event_outbox` 重叠 | P1 | 明确对齐 SQLAlchemy 的过滤 SQL `NOT EXISTS (SELECT 1 FROM pg_constraint con WHERE con.conrelid = i.indrelid AND con.conindid = c.oid AND con.contype IN ('p', 'u', 'x'))`；改为「导入并导出 `BrandTemplateModel` 与 `MemoryGroupMemberModel`」；消除 `event_outbox` 与 18 表措辞重叠（AC-7 / Task 10 / 留项核对 / S-25 / File List） |
| R2-10 | `.pre-commit-config.yaml` `pytest-bdd` 钩子漏 `-o addopts= --strict-markers` 触发全局 `--cov=src -n auto`（实测 9.0s + 4 万行伪覆盖率表 vs 0.6s 干净输出）；`Makefile` 新增 `test-contracts` 缺命令体/`.PHONY`/`help:` | P1 | 钩子补 `-o addopts= --strict-markers`；明确 `test-contracts` 命令体 `$(POETRY) run pytest tests/contracts/` 并同步 `Makefile:261` `.PHONY` 与 `:882-892` `help:` 及 `TestToolchainHooksReachable` 断言（AC-8 / Task 11 / S-31 / File List） |
| R2-11 | 既有契约测试隐藏耦合漏记：`test_api_contract_document_version.py` 实有 6 个死契约测试须删 + 4 个保留；`test_api_contract_api_gateway.py:247-248` 硬锁 6 键头；`health_dashboard` & `accessibility` 逐字硬锁属性位 `description` | P1 | 在 Task 4 治理纪律、YAML 锚点说明、回归面清单与 File List 补充全部精确防呆硬锁与 6 删 4 留清单（API 契约 / Task 4 / 回归面 / File List） |
| R2-12 | AC-1 L48 主语反写（「71 路径与运行时 61 路径零重合」）；`deferred-work.md:871-879` 残留 4 处 v1.1.0 旧口径（版本号、`7-6-OD-6`/`OD-8`/`OD-10`） | P1 | 修正 AC-1 为「待实现白名单 10 路径与运行时 61 路径零重合，合计 71 路径 / 83 操作」；全量同步 `deferred-work.md` 7-6 节（含版本号 `v1.3.0`、`7-6-OD-6`/`8`/`10` 与 `7-6-DF2`）（AC-1 / `deferred-work.md`） |
| R2-13 | AC-9 / Subtask 14.4 / File List 仍硬写 `git diff --name-only e7191c3a..HEAD`（文档审查已新增提交致基准漂移）；`equilibrium_security.py` `ErrorResponse` 实为 22 处（非 21）；`test_api_contract_rbac.py` 实测零 `tags` 断言 | P2 | 统一改为 `<dev-base-sha>`（Dev Story 启动前文档终稿收敛提交）；勘正 22 处；删去 `test_api_contract_rbac.py` 虚标 `tags` 同步（AC-9 / Task 5 / Task 14 / 回归面 / File List） |
| R2-14 | Round 1 台账标题仅写展开计数未标表行数（20 表行 vs 43 项易生算术歧义） | P2 | 补充双口径「20 表行 / 分级展开 43 项」（Docs Review Fixes） |

#### Round 3（2026-12-14 立项、2026-12-17 完成 · 两路 D1 运行态实证 + 规则完备性评审 · 12 表行：P0×4 / P1×6 / P2×2 · 升版 v1.4.0）

> **过程记录**：D1 视角 A（17 个基线端点实证）首次运行因账户配额上限（HTTP 429）中止，于配额重置后同轮重跑完成；期间视角 B（全量 72 操作形态普查）与规则评审不受影响。两份报告的实证结论均已逐项落档。
>
> **推送后 CI 状态核查**：Round 1（`5813be78`）/ Round 3（`56727f44`）/ Round 4（`b9727dd6`）为 `success`；Round 2（`e5e38b84`）的 combined 状态为 `failure`，但其 CI Pipeline 主流水线 7 项均为变更检测通过、其余按文档路径跳过——失败来源仅为定时回归 `cr.yaml` run 2680 于 2026-12-17 01:00Z 挂在当时 HEAD `e5e38b84` 上失败 2 例（`traceability_tree` 性能门禁 P95 712ms > 600ms、`consultant_view` 首三降序断言），因果甄别为环境抖动与交叉并行时序偶发——自上次绿色回归 `89ed8d6c` 以来零源码/测试变更，与本 Story 无关，复现证据已回写 `7-4-DF7`。

| # | 问题 | 严重度 | 修复方案 |
|---|---|---|---|
| R3-01 | 操作专属错误响应原文「保留并对齐各操作真实 `responses=`」在 61 个 `responses={}` 的操作上无存量可对齐——AC-2 状态集合对账与 `status_code_conformance` 必红；且静态存在死声明（`POST /auth/login` 423 生产不可达、`POST /search/evaluate` 422 端口契约不抛）与漏声明（`POST /search/summary` 422 真实可达） | P0 | 定稿「操作专属错误响应推导法」（调用链枚举领域异常 → `EXCEPTION_HTTP_MAP` → 剔除网关全局集与 `INFRA_500_KINDS`）与 56 个非排除操作冻结表 `S(op)`（30 个非空 / 26 个空集）及 16 个排除操作的静态声明；三方对账守卫（路由表重算 == 冻结表 == 静态）；死声明移除、漏声明补齐并登记 `7-6-DF4`（策略表 / AC-1 / Task 0.1 / Task 4 / Task 5） |
| R3-02 | L5 对「无 `content` 的 4xx/5xx」语义未闭合（静态现存 48 处、治理保留面 43 处，其中 20 处落在 11 个待实现操作）；`additionalProperties` 为 schema 对象（运行时 4 处 / 静态 7 处）在 30 类引擎与对账器中无规则 | P0 | L5 定稿为「每个 4xx/5xx 必须含 `content` → `DomainErrorResponse`，唯一四元组例外」并在 Task 4 补齐全部 43 处；定义 `additionalProperties` 三值格 `⊥ <: σ <: ⊤` 与 3×3 迁移判定表（请求/响应分列），改写 AC-4 行 (6)(10)(14)(11) 并补 Schema 规范化公理（L5 / 公理 / Task 4 / Task 1） |
| R3-03 | `DomainErrorDetail` patch 仅提取 `self_ref` 不足：Pydantic 为 `dict[str, str]` 原生生成 `additionalProperties: {type: string}` + `default: null`，与静态及 `test_api_contract_api_gateway.py:110-112` 硬锁的第二分支不符；且模型同作 `response_model` 与 `responses=` 时 FastAPI 产出 `-Input`/`-Output` 双名 schema | P0 | patch 回调补 `pop("default", None)` 与第二分支显式改写为 `required: [type, message]` + `properties`；`get_openapi(..., separate_input_output_schemas=False)` 且 `DomainErrorResponse` 禁止作 `response_model`；单测增补三态与双名后缀断言（数据模型 / AC-2 / Task 5 / W-05） |
| R3-04 | `GET /system/metrics` 的 `500 text/plain` 在 AC-1（「例外显式声明」）与策略表（「不声明虚构 JSON 500」）之间口径矛盾：静态声明而运行时不声明则 AC-2 必红，双侧都不声明则 L5 例外成死分支；`tags` 未定 | P0 | 统一为双侧显式声明 `500 text/plain`（`monitoring.py` 补 `operation_id` 与 `responses={500: ...}`，零行为变更、`test_monitoring.py` 零回归）并以四元组 `("GET", "/system/metrics", "500", "text/plain")` 精确冻结唯一例外；`tags` 取运行时事实 `["monitoring"]`（AC-1 / L5 / 策略表 / Task 4 / Task 5） |
| R3-05 | Negative 漏网实测：`is_system_reserved`/`is_active`/`active` 非 `StrictBool`（5/10000 与 3/10000 漏网，Pydantic 2 宽容强转）；静态 `IntegrityVerifyRequest.log_ids` 不可空而运行时可空（31/3000 漏网）；`PUT .../parts/{part_number}` 整型路径负向变异可达 410 而 Schemathesis 缺省允许集不含 410 假红；运行时 `extra` 非 `forbid` 的模型若被加 `additionalProperties: false` 必漏网；「实测 100 例 0 漏网」结论不具跨 schema 变更的传递性 | P1 | 4 个布尔字段收紧 `StrictBool`；静态 `log_ids` 对齐可空；原生 Negative 显式 `allowed_statuses` 含 410；`additionalProperties: false` 禁令；Task 4/5 每次改模型后以固定种子重跑 ≥1000 例变异体并断言零漏网（AC-1 / AC-3 / Task 4 / Task 5 / Task 6 / S-09） |
| R3-06 | 对账器归一化口径缺失：15 个可选 query（`anyOf: [T, null]` vs 静态非空）、3 个可选 requestBody（`anyOf: [$ref, null]` vs 非空/内联）、7 处参数 `format: uuid` 漂移、静态 8 处 `format: float`、`depth` 运行时无边界、请求体结构未对账、`204` 无 `content`、`default`/`required`/`enum` 语义未定 | P1 | 定稿「归一化真源表」：`format` 一律比对；可空 query/body 静态对齐运行时；`role_id`/`log_id` 运行时经 `json_schema_extra` 补 `format: uuid`（`test_api_contract_audit.py:170` 零修改）；删除 `format: float`；`depth` 加 `Query(default=4, ge=1, le=4)`；AC-2 新增「请求体 schema 结构签名树」与 `204` 签名维度（AC-2 / Task 0.2 / Task 4 / Task 5） |
| R3-07 | 非空 `anyOf`/`oneOf` 联合的型变规则缺失，且原行 (14)「联合分支增多 = 破坏」的字面规则被 `[number]→[number, integer]`（语言不变）证伪 | P1 | 改为按语言包含判定（请求 `∀b∃c: b<:c`、响应 `∀c∃b: c<:b`），分支按结构指纹无序配对，`oneOf ⊂ anyOf` 关键字互换语义，自引用 `$ref` 与访问栈判环协同；Task 1 单测补 U1–U11 与 `additionalProperties` 16 组对照（AC-4 / 公理 / Task 1 / S-14） |
| R3-08 | 17 个必然 2xx 基线端点成立依赖两条未明写的前置条件：`EMBEDDING_API_URL` 为空时 `embedding_service` 构造期 `ValidationError` 致 3 个端点返 400（`.env.example:155` 缺省为空）；令牌 `username` 超过 100 字符致 `createDictionarySnapshot` 落库溢出 | P1 | 夹具显式设置 `EMBEDDING_API_URL` 为非空合法地址、令牌 `username` 冻结 ≤ 100 字符；Task 0.4 探针增补前置条件实证；基线实证结论落档（13 个只读端点真机 200 + 4 个写端点源码确证）（AC-3 / Task 0 / Task 6 / S-09） |
| R3-09 | 嵌入规范诚实性：拆分带入 2 处 `nullable: true` 与 2 个缺失 `operationId`；运行时自动名 `health_health_get` 含下划线违反 `OPERATION_ID_PATTERN`；`/health` 503 实返 `{"detail": {…}}` 包装而静态直出 `EmbeddingHealthResponse` | P1 | 拆分时一并治理 L1/L4；运行时补 `operation_id` ×2 与 `responses={503: ...}`；503 按真实包装形态新增 `EmbeddingHealthErrorResponse`，`/v1/embeddings` 503 `{detail: string}` 与 422 内联原生；契约测试新增 503/422 零 mock 用例（W-07 / AC-1 / OD-10 / Task 4 / 回归面 / File List） |
| R3-10 | 静态规范噪声与残留：2 处 `x-implemented: true`（`openapi.yaml:1229,1262`）、`POST /search/layered` 残留 `security: [{OAuth2: []}, {Bearer: []}]` | P1 | linter 断言 `x-implemented` 仅允许 `false`；安全引用清理为单一 `Bearer`（AC-1 / Task 4） |
| R3-11 | 回归面勘误：`test_api_contract_audit.py:170` 的 `format == "uuid"` 断言在 v1.3.0 被误判为「须按运行时形态同步」 | P2 | 改为运行时补 `format` 注解后零修改；同步 File List 与回归面描述（回归面 / File List） |
| R3-12 | 残余风险与留项登记：`date-time` 极值（年 0001 + 正偏移）经 asyncpg `timestamptz` 编码溢出 500（固定种子下 4000 例 0 触发）；可选 query/header 上「不可达的 null 分支」属 FastAPI 建模痕迹 | P2 | 登记 `7-6-DF5`（`date-time` 极值）与 `7-6-DF3`（生成器剥离不可达 null 分支的可选改进），不在本 Story 落码（`deferred-work.md`） |

#### Round 4（2026-12-17 · 两路 D1：实施者冷启动干跑 + 全量锚点实地核验 · 11 表行：P0×1 / P1×6 / P2×3 / P3×1 · 升版 v1.5.0）

> **核验覆盖率**：约 550 项断言向仓库实地核对（`file:line` 锚点 276、符号 36、异常码映射 50、数量 130、内部交叉引用约 60）——精确 543 / 漂移 5 / 失实 3 / 需真实服务方可实证 2；评审员结论经主会话逐条复测后落账。实施者干跑总体可实施性评分由 78 提升至修订后预期 ≥ 90。

| # | 问题 | 严重度 | 修复方案 |
|---|---|---|---|
| R4-01 | Task 5.2 按 TDD 循环 A「退役删除 `ErrorResponse`」，而 36 处引用（`auth.py` 13 处、`equilibrium_security.py` 23 处）要到 5.3 才迁移——按字面执行则 `import src.interfaces.api.auth` 立即 `ImportError`，`create_app()` 不可导入 | P0 | 5.2 改为「`ErrorResponse` 暂留」；删除时点移到 5.3 引用迁移之后；补 5.3 七步内部执行顺序（`operation_id` 纯增量 → 声明类改动 → 边界加固 → `auth.py` 逐装饰器改造 → 去 `nonlocal` → 按冻结表迁移 `responses=` → 最后删 `ErrorResponse`）（数据模型 / Task 5） |
| R4-02 | 「三条异常红线 grep 零输出 / 零抑制注释」DoD 与存量事实互斥：`embedding_api_server.py:191,223` 两处手动 `raise HTTPException`（OD-10 明文保留的独立进程原生契约）、`circuit_breaker.py:50` 继承内置 `Exception`、全仓 24 处存量抑制注释（含待修改的 `test_exception_handlers.py` 2 处） | P1 | 自查口径改为「本 Story **新增行**零命中」（`git diff <dev-base-sha>..HEAD -U0 \| grep '^+'`）；存量三项登记 `7-6-DF6`（代码质量门禁 / Task 14.4） |
| R4-03 | Task 2 的 `poetry lock --no-update` 在 Poetry 2.3.2 不存在（仅 `--regenerate`），命令直接报错 | P1 | 改为 `poetry lock`（默认仅刷新锁文件不升已锁定版本，**禁用 `--regenerate`**）（Task 2 / Subtask 2.5） |
| R4-04 | `_schemathesis_runtime.py` 所依赖的 3.39.16 API 落点事实缺口：传输模块为 `schemathesis.transports`（复数）；继承 `ASGITransport` 后调用 `super().send()` 仍会每次新建 `TestClient`；`LazySchema` 无 `transport` 字段且 `exclude()` 返回新实例；`GenerationConfig` 位于 `schemathesis.generation`；`get_all_operations()` 产出 `Union[Ok, Err]` 须 `isinstance(res, Ok)` 收窄 | P1 | Task 6 约束块补「API 落点」四条（含 `PersistentASGITransport` 须继承 `RequestsTransport` 并直接委派其 `send()`、fixture 内对具体 schema 覆写 `transport` 后重赋值 `exclude()`）（Task 6） |
| R4-05 | 对账器签名树字段白名单缺失（边界类约束是否入对账域二义——Task 4/5 新增上限将无法被零漂移验证）；`sub()` 判定次序未定；L7 与 L1 扫描口径不一；推导法第 6 步「重算」不可执行且会误伤 `auth.py` 既有的 `G(op)` 声明 | P1 | 白名单定稿（边界类约束入对账域；`$ref` 就地解引用；仅忽略文档字段、响应属性 `default` 与 `x-*`）；补 `sub()` 八步判定次序；L7 排除 `example`/`examples`/`x-*` 子树；第 6 步改为三方对账等式并允许保留 `G(op)` 声明（AC-2 / 公理 / L7 / 推导法） |
| R4-06 | `_SAMPLE_FACTORIES`「7 个含必填字段事件」失实：零参不可构造的真实事件实为 14 个（dataclass 必填 10 个 + `__post_init__` 拒空参 4 个，`SagaStatusChanged` 在补注册后方可构造），`RoutingDecided` 可零参构造；合成事件未约束 `event_type` 与注解解析域 | P1 | 更正为 14 个并列名；Task 9 补「合成事件显式声明 `event_type`（注册键非类名，`finally` 按此键弹出）、注解仅引用测试模块顶层导入名」（AC-6 / Task 9 / S-21） |
| R4-07 | 锚点失实 3 项（`GatewayRouteRule` 实为 `RouteRule`；`INFRA_500_KINDS`「精确映射 500」失实——`AuditError` 未精确注册仅经 MRO 回退；`_SAMPLE_FACTORIES` 计数）与漂移 7 项（上游缺陷位于 `schemathesis/specs/openapi/_hypothesis.py:109-110`；`check_coverage_gates.py` 四档在 `:66-71`；存根 88 行；`nullable` 真实键 41 处；无 `content` 4xx 现存 48 处、治理保留面 43 处；`RateLimited.headers` 实有四处 `minimum`；`7-2-OD-17` 未入台账；AC-2「72 个操作均声明操作专属 `responses=`」与冻结表矛盾） | P1 | 逐项全出现位勘正（含 `deferred-work.md` 同步）（AC-1 / AC-2 / 策略表 / Sources / Debug Log / 回归面 / 留项核对） |
| R4-08 | 跨目录复用与运行机制未定：12.1「复用 Task 10 临时库夹具」在 `tests/integration/` 不可见（新增第三辅助模块又会破坏 AC-9 计数）；12.3 全量套件执行机制未写明（进程内 `pytest.main()` 与外层 Hypothesis profile / Resolver 快照冲突）；S-11 跨场景耗时传递与 skip 语义未定；S-09「≥1000 例重跑」会击穿耗时预算 | P2 | 12.1 改为 `from tests.contracts.test_database_contract_alembic import <工厂函数>`（禁新增辅助模块）；12.3 改为子进程计时；S-11 经模块级 `_SUITE_TIMINGS` 传递、键缺失 `pytest.skip`；≥1000 例重跑经 `SISYS_CONTRACT_NEGATIVE_EXAMPLES=1000` 显式开启（Task 12 / S-09 / S-11） |
| R4-09 | Task 0 骨架承载类名未与 W 表第 5 列绑定（命名漂移到 Task 13.3 才红）；Task 4 DoD「纯静态零回归、依赖运行时者随 5.6 转绿」口径不精确；Task 0 之后中间推送必致 CI integration / acceptance 阶段红；对账测试加载未 `deepcopy` 致 YAML 别名串扰 | P2 | Task 0 完成标志补承载符号名绑定与中间提交策略；Task 4 DoD 改为「16 文件分类 + embedding 仅行为型断言 + 加载 `deepcopy`」并补「静态先行为预期中间态」注记（Task 0 / Task 4） |
| R4-10 | 场景与调用点补充：S-14 两类 `*_CONTENT_TYPE_REMOVED` 在真实规范上无可构造样本；S-28 `--dry-run` 先于 `--window` 校验未写明；S-30 故障探针 app 形态未定；`validate_supported_versions` 无调用点；`_patch_domain_error_detail_schema` 定义位未定；存量库 `ensure_alembic_migration` 回落与 CI `CREATEDB` 权限未知 | P2 | 逐项补充（S-14 基线副本增补第二媒体类型 / S-28 / S-30 / Task 8.2 / 数据模型 / Task 10 约束） |
| R4-11 | `sprint-status.yaml` 四处注释仍写 `v1.1.0` | P3 | 同步为 v1.5.0 并注明文档审查收敛状态（台账） |

#### Round 5（2026-12-17 · 独立终审取证：不轻信文档自报 · 清偿 3 表行：P2×1 / P3×2 · 升版 v1.6.0）

> **终审取证范围**：57 行审查修复逐行双向取证（正文落位 + 后轮覆盖/回退）全部通过；61 组 `file:line` 锚点（约 130 个行号）全部精确；27 项可实测数量/符号断言精确 24 / 漂移 2 / 失实 1（均为记录级计数，经主会话装饰器级探针复测定谳后清偿）；90 个 Subtask 与追溯矩阵双向闭合、File List 五节与磁盘双向一致、GFM 零列差、三份文档版本号一致；冷启动快扫零 P0/P1。

| # | 问题 | 严重度 | 修复方案 |
|---|---|---|---|
| R5-01 | 用户裁定注记 ⑤ 称审查新增「均零行为变更」与 API 契约节「唯一行为变更为 OD-9…」措辞失实：`StrictBool`/`StrictInt`/长度与数值上限属请求校验收紧，越界或非法输入的响应由宽容强转或 200 变为 400（客户端可见） | P2 | 两处改为分述口径：「`operation_id` 与错误响应声明为零行为变更；请求校验收紧仅影响越界/非法输入，合法输入零变更」（用户裁定注记 / API 契约节） |
| R5-02 | 记录级计数勘误 3 项：无显式 `responses=` 的操作「61」实为 **63**（装饰器级探针：72 − 9，仅 9 个 `auth.py` 装饰器已有）；Debug Log「43 处无 `content`」现存实为 48（治理保留面 43）；`ErrorResponse` 引用「35 处」实为 **36**（13 + 23，含 2 处 import） | P3 | 逐处勘正（策略表 / Task 5.3 / Debug Log / R4-01 行同步） |
| R5-03 | 记录级同步 6 项：完成清单「Round 1 审查新增两项」与注记「六类」不一致；Subtask 0.8 与文档同步清单仅点名 `7-6-DF1`/`DF2`；Round 1 台账标题的分级展开口径不可由行级列复算；排除集未说明 2 个慢操作由专属用例覆盖；CI 记录止于 Round 3 且未明示 `e5e38b84` 的 combined failure 来源；72 个 `operationId` 仅点名约 60 个 | P3 | 逐项同步（完成清单 / Task 0.1 / Task 0.8 / 文档同步清单 / Round 1 标题注 / Task 6 排除策略 / CI 记录） |

> **用户追认（2026-12-17）**：六类审查新增改动——① `auth.py` 5 端点非法 UUID 500→400 与 `DELETE /roles/{role_id}` 装饰器修正、保留单工厂改逐装饰器 `tags`；② 请求校验收紧（字段长度/`StrictInt`/`StrictBool`/数值上限/安全扩展名/重复权限去重）；③ `tools.py:63` 四态 `Literal` 与 3 个检索路由去 `nonlocal`；④ 18 表 ORM↔迁移历史漂移冻结基线；⑤ `monitoring.py` 与嵌入服务补 `operation_id` 与错误响应声明；⑥ 死声明移除（`/auth/login` 423、`/search/evaluate` 422）与 `/search/summary` 补 422——连同认证层排除集由 D-7 的 8 项扩为 16 项，**经用户确认纳入本 Story 实施范围**，由「审查新增·未追认」转为「已追认」。

#### 文档审查收敛声明（五轮，2026-12-17）

> **收敛结论**：Story 7-6 自立项提交 `e7191c3a` 后经四轮修订提交（Round 1 `5813be78` v1.2.0 / Round 2 `e5e38b84` v1.3.0 / Round 3 `56727f44` v1.4.0 / Round 4 `b9727dd6` v1.5.0）与 Round 5 独立终审清偿（v1.6.0），累计 **60 行审查修复**（Round 1：20 行 / 展开 43 项，P0×12 / P1×15 / P2×10 / P3×6；Round 2：14 行，P0×7 / P1×5 / P2×2；Round 3：12 行，P0×4 / P1×6 / P2×2；Round 4：11 行，P0×1 / P1×6 / P2×3 / P3×1；Round 5：3 行，P2×1 / P3×2），**零 P0/P1 残留**。
>
> **取证摘要**：57 行修复逐行双向取证全部落位、零覆盖零回退；约 550 项锚点/断言经两轮独立核验，Round 5 抽验 61 组 `file:line` 锚点全部精确；90 个 Subtask、14 个接线锚、12 项偏离、12 项架构决策、33 条 BDD 场景与 File List 五节（18 / 46 / 5 / 26 / 32）全部双向闭合；Story、`deferred-work.md`、`sprint-status.yaml` 版本一致。
>
> **CI 状态**：四个修订提交的 CI Pipeline 主流水线均为变更检测通过、其余按文档路径跳过；`e5e38b84` 的 combined `failure` 来源为定时回归 run 2680 的 2 例环境抖动（证据回写 `7-4-DF7`），与本 Story 无关。
>
> **留项与待知悉**：`7-6-DF1`~`7-6-DF6` 与 `7-6-OD-1/5/6/8/10/11/12` 已双台账登记；「审查新增」六类收敛已于 2026-12-17 经用户确认追认（见「用户裁定」注记与 Round 5 追认记录）。文档审查收敛，Story 可进入 `dev-story`（Status 维持 `ready-for-dev`）。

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
- [x] 运行文档审查（五轮收敛完成：Round 1–4 修订提交 + Round 5 独立终审清偿，零 P0/P1 残留，v1.6.0；收敛声明见「文档审查修复」节）
- [x] Story created with `ready-for-dev` status
- [x] 运行 `dev-story` 开始实施（2026-12-17 启动，2026-12-18 Task 0–14 全部完成，Status → `review`）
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
| [SDD+TDD 融合开发模式指南](../../../docs/developer/sdd-tdd-fusion-guide.md) | 开发模式详细说明与各层测试模板 |
| [预提交 Hooks 规范](../../../docs/developer/pre-commit-hooks.md) | 代码质量保障 |
| [架构设计文档](../../../docs/architecture/architecture.md) | 六边形架构详细说明 |
| [接口设计文档](../../../docs/architecture/interface-design.md) | §14 接口版本管理与兼容性、§14.3 契约测试 |
| [测试体系设计](../../../docs/architecture/sisys-test-system-design.md) | §6.3 契约测试、§9.4 预提交钩子、§10 质量门禁 |
| [统一异常设计](../../../docs/architecture/sisys-uni-exception-design.md) | §3.3 HTTP 映射与编码分配、§3.12 异常注册检查清单 |

---

**故事版本/Story Version:** v1.6.1
**创建日期/Created:** 2026-12-14
**最后更新/Last Updated:** 2026-12-18
**更新说明/Description:**
- v1.7.0: Dev Story 实施落档（2026-12-18，Task 0–14 全部完成：90 个 Subtask 闭合；静态规范治理 71/83/126 与基线 `openapi-v0.1.0.yaml` 冻结、集中式 OpenAPI 生成器与双向零漂移门禁 40/40、Schemathesis 匿名层 70 + 认证层 54 独立测试节点（按 `operationId` 参数化，无 subtests）、30 类兼容性引擎与 15 类破坏性变异、SAP `protocol_version` 第 16 字段与 463 拒绝面、领域事件 53 全量注册与容器类型化还原、迁移 022 与 ORM↔迁移四维对账、`sisys contract` 九模块 CLI 与 SDD 工具链真实性修复（三 `pre-push` 钩子 / Makefile / `validate_schemas.py` / 接口层 ≥85% 覆盖率档位增设）、网关 500 兜底与 `X-Request-ID` 清洗唯一真源、真实服务集成（全链往返 / 认证层契约 / 50 路并发 / 套件耗时 <300s×P）连续 5 轮稳定、验收 33 场景零跳过、架构约束 1440 passed；实施修正：`compat` 选项名与守卫时序对齐故事口径、ORM 类型漂移实测 9 表 13 列、`event_outbox` 两索引由迁移 001 建出仅补 ORM 声明；Status → `review`）
- v1.6.1: 落档 2026-12-17 用户对六类「审查新增」改动的确认追认（用户裁定标题与注记、Round 5 追认记录、收敛声明、完成清单与两份台账同步）
- v1.6.0: 文档审查 Round 5 独立终审收敛（R5-01 ~ R5-03：审查新增「零行为变更」措辞勘正为请求校验收紧分述口径；装饰器级探针定谳无显式 `responses=` 操作 63 个、`ErrorResponse` 引用 36 处与无 `content` 现存 48 处三项计数勘误；记录级同步六项；落档五轮收敛声明——60 行修复、零 P0/P1 残留）
- v1.5.0: 文档审查 Round 4 实施可行性与锚点回归修订（R4-01 ~ R4-11：Task 5 `ErrorResponse` 删除时点后移与 5.3 七步内部顺序；红线/抑制注释自查改「新增行零命中」口径并登记 `7-6-DF6`；`poetry lock` 命令勘正；Schemathesis API 落点四条；对账器签名树字段白名单与 `sub()` 判定次序、L7 扫描口径、推导法三方对账等式；零参不可构造事件 14 个勘正；约 550 项锚点核对后的 10 项失实/漂移全量勘正；12.1/12.3 跨目录复用与子进程机制、S-09/S-11/S-14/S-28/S-30 场景补充；Task 0 承载符号名绑定与中间提交策略；`sprint-status.yaml` 同步）
- v1.4.0: 文档审查 Round 3 规则完备性与运行态实证修订（R3-01 ~ R3-12：操作专属错误响应推导法与 72 操作冻结表 + `INFRA_500_KINDS`；L5 四元组例外闭合与 43 处无 `content` 补齐；`additionalProperties` 三值格与非空联合语言包含判定；对账器归一化真源表（`format` 比对 / 可空 query·body 对齐 / 请求体签名树 / `204` 签名）；`DomainErrorDetail` patch 补 `default` 剥离与第二分支改写 + 双名 schema 防护；`GET /system/metrics` `500 text/plain` 双侧声明；`StrictBool` ×4 与 Negative 漏网基线重跑纪律（含 410 `allowed_statuses` 与 `additionalProperties: false` 禁令）；基线前置条件 `EMBEDDING_API_URL` / 令牌 `username`；嵌入规范诚实契约与运行时 `operation_id`；死声明移除与 `7-6-DF3`~`7-6-DF5` 登记）
- v1.3.0: 文档审查 Round 2 组合交互与回归深化修订（R2-01 ~ R2-14：新增 `_schemathesis_runtime.py` 与 `PersistentASGITransport` / `_no_lifespan_asgi(peer_ip)` / 10 项保留快照 7 步 teardown；精确 16 项排除集 + 56 操作互斥四桶 Negative + 14+3 必然 2xx 基线 + 慢操作控例；根治 4 类隐藏 500 边界与 3 检索路由 `nonlocal` 闭包；`DomainErrorDetail` 动态 `self_ref` 与 `$defs` 提升 + `exclude_none=True`；`auth.py` 保留单工厂逐装饰器 `tags`；`tools.py:63` 收窄四态 `Literal`；PG 15.4 `con.contype IN ('p','u','x')`、`models/__init__.py` 导入导出、`pytest-bdd` 补 `-o addopts= --strict-markers`、`Makefile` `test-contracts` 完整规格与 `deferred-work.md` 同步）
- v1.2.0: 文档审查 Round 1 收敛修订（R1-01 ~ R1-20：修正 30 类型变与安全布尔蕴含归级、Schemathesis 3.39.16 四层解耦与 `app=app`/临时库隔离、领域 `GatewayRouteTable` 驱动错误响应与精准 422 剥离、Alembic 022 全量 5 索引与 18 表历史漂移四维冻结基线、R3 `iter_errors()` 两阶段容错与 `to_thread`+`deepcopy`、事件 `Sequence[str]` 与函数内合成类、CLI `typer.Exit` 与工具链修复、回归面与 File List 双向对齐、同步 `deferred-work.md` 登记 `7-6-DF1`/`7-6-DF2`）
- v1.1.0: 落档 2026-12-14 用户裁定（D-1 ~ D-8 全部采纳推荐方案执行），同步更新 OD-7/OD-9、完成清单、sprint-status.yaml 与 deferred-work.md
- v0.1.0: 创建故事文件（立项摆清八项分歧 D-1 ~ D-8，状态流转 ready-for-dev）
