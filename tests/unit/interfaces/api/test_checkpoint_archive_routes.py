"""checkpoint 与 archive query 路由单元测试（Story 7-2 Task 5）。

覆盖面：checkpoint list（plan_id query→use_case/空态 200+[]）/show（plan_id+
checkpoint_no 双 path 参数复合定位——OD-16/预览面调用契约）/recover（body
复合定位+mode 枚举 replay|override+confirmed_by 恒取认证用户（请求面不可指定）+
**created_via 固定 "api" 断言**——7-1 R4-2 同款审计标识+242→400）；archive
query（plan_id→blm_chain_trace_use_case 调用契约——与 /archive/plans/{plan_id}
档案条目查询语义分立）。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.domain.value_objects.token_payload import TokenPayload

_PLAN_ID = uuid.uuid4()


def _make_token() -> TokenPayload:
    """认证 override stub。"""
    return TokenPayload(
        user_id=uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        username="checkpoint-routes-user",
        roles=("admin",),
        exp=datetime(2099, 1, 1, tzinfo=UTC),
    )


def _make_summary(checkpoint_no: str = "CP-1") -> Any:
    """构造 CheckpointSummaryView 替身（八键）。"""
    return SimpleNamespace(
        checkpoint_no=checkpoint_no,
        stage_id="market_insight",
        completed=True,
        summary="阶段摘要",
        state_version=1,
        created_via="use_case",
        timestamp="2026-11-21T00:00:00",
        sync_status="synced",
    )


def _make_recovery_view(checkpoint_no: str = "CP-1") -> Any:
    """构造 CheckpointRecoveryView 替身（九键）。"""
    return SimpleNamespace(
        checkpoint_no=checkpoint_no,
        stage="market_insight",
        compressed_context=None,
        state_data={},
        correction_history=[],
        subsequent_checkpoints=[],
        recommended_mode="replay",
        state_version=1,
        snapshot_id=str(uuid.uuid4()),
    )


def _make_outcome(checkpoint_no: str = "CP-1") -> Any:
    """构造 CheckpointRecoveryOutcome 替身（十键）。"""
    return SimpleNamespace(
        checkpoint_no=checkpoint_no,
        recovery_mode="replay",
        corrected=False,
        new_state_version=2,
        affected_checkpoints=[],
        marked_checkpoints=[],
        execution_ms=100,
        next_action_hint=None,
        recovery_record_session_id=str(uuid.uuid4()),
        recovered_snapshot_id=str(uuid.uuid4()),
    )


def _make_trace_view(plan_id: str) -> Any:
    """构造 ChainOfThoughtTraceView 替身（四键）。"""
    return SimpleNamespace(
        plan_id=plan_id,
        records=[],
        total=0,
        archived_count=0,
    )


def _make_checkpoint_app(
    list_use_case: AsyncMock | None = None,
    recovery_use_case: AsyncMock | None = None,
    execute_use_case: AsyncMock | None = None,
) -> FastAPI:
    """装配 checkpoint 路由应用。"""
    from src.interfaces.api.checkpoints import create_checkpoints_router
    from src.interfaces.api.exception_handlers import register_exception_handlers
    from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)
    app.include_router(
        create_checkpoints_router(
            list_use_case=list_use_case,
            recovery_use_case=recovery_use_case,
            execute_use_case=execute_use_case,
            get_current_user_override=lambda: _make_token(),
        )
    )
    return app


def _make_archive_app(trace_use_case: AsyncMock | None = None) -> FastAPI:
    """装配 archive query 路由应用。"""
    from src.interfaces.api.archive_query import create_archive_query_router
    from src.interfaces.api.exception_handlers import register_exception_handlers
    from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)
    app.include_router(
        create_archive_query_router(
            trace_use_case=trace_use_case,
            get_current_user_override=lambda: _make_token(),
        )
    )
    return app


class TestCheckpointListEndpoint:
    """GET /api/v1/checkpoints?plan_id={uuid} 端点契约。"""

    def test_list_returns_200_with_summaries(self) -> None:
        """list 成功响应（CheckpointSummaryView 列表序列化）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = [_make_summary("CP-1"), _make_summary("CP-2")]
        client = TestClient(_make_checkpoint_app(list_use_case=use_case))
        resp = client.get("/api/v1/checkpoints", params={"plan_id": str(_PLAN_ID)})
        assert resp.status_code == 200
        body = resp.json()
        assert [item["checkpoint_no"] for item in body] == ["CP-1", "CP-2"]
        assert body[0]["stage_id"] == "market_insight"

    def test_list_empty_returns_200_with_empty_array(self) -> None:
        """空态 200+[]（分页 YAGNI——plan 内上限 8 条）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = []
        client = TestClient(_make_checkpoint_app(list_use_case=use_case))
        resp = client.get("/api/v1/checkpoints", params={"plan_id": str(_PLAN_ID)})
        assert resp.status_code == 200
        assert resp.json() == []

    def test_list_call_contract(self) -> None:
        """调用契约断言（execute(plan_id=...)——plan_id str 透传）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = []
        client = TestClient(_make_checkpoint_app(list_use_case=use_case))
        client.get("/api/v1/checkpoints", params={"plan_id": str(_PLAN_ID)})
        use_case.execute.assert_awaited_once_with(plan_id=str(_PLAN_ID))

    def test_list_missing_plan_id_returns_400(self) -> None:
        """缺 plan_id query → 400（Pydantic 必填校验——实测映射）。"""
        client = TestClient(_make_checkpoint_app(list_use_case=AsyncMock()))
        resp = client.get("/api/v1/checkpoints")
        assert resp.status_code == 400


