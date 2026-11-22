"""确定性 LLM 端口替身（业界 Fake LLM 模式——LangChain FakeListChatModel 同型）。

定位（6-x `_make_fake_llm` 先例的共享化提取）：
    LLM 是外部 SaaS 边界——本替身豁免该边界，使依赖 LLM 的全链编排
    （REST 路由→用例→六阶段/BLM 八步→锁/守卫/序列化）**确定性真跑**，
    领域行为零 mock。真实 LLM 端到端面走独立 lane（SISYS_REAL_LLM_E2E=1
    时场景保留原有真实门控路径）。

分派键 = response_schema.__name__ 字符串身份（6-x 同款）：
    agent workflow 五 Schema（Perception/Plan/Verification/Reflection/
    ChainOfThought）+ BLM 八 Schema（GapAnalysis/六类型化子步骤/InsightSynthesis）。
generate 统一返回固定文本（tool engine Think/Code/Validate 三阶段输出为
纯文本记录面——无控制流解析依赖，R1 实测锚定）。

并发可测性（6-x hold_at_call/delay_sec 参数同型设计）：
    call_delay_sec 给每次 LLM 调用注入固定延迟——并发双跑场景下 A 链持锁
    窗口由延迟撑开，B 请求稳定落入锁等待 → 482 守卫「恰一 409」断言
    确定性成立（零延迟下 A 可能先完成、B 直接 200 使断言退化）。
"""

from __future__ import annotations

import asyncio
from typing import Any

from src.domain.ports.llm_client import LLMConfig, LLMResponse

_FAKE_STEP_SUMMARY_PREFIX = "Fake 替身产物"


