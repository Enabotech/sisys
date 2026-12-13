"""Story 7-5 — 接口层无障碍入站适配器（AccessibilityAdapter）单元测试（W-08）。

覆盖：
- 9 态双重编码真源表、高对比切换与未知状态码统一兜底 ``unknown`` 中性态
- 四级屏幕阅读器错误解析链（400 ``validation_errors``、422 ``errors``、领域 ``ValidationError``、
  领域 ``EntityValidationError`` 及空元组兜底）
- CLI 屏幕阅读器线性格式化（dict/list/嵌套/空值与空容器转「无」/``str`` 与 ``bytes`` 不按字符拆分/
  ``screen_reader`` 与 ``no_color`` 布尔开关/ANSI 清洗）
- ``is_no_color_enabled`` 严格遵守 no-color.org（``"0"``/``"false"``/``"1"`` 均生效，未设与 ``""`` 不生效）
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from src.domain.value_objects.accessibility import DUAL_ENCODED_STATUS_CODES
from src.interfaces.adapters.accessibility_adapter import AccessibilityAdapter


class TestAccessibilityAdapter:
    """W-08 承载类：AccessibilityAdapter 全部适配能力与边界测试。"""

    def setup_method(self) -> None:
        """初始化适配器实例。"""
        self.adapter = AccessibilityAdapter()

    def test_encode_status_all_nine_states_high_contrast_and_unknown_fallback(self) -> None:
        """9 态双重编码完整覆盖、高对比 ≥7.0:1、未知状态码统一回落 unknown。"""
        for code in DUAL_ENCODED_STATUS_CODES:
            encoded = self.adapter.encode_status(code)
            assert encoded.status_code == code
            assert encoded.label_zh and encoded.label_en and encoded.symbol
            assert encoded.contrast_ratio >= 4.5

            hc = self.adapter.encode_status(code, high_contrast=True)
            assert hc.contrast_ratio >= 7.0

            dark = self.adapter.encode_status(code, theme="dark")
            assert dark.contrast_ratio >= 6.85

        unknown = self.adapter.encode_status("nonexistent_state_xyz")
        assert unknown.status_code == "unknown"
        assert unknown.label_zh == "未知"
        assert unknown.label_en == "Unknown"
        assert unknown.symbol == "?"
        assert unknown.aria_role == "status"
        assert unknown.aria_live == "polite"

    def test_format_error_four_tier_resolution_chain(self) -> None:
        """四级错误解析链兼容 400/422/领域 ValidationError/EntityValidationError 与兜底。"""
        # 级别 1：FastAPI 400 context.validation_errors
        p1 = {
            "error": {
                "code": "EXCEPTION_201",
                "message": "Validation error",
                "context": {"validation_errors": [{"field": "body.theme", "message": "值无效"}]},
            },
            "request_id": "req-400",
        }
        r1 = self.adapter.format_error_for_screen_reader(p1)
        assert r1["role"] == "alert"
        assert r1["aria_live"] == "assertive"
        assert r1["request_id"] == "req-400"
        assert r1["error"] == p1["error"]
        assert r1["field_errors"] == ({"field": "body.theme", "message": "值无效"},)
        assert "EXCEPTION_201" in r1["announcement"]
        assert "body.theme" in r1["announcement"]
        assert "req-400" in r1["announcement"]

        # 级别 2：Pydantic 422 context.errors (loc/msg)
        p2 = {
            "error": {
                "code": "EXCEPTION_201",
                "message": "Data validation error",
                "context": {"errors": [{"loc": ("pairs", 0, "foreground"), "msg": "Input should be a valid string"}]},
            },
            "request_id": "req-422",
        }
        r2 = self.adapter.format_error_for_screen_reader(p2)
        assert r2["field_errors"] == ({"field": "pairs.0.foreground", "message": "Input should be a valid string"},)
        assert "pairs.0.foreground" in r2["announcement"]

        # 级别 3a：领域 ValidationError (field/reason)
        p3a = {
            "error": {
                "code": "EXCEPTION_201",
                "message": "主题无效",
                "context": {"field": "theme", "reason": "unsupported_theme"},
            },
            "request_id": "req-domain-201",
        }
        r3a = self.adapter.format_error_for_screen_reader(p3a)
        assert r3a["field_errors"] == ({"field": "theme", "message": "unsupported_theme"},)

        # 级别 3b：领域 EntityValidationError (entity/field/value)
        p3b = {
            "error": {
                "code": "EXCEPTION_242",
                "message": "字体缩放越界",
                "context": {"entity": "AccessibilityPreference", "field": "font_scale_percent", "value": "250"},
            },
            "request_id": "req-domain-242",
        }
        r3b = self.adapter.format_error_for_screen_reader(p3b)
        assert len(r3b["field_errors"]) == 1
        assert r3b["field_errors"][0]["field"] == "font_scale_percent"
        assert "250" in r3b["field_errors"][0]["message"]

        # 级别 4：兜底空元组
        p4 = {
            "error": {"code": "EXCEPTION_999", "message": "Internal server error", "context": {}},
            "request_id": "req-500",
        }
        r4 = self.adapter.format_error_for_screen_reader(p4)
        assert r4["field_errors"] == ()
        assert "EXCEPTION_999" in r4["announcement"]

    def test_format_cli_accessible_structures_switches_and_ansi_strip(self) -> None:
        """线性纯文本无竖线噪声、空值转「无」、str/bytes 不拆字符、布尔开关与 ANSI 清洗生效。"""
        colored = "\x1b[31m[未通过] FAIL\x1b[0m"
        assert self.adapter.strip_ansi(colored) == "[未通过] FAIL"

        # str / bytes 不按字符遍历
        assert self.adapter.format_cli_accessible("hello") == "hello"
        assert self.adapter.format_cli_accessible(b"utf8-\xff-ok") == "utf8-�-ok"

        # None / 空串 / 空容器统一渲染「无」
        empty_values: tuple[object, ...] = (None, "", [], {})
        for empty in empty_values:
            assert self.adapter.format_cli_accessible(empty) == "无"

        # dict + list + 嵌套：screen_reader=True 带「第 N 项」，no_color=True 剥 ANSI，无竖线
        payload = {
            "verdict": colored,
            "empty_field": None,
            "items": [{"name": "A"}, {"name": "B"}],
        }
        sr_out = self.adapter.format_cli_accessible(payload, screen_reader=True, no_color=True)
        assert "\x1b[" not in sr_out
        assert "|" not in sr_out
        assert "第 1 项" in sr_out
        assert "第 2 项" in sr_out
        assert "empty_field: 无" in sr_out

        # screen_reader=False 不加「第 N 项」；no_color=False 保留 ANSI
        plain_out = self.adapter.format_cli_accessible(payload, screen_reader=False, no_color=False)
        assert "第 1 项" not in plain_out
        assert "\x1b[31m" in plain_out

    def test_strip_ansi_osc8_st_c1_and_mixed_sequences(self) -> None:
        """strip_ansi 完整剥除 OSC 8 ST、未闭合 OSC、DCS/SOS/PM/APC 与 C1 序列，绝不吞噬正文。"""
        osc8_st = "\x1b]8;;https://example.com\x1b\\Click\x1b]8;;\x1b\\"
        assert self.adapter.strip_ansi(osc8_st) == "Click"
        mixed = "\x1b]8;;https://a\x1b\\hello\x1b]0;title\x07world"
        assert self.adapter.strip_ansi(mixed) == "helloworld"
        assert self.adapter.strip_ansi("\x9b31mred\x9b0m") == "red"
        assert self.adapter.strip_ansi("\x9d0;title\x9cplain") == "plain"
        # 未闭合 OSC 与接续 CSI、以及 DCS/APC（DCS 不认 BEL）
        assert self.adapter.strip_ansi("pre\x1b]8;;https://example.com") == "pre"
        assert self.adapter.strip_ansi("A\x1b]0;bad\x1b[31mKEEP\x1b[0m") == "AKEEP"
        assert self.adapter.strip_ansi("A\x1bPfoo\x07bar\x1b\\B") == "AB"
        assert self.adapter.strip_ansi("x\x1b_Gi=1;AAAA\x1b\\y") == "xy"

    def test_format_cli_accessible_edge_types_dag_and_cycles(self) -> None:
        """覆盖纯 ANSI 键/值回退「无」、None 键、Decimal/UUID、bytearray/memoryview、set 排序、DAG、环与 1500 层深度截断。"""
        assert self.adapter.format_cli_accessible("\x1b[31m\x1b[0m", no_color=True) == "无"
        assert self.adapter.format_cli_accessible({"k": "\x1b[31m\x1b[0m"}, no_color=True) == "k: 无"
        assert self.adapter.format_cli_accessible({"\x1b[31m\x1b[0m": "val"}, no_color=True) == "无: val"
        assert self.adapter.format_cli_accessible({None: "val"}, no_color=True) == "无: val"

        uid = UUID("3fa85f64-5717-4562-b3fc-2c963f66afa6")
        scalars = self.adapter.format_cli_accessible({"cost": Decimal("1.50"), "id": uid})
        assert "cost: 1.50" in scalars
        assert f"id: {uid}" in scalars

        assert self.adapter.format_cli_accessible(bytearray(b"abc")) == "abc"
        assert self.adapter.format_cli_accessible(memoryview(b"xyz")) == "xyz"

        # 异构 set 稳定排序不抛 TypeError
        set_out = self.adapter.format_cli_accessible({1, "1", "a"})
        assert "第 1 项: 1" in set_out and "第 2 项: 1" in set_out and "第 3 项: a" in set_out

        # DAG 共享非环节点两端完整渲染（不误判为循环）
        shared = {"tag": "shared"}
        dag_out = self.adapter.format_cli_accessible([shared, shared])
        assert dag_out.count("tag: shared") == 2
        assert "循环引用" not in dag_out

        # 真环安全截断不触发 RecursionError
        cyclic_dict: dict[str, Any] = {"name": "root"}
        cyclic_dict["self"] = cyclic_dict
        assert "循环引用" in self.adapter.format_cli_accessible(cyclic_dict)

        cyclic_list: list[Any] = []
        cyclic_list.append(cyclic_list)
        assert "循环引用" in self.adapter.format_cli_accessible(cyclic_list)

        # 1500 层非环深嵌套（dict 与 screen_reader=False list）均安全截断不抛 RecursionError
        deep_dict: dict[str, Any] = {"leaf": "ok"}
        for _ in range(1500):
            deep_dict = {"n": deep_dict}
        assert "嵌套深度超限" in self.adapter.format_cli_accessible(deep_dict)

        deep_list: list[Any] = ["leaf"]
        for _ in range(1500):
            deep_list = [deep_list]
        assert "嵌套深度超限" in self.adapter.format_cli_accessible(deep_list, screen_reader=False)

        # 深度 64 空容器与深度 63 自环在 screen_reader=True/False 下行为一致（空容器/环优先于深度截断）
        nested_empty: list[Any] = []
        for _ in range(64):
            nested_empty = [nested_empty]
        assert self.adapter.format_cli_accessible(nested_empty, screen_reader=False).strip() == "无"
        assert self.adapter.format_cli_accessible(nested_empty, screen_reader=True).endswith("无")

        deep_cycle_leaf: list[Any] = []
        deep_cycle_root: list[Any] = deep_cycle_leaf
        for _ in range(63):
            deep_cycle_root = [deep_cycle_root]
        deep_cycle_leaf.append(deep_cycle_root)
        assert "循环引用" in self.adapter.format_cli_accessible(deep_cycle_root, screen_reader=False)
        assert "循环引用" in self.adapter.format_cli_accessible(deep_cycle_root, screen_reader=True)

        r_bytes_loc = self.adapter.format_error_for_screen_reader(
            {
                "error": {
                    "code": "EXCEPTION_201",
                    "message": "校验错",
                    "context": {"errors": [{"loc": bytearray(b"ab"), "msg": "bad"}]},
                },
                "request_id": "req-b",
            }
        )
        assert r_bytes_loc["field_errors"][0]["field"] != "97.98"

    def test_format_error_edge_cases_empty_dict_blank_loc_and_scalar_loc(self) -> None:
        """级别 1/2 跳过空 dict 不遮蔽级别 3；过滤空白 loc；标量 loc=0 与仅 field 回退正确处理。"""
        # 空 dict 不遮蔽同 context 下的级别 3 field
        p_fallthrough = {
            "error": {
                "code": "EXCEPTION_201",
                "message": "顶层错误",
                "context": {"validation_errors": [{}], "field": "theme"},
            },
            "request_id": "req-fallthrough",
        }
        r_ft = self.adapter.format_error_for_screen_reader(p_fallthrough)
        assert r_ft["field_errors"] == ({"field": "theme", "message": "顶层错误"},)

        # 空白 loc=["", " "] 过滤后回退 unknown；标量 loc=0 保留 "0"
        p_loc = {
            "error": {
                "code": "EXCEPTION_201",
                "message": "校验错",
                "context": {
                    "errors": [
                        {"loc": ["", "   "], "msg": "bad"},
                        {"loc": 0, "msg": "zero_idx"},
                    ]
                },
            },
            "request_id": "req-loc",
        }
        r_loc = self.adapter.format_error_for_screen_reader(p_loc)
        assert r_loc["field_errors"] == (
            {"field": "unknown", "message": "bad"},
            {"field": "0", "message": "zero_idx"},
        )

    @pytest.mark.parametrize(
        ("env", "expected"),
        [
            ({}, False),
            ({"NO_COLOR": ""}, False),
            ({"NO_COLOR": "1"}, True),
            ({"NO_COLOR": "0"}, True),
            ({"NO_COLOR": "false"}, True),
        ],
    )
    def test_is_no_color_enabled_follows_no_color_org_spec(self, env: dict[str, str], expected: bool) -> None:
        """任意非空字符串（含 '0' 与 'false'）均启用无色模式，仅未设或空串不启用。"""
        assert self.adapter.is_no_color_enabled(env) is expected
