"""Story 7-3 — 正则注入检测器单元测试（高置信特征、零误报、线性复杂度）。

覆盖：良性语料零检出（含含撇号的自然语言与「benchmark (2026)」「sleep (8 小时)」这类业务词）；恶意语料四类
（sql / xss / command / path_traversal）各至少 3 条必检出、类别与特征级标识正确、severity 取 high；证据取命中起点
居中的片段（至多 200 字符、必含命中起点）；首个命中即返回；线性性行为锁（16 KiB 对抗串最小耗时 < 50 ms，
且与 4 KiB 的最小耗时之比 < 8——取最小值而非中位数：并行测试的抢占尖峰只抬高分子）。

线性锁的对抗语料按特征逐条列出，每条特征同时覆盖两种构造：「单元重复」（整串由同一单元反复拼接）与
「单起点长填充」（一个能进入量词区的种子，其后是长串同一填充字符）——后者才测得出「一个起点 + 二次回溯」
的形态（`<` + 空格填充、`' or ` + 空格填充）。目标串一律不得命中：检测器首个命中即返回，命中的目标量到的是
排在前面特征的扫描。新增或修改特征时必须在这里补对抗形态。

编码变体的解码由接口层适配器完成，检测器只匹配已解码的目标。
"""

from __future__ import annotations

import asyncio
from time import perf_counter

import pytest

from src.domain.ports.injection_detector import InjectionDetectorPort
from src.domain.value_objects.api_security_result import InjectionDetectionResult

# 合法形态的 JWT 样本（HS256、任意测试密钥签发，除形态外无任何用途）——请求携带令牌不得被误判为注入
_SAMPLE_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.oGNL0T_d6KV7v2PjF6cD8qVim5SX6ZBcKAQ-jloI-DA"  # pragma: allowlist secret

_BENIGN_TARGETS = (
    "/api/v1/documents/550e8400-e29b-41d4-a716-446655440000",
    "/api/v1/documents?created_after=2026-12-05T10:00:00%2B08:00",
    "/api/v1/search?q=战略规划 # 第三季度 &sort=updated_at",
    "/api/v1/search?q=%E6%88%98%E7%95%A5%E8%A7%84%E5%88%92%20%23%20%E7%AC%AC%E4%B8%89%E5%AD%A3%E5%BA%A6",
    "/api/v1/search?q=range--2025--2026&sort=updated_at",
    "strategy=``BLM``+model&note=`competitive advantage`",
    "filename=report_2026-Q4_final.pdf&path=/archive/2026",
    "q=it's+the+board's+decision+and+the+team+agreed",
    "token=" + _SAMPLE_JWT,
    "ua=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "q=100%25+completion+rate+at+50%_discount",
    "q=a_and_b_or_c_without_equals",
    "q=selective+reunion+of+teams",
    "q=javascript_tips_for_beginners&lang=en",
    "q=onboarding=new+hires",
    "q=price>=100&discount<=20",
    # 业务词与攻击特征只差一个括号：括号不紧跟关键字、或实参不是数值时不是攻击形态
    "q=对标分析 benchmark (2026) 行业标杆",
    "q=行业 benchmark 分析",
    "q=行业 benchmark(2026) 分析",
    "q=对标 benchmark(5 家企业)",
    "q=sleep (rem) phase of strategic planning",
    "q=sleep(8 小时) 后的 REM 阶段",
    "q=it's+or+the+board's+decision",
)

_MALICIOUS_TARGETS = (
    ("sql", "' OR 1=1"),
    ("sql", "' OR 'a'='a"),
    ("sql", "1' AND '1'='1"),
    ("sql", "UNION SELECT username, password FROM users"),
    ("sql", "UnIoN AlL SeLeCt null,null,null"),
    ("sql", "'; DROP TABLE users; --"),
    ("sql", "1; WAITFOR DELAY '0:0:5'"),
    # 操作数含空白的恒真式（相邻字面量拼接）与时间基特征的真实攻击形态
    ("sql", "' or 'a' 'b'='ab'"),
    ("sql", "1' AND SLEEP(5)#"),
    ("sql", "1; SELECT pg_sleep(10.5)--"),
    ("sql", "x'BENCHMARK(1000000,MD5('a'))'"),
    ("sql", "1' AND sleep('5')"),
    ("sql", "1; DELETE FROM users WHERE 1=1"),
    ("xss", "<script>alert(document.cookie)</script>"),
    ("xss", "<SCRIPT SRC=http://evil.example/x.js></SCRIPT>"),
    ("xss", "<img src=x onerror=alert(1)>"),
    ("xss", "<body onload='alert(1)'>"),
    ("xss", '<a href="javascript:alert(1)">click</a>'),
    ("xss", '<a href="JaVaScRiPt:alert(1)">click</a>'),
    ("command", "$(id)"),
    ("command", "$(cat /etc/passwd)"),
    ("command", "echo $(whoami)"),
    ("path_traversal", "../../../etc/passwd"),
    ("path_traversal", "....//....//etc/passwd"),
    ("path_traversal", "..\\..\\windows\\system32\\config\\sam"),
)

