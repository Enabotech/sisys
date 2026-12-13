"""基础设施层 BeautifulSoup4 WCAG 2.1 AA HTML 静态无障碍审计适配器（R3）。

严格遵守：
- 仅导入 ``bs4`` 并以字符串 ``"lxml"`` 指定解析器（严禁直接 ``import lxml``）；
- 遵循 W3C WCAG 2.1 H67 / ACT Rule 23a2a8 & ffd0e9 / WAI-ARIA 1.2 / AccName 1.1 /
  HTML5 §4.10.4 & §13.2.5 / CSS Syntax L3 / CSS Cascade L4 / CSS Color 4 / EARL 三态口径；
- 单遍迭代前序 DFS 预建 ``all_tags``/``id_map``/``label_for_map``/``doc_order``/``hidden_tag_ids``/``tables_with_header``；
- 规则 1/2 采用 O(N) HTML5 §13.2.5 引号感知轻量标签扫描器，杜绝属性值与脚本伪标签误报；
- 规则 8 采用严格单遍 O(N) 三态块栈（含 EOF 自动闭合与无引号 ``url(...)`` 词法态）、
  跨 ``<style>`` 合成键盘焦点声明流与复合主体选择器分类；
- 开标签摘要按剩余预算提前截断 ``tag.attrs`` 并限长 ``MAX_AUDIT_ELEMENT_SNIPPET_CHARS``。

Author: SISYS Team
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from src.domain.services.wcag_compliance_service import WcagComplianceService
from src.domain.value_objects.accessibility import (
    HTML_AUDIT_RULE_IDS,
    MAX_AUDIT_ELEMENT_SNIPPET_CHARS,
    AuditSeverity,
    ContrastTarget,
    HtmlAuditIssue,
    HtmlAuditReport,
    WcagLevel,
)

# HTML5 raw text / RCDATA 闭合标签模式（不解析引号，遇首个 </tag(?=[\t\n\f\r />]) 即闭合）
_RAW_TEXT_CLOSE_RES: dict[str, re.Pattern[str]] = {
    tag: re.compile(rf"</{tag}(?=[\t\n\f\r />])", re.IGNORECASE) for tag in ("script", "style", "textarea", "title")
}

# RFC 5646 BCP 47（支持扩展与私有子标签如 en-x-a / x-custom / zh-Hans-CN-u-ca-chinese，拒尾随孤立单字符）
_BCP47_RE = re.compile(
    r"(?:[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*(?:-[0-9A-WY-Za-wy-z](?:-[A-Za-z0-9]{2,8})+)*"
    r"(?:-[Xx](?:-[A-Za-z0-9]{1,8})+)?|[Xx](?:-[A-Za-z0-9]{1,8})+)"
)
_AT_KEYWORD_RE = re.compile(r"^@[a-z-]+")
_PRINT_ONLY_MEDIA_RE = re.compile(r"^(?:only\s+)?print(?:\s+and\b|\s*$)")
_ZERO_LENGTH_TOKEN_RE = re.compile(r"^[+-]?0(?:\.0+)?(?:px|em|rem|pt|pc|in|cm|mm|vw|vh|vmin|vmax|ch|ex|%)?$", re.IGNORECASE)
_LENGTH_TOKEN_RE = re.compile(
    r"^[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:px|em|rem|pt|pc|in|cm|mm|vw|vh|vmin|vmax|ch|ex|%)?$",
    re.IGNORECASE,
)
_POSITIVE_LENGTH_TOKEN_RE = re.compile(
    r"^\+?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:px|em|rem|pt|pc|in|cm|mm|vw|vh|vmin|vmax|ch|ex|%)?$",
    re.IGNORECASE,
)
_HEX_INLINE_RE = re.compile(r"#[0-9A-Fa-f]{3}|#[0-9A-Fa-f]{6}")
_HEX_ALPHA_ZERO_RE = re.compile(r"^#[0-9A-Fa-f]{3}0$|^#[0-9A-Fa-f]{6}00$")
# 双支路零 alpha 透明色正则：逗号语法强制 4 参且支持一层嵌套括号，斜杠语法覆盖 CSS Color 4 全家族
_COMMA_ALPHA_ZERO_RE = re.compile(
    r"^(?:rgba?|hsla?)\((?:(?:[^,()]|\([^()]*\))+,){3}\s*[+-]?(?:0(?:\.0+)?|\.0+)%?\s*\)$",
    re.IGNORECASE,
)
_SLASH_ALPHA_ZERO_RE = re.compile(
    r"^(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\((?:[^()]|\([^()]*\))*/\s*[+-]?(?:0(?:\.0+)?|\.0+)%?\s*\)$",
    re.IGNORECASE,
)
_FONT_SIZE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*(px|pt)$", re.IGNORECASE)
_IMPORTANT_RE = re.compile(r"\s*!\s*important\s*$", re.IGNORECASE)

_LEGACY_PSEUDO_ELEMENT_RE = re.compile(r"(?<!:):(?:before|after|first-line|first-letter)(?![a-z0-9_-])")
_FOCUS_ONLY_RE = re.compile(r":focus(?![a-z0-9_-])")
_FOCUS_VISIBLE_RE = re.compile(r":focus-visible(?![a-z0-9_-])")
_SIMPLE_PSEUDO_RE = re.compile(r"^:[a-z0-9_-]+$")
_PAREN_RE = re.compile(r"[()]")
_COMPOUND_TYPE_HEAD_RE = re.compile(r"^(\*|[a-z][a-z0-9_-]*)(.*)$")
_MAX_SELECTOR_EXPAND_DEPTH = 8
_MAX_SELECTOR_CANDIDATES = 64

_EXCLUDED_INPUT_TYPES = frozenset({"hidden", "submit", "button", "reset"})
_LABELABLE_TAGS = frozenset({"button", "input", "meter", "output", "progress", "select", "textarea"})
_PRESENTATION_ROLES = frozenset({"presentation", "none"})
_HEADER_ROLES = frozenset({"columnheader", "rowheader"})
_INTERACTIVE_ROLES = frozenset({"button", "link"})
_GROUP_AT_RULES = frozenset({"@media", "@supports", "@layer", "@container", "@document", "@scope"})

# WAI-ARIA 1.2 全部 82 个非抽象具体角色（排除 12 个抽象角色），用于有序回退角色解析
_VALID_ARIA_ROLES = frozenset(
    {
        # Widget (29)
        "button",
        "checkbox",
        "combobox",
        "grid",
        "gridcell",
        "link",
        "listbox",
        "menu",
        "menubar",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
        "option",
        "progressbar",
        "radio",
        "radiogroup",
        "scrollbar",
        "searchbox",
        "separator",
        "slider",
        "spinbutton",
        "switch",
        "tab",
        "tablist",
        "tabpanel",
        "textbox",
        "tree",
        "treegrid",
        "treeitem",
        # Document Structure (38)
        "application",
        "article",
        "blockquote",
        "caption",
        "cell",
        "code",
        "columnheader",
        "definition",
        "deletion",
        "directory",
        "document",
        "emphasis",
        "feed",
        "figure",
        "generic",
        "group",
        "heading",
        "img",
        "insertion",
        "list",
        "listitem",
        "math",
        "meter",
        "none",
        "note",
        "paragraph",
        "presentation",
        "row",
        "rowgroup",
        "rowheader",
        "strong",
        "subscript",
        "superscript",
        "table",
        "term",
        "time",
        "toolbar",
        "tooltip",
        # Landmark (8)
        "banner",
        "complementary",
        "contentinfo",
        "form",
        "main",
        "navigation",
        "region",
        "search",
        # Live Region (5)
        "alert",
        "log",
        "marquee",
        "status",
        "timer",
        # Window (2)
        "alertdialog",
        "dialog",
    }
)

_OUTLINE_VISIBLE_STYLES = frozenset({"auto", "dotted", "dashed", "solid", "double", "groove", "ridge", "inset", "outset"})
_OUTLINE_WIDTH_KEYWORDS = frozenset({"thin", "medium", "thick"})
_BORDER_VISIBLE_STYLES = frozenset({"dotted", "dashed", "solid", "double", "groove", "ridge", "inset", "outset"})
_CSS_RESET_KEYWORDS = frozenset({"initial", "inherit", "unset", "revert", "revert-layer"})
_BORDER_ALT_PROPS = frozenset(
    {"border", "border-top", "border-right", "border-bottom", "border-left", "border-inline", "border-block"}
)
_ALT_FOCUS_PROPS = _BORDER_ALT_PROPS | frozenset(
    {"box-shadow", "border-color", "background", "background-color", "text-decoration"}
)
_ALT_VALUE_BLACKLIST = frozenset(
    {
        "none",
        "0",
        "0px",
        "0em",
        "0rem",
        "0pt",
        "0%",
        "hidden",
        "transparent",
        "initial",
        "inherit",
        "unset",
        "revert",
        "revert-layer",
    }
)
_BG_NON_COLOR_KEYWORDS = frozenset(
    {
        "none",
        "no-repeat",
        "repeat",
        "repeat-x",
        "repeat-y",
        "space",
        "round",
        "scroll",
        "fixed",
        "local",
        "top",
        "bottom",
        "left",
        "right",
        "center",
        "cover",
        "contain",
        "border-box",
        "padding-box",
        "content-box",
        "text",
        "auto",
        "/",
    }
)
_GLOBAL_FOCUS_BASES = frozenset({"*"})
_NOT_FOCUS_TOKENS = frozenset({":focus", "*:focus"})
_NOT_FV_TOKENS = frozenset({":focus-visible", "*:focus-visible"})

# 超深度/超预算残留 :is()/:where() 的 O(N) 迭代 4-bit 状态机位掩码
_BIT_DEAD = 0
_BIT_NONE = 1
_BIT_FOCUS = 2
_BIT_FV = 4
_BIT_NOT_FV = 8


def _find_explicit_root_tags(html: str) -> tuple[bool, bool]:
    """按 HTML5 §13.2.5 四硬约束执行 O(N) 轻量标签扫描，检测显式 ``<html>`` 与 ``<head>``。

    硬约束：
    1. 属性引号内无反斜杠转义（``"``/``'`` 直接闭合）；
    2. 仅在开标签内 ``=`` 后（允空白）首字符为 ``"``/``'`` 时进入引号态；
    3. ``script``/``style``/``textarea``/``title`` 为 raw text/RCDATA 不解析引号，遇首个闭合标签退出；
    4. 覆盖 ``<!DOCTYPE>``、``<!-->``/``<!--->`` 及未闭合引号/注释至 EOF 严格单调推进。
    """
    n = len(html)
    idx = 0
    has_html = False
    has_head = False

    while idx < n:
        lt = html.find("<", idx)
        if lt == -1:
            break
        idx = lt
        if idx + 1 >= n:
            break
        nxt = html[idx + 1]

        # 注释 <!-- ... --> 及 HTML5 abrupt-closing <!--> / <!--->
        if html.startswith("<!--", idx):
            if html.startswith("<!-->", idx):
                idx += 5
            elif html.startswith("<!--->", idx):
                idx += 6
            else:
                end = html.find("-->", idx + 4)
                idx = n if end == -1 else end + 3
            continue

        # DOCTYPE / CDATA / PI 等声明 <!...> 或 <?...>
        if nxt in ("!", "?"):
            gt = html.find(">", idx + 2)
            idx = n if gt == -1 else gt + 1
            continue

        # 闭合标签 </...>
        if nxt == "/":
            gt = html.find(">", idx + 2)
            idx = n if gt == -1 else gt + 1
            continue

        # 非 ASCII 字母起始的裸 '<'
        if not nxt.isascii() or not nxt.isalpha():
            idx += 1
            continue

        # 解析开标签名（HTML5 §13.2.5.8：扫描至 ASCII 空白 / '/' / '>' 终止，防止 <html_custom>/<head_widget> 截断误报）
        j = idx + 1
        while j < n and html[j] not in (" ", "\t", "\n", "\r", "\f", "/", ">"):
            j += 1
        tag_name = html[idx + 1 : j].lower()
        idx = j

        # 扫描开标签属性（仅 '=' 后首非空字符为引号才进入引号态，引号内无反斜杠转义）
        expect_attr_val = False
        last_non_ws = ""
        while idx < n:
            ch = html[idx]
            if ch == ">":
                idx += 1
                break
            if expect_attr_val:
                if ch.isspace():
                    idx += 1
                    continue
                if ch in ('"', "'"):
                    q_end = html.find(ch, idx + 1)
                    idx = n if q_end == -1 else q_end + 1
                    expect_attr_val = False
                    last_non_ws = ch
                    continue
                expect_attr_val = False
                last_non_ws = ch
                idx += 1
                continue
            if ch == "=":
                expect_attr_val = True
                last_non_ws = ch
            elif not ch.isspace():
                last_non_ws = ch
            idx += 1

        self_closing = last_non_ws == "/"
        if tag_name == "html":
            has_html = True
        elif tag_name == "head":
            has_head = True
        if has_html and has_head:
            return True, True

        # Raw text / RCDATA 元素：跳过内部原始文本直至首个闭合标签
        close_re = _RAW_TEXT_CLOSE_RES.get(tag_name)
        if close_re is not None and not self_closing and idx < n:
            m = close_re.search(html, idx)
            if m is None:
                break
            gt = html.find(">", m.end())
            idx = n if gt == -1 else gt + 1

    return has_html, has_head


def _attr_str(tag: Tag, name: str) -> str | None:
    """安全提取 bs4 Tag 属性为 str | None（兼容 bs4 4.15 AttributeValueList）。"""
    raw = tag.get(name)
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        return " ".join(str(part) for part in raw)
    return str(raw)


def _effective_role(tag: Tag) -> str | None:
    """按 WAI-ARIA 1.2 §8.1 声明顺序返回首个已识别具体角色（避免无序集合交集误判）。"""
    raw = _attr_str(tag, "role")
    if not raw:
        return None
    for tok in raw.lower().split():
        if tok in _VALID_ARIA_ROLES:
            return tok
    return None


def _is_aria_hidden(tag: Tag) -> bool:
    """判断节点自身是否声明 aria-hidden='true'。"""
    val = _attr_str(tag, "aria-hidden")
    return val is not None and val.strip().lower() == "true"


def _element_snippet(tag: Tag) -> str:
    """按剩余预算从 tag.name 与 tag.attrs 构造开标签摘要并截断至 120 字符（防大属性内存分配）。"""
    parts: list[str] = [f"<{tag.name}"]
    current_len = len(parts[0])
    limit = MAX_AUDIT_ELEMENT_SNIPPET_CHARS
    for attr_name, attr_val in tag.attrs.items():
        remaining = limit - current_len
        if remaining <= 0:
            break
        if isinstance(attr_val, list):
            val_chunks: list[str] = []
            acc = 0
            for item in attr_val:
                s = str(item)
                val_chunks.append(s[: max(0, remaining - acc + 4)])
                acc += len(val_chunks[-1]) + 1
                if acc > remaining + 4:
                    break
            rendered_val = " ".join(val_chunks)
        else:
            raw_s = attr_val if isinstance(attr_val, str) else str(attr_val)
            rendered_val = raw_s[: remaining + 4]
        piece = f' {attr_name}="{rendered_val}"'
        parts.append(piece)
        current_len += len(piece)
        if current_len >= limit:
            break
    snippet = "".join(parts) + ">"
    if len(snippet) > limit:
        return snippet[: limit - 3] + "..."
    return snippet


def _svg_accessible_name(
    svg_tag: Tag,
    id_map: dict[str, Tag],
    *,
    in_labelledby: bool,
    visited_ids: frozenset[int],
) -> str:
    """按 AccName 1.1 提取 <svg> 可访问名称（aria-label > aria-labelledby[非嵌套] > <title>）。"""
    aria_label = (_attr_str(svg_tag, "aria-label") or "").strip()
    if aria_label:
        return aria_label
    if not in_labelledby:
        labelled = _resolve_labelledby(svg_tag, id_map, visited_ids=visited_ids)
        if labelled:
            return labelled
    title_tag = svg_tag.find("title")
    if isinstance(title_tag, Tag) and not _is_aria_hidden(title_tag):
        svg_title = title_tag.get_text().strip()
        if svg_title:
            return svg_title
    return ""


def _img_accessible_name(
    img_tag: Tag,
    id_map: dict[str, Tag],
    *,
    in_labelledby: bool,
    visited_ids: frozenset[int],
) -> str:
    """按 AccName 1.1 提取 <img> 可访问名称（aria-labelledby[非嵌套] > aria-label > alt）。"""
    if not in_labelledby:
        labelled = _resolve_labelledby(img_tag, id_map, visited_ids=visited_ids)
        if labelled:
            return labelled
    aria_label = (_attr_str(img_tag, "aria-label") or "").strip()
    if aria_label:
        return aria_label
    alt = _attr_str(img_tag, "alt")
    if alt is not None and alt.strip():
        return alt.strip()
    return ""


def _accessible_text(
    root: Tag,
    id_map: dict[str, Tag],
    *,
    exclude_tag_ids: set[int] | None = None,
    in_labelledby: bool = False,
    visited_ids: frozenset[int] = frozenset(),
) -> str:
    """迭代计算节点子树的可访问可见文本（仅检节点自身 aria-hidden 以保 AccName 1.1 Step 2A 直接引用语义）。"""
    excluded = exclude_tag_ids or set()
    seen_visited = visited_ids | {id(root)}
    parts: list[str] = []
    # 显式栈逆序压入以维持文档正序遍历
    stack: list[object] = list(reversed(list(root.children)))
    while stack:
        node = stack.pop()
        if isinstance(node, Comment):
            continue
        if isinstance(node, NavigableString):
            text = str(node).strip()
            if text:
                parts.append(text)
            continue
        if not isinstance(node, Tag):
            continue
        node_id = id(node)
        if node_id in excluded or node_id in seen_visited or _is_aria_hidden(node):
            continue
        name = node.name.lower()
        if name in ("script", "style", "template"):
            continue
        if name == "img":
            img_name = _img_accessible_name(node, id_map, in_labelledby=in_labelledby, visited_ids=seen_visited)
            if img_name:
                parts.append(img_name)
            continue
        if name == "svg":
            svg_name = _svg_accessible_name(node, id_map, in_labelledby=in_labelledby, visited_ids=seen_visited)
            if svg_name:
                parts.append(svg_name)
            continue
        children = list(node.children)
        if children:
            stack.extend(reversed(children))
    return " ".join(parts).strip()


def _resolve_labelledby(
    tag: Tag,
    id_map: dict[str, Tag],
    *,
    visited_ids: frozenset[int] = frozenset(),
) -> str:
    """按 AccName 1.1 Step 2B/2C 解析 aria-labelledby 多 ID（防循环引用，支持目标自身 aria-label/img/svg 与隐藏子树）。"""
    tag_id = id(tag)
    if tag_id in visited_ids:
        return ""
    raw = _attr_str(tag, "aria-labelledby")
    if not raw or not raw.strip():
        return ""
    next_visited = visited_ids | {tag_id}
    texts: list[str] = []
    for ref_id in raw.split():
        target = id_map.get(ref_id)
        if target is None or id(target) in next_visited:
            continue
        target_visited = next_visited | {id(target)}
        # Step 2C：目标自身 aria-label 优先，其次 img[alt]/svg，再回退子树可见文本（不跳过被直接引用的隐藏根节点）
        t_name = (_attr_str(target, "aria-label") or "").strip()
        if not t_name:
            t_tag = target.name.lower()
            if t_tag == "img":
                t_name = (_attr_str(target, "alt") or "").strip()
            elif t_tag == "svg":
                t_name = _svg_accessible_name(target, id_map, in_labelledby=True, visited_ids=target_visited)
            else:
                t_name = _accessible_text(target, id_map, in_labelledby=True, visited_ids=target_visited)
        if t_name:
            texts.append(t_name)
    return " ".join(texts).strip()


def _closest_ancestor(tag: Tag, target_name: str) -> Tag | None:
    """迭代向上查找最近指定标签名的祖先节点。"""
    curr = tag.parent
    while isinstance(curr, Tag):
        if curr.name.lower() == target_name:
            return curr
        curr = curr.parent
    return None


def _first_labelable_descendant(label_tag: Tag) -> Tag | None:
    """按 HTML5 §4.10.4 迭代前序查找 <label> 的首个可标记后代控件（排除 input[type=hidden]）。"""
    stack: list[object] = list(reversed(list(label_tag.children)))
    while stack:
        node = stack.pop()
        if not isinstance(node, Tag):
            continue
        name = node.name.lower()
        if name in _LABELABLE_TAGS:
            if name == "input" and (_attr_str(node, "type") or "text").strip().lower() == "hidden":
                pass
            else:
                return node
        children = list(node.children)
        if children:
            stack.extend(reversed(children))
    return None


def _is_same_or_descendant(candidate: Tag, ancestor: Tag) -> bool:
    """迭代判断 candidate 是否等于 ancestor 或为其后代。"""
    curr: object = candidate
    while isinstance(curr, Tag):
        if curr is ancestor:
            return True
        curr = curr.parent
    return False


def _strip_important_flag(value: str) -> tuple[str, bool]:
    """剥除 CSS 声明值末尾的 !important 并返回 ``(清理值, is_important)``。"""
    stripped = value.strip()
    if _IMPORTANT_RE.search(stripped) is not None:
        return _IMPORTANT_RE.sub("", stripped).strip(), True
    return stripped, False


def _is_unquoted_url_start(text: str, idx: int) -> bool:
    """判断 idx 处是否为无引号 CSS ``url(...)`` 起始（词边界且跳过空白后首字符非引号）。"""
    n = len(text)
    if idx + 4 > n or text[idx : idx + 4].lower() != "url(":
        return False
    if idx > 0 and (text[idx - 1].isalnum() or text[idx - 1] in ("_", "-")):
        return False
    j = idx + 4
    while j < n and text[j].isspace():
        j += 1
    return j < n and text[j] not in ("'", '"')


def _scan_unquoted_url_end(text: str, idx: int) -> int:
    """扫描无引号 ``url(...)`` 至闭合 ``)``（支持 ``\\x`` 双字符转义，不将内部 ``/*`` 或 ``}`` 视作终结）。"""
    n = len(text)
    j = idx + 4
    while j < n:
        c = text[j]
        if c == "\\" and j + 1 < n:
            j += 2
            continue
        if c == ")":
            return j + 1
        j += 1
    return n


def _parse_declarations(decl_block: str) -> list[tuple[str, str, bool]]:
    """单遍引号/括号/无引号 url()/注释感知 CSS 声明切分器，返回 ``(小写属性名, 剥 !important 值, is_important)``。"""
    result: list[tuple[str, str, bool]] = []
    n = len(decl_block)
    idx = 0
    in_quote: str | None = None
    paren_depth = 0
    bracket_depth = 0
    buf: list[str] = []

    def _flush(chars: list[str]) -> None:
        raw_decl = "".join(chars).strip()
        if not raw_decl:
            return
        colon_idx = -1
        q: str | None = None
        p_d = 0
        b_d = 0
        k = 0
        m = len(raw_decl)
        while k < m:
            c = raw_decl[k]
            if q is not None:
                if c == "\\" and k + 1 < m:
                    k += 2
                    continue
                if c == q:
                    q = None
                k += 1
                continue
            if c == "\\" and k + 1 < m:
                k += 2
                continue
            if c in ("'", '"'):
                q = c
            elif c == "(":
                p_d += 1
            elif c == ")":
                p_d = max(0, p_d - 1)
            elif c == "[":
                b_d += 1
            elif c == "]":
                b_d = max(0, b_d - 1)
            elif c == ":" and p_d == 0 and b_d == 0:
                colon_idx = k
                break
            k += 1
        if colon_idx <= 0:
            return
        prop_clean = raw_decl[:colon_idx].strip().lower()
        val_clean, is_imp = _strip_important_flag(raw_decl[colon_idx + 1 :])
        if prop_clean and val_clean:
            result.append((prop_clean, val_clean, is_imp))

    while idx < n:
        ch = decl_block[idx]
        if in_quote is not None:
            buf.append(ch)
            if ch == "\\" and idx + 1 < n:
                buf.append(decl_block[idx + 1])
                idx += 2
                continue
            if ch == in_quote:
                in_quote = None
            idx += 1
            continue
        if ch == "\\" and idx + 1 < n:
            buf.append(ch)
            buf.append(decl_block[idx + 1])
            idx += 2
            continue
        if _is_unquoted_url_start(decl_block, idx):
            end_url = _scan_unquoted_url_end(decl_block, idx)
            buf.append(decl_block[idx:end_url])
            idx = end_url
            continue
        if ch == "/" and idx + 1 < n and decl_block[idx + 1] == "*":
            end = decl_block.find("*/", idx + 2)
            idx = n if end == -1 else end + 2
            buf.append(" ")
            continue
        if ch in ("'", '"'):
            in_quote = ch
            buf.append(ch)
            idx += 1
            continue
        if ch == "(":
            paren_depth += 1
            buf.append(ch)
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
            buf.append(ch)
        elif ch == "[":
            bracket_depth += 1
            buf.append(ch)
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            buf.append(ch)
        elif ch == ";" and paren_depth == 0 and bracket_depth == 0:
            _flush(buf)
            buf.clear()
        else:
            buf.append(ch)
        idx += 1

    if buf:
        _flush(buf)
    return result


