"""AC-6 领域事件契约：53 个事件全量注册、规范化往返幂等与容器元素类型化还原（Story 7-6 — W-11）。

合成样本事件**只在测试函数体内定义**并在 ``finally`` 从 ``DomainEvent._registry`` 弹出（防污染 ``len == 53``
与 xdist 同 worker）；真实事件 ``HeartbeatTriggered.todo_items: Sequence[str]`` 实证容器退化。

Author: SISYS Team
"""

from __future__ import annotations

import ast
import enum
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional, cast

import pytest
import yaml

# ``from src.domain.events import ...`` 即触发包级 ``__init__`` 导入（被测的注册行为本身）
from src.domain.events import DomainEvent
from src.domain.events.enums import IsolationLevel


class _ContractLevel(enum.Enum):
    """合成样本事件的元素枚举（须定义在模块顶层——``get_type_hints`` 以模块 globals 解析注解）。"""

    LOW = "low"
    HIGH = "high"


_REPO_ROOT = Path(__file__).resolve().parents[2]
_EVENTS_DIR = _REPO_ROOT / "src" / "domain" / "events"
_CHANNELS_YAML = _REPO_ROOT / "configs" / "event_channels.yaml"
_FROZEN_EVENT_COUNT = 53
_FROZEN_CHANNEL_COUNT = 56

pytestmark = pytest.mark.xdist_group("api-contract-events")


def test_package_import_registers_all_events() -> None:
    """W-11：包级导入后注册表恰 53 且 6 个原漏注册事件在列。"""
    assert len(DomainEvent._registry) == _FROZEN_EVENT_COUNT, sorted(set(_all_event_classes()) - set(DomainEvent._registry))
    for event_type in (
        "SagaStatusChanged",
        "SandboxSessionStarted",
        "SandboxSessionTerminated",
        "SandboxExecutionFailed",
        "ToolChainExecuted",
        "ToolSchemaValidationFailed",
    ):
        assert event_type in DomainEvent._registry, event_type
        assert DomainEvent._registry[event_type].__name__ == event_type


def _declared_event_type(statement: ast.AnnAssign) -> str | None:
    """读取 ``event_type`` 声明的字面量（``"X"`` 或 ``field(default="X", init=False)`` 两种形态）。"""
    value = statement.value
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    if isinstance(value, ast.Call):
        for keyword in value.keywords:
            if keyword.arg == "default" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                return keyword.value.value
    return None


