"""AC-4 向后兼容性门禁：基线冻结（SHA-256 锁定）、零破坏性变更、15 类 BREAKING 变异检出（Story 7-6）。

领域引擎 ``OpenApiCompatibilityService`` 与 R2 端口 ``ApiContractServicePort`` 经 ``importlib`` 延迟加载
（Task 0 防死锁写法）；基线文件 ``docs/api/baselines/openapi-v0.1.0.yaml`` 于 Task 7.3 逐字节冻结并锁定哈希。

Author: SISYS Team
"""

from __future__ import annotations

import copy
import hashlib
import importlib
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from src.domain.ports.registry import _global_registry

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BASELINE_DIR = _REPO_ROOT / "docs" / "api" / "baselines"
_BASELINE_PATH = _BASELINE_DIR / "openapi-v0.1.0.yaml"
_MAIN_SPEC_PATH = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
# Task 7.3 冻结基线（2026-12-18，终态 openapi.yaml 逐字节复制）后以 ``sha256sum`` 实测值锁定
_BASELINE_SHA256 = "41575548790d3cb167c54995ecfb4001b699f8b05b7044ecbae5f655680762e9"  # pragma: allowlist secret
APPROVED_BREAKING_CHANGES: tuple[str, ...] = ()

pytestmark = pytest.mark.xdist_group("api-contract-compatibility")


def _load_engine() -> Any:
    """延迟加载领域兼容性引擎实例。"""
    module = importlib.import_module("src.domain.services.openapi_compatibility")
    return module.OpenApiCompatibilityService()


def _load_kinds() -> tuple[Any, Any]:
    """延迟加载 ``ApiChangeKind`` / ``ChangeSeverity`` 枚举。"""
    module = importlib.import_module("src.domain.value_objects.api_contract")
    return module.ApiChangeKind, module.ChangeSeverity


def _load(path: Path) -> dict[str, Any]:
    """加载规范并 deepcopy 解除锚点共享引用。"""
    return cast(dict[str, Any], copy.deepcopy(yaml.safe_load(path.read_text(encoding="utf-8"))))


def _operation(document: dict[str, Any], path: str, method: str) -> dict[str, Any]:
    """定位操作（可变引用）。"""
    return cast(dict[str, Any], document["paths"][path][method])


class TestBaselineFrozen:
    """基线文件存在、哈希锁定、版本 0.1.0、不可变。"""

    def test_baseline_exists_with_locked_sha256(self) -> None:
        """基线存在且 SHA-256 等于锁定常量、``info.version == 0.1.0``。"""
        assert _BASELINE_PATH.is_file(), "首版基线尚未冻结"
        assert hashlib.sha256(_BASELINE_PATH.read_bytes()).hexdigest() == _BASELINE_SHA256
        assert _load(_BASELINE_PATH)["info"]["version"] == "0.1.0"

    def test_tampering_baseline_breaks_hash_lock(self) -> None:
        """磁盘基线篡改 1 字节 → 哈希红；``finally`` 自愈还原后绿。"""
        assert _BASELINE_PATH.is_file(), "首版基线尚未冻结"
        backup = _BASELINE_PATH.with_suffix(".bak")
        shutil.copyfile(_BASELINE_PATH, backup)
        try:
            _BASELINE_PATH.write_bytes(_BASELINE_PATH.read_bytes() + b"\n")
            assert hashlib.sha256(_BASELINE_PATH.read_bytes()).hexdigest() != _BASELINE_SHA256
        finally:
            shutil.move(str(backup), str(_BASELINE_PATH))
        assert hashlib.sha256(_BASELINE_PATH.read_bytes()).hexdigest() == _BASELINE_SHA256


