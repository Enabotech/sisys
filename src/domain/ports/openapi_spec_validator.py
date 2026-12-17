"""领域层 OpenAPI 规范结构校验基础端口（R1 — Story 7-6）。

以异步签名隔离「OpenAPI 3.1 结构校验」技术细节（``openapi-spec-validator`` 或未来同类实现），报告态返回
``SpecValidationResult``。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

from src.domain.value_objects.api_contract import SpecValidationResult


@runtime_checkable
class OpenApiSpecValidatorPort(Protocol):
    """OpenAPI 3.1 规范结构校验基础端口（R1 抽象）。"""

    async def validate(self, document: Mapping[str, Any]) -> SpecValidationResult:
        """校验文档的 OpenAPI 3.1 结构合规性（报告态：结构违规返回 ``is_valid=False`` 而非抛异常）。

        Args:
            document: 已解析的规范文档映射

        Returns:
            结构校验结果（问题列表上限 50 条、单条 ≤ 256 字符）

        Raises:
            ValidationError: EXCEPTION_201——入参非映射
            ConfigurationError: EXCEPTION_101——运行环境缺少校验依赖
        """
        ...


__all__ = ["OpenApiSpecValidatorPort"]