def _all_event_classes() -> set[str]:
    """静态扫描 ``src/domain/events/`` 下全部直接继承 ``DomainEvent`` 的类声明的 ``event_type`` 字面量集合。"""
    names: set[str] = set()
    for py_file in sorted(_EVENTS_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = [ast.unparse(base) for base in node.bases]
            if "DomainEvent" not in bases:
                continue
            for statement in node.body:
                if (
                    isinstance(statement, ast.AnnAssign)
                    and isinstance(statement.target, ast.Name)
                    and statement.target.id == "event_type"
                ):
                    literal = _declared_event_type(statement)
                    if literal is not None:
                        names.add(literal)
    return names


def _sample(event_cls: type[DomainEvent]) -> DomainEvent:
    """为 14 个零参不可构造事件提供合法构造参数，其余零参构造。"""
    _agent_id = uuid.uuid4()
    factories: dict[str, dict[str, Any]] = {
        "AgentDecided": {"agent_id": _agent_id},
        "AgentInstantiated": {"agent_id": _agent_id, "role": "CEO", "name": "ceo-1", "config_version": "1.0.0"},
        "AgentProfileLoaded": {"agent_id": _agent_id, "role": "CEO", "startup_context_tokens": 10, "active_skill_count": 1},
        "BlmStageCompleted": {"plan_id": "plan-1", "agent_id": _agent_id, "stage": "market_insight_trend"},
        "DriftDetected": {
            "metric_name": "m",
            "drift_direction": "up",
            "drift_level": "warning",
            "cusum_high": 0.0,
            "cusum_low": 0.0,
            "baseline_mean": 0.0,
            "baseline_std": 1.0,
            "observed_value": 1.0,
            "sample_count": 1,
        },
        "IsolationLevelSwitched": {
            "agent_id": _agent_id,
            "previous_level": IsolationLevel.L4_HARD,
            "target_level": IsolationLevel.L2_COLLAB,
            "trigger_reason": "契约",
        },
        "PlanningStarted": {"plan_id": "plan-1", "agent_id": _agent_id},
        "RAGIndexed": {"document_id": uuid.uuid4()},
        "ReportGenerated": {"report_id": uuid.uuid4()},
        "WorkflowSubmitted": {"flow_run_id": uuid.uuid4()},
        "AuditEvent": {"actor": "tester", "action_type": "contract:probe"},
        "DataSourceFetchFailed": {"source_name": "probe"},
        "DataSourceFetched": {"source_name": "probe"},
        "SagaStatusChanged": {"saga_id": uuid.uuid4(), "saga_type": "contract", "new_status": "PENDING"},
    }
    kwargs = factories.get(event_cls.__name__, {})
    return event_cls(**kwargs)


def test_every_registered_event_roundtrips_idempotently() -> None:
    """53 个事件逐一 ``to_dict(from_dict(d)) == d`` 且 ``event_type == 类名``、dataclass frozen、SemVer 合规。"""
    for event_type, event_cls in sorted(DomainEvent._registry.items()):
        assert event_type == event_cls.__name__, (event_type, event_cls.__name__)
        assert getattr(event_cls, "__dataclass_params__").frozen
        event = _sample(event_cls)
        assert event.event_type == event_type
        assert isinstance(event.schema_version, str) and event.schema_version.count(".") == 2
        data = event.to_dict()
        restored = DomainEvent.from_dict(data)
        assert restored.event_type == event_type
        assert restored.to_dict() == data, event_type


def test_heartbeat_sequence_restored_as_tuple() -> None:
    """真实事件 ``HeartbeatTriggered.todo_items: Sequence[str]`` 往返还原为不可变 ``tuple``。"""
    from src.domain.events import HeartbeatTriggered

    event = HeartbeatTriggered(todo_items=("a", "b"))
    restored = DomainEvent.from_dict(event.to_dict())
    assert isinstance(restored, HeartbeatTriggered)
    assert isinstance(restored.todo_items, tuple)
    assert restored.todo_items == ("a", "b")


class TestContainerTypedRestoration:
    """函数体内动态合成事件：list[UUID] / dict[str, Enum] / tuple[UUID, Enum] / Optional[容器] 与 str 边界。"""

    def test_typed_containers(self) -> None:
        """合成事件（``finally`` 弹出注册表）实证元素按注解精确还原。"""
        key = "ContractSyntheticContainerEvent"
        uid = uuid.uuid4()

        @dataclass(frozen=True)
        class _Synthetic(DomainEvent):
            event_type: str = field(default=key, init=False)
            ids: list[uuid.UUID] = field(default_factory=list)
            mapping: dict[str, _ContractLevel] = field(default_factory=dict)
            pair: tuple[uuid.UUID, _ContractLevel] | None = None
            maybe_ids: Optional[list[uuid.UUID]] = None
            name: str = ""

        try:
            assert key in DomainEvent._registry
            # 子类专属字段位于 wire 报文的 ``payload`` 下（与 ``to_dict`` 形态一致）
            data: dict[str, Any] = {
                "event_id": str(uuid.uuid4()),
                "event_type": key,
                "timestamp": datetime.now(UTC).isoformat(),
                "payload": {
                    "ids": [str(uid)],
                    "mapping": {"a": "high"},
                    "pair": [str(uid), "low"],
                    "maybe_ids": [str(uid)],
                    "name": "plain",
                },
            }
            restored = cast(Any, DomainEvent.from_dict(data))
            assert restored.ids == [uid] and type(restored.ids) is list
            assert restored.mapping == {"a": _ContractLevel.HIGH}
            assert restored.pair == (uid, _ContractLevel.LOW) and type(restored.pair) is tuple
            assert restored.maybe_ids == [uid]
            assert restored.name == "plain"
            data["payload"]["maybe_ids"] = None
            assert cast(Any, DomainEvent.from_dict(data)).maybe_ids is None
        finally:
            DomainEvent._registry.pop(key, None)

    def test_sequence_parameter_rejects_bare_str(self) -> None:
        """``Sequence[str]`` 字段传入裸 ``str`` 不被当作字符序列拆分（原样保留）。"""
        key = "ContractSyntheticSequenceEvent"

        @dataclass(frozen=True)
        class _Synthetic(DomainEvent):
            event_type: str = field(default=key, init=False)
            items: Sequence[str] = field(default_factory=tuple)

        try:
            restored = cast(
                Any,
                DomainEvent.from_dict(
                    {
                        "event_id": str(uuid.uuid4()),
                        "event_type": key,
                        "timestamp": datetime.now(UTC).isoformat(),
                        "payload": {"items": "abc"},
                    },
                ),
            )
            assert isinstance(restored.items, str)
            assert restored.items == "abc"
        finally:
            DomainEvent._registry.pop(key, None)


def test_channel_double_registration_fifty_six_keys() -> None:
    """``configs/event_channels.yaml['event_channels']`` 与 ``ChannelRouter.DEFAULT_MAPPINGS`` 恒 56 键且键值全等；零漏登。"""
    from src.infrastructure.messaging.channel_router import ChannelRouter

    raw = yaml.safe_load(_CHANNELS_YAML.read_text(encoding="utf-8"))
    yaml_events = raw["event_channels"]
    assert len(yaml_events) == _FROZEN_CHANNEL_COUNT
    assert len(ChannelRouter.DEFAULT_MAPPINGS) == _FROZEN_CHANNEL_COUNT
    assert set(yaml_events) == set(ChannelRouter.DEFAULT_MAPPINGS)
    for event_type, mapping in ChannelRouter.DEFAULT_MAPPINGS.items():
        declared = yaml_events[event_type]
        # 可靠通道（RabbitMQ）独占的事件无 redis_channel 键（Mapping.redis_channel 为 None）
        assert declared.get("redis_channel") == mapping.redis_channel, event_type
        assert declared.get("rabbitmq_routing_key") == mapping.rabbitmq_routing_key, event_type
        assert declared["delivery_mode"] == mapping.delivery_mode.value, event_type
        assert declared["description"] == mapping.description, event_type
    for event_type in DomainEvent._registry:
        assert event_type in ChannelRouter.DEFAULT_MAPPINGS, event_type


def test_domain_events_zero_sap_references_and_stdlib_only() -> None:
    """``src/domain/events/`` AST import 扫描零 pydantic/sqlalchemy/第三方导入；全文零 ``sap`` 字串。"""
    for py_file in _EVENTS_DIR.glob("*.py"):
        source = py_file.read_text(encoding="utf-8")
        assert "sap" not in source.lower(), py_file
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root in sys.stdlib_module_names or root == "src", (py_file, alias.name)
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root in sys.stdlib_module_names or root == "src" or node.level > 0, (py_file, node.module)
