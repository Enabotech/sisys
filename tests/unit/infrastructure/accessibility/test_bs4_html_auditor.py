"""Story 7-5 — 基础设施层 BeautifulSoup WCAG 2.1 AA HTML 静态审计器单元测试。

覆盖全部 10 条静态无障碍规则的正/负/边界用例、W3C H67/ACT/AccName 1.1 规范、
规则 8 花括号深度栈与 last-declaration-wins、规则 9 单位直判与非法色值安全跳过、
规则 10 四条件 skip-link、开标签 120 字符截断以及 EARL 三态防除零计分口径。
"""

from __future__ import annotations

import pytest

from src.domain.ports.html_accessibility_auditor import HtmlAccessibilityAuditorPort
from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import (
    HTML_AUDIT_RULE_IDS,
    MAX_AUDIT_ELEMENT_SNIPPET_CHARS,
    AuditSeverity,
    WcagLevel,
)
from src.infrastructure.accessibility.bs4_html_auditor import BeautifulSoupHtmlAccessibilityAuditor


@pytest.fixture
def auditor() -> BeautifulSoupHtmlAccessibilityAuditor:
    """构造注入真实领域 WcagComplianceService 的 HTML 静态审计器。"""
    return BeautifulSoupHtmlAccessibilityAuditor(wcag_service=WcagComplianceService())


