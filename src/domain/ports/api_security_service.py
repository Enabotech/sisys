"""领域层 API 安全服务端口模块（v2.0.0 — 网关准入决策）

定义 API 网关对一个入口请求做完整准入判定的抽象接口，遵循六边形架构端口协议。

设计原则：
- evaluate(): 单一入口——路由策略 → 路径规范性 → 请求体上限 → 注入检测 → 匿名层限流
  → 认证 → 用户层限流 → 角色路由，全部通过返回 GatewayDecision，拒绝一律抛领域异常
- 认证以 TokenAuthenticator 回调注入：接口层复用共享认证依赖的闭包，端口不依赖 HTTP 框架
- 实现类以构造注入组合 RateLimiterPort 与 InjectionDetectorPort 两个基础端口（R2）

版本记录：
- v1.0.0：check_rate_limit / validate_api_auth / detect_injection_attack / add_security_headers
  （等保 2.0 三级接口安全四方法；全仓无消费方，注册中心长期为幽灵端口）
- v2.0.0：方法集整体变更为 evaluate——不兼容变更，递增主版本（ContractGate 判定见
  tests/contracts/test_port_contract_api_gateway.py）
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from src.domain.value_objects.gateway_decision import GatewayDecision
from src.domain.value_objects.gateway_request import GatewayRequest
from src.domain.value_objects.token_payload import TokenPayload

TokenAuthenticator = Callable[[str], Awaitable[TokenPayload]]
"""认证回调：接收 Bearer 令牌、返回已认证主体；令牌无效时抛 AuthenticationError."""


@runtime_checkable
class APISecurityServicePort(Protocol):
    """API 安全服务抽象端口（网关准入决策）

    对一个入口请求执行完整的准入判定；阶段顺序是实现契约：
    纯计算的校验与检测先于任何存储往返，匿名层限流先于认证。

    实现类必须遵循此接口契约，确保端口的可替换性。
    """

    async def evaluate(self, request: GatewayRequest, authenticate: TokenAuthenticator) -> GatewayDecision:
        """对一个入口请求做完整准入判定

        Args:
            request: 网关准入判定的输入（方法、路径、客户端地址、请求体声明、检视目标等）
            authenticate: 认证回调——仅当路由策略要求认证时调用，且每个请求至多一次；
                其抛出的领域异常原样上抛（不包装、不吞）

        Returns:
            全部阶段通过后的决策结果（命中规则、已认证主体、限流结果）

        Raises:
            GatewayError: 网关拒绝（限流、路径不规范、请求体超限、注入检出）
            AuthenticationError: 认证失败
            PermissionDeniedError: 角色不足或来源网络不允许
            NotFoundError: 文档开关关闭时的文档路由
            ServiceUnavailableError: 限流存储不可达（fail-closed）
        """
        ...
