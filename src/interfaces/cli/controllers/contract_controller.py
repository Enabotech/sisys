"""CLI 契约治理命令组轻量控制器（Story 7-6）。

模块顶层严格零 Web 框架、零 YAML / 校验器、零领域与应用服务导入——``yaml`` / ``openapi-spec-validator`` /
``pydantic`` 等重模块全部延迟到 ``real_runner`` 函数体内经端口解析后使用（控制器只消费
``ApiContractServicePort`` 与 ``OpenApiSpecLoaderPort`` 的返回 DTO），守卫统一 CLI 启动开销 P95 < 500ms 与
双子进程 ``sys.modules`` 轻量约束。``--format json`` 与 ``--format accessible`` 保留完整结构，
``--format table`` / ``--format pretty`` 输出面向终端的人类可读扁平摘要（Story 7-4 / 7-5 先例）。

退出码：``check`` 以 ``is_valid``、``compat`` 以 ``is_compatible``、``diff`` 以 ``breaking_count == 0`` 判定
0 / 1；守卫异常（``ValidationError`` 等）向上传播由入口统一映射。

Author: SISYS Team
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from decimal import Decimal, InvalidOperation
from typing import Any, TypeVar

from src.interfaces.cli._params import OutputFormat
from src.interfaces.cli.controllers.base import (
    CommandContext,
    ensure_session,
    execute_command,
    to_decimal,
)
from src.interfaces.cli.formatters import get_formatter

PORT_NAME: str = "api_contract_service"
LOADER_PORT_NAME: str = "openapi_spec_loader"

_SUMMARY_FORMATS: frozenset[str] = frozenset({OutputFormat.TABLE.value, OutputFormat.PRETTY.value})
_EMPTY_LIST_PLACEHOLDER = "-"
_SUMMARY_ISSUE_LIMIT = 5
_SEVERITY_BREAKING = "breaking"
_SEVERITY_NON_BREAKING = "non_breaking"
_SEVERITY_INFO = "info"
_DEPRECATED_REMOVAL_KIND = "DEPRECATED_OPERATION_REMOVED"

_T = TypeVar("_T")


def _run_coro(coro_factory: Callable[[], Coroutine[Any, Any, _T]]) -> _T:
    """在独立事件循环中运行协程；若已处于运行循环内则提前抛 ``RuntimeError`` 防未 await 协程告警。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())
    raise RuntimeError("无法在正在运行的事件循环中同步调用 CLI 协程入口")


def _parse_cost_budget(raw: str | None) -> Decimal | None:
    """将 CLI ``--cost-budget`` 字符串解析为有限非负 ``Decimal``，非法值抛 ``ValidationError(201)``。"""
    if raw is None:
        return None
    from src.domain.exceptions import ValidationError

    try:
        value = to_decimal(raw)
    except InvalidOperation as exc:
        raise ValidationError(
            message=f"无效的成本预算金额: {raw!r}",
            context={"field": "cost_budget", "reason": "invalid_decimal"},
        ) from exc
    if value is None or not value.is_finite() or value < Decimal("0"):
        raise ValidationError(
            message=f"成本预算必须为有限非负数值: {raw!r}",
            context={"field": "cost_budget", "reason": "invalid_budget_value"},
        )
    return value


def _validate_path(value: str, field: str) -> str:
    """校验路径参数非空且不含 NUL 字节（防 ``ValueError: embedded null byte`` 击穿统一异常体系）。"""
    if not value or "\x00" in value:
        from src.domain.exceptions import ValidationError

        raise ValidationError(
            message=f"参数 {field} 的路径无效（不能为空或包含 NUL 字节）",
            context={"field": field, "reason": "invalid_path"},
        )
    return value


def _normalize_window(raw: int) -> int:
    """校验基线窗口在 ``1..MAX_BASELINE_WINDOW`` 内（守卫先于 resolve，窗口上限单一真源取自领域常量）。"""
    from src.domain.exceptions import ValidationError
    from src.domain.value_objects.api_contract import MAX_BASELINE_WINDOW

    if not 1 <= raw <= MAX_BASELINE_WINDOW:
        raise ValidationError(
            message=f"基线窗口须为 1..{MAX_BASELINE_WINDOW} 的整数，实际 {raw}",
            context={"field": "window", "reason": "window_out_of_range", "allowed": [1, MAX_BASELINE_WINDOW]},
        )
    return raw


def _enum_name(value: Any) -> str:
    """枚举取 ``name``（如 ``OPERATION_REMOVED``），非枚举原样转字符串。"""
    return str(getattr(value, "name", value))


def _enum_value(value: Any) -> str:
    """枚举取 ``value``（如 ``breaking``），非枚举原样转字符串。"""
    return str(getattr(value, "value", value))