class TestCheckpointShowEndpoint:
    """GET /api/v1/checkpoints/{plan_id}/{checkpoint_no} 端点契约（复合定位——OD-16）。"""

    def test_show_returns_200_with_view(self) -> None:
        """show 成功响应（CheckpointRecoveryView 预览面序列化）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_recovery_view("CP-1")
        client = TestClient(_make_checkpoint_app(recovery_use_case=use_case))
        resp = client.get(f"/api/v1/checkpoints/{_PLAN_ID}/CP-1")
        assert resp.status_code == 200
        body = resp.json()
        assert body["checkpoint_no"] == "CP-1"
        assert body["recommended_mode"] == "replay"

    def test_show_call_contract_two_params(self) -> None:
        """调用契约断言（execute(*, plan_id, checkpoint_no) 两参必填）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_recovery_view()
        client = TestClient(_make_checkpoint_app(recovery_use_case=use_case))
        client.get(f"/api/v1/checkpoints/{_PLAN_ID}/CP-2")
        use_case.execute.assert_awaited_once_with(plan_id=str(_PLAN_ID), checkpoint_no="CP-2")


class TestCheckpointRecoverEndpoint:
    """POST /api/v1/checkpoints/recover 端点契约。"""

    def test_recover_returns_200_with_outcome(self) -> None:
        """recover 成功响应（CheckpointRecoveryOutcome 序列化）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_outcome()
        client = TestClient(_make_checkpoint_app(execute_use_case=use_case))
        resp = client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": str(_PLAN_ID), "checkpoint_no": "CP-1"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["checkpoint_no"] == "CP-1"
        assert body["new_state_version"] == 2
        assert body["recovery_record_session_id"]

    def test_recover_created_via_fixed_api(self) -> None:
        """created_via 固定传 "api" 断言（触发源审计标识——7-1 R4-2 同款）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_outcome()
        client = TestClient(_make_checkpoint_app(execute_use_case=use_case))
        client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": str(_PLAN_ID), "checkpoint_no": "CP-1"},
        )
        assert use_case.execute.call_args.kwargs["created_via"] == "api"

    def test_recover_confirmed_by_is_authenticated_user(self) -> None:
        """confirmed_by 恒取认证用户标识（审计确认人——REST 面真实身份）。"""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_outcome()
        client = TestClient(_make_checkpoint_app(execute_use_case=use_case))
        client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": str(_PLAN_ID), "checkpoint_no": "CP-1"},
        )
        assert use_case.execute.call_args.kwargs["confirmed_by"] == _make_token().username

    def test_recover_confirmed_by_in_body_returns_400(self) -> None:
        """请求体携带 confirmed_by → 400+EXCEPTION_201 且用例未执行（审计确认人不可伪造——
        修复前请求体可把确认人写成任意名字并落入恢复记录）。"""
        use_case = AsyncMock()
        client = TestClient(_make_checkpoint_app(execute_use_case=use_case))
        resp = client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": str(_PLAN_ID), "checkpoint_no": "CP-1", "confirmed_by": "CEO"},
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "EXCEPTION_201"
        use_case.execute.assert_not_awaited()

    def test_recover_mode_enum_passthrough(self) -> None:
        """mode 枚举透传（replay|override——RecoveryMode 转换）。"""
        from src.domain.entities.checkpoint import RecoveryMode

        use_case = AsyncMock()
        use_case.execute.return_value = _make_outcome()
        client = TestClient(_make_checkpoint_app(execute_use_case=use_case))
        client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": str(_PLAN_ID), "checkpoint_no": "CP-1", "mode": "override"},
        )
        assert use_case.execute.call_args.kwargs["mode"] == RecoveryMode.OVERRIDE

    def test_recover_invalid_mode_returns_400(self) -> None:
        """非法 mode → 400（Literal 枚举校验）。"""
        client = TestClient(_make_checkpoint_app(execute_use_case=AsyncMock()))
        resp = client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": str(_PLAN_ID), "checkpoint_no": "CP-1", "mode": "invalid-mode"},
        )
        assert resp.status_code == 400

    def test_recover_non_uuid_plan_id_returns_400(self) -> None:
        """非 UUID plan_id → 400+EXCEPTION_201 且用例未执行（接口层 UUID 校验——与 list/show 口径归一；
        canonical 化后以 str 下传）."""
        use_case = AsyncMock()
        client = TestClient(_make_checkpoint_app(execute_use_case=use_case))
        resp = client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": "not-a-uuid", "checkpoint_no": "CP-1"},
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "EXCEPTION_201"
        use_case.execute.assert_not_awaited()

    def test_recover_plan_id_is_canonicalized_before_reaching_use_case(self) -> None:
        """请求体 plan_id 为无连字符大写 UUID → 接口层规范化为 canonical 字符串下传（与 list/show 口径归一）."""
        use_case = AsyncMock()
        use_case.execute.return_value = _make_outcome()
        client = TestClient(_make_checkpoint_app(execute_use_case=use_case))
        resp = client.post(
            "/api/v1/checkpoints/recover",
            json={"plan_id": _PLAN_ID.hex.upper(), "checkpoint_no": "CP-1"},
        )
        assert resp.status_code == 200, resp.text
        assert use_case.execute.call_args.kwargs["plan_id"] == str(_PLAN_ID)


