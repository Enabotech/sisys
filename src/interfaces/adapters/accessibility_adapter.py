"""接口层无障碍设计（WCAG 2.1 AA）入站适配器（R4）。

提供：
- 9 态色盲友好双重编码（方法体内延迟导入 ``WcagComplianceService``，模块顶层零领域/Web 框架导入）；
- 面向屏幕阅读器的四级错误摘要适配（兼容 400 ``validation_errors``、422 ``errors``、
  领域 ``ValidationError`` / ``EntityValidationError`` 及兜底）；
- 面向屏幕阅读器的 CLI 线性纯文本格式化与 ECMA-48 ANSI 清洗（含环引用与有界深度防栈溢出）；
- 遵循 https://no-color.org/ 的 ``NO_COLOR`` 环境变量检测。

Author: SISYS Team
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.domain.value_objects.accessibility import DualEncodedStatus

# ECMA-48 完整转义序列：OSC（BEL/ST/ESC 前瞻/\Z）→ DCS/SOS/PM/APC（仅 ST/ESC 前瞻/\Z）→ 7/8-bit CSI → 2 字节 Fe
_ANSI_ESCAPE_RE = re.compile(
    r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c|(?=\x1b)|\Z)"
    r"|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f])[^\x1b\x9c]*(?:\x1b\\|\x9c|(?=\x1b)|\Z)"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|\x1b[@-Z\\-_]"
)
_EMPTY_LABEL = "无"
_CYCLE_LABEL = "（循环引用，已省略）"
_MAX_DEPTH_LABEL = "（嵌套深度超限，已省略）"
_MAX_RENDER_DEPTH = 64
_LIKE_BYTES = (bytes, bytearray, memoryview)


class AccessibilityAdapter:
    """无障碍设计入站适配器（R4 外部表示与辅助技术适配）。"""

    @staticmethod
    def strip_ansi(text: str) -> str:
        """剥除文本中的 ANSI 转义控制序列（覆盖 OSC 8、DCS/SOS/PM/APC、7/8-bit CSI、未闭合尾序列与 Fe）。

        Args:
            text: 原始字符串。

        Returns:
            清理 ANSI 控制码后的纯文本。
        """
        return _ANSI_ESCAPE_RE.sub("", text)

    @staticmethod
    def is_no_color_enabled(env: Mapping[str, str] | None = None) -> bool:
        """按 https://no-color.org/ 规范判断是否启用无色模式。

        任意非空字符串（包含 ``"0"``、``"false"``、``"1"``）均视为启用无色模式；
        仅变量未设置或为空串 ``""`` 时返回 ``False``。

        Args:
            env: 可选环境变量映射，缺省读取 ``os.environ``。

        Returns:
            ``True`` 表示应当禁用 ANSI 颜色输出。
        """
        source = env if env is not None else os.environ
        return bool(source.get("NO_COLOR"))

    def encode_status(
        self,
        status_code: str,
        *,
        high_contrast: bool = False,
        theme: str | None = None,
    ) -> DualEncodedStatus:
        """将系统状态码转换为色盲友好双重编码表示，未知码统一兜底 ``unknown``。

        Args:
            status_code: 状态码字符串。
            high_contrast: 是否使用高对比度 AAA 色板（当 ``theme`` 为 ``None`` 时生效）。
            theme: 可选显式主题名（``light`` / ``dark`` / ``high-contrast``），传入时优先于 ``high_contrast``。

        Returns:
            ``DualEncodedStatus`` 值对象。

        Raises:
            ValidationError: 显式传入不支持的 ``theme`` 时抛出（``EXCEPTION_201``）。
        """
        from src.domain.services.wcag_compliance_service import WcagComplianceService

        return WcagComplianceService().encode_status(status_code, high_contrast=high_contrast, theme=theme)

    def format_error_for_screen_reader(self, error_payload: Mapping[str, Any]) -> dict[str, Any]:
        """将统一 HTTP 错误载荷适配为屏幕阅读器可读的告警摘要结构。

        遵循四级字段错误解析链：
        1. ``context.validation_errors``（FastAPI 400 ``RequestValidationError``）；
        2. ``context.errors``（Pydantic 422 ``PydanticValidationError``）；
        3. 顶层 ``context.field``（领域 ``ValidationError`` / ``EntityValidationError``）；
        4. 空元组兜底。

        Args:
            error_payload: 符合 ``DomainErrorResponse`` 结构的错误响应字典。

        Returns:
            保留原 ``error`` / ``request_id`` 并附加 ``role``、``aria_live``、
            ``announcement`` 与 ``field_errors`` 的字典。
        """
        raw_error = error_payload.get("error")
        error_dict: Mapping[str, Any] = raw_error if isinstance(raw_error, Mapping) else {}
        code = str(error_dict.get("code") or "EXCEPTION_999")
        message = str(error_dict.get("message") or "请求处理失败")
        request_id = str(error_payload.get("request_id") or "unknown")
        raw_context = error_dict.get("context")
        context: Mapping[str, Any] = raw_context if isinstance(raw_context, Mapping) else {}

        field_errors = self._extract_field_errors(context, message)
        if field_errors:
            details = "；".join(f"字段 {item['field']}：{item['message']}" for item in field_errors)
            announcement = f"错误 {code}：{message}。明细：{details}。请求追踪编号：{request_id}。"
        else:
            announcement = f"错误 {code}：{message}。请求追踪编号：{request_id}。"

        return {
            "role": "alert",
            "aria_live": "assertive",
            "code": code,
            "request_id": request_id,
            "announcement": announcement,
            "field_errors": field_errors,
            "error": dict(error_dict),
        }

    @staticmethod
    def _extract_field_errors(
        context: Mapping[str, Any],
        fallback_message: str,
    ) -> tuple[dict[str, str], ...]:
        """按四级解析链归一提取字段错误元组（跳过空 dict，对字段与 loc 做空白归一）。"""
        # 级别 1：FastAPI 400 RequestValidationError -> context.validation_errors
        val_errors = context.get("validation_errors")
        if isinstance(val_errors, Sequence) and not isinstance(val_errors, (str, bytes)):
            items: list[dict[str, str]] = []
            for entry in val_errors:
                if not isinstance(entry, Mapping) or not entry:
                    continue
                raw_field = entry.get("field")
                raw_msg = entry.get("message")
                field_clean = str(raw_field).strip() if raw_field is not None else ""
                msg_clean = str(raw_msg).strip() if raw_msg is not None else ""
                if not field_clean and not msg_clean:
                    continue
                items.append({"field": field_clean or "unknown", "message": msg_clean or fallback_message})
            if items:
                return tuple(items)

        # 级别 2：Pydantic 422 PydanticValidationError -> context.errors (loc/msg)
        pyd_errors = context.get("errors")
        if isinstance(pyd_errors, Sequence) and not isinstance(pyd_errors, (str, bytes)):
            items = []
            for entry in pyd_errors:
                if not isinstance(entry, Mapping) or not entry:
                    continue
                raw_loc = entry.get("loc")
                if isinstance(raw_loc, Sequence) and not isinstance(raw_loc, (str, bytes)):
                    loc_parts = [str(part).strip() for part in raw_loc if str(part).strip()]
                    loc_clean = ".".join(loc_parts)
                elif raw_loc is not None:
                    loc_clean = str(raw_loc).strip()
                else:
                    loc_clean = ""
                raw_msg = entry.get("msg") if entry.get("msg") is not None else entry.get("message")
                msg_clean = str(raw_msg).strip() if raw_msg is not None else ""
                if not loc_clean and not msg_clean:
                    continue
                items.append({"field": loc_clean or "unknown", "message": msg_clean or fallback_message})
            if items:
                return tuple(items)

        # 级别 3：领域 ValidationError / EntityValidationError -> 顶层 context.field
        top_field = context.get("field")
        if top_field is not None and str(top_field).strip():
            field_name = str(top_field).strip()
            reason = context.get("reason")
            if reason is not None and str(reason).strip():
                detail_msg = str(reason).strip()
            elif "entity" in context or "value" in context:
                parts: list[str] = []
                if context.get("entity") is not None:
                    parts.append(f"实体 {context['entity']}")
                if context.get("value") is not None:
                    parts.append(f"无效值 {context['value']}")
                detail_msg = "，".join(parts) if parts else fallback_message
            else:
                detail_msg = fallback_message
            return ({"field": field_name, "message": detail_msg},)

        # 级别 4：兜底空元组
        return ()

    def format_cli_accessible(
        self,
        payload: Any,
        *,
        screen_reader: bool = True,
        no_color: bool = True,
    ) -> str:
        """将任意结构化载荷渲染为面向屏幕阅读器的线性纯文本。

        显式排除 ``str``/``bytes``/``bytearray``/``memoryview`` 避免按元素拆分，
        ``None``/空串/纯 ANSI 串（``no_color=True``）/空容器均渲染为 ``"无"``，
        并对嵌套容器维持活动祖先集防循环引用与独立 ``depth`` 深度上限防 ``RecursionError``。

        Args:
            payload: 待渲染的任意数据载荷。
            screen_reader: ``True`` 时为列表条目追加「第 N 项」语义序号前缀。
            no_color: ``True`` 时剥除全部 ANSI 控制序列。

        Returns:
            线性无装饰框文本字符串。
        """
        active_ids: set[int] = set()
        lines = self._render_lines(
            payload,
            indent=0,
            depth=0,
            screen_reader=screen_reader,
            no_color=no_color,
            active_ids=active_ids,
        )
        rendered = "\n".join(lines) if lines else _EMPTY_LABEL
        return self.strip_ansi(rendered) if no_color else rendered

    def _render_lines(
        self,
        value: Any,
        *,
        indent: int,
        depth: int,
        screen_reader: bool,
        no_color: bool,
        active_ids: set[int],
    ) -> list[str]:
        """将任意数据递归转为线性行列表（独立 depth 上限防栈溢出，活动祖先集 add/discard 防环且不误伤 DAG）。"""
        prefix = "  " * indent
        if self._is_scalar(value):
            return [f"{prefix}{self._scalar_text(value, no_color)}"]
        if depth >= _MAX_RENDER_DEPTH:
            return [f"{prefix}{_MAX_DEPTH_LABEL}"]

        if isinstance(value, Mapping):
            if not value:
                return [f"{prefix}{_EMPTY_LABEL}"]
            obj_id = id(value)
            if obj_id in active_ids:
                return [f"{prefix}{_CYCLE_LABEL}"]
            active_ids.add(obj_id)
            try:
                lines: list[str] = []
                for key, val in value.items():
                    key_text = self._scalar_text(key, no_color)
                    if self._is_scalar(val):
                        lines.append(f"{prefix}{key_text}: {self._scalar_text(val, no_color)}")
                    elif self._is_empty_container(val):
                        lines.append(f"{prefix}{key_text}: {_EMPTY_LABEL}")
                    elif id(val) in active_ids:
                        lines.append(f"{prefix}{key_text}: {_CYCLE_LABEL}")
                    elif depth + 1 >= _MAX_RENDER_DEPTH:
                        lines.append(f"{prefix}{key_text}: {_MAX_DEPTH_LABEL}")
                    else:
                        lines.append(f"{prefix}{key_text}:")
                        lines.extend(
                            self._render_lines(
                                val,
                                indent=indent + 1,
                                depth=depth + 1,
                                screen_reader=screen_reader,
                                no_color=no_color,
                                active_ids=active_ids,
                            )
                        )
                return lines
            finally:
                active_ids.discard(obj_id)

        if isinstance(value, (Sequence, set, frozenset)):
            items = self._stable_items(value)
            if not items:
                return [f"{prefix}{_EMPTY_LABEL}"]
            obj_id = id(value)
            if obj_id in active_ids:
                return [f"{prefix}{_CYCLE_LABEL}"]
            active_ids.add(obj_id)
            try:
                lines = []
                for idx, item in enumerate(items, start=1):
                    if screen_reader:
                        if self._is_scalar(item):
                            lines.append(f"{prefix}第 {idx} 项: {self._scalar_text(item, no_color)}")
                        elif self._is_empty_container(item):
                            lines.append(f"{prefix}第 {idx} 项: {_EMPTY_LABEL}")
                        elif id(item) in active_ids:
                            lines.append(f"{prefix}第 {idx} 项: {_CYCLE_LABEL}")
                        elif depth + 1 >= _MAX_RENDER_DEPTH:
                            lines.append(f"{prefix}第 {idx} 项: {_MAX_DEPTH_LABEL}")
                        else:
                            lines.append(f"{prefix}第 {idx} 项:")
                            lines.extend(
                                self._render_lines(
                                    item,
                                    indent=indent + 1,
                                    depth=depth + 1,
                                    screen_reader=screen_reader,
                                    no_color=no_color,
                                    active_ids=active_ids,
                                )
                            )
                    else:
                        lines.extend(
                            self._render_lines(
                                item,
                                indent=indent,
                                depth=depth + 1,
                                screen_reader=screen_reader,
                                no_color=no_color,
                                active_ids=active_ids,
                            )
                        )
                return lines
            finally:
                active_ids.discard(obj_id)

        return [f"{prefix}{self._scalar_text(value, no_color)}"]

    @staticmethod
    def _stable_items(value: Any) -> list[Any]:
        """将集合/序列转为稳定有序列表（``set`` 按类型全名与字符串双键排序消除哈希随机性）。"""
        if isinstance(value, (set, frozenset)):
            return sorted(value, key=lambda item: (type(item).__qualname__, str(item)))
        return list(value)

    @staticmethod
    def _is_scalar(value: Any) -> bool:
        """反向判定标量：排除 ``Mapping``/非字符序列/集合，使 ``Decimal``/``UUID`` 等单行展示。"""
        if value is None or isinstance(value, (str, *_LIKE_BYTES, bool, int, float)):
            return True
        return not isinstance(value, (Mapping, Sequence, set, frozenset))

    @staticmethod
    def _is_empty_container(value: Any) -> bool:
        """判断值是否为空映射或空集合/非字符序列。"""
        if isinstance(value, Mapping):
            return len(value) == 0
        if isinstance(value, (Sequence, set, frozenset)) and not isinstance(value, (str, *_LIKE_BYTES)):
            return len(value) == 0
        return False

    def _scalar_text(self, value: Any, no_color: bool = True) -> str:
        """将标量值转为可读文本（``no_color`` 下先剥 ANSI 再判空回退「无」）。"""
        if value is None:
            return _EMPTY_LABEL
        if isinstance(value, _LIKE_BYTES):
            decoded = bytes(value).decode("utf-8", errors="replace")
            text = self.strip_ansi(decoded) if no_color else decoded
            return text if text else _EMPTY_LABEL
        if isinstance(value, str):
            text = self.strip_ansi(value) if no_color else value
            return text if text else _EMPTY_LABEL
        if isinstance(value, bool):
            return "是" if value else "否"
        text = self.strip_ansi(str(value)) if no_color else str(value)
        return text if text else _EMPTY_LABEL


__all__ = ["AccessibilityAdapter"]
