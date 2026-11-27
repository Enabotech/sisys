"""RedisConfig 扩展字段测试

验证 retry_on_timeout 和 default_ttl 新字段
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from src.domain.exceptions import ConfigurationError
from src.infrastructure.config.redis import RedisConfig


class TestRedisConfigExtension:
    """RedisConfig 扩展字段测试"""

    def test_retry_on_timeout_default_value(self) -> None:
        """retry_on_timeout 默认值为 True"""
        config = RedisConfig()
        assert config.retry_on_timeout is True

    def test_default_ttl_default_value(self) -> None:
        """default_ttl 默认值为 86400（24 小时）"""
        config = RedisConfig()
        assert config.default_ttl == 86400

    def test_retry_on_timeout_custom_value(self) -> None:
        """retry_on_timeout 可自定义"""
        config = RedisConfig(retry_on_timeout=False)
        assert config.retry_on_timeout is False

    def test_default_ttl_custom_value(self) -> None:
        """default_ttl 可自定义"""
        config = RedisConfig(default_ttl=3600)
        assert config.default_ttl == 3600

    def test_from_env_new_fields(self) -> None:
        """from_env() 支持新环境变量"""
        with patch.dict(
            os.environ,
            {
                "REDIS_RETRY_ON_TIMEOUT": "false",
                "REDIS_DEFAULT_TTL": "7200",
            },
            clear=False,
        ):
            config = RedisConfig.from_env()
            assert config.retry_on_timeout is False
            assert config.default_ttl == 7200

    def test_from_env_backward_compatible(self) -> None:
        """from_env() 向后兼容：新环境变量未设置时使用默认值"""
        env_vars = {
            "REDIS_HOST": "testhost",
            "REDIS_PORT": "6380",
            "REDIS_DB": "1",
            "REDIS_MAX_CONNECTIONS": "20",
            "REDIS_SOCKET_TIMEOUT": "10.0",
        }
        # 清除新环境变量（如果存在）
        for key in ["REDIS_RETRY_ON_TIMEOUT", "REDIS_DEFAULT_TTL"]:
            os.environ.pop(key, None)

        with patch.dict(os.environ, env_vars, clear=False):
            config = RedisConfig.from_env()
            # 已有字段
            assert config.host == "testhost"
            assert config.port == 6380
            assert config.db == 1
            assert config.max_connections == 20
            assert config.socket_timeout == 10.0
            # 新字段使用默认值
            assert config.retry_on_timeout is True
            assert config.default_ttl == 86400

    def test_from_env_invalid_socket_timeout(self) -> None:
        """from_env() 解析无效 socket_timeout 时抛出 ValueError"""
        with patch.dict(
            os.environ,
            {"REDIS_SOCKET_TIMEOUT": "not_a_number"},
            clear=False,
        ):
            with pytest.raises(ConfigurationError, match="Invalid REDIS_SOCKET_TIMEOUT"):
                RedisConfig.from_env()

    def test_from_env_invalid_default_ttl(self) -> None:
        """from_env() 解析无效 default_ttl 时抛出 ValueError"""
        with patch.dict(
            os.environ,
            {"REDIS_DEFAULT_TTL": "not_an_integer"},
            clear=False,
        ):
            with pytest.raises(ConfigurationError, match="Invalid REDIS_DEFAULT_TTL"):
                RedisConfig.from_env()

    def test_from_env_password_none(self) -> None:
        """from_env() 解析空密码返回 None"""
        with patch.dict(
            os.environ,
            {"REDIS_PASSWORD": ""},
            clear=False,
        ):
            config = RedisConfig.from_env()
            assert config.password is None

    def test_from_env_various_retry_on_timeout_values(self) -> None:
        """验证 retry_on_timeout 解析各种真值"""
        for true_val in ("true", "1", "yes"):
            with patch.dict(os.environ, {"REDIS_RETRY_ON_TIMEOUT": true_val}, clear=False):
                config = RedisConfig.from_env()
                assert config.retry_on_timeout is True, f"Failed for {true_val}"

    def test_from_env_retry_on_timeout_false_values(self) -> None:
        """验证 retry_on_timeout 解析各种假值"""
        for false_val in ("false", "0", "no", "anything_else"):
            with patch.dict(os.environ, {"REDIS_RETRY_ON_TIMEOUT": false_val}, clear=False):
                config = RedisConfig.from_env()
                assert config.retry_on_timeout is False, f"Failed for {false_val}"

    def test_max_connections_default_in_sync_with_env_example(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """REDIS_MAX_CONNECTIONS 代码默认值与 .env.example 样例同源（防未登记的生产默认值漂移——
        本地 .env 会注入该变量，须先移除才能触达代码默认值分支）"""
        env_example = Path(__file__).resolve().parents[4] / ".env.example"
        match = re.search(r"^REDIS_MAX_CONNECTIONS=(\d+)\s*$", env_example.read_text(encoding="utf-8"), re.MULTILINE)
        assert match, ".env.example 缺 REDIS_MAX_CONNECTIONS 样例行"
        monkeypatch.delenv("REDIS_MAX_CONNECTIONS", raising=False)
        config = RedisConfig.from_env()
        assert config.max_connections == int(match.group(1)), (
            f"代码默认值 {config.max_connections} 与 .env.example {match.group(1)} 不一致——改默认值须同步样例并登记依据"
        )