class TestArchiveQueryEndpoint:
    """GET /api/v1/archive/query?plan_id={uuid} 端点契约。"""

    def test_archive_query_returns_200(self) -> None:
        """archive query 成功响应（ChainOfThoughtTraceView 序列化）。"""
        trace_use_case = AsyncMock()
        trace_use_case.execute.return_value = _make_trace_view(str(_PLAN_ID))
        client = TestClient(_make_archive_app(trace_use_case))
        resp = client.get("/api/v1/archive/query", params={"plan_id": str(_PLAN_ID)})
        assert resp.status_code == 200
        body = resp.json()
        assert body["plan_id"] == str(_PLAN_ID)
        assert "total" in body
        assert "archived_count" in body

    def test_archive_query_call_contract(self) -> None:
        """调用契约断言（execute(*, plan_id, include_blob=False)——blm_chain_trace）。"""
        trace_use_case = AsyncMock()
        trace_use_case.execute.return_value = _make_trace_view(str(_PLAN_ID))
        client = TestClient(_make_archive_app(trace_use_case))
        client.get("/api/v1/archive/query", params={"plan_id": str(_PLAN_ID)})
        trace_use_case.execute.assert_awaited_once_with(plan_id=str(_PLAN_ID), include_blob=False)

    def test_archive_query_semantic_distinction_from_archive_plans(self) -> None:
        """语义分立锚：/archive/query（BLM 链路）与 /archive/plans/{plan_id}（档案条目）
        不同源不同义——CLI archive query 同款消费面。"""

        app = _make_archive_app()
        paths = {getattr(route, "path", "") for route in app.routes}
        assert "/api/v1/archive/query" in paths
        # /archive/plans/{plan_id} 在 strategic_archive router（既有面）——本 router 不含
        assert not any("plans" in p for p in paths), "archive query router 不应承载档案条目查询"


