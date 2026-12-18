"""Tests for document upload API routes — 文档上传接口层路由"""

from __future__ import annotations

import io
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.domain.entities.document import Document, DocumentType, ParseStatus
from src.domain.exceptions import NotFoundError, ValidationError
from src.domain.value_objects.token_payload import TokenPayload
from src.interfaces.api.exception_handlers import register_exception_handlers
from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware


def _make_token(
    user_id: str = "11111111-1111-1111-1111-111111111111",
    username: str = "testuser",
    roles: tuple[str, ...] = ("admin",),
) -> TokenPayload:
    """构造测试用 TokenPayload"""
    return TokenPayload(
        user_id=uuid.UUID(user_id),
        username=username,
        roles=roles,
        exp=datetime(2099, 1, 1, tzinfo=UTC),
    )


def _make_doc(
    document_id: str = "22222222-2222-2222-2222-222222222222",
    filename: str = "test.pdf",
) -> Document:
    """构造测试用 Document 实体"""
    return Document(
        document_id=uuid.UUID(document_id),
        filename=filename,
        mime_type="application/pdf",
        file_size_bytes=1024,
        document_type=DocumentType.OTHER,
        parse_status=ParseStatus.PENDING,
        tenant_id="t1",
        uploaded_by="11111111-1111-1111-1111-111111111111",
    )


def _make_app() -> tuple[TestClient, AsyncMock, AsyncMock, AsyncMock]:
    """创建带文档上传路由的测试 FastAPI 应用"""
    from src.interfaces.api.document_upload import create_document_upload_router

    app = FastAPI()
    app.add_middleware(ExceptionContextMiddleware)
    register_exception_handlers(app)

    upload_service = AsyncMock()
    chunked_manager = AsyncMock()
    document_storage = AsyncMock()

    mock_user = _make_token()

    def get_user_override():
        return mock_user

    router = create_document_upload_router(
        upload_service=upload_service,
        chunked_manager=chunked_manager,
        document_storage=document_storage,
        get_current_user_override=get_user_override,
    )
    app.include_router(router)

    return TestClient(app), upload_service, chunked_manager, document_storage


class TestSingleUpload:
    """验证单文件上传端点 POST /api/v1/documents"""

    def test_upload_success(self) -> None:
        """正常上传返回 201"""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(return_value=_make_doc())

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("test.pdf", io.BytesIO(b"%PDF content"), "application/pdf")},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 201
        data = resp.json()
        assert data["filename"] == "test.pdf"
        assert data["document_id"] == "22222222-2222-2222-2222-222222222222"

    def test_upload_response_has_required_fields(self) -> None:
        """响应包含所有必需字段"""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(return_value=_make_doc())

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("test.pdf", io.BytesIO(b"content"), "application/pdf")},
            headers={"X-Tenant-ID": "t1"},
        )

        data = resp.json()
        for field in ("document_id", "filename", "mime_type", "file_size_bytes", "parse_status", "created_at"):
            assert field in data

    def test_upload_unsupported_format_returns_400(self) -> None:
        """不支持格式返回 400"""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(side_effect=ValidationError(message="不支持的格式: test.exe"))

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("test.exe", io.BytesIO(b"content"), "application/x-msdownload")},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 400

    def test_upload_empty_file_returns_400(self) -> None:
        """空文件返回 400"""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(side_effect=ValidationError(message="空文件"))

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 400

    def test_upload_missing_tenant_header(self) -> None:
        """缺少 X-Tenant-ID 头返回 400"""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(return_value=_make_doc())

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("test.pdf", io.BytesIO(b"content"), "application/pdf")},
        )

        assert resp.status_code == 400


