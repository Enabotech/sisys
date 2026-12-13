"""CLI 无障碍命令组轻量控制器（Story 7-5）。

模块顶层严格零 Web 框架、零领域值对象/服务、零应用服务导入，仅在执行函数体内按需延迟导入，
守卫统一 CLI 启动开销 P95 < 500ms 与双子进程 ``sys.modules`` 轻量约束。
``--format json`` 与 ``--format accessible`` 保留完整结构，``--format table`` / ``--format pretty``
对齐 Story 7-4 ``system_controller.py`` 先例输出面向终端的人类可读扁平摘要（空列表用 ``"-"`` 占位）。

Author: SISYS Team
"""

from __future__ import annotations

import asyncio
import os
import stat
from collections.abc import Callable, Coroutine
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TypeVar

from src.interfaces.cli._params import OutputFormat
from src.interfaces.cli.controllers.base import (
    CommandContext,
    ensure_session,
    execute_command,
    to_decimal,
)
from src.interfaces.cli.formatters import get_formatter

PORT_NAME: str = "accessibility_service"

_VALID_THEMES: tuple[str, ...] = ("light", "dark", "high-contrast")
_VALID_TARGETS: tuple[str, ...] = ("normal_text", "large_text", "ui_component")
_VALID_LEVELS: tuple[str, ...] = ("AA", "AAA")
_VERDICT_OK = "[通过] PASS"
_VERDICT_NG = "[未通过] FAIL"
_SUMMARY_FORMATS: frozenset[str] = frozenset({OutputFormat.TABLE.value, OutputFormat.PRETTY.value})
_EMPTY_LIST_PLACEHOLDER = "-"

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


def _normalize_choice(value: str, allowed: tuple[str, ...], field: str, *, upper: bool = False) -> str:
    """按白名单执行大小写归一校验，非法值抛领域 ``ValidationError(201)``（严禁泄漏内置 ``ValueError``）。"""
    normalized = value.strip().upper() if upper else value.strip().lower()
    if normalized not in allowed:
        from src.domain.exceptions import ValidationError

        raise ValidationError(
            message=f"参数 {field} 不支持的值 {value!r}，允许值: {', '.join(allowed)}",
            context={"field": field, "reason": "unsupported_choice"},
        )
    return normalized


def _read_html_file_bounded(file_path: str, max_bytes: int) -> str:
    """原子非阻塞打开并有界读取本地 UTF-8 HTML 文件（防 NUL 路径、FIFO 阻塞、TOCTOU 与 OOM）。"""
    from src.domain.exceptions import NotFoundError, PermissionDeniedError, ValidationError

    if not file_path or "\x00" in file_path:
        raise ValidationError(
            message="待审计 HTML 文件路径无效（不能为空或包含 NUL 字节）",
            context={"field": "file", "reason": "invalid_path"},
        )

    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(file_path, flags)
    except (FileNotFoundError, IsADirectoryError) as exc:
        raise NotFoundError(
            message=f"待审计 HTML 文件不存在或不是普通文件: {file_path}",
            context={"resource": "html_file", "identifier": file_path},
        ) from exc
    except PermissionError as exc:
        raise PermissionDeniedError(
            message=f"无权限读取待审计 HTML 文件: {file_path}",
            context={"resource": "html_file", "identifier": file_path},
        ) from exc
    except OSError as exc:
        raise ValidationError(
            message=f"无法打开待审计 HTML 文件: {file_path}",
            context={"field": "file", "reason": "file_unreadable"},
        ) from exc

    try:
        try:
            st = os.fstat(fd)
        except OSError as exc:
            raise ValidationError(
                message=f"无法获取待审计 HTML 文件状态: {file_path}",
                context={"field": "file", "reason": "file_unreadable"},
            ) from exc

        if not stat.S_ISREG(st.st_mode):
            raise NotFoundError(
                message=f"待审计 HTML 文件不存在或不是普通文件: {file_path}",
                context={"resource": "html_file", "identifier": file_path},
            )

        if st.st_size > max_bytes:
            raise ValidationError(
                message=f"HTML 文件体积 {st.st_size} 字节超过上限 {max_bytes} 字节",
                context={"field": "file", "reason": "file_too_large"},
            )

        try:
            fh = os.fdopen(fd, "rb")
            fd = -1
            with fh:
                raw = fh.read(max_bytes + 1)
        except PermissionError as exc:
            raise PermissionDeniedError(
                message=f"无权限读取待审计 HTML 文件: {file_path}",
                context={"resource": "html_file", "identifier": file_path},
            ) from exc
        except OSError as exc:
            raise ValidationError(
                message=f"读取待审计 HTML 文件失败: {file_path}",
                context={"field": "file", "reason": "file_unreadable"},
            ) from exc
    finally:
        if fd >= 0:
            os.close(fd)

    if len(raw) > max_bytes:
        raise ValidationError(
            message=f"HTML 文件体积超过上限 {max_bytes} 字节",
            context={"field": "file", "reason": "file_too_large"},
        )

    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError(
            message=f"HTML 文件不是有效的 UTF-8 编码: {file_path}",
            context={"field": "file", "reason": "invalid_utf8"},
        ) from exc


