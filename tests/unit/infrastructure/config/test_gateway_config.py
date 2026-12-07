"""Story 7-3 — API 网关配置（GatewayConfig）单元测试。

覆盖：16 个键的缺省值与逐键覆盖；解析失败（非正数 / 非法整数 / 非法布尔 / 非法 CIDR 含主机位非零 /
可信代理前缀过短）→ ConfigurationError 且消息指明键名；CIDR 列表的空白剥离与空项忽略；上传层与批量层
缺省的边界关系；pytest 进程内各档配额宽松缺省与 REDIS_MAX_CONNECTIONS 强制覆盖的回归锁。
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Generator
from unittest.mock import patch

import pytest

from src.domain.exceptions import ConfigurationError
from src.infrastructure.config.gateway import GatewayConfig
from tests.environments import ROOT, _sync_config_to_environ, get_test_env

_MIB = 1024 * 1024

_RATE_LIMIT_KEYS = (
    "GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE",
    "GATEWAY_RATE_LIMIT_IP_BURST",
    "GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE",
    "GATEWAY_RATE_LIMIT_AUTH_BURST",
    "GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE",
    "GATEWAY_RATE_LIMIT_USER_BURST",
    "GATEWAY_RATE_LIMIT_USER_UPLOAD_REQUESTS_PER_MINUTE",
    "GATEWAY_RATE_LIMIT_USER_UPLOAD_BURST",
)
_POSITIVE_INT_KEYS = (
    *_RATE_LIMIT_KEYS,
    "GATEWAY_MAX_BODY_BYTES",
    "GATEWAY_MAX_BODY_BYTES_UPLOAD",
    "GATEWAY_MAX_BODY_BYTES_BATCH",
    "GATEWAY_MAX_PATH_LENGTH",
)
_BOOL_KEYS = ("GATEWAY_HSTS_ENABLED", "GATEWAY_DOCS_ENABLED")
_LOOSE_QUOTA = "1000000"

_OVERRIDE_ENV = {
    "GATEWAY_RATE_LIMIT_IP_REQUESTS_PER_MINUTE": "1000",
    "GATEWAY_RATE_LIMIT_IP_BURST": "333",
    "GATEWAY_RATE_LIMIT_AUTH_REQUESTS_PER_MINUTE": "44",
    "GATEWAY_RATE_LIMIT_AUTH_BURST": "22",
    "GATEWAY_RATE_LIMIT_USER_REQUESTS_PER_MINUTE": "777",
    "GATEWAY_RATE_LIMIT_USER_BURST": "250",
    "GATEWAY_RATE_LIMIT_USER_UPLOAD_REQUESTS_PER_MINUTE": "2000",
    "GATEWAY_RATE_LIMIT_USER_UPLOAD_BURST": "500",
    "GATEWAY_TRUSTED_PROXIES": "10.0.0.0/8,::1",
    "GATEWAY_METRICS_ALLOWED_NETWORKS": "10.0.0.0/8",
    "GATEWAY_MAX_BODY_BYTES": "4096",
    "GATEWAY_MAX_BODY_BYTES_UPLOAD": "104857600",
    "GATEWAY_MAX_BODY_BYTES_BATCH": "104857600",
    "GATEWAY_MAX_PATH_LENGTH": "1024",
    "GATEWAY_HSTS_ENABLED": "yes",
    "GATEWAY_DOCS_ENABLED": "0",
}


@pytest.fixture(autouse=True)
def _environ_snapshot_restore() -> Generator[None, None, None]:
    """os.environ 全量快照恢复——_sync_config_to_environ 的写入面广，monkeypatch 只恢复它自己写的键."""
    snapshot = dict(os.environ)
    yield
    for key in list(os.environ):
        if key not in snapshot:
            del os.environ[key]
    for key, value in snapshot.items():
        if os.environ.get(key) != value:
            os.environ[key] = value


def _from_env() -> GatewayConfig:
    """以当前环境构造 GatewayConfig."""
    return GatewayConfig.from_env()


def _from_env_with(env: dict[str, str]) -> GatewayConfig:
    """以给定环境（清空其余键）构造 GatewayConfig."""
    with patch.dict(os.environ, env, clear=True):
        return _from_env()


class TestGatewayConfigDefaults:
    """16 个键全部缺省时的取值."""

    def test_all_defaults(self) -> None:
        """配额、可信代理、来源网络、请求体三层上限、路径上限与两个开关的缺省值逐项锁定."""
        config = _from_env_with({})
        assert config.ip_requests_per_minute == 600
        assert config.ip_burst == 200
        assert config.auth_requests_per_minute == 20
        assert config.auth_burst == 10
        assert config.user_requests_per_minute == 300
        assert config.user_burst == 100
        assert config.user_upload_requests_per_minute == 1200
        assert config.user_upload_burst == 400
        assert config.max_body_bytes == 2 * _MIB
        assert config.max_body_bytes_upload == 100 * _MIB + _MIB
        assert config.max_body_bytes_batch == 512 * _MIB
        assert config.max_path_length == 2048
        assert config.hsts_enabled is False
        assert config.docs_enabled is True

    def test_trusted_proxies_default_is_loopback_only(self) -> None:
        """可信代理缺省恰为 127.0.0.0/8,::1——不含任何内网段."""
        config = _from_env_with({})
        assert config.trusted_proxies == (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1"))

    def test_metrics_networks_default(self) -> None:
        """指标端点允许的来源网络缺省含回环与三个私有网段."""
        config = _from_env_with({})
        assert config.metrics_allowed_networks == (
            ipaddress.ip_network("127.0.0.0/8"),
            ipaddress.ip_network("::1"),
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"),
        )

    def test_upload_default_covers_single_upload_threshold_plus_mib(self) -> None:
        """上传层缺省 = SINGLE_UPLOAD_THRESHOLD + 1 MiB 多部分封装开销（105906176）."""
        from src.infrastructure.storage.minio.object_operations import SINGLE_UPLOAD_THRESHOLD

        config = _from_env_with({})
        assert config.max_body_bytes_upload == SINGLE_UPLOAD_THRESHOLD + _MIB
        assert config.max_body_bytes_upload == 105906176

    def test_batch_default_not_less_than_upload_and_at_most_512_mib(self) -> None:
        """批量层缺省不小于上传层，且不超过 512 MiB（与缺省值相等——上界是防回潮守卫）."""
        config = _from_env_with({})
        assert config.max_body_bytes_batch >= config.max_body_bytes_upload
        assert config.max_body_bytes_batch <= 512 * _MIB


class TestGatewayConfigOverrides:
    """逐键覆盖与列表解析口径."""

    def test_every_key_overrides(self) -> None:
        """16 个键全部可被环境变量覆盖."""
        config = _from_env_with(_OVERRIDE_ENV)
        assert config.ip_requests_per_minute == 1000
        assert config.ip_burst == 333
        assert config.auth_requests_per_minute == 44
        assert config.auth_burst == 22
        assert config.user_requests_per_minute == 777
        assert config.user_burst == 250
        assert config.user_upload_requests_per_minute == 2000
        assert config.user_upload_burst == 500
        assert config.trusted_proxies == (ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("::1"))
        assert config.metrics_allowed_networks == (ipaddress.ip_network("10.0.0.0/8"),)
        assert config.max_body_bytes == 4096
        assert config.max_body_bytes_upload == 104857600
        assert config.max_body_bytes_batch == 104857600
        assert config.max_path_length == 1024
        assert config.hsts_enabled is True
        assert config.docs_enabled is False

    @pytest.mark.parametrize("value", ["42", " 42", "42 ", "\t42\n"])
    def test_positive_int_tolerates_surrounding_whitespace(self, value: str) -> None:
        """整数两侧空白容忍."""
        config = _from_env_with({"GATEWAY_MAX_PATH_LENGTH": value})
        assert config.max_path_length == 42

    @pytest.mark.parametrize(
        ("raw", "value"),
        [
            ("true", True),
            ("1", True),
            ("yes", True),
            ("TRUE", True),
            ("Yes", True),
            ("false", False),
            ("0", False),
            ("no", False),
            ("NO", False),
        ],
    )
    def test_boolean_acceptance(self, raw: str, value: bool) -> None:
        """布尔只接受 true/1/yes 与 false/0/no（大小写不敏感）."""
        config = _from_env_with({"GATEWAY_DOCS_ENABLED": raw})
        assert config.docs_enabled is value

    def test_cidr_items_are_stripped_and_empty_items_ignored(self) -> None:
        """CIDR 列表以逗号分隔：每项解析前剥离首尾空白，空项忽略."""
        config = _from_env_with({"GATEWAY_METRICS_ALLOWED_NETWORKS": " 10.0.0.0/8 , ,192.168.0.0/16 , "})
        assert config.metrics_allowed_networks == (ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("192.168.0.0/16"))

    def test_empty_trusted_proxies_means_trust_no_forwarded_header(self) -> None:
        """GATEWAY_TRUSTED_PROXIES 为空串表示不信任任何转发头."""
        config = _from_env_with({"GATEWAY_TRUSTED_PROXIES": ""})
        assert config.trusted_proxies == ()

    def test_trusted_proxies_accepts_ipv6_at_prefix_16(self) -> None:
        """可信代理接受前缀长度恰为 16 的 IPv6 网段."""
        config = _from_env_with({"GATEWAY_TRUSTED_PROXIES": "::/16"})
        assert config.trusted_proxies == (ipaddress.ip_network("::/16"),)


class TestGatewayConfigValidation:
    """解析失败与取值非法 → ConfigurationError（消息指明键名）."""

    @pytest.mark.parametrize("key", _POSITIVE_INT_KEYS)
    @pytest.mark.parametrize("raw", ["0", "-1"])
    def test_non_positive_integer_rejected(self, key: str, raw: str) -> None:
        """正整数键取零或负数即非法."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({key: raw})
        assert exc_info.value.code == "EXCEPTION_101"
        assert key in str(exc_info.value.message)

    @pytest.mark.parametrize("key", _POSITIVE_INT_KEYS)
    @pytest.mark.parametrize("raw", ["1.5", "abc", ""])
    def test_non_integer_rejected(self, key: str, raw: str) -> None:
        """正整数键不接受小数、非数字与空串."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({key: raw})
        assert key in str(exc_info.value.message)

    @pytest.mark.parametrize("key", _BOOL_KEYS)
    @pytest.mark.parametrize("raw", ["maybe", "on", "", "2"])
    def test_non_boolean_rejected(self, key: str, raw: str) -> None:
        """布尔键的其余取值即非法，不静默当作假."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({key: raw})
        assert key in str(exc_info.value.message)

    @pytest.mark.parametrize(
        "raw",
        ["10.0.0.1/24", "not-a-cidr", "10.0.0.0/33", "1.2.3.4/24", "10.0.0.0/8,bad", "10.0.0.0/8,1.2.3.5/24"],
    )
    def test_invalid_cidr_rejected_for_trusted_proxies(self, raw: str) -> None:
        """可信代理列表含非法网段（含主机位非零）即非法——消息指明键名."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({"GATEWAY_TRUSTED_PROXIES": raw})
        assert "GATEWAY_TRUSTED_PROXIES" in str(exc_info.value.message)

    @pytest.mark.parametrize("raw", ["10.0.0.1/8", "nope", "10.0.0.0/8,10.0.0.5/24"])
    def test_invalid_cidr_rejected_for_metrics_networks(self, raw: str) -> None:
        """来源网络列表含非法网段即非法——消息指明键名."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({"GATEWAY_METRICS_ALLOWED_NETWORKS": raw})
        assert "GATEWAY_METRICS_ALLOWED_NETWORKS" in str(exc_info.value.message)

    @pytest.mark.parametrize(
        "raw",
        ["0.0.0.0/0", "0.0.0.0/1, 128.0.0.0/1", "10.0.0.0/7", "10.0.0.0/8, 10.0.0.0/6", "::/0", "::/15", "2001:db8::/10"],
    )
    def test_trusted_proxies_prefix_too_short_rejected(self, raw: str) -> None:
        """可信代理含前缀长度小于 8（IPv4）或 16（IPv6）的网段即非法——等价于无条件采信转发头的写法一并拒绝."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({"GATEWAY_TRUSTED_PROXIES": raw})
        assert "GATEWAY_TRUSTED_PROXIES" in str(exc_info.value.message)

    @pytest.mark.parametrize("raw", ["10.0.0.0/8", "0.0.0.0/0", "::/0"])
    def test_metrics_networks_have_no_prefix_floor(self, raw: str) -> None:
        """来源网络不受前缀长度下限约束（只对可信代理设防）."""
        config = _from_env_with({"GATEWAY_METRICS_ALLOWED_NETWORKS": raw})
        assert config.metrics_allowed_networks == tuple(ipaddress.ip_network(item) for item in raw.split(","))

    @pytest.mark.parametrize("key", ["GATEWAY_TRUSTED_PROXIES", "GATEWAY_METRICS_ALLOWED_NETWORKS"])
    @pytest.mark.parametrize("raw", ["::ffff:10.0.0.0/104", "::ffff:0:0/96", "127.0.0.0/8,::ffff:192.168.0.0/112"])
    def test_ipv4_mapped_cidr_is_rejected(self, key: str, raw: str) -> None:
        """IPv4 映射网段须写成 IPv4 网段——地址在判定前已归一为 IPv4，映射形态的条目永不命中."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({key: raw})
        assert key in str(exc_info.value.message)
        assert "IPv4-mapped" in str(exc_info.value.message)

    def test_error_context_carries_key_and_value(self) -> None:
        """异常上下文携带键名与原始取值，便于运维定位."""
        with pytest.raises(ConfigurationError) as exc_info:
            _from_env_with({"GATEWAY_MAX_BODY_BYTES": "abc"})
        assert exc_info.value.context["key"] == "GATEWAY_MAX_BODY_BYTES"
        assert exc_info.value.context["value"] == "abc"


