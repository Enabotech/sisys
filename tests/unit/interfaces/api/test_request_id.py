"""``X-Request-ID`` 清洗（Story 7-6 — W-09 / OD-9）.

四处接线（``request_id.sanitize_request_id`` → ``ExceptionContextMiddleware.dispatch`` / ``ApiGatewayMiddleware.dispatch`` /
``exception_handlers._extract_request_id``）共用同一清洗函数：合法值原样回显；非法值由上下文中间件生成 UUID、
网关与异常处理器回退 ``unknown``，且响应头与响应体 ``request_id`` 恒一致（清偿 7-5-DF2 / 7-3-DF30）。

Run with:
    poetry run pytest tests/unit/interfaces/api/test_request_id.py -v
"""

from __future__ import annotations

import ast
import re
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.requests import Request as StarletteRequest
from starlette.responses import Response

from src.interfaces.api.middleware.exception_context import ExceptionContextMiddleware
from src.interfaces.api.request_id import sanitize_request_id

_SRC = Path(__file__).resolve().parents[4] / "src" / "interfaces" / "api"
_VALID_FORM = re.compile(r"[\x21-\x7e]{1,128}")


class TestRequestIdSanitization:
    """``sanitize_request_id``：RFC 9110 可见 ASCII ``[\x21-\x7e]{1,128}``，非 ``None`` 标量先 ``str()``，非法返 ``None``."""

    @pytest.mark.parametrize(
        "raw",
        ["abc-123", "a" * 128, "req.id:x-y_z~", 'quoted"and\\slash', "0123456789"],
        ids=["plain", "max-length", "punctuation", "quote-and-backslash", "digits"],
    )
    def test_visible_ascii_is_returned_as_is(self, raw: str) -> None:
        """合法值原样返回（含 128 字符上限、引号与反斜杠——只在日志层转义）."""
        assert sanitize_request_id(raw) == raw

    @pytest.mark.parametrize(
        "raw",
        [12345, 7, 2.5, uuid.UUID("11111111-1111-1111-1111-111111111111")],
        ids=["int", "small-int", "float", "uuid"],
    )
    def test_non_none_scalar_is_stringified(self, raw: Any) -> None:
        """非 ``None`` 标量经 ``str()`` 兼容（``12345 → "12345"``）."""
        assert sanitize_request_id(raw) == str(raw)

    @pytest.mark.parametrize(
        "raw",
        [None, "", " ", "bad id", "请求-1", "a\tb", "a\x7fb", "x" * 129, "line\nbreak"],
        ids=["none", "empty", "whitespace", "space", "non-ascii", "tab", "del", "over-length", "newline"],
    )
    def test_invalid_values_return_none(self, raw: Any) -> None:
        """空白 / 非 ASCII / 控制字符 / 长度 129 / ``None`` → ``None``（由调用方决定回退值）."""
        assert sanitize_request_id(raw) is None


async def _dispatch_with_header(request_id_header: str | None) -> tuple[StarletteRequest, Response]:
    """直接驱动 ``ExceptionContextMiddleware.dispatch``（绕过 HTTP 头编码限制，可注入非 ASCII 与控制字符）."""

    async def app(scope: Any, receive: Any, send: Any) -> None:
        return None

    headers = [] if request_id_header is None else [(b"x-request-id", request_id_header.encode("utf-8"))]
    request = StarletteRequest({"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": headers})

    async def call_next(_request: Any) -> JSONResponse:
        return JSONResponse({"ok": True})

    response = ExceptionContextMiddleware(app).dispatch(request, call_next)
    return request, await response