class DeterministicLLMStub:
    """确定性 LLM 端口替身（LLMClientPort 三方法——generate/structured_generate/close）."""

    def __init__(self, *, call_delay_sec: float = 0.0) -> None:
        """初始化替身.

        Args:
            call_delay_sec: 每次 LLM 调用前固定延迟（并发场景锁窗口撑开用）.
        """
        self._delay = call_delay_sec
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        prompt: str,
        config: LLMConfig | None = None,
        system_prompt: str | None = None,
    ) -> LLMResponse:
        """标准生成替身（tool engine Think/Code/Validate——纯文本记录面）."""
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        self.calls.append({"kind": "generate", "prompt": prompt[:120], "system_prompt": system_prompt})
        return LLMResponse(content="STUB-OUTPUT: ok", model="deterministic-stub")

    async def structured_generate(
        self,
        prompt: str,
        response_schema: type[Any],
        config: LLMConfig | None = None,
        system_prompt: str | None = None,
    ) -> Any:
        """结构化生成替身（schema 身份分派——agent 五 Schema + BLM 八 Schema）."""
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        self.calls.append({"kind": "structured", "schema": response_schema.__name__, "prompt": prompt[:120]})
        schema_name = response_schema.__name__
        if schema_name == "PerceptionSchema":
            return response_schema(summary="任务上下文摘要（替身）：分析任务目标与约束")
        if schema_name == "PlanSchema":
            return response_schema(
                steps=[
                    {
                        "description": "直接推理分析任务（替身单步零工具）",
                        "tool_name": "",
                        "arguments": {},
                    }
                ],
                selected_tools=[],
            )
        if schema_name == "VerificationSchema":
            return response_schema(passed=True, confidence=0.9, rationale="替身验证：结构化检查通过")
        if schema_name == "ReflectionSchema":
            return response_schema(
                error_analysis="替身反思（正常链路不触达——仅验证失败路径调用）",
                revised_plan="",
                revised=False,
            )
        if schema_name == "ChainOfThoughtSchema":
            return response_schema(
                input_summary="回声面（服务组装层覆写）",
                reflection="一次通过（替身）",
                tools_used=[],
                constraints_check="约束核查通过（替身）",
                final_answer='{"answer": "替身最终答案"}',
            )
        # ---- BLM 八 Schema（6-x _make_fake_llm 合法返回值同款）----
        if schema_name == "GapAnalysisSchema":
            return response_schema(
                financial_gap="财务差距量化：营收达成率 82%，毛利率 -3.2pct",
                operational_gap="运营差距分析：交付周期延长与产能利用率不足",
                root_causes=["价格竞争侵蚀毛利", "供应链成本上升", "组织响应迟缓"],
                portfolio_health="业务组合健康度：核心业务稳健，新兴业务双低",
            )
        if schema_name == "TrendInsightSchema":
            return response_schema(
                summary=f"{_FAKE_STEP_SUMMARY_PREFIX}:trend（结构化要点）",
                findings=["发现一：政策与技术双趋势信号明确", "发现二：情景分化风险上升"],
                pestel_political="政策维度：补贴退坡与准入收紧",
                pestel_economic="经济维度：利率上行压制可选消费",
                pestel_social="社会维度：绿色出行消费习惯迁移",
                pestel_technological="技术维度：固态电池与智能驾驶演进",
                pestel_environmental="环境维度：碳排法规趋严",
                pestel_legal="法律维度：数据合规与知识产权要求升级",
                technology_roadmap=["短期：平台化架构降本", "中期：固态电池量产", "长期：智驾生态成型"],
                scenario_plans=["基准情景：渗透率稳步提升", "乐观情景：政策加码提速", "悲观情景：价格战侵蚀利润"],
            )
        if schema_name == "MarketCustomerInsightSchema":
            return response_schema(
                summary=f"{_FAKE_STEP_SUMMARY_PREFIX}:market_customer（结构化要点）",
                findings=["发现一：细分需求分化明显", "发现二：补能效率是首要痛点"],
                customer_segments=["价格敏感型家庭用户", "科技尝鲜型年轻用户", "运营降本型企业客户"],
                demand_priority_matrix=["续航与补能效率（最高优先）", "智能座舱体验（高优先）", "购车总价（中优先）"],
                value_proposition_map=["痛点：补能焦虑→收益：超充网络覆盖", "痛点：保值率低→收益：电池质保计划"],
            )
        if schema_name == "CompetitionInsightSchema":
            return response_schema(
                summary=f"{_FAKE_STEP_SUMMARY_PREFIX}:competition（结构化要点）",
                findings=["发现一：竞争强度处历史高位", "发现二：头部厂商成本优势扩大"],
                five_forces_supplier_power="供应商议价能力：中高（电池厂商集中度高）",
                five_forces_buyer_power="购买者议价能力：中（选择增多但转换成本存在）",
                five_forces_new_entrants="新进入者威胁：高（跨界造车与代工模式降低门槛）",
                five_forces_substitutes="替代品威胁：中（公共交通与共享出行部分替代）",
                five_forces_rivalry="现有竞争者强度：极高（价格战与渠道战并发）",
                competitor_radar=["研发能力：头部厂商 9/10", "成本控制：二线厂商 6/10", "渠道下沉：新势力 5/10"],
                strategy_recommendations=["以差异化配置避开正面价格战", "锁定上游电池产能对冲供应风险"],
            )
        if schema_name == "SelfInsightSchema":
            return response_schema(
                summary=f"{_FAKE_STEP_SUMMARY_PREFIX}:self（结构化要点）",
                findings=["发现一：三电自研是核心能力", "发现二：渠道与品牌存在短板"],
                internal_capabilities=["三电自研平台", "软件 OTA 体系", "海外渠道初步布局"],
                vrio_assessment=[
                    "三电平台：价值+稀有+难模仿+组织适配（核心能力）",
                    "软件体系：价值+稀有（潜力能力）",
                    "海外渠道：价值+非稀有（待强化）",
                ],
                resource_constraints=["研发预算受限", "电池产能依赖外部", "组织数字化人才缺口"],
            )
        if schema_name == "OpportunityInsightSchema":
            return response_schema(
                summary=f"{_FAKE_STEP_SUMMARY_PREFIX}:opportunity（结构化要点）",
                findings=["发现一：海外市场窗口期明确", "发现二：高端智能化溢价空间大"],
                opportunity_list=["海外新兴市场渗透", "高端智能化细分", "电池银行服务模式"],
                priority_ranking=["海外新兴市场（评分 9）", "高端智能化（评分 8）", "电池银行（评分 6）"],
                growth_path=["现产品×新市场：出海优先", "新产品×现市场：高端智能款", "新产品×新市场：能源服务"],
            )
        if schema_name == "OpportunityGapInsightSchema":
            return response_schema(
                summary=f"{_FAKE_STEP_SUMMARY_PREFIX}:opportunity_gap（结构化要点）",
                findings=["发现一：渠道差距是首要瓶颈", "发现二：品牌溢价能力不足"],
                gap_quantification=["海外渠道覆盖差距 40%", "高端品牌溢价能力差距 25%"],
                capability_match_matrix=["海外机会×渠道能力：弱匹配", "高端机会×品牌能力：中匹配"],
                closure_strategies=["合资并购获取渠道", "联名合作提升品牌溢价"],
            )
        if schema_name == "InsightSynthesisSchema":
            return response_schema(conclusions=["综合结论一：优先补强内部能力", "综合结论二：把握海外机会窗口"])
        # ---- 评估 Schema（5-7/5-8 评估链——agent run 用例后置钩子触达面）----
        if schema_name == "HallucinationEvaluationSchema":
            return response_schema(rationale="替身判定：输出与证据一致", hallucination_score=0.0)
        raise AssertionError(f"未知 response_schema: {response_schema!r}（替身分派面扩展点）")

    async def close(self) -> None:
        """端口关闭替身（no-op）."""
        return None


