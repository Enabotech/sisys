"""Story 7-3 — 正则注入检测器单元测试（高置信特征、零误报、线性复杂度）。

覆盖：良性语料零检出（含含撇号的自然语言与「benchmark (2026)」「sleep (8 小时)」这类业务词）；恶意语料四类
（sql / xss / command / path_traversal）各至少 3 条必检出、类别与特征级标识正确、severity 取 high；证据以命中起点
为锚（至多 200 字符、必含命中起点；命中不超过 200 字符时含完整命中；窗口左缘落在凭据类参数的名里或值里时吸附到
命中之前的参数边界——残缺的密钥片段不入证据）；首个命中即返回；线性性行为锁
（16 KiB 对抗串最小耗时 < 50 ms，且与 4 KiB 的最小耗时之比 < 8——取最小值而非中位数：并行测试的抢占尖峰只抬高分子；
任一样本超过 1 秒即判失败——特征回退成三次方时 16 KiB 的单个样本要跑约 22 分钟）。

线性锁的对抗语料按特征逐条列出（特征标识 → 形态），每条特征同时覆盖两种构造：「单元重复」（整串由同一单元
反复拼接）与「单起点长填充」（一个能进入量词区的种子，其后是长串同一填充字符）——后者才测得出「一个起点 +
二次回溯」的形态（`<` + 空格填充、`' or ` + 空格填充）。目标串一律不得命中：检测器首个命中即返回，命中的目标量到的是
排在前面特征的扫描。新增或修改特征时必须在这里补对抗形态——TestAdversarialCorpusCoverage 把语料绑定到特征清单。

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

# 对抗语料：特征标识 → {形态名: (种子, 填充单元)}。目标串 = 种子 + 填充单元反复拼接到指定尺寸；
# 种子留空即「单元重复」，种子为进入量词区的前缀、填充为单字符即「单起点长填充」。
# "general" 是不针对单条特征的三种通用填充（全引号、全空格、全百分号），不参与双形态校验。
# 目标串一律不得命中——检测器首个命中即返回，命中的目标量到的是排在前面特征的扫描，不是本特征
# （单元写成差一个字符才命中的形态：`select0` 让词边界断言失败、`sleep(5` 缺右括号）。
# 新增或修改特征时必须在这里补对抗形态——TestAdversarialCorpusCoverage 把语料绑定到特征清单
_ADVERSARIAL_CASES: dict[str, dict[str, tuple[str, str]]] = {
    "general": {
        "quotes": ("", "'"),
        "spaces": ("", " "),
        "percents": ("", "%"),
    },
    "sql/tautology": {
        # 操作数为不含空白的有界多词元；四词元单元让每个起点都走满有界回溯
        "or-unit": ("", "' or "),
        "and-unit": ("", "' and "),
        "or-alpha": ("", "' or a"),
        "four-token-unit": ("", "' or a a a a "),
        "leading-spaces": ("' or ", " "),
        "operand-tokens": ("' or ", "a "),
        "operand-quotes": ("' or a'", "'"),
        "spaces-after-equals": ("' or a=", " "),
    },
    "sql/union_select": {
        "unit": ("", "union select0 "),
        "all-unit": ("", "union all "),
        "leading-spaces": ("union ", " "),
    },
    "sql/stacked_statement": {
        "unit": ("", "; drop table0 "),
        "leading-spaces": ("; ", " "),
    },
    "sql/time_based": {
        "sleep-unit": ("", "sleep(5"),
        "sleep-leading-spaces": ("sleep(", " "),
        "benchmark-unit": ("", "benchmark(1"),
    },
    "sql/waitfor_delay": {
        "unit": ("", "waitfor delay0 "),
        "leading-spaces": ("waitfor ", " "),
    },
    "xss/script_tag": {
        "unit": ("", "<script0"),
        "open-spaces": ("<", " "),
        "close-spaces": ("</", " "),
        "slash-spaces": ("< ", "/ "),
        "lt-unit": ("", "<"),
    },
    "xss/event_handler": {
        "unit": ("", "onerror x="),
        "leading-spaces": ("onerror", " "),
    },
    "xss/javascript_uri": {
        "unit": ("", "javascript x:"),
        "leading-spaces": ("javascript", " "),
    },
    "command/substitution": {
        "unit": ("", "$("),
        "body": ("$(", "a"),
    },
    "path_traversal/dotdot": {
        "unit": ("", "..x/"),
        "tail": ("..x", "a"),
    },
}
# 参数化用的扁平清单：(用例 id, 种子, 填充单元)
_ADVERSARIAL_TARGETS: tuple[tuple[str, str, str], ...] = tuple(
    (f"{rule}:{name}", seed, filler) for rule, forms in _ADVERSARIAL_CASES.items() for name, (seed, filler) in forms.items()
)
# 采样尺寸由小到大：特征回退成超线性时，小尺寸样本先触发快速失败
_SIZES = (1024, 4096, 16384)
_REPETITIONS = 15
_LINEAR_TIME_LIMIT_SECONDS = 0.05
_LINEAR_RATIO_LIMIT = 8
_SINGLE_SAMPLE_ABORT_SECONDS = 1.0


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
    """证据以命中起点为锚（至多 200 字符、必含命中起点；命中不超过 200 字符时含完整命中；
    左缘落在凭据类参数段内时吸附到参数边界）；特征级标识随结果返回."""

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

    async def test_long_hit_takes_the_whole_match_and_gives_up_context(self) -> None:
        """命中 187 字符（操作数 180 字符的恒真式，其后接非单词分隔符）：上文让位到 13 字符，证据以完整命中收尾."""
        hit = "' or " + "a" * 180 + "=1"
        target = "q=" + "x" * 200 + hit + "&next=/report"
        result = await _inspect((target,))
        assert len(hit) == 187
        start = target.index(hit)
        assert result.original_input == target[start - 13 : start - 13 + 200]
        assert result.original_input.endswith(hit)

    async def test_hit_longer_than_the_limit_starts_the_evidence(self) -> None:
        """命中 300 字符（超过证据上限）：无上文，证据以命中起点起、只含其开头 200 字符."""
        hit = "' or " + "b" * 293 + "=1"
        target = "q=" + "x" * 200 + hit + "&next=/report"
        result = await _inspect((target,))
        assert len(hit) == 300
        assert result.original_input == hit[:200]

    async def test_window_cut_inside_a_credential_parameter_snaps_to_the_next_delimiter(self) -> None:
        """窗口左缘落在凭据类参数的名里或值里：吸附到命中之前的下一个分隔符，残缺的密钥片段不入证据
        （脱敏靠「参数名=」识别，名被切掉或值被截断时都认不出来）."""
        name_cut = "api_key=SK-LEFTCUT-0123456789&b=1&c=xxx&d=" + "e" * 26 + "' or 1=1"
        value_cut = "?a=1&refresh_token=" + "R" * 70 + "&b=" + "e" * 20 + "' or 1=1"
        for target in (name_cut, value_cut):
            delimiter_at = target.index("&b=")
            naive_start = target.index("' or 1=1") - 64
            assert 0 < naive_start < delimiter_at, "样本构造：朴素窗口起点应落在凭据参数的段内"
            result = await _inspect((target,))
            assert result.detected is True
            assert result.original_input == target[delimiter_at:], target
            assert "SK-LEFTCUT" not in result.original_input and "RRRR" not in result.original_input

    async def test_match_inside_a_credential_parameter_starts_the_evidence_at_the_hit(self) -> None:
        """命中落在凭据类参数自己的值里、之前没有分隔符：证据从命中起点起，不带残缺的值."""
        target = "access_token=" + "T" * 100 + "' or 1=1&z=1"
        result = await _inspect((target,))
        assert result.original_input == "' or 1=1&z=1"

    async def test_window_cut_inside_a_non_credential_parameter_keeps_the_context(self) -> None:
        """非凭据类参数的段不被吸附：窗口照旧取命中之前 64 字符的上文（脱敏本就不处理它们，保留排障信息）."""
        target = "?x=" + "y" * 70 + "&b=" + "e" * 20 + "' or 1=1"
        result = await _inspect((target,))
        assert result.original_input == target[32:]
        assert result.original_input.startswith("y")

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


class TestAdversarialCorpusCoverage:
    """对抗语料绑定到特征清单：加特征必须同时补两种构造的对抗形态."""

    def test_every_feature_has_both_constructions(self) -> None:
        """语料的键集合恰为特征清单加 general；每条特征至少一条「单元重复」（种子为空）与一条「单起点长填充」（种子非空）."""
        from src.infrastructure.security.injection_detector_impl import RegexInjectionDetector

        rules = {rule for rule, _, _ in RegexInjectionDetector.FEATURES}
        assert set(_ADVERSARIAL_CASES) == rules | {"general"}
        for rule in sorted(rules):
            seeds = [seed for seed, _ in _ADVERSARIAL_CASES[rule].values()]
            assert "" in seeds, f"{rule}: 缺「单元重复」形态"
            assert any(seeds), f"{rule}: 缺「单起点长填充」形态"

    def test_parametrized_targets_mirror_the_corpus(self) -> None:
        """参数化清单与语料一一对应（用例 id 不重复）."""
        identifiers = [identifier for identifier, _, _ in _ADVERSARIAL_TARGETS]
        assert len(identifiers) == len(set(identifiers))
        assert len(identifiers) == sum(len(forms) for forms in _ADVERSARIAL_CASES.values())


class TestLinearComplexity:
    """线性性行为锁：对抗串不得触发超线性回溯."""

    @pytest.mark.parametrize(("identifier", "seed", "filler"), _ADVERSARIAL_TARGETS)
    def test_adversarial_payload_stays_linear(self, identifier: str, seed: str, filler: str) -> None:
        """目标串不命中；三个尺寸由小到大交替采样各 15 次取最小值：16 KiB < 50 ms，且 16 KiB ÷ 4 KiB < 8.

        每个样本停表后即断言——任一样本超过 1 秒立刻判失败：特征回退成三次方时 16 KiB 的单个样本要跑约 22 分钟，
        不快速失败则 CI 以作业超时收场。
        """
        detector = _detector()
        targets = {size: (seed + filler * (size // len(filler) + 1))[:size] for size in _SIZES}
        minima: dict[int, float] = dict.fromkeys(_SIZES, float("inf"))
        loop = asyncio.new_event_loop()
        try:
            # 尺寸由小到大、逐轮交替：同一段负载（抢占、降频）同时作用于分子与分母，耗时比不被瞬时机峰单侧抬高
            for _ in range(_REPETITIONS):
                for size in _SIZES:
                    started = perf_counter()
                    result = loop.run_until_complete(detector.inspect((targets[size],)))
                    elapsed = perf_counter() - started
                    assert not result.detected, f"{identifier}: 对抗目标命中 {result.rule}——检测器立即返回，量不到回溯"
                    assert elapsed < _SINGLE_SAMPLE_ABORT_SECONDS, (
                        f"{identifier}: {size} B 单样本耗时 {elapsed:.3f}s 超过 {_SINGLE_SAMPLE_ABORT_SECONDS}s"
                        "——特征已回退成超线性"
                    )
                    minima[size] = min(minima[size], elapsed)
        finally:
            loop.close()
        assert minima[16384] < _LINEAR_TIME_LIMIT_SECONDS, f"{identifier}: 16 KiB 最小耗时 {minima[16384]:.4f}s"
        ratio = minima[16384] / minima[4096]
        assert ratio < _LINEAR_RATIO_LIMIT, f"{identifier}: 耗时比 {ratio:.2f}"