def _split_top_level(text: str, *, sep: str | None = None) -> list[str]:
    """括号与引号感知的顶层切分器（``sep=None`` 按空白切分，否则按单字符分隔符切分）。"""
    parts: list[str] = []
    buf: list[str] = []
    n = len(text)
    idx = 0
    in_quote: str | None = None
    paren_depth = 0
    bracket_depth = 0

    while idx < n:
        ch = text[idx]
        if in_quote is not None:
            buf.append(ch)
            if ch == "\\" and idx + 1 < n:
                buf.append(text[idx + 1])
                idx += 2
                continue
            if ch == in_quote:
                in_quote = None
            idx += 1
            continue
        if ch == "\\" and idx + 1 < n:
            buf.append(ch)
            buf.append(text[idx + 1])
            idx += 2
            continue
        if ch in ("'", '"'):
            in_quote = ch
            buf.append(ch)
        elif ch == "(":
            paren_depth += 1
            buf.append(ch)
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
            buf.append(ch)
        elif ch == "[":
            bracket_depth += 1
            buf.append(ch)
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            buf.append(ch)
        elif paren_depth == 0 and bracket_depth == 0 and ((sep is None and ch.isspace()) or (sep is not None and ch == sep)):
            token = "".join(buf).strip()
            if token:
                parts.append(token)
            buf.clear()
        else:
            buf.append(ch)
        idx += 1

    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _is_zero_length(token: str) -> bool:
    """判断单个 CSS token 是否表示零长度。"""
    return _ZERO_LENGTH_TOKEN_RE.fullmatch(token.strip()) is not None


