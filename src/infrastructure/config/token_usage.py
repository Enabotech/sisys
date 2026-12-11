"""基础设施层 Token 用量工厂模块

token_usage_ledger 与 llm_usage_recorder 两个端口的注册工厂住本模块
（组合根零私有函数纪律）。
"""

from __future__ import annotations

from typing import Any

from src.infrastructure.monitoring.llm_usage_recorder import LLMUsageRecorder
from src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository import (
    PostgreSQLTokenUsageLedger,
)


def build_token_usage_ledger(resolver: Any) -> PostgreSQLTokenUsageLedger:
    """token_usage_ledger 端口注册工厂（恒注入 session_factory——账本走独立短事务）.

    Args:
        resolver: 端口解析器（spec.impl(resolver=self) 约定）

    Returns:
        绑定组合根 session_factory 的 PostgreSQL 账本仓储
    """
    return PostgreSQLTokenUsageLedger(session_factory=resolver.resolve("session_factory"))


def build_llm_usage_recorder(resolver: Any) -> LLMUsageRecorder:
    """llm_usage_recorder 端口注册工厂.

    云端模型名集合取自 ``UDMRConfig.from_env().cloud_configs`` 各项的 ``model``——
    不以主开关 ``UDMR_ENABLED`` 门控（既有的默认 LLM 配置与价目表都不看它：门控会让
    「实际请求云端、按云端价计费」的调用被标成 local）。停用项在配置解析时已被滤除。
    在工厂内提取原始值注入——记录器不 import 配置对象。

    Args:
        resolver: 端口解析器（spec.impl(resolver=self) 约定）

    Returns:
        装配完成的 LLM 用量记录器
    """
    from src.infrastructure.config.udmr import UDMRConfig

    cloud_models = frozenset(cloud.model for cloud in UDMRConfig.from_env().cloud_configs if cloud.model)
    return LLMUsageRecorder(
        ledger=resolver.resolve("token_usage_ledger"),
        metrics=resolver.resolve("metrics"),
        cost_calculator=resolver.resolve("cost_calculator"),
        cloud_models=cloud_models,
    )
