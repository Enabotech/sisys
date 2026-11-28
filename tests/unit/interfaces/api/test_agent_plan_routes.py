"""agent 运行与 plan 生成路由单元测试（Story 7-2 Task 4 循环 A）。

覆盖面：agent run（agent_id UUID path 参数[非 UUID→400 Pydantic 实测映射]/
调用契约/AgentNotFoundError 443→404+error.code 精确断言）/plan generate
（三参数透传——plan_id 接口层 UUID 校验并规范化为 canonical 字符串/per-plan 锁并发串行化[模块级锁——进入/退出
区间不重叠判别]/PlanningStateError 482→409）/认证断言。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.domain.value_objects.token_payload import TokenPayload

_AGENT_ID = uuid.UUID("88888888-8888-8888-8888-888888888888")


def _make_token() -> TokenPayload:
    """认证 override stub。"""
    return TokenPayload(
        user_id=uuid.UUID("99999999-9999-9999-9999-999999999999"),
        username="agent-plan-routes-user",
        roles=("admin",),
        exp=datetime(2099, 1, 1, tzinfo=UTC),
    )


def _make_agent_result() -> Any:
    """构造 AgentWorkflowResult 测试替身（元数据子集面——响应序列化仅触达三属性）。"""
    from types import SimpleNamespace

    return SimpleNamespace(
        workflow_status="completed",
        retry_count=0,
        executed_phases=("perception", "plan"),
    )


def _make_planning_result(plan_id: str) -> Any:
    """构造 BlmPlanningResult 测试替身（元数据子集面）。"""
    from types import SimpleNamespace

    return SimpleNamespace(
        plan_id=plan_id,
        agent_id=str(_AGENT_ID),
        degraded_steps=(),
        execution_ms=100,
    )


def _make_app(agent_use_case: AsyncMock | None = None, planning_use_case: AsyncMock | None = None) -> FastAPI:
    """装配 agent+plan 路由应用（_make_app 工厂先例）。"""
    from src.interfaces.api.agents import create_agents_router
    from src.interfaces.api.exception_handlers import register_exception_handlers
    from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware
    from src.interfaces.api.plans import create_plans_router

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)

    def _override() -> TokenPayload:
        return _make_token()

    app.include_router(create_agents_router(agent_use_case=agent_use_case, get_current_user_override=_override))
    app.include_router(create_plans_router(planning_use_case=planning_use_case, get_current_user_override=_override))
    return app


class TestAgentRunEndpoint:
    """POST /api/v1/agents/{agent_id}/run 端点契约。"""

    @pytest.mark.asyncio
    async def test_agent_run_returns_200(self) -> None:
        """run 成功响应（AgentWorkflowResult 元数据子集——workflow_status）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_agent_result()
        app = _make_app(agent_use_case=use_case)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": "分析任务"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["workflow_status"] == "completed"
        assert body["executed_phases"] == ["perception", "plan"]

    @pytest.mark.asyncio
    async def test_agent_run_call_contract(self) -> None:
        """调用契约断言（execute(agent_id, task)——agent_id UUID 非 role）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_agent_result()
        app = _make_app(agent_use_case=use_case)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": "分析任务"})
        use_case.execute.assert_awaited_once_with(_AGENT_ID, "分析任务")

    @pytest.mark.asyncio
    async def test_agent_run_not_found_returns_404_code_443(self) -> None:
        """agent 不存在 → AgentNotFoundError 443→404（error.code 精确断言——R6-4）。"""
        from src.domain.exceptions.agent_exceptions import AgentNotFoundError

        use_case = AsyncMock()
        use_case.execute.side_effect = AgentNotFoundError(agent_id=str(_AGENT_ID))
        app = _make_app(agent_use_case=use_case)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": "分析任务"})
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_443"

    @pytest.mark.asyncio
    async def test_agent_run_invalid_uuid_returns_400(self) -> None:
        """非 UUID agent_id → 400（Pydantic 类型注解——RequestValidationError 实测映射）。"""
        app = _make_app(agent_use_case=AsyncMock())
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/v1/agents/not-a-uuid/run", json={"task": "分析任务"})
        assert resp.status_code == 400


class TestPlanGenerateEndpoint:
    """POST /api/v1/plans/generate 端点契约。"""

    @pytest.mark.asyncio
    async def test_plan_generate_returns_200(self) -> None:
        """generate 成功响应（BlmPlanningResult 元数据子集）。"""
        plan_id = str(uuid.uuid4())
        use_case = AsyncMock()
        use_case.execute.return_value = _make_planning_result(plan_id)
        app = _make_app(planning_use_case=use_case)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/plans/generate",
                json={"agent_id": str(_AGENT_ID), "task": "生成规划", "plan_id": plan_id},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["plan_id"] == plan_id
        assert body["execution_ms"] == 100

    @pytest.mark.asyncio
    async def test_plan_generate_call_contract(self) -> None:
        """三参数透传断言（agent_id UUID/task/plan_id str——端口签名现实）。"""
        plan_id = str(uuid.uuid4())
        use_case = AsyncMock()
        use_case.execute.return_value = _make_planning_result(plan_id)
        app = _make_app(planning_use_case=use_case)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post(
                "/api/v1/plans/generate",
                json={"agent_id": str(_AGENT_ID), "task": "生成规划", "plan_id": plan_id},
            )
        use_case.execute.assert_awaited_once_with(_AGENT_ID, "生成规划", plan_id)

    @pytest.mark.asyncio
    async def test_plan_generate_concurrent_planning_state_409(self) -> None:
        """PlanningStateError 482→409（并发双跑守卫语义兜底——error.code 精确 482）。"""
        from src.domain.exceptions.planning_exceptions import PlanningStateError

        use_case = AsyncMock()
        use_case.execute.side_effect = PlanningStateError(plan_id="p1", transition="rerun")
        app = _make_app(planning_use_case=use_case)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/plans/generate",
                json={"agent_id": str(_AGENT_ID), "task": "生成规划", "plan_id": str(uuid.uuid4())},
            )
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "EXCEPTION_482"

    @pytest.mark.asyncio
    async def test_plan_generate_per_plan_lock_serializes(self) -> None:
        """per-plan 锁并发串行化断言（确定性屏障形态——A 持锁挂起期间 B 请求不得完成）.

        判别机制：A 进入 execute 后挂起（持锁）；此时 B 请求发出并等待一个短窗——
        锁生效则 B 阻塞在锁上（请求未完成）；锁失效则 B 立即完成（断言红）。
        最后放行 A → B 获锁执行 → 双 200。xdist 调度差异免疫（无让渡时序依赖）。
        """
        plan_id = str(uuid.uuid4())
        a_entered = asyncio.Event()
        a_can_exit = asyncio.Event()
        use_case = AsyncMock()

        async def _execute_first(agent_id: Any, task: str, plan_id_param: str | None = None) -> Any:
            a_entered.set()
            await a_can_exit.wait()  # A 持锁挂起
            return _make_planning_result(plan_id or plan_id_param or "p")

        def _execute_second(agent_id: Any, task: str, plan_id_param: str | None = None) -> Any:
            return _make_planning_result("p")

        call_count = {"n": 0}

        async def _dispatch(agent_id: Any, task: str, plan_id_param: str | None = None) -> Any:
            call_count["n"] += 1
            if call_count["n"] == 1:
                return await _execute_first(agent_id, task, plan_id_param)
            return _make_planning_result("p")

        use_case.execute.side_effect = _dispatch
        app = _make_app(planning_use_case=use_case)
        transport = ASGITransport(app=app)

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            payload = {"agent_id": str(_AGENT_ID), "task": "并发", "plan_id": plan_id}
            task_a = asyncio.create_task(client.post("/api/v1/plans/generate", json=payload))
            await asyncio.wait_for(a_entered.wait(), timeout=5.0)  # A 已持锁挂起
            task_b = asyncio.create_task(client.post("/api/v1/plans/generate", json=payload))
            # 锁生效：B 阻塞（短窗内未完成）；锁失效：B 立即完成 → done 非空 → 红
            done, pending = await asyncio.wait({task_b}, timeout=0.2)
            assert not done and len(pending) == 1, "锁未生效：B 在 A 持锁期间完成了执行"
            a_can_exit.set()  # 放行 A
            resp_a, resp_b = await asyncio.wait_for(asyncio.gather(task_a, task_b), timeout=5.0)
        assert resp_a.status_code == 200
        assert resp_b.status_code == 200

    @pytest.mark.asyncio
    async def test_plan_generate_lock_shared_across_app_instances(self) -> None:
        """per-plan 锁为模块级（跨 app 实例共享——R1 变异判别锚点）.

        两独立 app 实例（同一 plans 模块）共享同一 use_case：A 走 app1 持锁
        挂起，B 走 app2 同 plan_id——模块级锁下 B 阻塞（锁字典跨实例共享）；
        实例级锁形态下 B 立即完成（断言红——变异锚点）。
        """
        plan_id = str(uuid.uuid4())
        a_entered = asyncio.Event()
        a_can_exit = asyncio.Event()
        use_case = AsyncMock()
        call_count = {"n": 0}

        async def _dispatch(agent_id: Any, task: str, plan_id_param: str | None = None) -> Any:
            call_count["n"] += 1
            if call_count["n"] == 1:
                a_entered.set()
                await a_can_exit.wait()
            return _make_planning_result("p")

        use_case.execute.side_effect = _dispatch
        app1 = _make_app(planning_use_case=use_case)
        app2 = _make_app(planning_use_case=use_case)
        payload = {"agent_id": str(_AGENT_ID), "task": "跨实例", "plan_id": plan_id}

        transport1 = ASGITransport(app=app1)
        transport2 = ASGITransport(app=app2)
        async with AsyncClient(transport=transport1, base_url="http://t1") as c1:
            task_a = asyncio.create_task(c1.post("/api/v1/plans/generate", json=payload))
            await asyncio.wait_for(a_entered.wait(), timeout=5.0)
            async with AsyncClient(transport=transport2, base_url="http://t2") as c2:
                task_b = asyncio.create_task(c2.post("/api/v1/plans/generate", json=payload))
                done, pending = await asyncio.wait({task_b}, timeout=0.2)
                assert not done and len(pending) == 1, "锁为实例级：app2 的同 plan 请求未被 app1 的锁阻塞"
                a_can_exit.set()
                resp_a, resp_b = await asyncio.wait_for(asyncio.gather(task_a, task_b), timeout=5.0)
        assert resp_a.status_code == 200
        assert resp_b.status_code == 200

    @pytest.mark.asyncio
    async def test_plan_generate_different_plans_not_blocked(self) -> None:
        """不同 plan_id 不互相阻塞（per-plan 锁粒度——屏障形态确定性判别）.

        A 持 plan-a 锁期间等待 B 进入 execute 的事件；若 B 被 A 阻塞（锁粒度
        错误——全局单锁），B 永远无法进入 → gather 死锁 → wait_for 超时失败。
        """
        plan_a, plan_b = str(uuid.uuid4()), str(uuid.uuid4())
        b_entered = asyncio.Event()
        use_case = AsyncMock()

        async def _execute_dispatch(agent_id: Any, task: str, plan_id_param: str | None = None) -> Any:
            if plan_id_param == plan_a:
                await b_entered.wait()  # A 持锁期间等 B 进入
                return _make_planning_result(plan_a)
            b_entered.set()  # B 进入 execute（未被 A 阻塞的直接证据）
            return _make_planning_result(plan_b)

        use_case.execute.side_effect = _execute_dispatch
        app = _make_app(planning_use_case=use_case)
        transport = ASGITransport(app=app)

        async def _two_requests() -> list[int]:
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                responses = await asyncio.gather(
                    client.post("/api/v1/plans/generate", json={"agent_id": str(_AGENT_ID), "task": "t", "plan_id": plan_a}),
                    client.post("/api/v1/plans/generate", json={"agent_id": str(_AGENT_ID), "task": "t", "plan_id": plan_b}),
                )
                return [r.status_code for r in responses]

        statuses = await asyncio.wait_for(_two_requests(), timeout=5.0)
        assert statuses == [200, 200], f"不同 plan 应互不阻塞双 200: {statuses}"


class TestAuthContract:
    """认证契约（AC-3）。"""

    @pytest.mark.asyncio
    async def test_no_auth_returns_401(self) -> None:
        """无 token → 401（agents 路由认证激活）。"""
        from src.interfaces.api.agents import create_agents_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_agents_router())
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": "t"})
        assert resp.status_code == 401


# =====================================================================
# Task 4 循环 B：plan status + export + trace
# =====================================================================


def _make_status_result(plan_id: str) -> Any:
    """构造 BlmPlanningStatus 测试替身（元数据面）。"""
    from types import SimpleNamespace

    return SimpleNamespace(
        plan_id=plan_id,
        phase="market_insight",
        current_step="trend_analysis",
        completed_steps=1,
        total_steps=8,
        degraded_steps=(),
        timeline=(),
    )


def _make_report() -> Any:
    """构造 StrategicReport 测试替身（八字段纯元数据——R6 定谳）。"""
    from datetime import datetime as _dt
    from types import SimpleNamespace

    return SimpleNamespace(
        report_id=uuid.uuid4(),
        plan_id="plan-r",
        report_type="markdown",
        file_path="reports/plan-r/report.md",
        section_count=6,
        degraded_section_count=0,
        generation_ms=500,
        created_at=_dt(2026, 11, 21, tzinfo=UTC),
    )


def _make_tree(plan_id: str) -> Any:
    """构造 TraceabilityTree 测试替身（七键）。"""
    from types import SimpleNamespace

    return SimpleNamespace(
        plan_id=plan_id,
        root=None,
        adopted_archives=2,
        total_archives=5,
        degraded_stages=(),
        build_degraded=False,
        generated_at="2026-11-21T00:00:00",
    )


class TestPlanStatusEndpoint:
    """GET /api/v1/plans/{plan_id} 端点契约（6.1-DF5 首激活）。"""

    @pytest.mark.asyncio
    async def test_status_returns_200(self) -> None:
        """status 成功响应（BlmPlanningStatus 序列化）。"""
        plan_id = str(uuid.uuid4())
        use_case = AsyncMock()
        use_case.execute.return_value = _make_status_result(plan_id)
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        from src.interfaces.api.exception_handlers import register_exception_handlers

        register_exception_handlers(app)
        app.include_router(
            create_plans_router(
                planning_use_case=AsyncMock(),
                status_use_case=use_case,
                get_current_user_override=lambda: _make_token(),
            )
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(f"/api/v1/plans/{plan_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["plan_id"] == plan_id
        assert body["total_steps"] == 8
        assert body["completed_steps"] == 1

    @pytest.mark.asyncio
    async def test_status_not_found_returns_404_code_480(self) -> None:
        """状态无记录 → PlanningNotFoundError 480→404（R6-3 勘正——非泛 202）。"""
        from src.domain.exceptions.planning_exceptions import PlanningNotFoundError
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        use_case = AsyncMock()
        use_case.execute.side_effect = PlanningNotFoundError(plan_id="p404")
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_plans_router(status_use_case=use_case, get_current_user_override=lambda: _make_token()))
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(f"/api/v1/plans/{uuid.uuid4()}")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "EXCEPTION_480"

    @pytest.mark.asyncio
    async def test_status_call_contract(self) -> None:
        """调用契约断言（execute(plan_id: str)——单参数）。"""
        plan_id = str(uuid.uuid4())
        use_case = AsyncMock()
        use_case.execute.return_value = _make_status_result(plan_id)
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_plans_router(status_use_case=use_case, get_current_user_override=lambda: _make_token()))
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await client.get(f"/api/v1/plans/{plan_id}")
        use_case.execute.assert_awaited_once_with(plan_id)


class TestPlanExportEndpoint:
    """POST /api/v1/plans/{plan_id}/export 端点契约（6.5a-DF1 清偿）。"""

    @pytest.mark.asyncio
    async def test_export_markdown_dispatch(self) -> None:
        """format=markdown 分派 markdown 用例（StrategicReport 元数据 JSON 响应）。"""
        plan_id = str(uuid.uuid4())
        report_use_case = AsyncMock()
        report_use_case.execute.return_value = _make_report()
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_plans_router(report_use_case=report_use_case, get_current_user_override=lambda: _make_token())
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/v1/plans/{plan_id}/export?format=markdown")
        assert resp.status_code == 200
        body = resp.json()
        assert body["report_id"]
        assert body["file_path"] == "reports/plan-r/report.md"
        assert body["section_count"] == 6
        report_use_case.execute.assert_awaited_once_with(plan_id=plan_id)

    @pytest.mark.asyncio
    async def test_export_pdf_dispatch_with_brand_template(self) -> None:
        """format=pdf 分派 pdf 用例（brand_template_name 可选透传——仅 pdf 格式）。"""
        plan_id = str(uuid.uuid4())
        pdf_use_case = AsyncMock()
        pdf_use_case.execute.return_value = _make_report()
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_plans_router(pdf_report_use_case=pdf_use_case, get_current_user_override=lambda: _make_token())
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/v1/plans/{plan_id}/export?format=pdf&brand_template_name=corp-blue")
        assert resp.status_code == 200
        pdf_use_case.execute.assert_awaited_once_with(plan_id=plan_id, brand_template_name="corp-blue")

    @pytest.mark.asyncio
    async def test_export_default_format_markdown(self) -> None:
        """缺省 format=markdown（无 query 参数）。"""
        plan_id = str(uuid.uuid4())
        report_use_case = AsyncMock()
        report_use_case.execute.return_value = _make_report()
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_plans_router(report_use_case=report_use_case, get_current_user_override=lambda: _make_token())
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/v1/plans/{plan_id}/export")
        assert resp.status_code == 200
        report_use_case.execute.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_export_invalid_format_returns_400(self) -> None:
        """非法 format → 400+EXCEPTION_201 且双用例均未执行（枚举约束与 yaml enum 契约一致——
        修复前任意串静默回落 markdown 返回 200）。"""
        plan_id = str(uuid.uuid4())
        report_use_case = AsyncMock()
        pdf_use_case = AsyncMock()
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_plans_router(
                report_use_case=report_use_case,
                pdf_report_use_case=pdf_use_case,
                get_current_user_override=lambda: _make_token(),
            )
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            for bad_format in ("docx", "PDF", "html"):
                resp = await client.post(f"/api/v1/plans/{plan_id}/export?format={bad_format}")
                assert resp.status_code == 400, f"非法 format {bad_format!r} 应 400"
                assert resp.json()["error"]["code"] == "EXCEPTION_201"
        report_use_case.execute.assert_not_awaited()
        pdf_use_case.execute.assert_not_awaited()


class TestPlanTraceEndpoint:
    """GET /api/v1/plans/{plan_id}/trace 端点契约（OD-10 域迁）。"""

    @pytest.mark.asyncio
    async def test_trace_returns_200_with_tree(self) -> None:
        """trace 成功响应（溯源树视图序列化——空树 build_degraded 哨兵合法）."""
        plan_id = str(uuid.uuid4())
        trace_use_case = AsyncMock()
        trace_use_case.execute.return_value = _make_tree(plan_id)
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_plans_router(trace_use_case=trace_use_case, get_current_user_override=lambda: _make_token()))
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(f"/api/v1/plans/{plan_id}/trace")
        assert resp.status_code == 200
        body = resp.json()
        assert body["plan_id"] == plan_id
        assert body["build_degraded"] is False
        assert body["total_archives"] == 5

    @pytest.mark.asyncio
    async def test_trace_call_contract_with_depth(self) -> None:
        """调用契约断言（execute(*, plan_id, depth)——depth query 透传）。"""
        plan_id = str(uuid.uuid4())
        trace_use_case = AsyncMock()
        trace_use_case.execute.return_value = _make_tree(plan_id)
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_plans_router(trace_use_case=trace_use_case, get_current_user_override=lambda: _make_token()))
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await client.get(f"/api/v1/plans/{plan_id}/trace?depth=2")
        trace_use_case.execute.assert_awaited_once_with(plan_id=plan_id, depth=2)

    @pytest.mark.asyncio
    async def test_trace_uses_traceability_tree_use_case(self) -> None:
        """trace 消费 traceability_tree_use_case（plan 域——OD-10；与 /search/trace
        引文端点语义分立）。"""
        plan_id = str(uuid.uuid4())
        trace_use_case = AsyncMock()
        trace_use_case.execute.return_value = _make_tree(plan_id)
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_plans_router(trace_use_case=trace_use_case, get_current_user_override=lambda: _make_token()))
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await client.get(f"/api/v1/plans/{plan_id}/trace")
        trace_use_case.execute.assert_awaited_once()


class TestAuthMiddleTierBranch:
    """三级 fallback 中间级分支覆盖（auth_service 参数注入形态——伞形覆盖补齐）。"""

    def test_auth_service_middle_tier_assembly(self) -> None:
        """auth_service 参数注入走 get_current_user_dependency 工厂（中间级分支）."""
        from unittest.mock import MagicMock

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from src.interfaces.api.agents import create_agents_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        auth_service = MagicMock()
        auth_service.verify_token = AsyncMock(return_value=_make_token())
        agent_use_case = AsyncMock()
        agent_use_case.execute.return_value = _make_agent_result()
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_agents_router(agent_use_case=agent_use_case, auth_service=auth_service))
        client = TestClient(app)
        resp = client.post(
            "/api/v1/agents/88888888-8888-8888-8888-888888888888/run",
            json={"task": "t"},
            headers={"Authorization": "Bearer any-token"},
        )
        assert resp.status_code == 200, f"中间级认证应通过（实得 {resp.status_code}）"
        auth_service.verify_token.assert_awaited_once_with("any-token")


class TestInputBoundary:
    """入参边界：plan_id 三口径归一为 UUID、task 非空与长度护栏、写模型未知字段拒绝."""

    @pytest.mark.asyncio
    async def test_non_uuid_plan_id_rejected_on_all_plan_paths(self) -> None:
        """非 UUID plan_id → 400+EXCEPTION_201 且用例未被调用（status/export/trace 三路径——
        修复前任意串过接口层：大写/无连字符变体过用例守卫后键不命中=假 404）。"""
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        status_use_case, report_use_case, trace_use_case = AsyncMock(), AsyncMock(), AsyncMock()
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_plans_router(
                status_use_case=status_use_case,
                report_use_case=report_use_case,
                trace_use_case=trace_use_case,
                get_current_user_override=lambda: _make_token(),
            )
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            responses = [
                await client.get("/api/v1/plans/not-a-uuid"),
                await client.post("/api/v1/plans/not-a-uuid/export"),
                await client.get("/api/v1/plans/not-a-uuid/trace"),
            ]
        for resp in responses:
            assert resp.status_code == 400, resp.text
            assert resp.json()["error"]["code"] == "EXCEPTION_201"
        for use_case in (status_use_case, report_use_case, trace_use_case):
            use_case.execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_plan_id_is_canonicalized_before_reaching_use_case(self) -> None:
        """无连字符大写 UUID 经接口层规范化为 canonical 字符串下传（与 CLI 归一守卫同口径）."""
        from src.interfaces.api.exception_handlers import register_exception_handlers
        from src.interfaces.api.plans import create_plans_router

        raw = uuid.uuid4()
        status_use_case = AsyncMock()
        status_use_case.execute.return_value = _make_status_result(str(raw))
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_plans_router(status_use_case=status_use_case, get_current_user_override=lambda: _make_token())
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(f"/api/v1/plans/{raw.hex.upper()}")
        assert resp.status_code == 200, resp.text
        status_use_case.execute.assert_awaited_once_with(str(raw))

    @pytest.mark.asyncio
    async def test_generate_rejects_non_uuid_plan_id_and_unknown_fields(self) -> None:
        """generate 请求体：非 UUID plan_id / 未知字段 → 400+EXCEPTION_201 且用例未执行."""
        planning_use_case = AsyncMock()
        transport = ASGITransport(app=_make_app(planning_use_case=planning_use_case))
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            for payload in (
                {"agent_id": str(_AGENT_ID), "task": "t", "plan_id": "not-a-uuid"},
                {"agent_id": str(_AGENT_ID), "task": "t", "confirmed_by": "x"},
            ):
                resp = await client.post("/api/v1/plans/generate", json=payload)
                assert resp.status_code == 400, payload
                assert resp.json()["error"]["code"] == "EXCEPTION_201"
        planning_use_case.execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_agent_run_rejects_unknown_fields(self) -> None:
        """run 请求体：未知字段 → 400+EXCEPTION_201 且用例未执行（执行身份类字段不可由请求体声明）."""
        agent_use_case = AsyncMock()
        transport = ASGITransport(app=_make_app(agent_use_case=agent_use_case))
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": "t", "session_id": "forged"})
        assert resp.status_code == 400, resp.text
        assert resp.json()["error"]["code"] == "EXCEPTION_201"
        agent_use_case.execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_task_whitespace_or_overlong_rejected(self) -> None:
        """task 纯空白（含全角空白）/ 超长（>20000）→ 400+EXCEPTION_201 且用例未执行——
        超长载荷在多阶段 LLM 链全额付费前被拦截。"""
        agent_use_case, planning_use_case = AsyncMock(), AsyncMock()
        transport = ASGITransport(app=_make_app(agent_use_case=agent_use_case, planning_use_case=planning_use_case))
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            for task in ("   　", "x" * 20001):
                resp_run = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": task})
                resp_generate = await client.post("/api/v1/plans/generate", json={"agent_id": str(_AGENT_ID), "task": task})
                assert resp_run.status_code == 400, task[:12]
                assert resp_run.json()["error"]["code"] == "EXCEPTION_201"
                assert resp_generate.status_code == 400, task[:12]
        agent_use_case.execute.assert_not_awaited()
        planning_use_case.execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_task_is_stripped_and_upper_bound_accepted(self) -> None:
        """task 首尾空白被剥离后下传；恰 20000 字符（上限）被接受."""
        agent_use_case = AsyncMock()
        agent_use_case.execute.return_value = _make_agent_result()
        transport = ASGITransport(app=_make_app(agent_use_case=agent_use_case))
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp_stripped = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": "  分析任务  "})
            resp_bound = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"task": "x" * 20000})
        assert resp_stripped.status_code == 200
        assert resp_bound.status_code == 200
        assert agent_use_case.execute.await_count == 2
        assert agent_use_case.execute.await_args_list[0].args == (_AGENT_ID, "分析任务")
        assert agent_use_case.execute.await_args_list[1].args == (_AGENT_ID, "x" * 20000)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
