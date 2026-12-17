"""基础设施层 YAML/JSON OpenAPI 规范加载器（R3 — Story 7-6）。

实现领域层 ``OpenApiSpecLoaderPort``：经 ``asyncio.to_thread`` 读取本地规范文件并解析为映射；
``yaml.safe_load``（禁 ``unsafe_load``）+ 返回前递归结构拷贝解除 YAML 锚点共享引用（``copy.deepcopy`` 的 memo 语义会
保留同一文档内别名对象的同一性，故不采用）；有界读
``MAX_SPEC_FILE_BYTES + 1`` 判超限；``os.open(O_RDONLY | O_NONBLOCK)`` + ``fstat`` 验 ``S_ISREG`` 后
``os.fdopen``，消除 FIFO 阻塞与 TOCTOU（沿用 Story 7-5 ``audit-html`` 先例）。``yaml`` 在同步方法体内延迟导入。

Author: SISYS Team
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from src.domain.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from src.domain.ports.openapi_spec_loader import OpenApiSpecLoaderPort
from src.domain.value_objects.api_contract import MAX_SPEC_FILE_BYTES, LoadedSpec, parse_api_version

_BASELINE_PREFIX = "openapi-v"
_YAML_EXTENSIONS = frozenset({".yaml", ".yml"})
_JSON_EXTENSIONS = frozenset({".json"})


class YamlOpenApiSpecLoader(OpenApiSpecLoaderPort):
    """YAML/JSON 规范文件加载器（R3 实现）。"""

    async def load(self, source: str) -> Mapping[str, Any]:
        """读取本地规范文件并解析为映射（按扩展名分派；返回前递归结构拷贝解除锚点共享引用）。"

        Args:
            source: 规范文件路径

        Returns:
            解析后的映射

        Raises:
            NotFoundError: EXCEPTION_202——文件不存在或路径是目录
            PermissionDeniedError: EXCEPTION_204——无读权限
            ValidationError: EXCEPTION_201——非常规文件 / 体量超限 / 非 UTF-8 / 解析失败 / 根节点非映射
        """
        return await asyncio.to_thread(self._load_sync, source)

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
        return await asyncio.to_thread(self._load_baselines_sync, directory)

    def _load_sync(self, source: str) -> Mapping[str, Any]:
        path = Path(source)
        if not path.exists():
            raise self._not_found(source)
        if path.is_dir():
            raise self._not_found(source, reason="路径是目录，须传入规范文件")
        text = self._read_bounded(path)
        return cast(Mapping[str, Any], _unshare(self._parse(text, path)))

    def _load_baselines_sync(self, directory: str) -> tuple[LoadedSpec, ...]:
        path = Path(directory)
        if not path.exists():
            raise self._not_found(directory, reason="基线目录不存在")
        try:
            candidates = sorted(item for item in path.iterdir() if item.name.startswith(_BASELINE_PREFIX))
        except PermissionError as exc:
            raise self._permission_denied(directory) from exc
        loaded: list[tuple[tuple[int, int, int], LoadedSpec]] = []
        for item in candidates:
            version = item.stem[len(_BASELINE_PREFIX) :]
            if not version:
                continue
            loaded.append((parse_api_version(version), LoadedSpec(version=version, document=self._load_sync(str(item)))))
        loaded.sort(key=lambda pair: pair[0], reverse=True)
        return tuple(spec for _, spec in loaded)

    def _read_bounded(self, path: Path) -> str:
        try:
            fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        except PermissionError as exc:
            raise self._permission_denied(str(path)) from exc
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValidationError(
                    message="规范文件须为常规文件",
                    context={"field": "source", "reason": f"非常规文件: {path.name}"},
                )
            with os.fdopen(fd, "rb") as handle:
                data = handle.read(MAX_SPEC_FILE_BYTES + 1)
        except PermissionError as exc:
            raise self._permission_denied(str(path)) from exc
        if len(data) > MAX_SPEC_FILE_BYTES:
            raise ValidationError(
                message="规范文件体量超限",
                context={"field": "source", "reason": f"size exceeds {MAX_SPEC_FILE_BYTES} bytes: {path.name}"},
            )
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError(
                message="规范文件须为 UTF-8 编码",
                context={"field": "source", "reason": f"invalid utf8: {path.name}"},
            ) from exc

    def _parse(self, text: str, path: Path) -> Mapping[str, Any]:
        suffix = path.suffix.lower()
        as_json = suffix in _JSON_EXTENSIONS or (suffix not in _YAML_EXTENSIONS and text.lstrip().startswith("{"))
        try:
            document = json.loads(text) if as_json else self._safe_yaml_load(text)
        except Exception as exc:
            raise ValidationError(
                message="规范文件解析失败",
                context={"field": "source", "reason": f"parse error: {type(exc).__name__}: {str(exc)[:128]}"},
            ) from exc
        if not isinstance(document, Mapping):
            raise ValidationError(
                message="规范根节点须为映射",
                context={"field": "source", "reason": f"root is {type(document).__name__}: {path.name}"},
            )
        return document

    @staticmethod
    def _safe_yaml_load(text: str) -> Any:
        import yaml

        return yaml.safe_load(text)

    @staticmethod
    def _not_found(identifier: str, *, reason: str = "规范文件不存在") -> NotFoundError:
        return NotFoundError(message=reason, context={"resource": "openapi_spec", "identifier": identifier})

    @staticmethod
    def _permission_denied(identifier: str) -> PermissionDeniedError:
        return PermissionDeniedError(
            message="规范文件无读权限",
            context={"resource": "openapi_spec", "identifier": identifier},
        )


def _unshare(node: Any) -> Any:
    """递归结构拷贝：每个节点独立新建，彻底解除 YAML 锚点别名的共享引用。"""
    if isinstance(node, Mapping):
        return {key: _unshare(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_unshare(item) for item in node]
    return node


__all__ = ["YamlOpenApiSpecLoader"]
