"""领域层注入检测基础端口模块（v1.0.0 — 高置信注入特征检测）

检测器只对已解码的目标串做匹配；编码变体的解码由接口层适配器在构造检视目标时完成。
实现类为正则引擎，也可替换为其他同类技术的实现（R3）。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.domain.value_objects.api_security_result import InjectionDetectionResult


@runtime_checkable
class InjectionDetectorPort(Protocol):
    """高置信注入特征检测器抽象端口."""

    async def inspect(self, targets: tuple[str, ...]) -> InjectionDetectionResult:
        """对每个目标串匹配高置信注入特征，首个命中即返回

        Args:
            targets: 已解码的检视目标（路径、查询串形态、请求头的值等）

        Returns:
            未命中时 detected=False；命中时 detected=True、injection_type 取
            sql / xss / command / path_traversal 之一、rule 为具体特征标识（如 sql/time_based）、
            severity="high"、original_input 为以命中起点为锚的证据片段（自其前至多 64 字符处起、至多 200 字符，
            必含命中起点；命中不超过 200 字符时含完整命中）、
            sanitized_input 为空（检出即拒，不做清洗放行）
        """
        ...
