"""Tests for Audit API endpoints using TestClient."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.domain.entities.audit_log import AuditLog
from src.domain.ports.audit_repository import AuditSearchCriteria, AuditSearchResult
from src.domain.ports.audit_service import AuditRecord
from src.domain.value_objects.token_payload import TokenPayload
from src.infrastructure.security.audit_service_impl import AuditServiceImpl
from src.interfaces.api.audit import create_audit_router
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware


def _auth_override() -> TokenPayload:
    """认证 override stub（Story 7-2 audit 5 端点补挂认证后的测试装配——R8-1 同款形态）."""
    return TokenPayload(
        user_id=uuid4(),
        username="audit-test-user",
        roles=("admin",),
        exp=datetime(2099, 1, 1, tzinfo=timezone.utc),
    )


def _valid_checksum(log: dict[str, Any]) -> str:
    """按领域实体计算审计日志的有效校验和（与生产 AuditService 的生成同源）.

    直接构造实体以保持存储形态——存储里的 None 原样参与计算，不经 create() 归一为 {}。
    """
    return AuditLog(
        log_id=UUID(log["log_id"]),
        timestamp=datetime.fromisoformat(log["timestamp"]),
        actor=log["actor"],
        action_type=log["action_type"],
        target_resource=log["target_resource"],
        old_value=log.get("old_value", {}),
        new_value=log.get("new_value", {}),
        correction_level=log.get("correction_level"),
    ).compute_checksum()


def _seed_log(repo: FakeAuditRepository, **fields: Any) -> UUID:
    """写入一条校验和有效的审计日志（缺省字段对齐直构样本），返回 log_id."""
    log_id = uuid4()
    log: dict[str, Any] = {
        "log_id": str(log_id),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "actor": "user-123",
        "action_type": "test:action",
        "target_resource": "/resource",
        "old_value": None,
        "new_value": None,
        "correction_level": 0,
        "archived": False,
        "archived_at": None,
        "correlation_id": None,
        **fields,
    }
    log["checksum"] = _valid_checksum(log)
    repo._logs[log_id] = log
    return log_id


class FakeAuditRepository:
    """Fake implementation for testing."""

    def __init__(self) -> None:
        self._logs: dict[UUID, dict[str, Any]] = {}
        self._archive_status: dict[UUID, dict[str, Any]] = {}

    async def save(self, audit_data: dict[str, Any]) -> UUID:
        log_id = UUID(audit_data["log_id"])
        self._logs[log_id] = audit_data
        return log_id

    async def get_by_id(self, log_id: UUID) -> dict[str, Any] | None:
        return self._logs.get(log_id)

    @staticmethod
    def _matches(item: dict[str, Any], criteria: AuditSearchCriteria) -> bool:
        """按端口文档语义过滤：actor 等值，action_type/target_resource 包含匹配；match_any 为任一命中，否则全部命中."""
        predicates: list[bool] = []
        if criteria.start_time or criteria.end_time:
            try:
                timestamp = datetime.fromisoformat(str(item.get("timestamp", "")).replace("Z", "+00:00"))
            except ValueError:
                timestamp = None
            if timestamp is not None:
                if criteria.start_time:
                    predicates.append(timestamp >= criteria.start_time)
                if criteria.end_time:
                    predicates.append(timestamp <= criteria.end_time)
        if criteria.actor:
            predicates.append(item.get("actor") == criteria.actor)
        if criteria.action_type:
            predicates.append(criteria.action_type in item.get("action_type", ""))
        if criteria.target_resource:
            predicates.append(criteria.target_resource in item.get("target_resource", ""))
        if not predicates:
            return True
        return any(predicates) if criteria.match_any else all(predicates)

    async def search(self, criteria: AuditSearchCriteria) -> AuditSearchResult:
        filtered = [item for item in self._logs.values() if self._matches(item, criteria)]
        total = len(filtered)
        start = criteria.offset
        end = start + criteria.limit
        paginated = filtered[start:end]
        return AuditSearchResult(
            items=tuple(paginated),
            total=total,
            offset=criteria.offset,
            limit=criteria.limit,
        )

    async def update_archive_status(
        self,
        log_id: UUID,
        archived: bool,
        archived_at: datetime | None = None,
    ) -> bool:
        if log_id not in self._logs:
            return False
        self._logs[log_id]["archived"] = archived
        self._logs[log_id]["archived_at"] = archived_at.isoformat() if archived_at else None
        return True

    async def get_archive_status(self, log_id: UUID) -> dict[str, Any] | None:
        if log_id not in self._logs:
            return None
        log = self._logs[log_id]
        return {
            "log_id": str(log_id),
            "archived": log.get("archived", False),
            "archived_at": log.get("archived_at"),
            "retention_days": 2555,
        }


class FakeAuditService:
    """Fake audit service for testing（完整性校验委托生产实现——响应映射的单测不复制校验和公式）."""

    def __init__(self, repo: FakeAuditRepository) -> None:
        self._repo = repo

    async def record(
        self,
        actor: str,
        action_type: str,
        target_resource: str,
        old_value: dict[str, Any] | None = None,
        new_value: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> AuditRecord:
        audit_log = AuditLog.create(
            actor=actor,
            action_type=action_type,
            target_resource=target_resource,
            old_value=old_value,
            new_value=new_value,
        )
        self._repo._logs[audit_log.log_id] = {
            "log_id": str(audit_log.log_id),
            "timestamp": audit_log.timestamp.isoformat(),
            "actor": audit_log.actor,
            "action_type": audit_log.action_type,
            "target_resource": audit_log.target_resource,
            "old_value": audit_log.old_value,
            "new_value": audit_log.new_value,
            "correction_level": audit_log.correction_level,
            "checksum": audit_log.compute_checksum(),
            "correlation_id": correlation_id,
        }
        return AuditRecord(
            log_id=audit_log.log_id,
            timestamp=audit_log.timestamp,
            actor=audit_log.actor,
            action_type=audit_log.action_type,
            target_resource=audit_log.target_resource,
            old_value=audit_log.old_value,
            new_value=audit_log.new_value,
            correction_level=audit_log.correction_level,
        )

    async def verify_integrity(self, log_id: UUID) -> bool:
        return await AuditServiceImpl(self._repo).verify_integrity(log_id)

    async def verify_batch(self, log_ids: list[UUID] | None) -> dict[str, Any]:
        return await AuditServiceImpl(self._repo).verify_batch(log_ids)

    async def archive(self, older_than_days: int) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
        count = 0
        for log_id, log in list(self._repo._logs.items()):
            ts_str = log.get("timestamp", "")
            if ts_str:
                try:
                    ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    if ts < cutoff:
                        log["archived"] = True
                        count += 1
                except ValueError:
                    pass
        return count


@pytest.fixture
def fake_repo() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture
def fake_service(fake_repo: FakeAuditRepository) -> FakeAuditService:
    return FakeAuditService(fake_repo)


def _make_app(repo: FakeAuditRepository, service: Any, current_user: Any = _auth_override) -> FastAPI:
    """装配仅含 audit 路由的应用（service 可为 Fake 或其包装探针；current_user 为认证用户来源）。"""
    application = FastAPI()
    application.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(application)
    application.include_router(
        create_audit_router(get_audit_service=lambda: service, get_audit_repository=lambda: repo, get_current_user=current_user)
    )
    return application


@pytest.fixture
def app(fake_repo: FakeAuditRepository, fake_service: FakeAuditService) -> FastAPI:
    return _make_app(fake_repo, fake_service)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


class TestSearchAuditLogs:
    """Test GET /audit/logs endpoint."""

    def test_search_returns_empty_list(self, client: TestClient) -> None:
        """Test search returns empty when no logs exist."""
        response = client.get("/api/v1/audit/logs")
        assert response.status_code == 200
        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0

    def test_search_returns_logs(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test search returns existing logs."""
        log_id = uuid4()
        fake_repo._logs[log_id] = {
            "log_id": str(log_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": "user-123",
            "action_type": "authentication:login",
            "target_resource": "/api/v1/auth/login",
            "old_value": None,
            "new_value": {"status": "success"},
            "correction_level": 0,
            "checksum": "a" * 64,
            "archived": False,
            "archived_at": None,
            "correlation_id": "corr-123",
        }

        response = client.get("/api/v1/audit/logs")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert len(data["items"]) == 1
        assert data["items"][0]["actor"] == "user-123"

    def test_search_with_actor_filter(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test search with actor filter."""
        for i in range(3):
            log_id = uuid4()
            fake_repo._logs[log_id] = {
                "log_id": str(log_id),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "actor": f"user-{i}",
                "action_type": "authentication:login",
                "target_resource": "/api/v1/auth/login",
                "old_value": None,
                "new_value": None,
                "correction_level": 0,
                "checksum": "b" * 64,
                "archived": False,
                "archived_at": None,
                "correlation_id": None,
            }

        response = client.get("/api/v1/audit/logs", params={"actor": "user-0"})

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["actor"] == "user-0"

    def test_search_with_action_type_filter(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test search with action_type filter."""
        log_id1 = uuid4()
        log_id2 = uuid4()
        fake_repo._logs[log_id1] = {
            "log_id": str(log_id1),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": "user-1",
            "action_type": "authentication:login",
            "target_resource": "/api/v1/auth/login",
            "old_value": None,
            "new_value": None,
            "correction_level": 0,
            "checksum": "c" * 64,
            "archived": False,
            "archived_at": None,
            "correlation_id": None,
        }
        fake_repo._logs[log_id2] = {
            "log_id": str(log_id2),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": "user-2",
            "action_type": "document:upload",
            "target_resource": "/api/v1/docs/doc-1",
            "old_value": None,
            "new_value": None,
            "correction_level": 0,
            "checksum": "d" * 64,
            "archived": False,
            "archived_at": None,
            "correlation_id": None,
        }

        response = client.get("/api/v1/audit/logs", params={"action_type": "login"})

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert "login" in data["items"][0]["action_type"]

    def test_search_with_pagination(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test search with offset and limit."""
        for i in range(5):
            log_id = uuid4()
            fake_repo._logs[log_id] = {
                "log_id": str(log_id),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "actor": f"user-{i}",
                "action_type": "test:action",
                "target_resource": f"/resource/{i}",
                "old_value": None,
                "new_value": None,
                "correction_level": 0,
                "checksum": "e" * 64,
                "archived": False,
                "archived_at": None,
                "correlation_id": None,
            }

        response = client.get("/api/v1/audit/logs", params={"offset": 2, "limit": 2})

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2
        assert data["offset"] == 2
        assert data["limit"] == 2

    def test_search_pagination_bounds_reject_out_of_range(self, client: TestClient) -> None:
        """分页参数加界：负值/零 limit/超上限 → 400+EXCEPTION_201，仓储未被触达
        （加界前负值直达仓储触发数据库错误 500）。"""
        for params in ({"limit": -1}, {"offset": -5}, {"limit": 0}, {"limit": 201}, {"offset": 10001}):
            response = client.get("/api/v1/audit/logs", params=params)
            assert response.status_code == 400, params
            assert response.json()["error"]["code"] == "EXCEPTION_201", params

    def test_search_pagination_bounds_accept_edges(self, client: TestClient) -> None:
        """分页边界值可接受：offset=0 与 limit 上限 200 均走正常检索 200；offset 上界 10000 恰过
        （加界前 offset 无上界——深翻页代价随偏移量线性增长）。"""
        response = client.get("/api/v1/audit/logs", params={"offset": 0, "limit": 200})
        assert response.status_code == 200
        assert response.json()["limit"] == 200
        assert client.get("/api/v1/audit/logs", params={"offset": 10000, "limit": 1}).status_code == 200


class TestGetAuditLog:
    """Test GET /audit/logs/{log_id} endpoint."""

    def test_get_log_success(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test get log returns log details."""
        log_id = uuid4()
        fake_repo._logs[log_id] = {
            "log_id": str(log_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": "user-123",
            "action_type": "authentication:login",
            "target_resource": "/api/v1/auth/login",
            "old_value": None,
            "new_value": {"status": "success"},
            "correction_level": 0,
            "checksum": "f" * 64,
            "archived": False,
            "archived_at": None,
            "correlation_id": None,
        }

        response = client.get(f"/api/v1/audit/logs/{log_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["log_id"] == str(log_id)
        assert data["actor"] == "user-123"

    def test_get_log_invalid_uuid(self, client: TestClient) -> None:
        """Test get log with invalid UUID returns 400."""
        response = client.get("/api/v1/audit/logs/not-a-uuid")

        assert response.status_code == 400
        data = response.json()
        assert "Invalid log_id format" in data["error"]["message"]

    def test_get_log_not_found(self, client: TestClient) -> None:
        """Test get log not found returns 404."""
        response = client.get(f"/api/v1/audit/logs/{uuid4()}")

        assert response.status_code == 404
        data = response.json()
        assert "not found" in data["error"]["message"].lower()


class TestVerifyIntegrity:
    """Test POST /audit/verify endpoint."""

    def test_verify_empty_request(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test verify with empty request verifies all."""
        _seed_log(fake_repo)

        response = client.post("/api/v1/audit/verify", json={})

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["passed"] == 1

    def test_verify_specific_log_ids(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test verify with specific log_ids."""
        log_id1 = _seed_log(fake_repo, actor="user-1", target_resource="/resource/1")
        log_id2 = _seed_log(fake_repo, actor="user-2", target_resource="/resource/2")

        response = client.post("/api/v1/audit/verify", json={"log_ids": [str(log_id1), str(log_id2)]})

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert data["passed"] == 2

    def test_verify_invalid_log_id_format(self, client: TestClient) -> None:
        """Test verify with invalid log_id format returns 400."""
        response = client.post("/api/v1/audit/verify", json={"log_ids": ["not-a-uuid"]})

        assert response.status_code == 400
        assert "Invalid log_id format" in response.json()["error"]["message"]

    def test_verify_detects_tampered_checksum(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """校验和不匹配的日志计入 failed（原 Fake 对存在的日志恒判通过——篡改不可见）."""
        intact_id = _seed_log(fake_repo)
        tampered_id = _seed_log(fake_repo, target_resource="/resource/tampered")
        fake_repo._logs[tampered_id]["target_resource"] = "/resource/forged"

        response = client.post("/api/v1/audit/verify", json={})

        assert response.status_code == 200
        data = response.json()
        assert (data["total"], data["passed"], data["failed"]) == (2, 1, 1), data
        statuses = {detail["log_id"]: detail["status"] for detail in data["details"]}
        assert statuses == {str(intact_id): "passed", str(tampered_id): "failed"}, statuses

    def test_verify_log_ids_over_limit_rejected_before_service(
        self, fake_repo: FakeAuditRepository, fake_service: FakeAuditService
    ) -> None:
        """log_ids 201 个（超上限 200）→ 400+EXCEPTION_201 且服务未被调用（逐条校验＝N 次数据库读，无界即资源放大面）."""
        probe = AsyncMock(wraps=fake_service)
        client = TestClient(_make_app(fake_repo, probe))

        response = client.post("/api/v1/audit/verify", json={"log_ids": [str(uuid4()) for _ in range(201)]})

        assert response.status_code == 400
        assert response.json()["error"]["code"] == "EXCEPTION_201"
        probe.verify_batch.assert_not_awaited()

    def test_verify_log_ids_at_limit_accepted(self, client: TestClient) -> None:
        """log_ids 恰 200 个（上限）被接受——边界值不被误拒."""
        response = client.post("/api/v1/audit/verify", json={"log_ids": [str(uuid4()) for _ in range(200)]})

        assert response.status_code == 200
        assert response.json()["total"] == 200


class TestSearchCriteriaForwarding:
    """检索条件透传：target_resource 与 match_any 须进入仓储条件（原 Fake 忽略二者——端点漏传不可见）."""

    def test_search_with_target_resource_filter(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """target_resource 为包含匹配：仅命中的日志计入 items 与 total."""
        _seed_log(fake_repo, target_resource="/api/v1/plans/plan-a/export")
        _seed_log(fake_repo, target_resource="/api/v1/documents/doc-b/parse")

        response = client.get("/api/v1/audit/logs", params={"target_resource": "plan-a"})

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert [item["target_resource"] for item in data["items"]] == ["/api/v1/plans/plan-a/export"]

    @pytest.mark.parametrize(
        ("match_any", "expected_actors"),
        [(True, ["user-a", "user-b"]), (False, [])],
        ids=["any", "all"],
    )
    def test_search_match_any_selects_or_versus_all(
        self, client: TestClient, fake_repo: FakeAuditRepository, match_any: bool, expected_actors: list[str]
    ) -> None:
        """match_any=true：任一条件命中（actor 命中一行、action_type 命中另一行 → 两行）；
        缺省：全部条件命中（零行）——items 与 total 同口径."""
        _seed_log(fake_repo, actor="user-a", action_type="authentication:login")
        _seed_log(fake_repo, actor="user-b", action_type="document:upload")

        response = client.get(
            "/api/v1/audit/logs",
            params={"actor": "user-a", "action_type": "upload", "match_any": str(match_any).lower()},
        )

        assert response.status_code == 200
        data = response.json()
        assert sorted(item["actor"] for item in data["items"]) == expected_actors
        assert data["total"] == len(expected_actors)


class TestGetArchiveStatus:
    """Test GET /audit/archive/status endpoint."""

    def test_get_archive_status_success(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test get archive status returns status."""
        log_id = uuid4()
        fake_repo._logs[log_id] = {
            "log_id": str(log_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": "user-123",
            "action_type": "test:action",
            "target_resource": "/resource",
            "old_value": None,
            "new_value": None,
            "correction_level": 0,
            "checksum": "j" * 64,
            "archived": True,
            "archived_at": datetime.now(timezone.utc).isoformat(),
            "correlation_id": None,
        }

        response = client.get("/api/v1/audit/archive/status", params={"log_id": str(log_id)})

        assert response.status_code == 200
        data = response.json()
        assert data["log_id"] == str(log_id)
        assert data["archived"] is True
        assert data["retention_days"] == 2555

    def test_get_archive_status_invalid_uuid(self, client: TestClient) -> None:
        """Test get archive status with invalid UUID returns 400."""
        response = client.get("/api/v1/audit/archive/status", params={"log_id": "invalid"})

        assert response.status_code == 400
        assert "Invalid log_id format" in response.json()["error"]["message"]

    def test_get_archive_status_not_found(self, client: TestClient) -> None:
        """Test get archive status not found returns 404."""
        response = client.get("/api/v1/audit/archive/status", params={"log_id": str(uuid4())})

        assert response.status_code == 404


class TestArchiveLogs:
    """Test POST /audit/archive endpoint."""

    def test_archive_default_days(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test archive with default older_than_days."""
        # Create an old log
        old_time = datetime.now(timezone.utc) - timedelta(days=35)
        log_id = uuid4()
        fake_repo._logs[log_id] = {
            "log_id": str(log_id),
            "timestamp": old_time.isoformat(),
            "actor": "user-old",
            "action_type": "test:action",
            "target_resource": "/resource",
            "old_value": None,
            "new_value": None,
            "correction_level": 0,
            "checksum": "k" * 64,
            "archived": False,
            "archived_at": None,
            "correlation_id": None,
        }

        response = client.post("/api/v1/audit/archive", json={})

        assert response.status_code == 200
        data = response.json()
        assert data["archived_count"] == 1

    def test_archive_custom_days(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test archive with custom older_than_days."""
        # Create a log that's 15 days old
        old_time = datetime.now(timezone.utc) - timedelta(days=15)
        log_id = uuid4()
        fake_repo._logs[log_id] = {
            "log_id": str(log_id),
            "timestamp": old_time.isoformat(),
            "actor": "user-old",
            "action_type": "test:action",
            "target_resource": "/resource",
            "old_value": None,
            "new_value": None,
            "correction_level": 0,
            "checksum": "l" * 64,
            "archived": False,
            "archived_at": None,
            "correlation_id": None,
        }

        response = client.post("/api/v1/audit/archive", json={"older_than_days": 10})

        assert response.status_code == 200
        data = response.json()
        assert data["archived_count"] == 1

    def test_archive_no_old_logs(self, client: TestClient, fake_repo: FakeAuditRepository) -> None:
        """Test archive when no logs match criteria."""
        # Create a recent log
        recent_time = datetime.now(timezone.utc) - timedelta(days=5)
        log_id = uuid4()
        fake_repo._logs[log_id] = {
            "log_id": str(log_id),
            "timestamp": recent_time.isoformat(),
            "actor": "user-recent",
            "action_type": "test:action",
            "target_resource": "/resource",
            "old_value": None,
            "new_value": None,
            "correction_level": 0,
            "checksum": "m" * 64,
            "archived": False,
            "archived_at": None,
            "correlation_id": None,
        }

        response = client.post("/api/v1/audit/archive", json={"older_than_days": 30})

        assert response.status_code == 200
        data = response.json()
        assert data["archived_count"] == 0


class TestArchiveRequestBounds:
    """``older_than_days`` 加界：``1..36500`` + ``StrictInt``（Story 7-6 契约冻结）.

    加界前无上界——超大值使 ``timedelta(days=...)`` 溢出 500；``true`` 被 int 宽容强转为 1 漏网。
    """

    @pytest.mark.parametrize(
        "payload",
        [{"older_than_days": 36501}, {"older_than_days": 0}, {"older_than_days": True}],
        ids=["over-upper-bound", "below-lower-bound", "bool"],
    )
    def test_archive_out_of_bounds_is_400_before_service(
        self, fake_repo: FakeAuditRepository, fake_service: FakeAuditService, payload: dict[str, Any]
    ) -> None:
        """越界或非整数：400 + EXCEPTION_201，归档用例零调用."""
        probe = AsyncMock(wraps=fake_service)
        client = TestClient(_make_app(fake_repo, probe))

        response = client.post("/api/v1/audit/archive", json=payload)

        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_201"
        probe.archive.assert_not_awaited()

    def test_archive_at_upper_bound_is_200(self, client: TestClient) -> None:
        """恰在上限 36500（约 100 年）：200（边界值不被误拒）."""
        response = client.post("/api/v1/audit/archive", json={"older_than_days": 36500})

        assert response.status_code == 200, response.text
        assert response.json()["archived_count"] == 0


class TestAuditRouterPrefix:
    """Test router configuration."""

    def test_router_has_correct_prefix(self, app: FastAPI) -> None:
        """Test router has /audit prefix."""
        audit_paths = [r.path for r in app.routes if hasattr(r, "path") and r.path.startswith("/api/v1/audit")]
        assert len(audit_paths) == 5  # 5 audit endpoints


def _non_admin_override() -> TokenPayload:
    """非 admin 的认证用户（已认证、无管理角色）."""
    return TokenPayload(
        user_id=uuid4(),
        username="audit-viewer",
        roles=("viewer",),
        exp=datetime(2099, 1, 1, tzinfo=timezone.utc),
    )


class TestAuditEndpointsRequireAdmin:
    """审计管理面仅 admin 可用——任意认证用户不可全量检索审计日志、触发归档、批量校验."""

    @pytest.mark.parametrize(
        ("method", "path", "request_kwargs"),
        [
            ("GET", "/api/v1/audit/logs", {}),
            ("GET", "/api/v1/audit/logs/11111111-1111-1111-1111-111111111111", {}),
            ("POST", "/api/v1/audit/verify", {"json": {}}),
            ("GET", "/api/v1/audit/archive/status", {"params": {"log_id": "11111111-1111-1111-1111-111111111111"}}),
            ("POST", "/api/v1/audit/archive", {"json": {}}),
        ],
    )
    def test_non_admin_is_rejected_on_every_endpoint(self, method: str, path: str, request_kwargs: dict[str, Any]) -> None:
        """非 admin 认证用户访问任一审计端点 → 403+EXCEPTION_204，管理用例未被触达.

        修复前五个端点仅挂认证——任意认证用户可读全部审计日志（含登录事件与变更前后值）、
        触发不可逆的归档、批量校验。
        """
        repo = FakeAuditRepository()
        _seed_log(repo)
        service_probe = AsyncMock(wraps=FakeAuditService(repo))

        response = TestClient(_make_app(repo, service_probe, _non_admin_override)).request(method, path, **request_kwargs)

        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "EXCEPTION_204"
        service_probe.verify_batch.assert_not_awaited()
        service_probe.archive.assert_not_awaited()

    def test_read_endpoints_do_not_leak_audit_data_to_non_admin(self) -> None:
        """检索与详情端点对非 admin 只回错误体——不回传审计日志条目（含登录事件与变更前后值）."""
        repo = FakeAuditRepository()
        log_id = _seed_log(repo, old_value={"secret": "before"}, new_value={"secret": "after"})
        client = TestClient(_make_app(repo, FakeAuditService(repo), _non_admin_override))

        list_response = client.get("/api/v1/audit/logs")
        detail_response = client.get(f"/api/v1/audit/logs/{log_id}")

        assert list_response.status_code == 403 and "items" not in list_response.text
        assert detail_response.status_code == 403 and "before" not in detail_response.text
