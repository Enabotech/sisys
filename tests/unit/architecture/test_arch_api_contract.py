"""SDD 架构约束验证测试——API 契约治理（Story 7-6 — AC-8 / W-14）。

- Task 11.4 落位 ``TestToolchainHooksReachable`` / ``TestMakefileTargetsReachable`` / ``TestValidateSchemasScript``：
  pre-commit 三 ``pre-push`` 钩子、Makefile 目标与 ``scripts/tools/validate_schemas.py`` 全部指向真实路径且可执行
  （此前 ``validate-openapi`` 指向不存在的 ``openapi/openapi.yaml``、``pytest-bdd`` 指向不存在的 ``tests/features/``
  并携带无效 ``--bdd-verbose``、``validate-schemas`` 带 ``types: [python]`` 致纯规范改动永不触发）。
- Task 13 落位分层白盒（验证器 A）、顶层 import 判环与验证器自检、CLI 轻量（验证器 B）与 ``W-01``~``W-14``
  接线清单双向对账；``TestCoverageGatesInterfacesTier`` 守卫接口层 ≥85% 覆盖率档位（Task 11.7）。

Author: SISYS Team
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.unit.architecture.test_arch_accessibility import _find_cycle, _iter_full_imports

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PRE_COMMIT = _REPO_ROOT / ".pre-commit-config.yaml"
_MAKEFILE = _REPO_ROOT / "Makefile"
_VALIDATE_SCRIPT = _REPO_ROOT / "scripts" / "tools" / "validate_schemas.py"
_MAIN_SPEC = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
_EMBEDDING_SPEC = _REPO_ROOT / "docs" / "api" / "openapi-embedding.yaml"
_BASELINE_SPEC = _REPO_ROOT / "docs" / "api" / "baselines" / "openapi-v0.1.0.yaml"
_SDD_HOOKS = ("validate-schemas", "validate-openapi", "pytest-bdd")


def _hooks() -> dict[str, dict[str, Any]]:
    """解析 pre-commit 配置为 ``id → hook`` 映射。"""
    config = yaml.safe_load(_PRE_COMMIT.read_text(encoding="utf-8"))
    return {hook["id"]: hook for repo in config["repos"] for hook in repo.get("hooks", [])}


def _makefile_targets() -> dict[str, list[str]]:
    """解析 Makefile 为 ``目标 → 行列表``（目标行余部 + 缩进命令体；含 ``.PHONY`` / ``help`` 等特殊目标）。"""
    targets: dict[str, list[str]] = {}
    current: str | None = None
    for line in _MAKEFILE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+):\s*(.*)$", line)
        if match:
            current = match.group(1)
            targets.setdefault(current, [])
            if match.group(2).strip():
                targets[current].append(match.group(2).strip())
            continue
        if current is not None and line.startswith("\t"):
            targets[current].append(line[1:])
    return targets


class TestToolchainHooksReachable:
    """W-14：pre-commit 三 ``pre-push`` 钩子与 Makefile 目标指向真实路径且可执行。"""

    @pytest.mark.parametrize("hook_id", _SDD_HOOKS)
    def test_sdd_hooks_run_at_pre_push_stage(self, hook_id: str) -> None:
        """三个 SDD 钩子统一 ``stages: [pre-push]``（``push`` 为旧别名，显式规范名防误读）。"""
        assert _hooks()[hook_id]["stages"] == ["pre-push"], hook_id

    def test_validate_schemas_hook_has_no_python_type_filter_and_script_exists(self) -> None:
        """``validate-schemas`` 不带 ``types: [python]``（纯规范/事件改动同样触发）且入口脚本真实存在。"""
        hook = _hooks()["validate-schemas"]
        assert "types" not in hook
        assert hook["entry"].endswith("scripts/tools/validate_schemas.py")
        assert _VALIDATE_SCRIPT.is_file()

    def test_validate_openapi_hook_points_to_real_spec_files(self) -> None:
        """``validate-openapi`` 经 ``poetry run openapi-spec-validator`` 校验主规范、嵌入规范与首版基线。"""
        entry = _hooks()["validate-openapi"]["entry"]
        assert entry.startswith("poetry run openapi-spec-validator")
        referenced = [part for part in entry.split() if part.endswith(".yaml")]
        assert {_MAIN_SPEC, _EMBEDDING_SPEC, _BASELINE_SPEC} <= {_REPO_ROOT / part for part in referenced}
        for path in referenced:
            assert (_REPO_ROOT / path).is_file(), path

    def test_pytest_bdd_hook_collects_acceptance_with_clean_addopts(self) -> None:
        """``pytest-bdd`` 对 ``tests/acceptance`` 收集，绕过全局 ``--cov``/``-n auto`` 且不含无效 ``--bdd-verbose``。"""
        entry = _hooks()["pytest-bdd"]["entry"]
        assert "-o addopts=" in entry and "--strict-markers" in entry
        assert "--bdd-verbose" not in entry
        assert "tests/acceptance" in entry
        assert (_REPO_ROOT / "tests" / "acceptance").is_dir()
        assert "tests/features/" not in entry


class TestMakefileTargetsReachable:
    """Makefile：``validate-*`` / ``test-contracts`` / ``test-bdd`` 经 ``$(POETRY) run``、路径真实、登记完备。"""

    def test_targets_are_registered_phony_and_in_help(self) -> None:
        """五个目标均登记于 ``.PHONY`` 且 ``help:`` 自描述可达。"""
        targets = _makefile_targets()
        phony = " ".join(targets.get(".PHONY", []))
        help_text = "\n".join(targets.get("help", []))
        for name in ("validate-schemas", "validate-openapi", "validate-contracts", "test-contracts", "test-bdd"):
            assert name in targets, name
            assert re.search(rf"\b{name}\b", phony), f"{name} 未登记 .PHONY"
            assert f"make {name}" in help_text, f"{name} 未登记 help:"

    def test_targets_use_poetry_run_and_real_paths(self) -> None:
        """命令体统一经 ``$(POETRY) run``，引用路径真实存在，不再依赖 ``localhost:8000`` 与无效选项。"""
        targets = _makefile_targets()
        bodies = {
            name: "\n".join(targets[name])
            for name in ("validate-schemas", "validate-openapi", "validate-contracts", "test-contracts", "test-bdd")
        }
        assert "$(POETRY) run python scripts/tools/validate_schemas.py" in bodies["validate-schemas"]
        assert (
            "$(POETRY) run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml"
            in bodies["validate-openapi"]
        )
        assert "docs/api/baselines/openapi-v0.1.0.yaml" in bodies["validate-openapi"]
        assert "$(POETRY) run pytest tests/contracts/test_api_contract_*.py" in bodies["validate-contracts"]
        assert "$(POETRY) run pytest tests/contracts/" in bodies["test-contracts"]
        assert "$(POETRY) run pytest tests/acceptance/ -v" in bodies["test-bdd"]
        for name, body in bodies.items():
            assert "$(PYTHON)" not in body and "$(SCHEMATHESIS)" not in body and "$(OPENAPI_VALIDATOR)" not in body, name
            assert "localhost:8000" not in body and "--bdd-verbose" not in body and "openapi/openapi.yaml" not in body, name
        assert "schemathesis run" not in bodies["validate-contracts"]
        assert "--fixups" not in bodies["validate-contracts"]


def _load_tool() -> Any:
    """以文件路径加载 ``validate_schemas.py`` 为模块对象（非包内模块，经 ``spec_from_file_location``）。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("validate_schemas_tool", _VALIDATE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestValidateSchemasScript:
    """``validate_schemas.py`` 薄入口：串联 R2 ``check_spec`` 与领域事件注册校验；破坏性样本非零退出。"""

    def test_main_specs_pass_with_zero_exit(self, capsys: pytest.CaptureFixture[str]) -> None:
        """缺省对主规范（严格）与嵌入规范（宽松）校验通过并核对事件注册 53，退出 0."""
        exit_code = _load_tool().main([])
        assert exit_code == 0
        output = capsys.readouterr().out
        assert "sisys API" in output and "sisys Embedding API" in output
        assert "53" in output

    def test_broken_spec_sample_exits_non_zero(self, tmp_path: Path) -> None:
        """以 ``tmp_path`` 破坏性样本（缺 ``info``、悬空 ``$ref``、遗留 ``nullable: true``）调用 ``main`` → 非零退出."""
        broken = tmp_path / "broken.yaml"
        broken.write_text(
            """openapi: 3.1.0
paths:
  /x:
    get:
      operationId: getX
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Missing'
        '400':
          description: bad
          content:
            application/json:
              schema:
                type: object
                nullable: true
                properties:
                  detail:
                    type: string
""",
            encoding="utf-8",
        )
        assert _load_tool().main(["--spec", str(broken)]) != 0

    def test_unknown_registered_event_count_is_reported(self) -> None:
        """``--expect-events`` 与包级注册数不符 → 非零退出（注册完整性绊线）。"""
        assert _load_tool().main(["--spec", str(_MAIN_SPEC), "--expect-events", "52"]) != 0

    def test_foreign_test_event_does_not_break_package_check(self) -> None:
        """注册表混入测试代码定义的事件（存量单测模块级定义形态）→ 包级集合相等仍成立，退出 0。"""
        from dataclasses import field

        from src.domain.events import DomainEvent

        class _ForeignEvent(DomainEvent):
            event_type: str = field(default="ScriptForeignEvent", init=False)

        try:
            assert "ScriptForeignEvent" in DomainEvent._registry
            assert _load_tool().main(["--spec", str(_MAIN_SPEC)]) == 0
        finally:
            DomainEvent._registry.pop("ScriptForeignEvent", None)

    def test_stale_package_event_entry_is_reported(self) -> None:
        """包内定义之外的残留注册项（如已删除事件类的注册）→ 集合不等，非零退出并报告「多余注册」。"""
        from dataclasses import field

        from src.domain.events import DomainEvent

        class _GhostEvent(DomainEvent):
            event_type: str = field(default="GhostEvent", init=False)

        _GhostEvent.__module__ = "src.domain.events.ghost_events"
        try:
            assert _load_tool().main(["--spec", str(_MAIN_SPEC)]) != 0
        finally:
            DomainEvent._registry.pop("GhostEvent", None)


class TestDomainEventRegistryIsolation:
    """W-11 配套：模块级测试事件不跨模块泄漏（session 暂存 + module 按需回填）与静态事件扫描的正确性。"""

    def test_static_event_scan_matches_package_registry(self) -> None:
        """脚本的 AST 扫描（含 ``field(default="X", init=False)`` 形态）恰为 53 且与包内注册键集合相等。"""
        from src.domain.events import DomainEvent

        defined = _load_tool().expected_events()
        registered = {key for key, cls in DomainEvent._registry.items() if cls.__module__.startswith("src.domain.events")}
        assert len(defined) == 53
        assert defined == registered

    def test_stash_pops_only_test_owned_entries_and_restore_roundtrips(self) -> None:
        """暂存仅弹出 ``tests.*`` 定义/登记的条目（生产事件不动），还原后原样回位。"""
        from dataclasses import field

        from src.domain.events import DomainEvent
        from tests.fixtures import restore_test_domain_events, stash_test_domain_events, test_owned_domain_events

        class _IsolationProbe(DomainEvent):
            event_type: str = field(default="ContractIsolationProbe", init=False)

        try:
            production_before = {key: cls for key, cls in DomainEvent._registry.items() if key != "ContractIsolationProbe"}
            assert set(test_owned_domain_events()) == {"ContractIsolationProbe"}

            stashed = stash_test_domain_events()

            assert stashed == {"ContractIsolationProbe": _IsolationProbe}
            assert "ContractIsolationProbe" not in DomainEvent._registry
            assert {key: cls for key, cls in DomainEvent._registry.items()} == production_before
            restore_test_domain_events(stashed)
            assert DomainEvent._registry["ContractIsolationProbe"] is _IsolationProbe
        finally:
            DomainEvent._registry.pop("ContractIsolationProbe", None)

    def test_module_referenced_domain_events_selects_namespace_classes(self) -> None:
        """模块命名空间引用（定义或导入）的条目被回填，未被引用的条目不回填。"""
        from dataclasses import field
        from types import SimpleNamespace

        from src.domain.events import DomainEvent
        from tests.fixtures import module_referenced_domain_events

        class _ReferencedEvent(DomainEvent):
            event_type: str = field(default="ContractReferencedEvent", init=False)

        class _UnreferencedEvent(DomainEvent):
            event_type: str = field(default="ContractUnreferencedEvent", init=False)

        stashed = {"ContractReferencedEvent": _ReferencedEvent, "ContractUnreferencedEvent": _UnreferencedEvent}
        try:
            consumer = SimpleNamespace(ImportedEvent=_ReferencedEvent)
            assert module_referenced_domain_events(consumer, stashed) == {"ContractReferencedEvent": _ReferencedEvent}
            assert module_referenced_domain_events(SimpleNamespace(), stashed) == {}
            assert module_referenced_domain_events(None, stashed) == {}
        finally:
            DomainEvent._registry.pop("ContractReferencedEvent", None)
            DomainEvent._registry.pop("ContractUnreferencedEvent", None)

    def test_production_class_registered_under_test_key_is_stashed_but_never_refilled(self) -> None:
        """生产基类被注册到测试假键（``register("TestEvent", DomainEvent)``，类模块在 ``src.`` 下）同样视为
        测试条目：暂存弹出；但不按模块命名空间回填——生产基类几乎被每个测试模块导入，按类引用回填
        会把它泄漏到注册计数类用例。"""
        from types import SimpleNamespace

        from src.domain.events import DomainEvent
        from tests.fixtures import module_referenced_domain_events, stash_test_domain_events, test_owned_domain_events

        DomainEvent.register("TestEvent", DomainEvent)
        try:
            assert "TestEvent" in test_owned_domain_events()
            stashed = stash_test_domain_events()
            assert stashed.get("TestEvent") is DomainEvent
            assert "TestEvent" not in DomainEvent._registry
            assert module_referenced_domain_events(SimpleNamespace(DomainEvent=DomainEvent), {"TestEvent": DomainEvent}) == {}
        finally:
            DomainEvent._registry.pop("TestEvent", None)

    def test_no_module_level_test_events_registered_outside_their_modules(self) -> None:
        """全量单测同进程下（收集期已导入全部模块级测试事件类）：会话级隔离夹具保证任一非归属模块
        执行期注册表零 ``tests.*`` 条目——本模块不引用任何模块级测试事件，断言恒成立；单独运行时为空集。"""
        from tests.fixtures import test_owned_domain_events

        assert test_owned_domain_events() == {}


class TestCoverageGatesInterfacesTier:
    """7-4-OD-25 / 7-5-OD-6 清偿：``scripts/check_coverage_gates.py`` 增设接口层 ≥85% 档位（摸底实测 96%）。"""

    def test_interfaces_tier_registered_with_other_layers(self) -> None:
        """五档位：domain 90 / application 85 / infrastructure 75 / interfaces 85 / overall 80。"""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "check_coverage_gates_tool", _REPO_ROOT / "scripts" / "check_coverage_gates.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert {path: threshold for path, threshold, _description in module.COVERAGE_GATES} == {
            "src/domain": 90,
            "src/application": 85,
            "src/infrastructure": 75,
            "src/interfaces": 85,
            "src": 80,
        }


