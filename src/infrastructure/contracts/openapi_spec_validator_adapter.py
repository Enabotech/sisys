"""基础设施层 OpenAPI 3.1 结构校验适配器（R3 — Story 7-6）。

实现领域层 ``OpenApiSpecValidatorPort``：经 ``asyncio.to_thread`` 执行版本检查（``openapi == "3.1.0"``）与
``openapi-spec-validator 0.7.2`` 的 ``OpenAPIV31SpecValidator`` 两阶段容错迭代——先 ``schema_validator.iter_errors()``
收集至多 ``MAX_VALIDATION_ISSUES`` 条，仅首阶段零错误再消费 ``root_validator(schema_path)`` 生成器并兜底
``AttributeError`` / ``TypeError`` / ``KeyError``（畸形非 dict 节点）。仅格式化 ``err.absolute_path`` 与截断至
``MAX_ISSUE_MESSAGE_CHARS`` 的 ``err.message``（禁用 ``str(err)``——会嵌入整份文档）。``openapi_spec_validator``
在同步方法体内延迟导入，``ImportError`` 包装为 ``ConfigurationError(101)``。

Author: SISYS Team
"""

from __future__ import annotations

import asyncio
from collections.abc import Hashable, Mapping
from typing import Any, cast

from referencing.exceptions import Unresolvable

from src.domain.exceptions import ConfigurationError, ValidationError
from src.domain.ports.openapi_spec_validator import OpenApiSpecValidatorPort
from src.domain.value_objects.api_contract import (
    MAX_ISSUE_MESSAGE_CHARS,
    MAX_VALIDATION_ISSUES,
    SUPPORTED_OPENAPI_VERSION,
    SpecValidationResult,
)

_COMPONENT = "openapi_spec_validator"


class OpenApiSpecValidatorAdapter(OpenApiSpecValidatorPort):
    """OpenAPI 3.1 两阶段容错结构校验适配器（R3 实现）。"""

    async def validate(self, document: Mapping[str, Any]) -> SpecValidationResult:
        """校验文档的 OpenAPI 3.1 结构合规性（报告态）。

        Args:
            document: 已解析的规范文档映射

        Returns:
            结构校验结果

        Raises:
            ValidationError: EXCEPTION_201——入参非映射
            ConfigurationError: EXCEPTION_101——运行环境缺少 ``openapi-spec-validator``
        """
        if not isinstance(document, Mapping):
            raise ValidationError(message="规范文档须为映射", context={"field": "document", "reason": "validate 入参非映射"})
        return await asyncio.to_thread(self._validate_sync, document)

    def _validate_sync(self, document: Mapping[str, Any]) -> SpecValidationResult:
        openapi_version = str(document.get("openapi", ""))
        raw_info = document.get("info")
        info = raw_info if isinstance(raw_info, Mapping) else {}
        issues: list[str] = []
        if openapi_version != SUPPORTED_OPENAPI_VERSION:
            issues.append(f"/openapi: 版本须为 {SUPPORTED_OPENAPI_VERSION}，实际 {openapi_version!r}")
        validator = self._build_validator(document)
        issues.extend(self._format_errors(self._collect(self._iter_schema_errors, validator, document)))
        if not issues:
            issues.extend(self._format_errors(self._collect(self._consume_root, validator)))
        return SpecValidationResult(
            is_valid=not issues,
            issues=tuple(issues[:MAX_VALIDATION_ISSUES]),
            openapi_version=openapi_version,
            title=str(info.get("title", "")),
            api_version=str(info.get("version", "")),
        )

    @staticmethod
    def _build_validator(document: Mapping[str, Any]) -> Any:
        try:
            from openapi_spec_validator.validation.validators import OpenAPIV31SpecValidator
        except ImportError as exc:
            raise ConfigurationError(message="运行环境缺少 openapi-spec-validator", context={"component": _COMPONENT}) from exc
        return OpenAPIV31SpecValidator(cast(Mapping[Hashable, Any], document))

    @staticmethod
    def _iter_schema_errors(validator: Any, document: Mapping[str, Any]) -> Any:
        return validator.schema_validator.iter_errors(document)

    @staticmethod
    def _consume_root(validator: Any) -> list[Any]:
        return list(validator.root_validator(validator.schema_path))

    @staticmethod
    def _collect(stage: Any, validator: Any, document: Mapping[str, Any] | None = None) -> list[Any]:
        """执行单阶段校验并兜底 ``referencing`` 悬空引用与畸形节点异常（报告态）。"""
        try:
            return list(stage(validator, document) if document is not None else stage(validator))
        except Unresolvable as exc:
            return [_RootFailure(f"/: 悬空或不可解析的 $ref（{exc}）"[:256])]
        except (AttributeError, TypeError, KeyError) as exc:
            return [_RootFailure(f"/: 校验阶段无法完成（{type(exc).__name__}）")]

    @staticmethod
    def _format_errors(errors: Any) -> list[str]:
        formatted: list[str] = []
        for error in errors:
            if isinstance(error, _RootFailure):
                formatted.append(str(error))
            else:
                path = "/" + "/".join(str(part) for part in error.absolute_path)
                formatted.append(f"{path}: {str(error.message)[:MAX_ISSUE_MESSAGE_CHARS]}"[: MAX_ISSUE_MESSAGE_CHARS + 64])
            if len(formatted) >= MAX_VALIDATION_ISSUES:
                break
        return formatted


class _RootFailure:
    """根校验阶段异常的占位错误（携带可读文案）。"""

    def __init__(self, message: str) -> None:
        self._message = message

    def __str__(self) -> str:
        return self._message


__all__ = ["OpenApiSpecValidatorAdapter"]