def _is_nonzero_length(token: str) -> bool:
    """判断单个 CSS token 是否表示非零长度（允许负号，供 box-shadow 偏移量判定）。"""
    cleaned = token.strip()
    return _LENGTH_TOKEN_RE.fullmatch(cleaned) is not None and _ZERO_LENGTH_TOKEN_RE.fullmatch(cleaned) is None


def _is_positive_length(token: str) -> bool:
    """判断单个 CSS token 是否表示严格正长度（拒绝负值，供 outline-width/border 宽度判定）。"""
    cleaned = token.strip()
    return _POSITIVE_LENGTH_TOKEN_RE.fullmatch(cleaned) is not None and _ZERO_LENGTH_TOKEN_RE.fullmatch(cleaned) is None


def _is_negative_length(token: str) -> bool:
    """判断单个 CSS token 是否表示负长度（CSS Basic UI L4 非法宽度）。"""
    cleaned = token.strip()
    return cleaned.startswith("-") and _is_nonzero_length(cleaned)


def _is_transparent_color(token: str) -> bool:
    """判断单个 CSS 颜色 token 是否完全透明（双支路防误杀 3 参不透明 rgb/hsl，覆 CSS Color 4 全家族）。"""
    low = token.strip().lower()
    if low == "transparent":
        return True
    if _HEX_ALPHA_ZERO_RE.fullmatch(low) is not None:
        return True
    if _COMMA_ALPHA_ZERO_RE.fullmatch(low) is not None:
        return True
    return _SLASH_ALPHA_ZERO_RE.fullmatch(low) is not None


def _is_valid_alt_value(prop: str, value: str) -> bool:
    """按属性语义与括号深度感知校验替代焦点样式（支持单边边框、background 简写与 rgba/currentColor）。"""
    low = value.strip().lower()
    if not low or low in _ALT_VALUE_BLACKLIST or _is_transparent_color(low):
        return False
    if "var(" in low:
        return True

    if prop in _BORDER_ALT_PROPS:
        tokens = _split_top_level(low)
        if not tokens:
            return False
        if any(
            tok in ("none", "hidden") or _is_zero_length(tok) or _is_negative_length(tok) or _is_transparent_color(tok)
            for tok in tokens
        ):
            return False
        return any(tok in _BORDER_VISIBLE_STYLES for tok in tokens)

    if prop == "box-shadow":
        layers = _split_top_level(low, sep=",")
        for layer in layers:
            tokens = _split_top_level(layer)
            if not tokens:
                continue
            if any(tok == "none" or _is_transparent_color(tok) for tok in tokens):
                continue
            if any(_is_nonzero_length(tok) for tok in tokens):
                return True
        return False

    if prop == "background":
        # 独立处理 background 简写：先用顶层 '/' 拆解 pos/size（不切碎 url() 与 rgb(0 0 0 / 0)），过滤布局关键字后校验有效色/图
        layers = _split_top_level(low, sep=",")
        for layer in layers:
            for tok in _split_top_level(layer):
                sub_tokens = _split_top_level(tok, sep="/") if "/" in tok and not tok.startswith("url(") else [tok]
                for sub in sub_tokens:
                    if (
                        sub in _BG_NON_COLOR_KEYWORDS
                        or sub in _ALT_VALUE_BLACKLIST
                        or _is_transparent_color(sub)
                        or _LENGTH_TOKEN_RE.fullmatch(sub) is not None
                    ):
                        continue
                    return True
        return False

    tokens = _split_top_level(low)
    if not tokens:
        return False
    if any(tok in ("none", "hidden") or _is_transparent_color(tok) for tok in tokens):
        return False
    return not all(tok in _ALT_VALUE_BLACKLIST or _is_zero_length(tok) for tok in tokens)


@dataclass(frozen=True)
class _FocusState:
    """CSS Cascade L4 焦点声明结合幺半群摘要（3 outline 槽 + 不可变 alt_state 字典，支持线段树区间合流）。"""

    style: tuple[str | None, bool] = (None, False)
    width: tuple[str | None, bool] = (None, False)
    color: tuple[str | None, bool] = (None, False)
    alt_state: tuple[tuple[str, bool, bool], ...] = ()


_IDENTITY_FOCUS_STATE = _FocusState()


def _merge_outline_slot(
    left: tuple[str | None, bool],
    right: tuple[str | None, bool],
) -> tuple[str | None, bool]:
    """按 CSS Cascade L4 !important 优先级合并单个 outline 槽位（满足结合律）。"""
    r_val, r_imp = right
    if r_val is None:
        return left
    _, l_imp = left
    if r_imp or not l_imp:
        return right
    return left


def _compose_focus_states(left: _FocusState, right: _FocusState) -> _FocusState:
    """非交换结合律合并两个焦点声明摘要（禁止原地修改，严格等价于拼接声明流后重算）。"""
    if left is _IDENTITY_FOCUS_STATE:
        return right
    if right is _IDENTITY_FOCUS_STATE:
        return left
    style = _merge_outline_slot(left.style, right.style)
    width = _merge_outline_slot(left.width, right.width)
    color = _merge_outline_slot(left.color, right.color)
    if not right.alt_state:
        alt_tuple = left.alt_state
    elif not left.alt_state:
        alt_tuple = right.alt_state
    else:
        merged_alt: dict[str, tuple[bool, bool]] = {k: (v, imp) for k, v, imp in left.alt_state}
        for k, v, imp in right.alt_state:
            prev = merged_alt.get(k)
            if prev is None or imp or not prev[1]:
                merged_alt[k] = (v, imp)
        alt_tuple = tuple((k, v, imp) for k, (v, imp) in merged_alt.items())
    return _FocusState(style=style, width=width, color=color, alt_state=alt_tuple)


class _FocusStateSegTree:
    """2 次幂补齐 + 双累加器非交换迭代线段树，支持 O(log G) 区间合流 global_fv_events。"""

    def __init__(self, states: Sequence[_FocusState]) -> None:
        n = len(states)
        self._n = n
        if n == 0:
            self._size = 0
            self._tree: list[_FocusState] = []
            return
        size = 1 << (n - 1).bit_length()
        tree = [_IDENTITY_FOCUS_STATE] * (2 * size)
        for idx, st in enumerate(states):
            tree[size + idx] = st
        for pos in range(size - 1, 0, -1):
            tree[pos] = _compose_focus_states(tree[2 * pos], tree[2 * pos + 1])
        self._size = size
        self._tree = tree

    def query(self, lo: int, hi: int) -> _FocusState:
        """查询半开区间 ``[lo, hi)`` 的严格保序合流状态（双累加器防非交换错序）。"""
        if self._size == 0 or lo >= hi:
            return _IDENTITY_FOCUS_STATE
        l_idx = lo + self._size
        r_idx = hi + self._size
        res_l = _IDENTITY_FOCUS_STATE
        res_r = _IDENTITY_FOCUS_STATE
        tree = self._tree
        while l_idx < r_idx:
            if l_idx & 1:
                res_l = _compose_focus_states(res_l, tree[l_idx])
                l_idx += 1
            if r_idx & 1:
                r_idx -= 1
                res_r = _compose_focus_states(tree[r_idx], res_r)
            l_idx >>= 1
            r_idx >>= 1
        return _compose_focus_states(res_l, res_r)


