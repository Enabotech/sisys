"""基础设施层正则注入检测器（Story 7-3 — InjectionDetectorPort 实现）

高置信特征集：只认几乎没有良性解释的形态，以零误报为先（检出即拒，误报即把合法请求挡在门外）。
每条特征都不含嵌套量词——无界 `[^)]*` 对「$(` 重复」的对抗串是二次复杂度，命令替换内容因此设界。

编码变体（查询串按表单规则、至多两层）的解码由接口层适配器在构造检视目标时完成，本检测器只做匹配。
"""

from __future__ import annotations

import re

from src.domain.ports.injection_detector import InjectionDetectorPort
from src.domain.value_objects.api_security_result import InjectionDetectionResult

_EVIDENCE_LIMIT = 200
_COMMAND_SUBSTITUTION_BODY_LIMIT = 256

_SQL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"'\s*(?:or|and)\s+[\w'\"\s]+\s*=\s*[\w'\"]+", re.IGNORECASE),
    re.compile(r"\bunion\s+(?:all\s+)?select\b", re.IGNORECASE),
    re.compile(r";\s*(?:drop\s+table|delete\s+from|insert\s+into|truncate\s+table|update\s+\w+\s+set)\b", re.IGNORECASE),
    re.compile(r"\b(?:sleep|benchmark|pg_sleep)\s*\(", re.IGNORECASE),
    re.compile(r"\bwaitfor\s+delay\b", re.IGNORECASE),
)

_XSS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"<\s*/?\s*script\b", re.IGNORECASE),
    re.compile(r"\bon(?:error|load|click|mouseover|focus|blur|submit|change|abort|unload)\s*=", re.IGNORECASE),
    re.compile(r"\bjavascript\s*:", re.IGNORECASE),
)

_COMMAND_PATTERNS: tuple[re.Pattern[str], ...] = (re.compile(r"\$\([^)]{0,%d}\)" % _COMMAND_SUBSTITUTION_BODY_LIMIT),)

_PATH_TRAVERSAL_PATTERNS: tuple[re.Pattern[str], ...] = (re.compile(r"\.\./|\.\.\\"),)


class RegexInjectionDetector(InjectionDetectorPort):
    """正则注入检测器（InjectionDetectorPort 实现）

    特征集为类常量、逐类可辨识；命令替换只认 $(…)——反引号不是特征（Markdown 行内代码是良性输入）。
    """

    SQL_PATTERNS = _SQL_PATTERNS
    XSS_PATTERNS = _XSS_PATTERNS
    COMMAND_PATTERNS = _COMMAND_PATTERNS
    PATH_TRAVERSAL_PATTERNS = _PATH_TRAVERSAL_PATTERNS

    FEATURES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
        ("sql", _SQL_PATTERNS),
        ("xss", _XSS_PATTERNS),
        ("command", _COMMAND_PATTERNS),
        ("path_traversal", _PATH_TRAVERSAL_PATTERNS),
    )

    async def inspect(self, targets: tuple[str, ...]) -> InjectionDetectionResult:
        """对每个目标串匹配高置信特征，首个命中即返回

        Args:
            targets: 已解码的检视目标

        Returns:
            未命中时 detected=False；命中时 detected=True、injection_type 为 sql / xss / command /
            path_traversal 之一、severity="high"、original_input 截断至 200 字符、sanitized_input 为空
        """
        for target in targets:
            for injection_type, patterns in self.FEATURES:
                if any(pattern.search(target) for pattern in patterns):
                    return InjectionDetectionResult(
                        detected=True,
                        injection_type=injection_type,
                        severity="high",
                        sanitized_input="",
                        original_input=target[:_EVIDENCE_LIMIT],
                    )
        return InjectionDetectionResult()