def _summarize_tokens_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """将嵌套令牌快照扁平化为适合 ``table`` / ``pretty`` 终端阅读的摘要字典。"""
    fr = payload["focus_ring"]
    fs = payload["font_scale"]
    colors = payload["colors"]
    shortcuts = payload["shortcuts"]
    statuses = payload["statuses"]
    shortcut_keys = ", ".join(item["keys"] for item in shortcuts) or _EMPTY_LIST_PLACEHOLDER
    status_codes = ", ".join(item["status_code"] for item in statuses) or _EMPTY_LIST_PLACEHOLDER
    return {
        "wcag_standard": payload["wcag_standard"],
        "theme": payload["theme"],
        "wcag_level": payload["wcag_level"],
        "color_count": len(colors),
        "bg_primary": colors.get("bg_primary", _EMPTY_LIST_PLACEHOLDER),
        "text_primary": colors.get("text_primary", _EMPTY_LIST_PLACEHOLDER),
        "brand_primary": colors.get("brand_primary", _EMPTY_LIST_PLACEHOLDER),
        "focus_ring": f"{fr['width_px']}px {fr['style']} {fr['color']}",
        "font_scale": f"{fs['min_percent']}%-{fs['max_percent']}% (step {fs['step_percent']}%)",
        "reduced_motion_policy": payload["reduced_motion_policy"],
        "max_flash_frequency_hz": payload["max_flash_frequency_hz"],
        "shortcut_count": len(shortcuts),
        "shortcuts": shortcut_keys,
        "status_count": len(statuses),
        "statuses": status_codes,
    }


def _summarize_audit_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """将 HTML 审计报告扁平化为适合 ``table`` / ``pretty`` 终端阅读的摘要字典。"""
    checked = ", ".join(payload["checked_rules"]) or _EMPTY_LIST_PLACEHOLDER
    inapplicable = ", ".join(payload["inapplicable_rules"]) or _EMPTY_LIST_PLACEHOLDER
    issue_summaries = [f"{item['rule_id']}({item['severity']}): {item['message']}" for item in payload["issues"][:5]]
    if len(payload["issues"]) > 5:
        issue_summaries.append(f"... 共 {len(payload['issues'])} 项")
    return {
        "file": payload["file"],
        "level": payload["level"],
        "verdict": payload["verdict"],
        "passed": payload["passed"],
        "total_checks": payload["total_checks"],
        "passed_checks": payload["passed_checks"],
        "pass_rate": payload["pass_rate"],
        "issue_count": payload["issue_count"],
        "checked_rules": checked,
        "inapplicable_rules": inapplicable,
        "issues_summary": "; ".join(issue_summaries) if issue_summaries else _EMPTY_LIST_PLACEHOLDER,
    }


def run_tokens(
    resolve: Callable[[str], Any],
    *,
    theme: str,
    yes: bool,
    cost_budget: str | None,
    session: str,
    dry_run: bool,
    mock: bool,
    fmt: OutputFormat,
) -> int:
    """执行 ``sisys accessibility tokens`` 命令。"""
    norm_theme = _normalize_choice(theme, _VALID_THEMES, "theme")
    ctx = CommandContext(
        command="accessibility tokens",
        port_name=PORT_NAME,
        parameters={"theme": norm_theme},
        yes=yes,
        cost_budget=_parse_cost_budget(cost_budget),
        session=ensure_session(session),
        dry_run=dry_run,
        mock=mock,
        fmt=fmt.value,
    )

    def _real_runner(res: Callable[[str], Any]) -> int:
        service = res(PORT_NAME)
        snap = service.get_tokens(norm_theme)
        pal = snap.palette
        payload = {
            "wcag_standard": snap.wcag_standard,
            "theme": pal.theme,
            "wcag_level": pal.wcag_level.value,
            "colors": dict(pal.colors),
            "focus_ring": {
                "color": pal.focus_ring_color,
                "width_px": pal.focus_ring_width_px,
                "style": pal.focus_ring_style,
            },
            "font_scale": {
                "min_percent": pal.font_scale_min_percent,
                "max_percent": pal.font_scale_max_percent,
                "step_percent": pal.font_scale_step_percent,
            },
            "reduced_motion_supported": pal.reduced_motion_supported,
            "reduced_motion_policy": pal.reduced_motion_policy,
            "max_flash_frequency_hz": pal.max_flash_frequency_hz,
            "shortcuts": [
                {
                    "keys": s.keys,
                    "action_id": s.action_id,
                    "description_zh": s.description_zh,
                    "description_en": s.description_en,
                    "scope": s.scope,
                }
                for s in pal.shortcuts
            ],
            "statuses": [
                {
                    "status_code": st.status_code,
                    "tone": st.tone.value,
                    "label_zh": st.label_zh,
                    "label_en": st.label_en,
                    "symbol": st.symbol,
                    "aria_role": st.aria_role,
                    "aria_live": st.aria_live,
                    "foreground": st.foreground,
                    "background": st.background,
                    "contrast_ratio": st.contrast_ratio,
                }
                for st in snap.statuses
            ],
        }
        rendered_payload = _summarize_tokens_payload(payload) if ctx.fmt in _SUMMARY_FORMATS else payload
        print(get_formatter(ctx.fmt)(rendered_payload))
        return 0

    return execute_command(ctx, resolve, _real_runner)