class TestTestEnvironmentDefaults:
    """pytest 进程内的网关配额宽松缺省与 Redis 连接池上限回归锁."""

    def test_rate_limit_quotas_are_loose_in_pytest_process(self) -> None:
        """八个限流键在 pytest 进程内全部为宽松值 1000000（断言 os.environ 取值）."""
        for key in _RATE_LIMIT_KEYS:
            assert os.environ.get(key) == _LOOSE_QUOTA, key

    def test_gateway_config_quotas_follow_loose_defaults(self) -> None:
        """GatewayConfig.from_env() 的各档配额随之为宽松值（从属断言）."""
        config = _from_env()
        assert config.ip_requests_per_minute == int(_LOOSE_QUOTA)
        assert config.ip_burst == int(_LOOSE_QUOTA)
        assert config.auth_requests_per_minute == int(_LOOSE_QUOTA)
        assert config.auth_burst == int(_LOOSE_QUOTA)
        assert config.user_requests_per_minute == int(_LOOSE_QUOTA)
        assert config.user_burst == int(_LOOSE_QUOTA)
        assert config.user_upload_requests_per_minute == int(_LOOSE_QUOTA)
        assert config.user_upload_burst == int(_LOOSE_QUOTA)

    def test_redis_max_connections_is_forced_to_256(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """根目录 .env 的 20 经 litellm load_dotenv 进入进程环境后，仍被强制覆盖为 256（不是 setdefault）."""
        monkeypatch.setenv("REDIS_MAX_CONNECTIONS", "20")
        _sync_config_to_environ(get_test_env())
        assert os.environ["REDIS_MAX_CONNECTIONS"] == "256"

    def test_root_dotenv_has_no_rate_limit_keys(self) -> None:
        """入库的根目录 .env 不含 GATEWAY_RATE_LIMIT_* 键——否则会绕过 pytest 进程内的宽松缺省."""
        text = (ROOT / ".env").read_text(encoding="utf-8")
        for key in _RATE_LIMIT_KEYS:
            assert f"{key}=" not in text, key
