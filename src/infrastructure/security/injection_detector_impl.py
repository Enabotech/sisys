"""基础设施层正则注入检测器（Story 7-3 — InjectionDetectorPort 实现）

高置信特征集：只认几乎没有良性解释的形态，以零误报为先（检出即拒，误报即把合法请求挡在门外）。

线性复杂度纪律——检测在限流与认证之前、同步占用事件循环，超线性回溯即未认证的拒绝服务面：
- 相邻的量词只落在互斥的字符集上；重复次数有界，或以互斥字符为界。SQL 恒真式的两个操作数是不含空白的
  有界多词元（词元之间只隔 1~8 个空白、至多 4 个词元）——含空白的无界操作数与紧随其后的空白量词重叠，
  对「' or 」重复是二次回溯
- 脚本标签的可选斜杠与其前的空白并进同一分组——两个独立的空白量词经可选元素相邻同样会重叠
- **新增或修改特征必补对抗形态**（``tests/unit/infrastructure/security/test_injection_detector.py`` 的线性锁：
  每条特征同时覆盖「单元重复」与「单起点长填充」，覆盖断言把语料绑定到特征清单）

证据口径：``original_input`` 是以命中起点为锚的片段——自其前至多 64 字符处起、至多 200 字符，必含命中起点；
命中不超过 200 字符时上文让位、完整命中入窗（命中更长则无上文、只含其开头）。
``rule`` 细化到具体特征（类内多条特征可辨识）——二者只进拒绝日志，不进响应。

编码变体（查询串按表单规则、至多两层）的解码由接口层适配器在构造检视目标时完成，本检测器只做匹配。
"""

from __future__ import annotations

import re

from src.domain.ports.injection_detector import InjectionDetectorPort
from src.domain.value_objects.api_security_result import InjectionDetectionResult

_EVIDENCE_LIMIT = 200
_EVIDENCE_CONTEXT_CHARS = 64
_COMMAND_SUBSTITUTION_BODY_LIMIT = 256

# SQL 恒真式的操作数：不含空白的词元 + 至多 3 个「1~8 个空白分隔的词元」（相邻字面量拼接形态的操作数含空白）
_SQL_OPERAND = r"[\w'\"]+(?:\s{1,8}[\w'\"]+){0,3}"

_SQL_TAUTOLOGY = re.compile(r"'\s*(?:or|and)\s+" + _SQL_OPERAND + r"\s*=\s*" + _SQL_OPERAND, re.IGNORECASE)
_SQL_UNION_SELECT = re.compile(r"\bunion\s+(?:all\s+)?select\b", re.IGNORECASE)
_SQL_STACKED_STATEMENT = re.compile(
    r";\s*(?:drop\s+table|delete\s+from|insert\s+into|truncate\s+table|update\s+\w+\s+set)\b", re.IGNORECASE
)
# 时间基：sleep 须以单个数值（可带引号与小数）为完整实参，benchmark 须是「数值 + 逗号」的双参形态——
# 「benchmark (2026)」「benchmark(5 家企业)」「sleep (rem)」是业务与自然语言用词，不是攻击形态
_SQL_TIME_BASED = re.compile(r"\b(?:pg_)?sleep\(\s*['\"]?\d+(?:\.\d+)?['\"]?\s*\)|\bbenchmark\(\s*\d+\s*,", re.IGNORECASE)
_SQL_WAITFOR_DELAY = re.compile(r"\bwaitfor\s+delay\b", re.IGNORECASE)

_XSS_SCRIPT_TAG = re.compile(r"<(?:\s*/)?\s*script\b", re.IGNORECASE)
_XSS_EVENT_HANDLER = re.compile(r"\bon(?:error|load|click|mouseover|focus|blur|submit|change|abort|unload)\s*=", re.IGNORECASE)
_XSS_JAVASCRIPT_URI = re.compile(r"\bjavascript\s*:", re.IGNORECASE)

_COMMAND_SUBSTITUTION = re.compile(r"\$\([^)]{0,%d}\)" % _COMMAND_SUBSTITUTION_BODY_LIMIT)

_PATH_TRAVERSAL_DOTDOT = re.compile(r"\.\./|\.\.\\")


class RegexInjectionDetector(InjectionDetectorPort):
    """正则注入检测器（InjectionDetectorPort 实现）

    特征集为类常量、逐条可辨识：``FEATURES`` 的每项是 ``(特征标识, 类别, 编译后的正则）``，
    四个 ``*_PATTERNS`` 元组按类别给出同一批正则（与 ``FEATURES`` 同源派生，不另维护一份）。
    命令替换只认 $(…)——反引号不是特征（Markdown 行内代码是良性输入）。
    """

    FEATURES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
        ("sql/tautology", "sql", _SQL_TAUTOLOGY),
        ("sql/union_select", "sql", _SQL_UNION_SELECT),
        ("sql/stacked_statement", "sql", _SQL_STACKED_STATEMENT),
        ("sql/time_based", "sql", _SQL_TIME_BASED),
        ("sql/waitfor_delay", "sql", _SQL_WAITFOR_DELAY),
        ("xss/script_tag", "xss", _XSS_SCRIPT_TAG),
        ("xss/event_handler", "xss", _XSS_EVENT_HANDLER),
        ("xss/javascript_uri", "xss", _XSS_JAVASCRIPT_URI),
        ("command/substitution", "command", _COMMAND_SUBSTITUTION),
        ("path_traversal/dotdot", "path_traversal", _PATH_TRAVERSAL_DOTDOT),
    )
    SQL_PATTERNS: tuple[re.Pattern[str], ...] = tuple(pattern for _, category, pattern in FEATURES if category == "sql")
    XSS_PATTERNS: tuple[re.Pattern[str], ...] = tuple(pattern for _, category, pattern in FEATURES if category == "xss")
    COMMAND_PATTERNS: tuple[re.Pattern[str], ...] = tuple(pattern for _, category, pattern in FEATURES if category == "command")
    PATH_TRAVERSAL_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
        pattern for _, category, pattern in FEATURES if category == "path_traversal"
    )

    async def inspect(self, targets: tuple[str, ...]) -> InjectionDetectionResult:
        """对每个目标串匹配高置信特征，首个命中即返回

        Args:
            targets: 已解码的检视目标

        Returns:
            未命中时 detected=False；命中时 detected=True、injection_type 为 sql / xss / command /
            path_traversal 之一、rule 为具体特征标识（如 sql/time_based）、severity="high"、
            original_input 为以命中起点为锚的证据片段（至多 200 字符、必含命中起点；命中不超过 200 字符时
            含完整命中）、sanitized_input 为空
        """
        for target in targets:
            for rule, injection_type, pattern in self.FEATURES:
                match = pattern.search(target)
                if match is None:
                    continue
                # 上文让位于命中本身：命中不超过上限时完整入窗（命中更长则无上文、只含其开头）
                match_length = match.end() - match.start()
                context_chars = min(_EVIDENCE_CONTEXT_CHARS, max(0, _EVIDENCE_LIMIT - match_length))
                window_start = max(0, match.start() - context_chars)
                return InjectionDetectionResult(
                    detected=True,
                    injection_type=injection_type,
                    rule=rule,
                    severity="high",
                    sanitized_input="",
                    original_input=target[window_start : window_start + _EVIDENCE_LIMIT],
                )
        return InjectionDetectionResult()