def run_check_contrast(
    resolve: Callable[[str], Any],
    *,
    fg: str,
    bg: str,
    target: str,
    yes: bool,
    cost_budget: str | None,
    session: str,
    dry_run: bool,
    mock: bool,
    fmt: OutputFormat,
) -> int:
    """执行 ``sisys accessibility check-contrast`` 命令（查询态退出码恒为 0）。"""
    norm_target = _normalize_choice(target, _VALID_TARGETS, "target")
    ctx = CommandContext(
        command="accessibility check-contrast",
        port_name=PORT_NAME,
        parameters={"fg": fg, "bg": bg, "target": norm_target},
        yes=yes,
        cost_budget=_parse_cost_budget(cost_budget),
        session=ensure_session(session),
        dry_run=dry_run,
        mock=mock,
        fmt=fmt.value,
    )

    def _real_runner(res: Callable[[str], Any]) -> int:
        from src.application.ports.accessibility import ContrastPairInput
        from src.domain.value_objects.accessibility import ContrastTarget

        service = res(PORT_NAME)
        batch = service.validate_contrast_batch(
            [ContrastPairInput(foreground=fg, background=bg, target=ContrastTarget(norm_target), label="cli")]
        )
        ev = batch.results[0].evaluation
        payload = {
            "foreground": ev.foreground,
            "background": ev.background,
            "target": ev.target.value,
            "ratio": ev.ratio,
            "passes_aa": ev.passes_aa,
            "passes_aaa": ev.passes_aaa,
            "required_aa_ratio": ev.required_aa_ratio,
            "required_aaa_ratio": ev.required_aaa_ratio,
            "verdict": _VERDICT_OK if ev.passes_aa else _VERDICT_NG,
        }
        print(get_formatter(ctx.fmt)(payload))
        return 0

    return execute_command(ctx, resolve, _real_runner)


def run_audit_html(
    resolve: Callable[[str], Any],
    *,
    file_path: str,
    level: str,
    yes: bool,
    cost_budget: str | None,
    session: str,
    dry_run: bool,
    mock: bool,
    fmt: OutputFormat,
) -> int:
    """执行 ``sisys accessibility audit-html`` 命令（文件校验落位 ``real_runner``，查询态退出码恒为 0）。"""
    norm_level = _normalize_choice(level, _VALID_LEVELS, "level", upper=True)
    ctx = CommandContext(
        command="accessibility audit-html",
        port_name=PORT_NAME,
        parameters={"file": file_path, "level": norm_level},
        yes=yes,
        cost_budget=_parse_cost_budget(cost_budget),
        session=ensure_session(session),
        dry_run=dry_run,
        mock=mock,
        fmt=fmt.value,
    )

    def _real_runner(res: Callable[[str], Any]) -> int:
        from src.application.ports.accessibility import MAX_CLI_HTML_FILE_BYTES
        from src.domain.value_objects.accessibility import WcagLevel

        html_content = _read_html_file_bounded(file_path, MAX_CLI_HTML_FILE_BYTES)
        service = res(PORT_NAME)
        target_level = WcagLevel(norm_level)
        report = _run_coro(lambda: service.audit_html(html_content, level=target_level))
        payload = {
            "file": str(Path(file_path)),
            "level": report.level.value,
            "passed": report.passed,
            "verdict": _VERDICT_OK if report.passed else _VERDICT_NG,
            "total_checks": report.total_checks,
            "passed_checks": report.passed_checks,
            "pass_rate": report.pass_rate,
            "checked_rules": list(report.checked_rules),
            "inapplicable_rules": list(report.inapplicable_rules),
            "issue_count": len(report.issues),
            "issues": [
                {
                    "rule_id": item.rule_id,
                    "wcag_criterion": item.wcag_criterion,
                    "severity": item.severity.value,
                    "element": item.element,
                    "message": item.message,
                    "remediation": item.remediation,
                }
                for item in report.issues
            ],
        }
        rendered_payload = _summarize_audit_payload(payload) if ctx.fmt in _SUMMARY_FORMATS else payload
        print(get_formatter(ctx.fmt)(rendered_payload))
        return 0

    return execute_command(ctx, resolve, _real_runner)


__all__ = [
    "PORT_NAME",
    "run_audit_html",
    "run_check_contrast",
    "run_tokens",
]
