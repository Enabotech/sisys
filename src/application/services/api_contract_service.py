"""应用层 ApiContractService（R2 编排 — Story 7-6）。

组合注入两个 R1 基础端口（``OpenApiSpecLoaderPort`` / ``OpenApiSpecValidatorPort``）与两个纯领域服务
（``OpenApiSpecLinter`` / ``OpenApiCompatibilityService``）；仅做加载 → 校验 → lint → diff 的用例编排，
不承载任何契约判定规则（规则单一真源在领域层）。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.application.ports.api_contract import (
    BaselineCompatibilitySummary,
    BatchCompatibilityReport,
    SpecCheckReport,
    summarize,
)
from src.domain.exceptions import ValidationError
from src.domain.ports.openapi_spec_loader import OpenApiSpecLoaderPort
from src.domain.ports.openapi_spec_validator import OpenApiSpecValidatorPort
from src.domain.services.openapi_compatibility import OpenApiCompatibilityService
from src.domain.services.openapi_spec_linter import OpenApiSpecLinter
from src.domain.value_objects.api_contract import (
    DEFAULT_BASELINE_WINDOW,
    HTTP_METHODS,
    MAX_BASELINE_WINDOW,
    ApiChange,
    ChangeSeverity,
    CompatibilityReport,
    SpecIdentity,
)


class ApiContractService:
    """API 契约治理编排服务（R2 实现）。"""

    def __init__(
        self,
        *,
        spec_loader: OpenApiSpecLoaderPort,
        spec_validator: OpenApiSpecValidatorPort,
        linter: OpenApiSpecLinter,
        compatibility: OpenApiCompatibilityService,
    ) -> None:
        """初始化编排服务。

        Args:
            spec_loader: R1 规范加载端口
            spec_validator: R1 结构校验端口
            linter: 领域纯净度 linter
            compatibility: 领域兼容性判定引擎
        """
        self._spec_loader = spec_loader
        self._spec_validator = spec_validator
        self._linter = linter
        self._compatibility = compatibility

    async def check_spec(self, source: str, *, enforce_domain_error: bool = True) -> SpecCheckReport:
        """加载 → 结构校验 → 纯净度 lint 的汇总报告。

        Args:
            source: 规范文件路径
            enforce_domain_error: 主规范置真；嵌入微服务规范置假

        Returns:
            规范检查报告
        """
        document = await self._spec_loader.load(source)
        validation = await self._spec_validator.validate(document)
        purity = self._linter.lint(document, enforce_domain_error=enforce_domain_error)
        identity = self._identity(document)
        return SpecCheckReport(
            identity=identity,
            structural_issues=validation.issues,
            purity_issues=purity,
            enforce_domain_error=enforce_domain_error,
            is_valid=validation.is_valid and not purity,
        )

    async def check_compatibility(
        self, current_source: str, baselines_dir: str, *, window: int = DEFAULT_BASELINE_WINDOW
    ) -> BatchCompatibilityReport:
        """以当前规范对窗口内最近 ``window`` 个基线逐对 diff。

        Args:
            current_source: 当前规范文件路径
            baselines_dir: 基线目录
            window: 基线窗口（1 ~ ``MAX_BASELINE_WINDOW``）

        Returns:
            聚合兼容报告

        Raises:
            ValidationError: EXCEPTION_201——``window`` 越界
        """
        if not 1 <= window <= MAX_BASELINE_WINDOW:
            raise ValidationError(
                message="基线窗口越界",
                context={"field": "window", "reason": f"window 须在 1..{MAX_BASELINE_WINDOW}，实际 {window}"},
            )
        current_document = await self._spec_loader.load(current_source)
        baselines = (await self._spec_loader.load_baselines(baselines_dir))[:window]
        summaries: list[BaselineCompatibilitySummary] = []
        breaking: list[ApiChange] = []
        for baseline in baselines:
            report = self._compatibility.diff(current_document, baseline.document)
            summaries.append(summarize(report))
            breaking.extend(change for change in report.changes if change.severity is ChangeSeverity.BREAKING)
        current_version = str((current_document.get("info") or {}).get("version", ""))
        return BatchCompatibilityReport(
            current_version=current_version,
            window=window,
            baselines=tuple(summaries),
            breaking_changes=tuple(breaking),
        )

    def diff(self, current: Mapping[str, Any], baseline: Mapping[str, Any]) -> CompatibilityReport:
        """纯函数委派领域兼容性引擎。

        Args:
            current: 当前规范文档
            baseline: 基线规范文档

        Returns:
            兼容性报告
        """
        return self._compatibility.diff(current, baseline)

    def _identity(self, document: Mapping[str, Any]) -> SpecIdentity:
        paths = document.get("paths") or {}
        operation_count = sum(
            1
            for path_item in paths.values()
            if isinstance(path_item, Mapping)
            for method in HTTP_METHODS
            if isinstance(path_item.get(method), Mapping)
        )
        return SpecIdentity(
            openapi_version=str(document.get("openapi", "")),
            title=str((document.get("info") or {}).get("title", "")),
            api_version=str((document.get("info") or {}).get("version", "")),
            path_count=len(paths),
            operation_count=operation_count,
            pending_operations=self._linter.pending_operations(document),
        )


__all__ = ["ApiContractService"]