class TestExceptionContextMiddleware:
    """上下文中间件：合法头原样回显；非法头回退生成 UUID 且响应头 == ``request.state.request_id``."""

    async def test_legal_header_is_echoed_as_is(self) -> None:
        """合法 ``X-Request-ID`` 原样进入 state 并回显."""
        request, response = await _dispatch_with_header("req-abc-123")
        assert request.state.request_id == "req-abc-123"
        assert response.headers["X-Request-ID"] == "req-abc-123"

    @pytest.mark.parametrize("raw", ["bad id", "请求-1", "a\tb", "x" * 129], ids=["space", "non-ascii", "tab", "over-length"])
    async def test_illegal_header_falls_back_to_uuid_and_header_matches_state(self, raw: str) -> None:
        """非法头 → 生成 UUID 写入 state，响应头回显同一 UUID（不再把非法值回传给客户端）."""
        request, response = await _dispatch_with_header(raw)
        state_id = request.state.request_id
        assert state_id != raw
        assert uuid.UUID(state_id)
        assert response.headers["X-Request-ID"] == state_id

    async def test_missing_header_generates_uuid(self) -> None:
        """未带 ``X-Request-ID`` → 生成 UUID，响应头与 state 一致."""
        request, response = await _dispatch_with_header(None)
        assert response.headers["X-Request-ID"] == request.state.request_id
        assert uuid.UUID(request.state.request_id)

    def test_end_to_end_header_and_state_agree_over_http(self) -> None:
        """经 TestClient 的完整链路：路由读到的 ``state.request_id`` 与响应头一致，且满足可见 ASCII 形态."""
        app = FastAPI()
        app.add_middleware(ExceptionContextMiddleware)

        @app.get("/probe")
        async def probe(request: Request) -> dict[str, str]:
            return {"request_id": request.state.request_id}

        seen: list[str] = []
        for header in ("req-abc-123", "bad id", None):
            headers = {} if header is None else {"X-Request-ID": header}
            response = TestClient(app).get("/probe", headers=headers)
            body_id = response.json()["request_id"]
            assert body_id == response.headers["X-Request-ID"]
            assert _VALID_FORM.fullmatch(body_id)
            seen.append(body_id)
        assert seen[0] == "req-abc-123"
        assert seen[1] != "bad id"


def _functions_calling(tree: ast.AST, callee: str) -> set[str]:
    """返回直接调用 ``callee`` 的函数/方法名集合（AST 守卫用）."""

    class _Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.current: str | None = None
            self.found: set[str] = set()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            previous, self.current = self.current, node.name
            self.generic_visit(node)
            self.current = previous

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            previous, self.current = self.current, node.name
            self.generic_visit(node)
            self.current = previous

        def visit_Call(self, node: ast.Call) -> None:
            if isinstance(node.func, ast.Name) and node.func.id == callee and self.current:
                self.found.add(self.current)

    visitor = _Visitor()
    visitor.visit(tree)
    return visitor.found


class TestSharedWiring:
    """AST 守卫：三处入口直接调用共享 ``sanitize_request_id``，清洗正则仅存在于 ``request_id.py``（零私有重复实现）."""

    @pytest.mark.parametrize(
        ("module_path", "entry"),
        [
            ("middleware/api_gateway.py", "dispatch"),
            ("middleware/exception_context.py", "dispatch"),
            ("exception_handlers.py", "_extract_request_id"),
        ],
    )
    def test_entry_calls_shared_sanitizer(self, module_path: str, entry: str) -> None:
        """入口函数体内直接调用 ``sanitize_request_id``."""
        tree = ast.parse((_SRC / module_path).read_text(encoding="utf-8"))
        assert entry in _functions_calling(tree, "sanitize_request_id")

    @pytest.mark.parametrize(
        "module_path",
        ["middleware/api_gateway.py", "middleware/exception_context.py", "exception_handlers.py"],
    )
    def test_no_private_duplicate_implementation(self, module_path: str) -> None:
        """入口模块不得自带清洗正则或私有清洗函数（``_sanitize_request_id`` / ``_VALID_REQUEST_ID_RE``）."""
        source = (_SRC / module_path).read_text(encoding="utf-8")
        assert "[\\x21-\\x7e]" not in source
        assert "_sanitize_request_id" not in source
        assert "_VALID_REQUEST_ID_RE" not in source
