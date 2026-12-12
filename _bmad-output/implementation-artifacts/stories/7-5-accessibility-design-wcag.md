# Story 7.5: 无障碍设计（WCAG 2.1 AA）

**Status:** `ready-for-dev`

> **Note:** 本 Story 严格遵循 **SDD 规范驱动 + TDD 测试驱动** 融合模式。
> 每个 Task 必须独立完成完整的 TDD 红→绿→重构循环（含变异实证），禁止将测试编写与代码实现分离。
> 运行 `validate-create-story` 进行质量检查后再执行 `dev-story`。

---

## 📖 Story 描述

**As a** 无障碍用户（含视觉障碍、色觉异常、运动受限、屏幕阅读器与纯键盘操作用户）及前端/多触点集成开发者,
**I want** 系统提供符合 WCAG 2.1 AA 标准的权威无障碍规则引擎、可持久化的用户无障碍偏好、色盲友好双重编码适配器、静态 HTML 合规审计器、PDF 文档无障碍元数据及 CLI 屏幕阅读器/`NO_COLOR` 无障碍输出能力,
**So that** 用户可以跨越 REST API、CLI 命令行与 PDF 报告无障碍地使用系统，并为后续 Epic 21/22 Web 三页面驾驶舱提供单一权威真源（Single Source of Truth）的 WCAG 2.1 AA 契约、令牌与偏好持久化基础。

### 业务价值

- **合规与社会责任价值**：满足 B2B 企业客户对无障碍合规（WCAG 2.1 AA / NFR-ACC-01）的准入要求，覆盖 `FR-UI-17`、`FR-IF-06` 与 `NFR-ACC-01`（合并覆盖原 `epics_v1.0.md` 占位编号 `7.5b`，见 OD-2）。
- **单一权威真源防漂移**：立项实测发现 `ux-design-specification.md` 多组宣称达标的色值（主蓝 `#1890ff` 实测 3.24:1、警告 `#B86E00` 实测 3.99:1、RAG 徽章 2.76:1~4.43:1）按 W3C WCAG 2.1 公式均未达 4.5:1。本 Story 在领域层落地零外部依赖的确定性 WCAG 2.1 计算与合规色板引擎，从源头杜绝人工估算失实。
- **在 Epic 7 中的承上启下定位**：在全仓尚未建立 React/TypeScript Web 前端工程（规划在 Epic 21/22）的现状下，沿用 Story 7-4 先例（后端引擎 + UI 就绪 REST API + 多触点适配，不造伪前端），真实收口现有 CLI、PDF 报告与统一错误响应面上的无障碍缺口，同时补齐 `architecture.md` 规划的 `src/interfaces/adapters/accessibility_adapter.py`。

### 用户裁定（2026-12-12）

本 Story 立项前就三项核心分歧摆清实测事实与代价后，经用户逐项裁定如下（所有后续 AC、任务、追溯矩阵与偏离声明均严格以此为准）：

1. **交付范围定位（裁定 1）**：采用「后端引擎 + 偏好持久化 + 多触点适配」（沿用 Story 7-4 先例），按 R1–R4 六边形架构交付领域 WCAG 2.1 AA 规则引擎、用户无障碍偏好 PostgreSQL 持久化（含 Alembic 迁移）、REST API（偏好读写/AA 令牌目录/对比度与 HTML 静态校验）、`src/interfaces/adapters/accessibility_adapter.py`、CLI `NO_COLOR`/屏幕阅读器模式及轻量校验命令；浏览器真实 DOM 交互级验证（React Tab 键序、2px 蓝色焦点环视觉渲染、CSS `prefers-reduced-motion`、浏览器 200% 缩放、NVDA/JAWS/VoiceOver 实测、`axe-core`/WAVE 浏览器自动化扫描）经 `OD-1` 登记移交 Epic 21/22。
2. **`FR-IF-06` / 占位号 `7.5b` 处置（裁定 2）**：参照 Story 7-1 合并 `7.1b` 先例，由本 Story 合并覆盖 `FR-UI-17` + `FR-IF-06` + `NFR-ACC-01`（后端与现有触点能力本 Story 落地，浏览器 UI 级指标经 `OD-1` 锚定 Epic 21/22），消除 `epics_v1.0.md` FR Coverage Map 中悬空的 `Story 7.5b` 编号（见 `OD-2`）。
3. **三项存量缺口全部纳入 Story 7-5 收口（裁定 3）**：
   - **(3a) UX 色板数学勘误**：领域权威设计令牌输出按 W3C WCAG 2.1 公式实测 ≥4.5:1 的 AA 合规色板（及 ≥7.0:1 的高对比 AAA 色板），并在 `OD-3` 记录原 `ux-design-specification.md` 色值对比度勘误；
   - **(3b) PDF 报告无障碍元数据增强**：`src/infrastructure/reporting/reportlab_pdf_renderer.py` 增补 ReportLab 4.5.1 原生支持的 `lang="zh-CN"` 与 `displayDocTitle=True`（产出 `/Lang (zh-CN)` 与 `/ViewerPreferences /DisplayDocTitle true`），并由应用服务提供品牌配色 WCAG AA 对比度校验入口；
   - **(3c) 统一异常处理器一致性修复**：修复 `src/interfaces/api/exception_handlers.py` 中 `_handle_pydantic_error` 缺失 `X-Error-Code` 响应头以及 `_handle_unexpected_error` 缺失 `request_id` 响应体字段两处既有缺口，保障客户端与屏幕阅读器对全量错误码的一致关联播报。

---

## ✅ Acceptance Criteria 验收标准

### AC-1: WCAG 2.1 AA 对比度计算引擎与合规设计令牌目录（含 UX 色板数学勘误）

**Given** 领域层 `WcagComplianceService`（纯 Python 标准库、零第三方依赖）已实现
**When** 调用方计算任意两色（`#RRGGBB`）的 WCAG 2.1 相对亮度与对比度，或查询 `light` / `dark` / `high-contrast` 三套权威设计令牌
**Then** 对比度严格按 W3C WCAG 2.1 sRGB 线性化公式计算，判定以未舍入精确比值执行（`normal_text` AA ≥4.5:1 / AAA ≥7.0:1；`large_text` AA ≥3.0:1 / AAA ≥4.5:1；`ui_component` AA/AAA ≥3.0:1），展示字段保留 2 位小数
**And** 三套内置设计令牌的全部文本前景色/背景色对均经数学实测达标（`light` 与 `dark` 全部 ≥4.5:1，`high-contrast` 全部 ≥7.0:1），且令牌完整声明焦点环规范（`width_px=2`、`style="solid"`、合规焦点环色值）、字体缩放区间（`100%–200%`）、`prefers_reduced_motion` 策略与三页面快捷键表（`Ctrl+1`/`Ctrl+2`/`Ctrl+3`/`Esc`）

**验证标准/Validation Criteria:**
- [ ] `ColorHex` 严格校验 6 位十六进制 `#RRGGBB`（大小写归一为大写），非法输入（3 位简写、缺 `#`、非十六进制字符、空串）抛出 `EntityValidationError`（`EXCEPTION_242`）
- [ ] 精确边界判别：`#FFFFFF` vs `#000000` 为 `21.0:1`、同色为 `1.0:1`、`#1890FF` vs `#FFFFFF` 为 `3.24:1`（`passes_aa=False`）、`#B86E00` vs `#FFFFFF` 为 `3.99:1`（`passes_aa=False`）、比值 `4.496` 判定 `passes_aa=False`（防四舍五入误判）
- [ ] 三套权威色板（`light`/`dark`/`high-contrast`）的所有文本对在单元测试中逐对经 `evaluate_contrast()` 自证达标（零人工硬编码假分数）
- [ ] 令牌快照包含焦点环（`>=2px solid`）、字体缩放（`min=100, max=200, step=10`）、`reduced_motion_policy` 与快捷键目录

---

### AC-2: 色盲友好双重编码状态规范与屏幕阅读器错误适配（`AccessibilityAdapter` + 异常处理器修复）

**Given** 接口层 `src/interfaces/adapters/accessibility_adapter.py` 与修复后的 `src/interfaces/api/exception_handlers.py` 已就位
**When** 将任意系统状态（含健康度 `healthy`/`degraded`/`unhealthy`/`unavailable`/`unknown` 及语义状态 `success`/`warning`/`danger`/`info`）或 HTTP 错误响应转换为无障碍表示
**Then** 所有状态均输出颜色 + 非颜色语义符号 + 中英文可读文字标签 + ARIA 属性（`aria_role`、`aria_live`）+ 实测达标对比度，绝不单独依赖颜色传递信息
**And** 错误适配输出包含 `role="alert"`、`aria_live="assertive"`、中文屏幕阅读器播报摘要、错误码、请求追踪 ID 与字段级定位列表；且 `ExceptionHandlers` 对 `PydanticValidationError`（422）恒带 `X-Error-Code: EXCEPTION_201` 响应头、对未预期异常（500）恒在响应体包含 `request_id` 字段

**验证标准/Validation Criteria:**
- [ ] `AccessibilityAdapter.encode_status()` 覆盖全部 9 种标准状态及高对比模式切换，每种状态具备非空 `label_zh`、`label_en`、`symbol`、`foreground`、`background`、`aria_role`、`aria_live` 且实测对比度 ≥4.5:1（高对比 ≥7.0:1）
- [ ] 未知状态码按明确兜底语义（`unknown` 中性态）编码或显式校验（契约明确，无静默丢失文本标签）
- [ ] `ExceptionHandlers._handle_pydantic_error()` 返回 422 且响应头包含 `X-Error-Code: EXCEPTION_201`
- [ ] `ExceptionHandlers._handle_unexpected_error()` 返回 500 且响应 JSON 包含 `request_id`（取 `request.state.request_id` 或 `"unknown"`）且保持 `X-Error-Code: EXCEPTION_999`（同步改写 `tests/unit/interfaces/api/test_exception_handlers.py::TestHandleUnexpectedError.test_generic_exception_no_request_id` 存量反断言）
- [ ] `AccessibilityAdapter.format_error_for_screen_reader()` 保留原 `error`/`request_id` 契约并产出可读 `announcement`、`role="alert"`、`aria_live="assertive"` 与 `field_errors`

---

### AC-3: HTML / 文档片段 WCAG 2.1 AA 静态合规审计引擎（R1 端口 + R3 可替换适配器）

**Given** 领域层声明 R1 基础端口 `HtmlAccessibilityAuditorPort`，基础设施层实现基于 `beautifulsoup4`+`lxml` 的 `BeautifulSoupHtmlAccessibilityAuditor`（构造注入 `WcagComplianceService`）
**When** 提交任意 HTML 片段或完整 HTML 文档进行 WCAG 2.1 AA / AAA 静态无障碍审计
**Then** 审计器确定性检查全部 10 条静态规则并返回结构化 `HtmlAuditReport`（含 `passed`、`level`、`total_checks`、`passed_checks`、`pass_rate`、`issues`），每条违规携带 `rule_id`、`wcag_criterion`、`severity`、`element`、`message` 与 `remediation`
**And** 当文档全项合规时 `passed=True` 且 `pass_rate=100.0`、`issues=()`；存在任一 `error` 级违规时 `passed=False`

**验证标准/Validation Criteria:**
- [ ] 覆盖 10 条独立规则并具备正/负判别用例：
  1. `wcag-3.1.1-html-lang`：存在 `<html>` 时必须有非空合法 `lang` 属性
  2. `wcag-2.4.2-page-title`：存在 `<head>` 时必须有非空 `<title>`
  3. `wcag-1.1.1-img-alt`：`<img>` 缺 `alt` 或非装饰图 `alt=""` 报错（装饰图需 `alt=""` 且 `role="presentation"` 或 `aria-hidden="true"`）
  4. `wcag-1.3.1-form-label`：`<input>`（非 `hidden`/`submit`/`button`/`reset`）、`<select>`、`<textarea>` 必须有 `<label for>`、父 `<label>`、`aria-label` 或 `aria-labelledby` 关联
  5. `wcag-4.1.2-interactive-name`：`<button>`、`a[href]`、`[role="button"]`/`[role="link"]` 必须有可访问名称（可见文本、`aria-label`、`aria-labelledby` 或含有效 `alt` 的子 `<img>`）
  6. `wcag-1.3.1-heading-order`：标题 `<h1>`–`<h6>` 不得为空、不得跨级跳跃（如 `<h1>` 直跳 `<h3>`）
  7. `wcag-1.3.1-table-headers`：非展示性 `<table>` 须含 `<th>` 或 `<caption>`/`aria-label`
  8. `wcag-2.4.7-focus-outline`：检测 `<style>` 或内联样式对 `:focus` 设置 `outline: none`/`outline: 0` 且无替代焦点边框/box-shadow 的反模式
  9. `wcag-1.4.3-inline-contrast`：解析内联 `style` 同时声明十六进制 `color` 与 `background-color` 的节点，调用 `WcagComplianceService` 校验是否达目标等级（AA 4.5:1 / AAA 7.0:1）
  10. `wcag-2.4.1-skip-link`：完整文档同时含 `<nav>` 与 `<main>` 时检查是否存在指向主内容的跳过导航链接
- [ ] 拒绝空/全空白 HTML 或超过 `512_000` 字符的输入，应用层抛出 `ValidationError`（`EXCEPTION_201`）
- [ ] 端口契约隔离 `beautifulsoup4`/`lxml`，支持未来无缝替换为 `axe-core` / Playwright 浏览器适配器

---

### AC-4: 用户无障碍偏好 PostgreSQL 持久化（实体不变量 + R1 仓储端口 + Alembic 021 迁移）

**Given** PostgreSQL 已完成迁移 `021_accessibility_preferences.py`（`down_revision = "020"`），`accessibility_preferences` 表与 `AccessibilityPreferenceModel` ORM 镜像一致并导出于 `models/__init__.py`
**When** 业务侧经 `AccessibilityPreferenceRepositoryPort` 读取、原子 upsert 更新或删除某 `user_id` 的无障碍偏好
**Then** 首次未配置用户读取返回 `None`（应用层补齐 WCAG 2.1 AA 权威默认值且不触发写库）；写入经 `INSERT ... ON CONFLICT (user_id) DO UPDATE` 原子幂等落库（`created_at` 保持不变、`updated_at` 刷新），并发双写无竞态错误；删除返回是否命中并使后续读取恢复默认态
**And** 同时兼容 REST 请求级 `SessionMiddleware`（`ContextVar` 会话）与 CLI/独立调用的 `session_factory` 短事务双模式

**验证标准/Validation Criteria:**
- [ ] `AccessibilityPreference` 实体不变量：`font_scale_percent` ∉ [100, 200]、`focus_ring_width_px` ∉ [2, 6]、非法 `color_vision_mode`、或 naive `datetime` 均抛 `EntityValidationError`（`EXCEPTION_242`）
- [ ] `accessibility_preferences` 表含主键 `user_id`（UUID，**不建 `users.id` 外键**，与 `audit_log`/`token_usage_log`/`brand_templates` 一致，不跨聚合耦合认证用户表且支持无状态 JWT 主体与随机 UUID 隔离测试）及三条具名 CHECK 约束（`ck_accessibility_pref_font_scale`、`ck_accessibility_pref_focus_ring`、`ck_accessibility_pref_color_mode`），`upgrade()` 与 `downgrade()` 对称通过真实 PG 临时库往返验证
- [ ] 数据库底层异常由仓储统一包装为 `StorageError`（`EXCEPTION_103`），不向应用层泄漏 SQLAlchemy 原始异常
- [ ] 集成测试使用真实 PostgreSQL + 事务回滚隔离，禁止手动 `DELETE`/`TRUNCATE` 污染共享表

---

### AC-5: 无障碍 REST API 接口、认证隔离与 OpenAPI 3.1 契约

