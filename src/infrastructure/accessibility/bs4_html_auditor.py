"""基础设施层 BeautifulSoup4 WCAG 2.1 AA HTML 静态无障碍审计适配器（R3）。

严格遵守：
- 仅导入 ``bs4`` 并以字符串 ``"lxml"`` 指定解析器（严禁直接 ``import lxml``）；
- 遵循 W3C WCAG 2.1 H67 / ACT Rule 23a2a8 & ffd0e9 / WAI-ARIA 1.2 / AccName 1.1 / CSS Syntax L3 / EARL 三态口径；
- 单遍迭代前序 DFS 预建 ``all_tags``/``id_map``/``label_for_map``/``doc_order``/``hidden_tag_ids``/``tables_with_header``；
- 规则 8 使用严格单遍 O(N) 三态块栈状态机与括号/引号/注释感知声明切分器，防范 O(N²) CPU DoS；
- 开标签摘要按剩余预算提前截断 ``tag.attrs`` 并限长 ``MAX_AUDIT_ELEMENT_SNIPPET_CHARS``。

Author: SISYS Team
"""

from __future__ import annotations

import re
from collections.abc import Sequence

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

# 规则 1/2 单遍非 ReDoS 剥离正则：同步剥除 HTML 注释与 <script>/<style>/<textarea> 内容防互吞与误报
_RAW_STRIP_RE = re.compile(
    r"<!--[\s\S]*?(?:-->|$)|<(script|style|textarea)(?=[\s>/])[^<>]*>[\s\S]*?(?:</\1\s*>|$)",
    re.IGNORECASE,
)
_RAW_HTML_TAG_RE = re.compile(r"<html(?:\s|>|/)", re.IGNORECASE)
_RAW_HEAD_TAG_RE = re.compile(r"<head(?:\s|>|/)", re.IGNORECASE)
# RFC 5646 BCP 47（支持扩展与私有子标签如 en-x-a / x-custom / zh-Hans-CN-u-ca-chinese，拒尾随孤立单字符）
_BCP47_RE = re.compile(
    r"(?:[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*(?:-[0-9A-WY-Za-wy-z](?:-[A-Za-z0-9]{2,8})+)*"
    r"(?:-[Xx](?:-[A-Za-z0-9]{1,8})+)?|[Xx](?:-[A-Za-z0-9]{1,8})+)"
)
_AT_KEYWORD_RE = re.compile(r"^@[a-z-]+")
_ZERO_LENGTH_TOKEN_RE = re.compile(r"^[+-]?0(?:\.0+)?(?:px|em|rem|pt|pc|in|cm|mm|vw|vh|vmin|vmax|ch|ex|%)?$", re.IGNORECASE)
_LENGTH_TOKEN_RE = re.compile(
    r"^[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:px|em|rem|pt|pc|in|cm|mm|vw|vh|vmin|vmax|ch|ex|%)?$",
    re.IGNORECASE,
)
_HEX_INLINE_RE = re.compile(r"#[0-9A-Fa-f]{3}|#[0-9A-Fa-f]{6}")
_HEX_ALPHA_ZERO_RE = re.compile(r"^#[0-9A-Fa-f]{3}0$|^#[0-9A-Fa-f]{6}00$")
_RGBA_ALPHA_ZERO_RE = re.compile(
    r"^(?:rgba|hsla)\([^)]*[,/]\s*0(?:\.0+)?%?\s*\)$",
    re.IGNORECASE,
)
_FONT_SIZE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*(px|pt)$", re.IGNORECASE)
_IMPORTANT_RE = re.compile(r"\s*!\s*important\s*$", re.IGNORECASE)

# 选择器伪类词边界正则（在等长空白掩码串上匹配，精确切回原选择器）
_FOCUS_NOT_FV_RE = re.compile(
    r":focus(?![a-z0-9_-])\s*:not\(\s*:focus-visible\s*\)"
    r"|:not\(\s*:focus-visible\s*\)\s*:focus(?![a-z0-9_-])"
)
_FOCUS_VISIBLE_RE = re.compile(r":focus-visible(?![a-z0-9_-])")
_FOCUS_ONLY_RE = re.compile(r":focus(?![a-z0-9_-])")