class TestCurrentCompatibleWithBaselines:
    """当前规范相对窗口内全部基线零破坏性变更；白名单为空。"""

    def test_current_is_compatible_with_all_window_baselines(self) -> None:
        """对基线目录最近 1–2 个基线逐对 diff：``is_compatible`` 全真且 ``breaking_count == 0``。"""
        engine = _load_engine()
        current = _load(_MAIN_SPEC_PATH)
        baselines = sorted(_BASELINE_DIR.glob("openapi-v*.yaml")) if _BASELINE_DIR.is_dir() else []
        assert baselines, "基线目录为空（无法证明兼容即不通过）"
        for baseline_path in baselines[:2]:
            report = engine.diff(current, _load(baseline_path))
            assert report.is_compatible is True, (baseline_path.name, report.changes[:10])
            assert report.breaking_count == 0

    def test_approved_breaking_changes_whitelist_is_empty(self) -> None:
        """``APPROVED_BREAKING_CHANGES == ()``。"""
        assert APPROVED_BREAKING_CHANGES == ()

    def test_via_r2_port_on_real_baseline_dir(self) -> None:
        """经 R2 ``check_compatibility`` 在真实基线目录联调：全部 ``is_compatible``。"""
        module = importlib.import_module("src.application.services.api_contract_service")
        assert hasattr(module, "ApiContractService")
        from src.domain.ports.resolver import get_resolver

        if _global_registry.get("agent_workflow_use_case") is None:
            from src.composition_root import bootstrap

            bootstrap()
        service = get_resolver().resolve("api_contract_service")
        report = _run(service.check_compatibility(str(_MAIN_SPEC_PATH), str(_BASELINE_DIR), window=2))
        assert report.baselines, "零基线不得通过"
        assert all(item.is_compatible for item in report.baselines)
        assert report.is_compatible is True

    def test_via_r2_port_rejects_breaking_temp_baseline(self, tmp_path: Path) -> None:
        """经 R2 ``check_compatibility`` 对注入破坏性变更的临时基线目录联调：``is_compatible`` 为假且
        ``breaking_count > 0``（当前规范缺少临时基线多出的 ``/legacy`` 路径 → ``PATH_REMOVED``）."""
        baseline = _load(_BASELINE_PATH)
        baseline["info"]["version"] = "0.0.9"
        baseline["paths"]["/legacy"] = {"get": copy.deepcopy(baseline["paths"]["/system/health"]["get"])}
        (tmp_path / "openapi-v0.0.9.yaml").write_text(
            yaml.safe_dump(baseline, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        from src.domain.ports.resolver import get_resolver

        if _global_registry.get("agent_workflow_use_case") is None:
            from src.composition_root import bootstrap

            bootstrap()
        service = get_resolver().resolve("api_contract_service")
        report = _run(service.check_compatibility(str(_MAIN_SPEC_PATH), str(tmp_path), window=2))
        assert [item.version for item in report.baselines] == ["0.0.9"]
        assert report.baselines[0].breaking_count >= 1
        assert report.baselines[0].is_compatible is False
        assert report.is_compatible is False


def _run(coro: Any) -> Any:
    """同步执行协程（独立事件循环）。"""
    import asyncio

    return asyncio.run(coro)


def _set_depth_max(schema: dict[str, Any], value: int) -> None:
    """改写 depth 参数上限。"""
    schema["maximum"] = value


# 15 类 BREAKING 变更注入样本：(kind 名, 对基线副本的预处理, 对当前副本的变更)
_BREAKING_SAMPLES: tuple[tuple[str, Any, Any], ...] = (
    ("PATH_REMOVED", None, lambda doc: doc["paths"].pop("/system/dashboard")),
    ("OPERATION_REMOVED", None, lambda doc: doc["paths"]["/roles"].pop("post")),
    (
        "OPERATION_ID_CHANGED",
        None,
        lambda doc: _operation(doc, "/system/dashboard", "get").__setitem__("operationId", "fetchSystemDashboard"),
    ),
    (
        "REQUEST_BODY_ADDED_REQUIRED",
        None,
        lambda doc: _operation(doc, "/roles", "get").__setitem__(
            "requestBody", {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}}
        ),
    ),
    ("REQUEST_BODY_REMOVED", None, lambda doc: _operation(doc, "/roles", "post").pop("requestBody")),
    (
        "REQUEST_BODY_BECAME_REQUIRED",
        None,
        lambda doc: _operation(doc, "/tools/{tool_id}/rollback", "post")["requestBody"].__setitem__("required", True),
    ),
    (
        "PARAMETER_ADDED_REQUIRED",
        None,
        lambda doc: (
            _operation(doc, "/system/health", "get")
            .setdefault("parameters", [])
            .append({"name": "force", "in": "query", "required": True, "schema": {"type": "boolean"}})
        ),
    ),
    ("PARAMETER_REMOVED", None, lambda doc: _operation(doc, "/audit/logs", "get")["parameters"].pop(0)),
    (
        "PARAMETER_CONSTRAINT_TIGHTENED",
        None,
        lambda doc: _set_depth_max(
            next(p for p in _operation(doc, "/plans/{plan_id}/trace", "get")["parameters"] if p["name"] == "depth")["schema"], 2
        ),
    ),
    (
        "REQUEST_SCHEMA_TIGHTENED",
        None,
        lambda doc: doc["components"]["schemas"]["CreateRoleRequest"]["required"].append("description"),
    ),
    (
        "REQUEST_CONTENT_TYPE_REMOVED",
        lambda doc: _operation(doc, "/roles", "post")["requestBody"]["content"].__setitem__(
            "text/plain", {"schema": {"type": "string"}}
        ),
        None,
    ),
    ("RESPONSE_STATUS_REMOVED", None, lambda doc: _operation(doc, "/roles", "post")["responses"].pop("201")),
    (
        "RESPONSE_CONTENT_TYPE_REMOVED",
        lambda doc: _operation(doc, "/roles", "get")["responses"]["200"]["content"].__setitem__(
            "text/plain", {"schema": {"type": "string"}}
        ),
        None,
    ),
    (
        "RESPONSE_SCHEMA_INCOMPATIBLE",
        None,
        lambda doc: doc["components"]["schemas"]["RoleResponse"]["properties"]["name"].__setitem__("type", ["string", "null"]),
    ),
    (
        "SECURITY_TIGHTENED",
        None,
        lambda doc: _operation(doc, "/roles", "get").__setitem__("security", [{"Bearer": [], "OAuth2": []}]),
    ),
)

_NON_BREAKING_SAMPLES: tuple[tuple[str, Any, Any], ...] = (
    (
        "PATH_ADDED",
        None,
        lambda doc: doc["paths"].__setitem__("/new", {"get": copy.deepcopy(doc["paths"]["/system/health"]["get"])}),
    ),
    (
        "REQUEST_BODY_ADDED_OPTIONAL",
        None,
        lambda doc: _operation(doc, "/roles", "get").__setitem__(
            "requestBody", {"required": False, "content": {"application/json": {"schema": {"type": "object"}}}}
        ),
    ),
    (
        "PARAMETER_ADDED_OPTIONAL",
        None,
        lambda doc: (
            _operation(doc, "/system/health", "get")
            .setdefault("parameters", [])
            .append({"name": "hint", "in": "query", "required": False, "schema": {"type": "string"}})
        ),
    ),
    (
        "PARAMETER_CONSTRAINT_LOOSENED",
        lambda doc: _set_depth_max(
            next(p for p in _operation(doc, "/plans/{plan_id}/trace", "get")["parameters"] if p["name"] == "depth")["schema"], 2
        ),
        lambda doc: _set_depth_max(
            next(p for p in _operation(doc, "/plans/{plan_id}/trace", "get")["parameters"] if p["name"] == "depth")["schema"], 4
        ),
    ),
    (
        "REQUEST_SCHEMA_LOOSENED",
        lambda doc: doc["components"]["schemas"]["CreateRoleRequest"]["required"].append("description"),
        None,
    ),
    (
        "REQUEST_CONTENT_TYPE_ADDED",
        None,
        lambda doc: _operation(doc, "/roles", "post")["requestBody"]["content"].__setitem__(
            "text/plain", {"schema": {"type": "string"}}
        ),
    ),
    (
        "RESPONSE_STATUS_ADDED",
        None,
        lambda doc: _operation(doc, "/system/health", "get")["responses"].__setitem__(
            "404",
            {
                "description": "x",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/DomainErrorResponse"}}},
            },
        ),
    ),
    (
        "RESPONSE_CONTENT_TYPE_ADDED",
        None,
        lambda doc: _operation(doc, "/roles", "get")["responses"]["200"]["content"].__setitem__(
            "text/plain", {"schema": {"type": "string"}}
        ),
    ),
    (
        "SECURITY_LOOSENED",
        lambda doc: _operation(doc, "/roles", "get").__setitem__("security", [{"Bearer": [], "OAuth2": []}]),
        lambda doc: _operation(doc, "/roles", "get").__setitem__("security", [{"Bearer": []}]),
    ),
)


class TestBreakingMutationsDetected:
    """15 类 BREAKING 逐类注入 → 门禁逐项红；非破坏性对照不计破坏性；还原绿。"""

    def test_exactly_15_breaking_kinds_frozen(self) -> None:
        """``ApiChangeKind`` 恰 30 类：15 BREAKING + 13 NON_BREAKING + 2 INFO；注入样本覆盖全部 BREAKING。"""
        kind_enum, severity_enum = _load_kinds()
        breaking = {kind.name for kind in kind_enum if kind.severity is severity_enum.BREAKING}
        assert len(kind_enum) == 30
        assert (
            len(breaking),
            sum(1 for k in kind_enum if k.severity is severity_enum.NON_BREAKING),
            sum(1 for k in kind_enum if k.severity is severity_enum.INFO),
        ) == (15, 13, 2)
        assert {name for name, _, _ in _BREAKING_SAMPLES} == breaking

    @pytest.mark.parametrize(("kind_name", "prepare_baseline", "mutate_current"), _BREAKING_SAMPLES)
    def test_breaking_mutation_is_detected(self, kind_name: str, prepare_baseline: Any, mutate_current: Any) -> None:
        """逐类注入 BREAKING 变更 → 报告含对应 ``kind`` 且 ``is_compatible`` 为假。"""
        kind_enum, severity_enum = _load_kinds()
        engine = _load_engine()
        baseline = _load(_MAIN_SPEC_PATH)
        current = copy.deepcopy(baseline)
        if prepare_baseline is not None:
            prepare_baseline(baseline)
        if mutate_current is not None:
            mutate_current(current)
        report = engine.diff(current, baseline)
        kinds = {change.kind for change in report.changes if change.severity is severity_enum.BREAKING}
        assert kind_enum[kind_name] in kinds, f"{kind_name} 未检出，实际 {sorted(c.kind.name for c in report.changes)}"
        assert report.is_compatible is False

    @pytest.mark.parametrize(("kind_name", "prepare_baseline", "mutate_current"), _NON_BREAKING_SAMPLES)
    def test_non_breaking_mutation_keeps_compatible(self, kind_name: str, prepare_baseline: Any, mutate_current: Any) -> None:
        """非破坏性对照 → 全部 NON_BREAKING / INFO 且 ``is_compatible`` 为真。"""
        kind_enum, severity_enum = _load_kinds()
        engine = _load_engine()
        baseline = _load(_MAIN_SPEC_PATH)
        current = copy.deepcopy(baseline)
        if prepare_baseline is not None:
            prepare_baseline(baseline)
        if mutate_current is not None:
            mutate_current(current)
        report = engine.diff(current, baseline)
        assert not [change for change in report.changes if change.severity is severity_enum.BREAKING], (
            kind_name,
            [c.kind.name for c in report.changes],
        )
        assert kind_enum[kind_name] in {change.kind for change in report.changes}, (
            kind_name,
            [c.kind.name for c in report.changes],
        )
        assert report.is_compatible is True

    def test_deprecated_operation_removal_is_not_breaking(self) -> None:
        """基线标 ``deprecated: true`` 后移除 → ``DEPRECATED_OPERATION_REMOVED``（NON_BREAKING，计入 allowed_removal）。"""
        kind_enum, severity_enum = _load_kinds()
        engine = _load_engine()
        baseline = _load(_MAIN_SPEC_PATH)
        baseline["paths"]["/roles"]["post"]["deprecated"] = True
        current = copy.deepcopy(baseline)
        current["paths"]["/roles"].pop("post")
        report = engine.diff(current, baseline)
        assert kind_enum.DEPRECATED_OPERATION_REMOVED in {change.kind for change in report.changes}
        assert not [change for change in report.changes if change.severity is severity_enum.BREAKING]
        assert report.allowed_removal_count == 1
        assert report.is_compatible is True

    def test_same_document_diff_is_clean(self) -> None:
        """同文档 diff 零变更、``is_compatible`` 为真。"""
        engine = _load_engine()
        doc = _load(_MAIN_SPEC_PATH)
        report = engine.diff(copy.deepcopy(doc), copy.deepcopy(doc))
        assert report.changes == ()
        assert report.is_compatible is True


class TestEngineBoundedness:
    """线性复杂度与有界性：自引用规范 diff 不溢出、深度 > 64 有界报告、> 1000 条截断。"""

    def test_real_spec_diff_does_not_overflow(self) -> None:
        """含 ``DomainErrorDetail.cause`` 自引用的真实规范 diff 不抛 ``RecursionError``。"""
        engine = _load_engine()
        current = _load(_MAIN_SPEC_PATH)
        report = engine.diff(current, copy.deepcopy(current))
        assert report.is_compatible is True
        tampered = copy.deepcopy(current)
        tampered["components"]["schemas"]["DomainErrorResponse"]["properties"]["request_id"]["type"] = "integer"
        assert engine.diff(tampered, copy.deepcopy(current)).is_compatible is False

    def test_deep_schema_report_is_bounded(self) -> None:
        """构造深度 > 64 的嵌套 schema → 返回带 ``location`` 的有界报告而非 ``RecursionError``。"""
        engine = _load_engine()
        baseline = _load(_MAIN_SPEC_PATH)
        current = copy.deepcopy(baseline)
        node: dict[str, Any] = current["components"]["schemas"]["RoleResponse"]
        for _ in range(80):
            node["properties"]["nested"] = {"type": "object", "properties": {"leaf": {"type": "string"}}}
            node = node["properties"]["nested"]
        report = engine.diff(current, baseline)
        assert report.is_compatible is True or all(change.location for change in report.changes)