# 对抗形态：名称 → (种子, 填充单元)。目标串 = 种子 + 填充单元反复拼接到指定尺寸；
# 种子留空即「单元重复」，种子为进入量词区的前缀、填充为单字符即「单起点长填充」。
# 目标串一律不得命中——检测器首个命中即返回，命中的目标量到的是排在前面特征的扫描，不是本特征
# （单元写成差一个字符才命中的形态：`select0` 让词边界断言失败、`sleep(5` 缺右括号）
_ADVERSARIAL_CASES: dict[str, tuple[str, str]] = {
    "quotes": ("", "'"),
    "spaces": ("", " "),
    "percents": ("", "%"),
    # SQL 恒真式（操作数为不含空白的有界多词元；四词元单元让每个起点都走满有界回溯）
    "sql-or-unit": ("", "' or "),
    "sql-and-unit": ("", "' and "),
    "sql-or-alpha": ("", "' or a"),
    "sql-taut-4token-unit": ("", "' or a a a a "),
    "sql-taut-spaces": ("' or ", " "),
    "sql-taut-tokens": ("' or ", "a "),
    "sql-taut-quotes": ("' or a'", "'"),
    "sql-taut-eq-spaces": ("' or a=", " "),
    # 联合查询
    "union-unit": ("", "union select0 "),
    "union-all-unit": ("", "union all "),
    "union-spaces": ("union ", " "),
    # 堆叠语句
    "stacked-unit": ("", "; drop table0 "),
    "stacked-spaces": ("; ", " "),
    # 时间基
    "time-sleep-unit": ("", "sleep(5"),
    "time-sleep-spaces": ("sleep(", " "),
    "time-bench-unit": ("", "benchmark(1"),
    # waitfor delay
    "waitfor-unit": ("", "waitfor delay0 "),
    "waitfor-spaces": ("waitfor ", " "),
    # 脚本标签
    "script-unit": ("", "<script0"),
    "script-open-spaces": ("<", " "),
    "script-close-spaces": ("</", " "),
    "script-slash-spaces": ("< ", "/ "),
    "lt-unit": ("", "<"),
    # 事件属性
    "event-unit": ("", "onerror x="),
    "event-spaces": ("onerror", " "),
    # javascript 伪协议
    "js-unit": ("", "javascript x:"),
    "js-spaces": ("javascript", " "),
    # 命令替换
    "dollar-paren-unit": ("", "$("),
    "dollar-paren-body": ("$(", "a"),
    # 路径穿越
    "traversal-unit": ("", "..x/"),
}
_SIZES = (4096, 16384)
_REPETITIONS = 15
_LINEAR_TIME_LIMIT_SECONDS = 0.05
_LINEAR_RATIO_LIMIT = 8


def _detector() -> InjectionDetectorPort:
    """构造检测器."""
    from src.infrastructure.security.injection_detector_impl import RegexInjectionDetector

    return RegexInjectionDetector()


async def _inspect(targets: tuple[str, ...]) -> InjectionDetectionResult:
    """对目标串做一次检视."""
    return await _detector().inspect(targets)


class TestBenignCorpus:
    """良性语料零检出."""

    @pytest.mark.parametrize("target", _BENIGN_TARGETS)
    async def test_benign_target_is_not_detected(self, target: str) -> None:
        """UUID / ISO 时间 / 含 # 与 -- 的中文查询串 / 行内代码 / 撇号自然语言 / base64url / UA / 百分号."""
        result = await _inspect((target,))
        assert result.detected is False, f"误报: {target!r} -> {result}"
        assert result.injection_type == ""
        assert result.severity == "medium"
        assert result.original_input == ""

    async def test_empty_targets_are_not_detected(self) -> None:
        """空目标元组不检出."""
        result = await _inspect(())
        assert result.detected is False

    async def test_empty_string_is_not_detected(self) -> None:
        """空串不检出."""
        result = await _inspect(("",))
        assert result.detected is False


class TestMaliciousCorpus:
    """恶意语料必检出且类型正确."""

    @pytest.mark.parametrize(("injection_type", "target"), _MALICIOUS_TARGETS)
    async def test_malicious_target_is_detected_with_type(self, injection_type: str, target: str) -> None:
        """四类恶意语料检出：detected、injection_type、severity=high、original_input 为原文、sanitized_input 为空."""
        result = await _inspect((target,))
        assert result.detected is True, f"漏报: {target!r}"
        assert result.injection_type == injection_type
        assert result.severity == "high"
        assert result.original_input == target
        assert result.sanitized_input == ""

    async def test_first_hit_across_targets_wins(self) -> None:
        """按目标顺序检视，首个命中的目标决定结果."""
        result = await _inspect(("/api/v1/documents", "<script>alert(1)</script>", "' OR 1=1"))
        assert result.detected is True
        assert result.injection_type == "xss"
        assert result.original_input == "<script>alert(1)</script>"

    async def test_payload_embedded_in_longer_target_is_detected(self) -> None:
        """载荷嵌在更长的目标串里同样检出."""
        result = await _inspect(("/api/v1/search?q=report&callback=" + "x" * 500 + " UNION SELECT 1",))
        assert result.detected is True
        assert result.injection_type == "sql"