# =============================================================================
# Task 13：分层白盒 / 判环 / 验证器自检 / CLI 轻量 / W-01~W-14 双向对账
# =============================================================================

_STORY_PATH = _REPO_ROOT / "_bmad-output" / "implementation-artifacts" / "stories" / "7-6-api-contract-testing-openapi.md"
_SRC_ROOT = _REPO_ROOT / "src"

_DOMAIN_NEW_FILES: tuple[str, ...] = (
    "src/domain/value_objects/api_contract.py",
    "src/domain/services/openapi_compatibility.py",
    "src/domain/services/openapi_spec_linter.py",
    "src/domain/ports/openapi_spec_loader.py",
    "src/domain/ports/openapi_spec_validator.py",
)
_APPLICATION_NEW_FILES: tuple[str, ...] = (
    "src/application/ports/api_contract.py",
    "src/application/services/api_contract_service.py",
)
_INFRASTRUCTURE_NEW_FILES: tuple[str, ...] = (
    "src/infrastructure/contracts/__init__.py",
    "src/infrastructure/contracts/yaml_spec_loader.py",
    "src/infrastructure/contracts/openapi_spec_validator_adapter.py",
    "src/infrastructure/config/api_contract.py",
)
_INTERFACES_NEW_FILES: tuple[str, ...] = (
    "src/interfaces/api/openapi_schema.py",
    "src/interfaces/api/request_id.py",
    "src/interfaces/cli/controllers/contract_controller.py",
    "src/interfaces/cli/commands/contract_commands.py",
)
_ALL_NEW_SRC_FILES: tuple[str, ...] = (
    _DOMAIN_NEW_FILES + _APPLICATION_NEW_FILES + _INFRASTRUCTURE_NEW_FILES + _INTERFACES_NEW_FILES
)
_CLI_CONTROLLER = "src/interfaces/cli/controllers/contract_controller.py"
_CLI_COMMANDS = "src/interfaces/cli/commands/contract_commands.py"
#: CLI 两模块顶层禁导入的重模块（延迟到 ``real_runner`` 函数体内经端口解析后使用）
_CLI_TOP_LEVEL_FORBIDDEN: tuple[str, ...] = (
    "yaml",
    "openapi_spec_validator",
    "jsonschema",
    "referencing",
    "pydantic",
    "fastapi",
    "schemathesis",
    "hypothesis",
    "src.domain.services",
    "src.domain.value_objects",
    "src.application.services",
    "src.application.ports.api_contract",
    "src.infrastructure",
)
_EXPECTED_WIRING_IDS: tuple[str, ...] = tuple(f"W-{index:02d}" for index in range(1, 15))


