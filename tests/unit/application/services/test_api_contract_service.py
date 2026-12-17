"""Story 7-6 — 应用层 ApiContractService 编排单测。

以手写 Fake 加载器 / 校验器（``spec=Protocol`` 约束的手写薄实现，零 ``unittest.mock``）验证：
``check_spec`` 聚合结构 / 纯净度问题并透传 ``enforce_domain_error``、``check_compatibility`` 取前 ``window`` 个基线、
零基线 → ``is_compatible=False``、``window`` 0/3 → 201、多基线逐对聚合 ``breaking_count`` 取和、
``diff`` 透传领域引擎、报告态语义（结构 / 纯净度问题不抛异常）。

Author: SISYS Team
"""

from __future__ import annotations

import asyncio
import copy
import importlib
from collections.abc import Mapping
from typing import Any, cast

import pytest

from src.domain.exceptions import ValidationError
from src.domain.value_objects.api_contract import (
    DEFAULT_BASELINE_WINDOW,
    MAX_BASELINE_WINDOW,
    LoadedSpec,
    SpecValidationResult,
)


@pytest.fixture
def service_module() -> Any:
    """延迟加载 ``src.application.services.api_contract_service``。"""
    return importlib.import_module("src.application.services.api_contract_service")


@pytest.fixture
def ports_module() -> Any:
    """延迟加载 ``src.application.ports.api_contract``。"""
    return importlib.import_module("src.application.ports.api_contract")


_SPEC: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {"title": "sisys API", "version": "0.1.0", "description": "d"},
    "servers": [{"url": "http://localhost:8000/api/v1"}],
    "paths": {
        "/a/{id}": {
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "get": {
                "operationId": "getA",
                "summary": "查询",
                "responses": {
                    "200": {"description": "ok"},
                    "404": {
                        "description": "x",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/DomainErrorResponse"}}},
                    },
                },
            },
        }
    },
    "components": {
        "securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"}},
        "schemas": {"DomainErrorResponse": {"type": "object"}},
    },
}


class _FakeLoader:
    """手写 Fake 加载器（按路径返回预置文档 / 基线）。"""

    def __init__(
        self, documents: dict[str, Mapping[str, Any]], baselines: dict[str, tuple[LoadedSpec, ...]] | None = None
    ) -> None:
        self.documents = documents
        self.baselines = baselines or {}
        self.calls: list[tuple[str, str]] = []

    async def load(self, source: str) -> Mapping[str, Any]:
        self.calls.append(("load", source))
        return self.documents[source]

    async def load_baselines(self, directory: str) -> tuple[LoadedSpec, ...]:
        self.calls.append(("load_baselines", directory))
        return self.baselines[directory]


class _FakeValidator:
    """手写 Fake 校验器（返回预置结果，记录 enforce 透传无关）。"""

    def __init__(self, result: SpecValidationResult) -> None:
        self.result = result
        self.calls = 0

    async def validate(self, document: Mapping[str, Any]) -> SpecValidationResult:
        self.calls += 1
        return self.result


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _make(
    service_module: Any,
    *,
    documents: dict[str, Any] | None = None,
    validation: SpecValidationResult | None = None,
    baselines: Any = None,
) -> Any:
    from src.domain.services.openapi_compatibility import OpenApiCompatibilityService
    from src.domain.services.openapi_spec_linter import OpenApiSpecLinter

    loader = _FakeLoader(documents or {"spec.yaml": _SPEC}, baselines)
    validator = _FakeValidator(validation or SpecValidationResult(True, (), "3.1.0", "sisys API", "0.1.0"))
    return service_module.ApiContractService(
        spec_loader=loader,
        spec_validator=validator,
        linter=OpenApiSpecLinter(),
        compatibility=OpenApiCompatibilityService(),
    )