def _compile_focus_state(
    decls: Sequence[tuple[str, str, bool]],
    *,
    allow_alt_styles: bool = True,
) -> _FocusState:
    """将单条规则块声明流单遍编译为不可变 ``_FocusState`` 幺半群元素。"""
    if not decls:
        return _IDENTITY_FOCUS_STATE
    style_state: str | None = None
    style_imp = False
    width_state: str | None = None
    width_imp = False
    color_state: str | None = None
    color_imp = False
    alt_state: dict[str, tuple[bool, bool]] = {}

    def _set_style(new_val: str, imp: bool) -> None:
        nonlocal style_state, style_imp
        if imp or not style_imp:
            style_state = new_val
            style_imp = imp

    def _set_width(new_val: str, imp: bool) -> None:
        nonlocal width_state, width_imp
        if imp or not width_imp:
            width_state = new_val
            width_imp = imp

    def _set_color(new_val: str, imp: bool) -> None:
        nonlocal color_state, color_imp
        if imp or not color_imp:
            color_state = new_val
            color_imp = imp

    for prop, val, is_imp in decls:
        low = val.strip().lower()
        if prop == "outline":
            if low in _CSS_RESET_KEYWORDS:
                _set_style("none", is_imp)
                _set_width("visible", is_imp)
                _set_color("visible", is_imp)
                continue
            if "var(" in low:
                _set_style("visible", is_imp)
                _set_width("visible", is_imp)
                _set_color("visible", is_imp)
                continue
            tokens = _split_top_level(low)
            if any(_is_negative_length(tok) for tok in tokens):
                continue
            has_none_style = any(tok in ("none", "hidden") for tok in tokens)
            has_visible_style = any(tok in _OUTLINE_VISIBLE_STYLES for tok in tokens)
            _set_style("visible" if (has_visible_style and not has_none_style) else "none", is_imp)
            has_zero_width = any(_is_zero_length(tok) for tok in tokens)
            _set_width("zero" if has_zero_width else "visible", is_imp)
            has_transparent_color = any(_is_transparent_color(tok) for tok in tokens)
            _set_color("transparent" if has_transparent_color else "visible", is_imp)
        elif prop == "outline-style":
            if low in ("none", "hidden") or low in _CSS_RESET_KEYWORDS:
                _set_style("none", is_imp)
            elif low in _OUTLINE_VISIBLE_STYLES or "var(" in low:
                _set_style("visible", is_imp)
        elif prop == "outline-width":
            if _is_zero_length(low):
                _set_width("zero", is_imp)
            elif low in _OUTLINE_WIDTH_KEYWORDS or _is_positive_length(low) or "var(" in low:
                _set_width("visible", is_imp)
        elif prop == "outline-color":
            if _is_transparent_color(low):
                _set_color("transparent", is_imp)
            elif low not in _CSS_RESET_KEYWORDS:
                _set_color("visible", is_imp)
        elif prop in _ALT_FOCUS_PROPS and allow_alt_styles:
            if prop == "border":
                if any(_is_negative_length(tok) for tok in _split_top_level(low)):
                    continue
                valid_border = _is_valid_alt_value(prop, val)
                for target_prop in _BORDER_ALT_PROPS | {"border-color"}:
                    prev_imp = alt_state[target_prop][1] if target_prop in alt_state else False
                    if is_imp or not prev_imp:
                        alt_state[target_prop] = (valid_border if target_prop == "border" else False, is_imp)
            elif prop == "background":
                valid_bg = _is_valid_alt_value(prop, val)
                for target_prop in ("background", "background-color"):
                    prev_imp = alt_state[target_prop][1] if target_prop in alt_state else False
                    if is_imp or not prev_imp:
                        alt_state[target_prop] = (valid_bg if target_prop == "background" else False, is_imp)
            else:
                if prop in _BORDER_ALT_PROPS and any(_is_negative_length(tok) for tok in _split_top_level(low)):
                    continue
                prev_imp = alt_state[prop][1] if prop in alt_state else False
                if is_imp or not prev_imp:
                    alt_state[prop] = (_is_valid_alt_value(prop, val), is_imp)

    if style_state is None and width_state is None and color_state is None and not alt_state:
        return _IDENTITY_FOCUS_STATE
    return _FocusState(
        style=(style_state, style_imp),
        width=(width_state, width_imp),
        color=(color_state, color_imp),
        alt_state=tuple((k, v, imp) for k, (v, imp) in alt_state.items()),
    )


def _focus_state_verdict(state: _FocusState, *, allow_alt_styles: bool = True) -> tuple[bool, bool, bool]:
    """从聚合后的 ``_FocusState`` 导出 ``(outline_suppressed, has_valid_alternative, explicit_visible_outline)``。"""
    outline_suppressed = state.style[0] == "none" or state.width[0] == "zero" or state.color[0] == "transparent"
    explicit_visible_outline = (not outline_suppressed) and (state.style[0] == "visible")
    has_valid_alt = allow_alt_styles and any(valid for _, valid, _ in state.alt_state)
    return outline_suppressed, has_valid_alt, explicit_visible_outline


def _evaluate_focus_declarations(
    decls: Sequence[tuple[str, str, bool]],
    *,
    allow_alt_styles: bool = True,
) -> tuple[bool, bool, bool]:
    """按 CSS Cascade L4 / Basic UI L4 三维追踪 outline 与 !important 优先级。

    Returns:
        ``(outline_suppressed, has_valid_alternative, explicit_visible_outline)`` 三元组。
    """
    return _focus_state_verdict(
        _compile_focus_state(decls, allow_alt_styles=allow_alt_styles),
        allow_alt_styles=allow_alt_styles,
    )


def _is_print_only_media(prelude: str) -> bool:
    """判断 ``@media`` 前导是否纯打印媒体查询（所有顶层逗号子查询均为 ``[only ]print``，非屏幕样式）。"""
    query_list = prelude.lower()[len("@media") :].strip()
    if not query_list:
        return False
    queries = [q.strip() for q in _split_top_level(query_list, sep=",") if q.strip()]
    return bool(queries) and all(_PRINT_ONLY_MEDIA_RE.match(q) is not None for q in queries)


def _extract_css_rules(css_text: str) -> list[tuple[str, str]]:
    """严格单遍 O(N) CSS Syntax L3 词法+三态显式块栈（支持无引号 url() 与 EOF 自动闭合）。"""
    n = len(css_text)
    idx = 0
    in_quote: str | None = None
    paren_depth = 0
    bracket_depth = 0
    prelude_chars: list[str] = []
    # 栈帧: (kind, prelude, body_chars, inner_depth)
    stack: list[tuple[str, str, list[str], int]] = []
    leaf_rules: list[tuple[str, str]] = []

    while idx < n:
        ch = css_text[idx]
        top_kind = stack[-1][0] if stack else "root"

        if in_quote is not None:
            if top_kind == "decls":
                stack[-1][2].append(ch)
            elif top_kind in ("root", "group"):
                prelude_chars.append(ch)
            if ch == "\\" and idx + 1 < n:
                nxt = css_text[idx + 1]
                if top_kind == "decls":
                    stack[-1][2].append(nxt)
                elif top_kind in ("root", "group"):
                    prelude_chars.append(nxt)
                idx += 2
                continue
            if ch == in_quote:
                in_quote = None
            idx += 1
            continue

        if ch == "\\" and idx + 1 < n:
            nxt = css_text[idx + 1]
            if top_kind == "decls":
                stack[-1][2].append(ch)
                stack[-1][2].append(nxt)
            elif top_kind in ("root", "group"):
                prelude_chars.append(ch)
                prelude_chars.append(nxt)
            idx += 2
            continue

        # decls 与 opaque 帧内同步识别无引号 url(...)，防止内部 /* 或 } 破坏块边界
        if top_kind in ("decls", "opaque") and _is_unquoted_url_start(css_text, idx):
            end_url = _scan_unquoted_url_end(css_text, idx)
            if top_kind == "decls":
                stack[-1][2].append(css_text[idx:end_url])
            idx = end_url
            continue

        # 引号外剥除 /*...*/ 注释
        if ch == "/" and idx + 1 < n and css_text[idx + 1] == "*":
            end = css_text.find("*/", idx + 2)
            idx = n if end == -1 else end + 2
            if top_kind == "decls":
                stack[-1][2].append(" ")
            elif top_kind in ("root", "group"):
                prelude_chars.append(" ")
            continue

        if ch in ("'", '"'):
            in_quote = ch
            if top_kind == "decls":
                stack[-1][2].append(ch)
            elif top_kind in ("root", "group"):
                prelude_chars.append(ch)
            idx += 1
            continue

        if top_kind in ("root", "group"):
            if ch == "(":
                paren_depth += 1
                prelude_chars.append(ch)
            elif ch == ")":
                paren_depth = max(0, paren_depth - 1)
                prelude_chars.append(ch)
            elif ch == "[":
                bracket_depth += 1
                prelude_chars.append(ch)
            elif ch == "]":
                bracket_depth = max(0, bracket_depth - 1)
                prelude_chars.append(ch)
            elif ch == ";" and paren_depth == 0 and bracket_depth == 0:
                prelude_chars.clear()
            elif ch == "{" and paren_depth == 0 and bracket_depth == 0:
                prelude = "".join(prelude_chars).strip()
                prelude_chars.clear()
                if prelude.startswith("@"):
                    at_match = _AT_KEYWORD_RE.match(prelude.lower())
                    at_head = at_match.group(0) if at_match is not None else ""
                    if at_head in _GROUP_AT_RULES and not (at_head == "@media" and _is_print_only_media(prelude)):
                        stack.append(("group", prelude, [], 0))
                    else:
                        stack.append(("opaque", prelude, [], 0))
                elif prelude:
                    stack.append(("decls", prelude, [], 0))
                else:
                    stack.append(("opaque", "", [], 0))
            elif ch == "}" and paren_depth == 0 and bracket_depth == 0:
                prelude_chars.clear()
                if stack:
                    stack.pop()
            else:
                prelude_chars.append(ch)
            idx += 1
            continue

        # top_kind 为 "opaque" 或 "decls"：嵌套 { 仅增 inner_depth 绝不压新帧，严保 O(N)
        kind, prelude, body_chars, inner_depth = stack[-1]
        if ch == "{":
            stack[-1] = (kind, prelude, body_chars, inner_depth + 1)
            if kind == "decls":
                body_chars.append(ch)
        elif ch == "}":
            if inner_depth > 0:
                stack[-1] = (kind, prelude, body_chars, inner_depth - 1)
                if kind == "decls":
                    body_chars.append(ch)
            else:
                stack.pop()
                if kind == "decls":
                    leaf_rules.append((prelude, "".join(body_chars)))
        elif kind == "decls":
            body_chars.append(ch)
        idx += 1

    # CSS Syntax L3 §5.4.6：EOF 自动闭合栈中残留的开放 "decls" 规则块
    while stack:
        kind, prelude, body_chars, _ = stack.pop()
        if kind == "decls":
            leaf_rules.append((prelude, "".join(body_chars)))

    return leaf_rules


def _split_selectors(selector_list: str) -> list[str]:
    """按顶层逗号拆分选择器列表（感知引号、``(...)``、``[...]`` 与反斜杠转义）。"""
    return _split_top_level(selector_list, sep=",")


def _normalize_selector(selector: str) -> str:
    """引号/括号感知规范化选择器空白与顶层组合符空白（如 ``.card>button`` == ``.card > button``）。"""
    s = selector.strip()
    out: list[str] = []
    n = len(s)
    idx = 0
    in_quote: str | None = None
    paren_depth = 0
    bracket_depth = 0

    while idx < n:
        ch = s[idx]
        if in_quote is not None:
            out.append(ch)
            if ch == "\\" and idx + 1 < n:
                out.append(s[idx + 1])
                idx += 2
                continue
            if ch == in_quote:
                in_quote = None
            idx += 1
            continue
        if ch == "\\" and idx + 1 < n:
            out.append(ch)
            out.append(s[idx + 1].lower())
            idx += 2
            continue
        if ch in ("'", '"'):
            in_quote = ch
            out.append(ch)
            idx += 1
            continue
        if ch == "(":
            paren_depth += 1
            out.append(ch)
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
            out.append(ch)
        elif ch == "[":
            bracket_depth += 1
            out.append(ch)
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            out.append(ch)
        elif paren_depth == 0 and bracket_depth == 0 and ch in (">", "+", "~"):
            while out and out[-1] == " ":
                out.pop()
            out.append(" ")
            out.append(ch)
            out.append(" ")
        elif ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
        else:
            out.append(ch.lower())
        idx += 1
    return "".join(out).strip()


def _mask_selector(norm: str) -> str:
    """生成与规范化选择器等长的空白掩码串（掩蔽 ``[...]`` 属性选择器、引号与 ``\\x`` 转义序列）。"""
    out: list[str] = []
    n = len(norm)
    idx = 0
    bracket_depth = 0
    in_quote: str | None = None

    while idx < n:
        ch = norm[idx]
        if in_quote is not None:
            out.append(" ")
            if ch == "\\" and idx + 1 < n:
                out.append(" ")
                idx += 2
                continue
            if ch == in_quote:
                in_quote = None
            idx += 1
            continue
        if ch == "\\" and idx + 1 < n:
            out.append(" ")
            out.append(" ")
            idx += 2
            continue
        if ch in ("'", '"'):
            in_quote = ch
            out.append(" ")
            idx += 1
            continue
        if ch == "[":
            bracket_depth += 1
            out.append(" ")
            idx += 1
            continue
        if ch == "]" and bracket_depth > 0:
            bracket_depth -= 1
            out.append(" ")
            idx += 1
            continue
        out.append(" " if bracket_depth > 0 else ch)
        idx += 1
    return "".join(out)


