# Story 7.5: 无障碍设计（WCAG 2.1 AA）

**Status:** `done`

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
   - **(3c) 统一异常处理器一致性修复**：修复 `src/interfaces/api/exception_handlers.py` 中 `_handle_pydantic_error` 缺失 `X-Error-Code` 响应头，以及 `_handle_unexpected_error` 缺失 `request_id`、`error.context` 与 `X-Request-ID` 响应头等既有缺口，保障客户端与屏幕阅读器对全量错误码的一致关联播报。

---

## ✅ Acceptance Criteria 验收标准

### AC-1: WCAG 2.1 AA 对比度计算引擎与合规设计令牌目录（含 UX 色板数学勘误）

**Given** 领域层 `WcagComplianceService`（纯 Python 标准库、零第三方依赖）已实现
**When** 调用方计算任意两色（`#RRGGBB`）的 WCAG 2.1 相对亮度与对比度，或查询 `light` / `dark` / `high-contrast` 三套权威设计令牌
**Then** 对比度严格按 W3C WCAG 2.1 sRGB 线性化公式（阈值常数 `0.04045`）计算，判定以未舍入精确比值执行（`normal_text` AA ≥4.5:1 / AAA ≥7.0:1；`large_text` AA ≥3.0:1 / AAA ≥4.5:1；`ui_component` AA ≥3.0:1，且因 WCAG 2.1 SC 1.4.11 无独立 AAA 阈值，其 `required_aaa_ratio` 沿用基线 `3.0`），展示字段保留 2 位小数
**And** 三套内置设计令牌的全部文本前景色/背景色对与非文本 UI 组件（焦点环、交互边框）均经数学实测达标（`light` 与 `dark` 文本对在主/次背景均 ≥4.5:1，`high-contrast` 文本对均 ≥7.0:1，焦点环与 UI 边框均 ≥3.0:1），且令牌完整声明焦点环规范（`width_px=2`、`style="solid"`、合规焦点环色值）、字体缩放区间（`100%–200%`、UI 步进建议 `step=10`）、`reduced_motion_policy`、最大闪烁频率 `max_flash_frequency_hz=3`（WCAG 2.3.1）与 8 项快捷键目录（全局 `Ctrl+1`/`Ctrl+2`/`Ctrl+3`/`Esc` + 滑块 `ArrowLeft`/`ArrowRight`/`Home`/`End`）

**验证标准/Validation Criteria:**
- [x] `ColorHex` 先校验 `isinstance(v, str)` 并以 **`re.fullmatch(r"#[0-9A-Fa-f]{6}", v)`**（禁止 `re.match(r"^...$")` 放行尾随换行 `#FFFFFF\n`）严格校验 6 位十六进制 `#RRGGBB`（大小写归一为大写），非法输入（3 位简写、缺 `#`、尾随换行、非十六进制字符、空串）抛出 `EntityValidationError`（`EXCEPTION_242`）
- [x] 精确边界判别：`#FFFFFF` vs `#000000` 为 `21.0:1`、同色为 `1.0:1`、`#767676` vs `#FFFFFF` 为 `4.54:1`（独立 W3C 参考值锚点）、`#1890FF` vs `#FFFFFF` 为 `3.24:1`（`passes_aa=False`）、`#B86E00` vs `#FFFFFF` 为 `3.99:1`（`passes_aa=False`）、比值 `4.496` 判定 `passes_aa=False`（防四舍五入误判）
- [x] 三套权威色板（`light`/`dark`/`high-contrast`）的所有文本对及非文本焦点环/边框对（含 `dark` 模式在 `#141414` 与 `#1F1F1F` 双背景上）均在单元测试中逐对经 `evaluate_contrast()` 自证达标（零人工硬编码假分数）
- [x] 令牌快照包含不可变标准英文颜色键映射、焦点环（`>=2px solid`）、字体缩放（`min=100, max=200, step=10`）、`reduced_motion_policy`、`max_flash_frequency_hz=3` 与 8 项快捷键目录（`scope="global"` 4 项 + `scope="slider"` 4 项）

---

### AC-2: 色盲友好双重编码状态规范与屏幕阅读器错误适配（`AccessibilityAdapter` + 异常处理器修复）

**Given** 接口层 `src/interfaces/adapters/accessibility_adapter.py` 与修复后的 `src/interfaces/api/exception_handlers.py` 已就位
**When** 将任意系统状态（含健康度 `healthy`/`degraded`/`unhealthy`/`unavailable`/`unknown` 及语义状态 `success`/`warning`/`danger`/`info`）或 HTTP 错误响应转换为无障碍表示
**Then** 所有状态均输出颜色 + 非颜色语义符号 + 中英文可读文字标签 + 冻结 ARIA 属性（常规态 `aria_role="status"` / `aria_live="polite"`，告警态 `unhealthy`/`unavailable`/`danger` 为 `aria_role="alert"` / `aria_live="assertive"`）+ 实测达标对比度，绝不单独依赖颜色传递信息
**And** 错误适配输出保留原 `error`/`request_id` 并包含 `role="alert"`、`aria_live="assertive"`、中文屏幕阅读器播报摘要、错误码、请求追踪 ID 与归一字段错误列表（完整覆盖四级解析链：400 `context.validation_errors`、422 `context.errors`、领域顶层 `context.field`[`ValidationError`/`EntityValidationError`] 及兜底空元组）；且 `ExceptionHandlers` 对 `PydanticValidationError`（422）恒带 `X-Error-Code: EXCEPTION_201` 响应头、对未预期异常（500）恒在响应体包含 `request_id` 与 `error.context={}` 并返回 `X-Error-Code: EXCEPTION_999` 与 `X-Request-ID` 响应头

**验证标准/Validation Criteria:**
- [x] `AccessibilityAdapter.encode_status()` 覆盖全部 9 种标准状态（按 Task 0「9 态冻结真源表」），支持 `light` / `dark` / `high-contrast` 三套主题同源切换，每种状态具备非空 `label_zh`、`label_en`、`symbol`、`foreground`、`background`、`aria_role`、`aria_live` 且实测对比度 ≥4.5:1（`dark` ≥6.85:1，高对比 ≥7.0:1）
- [x] 未知状态码冻结为**统一兜底语义**：规范化回落至 `unknown` 中性态（携带 `label_zh="未知"`、`label_en="Unknown"`、`symbol="?"`，绝不丢失文本标签、不静默返回空值）
- [x] `ExceptionHandlers._handle_pydantic_error()` 返回 422 且响应头包含 `X-Error-Code: EXCEPTION_201`
- [x] `ExceptionHandlers._handle_unexpected_error()` 返回 500、响应 JSON 为 `{"error": {"code": "EXCEPTION_999", "message": "Internal server error", "context": {}}, "request_id": request_id}`（符合 `DomainErrorResponse` 必填契约）且响应头包含 `X-Error-Code: EXCEPTION_999` 与 `X-Request-ID: <request_id>`（同步改写 `tests/unit/interfaces/api/test_exception_handlers.py::TestHandleUnexpectedError.test_generic_exception_no_request_id` 存量反断言；注：网关独立 500 兜底 `api_gateway.py:399` 属 Story 7-3 锁定面，不在裁定 3c 范围，见 `DC-8` 与 `7-5-DF1`）
- [x] `AccessibilityAdapter.format_error_for_screen_reader()` 按四级解析链兼容 400 `context.validation_errors`（`field`/`message`）、422 `context.errors`（`loc`/`msg`）、领域 `ValidationError`（`field`/`reason`）与 `EntityValidationError`（`entity`/`field`/`value`），产出统一 `field_errors: tuple[dict[str, str], ...]`、中文 `announcement`、`role="alert"`、`aria_live="assertive"`

---

### AC-3: HTML / 文档片段 WCAG 2.1 AA 静态合规审计引擎（R1 端口 + R3 可替换适配器）

**Given** 领域层声明 R1 基础端口 `HtmlAccessibilityAuditorPort`（异步 `async def audit(...)`，原生兼容未来异步 Playwright/`axe-core` 适配器），基础设施层实现基于 `beautifulsoup4`（传解析器名 `"lxml"`，禁直接 `import lxml`）的 `BeautifulSoupHtmlAccessibilityAuditor`（构造注入 `WcagComplianceService`）
**When** 提交任意 HTML 片段或完整 HTML 文档进行 WCAG 2.1 AA / AAA 静态无障碍审计
**Then** 审计器按 W3C ACT / EARL 三态口径确定性检查全部 10 条静态规则并返回结构化 `HtmlAuditReport`（含 `level`、`passed`、`total_checks`、`passed_checks`、`pass_rate`、`checked_rules`、`inapplicable_rules`、`issues`），每条违规携带 `rule_id`、`wcag_criterion`、`severity`、`element`、`message` 与 `remediation`
**And** 计分口径严格冻结：`checked_rules` 为本次输入触发适用的规则集合，`inapplicable_rules` 为不适用规则集合（两者并集恒为全部 10 条规则且互斥）；`total_checks = len(checked_rules)`；`passed_checks` 为适用规则中未产生 `error` 级违规的规则数；`total_checks == 0` 时规定 `passed = True`、`pass_rate = 100.0`（防除零）；其余 `pass_rate = round(passed_checks / total_checks * 100, 2)`；存在任一 `error` 级违规时 `passed = False`，仅含 `warning` 级违规时不阻断 `passed = True`

**验证标准/Validation Criteria:**
- [x] 覆盖 10 条独立规则，逐条冻结 `severity`、适用条件（N/A 边界）与确定性解析算法（防双实现分叉与 `"lxml"` 伪标签误报）：
  1. `wcag-3.1.1-html-lang`（`ERROR`，**以单遍非 ReDoS 正则 `r"<!--[\s\S]*?(?:-->|$)|<(script|style|textarea)(?=[\s>/])[^<>]*>[\s\S]*?(?:</\1\s*>|$)"` 同步剥除注释与脚本/样式/文本域内容，再以 `re.search(r"<html(?:\s|>|/)", stripped, re.I)` 判适用**——防止 `BeautifulSoup(fragment, "lxml")` 自动补全 `<html>`、脚本字符串误报及注释/脚本互吞）：`<html>` 必须具非空 `strip()` 且经 RFC 5646 正则 `re.fullmatch(r"(?:[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*(?:-[0-9A-WY-Za-wy-z](?:-[A-Za-z0-9]{2,8})+)*(?:-[Xx](?:-[A-Za-z0-9]{1,8})+)?|[Xx](?:-[A-Za-z0-9]{1,8})+)", lang)`（支持扩展与私有子标签并拒尾随孤立单字符与换行）校验的合法 BCP 47 `lang` 属性
  2. `wcag-2.4.2-page-title`（`ERROR`，**同规则 1 单遍非 ReDoS 剥离后再以 `re.search(r"<head(?:\s|>|/)", stripped, re.I)` 判适用**，防 `"lxml"` 自动补全 `<head>`）：`<head>` 内必须有非空去空白 `<title>`
  3. `wcag-1.1.1-img-alt`（`ERROR`，仅针对 `<img>`，存在 `<img>` 时适用；严格遵循 W3C WCAG 2.1 H67、WAI-ARIA 1.2 全部 82 个非抽象具体角色有序首有效角色 `_effective_role` 与 ACT Rule `23a2a8`）：按 5 步定序判定——① 首有效角色 `_effective_role(img)` 为 `presentation`/`none` 或自身/任意祖先 `aria-hidden="true"`（单遍迭代前序 DFS 预计算 `hidden_tag_ids`）→ Pass；② `alt=""` 且含非空 `title`（违反 H67/F38）→ `ERROR`；③ 纯 `alt=""` 且无非空 `title`/ARIA 名称 → 合法装饰图 Pass；④ `alt` 存在且 `strip()` 非空 → Pass（纯空白 `alt="   "` → `ERROR`）；⑤ 缺 `alt` 时回退查非空 `aria-label`/`aria-labelledby`（按 AccName 1.1 Step 2A/2C 目标优先取自身 `aria-label`/`img[alt]`/`<svg>` 再回退子树文本，且 `in_labelledby=True` + `visited_ids` 防循环引用与不误跳被直接引用的隐藏子树），皆缺 → `ERROR`；交互元素内唯一空 `alt` 图片交由规则 5 归因不重复报错
  4. `wcag-1.3.1-form-label`（`ERROR`，存在表单控件时适用）：`<input>`（`type` 忽略大小写，缺省按 `text`；排除 `hidden`/`submit`/`button`/`reset`）、`<select>`、`<textarea>` 须有可访问标签——其中 `<input type="image">` 属本规则非规则 3/5，校验非空 `alt` 或有效 ARIA 名称（WCAG H36）；其余控件须有未处于 `aria-hidden="true"` 祖先链的 `<label for>`（经单遍预建 `label_for_map` 定位且计算可访问文本时**同步排除 `ctrl` 自身子树**，防 `<label for="s1"><select id="s1"><option>文本</option></select></label>` 误判）、未处于 `aria-hidden="true"` 祖先链的包裹型祖先 `<label>`（排除被包裹控件自身子树）、非空 `aria-label`、经单遍预建 `id_map`（首元素优先）按 AccName 1.1 解析至非空可访问名称的 `aria-labelledby`（支持空格分隔多 ID）或非空 `title`（H65）
  5. `wcag-4.1.2-interactive-name`（`ERROR`，存在 `<button>`、`a[href]`、首有效角色为 `button`/`link` 的元素时适用，按 tag 对象身份去重防 `<button role="button">` 重复报错）：按 AccName 1.1 优先级计算——`aria-labelledby`（目标存在且按 AccName 1.1 解析名称非空）> `aria-label`（trim 非空）> **统一可访问文本函数**（递归收集可见文本、子 `img[alt]` 非空及 `<svg>` 的 `aria-label`/`aria-labelledby`/`<title>`，**严格排除 `aria-hidden="true"` 子树**）> `title`（trim 非空）；明确 `<a href="/home"><span aria-hidden="true">🏠</span></a>` 与 `<button value="提交"></button>` 均判无名称 `ERROR`
  6. `wcag-1.3.1-heading-order`（混合分级，存在 `<h1>`–`<h6>` 时适用）：文档序遍历 `h1`–`h6` 并维护 `prev_level: int | None = None`；按 ACT `ffd0e9` 以 `aria-labelledby`/`aria-label`/统一可访问文本函数判空标题为 `ERROR`；仅当 `prev_level is not None and curr_level > prev_level + 1` 时对标 axe-core `heading-order` 判 `WARNING`（不阻断 `passed`；文档以 `<h2>` 起头、同级或降级均不算跳级），随后置 `prev_level = curr_level`
  7. `wcag-1.3.1-table-headers`（`ERROR`，存在首有效角色非 `presentation`/`none` 的 `<table>` 时适用）：单遍 O(N) 扫描 `all_tags` 统计含直属表头（`<th>` 或首有效角色为 `columnheader`/`rowheader` 且 `_closest_table(el) is table`）的表格集合，非展示性数据表格若不在该集合内判 `ERROR`（防嵌套表误判与 O(D×N) 退化；仅有 `<caption>` 或 `aria-label` 仍判 `ERROR`）
  8. `wcag-2.4.7-focus-outline`（`ERROR`，存在 `<style>` 或含内联 `style` 节点时适用）：采用严格单遍 O(N) CSS Syntax L3 词法+显式三态块栈状态机（`"group"`/`"opaque"`/`"decls"`，嵌套/未闭合 `{` 仅增 `inner_depth` 防 O(N²) CPU DoS，引号/转义优先于 `/*...*/` 注释，以 `^@[a-z-]+` 兼容 `@media(min-width:768px)` 无空格写法并自然保源顺序），单遍引号/括号/注释感知声明切分器解析 `(prop, val, is_important)`；遵循 CSS Cascade L4 / Basic UI L4 **追踪 `outline` 三维 `(style, width, color)` 与 `alt_state` `!important` 优先级**（缺样式简写如 `outline: 2px`、`outline: none; outline-width: 2px` 与 `outline-width: 0; outline-style: solid` 均不可见）；按括号深度感知与属性语义拒绝多 token 假替代样式（`border: 0px solid #000`、`border: 2px solid transparent`、`box-shadow: inset 0 0 0 0 #000`）并放行合法 `rgba(...)`/`currentColor`；内联 `style` 静态属性不视作焦点态替代（`allow_alt_styles=False`）；`_split_selectors` 感知引号/括号/转义，等长空白掩码掩蔽 `[...]` 与 `\x` 后精确切分独立 `:focus`（不漏 `.card:focus-within a:focus`）、同时豁免 `:focus:not(:focus-visible)` 与等价 `:not(:focus-visible):focus`；同样式表 `:focus-visible` 按三态（抑制/显式恢复/无关声明 no-op）随源序更新
  9. `wcag-1.4.3-inline-contrast`（`ERROR`，存在内联 `style` 同时显式声明合法十六进制 `color` 与 `background-color` 节点时适用；`wcag_criterion` 随目标等级输出 AA→`"1.4.3"`、AAA→`"1.4.6"`）：经引号/括号/注释感知声明切分器按 `!important` 优先级解析后仅接受 `re.fullmatch(r"#[0-9A-Fa-f]{3}|#[0-9A-Fa-f]{6}", val)`（3 位 `#RGB` 展开为 6 位大写），其余格式（非法 hex、4/8 位 hex、`background:` 简写/`rgb()`/`var()`/命名色）一律跳过不触发适用且不抛异常；大字号按**显式 `font-size` 优先**单位直判——有合法 `px`/`pt` 时常规 `(px >= 24.0 or pt >= 18.0)` 或加粗（`font-weight` 为 `bold`/`bolder` 或数值 `>= 700`）`(px >= 18.66 or pt >= 14.0)` 用 `LARGE_TEXT`，否则 `NORMAL_TEXT`；仅当未声明显式 `px`/`pt` 字号时才对 `<h1>`/`<h2>` 默认回退 `LARGE_TEXT`
  10. `wcag-2.4.1-skip-link`（`ERROR`，仅文档同时含 `<nav>` 与 `<main>` 时适用）：确定性 4 条件——在文档顺序中① 存在未处于 `aria-hidden="true"` 祖先链的 `<a href="#<id>">` 位于第一个 `<main>` 之前，且位于第一个 `<nav>` 之前**或**属于文档前 3 个 `a[href]` 链接；② 剥 `#` 后 `target_id = href[1:]` 非空且不含任意空白字符（不裁剪 `#` 后空白）；③ `id_map[target_id]` 存在且为 `<main>` 或 `<main>` 后代；④ 该链接经 AccName 1.1 / 统一可访问文本函数计算的名称非空
- [x] `HtmlAuditIssue.element` 从 `tag.name` + `tag.attrs` 按剩余预算提前截断构造开标签摘要并限长 `MAX_AUDIT_ELEMENT_SNIPPET_CHARS = 120`（严禁对大节点先 `str(tag)` 或拼接超大属性值后再切片）；审计器经单遍迭代前序 DFS 预建 `all_tags`/`id_map`/`label_for_map`/`doc_order`/`hidden_tag_ids`/`tables_with_header` 保证 O(N)，严禁无上限递归防 `RecursionError`
- [x] 拒绝空/全空白 HTML 或超过 `MAX_HTML_AUDIT_CHARS = 512_000` 字符的输入，应用层抛出 `ValidationError`（`EXCEPTION_201`）
- [x] 端口契约隔离 `beautifulsoup4`/`lxml`，支持未来零改动领域/应用层替换为异步 `axe-core` / Playwright 浏览器适配器

---

### AC-4: 用户无障碍偏好 PostgreSQL 持久化（实体不变量 + R1 仓储端口 + Alembic 021 迁移）

**Given** PostgreSQL 已完成迁移 `021_accessibility_preferences.py`（`down_revision = "020"`），`accessibility_preferences` 表与 `AccessibilityPreferenceModel` ORM 镜像一致并导出于 `src/infrastructure/storage/postgresql/models/__init__.py`
**When** 业务侧经 `AccessibilityPreferenceRepositoryPort` 读取、原子 upsert 更新或删除某 `user_id` 的无障碍偏好
**Then** 首次未配置用户读取返回 `None`（应用层补齐 WCAG 2.1 AA 权威默认值且不触发写库）；写入经 `INSERT ... ON CONFLICT (user_id) DO UPDATE ... RETURNING` 原子幂等落库（`created_at` 保持不变、`updated_at` 刷新，并刷新会话缓存防 ORM Identity Map 脏读），并发双写无竞态错误；删除返回是否命中并使后续读取恢复默认态
**And** 同时兼容 REST 请求级 `SessionMiddleware`（`ContextVar` 会话，仓储严禁 `commit()`）与 CLI/独立调用的 `session_factory` 短事务双模式

**验证标准/Validation Criteria:**
- [x] `AccessibilityPreference` 实体不变量：`font_scale_percent` ∉ [100, 200]（允许区间内任意整数，如 125/150；`step=10` 仅作前端滑块建议）、`focus_ring_width_px` ∉ [2, 6]、非法 4 值闭集 `color_vision_mode`（`{standard, protanopia, deuteranopia, tritanopia}`，高对比由 `high_contrast: bool` 单一真源独占）、naive `datetime` / `utcoffset() is None` 或 `updated_at < created_at` 均抛 `EntityValidationError`（`EXCEPTION_242`）；非 UTC 偏移 aware `datetime` 在 `__post_init__` 强制归一为 UTC，`with_updates()` 使用私有 `_UNSET` 哨兵（显式传 `None` 必触发 `EXCEPTION_242`）并复用 `src/domain/value_objects/timestamps.py::utc_now_after(self.updated_at)` 保障连续更新双单调递增防墙钟回拨倒挂
- [x] `accessibility_preferences` 表含主键 `user_id`（UUID，**不建 `users.id` 外键**，与 `audit_log`/`token_usage_log`/`brand_templates` 一致）及三条具名 CHECK 约束（`ck_accessibility_pref_font_scale`、`ck_accessibility_pref_focus_ring`、`ck_accessibility_pref_color_mode` 4 值），`upgrade 020→021` / `downgrade 021→020` / 再次 `upgrade` 通过独立临时库（子进程隔离 `POSTGRES_DATABASE` 环境变量）往返验证
- [x] 数据库底层 `(SQLAlchemyError, OSError)` 异常（含 asyncpg 建连拒穿 `ConnectionRefusedError`）由仓储统一包装为 `StorageError`（`EXCEPTION_103`），不向应用层泄漏底层异常，且不吞没无会话/无工厂时的 `RuntimeError`
- [x] 集成测试按写路径二分隔离：ContextVar 单会话用例使用 `pg_session` 事务回滚；独立提交（`session_factory` / 并发双写 / HTTP）用例使用 `uuid4()` 唯一 `user_id` 并在写入前登记 teardown 逆序按 `user_id` 精确定向清理（严禁全表 `DELETE`/`TRUNCATE`）

---

### AC-5: 无障碍 REST API 接口、认证隔离与 OpenAPI 3.1 契约

**Given** FastAPI 应用通过 `create_app()` 完成装配并挂载 `create_accessibility_router()`
**When** 已认证用户调用 `/api/v1/accessibility/*` 的 6 个端点，或未认证/携带注入特征的请求访问任意端点
**Then** 已认证用户可读写并重置**本人**的无障碍偏好（按 `current_user.user_id` 隔离，不接受外部伪造他人 `user_id`）、查询合规设计令牌（支持 `?theme=light|dark|high-contrast`）、批量校验色彩对比度或白标五色方案及执行 HTML 静态无障碍审计；未认证请求统一返回 401（`EXCEPTION_205` + `WWW-Authenticate: Bearer`）；带查询串注入特征请求由网关返回 403（`EXCEPTION_503`）
**And** 6 个端点（4 路径）全部登记至 `docs/api/openapi.yaml`（路径键不含 `/api/v1` 前缀因 `servers[0].url` 已含 `/api/v1`；不增顶层 `tags:` 块，仅在 operation 声明 `tags: [accessibility]`；严格 OpenAPI 3.1，无 `nullable: true`，400/401/403/413 均为内联 response 对象引用 `#/components/schemas/DomainErrorResponse`）与 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS` 认证矩阵，与 `create_app().openapi()`（按 `"/api/v1" + yaml_path` 映射）结构、`operationId` 与 `description` 双向对账一致

**验证标准/Validation Criteria:**
- [x] 6 个端点完整实现并通过契约校验：
  - `GET /api/v1/accessibility/preferences` → 200（`AccessibilityPreferenceResponse`）
  - `PUT /api/v1/accessibility/preferences` → 200（支持局部字段更新；请求模型设 `ConfigDict(extra="forbid")` + 字段级 `StrictBool`/`StrictInt`，**禁模型级 `strict=True`** 且**禁加 `ge`/`le`**；未知键/类型错/非法枚举走 `RequestValidationError` 返回 400 `EXCEPTION_201`；路由层基于 `model_fields_set` 拒绝空 `{}` 或显式传 `null` 抛领域 `ValidationError` 返回 400 `EXCEPTION_201`；数值越界由实体抛 `EntityValidationError` 返回 400 `EXCEPTION_242`）
  - `DELETE /api/v1/accessibility/preferences` → 200（重置并返回默认偏好，`is_default=true`，幂等）
  - `GET /api/v1/accessibility/tokens` → 200（`theme: Literal["light", "dark", "high-contrast"] = Query(default="light")` 严格小写，与 OpenAPI `enum` 对账一致；非法或大写 `?theme=LIGHT` 返回 400 `EXCEPTION_201`）
  - `POST /api/v1/accessibility/validate/contrast` → 200（顶层与嵌套 `ContrastPairSchema` 均配 `ConfigDict(extra="forbid")`，支持 `pairs` 1~100 组色值对或 `brand_colors` 白标五色方案校验，以 `is not None` 判定二选一互斥、皆空/同传/超限/白标含未知键返回 400 `EXCEPTION_201`；白标模式 `all_passed_aa`/`all_passed_aaa` 仅按 3 组文本对聚合，不含 `grid_advisory`）
  - `POST /api/v1/accessibility/validate/html` → 200（`ConfigDict(extra="forbid")`，支持 `level=AA|AAA`，空/空白/超 `512_000` 字符返回 400 `EXCEPTION_201`，超网关 `2 MiB` 原始请求体返回 413 `EXCEPTION_504`；POST 请求体含 `<script>` 经网关安全透传不误杀）
- [x] 用户 A 更新的偏好仅对用户 A 可见，用户 B 读取仍返回 B 自己的偏好/默认值（租户/用户隔离验证）
- [x] 全部 6 个端点走网关既有 `default` 规则（不改动 `src/domain/services/gateway_route_policy.py` 11+1 具名规则表，且端点不调用 `has_role("admin")`/`has_any_role("admin")` 保持 `test_arch_api_gateway.py` 零漂移）
- [x] 异常路径覆盖 401（`EXCEPTION_205`）、400（`EXCEPTION_201`/`EXCEPTION_242`）、403（带有效 Bearer Token 经 `?theme=<script>alert(1)</script>` 触发网关 `EXCEPTION_503`）并验证 `error.code` + `error.message` + `error.context` + `request_id` + `X-Error-Code`

---

### AC-6: CLI 多触点无障碍适配（`NO_COLOR`、`--format accessible` 与轻量 `sisys accessibility` 命令组）

**Given** 统一 CLI 入口 `sisys`（`create_cli_app`）已装配并扩展无障碍输出能力
**When** 用户设置环境变量 `NO_COLOR=1` 运行任意 `sisys` 命令或 `--help`，或通过 `--format accessible` 输出命令结果，或调用 `sisys accessibility tokens` / `check-contrast` / `audit-html`
**Then** `NO_COLOR` 非空生效时，框架帮助（根命令与全部子命令组 `--help`）、用法错误及 `--format accessible` 输出零 ANSI 颜色转义码（既有 `json`/`table`/`pretty` 格式化器已实证为纯标准库零 ANSI 实现）；`--format accessible` 输出面向屏幕阅读器的线性纯文本（无竖线/装饰框噪声、空值转明确中文「无」、嵌套层级与列表条目带语义序号前缀、自动 `strip_ansi` 清洗）；`sisys accessibility` 三条查询/诊断子命令统一走 `controllers/base.py::execute_command`（支持 `--dry-run` 零 resolve、`--mock` 冻结四键、`--yes`+`--cost-budget` 守卫与 `--format json|table|pretty|accessible`，查询态退出码恒为 `0`，结论经载荷 `passes_aa`/`passed` 与双重编码文本表达）
**And** CLI 启动路径保持轻量：`accessibility_adapter.py` / `accessibility_commands.py` / `accessibility_controller.py` / `accessible_formatter.py` 模块级零导入 `fastapi`、`pydantic`、`bs4` 或 `src.application.services.*`（且不触发 `src.domain.services`/`src.domain.value_objects`），双子进程 `sys.modules` 守护通过且 `sisys` 框架启动 P95 < 500ms 零回归

**验证标准/Validation Criteria:**
- [x] `OutputFormat` 枚举扩展 `ACCESSIBLE = "accessible"`，`get_formatter("accessible")` 返回 `accessible_formatter.render`（同步更新 `formatters/__init__.py` `__all__`、报错提示与 `allowed` 元组、`main.py::_APP_HELP` 八模块文案及 `test_cli_framework.py` 枚举断言），原有 `json`/`table`/`pretty` 行为 100% 不变
- [x] `NO_COLOR` 非空生效（遵循 https://no-color.org/：**任意非空字符串——含 `"0"`、`"false"`、`"1"`——均启用无色模式**，仅未设或空串 `""` 不生效）且 `FORCE_COLOR=1` 并存时，`create_cli_app()` 自动关闭 rich 彩色帮助渲染（`rich_markup_mode=None`、`pretty_exceptions_enable=False`），且 `accessibility_commands.build_app()` 自身亦按 `is_no_color_enabled()` 透传 `rich_markup_mode`（保障独立调用子应用同样零 ANSI），输出不含 `\x1b[` 转义序列（配 `FORCE_COLOR=1` + `NO_COLOR=""` 阳性对照验证确实含 `\x1b[`）
- [x] `sisys accessibility tokens --theme high-contrast --format accessible`、`sisys accessibility check-contrast --fg #0958D9 --bg #FFFFFF --format json`、`sisys accessibility audit-html --file <path> --level AA --format table` 全部可执行且声明完整 6 项共享选项（`--yes`/`--cost-budget`/`--session`/`--dry-run`/`--mock`/`--format`），3 命令返回 `-> int` 且 `CommandContext.command = "accessibility <subcmd>"`；`audit-html` 文件校验落位 `real_runner`（`--dry-run`/`--mock` 零磁盘 IO 短路预览），以 `os.open(..., O_RDONLY|O_NONBLOCK)` + `fstat` + 有界读取消除 FIFO 阻塞与 TOCTOU，依次拦截不存在/目录/非常规文件（`NotFoundError` `EXCEPTION_202`）、无读权限（`PermissionDeniedError` `EXCEPTION_204`）、超 `MAX_CLI_HTML_FILE_BYTES=2 MiB` 或其他 IO/非 UTF-8 编码（`ValidationError` `EXCEPTION_201` 防 OOM）；同时 `PostgreSQLAccessibilityPreferenceRepository` 通过惰性 `session_factory_provider` 延迟解析 `session_factory`，确保 3 条离线 CLI 命令在无 PG 或 `POSTGRES_PORT=""` 环境下零 PG 引擎构造、零冷启动膨胀
- [x] 对比度校验/HTML 审计命令输出明确的双重编码结论文本（`[通过] PASS` / `[未通过] FAIL`），不依赖颜色表达结果
- [x] 双子进程导入轻量守卫：① 全量 `create_cli_app(lambda _: None)` 断言 `fastapi`/`pydantic`/`bs4`/`lxml`/`sqlalchemy`/`reportlab`/`src.interfaces.api.accessibility`/`src.application.services.accessibility_service`/`src.domain.services.wcag_compliance_service`/`src.domain.value_objects.accessibility` 均未入 `sys.modules`；② 独立导入 `accessibility_adapter` + `accessible_formatter` + `accessibility_controller` + `accessibility_commands.build_app` 断言 `src.domain.services` 与 `src.domain.value_objects` 均未加载（规避既有 `tool_commands` 引起的假红并防 `105ms` 级联导入）；新增 CLI 单测严禁调用 `main_cli.main()`（规避 `7-4-DF1` `.env` 污染）

---

### AC-7: ReportLab PDF 报告无障碍元数据增强与白标配色合规校验

**Given** `src/infrastructure/reporting/reportlab_pdf_renderer.py` 与 `AccessibilityService.audit_brand_colors()` 已实现
**When** 使用默认样式或任一白标预设（`corporate-blue` / `graphite` / `burgundy`）渲染 PDF 报告，或对白标五色方案执行 WCAG AA 对比度校验
**Then** 生成的 PDF 文档字节流在 `/Catalog` 包含 `/Lang (zh-CN)` 且在 `/ViewerPreferences` 包含 `/DisplayDocTitle true`（满足 PDF/UA ISO 14289-1 与 WCAG 3.1.1 / 2.4.2 基础文档元数据要求），同时保留既有三级书签、目录内链与 `[降级]`/`[数据缺失]` 纯文字标记
**And** `audit_brand_colors()` 对全部三套内置白标预设（真源 `COLOR_SCHEME_PRESETS`）的三组文本对校验均判定 AA 通过（实测最小为 `graphite` callout `6.74:1`），对不达标自定义色板精准定位违规色键

**验证标准/Validation Criteria:**
- [x] 默认态与三套白标品牌态渲染生成的 PDF bytes 均包含 `b"/Lang (zh-CN)"` 与 `b"/DisplayDocTitle true"`
- [x] 既有 Story 6-5b 与 Story 6-11 的全部 PDF 渲染与白标测试 100% 通过无回归
- [x] `audit_brand_colors()` 校验 `BRAND_COLOR_REQUIRED_KEYS` 5 键精确相等（缺键或含多余未知键均抛 `ValidationError` `EXCEPTION_201`），对 `title_color` on `#FFFFFF`、`#000000` on `header_bg_color`、`callout_text_color` on `callout_bg_color` 三组文本对（`role` 固定为 `("title_color", "header_bg_color", "callout_text_color")`）做 AA/AAA 校验，并对 `grid_color` on `#FFFFFF` 按 `ContrastTarget.UI_COMPONENT` 输出 `grid_advisory` 装饰边框信息级提示（明确依据 WCAG 2.1 SC 1.4.11 纯装饰性视觉分隔豁免条款，不参与 `passed_aa`/`passed_aaa` 聚合）

---

### AC-8: 性能、并发与六边形架构/契约/零事件守卫

**Given** Story 7-5 全部组件与架构/契约/集成测试已落地
**When** 运行性能与并发集成测试、端口契约测试、API 契约测试、六边形架构守卫与全套质量门禁
**Then** 对比度校验、典型 50KB HTML（`48–50KB`、`300–500` 个含表单/表格/图片/内联样式 DOM 节点完整文档）静态审计与 `GET /api/v1/accessibility/tokens` 预热 5 次后连续 30 次稳态采样的 **P95 < 100ms**（乘并行因子 `SISYS_TEST_PARALLELISM`）；**50 路并发请求（含 `GET /api/v1/accessibility/preferences` 真实 PG 路径与 `/tokens` 路径）100% 返回 200** 且 PG 连接池检出数归位（无连接泄漏）；全部新增模块通过分层架构、循环依赖、零事件依赖与链路接线双向对账校验
**And** 全仓质量门禁全绿（`ruff check --no-cache`、`ruff format --check`、`mypy --no-incremental src/ tests/`、`lint-imports`、分层覆盖率门禁与三条异常红线 grep 零输出）

**验证标准/Validation Criteria:**
- [x] 性能测试使用 `SISYS_TEST_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))` 缩放阈值，预热 5 次 + 30 次稳态采样（nearest-rank）P95 < `100ms * factor`；50 路并发 `asyncio.gather` 成功率 100%（承载 `epics` 可用性 ≥99% 要求，见 OD-10）且断言 `engine.pool.checkedout() == before`
- [x] 端口契约测试覆盖全部 3 个新增端口（8 维元数据 + 工厂参数名 `resolver` 与模块落位 + 源码接线锚 + 运行态依赖内省 + CLI `--dry-run` 消费对）
- [x] 架构测试含验证器正负内存样本自检、新增模块顶层 import 判环（含 `from pkg import mod` 与相对导入、跳过 `if TYPE_CHECKING:`、防空图断言）、零 `EventPublisher` 依赖守卫、`_FROZEN_EVENT_COUNT == 56` 守卫、以及 Story Task 0 链路接线断言清单 `W-01`~`W-12` 首列与第 5 列符号逐行双向对账
- [x] 三条异常红线自查零输出（无 `raise ValueError`、无手动 `raise HTTPException`、无继承内置 `Exception`），全仓零 `# noqa` / `# type: ignore` / `# pylint: disable`

---

### AC-9: 开发结束交付物与完成清单最终确认（收尾验收）

**Given** Story 7-5 全部实现任务与测试任务已完成
**When** 运行 `tests/acceptance/test_acceptance_accessibility.py` 收尾验收场景
**Then** `src/` 新增源码与迁移（19 项）、修改既有源码（8 项）、修改既有契约/架构文档（3 项）及测试文件（15 新增 + 3 修改）完成清单逐项核验存在且非空，与 Story `File List` 各分节双向对账一致
**And** `.feature` 全部场景与 `.py` 中 `@scenario` 绑定集合完全相等（`test_feature_scenarios_all_bound` 通过）

**验证标准/Validation Criteria:**
- [x] 源码/迁移/文档清单常量与 Story `File List` 对应三节双向相等（附非空与下限计数守卫）
- [x] 新增测试清单（14 个 `.py` + 1 个 `.feature`）与修改既有测试清单（3 个 `.py`）与 Story `File List` 对应两节双向相等：子进程 `pytest -o addopts=--strict-markers --collect-only -q -p no:cacheprovider` 验证全部 14 个新增 `.py` 文件各自收集用例数 > 0；`.feature` 验证存在且全量绑定；3 个修改既有测试文件验证包含本 Story 专属新增符号标识
- [x] 全量验收场景（含异常路径与收尾场景）100% 绑定并通过

---

## 🏗️ SDD+TDD 融合开发

> ⚠️ **关键约束：** 每个 Task 必须独立完成完整的 TDD 循环（🔴红→🟢绿→🟡变异→🔄重构），禁止将测试编写与代码实现分离到不同 Task。

### SDD 规范定义（Task 0 — 必选前置）

> **执行顺序：** Task 0 必须在所有实现 Task 之前完成。SDD 规范是后续 TDD 测试的输入来源。

#### 领域事件 Schema (Domain Events)
- [x] **本 Story 零新增领域事件**（与 Story 6-7/6-8/6-9/6-10/7-3/7-4 查询/适配面同款范式）：无障碍偏好读写、WCAG 对比度计算、令牌查询与静态 HTML 审计均无跨聚合异步事件订阅方，不虚造无消费者事件
- [x] 保持 `configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 既有 56 条映射零改动（`_FROZEN_EVENT_COUNT = 56`）
- [x] 架构验证测试 `test_arch_accessibility.py` 强制校验新增模块零 `EventPublisher` / `DomainEvent` 依赖

#### 数据模型 (Data Models)
- [x] **单一真源常量（Single Source of Truth）**：
  - 领域层 `src/domain/value_objects/accessibility.py`：`FONT_SCALE_MIN_PERCENT = 100`、`FONT_SCALE_MAX_PERCENT = 200`、`FONT_SCALE_STEP_PERCENT = 10`、`FOCUS_RING_MIN_WIDTH_PX = 2`、`FOCUS_RING_MAX_WIDTH_PX = 6`、`MAX_FLASH_FREQUENCY_HZ = 3`（WCAG 2.3.1）、`MAX_AUDIT_ELEMENT_SNIPPET_CHARS = 120`、`SUPPORTED_THEMES = ("light", "dark", "high-contrast")`、`COLOR_TOKEN_KEYS = ("bg_primary", "bg_surface", "text_primary", "text_body", "text_secondary", "brand_primary", "brand_hover", "focus_ring", "border_ui", "status_success_fg", "status_success_bg", "status_warning_fg", "status_warning_bg", "status_danger_fg", "status_danger_bg", "status_info_fg", "status_info_bg")`、`DUAL_ENCODED_STATUS_CODES = ("healthy", "degraded", "unhealthy", "unavailable", "unknown", "success", "warning", "danger", "info")`、`HTML_AUDIT_RULE_IDS = ("wcag-3.1.1-html-lang", "wcag-2.4.2-page-title", "wcag-1.1.1-img-alt", "wcag-1.3.1-form-label", "wcag-4.1.2-interactive-name", "wcag-1.3.1-heading-order", "wcag-1.3.1-table-headers", "wcag-2.4.7-focus-outline", "wcag-1.4.3-inline-contrast", "wcag-2.4.1-skip-link")`
  - 应用层 `src/application/ports/accessibility.py`：`MAX_CONTRAST_BATCH_PAIRS = 100`、`MAX_HTML_AUDIT_CHARS = 512_000`、`MAX_CLI_HTML_FILE_BYTES = 2 * 1024 * 1024`（对齐网关 `STANDARD` 2 MiB）、`BRAND_COLOR_REQUIRED_KEYS = ("title_color", "header_bg_color", "grid_color", "callout_bg_color", "callout_text_color")`、`UPDATABLE_PREFERENCE_FIELDS = frozenset({"color_vision_mode", "high_contrast", "reduced_motion", "font_scale_percent", "screen_reader_optimized", "keyboard_shortcuts_enabled", "focus_ring_width_px", "cli_no_color"})`
- [x] **值对象** `src/domain/value_objects/accessibility.py`（纯 stdlib，零第三方依赖）：
  - `WcagLevel(str, Enum)`: `AA = "AA"`, `AAA = "AAA"`
  - `ColorVisionMode(str, Enum)`: `STANDARD = "standard"`, `PROTANOPIA = "protanopia"`, `DEUTERANOPIA = "deuteranopia"`, `TRITANOPIA = "tritanopia"`（4 值闭集；对标 CSS Media Queries L5 `prefers-contrast` 与 `high_contrast: bool` 正交建模，杜绝双真源矛盾；3 种色盲枚举后端当前经双重编码保障，前端色板滤波随 OD-1 归 Epic 21/22）
  - `ContrastTarget(str, Enum)`: `NORMAL_TEXT = "normal_text"`, `LARGE_TEXT = "large_text"`, `UI_COMPONENT = "ui_component"`（WCAG 2.1 SC 1.4.11 无独立 AAA 阈值，`UI_COMPONENT` 的 `required_aaa_ratio` 沿用 AA 基线 `3.0`）
  - `StatusTone(str, Enum)`: `SUCCESS = "success"`, `WARNING = "warning"`, `DANGER = "danger"`, `INFO = "info"`, `NEUTRAL = "neutral"`
  - `AuditSeverity(str, Enum)`: `ERROR = "error"`, `WARNING = "warning"`
  - `ColorHex`: `@dataclass(frozen=True)`，`value: str`（先验 `isinstance(v, str)` 再用 `re.fullmatch(r"#[0-9A-Fa-f]{6}", v)` 禁尾随换行，归一为大写；`rgb_tuple() -> tuple[int, int, int]`）
  - `ContrastEvaluation`: `@dataclass(frozen=True)`，`foreground: str`, `background: str`, `ratio: float`（2 位小数展示值）, `exact_ratio: float`（未舍入精确比值）, `target: ContrastTarget`, `passes_aa: bool`, `passes_aaa: bool`, `required_aa_ratio: float`, `required_aaa_ratio: float`
  - `DualEncodedStatus`: `@dataclass(frozen=True)`，`status_code: str`, `tone: StatusTone`, `label_zh: str`, `label_en: str`, `symbol: str`, `aria_role: str`, `aria_live: str`, `foreground: str`, `background: str`, `contrast_ratio: float`（完整 9 态定序定义见下方「9 态双重编码冻结真源表」；静态徽章前端消费时可覆写 `aria_live="off"`）
  - `KeyboardShortcutSpec`: `@dataclass(frozen=True)`，`keys: str`, `action_id: str`, `description_zh: str`, `description_en: str`, `scope: str`（完整 8 项冻结定义见下方「8 项快捷键冻结真源表」）
  - `AccessibilityTokenPalette`: `@dataclass(frozen=True)`，`theme: str`（`light`/`dark`/`high-contrast`）, `wcag_level: WcagLevel`, `colors: Mapping[str, str]`（`__post_init__` 强制包装为 `MappingProxyType(dict(colors))` 保障深度不可变，键集合恒等于 `COLOR_TOKEN_KEYS`）, `focus_ring_color: str`, `focus_ring_width_px: int`（`2`）, `focus_ring_style: str`（`"solid"`）, `font_scale_min_percent: int`（`100`）, `font_scale_max_percent: int`（`200`）, `font_scale_step_percent: int`（`10`）, `reduced_motion_supported: bool`（`True`）, `reduced_motion_policy: str`（`"respect-prefers-reduced-motion"`）, `max_flash_frequency_hz: int`（`3`）, `shortcuts: tuple[KeyboardShortcutSpec, ...]`
  - `HtmlAuditIssue`: `@dataclass(frozen=True)`，`rule_id: str`, `wcag_criterion: str`, `severity: AuditSeverity`, `element: str`（开标签摘要，截断至 `MAX_AUDIT_ELEMENT_SNIPPET_CHARS = 120`）, `message: str`, `remediation: str`
  - `HtmlAuditReport`: `@dataclass(frozen=True)`，`level: WcagLevel`, `passed: bool`, `total_checks: int`, `passed_checks: int`, `pass_rate: float`, `checked_rules: tuple[str, ...]`, `inapplicable_rules: tuple[str, ...]`, `issues: tuple[HtmlAuditIssue, ...]`

**9 态双重编码冻结真源表（定序对齐 `DUAL_ENCODED_STATUS_CODES`；前景/背景取对应色板 token 键，高对比取 `high-contrast` 色板）：**

| `status_code` | `tone` | `label_zh` | `label_en` | `symbol` | `aria_role` | `aria_live` | 前景 / 背景 Token 键 |
|---|---|---|---|---|---|---|---|
| `healthy` | `SUCCESS` | `健康` | `Healthy` | `✓` | `status` | `polite` | `status_success_fg` / `status_success_bg` |
| `degraded` | `WARNING` | `降级` | `Degraded` | `▲` | `status` | `polite` | `status_warning_fg` / `status_warning_bg` |
| `unhealthy` | `DANGER` | `异常` | `Unhealthy` | `✕` | `alert` | `assertive` | `status_danger_fg` / `status_danger_bg` |
| `unavailable` | `DANGER` | `不可用` | `Unavailable` | `⊘` | `alert` | `assertive` | `status_danger_fg` / `status_danger_bg` |
| `unknown` | `NEUTRAL` | `未知` | `Unknown` | `?` | `status` | `polite` | `text_secondary` / `bg_surface` |
| `success` | `SUCCESS` | `成功` | `Success` | `✓` | `status` | `polite` | `status_success_fg` / `status_success_bg` |
| `warning` | `WARNING` | `警告` | `Warning` | `▲` | `status` | `polite` | `status_warning_fg` / `status_warning_bg` |
| `danger` | `DANGER` | `危险` | `Danger` | `✕` | `alert` | `assertive` | `status_danger_fg` / `status_danger_bg` |
| `info` | `INFO` | `提示` | `Info` | `ℹ` | `status` | `polite` | `status_info_fg` / `status_info_bg` |

**8 项快捷键冻结真源表（严格对齐 `prd.md:1967,2014` 与 `ux-design-specification.md:1442,1444`）：**

| `keys` | `action_id` | `description_zh` | `description_en` | `scope` |
|---|---|---|---|---|
| `Ctrl+1` | `navigate.cockpit` | `切换到决策舱页面` | `Switch to Decision Cockpit` | `global` |
| `Ctrl+2` | `navigate.workspace` | `切换到工作台页面` | `Switch to Analysis Workspace` | `global` |
| `Ctrl+3` | `navigate.strategy_map` | `切换到战略地图页面` | `Switch to Strategy Map` | `global` |
| `Esc` | `modal.close` | `关闭当前弹窗或抽屉` | `Close active dialog or drawer` | `global` |
| `ArrowLeft` | `slider.decrement` | `权重滑块向最小方向步进减少` | `Decrease slider value by one step` | `slider` |
| `ArrowRight` | `slider.increment` | `权重滑块向最大方向步进增加` | `Increase slider value by one step` | `slider` |
| `Home` | `slider.min` | `权重滑块跳转至最小值` | `Jump slider to minimum value` | `slider` |
| `End` | `slider.max` | `权重滑块跳转至最大值` | `Jump slider to maximum value` | `slider` |

- [x] **领域实体** `src/domain/entities/accessibility_preference.py`（纯 stdlib，`@dataclass(frozen=True)`，提供 `@classmethod create_default(cls, user_id: UUID, *, now: datetime | None = None)` 与 `with_updates(self, *, color_vision_mode: ... = _UNSET, high_contrast: ... = _UNSET, reduced_motion: ... = _UNSET, font_scale_percent: ... = _UNSET, screen_reader_optimized: ... = _UNSET, keyboard_shortcuts_enabled: ... = _UNSET, focus_ring_width_px: ... = _UNSET, cli_no_color: ... = _UNSET, now: datetime | None = None) -> AccessibilityPreference`；私有 `_UNSET` **必须用私有 `Enum` 单例**[`class _Unset(Enum): VALUE = auto()`，配 `Literal[_Unset.VALUE]`，严禁裸 `object()`]以令 mypy 自动类型缩窄，显式传 `None` 必触发 `EXCEPTION_242`；默认更新时刻复用 `src/domain/value_objects/timestamps.py::utc_now_after(self.updated_at)` 保障连续更新双单调递增）：
  - 字段与不变量：
    | 字段 | 类型 | 默认值 | 不变量守卫（违约抛 `EntityValidationError` `EXCEPTION_242`） |
    |------|------|--------|----------------------------------------------|
    | `user_id` | `UUID` | 必填 | `isinstance(v, UUID)` |
    | `color_vision_mode` | `ColorVisionMode` | `STANDARD` | `isinstance(v, ColorVisionMode)`（4 值闭集，防裸 `str` 穿透 `str, Enum`） |
    | `high_contrast` | `bool` | `False` | `type(v) is bool`（拒绝 `int` 冒充） |
    | `reduced_motion` | `bool` | `False` | `type(v) is bool` |
    | `font_scale_percent` | `int` | `100` | `type(v) is int and 100 <= v <= 200`（允许任意整数如 125/150；`step=10` 仅 UI 建议） |
    | `screen_reader_optimized` | `bool` | `False` | `type(v) is bool` |
    | `keyboard_shortcuts_enabled` | `bool` | `True` | `type(v) is bool` |
    | `focus_ring_width_px` | `int` | `2` | `type(v) is int and 2 <= v <= 6` |
    | `cli_no_color` | `bool` | `False` | `type(v) is bool` |
    | `created_at` | `datetime` | UTC now | `isinstance(v, datetime) and v.tzinfo is not None and v.utcoffset() is not None`，并在 `__post_init__` 经 `v.astimezone(UTC)` 强制归一为 UTC |
    | `updated_at` | `datetime` | UTC now | 同上归一为 UTC，且强校验 `updated_at >= created_at` |
- [x] **应用层 DTO** `src/application/ports/accessibility.py`（全部 `@dataclass(frozen=True)`）：
  - `PreferenceView(preference: AccessibilityPreference, is_default: bool)`
  - `ContrastPairInput(foreground: str, background: str, target: ContrastTarget = ContrastTarget.NORMAL_TEXT, label: str = "")`
  - `ContrastBatchItem(label: str, evaluation: ContrastEvaluation)`
  - `ContrastBatchResult(all_passed_aa: bool, all_passed_aaa: bool, results: tuple[ContrastBatchItem, ...])`
  - `AccessibilityTokensSnapshot(palette: AccessibilityTokenPalette, statuses: tuple[DualEncodedStatus, ...], wcag_standard: str = "WCAG 2.1 AA")`
  - `BrandColorCheckItem(role: str, foreground: str, background: str, evaluation: ContrastEvaluation)`（`role` 固定三值 `("title_color", "header_bg_color", "callout_text_color")`）
  - `BrandColorAuditResult(passed_aa: bool, passed_aaa: bool, checks: tuple[BrandColorCheckItem, ...], grid_advisory: ContrastEvaluation, grid_exemption_note: str)`（`passed_aa`/`passed_aaa` 仅按 3 组文本对聚合，`grid_advisory` 按 `ContrastTarget.UI_COMPONENT` 计算且不参与布尔聚合）
- [x] **PostgreSQL ORM 模型与迁移**：
  - `src/infrastructure/storage/postgresql/models/accessibility_preference.py`：`AccessibilityPreferenceModel(Base)`（继承 `src.infrastructure.storage.postgresql.models.outbox.Base`），`__tablename__ = "accessibility_preferences"`，主键 `user_id`（`SA_UUID`，**无 `users.id` 外键**），三条具名 CHECK 约束（`ck_accessibility_pref_font_scale`、`ck_accessibility_pref_focus_ring`、`ck_accessibility_pref_color_mode` 4 值 `('standard','protanopia','deuteranopia','tritanopia')`），同步导出于 `src/infrastructure/storage/postgresql/models/__init__.py`
  - `deploy/postgresql/alembic/versions/021_accessibility_preferences.py`：`revision = "021"`、`down_revision = "020"`，严格镜像表结构与三条 CHECK 约束，含对称 `downgrade()`

#### 统一端口定义注册与管理 (Port Contract)
- [x] 端口契约定义位于 `src/domain/ports`（R1 基础端口）与 `src/application/ports`（R2 具体应用端口）
- [x] 端口注册中心位于 `src/domain/ports/registry.py`，所有新增端口登记为 `PortSpec`（全部加 `@runtime_checkable`）
- [x] 端口实现仅在 `src/composition_root.py` 统一注册，工厂函数统一落位在 `src/infrastructure/config/accessibility.py`（组合根零私有工厂函数纪律；**参数名必须为 `resolver`** 以匹配 `resolver.py` `spec.impl(resolver=self)` 契约），禁止业务代码直接实例化具体实现
- [x] 端口解析器位于 `src/domain/ports/resolver.py`，API 与 CLI 仅通过抽象端口名解析
- [x] 端口契约门禁位于 `src/domain/ports/contract_gate.py`，端口变更必须通过兼容性检查
- [x] 端口契约测试通过（`tests/contracts/test_port_contract_accessibility.py`）
- [x] 接口命名符合单一职责，禁止同义接口重复定义；禁止在服务文件中本地定义 Protocol / Port 抽象

**本 Story 端口清单（Single Source of Truth）：**

| 端口名 (`name`) | 架构角色 | 契约接口 (`interface`) | 版本 / 兼容策略 | 生命周期 (`lifetime`) | 责任归属 (`owner`) | 实现 / 工厂 (`impl`) | 模块 (`module`) | Tags |
|---|---|---|---|---|---|---|---|---|
| `accessibility_preference_repository` | **R1 领域基础端口** | `src.domain.ports.accessibility_preference_repository.AccessibilityPreferenceRepositoryPort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-accessibility` | `src.infrastructure.config.accessibility.build_accessibility_preference_repository` → `PostgreSQLAccessibilityPreferenceRepository` | `src.infrastructure.storage.postgresql.repository.accessibility_preference_repository` | `("accessibility", "storage", "postgresql")` |
| `html_accessibility_auditor` | **R1 领域基础端口** | `src.domain.ports.html_accessibility_auditor.HtmlAccessibilityAuditorPort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-accessibility` | `src.infrastructure.config.accessibility.build_html_accessibility_auditor` → `BeautifulSoupHtmlAccessibilityAuditor` | `src.infrastructure.accessibility.bs4_html_auditor` | `("accessibility", "wcag", "html-audit")` |
| `accessibility_service` | **R2 具体应用端口**（组合注入上述两项 R1 端口 + `WcagComplianceService`） | `src.application.ports.accessibility.AccessibilityServicePort` | `v1.0.0` / `()` | `Lifetime.SINGLETON` | `interfaces-accessibility` | `src.infrastructure.config.accessibility.build_accessibility_service` → `AccessibilityService` | `src.application.services.accessibility_service` | `("accessibility", "wcag", "application")` |

> **端口设计注记**：
> 1. **R1/R2/R3/R4 严格分层**：`accessibility_preference_repository` 与 `html_accessibility_auditor` 为 R1 领域基础端口（零外部依赖，屏蔽 PG 与 BeautifulSoup 技术细节，支持未来替换为其他仓储或异步 `axe-core`/Playwright 审计实现）；`accessibility_service` 为 R2 具体应用端口，通过构造注入组合两个 R1 端口；`src/infrastructure/` 提供 R3 实现与工厂；`src/interfaces/adapters/accessibility_adapter.py`、`src/interfaces/api/accessibility.py`、`src/interfaces/cli/` 承担 R4 适配。
> 2. **既有端口零破坏**：既有 PDF 渲染端口 `pdf_renderer`（协议 `src.application.ports.pdf_report.PdfRendererPort`）签名不变，仅在 `ReportLabPdfRenderer` 实现内部启用 `lang="zh-CN"` 与 `displayDocTitle=True`，不触发既有端口版本升级或契约变更。

**核心类与端口方法契约表（Task 0 冻结）：**

| 所属组件 | 方法签名 | 同步/异步 | 返回类型与关键语义 | 抛出领域异常 |
|---|---|---|---|---|
| `WcagComplianceService` | `relative_luminance(color: str \| ColorHex)` | 同步 | `float`（W3C 2.1 `0.04045` 线性化，区间 `[0.0, 1.0]`） | `EntityValidationError(242)` |
| `WcagComplianceService` | `evaluate_contrast(foreground: str \| ColorHex, background: str \| ColorHex, target: ContrastTarget = NORMAL_TEXT)` | 同步 | `ContrastEvaluation`（校验 `isinstance(target, ContrastTarget)`，未舍入 `exact_ratio` 判定，`ratio` 留 2 位小数） | `EntityValidationError(242)` |
| `WcagComplianceService` | `get_token_palette(theme: str = "light")` | 同步 | `AccessibilityTokenPalette`（严格小写匹配 `SUPPORTED_THEMES`：`light`/`dark`/`high-contrast`） | `ValidationError(201)` |
| `WcagComplianceService` | `encode_status(status_code: str, *, high_contrast: bool = False, theme: str \| None = None)` | 同步 | `DualEncodedStatus`（入参 `strip().lower()` 后查 9 态真源表，未知码统一兜底 `unknown`；`theme` 非 `None` 时取对应色板，缺省保持 `high_contrast`→`high-contrast`/`light` 向后兼容；`contrast_ratio` 取 `evaluation.ratio` 2 位小数） | `ValidationError(201)`（仅当显式传非法 `theme`） |
| `WcagComplianceService` | `list_status_catalog(*, high_contrast: bool = False, theme: str \| None = None)` | 同步 | `tuple[DualEncodedStatus, ...]`（9 种标准状态定序元组，支持 `theme` 透传对齐 `light`/`dark`/`high-contrast`） | `ValidationError(201)`（仅当显式传非法 `theme`） |
| `AccessibilityPreferenceRepositoryPort` | `get_by_user_id(user_id: UUID)` | `async` | `AccessibilityPreference \| None`（未配置返回 `None`；查询加 `.execution_options(populate_existing=True)`） | `StorageError(103)` |
| `AccessibilityPreferenceRepositoryPort` | `upsert(preference: AccessibilityPreference)` | `async` | `AccessibilityPreference`（`pg_insert(Model)...on_conflict_do_update(...不含 created_at，updated_at 使用原子 func.greatest(created_at, updated_at, excluded.updated_at)...).returning(Model).execution_options(populate_existing=True)` → `self._to_entity(scalar_one())`；`populate_existing=True` 已原地全列刷新 Identity Map，严禁再调 `expire_all`/`expire(row)`） | `StorageError(103)` |
| `AccessibilityPreferenceRepositoryPort` | `delete_by_user_id(user_id: UUID)` | `async` | `bool`（`True`=命中删除，`False`=原本不存在；使用 `.returning(Model.user_id).execution_options(synchronize_session="fetch")` 按主键精确驱逐 Identity Map 不影响其他表实体） | `StorageError(103)` |
| `HtmlAccessibilityAuditorPort` | `audit(html: str, *, level: WcagLevel = WcagLevel.AA)` | `async` | `HtmlAuditReport`（10 规则 EARL 三态计分，异步签名兼容未来 Playwright/`axe-core`） | 无（入参长度/空串由应用服务守卫） |
| `AccessibilityServicePort` | `get_preferences(user_id: UUID)` | `async` | `PreferenceView`（入口前置校验 `isinstance(user_id, UUID)`；未落库返回当次 UTC `now` 且 `created_at == updated_at` 的默认实例 + `is_default=True`，零写库） | `EntityValidationError(242)` / `StorageError(103)` |
| `AccessibilityServicePort` | `update_preferences(user_id: UUID, updates: Mapping[str, Any])` | `async` | `PreferenceView`（入口前置校验 `isinstance(user_id, UUID)`；服务层 201 守卫：`Mapping` 且键全 `str`、非空、全部键 `⊆ UPDATABLE_PREFERENCE_FIELDS`、无 `None` 值；领域层 242 守卫：不做裸 `str` 强转，`color_vision_mode` 裸 `str`/数值越界/非 bool 交实体 `with_updates` 抛 `EntityValidationError(242)`；恒视为显式保存意图，即使等值亦落库置 `is_default=False`、保留 `created_at` 经 `utc_now_after(self.updated_at)` 刷新 `updated_at`；并发双写采用全行 read-merge-upsert LWW 幂等语义 + DB 原子 `GREATEST` 守卫） | `ValidationError(201)` / `EntityValidationError(242)` / `StorageError(103)` |
| `AccessibilityServicePort` | `reset_preferences(user_id: UUID)` | `async` | `PreferenceView`（入口前置校验 `isinstance(user_id, UUID)`；幂等删除并返回当次 UTC `now` 默认实例 + `is_default=True`） | `EntityValidationError(242)` / `StorageError(103)` |
| `AccessibilityServicePort` | `get_tokens(theme: str = "light")` | 同步 | `AccessibilityTokensSnapshot`（严格小写匹配 `SUPPORTED_THEMES`，返回对应色板 + 透传 `theme=theme` 的 9 态双重编码目录，`light`/`dark`/`high-contrast` 三套视觉统一且全 ≥4.5:1） | `ValidationError(201)` |
| `AccessibilityServicePort` | `validate_contrast_batch(pairs: Sequence[ContrastPairInput])` | 同步 | `ContrastBatchResult`（`1 <= len(pairs) <= MAX_CONTRAST_BATCH_PAIRS`） | `ValidationError(201)` / `EntityValidationError(242)` |
| `AccessibilityServicePort` | `audit_brand_colors(colors: Mapping[str, str])` | 同步 | `BrandColorAuditResult`（校验键集合 `== set(BRAND_COLOR_REQUIRED_KEYS)` 缺键或多余键均抛 201；3 组文本 AA/AAA + `grid_color` 按 `UI_COMPONENT` 信息提示；纯映射入参不强耦合 `brand_template` 模块） | `ValidationError(201)` / `EntityValidationError(242)` |
| `AccessibilityServicePort` | `audit_html(html: str, *, level: WcagLevel = WcagLevel.AA)` | `async` | `HtmlAuditReport`（守卫非空非全空白且 `len(html) <= MAX_HTML_AUDIT_CHARS`） | `ValidationError(201)` |
| `AccessibilityAdapter` | `encode_status(status_code: str, *, high_contrast: bool = False, theme: str \| None = None)` | 同步 | `DualEncodedStatus`（函数体内延迟导入并委派 `WcagComplianceService.encode_status`，透传 `theme`，模块顶层纯 stdlib） | `ValidationError(201)`（仅当显式传非法 `theme`） |
| `AccessibilityAdapter` | `format_error_for_screen_reader(error_payload: Mapping[str, Any])` | 同步 | `dict[str, Any]`（保留原 `error`/`request_id`，增 `role="alert"`、`aria_live="assertive"`、`announcement`、`field_errors: tuple[dict[str, str], ...]`[每项固定 `{"field", "message"}`]——四级链：① `context.validation_errors` → ② `context.errors`[`loc` 用 `".".join(map(str, loc))`] → ③ 顶层 `context.field`[取 `reason` 或组合 `entity`/`value`，无则回退顶层 `error.message`] → ④ 空元组兜底） | 无 |
| `AccessibilityAdapter` | `format_cli_accessible(payload: Any, *, screen_reader: bool = True, no_color: bool = True)` | 同步 | `str`（显式排除 `str`/`bytes`/`bytearray`/`memoryview` 防按元素遍历，字节类用 UTF-8 `errors="replace"` 解码；`None`/空串/纯 ANSI 键值/空容器均渲染「无」；活动祖先集防循环引用 + 独立 `depth` 64 层上限防栈溢出；`screen_reader=True` 加「第 N 项」语义前缀、`False` 仅平铺键值；`no_color=True` 剥除 ANSI、`False` 保留原色码） | 无 |
| `AccessibilityAdapter` | `strip_ansi(text: str)` / `is_no_color_enabled(env: Mapping[str, str] \| None = None)` | 同步 | `str` / `bool`（`bool((env if env is not None else os.environ).get("NO_COLOR"))`：任意非空串含 `"0"`/`"false"` 返回 `True`，仅未设或 `""` 返回 `False`） | 无 |

#### 端口契约清单执行约束（强制）
- [x] 本模板中的端口清单是唯一事实源（Single Source of Truth）
- [x] 禁止新增未登记端口，禁止语义重复端口，禁止未同步更新 registry / resolver / contract test
- [x] 每个端口必须同时具备 contract、registry、resolver、contract test、owner、version
- [x] 未通过 Contract Gate 的端口变更不得进入实现 Task

#### 领域异常契约 (Domain Exception Contract)

> **原则**：异常是领域契约的一部分。本 Story 遵循 Story 7-4 确立的「**零新码优先、精准复用既有标准异常**」策略：全部错误场景均语义无损地复用 `src/domain/exceptions/` 既有异常类，**不新增异常码**（若未来演进确需独立无障碍领域异常，预留独立子域码段为 `"accessibility": (510, 519)`，位于 `gateway: (500, 509)` 之后，不侵占任何既有预留段）。
> **禁止 `raise ValueError` / 手动 `raise HTTPException` / 继承内置 `Exception`**：提交前三条 grep 自查必须零输出。详见 [`sisys-uni-exception-design.md`](../../../docs/architecture/sisys-uni-exception-design.md)。

**本 Story 复用领域异常全景契约表（无双码冲突，父类逐项核实源码）：**

| 异常类 | Error Code | 直接父类（继承链） | HTTP 状态码 | 触发场景 | `context` 必填字段 |
|---|---|---|---|---|---|
| `EntityValidationError` | `EXCEPTION_242` | `ValidationError`（→ `BusinessException`） | `400` | `ColorHex` 非法 6 位 hex；`font_scale_percent` ∉ [100, 200]；`focus_ring_width_px` ∉ [2, 6]；非法 4 值 `ColorVisionMode`；非法布尔类型；naive `datetime` | `{"entity": "...", "field": "...", "value": "..."}` |
| `ValidationError` | `EXCEPTION_201` | `BusinessException` | `400` | 非法 `theme`；PUT 空对象 `{}` 或显式传 `null`；空/空白/超长 HTML（>512,000 字符）；对比度校验 `pairs` 与 `brand_colors` 皆空/同传冲突/超批上限（>100 对）/缺白标色键或含多余未知白标色键；CLI 审计文件超 2 MiB 或非 UTF-8 编码；未知 CLI 输出格式 | `{"field": "...", "reason": "..."}` |
| `NotFoundError` | `EXCEPTION_202` | `BusinessException` | `404`（CLI exit 1） | CLI `audit-html --file` 指定路径不存在、为目录或非普通文件（对齐 `document_controller.py` 既定先例） | `{"resource": "html_file", "identifier": "..."}` |
| `PermissionDeniedError` | `EXCEPTION_204` | `BusinessException` | `403`（CLI exit 1） | CLI `audit-html --file` 对本地 HTML 文件无读权限（`PermissionError` 映射，仅限本地文件权限场景，与网关注入 `503` 严格隔离） | `{"resource": "html_file", "identifier": "..."}` |
| `AuthenticationError` | `EXCEPTION_205` | `BusinessException` | `401` | 缺失/无效/过期 Bearer Token 访问 `/api/v1/accessibility/*`（认证守卫与网关统一抛出，附 `WWW-Authenticate: Bearer`） | 由 `auth_context`/`api_gateway` 统一填充 |
| `GatewayInjectionDetectedError` | `EXCEPTION_503` | `GatewayError`（→ `BusinessException`） | `403` | 路径/查询串/请求头命中高置信注入特征（如带有效 Token 请求 `?theme=<script>alert(1)</script>`，由 `ApiGatewayMiddleware` 拦截） | `{"stage": "injection_detection"}`（网关固定） |
| `StorageError` | `EXCEPTION_103` | `SystemException` | `500` | `PostgreSQLAccessibilityPreferenceRepository` 底层 `(SQLAlchemyError, OSError)` 数据库读写/连接故障包装（不泄漏 SQL/堆栈细节） | `{"operation": "get\|upsert\|delete", "table": "accessibility_preferences"}` |

- [x] 归属模块与基类 — 确认全部异常场景精准复用上表 7 类标准领域异常，无任何 `raise ValueError` / 手动 `raise HTTPException` / 继承内置 `Exception`
- [x] 唯一编码分配 — 零新码策略，无需改动 `_code_ranges.py`；运行既有异常测试确保无回归
- [x] 消息安全性审查 — 所有错误消息面向调用方与屏幕阅读器清晰可读，不泄露 SQL、连接串或内部堆栈
- [x] 存量异常处理器修复（用户裁定 3c） — `src/interfaces/api/exception_handlers.py`：
  - 提取 `_extract_request_id(request)` 统一 4 处理器：显式判 `None`、执行 `str().strip()` 归一并拒绝 `\r`/`\n` 与非 ASCII（`not text.isascii()` 时回退 `"unknown"`），防止非 `str`/非 latin-1 触发 Starlette `MutableHeaders` `TypeError`/`UnicodeEncodeError` 或 CRLF 头注入
  - `_handle_pydantic_error`（422）使用 `json.loads(exc.json())` 安全序列化含不可序列化 `ctx.error` 的 Pydantic v2 校验异常（含非 UTF-8 `bytes` 时回退 `exc.json(include_input=False)`），并补充 `headers={"X-Error-Code": "EXCEPTION_201"}`
  - `_handle_unexpected_error`（500）补齐 `"context": {}`、`"request_id": request_id` 与响应头 `headers={"X-Error-Code": "EXCEPTION_999", "X-Request-ID": request_id}`，与 `DomainErrorResponse`（`required: [error, request_id]`、`DomainErrorDetail.required: [code, message, context]`）100% 契约闭合
- [x] 测试覆盖 — 全部通过：
  - `poetry run pytest tests/unit/domain/exceptions/ -v`
  - `poetry run pytest tests/unit/interfaces/api/test_exception_handlers.py -v`
- [x] BDD 验收场景 — 异常路径分两类覆盖：真实 `create_app()` 业务端点覆盖 401（未认证 `EXCEPTION_205`）、400（参数/不变量违约 `EXCEPTION_201`/`EXCEPTION_242`）、403（带有效 Token + `?theme=<script>alert(1)</script>` 触发网关 `EXCEPTION_503`）；422（`PydanticValidationError` 含 `X-Error-Code: EXCEPTION_201`）与 500（未预期异常含 `request_id`、`error.context={}`、`X-Request-ID`；**客户端必须传 `ASGITransport(app=probe_app, raise_app_exceptions=False)` 防止 `ServerErrorMiddleware` 重抛中断测试**）通过独立最小真实 `FastAPI` + `ExceptionContextMiddleware` + `register_exception_handlers(app)` 探针路由（零 mock）及 `test_exception_handlers.py`（W-07）双重承载

#### API 契约 (API Contract)
- [x] OpenAPI 3.1 契约定义更新于 `docs/api/openapi.yaml`：因 `servers[0].url` 已含 `/api/v1`，**规范内 `paths:` 键不含 `/api/v1` 前缀**（登记 `/accessibility/preferences`、`/accessibility/tokens`、`/accessibility/validate/contrast`、`/accessibility/validate/html` 共 4 路径 6 operation）；**不新增顶层 `tags:` 块**（与全文结构一致，仅在各 operation 写 `tags: [accessibility]`）；安全方案统一声明 `security: [{OAuth2: []}]`；**严格禁 `nullable: true`**；400/401/403/413 错误响应均为**内联 response 对象**，仅 `content.application/json.schema` 引用 `#/components/schemas/DomainErrorResponse`，严禁在操作级使用 `$ref: '#/components/responses/...'`
- [x] API 契约测试通过（`tests/contracts/test_api_contract_accessibility.py`，含 `openapi-spec-validator`、按 `"/api/v1" + yaml_path` 映射执行 `openapi.yaml` ↔ `create_app().openapi()` 递归结构 + `description` 双向对账，以及对账器正负内存样本自检）
- [x] API 版本管理与首版兼容性口径：挂 `/api/v1/accessibility/*`，不触碰 7-4 契约测试硬锁的 `/api/v1/system` 三端点集合；本 Story 为 `v1.0.0` 首版发布，向后兼容性以「既有全仓端点零回归」承载，跨版本演化兼容归 Story 7.6
- [x] 同步更新 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS`（新增 6 条受保护操作）；全部 6 端点走既有网关 `default` 规则（不改 `src/domain/services/gateway_route_policy.py` 11+1 具名规则表，且端点不调用 admin 角色判定保持 `test_arch_api_gateway.py` 零漂移）

**REST API 端点清单（6 端点，4 条 OpenAPI 路径）：**

| 方法 | 运行时路径（OpenAPI 键去 `/api/v1`） | `operationId` | 认证/权限 | 请求体 / 查询参数 | 成功响应（200） | 错误响应 |
|---|---|---|---|---|---|---|
| `GET` | `/api/v1/accessibility/preferences` | `getAccessibilityPreferences` | Bearer 认证（隔离本人） | 无 | `AccessibilityPreferenceResponse`（未落库 `is_default=true`） | `401`, `403` |
| `PUT` | `/api/v1/accessibility/preferences` | `updateAccessibilityPreferences` | Bearer 认证（隔离本人） | `UpdateAccessibilityPreferenceRequest`（路由层检 `model_fields_set`：空 `{}` 或显式传 `null` 抛领域 `ValidationError` 返回 400 `EXCEPTION_201`；提取更新字典**必须用默认 `mode="python"` 或 `getattr`，严禁 `model_dump(mode="json")`** 以保持 `ColorVisionMode` 枚举实例） | `AccessibilityPreferenceResponse`（`is_default=false`） | `400`, `401`, `403` |
| `DELETE` | `/api/v1/accessibility/preferences` | `resetAccessibilityPreferences` | Bearer 认证（隔离本人） | 无 | `AccessibilityPreferenceResponse`（恢复默认态，`is_default=true`） | `401`, `403` |
| `GET` | `/api/v1/accessibility/tokens` | `getAccessibilityTokens` | Bearer 认证 | `?theme=light\|dark\|high-contrast`（默认 `light`） | `AccessibilityTokensResponse` | `400`, `401`, `403` |
| `POST` | `/api/v1/accessibility/validate/contrast` | `validateAccessibilityContrast` | Bearer 认证 | `ContrastValidationRequest`（`pairs` 1~100 组 或 `brand_colors` 5 键映射，二选一必填） | `ContrastValidationResponse` | `400`, `401`, `403` |
| `POST` | `/api/v1/accessibility/validate/html` | `validateAccessibilityHtml` | Bearer 认证 | `HtmlAccessibilityAuditRequest`（`html`: 1~512000 字符，`level`: `AA\|AAA` 默认 `AA`） | `HtmlAccessibilityAuditResponse` | `400`, `401`, `403`, `413` |

**REST API 请求/响应核心字段契约（Pydantic 2，UTC aware `datetime` 经实体归一后统一序列化为 `Z` 结尾 ISO 8601）：**
- **请求模型通用守卫（四原则，防抢跑与宽容强转）**：① 全部 **4 个请求侧模型**（含嵌套子模型 `ContrastPairSchema`）配置 `model_config = ConfigDict(extra="forbid")`（OpenAPI 3.1 同步 `additionalProperties: false`）；② 布尔/整数/字符串字段采用字段级 `StrictBool`/`StrictInt`/`StrictStr`，**严禁模型级 `ConfigDict(strict=True)`**（实测 FastAPI 先 `json.loads` 再 `model_validate(dict)` 会误杀合法 JSON 字符串枚举）；③ 请求模型**严禁**加 `ge`/`le`/`min_length`/`max_length`，值域/批上限/字符长度校验单一落位领域实体与 `AccessibilityService`（避免抢跑使越界数值从 `EXCEPTION_242` 漂移为 `EXCEPTION_201`）；④ 错误码归属清晰：类型错/未知键/非法枚举值（含 `?theme=LIGHT` 大写）由 `RequestValidationError` 返回 400 `EXCEPTION_201`（`validation_errors`）；空 `{}`/显式 `null`/互斥冲突/超批/超长由路由或服务抛领域 `ValidationError` 返回 400 `EXCEPTION_201`（`{field, reason}`）；合法类型下的数值越界由实体抛 `EntityValidationError` 返回 400 `EXCEPTION_242`（`{entity, field, value}`）。注：FastAPI `0.111.1` 生成 OpenAPI 时会自动剥离 `"default": null`，且全可选模型无顶层 `"required"` 键。
- `AccessibilityPreferenceResponse`：`user_id: UUID`, `color_vision_mode: ColorVisionMode`, `high_contrast: bool`, `reduced_motion: bool`, `font_scale_percent: int`, `screen_reader_optimized: bool`, `keyboard_shortcuts_enabled: bool`, `focus_ring_width_px: int`, `cli_no_color: bool`, `is_default: bool`, `created_at: datetime`, `updated_at: datetime`
- `UpdateAccessibilityPreferenceRequest`：`ConfigDict(extra="forbid")`，8 个可变偏好字段（`color_vision_mode: ColorVisionMode | None = None`、5 个 `StrictBool | None = None`、2 个 `StrictInt | None = None`；OpenAPI 3.1 与运行时 `anyOf: [{type: ...}, {type: null}]` 对齐，字段 `description` 显式标注「省略表示不修改，显式传 null 返回 400 EXCEPTION_201」）
- `AccessibilityTokensResponse`：`wcag_standard: str`, `theme: str`, `wcag_level: WcagLevel`, `colors: dict[str, str]`, `focus_ring: FocusRingSchema{color, width_px, style}`, `font_scale: FontScaleSchema{min_percent, max_percent, step_percent}`, `reduced_motion_supported: bool`, `reduced_motion_policy: str`, `max_flash_frequency_hz: int`, `shortcuts: list[KeyboardShortcutSchema]`, `statuses: list[DualEncodedStatusSchema]`（由路由层从 `AccessibilityTokensSnapshot` 显式组装嵌套 `FocusRingSchema`/`FontScaleSchema`，不可直接 `from_attributes=True` 摊平映射）
- `ContrastValidationRequest`：`ConfigDict(extra="forbid")`，`pairs: list[ContrastPairSchema] | None = None`（`ContrastPairSchema` 同配 `ConfigDict(extra="forbid")`：`{label: StrictStr = "", foreground: StrictStr, background: StrictStr, target: ContrastTarget = NORMAL_TEXT}`）, `brand_colors: dict[StrictStr, StrictStr] | None = None`（路由/服务层强制以 `is not None` 判定二选一互斥，禁止 falsy 吞空字典 `{}`；皆空或同传均抛 `ValidationError` `EXCEPTION_201`）
- `ContrastValidationResponse`：`all_passed_aa: bool`, `all_passed_aaa: bool`, `results: list[ContrastEvaluationItemSchema]`（嵌套结构 `{label: str, evaluation: ContrastEvaluationSchema}`，其中 `ContrastEvaluationSchema` 含 `ContrastEvaluation` 全部 9 字段；白标模式将 `BrandColorCheckItem.role` 映射至 `label`，`all_passed_aa`/`all_passed_aaa` 仅按 3 组文本对聚合不含 `grid_advisory`）, `grid_advisory: ContrastEvaluationSchema | None = None`, `grid_exemption_note: str | None = None`（仅白标校验时填充）
- `HtmlAccessibilityAuditRequest`：`ConfigDict(extra="forbid")`，`html: StrictStr`, `level: WcagLevel = WcagLevel.AA`（两级防线分工：网关 `STANDARD` 档拦截 >2 MiB 原始请求体返回 `413 EXCEPTION_504`；应用服务拦截空/全空白或 >`512_000` 字符返回 `400 EXCEPTION_201`）
- `HtmlAccessibilityAuditResponse`：`level: WcagLevel`, `passed: bool`, `total_checks: int`, `passed_checks: int`, `pass_rate: float`, `checked_rules: list[str]`, `inapplicable_rules: list[str]`, `issues: list[HtmlAuditIssueSchema]`

#### CLI 契约 (CLI Contract — `sisys accessibility`)
- [x] 三条查询/诊断命令统一走 `src/interfaces/cli/controllers/base.py::execute_command(ctx, resolve, real_runner)`，控制器模块定义静态常量 `PORT_NAME = "accessibility_service"`；**3 条命令签名均须显式声明完整 6 项共享选项**（`yes: _params.YesOption = False`、`cost_budget: _params.CostBudgetOption = None`、`session: _params.SessionOption = ""`、`dry_run: _params.DryRunOption = False`、`mock: _params.MockOption = False`、`fmt: _params.FormatOption = _params.OutputFormat.TABLE`），其中 `cost_budget` 在 `accessibility_controller.py` 中经 `_parse_cost_budget()` 包装 `to_decimal()`（捕获 `InvalidOperation` 并拒绝 `not val.is_finite() or val < 0` 统一抛 `ValidationError(201)`；`0` 放行，不改动 `base.py`）、`session` 经 `ensure_session()` 补全，与 Story 7-1/7-4 短路优先级（`--yes`+`--cost-budget` 守卫 → `--dry-run` → `--mock` → `real_runner`）100% 一致；对齐 Story 7-4 `system_controller.py` 先例：`--format json` 与 `--format accessible` 保留完整结构，`--format table`/`pretty` 下对 `tokens` 与 `audit-html` 输出面向终端的扁平摘要（空列表以 `"-"` 占位，杜绝 2041 字符 Python repr 炸屏）
- [x] **`audit-html` 文件校验落位与原子有界安全守卫**：因 `audit-html` 为只读诊断命令，文件存在性/体量/编码检查显式**落位于 `real_runner` 内**（使 `--dry-run` 与 `--mock` 零磁盘 IO 短路预览，与写命令 `document upload` 前置校验显式区分）；进入 `real_runner` 后前置拦截空路径或含 NUL 字节（`not file_path or "\x00" in file_path` → `ValidationError(201)`），再通过 `os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))` + `os.fstat(fd)` 验 `stat.S_ISREG(st.st_mode)` + `os.fdopen(fd, "rb")` 消除 FIFO 阻塞与 TOCTOU：① `FileNotFoundError`/`IsADirectoryError` 或 `not stat.S_ISREG(fstat.st_mode)`（先 `os.close(fd)`）→ `NotFoundError(202)`；`PermissionError` → `PermissionDeniedError(204)`；其他 `OSError` → `ValidationError(201)`；② `fstat.st_size > MAX_CLI_HTML_FILE_BYTES (2 MiB)` 与有界读 `fh.read(MAX_CLI_HTML_FILE_BYTES + 1)` 超限 → `ValidationError(201)`（彻底杜绝并发追加 OOM）；③ UTF-8 解码失败（`UnicodeDecodeError`）→ `ValidationError(201)`；3 条命令签名统一返回 `-> int` 并对齐全仓 `CommandContext.command = "accessibility <subcmd>"` 口径
- [x] **参数归一与退出码冻结**：控制器对 `--theme`/`--target` 执行 `.strip().lower()`、对 `--level` 执行 `.strip().upper()`，非法值显式查白名单抛 `ValidationError(201)`（严禁裸调 `ContrastTarget(target)`/`WcagLevel(level)` 泄漏内置 `ValueError`）；三条命令均为查询/诊断态，正常执行（含 `passes_aa=False` 或 `passed=False`）退出码恒为 `0`，结论经 `passes_aa`/`passed` 与双重编码字段 `verdict`（`"[通过] PASS"` / `"[未通过] FAIL"`）表达；`DomainError` 向上冒泡由 `main_cli.main()` 统一映射 stderr + exit 1（`CliRunner` 单测断言 `result.exit_code == 1` 与 `isinstance(result.exception, ...)`）

| 命令 | 选项与默认值 | 共享选项（6 项全声明） | 正常输出核心字段 |
|---|---|---|---|
| `sisys accessibility tokens` | `--theme TEXT`（默认 `"light"`，壳层 `.strip().lower()` 归一） | `--yes` / `--cost-budget` / `--session` / `--dry-run` / `--mock` / `--format`（默认 `table`） | `wcag_standard`, `theme`, `wcag_level`, `colors`, `focus_ring`, `font_scale`, `reduced_motion_supported`, `reduced_motion_policy`, `max_flash_frequency_hz`, `shortcuts`, `statuses` |
| `sisys accessibility check-contrast` | `--fg TEXT`（必填）, `--bg TEXT`（必填）, `--target TEXT`（默认 `"normal_text"`，忽略大小写） | 同上 | `foreground`, `background`, `target`, `ratio`, `passes_aa`, `passes_aaa`, `required_aa_ratio`, `required_aaa_ratio`, `verdict`（`[通过] PASS` / `[未通过] FAIL`） |
| `sisys accessibility audit-html` | `--file PATH`（必填，不设 `exists=True`，校验在 `real_runner`）, `--level TEXT`（默认 `"AA"`，忽略大小写） | 同上 | `file`, `level`, `passed`, `verdict`, `total_checks`, `passed_checks`, `pass_rate`, `checked_rules`, `inapplicable_rules`, `issue_count`, `issues` |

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
- [x] 功能测试文件：`tests/acceptance/test_acceptance_accessibility.feature`（首行 `# language: zh-CN`，按 AC-1~AC-9 分段加 73 位等号横幅，严格参考 `tests/acceptance/test_acceptance_postgresql_relational_layer.feature` 与 `tests/acceptance/test_acceptance_health_dashboard.feature`）
- [x] 步骤实现文件：`tests/acceptance/test_acceptance_accessibility.py`（显式 `@scenario` 绑定 + 末尾 `test_feature_scenarios_all_bound()` 双向对账，文件级标 `pytest.mark.xdist_group("accessibility-acceptance")`，严禁 `scenarios()`，严禁 `unittest.mock`）
- [x] 业务方评审通过（2026-12-14 用户确认收敛并同意流转 `done`）
- [x] 所有场景覆盖（Happy Path + Edge Cases + 异常路径 + 收尾清单双向对账）

**BDD 步骤实现约束：**
- 步骤函数使用文件级共享事件循环 `_shared_loop().run_until_complete()` 运行 async 测试（避免跨场景 `Event loop is closed`）
- **取消全局 `Background` 探活与迁移（防 17 条零外部 IO 场景被连坐 skip）**：文件级 `pytestmark` 仅挂 `pytest.mark.xdist_group("accessibility-acceptance")`，`@pytest.mark.database` 与 `@pytest.mark.redis` 按场景精准标在对应 `@scenario` 函数上；拆分为两条独立按需 `Given` 步骤——① **PG 探活 + Alembic 迁移兜底**（仅 `S-10`/`S-12`/`S-15`/`S-21` 引用，失败回退 `Base.metadata.create_all`）；② **Redis 探活**（仅 `S-12`~`S-15`/`S-21` 引用），任一所需服务不可达时动态 `pytest.skip(...)`（禁止 `@pytest.mark.skip` 写死）
- **定向 16 端口隔离与 `asyncio.run()` 事件循环复位（禁全量 `clear_singleton()` / `clear_scoped()`）**：冻结 `_ACCESSIBILITY_ISOLATED_PORTS`（16 个受 env/连接池/计数影响的 SINGLETON：`redis_connection_manager`, `redis_client`, `redis_adapter`, `rate_limiter`, `token_blacklist`, `auth_service`, `api_security_service`, `injection_detector`, `postgresql_connection_manager`, `postgresql_async_engine`, `session_factory`, `accessibility_preference_repository`, `accessibility_service`, `html_accessibility_auditor`, `exception_metrics`, `metrics`），进入场景前暂存原实例并从 `resolver._instances` 弹出（严禁关闭既有旧池以保护 `outbox_repo`、6 个事件处理器与 `event_listener`）；teardown 对本场景新建的连接池（`cur is not saved`，含 `S-16` 未建连新建池——纯内存零网络 IO）统一执行 `close()/dispose()` 并精确恢复原映射；集成夹具在无前置异常时双向断言 `set(instances.keys()) == before_keys`；CLI 场景（`S-17`~`S-19`）零连接池零 env 变更，仅在 `finally` 显式 `asyncio.set_event_loop(_shared_loop())` 恢复被 `asyncio.run()` 置 `None` 的主线程事件循环
- **`create_app()` 前置 `JWT_SECRET_KEY` 兜底与双层限流键清理**：因 `api_app.py:124` 在 `create_app()` 装配期即急切 `resolve("auth_service")` 校验 `JWT_SECRET_KEY`（≥32 字符），**所有调用 `create_app()` 的场景（含无 Token 的 `S-14` 与 403 的 `S-16`）必须在 `create_app()` 前置夹具按固定顺序执行**：`monkeypatch.setenv("JWT_SECRET_KEY", ...)`（密钥缺失或不足 32 位时注入，行尾加 `# pragma: allowlist secret`）→ 定向弹出 16 端口 → `create_app()` → 需要 Token 时用 `JWTService(load_auth_config())` 签发；HTTP 验收使用 `httpx.AsyncClient(transport=ASGITransport(app=app, client=(fresh_peer, 40000)), base_url="http://testserver")`，每场景分配独立 `_fresh_peer()` 与随机 `user_id`，并在 teardown **经 `build_key("gateway_ratelimit", f"{tier}:{identity}")`（实际键带 `sisys:gateway_ratelimit:` 前缀，严禁删裸 `ip:<peer>` 串）**清理 `ip:<peer>`（含 401 `S-14`）与 `user:<user_id>` 双层 Redis 限流键及定向删除该 `user_id` 偏好行（`S-16` 零外部 IO 不登记 Redis 清理）
- 同一中文文本可能需要同时支持 given/when 装饰器；不要使用 `@pytest.mark.asyncio`（会导致 context 数据丢失）
- CLI 验收场景严禁调用 `main_cli.main()`（规避 `7-4-DF1` `.env` 污染），统一经 `create_cli_app(resolve)` + `CliRunner` 执行
- **Edge Cases 必须包含异常路径** — 真实 `create_app()` 业务端点覆盖 401（未认证 `EXCEPTION_205`）、400（参数与不变量违约 `EXCEPTION_201`/`EXCEPTION_242`）、403（带有效 Bearer Token 请求 `?theme=<script>alert(1)</script>` 触发网关 `EXCEPTION_503`）；422（`PydanticValidationError` 含 `X-Error-Code: EXCEPTION_201`）与 500（未预期异常含 `request_id`、`error.context={}`、`X-Request-ID`；**客户端必须显式设 `ASGITransport(app=probe_app, raise_app_exceptions=False)`**）通过独立最小真实 `FastAPI` + `ExceptionContextMiddleware` + `register_exception_handlers(app)` 探针路由（零 mock）验证，逐项断言 `error.code` + `error.message` + `error.context` + `request_id` + `X-Error-Code`

#### 链路接线断言清单（Task 0 必选交付）

> Epic 4 回顾行动项 7.1-1 + Story 7-4 审查强化要求：每行唯一编号 `W-01`~`W-12`，`tests/unit/architecture/test_arch_accessibility.py` 对本表首列编号与第 5 列承载文件/符号做**逐行显式双向对账**（适配 5 列表头正则，不照搬 7-4 2 列表头正则；第 5 列按 AST 验证真实 `ClassDef`/`FunctionDef` 定义存在，对 `W-06` 走 AST 解析 `_PROTECTED_OPERATIONS` 校验全部 6 条 `(method, path)` 二元组，杜绝注释子串误命中）。

| 编号 | 接线组件 / 路径 | 接线位置（符号锚） | 验证内容 | 承载测试文件与 AST 定义标识 |
|---|---|---|---|---|
| `W-01` | R1 偏好仓储端口注册 | `src/composition_root.py::bootstrap` → `accessibility_preference_repository` | `PortRegistry` 注册可达、8 维元数据一致、`build_accessibility_preference_repository(resolver)` 落位且 `spy_resolver` 验证构造期零调 `resolve("session_factory")` | `tests/contracts/test_port_contract_accessibility.py::def test_preference_repository_port_registered` |
| `W-02` | R1 HTML 审计端口注册 | `src/composition_root.py::bootstrap` → `html_accessibility_auditor` | `PortRegistry` 注册可达、8 维元数据一致、`build_html_accessibility_auditor(resolver)` 落位 | `tests/contracts/test_port_contract_accessibility.py::def test_html_auditor_port_registered` |
| `W-03` | R2 无障碍服务端口注册 | `src/composition_root.py::bootstrap` → `accessibility_service` | `resolve("accessibility_service")` 可达且运行态内省持有 `accessibility_preference_repository` 与 `html_accessibility_auditor` | `tests/contracts/test_port_contract_accessibility.py::class TestAccessibilityServiceWiring` |
| `W-04` | ORM 模型共享元数据导出 | `src/infrastructure/storage/postgresql/models/__init__.py::AccessibilityPreferenceModel` | `AccessibilityPreferenceModel` 挂共享 `Base.metadata` 且与迁移 `021` 列/3 条 CHECK 静态及真库镜像 | `tests/integration/test_integration_accessibility.py::class TestAccessibilityPreferenceMigrationAndPersistence` |
| `W-05` | REST API 路由挂载 | `src/entrypoints/api_app.py::create_app` → `create_accessibility_router` | 6 个 `/api/v1/accessibility/*` 端点全部在 `create_app().routes` 可达且与 `openapi.yaml` 四维双向对账 | `tests/contracts/test_api_contract_accessibility.py::class TestAccessibilityOpenApiSync` |
| `W-06` | 运行时认证矩阵同步 | `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS` | AST 全量校验 `_PROTECTED_OPERATIONS` 含全部 6 条 `(method, "/api/v1/accessibility/...")` 二元组且通过无 Token 401 验证 | `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS` |
| `W-07` | 异常处理器 422/500 修复接线 | `src/interfaces/api/exception_handlers.py::ExceptionHandlers._handle_pydantic_error` & `_handle_unexpected_error` | 422 恒带 `X-Error-Code: EXCEPTION_201`；500 恒带 `request_id`、`error.context={}` 与 `X-Request-ID` | `tests/unit/interfaces/api/test_exception_handlers.py::class TestAccessibilityErrorConsistency` |
| `W-08` | 无障碍入站适配器接入 | `src/interfaces/adapters/accessibility_adapter.py::AccessibilityAdapter` | 状态双重编码、四级屏幕阅读器错误摘要、CLI 线性无障碍文本渲染可调用且零 `infrastructure` 依赖 | `tests/unit/interfaces/adapters/test_accessibility_adapter.py::class TestAccessibilityAdapter` |
| `W-09` | CLI `accessible` 格式化器与 `NO_COLOR` 接线 | `src/interfaces/cli/formatters/__init__.py::get_formatter` & `src/interfaces/cli/main.py::create_cli_app` | `OutputFormat.ACCESSIBLE` 分发至 `accessible_formatter.render`；`NO_COLOR` 非空时关闭 rich 色彩输出（含阳性对照） | `tests/unit/interfaces/cli/test_accessibility_commands.py::class TestCliAccessibleOutputAndNoColor` |
| `W-10` | CLI `accessibility` 命令组挂载 | `src/interfaces/cli/commands/accessibility_commands.py::build_app` → `src/interfaces/cli/main.py::create_cli_app`（`as build_accessibility_app`） | `sisys accessibility tokens/check-contrast/audit-html` 挂载可达，`--dry-run` 零 resolve、模块级零重导入 | `tests/unit/interfaces/cli/test_accessibility_commands.py::class TestAccessibilityCliStartupLightweight` |
| `W-11` | ReportLab PDF 无障碍元数据接线 | `src/infrastructure/reporting/reportlab_pdf_renderer.py::ReportLabPdfRenderer.render` | `SimpleDocTemplate` 传入 `lang="zh-CN"` 与 `displayDocTitle=True`，生成 PDF 含 `/Lang` 与 `/DisplayDocTitle` | `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py::class TestPdfAccessibilityMetadata` |
| `W-12` | 零领域事件与零 `EventPublisher` 守卫 | `src/domain/events` / `configs/event_channels.yaml` | 新增全部模块零导入 `EventPublisher`，全仓事件通道计数维持 56 | `tests/unit/architecture/test_arch_accessibility.py::class TestZeroEventGuards` |

**Task 0 完成标志：**
- [x] 上述规范项全部定义完毕（含单一真源常量、数据模型、端口与方法契约、异常契约、API/CLI 契约、链路接线断言清单）
- [x] `docs/api/openapi.yaml`、`docs/architecture/architecture.md`、`docs/architecture/interface-design.md` 同步完成并通过校验
- [x] Gherkin 验收测试与契约测试骨架已编写，运行确认失败（🔴 红阶段验证）
- [x] 前置留项核对（`deferred-work.md` 关联条目）与本 Story 新增 OD 条目已落档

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
| **TDD 契约测试** | 端口契约 / Registry / Resolver / ContractGate | 3 个新增端口 8 维元数据、工厂参数名 `resolver` 与模块落位、源码与运行态接线、CLI `--dry-run` 消费对（分 Task 0/3/5 三段演进） | `tests/contracts/test_port_contract_accessibility.py` | Task 0 / Task 3 / Task 5 |
| **TDD 契约测试** | API 契约 / OpenAPI 3.1 | `openapi.yaml` 合法性、`"/api/v1" + yaml_path` ↔ `create_app().openapi()` 递归对账、禁 `nullable: true` | `tests/contracts/test_api_contract_accessibility.py` | Task 0 / Task 4 |
| **TDD 单元测试** | 领域层值对象与 WCAG 引擎 | 相对亮度、独立 W3C 参考值、对比度边界、三套色板文本+1.4.11 非文本自证、9 态双重编码与 ARIA 映射 | `tests/unit/domain/services/test_wcag_compliance_service.py` | Task 1 |
| **TDD 单元测试** | 领域层偏好实体与 R1 端口 | `AccessibilityPreference` 不变量（4 值 `ColorVisionMode`）、`with_updates()`、UTC 守卫、`@runtime_checkable` | `tests/unit/domain/entities/test_accessibility_preference.py` | Task 1 |
| **TDD 单元测试** | 基础设施层 PG 仓储 | 双模式会话分派、UPSERT `RETURNING` 保留 `created_at` 与防脏读、禁 `commit()`、`(SQLAlchemyError, OSError)` 包装 `EXCEPTION_103` | `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py` | Task 2 |
| **TDD 单元测试** | 基础设施层 HTML 静态审计器 | 10 条 WCAG 2.1 AA/AAA 规则（含 H67 空 `alt`、`:focus:not(:focus-visible)`、EARL 三态与 `WARNING` 分级）正负用例 | `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py` | Task 2 |
| **TDD 单元测试** | 基础设施层 ReportLab PDF 无障碍 | `/Lang (zh-CN)` 与 `/DisplayDocTitle true` 在默认态与三套白标预设 PDF bytes 中存在 | `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py` | Task 2 |
| **TDD 单元测试** | 应用层无障碍服务 | 偏好默认/更新/重置、令牌查询、对比度批上限与白标五色 `audit_brand_colors()`、HTML 长度守卫 | `tests/unit/application/services/test_accessibility_service.py` | Task 3 |
| **TDD 单元测试** | 接口层无障碍适配器 | 状态双重编码与未知态兜底、四级屏幕阅读器错误摘要、CLI 线性文本格式化（排除 `str`/`bytes`）、`strip_ansi`、`NO_COLOR` | `tests/unit/interfaces/adapters/test_accessibility_adapter.py` | Task 4 |
| **TDD 领域异常测试** | 异常处理器一致性修复与编码守卫 | 422 补 `X-Error-Code: EXCEPTION_201`、500 补 `request_id`/`error.context`/`X-Request-ID`（同步改写存量反断言）；复用 `test_error_code_uniqueness.py`/`test_code_ranges.py` 回归 | `tests/unit/interfaces/api/test_exception_handlers.py`（修改）及 `tests/unit/domain/exceptions/`（回归） | Task 4 / Task 8 |
| **TDD 单元测试** | 接口层 REST API 路由与认证矩阵 | 6 端点响应结构、PUT `model_fields_set` 拒绝空 `{}`/显式 `null`、`pairs`/`brand_colors` 互斥、用户隔离、三级认证 fallback 与 `_PROTECTED_OPERATIONS` 同步 | `tests/unit/interfaces/api/test_accessibility_routes.py`, `tests/unit/interfaces/api/test_app.py`（修改） | Task 4 |
| **TDD 单元测试** | 接口层 CLI 命令、格式化器与参数契约 | `OutputFormat.ACCESSIBLE`、`NO_COLOR` 阳性对照、3 子命令 `execute_command` 契约、`NotFoundError`/`ValidationError`、双子进程 `sys.modules` 守卫与既有 formatter 回归 | `tests/unit/interfaces/cli/test_accessibility_commands.py`, `tests/unit/interfaces/cli/test_cli_framework.py`（修改）及 `test_cli_formatters.py`（回归） | Task 5 |
| **集成测试** | 真实 PG + 真实 HTTP + PDF + 并发/性能 | Alembic 021 独立临时库往返与源码静态镜像、原生 SQL CHECK 校验、真库/断连 `StorageError`、REST+CLI 双模式、50 并发 PG 池零泄漏与 P95 < 100ms、PDF 全链 | `tests/integration/test_integration_accessibility.py` | Task 6 |
| **SDD 架构验证** | 六边形架构、零事件与接线对账 | 分层白盒、domain 零依赖、循环依赖 AST 判环（含相对导入与跳过 `TYPE_CHECKING`）、验证器自检、Task 0 `W-01`~`W-12` 双向对账 | `tests/unit/architecture/test_arch_accessibility.py` | Task 7 |

---

### 测试要求与质量门禁

#### 覆盖率要求

根据 `epics_v1.0.md` CI/CD 质量门禁、`prd.md` NFR 测试覆盖计划与 `scripts/check_coverage_gates.py`：

- [x] **整体覆盖率 ≥80%**（`poetry run pytest tests/unit -rs --cov=src && poetry run coverage report --fail-under=80`）- **P0 阻断门禁**
- [x] **分层硬门禁**（`poetry run python scripts/check_coverage_gates.py`）- **P1 阻断门禁**
  - 领域层（`src/domain`）：≥90%（本 Story 新增领域文件目标 ≥95%）
  - 应用层（`src/application`）：≥85%
  - 基础设施层（`src/infrastructure`）：≥75%
- [x] **接口层逐文件覆盖率 ≥85%**（`coverage report --include="src/interfaces/adapters/accessibility_adapter.py,src/interfaces/api/accessibility.py,src/interfaces/cli/formatters/accessible_formatter.py,src/interfaces/cli/commands/accessibility_commands.py,src/interfaces/cli/controllers/accessibility_controller.py"`，延续 `7-4-OD-25` 逐文件自检承载，见 OD-6）
- [x] **关键路径覆盖率 100%**（WCAG 对比度边界判定、偏好不变量守卫、10 条 HTML 审计规则核心路径、用户认证隔离、异常处理器 422/500 修复分支 5 类关键路径 100%；Round 4 带 `--cov-branch` 实测 18 新增源码总行覆盖率 96.6% / 含分支 95%，其中 15/18 文件达 100%，`bs4_html_auditor.py` 行 95.0%/分支 93%）

> **注意**：`pyproject.toml` 已配置 `source = ["src"]`，局部覆盖率核对务必用 `coverage report --include=...`，禁止使用 `--cov=src.<layer> --cov-fail-under`。

#### 代码质量门禁
- [x] **Ruff Lint 检查通过**（`poetry run ruff check --no-cache src/ tests/`）
- [x] **Ruff Format 检查通过**（`poetry run ruff format --check src/ tests/`）
- [x] **MyPy 类型检查通过（含 `tests/`）**（`poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes`）
- [x] **Import Linter 架构门禁通过**（`poetry run lint-imports`）
- [x] **三条异常红线自查零输出**（无 `raise ValueError` / 手动 `raise HTTPException` / 继承内置 `Exception`）
- [x] **安全扫描通过**（Bandit 与 `detect-secrets`——测试假凭据加 `# pragma: allowlist secret`，禁止修改 `.secrets.baseline` 绕过）
- [x] **无 P0/P1 级别问题**（代码审查 — 五轮收敛累计清偿 80 项，Round 5 双路独立终审确认零 P0/P1 残留）

#### 测试隔离约束

> ⚠️ **核心原则：测试必须自包含（Self-contained），不污染共享状态，不依赖执行顺序。**

| 约束类型 | 规则 | 违反后果 |
|---|---|---|
| **写路径二分隔离** | ContextVar 单会话用例用 `pg_session` transaction rollback；独立提交（`session_factory` / 并发双写 / HTTP `SessionMiddleware`）用例使用 `uuid4()` 唯一 `user_id` 并在写入前登记 teardown 逆序按 `user_id` 精确定向清理（严禁全表 `DELETE`/`TRUNCATE`） | 外层 rollback 无法回滚独立提交，或全表清理误删并行用例行 |
| **Schema 自创建** | 验收测试在 PG 场景按需 `Given` 步骤执行 Alembic 迁移（失败回退 `Base.metadata.create_all`；取消全局 `Background` 防 17 条零外部 IO 场景连坐 skip）；Alembic 021 往返测试使用独立临时库 + 子进程 `POSTGRES_DATABASE` 环境变量并在 `finally` 中 `dispose()` 后 `DROP DATABASE WITH (FORCE)` | 依赖外部手工迁移、误跳过纯内存场景或覆写主库 `sqlalchemy.url` 误降级共享表 |
| **资源唯一性** | 测试用户 `user_id` 使用 `uuid.uuid4()` 唯一标识，HTTP 场景配独立 `_fresh_peer()`（`198.18.x.y`）并登记限流键清理 | ID 冲突、状态污染或 429 限流桶碰撞 |
| **并行隔离** | 集成测试加 `pytest.mark.xdist_group("accessibility-integration")`，验收测试加 `pytest.mark.xdist_group("accessibility-acceptance")`；性能阈值乘 `SISYS_TEST_PARALLELISM` | 并行抢占导致性能门禁抖动或跨 worker 干扰 |
| **CLI 入口隔离** | 新增 CLI 单测与验收场景只调 `create_cli_app(stub_resolve)` + `CliRunner`，**禁止直调 `main_cli.main()`**（`7-4-DF1`） | `load_dotenv` 污染进程 `os.environ` 令后续契约测试假红 |
| **环境变量隔离** | 测试 `NO_COLOR`/`FORCE_COLOR` 必须用 `monkeypatch.setenv`/`delenv` | 泄漏环境变量污染同 worker 后续用例 |
| **清理粒度** | teardown 逆序执行 `_cleanup_actions` → `monkeypatch.undo()` → 关闭连接并清 resolver 缓存，单步失败收集不阻断后续清理 | 连接泄漏或状态残留 |
| **asyncio 上下文** | `asyncio.Lock` 声明为类变量；不建 `scope=module` 的 `event_loop` fixture | 与 `asyncio_mode="auto"` 冲突 |
| **BDD async 配合** | BDD 步骤函数禁用 `@pytest.mark.asyncio`，统一用文件级 `_shared_loop().run_until_complete()` | context 数据丢失或跨循环 `Event loop is closed` |
| **验收/集成禁 mock** | 集成与验收测试禁用 `unittest.mock`（计数或哨兵改手写薄包装） | 掩盖真实接线缺陷 |

**验证要求：**
- [x] 并行测试 `poetry run pytest tests/unit/ tests/contracts/ -n auto` 通过
- [x] 新增集成与验收测试连续 5 次运行无随机失败
- [x] `poetry run ruff check --no-cache src/ tests/` 与 `poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes` 全绿

---

## 📊 AC → Task → Subtask 追溯矩阵

> **目的：** 确保每个 AC 与全部 63 个 Subtask（`0.1`–`0.8`, `1.1`–`1.7`, `2.1`–`2.9`, `3.1`–`3.6`, `4.1`–`4.10`, `5.1`–`5.7`, `6.1`–`6.6`, `7.1`–`7.5`, `8.1`–`8.5`）100% 双向闭合，零遗漏、零孤立任务。

| AC | 验收标准描述 | 关联 Task | 负责 Subtask | 测试文件 |
|---|---|---|---|---|
| AC-1 | WCAG 2.1 AA 对比度计算引擎与合规设计令牌（含 UX 色板勘误与 1.4.11 非文本自证） | Task 0 / Task 1 / Task 3 / Task 4 / Task 8 | Subtask 0.2, 0.6, 1.1–1.4, 3.1–3.3, 4.7–4.10, 8.3 | `tests/unit/domain/services/test_wcag_compliance_service.py`, `tests/unit/application/services/test_accessibility_service.py`, `tests/unit/interfaces/api/test_accessibility_routes.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-2 | 色盲友好双重编码适配器 + 四级屏幕阅读器错误摘要 + 422/500 存量修复 | Task 0 / Task 1 / Task 4 / Task 8 | Subtask 0.1, 0.6, 1.1–1.3, 4.1–4.6, 8.3 | `tests/unit/interfaces/adapters/test_accessibility_adapter.py`, `tests/unit/interfaces/api/test_exception_handlers.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-3 | HTML/文档片段 WCAG 2.1 AA 10 条规则静态审计引擎（R1+R3，EARL 三态） | Task 0 / Task 1 / Task 2 / Task 3 / Task 8 | Subtask 0.2, 0.6, 1.5–1.7, 2.4–2.6, 3.1–3.3, 8.3 | `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py`, `tests/unit/application/services/test_accessibility_service.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-4 | 用户无障碍偏好实体不变量与 PostgreSQL 持久化（Alembic 021，4 值色觉枚举） | Task 0 / Task 1 / Task 2 / Task 3 / Task 6 / Task 8 | Subtask 0.2, 0.6, 1.5–1.7, 2.1–2.3, 3.1–3.3, 6.1–6.2, 6.6, 8.3 | `tests/unit/domain/entities/test_accessibility_preference.py`, `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py`, `tests/integration/test_integration_accessibility.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-5 | 6 个无障碍 REST API 端点、认证/用户隔离与 OpenAPI 3.1 契约 | Task 0 / Task 4 / Task 6 / Task 8 | Subtask 0.3–0.4, 0.6, 0.8, 4.7–4.10, 6.3, 6.6, 8.3 | `tests/unit/interfaces/api/test_accessibility_routes.py`, `tests/contracts/test_api_contract_accessibility.py`, `tests/unit/interfaces/api/test_app.py`, `tests/integration/test_integration_accessibility.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-6 | CLI `NO_COLOR`、`--format accessible` 与轻量 `sisys accessibility` 命令组 | Task 0 / Task 5 / Task 8 | Subtask 0.6, 0.8, 5.1–5.7, 8.3 | `tests/unit/interfaces/cli/test_accessibility_commands.py`, `tests/unit/interfaces/cli/test_cli_framework.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-7 | ReportLab PDF `/Lang (zh-CN)` + `DisplayDocTitle` 增强与白标配色校验 | Task 0 / Task 2 / Task 3 / Task 6 / Task 8 | Subtask 0.6, 0.8, 2.7–2.9, 3.1–3.3, 6.4, 6.6, 8.3 | `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py`, `tests/integration/test_integration_accessibility.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-8 | P95 < 100ms、50 并发（PG 池零泄漏）、端口/API 契约、六边形架构与零事件守卫 | Task 0 / Task 2 / Task 3 / Task 5 / Task 6 / Task 7 / Task 8 | Subtask 0.1, 0.5–0.6, 2.8, 3.4–3.6, 5.4–5.7, 6.5–6.6, 7.1–7.5, 8.3–8.4 | `tests/contracts/test_port_contract_accessibility.py`, `tests/integration/test_integration_accessibility.py`, `tests/unit/architecture/test_arch_accessibility.py`, `tests/acceptance/test_acceptance_accessibility.py` |
| AC-9 | 源码与测试交付物完成清单双向对账及收尾验收 | Task 0 / Task 8 | Subtask 0.6–0.7, 8.1–8.5 | `tests/acceptance/test_acceptance_accessibility.feature`, `tests/acceptance/test_acceptance_accessibility.py` |

---

## 📋 Tasks / Subtasks 任务分解

> ⚠️ **TDD 循环内化原则：** 每个实现 Task 必须独立完成 🔴红 → 🟢绿 → 🟡变异 → 🔄重构 循环，禁止将测试编写推迟到单独 Task。

---

### Task 0: SDD 规范定义（必选前置）

**关联 AC:** AC-1 ~ AC-9

> **目的：** 在编写任何生产实现代码之前，完成契约、OpenAPI 3.1 文档、架构文档同步、端口/API 契约测试骨架、Gherkin 验收红阶段测试与链路接线断言清单，确立 SDD 单一事实源。

- [x] Subtask 0.1: 确认领域零新增事件（`_FROZEN_EVENT_COUNT = 56`）与零新增异常码（复用 7 类标准异常，见上表「领域异常契约」；核对 `EntityValidationError` 直接父类 `ValidationError`、`GatewayInjectionDetectedError` 直接父类 `GatewayError`）
- [x] Subtask 0.2: 核对并冻结全部单一真源常量、数据模型字段（4 值 `ColorVisionMode`、`MappingProxyType` 不可变色板、EARL 三态 `HtmlAuditReport`）、核心方法契约表与 `accessibility_preferences` 表结构（Alembic 021 规格）
- [x] Subtask 0.3: 更新 `docs/api/openapi.yaml` 新增 4 路径 6 operation（路径键**不含 `/api/v1` 前缀**：`/accessibility/preferences`、`/accessibility/tokens`、`/accessibility/validate/contrast`、`/accessibility/validate/html`；**不增顶层 `tags:` 块**，仅在 operation 写 `tags: [accessibility]`；4 个请求侧模型均带 `additionalProperties: false`；`?theme` 参数带 `enum: [light, dark, high-contrast]`；`security: [{OAuth2: []}]`，无 `nullable: true`，400/401/403/413 均为内联 response 引用 `#/components/schemas/DomainErrorResponse`）；手动运行 `poetry run openapi-spec-validator docs/api/openapi.yaml` 校验（注：既有 `.pre-commit-config.yaml` push 钩子指向旧路径 `openapi/openapi.yaml`）
- [x] Subtask 0.4: 编写 API 契约测试 `tests/contracts/test_api_contract_accessibility.py`（**零新增 `src` 模块导入**——只读 `docs/api/openapi.yaml`，`runtime_spec` 夹具若为 `scope="class"` **禁止直接注入 function-scope `monkeypatch`**[防 `ScopeMismatch`]，须手工 `mp = pytest.MonkeyPatch()` 配 `try/yield/finally: mp.undo()` 按需注入 `JWT_SECRET_KEY` 并**定向暂存/恢复 `resolver._instances.pop("auth_service", None)`，严禁 `clear_singleton()`**，防无 `.env` 抛 `ConfigurationError` 与破坏同 worker 单例；定义 `class TestAccessibilityOpenApiSync` 承载 `W-05`；含 `openapi-spec-validator`、按 `"/api/v1" + yaml_path` 映射执行全维度深度对账：① 4 路径 6 operation 方法集与 `operationId`、② 3 个 `requestBody` 及嵌套 `ContrastPairSchema` 的字段/`required`/`type`/`format`/可空/`additionalProperties: false`/`description` 与 5 枚举值、③ `GET /tokens` `parameters`[`enum`]、④ **yaml ↔ runtime 深度递归对账 `200` 响应 schema**，并对 **`400`/`401`/`403`/`413`** 在 yaml 侧核验内联 `DomainErrorResponse` 引用 + 领域异常实例 `to_dict()` 的 jsonschema 校验 + 对账器 10 类负样本自检），运行确认红阶段失败
- [x] Subtask 0.5: 编写端口契约测试骨架 `tests/contracts/test_port_contract_accessibility.py`（**必须使用 `importlib.import_module()` 字符串加载 3 个待建端口接口，严禁静态 `from src.<未建模块>` 防 Task 0 pre-commit `mypy` 失败**；先写 8 维元数据表驱动、工厂参数名 `resolver` 与模块落位、`def test_preference_repository_port_registered`[`W-01`，含 `spy_resolver` 验证构造期零调 `resolve("session_factory")`]、`def test_html_auditor_port_registered`[`W-02`]；`TestAccessibilityServiceWiring`[`W-03`] 在 Task 3.4 红补、3.5 转绿；`TestAccessibilityCliConsumption` 在 Task 5.4 红补、5.5 转绿，彻底消除 Task 3B→Task 5 死锁），运行确认红阶段失败
- [x] Subtask 0.6: 编写 Gherkin 验收测试 `tests/acceptance/test_acceptance_accessibility.feature` 与步骤文件 `tests/acceptance/test_acceptance_accessibility.py`（**文件顶层零新增 `src.*` 导入，步骤体内对未建模块必须通过 `importlib.import_module()` 或 `pytest.fail` 红态占位，严禁静态 import 导致 `pytest` 收集崩溃或 pre-commit `mypy` 失败**；取消全局 `Background`，按需 `Given` 探活迁移；覆盖 AC-1~AC-9 规划的 **23 条场景** + `test_feature_scenarios_all_bound`，文件级标 `pytest.mark.xdist_group("accessibility-acceptance")`），运行确认红阶段失败
- [x] Subtask 0.7: 复核前置留项处置（含 `7-1-DF3`/`7-4-OD-2`/`7-4-DF7`）与偏离声明 `OD-1`~`OD-10` 及留项 `7-5-DF1`（确认外部归宿条目已在 `_bmad-output/implementation-artifacts/deferred-work.md` 同步登记）
- [x] Subtask 0.8: 同步更新 `docs/architecture/architecture.md`（§13.5 将适配器路径扁平化为 `src/interfaces/adapters/accessibility_adapter.py`[OD-9]，并参照 Story 7-4 补注新增 CLI/API 模块）与 `docs/architecture/interface-design.md`（**§4.3** 补 `4.3.9 sisys accessibility` 命令清单、**§4.5** 输出格式表补 `accessible`、**§8.2** 补 `/accessibility/*`[不带 `/api/v1`]、**§13.3** 补 `/api/v1/accessibility/*`、**§13.4** 补后端 WCAG 2.1 AA 引擎与偏好持久化说明）。**行尾防坑**：上述两份架构文档全文为 `CRLF`（实测验证），编辑后须保持原 CRLF 行尾并以 `git diff --stat` 确认无全文件行尾改写污染

**完成标准/Definition of Done:**
- [x] OpenAPI 3.1 规范 `docs/api/openapi.yaml` 通过 `openapi-spec-validator` 语法校验，且不破坏既有 `test_api_contract_api_gateway.py` / `test_api_contract_health_dashboard.py` / `test_api_contract_rest_api.py`
- [x] `architecture.md` 与 `interface-design.md` 同步完成
- [x] 端口契约测试、API 契约测试与 Gherkin 验收测试运行失败（🔴 红阶段确认）
- [x] 链路接线断言清单 `W-01`~`W-12` 与异常/事件/方法/CLI 契约全部定稿

---

### Task 1: 领域层 WCAG 2.1 AA 规则引擎、偏好实体与 R1 基础端口 — 含完整 TDD 循环

**关联 AC:** AC-1, AC-2, AC-3, AC-4

> ⚠️ **硬约束：** `src/domain/` 严格零第三方依赖（仅 Python 标准库与 `src.domain.*`），全中文 Google 风格 docstring，禁用 `raise ValueError`。**防呆提醒**：`tests/unit/architecture/test_sqlalchemy_architecture.py` 对 `src/domain/**/*.py` 执行全文不区分大小写子串扫描，**注释与 docstring 中亦严禁出现 `sqlalchemy` 字串**。

#### TDD 循环 A：值对象与 `WcagComplianceService`

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/services/test_wcag_compliance_service.py`（覆盖 sRGB 相对亮度与独立 W3C 参考值 `#767676/#FFFFFF=4.54:1`、`#FFFFFF/#000000=21.0:1`、边界 `4.496 < 4.5`、`#1890FF`/`#B86E00` 不达标、`ColorHex` 非法及尾随换行 `#FFFFFF\n` 抛 `EXCEPTION_242`、三套色板全部文本对 + `dark` 双背景 `#141414`/`#1F1F1F` + 1.4.11 焦点环/边框 ≥3.0:1 自证、`MappingProxyType` 不可变、`max_flash_frequency_hz=3`、8 项快捷键含滑块 4 键、9 态双重编码 ARIA 映射与未知码兜底） |
| 🟢 绿 | 实现 `src/domain/value_objects/accessibility.py` 与 `src/domain/services/wcag_compliance_service.py` |
| 🟡 变异 | ① 临时改坏 sRGB 绿通道亮度系数 `0.7152 → 0.5`（防色板自证同向漂移，由独立 W3C 参考值 `#767676/#FFFFFF=4.54` 锚住）→ 确认红；② 临时改为按舍入值判定对比度或改坏主蓝为 `#1890FF` → 确认红；③ 立即还原确认绿 |
| 🔄 重构 | 收敛色板与状态目录冻结常量，完善类型注解与 Google 中文 docstring，运行 `ruff` + `mypy` |

- [x] Subtask 1.1: 🔴 红 — 编写 `tests/unit/domain/services/test_wcag_compliance_service.py` 并运行确认失败
- [x] Subtask 1.2: 🟢 绿 — 实现 `src/domain/value_objects/accessibility.py` 与 `src/domain/services/wcag_compliance_service.py`
- [x] Subtask 1.3: 🟡 变异 — 对 sRGB 亮度系数、对比度边界判定与色板自证执行突变注入-还原验证
- [x] Subtask 1.4: 🔄 重构 — 优化值对象与领域服务代码并通过 `ruff` + `mypy`

#### TDD 循环 B：`AccessibilityPreference` 实体与 R1 基础端口契约

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/domain/entities/test_accessibility_preference.py`（覆盖 `create_default()`、不变量守卫：`font_scale_percent` 99/201/bool 拒绝与 125/150 合法、`focus_ring_width_px` 1/7/bool 拒绝、4 值 `ColorVisionMode` 闭集与裸 `str`/旧值 `"high_contrast"` 拒绝、naive datetime 与 `updated_at < created_at` 拒绝、非 UTC `+08:00` aware datetime 归一为 UTC、`with_updates()` 私有 `Enum` 单例 `_UNSET` 拒显式 `None` 且复用 `utc_now_after(self.updated_at)` 保障连续更新双单调递增、两个异步 R1 Protocol 的 `@runtime_checkable` 检查；**mypy 防坑**：负向非法类型入参须经 `cast(Any, ...)` 或 `bad: Any` 传参，零 `# type: ignore`） |
| 🟢 绿 | 实现 `src/domain/entities/accessibility_preference.py`、`src/domain/ports/accessibility_preference_repository.py` 与 `src/domain/ports/html_accessibility_auditor.py` |
| 🟡 变异 | 临时放宽 `font_scale_percent` 上界、删 `isinstance(v, ColorVisionMode)` 裸字符串守卫、删非 UTC 归一、删 `updated_at >= created_at` 守卫、撤 `_UNSET` 哨兵或将 `utc_now_after(self.updated_at)` 退回 `self.created_at` → 确认单测红 → 还原确认绿 |
| 🔄 重构 | 统一 `__all__` 导出与类型注解，运行 `ruff` + `mypy` + `lint-imports` |

- [x] Subtask 1.5: 🔴 红 — 编写 `tests/unit/domain/entities/test_accessibility_preference.py` 并运行确认失败
- [x] Subtask 1.6: 🟢 绿 — 实现 `AccessibilityPreference` 实体与两个 R1 基础端口契约
- [x] Subtask 1.7: 🟡 变异 & 🔄 重构 — 执行不变量突变实证，优化代码并验证 `src/domain` 零外部依赖与覆盖率 ≥95%

**完成标准/Definition of Done:**
- [x] 领域层值对象、实体、`WcagComplianceService` 与两个 R1 端口全部实现
- [x] 领域层零外部依赖通过 `lint-imports` 与 `test_hexagonal_architecture_constraints.py`
- [x] 新增领域文件行覆盖率 ≥95%

---

### Task 2: 基础设施层持久化、HTML 静态审计适配器、PDF 无障碍增强与装配工厂 — 含完整 TDD 循环

**关联 AC:** AC-3, AC-4, AC-7, AC-8

> ⚠️ **技术实证约束：**
> - 仓储双模式会话必须直调 `session_context.get_session()` catch `RuntimeError` 再回退 `session_factory_provider()`（见 `brand_template_repository.py` 先例）；**惰性提供者设计**：仓储构造接收 `session_factory_provider: Callable[[], async_sessionmaker[AsyncSession]] | None = None`（`build_accessibility_preference_repository(resolver)` 注入 `lambda: resolver.resolve("session_factory")`），仅在真正发生无 ContextVar 数据库回退读写时才调用解析，避免纯离线 CLI 命令拉起 PG 引擎（省 ~276ms 且规避 `POSTGRES_PORT=""` 崩溃）；仓储只执行 `execute`/`flush`，**严禁**调 `commit()`；**外层异常包装防坑**：因 `session_context()` 在退出块才执行 `commit()`，切忌照搬 `brand_template_repository.py` 把 `try` 放内层（会漏捕提交期 `SQLAlchemyError` 与建连期 `OSError`），必须参照 `token_usage_ledger_repository.py:86-93` 在 `get_by_user_id`/`upsert`/`delete_by_user_id` 最外层以 `try: ... except (SQLAlchemyError, OSError)` 包装整个 `async with session_context(factory):` 块（先在 `try` 外校验 `provider is None` 正常抛 `RuntimeError`）；
> - **SQLAlchemy 2.0 零 `Any` 行级缓存同步写法**：`insert_stmt = pg_insert(AccessibilityPreferenceModel).values(...)` 接 `.on_conflict_do_update(index_elements=["user_id"], set_={...不含 created_at，updated_at 使用原子 func.greatest(Model.created_at, Model.updated_at, insert_stmt.excluded.updated_at)...}).returning(AccessibilityPreferenceModel).execution_options(populate_existing=True)` → `entity = self._to_entity((await session.execute(stmt)).scalar_one())`（`populate_existing=True` 已原地全列刷新 Identity Map，**严禁调用 `session.expire_all()` / `session.expire(row)`** 避免连带过期同请求其他表 ORM 实体触发 `MissingGreenlet`）；`get_by_user_id` 同加 `.execution_options(populate_existing=True)`，`delete_by_user_id` 使用 `.returning(AccessibilityPreferenceModel.user_id).execution_options(synchronize_session="fetch")` 按主键精确驱逐缓存；
> - `lxml` 无 `py.typed` 与存根，**`bs4_html_auditor.py` 严禁直接 `import lxml`**，仅 `from bs4 import BeautifulSoup` 并以字符串 `"lxml"` 传解析器名（`bs4` 自带 `py.typed`，mypy 零错）；**`bs4 4.15.0` mypy 类型防坑**：`Tag.get(...)` 推导为 `str | AttributeValueList | None`，直调 `.strip()`/`.lower()` 必触发 mypy `[union-attr]`，必须封装 `_attr_str(tag: Tag, name: str) -> str | None`（`str` 直返、`list`/`AttributeValueList` 以 `" ".join(...)` 转串、`None` 返 `None`）并对 `descendants` 做 `isinstance(node, Tag)` 缩窄；规则 1/2 适用性**严禁直接看 `soup.find("html")`/`soup.find("head")`**（`"lxml"` 会自动给片段补全），统一经 O(N) HTML5 §13.2.5 引号感知轻量标签扫描器 `_find_explicit_root_tags(html)` 判定显式根标签；
> - ReportLab 4.5.1 原生支持 `SimpleDocTemplate(..., lang="zh-CN", displayDocTitle=True)`（`types-reportlab` 已声明，mypy 零错）；
> - 装配工厂统一落位 `src/infrastructure/config/accessibility.py`（组合根零私有函数纪律；**工厂参数名必须命名为 `resolver`** 匹配 `resolver.py` `spec.impl(resolver=self)`；**解除前向引用**：Task 2.8 仅建 2 个 R1 基础设施工厂，第 3 个 R2 工厂 `build_accessibility_service` 延至 Task 3.5 在 `AccessibilityService` 落地后追加）。

#### TDD 循环 A：ORM 模型、Alembic 021 迁移与 PostgreSQL 偏好仓储

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py`（验证 ORM→实体映射、ContextVar 会话优先 / `session_factory_provider` 回退、构造期与 ContextVar 命中时 `session_factory_provider` 零调用、无会话无 provider 抛出 `RuntimeError`、仓储禁调 `commit()`、`upsert` 走 `ON CONFLICT DO UPDATE ... RETURNING(Model)` 不覆写 `created_at` 且经原子 `GREATEST` 保单调、校验 `populate_existing=True` 与 `synchronize_session="fetch"` 且零调 `expire_all()`、底层 `SQLAlchemyError` 与 `OSError`/`ConnectionRefusedError` 均包装为 `StorageError` `EXCEPTION_103`） |
| 🟢 绿 | 实现 `src/infrastructure/storage/postgresql/models/accessibility_preference.py`（继承 `models.outbox.Base`，主键 `user_id` 不建 `users.id` 外键，3 条 CHECK 含 4 值 `color_vision_mode`，同步导出于 `src/infrastructure/storage/postgresql/models/__init__.py`）、`deploy/postgresql/alembic/versions/021_accessibility_preferences.py` 与 `src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py` |
| 🟡 变异 | ① 临时在 `upsert` 的 `set_` 中误覆写 `created_at` → 确认时间戳保留单测红；② 临时撤除 `OSError` 捕获或异常包装 → 确认单测红；③ 还原确认绿 |
| 🔄 重构 | 核对 Alembic `021` 列类型与三条具名 CHECK 约束与 ORM 逐字镜像，运行 `ruff` + `mypy` |

- [x] Subtask 2.1: 🔴 红 — 编写 `tests/unit/infrastructure/storage/test_accessibility_preference_repository.py` 并运行确认失败
- [x] Subtask 2.2: 🟢 绿 — 实现 ORM 模型（无 `users.id` 外键，4 值 CHECK，同步导出至 `models/__init__.py`）、迁移 `021_accessibility_preferences.py` 与 `PostgreSQLAccessibilityPreferenceRepository`
- [x] Subtask 2.3: 🟡 变异 & 🔄 重构 — 执行 `created_at` 保留与 `(SQLAlchemyError, OSError)` 异常包装突变实证，通过 `ruff` + `mypy`

#### TDD 循环 B：基于 `beautifulsoup4`（`"lxml"` 解析器）的 WCAG 2.1 AA HTML 静态审计适配器

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py`（覆盖全部 10 条 WCAG 规则正/负/边界用例：raw 剥多行注释防 `"lxml"` 片段伪标签补全、BCP 47 `lang` 与尾随换行、空/正常 `<title>`、H67 五步序装饰图 `alt=""` vs `alt=""`+非空 `title`（F38）vs 缺 `alt`、`<input type="image">` 与包裹 `<label><select><option>` 排除控件子树与多 ID `aria-labelledby`、AccName 1.1 名称优先级 + `<button role="button">` 去重 + `<button value>` 判错 + `aria-hidden="true"` 排除、空标题 `ERROR` vs 标题跳级 `WARNING` 不阻断 `passed` 与 `<h2>` 起头不跳级、仅 `<caption>` 无 `<th>` 仍判 `ERROR` + 嵌套表 `_closest_table` + `role="presentation"` / `role="none"` 豁免、规则 8 花括号深度栈解包 `@media`/`@supports`/`@layer` + 剥注释 + 逗号多选择器 + last-declaration-wins + 假替代样式黑名单 + `:focus:not(:focus-visible)` 豁免、规则 9 合法 `#RGB`/`#RRGGBB` 校验 + 非法 hex/`background:`/`rgb()` 跳过不抛异常 + `18.66px` 单位直判 + AA `"1.4.3"`/AAA `"1.4.6"`、规则 10 四条件 skip-link、开标签摘要 ≤120 字符、EARL 三态与 `total_checks == 0` 除零保护） |
| 🟢 绿 | 实现 `src/infrastructure/accessibility/__init__.py` 与 `src/infrastructure/accessibility/bs4_html_auditor.py`（`BeautifulSoupHtmlAccessibilityAuditor`，异步 `async def audit(...)`，仅 `from bs4 import BeautifulSoup` 严禁 `import lxml`，强制迭代 `soup.find_all` 禁无上限递归） |
| 🟡 变异 | 逐条关闭 10 条规则检测分支（重点验证 `wcag-1.1.1-img-alt` H67 装饰图例外、`wcag-2.4.7-focus-outline` `:focus:not(:focus-visible)` 豁免、`wcag-1.4.3-inline-contrast` 与 `wcag-1.3.1-heading-order` `WARNING` 分级）→ 确认对应单测红 → 还原确认绿 |
| 🔄 重构 | 拆分独立规则检查私有方法保持单函数简洁清晰，验证 `mypy --no-incremental` 零错误零 `# type: ignore` |

- [x] Subtask 2.4: 🔴 红 — 编写 `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py` 并运行确认失败
- [x] Subtask 2.5: 🟢 绿 — 实现 `BeautifulSoupHtmlAccessibilityAuditor`（严禁 `import lxml`）
- [x] Subtask 2.6: 🟡 变异 & 🔄 重构 — 执行 10 规则逐条突变实证，优化代码并通过 `ruff` + `mypy`

#### TDD 循环 C：ReportLab PDF 无障碍元数据增强与基础设施装配工厂

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py`（定义 `class TestPdfAccessibilityMetadata` 承载 `W-11`，断言默认态与全部三套白标预设生成的 PDF bytes 均包含 `b"/Lang (zh-CN)"` 与 `b"/DisplayDocTitle true"`） |
| 🟢 绿 | 修改 `src/infrastructure/reporting/reportlab_pdf_renderer.py` 在 `SimpleDocTemplate(...)` 传入 `lang="zh-CN"` 与 `displayDocTitle=True`；新增 `src/infrastructure/config/accessibility.py` 先提供 **2 个 R1 端口工厂** `build_accessibility_preference_repository(resolver)`（注入惰性 `lambda: resolver.resolve("session_factory")`）与 `build_html_accessibility_auditor(resolver)`（第 3 个 R2 工厂在 Task 3.5 追加，避免前向引用尚未创建的 `AccessibilityService`） |
| 🟡 变异 | 临时移除 `lang="zh-CN"` 或 `displayDocTitle=True` → 确认单测红 → 还原确认绿；回归运行全部既有 PDF / 白标单测 |
| 🔄 重构 | 核对既有 6-5b/6-11 测试 100% 绿，运行 `ruff` + `mypy` |

- [x] Subtask 2.7: 🔴 红 — 编写 `tests/unit/infrastructure/reporting/test_pdf_accessibility_metadata.py` 并运行确认失败
- [x] Subtask 2.8: 🟢 绿 — 增强 `reportlab_pdf_renderer.py` 并创建 `src/infrastructure/config/accessibility.py`（2 个 R1 `build_*(resolver)` 工厂，含惰性 `session_factory_provider`）
- [x] Subtask 2.9: 🟡 变异 & 🔄 重构 — 执行突变实证并回归验证既有 `tests/unit/infrastructure/reporting/` 与品牌模板测试全绿

**完成标准/Definition of Done:**
- [x] 基础设施层持久化、HTML 静态审计器、PDF 元数据增强与 2 个 R1 配置工厂完成
- [x] 既有 PDF 与品牌模板测试零回归，新增基础设施文件覆盖率 ≥85%

---

### Task 3: 应用层 R2 端口、无障碍应用服务与组合根注册 — 含完整 TDD 循环

**关联 AC:** AC-1, AC-3, AC-4, AC-7, AC-8

> ⚠️ **R2 组合约束：** `AccessibilityService` 必须通过构造注入组合两个 R1 基础端口（`AccessibilityPreferenceRepositoryPort`、`HtmlAccessibilityAuditorPort`）与领域服务 `WcagComplianceService`，零 `infrastructure` / `interfaces` 导入。

#### TDD 循环 A：R2 应用端口与 `AccessibilityService` 编排

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/application/services/test_accessibility_service.py`（覆盖未落库用户返回 `PreferenceView(is_default=True)` 且 `created_at == updated_at`、仓储零写调用、局部更新及等值保存均落库置 `is_default=False`、`update_preferences` 独立 201 守卫空映射/未知键/`None` 值与裸 `str` `color_vision_mode` 交实体抛 `EXCEPTION_242`、重置删除并返回默认值、三套 `theme` 令牌查询与严格小写 `get_tokens("LIGHT")` 抛 `EXCEPTION_201`、对比度批量校验空列表与超 `MAX_CONTRAST_BATCH_PAIRS=100` 抛 `EXCEPTION_201`、HTML 空串与超 `MAX_HTML_AUDIT_CHARS=512_000` 抛 `EXCEPTION_201`、`audit_brand_colors()` 三套内置预设真值矩阵[`corporate-blue`/`burgundy` 为 `AA=True, AAA=True`；`graphite` 为 `AA=True, AAA=False`；三套 `grid_advisory` 均按 `UI_COMPONENT` 评估且 `<3.0` 不拖累 `AA`/`AAA`]及缺键/多余未知键抛 `201`/违规自定义色板定位） |
| 🟢 绿 | 实现 `src/application/ports/accessibility.py`（`AccessibilityServicePort`、冻结 DTO、`UPDATABLE_PREFERENCE_FIELDS` 与单一真源上限常量）与 `src/application/services/accessibility_service.py`（`AccessibilityService`） |
| 🟡 变异 | 临时撤除 HTML 长度上限、对比度批上限、`UPDATABLE_PREFERENCE_FIELDS` 白名单守卫或改坏未落库用户只读语义 → 确认单测红 → 还原确认绿 |
| 🔄 重构 | 收敛校验常量，确保 `src/application/` 零外部/下层依赖，运行 `ruff` + `mypy` |

- [x] Subtask 3.1: 🔴 红 — 编写 `tests/unit/application/services/test_accessibility_service.py` 并运行确认失败
- [x] Subtask 3.2: 🟢 绿 — 实现 `src/application/ports/accessibility.py` 与 `src/application/services/accessibility_service.py`
- [x] Subtask 3.3: 🟡 变异 & 🔄 重构 — 执行突变实证并通过 `ruff` + `mypy`

#### TDD 循环 B：R2 工厂追加、组合根端口注册与端口契约测试转绿

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 复跑 Task 0 编写的 `tests/contracts/test_port_contract_accessibility.py` 确认未注册失败，并增量补入 `class TestAccessibilityServiceWiring`（承载 `W-03`：源码依赖锚 + 运行态内省） |
| 🟢 绿 | 在 `src/infrastructure/config/accessibility.py` 追加第 3 个工厂 `build_accessibility_service(resolver)`；在 `src/composition_root.py::bootstrap` 事件处理器循环之前按 R1→R2 依赖顺序注册 `accessibility_preference_repository`、`html_accessibility_auditor`、`accessibility_service` 三个端口（全部指向 `src/infrastructure/config/accessibility.py` 工厂，组合根零私有函数） |
| 🟡 变异 | 临时错写某工厂依赖名或篡改版本号 → 确认 `test_port_contract_accessibility.py` 红 → 还原确认绿 |
| 🔄 重构 | 复核 `ContractGate.check_compatibility` 与既有全量 `tests/contracts/`（**排除待 Task 4.8 转绿的 `test_api_contract_accessibility.py`**）零回归 |

- [x] Subtask 3.4: 🔴 红 — 运行 `tests/contracts/test_port_contract_accessibility.py` 确认红态并补入 `TestAccessibilityServiceWiring`（`W-03`）
- [x] Subtask 3.5: 🟢 绿 — 追加 `build_accessibility_service(resolver)`、在 `src/composition_root.py` 注册 3 个端口并使当前端口注册与接线契约测试全绿（CLI 消费对测试类 `TestAccessibilityCliConsumption` 随 Task 5.4 红补、5.5 转绿）
- [x] Subtask 3.6: 🟡 变异 & 🔄 重构 — 验证 `ContractGate` 兼容性与既有全量契约测试（排除待 Task 4 转绿的 `test_api_contract_accessibility.py`）零回归

**完成标准/Definition of Done:**
- [x] R2 端口与 `AccessibilityService` 实现完成，覆盖率 ≥90%
- [x] 3 个端口注册与接线契约（`W-01`~`W-03`）在 `tests/contracts/test_port_contract_accessibility.py` 100% 通过

---

### Task 4: 接口层无障碍适配器、异常处理器修复与 REST API — 含完整 TDD 循环

**关联 AC:** AC-1, AC-2, AC-5

> ⚠️ **全仓联动必检：**
> - 新增 6 个受保护端点必须同步更新 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS`；
> - 严禁改动 `src/domain/services/gateway_route_policy.py` 的 11+1 具名规则表（6 端点全部走 `default` 规则，且端点不调用 `has_role("admin")`/`has_any_role("admin")` 保持 `test_arch_api_gateway.py` 零漂移）；
> - 路由文件内三级 fallback 认证依赖与 `health_dashboard.py` 同构；`PUT /preferences` 的空 `{}` / 显式 `null` 校验在路由层基于 `body.model_fields_set` 抛出领域 `ValidationError(EXCEPTION_201)`（不写 `@model_validator` `raise ValueError`）。

#### TDD 循环 A：`src/interfaces/adapters/accessibility_adapter.py`

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/adapters/test_accessibility_adapter.py`（定义 `class TestAccessibilityAdapter` 承载 `W-08`，覆盖 9 态双重编码真源表、高对比切换与未知状态码统一回退 `unknown` 中性态、四级屏幕阅读器错误摘要：400 `context.validation_errors`、422 `context.errors`、领域 `ValidationError` `{field, reason}`、领域 `EntityValidationError` `{entity, field, value}` 及兜底空元组、CLI 屏幕阅读器线性格式化对 dict/list/嵌套/空值与空容器/`str` 与 `bytes` 不按字符拆分/`screen_reader` 与 `no_color` 布尔差异/ANSI 剥离、`is_no_color_enabled` 严格区分未设/空串/`"0"`/`"false"`/`"1"`） |
| 🟢 绿 | 创建 `src/interfaces/adapters/__init__.py` 与 `src/interfaces/adapters/accessibility_adapter.py`（**模块顶层纯 stdlib**，`WcagComplianceService` 延迟到 `encode_status()` 内导入、`DualEncodedStatus` 放 `if TYPE_CHECKING:`，彻底切断 `src/domain/services/__init__.py` 105ms 级联导入） |
| 🟡 变异 | 临时移除 ANSI 剥离、移除 422 `context.errors` 或领域顶层 `context.field` 分支、或移除状态 `symbol`/`label_zh` → 确认单测红 → 还原确认绿 |
| 🔄 重构 | 保持模块顶层纯 stdlib（零 `src.domain.*`、零 FastAPI/Pydantic 顶层导入，供 CLI 直接复用而不拖慢启动或触红双子进程守卫②） |

- [x] Subtask 4.1: 🔴 红 — 编写 `tests/unit/interfaces/adapters/test_accessibility_adapter.py` 并运行确认失败
- [x] Subtask 4.2: 🟢 绿 — 实现 `src/interfaces/adapters/__init__.py` 与 `src/interfaces/adapters/accessibility_adapter.py`
- [x] Subtask 4.3: 🟡 变异 & 🔄 重构 — 执行突变实证并核对模块轻量零 Web 框架导入

#### TDD 循环 B：统一异常处理器存量缺口修复（用户裁定 3c）

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 在 `tests/unit/interfaces/api/test_exception_handlers.py` 新增 `class TestAccessibilityErrorConsistency`（承载 `W-07`，断言 `PydanticValidationError` 422 含 `X-Error-Code: EXCEPTION_201` 响应头；未预期异常 500 响应 JSON 含 `request_id` 与 `error.context == {}`、响应头含 `X-Error-Code: EXCEPTION_999` 与 `X-Request-ID` 且有中间件时透传、无中间件时回退 `"unknown"`），并同步改写存量反断言 `TestHandleUnexpectedError.test_generic_exception_no_request_id` |
| 🟢 绿 | 修复 `src/interfaces/api/exception_handlers.py` 的 `_handle_pydantic_error`（补 `headers={"X-Error-Code": "EXCEPTION_201"}`）与 `_handle_unexpected_error`（补 `"context": {}`、`"request_id": request_id` 与 `headers={"X-Error-Code": "EXCEPTION_999", "X-Request-ID": request_id}`） |
| 🟡 变异 | 还原任一处修复（422 头、500 `request_id`、500 `context` 或 500 `X-Request-ID` 头）→ 确认新增测试红 → 恢复确认全量 `test_exception_handlers.py` 绿 |
| 🔄 重构 | 复跑既有异常处理器与网关中间件单测确认 100% 通过 |

- [x] Subtask 4.4: 🔴 红 — 在 `tests/unit/interfaces/api/test_exception_handlers.py` 增加 422/500 一致性测试并改写存量 `test_generic_exception_no_request_id` 反断言，确认红阶段失败
- [x] Subtask 4.5: 🟢 绿 — 修复 `src/interfaces/api/exception_handlers.py` 422/500 缺口
- [x] Subtask 4.6: 🟡 变异 & 🔄 重构 — 执行突变实证并回归 `test_exception_handlers.py` 全绿

#### TDD 循环 C：REST API 6 端点、入口挂载与 API 契约对账

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 编写 `tests/unit/interfaces/api/test_accessibility_routes.py`（裸 `FastAPI` + `ExceptionContextMiddleware` + `register_exception_handlers` + `AsyncMock(spec=AccessibilityServicePort)` + `TestClient`，覆盖 6 端点正常响应、PUT 局部更新[含传 `color_vision_mode="deuteranopia"` 时断言 mock service 收到 `ColorVisionMode.DEUTERANOPIA` 枚举实例而非裸 `str`]、4 个请求模型含 `ContrastPairSchema` 的 `extra="forbid"` 拒未知字段、字段级 `StrictBool`/`StrictInt` 拒 `"yes"`/`true` 强转且允许合法字符串枚举、PUT 空对象 `{}` 与显式 `null` 返回 400 `EXCEPTION_201`、数值越界由实体抛 400 `EXCEPTION_242`、`GET /tokens` 传 `?theme=LIGHT` 与非法 `?theme` 返回 400 `EXCEPTION_201`、`POST /validate/contrast` 的 `pairs` / `brand_colors` 正常与 `is not None` 互斥[含空 `{}`、白标多余键 201、`role→label` 嵌套映射与三预设 `all_passed_aaa` 聚合不含 `grid_advisory`]、DELETE 幂等重置、用户隔离 `current_user.user_id` 传递、UTC `datetime` 序列化 `Z` 结尾、三级认证 fallback） |
| 🟢 绿 | 实现 `src/interfaces/api/accessibility.py`（含遵循请求模型四原则的全部 Pydantic 模型与 `create_accessibility_router()`；**AST 检测器命名约束**：路由对象必须命名为 `router`、认证依赖必须命名为 `get_current_user`[`Depends(get_current_user)`] 以兼容 Task 7.2 复用的 `test_arch_rest_api.py` 检测器；PUT 提取更新字典**必须用默认 `mode="python"` 或 `getattr`，严禁 `model_dump(mode="json")`**），在 `src/entrypoints/api_app.py::create_app` 挂载路由，同步更新 `tests/unit/interfaces/api/test_app.py::_PROTECTED_OPERATIONS`（新增 6 条 `(method, path)` 二元组，建议按字母序排列） |
| 🟡 变异 | ① 临时移除 PUT 路由层 `model_fields_set` 拒绝 `{}`/显式 `null` 分支或撤 `extra="forbid"` → 确认路由单测红；② 临时删除某字段 `description` 或注释某端点认证依赖 → 确认 `test_api_contract_accessibility.py` / `test_app.py` 红；③ 还原确认绿 |
| 🔄 重构 | 复跑全量 `tests/contracts/test_api_contract_*.py`、`tests/unit/interfaces/api/test_app.py` 与 `tests/unit/architecture/test_arch_api_gateway.py` 确认零回归 |

- [x] Subtask 4.7: 🔴 红 — 编写 `tests/unit/interfaces/api/test_accessibility_routes.py` 并运行确认失败
- [x] Subtask 4.8: 🟢 绿 — 实现 `src/interfaces/api/accessibility.py`（4 个请求侧模型含 `ContrastPairSchema` 全配 `extra="forbid"`、`GET /tokens` 用 `Literal`、响应显式组装 `FocusRingSchema`/`FontScaleSchema`），并在**同一原子步/提交**挂载至 `src/entrypoints/api_app.py` 且同步 `test_app.py::_PROTECTED_OPERATIONS`（6 条 `(method, path)` 二元组）
- [x] Subtask 4.9: 🟡 变异 — 执行 PUT `model_fields_set`、`extra="forbid"`、认证依赖与 OpenAPI 对账突变实证
- [x] Subtask 4.10: 🔄 重构 — 确认 `test_api_contract_accessibility.py`、既有全部 API 契约测试、路由认证矩阵测试与 `test_arch_api_gateway.py` 100% 通过

**完成标准/Definition of Done:**
- [x] `accessibility_adapter.py`、异常处理器修复与 6 个 REST API 端点全部实现
- [x] `test_api_contract_accessibility.py`、`test_app.py`、`test_exception_handlers.py`、`test_arch_api_gateway.py` 全部绿
- [x] 接口层新增文件覆盖率 ≥90%

---

### Task 5: CLI 多触点无障碍适配（`NO_COLOR`、`--format accessible` 与轻量命令组）— 含完整 TDD 循环

**关联 AC:** AC-6, AC-8

> ⚠️ **7-4 实战血泪防回潮纪律：**
> 1. `accessibility_adapter.py` / `accessibility_commands.py` / `accessibility_controller.py` / `accessible_formatter.py` **模块级禁止导入 `fastapi`、`pydantic`、`bs4`、`src.application.services.*`、`src.application.ports.accessibility`、`src.domain.services.*`、`src.domain.value_objects.*`**（全部只在执行函数体内延迟导入，类型标注走 `if TYPE_CHECKING:`）；
> 2. CLI 单元测试只调用 `create_cli_app(stub_resolve)` + `CliRunner`，**严禁调用 `main_cli.main()`**（规避 `7-4-DF1` `.env` 污染）；
> 3. 异常场景下，因为不经过 `main_cli.main()` 的 stderr 包装，在 `CliRunner` 中应断言 `result.exit_code == 1` 与 `isinstance(result.exception, NotFoundError)`（校验 `code`/`message`）。

#### TDD 循环 A：`OutputFormat.ACCESSIBLE`、`accessible_formatter.py` 与 `NO_COLOR` 抑制

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 在 `tests/unit/interfaces/cli/test_accessibility_commands.py` 编写 `class TestCliAccessibleOutputAndNoColor`（承载 `W-09`，覆盖 `get_formatter("accessible")`、未知格式错误提示含 `"accessible"`、屏幕阅读器线性输出零竖线/零 ANSI/空值转「无」/`str` 不拆字符；**防恒绿时序**：先 `monkeypatch.setenv` 后调用 `create_cli_app()` 并用 `runner.invoke(..., color=True)`——断言 `FORCE_COLOR=1` + `NO_COLOR=1` 与 `NO_COLOR=0`（按 no-color.org 任意非空生效）下根 `--help`、子命令 `--help` 与独立 `build_app()` `--help` 均零 `\x1b[`，并配阳性对照用例断言 `FORCE_COLOR=1` + `NO_COLOR=""`（或未设）时确实含 `\x1b[`） |
| 🟢 绿 | 新增 `src/interfaces/cli/formatters/accessible_formatter.py`（`render()` 内延迟导入 `AccessibilityAdapter` 保持模块顶层纯 stdlib）；在**同一原子步/提交**扩展 `src/interfaces/cli/_params.py` 的 `OutputFormat.ACCESSIBLE = "accessible"` 并同步更新 `tests/unit/interfaces/cli/test_cli_framework.py::TestParamsModuleContract.test_format_option_is_enum_choice` 枚举集合为 `{"json", "table", "pretty", "accessible"}`；更新 `src/interfaces/cli/formatters/__init__.py`（`__all__`、分发字典、报错文案与 `allowed` 元组补 `"accessible"`）；更新 `src/interfaces/cli/main.py::create_cli_app` 感知 `NO_COLOR` 并设置 `rich_markup_mode=None` / `pretty_exceptions_enable=False`（`_APP_HELP` 与 docstring 的「七模块→八模块」留待 Subtask 5.5 实际挂载第 8 组时同步，避免提前失实） |
| 🟡 变异 | ① 临时移除根 `create_cli_app()` 的 `NO_COLOR` 分支判断 → 确认根/子 `--help` 在 `FORCE_COLOR=1` + `NO_COLOR=1` + `color=True` 下变红；② 临时撤掉独立 `build_app()` 的 `NO_COLOR` 透传或撤掉 `strip_ansi` → 确认对应单测变红；③ 还原确认绿 |
| 🔄 重构 | 回归全量既有 `tests/unit/interfaces/cli/`（含 `test_cli_formatters.py`）确保原有 `json`/`table`/`pretty` 与 7 个命令组零回归 |

- [x] Subtask 5.1: 🔴 红 — 编写 `accessible_formatter` 与 `NO_COLOR`（含 `NO_COLOR="0"` 反例、子命令 `--help`、独立 `build_app`、阳性对照与 `color=True`）失败测试
- [x] Subtask 5.2: 🟢 绿 — 实现 `accessible_formatter.py`（延迟导适配器）、同提交原子扩展 `OutputFormat` 并更新 `test_cli_framework.py`、更新 `formatters/__init__.py` 与 `main.py`（`NO_COLOR` 感知）
- [x] Subtask 5.3: 🟡 变异 & 🔄 重构 — 执行 `NO_COLOR` 与 `strip_ansi` 突变实证并回归全量 `tests/unit/interfaces/cli/`（含 `test_cli_formatters.py`）全绿

#### TDD 循环 B：`sisys accessibility` 命令组与启动轻量守卫

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 在 `tests/unit/interfaces/cli/test_accessibility_commands.py` 编写 `sisys accessibility tokens` / `check-contrast` / `audit-html` 单测与 `class TestAccessibilityCliStartupLightweight`（承载 `W-10`），并在 `tests/contracts/test_port_contract_accessibility.py` **红阶段增量补入** `class TestAccessibilityCliConsumption`（3 条子命令 × `--dry-run --format json` 零 resolve；**防坑**：因 `check-contrast` 必填 `--fg`/`--bg`、`audit-html` 必填 `--file`，消费对参数化必须传完整 argv `["accessibility", "tokens"]`、`["accessibility", "check-contrast", "--fg", "#0958D9", "--bg", "#FFFFFF"]`、`["accessibility", "audit-html", "--file", "/nonexistent.html"]`，切忌照搬 7-4 仅传 `--dry-run` 致 Typer exit 2），覆盖：完整 6 项共享选项透传（`--yes` 缺 `--cost-budget` 抛 `ValidationError`、`--yes --cost-budget 1.0` 与 `0` 通过、非法/NaN/Inf/负 `--cost-budget` 经 `_parse_cost_budget` 抛 `ValidationError`）、`--dry-run` 断言 stub resolver 零调用且对不存在的 `--file /missing.html` 零磁盘 IO 短路返回静态 `port="accessibility_service"`、`--mock` 返回冻结四键、4 种 `--format`、`--target`/`--level`/`--theme` 忽略大小写与非法值抛 `ValidationError(201)`、审计不达标仍退出码 `0` 且输出 `[未通过] FAIL`、文件不存在或传入目录抛 `NotFoundError(202)`、超 2 MiB 文件或非 UTF-8 抛 `ValidationError(201)`、**双子进程 `sys.modules` 轻量启动守卫**（① 全量 `create_cli_app` 禁 `fastapi`/`pydantic`/`bs4`/`lxml`/`sqlalchemy`/`reportlab`/`accessibility` 重模块；② 独立导入 `accessibility_adapter`+`accessible_formatter`+`accessibility_controller`+`accessibility_commands.build_app` 禁 `src.domain.services`/`src.domain.value_objects`） |
| 🟢 绿 | 实现 `src/interfaces/cli/controllers/accessibility_controller.py`（定义 `PORT_NAME = "accessibility_service"`、`_parse_cost_budget()`、`real_runner` 内 `os.open(O_RDONLY\|O_NONBLOCK)` + `fstat` 验 `S_ISREG` + `os.fdopen` 有界读守卫[映射 202/204/201，并拦截 NUL 字节路径]、`table`/`pretty` 人类可读扁平摘要、`_run_coro` 防未 await 告警与参数白名单归一；模块顶层纯 stdlib）与 `src/interfaces/cli/commands/accessibility_commands.py`（`build_app` 显式声明 6 项共享选项、返回 `-> int`、对齐 `CommandContext.command = "accessibility <subcmd>"` 并透传 `is_no_color_enabled()` 至 `rich_markup_mode`），在 `src/interfaces/cli/main.py::create_cli_app` 挂载 `accessibility` 命令组并同步更新 `_APP_HELP` 与 docstring（「七模块→八模块」），使 `test_accessibility_commands.py` 与 `test_port_contract_accessibility.py`（含 `TestAccessibilityCliConsumption`）整文件 100% 转绿 |
| 🟡 变异 | ① 临时在 `accessibility_controller.py` 顶层加 `import fastapi` 或在 `accessibility_adapter.py`/`accessibility_controller.py` 顶层加 `from src.domain.services.wcag_compliance_service import ...` → 确认对应双子进程轻量启动守卫红；② 临时在 `--dry-run` 路径触发 `resolve` → 确认零调用断言红；③ 还原确认绿 |
| 🔄 重构 | 核对 7-1 既有的 CLI 框架开销 P95 < 500ms 验收用例与 `test_port_contract_accessibility.py` 全绿，运行 `ruff` + `mypy` |

- [x] Subtask 5.4: 🔴 红 — 编写 `sisys accessibility` 3 条子命令、双子进程轻量守卫失败测试，并在 `test_port_contract_accessibility.py` 红阶段补入 `TestAccessibilityCliConsumption`
- [x] Subtask 5.5: 🟢 绿 — 实现控制器与 `accessibility_commands.py::build_app`、挂载至 `create_cli_app` 并更新 `main.py` 八模块文案，使命令单测与 `test_port_contract_accessibility.py` 整文件全绿
- [x] Subtask 5.6: 🟡 变异 — 执行双子进程轻量启动守卫与 `--dry-run` 零调用突变实证
- [x] Subtask 5.7: 🔄 重构 — 回归 `tests/unit/interfaces/cli/`、`tests/contracts/test_port_contract_accessibility.py` 与 `tests/acceptance/test_acceptance_unified_cli.py` 启动开销门禁

**完成标准/Definition of Done:**
- [x] CLI `NO_COLOR`、`--format accessible` 与 `sisys accessibility` 3 条命令全部实现
- [x] 双子进程轻量启动守卫通过，统一 CLI 启动 P95 < 500ms 零回归
- [x] `tests/contracts/test_port_contract_accessibility.py`（全三段：端口注册 + `W-01`~`W-03` 接线 + `TestAccessibilityCliConsumption`）100% 通过
- [x] 新增 CLI 文件覆盖率 ≥90%

---

### Task 6: 真实服务集成测试与性能/并发验证 — 含完整验证循环

**关联 AC:** AC-4, AC-5, AC-7, AC-8

> ⚠️ **铁律：** 集成测试**禁止 `unittest.mock`**，全部使用真实 PostgreSQL、真实 Redis（`ApiGatewayMiddleware` 令牌桶限流 fail-closed 依赖）与真实组合根装配；文件级标注 `pytest.mark.xdist_group("accessibility-integration")` 与 `@pytest.mark.database`，涉及 ASGI 网关的测试类同时标注 `@pytest.mark.redis`（不可达时动态 `pytest.skip`）。
> - **写路径二分隔离**：ContextVar 单会话用例用 `pg_session` 回滚；独立提交（`session_factory` / 并发双写 / HTTP `SessionMiddleware`）用例使用 `uuid4()` 唯一 `user_id` 并在写入前登记 teardown 逆序按 `user_id` 精确定向清理（严禁全表 `DELETE`/`TRUNCATE`）。
> - **限流桶隔离**：每采样段与并发用例分配独立 `_fresh_peer()`（`198.18.x.y`，`ASGITransport(app=app, client=(fresh_peer, 40000))`）与独立随机 `user_id`，并在 teardown 清理对应限流键。

- [x] Subtask 6.1: 创建 `tests/integration/test_integration_accessibility.py`（定义 `class TestAccessibilityPreferenceMigrationAndPersistence` 承载 `W-04`），实现 Alembic `021_accessibility_preferences` 独立临时库往返与静态守卫：
  - 使用 `isolation_level="AUTOCOMMIT"` 建独立临时库（无 `CREATEDB` 权限抛 `ProgrammingError` 时动态 `pytest.skip`）；
  - 经子进程显式注入完整 5 个 `POSTGRES_*` 环境变量（含 `POSTGRES_DATABASE=<temp_db>`、`cwd=<repo_root>`，规避 `deploy/postgresql/alembic/env.py` 覆写 `sqlalchemy.url` 误伤主库），依次执行 `upgrade 020` → `upgrade 021`（查询 `information_schema`/`pg_constraint` 验证表、列与 3 条具名 CHECK 约束）→ `downgrade 020`（验证表已删）→ `upgrade 021`；
  - `finally` 先 `dispose()` 全部临时引擎再 `DROP DATABASE IF EXISTS "{temp_db}" WITH (FORCE)`；
  - 补充 `021_accessibility_preferences.py` 文件 `ast.parse` 语法与 ORM 列/CHECK 静态同源校验，及临时 schema `Base.metadata.create_all` 兜底路径测试
- [x] Subtask 6.2: 实现用户无障碍偏好真实 PG 集成测试（无 mock）：
  - REST `SessionMiddleware` ContextVar 会话（**防坑**：`tests/integration/conftest.py::pg_session` 未绑定 ContextVar，单会话回滚用例**必须显式包裹 `async with with_session(pg_session):`**，否则漏绑回退到短事务直接 commit 污染真库）+ 无上下文 `session_factory_provider` 回退双模式 + 同一事务内先 `get` 再 `upsert` 再 `get` 验证无 ORM Identity Map 脏读；
  - 并发 `asyncio.gather` 双 `upsert`（每协程独立会话，按全行 read-merge-upsert LWW 语义验证均成功无竞态、DB 恰 1 行、保留首次落库 `created_at`、终态匹配二者之一，**禁断言双独立字段同时保留**）、重置恢复默认；
  - **拆分验证 DB CHECK 与 `StorageError`（消除实体守卫不可达冲突）**：① 在独立回滚事务内用原生 SQL `INSERT` 分别违背 3 条 CHECK 约束断言抛 `IntegrityError` 命中约束名；② 断言 `ContextVar` 未设置后，以空库（缺表触发 `ProgrammingError`）与未监听回环端口 `127.0.0.1:<unbound_port>`（连接拒穿 `OSError`）经 `session_factory_provider=lambda: <sf>` 构造真实仓储调用 `get`/`upsert`/`delete` 均抛 `StorageError`（`EXCEPTION_103`）且保留 `cause`/`context`
- [x] Subtask 6.3: 实现真实 FastAPI + `ApiGatewayMiddleware`（真实 Redis）+ 真实 PG 的 6 端点端到端集成测试（在 `create_app()` 前置夹具按固定顺序 `monkeypatch.setenv("JWT_SECRET_KEY", ...)`[带 `# pragma: allowlist secret`] → 清缓存 → `create_app()` → 签发 JWT，验证用户 A/B 严格隔离、独立 `_fresh_peer()` + teardown **经 `build_key("gateway_ratelimit", f"{tier}:{identity}")`（带 `sisys:gateway_ratelimit:` 前缀）**双清 `ip` 与 `user` 限流键、401/400/403 错误格式与响应头一致性、`POST /validate/html` 请求体含 `<script>` 安全透传）
- [x] Subtask 6.4: 实现 ReportLab PDF 报告渲染 + `AccessibilityService.audit_brand_colors()` 真实集成测试（验证默认态与三套白标预设渲染字节流均带 `/Lang (zh-CN)` + `/DisplayDocTitle true`，且三套预设对比度校验精确匹配真值矩阵：`corporate-blue`/`burgundy` 为 `AA=True, AAA=True`、`graphite` 为 `AA=True, AAA=False`、`grid_advisory` 按 `UI_COMPONENT` 均 `<3.0` 不拖累 `AA`/`AAA`）
- [x] Subtask 6.5: 实现性能与并发门禁集成测试（复用 Subtask 6.3 的 `create_app()` 前置 `JWT_SECRET_KEY` 夹具；**每段独立 `_fresh_peer()` + 独立随机 `user_id` 且单用户请求 ≤50 路，确保永不撞 `user_burst=100` 429**，teardown 经 `build_key("gateway_ratelimit", ...)` 清理全部 `ip`/`user` 限流键）：
  - 对比度校验、50KB 典型 HTML 基准文档（`48–50KB`、含 `300–500` 个表单/表格/图片/内联样式 DOM 节点完整文档；与验收 `S-21` 共用同一构造器，本机实测 P95 仅 `9.47ms` 具 >10× 余量）静态审计与 `GET /api/v1/accessibility/tokens` 预热 5 次后连续 30 次稳态采样（nearest-rank）验证 **P95 < `100ms * SISYS_TEST_PARALLELISM`**
  - 50 路并发 `asyncio.gather` 分别覆盖 `GET /api/v1/accessibility/preferences`（真实 PG 池路径，独立 `user_id`/`peer`）与 `GET /api/v1/accessibility/tokens`（独立 `user_id`/`peer`）：100% 返回 200；在 `async with AsyncClient` 退出并 `await asyncio.sleep(0)` 让 `SessionMiddleware.finally` 收尾后，断言 `postgresql_async_engine.pool.checkedout() == before` 与 Redis 连接无泄漏
- [x] Subtask 6.6: 运行 `poetry run pytest tests/integration/test_integration_accessibility.py -v` 连续 5 次无随机失败

**完成标准/Definition of Done:**
- [x] 全部真实服务集成测试、Alembic 迁移往返、DB CHECK / `StorageError` 分拆验证与 P95 < 100ms / 50 并发 PG 池零泄漏门禁通过
- [x] 零 `unittest.mock` 导入，清理后数据库零残留行

---

### Task 7: SDD 架构约束验证测试

**关联 AC:** AC-8

> **性质说明：** 本 Task 不是 TDD 单元测试，而是 **SDD 规范验证测试**（参考 `tests/unit/architecture/test_arch_health_dashboard.py`），自动守护架构分层、零事件依赖、无循环依赖与链路接线断言清单完整性。

#### 架构验证测试实现

- [x] Subtask 7.1: 创建 `tests/unit/architecture/test_arch_accessibility.py`，复用 `tests/unit/architecture/test_arch_rest_api.py` 的 AST 辅助函数（覆盖函数体内延迟 import）
- [x] Subtask 7.2: 实现分层白盒与依赖禁令验证器：
  - `src/domain/` 新增文件零第三方依赖且禁导入 `application`/`interfaces`/`infrastructure`
  - `src/application/` 新增文件禁导入 `infrastructure`/`interfaces`/`composition_root`/`entrypoints`
  - `src/interfaces/` 新增文件（含 `adapters/`、`api/`、`cli/`）禁导入 `infrastructure`/`composition_root`/`entrypoints`
  - `src/interfaces/api/accessibility.py` 全部 6 个路由函数均挂认证依赖（路由对象命名 `router`、认证依赖命名 `get_current_user` 以匹配 `test_arch_rest_api.py` 辅助函数）、零 WebSocket 路由、零 admin 角色调用
- [x] Subtask 7.3: 实现零事件依赖（定义 `class TestZeroEventGuards` 承载 `W-12`）与循环依赖检测器：
  - 新增全部模块零导入 `EventPublisher`/`DomainEvent` 且构造参数不含 `publish`/`event_bus`，且 `configs/event_channels.yaml` 与 `ChannelRouter.DEFAULT_MAPPINGS` 映射条数恒为 `56`
  - 新增模块顶层 import 构建有向图 + DFS 判环（支持 `from pkg import mod` 拼接、相对导入解析、显式跳过 `if TYPE_CHECKING:` 块，并强制 `assert any(graph.values())` 防空图假绿；结合 `ruff` `I`/`F`，不引入 pylint）
- [x] Subtask 7.4: 实现**验证器内存样本正负自检**（证明每个 AST 检测器对违规样本必红、对合法样本必过）以及 **Task 0 链路接线断言清单 `W-01`~`W-12` 逐行双向对账**（适配本 Story 5 列表头正则 `| 编号 | 接线组件 / 路径 |`，校验首列 `W-01`~`W-12` 精确有序相等；对 `W-01`~`W-05`/`W-07`~`W-12` 用 AST 校验目标文件确实存在对应的 `FunctionDef`/`ClassDef` 定义而非注释子串，对 `W-06` 用 AST 解析 `test_app.py::_PROTECTED_OPERATIONS` 全量校验全部 6 条 `(method, "/api/v1/accessibility/...")` 二元组）
- [x] Subtask 7.5: 运行 `poetry run pytest tests/unit/architecture/ -v` 与 `poetry run lint-imports` 生成全绿合规报告

**完成标准/Definition of Done:**
- [x] `tests/unit/architecture/test_arch_accessibility.py` 与全量架构约束测试 100% 通过
- [x] 所有 AST 验证器具备正负内存样本自证
- [x] 链路接线断言清单 `W-01`~`W-12` 双向对账 100% 闭合

---

### Task 8: 开发结束验收测试与全量门禁收尾

**关联 AC:** AC-1 ~ AC-9

> **性质说明：** 验证全量 Gherkin 业务验收场景与 `src/`、`docs/`、`tests/` 交付物完成清单逐项确认，完成最终质量门禁校验后使 Story 具备进入 `review` / `done` 的全部条件。

#### 开发结束验收测试实现

| 阶段 | 动作 |
|---|---|
| 🔴 红 | 复核 Task 0 在 `tests/acceptance/test_acceptance_accessibility.feature` 中编写的全部 23 条业务场景与收尾验收场景 |
| 🟢 绿 | 完善 `tests/acceptance/test_acceptance_accessibility.py` 全部 BDD 步骤实现（HTTP 走 `ASGITransport` + `_fresh_peer()`；500 探针显式 `raise_app_exceptions=False`；CLI 走 `create_cli_app(resolve)` + `CliRunner` 零 `main_cli.main()`），确保真实服务端到端验收全部通过 |
| 🔄 重构 | 收敛步骤复用逻辑、核对 teardown 逆序清理无泄漏、确认 `test_feature_scenarios_all_bound` 与清单反向对账精确闭合 |

- [x] Subtask 8.1: 场景 1 — 验证源码/迁移（18+1）、修改既有源码（8）与修改既有契约/架构文档（3）完成清单与 Story `File List` 对应三节双向一致（匹配自身无复选框列表格式，加非空与计数下限守卫）
- [x] Subtask 8.2: 场景 2 — 验证新增测试清单（15：14 个 `.py` + 1 个 `.feature`）与修改既有测试清单（3）与 Story `File List` 对应两节双向一致：子进程 `pytest -o addopts=--strict-markers --collect-only -q -p no:cacheprovider` 验证全部 **14 个新增 `.py` 文件**各自收集用例数 > 0；`.feature` 验存在与绑定；3 个修改既有测试文件验本 Story 专属新增符号标识
- [x] Subtask 8.3: 运行完整验收测试 `poetry run pytest tests/acceptance/test_acceptance_accessibility.py -v` 确认全部 23 条场景通过（连续 5 次无随机失败）
- [x] Subtask 8.4: 运行全量收尾门禁校验（防缓存复核）：
  - `poetry run ruff check --no-cache src/ tests/`
  - `poetry run ruff format --check src/ tests/`
  - `poetry run mypy --no-incremental src/ tests/ --pretty --show-error-codes`
  - `poetry run lint-imports`
  - `poetry run pytest tests/unit -rs --cov=src && poetry run coverage report --fail-under=80 && poetry run python scripts/check_coverage_gates.py`
  - 接口层新增文件逐文件覆盖率 ≥85% 自检
  - 三条异常红线 grep 自查（零输出）
  - 回归关键跨故事守护套件（`test_app.py`、`test_exception_handlers.py`、`tests/unit/domain/exceptions/`、`test_api_contract_*.py`、`test_arch_*.py`、`test_cli_framework.py`、`test_cli_formatters.py`、`test_acceptance_unified_cli.py`、`tests/unit/infrastructure/reporting/`）
- [x] Subtask 8.5: 同步 `deferred-work.md` 收尾「已落档」注记并更新 Story 文件进度

**完成标准/Definition of Done:**
- [x] `src`、`docs` 与 `tests` 完成清单逐项验证确认且与 `File List` 各分节双向对账一致
- [x] 全部验收、集成、契约、架构、单元测试与代码质量门禁 100% 通过
- [x] Story 可进入 `review` → `done`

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

**关键设计决策清单（DC-1 ~ DC-10）：**

- **DC-1（W3C WCAG 2.1 相对亮度精确算法）**：sRGB 通道线性化阈值采用 W3C WCAG 2.1 2021 勘误标准常数 `0.04045`（实测对全部 256 个 8-bit 整数通道值 `0..255`，与旧版 `0.03928` 在所有 `#RRGGBB` 输入上数学完全等价）。对比度判定使用未舍入精确比值 `exact_ratio >= threshold`，展示字段 `ratio = round(exact_ratio, 2)`，防止 `4.496` 被舍入成 `4.50` 误判通过；WCAG 2.1 SC 1.4.11 非文本对比度仅定义 AA 3.0:1，`UI_COMPONENT` 的 `required_aaa_ratio` 沿用基线 `3.0`。
- **DC-2（三套实测合规色板真源与英文 Token 键映射）**：全部三套色板统一使用 `COLOR_TOKEN_KEYS`（17 键 `MappingProxyType` 不可变映射），所有文本对及 1.4.11 焦点环/边框均经 W3C `0.04045` 公式逐对精算并由单元测试自证（配独立 W3C 参考值 `#767676/#FFFFFF=4.54` 锚点防公式同向漂移）：
  - **浅色 AA (`light`)**：背景 `bg_primary=#FFFFFF` / `bg_surface=#F5F5F5`；文本 `text_primary=#262626`（15.13:1 on `#FFFFFF` / 13.88:1 on `#F5F5F5`）、`text_body=#595959`（7.00:1 / 6.42:1）、`text_secondary=#6B6B6B`（5.33:1 / 4.89:1）；品牌 `brand_primary=#0958D9`（6.16:1 / 5.65:1）、`brand_hover=#003EB3`（8.97:1 / 8.23:1）；非文本 1.4.11 `focus_ring=#0958D9`（6.16:1 / 5.65:1 ≥3.0）、`border_ui=#767676`（4.54:1 / 4.17:1 ≥3.0）；状态 `status_success_fg=#006644` on `bg=#E6F7F1`（6.35:1；on `#FFFFFF` 7.04:1）、`status_warning_fg=#8C5000` on `bg=#FFF8E6`（6.08:1；on `#FFFFFF` 6.44:1）、`status_danger_fg=#B91C1C` on `bg=#FFF1F0`（5.88:1；on `#FFFFFF` 6.47:1）、`status_info_fg=#0958D9` on `bg=#E6F4FF`（5.50:1）。
  - **高对比 AAA (`high-contrast`)**：背景 `bg_primary=#FFFFFF` / `bg_surface=#F5F5F5`；正文 `text_primary=#000000`（21.00:1 / 19.26:1）、`text_body=#1A1A1A`（17.40:1 / 15.96:1）、`text_secondary=#333333`（12.63:1 / 11.59:1）；品牌与焦点环 `brand_primary=#003399` / `focus_ring=#003399`（10.86:1 / 9.96:1）、`brand_hover=#001F66`（15.13:1 / 13.88:1）、`border_ui=#333333`（12.63:1 / 11.59:1）；状态 `status_success_fg=#005A32` on `#FFFFFF`（8.37:1）/ on `#E6F7F1`（7.55:1）、`status_warning_fg=#7A4100` on `#FFFFFF`（8.13:1）/ on `#FFF8E6`（7.67:1；on `#F5F5F5` 7.46:1）、`status_danger_fg=#990000` on `#FFFFFF`（8.92:1）/ on `#FFF1F0`（8.11:1）、`status_info_fg=#003399` on `#E6F4FF`（9.70:1），全部文本在主/次背景及状态底色上均 ≥7.0:1。
  - **深色 AA (`dark`)**：双背景 `bg_primary=#141414` / `bg_surface=#1F1F1F`；正文 `text_primary=#E6E6E6`（14.76:1 on `#141414` / 13.21:1 on `#1F1F1F`）、`text_body=#CCCCCC`（11.47:1 / 10.26:1）、`text_secondary=#B3B3B3`（8.79:1 on `#141414` / 7.86:1 on `#1F1F1F`）；品牌与焦点环 `brand_primary=#69B1FF` / `focus_ring=#69B1FF`（8.19:1 on `#141414` / 7.33:1 on `#1F1F1F`）、`brand_hover=#91CAFF`（10.61:1 / 9.49:1）、`border_ui=#8C8C8C`（5.48:1 on `#141414` / 4.90:1 on `#1F1F1F` ≥3.0）；状态（on `#141414` / on `#1F1F1F`）`status_success_fg=#52C41A`（8.13:1 / 7.28:1；on `status_success_bg=#162312` 7.22:1）、`status_warning_fg=#FAAD14`（9.70:1 / 8.68:1；on `status_warning_bg=#2B2111` 8.32:1）、`status_danger_fg=#FF7875`（7.19:1 / 6.43:1；on `status_danger_bg=#2A1215` 6.85:1）、`status_info_fg=#69B1FF`（8.19:1 / 7.33:1；on `status_info_bg=#111D2C` 7.55:1）。
- **DC-3（R1 异步隔离 HTML 审计技术实现 + W3C ACT/EARL 口径）**：`HtmlAccessibilityAuditorPort` 定义在 `src/domain/ports/` 且采用 `async def audit(...)` 签名，当前 R3 实现 `BeautifulSoupHtmlAccessibilityAuditor` 仅 `from bs4 import BeautifulSoup` 传 `"lxml"` 字符串（严禁 `import lxml` 防 mypy `import-untyped`），强制迭代前序 DFS 单遍预建 `all_tags`/`id_map`/`label_for_map`/`doc_order`/`hidden_tag_ids`/`tables_with_header` 保证 O(N)、`element` 从 `tag.name`+`tag.attrs` 按剩余预算提前截断构造 ≤120 字符；规则 1/2 采用 O(N) HTML5 §13.2.5 引号感知轻量标签扫描器 `_find_explicit_root_tags(html)` 检测显式标签并按完整 RFC 5646 校验 BCP 47；规则 3/4/5/6/7/10 统一遵循 WAI-ARIA 1.2 全 82 非抽象角色有序 `_effective_role`、AccName 1.1（`in_labelledby` + `visited_ids` 防环）、HTML5 §4.10.4 `<label>` 绑定与祖先链 `aria-hidden` 语义；规则 8 采用严格单遍 O(N) CSS Syntax L3 三态块栈（含 EOF 自动闭合与双端无引号 `url(...)`）、两阶段有界 BFS 选择器展开（总候选数 `<= 64`、`max_depth=8`、compound 结构合并、`:focus`/`*:focus` 归一至 `"*"`）、跨 `<style>` CSS Cascade L4 结合幺半群线段树合成键盘焦点流（`O((E+G) + E log G)` 消除 `O(B×G)` DoS）、三维 `outline` + 双支路 CSS Color 4 零 alpha 透明色 + `border`/`background` 简写覆写长写；规则 9 同步遵循 `!important` 与显式 `font-size` 优先；未来 Epic 21/22 引入浏览器栈后可零改动领域/应用层新增异步 `AxeCoreHtmlAccessibilityAuditor` 替换实现。
- **DC-4（路由挂 `/api/v1/accessibility/*`，OpenAPI 路径不带前缀，请求体四原则，不碰 `/api/v1/system` 与网关规则表）**：7-4 契约测试硬锁 `/api/v1/system` 三路径，7-3 硬锁 `src/domain/services/gateway_route_policy.py` 11+1 规则表，且 `test_arch_api_gateway.py` 对 `/api/v1` 路由做 admin 门双向对账。新 6 端点挂 `/api/v1/accessibility`、显式绑定与 `openapi.yaml` 一致的 `operation_id`、走 `default` 规则、不调用 admin 角色判定；`docs/api/openapi.yaml` 因 `servers[0].url` 已含 `/api/v1`，规范路径键不含前缀且不增顶层 `tags:` 块，`POST /validate/html` 显式声明内联 `413` 响应；`GET /tokens` 使用 `Literal["light", "dark", "high-contrast"]`（严格小写与 OpenAPI `enum` 对账）；全部 4 个请求侧模型（含嵌套 `ContrastPairSchema`）遵循 `ConfigDict(extra="forbid")` + 字段级 `StrictBool`/`StrictInt`/`StrictStr`（禁模型级 `strict=True`、禁 `ge`/`le`/`min_length`/`max_length`）；`PUT /preferences` 在路由层读取 `body.model_fields_set` 抛出领域 `ValidationError(201)` 拒绝空 `{}` 与显式 `null`。
- **DC-5（PG 偏好仓储原子幂等 UPSERT、正交 4 值枚举、惰性工厂与 SQLAlchemy 2.0 零 `Any` 行级缓存同步）**：对标 CSS Media Queries L5，将 `ColorVisionMode` 收窄为 4 值（高对比由 `high_contrast: bool` 单一真源独占）；实体时间字段使用私有 `_DefaultNow` 哨兵在 `__post_init__` 单次采样 `datetime.now(UTC)`（保证默认构造 `created_at == updated_at` 且支持仅传 `created_at` 自动对齐）、强归一 UTC 并复用 `timestamps.py::utc_now_after(self.updated_at)` 保障双单调递增（`with_updates` 对显式 `now` 先 `_ensure_utc_datetime` 再守 `norm_now >= self.updated_at`）、使用私有 `_UNSET` 哨兵；主键 `user_id` 不建 `users.id` 外键；仓储接收惰性 `session_factory_provider`（`lambda: resolver.resolve("session_factory")`），避免离线 CLI 拉起 PG 引擎（省 ~276ms 且防 `POSTGRES_PORT=""` 崩）；`upsert` 使用 `pg_insert(Model).values(...).on_conflict_do_update(index_elements=["user_id"], set_={...不含 created_at，updated_at 使用原子 func.greatest(Model.created_at, Model.updated_at, insert_stmt.excluded.updated_at)...}).returning(Model).execution_options(populate_existing=True)`（彻底消除冷启动并发首次 upsert 致 `updated_at < created_at` 崩溃，且 `populate_existing=True` 已原地全列刷新 Identity Map，严禁再调 `expire_all`/`expire(row)`）；`delete_by_user_id` 使用 `.returning(Model.user_id).execution_options(synchronize_session="fetch")` 按主键精确驱逐 Identity Map 不影响其他表实体；仓储严禁调 `commit()`，统一捕获 `(SQLAlchemyError, OSError)` 包装 `StorageError(103)`（放行无会话/无工厂的 `RuntimeError`）。
- **DC-6（CLI 轻量导入、`NO_COLOR` 行业规范、6 项共享选项与查询态退出码）**：`AccessibilityAdapter` 与 `accessible_formatter.py` 模块顶层纯 stdlib（`WcagComplianceService` 延迟至 `encode_status()` 内导入、`AccessibilityAdapter` 延迟至 `accessible_formatter.render()` 内导入），彻底切断 `src/domain/services/__init__.py` 105ms 级联导入；既有 `json`/`table`/`pretty` 均为纯 stdlib 实现零 ANSI 出力；`strip_ansi` 拆分为 OSC（含 C1 `\x9d`）与 DCS/SOS/PM/APC（含 C1 `\x90\x98\x9e\x9f`）两分支配 `(?=\x1b)|\Z` → 7/8-bit CSI → 2 字节 Fe 完整覆盖 ECMA-48；`create_cli_app()` 与独立 `accessibility_commands.build_app()` 均按 https://no-color.org/ 检测 `bool(os.environ.get("NO_COLOR"))`（任意非空串含 `"0"`/`"false"` 均生效，空串不启用）切换 `rich_markup_mode` 与 `pretty_exceptions_enable`；3 条子命令显式声明全部 6 项共享选项、返回 `-> int` 并对齐全仓 `CommandContext.command = "accessibility <subcmd>"` 口径（`table`/`pretty` 输出扁平摘要），统一经 `controllers/base.py::execute_command` 走查询态退出码 `0`；`audit-html` 落位 `real_runner` 以单一 `try/finally` 管理 `os.open(..., O_RDONLY|O_NONBLOCK)` + `fstat` 验 `S_ISREG` + `os.fdopen` 有界读取（前置拦空/NUL 路径）消除 FIFO 阻塞、fd 泄漏与 TOCTOU；`_run_coro` 先检测运行中事件循环再构造协程防未 await 告警。
- **DC-7（ReportLab PDF 无障碍增强实证 API）**：经本机 `poetry run python` 实测 `reportlab 4.5.1`（`types-reportlab` 零 mypy 报错），`SimpleDocTemplate(..., lang="zh-CN", displayDocTitle=True)` 原生写入 `/Catalog << /Lang (zh-CN) ... /ViewerPreferences ... >>` 与 `<< /DisplayDocTitle true >>`，零副作用且兼容全部既有 6-5b/6-11 测试。
- **DC-8（异常处理器修复向后兼容与边界声明）**：`exception_handlers.py` 抽取共享 `_sanitize_request_id(raw)` 对原始 `str(raw)`（**禁 `.strip()`**）直走 RFC 9110 可见 ASCII 白名单 `re.fullmatch(r"[\x21-\x7e]{1,128}", raw_str)`，在 `_extract_request_id` 与 `build_domain_error_response` 双入口共用并令 400/401/422/423/429/500 全出口统一附带 `X-Request-ID` 响应头；`_handle_pydantic_error` 使用 `json.loads(exc.json())`（含非 UTF-8 `bytes` 时回退 `exc.json(include_input=False)`）安全序列化并补 `headers={"X-Error-Code": "EXCEPTION_201", "X-Request-ID": request_id}`；`_handle_unexpected_error` 补 `"context": {}`、`"request_id": request_id` 与双响应头，使 `ExceptionHandlers` 全部出口与 `DomainErrorResponse`（`DomainErrorDetail.required == {"code", "message", "context"}`）100% 契约闭合；同步改写 `test_exception_handlers.py::TestHandleUnexpectedError.test_generic_exception_no_request_id` 存量反断言。**明确边界**：`src/interfaces/api/middleware/api_gateway.py:397-401`（缺 `"context": {}`，`7-5-DF1`）及 `exception_context.py:18-22`/`api_gateway.py:369`（入口未清洗 `X-Request-ID`，`7-5-DF2` 关联 `7-3-DF30`）按用户裁定 3c 范围不跨改，已全部登记于 `deferred-work.md`。
- **DC-9（零新异常码、零新领域事件）**：精准复用 7 类既有领域异常（`242`/`201`/`202`/`204`/`205`/`503`/`103`）与既有 56 条事件通道，保持模型极简不膨胀。
- **DC-10（适配器目录扁平化——OD-9）**：出站适配器已统一收拢至 `src/infrastructure/`，`src/interfaces/adapters/` 下不再保留仅单文件的空嵌套 `inbound_adapters/` 子目录，直接平铺为 `src/interfaces/adapters/accessibility_adapter.py` 并在 Task 0.8 同步更新 `docs/architecture/architecture.md §13.5`。

### 设计文档偏离声明（OD-1 ~ OD-10）

> 按项目 `deviation-declaration-od-numbering` 规范，统一使用 `OD-n` 前缀；每项外部归宿偏离均满足 **gap 四要素（描述 / 触发条件 / 归宿 / 承接方）** 及 **补偿控制**，归宿在外部的条目（`OD-1`/`OD-3`~`OD-8`/`OD-10`）同步登记于 `_bmad-output/implementation-artifacts/deferred-work.md`。

| 编号 | 偏离项 | 描述（规划原文 vs 落地形态） | 补偿控制与差距 | 触发条件 | 归宿与承接方 |
|---|---|---|---|---|---|
| **OD-1** | 浏览器真实 DOM 级无障碍验证移交前端专项 | `epics_v1.0.md` Story 7.5 与 `ux-design-specification.md:1458,1466-1470` 要求键盘 Tab 键序、2px 蓝色焦点环视觉、CSS `prefers-reduced-motion`、闪烁 `<3 次/秒`（WCAG 2.3.1）视觉检测、200% 浏览器缩放、溯源组件无障碍（卡片键盘访问/PDF 查看器读屏/Bounding Box 文字描述）、色盲调色板视觉滤波、NVDA/JAWS/VoiceOver 实测与 `axe-core`/WAVE 浏览器扫描；当前全仓零 React/TS/Node 前端工程且网关强制 `CSP: default-src 'none'`（用户裁定 #1） | 本 Story 交付后端 WCAG 2.1 AA 权威规则引擎、用户偏好 PG 持久化、三套实测合规色板与焦点/缩放/动效/闪烁频率/8 项快捷键令牌、离线 10 规则静态 HTML 审计器（异步 `HtmlAccessibilityAuditorPort` 可零改动替换 `axe-core`）、CLI `NO_COLOR`/屏幕阅读器格式与 PDF 元数据；差距为真实浏览器渲染与辅助技术人工实测 | Epic 21/22 Web 前端工程初始化并引入浏览器测试链时 | 外部归宿：前端集成与无障碍 E2E 专项 → 承接方：**Epic 21/22**（同步登记 `deferred-work.md`） |
| **OD-2** | `FR-IF-06` 占位编号 `Story 7.5b` 合并入 Story 7-5 | `epics_v1.0.md:551` FR Coverage Map 将 `FR-IF-06` 指向 `Story 7.5b`，但 Epic 7 正文、依赖图与 `sprint-status.yaml` 从未展开 `7-5b`（用户裁定 #2） | 参照 Story 7-1 合并 `7.1b` 先例，本 Story 合并覆盖 `FR-UI-17` + `FR-IF-06` + `NFR-ACC-01`（后端与现有触点本 Story 收口，前端交互随 OD-1 移交） | Epic 7 回顾或规划文档修订时同步修正 `epics_v1.0.md:687` Story 计数（9→8）及 FR 索引 | 内部闭环（无独立外部 Story）；前端部分随 OD-1 归 **Epic 21/22** |
| **OD-3** | UX 规格书色值 WCAG 对比度全量数学勘误 | `ux-design-specification.md:1212-1282,1425-1513` 存在多处实测不达标或误标：主蓝与焦点环 `#1890ff`（实测 3.24:1，宣称 4.5:1）、主色激活 `#40a9ff`（2.52:1）、警告 `#B86E00`（3.99:1，宣称 4.5:1）、RAG `#00875A on #f6ffed`（4.43:1）/`on #E6F7F1`（4.11:1）/`#d48806 on #fffbe6`（2.76:1）、评分色 `#D48806`/`#D46B08`/`#7CB305`（2.87/3.56/2.53:1）、次要文字 `#8c8c8c`（3.36:1）、边框 `#e8e8e8`（1.23:1，违 1.4.11 ≥3.0:1），及 `#00875A`（4.55:1）/`#C53030`（5.47:1）误标 AAA 通过（用户裁定 #3a） | 本 Story 权威 AA/AAA 色板全部采用数学实测达标色值（主蓝与焦点环 `#0958D9` 6.16:1、警告 `#8C5000` 6.44:1、成功 `#006644/#E6F7F1` 6.35:1、次要 `#6B6B6B` 5.33:1、边框 `#767676` 4.54:1 等），以单元测试逐对自证零误差（含 1.4.11 非文本 ≥3.0:1） | Epic 21 视觉设计稿与 Ant Design 5.x Theme Token 落地时 | 外部归宿：Web 前端视觉令牌同步 → 承接方：**Epic 21（Story 21.1）**（同步登记 `deferred-work.md`） |
| **OD-4** | PDF/UA 完整结构树超出开源 ReportLab 能力边界 | 完整 PDF/UA 需 Tagged PDF 语义树（`<H1>`/`<P>`/`<TH>`/`<Figure Alt>`），开源 `reportlab 4.5.1` 不原生支持 Tagged Structure Tree（用户裁定 #3b） | 本 Story 落地 ReportLab 原生支持的 `/Lang (zh-CN)` 与 `/ViewerPreferences /DisplayDocTitle true`，叠加既有 6-5b 三级书签 Outline、目录内链与 `[降级]`/`[数据缺失]` 纯文字标记 | 后续引入支持 Tagged PDF/UA 的渲染引擎（如 WeasyPrint/Chromium PDF 或商业 PDF/UA 库）时 | 外部归宿：文档渲染引擎升级专项 → 承接方：**V2 报告增强专项**（同步登记 `deferred-work.md`） |
| **OD-5** | 名义测试文件路径与悬空实施指南映射 | `epics_v1.0.md:2836-2841` 名义路径为 `tests/unit/interfaces/test_accessibility.py`、`test_accessibility_integration.py`、`tests/e2e/test_accessibility_e2e.py`，并指向 `sdd-tdd-fusion-guide.md` 中不存在的「接口层测试示例」小节（7-3 OD-15 / 7-4 OD-2 同款） | 按项目四目录功能性命名规范落位至 `tests/unit/{domain,application,infrastructure,interfaces}/`、`tests/contracts/`、`tests/integration/test_integration_accessibility.py`、`tests/acceptance/test_acceptance_accessibility.{feature,py}` 及 `tests/unit/architecture/test_arch_accessibility.py` | `tests/e2e/` 目录正式启用时 | 外部归宿：测试体系专项 → 承接方：**Story 7.7**（同 `7-4-OD-2`，同步登记 `deferred-work.md`） |
| **OD-6** | 接口层覆盖率 ≥85% 以逐文件自检承载 | `epics_v1.0.md` 要求接口层覆盖率 ≥85%，但 CI `scripts/check_coverage_gates.py` 仅校验 domain/application/infrastructure 三档 | 本 Story 在 Task 8 以 `coverage report --include=...` 逐文件 ≥85% 自检承载（延续 `7-4-OD-25`） | 门禁脚本增设 `src/interfaces` 独立档位时 | 外部归宿：测试体系专项 → 承接方：**Story 7.6 姊妹项 / 测试基建专项**（同 `7-4-OD-25`，同步登记 `deferred-work.md`） |
| **OD-7** | 存量冻结入口 `sisys-agent` 视图命令暂不反向改造 | `src/entrypoints/agent_cli.py`（冻结双栈）中的 `analyst-view` 仍含 Unicode 块进度条（`█`/`░`）且无 `--format accessible` | 本 Story 聚焦统一入口 `sisys`（全部统一命令支持 `NO_COLOR` 与 `--format accessible`），不修改已冻结的 `sisys-agent`；现有 `analyst-view` 已有中文文字 `(completed/total)` 并存编码 | `7-1-DF1` 将 `sisys-agent` 19 子命令迁移收敛至统一 `sisys` 入口时 | 外部归宿：CLI 双栈收敛专项 → 承接方：**`7-1-DF1` 既有锚位**（同步登记 `deferred-work.md`） |
| **OD-8** | 性能与并发门禁口径由前端按键映射为后端对等接口 | 原 Story 7.5 写「键盘导航响应延迟 P95<100ms / 并发≥50」（`prd.md:2018` `FR-UI-23` 快捷键 `<50ms`、`prd.md:2204` `FR-IF-05` 页面切换 `<100ms`）；无浏览器下前端按键延时归 OD-1 | 本 Story 以后端对等高敏接口承载：对比度校验、50KB 典型 HTML 静态审计与 `GET /api/v1/accessibility/tokens` 预热 5 次 + 30 次稳态采样 **P95 < 100ms**（乘 `SISYS_TEST_PARALLELISM`）+ **50 路并发（含 PG 偏好读取与令牌读取）100% 成功且连接无泄漏**，同时守卫统一 CLI 启动开销 P95 < 500ms 零回归 | Epic 21/22 前端实现键盘导航与快捷键响应实测时 | 外部归宿：前端性能与无障碍 E2E 专项 → 承接方：**Epic 21（Story 21.9）**（同步登记 `deferred-work.md`） |
| **OD-9** | 适配器目录扁平化（去掉 `inbound_adapters/` 嵌套） | `docs/architecture/architecture.md:2230-2234`（§13.5）规划路径为 `src/interfaces/adapters/inbound_adapters/accessibility_adapter.py` | 仓库出站适配器已统一归入 `src/infrastructure/`，`src/interfaces/adapters/` 不再保留单文件空嵌套，直接扁平落位于 `src/interfaces/adapters/accessibility_adapter.py`（同 Story 7-2 扁平 `api/v1/routes/` 先例），并在 Task 0.8 同步更新 `architecture.md §13.5` | Task 0.8 同步架构文档时闭环 | 内部闭环（Task 0.8 直接同步 `docs/architecture/architecture.md`） |
| **OD-10** | `epics`「API 可用性≥99%」与「E2E 测试覆盖率≥80%」口径映射 | `epics_v1.0.md:2823,2828` 列出生产级 SLO 指标「API 可用性≥99%」与「E2E 测试覆盖率≥80%」；当前无独立生产压测集群与 `tests/e2e/` 浏览器 E2E 目录 | API 可用性以 50 路并发 100% 成功率与 400/401/403/422/500 全异常一致性承载；E2E 覆盖率以全链路真实服务 BDD 验收测试（23 条场景覆盖 AC-1~AC-9）+ 整体 ≥80% / 分层 ≥85%~90% 覆盖率门禁承载 | `tests/e2e/` 启用或线上可观测 SLO 告警基建落地时 | 外部归宿：API E2E 测试与前端 E2E 专项 → 承接方：**Story 7.7 / Epic 21**（同步登记 `deferred-work.md`） |

### 前置留项核对（`deferred-work.md` 关联条目处置）

| 留项编号 | 摘要 | 与 Story 7-5 关系 | 本 Story 处置结论 |
|---|---|---|---|
| `7-1-DF1` | `sisys-agent` 19 子命令与 `--format` 统一收敛 | 关联（`analyst-view` Unicode 块进度条位于冻结入口） | 不触发本 Story 反向改造；经 `OD-7` 锚定随 `7-1-DF1` 迁移时同步改造 |
| `7-1-DF2` | `system`/`config` 辅助命令组剩余部分 | 关联（用户无障碍偏好 CLI 侧通过新增 `accessibility` 命令组承载） | 维持开放（`sisys config` 通用配置族不在本 Story 范围） |
| `7-1-DF3` | CLI 输出格式扩展（`ndjson`/`csv`）与交互熔断 | 直接关联（本 Story 将 `OutputFormat` 从 3 态扩至 4 态增 `accessible`） | 本 Story 仅新增 `--format accessible` 满足无障碍需求；`ndjson`/`csv` 与熔断维持开放 |
| `7-3-OD-7` | CORS 与 `OPTIONS` 预检策略（锚定 Epic 21/22） | 无直接触发（本 Story 无浏览器前端跨域请求） | 不触发，锚位维持 Epic 21/22 |
| `7-4-OD-1` | 无前端工程时后端交付 JSON API + CLI 范式 | 先例参考 | 本 Story 沿用相同范式，浏览器 DOM 级无障碍经 `OD-1` 同锚 Epic 21/22 |
| `7-4-OD-2` | `epics` 名义路径与 `tests/e2e/` 映射至 Story 7.7 | 直接关联 | 本 Story 沿用同款四目录功能性命名映射（`OD-5`） |
| `7-4-OD-25` | 接口层 ≥85% 覆盖率脚本档位缺失 | 直接关联 | 延续逐文件覆盖率自检承载（`OD-6`） |
| `7-4-DF1` | `main_cli.main()` 的 `load_dotenv` 污染进程环境 | **立项必避坑** | Task 5 所有 CLI 单测与 Task 8 CLI 验收场景禁止直调 `main_cli.main()`，仅经 `create_cli_app` + `CliRunner` |
| `7-4-DF7` | CI 并行环境下性能（余量型 CLI/路由门禁，`ci.yaml` 当前未设 `SISYS_TEST_PARALLELISM` 仅 `cr.yaml` 设）与隔离（全局窗口 checkpoint 门禁）抖动 | **立项必避坑** | Task 5 强制控制器模块级零重导入 + 双子进程 `sys.modules` 守卫保住 7-1 500ms 余量；Task 6 性能门禁支持 `SISYS_TEST_PARALLELISM` 且稳态基准留足余量（实测远低于 100ms），集成/验收均按 `user_id` + `xdist_group` 严格隔离 |

---

### AC 与架构/规划一致性五维校验表（依据 `docs/developer/story-ac-consistency-check.md`）

| 校验维度 | 校验项 | 规划/架构真源值（版本口径） | Story 7-5 落地值 | 一致性判定 |
|---|---|---|---|---|
| **默认值** | 焦点环宽度/样式、字体缩放、闪烁频率、API 端口 | `ux-design-specification.md`: `2px solid`、100%–200%、`<3次/秒`；`architecture.md`: FastAPI 端口 `8000`、PG 池 `5+10` | `focus_ring_width_px=2`（范围 `[2,6]`）、`font_scale_percent=100`（范围 `[100,200]`，`step=10` UI 建议）、`max_flash_frequency_hz=3`、不改默认端口与连接池 | ✅ 一致 |
| **性能阈值** | 响应延迟、并发与 CLI 启动 | `epics 7.5`（V1）: 键盘导航 P95 `<100ms`、并发 `≥50`、可用性 `≥99%`；`prd.md:2018` `FR-UI-23`（P0）: 快捷键 `<50ms`；`prd.md:2204` `FR-IF-05`（P1）: 页面切换 `<100ms`；`architecture.md §1.4`（V1）: CLI `<500ms` | 后端对等高敏接口 P95 `<100ms * SISYS_TEST_PARALLELISM`、50 并发 100% 成功且 PG 池零泄漏、CLI 框架 P95 `<500ms` 零回归（前端按键/快捷键 `<50ms` 与页面切换 `<100ms` 经 OD-8 归 Epic 21 Story 21.9） | ✅ 一致（已立 OD-8/OD-10） |
| **命名一致性** | 模块路径、API 前缀、端口名、表名 | `architecture.md §13.5`: `accessibility_adapter.py`；既有 `/api/v1/*`；既有 `pdf_renderer`；PG 复数蛇形表名 | `src/interfaces/adapters/accessibility_adapter.py`（OD-9 同步 §13.5）、`/api/v1/accessibility/*`（OpenAPI 键去前缀）、`accessibility_preference_repository`/`html_accessibility_auditor`/`accessibility_service`、`accessibility_preferences` | ✅ 一致（已立 OD-9） |
| **架构与安全策略** | 六边形分层、网关规则、认证隔离、零新异常/事件 | `.importlinter` 5 契约；`gateway_route_policy.py` `default` 规则（`AUTHENTICATED` + `IP_AND_USER` + `2MiB`）；零新事件/异常优先 | 严格 R1–R4 分层、domain 零外部依赖、走网关 `default` 零 admin 判定、按 `current_user.user_id` 强隔离、复用 7 类标准异常、维持 56 事件通道 | ✅ 一致 |
| **合规标准口径** | WCAG 2.1 AA / PDF/UA / `NO_COLOR` | `prd.md` `FR-UI-17`/`FR-IF-06`/`NFR-ACC-01`（WCAG 2.1 AA 4.5:1 / 大文本 3:1 / 非文本 3:1 / H67 / ACT） | W3C 2.1 `0.04045` 未舍入精确比值、UX 色板全量数学勘误（OD-3）、10 规则对齐 H67/ACT/AccName/EARL、ReportLab `/Lang`+`DisplayDocTitle`（OD-4）、no-color.org | ✅ 一致（已立 OD-1/3/4） |

### 范围边界表（本 Story 交付 vs 明确移交）

| 维度 | 本 Story（7-5）明确交付 | 明确不在本 Story 范围（归宿锚点） |
|---|---|---|
| **规则引擎与色板** | 领域纯 stdlib WCAG 2.1 AA/AAA 对比度引擎、3 套实测达标不可变色板（17 标准键）、1.4.11 非文本自证、8 项快捷键与闪烁策略令牌 | React/Ant Design 5.x 前端 Theme Token 渲染与色盲滤镜视觉生效（OD-1/OD-3 → Epic 21） |
| **用户偏好存储** | `AccessibilityPreference` 实体（4 值 `ColorVisionMode` + 正交 `high_contrast`）、Alembic `021`、PG 原子 UPSERT 双模式仓储 | 前端偏好设置面板 UI 与本地 `localStorage` 缓存同步（OD-1 → Epic 21/22） |
| **静态合规审计** | 异步 R1 `HtmlAccessibilityAuditorPort` + R3 `BeautifulSoup` 10 规则 EARL 三态静态审计器 | 无头浏览器 DOM 渲染、`axe-core`/WAVE/NVDA/JAWS/VoiceOver 人工实测（OD-1 → Epic 21/22） |
| **多触点接口** | 6 个 `/api/v1/accessibility/*` 端点、422/500 统一异常修复、`AccessibilityAdapter`、CLI `NO_COLOR` + `--format accessible` + `sisys accessibility` 3 子命令、PDF `/Lang`+`DisplayDocTitle` + 白标对比度校验 | 冻结入口 `sisys-agent` 改造（OD-7 → `7-1-DF1`）、Tagged PDF/UA 结构树（OD-4 → V2 报告专项）、`tests/e2e/` 浏览器套件（OD-5/OD-10 → Story 7.7） |

### 全仓回归面清单（既有守护测试影响评估）

| 既有守护测试 / 资产 | 影响判定 | 联动动作 / 零影响前提 |
|---|---|---|
| `tests/unit/interfaces/api/test_app.py` (`_PROTECTED_OPERATIONS`) | **须同步修改** | 新增 6 条 `/api/v1/accessibility/*` 受保护操作并过 `TestRuntimeAuthMatrix` 双向对账 |
| `tests/unit/interfaces/api/test_exception_handlers.py` | **须同步修改** | 改写 `TestHandleUnexpectedError.test_generic_exception_no_request_id` 存量反断言并新增 `TestAccessibilityErrorConsistency` |
| `tests/unit/interfaces/cli/test_cli_framework.py` | **须同步修改** | `TestParamsModuleContract.test_format_option_is_enum_choice` 枚举集合更新为 4 态（含 `"accessible"`） |
| `tests/unit/interfaces/cli/test_cli_formatters.py` | **回归验证** | 同步更新 `formatters/__init__.py` `__all__` / 报错文案 / `allowed` 后全绿无回归 |
| `tests/unit/architecture/test_arch_api_gateway.py` | **零改动前提守卫** | 6 端点走 `default` 规则且**不调用 `has_role("admin")`/`has_any_role("admin")`**，不改 `gateway_route_policy.py` |
| `tests/contracts/test_api_contract_api_gateway.py` | **零改动前提守卫** | 6 端点 `openapi.yaml` 严禁操作级 `$ref: '#/components/responses/...'` 且禁 `nullable: true` |
| `tests/contracts/test_api_contract_health_dashboard.py` & `test_api_contract_rest_api.py` | **零改动回归** | 不触碰 `/api/v1/system` 三路径与 `_RECONCILED_PATHS` |
| `tests/unit/architecture/test_sqlalchemy_architecture.py` & `test_hexagonal_architecture_constraints.py` | **零改动前提守卫** | `src/domain/` 零第三方导入且全文（含注释/docstring）严禁出现 `sqlalchemy` 字串 |
| `tests/acceptance/test_acceptance_unified_cli.py` | **零改动性能回归** | 新增 CLI 模块零顶层重导入，守住 500ms P95 固定预算；`main.py::_APP_HELP` 同步为「八模块」 |
| `tests/unit/infrastructure/reporting/` & 品牌模板测试 | **零改动回归** | `SimpleDocTemplate` 仅增 `lang`/`displayDocTitle` 两个 ReportLab 原生参数，既有 6-5b/6-11 测试全绿 |
| `tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py` | **零改动前提守卫** | 裁定 3c 仅修复 `exception_handlers.py`，不改 `api_gateway.py:399` 独立 500 兜底分支（该单测 L871 精确字典等值锁定，独立缺口归 `7-5-DF1`） |
| `tests/unit/domain/exceptions/` (`test_error_code_uniqueness.py`, `test_code_ranges.py`) | **零改动回归** | 零新异常码，不修改 `_code_ranges.py` 与 `EXCEPTION_HTTP_MAP` |

### 文档同步清单（Task 0.3 / 0.7 / 0.8）

| 目标文档 | 同步章节 / 内容 | 负责 Subtask |
|---|---|---|
| `docs/api/openapi.yaml` | 新增 4 路径（`/accessibility/preferences`, `/accessibility/tokens`, `/accessibility/validate/contrast`, `/accessibility/validate/html`）6 operation 与 Pydantic/OpenAPI 3.1 Schema（无顶层 `tags:`，请求模型带 `additionalProperties: false`，无 `nullable: true`，内联错误 response） | Subtask 0.3 |
| `_bmad-output/implementation-artifacts/deferred-work.md` | 同步 `7-5-OD-1`/`3`~`8`/`10`（含 gap 四要素）、`7-5-DF1` 与前置留项核对（含 `7-1-DF3`/`7-4-OD-2`/`7-4-DF7`）；Task 8.5 补收尾「已落档」注记 | Subtask 0.7 / 8.5 |
| `docs/architecture/architecture.md` | §13.5 将 `src/interfaces/adapters/inbound_adapters/accessibility_adapter.py` 扁平化更新为 `src/interfaces/adapters/accessibility_adapter.py`（OD-9 闭环），并参照 Story 7-4 补注新增 CLI/API 模块 | Subtask 0.8 |
| `docs/architecture/interface-design.md` | **§4.3** 补 `4.3.9 sisys accessibility` 命令清单；**§4.5** 输出格式规范表增 `accessible`；**§8.2** 补 `/accessibility/*`（不带 `/api/v1`）；**§13.3** 补 `/api/v1/accessibility/*` 6 端点；**§13.4** 补后端 WCAG 2.1 AA 引擎、偏好持久化与 PDF/CLI 适配说明 | Subtask 0.8 |

### BDD 验收场景规划清单（`test_acceptance_accessibility.feature` — 23 条场景）

| 场景编号 | 对应 AC | 场景摘要 | 运行层级与外部依赖 | 隔离与特殊约束 |
|---|---|---|---|---|
| `S-01` | AC-1 | WCAG 2.1 对比度精确计算与 `4.496` 未舍入边界、UX 旧色值 `#1890FF`/`#B86E00` 判不达标 | 领域服务真实实例（零外部依赖） | 纯内存 |
| `S-02` | AC-1 | 查询 `light`/`dark`/`high-contrast` 三套权威令牌并逐对验证文本与 1.4.11 非文本对比度及 8 项快捷键 | 领域/应用服务真实实例（零外部依赖） | 纯内存 |
| `S-03` | AC-2 | `AccessibilityAdapter` 9 态双重编码（含 `light`/`dark`/`high-contrast` 三套主题同源切换）、未知码回退 `unknown` 与四级屏幕阅读器错误摘要（400/422/领域 `ValidationError`/`EntityValidationError`） | 接口适配器真实实例（零外部依赖） | 纯内存 |
| `S-04` | AC-2 | 异常处理器 422（`PydanticValidationError`）响应头含 `X-Error-Code: EXCEPTION_201` 探针验收 | 最小真实 `FastAPI` + `ExceptionContextMiddleware` + `register_exception_handlers`（零 mock） | `ASGITransport` |
| `S-05` | AC-2 | 异常处理器 500（未预期异常）响应体含 `request_id` + `error.context={}` 且头含 `X-Error-Code: EXCEPTION_999` + `X-Request-ID` | 同上最小真实探针应用（零 mock） | **必须 `ASGITransport(raise_app_exceptions=False)`** |
| `S-06` | AC-3 | 合规完整 HTML 文档通过全部 10 条规则（含 H67 装饰图 `alt=""` 与 `:focus:not(:focus-visible)` 豁免）返回 `passed=True`、`pass_rate=100.0`、`len(checked_rules)==10`、`inapplicable_rules==()` | 真实 `BeautifulSoupHtmlAccessibilityAuditor`（零外部依赖） | 纯内存 |
| `S-07` | AC-3 | 含 5 类 `ERROR` 违规（缺 `alt`、空表单标签、仅 `<caption>` 无 `<th>`、裸 `:focus { outline: none }`、低对比度内联样式，其余 5 规则合规）的 HTML 文档返回 `passed=False` 并按 `rule_id` 集合精确相等定位 | 真实审计器（零外部依赖） | 纯内存 |
| `S-08` | AC-3 | **独立 `WARNING` 场景（防 ERROR 互掩）**：仅含标题跳级（`<h1>`→`<h3>`）其余全项合规的 HTML 文档返回 `passed=True`、`pass_rate=100.0` 且 `issues` 含 `AuditSeverity.WARNING` | 真实审计器（零外部依赖） | 纯内存 |
| `S-09` | AC-3 | HTML 片段（无 `<html>`/`<head>`/`<table>`）经剥注释 raw 标签检测正确归入 `inapplicable_rules`（不受 `"lxml"` 补全误报），纯文本 `<p>ok</p>` 不除零返回 `pass_rate=100.0` | 真实审计器（零外部依赖） | 纯内存 |
| `S-10` | AC-4 | 首次未配置用户读取返回默认态（`is_default=True`、`created_at == updated_at` 零写库）；首次 `PUT` 落库确立 `T1`，第二次局部 `PUT` 保留 `T1` 且 `updated_at >= T1`；`DELETE` 重置恢复默认 | 真实 PG + 按需 `Given` 探活/迁移（`@pytest.mark.database`） | 随机 `user_id` + teardown 按 `user_id` 清理 |
| `S-11` | AC-4 | 实体不变量拦截非法 `font_scale_percent`（99/201）、`focus_ring_width_px`（1/7）、4 值闭集拒旧值 `"high_contrast"` 与裸 `str`、及 `updated_at < created_at` 抛 `EXCEPTION_242`；非 UTC `+08:00` 归一 UTC | 领域实体真实构造（零外部依赖） | 纯内存 |
| `S-12` | AC-5 | 已认证用户端到端调用 `GET`/`PUT`（两次验保留 `created_at`）/`DELETE /api/v1/accessibility/preferences` 并验证用户 A/B 严格隔离与 `Z` 结尾 UTC 时间戳 | `create_app()` 前置 `JWT_SECRET_KEY` 兜底 + PG 探活迁移 `Given` + Redis 探活 `Given`（`@database` + `@redis`） | 独立 `_fresh_peer()` + 随机双 `user_id` + teardown 清双用户行与 `ip`/双 `user` 限流键 |
| `S-13` | AC-5 | 已认证用户调用 `GET /tokens`、`POST /validate/contrast`（含 `pairs` 与 `brand_colors`[验 `role→label` 嵌套映射与 `all_passed_aaa` 聚合不含 `grid_advisory`]）、`POST /validate/html`（含 body `<script>` 不误杀）均返回 200 | `create_app()` 前置 `JWT_SECRET_KEY` 兜底 + Redis 探活 `Given`（`@redis`，零 PG TCP IO，但 `SessionMiddleware` 仍经 `POSTGRES_*` 构造 `AsyncEngine`，teardown 须 `_clear_resolver_caches()` 关池） | 独立 `_fresh_peer()` + 清 `ip`/`user` 限流键 |
| `S-14` | AC-5 | 异常路径 401：未携带 Bearer Token 访问受保护端点返回 401 `EXCEPTION_205` + `WWW-Authenticate: Bearer` | `create_app()` 前置 `JWT_SECRET_KEY` 兜底 + Redis 探活 `Given`（`@redis`） | 独立 `_fresh_peer()` + 清匿名 `ip:<peer>` 限流键 |
| `S-15` | AC-5 | 异常路径 400：区分两类 `context` 结构——`未知键`/`非法 ?theme` 走 `RequestValidationError` 返 400 `EXCEPTION_201`（`context.validation_errors`）；`PUT {}`/显式 `null`/空 HTML 走领域 `ValidationError` 返 400 `EXCEPTION_201`（`context.{field,reason}`）；数值越界走实体返 400 `EXCEPTION_242`（`context.{entity,field,value}`，须过 PG 读现状） | `create_app()` 前置 `JWT_SECRET_KEY` 兜底 + PG 探活迁移 `Given` + Redis 探活 `Given`（**`@database` + `@redis`**） | 独立 `_fresh_peer()` + 清 `ip`/`user` 限流键 |
| `S-16` | AC-5 | 异常路径 403：带有效 Bearer Token 请求 `?theme=<script>alert(1)</script>` 被网关阶段 3 拦截返回 403 `EXCEPTION_503` | `create_app()` 前置 `JWT_SECRET_KEY` 兜底（`create_app()` 装配期构造未建连引擎对象但阶段 3 截断零 TCP IO，不标 `@database`/`@redis`） | 独立 `_fresh_peer()`，不登记 Redis/PG 清理，`monkeypatch.undo()` 后仅做零 IO `_evict_resolver_caches()` |
| `S-17` | AC-6 | `NO_COLOR=1` 及 `NO_COLOR=0` 与 `FORCE_COLOR=1` 并存下 `create_cli_app()` 帮助与命令输出零 `\x1b[`（配 `NO_COLOR=""` 阳性对照） | `create_cli_app` + `CliRunner`（零外部依赖，禁 `main_cli.main()`） | `monkeypatch` 隔离环境变量 |
| `S-18` | AC-6 | `--format accessible` 屏幕阅读器线性输出（零竖线/空值转「无」/序号前缀不变量）与 `sisys accessibility tokens`/`check-contrast`/`audit-html` 真实执行（依赖惰性 `session_factory_provider` 零 PG 构造） | `create_cli_app(resolve)` + `CliRunner`（零外部依赖） | `tmp_path` 临时文件 + `finally` 裸双清并 `set_event_loop(_shared_loop())` 复位 |
| `S-19` | AC-6 | `sisys accessibility audit-html --file /missing.html --dry-run` 零磁盘 IO 零 resolve 短路；真实执行经原子 `os.open(O_NONBLOCK)+fstat+fdopen` 拦截不存在/目录/FIFO（`NotFoundError 202`）、无读权限（`PermissionDeniedError 204`）、超 2 MiB/非 UTF-8/NUL 路径（`ValidationError 201`） | `create_cli_app` + `CliRunner`（零外部依赖） | `result.exception` 断言 + `finally` 复位循环 |
| `S-20` | AC-7 | ReportLab 渲染默认与三套白标 PDF 均含 `/Lang (zh-CN)` 与 `/DisplayDocTitle true`，且 `audit_brand_colors()` 精确匹配三预设真值矩阵（`corporate-blue`/`burgundy` `AA=True, AAA=True`；`graphite` `AA=True, AAA=False`；`grid_advisory` 按 `UI_COMPONENT` 均 `<3.0` 不拖累布尔聚合） | 真实 `ReportLabPdfRenderer` + `AccessibilityService`（零外部依赖） | 纯内存 bytes |
| `S-21` | AC-8 | 50KB 典型 HTML 审计（与 Subtask 6.5 共用构造器）与 `GET /tokens` P95 < `100ms * SISYS_TEST_PARALLELISM` 及 50 路并发（独立 `user_id`/`peer` 覆 PG 偏好读取）100% 成功 | `create_app()` 前置 `JWT_SECRET_KEY` 兜底 + PG 探活迁移 `Given` + Redis 探活 `Given`（`@database` + `@redis`） | 每段独立 `_fresh_peer()` + `user_id`（单用户 ≤50）+ 退 `AsyncClient` + `sleep(0)` 后查 `pool.checkedout()` |
| `S-22` | AC-9 | 收尾验收场景 1：新增源码/迁移（18+1）、修改既有源码（8）与修改既有文档（3）清单与 Story `File List` 双向一致 | 仓库文件系统只读核验 | 非空与下限计数守卫 |
| `S-23` | AC-9 | 收尾验收场景 2：新增测试（14 `.py` + 1 `.feature`）与修改既有测试（3）清单双向一致、14 个新增 `.py` 收集用例数 > 0、`.feature` 全量绑定（`test_cli_framework.py` 专属标识为 `test_format_option_is_enum_choice` 内的 `"accessible"`） | 子进程 `pytest --collect-only` + AST 核验 | 严禁把 `.feature` 送入 `--collect-only` |

### 长状态时间线推演与经推演证伪（不成立）疑点留痕（Round 3）

**用户偏好 7 步长状态生命周期推演：**

| 步骤 | 操作 | 落库/状态与不变量 | 实施防坑口径 |
|---|---|---|---|
| 1 | 未配置 `GET` | 零写入；`is_default=True`，内存临时 `created_at == updated_at == T0` | 不可把 `T0` 当作后续持久化的 `created_at` 基线 |
| 2 | 等值 `PUT` | 显式保存落库 1 行；`is_default=False`，确立持久 `created_at=T1`、`updated_at=T2>=T1` | 首次写入后才确立持久 `created_at=T1` |
| 3 | 局部 `PUT` | `ON CONFLICT DO UPDATE`（不含 `created_at`）；`created_at==T1`、`updated_at=T3>=T2` | `with_updates` 锚 `utc_now_after(self.updated_at)` 防墙钟回拨使 `T3<T2` |
| 4 | 并发双 `PUT` | 全行 read-merge-upsert LWW 幂等；无竞态错、DB 恰 1 行、保留 `T1` | 禁断言双独立字段同时保留；验双成功 + `created_at==T1` + 终态为二者之一 |
| 5 | `DELETE` | 删行返 `True` + `.execution_options(synchronize_session="fetch")` 按主键精确驱逐；返回默认态 `is_default=True` | 同会话后续 `GET` 不命中旧 Identity Map 且不影响其他表 ORM 实体 |
| 6 | 再次 `DELETE` | 删行返 `False`（不抛 404）；返回默认态 `is_default=True`，HTTP 200 | 幂等闭环无副作用 |
| 7 | 再 `GET` | 查得 `None`，零写入；返回默认态 `is_default=True` | 生命周期完全复位，零残留 |

**经 Round 3 实测与推演证伪（不成立 / 无风险）的 6 条疑点留痕：**
1. **50KB HTML 静态审计能否达 `P95 < 100ms`？** → **实测安全**：49.4KB / 404 DOM 节点完整文档经 `BeautifulSoup(html, "lxml")` + 10 规则全量扫描，预热 5 次 + 30 次采样实测 `median=7.49ms`、**`P95=9.47ms`**（>10× 余量）。
2. **真实 JWT 验签是否需向 PG `users` 表插测试用户？** → **证伪**：`auth_service_impl.py:232-248` 仅本地验签 + 查 Redis 黑名单，且 `accessibility_preferences` 无 `users.id` 外键，直签 JWT 即可。
3. **`SessionMiddleware` 是否会让 `S-13`/`S-14`/`S-16` 触发真实 PG 连接？** → **证伪（带边界限定）**：`create_app()` 在 `api_app.py:105,124` 装配期即向 `resolver._instances` 构造未建连的引擎/客户端对象（零 TCP IO，实测 `S-16` 在不可达端口 `59999`/`59998` 下仍稳定返 `403 EXCEPTION_503`）；`ApiGatewayMiddleware` 在 `SessionMiddleware` 外层，401/403 不进 `SessionMiddleware`，`S-13` 进入后亦零 SQL、零 PG TCP IO。因此全部 `create_app()` 场景仅依赖语法合法的默认 `POSTGRES_*` 环境变量（不发起 PG TCP 建连），`S-13` teardown 走 `_clear_resolver_caches()` 关池，`S-16` 走零 IO `_evict_resolver_caches()`。
4. **新增 `/api/v1/accessibility/*` 是否破坏 `test_arch_rest_api.py` 或 `test_arch_api_gateway.py`？** → **证伪**：前者仅锁 7-2 冻结 9 模块字典，后者仅对账调用 `has_role("admin")` 端点，本 Story 走 `default` 零 admin 判定无冲突。
5. **CLI 扩展 `OutputFormat` 与挂第 8 组是否炸 `test_cli_formatters.py` 或 `test_cli_framework.py` 模块计数？** → **证伪**：`test_cli_formatters.py` 不锁 `allowed` 报错文案，`test_cli_framework.py` 仅做 `_SIX_MODULES` 子集包含断言。
6. **默认 PG 池（5+10=15）能否承接单段 50 并发 `GET /preferences`？** → **证伪（可承接）**：`pool_timeout=30s` 足够承接 50 路毫秒级主键查询，配合独立 `user_id`/`peer`（单用户 ≤50 避 `user_burst=100`）零 429 零泄露。

### 最新技术与业界标准参考（Sources）

- **W3C WCAG 2.1 Recommendation（对比度公式 `0.04045` 勘误与 SC 1.4.3 / 1.4.11 / 2.3.1 / 2.4.7）**：[https://www.w3.org/TR/WCAG21/](https://www.w3.org/TR/WCAG21/)
- **W3C WCAG 2.1 Technique H67（装饰性图像使用空 `alt=""` 且无 `title`）**：[https://www.w3.org/WAI/WCAG21/Techniques/html/H67](https://www.w3.org/WAI/WCAG21/Techniques/html/H67)
- **W3C ACT Rule `23a2a8`（Image has non-empty accessible name）**：[https://www.w3.org/WAI/standards-guidelines/act/rules/23a2a8](https://www.w3.org/WAI/standards-guidelines/act/rules/23a2a8)
- **W3C Understanding SC 2.4.7 Focus Visible（及 `:focus:not(:focus-visible)` 现代实践）**：[https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html)
- **Deque axe-core Rule `heading-order`（`best-practice` / `moderate` 分级依据）**：[https://dequeuniversity.com/rules/axe/4.8/heading-order](https://dequeuniversity.com/rules/axe/4.8/heading-order)
- **Deque axe-core Rule `skip-link`（目标锚点存在性校验依据）**：[https://dequeuniversity.com/rules/axe/4.7/skip-link](https://dequeuniversity.com/rules/axe/4.7/skip-link)
- **NO_COLOR 行业规范（非空即禁用 ANSI 颜色，空串不生效）**：[https://no-color.org/](https://no-color.org/)

### 项目结构说明 Project Structure

```
.\
├── deploy/postgresql/alembic/versions/
│   └── 021_accessibility_preferences.py                     # [新增] accessibility_preferences 表迁移（down_revision=020）
│
├── docs/
│   ├── api/
│   │   └── openapi.yaml                                     # [修改] 新增 4 路径（去 /api/v1 前缀）6 operation 与 OpenAPI 3.1 Schema
│   └── architecture/
│       ├── architecture.md                                  # [修改] §13.5 同步扁平适配器路径（OD-9）及新增 CLI/API 模块
│       └── interface-design.md                              # [修改] §4.3/§4.5/§8.2/§13.3/§13.4 同步命令、accessible 格式、端点与 WCAG 引擎
│
├── src/
│   ├── composition_root.py                                  # [修改] 注册 3 个无障碍端口（全部指向 config 工厂）
│   ├── entrypoints/
│   │   └── api_app.py                                       # [修改] 挂载 create_accessibility_router()
│   │
│   ├── domain/                                              # 领域层（零外部依赖）
│   │   ├── entities/
│   │   │   └── accessibility_preference.py                  # [新增] AccessibilityPreference 实体与不变量（4 值色觉模式）
│   │   ├── ports/
│   │   │   ├── accessibility_preference_repository.py       # [新增] R1 偏好仓储基础端口 Protocol（async）
│   │   │   └── html_accessibility_auditor.py                # [新增] R1 HTML 静态无障碍审计基础端口 Protocol（async）
│   │   ├── services/
│   │   │   └── wcag_compliance_service.py                   # [新增] WCAG 2.1 AA/AAA 对比度、三套色板与双重编码服务
│   │   └── value_objects/
│   │       └── accessibility.py                             # [新增] ColorHex/ContrastEvaluation/DualEncodedStatus/HtmlAuditReport 等
│   │
│   ├── application/                                         # 应用层
│   │   ├── ports/
│   │   │   └── accessibility.py                             # [新增] R2 AccessibilityServicePort、冻结 DTO 与上限常量
│   │   └── services/
│   │       └── accessibility_service.py                     # [新增] AccessibilityService 编排实现（组合注入 R1 端口）
│   │
│   ├── infrastructure/                                      # 基础设施层
│   │   ├── accessibility/
│   │   │   ├── __init__.py                                  # [新增] 无障碍基础设施包导出
│   │   │   └── bs4_html_auditor.py                          # [新增] R3 BeautifulSoup("lxml") 10 规则 EARL 三态静态审计实现
│   │   ├── config/
│   │   │   └── accessibility.py                             # [新增] 3 个端口 build_*(resolver) 装配工厂（组合根零私有函数）
│   │   ├── reporting/
│   │   │   └── reportlab_pdf_renderer.py                    # [修改] SimpleDocTemplate 增补 lang="zh-CN", displayDocTitle=True
│   │   └── storage/postgresql/
│   │       ├── models/
│   │       │   ├── __init__.py                              # [修改] 导出 AccessibilityPreferenceModel
│   │       │   └── accessibility_preference.py              # [新增] AccessibilityPreferenceModel ORM
│   │       └── repository/
│   │           └── accessibility_preference_repository.py   # [新增] R3 PostgreSQL 双模式会话 + RETURNING UPSERT 仓储
│   │
│   └── interfaces/                                          # 接口层（零 infrastructure/composition_root/entrypoints 依赖）
│       ├── adapters/
│       │   ├── __init__.py                                  # [新增] 入站适配器包导出
│       │   └── accessibility_adapter.py                     # [新增] R4 WCAG 双重编码、四级屏幕阅读器错误摘要、CLI 线性无障碍输出与 NO_COLOR
│       ├── api/
│       │   ├── accessibility.py                             # [新增] 6 个 /api/v1/accessibility/* 端点与 Pydantic 模型
│       │   └── exception_handlers.py                        # [修改] 修复 422 补 X-Error-Code 与 500 补 context/request_id/X-Request-ID
│       └── cli/
│           ├── _params.py                                   # [修改] OutputFormat 新增 ACCESSIBLE = "accessible"
│           ├── main.py                                      # [修改] NO_COLOR 感知抑制 rich 色彩、_APP_HELP 八模块文案并挂载 accessibility 命令组
│           ├── commands/
│           │   └── accessibility_commands.py                # [新增] sisys accessibility tokens/check-contrast/audit-html
│           ├── controllers/
│           │   └── accessibility_controller.py              # [新增] 轻量控制器（模块级零重导入，PORT_NAME="accessibility_service"）
│           └── formatters/
│               ├── __init__.py                              # [修改] 注册 accessible 格式化器分发并同步 __all__/allowed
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
    │   │   └── services/test_wcag_compliance_service.py     # [新增] 对比度、三套色板自证与双重编码单测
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
        ├── test_acceptance_accessibility.feature            # [新增] Gherkin 中文验收场景（AC-1~AC-9，23 场景）
        └── test_acceptance_accessibility.py                 # [新增] 显式 @scenario BDD 步骤实现与收尾清单对账
```

### 前一个故事学习经验 Lessons Learned from Previous Story

**来源:** [Story 7-4: 健康度仪表盘](./7-4-health-dashboard.md)（2026-12-12 `done`，五轮代码审查 76 项修复收敛）及 Epic 7 前序故事（7-1/7-2/7-3）

**关键学习/Key Learnings:**
1. **CLI 启动路径模块级重导入教训**：`create_cli_app()` 每次启动会加载全部命令组。7-4 在 `system_controller.py` 顶层导入响应模型导致单组耗 305ms，击穿 7-1 的 P95 < 500ms 门禁。必须将 Web/应用/重库导入全部放入函数体内延迟加载并配双子进程 `sys.modules` 守卫。
2. **`main_cli.main()` `.env` 污染测试隔离缺口（`7-4-DF1`）**：CLI 单测与验收绝不可调用 `main_cli.main()`，否则 `load_dotenv` 污染进程 `os.environ` 导致后续条件注册类契约测试假红 18 项。
3. **全仓隐式联动守卫**：新增 `/api/v1/*` 端点会触发 `test_app.py::_PROTECTED_OPERATIONS` 对账；`openapi.yaml` 路径不含 `/api/v1` 前缀且无顶层 `tags:` 块，不得在操作级写 `$ref: '#/components/responses/...'`（触发 `test_api_contract_api_gateway.py`）且禁止 `nullable: true`；`/api/v1/system` 路径集合被 7-4 契约测试硬锁，新资源必须独立前缀（`/api/v1/accessibility`）。
4. **枚举上界与数值边界单一真源 + 符号锚（7-4 Round 5）**：批量输入上限（`MAX_CONTRAST_BATCH_PAIRS=100`、`MAX_HTML_AUDIT_CHARS=512_000`）必须落成单一真源常量并配边界测试；文档/测试跨引用一律用符号锚（`module::Class.method`）而非行号锚，避免插行漂移。
5. **验收与集成禁用 `unittest.mock` & 防缓存假绿**：验收用显式 `@scenario` + 末尾 `test_feature_scenarios_all_bound()` + 文件级共享事件循环 + 逆序清理；收尾自检一律使用 `ruff check --no-cache` 与 `mypy --no-incremental` 避免缓存过期误判。
6. **API 测试禁止 `TestClient` 测中间件/并发**：异步并发与中间件测试统一用 `httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")`；500 探针必须加 `raise_app_exceptions=False`。

**应用到本故事/Applied to This Story:**
- [x] `accessibility_adapter.py` / `accessibility_controller.py` / `accessibility_commands.py` / `accessible_formatter.py` 严守模块级零重导入并加双子进程 `sys.modules` 守卫（Task 5）
- [x] CLI 单测与验收严格通过 `create_cli_app` + `CliRunner` 验证，零 `main_cli.main()` 调用（Task 5 / Task 8）
- [x] 同步更新 `test_app.py::_PROTECTED_OPERATIONS`，端点挂 `/api/v1/accessibility` 且走 `default` 网关规则不改路由表、不调 admin 角色判定（Task 4）
- [x] OpenAPI 3.1 路径去 `/api/v1` 前缀、禁顶层 `tags:`、禁 `nullable: true`、400/401/403/413 内联 response 引用 `DomainErrorResponse`（Task 0 / Task 4）
- [x] 链路接线断言清单 `W-01`~`W-12` 全部使用符号锚并在 `test_arch_accessibility.py` 做显式逐行双向对账（Task 0 / Task 7）
- [x] 性能门禁全乘 `SISYS_TEST_PARALLELISM`，收尾用 `--no-cache` / `--no-incremental` 复核（Task 6 / Task 8）

---

## 🤖 开发代理记录 Dev Agent Record

### 使用模型 Agent Model Used

| 配置项 | 值 |
|---|---|
| **Model** | Claude Fable 5 (glm-5.4[1m]) |
| **Version** | bmad-dev-story + bmad-code-review Round 1–5 (template v2.9.0) |
| **Execution Date** | 2026-12-13 ~ 2026-12-14（Dev Story + Code Review Round 1–5 五轮收敛） |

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
- [x] AC 与架构/规划五维一致性校验表（依据 `docs/developer/story-ac-consistency-check.md`）已完成并落表
- [x] 关键技术事实（W3C WCAG 2.1 色值实算与 ACT/H67/SC 2.4.7 对标、ReportLab 4.5.1 `lang`/`displayDocTitle` API、Alembic 020 head 与 `env.py` 覆写机制、CLI/API 联动守卫）均经独立运行与源码核验
- [x] 三项立项分歧经用户明确裁定并落档「用户裁定（2026-12-12）」
- [x] 前一个故事（Story 7-4）与 Epic 7 学习经验整合完成
- [x] SDD+TDD 融合开发要求、R1–R4 端口清单与方法契约、9 态/8 快捷键真源表、异常契约、API/CLI 契约、链路接线断言清单、五张治理表（五维一致性校验 + 范围边界 + 回归面 + 文档同步 + 23 场景 BDD 规划）与偏离声明（OD-1~OD-10）定义完成
- [x] 状态设置为 `ready-for-dev`
- [x] **Dev Story 全量实施完成（2026-12-13）**：按 SDD+TDD 融合流程顺序完成 Task 0 ~ Task 8（63 个 Subtask，全部包含 🔴 红 → 🟢 绿 → 🟡 变异实证 → 🔄 重构循环），交付源码与迁移 19 项、修改既有源码 8 项、同步契约与架构文档 3 项、新增测试 15 项与修改既有测试 3 项
- [x] **全量测试与覆盖率门禁验证通过（2026-12-13）**：全仓单测 + 契约并行回归 16,086 passed；真实 PG/Redis/FastAPI/ReportLab 集成测试 8/8 连续 5 轮通过（含独立临时库 Alembic 021 往返、P95 < 100ms 与 50 并发 PG 连接池零泄漏）；BDD 验收测试 24/24（23 场景 + 场景全量绑定）连续 5 轮通过；整体覆盖率 92.0%（≥80%）、domain 97.0%（≥90%，新增 99%）、application 93.0%（≥85%）、infrastructure 88.0%（≥75%）、接口层新增 5 文件逐文件 94%–100%（总体 97%，≥85%）
- [x] **全仓静态质量与安全门禁通过（2026-12-13）**：`ruff check --no-cache` 全绿、`ruff format --check` 2031 文件全绿、`mypy --no-incremental src/ tests/` 2031 文件零错误、`lint-imports` 5/5 契约保持、三条异常红线与零抑制注释 grep 零输出、Bandit 扫描 0 issues；状态推进至 `review`

### 文件清单 File List

**创建的文件/Created Files (Create Story):**
- `_bmad-output/implementation-artifacts/stories/7-5-accessibility-design-wcag.md`

**同步更新的台账/Updated Tracking Files (Create Story / Docs Review):**
- `_bmad-output/implementation-artifacts/sprint-status.yaml`
- `_bmad-output/implementation-artifacts/deferred-work.md`

**待创建源码与迁移文件/To Be Created Source & Migration (Dev Story 实施 — 源码 18 项 + 迁移 1 项 = 19 项):**
- `deploy/postgresql/alembic/versions/021_accessibility_preferences.py` - `accessibility_preferences` 表迁移
- `src/domain/value_objects/accessibility.py` - WCAG 2.1 AA 值对象、枚举与单一真源常量
- `src/domain/entities/accessibility_preference.py` - 用户无障碍偏好实体与不变量
- `src/domain/services/wcag_compliance_service.py` - WCAG 2.1 对比度、三套合规色板与双重编码服务
- `src/domain/ports/accessibility_preference_repository.py` - R1 偏好仓储基础端口（async）
- `src/domain/ports/html_accessibility_auditor.py` - R1 HTML 静态无障碍审计基础端口（async）
- `src/application/ports/accessibility.py` - R2 应用无障碍服务端口、冻结 DTO 与上限常量
- `src/application/services/accessibility_service.py` - 无障碍应用服务编排实现
- `src/infrastructure/storage/postgresql/models/accessibility_preference.py` - PG 偏好 ORM 模型
- `src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py` - R3 PG 偏好仓储实现（RETURNING UPSERT + 双模式）
- `src/infrastructure/accessibility/__init__.py` - 基础设施无障碍包导出
- `src/infrastructure/accessibility/bs4_html_auditor.py` - R3 BeautifulSoup("lxml") 10 规则 EARL 三态静态审计实现
- `src/infrastructure/config/accessibility.py` - 3 个端口 `build_*(resolver)` 装配工厂
- `src/interfaces/adapters/__init__.py` - 接口层入站适配器包导出
- `src/interfaces/adapters/accessibility_adapter.py` - R4 无障碍入站适配器（双重编码/四级屏幕阅读器摘要/CLI 线性文本/`NO_COLOR`）
- `src/interfaces/api/accessibility.py` - 6 个 `/api/v1/accessibility/*` REST API 端点与 Pydantic 模型
- `src/interfaces/cli/formatters/accessible_formatter.py` - 屏幕阅读器友好线性格式化器
- `src/interfaces/cli/controllers/accessibility_controller.py` - CLI 无障碍轻量控制器
- `src/interfaces/cli/commands/accessibility_commands.py` - CLI `sisys accessibility` 命令组

**待修改既有源码文件/To Be Modified Source (Dev Story 实施 — 8 项):**
- `src/composition_root.py` - 注册 3 个无障碍端口
- `src/entrypoints/api_app.py` - 挂载 `create_accessibility_router()`
- `src/infrastructure/storage/postgresql/models/__init__.py` - 导出 `AccessibilityPreferenceModel`
- `src/infrastructure/reporting/reportlab_pdf_renderer.py` - `SimpleDocTemplate` 增补 `lang="zh-CN"`, `displayDocTitle=True`
- `src/interfaces/api/exception_handlers.py` - 修复 422 补 `X-Error-Code` 与 500 补 `context`/`request_id`/`X-Request-ID`
- `src/interfaces/cli/_params.py` - `OutputFormat` 新增 `ACCESSIBLE = "accessible"`
- `src/interfaces/cli/formatters/__init__.py` - 注册 `accessible` 分发并同步 `__all__`/报错提示/`allowed`
- `src/interfaces/cli/main.py` - 感知 `NO_COLOR` 抑制 rich 色彩、更新 `_APP_HELP` 与 docstring 八模块文案并挂载 `accessibility` 命令组

**待修改既有契约与架构文档/To Be Modified Docs (Dev Story 实施 — 3 项):**
- `docs/api/openapi.yaml` - 增补 4 路径（去 `/api/v1` 前缀）6 operation 与 OpenAPI 3.1 Schema
- `docs/architecture/architecture.md` - §13.5 同步扁平适配器路径（OD-9）及新增 CLI/API 模块
- `docs/architecture/interface-design.md` - §4.3/§4.5/§8.2/§13.3/§13.4 同步命令、`accessible` 格式、端点与 WCAG 引擎说明

**待创建测试文件/To Be Created Tests (Dev Story 实施 — 15 项：14 个 `.py` + 1 个 `.feature`):**
- `tests/contracts/test_port_contract_accessibility.py` - 端口契约与接线测试
- `tests/contracts/test_api_contract_accessibility.py` - OpenAPI 3.1 契约与运行时四维递归对账测试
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
- `tests/acceptance/test_acceptance_accessibility.feature` - Gherkin 中文验收场景（23 条）
- `tests/acceptance/test_acceptance_accessibility.py` - 显式 `@scenario` BDD 步骤实现与收尾清单对账

**待修改既有测试文件/To Be Modified Tests (Dev Story 实施 — 3 项):**
- `tests/unit/interfaces/api/test_app.py` - `_PROTECTED_OPERATIONS` 新增 6 条受保护操作
- `tests/unit/interfaces/api/test_exception_handlers.py` - 增量 422/500 一致性测试并改写存量 `test_generic_exception_no_request_id`
- `tests/unit/interfaces/cli/test_cli_framework.py` - 同步 `OutputFormat` 枚举集合断言含 `accessible`

---

## 📊 故事详情 Story Details

| 配置项 | 值 |
|---|---|
| **Story ID** | 7.5 |
| **Story Key** | 7-5-accessibility-design-wcag |
| **File** | `_bmad-output/implementation-artifacts/stories/7-5-accessibility-design-wcag.md` |
| **Status** | `done`（流转：`backlog` → `ready-for-dev` → `in-progress` → `review` → `done`） |
| **Epic** | Epic 7: 多触点用户界面与 API 集成 |
| **价值组** | 多触点操作与监控能力 |
| **优先级** | P1-5（NFR-ACC-01） |
| **覆盖 FR / NFR** | FR-UI-17, FR-IF-06（合并原 7.5b 占位）, NFR-ACC-01 |

### 完成总结 Completion Summary

1. [x] All tasks defined 所有任务定义完成（Task 0 ~ Task 8，63 个 Subtask，每实现 Task 含完整红/绿/变异/重构 TDD 循环）
2. [x] All acceptance criteria specified 所有验收标准已定义（AC-1 ~ AC-9，含五维一致性校验表与 100% 闭合追溯矩阵）
3. [x] Architecture constraints extracted 架构约束、R1–R4 端口清单与方法/API/CLI 契约已提取并核验
4. [x] Previous story learnings integrated 前序 Story 7-4/7-3/7-2/7-1/6-11 实战经验已整合
5. [x] Sprint status synced to `done`（五轮代码审查收敛、CI 7/7 全绿，经用户确认流转 `done`）

### 🔧 文档审查修复 Docs Review Fixes [文档审查/修订必选]

> 编号规则：`R<轮>-<序号>` 专用于本 Story 文档审查修复台账（与偏离声明 `OD-n`、接线清单 `W-nn`、场景 `S-nn` 命名空间互不重叠）。

#### Round 1（2026-12-12 — 4 路代码/规范调研 + 4 路多视角对抗审查，累计 34 项：P0×12 / P1×12 / P2×6 / P3×4）

| 编号 | 问题 | 严重度 | 修复方案（对标业界最佳实践） |
|---|---|---|---|
| R1-01 | 规则 3 `wcag-1.1.1-img-alt` 强制装饰图在 `alt=""` 外叠加 `role="presentation"`/`aria-hidden`，违背 W3C WCAG 2.1 H67 与 ACT Rule `23a2a8` 造成大面积误报 | P0 | 对齐 W3C H67 与 ACT `23a2a8`：纯 `alt=""`（无非空 `title`/ARIA 名）判合法装饰图；纯空白 `alt`、缺 `alt` 未豁免、或 `alt=""`+非空 `title`（F38）判 `ERROR`（AC-3、Task 2B、DC-3） |
| R1-02 | `ColorVisionMode.HIGH_CONTRAST` 与 `high_contrast: bool` 双真源状态冲突，且色盲枚举边界未明 | P0 | 对标 CSS Media Queries L5 正交建模：收窄 `ColorVisionMode` 为 4 值（同步收窄 PG CHECK 约束），高对比由 `high_contrast: bool` 独占并声明色盲枚举后端边界（AC-4、数据模型、DC-5、Task 1B/2A） |
| R1-03 | 规则 8 `wcag-2.4.7-focus-outline` 会误报现代 CSS `:focus:not(:focus-visible) { outline: none }` 且漏检 `outline-width: 0`/`outline-style: none`/`!important` | P0 | 按 CSS 规则块解析，显式豁免 `:focus:not(:focus-visible)`，完整覆盖 `outline`/`outline-width`/`outline-style` 及 `!important`（AC-3、Task 2B、DC-3） |
| R1-04 | `HtmlAuditReport` 的 `total_checks`/`passed_checks`/`pass_rate` 缺数学定义与 N/A 语义，片段输入可能除零或把 N/A 虚计为 Pass | P0 | 对标 W3C ACT / EARL 三态口径：新增 `inapplicable_rules`，固定按 10 规则维度计算，`total_checks=len(checked_rules)`，0 时 `passed=True`/`pass_rate=100.0`，仅 `ERROR` 阻断 `passed`（AC-3、数据模型、API 响应、Task 2B） |
| R1-05 | PUT 局部更新空 `{}`/显式 `null` 校验与「禁 `raise ValueError`」及 OpenAPI `anyOf` 存在三方冲突 | P0 | 冻结在路由层检 `body.model_fields_set` 统一抛领域 `ValidationError(201)`（不放 `@model_validator`），OpenAPI 3.1 与运行时 `anyOf` 对齐并在 `description` 明注禁传 `null`（AC-5、API 契约、Task 4C、DC-4） |
| R1-06 | `deploy/postgresql/alembic/env.py:86-87` 强制用 `POSTGRES_*` 覆盖 `sqlalchemy.url`，Subtask 6.1 未隔离环境变量会误降级主测试库 | P0 | Subtask 6.1 强制 `AUTOCOMMIT` 建临时库（缺权限动态 skip）+ 子进程注入完整 5 个 `POSTGRES_*` 环境变量执行 `020→021→020→021` + `finally` 先 `dispose()` 再 `DROP DATABASE WITH (FORCE)`（AC-4、测试隔离、Task 6.1） |
| R1-07 | `docs/api/openapi.yaml` `servers[0].url` 已含 `/api/v1` 且无顶层 `tags:` 块，原 Story 写错路径前缀与顶层 tag | P0 | 更正 `openapi.yaml` 登记 4 路径去 `/api/v1` 前缀、不增顶层 `tags:` 块，对账按 `"/api/v1" + yaml_path` 映射（AC-5、API 契约、Task 0.3/0.4、DC-4、项目结构、File List） |
| R1-08 | PG 仓储漏捕 asyncpg `OSError`、Core `on_conflict_do_update` 绕过 Identity Map 致脏读且缺 `.returning()` 保 `created_at`、未禁 `commit()` | P0 | 冻结捕获 `(SQLAlchemyError, OSError)`、禁调 `commit()`、`.on_conflict_do_update(...).returning(*Model.__table__.c)` + `session.expire_all()` / `populate_existing=True`（AC-4、方法契约、Task 2A、DC-5） |
| R1-09 | Subtask 6.2「经仓储触发 DB CHECK 包装 `StorageError`」被实体 `__post_init__` 阻断不可达，且事务回滚与独立提交写路径矛盾 | P0 | 拆分为原生 SQL `INSERT` 验 3 条 CHECK 抛 `IntegrityError` + 无 `ContextVar` 下空库/坏端口 `127.0.0.1:<port>` 验仓储包装 `StorageError`；测试隔离改为写路径二分（回滚 vs 按 `user_id` 逆序清理）（AC-4、测试隔离、Task 6.2） |
| R1-10 | BDD 500 探针未设 `raise_app_exceptions=False` 会因 `ServerErrorMiddleware` 重抛崩溃，且 500 处理器仍缺 `error.context={}` 与 `X-Request-ID` 响应头 | P0 | `_handle_unexpected_error` 同步补 `"context": {}`、`"request_id"` 与 `headers={"X-Error-Code": "EXCEPTION_999", "X-Request-ID": request_id}` 闭合 `DomainErrorResponse`；500 探针强制 `ASGITransport(raise_app_exceptions=False)`（裁定 3c、AC-2、异常契约、BDD 约束、Task 4B、DC-8） |
| R1-11 | 异常契约表 `ValidationError(201)` 与 `NotFoundError(202)` 双码抢占「CLI 文件不存在」，且无消费方的 `PermissionDeniedError(204)` 与网关 403 `EXCEPTION_503` 混写 | P0 | 文件不存在统一冻结 `NotFoundError(202)`（对齐 `document_controller.py`），非 UTF-8 归 `ValidationError(201)`；删 `PermissionDeniedError` 行单列 `GatewayInjectionDetectedError(503, 父类 GatewayError)`；订正 `EntityValidationError` 直接父类 `ValidationError`（异常契约、AC-5/6、Task 0.1/5B、DC-9） |
| R1-12 | 领域/端口/应用服务/适配器方法签名、REST 完整 Schema、CLI 3 子命令选项与退出码、单一真源常量全面缺位，且 `AccessibilityAdapter` 未知状态二选一含糊、缺 400/422 错结构兼容 | P0 | 补全单一真源常量、20 行核心方法契约表（`HtmlAccessibilityAuditorPort` 异步化）、REST 6 端点字段表（`pairs`/`brand_colors` 互斥 + `total_checks`/`passed_checks`/`inapplicable_rules` + `Z` 结尾 UTC）、CLI 3 命令契约（走 `execute_command` 查询态 exit 0 + `CliRunner` 断言 `result.exception`）、`Adapter` 未知态统一回退 `unknown` 并双解析 400/422 字段错误（Task 0 全节、AC-1~AC-6） |
| R1-13 | DC-2 `dark` 双背景基准表述歧义、AC-1 缺 WCAG 1.4.11 非文本自证、OD-3 漏勘误多处 UX 色值（`#00875A` 误标 AAA 及 on `#E6F7F1` 4.11:1、`#C53030` 误标 AAA、`#8c8c8c`、`#e8e8e8` 等） | P1 | DC-2 标明 17 标准英文键与 `dark` 双背景对比度；AC-1 纳入焦点环与 UI 边框 ≥3.0:1 自证；OD-3 与 `deferred-work.md` 补全全部实测勘误（AC-1、DC-2、OD-3、Task 1A） |
| R1-14 | AC-3 规则 6 将标题跳级一刀切为 `ERROR` 违 axe-core 分级且使 `AuditSeverity.WARNING` 成死枚举；规则 1/4/5/7/9/10 缺 ACT/AccName 边界 | P1 | 10 条规则逐条冻结 `severity`（空标题 `ERROR` / 跳级 `WARNING`）与精确 N/A 边界（BCP 47 正则、`<input type="image">`、AccName 1.1、非展示表必含 `<th>`、`#RGB`/`!important`/大字号、skip-link 目标锚点存在性）（AC-3、Task 2B） |
| R1-15 | `DualEncodedStatus` ARIA 角色/live 未分层；上游 `prd`/`ux` 滑块 4 快捷键、闪烁 `<3次/秒`（WCAG 2.3.1）与溯源组件无障碍遗漏 | P1 | 冻结 9 态 ARIA 映射（`status`/`polite` vs `alert`/`assertive`）；令牌补 `max_flash_frequency_hz=3` 与 8 项快捷键（含滑块 4 键）；OD-1 与 `deferred-work.md` 补溯源组件与闪烁视觉移交（AC-1/AC-2、数据模型、OD-1） |
| R1-16 | 端口工厂参数名硬绑定 `resolver`（`resolver.py:197`）与 `lxml` 无 stubs 禁直导未写入规范 | P1 | 明确 3 工厂签名 `build_*(resolver: Resolver)` 与 `bs4_html_auditor.py` 禁 `import lxml` 只传 `"lxml"` 字符串（端口契约、Task 2 约束/2.5/2.8、DC-3） |
| R1-17 | CLI `NO_COLOR` 载荷清洗口径过宽，且漏同步 `main.py::_APP_HELP`（七→八模块）与 `formatters/__init__.py`（`__all__`/报错/`allowed`） | P1 | 精准界定框架帮助/用法错误与 `--format accessible` 零 ANSI（附既有三 formatter 纯 stdlib 实证）；Task 5.2/回归面/File List 补同步点并回归 `test_cli_formatters.py`（AC-6、Task 5A、DC-6、回归面、File List） |
| R1-18 | Subtask 6.5 50 并发仅打 `/tokens` 测不到 PG 连接池无泄漏，且 50KB HTML 样本与 P95 预热未定义 | P1 | 50 并发同时覆 `GET /preferences`（PG 池）与 `/tokens` 并断言 `pool.checkedout()` 归位；P95 冻结预热 5 次 + 30 次采样；锁定 50KB 基准为 300–500 DOM 节点完整文档（AC-8、Task 6.5） |
| R1-19 | AC-9 `File List` 无复选框且 15 新增测试（含 `.feature`）与 3 修改测试混排，照抄 7-4 正则或对 `.feature` 跑 `--collect-only` 必失败 | P1 | `File List` 拆分为 5 节（18+1 / 8 / 3 / 15[14 `.py` + 1 `.feature`] / 3）；AC-9/Subtask 8.1–8.2 明确仅对 14 个新增 `.py` 跑 `--collect-only`，3 个修改文件验专属符号（AC-9、Task 8.1–8.2、File List） |
| R1-20 | 接线清单 `W-01`/`W-02`/`W-06` 指向共享类或既有类存恒绿盲区；AST 判环器漏 `from pkg import mod`/相对导入且未跳 `TYPE_CHECKING` | P1 | `W-01`/`W-02` 细化为独立测试方法、`W-06` 指向 `/api/v1/accessibility/preferences` 路径字面量；Task 7.3–7.4 补全判环边与 5 列表头正则适配（接线清单、Task 7.3–7.4） |
| R1-21 | 缺 `story-ac-consistency-check.md` 强制要求的五维 AC 一致性校验表及 4 项 7-4 级治理表（范围边界/回归面/文档同步/BDD 场景清单） | P1 | 完整补齐 5 张治理表（含 22 条 BDD 场景规划清单与 `FR-UI-23` 50ms 交叉说明），Completion Notes 补勾 AC 一致性校验（Dev Notes 治理章节、Completion Notes） |
| R1-22 | 缺 `OD-9`（`architecture.md §13.5` 扁平化）与 `OD-10`（`epics` 可用性 ≥99% / E2E ≥80%）；前置留项漏 `7-1-DF3`/`7-4-OD-2` 且 `7-4-DF7` 偏窄 | P1 | 增补 `OD-9`/`OD-10` 与 `DC-10`，补全前置留项表 9 项（含 `ci.yaml` 无并行因子事实），同步更新 `deferred-work.md`（OD 表、前置留项表、`deferred-work.md`） |
| R1-23 | `AC → Task → Subtask` 追溯矩阵遗漏 `0.1`/`0.2`/`2.8`/`6.6`/`8.4` 且多行错挂 | P1 | 全量校正追溯矩阵，63 个 Subtask 与全部测试文件 100% 闭合（追溯矩阵） |
| R1-24 | 既有 PDF 端口名笔误 `pdf_report_renderer` / `PdfReportRendererPort` | P1 | 核对 `composition_root.py:3842` 与 `pdf_report.py:143` 更正为 `pdf_renderer` / `PdfRendererPort`（端口注记、AC 一致性表） |
| R1-25 | Task 1–5 变异实证存在公式同向漂移、`created_at` 误覆写、`model_fields_set` 撤除与子 app 硬编码 `rich_markup_mode` 盲区 | P2 | 增补 5 处高价值突变实证（独立 W3C 参考值 `#767676` 锚住 sRGB 系数突变、双时间戳、10 规则逐条突变、PUT `model_fields_set` 突变、子 app `rich_markup_mode` 守卫）（Task 1/2/4/5 🟡 行；**R2 勘误**：原注「Task 1–5」未改 Task 3，且子 app 经根调用的 `rich_markup_mode` 变异经实测为等价突变体，已在 R2-14 改订为独立 `build_app()` 变异） |
| R1-26 | 403 注入场景未明示携带有效 Bearer Token 与精确断言 `EXCEPTION_503` | P2 | 冻结带有效 Token 并发 `?theme=<script>alert(1)</script>` 断言 403 `EXCEPTION_503`（AC-5、BDD 约束、S-16[原 S-15]） |
| R1-27 | AC-7 `grid_color` 豁免依据与 AC-1 `UI_COMPONENT` AAA 阈值来源未注记标准条文 | P2 | 明注 WCAG 2.1 SC 1.4.11 纯装饰豁免条款与无独立 AAA 阈值基线 `3.0`（AC-1、AC-7、数据模型、DC-1） |
| R1-28 | `test_arch_api_gateway.py` 双向对账零影响前提未显式声明 | P2 | 在 AC-5、Task 4、Task 7.2、DC-4 与回归面清单明确 6 端点禁调 `has_role("admin")`/`has_any_role("admin")` |
| R1-29 | 测试分类表与 Task 8.4 漏列 `test_error_code_uniqueness.py`/`test_code_ranges.py`/`test_cli_formatters.py` 回归 | P2 | 测试分类表与 Subtask 8.4 补齐上述三套既有守护回归项（测试分类表、Task 8.4） |
| R1-30 | 存量 `test_sqlalchemy_architecture.py:62` 扫描旧路径 `alembic/versions` 对新迁移空转 | P2 | Subtask 6.1 补 `021_accessibility_preferences.py` 独立 `ast.parse` 语法与 CHECK 静态同源校验（Task 6.1） |
| R1-31 | CLI 验收场景未明示规避 `main_cli.main()` 与文件级 `xdist_group` | P3 | BDD 约束与 Task 8 显式规定 `create_cli_app(resolve)` + `CliRunner` 与 `pytest.mark.xdist_group("accessibility-acceptance")`（BDD 约束、测试隔离、Task 8） |
| R1-32 | 相对 `architecture.md`/`interface-design.md` 扩展未纳入 Task 0 文档同步子任务 | P3 | 新增 Subtask 0.8 并在 File List 独立分节列出 3 份待修改文档（Task 0.8、文档同步清单、File List；**R2 勘误**：`interface-design.md` 章节号已在 R2-10 校正为 §4.3/§4.5/§8.2/§13.3/§13.4） |
| R1-33 | OD-2 规划计数修订动作与 API 首版向后兼容口径未闭环 | P3 | OD-2 补 `epics_v1.0.md:687` 计数修订注记；API 契约补首版 v1.0.0 零回归兼容口径（API 契约、OD-2） |
| R1-34 | 缺少权威外部标准参考链接与 `AccessibilityTokenPalette.colors` 未定稿 | P3 | 冻结 `MappingProxyType` 不可变映射并增补「最新技术与业界标准参考（Sources）」7 条权威链接（数据模型、Sources 节） |

#### Round 2（2026-12-12 — 2 路运行态/源码实证调研 + 2 路回归传播与契约精密度对抗审查，累计 20 项：P0×7 / P1×8 / P2×5）

| 编号 | 问题 | 严重度 | 修复方案（对标实测与业界最佳实践） |
|---|---|---|---|
| R2-01 | `DualEncodedStatus` 9 态真源映射（含 `unknown`/`unavailable` 色键）与 `KeyboardShortcutSpec` 8 项快捷键目录未冻结，且缺 `DUAL_ENCODED_STATUS_CODES`/`HTML_AUDIT_RULE_IDS` 常量 | P0 | Task 0 增补「9 态双重编码冻结真源表」（`unknown` 映射 `text_secondary`/`bg_surface`、`unavailable` 映射 `status_danger_fg`/`status_danger_bg`）与「8 项快捷键冻结真源表」，并新增 2 项领域单一真源常量 |
| R2-02 | Pydantic 2 请求体四重缺陷：宽容强转、模型级 `strict=True` 实测误杀合法 JSON 枚举、字段 `ge`/`le`/`min_length` 抢跑领域 `EXCEPTION_242`、缺 `extra="forbid"` | P0 | 冻结请求模型四原则：`ConfigDict(extra="forbid")` + 字段级 `StrictBool`/`StrictInt`/`StrictStr`（禁模型级 `strict=True`、禁 `ge`/`le`/`min_length`/`max_length`）+ 明确入口 201 vs 领域 242 分工 + `pairs`/`brand_colors` 强制 `is not None` 判空（AC-5、API 契约、DC-4、Task 4C） |
| R2-03 | `AccessibilityAdapter.format_error_for_screen_reader()` 漏解析本 Story 自产领域 `ValidationError`（`{field, reason}`）与 `EntityValidationError`（`{entity, field, value}`）顶层单字段结构 | P0 | 升级冻结四级解析链：① `context.validation_errors` → ② `context.errors` → ③ 领域顶层 `context.field` → ④ 空元组兜底（AC-2、方法契约、Task 4A、S-03） |
| R2-04 | `AccessibilityPreference` 非 UTC aware `datetime`（如 `+08:00`）经 Pydantic 2 序列化输出 `+08:00` 击穿 `Z` 结尾契约，且缺 `updated_at >= created_at` 守卫 | P0 | `__post_init__` 强校验 `utcoffset() is not None`、强制 `.astimezone(UTC)` 归一 UTC、增 `updated_at >= created_at` 守卫；`with_updates()` 复用 `src/domain/value_objects/timestamps.py::utc_now_after`（AC-4、数据模型、Task 1B、DC-5、S-11） |
| R2-05 | SQLAlchemy 2.0 `AsyncSession.expire_all()` 同步/顺序陷阱（早于 `_to_entity` 触发 `MissingGreenlet`）与 `returning(*table.c)` 在 `mypy warn_return_any=true` 存 `Any` 隐患 | P0 | 冻结零 `Any` 写法：`returning(Model).execution_options(populate_existing=True)` → `self._to_entity(scalar_one())` → 同步 `session.expire_all()`（禁 `await`），`get`/`delete` 同同步刷新（方法契约、Task 2、DC-5） |
| R2-06 | CLI `audit-html` 缺超大文件 OOM 保护与目录 `is_file()` 守卫、缺 6 共享选项全声明（`cost_budget`/`session`）、`--file /missing --dry-run` 优先级与参数大小写归一未冻结 | P0 | 3 子命令显式声明完整 6 共享选项（`to_decimal` 捕 `InvalidOperation` 转 201）；`audit-html` 文件校验落位 `real_runner`（`--dry-run`/`--mock` 零磁盘 IO 短路）并冻结 `is_file()`/`2 MiB`/UTF-8 三步守卫；`--theme`/`--target`/`--level` 白名单归一抛 201（AC-6、CLI 契约、Task 5B、DC-6、S-19） |
| R2-07 | 修改 `exception_handlers.py` 500 出口补 `"context": {}` 后，同仓 `api_gateway.py:397-401` 独立 500 兜底分支（被 `test_api_gateway_middleware.py:871` 精确等值锁）未说明边界 | P0 | 明确严守用户裁定 3c 范围不动 7-3 已收敛的 `api_gateway.py`，将该独立 500 兜底缺 `"context": {}` 作为 `7-5-DF1` 登记于 `deferred-work.md` 并在 `AC-2`/`DC-8`/回归面清单明示 |
| R2-08 | `W-01`~`W-12` 10/12 条承载符号未传播至对应 Task 正文；`W-06` 单路径子串漏检 5/6 端点且裸符号易被注释误命中 | P1 | 全部 12 条精确符号传播至 Task 0/2/4/5/6/7；第 5 列升级为 `def`/`class` AST 定义锚，`W-06` 改为 AST 解析 `_PROTECTED_OPERATIONS` 全量验 6 条 `(method, path)` 二元组（接线清单、Task 0/2/4/5/6/7） |
| R2-09 | `DC-2` 三套色板标注对比度存在 20 处小数偏差（最大差 0.70）+ 1 处 `#C53030`/`#B91C1C` 混写 | P1 | 经本机 `poetry run python` W3C `0.04045` 公式逐对复算，全部 20 处校正并删 `#C53030` 混写，补齐 `high-contrast` 在 `#F5F5F5` 上实测值（DC-2） |
| R2-10 | `docs/architecture/interface-design.md` 章节引用错位（格式表在 `§4.5` 非 `§4.3`、`§8.2` 端点不带 `/api/v1`、带前缀在 `§13.3`） | P1 | 4 处同步更正为 `§4.3` 补命令、`§4.5` 补格式表、`§8.2` 补无前缀端点、`§13.3` 补 `/api/v1` 端点、`§13.4` 补 WCAG 引擎；`architecture.md §13.5` 同步补注 CLI/API 模块（Task 0.8、文档同步清单、结构树、File List） |
| R2-11 | `bs4_html_auditor.py` 规则 8 缺 CSS `/*...*/` 注释剥离与逗号多选择器拆分、规则 9 缺 `background:` 简写跳过说明、`element` 缺 120 字符截断与禁递归守卫 | P1 | 冻结上述四项安全与解析边界，新增 `MAX_AUDIT_ELEMENT_SNIPPET_CHARS = 120` 常量与迭代 `soup.find_all` 强制要求（AC-3、数据模型、Task 2B、DC-3） |
| R2-12 | `test_api_contract_accessibility.py` 沿用 7-4 仅覆盖 `GET 200` 响应，遗漏 3 个 `requestBody`、`?theme` `parameters` 与 `additionalProperties: false` | P1 | Task 0.4 升级为四维递归对账（路径方法集 + 3 `requestBody` + `parameters` + `200/400/401/403` 响应）并注记 FastAPI `0.111.1` 剥离 `default: null`（Task 0.4、API 契约、File List） |
| R2-13 | `GET`/`PUT`/`DELETE /preferences` 默认态时间戳、等值更新落库与并发双 `PUT` LWW 语义未冻结 | P1 | 方法契约冻结：默认态当次 UTC `created_at == updated_at` 零写库；`PUT` 恒视为显式保存置 `is_default=False`；并发双写为全行 read-merge-upsert LWW 幂等语义（方法契约、Task 3A、S-10） |
| R2-14 | Task 5A 变异「子命令硬编码 `rich_markup_mode="rich"`」经 `create_cli_app()` 实测为不可杀死等价突变体 | P1 | 删除假变异；改由 `accessibility_commands.build_app()` 自身透传 `is_no_color_enabled()`，分别对根 `create_cli_app()` 与独立 `build_app()` 执行真红变异（AC-6、Task 5A、DC-6） |
| R2-15 | BDD `S-07` 将 5 个 `ERROR` 与标题跳级 `WARNING` 混放同一文档，导致 `WARNING` 不阻断 `passed=True` 契约被互掩 | P1 | 拆分为独立 `S-07`（5 `ERROR` 返 `passed=False`）与 `S-08`（仅标题跳级 `WARNING` 返 `passed=True`、`pass_rate=100.0`），场景数 22→23；`S-06` 补 `inapplicable_rules==()`；`S-11` 点名旧值 `"high_contrast"`（BDD 场景清单、Task 0.6/8、OD-10、File List） |
| R2-16 | `POST /validate/html` 网关 2 MiB 原始字节上限（413）与服务 `512_000` 字符上限（400）交互边界未明示 | P2 | 在 AC-5 与 API 契约显式标注两级防线分工（网关 >2 MiB→413 `EXCEPTION_504`；服务 >`512_000` 字符→400 `EXCEPTION_201`） |
| R2-17 | `AccessibilityService.update_preferences()` 缺少不依赖 REST 路由层的应用层独立白名单/非空/禁 `None` 守卫 | P2 | 新增 `UPDATABLE_PREFERENCE_FIELDS` 常量，服务层独立执行非空/白名单/禁 `None` 校验抛 `ValidationError(201)`（数据模型、方法契约、Task 3A） |
| R2-18 | 追溯矩阵与 Task 0/2/8 标题 `**关联 AC:**` 存在 3 处反向不一致 | P2 | Task 2 标题补 `AC-8`；追溯矩阵 AC-7 补 Task 0 `0.6, 0.8`，全量 AC-1~8 统一闭合 `Task 8 / Subtask 8.3`（追溯矩阵、Task 2） |
| R2-19 | `src/interfaces/cli/main.py` 文件头与工厂 docstring 仍写「七模块」漏同步 | P2 | Task 5.2 与 File List 显式同步更新 `_APP_HELP` 与 docstring 为「八模块」（**R4 勘误**：已在 R3-16 延至实际挂载第 8 组的 Task 5.5） |
| R2-20 | Round 1 台账 `R1-25`/`R1-32` 局部措辞修正与 Completion Notes「治理表」计数统一 | P2 | 在 `R1-25`/`R1-32` 内联标注 Round 2 勘误；统一 Completion Notes 表述为「五张治理表」 |

#### Round 3（2026-12-12 — 2 路运行态/基准实证调研 + 2 路三轴推演与深水边界审查，累计 22 项：P0×11 / P1×7 / P2×3 / P3×1）

| 编号 | 问题 | 严重度 | 修复方案（对标实测与数学推演） |
|---|---|---|---|
| R3-01 | `BeautifulSoup(fragment, "lxml")` 实测自动给 `<p>ok</p>` 补全 `<html>`/`<head>`，直接击穿规则 1/2 与 `S-09` | P0 | 规则 1/2 适用性改用剥除 `<!--.*?-->` 注释后的 raw HTML 正则检测显式 `<html`/`<head` 标签，彻底消除 `"lxml"` 伪标签误报（AC-3、Task 2、DC-3、S-09） |
| R3-02 | Task 3B DoD 要求 `test_port_contract_accessibility.py` 100% 通过，但其中 CLI `--dry-run` 消费对直到 Task 5.5 才实现（必死锁） | P0 | 分 Task 0.5（静态+`W-01`/`W-02`）→ Task 3.5（`W-03` 运行态接线）→ Task 5.5（增量补 `TestAccessibilityCliConsumption`）三段演进（测试分类表、Task 0.5/3B/5.5） |
| R3-03 | Subtask 2.8 要求一次建齐 3 个工厂，前向引用 Subtask 3.2 才建的 `AccessibilityService` 导致 Task 2 `mypy` 必红 | P0 | Subtask 2.8 仅建 2 个 R1 工厂，第 3 个 R2 工厂 `build_accessibility_service(resolver)` 移至 Subtask 3.5 追加（Task 2 约束/2.8、Task 3.5） |
| R3-04 | 全局 `Background` 探活与 Alembic 迁移在无 PG/Redis 环境将误令 16 条纯内存/CLI/PDF/收尾场景连坐 `skip` | P0 | 取消全局 `Background`，下沉为按需 `Given` 步骤；文件级仅标 `xdist_group`，`@database`/`@redis` 按场景挂在对应 `@scenario` 函数上（BDD 约束、测试隔离、Task 0.6、S-10~S-21；**R4 勘误**：`S-16` 迁出 `@redis` 后零外部 IO 场景实为 17 条，已在 R4-02 拆分 PG/Redis 两条独立 `Given` 并校正计数） |
| R3-05 | `S-15`（400 数值越界 `EXCEPTION_242`）必经 `repo.get_by_user_id()` 访问 PG，但仅标 `@redis` 漏标 `@database` 导致无 PG 时返 500 | P0 | 为 `S-15` 补齐 `@database` + `@redis` 及按需 PG 探活/迁移前置（BDD 场景清单 `S-15`） |
| R3-06 | `S-18` CLI `asyncio.run()` 退出置 `set_event_loop(None)` 污染后续场景，且急切 `resolve("session_factory")` 使离线 CLI 背负 276ms PG 引擎与 `POSTGRES_PORT=""` 崩溃 | P0 | 仓储改接惰性 `session_factory_provider`（`lambda: resolver.resolve("session_factory")`）；验收引入 `_clear_resolver_caches()` / `_evict_resolver_caches()` 双路径及 CLI `finally` 复位 `set_event_loop(_shared_loop())`（AC-6、BDD 约束、Task 2、DC-5、S-18/S-19） |
| R3-07 | 真实 JWT 签发在无 `.env` 环境下因 `tests/environments.py:134` `JWT_SECRET_KEY=""` 必炸 `ConfigurationError` | P0 | 验收/集成 JWT helper 在密钥缺失或不足 32 位时经 `monkeypatch.setenv` 注入合规测试密钥（`# pragma: allowlist secret`）并先清缓存（BDD 约束、Task 6.3、S-12/13/15/16/21；**R4 勘误**：原漏改无 Token 的 `S-14` 及 `create_app()` 前置时机，已在 R4-01 上移至 `create_app()` 前置夹具并覆盖 `S-14` 与 Task 0.4/6.5） |
| R3-08 | Task 0.4/0.5/0.6 若在未建模块上写静态 import（含函数体内）将直接击穿 pre-commit `mypy` 钩子与 pytest 收集 | P0 | Task 0.4 严禁新增 `src` 导入，Task 0.5/0.6 强制对未建模块用 `importlib.import_module()` 字符串延迟加载或红态 `pytest.fail` 占位（Task 0.4/0.5/0.6） |
| R3-09 | `TestAccessibilityCliStartupLightweight` 在全量 `create_cli_app()` 断言 `src.domain.services` 未加载会因既有 `tool_commands` 假红，而顶层导 `WcagComplianceService` 又会钉死 105ms 级联开销 | P0 | `AccessibilityAdapter` 与 `accessible_formatter` 顶层纯 stdlib（延迟导 `WcagComplianceService`/`AccessibilityAdapter`），守卫拆双子进程（全量禁重模块 + 独立导入禁 `domain.services`/`value_objects`）（AC-6、方法契约、Task 4A/5A/5B、DC-6） |
| R3-10 | 规则 8 嵌套花括号截断与假替代样式、规则 9 非法 hex 崩溃与 `18.66px*0.75=13.995` 浮点陷阱、规则 10「文档前部」无数学定义 | P0 | 规则 8 冻结 O(N) 花括号深度栈 + last-declaration-wins + 替代样式黑名单 + 规范化基选择器；规则 9 合法 hex 白名单跳过非法不抛异常 + 单位直判大字号 + AA `1.4.3`/AAA `1.4.6`；规则 10 冻结确定性 4 条件（AC-3、DC-3） |
| R3-11 | REST `POST /validate/contrast` 白标响应字段（`label` vs `role`）、`all_passed_aaa` 聚合、`grid_advisory` 目标类型与 `ContrastPairSchema` `extra="forbid"` 缺失 | P0 | 冻结嵌套 `ContrastEvaluationItemSchema(label, evaluation)`、`role` 映射 `label`、`BrandColorAuditResult` 补 `passed_aaa`、白标布尔聚合不含 `grid_advisory`、`grid_advisory` 用 `UI_COMPONENT`、`audit_brand_colors` 拒多余未知键、`ContrastPairSchema` 补 `extra="forbid"`（AC-5/AC-7、DTO、方法契约、API 契约、Task 4.8） |
| R3-12 | `with_updates()` 默认采样锚 `utc_now_after(self.created_at)` 在连续更新遇墙钟回拨时可能使新 `updated_at < 旧 updated_at`，且缺 `_UNSET` 哨兵 | P1 | 改锚 `utc_now_after(self.updated_at)` 一次满足双单调，并引入私有 `_UNSET` 哨兵使显式传 `None` 必触发 `EXCEPTION_242`；`update_preferences` 仅受 `ColorVisionMode` 枚举实例（AC-4、数据模型、方法契约、Task 1B、DC-5） |
| R3-13 | 规则 3/4/5 交叉、包裹型 `<label><select><option>` 误吸选项文本、规则 6 `<h2>` 起头边界未公式化 | P1 | 冻结规则 3 五步判定序、统一可访问文本函数（排除 `aria-hidden="true"` 与被包裹控件子树）、规则 5 去重与 `<button value>` 判错、规则 6 公式 `prev_level is not None and curr_level > prev_level + 1`（AC-3） |
| R3-14 | REST `?theme`（严格小写 + OpenAPI `enum`）与 CLI `--theme`（`.strip().lower()`）口径未明确分界，且 Python `re.match(r"^...$")` 放行尾随换行 `#FFFFFF\n` | P1 | 冻结领域与 REST `?theme` 走 `Literal["light", "dark", "high-contrast"]` 严格小写匹配，CLI 壳层做 `.strip().lower()`；`ColorHex` 与 BCP 47 强制使用 `re.fullmatch(...)`（AC-1/AC-3/AC-5、方法契约、API/CLI 契约、DC-4） |
| R3-15 | `S-10` 首次 `PUT` 语义易误断保留临时 `T0`，Redis 限流键清理漏匿名 `S-14` `ip:<peer>`，50 并发池归位存在微调度竞态 | P1 | `S-10`/`S-12` 明确两次 `PUT` 验保留持久 `T1`；补全 `ip`/`user` 双层限流键清理（`S-16` 不写键禁强断）；50 并发每段独立 `user_id`/`peer`（单用户 ≤50），退 `AsyncClient` + `await asyncio.sleep(0)` 后查 `pool.checkedout()`（BDD 约束、Task 6.3/6.5、S-10/S-12~S-16/S-21） |
| R3-16 | Task 4.8/5.2 原子提交纪律未明示，且 Task 5.2 过早改 `main.py` 八模块文案（第 8 组直到 Task 5.5 才挂） | P1 | 明示 Task 4.8（路由+`_PROTECTED_OPERATIONS`）与 Task 5.2（`_params`+`test_cli_framework`）原子同提交；将 `main.py` 八模块文案更新延至 Task 5.5（Task 4.8、Task 5.2/5.5） |
| R3-17 | CLI `to_decimal()` 不捕 `InvalidOperation` 且放行 `NaN`/`Infinity`/负预算 | P1 | 在 `accessibility_controller.py` 定义 `_parse_cost_budget()` 包装 `to_decimal()`，拒非法/非有限/负值抛 `ValidationError(201)`（不改 `base.py`）（CLI 契约、Task 5B、DC-6） |
| R3-18 | Task 3.6 要求跑全量 `tests/contracts/` 与尚红的 `test_api_contract_accessibility.py` 冲突 | P1 | Subtask 3.6 显式排除待 Task 4.8 转绿的 `test_api_contract_accessibility.py`（Task 3.6） |
| R3-19 | 缺少 `NO_COLOR="0"`/`"false"` 反例与 `format_cli_accessible` 布尔开关可测行为定义 | P2 | 补齐 `NO_COLOR="0"`/`"false"` → `True` 反例与 `screen_reader`/`no_color`/`bytes`/空容器行为冻结（AC-6、方法契约、Task 4A/5A、DC-6、S-17） |
| R3-20 | HTML 审计器缺 O(N) 单遍映射、开标签构造防 `str(tag)` 大串与嵌套表 `_closest_table` 守卫 | P2 | 冻结单遍 `id_map`/`label_for_map`、`tag.name`+`tag.attrs` 构造摘要与规则 7 `_closest_table(el) is table` 校验（AC-3、DC-3） |
| R3-21 | `Subtask 6.2` 并发双 `PUT` 断言与 `S-07`/`S-13`/`S-16`/`S-23` 依赖标签/断言精度不足 | P2 | 冻结并发双 `PUT` LWW 断言口径；精确收窄 `S-13`（仅 `@redis`）/`S-16`（零外部 IO）；明确 `S-07` `rule_id` 集合全等与 `S-23` `test_cli_framework.py` `"accessible"` 标识；固化 7 步长状态时间线与 6 条证伪留痕（Task 6.2、BDD 场景表、推演留痕节） |
| R3-22 | CLI `tokens` 字段表漏 `reduced_motion_supported`/`reduced_motion_policy`、`AccessibilityTokensResponse` 嵌套构造与 `.pre-commit` 旧 OpenAPI 钩子提示 | P3 | CLI `tokens` 表补齐 2 字段；API 契约与 Task 4.8 注明显式组装 `FocusRingSchema`/`FontScaleSchema`；Task 0.3 注明手跑 `openapi-spec-validator docs/api/openapi.yaml`；方法契约补 `evaluate_contrast` 对称接受 `ColorHex` 与 `encode_status` 2 位精度（Task 0.3/4.8、方法契约、API/CLI 契约） |

#### Round 4（2026-12-12 — 全仓锚点/台账实地核验 + Round 3 传播核查 + 独立交叉把关，累计 14 项：P0×3 / P1×8 / P2×3）

| 编号 | 问题 | 严重度 | 修复方案（实地源码与规划原文校准） |
|---|---|---|---|
| R4-01 | `api_app.py:124` 在 `create_app()` 装配期即急切 `resolve("auth_service")` 校验 `JWT_SECRET_KEY`，原兜底绑在 JWT 签发 helper 会导致无 Token `S-14`、Task 0.4 `runtime_spec` 与先 `create_app()` 后签发均崩溃 | P0 | 将 `JWT_SECRET_KEY` 兜底上移至 `create_app()` 前置夹具（锁定顺序：`monkeypatch.setenv` → 清缓存 → `create_app()`），覆盖 Task 0.4、Task 6.3/6.5 及 `S-12`~`S-16`/`S-21`（BDD 约束、Task 0.4/6.3/6.5、BDD 场景表） |
| R4-02 | `S-16` 零外部 IO 与 BDD 清理条款及 `_clear_resolver_caches()` 互拆；按需 `Given` 未拆 PG/Redis 两步；4 处旧计数「16 条」实为「17 条」 | P0 | 按需 `Given` 拆分为「PG 探活+迁移（`S-10`/`S-12`/`S-15`/`S-21`）」与「Redis 探活（`S-12`~`S-15`/`S-21`）」；`S-16` 划入零 IO `_evict_resolver_caches()` 不登记 Redis/PG 清理；正文「16 条」更正为「17 条」（BDD 约束、测试隔离、`S-12`~`S-16`/`S-21`、R3-04 勘误） |
| R4-03 | Task 4A 🔄 重构仍允许顶层导入 `domain` 轻量模块直接击穿双子进程守卫②；守卫②漏列 `accessibility_controller` 且多处仍写单数「子进程」 | P0 | Task 4A 🔄 重构改为顶层纯 stdlib；Task 5 纪律与双子进程守卫②补入 `accessibility_controller`（顶层同样禁 `domain.value_objects`/`application.ports`）；全文 7 处统一为「双子进程」（AC-6、测试分类、Task 4A/5、`7-4-DF7`、Lessons Learned） |
| R4-04 | 8 项快捷键表 `Ctrl+1`/`Ctrl+3` 与所引 `prd.md:2014` / `ux-design-specification.md:1442`（「决策舱 / 工作台 / 战略地图」）语义漂移 | P1 | 逐字对齐三页面冻结为 `navigate.cockpit`（决策舱）、`navigate.workspace`（工作台）、`navigate.strategy_map`（战略地图），并修正锚点 `prd.md:1967,2014`（Task 0 快捷键表） |
| R4-05 | `NFR-IF-07` 被误引为「页面切换 `<100ms`」（实为 `FR-IF-05` `prd.md:2204`），且 `epics_v1.0.md:2822,2828` 首行号偏 1 行（实为 `2823,2828`） | P1 | Story `OD-8`/`OD-10`、五维一致性校验表与 `deferred-work.md` `7-5-OD-8`/`7-5-OD-10` 同步更正为 `FR-IF-05`（`prd.md:2204`）与 `epics_v1.0.md:2823,2828` |
| R4-06 | REST `PUT` 路由未严禁 `model_dump(mode="json")`（会将 `ColorVisionMode` 降级为裸 `str` 撞实体守卫），且 `update_preferences` 201 vs 242 分界与单测漏补 | P1 | API 契约与 Task 4C 严禁 `mode="json"`（用默认 `mode="python"` 或 `getattr`），Task 4C 🔴 红断言 mock service 收到枚举实例；方法契约分句明示 201 vs 242 分界，Task 3A 🔴 红补裸 `str` 交实体抛 242 用例 |
| R4-07 | `R3-02` 传播三连漏（追溯矩阵 `AC-8`、Task 5 标题、Task 5 DoD），且 `TestAccessibilityCliConsumption` 写在 Task 5B 🟢 绿违背 TDD 红先于绿 | P1 | 追溯矩阵 `AC-8` 补 `Task 5 / Subtask 5.4–5.7`、Task 5 标题补 `AC-8`、Task 5 DoD 补 `test_port_contract_accessibility.py` 全三段 100% 通过；`TestAccessibilityCliConsumption` 前移至 Subtask 5.4 🔴 红（5.5 转绿），同步校正 Task 0.5/3.5 |
| R4-08 | `session_factory_provider` 形参名未传播至 Task 2A/6.2（残留 `session_factory` 易误传 `async_sessionmaker` 炸 `TypeError`），且 `W-01` 未断言构造期零调用 | P1 | Task 2A 🔴 红与 Task 6.2 统一为 `session_factory_provider=lambda: <sf>` 并补构造期/ContextVar 命中零调用单测；`W-01` 与 Task 0.5 增补 `spy_resolver` 构造期零调 `resolve("session_factory")` 断言 |
| R4-09 | `R3-11` 白标 `passed_aaa`、多余未知键拒 201 与嵌套 `ContrastPairSchema` `extra="forbid"` 未全传播至异常表/Task 0.4/3A/4C/6.4/`S-13`/`S-20` | P1 | 全量 7 处同步补齐，并在 Task 3A/6.4/`S-20` 冻结三套白标预设实算 AAA 真值矩阵（`corporate-blue`/`burgundy` `AAA=True`、`graphite` `AAA=False`、`grid` 均 `<3.0` 不拖累布尔聚合） |
| R4-10 | `S-15` 混测两类 400 `EXCEPTION_201` 的不同 `context` 结构，且 Task 1A/3A/4C 红阶段漏补 `ColorHex` 尾随换行与 `?theme=LIGHT` 用例 | P1 | `S-15` 显式区分 `RequestValidationError`（`validation_errors`）与领域 `ValidationError`（`{field, reason}`）；Task 1A/3A/4C 红阶段补齐对应边界用例 |
| R4-11 | Task 0.4 ④维要求 yaml ↔ runtime 递归对账 `400`/`401`/`403` schema，但 FastAPI 未传 `responses=` 时运行时仅生成 `200`/`422`（按文必红） | P1 | 对齐 Story 7-4 拆清 Task 0.4 ④维：yaml ↔ runtime 递归对账 `200` 响应 schema；`400`/`401`/`403` 在 yaml 侧核验内联 `DomainErrorResponse` + 领域异常 `to_dict()` jsonschema 校验 |
| R4-12 | AC-3 规则 1/2 `<!--.*?-->` 漏 `re.DOTALL` 无法剥多行注释；Task 2B 🔴 红未同步 Round 3 规则 1–10 全部新增算法边界 | P2 | 规则 1/2 注释正则改为支持多行与未闭合注释的 `r"<!--[\s\S]*?(?:-->\|$)"`；Task 2B 🔴 红全量补齐 Round 3 规则 1–10 边界用例 |
| R4-13 | `S-13` 经过 `SessionMiddleware` 仍经 `PostgreSQLConfig.from_env()` 构造 `AsyncEngine`，原「零 PG IO」表述过宽 | P2 | 证伪留痕 #3 与 `S-13` 精确限定为「零 PG TCP IO，仍构造 `AsyncEngine`，须合法 `POSTGRES_*` 且 teardown 走 `_clear_resolver_caches()` 关池」 |
| R4-14 | `deferred-work.md` 7-5 节标题/导语漏同步 Round 3–4 与 `7-5-DF1`；Task 1B 🟡/Task 2 DoD 及 `R2-19`/`R3-07`/`R3-19`/`R3-22` 局部台账微调 | P2 | 同步更新 `deferred-work.md` 标题/导语及 `OD-8`/`OD-10`；Task 1B 🟡 补 `_UNSET`/`utc_now_after(self.updated_at)` 变异；Task 2 DoD 改「2 个 R1 配置工厂完成」；完成 4 条历史台账勘误 |

#### Round 5（2026-12-12 — 独立收敛终审[五节双向取证] + `dev-story` 全链路冷启动干跑，累计 11 项：P0×3 / P1×5 / P2×2 / P3×1）

| 编号 | 问题 | 严重度 | 修复方案（实测与冷启动干跑定谳） |
|---|---|---|---|
| R5-01 | `bs4 4.15.0` `Tag.get()` 经本机 `mypy --no-incremental` 实测推导为 `str \| AttributeValueList \| None`，直调 `.strip()`/`.lower()` 必报 `[union-attr]` | P0 | Task 2 约束明确在 `bs4_html_auditor.py` 封装 `_attr_str(tag: Tag, name: str) -> str \| None`（处理 `str`/`AttributeValueList`/`None`）并对 `descendants` 做 `isinstance(node, Tag)` 缩窄，零 `# type: ignore` |
| R5-02 | 集成夹具 `tests/integration/conftest.py::pg_session`（L556–569）未绑定 ContextVar，Subtask 6.2 直接调仓储会抛 `RuntimeError` 或绕过回滚污染真库 | P0 | Subtask 6.2 显式强制 ContextVar 单会话回滚用例包裹 `async with with_session(pg_session):` |
| R5-03 | `session_context()` 在退出块才执行 `commit()`，若照搬 `brand_template_repository.py` 将 `try` 放内层会漏捕提交期 `SQLAlchemyError` 与建连期 `OSError` | P0 | Task 2 约束强制参照 `token_usage_ledger_repository.py:86-93`，在仓储方法最外层用 `try: ... except (SQLAlchemyError, OSError)` 包裹整个 `async with session_context(factory):` 块（`provider is None` 校验放 `try` 外） |
| R5-04 | `docs/architecture/architecture.md` 与 `docs/architecture/interface-design.md` 实测全文为 `CRLF` 行尾 | P1 | Subtask 0.8 明注保持原 CRLF 行尾，改后以 `git diff --stat` 确认无全文件行尾改写污染 |
| R5-05 | Task 0.4 若沿用 7-4 `scope="class"` 的 `runtime_spec` 并注入 function-scope `monkeypatch` 必报 `ScopeMismatch` | P1 | Subtask 0.4 强制 `scope="class"` 时手工 `mp = pytest.MonkeyPatch()` 配 `try/yield/finally: mp.undo()` + 清缓存 |
| R5-06 | `TestAccessibilityCliConsumption` 若照搬 7-4 仅传 `--dry-run`，`check-contrast`/`audit-html` 缺必填参数会在 Typer 解析期 exit 2 | P1 | Task 5B 明确消费对参数化传完整 argv（含 `--fg`/`--bg`/`--file` + `--dry-run --format json`） |
| R5-07 | 网关 Redis 限流键实际经 `build_key("gateway_ratelimit", ...)` 带 `sisys:gateway_ratelimit:` 前缀，按裸串 `ip:<peer>` 删键会删空留脏 | P1 | BDD 约束与 Task 6.3/6.5 显式要求经 `build_key("gateway_ratelimit", f"{tier}:{identity}")` 清理双层限流键 |
| R5-08 | pre-commit `mypy` 含 `tests/`，裸 `object()` `_UNSET` 无法缩窄且负向非法类型测试易触 `[arg-type]` | P1 | 数据模型冻结 `_UNSET` 为私有 `Enum` 单例配 `Literal[_Unset.VALUE]` 自动缩窄；Task 1B 明确负向非法类型单测用 `cast(Any, ...)` 或 `bad: Any`，零 `# type: ignore` |
| R5-09 | `test_arch_rest_api.py:76-120` 硬编码扫描路由对象名 `router` 与认证依赖名 `get_current_user` | P2 | Task 4C 与 Task 7.2 显式锁定 `src/interfaces/api/accessibility.py` 使用 `router` 与 `Depends(get_current_user)` |
| R5-10 | OpenAPI 非空 `$ref` 属性位 `description` 逐字对齐、`table_formatter` 对 `tokens` 嵌套展平形态及 `--cost-budget 0` 边界提示 | P2 | Task 0.4、CLI 契约与 Task 5B 补齐三项实战注记 |
| R5-11 | `R5-A` 独立盲扫两项 P3：`create_app()` 装配期构造未建连引擎精确说明 + 3 处「400/422 屏幕阅读器错误摘要」简称统一为「四级」+ 同步收敛台账与 `sprint-status.yaml` 注释 | P3 | 修正 `S-16`/证伪留痕 #3、统一测试分类/结构树/File List 3 处措辞、勾选 Next Steps、写入五轮收敛声明并同步 `deferred-work.md` 与 `sprint-status.yaml` |

#### 五轮文档审查收敛声明（2026-12-12）

1. **周期闭合与提交链**：自基线 `51f059f4`（v1.0.0）起连续完成 Round 1（`ebf0dea8`, v1.1.0）→ Round 2（`f49e5abb`, v1.2.0）→ Round 3（`ec29192a`, v1.3.0）→ Round 4（`d226aa68`, v1.4.0）→ Round 5（本提交, v1.5.0）共 5 轮审查修订，无游离提交，全部修订经 pre-commit hooks 与 `import-linter`（5/5 契约通过）及 `detect-secrets` 校验。
2. **五轮累计修复统计（共 101 项）**：
   - Round 1：34 项（P0×12 / P1×12 / P2×6 / P3×4）
   - Round 2：20 项（P0×7 / P1×8 / P2×5 / P3×0）
   - Round 3：22 项（P0×11 / P1×7 / P2×3 / P3×1）
   - Round 4：14 项（P0×3 / P1×8 / P2×3 / P3×0）
   - Round 5：11 项（P0×3 / P1×5 / P2×2 / P3×1）
   - **合计**：P0×36 + P1×40 + P2×19 + P3×6 = **101 项全部清偿落位**。
3. **终审双路取证结论**：
   - **独立终审（R5-A）**：25/25 抽验修复全部实证落地零回潮；AC(9) / Task(9) / Subtask(63) / Port(3) / 方法契约(20) / 9 态 / 8 快捷键 / 异常(6) / 端点(6) / CLI(3) / `W-01`~`W-12`(12) / `DC-1`~`DC-10`(10) / `OD-1`~`OD-10`(10) / 前置留项(9) / BDD(23) / File List(48) 与 `deferred-work.md` 逐项 100% 闭合；DC-2 60+ 组色值与白标三预设 AAA 真值矩阵 W3C `0.04045` 复算零误差；盲扫零 P0/P1/P2，2 项 P3 已在 R5-11 清偿。
   - **`dev-story` 冷启动干跑（R5-B）**：逐 Subtask 0.1~8.5 对照真实源码与 `mypy`/`FastAPI`/`Typer`/`ReportLab`/`BS4` 运行态实测，识别并当场清偿 3 项动手即红 P0（`bs4 4.15.0` `Tag.get`、`pg_session` `with_session`、`session_context` 外层 `try`）与 7 项 P1/P2（`R5-01`~`R5-10`），核心符号与工具链实证 100% 通过。
4. **结构校验**：全文 GFM 表格列数 0 错误，63 个 Subtask 编号严格连续且 100% 落入追溯矩阵，12 条 `W-01`~`W-12` AST 符号全量传播至 Task 正文，三项用户立项裁定（2026-12-12）100% 保真。
5. **收敛判定**：**零 P0/P1/P2/P3 已知缺陷残留，文档审查五轮收敛闭环，Story 7.5（v1.5.0，`Status: ready-for-dev`）已具备直接进入 `dev-story` 无障碍实施的全部条件。**

---

### 🔍 代码审查发现 Review Findings [代码审查/修正必选]

**审查日期:** 2026-12-13 ~ 2026-12-14（5 轮 C1~C5 循环代码审查，已完成五轮收敛）
**审查模式:** full（多视角正交调研 + 业界对标优化方案 + 双视角 C3 评审门禁 + 真实变异实证 + 独立终审双向取证）

> 编号规则：`CR<轮>-<序号>` 专用于本 Story 代码审查修复台账（与文档审查 `R<轮>-<序号>`、偏离声明 `OD-n`、接线清单 `W-nn`、场景 `S-nn` 互不重叠）。

#### 需决策 Decision Needed

- 暂无（全部修复均在 2026-12-12 三项用户立项裁定与既有规范边界内收口）。

#### Round 1 优化修复方案与评审记录（2026-12-13 — 4 路并行调研，共 32 项：P0×3 / P1×13 / P2×11 / P3×5；C3 双视角复评均达【优秀】后全量落码实证）

| 编号 | 严重度 | 位置 | 问题根因与反例 | 业界最佳实践优化修复方案（v1.1 修订定稿） |
|---|---|---|---|---|
| CR1-01 | P0 | `src/infrastructure/accessibility/bs4_html_auditor.py:255-321` | `_extract_css_rules` 压栈重拷贝嵌套 `@media`/`@supports` 呈 O(N²) CPU DoS（5000 层耗时 7.2s）；`split(None,1)` 丢弃 `@media(min-width:768px){...}`；先剥注释吞引号内 `/*`；`pop()` 颠倒规则序 | 改写为严格单遍 O(N) CSS Syntax L3 词法+三态显式块栈（`"group"`/`"opaque"`/`"decls"`）：引号/转义（含引号外 `\`）优先于 `/*...*/`；`prelude` 单遍去注释且 `(...)`/`[...]` 内 `;` 不清空；`re.match(r"^@[a-z-]+", prelude.lower())` 识别分组 at-rule；`"opaque"`/`"decls"` 内遇 `{` 仅增 `inner_depth` 不压新帧（防未闭合 `{` O(N²) 退化），自然保源序 |
| CR1-02 | P0 | `tests/integration/test_integration_accessibility.py:192`、`tests/acceptance/test_acceptance_accessibility.py:187` | 关池读取不存在的 `resolver._singletons`（实际为 `_instances` / `peek_singleton()`）导致 teardown 关池恒空转、泄漏实时连接池 | 改用公共 API `resolver.peek_singleton("redis_connection_manager")` 与 `resolver.peek_singleton("postgresql_async_engine")` 并验证真实释放 |
| CR1-03 | P0 | `tests/unit/interfaces/api/test_exception_handlers.py:1532-1609` | 新增 `TestAccessibilityErrorConsistency` 误插在 `TestExceptionHandlersRegistration` 中部，劫持其既有方法并污染 nodeid 与 `W-07` 边界 | 仅将 `TestAccessibilityErrorConsistency` 自身 2 个测试方法（L1544–1596）移至 L1609 之后，将原属 `TestExceptionHandlersRegistration` 的 `test_exception_handlers_class_registers_four_handlers`（L1597–1609）完整归还其内部 |
| CR1-04 | P1 | `src/domain/entities/accessibility_preference.py:82-83` | `created_at`/`updated_at` 默认值在模块导入期求值永久冻结且两行微秒差，独立 `default_factory` 亦存在微秒差与仅传未来 `created_at` 冲突 | 定义私有 `class _DefaultNow(datetime): pass` 哨兵 `_DEFAULT_NOW` 赋给两字段；`__post_init__` 两者皆默认时单次 `datetime.now(UTC)` 赋双值（`created_at == updated_at`），仅 `updated_at` 默认时取 `norm_created`（显式 `None` 仍抛 242） |
| CR1-05 | P1 | `src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py:156-174` | 冷启动并发首次 `upsert`（B 先插 `T2`，A 冲突更新 `T1<T2`）返回 `updated_at < created_at` 触发 `_to_entity` 抛 `EXCEPTION_242` | `ON CONFLICT DO UPDATE` 中 `updated_at` 用 PG 原子 `func.greatest(Model.created_at, Model.updated_at, insert_stmt.excluded.updated_at)`；同步更新 `test_accessibility_preference_repository.py:143` 为 `assert "created_at =" not in update_clause` + `assert "greatest(" in update_clause.lower()`，补冷启动并发集成测试 |
| CR1-06 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:210-252,854-857` | 单布尔合并追踪 `outline-style`/`outline-width` 且忽略 `!important`；`outline: 2px` 等缺样式简写与多 token 假替代误判通过；内联静态属性误当焦点替代 | `_evaluate_focus_declarations` 追踪 `(style_state, width_state, color_state)` 及 `alt_state` 各带 `imp: bool`（`outline` 简写缺样式且非 `var(` 置 `style="none"`，`outline: auto\|solid\|...` 置可见，`transparent`/零 alpha 置不可见）；括号深度感知切分 `box-shadow` 逗号层与顶层 token（放行 `rgba(...)`/`currentColor`）；内联 `style` 传 `allow_alt_styles=False` |
| CR1-07 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:786-853` | `:focus-visible` 空块或无关声明误记恢复且后块禁用未撤销；`.card:focus-within a:focus` 错切；`:not(:focus-visible):focus` 及属性串/转义类名误报 | `_split_selectors` 补引号/`[...]`/`(...)`/`\` 感知；对 `norm` 生成等长空白掩码串（掩蔽 `[...]` 与 `\x`），用独立 `:focus(?![a-z0-9_-])` / `:focus-visible(?![a-z0-9_-])` / 两种 `:not(\s*:focus-visible\s*)` 匹配位置切回原 `norm` 提取 `base`；`:focus-visible` 块三态更新（抑制/显式恢复/无关声明 no-op） |
| CR1-08 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:191-202,884-887` | `_parse_declarations` 朴素 `split(";")` 漏注释剥离且不感知引号/括号，实测 4 类绕过规则 8/9 | 实现单遍 `list[str]` 引号/括号/注释感知声明切分器返回 `(prop, val, is_important)`（用 `r"\s*!\s*important\s*$"`）；同步更新规则 9（L884–887）3 元组解包并维护 `decl_imp` 尊重 `!important` |
| CR1-09 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:111-164,534,629,714,956` | AccName 1.1 目标自身 `aria-label`/`img[alt]`/`<svg>`/`<h1>` 缺失；规则 3/4/10 祖先链 `aria-hidden` 缺失；`<label for>` 兼包裹未排除自身子树；互引可能死循环 | 单遍迭代前序 DFS 预建 `all_tags`/`id_map`/`label_for_map`/`doc_order`/`hidden_tag_ids`/`tables_with_header`；规则 3/4/10 入口查 `hidden_tag_ids`；`_accessible_text` 仅检自身 `_is_aria_hidden`（保 AccName 1.1 被直接引用隐藏子树可提取）；`<label for>` 传 `exclude_tag_ids={id(ctrl)}`；`_resolve_labelledby`/`_accessible_text` 传 `in_labelledby` + `visited_ids` 禁二次展开杜绝循环递归 |
| CR1-10 | P1 | `src/interfaces/adapters/accessibility_adapter.py:23` | `_ANSI_ESCAPE_RE` 漏 OSC 8 ST（`\x1b\\`）、C1 CSI/OSC，混合 OSC 跨 ST 贪婪吞噬正文 | 按严格顺序（OSC 含 C1 `\x9d` → 7/8-bit CSI → 2 字节 Fe）升级正则：`r"(?:\x1b\]\|\x9d)[^\x07\x1b\x9c]*(?:\x07\|\x1b\\\|\x9c)\|(?:\x1b\[\|\x9b)[0-?]*[ -/]*[@-~]\|\x1b[@-Z\\-_]"` 并补单测 |
| CR1-11 | P1 | `src/interfaces/api/exception_handlers.py:522,556,594-633` | `_handle_pydantic_error` 直传 `exc.errors()` 遇异常对象 `ctx.error` 或非 UTF-8 `bytes` 崩成 500；`request_id` 未做 ASCII/CRLF 归一可致 `MutableHeaders` 崩或头注入 | 422 改 `try: json.loads(exc.json()) except ValueError: json.loads(exc.json(include_input=False))`；提取 `_extract_request_id(request)` 显式判 `None`、禁 `\r`/`\n` 并校验 `text.isascii()` 统一 4 处理器 |
| CR1-12 | P1 | `src/interfaces/cli/controllers/accessibility_controller.py:232-254` | `audit-html` 分步 `is_file`/`stat`/`read_text` 存 TOCTOU、遇 FIFO 阻塞且漏捕 `PermissionError` | 改为 `os.open(path, os.O_RDONLY \| O_NONBLOCK)` + `os.fstat(fd)` 验 `S_ISREG`（失败先 `os.close(fd)` 抛 `NotFoundError(202)`）+ `os.fdopen(fd, "rb")` 有界读 `MAX_CLI_HTML_FILE_BYTES + 1`，规范映射 `202`/`PermissionDeniedError(204)`/`201`；无权限单测用 `monkeypatch` 防 CI root 假红；同步 Story 3 处异常计数 |
| CR1-13 | P1 | `tests/contracts/test_api_contract_accessibility.py:168-405` | 递归对账漏 `required`/`type`/`format`/可空/5 枚举值/`operationId`；`runtime_spec` 无条件 `clear_singleton()` 漏关池且驱逐同 worker 事件处理器 | 补全全维度深度递归对账（query `parameters` 剥 `schema.title`/`description`）+ 6 类负样本自检 + `413` 含 `GatewayPayloadTooLargeError`；`runtime_spec` 仅按需暂存并弹出 `resolver._instances.pop("auth_service", None)` 于 `finally` 恢复（禁 `clear_singleton()`） |
| CR1-14 | P1 | `tests/integration/test_integration_accessibility.py:75-85`、`tests/acceptance/test_acceptance_accessibility.py:159,171-175` | `_fresh_peer()` 进程内固定自增在多进程并发 CI 下碰撞同一 Redis 限流桶 | 改用 `uuid4().int` 生成 `198.18.x.y` 随机 IP（避 `.0`/`.255`） |
| CR1-15 | P1 | `tests/integration/test_integration_accessibility.py:337-755`、`tests/acceptance/test_acceptance_accessibility.py:477-495` | 缺真实 PG 缺表 `ProgrammingError->StorageError` 实测；50 并发漏 Redis 池断言；Alembic 子进程缺 `timeout` 且异常漏 `dispose`；验收 `given_pg_ready` 未先试 Alembic | 独立引擎 `connect_args={"server_settings": {"search_path": "pg_temp"}}` 零 DDL 验 `get`/`upsert`/`delete` 真 PG `StorageError`（`isinstance(exc.cause, ProgrammingError)`）；集成与验收 `S-21` 均经 `get_client().connection_pool` 验 Redis 池归位；全部 `subprocess.run` 补 `timeout` + 嵌套 `finally: dispose()`；验收 `given_pg_ready` 加模块级 `_PG_MIGRATION_DONE` 先探活再试 Alembic 失败回退 `create_all` |
| CR1-16 | P1 | `tests/unit/architecture/test_arch_accessibility.py:101-314` | 判环 `__init__.py` 截尾丢边；`from src import infrastructure` 及相对导入绕过分层；零事件漏 `ast.Import`/`posonlyargs`/`vararg`/`kwarg`/`resolve()`；`event_channels` 键名误猜 | 本地实现 `_iter_full_imports(tree, module_name, is_package)` 覆盖直接与相对导入绕过；零事件补全全参位与 4 事件端口 `resolve()` 字面量；路由改 AST；直读 `raw_cfg["event_channels"]` 并补正负自检 |
| CR1-17 | P2 | `src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py:175,200` | 共享 ContextVar 会话 `session.expire_all()` 连带过期同请求其他表 ORM 实体引发 `MissingGreenlet`；`upsert` 在 `populate_existing=True` 下再 `expire(row)` 亦有害 | `upsert` 依赖 `.returning(Model).execution_options(populate_existing=True)` 原地全列刷新并移除 `expire_all`/`expire`；`delete` 改 `.returning(Model.user_id).execution_options(synchronize_session="fetch")`；同步更新单测验证 `execution_options` 且零调 `expire_all` |
| CR1-18 | P2 | `src/domain/services/wcag_compliance_service.py:342-380`、`src/application/services/accessibility_service.py:152-154`、`src/interfaces/adapters/accessibility_adapter.py:58` | `get_tokens("dark")` 的 `statuses` 错用浅色背景令牌与暗色 `palette` 割裂 | `WcagComplianceService.encode_status`/`list_status_catalog` 与 `AccessibilityAdapter.encode_status` 同步增加向后兼容可选参数 `theme: str \| None = None`，`get_tokens(theme)` 透传对齐三套主题（实测 `dark` 9 态均 ≥6.85:1） |
| CR1-19 | P2 | `src/domain/value_objects/accessibility.py:255-268` | `AccessibilityTokenPalette.__post_init__` 漏 `isinstance(colors, Mapping)`、`ColorHex` 色值校验及 `shortcuts` 类型检验与 `tuple` 强转 | 校验 `colors` 为 `Mapping` 且逐值与 `focus_ring_color` 经 `ColorHex` 归一；校验 `shortcuts` 为非 `str`/`bytes`/`bytearray` 的 `Sequence` 且逐项为 `KeyboardShortcutSpec` 后强转 `tuple`，违约抛 `EntityValidationError(242)` |
| CR1-20 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:360-368` | `_detect_inline_contrast_target` 无条件先判 `<h1>`/`<h2>` 为 `LARGE_TEXT`，放行 `12px` 小字号 `<h1>` | 先解析显式 `font-size`，仅未声明显式 `px`/`pt` 时才对 `<h1>`/`<h2>` 回退 `LARGE_TEXT` |
| CR1-21 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:77-82,534,746,756` | `_role_tokens` 无序集合交集违背 WAI-ARIA 1.2 §8.1，`role="img none"`/`"table presentation"` 误豁免 | 内置 WAI-ARIA 1.2 全部 82 个非抽象具体角色集 `_VALID_ARIA_ROLES`，改写为有序首有效角色 `_effective_role(tag)` |
| CR1-22 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:948` | 规则 10 `href[1:].strip()` 裁剪 `#` 后空白放行非法 `# main` | 改为 `target_id = href[1:]` 并拒绝空串或含任意空白的片段标识 |
| CR1-23 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:91-108,751-759` | 规则 7 嵌套无表头表呈 O(D×N) 退化；`_element_snippet` 对超大属性值先全量拼接再切片 | 规则 7 并入单遍迭代前序 DFS 统计 `tables_with_header`（O(N)）；`_element_snippet` 按剩余预算提前切片属性值 |
| CR1-24 | P2 | `src/interfaces/adapters/accessibility_adapter.py:187-262` | `format_cli_accessible` 纯 ANSI 串未回退「无」、`Decimal`/`UUID` 拆行、`bytearray`/`memoryview` 拆字节、`set` 乱序、缺循环引用保护 | 纳入 `bytearray`/`memoryview`、反向判定标量、`no_color` 透传进 `_render_lines`/`_scalar_text` 先剥 ANSI 再判空、`set` 用 `(type(x).__qualname__, str(x))` 排序、活动祖先集 `add`/`finally: discard` + DAG/真环双单测 |
| CR1-25 | P2 | `src/interfaces/cli/commands/accessibility_commands.py:47,75,100`、`src/interfaces/cli/controllers/accessibility_controller.py:83,164,216` | 3 命令返回 `-> None` 丢弃退出码；`CommandContext.command` 多带 `"sisys "` 前缀偏离全仓 7 组惯例 | 3 命令改为 `-> int` 并 `return`；`command` 对齐 `"accessibility <subcmd>"` 并在单测/契约显式断言 `payload["command"]` |
| CR1-26 | P2 | `tests/unit/domain/`、`tests/unit/interfaces/` 多文件 | sRGB 低段 `_SRGB_LOW_DIVISOR` 突变存活；常量循环自证；漏 `200`/`TRITANOPIA`/路由末级 fallback/CLI `table`/`pretty`/合规 HTML 单测 | 增 `relative_luminance("#0A0A0A") == pytest.approx(10 / 255 / 12.92, abs=1e-9)` 精确锚、字面量期望表、补全全部遗漏边界与分支断言 |
| CR1-27 | P2 | `_bmad-output/implementation-artifacts/stories/7-5-accessibility-design-wcag.md`、`sprint-status.yaml` | Story 底部版本滞留 `v1.5.0`、AC/门禁复选框未勾、Dev Record/Summary 停在 `ready-for-dev`、`sprint-status` 未注明 `23 场景 + 1 绑定校验` | 同步 Story 底部版本与全部已达成勾选（显式保留业务方评审/无 P0/P1 代码审查/推进至 `done` 未勾）、Dev Agent Record、Completion Summary 及 `sprint-status.yaml` 注记 |
| CR1-28 | P3 | `src/infrastructure/config/accessibility.py:13-18` | 顶层急切导入 `bs4` 拖累 `bootstrap()` 约 27ms | 将重适配器导入下沉至 `build_*` 函数体内（注解走 `TYPE_CHECKING`） |
| CR1-29 | P3 | `src/application/services/accessibility_service.py:224-247,270-279` | `BrandColorCheckItem` 保留小写色值与 `evaluation` 大写不一致；`audit_html` 先全串 `strip()` 再验长且漏零宽/BOM 格式符 | 复用 `evaluation.foreground`/`background`；`audit_html` 先 O(1) 验 `isinstance` 与长度，再以 `all(ch.isspace() or unicodedata.category(ch) == "Cf" for ch in html)` 短路判空 |
| CR1-30 | P3 | `docs/api/openapi.yaml:2262-2302`、`src/interfaces/api/accessibility.py:413-570` | `openapi.yaml` 漏 `POST /validate/html` `413` 响应；6 路由缺显式 `operation_id` 致运行态 ID 漂移 | `openapi.yaml` 补内联 `413` 响应；6 路由显式传一致 `operation_id` 并纳入契约对账 |
| CR1-31 | P3 | `accessibility_preference.py`、`accessibility_preference_repository.py`、集成/验收测试 | `with_updates(now=...)` 允许显式倒退；实体/仓储公开方法漏 `Raises:`；验收 46 步骤缺中文 docstring；`_pg_url` 裸 f-string 拼密码 | `with_updates` 对显式 `now` 先 `_ensure_utc_datetime` 再守 `norm_now < self.updated_at`；补齐 docstring `Raises:` 与 46 步骤单行中文 docstring；`_pg_url` 改 `URL.create` |
| CR1-32 | P3 | `bs4_html_auditor.py:32-34,464,499`、`accessibility_controller.py:256` | 规则 1/2 遇 `<script>` 内 `"<html>"` 误触发（分步正则存 ReDoS 与注释互吞）、BCP 47 拒合法私有扩展；`audit-html` 运行循环内调用泄漏未 await 告警 | 规则 1/2 合并为单遍非 ReDoS 正则 `r"<!--[\s\S]*?(?:-->\|$)\|<(script\|style\|textarea)(?=[\s>/])[^<>]*>[\s\S]*?(?:</\1\s*>\|$)"` 并升级完整 RFC 5646 BCP 47 正则；`_run_coro(coro_factory)` 先查 `asyncio.get_running_loop()` 再构造协程 |

#### Round 2 优化修复方案与评审记录（2026-12-14 — 3 路回归/对抗/传播并行调研，共 22 项：P0×0 / P1×12 / P2×8 / P3×2 + Defer `7-5-DF2`；C3 双视角复评均达【优秀】后全量落码实证）

| 编号 | 严重度 | 位置 | 问题根因与反例 | 业界最佳实践优化修复方案（v2.1 修订定稿） |
|---|---|---|---|---|
| CR2-01 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:795-813` | CSS Syntax L3 §5.4.6 规定 EOF 自动闭合开放块；`<style>button:focus{outline:none</style>` 与未闭合 `@media` 块静默漏报 | 主循环结束后逆序弹出栈中残留 `"decls"` 帧并将 `(prelude, "".join(body_chars))` 追加至 `leaf_rules` |
| CR2-02 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:59-64,826-868,1357-1417` | 选择器未感知复合主体、函数伪类与伪元素，误杀 MDN 官方 `button:not(:focus-visible)`、`button:not(:focus)`、`button:focus::after`、`button:focus .icon`、`div:has(:focus)` 与 `button:is(:focus,:hover)` | 引入 `_classify_focus_selector(norm)`：先归一组合符空白（`.card>button` == `.card > button`），按顶层组合器拆出祖先前缀与最末 compound selector（祖先含 `:focus` 则整条跳过以消解 `a:focus :not(:focus-visible)` 与 `button:focus .icon`，附着 `::` 或单冒号 `:before`/`:after`/`:first-line`/`:first-letter` 跳过）；在最末 compound 内按词法精确移除焦点伪类构造 `base`（保留祖先上下文，禁止 `:is(button:focus-visible)` 剥空成 `base=""` 误落全局豁免），准确区分 `"focus_not_fv"`/`"focus_visible"`/`"focus"`/`None` |
| CR2-03 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:687,1341-1418` | 跨块/跨 `<style>` 级联顺序、跨维 `!important`、`outline-width: 2px` 单独恢复及无关块污染 `last_order` 导致 4 类错判 | 按 CSS Cascade L4 **合成键盘焦点声明流**：修正 `explicit_visible_outline` 要求 `style_state == "visible"`；跨文档全部 `<style>` 按全局文档序收集规则，对每个出现过的 `focus` `base` 将同 `base` 的 `:focus` 声明与同 `base` 及全局 `""`/`"*"` 的 `:focus-visible` 声明按源码序合流一次性输入 `_evaluate_focus_declarations`；同时对每个 `:focus-visible` `base` 的自身聚合流单独评估（防无 `:focus` 时的 `:focus-visible{outline:0}` 漏报），并校核 `focus_not_fv` 仅在同/全局 `:focus-visible` 聚合态受抑制时报错 |
| CR2-04 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:51-54,558-565` | CSS Color 4 空格分隔零 alpha（`rgb(0 0 0 / 0)`、`hsl(0 0% 0% / 0%)`、`rgba(0,0,0,.0)`）漏判；单支路扩展会误杀 3 参不透明 `rgb(255, 0, 0)` | 拆分为**双支路零 alpha 正则**：① 逗号语法仅匹配 `rgba?`/`hsla?` 且强制 **3 个逗号**（第 4 参才为 alpha）：`^(?:rgba?\|hsla?)\((?:[^,()]+,){3}\s*[+-]?(?:0(?:\.0+)?\|\.0+)%?\s*\)$`；② 斜杠语法覆盖 `rgba?`/`hsla?`/`hwb`/`lab`/`lch`/`oklab`/`oklch`/`color` 且支持一层嵌套括号 `(?:[^()]\|\([^()]*\))*` 后接 `/\s*[+-]?(?:0(?:\.0+)?\|\.0+)%?\s*\)` |
| CR2-05 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:32-37,927,1012,1047` | 规则 1/2 原始正则误触发 `<div title="<html>">`、`<div title="<head>">` 与 `<script data-x="<">` | 改为遵循 HTML5 §13.2.5 四硬约束的 O(N) 轻量标签扫描器 `_find_explicit_root_tags(html)`：① 属性引号内无反斜杠转义；② 仅在开标签 `=` 后（允空白）首字符为 `"`/`'` 时进引号态（不误吞 `data-x=a'b`）；③ `script`/`style`/`textarea`/`title` 为 raw text/RCDATA 不解析引号，遇首个 `</tag(?=[\t\n\f\r />])` 闭合；④ 覆盖 `<!DOCTYPE>`、`<!-->`/`<!--->` 及未闭合引号/注释至 EOF 严格单调推进 |
| CR2-06 | P1 | `src/interfaces/api/exception_handlers.py:452,512-648` | `_extract_request_id` 放行 `0x00–0x1F`/`0x7F` 控制符且 `.strip()` 会吞尾随 `\r\n`；`build_domain_error_response` 直写未清洗 `request_id`；无中间件时 400/422/423 缺 `X-Request-ID` 头 | 抽取共享 `_sanitize_request_id(raw)`：对原始 `str(raw)`（**禁 `.strip()`**）直走 `re.fullmatch(r"[\x21-\x7e]{1,128}", raw_str)`，非法返回 `"unknown"`；在 `_extract_request_id` 与 `build_domain_error_response` 双入口共用并令全出口统一附带 `X-Request-ID`（`ExceptionContextMiddleware`/网关入口清洗登记 `7-5-DF2` 并交叉引用 `7-3-DF30`） |
| CR2-07 | P1 | `src/interfaces/adapters/accessibility_adapter.py:211-300` | `format_cli_accessible` 纯递归无深度上限，1500 层非环嵌套（含 `screen_reader=False` 不增 `indent` 的嵌套 list）抛未捕获 `RecursionError` | 引入独立递归参数 `depth: int = 0` 与 `_MAX_RENDER_DEPTH = 64`，在 `_render_lines` 入口统一拦截返回 `"（嵌套深度超限，已省略）"`；单测覆盖 1500 层 dict 与 `screen_reader=False` 1500 层 list |
| CR2-08 | P1 | `src/interfaces/cli/controllers/accessibility_controller.py:86-103` | `_read_html_file_bounded` 未拦截空路径或含 NUL 字节路径，`os.open` 逃逸内置 `ValueError` | 前置校验 `if not file_path or "\x00" in file_path:` 统一抛 `ValidationError(EXCEPTION_201, context={"field": "file", "reason": "invalid_path"})` |
| CR2-09 | P1 | `tests/integration/test_integration_accessibility.py:209`、`tests/acceptance/test_acceptance_accessibility.py:228,284,359` | 集成与验收仍全量调用 `resolver.clear_singleton()` / `clear_scoped()`，残留 5-5 同款驱逐事件处理器与破坏 `outbox_repo` 旧引擎风险 | 明文冻结 14 个 SINGLETON 端口 `_ACCESSIBILITY_ISOLATED_PORTS`（含 `postgresql_connection_manager`/`api_security_service`/`injection_detector`/`redis_*`/`token_blacklist`/`auth_service`/`session_factory`/3 无障碍端口）：先暂存原实例并弹出（严禁关闭旧池），teardown 仅对新建池（`cur is not saved`）执行 `close()/dispose()` 并精确恢复原映射；`S-16` 复用同清单做零 IO 暂存恢复；`S-18`/`S-19` 仅复位 `set_event_loop`；禁用全量 `clear_scoped()` |
| CR2-10 | P1 | `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py`、`tests/unit/infrastructure/storage/test_accessibility_preference_repository.py` | `bs4_html_auditor.py` 覆率 89%/87%、`config/accessibility.py` 在 `tests/unit` 仅 40% | 补齐 `bs4_html_auditor.py` 全部未覆盖分支及 CR2-01~05/13~15 新分支单测（推至 ≥95%）；在既有仓储单测补 3 个 `build_*` 工厂单测并显式调用惰性 `session_factory_provider` lambda（达 100%，不增文件数） |
| CR2-11 | P1 | `tests/unit/interfaces/cli/test_accessibility_commands.py`、`tests/acceptance/test_acceptance_accessibility.py` | 真 `os.mkfifo`（`O_NONBLOCK`）与有界读超限（TOCTOU）全仓零测试 | 单测与验收 `S-19`（仅改步骤实现、不动 `.feature` 场景名与步骤句保绑定）补真 `os.mkfifo` 非阻塞 `NotFoundError(202)` 验证；单测补 `fstat.st_size=0` 读出超 2 MiB 触发 201、NUL 路径 201 与 `OSError` 201 |
| CR2-12 | P1 | Story 7-5、`sprint-status.yaml`、`deferred-work.md` | `sprint-status.yaml` 尾部 4 处滞留 `ready-for-dev`；Story 残留 `expire_all`/缺 `413`/缺 `dark` 9 态/L383/L384/L425/L515 覆盖率误勾；`deferred-work.md` 漏交叉引用 `7-3-DF30` | 全量同步上述全部二阶传播位点与台账状态（`7-5-DF2` 显式交叉引用 `7-3-DF30` 并在落码后同步实测数据） |
| CR2-13 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:45-48,168-186,576-604,670-674` | 单边边框 `border-bottom` 与 `background: #0958D9 none` 误报；非法负 `outline-width: -2px` 漏报；缺 `@scope`/`revert-layer` | 新增 `_is_positive_length` 供 `outline`/`outline-width`/`border*` 拒绝负长度（保留 `_LENGTH_TOKEN_RE` 负号不误伤 `box-shadow: -2px 0 0 0 #0958D9`）；`_ALT_FOCUS_PROPS` 增单边/逻辑边框；`background` 简写走独立分支过滤 repeat/position/size/box 关键字（放行 `#0958D9 none`、拒绝 `none`/`transparent none`/`none no-repeat center`）；`revert-layer` 双表补齐，`_GROUP_AT_RULES` 补 `@scope` |
| CR2-14 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:384-487,738-812` | 无引号 `url(https://ex.com/a}b)` / `url(https://ex.com/a/*b)` 在 `_extract_css_rules` 与 `_parse_declarations` 均破坏词法 | 在 `_extract_css_rules`（覆盖 `"decls"` 与 `"opaque"` 帧）与 `_parse_declarations` **同步**支持无引号 `url(...)` 词法态：仅在词边界 `url(` 跳过紧随空白后首字符非 `"`/`'` 时进入，识别 `\x` 双字符转义跳过 `/*` 与 `}` 直至闭合 `)`，绝不误伤带引号 `url("https://ex.com/a)b")` |
| CR2-15 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:305-309,960,1178-1325` | 隐藏标题/表未按 `hidden_tag_ids` 过滤；`_accessible_text` 的 `img` 漏 `aria-label`/`aria-labelledby`；`<label>` 重复 ID / `for=""` / 多控件违 HTML5 §4.10.4 | 规则 6/7（及 DFS L960 排除隐藏/展示 `<th>`，**严禁**扩及规则 4 控件集）过滤 `hidden_tag_ids` 与展示角色；`_accessible_text` 入口将 `id(root)` 并入 `visited_ids`，`img` 按 `aria-labelledby`（非嵌套）→`aria-label`→`alt` 取名；规则 4 校验 `id_map.get(ctrl_id) is ctrl`，包裹 `<label>` 用 `not anc_label.has_attr("for")` 且仅绑首个可标记控件（排除 `input[type=hidden]`） |
| CR2-16 | P2 | `src/application/services/accessibility_service.py:102-276` | 端口直调传入非 `Mapping`/非 `str` 键/非 `Sequence`/非 `ContrastPairInput` 泄漏 `TypeError`/`AttributeError`；`audit_html(123)` `reason` 写 `empty_html` | `update_preferences`/`audit_brand_colors` 在 `sorted(...)` 前校验 `Mapping` 且全部键为 `str`；`validate_contrast_batch` 校验非 `(str, bytes, bytearray)` 的 `Sequence` 且元素均为 `ContrastPairInput`；违约抛 `ValidationError(201)`；`audit_html` 非 `str` 改 `reason="invalid_type"` 并同步提示文案 |
| CR2-17 | P2 | `src/interfaces/cli/controllers/accessibility_controller.py:186-347` | CLI `tokens` 与 `audit-html` 在默认 `--format table` 与 `--format pretty` 下输出 2041 字符 Python repr 终端不可读 | 保持 `json`/`accessible` 完整载荷不变；对齐 7-4 `system_controller.py` 在 `table`/`pretty` 下输出人类可读扁平摘要（空列表用 `"-"` 占位），并补 `audit-html` `table`/`pretty` 无 repr 噪声单测 |
| CR2-18 | P2 | `src/interfaces/adapters/accessibility_adapter.py:24-28` | `_ANSI_ESCAPE_RE` 漏未闭合 OSC 与 DCS/SOS/PM/APC 序列；合并正则会使 DCS 误认 BEL 且未闭合尾序列回退 Fe 泄漏 | 拆为两分支正则配 `(?=\x1b)\|\Z`：OSC（`(?:\x1b\]\|\x9d)[^\x07\x1b\x9c]*(?:\x07\|\x1b\\\|\x9c\|(?=\x1b)\|\Z)`）与 DCS/SOS/PM/APC（`(?:\x1b[PX^_]\|[\x90\x98\x9e\x9f])[^\x1b\x9c]*(?:\x1b\\\|\x9c\|(?=\x1b)\|\Z)`） |
| CR2-19 | P2 | `src/interfaces/adapters/accessibility_adapter.py:137-162,235` | 纯 ANSI 键输出 `": val"`、`None` 键与标量不统一；级别 1/2 空 dict 伪造条目遮蔽级别 3 且 `loc=["",""]` 产出 `"."` | 键名统一复用 `_scalar_text(key, no_color)`；级别 1/2 跳过空 `Mapping` 并过滤空白 `loc` 分段；标量 `raw_loc` 改 `(str(raw_loc).strip() if raw_loc is not None else "") or "unknown"`（防误杀 `0`） |
| CR2-20 | P2 | `tests/integration/test_integration_accessibility.py:213-227`、`tests/acceptance/test_acceptance_accessibility.py:211-223,642,1075` | `_acquire_every_redis_pool_connection()` 每次拉起 100 条真 Redis TCP 连接挤压 CI `maxclients`；验收 `S-03`/`S-13` 漏 `dark` 9 态断言 | 改为轻量 `_assert_redis_pool_clean()`（验 `_in_use_connections == 0` + 借还 1 条连接 + `ping()`）；验收 `S-03`/`S-13` 补 `dark` 9 态断言 |
| CR2-21 | P3 | 领域/应用/仓储/适配器 4 处单测文件 | 仅 `created_at` 缺省、`audit_html` 非 `str`/非法 `level`、ContextVar 路径 `StorageError`、标量 `loc` 等低频分支未测 | 补齐精简边界单测，将核心模块覆盖率推至 ≥98% |
| CR2-22 | P3 | `tests/acceptance/test_acceptance_accessibility.py:1531` | `S-23` 子串检查 `class TestAccessibilityErrorConsistency` 无法防缩进误嵌套回归 | 改用 `ast.parse` 断言 `TestAccessibilityErrorConsistency` 位于 `tree.body` 顶层 |

#### Round 3 优化修复方案与评审记录（2026-12-14 — 2 路极端链路推演与 30 项突变体侦察，共 12 项：P0×1 / P1×7 / P2×3 / P3×1；C3 双视角复评均达【优秀】后全量落码并经 12/12 真实变异实证击杀）

| 编号 | 严重度 | 位置 | 问题根因与反例 | 业界最佳实践优化修复方案（v3.1 修订定稿） |
|---|---|---|---|---|
| CR3-01 | P0 | `src/infrastructure/accessibility/bs4_html_auditor.py:1214,1283-1291,1893-1903` | `_classify_focus_selector` 链式 `":is(a,b)"*16+":focus"` 指数级展开（端到端 106s）；1200 层嵌套 `:is(...)` 抛 `RecursionError`；规则 8 步骤 3 为 `O(B×E)` 8000 base 耗 1.73s | 两阶段有界 BFS 展开：按**总候选数**（`len(final)+len(queue)+len(branches) <= 64`）与最大深度 `max_depth=8` 计费，超限/超深保留当前未展开串送入阶段二防丢 `:focus`；复用 `masked` 切片 + C 级 `re.compile(r"[()]").finditer` 括号配对（1200 层实测无 cov 48ms、带 `--cov` 251ms，Round 4 CR4-02 进一步优化与对齐阈值）；规则 8 步骤 3 按 `base` 预分桶（Round 4 CR4-01 再升级线段树消 `O(B×G)`） |
| CR3-02 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:1284-1291` | `:focus`/`:focus-visible` 位于含宿主 `:is()`/`:where()` 之前时丢状态；若裸拼接 `f"{prefix}{branch}{suffix}"` 会将 `.btn:focus:is(button,a)` 粘成 `.btn:focusbutton` 漏报 | 两阶段先展开最末 compound 中所有 `:is()`/`:where()` 再统一做单遍焦点分类；合并 `branch` 时拆为 `(b_anc, b_tail)`，类型/通配开头的 `b_tail` 前置于 `.#:[` 前缀，双类型合并同标签/`*` 并剪枝互斥标签，杜绝拼接粘连 |
| CR3-03 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:1273-1282` | `simple_pseudos` 仅按 `startswith(":")` 判定致复合/嵌套伪类漏报；且 `all([]) == True` 会令空 `:is()` 误入快路径 | 收紧快路径为 `bool(branches) and all(re.fullmatch(r":[a-z0-9_-]+", b) for b in branches)`，其余全部走有界展开 |
| CR3-04 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:1307-1308` | 后代组合符尾空时（如 `.modal :focus` 与 `.modal:focus`、`* :focus` 与 `*:focus`）生成相同 `base` 碰撞漏报 | 当 `anc_prefix` 非空且 `cleaned_tail == ""` 时显式保留通配目标 `f"{anc_prefix} *"`（`* :focus`→`"* *"` 不入全局豁免） |
| CR3-05 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:1267-1271` | CSS Selectors L4 `:not(:focus-visible, .disabled)` 逗号列表误报 ERROR；`:not(:focus-visible, :focus)` 永不聚焦不应归为 `focus_not_fv` | 对 `:not(...)` 参数执行 `_split_selectors` 逐项规范化：若含 `":focus"` 直接返回 `[]`；若含 `":focus-visible"` 置 `has_not_fv=True` 并保留其余否定分支 |
| CR3-06 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:282-286` | `_find_explicit_root_tags` 标签名扫描在 `_`/`.` 提前截断，`<html_custom>`/`<html.foo>`/`<head_widget>` 误触发规则 1/2 | 对齐 HTML5 §13.2.5.8：标签名扫描至空白（` \t\n\r\f`）/`/`/`>` 终止 |
| CR3-07 | P1 | `tests/integration/test_integration_accessibility.py:192-207`、`tests/acceptance/test_acceptance_accessibility.py:195-210,1198` | 14 端口隔离漏网 `exception_metrics`（递增全局计数污染下游）与 `metrics`（冷 worker 下残留断言假红）；`S-16` 新建池未关闭 | 两处扩展为 **16 端口**（增 `"exception_metrics"` 与 `"metrics"`）；`live_env` 在暂存前记 `before_keys`，无前置异常时双向断言 `set(instances.keys()) == before_keys`；验收清理废弃 `uses_external_io`/`close_new_pools` 开关，统一关闭所有 `cur is not saved` 新建池 |
| CR3-08 | P1 | 单元与集成多测试文件 | 30 项核心突变体侦察检出 16 项真实存活突变体 | 逐项补齐高判别力击杀断言并落位 3 项防掩盖细化：① `/validate/contrast` 覆双非空+单空单合法三组断言 `reason=="mutually_exclusive_required"`；② 400/422/423 `X-Request-ID` 与 `"x"*128` 不挂 `ExceptionContextMiddleware`；③ skip-link 主区后构造 `<main><a href="#m"><nav>` 单独隔离击杀 `link_idx < main_idx`；DB CHECK 收紧 `99/201` 与 `1/7`；配真实变异抽验 |
| CR3-09 | P2 | `src/interfaces/cli/controllers/accessibility_controller.py:138-150` | `os.fdopen(fd, "rb")` 本身抛 `OSError` 时未关闭 `fd` 导致文件描述符泄漏 | `os.open` 后用单一 `try ... finally: if fd >= 0: os.close(fd)` 管理所有权，`fh = os.fdopen(fd, "rb")` 成功后立即置 `fd = -1` |
| CR3-10 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:833-847,935-938` | `border: none` / `background: transparent` 简写未清除长写替代态；`background: center/cover no-repeat` 未按 `/` 拆解误放行 | `border` 简写含非法负长度整条丢弃，合法时按 `!important` 同步覆写 `_BORDER_ALT_PROPS \| {"border-color"}`；`background` 简写同步覆写 `("background", "background-color")`；`background` 校验强制使用 `_split_top_level(tok, sep="/")` 逐段判定（禁裸 `str.split("/")` 防切碎 `rgb(0 0 0 / 0)`） |
| CR3-11 | P2 | `src/application/services/accessibility_service.py:75,130,145` | `get_preferences`/`update_preferences`/`reset_preferences` 未前置校验 `isinstance(user_id, UUID)`，非 `UUID` 直击 PG 仓储致 500 `StorageError(103)` | 补导入 `EntityValidationError`，三方法入口统一前置校验 `isinstance(user_id, UUID)`，违约抛 `EntityValidationError(242, context={"entity": "AccessibilityPreference", "field": "user_id", "value": repr(user_id)})` |
| CR3-12 | P3 | `src/interfaces/adapters/accessibility_adapter.py:141,158,164,245-248`、`bs4_html_auditor.py:58` | `screen_reader=False` 下深度 63 空容器/环先撞深度截断；`_extract_field_errors` 未排除 `bytearray`；`_COMMA_ALPHA_ZERO_RE` 漏一层嵌套括号 | `_render_lines` 将空容器与 `active_ids` 检查前置至 `depth >= _MAX_RENDER_DEPTH` 之前（保留 L267/L303 单行前瞻）；`_extract_field_errors` 复用 `_LIKE_BYTES`；`_COMMA_ALPHA_ZERO_RE` 升级 `(?:[^,()]\|\([^()]*\))+`（LL(1) 零 ReDoS） |

#### Round 4 优化修复方案与评审记录（2026-12-14 — Round 3 回归核查 + 同型全扫 + 传播完备性 + 全仓 16,120 回归与 5 轮稳定性实跑，共 11 项：P0×1 / P1×4 / P2×4 / P3×2；C3 双视角复评均达【优秀】后全量落码实证）

| 编号 | 严重度 | 位置 | 问题根因与反例 | 业界最佳实践优化修复方案（v4.1 修订定稿） |
|---|---|---|---|---|
| CR4-01 | P0 | `src/infrastructure/accessibility/bs4_html_auditor.py:2016-2044` | 规则 8 步骤 3 对每个 `focus` `base` 重复拷贝并重算全部 `global_fv_events`，呈 `O(B×G)` 平方级 CPU DoS（68KB `G=B=1000` 耗 4.6–7.7s，450KB 外推 >350s） | 冻结 3 项硬不变量：① 规则块惰性预编译为结合幺半群 `_FocusState`（3 outline 槽 + `alt_state` 字典，`_compose` 禁止原地改 `alt_state`，复用至步骤 1–3）；② 对 `global_fv_events` 建 **2 次幂补齐**（`1 << (n-1).bit_length()`）迭代线段树 + **双累加器 `(res_l, res_r)` 非交换查询**；③ `base == "*"` 仅取 `focus_events_by_base["*"]` 并按 `[bisect_right(prev_ord), bisect_left(cur_ord))` 查首/中/尾三段开区间（首段覆盖前置 `:focus-visible{...!important}`），500/500 差分等价且 68KB 降至 ~58ms |
| CR4-02 | P1 | `tests/unit/infrastructure/accessibility/test_bs4_html_auditor.py:688-707,721`、`bs4_html_auditor.py` | 1200 层 `:is(...)` 单测在 CI 默认 `--cov=src` 下实测 251ms 击穿 `<100ms` 断言，2000 base 达 208ms 距 500ms 余量偏窄；`":is(a,b)"*16` 未触发 64 预算；`* :focus` 被 `a:focus` 遮蔽 | `_expand_is_where_bounded` 入口增 `":focus" not in norm` 剪枝、无 `:is(`/`:where(` 绕过 BFS、`depth >= 8` 前置、无 `,` 免切分、`is_simple_pseudo_list` 改 `b.strip()`、`_merge_compound_branch` 条件跳过 `_normalize_selector`（含 `>`/`+`/`~` 必保留）；测试 L692/L699/L706 三处墙钟阈值统一为 `< 2000.0 * factor` 并修正注释；增 `":is(.a,.b)"*16+":focus"` 显式断言 `len(r_cls.issues) == 64` 与无遮蔽 `* :focus-visible{outline:2px solid #0958D9} a:focus{outline:none}` |
| CR4-03 | P1 | `src/domain/value_objects/accessibility.py:279`、`src/application/services/accessibility_service.py:200` | 同型 `isinstance(..., (str, bytes, bytearray))` 漏 `memoryview`（Python 3.11+ 属 `Sequence`），致 `shortcuts=memoryview(b"")` 静默构造成功、`validate_contrast_batch(memoryview(b""))` 误报 `empty_pairs` | 两处排除元组补齐为 `(str, bytes, bytearray, memoryview)`（全仓核验无第 3 处遗漏）并补双单测 |
| CR4-04 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:1330-1343,1398-1405` | BFS 超深度（10 层）或超 64 预算截断后，残留于未展开 `:is(...)`/`:where(...)` 内部的 `:focus`/`:focus-visible` 被阶段二静默丢弃漏报 | 采用 **O(N) `paren_end` 迭代 4-bit 状态机**（`NONE=1, FOCUS=2, FV=4, NOT_FV=8, DEAD=0`）：单遍预建 `paren_end` 映射，显式栈求值逗号并集 `\|`、compound 合取（`FOCUS∧NOT_FV=NOT_FV`, `FV∧x=FV`, `0∧x=0`）、祖先聚焦/伪元素/`:not(:focus)` 置 `DEAD`、`:not(:focus-visible)` 置 `NOT_FV`；阶段二保留残留复合 `tail_raw[i:k]` 于 `keep_chunks` 绝不退化为 `base="*"` 污染全局豁免 |
| CR4-05 | P1 | `src/infrastructure/accessibility/bs4_html_auditor.py:1419-1425` | `:focus`（`base=""`）与 `*:focus`（`base="*"`）未归一至同一全局桶，导致 `:focus{outline:none} *:focus{outline:2px solid #0958D9}` 等 3 组等价覆写误报 ERROR | `_classify_single_focus_selector` 无祖先前缀时改为 `base = _normalize_selector(cleaned_tail) or "*"`（清理 `_GLOBAL_FOCUS_BASES` 冗余 `""`，对齐 `:not(*:focus)`/`:not(*:focus-visible)`）；补 3 组等价恢复及前置 `:focus-visible{...!important}` + 后续 `*:focus{outline:none}` 单测 |
| CR4-06 | P2 | `_bmad-output/implementation-artifacts/stories/7-5-accessibility-design-wcag.md:515` | L515 覆盖率复选框滞留 Round 1 过期数据（89%/87%），实测 18 新增源码总覆盖率已达 97% | 补齐 CR4-09 4 条 0% 分支用例后按实测刷新 L515（明晰标注「5 类核心关键路径 100% + 18 新增源码总行覆盖率 ≥97%」）并勾选 |
| CR4-07 | P2 | `_bmad-output/implementation-artifacts/deferred-work.md:854-856` | 7-5 段落标题与导语滞留 Round 1–2 进度与旧测试数 `532` | C2 先同步至 Round 3 实况；待 C4 落码与全检通过后终刷 Round 4 提交、累计 77 项与 550+ 测试实况 |
| CR4-08 | P2 | Story 7-5 L308–310/317/646/959/962/964/1583 | 8 处契约/DC 描述未同步 Round 2–3 演进（`EntityValidationError(242)`、`memoryview`/深度 64、HTML5 扫描器、DCS、禁 `.strip()`、48ms 实测） | 已随 C2 逐处对齐；注：L959（DC-3）含 Round 4 预同步描述（线段树与 `:focus`→`"*"`），C4 落码时与 CR4-01/CR4-05 最终实现逐字对账 |
| CR4-09 | P2 | `tests/unit/interfaces/adapters/test_accessibility_adapter.py:213`、`test_bs4_html_auditor.py` | 4 条 Round 3 新增分支 0% 覆盖（深度 63 列表自环注释自报但漏写代码、单边负宽丢弃、`:is(:focus-visible, :hover)`、全局 `base="*"` 合流 `global_fv_events`） | 补齐 4 条定向单测（深度 63 自环配 `screen_reader=False` 命中 L250；全局 `base="*"` 含正序与逆序双例联动 CR4-01/05） |
| CR4-10 | P3 | `tests/integration/test_integration_accessibility.py:213`、`tests/acceptance/test_acceptance_accessibility.py:216` | 两处 `_stash_isolated_singletons` docstring 滞留 `14 个 SINGLETON` | 更新为 `16 个 SINGLETON` |
| CR4-11 | P3 | `src/application/services/accessibility_service.py:155-169` | `reset_preferences` docstring 缺 `Raises:` 段 | 补齐 `EntityValidationError(242)` 与 `StorageError(103)` 说明 |

#### Round 5 独立收敛终审与特权清偿（2026-12-14 — R5-A 六节双向取证 + R5-B Fresh-Eyes 外部盲审，零 P0/P1，收尾清偿 3 项：P2×1 / P3×2 + 留痕说明 1 项；C3 双终审员均评【优秀】后落码收敛）

| 编号 | 严重度 | 位置 | 终审发现与核实事实 | 收敛处置方案 |
|---|---|---|---|---|
| CR5-01 | P2 | `src/infrastructure/accessibility/bs4_html_auditor.py:1182-1188` | R5-B 盲审发现 `@media print { button:focus-visible { outline: 2px solid #0958D9 } }` 被拆包并入屏幕焦点流，打印样式不应挽救屏幕焦点隐藏 | 仅当 `at_head == "@media"` 时经 `_is_print_only_media(prelude)` 对 `prelude.lower()` 剥 `@media` 后按顶层逗号拆分媒体查询列表，非空且每条子查询均匹配 `^(?:only\s+)?print(?:\s+and\b\|\s*$)`（防误匹配 `printand`）时归为 `"opaque"` 跳过；保留 `@media screen, print` 与 `@media not print`，补正负单测 |
| CR5-02 | P3 | Story 7-5 L1528 (`CR1-10`) | R5-A GFM 表格检查发现 L1528 行内正则含 3 处未转义 `\|` 导致渲染拆成 8 列 | 全部转义为 `\|`，全文 52 张 GFM 表格 100% 列数一致 |
| CR5-03 | P3 | Story 7-5 L526/1236/1506/1617、`deferred-work.md:856` | R5-A 发现 `Agent Model Used`/`审查日期` 滞留 Round 1、L1617 与 `deferred-work.md` 缺 Round 4 哈希 `e2be6454`、L526 未勾（注：`File List` `**待创建...` 前缀被验收 `S-22`/`S-23` 硬锁定须保持原字面） | 全部同步更新并勾选 L526，落档五轮收敛声明 |
| CR5-04 | P3 | 留痕记录（不改码） | 终审留痕项（均经主会话逐条对照源码与既定契约核实）：① `_conjunct_focus_bits(_BIT_FV, _BIT_NOT_FV)` 保守返 `_BIT_FV`（R5-A）；② `ExceptionContextMiddleware`→`7-5-DF2`、`PUT` 全行 LWW→`R2-13`、全局 `:focus-visible` 静态近似→AC-3、CLI `check-contrast` 依冻结 9 字段表未输出 `exact_ratio` 与 `--theme` 忽略大小写→L390/`R3-14`、OpenAPI 禁请求模型 `ge`/`le`→`R2-02`/`R4-11`、规则 10 `<nav>`+`<main>` 适用定义→AC-3（R5-B） | 显式留痕不破坏既定契约 |

#### 已修复 Patch

- **Round 1（32 项全量落码：P0×3 / P1×13 / P2×11 / P3×5，提交 `e22efa2b`，CI 7/7 绿）**：`CR1-01` ~ `CR1-32` 经 C3 双评审员复评双【优秀】放行后全部落码，532 项 Story 7-5 专属测试与 1,758 项含回归面测试全绿，Gitea CI 7/7 作业全部通过。
- **Round 2（22 项全量落码：P0×0 / P1×12 / P2×8 / P3×2，提交 `413b7a49`，CI 7/7 绿）**：`CR2-01` ~ `CR2-22` 经 C3 双评审员复评双【优秀】放行后全部落码，并同步修复测试期间发现的 `_svg_accessible_name`/`_img_accessible_name` 自环短路缺陷；545 项 7-5 专属测试与 1,230 项回归面全绿，Gitea CI 7/7 作业全部通过。
- **Round 3（12 项全量落码：P0×1 / P1×7 / P2×3 / P3×1，提交 `6ff34f62`，含 16 项存活突变体击杀与 12/12 真实变异实证）**：`CR3-01` ~ `CR3-12` 经 C3 双评审员复评双【优秀】放行后全部落码，550 项 7-5 专属测试全绿，12 项真实变异实证 12/12 全部击杀（CI 单元测试命中 1200 层 `--cov` 计时阈值，已于 Round 4 CR4-02 根治）。
- **Round 4（11 项全量落码：P0×1 / P1×4 / P2×4 / P3×2，提交 `e2be6454`，CI 测试/安全/检查 6/6 全绿）**：`CR4-01` ~ `CR4-11` 经 C3 双评审员复评双【优秀】放行后全部落码；带 CI 同款 `--cov=src --cov-branch` 550 项 7-5 专属测试全绿（18 新增源码总行覆盖率 96.6%/含分支 95%，15/18 文件 100%），全仓 16,120 项单测/契约并行通过、5 轮连续集成+验收稳定性全绿、统一 CLI 开销 23/23 通过、全仓 2,031 文件非增量 mypy 零报错。
- **Round 5（3 项终审收尾落码 + 1 项留痕：P2×1 / P3×2，提交 `4ba2c479`，CI 7/7 绿，五轮累计 80 项清偿）**：`CR5-01`（`@media print` 归 `"opaque"` 跳过 + 正负单测）、`CR5-02`（GFM 52/52 表格列数 100% 闭合）、`CR5-03`（元数据/哈希/L526 同步与五轮收敛声明）与 `CR5-04`（契约留痕），经 R5-A 与 R5-B 双终审员【优秀】放行落码，全门禁实跑与 Gitea CI 7/7 全绿。

#### 五轮代码审查收敛声明（2026-12-14）

1. **周期闭合与纯净提交链**：自基线 `75aa1b96` 起连续完成 Round 1（`e22efa2b`, v1.7.0）→ Round 2（`413b7a49`, v1.8.0）→ Round 3（`6ff34f62`, v1.9.0）→ Round 4（`e2be6454`, v1.10.0）→ Round 5（`4ba2c479`, v1.11.0）共 5 轮完整 C1→C2→C3（双【优秀】门禁）→C4 循环，无游离提交、无 AI 提交署名、无残留 worktree，全部 51 项交付/台账文件与 `File List` 1:1 闭合。
2. **五轮累计修复统计（共 80 项落码清偿 + 1 项留痕 + 2 项跨 Story Defer）**：
   - Round 1：32 项（P0×3 / P1×13 / P2×11 / P3×5）
   - Round 2：22 项（P0×0 / P1×12 / P2×8 / P3×2 + Defer `7-5-DF2`）
   - Round 3：12 项（P0×1 / P1×7 / P2×3 / P3×1，含 16 项存活突变体击杀与 12/12 真实变异实证）
   - Round 4：11 项（P0×1 / P1×4 / P2×4 / P3×2）
   - Round 5：3 项清偿（P2×1 / P3×2）+ 1 项留痕
   - **合计**：P0×5 + P1×36 + P2×27 + P3×12 = **80 项全部清偿落码实证**。
3. **双路独立终审取证结论**：
   - **R5-A 六节独立取证**：24 项核心修复（含全部 5 项 P0）双向实证零回潮；`_FocusStateSegTree` 非交换穷举与 200 组随机 CSS 端到端差分 200/200 零偏差；`_eval_unexpanded_selector_bits` 28/28 对抗全过；全文 52 张 GFM 表格列数 100% 一致；硬约束红线（零抑制注释、零异常红线、集成/验收零 mock/零 `clear_singleton()`、架构文档纯 CRLF）100% 达标；零 P0/P1/P2 残留。
   - **R5-B Fresh-Eyes 外部盲审**：REST 6 端点 + 13 组 Draft 2020-12 `jsonschema`、CLI 4 触点（冷启动 192.7ms 零重导入、`NO_COLOR` 真 PTY）、WCAG 数学/三套色板、PG 迁移与 ReportLab PDF 真实字节全通过；唯一新增真缺陷 `@media print` 已在 CR5-01 当场清偿。
4. **全维度质量门禁实测证据**：
   - Story 7-5 专属测试（CI 同款 `--cov=src --cov-branch`）：**550 passed**，18 新增源码总行覆盖率 **96.6%**（含分支 **95%**，15/18 文件 **100%**）；
   - 全仓单元 + 契约并行回归：**16,120 passed**（0 failed）；
   - 集成 + 验收连续 5 轮稳定性：**5/5 × 32/32 passed**；统一 CLI 启动开销门禁：**23/23 passed**；
   - 全仓 `ruff check --no-cache`、`ruff format --check`、`mypy --no-incremental .`（2,152 文件零错误零提示）、`lint-imports`（5/5 KEPT）、`openapi-spec-validator`、Bandit 与 `detect-secrets` 全部零问题；
   - Gitea CI：Round 1（`e22efa2b`）、Round 2（`413b7a49`）、Round 4（`e2be6454`）与 Round 5（`4ba2c479`）均 **7/7 全绿**（变更检测/安全扫描/代码检查/集成/单元/验收/构建镜像）。
5. **收敛判定与状态流转结论**：**满足「零 P0 / 零 P1 残留」收敛判据，Gitea CI 7/7 全绿且已获用户验收确认，Story 7.5 正式流转至 `done`（v1.11.1）。**

#### 已推迟 Defer

- `7-5-DF1`：网关独立 500 兜底分支（`api_gateway.py:397-401` 缺 `"context": {}`），严守裁定 3c 范围不动 7-3 已收敛文件，已登记于 `deferred-work.md`。
- `7-5-DF2`（关联 `7-3-DF30`）：`ExceptionContextMiddleware`（`exception_context.py:18-22`）与 `ApiGatewayMiddleware`（`api_gateway.py:369`）入口未对客户端传入的 `X-Request-ID` 执行 RFC 9110 可见 ASCII/长度清洗，可能与 `exception_handlers.py` 清洗口径出现响应头/体分裂；严守用户裁定 3c 范围不跨改全局中间件，已登记于 `deferred-work.md` 随 Story 7.6 / `7-3-DF30` 网关与中间件一致性专项统一收口。

---

### 下一步 Next Steps

- [x] Story created with `ready-for-dev` status
- [x] 完成五轮文档对抗审查修订与收敛声明落档（Round 1–5 累计清偿 101 项，v1.5.0）
- [x] 运行 `dev-story` 开始按 Task 0 → Task 8 SDD+TDD 实施（2026-12-13 全量交付，进入 `review`）
- [x] 运行 `code-review` 进行多轮代码审查收敛并推进至 `done`（2026-12-14 五轮 80 项清偿、CI 7/7 绿、经用户确认流转 `done`）

---

## 📚 模板使用说明 Template Usage Guide

### 适用场景与层类型对应关系

本 Story 跨越 **领域层 + 应用层 + 基础设施层 + 接口层（主交付面为接口层与领域规则引擎）**，按最严格分层覆盖率门禁执行：

| 层类型 | 覆盖率要求 | 本 Story 测试重点 |
|---|---|---|
| **领域层 (Domain)** | ≥90%（新增目标 ≥95%） | WCAG 2.1 相对亮度/对比度边界、三套色板文本与 1.4.11 非文本自证、双重编码目录、`AccessibilityPreference` 实体不变量 |
| **应用层 (Application)** | ≥85%（新增目标 ≥90%） | 偏好默认/更新/重置、令牌查询、HTML 长度与批上限守卫、白标五色对比度校验 |
| **接口层 (Interfaces)** | ≥85%（逐文件自检，新增目标 ≥90%） | `AccessibilityAdapter`、6 端点 REST API 认证与用户隔离、422/500 异常处理修复、CLI `NO_COLOR`/屏幕阅读器输出与轻量启动守卫 |
| **基础设施层 (Infrastructure)** | ≥75%（新增目标 ≥85%） | PG 双模式仓储与 RETURNING UPSERT、Alembic 021 独立临时库往返迁移、10 规则 EARL 三态 HTML 静态审计器、ReportLab PDF `/Lang`+`DisplayDocTitle` |

### 相关文档 Related Documents

| 文档 | 说明 |
|---|---|
| [SDD+TDD 融合开发模式指南](../../../docs/developer/sdd-tdd-fusion-guide.md) | 领域事件与实体 TDD 开发模式参考 |
| [Story AC 一致性校验流程](../../../docs/developer/story-ac-consistency-check.md) | AC 与架构文档五维一致性校验规范 |
| [架构设计文档](../../../docs/architecture/architecture.md) | 六边形架构与 `accessibility_adapter.py` 规划 |
| [接口设计规范](../../../docs/architecture/interface-design.md) | §13.4 WCAG 2.1 AA 无障碍设计要求 |
| [端口管理设计](../../../docs/architecture/sisys-port-management-design.md) | PortRegistry / Resolver / ContractGate 规范 |
| [统一异常设计](../../../docs/architecture/sisys-uni-exception-design.md) | 领域异常编码与 HTTP 映射契约 |

---

**故事版本/Story Version:** v1.11.1
**创建日期/Created:** 2026-12-12
**最后更新/Last Updated:** 2026-12-14
**更新说明/Description:**
- v1.11.1 (2026-12-14): 终审提交 `4ba2c479` Gitea CI 7/7 全绿，经用户验收确认后正式将 Story 7.5 流转至 `done`（同步 `sprint-status.yaml` 与 `deferred-work.md`）
- v1.11.0 (2026-12-14): 代码审查 Round 5 终审收敛——基于独立六节双向取证（R5-A：24 项抽验 + 200/200 随机线段树差分 + 28/28 4-bit 对抗 + 全仓红线零违约，零 P0/P1/P2）与 Fresh-Eyes 外部盲审（R5-B：6 端点 + 13 组 Draft 2020-12 jsonschema + CLI 4 触点冷启动 192.7ms + PDF 字节全通过），经 C3 双终审员【优秀】放行后清偿 3 项收尾项（`CR5-01` 纯 `@media print` 归 `"opaque"` 跳过不误救屏幕焦点环、`CR5-02` `CR1-10` GFM 管道转义致全文 52/52 表格列数一致、`CR5-03` 补填 `e2be6454`/同步元数据/勾选 L526）与 1 项契约留痕（`CR5-04`），落档「五轮代码审查收敛声明」（累计 80 项清偿：P0×5 / P1×36 / P2×27 / P3×12，零 P0/P1 残留）并同步 `deferred-work.md` 与 `sprint-status.yaml`
- v1.10.0 (2026-12-14): 代码审查 Round 4 修订——经 Round 3 回归核查、同型残留全扫、传播完备性核验及全仓 16,120 回归/5 轮稳定性实跑，识别 11 项问题（P0×1 / P1×4 / P2×4 / P3×2），经 C3 双视角复评双【优秀】后全量落码：将规则 8 步骤 3 重构为结合幺半群 `_FocusState` + 2 次幂双累加器非交换迭代线段树 `_FocusStateSegTree`（`O((E+G) + E log G)`，68KB `G=B=1000` 从 4.6–7.7s 压降至 ~58ms）；`_expand_is_where_bounded` 落位 6 项热点剪枝并适配 CI `--cov=src` 墙钟缩放阈值（修复 Round 3 CI 1200 层超时假红）、显式锁死 64 预算与无遮蔽 `* :focus-visible` 反例；引入 O(N) `paren_end` 迭代 4-bit 状态机处理超深/超预算残留 `:is()`/`:where()` 防漏报与全局污染；归一 `:focus`/`*:focus` 同桶至 `"*"` 并对齐 `:not(*:focus)`；补齐领域/应用两处 `memoryview` 排除与 4 条 0% 覆盖分支；完成 Story 8 处契约/DC 同步、L515 覆率勾选、`deferred-work.md` 与 `sprint-status.yaml` 终刷（CI 同款 `--cov-branch` 550 passed，18 新增源码行覆盖 96.6%/含分支 95%，15/18 文件 100%）
- v1.9.0 (2026-12-14): 代码审查 Round 3 修订——经 2 路极端链路叠加推演与 30 项核心突变体侦察识别 12 项（P0×1 / P1×7 / P2×3 / P3×1），经 C3 双视角评审往返至双【优秀】后全量落码：重构 `_classify_focus_selector` 为两阶段有界 BFS（总候选数 `<= 64`、`max_depth=8`、C 级括号配对、compound `(b_anc, b_tail)` 结构合并防 `.btn:focusbutton` 粘连）并按 `base` 预分桶消除规则 8 步骤 3 `O(B×E)`，彻底杜绝 134B 链式 `:is()` 指数 CPU DoS 与 1200 层嵌套 `RecursionError`；补齐 `:not(:focus-visible, .disabled)` 逗号列表、后代尾空 `base` 隔离、`border`/`background` 简写覆写长写与 `_split_top_level(..., sep="/")`、HTML5 §13.2.5.8 标签名扫描防 `<html_custom>`/`<head_widget>` 误报；`AccessibilityService` 偏好三方法前置 `isinstance(user_id, UUID)` 守卫；`_read_html_file_bounded` 改单一 `try/finally` 管理 fd 杜绝 `os.fdopen` 异常泄漏；`AccessibilityAdapter` 统一深度 63 空容器/环优先语义与 `_LIKE_BYTES`；集成与验收扩展为 16 端口定向隔离（纳入 `exception_metrics` 与 `metrics`）配 `before_keys` 双向等集断言并清理废弃开关；全量补齐 16 项真实存活突变体击杀断言，550 项 7-5 专属测试全绿且 12/12 真实变异实证全部击杀
- v1.8.0 (2026-12-14): 代码审查 Round 2 修订——经 3 路回归/对抗/传播并行调研识别 22 项（P0×0 / P1×12 / P2×8 / P3×2 + 留项 `7-5-DF2`），经 C3 双视角评审往返至双【优秀】后全量落码：升级 `bs4_html_auditor.py`（CSS EOF 自动闭合、复合主体与函数伪类/伪元素精确分类、跨 `<style>` CSS Cascade L4 合成键盘焦点声明流、双支路零 alpha 透明色正则、HTML5 §13.2.5 引号感知标签扫描器、单边边框/`_is_positive_length`/`background` 独立分支、`_extract_css_rules` 与 `_parse_declarations` 同步无引号 `url(...)`、HTML5 §4.10.4 `<label>` 绑定与隐藏标题/表过滤，并修复 `_svg`/`_img` 传 `visited_ids` 自环短路缺陷）；`exception_handlers.py` 抽共享 `_sanitize_request_id`（RFC 9110 可见 ASCII 禁 `.strip()`）并全出口附带 `X-Request-ID`；`AccessibilityAdapter` 增独立 `depth` 64 层上限、拆 OSC/DCS 两分支 ANSI 正则与空 dict/空白 `loc`/纯 ANSI 键处理；CLI `audit-html` 前置拦截空/NUL 路径、`table`/`pretty` 输出扁平摘要并补真 `os.mkfifo`/TOCTOU 测试；`AccessibilityService` 补齐容器/键/元素类型守卫；集成与验收淘汰全量 `clear_singleton()`/`clear_scoped()` 改 14 端口定向暂存/仅关新池/恢复，轻量化 Redis 池检查并同步二阶文档传播与 `sprint-status.yaml`（18 新增源码总覆盖率 95%，`bs4_html_auditor.py` 94%/行 95.5%）
- v1.7.0 (2026-12-14): 代码审查 Round 1 修订——经 4 路正交并行调研识别 32 项问题（P0×3 / P1×13 / P2×11 / P3×5），对标业界标准形成 v1.1 方案并经 C3 双视角评审往返至双【优秀】后全量落码：重构 `_extract_css_rules` 为单遍 O(N) CSS Syntax L3 三态块栈（消除 5000 层 O(N²) CPU DoS）、修复集成/验收 `resolver._singletons` 关池空转改用 `peek_singleton()`、修复 `test_exception_handlers.py` 测试类误嵌套、实体时间戳改私有 `_DefaultNow` 哨兵单次采样、PG `ON CONFLICT DO UPDATE` 加原子 `GREATEST` 消除冷启动并发崩溃并去 `expire_all` 改行级刷新、升级规则 8 三维 `outline`+`!important`+括号感知替代+等长掩码+三态 `:focus-visible`、统一 AccName 1.1 防环与 WAI-ARIA 1.2 全 82 角色集及单遍前序 DFS、升级 ECMA-48 OSC 8/C1 ANSI 正则、修复 422 `exc.json()` 与 `_extract_request_id` ASCII/CRLF 防护、`audit-html` 改 `os.open(O_NONBLOCK)+fstat+fdopen` 消 FIFO/TOCTOU 并规范映射 `PermissionDeniedError(204)`、对齐 CLI `-> int` 与 `"accessibility <subcmd>"`、同步 `dark` 主题 9 态令牌、补齐 OpenAPI `413` 与 6 路由 `operation_id` 及全维度递归契约对账、补齐真 PG `pg_temp` 缺表 `StorageError` 与 Redis 池归位断言、升级 AST 架构守护与 46 验收步骤中文 docstring（532 项 7-5 专属测试 100% 通过）
- v1.6.0 (2026-12-13): Dev Story 全量实施完成并进入 `review`——严格遵循 SDD+TDD（含变异实证）完成 Task 0–8（63 个 Subtask）：交付领域 WCAG 2.1 AA 对比度引擎与三套实测合规不可变色板、偏好实体与 2 个 R1 异步端口、Alembic 021 与 PG 双模式 RETURNING UPSERT 仓储、10 规则 EARL 三态 BeautifulSoup("lxml") 静态 HTML 审计器、ReportLab PDF `/Lang`+`DisplayDocTitle` 增强、应用层 R2 服务与组合根 3 端口注册、纯 stdlib 顶层 `AccessibilityAdapter`、422/500 异常处理器一致性修复、6 个 REST API 端点与 OpenAPI 3.1 四维对账、`NO_COLOR` + `--format accessible` + 轻量 `sisys accessibility` 3 子命令与双子进程守卫；全仓 16,086 单测/契约 + 8 项集成（5 轮）+ 24 项 BDD 验收（5 轮）100% 通过，覆盖率 92%（分层与接口逐文件全部达标），`ruff`/`mypy`/`import-linter`/Bandit 零问题
- v1.5.0: 文档审查 Round 5 终审收敛——基于独立五节取证终审（R5-A：25/25 抽验零回潮、盲扫零 P0/P1/P2）与 `dev-story` 全链路冷启动干跑（R5-B），清偿 11 项收口发现（P0×3 / P1×5 / P2×2 / P3×1）：补齐 `bs4 4.15.0` `_attr_str` 联合类型收窄、集成 `pg_session` 显式 `with_session` 包裹、仓储外层 `try` 包裹 `session_context`、`architecture.md`/`interface-design.md` CRLF 保留、`class` 级 `MonkeyPatch` 防 `ScopeMismatch`、CLI 消费对完整必填 argv、`build_key("gateway_ratelimit", ...)` 清理前缀、`Enum` 单例 `_UNSET` + `cast(Any, ...)` 单测与 `router`/`get_current_user` AST 命名约束；落档「五轮文档审查收敛声明」（累计 101 项清偿）并同步 `deferred-work.md` 与 `sprint-status.yaml`
- v1.4.0: 文档审查 Round 4 修订——基于全仓锚点/台账实地核验、Round 3 传播核查与独立交叉把关，系统清偿 14 项问题（P0×3 / P1×8 / P2×3）：将 `JWT_SECRET_KEY` 兜底上移至 `create_app()` 前置夹具覆盖 `S-14` 与 Task 0.4/6.5、拆清 PG/Redis 两条按需 `Given` 与 `S-16` 零 IO 驱逐（校正 17 条零 IO 计数）、消除 Task 4A 重构残留并统一双子进程轻量守卫、修正 Task 0.4 OpenAPI `200` 对账与 `400/401/403` jsonschema 分拆、对齐 8 快捷键三页面命名（决策舱/工作台/战略地图）与 `FR-IF-05`/`epics:2823` 锚点、严禁 PUT `model_dump(mode="json")`、前移 `TestAccessibilityCliConsumption` 至 Subtask 5.4 红阶段并闭合 Task 5 DoD/追溯矩阵、统一 `session_factory_provider` 与白标三预设 AAA 真值矩阵并同步 `deferred-work.md`
- v1.3.0: 文档审查 Round 3 修订——基于 2 路实测基准调研与 2 路 23 场景三轴推演/深水边界审查，系统修正 22 项问题（P0×11 / P1×7 / P2×3 / P3×1）：解决 BS4 `"lxml"` 自动补全 `<html>`/`<head>` 误报、Task 2.8→3.2 工厂前向引用与 Task 3B→Task 5 消费对死锁、取消全局 `Background` 防 16（R4 校正为 17）条纯内存场景连坐 skip、补齐 `S-15` `@database` 与 `JWT_SECRET_KEY` 兜底及 CLI `asyncio.run` 事件循环复位、引入惰性 `session_factory_provider` 与 CLI 双子进程轻量守卫（切离 105ms 级联导入）、冻结规则 3–10 确定性算法（花括号深度栈/单位直判/4 条件 skip-link/包裹 label 排除控件子树）、统一白标响应嵌套映射与 4 模型 `extra="forbid"`、更正 `with_updates` 锚 `utc_now_after(self.updated_at)` + `_UNSET` 哨兵并固化 7 步长状态时间线与 6 条证伪留痕（实测 50KB HTML 10 规则 P95=9.47ms）
- v1.2.0: 文档审查 Round 2 修订——基于 2 路源码/运行态实证调研与 2 路回归传播及契约精密度审查，系统修正 20 项问题（P0×7 / P1×8 / P2×5）：冻结 9 态双重编码与 8 项快捷键真源表、Pydantic 请求体四原则（`extra="forbid"` + 字段级 Strict、禁模型级 strict 与范围抢跑）、`AccessibilityAdapter` 四级错误解析链、非 UTC `datetime` 归一与 `utc_now_after`、SQLAlchemy 2.0 零 `Any` `returning(Model)` + 同步 `expire_all()` 时序、CLI 6 共享选项与 `real_runner` 文件三步 OOM 守卫、校正 DC-2 全部 20 处小数与 `interface-design.md` 章节锚点、消除 `S-07` 场景互掩（22→23 条）与 Task 5A 假变异、将 12 条接线 AST 符号传播至 Task 全文并登记网关 500 留项 `7-5-DF1`
- v1.1.0: 文档审查 Round 1 修订——基于 4 路代码/规范调研与 4 路多视角对抗审查，系统修正 34 项问题（P0×12 / P1×12 / P2×6 / P3×4）：对齐 W3C H67/ACT `23a2a8`/SC 2.4.7 `:focus:not(:focus-visible)`/axe-core `heading-order`/EARL 三态计分，收窄 `ColorVisionMode` 为 4 值消除双真源冲突，补齐 20 行核心方法契约/REST Schema/CLI 命令契约/5 张治理表与 22 条 BDD 场景规划，修复 OpenAPI 路径前缀、PUT `model_fields_set` 路由校验、Alembic `env.py` 临时库隔离、PG Core UPSERT 缓存与 `OSError`、500 `context`/`X-Request-ID` 与 `raise_app_exceptions=False` 探针、File List 五节拆分与 `deferred-work.md` 同步
- v1.0.0: 基于多视角代码调研、实测验证与 2026-12-12 用户三项立项裁定创建 Story 7.5 完整 SDD+TDD 故事文件（Status: `ready-for-dev`）
