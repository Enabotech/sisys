"""Story 7-5 — 无障碍设计（WCAG 2.1 AA）SDD 架构约束、零事件与链路接线验证测试。

覆盖：
- 分层白盒与六边形依赖禁令（覆盖直接 ``import``、``from src import infrastructure`` 与相对导入、含函数体内延迟 import）
- 领域层零第三方依赖与禁 ``sqlalchemy`` 字串守卫
- REST API 路由认证依赖（6/6 挂 ``Depends(get_current_user)``）、AST 级零 WebSocket、零 admin 角色调用
- 零领域事件依赖与 ``_FROZEN_EVENT_COUNT == 56`` 守卫（``TestZeroEventGuards``，承载 ``W-12``）
- 新增模块顶层 import 有向图 DFS 判环（区分 ``__init__.py`` 包路径、含相对导入，跳过 ``TYPE_CHECKING``）
- 验证器正负内存样本自检（证明每个 AST 检测器对违规样本必红、对合法样本必过）
- Story Task 0 链路接线断言清单 ``W-01``~``W-12`` 首列与第 5 列 AST 定义符号双向对账

Run with:
    poetry run pytest tests/unit/architecture/test_arch_accessibility.py -v
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from src.infrastructure.messaging.channel_router import ChannelRouter
from tests.unit.architecture.test_arch_rest_api import (
    _decorated_route_functions,
    _endpoint_functions,
    _has_auth_dependency,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_STORY_PATH = _REPO_ROOT / "_bmad-output" / "implementation-artifacts" / "stories" / "7-5-accessibility-design-wcag.md"
_EVENT_CHANNELS_YAML = _REPO_ROOT / "configs" / "event_channels.yaml"
_FROZEN_EVENT_COUNT = 56
_STDLIB_MODULES = sys.stdlib_module_names

_DOMAIN_NEW_FILES: tuple[str, ...] = (
    "src/domain/value_objects/accessibility.py",
    "src/domain/entities/accessibility_preference.py",
    "src/domain/services/wcag_compliance_service.py",
    "src/domain/ports/accessibility_preference_repository.py",
    "src/domain/ports/html_accessibility_auditor.py",
)

_APPLICATION_NEW_FILES: tuple[str, ...] = (
    "src/application/ports/accessibility.py",
    "src/application/services/accessibility_service.py",
)

_INFRASTRUCTURE_NEW_FILES: tuple[str, ...] = (
    "src/infrastructure/storage/postgresql/models/accessibility_preference.py",
    "src/infrastructure/storage/postgresql/repository/accessibility_preference_repository.py",
    "src/infrastructure/accessibility/__init__.py",
    "src/infrastructure/accessibility/bs4_html_auditor.py",
    "src/infrastructure/config/accessibility.py",
)

_INTERFACES_NEW_FILES: tuple[str, ...] = (
    "src/interfaces/adapters/__init__.py",
    "src/interfaces/adapters/accessibility_adapter.py",
    "src/interfaces/api/accessibility.py",
    "src/interfaces/cli/formatters/accessible_formatter.py",
    "src/interfaces/cli/controllers/accessibility_controller.py",
    "src/interfaces/cli/commands/accessibility_commands.py",
)

_ALL_NEW_SRC_FILES: tuple[str, ...] = (
    _DOMAIN_NEW_FILES + _APPLICATION_NEW_FILES + _INFRASTRUCTURE_NEW_FILES + _INTERFACES_NEW_FILES
)

_EXPECTED_PROTECTED_ACCESSIBILITY_OPS: frozenset[tuple[str, str]] = frozenset(
    {
        ("DELETE", "/api/v1/accessibility/preferences"),
        ("GET", "/api/v1/accessibility/preferences"),
        ("GET", "/api/v1/accessibility/tokens"),
        ("POST", "/api/v1/accessibility/validate/contrast"),
        ("POST", "/api/v1/accessibility/validate/html"),
        ("PUT", "/api/v1/accessibility/preferences"),
    }
)

_EXPECTED_WIRING_IDS: tuple[str, ...] = tuple(f"W-{i:02d}" for i in range(1, 13))
_FORBIDDEN_EVENT_PORTS: frozenset[str] = frozenset({"event_publisher", "event_bus", "event_subscriber", "outbox_repo"})


# =====================================================================
# 可复用的 AST 检测器函数（供生产检验与内存正负自检共用）
# =====================================================================


def _parse_file(rel_path: str) -> tuple[str, ast.Module]:
    """读取仓库相对路径并解析为 (源码, AST)。"""
    path = _REPO_ROOT / rel_path
    source = path.read_text(encoding="utf-8")
    return source, ast.parse(source, filename=str(path))


def _rel_path_to_module(rel_path: str) -> str:
    """将仓库相对路径转换为点分 Python 模块名。"""
    p = rel_path[:-3] if rel_path.endswith(".py") else rel_path
    parts = p.split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_package_file(rel_path: str) -> bool:
    """判断仓库相对路径是否为包初始化文件 ``__init__.py``。"""
    return rel_path.endswith("/__init__.py") or rel_path == "__init__.py"


def _package_parts(module_name: str, is_package: bool) -> list[str]:
    """返回解析相对导入时的基准包段列表（包文件保留完整模块路径，普通模块截去末尾模块名）。"""
    parts = module_name.split(".") if module_name else []
    return parts if is_package else parts[:-1]


def _iter_full_imports(tree: ast.Module, module_name: str = "", *, is_package: bool = False) -> list[str]:
    """模块感知全量 import 解析（覆盖 ``import``、``from pkg import sub`` 与相对导入，含函数体内延迟 import）。"""
    resolved: list[str] = []
    pkg_parts = _package_parts(module_name, is_package)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                resolved.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                up = node.level - 1
                base_parts = pkg_parts[: len(pkg_parts) - up] if up <= len(pkg_parts) else []
                base_mod = ".".join(base_parts + ([node.module] if node.module else []))
            else:
                base_mod = node.module or ""
            if base_mod:
                resolved.append(base_mod)
            for alias in node.names:
                if alias.name == "*":
                    continue
                candidate = f"{base_mod}.{alias.name}" if base_mod else alias.name
                if candidate:
                    resolved.append(candidate)
    return resolved


def _detect_forbidden_imports(
    tree: ast.Module,
    forbidden_prefixes: tuple[str, ...],
    *,
    module_name: str = "",
    is_package: bool = False,
) -> list[str]:
    """扫描模块（含函数体内延迟 import、``from src import infra`` 与相对导入）命中禁止前缀的导入列表。"""
    hits: list[str] = []
    for mod in _iter_full_imports(tree, module_name, is_package=is_package):
        for prefix in forbidden_prefixes:
            if mod == prefix or mod.startswith(f"{prefix}."):
                hits.append(mod)
    return hits


def _detect_third_party_imports(tree: ast.Module, *, module_name: str = "", is_package: bool = False) -> list[str]:
    """扫描 domain 模块中非 stdlib 且非 src.domain 的外部导入。"""
    offenders: list[str] = []
    for mod in _iter_full_imports(tree, module_name, is_package=is_package):
        if mod == "src" or mod == "src.domain" or mod.startswith("src.domain."):
            continue
        top = mod.split(".", 1)[0]
        if top in _STDLIB_MODULES or top == "__future__":
            continue
        offenders.append(mod)
    return offenders


def _detect_event_dependencies(tree: ast.Module, *, module_name: str = "", is_package: bool = False) -> list[str]:
    """全面扫描零事件依赖违约（Import/ImportFrom 模块与符号、全参位 __init__ 与 resolve() 事件端口字面量）。"""
    hits: list[str] = []
    for mod in _iter_full_imports(tree, module_name, is_package=is_package):
        if (
            mod == "src.domain.events"
            or mod.startswith("src.domain.events.")
            or mod == "src.domain.ports.event_publisher"
            or mod.startswith("src.domain.ports.event_publisher.")
            or mod.endswith(".EventPublisher")
            or mod.endswith(".DomainEvent")
        ):
            hits.append(f"import:{mod}")

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "__init__":
            all_args = [a.arg for a in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs)]
            if node.args.vararg is not None:
                all_args.append(node.args.vararg.arg)
            if node.args.kwarg is not None:
                all_args.append(node.args.kwarg.arg)
            for arg_name in all_args:
                if "publish" in arg_name or "event_bus" in arg_name:
                    hits.append(f"init_arg:{arg_name}")
        elif isinstance(node, ast.Call):
            fn = node.func
            is_resolve = (isinstance(fn, ast.Attribute) and fn.attr in ("resolve", "resolve_optional")) or (
                isinstance(fn, ast.Name) and fn.id in ("resolve", "resolve_optional")
            )
            if is_resolve and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                port_lit = node.args[0].value
                if port_lit in _FORBIDDEN_EVENT_PORTS:
                    hits.append(f"resolve:{port_lit}")
    return hits


def _detect_route_forbidden_calls(tree: ast.Module) -> list[str]:
    """使用 AST 检测路由模块是否包含 WebSocket 装饰器/注册或 admin 角色判定调用。"""
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Attribute) and fn.attr in (
                "websocket",
                "add_api_websocket_route",
                "has_role",
                "has_any_role",
            ):
                hits.append(f"call:{fn.attr}")
            elif isinstance(fn, ast.Name) and fn.id in ("has_role", "has_any_role"):
                hits.append(f"call:{fn.id}")
    return hits


def _is_type_checking_guard(node: ast.If) -> bool:
    """判断 if 条件是否为 TYPE_CHECKING 静态类型块。"""
    test = node.test
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    if isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING":
        return True
    return False


def _extract_top_level_import_edges(
    module_name: str,
    tree: ast.Module,
    known_modules: set[str],
    *,
    is_package: bool = False,
) -> set[str]:
    """从模块顶层语句提取指向 known_modules 的依赖边（正确处理 ``__init__.py`` 相对导入并跳过 ``TYPE_CHECKING``）。"""
    edges: set[str] = set()
    pkg_parts = _package_parts(module_name, is_package)

    def _visit_stmts(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.If) and _is_type_checking_guard(stmt):
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name in known_modules and alias.name != module_name:
                        edges.add(alias.name)
            elif isinstance(stmt, ast.ImportFrom):
                if stmt.level > 0:
                    up = stmt.level - 1
                    base_parts = pkg_parts[: len(pkg_parts) - up] if up <= len(pkg_parts) else []
                    base_mod = ".".join(base_parts + ([stmt.module] if stmt.module else []))
                else:
                    base_mod = stmt.module or ""
                if base_mod in known_modules and base_mod != module_name:
                    edges.add(base_mod)
                for alias in stmt.names:
                    if alias.name == "*":
                        continue
                    candidate = f"{base_mod}.{alias.name}" if base_mod else alias.name
                    if candidate in known_modules and candidate != module_name:
                        edges.add(candidate)
            elif isinstance(stmt, ast.If):
                _visit_stmts(stmt.body)
                _visit_stmts(stmt.orelse)
            elif isinstance(stmt, ast.Try):
                _visit_stmts(stmt.body)
                for handler in stmt.handlers:
                    _visit_stmts(handler.body)
                _visit_stmts(stmt.orelse)
                _visit_stmts(stmt.finalbody)

    _visit_stmts(tree.body)
    return edges


def _find_cycle(graph: dict[str, set[str]]) -> list[str] | None:
    """在有向依赖图中执行 DFS 判环，命中返回环路径否则 None。"""
    visited: set[str] = set()
    visiting: list[str] = []
    visiting_set: set[str] = set()

    def _dfs(node: str) -> list[str] | None:
        visited.add(node)
        visiting.append(node)
        visiting_set.add(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt in visiting_set:
                start = visiting.index(nxt)
                return visiting[start:] + [nxt]
            if nxt not in visited:
                cycle = _dfs(nxt)
                if cycle is not None:
                    return cycle
        visiting.pop()
        visiting_set.remove(node)
        return None

    for node in sorted(graph):
        if node not in visited:
            cycle = _dfs(node)
            if cycle is not None:
                return cycle
    return None


def _parse_story_wiring_table() -> list[tuple[str, str]]:
    """解析 Story 7-5 链路接线断言清单（5 列表头），返回 (编号, 第 5 列符号锚) 列表。"""
    text = _STORY_PATH.read_text(encoding="utf-8")
    header_match = re.search(
        r"^\|\s*编号\s*\|\s*接线组件\s*/\s*路径\s*\|.+\n\|[-|\s]+\|\n((?:\|.*\n)+)",
        text,
        flags=re.MULTILINE,
    )
    assert header_match is not None, "未在故事文件中找到 5 列链路接线断言清单表"
    rows: list[tuple[str, str]] = []
    for raw_line in header_match.group(1).strip().splitlines():
        cols = [c.strip().strip("`") for c in raw_line.strip().strip("|").split("|")]
        assert len(cols) == 5, f"接线清单行应有 5 列: {raw_line}"
        rows.append((cols[0], cols[4]))
    return rows


# =====================================================================
# 测试套件
# =====================================================================


class TestHexagonalLayerBoundaries:
    """分层白盒与依赖禁令验证。"""

    @pytest.mark.parametrize("rel_path", _DOMAIN_NEW_FILES)
    def test_domain_files_zero_external_deps_and_no_orm_substring(self, rel_path: str) -> None:
        """领域层新增文件零第三方依赖、禁导入外层、全文（含注释）禁出现 sqlalchemy 字串。"""
        source, tree = _parse_file(rel_path)
        mod_name = _rel_path_to_module(rel_path)
        is_pkg = _is_package_file(rel_path)
        assert _detect_third_party_imports(tree, module_name=mod_name, is_package=is_pkg) == [], (
            f"{rel_path} 包含非法第三方导入"
        )
        assert (
            _detect_forbidden_imports(
                tree,
                ("src.application", "src.interfaces", "src.infrastructure"),
                module_name=mod_name,
                is_package=is_pkg,
            )
            == []
        )
        assert "sqlalchemy" not in source.lower(), f"{rel_path} 原文禁止出现 sqlalchemy 字串"

    @pytest.mark.parametrize("rel_path", _APPLICATION_NEW_FILES)
    def test_application_files_forbid_outer_layers(self, rel_path: str) -> None:
        """应用层新增文件禁导入 infrastructure / interfaces / composition_root / entrypoints。"""
        _, tree = _parse_file(rel_path)
        assert (
            _detect_forbidden_imports(
                tree,
                ("src.infrastructure", "src.interfaces", "src.composition_root", "src.entrypoints"),
                module_name=_rel_path_to_module(rel_path),
                is_package=_is_package_file(rel_path),
            )
            == []
        )

    @pytest.mark.parametrize("rel_path", _INTERFACES_NEW_FILES)
    def test_interfaces_files_forbid_infrastructure_and_entrypoints(self, rel_path: str) -> None:
        """接口层新增文件（含 adapters/api/cli）禁导入 infrastructure / composition_root / entrypoints。"""
        _, tree = _parse_file(rel_path)
        assert (
            _detect_forbidden_imports(
                tree,
                ("src.infrastructure", "src.composition_root", "src.entrypoints"),
                module_name=_rel_path_to_module(rel_path),
                is_package=_is_package_file(rel_path),
            )
            == []
        )

    def test_rest_api_routes_all_authenticated_zero_websocket_and_zero_admin_checks(self) -> None:
        """accessibility.py 6 个路由函数全挂 Depends(get_current_user)、AST 级零 WebSocket 与零 admin 角色调用。"""
        _, tree = _parse_file("src/interfaces/api/accessibility.py")
        route_names = _decorated_route_functions(tree)
        func_map = _endpoint_functions(tree)
        assert len(route_names) == 6, f"预期 6 个路由端点，实际 {len(route_names)}"
        for func_name in sorted(route_names):
            assert _has_auth_dependency(func_map[func_name]), f"路由函数 {func_name} 缺少 Depends(get_current_user)"
        assert _detect_route_forbidden_calls(tree) == []


class TestZeroEventGuards:
    """W-12 承载类：零事件依赖守卫与 56 条冻结事件映射守卫。"""

    @pytest.mark.parametrize("rel_path", _ALL_NEW_SRC_FILES)
    def test_all_new_modules_zero_event_dependencies(self, rel_path: str) -> None:
        """全部 18 个新增源码文件零导入事件模块/端口、零事件构造参数、零 resolve 事件端口。"""
        _, tree = _parse_file(rel_path)
        assert (
            _detect_event_dependencies(
                tree,
                module_name=_rel_path_to_module(rel_path),
                is_package=_is_package_file(rel_path),
            )
            == []
        ), f"{rel_path} 违反零事件依赖守卫"

    def test_event_channel_mappings_frozen_at_56(self) -> None:
        """configs/event_channels.yaml['event_channels'] 与 ChannelRouter.DEFAULT_MAPPINGS 精确维持 56 条。"""
        raw_cfg = yaml.safe_load(_EVENT_CHANNELS_YAML.read_text(encoding="utf-8"))
        assert isinstance(raw_cfg, dict) and "event_channels" in raw_cfg
        yaml_events = raw_cfg["event_channels"]
        assert isinstance(yaml_events, dict)
        assert len(yaml_events) == _FROZEN_EVENT_COUNT
        assert len(ChannelRouter.DEFAULT_MAPPINGS) == _FROZEN_EVENT_COUNT
        assert set(yaml_events.keys()) == set(ChannelRouter.DEFAULT_MAPPINGS.keys())


class TestCycleDetectionAndValidatorSelfCheck:
    """新增模块顶层 import 判环、验证器正负内存样本自检与 W-01~W-12 接线双向对账。"""

    def test_new_modules_top_level_import_graph_is_acyclic_and_non_empty(self) -> None:
        """新增 18 个模块顶层依赖图非空（防空图假绿）且无任何循环依赖。"""
        mod_map = {_rel_path_to_module(p): p for p in _ALL_NEW_SRC_FILES}
        known = set(mod_map.keys())
        graph: dict[str, set[str]] = {}
        for mod_name, rel_path in mod_map.items():
            _, tree = _parse_file(rel_path)
            graph[mod_name] = _extract_top_level_import_edges(
                mod_name,
                tree,
                known,
                is_package=_is_package_file(rel_path),
            )

        assert any(graph.values()), "依赖图不能为空（防空图假绿）"
        cycle = _find_cycle(graph)
        assert cycle is None, f"检测到模块循环依赖: {' -> '.join(cycle)}"

    def test_ast_validators_memory_positive_and_negative_self_check(self) -> None:
        """正负内存样本自检：证明每个 AST 检测器对违规样本（含绕过变体）必红、对合法样本必过。"""
        # 1. domain 第三方检测
        ok_domain = ast.parse("import re\nfrom src.domain.exceptions import ValidationError\n")
        bad_domain = ast.parse("import pydantic\n")
        assert _detect_third_party_imports(ok_domain) == []
        assert _detect_third_party_imports(bad_domain) == ["pydantic"]

        # 2. 分层禁止导入检测（含延迟 import、from src import infrastructure 与相对导入绕过）
        ok_iface = ast.parse("from src.application.ports.accessibility import AccessibilityServicePort\n")
        bad_iface_lazy = ast.parse(
            "def f():\n    from src.infrastructure.config.accessibility import build_accessibility_service\n"
        )
        bad_iface_from_src = ast.parse("from src import infrastructure\n")
        bad_iface_rel = ast.parse("from ...infrastructure.config import accessibility\n")
        assert _detect_forbidden_imports(ok_iface, ("src.infrastructure",)) == []
        assert _detect_forbidden_imports(bad_iface_lazy, ("src.infrastructure",))
        assert _detect_forbidden_imports(bad_iface_from_src, ("src.infrastructure",))
        assert _detect_forbidden_imports(
            bad_iface_rel,
            ("src.infrastructure",),
            module_name="src.interfaces.api.accessibility",
            is_package=False,
        )

        # 3. 零事件检测（覆盖 ast.Import、domain.events、posonlyargs/kwarg 与 resolve 字面量）
        ok_evt = ast.parse("class S:\n    def __init__(self, repo): pass\n")
        bad_evt_imp = ast.parse("import src.domain.ports.event_publisher\n")
        bad_evt_dom = ast.parse("from src.domain.events import StrategicPlanCreated\n")
        bad_evt_pos = ast.parse("class S:\n    def __init__(self, event_bus, /): pass\n")
        bad_evt_resolve = ast.parse("def f(r): return r.resolve('event_publisher')\n")
        assert _detect_event_dependencies(ok_evt) == []
        assert _detect_event_dependencies(bad_evt_imp)
        assert _detect_event_dependencies(bad_evt_dom)
        assert _detect_event_dependencies(bad_evt_pos)
        assert _detect_event_dependencies(bad_evt_resolve)

        # 4. 路由 AST 禁令检测（拦截空白绕过 has_role ( 与 add_api_websocket_route）
        ok_route = ast.parse("@router.get('/ok')\ndef f(): return 1\n")
        bad_route_admin = ast.parse("def f(u): return u.has_role ('admin')\n")
        bad_route_ws = ast.parse("router.add_api_websocket_route('/ws', endpoint)\n")
        assert _detect_route_forbidden_calls(ok_route) == []
        assert _detect_route_forbidden_calls(bad_route_admin)
        assert _detect_route_forbidden_calls(bad_route_ws)

        # 5. 判环器（含 TYPE_CHECKING 跳过、from pkg import mod、普通模块相对导入与 __init__.py 包相对导入环）
        known = {"pkg", "pkg.a", "pkg.b"}
        t_a_tc = ast.parse("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from . import b\n")
        t_b = ast.parse("from pkg import a\n")
        g_tc = {
            "pkg.a": _extract_top_level_import_edges("pkg.a", t_a_tc, known),
            "pkg.b": _extract_top_level_import_edges("pkg.b", t_b, known),
        }
        assert g_tc["pkg.a"] == set() and g_tc["pkg.b"] == {"pkg", "pkg.a"}
        assert _find_cycle(g_tc) is None

        # __init__.py 包文件内部 from .a import X <-> a.py import pkg 形成包环
        t_pkg_init = ast.parse("from .a import Foo\n")
        t_a_back = ast.parse("import pkg\n")
        g_pkg_cyc = {
            "pkg": _extract_top_level_import_edges("pkg", t_pkg_init, known, is_package=True),
            "pkg.a": _extract_top_level_import_edges("pkg.a", t_a_back, known, is_package=False),
        }
        assert g_pkg_cyc["pkg"] == {"pkg.a"}
        assert _find_cycle(g_pkg_cyc) is not None

    def test_wiring_checklist_w01_to_w12_ast_bidirectional_reconciliation(self) -> None:
        """Story Task 0 链路接线清单 W-01~W-12 首列与第 5 列 AST 定义符号逐行双向对账。"""
        rows = _parse_story_wiring_table()
        ids = tuple(row[0] for row in rows)
        assert ids == _EXPECTED_WIRING_IDS, f"接线编号不匹配: {ids}"

        for w_id, anchor in rows:
            assert "::" in anchor, f"{w_id} 缺少 :: 分隔符: {anchor}"
            rel_file, symbol_spec = anchor.split("::", 1)
            target_path = _REPO_ROOT / rel_file
            assert target_path.is_file(), f"{w_id} 承载文件不存在: {rel_file}"
            tree = ast.parse(target_path.read_text(encoding="utf-8"), filename=str(target_path))

            if w_id == "W-06":
                # W-06：AST 解析 _PROTECTED_OPERATIONS 常量元组，全量校验 6 条无障碍 (method, path) 二元组
                found_ops: set[tuple[str, str]] = set()
                for node in tree.body:
                    target_name: str | None = None
                    val_node: ast.expr | None = None
                    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                        target_name = node.target.id
                        val_node = node.value
                    elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                        target_name = node.targets[0].id
                        val_node = node.value
                    if target_name == symbol_spec and val_node is not None:
                        literal_val: Any = ast.literal_eval(val_node)
                        found_ops = {(str(m), str(p)) for m, p in literal_val}
                        break
                missing = _EXPECTED_PROTECTED_ACCESSIBILITY_OPS - found_ops
                assert not missing, f"W-06 _PROTECTED_OPERATIONS 缺少无障碍受保护操作: {missing}"
                continue

            if symbol_spec.startswith("def "):
                fn_name = symbol_spec[len("def ") :].strip()
                fn_defs = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
                assert fn_name in fn_defs, f"{w_id} 在 {rel_file} 中未找到函数定义 {fn_name}"
            elif symbol_spec.startswith("class "):
                cls_name = symbol_spec[len("class ") :].strip()
                cls_defs = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
                assert cls_name in cls_defs, f"{w_id} 在 {rel_file} 中未找到类定义 {cls_name}"
            else:
                pytest.fail(f"{w_id} 未知符号锚格式: {symbol_spec}")