def _split_compound_tail(norm: str, masked: str) -> tuple[str, str, str, str]:
    """按顶层组合符（空白 / ``>`` / ``+`` / ``~``）拆分出 ``(祖先前缀原串, 祖先前缀掩码, 末段原串, 末段掩码)``。"""
    n = len(norm)
    paren_depth = 0
    last_sep_end = 0
    idx = 0
    while idx < n:
        ch = masked[idx]
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
        elif paren_depth == 0 and ch in (" ", ">", "+", "~"):
            # 确认不是空白内部掩蔽出来的属性选择器内容（norm 原位置也应是空白或组合符）
            if norm[idx] in (" ", ">", "+", "~"):
                last_sep_end = idx + 1
        idx += 1
    return norm[:last_sep_end], masked[:last_sep_end], norm[last_sep_end:], masked[last_sep_end:]


def _find_matching_paren(masked: str, open_idx: int) -> int:
    """利用 C 级正则扫描查找配对 ``)`` 的后一位置（未闭合返回字符串尾，避免 Python 逐字符循环慢退化）。"""
    depth = 1
    for match in _PAREN_RE.finditer(masked, open_idx + 1):
        if match.group(0) == "(":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return match.end()
    return len(masked)


def _merge_compound_branch(
    anc_prefix: str,
    before_tail: str,
    branch_raw: str,
    after_tail: str,
) -> str | None:
    """按 CSS compound 结构合并 ``:is()``/``:where()`` 分支（类型前置、同型合并、互斥剪枝，条件跳过重复规范化）。"""
    trimmed = branch_raw.strip()
    if not trimmed:
        return None
    # 括号内若含顶层组合符 >/+ /~ 必须规范化空白，否则复用已规范化的外层片段避免重复全串重扫
    if ">" in trimmed or "+" in trimmed or "~" in trimmed:
        branch_norm = _normalize_selector(trimmed)
    else:
        branch_norm = trimmed
    b_masked = _mask_selector(branch_norm)
    b_anc_raw, _, b_tail, _ = _split_compound_tail(branch_norm, b_masked)
    b_anc = b_anc_raw.strip()

    if anc_prefix and b_anc:
        merged_anc = f"{anc_prefix} {b_anc}"
    else:
        merged_anc = anc_prefix or b_anc

    host_tail = f"{before_tail}{after_tail}"
    m_host = _COMPOUND_TYPE_HEAD_RE.match(host_tail)
    host_type, host_rest = (m_host.group(1), m_host.group(2)) if m_host else ("", host_tail)
    m_br = _COMPOUND_TYPE_HEAD_RE.match(b_tail)
    br_type, br_rest = (m_br.group(1), m_br.group(2)) if m_br else ("", b_tail)

    if host_type and br_type and host_type != "*" and br_type != "*" and host_type != br_type:
        return None
    if host_type and host_type != "*":
        merged_type = host_type
    elif br_type and br_type != "*":
        merged_type = br_type
    else:
        merged_type = host_type or br_type

    merged_tail = f"{merged_type}{host_rest}{br_rest}"
    combined = f"{merged_anc} {merged_tail}".strip() if merged_anc else merged_tail
    if ">" in combined or "+" in combined or "~" in combined or "  " in combined:
        return _normalize_selector(combined)
    return combined


def _conjunct_focus_bits(a: int, b: int) -> int:
    """对两个 4-bit 焦点状态位掩码执行 4×4 结合律合取（NONE∧x=x, FOCUS∧NOT_FV=NOT_FV, FV∧x=FV, 0∧x=0）。"""
    if a == _BIT_DEAD or b == _BIT_DEAD:
        return _BIT_DEAD
    out = 0
    for ba in (_BIT_NONE, _BIT_FOCUS, _BIT_FV, _BIT_NOT_FV):
        if not (a & ba):
            continue
        for bb in (_BIT_NONE, _BIT_FOCUS, _BIT_FV, _BIT_NOT_FV):
            if not (b & bb):
                continue
            if ba == _BIT_NONE:
                out |= bb
            elif bb == _BIT_NONE:
                out |= ba
            elif ba == _BIT_FV or bb == _BIT_FV:
                out |= _BIT_FV
            elif ba == _BIT_NOT_FV or bb == _BIT_NOT_FV:
                out |= _BIT_NOT_FV
            else:
                out |= _BIT_FOCUS
    return out


def _build_paren_map(masked: str) -> dict[int, int]:
    """单遍 C 级扫描预建左括号到右括号后一位的索引映射，支撑 O(N) 无递归括号跳跃。"""
    p_stack: list[int] = []
    paren_end: dict[int, int] = {}
    for match in _PAREN_RE.finditer(masked):
        if match.group(0) == "(":
            p_stack.append(match.start())
        elif p_stack:
            paren_end[p_stack.pop()] = match.end()
    return paren_end


def _eval_unexpanded_selector_bits(raw: str, masked: str) -> int:
    """对超深/超预算未展开的复合 ``:is()``/``:where()`` 内层执行严格 O(N) 迭代 4-bit 焦点语义求值。"""
    n = len(raw)
    paren_end = _build_paren_map(masked)
    work: list[tuple[str, int, int]] = [("eval_list", 0, n)]
    vals: list[int] = []

    while work:
        op, lo, hi = work.pop()
        if op == "push_const":
            vals.append(lo)
            continue
        if op == "or_combine":
            acc = 0
            for _ in range(lo):
                acc |= vals.pop()
            vals.append(acc)
            continue
        if op == "and_combine":
            acc = _BIT_NONE
            for _ in range(lo):
                acc = _conjunct_focus_bits(acc, vals.pop())
            vals.append(acc)
            continue
        if op == "eval_list":
            # 用 paren_end O(1) 跳过括号按顶层逗号拆分分支
            branches: list[tuple[int, int]] = []
            seg_start = lo
            idx = lo
            while idx < hi:
                ch = masked[idx]
                if ch == "(":
                    idx = paren_end.get(idx, hi)
                    continue
                if ch == ",":
                    b_l, b_r = seg_start, idx
                    while b_l < b_r and raw[b_l].isspace():
                        b_l += 1
                    while b_r > b_l and raw[b_r - 1].isspace():
                        b_r -= 1
                    if b_l < b_r:
                        branches.append((b_l, b_r))
                    seg_start = idx + 1
                idx += 1
            b_l, b_r = seg_start, hi
            while b_l < b_r and raw[b_l].isspace():
                b_l += 1
            while b_r > b_l and raw[b_r - 1].isspace():
                b_r -= 1
            if b_l < b_r:
                branches.append((b_l, b_r))
            if not branches:
                vals.append(_BIT_DEAD)
            elif len(branches) == 1:
                work.append(("eval_branch", branches[0][0], branches[0][1]))
            else:
                work.append(("or_combine", len(branches), 0))
                for bl, br in reversed(branches):
                    work.append(("eval_branch", bl, br))
            continue

        # eval_branch: 单分支先找最末顶层组合符分离祖先段与尾段
        last_sep_end = lo
        idx = lo
        while idx < hi:
            ch = masked[idx]
            if ch == "(":
                idx = paren_end.get(idx, hi)
                continue
            if ch in (" ", ">", "+", "~") and raw[idx] in (" ", ">", "+", "~"):
                last_sep_end = idx + 1
            idx += 1

        if last_sep_end > lo:
            anc_slice = masked[lo:last_sep_end]
            if _FOCUS_ONLY_RE.search(anc_slice) is not None or _FOCUS_VISIBLE_RE.search(anc_slice) is not None:
                vals.append(_BIT_DEAD)
                continue

        # 扫描尾段顶层伪类与伪元素
        cur = last_sep_end
        acc_bits = _BIT_NONE
        sub_lists: list[tuple[int, int]] = []
        dead = False
        while cur < hi:
            if masked[cur] == "(":
                cur = paren_end.get(cur, hi)
                continue
            if masked[cur] != ":":
                cur += 1
                continue
            if cur + 1 < hi and masked[cur + 1] == ":":
                dead = True
                break
            j = cur + 1
            while j < hi and (masked[j].isalnum() or masked[j] in ("-", "_")):
                j += 1
            pname = masked[cur + 1 : j]
            if pname in ("before", "after", "first-line", "first-letter") and (j >= hi or masked[j] != "("):
                dead = True
                break
            if j < hi and masked[j] == "(":
                k_end = paren_end.get(j, hi)
                inner_lo = j + 1
                inner_hi = k_end - 1 if k_end > j + 1 and masked[k_end - 1] == ")" else k_end
                if pname == "not":
                    inner_txt = raw[inner_lo:inner_hi].strip()
                    not_items = [_normalize_selector(b) for b in _split_selectors(inner_txt) if b.strip()]
                    if any(item in _NOT_FOCUS_TOKENS for item in not_items):
                        dead = True
                        break
                    if any(item in _NOT_FV_TOKENS for item in not_items):
                        acc_bits = _conjunct_focus_bits(acc_bits, _BIT_NOT_FV)
                elif pname in ("is", "where"):
                    sub_lists.append((inner_lo, inner_hi))
                cur = k_end
                continue
            if pname == "focus-visible":
                acc_bits = _conjunct_focus_bits(acc_bits, _BIT_FV)
            elif pname == "focus":
                acc_bits = _conjunct_focus_bits(acc_bits, _BIT_FOCUS)
            cur = j

        if dead or acc_bits == _BIT_DEAD:
            vals.append(_BIT_DEAD)
        elif not sub_lists:
            vals.append(acc_bits)
        else:
            work.append(("and_combine", len(sub_lists) + 1, 0))
            work.append(("push_const", acc_bits, 0))
            for s_lo, s_hi in reversed(sub_lists):
                work.append(("eval_list", s_lo, s_hi))

    return vals[-1] if vals else _BIT_DEAD


def _expand_is_where_bounded(norm: str) -> list[tuple[str, str]]:
    """阶段一：入口剪枝 + 按总候选数与深度双上限有界 BFS 展开最末 compound 中 ``:is()``/``:where()``。"""
    # 快路径 1：不含 :focus 字根的选择器绝不涉及键盘焦点，直接零开销跳过
    if ":focus" not in norm:
        return []
    masked0 = _mask_selector(norm)
    # 快路径 2：不含 :is( / :where( 无需进入 BFS 队列
    if ":is(" not in masked0 and ":where(" not in masked0:
        return [(norm, masked0)]

    queue: list[tuple[str, str, int]] = [(norm, masked0, 0)]
    expanded: list[tuple[str, str]] = []
    seen: set[str] = {norm}

    while queue:
        cur_sel, cur_masked, depth = queue.pop(0)
        if depth >= _MAX_SELECTOR_EXPAND_DEPTH:
            expanded.append((cur_sel, cur_masked))
            continue

        anc_raw, anc_masked, tail_raw, tail_masked = _split_compound_tail(cur_sel, cur_masked)
        anc_prefix = anc_raw.strip()

        if _FOCUS_ONLY_RE.search(anc_masked) is not None or _FOCUS_VISIBLE_RE.search(anc_masked) is not None:
            continue
        if "::" in tail_masked or _LEGACY_PSEUDO_ELEMENT_RE.search(tail_masked) is not None:
            continue

        if ":is(" not in tail_masked and ":where(" not in tail_masked:
            expanded.append((cur_sel, cur_masked))
            continue

        m = len(tail_raw)
        i = 0
        did_expand = False
        while i < m:
            if tail_masked[i] != ":":
                i += 1
                continue
            j = i + 1
            while j < m and (tail_masked[j].isalnum() or tail_masked[j] in ("-", "_")):
                j += 1
            pseudo_name = tail_masked[i + 1 : j]
            if j < m and tail_masked[j] == "(":
                k = _find_matching_paren(tail_masked, j)
                if pseudo_name in ("is", "where"):
                    inner_raw = tail_raw[j + 1 : k - 1 if k > j + 1 and tail_masked[k - 1] == ")" else k].strip()
                    branches = [b for b in (_split_selectors(inner_raw) if "," in inner_raw else [inner_raw]) if b.strip()]
                    # 快路径：直接检查 b.strip()，杜绝对 8KB 复合分支无意义调用 _normalize_selector
                    is_simple_pseudo_list = bool(branches) and all(
                        _SIMPLE_PSEUDO_RE.fullmatch(b.strip()) is not None for b in branches
                    )
                    if not is_simple_pseudo_list and branches:
                        if len(expanded) + len(queue) + len(branches) > _MAX_SELECTOR_CANDIDATES:
                            # 预算耗尽：保守保留原选择器进入阶段二（由 4-bit 状态机安全兜底）
                            break
                        before_tail = tail_raw[:i]
                        after_tail = tail_raw[k:]
                        for branch in branches:
                            merged = _merge_compound_branch(anc_prefix, before_tail, branch, after_tail)
                            if merged and merged not in seen:
                                seen.add(merged)
                                queue.append((merged, _mask_selector(merged), depth + 1))
                        did_expand = True
                        break
                i = k
                continue
            i = j

        if not did_expand:
            expanded.append((cur_sel, cur_masked))

    return expanded


