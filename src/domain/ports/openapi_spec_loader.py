"""领域层 OpenAPI 规范加载基础端口（R1 — Story 7-6）。

以异步签名隔离「YAML/JSON 文件读取与解析」技术细节（支持未来替换为 Redocly / 远程规范仓库等同类实现而不动
上层），并经 ``LoadedSpec`` 承载已解除锚点共享引用的解析文档。

Author: SISYS Team
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

from src.domain.value_objects.api_contract import LoadedSpec


@runtime_checkable
class OpenApiSpecLoaderPort(Protocol):
    """OpenAPI 规范文件加载基础端口（R1 抽象）。"""

    async def load(self, source: str) -> Mapping[str, Any]:
        """读取本地规范文件并解析为映射（按扩展名 ``.yaml`` / ``.yml`` / ``.json`` 分派；无扩展名时首非空白字符判定）。

        Args:
            source: 规范文件路径

        Returns:
            已 ``copy.deepcopy`` 解除 YAML 锚点共享引用的解析文档；调用方不得变更

        Raises:
            NotFoundError: EXCEPTION_202——文件不存在或传入路径是目录
            PermissionDeniedError: EXCEPTION_204——无读权限
            ValidationError: EXCEPTION_201——大小超限 / 非 UTF-8 / 根节点非映射 / 解析失败
        """
        ...

    async def load_baselines(self, directory: str) -> tuple[LoadedSpec, ...]:
        """读取目录下 ``openapi-v*.yaml`` 基线并按核心 SemVer 降序返回。

        Args:
            directory: 基线目录路径

        Returns:
            ``(version, document)`` 元组序列；空目录返回空元组

        Raises:
            NotFoundError: EXCEPTION_202——目录不存在
            PermissionDeniedError: EXCEPTION_204——无读权限
            ValidationError: EXCEPTION_201——文件名版本不可解析
        """
        ...


__all__ = ["OpenApiSpecLoaderPort"]
