"""领域层 API 安全结果值对象

定义 API 安全服务返回的结果类型，用于等保2.0三级接口安全
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimitResult:
    """速率限制检查结果

    Attributes:
        allowed: 请求是否被允许
        remaining: 剩余请求配额
        limit: 请求配额上限
        reset_at: 配额重置时间（ISO 格式）
        retry_after_seconds: 重试等待秒数
    """

    allowed: bool = True
    remaining: int = 0
    limit: int = 100
    reset_at: str = ""
    retry_after_seconds: int = 0


@dataclass(frozen=True)
class InjectionDetectionResult:
    """注入攻击检测结果

    Attributes:
        detected: 是否检测到注入攻击
        injection_type: 注入类别（sql/xss/command/path_traversal/prompt）
        rule: 命中的特征级标识（如 sql/time_based、xss/script_tag——同一类别下的多条特征可辨识；未命中为空串）
        severity: 严重级别
        sanitized_input: 清洗后的输入
        original_input: 命中的证据片段——以命中起点为锚，自其前至多 64 字符处起、至多 200 字符
            （必含命中起点；命中不超过 200 字符时含完整命中；未命中为空串）
    """

    detected: bool = False
    injection_type: str = ""
    rule: str = ""
    severity: str = "medium"
    sanitized_input: str = ""
    original_input: str = ""
