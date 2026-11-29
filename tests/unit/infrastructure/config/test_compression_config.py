"""上下文压缩 LLM 预算配置（CompressionConfig）单元测试——7-2-DF12① 可配置化回归锁.

原实现把摘要调用的产出预算与超时写死为领域常量（4400/120），全部压缩消费方的成本与时延
上限只能改代码才能调整；现由装配侧经环境变量注入，缺省保持原值。
"""

from __future__ import annotations

import os
from typing import Any, cast
from unittest.mock import patch

import pytest

from src.domain.exceptions import ConfigurationError
from src.domain.services.context_compressor import DEFAULT_LLM_MAX_TOKENS, DEFAULT_LLM_TIMEOUT
from src.infrastructure.config.compression import CompressionConfig


class TestCompressionConfig:
    """CompressionConfig 单元测试."""

    def test_defaults_are_the_domain_defaults(self) -> None:
        """未设置环境变量时取领域缺省值——装配缺省行为与原硬编码一致."""
        with patch.dict(os.environ, {}, clear=True):
            config = CompressionConfig.from_env()
        assert (config.llm_max_tokens, config.llm_timeout) == (DEFAULT_LLM_MAX_TOKENS, DEFAULT_LLM_TIMEOUT)
        assert (DEFAULT_LLM_MAX_TOKENS, DEFAULT_LLM_TIMEOUT) == (4400, 120.0)

    def test_env_override(self) -> None:
        """环境变量覆盖生效."""
        with patch.dict(
            os.environ,
            {
                "COMPRESSION_LLM_MAX_TOKENS": "8192",
                "COMPRESSION_LLM_RECOMPRESS_MAX_TOKENS": "2000",
                "COMPRESSION_LLM_TIMEOUT": "30.5",
            },
            clear=True,
        ):
            config = CompressionConfig.from_env()
        assert (config.llm_max_tokens, config.llm_timeout) == (8192, 30.5)
        assert config.llm_recompress_max_tokens == 2000

    @pytest.mark.parametrize(
        ("env", "fragment"),
        [
            ({"COMPRESSION_LLM_MAX_TOKENS": "abc"}, "COMPRESSION_LLM_MAX_TOKENS"),
            ({"COMPRESSION_LLM_TIMEOUT": "soon"}, "COMPRESSION_LLM_TIMEOUT"),
            ({"COMPRESSION_LLM_MAX_TOKENS": "0"}, "正数"),
            ({"COMPRESSION_LLM_TIMEOUT": "-1"}, "正数"),
            ({"COMPRESSION_LLM_RECOMPRESS_MAX_TOKENS": "-5"}, "正数"),
        ],
        ids=[
            "max-tokens-unparsable",
            "timeout-unparsable",
            "max-tokens-zero",
            "timeout-negative",
            "recompress-max-tokens-negative",
        ],
    )
    def test_invalid_env_raises_configuration_error(self, env: dict[str, str], fragment: str) -> None:
        """无法解析或不为正数的取值 fail-loud——不静默回落默认（预算错配会让压缩链整体失败或超支）."""
        with patch.dict(os.environ, env, clear=True), pytest.raises(ConfigurationError) as exc_info:
            CompressionConfig.from_env()
        assert fragment in str(exc_info.value.message)

    def test_frozen(self) -> None:
        """配置为不可变对象."""
        config = CompressionConfig()
        with pytest.raises(AttributeError):
            cast(Any, config).llm_max_tokens = 1


class TestContextCompressorWiring:
    """组合根装配级锁：环境配置经组合根注入领域压缩器."""

    def test_composition_root_injects_configured_budget(self) -> None:
        """经组合根解析的 context_compressor 携带环境配置的预算（先清 SCOPED 缓存——同 worker 前序
        用例可能留下未带覆盖值的实例）."""
        from src.domain.ports.resolver import get_resolver, resolve
        from src.entrypoints.main_cli import _ensure_bootstrapped

        _ensure_bootstrapped()
        resolver = get_resolver()
        resolver.clear_scoped()
        try:
            with patch.dict(
                os.environ,
                {
                    "COMPRESSION_LLM_MAX_TOKENS": "1234",
                    "COMPRESSION_LLM_RECOMPRESS_MAX_TOKENS": "900",
                    "COMPRESSION_LLM_TIMEOUT": "7.5",
                },
            ):
                compressor = resolve("context_compressor")
            assert (compressor._llm_max_tokens, compressor._llm_timeout) == (1234, 7.5)
            assert compressor._llm_recompress_max_tokens == 900
        finally:
            resolver.clear_scoped()