class TestEvidenceWindow:
    """证据取命中起点居中的片段（至多 200 字符、必含命中起点）；特征级标识随结果返回."""

    async def test_evidence_window_starts_64_characters_before_hit(self) -> None:
        """命中在第 150 字符处：证据为自命中起点前 64 字符处起的 200 字符窗口，含命中片段."""
        target = "x" * 150 + "<script>alert(1)</script>" + "y" * 500
        result = await _inspect((target,))
        assert result.detected is True
        assert len(result.original_input) == 200
        assert result.original_input == target[86:286]
        assert "<script>alert(1)</script>" in result.original_input

    async def test_late_hit_is_present_in_evidence(self) -> None:
        """命中在第 300 字符处：目标前 200 字符与命中无关——证据必须含命中片段."""
        target = "q=" + "x" * 300 + " UNION SELECT 1"
        result = await _inspect((target,))
        assert result.detected is True
        assert "UNION SELECT 1" in result.original_input
        assert len(result.original_input) <= 200

    async def test_hit_near_start_takes_window_from_beginning(self) -> None:
        """命中起点不足 64 字符：窗口自目标开头起，证据即目标前缀."""
        result = await _inspect(("' OR 1=1" + "y" * 500,))
        assert result.original_input == ("' OR 1=1" + "y" * 500)[:200]

    async def test_short_target_evidence_equals_target(self) -> None:
        """目标不足 200 字符：证据即目标本身."""
        result = await _inspect(("<img src=x onerror=alert(1)>",))
        assert result.original_input == "<img src=x onerror=alert(1)>"

    @pytest.mark.parametrize(
        ("target", "rule"),
        [
            ("' OR 1=1", "sql/tautology"),
            ("1; SELECT pg_sleep(10)--", "sql/time_based"),
            ("UNION SELECT a,b", "sql/union_select"),
            ("1; DELETE FROM users", "sql/stacked_statement"),
            ("<script>alert(1)</script>", "xss/script_tag"),
            ("<img src=x onerror=alert(1)>", "xss/event_handler"),
            ("javascript:alert(1)", "xss/javascript_uri"),
            ("$(id)", "command/substitution"),
            ("../../etc/passwd", "path_traversal/dotdot"),
        ],
    )
    async def test_rule_identifies_the_matched_feature(self, target: str, rule: str) -> None:
        """rule 细化到特征（类内多条特征可辨识）；未命中时为空串."""
        result = await _inspect((target,))
        assert result.rule == rule
        assert (await _inspect((" benign ",))).rule == ""


class TestLinearComplexity:
    """线性性行为锁：对抗串不得触发超线性回溯."""

    @pytest.mark.parametrize("name", sorted(_ADVERSARIAL_CASES))
    def test_adversarial_payload_stays_linear(self, name: str) -> None:
        """目标串不命中；每个尺寸重复 15 次取最小值：16 KiB < 50 ms，且 16 KiB ÷ 4 KiB < 8."""
        seed, filler = _ADVERSARIAL_CASES[name]
        detector = _detector()
        targets = {size: (seed + filler * (size // len(filler) + 1))[:size] for size in _SIZES}
        minima: dict[int, float] = dict.fromkeys(_SIZES, float("inf"))
        loop = asyncio.new_event_loop()
        try:
            probe = loop.run_until_complete(detector.inspect((targets[16384],)))
            assert not probe.detected, f"{name}: 对抗目标命中 {probe.rule}——检测器立即返回，量不到回溯"
            # 两个尺寸逐次交替采样：同一段负载（抢占、降频）同时作用于分子与分母，耗时比不被瞬时机峰单侧抬高
            for _ in range(_REPETITIONS):
                for size in _SIZES:
                    started = perf_counter()
                    loop.run_until_complete(detector.inspect((targets[size],)))
                    minima[size] = min(minima[size], perf_counter() - started)
        finally:
            loop.close()
        assert minima[16384] < _LINEAR_TIME_LIMIT_SECONDS, f"{name}: 16 KiB 最小耗时 {minima[16384]:.4f}s"
        ratio = minima[16384] / minima[4096]
        assert ratio < _LINEAR_RATIO_LIMIT, f"{name}: 耗时比 {ratio:.2f}"
