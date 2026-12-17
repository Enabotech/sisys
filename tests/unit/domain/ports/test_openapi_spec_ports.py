"""Story 7-6 — 领域层 R1 基础端口契约单测（OpenApiSpecLoaderPort / OpenApiSpecValidatorPort）。

覆盖：``@runtime_checkable``、方法集（加载端口 ``load`` / ``load_baselines``；校验端口 ``validate``）、全部方法为
协程函数、参数签名与返回注解、手写薄实现可被 ``isinstance`` 识别、Protocol 方法不可直接调用（``...`` 占位）、
模块顶层零第三方依赖。

Author: SISYS Team
"""

from __future__ import annotations

import ast
import inspect
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture(params=["src.domain.ports.openapi_spec_loader", "src.domain.ports.openapi_spec_validator"])
def module(request: pytest.FixtureRequest) -> Any:
    """延迟加载两个待建端口模块（未落地时红=运行期 ModuleNotFoundError）。"""
    import importlib

    return importlib.import_module(request.param)


@pytest.fixture
def loader_port() -> Any:
    """延迟加载 OpenApiSpecLoaderPort。"""
    import importlib

    return getattr(importlib.import_module("src.domain.ports.openapi_spec_loader"), "OpenApiSpecLoaderPort")


@pytest.fixture
def validator_port() -> Any:
    """延迟加载 OpenApiSpecValidatorPort。"""
    import importlib

    return getattr(importlib.import_module("src.domain.ports.openapi_spec_validator"), "OpenApiSpecValidatorPort")


def _source_of(obj: Any) -> str:
    """读取对象所属模块源码（文件缺失即断言失败）。"""
    path = inspect.getsourcefile(obj)
    assert path is not None, obj
    return Path(path).read_text(encoding="utf-8")


def _public_methods(protocol: Any) -> dict[str, Any]:
    return {name: member for name, member in vars(protocol).items() if not name.startswith("_") and callable(member)}


class TestLoaderPortContract:
    """OpenApiSpecLoaderPort 契约。"""

    def test_runtime_checkable_and_methods(self, loader_port: Any) -> None:
        """``@runtime_checkable``；公开方法恰 ``load`` / ``load_baselines`` 且均为协程函数。"""
        assert getattr(loader_port, "_is_runtime_protocol", False) is True
        methods = _public_methods(loader_port)
        assert set(methods) == {"load", "load_baselines"}
        for name, member in methods.items():
            assert inspect.iscoroutinefunction(member), name

    def test_signatures(self, loader_port: Any) -> None:
        """``load(source)`` 与 ``load_baselines(directory)`` 参数名与返回注解。"""
        load = inspect.signature(loader_port.load)
        assert list(load.parameters) == ["self", "source"]
        assert "Mapping" in str(load.return_annotation)
        baselines = inspect.signature(loader_port.load_baselines)
        assert list(baselines.parameters) == ["self", "directory"]
        assert "tuple" in str(baselines.return_annotation) and "LoadedSpec" in str(baselines.return_annotation)

    def test_handwritten_impl_satisfies_protocol(self, loader_port: Any) -> None:
        """手写薄实现被 ``isinstance`` 识别；缺任一方法即不识别。"""
        from src.domain.value_objects.api_contract import LoadedSpec

        class _Impl:
            async def load(self, source: str) -> Mapping[str, Any]:
                return {"openapi": "3.1.0", "source": source}

            async def load_baselines(self, directory: str) -> tuple[LoadedSpec, ...]:
                return ()

        assert isinstance(_Impl(), loader_port)

        class _Incomplete:
            async def load(self, source: str) -> Mapping[str, Any]:
                return {}

        assert not isinstance(_Incomplete(), loader_port)

    def test_protocol_method_body_is_ellipsis(self, loader_port: Any) -> None:
        """Protocol 方法体为 ``...`` 占位（禁止在端口内写实现）。"""
        tree = ast.parse(_source_of(loader_port))
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and not node.name.startswith("_"):
                body = list(node.body)
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    body = body[1:]
                assert len(body) == 1
                first = body[0]
                assert isinstance(first, ast.Expr)
                assert isinstance(first.value, ast.Constant)
                assert first.value.value is ...


class TestValidatorPortContract:
    """OpenApiSpecValidatorPort 契约。"""

    def test_runtime_checkable_and_method(self, validator_port: Any) -> None:
        """``@runtime_checkable``；公开方法恰 ``validate`` 且为协程函数。"""
        assert getattr(validator_port, "_is_runtime_protocol", False) is True
        methods = _public_methods(validator_port)
        assert set(methods) == {"validate"}
        assert inspect.iscoroutinefunction(methods["validate"])

    def test_signature(self, validator_port: Any) -> None:
        """``validate(document)`` 返回 ``SpecValidationResult``。"""
        validate = inspect.signature(validator_port.validate)
        assert list(validate.parameters) == ["self", "document"]
        assert "SpecValidationResult" in str(validate.return_annotation)

    def test_handwritten_impl_satisfies_protocol(self, validator_port: Any) -> None:
        """手写薄实现被 ``isinstance`` 识别。"""
        from src.domain.value_objects.api_contract import SpecValidationResult

        class _Impl:
            async def validate(self, document: Mapping[str, Any]) -> SpecValidationResult:
                return SpecValidationResult(True, ())

        assert isinstance(_Impl(), validator_port)


class TestPortModulePurity:
    """两个端口模块顶层零第三方依赖、零 ``src.application`` / ``src.infrastructure`` / ``src.interfaces`` 导入。"""

    def test_imports_only_stdlib_and_domain(self, module: Any) -> None:
        """AST import 扫描：仅标准库与 ``src.domain``。"""
        for node in ast.walk(ast.parse(_source_of(module))):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root in sys.stdlib_module_names or root == "src", alias.name
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root in sys.stdlib_module_names or root == "src" or node.level > 0, node.module
                assert not (node.module or "").startswith(("src.application", "src.infrastructure", "src.interfaces"))

    def test_exports_only_port(self, module: Any) -> None:
        """``__all__`` 仅导出端口类。"""
        assert len(module.__all__) == 1
        assert module.__all__[0].endswith("Port")
