#!/usr/bin/env python3
"""SDD 契约校验薄入口（Story 7-6 重写——串联 R2 端口与领域事件注册校验）。

原脚本以文本 grep 判断「领域事件须含 Pydantic」属错误规则（领域事件是零依赖 dataclass），且
``project_root`` 指向 ``scripts/`` 导致 ``openapi/`` 目录恒不存在而静默通过。现改为真实校验：

1. 经组合根解析 R2 端口 ``api_contract_service``，对主规范 ``docs/api/openapi.yaml`` 执行
   ``check_spec``（OAS 3.1 结构校验 + 领域纯净度 L1–L8，严格 ``DomainErrorResponse`` 口径），对嵌入
   微服务规范 ``docs/api/openapi-embedding.yaml`` 以宽松口径执行；
2. 校验领域事件包级注册数等于期望值（缺省 53——Story 7-6 W-11）。

任一不通过则以非零退出码结束（pre-commit ``pre-push`` 钩子与 ``make validate-schemas`` 共用）。

使用方法：
    poetry run python scripts/tools/validate_schemas.py [--spec PATH ...] [--expect-events 53]
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_EVENTS_PACKAGE = "src.domain.events"
_EVENTS_DIR = _REPO_ROOT / "src" / "domain" / "events"
_DEFAULT_STRICT_SPEC = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
_DEFAULT_LENIENT_SPEC = _REPO_ROOT / "docs" / "api" / "openapi-embedding.yaml"
_DEFAULT_EXPECT_EVENTS = 53


def _load_dotenv() -> None:
    """按 CLI 入口同款方式加载 ``.env``（不存在时静默跳过；不覆盖既有环境变量）。"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(_REPO_ROOT / ".env")


def _resolve_service() -> Any:
    """经组合根解析 R2 端口 ``api_contract_service``（bootstrap 幂等：注册表已初始化则跳过，防 ``ConflictError``）。"""
    _load_dotenv()
    from src.domain.ports.registry import _global_registry
    from src.domain.ports.resolver import get_resolver

    if _global_registry.get("agent_workflow_use_case") is None:
        from src.composition_root import bootstrap

        bootstrap()
    return get_resolver().resolve("api_contract_service")


def _display(spec: Path) -> str:
    """仓库内路径显示为相对路径，仓库外（如临时样本）显示绝对路径。"""
    try:
        return str(spec.relative_to(_REPO_ROOT))
    except ValueError:
        return str(spec)


def _check_spec(service: Any, spec: Path, *, enforce_domain_error: bool) -> bool:
    """执行 ``check_spec`` 并打印报告；返回是否通过。"""
    report = asyncio.run(service.check_spec(str(spec), enforce_domain_error=enforce_domain_error))
    identity = report.identity
    print(
        f"📄 {_display(spec)}: {identity.title} {identity.api_version} "
        f"({identity.path_count} 路径 / {identity.operation_count} 操作 / "
        f"{len(identity.pending_operations)} 待实现)"
    )
    ok = bool(report.is_valid)
    for issue in report.structural_issues:
        print(f"  ❌ 结构: {issue}")
    for issue in report.purity_issues:
        print(f"  ❌ 纯净度: {issue}")
    print("  ✅ 通过" if ok else "  ❌ 未通过")
    return ok


def _check_event_registry(expected: int) -> bool:
    """校验领域事件包级注册：包内注册键集合 == 包内 ``DomainEvent`` 子类声明的 ``event_type`` 集合且计数等于期望值。

    仅统计 ``src/domain/events`` 包内定义的事件类——测试代码在进程内定义/登记的合成事件不参与
    （注册表是进程级全局的，模块级测试事件类会在收集期注册）。
    """
    from src.domain.events import DomainEvent

    defined = expected_events()
    registered = {
        event_type
        for event_type, cls in DomainEvent._registry.items()
        if getattr(cls, "__module__", "").startswith(_EVENTS_PACKAGE)
    }
    ok = registered == defined and len(defined) == expected
    print(f"📦 领域事件注册: 包内注册 {len(registered)} / 包内定义 {len(defined)}（期望 {expected}）")
    if not ok:
        print(f"  ❌ 未注册: {sorted(defined - registered) or '-'}；多余注册: {sorted(registered - defined) or '-'}")
        return False
    print("  ✅ 通过")
    return True


def _declared_event_type(statement: ast.AnnAssign) -> str | None:
    """读取 ``event_type`` 声明的字面量（``"X"`` 或 ``field(default="X", init=False)`` 两种形态）。"""
    value = statement.value
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    if isinstance(value, ast.Call):
        for keyword in value.keywords:
            if keyword.arg == "default" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                return keyword.value.value
    return None


def expected_events() -> set[str]:
    """静态扫描 ``src/domain/events/`` 下全部直接继承 ``DomainEvent`` 的类声明的 ``event_type`` 字面量集合。"""
    names: set[str] = set()
    for py_file in sorted(_EVENTS_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef) or not any(ast.unparse(base) == "DomainEvent" for base in node.bases):
                continue
            for statement in node.body:
                if (
                    isinstance(statement, ast.AnnAssign)
                    and isinstance(statement.target, ast.Name)
                    and statement.target.id == "event_type"
                ):
                    literal = _declared_event_type(statement)
                    if literal is not None:
                        names.add(literal)
    return names


def _parse_args(argv: list[str]) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="SDD 契约校验薄入口（R2 check_spec + 领域事件注册）")
    parser.add_argument(
        "--spec",
        action="append",
        type=Path,
        default=None,
        help="待校验规范路径（可重复；缺省主规范严格口径 + 嵌入微服务规范宽松口径）",
    )
    parser.add_argument(
        "--expect-events",
        type=int,
        default=_DEFAULT_EXPECT_EVENTS,
        help=f"领域事件包级注册期望数（缺省 {_DEFAULT_EXPECT_EVENTS}）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """执行校验并返回退出码（0 通过 / 1 失败）。"""
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    print("=" * 60)
    print("SDD 契约校验（R2 check_spec + 领域事件注册）")
    print("=" * 60)
    targets: list[tuple[Path, bool]] = (
        [(spec, True) for spec in args.spec] if args.spec else [(_DEFAULT_STRICT_SPEC, True), (_DEFAULT_LENIENT_SPEC, False)]
    )
    try:
        service = _resolve_service()
    except Exception as exc:  # 组合根装配失败属环境问题——报告并以非零退出，不静默
        print(f"❌ 组合根装配失败: {exc}")
        return 1
    success = True
    for spec, strict in targets:
        if not spec.is_file():
            print(f"❌ 规范文件不存在: {spec}")
            success = False
            continue
        success &= _check_spec(service, spec, enforce_domain_error=strict)
    success &= _check_event_registry(args.expect_events)
    print("=" * 60)
    print("✅ 契约校验通过" if success else "❌ 契约校验失败")
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