def inject_deterministic_llm(*, call_delay_sec: float = 0.0) -> DeterministicLLMStub:
    """注入确定性 LLM 替身+Sandbox 替身（resolver SINGLETON 缓存写入形态）.

    REST 端点内服务经 lazy resolve("llm_client"/"sandbox_executor") 消费——
    SINGLETON 缓存命中即返回替身（接口面无 override setter，测试基建直接
    写缓存；场景 teardown 的 _clear_resolver_caches 双清自动恢复真身）。

    Args:
        call_delay_sec: 每次 LLM 调用固定延迟（并发场景锁窗口撑开用）.

    Returns:
        替身实例（调用记录探针）.
    """
    from unittest.mock import AsyncMock

    from src.domain.ports.resolver import get_resolver
    from src.domain.ports.sandbox_executor import SandboxExecutor

    stub = DeterministicLLMStub(call_delay_sec=call_delay_sec)
    resolver = get_resolver()
    # llm_client 为 SINGLETON——写 _instances 缓存（resolve 命中）
    resolver._instances["llm_client"] = stub
    # sandbox_executor 为 SCOPED——写 _scoped_context 缓存（lifetime 实测锚定）。
    # 精确 pop（禁 clear 全表）：已缓存的工具链 SCOPED 实例（service→engine→
    # sandbox 装饰链）捕获旧真身 sandbox 须驱逐重建；全表 clear 会丢弃无关
    # SCOPED 实例（含持连接会话者）且无人 close——全量并行下 PG 连接池耗尽
    # （sorry, too many clients——实测教训）。
    for scoped_name in ("sandbox_executor", "tool_execution_service", "tool_execution_engine"):
        resolver._scoped_context.pop(scoped_name, None)
    sandbox = AsyncMock(spec=SandboxExecutor)
    sandbox.execute_code.return_value = {"status": "ok", "output": '{"valid": true}', "error": None}
    resolver._scoped_context["sandbox_executor"] = sandbox
    return stub
