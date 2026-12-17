"""Story 7-6 — 契约值对象与单一真源常量单元测试。

覆盖：``ChangeSeverity`` 三态、``ApiChangeKind`` 30 成员（15 / 13 / 2）、``ApiChange`` / ``CompatibilityReport``
冻结不可变与派生属性、``SpecValidationResult`` / ``SpecIdentity`` / ``LoadedSpec`` 形态、``parse_api_version``
合法样本与前导零/非法样本抛 ``ValidationError(201)``、常量取值与 ``HTTP_METHODS`` 白名单。

Author: SISYS Team
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping
from typing import Any

import pytest

from src.domain.exceptions import ValidationError


@pytest.fixture
def vo() -> Any:
    """延迟加载被测模块（模块级 importlib 防死锁写法的单测形态）。"""
    import importlib

    return importlib.import_module("src.domain.value_objects.api_contract")


class TestEnums:
    """枚举成员数与严重度分组。"""

    def test_change_severity_has_three_members(self, vo: Any) -> None:
        """``ChangeSeverity`` 恰 BREAKING / NON_BREAKING / INFO。"""
        assert {member.name for member in vo.ChangeSeverity} == {"BREAKING", "NON_BREAKING", "INFO"}

    def test_change_kind_has_thirty_members_grouped_15_13_2(self, vo: Any) -> None:
        """``ApiChangeKind`` 恰 30 成员且按 ``severity`` 分组 15 / 13 / 2。"""
        kinds = list(vo.ApiChangeKind)
        assert len(kinds) == 30
        assert len({kind.name for kind in kinds}) == 30
        counts = {severity: 0 for severity in vo.ChangeSeverity}
        for kind in kinds:
            assert kind.severity in counts
            counts[kind.severity] += 1
        assert counts == {vo.ChangeSeverity.BREAKING: 15, vo.ChangeSeverity.NON_BREAKING: 13, vo.ChangeSeverity.INFO: 2}

    def test_breaking_kind_names_frozen(self, vo: Any) -> None:
        """15 个 BREAKING 种类名逐一点名冻结。"""
        breaking = {kind.name for kind in vo.ApiChangeKind if kind.severity is vo.ChangeSeverity.BREAKING}
        assert breaking == {
            "PATH_REMOVED",
            "OPERATION_REMOVED",
            "OPERATION_ID_CHANGED",
            "REQUEST_BODY_ADDED_REQUIRED",
            "REQUEST_BODY_REMOVED",
            "REQUEST_BODY_BECAME_REQUIRED",
            "PARAMETER_ADDED_REQUIRED",
            "PARAMETER_REMOVED",
            "PARAMETER_CONSTRAINT_TIGHTENED",
            "REQUEST_SCHEMA_TIGHTENED",
            "REQUEST_CONTENT_TYPE_REMOVED",
            "RESPONSE_STATUS_REMOVED",
            "RESPONSE_CONTENT_TYPE_REMOVED",
            "RESPONSE_SCHEMA_INCOMPATIBLE",
            "SECURITY_TIGHTENED",
        }

    def test_non_breaking_and_info_kind_names_frozen(self, vo: Any) -> None:
        """13 个 NON_BREAKING 与 2 个 INFO 种类名逐一点名冻结。"""
        non_breaking = {kind.name for kind in vo.ApiChangeKind if kind.severity is vo.ChangeSeverity.NON_BREAKING}
        info = {kind.name for kind in vo.ApiChangeKind if kind.severity is vo.ChangeSeverity.INFO}
        assert non_breaking == {
            "PATH_ADDED",
            "OPERATION_ADDED",
            "REQUEST_BODY_ADDED_OPTIONAL",
            "PARAMETER_ADDED_OPTIONAL",
            "PARAMETER_CONSTRAINT_LOOSENED",
            "REQUEST_SCHEMA_LOOSENED",
            "REQUEST_CONTENT_TYPE_ADDED",
            "RESPONSE_STATUS_ADDED",
            "RESPONSE_ERROR_STATUS_REMOVED",
            "RESPONSE_CONTENT_TYPE_ADDED",
            "RESPONSE_SCHEMA_COMPATIBLE",
            "SECURITY_LOOSENED",
            "DEPRECATED_OPERATION_REMOVED",
        }
        assert info == {"OPERATION_DEPRECATED", "METADATA_CHANGED"}


class TestValueObjects:
    """``ApiChange`` / ``CompatibilityReport`` / ``SpecValidationResult`` / ``SpecIdentity`` / ``LoadedSpec``。"""

    def _change(self, vo: Any, kind_name: str = "PATH_ADDED") -> Any:
        return vo.ApiChange(
            kind=vo.ApiChangeKind[kind_name],
            severity=vo.ApiChangeKind[kind_name].severity,
            location="/paths/~1roles",
            baseline_value=None,
            current_value={"get": {}},
            detail="新增路径",
        )

    def test_api_change_is_frozen(self, vo: Any) -> None:
        """``ApiChange`` 冻结不可变且字段完整。"""
        change: Any = self._change(vo)
        assert dataclasses.is_dataclass(change.__class__) and change.__dataclass_params__.frozen
        assert (change.kind.name, change.severity.name, change.location, change.detail) == (
            "PATH_ADDED",
            "NON_BREAKING",
            "/paths/~1roles",
            "新增路径",
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(change, "detail", "x")

    def test_report_derived_properties(self, vo: Any) -> None:
        """``breaking_count`` / ``allowed_removal_count`` / ``is_compatible`` 派生正确且冻结。"""
        report: Any = vo.CompatibilityReport(
            baseline_version="0.1.0",
            current_version="0.2.0",
            changes=(
                self._change(vo, "PATH_REMOVED"),
                self._change(vo, "DEPRECATED_OPERATION_REMOVED"),
                self._change(vo, "METADATA_CHANGED"),
                self._change(vo),
            ),
        )
        assert report.breaking_count == 1
        assert report.allowed_removal_count == 1
        assert report.is_compatible is False
        assert report.truncated is False
        assert dataclasses.is_dataclass(report.__class__) and report.__dataclass_params__.frozen

    def test_report_compatible_when_zero_breaking(self, vo: Any) -> None:
        """零破坏性 → ``is_compatible`` 为真；``truncated`` 可显式置真。"""
        report: Any = vo.CompatibilityReport("0.1.0", "0.1.0", (self._change(vo),), truncated=True)
        assert report.is_compatible is True
        assert report.breaking_count == 0
        assert report.truncated is True

    def test_spec_validation_result_defaults(self, vo: Any) -> None:
        """``SpecValidationResult`` 默认元信息为空串且冻结。"""
        result = vo.SpecValidationResult(is_valid=True, issues=())
        assert (result.openapi_version, result.title, result.api_version) == ("", "", "")
        invalid = vo.SpecValidationResult(False, ("L1 nullable: x",), "3.1.0", "sisys API", "0.1.0")
        assert invalid.is_valid is False and invalid.issues == ("L1 nullable: x",)

    def test_spec_identity_and_loaded_spec(self, vo: Any) -> None:
        """``SpecIdentity`` 六字段、``LoadedSpec`` 两字段且冻结。"""
        identity = vo.SpecIdentity("3.1.0", "sisys API", "0.1.0", 71, 83, ("GET /security/backups",))
        assert (identity.path_count, identity.operation_count, identity.pending_operations) == (
            71,
            83,
            ("GET /security/backups",),
        )
        loaded: Any = vo.LoadedSpec(version="0.1.0", document={"openapi": "3.1.0"})
        assert loaded.version == "0.1.0"
        assert isinstance(loaded.document, Mapping)
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(loaded, "version", "0.2.0")


class TestParseApiVersion:
    """``parse_api_version`` 严格核心 SemVer 2.0.0（禁前导零）。"""

    @pytest.mark.parametrize(("value", "expected"), [("0.1.0", (0, 1, 0)), ("1.10.2", (1, 10, 2)), ("10.0.100", (10, 0, 100))])
    def test_valid(self, vo: Any, value: str, expected: tuple[int, int, int]) -> None:
        """合法三元组解析。"""
        assert vo.parse_api_version(value) == expected

    @pytest.mark.parametrize("value", ["01.0.0", "1.0", "1.0.0.0", "v1.0.0", "1.0.0-rc1", "", "1.0.01"])
    def test_invalid_raises_201(self, vo: Any, value: str) -> None:
        """非法样本抛 ``ValidationError(201)`` 且 ``context.field == api_version``。"""
        with pytest.raises(ValidationError) as exc_info:
            vo.parse_api_version(value)
        assert exc_info.value.code == "EXCEPTION_201"
        assert exc_info.value.context["field"] == "api_version"
        assert value in exc_info.value.context["reason"] or exc_info.value.context["reason"]


class TestConstants:
    """单一真源常量取值。"""

    def test_constants(self, vo: Any) -> None:
        """常量与冻结值精确相等。"""
        assert vo.SUPPORTED_OPENAPI_VERSION == "3.1.0"
        assert vo.DEFAULT_BASELINE_WINDOW == 2
        assert vo.MAX_BASELINE_WINDOW == 2
        assert vo.MAX_SCHEMA_DEPTH == 64
        assert vo.MAX_CHANGES_REPORTED == 1000
        assert vo.MAX_VALIDATION_ISSUES == 50
        assert vo.MAX_ISSUE_MESSAGE_CHARS == 256
        assert vo.MAX_SPEC_FILE_BYTES == 8 * 1024 * 1024
        assert vo.HTTP_METHODS == frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})

    def test_patterns(self, vo: Any) -> None:
        """``OPERATION_ID_PATTERN`` 与 ``SEMVER_PATTERN`` 行为。"""
        assert re.fullmatch(vo.OPERATION_ID_PATTERN, "getRole")
        assert not re.fullmatch(vo.OPERATION_ID_PATTERN, "GetRole")
        assert not re.fullmatch(vo.OPERATION_ID_PATTERN, "get_role")
        assert re.fullmatch(vo.SEMVER_PATTERN, "0.1.0") and re.fullmatch(vo.SEMVER_PATTERN, "10.20.30")
        assert not re.fullmatch(vo.SEMVER_PATTERN, "01.0.0")
        assert not re.fullmatch(vo.SEMVER_PATTERN, "1.0.0-alpha")


class TestDomainPurity:
    """领域层零外部依赖。"""

    def test_module_imports_only_stdlib_and_domain(self, vo: Any) -> None:
        """模块顶层 import 仅标准库与 ``src.domain``。"""
        import ast
        import sys
        from pathlib import Path

        source = Path(vo.__file__).read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root in sys.stdlib_module_names or root == "src", alias.name
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root in sys.stdlib_module_names or root == "src", node.module
        assert isinstance(vo.ApiChangeKind, type)
        assert Any is not None