def _parse_module(rel_path: str) -> tuple[str, ast.Module]:
    """读取仓库相对路径源码并解析为 (源码, AST)。"""
    source = (_REPO_ROOT / rel_path).read_text(encoding="utf-8")
    return source, ast.parse(source, filename=rel_path)


def _module_name(rel_path: str) -> str:
    """仓库相对路径 → 点分模块名（``__init__`` 截去）。"""
    parts = rel_path[:-3].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _top_level_imports(tree: ast.Module) -> list[str]:
    """仅模块顶层语句（跳过函数 / 类体与 ``TYPE_CHECKING`` 块）的全部 import 目标（含 ``from pkg import sub``）."""
    targets: list[str] = []

    def _visit(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Name) and stmt.test.id == "TYPE_CHECKING":
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(stmt, ast.Import):
                targets.extend(alias.name for alias in stmt.names)
            elif isinstance(stmt, ast.ImportFrom) and stmt.level == 0 and stmt.module:
                targets.append(stmt.module)
                targets.extend(f"{stmt.module}.{alias.name}" for alias in stmt.names if alias.name != "*")
            elif isinstance(stmt, ast.If):
                _visit(stmt.body)
                _visit(stmt.orelse)
            elif isinstance(stmt, ast.Try):
                _visit(stmt.body)
                for handler in stmt.handlers:
                    _visit(handler.body)
                _visit(stmt.orelse)
                _visit(stmt.finalbody)

    _visit(tree.body)
    return targets


