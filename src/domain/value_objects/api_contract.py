"""领域层 API 契约值对象与单一真源常量模块（Story 7-6）。

承载 OpenAPI 3.1 契约治理的全部不可变值对象（``ChangeSeverity`` / ``ApiChangeKind`` / ``ApiChange`` /
``CompatibilityReport`` / ``SpecValidationResult`` / ``SpecIdentity`` / ``LoadedSpec``）与冻结常量。
30 类变更归级表（15 ``BREAKING`` + 13 ``NON_BREAKING`` + 2 ``INFO``）以 ``ApiChangeKind`` 为单一真源，
领域兼容性引擎、R2 契约服务、CLI 与契约测试均以此为判定口径。

零外部依赖：仅 Python 标准库与 ``src.domain.*``。

Author: SISYS Team
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from src.domain.exceptions import ValidationError

SUPPORTED_OPENAPI_VERSION = "3.1.0"
DEFAULT_BASELINE_WINDOW = 2
MAX_BASELINE_WINDOW = 2
MAX_SCHEMA_DEPTH = 64
MAX_CHANGES_REPORTED = 1000
MAX_VALIDATION_ISSUES = 50
MAX_ISSUE_MESSAGE_CHARS = 256
OPERATION_ID_PATTERN = r"^[a-z][a-zA-Z0-9]*$"
SEMVER_PATTERN = r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$"
HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
MAX_SPEC_FILE_BYTES = 8 * 1024 * 1024

_SEMVER_RE = re.compile(SEMVER_PATTERN)


class ChangeSeverity(str, Enum):
    """变更严重度（三态）。"""

    BREAKING = "breaking"
    NON_BREAKING = "non_breaking"
    INFO = "info"


class ApiChangeKind(str, Enum):
    """30 类 OpenAPI 变更种类（15 BREAKING + 13 NON_BREAKING + 2 INFO）。"""

    # ---- BREAKING (15) ----
    PATH_REMOVED = auto()
    OPERATION_REMOVED = auto()
    OPERATION_ID_CHANGED = auto()
    REQUEST_BODY_ADDED_REQUIRED = auto()
    REQUEST_BODY_REMOVED = auto()
    REQUEST_BODY_BECAME_REQUIRED = auto()
    PARAMETER_ADDED_REQUIRED = auto()
    PARAMETER_REMOVED = auto()
    PARAMETER_CONSTRAINT_TIGHTENED = auto()
    REQUEST_SCHEMA_TIGHTENED = auto()
    REQUEST_CONTENT_TYPE_REMOVED = auto()
    RESPONSE_STATUS_REMOVED = auto()
    RESPONSE_CONTENT_TYPE_REMOVED = auto()
    RESPONSE_SCHEMA_INCOMPATIBLE = auto()
    SECURITY_TIGHTENED = auto()
    # ---- NON_BREAKING (13) ----
    PATH_ADDED = auto()
    OPERATION_ADDED = auto()
    REQUEST_BODY_ADDED_OPTIONAL = auto()
    PARAMETER_ADDED_OPTIONAL = auto()
    PARAMETER_CONSTRAINT_LOOSENED = auto()
    REQUEST_SCHEMA_LOOSENED = auto()
    REQUEST_CONTENT_TYPE_ADDED = auto()
    RESPONSE_STATUS_ADDED = auto()
    RESPONSE_ERROR_STATUS_REMOVED = auto()
    RESPONSE_CONTENT_TYPE_ADDED = auto()
    RESPONSE_SCHEMA_COMPATIBLE = auto()
    SECURITY_LOOSENED = auto()
    DEPRECATED_OPERATION_REMOVED = auto()
    # ---- INFO (2) ----
    OPERATION_DEPRECATED = auto()
    METADATA_CHANGED = auto()

    @property
    def severity(self) -> ChangeSeverity:
        """按归级表返回该种类对应的严重度。"""
        if self in _BREAKING_KINDS:
            return ChangeSeverity.BREAKING
        if self in _INFO_KINDS:
            return ChangeSeverity.INFO
        return ChangeSeverity.NON_BREAKING


_BREAKING_KINDS = frozenset(
    {
        ApiChangeKind.PATH_REMOVED,
        ApiChangeKind.OPERATION_REMOVED,
        ApiChangeKind.OPERATION_ID_CHANGED,
        ApiChangeKind.REQUEST_BODY_ADDED_REQUIRED,
        ApiChangeKind.REQUEST_BODY_REMOVED,
        ApiChangeKind.REQUEST_BODY_BECAME_REQUIRED,
        ApiChangeKind.PARAMETER_ADDED_REQUIRED,
        ApiChangeKind.PARAMETER_REMOVED,
        ApiChangeKind.PARAMETER_CONSTRAINT_TIGHTENED,
        ApiChangeKind.REQUEST_SCHEMA_TIGHTENED,
        ApiChangeKind.REQUEST_CONTENT_TYPE_REMOVED,
        ApiChangeKind.RESPONSE_STATUS_REMOVED,
        ApiChangeKind.RESPONSE_CONTENT_TYPE_REMOVED,
        ApiChangeKind.RESPONSE_SCHEMA_INCOMPATIBLE,
        ApiChangeKind.SECURITY_TIGHTENED,
    }
)
_INFO_KINDS = frozenset({ApiChangeKind.OPERATION_DEPRECATED, ApiChangeKind.METADATA_CHANGED})


@dataclass(frozen=True)
class ApiChange:
    """单项 OpenAPI 变更（不可变）。

    Attributes:
        kind: 变更种类（30 类之一）
        severity: 严重度（由 ``kind.severity`` 派生，显式携带以便报告消费方免查表）
        location: JSON Pointer 风格定位（如 ``/paths/~1roles/get/operationId``）
        baseline_value: 基线侧取值（可为任意 JSON 形态或 ``None``）
        current_value: 当前侧取值
        detail: 人类可读变更说明
    """

    kind: ApiChangeKind
    severity: ChangeSeverity
    location: str
    baseline_value: Any = None
    current_value: Any = None
    detail: str = ""


@dataclass(frozen=True)
class CompatibilityReport:
    """一次 ``diff(current, baseline)`` 的不可变报告。

    Attributes:
        baseline_version: 基线 ``info.version``
        current_version: 当前 ``info.version``
        changes: 全部变更项（按 ``location`` 字典序；上限 ``MAX_CHANGES_REPORTED``）
        truncated: 变更项超出上限被截断时为真
    """

    baseline_version: str
    current_version: str
    changes: tuple[ApiChange, ...] = ()
    truncated: bool = False

    @property
    def breaking_count(self) -> int:
        """``BREAKING`` 变更条数。"""
        return sum(1 for change in self.changes if change.severity is ChangeSeverity.BREAKING)

    @property
    def allowed_removal_count(self) -> int:
        """经弃用周期移除的操作条数（``DEPRECATED_OPERATION_REMOVED``，不计破坏性）。"""
        return sum(1 for change in self.changes if change.kind is ApiChangeKind.DEPRECATED_OPERATION_REMOVED)

    @property
    def is_compatible(self) -> bool:
        """当且仅当 ``breaking_count == 0``。"""
        return self.breaking_count == 0


@dataclass(frozen=True)
class SpecValidationResult:
    """OpenAPI 结构校验结果（报告态）。

    Attributes:
        is_valid: 是否零结构错误
        issues: 结构问题列表（上限 ``MAX_VALIDATION_ISSUES``，单条 ≤ ``MAX_ISSUE_MESSAGE_CHARS``）
        openapi_version: 规范声明的 ``openapi`` 版本
        title: 规范 ``info.title``
        api_version: 规范 ``info.version``
    """

    is_valid: bool
    issues: tuple[str, ...]
    openapi_version: str = ""
    title: str = ""
    api_version: str = ""


@dataclass(frozen=True)
class SpecIdentity:
    """规范身份摘要（路径/操作计数与待实现操作清单）。

    Attributes:
        openapi_version: 规范声明的 ``openapi`` 版本
        title: 规范 ``info.title``
        api_version: 规范 ``info.version``
        path_count: ``paths`` 键数
        operation_count: 全部合法 HTTP 方法操作总数
        pending_operations: ``x-implemented: false`` 操作清单（``METHOD path``，升序）
    """

    openapi_version: str
    title: str
    api_version: str
    path_count: int
    operation_count: int
    pending_operations: tuple[str, ...]


@dataclass(frozen=True)
class LoadedSpec:
    """已加载的规范文件（版本串与已解除锚点共享引用的解析文档；调用方不得变更 ``document``）。

    Attributes:
        version: 核心语义化版本串（自文件名 ``openapi-v<version>.yaml`` 解析）
        document: 解析后的映射
    """

    version: str
    document: Mapping[str, Any]


def parse_api_version(value: str) -> tuple[int, int, int]:
    """解析严格核心 SemVer 2.0.0 版本串（禁前导零、禁预发布/构建元数据）。

    Args:
        value: 版本串（如 ``"0.1.0"``）

    Returns:
        ``(major, minor, patch)`` 整数三元组

    Raises:
        ValidationError: EXCEPTION_201——版本串不匹配 ``SEMVER_PATTERN``
    """
    if not isinstance(value, str) or not _SEMVER_RE.fullmatch(value):
        raise ValidationError(
            message="API 版本串须为核心 SemVer 2.0.0（X.Y.Z，禁前导零）",
            context={"field": "api_version", "reason": f"非法版本串: {value!r}"},
        )
    major, minor, patch = (int(part) for part in value.split("."))
    return (major, minor, patch)


__all__ = [
    "DEFAULT_BASELINE_WINDOW",
    "HTTP_METHODS",
    "MAX_BASELINE_WINDOW",
    "MAX_CHANGES_REPORTED",
    "MAX_ISSUE_MESSAGE_CHARS",
    "MAX_SCHEMA_DEPTH",
    "MAX_SPEC_FILE_BYTES",
    "MAX_VALIDATION_ISSUES",
    "OPERATION_ID_PATTERN",
    "SEMVER_PATTERN",
    "SUPPORTED_OPENAPI_VERSION",
    "ApiChange",
    "ApiChangeKind",
    "ChangeSeverity",
    "CompatibilityReport",
    "LoadedSpec",
    "SpecIdentity",
    "SpecValidationResult",
    "parse_api_version",
]