_EXCLUDED_INPUT_TYPES = frozenset({"hidden", "submit", "button", "reset"})
_PRESENTATION_ROLES = frozenset({"presentation", "none"})
_HEADER_ROLES = frozenset({"columnheader", "rowheader"})
_INTERACTIVE_ROLES = frozenset({"button", "link"})
_GROUP_AT_RULES = frozenset({"@media", "@supports", "@layer", "@container", "@document"})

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
_CSS_RESET_KEYWORDS = frozenset({"initial", "inherit", "unset", "revert"})
_ALT_FOCUS_PROPS = frozenset({"box-shadow", "border", "border-color", "background", "background-color", "text-decoration"})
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
    }
)
_GLOBAL_FOCUS_BASES = frozenset({"", "*"})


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
        labelled = _resolve_labelledby(svg_tag, id_map, visited_ids=visited_ids | {id(svg_tag)})
        if labelled:
            return labelled
    title_tag = svg_tag.find("title")
    if isinstance(title_tag, Tag) and not _is_aria_hidden(title_tag):
        svg_title = title_tag.get_text().strip()
        if svg_title:
            return svg_title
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
        if node_id in excluded or node_id in visited_ids or _is_aria_hidden(node):
            continue
        name = node.name.lower()
        if name in ("script", "style", "template"):
            continue
        if name == "img":
            alt = _attr_str(node, "alt")
            if alt is not None and alt.strip():
                parts.append(alt.strip())
            continue
        if name == "svg":
            svg_name = _svg_accessible_name(node, id_map, in_labelledby=in_labelledby, visited_ids=visited_ids)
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


def _parse_declarations(decl_block: str) -> list[tuple[str, str, bool]]:
    """单遍引号/括号/注释感知 CSS 声明切分器，返回 ``(小写属性名, 剥 !important 值, is_important)``。"""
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
        # 顶层首个冒号切分属性名与值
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
    """判断单个 CSS token 是否表示非零长度。"""
    cleaned = token.strip()
    return _LENGTH_TOKEN_RE.fullmatch(cleaned) is not None and _ZERO_LENGTH_TOKEN_RE.fullmatch(cleaned) is None


def _is_transparent_color(token: str) -> bool:
    """判断单个 CSS 颜色 token 是否完全透明（transparent / alpha=0）。"""
    low = token.strip().lower()
    if low == "transparent":
        return True
    if _HEX_ALPHA_ZERO_RE.fullmatch(low) is not None:
        return True
    return _RGBA_ALPHA_ZERO_RE.fullmatch(low) is not None


def _is_valid_alt_value(prop: str, value: str) -> bool:
    """按属性语义与括号深度感知校验替代焦点样式（拒绝多 token 假替代，放行 rgba/currentColor）。"""
    low = value.strip().lower()
    if not low or low in _ALT_VALUE_BLACKLIST or _is_transparent_color(low):
        return False
    if "var(" in low:
        return True

    if prop == "border":
        tokens = _split_top_level(low)
        if not tokens:
            return False
        if any(tok in ("none", "hidden") or _is_zero_length(tok) or _is_transparent_color(tok) for tok in tokens):
            return False
        has_visible_style = any(tok in _BORDER_VISIBLE_STYLES for tok in tokens)
        if not has_visible_style:
            return False
        return True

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

    tokens = _split_top_level(low)
    if not tokens:
        return False
    if any(tok in ("none", "hidden") or _is_transparent_color(tok) for tok in tokens):
        return False
    return not all(tok in _ALT_VALUE_BLACKLIST or _is_zero_length(tok) for tok in tokens)


def _evaluate_focus_declarations(
    decls: Sequence[tuple[str, str, bool]],
    *,
    allow_alt_styles: bool = True,
) -> tuple[bool, bool, bool]:
    """按 CSS Cascade L4 / Basic UI L4 三维追踪 outline 与 !important 优先级。

    Returns:
        ``(outline_suppressed, has_valid_alternative, explicit_visible_outline)`` 三元组。
    """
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
            has_none_style = any(tok in ("none", "hidden") for tok in tokens)
            has_visible_style = any(tok in _OUTLINE_VISIBLE_STYLES for tok in tokens)
            # CSS 简写省略 <outline-style> 时隐式重置为 none（故 outline: 2px / outline: #0958D9 均不可见）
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
            elif low in _OUTLINE_WIDTH_KEYWORDS or _is_nonzero_length(low) or "var(" in low:
                _set_width("visible", is_imp)
        elif prop == "outline-color":
            # 单独设置 outline-color 绝不挽救 outline-style: none 或 outline-width: 0
            if _is_transparent_color(low):
                _set_color("transparent", is_imp)
            elif low not in _CSS_RESET_KEYWORDS:
                _set_color("visible", is_imp)
        elif prop in _ALT_FOCUS_PROPS and allow_alt_styles:
            prev_imp = alt_state[prop][1] if prop in alt_state else False
            if is_imp or not prev_imp:
                alt_state[prop] = (_is_valid_alt_value(prop, val), is_imp)

    outline_suppressed = style_state == "none" or width_state == "zero" or color_state == "transparent"
    explicit_visible_outline = (not outline_suppressed) and (style_state == "visible" or width_state == "visible")
    has_valid_alt = allow_alt_styles and any(valid for valid, _ in alt_state.values())
    return outline_suppressed, has_valid_alt, explicit_visible_outline


