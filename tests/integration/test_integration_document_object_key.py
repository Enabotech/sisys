"""文档对象键唯一性的真实 MinIO 集成回归。

对象键若只由秒级时间戳区分，同一用户同一秒内上传的两个文档会指向同一个对象：后一次上传
覆盖前一次，删除其一另一个即不可读——cr.yaml 交叉并行下两进程锁步上传同一用户即触发
（先完成的进程清理时删掉共享对象，另一进程的解析随即失败）。两条上传路径各有一条回归：
直传（store_document）与分片上传（init_multipart_upload）。

Run with:
    poetry run pytest tests/integration/test_integration_document_object_key.py -v
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from urllib3.exceptions import MaxRetryError

from src.domain.ports.resolver import resolve
from src.infrastructure.storage.minio import minio_document_storage
from tests.utils.frozen_clock import frozen_datetime

pytestmark = [pytest.mark.integration, pytest.mark.minio]

_RAW_DOCUMENTS = "raw-documents"

#: 同一秒碰撞测试的冻结时刻：两次上传须落在同一秒，键的差异只能来自与入参无关的成分
_FROZEN_AT = datetime(2026, 11, 30, 8, 0, 0, tzinfo=UTC)

_CONTENTS = ("# 文档甲\n甲的内容", "# 文档乙\n乙的内容")


class _UploadedDocuments:
    """用例自产的 MinIO 文档对象登记簿（teardown 先按登记面清理，再按前缀兜底）。"""

    def __init__(self, storage: Any, user_id: str) -> None:
        self.storage = storage
        self.user_id = user_id
        self.object_keys: list[str] = []
        # 分片上传会话须在 init 返回后登记——服务端已建会话而客户端抛错的形态无从登记，也无从按前缀列举
        self.multipart_uploads: list[tuple[str, str]] = []

    def same_second_prefix(self) -> str:
        """同一秒内两次上传的对象键应共有的前缀（含冻结时刻的秒级时间戳）。"""
        return f"documents/{self.user_id}/other/{_FROZEN_AT.strftime('%Y-%m')}/{_FROZEN_AT.strftime('%Y%m%d%H%M%S')}"

    async def cleanup(self) -> None:
        """中止登记的分片上传会话、删除登记的对象，再按前缀清理本用例用户名下的余下对象。

        逐项容错后汇总报错：任一项失败不阻断其余项；前缀兜底覆盖上传中途失败留下的无主对象。
        """
        failures: list[str] = []
        for upload_id, object_key in self.multipart_uploads:
            try:
                await self.storage.abort_multipart_upload(upload_id, object_key)
            except Exception as error:
                failures.append(f"分片上传会话 {upload_id} 中止: {error!r}")
        object_names = list(self.object_keys)
        try:
            object_names += [obj["object_name"] for obj in await self.storage.list_user_documents(self.user_id)]
        except Exception as error:
            failures.append(f"按前缀列举余下对象: {error!r}")
        for object_name in dict.fromkeys(object_names):
            try:
                await self.storage.delete(_RAW_DOCUMENTS, object_name)
            except Exception as error:
                failures.append(f"对象 {object_name} 删除: {error!r}")
        if failures:
            raise AssertionError(f"文档对象清理失效: {failures}")


def _ensure_raw_documents_bucket() -> None:
    """确保共享 default bucket 存在；MinIO 不可达时动态跳过。

    桶依赖显式化（同 rest_api 集成测试先例）：新环境或 MinIO 重建后首跑幂等补建——
    ``create_bucket`` 对「桶已存在」返回 False，并发进程同时补建亦相安。
    """
    from src.infrastructure.config.minio import MinIOConfig
    from src.infrastructure.storage.minio.bucket_manager import BucketManager

    manager = BucketManager(config=MinIOConfig.from_env())
    bucket_name = manager.build_bucket_name(_RAW_DOCUMENTS, "default")
    try:
        if not manager.bucket_exists(bucket_name):
            manager.create_bucket(bucket_name)
    except MaxRetryError as error:
        pytest.skip(f"MinIO 不可用: {error!r}")


@pytest.fixture
async def uploaded_documents(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_UploadedDocuments]:
    """本用例专属的文档对象登记簿（时钟同步冻结在 _FROZEN_AT）。

    用户 ID 每次运行唯一：对象键空间不与并发进程相交，唯一性回归时也只有本用例自己失败。
    """
    _ensure_raw_documents_bucket()
    monkeypatch.setattr(minio_document_storage, "datetime", frozen_datetime(_FROZEN_AT))
    user_id = f"object-key-integration-{uuid.uuid4().hex[:8]}"
    uploaded = _UploadedDocuments(resolve("document_storage"), user_id)
    yield uploaded
    await uploaded.cleanup()


async def _read(storage: Any, object_key: str) -> str:
    """读回对象全文。"""
    chunks = [chunk async for chunk in storage.retrieve(_RAW_DOCUMENTS, object_key)]
    return b"".join(chunks).decode("utf-8")


async def test_uploads_within_same_second_keep_separate_objects(uploaded_documents: _UploadedDocuments, tmp_path: Path) -> None:
    """同一用户同一秒内直传的两个文档各占一个对象：内容互不覆盖，删除其一另一个仍可读。"""
    file_paths = []
    for index, text in enumerate(_CONTENTS):
        path = tmp_path / f"doc-{index}.md"
        path.write_text(text, encoding="utf-8")
        file_paths.append(str(path))

    for file_path in file_paths:
        uploaded_documents.object_keys.append(
            await uploaded_documents.storage.store_document(
                user_id=uploaded_documents.user_id, doc_type="other", file_path=file_path, content_type="text/markdown"
            )
        )
    object_keys = uploaded_documents.object_keys
    same_second_prefix = uploaded_documents.same_second_prefix()
    assert all(key.startswith(same_second_prefix) for key in object_keys), (
        f"两次上传应落在同一秒（时钟冻结未作用于存储实现）: {object_keys}"
    )
    assert len(set(object_keys)) == 2, f"同一秒内的两次上传得到相同对象键: {object_keys}"
    storage = uploaded_documents.storage
    assert [await _read(storage, key) for key in object_keys] == list(_CONTENTS), "两个文档的对象内容应各自独立"

    assert await storage.delete(_RAW_DOCUMENTS, object_keys[0]) is True

    assert await _read(storage, object_keys[1]) == _CONTENTS[1], "删除其一后另一个文档的对象应仍可读"


async def test_multipart_uploads_within_same_second_get_separate_keys(
    uploaded_documents: _UploadedDocuments,
) -> None:
    """同一用户同一秒内发起的两次分片上传各得一个对象键——同一键的两个分片上传会相互覆盖。"""
    storage = uploaded_documents.storage
    for _ in range(2):
        uploaded_documents.multipart_uploads.append(
            await storage.init_multipart_upload(
                user_id=uploaded_documents.user_id, doc_type="other", filename="big.pdf", content_type="application/pdf"
            )
        )
    object_keys = [object_key for _upload_id, object_key in uploaded_documents.multipart_uploads]
    same_second_prefix = uploaded_documents.same_second_prefix()
    assert all(key.startswith(same_second_prefix) for key in object_keys), (
        f"两次分片上传应落在同一秒（时钟冻结未作用于存储实现）: {object_keys}"
    )
    assert len(set(object_keys)) == 2, f"同一秒内的两次分片上传得到相同对象键: {object_keys}"