class TestCheckSpec:
    """``check_spec`` 编排与报告态。"""

    def test_valid_spec_reports_identity(self, service_module: Any) -> None:
        """合法规范：``is_valid`` 为真、identity 回填、问题列表为空、pending 为空。"""
        service = _make(service_module)
        report = _run(service.check_spec("spec.yaml"))
        assert report.is_valid is True
        assert (report.structural_issues, report.purity_issues) == ((), ())
        assert report.identity.path_count == 1
        assert report.identity.operation_count == 1
        assert report.identity.api_version == "0.1.0"
        assert report.identity.pending_operations == ()
        assert report.enforce_domain_error is True

    def test_structural_and_purity_issues_aggregated(self, service_module: Any) -> None:
        """结构问题与纯净度问题并存 → 聚合报告且 ``is_valid=False``（不抛异常）。"""
        broken = copy.deepcopy(_SPEC)
        broken["paths"]["/a/{id}"]["get"].pop("operationId")
        broken["paths"]["/a/{id}"]["get"]["responses"]["404"] = {"description": "x"}
        service = _make(
            service_module,
            documents={"spec.yaml": broken},
            validation=SpecValidationResult(False, ("/paths: bad",), "3.1.0", "sisys API", "0.1.0"),
        )
        report = _run(service.check_spec("spec.yaml"))
        assert report.is_valid is False
        assert report.structural_issues == ("/paths: bad",)
        assert any(issue.startswith("L4 operationId") for issue in report.purity_issues)
        assert any(issue.startswith("L5 error-response") for issue in report.purity_issues)

    def test_enforce_domain_error_passthrough(self, service_module: Any) -> None:
        """``enforce_domain_error=False`` 跳过主应用 DomainErrorResponse 约束但保留其它规则。"""
        broken = copy.deepcopy(_SPEC)
        broken["paths"]["/a/{id}"]["get"]["responses"]["404"] = {
            "description": "x",
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
        service = _make(service_module, documents={"spec.yaml": broken})
        strict = _run(service.check_spec("spec.yaml", enforce_domain_error=True))
        relaxed = _run(service.check_spec("spec.yaml", enforce_domain_error=False))
        assert any(issue.startswith("L5 error-response") for issue in strict.purity_issues)
        assert not any(issue.startswith("L5 error-response") for issue in relaxed.purity_issues)
        assert relaxed.enforce_domain_error is False

    def test_pending_operations_listed(self, service_module: Any) -> None:
        """待实现操作进入 identity.pending_operations。"""
        doc = copy.deepcopy(_SPEC)
        doc["paths"]["/a/{id}"]["get"]["x-implemented"] = False
        service = _make(service_module, documents={"spec.yaml": doc})
        report = _run(service.check_spec("spec.yaml"))
        assert report.identity.pending_operations == ("GET /a/{id}",)

    def test_loader_failure_propagates(self, service_module: Any) -> None:
        """加载失败（如 ``ValidationError``）原样向上冒泡。"""
        validator = _FakeValidator(SpecValidationResult(True, ()))

        class _FailingLoader(_FakeLoader):
            """加载即抛 ``ValidationError`` 的手写替身（非 mock）。"""

            async def load(self, source: str) -> Mapping[str, Any]:
                raise ValidationError(message="boom", context={"field": "source", "reason": "x"})

        from src.domain.services.openapi_compatibility import OpenApiCompatibilityService
        from src.domain.services.openapi_spec_linter import OpenApiSpecLinter

        service = service_module.ApiContractService(
            spec_loader=_FailingLoader({}),
            spec_validator=validator,
            linter=OpenApiSpecLinter(),
            compatibility=OpenApiCompatibilityService(),
        )
        with pytest.raises(ValidationError):
            _run(service.check_spec("missing.yaml"))


class TestCheckCompatibility:
    """``check_compatibility`` 窗口、零基线与多基线聚合。"""

    def _baselines(self, versions: tuple[str, ...]) -> dict[str, tuple[LoadedSpec, ...]]:
        specs = tuple(
            LoadedSpec(version=version, document={**copy.deepcopy(_SPEC), "info": {**_SPEC["info"], "version": version}})
            for version in versions
        )
        return {"baselines": specs}

    def test_zero_baselines_is_not_compatible(self, service_module: Any) -> None:
        """零基线 → ``baselines == ()`` 且 ``is_compatible=False``（无法证明兼容即不通过）。"""
        service = _make(service_module, baselines={"baselines": ()})
        report = _run(service.check_compatibility("spec.yaml", "baselines"))
        assert report.baselines == ()
        assert report.is_compatible is False

    def test_window_guard(self, service_module: Any) -> None:
        """``window`` 越界（0 / 3）→ ``ValidationError(201)``；合法 1 与 2 通过。"""
        service = _make(service_module, baselines=self._baselines(("0.1.0", "0.2.0")))
        for bad in (0, MAX_BASELINE_WINDOW + 1):
            with pytest.raises(ValidationError):
                _run(service.check_compatibility("spec.yaml", "baselines", window=bad))
        assert len(_run(service.check_compatibility("spec.yaml", "baselines", window=1)).baselines) == 1
        assert len(_run(service.check_compatibility("spec.yaml", "baselines", window=2)).baselines) == 2

    def test_window_default_is_two(self, service_module: Any) -> None:
        """``window`` 缺省 ``DEFAULT_BASELINE_WINDOW == 2``。"""
        assert DEFAULT_BASELINE_WINDOW == 2
        # 端口契约：加载器已按核心 SemVer 降序返回（Fake 同口径提供降序基线）
        service = _make(service_module, baselines=self._baselines(("0.3.0", "0.2.0", "0.1.0")))
        report = _run(service.check_compatibility("spec.yaml", "baselines"))
        assert [item.version for item in report.baselines] == ["0.3.0", "0.2.0"]

    def test_breaking_aggregated_across_baselines(self, service_module: Any) -> None:
        """多基线逐对聚合：``breaking_count`` 取和、``is_compatible`` 全真才真。"""
        current = copy.deepcopy(_SPEC)
        current["info"]["version"] = "0.3.0"
        current["paths"]["/a/{id}"]["get"]["operationId"] = "fetchA"
        old = {**copy.deepcopy(_SPEC), "info": {**_SPEC["info"], "version": "0.2.0"}}
        older = {**copy.deepcopy(_SPEC), "info": {**_SPEC["info"], "version": "0.1.0"}}
        older["paths"]["/a/{id}"]["delete"] = {
            "operationId": "deleteA",
            "summary": "s",
            "responses": {"204": {"description": "n"}},
        }
        service = _make(
            service_module,
            documents={"spec.yaml": current},
            baselines={"baselines": (LoadedSpec("0.2.0", old), LoadedSpec("0.1.0", older))},
        )
        report = _run(service.check_compatibility("spec.yaml", "baselines", window=2))
        assert [item.version for item in report.baselines] == ["0.2.0", "0.1.0"]
        assert all(item.breaking_count >= 1 for item in report.baselines)
        assert sum(item.breaking_count for item in report.baselines) == 3
        assert all(not item.is_compatible for item in report.baselines)
        assert report.is_compatible is False


class TestDiffDelegation:
    """``diff`` 纯函数委派领域引擎。"""

    def test_diff_delegates_to_domain_engine(self, service_module: Any) -> None:
        """``diff`` 与 ``OpenApiCompatibilityService().diff`` 结果一致（含不可变报告）。"""
        from src.domain.services.openapi_compatibility import OpenApiCompatibilityService

        service = _make(service_module)
        current = copy.deepcopy(_SPEC)
        current["paths"]["/a/{id}"]["get"]["operationId"] = "fetchA"
        report = service.diff(current, _SPEC)
        assert report == OpenApiCompatibilityService().diff(current, _SPEC)
        assert report.is_compatible is False

    def test_diff_invalid_input_raises_201(self, service_module: Any) -> None:
        """入参非映射 / ``openapi`` 非 3.1.0 / ``info.version`` 非法 → 201。"""
        service = _make(service_module)
        with pytest.raises(ValidationError):
            service.diff(cast(Any, "x"), _SPEC)
        bad = copy.deepcopy(_SPEC)
        bad["openapi"] = "3.0.3"
        with pytest.raises(ValidationError):
            service.diff(bad, _SPEC)
        bad = copy.deepcopy(_SPEC)
        bad["info"]["version"] = "01.0.0"
        with pytest.raises(ValidationError):
            service.diff(bad, _SPEC)


class TestPortContract:
    """R2 端口与冻结 DTO 契约。"""

    def test_port_is_runtime_checkable_with_three_async_methods(self, ports_module: Any) -> None:
        """端口 ``@runtime_checkable``；两个异步编排方法与同步 ``diff``。"""
        import inspect

        port = ports_module.ApiContractServicePort
        assert getattr(port, "_is_runtime_protocol", False) is True
        assert inspect.iscoroutinefunction(port.check_spec)
        assert inspect.iscoroutinefunction(port.check_compatibility)
        assert not inspect.iscoroutinefunction(port.diff)
        assert "resolver" not in inspect.signature(port.check_spec).parameters

    def test_dto_shapes(self, ports_module: Any) -> None:
        """``SpecCheckReport`` / ``BaselineCompatibilitySummary`` / ``BatchCompatibilityReport`` 字段与冻结。"""
        import dataclasses

        for name in ("SpecCheckReport", "BaselineCompatibilitySummary", "BatchCompatibilityReport"):
            dto = getattr(ports_module, name)
            assert dataclasses.is_dataclass(dto)
            assert getattr(dto, "__dataclass_params__").frozen
        summary = ports_module.BaselineCompatibilitySummary(
            version="0.1.0", breaking_count=1, non_breaking_count=2, info_count=0, is_compatible=False
        )
        assert summary.is_compatible is False
        batch = ports_module.BatchCompatibilityReport(
            current_version="0.2.0", window=2, baselines=(summary,), breaking_changes=()
        )
        assert batch.is_compatible is False
        ok = ports_module.BatchCompatibilityReport(
            "0.2.0", 2, (ports_module.BaselineCompatibilitySummary("0.1.0", 0, 0, 0, True),), ()
        )
        assert ok.is_compatible is True

    def test_constants_reexported(self, ports_module: Any) -> None:
        """常量再导出。"""
        assert ports_module.DEFAULT_BASELINE_WINDOW == 2
        assert ports_module.MAX_BASELINE_WINDOW == 2

    def test_service_satisfies_port(self, service_module: Any, ports_module: Any) -> None:
        """``ApiContractService`` 实例满足 ``ApiContractServicePort``。"""
        service = _make(service_module)
        assert isinstance(service, ports_module.ApiContractServicePort)

    def test_application_layer_no_infrastructure_import(self, service_module: Any, ports_module: Any) -> None:
        """两模块顶层零 ``src.infrastructure`` / ``src.interfaces`` 导入。"""
        import ast
        import inspect
        from pathlib import Path

        for module in (service_module, ports_module):
            path = Path(str(inspect.getsourcefile(module)))
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith(
                        ("src.infrastructure", "src.interfaces", "src.composition_root")
                    ), node.module
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not alias.name.startswith(("src.infrastructure", "src.interfaces")), alias.name