def _extract_css_rules(css_text: str) -> list[tuple[str, str]]:
    """严格单遍 O(N) CSS Syntax L3 词法+三态显式块栈（group/opaque/decls），防 O(N²) CPU DoS 并保源序。"""
    n = len(css_text)
    idx = 0
    in_quote: str | None = None
    paren_depth = 0
    bracket_depth = 0
    prelude_chars: list[str] = []
    # 栈帧: [kind, prelude, body_chars, inner_depth]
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
                    if at_head in _GROUP_AT_RULES:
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

    return leaf_rules


def _split_selectors(selector_list: str) -> list[str]:
    """按顶层逗号拆分选择器列表（感知引号、``(...)``、``[...]`` 与反斜杠转义）。"""
    return _split_top_level(selector_list, sep=",")


def _normalize_selector(selector: str) -> str:
    """规范化选择器空白与大小写便于基选择器匹配。"""
    return re.sub(r"\s+", " ", selector.strip()).lower()


def _mask_selector(norm: str) -> str:
    """生成与规范化选择器等长的空白掩码串（掩蔽 ``[...]`` 属性选择器与 ``\\x`` 转义序列）。"""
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
        raw_stripped = _RAW_STRIP_RE.sub("", html)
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

            if current_table_id is not None and (name == "th" or _effective_role(node) in _HEADER_ROLES):
                tables_with_header.add(current_table_id)

            next_table_id = tag_id if name == "table" else current_table_id
            children = list(node.children)
            if children:
                for child in reversed(children):
                    if isinstance(child, Tag):
                        dfs_stack.append((child, is_hidden, next_table_id))

        applicable: set[str] = set()
        issues: list[HtmlAuditIssue] = []

        self._check_html_lang(soup, raw_stripped, applicable, issues)
        self._check_page_title(soup, raw_stripped, applicable, issues)
        self._check_img_alt(all_tags, id_map, hidden_tag_ids, applicable, issues)
        self._check_form_labels(all_tags, id_map, label_for_map, hidden_tag_ids, applicable, issues)
        self._check_interactive_names(all_tags, id_map, applicable, issues)
        self._check_heading_order(all_tags, id_map, applicable, issues)
        self._check_table_headers(all_tags, tables_with_header, applicable, issues)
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
        raw_stripped: str,
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 1：显式 <html> 必须声明合法 RFC 5646 BCP 47 lang 属性。"""
        rule_id = "wcag-3.1.1-html-lang"
        if _RAW_HTML_TAG_RE.search(raw_stripped) is None:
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
        raw_stripped: str,
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 2：显式 <head> 内必须包含非空 <title>。"""
        rule_id = "wcag-2.4.2-page-title"
        if _RAW_HEAD_TAG_RE.search(raw_stripped) is None:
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
            # 步骤 1：首有效角色为 presentation/none 或处于 aria-hidden 祖先链内豁免
            if _effective_role(img) in _PRESENTATION_ROLES or id(img) in hidden_tag_ids:
                continue
            alt = _attr_str(img, "alt")
            title = (_attr_str(img, "title") or "").strip()
            if alt is not None:
                # 步骤 2：alt="" 且含非空 title（违反 H67/F38）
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
                # 步骤 3：纯 alt="" 装饰图合法通过
                if alt == "":
                    continue
                # 步骤 4：非空 alt 通过，纯空白 alt 判 ERROR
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
            # 步骤 5：缺 alt 时回退查 aria-label / aria-labelledby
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
        """规则 4：表单控件可访问标签校验（排除 aria-hidden label 及被包裹控件自身子树）。"""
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
            if ctrl_id:
                for lbl in label_for_map.get(ctrl_id, ()):
                    if id(lbl) in hidden_tag_ids:
                        continue
                    if _accessible_text(lbl, id_map, exclude_tag_ids={id(ctrl)}):
                        has_label = True
                        break
            if not has_label:
                anc_label = _closest_ancestor(ctrl, "label")
                if (
                    anc_label is not None
                    and id(anc_label) not in hidden_tag_ids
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
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 6：标题结构校验（ACT ffd0e9 名称判定，空标题 ERROR，跳级 WARNING 不阻断通过）。"""
        rule_id = "wcag-1.3.1-heading-order"
        headings = [t for t in all_tags if t.name.lower() in ("h1", "h2", "h3", "h4", "h5", "h6")]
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
        applicable: set[str],
        issues: list[HtmlAuditIssue],
    ) -> None:
        """规则 7：单遍 O(N) 校验非展示数据表格必含直属 <th> / columnheader / rowheader。"""
        rule_id = "wcag-1.3.1-table-headers"
        data_tables = [t for t in all_tags if t.name.lower() == "table" and _effective_role(t) not in _PRESENTATION_ROLES]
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
        """规则 8：焦点可见性校验（单遍 O(N) 块栈、三维 outline+!important、等长掩码与三态 focus-visible）。"""
        rule_id = "wcag-2.4.7-focus-outline"
        style_tags = [t for t in all_tags if t.name.lower() == "style"]
        inline_nodes = [t for t in all_tags if (_attr_str(t, "style") or "").strip()]
        if not style_tags and not inline_nodes:
            return
        applicable.add(rule_id)

        for style_tag in style_tags:
            css_text = style_tag.get_text()
            rules = _extract_css_rules(css_text)
            # 按源码顺序三态维护 :focus-visible 基选择器集合（抑制 / 显式恢复 / 无关声明 no-op）
            restored_fv_bases: set[str] = set()
            suppressed_fv_bases: set[str] = set()
            parsed_selectors: list[tuple[str, str, bool, bool]] = []

            for prelude, body in rules:
                decls = _parse_declarations(body)
                suppressed, has_alt, explicit_visible = _evaluate_focus_declarations(decls, allow_alt_styles=True)
                for raw_sel in _split_selectors(prelude):
                    norm = _normalize_selector(raw_sel)
                    masked = _mask_selector(norm)
                    parsed_selectors.append((norm, masked, suppressed, has_alt))
                    # 排除 :focus:not(:focus-visible) / :not(:focus-visible):focus
                    if _FOCUS_NOT_FV_RE.search(masked) is not None:
                        continue
                    fv_match = _FOCUS_VISIBLE_RE.search(masked)
                    if fv_match is not None:
                        base = norm[: fv_match.start()].strip()
                        if suppressed and not has_alt:
                            suppressed_fv_bases.add(base)
                            restored_fv_bases.discard(base)
                        elif explicit_visible or has_alt:
                            restored_fv_bases.add(base)
                            suppressed_fv_bases.discard(base)

            style_snippet = _element_snippet(style_tag)
            for norm, masked, suppressed, has_alt in parsed_selectors:
                if not suppressed or has_alt:
                    continue
                not_fv_match = _FOCUS_NOT_FV_RE.search(masked)
                if not_fv_match is not None:
                    base = norm[: not_fv_match.start()].strip()
                    if base in suppressed_fv_bases or bool(suppressed_fv_bases & _GLOBAL_FOCUS_BASES):
                        issues.append(
                            HtmlAuditIssue(
                                rule_id=rule_id,
                                wcag_criterion="2.4.7",
                                severity=AuditSeverity.ERROR,
                                element=style_snippet,
                                message=f"样式选择器 {norm!r} 同时禁用了对应 :focus-visible 焦点轮廓",
                                remediation="在 :focus-visible 中恢复清晰可见的焦点环样式",
                            )
                        )
                    continue
                fv_match = _FOCUS_VISIBLE_RE.search(masked)
                if fv_match is not None:
                    issues.append(
                        HtmlAuditIssue(
                            rule_id=rule_id,
                            wcag_criterion="2.4.7",
                            severity=AuditSeverity.ERROR,
                            element=style_snippet,
                            message=f"样式选择器 {norm!r} 禁用了 :focus-visible 焦点轮廓且缺少有效替代样式",
                            remediation="保留至少 2px 高对比度 outline 或提供可见的 box-shadow / border 替代轮廓",
                        )
                    )
                    continue
                focus_matches = list(_FOCUS_ONLY_RE.finditer(masked))
                if focus_matches:
                    base = norm[: focus_matches[-1].start()].strip()
                    has_fv_recovery = base in restored_fv_bases or bool(restored_fv_bases & _GLOBAL_FOCUS_BASES)
                    if not has_fv_recovery:
                        issues.append(
                            HtmlAuditIssue(
                                rule_id=rule_id,
                                wcag_criterion="2.4.7",
                                severity=AuditSeverity.ERROR,
                                element=style_snippet,
                                message=f"样式选择器 {norm!r} 隐藏了键盘焦点轮廓且缺少有效替代或 :focus-visible 恢复",
                                remediation=(
                                    "改用 :focus:not(:focus-visible) 配合 :focus-visible { outline: 2px solid #0958D9; }"
                                ),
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
            # 条件 1：位于第一个 <main> 之前，且位于第一个 <nav> 之前或属于文档前 3 个链接
            if not (link_idx < main_idx and (link_idx < nav_idx or id(link) in top_three_ids)):
                continue
            # 条件 2：href="#<id>" 剥 # 后非空且不含任意空白字符（不裁剪 # 后空白）
            href = (_attr_str(link, "href") or "").strip()
            if not href.startswith("#"):
                continue
            target_id = href[1:]
            if not target_id or any(ch.isspace() for ch in target_id):
                continue
            # 条件 3：目标存在于 id_map 且为 <main> 或其后代
            target = id_map.get(target_id)
            if target is None or not _is_same_or_descendant(target, first_main):
                continue
            # 条件 4：链接具有非空可访问名称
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