def _classify_single_focus_selector(norm: str, masked: str) -> list[tuple[str, str]]:
    """阶段二：对已展开（或超深/超预算保留）的单条选择器执行焦点伪类分类与 ``*`` 全局归一。"""
    anc_raw, anc_masked, tail_raw, tail_masked = _split_compound_tail(norm, masked)
    anc_prefix = anc_raw.strip()

    if _FOCUS_ONLY_RE.search(anc_masked) is not None or _FOCUS_VISIBLE_RE.search(anc_masked) is not None:
        return []
    if "::" in tail_masked or _LEGACY_PSEUDO_ELEMENT_RE.search(tail_masked) is not None:
        return []

    m = len(tail_raw)
    i = 0
    keep_chunks: list[str] = []
    outer_bits = _BIT_NONE

    while i < m:
        if tail_masked[i] != ":":
            keep_chunks.append(tail_raw[i])
            i += 1
            continue

        j = i + 1
        while j < m and (tail_masked[j].isalnum() or tail_masked[j] in ("-", "_")):
            j += 1
        pseudo_name = tail_masked[i + 1 : j]

        if j < m and tail_masked[j] == "(":
            k = _find_matching_paren(tail_masked, j)
            inner_lo = j + 1
            inner_hi = k - 1 if k > j + 1 and tail_masked[k - 1] == ")" else k
            inner_raw = tail_raw[inner_lo:inner_hi].strip()

            if pseudo_name == "not":
                not_branches = [_normalize_selector(b) for b in _split_selectors(inner_raw) if b.strip()]
                if any(b in _NOT_FOCUS_TOKENS for b in not_branches):
                    return []
                if any(b in _NOT_FV_TOKENS for b in not_branches):
                    outer_bits = _conjunct_focus_bits(outer_bits, _BIT_NOT_FV)
                    remaining_not = [b for b in not_branches if b not in _NOT_FV_TOKENS]
                    if remaining_not:
                        keep_chunks.append(f":not({', '.join(remaining_not)})")
                else:
                    keep_chunks.append(tail_raw[i:k])
            elif pseudo_name in ("is", "where"):
                branches = [b.strip() for b in (_split_selectors(inner_raw) if "," in inner_raw else [inner_raw]) if b.strip()]
                is_simple = bool(branches) and all(_SIMPLE_PSEUDO_RE.fullmatch(b) is not None for b in branches)
                if is_simple:
                    if ":focus-visible" in branches:
                        outer_bits = _conjunct_focus_bits(outer_bits, _BIT_FV)
                    elif ":focus" in branches:
                        outer_bits = _conjunct_focus_bits(outer_bits, _BIT_FOCUS)
                    else:
                        keep_chunks.append(tail_raw[i:k])
                else:
                    # 超深/超预算残留的复合 :is()/:where()：保留原文于 keep_chunks 防止退化为全局 "*"，
                    # 并经 O(N) 迭代 4-bit 状态机精确求值焦点语义
                    keep_chunks.append(tail_raw[i:k])
                    sub_bits = _eval_unexpanded_selector_bits(tail_raw[inner_lo:inner_hi], tail_masked[inner_lo:inner_hi])
                    outer_bits = _conjunct_focus_bits(outer_bits, sub_bits)
                    if outer_bits == _BIT_DEAD:
                        return []
            else:
                keep_chunks.append(tail_raw[i:k])
            i = k
            continue

        if pseudo_name == "focus-visible":
            outer_bits = _conjunct_focus_bits(outer_bits, _BIT_FV)
        elif pseudo_name == "focus":
            outer_bits = _conjunct_focus_bits(outer_bits, _BIT_FOCUS)
        else:
            keep_chunks.append(tail_raw[i:j])
        i = j

    if outer_bits == _BIT_DEAD:
        return []

    cleaned_tail = "".join(keep_chunks).strip()
    if anc_prefix:
        base = _normalize_selector(f"{anc_prefix} {cleaned_tail or '*'}")
    else:
        # :focus 与 *:focus 归一同桶至 "*"（不影响 .modal :focus -> ".modal *" 与 * :focus -> "* *"）
        base = _normalize_selector(cleaned_tail) or "*"

    # 输出优先级：FV > FOCUS > NOT_FV
    if outer_bits & _BIT_FV:
        return [("focus_visible", base)]
    if outer_bits & _BIT_FOCUS:
        return [("focus", base)]
    if outer_bits & _BIT_NOT_FV:
        return [("focus_not_fv", base)]
    return []


def _classify_focus_selector(norm: str) -> list[tuple[str, str]]:
    """对规范化选择器执行两阶段有界展开与焦点伪类分类，返回 ``[(kind, base), ...]``。

    ``kind`` 为 ``"focus_not_fv"`` / ``"focus_visible"`` / ``"focus"``；
    对伪元素、祖先聚焦、``:not(:focus)``/``:has(:focus)`` 返回空列表，且免疫指数分支爆炸与深度栈溢出。
    """
    results: list[tuple[str, str]] = []
    for cand_sel, cand_masked in _expand_is_where_bounded(norm):
        results.extend(_classify_single_focus_selector(cand_sel, cand_masked))
    return results


def _expand_inline_hex(raw_val: str) -> str | None:
    """校验并展开合法 3 位/6 位十六进制色值，其余格式返回 None。"""
    val = raw_val.strip()
    if _HEX_INLINE_RE.fullmatch(val) is None:
        return None
    if len(val) == 4:
        return f"#{val[1] * 2}{val[2] * 2}{val[3] * 2}".upper()
    return val.upper()


def _detect_inline_contrast_target(tag: Tag, decl_map: dict[str, str]) -> ContrastTarget:
    """按 WCAG 2.1 显式 font-size 优先、单位直判规则识别常规/大字号目标。"""
    font_size_raw = decl_map.get("font-size", "")
    match = _FONT_SIZE_RE.fullmatch(font_size_raw.strip())
    if match is None:
        # 仅当未声明显式 px/pt 字号时，才对 <h1>/<h2> 回退 LARGE_TEXT
        if tag.name.lower() in ("h1", "h2"):
            return ContrastTarget.LARGE_TEXT
        return ContrastTarget.NORMAL_TEXT

    size_val = float(match.group(1))
    unit = match.group(2).lower()

    weight_raw = decl_map.get("font-weight", "").strip().lower()
    is_bold = weight_raw in ("bold", "bolder")
    if not is_bold and weight_raw.isdigit():
        is_bold = int(weight_raw) >= 700

    if (unit == "px" and size_val >= 24.0) or (unit == "pt" and size_val >= 18.0):
        return ContrastTarget.LARGE_TEXT
    if is_bold and ((unit == "px" and size_val >= 18.66) or (unit == "pt" and size_val >= 14.0)):
        return ContrastTarget.LARGE_TEXT
    return ContrastTarget.NORMAL_TEXT


