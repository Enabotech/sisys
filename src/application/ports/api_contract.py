"""应用层 API 契约治理服务端口与冻结 DTO（R2 — Story 7-6）。

``ApiContractServicePort`` 组合注入领域层 R1 基础端口（规范加载 / 结构校验）与两个纯领域服务
（``OpenApiSpecLinter`` / ``OpenApiCompatibilityService``），向上层（CLI / 契约测试 / ``validate_schemas``）提供
``check_spec`` / ``check_compatibility`` / ``diff`` 三个编排入口；报告态 DTO 全部 ``frozen dataclass``。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from src.domain.value_objects.api_contract import (
    DEFAULT_BASELINE_WINDOW,
    MAX_BASELINE_WINDOW,
    ApiChange,
    ChangeSeverity,
    CompatibilityReport,
    SpecIdentity,
)

__all__ = [
    "DEFAULT_BASELINE_WINDOW",
    "MAX_BASELINE_WINDOW",
    "ApiContractServicePort",
    "BaselineCompatibilitySummary",
    "BatchCompatibilityReport",
    "SpecCheckReport",
]


@dataclass(frozen=True)
class SpecCheckReport:
    """``check_spec`` 报告（结构 + 纯净度 + 身份摘要）。

    Attributes:
        identity: 规范身份摘要（版本 / 标题 / 路径与操作计数 / 待实现操作）
        structural_issues: 结构校验问题（``openapi-spec-validator``）
        purity_issues: 纯净度问题（领域 linter L1–L8）
        enforce_domain_error: 是否按主应用口径强制 ``DomainErrorResponse``
        is_valid: 结构与纯净度均零问题
    """

    identity: SpecIdentity
    structural_issues: tuple[str, ...]
    purity_issues: tuple[str, ...]
    enforce_domain_error: bool
    is_valid: bool


@dataclass(frozen=True)
class BaselineCompatibilitySummary:
    """单个基线的兼容性摘要。

    Attributes:
        version: 基线版本
        breaking_count: 破坏性变更条数
        non_breaking_count: 非破坏性变更条数
        info_count: 信息级变更条数
        is_compatible: ``breaking_count == 0``
    """

    version: str
    breaking_count: int
    non_breaking_count: int
    info_count: int
    is_compatible: bool


@dataclass(frozen=True)
class BatchCompatibilityReport:
    """窗口内全部基线的聚合兼容报告。

    Attributes:
        current_version: 当前规范版本
        window: 生效窗口
        baselines: 逐基线摘要（降序）
        breaking_changes: 全部破坏性变更明细
        is_compatible: 存在基线且全部兼容
    """

    current_version: str
    window: int
    baselines: tuple[BaselineCompatibilitySummary, ...]
    breaking_changes: tuple[ApiChange, ...]

    @property
    def is_compatible(self) -> bool:
        """存在基线且全部 ``is_compatible``。"""
        return bool(self.baselines) and all(item.is_compatible for item in self.baselines)


@runtime_checkable
class ApiContractServicePort(Protocol):
    """API 契约治理应用服务端口（R2 抽象）。"""

    async def check_spec(self, source: str, *, enforce_domain_error: bool = True) -> SpecCheckReport:
        """加载 → 结构校验 → 纯净度 lint 的汇总报告（报告态：结构 / 纯净度问题不抛异常）。

        Args:
            source: 规范文件路径
            enforce_domain_error: 主规范置真；嵌入微服务规范置假

        Returns:
            规范检查报告

        Raises:
            NotFoundError: EXCEPTION_202——文件不存在
            PermissionDeniedError: EXCEPTION_204——无读权限
            ValidationError: EXCEPTION_201——解析失败等
            ConfigurationError: EXCEPTION_101——缺少校验依赖
        """
        ...

    async def check_compatibility(
        self, current_source: str, baselines_dir: str, *, window: int = DEFAULT_BASELINE_WINDOW
    ) -> BatchCompatibilityReport:
        """以当前规范对窗口内最近 ``window`` 个基线逐对 diff。

        Args:
            current_source: 当前规范文件路径
            baselines_dir: 基线目录
            window: 基线窗口（1 ~ ``MAX_BASELINE_WINDOW``）

        Returns:
            聚合兼容报告（零基线 → ``baselines=()`` 且 ``is_compatible=False``）

        Raises:
            ValidationError: EXCEPTION_201——``window`` 越界
        """
        ...

    def diff(self, current: Mapping[str, Any], baseline: Mapping[str, Any]) -> CompatibilityReport:
        """纯函数委派领域兼容性引擎。

        Args:
            current: 当前规范文档
            baseline: 基线规范文档

        Returns:
            兼容性报告

        Raises:
            ValidationError: EXCEPTION_201——入参非映射 / ``openapi`` 非 3.1.0 / ``info.version`` 非法
        """
        ...


def summarize(report: CompatibilityReport) -> BaselineCompatibilitySummary:
    """把领域 ``CompatibilityReport`` 压缩为基线摘要（按严重度计数）。"""
    return BaselineCompatibilitySummary(
        version=report.baseline_version,
        breaking_count=sum(1 for change in report.changes if change.severity is ChangeSeverity.BREAKING),
        non_breaking_count=sum(1 for change in report.changes if change.severity is ChangeSeverity.NON_BREAKING),
        info_count=sum(1 for change in report.changes if change.severity is ChangeSeverity.INFO),
        is_compatible=report.is_compatible,
    )