def _hits(imports: list[str], forbidden: tuple[str, ...]) -> list[str]:
    """返回命中禁止前缀（模块自身或其子模块）的导入。"""
    return [mod for mod in imports for prefix in forbidden if mod == prefix or mod.startswith(f"{prefix}.")]


def _definition_sites(function_name: str) -> list[str]:
    """``src/`` 下 ``def <function_name>`` 的定义点（文件相对路径列表，AST 精确计数）."""
    sites: list[str] = []
    for path in sorted(_SRC_ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        if any(isinstance(node, ast.FunctionDef) and node.name == function_name for node in ast.walk(tree)):
            sites.append(str(path.relative_to(_REPO_ROOT)))
    return sites


class TestHexagonalLayerBoundaries:
    """验证器 A：本 Story 新增模块分层落位（函数体内延迟导入与 ``from pkg import sub`` 一并覆盖）。"""

    @pytest.mark.parametrize("rel_path", _DOMAIN_NEW_FILES)
    def test_domain_new_files_zero_external_and_outer_layers(self, rel_path: str) -> None:
        """领域层新增 5 文件零第三方依赖、禁导入外层，全文禁出现 pydantic / sqlalchemy 字串。"""
        source, tree = _parse_module(rel_path)
        imports = _iter_full_imports(tree, _module_name(rel_path), is_package=rel_path.endswith("__init__.py"))
        external = [
            mod
            for mod in imports
            if mod.split(".", 1)[0] not in sys.stdlib_module_names
            and mod.split(".", 1)[0] != "__future__"
            and not mod.startswith("src.domain")
        ]
        assert external == [], (rel_path, external)
        assert _hits(imports, ("src.application", "src.infrastructure", "src.interfaces")) == [], rel_path
        assert "pydantic" not in source.lower() and "sqlalchemy" not in source.lower(), rel_path

    @pytest.mark.parametrize("rel_path", _APPLICATION_NEW_FILES)
    def test_application_new_files_forbid_outer_layers(self, rel_path: str) -> None:
        """应用层新增 2 文件禁导入 infrastructure / interfaces / composition_root / entrypoints。"""
        _, tree = _parse_module(rel_path)
        imports = _iter_full_imports(tree, _module_name(rel_path))
        assert _hits(imports, ("src.infrastructure", "src.interfaces", "src.composition_root", "src.entrypoints")) == []

    @pytest.mark.parametrize("rel_path", _INFRASTRUCTURE_NEW_FILES)
    def test_infrastructure_contracts_forbid_interfaces_layer(self, rel_path: str) -> None:
        """R3 适配器 4 文件禁导入 interfaces / composition_root / entrypoints。"""
        _, tree = _parse_module(rel_path)
        imports = _iter_full_imports(tree, _module_name(rel_path), is_package=rel_path.endswith("__init__.py"))
        assert _hits(imports, ("src.interfaces", "src.composition_root", "src.entrypoints")) == [], rel_path

    @pytest.mark.parametrize("rel_path", _INTERFACES_NEW_FILES)
    def test_interfaces_new_files_forbid_infrastructure_and_entrypoints(self, rel_path: str) -> None:
        """接口层新增 4 文件禁导入 infrastructure / composition_root / entrypoints。"""
        _, tree = _parse_module(rel_path)
        imports = _iter_full_imports(tree, _module_name(rel_path))
        assert _hits(imports, ("src.infrastructure", "src.composition_root", "src.entrypoints")) == [], rel_path


class TestCycleDetectionAndValidatorSelfCheck:
    """新增模块顶层 import 判环（DFS）与验证器正负内存样本自检。"""

    def test_new_modules_top_level_import_graph_is_acyclic(self) -> None:
        """15 个新增模块顶层依赖图非空且无环（``TYPE_CHECKING`` 块跳过，``from pkg import mod`` 计边）。"""
        known = {_module_name(path) for path in _ALL_NEW_SRC_FILES}
        graph: dict[str, set[str]] = {}
        for rel_path in _ALL_NEW_SRC_FILES:
            _, tree = _parse_module(rel_path)
            edges: set[str] = set()
            for target in _top_level_imports(tree):
                module = _module_name(rel_path)
                if target in known and target != module:
                    edges.add(target)
            graph[_module_name(rel_path)] = edges
        assert any(graph.values()), "依赖图不能为空（防空图假绿）"
        cycle = _find_cycle(graph)
        assert cycle is None, f"检测到模块循环依赖: {' -> '.join(cycle)}"

    def test_validators_memory_positive_and_negative_self_check(self) -> None:
        """验证器正负样本自检：延迟导入 / ``from src import infrastructure`` / 相对导入绕过必红，合法必过。"""
        ok_domain = ast.parse("import re\nfrom src.domain.exceptions import ValidationError\n")
        bad_domain = ast.parse("import pydantic\n")
        assert _iter_full_imports(ok_domain) == ["re", "src.domain.exceptions", "src.domain.exceptions.ValidationError"]
        assert "pydantic" in _iter_full_imports(bad_domain)

        ok_iface = ast.parse("from src.application.ports.api_contract import ApiContractServicePort\n")
        bad_lazy = ast.parse("def f():\n    from src.infrastructure.config.api_contract import build_api_contract_service\n")
        bad_from_src = ast.parse("from src import infrastructure\n")
        bad_relative = ast.parse("from ....infrastructure.config import api_contract\n")
        forbidden = ("src.infrastructure",)
        assert _hits(_iter_full_imports(ok_iface), forbidden) == []
        assert _hits(_iter_full_imports(bad_lazy), forbidden)
        assert _hits(_iter_full_imports(bad_from_src), forbidden)
        assert _hits(_iter_full_imports(bad_relative, "src.interfaces.cli.controllers.contract_controller"), forbidden)

        top_level_ok = ast.parse("import typer\n\ndef f():\n    import yaml\n")
        top_level_bad = ast.parse("import typer\nimport yaml\n")
        assert _hits(_top_level_imports(top_level_ok), _CLI_TOP_LEVEL_FORBIDDEN) == []
        assert _hits(_top_level_imports(top_level_bad), _CLI_TOP_LEVEL_FORBIDDEN) == ["yaml"]

        tree_a = ast.parse("from pkg import b\n")
        tree_b = ast.parse("from pkg import a\n")
        graph = {
            "pkg.a": {"pkg.b"} if "pkg.b" in _top_level_imports(tree_a) else set(),
            "pkg.b": {"pkg.a"} if "pkg.a" in _top_level_imports(tree_b) else set(),
        }
        assert graph == {"pkg.a": {"pkg.b"}, "pkg.b": {"pkg.a"}}
        assert _find_cycle(graph) is not None
        assert _find_cycle({"pkg.a": {"pkg.b"}, "pkg.b": set()}) is None


class TestCliLightweightWiring:
    """验证器 B：CLI 两模块顶层零重导入、控制器零 typer、``sanitize_request_id`` 在 ``src/`` 内唯一定义。"""

    @pytest.mark.parametrize("rel_path", (_CLI_CONTROLLER, _CLI_COMMANDS))
    def test_cli_modules_top_level_zero_heavy_imports(self, rel_path: str) -> None:
        """两模块顶层（含 ``try`` / ``if`` 块）零重模块导入；函数体内延迟导入不计。"""
        _, tree = _parse_module(rel_path)
        assert _hits(_top_level_imports(tree), _CLI_TOP_LEVEL_FORBIDDEN) == [], rel_path

    def test_controller_never_imports_typer(self) -> None:
        """控制器全文（含函数体）零 ``typer`` 导入。"""
        _, tree = _parse_module(_CLI_CONTROLLER)
        assert _hits(_iter_full_imports(tree, _module_name(_CLI_CONTROLLER)), ("typer",)) == []

    def test_sanitize_request_id_defined_exactly_once(self) -> None:
        """``sanitize_request_id`` 在 ``src/`` 内恰一处 ``def``（唯一真源，零私有重复实现）。"""
        assert _definition_sites("sanitize_request_id") == ["src/interfaces/api/request_id.py"]


def _parse_story_wiring_table() -> list[tuple[str, str]]:
    """解析本 Story「链路接线断言清单」5 列表（编号 | 组件 | 符号锚 | 验证内容 | 承载测试文件与 AST 定义标识）。"""
    text = _STORY_PATH.read_text(encoding="utf-8")
    header = re.search(
        r"^\|\s*编号\s*\|\s*接线组件\s*/\s*路径\s*\|.+\n\|[-|\s]+\|\n((?:\|.*\n)+)",
        text,
        flags=re.MULTILINE,
    )
    assert header is not None, "未在故事文件中找到 5 列链路接线断言清单表"
    rows: list[tuple[str, str]] = []
    for raw_line in header.group(1).strip().splitlines():
        cols = [column.strip().strip("`") for column in raw_line.strip().strip("|").split("|")]
        assert len(cols) == 5, f"接线清单行应有 5 列: {raw_line}"
        rows.append((cols[0], cols[4]))
    return rows


class TestWiringChecklistBidirectional:
    """``W-01``~``W-14`` 接线清单逐行显式双向对账：清单行 ↔ 承载定义一一映射，删行或删承载均红。"""

    def test_wiring_rows_frozen_to_14_and_unique_carriers(self) -> None:
        """编号恰为 ``W-01``~``W-14`` 且承载 (文件, 符号) 两两互异。"""
        rows = _parse_story_wiring_table()
        assert tuple(row[0] for row in rows) == _EXPECTED_WIRING_IDS
        carriers = [row[1] for row in rows]
        assert len(set(carriers)) == len(carriers), "承载符号在清单行间重复"

    @pytest.mark.parametrize("w_id", _EXPECTED_WIRING_IDS)
    def test_each_wiring_row_resolves_to_existing_definition(self, w_id: str) -> None:
        """每行承载文件存在且 ``::def`` / ``::class`` 符号经 AST 定义核验在位。"""
        rows = dict(_parse_story_wiring_table())
        anchor = rows[w_id]
        assert "::" in anchor, f"{w_id} 缺少 :: 分隔符: {anchor}"
        rel_file, symbol_spec = anchor.split("::", 1)
        target = _REPO_ROOT / rel_file
        assert target.is_file(), f"{w_id} 承载文件不存在: {rel_file}"
        tree = ast.parse(target.read_text(encoding="utf-8"), filename=rel_file)
        if symbol_spec.startswith("def "):
            name = symbol_spec[len("def ") :].strip()
            defined = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        elif symbol_spec.startswith("class "):
            name = symbol_spec[len("class ") :].strip()
            defined = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
        else:
            pytest.fail(f"{w_id} 未知符号锚格式: {symbol_spec}")
        assert name in defined, f"{w_id} 在 {rel_file} 中未找到定义 {name}"

    def test_every_carrier_class_tests_its_component(self) -> None:
        """承载类非空壳：每个 ``::class`` 承载至少含 2 个测试方法（防仅挂名不验证）。"""
        rows = _parse_story_wiring_table()
        for w_id, anchor in rows:
            rel_file, symbol_spec = anchor.split("::", 1)
            if not symbol_spec.startswith("class "):
                continue
            class_name = symbol_spec[len("class ") :].strip()
            tree = ast.parse((_REPO_ROOT / rel_file).read_text(encoding="utf-8"), filename=rel_file)
            node = next((item for item in ast.walk(tree) if isinstance(item, ast.ClassDef) and item.name == class_name), None)
            assert node is not None, (w_id, class_name)
            test_methods = [
                item
                for item in node.body
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and item.name.startswith("test_")
            ]
            assert len(test_methods) >= 2, f"{w_id} 承载类 {class_name} 仅 {len(test_methods)} 个测试方法"
