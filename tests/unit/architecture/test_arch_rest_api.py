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


def _is_current_user_depends(node: ast.AST) -> bool:
    """判定 AST 节点是否为 Depends(get_current_user) 形态."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Depends"
        and bool(node.args)
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "get_current_user"
    )


def _has_auth_dependency(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """判定端点函数是否挂认证 dependency.

    覆盖三种写法：位置默认值（current_user=Depends(...)）、仅关键字默认值
    （*, current_user=Depends(...)）、Annotated 注解（Annotated[T, Depends(...)]）——
    只看位置默认值时后两种写法可绕过守护。
    """
    args = func.args
    for default in (*args.defaults, *args.kw_defaults):
        if default is not None and _is_current_user_depends(default):
            return True
    for parameter in (*args.posonlyargs, *args.args, *args.kwonlyargs):
        if parameter.annotation is not None and any(_is_current_user_depends(node) for node in ast.walk(parameter.annotation)):
            return True
    return False


_HTTP_ROUTE_VERBS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})


def _decorated_route_functions(tree: ast.AST) -> set[str]:
    """收集路由装饰器（@router.<verb>(...)）装饰的端点函数名——工厂内局部 router 与模块级 router 同名."""
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for decorator in node.decorator_list
        if isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr in _HTTP_ROUTE_VERBS
        and isinstance(decorator.func.value, ast.Name)
        and decorator.func.value.id == "router"
    }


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
        """矩阵口径守卫：23 端点 = 新增 13（parse/versions/execute/schema/run/generate/
        status/export/trace/list/show/recover/query，另 health 1 为作用域内唯一豁免）
        + 改造 9（audit 5 + crawler 4）。"""
        total = sum(len(endpoints) for endpoints in _ENDPOINT_MATRIX.values())
        assert total == 23, f"冻结矩阵端点计数应为 23，实得 {total}"
        exempt_count = sum(1 for endpoints in _ENDPOINT_MATRIX.values() for _, exempt in endpoints if exempt)
        assert exempt_count == 1, "作用域内豁免仅 health 一项（R8-3 钦定）"

    @pytest.mark.parametrize("module_name", sorted(_ENDPOINT_MATRIX))
    def test_endpoint_matrix_equals_decorated_routes(self, module_name: str) -> None:
        """反向对账：模块内全部路由装饰函数 == 矩阵该模块端点集合——新增端点不入矩阵即
        免检的绕过路径封死（范围限定矩阵内模块；同目录其余既有 router 不在本矩阵作用域）。"""
        decorated = _decorated_route_functions(ast.parse((API_DIR / module_name).read_text(encoding="utf-8")))
        listed = {name for name, _ in _ENDPOINT_MATRIX[module_name]}
        assert decorated, f"{module_name} 未收集到路由装饰函数（收集器与装饰形态漂移）"
        assert decorated == listed, (
            f"{module_name} 认证矩阵漂移——未入矩阵={sorted(decorated - listed)} 矩阵多余={sorted(listed - decorated)}"
        )

    @pytest.mark.parametrize(
        "signature,expected",
        [
            ("current_user: TokenPayload = Depends(get_current_user)", True),
            ("*, current_user: TokenPayload = Depends(get_current_user)", True),
            ("current_user: Annotated[TokenPayload, Depends(get_current_user)]", True),
            ("current_user: TokenPayload = Depends(get_other_user)", False),
            ("user: TokenPayload", False),
        ],
    )
    def test_dependency_detector_covers_three_writings(self, signature: str, expected: bool) -> None:
        """认证依赖检测器内置自检（内存样本——不以工作树突变自证）：位置默认值、仅关键字
        默认值、Annotated 注解三种写法判 True；非 get_current_user 依赖与无依赖判 False."""
        tree = ast.parse(f"async def endpoint({signature}) -> None:\n    return None\n")
        endpoint = tree.body[0]
        assert isinstance(endpoint, ast.AsyncFunctionDef)
        assert _has_auth_dependency(endpoint) is expected, signature


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