**Given** FastAPI 应用通过 `create_app()` 完成装配并挂载 `create_accessibility_router()`
**When** 已认证用户调用 `/api/v1/accessibility/*` 的 6 个端点，或未认证用户访问任意受保护端点
**Then** 已认证用户可读写并重置**本人**的无障碍偏好（按 `current_user.user_id` 隔离，不接受外部伪造他人 `user_id`）、查询合规设计令牌（支持 `?theme=light|dark|high-contrast`）、批量校验色彩对比度及执行 HTML 静态无障碍审计；未认证请求统一返回 401（`EXCEPTION_205` + `WWW-Authenticate: Bearer`）
**And** 6 个端点全部登记至 `docs/api/openapi.yaml`（严格 OpenAPI 3.1，无 `nullable: true`，401/403 内联 response 引用 `DomainErrorResponse`）与 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS` 认证矩阵，与 `create_app().openapi()` 结构与 `description` 双向对账一致

**验证标准/Validation Criteria:**
- [ ] 6 个端点完整实现并通过契约校验：
  - `GET /api/v1/accessibility/preferences` → 200（`AccessibilityPreferenceResponse`）
  - `PUT /api/v1/accessibility/preferences` → 200（支持局部字段更新，非法字段返回 400 `EXCEPTION_201`/`EXCEPTION_242`）
  - `DELETE /api/v1/accessibility/preferences` → 200（重置并返回默认偏好，幂等）
  - `GET /api/v1/accessibility/tokens` → 200（支持 `?theme=light|dark|high-contrast`，非法 `theme` 返回 400 `EXCEPTION_201`）
  - `POST /api/v1/accessibility/validate/contrast` → 200（支持单对/批量色值对与白标五色方案校验，空列表或非法 hex 返回 400）
  - `POST /api/v1/accessibility/validate/html` → 200（支持 `level=AA|AAA`，空/超长 HTML 返回 400）
- [ ] 用户 A 更新的偏好仅对用户 A 可见，用户 B 读取仍返回 B 自己的偏好/默认值（租户/用户隔离验证）
- [ ] 全部 6 个端点走网关既有 `default` 规则（不改动 `gateway_route_policy.py` 11+1 具名规则表），安全头与限流行为保持完整
- [ ] 异常路径覆盖 401、400（领域校验与框架校验）、403（经网关注入特征或无权场景）并验证 `error.code` + `error.message` + `request_id` + `X-Error-Code`

---

### AC-6: CLI 多触点无障碍适配（`NO_COLOR`、`--format accessible` 与轻量 `sisys accessibility` 命令组）

**Given** 统一 CLI 入口 `sisys`（`create_cli_app`）已装配并扩展无障碍输出能力
**When** 用户设置环境变量 `NO_COLOR=1` 运行任意 `sisys` 命令或 `--help`，或通过 `--format accessible` 输出命令结果，或调用 `sisys accessibility tokens` / `check-contrast` / `audit-html`
**Then** `NO_COLOR` 生效时 `--help` 与全部命令输出零 ANSI 颜色转义码；`--format accessible` 输出面向屏幕阅读器的线性纯文本（无竖线/装饰框噪声、空值转明确中文「无」、嵌套层级与列表条目带语义序号前缀）；`sisys accessibility` 三条子命令支持 `--dry-run`（resolver 零调用）、`--mock` 与 `--format json|table|pretty|accessible`
**And** CLI 启动路径保持轻量：`accessibility_commands.py` / `accessibility_controller.py` / `accessible_formatter.py` 模块级零导入 `fastapi`、`pydantic` 或重型应用层模块，子进程 `sys.modules` 守护通过且 `sisys` 框架启动 P95 < 500ms 零回归

**验证标准/Validation Criteria:**
- [ ] `OutputFormat` 枚举扩展 `ACCESSIBLE = "accessible"`，`get_formatter("accessible")` 返回 `accessible_formatter.render`，原有 `json`/`table`/`pretty` 行为 100% 不变
- [ ] `NO_COLOR=1`（遵循 https://no-color.org/，仅当值非空字符串时生效）且 `FORCE_COLOR=1` 并存时，`create_cli_app()` 自动关闭 rich 彩色帮助渲染，输出不含 `\x1b[` 转义序列
- [ ] `sisys accessibility tokens --theme high-contrast --format accessible`、`sisys accessibility check-contrast --fg #0958D9 --bg #FFFFFF --format json`、`sisys accessibility audit-html --file <path> --level AA --format table` 全部可执行且支持 `--dry-run` / `--mock`
- [ ] 对比度校验/HTML 审计命令输出明确的双重编码结论文本（如 `[通过] PASS` / `[未通过] FAIL`），不依赖颜色表达结果
- [ ] 子进程导入守卫验证 `create_cli_app(lambda _: None)` 后 `fastapi` 及 `src.interfaces.api.accessibility`、`src.application.services.accessibility_service` 均不在 `sys.modules` 中；新增 CLI 单测严禁调用 `main_cli.main()`（规避 `7-4-DF1` `.env` 污染）

---

### AC-7: ReportLab PDF 报告无障碍元数据增强与白标配色合规校验

**Given** `src/infrastructure/reporting/reportlab_pdf_renderer.py` 与 `AccessibilityService.audit_brand_colors()` 已实现
**When** 使用默认样式或任一白标预设（`corporate-blue` / `graphite` / `burgundy`）渲染 PDF 报告，或对白标五色方案执行 WCAG AA 对比度校验
**Then** 生成的 PDF 文档字节流在 `/Catalog` 包含 `/Lang (zh-CN)` 且在 `/ViewerPreferences` 包含 `/DisplayDocTitle true`（满足 PDF/UA 与 WCAG 3.1.1 / 2.4.2 基础文档元数据要求），同时保留既有三级书签、目录内链与 `[降级]`/`[数据缺失]` 纯文字标记
**And** `audit_brand_colors()` 对全部三套内置白标预设的文本对（标题/白底、表头文字/表头底、Callout 文字/Callout 底）校验均判定 AA 通过（实测 ≥6.74:1），对不达标自定义色板精准定位违规色键

**验证标准/Validation Criteria:**
- [ ] 默认态与品牌态渲染生成的 PDF bytes 均包含 `b"/Lang (zh-CN)"` 与 `b"/DisplayDocTitle true"`
- [ ] 既有 Story 6-5b 与 Story 6-11 的全部 PDF 渲染与白标测试 100% 通过无回归
- [ ] `audit_brand_colors()` 校验 `title_color` on `#FFFFFF`、`#000000` on `header_bg_color`、`callout_text_color` on `callout_bg_color` 三组文本对（AA ≥4.5:1）及 `grid_color` on `#FFFFFF` 装饰边框信息提示（明确区分文本硬要求与装饰网格线信息级提示）

---

### AC-8: 性能、并发与六边形架构/契约/零事件守卫

**Given** Story 7-5 全部组件与架构/契约/集成测试已落地
**When** 运行性能与并发集成测试、端口契约测试、API 契约测试、六边形架构守卫与全套质量门禁
**Then** 对比度校验、典型 HTML（≤50KB）静态审计与 `GET /api/v1/accessibility/tokens` 的端到端响应延迟 **P95 < 100ms**（乘并行因子 `SISYS_TEST_PARALLELISM`），**50 路并发请求 100% 返回 200** 且无连接泄漏；全部新增模块通过分层架构、循环依赖、零事件依赖与链路接线双向对账校验
**And** 全仓质量门禁全绿（`ruff check --no-cache`、`ruff format --check`、`mypy --no-incremental src/ tests/`、`lint-imports`、分层覆盖率门禁与三条异常红线 grep 零输出）

**验证标准/Validation Criteria:**
- [ ] 性能测试使用 `SISYS_TEST_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))` 缩放阈值，P95 < `100ms * factor`；50 路并发 `asyncio.gather` 成功率 100%
- [ ] 端口契约测试覆盖全部 3 个新增端口（8 维元数据 + 工厂模块落位 + 源码接线锚 + 运行态依赖内省 + CLI `--dry-run` 消费对）
- [ ] 架构测试含验证器正负内存样本自检、新增模块顶层 import 判环、零 `EventPublisher` 依赖守卫、`_FROZEN_EVENT_COUNT == 56` 守卫、以及 Story Task 0 链路接线断言清单逐行双向对账
- [ ] 三条异常红线自查零输出（无 `raise ValueError`、无手动 `raise HTTPException`、无继承内置 `Exception`），全仓零 `# noqa` / `# type: ignore` / `# pylint: disable`

---

### AC-9: 开发结束交付物与完成清单最终确认（收尾验收）

**Given** Story 7-5 全部实现任务与测试任务已完成
**When** 运行 `tests/acceptance/test_acceptance_accessibility.py` 收尾验收场景
**Then** `src/` 源码完成清单与 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance`、`tests/unit/architecture` 测试完成清单逐项核验存在且非空，与 Story `File List` 双向对账一致
**And** `.feature` 全部场景与 `.py` 中 `@scenario` 绑定集合完全相等（`test_feature_scenarios_all_bound` 通过）

**验证标准/Validation Criteria:**
- [ ] 源码完成清单常量与 Story `File List` 源码集合双向相等
- [ ] 测试完成清单常量与 Story `File List` 测试集合双向相等，且子进程 `--collect-only -o addopts=--strict-markers -p no:cacheprovider` 验证每个新增测试文件收集用例数 > 0
- [ ] 全量验收场景（含异常路径与收尾场景）100% 绑定并通过

---

## 🏗️ SDD+TDD 融合开发

> ⚠️ **关键约束：** 每个 Task 必须独立完成完整的 TDD 循环（🔴红→🟢绿→🟡变异→🔄重构），禁止将测试编写与代码实现分离到不同 Task。

### SDD 规范定义（Task 0 — 必选前置）

> **执行顺序：** Task 0 必须在所有实现 Task 之前完成。SDD 规范是后续 TDD 测试的输入来源。

#### 领域事件 Schema (Domain Events)
- [ ] **本 Story 零新增领域事件**（与 Story 6-7/6-8/6-9/6-10/7-3/7-4 查询/适配面同款范式）：无障碍偏好读写、WCAG 对比度计算、令牌查询与静态 HTML 审计均无跨聚合异步事件订阅方，不虚造无消费者事件
- [ ] 保持 `configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 既有 56 条映射零改动（`_FROZEN_EVENT_COUNT = 56`）
- [ ] 架构验证测试 `test_arch_accessibility.py` 强制校验新增模块零 `EventPublisher` / `DomainEvent` 依赖

#### 数据模型 (Data Models)
- [ ] **值对象** `src/domain/value_objects/accessibility.py`（纯 stdlib，零第三方依赖）：
  - `WcagLevel(str, Enum)`: `AA = "AA"`, `AAA = "AAA"`
  - `ColorVisionMode(str, Enum)`: `STANDARD = "standard"`, `PROTANOPIA = "protanopia"`, `DEUTERANOPIA = "deuteranopia"`, `TRITANOPIA = "tritanopia"`, `HIGH_CONTRAST = "high_contrast"`
  - `ContrastTarget(str, Enum)`: `NORMAL_TEXT = "normal_text"`, `LARGE_TEXT = "large_text"`, `UI_COMPONENT = "ui_component"`
  - `StatusTone(str, Enum)`: `SUCCESS = "success"`, `WARNING = "warning"`, `DANGER = "danger"`, `INFO = "info"`, `NEUTRAL = "neutral"`
  - `AuditSeverity(str, Enum)`: `ERROR = "error"`, `WARNING = "warning"`
  - `ColorHex`: `@dataclass(frozen=True)`，`value: str`（正则 `^#[0-9A-Fa-f]{6}$`，归一为大写；`rgb_tuple() -> tuple[int, int, int]`）
  - `ContrastEvaluation`: `@dataclass(frozen=True)`，`foreground: str`, `background: str`, `ratio: float`（2 位小数展示值）, `exact_ratio: float`（未舍入精确比值）, `target: ContrastTarget`, `passes_aa: bool`, `passes_aaa: bool`, `required_aa_ratio: float`, `required_aaa_ratio: float`
  - `DualEncodedStatus`: `@dataclass(frozen=True)`，`status_code: str`, `tone: StatusTone`, `label_zh: str`, `label_en: str`, `symbol: str`, `aria_role: str`, `aria_live: str`, `foreground: str`, `background: str`, `contrast_ratio: float`
  - `KeyboardShortcutSpec`: `@dataclass(frozen=True)`，`keys: str`, `action_id: str`, `description_zh: str`, `description_en: str`, `scope: str`
  - `AccessibilityTokenPalette`: `@dataclass(frozen=True)`，`theme: str`（`light`/`dark`/`high-contrast`）, `wcag_level: WcagLevel`, `colors: dict[str, str]`（或不可变映射/元组对）, `focus_ring_color: str`, `focus_ring_width_px: int`（≥2）, `focus_ring_style: str`（`"solid"`）, `font_scale_min_percent: int`（100）, `font_scale_max_percent: int`（200）, `reduced_motion_supported: bool`（True）, `shortcuts: tuple[KeyboardShortcutSpec, ...]`
  - `HtmlAuditIssue`: `@dataclass(frozen=True)`，`rule_id: str`, `wcag_criterion: str`, `severity: AuditSeverity`, `element: str`, `message: str`, `remediation: str`
  - `HtmlAuditReport`: `@dataclass(frozen=True)`，`level: WcagLevel`, `passed: bool`, `total_checks: int`, `passed_checks: int`, `pass_rate: float`, `checked_rules: tuple[str, ...]`, `issues: tuple[HtmlAuditIssue, ...]`
- [ ] **领域实体** `src/domain/entities/accessibility_preference.py`（纯 stdlib）：
  - `AccessibilityPreference`: `@dataclass(frozen=True)`（或带不变量 `__post_init__` 与 `with_updates(...)`）
  - 字段与不变量：
    | 字段 | 类型 | 默认值 | 不变量守卫（违约抛 `EntityValidationError`） |
    |------|------|--------|----------------------------------------------|
    | `user_id` | `UUID` | 必填 | 必须为 `uuid.UUID` 实例 |
    | `color_vision_mode` | `ColorVisionMode` | `STANDARD` | 枚举闭集（5 值） |
    | `high_contrast` | `bool` | `False` | 严格 `bool`（拒绝 `int` 冒充） |
    | `reduced_motion` | `bool` | `False` | 严格 `bool` |
    | `font_scale_percent` | `int` | `100` | `type(v) is int and 100 <= v <= 200` |
    | `screen_reader_optimized` | `bool` | `False` | 严格 `bool` |
    | `keyboard_shortcuts_enabled` | `bool` | `True` | 严格 `bool` |
    | `focus_ring_width_px` | `int` | `2` | `type(v) is int and 2 <= v <= 6` |
    | `cli_no_color` | `bool` | `False` | 严格 `bool` |
    | `created_at` | `datetime` | UTC now | 必须为 timezone-aware `datetime`（`tzinfo is not None`） |
    | `updated_at` | `datetime` | UTC now | 必须为 timezone-aware `datetime`（`tzinfo is not None`） |
- [ ] **应用层 DTO** `src/application/ports/accessibility.py`：
  - `AccessibilityTokensSnapshot`（`@dataclass(frozen=True)`：含 `palette`、`statuses`、`wcag_standard="WCAG 2.1 AA"`）
  - `BrandColorCheckItem` & `BrandColorAuditResult`（`@dataclass(frozen=True)`：含 `passed_aa`、各文本色对评估列表、`grid_advisory` 装饰线提示）
- [ ] **PostgreSQL ORM 模型与迁移**：
  - `src/infrastructure/storage/postgresql/models/accessibility_preference.py`：`AccessibilityPreferenceModel(Base)`，`__tablename__ = "accessibility_preferences"`，主键 `user_id`（`SA_UUID`，**无 `users.id` 外键**），三条具名 CHECK 约束（`ck_accessibility_pref_font_scale`、`ck_accessibility_pref_focus_ring`、`ck_accessibility_pref_color_mode`），同步导出于 `src/infrastructure/storage/postgresql/models/__init__.py`
  - `deploy/postgresql/alembic/versions/021_accessibility_preferences.py`：`revision = "021"`、`down_revision = "020"`，严格镜像表结构与 CHECK 约束，含对称 `downgrade()`

#### 统一端口定义注册与管理 (Port Contract)
- [ ] 端口契约定义位于 `src/domain/ports`（R1 基础端口）与 `src/application/ports`（R2 具体应用端口）
- [ ] 端口注册中心位于 `src/domain/ports/registry.py`，所有新增端口登记为 `PortSpec`（全部加 `@runtime_checkable`）
- [ ] 端口实现仅在 `src/composition_root.py` 统一注册，工厂函数统一落位在 `src/infrastructure/config/accessibility.py`（组合根零私有工厂函数纪律），禁止业务代码直接实例化具体实现
- [ ] 端口解析器位于 `src/domain/ports/resolver.py`，API 与 CLI 仅通过抽象端口名解析
- [ ] 端口契约门禁位于 `src/domain/ports/contract_gate.py`，端口变更必须通过兼容性检查
- [ ] 端口契约测试通过（`tests/contracts/test_port_contract_accessibility.py`）
- [ ] 接口命名符合单一职责，禁止同义接口重复定义；禁止在服务文件中本地定义 Protocol / Port 抽象

**本 Story 端口清单（Single Source of Truth）：**

| 端口名 (`name`) | 架构角色 | 契约接口 (`interface`) | 版本 / 兼容策略 | 生命周期 (`lifetime`) | 责任归属 (`owner`) | 实现 / 工厂 (`impl`) | 模块 (`module`) | Tags |
|---|---|---|---|---|---|---|---|---|
| `accessibility_preference_repository` | **R1 领域基础端口** | `src.domain.ports.accessibility_preference_repository.AccessibilityPreferenceRepositoryPort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-accessibility` | `src.infrastructure.config.accessibility.build_accessibility_preference_repository` → `PostgreSQLAccessibilityPreferenceRepository` | `src.infrastructure.storage.postgresql.repository.accessibility_preference_repository` | `("accessibility", "storage", "postgresql")` |
| `html_accessibility_auditor` | **R1 领域基础端口** | `src.domain.ports.html_accessibility_auditor.HtmlAccessibilityAuditorPort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-accessibility` | `src.infrastructure.config.accessibility.build_html_accessibility_auditor` → `BeautifulSoupHtmlAccessibilityAuditor` | `src.infrastructure.accessibility.bs4_html_auditor` | `("accessibility", "wcag", "html-audit")` |
| `accessibility_service` | **R2 具体应用端口**（组合注入上述两项 R1 端口 + `WcagComplianceService`） | `src.application.ports.accessibility.AccessibilityServicePort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-accessibility` | `src.infrastructure.config.accessibility.build_accessibility_service` → `AccessibilityService` | `src.application.services.accessibility_service` | `("accessibility", "wcag", "application")` |

> **端口设计注记**：
> 1. **R1/R2/R3/R4 严格分层**：`accessibility_preference_repository` 与 `html_accessibility_auditor` 为 R1 领域基础端口（零外部依赖，屏蔽 PG 与 BeautifulSoup 技术细节，支持未来替换为其他仓储或 `axe-core`/Playwright 审计实现）；`accessibility_service` 为 R2 具体应用端口，通过构造注入组合两个 R1 端口；`src/infrastructure/` 提供 R3 实现与工厂；`src/interfaces/adapters/accessibility_adapter.py`、`src/interfaces/api/accessibility.py`、`src/interfaces/cli/` 承担 R4 适配。
> 2. **既有端口零破坏**：`pdf_report_renderer`（`PdfReportRendererPort`）签名不变，仅在 `ReportLabPdfRenderer` 实现内部启用 `lang="zh-CN"` 与 `displayDocTitle=True`，不触发既有端口版本升级或契约变更。

#### 端口契约清单执行约束（强制）
- [ ] 本模板中的端口清单是唯一事实源（Single Source of Truth）
- [ ] 禁止新增未登记端口，禁止语义重复端口，禁止未同步更新 registry / resolver / contract test
- [ ] 每个端口必须同时具备 contract、registry、resolver、contract test、owner、version
- [ ] 未通过 Contract Gate 的端口变更不得进入实现 Task

#### 领域异常契约 (Domain Exception Contract)

> **原则**：异常是领域契约的一部分。本 Story 遵循 Story 7-4 确立的「**零新码优先、精准复用既有标准异常**」策略：全部错误场景均语义无损地复用 `src/domain/exceptions/` 既有异常类，**不新增异常码**（若未来演进确需独立无障碍领域异常，预留独立子域码段为 `"accessibility": (510, 519)`，位于 `gateway: (500, 509)` 之后，不侵占任何既有预留段）。
> **禁止 `raise ValueError` / 手动 `raise HTTPException` / 继承内置 `Exception`**：提交前三条 grep 自查必须零输出。详见 [`sisys-uni-exception-design.md`](../../../docs/architecture/sisys-uni-exception-design.md)。

**本 Story 复用领域异常全景契约表：**

| 异常类 | Error Code | 父类 | HTTP 状态码 | 触发场景 | `context` 必填字段 |
|---|---|---|---|---|---|
| `EntityValidationError` | `EXCEPTION_242` | `BusinessException` | `400` | `ColorHex` 非法 6 位 hex；`font_scale_percent` ∉ [100, 200]；`focus_ring_width_px` ∉ [2, 6]；非法枚举值；naive `datetime` | `{"entity": "...", "field": "...", "value": "..."}` |
| `ValidationError` | `EXCEPTION_201` | `BusinessException` | `400` | 非法 `theme`（非 `light`/`dark`/`high-contrast`）；空/空白/超长 HTML（>512,000 字符）；对比度校验空列表或超批上限（>100 对）；CLI 文件不存在/非 UTF-8；未知 CLI 输出格式 | `{"field": "...", "reason": "..."}` |
| `AuthenticationError` | `EXCEPTION_205` | `BusinessException` | `401` | 缺失/无效/过期 Bearer Token 访问 `/api/v1/accessibility/*`（认证守卫与网关统一抛出，附 `WWW-Authenticate: Bearer`） | 由 `auth_context`/`api_gateway` 统一填充 |
| `PermissionDeniedError` | `EXCEPTION_204` | `BusinessException` | `403` | 越权操作或网关拒绝场景（如注入特征返回 403 `EXCEPTION_503`） | 由守卫/网关统一填充 |
| `NotFoundError` | `EXCEPTION_202` | `BusinessException` | `404` | CLI 审计文件路径不存在等资源不可达场景（如由服务层显式按资源不存在语境抛出时） | `{"resource": "...", "identifier": "..."}` |
| `StorageError` | `EXCEPTION_103` | `SystemException` | `500` | `PostgreSQLAccessibilityPreferenceRepository` 底层数据库读写/连接故障包装（不泄漏 SQL/堆栈细节） | `{"operation": "get\|upsert\|delete", "table": "accessibility_preferences"}` |

- [ ] 归属模块与基类 — 确认全部异常场景精准复用上表 6 类标准领域异常，无任何 `raise ValueError` / 手动 `raise HTTPException` / 继承内置 `Exception`
- [ ] 唯一编码分配 — 零新码策略，无需改动 `_code_ranges.py`；运行既有异常测试确保无回归
- [ ] 消息安全性审查 — 所有错误消息面向调用方与屏幕阅读器清晰可读，不泄露 SQL、连接串或内部堆栈
- [ ] 存量异常处理器修复（用户裁定 3c） — `src/interfaces/api/exception_handlers.py`：
  - `_handle_pydantic_error`（422）补充 `headers={"X-Error-Code": "EXCEPTION_201"}`
  - `_handle_unexpected_error`（500）补充 `"request_id": getattr(request.state, "request_id", None) or "unknown"` 到响应 JSON
- [ ] 测试覆盖 — 全部通过：
  - `poetry run pytest tests/unit/domain/exceptions/ -v`
  - `poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`
- [ ] BDD 验收场景 — 异常路径分两类覆盖：真实 `create_app()` 业务端点覆盖 401（未认证）、400（参数/不变量违约）、403（网关注入特征拦截）；422（`PydanticValidationError` 含 `X-Error-Code: EXCEPTION_201`）与 500（未预期异常含 `request_id`）通过独立最小真实 `FastAPI` + `ExceptionContextMiddleware` + `register_exception_handlers(app)` 探针路由（零 mock）及 `test_exception_handlers.py`（W-07）双重承载

#### API 契约 (API Contract)
- [ ] OpenAPI 3.1 契约定义更新于 `docs/api/openapi.yaml`（tag `accessibility`，安全方案统一声明 `security: [{OAuth2: []}]`，**严格禁 `nullable: true`**，401/403/400 错误响应均为**内联 response 对象**，仅 `content.application/json.schema` 引用 `#/components/schemas/DomainErrorResponse`，严禁在操作级使用 `$ref: '#/components/responses/...'`）
- [ ] API 契约测试通过（`tests/contracts/test_api_contract_accessibility.py`，含 `openapi.yaml` ↔ `create_app().openapi()` 递归结构 + `description` 双向对账，以及对账器正负内存样本自检）
- [ ] API 版本管理正确（`/api/v1/accessibility/*`，不触碰 7-4 契约测试硬锁的 `/api/v1/system` 三端点集合）
- [ ] 同步更新 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS`（新增 6 条受保护操作）；全部 6 端点走既有网关 `default` 规则（不改 `gateway_route_policy.py` 11+1 具名规则表）

**REST API 端点清单（6 端点）：**

| 方法 | 路径 | `operationId` | 认证/权限 | 请求体 / 查询参数 | 成功响应 | 错误响应 |
|---|---|---|---|---|---|---|
| `GET` | `/api/v1/accessibility/preferences` | `getAccessibilityPreferences` | Bearer 认证（任意用户，隔离本人） | 无 | `200` `AccessibilityPreferenceResponse`（未落库时 `is_default=true`） | `401` |
| `PUT` | `/api/v1/accessibility/preferences` | `updateAccessibilityPreferences` | Bearer 认证（隔离本人） | `UpdateAccessibilityPreferenceRequest`（基于 `model_fields_set` 区分未传与显式传值；空对象 `{}` 或对非空字段显式传 `null` 均返回 400 `EXCEPTION_201`） | `200` `AccessibilityPreferenceResponse`（`is_default=false`） | `400`, `401` |
| `DELETE` | `/api/v1/accessibility/preferences` | `resetAccessibilityPreferences` | Bearer 认证（隔离本人） | 无 | `200` `AccessibilityPreferenceResponse`（恢复默认态，`is_default=true`） | `401` |
| `GET` | `/api/v1/accessibility/tokens` | `getAccessibilityTokens` | Bearer 认证 | `?theme=light\|dark\|high-contrast`（默认 `light`） | `200` `AccessibilityTokensResponse`（色板/焦点环/缩放/动效/快捷键/双重编码状态目录） | `400`, `401` |
| `POST` | `/api/v1/accessibility/validate/contrast` | `validateAccessibilityContrast` | Bearer 认证 | `ContrastValidationRequest`（`pairs`: 1~100 组 `{label?, foreground, background, target}`） | `200` `ContrastValidationResponse`（`all_passed_aa`、`all_passed_aaa`、`results`） | `400`, `401` |
| `POST` | `/api/v1/accessibility/validate/html` | `validateAccessibilityHtml` | Bearer 认证 | `HtmlAccessibilityAuditRequest`（`html`: 1~512000 字符，`level`: `AA\|AAA` 默认 `AA`） | `200` `HtmlAccessibilityAuditResponse`（`passed`、`level`、`pass_rate`、`checked_rules`、`issues`） | `400`, `401` |

#### 六边形架构约束（必须遵守）
> **执行顺序：** 所有实现 Task 仅可依赖下述层间方向。领域层不得引入任何第三方依赖。

**四层架构定义**
| 层次 | 目录 | 职责 |
|------|------|------|
| domain | `src/domain/` | 核心业务逻辑，零外部依赖（仅 Python 标准库） |
| application | `src/application/` | 用例编排、应用服务、应用层端口 |
| interfaces | `src/interfaces/` | 外部适配器（`adapters/`、`api/`、`cli/`、`sap/`），零 `infrastructure`/`composition_root`/`entrypoints` 依赖 |
| infrastructure | `src/infrastructure/` | 技术实现（PG 仓储、BeautifulSoup 审计器、ReportLab PDF、配置工厂） |

**领域层零依赖原则**
- 领域层（`src/domain/`）仅使用 Python 标准库
- 禁止导入：包括且不限于 langgraph, prefect, fastapi, pydantic, sqlalchemy, typer, redis, qdrant, minio, neo4j, aio_pika, litellm, instructor, requests, httpx, docker, psycopg2, bs4, lxml, reportlab

**依赖方向矩阵**
| 起点 \ 终点 | domain | application | interfaces | infrastructure |
|---|---|---|---|---|
| **domain** | — | ✗ 禁止 | ✗ 禁止 | ✗ 禁止 |
| **application** | ✓ 允许 | — | ✗ 禁止 | ✗ 禁止 |
| **interfaces** | ✓ 允许 | ✓ 允许 | — | ✗ 禁止 |
| **infrastructure** | ✓ 允许 | ✓ 允许 | ✗ 禁止 | — |

#### 验收标准 Gherkin (Acceptance Tests)
- [ ] 功能测试文件：`tests/acceptance/test_acceptance_accessibility.feature`（首行 `# language: zh-CN`，按 AC-1~AC-9 分段加 73 位等号横幅，严格参考 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 与 `tests/acceptance/test_acceptance_health_dashboard.feature`）
- [ ] 步骤实现文件：`tests/acceptance/test_acceptance_accessibility.py`（显式 `@scenario` 绑定 + 末尾 `test_feature_scenarios_all_bound()` 双向对账，严禁 `scenarios()`，严禁 `unittest.mock`）
- [ ] 业务方评审通过
- [ ] 所有场景覆盖（Happy Path + Edge Cases + 异常路径 + 收尾清单双向对账）

**BDD 步骤实现约束：**
- 步骤函数使用文件级共享事件循环 `_shared_loop().run_until_complete()` 运行 async 测试（避免跨场景 `Event loop is closed`）
- 同一中文文本可能需要同时支持 given/when 装饰器
- 不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- HTTP 验收使用 `httpx.AsyncClient(transport=ASGITransport(app=app, client=(fresh_peer, 40000)), base_url="http://testserver")`（不跨线程；每场景分配独立 `fresh_peer` 与随机 `user_id` 避免网关限流桶碰撞）
- 真实 PostgreSQL 与 Redis（`ApiGatewayMiddleware` 令牌桶限流 fail-closed 强依赖 Redis）均做轻量 TCP 探活，任一不可达时调用 `pytest.skip(...)` 动态跳过（禁止 `@pytest.mark.skip` 写死），HTTP 网关场景同时标注 `@pytest.mark.database` 与 `@pytest.mark.redis`；Background 中执行 Alembic 迁移兜底保障 `accessibility_preferences` 表存在
- **Edge Cases 必须包含异常路径** — 真实 `create_app()` 业务端点覆盖 401（未认证）、400（参数与不变量违约）、403（网关注入特征如 `?theme=<script>alert(1)</script>`）；422（`PydanticValidationError` 含 `X-Error-Code: EXCEPTION_201`）与 500（未预期异常含 `request_id`）通过独立最小真实 `FastAPI` + `ExceptionContextMiddleware` + `register_exception_handlers(app)` 探针路由（零 mock）验证，逐项断言 `error.code` + `error.message` + `request_id`

#### 链路接线断言清单（Task 0 必选交付）

> Epic 4 回顾行动项 7.1-1 + Story 7-4 审查强化要求：每行唯一编号 `W-01`~`W-12`，`tests/unit/architecture/test_arch_accessibility.py` 对本表首列与承载测试标识做**逐行显式双向对账**（缺行、多行或承载符号漂移即红）。

| 编号 | 接线组件 / 路径 | 接线位置（符号锚） | 验证内容 | 承载测试文件与标识 |
|---|---|---|---|---|
| `W-01` | R1 偏好仓储端口注册 | `src/composition_root.py::bootstrap` → `accessibility_preference_repository` | `PortRegistry` 注册可达、元数据一致、`build_accessibility_preference_repository` 工厂绑定 `session_factory` | `tests/contracts/test_port_contract_accessibility.py::TestAccessibilityPortContracts` |
| `W-02` | R1 HTML 审计端口注册 | `src/composition_root.py::bootstrap` → `html_accessibility_auditor` | `PortRegistry` 注册可达、`build_html_accessibility_auditor` 返回 `BeautifulSoupHtmlAccessibilityAuditor` | `tests/contracts/test_port_contract_accessibility.py::TestAccessibilityPortContracts` |
| `W-03` | R2 无障碍服务端口注册 | `src/composition_root.py::bootstrap` → `accessibility_service` | `resolve("accessibility_service")` 可达且运行态内省持有 `accessibility_preference_repository` 与 `html_accessibility_auditor` | `tests/contracts/test_port_contract_accessibility.py::TestAccessibilityServiceWiring` |
| `W-04` | ORM 模型共享元数据导出 | `src/infrastructure/storage/postgresql/models/__init__.py::AccessibilityPreferenceModel` | `AccessibilityPreferenceModel` 挂共享 `Base.metadata` 且与迁移 `021` 列/CHECK 镜像 | `tests/integration/test_integration_accessibility.py::TestAccessibilityPreferenceMigrationAndPersistence` |
| `W-05` | REST API 路由挂载 | `src/entrypoints/api_app.py::create_app` → `create_accessibility_router` | 6 个 `/api/v1/accessibility/*` 端点全部在 `create_app().routes` 可达且挂认证依赖 | `tests/contracts/test_api_contract_accessibility.py::TestAccessibilityOpenApiSync` |
| `W-06` | 运行时认证矩阵同步 | `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS` | 6 个受保护端点全部登记并通过无 Token 返回 401 运行时验证 | `tests/unit/interfaces/api/test_app.py::TestRuntimeAuthMatrix` |
| `W-07` | 异常处理器 422/500 修复接线 | `src/interfaces/api/exception_handlers.py::ExceptionHandlers._handle_pydantic_error` & `_handle_unexpected_error` | 422 恒带 `X-Error-Code: EXCEPTION_201`；500 恒带 `request_id` | `tests/unit/interfaces/api/test_exception_handlers.py::TestAccessibilityErrorConsistency` |
| `W-08` | 无障碍入站适配器接入 | `src/interfaces/adapters/accessibility_adapter.py::AccessibilityAdapter` | 状态双重编码、屏幕阅读器错误摘要、CLI 线性无障碍文本渲染可调用且零 `infrastructure` 依赖 | `tests/unit/interfaces/adapters/test_accessibility_adapter.py::TestAccessibilityAdapter` |
| `W-09` | CLI `accessible` 格式化器与 `NO_COLOR` 接线 | `src/interfaces/cli/formatters/__init__.py::get_formatter` & `src/interfaces/cli/main.py::create_cli_app` | `OutputFormat.ACCESSIBLE` 分发至 `accessible_formatter.render`；`NO_COLOR` 非空时关闭 rich 色彩输出 | `tests/unit/interfaces/cli/test_accessibility_commands.py::TestCliAccessibleOutputAndNoColor` |
| `W-10` | CLI `accessibility` 命令组挂载 | `src/interfaces/cli/commands/accessibility_commands.py::build_app` → `src/interfaces/cli/main.py::create_cli_app`（`as build_accessibility_app`） | `sisys accessibility tokens/check-contrast/audit-html` 挂载可达，`--dry-run` 零 resolve、模块级零重导入 | `tests/unit/interfaces/cli/test_accessibility_commands.py::TestAccessibilityCliStartupLightweight` |
| `W-11` | ReportLab PDF 无障碍元数据接线 | `src/infrastructure/reporting/reportlab_pdf_renderer.py::ReportLabPdfRenderer.render` | `SimpleDocTemplate` 传入 `lang="zh-CN"` 与 `displayDocTitle=True`，生成 PDF 含 `/Lang` 与 `/DisplayDocTitle` | `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py::TestPdfAccessibilityMetadata` |
| `W-12` | 零领域事件与零 `EventPublisher` 守卫 | `src/domain/events` / `configs/event_channels.yaml` | 新增全部模块零导入 `EventPublisher`，全仓事件通道计数维持 56 | `tests/unit/architecture/test_arch_accessibility.py::TestZeroEventGuards` |

**Task 0 完成标志：**
- [ ] 上述规范项全部定义完毕（含端口清单、异常契约、API 契约、链路接线断言清单）
- [ ] Gherkin 验收测试与契约测试骨架已编写，运行确认失败（🔴 红阶段验证）
- [ ] 规范文档通过人工评审或自动化校验
- [ ] 前置留项核对（`deferred-work.md` 关联条目）与本 Story 新增 OD 条目已落档

---

### TDD 循环约束（适用于每个 Task）

> **每个 Task 必须依次执行以下步骤，禁止跳过或颠倒顺序：**

| 阶段 | 动作 | 完成标志 |
|------|------|----------|
| **🔴 红** | 根据 SDD 规范编写失败测试 | `pytest` 运行失败，且失败原因符合预期 |
| **🟢 绿** | 编写最小实现让测试通过 | `pytest` 全部通过 |
| **🟡 变异** | 对新行为契约的断言做突变注入-还原实证（Epic 4 回顾行动项 7.1-2） | 改坏生产代码 → 测试红 → 还原 → 绿（证明断言活着；严禁在工作树留脏变更） |
| **🔄 重构** | 优化代码（保持测试通过） | `ruff check --no-cache` + `mypy --no-incremental` + `pytest` 全部通过 |

**禁止行为：**
- ❌ 先写代码后写测试（违反 TDD 测试先行原则）
- ❌ 将测试编写集中到最后一个 Task（违反 TDD 小步快跑原则）
- ❌ 跳过红阶段验证（未确认测试失败就直接写实现）
- ❌ 跳过变异实证（新断言未经突变验证即视为不可信）
- ❌ 使用 `# noqa`、`# type: ignore`、`# pylint: disable` 等任何抑制注释

---

### 测试分类与归属

> **明确区分 TDD 单元测试、契约测试、集成测试、SDD 架构验证测试与验收测试，避免混淆。**

| 测试类型 | 归属 | 验证内容 | 测试文件 | 对应 Task |
|---|---|---|---|---|
| **TDD 验收测试** | Gherkin 场景 | AC-1~AC-9 端到端业务与异常验收 | `tests/acceptance/test_acceptance_accessibility.feature` | Task 0 / Task 8 |
| **TDD 验收测试** | BDD 步骤实现 | `@scenario` 显式绑定 + 真实 PG/HTTP/CLI/PDF 验收 + 收尾清单核对 | `tests/acceptance/test_acceptance_accessibility.py` | Task 0 / Task 8 |
| **TDD 契约测试** | 端口契约 / Registry / Resolver / ContractGate | 3 个新增端口 8 维元数据、工厂落位、源码与运行态接线、CLI `--dry-run` | `tests/contracts/test_port_contract_accessibility.py` | Task 0 / Task 3 |
| **TDD 契约测试** | API 契约 / OpenAPI 3.1 | `openapi.yaml` 合法性、运行时 `create_app().openapi()` 递归对账、Schema 校验、禁 `nullable: true` | `tests/contracts/test_api_contract_accessibility.py` | Task 0 / Task 4 |
| **TDD 单元测试** | 领域层值对象与 WCAG 引擎 | 相对亮度、对比度边界、三套权威色板自证、双重编码目录 | `tests/unit/domain/services/test_wcag_compliance_service.py` | Task 1 |
| **TDD 单元测试** | 领域层偏好实体与 R1 端口 | `AccessibilityPreference` 不变量、不可变更新、UTC 守卫、`@runtime_checkable` | `tests/unit/domain/entities/test_accessibility_preference.py` | Task 1 |
| **TDD 单元测试** | 基础设施层 PG 仓储 | 双模式会话分派、UPSERT、异常包装 `EXCEPTION_103`（mock session） | `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py` | Task 2 |
| **TDD 单元测试** | 基础设施层 HTML 静态审计器 | 10 条 WCAG 2.1 AA/AAA 静态规则正负用例、装饰图/ARIA/内联对比度/焦点反模式 | `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py` | Task 2 |
| **TDD 单元测试** | 基础设施层 ReportLab PDF 无障碍 | `/Lang (zh-CN)` 与 `/DisplayDocTitle true` 在默认态与品牌态 PDF bytes 中存在 | `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py` | Task 2 |
| **TDD 单元测试** | 应用层无障碍服务 | 偏好默认/更新/重置、令牌查询、HTML 长度守卫、白标五色对比度校验 | `tests/unit/application/services/test_accessibility_service.py` | Task 3 |
| **TDD 单元测试** | 接口层无障碍适配器 | 状态双重编码、屏幕阅读器错误摘要、CLI 线性文本格式化、`strip_ansi`、`NO_COLOR` | `tests/unit/interfaces/adapters/test_accessibility_adapter.py` | Task 4 |
| **TDD 领域异常测试** | 异常处理器一致性修复 | 422 补 `X-Error-Code: EXCEPTION_201`、500 补 `request_id`（同步改写存量反断言）及既有映射零回归 | `tests/unit/interfaces/api/test_exception_handlers.py`（修改） | Task 4 |
| **TDD 单元测试** | 接口层 REST API 路由与认证矩阵 | 6 端点响应结构、用户隔离、401/400 错误映射、三级认证 fallback 与 `_PROTECTED_OPERATIONS` 同步 | `tests/unit/interfaces/api/test_accessibility_routes.py`, `tests/unit/interfaces/api/test_app.py`（修改） | Task 4 |
| **TDD 单元测试** | 接口层 CLI 命令、格式化器与参数契约 | `OutputFormat.ACCESSIBLE`、`NO_COLOR` 抑制 rich 色彩、`sisys accessibility` 3 子命令、`--dry-run`/`--mock`、子进程 `sys.modules` 轻量启动守卫及枚举集合同步 | `tests/unit/interfaces/cli/test_accessibility_commands.py`, `tests/unit/interfaces/cli/test_cli_framework.py`（修改） | Task 5 |
| **集成测试** | 真实 PG + 真实 HTTP + PDF + 并发/性能 | Alembic 021 迁移往返、事务回滚隔离、REST+CLI 双会话模式、并发 upsert、P95 < 100ms & 50 并发、PDF 全链 | `tests/integration/test_integration_accessibility.py` | Task 6 |
| **SDD 架构验证** | 六边形架构、零事件与接线对账 | 分层白盒、domain 零依赖、循环依赖 AST 判环、验证器自检、Task 0 `W-01`~`W-12` 双向对账 | `tests/unit/architecture/test_arch_accessibility.py` | Task 7 |

---

### 测试要求与质量门禁

#### 覆盖率要求

根据 `epics_v1.0.md` CI/CD 质量门禁、`prd.md` NFR 测试覆盖计划与 `scripts/check_coverage_gates.py`：

- [ ] **整体覆盖率 ≥80%**（`poetry run pytest tests/unit -rs --cov=src && poetry run coverage report --fail-under=80`）- **P0 阻断门禁**
- [ ] **分层硬门禁**（`poetry run python scripts/check_coverage_gates.py`）- **P1 阻断门禁**
  - 领域层（`src/domain`）：≥90%（本 Story 新增领域文件目标 ≥95%）
  - 应用层（`src/application`）：≥85%
  - 基础设施层（`src/infrastructure`）：≥75%
- [ ] **接口层逐文件覆盖率 ≥85%**（`coverage report --include="src/interfaces/adapters/accessibility_adapter.py,src/interfaces/api/accessibility.py,src/interfaces/cli/formatters/accessible_formatter.py,src/interfaces/cli/commands/accessibility_commands.py,src/interfaces/cli/controllers/accessibility_controller.py"`，延续 `7-4-OD-25` 逐文件自检承载，见 OD-6）
- [ ] **关键路径覆盖率 100%**（WCAG 对比度边界判定、偏好不变量守卫、10 条 HTML 审计规则、用户认证隔离、异常处理器 422/500 修复分支）

> **注意**：`pyproject.toml` 已配置 `source = ["src"]`，局部覆盖率核对务必用 `coverage report --include=...`，禁止使用 `--cov=src.<layer> --cov-fail-under`。

#### 代码质量门禁
- [ ] **Ruff Lint 检查通过**（`poetry run ruff check --no-cache src/ tests/`）
- [ ] **Ruff Format 检查通过**（`poetry run ruff format --check src/ tests/`）
- [ ] **MyPy 类型检查通过（含 `tests/`）**（`poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes`）
- [ ] **Import Linter 架构门禁通过**（`poetry run lint-imports`）
- [ ] **三条异常红线自查零输出**（无 `raise ValueError` / 手动 `raise HTTPException` / 继承内置 `Exception`）
- [ ] **安全扫描通过**（Bandit 与 `detect-secrets`——测试假凭据加 `# pragma: allowlist secret`，禁止修改 `.secrets.baseline` 绕过）
- [ ] **无 P0/P1 级别问题**（代码审查）

#### 测试隔离约束

> ⚠️ **核心原则：测试必须自包含（Self-contained），不污染共享状态，不依赖执行顺序。**

| 约束类型 | 规则 | 违反后果 |
|---|---|---|
| **事务隔离** | 集成测试使用 `pg_session` transaction rollback，禁止手动 `DELETE`/`TRUNCATE` | 数据泄漏导致随机失败 |
| **Schema 自创建** | 验收测试 Background 执行 Alembic 迁移（失败回退 `Base.metadata.create_all`） | 依赖外部手工迁移导致环境不一致 |
| **资源唯一性** | 测试用户 `user_id` 使用 `uuid.uuid4()` 唯一标识，写入前登记逆序精确清理回调 | ID 冲突或状态污染 |
| **并行隔离** | 集成测试加 `pytest.mark.xdist_group("accessibility-integration")`；性能阈值乘 `SISYS_TEST_PARALLELISM` | 并行抢占导致性能门禁抖动 |
| **CLI 入口隔离** | 新增 CLI 单测只调 `create_cli_app(stub_resolve)` + `CliRunner`，**禁止直调 `main_cli.main()`**（`7-4-DF1`） | `load_dotenv` 污染进程 `os.environ` 令后续契约测试假红 |
| **环境变量隔离** | 测试 `NO_COLOR`/`FORCE_COLOR` 必须用 `monkeypatch.setenv`/`delenv` | 泄漏环境变量污染同 worker 后续用例 |
| **清理粒度** | teardown 逆序执行 `_cleanup_actions` → `monkeypatch.undo()` → 关闭连接并清 resolver 缓存，单步失败不阻断后续清理 | 连接泄漏或状态残留 |
| **asyncio 上下文** | `asyncio.Lock` 声明为类变量；不建 `scope=module` 的 `event_loop` fixture | 与 `asyncio_mode="auto"` 冲突 |
| **BDD async 配合** | BDD 步骤函数禁用 `@pytest.mark.asyncio`，统一用文件级 `_shared_loop().run_until_complete()` | context 数据丢失或跨循环 `Event loop is closed` |
| **验收/集成禁 mock** | 集成与验收测试禁用 `unittest.mock`（计数或哨兵改手写薄包装） | 掩盖真实接线缺陷 |

**验证要求：**
- [ ] 并行测试 `poetry run pytest tests/unit/ tests/contracts/ -n auto` 通过
- [ ] 新增集成与验收测试连续 5 次运行无随机失败
- [ ] `poetry run ruff check --no-cache src/ tests/` 与 `poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes` 全绿

---

## 📊 AC → Task → Subtask 追溯矩阵

> **目的：** 确保每个 AC 都有明确的 Task、Subtask 与测试文件对应，零遗漏、零孤立任务。

| AC | 验收标准描述 | 关联 Task | 负责 Subtask | 测试文件 |
|---|---|---|---|---|
| AC-1 | WCAG 2.1 AA 对比度计算引擎与合规设计令牌（含 UX 色板勘误） | Task 1 / Task 3 / Task 4 | Subtask 1.1–1.4, 3.1–3.3, 4.7–4.9 | `tests/unit/domain/services/test_wcag_compliance_service.py`, `tests/unit/application/services/test_accessibility_service.py` |
| AC-2 | 色盲友好双重编码适配器 + 屏幕阅读器错误摘要 + 422/500 存量修复 | Task 1 / Task 4 | Subtask 1.1–1.3, 4.1–4.6 | `tests/unit/interfaces/adapters/test_accessibility_adapter.py`, `tests/unit/interfaces/api/test_exception_handlers.py` |
| AC-3 | HTML/文档片段 WCAG 2.1 AA 10 条规则静态审计引擎（R1+R3） | Task 1 / Task 2 / Task 3 | Subtask 1.5–1.7, 2.4–2.6, 3.1–3.3 | `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py`, `tests/unit/application/services/test_accessibility_service.py` |
| AC-4 | 用户无障碍偏好实体不变量与 PostgreSQL 持久化（Alembic 021） | Task 1 / Task 2 / Task 6 | Subtask 1.5–1.7, 2.1–2.3, 6.1–6.2 | `tests/unit/domain/entities/test_accessibility_preference.py`, `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py`, `tests/integration/test_integration_accessibility.py` |
| AC-5 | 6 个无障碍 REST API 端点、认证/用户隔离与 OpenAPI 3.1 契约 | Task 0 / Task 4 / Task 6 | Subtask 0.3–0.4, 4.7–4.10, 6.3 | `tests/unit/interfaces/api/test_accessibility_routes.py`, `tests/contracts/test_api_contract_accessibility.py`, `tests/unit/interfaces/api/test_app.py` |
| AC-6 | CLI `NO_COLOR`、`--format accessible` 与轻量 `sisys accessibility` 命令组 | Task 5 / Task 8 | Subtask 5.1–5.7, 8.1–8.3 | `tests/unit/interfaces/cli/test_accessibility_commands.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-7 | ReportLab PDF `/Lang (zh-CN)` + `DisplayDocTitle` 增强与白标配色校验 | Task 2 / Task 3 / Task 6 | Subtask 2.7–2.9, 3.1–3.3, 6.4 | `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py`, `tests/integration/test_integration_accessibility.py` |
| AC-8 | P95 < 100ms、50 并发、端口/API 契约、六边形架构与零事件守卫 | Task 0 / Task 3 / Task 6 / Task 7 | Subtask 0.5, 3.4–3.6, 6.5, 7.1–7.5 | `tests/contracts/test_port_contract_accessibility.py`, `tests/integration/test_integration_accessibility.py`, `tests/unit/architecture/test_arch_accessibility.py` |
| AC-9 | 源码与测试交付物完成清单双向对账及收尾验收 | Task 0 / Task 8 | Subtask 0.6–0.7, 8.1–8.5 | `tests/acceptance/test_acceptance_accessibility.feature`, `tests/acceptance/test_acceptance_accessibility.py` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个实现 Task 必须独立完成 🔴红 → 🟢绿 → 🟡变异 → 🔄重构 循环，禁止将测试编写推迟到单独 Task。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** AC-1 ~ AC-9

> **目的：** 在编写任何生产实现代码之前，完成契约、OpenAPI 3.1 文档、端口/API 契约测试骨架、Gherkin 验收红阶段测试与链路接线断言清单，确立 SDD 单一事实源。

- [ ] Subtask 0.1: 确认领域零新增事件（`_FROZEN_EVENT_COUNT = 56`）与零新增异常码（复用 6 类标准异常，见上表「领域异常契约」）
- [ ] Subtask 0.2: 核对并冻结全部数据模型字段、不变量与 `accessibility_preferences` 表结构（Alembic 021 规格）
- [ ] Subtask 0.3: 更新 `docs/api/openapi.yaml` 新增 `accessibility` tag 与 6 个 `/api/v1/accessibility/*` 端点及对应 Pydantic/OpenAPI 3.1 Schema（安全方案统一声明 `security: [{OAuth2: []}]`，无 `nullable: true`，401/403/400 为内联 response 引用 `#/components/schemas/DomainErrorResponse`）
- [ ] Subtask 0.4: 编写 API 契约测试 `tests/contracts/test_api_contract_accessibility.py`（含 `openapi-spec-validator`、`openapi.yaml` ↔ `create_app().openapi()` 递归结构 + `description` 对账与对账器正负样本自检），运行确认红阶段失败
- [ ] Subtask 0.5: 编写端口契约测试 `tests/contracts/test_port_contract_accessibility.py`（延迟导入 3 个端口契约、8 维元数据表驱动、工厂落位与接线锚），运行确认红阶段失败
- [ ] Subtask 0.6: 编写 Gherkin 验收测试 `tests/acceptance/test_acceptance_accessibility.feature` 与步骤文件 `tests/acceptance/test_acceptance_accessibility.py`（覆盖 AC-1~AC-9 Happy Path + 异常路径 + 收尾场景 + `test_feature_scenarios_all_bound`），运行确认红阶段失败
- [ ] Subtask 0.7: 复核前置留项处置与偏离声明 `OD-1`~`OD-8`（确认归宿为 Epic 21/22 / 专项的条目已在 `_bmad-output/implementation-artifacts/deferred-work.md` 同步登记）

**完成标准/Definition of Done:**
- [ ] OpenAPI 3.1 规范 `docs/api/openapi.yaml` 通过 `openapi-spec-validator` 语法校验，且不破坏既有 `test_api_contract_api_gateway.py` / `test_api_contract_health_dashboard.py` / `test_api_contract_rest_api.py`
- [ ] 端口契约测试、API 契约测试与 Gherkin 验收测试运行失败（🔴 红阶段确认）
- [ ] 链路接线断言清单 `W-01`~`W-12` 与异常/事件契约全部定稿

---

### Task 1: 领域层 WCAG 2.1 AA 规则引擎、偏好实体与 R1 基础端口 — 含完整 TDD 循环

**关联 AC:** AC-1, AC-2, AC-3, AC-4

> ⚠️ **硬约束：** `src/domain/` 严格零第三方依赖（仅 Python 标准库与 `src.domain.*`），全中文 Google 风格 docstring，禁用 `raise ValueError`。**防呆提醒**：`tests/unit/architecture/test_sqlalchemy_architecture.py` 对 `src/domain/**/*.py` 执行全文不区分大小写子串扫描，**注释与 docstring 中亦严禁出现 `sqlalchemy` 字串**。

#### TDD 循环 A：值对象与 `WcagComplianceService`

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/services/test_wcag_compliance_service.py`（覆盖 sRGB 相对亮度、对比度公式与边界 `4.496 < 4.5`、`#1890FF`/`#B86E00` 实测不达标断言、`ColorHex` 非法输入抛 `EXCEPTION_242`、三套权威色板全文本对自证、9 种双重编码状态与高对比切换） |
| 🟢 绿 | 实现 `src/domain/value_objects/accessibility.py` 与 `src/domain/services/wcag_compliance_service.py` |
| 🟡 变异 | 临时破坏对比度阈值判定（改 `>=` 为 `>` 或改为按舍入值判定）、改坏某色板主蓝为 `#1890FF` → 确认单测红 → 立即还原确认绿 |
| 🔄 重构 | 收敛色板与状态目录冻结常量，完善类型注解与 Google 中文 docstring，运行 `ruff` + `mypy` |

- [ ] Subtask 1.1: 🔴 红 — 编写 `tests/unit/domain/services/test_wcag_compliance_service.py` 并运行确认失败
- [ ] Subtask 1.2: 🟢 绿 — 实现 `src/domain/value_objects/accessibility.py` 与 `src/domain/services/wcag_compliance_service.py`
- [ ] Subtask 1.3: 🟡 变异 — 对对比度边界判定与色板自证执行突变注入-还原验证
- [ ] Subtask 1.4: 🔄 重构 — 优化值对象与领域服务代码并通过 `ruff` + `mypy`

#### TDD 循环 B：`AccessibilityPreference` 实体与 R1 基础端口契约

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/entities/test_accessibility_preference.py`（覆盖默认工厂、不变量守卫：`font_scale_percent` 99/201/bool 拒绝、`focus_ring_width_px` 1/7/bool 拒绝、naive datetime 拒绝、`with_updates()` 局部更新保持 `created_at` 刷新 `updated_at`、两个 R1 Protocol 的 `@runtime_checkable` 检查） |
| 🟢 绿 | 实现 `src/domain/entities/accessibility_preference.py`、`src/domain/ports/accessibility_preference_repository.py` 与 `src/domain/ports/html_accessibility_auditor.py` |
| 🟡 变异 | 临时放宽 `font_scale_percent` 上界或 `focus_ring_width_px` 下界 → 确认单测红 → 还原确认绿 |
| 🔄 重构 | 统一 `__all__` 导出与类型注解，运行 `ruff` + `mypy` + `lint-imports` |

- [ ] Subtask 1.5: 🔴 红 — 编写 `tests/unit/domain/entities/test_accessibility_preference.py` 并运行确认失败
- [ ] Subtask 1.6: 🟢 绿 — 实现 `AccessibilityPreference` 实体与两个 R1 基础端口契约
- [ ] Subtask 1.7: 🟡 变异 & 🔄 重构 — 执行不变量突变实证，优化代码并验证 `src/domain` 零外部依赖与覆盖率 ≥95%

**完成标准/Definition of Done:**
- [ ] 领域层值对象、实体、`WcagComplianceService` 与两个 R1 端口全部实现
- [ ] 领域层零外部依赖通过 `lint-imports` 与 `test_hexagonal_architecture_constraints.py`
- [ ] 新增领域文件行覆盖率 ≥95%

---

### Task 2: 基础设施层持久化、HTML 静态审计适配器、PDF 无障碍增强与装配工厂 — 含完整 TDD 循环

**关联 AC:** AC-3, AC-4, AC-7

> ⚠️ **技术实证约束：**
> - 仓储双模式会话必须直调 `session_context.get_session()` catch `RuntimeError` 再回退 `session_factory`（见 `brand_template_repository.py` 先例）；
> - ReportLab 4.5.1 原生支持 `SimpleDocTemplate(..., lang="zh-CN", displayDocTitle=True)`；
> - 装配工厂统一落位 `src/infrastructure/config/accessibility.py`（组合根零私有函数纪律）。

#### TDD 循环 A：ORM 模型、Alembic 021 迁移与 PostgreSQL 偏好仓储

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py`（验证 ORM→实体映射、ContextVar 会话优先 / `session_factory` 回退、无会话无工厂抛出 `RuntimeError`、`upsert` 走 `ON CONFLICT DO UPDATE`、底层 `SQLAlchemyError` 包装为 `StorageError` `EXCEPTION_103`） |
| 🟢 绿 | 实现 `src/infrastructure/storage/postgresql/models/accessibility_preference.py`（主键 `user_id` 不建 `users.id` 外键，同步导出于 `src/infrastructure/storage/postgresql/models/__init__.py`）、`deploy/postgresql/alembic/versions/021_accessibility_preferences.py` 与 `src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py` |
| 🟡 变异 | 临时破坏异常包装（直抛原始 DB 错误）或损坏双模式回退分支 → 确认单测红 → 还原确认绿 |
| 🔄 重构 | 核对 Alembic `021` 列类型与三条具名 CHECK 约束与 ORM 逐字镜像，运行 `ruff` + `mypy` |

- [ ] Subtask 2.1: 🔴 红 — 编写 `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py` 并运行确认失败
- [ ] Subtask 2.2: 🟢 绿 — 实现 ORM 模型（无 `users.id` 外键，同步导出至 `src/infrastructure/storage/postgresql/models/__init__.py`）、迁移 `021_accessibility_preferences.py` 与 `PostgreSQLAccessibilityPreferenceRepository`
- [ ] Subtask 2.3: 🟡 变异 & 🔄 重构 — 执行突变实证，核对 `src/infrastructure/storage/postgresql/models/__init__.py` 导出并通过 `ruff` + `mypy`

#### TDD 循环 B：基于 `beautifulsoup4`+`lxml` 的 WCAG 2.1 AA HTML 静态审计适配器

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py`（覆盖全部 10 条 WCAG 规则的正/负/边界用例：装饰性 `<img>`、`aria-labelledby` 关联、`<label>` 包裹控件、带 `alt` 图像的 `<button>`、标题跳级、表格 `<th>`/`role="presentation"`、`:focus { outline: none }` 有无 `box-shadow` 补偿、内联对比度 AA vs AAA 差异、跳过导航链接检测、`pass_rate` 计算） |
| 🟢 绿 | 实现 `src/infrastructure/accessibility/__init__.py` 与 `src/infrastructure/accessibility/bs4_html_auditor.py`（`BeautifulSoupHtmlAccessibilityAuditor`） |
| 🟡 变异 | 逐条关闭规则检测分支（如删 `wcag-1.1.1-img-alt` 或 `wcag-2.4.7-focus-outline`）→ 确认对应单测红 → 还原确认绿 |
| 🔄 重构 | 拆分独立规则检查私有方法保持单函数简洁清晰，核对 `bs4`/`lxml` 类型标注零 `# type: ignore` |

- [ ] Subtask 2.4: 🔴 红 — 编写 `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py` 并运行确认失败
- [ ] Subtask 2.5: 🟢 绿 — 实现 `BeautifulSoupHtmlAccessibilityAuditor`
- [ ] Subtask 2.6: 🟡 变异 & 🔄 重构 — 执行规则突变实证，优化代码并通过 `ruff` + `mypy`

#### TDD 循环 C：ReportLab PDF 无障碍元数据增强与基础设施装配工厂

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py`（断言默认态与白标品牌态生成的 PDF bytes 均包含 `b"/Lang (zh-CN)"` 与 `b"/DisplayDocTitle true"`） |
| 🟢 绿 | 修改 `src/infrastructure/reporting/reportlab_pdf_renderer.py` 在 `SimpleDocTemplate(...)` 传入 `lang="zh-CN"` 与 `displayDocTitle=True`；新增 `src/infrastructure/config/accessibility.py` 提供 3 个 `build_*` 端口装配工厂 |
| 🟡 变异 | 临时移除 `lang="zh-CN"` 或 `displayDocTitle=True` → 确认单测红 → 还原确认绿；回归运行全部既有 PDF / 白标单测 |
| 🔄 重构 | 核对既有 6-5b/6-11 测试 100% 绿，运行 `ruff` + `mypy` |

- [ ] Subtask 2.7: 🔴 红 — 编写 `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py` 并运行确认失败
- [ ] Subtask 2.8: 🟢 绿 — 增强 `reportlab_pdf_renderer.py` 并创建 `src/infrastructure/config/accessibility.py` 装配工厂
- [ ] Subtask 2.9: 🟡 变异 & 🔄 重构 — 执行突变实证并回归验证既有 `tests/unit/infrastructure/reporting/` 与品牌模板测试全绿

**完成标准/Definition of Done:**
- [ ] 基础设施层持久化、HTML 静态审计器、PDF 元数据增强与配置工厂全部完成
- [ ] 既有 PDF 与品牌模板测试零回归，新增基础设施文件覆盖率 ≥85%

---

### Task 3: 应用层 R2 端口、无障碍应用服务与组合根注册 — 含完整 TDD 循环

**关联 AC:** AC-1, AC-3, AC-4, AC-7, AC-8

> ⚠️ **R2 组合约束：** `AccessibilityService` 必须通过构造注入组合两个 R1 基础端口（`AccessibilityPreferenceRepositoryPort`、`HtmlAccessibilityAuditorPort`）与领域服务 `WcagComplianceService`，零 `infrastructure` / `interfaces` 导入。

#### TDD 循环 A：R2 应用端口与 `AccessibilityService` 编排

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/application/services/test_accessibility_service.py`（覆盖未落库用户返回默认偏好且仓储零写调用、局部更新合并字段并持久化、重置删除并返回默认值、三套 `theme` 令牌查询与非法 `theme` 抛 `EXCEPTION_201`、对比度批量校验上限守卫与非法色值、HTML 空串与超 512,000 字符抛 `EXCEPTION_201`、白标三套内置预设及违规自定义配色 `audit_brand_colors()`） |
| 🟢 绿 | 实现 `src/application/ports/accessibility.py`（`AccessibilityServicePort` + 冻结 DTO）与 `src/application/services/accessibility_service.py`（`AccessibilityService`） |
| 🟡 变异 | 临时撤除 HTML 长度上限或改坏未落库用户的只读语义 → 确认单测红 → 还原确认绿 |
| 🔄 重构 | 收敛校验常量，确保 `src/application/` 零外部/下层依赖，运行 `ruff` + `mypy` |

- [ ] Subtask 3.1: 🔴 红 — 编写 `tests/unit/application/services/test_accessibility_service.py` 并运行确认失败
- [ ] Subtask 3.2: 🟢 绿 — 实现 `src/application/ports/accessibility.py` 与 `src/application/services/accessibility_service.py`
- [ ] Subtask 3.3: 🟡 变异 & 🔄 重构 — 执行突变实证并通过 `ruff` + `mypy`

#### TDD 循环 B：组合根端口注册与端口契约测试转绿

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 复跑 Task 0 编写的 `tests/contracts/test_port_contract_accessibility.py` 确认未注册失败 |
| 🟢 绿 | 在 `src/composition_root.py::bootstrap` 按 R1→R2 依赖顺序注册 `accessibility_preference_repository`、`html_accessibility_auditor`、`accessibility_service` 三个端口（全部指向 `src/infrastructure/config/accessibility.py` 工厂，组合根零私有函数） |
| 🟡 变异 | 临时错写某工厂依赖名或篡改版本号 → 确认 `test_port_contract_accessibility.py` 红 → 还原确认绿 |
| 🔄 重构 | 复核 `ContractGate.check_compatibility` 与全量 `tests/contracts/` 无回归 |

- [ ] Subtask 3.4: 🔴 红 — 运行 `tests/contracts/test_port_contract_accessibility.py` 确认当前红态
- [ ] Subtask 3.5: 🟢 绿 — 在 `src/composition_root.py` 注册 3 个端口并使端口契约测试全绿
- [ ] Subtask 3.6: 🟡 变异 & 🔄 重构 — 验证 `ContractGate` 兼容性与全量契约测试无回归

**完成标准/Definition of Done:**
- [ ] R2 端口与 `AccessibilityService` 实现完成，覆盖率 ≥90%
- [ ] `tests/contracts/test_port_contract_accessibility.py` 100% 通过

---

### Task 4: 接口层无障碍适配器、异常处理器修复与 REST API — 含完整 TDD 循环

**关联 AC:** AC-1, AC-2, AC-5

> ⚠️ **全仓联动必检：**
> - 新增 6 个受保护端点必须同步更新 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS`；
> - 严禁改动 `gateway_route_policy.py` 的 11+1 具名规则表（6 端点全部走 `default` 规则）；
> - 路由文件内三级 fallback 认证依赖与 `health_dashboard.py` 同构。

#### TDD 循环 A：`src/interfaces/adapters/accessibility_adapter.py`

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/adapters/test_accessibility_adapter.py`（覆盖 9 种状态双重编码及高对比切换、屏幕阅读器错误摘要含 `role="alert"`/`aria_live="assertive"`/字段错误列表、CLI 屏幕阅读器线性格式化对 dict/list/嵌套/空值/ANSI 剥离、`is_no_color_enabled` 严格区分未设/空串/非空串） |
| 🟢 绿 | 创建 `src/interfaces/adapters/__init__.py` 与 `src/interfaces/adapters/accessibility_adapter.py` |
| 🟡 变异 | 临时移除 ANSI 剥离或移除状态 `symbol`/`label_zh` → 确认单测红 → 还原确认绿 |
| 🔄 重构 | 保持模块级轻量（仅导入 stdlib 与 `domain` 轻量模块，零 FastAPI/Pydantic 导入，供 CLI 直接复用而不拖慢启动） |

- [ ] Subtask 4.1: 🔴 红 — 编写 `tests/unit/interfaces/adapters/test_accessibility_adapter.py` 并运行确认失败
- [ ] Subtask 4.2: 🟢 绿 — 实现 `src/interfaces/adapters/__init__.py` 与 `src/interfaces/adapters/accessibility_adapter.py`
- [ ] Subtask 4.3: 🟡 变异 & 🔄 重构 — 执行突变实证并核对模块轻量零 Web 框架导入

#### TDD 循环 B：统一异常处理器存量缺口修复（用户裁定 3c）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 在 `tests/unit/interfaces/api/test_exception_handlers.py` 新增 `TestAccessibilityErrorConsistency`（断言 `PydanticValidationError` 422 含 `X-Error-Code: EXCEPTION_201` 响应头；未预期异常 500 响应 JSON 含 `request_id` 字段且有中间件时透传 `X-Request-ID`、无中间件时回退 `"unknown"`），并同步改写存量反断言 `TestHandleUnexpectedError.test_generic_exception_no_request_id` |
| 🟢 绿 | 修复 `src/interfaces/api/exception_handlers.py` 的 `_handle_pydantic_error`（补 `headers={"X-Error-Code": "EXCEPTION_201"}`）与 `_handle_unexpected_error`（补 `"request_id": request_id`） |
| 🟡 变异 | 还原任一处修复 → 确认新增测试红 → 恢复确认全量 `test_exception_handlers.py` 绿 |
| 🔄 重构 | 复跑既有异常处理器与网关中间件单测确认 100% 通过 |

- [ ] Subtask 4.4: 🔴 红 — 在 `tests/unit/interfaces/api/test_exception_handlers.py` 增加 422/500 一致性测试并改写存量 `test_generic_exception_no_request_id` 反断言，确认红阶段失败
- [ ] Subtask 4.5: 🟢 绿 — 修复 `src/interfaces/api/exception_handlers.py` 两处缺口
- [ ] Subtask 4.6: 🟡 变异 & 🔄 重构 — 执行突变实证并回归 `test_exception_handlers.py` 全绿

#### TDD 循环 C：REST API 6 端点、入口挂载与 API 契约对账

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_accessibility_routes.py`（裸 `FastAPI` + `ExceptionContextMiddleware` + `register_exception_handlers` + `AsyncMock(spec=AccessibilityServicePort)` + `TestClient`，覆盖 6 端点正常响应、局部 PUT 更新、PUT 空对象 `{}` 与显式 `null` 返回 400、DELETE 幂等重置、用户隔离 `current_user.user_id` 传递、非法输入 400、三级认证 fallback） |
| 🟢 绿 | 实现 `src/interfaces/api/accessibility.py`（含全部 Pydantic 请求/响应模型——`UpdateAccessibilityPreferenceRequest` 基于 `model_fields_set` 拒绝空 `{}` 与显式 `null`——与 `create_accessibility_router()`），在 `src/entrypoints/api_app.py::create_app` 挂载路由，同步更新 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS` |
| 🟡 变异 | 临时删除某字段 `description` 或注释某端点认证依赖 → 确认 `test_api_contract_accessibility.py` / `test_app.py` 红 → 还原确认绿 |
| 🔄 重构 | 复跑全量 `tests/contracts/test_api_contract_*.py` 与 `tests/unit/interfaces/api/test_app.py` 确认零回归 |

- [ ] Subtask 4.7: 🔴 红 — 编写 `tests/unit/interfaces/api/test_accessibility_routes.py` 并运行确认失败
- [ ] Subtask 4.8: 🟢 绿 — 实现 `src/interfaces/api/accessibility.py`、挂载至 `src/entrypoints/api_app.py` 并同步 `test_app.py::_PROTECTED_OPERATIONS`
- [ ] Subtask 4.9: 🟡 变异 — 执行认证依赖与 OpenAPI 对账突变实证
- [ ] Subtask 4.10: 🔄 重构 — 确认 `test_api_contract_accessibility.py` 及既有全部 API 契约测试、路由认证矩阵测试 100% 通过

**完成标准/Definition of Done:**
- [ ] `accessibility_adapter.py`、异常处理器修复与 6 个 REST API 端点全部实现
- [ ] `test_api_contract_accessibility.py`、`test_app.py`、`test_exception_handlers.py` 全部绿
- [ ] 接口层新增文件覆盖率 ≥90%

---

### Task 5: CLI 多触点无障碍适配（`NO_COLOR`、`--format accessible` 与轻量命令组）— 含完整 TDD 循环

**关联 AC:** AC-6

> ⚠️ **7-4 实战血泪防回潮纪律：**
> 1. `accessibility_commands.py` / `accessibility_controller.py` / `accessible_formatter.py` **模块级禁止导入 `fastapi`、`pydantic`、`bs4` 或 `src.application.services.*`**（只在执行函数体内延迟导入，类型标注走 `if TYPE_CHECKING:`）；
> 2. CLI 单元测试只调用 `create_cli_app(stub_resolve)` + `CliRunner`，**严禁调用 `main_cli.main()`**（规避 `7-4-DF1` `.env` 污染）。

#### TDD 循环 A：`OutputFormat.ACCESSIBLE`、`accessible_formatter.py` 与 `NO_COLOR` 抑制

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 在 `tests/unit/interfaces/cli/test_accessibility_commands.py` 编写格式化器与 `NO_COLOR` 测试（覆盖 `get_formatter("accessible")`、屏幕阅读器线性输出零竖线/零 ANSI/空值转「无」；**防恒绿时序**：先 `monkeypatch.setenv` 后调用 `create_cli_app()` 并用 `runner.invoke(..., color=True)`——断言 `FORCE_COLOR=1` + `NO_COLOR=1` 下输出零 `\x1b[`，并配阳性对照用例断言 `FORCE_COLOR=1` + `NO_COLOR=""`（或未设）时确实含 `\x1b[`） |
| 🟢 绿 | 新增 `src/interfaces/cli/formatters/accessible_formatter.py`（委派 `AccessibilityAdapter.format_cli_accessible(..., screen_reader=True, no_color=True)`）；在 `src/interfaces/cli/_params.py` 扩展 `OutputFormat.ACCESSIBLE = "accessible"` 并同步更新既有契约测试 `tests/unit/interfaces/cli/test_cli_framework.py::TestParamsModuleContract.test_format_option_is_enum_choice` 枚举集合为 `{"json", "table", "pretty", "accessible"}`；更新 `src/interfaces/cli/formatters/__init__.py` 分发；更新 `src/interfaces/cli/main.py::create_cli_app` 感知 `NO_COLOR` 并据此设置 `rich_markup_mode=None` / `pretty_exceptions_enable=False` |
| 🟡 变异 | 临时移除 `NO_COLOR` 分支判断或撤掉 ANSI 剥离 → 确认在 `FORCE_COLOR=1` + `NO_COLOR=1` + `color=True` 下测试红 → 还原确认绿 |
| 🔄 重构 | 回归全量既有 `tests/unit/interfaces/cli/` 确保原有 `json`/`table`/`pretty` 与 7 个命令组零回归 |

- [ ] Subtask 5.1: 🔴 红 — 编写 `accessible_formatter` 与 `NO_COLOR`（含阳性对照与 `color=True`）失败测试
- [ ] Subtask 5.2: 🟢 绿 — 实现 `accessible_formatter.py`、扩展 `OutputFormat`、同步更新 `test_cli_framework.py` 枚举断言并接线 `create_cli_app()` 的 `NO_COLOR` 感知
- [ ] Subtask 5.3: 🟡 变异 & 🔄 重构 — 执行 `NO_COLOR` 突变实证并回归全量 `tests/unit/interfaces/cli/` 全绿

#### TDD 循环 B：`sisys accessibility` 命令组与启动轻量守卫

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 在 `tests/unit/interfaces/cli/test_accessibility_commands.py` 编写 `sisys accessibility tokens` / `check-contrast` / `audit-html` 单测（含 `--dry-run` 断言 stub resolver 零调用、`--mock` 短路、4 种 `--format`、审计文件不存在返回错误码 1 与可读提示、**子进程 `sys.modules` 轻量启动守卫**断言 `fastapi`/`bs4`/`accessibility_service` 均未在 `create_cli_app` 导入） |
| 🟢 绿 | 实现 `src/interfaces/cli/controllers/accessibility_controller.py` 与 `src/interfaces/cli/commands/accessibility_commands.py`（命令组构造入口命名 `build_app`，对齐既有 7 个命令组模块惯例），并在 `src/interfaces/cli/main.py::create_cli_app` 中 `from ... import build_app as build_accessibility_app` 挂载 `accessibility` 命令组 |
| 🟡 变异 | 临时在 `accessibility_controller.py` 顶层加 `import fastapi` → 确认子进程轻量启动守卫立即红 → 还原确认绿 |
| 🔄 重构 | 核对 7-1 既有的 CLI 框架开销 P95 < 500ms 验收用例无回归，运行 `ruff` + `mypy` |

- [ ] Subtask 5.4: 🔴 红 — 编写 `sisys accessibility` 3 条子命令及子进程轻量守卫失败测试
- [ ] Subtask 5.5: 🟢 绿 — 实现控制器与 `accessibility_commands.py::build_app` 并挂载至 `create_cli_app`（`as build_accessibility_app`）
- [ ] Subtask 5.6: 🟡 变异 — 执行子进程轻量启动守卫与 `--dry-run` 零调用突变实证
- [ ] Subtask 5.7: 🔄 重构 — 回归 `tests/unit/interfaces/cli/` 与 `tests/acceptance/test_acceptance_unified_cli.py` 启动开销门禁

**完成标准/Definition of Done:**
- [ ] CLI `NO_COLOR`、`--format accessible` 与 `sisys accessibility` 3 条命令全部实现
- [ ] 子进程轻量启动守卫通过，统一 CLI 启动 P95 < 500ms 零回归
- [ ] 新增 CLI 文件覆盖率 ≥90%

---

### Task 6: 真实服务集成测试与性能/并发验证 — 含完整验证循环

**关联 AC:** AC-4, AC-5, AC-7, AC-8

> ⚠️ **铁律：** 集成测试**禁止 `unittest.mock`**，全部使用真实 PostgreSQL（事务回滚隔离 + 临时库迁移往返验证）、真实 Redis（`ApiGatewayMiddleware` 令牌桶限流 fail-closed 依赖）与真实组合根装配；文件级标注 `pytest.mark.xdist_group("accessibility-integration")` 与 `@pytest.mark.database`，涉及 ASGI 网关的测试类同时标注 `@pytest.mark.redis`（不可达时动态 `pytest.skip`）。为避免触发网关默认 `user_burst=100` / `ip_burst=200` 限流（429），每采样段与并发用例必须沿用 7-4 先例分配独立 `_fresh_peer()`（`ASGITransport(app=app, client=(fresh_peer, 40000))`）与独立随机 `user_id`，并在 teardown 清理对应限流键。

- [ ] Subtask 6.1: 创建 `tests/integration/test_integration_accessibility.py`，实现 Alembic `021_accessibility_preferences` 在真实 PG 临时库的 `upgrade 020→021` / 表与三条具名 CHECK 约束断言 / `downgrade 021→020` / 再次 `upgrade` 往返验证（finally 确保删除临时库）
- [ ] Subtask 6.2: 实现用户无障碍偏好真实 PG 集成测试（覆盖 REST `SessionMiddleware` 上下文会话 + 无上下文 `session_factory` 回退双模式、并发 `asyncio.gather` 双 `upsert` 无竞态、重置恢复默认、非法 CHECK 约束被数据库拒绝并包装为 `StorageError`）
- [ ] Subtask 6.3: 实现真实 FastAPI + `ApiGatewayMiddleware`（真实 Redis）+ 真实 PG 的 6 端点端到端集成测试（真实 JWT 签发验证用户 A/B 严格隔离、独立 `_fresh_peer()` 隔离限流桶、401/400/403 错误格式与响应头一致性）
- [ ] Subtask 6.4: 实现 ReportLab PDF 报告渲染 + `AccessibilityService.audit_brand_colors()` 真实集成测试（验证默认态与三套白标预设渲染字节流均带 `/Lang (zh-CN)` + `/DisplayDocTitle true`，且三套预设对比度校验全部 AA 通过）
- [ ] Subtask 6.5: 实现性能与并发门禁集成测试（每段独立 `_fresh_peer()` + 随机 `user_id` 确保单桶请求数 < 100、零 429 干扰）：
  - 对比度校验、50KB 典型 HTML 静态审计与 `GET /api/v1/accessibility/tokens` 连续采样（≥30 次）验证 **P95 < `100ms * SISYS_TEST_PARALLELISM`**
  - 50 路并发 `asyncio.gather` 请求 100% 返回 200 且数据库连接无泄漏
- [ ] Subtask 6.6: 运行 `poetry run pytest tests/integration/test_integration_accessibility.py -v` 连续 5 次无随机失败

**完成标准/Definition of Done:**
- [ ] 全部真实服务集成测试、Alembic 迁移往返与 P95 < 100ms / 50 并发门禁通过
- [ ] 零 `unittest.mock` 导入，事务回滚后数据库零残留行

---

### Task 7: SDD 架构约束验证测试

**关联 AC:** AC-8

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（参考 `tests/unit/architecture/test_arch_health_dashboard.py`），自动守护架构分层、零事件依赖、无循环依赖与链路接线断言清单完整性。

#### 架构验证测试实现

- [ ] Subtask 7.1: 创建 `tests/unit/architecture/test_arch_accessibility.py`，复用 `tests/unit/architecture/test_arch_rest_api.py` 的 AST 辅助函数（覆盖函数体内延迟 import）
- [ ] Subtask 7.2: 实现分层白盒与依赖禁令验证器：
  - `src/domain/` 新增文件零第三方依赖且禁导入 `application`/`interfaces`/`infrastructure`
  - `src/application/` 新增文件禁导入 `infrastructure`/`interfaces`/`composition_root`/`entrypoints`
  - `src/interfaces/` 新增文件（含 `adapters/`、`api/`、`cli/`）禁导入 `infrastructure`/`composition_root`/`entrypoints`
  - `src/interfaces/api/accessibility.py` 全部 6 个路由函数均挂认证依赖，且零 WebSocket 路由
- [ ] Subtask 7.3: 实现零事件依赖与循环依赖检测器：
  - 新增全部模块零导入 `EventPublisher`/`DomainEvent`，且 `configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 映射条数恒为 `56`
  - 新增模块顶层 import 构建有向图 + DFS 判环（并结合 `ruff` `I`/`F` 检查，不引入 pylint）
- [ ] Subtask 7.4: 实现**验证器内存样本正负自检**（证明每个 AST 检测器对违规样本必红、对合法样本必过）以及 **Task 0 链路接线断言清单 `W-01`~`W-12` 逐行双向对账**（解析本 Story 表格首列并与承载测试文件及类/函数符号逐一核验）
- [ ] Subtask 7.5: 运行 `poetry run pytest tests/unit/architecture/ -v` 与 `poetry run lint-imports` 生成全绿合规报告

**完成标准/Definition of Done:**
- [ ] `tests/unit/architecture/test_arch_accessibility.py` 与全量架构约束测试 100% 通过
- [ ] 所有 AST 验证器具备正负内存样本自证
- [ ] 链路接线断言清单 `W-01`~`W-12` 双向对账 100% 闭合

---

### Task 8: 开发结束验收测试与全量门禁收尾

**关联 AC:** AC-1 ~ AC-9

> **性质说明：** 验证全量 Gherkin 业务验收场景与 `src/`、`tests/` 交付物完成清单逐项确认，完成最终质量门禁校验后使 Story 具备进入 `review` / `done` 的全部条件。

#### 开发结束验收测试实现

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 复核 Task 0 在 `tests/acceptance/test_acceptance_accessibility.feature` 中编写的全部业务场景与收尾验收场景 |
| 🟢 绿 | 完善 `tests/acceptance/test_acceptance_accessibility.py` 全部 BDD 步骤实现，确保真实服务（PG / FastAPI ASGI / CLI / ReportLab）端到端验收全部通过 |
| 🔄 重构 | 收敛步骤复用逻辑、核对 teardown 逆序清理无泄漏、确认 `test_feature_scenarios_all_bound` 与清单反向对账精确闭合 |

- [ ] Subtask 8.1: 场景 1 — 验证 `src/` 源码完成清单（含 Alembic 迁移 `021`）与 Story `File List` 双向一致
- [ ] Subtask 8.2: 场景 2 — 验证 `tests/unit`、`tests/integration`、`tests/contracts`、`tests/acceptance`、`tests/unit/architecture` 完成清单与 Story `File List` 双向一致，且子进程 `pytest --collect-only -o addopts=--strict-markers -p no:cacheprovider` 验证每文件收集用例数 > 0
- [ ] Subtask 8.3: 运行完整验收测试 `poetry run pytest tests/acceptance/test_acceptance_accessibility.py -v` 确认全部场景通过（连续 5 次无随机失败）
- [ ] Subtask 8.4: 运行全量收尾门禁校验（防缓存复核）：
  - `poetry run ruff check --no-cache src/ tests/`
  - `poetry run ruff format --check src/ tests/`
  - `poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes`
  - `poetry run lint-imports`
  - `poetry run pytest tests/unit -rs --cov=src && poetry run coverage report --fail-under=80 && poetry run python scripts/check_coverage_gates.py`
  - 接口层新增文件逐文件覆盖率 ≥85% 自检
  - 三条异常红线 grep 自查（零输出）
  - 回归关键跨故事守护套件（`test_app.py`、`test_exception_handlers.py`、`test_api_contract_*.py`、`test_arch_*.py`、`test_acceptance_unified_cli.py`、`tests/unit/infrastructure/reporting/`）
- [ ] Subtask 8.5: 同步 `deferred-work.md` 收尾「已落档」注记并更新 Story 文件进度

**完成标准/Definition of Done:**
- [ ] `src` 与 `tests` 完成清单逐项验证确认且与 `File List` 双向对账一致
- [ ] 全部验收、集成、契约、架构、单元测试与代码质量门禁 100% 通过
- [ ] Story 可进入 `review` → `done`

---

## 📝 Dev Notes 开发笔记

### 相关架构模式和约束 Architecture Patterns & Constraints

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md)、[`interface-design.md`](../../../docs/architecture/interface-design.md)、[`sisys-port-management-design.md`](../../../docs/architecture/sisys-port-management-design.md)

- **架构模式:** 严格六边形架构（Ports & Adapters）+ 策略/适配器可替换扩展（R1 领域抽象端口 → R2 应用组合端口 → R3 基础设施技术实现与工厂 → R4 接口外部适配）。
- **设计约束:**
  - `src/domain/` 零第三方依赖（`.importlinter` 5 条硬契约 + `test_hexagonal_architecture_constraints.py`）；
  - `src/interfaces/` 传导禁止导入 `src.infrastructure`、`src.composition_root`、`src.entrypoints`；
  - 组合根零私有工厂函数，所有 `build_*` 工厂落位 `src/infrastructure/config/accessibility.py`；
  - 异常是领域契约：零 `raise ValueError`、零手动 `raise HTTPException`、零继承内置 `Exception`；
  - 零抑制注释（禁 `# noqa` / `# type: ignore` / `# pylint: disable`）。
- **接口治理:** 所有新增端口须 `@runtime_checkable`、在 `composition_root.py` 登记 `PortSpec`（版本 `v1.0.0`、`owner="interfaces-accessibility"`），经 `ContractGate` 与 `test_port_contract_accessibility.py` 守卫。
- **技术栈（实测当前锁定版本）:** Python 3.11+ (`>=3.11,<3.15`)、FastAPI `0.111.1`、Pydantic `2.13.4`、Typer `0.24.2`（间接依赖 Rich `15.0.0`）、SQLAlchemy 2.0+、Alembic（最新 head `020`）、ReportLab `4.5.1`、BeautifulSoup4 `4.15.0` + lxml `6.1.1`、pytest `8.x` + pytest-bdd `8.x`。**零新增第三方依赖**（`pyproject.toml` 无需加包）。

### 关键架构决策

**来源:** [`architecture.md`](../../../docs/architecture/architecture.md) §13.5 (`accessibility_adapter.py`)、[`interface-design.md`](../../../docs/architecture/interface-design.md) §13.4、Story 7-4 DC-1 先例与 2026-12-12 用户裁定

| 方案 | 优点 | 缺点 | 评分 |
|---|---|---|---|
| **后端 WCAG 引擎 + PG 偏好持久化 + 多触点适配（REST/CLI/PDF）（选中）** | 严格 R1–R4 六边形分层；零新增依赖、零 CI 改造风险；修正 UX 色板实测失实；现有 CLI/PDF/错误处理真实受益；为 Epic 21/22 前端提供权威契约与持久化偏好 | 浏览器 DOM 实测（Tab/焦点环视觉/axe-core/NVDA）需经 OD-1 移交 Epic 21/22 | ✅ 9.5/10 |
| 轻量化纯无状态工具库（无 PG 偏好表） | 无迁移、体量小 | 用户偏好无法跨会话/多终端持久化，缺失仓储层 R1–R3 示范 | 7.0/10 |
| 改造 `ux-design-prototype-v2.1.html` + headless Chromium + axe-core | 可跑一次原型扫描 | 改造对象为规划样机非生产前端；CI 无 Node/Chromium 迫使改 CI 或长期 skip | 3.5/10 |
| FastAPI 托管静态 HTML/JS 无障碍页 | 表面可见 HTML | 冲突 7-3 网关 `CSP: default-src 'none'` 与 Bearer 认证，伪前端返工成本高 | 2.5/10 |

**关键设计决策清单（DC-1 ~ DC-9）：**

- **DC-1（W3C WCAG 2.1 相对亮度精确算法）**：sRGB 通道线性化阈值采用 W3C WCAG 2.1 2021 勘误标准常数 `0.04045`（实测对全部 256 个 8-bit 整数通道值 `0..255`，`10/255 ≈ 0.039216 < 0.03928 < 0.04045 < 11/255 ≈ 0.043137`，与旧版 `0.03928` 在所有 `#RRGGBB` 输入上数学完全等价）。对比度判定使用未舍入精确比值 `exact_ratio >= threshold`，展示字段 `ratio = round(exact_ratio, 2)`，防止 `4.496` 被舍入成 `4.50` 误判通过。
- **DC-2（三套实测合规色板真源）**：
  - **浅色 AA (`light`)**：主蓝 `#0958D9` on `#FFFFFF`（6.16:1）、悬停 `#003EB3`（8.97:1）、正文主色 `#262626`（15.13:1）、正文 `#595959`（7.00:1）、次要文字 `#6B6B6B`（5.33:1）、成功 `#006644` on `#FFFFFF`（7.04:1）/ on `#E6F7F1`（6.35:1）、警告 `#8C5000` on `#FFFFFF`（6.44:1）/ on `#FFF8E6`（6.08:1）、危险 `#C53030` on `#FFFFFF`（5.47:1）/ `#B91C1C` on `#FFF1F0`（5.88:1）、信息 `#0958D9` on `#E6F4FF`（5.50:1）、UI 边框 `#767676` on `#FFFFFF`（4.54:1）。
  - **高对比 AAA (`high-contrast`)**：正文 `#000000` on `#FFFFFF`（21.00:1）、主色 `#003399`（10.86:1）、成功 `#005A32`（8.37:1）、警告 `#7A4100`（8.13:1）、危险 `#990000`（8.92:1），全部文本 ≥7.0:1。
  - **深色 AA (`dark`)**：正文 `#E6E6E6` on `#141414`（14.76:1）、次要 `#B3B3B3` on `#1F1F1F`（7.86:1）、主蓝 `#69B1FF`（8.19:1）、成功 `#52C41A`（8.13:1）、警告 `#FAAD14`（9.70:1）、危险 `#FF7875`（7.19:1）。
- **DC-3（R1 隔离 HTML 审计技术实现）**：`HtmlAccessibilityAuditorPort` 定义在 `src/domain/ports/`，当前 R3 实现 `BeautifulSoupHtmlAccessibilityAuditor` 基于已安装的 `beautifulsoup4`+`lxml` 实现纯 Python 离线静态审计；未来 Epic 21/22 引入浏览器栈后，可零改动领域/应用层新增 `AxeCoreHtmlAccessibilityAuditor` 实现同一 R1 端口。
- **DC-4（路由挂 `/api/v1/accessibility/*`，不碰 `/api/v1/system` 与网关规则表）**：7-4 契约测试硬锁 `/api/v1/system` 路径集合恰为 `dashboard`/`health`/`metrics`，7-3 架构与单测硬锁 `gateway_route_policy.py` 11+1 具名规则表顺序。将 6 个新端点挂在 `/api/v1/accessibility` 下并走网关 `default` 规则（需 Bearer 认证、IP+User 限流、2 MiB 请求体上限），天然零碰撞既有守卫；用户偏好由路由层按 `current_user.user_id` 强绑定，杜绝越权读写他人偏好。
- **DC-5（PG 偏好仓储原子幂等 UPSERT 与无外键设计）**：以 `user_id` 为主键且**不建 `users.id` 外键**（不跨聚合耦合认证用户表，与 `audit_log`/`token_usage_log`/`brand_templates` 一致，天然兼容无状态 JWT 主体与随机 UUID 隔离测试）；使用 `sqlalchemy.dialects.postgresql.insert(...).on_conflict_do_update(...)` 实现并发安全原子 upsert，保留原 `created_at`、仅更新偏好列与 `updated_at`，并沿用 6-11 双模式会话 fallback 机制。
- **DC-6（CLI 轻量导入与 `NO_COLOR` 行业规范）**：`AccessibilityAdapter` 仅依赖 stdlib + `src/domain`，可被 `accessible_formatter.py` 轻量导入；`create_cli_app()` 按 https://no-color.org/ 检测 `bool(os.environ.get("NO_COLOR"))`（空串不启用），启用时设 `rich_markup_mode=None` 与 `pretty_exceptions_enable=False` 抑制 Typer/Rich 彩色输出；`accessibility_controller.py` 内所有应用服务与文件/审计调用均在函数体内延迟导入，守卫 CLI 启动耗时 P95 < 500ms。
- **DC-7（ReportLab PDF 无障碍增强实证 API）**：经本机 `poetry run python` 实测 `reportlab 4.5.1`，`SimpleDocTemplate(..., lang="zh-CN", displayDocTitle=True)` 原生写入 `/Catalog << /Lang (zh-CN) ... /ViewerPreferences ... >>` 与 `<< /DisplayDocTitle true >>`，零副作用且兼容全部既有 6-5b/6-11 测试。
- **DC-8（异常处理器修复向后兼容与存量反断言同步）**：`exception_handlers.py` 的 `_handle_pydantic_error` 补 `X-Error-Code: EXCEPTION_201`、`_handle_unexpected_error` 补 `request_id` 属统一到 `build_domain_error_response` 一致契约的纯增量补齐，不改变既有状态码或已有键名；需同步改写 `tests/unit/interfaces/api/test_exception_handlers.py::TestHandleUnexpectedError.test_generic_exception_no_request_id` 存量反断言（该用例原锁死旧缺陷）。
- **DC-9（零新异常码、零新领域事件）**：精准复用 6 类既有领域异常与既有 56 条事件通道，保持模型极简不膨胀。

### 设计文档偏离声明（OD-1 ~ OD-8）

> 按项目 `deviation-declaration-od-numbering` 规范，统一使用 `OD-n` 前缀；每项外部归宿偏离均满足 **gap 四要素（描述 / 触发条件 / 归宿 / 承接方）** 及 **补偿控制**，归宿在外部的条目同步登记于 `_bmad-output/implementation-artifacts/deferred-work.md`。

| 编号 | 偏离项 | 描述（规划原文 vs 落地形态） | 补偿控制与差距 | 触发条件 | 归宿与承接方 |
|---|---|---|---|---|---|
| **OD-1** | 浏览器真实 DOM 级无障碍验证移交前端专项 | `epics_v1.0.md` Story 7.5 要求 Tab 键序、2px 蓝色焦点环视觉、CSS `prefers-reduced-motion`、200% 浏览器缩放、NVDA/JAWS/VoiceOver 实测与 `axe-core`/WAVE 浏览器扫描；当前全仓零 React/TS/Node 前端工程且网关强制 `CSP: default-src 'none'`（用户裁定 #1） | 本 Story 交付后端 WCAG 2.1 AA 权威规则引擎、用户偏好 PG 持久化、三套实测合规色板与焦点/快捷键令牌、离线 10 规则静态 HTML 审计器（`HtmlAccessibilityAuditorPort` 可无缝替换 `axe-core`）、CLI `NO_COLOR`/屏幕阅读器格式与 PDF 元数据；差距为真实浏览器渲染与辅助技术人工实测 | Epic 21/22 Web 前端工程初始化并引入浏览器测试链时 | 外部归宿：前端集成与无障碍 E2E 专项 → 承接方：**Epic 21/22**（同步登记 `deferred-work.md`） |
| **OD-2** | `FR-IF-06` 占位编号 `Story 7.5b` 合并入 Story 7-5 | `epics_v1.0.md:551` FR Coverage Map 将 `FR-IF-06` 指向 `Story 7.5b`，但 Epic 7 正文、依赖图与 `sprint-status.yaml` 从未展开 `7-5b`（用户裁定 #2） | 参照 Story 7-1 合并 `7.1b` 先例，本 Story 合并覆盖 `FR-UI-17` + `FR-IF-06` + `NFR-ACC-01`（后端与现有触点本 Story 收口，前端交互随 OD-1 移交） | Epic 7 回顾或规划文档修订时同步修正总表 Story 计数（9→8） | 内部闭环（无独立外部 Story）；前端部分随 OD-1 归 **Epic 21/22** |
| **OD-3** | UX 规格书色值 WCAG 对比度数学勘误 | `ux-design-specification.md:1425-1435` 宣称 `#1890ff`（4.5:1）、`#B86E00`（4.5:1）、RAG `#00875A/#f6ffed` 及 `#d48806/#fffbe6` 达 AA，按 W3C 公式实测分别为 3.24:1、3.99:1、4.43:1、2.76:1（未达 4.5:1）（用户裁定 #3a） | 本 Story 权威 AA 色板全部采用数学实测 ≥4.5:1 修正色值（`#0958D9`、`#8C5000`、`#006644` 等），以单元测试逐对自证零误差 | Epic 21 视觉设计稿与 Ant Design 5.x Theme Token 落地时 | 外部归宿：Web 前端视觉令牌同步 → 承接方：**Epic 21（Story 21.1）**（同步登记 `deferred-work.md`） |
| **OD-4** | PDF/UA 完整结构树超出开源 ReportLab 能力边界 | 完整 PDF/UA 需 Tagged PDF 语义树（`<H1>`/`<P>`/`<TH>`/`<Figure Alt>`），开源 `reportlab 4.5.1` 不原生支持 Tagged Structure Tree（用户裁定 #3b） | 本 Story 落地 ReportLab 原生支持的 `/Lang (zh-CN)` 与 `/ViewerPreferences /DisplayDocTitle true`，叠加既有 6-5b 三级书签 Outline、目录内链与 `[降级]`/`[数据缺失]` 纯文字标记 | 后续引入支持 Tagged PDF/UA 的渲染引擎（如 WeasyPrint/Chromium PDF 或商业 PDF/UA 库）时 | 外部归宿：文档渲染引擎升级专项 → 承接方：**V2 报告增强专项**（同步登记 `deferred-work.md`） |
| **OD-5** | 名义测试文件路径与悬空实施指南映射 | `epics_v1.0.md:2836-2841` 名义路径为 `tests/unit/interfaces/test_accessibility.py`、`test_accessibility_integration.py`、`tests/e2e/test_accessibility_e2e.py`，并指向 `sdd-tdd-fusion-guide.md` 中不存在的「接口层测试示例」小节（7-3 OD-15 同款） | 按项目四目录功能性命名规范落位至 `tests/unit/{domain,application,infrastructure,interfaces}/`、`tests/contracts/`、`tests/integration/test_integration_accessibility.py`、`tests/acceptance/test_acceptance_accessibility.{feature,py}` 及 `tests/unit/architecture/test_arch_accessibility.py` | `tests/e2e/` 目录正式启用时 | 外部归宿：测试体系专项 → 承接方：**Story 7.7**（同 `7-4-OD-2`） |
| **OD-6** | 接口层覆盖率 ≥85% 以逐文件自检承载 | `epics_v1.0.md` 要求接口层覆盖率 ≥85%，但 CI `scripts/check_coverage_gates.py` 仅校验 domain/application/infrastructure 三档 | 本 Story 在 Task 8 以 `coverage report --include=...` 逐文件 ≥85% 自检承载（延续 `7-4-OD-25`） | 门禁脚本增设 `src/interfaces` 独立档位时 | 外部归宿：测试体系专项 → 承接方：**Story 7.6 姊妹项 / 测试基建专项**（同 `7-4-OD-25`） |
| **OD-7** | 存量冻结入口 `sisys-agent` 视图命令暂不反向改造 | `src/entrypoints/agent_cli.py`（冻结双栈）中的 `analyst-view` 仍含 Unicode 块进度条（`█`/`░`）且无 `--format accessible` | 本 Story 聚焦统一入口 `sisys`（全部统一命令支持 `NO_COLOR` 与 `--format accessible`），不修改已冻结的 `sisys-agent`；现有 `analyst-view` 已有中文文字 `(completed/total)` 并存编码 | `7-1-DF1` 将 `sisys-agent` 19 子命令迁移收敛至统一 `sisys` 入口时 | 外部归宿：CLI 双栈收敛专项 → 承接方：**`7-1-DF1` 既有锚位** |
| **OD-8** | 性能与并发门禁口径由前端按键映射为后端对等接口 | 原 Story 7.5 写「键盘导航响应延迟 P95<100ms / 并发≥50」；无浏览器下前端按键延时归 OD-1 | 本 Story 以后端对等高敏接口承载：对比度校验、50KB 典型 HTML 静态审计与 `GET /api/v1/accessibility/tokens` 均达 **P95 < 100ms**（乘 `SISYS_TEST_PARALLELISM`）+ **50 路并发 100% 成功**，同时守卫统一 CLI 启动开销 P95 < 500ms 零回归 | Epic 21/22 前端实现键盘导航与快捷键响应实测时 | 外部归宿：前端性能与无障碍 E2E 专项 → 承接方：**Epic 21（Story 21.9）** |

### 前置留项核对（`deferred-work.md` 关联条目处置）

| 留项编号 | 摘要 | 与 Story 7-5 关系 | 本 Story 处置结论 |
|---|---|---|---|
| `7-1-DF1` | `sisys-agent` 19 子命令与 `--format` 统一收敛 | 关联（`analyst-view` Unicode 块进度条位于冻结入口） | 不触发本 Story 反向改造；经 `OD-7` 锚定随 `7-1-DF1` 迁移时同步改造 |
| `7-1-DF2` | `system`/`config` 辅助命令组剩余部分 | 关联（用户无障碍偏好 CLI 侧通过新增 `accessibility` 命令组承载） | 维持开放（`sisys config` 通用配置族不在本 Story 范围） |
| `7-3-OD-7` | CORS 与 `OPTIONS` 预检策略（锚定 Epic 21/22） | 无直接触发（本 Story 无浏览器前端跨域请求） | 不触发，锚位维持 Epic 21/22 |
| `7-4-OD-1` | 无前端工程时后端交付 JSON API + CLI 范式 | 先例参考 | 本 Story 沿用相同范式，浏览器 DOM 级无障碍经 `OD-1` 同锚 Epic 21/22 |
| `7-4-OD-25` | 接口层 ≥85% 覆盖率脚本档位缺失 | 直接关联 | 延续逐文件覆盖率自检承载（`OD-6`） |
| `7-4-DF1` | `main_cli.main()` 的 `load_dotenv` 污染进程环境 | **立项必避坑** | Task 5 所有 CLI 单测禁止直调 `main_cli.main()`，仅经 `create_cli_app(stub_resolve)` + `CliRunner` |
| `7-4-DF7` | CI 并行下 CLI 框架开销门禁余量薄 | **立项必避坑** | Task 5 强制控制器模块级零重导入 + 子进程 `sys.modules` 守卫；本 Story 性能门禁全部乘 `SISYS_TEST_PARALLELISM` |

### 项目结构说明 Project Structure

```
.\
├── deploy/postgresql/alembic/versions/
│   └── 021_accessibility_preferences.py                     # [新增] accessibility_preferences 表迁移（down_revision=020）
│
├── docs/api/
│   └── openapi.yaml                                         # [修改] 新增 accessibility tag、6 端点与 OpenAPI 3.1 Schema
│
├── src/
│   ├── composition_root.py                                  # [修改] 注册 3 个无障碍端口（全部指向 config 工厂）
│   ├── entrypoints/
│   │   └── api_app.py                                       # [修改] 挂载 create_accessibility_router()
│   │
│   ├── domain/                                              # 领域层（零外部依赖）
│   │   ├── entities/
│   │   │   └── accessibility_preference.py                  # [新增] AccessibilityPreference 实体与不变量
│   │   ├── ports/
│   │   │   ├── accessibility_preference_repository.py       # [新增] R1 偏好仓储端口 Protocol
│   │   │   └── html_accessibility_auditor.py                # [新增] R1 HTML 静态无障碍审计端口 Protocol
│   │   ├── services/
│   │   │   └── wcag_compliance_service.py                   # [新增] WCAG 2.1 AA/AAA 对比度、三套色板与双重编码服务
│   │   └── value_objects/
│   │       └── accessibility.py                             # [新增] ColorHex/ContrastEvaluation/DualEncodedStatus/HtmlAuditReport 等
│   │
│   ├── application/                                         # 应用层
│   │   ├── ports/
│   │   │   └── accessibility.py                             # [新增] R2 AccessibilityServicePort 与冻结 DTO
│   │   └── services/
│   │       └── accessibility_service.py                     # [新增] AccessibilityService 编排实现（组合注入 R1 端口）
│   │
│   ├── infrastructure/                                      # 基础设施层
│   │   ├── accessibility/
│   │   │   ├── __init__.py                                  # [新增] 无障碍基础设施包导出
│   │   │   └── bs4_html_auditor.py                          # [新增] R3 BeautifulSoup+lxml 10 规则静态审计实现
│   │   ├── config/
│   │   │   └── accessibility.py                             # [新增] 3 个端口 build_* 装配工厂（组合根零私有函数）
│   │   ├── reporting/
│   │   │   └── reportlab_pdf_renderer.py                    # [修改] SimpleDocTemplate 增补 lang="zh-CN", displayDocTitle=True
│   │   └── storage/postgresql/
│   │       ├── models/
│   │       │   ├── __init__.py                              # [修改] 导出 AccessibilityPreferenceModel
│   │       │   └── accessibility_preference.py              # [新增] AccessibilityPreferenceModel ORM
│   │       └── repository/
│   │           └── accessibility_preference_repository.py   # [新增] R3 PostgreSQL 双模式会话 + 原子 UPSERT 仓储
│   │
│   └── interfaces/                                          # 接口层（零 infrastructure/composition_root/entrypoints 依赖）
│       ├── adapters/
│       │   ├── __init__.py                                  # [新增] 入站适配器包导出
│       │   └── accessibility_adapter.py                     # [新增] R4 WCAG 双重编码、屏幕阅读器错误摘要、CLI 线性无障碍输出与 NO_COLOR
│       ├── api/
│       │   ├── accessibility.py                             # [新增] 6 个 /api/v1/accessibility/* 端点与 Pydantic 模型
│       │   └── exception_handlers.py                        # [修改] 修复 422 漏 X-Error-Code 与 500 漏 request_id
│       └── cli/
│           ├── _params.py                                   # [修改] OutputFormat 新增 ACCESSIBLE = "accessible"
│           ├── main.py                                      # [修改] NO_COLOR 感知抑制 rich 色彩 + 挂载 accessibility 命令组
│           ├── commands/
│           │   └── accessibility_commands.py                # [新增] sisys accessibility tokens/check-contrast/audit-html
│           ├── controllers/
│           │   └── accessibility_controller.py              # [新增] 轻量控制器（模块级零重导入）
│           └── formatters/
│               ├── __init__.py                              # [修改] 注册 accessible 格式化器分发
│               └── accessible_formatter.py                  # [新增] 屏幕阅读器友好线性纯文本格式化器
│
└── tests/
    ├── contracts/
    │   ├── test_port_contract_accessibility.py              # [新增] 端口契约与接线测试
    │   └── test_api_contract_accessibility.py               # [新增] OpenAPI 3.1 契约与运行时递归对账测试
    ├── unit/
    │   ├── architecture/
    │   │   └── test_arch_accessibility.py                   # [新增] 分层、零事件、判环、验证器自检与接线清单对账
    │   ├── domain/
    │   │   ├── entities/test_accessibility_preference.py    # [新增] 实体不变量与 R1 端口单测
    │   │   └── services/test_wcag_compliance_service.py     # [新增] 对比度、色板自证与双重编码单测
    │   ├── application/
    │   │   └── services/test_accessibility_service.py       # [新增] 应用服务单测
    │   ├── infrastructure/
    │   │   ├── accessibility/test_bs4_html_auditor.py       # [新增] 10 条 HTML 审计规则单测
    │   │   ├── reporting/test_pdf_accessibility_metadata.py # [新增] PDF /Lang 与 DisplayDocTitle 单测
    │   │   └── storage/test_accessibility_preference_repository.py # [新增] PG 仓储双模式与异常包装单测
    │   └── interfaces/
    │       ├── adapters/test_accessibility_adapter.py       # [新增] 无障碍适配器单测
    │       ├── api/
    │       │   ├── test_accessibility_routes.py             # [新增] 6 端点路由单测
    │       │   ├── test_app.py                              # [修改] _PROTECTED_OPERATIONS 新增 6 条受保护操作
    │       │   └── test_exception_handlers.py               # [修改] 增量 422/500 一致性测试并改写 500 存量反断言
    │       └── cli/
    │           ├── test_accessibility_commands.py           # [新增] CLI 无障碍格式化、NO_COLOR、子命令与轻量启动守卫
    │           └── test_cli_framework.py                    # [修改] 同步 OutputFormat 枚举集合含 accessible
    ├── integration/
    │   └── test_integration_accessibility.py                # [新增] 真实 PG/ASGI/PDF 集成与 P95<100ms / 50 并发测试
    └── acceptance/
        ├── test_acceptance_accessibility.feature            # [新增] Gherkin 中文验收场景（AC-1~AC-9）
        └── test_acceptance_accessibility.py                 # [新增] 显式 @scenario BDD 步骤实现与收尾清单对账
```

### 前一个故事学习经验 Lessons Learned from Previous Story

**来源:** [Story 7-4: 健康度仪表盘](./7-4-health-dashboard.md)（2026-12-12 `done`，五轮代码审查 76 项修复收敛）及 Epic 7 前序故事（7-1/7-2/7-3）

**关键学习/Key Learnings:**
1. **CLI 启动路径模块级重导入教训**：`create_cli_app()` 每次启动会加载全部命令组。7-4 在 `system_controller.py` 顶层导入响应模型导致单组耗 305ms，击穿 7-1 的 P95 < 500ms 门禁。必须将 Web/应用/重库导入全部放入函数体内延迟加载并配子进程 `sys.modules` 守卫。
2. **`main_cli.main()` `.env` 污染测试隔离缺口（`7-4-DF1`）**：CLI 单测绝不可调用 `main_cli.main()`，否则 `load_dotenv` 污染进程 `os.environ` 导致后续条件注册类契约测试假红 18 项。
3. **全仓隐式联动守卫**：新增 `/api/v1/*` 端点会触发 `test_app.py::_PROTECTED_OPERATIONS` 对账；新增 OpenAPI 端点不得在操作级写 `$ref: '#/components/responses/...'`（触发 `test_api_contract_api_gateway.py`）且禁止 `nullable: true`；`/api/v1/system` 路径集合被 7-4 契约测试硬锁，新资源必须独立前缀（`/api/v1/accessibility`）。
4. **枚举上界与数值边界单一真源 + 符号锚（7-4 Round 5）**：批量输入上限（如对比度校验最大 100 对、HTML 最大 512,000 字符）必须落成单一真源常量并配边界测试；文档/测试跨引用一律用符号锚（`module::Class.method`）而非行号锚，避免插行漂移。
5. **验收与集成禁用 `unittest.mock` & 防缓存假绿**：验收用显式 `@scenario` + 末尾 `test_feature_scenarios_all_bound()` + 文件级共享事件循环 + 逆序清理；收尾自检一律使用 `ruff check --no-cache` 与 `mypy --no-incremental` 避免缓存过期误判。
6. **API 测试禁止 `TestClient` 测中间件/并发**：异步并发与中间件测试统一用 `httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")`。

**应用到本故事/Applied to This Story:**
- [ ] `accessibility_controller.py` / `accessibility_commands.py` / `accessible_formatter.py` 严守模块级零重导入并加子进程 `sys.modules` 守卫（Task 5）
- [ ] CLI 单测严格通过 `create_cli_app(stub_resolve)` + `CliRunner` 验证，零 `main_cli.main()` 调用（Task 5）
- [ ] 同步更新 `test_app.py::_PROTECTED_OPERATIONS`，端点挂 `/api/v1/accessibility` 且走 `default` 网关规则不改路由表（Task 4）
- [ ] OpenAPI 3.1 禁 `nullable: true`、401/403/400 内联 response 引用 `DomainErrorResponse`（Task 0 / Task 4）
- [ ] 链路接线断言清单 `W-01`~`W-12` 全部使用符号锚并在 `test_arch_accessibility.py` 做显式逐行双向对账（Task 0 / Task 7）
- [ ] 性能门禁全乘 `SISYS_TEST_PARALLELISM`，收尾用 `--no-cache` / `--no-incremental` 复核（Task 6 / Task 8）

---

## 🤖 开发代理记录 Dev Agent Record

### 使用模型 Agent Model Used

| 配置项 | 值 |
|---|---|
| **Model** | Claude Fable 5 (glm-5.4[1m]) |
| **Version** | bmad-create-story workflow (template v2.9.0) |
| **Execution Date** | 2026-12-12 |

### 调试日志引用 Debug Log References

| 配置项 | 路径 |
|---|---|
| **Workflow** | `.claude/skills/bmad-create-story/workflow.md` |
| **Template** | `.claude/skills/bmad-create-story/template.md` |
| **Checklist** | `.claude/skills/bmad-create-story/checklist.md` |
| **Epic 配置** | `_bmad-output/planning-artifacts/epics_v1.0.md` |
| **PRD 与 UX 规范** | `_bmad-output/planning-artifacts/prd.md`, `_bmad-output/planning-artifacts/ux-design-specification.md`, `_bmad-output/planning-artifacts/or.md` |
| **架构文档** | `docs/architecture/architecture.md`, `docs/architecture/interface-design.md`, `docs/architecture/sisys-port-management-design.md`, `docs/architecture/sisys-uni-exception-design.md` |
| **前一个 Story** | `_bmad-output/implementation-artifacts/stories/7-4-health-dashboard.md` |
| **Sprint 状态与留项台账** | `_bmad-output/implementation-artifacts/sprint-status.yaml`, `_bmad-output/implementation-artifacts/deferred-work.md` |

### 完成清单 Completion Notes List

- [x] 故事需求从 `epics_v1.0.md`、`prd.md`、`or.md`、`ux-design-specification.md` 全面提取并交叉核验
- [x] 架构约束从 `architecture.md`、`interface-design.md`、`.importlinter` 与现有代码多视角并行调研提取
- [x] 关键技术事实（W3C WCAG 2.1 色值实算、ReportLab 4.5.1 `lang`/`displayDocTitle` API、Alembic 020 head、CLI/API 联动守卫）均经独立运行与源码核验
- [x] 三项立项分歧经用户明确裁定并落档「用户裁定（2026-12-12）」
- [x] 前一个故事（Story 7-4）与 Epic 7 学习经验整合完成
- [x] SDD+TDD 融合开发要求、R1–R4 端口清单、异常契约、链路接线断言清单与偏离声明（OD-1~OD-8）定义完成
- [x] 状态设置为 `ready-for-dev`

### 文件清单 File List

**创建的文件/Created Files (Create Story):**
- `_bmad-output/implementation-artifacts/stories/7-5-accessibility-design-wcag.md`

**同步更新的台账/Updated Tracking Files (Create Story):**
- `_bmad-output/implementation-artifacts/sprint-status.yaml`
- `_bmad-output/implementation-artifacts/deferred-work.md`

**待创建的文件/To Be Created (Dev Story 实施 — 源码 18 项 + 迁移 1 项):**
- `deploy/postgresql/alembic/versions/021_accessibility_preferences.py` - `accessibility_preferences` 表迁移
- `src/domain/value_objects/accessibility.py` - WCAG 2.1 AA 值对象与枚举
- `src/domain/entities/accessibility_preference.py` - 用户无障碍偏好实体与不变量
- `src/domain/services/wcag_compliance_service.py` - WCAG 2.1 对比度、三套合规色板与双重编码服务
- `src/domain/ports/accessibility_preference_repository.py` - R1 偏好仓储基础端口
- `src/domain/ports/html_accessibility_auditor.py` - R1 HTML 静态无障碍审计基础端口
- `src/application/ports/accessibility.py` - R2 应用无障碍服务端口与冻结 DTO
- `src/application/services/accessibility_service.py` - 无障碍应用服务编排实现
- `src/infrastructure/storage/postgresql/models/accessibility_preference.py` - PG 偏好 ORM 模型
- `src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py` - R3 PG 偏好仓储实现
- `src/infrastructure/accessibility/__init__.py` - 基础设施无障碍包导出
- `src/infrastructure/accessibility/bs4_html_auditor.py` - R3 BeautifulSoup+lxml 10 规则静态审计实现
- `src/infrastructure/config/accessibility.py` - 3 个端口 `build_*` 装配工厂
- `src/interfaces/adapters/__init__.py` - 接口层入站适配器包导出
- `src/interfaces/adapters/accessibility_adapter.py` - R4 无障碍入站适配器（双重编码/屏幕阅读器摘要/CLI 线性文本/`NO_COLOR`）
- `src/interfaces/api/accessibility.py` - 6 个 `/api/v1/accessibility/*` REST API 端点与 Pydantic 模型
- `src/interfaces/cli/formatters/accessible_formatter.py` - 屏幕阅读器友好线性格式化器
- `src/interfaces/cli/controllers/accessibility_controller.py` - CLI 无障碍轻量控制器
- `src/interfaces/cli/commands/accessibility_commands.py` - CLI `sisys accessibility` 命令组

**待修改的文件/To Be Modified (Dev Story 实施 — 9 项):**
- `docs/api/openapi.yaml` - 增补 `accessibility` tag、6 个端点与 OpenAPI 3.1 Schema
- `src/composition_root.py` - 注册 3 个无障碍端口
- `src/entrypoints/api_app.py` - 挂载 `create_accessibility_router()`
- `src/infrastructure/storage/postgresql/models/__init__.py` - 导出 `AccessibilityPreferenceModel`
- `src/infrastructure/reporting/reportlab_pdf_renderer.py` - `SimpleDocTemplate` 增补 `lang="zh-CN"`, `displayDocTitle=True`
- `src/interfaces/api/exception_handlers.py` - 修复 422 补 `X-Error-Code` 与 500 补 `request_id`
- `src/interfaces/cli/_params.py` - `OutputFormat` 新增 `ACCESSIBLE = "accessible"`
- `src/interfaces/cli/formatters/__init__.py` - 注册 `accessible` 分发
- `src/interfaces/cli/main.py` - 感知 `NO_COLOR` 抑制 rich 色彩并挂载 `accessibility` 命令组

**待创建/修改的测试文件/Test Files (Dev Story 实施 — 新增 15 项 + 修改 3 项):**
- `tests/contracts/test_port_contract_accessibility.py` - 端口契约与接线测试
- `tests/contracts/test_api_contract_accessibility.py` - OpenAPI 3.1 契约与运行时对账测试
- `tests/unit/domain/services/test_wcag_compliance_service.py` - 对比度、三套色板自证与双重编码单测
- `tests/unit/domain/entities/test_accessibility_preference.py` - 偏好实体不变量与 R1 端口单测
- `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py` - PG 仓储单测
- `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py` - 10 规则 HTML 静态审计单测
- `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py` - PDF `/Lang` 与 `DisplayDocTitle` 单测
- `tests/unit/application/services/test_accessibility_service.py` - 应用服务单测
- `tests/unit/interfaces/adapters/test_accessibility_adapter.py` - 无障碍入站适配器单测
- `tests/unit/interfaces/api/test_accessibility_routes.py` - REST API 6 端点单测
- `tests/unit/interfaces/cli/test_accessibility_commands.py` - CLI 格式化器、`NO_COLOR`、子命令与轻量启动守卫单测
- `tests/integration/test_integration_accessibility.py` - 真实 PG/ASGI/PDF 集成与 P95<100ms / 50 并发测试
- `tests/unit/architecture/test_arch_accessibility.py` - SDD 架构、零事件、判环、验证器自检与接线清单对账
- `tests/acceptance/test_acceptance_accessibility.feature` - Gherkin 中文验收场景
- `tests/acceptance/test_acceptance_accessibility.py` - 显式 `@scenario` BDD 步骤实现与收尾清单对账
- `tests/unit/interfaces/api/test_app.py`（修改） - `_PROTECTED_OPERATIONS` 新增 6 条受保护操作
- `tests/unit/interfaces/api/test_exception_handlers.py`（修改） - 增量 422/500 一致性测试并改写存量 `test_generic_exception_no_request_id`
- `tests/unit/interfaces/cli/test_cli_framework.py`（修改） - 同步 `OutputFormat` 枚举集合断言含 `accessible`

---

## 📊 故事详情 Story Details

| 配置项 | 值 |
|---|---|
| **Story ID** | 7.5 |
| **Story Key** | 7-5-accessibility-design-wcag |
| **File** | `_bmad-output/implementation-artifacts/stories/7-5-accessibility-design-wcag.md` |
| **Status** | `ready-for-dev`（流转：`backlog` → `ready-for-dev` → `in-progress` → `review` → `done`） |
| **Epic** | Epic 7: 多触点用户界面与 API 集成 |
| **价值组** | 多触点操作与监控能力 |
| **优先级** | P1-5（NFR-ACC-01） |
| **覆盖 FR / NFR** | FR-UI-17, FR-IF-06（合并原 7.5b 占位）, NFR-ACC-01 |

### 完成总结 Completion Summary

1. [x] All tasks defined 所有任务定义完成（Task 0 ~ Task 8，每实现 Task 含完整红/绿/变异/重构 TDD 循环）
2. [x] All acceptance criteria specified 所有验收标准已定义（AC-1 ~ AC-9，含完整追溯矩阵）
3. [x] Architecture constraints extracted 架构约束与 R1–R4 端口清单已提取并核验
4. [x] Previous story learnings integrated 前序 Story 7-4/7-3/7-2/7-1/6-11 实战经验已整合
5. [x] Sprint status synced to `ready-for-dev`

### 🔧 文档审查修复 Docs Review Fixes [文档审查/修订必选]

> 如果本 Story 经过 `bmad-review-adversarial-general` 审查，在此记录所有对故事文件的修复项。

| # | 问题 | 严重度 | 修复方案 |
|---|---|---|---|
| — | 暂未进入文档审查阶段 | — | 待执行 `bmad-review-adversarial-general` 后填报 |

---

### 🔍 代码审查发现 Review Findings [代码审查/修正必选]

**审查日期:** 待实施完成后填报
**审查模式:** full（Blind Hunter + Edge Case Hunter + Acceptance Auditor）

#### 需决策 Decision Needed

- [ ] 暂无（待代码实现后进入审查阶段）

#### 已修复 Patch

- [ ] 暂无

#### 已推迟 Defer

- [ ] 暂无

---

### 下一步 Next Steps

- [x] Story created with `ready-for-dev` status
- [ ] 可选：运行文档审查（`bmad-review-adversarial-general`）对 Story 7-5 做立项前对抗校验
- [ ] 运行 `dev-story` 开始按 Task 0 → Task 8 SDD+TDD 实施
- [ ] 运行 `code-review` 进行多轮代码审查收敛并推进至 `done`

---

## 📚 模板使用说明 Template Usage Guide

### 适用场景与层类型对应关系

本 Story 跨越 **领域层 + 应用层 + 基础设施层 + 接口层（主交付面为接口层与领域规则引擎）**，按最严格分层覆盖率门禁执行：

| 层类型 | 覆盖率要求 | 本 Story 测试重点 |
|---|---|---|
| **领域层 (Domain)** | ≥90%（新增目标 ≥95%） | WCAG 2.1 相对亮度/对比度边界、三套色板自证、双重编码目录、`AccessibilityPreference` 实体不变量 |
| **应用层 (Application)** | ≥85%（新增目标 ≥90%） | 偏好默认/更新/重置、令牌查询、HTML 长度与批上限守卫、白标五色对比度校验 |
| **接口层 (Interfaces)** | ≥85%（逐文件自检，新增目标 ≥90%） | `AccessibilityAdapter`、6 端点 REST API 认证与用户隔离、422/500 异常处理修复、CLI `NO_COLOR`/屏幕阅读器输出与轻量启动守卫 |
| **基础设施层 (Infrastructure)** | ≥75%（新增目标 ≥85%） | PG 双模式仓储与原子 UPSERT、Alembic 021 往返迁移、10 规则 HTML 静态审计器、ReportLab PDF `/Lang`+`DisplayDocTitle` |

### 相关文档 Related Documents

| 文档 | 说明 |
|---|---|
| [SDD+TDD 融合开发模式指南](../../../docs/developer/sdd-tdd-fusion-guide.md) | 领域事件与实体 TDD 开发模式参考 |
| [架构设计文档](../../../docs/architecture/architecture.md) | 六边形架构与 `accessibility_adapter.py` 规划 |
| [接口设计规范](../../../docs/architecture/interface-design.md) | §13.4 WCAG 2.1 AA 无障碍设计要求 |
| [端口管理设计](../../../docs/architecture/sisys-port-management-design.md) | PortRegistry / Resolver / ContractGate 规范 |
| [统一异常设计](../../../docs/architecture/sisys-uni-exception-design.md) | 领域异常编码与 HTTP 映射契约 |

---

**故事版本/Story Version:** v1.0.0
**创建日期/Created:** 2026-12-12
**最后更新/Last Updated:** 2026-12-12
**更新说明/Description:**
- v1.0.0: 基于多视角代码调研、实测验证与 2026-12-12 用户三项立项裁定创建 Story 7.5 完整 SDD+TDD 故事文件（Status: `ready-for-dev`）