class TestAuthContract:
    """认证契约（AC-3）。"""

    def test_checkpoint_no_auth_returns_401(self) -> None:
        """无 token → 401（checkpoints 路由认证激活）。"""
        from src.interfaces.api.checkpoints import create_checkpoints_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_checkpoints_router())
        resp = TestClient(app).get("/api/v1/checkpoints", params={"plan_id": str(_PLAN_ID)})
        assert resp.status_code == 401

    def test_archive_query_no_auth_returns_401(self) -> None:
        """无 token → 401（archive query 路由认证激活）。"""
        from src.interfaces.api.archive_query import create_archive_query_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_archive_query_router())
        resp = TestClient(app).get("/api/v1/archive/query", params={"plan_id": str(_PLAN_ID)})
        assert resp.status_code == 401


class TestAuthMiddleTierBranch:
    """三级 fallback 中间级分支覆盖（auth_service 参数注入形态——伞形覆盖补齐）。"""

    def test_auth_service_middle_tier_assembly(self) -> None:
        """auth_service 参数注入走 get_current_user_dependency 工厂（中间级分支）."""
        from unittest.mock import MagicMock

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from src.interfaces.api.checkpoints import create_checkpoints_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        auth_service = MagicMock()
        auth_service.verify_token = AsyncMock(return_value=_make_token())
        list_use_case = AsyncMock()
        list_use_case.execute.return_value = []
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_checkpoints_router(list_use_case=list_use_case, auth_service=auth_service))
        client = TestClient(app)
        resp = client.get(
            "/api/v1/checkpoints?plan_id=11111111-1111-1111-1111-111111111111",
            headers={"Authorization": "Bearer any-token"},
        )
        assert resp.status_code == 200, f"中间级认证应通过（实得 {resp.status_code}）"
        auth_service.verify_token.assert_awaited_once_with("any-token")


class TestAuthMiddleTierArchiveQuery:
    """archive_query 三级 fallback 中间级分支覆盖（伞形覆盖补齐）。"""

    def test_auth_service_middle_tier_assembly(self) -> None:
        """auth_service 参数注入走 get_current_user_dependency 工厂（中间级分支）."""
        from unittest.mock import MagicMock

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from src.interfaces.api.archive_query import create_archive_query_router
        from src.interfaces.api.exception_handlers import register_exception_handlers

        auth_service = MagicMock()
        auth_service.verify_token = AsyncMock(return_value=_make_token())
        trace_use_case = AsyncMock()
        trace_use_case.execute.return_value = _make_trace_view(str(_PLAN_ID))
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(create_archive_query_router(trace_use_case=trace_use_case, auth_service=auth_service))
        resp = TestClient(app).get(
            "/api/v1/archive/query",
            params={"plan_id": str(_PLAN_ID)},
            headers={"Authorization": "Bearer any-token"},
        )
        assert resp.status_code == 200, f"中间级认证应通过（实得 {resp.status_code}）"
        auth_service.verify_token.assert_awaited_once_with("any-token")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