class TestBeautifulSoupHtmlAuditorCore:
    """审计器基础协议、EARL 三态计分、防伪标签误报与摘要截断测试。"""

    async def test_implements_r1_port_and_full_compliant_document_passes_all_10_rules(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """完整合规文档触发全部 10 条规则并 100% 通过。"""
        assert isinstance(auditor, HtmlAccessibilityAuditorPort)
        html = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <title>战略规划驾驶舱</title>
  <style>
    button:focus:not(:focus-visible) { outline: none; }
    button:focus-visible { outline: 2px solid #0958D9; }
  </style>
</head>
<body>
  <a href="#main-content">跳至主内容</a>
  <nav aria-label="主导航"><a href="/home">首页</a></nav>
  <main id="main-content">
    <h1>战略概览</h1>
    <h2>核心指标</h2>
    <img src="deco.png" alt="">
    <img src="chart.png" alt="季度增长趋势图">
    <form>
      <label for="org">组织名称</label>
      <input id="org" type="text">
      <input type="image" src="go.png" alt="提交查询">
      <button type="submit">保存</button>
    </form>
    <table>
      <thead><tr><th>指标</th><th>数值</th></tr></thead>
      <tbody><tr><td>营收</td><td>100M</td></tr></tbody>
    </table>
    <p style="color: #262626; background-color: #FFFFFF;">高对比正文</p>
  </main>
</body>
</html>"""
        report = await auditor.audit(html, level=WcagLevel.AA)
        assert report.passed is True
        assert report.total_checks == 10
        assert report.passed_checks == 10
        assert report.pass_rate == 100.0
        assert report.checked_rules == HTML_AUDIT_RULE_IDS
        assert report.inapplicable_rules == ()
        assert report.issues == ()

    async def test_fragment_does_not_trigger_lxml_synthetic_html_or_head_and_zero_checks_no_div_zero(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """HTML 片段（含多行注释隐藏的假 <html>/<head>）不误触发规则 1/2，纯文本不除零。"""
        fragment = "<!-- \n <html lang=''>\n <head></head> \n--> <p>纯文本片段</p>"
        report = await auditor.audit(fragment)
        assert report.passed is True
        assert report.total_checks == 0
        assert report.passed_checks == 0
        assert report.pass_rate == 100.0
        assert report.checked_rules == ()
        assert set(report.inapplicable_rules) == set(HTML_AUDIT_RULE_IDS)

    async def test_element_snippet_uses_open_tag_and_truncates_to_120_chars(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """element 仅基于开标签构造并截断至 MAX_AUDIT_ELEMENT_SNIPPET_CHARS=120。"""
        long_attr = "x" * 300
        html = f'<button data-very-long="{long_attr}" class="btn-primary"></button>'
        report = await auditor.audit(html)
        assert report.passed is False
        assert len(report.issues) == 1
        assert len(report.issues[0].element) <= MAX_AUDIT_ELEMENT_SNIPPET_CHARS
        assert report.issues[0].element.startswith("<button")


class TestRules1To7:
    """规则 1~7 正负与标准边界测试。"""

    async def test_rule1_html_lang_bcp47_and_newline_rejection(self, auditor: BeautifulSoupHtmlAccessibilityAuditor) -> None:
        """规则 1：校验合法 BCP 47，拒绝缺失、空串、非法码与尾随换行。"""
        assert (await auditor.audit('<html lang="zh-Hans-CN"></html>')).passed is True
        for bad in (
            "<html></html>",
            '<html lang=""></html>',
            '<html lang="123"></html>',
            '<html lang="zh-CN\n"></html>',
        ):
            r = await auditor.audit(bad)
            assert r.passed is False
            assert {i.rule_id for i in r.issues} == {"wcag-3.1.1-html-lang"}

    async def test_rule2_page_title(self, auditor: BeautifulSoupHtmlAccessibilityAuditor) -> None:
        """规则 2：显式 <head> 内必须有非空去空白 <title>。"""
        assert (await auditor.audit("<head><title>SISYS</title></head>")).passed is True
        for bad in ("<head></head>", "<head><title>   </title></head>"):
            r = await auditor.audit(bad)
            assert r.passed is False
            assert {i.rule_id for i in r.issues} == {"wcag-2.4.2-page-title"}

    async def test_rule3_img_alt_h67_five_step_semantics(self, auditor: BeautifulSoupHtmlAccessibilityAuditor) -> None:
        """规则 3：严格遵循 W3C H67 与 ACT 23a2a8 五步判定。"""
        # 合法：纯 alt="" 装饰图、role="presentation"/none、aria-hidden="true"、非空 alt、aria-label/labelledby 回退
        good_html = """
        <span id="cap">柱状图</span>
        <img src="1.png" alt="">
        <img src="2.png" role="presentation">
        <img src="3.png" role="NONE">
        <img src="4.png" aria-hidden="true">
        <img src="5.png" alt="有效描述">
        <img src="6.png" aria-label="标签描述">
        <img src="7.png" aria-labelledby="cap">
        """
        r_good = await auditor.audit(good_html)
        assert r_good.passed is True
        assert "wcag-1.1.1-img-alt" in r_good.checked_rules

        # 违规：alt="" + 非空 title (F38)、纯空白 alt="   "、缺 alt 且无 ARIA 名称
        bad_html = """
        <img src="f38.png" alt="" title="冲突提示">
        <img src="ws.png" alt="   ">
        <img src="missing.png">
        """
        r_bad = await auditor.audit(bad_html)
        assert r_bad.passed is False
        assert len([i for i in r_bad.issues if i.rule_id == "wcag-1.1.1-img-alt"]) == 3

    async def test_rule4_form_label_wrapping_excludes_control_subtree_and_multi_labelledby(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """规则 4：包裹型 <label> 排除控件自身子树（防 select/option 误通过）、支持多 ID labelledby 与 input[type=image]。"""
        good_html = """
        <span id="p1">财务</span><span id="p2">预算</span>
        <input type="hidden" name="csrf">
        <input type="submit" value="提交">
        <input type="image" src="go.png" alt="执行">
        <label for="f1">名称</label><input id="f1">
        <label>部门 <select><option>研发</option></select></label>
        <textarea aria-labelledby="p1 p2"></textarea>
        <input type="text" title="备选标题">
        """
        assert (await auditor.audit(good_html)).passed is True

        # 包裹型 <label><select><option>文本</option></select></label> 无外部标签文本必须判错
        bad_html = """
        <label><select><option>选项一</option></select></label>
        <input type="image" src="noalt.png">
        <input type="text">
        """
        r_bad = await auditor.audit(bad_html)
        assert r_bad.passed is False
        assert len([i for i in r_bad.issues if i.rule_id == "wcag-1.3.1-form-label"]) == 3

    async def test_rule5_interactive_name_accname_dedup_and_aria_hidden(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """规则 5：去重 <button role='button'>、排除 aria-hidden 子树、<button value> 判错、识别子 img[alt] 与 svg title。"""
        good_html = """
        <button><img src="i.png" alt="搜索"></button>
        <a href="/svg"><svg><title>设置图标</title></svg></a>
        <div role="button" aria-label="展开面板"></div>
        """
        assert (await auditor.audit(good_html)).passed is True

        bad_html = """
        <button role="button" value="提交"></button>
        <a href="/home"><span aria-hidden="true">🏠</span></a>
        """
        r_bad = await auditor.audit(bad_html)
        assert r_bad.passed is False
        rule5_issues = [i for i in r_bad.issues if i.rule_id == "wcag-4.1.2-interactive-name"]
        assert len(rule5_issues) == 2

    async def test_rule6_heading_order_warning_does_not_block_and_empty_is_error(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """规则 6：h2 起头不跳级、跳级仅 WARNING 不阻断 passed=True、空标题为 ERROR 阻断。"""
        # h2 起头再降级再同级均合法
        assert (await auditor.audit("<h2>起始二级</h2><h3>三级</h3><h2>回到二级</h2>")).passed is True

        # h1 -> h3 跳级：WARNING 不阻断 passed=True
        r_warn = await auditor.audit("<h1>主标题</h1><h3>跳级标题</h3>")
        assert r_warn.passed is True
        assert r_warn.pass_rate == 100.0
        assert len(r_warn.issues) == 1
        assert r_warn.issues[0].rule_id == "wcag-1.3.1-heading-order"
        assert r_warn.issues[0].severity is AuditSeverity.WARNING

        # 空标题：ERROR 阻断
        r_err = await auditor.audit("<h1><span aria-hidden='true'>★</span></h1>")
        assert r_err.passed is False
        assert r_err.issues[0].severity is AuditSeverity.ERROR

    async def test_rule7_table_headers_nested_table_and_presentation_exemption(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """规则 7：仅 <caption> 无 <th> 判错、嵌套子表 <th> 不替外层表过关、role=presentation/none 豁免。"""
        exempt = '<table role="presentation"><tr><td>布局</td></tr></table>'
        r_exempt = await auditor.audit(exempt)
        assert "wcag-1.3.1-table-headers" in r_exempt.inapplicable_rules

        # 外层表无直属 <th>，仅嵌套内表有 <th> 必须对外层表报 ERROR
        nested_bad = """
        <table>
          <caption>只有标题</caption>
          <tr><td>
            <table><tr><th>内表头</th></tr><tr><td>值</td></tr></table>
          </td></tr>
        </table>
        """
        r_nested = await auditor.audit(nested_bad)
        assert r_nested.passed is False
        assert len([i for i in r_nested.issues if i.rule_id == "wcag-1.3.1-table-headers"]) == 1


class TestRules8To10:
    """规则 8（CSS 焦点环）、规则 9（内联对比度）与规则 10（skip-link）测试。"""

    async def test_rule8_focus_outline_brace_stack_at_rules_comments_and_blacklist(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """规则 8：剥注释、解包 @media/@supports/@layer、last-declaration-wins、假替代样式黑名单与 focus-visible 豁免。"""
        # 1. @media 嵌套中抑制 :focus 且带假替代样式 transparent / 单独 outline-color → ERROR
        bad_nested = """
        <style>
          /* 注释内的 :focus { outline: none; } 不生效 */
          @media screen {
            a:focus, button:focus {
              outline: 2px solid #0958D9;
              outline: none !important;
              outline-color: #0958D9;
              box-shadow: transparent;
            }
          }
        </style>
        """
        r_bad = await auditor.audit(bad_nested)
        assert r_bad.passed is False
        assert {i.rule_id for i in r_bad.issues} == {"wcag-2.4.7-focus-outline"}

        # 2. 有效替代 box-shadow 或全局 :focus-visible 恢复 → PASS
        good_alt = """
        <style>
          @supports (selector(:focus-visible)) {
            a:focus { outline-style: none; box-shadow: 0 0 0 2px #0958D9; }
            button:focus { outline-width: 0px; }
            :focus-visible { outline: 2px solid #0958D9; }
          }
        </style>
        """
        assert (await auditor.audit(good_alt)).passed is True

        # 3. 注释中伪违规不误报；单独 :focus:not(:focus-visible) 依赖浏览器默认焦点可见环应豁免
        only_comment = "<style>/* button:focus { outline: none; } */</style>"
        assert (await auditor.audit(only_comment)).passed is True
        modern_only = "<style>button:focus:not(:focus-visible) { outline: none; }</style>"
        assert (await auditor.audit(modern_only)).passed is True

        # 4. 显式禁用 :focus-visible 本身必须报 ERROR
        bad_fv = """
        <style>
          button:focus:not(:focus-visible) { outline: none; }
          button:focus-visible { outline: 0; }
        </style>
        """
        assert (await auditor.audit(bad_fv)).passed is False

    async def test_rule9_inline_contrast_shorthand_skip_large_text_units_and_aaa(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """规则 9：#RGB 展开、非法色/background 简写跳过不抛异常、18.66px 加粗大字号直判与 AA/AAA 标准号区分。"""
        # 非法色、4/8 位 hex、background 简写、rgb()、var() 一律跳过不触发适用
        skip_html = """
        <p style="color: #ZZZZZZ; background-color: #FFFFFF;">非法hex</p>
        <p style="color: #1234; background-color: #FFFFFF;">4位hex</p>
        <p style="color: #777; background: #FFF;">background简写</p>
        <p style="color: rgb(0,0,0); background-color: var(--bg);">函数色</p>
        """
        r_skip = await auditor.audit(skip_html)
        assert "wcag-1.4.3-inline-contrast" in r_skip.inapplicable_rules
        assert r_skip.passed is True

        # 18.66px bold 判为 LARGE_TEXT（3.0:1 即可过 AA）：#1890FF on #FFF = 3.24:1 → AA 通过，AAA(4.5) 失败且 criterion=1.4.6
        bold_large = (
            '<p style="color: #1890FF !important; background-color: #FFF; font-size: 18.66px; font-weight: 700;">大加粗</p>'
        )
        r_aa = await auditor.audit(bold_large, level=WcagLevel.AA)
        assert r_aa.passed is True
        assert "wcag-1.4.3-inline-contrast" in r_aa.checked_rules

        r_aaa = await auditor.audit(bold_large, level=WcagLevel.AAA)
        assert r_aaa.passed is False
        assert r_aaa.issues[0].wcag_criterion == "1.4.6"

        # 常规正文 #1890FF on #FFF → AA 失败且 criterion=1.4.3
        r_norm = await auditor.audit('<p style="color: #1890FF; background-color: #FFFFFF;">正文</p>', level=WcagLevel.AA)
        assert r_norm.passed is False
        assert r_norm.issues[0].wcag_criterion == "1.4.3"

    async def test_rule10_skip_link_four_conditions(self, auditor: BeautifulSoupHtmlAccessibilityAuditor) -> None:
        """规则 10：同时含 <nav> 与 <main> 才适用，须满足位置、非空 target、目标位于 <main> 且非空名称四条件。"""
        # 仅 <main> 无 <nav> → 不适用
        r_na = await auditor.audit("<main id='m'><p>内容</p></main>")
        assert "wcag-2.4.1-skip-link" in r_na.inapplicable_rules

        # 锚点指向不存在目标或位于 <main> 之外 → ERROR
        bad_target = """
        <a href="#nowhere">跳至正文</a>
        <nav><a href="/a">A</a></nav>
        <main id="m"><p>内容</p></main>
        """
        r_bad = await auditor.audit(bad_target)
        assert r_bad.passed is False
        assert "wcag-2.4.1-skip-link" in {i.rule_id for i in r_bad.issues}

        # 位于前 3 个链接且指向 <main> 内子元素 → PASS
        good_inner = """
        <nav><a href="/logo">徽标</a><a href="#inner-start">跳至主区</a></nav>
        <main><div id="inner-start">开始</div></main>
        """
        r_good = await auditor.audit(good_inner)
        assert r_good.passed is True
        assert "wcag-2.4.1-skip-link" in r_good.checked_rules


class TestHtmlAuditorRound1Hardening:
    """Round 1 代码审查加固：O(N) CSS 块栈、三维 outline/!important、AccName 1.1 防环与 WAI-ARIA 1.2。"""

    async def test_css_nested_at_rules_linear_time_no_space_and_source_order(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """5000 层嵌套 @media 严格 O(N)（<300ms）、无空格 @media(...)、引号内 /* 与源序保真。"""
        import time

        nested_css = "@media a{" * 5000 + "button:focus{outline:none}" + "}" * 5000
        t0 = time.perf_counter()
        r_nested = await auditor.audit(f"<style>{nested_css}</style>")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert r_nested.passed is False
        assert elapsed_ms < 500.0, f"嵌套 CSS 解析耗时异常: {elapsed_ms:.1f}ms"

        # 无空格 @media(min-width:768px) 与 @supports(display:grid) 不得丢弃
        r_compact = await auditor.audit("<style>@media(min-width:768px){button:focus{outline:none}}</style>")
        assert r_compact.passed is False

        # CSS 字符串内含 /* 不得吞噬后续规则
        r_quote = await auditor.audit('<style>.x{content:"/*";} a:focus{outline:none} .y{content:"*/";}</style>')
        assert r_quote.passed is False

        # 未闭合 { 在大样式表不退化 O(N²)
        unclosed = ".a{color:red;" + ("{" * 5000)
        t1 = time.perf_counter()
        await auditor.audit(f"<style>{unclosed}</style>")
        assert (time.perf_counter() - t1) * 1000.0 < 500.0

    async def test_rule8_outline_3d_important_fake_alt_inline_and_focus_visible_states(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """三维 outline 追踪、!important 优先级、括号感知假替代、内联禁静态替代与三态 focus-visible。"""
        # 1. outline:none + outline-width:2px / outline-width:0 + outline-style:solid / 缺样式 outline:2px / !important 压制
        for bad_css in (
            "a:focus{outline:none;outline-width:2px}",
            "a:focus{outline-style:none;outline-width:2px}",
            "a:focus{outline-width:0;outline-style:solid}",
            "a:focus{outline:2px}",
            "a:focus{outline:none !important;outline:2px solid #0958D9}",
            "a:focus{outline:none;border:0px solid #000}",
            "a:focus{outline:none;border:2px solid transparent}",
            "a:focus{outline:none;box-shadow:inset 0 0 0 0 #000}",
            "button:focus{outline:none} button:focus-visible{}",
            "button:focus{outline:none} *:focus-visible{margin:0}",
            "button:focus{outline:none} button:focus-visible{outline:2px solid #0958D9} button:focus-visible{outline:none}",
            ".card:focus-within a:focus{outline:none}",
            'a:focus{outline:none;content:";box-shadow:0 0 0 2px blue"}',
        ):
            res = await auditor.audit(f"<style>{bad_css}</style>")
            assert res.passed is False, f"应判 ERROR 但被放行: {bad_css}"

        # 2. 合法替代样式（含 rgba 括号与 currentColor）、等价 :not(:focus-visible):focus 与属性串/转义类名不误报
        for good_css in (
            "a:focus{outline:none;box-shadow:0 0 0 2px rgba(9, 88, 217, 0.5)}",
            "a:focus{outline:none;border:2px solid currentColor}",
            "button:not(:focus-visible):focus{outline:none}",
            '[data-state=":focus"]{outline:none}',
            r".sm\:focus{outline:none}",
        ):
            res = await auditor.audit(f"<style>{good_css}</style>")
            assert res.passed is True, f"合法样式误报: {good_css}"

        # 3. 内联 style 静态 border/background 不得充当焦点态替代，且剥内联 CSS 注释
        assert (await auditor.audit('<button style="outline:none;border:1px solid #ccc">btn</button>')).passed is False
        assert (await auditor.audit('<button style="/* reset */ outline:none;">btn</button>')).passed is False

    async def test_accname_aria_hidden_effective_role_inline_contrast_and_skip_link_hardening(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """AccName 1.1 目标与防环、祖先 aria-hidden、WAI-ARIA 1.2 有序角色、显式 font-size、RFC 5646 与脚本剥离。"""
        # 1. AccName 1.1：aria-labelledby 目标自身 img[alt]/aria-label/隐藏父容器内可见子文本
        acc_ok = """
        <img id="logo" alt="Acme">
        <a href="/" aria-labelledby="logo"></a>
        <span id="lbl" aria-label="Save"></span>
        <button aria-labelledby="lbl"></button>
        <div id="hid" aria-hidden="true"><span>Search</span></div>
        <button aria-labelledby="hid"></button>
        <button><svg aria-label="Close"></svg></button>
        <h1 aria-label="Home"></h1>
        """
        assert (await auditor.audit(acc_ok)).passed is True

        # 2. aria-labelledby 互引/自引安全截断不抛 RecursionError
        cycle_html = (
            '<button id="b"><svg aria-labelledby="b"></svg></button>'
            '<a id="x" href="/" aria-labelledby="y"></a>'
            '<a id="y" href="/" aria-labelledby="x"></a>'
        )
        r_cyc = await auditor.audit(cycle_html)
        assert r_cyc.passed is False

        # 3. 祖先 aria-hidden：规则 3 豁免、规则 4 隐藏 label 无效、规则 10 隐藏 skip-link 无效
        assert (await auditor.audit('<div aria-hidden="true"><img src="a.png"></div>')).passed is True
        assert (await auditor.audit('<label aria-hidden="true">姓名<input type="text"></label>')).passed is False
        assert (await auditor.audit('<label for="s1"><select id="s1"><option>选项</option></select></label>')).passed is False
        assert (
            await auditor.audit('<a href="#m" aria-hidden="true">跳至主内容</a><nav></nav><main id="m">内容</main>')
        ).passed is False

        # 4. WAI-ARIA 1.2 有序首有效角色（img none / table presentation / cell columnheader / menuitem none）
        assert (await auditor.audit('<img src="a.png" role="img none">')).passed is False
        assert (await auditor.audit('<table role="table presentation"><tr><td>x</td></tr></table>')).passed is False
        assert (await auditor.audit('<table><tr><td role="cell columnheader">x</td></tr></table>')).passed is False
        assert (await auditor.audit('<img src="a.png" role="menuitem none">')).passed is False

        # 5. 规则 9 显式 font-size 优先于 h1 默认大字号、内联注释与 !important
        assert (
            await auditor.audit('<h1 style="color:#1890FF;background-color:#FFFFFF;font-size:12px;">小号主标题</h1>')
        ).passed is False
        assert (await auditor.audit('<p style="/* c */ color:#EEEEEE;background-color:#FFFFFF;">低对比</p>')).passed is False
        assert (
            await auditor.audit('<p style="color:#EEEEEE !important;color:#000000;background-color:#FFFFFF;">重要低对比</p>')
        ).passed is False

        # 6. 规则 10 拒绝 # 后带空白的非法片段标识
        assert (await auditor.audit('<a href="# main">Skip</a><nav></nav><main id="main">hi</main>')).passed is False

        # 7. 规则 1/2 剥 <script> 内容不误报片段 & RFC 5646 扩展/私有语言标签
        r_script = await auditor.audit('<script>var s="<html><head></head></html>";</script><p>ok</p>')
        assert "wcag-3.1.1-html-lang" in r_script.inapplicable_rules
        assert "wcag-2.4.2-page-title" in r_script.inapplicable_rules
        assert (await auditor.audit('<html lang="en-x-custom"></html>')).passed is True
        assert (await auditor.audit('<html lang="zh-Hans-CN-u-ca-chinese"></html>')).passed is True
        assert (await auditor.audit('<html lang="en-x"></html>')).passed is False


class TestHtmlAuditorRound2Hardening:
    """Round 2 代码审查加固：EOF 闭合、复合主体与合成声明流、双支路透明色、HTML5 扫描器与覆盖率补齐。"""

    async def test_css_eof_unclosed_blocks_url_lexing_and_opaque_frames(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """CSS Syntax L3 EOF 自动闭合开放 decls 块、无引号 url() 保护与 @keyframes opaque 跳过。"""
        # EOF 未闭合块（含嵌套 @media 内未闭合块）
        assert (await auditor.audit("<style>button:focus{outline:none</style>")).passed is False
        assert (await auditor.audit("<style>@media screen{button:focus{outline:none</style>")).passed is False

        # 无引号 url(...) 内含 } 或 /* 不得提前闭合或吞注释，带引号 url("a)b") 不误伤
        assert (
            await auditor.audit("<style>a:focus{list-style-image:url(https://ex.com/a}b);outline:none;}</style>")
        ).passed is False
        assert (
            await auditor.audit("<style>a:focus{background-image:url(https://ex.com/a/*b);outline:none;}</style>")
        ).passed is False
        assert (
            await auditor.audit('<style>a:focus{background-image:url("https://ex.com/a)b");outline:none;}</style>')
        ).passed is False
        assert (
            await auditor.audit("<style>@font-face{src:url(https://ex.com/a}b)} button:focus{outline:none;}</style>")
        ).passed is False

        # @keyframes opaque 跳过 + @scope 分组解包 + 声明内嵌套 {} 不退化
        assert (
            await auditor.audit(
                "<style>@keyframes spin{from{outline:none}to{outline:none}} @scope (.card){a:focus{outline:none}}</style>"
            )
        ).passed is False

    async def test_css_cascade_l4_synthetic_flow_compound_selectors_and_color4(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """合成键盘焦点流消除 4 类级联错判；复合主体/伪元素不误杀；双支路透明色不误杀 rgb(255,0,0)。"""
        # 1. 合法写法绝不误报
        for good_html in (
            "<style>button:not(:focus-visible){outline:none}</style>",
            "<style>button:not(:focus){outline:none}</style>",
            "<style>button:focus::after{outline:none}</style>",
            "<style>button:focus:after{outline:none}</style>",
            "<style>button:focus .icon{outline:none}</style>",
            "<style>div:has(:focus){outline:none}</style>",
            "<style>a:focus :not(:focus-visible){outline:none}</style>",
            "<style>button:focus{outline:none} button:focus{outline:2px solid #0958D9}</style>",
            "<style>button:focus-visible{outline:none} button:focus-visible{outline:2px solid #0958D9}</style>",
            "<style>button:focus{outline:none}</style><style>button:focus-visible{outline:2px solid #0958D9}</style>",
            "<style>button:focus{outline:none} button:focus-visible{outline:2px solid #0958D9} button:focus{color:red}</style>",
            "<style>button:is(:focus, :hover){outline:none} button:focus-visible{outline:2px solid #0958D9}</style>",
            "<style>.card>button:focus{outline:none} .card > button:focus-visible{outline:2px solid #0958D9}</style>",
            "<style>a:focus{outline:none;border-bottom:2px solid #0958D9}</style>",
            "<style>a:focus{outline:none;background:#0958D9 none}</style>",
            "<style>a:focus{outline:none;box-shadow:-2px 0 0 0 #0958D9}</style>",
            "<style>a:focus{outline:2px solid rgb(255, 0, 0)}</style>",
            "<style>a:focus{outline:2px solid hsl(120, 100%, 0%)}</style>",
            "<style>a:focus{outline:var(--focus-ring)}</style>",
            "<style>a:focus{outline:none;border-color:#0958D9}</style>",
            "<style>a:focus{outline:none;background-color:#E6F4FF}</style>",
        ):
            res = await auditor.audit(good_html)
            assert res.passed is True, f"合法样式误报: {good_html}"

        # 2. 确定性违规绝不漏报
        for bad_html in (
            "<style>button:focus-visible{outline:2px solid #0958D9} button:focus{outline:none}</style>",
            (
                "<style>button:focus-visible{outline:2px solid #0958D9} "
                "button:focus{outline:none} button:focus-visible{color:red}</style>"
            ),
            "<style>button:focus{outline:none !important} button:focus-visible{outline:2px solid #0958D9}</style>",
            "<style>button:focus{outline-width:0} button:focus-visible{outline-style:solid}</style>",
            "<style>button:focus{outline:none} button:focus-visible{outline-width:2px}</style>",
            "<style>a:focus{outline:2px solid rgb(0 0 0 / 0)}</style>",
            "<style>a:focus{outline:2px solid hsl(0 0% 0% / 0%)}</style>",
            "<style>a:focus{outline:2px solid rgba(0, 0, 0, .0)}</style>",
            "<style>a:focus{outline:2px solid rgb(calc(255 - 10) 0 0 / 0)}</style>",
            "<style>a:focus{outline:2px solid #0000}</style>",
            "<style>a:focus{outline-color:transparent}</style>",
            "<style>a:focus{outline:initial}</style>",
            "<style>a:focus{outline:revert-layer}</style>",
            "<style>a:focus{outline-width:0;outline-width:-2px}</style>",
            "<style>a:focus{outline:none;border-bottom:0 solid #0958D9}</style>",
            "<style>a:focus{outline:none;background:none no-repeat center}</style>",
            "<style>a:focus{outline:none;background:transparent none}</style>",
            "<style>:is(button:focus-visible){outline:2px solid #0958D9} a:focus{outline:none}</style>",
        ):
            res = await auditor.audit(bad_html)
            assert res.passed is False, f"违规样式漏报: {bad_html}"

    async def test_html5_scanner_label_association_hidden_headings_and_snippet_list_attrs(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """HTML5 §13.2.5 标签扫描、HTML5 §4.10.4 label 绑定、隐藏标题/表过滤、img ARIA 与多值属性摘要。"""
        # 1. HTML5 扫描器：属性值内 <html>/<head>、data-x="<"、反斜杠引号与 raw text script 均准确判定
        for frag in (
            '<div title="<html>">ok</div>',
            '<div title="<head>">ok</div>',
            '<script data-x="<">var x="<html>";</script><p>ok</p>',
            '<div data-path="C:\\"><p>ok</p></div>',
            "<!--><p>ok</p>",
            "<!---><p>ok</p>",
            '<div title="<html>unclosed',
        ):
            r = await auditor.audit(frag)
            assert "wcag-3.1.1-html-lang" in r.inapplicable_rules, f"误触发 html-lang: {frag}"
            assert "wcag-2.4.2-page-title" in r.inapplicable_rules, f"误触发 page-title: {frag}"

        # 反斜杠后引号即闭合属性、script 内引号不阻止 </script>、data-x=a'b 不误吞 <html>
        for doc_missing_lang in (
            '<div data-path="C:\\"><html></html></div>',
            '<script>var x="</script>";</script><html></html>',
            "<div data-x=a'b><html></html></div>",
        ):
            r = await auditor.audit(doc_missing_lang)
            assert "wcag-3.1.1-html-lang" in r.checked_rules
            assert r.passed is False

        # 2. 隐藏标题/展示角色标题与隐藏表格均不误报，隐藏 <th> 不替数据表过关
        assert (await auditor.audit('<h1 aria-hidden="true"></h1><h1 role="presentation"></h1>')).passed is True
        assert (await auditor.audit('<table aria-hidden="true"><tr><td>A</td></tr></table>')).passed is True
        assert (await auditor.audit('<table><tr><th aria-hidden="true">隐</th><td>A</td></tr></table>')).passed is False

        # 3. _accessible_text 的 img 支持 aria-label 与 aria-labelledby
        assert (await auditor.audit('<button><img src="x.png" aria-label="Search"></button>')).passed is True

        # 4. HTML5 §4.10.4 label 绑定：重复 ID 第二控件、带 for="" 的包裹 label、双控件第二控件均须判未标记
        assert (await auditor.audit('<label for="x">N</label><input id="x"><input id="x">')).passed is False
        assert (await auditor.audit('<label for="other">O<input></label>')).passed is False
        assert (await auditor.audit('<label for="">O<input></label>')).passed is False
        assert (await auditor.audit("<label>F<input><input></label>")).passed is False
        assert (await auditor.audit('<label for="f1" aria-hidden="true">隐藏</label><input id="f1">')).passed is False

        # 5. _element_snippet 多值 list 属性（class 含大量类名）截断 ≤ 120 字符
        many_classes = " ".join(f"cls-{i:03d}" for i in range(40))
        r_cls = await auditor.audit(f'<button class="{many_classes}"></button>')
        assert r_cls.passed is False
        assert len(r_cls.issues[0].element) <= MAX_AUDIT_ELEMENT_SNIPPET_CHARS
        assert r_cls.issues[0].element.endswith("...")

    async def test_remaining_lexical_and_aria_edge_branches(self, auditor: BeautifulSoupHtmlAccessibilityAuditor) -> None:
        """补齐词法扫描、CSS 转义/url/var() 与 ARIA 嵌套回退的剩余边界分支（覆盖率 ≥95%）。"""
        # HTML5 扫描器：裸 '<'、末尾孤立 '<'、未闭合 <script>、自闭合 <script/>、空格围绕 '=' 的属性引号、未闭合注释
        for frag in (
            "1 < 2 <p>ok</p><",
            "<script>unclosed script <html>",
            "<script /> <p>ok</p>",
            '<div title = "<html>">ok</div>',
            "<!-- unclosed comment <html>",
        ):
            r = await auditor.audit(frag)
            assert "wcag-3.1.1-html-lang" in r.inapplicable_rules

        # AccName 1.1：aria-labelledby 指向 <svg><title>、img 经 aria-labelledby 取名、包裹 <label> 跳过 hidden input
        rich_aria = """
        <svg id="ic"><title>导出</title></svg>
        <button aria-labelledby="ic"></button>
        <span id="pic-lbl">架构图</span>
        <button><img src="arch.png" aria-labelledby="pic-lbl"></button>
        <button><svg aria-labelledby="pic-lbl"></svg></button>
        <label>用户名 <input type="hidden" name="h"><input type="text"></label>
        <p><!-- comment --><script>1</script></p>
        """
        assert (await auditor.audit(rich_aria)).passed is True

        # CSS 词法与选择器边界：无引号 url() 含转义 \) 与未闭合 url(、引号内转义 \"、属性选择器含引号、
        # 替代样式 var(--ring)、box-shadow 含空层与多层、:is(:hover) 非焦点、孤立 '}' 与空块 '{}'、带注释 prelude
        css_edges = r"""
        <style>
          /* leading */ @media (min-width: 1px) {
            button[data-x="a\"b"]:focus {
              content: "a\"b";
              background-image: url(https://ex.com/a\)b);
              outline: none;
              border: var(--focus-border);
            }
            a:focus:is(:hover) { outline: none; box-shadow: , 0 0 0 2px #0958D9; }
            .plain:is(:hover, :active) { outline: none; }
            .weird\:cls { color: red; }
          }
          }
          { outline: none; }
          @import "a.css";
          @font-face { src: url(https://ex.com/font\)a.woff2); }
          div:focus { background: url(https://ex.com/unclosed
        </style>
        """
        r_css = await auditor.audit(css_edges)
        assert r_css.passed is True

        # 规则 8 非法负 outline 简写忽略 + 孤立 outline-style 恢复 + focus-visible 仅由全局恢复
        assert (await auditor.audit("<style>a:focus{outline:none;outline:-2px solid #0958D9}</style>")).passed is False
        assert (await auditor.audit("<style>a:focus{outline:none;text-decoration:underline}</style>")).passed is True
        assert (
            await auditor.audit("<style>a:focus{outline:none} :focus-visible{outline:2px solid #0958D9}</style>")
        ).passed is True


class TestHtmlAuditorRound3AntiDosAndMutationKillers:
    """Round 3 加固：防指数爆炸/栈溢出、compound 合并、自定义标签、简写覆盖与 4 项核心突变体击杀。"""

    async def test_selector_expansion_anti_dos_recursion_guard_and_linear_bucketing(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """指数炸弹、64 预算真命中、1200 层嵌套、2000 不同 base 与 68KB G=B=1000 线段树合流均受控（适配 --cov 探针）。"""
        import os
        import time

        factor = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))
        budget_ms = 2000.0 * factor

        # 1a. 互斥标签链式 :is(a,b)*16+:focus
        chain_sel = ":is(a,b)" * 16 + ":focus"
        t0 = time.perf_counter()
        r_chain = await auditor.audit(f"<style>{chain_sel}{{outline:none}}</style>")
        assert (time.perf_counter() - t0) * 1000.0 < budget_ms
        assert r_chain.passed is False

        # 1b. 类选择器链式 :is(.a,.b)*16+:focus 精确命中 64 候选预算上限（锁死 64 预算）
        cls_chain_sel = ":is(.a,.b)" * 16 + ":focus"
        t0b = time.perf_counter()
        r_cls = await auditor.audit(f"<style>{cls_chain_sel}{{outline:none}}</style>")
        assert (time.perf_counter() - t0b) * 1000.0 < budget_ms
        assert r_cls.passed is False and len(r_cls.issues) == 64

        # 2. 1200 层嵌套 :is(...) 绝不抛 RecursionError 且在覆盖率探针下稳守缩放阈值
        deep_sel = ":is(x " * 1200 + "a" + ")" * 1200 + ":focus"
        t1 = time.perf_counter()
        r_deep = await auditor.audit(f"<style>{deep_sel}{{outline:none}}</style>")
        assert (time.perf_counter() - t1) * 1000.0 < budget_ms
        assert r_deep.passed is False

        # 3. 2000 个不同 base 的大样式表经按 base 预分桶保持 O(B+E) 线性耗时
        many_bases = "".join(f".b{i}:focus{{outline:none}}" for i in range(2000))
        t2 = time.perf_counter()
        r_many = await auditor.audit(f"<style>{many_bases}</style>")
        assert (time.perf_counter() - t2) * 1000.0 < budget_ms
        assert r_many.passed is False and len(r_many.issues) == 2000

        # 4. 68KB G=1000, B=1000（原 O(B×G) 耗 4.6–7.7s）经结合幺半群线段树降至毫秒级
        global_fvs = "".join(":focus-visible{outline:2px solid #0958D9}" for _ in range(1000))
        local_fs = "".join(f".c{i}:focus{{outline:none}}" for i in range(1000))
        t3 = time.perf_counter()
        r_seg = await auditor.audit(f"<style>{local_fs}{global_fvs}</style>")
        assert (time.perf_counter() - t3) * 1000.0 < budget_ms
        assert r_seg.passed is True

    async def test_compound_merge_not_list_descendant_base_shorthand_and_custom_tags(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """compound 防粘连、后代尾空隔离、:not 逗号列表、简写覆写长写、全局归一、4-bit 回退与自定义标签名。"""
        deep_10_focus = ":is(" * 10 + "button:focus" + ")" * 10
        budget_overflow_focus = ":is(.a,.b)" * 6 + ":is(button:focus, a:focus)"
        deep_10_not_fv = ":is(" * 10 + "button:focus:not(:focus-visible)" + ")" * 10
        deep_10_not_f = ":is(" * 10 + "button:not(:focus)" + ")" * 10
        deep_10_has_f = ":is(" * 10 + "div:has(:focus)" + ")" * 10
        deep_10_anc_f = ":is(" * 10 + "button:focus .icon" + ")" * 10
        deep_10_fv_local = ":is(" * 10 + "button:focus-visible" + ")" * 10

        # 必判 ERROR 的违规场景
        for bad_html in (
            "<style>.btn:focus:is(button, a){outline:none}</style>",
            "<style>button:focus:is(.primary, .secondary){outline:none}</style>",
            "<style>button:focus-visible:where(.btn){outline:none}</style>",
            "<style>:is(:is(a):focus){outline:none}</style>",
            "<style>button:is(:focus:hover){outline:none}</style>",
            "<style>div :focus{outline:none} div:focus-visible{outline:2px solid #0958D9}</style>",
            "<style>* :focus-visible{outline:2px solid #0958D9} a:focus{outline:none}</style>",
            "<style>button:focus{outline:none;border-top:2px solid #0958D9;border:none}</style>",
            "<style>button:focus{outline:none;background-color:#0958D9;background:transparent}</style>",
            "<style>button:focus{outline:none;background:center/cover no-repeat}</style>",
            "<style>button:focus{outline:none;background:rgb(0 0 0 / 0) center/cover}</style>",
            "<style>a:focus{outline:2px solid rgba(calc(10 + 20), 0, 0, 0)}</style>",
            "<style>a:focus{outline:none;border-bottom:-2px solid #0958D9}</style>",
            "<style>a:is(:focus-visible, :hover){outline:none}</style>",
            "<style>:focus-visible{outline:2px solid #0958D9} *:focus{outline:none}</style>",
            f"<style>{deep_10_focus}{{outline:none}}</style>",
            f"<style>{budget_overflow_focus}{{outline:none}}</style>",
            # 残留局部 :is(...button:focus-visible...) 绝不污染全局 "*" 误救无关 a:focus
            f"<style>{deep_10_fv_local}{{outline:2px solid #0958D9}} a:focus{{outline:none}}</style>",
            # 纯打印媒体查询 @media print 绝不能挽救屏幕焦点隐藏
            "<style>button:focus{outline:none} @media print{button:focus-visible{outline:2px solid #0958D9}}</style>",
            "<style>button:focus{outline:none} @MEDIA ONLY PRINT{button:focus-visible{outline:2px solid #0958D9}}</style>",
            (
                "<style>button:focus{outline:none} "
                "@media print and (min-width:10cm){button:focus-visible{outline:2px solid #0958D9}}</style>"
            ),
        ):
            res = await auditor.audit(bad_html)
            assert res.passed is False, f"应判 ERROR 但被放行: {bad_html}"

        # 必判 PASS 的合法场景（含全局 :focus 与 *:focus 等价覆写、前置 !important 开区间与 4-bit 负反例）
        for good_html in (
            "<style>button:focus{outline:none} @media screen, print{button:focus-visible{outline:2px solid #0958D9}}</style>",
            "<style>button:focus{outline:none} @media not print{button:focus-visible{outline:2px solid #0958D9}}</style>",
            "<style>button:focus:not(:focus-visible, .disabled){outline:none}</style>",
            "<style>button:not(:focus-visible, :focus){outline:none}</style>",
            "<style>button:not(*:focus){outline:none}</style>",
            "<style>button:focus:not(*:focus-visible){outline:none}</style>",
            "<style>button:is(:focus:not(:focus-visible)){outline:none}</style>",
            "<style>button:focus{outline:none;border-top:2px solid #0958D9 !important;border:none}</style>",
            "<style>button:focus{outline:none;border-top:2px solid #0958D9;border:-2px solid #000}</style>",
            "<style>button:focus{outline:none;background:#0958D9 center/cover no-repeat}</style>",
            "<style>button:focus{outline:none;background:url(https://ex.com/a/b.png) no-repeat}</style>",
            "<style>a:focus{outline:2px solid rgb(calc(10 + 20), 0, 0)}</style>",
            "<style>:focus{outline:none} *:focus{outline:2px solid #0958D9}</style>",
            "<style>*:focus{outline:none} :focus{outline:2px solid #0958D9}</style>",
            "<style>:focus-visible{outline:none} *:focus-visible{outline:2px solid #0958D9}</style>",
            "<style>*:focus{outline:none} :focus-visible{outline:2px solid #0958D9}</style>",
            "<style>:focus-visible{outline:2px solid #0958D9 !important} *:focus{outline:none}</style>",
            # CSS Selectors L4 §4.2：空 :is() 不匹配任何元素，不隐藏焦点轮廓
            "<style>a:focus:is(){outline:none}</style>",
            f"<style>{deep_10_not_fv}{{outline:none}}</style>",
            f"<style>{deep_10_not_f}{{outline:none}}</style>",
            f"<style>{deep_10_has_f}{{outline:none}}</style>",
            f"<style>{deep_10_anc_f}{{outline:none}}</style>",
        ):
            res = await auditor.audit(good_html)
            assert res.passed is True, f"合法样式误报: {good_html}"

        # 自定义标签 <html_custom>/<html.foo>/<head_widget> 不误触规则 1/2
        for custom_frag in (
            "<html_custom>hi</html_custom>",
            "<html.foo>hi</html.foo>",
            '<meta charset="utf-8"><head_widget>hi</head_widget>',
            "<style>p{color:red}</style><head_widget>hi</head_widget>",
        ):
            r_c = await auditor.audit(custom_frag)
            assert "wcag-3.1.1-html-lang" in r_c.inapplicable_rules
            assert "wcag-2.4.2-page-title" in r_c.inapplicable_rules

    async def test_mutation_killers_pass_rate_large_text_skip_link_and_aria_table_headers(
        self, auditor: BeautifulSoupHtmlAccessibilityAuditor
    ) -> None:
        """击杀 4 项真实存活突变体：EARL 非 100% pass_rate、大字号 5 分支、skip-link 位置边界与 ARIA 表头正例。"""
        # 1. EARL pass_rate 精确 2/3 = 66.67 与 0/1 = 0.0（杀死 pass_rate=100.0 与去 round 突变）
        r_partial = await auditor.audit('<img src="a.png" alt="好"><h1>主标题</h1><button></button>')
        assert r_partial.passed is False
        assert r_partial.total_checks == 3
        assert r_partial.passed_checks == 2
        assert r_partial.pass_rate == 66.67

        r_zero = await auditor.audit("<button></button>")
        assert r_zero.total_checks == 1 and r_zero.passed_checks == 0 and r_zero.pass_rate == 0.0

        # 2. 规则 9 大字号 5 分支正反例矩阵（#1890FF on #FFFFFF 实测 3.24:1：LARGE_TEXT 过、NORMAL_TEXT 败）
        large_pass_cases = (
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:24px;">24px</p>',
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:18pt;">18pt</p>',
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:14pt;font-weight:bold;">14pt bold</p>',
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:18.66px;font-weight:bolder;">18.66px bolder</p>',
            '<h2 style="color:#1890FF;background-color:#FFFFFF;">默认 h2 大字号</h2>',
        )
        for html_ok in large_pass_cases:
            assert (await auditor.audit(html_ok, level=WcagLevel.AA)).passed is True, f"大字号应过 AA: {html_ok}"

        large_fail_cases = (
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:23.9px;">23.9px</p>',
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:17.9pt;">17.9pt</p>',
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:18.65px;font-weight:700;">18.65px 700</p>',
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:18.66px;font-weight:600;">18.66px 600</p>',
            '<p style="color:#1890FF;background-color:#FFFFFF;font-size:13.9pt;font-weight:700;">13.9pt 700</p>',
        )
        for html_ng in large_fail_cases:
            assert (await auditor.audit(html_ng, level=WcagLevel.AA)).passed is False, f"小字号应败 AA: {html_ng}"

        # 3. 规则 10 Skip-Link 第 3 链接（PASS）、第 4 链接（FAIL）、位于 <main> 后但满足 <nav 前与前 3（FAIL）及空文本（FAIL）
        third_link_ok = '<nav><a href="/1">1</a><a href="/2">2</a><a href="#m">跳主区</a></nav><main id="m">正文</main>'
        fourth_link_ng = (
            '<nav><a href="/1">1</a><a href="/2">2</a><a href="/3">3</a><a href="#m">跳主区</a></nav><main id="m">正文</main>'
        )
        after_main_ng = '<main id="m">正文</main><a href="#m">跳至正文</a><nav><a href="/1">1</a></nav>'
        empty_text_ng = '<a href="#m"></a><nav><a href="/1">1</a></nav><main id="m">正文</main>'
        assert (await auditor.audit(third_link_ok)).passed is True
        assert (await auditor.audit(fourth_link_ng)).passed is False
        assert (await auditor.audit(after_main_ng)).passed is False
        assert (await auditor.audit(empty_text_ng)).passed is False

        # 4. 规则 7 ARIA 表头正例（columnheader / rowheader）杀死删 eff_role in _HEADER_ROLES 突变
        assert (await auditor.audit('<table><tr><td role="columnheader">列</td></tr></table>')).passed is True
        assert (await auditor.audit('<table><tr><td role="rowheader">行</td></tr></table>')).passed is True
