"""基础设施层上下文压缩配置模块

提供上下文压缩 LLM 调用预算配置（装配侧注入领域压缩器——领域层不读环境变量）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from src.domain.exceptions import ConfigurationError
from src.domain.services.context_compressor import (
    DEFAULT_LLM_MAX_TOKENS,
    DEFAULT_LLM_RECOMPRESS_MAX_TOKENS,
    DEFAULT_LLM_TIMEOUT,
    ContextCompressor,
)

# (环境变量, 配置字段, 解析器)——未设置时取字段缺省值
_ENV_SCHEMA: tuple[tuple[str, str, type], ...] = (
    ("COMPRESSION_LLM_MAX_TOKENS", "llm_max_tokens", int),
    ("COMPRESSION_LLM_RECOMPRESS_MAX_TOKENS", "llm_recompress_max_tokens", int),
    ("COMPRESSION_LLM_TIMEOUT", "llm_timeout", float),
)


@dataclass(frozen=True)
class CompressionConfig:
    """上下文压缩 LLM 调用预算配置

    Attributes:
        llm_max_tokens: 摘要调用的产出预算（思考模型下 reasoning 计入 completion tokens——
            预算过小致产出为空、压缩降级；输出上限低于该值的模型部署须下调）
        llm_recompress_max_tokens: 二次压缩（压缩率不足时的回退路径）的产出预算
        llm_timeout: 摘要调用的超时秒数（全部压缩消费方的时延上限随之变化）
    """

    llm_max_tokens: int = DEFAULT_LLM_MAX_TOKENS
    llm_recompress_max_tokens: int = DEFAULT_LLM_RECOMPRESS_MAX_TOKENS
    llm_timeout: float = DEFAULT_LLM_TIMEOUT

    @classmethod
    def from_env(cls) -> CompressionConfig:
        """从环境变量加载配置（未设置时取字段缺省值）

        Args:
            无（读取 _ENV_SCHEMA 列出的环境变量）

        Returns:
            CompressionConfig 实例

        Raises:
            ConfigurationError: 取值无法解析为数值或不为正数
        """
        values: dict[str, Any] = {}
        for env_name, field_name, parser in _ENV_SCHEMA:
            raw = os.getenv(env_name)
            if raw is None:
                values[field_name] = getattr(cls, field_name)
                continue
            try:
                values[field_name] = parser(raw)
            except ValueError as error:
                raise ConfigurationError(
                    message=f"Invalid compression LLM budget: {env_name}={raw!r}",
                    context={env_name: raw},
                ) from error
            if values[field_name] <= 0:
                raise ConfigurationError(
                    message=f"Compression LLM budget 须为正数: {env_name}={raw!r}",
                    context={env_name: raw},
                )
        return cls(**values)


def build_context_compressor(resolver: Any) -> ContextCompressor:
    """context_compressor 端口注册工厂（组合根装配用）——LLM 预算在构造时取自环境配置.

    Args:
        resolver: 端口解析器

    Returns:
        装配完成的上下文压缩器
    """
    config = CompressionConfig.from_env()
    return ContextCompressor(
        llm_client=resolver.resolve("llm_client"),
        note_taker=resolver.resolve("persistent_note_taker"),
        quality_evaluator=resolver.resolve_optional("compression_quality_evaluator"),
        l1_cache=resolver.resolve_optional("redis_adapter"),
        llm_max_tokens=config.llm_max_tokens,
        llm_recompress_max_tokens=config.llm_recompress_max_tokens,
        llm_timeout=config.llm_timeout,
    )
