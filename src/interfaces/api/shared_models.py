"""接口层共享响应模型模块

提供 API 路由共用的 Pydantic 响应模型（统一错误体 ``DomainErrorResponse``），避免重复定义。
遵循 R4（接口层统一管理外部响应格式）。

Story 7-6：``DomainErrorDetail`` 递归模型——``cause`` 经 ``json_schema_extra`` 回调改写为无 ``null``、
无 ``default`` 的两分支 ``oneOf``（``$self`` 与 ``{type, message}``），自引用 ``$ref`` 动态取自 Pydantic 预生成
结果（独立 ``model_json_schema()`` 与 ``create_app().openapi()`` 两种 ``ref_template`` 下均不抛 ``KeyError``）。
遗留 ``ErrorResponse(detail: str)`` 已随契约治理退役删除。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

_CAUSE_DESCRIPTION = "根因（可选）——嵌套领域异常为同形对象，其它异常为 {type, message}"


def _patch_domain_error_detail_schema(schema: dict[str, Any]) -> None:
    """把 ``cause`` 改写为无 ``null``、无 ``default`` 的两分支 ``oneOf``（对齐静态 ``DomainErrorDetail`` 契约）。"""
    properties = schema.get("properties") or {}
    cause = properties.get("cause")
    if not isinstance(cause, dict):
        return
    branches = cause.get("anyOf") or cause.get("oneOf") or []
    self_ref = next((branch["$ref"] for branch in branches if isinstance(branch, dict) and "$ref" in branch), None)
    rebuilt: dict[str, Any] = {"description": _CAUSE_DESCRIPTION}
    if self_ref is not None:
        rebuilt["oneOf"] = [
            {"$ref": self_ref},
            {
                "type": "object",
                "required": ["type", "message"],
                "properties": {"type": {"type": "string"}, "message": {"type": "string"}},
            },
        ]
    cause.clear()
    cause.update(rebuilt)


class DomainErrorDetail(BaseModel):
    """领域错误明细（网关拒绝与路由级领域异常同形；``cause`` 递归引用本模型）。

    Attributes:
        code: 领域异常编码（EXCEPTION_NNN）
        message: 面向调用方的错误消息（不含令牌、凭证与命中规则细节）
        context: 领域上下文键值（无上下文时为空对象；必填以对齐 ``DomainErrorDetail.required``）
        cause: 根因（嵌套领域异常同形对象或 ``{type, message}``；缺省 ``None``）
    """

    model_config = ConfigDict(json_schema_extra=_patch_domain_error_detail_schema)

    code: str
    message: str
    context: dict[str, Any]
    cause: DomainErrorDetail | dict[str, str] | None = None


DomainErrorDetail.model_rebuild()


class DomainErrorResponse(BaseModel):
    """领域异常经统一错误响应构造渲染的错误体（路由级与网关出口逐字段一致）。

    Attributes:
        error: 领域错误明细
        request_id: 请求追踪标识（与响应头 X-Request-ID 一致）
    """

    error: DomainErrorDetail
    request_id: str


__all__ = ["DomainErrorDetail", "DomainErrorResponse"]
