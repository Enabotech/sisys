"""Story 7-6 — 基础设施层 R3 适配器单测（YamlOpenApiSpecLoader / OpenApiSpecValidatorAdapter）。

加载器：``.yaml`` / ``.yml`` / ``.json`` / 无扩展名四类分派、YAML 锚点共享引用 deepcopy 解除、目录 → 202、
无读权限（``monkeypatch os.open``，禁 ``chmod``）→ 204、体量超限 / 非 UTF-8 / 根节点非映射 → 201、``load_baselines``
按核心 SemVer 降序、空目录 → 空元组、版本不可解析 → 201；校验器报告态：3.1.0 合法 → ``is_valid``、``3.0.3`` →
``is_valid=False``、多错结构非法 → 多条 ≤ 50、每条 ≤ 256 字符、畸形非 dict 节点不抛 ``AttributeError``、
入参非映射 → 201、缺依赖 → 101（``monkeypatch`` 内部导入函数）。

Author: SISYS Team
"""

from __future__ import annotations

import copy
import importlib
import os
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from src.domain.exceptions import (
    ConfigurationError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from src.domain.value_objects.api_contract import MAX_SPEC_FILE_BYTES


@pytest.fixture
def loader() -> Any:
    """延迟加载 YamlOpenApiSpecLoader 实例。"""
    module = importlib.import_module("src.infrastructure.contracts.yaml_spec_loader")
    return module.YamlOpenApiSpecLoader()


@pytest.fixture
def validator() -> Any:
    """延迟加载 OpenApiSpecValidatorAdapter 实例。"""
    module = importlib.import_module("src.infrastructure.contracts.openapi_spec_validator_adapter")
    return module.OpenApiSpecValidatorAdapter()


_SPEC: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {"title": "sisys API", "version": "0.1.0"},
    "servers": [{"url": "http://localhost:8000/api/v1"}],
    "paths": {
        "/a": {
            "get": {
                "operationId": "getA",
                "summary": "查询",
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}


def _write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def _run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


class TestLoaderDispatch:
    """四类分派与锚点解耦。"""

    @pytest.mark.parametrize("name", ["spec.yaml", "spec.yml"])
    def test_yaml_extensions(self, loader: Any, tmp_path: Path, name: str) -> None:
        """``.yaml`` / ``.yml`` 走 YAML 解析。"""
        path = _write(tmp_path, name, yaml.safe_dump(_SPEC, allow_unicode=True))
        assert _run(loader.load(str(path))) == _SPEC

    def test_json_extension(self, loader: Any, tmp_path: Path) -> None:
        """``.json`` 走 JSON 解析。"""
        import json

        path = _write(tmp_path, "spec.json", json.dumps(_SPEC))
        assert _run(loader.load(str(path))) == _SPEC

    def test_no_extension_sniffing(self, loader: Any, tmp_path: Path) -> None:
        """无扩展名按首非空白字符判定：``{`` → JSON，否则 YAML。"""
        import json

        json_like = _write(tmp_path, "spec-json", "  \n" + json.dumps(_SPEC))
        yaml_like = _write(tmp_path, "spec-yaml", yaml.safe_dump(_SPEC, allow_unicode=True))
        assert _run(loader.load(str(json_like))) == _SPEC
        assert _run(loader.load(str(yaml_like))) == _SPEC

    def test_yaml_anchor_shared_references_deepcopied(self, loader: Any, tmp_path: Path) -> None:
        """YAML 锚点共享的可变节点在返回前已 deepcopy 解除（改一处不串扰另一处）。"""
        text = (
            "openapi: 3.1.0\n"
            "info: {title: sisys API, version: 0.1.0}\n"
            "paths:\n"
            "  /a:\n"
            "    get:\n"
            "      operationId: getA\n"
            "      summary: A\n"
            "      responses: &shared\n"
            '        "200": {description: ok}\n'
            "  /b:\n"
            "    get:\n"
            "      operationId: getB\n"
            "      summary: B\n"
            "      responses: *shared\n"
        )
        document = _run(loader.load(str(_write(tmp_path, "anchor.yaml", text))))
        assert document["paths"]["/a"]["get"]["responses"] is not document["paths"]["/b"]["get"]["responses"]
        document["paths"]["/a"]["get"]["responses"]["200"]["description"] = "changed"
        assert document["paths"]["/b"]["get"]["responses"]["200"]["description"] == "ok"


class TestLoaderGuards:
    """目录 / 权限 / 体量 / 编码 / 根节点守卫。"""

    def test_directory_raises_202(self, loader: Any, tmp_path: Path) -> None:
        """传入目录 → ``NotFoundError(202)``。"""
        with pytest.raises(NotFoundError) as exc_info:
            _run(loader.load(str(tmp_path)))
        assert exc_info.value.code == "EXCEPTION_202"
        assert exc_info.value.context["identifier"] == str(tmp_path)

    def test_missing_file_raises_202(self, loader: Any, tmp_path: Path) -> None:
        """文件不存在 → 202。"""
        with pytest.raises(NotFoundError):
            _run(loader.load(str(tmp_path / "ghost.yaml")))

    def test_unreadable_raises_204_without_chmod(self, loader: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """无读权限 → ``PermissionDeniedError(204)``（``monkeypatch os.open``，禁 ``chmod 000`` 防 CI root 失效）。"""
        path = _write(tmp_path, "locked.yaml", yaml.safe_dump(_SPEC))

        def _deny_open(*args: Any, **kwargs: Any) -> int:
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr("src.infrastructure.contracts.yaml_spec_loader.os.open", _deny_open)
        with pytest.raises(PermissionDeniedError) as exc_info:
            _run(loader.load(str(path)))
        assert exc_info.value.code == "EXCEPTION_204"

    def test_oversized_raises_201(self, loader: Any, tmp_path: Path) -> None:
        """体量超限 → ``ValidationError(201)``（有界读 ``MAX_SPEC_FILE_BYTES + 1`` 判定）。"""
        path = tmp_path / "big.yaml"
        path.write_bytes(b"#" + b"x" * MAX_SPEC_FILE_BYTES)
        with pytest.raises(ValidationError) as exc_info:
            _run(loader.load(str(path)))
        assert exc_info.value.code == "EXCEPTION_201"
        assert "size" in exc_info.value.context["reason"] or "超" in exc_info.value.context["reason"]

    def test_invalid_utf8_raises_201(self, loader: Any, tmp_path: Path) -> None:
        """非 UTF-8 → 201。"""
        path = tmp_path / "bad.yaml"
        path.write_bytes(b"\xff\xfe\x00bad")
        with pytest.raises(ValidationError) as exc_info:
            _run(loader.load(str(path)))
        assert exc_info.value.code == "EXCEPTION_201"

    def test_non_mapping_root_raises_201(self, loader: Any, tmp_path: Path) -> None:
        """根节点为列表 / 标量 → 201。"""
        for content in ("- a\n- b\n", "just a string\n"):
            with pytest.raises(ValidationError):
                _run(loader.load(str(_write(tmp_path, "root.yaml", content))))

    def test_malformed_yaml_raises_201(self, loader: Any, tmp_path: Path) -> None:
        """YAML 语法错误 → 201。"""
        with pytest.raises(ValidationError):
            _run(loader.load(str(_write(tmp_path, "malformed.yaml", "a: [unclosed\n"))))

    def test_fifo_does_not_block(self, loader: Any, tmp_path: Path) -> None:
        """FIFO 非常规文件 → 201（``O_NONBLOCK`` + ``fstat`` 防 TOCTOU 与阻塞）。"""
        if not hasattr(os, "mkfifo"):
            pytest.skip("当前平台不支持 mkfifo")
        fifo = tmp_path / "pipe.yaml"
        os.mkfifo(fifo)
        with pytest.raises(ValidationError):
            _run(loader.load(str(fifo)))


class TestLoadBaselines:
    """基线目录加载。"""

    def test_sorted_descending_by_semver(self, loader: Any, tmp_path: Path) -> None:
        """按核心 SemVer 降序返回 ``(version, document)`` 元组。"""
        for version in ("0.1.0", "0.10.0", "0.2.0", "1.0.0"):
            spec = {**_SPEC, "info": {**_SPEC["info"], "version": version}}
            _write(tmp_path, f"openapi-v{version}.yaml", yaml.safe_dump(spec, allow_unicode=True))
        _write(tmp_path, "ignored.yaml", yaml.safe_dump(_SPEC))
        baselines = _run(loader.load_baselines(str(tmp_path)))
        assert [item.version for item in baselines] == ["1.0.0", "0.10.0", "0.2.0", "0.1.0"]
        assert all(item.document["info"]["version"] == item.version for item in baselines)

    def test_empty_directory_returns_empty(self, loader: Any, tmp_path: Path) -> None:
        """空目录 → 空元组。"""
        assert _run(loader.load_baselines(str(tmp_path))) == ()

    def test_missing_directory_raises_202(self, loader: Any, tmp_path: Path) -> None:
        """目录不存在 → 202。"""
        with pytest.raises(NotFoundError):
            _run(loader.load_baselines(str(tmp_path / "ghost")))

    def test_unparseable_version_raises_201(self, loader: Any, tmp_path: Path) -> None:
        """文件名版本不可解析（前导零）→ 201。"""
        _write(tmp_path, "openapi-v01.0.0.yaml", yaml.safe_dump(_SPEC))
        with pytest.raises(ValidationError):
            _run(loader.load_baselines(str(tmp_path)))

    def test_unreadable_directory_raises_204(self, loader: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """目录无读权限（迭代抛 PermissionError）→ 204。"""

        def _deny_iterdir(self: Any) -> Any:
            raise PermissionError(13, "Permission denied", str(tmp_path))

        monkeypatch.setattr("pathlib.Path.iterdir", _deny_iterdir)
        with pytest.raises(PermissionDeniedError):
            _run(loader.load_baselines(str(tmp_path)))


class TestValidatorAdapter:
    """校验适配器报告态。"""

    def test_valid_document(self, validator: Any) -> None:
        """3.1.0 合法文档 → ``is_valid=True`` 且元信息回填。"""
        result = _run(validator.validate(_SPEC))
        assert result.is_valid is True
        assert result.issues == ()
        assert (result.openapi_version, result.title, result.api_version) == ("3.1.0", "sisys API", "0.1.0")

    def test_wrong_openapi_version(self, validator: Any) -> None:
        """``openapi: 3.0.3`` → ``is_valid=False`` 且问题文案含版本。"""
        result = _run(validator.validate({**_SPEC, "openapi": "3.0.3"}))
        assert result.is_valid is False
        assert any("3.1.0" in issue for issue in result.issues)

    def test_multiple_structural_issues_collected(self, validator: Any) -> None:
        """多错结构非法 → 收集多条（≤ 50），每条 ≤ 256 字符且不含整份文档。"""
        paths = {f"/p{index}": {"get": {"responses": "bad"}} for index in range(60)}
        result = _run(validator.validate({**_SPEC, "paths": paths}))
        assert result.is_valid is False
        assert 1 <= len(result.issues) <= 50
        assert all(len(issue) <= 256 for issue in result.issues)
        assert all("/p0" not in issue or "/p59" not in issue for issue in result.issues)

    def test_malformed_node_does_not_raise(self, validator: Any) -> None:
        """畸形非 dict 节点（``responses: "bad"``）不抛 ``AttributeError``，返回可读错误。"""
        result = _run(validator.validate({**_SPEC, "paths": {"/a": {"get": {"responses": "bad"}}}}))
        assert result.is_valid is False
        assert any("responses" in issue for issue in result.issues)

    def test_missing_paths_reported(self, validator: Any) -> None:
        """缺 ``paths`` → 不可读的整份文档回显不出现（截断至 256）。"""
        result = _run(validator.validate({"openapi": "3.1.0", "info": {"title": "t", "version": "0.1.0"}}))
        assert result.is_valid is False
        assert all(len(issue) <= 256 for issue in result.issues)

    def test_non_mapping_input_raises_201(self, validator: Any) -> None:
        """入参非映射 → ``ValidationError(201)``。"""
        with pytest.raises(ValidationError):
            _run(validator.validate(cast(Any, "not-a-mapping")))

    def test_missing_dependency_raises_101(self, validator: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        """运行环境缺少 ``openapi-spec-validator`` → ``ConfigurationError(101)``。"""
        import builtins

        real_import = builtins.__import__

        def _deny(name: str, *args: Any, **kwargs: Any) -> Any:
            if name.startswith("openapi_spec_validator"):
                raise ImportError(f"No module named {name!r}")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _deny)
        with pytest.raises(ConfigurationError) as exc_info:
            _run(validator.validate(_SPEC))
        assert exc_info.value.code == "EXCEPTION_101"
        assert exc_info.value.context["component"] == "openapi_spec_validator"

    def test_issues_have_path_prefix(self, validator: Any) -> None:
        """问题文案以 JSON Pointer 风格路径前缀（``/paths/~1a/get/responses``）。"""
        result = _run(validator.validate({**_SPEC, "paths": {"/a": {"get": {"responses": "bad"}}}}))
        assert any(issue.startswith("/") for issue in result.issues)


class TestAdapterPurity:
    """适配器顶层零重库导入、延迟导入经 ``asyncio.to_thread``。"""

    def test_loader_imports_yaml_lazily(self) -> None:
        """``yaml`` 在适配器同步方法体内延迟导入（模块顶层不出现）。"""
        import ast

        path = Path("src/infrastructure/contracts/yaml_spec_loader.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top_level = {alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names}
        top_level |= {(node.module or "") for node in tree.body if isinstance(node, ast.ImportFrom)}
        assert not any(name.startswith("yaml") for name in top_level)

    def test_validator_imports_library_lazily(self) -> None:
        """``openapi_spec_validator`` 在适配器同步方法体内延迟导入。"""
        import ast

        path = Path("src/infrastructure/contracts/openapi_spec_validator_adapter.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = {(node.module or "") for node in tree.body if isinstance(node, ast.ImportFrom)}
        modules |= {alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names}
        assert not any(name.startswith("openapi_spec_validator") for name in modules)
        assert not any(name.startswith("src.interfaces") for name in modules)

    def test_package_exports(self) -> None:
        """``src.infrastructure.contracts`` 包导出两适配器。"""
        import src.infrastructure.contracts as package

        assert {"YamlOpenApiSpecLoader", "OpenApiSpecValidatorAdapter"} <= set(package.__all__)


class TestValidatorTwoStageGuard:
    """两阶段容错白盒：根校验阶段对畸形节点抛 ``TypeError`` / ``AttributeError`` / ``KeyError`` 时返回占位错误而非崩溃。"""

    def test_consume_root_catches_malformed_node(self, validator: Any) -> None:
        """``schema: "bad"`` 的文档在根阶段抛 ``TypeError`` → ``_collect`` 兜底返回占位错误。"""
        document = copy.deepcopy(_SPEC)
        document["paths"]["/a"]["get"]["responses"]["200"] = {
            "description": "ok",
            "content": {"application/json": {"schema": "bad"}},
        }
        stage_one = validator._build_validator(document)
        root_errors = validator._collect(validator._consume_root, stage_one)
        assert root_errors and all(str(item).startswith("/: 校验阶段无法完成") for item in root_errors)
        result = _run(validator.validate(document))
        assert result.is_valid is False


class TestValidatorDanglingRefIsReported:
    """悬空 ``$ref``（``referencing`` 抛 ``PointerToNowhere``）须以报告态返回问题而非抛异常。"""

    def test_dangling_ref_reported_as_issue(self, validator: Any) -> None:
        """``$ref`` 指向不存在的组件 → ``is_valid=False`` 且问题文案含指针路径。"""
        document = copy.deepcopy(_SPEC)
        document["paths"]["/a"]["get"]["responses"]["404"] = {
            "description": "x",
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Ghost"}}},
        }
        result = _run(validator.validate(document))
        assert result.is_valid is False
        assert any("/components/schemas/Ghost" in issue for issue in result.issues)