class TestBatchUpload:
    """验证批量上传端点 POST /api/v1/documents/batch"""

    def test_batch_upload_success(self) -> None:
        """批量上传返回 200"""
        client, service, _, _ = _make_app()
        service.upload_batch = AsyncMock(
            return_value={
                "total": 2,
                "success": 2,
                "failed": 0,
                "details": [],
            }
        )

        resp = client.post(
            "/api/v1/documents/batch",
            files=[
                ("files", ("a.pdf", io.BytesIO(b"pdf-a"), "application/pdf")),
                ("files", ("b.txt", io.BytesIO(b"txt-b"), "text/plain")),
            ],
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert data["success"] == 2

    def test_batch_upload_response_format(self) -> None:
        """响应包含 total/success/failed/details"""
        client, service, _, _ = _make_app()
        service.upload_batch = AsyncMock(
            return_value={
                "total": 1,
                "success": 1,
                "failed": 0,
                "details": [{"filename": "a.pdf", "status": "success"}],
            }
        )

        resp = client.post(
            "/api/v1/documents/batch",
            files=[("files", ("a.pdf", io.BytesIO(b"content"), "application/pdf"))],
            headers={"X-Tenant-ID": "t1"},
        )

        data = resp.json()
        for field in ("total", "success", "failed", "details"):
            assert field in data


class TestChunkedUpload:
    """验证分片上传端点"""

    def test_chunked_init_success(self) -> None:
        """初始化分片上传返回 200"""
        client, _, manager, storage = _make_app()
        storage.init_multipart_upload = AsyncMock(return_value=("minio-id-123", "documents/user-123/other/2026-05/xxx"))
        manager.init_upload = AsyncMock(
            return_value={
                "upload_id": "abc123",
                "chunk_size": 10485760,
                "total_parts": 50,
            }
        )

        resp = client.post(
            "/api/v1/documents/chunked/init",
            json={"filename": "big.pdf", "file_size": 500 * 1024 * 1024},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 200
        data = resp.json()
        assert "upload_id" in data
        assert "chunk_size" in data
        assert "total_parts" in data

    def test_chunked_upload_part_success(self) -> None:
        """上传分片返回 200"""
        client, _, manager, storage = _make_app()
        manager.get_multipart_info = AsyncMock(return_value={"minio_upload_id": "minio-123", "object_key": "docs/key"})
        storage.upload_part = AsyncMock(return_value="etag-001")
        manager.upload_part = AsyncMock(return_value={"uploaded_parts": 1})

        resp = client.put(
            "/api/v1/documents/chunked/abc123/parts/1",
            files={"part": ("part.bin", io.BytesIO(b"binary data"), "application/octet-stream")},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 200
        assert resp.json()["uploaded_parts"] == 1

    def test_chunked_complete_success(self) -> None:
        """完成分片上传返回 200"""
        client, service, manager, storage = _make_app()
        from src.infrastructure.storage.redis.chunked_upload_manager import ChunkedUploadState

        state = ChunkedUploadState(
            upload_id="abc123",
            filename="big.pdf",
            file_size=500 * 1024 * 1024,
            chunk_size=10 * 1024 * 1024,
            uploaded_parts=[{"part_number": 1, "etag": "e1"}],
            minio_upload_id="minio-123",
            object_key="docs/key",
        )
        manager.complete_upload = AsyncMock(return_value=state)
        storage.complete_multipart_upload = AsyncMock(return_value="version-1")
        service.register_document = AsyncMock(return_value=_make_doc())

        resp = client.post(
            "/api/v1/documents/chunked/abc123/complete",
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 200

    def test_chunked_expired_upload_id_returns_404(self) -> None:
        """过期 upload_id 返回 404"""
        client, _, manager, _ = _make_app()
        manager.complete_upload = AsyncMock(side_effect=NotFoundError(message="upload_id abc123 不存在或已过期"))

        resp = client.post(
            "/api/v1/documents/chunked/abc123/complete",
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 404

    def test_chunked_expired_part_returns_410(self) -> None:
        """过期分片上传返回 410 Gone"""
        client, _, manager, _ = _make_app()
        manager.get_multipart_info = AsyncMock(return_value=None)

        resp = client.put(
            "/api/v1/documents/chunked/expired/parts/1",
            files={"part": ("part.bin", io.BytesIO(b"data"), "application/octet-stream")},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 410


class TestDocumentQuery:
    """验证文档查询端点 GET /api/v1/documents/{document_id}"""

    def test_query_success(self) -> None:
        """查询存在的文档返回 200"""
        client, service, _, _ = _make_app()
        service.get_document = AsyncMock(return_value=_make_doc())

        doc_id = "22222222-2222-2222-2222-222222222222"
        resp = client.get(
            f"/api/v1/documents/{doc_id}",
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 200
        data = resp.json()
        assert data["document_id"] == doc_id

    def test_query_not_found_returns_404(self) -> None:
        """不存在的文档返回 404"""
        client, service, _, _ = _make_app()
        service.get_document = AsyncMock(return_value=None)

        resp = client.get(
            f"/api/v1/documents/{uuid.uuid4()}",
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 404


class TestAuthRequired:
    """验证认证要求"""

    def test_unauthenticated_returns_401(self) -> None:
        """未认证请求返回 401"""
        from src.interfaces.api.document_upload import create_document_upload_router

        app = FastAPI()
        app.add_middleware(ExceptionContextMiddleware)
        register_exception_handlers(app)
        router = create_document_upload_router(
            upload_service=AsyncMock(),
            chunked_manager=AsyncMock(),
        )
        app.include_router(router)
        client = TestClient(app)

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("test.pdf", io.BytesIO(b"content"), "application/pdf")},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 401


def _json_object_of(length: int) -> str:
    """恰为 length 个字符的合法 JSON 对象串（metadata 单文件形态）."""
    payload = '{"k":"' + "a" * (length - 8) + '"}'
    assert len(payload) == length
    return payload


def _json_array_of(length: int) -> str:
    """恰为 length 个字符的合法 JSON 数组串（metadata 批量形态）."""
    payload = '[{"k":"' + "a" * (length - 10) + '"}]'
    assert len(payload) == length
    return payload


class TestMetadataLengthLimit:
    """metadata 表单字段的长度上限 65536（Story 7-3——请求体的字节上限挡不住该字段解析后的内存放大）"""

    def test_single_upload_metadata_at_limit_reaches_handler(self) -> None:
        """恰为 65536 → 201，替身服务被调用一次."""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(return_value=_make_doc())

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("test.pdf", io.BytesIO(b"content"), "application/pdf")},
            data={"metadata": _json_object_of(65536)},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 201, resp.text
        assert service.upload.await_count == 1

    def test_single_upload_metadata_over_limit_is_400(self) -> None:
        """65537 → 400 + EXCEPTION_201（请求校验失败的统一形态），替身服务未被调用."""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(return_value=_make_doc())

        resp = client.post(
            "/api/v1/documents",
            files={"file": ("test.pdf", io.BytesIO(b"content"), "application/pdf")},
            data={"metadata": _json_object_of(65537)},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 400, resp.text
        assert resp.json()["error"]["code"] == "EXCEPTION_201"
        errors = resp.json()["error"]["context"]["validation_errors"]
        assert any(error["field"] == "body.metadata" and error["type"] == "string_too_long" for error in errors), errors
        service.upload.assert_not_awaited()

    def test_batch_upload_metadata_at_limit_reaches_handler(self) -> None:
        """恰为 65536 → 200，替身服务被调用一次."""
        client, service, _, _ = _make_app()
        service.upload_batch = AsyncMock(return_value={"total": 1, "success": 1, "failed": 0, "details": []})

        resp = client.post(
            "/api/v1/documents/batch",
            files=[("files", ("a.pdf", io.BytesIO(b"content"), "application/pdf"))],
            data={"metadata": _json_array_of(65536)},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 200, resp.text
        assert service.upload_batch.await_count == 1

    def test_batch_upload_metadata_over_limit_is_400(self) -> None:
        """65537 → 400 + EXCEPTION_201，替身服务未被调用."""
        client, service, _, _ = _make_app()
        service.upload_batch = AsyncMock(return_value={"total": 1, "success": 1, "failed": 0, "details": []})

        resp = client.post(
            "/api/v1/documents/batch",
            files=[("files", ("a.pdf", io.BytesIO(b"content"), "application/pdf"))],
            data={"metadata": _json_array_of(65537)},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 400, resp.text
        assert resp.json()["error"]["code"] == "EXCEPTION_201"
        errors = resp.json()["error"]["context"]["validation_errors"]
        assert any(error["field"] == "body.metadata" and error["type"] == "string_too_long" for error in errors), errors
        service.upload_batch.assert_not_awaited()


def _assert_temp_file_in_tempdir(file_path: str) -> None:
    """落盘路径须位于系统临时目录（后缀不含路径分隔符——越界即 500），并清理本测试产生的临时文件."""
    path = Path(file_path)
    assert path.parent == Path(tempfile.gettempdir()), file_path
    path.unlink(missing_ok=True)


class TestUnsafeFilenameSuffix:
    """含路径分隔符的原始文件名不再拼进 ``NamedTemporaryFile(suffix=...)``（Story 7-6 契约冻结）.

    原写法 ``suffix=f"_{file.filename}"`` 遇 ``dir/report.pdf`` 或 ``../../etc/passwd`` 时抛
    ``FileNotFoundError`` / ``OSError`` → 500；现仅取安全扩展名后缀。
    """

    @pytest.mark.parametrize(
        "filename",
        ["dir/sub/report.pdf", "../../etc/passwd", "a\\b.pdf"],
        ids=["slash", "traversal", "backslash"],
    )
    def test_single_upload_with_path_separators_is_201(self, filename: str) -> None:
        """单文件上传：201 且落盘路径在临时目录内；原始文件名原样传给用例."""
        client, service, _, _ = _make_app()
        service.upload = AsyncMock(return_value=_make_doc())

        resp = client.post(
            "/api/v1/documents",
            files={"file": (filename, io.BytesIO(b"%PDF content"), "application/pdf")},
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 201, resp.text
        service.upload.assert_awaited_once()
        assert service.upload.await_args.kwargs["filename"] == filename
        _assert_temp_file_in_tempdir(service.upload.await_args.kwargs["file_path"])

    def test_batch_upload_with_path_separators_is_200(self) -> None:
        """批量上传：200 且每个落盘路径都在临时目录内."""
        client, service, _, _ = _make_app()
        service.upload_batch = AsyncMock(return_value={"total": 2, "success": 2, "failed": 0, "details": []})

        resp = client.post(
            "/api/v1/documents/batch",
            files=[
                ("files", ("dir/a.pdf", io.BytesIO(b"pdf-a"), "application/pdf")),
                ("files", ("..\\b.txt", io.BytesIO(b"txt-b"), "text/plain")),
            ],
            headers={"X-Tenant-ID": "t1"},
        )

        assert resp.status_code == 200, resp.text
        file_paths = service.upload_batch.await_args.kwargs["file_paths"]
        assert len(file_paths) == 2
        for file_path in file_paths:
            _assert_temp_file_in_tempdir(file_path)