class BeautifulSoupHtmlAccessibilityAuditor:
    """基于 BeautifulSoup4（``"lxml"`` 解析器）的 10 规则 WCAG 2.1 AA 静态审计器。"""

    def __init__(self, wcag_service: WcagComplianceService | None = None) -> None:
        """初始化审计器并注入领域 WCAG 对比度服务。

        Args:
            wcag_service: 领域 ``WcagComplianceService`` 实例，缺省自动创建。
        """
        self._wcag = wcag_service or WcagComplianceService()

    async def audit(self, html: str, *, level: WcagLevel = WcagLevel.AA) -> HtmlAuditReport:
        """执行 10 条 WCAG 2.1 静态无障碍规则并返回 EARL 三态计分报告。

        Args:
            html: 待审计 HTML 片段或完整文档。
            level: WCAG 合规目标等级，默认 ``WcagLevel.AA``。

        Returns:
            ``HtmlAuditReport`` 实例。
        """
        has_explicit_html, has_explicit_head = _find_explicit_root_tags(html)
        soup = BeautifulSoup(html, "lxml")

        # 单遍迭代前序 DFS：同步预建全部 6 项 O(N) 索引，零递归栈风险
        all_tags: list[Tag] = []
        id_map: dict[str, Tag] = {}
        label_for_map: dict[str, list[Tag]] = {}
        doc_order: dict[int, int] = {}
        hidden_tag_ids: set[int] = set()
        tables_with_header: set[int] = set()

        dfs_stack: list[tuple[object, bool, int | None]] = [(child, False, None) for child in reversed(list(soup.children))]
        while dfs_stack:
            node, inherited_hidden, current_table_id = dfs_stack.pop()
            if not isinstance(node, Tag):
                continue
            tag_id = id(node)
            is_hidden = inherited_hidden or _is_aria_hidden(node)
            if is_hidden:
                hidden_tag_ids.add(tag_id)
            doc_order[tag_id] = len(all_tags)
            all_tags.append(node)

            elem_id = _attr_str(node, "id")
            if elem_id and elem_id not in id_map:
                id_map[elem_id] = node

            name = node.name.lower()
            if name == "label":
                for_id = _attr_str(node, "for")
                if for_id:
                    label_for_map.setdefault(for_id, []).append(node)

            # 排除隐藏或展示角色的伪表头单元格
            eff_role = _effective_role(node)
            if (
                current_table_id is not None
                and not is_hidden
                and eff_role not in _PRESENTATION_ROLES
                and (name == "th" or eff_role in _HEADER_ROLES)
            ):
                tables_with_header.add(current_table_id)

            next_table_id = tag_id if name == "table" else current_table_id
            children = list(node.children)
            if children:
                for child in reversed(children):
                    if isinstance(child, Tag):
                        dfs_stack.append((child, is_hidden, next_table_id))

        applicable: set[str] = set()
        issues: list[HtmlAuditIssue] = []

        self._check_html_lang(soup, has_explicit_html, applicable, issues)
        self._check_page_title(soup, has_explicit_head, applicable, issues)
        self._check_img_alt(all_tags, id_map, hidden_tag_ids, applicable, issues)
        self._check_form_labels(all_tags, id_map, label_for_map, hidden_tag_ids, applicable, issues)
        self._check_interactive_names(all_tags, id_map, applicable, issues)
        self._check_heading_order(all_tags, id_map, hidden_tag_ids, applicable, issues)
        self._check_table_headers(all_tags, tables_with_header, hidden_tag_ids, applicable, issues)
        self._check_focus_outline(all_tags, applicable, issues)
        self._check_inline_contrast(all_tags, level, applicable, issues)
        self._check_skip_link(all_tags, id_map, doc_order, hidden_tag_ids, applicable, issues)

        checked_rules = tuple(r for r in HTML_AUDIT_RULE_IDS if r in applicable)
        inapplicable_rules = tuple(r for r in HTML_AUDIT_RULE_IDS if r not in applicable)
        error_rule_ids = {i.rule_id for i in issues if i.severity is AuditSeverity.ERROR}
        total_checks = len(checked_rules)
        passed_checks = sum(1 for r in checked_rules if r not in error_rule_ids)
        passed = len(error_rule_ids) == 0
        pass_rate = 100.0 if total_checks == 0 else round(passed_checks / total_checks * 100.0, 2)

        return HtmlAuditReport(
            level=level,
            passed=passed,
            total_checks=total_checks,
            passed_checks=passed_checks,
            pass_rate=pass_rate,
            checked_rules=checked_rules,
            inapplicable_rules=inapplicable_rules,
            issues=tuple(issues),
        )

    def _check_html_lang(
        self,
        soup: BeautifulSoup,
        has_explicit_html: bool,
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 1：显式 <html> 必须声明合法 RFC 5646 BCP 47 lang 属性。"""
        rule_id = "wcag-3.1.1-html-lang"
        if not has_explicit_html:
            return
        applicable.add(rule_id)
        html_tag = soup.find("html")
        if not isinstance(html_tag, Tag):
            return
        raw_lang = _attr_str(html_tag, "lang")
        lang_ok = (
            raw_lang is not None
            and "\n" not in raw_lang
            and "\r" not in raw_lang
            and bool(raw_lang.strip())
            and _BCP47_RE.fullmatch(raw_lang.strip()) is not None
        )
        if not lang_ok:
            issues.append(
                HtmlAuditIssue(
                    rule_id=rule_id,
                    wcag_criterion="3.1.1",
                    severity=AuditSeverity.ERROR,
                    element=_element_snippet(html_tag),
                    message="<html> 根元素缺少有效的 BCP 47 lang 语言属性",
                    remediation='为 <html> 元素添加合法语言标识，例如 <html lang="zh-CN">',
                )
            )

    def _check_page_title(
        self,
        soup: BeautifulSoup,
        has_explicit_head: bool,
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 2：显式 <head> 内必须包含非空 <title>。"""
        rule_id = "wcag-2.4.2-page-title"
        if not has_explicit_head:
            return
        applicable.add(rule_id)
        head_tag = soup.find("head")
        if not isinstance(head_tag, Tag):
            return
        title_tags = [t for t in head_tag.find_all("title") if isinstance(t, Tag)]
        has_title = any(t.get_text().strip() != "" for t in title_tags)
        if not has_title:
            issues.append(
                HtmlAuditIssue(
                    rule_id=rule_id,
                    wcag_criterion="2.4.2",
                    severity=AuditSeverity.ERROR,
                    element=_element_snippet(head_tag),
                    message="文档 <head> 缺少非空 <title> 页面标题",
                    remediation="在 <head> 中补充清晰描述页面主题的非空 <title> 元素",
                )
            )

    def _check_img_alt(
        self,
        all_tags: Sequence[Tag],
        id_map: dict[str, Tag],
        hidden_tag_ids: set[int],
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 3：<img> 替代文本严格遵循 W3C H67、WAI-ARIA 1.2 与 ACT Rule 23a2a8 五步判定。"""
        rule_id = "wcag-1.1.1-img-alt"
        imgs = [t for t in all_tags if t.name.lower() == "img"]
        if not imgs:
            return
        applicable.add(rule_id)
        for img in imgs:
            if _effective_role(img) in _PRESENTATION_ROLES or id(img) in hidden_tag_ids:
                continue
            alt = _attr_str(img, "alt")
            title = (_attr_str(img, "title") or "").strip()
            if alt is not None:
                if alt == "" and title:
                    issues.append(
                        HtmlAuditIssue(
                            rule_id=rule_id,
                            wcag_criterion="1.1.1",
                            severity=AuditSeverity.ERROR,
                            element=_element_snippet(img),
                            message="装饰性图片声明了 alt='' 同时包含非空 title 属性（违反 WCAG H67/F38）",
                            remediation="装饰图应移除 title 属性；信息性图片请提供有意义的 alt 描述",
                        )
                    )
                    continue
                if alt == "":
                    continue
                if alt.strip():
                    continue
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="1.1.1",
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(img),
                        message="<img> 的 alt 属性仅包含空白字符",
                        remediation="提供有意义的替代文本，若为纯装饰图请使用空串 alt=''",
                    )
                )
                continue
            aria_label = (_attr_str(img, "aria-label") or "").strip()
            if aria_label or _resolve_labelledby(img, id_map):
                continue
            issues.append(
                HtmlAuditIssue(
                    rule_id=rule_id,
                    wcag_criterion="1.1.1",
                    severity=AuditSeverity.ERROR,
                    element=_element_snippet(img),
                    message="<img> 缺少 alt 替代文本或有效 ARIA 无障碍名称",
                    remediation="为信息性图片补充 alt 描述，或为纯装饰图片设置 alt=''",
                )
            )

    def _check_form_labels(
        self,
        all_tags: Sequence[Tag],
        id_map: dict[str, Tag],
        label_for_map: dict[str, list[Tag]],
        hidden_tag_ids: set[int],
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 4：表单控件可访问标签校验（遵循 HTML5 §4.10.4 精确 for/隐式绑定与隐藏 label 排除）。"""
        rule_id = "wcag-1.3.1-form-label"
        controls: list[Tag] = []
        for tag in all_tags:
            name = tag.name.lower()
            if name in ("select", "textarea"):
                controls.append(tag)
            elif name == "input":
                input_type = (_attr_str(tag, "type") or "text").strip().lower()
                if input_type not in _EXCLUDED_INPUT_TYPES:
                    controls.append(tag)
        if not controls:
            return
        applicable.add(rule_id)

        for ctrl in controls:
            if ctrl.name.lower() == "input" and (_attr_str(ctrl, "type") or "").strip().lower() == "image":
                alt = (_attr_str(ctrl, "alt") or "").strip()
                aria_label = (_attr_str(ctrl, "aria-label") or "").strip()
                if alt or aria_label or _resolve_labelledby(ctrl, id_map):
                    continue
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="1.3.1",
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(ctrl),
                        message='<input type="image"> 缺少非空 alt 文本或有效 ARIA 名称（WCAG H36）',
                        remediation='为图像提交按钮添加清晰描述动作的 alt 属性，例如 alt="提交"',
                    )
                )
                continue

            has_label = False
            ctrl_id = _attr_str(ctrl, "id")
            # HTML5 §4.10.4：for 仅关联首个匹配该 ID 的元素
            if ctrl_id and id_map.get(ctrl_id) is ctrl:
                for lbl in label_for_map.get(ctrl_id, ()):
                    if id(lbl) in hidden_tag_ids:
                        continue
                    if _accessible_text(lbl, id_map, exclude_tag_ids={id(ctrl)}):
                        has_label = True
                        break
            if not has_label:
                anc_label = _closest_ancestor(ctrl, "label")
                # HTML5 §4.10.4：带 for 属性（含 for=""）的 <label> 不隐式关联后代，无 for 时仅关联首个可标记后代
                if (
                    anc_label is not None
                    and not anc_label.has_attr("for")
                    and id(anc_label) not in hidden_tag_ids
                    and _first_labelable_descendant(anc_label) is ctrl
                    and _accessible_text(anc_label, id_map, exclude_tag_ids={id(ctrl)})
                ):
                    has_label = True
            if not has_label and (_attr_str(ctrl, "aria-label") or "").strip():
                has_label = True
            if not has_label and _resolve_labelledby(ctrl, id_map):
                has_label = True
            if not has_label and (_attr_str(ctrl, "title") or "").strip():
                has_label = True

            if not has_label:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="1.3.1",
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(ctrl),
                        message=f"表单控件 <{ctrl.name}> 缺少关联的 <label> 或无障碍名称",
                        remediation="使用 <label for='id'> 关联说明文本，或提供非空 aria-label / aria-labelledby",
                    )
                )

    def _check_interactive_names(
        self,
        all_tags: Sequence[Tag],
        id_map: dict[str, Tag],
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 5：交互控件 AccName 1.1 可访问名称校验（按节点身份去重与有序首有效角色）。"""
        rule_id = "wcag-4.1.2-interactive-name"
        seen_ids: set[int] = set()
        interactives: list[Tag] = []
        for tag in all_tags:
            if id(tag) in seen_ids:
                continue
            name = tag.name.lower()
            is_interactive = (
                name == "button" or (name == "a" and tag.has_attr("href")) or _effective_role(tag) in _INTERACTIVE_ROLES
            )
            if is_interactive:
                seen_ids.add(id(tag))
                interactives.append(tag)
        if not interactives:
            return
        applicable.add(rule_id)

        for el in interactives:
            acc_name = (
                _resolve_labelledby(el, id_map)
                or (_attr_str(el, "aria-label") or "").strip()
                or _accessible_text(el, id_map)
                or (_attr_str(el, "title") or "").strip()
            )
            if not acc_name:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="4.1.2",
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(el),
                        message=f"交互元素 <{el.name}> 缺少屏幕阅读器可识别的无障碍名称",
                        remediation="提供可见文本、带非空 alt 的子图片、aria-label 或 aria-labelledby",
                    )
                )

    def _check_heading_order(
        self,
        all_tags: Sequence[Tag],
        id_map: dict[str, Tag],
        hidden_tag_ids: set[int],
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 6：标题结构校验（过滤隐藏与展示角色标题，ACT ffd0e9 名称判定，空标题 ERROR，跳级 WARNING）。"""
        rule_id = "wcag-1.3.1-heading-order"
        headings = [
            t
            for t in all_tags
            if t.name.lower() in ("h1", "h2", "h3", "h4", "h5", "h6")
            and id(t) not in hidden_tag_ids
            and _effective_role(t) not in _PRESENTATION_ROLES
        ]
        if not headings:
            return
        applicable.add(rule_id)
        prev_level: int | None = None
        for heading in headings:
            curr_level = int(heading.name[1])
            heading_name = (
                _resolve_labelledby(heading, id_map)
                or (_attr_str(heading, "aria-label") or "").strip()
                or _accessible_text(heading, id_map)
            )
            if not heading_name:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="1.3.1",
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(heading),
                        message=f"标题元素 <{heading.name}> 无可见可访问文本",
                        remediation="为标题补充有意义的文本内容，或移除空标题元素",
                    )
                )
            elif prev_level is not None and curr_level > prev_level + 1:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="1.3.1",
                        severity=AuditSeverity.WARNING,
                        element=_element_snippet(heading),
                        message=f"标题层级从 <h{prev_level}> 跳级至 <h{curr_level}>",
                        remediation=f"建议按递进顺序使用 <h{prev_level + 1}> 保持文档大纲连贯",
                    )
                )
            prev_level = curr_level

    def _check_table_headers(
        self,
        all_tags: Sequence[Tag],
        tables_with_header: set[int],
        hidden_tag_ids: set[int],
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 7：单遍 O(N) 校验可见非展示数据表格必含直属可见 <th> / columnheader / rowheader。"""
        rule_id = "wcag-1.3.1-table-headers"
        data_tables = [
            t
            for t in all_tags
            if t.name.lower() == "table" and id(t) not in hidden_tag_ids and _effective_role(t) not in _PRESENTATION_ROLES
        ]
        if not data_tables:
            return
        applicable.add(rule_id)

        for table in data_tables:
            if id(table) not in tables_with_header:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="1.3.1",
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(table),
                        message="数据表格缺少直属表头单元格（<th> / columnheader / rowheader）",
                        remediation='为数据表格添加 <th> 表头单元格，纯布局表格请标注 role="presentation"',
                    )
                )

    def _check_focus_outline(
        self,
        all_tags: Sequence[Tag],
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 8：焦点可见性校验（跨 <style> 合成键盘焦点声明流、三维 outline+!important 与复合主体分类）。"""
        rule_id = "wcag-2.4.7-focus-outline"
        style_tags = [t for t in all_tags if t.name.lower() == "style"]
        inline_nodes = [t for t in all_tags if (_attr_str(t, "style") or "").strip()]
        if not style_tags and not inline_nodes:
            return
        applicable.add(rule_id)

        # 跨文档全部 <style> 按全局源码顺序惰性预编译规则块为结合幺半群 _FocusState，复用至步骤 1–3
        # 事件项: (order_idx, kind, base, state, norm_selector, style_snippet)
        events: list[tuple[int, str, str, _FocusState, str, str]] = []
        order_idx = 0
        for style_tag in style_tags:
            style_snippet = _element_snippet(style_tag)
            for prelude, body in _extract_css_rules(style_tag.get_text()):
                compiled_state: _FocusState | None = None
                for raw_sel in _split_selectors(prelude):
                    norm = _normalize_selector(raw_sel)
                    classified = _classify_focus_selector(norm)
                    if not classified:
                        continue
                    if compiled_state is None:
                        compiled_state = _compile_focus_state(_parse_declarations(body), allow_alt_styles=True)
                    for kind, base in classified:
                        events.append((order_idx, kind, base, compiled_state, norm, style_snippet))
                        order_idx += 1

        # 1. 按 base 聚合 :focus-visible 自身状态摘要，检测直接禁用 :focus-visible
        fv_bases_order: list[str] = []
        fv_events_by_base: dict[str, list[tuple[int, _FocusState, str, str]]] = {}
        for ev_ord, kind, base, st, norm, snippet in events:
            if kind == "focus_visible":
                if base not in fv_events_by_base:
                    fv_bases_order.append(base)
                    fv_events_by_base[base] = []
                fv_events_by_base[base].append((ev_ord, st, norm, snippet))

        suppressed_fv_bases: set[str] = set()
        for base in fv_bases_order:
            merged_fv_state = _IDENTITY_FOCUS_STATE
            last_norm = ""
            last_snippet = "<style>"
            for _, st, norm, snippet in fv_events_by_base[base]:
                merged_fv_state = _compose_focus_states(merged_fv_state, st)
                last_norm = norm
                last_snippet = snippet
            suppressed, has_alt, _ = _focus_state_verdict(merged_fv_state, allow_alt_styles=True)
            if suppressed and not has_alt:
                suppressed_fv_bases.add(base)
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="2.4.7",
                        severity=AuditSeverity.ERROR,
                        element=last_snippet,
                        message=f"样式选择器 {last_norm!r} 禁用了 :focus-visible 焦点轮廓且缺少有效替代样式",
                        remediation="保留至少 2px 高对比度 outline 或提供可见的 box-shadow / border 替代轮廓",
                    )
                )

        # 2. 按 base 聚合 :not(:focus-visible) 声明流，仅当同 base 或全局 :focus-visible 被抑制时报错
        not_fv_bases_order: list[str] = []
        not_fv_events_by_base: dict[str, list[tuple[_FocusState, str, str]]] = {}
        for _, kind, base, st, norm, snippet in events:
            if kind == "focus_not_fv":
                if base not in not_fv_events_by_base:
                    not_fv_bases_order.append(base)
                    not_fv_events_by_base[base] = []
                not_fv_events_by_base[base].append((st, norm, snippet))

        for base in not_fv_bases_order:
            merged_not_fv_state = _IDENTITY_FOCUS_STATE
            last_norm = ""
            last_snippet = "<style>"
            for st, norm, snippet in not_fv_events_by_base[base]:
                merged_not_fv_state = _compose_focus_states(merged_not_fv_state, st)
                last_norm = norm
                last_snippet = snippet
            suppressed, has_alt, _ = _focus_state_verdict(merged_not_fv_state, allow_alt_styles=True)
            if suppressed and not has_alt and (base in suppressed_fv_bases or bool(suppressed_fv_bases & _GLOBAL_FOCUS_BASES)):
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="2.4.7",
                        severity=AuditSeverity.ERROR,
                        element=last_snippet,
                        message=f"样式选择器 {last_norm!r} 同时禁用了对应 :focus-visible 焦点轮廓",
                        remediation="在 :focus-visible 中恢复清晰可见的焦点环样式",
                    )
                )

        # 3. 结合幺半群线段树合流（O((E + G) + E log G) 消除 O(B×G) 平方级 CPU DoS）
        focus_bases_order: list[str] = []
        focus_events_by_base: dict[str, list[tuple[int, _FocusState, str, str]]] = {}
        global_fv_ords: list[int] = []
        global_fv_states: list[_FocusState] = []
        for ev_ord, kind, ev_base, st, norm, snippet in events:
            if kind == "focus":
                if ev_base not in focus_events_by_base:
                    focus_bases_order.append(ev_base)
                    focus_events_by_base[ev_base] = []
                focus_events_by_base[ev_base].append((ev_ord, st, norm, snippet))
            elif kind == "focus_visible" and ev_base in _GLOBAL_FOCUS_BASES:
                global_fv_ords.append(ev_ord)
                global_fv_states.append(st)

        global_fv_tree = _FocusStateSegTree(global_fv_states) if global_fv_states else None

        for base in focus_bases_order:
            focus_list = focus_events_by_base[base]
            last_focus_norm = focus_list[-1][2]
            last_focus_snippet = focus_list[-1][3]
            # base == "*" 仅取 focus_events_by_base["*"]，其全局 :focus-visible 全部经线段树开区间合流零重复
            local_stream: list[tuple[int, _FocusState]] = [(ev_ord, st) for ev_ord, st, _, _ in focus_list]
            if base not in _GLOBAL_FOCUS_BASES:
                for ev_ord, st, _, _ in fv_events_by_base.get(base, ()):
                    local_stream.append((ev_ord, st))
                if len(local_stream) > 1:
                    local_stream.sort(key=lambda item: item[0])

            combined_state = _IDENTITY_FOCUS_STATE
            if global_fv_tree is None:
                for _, st in local_stream:
                    combined_state = _compose_focus_states(combined_state, st)
            else:
                prev_ord = -1
                for cur_ord, st in local_stream:
                    lo = bisect_right(global_fv_ords, prev_ord)
                    hi = bisect_left(global_fv_ords, cur_ord)
                    if lo < hi:
                        combined_state = _compose_focus_states(combined_state, global_fv_tree.query(lo, hi))
                    combined_state = _compose_focus_states(combined_state, st)
                    prev_ord = cur_ord
                tail_lo = bisect_right(global_fv_ords, prev_ord)
                if tail_lo < len(global_fv_ords):
                    combined_state = _compose_focus_states(combined_state, global_fv_tree.query(tail_lo, len(global_fv_ords)))

            suppressed, has_alt, _ = _focus_state_verdict(combined_state, allow_alt_styles=True)
            if suppressed and not has_alt:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="2.4.7",
                        severity=AuditSeverity.ERROR,
                        element=last_focus_snippet,
                        message=f"样式选择器 {last_focus_norm!r} 隐藏了键盘焦点轮廓且缺少有效替代或 :focus-visible 恢复",
                        remediation="改用 :focus:not(:focus-visible) 配合 :focus-visible { outline: 2px solid #0958D9; }",
                    )
                )

        # 内联 style 为静态常驻声明，静态 border/background/box-shadow 绝不构成焦点态变化替代
        for node in inline_nodes:
            decls = _parse_declarations(_attr_str(node, "style") or "")
            suppressed, _, _ = _evaluate_focus_declarations(decls, allow_alt_styles=False)
            if suppressed:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion="2.4.7",
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(node),
                        message="内联 style 隐藏了焦点轮廓（静态内联样式无法作为焦点态替代）",
                        remediation="移除内联 outline: none / 0，改由合规焦点环样式表控制",
                    )
                )

    def _check_inline_contrast(
        self,
        all_tags: Sequence[Tag],
        level: WcagLevel,
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 9：内联显式合法十六进制 color + background-color 对比度校验（含 !important 与显式 font-size 优先）。"""
        rule_id = "wcag-1.4.3-inline-contrast"
        criterion = "1.4.6" if level is WcagLevel.AAA else "1.4.3"

        for tag in all_tags:
            raw_style = _attr_str(tag, "style")
            if not raw_style or not raw_style.strip():
                continue
            decls = _parse_declarations(raw_style)
            decl_map: dict[str, str] = {}
            decl_imp: dict[str, bool] = {}
            for prop, val, is_imp in decls:
                if is_imp or not decl_imp.get(prop, False):
                    decl_map[prop] = val
                    decl_imp[prop] = is_imp
            raw_fg = decl_map.get("color")
            raw_bg = decl_map.get("background-color")
            if raw_fg is None or raw_bg is None:
                continue
            fg = _expand_inline_hex(raw_fg)
            bg = _expand_inline_hex(raw_bg)
            if fg is None or bg is None:
                continue

            applicable.add(rule_id)
            target = _detect_inline_contrast_target(tag, decl_map)
            ev = self._wcag.evaluate_contrast(fg, bg, target)
            passed_target = ev.passes_aaa if level is WcagLevel.AAA else ev.passes_aa
            required = ev.required_aaa_ratio if level is WcagLevel.AAA else ev.required_aa_ratio
            if not passed_target:
                issues.append(
                    HtmlAuditIssue(
                        rule_id=rule_id,
                        wcag_criterion=criterion,
                        severity=AuditSeverity.ERROR,
                        element=_element_snippet(tag),
                        message=(
                            f"内联色值 {fg} / {bg} 对比度为 {ev.ratio}:1，"
                            f"低于 WCAG 2.1 {level.value}（{target.value}）要求 {required}:1"
                        ),
                        remediation="调整前景或背景色使其对比度达到对应 WCAG 等级要求（可参照设计令牌目录）",
                    )
                )

    def _check_skip_link(
        self,
        all_tags: Sequence[Tag],
        id_map: dict[str, Tag],
        doc_order: dict[int, int],
        hidden_tag_ids: set[int],
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 10：同时存在 <nav> 与 <main> 时校验确定性四条件 skip-link（排除 aria-hidden 链接与非法空白片段）。"""
        rule_id = "wcag-2.4.1-skip-link"
        first_nav = next((t for t in all_tags if t.name.lower() == "nav"), None)
        first_main = next((t for t in all_tags if t.name.lower() == "main"), None)
        if first_nav is None or first_main is None:
            return
        applicable.add(rule_id)

        nav_idx = doc_order[id(first_nav)]
        main_idx = doc_order[id(first_main)]
        all_links = [t for t in all_tags if t.name.lower() == "a" and t.has_attr("href")]
        top_three_ids = {id(link) for link in all_links[:3]}

        has_valid_skip = False
        for link in all_links:
            if id(link) in hidden_tag_ids:
                continue
            link_idx = doc_order[id(link)]
            if not (link_idx < main_idx and (link_idx < nav_idx or id(link) in top_three_ids)):
                continue
            href = (_attr_str(link, "href") or "").strip()
            if not href.startswith("#"):
                continue
            target_id = href[1:]
            if not target_id or any(ch.isspace() for ch in target_id):
                continue
            target = id_map.get(target_id)
            if target is None or not _is_same_or_descendant(target, first_main):
                continue
            acc_name = (
                _resolve_labelledby(link, id_map)
                or (_attr_str(link, "aria-label") or "").strip()
                or _accessible_text(link, id_map)
            )
            if acc_name:
                has_valid_skip = True
                break

        if not has_valid_skip:
            issues.append(
                HtmlAuditIssue(
                    rule_id=rule_id,
                    wcag_criterion="2.4.1",
                    severity=AuditSeverity.ERROR,
                    element=_element_snippet(first_main),
                    message="页面同时包含 <nav> 与 <main> 但缺少有效的跳至主内容（Skip Link）锚点",
                    remediation='在导航前添加 <a href="#main-content">跳至主内容</a> 并为 <main> 设置对应 id',
                )
            )


__all__ = ["BeautifulSoupHtmlAccessibilityAuditor"]
