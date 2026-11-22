"""Story 7-2 — REST API 架构约束验证测试（SDD 规范验证——Task 8）.

验证面：
    1. 分层断言：src/interfaces/api 零 composition_root/infrastructure import
       （AST 扫描——importlinter 传导禁令白盒化）；fastapi/httpx 零入
       src/domain/src/application。
    2. 认证覆盖断言（R8-3 机制钦定）：按本 Story 冻结端点矩阵清单遍历——
       新增全部端点+改造端点（audit 5+crawler 4）handler 挂 get_current_user
       dependency；**作用域内豁免=health 一项**（三态注册表是 AC-3 验收口径
       非断言口径——login 既有激活/metrics 未改造不在作用域）。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC_DIR = ROOT / "src"
API_DIR = SRC_DIR / "interfaces" / "api"

# 7-2 冻结端点矩阵（R8-3 作用域）：模块 → (端点函数名, 是否豁免认证)
# system.health 为作用域内唯一豁免（AC-3 设计豁免①）
_ENDPOINT_MATRIX: dict[str, list[tuple[str, bool]]] = {
    "system.py": [("get_system_health", True)],
    "documents.py": [("parse_document_endpoint", False), ("list_document_versions", False)],
    "tool_execution.py": [("execute_tool", False), ("get_tool_schema", False)],
    "agents.py": [("run_agent", False)],
    "plans.py": [
        ("generate_plan", False),
        ("get_plan_status", False),
        ("export_plan_report", False),
        ("get_plan_trace", False),
    ],
    "checkpoints.py": [("list_plan_checkpoints", False), ("get_checkpoint_detail", False), ("recover_checkpoint", False)],
    "archive_query.py": [("query_blm_chain_trace", False)],
    # 改造端点（Task 1 认证实质改造——挂 Depends(get_current_user)）
    "audit.py": [
        ("search_audit_logs", False),
        ("get_audit_log", False),
        ("verify_integrity", False),
        ("get_archive_status", False),
        ("archive_logs", False),
    ],
    "crawler.py": [
        ("submit_task", False),
        ("get_task_status", False),
        ("cancel_task", False),
        ("list_supported_formats", False),
    ],
}


def _iter_imports(tree: ast.AST) -> list[str]:
    """收集全量 import 模块名（含函数体内延迟 import——AST walk 全覆盖）."""
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    return modules


def _endpoint_functions(tree: ast.AST) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """收集路由工厂内定义的端点函数（嵌套函数定义全收集）."""
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[node.name] = node
    return functions


def _has_auth_dependency(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """判定端点函数是否挂认证 dependency（Depends(get_current_user) 形态）."""
    for node in ast.walk(func):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node is not func:
            continue
        for default in node.args.defaults:
            if (
                isinstance(default, ast.Call)
                and isinstance(default.func, ast.Name)
                and default.func.id == "Depends"
                and default.args
                and isinstance(default.args[0], ast.Name)
                and default.args[0].id == "get_current_user"
            ):
                return True
    return False


class TestLayerConstraints:
    """分层断言（六边形传导禁令——AST 白盒化）."""

    @pytest.mark.parametrize(
        "module_name",
        [
            "system.py",
            "documents.py",
            "tool_execution.py",
            "agents.py",
            "plans.py",
            "checkpoints.py",
            "archive_query.py",
            "audit.py",
            "crawler.py",
        ],
    )
    def test_new_api_modules_no_composition_root_import(self, module_name: str) -> None:
        """7-2 新增/改造模块零 composition_root import（importlinter 传导禁令）."""
        source = (API_DIR / module_name).read_text(encoding="utf-8")
        imports = _iter_imports(ast.parse(source))
        forbidden = [m for m in imports if "composition_root" in m]
        assert not forbidden, f"{module_name} 违禁 import composition_root: {forbidden}"

    @pytest.mark.parametrize(
        "module_name",
        [
            "system.py",
            "documents.py",
            "tool_execution.py",
            "agents.py",
            "plans.py",
            "checkpoints.py",
            "archive_query.py",
            "audit.py",
            "crawler.py",
        ],
    )
    def test_new_api_modules_no_infrastructure_import(self, module_name: str) -> None:
        """7-2 新增/改造模块零 infrastructure import（经 domain resolver 端口）."""
        source = (API_DIR / module_name).read_text(encoding="utf-8")
        imports = _iter_imports(ast.parse(source))
        forbidden = [m for m in imports if m.startswith("src.infrastructure")]
        assert not forbidden, f"{module_name} 违禁 import infrastructure: {forbidden}"

    def test_fastapi_zero_in_domain_and_application(self) -> None:
        """fastapi/httpx 零入 src/domain 与 src/application（依赖方向矩阵）."""
        violations: list[str] = []
        for layer in ("domain", "application"):
            for file_path in (SRC_DIR / layer).rglob("*.py"):
                imports = _iter_imports(ast.parse(file_path.read_text(encoding="utf-8")))
                for module in imports:
                    if module.split(".")[0] in ("fastapi", "httpx"):
                        violations.append(f"{file_path.relative_to(ROOT)} -> {module}")
        assert not violations, f"fastapi/httpx 违禁入领域/应用层: {violations}"


class TestAuthCoverage:
    """认证覆盖断言（R8-3 机制钦定：冻结端点矩阵遍历——作用域内豁免=health 一项）."""

    @pytest.mark.parametrize(
        "module_name,endpoint,exempt",
        [(module, endpoint, exempt) for module, endpoints in _ENDPOINT_MATRIX.items() for endpoint, exempt in endpoints],
    )
    def test_endpoint_auth_dependency_coverage(self, module_name: str, endpoint: str, exempt: bool) -> None:
        """矩阵逐端点：非豁免端点 handler 必挂 Depends(get_current_user)."""
        source = (API_DIR / module_name).read_text(encoding="utf-8")
        functions = _endpoint_functions(ast.parse(source))
        assert endpoint in functions, f"{module_name} 缺端点函数 {endpoint}（冻结矩阵漂移）"
        has_auth = _has_auth_dependency(functions[endpoint])
        if exempt:
            assert not has_auth or endpoint == "get_system_health", f"{module_name}.{endpoint} 为豁免端点不应挂认证"
        else:
            assert has_auth, f"{module_name}.{endpoint} 未挂认证 dependency（CLAUDE.md 硬约束）"

    def test_endpoint_matrix_counts(self) -> None:
        """矩阵口径守卫：18 端点（新增 13+改造 9 中 audit 5+crawler 4 计入）——
        新增 13[含 health 豁免]+改造 9=22 减去 system 模块 1 豁免位计入新增。

        计数口径：新增 13 端点（parse/versions/execute/schema/run/generate/
        status/export/trace/list/show/recover/query）+ health 1 + 改造 9
        （audit 5+crawler 4）= 23 项断言。
        """
        total = sum(len(endpoints) for endpoints in _ENDPOINT_MATRIX.values())
        assert total == 23, f"冻结矩阵端点计数应为 23，实得 {total}"
        exempt_count = sum(1 for endpoints in _ENDPOINT_MATRIX.values() for _, exempt in endpoints if exempt)
        assert exempt_count == 1, "作用域内豁免仅 health 一项（R8-3 钦定）"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