def _change_view(change: Any) -> dict[str, str]:
    """单项变更的 CLI 报告视图。"""
    return {
        "kind": _enum_name(change.kind),
        "severity": _enum_value(change.severity),
        "location": change.location,
        "detail": change.detail,
    }


def _count(changes: tuple[Any, ...], severity: str) -> int:
    """按严重度值计数。"""
    return sum(1 for change in changes if _enum_value(change.severity) == severity)


def _join_limited(items: tuple[str, ...], limit: int) -> str:
    """拼接前 ``limit`` 项并以省略标记提示余量；空列表占位 ``-``。"""
    if not items:
        return _EMPTY_LIST_PLACEHOLDER
    joined = "; ".join(items[:limit])
    return f"{joined} ... 共 {len(items)} 项" if len(items) > limit else joined


def _render(ctx: CommandContext, payload: dict[str, Any], summary: dict[str, Any]) -> None:
    """按格式输出：``json`` / ``accessible`` 完整结构，``table`` / ``pretty`` 扁平摘要。"""
    renderer = get_formatter(ctx.fmt)
    print(renderer(summary if ctx.fmt in _SUMMARY_FORMATS else payload))


def _check_views(spec: str, report: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """``check`` 报告的完整载荷与扁平摘要。"""
    identity = report.identity
    issues = (*report.structural_issues, *report.purity_issues)
    payload = {
        "spec": spec,
        "identity": {
            "openapi_version": identity.openapi_version,
            "title": identity.title,
            "api_version": identity.api_version,
            "path_count": identity.path_count,
            "operation_count": identity.operation_count,
            "pending_operations": list(identity.pending_operations),
        },
        "structural_issues": list(report.structural_issues),
        "purity_issues": list(report.purity_issues),
        "enforce_domain_error": report.enforce_domain_error,
        "is_valid": report.is_valid,
    }
    summary = {
        "spec": spec,
        "title": identity.title,
        "api_version": identity.api_version,
        "paths": identity.path_count,
        "operations": identity.operation_count,
        "pending_operation_count": len(identity.pending_operations),
        "issue_count": len(issues),
        "issues": _join_limited(issues, _SUMMARY_ISSUE_LIMIT),
        "valid": "是" if report.is_valid else "否",
    }
    return payload, summary


def _compat_views(current: str, baselines_dir: str, window: int, report: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """``compat`` 报告的完整载荷与扁平摘要。"""
    payload = {
        "current": current,
        "baselines_dir": baselines_dir,
        "window": window,
        "current_version": report.current_version,
        "baselines": [
            {
                "version": item.version,
                "breaking_count": item.breaking_count,
                "non_breaking_count": item.non_breaking_count,
                "info_count": item.info_count,
                "is_compatible": item.is_compatible,
            }
            for item in report.baselines
        ],
        "breaking_changes": [_change_view(change) for change in report.breaking_changes],
        "is_compatible": report.is_compatible,
    }
    baselines_text = ", ".join(f"{item.version}(破坏 {item.breaking_count})" for item in report.baselines)
    summary = {
        "current": current,
        "current_version": report.current_version,
        "window": window,
        "baseline_count": len(report.baselines),
        "baselines": baselines_text or _EMPTY_LIST_PLACEHOLDER,
        "breaking_change_count": len(report.breaking_changes),
        "breaking_changes": _join_limited(
            tuple(f"{_enum_name(c.kind)} {_enum_value(c.severity)} {c.location}" for c in report.breaking_changes),
            _SUMMARY_ISSUE_LIMIT,
        ),
        "compatible": "是" if report.is_compatible else "否",
    }
    return payload, summary


def _diff_views(current: str, baseline: str, report: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """``diff`` 报告的完整载荷与扁平摘要。"""
    changes = tuple(report.changes)
    payload = {
        "current": current,
        "baseline": baseline,
        "current_version": report.current_version,
        "baseline_version": report.baseline_version,
        "changes": [_change_view(change) for change in changes],
        "breaking_count": _count(changes, _SEVERITY_BREAKING),
        "non_breaking_count": _count(changes, _SEVERITY_NON_BREAKING),
        "info_count": _count(changes, _SEVERITY_INFO),
        "allowed_removal_count": sum(1 for change in changes if _enum_name(change.kind) == _DEPRECATED_REMOVAL_KIND),
        "truncated": report.truncated,
    }
    breaking = tuple(f"{_enum_name(c.kind)} {c.location}" for c in changes if _enum_value(c.severity) == _SEVERITY_BREAKING)
    summary = {
        "current": current,
        "baseline": baseline,
        "current_version": report.current_version,
        "baseline_version": report.baseline_version,
        "breaking": payload["breaking_count"],
        "non_breaking": payload["non_breaking_count"],
        "info": payload["info_count"],
        "allowed_removal": payload["allowed_removal_count"],
        "truncated": "是" if report.truncated else "否",
        "breaking_changes": _join_limited(breaking, _SUMMARY_ISSUE_LIMIT),
    }
    return payload, summary


async def _load_both(loader: Any, current: str, baseline: str) -> tuple[Any, Any]:
    """经 R1 加载器依次加载当前与基线文档。"""
    return await loader.load(current), await loader.load(baseline)


def run_check(
    resolve: Callable[[str], Any],
    *,
    spec: str,
    enforce_domain_error: bool,
    yes: bool,
    cost_budget: str | None,
    session: str,
    dry_run: bool,
    mock: bool,
    fmt: OutputFormat,
) -> int:
    """执行 ``sisys contract check``：结构校验 + 纯净度 lint，``is_valid`` 为假退出 1。

    路径守卫（空 / NUL → 201）与文件存在性 / 体量 / 编码校验（R3 加载器）均位于 ``real_runner``——
    ``--dry-run`` 与 ``--mock`` 零磁盘 IO、零 resolve。
    """
    ctx = CommandContext(
        command="contract check",
        port_name=PORT_NAME,
        parameters={"spec": spec, "enforce_domain_error": enforce_domain_error},
        yes=yes,
        cost_budget=_parse_cost_budget(cost_budget),
        session=ensure_session(session),
        dry_run=dry_run,
        mock=mock,
        fmt=fmt.value,
    )

    def _real_runner(res: Callable[[str], Any]) -> int:
        norm_spec = _validate_path(spec, "spec")
        service = res(PORT_NAME)
        report = _run_coro(lambda: service.check_spec(norm_spec, enforce_domain_error=enforce_domain_error))
        payload, summary = _check_views(norm_spec, report)
        _render(ctx, payload, summary)
        return 0 if report.is_valid else 1

    return execute_command(ctx, resolve, _real_runner)


def run_compat(
    resolve: Callable[[str], Any],
    *,
    spec: str,
    baselines: str,
    window: int,
    yes: bool,
    cost_budget: str | None,
    session: str,
    dry_run: bool,
    mock: bool,
    fmt: OutputFormat,
) -> int:
    """执行 ``sisys contract compat``：对窗口内基线逐对 diff，存在破坏性变更退出 1。

    路径守卫与窗口校验（``1..MAX_BASELINE_WINDOW`` → 201）位于 ``real_runner``——``--dry-run`` 先于窗口校验。
    """
    ctx = CommandContext(
        command="contract compat",
        port_name=PORT_NAME,
        parameters={"spec": spec, "baselines": baselines, "window": window},
        yes=yes,
        cost_budget=_parse_cost_budget(cost_budget),
        session=ensure_session(session),
        dry_run=dry_run,
        mock=mock,
        fmt=fmt.value,
    )

    def _real_runner(res: Callable[[str], Any]) -> int:
        norm_spec = _validate_path(spec, "spec")
        norm_baselines = _validate_path(baselines, "baselines")
        norm_window = _normalize_window(window)
        service = res(PORT_NAME)
        report = _run_coro(lambda: service.check_compatibility(norm_spec, norm_baselines, window=norm_window))
        payload, summary = _compat_views(norm_spec, norm_baselines, norm_window, report)
        _render(ctx, payload, summary)
        return 0 if report.is_compatible else 1

    return execute_command(ctx, resolve, _real_runner)


def run_diff(
    resolve: Callable[[str], Any],
    *,
    current: str,
    baseline: str,
    yes: bool,
    cost_budget: str | None,
    session: str,
    dry_run: bool,
    mock: bool,
    fmt: OutputFormat,
) -> int:
    """执行 ``sisys contract diff``：加载两份文档逐对 diff，存在破坏性变更退出 1。"""
    ctx = CommandContext(
        command="contract diff",
        port_name=PORT_NAME,
        parameters={"current": current, "baseline": baseline},
        yes=yes,
        cost_budget=_parse_cost_budget(cost_budget),
        session=ensure_session(session),
        dry_run=dry_run,
        mock=mock,
        fmt=fmt.value,
    )

    def _real_runner(res: Callable[[str], Any]) -> int:
        norm_current = _validate_path(current, "current")
        norm_baseline = _validate_path(baseline, "baseline")
        loader = res(LOADER_PORT_NAME)
        current_doc, baseline_doc = _run_coro(lambda: _load_both(loader, norm_current, norm_baseline))
        report = res(PORT_NAME).diff(current_doc, baseline_doc)
        payload, summary = _diff_views(norm_current, norm_baseline, report)
        _render(ctx, payload, summary)
        return 0 if payload["breaking_count"] == 0 else 1

    return execute_command(ctx, resolve, _real_runner)


__all__ = ["LOADER_PORT_NAME", "PORT_NAME", "run_check", "run_compat", "run_diff"]
