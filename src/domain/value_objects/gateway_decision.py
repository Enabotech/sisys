"""领域层网关准入决策值对象模块

网关服务对一次入口请求完成全部准入判定后的产物；仅使用标准库。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.value_objects.api_security_result import RateLimitResult
from src.domain.value_objects.token_payload import TokenPayload


@dataclass(frozen=True)
class GatewayDecision:
    """网关准入决策（不可变值对象）

    Attributes:
        rule_id: 命中的路由规则 ID
        principal: 已认证主体；透传与豁免路由为 None
        rate: 本次判定的限流结果——已认证取用户层结果，未认证取匿名层结果；豁免路由为 None
    """

    rule_id: str
    principal: TokenPayload | None
    rate: RateLimitResult | None
