"""基础设施层 API 契约治理端口装配工厂（Story 7-6）。

遵循组合根零私有工厂函数纪律：三个 ``build_*(resolver)`` 装配工厂以函数对象引用登记于 ``PortSpec.impl``
（天然幂等——不重蹈 ``lambda`` 工厂二次 ``bootstrap()`` 抛 ``ConflictError`` 的历史陷阱），参数名统一为 ``resolver``
以匹配 ``Resolver._instantiate`` 的 ``spec.impl(resolver=self)`` 关键字契约。重模块在函数体内延迟导入。

Author: SISYS Team
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.application.services.api_contract_service import ApiContractService
    from src.infrastructure.contracts.openapi_spec_validator_adapter import OpenApiSpecValidatorAdapter
    from src.infrastructure.contracts.yaml_spec_loader import YamlOpenApiSpecLoader


def build_openapi_spec_loader(resolver: Any) -> YamlOpenApiSpecLoader:
    """构造 YAML/JSON 规范加载器（无依赖，构造期零解析）。

    Args:
        resolver: 端口解析器实例（由 ``Resolver._instantiate`` 以关键字 ``resolver`` 注入）

    Returns:
        实现 ``OpenApiSpecLoaderPort`` 的加载器实例
    """
    from src.infrastructure.contracts.yaml_spec_loader import YamlOpenApiSpecLoader

    _ = resolver
    return YamlOpenApiSpecLoader()


def build_openapi_spec_validator(resolver: Any) -> OpenApiSpecValidatorAdapter:
    """构造 OpenAPI 3.1 两阶段容错校验适配器（无依赖，构造期零解析）。

    Args:
        resolver: 端口解析器实例

    Returns:
        实现 ``OpenApiSpecValidatorPort`` 的校验适配器实例
    """
    from src.infrastructure.contracts.openapi_spec_validator_adapter import OpenApiSpecValidatorAdapter

    _ = resolver
    return OpenApiSpecValidatorAdapter()


def build_api_contract_service(resolver: Any) -> ApiContractService:
    """构造契约治理应用服务（组合注入两个 R1 端口与两个领域服务）。

    Args:
        resolver: 端口解析器实例

    Returns:
        实现 ``ApiContractServicePort`` 的应用服务实例
    """
    from src.application.services.api_contract_service import ApiContractService
    from src.domain.services.openapi_compatibility import OpenApiCompatibilityService
    from src.domain.services.openapi_spec_linter import OpenApiSpecLinter

    return ApiContractService(
        spec_loader=resolver.resolve("openapi_spec_loader"),
        spec_validator=resolver.resolve("openapi_spec_validator"),
        linter=OpenApiSpecLinter(),
        compatibility=OpenApiCompatibilityService(),
    )


__all__ = ["build_api_contract_service", "build_openapi_spec_loader", "build_openapi_spec_validator"]
